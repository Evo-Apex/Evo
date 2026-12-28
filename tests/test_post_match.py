"""对局结算状态机（code/post_match.py）排位推断、重连回填与跨局边界契约测试。

运行：python tests/test_post_match.py
"""

import ctypes
from datetime import datetime, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from _bootstrap import CODE, ensure_path

ensure_path(CODE)


def _import_post_match():
    if sys.platform != "win32":
        # 非 Windows 环境仅在导入前补齐系统依赖桩 避免脱离 Windows 无法复核状态机契约
        if not hasattr(ctypes, "WinDLL"):
            ctypes.WinDLL = mock.MagicMock(return_value=mock.MagicMock())
        if not hasattr(ctypes, "WINFUNCTYPE"):
            ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
        sys.modules.setdefault("winreg", mock.MagicMock())
    import modes
    import post_match
    import storage
    return modes, post_match, storage


modes, post_match, storage = _import_post_match()


def _hud_payload(started, ended, *, end="eliminated", own_dead=False, rp_delta=None,
                 kills=1, assists=0, damage=200, squads_left=5, mates=None, legend=None):
    return {
        "started": started,
        "ended": ended,
        "end": end,
        "saw_start": False,
        "own_dead": own_dead,
        "values": {
            "squads_left": squads_left,
            "kills": kills,
            "assists": assists,
            "participation": 0,
            "damage": damage,
            "rp_delta": rp_delta,
        },
        "mates": mates or [],
        "weapons": [],
        "legend": legend,
    }


