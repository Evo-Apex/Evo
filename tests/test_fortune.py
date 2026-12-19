"""总览页的今日运势（fortune.py、overview.html 的 fortune_pick，2026-12-10 用户要的）。不用截图，不联网。

- 同一天、同一个账号抽到的一样；换一天、换一个账号会变（看 30 天、两个账号）
- 宜和忌不会是同一件事；运势只有那几种，好签多
- 总览页"RP 走势"标题和范围按钮中间有「今日运势」按钮，点开的签里有运势、签文、宜、忌、幸运传奇

运行：python tests/test_fortune.py
"""

from datetime import date, timedelta

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import fortune
import panel_app
import panel_overview
import storage


def checks():
    out = {}
    legends = sorted(panel_overview.LEGEND_ICONS.items()) or [("恶灵", None), ("寻血猎犬", None)]
    day = date(2026, 12, 10)
    a1, a2 = fortune.draw(day, "1|Me", legends), fortune.draw(day, "1|Me", legends)
    out["同一天同一个账号：抽到的完全一样"] = a1 == a2
    days = [fortune.draw(day + timedelta(days=i), "1|Me", legends) for i in range(30)]
    others = [fortune.draw(day + timedelta(days=i), "2|Other", legends) for i in range(30)]
    out["换一天会变：30 天里运势不止一种、宜不止一种"] = (
        len({d["level"] for d in days}) > 1 and len({d["good"] for d in days}) > 1)
    out["换一个账号会变：30 天里至少有一天不一样"] = any(a != b for a, b in zip(days, others))
    every = days + others
    out["宜和忌不是同一件事"] = all(d["good"] != d["bad"] for d in every)
    levels = {name for name, _, _ in fortune.LEVELS}
    out["运势只有那几种，凶签最多占一小半"] = (
        all(d["level"] in levels for d in every) and sum(d["level"] == "凶" for d in every) < len(every) / 2)
    out["幸运传奇从给的名单里挑；名单空着时没有"] = (
        all(d["legend"] in dict(legends) for d in every) and fortune.draw(day, "x")["legend"] is None)

    conn = storage.connect(panel_app.app.config["DB"])
    storage.insert_match(conn, {"ended_at": "2026-12-01 20:00:00", "player_name": "Me", "placement": 3, "mode": "ranked"})
    conn.close()
    page = panel_app.app.test_client().get("/").get_data(as_text=True)
    head = page[page.index("<h2>RP 走势</h2>"):page.index('class="range-bar"')]
    with panel_app.app.test_request_context("/"):
        today = panel_overview.today_fortune(panel_overview.account_view())
        again = panel_overview.today_fortune(panel_overview.account_view())
    out["总览页：「今日运势」在 RP 走势标题和范围按钮中间，签里有运势、签文、宜、忌"] = (
        'class="fortune"' in head and "今日运势" in head and f">{today['level']}<" in head
        and today["line"] in head and f"<dd>{today['good']}</dd>" in head and f"<dd>{today['bad']}</dd>" in head)
    out["总览页再打开一次：还是同一签"] = again == today
    return out


def main():
    print("总览页的今日运势（同一天不变、换天换账号会变、宜忌不冲突、页面上的按钮和签）")
    panel_app.app.config.update(TESTING=True)
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
