"""长会话采集可靠性回归测试：覆盖恢复死胡同与托盘采集心跳看门狗。"""

import queue
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

import fake_game  # noqa: F401 必须先于业务模块导入，切换至临时数据目录

import capture
import evo_app
import live_collect
import wgc_capture


class _FakeClock:
    def __init__(self, start=100.0):
        self.t = float(start)

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, float(seconds))


class _FakeProc:
    def __init__(self, alive=True):
        self.alive = alive
        self.pid = 12345
        self.terminated = False
        self.killed = False
        self.joined = 0

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joined += 1

    def terminate(self):
        self.terminated = True
        self.alive = False

    def kill(self):
        self.killed = True
        self.alive = False


class LongSessionReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)

    # ---------- 1. 恢复死胡同 ----------

    def test_no_game_watch_escalates_and_resets_after_game(self):
        logs = []
        t0 = datetime(2026, 12, 20, 10, 0, 0)
        watch = live_collect.NoGameWatch(logs.append, in_front=lambda: True)
        self.assertIsNone(watch.update(True, True, 0, t0))
        self.assertEqual([watch.update(False, True, s, t0, label="wgc") for s in range(1, 180)], [None] * 179)
        self.assertEqual(watch.update(False, True, 181, t0, label="wgc"), "reset")
        self.assertTrue(all(watch.update(False, True, s, t0, label="wgc") is None for s in range(182, 361)))
        self.assertEqual(watch.update(False, True, 361, t0, label="wgc"), "restart")
        self.assertIn("重建截屏后仍未恢复", logs[-1])
        # 再次看到游戏后，下一次失联重新从 reset 开始
        self.assertIsNone(watch.update(True, True, 370, t0, label="wgc"))
        self.assertEqual([watch.update(False, True, s, t0, label="wgc") for s in range(371, 550)], [None] * 179)
        self.assertEqual(watch.update(False, True, 551, t0, label="wgc"), "reset")

    def test_collect_raises_need_restart_even_on_wgc(self):
        stop = threading.Event()
        clock = _FakeClock(0.0)
        black = np.zeros((1080, 1920, 3), dtype=np.uint8)

        class _FakeWgcCam:
            method = "wgc"
            label = "只抓 Apex 的窗口"
            width, height = 1920, 1080
            dark = False

            def grab(self, new_frame_only=True):
                return black

            def reset(self, why):
                pass

            def release(self):
                pass

            def summary(self):
                return "截屏用了 只抓 Apex 的窗口"

        fake_in_match = SimpleNamespace(
            active=True, saw_game=False, ending=None, state=None, votes=0,
            checks=0, top_reads=0, name_reads=0, done=False, hud=None,
            started=None, legend=None, tops=[], pending=False, _knock_muted=False,
            update=lambda *a, **kw: None, stop=lambda *a, **kw: None,
            replay_hud_frame=lambda *a, **kw: None, note_calibration_alive=lambda *a, **kw: None,
        )
        fake_det = SimpleNamespace(
            lang="zh-CN", locked=True, choice="zh-CN", detectors={"zh-CN": SimpleNamespace()},
            cfg={"screens": {}}, missing=[], looked_alike=0, unchanged=0,
            use_choice=lambda *a: None, set_roi_overrides=lambda *a: None, detect=lambda _f: None,
        )
        logs = []
        with mock.patch.object(live_collect.wgc_capture, "GameCamera", return_value=_FakeWgcCam()), \
                mock.patch.object(live_collect, "GameScreens", return_value=fake_det), \
                mock.patch.object(live_collect, "InMatchWatcher", return_value=fake_in_match), \
                mock.patch.object(live_collect, "NoGameWatch", lambda log: SimpleNamespace(
                    update=lambda *a, **kw: "restart")), \
                mock.patch.object(live_collect, "time", clock):
            with self.assertRaises(capture.NeedRestart):
                live_collect.collect(db_path=self.tmp / "wgc_restart.db", stop=stop, log=logs.append, interval=1.0)

    def test_no_screen_warning_fires_when_stuck_in_match_but_pauses_when_alt_tabbed(self):
        clock = _FakeClock(0.0)
        black = np.zeros((1080, 1920, 3), dtype=np.uint8)
        steps = [0]
        stop = threading.Event()

        class _Cam:
            method = "dxcam"
            label = "dxcam"
            width, height = 1920, 1080
            dark = False

            def grab(self, new_frame_only=True):
                return black

            def reset(self, why):
                pass

            def release(self):
                pass

            def summary(self):
                return "截屏用了 dxcam"

        def _fg_check():
            steps[0] += 1
            if steps[0] == 1:
                return False
            if steps[0] == 2:
                clock.t += 50 * 60  # 切出 50 分钟
                return True
            if steps[0] == 3:
                clock.t += 10  # 回来后仅过 10 秒：不应误报 45 分钟告警
                return True
            if steps[0] == 4:
                clock.t += 46 * 60  # 回到前台后再过 46 分钟：应触发告警（即使 in_match.active=True 且 saw_game=False）
                return True
            stop.set()
            return True

        fake_in_match = SimpleNamespace(
            active=True, saw_game=False, ending=None, state=None, votes=0,
            checks=0, top_reads=0, name_reads=0, done=False, hud=None,
            started=None, legend=None, tops=[], pending=False, _knock_muted=False,
            update=lambda *a, **kw: None, stop=lambda *a, **kw: None,
            replay_hud_frame=lambda *a, **kw: None, note_calibration_alive=lambda *a, **kw: None,
        )
        fake_det = SimpleNamespace(
            lang="zh-CN", locked=True, choice="zh-CN", detectors={"zh-CN": SimpleNamespace()},
            cfg={"screens": {}}, missing=[], looked_alike=0, unchanged=0,
            use_choice=lambda *a: None, set_roi_overrides=lambda *a: None, detect=lambda _f: None,
        )
        logs = []
        with mock.patch.object(live_collect.wgc_capture, "GameCamera", return_value=_Cam()), \
                mock.patch.object(live_collect, "GameScreens", return_value=fake_det), \
                mock.patch.object(live_collect, "InMatchWatcher", return_value=fake_in_match), \
                mock.patch.object(live_collect.game_window.ScreenForegroundGate, "check", side_effect=_fg_check), \
                mock.patch.object(live_collect, "NoGameWatch", lambda log: SimpleNamespace(
                    update=lambda *a, **kw: None)), \
                mock.patch.object(live_collect, "time", clock):
            live_collect.collect(db_path=self.tmp / "warn.db", stop=stop, log=logs.append, interval=1.0)
        warnings = [line for line in logs if "已经 45 分钟没认出任何画面" in line]
        self.assertEqual(len(warnings), 1, logs)

    def test_grab_screen_keeps_error_timer_across_none_frames_and_clears_after_grace(self):
        clock = _FakeClock(100.0)
        built = []

        class _Flaky:
            def __init__(self):
                self.seq = []
                self.width, self.height = 1920, 1080

            def grab(self, new_frame_only=True):
                item = self.seq.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

            def release(self):
                pass

        def _open_screen(log=None, restart=True):
            cam = _Flaky()
            built.append(cam)
            return cam, {"截法": "dxcam"}

        logs = []
        cam = wgc_capture.GameCamera(logs.append, prefer=lambda: wgc_capture.SCREEN,
                                     clock=clock.monotonic, open_screen=_open_screen,
                                     open_mss=lambda: _Flaky())
        err = RuntimeError("access lost")
        # 间歇性 None（无新帧）穿插报错，满 5s 仍应重建
        built[0].seq = [err, None, err, None, err]
        for t in (100.0, 101.0, 102.5, 104.0, 105.5):
            clock.t = t
            try:
                cam.grab()
            except RuntimeError:
                pass
        self.assertEqual(len(built), 2, logs)
        self.assertTrue(cam.dxcam_rebuilt)

        # 单次偶发错误后静帧无错满 5s，应清零计时
        built[1].seq = [err, None, None]
        clock.t = 200.0
        with self.assertRaises(RuntimeError):
            cam.grab()
        self.assertEqual(cam.screen_error_since, 200.0)
        clock.t = 202.0
        cam.grab()
        self.assertEqual(cam.screen_error_since, 200.0)
        clock.t = 205.5
        cam.grab()
        self.assertIsNone(cam.screen_error_since)

    def test_recorder_restarted_resets_after_stable_run(self):
        logs = []
        clock = _FakeClock(10.0)
        rec = evo_app.Recorder(logs.append)
        proc = _FakeProc(alive=True)
        rec._proc = proc
        rec._restarted = True
        rec._proc_started_at = 10.0
        q = queue.Queue()
        q.put(("heartbeat", 315.0))
        proc.alive = False
        clock.t = 10.0 + evo_app.RESTART_STABLE_SECONDS + 5
        with mock.patch.object(evo_app.time, "monotonic", clock.monotonic):
            rec._read(proc, q, {"saved": 0})
        self.assertFalse(rec._restarted)

    # ---------- 2. 心跳看门狗 ----------

    def test_queue_status_heartbeat_skips_status_event(self):
        q = queue.Queue()
        st = evo_app._QueueStatus(q)
        st["heartbeat"] = 1.0
        st["heartbeat"] = 26.0
        st["saved"] = 1
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        self.assertEqual(events, [("heartbeat", 1.0), ("heartbeat", 26.0), ("status", "saved", 1)])

    def test_recorder_heartbeat_startup_grace_hang_restart_and_backoff(self):
        logs = []
        clock = _FakeClock(100.0)
        rec = evo_app.Recorder(logs.append, heartbeat_timeout=120, heartbeat_grace=180)
        p1 = _FakeProc(alive=True)
        p2 = _FakeProc(alive=True)
        rec._proc = p1
        rec._stop = threading.Event()
        rec._proc_started_at = 100.0
        rec._last_heartbeat = None

        with mock.patch.object(evo_app.time, "monotonic", clock.monotonic), \
                mock.patch.object(rec, "_start_collect", side_effect=lambda: setattr(rec, "_proc", p2)):
            # 启动宽限期内不误杀
            clock.t = 250.0
            rec._check_heartbeat()
            self.assertIs(rec._proc, p1)
            self.assertFalse(p1.terminated)

            # 收到心跳后进入运行期超时检测
            rec._last_heartbeat = 250.0
            clock.t = 360.0
            rec._check_heartbeat()
            self.assertIs(rec._proc, p1)

            # 超过 120s 无心跳 -> 告警 + 结束 + 立即重启一次
            clock.t = 371.0
            rec._check_heartbeat()
            self.assertTrue(p1.terminated)
            self.assertIs(rec._proc, p2)
            self.assertTrue(rec._restarted)
            self.assertTrue(any("可能卡住" in line for line in logs), logs)

            # 重启后未稳定又卡住 -> 60s 退避，不无限紧循环
            rec._proc_started_at = 371.0
            rec._last_heartbeat = 380.0
            clock.t = 505.0
            rec._check_heartbeat()
            self.assertTrue(p2.terminated)
            self.assertIsNone(rec._proc)
            self.assertEqual(rec._last_error, 505.0)
            self.assertTrue(any("60 秒后重试" in line for line in logs), logs)

            # 刚被终止的卡死子进程延迟发出 error/restart 不得覆盖新状态
            stale_q = queue.Queue()
            stale_q.put(("error", "late crash"))
            stale_q.put(("restart", "late restart"))
            rec._last_error = 123.0
            rec._restarted = False
            rec._read(p2, stale_q, {"saved": 0})
            self.assertEqual(rec._last_error, 123.0)
            self.assertFalse(rec._restarted)

    def test_recorder_loop_does_not_clear_restarted_when_heartbeat_stale(self):
        logs = []
        clock = _FakeClock(500.0)
        rec = evo_app.Recorder(logs.append, heartbeat_timeout=120, heartbeat_grace=180)
        hung = _FakeProc(alive=True)
        rec._proc = hung
        rec._stop = threading.Event()
        rec._restarted = True
        rec._proc_started_at = 100.0  # 已超过 RESTART_STABLE_SECONDS (300s)
        rec._last_heartbeat = 150.0   # 但距今已 350s 无心跳 -> 已卡死

        def _fake_wait(_timeout):
            rec._quit.set()
            return True

        rec._wake.wait = _fake_wait
        with mock.patch.object(evo_app, "game_running", return_value=True), \
                mock.patch.object(evo_app.time, "monotonic", clock.monotonic), \
                mock.patch.object(rec, "_watch_screen"):
            rec._loop()
        self.assertTrue(hung.terminated)
        self.assertEqual(rec._last_error, 500.0)
        self.assertTrue(rec._restarted)


def main():
    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(LongSessionReliabilityTests)).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
