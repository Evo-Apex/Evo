"""Schema v11 游戏账号固定档案 同名隔离 老用户平滑升级 校准隔离 单调编号 缓存与采集会话测试"""

import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # 先设临时数据目录 不碰真实 data

import calibration
import cloud_backup
import game_accounts
import pack_storage
import panel_app
import paths
import platform_account
import post_match
import ranks
import storage


def _ident(platform, raw_id, persona=None):
    return platform_account.PlatformIdentity(
        platform=platform,
        identity_key=platform_account.hash_identity(platform, raw_id),
        persona_hint=persona,
        source="test",
    )


def _match(conn, player_name, ended_at, *, account_id=None, kills=3, damage=900,
           mode="ranked", rp_delta=20, tier="黄金", div="II", progress=200):
    return storage.insert_match(conn, {
        "started_at": ended_at,
        "ended_at": ended_at,
        "player_name": player_name,
        "account_id": account_id,
        "mode": mode,
        "map": "世界边缘",
        "legend": "恶灵",
        "placement": 3,
        "kills": kills,
        "damage": damage,
        "rp_delta": rp_delta,
        "rank_tier": tier,
        "rank_division": div,
        "rank_progress": progress,
        "needs_review": 0,
    })


def same_name_isolation_checks(out, folder):
    db = folder / "same_name.db"
    id_a = _ident("steam", "76561198000000001", "Twin")
    id_b = _ident("steam", "76561198000000002", "Twin")
    with closing(storage.connect(db)) as conn:
        acct_a = game_accounts.resolve_platform_account(conn, id_a, player_name="Twin")
        acct_b = game_accounts.resolve_platform_account(conn, id_b, player_name="Twin")
        _match(conn, "Twin", "2026-12-01 20:00:00", account_id=acct_a, kills=5, rp_delta=50)
        _match(conn, "Twin", "2026-12-01 20:30:00", account_id=acct_b, kills=1, rp_delta=-20)
        # 补一条同名未归属局 核验 list_accounts 局数与按账号查局数一致 不虚增也不造幽灵号
        ambig_mid = _match(conn, "Twin", "2026-12-01 20:45:00", account_id=None, kills=2, rp_delta=10)
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 19:50:00", "player_name": "Twin", "account_id": acct_a,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 200, "score": 6200,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 20:10:00", "player_name": "Twin", "account_id": acct_a,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 300, "score": 6300,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 20:20:00", "player_name": "Twin", "account_id": acct_b,
            "rank_tier": "白银", "rank_division": "I", "rank_progress": 100, "score": 4100,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 20:40:00", "player_name": "Twin", "account_id": acct_b,
            "rank_tier": "白银", "rank_division": "I", "rank_progress": 150, "score": 4150,
        })
        storage.save_season_pending(conn, {
            "player_name": "Twin", "account_id": acct_a, "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 88, "read_at": "2026-12-01 20:11:00",
        })
        storage.save_season_pending(conn, {
            "player_name": "Twin", "account_id": acct_b, "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 12, "read_at": "2026-12-01 20:41:00",
        })
        pack_storage.insert_pack_batch(conn, 10, "稀有", player_name="Twin", account_id=acct_a,
                                       recorded_at="2026-12-01 20:12:00")
        pack_storage.insert_pack_batch(conn, 3, "传说", player_name="Twin", account_id=acct_b,
                                       recorded_at="2026-12-01 20:42:00")
        accts = storage.accounts(conn)
        by_id = {a["id"]: a for a in accts}
        adjs = calibration.adjustments(storage.lobby_readings(conn), storage.all_matches(conn))
        adj_by_acct = {c["account_id"]: c["delta"] for c in adjs}
        out["同名不同 Steam 账号隔离且同名未归属局不虚增账号局数"] = (
            acct_a != acct_b and len(accts) == 2
            and by_id[acct_a]["games"] == len(storage.all_matches(conn, account_id=acct_a)) == 1
            and by_id[acct_b]["games"] == len(storage.all_matches(conn, account_id=acct_b)) == 1
            and storage.all_matches(conn, account_id=acct_a)[0]["kills"] == 5
            and storage.all_matches(conn, account_id=acct_b)[0]["kills"] == 1
            and adj_by_acct == {acct_a: 50, acct_b: 70}
            and pack_storage.pack_summary(conn, account_id=acct_a)["spark_count"] == 10
            and pack_storage.pack_summary(conn, account_id=acct_b)["spark_count"] == 3
            and storage.season_rows(conn, account_id=acct_a)[0]["games"] == 88
            and storage.season_rows(conn, account_id=acct_b)[0]["games"] == 12
        )
        storage.delete_match(conn, ambig_mid)
        storage.delete_account(conn, acct_a)
        out["删除同名账号 A 只清 A 的数据 同名账号 B 完好无损"] = (
            len(storage.accounts(conn)) == 1
            and storage.accounts(conn)[0]["id"] == acct_b
            and len(storage.all_matches(conn, account_id=acct_b)) == 1
            and pack_storage.pack_summary(conn, account_id=acct_b)["spark_count"] == 3
        )


