"""总览页选"今天"时，"RP 走势"卡片上面的「日评」（2026-12-10 用户要的诙谐一句话，档位和句子是用户定的）。

- 按今天的 RP 合计（和"今日 RP"一样从早上 5 点算起）挑一句：
  掉分超过 200"我们之间出了一个叛徒"、掉分 51–200"卡了"、掉分 50 以内"老了"、上分 201–299"断了"、上分 300 往上"👇👆"、今天没打排位"lets goooooooooooooo~"（这几句是用户写的），
  上分 0–200、还没打用的是和这三句一样短的口语（用户选的）
- 下面一行写依据（今天 RP、几局、最好名次），让玩家知道这句话怎么来的
- 不联网，只看本地战绩。读不到 RP 的局不算（None 不当 0）；开局就退出的局不算（post_match.in_stats）
"""

# (今天 RP 合计至少多少, 档位, 句子, 颜色)，从高到低，第一个够得着的就是
BANDS = (
    (300, "fire", "👇👆", "good"),  # 上分 300 往上（用户定的）
    (201, "hot", "断了", "good"),  # 上分 201–299（用户定的）
    (1, "up", "小赚", "good"),
    (0, "flat", "白打", "mid"),
    (-50, "meh", "老了", "bad"),  # 掉分 50 以内（用户定的）
    (-200, "stuck", "卡了", "bad"),  # 掉分 51–200（用户定的）
    (None, "traitor", "我们之间出了一个叛徒", "bad"),  # 掉分超过 200（用户定的）
)
NO_GAMES = "还没开张"
NO_RANKED = "lets goooooooooooooo~"  # 用户定的


def signed(n):
    return f"+{n}" if n > 0 else (f"−{-n}" if n < 0 else "0")


def review(today_rows):
    """今天的日评。today_rows：今天的局（已经去掉开局就退出的局）。
    返回 {"band", "tone": good / mid / bad, "line": 一句话, "basis": 依据（还没打时 None）}。"""
    if not today_rows:
        return {"band": "none", "tone": "mid", "line": NO_GAMES, "basis": None}
    rps = [r["rp_delta"] for r in today_rows if r["rp_delta"] is not None]
    places = [r["placement"] for r in today_rows if r["placement"] is not None]
    parts = [f"{len(today_rows)} 局"]
    if rps:
        total = sum(rps)
        band, line, tone = next((b, line, t) for floor, b, line, t in BANDS if floor is None or total >= floor)
        parts.insert(0, f"RP {signed(total)}")
    else:
        band, line, tone = "unranked", NO_RANKED, "mid"
    if places:
        parts.append(f"最好 #{min(places)}")
    return {"band": band, "tone": tone, "line": line, "basis": " · ".join(parts)}
