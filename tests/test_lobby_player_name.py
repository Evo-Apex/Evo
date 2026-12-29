"""大厅玩家名独立上报、来源权威度与历史已知玩家名仲裁契约测试。

运行：python tests/test_lobby_player_name.py
"""

import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

import _bootstrap  # noqa: F401
import lobby
import storage
from post_match import PostMatch


def _insert_match(conn, when, player_name=None, edited=None):
    return storage.insert_match(
        conn,
        {
            "ended_at": f"{when:%Y-%m-%d %H:%M:%S}",
            "mode": "ranked",
            "placement": 5,
            "kills": 2,
            "assists": 1,
            "damage": 600,
            "player_name": player_name,
            "edited": edited,
            "needs_review": 0,
        },
    )


class LobbyPlayerNameAuthorityTests(unittest.TestCase):
    def test_summary_misread_corrected_by_lobby_and_backfills_session_match(self):
        conn = storage.connect(":memory:")
        try:
            logs = []
            post = PostMatch(conn, log=logs.append)
            t0 = datetime(2026, 12, 20, 21, 0, 0)
            m1 = _insert_match(conn, t0)
            post.on_summary_saved(m1, {"placement": 5}, t0, player_name="Komaeda301")
            self.assertEqual(post.player_name, "Komaeda301")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Komaeda301")

            # 手改过玩家名的局不应被会话回修覆盖
            m_edited = _insert_match(conn, t0 + timedelta(minutes=1), player_name="Komaeda301", edited="player_name")
            post.saved.append(m_edited)

            post.on_player_name("Komaeda307", t0 + timedelta(minutes=2), "大厅")
            self.assertEqual(post.player_name, "Komaeda307")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Komaeda307")
            self.assertEqual(storage.get_match(conn, m_edited)["player_name"], "Komaeda301")
        finally:
            conn.close()

    def test_lobby_locked_name_not_regressed_by_summary_misread(self):
        conn = storage.connect(":memory:")
        try:
            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 21, 10, 0)
            post.on_player_name("Komaeda307", t0, "大厅")
            m1 = _insert_match(conn, t0 + timedelta(minutes=5))
            post.on_summary_saved(m1, {"placement": 3}, t0 + timedelta(minutes=5), player_name="Komaeda301")
            self.assertEqual(post.player_name, "Komaeda307")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Komaeda307")
        finally:
            conn.close()

    def test_same_name_lobby_confirmation_upgrades_in_match_authority(self):
        conn = storage.connect(":memory:")
        try:
            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 21, 20, 0)
            post.on_player_name("Komaeda307", t0, "对局中")
            post.on_player_name("Komaeda307", t0 + timedelta(seconds=30), "大厅")
            post.on_player_name("Komaeda301", t0 + timedelta(minutes=5), "总结页")
            self.assertEqual(post.player_name, "Komaeda307")
        finally:
            conn.close()

    def test_known_db_name_arbitrates_same_or_lower_source_conflict_without_hot_query(self):
        conn = storage.connect(":memory:")
        try:
            t_hist = datetime(2026, 12, 19, 20, 0, 0)
            _insert_match(conn, t_hist, player_name="Komaeda307")

            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 22, 0, 0)
            m1 = _insert_match(conn, t0)
            post.on_summary_saved(m1, {"placement": 4}, t0, player_name="Komaeda301")
            self.assertEqual(post.player_name, "Komaeda301")

            # 初始化已缓存历史规范名 冲突仲裁期间不应重新全表扫描
            queries = []
            conn.set_trace_callback(queries.append)
            try:
                post.on_player_name("Komaeda307", t0 + timedelta(minutes=5), "总结页")
            finally:
                conn.set_trace_callback(None)

            self.assertEqual(post.player_name, "Komaeda307")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Komaeda307")
            self.assertFalse(any("lobby_readings" in q or "player_names" in q for q in queries), queries)
        finally:
            conn.close()

    def test_lobby_watcher_reports_stable_name_without_rank(self):
        conn = storage.connect(":memory:")
        try:
            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 22, 30, 0)
            m1 = _insert_match(conn, t0)
            post.on_summary_saved(m1, {"placement": 6}, t0, player_name="Komaeda301")

            blank_with_name = {
                "name": "Komaeda307",
                "tier": None,
                "division": None,
                "progress": None,
                "score": None,
                "text_division": None,
                "emblem": None,
            }
            reader = SimpleNamespace(
                cfg={"give_up_blank_reads": 2, "max_reads": 6, "language": "zh-CN"},
                read=lambda _frame, **_kw: dict(blank_with_name),
            )
            watcher = lobby.LobbyWatcher(reader, post, conn, lambda _: None)
            watcher.update("lobby", "frame1", t0 + timedelta(seconds=10))
            # 单帧尚未防抖确认
            self.assertEqual(post.player_name, "Komaeda301")
            watcher.update("lobby", "frame2", t0 + timedelta(seconds=11))
            # 连续两帧一致后独立上报大厅玩家名 即使段位为 None 且触发 give_up_blank_reads
            self.assertEqual(post.player_name, "Komaeda307")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Komaeda307")
            self.assertTrue(watcher.done)
        finally:
            conn.close()

    def test_lobby_watcher_single_glitch_frame_not_reported(self):
        conn = storage.connect(":memory:")
        try:
            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 22, 40, 0)
            frames = iter(["Komaeda301", "Komaeda307", "Komaeda307"])
            reader = SimpleNamespace(
                cfg={"give_up_blank_reads": 5, "max_reads": 6, "language": "zh-CN"},
                read=lambda _frame, **_kw: {
                    "name": next(frames),
                    "tier": None,
                    "division": None,
                    "progress": None,
                    "score": None,
                    "text_division": None,
                    "emblem": None,
                },
            )
            watcher = lobby.LobbyWatcher(reader, post, conn, lambda _: None)
            watcher.update("lobby", "f1", t0)
            self.assertIsNone(post.player_name)
            watcher.update("lobby", "f2", t0 + timedelta(seconds=1))
            self.assertIsNone(post.player_name)
            watcher.update("lobby", "f3", t0 + timedelta(seconds=2))
            self.assertEqual(post.player_name, "Komaeda307")
        finally:
            conn.close()

    def test_real_account_switch_and_truncation_upgrade_preserved(self):
        conn = storage.connect(":memory:")
        try:
            post = PostMatch(conn, log=lambda _: None)
            t0 = datetime(2026, 12, 20, 23, 0, 0)
            m1 = _insert_match(conn, t0)
            post.on_summary_saved(m1, {"placement": 8}, t0, player_name="Abcdef[ghijkl")
            post.on_player_name("Abcdef[ghijklm]", t0 + timedelta(seconds=10), "大厅")
            self.assertEqual(post.player_name, "Abcdef[ghijklm]")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Abcdef[ghijklm]")

            # 低相似度真实换号仍切到新账号 且未锁平台账号时不回改旧局
            post.on_player_name("AnotherPlayer", t0 + timedelta(minutes=2), "大厅")
            self.assertEqual(post.player_name, "AnotherPlayer")
            self.assertEqual(storage.get_match(conn, m1)["player_name"], "Abcdef[ghijklm]")
        finally:
            conn.close()


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LobbyPlayerNameAuthorityTests)
    return unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