def rename_merge_and_monotone_checks(out, folder):
    db = folder / "rename_merge.db"
    steam_id = _ident("steam", "76561198000000101", "AlphaOld")
    ea_id = _ident("ea", "1000000000101", "AlphaEA")
    with closing(storage.connect(db)) as conn:
        acct_steam = game_accounts.resolve_platform_account(conn, steam_id, player_name="AlphaOld")
        _match(conn, "AlphaOld", "2026-12-02 20:00:00", account_id=acct_steam)
        _match(conn, "AlphaNew", "2026-12-02 21:00:00", account_id=acct_steam)
        pack_storage.insert_pack_batch(conn, 7, "稀有", player_name="AlphaNew", account_id=acct_steam,
                                       recorded_at="2026-12-02 21:05:00")
        accts_after_rename = storage.accounts(conn)
        out["同平台账号游戏内改名自动留在原档案 不拆新号也不弹待确认"] = (
            len(accts_after_rename) == 1
            and accts_after_rename[0]["id"] == acct_steam
            and accts_after_rename[0]["confirmed"] is True
            and accts_after_rename[0]["games"] == 2
        )

        acct_ea = game_accounts.resolve_platform_account(conn, ea_id, player_name="AlphaEA")
        _match(conn, "AlphaEA", "2026-12-02 22:00:00", account_id=acct_ea)
        pack_storage.insert_pack_batch(conn, 5, "史诗", player_name="AlphaEA", account_id=acct_ea,
                                       recorded_at="2026-12-02 22:05:00")
        merged = game_accounts.merge_accounts(conn, acct_ea, acct_steam)
        re_steam = game_accounts.resolve_platform_account(conn, steam_id)
        re_ea = game_accounts.resolve_platform_account(conn, ea_id)
        idents = game_accounts.account_identities(conn, acct_steam)
        # 删号与合并后新建账号编号严格递增 不复用旧号
        extra = _ident("steam", "76561198000000199", "FreshNick")
        acct_fresh = game_accounts.resolve_platform_account(conn, extra, player_name="FreshNick")
        storage.delete_account(conn, acct_fresh)
        after_delete = game_accounts.allocate_account_id(conn, confirmed=1)
        out["跨端合并统一身份数据 且删号合并后编号单调递增不复用"] = (
            merged and len(storage.accounts(conn)) == 1
            and re_steam == re_ea == acct_steam
            and {i["platform"] for i in idents} == {"steam", "ea"}
            and len(storage.all_matches(conn, account_id=acct_steam)) == 3
            and pack_storage.pack_summary(conn, account_id=acct_steam)["spark_count"] == 12
            and acct_fresh > acct_ea and after_delete > acct_fresh
        )


def migration_and_privacy_checks(out, folder):
    # 单账号老库从 v10 升级到 v11 自动认领未归属开箱
    single_db = folder / "v10_single.db"
    raw = sqlite3.connect(single_db)
    raw.executescript(f"""
        CREATE TABLE matches (match_id INTEGER PRIMARY KEY AUTOINCREMENT, ended_at TEXT, player_name TEXT);
        {storage.NAME_TABLE};
        {storage.LOBBY_TABLE.replace(',\n  account_id INTEGER', '')};
        {storage.SEASON_TABLE.replace(',\n  account_id INTEGER', '')};
        CREATE TABLE pack_batches (batch_id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL,
            player_name TEXT, quantity INTEGER, pack_type TEXT NOT NULL DEFAULT '未识别类型',
            status TEXT NOT NULL DEFAULT 'confirmed', source TEXT NOT NULL DEFAULT 'auto',
            reason TEXT, qty_shot TEXT, reward_shot TEXT, edited INTEGER NOT NULL DEFAULT 0,
            app_version TEXT, heirloom INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE pack_type_counts (pack_type TEXT PRIMARY KEY, total INTEGER NOT NULL DEFAULT 0,
            counts_for_spark INTEGER NOT NULL DEFAULT 0);
        INSERT INTO matches (ended_at, player_name) VALUES ('2026-11-01 20:00:00', 'SoloOld');
        INSERT INTO pack_batches (recorded_at, player_name, quantity, pack_type) VALUES ('2026-11-01 20:05:00', NULL, 6, '稀有');
        PRAGMA user_version = 10;
    """)
    raw.commit()
    raw.close()
    with closing(storage.connect(single_db)) as conn:
        solo_id = storage.accounts(conn)[0]["id"]
        single_ok = (
            game_accounts.unowned_pack_count(conn) == 0
            and pack_storage.pack_summary(conn, account_id=solo_id)["spark_count"] == 6
        )

    # 多账号老库从 v10 升级到 v11 保留无名开箱为未归属
    multi_db = folder / "v10_multi.db"
    raw = sqlite3.connect(multi_db)
    raw.executescript(f"""
        CREATE TABLE matches (match_id INTEGER PRIMARY KEY AUTOINCREMENT, ended_at TEXT, player_name TEXT);
        {storage.NAME_TABLE};
        {storage.LOBBY_TABLE.replace(',\n  account_id INTEGER', '')};
        {storage.SEASON_TABLE.replace(',\n  account_id INTEGER', '')};
        CREATE TABLE pack_batches (batch_id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL,
            player_name TEXT, quantity INTEGER, pack_type TEXT NOT NULL DEFAULT '未识别类型',
            status TEXT NOT NULL DEFAULT 'confirmed', source TEXT NOT NULL DEFAULT 'auto',
            reason TEXT, qty_shot TEXT, reward_shot TEXT, edited INTEGER NOT NULL DEFAULT 0,
            app_version TEXT, heirloom INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE pack_type_counts (pack_type TEXT PRIMARY KEY, total INTEGER NOT NULL DEFAULT 0,
            counts_for_spark INTEGER NOT NULL DEFAULT 0);
        INSERT INTO matches (ended_at, player_name) VALUES ('2026-11-01 20:00:00', 'OldOne');
        INSERT INTO matches (ended_at, player_name) VALUES ('2026-11-01 21:00:00', 'OldTwo');
        INSERT INTO pack_batches (recorded_at, player_name, quantity, pack_type) VALUES ('2026-11-01 21:05:00', NULL, 4, '稀有');
        PRAGMA user_version = 10;
    """)
    raw.commit()
    raw.close()
    with closing(storage.connect(multi_db)) as conn:
        multi_ok = game_accounts.unowned_pack_count(conn) == 1
    out["v10 升级 v11 单账号老库自动认领无名开箱 多账号老库仍留未归属"] = single_ok and multi_ok

    # 明文昵称绝不落库 且关闭识别清理绑定记录后保留历史对局
    priv_db = folder / "privacy_ident.db"
    ident = _ident("steam", "76561198000009999", "PublicPersonaShouldNotPersist")
    with closing(storage.connect(priv_db)) as conn:
        aid = game_accounts.resolve_platform_account(conn, ident, player_name="GameNick")
        _match(conn, "GameNick", "2026-12-05 20:00:00", account_id=aid)
        stored_hint = conn.execute(
            "SELECT persona_hint FROM account_identities WHERE identity_key = ?", (ident.identity_key,)
        ).fetchone()[0]
        removed = game_accounts.clear_identities(conn)
        left_idents = conn.execute("SELECT COUNT(*) FROM account_identities").fetchone()[0]
        left_matches = len(storage.all_matches(conn, account_id=aid))
        out["平台明文昵称不落库 关闭识别清空绑定且保留历史战绩"] = (
            stored_hint is None and removed == 1 and left_idents == 0 and left_matches == 1
        )


