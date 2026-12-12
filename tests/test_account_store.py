"""Evo 账户本机库隔离契约测试（account_store.py、云备份与手机同步防串传）。

运行：python tests/test_account_store.py
"""

from pathlib import Path
import threading
from unittest import mock

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import account
import account_store
import app_settings
import cloud_backup
import cloud_sync
import game_detect
import match_sync
import panel_app
import panel_common
import storage


def _add_match(conn, ended_at, player_name="玩家甲"):
    return storage.insert_match(conn, {
        "started_at": ended_at, "ended_at": ended_at, "player_name": player_name,
        "mode": "排位", "map": "世界尽头", "legend": "恶灵", "placement": 3, "kills": 4, "damage": 1200,
    })


def main():
    print("Evo 账户本机库隔离与跨账户防串传测试")
    checks = {}

    db_a = storage.DB_PATH
    conn = storage.connect(db_a)
    _add_match(conn, "2026-12-10 20:00:00", "甲的大号")
    _add_match(conn, "2026-12-10 21:00:00", "甲的小号")
    conn.close()

    acct_a = {"id": "a" * 32, "email": "a@example.com", "nickname": "甲"}
    acct_b = {"id": "b" * 32, "email": "b@example.com", "nickname": "乙"}

    # 0. 空主库认领竞态：甲先在空库登录应立即认领，乙随后登录只能走隔离库（不能等甲写入数据后被乙收养）
    race_base = db_a.with_name("race_evo.db")
    with mock.patch.object(account, "state", return_value=acct_a):
        checks["空主库登录即认领：甲在空库登录后成为归属人并继续用主库"] = (
            account_store.db_for(acct_a["id"], base=race_base).resolve() == race_base.resolve()
            and account_store.primary_owner() == acct_a["id"]
        )
    with mock.patch.object(account, "state", return_value=acct_b):
        checks["甲认领空主库后乙登录走隔离库，不收养甲的主库"] = (
            account_store.db_for(acct_b["id"], base=race_base).name == f"evo_{acct_b['id']}.db"
        )

    # 1. 甲在本机有战绩时登录 → 自动成为主库 evo.db 归属人
    with mock.patch.object(account, "state", return_value=acct_a):
        active_a = account_store.active_db()
        checks[f"甲在已有战绩的主库登录：归属绑定给甲且继续用 evo.db（{active_a.name}）"] = (
            active_a.resolve() == db_a.resolve() and account_store.primary_owner() == acct_a["id"]
        )

    # 2. 乙在这台电脑登录 → 自动切到独立隔离库 evo_<乙>.db，且不算演示库
    with mock.patch.object(account, "state", return_value=acct_b):
        active_b = account_store.active_db()
        checks[f"乙登录甲的电脑：自动切到独立库 evo_<乙>.db（{active_b.name}）"] = (
            active_b.name == f"evo_{acct_b['id']}.db"
            and active_b.parent.resolve() == db_a.parent.resolve()
            and not account_store.is_demo_db(active_b)
            and account_store.is_demo_db(db_a.with_name("demo.db"))
        )

        # 面板视图切到乙的空库，完全看不到甲的两局战绩
        panel_app.app.config.update(DB=db_a, TESTING=True)
        client = panel_app.app.test_client()
        home_b = client.get("/").get_data(as_text=True)
        checks["乙打开面板看不到甲的本地战绩（独立空库）"] = (
            "甲的大号" not in home_b and "甲的小号" not in home_b
        )

        # 乙触发云备份：只会打包乙自己的 0 局独立库，绝不把甲的 2 局传上去
        uploaded = []

        def fake_call(method, path, body=None, data=None, headers=None, **kwargs):
            uploaded.append((method, path, headers or {}, body))
            return {"ok": True, "day": "2026-12-12"}

        with mock.patch.object(account, "call", side_effect=fake_call), \
                mock.patch.object(account, "device_id", return_value="d" * 32), \
                mock.patch.object(game_detect, "game_running", return_value=False):
            res_b = cloud_backup.backup_now(force=True)
        checks[f"乙云备份只传乙的独立库（0 局），甲的 2 局绝不串传（{res_b}）"] = (
            res_b is not None and res_b["matches"] == 0 and uploaded[-1][2].get("X-Evo-Matches") == "0"
        )

        # 硬守卫：即使直接显式传甲的 evo.db 给云备份或手机同步，也必须硬拦截
        try:
            cloud_backup.backup_now(force=True, db_path=db_a)
            blocked_backup = False
        except account.AccountError as err:
            blocked_backup = err.code == "account_db_mismatch"
        checks["硬守卫：显式拿甲的 evo.db 调乙的云备份必须拦截"] = blocked_backup

        app_settings.set_value(match_sync.SETTING, acct_b["id"])
        sender_bad = match_sync.Sender(db_path=db_a)
        try:
            sender_bad.run(acct_b["id"], "d" * 32, threading.Event())
            blocked_sync = False
        except account.AccountError as err:
            blocked_sync = err.code == "account_db_mismatch"
        finally:
            sender_bad.close()
        checks["硬守卫：显式拿甲的 evo.db 调乙的手机战绩同步必须拦截"] = blocked_sync

        # 乙默认 Sender（不传 db_path）自动指向 evo_<乙>.db，只同步乙自己的新局
        conn_b = storage.connect(active_b)
        _add_match(conn_b, "2026-12-12 10:00:00", "乙的账号")
        conn_b.close()
        sent_batches = []

        def fake_sync_call(method, path, body=None, **kwargs):
            sent_batches.append(body)
            return {"ok": True, "saved": len(body["changes"])}

        sender_ok = match_sync.Sender()
        try:
            with mock.patch.object(account, "call", side_effect=fake_sync_call):
                sent_n = sender_ok.run(acct_b["id"], "d" * 32, threading.Event())
        finally:
            sender_ok.close()
        synced_names = [item["record"]["player_name"] for b in sent_batches for item in b["changes"]]
        checks[f"乙默认手机战绩同步只传乙自己的 1 局，不传甲的局（{synced_names}）"] = (
            sent_n == 1 and synced_names == ["乙的账号"]
        )

        # 乙的 backup_last 与甲互相隔离
        checks["乙的 backup_last 不串到甲的账号下"] = (
            cloud_backup.last(acct_b["id"]) is not None and cloud_backup.last(acct_a["id"]) is None
        )

    # 3. 乙退出登录（未登录态）→ 自动切回甲的 evo.db，甲的 2 局数据原封不动
    with mock.patch.object(account, "state", return_value=None):
        reverted = account_store.active_db()
        conn_check = storage.connect(reverted)
        try:
            names_a = [r["player_name"] for r in storage.all_matches(conn_check)]
        finally:
            conn_check.close()
        checks[f"乙退出后切回甲的 evo.db，甲的 2 局数据完好无损（{names_a}）"] = (
            reverted.resolve() == db_a.resolve() and names_a == ["甲的大号", "甲的小号"]
        )

    # 4. 甲注销账户后释放主库归属
    account_store.release_primary_owner(acct_a["id"])
    checks["主库归属人注销后释放 evo_primary_owner"] = account_store.primary_owner() is None

    # 5. 演示/测试外挂库（explicit configured DB）不受登录态劫持
    demo_db = db_a.with_name("demo.db")
    with mock.patch.object(account, "state", return_value=acct_b):
        checks["显式指定 demo.db 不被登录账户劫持"] = (
            account_store.active_db(demo_db).resolve() == demo_db.resolve()
            and panel_common.db_path() == account_store.active_db(panel_app.app.config["DB"]).resolve()
        )

    # 6. 微信云同步按库分键：主库绑定的状态/已发送文件不被隔离库共用（托盘同步不会把乙的同步指向甲的主库）
    app_settings.set_value(cloud_sync.BOUND_KEY, True)
    iso_b = db_a.with_name(f"evo_{acct_b['id']}.db")
    checks["云同步绑定状态与已发送记录按数据库隔离（主库绑定不串到隔离库）"] = (
        cloud_sync.bound(db_a) is True
        and cloud_sync.bound(iso_b) is False
        and cloud_sync._sent_path(iso_b) != cloud_sync.SENT_PATH
        and cloud_sync._sent_path(iso_b).name == f"cloud_sent_evo_{acct_b['id']}.json"
    )

    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
