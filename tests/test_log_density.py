"""日志降噪与提密：多行父子块保倒序层级、对局/大厅/OCR 降噪、局号关联与开箱日志补盲。"""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

from _bootstrap import CODE, ensure_path

ensure_path(CODE)

import fake_game  # noqa: F401 先切到临时数据目录避免碰正式配置

import evo_app
import evo_usage
import in_match
import live_collect
import logging
import lobby
import log_export
import ocr
import pack_watcher
from pack_vision import Screen
from process_info import Proc
import storage


class LogDensityTest(unittest.TestCase):
    def test_capture_timing_includes_sampling_and_excludes_paused_deadlines(self):
        lines = []
        clock = [0.0]

        def sample():
            clock[0] += 0.4
            return "电脑：测试"

        slow = live_collect.SlowFrames(lines.append, clock=lambda: clock[0])
        usage = live_collect.Usage(lines.append, watch=SimpleNamespace(start=lambda: None, text=sample))
        slow.start()
        for name, duration in [("前台检查", .06), ("取帧", .31), ("认画面", .02), ("录像", .01),
                               ("占用统计", .2), ("大厅", .08)]:
            clock[0] += duration
            slow.lap(name)
        clock[0] += .2
        usage.mark = (live_collect.perf_counter() - 301, live_collect.process_time())
        usage.tick(1, True, slow=slow, kind="新图")
        self.assertEqual(len(lines), 1)
        for part in ("前台检查 1/1/0/60", "取帧 1/1/1/310", "识别 1/1/0/100", "录像 1/0/0/10",
                     "占用统计 1/1/1/800", "整轮 1/1/1/1280", "最慢的一张 1 秒", "电脑：测试"):
            self.assertIn(part, lines[0])

        # 首次启动不算迟到，跨统计窗口的下一轮仍按先前计划算，切出和恢复都不补算。
        slow.due = slow.began + .3
        for kind, wait in [("旧帧", .4), ("暂停", 15), ("黑帧", 20), ("无图", .8), ("抛错", .3)]:
            clock[0] += wait
            slow.start()
            usage.tick(2, True, slow=slow, kind=kind)
            if kind != "暂停":
                slow.due = slow.began + .3
        self.assertEqual(len(lines), 1)
        text = slow.summary()
        self.assertIn("迟到 3/2/2/1380", text)
        for kind in ("旧帧", "暂停", "黑帧", "无图", "抛错"):
            self.assertIn(kind + " 1", text)
        self.assertNotIn("新图 1", text)
        self.assertEqual(slow.summary(), "")

    def test_ocr_lazy_engine_warns_mid_match_degraded_and_reports_usage_delta(self):
        now = [0.0]
        perf = iter([
            10.0, 10.2,   # 第 1 次加载 200ms 应记录
            10.2, 10.21,  # 第 1 次推理
            20.0, 20.25,  # 第 2 次加载 250ms 常规重载不刷屏
            20.25, 20.26, # 第 2 次推理
            30.0, 30.7,   # 第 3 次加载 700ms 较首载 200ms 变慢超过 2.5 倍且 >=600ms 应记录
            30.7, 30.71,  # 第 3 次推理
            40.0, 41.2,   # 第 4 次加载 1200ms 慢加载应记录
            41.2, 41.21,  # 第 4 次推理
            50.0, 50.15,  # 第 5 次对局中意外加载 150ms 必打告警
            50.15, 50.16, # 第 5 次推理
        ])
        logs = []
        mid_match = [False]
        engine = ocr.LazyEngine(idle_seconds=120, clock=lambda: now[0], log=logs.append,
                                warn_if=lambda: mid_match[0])
        usage_lines = []
        usage = live_collect.Usage(usage_lines.append, engine=engine)
        with mock.patch.object(ocr, "create_engine", return_value=lambda img, **kw: "ok"), \
             mock.patch.object(ocr.time, "perf_counter", side_effect=lambda: next(perf)):
            engine(None)
            usage.mark = (live_collect.perf_counter() - 310, live_collect.process_time())
            usage.tick(10, False)
            now[0] = 200.0
            engine.release_if_idle()
            usage.mark = (live_collect.perf_counter() - 310, live_collect.process_time())
            usage.tick(20, False)
            usage.mark = (live_collect.perf_counter() - 310, live_collect.process_time())
            usage.tick(30, False)  # 已释放且本段零调用不应带出 OCR 字段
            engine(None)
            now[0] = 400.0
            engine.release_if_idle()
            engine(None)
            now[0] = 600.0
            engine.release_if_idle()
            engine(None)
            now[0] = 800.0
            engine.release_if_idle()
            mid_match[0] = True
            engine(None)

        self.assertEqual(engine.loads, 5)
        self.assertEqual(engine.releases, 4)
        load_logs = [line for line in logs if line.startswith("加载识别模型")]
        warn_logs = [line for line in logs if "对局中意外加载识别模型" in line]
        release_logs = [line for line in logs if line.startswith("识别模型闲置")]
        self.assertEqual(len(load_logs), 3, (load_logs, logs))
        self.assertIn("较首次 200 毫秒变慢", load_logs[1])
        self.assertIn("1200 毫秒", load_logs[2])
        self.assertEqual(len(warn_logs), 1, logs)
        self.assertTrue(warn_logs[0].startswith("⚠ "), warn_logs)
        self.assertEqual(len(release_logs), 1, (release_logs, logs))
        self.assertIn("｜OCR 载1/释0/调1(常驻)", usage_lines[0])
        self.assertIn("｜OCR 载0/释1/调0(已释)", usage_lines[1])
        self.assertNotIn("｜OCR ", usage_lines[2])

    def test_lobby_blank_compact_receipt_and_resets_on_env_or_match(self):
        logs = []
        reader = SimpleNamespace(
            cfg={"give_up_blank_reads": 2, "max_reads": 6, "language": "zh-CN"},
            read=lambda _frame, **_kw: {"tier": None, "division": None, "progress": None, "score": None, "name": None},
        )
        watcher = lobby.LobbyWatcher(reader, SimpleNamespace(), None, logs.append)
        t0 = datetime(2026, 12, 17, 10, 0, 0)
        frame_2k = np.zeros((1440, 2560, 3), dtype=np.uint8)
        for i in range(2):
            watcher.update("lobby", frame_2k, t0 + timedelta(seconds=i))
        watcher.update(None, frame_2k, t0 + timedelta(seconds=3))  # 同环境切页再回大厅
        for i in range(2):
            watcher.update("lobby", frame_2k, t0 + timedelta(seconds=4 + i))
        self.assertEqual(len(logs), 2, logs)
        self.assertIn("未读到段位，可能为非排位模式或识别失败，这次不读", logs[0])
        self.assertIn("仍未读到段位（连续第 2 次）", logs[1])

        # 校准区域变化后应重置并重报完整提示 避免掩盖校准后仍读空的问题
        watcher.update(None, frame_2k, t0 + timedelta(seconds=8))
        for i in range(2):
            watcher.update("lobby", frame_2k, t0 + timedelta(seconds=9 + i),
                           field_rois={"lobby_panel": [10, 20, 30, 40]})
        self.assertEqual(len(logs), 3, logs)
        self.assertIn("未读到段位，可能为非排位模式或识别失败，这次不读", logs[2])

        watcher.update("match_start", frame_2k, t0 + timedelta(seconds=15))
        for i in range(2):
            watcher.update("lobby", frame_2k, t0 + timedelta(seconds=20 + i),
                           field_rois={"lobby_panel": [10, 20, 30, 40]})
        self.assertEqual(len(logs), 4, logs)
        self.assertIn("未读到段位，可能为非排位模式或识别失败，这次不读", logs[3])

    def test_in_match_keeps_normal_knocks_warns_and_folds_rapid_flaps_and_merges_revive(self):
        logs = []
        state = {"own": "wraith", "knocked": False, "spectating": False}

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
        weapons = SimpleNamespace(
            cfg={"gap_seconds": 0},
            mask=lambda *_a: None,
            changed=lambda *_a: False,
            identify=lambda *_a: (None, 0.0),
        )
        watcher = in_match.InMatchWatcher(
            _FakeHud(), post, logs.append,
            {"places": {"hud": {"roi": [0, 0, 1, 1]}}, "max_hud_reads": 0},
            weapons=weapons,
        )
        t0 = datetime(2026, 12, 17, 10, 0, 0)
        watcher.update("match_start", None, t0)
        watcher.update(None, None, t0 + timedelta(seconds=1))
        # 1 次正常 6 秒倒地再起身 连续 2 帧确认后保留完整时间轴与持续秒数 不触发抖动告警
        state["knocked"] = True
        watcher.update(None, None, t0 + timedelta(seconds=9.7))
        watcher.update(None, None, t0 + timedelta(seconds=10))
        state["knocked"] = False
        watcher.update(None, None, t0 + timedelta(seconds=15.7))
        watcher.update(None, None, t0 + timedelta(seconds=16))
        # 1 次倒地后 1 秒即被补成盒 不计入短时起身抖动 随后复活仅输出一条合并记录
        state["knocked"] = True
        watcher.update(None, None, t0 + timedelta(seconds=19.7))
        watcher.update(None, None, t0 + timedelta(seconds=20))
        state["own"], state["spectating"], state["knocked"] = None, True, False
        watcher.update(None, None, t0 + timedelta(seconds=21))
        state["own"], state["spectating"] = "wraith", False
        watcher.update(None, None, t0 + timedelta(seconds=25))
        # 4 次不足 3 秒的持续多帧异常抖动 第 3 次触发告警 第 4 次起折叠刷屏
        for idx in range(4):
            base = 30 + idx * 3
            state["knocked"] = True
            watcher.update(None, None, t0 + timedelta(seconds=base - 0.3))
            watcher.update(None, None, t0 + timedelta(seconds=base))
            state["knocked"] = False
            watcher.update(None, None, t0 + timedelta(seconds=base + 0.7))
            watcher.update(None, None, t0 + timedelta(seconds=base + 1))
        watcher.update("lobby", None, t0 + timedelta(seconds=80))

        self.assertTrue(any("存活 → 倒地" in line for line in logs), logs)
        self.assertTrue(any("倒地 → 存活（持续 6.0 秒）" in line for line in logs), logs)
        self.assertTrue(any("倒地 → 成盒（持续 1.0 秒）" in line for line in logs), logs)
        flap_warns = [line for line in logs if "⚠ 对局中：倒地判定异常抖动" in line]
        self.assertEqual(len(flap_warns), 1, logs)
        # 正常倒地起身 2 条 加 倒地成盒前 存活→倒地 1 条 加 前 3 次短抖动 6 条 共 9 条 第 4 次抖动 2 条被折叠
        toggle_lines = [line for line in logs if "存活 → 倒地" in line or "倒地 → 存活" in line]
        self.assertEqual(len(toggle_lines), 9, toggle_lines)
        revive_lines = [line for line in logs if "被复活了" in line]
        self.assertEqual(len(revive_lines), 1, logs)
        self.assertIn("成盒 → 存活", revive_lines[0])
        self.assertFalse(any(line.endswith("成盒 → 存活") for line in logs), logs)
        handover = next(line for line in logs if "对局中的数据" in line)
        self.assertIn("倒地 6 次、其中 <3s 抖动 4 次、复活 1 次、折叠抖动日志 2 条", handover)

    def test_usage_multiline_block_stays_parent_above_child_when_reversed_and_meter_carries_match_id(self):
        lines = []
        watch = SimpleNamespace(
            started=0,
            start=lambda: None,
            text=lambda: "电脑：可用内存 4.0 GB（共 16.0 GB）",
            full={},
            recording=False,
        )
        usage = live_collect.Usage(lines.append, watch=watch)
        usage.mark = (live_collect.perf_counter() - 320, live_collect.process_time())
        usage.tick(100, True, stale=10, label="dxcam", black=0)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("占用："))
        self.assertIn("｜", lines[0])
        self.assertIn("\n           电脑：可用内存 4.0 GB（共 16.0 GB）", lines[0])

        raw = (
            "2026-12-17 10:00:00 [INFO] " + lines[0] + "\n"
            "2026-12-17 10:05:00 [INFO] 后续正常记录\n"
        )
        exported = log_export.newest_first(raw)
        self.assertLess(exported.index("占用："), exported.index("电脑：可用内存 4.0 GB"), exported)

        meter_logs = []
        clock = [0.0]
        procs = {1: Proc(1, 0, "evo.exe", 10, 0.0, 120.0)}
        with TemporaryDirectory() as tmp:
            meter = evo_usage.MatchMeter(
                root=1, path=Path(tmp) / "usage.json", log=meter_logs.append,
                clock=lambda: clock[0], now=lambda: datetime(2026, 12, 17, 10, 10, 0),
                snap=lambda: dict(procs), sys_times=lambda: (100.0, 200.0), cpus=8,
            )
            meter.tick(True, 0)
            clock[0] = 300.0
            procs[1] = Proc(1, 0, "evo.exe", 10, 24.0, 140.0)
            meter.tick(False, 1, match_id=42)
        self.assertEqual(len(meter_logs), 1, meter_logs)
        self.assertTrue(meter_logs[0].startswith("这局对局中 Evo 占用（编号 42）：CPU 平均 "), meter_logs)
        self.assertIn("｜", meter_logs[0])

    def test_packs_log_carries_calibration_mode_resolution_hint_and_account_id(self):
        frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
        now = datetime(2026, 12, 17, 11, 0, 0)
        with TemporaryDirectory() as tmp, closing(storage.connect(":memory:")) as conn:
            log_path = Path(tmp) / "packs.log"
            watcher = pack_watcher.PackWatcher(
                None, conn, lambda _m: None,
                folder=Path(tmp) / "shots", log_path=log_path,
                roi_resolver=SimpleNamespace(official_first=True),
            )
            with mock.patch.object(watcher.detector, "read", side_effect=(
                Screen("chooser", None, "稀有"),
                Screen("other"),
                Screen("batch"),
                Screen("batch"),
            )):
                watcher.update(frame, now, player_name="P1", account_id=7)
                watcher.update(frame, now + timedelta(seconds=0.5), player_name="P1", account_id=7)
                watcher.update(frame, now + timedelta(seconds=1.0), player_name="P1", account_id=7)
                watcher.update(frame, now + timedelta(seconds=1.2), player_name="P1", account_id=7)
            watcher.finish(now + timedelta(seconds=2.0))
            text = log_path.read_text(encoding="utf-8")
        self.assertIn("开箱计数器已启动，等待进入开箱页面（官方优先）", text)
        self.assertIn("进入选择页（暂未读到数量，箱型 稀有，画面 2560×1440）", text)
        self.assertIn("｜账号 #7", text)

    def test_multiline_child_warn_and_flap_warn_route_to_warn_level_and_reverse_cleanly(self):
        records = []

        class _MemHandler(logging.Handler):
            def emit(self, record):
                records.append(self.format(record))

        logger = logging.getLogger("evo.test_log_density_warn")
        logger.handlers.clear()
        logger.propagate = False
        logger.setLevel(logging.INFO)
        handler = _MemHandler()
        handler.setFormatter(evo_app._EvoFormatter())
        logger.addHandler(handler)
        emit = evo_app._make_log(logger)
        emit("[10:00:00] 第 1 局（编号 9）：第 - 名，击杀/助攻/击倒 1/0/1，伤害 200\n           ⚠ 名次没读出来")
        emit("[10:01:00] ⚠ 对局中：倒地判定异常抖动（3 分钟内 3 次不足 3 秒的倒地/起身）")
        emit("⚠ 对局中意外加载识别模型（用时 150 毫秒）")

        self.assertEqual(len(records), 3, records)
        self.assertIn("[WARN] [10:00:00] 第 1 局（编号 9）", records[0])
        self.assertIn("\n           ⚠ 名次没读出来", records[0])
        self.assertIn("[WARN] [10:01:00] 对局中：倒地判定异常抖动", records[1])
        self.assertNotIn("⚠ ", records[1])
        self.assertIn("[WARN] 对局中意外加载识别模型（用时 150 毫秒）", records[2])
        self.assertNotIn("⚠ ", records[2])
        exported = log_export.newest_first("\n".join(records) + "\n")
        self.assertLess(exported.index("第 1 局（编号 9）"), exported.index("⚠ 名次没读出来"), exported)

    def test_match_meter_commit_round_preserves_non_summary_match_and_lazy_id(self):
        meter_logs = []
        id_calls = [0]
        clock = [0.0]
        procs = {1: Proc(1, 0, "evo.exe", 10, 0.0, 120.0)}

        def resolve_id():
            id_calls[0] += 1
            return 88

        with TemporaryDirectory() as tmp:
            meter = evo_usage.MatchMeter(
                root=1, path=Path(tmp) / "usage.json", log=meter_logs.append,
                clock=lambda: clock[0], now=lambda: datetime(2026, 12, 17, 10, 10, 0),
                snap=lambda: dict(procs), sys_times=lambda: (100.0, 200.0), cpus=8,
            )
            # 第 1 局无总结页 结束后进入 pending 此时未提交不应调 resolve_id
            meter.tick(True, 0, match_id=resolve_id)
            clock[0] = 300.0
            procs[1] = Proc(1, 0, "evo.exe", 10, 24.0, 140.0)
            meter.tick(False, 0, match_id=resolve_id)
            self.assertEqual(id_calls[0], 0)
            self.assertEqual(meter_logs, [])
            # 第 2 局开局前 post.finish 落库并调 commit_round 应提交第 1 局并带局号
            meter.commit_round(1, match_id=resolve_id)
            self.assertEqual(id_calls[0], 1)
            self.assertEqual(len(meter_logs), 1, meter_logs)
            self.assertIn("（编号 88）", meter_logs[0])
            # 第 2 局未落库 靶场或横幅闪回不应打断 cur 或借第 1 局计数误提交
            meter.tick(True, 1, match_id=resolve_id)
            meter.commit_round(1, match_id=resolve_id)
            self.assertIsNotNone(meter.cur)
            clock[0] = 600.0
            procs[1] = Proc(1, 0, "evo.exe", 10, 48.0, 150.0)
            meter.tick(False, 1, match_id=resolve_id)
            meter.finish(1, match_id=resolve_id)
            self.assertEqual(len(meter_logs), 1, meter_logs)
            self.assertEqual(id_calls[0], 1)

    def test_log_speed_counts_short_summary_inside_multiline_record_raw_and_reversed(self):
        import subprocess
        import sys
        from _bootstrap import TOOLS

        raw = (
            "2026-12-17 08:00:02 [WARN] [08:00:00] 第 1 局（编号 1）：第 - 名，击杀/助攻/击倒 1/0/1，伤害 200\n"
            "           ⚠ 总结页停留太短，还没等到数字稳定\n"
            "2026-12-17 08:01:02 [INFO] [08:01:00] 第 2 局（编号 2）：第 3 名，击杀/助攻/击倒 2/1/2，伤害 600\n"
            "非缩进外部输出 总结页停留太短 不应误计\n"
            "Fatal Python error: Aborted\n"
            "总结页停留太短 崩溃残段不应误计\n"
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "evo.log"
            for text in (raw, log_export.newest_first(raw)):
                path.write_bytes(text.encode("utf-8"))
                out = subprocess.check_output(
                    [sys.executable, str(TOOLS / "log_speed.py"), str(path)], encoding="utf-8"
                )
                self.assertIn("存了 2 次，其中没读完就离开 1 次", out, out)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LogDensityTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
