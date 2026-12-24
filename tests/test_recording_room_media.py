"""复盘片段的起止画面、音轨隔离、分块、取消和双向同步。"""

import hashlib
import shutil
import subprocess
import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fake_game import _TEMP

import recorder
import recording_room_media as media
from recording_alignment import AlignmentError
from test_recording_alignment import NOW, make_recording, source


class Transfer(unittest.TestCase):
    def test_limits(self):
        clip = media.Clip(threading.Event())
        path = _TEMP / "part.mp4"
        path.write_bytes(b"1234")
        clip.info = dict(size=4)
        clip.path = path
        for start, length in [(0, 0), (1, 1), (-1, 1), (0, 5), (0, -1)]:
            self.assertRaises(AlignmentError, clip.read, start, length)
        self.assertEqual(clip.read(0, 3), b"123")
        self.assertRaises(AlignmentError, clip.read, 0, 3)
        self.assertEqual(clip.read(3, 1), b"4")
        self.assertTrue(clip.done.is_set())
        self.assertRaises(AlignmentError, clip.read, 4, 1)

    def test_encoder_failures(self):
        self.assertIn("FFmpeg", media.failure(b"No such filter"))
        self.assertIn("FFmpeg", media.failure(b"Unknown encoder"))
        self.assertIn("资源", media.failure(b"out of memory"))
        self.assertIn("驱动", media.failure(b"Error while opening encoder"))
        clip = media.Clip(threading.Event())
        self.assertRaises(AlignmentError, clip.prepare, None, None, 0, 30)
        with patch.object(clip, "_encode", return_value=False) as run:
            src = source_fixture()
            for _ in media.ENCODERS:
                clip.prepare("ffmpeg", src, 0, 30)
                clip.thread.join(2)
            self.assertRaises(AlignmentError, clip.prepare, "ffmpeg", src, 0, 30)
            self.assertEqual(run.call_count, len(media.ENCODERS))

    def test_cancel(self):
        clip = media.Clip(threading.Event())
        started = threading.Event()
        children = []

        def spawn(args):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            children.append((child, Path(args[-1])))
            started.set()
            return child

        with patch.object(media.recording_waveform, "_spawn_ffmpeg", spawn):
            clip.prepare("ffmpeg", source_fixture(), 0, 30)
            self.assertTrue(started.wait(3))
            clip.cancel.set()
            clip.thread.join(3)
        self.assertFalse(clip.thread.is_alive())
        child, path = children[0]
        self.assertIsNotNone(child.poll())
        self.assertFalse(path.parent.exists())
        self.assertIsNone(clip.info)

    def test_clip(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("合成片头片尾标记需带 libx264 的完整 FFmpeg")
        path = make_recording(_TEMP.resolve(), NOW, "range", 32)
        # 24 fps 的第 18 帧和第 739 帧是白色。只允许 [0.750001, 30.750001) 内的黑帧。
        image = "color=black:s=320x180:r=24:d=32,drawbox=c=white:t=fill:enable='lt(n,19)+gte(n,739)'"
        subprocess.run([exe, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", image,
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=32",
                        "-map", "0:v", "-map", "1:a", "-map", "1:a", "-map", "1:a",
                        "-metadata", "title=private", "-metadata:s:v:0", "handler_name=private",
                        *recorder.track_title_args(["mix", "game", "mic"]),
                        "-c:v", "libx264", "-c:a", "aac", path], check=True, timeout=45)
        for track in (None, 1):
            src = replace(source(path), game=track)
            clip = media.Clip(threading.Event())
            with patch.object(media, "ENCODERS", ("libx264",)):
                try:
                    while (info := clip.prepare(exe, src, .750001, 30)).get("preparing"):
                        time.sleep(.1)
                    out = _TEMP / "result.mp4"
                    with out.open("wb") as f:
                        while clip.offset < info["size"]:
                            f.write(clip.read(clip.offset, min(media.BLOCK, info["size"] - clip.offset)))
                finally:
                    clip.cancel.set()
                    clip.thread.join(3)
            self.assertFalse(clip.path.exists())
            self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), info["hash"])
            self.assertAlmostEqual(recorder.mp4_duration(out), 30, delta=.04)
            result = subprocess.run([exe, "-nostdin", "-hide_banner", "-i", out, "-vf", "scale=8:8",
                                     "-an", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
                                    capture_output=True, check=True, timeout=30)
            log = result.stderr.split(b"Stream mapping:")[0]
            self.assertNotIn(b"private", log)
            self.assertIn(b"start: 0.000000", log)
            self.assertEqual(log.count(b"Video:"), 1)
            self.assertEqual(log.count(b"Audio:"), int(track is not None))
            self.assertGreaterEqual(len(result.stdout), 899 * 64)
            self.assertLess(max(result.stdout), 15)

    def test_segment_grid(self):
        for duration in (30, 30.001, 31.999999, 90, 180, 299.987654, 300):
            start, index = 0, 0
            while start < duration:
                lo, hi = media.segment(index, duration)
                self.assertEqual(lo, start)
                self.assertLessEqual(hi, duration)
                self.assertGreaterEqual(hi - lo, .399999)
                if hi < duration:
                    self.assertAlmostEqual((hi-lo)*30, 96 if index else 48)
                    self.assertAlmostEqual((hi-lo)*48000/1024, 150 if index else 75)
                start, index = hi, index + 1
            self.assertRaises(AlignmentError, media.segment, index, duration)
        for index in (-1, True, 1.2, None, 95):
            self.assertRaises(AlignmentError, media.segment, index, 300)

    def test_fragments(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("合成分段需带 libx264 的完整 FFmpeg")
        path = make_recording(_TEMP.resolve(), NOW, "fragment", 33)
        subprocess.run([exe, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "color=blue:s=320x180:r=24:d=33", "-f", "lavfi", "-i", "anullsrc=r=48000:d=33",
                        "-c:v", "libx264", "-c:a", "aac", path], check=True, timeout=30)
        for index, track in ((0, 0), (1, 0), (9, 0), (1, None)):
            lo, hi = media.segment(index, 30.543211)
            src = replace(source(path), game=track)
            part = (media.RATES[index % 4], not lo, hi == 30.543211)
            clip = media.Clip(threading.Event(), part)
            start = round(.750001 + lo, 6)
            args = media.command(exe, src, start, hi-lo, "libx264", path, part)
            if track is not None:
                audio = args[args.index("-af")+1]
                left = round((start-int(start))*1e6)
                right = left + round((hi-lo)*1e6)
                self.assertIn(f"start={left+1000*part[1]}us:end={right-1000*part[2]}us", audio)
            with patch.object(media, "ENCODERS", ("libx264",)):
                clip.prepare(exe, src, start, hi-lo)
                clip.thread.join(10)
            self.assertFalse(clip.thread.is_alive())
            self.assertTrue(clip.info, clip.error)
            self.assertEqual(hashlib.sha256(clip.encoded).hexdigest(), clip.info["hash"])
            self.assertLess(clip.encoded.index(b"moov"), clip.encoded.index(b"moof"))
            out = _TEMP / "single.mp4"
            out.write_bytes(clip.encoded)
            result = subprocess.run([exe, "-v", "error", "-xerror", "-i", out, "-vf", "scale=8:8",
                                     "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                                    capture_output=True, check=True, timeout=20)
            self.assertAlmostEqual(len(result.stdout) / 192 / 30, hi-lo, delta=.05)
            self.assertGreater(min(result.stdout[2::3]), 220)
            self.assertEqual(b"mp4a" in clip.encoded, track is not None)
            if track is not None:
                pcm = subprocess.check_output([exe, "-v", "error", "-i", out, "-vn", "-ac", "1",
                                               "-f", "s16le", "pipe:1"], timeout=20)
                self.assertAlmostEqual(len(pcm)/96000, hi-lo, delta=.024)

    def test_peer_js(self):
        """test_recording_peer.js 直接测试 recording_peer.js 和 recording_sync.js。"""
        if not shutil.which("node"):
            self.skipTest("未安装 Node.js")
        subprocess.run(["node", "--test", Path(__file__).with_name("test_recording_peer.js")],
                       check=True, timeout=30)


def source_fixture():
    from recording_alignment_media import Source, revision

    path = make_recording(_TEMP.resolve(), NOW, "worker", 60)
    return Source(path, revision(path), 0, 60, None)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
