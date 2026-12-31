"""退出游戏后自动弹出本次战报（session_report.py、面板接口与全局弹窗）契约测试。

运行：python tests/test_session_report.py 或 pytest tests/test_session_report.py
"""

import atexit
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="evo-test-session-report-")
os.environ.setdefault("EVO_DATA_DIR", _TEST_DATA_DIR)
atexit.register(lambda: shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True))

import app_settings  # noqa: E402
import panel_app  # noqa: E402
import post_match  # noqa: E402
import session_report  # noqa: E402
import storage  # noqa: E402


def _insert_match(conn, **fields):
    cols = list(fields.keys())
    placeholders = ", ".join("?" for _ in cols)
    conn.execute(
        f"INSERT INTO matches ({', '.join(cols)}) VALUES ({placeholders})",
        [fields[c] for c in cols],
    )
    conn.commit()


def _reset_state():
    session_report.dismiss()
    app_settings.set_value(session_report.AUTO_KEY, None)


def _new_db(tmp_dir, name="session_report.db"):
    db_file = Path(tmp_dir) / name
    conn = storage.connect(db_file)
    return db_file, conn


def test_build_report_mixed_matches():
    with tempfile.TemporaryDirectory() as tmp:
        _db_file, conn = _new_db(tmp)
        try:
            # 3 局混合：1 局吃鸡 1 局第 5 名 1 局无排名
            _insert_match(conn, ended_at="2026-12-30 20:10:00", placement=1, kills=6, assists=2, knockdowns=5, damage=1850)
            _insert_match(conn, ended_at="2026-12-30 20:35:00", placement=5, kills=3, assists=1, knockdowns=4, damage=950)
            _insert_match(conn, ended_at="2026-12-30 20:55:00", placement=None, kills=2, assists=3, knockdowns=1, damage=800)

            rep = session_report.build_report(conn, "2026-12-30 20:00:00", "2026-12-30 21:00:00")
            assert rep is not None
            assert rep["games"] == 3
            assert rep["kills"] == 11
            assert rep["assists"] == 6
            assert rep["knocks"] == 10
            assert rep["damage"] == 3600
            assert rep["avg_damage"] == 1200
            assert rep["wins"] == 1
            assert rep["avg_placement"] == 3.0
            assert rep["best_damage"] == 1850
            assert rep["best_kills"] == 6
            assert rep["started_at"] == "2026-12-30 20:00:00"
            assert rep["ended_at"] == "2026-12-30 21:00:00"
            assert rep["time_range"] == "20:00 – 21:00"
        finally:
            conn.close()


def test_boundaries_window_in_stats_and_auto_switch():
    _reset_state()
    with tempfile.TemporaryDirectory() as tmp:
        db_file, conn = _new_db(tmp)
        try:
            # 窗口外旧对局与窗口外后对局
            _insert_match(conn, ended_at="2026-12-30 19:59:59", placement=1, kills=9, assists=0, knockdowns=8, damage=2500)
            _insert_match(conn, ended_at="2026-12-30 21:00:01", placement=2, kills=4, assists=1, knockdowns=3, damage=1100)
            # 窗口内开局即退出局（in_stats 为 False）
            _insert_match(
                conn,
                ended_at="2026-12-30 20:15:00",
                placement=20,
                kills=0,
                assists=0,
                knockdowns=0,
                damage=0,
                review_note=post_match.QUIT_EARLY_NOTE,
            )
            # 有效局数为 0：返回 None 且不触发弹窗
            assert session_report.build_report(conn, "2026-12-30 20:00:00", "2026-12-30 21:00:00") is None
            assert session_report.trigger_after_session(db_file, "2026-12-30 20:00:00", "2026-12-30 21:00:00") is False
            assert session_report.peek_pending() is None

            # 插入 1 局窗口内无排名有效局
            _insert_match(conn, ended_at="2026-12-30 20:30:00", placement=None, kills=4, assists=2, knockdowns=3, damage=1234)
            rep = session_report.build_report(conn, "2026-12-30 20:00:00", "2026-12-30 21:00:00")
            assert rep is not None
            assert rep["games"] == 1
            assert rep["avg_placement"] is None
            assert rep["kills"] == 4
            assert rep["damage"] == 1234

            # 关闭自动弹出开关：不触发弹窗
            session_report.set_auto_enabled(False)
            assert session_report.trigger_after_session(db_file, "2026-12-30 20:00:00", "2026-12-30 21:00:00") is False
            assert session_report.peek_pending() is None

            # 不存在的库：安全返回 False 且不误建文件
            session_report.set_auto_enabled(True)
            missing = Path(tmp) / "missing.db"
            assert session_report.trigger_after_session(missing, "2026-12-30 20:00:00", "2026-12-30 21:00:00") is False
            assert not missing.exists()
        finally:
            conn.close()
            _reset_state()


