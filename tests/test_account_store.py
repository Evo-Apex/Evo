"""Evo 账户本机库隔离测试 覆盖主库归属持久化 跨账户防串传 微信同步分库与截图跨库保护"""

from pathlib import Path
import sqlite3
import subprocess
import sys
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

    # 首次认领遇写入失败 或读不出归属且缺 OWNER_KEY 都暂留主库不建空隔离库 也不认领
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
        read_err_claim = account_store.claim_primary_owner(acct_b["id"], base=write_fail_base, force_when_empty=True)
        read_err_db = account_store.db_for(acct_b["id"], base=write_fail_base)
    checks["首次认领写失败 读不出归属时都暂留主库不建空隔离库 也不认领"] = (
        stay_primary_on_write_err.resolve() == write_fail_base.resolve()
        and guard_blocked_write_err
        and no_iso_on_write_err
        and retry_claim_ok
        and read_err_claim is None
        and read_err_db.resolve() == write_fail_base.resolve()
    )

    # 老玩家升级前写库时断电 evo.db 旁边留着没收尾的日志 只读打开会报错 第一次打开仍要用主库 之后正常认领
    crash_base = db_a.parent / "crash_dir" / "evo.db"
    old_conn = storage.connect(crash_base)
    old_conn.execute("PRAGMA journal_mode = DELETE")  # 模拟升级前使用回滚日志的老库
    for day in range(1, 4):
        _add_match(old_conn, f"2026-12-0{day} 20:00:00", "老玩家")
    old_conn.close()
    crash = ("import os, sqlite3, sys\n"
             "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
             "c.execute('PRAGMA journal_mode = DELETE')\n"
             "c.execute('PRAGMA cache_size = 1')\n"
             "c.execute('BEGIN')\n"
             "c.executemany('INSERT INTO matches (ended_at, player_name) VALUES (?, ?)', [('2026-12-04', 'x' * 200)] * 3000)\n"
             "os._exit(1)\n")
    subprocess.run([sys.executable, "-c", crash, str(crash_base)], check=False)
    left_journal = crash_base.with_name("evo.db-journal").is_file()
    unreadable = account_store._read_db_owner(crash_base) is account_store._READ_ERROR
    first_open = account_store.db_for(acct_a["id"], base=crash_base)
    opened = storage.connect(first_open)  # 面板 记录程序接着都会这样打开 SQLite 自己把没收尾的写入撤回
    kept = opened.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    opened.close()
    checks["升级前断电留下没收尾的日志 老玩家第一次打开仍用主库 战绩都在 下一次认领成功"] = (
        left_journal and unreadable
        and first_open.resolve() == crash_base.resolve() and kept == 3
        and account_store.db_for(acct_a["id"], base=crash_base).resolve() == crash_base.resolve()
        and account_store.primary_owner(base=crash_base) == acct_a["id"]
        and not account_store.has_isolated_db(acct_a["id"], base=crash_base)
    )

    # 判断能不能删截图时 别的库里只有文件名对得上的才算完整路径 几万局的库也不拖慢每局结束的清理
    shots_base = db_a.parent / "shots_dir" / "evo.db"
    many = storage.connect(shots_base)
    many.executemany("INSERT INTO matches (ended_at, player_name, evidence_path) VALUES (?, ?, ?)",
                     [("2026-12-01 20:00:00", "甲", f"captures\\live\\20261201_200000\\summary\\{i:05d}.jpg") for i in range(500)])
    many.commit()
    many.close()
    one = storage.connect(account_store.isolated_path(acct_b["id"], base=shots_base))
    mine = paths.CAPTURES_DIR / "live" / "20261202_200000" / "hud" / "hud_mine.png"
    _write_png(mine)
    try:
        with mock.patch.object(screenshots, "data_absolute", wraps=paths.data_absolute) as resolved, \
                mock.patch.object(screenshots, "_other_db_refs", wraps=screenshots._other_db_refs) as scans:
            tidied = screenshots.tidy(one, mine.parent.parent)
    finally:
        one.close()
    checks["清理一次只扫一遍别的库 文件名对不上的不算完整路径"] = (
        tidied.deleted == 1 and scans.call_count == 1 and resolved.call_count == 0
    )

    # 游戏开着时 只有会换库才拦登录 第一次登录照常
    app_settings.set_value(account_store.OWNER_KEY, None)
    lone_base = db_a.parent / "lone_dir" / "evo.db"
    storage.connect(lone_base).close()
    before_owner = account_store.login_may_switch(base=lone_base)
    account_store.claim_primary_owner(acct_a["id"], base=lone_base, force_when_empty=True)
    checks["还没人认领主库时登录不会换库 有归属以后才可能换"] = (
        before_owner is False and account_store.login_may_switch(base=lone_base) is True
    )

    # 库文件不在时手机同步什么都不发 不能当成空库把服务器上的局全删掉
    gone = db_a.parent / "gone_dir" / f"evo_{acct_b['id']}.db"
    gone.parent.mkdir(parents=True, exist_ok=True)
    match_sync.state_path(acct_b["id"], gone).write_text(
        '{"device": "dev", "ack": {"1": "x", "2": "y"}, "pending": []}', encoding="utf-8")
    app_settings.set_value(match_sync.SETTING, acct_b["id"])
    sender_gone = match_sync.Sender(gone)
    with mock.patch.object(account, "call") as gone_call:
        gone_sent = sender_gone.run(acct_b["id"], "dev", threading.Event())
    sender_gone.close()
    checks["库文件不在时手机同步不发删除"] = gone_sent == 0 and not gone_call.called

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

    # 文件指纹缓存命中 已有归属的主库连续探测只建一次只读 SQLite 连接
    cache_base = db_a.parent / "owner_cache_dir" / "evo.db"
    storage.connect(cache_base).close()
    account_store.claim_primary_owner(acct_a["id"], base=cache_base, force_when_empty=True)
    with mock.patch.object(account_store.sqlite3, "connect", wraps=sqlite3.connect) as probe_connect:
        hit_dbs = [account_store.db_for(acct_a["id"], base=cache_base).resolve() for _ in range(5)]
        hit_owners = [account_store.primary_owner(base=cache_base) for _ in range(5)]
    checks["主库归属文件指纹缓存命中 连续探测仅建连一次 SQLite"] = (
        all(p == cache_base.resolve() for p in hit_dbs)
        and all(o == acct_a["id"] for o in hit_owners)
        and probe_connect.call_count == 1
    )

    # 写路径主动失效 外部 WAL 写入失效 删库清缓存 且 _READ_ERROR 绝不缓存
    account_store.release_primary_owner(acct_a["id"], base=cache_base)
    after_release = account_store.primary_owner(base=cache_base)
    account_store._write_db_owner(cache_base, acct_b["id"])
    after_write = account_store.primary_owner(base=cache_base)
    ext_conn = sqlite3.connect(cache_base)
    try:
        ext_conn.execute(
            f"UPDATE {account_store.META_TABLE} SET value = ? WHERE key = ?",
            (acct_a["id"], account_store.META_OWNER_KEY),
        )
        ext_conn.commit()
        after_wal_update = account_store.primary_owner(base=cache_base)
    finally:
        ext_conn.close()
    for suffix in ("", "-wal", "-shm"):
        cache_base.with_name(cache_base.name + suffix).unlink(missing_ok=True)
    after_delete = account_store.primary_owner(base=cache_base)
    storage.connect(cache_base).close()
    account_store.claim_primary_owner(acct_a["id"], base=cache_base, force_when_empty=True)
    with mock.patch.object(account_store.sqlite3, "connect", side_effect=sqlite3.OperationalError("database is locked")):
        err_read = account_store._read_db_owner(cache_base)
    after_err_recovery = account_store.primary_owner(base=cache_base)
    checks["写路径失效 外部 WAL 修改 删库清缓存与读错不缓存语义一致"] = (
        after_release is None
        and after_write == acct_b["id"]
        and after_wal_update == acct_a["id"]
        and after_delete is None
        and err_read is account_store._READ_ERROR
        and after_err_recovery == acct_a["id"]
    )

    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