def legacy_upgrade_first_detect_checks(out, folder):
    # 场景 A 老用户先被探到 Steam 但还没读到游戏名 先暂挂 等名字到齐再无感绑回老号
    db_a = folder / "legacy_bind.db"
    ident_a = _ident("steam", "76561198000008001", "UnrelatedSteamNick")
    with closing(storage.connect(db_a)) as conn:
        _match(conn, "LegacyMain", "2026-11-20 20:00:00")
        legacy_id = storage.accounts(conn)[0]["id"]
        platform_account.set_enabled(True)
        try:
            sess = game_accounts.PlatformSession(conn, log=lambda _: None, detector=lambda: ident_a)
            sess._game_pids = lambda: (101,)
            first_acct, first_ident, _ = sess.refresh(force=True, player_name=None)
            mid_count = len(storage.accounts(conn))
            second_acct, _, _ = sess.refresh(player_name="LegacyMain")
        finally:
            platform_account.set_enabled(False)
        case_a = (
            first_acct is None and first_ident is not None and mid_count == 1
            and second_acct == legacy_id and len(storage.accounts(conn)) == 1
        )

    # 场景 B 读到不同游戏名时建待确认档案 进入是不是同一个人弹窗
    db_b = folder / "legacy_diff_name.db"
    ident_b = _ident("steam", "76561198000008002", "AnotherNick")
    with closing(storage.connect(db_b)) as conn:
        _match(conn, "LegacyMain", "2026-11-20 20:00:00")
        legacy_id = storage.accounts(conn)[0]["id"]
        platform_account.set_enabled(True)
        try:
            sess = game_accounts.PlatformSession(conn, log=lambda _: None, detector=lambda: ident_b)
            sess._game_pids = lambda: (102,)
            sess.refresh(force=True, player_name=None)
            new_acct, _, _ = sess.refresh(player_name="NewAltName")
        finally:
            platform_account.set_enabled(False)
        accts = {a["id"]: a for a in storage.accounts(conn)}
        case_b = new_acct is not None and new_acct != legacy_id and accts[new_acct]["confirmed"] is False

    # 场景 C 还没读到名字就先开箱 ensure_resolved 落地待确认档案 不丢归属
    db_c = folder / "legacy_pack_early.db"
    ident_c = _ident("steam", "76561198000008003", None)
    with closing(storage.connect(db_c)) as conn:
        _match(conn, "LegacyMain", "2026-11-20 20:00:00")
        legacy_id = storage.accounts(conn)[0]["id"]
        platform_account.set_enabled(True)
        try:
            sess = game_accounts.PlatformSession(conn, log=lambda _: None, detector=lambda: ident_c)
            sess._game_pids = lambda: (103,)
            sess.refresh(force=True, player_name=None)
            resolved = sess.ensure_resolved(None)
        finally:
            platform_account.set_enabled(False)
        accts = {a["id"]: a for a in storage.accounts(conn)}
        case_c = resolved is not None and resolved != legacy_id and accts[resolved]["confirmed"] is False

    out["老玩家首次开启平台识别无游戏名先暂挂 名字对上自动合并 对不上或先开箱建待确认"] = (
        case_a and case_b and case_c
    )


