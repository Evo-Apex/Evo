"""Evo 账户本机库隔离测试 覆盖主库归属持久化 跨账户防串传 微信同步分库与截图跨库保护"""

from pathlib import Path
import sqlite3
import threading
from unittest import mock

from PIL import Image

from fake_game import report  # 要在项目代码之前导入 设置临时数据文件夹

import account
import account_store
import app_settings
import cloud_backup
import cloud_sync
import game_detect
import match_sync
import panel_app
import panel_cloud
import panel_common
import paths
import screenshots
import storage


def _add_match(conn, ended_at, player_name="玩家甲", **extra):
    row = {
        "started_at": ended_at, "ended_at": ended_at, "player_name": player_name,
        "mode": "排位", "map": "世界尽头", "legend": "恶灵", "placement": 3, "kills": 4, "damage": 1200,
    }
    row.update(extra)
    return storage.insert_match(conn, row)


def _write_png(path, color=(120, 80, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), color).save(path, "PNG")


def main():
    print("Evo 账户本机库隔离 微信云同步分库 截图跨库保护测试")
    checks = {}

    db_a = storage.DB_PATH
    conn = storage.connect(db_a)
    _add_match(conn, "2026-12-10 20:00:00", "甲的大号")
    _add_match(conn, "2026-12-10 21:00:00", "甲的小号")
    conn.close()

    acct_a = {"id": "a" * 32, "email": "a@example.com", "nickname": "甲"}
    acct_b = {"id": "b" * 32, "email": "b@example.com", "nickname": "乙"}

    # 空主库登录即认领 防止后登录者收养先写入的数据
    race_base = db_a.with_name("race_evo.db")
    with mock.patch.object(account, "state", return_value=acct_a):
        checks["空主库登录即认领 甲登录后立即锁定主库归属"] = (
            account_store.db_for(acct_a["id"], base=race_base).resolve() == race_base.resolve()
            and account_store.primary_owner(base=race_base) == acct_a["id"]
        )
    with mock.patch.object(account, "state", return_value=acct_b):
        checks["甲认领空主库后乙登录走隔离库 不收养甲的主库"] = (
            account_store.db_for(acct_b["id"], base=race_base).name == f"evo_{acct_b['id']}.db"
        )

    # 甲在已有战绩的主库登录 归属写入库内 evo_meta 与设置
    with mock.patch.object(account, "state", return_value=acct_a):
        active_a = account_store.active_db()
        checks["甲登录认领主库并写入库内 evo_meta"] = (
            active_a.resolve() == db_a.resolve()
            and account_store.primary_owner() == acct_a["id"]
            and account_store._read_db_owner(db_a) == acct_a["id"]
        )

    # 设置文件丢失或被清空时 仍从主库 evo_meta 识别甲为归属人 乙不能抢主库
    app_settings.set_value(account_store.OWNER_KEY, None)
    with mock.patch.object(account, "state", return_value=acct_b):
        active_b = account_store.active_db()
        checks["settings.json 丢失归属键后 主库仍归甲 乙切到独立库 evo_<乙>.db"] = (
            account_store.primary_owner() == acct_a["id"]
            and active_b.name == f"evo_{acct_b['id']}.db"
            and active_b.parent.resolve() == db_a.parent.resolve()
            and not account_store.is_demo_db(active_b)
            and account_store.is_demo_db(db_a.with_name("demo.db"))
        )

        # 面板切到乙的空库 看不到甲的本地战绩
        panel_app.app.config.update(DB=db_a, TESTING=True)
        client = panel_app.app.test_client()
        home_b = client.get("/").get_data(as_text=True)
        checks["乙打开面板看不到甲的本地战绩"] = (
            "甲的大号" not in home_b and "甲的小号" not in home_b
        )

        # 乙触发云备份只传乙的独立库 0 局
        uploaded = []

        def fake_call(method, path, body=None, data=None, headers=None, **kwargs):
            uploaded.append((method, path, headers or {}, body))
            return {"ok": True, "day": "2026-12-12"}

        with mock.patch.object(account, "call", side_effect=fake_call), \
                mock.patch.object(account, "device_id", return_value="d" * 32), \
                mock.patch.object(game_detect, "game_running", return_value=False):
            res_b = cloud_backup.backup_now(force=True)
        checks["乙云备份只传乙的独立库 甲的战绩绝不串传"] = (
            res_b is not None and res_b["matches"] == 0 and uploaded[-1][2].get("X-Evo-Matches") == "0"
        )

        # 显式拿甲的主库调用乙的云备份与手机同步必须拦截
        try:
            cloud_backup.backup_now(force=True, db_path=db_a)
            blocked_backup = False
        except account.AccountError as err:
            blocked_backup = err.code == "account_db_mismatch"
        checks["硬守卫 显式拿甲的 evo.db 调乙云备份必须拦截"] = blocked_backup

        app_settings.set_value(match_sync.SETTING, acct_b["id"])
        sender_bad = match_sync.Sender(db_path=db_a)
        try:
            sender_bad.run(acct_b["id"], "d" * 32, threading.Event())
            blocked_sync = False
        except account.AccountError as err:
            blocked_sync = err.code == "account_db_mismatch"
        finally:
            sender_bad.close()
        checks["硬守卫 显式拿甲的 evo.db 调乙手机同步必须拦截"] = blocked_sync

        # 乙手机同步默认指向隔离库 并使用独立的按库状态文件名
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
        st_primary = match_sync.state_path(acct_b["id"], db_a)
        st_iso = match_sync.state_path(acct_b["id"], active_b)
        checks["乙手机同步只传乙的 1 局且状态文件按库隔离"] = (
            sent_n == 1
            and synced_names == ["乙的账号"]
            and st_iso != st_primary
            and st_iso.name == f"match-sync-{acct_b['id']}-evo_{acct_b['id']}.json"
            and st_iso.is_file()
            and match_sync.status(acct_b["id"]) is not None
        )

        # 乙的 backup_last 与甲互不干扰
        checks["乙的 backup_last 不串到甲的账号下"] = (
            cloud_backup.last(acct_b["id"]) is not None and cloud_backup.last(acct_a["id"]) is None
        )

    # 跨库截图清理保护 甲的待确认截图与总结页截图在乙执行清理时绝不删不转
    shot_dir = paths.CAPTURES_DIR / "live" / "20261212_120000"
    a_review = shot_dir / "xp" / "xp_review.png"
    a_summary = shot_dir / "summary" / "01_120100.png"
    orphan = shot_dir / "hud" / "hud_unused.png"
    _write_png(a_review)
    _write_png(a_summary)
    _write_png(orphan)
    conn_a = storage.connect(db_a)
    _add_match(conn_a, "2026-12-12 12:01:00", "甲的大号", needs_review=1, evidence_path=paths.data_relative(a_review))
    _add_match(conn_a, "2026-12-12 12:05:00", "甲的大号", needs_review=0, evidence_path=paths.data_relative(a_summary))
    conn_a.close()
    conn_b = storage.connect(active_b)
    try:
        with mock.patch.object(screenshots, "in_project", return_value=False), \
                mock.patch.object(screenshots, "keep_all", return_value=False), \
                mock.patch.object(screenshots, "recording_folder", return_value=None):
            rem = screenshots.removable(conn_b, [shot_dir])
            _, _, est = screenshots.usage(conn_b)
            cleaned = screenshots.clean_up(conn_b)
            shared_row = {"match_id": 999, "evidence_path": paths.data_relative(a_summary)}
            discarded_other = screenshots.discard(conn_b, shared_row, removing=True)
    finally:
        conn_b.close()
    checks["跨库截图保护 乙清理与删局不删不转甲的截图 只清无人引用的截图"] = (
        [p.resolve() for p in rem] == [orphan.resolve()]
        and est.deleted == 1 and est.converted == 0
        and cleaned.deleted == 1 and cleaned.converted == 0
        and a_review.is_file()
        and a_summary.is_file()
        and not a_summary.with_suffix(".jpg").exists()
        and not orphan.exists()
        and discarded_other is False
    )

    # 微信云同步按库独立 device_id 绑定状态 已发送文件与绑定码缓存
    app_settings.set_value(cloud_sync.BOUND_KEY, True)
    dev_a = cloud_sync.device_id(db_a)
    dev_b = cloud_sync.device_id(active_b)
    seen_bind_dbs = []

    def fake_start_bind(target=None):
        seen_bind_dbs.append(str(target))
        code = f"CODE{len(seen_bind_dbs)}"
        return {"code": code, "url": f"https://evotracker.cn/bind?c={code}", "image": None, "svg": "<svg/>", "expires_in": 300}

    panel_cloud._last_bind.update(db=None, got=None, until=0.0)
    with panel_app.app.test_request_context("/"), mock.patch.object(cloud_sync, "start_bind", side_effect=fake_start_bind):
        with mock.patch.object(account, "state", return_value=acct_a):
            code_a = panel_cloud._bind_code()["code"]
        with mock.patch.object(account, "state", return_value=acct_b):
            code_b = panel_cloud._bind_code()["code"]
    checks["微信云同步按库独立设备编号与绑定状态 且切换账户不复用上个库的绑定码"] = (
        dev_a != dev_b
        and cloud_sync.bound(db_a) is True
        and cloud_sync.bound(active_b) is False
        and cloud_sync._sent_path(active_b) != cloud_sync.SENT_PATH
        and cloud_sync._sent_path(active_b).name == f"cloud_sent_evo_{acct_b['id']}.json"
        and code_a != code_b
        and len(seen_bind_dbs) == 2
    )

    # 乙退出登录 切回甲的 evo.db 数据完好
    with mock.patch.object(account, "state", return_value=None):
        reverted = account_store.active_db()
        conn_check = storage.connect(reverted)
        try:
            names_a = [r["player_name"] for r in storage.all_matches(conn_check)]
        finally:
            conn_check.close()
        checks["乙退出后切回甲的 evo.db 甲的战绩完好无损"] = (
            reverted.resolve() == db_a.resolve() and "甲的大号" in names_a and "甲的小号" in names_a
        )

    # 主库模拟被旧版恢复覆写掉 evo_meta 后 sync_db_owner 自动回写
    raw_conn = sqlite3.connect(db_a)
    raw_conn.execute(f"DROP TABLE IF EXISTS {account_store.META_TABLE}")
    raw_conn.commit()
    raw_conn.close()
    account_store.sync_db_owner(db_a, acct_a["id"])
    checks["旧版云恢复后回写主库 evo_meta 归属不丢失"] = (
        account_store._read_db_owner(db_a) == acct_a["id"]
    )

    # 甲注销释放主库归属后 已有隔离库的乙绝不能回抢主库
    account_store.release_primary_owner(acct_a["id"])
    released_ok = account_store.primary_owner() is None and account_store._read_db_owner(db_a) is None
    with mock.patch.object(account, "state", return_value=acct_b):
        still_iso = account_store.db_for(acct_b["id"], base=db_a)
        claim_res = account_store.claim_primary_owner(acct_b["id"], base=db_a, force_when_empty=True)
    checks["主库归属释放后 已有隔离库的乙不能回抢主库"] = (
        released_ok
        and claim_res is None
        and account_store.primary_owner() is None
        and still_iso.resolve() == active_b.resolve()
    )

    # 显式外部演示库不受登录态劫持
    demo_db = db_a.with_name("demo.db")
    with mock.patch.object(account, "state", return_value=acct_b):
        checks["显式指定 demo.db 不被登录账户劫持"] = (
            account_store.active_db(demo_db).resolve() == demo_db.resolve()
            and panel_common.db_path() == account_store.active_db(panel_app.app.config["DB"]).resolve()
        )

    # 赛季页路由分库隔离 乙访问 /seasons 不读不污染甲库
    conn_sa = storage.connect(db_a)
    try:
        conn_sa.execute(
            "INSERT INTO season_stats (player_name, season, kind, season_name, status, read_at, games) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("甲的大号", 30, "ranked", "", "saved", "2026-12-12 12:00:00", 10),
        )
        conn_sa.commit()
    finally:
        conn_sa.close()
    with mock.patch.object(account, "state", return_value=acct_b):
        with panel_app.app.test_client() as client_b:
            resp_s = client_b.get("/seasons")
            html_s = resp_s.get_data(as_text=True)
            checks["赛季页按登录 Evo 账户隔离 不读取也不污染主库"] = (
                resp_s.status_code == 200 and "甲的大号" not in html_s and "第 30 赛季" not in html_s
            )

    # 跨库截图清理在兄弟库不可读时 fail-closed 不删不转
    orphan2 = shot_dir / "hud" / "hud_unused2.png"
    _write_png(orphan2)
    bad_iso = db_a.with_name("evo_corrupt_test.db")
    bad_iso.write_bytes(b"not a sqlite db")
    try:
        conn_b2 = storage.connect(active_b)
        try:
            with mock.patch.object(screenshots, "in_project", return_value=False), \
                    mock.patch.object(screenshots, "keep_all", return_value=False), \
                    mock.patch.object(screenshots, "recording_folder", return_value=None):
                rem_bad = screenshots.removable(conn_b2, [shot_dir])
                cleaned_bad = screenshots.clean_up(conn_b2)
                checks["兄弟库损坏或锁死时截图清理 fail-closed 拒删拒转"] = (
                    rem_bad == [] and cleaned_bad.deleted == 0 and cleaned_bad.converted == 0 and orphan2.is_file()
                )
        finally:
            conn_b2.close()
    finally:
        bad_iso.unlink(missing_ok=True)
        orphan2.unlink(missing_ok=True)

    # 首次认领缺失主库时同步建全表 且已有归属绝不被原子写覆盖 读错拒认领
    fresh_base = db_a.parent / "fresh_dir" / "evo.db"
    first_owner = account_store.claim_primary_owner(acct_a["id"], base=fresh_base, force_when_empty=True)
    second_owner = account_store._write_db_owner(fresh_base, acct_b["id"])
    with mock.patch.object(account_store, "_read_db_owner", return_value=account_store._READ_ERROR):
        locked_claim = account_store.claim_primary_owner(acct_b["id"], base=fresh_base, force_when_empty=True)
    # 主库短暂锁库读错但 OWNER_KEY 仍记有归属人甲时 甲的 db_for 必须留主库且不建空隔离库
    app_settings.set_value(account_store.OWNER_KEY, acct_a["id"])
    with mock.patch.object(account_store, "_read_db_owner", return_value=account_store._READ_ERROR):
        keep_primary_a = account_store.db_for(acct_a["id"], base=db_a)
        block_claim_b = account_store.claim_primary_owner(acct_b["id"], base=db_a, force_when_empty=True)
        app_settings.set_value(account_store.OWNER_KEY, None)
        missing_key_claim_b = account_store.claim_primary_owner(acct_b["id"], base=db_a, force_when_empty=True)
    fresh_conn = sqlite3.connect(fresh_base)
    try:
        has_matches = fresh_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'matches'"
        ).fetchone() is not None
    finally:
        fresh_conn.close()
    checks["认领缺失主库建全表且 INSERT OR IGNORE 防覆盖 锁库保归属人不流放"] = (
        first_owner == acct_a["id"]
        and second_owner == acct_a["id"]
        and locked_claim is None
        and keep_primary_a.resolve() == db_a.resolve()
        and not account_store.has_isolated_db(acct_a["id"], base=db_a)
        and block_claim_b == acct_a["id"]
        and missing_key_claim_b is None
        and has_matches
    )

    # 云备份传 account_id 守卫 切号 TOCTOU 被 account.call 拦截
    captured_call = {}

    def fake_account_call(method, path, **kwargs):
        captured_call.update(method=method, path=path, account_id=kwargs.get("account_id"))
        return {"ok": True, "day": "2026-12-13"}

    with mock.patch.object(account, "state", return_value=acct_b), \
            mock.patch.object(account, "device_id", return_value="b" * 32), \
            mock.patch.object(account, "call", side_effect=fake_account_call):
        cloud_backup.backup_now(force=True, db_path=active_b)
    checks["云备份上传绑定 account_id 防切号 TOCTOU 串传"] = (
        captured_call.get("method") == "PUT" and captured_call.get("account_id") == acct_b["id"]
    )

    # 首次认领遇写入失败暂留主库不建空隔离库 读错且缺 OWNER_KEY 仍拒认领并走隔离路径
    write_fail_base = db_a.parent / "write_fail_dir" / "evo.db"
    storage.connect(write_fail_base).close()
    app_settings.set_value(account_store.OWNER_KEY, None)
    with mock.patch.object(storage, "connect", side_effect=sqlite3.OperationalError("database is locked")):
        stay_primary_on_write_err = account_store.db_for(acct_a["id"], base=write_fail_base)
        try:
            account_store.assert_db_belongs_to(acct_a["id"], write_fail_base, base=write_fail_base)
            guard_blocked_write_err = False
        except account.AccountError as err:
            guard_blocked_write_err = err.code == "account_db_mismatch"
    no_iso_on_write_err = not account_store.has_isolated_db(acct_a["id"], base=write_fail_base)
    retry_claim_ok = (
        account_store.db_for(acct_a["id"], base=write_fail_base).resolve() == write_fail_base.resolve()
        and account_store.primary_owner(base=write_fail_base) == acct_a["id"]
    )
    with mock.patch.object(account_store, "_read_db_owner", return_value=account_store._READ_ERROR):
        read_err_claim = account_store.claim_primary_owner(acct_b["id"], base=db_a, force_when_empty=True)
        read_err_db = account_store.db_for(acct_b["id"], base=db_a)
    checks["首次认领写失败暂留主库不建空隔离库 读错且缺 OWNER_KEY 仍拒认领"] = (
        stay_primary_on_write_err.resolve() == write_fail_base.resolve()
        and guard_blocked_write_err
        and no_iso_on_write_err
        and retry_claim_ok
        and read_err_claim is None
        and read_err_db.name == f"evo_{acct_b['id']}.db"
    )

    # 删除隔离库后重新登录正常新建隔离库 且不回抢已有主库
    account_store.claim_primary_owner(acct_a["id"], base=db_a, force_when_empty=True)
    active_b.unlink(missing_ok=True)
    with mock.patch.object(account, "state", return_value=acct_b):
        reclaim_b = account_store.claim_primary_owner(acct_b["id"], base=db_a, force_when_empty=True)
        rebuilt_b = account_store.active_db()
        storage.connect(rebuilt_b).close()
    checks["删除隔离库后重新登录新建隔离库 不回抢已有主库"] = (
        reclaim_b == acct_a["id"]
        and rebuilt_b.resolve() == active_b.resolve()
        and rebuilt_b.is_file()
        and account_store.primary_owner(base=db_a) == acct_a["id"]
        and account_store._read_db_owner(db_a) == acct_a["id"]
    )

    # 搬迁底层对隔离库同样识别为数据库走热备校验
    import data_move_fs
    checks["数据目录搬迁将隔离库与主库同样纳入 SQLite 热备校验"] = (
        data_move_fs._is_evo_db(Path("data/evo.db"))
        and data_move_fs._is_evo_db(Path(f"data/evo_{acct_b['id']}.db"))
        and not data_move_fs._is_evo_db(Path("data/other.db"))
    )

    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
