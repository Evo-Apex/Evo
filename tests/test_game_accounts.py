"""Schema v11 游戏账号一等档案、同名隔离、跨端手动合并、未归属开箱认领与云备份对齐测试。"""

import re
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # 先设临时数据目录，不碰真实 data/

import calibration
import cloud_backup
import game_accounts
import pack_storage
import panel_app
import paths
import platform_account
import post_match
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
        mid_a = _match(conn, "Twin", "2026-12-01 20:00:00", account_id=acct_a, kills=5, rp_delta=50)
        mid_b = _match(conn, "Twin", "2026-12-01 20:30:00", account_id=acct_b, kills=1, rp_delta=-20)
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
        adjs = calibration.adjustments(storage.lobby_readings(conn), storage.all_matches(conn))
        adj_by_acct = {c["account_id"]: c["delta"] for c in adjs}
        out["两个同名不同 Steam 账号分入独立 account_id，对局/大厅校准/赛季/开箱完全隔离"] = (
            acct_a != acct_b and len(accts) == 2
            and len(storage.all_matches(conn, account_id=acct_a)) == 1
            and storage.all_matches(conn, account_id=acct_a)[0]["kills"] == 5
            and len(storage.all_matches(conn, account_id=acct_b)) == 1
            and storage.all_matches(conn, account_id=acct_b)[0]["kills"] == 1
            and adj_by_acct == {acct_a: 50, acct_b: 70}
            and pack_storage.pack_summary(conn, account_id=acct_a)["spark_count"] == 10
            and pack_storage.pack_summary(conn, account_id=acct_b)["spark_count"] == 3
            and storage.season_rows(conn, account_id=acct_a)[0]["games"] == 88
            and storage.season_rows(conn, account_id=acct_b)[0]["games"] == 12
        )

    with patch.dict(panel_app.app.config, {"DB": db}):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        html_a = client.post("/account", data={"token": token, "account": str(acct_a), "next": "/packs"},
                             follow_redirects=True).text
        html_b = client.post("/account", data={"token": token, "account": str(acct_b), "next": "/packs"},
                             follow_redirects=True).text
        acct_page = client.get("/account").text
        out["面板切换同名账号展示脱敏短指纹标签且开箱保底互不串线"] = (
            f"Steam · {id_a.identity_key.split(':', 1)[1][:6]}" in acct_page
            and f"Steam · {id_b.identity_key.split(':', 1)[1][:6]}" in acct_page
            and re.search(r'class="packs-spark-value"><span class="num">10<', html_a) is not None
            and re.search(r'class="packs-spark-value"><span class="num">3<', html_b) is not None
        )
        # 按 ID 直达路由在 A 视图下不能碰 B 的局/赛季（战绩 update/delete、证据、分享卡、赛季 save/delete）
        client.post("/account", data={"token": token, "account": str(acct_a), "next": "/matches"})
        del_b = client.post(f"/matches/{mid_b}/delete", data={"token": token})
        share_b = client.get(f"/share/match/{mid_b}.svg")
        with closing(storage.connect(db)) as conn2:
            stat_b = storage.season_rows(conn2, account_id=acct_b)[0]["stat_id"]
        season_del_b = client.post(f"/seasons/{stat_b}/delete", data={"token": token})
        with closing(storage.connect(db)) as conn2:
            by_id_ok = (
                del_b.status_code == 404
                and share_b.status_code == 404
                and storage.get_match(conn2, mid_b) is not None
                and len(storage.season_rows(conn2, account_id=acct_b)) == 1
            )
        out["按 ID 直达战绩/赛季/分享卡按当前账号复核，他号记录不删不看"] = by_id_ok and season_del_b.status_code == 302
        # 删除 A 账号不能误伤同名 B 账号
        client.post("/accounts/delete", data={"token": token, "account": str(acct_a)}, follow_redirects=True)
    with closing(storage.connect(db)) as conn:
        out["删除同名账号 A 只清 A 的数据，同名账号 B 完好无损"] = (
            len(storage.accounts(conn)) == 1
            and storage.accounts(conn)[0]["id"] == acct_b
            and len(storage.all_matches(conn)) == 1
            and storage.all_matches(conn)[0]["kills"] == 1
            and pack_storage.pack_summary(conn, account_id=acct_b)["spark_count"] == 3
        )


