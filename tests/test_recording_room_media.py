"""双视角直连分段 fMP4 硬件转码核心单元测试。"""

import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fake_game import _TEMP  # noqa: F401 隔离临时数据目录

import recorder
import recording_room_media as rrm
import recording_waveform


def _fake_fmp4(payload_size: int = 2048) -> bytes:
    header = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomavc1"
    body = b"moov....moof....mdat" + (b"\x5a" * payload_size)
    return header + body


class RoomMediaTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-rrm-unit-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.src = self.work / "match.mp4"
        self.src.write_bytes(_fake_fmp4(4096))

    def test_light_import_has_no_heavy_deps(self):
        code_dir = Path(__file__).resolve().parent.parent / "code"
        heavy = ("numpy", "cv2", "recording_alignment", "recording_alignment_media", "psutil", "cryptography")
        probe = f"import sys, recording_room_media; print(','.join(m for m in {heavy!r} if m in sys.modules))"
        proc = subprocess.run([sys.executable, "-c", probe], cwd=code_dir, capture_output=True, text=True, check=True)
        loaded = [m for m in proc.stdout.strip().split(",") if m]
        self.assertEqual(loaded, [], f"recording_room_media 不应导入重型依赖：{loaded}")

    def test_segment_grid_exact_math_and_tail_merge(self):
        self.assertEqual(rrm.segment(0, 300.0), (0.0, 1.6))
        self.assertEqual(rrm.segment(1, 300.0), (1.6, 8.0))
        self.assertEqual(rrm.segment(2, 300.0), (8.0, 14.4))
        segs_300 = rrm.segments(300.0)
        self.assertEqual(len(segs_300), 48)
        self.assertEqual(segs_300[0], (0.0, 1.6))
        self.assertEqual(segs_300[-1], (296.0, 300.0))

        # 尾部不足 0.4 秒并入前段
        self.assertEqual(rrm.segment(1, 8.3), (1.6, 8.3))
        with self.assertRaises(rrm.SegmentError):
            rrm.segment(2, 8.3)
        with self.assertRaises(rrm.SegmentError):
            rrm.segment(-1, 60.0)
        with self.assertRaises(rrm.SegmentError):
            rrm.segment(0, 0.0)

    def test_build_segment_command_zero_new_filters_and_audio_gate(self):
        out = self.work / "part.mp4"
        for rate in rrm.RATES:
            for enc in rrm.ENCODERS:
                cmd_mute = rrm.build_segment_command("ffmpeg.exe", self.src, 1.6, 6.4, enc, out, rate=rate, game_track=None)
                joined = " ".join(cmd_mute)
                self.assertIn("-ss 1.600000", joined)
                self.assertIn("-t 6.400000", joined)
                self.assertIn("fps=30:start_time=0:eof_action=pass", joined)
                self.assertIn("format=nv12", joined)
                self.assertIn(f"-b:v {rate}k", joined)
                self.assertIn("+delay_moov+default_base_moof+frag_keyframe", joined)
                self.assertIn("-fs 4194304", joined)
                self.assertIn("-an", cmd_mute)
                # 严禁引入未编译的新滤镜
                for forbidden in ("trim=", "atrim=", "asetpts="):
                    self.assertNotIn(forbidden, joined)

        cmd_game = rrm.build_segment_command("ffmpeg.exe", self.src, 0.0, 1.6, "h264_nvenc", out, rate=1500, game_track=1)
        joined_game = " ".join(cmd_game)
        self.assertIn("-map 0:a:1", joined_game)
        self.assertIn("aresample=48000:first_pts=0", joined_game)
        self.assertIn("-c:a aac", joined_game)
        self.assertNotIn("-an", cmd_game)

        with self.assertRaises(rrm.SegmentError):
            rrm.build_segment_command("ffmpeg.exe", self.src, 0.0, 1.6, "h264_nvenc", out, rate=999)

    def test_detect_game_track_requires_meta_and_mp4_match(self):
        info_three = (
            "  Stream #0:0: Video: h264, 1920x1080\n"
            "  Stream #0:1: Audio: aac\n"
            "    Metadata:\n"
            "      handler_name    : 混音\n"
            "  Stream #0:2: Audio: aac\n"
            "    Metadata:\n"
            "      handler_name    : 游戏\n"
            "  Stream #0:3: Audio: aac\n"
            "    Metadata:\n"
            "      handler_name    : 麦克风\n"
        )
        info_one_game = (
            "  Stream #0:0: Video: h264, 1920x1080\n"
            "  Stream #0:1: Audio: aac\n"
            "    Metadata:\n"
            "      handler_name    : 游戏\n"
        )
        info_sys = (
            "  Stream #0:0: Video: h264, 1920x1080\n"
            "  Stream #0:1: Audio: aac\n"
            "    Metadata:\n"
            "      handler_name    : 电脑上所有的声音\n"
        )
        with patch.object(recorder, "run_ffmpeg", return_value=(0, info_three)):
            self.assertEqual(rrm.detect_game_track("ffmpeg.exe", self.src, {"audio": {"tracks": ["mix", "game", "mic"]}}), 1)
            # 轨数不符时静音
            self.assertIsNone(rrm.detect_game_track("ffmpeg.exe", self.src, {"audio": {"tracks": ["game"]}}))
        with patch.object(recorder, "run_ffmpeg", return_value=(0, info_one_game)):
            self.assertEqual(rrm.detect_game_track("ffmpeg.exe", self.src, {"audio": {"tracks": ["game"]}}), 0)
        with patch.object(recorder, "run_ffmpeg", return_value=(0, info_sys)):
            self.assertIsNone(rrm.detect_game_track("ffmpeg.exe", self.src, {"audio": {"tracks": ["game"]}}))
            self.assertIsNone(rrm.detect_game_track("ffmpeg.exe", self.src, {"audio": {"tracks": ["system"]}}))

    def test_encoder_waits_for_ffmpeg_slots_and_cleans_temp(self):
        before_dirs = set(Path(tempfile.gettempdir()).glob("evo-duo-seg-*"))
        payload = _fake_fmp4(8192)

        class FakeProc:
            def __init__(self, out_file: Path):
                self._out = out_file
                self.returncode = 0
                self._done = False

            def communicate(self, timeout=None):
                self._out.write_bytes(payload)
                self._done = True
                return b"", b""

            def poll(self):
                return 0 if self._done else None

            def kill(self):
                self._done = True

        # 占满两个 FFmpeg 槽位 0.25 秒后释放 确认不会直接炸房
        self.assertTrue(recorder._FFMPEG_SLOTS.acquire(blocking=False))
        self.assertTrue(recorder._FFMPEG_SLOTS.acquire(blocking=False))
        released = threading.Event()

        def release_later():
            time.sleep(0.25)
            recorder._FFMPEG_SLOTS.release()
            recorder._FFMPEG_SLOTS.release()
            released.set()

        t = threading.Thread(target=release_later, daemon=True)
        t.start()
        try:
            enc = rrm.SegmentEncoder("ffmpeg.exe", self.src, clip_start=0.0, clip_duration=60.0, game_track=None)
            with patch.object(recording_waveform, "_spawn_ffmpeg", side_effect=lambda args: FakeProc(Path(args[-1]))):
                res = enc.encode_part(0, rate=850)
            self.assertTrue(released.is_set())
            self.assertEqual(res["bytes"], payload)
            self.assertEqual(res["rate"], 850)
            self.assertIs(res["audio"], False)
            self.assertEqual(set(Path(tempfile.gettempdir()).glob("evo-duo-seg-*")) - before_dirs, set())
        finally:
            t.join(timeout=2.0)

    def test_encoder_limit_4mb_and_no_hw_fallback_message(self):
        oversized = _fake_fmp4(rrm.PART_LIMIT)

        class BigProc:
            def __init__(self, out_file: Path):
                self._out = out_file
                self.returncode = 0

            def communicate(self, timeout=None):
                self._out.write_bytes(oversized)
                return b"", b""

            def poll(self):
                return 0

            def kill(self):
                pass

        enc = rrm.SegmentEncoder("ffmpeg.exe", self.src, clip_start=0.0, clip_duration=60.0)
        with patch.object(recording_waveform, "_spawn_ffmpeg", side_effect=lambda args: BigProc(Path(args[-1]))):
            with self.assertRaisesRegex(rrm.SegmentError, "4 MB"):
                enc.encode_part(0, rate=1500)

        class FailProc:
            returncode = 1

            def communicate(self, timeout=None):
                return b"", b"Cannot load nvenc"

            def poll(self):
                return 1

            def kill(self):
                pass

        with patch.object(recording_waveform, "_spawn_ffmpeg", return_value=FailProc()):
            with self.assertRaises(rrm.SegmentError) as ctx:
                enc.encode_part(0, rate=1500)
        self.assertEqual(str(ctx.exception), rrm.NO_HW_ENCODER_MSG)

    def test_encoder_cancel_interrupts_running_ffmpeg(self):
        started = threading.Event()
        killed = threading.Event()

        class SlowProc:
            returncode = None

            def communicate(self, timeout=None):
                started.set()
                if killed.is_set():
                    self.returncode = -9
                    return b"", b""
                time.sleep(timeout or 0.1)
                raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout or 0.1)

            def poll(self):
                return self.returncode

            def kill(self):
                killed.set()
                self.returncode = -9

        cancel = threading.Event()
        enc = rrm.SegmentEncoder("ffmpeg.exe", self.src, clip_start=0.0, clip_duration=60.0, cancel=cancel)
        err_holder = []

        def run():
            try:
                with patch.object(recording_waveform, "_spawn_ffmpeg", return_value=SlowProc()):
                    enc.encode_part(0, rate=850)
            except rrm.SegmentError as exc:
                err_holder.append(exc)

        th = threading.Thread(target=run, daemon=True)
        th.start()
        self.assertTrue(started.wait(2.0))
        cancel.set()
        th.join(timeout=3.0)
        self.assertFalse(th.is_alive())
        self.assertTrue(killed.is_set())
        self.assertEqual(len(err_holder), 1)


def main():
    loader = unittest.defaultTestLoader
    suite = loader.loadTestsFromTestCase(RoomMediaTests)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
