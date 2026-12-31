"""总览页选"今天"时的日评（daily_review.py、overview.html，2026-12-10 用户要的诙谐一句话，档位是用户定的）。
不用截图，不联网。

- 按今天的 RP 合计：掉分超过 200"我们之间出了一个叛徒"、掉分 51–200"卡了"、掉分 50 以内"老了"、上分 201–299"断了"、上分 300 往上"👇👆"，0 和 1–200 各一句；边界上的数各归哪一档
- 读不到 RP 的局不算（None 不当 0）；今天全是没有 RP 的局（没打排位）、还没打，各有一句
- 依据：今天 RP、几局、最好名次

运行：python tests/test_daily_review.py
"""

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import daily_review  # noqa: E402


def game(rp, place=None):
    return {"rp_delta": rp, "placement": place}


def line(*rps):
    return daily_review.review([game(rp) for rp in rps])["line"]


def checks():
    out = {}
    got = {total: line(total) for total in (-201, -200, -51, -50, -1, 0, 1, 200, 201, 299, 300)}
    out[f"按今天 RP 合计挑：{got}"] = got == {
        -201: "我们之间出了一个叛徒", -200: "卡了", -51: "卡了", -50: "老了", -1: "老了", 0: "白打", 1: "小赚",
        200: "小赚", 201: "断了", 299: "断了", 300: "👇👆"}
    out["按几局加起来算（−30 −30 = −60：卡了；+150 +80 = +230：断了；+200 +120：👇👆）"] = (
        line(-30, -30) == "卡了" and line(150, 80) == "断了" and line(200, 120) == "👇👆")
    out["读不到 RP 的局不算，不当 0（−60 和一局读不到：还是卡了）"] = line(-60, None) == "卡了"
    unranked = daily_review.review([game(None, 3), game(None, 12)])
    out[f"今天全是没有 RP 的局：{unranked['line']}，依据里没有 RP"] = (
        unranked["band"] == "unranked" and "RP" not in unranked["basis"] and unranked["basis"] == "2 局 · 最好 #3")
    none = daily_review.review([])
    out["还没打：还没开张，没有依据那一行"] = none["line"] == "还没开张" and none["basis"] is None
    basis = daily_review.review([game(-40, 9), game(-25, 4)])["basis"]
    out[f"依据：RP 合计（负号用 −）、几局、最好名次（{basis}）"] = basis == "RP −65 · 2 局 · 最好 #4"
    out["颜色：上分绿、掉分红、其余正常"] = (
        [daily_review.review([game(n)])["tone"] for n in (300, 50, 0, -10, -100)] == ["good", "good", "mid", "bad", "bad"])
    return out


def main():
    print("日评（按今天 RP 合计的档位、边界、读不到的不算、没打排位、依据）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