def calibration_and_cache_checks(out, folder):
    # 多账号下唯一归属某账号的未归属局进入该账号校准窗口 补 RP 和段位不跳过
    db = folder / "cal_unique_null.db"
    id_a = _ident("steam", "76561198000007001")
    id_b = _ident("steam", "76561198000007002")
    with closing(storage.connect(db)) as conn:
        acct_a = game_accounts.resolve_platform_account(conn, id_a, player_name="Alpha")
        acct_b = game_accounts.resolve_platform_account(conn, id_b, player_name="Beta")
        s_a1 = ranks.score("黄金", "II", 100)
        s_a2 = ranks.score("黄金", "II", 160)
        s_b1 = ranks.score("钻石", "II", 100)
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:00:00", "player_name": "Alpha", "account_id": acct_a,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": s_a1,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:20:00", "player_name": "Alpha", "account_id": acct_a,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 160, "score": s_a2,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:05:00", "player_name": "Beta", "account_id": acct_b,
            "rank_tier": "钻石", "rank_division": "II", "rank_progress": 100, "score": s_b1,
        })
        # 故意插一条 account_id=None 但名字唯一归属 Alpha 的排位局 缺 RP 和段位
        mid = _match(conn, "Alpha", "2026-12-01 10:10:00", account_id=None, rp_delta=None,
                     tier=None, div=None, progress=None)
        calibration.fix_rps(conn)
        calibration.fill_ranks(conn)
        row = storage.get_match(conn, mid)
        unique_ok = row["rp_delta"] == 60 and row["rank_tier"] == "黄金" and row["rank_progress"] == 160

    # 单账号下无名未归属局同样进入该唯一账号校准窗口
    db_solo = folder / "cal_solo_unnamed.db"
    with closing(storage.connect(db_solo)) as conn:
        acct_s = game_accounts.resolve_platform_account(conn, id_a, player_name="Solo")
        s_1 = ranks.score("黄金", "II", 100)
        s_2 = ranks.score("黄金", "II", 150)
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:00:00", "player_name": "Solo", "account_id": acct_s,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": s_1,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:20:00", "player_name": "Solo", "account_id": acct_s,
            "rank_tier": "黄金", "rank_division": "II", "rank_progress": 150, "score": s_2,
        })
        mid_u = _match(conn, None, "2026-12-01 10:10:00", account_id=None, rp_delta=None,
                       tier=None, div=None, progress=None)
        calibration.fix_rps(conn)
        calibration.fill_ranks(conn)
        row_u = storage.get_match(conn, mid_u)
        solo_ok = row_u["rp_delta"] == 50 and row_u["rank_progress"] == 150
    out["唯一归属未归属局与单账号无名局进入校准窗口补 RP 与段位"] = unique_ok and solo_ok

    # 跨连接缓存校验 另一连接写库后当前连接立即可见 修改返回值不污染缓存
    cache_db = folder / "cache_check.db"
    with closing(storage.connect(cache_db)) as conn1, closing(storage.connect(cache_db)) as conn2:
        _match(conn1, "FirstOne", "2026-12-01 10:00:00")
        first_res = game_accounts.list_accounts(conn1)
        first_res[0]["name"] = "MUTATED"
        second_res = game_accounts.list_accounts(conn1)
        _match(conn2, "SecondOne", "2026-12-01 11:00:00")
        third_res = game_accounts.list_accounts(conn1)
        out["list_accounts 跨连接缓存写入即失效 且修改返回值不污染缓存"] = (
            second_res[0]["name"] == "FirstOne" and len(third_res) == 2
        )


def cloud_merge_identity_checks(out, folder):
    local_db = folder / "pc_local.db"
    remote_db = folder / "pc_remote.db"
    id_a = _ident("steam", "76561198000000301", "TwinCloud")
    id_b = _ident("steam", "76561198000000302", "TwinCloud")
    with closing(storage.connect(local_db)) as conn:
        la = game_accounts.resolve_platform_account(conn, id_a, player_name="TwinCloud")
        _match(conn, "TwinCloud", "2026-12-04 20:00:00", account_id=la, kills=2)
        pack_storage.insert_pack_batch(conn, 2, "稀有", player_name="TwinCloud", account_id=la,
                                       recorded_at="2026-12-04 20:05:00")
    with closing(storage.connect(remote_db)) as conn:
        rb = game_accounts.resolve_platform_account(conn, id_b, player_name="TwinCloud")
        ra = game_accounts.resolve_platform_account(conn, id_a, player_name="TwinCloud")
        _match(conn, "TwinCloud", "2026-12-04 21:00:00", account_id=ra, kills=9)
        _match(conn, "TwinCloud", "2026-12-04 21:30:00", account_id=rb, kills=4)
        # 孤儿编号 99 合并时必须重映射成新账号 不能按 99 直通进主库
        _match(conn, "GhostTwin", "2026-12-04 22:00:00", account_id=99, kills=7)
        pack_storage.insert_pack_batch(conn, 5, "传说", player_name="TwinCloud", account_id=ra,
                                       recorded_at="2026-12-04 21:05:00")
        pack_storage.insert_pack_batch(conn, 8, "史诗", player_name="TwinCloud", account_id=rb,
                                       recorded_at="2026-12-04 21:35:00")
    archive, _ = cloud_backup.make_archive(remote_db)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        merged = cloud_backup.merge("other-pc", "2026-12-04", local_db)
    with closing(storage.connect(local_db)) as conn:
        acct_a = game_accounts.resolve_platform_account(conn, id_a)
        acct_b = game_accounts.resolve_platform_account(conn, id_b)
        out["跨电脑云备份合并优先按平台身份指纹精准对齐并重映射对局与开箱"] = (
            merged["matches"] == 3 and merged["packs"] == 2
            and all(m["account_id"] != 99 for m in storage.all_matches(conn))
            and any(m["kills"] == 7 and m["account_id"] not in (acct_a, acct_b) for m in storage.all_matches(conn))
            and acct_a != acct_b
            and sorted(m["kills"] for m in storage.all_matches(conn, account_id=acct_a)) == [2, 9]
            and sorted(m["kills"] for m in storage.all_matches(conn, account_id=acct_b)) == [4]
            and pack_storage.pack_summary(conn, account_id=acct_a)["spark_count"] == 7
            and pack_storage.pack_summary(conn, account_id=acct_b)["spark_count"] == 8
        )