def rename_and_merge_checks(out, folder):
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
        out["同平台账号游戏内改名自动留在原档案，不拆新号也不弹待确认"] = (
            len(accts_after_rename) == 1
            and accts_after_rename[0]["id"] == acct_steam
            and accts_after_rename[0]["confirmed"] is True
            and accts_after_rename[0]["games"] == 2
        )

        acct_ea = game_accounts.resolve_platform_account(conn, ea_id, player_name="AlphaEA")
        _match(conn, "AlphaEA", "2026-12-02 22:00:00", account_id=acct_ea)
        pack_storage.insert_pack_batch(conn, 5, "史诗", player_name="AlphaEA", account_id=acct_ea,
                                       recorded_at="2026-12-02 22:05:00")

    with patch.dict(panel_app.app.config, {"DB": db}):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        denied = client.post("/accounts/merge", data={"source": str(acct_ea), "target": str(acct_steam)})
        merged = client.post(
            "/accounts/merge",
            data={"token": token, "source": str(acct_ea), "target": str(acct_steam)},
            follow_redirects=True,
        )
    with closing(storage.connect(db)) as conn:
        re_steam = game_accounts.resolve_platform_account(conn, steam_id)
        re_ea = game_accounts.resolve_platform_account(conn, ea_id)
        idents = game_accounts.account_identities(conn, acct_steam)
        out["账户页手动合并 Steam 与 EA 档案受 CSRF 保护，合并后双端数据与身份统一"] = (
            denied.status_code == 403
            and merged.status_code == 200
            and "已将账号" in merged.text
            and len(storage.accounts(conn)) == 1
            and re_steam == re_ea == acct_steam
            and {i["platform"] for i in idents} == {"steam", "ea"}
            and len(storage.all_matches(conn, account_id=acct_steam)) == 3
            and pack_storage.pack_summary(conn, account_id=acct_steam)["spark_count"] == 12
        )


