"""倒地防抖与录像短时误判撤回契约测试。"""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest

from _bootstrap import CODE, ensure_path

ensure_path(CODE)

import numpy as np

import fake_game  # noqa: F401 先切到临时数据目录避免碰正式配置

import hud
import in_match
import layout
import match_recording


def _make_watcher(state, logs, weapon_ticks):
    class _FakeHud:
        cfg = {"top_right": {"keep": 5}, "teammates": {"name_left": True}}
        legends = SimpleNamespace(name=lambda key: key)

        def player_view(self, _frame):
            return state["own"], state["spectating"]

        def knocked(self, _frame):
            return state["knocked"]

        def spectated_legend(self, _frame):
            return None

        def mate_legend(self, _frame, _slot):
            return None

        def mode_badge(self, _frame):
            return None

        def top_snip(self, _frame):
            return 1

        def changed(self, _a, _b):
            return False

        def read_top(self, _snip):
            return {"squads": None, "kills": None, "assists": None, "participation": None, "damage": None, "rp": None}

    post = SimpleNamespace(
        player_name="P1",
        on_legend=lambda *_a: None,
        on_hud_end=lambda *_a: None,
        on_hud_final=lambda *_a: None,
        finish=lambda: None,
    )

    def _mask(_frame):
        weapon_ticks[0] += 1
        return None

    weapons = SimpleNamespace(
        cfg={"gap_seconds": 0},
        mask=_mask,
        changed=lambda *_a: False,
        identify=lambda *_a: (None, 0.0),
    )
    return in_match.InMatchWatcher(
        _FakeHud(), post, logs.append,
        {"places": {"hud": {"roi": [0, 0, 1, 1]}}, "max_hud_reads": 0},
        weapons=weapons,
    )


class _FakeRec:
    def __init__(self, clock, gate=None, use_t0=True):
        self.clock = clock
        self.gate = gate
        self.events = []
        self.hud_changes = []
        self.out_dir = Path(".")
        self.ffmpeg = None
        if use_t0:
            self.t0 = 0.0

    def start(self, _pid=None, cancel=None):
        if self.gate is not None:
            self.gate.wait(5)
        if hasattr(self, "t0"):
            self.t0 = self.clock()

    def since_t0(self):
        return max(0.0, self.clock() - getattr(self, "t0", 0.0))

    def mark(self, kind, **info):
        ev = {"t": round(self.since_t0(), 3), "kind": kind, **info}
        self.events.append(ev)
        return ev

    def hud_change(self):
        self.hud_changes.append(round(self.since_t0(), 2))

    def poll(self):
        return True

    def finish(self, _info):
        return None

    def abort(self):
        return None


def _make_recorder(tmp, clock, *, gate=None, use_t0=True):
    made = []

    def factory(_ffmpeg, _opts, _out_dir, **_kw):
        rec = _FakeRec(clock, gate=gate, use_t0=use_t0)
        made.append(rec)
        return rec

    rec_mgr = match_recording.MatchRecorder(
        lambda _msg: None,
        settings=lambda: {"recording_enabled": True, "recording_size": "1080p", "recording_start": "select"},
        data_dir=tmp,
        factory=factory,
        clock=clock,
        find_pid=lambda: 1234,
        engine=SimpleNamespace(
            look_at_gpus=lambda **_kw: False,
            warm_up=lambda **_kw: None,
            recover_leftovers=lambda *_a, **_kw: None,
        ),
    )
    return rec_mgr, made


def _wait_bg(rec_mgr):
    for worker in list(rec_mgr.workers):
        worker.join(5)
    rec_mgr._drain_start()


