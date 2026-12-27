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

import recorder
import recording_alignment_media as media
from recording_alignment import AlignmentError, Event, Sound, compare, energy, events, sound_offset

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


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Alignment)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
