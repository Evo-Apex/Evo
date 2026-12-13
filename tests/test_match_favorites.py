"""战绩页（matches.html）收藏、组合筛选和分页，用临时数据库和 Flask 测试客户端。"""

from contextlib import closing

from fake_game import report

import panel_app
import storage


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
    checks["取消收藏不删除对局"] = f'id="m{first}"' in client.get("/matches?range=all&review=1").get_data(as_text=True)
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