def collector_session_checks(out, folder):
    db = folder / "session.db"
    id_a = _ident("steam", "76561198000000401", "FirstAcc")
    id_b = _ident("ea", "1000000000402", "SecondAcc")
    calls = []
    now_t = [0.0]
    current_id = [id_a]
    current_pids = [(1001,)]

    def fake_detect():
        calls.append(now_t[0])
        return current_id[0]

    platform_account.set_enabled(True)
    try:
        with closing(storage.connect(db)) as conn:
            pm = post_match.PostMatch(conn, log=lambda _: None)
            sess = game_accounts.PlatformSession(conn, log=lambda _: None, clock=lambda: now_t[0], detector=fake_detect)
            sess._game_pids = lambda: current_pids[0]
            a1, _, ch1 = sess.refresh(in_match=False, force=True)
            pm.set_account_id(a1)
            pm.on_player_name("FirstAcc", datetime(2026, 12, 5, 20, 0, 0), "大厅")
            # 对局中高频调用绝不触发探测
            now_t[0] = 30.0
            a_mid, _, ch_mid = sess.refresh(in_match=True)
            # PID 变化即使在 POLL_SECONDS 内也立刻重探并切号清旧名
            now_t[0] = 32.0
            current_pids[0] = (2002,)
            current_id[0] = id_b
            a2, _, ch2 = sess.refresh(in_match=False)
            pm.set_account_id(a2)
            # 探测落空返回 None 立刻清空旧身份 不沿用旧号
            now_t[0] = 33.0
            current_pids[0] = ()
            current_id[0] = None
            a_none, ident_none, ch_none = sess.refresh(in_match=False)
            pm.set_account_id(a_none)
            # 写库抛 sqlite3.Error 时吞掉并记日志不崩采集循环
            logs = []
            sess_err = game_accounts.PlatformSession(conn, log=logs.append, clock=lambda: 100.0, detector=lambda: id_a)
            sess_err._game_pids = lambda: (3003,)
            with patch.object(game_accounts, "resolve_platform_account", side_effect=sqlite3.OperationalError("locked")):
                err_acct, err_ident, err_ch = sess_err.refresh(force=True)
            out["PlatformSession 对局零探测 PID 变化即重探 落空清旧号 写库异常不崩"] = (
                ch1 is True and a_mid == a1 and ch_mid is False
                and len(calls) == 3 and ch2 is True and a2 != a1
                and a_none is None and ident_none is None and ch_none is True
                and pm.account_id is None and pm.player_name is None
                and err_acct is None and err_ident is None and err_ch is False
                and any("写入档案失败" in m for m in logs)
            )
    finally:
        platform_account.set_enabled(False)


