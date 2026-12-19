"""总览页"RP 走势"标题旁边的「今日运势」（2026-12-10 用户要的小玩意儿）：点开抽一签，图个乐，不是预测。

- 同一天、同一个账号抽到的永远一样（按"今日"那一天 + 账号的识别名算，和"今日 RP"一样从早上 5 点算起），点几次都不变，第二天换一签
- 不联网、不读战绩：只看日期和账号名
- 签：运势（大吉 / 中吉 / 小吉 / 吉 / 末吉 / 凶，好签多）、一句签文、宜、忌、幸运传奇
"""

import hashlib

# (运势, 权重, 签文)。凶签少一点，抽到了也别太丧
LEVELS = (
    ("大吉", 10, "手感在线，今天的圈都向着你"),
    ("中吉", 18, "稳中有升，打满一局就是赚"),
    ("小吉", 22, "小有收获，别贪最后一个包"),
    ("吉", 24, "平平稳稳，跟紧队友不掉分"),
    ("末吉", 16, "开局慢热，越打越顺"),
    ("凶", 10, "今天适合练枪，排位点到为止"),
)

GOOD = ("冲分", "跟队友一起跳", "跳热门", "打第三方", "进圈卡位", "单排练手", "换个传奇试试", "舔满包再走",
        "先进圈", "开局多搜物资", "多打几把匹配热身", "听脚步")
BAD = ("落地刚枪", "追残血追到圈外", "赌最后一个圈", "一个人冲", "边缘苟分", "上头连排", "空投下跳", "无脑架点",
       "不带电池", "残局对枪")


def _pick(seed, salt, items, weights=None):
    """用 seed + salt 稳定地挑一个（不用 Python 的 hash()：每次启动都不一样）。"""
    n = int.from_bytes(hashlib.sha256(f"{seed}|{salt}".encode("utf-8")).digest()[:8], "big")
    if weights is None:
        return items[n % len(items)]
    n %= sum(weights)
    for item, w in zip(items, weights):
        if n < w:
            return item
        n -= w
    return items[-1]


def draw(day, who="", legends=()):
    """今天的签。day：哪一天（date，"今日"从早上 5 点算起）；who：账号的识别名（不分账号时空着）；
    legends：可选的幸运传奇 [(名字, 图标)]，空的时候不给幸运传奇。"""
    seed = f"{day:%Y-%m-%d}|{who}"
    level, _, line = _pick(seed, "level", LEVELS, [w for _, w, _ in LEVELS])
    good = _pick(seed, "good", GOOD)
    bad = _pick(seed, "bad", tuple(b for b in BAD if b != good))
    legend = _pick(seed, "legend", tuple(legends)) if legends else None
    return {
        "day": f"{day:%Y-%m-%d}",
        "level": level,
        "tone": "good" if level in ("大吉", "中吉") else ("bad" if level == "凶" else "mid"),
        "line": line,
        "good": good,
        "bad": bad,
        "legend": legend[0] if legend else None,
        "legend_icon": legend[1] if legend else None,
    }
