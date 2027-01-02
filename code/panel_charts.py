"""总览页、数据页"我的"上的统计：段位卡片、RP 走势、统计数字、传奇和名次分布、队友 / 传奇组合 / 武器 / 传奇表格。
2026-12-10 从 panel_app.py 拆出来。都是纯函数：传进对局行，回页面要的字典，不碰网页请求和数据库（分享卡片也用）。
"""

import json
import math
from datetime import date, datetime, timedelta
from statistics import quantiles

import game_lang
import modes
import ranks
import seasons
import storage
from panel_common import LEGEND_ICONS, signed, time_text
from panel_ranges import custom_dates, day_start, game_day, mode_rows, range_season
from paths import PANEL_DIR
from post_match import COUNTED_KILLS_NOTES, in_stats


# ---------- 总览页的统计 ----------

TIER_BADGE = {"菜鸟": ("R", "rookie"), "青铜": ("B", "bronze"), "白银": ("S", "silver"), "黄金": ("G", "gold"),
              "白金": ("P", "platinum"), "钻石": ("D", "diamond"), "大师": ("M", "master"), "Apex 猎杀者": ("A", "predator")}
try:  # 段位图标的铭牌位置（python code/icons.py 生成）；没有图标的段位（菜鸟）用上面的字母方块
    RANK_PLATES = json.loads((PANEL_DIR / "static" / "ranks" / "ranks.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    RANK_PLATES = {}


CHART_W, CHART_H = 600, 200  # 走势图的坐标范围（网页上会按卡片宽度拉伸）


def rank_score(row):
    """把段位换算成一条连续的分数线（每段的起点见 config/ranks.json），用来画走势图。没有段位数据返回 None。"""
    return ranks.score(row["rank_tier"], row["rank_division"], row["rank_progress"])


def latest_rank(rows, lobby):
    """最近一次读到的段位：经验值页（每局结束后）和大厅读数里更新的那个。时间一样时以大厅为准
    （2026-10-18 用户决定：总分以大厅为准）。返回 (段位, 段, 段内进度, 时间, 来源)，都没有返回 None。"""
    row = next((r for r in reversed(rows) if rank_score(r) is not None), None)
    last = lobby[-1] if lobby else None
    if last is not None and (row is None or (last["read_at"] or "") >= (row["ended_at"] or "")):
        return last["rank_tier"], last["rank_division"], last["rank_progress"], last["read_at"], "大厅"
    if row is not None:
        return row["rank_tier"], row["rank_division"], row["rank_progress"], row["ended_at"], None
    return None


def rank_card(rows, lobby=()):
    """最近一次读到的段位（见 latest_rank）：段位名和段内的排位点数。不显示分母、进度条和"距下一段还差"
    （2026-10-17 用户决定：游戏里每段要多少分不一样，有的还没核实）。"""
    found = latest_rank(rows, lobby)
    if found is None:
        return None
    tier, division, progress, when, source = found
    letter, css = TIER_BADGE.get(tier, ("?", "unknown"))
    whole = not ranks.has_divisions(tier)  # 大师、猎杀者：只写段位名
    return {
        "badge": letter if whole else f"{letter}{len(ranks.DIVISIONS) - ranks.DIVISIONS.index(division)}",
        "icon": f"ranks/{css}.webp" if css in RANK_PLATES else None,
        "plate": RANK_PLATES.get(css),  # 段数写在徽章底部的铭牌上，和游戏里一样
        "division": None if whole else division,
        "tier_class": css,
        "name": ranks.rank_name(tier, division),
        "progress": progress,
        "as_of": time_text(when) + (f" · {source}" if source else ""),
    }


def rp_chart(rows, lobby=(), extra=None):
    """RP 走势图：每局结束后的段位换算成分数，连成折线；范围内的段位分界线画成虚线。
    最后一次大厅读数比最后一局晚、分数又不一样时，接在最后（总分以大厅为准）。有段位的局少于 2 局时返回 None。
    extra：再画一条线 (分数, 名字)，如总览页的猎杀线（predator_line.chart_line）：和段位分界线一样，快到了才画"""
    scored = [r for r in rows if rank_score(r) is not None]
    points = [rank_score(r) for r in scored]
    if len(points) < 2:
        return None
    count = len(points)
    if lobby and lobby[-1]["score"] is not None and (lobby[-1]["read_at"] or "") > (scored[-1]["ended_at"] or "") \
            and lobby[-1]["score"] != points[-1]:
        points.append(lobby[-1]["score"])
    low, high = min(points), max(points)
    bounds = sorted(ranks.boundaries() + ([extra] if extra else []))
    target = next((b for b, _ in bounds if b > points[-1]), None)  # 下一段的起点（已经是最高段时没有）
    if target is not None and target - high <= max(200, high - low):  # 快升段了：把下一段的分数线也画进来；离得远就不画，免得折线被压扁
        high = max(high, target)
    pad = max(20, (high - low) * 0.1)
    low, high = low - pad, high + pad

    def y(score):
        return CHART_H - (score - low) / (high - low) * CHART_H

    lines = [{"y": round(y(b), 1), "top": round(y(b) / CHART_H * 100, 1), "name": name}
             for b, name in bounds if low <= b <= high]
    xs = [i / (len(points) - 1) * CHART_W for i in range(len(points))]
    line = " ".join(f"{x:.1f},{y(s):.1f}" for x, s in zip(xs, points))
    return {
        "w": CHART_W,
        "h": CHART_H,
        "line": line,
        "area": f"0,{CHART_H} {line} {CHART_W},{CHART_H}",
        "lines": lines,
        "end_top": round(y(points[-1]) / CHART_H * 100, 1),
        "count": count,  # 有段位的局数（"N 局前"按局数算；接在最后的大厅读数在最后一局之后，不多算一局）
    }


def group_numbers(rows):
    """一组对局的场均数字（总览页的统计数字、数据页的表格共用）。读不到的项不算进去；一局都没有时写"—"。
    开局就退出、什么数据都没有的局不算（post_match.in_stats，2026-12-02 用户定的）。"""
    rows = [r for r in rows if in_stats(r)]
    # 名次在识别时就按各自的范围查过（双人赛有 30 支小队，见 config/eliminated.json），这里读到了就算，不再按 20 截
    placements = [r["placement"] for r in rows if r["placement"] is not None]
    # 击杀来自经验值页的局（没有总结页，也没读到对局中右上角），击杀是"计分次数"（可能比实际少），不算进场均击杀
    kills = [r["kills"] for r in rows if r["kills"] is not None
             and not any(n in (r["review_note"] or "") for n in COUNTED_KILLS_NOTES)]
    damages = [r["damage"] for r in rows if r["damage"] is not None]
    rps = [r["rp_delta"] for r in rows if r["rp_delta"] is not None]  # 只有排位局有

    def avg(values, fmt):
        return fmt.format(sum(values) / len(values)) if values else "—"

    def rate(hit):
        return f"{sum(1 for p in placements if hit(p)) / len(placements):.0%}" if placements else "—"

    avg_rp = round(sum(rps) / len(rps)) if rps else None
    total_rp = sum(rps) if rps else None
    return {
        "games": len(rows),
        "wins": sum(1 for p in placements if p == 1),
        "avg_place": avg(placements, "{:.1f}"),
        "avg_kills": avg(kills, "{:.1f}"),
        "avg_damage": avg(damages, "{:,.0f}"),
        "top10": rate(lambda p: p <= 10),
        "top5": rate(lambda p: p <= 5),
        "win_rate": rate(lambda p: p == 1),
        "avg_rp": "—" if avg_rp is None else signed(avg_rp),
        "rp_class": "none" if avg_rp is None else ("good" if avg_rp >= 0 else "bad"),
        "rp_total": "—" if total_rp is None else signed(total_rp),
        "rp_total_class": "none" if total_rp is None else ("good" if total_rp >= 0 else "bad"),
        "samples": {"placement": len(placements), "kills": len(kills), "damage": len(damages), "rp": len(rps)},
    }


def stat_cards(rows):
    n = group_numbers(rows)
    return [
        {"label": "场均名次", "value": n["avg_place"]},
        {"label": "场均击杀", "value": n["avg_kills"]},
        {"label": "场均伤害", "value": n["avg_damage"]},
        {"label": "前五率", "value": n["top5"]},
        {"label": "胜率", "value": n["win_rate"]},  # 原来用红色标出来，2026-11-19 用户要求不再标红，和别的几格一样
        {"label": "统计局数", "value": str(n["games"])},
    ]


KD_MODES = (modes.RANKED, modes.PUBS, modes.WILDCARD, modes.CUSTOM)  # 保留的按模式 KD 汇总口径（个人页现在只算当前模式）
SERIES_W, SERIES_H = CHART_W, CHART_H  # 这两条曲线（伤害、KD）的坐标范围，和 RP 走势同一套，网页上按卡片宽度拉伸


def kd_rows(rows):
    """能拿来算 KD 的局（2026-12-07）：读到了击杀、不是"计分次数"那种、**而且名次读得出来**。

    名次读不出来的局排除掉——不然"不知道有没有吃鸡"会被当成阵亡算进分母（原则 4：读不到的不硬算）。
    按 ended_at 排序（KD 曲线是累计值，顺序会影响形状）。
    """
    picked = [r for r in rows
              if in_stats(r) and r["kills"] is not None and r["placement"] is not None
              and not any(n in (r["review_note"] or "") for n in COUNTED_KILLS_NOTES)]
    return sorted(picked, key=lambda r: r["ended_at"] or "")  # 稳定排序：同一时刻保持进来的顺序


def _kd_numbers(rows):
    """这一组对局的 KD（2026-12-07）。storage 没有 deaths 列，也不加列：
    照 code/squad_card.py 的做法，用「局数 − 冠军局数」当阵亡数（吃鸡那一局没死），
    KD = 击杀总和 / 阵亡数，阵亡 0 时按击杀数算（不给无穷大），封顶 99，保留两位小数。

    分子分母都只从 kd_rows() 里出——和 mode_kd 的曲线共用同一份清单，两处不会对不上。
    """
    picked = kd_rows(rows)
    total = sum(r["kills"] for r in picked)
    wins = sum(1 for r in picked if r["placement"] == 1)
    deaths = len(picked) - wins
    valid_games = len([r for r in rows if in_stats(r)])
    if not picked:
        return {"kd": "—", "kills": "—", "deaths": "—", "games": valid_games}
    value = min(99.0, total / deaths if deaths else float(total))
    return {"kd": f"{value:.2f}", "kills": str(total), "deaths": str(deaths), "games": valid_games}


def _series_ticks(low, high, most=3, decimal=False):
    """曲线 y 轴刻度（最多 most 个，落在 [low, high] 内）。decimal=True 时允许 0.1 / 0.2 / 0.5 等小数步长，
    避免 KD 窄幅波动（如 1.80～2.05）被整数步长吞掉变成空刻度。"""
    span = high - low
    if span <= 0:
        return []
    if not decimal:
        step = nice_step(span, most)
        while True:
            start, stop = math.ceil(low / step), math.floor(high / step)
            if stop - start + 1 <= most:
                return [k * step for k in range(start, stop + 1)]
            step = step * 5 // 2 if str(step)[0] == "2" else step * 2
    raw = span / most
    exp = math.floor(math.log10(raw))
    while True:
        base = 10 ** exp
        for factor in (1, 2, 5):
            step = factor * base
            if step < raw - 1e-12:
                continue
            start = math.ceil(low / step - 1e-9)
            stop = math.floor(high / step + 1e-9)
            if stop - start + 1 <= most:
                digits = max(0, -exp)
                return [round(k * step, digits) + 0.0 for k in range(start, stop + 1)]
        exp += 1


MAX_LINE_DOTS = 32  # 折线数据点超过这个数时，只画等距抽样后的 Dot，避免密集得看不清


def _line_chart(points, fmt=None, decimal=False):
    """把 [(时间, 值)] 画成一条无缺失点的折线（现有 KD/伤害曲线用）。"""
    points = [(when, value) for when, value in points if value is not None]
    if not points:
        return None
    points.sort(key=lambda p: p[0])
    values = [v for _, v in points]
    low, high = min(values), max(values)
    if high == low:  # 一条平的线：上下各留一点，否则算出来除以 0
        low, high = low - 1, high + 1
    pad = (high - low) * 0.08
    low, high = low - pad, high + pad

    def x(i):
        return SERIES_W / 2 if len(values) == 1 else i / (len(values) - 1) * SERIES_W

    def y(v):
        return SERIES_H - (v - low) / (high - low) * SERIES_H

    label = fmt or (lambda n: f"{n:g}")
    ticks = _series_ticks(low, high, 3, decimal=decimal)
    coords = [(x(i), y(v)) for i, v in enumerate(values)]
    line = " ".join(f"{px:.1f},{py:.1f}" for px, py in coords)
    area = f"0,{SERIES_H} {line} {SERIES_W},{SERIES_H}"
    dots = [{"left": round(px / SERIES_W * 100, 2), "top": round(py / SERIES_H * 100, 2), "value": label(v)}
            for (px, py), v in zip(coords, values)]
    # 横轴最多标 5 个局号；点少时全部标出
    tick_idx = list(range(len(values))) if len(values) <= 5 else sorted({i * (len(values) - 1) // 4 for i in range(5)})
    n = len(values)
    dot_indexes = list(range(n)) if n <= MAX_LINE_DOTS else sorted(
        {i * (n - 1) // (MAX_LINE_DOTS - 1) for i in range(MAX_LINE_DOTS)})
    return {
        "w": SERIES_W,
        "h": SERIES_H,
        "n": len(values),
        "line": line,
        "lines": [line],
        "area": area,
        "areas": [area],
        "end": {"left": round(coords[-1][0] / SERIES_W * 100, 2), "top": round(coords[-1][1] / SERIES_H * 100, 2)},
        "last": label(values[-1]),
        "y_ticks": [{"top": round(y(v) / SERIES_H * 100, 2), "label": f"{v:g}"} for v in ticks],
        "x_ticks": [{"left": round(coords[i][0] / SERIES_W * 100, 2), "label": str(i + 1)} for i in tick_idx],
        "points": [[round(px / SERIES_W * 100, 2), round(py / SERIES_H * 100, 2), label(v), when]
                   for (px, py), v, (when, _) in zip(coords, values, points)],
        "dots": dots,
        "dot_indexes": dot_indexes,
    }


def _series(rows, key, fmt=None, decimal=False):
    """一条曲线：按 ended_at 升序取 key 这一列（读不到的局跳过），照 curve_chart 那套算坐标。"""
    return _line_chart([(r["ended_at"] or "", r[key]) for r in rows if r[key] is not None], fmt, decimal)


def _kd_curve(rows):
    """累计 KD 曲线：每局把击杀加到分子、冠军以外的局加到分母；和 _kd_numbers 用同一批 kd_rows。"""
    ordered = kd_rows(rows)
    running_kills = running_deaths = 0
    points = []
    for r in ordered:
        running_kills += r["kills"]
        if r["placement"] != 1:
            running_deaths += 1
        raw = running_kills / running_deaths if running_deaths else running_kills
        points.append({"ended_at": r["ended_at"], "kd": round(min(99.0, raw), 2)})
    return _series(points, "kd", fmt=lambda n: f"{n:.2f}", decimal=True)


def mode_kd(rows):
    """按全部 / 排位 / 匹配 / 外卡 / 自定义各算一份 KD、伤害和曲线（保留用于口径校验；个人页用 combat_summary 只算当前模式）。"""
    valid = [r for r in rows if in_stats(r)]
    out = {}
    for key in ("all",) + KD_MODES:
        picked = valid if key == "all" else mode_rows(valid, key)
        numbers = _kd_numbers(picked)
        kd_curve = _kd_curve(picked)  # 累计击杀 / 累计阵亡（和 _kd_numbers 同一个口径）
        damages = [r["damage"] for r in picked if r["damage"] is not None]
        out[key] = {
            "name": "全部" if key == "all" else modes.LABELS[key],
            "numbers": numbers,
            # 场均伤害在这里算好、带千分位（模板里算会打出 986.6666666666666）
            "avg_damage": f"{sum(damages) / len(damages):,.0f}" if damages else "—",
            "damage": _series(picked, "damage"),
            "kd": kd_curve,
        }
    return out


def rp_sum(rows):
    values = [r["rp_delta"] for r in rows if r["rp_delta"] is not None]
    return {"text": signed(sum(values)), "good": sum(values) >= 0} if values else {"text": "—", "good": None}


def legend_bars(rows, top=3):
    """传奇表现：用得最多的几个传奇，每个一条横条，按名次分段上色。没有传奇数据返回 None。开局就退出的局不算（in_stats）。"""
    groups = {}
    for r in rows:
        if r["legend"] and in_stats(r):
            groups.setdefault(r["legend"], []).append(r)
    if not groups:
        return None
    ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    items = ordered[:top]
    rest = [r for _, rs in ordered[top:] for r in rs]
    if rest:
        items.append(("其他", rest))
    widest = max(len(rs) for _, rs in items)

    bars = []
    for name, rs in items:
        damages = [r["damage"] for r in rs if r["damage"] is not None]
        bars.append({
            "name": name,
            "icon": LEGEND_ICONS.get(name),
            "games": len(rs),
            "avg_damage": f"{sum(damages) / len(damages):,.0f}" if damages else None,
            "segments": [(css, n / widest * 100) for css, n, _ in placement_buckets(rs) if n],
            "other": name == "其他",
        })
    return bars


# 名次分段：横条的颜色、图例上写的、读出来的（"冠军 2 局，第 2–3 名 5 局……"）
PLACE_BUCKETS = (("p1", "冠军", "冠军"), ("p2", "第 2–3", "第 2–3 名"), ("p3", "第 4–10", "第 4–10 名"), ("p4", "其余", "其余"))


def placement_buckets(rows):
    """按名次分段数局数：[(颜色, 局数, 读出来的说明)]，顺序同 PLACE_BUCKETS。没读到名次的算"其余"。"""
    places = [r["placement"] for r in rows]
    counts = (sum(1 for p in places if p == 1),
              sum(1 for p in places if p is not None and 2 <= p <= 3),
              sum(1 for p in places if p is not None and 4 <= p <= 10),
              sum(1 for p in places if p is None or p > 10))
    return [(css, n, spoken) for (css, _, spoken), n in zip(PLACE_BUCKETS, counts)]


# ---------- 数据页的统计 ----------

MIN_MATE_GAMES = 2  # 常一起玩的队友：一起打过这么多局才列出（排位单排时只遇到一次的路人不列）
MATE_NAME_GAMES = 5  # 队友显示的名字：看最近这么多局里用得最多的


def _merge_mate_row(old, new):
    """同一个人在同一局读成两张卡片时只留一份，缺的字段用另一份补齐。"""
    out = dict(old)
    for key in ("name", "player_id", "legend", "kills", "assists", "knockdowns", "damage",
                "survival_time", "revives", "respawns"):
        if out.get(key) in (None, "") and new.get(key) not in (None, ""):
            out[key] = new[key]
    return out


def _kd_value(kills, games, wins):
    """和总览页同一个 KD 口径，返回数值；没有样本返回 None。"""
    if not games:
        return None
    deaths = games - wins
    return min(99.0, kills / deaths if deaths else float(kills))


def _kd_ratio(kills, games, wins):
    """和总览页同一个 KD 口径：阵亡 = 局数 − 冠军局数；全是冠军时按击杀数算，封顶 99，两位小数。"""
    value = _kd_value(kills, games, wins)
    return "—" if value is None else f"{value:.2f}"


def _higher_side(you, mate, digits):
    """比较同一行里你和队友的数值：返回 you / mate，显示精度下打平返回 None。"""
    if you is None or mate is None:
        return None
    you, mate = round(you, digits), round(mate, digits)
    if you == mate:
        return None
    return "you" if you > mate else "mate"


def teammate_id_distance(a, b):
    """两个玩家 ID 的差异位数：同长度按每一位是否不同，长度不同按编辑距离（插入、删除、替换都算一位）。"""
    a, b = str(a or ""), str(b or "")
    if a == b:
        return 0
    if len(a) == len(b):
        return sum(ca != cb for ca, cb in zip(a, b))
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


MIN_AUTO_MERGE_ID_LEN = 6  # 短于 6 位的 ID 不参与自动合并 避免 OCR 截断或手填短号误并无关队友


def _id_contains(a, b):
    """一个 ID 是否是另一个的子串；一样的 ID 或较短一方不足 6 位不算（避免短截断误并）。"""
    a, b = str(a or "").strip(), str(b or "").strip()
    if not a or not b or a == b:
        return False
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return len(short) >= MIN_AUTO_MERGE_ID_LEN and short in long


def _auto_merge_ids(a, b):
    """同昵称下的两个 ID 能否自动合并：双方至少 6 位且满足包含或差异位数 ≤3。"""
    a, b = str(a or "").strip(), str(b or "").strip()
    if not a or not b or a == b or min(len(a), len(b)) < MIN_AUTO_MERGE_ID_LEN:
        return False
    return _id_contains(a, b) or teammate_id_distance(a, b) <= 3


def _share_text(you, other, games):
    total = you + other
    return {
        "games": games,
        "you": you,
        "mates": other,
        "value": round(you / total * 100, 1) if total else None,
        "text": f"{you / total:.0%}" if total else "—",
        "mate_value": round(other / total * 100, 1) if total else None,
        "mate_text": f"{other / total:.0%}" if total else "—",
    }


def _teammate_id_plan(mates, decisions):
    """算出队友 ID 的分组、最终 ID 和同名近似候选。

    规则：同一个昵称下，ID 有包含关系或差异位数 ≤3 自动合并；用户点过“不是同一人”的不再合并；
    最终 ID 取历史游玩局数（不同 match_id）最多的那个。返回：
    canonical_of：旧 ID → 最终 ID；records：最终 ID → 概况；name_choice：昵称 → 无 ID 行归属的最终 ID。
    """
    rows = [dict(m) for m in mates]
    for row in rows:
        row["_pid"] = str(row.get("player_id") or "").strip()
        row["_name_key"] = storage.name_key(row.get("name") or "")
    ids = sorted({row["_pid"] for row in rows if row["_pid"]})
    parent = {pid: pid for pid in ids}
    group_members = {pid: {pid} for pid in ids}

    def find(pid):
        while parent[pid] != pid:
            parent[pid] = parent[parent[pid]]
            pid = parent[pid]
        return pid

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if any(
            ((x, y) if x <= y else (y, x)) in separate
            for x in group_members[ra] for y in group_members[rb]
        ):
            return
        if len(group_members[ra]) < len(group_members[rb]):
            ra, rb = rb, ra
        parent[rb] = ra
        group_members[ra] |= group_members[rb]
        group_members.pop(rb, None)

    decisions = decisions or {}
    separate = set()
    merged_pairs = []
    for (a, b), same in decisions.items():
        a, b = str(a), str(b)
        if not a or not b or a == b:
            continue
        pair = (a, b) if a <= b else (b, a)
        if same:
            merged_pairs.append(pair)
        else:
            separate.add(pair)
    # 人工合并同样遵守拆开记录 防经第三者传递桥接吞掉已确认不是同一人的决定
    for a, b in sorted(merged_pairs):
        if a in parent and b in parent:
            union(a, b)

    id_games = {pid: set() for pid in ids}
    id_damage = {pid: [] for pid in ids}
    names_by_id = {pid: set() for pid in ids}
    for row in rows:
        pid = row["_pid"]
        if not pid:
            continue
        if row.get("match_id") is not None:
            id_games[pid].add(row["match_id"])
        if row.get("damage") is not None:
            id_damage[pid].append(row["damage"])
        if row["_name_key"]:
            names_by_id[pid].add(row["_name_key"])

    ids_by_name = {}
    for pid, names in names_by_id.items():
        for name in names:
            ids_by_name.setdefault(name, set()).add(pid)

    for name in sorted(ids_by_name):
        ordered = sorted(ids_by_name[name])
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                pair = (a, b) if a <= b else (b, a)
                if pair in separate:
                    continue
                if _auto_merge_ids(a, b):
                    union(a, b)

    canonical_of = {}
    records = {}
    for members in group_members.values():
        canonical = max(members, key=lambda pid: (len(id_games[pid]), len(pid), pid))
        for pid in members:
            canonical_of[pid] = canonical
        all_games = set()
        for pid in members:
            all_games |= id_games[pid]
        damages = [value for pid in members for value in id_damage[pid]]
        records[canonical] = {
            "player_id": canonical,
            "ids": sorted(members, key=lambda pid: (-len(id_games[pid]), -len(pid), pid)),
            "games": len(all_games),
            "avg_damage": f"{sum(damages) / len(damages):,.0f}" if damages else "—",
        }

    name_choice = {}
    for name, group_ids in ids_by_name.items():
        candidates = {canonical_of[pid] for pid in group_ids}
        name_choice[name] = max(candidates, key=lambda pid: (records[pid]["games"], len(pid), pid))

    seen_pairs = set()
    for name in sorted(ids_by_name):
        group_ids = sorted({canonical_of[pid] for pid in ids_by_name[name]})
        if len(group_ids) < 2:
            continue
        for i, a in enumerate(group_ids):
            for b in group_ids[i + 1:]:
                pair = (a, b) if a <= b else (b, a)
                if pair in seen_pairs:
                    continue
                if any(((x, y) if x <= y else (y, x)) in separate
                       for x in records[a]["ids"] for y in records[b]["ids"]):
                    continue
                seen_pairs.add(pair)
                records[a].setdefault("similar", []).append({
                    "player_id": b,
                    "ids": list(records[b]["ids"]),
                    "games": records[b]["games"],
                    "avg_damage": records[b]["avg_damage"],
                })
                records[b].setdefault("similar", []).append({
                    "player_id": a,
                    "ids": list(records[a]["ids"]),
                    "games": records[a]["games"],
                    "avg_damage": records[a]["avg_damage"],
                })
    return canonical_of, records, name_choice


def teammate_table(rows, mates, decisions=None):
    """常一起玩的队友：每人一行，按一起打的局数从多到少。名次、RP 是自己这几局的。
    rows：要统计的局；mates：队友表的行，按对局时间从早到晚（多了不要紧，不在 rows 里的局不算）。
    认人：同昵称下 ID 有包含关系或差异位数 ≤3 自动合并；用户确认过的合并/拆开决定通过
    decisions 传入；最终 ID 取历史游玩局数最多的那个。没有 ID 的行按名字找用过这个名字的 ID，
    找不到就按名字算一个人。显示的名字：最近 MATE_NAME_GAMES 局里用得最多的。

    还保留队友自己的伤害/击杀，算“和你一起时你的占比”；每行带 damage_best / kd_best 标记较高的一方。"""
    all_mates = [dict(m) for m in mates]
    canonical_of, id_records, name_choice = _teammate_id_plan(all_mates, decisions)
    games = {r["match_id"]: r for r in rows}
    people = {}
    in_range_ids = set()
    for m in all_mates:
        if m["match_id"] not in games:
            continue
        pid = m["_pid"] if "_pid" in m else str(m.get("player_id") or "").strip()
        name_key = m["_name_key"] if "_name_key" in m else storage.name_key(m.get("name") or "")
        if pid:
            key = canonical_of.get(pid, pid)
            in_range_ids.add(key)
        elif name_key:
            key = name_choice.get(name_key) or "名字 " + name_key
        else:
            continue
        person = people.setdefault(key, {"games": {}, "mate_rows": {}, "names": [], "player_id": None})
        mid = m["match_id"]
        person["games"][mid] = games[mid]  # 同一局读出两次（两张卡片读成同一个人）只算一次
        previous = person["mate_rows"].get(mid)
        person["mate_rows"][mid] = dict(m) if previous is None else _merge_mate_row(previous, dict(m))
        if m.get("name"):
            person["names"].append(m["name"])
        if pid:
            person["player_id"] = key

    listed = []
    for key, person in people.items():
        if len(person["games"]) < MIN_MATE_GAMES:
            continue
        together = sorted(person["games"].values(), key=lambda r: (r["ended_at"] or "", r["match_id"]))
        names = {}  # 名字 → (次数, 最后一次的先后)
        for order, name in enumerate(person["names"][-MATE_NAME_GAMES:]):
            names[name] = (names.get(name, (0, 0))[0] + 1, order)
        steps, total = [], 0  # RP 走势：一局局加起来。只算读到了 RP 的排位局，读不到的跳过（不当 0）
        for r in together:
            if r["rp_delta"] is not None:
                total += r["rp_delta"]
                steps.append({"total": total, "delta": r["rp_delta"], "when": time_text(r["ended_at"])})
        own_damage = mate_damage = 0
        damage_games = 0
        own_kills = mate_kills = 0
        kill_games = 0
        own_kd_kills = mate_kd_kills = 0
        kd_games = kd_wins = 0
        for r in together:
            m = person["mate_rows"].get(r["match_id"], {})
            if r["damage"] is not None and m.get("damage") is not None:
                own_damage += r["damage"]
                mate_damage += m["damage"]
                damage_games += 1
            counted = any(n in (r["review_note"] or "") for n in COUNTED_KILLS_NOTES)
            if not counted and r["kills"] is not None and m.get("kills") is not None:
                own_kills += r["kills"]
                mate_kills += m["kills"]
                kill_games += 1
                if r["placement"] is not None:
                    own_kd_kills += r["kills"]
                    mate_kd_kills += m["kills"]
                    kd_games += 1
                    if r["placement"] == 1:
                        kd_wins += 1
        you_damage_value = own_damage / damage_games if damage_games else None
        mate_damage_value = mate_damage / damage_games if damage_games else None
        you_kd_value = _kd_value(own_kd_kills, kd_games, kd_wins)
        mate_kd_value = _kd_value(mate_kd_kills, kd_games, kd_wins)
        info = id_records.get(key)
        id_info = {field: info[field] for field in ("player_id", "ids", "games", "avg_damage")} if info else None
        listed.append({
            "key": key,
            "name": max(names, key=names.get) if names else "（没读到名字）",
            "player_id": person["player_id"],
            "id_info": id_info,
            # 只提示当前筛选范围内也出现过的候选 ID 避免跨赛季或跨模式幽灵问号
            "merge_candidates": [
                c for c in info.get("similar", []) if c["player_id"] in in_range_ids
            ] if info and person["player_id"] else [],
            "last": time_text(together[-1]["ended_at"]),
            "order": together[-1]["ended_at"] or "",
            "match_ids": [r["match_id"] for r in together],
            "rp_steps": steps,
            "rp_sum": total if steps else None,
            "rp_total": signed(total) if steps else "—",
            "rp_total_class": "none" if not steps else ("good" if total >= 0 else "bad"),
            "avg_damage_you": f"{you_damage_value:,.0f}" if you_damage_value is not None else "—",
            "avg_damage_mate": f"{mate_damage_value:,.0f}" if mate_damage_value is not None else "—",
            "kd_you": _kd_ratio(own_kd_kills, kd_games, kd_wins),
            "kd_mate": _kd_ratio(mate_kd_kills, kd_games, kd_wins),
            "damage_best": _higher_side(you_damage_value, mate_damage_value, 0),
            "kd_best": _higher_side(you_kd_value, mate_kd_value, 2),
            "you_damage_share": _share_text(own_damage, mate_damage, damage_games),
            "you_kill_share": _share_text(own_kills, mate_kills, kill_games),
            **group_numbers(together),
        })
    listed.sort(key=lambda p: (p["games"], p["order"]), reverse=True)
    add_sparks(listed)
    return listed


def teammate_merge_questions(listed):
    """把队友行上的同名近似候选整理成弹窗里的成对问题；同一对只出现一次。"""
    by_id = {m["player_id"]: m for m in listed if m.get("player_id")}
    out, seen = [], set()
    for m in listed:
        a = m.get("player_id")
        info_a = m.get("id_info")
        if not a or not info_a:
            continue
        for candidate in m.get("merge_candidates") or []:
            b = candidate["player_id"]
            pair = (a, b) if a <= b else (b, a)
            if pair in seen:
                continue
            seen.add(pair)
            other = by_id.get(b)
            info_b = other.get("id_info") if other else None
            if not info_b:
                info_b = {"player_id": b, "ids": list(candidate.get("ids") or [b]),
                          "games": candidate["games"], "avg_damage": candidate["avg_damage"]}
            info1, info2 = (info_a, info_b) if a == pair[0] else (info_b, info_a)
            out.append({"key": f"{pair[0]}|{pair[1]}", "id1": pair[0], "id2": pair[1],
                        "info1": info1, "info2": info2})
    out.sort(key=lambda q: (-max(q["info1"]["games"], q["info2"]["games"]), q["id1"], q["id2"]))
    return out


MIN_CURVE_GAMES = 5  # 和队友的 RP 走势：一起打满这么多局排位（读到了 RP 的）才画线（2026-11-01 用户定的）
CURVE_LINES = 5  # 完整表格页的大图最多画几个人（一人一种颜色，只有 5 种：style.css 的 --series-0…4）
SPARK_W, SPARK_H = 88, 28  # 每行后面的小曲线（像素，不拉伸）
CURVE_W, CURVE_H = 600, 240  # 大图的坐标范围（网页上按卡片宽度拉伸）


def add_sparks(listed):
    """常一起玩的队友每行后面的小曲线（2026-11-01 用户要的"和每个队友的上分趋势"）：累计 RP，从 0 开始，
    一起打满 MIN_CURVE_GAMES 局排位才画（不够的只写累计，没有线）。每条线上下左右都各自占满，只看起伏
    （所有行用同一个比例时差不多都是平的）；画出 0 那条线，涨了多少写在旁边，几个人之间比高低看大图。
    slot：大图里的颜色（curve_chart 填上；不在大图里的是 None）。"""
    pad = 4  # 上下、左右留出线和终点圆点的位置
    for m in listed:
        m["spark"], m["slot"] = None, None
        if len(m["rp_steps"]) < MIN_CURVE_GAMES:
            continue
        totals = [0] + [s["total"] for s in m["rp_steps"]]
        high, span = max(totals), (max(totals) - min(totals)) or 1

        def y(v):
            return round(pad + (high - v) / span * (SPARK_H - 2 * pad), 1)

        xs = [round(pad + i / (len(totals) - 1) * (SPARK_W - 2 * pad), 1) for i in range(len(totals))]
        m["spark"] = {"w": SPARK_W, "h": SPARK_H, "zero": y(0), "end": (xs[-1], y(totals[-1])),
                      "line": " ".join(f"{x},{y(v)}" for x, v in zip(xs, totals))}


def nice_step(span, most):
    """坐标轴刻度的间隔：1、2、5、10、20、50、100……里刻度不超过 most 个的最小的那个。"""
    step = 1
    while span / step > most:
        step = step * 5 // 2 if str(step)[0] == "2" else step * 2  # 1 → 2 → 5 → 10 → 20 → 50…
    return step


def curve_slots(keys, stable):
    """大图里每个人的颜色（第几种）：跟着人走，不跟着排第几——换了范围，同一个人还是同一种颜色。
    stable：所有对局里有走势的队友（按一起打的局数排）；排在前 CURVE_LINES 的人固定用自己那一种，其余的人用剩下的。"""
    fixed = {k: i for i, k in enumerate(stable[:CURVE_LINES])}
    slots = {k: fixed[k] for k in keys if k in fixed}
    free = [i for i in range(CURVE_LINES) if i not in slots.values()]
    return [slots[k] if k in slots else free.pop(0) for k in keys]


CURVE_MISSED_GAMES = 3  # 自己连续这么多局没和这个队友一起，折线断开
CURVE_OVERLAP_GAP = 2.4  # 多条折线完全重合时，相邻两条线在 SVG 里错开的距离


def _curve_score_at(run, pos):
    """一条连续折线在横轴 pos 处的 RP 分数（点之间线性插值）。"""
    for (i0, score0, _), (i1, score1, _) in zip(run, run[1:]):
        if i0 <= pos <= i1:
            if pos == i0:
                return float(score0)
            if pos == i1:
                return float(score1)
            return score0 + (score1 - score0) * (pos - i0) / (i1 - i0)
    return None


def curve_chart(listed, rows, stable):
    """全部好友页上面的大图：横轴是自己游玩的排位局（只算读到段位分数的局），纵轴是 RP 分数；
    每条彩色折线只在和他一起玩的那些局上有节点，中间隔了 CURVE_MISSED_GAMES 局没一起玩就断开。
    图中的横虚线是段位分界线；不再画「你的平均」，只显示每个人的累计 RP 图例。
    多条线在相邻区间里完全重合时，自动向两侧错开成相邻的双线/多线，不改变点位和悬浮数据。
    rows：这个范围里的所有对局；stable：见 curve_slots。没有可画的队友返回 None。
    表里这几个人那一行的小曲线也换成同一种颜色（m["slot"]）。"""
    scored = sorted((r for r in rows if rank_score(r) is not None),
                    key=lambda r: (r["ended_at"] or "", r["match_id"] or 0))
    if len(scored) < 2:
        return None
    own_index = {r["match_id"]: i for i, r in enumerate(scored)}
    own_scores = [rank_score(r) for r in scored]
    candidates = []
    for m in listed:
        if not m.get("spark"):
            continue
        ids = set(m.get("match_ids") or ())
        points = [(own_index[r["match_id"]], rank_score(r), r) for r in scored if r["match_id"] in ids]
        if len(points) >= 2:
            candidates.append((m, points))
    shown = candidates[:CURVE_LINES]
    if not shown:
        return None

    low, high = min(own_scores), max(own_scores)
    bounds = ranks.boundaries()
    if not any(low <= b <= high for b, _ in bounds):
        below = max((b for b, _ in bounds if b <= low), default=None)
        above = min((b for b, _ in bounds if b >= high), default=None)
        if below is not None:
            low = min(low, below)
        if above is not None:
            high = max(high, above)
    pad = max(20, (high - low) * 0.08)
    low, high = low - pad, high + pad

    n = len(scored)

    def x(i):
        return i / (n - 1) * CURVE_W

    def y(v):
        return CURVE_H - (v - low) / (high - low) * CURVE_H

    def top(v):
        return round(y(v) / CURVE_H * 100, 2)

    step = nice_step(high - low, 4)
    y_ticks = [{"top": top(v), "label": f"{v:,.0f}"}
               for v in range(math.ceil(low / step) * step, math.floor(high / step) * step + 1, step)]
    x_step = nice_step(n, 6)
    x_ticks = [{"left": round((i - 1) / (n - 1) * 100, 2), "label": i}
               for i in range(x_step, n + 1, x_step)]
    rank_lines = [{"y": round(y(b), 1), "top": top(b), "name": name}
                  for b, name in bounds if low <= b <= high]

    raw = []
    for (m, points), slot in zip(shown, curve_slots([m["key"] for m, _ in shown], stable)):
        m["slot"] = slot
        points = sorted(points, key=lambda p: p[0])
        runs, run = [], []
        for point in points:
            if run and point[0] - run[-1][0] - 1 >= CURVE_MISSED_GAMES:
                runs.append(run)
                run = []
            run.append(point)
        if run:
            runs.append(run)
        raw.append({"m": m, "points": points, "runs": runs, "slot": slot})

    # 先按所有点把横轴切成最小线段；同一段里两条线的起终点分数都相同，就判定为完全重合。
    breakpoints = sorted({point[0] for item in raw for point in item["points"]})
    interval_offsets = [{} for _ in raw]
    for x0, x1 in zip(breakpoints, breakpoints[1:]):
        groups = {}
        for series_index, item in enumerate(raw):
            for run in item["runs"]:
                if len(run) < 2 or run[0][0] > x0 or run[-1][0] < x1:
                    continue
                score0, score1 = _curve_score_at(run, x0), _curve_score_at(run, x1)
                if score0 is None or score1 is None:
                    continue
                groups.setdefault((round(score0, 6), round(score1, 6)), []).append(series_index)
        for members in groups.values():
            if len(members) < 2:
                continue
            members.sort(key=lambda index: raw[index]["slot"])
            spread = (len(members) - 1) / 2
            for order, series_index in enumerate(members):
                interval_offsets[series_index][(x0, x1)] = (order - spread) * CURVE_OVERLAP_GAP

    def display_segments(item, series_index):
        """把同一条线按重合区间切成若干段：重合部分上下错开，其他部分保持原坐标。"""
        out = []
        offsets = interval_offsets[series_index]
        for run in item["runs"]:
            if len(run) < 2:
                continue
            lo, hi = run[0][0], run[-1][0]
            bps = [point for point in breakpoints if lo <= point <= hi]
            pieces = []
            for a, b in zip(bps, bps[1:]):
                offset = offsets.get((a, b), 0.0)
                if pieces and pieces[-1]["b"] == a and abs(pieces[-1]["offset"] - offset) < 1e-9:
                    pieces[-1]["b"] = b
                else:
                    pieces.append({"a": a, "b": b, "offset": offset})
            pts = []
            for piece in pieces:
                # 保留这一段里原折线自己的拐点 并串联同段错位折线与钳制视口纵坐标
                positions = [piece["a"], *(i for i, _, _ in run if piece["a"] < i < piece["b"]), piece["b"]]
                for pos in positions:
                    score = _curve_score_at(run, pos)
                    py = max(1.0, min(CURVE_H - 1.0, y(score) + piece["offset"]))
                    point = f"{x(pos):.1f},{py:.1f}"
                    if not pts or pts[-1] != point:
                        pts.append(point)
            if pts:
                out.append(" ".join(pts))
        return out

    series = []
    for series_index, item in enumerate(raw):
        m = item["m"]
        points = item["points"]
        runs = item["runs"]
        lines, dots = [], []
        for run in runs:
            if len(run) >= 2:
                lines.append(" ".join(f"{x(i):.1f},{y(score):.1f}" for i, score, _ in run))
            else:
                i, score, _ = run[0]
                dots.append({"left": round(x(i) / CURVE_W * 100, 2), "top": top(score)})
        last_i, last_score, _ = points[-1]
        last_dot = {"left": round(x(last_i) / CURVE_W * 100, 2), "top": top(last_score)}
        if not dots or dots[-1] != last_dot:
            dots.append(last_dot)
        series.append({
            "name": m["name"], "slot": item["slot"], "games": len(points),
            "total": m["rp_total"], "total_class": m["rp_total_class"],
            "segments": lines,
            "draw_segments": display_segments(item, series_index),
            "dots": dots,
            # 页面脚本用：自己第 i0 局（从 0 开始）、位置、RP 分数、时间
            "points": [[i, top(score), f"{score:,}", time_text(row["ended_at"])] for i, score, row in points],
        })

    return {
        "w": CURVE_W,
        "h": CURVE_H,
        "n": n,
        "series": series,
        "y_ticks": y_ticks,
        "rank_lines": rank_lines,
        "x_ticks": x_ticks,
    }


MIN_COMBO_GAMES = 2  # 传奇组合：出现过这么多局才列出


def combo_table(rows, mates):
    """传奇组合（2026-10-22 用户要求）：全队用的传奇（自己 + 队友，不管谁用的哪个）每种一行，按局数从多到少，
    出现过 MIN_COMBO_GAMES 局以上才列。只算全队传奇都认出的局（队友的传奇 0.3.0 起才在对局中认）；
    同一局里有两个一样的传奇（认错了，游戏里不会这样）也不算。选取率 = 这个组合的局数 ÷ 全队传奇都认出的局数。
    返回 (列表, 全队传奇都认出的局)。"""
    mate_legends = {}
    for m in mates:
        mate_legends.setdefault(m["match_id"], []).append(m["legend"])
    known, groups = [], {}
    for r in rows:
        squad = [r["legend"], *mate_legends.get(r["match_id"], [])]
        if len(squad) < 2 or not all(squad) or len(set(squad)) < len(squad):
            continue
        known.append(r)
        groups.setdefault(tuple(sorted(squad)), []).append(r)
    table = []
    for combo, rs in groups.items():
        if len(rs) < MIN_COMBO_GAMES:
            continue
        places = [r["placement"] for r in rs if r["placement"] is not None]
        table.append({
            "legends": [{"name": name, "icon": LEGEND_ICONS.get(name)} for name in combo],
            "pick_rate": f"{len(rs) / len(known):.0%}",
            "order": (-len(rs), sum(places) / len(places) if places else math.inf),  # 局数多的在前，一样多时场均名次好的在前
            **group_numbers(rs),
        })
    table.sort(key=lambda c: c["order"])
    return table, known


WEAPONS = game_lang.load("weapons.json")  # 武器名单、"只算第一次拿到武器多少秒以后"（见 weapons.py）


def duration_text(seconds):
    """拿在手上的时间：如"2 小时 5 分"、"12 分 30 秒"、"40 秒"。"""
    s = int(round(seconds))
    if s >= 3600:
        return f"{s // 3600} 小时 {s % 3600 // 60} 分"
    if s >= 60:
        return f"{s // 60} 分 {s % 60} 秒"
    return f"{s} 秒"


def weapon_table(rows, holds):
    """最常用武器（2026-10-24 用户决定）：每把武器拿在手上多久，按时间从多到少；局数 = 拿过它的局。
    只算每一局第一次拿到武器 count_after_seconds 秒以后的（不算落地后随手捡的；页面上不写这条规则，用户决定）。
    rows：要统计的局；holds：weapon_holds 表的行（多了不要紧）。返回 (列表, 合计)；这个范围里没记下武器返回 ([], None)。"""
    match_ids = {r["match_id"] for r in rows}
    after = WEAPONS["count_after_seconds"]
    seconds, played = storage.weapon_totals(holds, after, match_ids)
    pickups = storage.weapon_pickups(holds, after, match_ids)
    total = sum(seconds.values())
    if not total:
        return [], None
    top = max(seconds.values())
    table = [{
        "name": WEAPONS["weapons"].get(key, {}).get("zh", key),
        "time": duration_text(s),
        "share": "<1%" if s / total < 0.005 else f"{s / total:.0%}",
        "bar": round(s / top * 100, 1),  # 横条长短：和拿得最久的那把比
        "games": len(played[key]),
        "pickups": pickups.get(key, 0),
    } for key, s in sorted(seconds.items(), key=lambda kv: -kv[1])]
    return table, {"time": duration_text(total), "games": len(set().union(*played.values())),
                   "pickups": sum(pickups.values())}


def _performance_samples(rows):
    """每个指标独立排除缺失值，击杀沿用传奇统计的口径。"""
    return {
        "damage": [r["damage"] for r in rows if r["damage"] is not None],
        "kills": [r["kills"] for r in rows if r["kills"] is not None
                  and not any(n in (r["review_note"] or "") for n in COUNTED_KILLS_NOTES)],
        "time": [r["survival_time"] for r in rows if r["survival_time"] is not None],
    }


def _performance_cell(rows):
    samples = _performance_samples(rows)
    samples["rp"] = [r["rp_delta"] for r in rows if r["rp_delta"] is not None]
    places = [r["placement"] for r in rows if r["placement"] is not None]
    samples["win"] = [100 * (p == 1) for p in places]
    samples["top5"] = [100 * (p <= 5) for p in places]
    cell = {key: {"value": sum(v) / len(v), "n": len(v)} for key, v in samples.items() if v}
    picked = kd_rows(rows)
    if picked:
        kd = _kd_value(sum(r["kills"] for r in picked), len(picked), sum(r["placement"] == 1 for r in picked))
        cell["kd"] = {"value": kd, "n": len(picked)}
    return cell


def _performance_boxes(rows):
    boxes = {}
    for key, values in _performance_samples(rows).items():
        if not values:
            continue
        # 在第 0 到 n-1 个样本之间线性插值。单局时各分位点重合。
        q1, median, q3 = quantiles(values, n=4, method="inclusive") if len(values) > 1 else values * 3
        boxes[key] = {"n": len(values), "low": min(values), "q1": q1, "median": median, "q3": q3,
                      "high": max(values), "mean": sum(values) / len(values)}
    return boxes


def performance_data(rows):
    """个人统计的表现分析。矩阵要求传奇和地图都已知，箱线图只要求所选维度已知。"""
    legends, maps, pairs = {}, {}, {}
    for row in rows:
        if not in_stats(row):
            continue
        legend, location = row["legend"], row["map"]
        if legend:
            legends.setdefault(legend, []).append(row)
        if location:
            maps.setdefault(location, []).append(row)
        if legend and location:
            pairs.setdefault((legend, location), []).append(row)

    def groups(data):
        return [{"name": name, "boxes": _performance_boxes(group)}
                for name, group in sorted(data.items(), key=lambda item: (-len(item[1]), item[0]))]

    columns = groups(maps)
    lines = groups(legends)
    for line in lines:
        line["icon"] = LEGEND_ICONS.get(line["name"])
        line["cells"] = []
        for col in columns:
            group = pairs.get((line["name"], col["name"]))
            line["cells"].append(_performance_cell(group) if group else {})
    return {"legends": lines, "maps": columns}


def legend_table(rows):
    """传奇表现（详细版）：用过的每个传奇一行，按局数从多到少；名次分布的横条按这个传奇自己的局数算比例。
    返回 (列表, 没认出传奇的局数)。"""
    groups = {}
    for r in rows:
        if r["legend"]:
            groups.setdefault(r["legend"], []).append(r)
    table = []
    for name, rs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        numbers = group_numbers(rs)
        per_knock = damage_per_knockdown(rs)
        numbers["samples"] = dict(numbers["samples"], knockdowns=per_knock["games"])
        numbers["damage_per_knockdown"] = per_knock["text"]
        table.append({"name": name, "icon": LEGEND_ICONS.get(name), **numbers})
    return table, sum(1 for r in rows if not r["legend"])


# ---------- 数据页第二批：效率、生存、纪录、时段、队友占比 ----------

TIME_HOURS = tuple(range(24))
HOUR_AXIS_HOURS = (0, 3, 6, 9, 12, 15, 18, 21, 23)


def _mmss_or_dash(seconds):
    return "—" if seconds is None else storage.mmss(int(round(seconds))).replace("-", "—")


def damage_per_knockdown(rows):
    """每次击倒平均伤害：只在伤害和击倒都读到、击倒大于 0 的局里，用合计伤害 ÷ 合计击倒。
    这样不会被某一局一个高伤害除以 1 次击倒拉得很高；返回数字、显示文字和样本数。"""
    picked = [r for r in rows if in_stats(r) and r["damage"] is not None and r["knockdowns"] not in (None, 0)]
    if not picked:
        return {"value": None, "text": "—", "games": 0, "damage": 0, "knockdowns": 0}
    damage = sum(r["damage"] for r in picked)
    knockdowns = sum(r["knockdowns"] for r in picked)
    value = damage / knockdowns
    return {"value": value, "text": f"{value:,.1f}", "games": len(picked), "damage": damage, "knockdowns": knockdowns}


def damage_per_knockdown_series(rows):
    """每局每次击倒平均伤害的变化曲线：只画读到伤害和击倒、击倒 > 0 的局，按 ended_at 排序。"""
    points = []
    for r in rows:
        if not in_stats(r) or r["damage"] is None or r["knockdowns"] in (None, 0):
            continue
        points.append((r["ended_at"] or "", r["damage"] / r["knockdowns"]))
    return _line_chart(points, fmt=lambda n: f"{n:,.1f}", decimal=True)


def combat_summary(rows):
    """个人统计页「总览」一张卡要的全部数字和三条曲线（已按当前模式筛过）。"""
    valid = [r for r in rows if in_stats(r)]
    knock = damage_per_knockdown(valid)
    return {
        "games": len(valid),
        "numbers": group_numbers(valid),
        "kd": _kd_numbers(valid),
        "knockdown_damage": knock,
        "charts": {
            "kd": _kd_curve(valid),
            "damage": _series(valid, "damage"),
            "knockdown_damage": damage_per_knockdown_series(valid),
        },
    }


CAL_DAYS = 365  # 游玩局数日历热力图固定展示一年（365 天，按周排列正好 53 列）
CAL_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
CAL_WEEKDAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def _sunday_index(day):
    """date.weekday() 是周一到周日 0–6；转成周日到周六的 0–6。"""
    return (day.weekday() + 1) % 7


def play_calendar(rows, range_key, today=None):
    """游玩局数日历热力图：固定显示一年（53 周，周日到周六），按当前筛选范围填色。
    range_key 是 panel_ranges 的范围键；today 只给测试用。
    返回每周 7 个格子：state = void（一年窗口外，不画）/ out（筛选时间外，灰色斜线）/
    empty（筛选范围内没玩，0 局）/ played（有局，level 1–4 按当天局数深浅）。"""
    today = today or day_start(datetime.now()).date()
    days = []
    for r in rows:
        if not in_stats(r):
            continue
        try:
            day = game_day(r["ended_at"])
        except (TypeError, ValueError):
            day = None
        if day:
            days.append(day)
    counts = {}
    for day in days:
        counts[day] = counts.get(day, 0) + 1

    start = end = anchor = None
    picked = custom_dates(range_key)
    if picked:
        start, raw_end = picked
        end = min(raw_end, today)  # 自选日期可能写到今天之后，只画到今天
        anchor = end
    elif range_key == "today":
        start = end = anchor = today
    elif range_key in ("season", "last"):
        number = range_season(range_key)
        if number is not None:
            begin, finish = seasons.bounds(number)
            start = date.fromisoformat(begin[:10])
            end = min(date.fromisoformat(finish[:10]), today) if finish else today
            anchor = end
    elif range_key == "30":
        if days:
            start, end = min(days), max(days)
            anchor = end
    else:  # 全部（或不认识的键）：整段都算在筛选范围内
        end = anchor = today
    if anchor is None:
        if not days:
            return None
        anchor = max(days)

    display_end = anchor
    display_start = display_end - timedelta(days=CAL_DAYS - 1)  # 365 天；首尾同星期
    grid_start = display_start - timedelta(days=_sunday_index(display_start))
    top = 0
    weeks = []
    month_labels = []
    last_month = None
    for w in range(53):
        week = []
        for wd in range(7):
            day = grid_start + timedelta(days=w * 7 + wd)
            if day < display_start or day > display_end:
                games, state = None, "void"
            elif start is not None and not (start <= day <= end):
                games, state = None, "out"
            else:
                games = counts.get(day, 0)
                state = "played" if games else "empty"
                top = max(top, games)
            week.append({"date": day.isoformat(), "games": games, "level": 0, "state": state, "title": ""})
        weeks.append(week)
        first = next((c for c in week if c["state"] != "void"), None)
        if first and int(first["date"][5:7]) != last_month:
            last_month = int(first["date"][5:7])
            label = {"col": w, "label": CAL_MONTHS[last_month - 1]}
            # 一年窗口从 12 月底开始时，首个月和次年 1 月只隔一周；两个标签会叠在一起。
            # 前一个月的可见周数不足 3 周时，用后一个标签顶替它，保证月份之间留得开。
            if month_labels and w - month_labels[-1]["col"] < 3:
                month_labels[-1] = label
            else:
                month_labels.append(label)

    total = 0
    for week in weeks:
        for cell in week:
            if cell["state"] == "played":
                cell["level"] = min(4, max(1, math.ceil(cell["games"] / top * 4)))
                total += cell["games"]
                cell["title"] = f"{cell['date']}：{cell['games']} 局"
            elif cell["state"] == "empty":
                cell["title"] = f"{cell['date']}：0 局"
            elif cell["state"] == "out":
                cell["title"] = f"{cell['date']}：不在筛选范围"
    return {
        "weeks": weeks,
        "months": month_labels,
        "weekdays": list(CAL_WEEKDAYS),
        "start": display_start.isoformat(),
        "end": display_end.isoformat(),
        "span": f"{display_start:%Y/%m/%d} – {display_end:%Y/%m/%d}",
        "total": total,
        "max": top,
        "aria": f"游玩局数日历热力图，{display_start:%Y-%m-%d} 到 {display_end:%Y-%m-%d}，共 {total} 局，最多一天 {top} 局",
    }


def _record_sub(row):
    place = "-".join(value for value in (row["legend"], row["map"]) if value)
    when = row["ended_at"][:10] if row["ended_at"] else ""
    return " ".join(value for value in (place, when) if value)


def personal_records(rows):
    """个人纪录（当前统计范围、当前模式）：每个纪录给值和那一局的信息；同值取最近的一局。
    击杀纪录排除“计分次数”那种局（同 group_numbers）。"""
    valid = [r for r in rows if in_stats(r)]
    specs = (
        ("damage", "最高伤害", lambda r: r["damage"], lambda v: f"{v:,}", valid),
        ("kills", "最多击杀", lambda r: r["kills"], lambda v: str(v),
         [r for r in valid if not any(n in (r["review_note"] or "") for n in COUNTED_KILLS_NOTES)]),
        ("assists", "最多助攻", lambda r: r["assists"], lambda v: str(v), valid),
        ("knockdowns", "最多击倒", lambda r: r["knockdowns"], lambda v: str(v), valid),
        ("survival_time", "最长生存", lambda r: r["survival_time"], lambda v: _mmss_or_dash(v), valid),
        ("rp_delta", "最高单局 RP", lambda r: r["rp_delta"], signed, valid),
    )
    out = []
    for key, label, value_of, fmt, pool in specs:
        best = None
        for row in sorted(pool, key=lambda r: (r["ended_at"] or "", r["match_id"] or 0)):
            value = value_of(row)
            if value is not None and (best is None or value >= value_of(best)):
                best = row
        value = value_of(best) if best is not None else None
        out.append({
            "key": key,
            "label": label,
            "value": fmt(value) if value is not None else "—",
            "sub": _record_sub(best) if best is not None else "当前范围没有这项数据",
        })
    return out


def _hour_x(hour):
    return hour / 23 * SERIES_W


def _hour_axis_ticks():
    return [{"left": round(_hour_x(h) / SERIES_W * 100, 2), "label": f"{h:02d}"} for h in HOUR_AXIS_HOURS]


def _hourly_decimal_ticks(low, high, most=3):
    """小时 KD 图用的小数刻度：优先找能给出 2–3 个刻度的 1/2/5 步长，避免只剩一个刻度。"""
    span = high - low
    if span <= 0:
        return []
    exp = math.floor(math.log10(span))
    for power in range(exp, exp - 3, -1):
        for factor in (1, 2, 5):
            step = factor * 10 ** power
            start = math.ceil(low / step - 1e-9)
            stop = math.floor(high / step + 1e-9)
            digits = max(0, -power)
            ticks = [round(k * step, digits) + 0.0 for k in range(start, stop + 1)]
            if 2 <= len(ticks) <= most:
                return ticks
    return _series_ticks(low, high, most, decimal=True)


def _hourly_line_chart(points, key, fmt, decimal=False):
    """固定 0–23 点横轴的折线图；某小时没有数据时断线，不把缺口连成 0。"""
    values = [(p["hour"], p[key]) for p in points if p[key] is not None]
    if not values:
        return None
    nums = [v for _, v in values]
    low, high = min(nums), max(nums)
    if high == low:
        low, high = low - 1, high + 1
    pad = (high - low) * 0.08
    low, high = low - pad, high + pad

    def y(v):
        return SERIES_H - (v - low) / (high - low) * SERIES_H

    ticks = _hourly_decimal_ticks(low, high, 3) if decimal else _series_ticks(low, high, 3, decimal=False)
    segments, current, dots = [], [], []
    for point in points:
        value = point[key]
        if value is None:
            if current:
                segments.append(current)
                current = []
            continue
        px, py = _hour_x(point["hour"]), y(value)
        current.append((px, py))
        dots.append({"left": round(px / SERIES_W * 100, 2), "top": round(py / SERIES_H * 100, 2),
                     "hour": point["hour"], "value": fmt(value)})
    if current:
        segments.append(current)
    lines, areas = [], []
    for seg in segments:
        if len(seg) < 2:
            continue
        lines.append(" ".join(f"{x:.1f},{y0:.1f}" for x, y0 in seg))
        areas.append(f"{seg[0][0]:.1f},{SERIES_H} "
                     + " ".join(f"{x:.1f},{y0:.1f}" for x, y0 in seg)
                     + f" {seg[-1][0]:.1f},{SERIES_H}")
    return {
        "w": SERIES_W, "h": SERIES_H, "n": len(values), "lines": lines, "areas": areas, "dots": dots,
        "y_ticks": [{"top": round(y(v) / SERIES_H * 100, 2), "label": f"{v:g}"} for v in ticks],
        "last": fmt(values[-1][1]),
    }


def _hourly_bar_chart(points):
    """固定 0–23 点横轴的柱状图；空小时留在轴上但没有柱子，局数用真实 0。"""
    games = [p["games"] for p in points]
    top = max(games, default=0)
    if not top:
        return None
    ticks = list(range(top + 1)) if top <= 3 else [0, round(top / 2), top]
    slot = SERIES_W / 24
    width = slot * 0.62

    def y(value):
        return SERIES_H - value / top * SERIES_H

    bars = []
    for point in points:
        if not point["games"]:
            continue
        left = slot * (point["hour"] + 0.19)
        y0 = y(point["games"])
        bars.append({"x": round(left, 1), "y": round(y0, 1), "w": round(width, 1),
                     "h": round(SERIES_H - y0, 1), "hour": point["hour"], "value": point["games"]})
    return {
        "w": SERIES_W, "h": SERIES_H, "bars": bars, "n": sum(games), "max": top,
        "y_ticks": [{"top": round(y(v) / SERIES_H * 100, 2), "label": f"{v:g}"} for v in ticks],
    }


def time_of_day_stats(rows):
    """按对局结束时间的小时分 24 个节点，输出 KD/场均伤害折线和局数柱状图。
    横轴固定 00–23（本机时区）；没有对局的小时 KD/伤害为空、局数为 0，避免把缺口误画成 0。"""
    buckets = {hour: [] for hour in TIME_HOURS}
    for r in rows:
        if not in_stats(r) or not r["ended_at"]:
            continue
        try:
            hour = datetime.strptime(r["ended_at"], "%Y-%m-%d %H:%M:%S").hour
        except (TypeError, ValueError):
            continue
        buckets[hour].append(r)
    points = []
    for hour in TIME_HOURS:
        rs = buckets[hour]
        if not rs:
            points.append({"hour": hour, "games": 0, "kd": None, "damage": None, "rp": None,
                           "kd_text": "—", "damage_text": "—", "rp_text": "—"})
            continue
        kd_text = _kd_numbers(rs)["kd"]
        try:
            kd = float(kd_text)
        except (TypeError, ValueError):
            kd = None
        damages = [r["damage"] for r in rs if r["damage"] is not None]
        damage = sum(damages) / len(damages) if damages else None
        rps = [r["rp_delta"] for r in rs if r["rp_delta"] is not None]
        rp = sum(rps) if rps else None
        rp_text = "—" if rp is None else (signed(rp) if rp else "0")
        points.append({
            "hour": hour, "games": len(rs), "kd": kd, "damage": damage, "rp": rp,
            "kd_text": f"{kd:.2f}" if kd is not None else "—",
            "damage_text": f"{damage:,.0f}" if damage is not None else "—",
            "rp_text": rp_text,
        })
    return {
        "hours": points,
        "charts": {
            "kd": _hourly_line_chart(points, "kd", lambda v: f"{v:.2f}", decimal=True),
            "damage": _hourly_line_chart(points, "damage", lambda v: f"{v:,.0f}"),
            "games": _hourly_bar_chart(points),
            "rp": _hourly_line_chart(points, "rp", lambda v: "0" if not v else signed(int(round(v)))),
        },
        "x_ticks": _hour_axis_ticks(),
        "total_games": sum(p["games"] for p in points),
    }


def _distinct_match_mates(mates, wanted):
    """每局按 ID（没有 ID 时按名字）去重，防止同一张队友卡片读两次把占比算重。"""
    out = {}
    for m in mates:
        if m["match_id"] not in wanted:
            continue
        key = m["player_id"] or (storage.name_key(m["name"]) if m["name"] else None)
        if not key:
            continue
        per = out.setdefault(m["match_id"], {})
        old = per.get(key)
        per[key] = dict(m) if old is None else _merge_mate_row(old, dict(m))
    return out


def teammate_shares(rows, mates):
    """你与队友的伤害/击杀占比。只算自己和至少一名队友同时读到这一项的局；按去重后的队友卡片合计。
    返回 damage / kills 各一份，没样本时 games=0、text 为 —。"""
    games = {r["match_id"]: r for r in rows if in_stats(r)}
    grouped = _distinct_match_mates(mates, games)
    damage_you = damage_mates = damage_games = 0
    kill_you = kill_mates = kill_games = 0
    for mid, people in grouped.items():
        row = games[mid]
        mate_damage = [m["damage"] for m in people.values() if m["damage"] is not None]
        if row["damage"] is not None and mate_damage:
            damage_you += row["damage"]
            damage_mates += sum(mate_damage)
            damage_games += 1
        counted = any(n in (row["review_note"] or "") for n in COUNTED_KILLS_NOTES)
        mate_kills = [m["kills"] for m in people.values() if m["kills"] is not None]
        if not counted and row["kills"] is not None and mate_kills:
            kill_you += row["kills"]
            kill_mates += sum(mate_kills)
            kill_games += 1
    damage = _share_text(damage_you, damage_mates, damage_games)
    kills = _share_text(kill_you, kill_mates, kill_games)
    return {"damage": damage, "kills": kills}


def _mate_share_score(mate):
    """组队摘要里判断最 Carry / 躺赢的比例：你的伤害占比和击杀占比的平均（有哪项算哪项）。"""
    values = []
    for key in ("you_damage_share", "you_kill_share"):
        share = mate.get(key) or {}
        if share.get("value") is not None:
            values.append(share["value"])
    return sum(values) / len(values) if values else None


def teammate_highlights(mates):
    """数据页组队统计的五项队友摘要：
    最常一起打（局数最多）、上分最多 / 掉分最多（和该队友一起的排位 RP 合计最大 / 最小的正负项）、
    最 Carry / 躺赢（和你一起时你的伤害占比、击杀占比取平均，最低 / 最高）。
    mates 是 teammate_table 的结果，都已满足 MIN_MATE_GAMES；某一项没有样本时返回 None。"""
    eligible = [m for m in mates if m["games"] >= MIN_MATE_GAMES]
    most = max(eligible, key=lambda m: (m["games"], m["order"] or "")) if eligible else None
    rp = [(m, m["rp_sum"]) for m in eligible if m["rp_sum"] is not None]
    gain_pool = [(m, value) for m, value in rp if value > 0]
    loss_pool = [(m, value) for m, value in rp if value < 0]
    gain = max(gain_pool, key=lambda item: item[1])[0] if gain_pool else None
    loss = min(loss_pool, key=lambda item: item[1])[0] if loss_pool else None
    shares = [(m, _mate_share_score(m)) for m in eligible]
    shares = [(m, value) for m, value in shares if value is not None]
    carry = min(shares, key=lambda item: item[1])[0] if shares else None
    carried = max(shares, key=lambda item: item[1])[0] if shares else None
    return {"most": most, "gain": gain, "loss": loss, "carry": carry, "carried": carried}