class KnockedDebounceTest(unittest.TestCase):
    def test_spectator_before_first_portrait_blocks_knocks_until_own_view(self):
        state = {"own": None, "knocked": False, "spectating": False}
        watcher = _make_watcher(state, [], [0])
        watcher.hud.knock = lambda frame: frame[0]
        watcher.hud.knock_assist = lambda frame, x: frame[1]
        watcher.hud.kp_snip = lambda frame: frame
        sampled = []
        watcher.hud.kp_cells = lambda snip: sampled.append(snip[0]) or {}
        now = datetime(2026, 12, 17)
        tick = 0
        with TemporaryDirectory() as tmp:
            recorder, made = _make_recorder(Path(tmp), lambda: tick)
            watcher.update("match_start", None, now)
            recorder.update("match_start", watcher)
            _wait_bg(recorder)

            def step(x, assist=False, *, spectating=False, own=None):
                nonlocal tick
                tick += 0.3
                frame = x, assist
                watcher.update(None, frame, now + timedelta(seconds=tick), player_view=(own, spectating))
                recorder.update(None, watcher, frame)

            step(100)
            step(140, spectating=True)
            step(170, True)  # 观战标签闪断，位置也变了
            self.assertTrue(watcher.spectator_view)
            self.assertFalse(watcher.pending or watcher.saw_game or watcher.tops)
            self.assertIsNone(watcher.state)
            self.assertIsNone(watcher.dead_at)
            watcher.skip_highlight_frame = True  # 缓存画面超过判重间隔，复活时仍不能重复标记
            for _ in range(3):
                step(170, True)
            watcher.skip_highlight_frame = False
            step(170, True, own="pathfinder")  # 刚恢复时观战残字不能新记，也不能改旧事件
            self.assertFalse(watcher.spectator_view)
            step(210, True, own="pathfinder")
            step(260, spectating=True)  # 已有正式状态，成盒和复活仍照常记录
            step(300, own="pathfinder")  # 复活当帧新位置可记
            self.assertEqual(sampled, [100, 170, 210, 300])
            self.assertEqual([event["kind"] for event in made[0].events],
                             ["knock", "assist_knock", "dead", "respawned", "knock"])
            recorder.close()

    def test_spectator_lock_does_not_start_a_match_or_survive_next_banner(self):
        state = {"own": None, "knocked": False, "spectating": True}
        watcher = _make_watcher(state, [], [0])
        now = datetime(2026, 12, 17)
        watcher.update(None, None, now)
        self.assertFalse(watcher.active or watcher.spectator_view or watcher.saw_game)
        watcher.update("match_start", None, now)
        for boundary in ("match_start", "summary"):
            watcher.update(None, None, now)
            self.assertTrue(watcher.spectator_view)
            self.assertFalse(watcher.pending or watcher.saw_game)
            watcher.update(boundary, None, now)
            self.assertFalse(watcher.spectator_view)
        self.assertFalse(watcher.active)

    def test_in_match_filters_single_frame_flash_and_menu_gap_without_pausing_weapons(self):
        logs = []
        weapon_ticks = [0]
        state = {"own": "pathfinder", "knocked": False, "spectating": False}
        watcher = _make_watcher(state, logs, weapon_ticks)
        t0 = datetime(2026, 12, 17, 10, 0, 0)

        watcher.update("match_start", None, t0)
        watcher.update(None, None, t0 + timedelta(seconds=1.0))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)
        self.assertEqual(weapon_ticks[0], 1)

        # 单帧受击红闪不翻态 且武器计时不中断
        state["knocked"] = True
        watcher.update(None, None, t0 + timedelta(seconds=1.3))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)
        self.assertEqual(weapon_ticks[0], 2)
        state["knocked"] = False
        watcher.update(None, None, t0 + timedelta(seconds=1.6))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)

        # 单帧红闪后插入 ESC 菜单无 HUD 帧 再来一帧红闪不得跨菜单累计成倒地
        state["knocked"] = True
        watcher.update(None, None, t0 + timedelta(seconds=5.0))
        state["own"], state["knocked"] = None, False
        watcher.update(None, None, t0 + timedelta(seconds=5.3))
        state["own"], state["knocked"] = "pathfinder", True
        watcher.update(None, None, t0 + timedelta(seconds=5.6))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)

        # 连续 2 帧红才确认倒地 倒地中插 1 帧非红闪烁不拆段 随后连续 2 帧非红才回存活
        watcher.update(None, None, t0 + timedelta(seconds=5.9))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED)
        w_before = weapon_ticks[0]
        state["knocked"] = False
        watcher.update(None, None, t0 + timedelta(seconds=8.0))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED)
        self.assertEqual(weapon_ticks[0], w_before)
        state["knocked"] = True
        watcher.update(None, None, t0 + timedelta(seconds=8.3))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED)
        state["knocked"] = False
        watcher.update(None, None, t0 + timedelta(seconds=11.0))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED)
        watcher.update(None, None, t0 + timedelta(seconds=11.3))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)

        # 成盒与复活保持立即切换 不延迟
        state["own"], state["spectating"] = None, True
        watcher.update(None, None, t0 + timedelta(seconds=20.0))
        self.assertEqual(watcher.state, in_match.STATE_DEAD)
        state["own"], state["spectating"] = "pathfinder", False
        watcher.update(None, None, t0 + timedelta(seconds=25.0))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE)

        knock_logs = [line for line in logs if "存活 → 倒地" in line]
        self.assertEqual(len(knock_logs), 1, logs)

    def test_recorder_retracts_short_false_revive_preserves_real_revive_and_fast_thirst(self):
        clock = [0.0]
        with TemporaryDirectory() as tmp:
            rec_mgr, made = _make_recorder(Path(tmp), lambda: clock[0])
            im = SimpleNamespace(
                started=None, active=True, done=False, saw_start=True, state=None,
                spectator_view=False, skip_highlight_frame=False,
                tops=[], legend=None, hud=SimpleNamespace(legends=SimpleNamespace(name=lambda k: k), cfg={}),
                badge_votes=0, badge_mode=None, ranked_rp_seen=False,
            )
            clock[0] = 1.0
            rec_mgr.update("match_start", im)
            _wait_bg(rec_mgr)
            rec = made[0]

            im.started, im.state = 1, in_match.STATE_ALIVE
            clock[0] = 5.0
            rec_mgr.update(None, im)

            # 1 次普通 5.5 秒倒地再被扶起 与 1 次直布罗陀护盾内快 33% 约 3.33 秒快速扶起 均应完整保留
            im.state = in_match.STATE_KNOCKED
            clock[0] = 10.0
            rec_mgr.update(None, im)
            im.state = in_match.STATE_ALIVE
            clock[0] = 15.5
            rec_mgr.update(None, im)

            im.state = in_match.STATE_KNOCKED
            clock[0] = 20.0
            rec_mgr.update(None, im)
            im.state = in_match.STATE_ALIVE
            clock[0] = 23.33
            rec_mgr.update(None, im)

            # 2 次低于下限的短时误判 0.6 秒与 3.01 秒 均应撤回且不误删前面真实倒地
            for start_t, dur in ((30.0, 0.6), (40.0, 3.01)):
                im.state = in_match.STATE_KNOCKED
                clock[0] = start_t
                rec_mgr.update(None, im)
                im.state = in_match.STATE_ALIVE
                clock[0] = start_t + dur
                rec_mgr.update(None, im)

            # 1 次倒地后 0.5 秒被秒补成盒 必须同时保留 knocked 与 dead
            im.state = in_match.STATE_KNOCKED
            clock[0] = 60.0
            rec_mgr.update(None, im)
            im.state = in_match.STATE_DEAD
            clock[0] = 60.5
            rec_mgr.update(None, im)

            # 复活后再倒地直至全队淘汰 局末倒地必须保留
            im.state = in_match.STATE_ALIVE
            clock[0] = 80.0
            rec_mgr.update(None, im)
            im.state = in_match.STATE_KNOCKED
            clock[0] = 90.0
            rec_mgr.update(None, im)

            kinds = [e["kind"] for e in rec.events]
            self.assertEqual(
                kinds,
                ["knocked", "revived", "knocked", "revived", "knocked", "dead", "respawned", "knocked"],
                rec.events,
            )
            rec_mgr.close()

    def test_recorder_retracts_short_false_revive_during_async_start_and_flush(self):
        for use_t0 in (True, False):
            with self.subTest(use_t0=use_t0):
                clock = [0.0]
                gate = threading.Event()
                with TemporaryDirectory() as tmp:
                    rec_mgr, made = _make_recorder(Path(tmp), lambda: clock[0], gate=gate, use_t0=use_t0)
                    im = SimpleNamespace(
                        started=1, active=True, done=False, saw_start=True, state=in_match.STATE_ALIVE,
                        spectator_view=False, skip_highlight_frame=False,
                        tops=[], legend=None, hud=SimpleNamespace(legends=SimpleNamespace(name=lambda k: k), cfg={}),
                        badge_votes=0, badge_mode=None, ranked_rp_seen=False,
                    )
                    clock[0] = 1.0
                    rec_mgr.update("match_start", im)
                    rec = made[0]

                    # 1 后台开录未完成时发生短时假倒地与回存活 直接从 job 队列撤回
                    im.state = in_match.STATE_KNOCKED
                    clock[0] = 2.0
                    rec_mgr.update(None, im)
                    im.state = in_match.STATE_ALIVE
                    clock[0] = 3.5
                    rec_mgr.update(None, im)

                    # 2 后台已弹出待回填列表但尚未执行 _flush_early 主线程撤回后应跳过落盘
                    im.state = in_match.STATE_KNOCKED
                    clock[0] = 4.0
                    rec_mgr.update(None, im)
                    with rec_mgr._lock:
                        self.assertEqual(len(rec_mgr._starting["events"]), 1)
                        in_flight = list(rec_mgr._starting["events"])
                        rec_mgr._starting["events"].clear()
                    im.state = in_match.STATE_ALIVE
                    clock[0] = 5.0
                    rec_mgr.update(None, im)
                    if use_t0:
                        rec.t0 = 1.0
                    rec_mgr._flush_early(rec, in_flight, [], [])
                    self.assertEqual(rec.events, [], rec.events)

                    # 3 后台先 _flush_early 落盘并改绑 knocked_event 后 主线程再短时回存活应精准撤回
                    im.state = in_match.STATE_KNOCKED
                    clock[0] = 6.0
                    rec_mgr.update(None, im)
                    gate.set()
                    _wait_bg(rec_mgr)
                    self.assertEqual([e["kind"] for e in rec.events], ["knocked"], rec.events)
                    im.state = in_match.STATE_ALIVE
                    clock[0] = 7.5
                    rec_mgr.update(None, im)
                    self.assertEqual(rec.events, [], rec.events)
                    rec_mgr.close()

    def test_flush_early_non_t0_rolls_back_cancelled_mark_even_when_mark_returns_copy(self):
        for return_copy in (False, True):
            with self.subTest(return_copy=return_copy):
                clock = [0.0]
                gate = threading.Event()
                with TemporaryDirectory() as tmp:
                    rec_mgr, made = _make_recorder(Path(tmp), lambda: clock[0], gate=gate, use_t0=False)
                    im = SimpleNamespace(
                        started=1, active=True, done=False, saw_start=True, state=in_match.STATE_ALIVE,
                        spectator_view=False, skip_highlight_frame=False,
                        tops=[], legend=None, hud=SimpleNamespace(legends=SimpleNamespace(name=lambda k: k), cfg={}),
                        badge_votes=0, badge_mode=None, ranked_rp_seen=False,
                    )
                    clock[0] = 1.0
                    rec_mgr.update("match_start", im)
                    rec = made[0]
                    # 预先放一条早期真实倒地 验证回滚区间只删本次新增不碰旧记录
                    prior = {"t": 0.5, "kind": "knocked"}
                    rec.events.append(prior)

                    im.state = in_match.STATE_KNOCKED
                    clock[0] = 4.0
                    rec_mgr.update(None, im)
                    with rec_mgr._lock:
                        in_flight = list(rec_mgr._starting["events"])
                        rec_mgr._starting["events"].clear()

                    orig_mark = rec.mark

                    def racing_mark(kind, **info):
                        marked = orig_mark(kind, **info)
                        # 模拟 rec.mark 刚追加完但返回前主线程触发短时撤回
                        im.state = in_match.STATE_ALIVE
                        clock[0] = 5.0
                        rec_mgr._unmark_knocked()
                        return dict(marked) if return_copy else marked

                    rec.mark = racing_mark
                    rec_mgr._flush_early(rec, in_flight, [], [])
                    gate.set()
                    _wait_bg(rec_mgr)
                    self.assertEqual(rec.events, [prior], rec.events)
                    rec_mgr.close()

    def test_end_to_end_replay_of_17_false_knock_intervals_produces_zero_timeline_events(self):
        # 复现实测电力区域 11:25 录像的 17 组误判时长 0.25s 至 3.01s
        false_intervals = [
            (332.186, 332.751), (432.824, 434.930), (440.929, 441.241), (487.459, 488.074),
            (488.988, 489.297), (490.208, 490.470), (502.799, 503.103), (524.146, 524.754),
            (525.924, 526.842), (528.626, 528.935), (641.916, 644.924), (645.542, 645.788),
            (646.402, 647.019), (656.595, 656.906), (658.434, 659.040), (675.872, 677.336),
            (681.576, 681.885),
        ]
        clock = [0.0]
        logs = []
        weapon_ticks = [0]
        state = {"own": "pathfinder", "knocked": False, "spectating": False}
        watcher = _make_watcher(state, logs, weapon_ticks)
        t0 = datetime(2026, 12, 16, 7, 22, 32)
        with TemporaryDirectory() as tmp:
            rec_mgr, made = _make_recorder(Path(tmp), lambda: clock[0])
            watcher.update("match_start", None, t0)
            rec_mgr.update("match_start", watcher)
            _wait_bg(rec_mgr)
            rec = made[0]

            t = 0.3
            while t <= 683.0:
                clock[0] = t
                state["knocked"] = any(lo <= t <= hi for lo, hi in false_intervals)
                watcher.update(None, None, t0 + timedelta(seconds=t))
                rec_mgr.update(None, watcher)
                t += 0.3
            self.assertEqual(rec.events, [], rec.events)
            rec_mgr.close()

    def test_hud_knocked_white_health_bar_veto_official_and_custom_rois(self):
        detector = hud.Hud(None, legends=SimpleNamespace(scaled=lambda _s: {}))
        k = detector.cfg["knocked"]
        base = detector.base
        anchor = k.get("anchor")

        def _paint(img, box, color):
            x0, y0, x1, y1 = box
            img[y0:y1, x0:x1] = color

        def _sample(img, hp_roi=None, field_rois=None):
            b_roi = None if field_rois is None else field_rois.get("hud_knocked_border")
            n_roi = None if field_rois is None else field_rois.get("hud_knocked_name")
            b_red = hud.red_ratio(img, k["border"], base, anchor, b_roi)
            n_red = hud.red_ratio(img, k["name"], base, anchor, n_roi)
            hp_white = hud.white_ratio(img, k["health_bar"], base, anchor, hp_roi)
            return b_red, n_red, hp_white, detector.knocked(img, field_rois)

        # 官方 16:9 与 4:3 布局下红框红名配白血条必须否决 配黑或黄红失血条正常判倒地
        for shape in ((1080, 1920, 3), (1440, 1920, 3)):
            mapping = layout.Mapping(shape, base, anchor)
            frame = np.zeros(shape, dtype=np.uint8)
            _paint(frame, mapping.box(k["border"]), (0, 0, 255))
            _paint(frame, mapping.box(k["name"]), (0, 0, 255))
            _paint(frame, mapping.box(k["health_bar"]), (245, 245, 245))
            b_red, n_red, hp_white, got = _sample(frame)
            self.assertFalse(got, (shape, b_red, n_red, hp_white, got))

            _paint(frame, mapping.box(k["health_bar"]), (0, 0, 0))
            b_red, n_red, hp_white, got = _sample(frame)
            self.assertTrue(got, (shape, b_red, n_red, hp_white, got))

            _paint(frame, mapping.box(k["health_bar"]), (0, 200, 255))
            b_red, n_red, hp_white, got = _sample(frame)
            self.assertTrue(got, (shape, b_red, n_red, hp_white, got))

        # 自定义缩放偏移双框按线性推算血条否决 仅单框时跳过否决宁可不误杀
        frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
        sx, sy, ox, oy = 1.25, 1.25, 40, -30
        b_roi = (
            round(k["border"][0] * sx + ox), round(k["border"][1] * sy + oy),
            round(k["border"][2] * sx), round(k["border"][3] * sy),
        )
        n_roi = (
            round(k["name"][0] * sx + ox), round(k["name"][1] * sy + oy),
            round(k["name"][2] * sx), round(k["name"][3] * sy),
        )
        hp_box = (
            round(k["health_bar"][0] * sx + ox), round(k["health_bar"][1] * sy + oy),
            round(k["health_bar"][2] * sx), round(k["health_bar"][3] * sy),
        )
        _paint(frame, (b_roi[0], b_roi[1], b_roi[0] + b_roi[2], b_roi[1] + b_roi[3]), (0, 0, 255))
        _paint(frame, (n_roi[0], n_roi[1], n_roi[0] + n_roi[2], n_roi[1] + n_roi[3]), (0, 0, 255))
        _paint(frame, (hp_box[0], hp_box[1], hp_box[0] + hp_box[2], hp_box[1] + hp_box[3]), (245, 245, 245))
        custom_rois = {"hud_knocked_border": b_roi, "hud_knocked_name": n_roi}
        b_red, n_red, hp_white, got = _sample(frame, hp_roi=hp_box, field_rois=custom_rois)
        self.assertFalse(got, (b_red, n_red, hp_white, got))

        _paint(frame, (hp_box[0], hp_box[1], hp_box[0] + hp_box[2], hp_box[1] + hp_box[3]), (0, 0, 200))
        b_red, n_red, hp_white, got = _sample(frame, hp_roi=hp_box, field_rois=custom_rois)
        self.assertTrue(got, (b_red, n_red, hp_white, got))

        # 仅给单框时跳过白血条否决 即使血条区域纯白也不得误拒
        partial_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        mapping = layout.Mapping(partial_frame.shape, base, anchor)
        _paint(partial_frame, mapping.box(k["border"]), (0, 0, 255))
        _paint(partial_frame, mapping.box(k["name"]), (0, 0, 255))
        _paint(partial_frame, mapping.box(k["health_bar"]), (245, 245, 245))
        partial_rois = {"hud_knocked_border": (k["border"][0], k["border"][1], k["border"][2], k["border"][3])}
        b_red, n_red, hp_white, got = _sample(partial_frame, field_rois=partial_rois)
        self.assertTrue(got, (b_red, n_red, hp_white, got))

    def test_in_match_weapon_holding_vetoes_low_hp_red_flash_without_duplicate_mask(self):
        logs = []
        state = {"own": "pathfinder", "knocked": True, "spectating": False, "armed": True}
        mask_calls = [0]

        class _FakeHud:
            cfg = {"top_right": {"keep": 5}, "teammates": {"name_left": True}}
            legends = SimpleNamespace(name=lambda key: key)

            def player_view(self, _frame):
                return state["own"], state["spectating"]

            def knocked(self, _frame):
                return state["knocked"]

            def spectated_legend(self, _frame):
                return None

            def mate_legend(self, _frame, _slot):
                return None

            def mode_badge(self, _frame):
                return None

            def top_snip(self, _frame):
                return 1

            def changed(self, _a, _b):
                return False

            def read_top(self, _snip):
                return {"squads": None, "kills": None, "assists": None, "participation": None, "damage": None, "rp": None}

        post = SimpleNamespace(
            player_name="P1",
            on_legend=lambda *_a: None,
            on_hud_end=lambda *_a: None,
            on_hud_final=lambda *_a: None,
            finish=lambda: None,
        )

        def _mask(_frame):
            mask_calls[0] += 1
            if state.get("mask_none"):
                return None
            return np.full((4, 4), 255 if state["armed"] else 0, dtype=np.uint8)

        weapons = SimpleNamespace(
            cfg={"gap_seconds": 2.0},
            mask=_mask,
            changed=lambda a, b: a is None or b is None or not np.array_equal(a, b),
            identify=lambda m: ("car", 0.92) if int(np.count_nonzero(m)) > 0 else (None, 0.0),
        )
        watcher = in_match.InMatchWatcher(
            _FakeHud(), post, logs.append,
            {"places": {"hud": {"roi": [0, 0, 1, 1]}}, "max_hud_reads": 0},
            weapons=weapons,
        )
        t0 = datetime(2026, 12, 23, 10, 0, 0)
        watcher.update("match_start", None, t0)

        # 1HP 残血持枪连续红闪 5 帧 始终保持存活且同帧只算一次 mask
        for i in range(5):
            watcher.update(None, None, t0 + timedelta(seconds=1.0 + i * 0.3))
            self.assertEqual(watcher.state, in_match.STATE_ALIVE, (i, watcher.state, mask_calls[0]))
        self.assertEqual(mask_calls[0], 5, mask_calls[0])
        self.assertEqual(len(watcher.weapons.result()), 1, watcher.weapons.result())

        # 插入菜单空窗后继续红闪持枪 不得滞留假倒地
        state["own"] = None
        watcher.update(None, None, t0 + timedelta(seconds=2.8))
        state["own"] = "pathfinder"
        for i in range(3):
            watcher.update(None, None, t0 + timedelta(seconds=3.1 + i * 0.3))
            self.assertEqual(watcher.state, in_match.STATE_ALIVE, (i, watcher.state))
        self.assertFalse(any("存活 → 倒地" in line for line in logs), logs)

        # mask 为 None 且红闪时同帧单次采样且不得拿陈旧持枪状态错误续时
        prev_hold_end = watcher.weapons.holds[-1][2]
        prev_calls = mask_calls[0]
        state["mask_none"] = True
        watcher.update(None, None, t0 + timedelta(seconds=4.5))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE, (watcher.state, watcher.weapons.holds))
        self.assertEqual(mask_calls[0], prev_calls + 1, (mask_calls[0], prev_calls))
        self.assertEqual(watcher.weapons.holds[-1][2], prev_hold_end, (watcher.weapons.holds[-1][2], prev_hold_end))
        state["mask_none"] = False
        state["knocked"] = False
        watcher.update(None, None, t0 + timedelta(seconds=4.7))
        state["knocked"] = True

        # 切换为无枪后连续 2 帧红才正常进入倒地
        state["armed"] = False
        watcher.update(None, None, t0 + timedelta(seconds=5.0))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE, watcher.state)
        watcher.update(None, None, t0 + timedelta(seconds=5.3))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED, watcher.state)
        self.assertEqual(sum("存活 → 倒地" in line for line in logs), 1, logs)

        # 已在倒地态切回持枪即使红闪持续也不得锁死 连续 2 帧恢复存活
        state["armed"] = True
        watcher.update(None, None, t0 + timedelta(seconds=6.0))
        self.assertEqual(watcher.state, in_match.STATE_KNOCKED, watcher.state)
        watcher.update(None, None, t0 + timedelta(seconds=6.3))
        self.assertEqual(watcher.state, in_match.STATE_ALIVE, watcher.state)
        self.assertEqual(sum("倒地 → 存活" in line for line in logs), 1, logs)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(KnockedDebounceTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
