"""战绩页（matches.html）收藏、组合筛选和分页，用临时数据库和 Flask 测试客户端。"""

import itertools
import re
import sqlite3
from contextlib import closing
from html import unescape
from unittest import mock

from fake_game import report

import panel_app
import panel_recordings
import seasons
import storage
from panel_ranges import UNKNOWN_MAP_FILTER
from post_match import QUIT_EARLY_NOTE


def main():
    path = storage.DB_PATH.parent / "favorites.db"
    panel_app.app.config.update(DB=path, TESTING=True)
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]

    def mark(mid, value, **fields):
        return client.post(f"/matches/{mid}/favorite", data={"token": token, "favorite": value, **fields}).status_code

    with closing(storage.connect(path)) as conn:
        game = {"ended_at": "2026-11-01 12:00:00", "legend": "罗芭", "mode": "ranked"}
        first = storage.insert_match(conn, dict(game, needs_review=1))
        for _ in range(20):
            storage.insert_match(conn, dict(game, favorite=1))
        other = storage.insert_match(conn, game)

    url = "/matches?range=all&favorites=1"
    checks = {
        "收藏需要面板口令": client.post(f"/matches/{first}/favorite", data={"favorite": "1"}).status_code == 403,
        "拒绝无效状态和不存在的对局": mark(first, "2") == 400 and mark(99999, "1") == 404,
        "重复收藏不反转": mark(first, "1") == mark(first, "1") == 200,
        "无效的录像操作不影响战绩收藏": (
            mark(first, "0", recording="remove") == 400 and mark(first, "0", recording="bad", video="x") == 400),
    }
    page = client.get(f"{url}&open={first}").get_data(as_text=True)
    review = client.get(url + "&mode=ranked&legend=罗芭&review=1").get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        row = storage.get_match(conn, first)
        checks["收藏不修改待确认状态和识别字段"] = row["favorite"] == row["needs_review"] == 1 and not row["edited"]
        checks["只看收藏的序号和分页一致"] = (
            storage.match_index(conn, other, favorites_only=True) is None
            and "共 21 局 · 当前显示 21–21" in page and f'id="upd-{first}"' in page)
    checks["收藏可叠加待确认、模式和传奇"] = (
        "共 1 局" in review and 'aria-pressed="true"' in review and f'id="m{first}"' in review
        and "没有符合条件" in client.get(url + "&mode=pubs").get_data(as_text=True))
    checks["取消末页唯一收藏后回到上一页"] = (
        mark(first, "0") == 200 and "共 20 局 · 当前显示 1–20" in
        client.get(url + "&page=2", follow_redirects=True).get_data(as_text=True))
    with (mock.patch.object(storage, "update_match", side_effect=sqlite3.OperationalError("database is locked")),
          mock.patch.object(panel_recordings, "favorite_for_match", return_value={}) as touched):
        try:
            mark(other, "0", recording="remove", video="2026-11/x")
        except sqlite3.OperationalError:  # TESTING 时照原样抛出来
            pass
    checks["一起取消时战绩没写进去：录像的保护不动"] = not touched.called
    full = client.get(url).get_data(as_text=True)
    checks["底部提示在 <main> 外面（里面的 fixed 会跟着页面走，看不到）"] = (
        'id="favorite-note"' in full and full.index('id="favorite-note"') > full.index("</main>"))
    checks["取消收藏不删除对局"] = f'id="m{first}"' in client.get("/matches?range=all&review=1").get_data(as_text=True)
    checks.update(combination_checks(client, path))
    checks.update(season_checks(client, path))
    return report(checks)


def combination_checks(client, path):
    """只看收藏叠上地图、计入统计（PR #116）、模式、待确认：局数和自己数的一样。"""
    with closing(storage.connect(path)) as conn:
        storage.delete_all_matches(conn)
        for n, (name, note, mode, review, star) in enumerate(itertools.product(
                ("残月", None), (QUIT_EARLY_NOTE, None), ("ranked", "pubs"), (0, 1), (0, 1))):
            storage.insert_match(conn, {"ended_at": f"2026-11-02 12:{n:02d}:00", "map": name, "review_note": note,
                                        "mode": mode, "needs_review": review, "favorite": star})
        rows = [dict(r) for r in storage.recent_matches(conn, 100)]
        for hour, points in ((11, 100), (13, 900)):  # 两次大厅差 800 分，这期间的局没有 RP：会多一行"校准分数"
            storage.save_lobby(conn, {"read_at": f"2026-11-02 {hour}:00:00", "rank_tier": "钻石", "rank_division": "II",
                                      "rank_progress": points, "score": 14000 + points})
    wrong = []
    for args in itertools.product(("", "&map=残月", f"&map={UNKNOWN_MAP_FILTER}"), ("", "&stats=1"), ("", "&mode=ranked"), ("", "&review=1")):
        want = [r for r in rows if r["favorite"]
                and (not args[0] or (r["map"] == "残月") == (args[0] == "&map=残月"))
                and (not args[1] or not r["review_note"]) and (not args[2] or r["mode"] == "ranked")
                and (not args[3] or r["needs_review"])]
        if f"共 {len(want)} 局" not in client.get("/matches?range=all&favorites=1" + "".join(args)).get_data(as_text=True):
            wrong.append("".join(args))
    plain, starred = (client.get("/matches?range=all" + more).get_data(as_text=True) for more in ("", "&favorites=1"))
    return {"只看收藏时不显示校准行": "校准分数" in plain and "校准分数" not in starred,
            f"只看收藏和地图、计入统计、模式、待确认叠在一起，局数都对（不对的：{wrong}）": not wrong}


def season_checks(client, path):
    """只看收藏、只看待确认：没选赛季时看全部赛季；点"本赛季"只看本赛季，再换别的筛选也不跳回全部。"""
    with closing(storage.connect(path)) as conn:
        storage.delete_all_matches(conn)
        for ended in ("2026-10-20 12:00:00", "2026-11-05 12:00:00"):  # 上赛季一局、本赛季一局
            storage.insert_match(conn, {"ended_at": ended, "mode": "ranked", "legend": "罗芭", "favorite": 1, "needs_review": 1})
    out = {}
    # 测试里平时只有一个赛季（fake_game.TEST_SEASONS），这里换成两个，日期写死，不跟着今天变
    with mock.patch.object(seasons, "SEASONS", [(98, "2026-08-04 19:00:00"), (99, "2026-11-03 19:00:00")]):
        for name, key in (("只看收藏", "favorites"), ("只看待确认", "review")):
            page = client.get(f"/matches?{key}=1").get_data(as_text=True)
            link = re.search(r'<a href="([^"]+)"[^>]*>本赛季</a>', page)
            season = client.get(unescape(link[1])).get_data(as_text=True) if link else ""
            out[f"{name}：默认看全部赛季，点「本赛季」只看本赛季"] = (
                "共 2 局" in page and "共 1 局" in season and '<input type="hidden" name="range" value="season">' in season)
        out["没勾的时候照旧默认看本赛季"] = "共 1 局" in client.get("/matches").get_data(as_text=True)
    return out


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
