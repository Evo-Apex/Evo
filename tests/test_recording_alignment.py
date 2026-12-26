"""双人复盘的公共事件、声音、时间方向、偏移冲突和合成 MP4。"""

import json
import subprocess
import time
import unittest
from dataclasses import replace
from datetime import timedelta
from threading import Event as Stop
from unittest.mock import patch

import numpy as np

from fake_game import _TEMP
from test_recordings_page import NOW, make_recording

import app_shell
import recorder
import recording_alignment_media as media
import recording_duo_ext as duo_ext
from recording_alignment import (AlignmentError, Event, EvidenceError, Sound, candidate_shifts, compare, energy,
                                 events, sound_offset)

# Windows 临时目录可能含 8.3 短名。和面板一样，传给分析器前先解析成完整路径。
RECORDING_DIR = _TEMP.resolve()


def feed(shift=0):
    return [Event("feed", t - shift, bits) for t, bits in [(5, 0xAAAAAAAAAAAA), (15, 0x555555555555)]]


def fixture(path, shift, size, fps, seconds, color, times=(5, 15)):
    """两种底色的独立录像，通知栏笔画按已知媒体时间出现。仅测试用完整 FFmpeg。"""
    boxes = []
    for j, t in enumerate(times):
        for k in range(24):
            x = 1520 + (j % 2) * 126 + k * 4
            boxes.append(f"drawbox=x={x}:y=114:w=2:h=10:color=white:t=fill:enable='between(t,{t-shift},{t+2-shift})'")
    src = f"color={color}:s=1920x1080:r={fps}:d={seconds}," + ",".join(boxes)
    subprocess.run([recorder.find_ffmpeg(), "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                    "-vf", f"scale={size}", "-an", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "3", path],
                   check=True, timeout=60)


def source(path):
    return media.source(path, json.loads(path.with_suffix(".json").read_text(encoding="utf-8")), media.revision(path))


class Alignment(unittest.TestCase):
    def test_direction(self):
        for shift in (0, 1.375, -1.375):
            self.assertAlmostEqual(compare(feed(), feed(shift))[0], shift)
        self.assertEqual(compare(feed(), feed(), Sound(-.12, True))[0], 0)
        self.assertEqual(compare(feed(), feed(), Sound(1, True)), (0, "画面"))

    def test_audio(self):
        rng = np.random.default_rng(43)
        data = rng.integers(0, 200, 7500, dtype="u1")
        self.assertIsNone(sound_offset(energy(bytes(480000)), data))
        self.assertIsNone(sound_offset(data, rng.permutation(data)))
        self.assertIsNone(sound_offset(data, np.roll(data, 530)))
        self.assertEqual(sound_offset(data, np.roll(data, 30)), Sound(-.12, True))
        other = np.roll(data, -94).copy()
        other[:2000] = rng.permutation(other[:2000])
        self.assertAlmostEqual(sound_offset(data, other).offset, .376)

    def test_hud(self):
        # 灰度拼图，画面不同但计时器和人数变化一致。遮住人数图标时不认人数。
        frames = np.zeros((180, 68, 360), dtype="u1")
        rng = np.random.default_rng(75)
        for i in range(6):
            frames[i*30:(i+1)*30, 7:25, 83:101] = rng.choice([0, 240], size=(18, 18))
        for i in range(2):
            frames[i*90:(i+1)*90, 20:31, 321:341] = rng.choice([0, 240], size=(11, 20))
        self.assertEqual({e.kind for e in events(frames)}, {"ring"})
        frames[:, 19:26, 316:320] = 220
        found = events(frames)
        self.assertEqual({e.kind for e in found}, {"ring", "players"})
        self.assertEqual(compare(found, found), (0, "画面"))
        self.assertRaises(AlignmentError, compare, found, found[:1])

    def test_tracks(self):
        video = "Stream #0:0: Video: h264, yuv420p, 1920x1080"
        tracks = "".join(f"\nStream #0:{i}: Audio: aac\n  handler_name : {tag}" for i, tag in enumerate(["混音", "游戏", "麦克风"], 1))
        self.assertEqual(media._probe(video + tracks, 1)[1], 1)
        for info, index in [(video, 0), (video + tracks, None), (video + tracks, 0),
                            (video + tracks.replace("游戏", "电脑上所有的声音"), 1), (video + tracks * 2, 1)]:
            self.assertIsNone(media._probe(info, index)[1])

    def test_conflict(self):
        ticks = [Event("ring", t, int(str(t) * 24, 16)) for t in range(4, 10)]
        repeats = [Event("ring", t, 42) for t in range(4, 10)]
        for left, right, sound in [(repeats, repeats, Sound(0, True)), (ticks, ticks, None), (ticks, ticks, Sound(.6, True)), (feed(), [], Sound(0, True)),
                                   (feed(), feed()[:1], None), (feed(), [Event("players", e.time, e.bits) for e in feed()], None),
                                   (feed(), [feed()[0], feed(.4)[1]], Sound(0, True))]:
            with self.assertRaises(AlignmentError):
                compare(left, right, sound)
        self.assertEqual(compare(ticks, ticks, Sound(-.12, True))[0], 0)
        # 短复核出现竞争通知时，必须继续完整解码。
        with self.assertRaisesRegex(AlignmentError, "重复"):
            compare(ticks + feed(), ticks + feed() + [feed(.3)[0]], Sound(0, True), early=True)
        self.assertEqual(compare(ticks + feed(), ticks + feed(), Sound(0, True), early=True)[0], 0)
        self.assertEqual(compare(ticks + feed()[:1], ticks + feed()[:1])[0], 0)

    def test_windows(self):
        a = media.Source(None, (), 100, 365, None)
        b = replace(a, start=125, duration=340)
        self.assertEqual(media.windows(a, b, 65, 300), [(65, 40, 30), (335, 310, 30)])
        self.assertEqual(media.windows(a, b, 0, 90), [(25, 0, 30), (60, 35, 30)])
        with self.assertRaises(AlignmentError):
            media.windows(a, b, 66, 300)
        with self.assertRaises(AlignmentError):
            media.windows(a, b, 0, 301)
        worker = media.Analysis("ffmpeg", Stop())
        with (patch.object(media, "revision", return_value=()),
              patch.object(worker, "_run", return_value=((1920, 1080), None)),
              patch.object(worker, "_picture", return_value=feed())):
            self.assertEqual(worker.run(a, b, 0, 55)["offset"], 25)
            with self.assertRaisesRegex(AlignmentError, "不足 30"):
                worker.run(a, b, 0, 54.999)
            with patch.object(worker, "_picture", side_effect=lambda src, size, t, n: feed(.1 if src == b and t > 0 else 0)):
                with self.assertRaisesRegex(AlignmentError, "首尾"):
                    worker.run(a, b, 0, 90)

    def test_local_fallback(self):
        a = media.Source(None, (), 100, 120, 0)
        worker = media.Analysis("ffmpeg", Stop())
        with (patch.object(media, "revision", return_value=()),
              patch.object(worker, "_run", return_value=((1920, 1080), 0)),
              patch.object(worker, "_sound", return_value=np.random.default_rng(1).integers(0, 50, 7500)),
              patch.object(worker, "_picture", side_effect=lambda src, size, t, n: feed() if n == 30 else []) as read):
            self.assertEqual(worker.run(a, replace(a, start=92.6), 0, 90)["offset"], -7.4)
            self.assertEqual([c.args[-1] for c in read.call_args_list], [10, 10, 30, 30] * 2)

    def test_cancel_timeout(self):
        stop = Stop()
        stop.set()
        with self.assertRaisesRegex(AlignmentError, "取消"):
            media.Analysis("ffmpeg", stop).check()
        with self.assertRaisesRegex(AlignmentError, "超时"):
            media.Analysis("ffmpeg", Stop(), timeout=0).check()

    def test_process_cleanup(self):
        # 在子进程真正启动后才取消或超时。两条路径都要 kill 并收完管道。
        for cancel in (True, False):
            worker = media.Analysis("ffmpeg", Stop())
            video = make_recording(RECORDING_DIR, NOW, f"取消{cancel}", 90)
            src = media.Source(video, media.revision(video), 0, 90, None)
            with patch.object(media.recording_waveform, "_spawn_ffmpeg") as spawn:
                proc = spawn.return_value.__enter__.return_value
                proc.poll.return_value = None

                def wait(timeout=None):
                    if timeout is None:
                        return b"", b""
                    if cancel:
                        worker.cancel.set()
                    else:
                        worker.deadline = 0
                    raise subprocess.TimeoutExpired("ffmpeg", timeout)

                proc.communicate.side_effect = wait
                with self.assertRaisesRegex(AlignmentError, "取消" if cancel else "超时"):
                    worker._run(src)
                proc.kill.assert_called_once()
                self.assertEqual(proc.communicate.call_count, 2)

    def test_mp4(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("生成合成 MP4 需要带 libx264 的 FFmpeg")
        a = make_recording(RECORDING_DIR, NOW, "A", 45)
        b = make_recording(RECORDING_DIR, NOW - timedelta(seconds=7), "B", 50)
        fixture(a, 0, "1920:1080", 30, 45, "navy")
        fixture(b, -7.4, "1280:720", 24, 50, "maroon")
        worker = media.Analysis(exe, Stop())
        before = time.monotonic()
        result = worker.run(source(a), source(b), 1.2, 30)
        print("合成录像 30 秒", result, f"{time.monotonic() - before:.3f} 秒")
        self.assertAlmostEqual(result["offset"], -7.4, delta=.05)
        self.assertEqual(result["method"], "画面")
        self.assertAlmostEqual(worker.run(source(b), source(a), 9, 30)["offset"], 7.4, delta=.05)

    def test_external_anchor_alignment_synthetic_mp4(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("生成合成 MP4 需要带 libx264 的 FFmpeg")
        a = make_recording(RECORDING_DIR, NOW, "ExtA", 45)
        b = make_recording(RECORDING_DIR, NOW - timedelta(seconds=7), "ExtB", 50)
        fixture(a, 0, "1920:1080", 30, 45, "navy")
        fixture(b, -7.4, "1280:720", 24, 50, "maroon")
        b.with_suffix(".json").unlink()
        a_src = source(a)
        b_src = media.source_external(b, media.revision(b, has_sidecar=False), None)
        self.assertIsNone(b_src.start)
        worker = media.Analysis(exe, Stop())
        # 此处有意为之 分别从 +8 秒与 -7 秒偏差的粗略锚点收敛到真实偏移 -7.4 秒
        res_plus = worker.run(a_src, b_src, 1.2, 30, anchor_offset=0.6)
        self.assertAlmostEqual(res_plus["offset"], -7.4, delta=.05)
        self.assertEqual(res_plus["method"], "画面")
        res_minus = worker.run(a_src, b_src, 1.2, 30, anchor_offset=-14.4)
        self.assertAlmostEqual(res_minus["offset"], -7.4, delta=.05)
        self.assertEqual(res_minus["method"], "画面")
        with self.assertRaises((EvidenceError, media.CoverageError)):
            worker.run(a_src, b_src, 1.2, 30, anchor_offset=25.0)

    def test_anchor_unit_and_ambiguity(self):
        # candidate_shifts 聚合 权重 与去重
        left = [Event("feed", 5.0, 0xAAAAAAAAAAAA), Event("feed", 15.0, 0x555555555555)]
        right = [Event("feed", 12.4, 0xAAAAAAAAAAAA), Event("feed", 22.4, 0x555555555555),
                 Event("feed", 12.41, 0xAAAAAAAAAAAA)]
        peaks = candidate_shifts(left, right, -15.0, 5.0)
        self.assertTrue(peaks)
        self.assertAlmostEqual(peaks[0], -7.4, delta=0.05)
        self.assertEqual(candidate_shifts([], right, -5, 5), [])

        # source_external 缺失或非法 meta 时 start 必须是 None
        video = make_recording(RECORDING_DIR, NOW, "ExtMeta", 45)
        stamp = media.revision(video, has_sidecar=False)
        with patch.object(recorder, "mp4_duration", return_value=45.0):
            self.assertIsNone(media.source_external(video, stamp, None).start)
            self.assertIsNone(media.source_external(video, stamp, {"started": "bad"}).start)
            valid_meta = json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertIsNotNone(media.source_external(video, stamp, valid_meta).start)
            # 传独立 video_stamp 与 sidecar_stamp 时应打包为二元组
            vid_stamp = media.revision(video, has_sidecar=False)[0]
            side_stamp = media.revision(video, has_sidecar=True)[1]
            packed = media.source_external(video, vid_stamp, valid_meta, sidecar_stamp=side_stamp)
            self.assertEqual(packed.revision, (vid_stamp, side_stamp))
        with patch.object(recorder, "mp4_duration", return_value=None):
            with self.assertRaises(AlignmentError):
                media.source_external(video, stamp, None)

        a = media.Source(None, (), 100.0, 120.0, None)
        b_ext = media.Source(None, (), None, 120.0, None)
        with self.assertRaises(AlignmentError):
            media.windows(a, b_ext, 0, 60)

        # 首尾偏移冲突超过 40ms 时拒绝
        worker = media.Analysis("ffmpeg", Stop())
        with (patch.object(media, "revision", return_value=()),
              patch.object(worker, "_run", return_value=((1920, 1080), None)),
              patch.object(worker, "_picture", side_effect=lambda src, size, t, n: (
                  feed(0) if src == a else feed(0.1 if t > 10 else 0.0)))):
            with self.assertRaisesRegex(EvidenceError, "首尾"):
                worker.run(a, b_ext, 0, 90, anchor_offset=0.0)

        # 两组不同峰都通过校验时拒绝歧义
        ambig_a = [Event("feed", 5.0, 0xAAAAAAAAAAAA), Event("feed", 15.0, 0x555555555555)]
        ambig_b = [Event("feed", 10.0, 0xAAAAAAAAAAAA), Event("feed", 20.0, 0x555555555555),
                   Event("feed", 14.0, 0xAAAAAAAAAAAA), Event("feed", 24.0, 0x555555555555)]
        with (patch.object(media, "revision", return_value=()),
              patch.object(worker, "_run", return_value=((1920, 1080), None)),
              patch.object(worker, "_picture", side_effect=lambda src, size, t, n: ambig_a if src == a else ambig_b)):
            with self.assertRaisesRegex(EvidenceError, "冲突匹配"):
                worker.run(a, b_ext, 0, 30, anchor_offset=-5.0)

        # 无匹配事件时拒绝
        with (patch.object(media, "revision", return_value=()),
              patch.object(worker, "_run", return_value=((1920, 1080), None)),
              patch.object(worker, "_picture", return_value=[])):
            with self.assertRaisesRegex(EvidenceError, "未找到足够"):
                worker.run(a, b_ext, 0, 30, anchor_offset=0.0)

    def test_pick_file_filter_and_lock(self):
        self.assertEqual(app_shell._build_filter_str((("MP4 视频 (*.mp4)", "*.mp4"),)),
                         "MP4 视频 (*.mp4)\0*.mp4\0\0")
        combo = (("MP4 视频与复盘包 (*.mp4;*.zip)", "*.mp4;*.zip"), ("所有文件 (*.*)", "*.*"))
        self.assertEqual(app_shell._build_filter_str(combo),
                         "MP4 视频与复盘包 (*.mp4;*.zip)\0*.mp4;*.zip\0所有文件 (*.*)\0*.*\0\0")
        self.assertEqual(app_shell._build_filter_str(()), "")
        app_shell._PICK_LOCK.acquire()
        try:
            self.assertIsNone(app_shell.pick_file())
        finally:
            app_shell._PICK_LOCK.release()
        with patch.object(app_shell, "_pick_file_dialog", return_value=None) as mocked:
            self.assertIsNone(app_shell.pick_file(start=str(RECORDING_DIR)))
            mocked.assert_called_once()

    def test_external_registry(self):
        duo_ext.clear()
        self.addCleanup(duo_ext.clear)
        video = make_recording(RECORDING_DIR, NOW, "RegTest", 40)
        cleaned = []
        with patch.object(recorder, "mp4_duration", return_value=40.0):
            info = duo_ext.register(video, scope=("db1", 1), cleanup=lambda: cleaned.append("done"))
            self.assertEqual(set(info.keys()), {"ext_id", "name", "duration", "has_meta", "is_pack"})
            self.assertNotIn(str(RECORDING_DIR), info["name"])
            self.assertTrue(info["has_meta"])
            self.assertIs(info["is_pack"], False)
            self.assertIsNone(duo_ext.resolve(info["ext_id"], scope=("db1", 2)))
            entry = duo_ext.resolve(info["ext_id"], scope=("db1", 1))
            self.assertIsNotNone(entry)
            self.assertEqual(duo_ext.entry_revision(entry), (entry.stamp, entry.sidecar_stamp))
            pack_info = duo_ext.register(video, display_name="分享包.zip", is_pack=True, meta={"pack": 1})
            self.assertEqual(pack_info["name"], "分享包.zip")
            self.assertIs(pack_info["is_pack"], True)
            self.assertIs(pack_info["has_meta"], False)
            pack_entry = duo_ext.resolve(pack_info["ext_id"])
            self.assertIsNotNone(pack_entry)
            self.assertEqual(pack_entry.meta, {"pack": 1})
            for bad in (r"\\server\share\a.mp4", r"\\?\C:\a.mp4", r"relative\a.mp4", r"C:\a\..\b.mp4"):
                with self.assertRaises(duo_ext.ExternalVideoError):
                    duo_ext.register(bad)
            self.assertEqual(duo_ext.release(info["ext_id"]), 1)
            self.assertEqual(cleaned, ["done"])
            self.assertIsNone(duo_ext.resolve(info["ext_id"]))
            # 验证 LRU 淘汰时在锁外执行清理回调
            duo_ext.clear()
            evicted = []
            ids = []
            for idx in range(duo_ext.MAX_ENTRIES + 2):
                def make_cb(i):
                    def cb():
                        self.assertTrue(duo_ext._LOCK.acquire(blocking=False))
                        duo_ext._LOCK.release()
                        evicted.append(i)
                    return cb
                ids.append(duo_ext.register(video, cleanup=make_cb(idx))["ext_id"])
            self.assertEqual(evicted, [0, 1])
            self.assertIsNone(duo_ext.resolve(ids[0]))
            self.assertIsNone(duo_ext.resolve(ids[1]))
            self.assertIsNotNone(duo_ext.resolve(ids[-1]))
        with patch.object(recorder, "mp4_duration", return_value=20.0):
            with self.assertRaises(duo_ext.ExternalCoverageError):
                duo_ext.register(video)
        with patch.object(recorder, "mp4_duration", return_value=None):
            with self.assertRaises(duo_ext.ExternalVideoError):
                duo_ext.register(video)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Alignment)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
