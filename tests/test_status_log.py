"""状态打点：场景切换、预计与真实局号、心跳开销和日志转发导出。"""

from datetime import datetime
import io
import logging
from pathlib import Path
from queue import Queue
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

from _bootstrap import CODE, TOOLS, ensure_path

ensure_path(CODE)

import fake_game  # noqa: F401 先隔离数据文件夹
import evo_app
from in_match import STATE_ALIVE, STATE_DEAD, STATE_KNOCKED
import log_export
import match_recording
from pack_counter import PackCounter
from pack_vision import Screen
from post_match import PostMatch
import storage
import game_lang
import status_log
from status_log import StatusTracker


NOW = datetime(2026, 12, 24)


class StatusLogTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE matches(match_id INTEGER PRIMARY KEY AUTOINCREMENT)")
        self.conn.execute("INSERT INTO matches VALUES(41)")
        self.sql, self.logs = [], []
        self.conn.set_trace_callback(self.sql.append)
        self.cfg = status_log.load_config()
        self.match = SimpleNamespace(active=False, state=None, legend=None, _knock_muted=False, dead_at=None, saw_game=True,
                                     badge_votes=0, badge_mode=None, VOTES=2)
        self.packs = SimpleNamespace(counter=PackCounter(game_lang.load("packs.json")))
        self.seasons = SimpleNamespace(on=False, showing=False)
        self.post = SimpleNamespace(info={})
        self.tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg)

    def states(self):
        """只对照原状态模板。附加的局号和诊断字段单独核验。"""
        return [line.partition("｜局 ")[0] for line in self.logs]

    def frame(self, screen=None, tick=0, *, fresh=True, active_frame=True):
        self.tracker.observe(screen, self.match, self.packs, self.seasons, self.post,
                             tick=tick, now=NOW, fresh=fresh, active_frame=active_frame)

    def test_round_results_and_reentry(self):
        self.frame("lobby")
        self.assertFalse(self.sql)
        self.match.active = True
        self.post.info["mode"] = "ranked"
        self.frame("match_start")
        self.match.state = STATE_KNOCKED
        self.post.info.update(mode="pubs", legend="班加罗尔")
        self.frame(tick=1)
        self.frame("match_start", 2)
        self.match.state = STATE_ALIVE
        self.post.info.update(mode="ranked", legend="恶灵")
        self.frame(tick=4.99)
        self.assertEqual(self.states()[:2], ["00:00:00 [INFO] 在局外（识别到：大厅）",
                                           "00:00:00 [INFO] 在 #42(预计) 编号局内（开局画面｜排位）｜进局"])
        self.assertIn("倒地｜班加罗尔｜匹配", self.logs[2])
        self.assertIn("开局画面", self.logs[3])
        self.frame(tick=5)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #42(预计) 编号局内（存活｜恶灵｜排位）")
        self.match.state, self.match.dead_at = STATE_DEAD, NOW
        self.frame(tick=10)
        self.assertIn("成盒观战", self.logs[-1])
        self.match.active = False
        self.frame("champion", 11)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在局外（识别到：冠军横幅）｜离开 #42(预计)")
        self.frame("squad_out", 12)
        self.assertIn("小队已淘汰", self.logs[-1])
        self.frame("xp", 13)
        self.assertIn("经验值页", self.logs[-1])
        self.tracker.on_match_saved(48)
        self.frame("summary", 14)
        self.assertEqual(len(self.logs), 10)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在局外（识别到：结算总结页）｜入库 #48")
        self.assertEqual(len(self.sql), 1)
        self.conn.execute("INSERT INTO matches VALUES(48)")
        self.match.active = True
        self.match.state, self.match.dead_at = STATE_ALIVE, None
        self.frame(tick=15)
        self.assertIn("#49(预计)", self.logs[-1])
        self.match.active = False
        self.tracker.on_match_saved(49)
        self.frame("lobby", 16)
        self.assertEqual(len(self.logs), 12)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜离开 #49(预计)｜入库 #49")

    def test_1000_frames_one_select_no_writes_no_reformat(self):
        self.conn.execute("PRAGMA query_only=ON")
        self.sql.clear()
        self.match.active = True
        with mock.patch.object(self.tracker, "_publish", wraps=self.tracker._publish) as publish, \
                mock.patch.object(status_log, "load_config", side_effect=AssertionError), \
                mock.patch("builtins.open", side_effect=AssertionError):
            self.match.state = STATE_ALIVE
            self.frame()
            for i in range(1, 1001):
                self.frame(tick=i * 0.3)
                self.assertEqual(publish.call_count, 1 + i // 100)
            self.assertEqual(len(self.logs), 11)
            self.assertTrue(all("合并5次" in line and "新帧100" in line for line in self.logs[1:]))
        self.assertEqual(len(self.sql), 1)
        self.assertTrue(self.sql[0].lstrip().startswith("SELECT"))
        self.assertEqual(self.conn.total_changes, 1)
        self.assertEqual(self.conn.execute("SELECT * FROM matches").fetchall(), [(41,)])

    def test_snapshot_after_save_and_missed_ticks(self):
        self.tracker.report_interval = self.tracker.match_interval
        self.match.active = True
        self.match.saw_game = False
        self.frame()
        self.tracker.on_match_saved(48)
        self.frame(tick=4)
        self.frame(tick=5)
        self.frame(tick=19)
        self.frame(tick=19.99)
        self.frame(tick=20)
        self.assertEqual(len(self.logs), 5)
        self.assertIn("入库 #48", self.logs[1])
        self.assertEqual(self.states()[2:], ["00:00:00 [INFO] 在 #48 编号局内（对局中）"] * 3)
        self.match.state = STATE_KNOCKED
        self.frame(tick=21)
        self.tracker.finish(NOW)
        self.assertIn("（倒地）｜停止记录", self.logs[-1])

    def test_missing_starts_and_recovers_immediately(self):
        self.match.active, self.match.saw_game = True, False
        self.frame()
        self.frame(tick=5)
        self.assertIn("无新横幅", self.logs[-1])
        for tick in range(10, 35, 5):
            self.frame(tick=tick)
        self.assertEqual(len(self.logs), 2)
        self.frame(tick=35)
        self.assertIn("合并5次", self.logs[-1])
        self.assertIn("本人未见", self.logs[-1])
        self.match.saw_game = True
        self.frame(tick=36)
        self.assertEqual(len(self.logs), 4)
        self.assertIn("本人0.0秒前", self.logs[-1])
        self.assertNotIn("无新横幅", self.logs[-1])

    def test_new_evidence_only_and_recovery(self):
        self.match.active, self.match.state = True, STATE_ALIVE
        self.frame("match_start")
        self.assertIn("本人未见", self.logs[-1])
        self.frame(tick=1)
        self.frame(tick=5)
        self.frame(tick=6, fresh=False)
        self.frame(tick=7, active_frame=False)
        self.frame(tick=8, fresh=False, active_frame=False)
        # 待确认的返回大厅按钮使本帧跳过 HUD 检查，不能拿上一帧 saw_game 当命中。
        self.tracker.observe(None, self.match, self.packs, self.seasons, self.post, tick=10, now=NOW, hud_checked=False)
        self.assertIn("合并1次", self.logs[-1])
        self.assertIn("新帧2 缓存1 黑帧1 无有效图1", self.logs[-1])
        self.assertIn("本人5.0秒前 观战未见", self.logs[-1])
        self.assertIn("无新横幅", self.logs[-1])
        self.frame(tick=15)  # 恰逢下个定时点也必须报恢复
        self.assertIn("本人0.0秒前", self.logs[-1])
        self.match.state, self.match.dead_at = STATE_DEAD, NOW
        self.frame(tick=16)
        self.assertIn("本人1.0秒前 观战0.0秒前", self.logs[-1])
        self.frame(tick=20)
        self.tracker.finish(NOW)
        self.assertIn("合并1次", self.logs[-2])
        self.assertIn("未确认本局入库编号", self.logs[-1])

    def test_false_end_reuses_tag_until_lobby(self):
        self.match.started, self.match.active = NOW, True
        first = self.tracker.match_tag(self.match)
        self.frame()
        self.match.active = False
        self.frame("eliminated", tick=1)
        self.match.active = True
        self.assertEqual(self.tracker.match_tag(self.match), first)
        self.frame(tick=2)
        self.match.active = False
        self.frame("lobby", tick=3)
        self.assertIn(f"局 {first}｜未确认本局入库编号", self.logs[-1])
        self.match.active = True
        self.frame("match_start", tick=4)
        self.assertNotIn(first, self.logs[-1])
        self.assertIn("本人未见", self.logs[-1])

    def test_recording_outlives_match_and_restarts(self):
        # 只排队记录回调，不启动 OBS、ffmpeg 或后台线程。
        self.match.active, self.match.saw_start, self.match.started = True, True, None
        jobs = []
        with TemporaryDirectory() as tmp, mock.patch.object(match_recording.recorder, "find_ffmpeg", return_value=None), \
                mock.patch.object(match_recording.recorder, "enforce_limit"):
            path = Path(tmp).resolve() / "recordings" / "fake.mp4"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"video")

            def factory(ffmpeg, options, out_dir, *, log, rules):
                def finish(_info):
                    log("录像收尾")
                    return path
                return SimpleNamespace(out_dir=Path(out_dir).resolve(), start=lambda pid: log("录像开始"), finish=finish)

            recorder = match_recording.MatchRecorder(self.logs.append, settings=lambda: {}, data_dir=tmp,
                                                     factory=factory, find_pid=lambda: None, match_tag=self.tracker.match_tag)
            recorder.settings = lambda: {"recording_enabled": True}
            recorder._background = lambda job, name: jobs.append(job)
            first = self.tracker.match_tag(self.match)
            recorder._start(self.match, "match_start")
            jobs.pop()()
            self.frame("match_start")
            recorder._drain_start()
            image = match_recording.np.zeros((12, 12, 3), dtype=match_recording.np.uint8)
            snip = match_recording.Snip(image, [0, 0, 12, 12], [12, 12])
            recorder.kp_snips = [(0, snip)]
            recorder._finish()
            self.tracker.before_next_match()
            second = self.tracker.match_tag(self.match)
            recorder._start(self.match, "match_start")
            jobs.pop()()
            self.assertEqual(self.logs[-1], f"录像开始｜局 {second}")
            self.tracker.on_match_saved(50)
            self.frame("match_start", 20)
            self.assertIn(f"入库 #50｜局 {first}", self.logs[-2])
            self.assertIn(f"进局｜局 {second}", self.logs[-1])
            jobs.pop()()
            self.assertEqual(self.logs[-1], f"录像收尾｜局 {first}")
            recorder._save_pending()
            resumed = match_recording.MatchRecorder(self.logs.append, settings=lambda: {}, data_dir=tmp)
            self.assertEqual(resumed.pending[0]["match_tag"], first)
            self.assertNotEqual(first, second)
            resumed.settings, resumed.factory, resumed.find_pid = recorder.settings, factory, recorder.find_pid
            resumed._background = recorder._background
            resumed.match_tag = mock.Mock(side_effect=RuntimeError)
            resumed._start(self.match, "match_start")
            jobs.pop()()
            self.assertEqual(self.logs[-1], "录像开始")
            for invalid in (None, "broken\ntext", 42):
                match_recording._tagged(self.logs.append, invalid)("旧任务")
                self.assertEqual(self.logs[-1], "旧任务")

    def test_poll_errors_reset_without_match_tag(self):
        self.match.active, self.match.saw_start, self.match.started = True, True, None
        jobs = []

        def factory(ffmpeg, options, out_dir, *, log, rules):
            return SimpleNamespace(out_dir=out_dir, start=lambda pid: None, finish=lambda info: None,
                                   poll=mock.Mock())

        with TemporaryDirectory() as tmp, mock.patch.object(match_recording.recorder, "find_ffmpeg", return_value=None):
            recorder = match_recording.MatchRecorder(self.logs.append, settings=lambda: {}, data_dir=tmp,
                                                     factory=factory, find_pid=lambda: None)
            recorder.settings = lambda: {"recording_enabled": True}
            recorder._background = lambda job, name: jobs.append(job)
            for first in (True, False):
                recorder._start(self.match, "match_start")
                jobs.pop()()
                recorder._drain_start()
                if not first:
                    jobs.pop(0)()  # 上一局最后一次轮询、收尾到这时才执行
                    jobs.pop(0)()
                for error in (RuntimeError, RuntimeError, None, RuntimeError):
                    recorder.rec.poll.side_effect = error
                    recorder._poll(recorder.rec)
                    jobs.pop()()
                if first:
                    recorder._poll(recorder.rec)
                recorder._finish()
            jobs.pop()()
            self.assertFalse(jobs)
        # 两局共用日志函数。每局首次出错、恢复后再次出错各报一次。
        self.assertEqual(sum("后台检查状态出错" in line for line in self.logs), 4)

    def test_outside_backoff_and_reset(self):
        for mode, steps in (("clamp", [5, 15, 30, 60, 60]), ("cycle", [5, 15, 30, 60, 5, 15])):
            with self.subTest(mode=mode):
                self.logs.clear()
                self.tracker = StatusTracker(self.logs.append, config=self.cfg | {"backoff_mode": mode})
                tick = 0
                self.frame("lobby")
                for i, seconds in enumerate(steps, 1):
                    tick += seconds
                    self.frame("lobby", tick - 0.01)
                    self.assertEqual(len(self.logs), i)
                    self.frame("lobby", tick)
                    self.assertEqual(self.logs[-1], f"00:00:00 [INFO] 在局外（识别到：大厅）｜{seconds}s")
                self.frame("summary", tick + 1)
                self.frame("summary", tick + 6)
                self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：结算总结页）｜5s")

    def test_only_new_frames_confirm_flickering_scenes(self):
        self.frame("lobby")
        for page in (None, "lobby", None, None, "lobby"):
            self.frame(page)
        self.assertEqual(len(self.logs), 1)
        self.frame()
        for _ in range(5):
            self.frame(fresh=False)
        self.frame()
        self.assertEqual(len(self.logs), 1)
        self.frame()
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（等待识别画面）")
        for page in ("lobby", "lobby", None, "lobby", None, "lobby", "lobby"):
            self.frame(page)
        self.assertEqual(len(self.logs), 2)
        self.frame("lobby")
        self.assertEqual(len(self.logs), 3)
        self.frame("unrecognized")
        self.frame("unrecognized")
        self.assertEqual(len(self.logs), 3)
        self.frame("unrecognized")
        self.assertIn("未知画面", self.logs[-1])
        self.frame()
        self.frame("summary")
        self.assertIn("结算总结页", self.logs[-1])
        self.frame()
        self.frame()
        self.assertEqual(len(self.logs), 5)
        self.seasons.on = True
        self.frame()
        self.frame()
        self.assertEqual(len(self.logs), 5)
        self.frame()
        self.assertIn("等待数据页", self.logs[-1])
        self.seasons.showing = True
        self.frame()
        self.assertIn("赛季数据录入页", self.logs[-1])
        self.assertFalse(self.sql)

    def test_pack_counter_and_exit(self):
        self.frame("lobby")
        for tick, page in enumerate(("chooser", "other", "single", "single", "batch", "batch")):
            self.packs.counter.observe(Screen(page), tick)
            self.frame(tick=tick)
        self.assertEqual(self.logs[1:], ["00:00:00 [INFO] 在局外（进入开箱：开箱选择页）",
                                         "00:00:00 [INFO] 在局外（开箱：选1 动1 单1 多1）"])
        self.packs.counter.observe(Screen("outside"), 6)
        self.frame(tick=6)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（等待识别画面）｜离开开箱（共计 选1 动1 单1 多1）")
        self.frame(tick=11)
        self.assertIn("｜5s", self.logs[-1])
        self.assertFalse(self.sql)

    def test_pack_windows_count_entries_and_stop(self):
        self.frame("chooser")
        for i in range(8):
            self.frame("chooser", i * 0.5)
            self.frame("transition", i * 0.5 + 0.1)
            self.frame("transition", i * 0.5 + 0.2)
        self.assertEqual(len(self.logs), 1)
        self.frame("transition", 5)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（开箱：选8 动8 单0 多0）")
        for i in range(6, 20):
            self.frame("single" if i % 2 == 0 else "transition", i)
        self.assertEqual(len(self.logs), 2)
        self.frame("transition", 20)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（开箱：选0 动7 单7 多0）")
        self.frame("batch", 21)
        self.frame("lobby", 22)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜离开开箱（共计 选8 动15 单7 多1）")
        self.frame("chooser", 23)
        self.frame("transition", 24)
        self.frame("single", 28)
        self.assertIn("开箱：选1 动1 单1 多0", self.logs[-1])
        self.tracker.finish(NOW)
        self.tracker.finish(NOW)
        self.assertEqual(len(self.logs), 7)
        self.assertIn("停止记录｜离开开箱（共计 选1 动1 单1 多0）", self.logs[-1])

    def test_match_pack_transitions_merge_on_one_line(self):
        self.match.active = True
        self.frame("match_start")
        self.match.active = False
        self.tracker.on_match_saved(42)
        self.frame("chooser", 1)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在局外（进入开箱：开箱选择页）｜离开 #42(预计)｜入库 #42")
        self.conn.execute("INSERT INTO matches VALUES(42)")
        self.match.active = True
        self.frame("match_start", 6)
        self.assertEqual(len(self.logs), 3)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #43(预计) 编号局内（开局画面）｜进局｜离开开箱（共计 选1 动0 单0 多0）")

    def test_pack_lines_go_to_pack_log_only(self):
        # 真实开箱观察器带 _pack_log 时 开箱相关行只进 packs.log 主日志不出现开箱字样
        pack_lines = []
        self.packs._pack_log = lambda now, message, level="INFO": pack_lines.append((level, message))
        self.match.active = True
        self.frame("match_start")
        self.match.active = False
        self.tracker.on_match_saved(42)
        self.frame("chooser", 1)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在局外｜离开 #42(预计)｜入库 #42")
        self.assertEqual(pack_lines[-1], ("INFO", "在局外（进入开箱：开箱选择页）"))
        self.frame("transition", 6)
        self.assertEqual(pack_lines[-1], ("INFO", "在局外（开箱：选1 动1 单0 多0）"))
        self.frame("lobby", 7)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）")
        self.assertEqual(pack_lines[-1], ("INFO", "离开开箱（共计 选1 动1 单0 多0）"))
        self.frame("single", 8)
        self.tracker.finish(NOW)
        self.assertEqual(pack_lines[-1], ("INFO", "在局外（识别到：单包奖励页）｜停止记录｜离开开箱（共计 选0 动0 单1 多0）"))
        for line in self.logs:
            self.assertFalse(any(word in line for word in ("开箱", "传家宝", "已记账", "奖励页")), line)

    def test_sequence_real_id_and_direct_next_match(self):
        self.conn.execute("DELETE FROM matches")
        self.sql.clear()
        self.match.active = True
        self.frame("match_start")
        self.frame()
        self.frame("match_start")  # 跳伞阶段横幅闪回
        self.assertIn("#42(预计)", self.logs[-1])
        self.assertEqual(len(self.sql), 1)
        self.tracker.on_match_saved(42)
        self.frame()
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #42 编号局内（对局中）｜入库 #42")
        size = len(self.logs)
        self.tracker.on_match_saved(42)
        self.frame()
        self.assertEqual(len(self.logs), size)
        self.conn.execute("INSERT INTO matches VALUES(50)")
        self.tracker.before_next_match()
        self.tracker.on_match_saved(50)
        self.frame("match_start")
        self.assertIn("在 #51(预计) 编号局内", self.logs[-1])
        # 之前同一局已经确认 #42。第二个编号不能硬挂到任一局上。
        self.assertIn("入库 #50｜归属待核对", self.logs[-3])
        self.assertNotIn("｜局 ", self.logs[-3])
        self.assertNotIn("入库", self.logs[-1])
        self.assertIn("｜局 " + self.tracker._prefix + "-2", self.logs[-1])
        self.assertEqual(len(self.sql), 3)
        self.frame()  # 已离开开局横幅
        self.tracker.on_match_saved(55)
        self.tracker.finish(NOW)
        self.tracker.finish(NOW)
        self.assertEqual(sum("入库 #55" in line for line in self.logs), 1)
        self.assertIn("在 #55 编号局内", self.logs[-1])

    def test_delayed_save_does_not_confirm_next_match(self):
        self.match.active = True
        self.frame("match_start")
        self.frame(tick=1)
        self.frame(tick=5)
        self.tracker.before_next_match()
        self.frame("match_start", 65)
        self.assertTrue(any("本人60.0秒前" in line for line in self.logs))
        self.tracker.on_match_saved(47)  # 上一局在新横幅的第二帧才补存成功
        self.frame("match_start", 66)
        self.assertIn("入库 #47｜归属待核对", self.logs[-1])
        self.assertNotIn("｜局 ", self.logs[-1])
        self.frame(tick=69)
        self.frame(tick=70)
        self.tracker.finish(NOW, tick=81)
        self.assertFalse(any("在 #47 编号局内" in line for line in self.logs))
        self.assertIn("本人11.0秒前", self.logs[-2])
        self.assertIn("未确认本局入库编号", self.logs[-1])

    def test_stop_on_next_banner_does_not_claim_delayed_save(self):
        self.match.active = True
        self.frame("match_start")
        self.frame()
        self.tracker.before_next_match()
        self.frame("match_start", 65)
        self.tracker.on_match_saved(47)  # 停采时才补存成功，已没有下一帧
        self.tracker.finish(NOW)
        self.assertIn("入库 #47｜归属待核对", self.logs[-3])
        self.assertNotIn("｜局 ", self.logs[-3])
        self.assertNotIn("在 #47 编号局内", self.logs[-2])
        self.assertIn("未确认本局入库编号", self.logs[-1])

    def test_multiple_saves_in_one_frame_leave_match_unconfirmed(self):
        self.match.active = True
        self.frame("match_start")
        self.match.active = False
        self.tracker.on_match_saved(42)
        self.tracker.on_match_saved(43)
        self.frame("summary")
        self.tracker.finish(NOW)
        self.assertIn("入库 #42、#43｜归属待核对", self.logs[-3])
        self.assertNotIn("｜局 ", self.logs[-3])
        self.assertIn("未确认本局入库编号", self.logs[-1])

    def test_two_summaries_do_not_share_a_tag(self):
        self.match.active = True
        self.frame("match_start")
        self.match.active = False
        for mid in (42, 43):
            self.tracker.on_match_saved(mid)
            self.frame("summary", mid)
        self.assertIn("入库 #42｜局 ", self.logs[-2])
        self.assertIn("入库 #43｜归属待核对", self.logs[-1])
        self.assertNotIn("｜局 ", self.logs[-1])

    def test_finish_outside_combines_saves_and_is_idempotent(self):
        self.frame("summary")
        self.tracker.on_match_saved(42)
        self.tracker.on_match_saved(43)
        self.tracker.finish(NOW)
        self.tracker.finish(NOW)
        self.assertEqual(len(self.logs), 2)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：结算总结页）｜停止记录｜入库 #42、#43")
        self.assertFalse(self.sql)

    def test_custom_templates_clock_and_session_number(self):
        self.cfg.update(time_format="%H.%M", match_interval_seconds=2.5, match_report_seconds=2.5, level="WARN")
        self.cfg["formats"]["line"] = "{level}@{time} {message}"
        self.cfg["states"]["in_match"] = "{tag}/{scene}"
        self.cfg["match_tags"]["session"] = "局次{number}"
        self.cfg["scenes"]["hud"] = "战斗"
        self.cfg["events"].update(enter="开始 {state}", snapshot="仍在 {state}")
        self.tracker = StatusTracker(self.logs.append, config=self.cfg)
        self.match.active = True
        with mock.patch.object(status_log.time, "monotonic", side_effect=[1, 3.49, 3.5]):
            for _ in range(3):
                self.frame(tick=None)
        self.assertEqual(self.states(), ["WARN@00.00 开始 局次1/战斗", "WARN@00.00 仍在 局次1/战斗"])
        self.cfg.update(inline_time_level=False, match_interval_seconds=10001)
        self.cfg["formats"]["body"] = "状态 {message}"
        self.conn.close()
        self.tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg)
        self.frame()
        self.frame(tick=10000)
        self.assertEqual(self.states()[2:], ["状态 开始 局次1/战斗"])

    def test_custom_scenes_intervals_and_pack_templates(self):
        self.cfg.update(inline_time_level=False, outside_intervals_seconds=[2], pack_intervals_seconds=[1, 3],
                        backoff_mode="cycle", debounce_scenes=["xp"], stable_frames=2, pack_scenes=["batch", "chooser"])
        self.cfg["states"]["outside"] = "看到{scene}"
        self.cfg["scenes"]["chooser"] = "挑选"
        self.cfg["pack_labels"]["chooser"] = "挑"
        self.cfg["formats"].update(pack_item="{count}次{label}", pack_separator="/")
        self.cfg["events"].update(heartbeat="{state}+{seconds}", pack_enter="开始{scene}",
                                  pack="{seconds}秒 {counts}", pack_leave="{state} 累计{counts}")
        self.tracker = StatusTracker(self.logs.append, config=self.cfg)
        self.frame("lobby")
        self.frame("xp")
        self.assertEqual(self.logs, ["看到大厅"])
        self.frame("xp")
        self.frame("xp", 2)
        self.frame("chooser", 3)
        self.frame("chooser", 4)
        self.frame("batch", 5)
        self.frame("batch", 7)
        self.frame("batch", 8)
        self.frame("single", 9)
        self.assertEqual(self.logs[1:], ["看到经验值页", "看到经验值页+2", "开始挑选", "1秒 0次多/1次挑",
                                         "3秒 1次多/0次挑", "1秒 0次多/0次挑", "看到单包奖励页 累计1次多/1次挑"])

    def test_disabled_and_invalid_config(self):
        self.match.active = True
        for patch in ({"enabled": False}, {"level": "DEBUG"}, {"match_interval_seconds": -1},
                      {"outside_intervals_seconds": []}, {"pack_intervals_seconds": [0]},
                      {"backoff_mode": "bad"}, {"stable_frames": 0}):
            with mock.patch.object(logging.getLogger("evo"), "warning"):
                self.tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg | patch)
                self.frame()
                self.tracker.on_match_saved(42)
                self.tracker.finish()
        self.assertFalse(self.logs)
        self.assertFalse(self.sql)
        self.cfg["events"]["enter"] = "{missing}"
        self.tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg)
        with self.assertLogs("evo", level="WARNING") as logs:
            self.frame()
            self.frame()
        self.assertEqual(len(logs.records), 1)

    def test_badge_and_muted_knocks(self):
        self.match.active, self.match.state = True, STATE_ALIVE
        self.match.badge_mode, self.match.badge_votes = "pubs", 1
        self.frame()
        self.assertNotIn("匹配", self.logs[-1])
        self.match.badge_votes = 2
        self.frame(tick=5)
        self.assertIn("存活｜匹配", self.logs[-1])
        self.match._knock_muted = True
        for i in range(100):
            self.match.state = STATE_ALIVE if i % 2 else STATE_KNOCKED
            self.frame(tick=5 + i / 20)
        self.frame(tick=10)
        self.assertEqual(len(self.logs), 3)
        self.assertIn("待确认", self.logs[-1])

    def test_levels_formatter_and_export(self):
        stream = io.StringIO()
        logger = logging.Logger("status-test", logging.INFO)
        handler = logging.StreamHandler(stream)
        handler.setFormatter(evo_app._EvoFormatter())
        logger.addHandler(handler)
        for level in ("INFO", "WARN", "ERROR"):
            cfg = self.cfg | {"level": level}
            self.tracker = StatusTracker(self.logs.append, config=cfg)
            self.frame("xp")
            self.assertEqual(self.logs[-1], f"00:00:00 [{level}] 在局外（识别到：经验值页）")
            for log in (evo_app._make_log(logger), logger.info, logger):
                self.tracker = StatusTracker(log, config=cfg)
                self.frame("xp")
                self.assertRegex(stream.getvalue().splitlines()[-1],
                                 rf"^\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d \[{level}\] 在局外（识别到：经验值页）$")
        raw = stream.getvalue()
        exported = log_export.newest_first(raw)
        self.assertIn("│  [ERROR] 在局外", exported.splitlines()[0])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "evo.log"
            for text in (raw, exported):
                path.write_text(text, encoding="utf-8")
                self.assertEqual([body for _, body in log_export.chronological_entries(path)],
                                 ["在局外（识别到：经验值页）"] * 9)
                out = subprocess.check_output([sys.executable, str(TOOLS / "log_speed.py"), str(path)], encoding="utf-8")
                self.assertIn("经验值页：进了 0 次", out)

    def test_collect_process_forwards_explicit_level(self):
        queue = Queue()

        def collect(*, log, **kwargs):
            self.tracker = StatusTracker(log, config=self.cfg | {"level": "WARN"})
            self.frame("lobby")

        with mock.patch("live_collect.collect", side_effect=collect):
            evo_app.collect_process(None, queue)
        self.assertEqual(queue.get_nowait(), ("log", logging.WARNING, "在局外（识别到：大厅）"))
        self.assertTrue(queue.empty())

    def test_idle_and_black_screen_pause_and_resume(self):
        # 局外切出或画面静止超过 stale_pause_seconds 后暂停 之后数小时零写入 恢复画面后重新计时
        self.frame("lobby", tick=0)
        self.frame("lobby", tick=1, fresh=False)
        self.frame("lobby", tick=5, fresh=False)
        self.frame("lobby", tick=16, fresh=False)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜画面静止，暂停打点")
        count = len(self.logs)
        for t in (20, 60, 120, 600, 3600):
            self.frame("lobby", tick=t, fresh=False)
        self.assertEqual(len(self.logs), count)
        self.frame("lobby", tick=3601, fresh=True)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜恢复画面")
        self.frame("lobby", tick=3606, fresh=True)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜5s")

        # 局内切屏黑屏 暂停后零刷屏 暂停期间有入库仍立即补记 恢复时不连发积压快照
        self.logs.clear()
        self.match.active, self.match.state = True, STATE_ALIVE
        self.frame("match_start", tick=0)
        self.frame(tick=1, active_frame=False)
        self.frame(tick=16, active_frame=False)
        self.assertIn("画面静止，暂停打点", self.logs[-1])
        count = len(self.logs)
        for t in (25, 100, 1000):
            self.frame(tick=t, active_frame=False)
        self.assertEqual(len(self.logs), count)
        self.tracker.on_match_saved(48)
        self.frame(tick=1005, active_frame=False)
        self.assertIn("入库 #48", self.logs[-1])
        self.frame(tick=2000, active_frame=True)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #48 编号局内（存活）｜恢复画面")
        self.frame(tick=2004.9, active_frame=True)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #48 编号局内（存活）｜恢复画面")
        self.frame(tick=2005, active_frame=True)
        self.assertIn("恢复画面", self.logs[-1])
        self.frame(tick=2030)
        self.assertEqual(self.states()[-1], "00:00:00 [INFO] 在 #48 编号局内（存活）")

        # 开箱页静止挂机 暂停时不误报离开开箱 恢复并离页后仍输出完整累计
        self.logs.clear()
        self.match.active = False
        self.frame("chooser", tick=0)
        self.frame("chooser", tick=1, fresh=False)
        self.frame("chooser", tick=16, fresh=False)
        self.assertIn("画面静止，暂停打点", self.logs[-1])
        self.assertNotIn("离开开箱", self.logs[-1])
        count = len(self.logs)
        for t in (30, 120, 3600):
            self.frame("chooser", tick=t, fresh=False)
        self.assertEqual(len(self.logs), count)
        self.frame("lobby", tick=3605, fresh=True)
        self.assertEqual(self.logs[-1], "00:00:00 [INFO] 在局外（识别到：大厅）｜离开开箱（共计 选1 动0 单0 多0）")

    def test_firing_range_uses_backoff_and_resolves_legend_name(self):
        self.match.active = True
        self.match.saw_start = False
        self.match.state = STATE_ALIVE
        self.match.legend = "wraith"
        self.match.hud = SimpleNamespace(legends=SimpleNamespace(name=lambda slug: {"wraith": "恶灵"}[slug]))
        self.frame(tick=0)
        self.assertEqual(self.states(), ["00:00:00 [INFO] 在 #42(预计) 编号局内（存活｜恶灵）｜进局"])
        for t in (4.9, 5, 19.9, 20, 49.9, 50, 109.9, 110, 169.9, 170):
            self.frame(tick=t)
        # 依次 5s 15s 30s 60s 60s 共 1 条进局 5 条快照 不按 5s 固定刷屏
        self.assertEqual(len(self.logs), 6)

    def test_season_stale_frames_no_flip_flop(self):
        self.seasons.on = True
        self.seasons.showing = True
        self.frame(tick=0)
        self.assertEqual(self.logs, ["00:00:00 [INFO] 在局外（识别到：赛季数据录入页）"])
        for i in range(1, 20):
            # 模拟 live_collect 在非新帧调 seasons.skip_frame 把 showing 置 False
            self.seasons.showing = False
            self.frame(tick=i * 0.3, fresh=False)
            self.seasons.showing = True
            self.frame(tick=i * 0.3 + 0.1, fresh=True)
        # 5s 时最多 1 条正常心跳 不出现 season 与 season_waiting 往返刷屏
        self.assertTrue(all("等待数据页" not in line for line in self.logs))
        self.assertLessEqual(len(self.logs), 2)

    def test_post_match_callback_survives_account_switch(self):
        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        match_id = storage.insert_match(conn, {"played_at": "2026-12-24 00:00:00"})
        post = PostMatch(conn, log=lambda _msg: None, on_match_saved=self.tracker.on_match_saved)
        post.account_id = 1
        post.on_summary_saved(match_id, {}, NOW)
        post.set_account_id(2)  # 切号会清空 post.saved 但回调在落库时已直推给 tracker
        self.assertEqual(post.saved, [])
        self.frame("summary", tick=1)
        self.assertEqual(self.logs[-1], f"00:00:00 [INFO] 在局外（识别到：结算总结页）｜入库 #{match_id}")

    def test_cached_next_id_on_flicker_and_invalidation_on_save(self):
        for i in range(5):
            self.match.active = True
            self.frame("match_start", tick=i * 2)
            self.match.active = False
            self.frame("lobby", tick=i * 2 + 1)
        self.assertEqual(len(self.sql), 1)
        self.tracker.on_match_saved(48)
        self.conn.execute("INSERT INTO matches VALUES(48)")
        self.match.active = True
        self.frame("match_start", tick=20)
        self.assertIn("#49(预计)", self.logs[-1])
        self.assertEqual(len(self.sql), 3)  # 首次 SELECT 加测试 INSERT 加失效后 SELECT

    def test_defensive_config_clock_and_safe_disable(self):
        # 只写 enabled false 时静默关闭 不误报 WARNING 不留数据库连接
        with mock.patch.object(logging.getLogger("evo"), "warning") as warn:
            tracker = StatusTracker(self.logs.append, self.conn, config={"enabled": False})
        self.assertFalse(tracker.enabled)
        self.assertIsNone(tracker.conn)
        warn.assert_not_called()

        # 极小间隔 非法类型 字符串场景列表都安全禁用 不抛 OverflowError
        for bad in ({"match_interval_seconds": 1e-308}, {"match_interval_seconds": 0.1},
                    {"stale_pause_seconds": -1}, {"debounce_scenes": "lobby"},
                    {"pack_scenes": "chooser"}, {"scenes": []}):
            with mock.patch.object(logging.getLogger("evo"), "warning"):
                tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg | bad)
            self.assertFalse(tracker.enabled)
            self.assertIsNone(tracker.conn)

        # OSError 禁用时不把本机完整路径和用户名写进日志
        with self.assertLogs("evo", level="WARNING") as cap:
            self.tracker._disable(FileNotFoundError(2, "No such file or directory",
                                                    r"C:\Users\secret_user\status_log.json"))
        self.assertNotIn("secret_user", cap.output[0])
        self.assertNotIn(r"C:\Users", cap.output[0])
        self.assertIsNone(self.tracker.conn)

        # NaN 和回退时钟不崩溃不刷屏不卡死 inline_time_level 遵循 formats.body finish 释放 conn
        cfg = self.cfg | {"formats": self.cfg["formats"] | {"body": "BODY:{message}"}}
        self.logs.clear()
        self.tracker = StatusTracker(self.logs.append, self.conn, config=cfg)
        self.match.active = True
        self.frame(tick=100)
        self.assertTrue(self.logs[-1].startswith("00:00:00 [INFO] BODY:在 #42(预计)"))
        with mock.patch.object(status_log.time, "monotonic", return_value=101.0):
            self.frame(tick=float("nan"))
        self.assertEqual(len(self.logs), 1)
        self.frame(tick=10)  # 时钟回退时重新锚定到 15 不卡死到 105
        self.frame(tick=14.9)
        self.assertEqual(len(self.logs), 1)
        self.frame(tick=15)
        self.assertEqual(len(self.logs), 2)
        self.tracker.finish(NOW)
        self.assertIsNone(self.tracker.conn)

        # 运行期意外异常由 observe 捕获并自动降级 不拖垮采集循环
        self.tracker = StatusTracker(self.logs.append, self.conn, config=self.cfg)
        with self.assertLogs("evo", level="WARNING"):
            self.tracker.observe(None, object(), self.packs, self.seasons, self.post, tick=0, now=NOW)
        self.assertFalse(self.tracker.enabled)
        self.assertIsNone(self.tracker.conn)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StatusLogTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