def unowned_pack_claim_checks(out, folder):
    db = folder / "claim.db"
    steam_id = _ident("steam", "76561198000000201", "ClaimUser")
    with closing(storage.connect(db)) as conn:
        acct = game_accounts.resolve_platform_account(conn, steam_id, player_name="ClaimUser")
        _match(conn, "ClaimUser", "2026-12-03 20:00:00", account_id=acct)
        b1 = pack_storage.insert_pack_batch(conn, 4, "稀有", recorded_at="2026-12-03 19:00:00")
        b2 = pack_storage.insert_pack_batch(conn, 6, "史诗", recorded_at="2026-12-03 19:10:00")

    with patch.dict(panel_app.app.config, {"DB": db}):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        before = client.get("/packs").text
        unowned_html = client.get("/packs?unowned=1").text
        # 单笔认领 b1
        one = client.post("/packs/claim-unowned", data={
            "token": token, "account": str(acct), "batch_id": str(b1), "next": "/packs?unowned=1",
        })
        mid = client.get("/packs").text
        # 全部一键认领剩余 b2
        rest = client.post("/packs/claim-unowned", data={
            "token": token, "account": str(acct), "next": "/packs",
        })
        after = client.get("/packs").text
        out["未归属开箱不串入账号保底，可单笔或一键认领到目标游戏账号"] = (
            re.search(r'class="packs-spark-value"><span class="num">0<', before) is not None
            and f'id="pack-{b1}"' in unowned_html and f'id="pack-{b2}"' in unowned_html
            and one.status_code == 302 and rest.status_code == 302
            and re.search(r'class="packs-spark-value"><span class="num">4<', mid) is not None
            and re.search(r'class="packs-spark-value"><span class="num">10<', after) is not None
            and "unowned-banner" not in after
            and "已将 1 次未归属开箱记录认领到" in after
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
        # 故意颠倒顺序：远端先注册 B(#1) 再注册 A(#2)，验证按 identity_key 精准重映射
        rb = game_accounts.resolve_platform_account(conn, id_b, player_name="TwinCloud")
        ra = game_accounts.resolve_platform_account(conn, id_a, player_name="TwinCloud")
        _match(conn, "TwinCloud", "2026-12-04 21:00:00", account_id=ra, kills=9)
        _match(conn, "TwinCloud", "2026-12-04 21:30:00", account_id=rb, kills=4)
        # 源库业务行引用了无档案行的孤儿编号 99：合并时必须重映射成新账号，不能按 99 直通进主库。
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

    with closing(storage.connect(db)) as conn:
        pm = post_match.PostMatch(conn, log=lambda _: None)
        sess = game_accounts.PlatformSession(conn, log=lambda _: None, clock=lambda: now_t[0], detector=fake_detect)
        sess._game_pids = lambda: current_pids[0]
        # 首次强制探测
        a1, _, ch1 = sess.refresh(in_match=False, force=True)
        pm.set_account_id(a1)
        pm.on_player_name("FirstAcc", datetime(2026, 12, 5, 20, 0, 0), "大厅")
        # 对局中高频调用绝不触发探测
        now_t[0] = 30.0
        a_mid, _, ch_mid = sess.refresh(in_match=True)
        # 切号（新 PID + 新 EA 账号）：应清空旧 player_name，防止串号
        now_t[0] = 45.0
        current_pids[0] = (2002,)
        current_id[0] = id_b
        a2, _, ch2 = sess.refresh(in_match=False)
        pm.set_account_id(a2)
        out["PlatformSession 对局中零探测；切平台账号时清空旧 player_name 防串号"] = (
            ch1 is True and a_mid == a1 and ch_mid is False
            and len(calls) == 2 and ch2 is True and a2 != a1
            and pm.account_id == a2 and pm.player_name is None
        )


def audit_regression_checks(out, folder):
    """审计回归：校准全量路径不混算同名两号、赛季混合归属不判同、嵌套事务不误提交/不冲掉外层。"""
    db = folder / "audit_regression.db"
    id_1 = _ident("steam", "76561198000020001", "Twin")
    id_2 = _ident("steam", "76561198000020002", "Twin")
    with closing(storage.connect(db)) as conn:
        acct_1 = game_accounts.resolve_platform_account(conn, id_1, player_name="Twin")
        acct_2 = game_accounts.resolve_platform_account(conn, id_2, player_name="Twin")
        # 同名两号大厅读数交错、中间一条未归属：全量 drop_misreads 的 legacy 桶不得混算并删掉 acct_2 的读数。
        for read_at, acct, score in (
                ("2026-12-01 10:00:00", acct_1, 1000), ("2026-12-01 11:00:00", None, 1000),
                ("2026-12-01 12:00:00", acct_2, 9999), ("2026-12-01 13:00:00", acct_1, 1000)):
            storage.save_lobby(conn, {
                "read_at": read_at, "player_name": "Twin", "account_id": acct,
                "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": score})
        calibration.drop_misreads(conn)
        left = [(r["read_at"], r["account_id"]) for r in storage.lobby_readings(conn)]
        out["校准全量路径不混算同名两号：acct_2 的大厅读数不被误删"] = (
            ("2026-12-01 12:00:00", acct_2) in left)

        # 赛季：acct_1 的 pending 行不能被同名未归属(account_id=None)的新行判同删掉/继承账号。
        storage.save_season_pending(conn, {
            "player_name": "Twin", "account_id": acct_1, "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 88, "read_at": "2026-12-01 10:05:00"})
        storage.save_season_pending(conn, {
            "player_name": "Twin", "season": 31, "kind": "ranked",
            "season_name": "S31", "games": 12, "read_at": "2026-12-01 10:06:00"})
        pending = storage.season_rows(conn, "pending")
        out["赛季混合归属不判同：未归属行不删已归属同名行、数值不串号"] = (
            len(pending) == 2
            and {r["games"] for r in pending} == {88, 12}
            and {r["account_id"] for r in pending} == {acct_1, None})

        # 嵌套事务：resolve 的 persona 更新不能误提交外层；merge_accounts 在外层事务里调用不能报错冲掉外层。
        conn.execute("BEGIN")
        conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (900, 1, '2026-12-01 00:00:00')")
        game_accounts.resolve_platform_account(
            conn, platform_account.PlatformIdentity(
                platform="steam", identity_key=id_1.identity_key, persona_hint="TwinChanged", source="test"),
            player_name="Twin")
        conn.rollback()
        marker_gone = conn.execute("SELECT COUNT(*) FROM game_accounts WHERE account_id = 900").fetchone()[0] == 0
        persona_back = conn.execute(
            "SELECT persona_hint FROM account_identities WHERE identity_key = ?", (id_1.identity_key,)).fetchone()[0] == "Twin"
        conn.execute("BEGIN")
        conn.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (901, 1, '2026-12-01 00:00:00')")
        merged_in_tx = game_accounts.merge_accounts(conn, acct_2, acct_1)
        conn.rollback()
        out["嵌套事务安全：resolve 不误提交外层、merge 不报错且回滚干净"] = (
            marker_gone and persona_back and merged_in_tx
            and conn.execute("SELECT COUNT(*) FROM game_accounts WHERE account_id = 901").fetchone()[0] == 0
            and len(storage.accounts(conn)) == 2)

        # 无名未归属行不进任何账号桶：无名 NULL 三连 + 两号具名读数交错时，他号合法读数不能被拼成假误读删掉。
        for read_at, name, acct, score in (
                ("2026-12-02 10:00:00", None, None, 1000), ("2026-12-02 11:00:00", "Foo", acct_1, 1000),
                ("2026-12-02 12:00:00", None, None, 1500), ("2026-12-02 13:00:00", "Foo", acct_2, 2000),
                ("2026-12-02 14:00:00", None, None, 1000)):
            storage.save_lobby(conn, {
                "read_at": read_at, "player_name": name, "account_id": acct,
                "rank_tier": "黄金", "rank_division": "II", "rank_progress": 100, "score": score})
        calibration.drop_misreads(conn)
        scores = {(r["read_at"], r["score"]) for r in storage.lobby_readings(conn)}
        out["无名未归属大厅行单独对账、不进账号桶：acct_2 的 2000 不被当误读删除"] = (
            ("2026-12-02 13:00:00", 2000) in scores)

        # 关掉平台识别：PlatformSession 立刻清缓存身份，PostMatch 清旧号与旧名字（不再续写旧号归属）。
        sess = game_accounts.PlatformSession(conn, log=lambda _: None, detector=lambda: id_1)
        locked_once, _, _ = sess.refresh(force=True, player_name="Twin")
        platform_account.set_enabled(False)
        try:
            cleared_acct, cleared_ident, cleared_changed = sess.refresh(player_name="Twin")
        finally:
            platform_account.set_enabled(True)
        pm = post_match.PostMatch(conn, log=lambda _: None)
        pm.set_account_id(acct_1)
        pm.player_name = "Twin"
        pm.set_account_id(None)
        out["关闭平台识别后会话清身份、PostMatch 清旧号与旧名"] = (
            locked_once == acct_1 and cleared_acct is None and cleared_ident is None and cleared_changed
            and pm.account_id is None and pm.player_name is None)


def main():
    print("游戏账号一等档案与多账号隔离（Schema v11）")
    out = {}
    folder = paths.DATA_DIR / "game-accounts-tests"
    folder.mkdir(parents=True, exist_ok=True)
    same_name_isolation_checks(out, folder)
    rename_and_merge_checks(out, folder)
    unowned_pack_claim_checks(out, folder)
    cloud_merge_identity_checks(out, folder)
    collector_session_checks(out, folder)
    audit_regression_checks(out, folder)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
