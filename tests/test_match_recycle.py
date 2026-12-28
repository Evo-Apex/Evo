"""战绩页右键多选、回收站、恢复与删除前后的校准分数测试。"""

import re
from contextlib import closing
from datetime import datetime, timedelta
from unittest import mock

from _bootstrap import panel_css
from fake_game import report

import calibration
import game_accounts
import panel_app
import paths
import ranks
import screenshots
import storage


def calibration_checks(checks, client, token, delta):
    """两局合计 +103，分别验证大厅刚好对上、原本就有校准差值的情况。"""
    path = storage.DB_PATH.parent / f"recycle_calibration_{delta}.db"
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
    """抵扣与回收站共用事务，按账号清理，旧版 v13 也能补表。"""
    path = storage.DB_PATH.parent / "recycle_offsets.db"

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


def main():
    path = storage.DB_PATH.parent / "match_recycle.db"
    path.unlink(missing_ok=True)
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
    shot_expire = live_dir / "expire_recycle.png"
    shot_keep.write_bytes(b"png-keep")
    shot_expire.write_bytes(b"png-expire")
    rel_keep = paths.data_relative(shot_keep)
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
        m_expire = storage.insert_match(conn, {
            "ended_at": "2026-12-24 10:00:00",
            "player_name": "MainPlayer",
            "mode": "ranked",
            "evidence_path": rel_expire,
            "account_id": 1,
        })
        storage.soft_delete_match(conn, m_keep, deleted_at=within_3d)
        storage.soft_delete_match(conn, m_expire, deleted_at=over_3d)

        # 未过期前，回收站中的截图受保护不被 removable 误删
        rem_before = {p.resolve() for p in screenshots.removable(conn, [live_dir])}
        keep_protected = shot_keep.resolve() not in rem_before and shot_expire.resolve() not in rem_before

        # 触发到期清理（默认 3 天）
        with mock.patch.object(screenshots, "keep_all", return_value=False):
            purged = screenshots.purge_expired_deleted_matches(conn, now=now)

        kept_still = storage.get_deleted_match(conn, m_keep) is not None
        expired_gone = storage.get_deleted_match(conn, m_expire) is None

    checks["3 天内已删除战绩及其截图被保留，超过 3 天自动彻底删除并清掉独占截图"] = (
        keep_protected and purged == 1 and kept_still and expired_gone
        and shot_keep.exists() and not shot_expire.exists()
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
    shot_expire.unlink(missing_ok=True)
    try:
        live_dir.rmdir()
    except OSError:
        pass

    for delta in (0, 18):
        calibration_checks(checks, client, token, delta)
    offset_checks(checks)
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