def test_panel_routes_csrf_and_dismiss():
    _reset_state()
    old_db = panel_app.app.config["DB"]
    with tempfile.TemporaryDirectory() as tmp:
        db_file, conn = _new_db(tmp, "panel_session.db")
        try:
            _insert_match(conn, ended_at="2026-12-30 20:20:00", placement=1, kills=5, assists=2, knockdowns=4, damage=1600)
            _insert_match(conn, ended_at="2026-12-30 20:45:00", placement=3, kills=3, assists=1, knockdowns=2, damage=1000)
            conn.close()
            conn = None

            panel_app.app.config.update(DB=db_file, TESTING=True)
            token = panel_app.app.config["TOKEN"]
            with panel_app.app.test_client() as client:
                # 初始无待展示战报
                res0 = client.get("/session-report/pending")
                assert res0.status_code == 200
                assert res0.get_json() == {"report": None}

                # 触发后：pending 接口返回战报且首页带 data-auto-open
                assert session_report.trigger_after_session(db_file, "2026-12-30 20:00:00", "2026-12-30 21:00:00") is True
                res1 = client.get("/session-report/pending")
                assert res1.status_code == 200
                payload = res1.get_json()["report"]
                assert payload is not None
                assert payload["games"] == 2
                assert payload["wins"] == 1
                assert payload["avg_placement"] == 2.0
                assert payload["auto_enabled"] is True
                rid = payload["report_id"]

                page = client.get("/").get_data(as_text=True)
                m = re.search(r'<dialog class="dialog sr-dialog"[^>]*>', page)
                assert m is not None and "data-auto-open" in m.group(0)

                # 缺 CSRF token 被拒绝（403），且战报仍保留
                bad = client.post("/session-report/dismiss", data={"report_id": rid})
                assert bad.status_code == 403
                assert session_report.peek_pending() is not None

                # 带有效 token 关闭并取消自动弹出
                ok = client.post(
                    "/session-report/dismiss",
                    data={"token": token, "report_id": rid, "auto_enabled": "0"},
                )
                assert ok.status_code == 204
                assert session_report.peek_pending() is None
                assert session_report.is_auto_enabled() is False

                # 关闭后不再重复弹出
                res2 = client.get("/session-report/pending")
                assert res2.status_code == 200
                assert res2.get_json() == {"report": None}
                page2 = client.get("/").get_data(as_text=True)
                m2 = re.search(r'<dialog class="dialog sr-dialog"[^>]*>', page2)
                assert m2 is not None and "data-auto-open" not in m2.group(0)
        finally:
            if conn is not None:
                conn.close()
            panel_app.app.config["DB"] = old_db
            _reset_state()


def main():
    print("退出游戏后的本次战报（聚合、边界过滤、开关与面板接口）")
    checks = [
        ("build_report 3 局混合正向聚合准确", test_build_report_mixed_matches),
        ("边界过滤：窗口外旧局、in_stats 提前退出局、空会话、关闭开关与缺失库", test_boundaries_window_in_stats_and_auto_switch),
        ("面板接口：pending 拉取、首页自动弹出、CSRF 校验与关闭后不重复弹出", test_panel_routes_csrf_and_dismiss),
    ]
    out = {}
    for label, fn in checks:
        try:
            fn()
            out[label] = True
        except Exception as e:
            print(f"  失败：{label} -> {type(e).__name__}: {e}")
            out[label] = False
    for label, ok in out.items():
        print(f"  {'✅' if ok else '❌'} {label}")
    return all(out.values())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
