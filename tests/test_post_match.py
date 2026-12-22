"""对局结算状态机（code/post_match.py）排位推断、重连回填与跨局边界契约测试。

运行：python tests/test_post_match.py
"""

import ctypes
from datetime import datetime, timedelta
import sys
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


def main() -> bool:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PostMatchContractTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main()
