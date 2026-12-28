"""长会话采集可靠性回归测试：覆盖恢复死胡同、心跳看门狗、自动校准退化、OCR/SQLite 容错、小窗容忍、连续仅经验值页去重与击杀缓存上限。"""

import ctypes
import queue
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

import fake_game  # noqa: F401 必须先于业务模块导入，切换至临时数据目录

import capture
import evo_app
import game_window
import live_collect
import match_recording
import modes
import ocr
import post_match
import storage
import ui_calibration.live_auto as live_auto
from ui_calibration.models import CalibrationProfile, FieldCalibration
from ui_calibration.profile_store import ProfileStore
from ui_calibration.resolver import FAILURE_THRESHOLD, PAGE_FINGERPRINTS, RoiResolver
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


def _xp_reading(rp_delta, placement, kills=1, assists=0, tier="白银", division="II", progress=200):
    return {
        "rp_delta": rp_delta,
        "rp_shown": rp_delta,
        "placement": placement,
        "kills": kills,
        "assists": assists,
        "rank_tier": tier,
        "rank_division": division,
        "rank_progress": progress,
        "raw": {},
    }


def _make_profile(profile_id, page_type, fields, *, resolution=(2560, 1440), language="zh-CN",
                  game_aspect=16 / 9, source="auto"):
    now = datetime(2026, 12, 20, 12, 0, 0).isoformat()
    return CalibrationProfile(
        profile_id=profile_id,
        page_type=page_type,
        resolution=resolution,
        language=language,
        official_fingerprint=PAGE_FINGERPRINTS[page_type](language),
        source=source,
        verified=True,
        fields={name: FieldCalibration(name, roi, roi, source=source, verified=True) for name, roi in fields.items()},
        created_at=now,
        updated_at=now,
        game_aspect=game_aspect,
        content_rect=(0, 0, resolution[0], resolution[1]),
    )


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
            spectator_view=False, skip_highlight_frame=False,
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

        resume_warn_count = [None]
        orig_sleep = clock.sleep

        def _advancing_sleep(seconds):
            orig_sleep(seconds)
            if steps[0] == 1:
                clock.t += 50 * 60  # 切出暂停期间流逝 50 分钟
            elif steps[0] == 2:
                clock.t += 10  # 回到前台后过 10 秒
            elif steps[0] == 3:
                resume_warn_count[0] = sum("已经 45 分钟没认出任何画面" in line for line in logs)
                clock.t += 46 * 60  # 回到前台后再过 46 分钟（即使 in_match.active=True 且 saw_game=False）

        clock.sleep = _advancing_sleep

        def _fg_check():
            steps[0] += 1
            if steps[0] == 1:
                return False
            if steps[0] <= 4:
                return True
            stop.set()
            return True

        fake_in_match = SimpleNamespace(
            active=True, saw_game=False, ending=None, state=None, votes=0,
            checks=0, top_reads=0, name_reads=0, done=False, hud=None,
            started=None, legend=None, tops=[], pending=False, _knock_muted=False,
            spectator_view=False, skip_highlight_frame=False,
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
                mock.patch.object(live_collect.game_window.ScreenForegroundGate, "pause_description",
                                  return_value="前台 chrome.exe，占比 100%×100%"), \
                mock.patch.object(live_collect, "NoGameWatch", lambda log: SimpleNamespace(
                    update=lambda *a, **kw: None)), \
                mock.patch.object(live_collect, "time", clock):
            live_collect.collect(db_path=self.tmp / "warn.db", stop=stop, log=logs.append, interval=1.0)
        warnings = [line for line in logs if "已经 45 分钟没认出任何画面" in line]
        self.assertEqual(resume_warn_count[0], 0, logs)
        self.assertEqual(len(warnings), 1, logs)
        self.assertTrue(any("前台 chrome.exe，占比 100%×100%" in line for line in logs), logs)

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


    # ---------- 3. 自动校准失败退化 ----------

    def test_xp_and_lobby_calibration_degradation_and_aspect_reset(self):
        store = ProfileStore(self.tmp / "cal")
        xp_prof = _make_profile("xp-bad", "xp", {"xp_screen": (0.1, 0.1, 0.2, 0.1)})
        lobby_prof = _make_profile("lobby-bad", "lobby", {"lobby_panel": (0.1, 0.1, 0.2, 0.2)})
        store.save(xp_prof)
        store.save(lobby_prof)
        resolver = RoiResolver(store=store, official_first=False, clock=lambda: 0.0)
        cal = live_auto.LiveCalibrationManager(store=store, resolver=resolver, engine=None,
                                                 state_path=self.tmp / "cal_state.json", clock=lambda: 0.0)
        cal._learned_aspect = 16 / 9
        cal.target_aspect = 16 / 9

        # 经验值页：前 2 次失败不暂停，第 3 次暂停并清掉 _learned_aspect
        for i in range(FAILURE_THRESHOLD - 1):
            self.assertFalse(resolver.record_result(("xp-bad",), False, revision=resolver.revision))
        # 读对一次会清零连续失败
        self.assertFalse(resolver.record_result(("xp-bad",), True, revision=resolver.revision))
        for i in range(FAILURE_THRESHOLD - 1):
            self.assertFalse(resolver.record_result(("xp-bad",), False, revision=resolver.revision))
        self.assertTrue(resolver.record_result(("xp-bad",), False, revision=resolver.revision))
        cal.on_profile_suspended(("xp-bad",))
        self.assertIn("xp-bad", resolver.suspended_profiles)
        # 仍有 lobby-bad 支持 16/9，此时不应清掉
        self.assertIsNotNone(cal._learned_aspect)

        # lobby-bad 也停用后，已学比例应清空
        for _ in range(FAILURE_THRESHOLD):
            triggered = resolver.record_result(("lobby-bad",), False, revision=resolver.revision)
        self.assertTrue(triggered)
        cal.on_profile_suspended(("lobby-bad",))
        self.assertIsNone(cal._learned_aspect)
        self.assertIsNone(cal.target_aspect)

    def test_screen_watcher_xp_quick_skip_does_not_count_failure(self):
        reports = []
        conn = storage.connect(self.tmp / "sw.db")
        post = post_match.PostMatch(conn, log=lambda _m: None)
        watcher = live_collect.ScreenWatcher(
            engine=lambda _img, **_kw: SimpleNamespace(txts=(), scores=(), boxes=None),
            screens={"screens": {"xp": {"label": "经验值页"}}},
            xp_cfg={"still": {"seconds": 1.0, "max_reads": 3, "retry_seconds": 1.0},
                    "fields": {"progress": {}}, "numbers": {}},
            start_cfg={}, elim_cfg={}, post=post, run_dir=self.tmp,
            log=lambda _m: None, keep_all=False,
            xp_regions=lambda _f, _env, probe=False, exiting=False: {"xp_screen": (0, 0, 10, 10)},
        )
        watcher.xp_profile_ids = ("xp-1",)
        watcher.xp_profile_revision = "rev1"
        watcher.on_xp_profile = lambda ids, ok, rev=None: reports.append((ids, ok, rev))
        watcher.current = "xp"
        watcher.last = (np.zeros((100, 100, 3), dtype=np.uint8), datetime(2026, 12, 20, 12, 0, 0))
        watcher.xp_full = False
        watcher.xp_cal_ok = None  # 未在数字稳定后尝试过
        with mock.patch.object(live_collect, "read_xp", return_value=({"rp_delta": None}, ["未读全"])):
            watcher.leave()
        self.assertEqual(reports, [])
        conn.close()

    def test_screen_watcher_xp_rp_ok_but_read_xp_problems_reports_failure(self):
        reports = []
        conn = storage.connect(self.tmp / "sw_rp.db")
        self.addCleanup(conn.close)
        post = post_match.PostMatch(conn, log=lambda _m: None)
        watcher = live_collect.ScreenWatcher(
            engine=lambda _img, **_kw: SimpleNamespace(txts=(), scores=(), boxes=None),
            screens={"screens": {"xp": {"label": "经验值页"}}},
            xp_cfg={"still": {"seconds": 0.0, "max_reads": 3, "retry_seconds": 0.0},
                    "fields": {"progress": {}}, "numbers": {}},
            start_cfg={}, elim_cfg={}, post=post, run_dir=self.tmp,
            log=lambda _m: None, keep_all=False,
            xp_regions=lambda _f, _env, probe=False, exiting=False: {"xp_screen": (0, 0, 10, 10)},
        )
        watcher.xp_user_regions = True
        watcher.xp_profile_ids = ("xp-1",)
        watcher.xp_profile_revision = "rev1"
        watcher.on_xp_profile = lambda ids, ok, rev=None: reports.append((ids, ok, rev))
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        when = datetime(2026, 12, 20, 12, 0, 0)
        watcher.current = "xp"
        watcher.last = (frame, when)
        watcher.still = ((), 0.0)
        with mock.patch.object(live_collect, "numbers_snapshot", return_value=()), \
                mock.patch.object(live_collect, "numbers_moved", return_value=False), \
                mock.patch.object(live_collect, "read_rp", return_value=(40, {})), \
                mock.patch.object(live_collect, "read_xp", return_value=({"rp_delta": 40, "placement": None}, ["名次：没读到"])), \
                mock.patch.object(live_collect, "_shot", return_value=False):
            watcher._watch_xp(frame, when)
            watcher.xp_full = True  # 直接走 leave 的非 held 汇报路径
            watcher.leave()
        self.assertEqual(reports, [(("xp-1",), False, "rev1")])

    def test_collect_lobby_calibration_degradation_ranked_vs_pubs(self):
        store = ProfileStore(self.tmp / "cal_lobby")
        lobby_prof = _make_profile("lobby-p1", "lobby", {"lobby_panel": (0.1, 0.1, 0.2, 0.2)},
                                   resolution=(1920, 1080))
        store.save(lobby_prof)
        resolver = RoiResolver(store=store, official_first=False, clock=lambda: 0.0)

        def _run_lobby_sequence(events):
            clock = _FakeClock(0.0)
            black = np.zeros((1080, 1920, 3), dtype=np.uint8)
            stop = threading.Event()
            idx = [0]

            class _Cam:
                method, label, width, height, dark = "dxcam", "dxcam", 1920, 1080, False

                def grab(self, new_frame_only=True):
                    return black

                def reset(self, why):
                    pass

                def release(self):
                    pass

                def summary(self):
                    return "截屏用了 dxcam"

            seq = list(events)

            def _detect(_f):
                if idx[0] >= len(seq):
                    stop.set()
                    return None
                scr, _mode, _kind = seq[idx[0]]
                idx[0] += 1
                return scr

            class _FakeLobby:
                def __init__(self, reader, post, conn, log, on_official=None):
                    self.reader = reader
                    self.reader.cfg = {"give_up_blank_reads": 2, "max_reads": 6, "language": "zh-CN"}
                    self.post, self.conn, self.log = post, conn, log
                    self.max_reads = 6
                    self.user_regions = False
                    self.reads = self.saved = self.tries = self.blank = 0
                    self.done = self.calibrated = False

                def update(self, screen, frame, now, field_rois=None):
                    if screen != "lobby":
                        self.done = self.calibrated = False
                        self.tries = self.blank = 0
                        return
                    _scr, mode, kind = seq[idx[0] - 1]
                    if mode is not None:
                        self.post.info["mode"] = mode
                    if kind == "blank":
                        self.blank = 2
                        self.done = True
                    elif kind == "max_reads":
                        self.tries = self.max_reads
                        self.done = True
                    elif kind == "ok":
                        self.saved += 1
                        self.calibrated = True
                        self.done = True

            fake_det = SimpleNamespace(
                lang="zh-CN", locked=True, choice="zh-CN", detectors={"zh-CN": SimpleNamespace(cfg={})},
                cfg={"screens": {"lobby": {"label": "大厅"}, "match_start": {"label": "开局画面"}}}, missing=[], looked_alike=0, unchanged=0,
                use_choice=lambda *a: None, set_roi_overrides=lambda *a: None, detect=_detect,
            )
            fake_in_match = SimpleNamespace(
                active=False, saw_game=False, ending=None, state=None, votes=0,
                checks=0, top_reads=0, name_reads=0, done=False, hud=None,
                started=None, legend=None, tops=[], pending=False, _knock_muted=False,
                spectator_view=False, skip_highlight_frame=False,
                update=lambda *a, **kw: None, stop=lambda *a, **kw: None,
                replay_hud_frame=lambda *a, **kw: None, note_calibration_alive=lambda *a, **kw: None,
            )
            logs = []
            real_post = post_match.PostMatch

            def _make_post(*a, **kw):
                pm = real_post(*a, **kw)
                pm_holder[0] = pm
                return pm

            pm_holder = [None]
            orig_detect = _detect

            def _detect_with_mode(f):
                scr = orig_detect(f)
                if idx[0] > 0 and idx[0] <= len(seq) and pm_holder[0] is not None:
                    _, mode, _ = seq[idx[0] - 1]
                    if mode is not None:
                        pm_holder[0].info["mode"] = mode
                return scr

            fake_det.detect = _detect_with_mode
            with mock.patch.object(live_collect.wgc_capture, "GameCamera", return_value=_Cam()), \
                    mock.patch.object(live_collect, "GameScreens", return_value=fake_det), \
                    mock.patch.object(live_collect, "InMatchWatcher", return_value=fake_in_match), \
                    mock.patch.object(live_collect, "LobbyWatcher", _FakeLobby), \
                    mock.patch.object(live_collect, "PostMatch", _make_post), \
                    mock.patch.object(live_collect, "RoiResolver", lambda *a, **kw: resolver), \
                    mock.patch.object(live_collect.game_window.ScreenForegroundGate, "check", return_value=True), \
                    mock.patch.object(live_collect, "time", clock):
                live_collect.collect(db_path=self.tmp / "lobby_cal.db", stop=stop, log=logs.append, interval=0.1)
            return logs

        # 1) 匹配局 give_up_blank_reads 不误停用排位大厅配置
        _run_lobby_sequence([
            ("lobby", modes.PUBS, "blank"), ("match_start", None, None),
            ("lobby", modes.PUBS, "blank"), ("match_start", None, None),
            ("lobby", modes.PUBS, "blank"),
        ])
        self.assertNotIn("lobby-p1", resolver.suspended_profiles)

        # 2) max_reads 耗尽记一次失败，随后校准成功清零连续失败
        _run_lobby_sequence([
            ("lobby", None, "max_reads"), ("match_start", None, None),
            ("lobby", None, "max_reads"), ("match_start", None, None),
            ("lobby", None, "ok"),
        ])
        self.assertNotIn("lobby-p1", resolver.suspended_profiles)

        # 3) 排位局连续 3 次 give_up_blank_reads -> 暂停使用 lobby-p1
        logs = _run_lobby_sequence([
            ("lobby", modes.RANKED, "blank"), ("match_start", None, None),
            ("lobby", modes.RANKED, "blank"), ("match_start", None, None),
            ("lobby", modes.RANKED, "blank"),
        ])
        self.assertIn("lobby-p1", resolver.suspended_profiles)
        self.assertTrue(any("大厅" in line and "已暂停使用" in line for line in logs), logs)


    # ---------- 4. OCR 与 SQLite 瞬态容错 ----------

    def test_ocr_idle_constant_preserved_and_lazy_engine_recovers(self):
        self.assertEqual(live_collect.MODEL_IDLE_SECONDS, 120)
        clock = _FakeClock(10.0)
        logs = []
        attempts = [0]

        def _make_engine(_params):
            def _run(_img, **_kw):
                attempts[0] += 1
                if attempts[0] == 1:
                    raise RuntimeError("transient onnx error")
                return SimpleNamespace(txts=("OK",), scores=(0.99,), boxes=None)
            return _run

        eng = ocr.LazyEngine(idle_seconds=120, clock=clock.monotonic, log=logs.append)
        with mock.patch.object(ocr, "create_engine", side_effect=_make_engine):
            res = eng(np.zeros((10, 10, 3), dtype=np.uint8))
        self.assertEqual(res.txts, ("OK",))
        self.assertEqual(attempts[0], 2)
        self.assertTrue(any("重建模型重试一次" in line for line in logs), logs)

        # create_engine 持续失败时安全返回空结果且日志节流
        logs.clear()
        eng2 = ocr.LazyEngine(idle_seconds=120, clock=clock.monotonic, log=logs.append)
        with mock.patch.object(ocr, "create_engine", side_effect=RuntimeError("boom")):
            r1 = eng2(np.zeros((10, 10, 3), dtype=np.uint8))
            clock.t += 10.0
            r2 = eng2(np.zeros((10, 10, 3), dtype=np.uint8))
        self.assertEqual(r1.txts, ())
        self.assertEqual(r2.txts, ())
        self.assertEqual(len([line for line in logs if "加载识别模型出错" in line]), 1, logs)

        # ResizeImgError 不重建引擎
        eng3 = ocr.LazyEngine(idle_seconds=120, clock=clock.monotonic, log=logs.append)
        ResizeImgError = type("ResizeImgError", (Exception,), {})
        with mock.patch.object(ocr, "create_engine", return_value=mock.Mock(side_effect=ResizeImgError("tiny"))) as ce:
            r3 = eng3(np.zeros((1, 1, 3), dtype=np.uint8))
        self.assertEqual(r3.txts, ())
        self.assertEqual(ce.call_count, 1)

    def test_retrying_connection_survives_transient_lock(self):
        calls = [0]
        sleeps = []
        logs = []

        class _FakeConn:
            def execute(self, sql, params=()):
                calls[0] += 1
                if calls[0] <= 2:
                    raise sqlite3.OperationalError("database is locked")
                return "ok"

            def rollback(self):
                pass

        proxy = live_collect._RetryingConnection(_FakeConn(), log=logs.append, sleep=sleeps.append, clock=lambda: 1.0)
        self.assertEqual(proxy.execute("SELECT 1"), "ok")
        self.assertEqual(calls[0], 3)
        self.assertEqual(sleeps, [0.1, 0.25])
        self.assertTrue(logs)


    # ---------- 5. ScreenForegroundGate 4B ----------

    def test_foreground_gate_4b_overlay_tolerance_and_diagnostics(self):
        primary_mon = {"primary": True, "size": (2560, 1440), "rect": (0, 0, 2560, 1440)}

        def fake_owner(pid_map):
            def _fill(hwnd, ptr):
                ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ulong)).contents.value = pid_map.get(hwnd, 0)
                return 1
            return _fill

        def _check(rect, *, visible=1, iconic=0, fg_pid=8888):
            detail = {}
            with mock.patch.object(game_window, "game_pid", return_value=4242), \
                    mock.patch.object(game_window, "find_window", return_value=500), \
                    mock.patch.object(game_window, "window_monitor", return_value=primary_mon), \
                    mock.patch.object(game_window, "window_rect", return_value=rect), \
                    mock.patch.object(game_window._user32, "GetForegroundWindow", return_value=999), \
                    mock.patch.object(game_window._user32, "GetWindowThreadProcessId", side_effect=fake_owner({999: fg_pid})), \
                    mock.patch.object(game_window._user32, "IsIconic", return_value=iconic), \
                    mock.patch.object(game_window._user32, "IsWindowVisible", return_value=visible):
                res = game_window.screen_shows_game(detail=detail)
            return res, detail

        # 不可见 / 零面积 / <25%×25% 小弹窗不暂停
        self.assertIs(_check((0, 0, 1000, 1000), visible=0)[0], True)
        self.assertIs(_check((10, 10, 10, 10))[0], True)
        self.assertIs(_check((0, 0, 400, 200))[0], True)
        # 宽 >=25% 或全屏窗口必须暂停，且诊断不含窗口标题
        res_wide, d_wide = _check((0, 0, 768, 144))  # 30% × 10%
        self.assertIs(res_wide, False)
        self.assertEqual(d_wide["ratio"], (30, 10))
        res_min, d_min = _check((0, 0, 200, 100), iconic=1)
        self.assertIs(res_min, False)
        self.assertTrue(d_min["minimized"])

        gate = game_window.ScreenForegroundGate()
        gate.last_pause = {"minimized": False, "fg_pid": 8888, "ratio": (100, 100)}
        with mock.patch.object(game_window.game_detect, "processes", return_value=[(8888, "chrome.exe")]):
            desc = gate.pause_description()
        self.assertEqual(desc, "前台 chrome.exe，占比 100%×100%")

    # ---------- 6. 连续局仅经验值页不丢 ----------

    def test_consecutive_xp_only_and_reopen_dedup(self):
        conn = storage.connect(self.tmp / "pm.db")
        self.addCleanup(conn.close)
        logs = []
        pm = post_match.PostMatch(conn, log=logs.append)
        t0 = datetime(2026, 12, 20, 18, 0, 0)

        # Match 1: 总结页 + 经验值页 (xp_done=True)
        mid1 = storage.insert_match(conn, {"ended_at": f"{t0:%Y-%m-%d %H:%M:%S}", "placement": 5})
        pm.on_summary_saved(mid1, {"placement": 5, "kda": (2, 1, 2), "damage": 600}, t0)
        pm.on_xp(_xp_reading(40, 5, kills=2, assists=1, progress=200), [], self.tmp / "x1.png", t0 + timedelta(seconds=5))
        self.assertTrue(pm.xp_done)

        # Match 2: 75 秒后快速热坠仅经验值页（不同 RP/名次）-> 应先收尾 Match 1 并记录 Match 2
        t2 = t0 + timedelta(seconds=80)
        pm.on_xp(_xp_reading(-35, 18, kills=0, assists=0, progress=165), [], self.tmp / "x2.png", t2)
        self.assertIsNone(pm.match_id)

        # Match 3: 再过 150 秒又一局仅经验值页 -> 应保存 Match 2 并记录 Match 3
        t3 = t2 + timedelta(seconds=150)
        pm.on_xp(_xp_reading(90, 2, kills=4, assists=2, progress=255), [], self.tmp / "x3.png", t3)
        pm.finish()

        # 超过 120s 重开同一张 Match 3 经验值页 -> 仍然去重不新增第 4 局
        t3_reopen = t3 + timedelta(seconds=150)
        pm.on_xp(_xp_reading(90, 2, kills=4, assists=2, progress=255), [], self.tmp / "x3r.png", t3_reopen)
        pm.finish()

        rows = conn.execute("SELECT placement, rp_delta FROM matches ORDER BY match_id").fetchall()
        self.assertEqual([(r["placement"], r["rp_delta"]) for r in rows], [(5, 40), (18, -35), (2, 90)])

    def test_xp_duplicate_and_conflict_always_log(self):
        conn = storage.connect(self.tmp / "pm_log.db")
        self.addCleanup(conn.close)
        logs = []
        pm = post_match.PostMatch(conn, log=logs.append)
        t0 = datetime(2026, 12, 20, 19, 0, 0)
        mid1 = storage.insert_match(conn, {"ended_at": f"{t0:%Y-%m-%d %H:%M:%S}", "placement": 3})
        pm.on_summary_saved(mid1, {"placement": 3, "kda": (1, 0, 1), "damage": 300}, t0)
        pm.on_xp(_xp_reading(55, 3, progress=200), [], self.tmp / "xl1.png", t0 + timedelta(seconds=2))
        pm.on_xp(_xp_reading(55, 3, progress=200), [], self.tmp / "xl2.png", t0 + timedelta(seconds=10))
        self.assertTrue(any("跳过重复读数" in line for line in logs), logs)

    def test_empty_failed_xp_after_120s_does_not_split_match(self):
        conn = storage.connect(self.tmp / "pm_empty.db")
        self.addCleanup(conn.close)
        logs = []
        pm = post_match.PostMatch(conn, log=logs.append)
        t0 = datetime(2026, 12, 20, 20, 0, 0)
        pm.on_xp(_xp_reading(45, 4, kills=2, assists=1, progress=200), [], self.tmp / "e1.png", t0)
        empty = {"rp_delta": None, "rp_shown": None, "placement": None, "kills": None, "assists": None,
                 "rank_tier": None, "rank_division": None, "rank_progress": None, "raw": {}}
        pm.on_xp(empty, ["没读到 RP"], self.tmp / "e2.png", t0 + timedelta(seconds=180))
        pm.finish()
        rows = conn.execute("SELECT placement, rp_delta FROM matches ORDER BY match_id").fetchall()
        self.assertEqual([(r["placement"], r["rp_delta"]) for r in rows], [(4, 45)])

    # ---------- 7. MatchRecorder.pending 全局上限 ----------

    def test_match_recorder_pending_cap_preserves_mp4s_and_logs_once(self):
        logs = []
        mr = match_recording.MatchRecorder(logs.append, settings=lambda: {}, data_dir=self.tmp)
        mr.rules = {"kills": {"max_pending_snips": 800}}
        jobs = []
        for i in range(8):
            snips = [(float(j), object()) for j in range(150)]
            job = {
                "snips": snips,
                "next": 0,
                "values": [],
                "path": self.tmp / f"m{i}.mp4",
                "finished": threading.Event(),
                "keep_only": None,
                "keep_rules": None,
                "ffmpeg": None,
                "out_dir": self.tmp,
                "limit": 30,
            }
            jobs.append(job)
            mr.pending.append(job)
            mr._trim_pending()
        total = sum(len(j["snips"]) for j in mr.pending)
        self.assertLessEqual(total, 800)
        # 被淘汰的旧任务 snips 未被原地清空，避免后台 work() 误删原 MP4
        self.assertEqual(len(jobs[0]["snips"]), 150)
        trim_logs = [line for line in logs if "待读击杀缓存超过上限" in line]
        self.assertEqual(len(trim_logs), 1, logs)

    def test_collect_emits_heartbeat_and_survives_persistent_db_lock(self):
        clock = _FakeClock(0.0)
        black = np.zeros((1080, 1920, 3), dtype=np.uint8)
        stop = threading.Event()
        q = queue.Queue()
        st = evo_app._QueueStatus(q)
        step = [0]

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

        def _detect(_f):
            step[0] += 1
            if step[0] == 1:
                clock.t += 30.0
                return "lobby"
            if step[0] == 2:
                clock.t += 30.0
                return None
            stop.set()
            return None

        def _busy_lobby(self, screen, frame, now, field_rois=None):
            if screen == "lobby":
                raise sqlite3.OperationalError("database is locked")

        fake_det = SimpleNamespace(
            lang="zh-CN", locked=True, choice="zh-CN", detectors={"zh-CN": SimpleNamespace(cfg={})},
            cfg={"screens": {"lobby": {"label": "大厅"}, "match_start": {"label": "开局画面"}}}, missing=[], looked_alike=0, unchanged=0,
            use_choice=lambda *a: None, set_roi_overrides=lambda *a: None, detect=_detect,
        )
        logs = []
        with mock.patch.object(live_collect.wgc_capture, "GameCamera", return_value=_Cam()), \
                mock.patch.object(live_collect, "GameScreens", return_value=fake_det), \
                mock.patch.object(live_collect.LobbyWatcher, "update", _busy_lobby), \
                mock.patch.object(live_collect.game_window.ScreenForegroundGate, "check", return_value=True), \
                mock.patch.object(live_collect, "time", clock):
            live_collect.collect(db_path=self.tmp / "hb_lock.db", stop=stop, log=logs.append,
                                 status=st, interval=1.0)
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        hb_events = [e for e in events if e[0] == "heartbeat"]
        self.assertGreaterEqual(len(hb_events), 2, events)
        self.assertTrue(any("数据库持续被占用" in line for line in logs), logs)


def main():
    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(LongSessionReliabilityTests)).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