class PostMatchContractTest(unittest.TestCase):
    def test_late_hud_keeps_edited_results(self):
        """总结页存下后人工修正五项，再收到同局 HUD，仍能补上未改的老板分。"""
        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        when = datetime(2026, 12, 18, 20)
        stamp = f"{when:{post_match.STAMP}}"
        summary = {"placement": 4, "kills": 2, "assists": 3, "damage": 900}
        mid = storage.insert_match(conn, {"ended_at": stamp, **summary})
        storage.save_readings(conn, mid, post_match.SOURCE_SUMMARY, summary, stamp)
        pm = post_match.PostMatch(conn, log=lambda *_: None)
        pm.on_summary_saved(mid, {"placement": 4}, when)
        edited = {"kills": 7, "assists": 0, "damage": 2301, "placement": 6, "rp_delta": 22}
        storage.update_match(conn, mid, {**edited, "edited": ",".join(edited), "needs_review": 0})
        hud = _hud_payload(when - timedelta(minutes=3), when, rp_delta=45, kills=4)
        hud["values"]["participation"] = 2
        pm.on_hud_final(hud)
        row = storage.get_match(conn, mid)
        self.assertEqual({k: row[k] for k in edited}, edited)
        self.assertIsNone(row["rp_source"])
        self.assertEqual(row["participation"], 2)
        self.assertEqual(row["needs_review"], 0)
        self.assertEqual({r["source"]: r["value"] for r in storage.readings_of(conn, mid, "kills")},
                         {post_match.SOURCE_SUMMARY: 2, post_match.SOURCE_HUD: 4})

    def test_manual_clears_and_unedited_backfill(self):
        """清空字段不再补回，仍按总结页优先、HUD 补缺。姓名清空后不自动绑回账号。"""
        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        when = datetime(2026, 12, 18, 20)
        stamp = f"{when:{post_match.STAMP}}"
        mid = storage.insert_match(conn, {"ended_at": stamp})
        storage.save_readings(conn, mid, post_match.SOURCE_SUMMARY, {"kills": 4, "damage": 900}, stamp)
        pm = post_match.PostMatch(conn, log=lambda *_: None)
        pm.on_summary_saved(mid, {"placement": None}, when)
        cleared = dict.fromkeys(("placement", "damage", "legend", "mode", "player_name", "participation"))
        storage.update_match(conn, mid, {**cleared, "edited": ",".join(cleared)})
        pm.on_hud_final(_hud_payload(when - timedelta(minutes=3), when, rp_delta=35, legend="恶灵", assists=2))
        pm.on_summary_mode(mid, modes.RANKED, when)
        pm.on_summary_later(mid, when, [], "Test", False)
        pm.set_account_id(19)
        row = storage.get_match(conn, mid)
        self.assertEqual({k: row[k] for k in cleared}, cleared)
        self.assertIsNone(row["account_id"])
        self.assertEqual((row["kills"], row["assists"], row["rp_delta"], row["rp_source"]),
                         (4, 2, 35, post_match.SOURCE_HUD))

    def test_manual_edit_during_settle(self):
        """另一连接在结算读行后、写入前提交手改，写入必须以最新 edited 为准。"""
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "matches.db"
            conn, panel = storage.connect(path), storage.connect(path)
            try:
                stamp = "2026-12-18 20:00:00"
                mid = storage.insert_match(conn, {"ended_at": stamp, "kills": 1, "rp_delta": 30})
                other = storage.insert_match(conn, {"ended_at": stamp, "kills": 8})
                storage.save_readings(conn, mid, post_match.SOURCE_XP, {"kills": 4, "rp_delta": 45, "assists": 2}, stamp)
                read = storage.readings_of

                def edit_after_read(db, match_id):
                    values = read(db, match_id)
                    storage.update_match(panel, mid, {"kills": 0, "rp_delta": None, "edited": "kills,rp_delta"})
                    return values

                with mock.patch.object(storage, "readings_of", side_effect=edit_after_read):
                    post_match.settle(conn, mid, log=lambda *_: None)
                row = storage.get_match(panel, mid)
                self.assertEqual((row["kills"], row["assists"], row["rp_delta"], row["rp_source"]), (0, 2, None, None))
                self.assertEqual(storage.get_match(panel, other)["kills"], 8)
            finally:
                panel.close()
                conn.close()

    def test_settle_ranked_inference_and_reconnect_backfill(self):
        """契约 1：rp_at_death / rp_before_win 推断排位不写 rp_delta，重连合并回填 legend/mode/map 不覆盖已有值。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 18, 20, 0, 0)
            stamp = f"{t0:%Y-%m-%d %H:%M:%S}"

            # 1a. 提前成盒（rp_at_death）且无 rp_delta / 经验值页：mode 推断为 ranked 且 rp_delta 保持 None
            early_death_id = storage.insert_match(conn, {"ended_at": stamp, "kills": 2, "damage": 410})
            storage.save_readings(
                conn, early_death_id, post_match.SOURCE_HUD,
                {"kills": 2, "damage": 410, "rp_at_death": -35, "end_screen": "eliminated"},
                stamp,
            )
            post_match.settle(conn, early_death_id, log=lambda *_: None)
            early_row = storage.get_match(conn, early_death_id)
            self.assertEqual(early_row["mode"], modes.RANKED)
            self.assertIsNone(early_row["rp_delta"])
            self.assertIsNone(early_row["rp_source"])

            # 1b. 吃鸡跳过经验值页（rp_before_win）：mode 推断为 ranked 且 rp_delta 保持 None
            champ_win_id = storage.insert_match(conn, {"ended_at": stamp, "placement": 1, "kills": 5, "damage": 1600})
            storage.save_readings(
                conn, champ_win_id, post_match.SOURCE_HUD,
                {"placement": 1, "kills": 5, "damage": 1600, "rp_before_win": 210, "end_screen": "champion"},
                stamp,
            )
            post_match.settle(conn, champ_win_id, log=lambda *_: None)
            champ_row = storage.get_match(conn, champ_win_id)
            self.assertEqual(champ_row["mode"], modes.RANKED)
            self.assertIsNone(champ_row["rp_delta"])
            self.assertIsNone(champ_row["rp_source"])

            # 1c. 已有非空 mode 不被覆盖
            pubs_id = storage.insert_match(conn, {"ended_at": stamp, "mode": modes.PUBS})
            storage.save_readings(
                conn, pubs_id, post_match.SOURCE_HUD,
                {"rp_at_death": 0, "end_screen": "eliminated"},
                stamp,
            )
            post_match.settle(conn, pubs_id, log=lambda *_: None)
            self.assertEqual(storage.get_match(conn, pubs_id)["mode"], modes.PUBS)

            # 2a. 掉线重连合并：后半局 legend/mode/map 均为 None 时全部回填，前半局被删除
            t_prev_end = t0 + timedelta(minutes=10)
            prev_id = storage.insert_match(conn, {
                "ended_at": f"{t_prev_end:%Y-%m-%d %H:%M:%S}",
                "legend": "班加罗尔",
                "mode": modes.RANKED,
                "map": "世界尽头",
            })
            storage.save_readings(
                conn, prev_id, post_match.SOURCE_HUD,
                {"end_screen": "stop", "kills": 1},
                f"{t_prev_end:%Y-%m-%d %H:%M:%S}",
            )
            mates = [
                {"slot": "hud1", "name": "MateAlpha", "legend": "恶灵"},
                {"slot": "hud2", "name": "MateBeta", "legend": "寻血猎犬"},
            ]
            storage.save_teammates(conn, prev_id, mates)

            t_reconn_start = t_prev_end + timedelta(minutes=2)
            t_reconn_end = t_reconn_start + timedelta(minutes=5)
            reconn_id = storage.insert_match(conn, {"ended_at": f"{t_reconn_end:%Y-%m-%d %H:%M:%S}"})
            pm = post_match.PostMatch(conn, log=lambda *_: None)
            pm.hud = _hud_payload(t_reconn_start, t_reconn_end, mates=mates)
            pm._merge_reconnect(reconn_id)

            self.assertIsNone(storage.get_match(conn, prev_id))
            merged = storage.get_match(conn, reconn_id)
            self.assertEqual(merged["legend"], "班加罗尔")
            self.assertEqual(merged["mode"], modes.RANKED)
            self.assertEqual(merged["map"], "世界尽头")

            # 2b. 掉线重连合并：后半局已有非空字段不被前半局覆盖
            t_prev2_end = t0 + timedelta(minutes=30)
            prev2_id = storage.insert_match(conn, {
                "ended_at": f"{t_prev2_end:%Y-%m-%d %H:%M:%S}",
                "legend": "旧传奇",
                "mode": modes.RANKED,
                "map": "风暴点",
            })
            storage.save_readings(
                conn, prev2_id, post_match.SOURCE_HUD,
                {"end_screen": "stop", "kills": 0},
                f"{t_prev2_end:%Y-%m-%d %H:%M:%S}",
            )
            storage.save_teammates(conn, prev2_id, mates)

            t_reconn2_start = t_prev2_end + timedelta(minutes=2)
            t_reconn2_end = t_reconn2_start + timedelta(minutes=4)
            reconn2_id = storage.insert_match(conn, {
                "ended_at": f"{t_reconn2_end:%Y-%m-%d %H:%M:%S}",
                "legend": "新传奇",
                "mode": modes.RANKED,
                "map": None,
            })
            pm2 = post_match.PostMatch(conn, log=lambda *_: None)
            pm2.hud = _hud_payload(t_reconn2_start, t_reconn2_end, mates=mates)
            pm2._merge_reconnect(reconn2_id)

            self.assertIsNone(storage.get_match(conn, prev2_id))
            merged2 = storage.get_match(conn, reconn2_id)
            self.assertEqual(merged2["legend"], "新传奇")
            self.assertEqual(merged2["mode"], modes.RANKED)
            self.assertEqual(merged2["map"], "风暴点")
        finally:
            conn.close()

    def test_cross_match_same_placement_and_back_to_back_champion(self):
        """契约 2：超窗连续同排名淘汰与连冠先 finish 旧局并记录新局，同局短间隔重复仍去重且总结页冠军不误切。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 18, 21, 0, 0)

            # 1. 连续两局同排名淘汰（间隔 12 分钟 > SAME_MATCH_SECONDS）
            pm_elim = post_match.PostMatch(conn, log=lambda *_: None)
            pm_elim.on_eliminated(5, 0.95, t0)
            # 同局短间隔重复同排名与异名次：去重/忽略
            pm_elim.on_eliminated(5, 0.96, t0 + timedelta(seconds=3))
            pm_elim.on_eliminated(4, 0.99, t0 + timedelta(seconds=5))
            self.assertEqual(pm_elim.elim, (5, 0.95, t0))

            m1_id = storage.insert_match(conn, {"placement": 5, "ended_at": f"{t0 + timedelta(seconds=10):%Y-%m-%d %H:%M:%S}"})
            storage.save_readings(conn, m1_id, post_match.SOURCE_SUMMARY, {"placement": 5}, f"{t0 + timedelta(seconds=10):%Y-%m-%d %H:%M:%S}")
            pm_elim.on_summary_saved(m1_id, {"placement": 5}, t0 + timedelta(seconds=10))

            # 12 分钟后漏看开局与大厅，再次第 5 名淘汰：必须先 finish 旧局再记新局
            t_next_elim = t0 + timedelta(minutes=12)
            pm_elim.on_eliminated(5, 0.97, t_next_elim)
            self.assertIsNone(pm_elim.match_id)
            self.assertEqual(pm_elim.elim, (5, 0.97, t_next_elim))
            pm_elim.finish()

            rows_after_elim = conn.execute("SELECT match_id, placement, ended_at FROM matches ORDER BY match_id").fetchall()
            self.assertEqual(len(rows_after_elim), 2)
            self.assertEqual([r["placement"] for r in rows_after_elim], [5, 5])
            self.assertEqual(rows_after_elim[1]["ended_at"], f"{t_next_elim:%Y-%m-%d %H:%M:%S}")

            # 2. 连续两局吃鸡（间隔 12 分钟 > SAME_MATCH_SECONDS）
            t_c0 = t0 + timedelta(hours=1)
            pm_champ = post_match.PostMatch(conn, log=lambda *_: None)
            pm_champ.on_champion(t_c0, post_match.SOURCE_CHAMPION)
            # 同局短间隔重复冠军横幅：保留首次时间戳
            pm_champ.on_champion(t_c0 + timedelta(seconds=2), post_match.SOURCE_CHAMPION)
            self.assertEqual(pm_champ.champion, t_c0)

            c1_id = storage.insert_match(conn, {"placement": 1, "ended_at": f"{t_c0 + timedelta(seconds=10):%Y-%m-%d %H:%M:%S}"})
            storage.save_readings(conn, c1_id, post_match.SOURCE_SUMMARY, {"placement": 1}, f"{t_c0 + timedelta(seconds=10):%Y-%m-%d %H:%M:%S}")
            pm_champ.on_summary_saved(c1_id, {"placement": 1}, t_c0 + timedelta(seconds=10))

            # 总结页标题即使晚到超过 SAME_MATCH_SECONDS 也不得误切新局
            pm_champ.on_champion(t_c0 + timedelta(minutes=5), post_match.SOURCE_SUMMARY)
            self.assertEqual(pm_champ.match_id, c1_id)
            self.assertEqual(pm_champ.champion, t_c0)

            # 12 分钟后新一局冠军横幅到达：先 finish 旧局并记录新局时间戳
            t_c1 = t_c0 + timedelta(minutes=12)
            pm_champ.on_champion(t_c1, post_match.SOURCE_CHAMPION)
            self.assertIsNone(pm_champ.match_id)
            self.assertEqual(pm_champ.champion, t_c1)
            pm_champ.finish()

            champ_rows = conn.execute(
                "SELECT match_id, placement, ended_at FROM matches WHERE match_id >= ? ORDER BY match_id",
                (c1_id,),
            ).fetchall()
            self.assertEqual(len(champ_rows), 2)
            self.assertEqual([r["placement"] for r in champ_rows], [1, 1])
            self.assertEqual(champ_rows[1]["ended_at"], f"{t_c1:%Y-%m-%d %H:%M:%S}")
        finally:
            conn.close()

    def test_xp_only_without_screenshot(self):
        """只看见一帧经验值页且截图写入失败，回大厅或停止记录都照常保存读数。"""
        xp = {"placement": 8, "kills": 2, "assists": 0, "rp_delta": -17,
              "rank_tier": "钻石", "rank_division": "II", "rank_progress": 895}
        for lobby in (False, True):
            with self.subTest(returned_to_lobby=lobby):
                conn = storage.connect(":memory:")
                self.addCleanup(conn.close)
                post = post_match.PostMatch(conn, log=lambda _: None)
                post.on_xp(xp, [], None, datetime(2026, 10, 16, 22, 27, 58))
                post.finish(returned_to_lobby=lobby)
                post.finish()  # 回大厅后再停止也不重复存
                rows = conn.execute("SELECT * FROM matches").fetchall()
                self.assertEqual(len(rows), 1)
                self.assertIsNone(rows[0]["evidence_path"])
                self.assertIsNone(rows[0]["damage"])
                self.assertEqual({k: rows[0][k] for k in xp}, xp)

    def test_late_spectate_eliminated_ignored_after_locked_placement(self):
        """契约 3：赛后总结页或无错经验值页锁定有效名次后，观战期迟到的他队淘汰横幅被忽略且不触发待确认。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 18, 22, 0, 0)

            # 子场景 A：总结页与无错经验值页均已确认第 3 名后，22 秒时收到他队第 2 名淘汰横幅
            logs_a = []
            pm_a = post_match.PostMatch(conn, log=logs_a.append)
            t_sum = t0
            m_a = storage.insert_match(conn, {"placement": 3, "ended_at": f"{t_sum:%Y-%m-%d %H:%M:%S}"})
            storage.save_readings(
                conn, m_a, post_match.SOURCE_SUMMARY, {"placement": 3}, f"{t_sum:%Y-%m-%d %H:%M:%S}",
            )
            pm_a.on_summary_saved(m_a, {"placement": 3}, t_sum)
            xp_a = {
                "rp_delta": 120, "placement": 3, "kills": 3, "assists": 2,
                "rank_tier": "钻石", "rank_division": "II", "rank_progress": 340,
            }
            pm_a.on_xp(xp_a, [], Path("xp_a.png"), t_sum + timedelta(seconds=10))

            pm_a.on_eliminated(2, 0.92, t_sum + timedelta(seconds=22))
            self.assertIsNone(pm_a.elim)
            row_a = storage.get_match(conn, m_a)
            self.assertEqual(row_a["placement"], 3)
            self.assertEqual(row_a["needs_review"], 0)
            sources_a = {r["source"] for r in storage.readings_of(conn, m_a)}
            self.assertNotIn(post_match.SOURCE_ELIM, sources_a)
            self.assertTrue(any("忽略迟到的淘汰画面第 2 名" in line for line in logs_a))

            # 子场景 B：仅无错经验值页已确认第 4 名后，20 秒时收到他队第 3 名淘汰横幅再 finish
            t_xp = t0 + timedelta(minutes=30)
            pm_b = post_match.PostMatch(conn, log=lambda *_: None)
            xp_b = {
                "rp_delta": 85, "placement": 4, "kills": 2, "assists": 1,
                "rank_tier": "钻石", "rank_division": "II", "rank_progress": 425,
            }
            pm_b.on_xp(xp_b, [], Path("xp_b.png"), t_xp)
            pm_b.on_eliminated(3, 0.90, t_xp + timedelta(seconds=20))
            self.assertIsNone(pm_b.elim)
            pm_b.finish()

            rows_b = conn.execute(
                "SELECT * FROM matches WHERE match_id > ? ORDER BY match_id", (m_a,),
            ).fetchall()
            self.assertEqual(len(rows_b), 1)
            row_b = rows_b[0]
            self.assertEqual(row_b["placement"], 4)
            self.assertEqual(row_b["needs_review"], 0)
            note_b = row_b["review_note"] or ""
            self.assertNotIn("名次对不上", note_b)
            self.assertNotIn("淘汰画面", note_b)
            sources_b = {r["source"] for r in storage.readings_of(conn, row_b["match_id"])}
            self.assertNotIn(post_match.SOURCE_ELIM, sources_b)
        finally:
            conn.close()

    def test_eliminated_still_backfills_missing_summary_and_splits_late_new_match(self):
        """契约 4：总结页缺名次时淘汰画面仍可正常回填，超窗新局淘汰画面仍先切旧局再记录新局。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 18, 23, 0, 0)

            # 子场景 A：总结页已存库但 placement=None，迟到的淘汰画面正常回填名次
            pm_fill = post_match.PostMatch(conn, log=lambda *_: None)
            m_fill = storage.insert_match(conn, {"placement": None, "ended_at": f"{t0:%Y-%m-%d %H:%M:%S}"})
            storage.save_readings(
                conn, m_fill, post_match.SOURCE_SUMMARY, {"placement": None}, f"{t0:%Y-%m-%d %H:%M:%S}",
            )
            pm_fill.on_summary_saved(m_fill, {"placement": None}, t0)
            pm_fill.on_eliminated(12, 0.91, t0 + timedelta(seconds=15))

            row_fill = storage.get_match(conn, m_fill)
            self.assertEqual(row_fill["placement"], 12)
            self.assertEqual(row_fill["needs_review"], 0)
            self.assertEqual(pm_fill.elim[0], 12)

            # 子场景 B：总结页已确认第 3 名且超过 SAME_MATCH_SECONDS 后收到新局淘汰画面，旧局不变且新局正常记录
            t_prev = t0 + timedelta(minutes=20)
            pm_split = post_match.PostMatch(conn, log=lambda *_: None)
            m_prev = storage.insert_match(conn, {"placement": 3, "ended_at": f"{t_prev:%Y-%m-%d %H:%M:%S}"})
            storage.save_readings(
                conn, m_prev, post_match.SOURCE_SUMMARY, {"placement": 3}, f"{t_prev:%Y-%m-%d %H:%M:%S}",
            )
            pm_split.on_summary_saved(m_prev, {"placement": 3}, t_prev)

            t_next = t_prev + timedelta(seconds=post_match.SAME_MATCH_SECONDS + 30)
            pm_split.on_eliminated(8, 0.90, t_next)
            self.assertIsNone(pm_split.match_id)
            self.assertIsNotNone(pm_split.elim)
            self.assertEqual(pm_split.elim[0], 8)
            self.assertEqual(storage.get_match(conn, m_prev)["placement"], 3)
            pm_split.finish()

            rows_split = conn.execute(
                "SELECT placement, needs_review FROM matches WHERE match_id >= ? ORDER BY match_id", (m_prev,),
            ).fetchall()
            self.assertEqual([(r["placement"], r["needs_review"]) for r in rows_split], [(3, 0), (8, 0)])
        finally:
            conn.close()

    def test_reopened_xp_ghost_hud_dedup(self):
        """契约 5：重开上一局经验值页伴随无开局证据幽灵 HUD 或孤立 hud_end 时不重复入库，新局不被误拦。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 20, 21, 0, 0)
            stamp = f"{t0:%Y-%m-%d %H:%M:%S}"
            xp_same = {
                "rp_delta": 42,
                "placement": 7,
                "kills": 2,
                "assists": 1,
                "rank_tier": "白金",
                "rank_division": "II",
                "rank_progress": 637,
                "raw": {},
            }

            # 第 1 局经总结页与经验值页正常落库
            pm = post_match.PostMatch(conn, log=lambda *_: None)
            m1_id = storage.insert_match(conn, {"placement": 7, "kills": 2, "ended_at": stamp})
            storage.save_readings(conn, m1_id, post_match.SOURCE_SUMMARY, {"placement": 7, "kills": 2}, stamp)
            pm.on_summary_saved(m1_id, {"placement": 7, "kills": 2}, t0)
            pm.on_xp(xp_same, [], None, t0 + timedelta(seconds=5))
            pm.finish(returned_to_lobby=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)

            # 真实采集时序 先 on_hud_end 再 on_xp 去重 随后回大厅延迟 on_hud_final 不得落库幽灵局
            t_reopen = t0 + timedelta(minutes=2)
            pm.on_hud_end(t_reopen)
            self.assertFalse(pm.on_xp(dict(xp_same), [], None, t_reopen + timedelta(seconds=2)))
            self.assertIsNone(pm.hud_end)
            pm.on_hud_final(_hud_payload(t_reopen - timedelta(seconds=10), t_reopen, end="xp"))
            self.assertIsNone(pm.hud)
            pm.finish(returned_to_lobby=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)

            # 已有无开局证据幽灵 HUD 且 end 为 summary 命中去重同样清除不落库
            t_reopen2 = t0 + timedelta(minutes=4)
            pm.hud = _hud_payload(t_reopen2 - timedelta(seconds=10), t_reopen2, end="summary")
            self.assertFalse(pm.on_xp(dict(xp_same), [], None, t_reopen2 + timedelta(seconds=1)))
            self.assertIsNone(pm.hud)
            pm.finish(returned_to_lobby=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)

            # 有新局开局信息 info 时不误拦截
            t_new_info = t0 + timedelta(minutes=10)
            xp_path = storage.DB_PATH.parent / "xp_reopen_test.png"
            pm.info = {"mode": modes.RANKED}
            pm.hud_end = t_new_info
            pm.on_xp({**xp_same, "rp_delta": 42}, [], xp_path, t_new_info + timedelta(seconds=2))
            pm.finish(returned_to_lobby=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 2)

            # 段位总分变化的新局不被误拦截
            t_new_score = t0 + timedelta(minutes=20)
            pm.hud_end = t_new_score
            pm.on_xp({**xp_same, "rank_progress": 679}, [], xp_path, t_new_score + timedelta(seconds=2))
            pm.finish(returned_to_lobby=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 3)
        finally:
            conn.close()

    def test_elimination_time_alone_is_not_a_new_round(self):
        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        logs = []
        pm = post_match.PostMatch(conn, log=logs.append)
        start = datetime(2026, 12, 20, 21)
        pm.on_eliminated(15, 0.99, start)
        pm.on_eliminated(8, 0.99, start + timedelta(minutes=10))
        pm.finish(returned_to_lobby=True)
        self.assertTrue(any("600 秒" in line and "忽略第 8 名" in line for line in logs))
        pm.on_eliminated(8, 0.99, start + timedelta(minutes=20))
        pm.finish()
        self.assertEqual([r[0] for r in conn.execute("SELECT placement FROM matches ORDER BY match_id")], [15, 8])

    def test_identical_xp_needs_new_round_evidence(self):
        """同战绩只能凭新开局或已核对的连续排位总分拆局，回看和不可靠的分差不拆。"""
        t0 = datetime(2026, 12, 20, 21)
        xp = {"rp_delta": -35, "placement": 16, "kills": 0, "assists": 0,
              "rank_tier": "钻石", "rank_division": "II", "rank_progress": 340, "raw": {}}
        path = storage.DB_PATH.parent / "test-xp.png"
        split = datetime.fromtimestamp(post_match.seasons.SEASON_META[31]["split2_start"])
        for name, expected, opts in (
            ("分差等于本局 RP", 2, {}),
            ("直排没见大厅", 2, {"straight": True}),
            ("跨小段总分连续", 2, {"before": 20, "division": "III",
                                  "progress": post_match.ranks.division_size("钻石", "III") - 15}),
            ("相同进度重开", 1, {"progress": 340}),
            ("上一局重开缺进度", 1, {"progress": None}),
            ("RP 漏读，仅进度变化", 1, {"rp": None, "problems": ["没读到 RP"]}),
            ("分差和 RP 冲突", 1, {"progress": 300}),
            ("同页动画变化", 1, {"delay": 4}),
            ("晚补经验页后 4 秒重读", 1, {"delay": 4, "late": True}),
            ("本次未核对", 1, {"problems": ["明细冲突"]}),
            ("上局手改 RP", 1, {"manual": True}),
            ("赛段重置", 1, {"start": split - timedelta(minutes=2)}),
            ("已有新局开局", 2, {"banner": True, "progress": 340}),
            ("开局没读出模式地图", 2, {"banner": True, "mode": None, "progress": 340}),
        ):
            with self.subTest(name=name):
                conn = storage.connect(":memory:")
                self.addCleanup(conn.close)
                logs = []
                pm = post_match.PostMatch(conn, log=logs.append)
                start = opts.get("start", t0)
                if opts.get("late"):
                    earlier = start - timedelta(minutes=3)
                    mid = storage.insert_match(conn, {"ended_at": earlier.strftime(post_match.STAMP), "placement": 16})
                    pm.on_summary_saved(mid, {"placement": 16, "kda": (0, 0, 0)}, earlier)
                before = opts.get("before", 340)
                pm.on_xp({**xp, "rank_progress": before}, [], path, start)
                if not opts.get("straight"):
                    pm.finish(returned_to_lobby=True)
                if opts.get("manual"):
                    storage.update_match(conn, 1, {"rp_delta": 0, "edited": "rp_delta"})
                if opts.get("banner"):
                    pm.on_match_start({"mode": opts.get("mode", modes.RANKED), "map": None, "raw_map": ""},
                                      start + timedelta(seconds=40))
                second = {**xp, "rank_progress": opts.get("progress", 305),
                          "rank_division": opts.get("division", "II"), "rp_delta": opts.get("rp", -35)}
                now = start + timedelta(seconds=opts.get("delay", 300))
                pm.on_xp(second, opts.get("problems", []), path, now)
                pm.finish(returned_to_lobby=True)
                rows = conn.execute("SELECT rank_progress, rp_delta FROM matches ORDER BY match_id").fetchall()
                self.assertEqual(len(rows), expected, logs)
                self.assertEqual(tuple(rows[0]), (before, 0 if opts.get("manual") else -35))
                if expected == 2:
                    self.assertEqual(tuple(rows[1]), (second["rank_progress"], -35))
                    pm.on_xp(second, [], path, now + timedelta(minutes=5))
                    pm.finish(returned_to_lobby=True)
                    self.assertEqual(len(storage.all_matches(conn)), 2)

    def test_zero_summary_after_new_banner(self):
        """四项同为零时，回看不重记，确有新开局才另记。"""
        from live_collect import SummaryWatcher

        conn = storage.connect(":memory:")
        self.addCleanup(conn.close)
        pm = post_match.PostMatch(conn, log=lambda *_: None)
        watcher = SummaryWatcher(None, {}, conn, pm, storage.DB_PATH.parent, pm.log, 10)
        values = dict(placement=None, squad_kills=0, kda=None, damage=0, survival_time=None, revives=0, respawns=0)
        results = {k: {"value": v, "score": 1, "status": "ok"} for k, v in values.items()}
        when = datetime(2026, 12, 20, 21)
        with mock.patch("live_collect._shot", return_value=True):
            watcher._record(results, [], [], when)
            pm.finish(returned_to_lobby=True)
            pm.info = {"mode": modes.RANKED, "map": "残月"}  # 残留的字段不等于开局信号
            watcher._record(results, [], [], when + timedelta(minutes=5))
            self.assertEqual(watcher.saved, 1)
            pm.on_match_start({"mode": modes.RANKED, "map": "残月", "raw_map": ""}, when + timedelta(minutes=6))
            watcher._record(results, [], [], when + timedelta(minutes=10))
            watcher._record(results, [], [], when + timedelta(minutes=10, seconds=1))
            self.assertEqual(watcher.saved, 2)
            pm.finish(returned_to_lobby=True)
            watcher._record(results, [], [], when + timedelta(minutes=15))
        self.assertEqual(len(storage.all_matches(conn)), 2)

    def test_insert_hud_only_formats_none_and_zero_fields(self):
        """契约 6：无总结页仅 HUD 入库日志中 None 显示为 - 且 0 保留为 0。"""
        conn = storage.connect(":memory:")
        try:
            t0 = datetime(2026, 12, 22, 20, 0, 0)

            logs_a = []
            pm_a = post_match.PostMatch(conn, log=logs_a.append)
            pm_a.on_hud_final({
                "started": t0,
                "ended": t0 + timedelta(minutes=8),
                "end": "eliminated",
                "saw_start": True,
                "own_dead": False,
                "values": {
                    "squads_left": None,
                    "kills": 7,
                    "assists": None,
                    "participation": None,
                    "damage": 0,
                    "rp_delta": None,
                },
                "mates": [],
                "weapons": [],
                "legend": None,
            })
            pm_a.finish()
            joined_a = "\n".join(logs_a)
            self.assertIn("第 - 名，击杀/助攻 7/-，老板分 -，伤害 0，RP -", joined_a)
            self.assertNotIn("None", joined_a)

            t1 = t0 + timedelta(minutes=20)
            logs_b = []
            pm_b = post_match.PostMatch(conn, log=logs_b.append)
            pm_b.on_hud_final({
                "started": t1,
                "ended": t1 + timedelta(minutes=5),
                "end": "eliminated",
                "saw_start": True,
                "own_dead": False,
                "values": {
                    "squads_left": 12,
                    "kills": 0,
                    "assists": 0,
                    "participation": 0,
                    "damage": None,
                    "rp_delta": -65,
                },
                "mates": [
                    {"slot": "hud1", "name": "MateA", "legend": "恶灵"},
                    {"slot": "hud2", "name": "MateB", "legend": "寻血猎犬"},
                ],
                "weapons": [],
                "legend": None,
            })
            pm_b.finish()
            joined_b = "\n".join(logs_b)
            self.assertIn("第 12 名，击杀/助攻 0/0，老板分 0，伤害 -，RP -65", joined_b)
            self.assertNotIn("None", joined_b)
        finally:
            conn.close()


def main() -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PostMatchContractTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