def audit_regression_checks(out, folder):
    """审计回归 校准全量不混算同名两号 赛季混合归属不判同 嵌套事务回滚干净"""
    db = folder / "audit_regression.db"
    id_1 = _ident("steam", "76561198000020001", "Twin")
    id_2 = _ident("steam", "76561198000020002", "Twin")
    id_3 = _ident("steam", "76561198000020003", "Third")
    with closing(storage.connect(db)) as conn:
        acct_1 = game_accounts.resolve_platform_account(conn, id_1, player_name="Twin")
        acct_2 = game_accounts.resolve_platform_account(conn, id_2, player_name="Twin")
        for read_at, acct, score in (
                ("2026-12-01 10:00:00", acct_1, 1000), ("2026-12-01 11:00:00", None, 1000),
                ("2026-12-01 12:00:00", acct_2, 9999), ("2026-12-01 13:00:00", acct_1, 1000)):
            storage.save_lobby(conn, {
                "read_at": read_at, "player_name": "Twin", "account_id": acct,
                "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": score})
        calibration.drop_misreads(conn)
        left = [(r["read_at"], r["account_id"]) for r in storage.lobby_readings(conn)]
        out["校准全量路径不混算同名两号 acct_2 的大厅读数不被误删"] = (
            ("2026-12-01 12:00:00", acct_2) in left)

        storage.save_season_pending(conn, {
            "player_name": "Twin", "account_id": acct_1, "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 88, "read_at": "2026-12-01 10:05:00"})
        storage.save_season_pending(conn, {
            "player_name": "Twin", "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 12, "read_at": "2026-12-01 10:06:00"})
        pending = storage.season_rows(conn, "pending")
        out["赛季混合归属不判同 未归属行不删已归属同名行且数值不串号"] = (
            len(pending) == 2
            and {r["games"] for r in pending} == {88, 12}
            and {r["account_id"] for r in pending} == {acct_1, None})

        # 嵌套事务 resolve 和 merge_accounts 均使用 savepoint 不误提交外层且完整回滚
        conn.execute("BEGIN")
        conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (900, 1, '2026-12-01 00:00:00')")
        game_accounts.resolve_platform_account(conn, id_3, player_name="Third")
        conn.rollback()
        marker_gone = conn.execute("SELECT COUNT(*) FROM game_accounts WHERE account_id = 900").fetchone()[0] == 0
        ident_gone = conn.execute(
            "SELECT COUNT(*) FROM account_identities WHERE identity_key = ?", (id_3.identity_key,)
        ).fetchone()[0] == 0
        conn.execute("BEGIN")
        conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (901, 1, '2026-12-01 00:00:00')")
        merged_in_tx = game_accounts.merge_accounts(conn, acct_2, acct_1)
        conn.rollback()
        out["嵌套事务安全 resolve 不误提交外层 merge 不报错且回滚干净"] = (
            marker_gone and ident_gone and merged_in_tx
            and conn.execute("SELECT COUNT(*) FROM game_accounts WHERE account_id = 901").fetchone()[0] == 0
            and len(storage.accounts(conn)) == 2)

        for read_at, name, acct, score in (
                ("2026-12-02 10:00:00", None, None, 1000), ("2026-12-02 11:00:00", "Foo", acct_1, 1000),
                ("2026-12-02 12:00:00", None, None, 1500), ("2026-12-02 13:00:00", "Foo", acct_2, 2000),
                ("2026-12-02 14:00:00", None, None, 1000)):
            storage.save_lobby(conn, {
                "read_at": read_at, "player_name": name, "account_id": acct,
                "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": score})
        calibration.drop_misreads(conn)
        scores = {(r["read_at"], r["score"]) for r in storage.lobby_readings(conn)}
        out["无名未归属大厅行单独对账不进多号桶 acct_2 的 2000 不被误删"] = (
            ("2026-12-02 13:00:00", 2000) in scores)

        platform_account.set_enabled(True)
        try:
            sess = game_accounts.PlatformSession(conn, log=lambda _: None, detector=lambda: id_1)
            locked_once, _, _ = sess.refresh(force=True, player_name="Twin")
            platform_account.set_enabled(False)
            cleared_acct, cleared_ident, cleared_changed = sess.refresh(player_name="Twin")
        finally:
            platform_account.set_enabled(False)
        pm = post_match.PostMatch(conn, log=lambda _: None)
        pm.set_account_id(acct_1)
        pm.player_name = "Twin"
        pm.set_account_id(None)
        out["关闭平台识别后会话清身份 PostMatch 清旧号与旧名"] = (
            locked_once == acct_1 and cleared_acct is None and cleared_ident is None and cleared_changed
            and pm.account_id is None and pm.player_name is None)


def panel_isolation_and_edge_checks(out, folder):
    """面板级验收 含同名切换 按 ID 直达拦截 改名同步 account_id 0 局待确认弹窗 非法 batch_id 拦截"""
    db = folder / "panel_checks.db"
    id_a = _ident("steam", "76561198000030001", "Twin")
    id_b = _ident("steam", "76561198000030002", "Twin")
    id_ea = _ident("ea", "1000000030003", "SoloEA")
    with closing(storage.connect(db)) as conn:
        acct_a = game_accounts.resolve_platform_account(conn, id_a, player_name="Twin")
        acct_b = game_accounts.resolve_platform_account(conn, id_b, player_name="Twin")
        acct_ea = game_accounts.resolve_platform_account(conn, id_ea, player_name="SoloEA")
        mid_a = _match(conn, "Twin", "2026-12-01 20:00:00", account_id=acct_a, kills=5)
        mid_b = _match(conn, "Twin", "2026-12-01 20:30:00", account_id=acct_b, kills=1)
        _match(conn, "SoloEA", "2026-12-01 20:50:00", account_id=acct_ea, kills=4)
        stat_b = storage.save_season_pending(conn, {
            "player_name": "Twin", "account_id": acct_b, "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 12, "read_at": "2026-12-01 20:41:00",
        })
        pack_storage.insert_pack_batch(conn, 10, "稀有", player_name="Twin", account_id=acct_a,
                                       recorded_at="2026-12-01 20:12:00")
        pack_storage.insert_pack_batch(conn, 3, "传说", player_name="Twin", account_id=acct_b,
                                       recorded_at="2026-12-01 20:42:00")
        b_u1 = pack_storage.insert_pack_batch(conn, 4, "稀有", recorded_at="2026-12-01 19:00:00")
        b_u2 = pack_storage.insert_pack_batch(conn, 6, "史诗", recorded_at="2026-12-01 19:10:00")

    with patch.dict(panel_app.app.config, {"DB": db}):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        html_a = client.post("/account", data={"token": token, "account": str(acct_a), "next": "/packs"},
                             follow_redirects=True).text
        html_b = client.post("/account", data={"token": token, "account": str(acct_b), "next": "/packs"},
                             follow_redirects=True).text
        acct_page = client.get("/account").text
        out["面板切换同名账号展示短指纹标签且开箱保底互不串线"] = (
            f"Steam · {id_a.identity_key.split(':', 1)[1][:6]}" in acct_page
            and f"Steam · {id_b.identity_key.split(':', 1)[1][:6]}" in acct_page
            and "setting-stack" in acct_page
            and re.search(r'class="packs-spark-value"><span class="num">10<', html_a) is not None
            and re.search(r'class="packs-spark-value"><span class="num">3<', html_b) is not None
        )

        # 按 ID 直达路由在 A 视图下拦住 B 的战绩 分享卡 赛季
        client.post("/account", data={"token": token, "account": str(acct_a), "next": "/matches"})
        del_b = client.post(f"/matches/{mid_b}/delete", data={"token": token})
        share_b = client.get(f"/share/match/{mid_b}.svg")
        season_del_b = client.post(f"/seasons/{stat_b}/delete", data={"token": token})
        with closing(storage.connect(db)) as conn2:
            out["按 ID 直达战绩 赛季 分享卡按当前账号复核 他号记录不删不看"] = (
                del_b.status_code == 404 and share_b.status_code == 404 and season_del_b.status_code == 302
                and storage.get_match(conn2, mid_b) is not None
                and len(storage.season_rows(conn2, account_id=acct_b)) == 1
            )

        # 战绩详情改玩家名同步 account_id 同名只改击杀不改名时保持原 account_id
        client.post(f"/matches/{mid_a}/update", data={
            "token": token, "player_name": "Twin", "kills": "8", "mode": "ranked",
        })
        with closing(storage.connect(db)) as conn2:
            kept_same = storage.get_match(conn2, mid_a)["account_id"] == acct_a
        client.post(f"/matches/{mid_a}/update", data={
            "token": token, "player_name": "SoloEA", "kills": "8", "mode": "ranked",
        })
        with closing(storage.connect(db)) as conn2:
            moved_to_ea = storage.get_match(conn2, mid_a)["account_id"] == acct_ea
        out["战绩编辑改玩家名同步更新 account_id 不改名保留同名原归属"] = kept_same and moved_to_ea

        # 非法 batch_id 不得退化为全部认领 合法单笔与一键认领正常
        bad_claim = client.post("/packs/claim-unowned", data={
            "token": token, "account": str(acct_a), "batch_id": "abc", "next": "/packs?unowned=1",
        }, follow_redirects=True).text
        with closing(storage.connect(db)) as conn2:
            still_two = game_accounts.unowned_pack_count(conn2) == 2
        client.post("/packs/claim-unowned", data={
            "token": token, "account": str(acct_a), "batch_id": str(b_u1), "next": "/packs?unowned=1",
        })
        client.post("/packs/claim-unowned", data={
            "token": token, "account": str(acct_a), "next": "/packs",
        })
        with closing(storage.connect(db)) as conn2:
            claimed_all = (
                game_accounts.unowned_pack_count(conn2) == 0
                and pack_storage.pack_summary(conn2, account_id=acct_a)["spark_count"] == 20
                and b_u2 > 0
            )
        out["开箱认领拒绝非法 batch_id 防误认领全部 正常单笔与一键认领生效"] = (
            "开箱记录编号无效" in bad_claim and still_two and claimed_all
        )

        # 手动合并受 CSRF 保护 合并后数据统一
        denied_merge = client.post("/accounts/merge", data={"source": str(acct_ea), "target": str(acct_a)})
        ok_merge = client.post("/accounts/merge", data={
            "token": token, "source": str(acct_ea), "target": str(acct_a),
        }, follow_redirects=True)
        out["账户页手动合并受 CSRF 保护 合并后双端数据统一"] = (
            denied_merge.status_code == 403 and ok_merge.status_code == 200 and "已将账号" in ok_merge.text
        )

    # 0 局待确认平台账号不崩 name_question 弹窗 可通过 source_id 合并到老号
    db_zero = folder / "zero_match_popup.db"
    id_z = _ident("steam", "76561198000039999")
    with closing(storage.connect(db_zero)) as conn:
        _match(conn, "OldMain", "2026-11-01 20:00:00")
        old_id = storage.accounts(conn)[0]["id"]
        pending_id = game_accounts.resolve_platform_account(conn, id_z, player_name=None, defer_without_name=False)
        pack_storage.insert_pack_batch(conn, 2, "稀有", account_id=pending_id, recorded_at="2026-12-01 20:00:00")
    with patch.dict(panel_app.app.config, {"DB": db_zero}):
        c2 = panel_app.app.test_client()
        tok = panel_app.app.config["TOKEN"]
        page_html = c2.get("/").text
        ans = c2.post("/accounts/answer", data={
            "token": tok, "source_id": str(pending_id), "name": "", "account": str(old_id), "next": "/",
        }, follow_redirects=True)
        with closing(storage.connect(db_zero)) as conn:
            out["0 局待确认平台账号正常弹确认窗并可按 source_id 并回老号"] = (
                'id="name-dialog"' in page_html
                and f'name="source_id" value="{pending_id}"' in page_html
                and ans.status_code == 200 and "已合并" in ans.text
                and len(storage.accounts(conn)) == 1
                and pack_storage.pack_summary(conn, account_id=old_id)["spark_count"] == 2
            )

    # 五处深度审计回归 跨号未归属校准隔离 锁库清旧身份 平台号拆名 赛季保存回填 同名修正保留原号
    db_p1 = folder / "audit_p1_round2.db"
    id_p1 = _ident("steam", "76561198000041001")
    id_p2 = _ident("steam", "76561198000041002")
    with closing(storage.connect(db_p1)) as conn:
        a1 = game_accounts.resolve_platform_account(conn, id_p1, player_name="Twin")
        a2 = game_accounts.resolve_platform_account(conn, id_p2, player_name="Twin")
        m1 = _match(conn, "[TAG] Twin", "2026-12-01 10:10:00", account_id=a1, mode="ranked", rp_delta=30,
                    tier=None, div=None, progress=None)
        _match(conn, "BetaName", "2026-12-01 10:15:00", account_id=a1, mode="ranked", rp_delta=10)
        _match(conn, "Twin", "2026-12-01 10:20:00", account_id=a2, mode="ranked", rp_delta=20)
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 10:25:00", "player_name": "Twin", "account_id": a2,
            "rank_tier": "钻石", "rank_division": "IV", "rank_progress": 200,
            "score": ranks.score("钻石", "IV", 200),
        })
        null_reading = {
            "read_at": "2026-12-01 10:30:00", "player_name": "Twin", "account_id": None,
            "rank_tier": "白金", "rank_division": "I", "rank_progress": 50,
            "score": ranks.score("白金", "I", 50),
        }
        storage.save_lobby(conn, null_reading)
        calibration.calibrate(conn, null_reading, log=lambda _m: None)
        adj = calibration.adjustments(storage.lobby_readings(conn), storage.all_matches(conn))
        m1_after = storage.get_match(conn, m1)
        out["多账号下未归属歧义大厅读数不串算他号也不回写他号段位"] = (
            m1_after["rank_tier"] is None
            and not any(a["after"]["account_id"] is None and a["before"]["account_id"] is not None for a in adj)
        )

        # 平台账号拆名 仅存于 matches 不在 player_names 时也能拆成新号
        storage.answer_name(conn, "BetaName", source_id=a1)
        beta_row = conn.execute("SELECT account_id FROM matches WHERE player_name = 'BetaName'").fetchone()
        out["平台已确认账号按 source_id 拆分新名字真正迁走业务表并建新号"] = (
            beta_row is not None and beta_row["account_id"] not in (None, a1, a2)
        )

        # 历史赛季 _unique_season_acct 综合 matches 不误删同名他号 且 save_season 回写 account_id
        s1 = storage.save_season_pending(conn, {
            "player_name": "Twin", "season": 31, "kind": "ranked", "read_at": "2026-12-01 10:00:00",
            "account_id": a1, "games": 50,
        })
        storage.save_season(conn, s1)
        s_amb = storage.save_season_pending(conn, {
            "player_name": "Twin", "season": 31, "kind": "ranked", "read_at": "2026-12-01 11:00:00",
            "account_id": None, "games": 10,
        })
        storage.save_season(conn, s_amb)
        s_uniq = storage.save_season_pending(conn, {
            "player_name": "BetaName", "season": 31, "kind": "ranked", "read_at": "2026-12-01 11:05:00",
            "account_id": None, "games": 12,
        })
        conn.execute("UPDATE season_stats SET account_id = NULL WHERE stat_id = ?", (s_uniq,))
        conn.commit()
        storage.save_season(conn, s_uniq)
        saved_s1 = conn.execute("SELECT games FROM season_stats WHERE stat_id = ?", (s1,)).fetchone()
        saved_su = conn.execute("SELECT account_id FROM season_stats WHERE stat_id = ?", (s_uniq,)).fetchone()
        out["历史赛季同名未归属不串删他号 唯一名保存后回写 account_id"] = (
            saved_s1 is not None and saved_s1["games"] == 50
            and saved_su is not None and saved_su["account_id"] == beta_row["account_id"]
        )

        # PlatformSession._bind 锁库报错时清旧身份并允许下次重试
        t_val = [100.0]
        pids = [(111,)]
        det_val = [id_p1]
        sess = game_accounts.PlatformSession(conn, clock=lambda: t_val[0], detector=lambda: det_val[0])
        with patch.object(platform_account, "enabled", return_value=True), \
                patch.object(sess, "_game_pids", side_effect=lambda: pids[0]):
            sess.refresh(force=True, player_name="Twin")
            pids[0] = (222,)
            det_val[0] = id_p2
            with patch.object(game_accounts, "resolve_platform_account", side_effect=sqlite3.OperationalError("locked")):
                bad_aid, bad_id, bad_chg = sess.refresh(player_name="Twin")
            t_val[0] = 120.0
            ok_aid, _, _ = sess.refresh(player_name="Twin")
        out["切号遇锁库清旧身份防错归旧号 锁解后自动重试锁定新号"] = (
            bad_aid is None and bad_id is None and bad_chg is True and ok_aid == a2
        )

    # 战绩页同名两号修正战队标签或错名时保留原 account_id 不清空失踪
    with patch.dict(panel_app.app.config, {"DB": db_p1}):
        c3 = panel_app.app.test_client()
        tok3 = panel_app.app.config["TOKEN"]
        c3.post("/account", data={"token": tok3, "account": str(a1), "next": "/matches"})
        c3.post(f"/matches/{m1}/update", data={"token": tok3, "player_name": "Twin"})
        with closing(storage.connect(db_p1)) as conn:
            fixed_m1 = storage.get_match(conn, m1)
            out["战绩页同名两号修正错名保留原 account_id 不致该局失踪"] = (
                fixed_m1["player_name"] == "Twin" and fixed_m1["account_id"] == a1
            )


def main():
    print("游戏账号一等档案与多账号隔离 Schema v11")
    out = {}
    folder = paths.DATA_DIR / "game-accounts-tests"
    folder.mkdir(parents=True, exist_ok=True)
    same_name_isolation_checks(out, folder)
    rename_merge_and_monotone_checks(out, folder)
    migration_and_privacy_checks(out, folder)
    legacy_upgrade_first_detect_checks(out, folder)
    calibration_and_cache_checks(out, folder)
    cloud_merge_identity_checks(out, folder)
    collector_session_checks(out, folder)
    audit_regression_checks(out, folder)
    panel_isolation_and_edge_checks(out, folder)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
