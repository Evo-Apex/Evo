"""战绩页右键多选、回收站、恢复与删除前后的校准分数测试。"""

import re
from contextlib import closing
from datetime import datetime, timedelta
from unittest import mock

from _bootstrap import panel_css
from fake_game import report

import calibration
import cloud_backup
import game_accounts
import panel_app
import paths
import ranks
import screenshots
import storage


def _reset_db(path):
    for suffix in ("", "-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    storage.invalidate_schema_cache(path)


def calibration_checks(checks, client, token, delta):
    """两局合计 +103，分别验证大厅刚好对上、原本就有校准差值的情况。"""
    path = storage.DB_PATH.parent / f"recycle_calibration_{delta}.db"
    _reset_db(path)
    panel_app.app.config["DB"] = path
    owner = {"player_name": "MainPlayer", "account_id": 1}
    page = "/matches?range=all"
    form = {"token": token, "next": page}
    label = f"原校准 +{delta}" if delta else "原无校准行"

    def snapshot():
        # 用战绩页本身触发到期清理，再跨连接对比完整的计算结果和绿色行（含时间、分数）。
        response = client.get(page)
        assert response.status_code == 200
        rows = re.findall(r'<tr class="cal-row".*?</tr>', response.get_data(as_text=True), re.S)
        with closing(storage.connect(path)) as conn:
            return calibration.cached_adjustments(conn), rows

    with closing(storage.connect(path)) as conn:
        for when, progress in (("21:00", 200), ("21:30", 303 + delta)):
            storage.save_lobby(conn, {
                **owner, "read_at": f"2026-12-27 {when}:00", "rank_tier": "黄金", "rank_division": "III",
                "rank_progress": progress, "score": ranks.score("黄金", "III", progress),
            })
        first, second = [
            storage.insert_match(conn, {**owner, "ended_at": f"2026-12-27 {when}:00", "mode": "ranked", "rp_delta": rp})
            for when, rp in (("21:10", -15), ("21:20", 118))
        ]

    before = snapshot()
    found, rows = before
    checks[f"{label}：删除前计算与战绩页一致"] = (
        [c["delta"] for c in found] == ([delta] if delta else [])
        and len(rows) == len(found)
        and all("校准分数" in row and f">+{delta}<" in row and "data-match-id" not in row for row in rows)
    )
    result = client.post("/matches/delete-batch", data={**form, "match_ids": [first, second]})
    with closing(storage.connect(path)) as conn:
        moved = storage.count_deleted_matches(conn) == 2 and not storage.all_matches(conn)
    checks[f"{label}：批量软删除后不变"] = result.status_code == 302 and moved and snapshot() == before

    result = client.post(f"/matches/{first}/restore", data=form)
    with closing(storage.connect(path)) as conn:
        restored = storage.get_match(conn, first) is not None and storage.count_deleted_matches(conn) == 1
    checks[f"{label}：恢复一局后不重复抵扣"] = result.status_code == 302 and restored and snapshot() == before

    with closing(storage.connect(path)) as conn:
        expired_at = (datetime.now() - timedelta(days=3, seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE deleted_matches SET deleted_at = ? WHERE match_id = ?", (expired_at, second))
        conn.commit()
    after_expiry = snapshot()
    with closing(storage.connect(path)) as conn:
        purged = storage.get_deleted_match(conn, second) is None
    checks[f"{label}：另一局满 3 天自动清理后不变"] = purged and after_expiry == before

    result = client.post(f"/matches/{first}/delete", data=form)
    with closing(storage.connect(path)) as conn:
        removed = storage.get_match(conn, first) is None and not storage.count_deleted_matches(conn)
    checks[f"{label}：面板单局删除后不变"] = result.status_code == 302 and removed and snapshot() == before


def offset_checks(checks):
    """抵扣与回收站共用事务，按账号清理与合并，v13 升级 v14 与缺表旧库均正常。"""
    path = storage.DB_PATH.parent / "recycle_offsets.db"
    _reset_db(path)

    def offsets(conn):
        return dict(conn.execute("SELECT match_id, rp_delta FROM calibration_offsets"))

    with closing(storage.connect(path)) as conn:
        first = game_accounts.allocate_account_id(conn)
        second = game_accounts.allocate_account_id(conn)
        when = "2026-12-27 21:10:00"

        def game(mode, rp, account=first, ended_at=when):
            return storage.insert_match(conn, {
                "player_name": "SameName", "account_id": account, "ended_at": ended_at, "mode": mode, "rp_delta": rp,
            })

        ranked = game("ranked", -25)
        unknown = game(None, 40, second)
        ignored = [game("ranked", 0), game("ranked", None), game("ranked", 10, ended_at=None),
                   game("pubs", 20), game("wildcard", 30), game("other", 50)]
        storage.delete_match(conn, game("ranked", 12))
        checks["底层直接删除不写校准抵扣"] = not offsets(conn)

        conn.execute("BEGIN")
        storage.soft_delete_match(conn, ranked)
        recorded = offsets(conn) == {ranked: -25}
        conn.rollback()
        checks["软删除回滚时对局、回收站和校准抵扣一起回滚"] = (
            recorded and storage.get_match(conn, ranked) is not None
            and not offsets(conn) and not storage.count_deleted_matches(conn)
        )
        storage.soft_delete_matches(conn, [ranked, unknown, *ignored])
        expected = {ranked: -25, unknown: 40}
        checks["仅有结束时间且 RP 非零的排位局或模式未知局写入抵扣"] = offsets(conn) == expected
        conn.execute("BEGIN")
        storage.restore_deleted_match(conn, ranked)
        restored = offsets(conn) == {unknown: 40}
        conn.rollback()
        checks["恢复回滚时原抵扣和回收站记录仍在"] = (
            restored and offsets(conn) == expected and storage.get_deleted_match(conn, ranked) is not None
            and storage.get_match(conn, ranked) is None
        )

        conn.execute("DROP TABLE calibration_offsets")
        for stamp, score in (("21:00", 6200), ("21:30", 6240)):
            storage.save_lobby(conn, {"account_id": second, "read_at": f"2026-12-27 {stamp}:00", "score": score})
        checks["缺抵扣表的旧库仍可读取校准行"] = [r["delta"] for r in calibration.cached_adjustments(conn)] == [40]

    with closing(storage.connect(path)) as conn:
        checks["重连时补齐抵扣表，从回收站补记尚未过期的排位分"] = (
            offsets(conn) == expected and not calibration.cached_adjustments(conn)
        )
        storage.delete_account(conn, first)
        checks["删除账号只清理本账号的回收站和抵扣，保留同名另一账号"] = (
            offsets(conn) == {unknown: 40} and storage.count_deleted_matches(conn) == 1
            and storage.get_deleted_match(conn, unknown) is not None
        )
        storage.delete_all_matches(conn)
        checks["清空战绩时回收站、抵扣和大厅读数一起清空"] = (
            not storage.count_deleted_matches(conn) and not offsets(conn) and not storage.lobby_readings(conn)
        )

    # v13（含 teammate_merges）升级至 v14 保留队友合并决定并创建回收站与抵扣表
    v13_path = storage.DB_PATH.parent / "recycle_upgrade_v13.db"
    _reset_db(v13_path)
    with closing(storage.connect(v13_path)) as conn:
        storage.save_teammate_merge_decisions(conn, ["100001"], ["200002"], True)
        conn.executescript("DROP TABLE deleted_matches; DROP TABLE calibration_offsets; PRAGMA user_version = 13;")
    with closing(storage.connect(v13_path)) as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        merges = storage.teammate_merge_decisions(conn)
    checks["v13 旧库升至 v14 保留 teammate_merges 并补齐回收站与抵扣表"] = (
        ver == storage.SCHEMA_VERSION == 14
        and {"teammate_merges", "deleted_matches", "calibration_offsets"} <= tables
        and merges == {("100001", "200002"): True}
    )

    # 合并账号同步迁移回收站与校准抵扣，避免合并后出现幽灵校准行或丢回收站战绩
    merge_path = storage.DB_PATH.parent / "recycle_merge_accounts.db"
    _reset_db(merge_path)
    with closing(storage.connect(merge_path)) as conn:
        src_acct = game_accounts.allocate_account_id(conn, confirmed=1)
        dst_acct = game_accounts.allocate_account_id(conn, confirmed=1)
        for stamp, score in (("21:00", 6200), ("21:30", 6250)):
            storage.save_lobby(conn, {
                "player_name": "SrcName", "account_id": src_acct,
                "read_at": f"2026-12-27 {stamp}:00", "score": score,
            })
        mid_merge = storage.insert_match(conn, {
            "player_name": "SrcName", "account_id": src_acct,
            "ended_at": "2026-12-27 21:15:00", "mode": "ranked", "rp_delta": 50,
        })
        storage.soft_delete_match(conn, mid_merge)
        merged_ok = game_accounts.merge_accounts(conn, src_acct, dst_acct)
        cal_after_merge = calibration.cached_adjustments(conn)
        deleted_in_dst = storage.count_deleted_matches(conn, account_id=dst_acct)
        restored_mid = storage.restore_deleted_match(conn, mid_merge)
        restored_row = storage.get_match(conn, restored_mid) if restored_mid is not None else None
        cal_after_restore = calibration.cached_adjustments(conn)
    checks["合并账号同步迁移回收站与校准抵扣，合并与恢复后均不生幽灵校准行"] = (
        merged_ok and not cal_after_merge and deleted_in_dst == 1
        and restored_row is not None and restored_row["account_id"] == dst_acct
        and not cal_after_restore
    )


def redteam_regression_checks(checks, client, token):
    """覆盖校准保护、云备份合并去重/消抵扣、v13 缺抵扣表升级、删光可见性、删号清截图与设置页清空。"""
    # P0-1a: drop_misreads 不误删夹在已删排位局之间的合法大厅读数
    p_mis = storage.DB_PATH.parent / "recycle_drop_misreads.db"
    _reset_db(p_mis)
    with closing(storage.connect(p_mis)) as conn:
        for when, prog in (("21:00", 200), ("21:15", 250), ("21:30", 200)):
            storage.save_lobby(conn, {
                "player_name": "P0Player", "account_id": 1, "read_at": f"2026-12-27 {when}:00",
                "rank_tier": "黄金", "rank_division": "III", "rank_progress": prog,
                "score": ranks.score("黄金", "III", prog),
            })
        m_a = storage.insert_match(conn, {
            "player_name": "P0Player", "account_id": 1, "ended_at": "2026-12-27 21:10:00",
            "mode": "ranked", "rp_delta": 50,
        })
        m_b = storage.insert_match(conn, {
            "player_name": "P0Player", "account_id": 1, "ended_at": "2026-12-27 21:25:00",
            "mode": "ranked", "rp_delta": -50,
        })
        storage.soft_delete_matches(conn, [m_a, m_b])
        dropped = calibration.drop_misreads(conn)
        left_lobbies = len(storage.lobby_readings(conn))
    checks["P0-1a：删局后 drop_misreads 不误删夹在已删排位局之间的合法大厅读数"] = (
        not dropped and left_lobbies == 3
    )

    # P0-1b: fix_rps 不把已删排位局的 RP 覆写到同窗口 SOURCE_LOBBY 现存局上
    p_fix = storage.DB_PATH.parent / "recycle_fix_rps.db"
    _reset_db(p_fix)
    with closing(storage.connect(p_fix)) as conn:
        for when, prog in (("21:00", 200), ("21:30", 280)):
            storage.save_lobby(conn, {
                "player_name": "P0Player", "account_id": 1, "read_at": f"2026-12-27 {when}:00",
                "rank_tier": "黄金", "rank_division": "III", "rank_progress": prog,
                "score": ranks.score("黄金", "III", prog),
            })
        m_xp = storage.insert_match(conn, {
            "player_name": "P0Player", "account_id": 1, "ended_at": "2026-12-27 21:10:00",
            "mode": "ranked", "rp_delta": 50, "rp_source": "经验值页",
        })
        m_cal = storage.insert_match(conn, {
            "player_name": "P0Player", "account_id": 1, "ended_at": "2026-12-27 21:20:00",
            "mode": "ranked", "rp_delta": 30, "rp_source": calibration.SOURCE_LOBBY,
        })
        storage.soft_delete_match(conn, m_xp)
        calibration.fix_rps(conn)
        m_cal_after = storage.get_match(conn, m_cal)
        cals_after = calibration.cached_adjustments(conn)
    checks["P0-1b：删局后 fix_rps 不篡改同窗口现存局 RP，也不生幽灵校准行"] = (
        m_cal_after is not None and m_cal_after["rp_delta"] == 30 and not cals_after
    )

    # P1-2: 云备份合并尊重回收站不重复导回，彻底删后合入复活时同步撤销对应抵扣
    p_main = storage.DB_PATH.parent / "recycle_merge_main.db"
    p_src = storage.DB_PATH.parent / "recycle_merge_src.db"
    _reset_db(p_main)
    _reset_db(p_src)
    with closing(storage.connect(p_main)) as conn:
        m_acct = game_accounts.allocate_account_id(conn, confirmed=1)
        for when, prog in (("21:00", 200), ("21:30", 290)):
            storage.save_lobby(conn, {
                "player_name": "MergeP", "account_id": m_acct, "read_at": f"2026-12-27 {when}:00",
                "rank_tier": "黄金", "rank_division": "III", "rank_progress": prog,
                "score": ranks.score("黄金", "III", prog),
            })
        m_soft = storage.insert_match(conn, {
            "started_at": "2026-12-27 21:02:00", "ended_at": "2026-12-27 21:10:00",
            "player_name": "MergeP", "account_id": m_acct, "mode": "ranked", "rp_delta": 50,
        })
        m_hard = storage.insert_match(conn, {
            "started_at": "2026-12-27 21:12:00", "ended_at": "2026-12-27 21:20:00",
            "player_name": "MergeP", "account_id": m_acct, "mode": "ranked", "rp_delta": 40,
        })
        storage.sync_names(conn)
        storage.backup_db(conn, p_src)
        storage.soft_delete_match(conn, m_soft)
        storage.delete_match(conn, m_hard, keep_calibration=True)
        conn.execute("ATTACH DATABASE ? AS src", (str(p_src),))
        try:
            mapping = cloud_backup._merge_names(conn)
            counts = cloud_backup._merge_tables(conn, mapping)
            conn.commit()
        finally:
            conn.execute("DETACH DATABASE src")
        live_rows = storage.all_matches(conn)
        cals_merged = calibration.cached_adjustments(conn)
        off_left = dict(conn.execute("SELECT match_id, rp_delta FROM calibration_offsets"))
    checks["P1-2：云备份合并不导回回收站中的局，复活彻底删除的局时同步撤掉抵扣"] = (
        counts["matches"] == 1
        and len(live_rows) == 1 and live_rows[0]["ended_at"] == "2026-12-27 21:20:00"
        and off_left == {m_soft: 50}
        and not cals_merged
    )

    # P1-3: v13 早期测试库（有 deleted_matches 但缺 calibration_offsets）升至 v14 自动回填抵扣
    p_early = storage.DB_PATH.parent / "recycle_early_v13.db"
    _reset_db(p_early)
    with closing(storage.connect(p_early)) as conn:
        m_early = storage.insert_match(conn, {
            "player_name": "EarlyP", "account_id": 1, "ended_at": "2026-12-27 21:10:00",
            "mode": "ranked", "rp_delta": 65,
        })
        storage.soft_delete_match(conn, m_early)
        conn.executescript("DROP TABLE calibration_offsets; PRAGMA user_version = 13;")
    with closing(storage.connect(p_early)) as conn:
        ver_e = conn.execute("PRAGMA user_version").fetchone()[0]
        off_e = dict(conn.execute("SELECT match_id, rp_delta FROM calibration_offsets"))
    checks["P1-3：v13 早期库（已有回收站无抵扣表）升 v14 自动补记未过期排位分"] = (
        ver_e == storage.SCHEMA_VERSION == 14 and off_e == {m_early: 65}
    )

    # P1-4: 某账号正式战绩全删后仍保留在账号列表中可访问回收站；删游戏账号同步删回收站独占截图
    p_acct = storage.DB_PATH.parent / "recycle_acct_vis.db"
    _reset_db(p_acct)
    live_dir = paths.CAPTURES_DIR / "live" / "20261227_230000"
    live_dir.mkdir(parents=True, exist_ok=True)
    shot_acct = live_dir / "02_230101.png"
    shot_acct.write_bytes(b"png-acct-trash")
    rel_acct = paths.data_relative(shot_acct)
    with closing(storage.connect(p_acct)) as conn:
        a1 = game_accounts.allocate_account_id(conn, confirmed=1)
        a2 = game_accounts.allocate_account_id(conn, confirmed=1)
        storage.insert_match(conn, {
            "player_name": "Alpha", "account_id": a1, "ended_at": "2026-12-27 21:00:00", "mode": "ranked", "rp_delta": 10,
        })
        m_a2 = storage.insert_match(conn, {
            "player_name": "Beta", "account_id": a2, "ended_at": "2026-12-27 21:05:00",
            "mode": "ranked", "rp_delta": 20, "evidence_path": rel_acct,
        })
        storage.soft_delete_match(conn, m_a2)
        accts_after_del = storage.accounts(conn)
        beta_entry = next((a for a in accts_after_del if a["id"] == a2), None)
    panel_app.app.config["DB"] = p_acct
    with mock.patch.object(screenshots, "keep_all", return_value=False):
        del_acct_res = client.post("/accounts/delete", data={"token": token, "account": str(a2)})
    checks["P1-4：正式战绩全移回收站时账号仍可见，删游戏账号同步清理回收站独占截图"] = (
        beta_entry is not None and beta_entry["games"] == 0 and beta_entry["name"] == "Beta"
        and del_acct_res.status_code == 302 and not shot_acct.exists()
    )
    shot_acct.unlink(missing_ok=True)
    try:
        live_dir.rmdir()
    except OSError:
        pass

    # P1-6: 全部正式战绩移入回收站后，设置页清空按钮仍可用且能清空回收站与大厅读数
    p_clear = storage.DB_PATH.parent / "recycle_settings_clear.db"
    _reset_db(p_clear)
    with closing(storage.connect(p_clear)) as conn:
        storage.save_lobby(conn, {
            "player_name": "ClrP", "account_id": 1, "read_at": "2026-12-27 21:00:00", "score": 6200,
        })
        m_clr = storage.insert_match(conn, {
            "player_name": "ClrP", "account_id": 1, "ended_at": "2026-12-27 21:05:00",
            "mode": "ranked", "rp_delta": 15,
        })
        storage.soft_delete_match(conn, m_clr)
    panel_app.app.config["DB"] = p_clear
    settings_html = client.get("/settings").get_data(as_text=True)
    clear_btn = re.search(r'<form[^>]+action="/settings/clear".*?</form>', settings_html, re.S)
    clear_enabled = clear_btn is not None and "disabled" not in clear_btn.group(0)
    clear_res = client.post("/settings/clear", data={"token": token})
    with closing(storage.connect(p_clear)) as conn:
        cleared_all = not storage.has_match_data(conn)
    for bak in p_clear.parent.glob(f"{p_clear.name}.bak-*"):
        bak.unlink(missing_ok=True)
    checks["P1-6：正式战绩全在回收站时设置页清空按钮可用且能彻底清空回收站与大厅读数"] = (
        clear_enabled and clear_res.status_code == 302 and cleared_all
    )

    # R2-P1-1: _check_rp -> _fill_last_rank 不把已删排位局之后的大厅段位错写给更早的现存局
    p_rank = storage.DB_PATH.parent / "recycle_fill_last_rank.db"
    _reset_db(p_rank)
    with closing(storage.connect(p_rank)) as conn:
        storage.save_lobby(conn, {
            "player_name": "RankP", "account_id": 1, "read_at": "2026-12-27 21:00:00",
            "rank_tier": "黄金", "rank_division": "III", "rank_progress": 200,
            "score": ranks.score("黄金", "III", 200),
        })
        m_early_live = storage.insert_match(conn, {
            "player_name": "RankP", "account_id": 1, "ended_at": "2026-12-27 21:10:00",
            "mode": "ranked", "rp_delta": 50,
        })
        m_later_del = storage.insert_match(conn, {
            "player_name": "RankP", "account_id": 1, "ended_at": "2026-12-27 21:20:00",
            "mode": "ranked", "rp_delta": 100,
        })
        storage.soft_delete_match(conn, m_later_del)
        new_lobby = {
            "player_name": "RankP", "account_id": 1, "read_at": "2026-12-27 21:25:00",
            "rank_tier": "黄金", "rank_division": "III", "rank_progress": 350,
            "score": ranks.score("黄金", "III", 350),
        }
        storage.save_lobby(conn, new_lobby)
        calibration.calibrate(conn, new_lobby, log=lambda _: None)
        live_after = storage.get_match(conn, m_early_live)
    checks["R2-P1-1：回大厅校准不越过已删局错写更早现存局段位，而是精确反推"] = (
        live_after is not None
        and live_after["rank_tier"] == "黄金"
        and live_after["rank_division"] == "III"
        and live_after["rank_progress"] == 250
    )

    # R2-P1-2: 同名多号一号全进回收站时不吞并未归属记录、删号能隔离、拆回收站副名能分配新账号
    p_twin = storage.DB_PATH.parent / "recycle_twin_ambiguous.db"
    _reset_db(p_twin)
    with closing(storage.connect(p_twin)) as conn:
        t1 = game_accounts.allocate_account_id(conn, confirmed=1)
        t2 = game_accounts.allocate_account_id(conn, confirmed=1)
        conn.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES ('Twin', ?, 1)", (t1,))
        storage.insert_match(conn, {
            "player_name": "Twin", "account_id": t1, "ended_at": "2026-12-27 20:00:00", "mode": "pubs",
        })
        m_t2 = storage.insert_match(conn, {
            "player_name": "Twin", "account_id": t2, "ended_at": "2026-12-27 20:05:00", "mode": "pubs",
        })
        m_unowned = storage.insert_match(conn, {
            "player_name": "Twin", "account_id": None, "ended_at": "2026-12-27 19:00:00", "mode": "pubs",
        })
        storage.soft_delete_match(conn, m_t2)
        storage.accounts(conn)  # 触发 sync_names + backfill_legacy_accounts
        unowned_after_list = storage.get_match(conn, m_unowned)["account_id"]
        storage.delete_account(conn, t2)
        unowned_after_del = storage.get_match(conn, m_unowned)["account_id"]
        # 账户 t1 下副名 Beta 仅存在于回收站，拆分时应分配新账号并迁移 deleted_matches
        m_beta = storage.insert_match(conn, {
            "player_name": "BetaOnlyTrash", "account_id": t1, "ended_at": "2026-12-27 20:10:00", "mode": "pubs",
        })
        storage.soft_delete_match(conn, m_beta)
        storage.answer_name(conn, "BetaOnlyTrash", account_id=None, source_id=t1)
        beta_row = storage.get_deleted_match(conn, m_beta)
    checks["R2-P1-2：同名多号全进回收站不吞并未归属记录、删号隔离生效、回收站副名可拆独立账号"] = (
        unowned_after_list is None
        and unowned_after_del is not None and unowned_after_del not in (t1, t2)
        and beta_row is not None and beta_row["account_id"] is not None and beta_row["account_id"] != t1
    )

    # R2-P1-3: 云备份快照 rp_delta 为空/不同以及无名未归属局复活时，仍同步撤销对应校准抵扣
    p_m2 = storage.DB_PATH.parent / "recycle_merge_rp_diff_main.db"
    p_s2 = storage.DB_PATH.parent / "recycle_merge_rp_diff_src.db"
    _reset_db(p_m2)
    _reset_db(p_s2)
    with closing(storage.connect(p_m2)) as conn:
        a_m2 = game_accounts.allocate_account_id(conn, confirmed=1)
        m_diff = storage.insert_match(conn, {
            "started_at": "2026-12-27 21:02:00", "ended_at": "2026-12-27 21:10:00",
            "player_name": "DiffP", "account_id": a_m2, "mode": "ranked", "rp_delta": None,
        })
        m_anon = storage.insert_match(conn, {
            "started_at": "2026-12-27 21:12:00", "ended_at": "2026-12-27 21:20:00",
            "player_name": None, "account_id": None, "mode": "ranked", "rp_delta": -38,
        })
        storage.sync_names(conn)
        storage.backup_db(conn, p_s2)
        storage.update_match(conn, m_diff, {"rp_delta": 50})
        storage.update_match(conn, m_anon, {"rp_delta": 0})
        storage.update_match(conn, m_anon, {"rp_delta": 25})
        storage.delete_match(conn, m_diff, keep_calibration=True)
        storage.delete_match(conn, m_anon, keep_calibration=True)
        conn.execute("ATTACH DATABASE ? AS src", (str(p_s2),))
        try:
            mp2 = cloud_backup._merge_names(conn)
            cnt2 = cloud_backup._merge_tables(conn, mp2)
            conn.commit()
        finally:
            conn.execute("DETACH DATABASE src")
        rem_offsets = list(conn.execute("SELECT * FROM calibration_offsets"))
    checks["R2-P1-3：云备份复活 rp_delta 为空或改过以及无名未归属局时，同步清空对应校准抵扣"] = (
        cnt2["matches"] == 2 and not rem_offsets
    )


def main():
    path = storage.DB_PATH.parent / "match_recycle.db"
    _reset_db(path)
    panel_app.app.config.update(DB=path, TESTING=True)
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]

    with closing(storage.connect(path)) as conn:
        m1 = storage.insert_match(conn, {
            "ended_at": "2026-12-27 21:00:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "map": "残月",
            "legend": "亡灵",
            "placement": 10,
            "kills": 2,
            "assists": 1,
            "knockdowns": 3,
            "damage": 789,
            "survival_time": 468,
            "rp_delta": -15,
            "account_id": 1,
        })
        storage.save_teammates(conn, m1, [{
            "slot": "left",
            "name": "MateOne",
            "player_id": "10001",
            "legend": "探路者",
            "kills": 1,
            "assists": 2,
            "knockdowns": 1,
            "damage": 450,
            "survival_time": 460,
            "revives": 1,
            "respawns": 0,
        }])
        storage.save_readings(conn, m1, "总结页", {"damage": 789}, "2026-12-27 21:00:01")
        storage.save_weapon_holds(conn, m1, [("r301", 10.0, 90.0)])

        m2 = storage.insert_match(conn, {
            "ended_at": "2026-12-27 21:30:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "map": "风暴点",
            "legend": "探路者",
            "placement": 3,
            "kills": 4,
            "assists": 2,
            "knockdowns": 4,
            "damage": 1236,
            "survival_time": 1169,
            "rp_delta": 118,
            "account_id": 1,
        })
        m3 = storage.insert_match(conn, {
            "ended_at": "2026-12-27 22:00:00",
            "player_name": "MainPlayer",
            "mode": "pubs",
            "map": "世界尽头",
            "legend": "恶灵",
            "placement": 1,
            "kills": 7,
            "assists": 1,
            "knockdowns": 8,
            "damage": 2100,
            "survival_time": 1020,
            "account_id": 1,
        })

    checks = {}

    normal = client.get("/matches?range=all").get_data(as_text=True)
    step1_html = normal.partition('id="batch-delete-step1"')[2].partition("</dialog>")[0]
    step2_html = normal.partition('id="batch-delete-step2"')[2].partition("</dialog>")[0]
    checks["正常战绩页含垃圾桶图标、已删除按钮、两步删除弹窗与右键多选标记"] = (
        'id="batch-delete-btn"' in normal
        and 'id="deleted-toggle-btn"' in normal
        and 'id="batch-del-list"' in step1_html
        and 'id="batch-del-next"' in step1_html
        and 'action="/matches/delete-batch"' in step2_html
        and f'data-match-id="{m1}"' in normal
        and f'data-match-id="{m2}"' in normal
        and "batch-del-list" not in step2_html
        and "<ul" not in step2_html
        and 'window.evoAlert({ title: "未选择战绩"' in normal
    )
    checks["战绩行右键按下即选，按快照拖选或取消，松开、失焦和 Esc 结束"] = (
        all(mark in normal for mark in (
            'tr.row[data-match-id]', '"mousedown"', 'dragAnchorIdx', 'dragTargetState',
            'new Set(selected.keys())', '"mousemove"', 'e.buttons & 2', 'document.elementFromPoint',
            '"mouseup"', '"blur"', '"contextmenu"', 'e.key === "Escape"',
            'classList.add("evo-drag-selecting")', 'classList.remove("evo-drag-selecting")',
        ))
        and re.search(r"\.evo-drag-selecting\s*\{[^}]*user-select:\s*none", panel_css()) is not None
    )

    checks["批量删除和恢复都需要面板口令"] = (
        client.post("/matches/delete-batch", data={"match_ids": [str(m1)]}).status_code == 403
        and client.post(f"/matches/{m1}/restore", data={}).status_code == 403
    )

    res = client.post(
        "/matches/delete-batch",
        data={"token": token, "match_ids": [str(m1), str(m2)], "next": "/matches?range=all"},
        follow_redirects=True,
    )
    after_del = res.get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        active_ids = [r["match_id"] for r in storage.all_matches(conn)]
        del_count = storage.count_deleted_matches(conn)
    checks["批量软删除移出正式战绩并进入已删除回收站"] = (
        res.status_code == 200
        and active_ids == [m3]
        and del_count == 2
        and f'id="m{m1}"' not in after_del
        and f'id="m{m2}"' not in after_del
        and f'id="m{m3}"' in after_del
        and "已删除 2 局战绩" in after_del
    )

    deleted_page = client.get(f"/matches?deleted=1&open={m1}").get_data(as_text=True)
    checks["已删除视图展示被删战绩，展开后显示队友和恢复按钮（无详情与修改/分享/垃圾桶）"] = (
        f'id="m{m1}"' in deleted_page
        and f'id="m{m2}"' in deleted_page
        and f'id="m{m3}"' not in deleted_page
        and "MateOne" in deleted_page
        and f'action="/matches/{m1}/restore"' in deleted_page
        and ">恢复</button>" in deleted_page
        and "详情与修改" not in deleted_page
        and "分享这局" not in deleted_page
        and 'id="batch-delete-btn"' not in deleted_page
    )

    restore_res = client.post(
        f"/matches/{m1}/restore",
        data={"token": token, "next": "/matches?deleted=1"},
        follow_redirects=True,
    )
    restored_html = restore_res.get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        restored_row = storage.get_match(conn, m1)
        restored_mates = storage.teammates_of(conn, m1)
        restored_readings = storage.readings_of(conn, m1)
        restored_weapons = storage.weapon_holds_of(conn, m1)
        left_deleted = storage.count_deleted_matches(conn)
    checks["点击恢复后完整还原对局、队友、读数和武器记录并从已删除移除"] = (
        restore_res.status_code == 200
        and restored_row is not None
        and restored_row["damage"] == 789
        and len(restored_mates) == 1 and restored_mates[0]["name"] == "MateOne"
        and len(restored_readings) == 1 and restored_readings[0]["value"] == 789
        and len(restored_weapons) == 1 and restored_weapons[0]["weapon"] == "r301"
        and left_deleted == 1
        and f'id="m{m1}"' not in restored_html
        and f'id="m{m2}"' in restored_html
    )

    # 3 天自动过期清理与截图保护/联动删除
    live_dir = paths.CAPTURES_DIR / "live" / "20261224_120000"
    live_dir.mkdir(parents=True, exist_ok=True)
    shot_keep = live_dir / "keep_recycle.png"
    shot_summary = live_dir / "01_213331.png"
    shot_expire = live_dir / "expire_recycle.png"
    shot_keep.write_bytes(b"png-keep")
    from PIL import Image
    Image.new("RGB", (4, 4), (10, 20, 30)).save(shot_summary, "PNG")
    shot_expire.write_bytes(b"png-expire")
    rel_keep = paths.data_relative(shot_keep)
    rel_summary = paths.data_relative(shot_summary)
    rel_expire = paths.data_relative(shot_expire)

    now = datetime.now()
    within_3d = (now - timedelta(days=2, hours=23)).strftime("%Y-%m-%d %H:%M:%S")
    over_3d = (now - timedelta(days=3, seconds=1)).strftime("%Y-%m-%d %H:%M:%S")

    with closing(storage.connect(path)) as conn:
        m_keep = storage.insert_match(conn, {
            "ended_at": "2026-12-25 10:00:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "evidence_path": rel_keep,
            "account_id": 1,
        })
        m_summary = storage.insert_match(conn, {
            "ended_at": "2026-12-25 11:00:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "evidence_path": rel_summary,
            "account_id": 1,
        })
        m_expire = storage.insert_match(conn, {
            "ended_at": "2026-12-24 10:00:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "evidence_path": rel_expire,
            "account_id": 1,
        })
        storage.soft_delete_match(conn, m_keep, deleted_at=within_3d)
        storage.soft_delete_match(conn, m_summary, deleted_at=within_3d)
        storage.soft_delete_match(conn, m_expire, deleted_at=over_3d)

        # 未过期前，回收站中的截图受保护不被 removable / tidy 误删或转 JPG 断链
        rem_before = {p.resolve() for p in screenshots.removable(conn, [live_dir])}
        keep_protected = shot_keep.resolve() not in rem_before and shot_expire.resolve() not in rem_before
        tidy_res = screenshots.tidy(conn, live_dir)
        tidy_protected = (
            tidy_res.deleted == 0 and tidy_res.converted == 0
            and shot_keep.exists() and shot_summary.exists() and not shot_summary.with_suffix(".jpg").exists()
        )

        # 触发到期清理（默认 3 天）
        with mock.patch.object(screenshots, "keep_all", return_value=False):
            purged = screenshots.purge_expired_deleted_matches(conn, now=now)

        kept_still = storage.get_deleted_match(conn, m_keep) is not None
        expired_gone = storage.get_deleted_match(conn, m_expire) is None

    checks["3 天内已删除战绩及其截图受 tidy 与 removable 保护，超过 3 天自动彻底删除并清掉独占截图"] = (
        keep_protected and tidy_protected and purged == 1 and kept_still and expired_gone
        and shot_keep.exists() and shot_summary.exists() and not shot_expire.exists()
    )

    # 打开 /matches 页面时会自动清理当前已超 3 天的记录
    old_real = (datetime.now() - timedelta(days=4)).strftime("%Y-%m-%d %H:%M:%S")
    with closing(storage.connect(path)) as conn:
        m_auto = storage.insert_match(conn, {"ended_at": "2026-12-20 10:00:00", "player_name": "MainPlayer", "account_id": 1})
        storage.soft_delete_match(conn, m_auto, deleted_at=old_real)
    page_after_auto = client.get("/matches?deleted=1").get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        auto_gone = storage.get_deleted_match(conn, m_auto) is None
    checks["访问战绩页时自动清理已超 3 天的已删除战绩"] = auto_gone and f'id="m{m_auto}"' not in page_after_auto

    # 清理临时截图文件
    shot_keep.unlink(missing_ok=True)
    shot_summary.unlink(missing_ok=True)
    shot_summary.with_suffix(".jpg").unlink(missing_ok=True)
    shot_expire.unlink(missing_ok=True)
    try:
        live_dir.rmdir()
    except OSError:
        pass

    for delta in (0, 18):
        calibration_checks(checks, client, token, delta)
    offset_checks(checks)
    redteam_regression_checks(checks, client, token)
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
