"""数据页：常一起玩的队友、传奇统计、传奇组合（panel_charts.py 的"数据页的统计"、panel/templates/stats.html）。
不用截图，不开浏览器（用 Flask 自带的测试客户端）。

- 左侧「数据」下有个人统计、组队统计、全体玩家、历史赛季四个二级入口；没有对局时显示空白提示
- 两列卡片（2026-10-28）：每张先列 5 行、只放几列，点卡片打开完整的表格（/stats/<part>，范围跟着带过去，
  "← 个人统计 / ← 组队统计"回来）；下面这些表格上的检查都在完整的表格里
- 队友按 ID 认人：改了名也算同一个人，显示用得最多的名字；没有 ID 的行（没有总结页的局）按名字对上 ID；
  同一局读出两次只算一次；只一起打过 1 局的不列；表下只有一句"*将鼠标停在队友名字上可以看到ID"（2026-10-22 用户定的）
- 队友的名次、捍卫者、场均伤害、场均K/D、RP 走势按共同读到的局算；RP 只算排位局，读不到的写"—"不写 0
- 传奇统计列出每个传奇（不是前 3 个 + 其他），按局数从多到少；不显示副文本和表下说明
- 卡片下方"所有对局"参照和总览页的统计数字一样
- 范围（近 30 局 / 全部）、多账号都和总览页一样筛选
- 地图统计和战绩地图筛选对账（panel/templates/_stats_maps.html、panel/templates/matches.html）
- 和队友一起的 RP 走势（2026-11-01）：每行最后是小曲线 + 累计 RP（只算读到了 RP 的排位局，读不到的跳过不当 0；
  一起打满 5 局排位才画线）；全部好友页上面是大图（横轴是自己游玩的排位局数，纵轴 RP 分数，虚线是段位分界，
  隔 3 局没一起玩就断线，前 5 个人一人一种颜色，颜色跟着人走，不显示你的平均）

- 模板拆成了这些片段（只改其中某个片段时，run_all --quick 靠这一行认出来要跑这组）：`_stats_banner.html`、`_stats_card.html`、`_stats_cells.html`、`_stats_combat.html`、`_stats_combos.html`、`_stats_everyone.html`、`_stats_everyone_cards.html`、`_stats_everyone_locked.html`、`_stats_everyone_tables.html`、`_stats_insights.html`、`_stats_legends.html`、`_stats_mate_picks.html`、`_stats_mates.html`、`_stats_performance.html`、`_stats_weapons.html`

运行：python tests/test_stats_page.py
"""

import json
import re
import tempfile
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import panel_app
import seasons
import panel_matches
import panel_ranges
import panel_charts
import storage
from post_match import QUIT_EARLY_NOTE, XP_ONLY_NOTE

FOLDER = Path(tempfile.mkdtemp(prefix="evo-stats-", dir=storage.DB_PATH.parent.parent))  # 在测试的临时数据文件夹里


def link_has(page, path, **query):
    """页面里是否有指向 path、且查询参数完全等于 query 的链接（顺序不限）。"""
    expected = {key: str(value) for key, value in query.items()}
    for raw in re.findall(r'href="([^"]+)"', page):
        found = urlsplit(unescape(raw))
        actual = {key: values[-1] for key, values in parse_qs(found.query).items()}
        if found.path == path and actual == expected:
            return True
    return False


def back_href(page):
    found = re.search(r'<a class="back-link" href="([^"]+)"', page)
    return unescape(found.group(1)) if found else None


def side_data_group(page):
    side = re.search(r'<header class="side" id="side">.*?</header>', page, re.S)
    found = re.search(r'<div class="nav-group[^>]*data-nav-group="stats">.*?</div>', side.group(0) if side else "", re.S)
    return found.group(0) if found else ""


def active_sub(page):
    return [" ".join(re.sub(r"<[^>]+>", " ", a).split())
            for a in re.findall(r'<li><a [^>]*class="active"[^>]*>.*?</a></li>', side_data_group(page), re.S)]


def combat_card(page):
    found = re.search(r'<section class="card stats-card combat-card".*?</section>', page, re.S)
    return found.group(0) if found else ""


def new_db(name):
    """一个账号 ImperialHzd 打了 40 局（都是罗芭）+ 3 局恶灵 + 1 局没认出传奇；另一个账号 AltAccount 1 局。
    队友：
    - 阿亮（ID 111）：前 12 局（都在"近 30 局"以外），第 7 局起改名叫"阿亮亮"（第 10 局读成"阿 亮"）
    - 小白（ID 222）：最后 4 局；其中 1 局没有总结页（hud1，只有名字没有 ID）；另 1 局两张卡片都读成了小白
    - 路人（ID 333）：只打过 1 局
    - 小号的队友 小黑（ID 444）：只在小号的局里"""
    path = FOLDER / f"{name}.db"
    path.unlink(missing_ok=True)
    conn = storage.connect(path)
    start = datetime.now() - timedelta(days=5)
    games = []
    for i in range(40):  # 第 1 局冠军，其余按 2–15 名轮流；排位 RP 10 − i % 7；伤害第 0 局没读到
        games.append({"mode": "ranked", "placement": 1 if i == 0 else 2 + i % 14, "kills": i % 4,
                      "damage": None if i == 0 else 500 + i, "rp_delta": 10 - i % 7, "legend": "罗芭"})
    games += [{"mode": "pubs", "placement": 1, "kills": 5, "damage": 1500, "legend": "恶灵"},  # 匹配：没有 RP
              {"mode": "pubs", "placement": 3, "kills": None, "damage": 900, "legend": "恶灵"},  # 击杀没读到
              {"mode": "pubs", "placement": None, "kills": 2, "damage": 300, "legend": "恶灵"},  # 名次没读到
              {"mode": "ranked", "placement": 8, "kills": 1, "damage": 200, "rp_delta": -20, "legend": None},
              # 外卡和没认出模式的局用别的传奇，不影响恶灵的场均击杀
              {"mode": "wildcard", "placement": 2, "kills": 4, "damage": 1200, "legend": "罗芭"},
              {"mode": "wildcard", "placement": 6, "kills": 1, "damage": 600, "legend": "寻血猎犬"},
              {"mode": None, "placement": 11, "kills": 0, "damage": 150, "legend": "命脉"}]
    ids = []
    rank_points = 3000
    for i, game in enumerate(games):
        if game.get("mode") == "ranked":
            rank_points = max(3000, rank_points + (game.get("rp_delta") or 0))
            game.update(rank_tier="白银", rank_division="IV", rank_progress=min(999, rank_points - 3000))
        ids.append(storage.insert_match(conn, {"player_name": "ImperialHzd",
                                               "ended_at": f"{start + timedelta(minutes=30 * i):%Y-%m-%d %H:%M:%S}",
                                               **game}))

    def mates(match_id, *people):
        storage.save_teammates(conn, match_id, [{"slot": slot, "name": n, "player_id": pid}
                                                for slot, (n, pid) in zip(("left", "right"), people)])

    for i in range(12):
        name = "阿亮" if i < 6 else ("阿 亮" if i == 9 else "阿亮亮")
        mates(ids[i], (name, "111"), ("路人", "333") if i == 5 else (None, None))
    mates(ids[40], ("小白", "222"))
    storage.save_teammates(conn, ids[41], [{"slot": "hud1", "name": "小白", "player_id": None}])  # 没有总结页
    mates(ids[42], ("小白", "222"), ("小白", "222"))  # 两张卡片读成同一个人
    mates(ids[43], ("小白", "222"))

    alt = storage.insert_match(conn, {"player_name": "AltAccount", "mode": "ranked", "placement": 2, "legend": "希尔",
                                      "ended_at": f"{start + timedelta(minutes=30 * 50):%Y-%m-%d %H:%M:%S}"})
    mates(alt, ("小黑", "444"), ("小白", "222"))
    storage.answer_name(conn, "AltAccount")
    conn.close()
    return path


def table_rows(page, table):
    """一张表（mates-table / legend-data-table）表身的每一行：各格的文字（去掉标签、多余空白）。"""
    found = re.search(rf'<table class="stats-table {table}"[^>]*>.*?<tbody>(.*?)</tbody>', page, re.S)
    if not found:
        return []
    return [[" ".join(re.sub(r"<[^>]+>", " ", c).split()) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", found.group(1), re.S)]


def peek_rows(page, heading):
    """卡片（标题 id 是 heading）里表格的每一行：各格的文字。"""
    found = re.search(rf'aria-labelledby="{heading}">.*?<tbody>(.*?)</tbody>', page, re.S)
    if not found:
        return []
    return [[" ".join(re.sub(r"<[^>]+>", " ", c).split()) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", found.group(1), re.S)]


def cells(page, name, table="mates-table"):
    """表里名字是 name 的那一行（第一格去掉"上次一起：……"、"参照"）；没有返回 None。"""
    for row in table_rows(page, table):
        if row[0].split(" 上次一起")[0].removesuffix(" 参照") == name:
            return row
    return None


def combo_checks():
    """传奇组合：另建一个数据库。全队传奇都认出的局 8 局：
    {恶灵, 命脉, 直布罗陀} 5 局（自己用恶灵 3 局、用命脉 2 局，算同一个组合；名次 1、5、9、3、没读到 → 4.5）、
    {罗芭, 寻血猎犬, 沃特森} 2 局（名次 2、4）、{希尔, 密客, 幻象} 1 局（不列）。
    不算的：队友传奇没认出、没有队友、同一局两个恶灵（认错了）、自己的传奇没认出。"""
    path = FOLDER / "combos.db"
    path.unlink(missing_ok=True)
    conn = storage.connect(path)
    games = [("恶灵", ["命脉", "直布罗陀"], 1), ("恶灵", ["直布罗陀", "命脉"], 5), ("恶灵", ["命脉", "直布罗陀"], 9),
             ("命脉", ["恶灵", "直布罗陀"], 3), ("命脉", ["直布罗陀", "恶灵"], None),
             ("罗芭", ["寻血猎犬", "沃特森"], 2), ("罗芭", ["沃特森", "寻血猎犬"], 4),
             ("希尔", ["密客", "幻象"], 6),
             ("恶灵", ["命脉", None], 1), ("恶灵", [], 1), ("恶灵", ["恶灵", "命脉"], 1), (None, ["命脉", "直布罗陀"], 1)]
    for i, (mine, mates, place) in enumerate(games):
        match_id = storage.insert_match(conn, {"ended_at": f"2026-10-20 {10 + i}:00:00", "legend": mine, "placement": place})
        if mates:
            storage.save_teammates(conn, match_id, [{"slot": slot, "name": f"队友{slot}", "legend": legend}
                                                    for slot, legend in zip(("left", "right"), mates)])
    conn.close()
    single = FOLDER / "combo_single.db"
    single.unlink(missing_ok=True)
    conn = storage.connect(single)
    storage.save_teammates(conn, storage.insert_match(conn, {"ended_at": "2026-10-20 10:00:00", "legend": "恶灵"}),
                           [{"slot": "left", "legend": "命脉"}, {"slot": "right", "legend": "直布罗陀"}])
    conn.close()

    pages = {}
    for name, db in (("combos", path), ("single", single)):
        panel_app.app.config["DB"] = db
        client = panel_app.app.test_client()
        pages[name] = client.get("/stats/combos?range=all").get_data(as_text=True)
        pages[name + " 卡片"] = client.get("/stats?view=team&range=all").get_data(as_text=True)
    rows = table_rows(pages["combos"], "combos-table")
    big = " ".join(sorted(["恶灵", "命脉", "直布罗陀"]))
    small = " ".join(sorted(["罗芭", "寻血猎犬", "沃特森"]))
    card = peek_rows(pages["combos 卡片"], "h-combos")
    return {
        "卡片上的组合：只放头像（名字在悬停和读屏里）、局数、场均名次":
            card == [[big.replace(" ", "、"), "5", "4.5"], [small.replace(" ", "、"), "2", "3.0"]]
            and f'title="{big.replace(" ", "、")}"' in pages["combos 卡片"],
        "传奇组合：不管谁用的哪个算同一个组合，按局数从多到少；只出现过 1 局的不列":
            [r[0] for r in rows[1:]] == [big, small],
        "选取率 = 局数 ÷ 全队传奇都认出的局数（没认全、没有队友、两个一样的、自己没认出的都不算）":
            rows[1:] and rows[1][1:3] == ["5", f"{5 / 8:.0%}"] and rows[2][1:3] == ["2", f"{2 / 8:.0%}"],
        "组合的场均名次不算没读到名次的局（1、5、9、3 → 4.5）": len(rows) > 1 and rows[1][3] == "4.5",
        "参照行：所有组合 8 局、100%": rows[:1] and rows[0][:3] == ["所有组合 参照", "8", "100%"],
        "只有 1 局的组合：写明，不出空表（卡片上也一样）": all(
            "还没有出现过 2 局以上的组合" in pages[k] and "<table" not in pages[k].split('id="h-combos"')[1]
            for k in ("single", "single 卡片")),
        "传奇组合详情返回组队统计并保留范围": (
            back_href(pages["combos"]) == "/stats?view=team&range=all"),
    }


def curve_checks(everything, cards, recent_mates):
    """和队友一起的 RP 走势：表格小曲线是累计 RP；全部好友页大图横轴是自己游玩的排位局数，
    纵轴 RP 分数，和队友一起玩的局才有点，隔 3 局没一起玩就断开，横虚线是段位分界。"""
    def mate_row(name):
        found = re.search(rf'<tr[^>]*>\s*<th scope="row">\s*<span class="stats-name"[^>]*>{name}</span>.*?</tr>',
                          everything.split('class="stats-table mates-table"')[-1], re.S)
        return found.group(0) if found else ""

    data = re.search(r'<script type="application/json" class="curve-data">(.*?)</script>', everything, re.S)
    chart = json.loads(data.group(1)) if data else {"n": 0, "series": []}
    liang = chart["series"][0] if chart["series"] else {"name": None, "points": [], "segments": [], "dots": []}

    # 读不到 RP 的局跳过（不当 0）、匹配不算：直接调 teammate_table
    def game(i, rp):
        return {"match_id": i, "ended_at": f"2026-10-20 {10 + i}:00:00", "rp_delta": rp, "placement": 5, "kills": 1,
                "damage": 100, "review_note": None}
    six = [game(i, rp) for i, rp in enumerate([10, None, -5, 20, None, 7, 3])]
    four = [game(10 + i, rp) for i, rp in enumerate([10, 20, 30, 40])]
    table = {m["name"]: m for m in panel_charts.teammate_table(six + four, [
        *({"match_id": r["match_id"], "name": "甲", "player_id": "1"} for r in six),
        *({"match_id": r["match_id"], "name": "乙", "player_id": "2"} for r in four)])}

    # 自己 12 局排位：甲在 0,1,2,6,7,11 局（中间各隔 3 局，应断成 3 段），乙在 0,1,2,5,6 局（只隔 2 局，应连成 1 段）
    curve_games = []
    for i in range(12):
        curve_games.append({
            "match_id": i, "ended_at": f"2026-10-20 {10 + i:02d}:00:00", "mode": "ranked", "placement": 5,
            "kills": 1, "damage": 100, "rp_delta": 10, "review_note": None,
            "rank_tier": "白银", "rank_division": "IV", "rank_progress": i * 50})
    curve_mates = [
        *({"match_id": i, "name": "甲", "player_id": "1"} for i in (0, 1, 2, 6, 7, 11)),
        *({"match_id": i, "name": "乙", "player_id": "2"} for i in (0, 1, 2, 5, 6)),
    ]
    curve_table = panel_charts.teammate_table(curve_games, curve_mates)
    curve = panel_charts.curve_chart(curve_table, curve_games, [m["key"] for m in curve_table if m["spark"]])
    curve_series = {s["name"]: s for s in curve["series"]} if curve else {}

    # 两名队友在所有落点完全重合：原始线段相同，绘制时自动错成相邻的两条线
    overlap_mates = [
        *({"match_id": i, "name": "重合甲", "player_id": "91"} for i in range(8)),
        *({"match_id": i, "name": "重合乙", "player_id": "92"} for i in range(8)),
    ]
    overlap_table = panel_charts.teammate_table(curve_games, overlap_mates)
    overlap_chart = panel_charts.curve_chart(
        overlap_table, curve_games, [m["key"] for m in overlap_table if m["spark"]])
    overlap_series = {s["name"]: s for s in overlap_chart["series"]} if overlap_chart else {}
    partial_mates = [
        *({"match_id": i, "name": "局部甲", "player_id": "93"} for i in range(8)),
        *({"match_id": i, "name": "局部乙", "player_id": "94"} for i in range(5)),
    ]
    partial_table = panel_charts.teammate_table(curve_games, partial_mates)
    partial_chart = panel_charts.curve_chart(
        partial_table, curve_games, [m["key"] for m in partial_table if m["spark"]])
    partial_series = {s["name"]: s for s in partial_chart["series"]} if partial_chart else {}

    def first_y(series):
        return float(series["draw_segments"][0].split()[0].split(",")[1])

    def all_ys_clamped(chart_obj):
        for s in chart_obj["series"]:
            for seg in s["draw_segments"]:
                for pair in seg.split():
                    py = float(pair.split(",")[1])
                    if not (1.0 <= py <= chart_obj["h"] - 1.0):
                        return False
        return True

    return {
        "RP 走势：表格小曲线按读到了 RP 的排位局一局局累计（阿亮亮 +89，小白只有 1 局排位 −20）": (
            (cells(everything, "阿亮亮") or [None])[-1] == "+89" and (cells(everything, "小白") or [None])[-1] == "−20"),
        "读不到 RP 的局跳过，不当 0（10、−5、20、7、3 → 累计 10、5、25、32、35）":
            [s["total"] for s in table["甲"]["rp_steps"]] == [10, 5, 25, 32, 35] and table["甲"]["rp_total"] == "+35",
        "一起打满 5 局排位才画小曲线：5 局有，4 局没有（只写累计）":
            table["甲"]["spark"] is not None and table["乙"]["spark"] is None and table["乙"]["rp_total"] == "+100",
        "组队统计卡片里阿亮亮的小曲线和大图同色（series-0），没有走势的小白是灰色": (
            '<svg class="spark series-0"' in mate_row("阿亮亮") and "<svg" not in mate_row("小白")),
        "大图只在全部好友页（组队统计卡片页没有）": 'id="h-curves"' in everything and 'id="h-curves"' not in cards,
        "大图横轴是自己游玩的 41 局排位、不是和队友一起的 12 局；阿亮亮只在和她玩的自己前 12 局落点":
            chart["n"] == 41 and [s["name"] for s in chart["series"]] == ["阿亮亮"]
            and [p[0] for p in liang["points"]] == list(range(12))
            and [p[2] for p in liang["points"]][:3] == ["3,010", "3,019", "3,027"]
            and len(liang["segments"]) == 1 and len(liang["dots"]) == 1,
        "大图纵轴是 RP 分数，横虚线来自段位分界线；不再显示你的平均":
            all(label.replace(",", "").isdigit()
                for label in re.findall(r'<span class="curve-ytick num"[^>]*>([^<]+)</span>', everything))
            and "白银 IV" in everything and "白银 III" in everything
            and "ref" not in chart and "你的平均" not in everything
            and 'class="curve-rank-line"' in everything and 'class="curve-rank-label"' in everything,
        "间隔 3 局没一起玩就断开；只隔 2 局仍连在一起（横轴仍按自己的局数排）":
            curve is not None and curve["n"] == 12
            and [p[0] for p in curve_series["甲"]["points"]] == [0, 1, 2, 6, 7, 11]
            and len(curve_series["甲"]["segments"]) == 2 and len(curve_series["甲"]["dots"]) == 1
            and [p[0] for p in curve_series["乙"]["points"]] == [0, 1, 2, 5, 6]
            and len(curve_series["乙"]["segments"]) == 1,
        "RP 走势：完全重合的两名队友绘制成相邻的双线，原始线段和悬浮数据不变":
            set(overlap_series) == {"重合甲", "重合乙"}
            and overlap_series["重合甲"]["segments"] == overlap_series["重合乙"]["segments"]
            and overlap_series["重合甲"]["draw_segments"] != overlap_series["重合乙"]["draw_segments"]
            and len(overlap_series["重合甲"]["draw_segments"][0].split())
            == len(overlap_series["重合甲"]["segments"][0].split())
            and 1.5 <= abs(first_y(overlap_series["重合甲"]) - first_y(overlap_series["重合乙"])) <= 3.5
            and len(partial_series["局部甲"]["draw_segments"]) == 1
            and all_ys_clamped(partial_chart),
        "大图图例只写名字和累计，不显示你的平均；读屏文字改成段位分数、键盘可逐局看":
            re.search(r'data-hl="0"><i aria-hidden="true"></i>阿亮亮<span class="num rp-good">\+89</span>', everything) is not None
            and 'aria-label="段位分数：阿亮亮 12 局，累计 +89；用左右方向键逐局查看' in everything
            and 'tabindex="0" data-curves' in everything,
        "和队友一起的 RP 走势：移除底部坐标轴说明，横轴标题改为「对局数」":
            '<div class="curve-axis-title">对局数</div>' in everything
            and 'class="curve-caption"' not in everything
            and "横轴：自己游玩的排位局数" not in everything,
        "近 30 局：没有一起打满 5 局排位并读到段位分数的队友时写明，不画空图": (
            "这个范围里还没有可画的队友 RP 走势" in recent_mates and "curve-data" not in recent_mates),
        "颜色跟着人走：所有对局里排前 5 的人固定一种颜色，其余的人用剩下的":
            panel_charts.curve_slots(["b", "x", "a"], ["a", "b", "c", "d", "e", "x"]) == [1, 2, 0],
    }


def mode_parity_checks(path):
    """面板的内存筛选（panel_ranges.mode_rows）和战绩页的 SQL 筛选（storage._where）对每一档数出来的局数一样。
    特意放一局认不出的模式值（历史数据里偶尔有）：两个都要把它算进"其他"，不能一个算一个不算。"""
    conn = storage.connect(path)
    storage.insert_match(conn, {"ended_at": "2026-11-24 09:00:00", "player_name": "ImperialHzd", "mode": "weird",
                                "legend": "恶灵", "placement": 3})
    rows = storage.all_matches(conn)
    same = True
    for key in (None, "ranked", "pubs", "wildcard", "other"):
        _got, sql_total = storage.query_matches(conn, key, limit=1)
        same = same and sql_total == len(panel_ranges.mode_rows(rows, key))
    weird_in_other = any(r["mode"] == "weird" for r in panel_ranges.mode_rows(rows, "other"))
    conn.execute("DELETE FROM matches WHERE mode = 'weird'")
    conn.commit()
    conn.close()
    return {"内存筛选和战绩页的 SQL 筛选逐档一样（认不出的模式值算进其他）": same and weird_in_other}


@patch.object(seasons, "SEASONS", [(98, "1999-01-01 00:00:00"), (99, "2000-01-01 00:00:00")])
def map_checks():
    path = FOLDER / "maps.db"
    conn = storage.connect(path)
    start = datetime.fromisoformat(seasons.bounds(seasons.current())[0])
    map_name = "世界尽头"
    legacy_map = "旧地图 A&B"

    def game(minute, **fields):
        return storage.insert_match(conn, {
            "ended_at": f"{start + timedelta(minutes=minute):%Y-%m-%d %H:%M:%S}",
            "player_name": "DemoMain", "mode": "ranked", "map": map_name, "legend": "罗芭",
            **fields,
        })

    ids = [
        game(1, placement=5, kills=0, damage=0, knockdowns=1, rp_delta=0, legend="恶灵"),
        game(2, placement=6, kills=4, damage=600, knockdowns=2, rp_delta=60),
        game(3, placement=10, damage=600, knockdowns=1),
        game(4, placement=11, kills=8, rp_delta=-30, review_note=XP_ONLY_NOTE),
        game(5, needs_review=1),
        *(game(i) for i in range(6, 24)),
    ]
    abandoned = game(24, rp_delta=-99, review_note=f"备注；{QUIT_EARLY_NOTE}")
    unknown = [game(25, map=None), game(26, map="", rp_delta=0, kills=0, damage=0)]
    game(27, map=legacy_map)
    pubs = game(28, mode="pubs", placement=1, kills=99, damage=9999)
    last = game(-1, placement=1, kills=99, damage=9999)
    alt = game(29, player_name="DemoAlt", placement=1, kills=99, damage=9999)
    for minute, score in [(30, 12400), (31, 12450)]:
        storage.save_lobby(conn, {"player_name": "DemoMain", "score": score, "rank_tier": "钻石",
                                  "read_at": f"{start + timedelta(minutes=minute):%Y-%m-%d %H:%M:%S}"})
    for name in ("DemoMain", "DemoAlt"):
        storage.answer_name(conn, name)
    account_ids = {a["name"]: a["id"] for a in storage.accounts(conn)}
    conn.close()

    panel_app.app.config.update(DB=path, TESTING=True)
    client = panel_app.app.test_client()

    def get(url, **kwargs):
        return client.get(url, **kwargs).get_data(as_text=True)

    def href(page, label):
        link = re.search(rf'<a\b[^>]*href="([^"]+)"[^>]*>\s*{re.escape(label)}\s*(?:</a>|<svg\b)', page)
        return unescape(link[1]) if link else ""

    def match_ids(page):
        return [int(n) for n in re.findall(r'<tr id="m(\d+)"', page)]

    with client.session_transaction() as session:
        session["account"] = account_ids["DemoMain"]
    stats_page = get("/stats")
    recent_page = get("/stats?range=30")
    map_section = stats_page.split('id="h-maps"')[1].split("</section>")[0]
    heat_cells = [json.loads(unescape(raw)) for raw in re.findall(r"data-cell='([^']+)'", stats_page)]
    boxes = [json.loads(unescape(raw)) for raw in re.findall(r"data-boxes='([^']+)'", stats_page)]
    damage_box = next((b["damage"] for b in boxes if b.get("damage", {}).get("n") == 3), {})
    summary = table_rows(stats_page, "maps-table")
    target = href(stats_page, map_name)
    unknown_target = href(stats_page, "地图未知")
    first = get(target) if target else ""
    second_url = href(first, "下一页")
    second = get(second_url) if second_url else ""
    opened = get(f"{target}&open={ids[0]}") if target else ""
    detail_url = href(opened, "详情与修改")
    details = get(detail_url) if detail_url else ""
    boundary = get(f"{target}&open={ids[-panel_matches.PER_PAGE]}") if target else ""
    query = {"range": "season", "mode": "ranked", "map": map_name}
    manual = get("/matches", query_string=query)
    history = href(first, "上赛季")

    checks = {
        "表现分析沿用账号、赛季和模式，只统计同时有传奇与地图的组合，各指标独立计数":
            [c["damage"] for c in heat_cells if "damage" in c] == [{"value": 600, "n": 2}, {"value": 0, "n": 1}]
            and heat_cells[0]["kills"] == {"value": 4, "n": 1} and heat_cells[0]["kd"] == {"value": 4, "n": 1}
            and heat_cells[0]["rp"] == {"value": 15, "n": 2} and heat_cells[0]["top5"]["value"] == 0,
        "箱线图独立分组，保留零值并按样本线性插值，单局分位点重合":
            damage_box == {"n": 3, "low": 0, "q1": 300, "median": 600, "q3": 600, "high": 600, "mean": 400}
            and any(b.get("damage", {}).get("n") == 1 and b["damage"]["q3"] == 0 for b in boxes)
            and sum(b.get("damage", {}).get("n", 0) for b in boxes) == 7,
        "热力图可按组合查看本赛季战绩，近 30 局不跳到全部赛季，组队页不展示表现分析":
            link_has(stats_page, "/matches", legend="罗芭", map=map_name, stats="1", range="season", mode="ranked")
            and 'data-cell=' in recent_page and 'href="/matches' not in recent_page.split('id="performance"')[1].split("</section>")[0]
            and 'id="performance"' not in get("/stats?view=team"),
        "地图统计按局数排序、胜率和前五率合并一列，保留真实 0 且不显示样本副文本":
            [[unescape(cell) for cell in row] for row in summary] == [
                [map_name, "23", "8.0", "0% / 25%", "400", "2.0", "300.0", "+30", ""],
                ["地图未知", "2", "—", "— / —", "0", "0.0", "—", "+0", ""],
                [legacy_map, "1", "—", "— / —", "—", "—", "—", "—", ""],
            ],
        "打开地图后，战绩两页合计与汇总一致（默认只算排位），排除退出局和校准行":
            match_ids(first) + match_ids(second) == ids[::-1]
            and "共 23 局" in first and "共 23 局" in second
            and "校准分数" not in first + second and abandoned in match_ids(manual)
            and "校准分数" in get("/matches?range=season&mode=ranked"),
        "翻页和查看详情保留范围、地图、模式和统计筛选，直接打开一局也按筛选后的顺序定位":
            parse_qs(urlsplit(detail_url).query) == {
                "range": ["season"], "mode": ["ranked"], "map": [map_name],
                "stats": ["1"], "page": ["2"], "open": [str(ids[0])], "detail": ["1"],
            } and match_ids(details) == ids[:3][::-1] and "收起详情" in details
            and 'class="mate-row' in boundary and match_ids(boundary) == ids[::-1][:panel_matches.PER_PAGE],
        "地图筛选能叠加赛季、模式、传奇和待确认":
            bool(history) and match_ids(get(history)) == [last]
            and match_ids(get("/matches", query_string={**query, "mode": "pubs"})) == [pubs]
            and match_ids(get("/matches", query_string={**query, "legend": "恶灵"})) == [ids[0]]
            and match_ids(get("/matches", query_string={**query, "review": "1"})) == [ids[4]],
        "地图未知同时匹配空字符串和 NULL，历史地图也能从表格打开":
            bool(unknown_target) and match_ids(get(unknown_target)) == unknown[::-1]
            and bool(href(stats_page, "旧地图 A&amp;B"))
            and "共 1 局" in get(href(stats_page, "旧地图 A&amp;B")),
        "地图统计跟随统计范围和模式，不再只限本赛季排位":
            all("maps-table" in get(f"/stats?{args}") for args in ("mode=ranked", "mode=pubs", "range=last", "range=all"))
            and len(table_rows(get("/stats?mode=pubs"), "maps-table")) == 1,
        "地图统计标题不带副文本和说明，缺样本直接显示 —；RP 列改为累计 RP":
            '<h2 id="h-maps">地图统计' in stats_page
            and "stats-sub" not in map_section and "stats-note" not in map_section
            and '<th scope="col">累计 RP</th>' in map_section and "场均 RP" not in map_section,
    }
    switched = client.post("/account", data={
        "token": panel_app.app.config["TOKEN"], "account": str(account_ids["DemoAlt"]), "next": second_url,
    })
    alt_stats = get("/stats")
    alt_target = href(alt_stats, map_name)
    checks["切换账号后清除地图筛选，只汇总并打开该账号的对局"] = (
        switched.location == "/matches?range=season&mode=ranked" and bool(alt_target)
        and match_ids(get(alt_target)) == [alt]
    )
    checks["样本齐全时各指标直接显示数字，缺记录显示 —"] = table_rows(alt_stats, "maps-table") == [
        [map_name, "1", "1.0", "100% / 100%", "9,999", "99.0", "—", "—", ""],
    ]
    with client.session_transaction() as session:
        session["account"] = "all"
    checks["全部账号视图不汇总地图统计"] = "maps-table" not in get("/stats")

    # 战绩页顶部写的是全部待确认的局数：从地图表进来时点"去确认"，也要看到全部
    with client.session_transaction() as session:
        session["account"] = account_ids["DemoMain"]
    other = storage.connect(path)
    pending = storage.insert_match(other, {"ended_at": f"{start - timedelta(minutes=2):%Y-%m-%d %H:%M:%S}",
                                           "player_name": "DemoMain", "mode": "pubs", "map": legacy_map, "needs_review": 1})
    other.close()
    page = get(target)
    banner = re.search(r'<a class="banner-warn" href="([^"]+)"', page)
    checks["带着地图筛选点「去确认」，看到的和写的局数一样"] = (
        "有 2 局识别结果不确定" in page and bool(banner)
        and match_ids(get(unescape(banner[1]))) == [ids[4], pending])
    return checks


def duos_checks():
    """双人赛有 30 支小队（淘汰画面、右上角的剩余小队数都读得到第 21–30 名）：这些局照样算进场均名次、前五率、胜率。"""
    path = FOLDER / "duos.db"
    conn = storage.connect(path)
    for minute, place in enumerate([1, 4, 21, 30]):
        storage.insert_match(conn, {"ended_at": f"2026-12-10 20:{minute:02d}:00", "mode": "pubs", "placement": place})
    n = panel_charts.group_numbers(storage.all_matches(conn))

    # 战绩页改别的项：表单会把名次一起交上来，第 21–30 名也要存得下
    client, token = panel_app.app.test_client(), panel_app.app.config["TOKEN"]
    last = max(r["match_id"] for r in storage.all_matches(conn))  # 第 30 名那局
    before = panel_app.app.config["DB"]
    panel_app.app.config["DB"] = path
    try:
        def save(placement):
            return client.post(f"/matches/{last}/update", data={"token": token, "placement": placement, "kills": "3", "next": "/matches"},
                               follow_redirects=True).get_data(as_text=True)
        saved, kept = save("30"), dict(storage.get_match(conn, last))
        refused, after = save("31"), dict(storage.get_match(conn, last))
    finally:
        panel_app.app.config["DB"] = before
    conn.close()
    return {"双人赛第 21–30 名也算进场均名次、前十率、前五率、胜率":
            (n["avg_place"], n["top10"], n["top5"], n["win_rate"], n["samples"]["placement"]) == ("14.0", "50%", "50%", "25%", 4),
            "双人赛第 30 名的局，战绩页能改能存；第 31 名不收":
            "没有保存" not in saved and (kept["placement"], kept["kills"]) == (30, 3)
            and "名次应在 1 到 30 之间" in refused and after["placement"] == 30}


def mate_merge_checks():
    """常一起玩的队友：同昵称 ID 包含 / 差异位数 ≤3 自动合并，主 ID 取局数最多者；
    差异 >3 显示问号并用弹窗确认，合并和拆开决定持久化；旧 v12 数据库自动补表。"""
    path = FOLDER / "mate_merge.db"
    path.unlink(missing_ok=True)
    conn = storage.connect(path)
    seq = 0

    def add(names, player_id, damage, kills):
        nonlocal seq
        seq += 1
        mid = storage.insert_match(conn, {
            "player_name": "Merger", "ended_at": f"2026-10-01 {10 + seq % 10:02d}:{seq % 60:02d}:00",
            "mode": "ranked", "placement": 5, "kills": 3, "damage": 1000, "rp_delta": 10,
        })
        storage.save_teammates(conn, mid, [{
            "slot": "left", "name": names, "player_id": player_id, "damage": damage, "kills": kills,
        }])

    for i in range(4):
        add("同名包含", "123456", 1200, 4)
    for i in range(2):
        add("同名包含", "9123456", 800, 2)
    for i in range(3):
        add("同名近似", "555555555", 500, 1)
    for i in range(2):
        add("同名近似", "555555577", 600, 2)
    for i in range(3):
        add("远队友甲", "111111111", 700, 2)
    for i in range(2):
        add("远队友甲", "999999999", 800, 3)
    for i in range(3):
        add("远队友乙", "222222222", 700, 2)
    for i in range(2):
        add("远队友乙", "888888888", 800, 3)
    storage.answer_name(conn, "Merger")
    conn.close()

    old_path = FOLDER / "mate_merge_v12.db"
    old_path.unlink(missing_ok=True)
    raw = storage.connect(old_path)
    raw.execute("DROP TABLE teammate_merges")
    raw.execute("PRAGMA user_version = 12")
    raw.commit()
    raw.close()
    upgraded = storage.connect(old_path)
    upgrade_ok = (upgraded.execute("PRAGMA user_version").fetchone()[0] == storage.SCHEMA_VERSION
                  and upgraded.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='teammate_merges'").fetchone())
    upgraded.close()

    before = panel_app.app.config["DB"]
    panel_app.app.config.update(DB=path, TESTING=True)
    try:
        conn = storage.connect(path)
        rows = storage.all_matches(conn)
        all_mates = storage.all_teammates(conn)
        conn.close()
        table = {m["player_id"]: m for m in panel_charts.teammate_table(rows, all_mates)}
        html = panel_app.app.test_client().get("/stats/mates?range=all").get_data(as_text=True)

        token = panel_app.app.config["TOKEN"]
        merged_page = panel_app.app.test_client().post(
            "/stats/mates/merge",
            data={"token": token, "ids1": "111111111", "ids2": "999999999", "decision": "merge",
                  "next": "/stats/mates?range=all"},
            follow_redirects=True,
        )
        merged_html = merged_page.get_data(as_text=True)
        conn = storage.connect(path)
        after_merge = storage.teammate_merge_decisions(conn)
        conn.close()
        merged_table = {m["player_id"]: m for m in panel_charts.teammate_table(rows, all_mates, after_merge)}
        separate_page = panel_app.app.test_client().post(
            "/stats/mates/merge",
            data={"token": token, "ids1": "222222222", "ids2": "888888888", "decision": "separate",
                  "next": "/stats/mates?range=all"},
            follow_redirects=True,
        )
        separate_html = separate_page.get_data(as_text=True)
        conn = storage.connect(path)
        decisions = storage.teammate_merge_decisions(conn)
        conn.close()
        after_separate = {m["player_id"]: m for m in panel_charts.teammate_table(rows, all_mates, decisions)}
        conflict_ids = [r["match_id"] for r in rows[:9]]
        conflict_mates = [
            *({"match_id": i, "name": "不能间接合并", "player_id": "12340000"} for i in conflict_ids[:3]),
            *({"match_id": i, "name": "不能间接合并", "player_id": "12345500"} for i in conflict_ids[3:6]),
            *({"match_id": i, "name": "不能间接合并", "player_id": "12344000"} for i in conflict_ids[6:9]),
        ]
        conflict_table = panel_charts.teammate_table(
            rows, conflict_mates, {("12340000", "12345500"): False})
        short_ids = [r["match_id"] for r in rows[:11]]
        short_mates = [
            *({"match_id": i, "name": "短号截断", "player_id": "12"} for i in short_ids[:2]),
            *({"match_id": i, "name": "短号截断", "player_id": "120000000000000000001"} for i in short_ids[2:5]),
            *({"match_id": i, "name": "短号截断", "player_id": "999999999999999991299"} for i in short_ids[5:7]),
            *({"match_id": i, "name": "短号近邻", "player_id": "12"} for i in short_ids[7:9]),
            *({"match_id": i, "name": "短号近邻", "player_id": "99"} for i in short_ids[9:11]),
        ]
        short_table = {m["player_id"]: m for m in panel_charts.teammate_table(rows, short_mates)}
        bridge_table = panel_charts.teammate_table(
            rows, conflict_mates,
            {("12340000", "12345500"): False, ("12340000", "12344000"): True, ("12344000", "12345500"): True})
        conn = storage.connect(path)
        storage.save_teammate_merge_decisions(conn, ["222222222", "333333333"], ["888888888"], True)
        preserved_separate = storage.teammate_merge_decisions(conn)
        conn.close()
        scope_path = FOLDER / "mate_merge_scope.db"
        scope_path.unlink(missing_ok=True)
        sc = storage.connect(scope_path)
        for i in range(3):
            mid = storage.insert_match(sc, {
                "player_name": "ScopeUser", "ended_at": f"2026-11-10 1{i}:00:00",
                "mode": "ranked", "placement": 4, "kills": 3, "damage": 900, "rp_delta": 20,
            })
            storage.save_teammates(sc, mid, [{"slot": "left", "name": "同昵称范围", "player_id": "111111111", "damage": 800, "kills": 2}])
        quit_mid = storage.insert_match(sc, {
            "player_name": "ScopeUser", "ended_at": "2026-11-10 15:00:00",
            "mode": "ranked", "review_note": QUIT_EARLY_NOTE,
        })
        storage.save_teammates(sc, quit_mid, [{"slot": "left", "name": "同昵称范围", "player_id": "777777777", "damage": 50, "kills": 0}])
        pubs_mid = storage.insert_match(sc, {
            "player_name": "ScopeUser", "ended_at": "2026-11-10 16:00:00",
            "mode": "pubs", "placement": 5, "kills": 2, "damage": 600,
        })
        storage.save_teammates(sc, pubs_mid, [{"slot": "left", "name": "同昵称范围", "player_id": "888888888", "damage": 400, "kills": 1}])
        storage.answer_name(sc, "ScopeUser")
        sc.close()
        panel_app.app.config["DB"] = scope_path
        scope_ranked_html = panel_app.app.test_client().get("/stats/mates?range=all&mode=ranked").get_data(as_text=True)
        scope_all_html = panel_app.app.test_client().get("/stats/mates?range=all").get_data(as_text=True)
        panel_app.app.config["DB"] = path
        bad_overlap = panel_app.app.test_client().post(
            "/stats/mates/merge",
            data={"token": token, "ids1": "111111111,222222222", "ids2": "222222222,333333333", "decision": "merge"},
        ).status_code
        bad_many = panel_app.app.test_client().post(
            "/stats/mates/merge",
            data={"token": token, "ids1": ",".join(f"100000{i:03d}" for i in range(65)),
                  "ids2": "999999999", "decision": "merge"},
        ).status_code
        conn = storage.connect(path)
        storage.delete_all_matches(conn)
        merges_after_clear = storage.teammate_merge_decisions(conn)
        conn.close()
    finally:
        panel_app.app.config["DB"] = before

    return {
        "队友 ID：包含关系和差异位数 ≤3 自动合并，最终 ID 取历史局数最多的":
            table["123456"]["games"] == 6 and table["555555555"]["games"] == 5
            and "9123456" not in table and "555555577" not in table
            and panel_charts.teammate_id_distance("123456789", "234567891") == 9
            and panel_charts.teammate_id_distance("123456789", "23456789") == 1
            and len(conflict_table) == 2 and sum(m["games"] for m in conflict_table) == 9,
        "场均伤害和 KD 较高的一方分别标记（你和队友两种方向都覆盖）":
            table["123456"]["damage_best"] == "mate" and table["123456"]["kd_best"] == "mate"
            and table["555555555"]["damage_best"] == "you" and table["555555555"]["kd_best"] == "you"
            and 'class="pair-val pair-best"' in html,
        "差异 >3 的同名 ID 不自动合并，保留两行并显示问号和确认弹窗数据":
            table["111111111"]["games"] == 3 and table["999999999"]["games"] == 2
            and table["111111111"]["merge_candidates"][0]["player_id"] == "999999999"
            and 'class="mate-merge-q"' in html and 'id="mate-merge-dialog"' in html
            and "999999999" in html and "共 2 局" in html,
        "人工确认合并后合并两行，最终 ID 仍按更多局数":
            merged_page.status_code == 200 and "远队友甲" in merged_html
            and "111111111" in merged_html and merged_table["111111111"]["games"] == 5
            and "999999999" not in merged_table and decisions[("111111111", "999999999")],
        "人工确认不是同一人后不再提示，拆开决定持久化且两行保留":
            separate_page.status_code == 200 and "mate-merge-dialog" not in separate_html
            and {"222222222", "888888888"} <= set(after_separate)
            and after_separate["222222222"]["games"] == 3 and after_separate["888888888"]["games"] == 2
            and decisions[("222222222", "888888888")] is False,
        "旧 v12 数据库升级到当前版本后自动补上队友 ID 合并表": bool(upgrade_ok),
        "短于 6 位的截断或短数字 ID 不自动合并，不会桥接误并无关队友":
            set(short_table) == {"12", "99", "120000000000000000001", "999999999999999991299"}
            and short_table["120000000000000000001"]["games"] == 3
            and short_table["999999999999999991299"]["games"] == 2
            and short_table["12"]["games"] == 4
            and short_table["99"]["games"] == 2
            and not panel_charts._id_contains("12", "120000000000000000001")
            and not panel_charts._id_contains("12345", "91234567890")
            and panel_charts._id_contains("123456", "9123456"),
        "人工合并遵守拆开决定防传递桥接，多 ID 展开合并也不覆写已拆开配对":
            len(bridge_table) == 2 and sum(m["games"] for m in bridge_table) == 9
            and preserved_separate[("222222222", "888888888")] is False
            and preserved_separate[("333333333", "888888888")] is True,
        "秒退局与范围外模式的同名 ID 不产生幽灵合并问号，全部模式下仅提示有效对局候选":
            "mate-merge-dialog" not in scope_ranked_html
            and "777777777" not in scope_all_html
            and "888888888" in scope_all_html and "历史共 1 局 · TA 场均伤害" in scope_all_html,
        "合并接口拒绝交叉或超长 ID 列表，清空所有战绩时一并清空 teammate_merges":
            bad_overlap == 400 and bad_many == 400 and merges_after_clear == {},
    }

def kd_checks():
    """排位 / 匹配分开看 KD、场均伤害和两条曲线（2026-12-07 需求 2）。

    口径（和 panel_charts._kd_numbers 一致）：storage 没有 deaths 列，也不加列；照 code/squad_card.py 的做法，
    阵亡 = 局数 − 冠军局数，KD = 击杀总数 ÷ 阵亡数，封顶 99、两位小数。
    手算：排位 3+2+5+1+4+0 = 15 杀、6 局 1 次吃鸡 → 阵亡 5 → KD 3.00，
          场均伤害 (1200+800+1500+600+2100+250)/6 = 1,075；
          匹配 1+4+2+6+0+3 = 16 杀、6 局 1 次吃鸡 → 阵亡 5 → KD 3.20，
          场均 (400+900+1100+2400+120+1000)/6 = 987。
    """
    out = {}
    path = new_db("stats-kd")
    panel_app.app.config.update(DB=path)
    db = storage.connect(path)
    rows = (("ranked", 1, 3, 1200), ("ranked", 5, 2, 800), ("ranked", 9, 5, 1500),
            ("ranked", 4, 1, 600), ("ranked", 2, 4, 2100), ("ranked", 11, 0, 250),
            ("pubs", 3, 1, 400), ("pubs", 7, 4, 900), ("pubs", 2, 2, 1100),
            ("pubs", 1, 6, 2400), ("pubs", 15, 0, 120), ("pubs", 8, 3, 1000))
    for i, (mode, place, kills, damage) in enumerate(rows):
        storage.insert_match(db, {"ended_at": f"2026-11-{20 + i // 6:02d} {10 + i % 6:02d}:00:00",
                                  "mode": mode, "placement": place, "kills": kills, "damage": damage,
                                  "player_name": "测试玩家", "needs_review": 0})
    data = panel_charts.mode_kd(storage.all_matches(db, ["测试玩家"]))
    out[f"排位 KD {data['ranked']['numbers']['kd']}（15 杀 / 5 死，手算 3.00）"] = (
        data["ranked"]["numbers"]["kd"] == "3.00")
    out[f"匹配 KD {data['pubs']['numbers']['kd']}（16 杀 / 5 死，手算 3.20）"] = (
        data["pubs"]["numbers"]["kd"] == "3.20")
    out["排位 6 局、匹配 6 局（分开统计，不混）"] = (
        data["ranked"]["numbers"]["games"] == 6 and data["pubs"]["numbers"]["games"] == 6)
    out[f"场均伤害带千分位（排位 {data['ranked']['avg_damage']}，匹配 {data['pubs']['avg_damage']}）"] = (
        data["ranked"]["avg_damage"] == "1,075" and data["pubs"]["avg_damage"] == "987")
    out["两条曲线都在（伤害、KD），KD 是累计值"] = (
        bool(data["ranked"]["damage"]) and bool(data["ranked"]["kd"])
        and [p[2] for p in data["ranked"]["kd"]["points"]][:2] == ["3.00", "5.00"])
    curve = data["ranked"]["damage"]
    coords = [tuple(float(n) for n in pair.split(",")) for pair in curve["line"].split()]
    out["曲线坐标都在画布里、Y 轴刻度不超过 3 个、X 轴最多 5 个"] = (
        all(0 <= x <= curve["w"] and 0 <= y <= curve["h"] for x, y in coords)
        and len(curve["y_ticks"]) <= 3 and len(curve["x_ticks"]) == 5)
    empty = panel_charts.mode_kd([])
    out["没有对局时 KD 写「—」、不画曲线（不写 0）"] = (
        empty["all"]["numbers"]["kd"] == "—" and empty["all"]["damage"] is None)
    wins = panel_charts.mode_kd([{"mode": "ranked", "placement": 1, "kills": 4, "damage": 100,
                                  "ended_at": "2026-11-20 10:00:00", "review_note": None}])
    out[f"全是冠军（阵亡 0）不除零：KD {wins['ranked']['numbers']['kd']}"] = (
        wins["ranked"]["numbers"]["kd"] == "4.00")
    # 口径一致性（2026-12-07 自动审查）：卡片和曲线必须用同一份"能算 KD 的局"
    mixed = [
        # 冠军但没读到击杀：整局排除（不能少算一个冠军、也不能算一次阵亡）
        {"mode": "ranked", "placement": 1, "kills": None, "damage": 900, "ended_at": "2026-11-01 10:00:00",
         "review_note": None},
        # 名次读不出：排除（不能当成阵亡）
        {"mode": "ranked", "placement": None, "kills": 9, "damage": 2000, "ended_at": "2026-11-01 10:10:00",
         "review_note": None},
        {"mode": "ranked", "placement": 5, "kills": 2, "damage": 500, "ended_at": "2026-11-01 10:20:00",
         "review_note": None},
        {"mode": "ranked", "placement": 9, "kills": 3, "damage": 700, "ended_at": "2026-11-01 10:30:00",
         "review_note": None},
    ]
    data2 = panel_charts.mode_kd(mixed)
    # 只剩两局能算：2 + 3 = 5 杀，没有冠军 → 阵亡 2 → 2.50
    out[f"冠军局没读到击杀不算阵亡（KD {data2['ranked']['numbers']['kd']}，应为 2.50）"] = (
        data2["ranked"]["numbers"]["kd"] == "2.50")
    out[f"名次读不出的局不参与 KD（杀 {data2['ranked']['numbers']['kills']}，应为 5）"] = (
        data2["ranked"]["numbers"]["kills"] == "5")
    points = data2["ranked"]["kd"]["points"]
    out[f"卡片 KD 和曲线终点一致（{points[-1][2] if points else None}）"] = (
        bool(points) and points[-1][2] == data2["ranked"]["numbers"]["kd"])
    out[f"曲线只画能算 KD 的局（{data2['ranked']['kd']['n']} 个点，应为 2）"] = (
        data2["ranked"]["kd"]["n"] == 2)

    # 审稿建议改：① 窄幅小数 KD（1.50～2.00）用小数步长画出多个刻度；② 未按时间排序传入时伤害曲线仍按 ended_at 升序
    tight = [
        {"mode": "ranked", "placement": 5, "kills": 2, "damage": 900, "ended_at": "2026-11-02 10:20:00", "review_note": None},
        {"mode": "ranked", "placement": 5, "kills": 2, "damage": 300, "ended_at": "2026-11-02 10:00:00", "review_note": None},
        {"mode": "ranked", "placement": 5, "kills": 1, "damage": 1200, "ended_at": "2026-11-02 10:10:00", "review_note": None},
    ]
    tight_data = panel_charts.mode_kd(tight)
    dmg_order = [p[2] for p in tight_data["ranked"]["damage"]["points"]]
    kd_ticks = [t["label"] for t in tight_data["ranked"]["kd"]["y_ticks"]]
    out[f"KD 窄幅小数波动（1.50～2.00）自动用小数刻度（{kd_ticks}）"] = (
        2 <= len(kd_ticks) <= 3 and any("." in lb for lb in kd_ticks))
    out[f"未按时间排序传入时伤害曲线仍按 ended_at 升序排列（{dmg_order}）"] = (
        dmg_order == ["300", "1200", "900"])

    # 页面：这个库就是我上面造的那 12 局（app 的 DB 还是它），用 test_client 渲染
    # 注意 session["account"] 存的是账号 **id**（数字），不是名字——存名字会退回"最近玩过的那个账号"
    panel_app.app.config.update(DB=path)
    mine = next(a["id"] for a in storage.accounts(db) if "测试玩家" in a["raw"])
    client = panel_app.app.test_client()
    with client.session_transaction() as s:
        s["account"] = mine
    page = client.get("/stats?range=all").get_data(as_text=True)
    card = combat_card(page)
    mode_labels = re.findall(r'>([^<>]+)</a>', re.search(r'aria-label="模式">(.*?)</div>', page, re.S).group(1))
    out["个人统计默认显示当前排位模式，不再把排位和匹配拆成两列"] = (
        "排位 / 匹配分开看" not in page and "stats-kd-row" not in page
        and mode_labels == ["排位", "匹配", "外卡", "自定义", "其他"]
        and 'data-combat-stat="games"' in card and "3.00" in card and "1,075" in card
        and "3.20" not in card)
    out["总览三条曲线（K/D、伤害、平均击倒伤害）带 Dot、网格和悬浮提示，游玩局数日历热力图在统计卡和曲线之间"] = (
        all(f'<div class="chart-title">{title}</div>' in card for title in ("K/D", "伤害", "平均击倒伤害"))
        and '<div class="chart-title">游玩局数' in card
        and card.count('class="chart-box"') >= 2
        and all(f"combat-series-{i}" in card for i in range(3))
        and 'class="combat-dot"' in card and 'class="chart-grid-line"' in card
        and 'class="chart-tip"' in card and 'data-combat-chart="line"' in card
        and 'class="play-calendar"' in card and 'class="cal-weeks"' in card
        and 'class="cal-weekdays"' in card and 'class="cal-months"' in card
        and " ".join(re.sub(r"<[^>]+>", " ", re.search(
            r'<div class="cal-weekdays"[^>]*>(.*?)</div>', card, re.S).group(1)).split()) == "Mon Wed Fri"
        and "不在筛选范围" not in re.search(r'<div class="cal-legend"[^>]*>(.*?)</div>', card, re.S).group(1)
        and "0 局" not in re.search(r'<div class="cal-legend"[^>]*>(.*?)</div>', card, re.S).group(1)
        and re.search(r'<div class="cal-legend"[^>]*>(.*?)</div>', card, re.S).group(1).count('cal-swatch') == 4
        and 'class="cal-cell' in card and 'combat-dot-active' in card
        and 'class="combat-points"' in card and "combat-histogram" not in card
        and card.find('class="combat-stat-grid"') < card.find('class="play-calendar"')
        < card.find('class="combat-chart-grid"')
        and card.count('class="chart-axis"') >= 2 and "stat-sub" not in card and "近期生存" not in card)
    out["组队统计仍保留全部模式选项，个人统计没有"] = (
        "全部" not in mode_labels
        and ">全部</a>" in client.get("/stats?view=team&range=all").get_data(as_text=True))
    out["完整表格页不重复摆总览"] = (
        'id="h-combat"' not in client.get("/stats/weapons?range=all").get_data(as_text=True))

    # 外卡对局：4 局 1 次吃鸡，击杀 6+3+2+1=12，阵亡 3 → KD 4.00，场均伤害 (1800+900+600+300)/4 = 900
    wild_rows = (("wildcard", 1, 6, 1800), ("wildcard", 4, 3, 900),
                 ("wildcard", 7, 2, 600), ("wildcard", 10, 1, 300))
    for i, (mode, place, kills, damage) in enumerate(wild_rows):
        storage.insert_match(db, {"ended_at": f"2026-11-25 1{i}:00:00", "mode": mode, "placement": place,
                                  "kills": kills, "damage": damage, "player_name": "测试玩家", "needs_review": 0})
    storage.insert_match(db, {"ended_at": "2026-11-25 18:00:00", "mode": "other", "placement": 5,
                              "kills": 2, "damage": 500, "player_name": "测试玩家", "needs_review": 0})
    data_wild = panel_charts.mode_kd(storage.all_matches(db, ["测试玩家"]))
    out[f"外卡 mode_kd 统计与曲线正确（KD {data_wild['wildcard']['numbers']['kd']}，均伤 {data_wild['wildcard']['avg_damage']}）"] = (
        data_wild["wildcard"]["name"] == "外卡"
        and data_wild["wildcard"]["numbers"]["kd"] == "4.00"
        and data_wild["wildcard"]["numbers"]["games"] == 4
        and data_wild["wildcard"]["avg_damage"] == "900"
        and bool(data_wild["wildcard"]["damage"]) and bool(data_wild["wildcard"]["kd"]))
    page_wild_only = client.get("/stats?range=all&mode=wildcard").get_data(as_text=True)
    wild_card = combat_card(page_wild_only)
    out["选中外卡模式时只显示外卡自己的总场数、KD、均伤和曲线"] = (
        "排位 / 匹配分开看" not in page_wild_only and "stats-kd-row" not in page_wild_only
        and 'data-combat-stat="games"' in wild_card and "4.00" in wild_card and "900" in wild_card
        and ">4<" in wild_card)
    page_ranked_only = client.get("/stats?range=all&mode=ranked").get_data(as_text=True)
    page_other_only = client.get("/stats?range=all&mode=other").get_data(as_text=True)
    out["选中排位只显示排位，选中其他也显示当前模式而不是空 KD 模块"] = (
        "3.00" in combat_card(page_ranked_only) and 'id="h-combat"' in page_other_only
        and "排位 / 匹配分开看" not in page_ranked_only)
    storage.insert_match(db, {"ended_at": "2026-11-25 19:00:00", "mode": "custom", "placement": 4,
                              "kills": 5, "damage": 1111, "player_name": "测试玩家", "needs_review": 0})
    data_custom = panel_charts.mode_kd(storage.all_matches(db, ["测试玩家"]))
    custom = client.get("/stats?range=all&mode=custom").get_data(as_text=True)
    custom_card = combat_card(custom)
    ranked_after_custom = combat_card(client.get("/stats?range=all").get_data(as_text=True))
    out["自定义单独筛选，不混入排位，mode_kd 与总览卡片口径正确"] = (
        data_custom["custom"]["name"] == "自定义"
        and data_custom["custom"]["numbers"]["kd"] == "5.00"
        and data_custom["custom"]["avg_damage"] == "1,111"
        and 'data-combat-stat="games"' in custom_card and "5.00" in custom_card and "1,111" in custom_card
        and 'id="radar-card"' not in custom
        and "3.00" in ranked_after_custom and "1,111" not in ranked_after_custom)
    mid = storage.insert_match(db, {"ended_at": "2026-11-25 20:00:00", "mode": "ranked", "placement": 3,
                                    "player_name": "测试玩家", "account_id": mine, "rp_delta": 42,
                                    "rank_tier": "钻石", "rank_division": "II"})
    saved = client.post(f"/matches/{mid}/update", data={
        "token": panel_app.app.config["TOKEN"], "mode": "custom", "placement": "3", "rp_delta": "42",
        "map": "世界尽头", "next": "/matches"})
    edited = storage.get_match(db, mid)
    out["手动改为自定义，保留地图和名次，清除排位数据"] = (
        saved.status_code == 302 and edited["mode"] == "custom" and edited["placement"] == 3
        and edited["map"] == "世界尽头" and edited["rp_delta"] is None and edited["rank_tier"] is None
        and edited["rank_division"] is None)
    db.close()
    return out


def detail_checks():
    """第二批详细统计的纯函数口径：击倒伤害、纪录、时段、队友占比和三项队友摘要。"""
    def row(i, stamp, **fields):
        return {"match_id": i, "ended_at": stamp, "mode": "ranked", "legend": "恶灵", "map": "世界尽头",
                "placement": None, "kills": None, "assists": None, "knockdowns": None, "damage": None,
                "survival_time": None, "rp_delta": None, "review_note": None, **fields}

    knock_rows = [
        row(1, "2026-10-01 10:00:00", damage=400, knockdowns=2),
        row(2, "2026-10-01 10:30:00", damage=300, knockdowns=1),
        row(3, "2026-10-01 11:00:00", damage=600, knockdowns=0),
        row(4, "2026-10-01 11:30:00", damage=200),
        row(5, "2026-10-01 12:00:00", damage=100, knockdowns=1),
    ]
    combat_rows = [
        row(1, "2026-10-01 10:00:00", placement=1, kills=3, damage=900, knockdowns=2),
        row(2, "2026-10-01 11:00:00", placement=5, kills=1, damage=600, knockdowns=1),
    ]
    combat = panel_charts.combat_summary(combat_rows)
    per_knock = panel_charts.damage_per_knockdown(knock_rows)
    knock_curve = panel_charts.damage_per_knockdown_series(knock_rows)
    calendar_today = date(2026, 10, 3)
    calendar_rows = [
        row(1, "2026-09-25 10:00:00"), row(2, "2026-09-25 11:00:00"),
        row(3, "2026-09-30 12:00:00"), row(4, "2026-10-03 09:00:00"),
        row(5, "2025-01-01 10:00:00"),  # 超出近一年，不计入
    ]
    calendar_all = panel_charts.play_calendar(calendar_rows, "all", today=calendar_today)
    custom_key = "2026-09-25~2026-09-30"
    calendar_custom = panel_charts.play_calendar(calendar_rows, custom_key, today=calendar_today)
    calendar_long = panel_charts.play_calendar(calendar_rows, "2024-01-01~2026-09-30", today=calendar_today)
    calendar_today_only = panel_charts.play_calendar(
        [row(1, "2026-10-03 10:00:00")], "today", today=calendar_today)
    calendar_recent = panel_charts.play_calendar(
        [row(1, "2026-09-25 10:00:00"), row(2, "2026-09-30 12:00:00")], "30", today=calendar_today)
    calendar_year_end = panel_charts.play_calendar(
        [row(1, "2026-12-27 10:00:00")], "all", today=date(2026, 12, 28))
    dense_rows = [row(i, f"{datetime(2026, 1, 1) + timedelta(days=i):%Y-%m-%d} 10:00:00",
                      placement=5, kills=1, damage=100 + i) for i in range(80)]
    dense = panel_charts.combat_summary(dense_rows)

    def cal_cell(cal, day):
        return next(c for week in cal["weeks"] for c in week if c["date"] == day.isoformat())
    legend_rows, legend_missing = panel_charts.legend_table([
        row(1, "2026-10-01 10:00:00", legend="恶灵", placement=1, kills=2, damage=600, knockdowns=2, rp_delta=20),
        row(2, "2026-10-01 11:00:00", legend=None, rp_delta=-10),
        row(3, "2026-10-01 12:00:00", legend="恶灵", placement=3, kills=1, damage=300, knockdowns=1, rp_delta=-5),
    ])
    records = panel_charts.personal_records([
        row(1, "2026-10-01 10:00:00", damage=500, kills=2, assists=1, knockdowns=2,
            survival_time=300, rp_delta=20, legend="恶灵", map="世界尽头"),
        row(2, "2026-10-01 11:00:00", damage=800, kills=4, assists=3, knockdowns=3,
            survival_time=600, rp_delta=-10, legend="罗芭", map="奥林匹斯"),
    ])
    time_data = panel_charts.time_of_day_stats([
        row(1, "2026-10-01 01:00:00", placement=5, kills=1, damage=100, rp_delta=20),
        row(2, "2026-10-01 13:00:00", placement=1, kills=2, damage=200, rp_delta=-10),
        row(3, "2026-10-01 23:00:00", placement=10, kills=0, damage=300),
    ])
    team_rows = [
        row(1, "2026-10-01 10:00:00", damage=100, kills=1),
        row(2, "2026-10-01 11:00:00", damage=200, kills=3),
        row(3, "2026-10-01 12:00:00", damage=50, kills=0),
    ]
    team_mates = [
        {"match_id": 1, "name": "甲", "player_id": "1", "damage": 300, "kills": 2},
        {"match_id": 1, "name": "乙", "player_id": "2", "damage": 100, "kills": 0},
        {"match_id": 2, "name": "甲", "player_id": "1", "damage": 100, "kills": 1},
        {"match_id": 2, "name": "甲", "player_id": "1", "damage": 500, "kills": 9},  # 同局重复只留一份
        {"match_id": 3, "name": "甲", "player_id": "1", "damage": 200, "kills": 3},
    ]
    shares = panel_charts.teammate_shares(team_rows, team_mates)
    mates_table = panel_charts.teammate_table(team_rows, team_mates)
    picks_rows = [
        row(1, "2026-10-01 10:00:00", placement=5, kills=3, damage=900, rp_delta=10),
        row(2, "2026-10-01 11:00:00", placement=6, kills=2, damage=700, rp_delta=15),
        row(3, "2026-10-01 12:00:00", placement=7, kills=1, damage=400),
        row(4, "2026-10-01 13:00:00", placement=1, kills=5, damage=1200, rp_delta=-30),
        row(5, "2026-10-01 14:00:00", placement=10, kills=0, damage=200, rp_delta=-5),
        row(6, "2026-10-01 15:00:00", placement=2, kills=4, damage=1000, rp_delta=20),
        row(7, "2026-10-01 16:00:00", placement=9, kills=1, damage=300, rp_delta=-10),
    ]
    picks_mates = [
        {"match_id": 1, "name": "乙", "player_id": "b", "damage": 100, "kills": 1},
        {"match_id": 2, "name": "乙", "player_id": "b", "damage": 200, "kills": 2},
        {"match_id": 3, "name": "乙", "player_id": "b", "damage": 300, "kills": 3},
        {"match_id": 4, "name": "丙", "player_id": "c", "damage": 1500, "kills": 8},
        {"match_id": 5, "name": "丙", "player_id": "c", "damage": 800, "kills": 5},
        {"match_id": 6, "name": "丙", "player_id": "c", "damage": 200, "kills": 1},
        {"match_id": 7, "name": "丙", "player_id": "c", "damage": 900, "kills": 6},
    ]
    picks_table = panel_charts.teammate_table(picks_rows, picks_mates)
    picks = panel_charts.teammate_highlights(picks_table)
    return {
        "总览五项数字和三条曲线按当前模式汇总":
            (combat["games"], combat["kd"]["kd"], combat["numbers"]["avg_damage"],
             combat["knockdown_damage"]["text"], combat["numbers"]["wins"]) == (2, "4.00", "750", "500.0", 1)
            and combat["charts"]["kd"]["n"] == 2 and combat["charts"]["damage"]["n"] == 2
            and combat["charts"]["knockdown_damage"]["n"] == 2,
        "游玩局数日历热力图固定 53 周 × 7 天（行按 Sun 到 Sat，左侧只标 Mon / Wed / Fri，月份用英语简称），有局深浅分级、没玩为 0、筛选外为淡斜线":
            len(calendar_all["weeks"]) == 53 and all(len(week) == 7 for week in calendar_all["weeks"])
            and calendar_all["weekdays"] == ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
            and calendar_all["months"][0]["label"] == "Oct"
            and {"Jan", "Oct", "Dec"} <= {m["label"] for m in calendar_all["months"]}
            and sum(c["state"] == "void" for week in calendar_all["weeks"] for c in week) == 6
            and calendar_all["start"] == (calendar_today - timedelta(days=364)).isoformat()
            and cal_cell(calendar_all, date(2026, 9, 25))["games"] == 2
            and cal_cell(calendar_all, date(2026, 9, 25))["level"] == 4
            and cal_cell(calendar_all, date(2026, 9, 30))["games"] == 1
            and cal_cell(calendar_all, date(2026, 9, 26))["state"] == "empty"
            and calendar_all["total"] == 4 and calendar_all["max"] == 2
            and cal_cell(calendar_custom, date(2026, 9, 24))["state"] == "out"
            and cal_cell(calendar_custom, date(2026, 9, 26))["state"] == "empty"
            and cal_cell(calendar_custom, date(2026, 10, 1))["state"] == "void",
        "日历筛选范围大于一年时只显示近一年；今天和近 30 局按各自的首末日期标出范围外":
            calendar_long["start"] == (date(2026, 9, 30) - timedelta(days=364)).isoformat()
            and not any(c["state"] == "out" for week in calendar_long["weeks"] for c in week)
            and cal_cell(calendar_today_only, date(2026, 10, 2))["state"] == "out"
            and cal_cell(calendar_today_only, date(2026, 10, 3))["games"] == 1
            and cal_cell(calendar_recent, date(2026, 9, 24))["state"] == "out"
            and cal_cell(calendar_recent, date(2026, 9, 26))["state"] == "empty",
        "日历从 12 月底开始时，首个月只剩不到 3 周就不标它，避免和 1 月叠在一起":
            calendar_year_end["months"][0]["label"] == "Jan"
            and len(calendar_year_end["months"]) == 12
            and all(b["col"] - a["col"] >= 3
                    for a, b in zip(calendar_year_end["months"], calendar_year_end["months"][1:])),
        "折线数据点超过 32 个时 Dot 只画等距抽样，保留首尾且悬停仍可看每一局":
            len(dense["charts"]["kd"]["points"]) == 80
            and len(dense["charts"]["kd"]["dot_indexes"]) == 32
            and dense["charts"]["kd"]["dot_indexes"][0] == 0
            and dense["charts"]["kd"]["dot_indexes"][-1] == 79
            and len(dense["charts"]["damage"]["dot_indexes"]) == 32
            and len(knock_curve["dot_indexes"]) == 3,
        "传奇数据也按平均击倒伤害口径补指标，RP 用累计值，并统计没认出传奇的局":
            legend_rows[0]["damage_per_knockdown"] == "300.0"
            and legend_rows[0]["samples"]["knockdowns"] == 2 and legend_rows[0]["rp_total"] == "+15"
            and legend_missing == 1,
        "平均击倒伤害 = 合计伤害 ÷ 合计击倒，并画出每局变化曲线":
            (per_knock["value"], per_knock["text"], per_knock["games"]) == (200.0, "200.0", 3)
            and knock_curve["n"] == 3 and knock_curve["last"] == "100.0" and len(knock_curve["dots"]) == 3,
        "个人纪录取当前范围最大值，副文本是传奇-地图和日期（不显示模式）":
            {r["label"]: r["value"] for r in records} == {
                "最高伤害": "800", "最多击杀": "4", "最多助攻": "3", "最多击倒": "3",
                "最长生存": "10:00", "最高单局 RP": "+20",
            } and records[0]["sub"] == "罗芭-奥林匹斯 2026-10-01",
        "时段图按 00–23 每小时一个节点，KD/伤害/RP 折线和局数柱共用这一组点":
            len(time_data["hours"]) == 24
            and [(p["hour"], p["games"], p["damage_text"], p["kd_text"], p["rp_text"]) for p in time_data["hours"] if p["games"]]
            == [(1, 1, "100", "1.00", "+20"), (13, 1, "200", "2.00", "−10"), (23, 1, "300", "0.00", "—")]
            and time_data["hours"][0]["kd"] is None and time_data["hours"][0]["rp"] is None
            and len(time_data["charts"]["kd"]["dots"]) == 3
            and 2 <= len(time_data["charts"]["kd"]["y_ticks"]) <= 3
            and len(time_data["charts"]["games"]["bars"]) == 3
            and [b["hour"] for b in time_data["charts"]["games"]["bars"]] == [1, 13, 23]
            and len(time_data["charts"]["rp"]["dots"]) == 2,
        "你和队友占比按同一局去重后合计；同一个人读两次不翻倍":
            shares["damage"]["games"] == 3 and shares["damage"]["you"] == 350 and shares["damage"]["mates"] == 700
            and shares["damage"]["text"] == "33%" and shares["damage"]["mate_text"] == "67%"
            and shares["kills"]["text"] == "40%" and shares["kills"]["mate_text"] == "60%",
        "常一起玩的队友算出成对样本的场均伤害和 KD，标记较高的一方，原有占比计算仍保留":
            (next(m for m in mates_table if m["name"] == "甲")["avg_damage_you"],
             next(m for m in mates_table if m["name"] == "甲")["avg_damage_mate"]) == ("117", "200")
            and next(m for m in mates_table if m["name"] == "甲")["damage_best"] == "mate"
            and next(m for m in mates_table if m["name"] == "甲")["you_damage_share"]["text"] == "37%"
            and next(m for m in mates_table if m["name"] == "甲")["you_kill_share"]["text"] == "40%"
            and next(m for m in picks_table if m["name"] == "丙")["avg_damage_you"] == "675"
            and next(m for m in picks_table if m["name"] == "丙")["avg_damage_mate"] == "850"
            and next(m for m in picks_table if m["name"] == "丙")["damage_best"] == "mate"
            and next(m for m in picks_table if m["name"] == "丙")["kd_you"] == "3.33"
            and next(m for m in picks_table if m["name"] == "丙")["kd_mate"] == "6.67"
            and next(m for m in picks_table if m["name"] == "丙")["kd_best"] == "mate",
        "五项队友摘要：最常一起打（丙）、上分最多（乙 +25）、掉分最多（丙 −25）、最 Carry（丙）、躺赢（乙）":
            picks["most"]["name"] == "丙" and picks["gain"]["name"] == "乙"
            and picks["gain"]["rp_total"] == "+25" and picks["loss"]["name"] == "丙"
            and picks["loss"]["rp_total"] == "−25" and picks["carry"]["name"] == "丙"
            and picks["carried"]["name"] == "乙"
            and picks["carry"]["you_damage_share"]["text"] == "44%"
            and picks["carry"]["you_kill_share"]["text"] == "33%"
            and picks["carried"]["you_damage_share"]["text"] == "77%"
            and picks["carried"]["you_kill_share"]["text"] == "50%",
    }


def main():
    print("数据页：常一起玩的队友、传奇统计、传奇组合、和队友一起的 RP 走势")
    path = new_db("stats")
    panel_app.app.config.update(DB=path, TESTING=True)
    conn = storage.connect(path)
    main_id = next(a["id"] for a in storage.accounts(conn) if "ImperialHzd" in a["raw"])
    rows = storage.all_matches(conn, ["ImperialHzd"])
    conn.close()
    client = panel_app.app.test_client()
    with client.session_transaction() as s:
        s["account"] = main_id  # 大号（没选时默认看最近玩过的小号）
    recent = client.get("/stats?view=team&range=30").get_data(as_text=True)  # 组队统计的近 30 局
    cards = client.get("/stats?range=all").get_data(as_text=True)  # 个人统计
    team_cards = client.get("/stats?view=team&range=all").get_data(as_text=True)  # 组队统计
    team_today = client.get("/stats?view=team&range=today").get_data(as_text=True)  # 有历史对局、今天空范围
    default_stats = client.get("/stats").get_data(as_text=True)
    mates_detail = client.get("/stats/mates?range=all").get_data(as_text=True)
    legends_detail = client.get("/stats/legends?range=all").get_data(as_text=True)
    everything = mates_detail + legends_detail
    recent_mates = client.get("/stats/mates?range=30").get_data(as_text=True)
    overview_all = client.get("/?range=all").get_data(as_text=True)
    overview_ranked = client.get("/?range=all&mode=ranked").get_data(as_text=True)
    overview_pubs = client.get("/?range=all&mode=pubs").get_data(as_text=True)
    overview_wild = client.get("/?range=all&mode=wildcard").get_data(as_text=True)
    overview_other = client.get("/?range=all&mode=other").get_data(as_text=True)
    overview_custom_redirect = client.get("/?from=2026-11-01&to=2026-11-05&mode=wildcard")
    stats_wild = client.get("/stats?range=all&mode=wildcard").get_data(as_text=True)
    stats_other = client.get("/stats?range=all&mode=other").get_data(as_text=True)
    stats_pubs = client.get("/stats?range=all&mode=pubs").get_data(as_text=True)
    stats_ranked = client.get("/stats?range=all&mode=ranked").get_data(as_text=True)
    stats_all = client.get("/stats?range=all").get_data(as_text=True)
    # 战绩页也用同一套模式筛选（排位 / 匹配 / 外卡 / 其他），SQL 里的筛选在 storage._where。
    # 每页 20 局、这个夹具 48 局，所以看"共 N 局"那个总数，不看当前页的行数
    matches_total = {}
    for key in (None, "ranked", "pubs", "wildcard", "other"):
        html = client.get("/matches?range=all" + (f"&mode={key}" if key else "")).get_data(as_text=True)
        found = re.search(r"共\s*(\d+)\s*局", html) or re.search(r'data-total="(\d+)"', html)
        matches_total[key] = int(found[1]) if found else len(re.findall(r'<tr id="m\d+"', html))
    with panel_app.app.test_request_context("/"):
        all_rows = storage.all_matches(panel_app.db())
        mode_counts = {key: len(panel_ranges.mode_rows(all_rows, key))
                       for key in (None, "ranked", "pubs", "wildcard", "other")}
        br_order = panel_ranges.mode_scope(all_rows, "30", "wildcard")[0]  # 近 30 局先筛模式再取
    unknown = client.get("/stats/x").status_code
    nav = re.findall(r'<nav class="nav".*?</nav>', recent, re.S)[0]

    liang, bai = cells(everything, "阿亮亮"), cells(everything, "小白")
    ref = panel_charts.group_numbers(rows)
    stat_values = {s["label"]: s["value"] for s in panel_charts.stat_cards(rows)}
    legends = table_rows(legends_detail, "legend-data-table")

    # 别的账号："全部账号"时小号的局也算；只看小号时没有大号的队友
    everyone = panel_app.app.test_client()
    with everyone.session_transaction() as s:
        s["account"] = "all"
    all_accounts = everyone.get("/stats/mates?range=all").get_data(as_text=True)

    # 没有对局、没有一起打过 2 局的队友
    empty_path = FOLDER / "empty.db"
    storage.connect(empty_path).close()
    panel_app.app.config["DB"] = empty_path
    empty = panel_app.app.test_client().get("/stats").get_data(as_text=True)
    lonely_path = FOLDER / "lonely.db"
    conn = storage.connect(lonely_path)
    storage.save_teammates(conn, storage.insert_match(conn, {"ended_at": "2026-10-01 20:00:00", "mode": "ranked", "legend": "恶灵"}),
                           [{"slot": "left", "name": "路人", "player_id": "333"}])
    conn.close()
    panel_app.app.config["DB"] = lonely_path
    panel_app.app.test_client().get("/stats").get_data(as_text=True)
    lonely_team = panel_app.app.test_client().get("/stats?view=team").get_data(as_text=True)
    lonely_mates = panel_app.app.test_client().get("/stats/mates").get_data(as_text=True)
    # 卡片最多列 5 行：7 个传奇各 1 局
    many_path = FOLDER / "many.db"
    many_path.unlink(missing_ok=True)
    conn = storage.connect(many_path)
    seven = ["恶灵", "命脉", "直布罗陀", "罗芭", "寻血猎犬", "沃特森", "希尔"]
    for i, name in enumerate(seven):
        storage.insert_match(conn, {"ended_at": f"2026-10-01 {10 + i}:00:00", "mode": "ranked", "legend": name, "placement": i + 1})
    conn.close()
    panel_app.app.config["DB"] = many_path
    many = panel_app.app.test_client().get("/stats").get_data(as_text=True)
    many_full = panel_app.app.test_client().get("/stats/legends").get_data(as_text=True)
    combos = combo_checks()
    detail = detail_checks()
    panel_app.app.config["DB"] = path

    # 六个一起打过 2 局的队友：组队页卡片默认只列 4 个，查看更多页列全部
    team_many_path = FOLDER / "team_many.db"
    team_many_path.unlink(missing_ok=True)
    conn = storage.connect(team_many_path)
    for j in range(6):
        for k in range(2):
            mid = storage.insert_match(conn, {
                "player_name": "ManyMates", "mode": "ranked", "placement": 3, "kills": 1, "damage": 400,
                "ended_at": f"2026-10-01 {10 + j:02d}:0{k}:00"})
            storage.save_teammates(conn, mid, [{"slot": "left", "name": f"好友{j + 1}", "player_id": f"90{j}"}])
    storage.answer_name(conn, "ManyMates")
    conn.close()
    panel_app.app.config["DB"] = team_many_path
    team_many_client = panel_app.app.test_client()
    team_many_card = team_many_client.get("/stats?view=team&range=all").get_data(as_text=True)
    team_many_detail = team_many_client.get("/stats/mates?range=all").get_data(as_text=True)
    panel_app.app.config["DB"] = path
    mate_merge = mate_merge_checks()

    def ov_stat_values(html):
        return dict(re.findall(
            r'<div class="card stat">\s*<div class="label">([^<]+)</div>\s*<div class="stat-value num"[^>]*>([^<]+)</div>',
            html, re.S))

    def ov_legend_names(html):
        sec = re.search(r'<section class="card legend-card".*?</section>', html, re.S)
        return re.findall(r'<span class="legend-name[^"]*">.*?</span>([^<]+)</span>', sec[0], re.S) if sec else []

    overview_mode_ok = all(
        ov_stat_values(page) == {s["label"]: s["value"] for s in panel_charts.stat_cards(panel_ranges.mode_rows(rows, key))}
        for key, page in ((None, overview_all), ("ranked", overview_ranked), ("pubs", overview_pubs),
                          ("wildcard", overview_wild), ("other", overview_other)))
    overview_legend_ok = (
        ov_legend_names(overview_pubs) == ["恶灵"]
        and set(ov_legend_names(overview_wild)) == {"罗芭", "寻血猎犬"}
        and ov_legend_names(overview_other) == ["命脉"])
    overview_ranked_scope_tags = all(
        page.count('<span class="scope-tag">仅排位</span>') == 3
        for page in (overview_all, overview_wild, overview_pubs))

    checks = {
        "导航按总览、战绩、录像、数据、开箱、电竞、工具、反馈、设置排序":
            re.findall(r'class="nav-label">([^<]+)</span>', nav) == ["总览", "战绩", "录像", "数据", "开箱", "电竞", "工具", "反馈", "设置"],
        "数据页打开时侧边栏「数据」分组是当前分组，二级入口选中当前分类":
            'class="nav-group current" data-nav-group="stats"' in nav and active_sub(recent) == ["组队统计"],
        "左侧「数据」下有个人统计、组队统计、全体玩家、历史赛季四个二级入口，顶部不再重复摆标签":
            [re.sub(r"<[^>]+>", " ", a).strip() for a in re.findall(r'<li><a .*?</a></li>', side_data_group(cards), re.S)]
            == ["个人统计", "组队统计", "全体玩家", "历史赛季"]
            and all(f'href="{href}"' in side_data_group(cards) for href in ("/stats", "/stats?view=team", "/stats?view=all", "/seasons"))
            and "stats-tabs" not in cards and "stats-tabs" not in team_cards
            and active_sub(cards) == ["个人统计"],
        "组队统计二级入口选中，范围与模式切换仍留在组队统计":
            active_sub(team_cards) == ["组队统计"]
            and 'class="nav-group current" data-nav-group="stats"' in side_data_group(team_cards)
            and link_has(team_cards, "/stats", view="team")
            and link_has(team_cards, "/stats", view="team", range="all")
            and link_has(team_cards, "/stats", view="team", range="all", mode="ranked"),
        "组队统计空范围提示里的链接也保留组队状态":
            "range-empty-links" in team_today and link_has(team_today, "/stats", view="team", range="all"),
        "分类分流：个人统计只有个人统计卡片，组队统计只有组队统计卡片":
            all(f'id="{heading}"' in cards for heading in ("h-combat", "h-records", "h-maps", "h-time", "h-weapons", "h-legends"))
            and all(f'id="{heading}"' not in cards for heading in ("h-mate-picks", "h-mates", "h-combos"))
            and 'id="h-shares"' not in cards and 'id="h-shares"' not in team_cards
            and all(f'id="{heading}"' in team_cards for heading in ("h-mate-picks", "h-mates", "h-combos"))
            and all(f'id="{heading}"' not in team_cards for heading in ("h-combat", "h-records", "h-maps", "h-time", "h-weapons", "h-legends")),
        "所有卡片标题都带范围后缀（默认本赛季也写「· 本赛季」），时段说明字段和数据表已移除":
            all(f"{title} · 本赛季" in default_stats for title in (
                "六维图", "总览", "地图统计", "传奇统计", "最常用武器", "个人纪录", "时段表现"))
            and "按对局结束时间（本机时区）分到 00–23" not in default_stats
            and "时段表现 · 全部" in cards
            and all(f"{title} · 全部" in team_cards for title in ("队友摘要", "常一起玩的队友", "传奇组合"))
            and "查看每小时数据表" not in cards and 'class="time-data"' not in cards,
        "个人统计卡片按总览、六维图、地图、传奇、武器、个人纪录、其他统计的顺序排列":
            cards.find('id="h-combat"') < cards.find('id="radar-card"')
            and cards.find('id="radar-card"') < cards.find('id="h-maps"')
            and [cards.find(f'id="{heading}"') for heading in ("h-combat", "h-maps", "h-legends", "h-weapons", "h-records", "h-time")]
            == sorted(cards.find(f'id="{heading}"') for heading in ("h-combat", "h-maps", "h-legends", "h-weapons", "h-records", "h-time"))
            and cards.find("其他统计数据") < cards.find('id="h-time"'),
        "个人统计都在：5 项战斗/生存数字、3 条曲线（Dot、悬浮提示）、游玩局数日历热力图和时段图，没有近期生存和数据表":
            all(f'data-combat-stat="{key}"' in cards for key in ("games", "kd", "damage", "knockdown-damage", "wins"))
            and '<div class="stat-label">捍卫者次数</div>' in cards and "捍卫者胜率" not in cards
            and all(f'<div class="chart-title">{title}</div>' in cards for title in ("K/D", "伤害", "平均击倒伤害"))
            and '<div class="chart-title">游玩局数' in cards
            and "近期生存" not in cards and 'class="play-calendar"' in cards and 'class="cal-cell' in cards
            and 'combat-dot-active' in cards and 'class="combat-points"' in cards
            and "combat-histogram" not in cards
            and all(f"combat-series-{i}" in cards for i in range(3))
            and 'class="combat-dot"' in cards and 'class="chart-grid-line"' in cards
            and 'class="chart-tip"' in cards and 'document.querySelectorAll("[data-combat-chart]")' in cards
            and cards.count('class="chart-axis"') >= 2
            and all(f'id="time-metric-{key}"' in cards for key in ("kd", "damage", "games", "rp"))
            and "RP 变化" in cards and "查看每小时数据表" not in cards and 'class="time-data"' not in cards,
        "组队统计第一张是五项队友摘要，移除了你与队友占比":
            "你与队友占比" not in team_cards
            and "队友摘要" in team_cards
            and all(label in team_cards for label in (
                "最常一起打的队友", "上分最多的队友", "掉分最多的队友", "最 Carry 的队友", "躺赢队友"))
            and all(f'data-mate-pick="{key}"' in team_cards for key in ("most", "gain", "loss", "carry", "carried"))
            and team_cards.count('class="mate-pick"') == 5,
        "完整好友统计表列：队友 / 局数 / 捍卫者 / 场均名次 / 场均伤害(你/TA) / 场均K/D(你/TA) / RP 走势":
            all(header in everything for header in (
                '<th scope="col">队友</th>', '>局数</th>', '>捍卫者</th>', '>场均名次</th>',
                '>场均伤害(你/TA)</th>', '>场均K/D(你/TA)</th>', '>RP 走势</th>'))
            and 'class="pair-tag"' not in everything
            and "你的伤害占比" not in everything and "你的击杀占比" not in everything,
        "没有对局：显示\"还没有任何对局记录\"": "还没有任何对局记录" in empty,
        "我的数据：空页、卡片和完整表格都能手动刷新；正常页面刷新按钮与 filters 共用一行":
            all('aria-label="刷新我的数据"' in page for page in (empty, cards, team_cards, recent_mates))
            and 'class="stats-top"' not in cards and 'class="stats-top"' not in team_cards
            and all(page.index('class="filters"') < page.index('aria-label="刷新我的数据"')
                    for page in (cards, team_cards, recent_mates))
            and 'class="stats-top"' in empty,
        "个人统计的传奇数据是整宽数据表，和地图表一样合并胜率/前五率，击倒伤害列名为平均击倒伤害":
            [r[0] for r in legends] == ["罗芭"]
            and 'class="stats-table legend-data-table"' in cards
            and "胜率 / 前五率" in cards and "平均击倒伤害" in cards
            and '<th scope="col">平均击倒伤害</th>' in cards
            and '<th scope="col" class="right">平均击倒伤害</th>' in legends_detail
            and '<th scope="col" class="right">累计 RP</th>' in legends_detail
            and "场均 RP" not in legends_detail
            and "每次击倒伤害" not in cards and "每次击倒伤害" not in legends_detail,
        "组队统计第二、三张整宽横放卡片依次是常一起玩的队友、传奇组合":
            team_cards.find('id="h-mate-picks"') < team_cards.find('id="h-mates"') < team_cards.find('id="h-combos"')
            and 'class="stats-grid"' not in team_cards
            and 'id="h-weapons"' not in team_cards and 'id="h-legends"' not in team_cards,
        "常一起玩的队友卡片默认 4 人，直接显示局数、捍卫者次数、场均名次、场均伤害(你/TA)、场均K/D(你/TA)、RP 走势，没有 peek-ref":
            peek_rows(team_cards, "h-mates") == [
                ["阿亮亮", "12", "1 次", liang[3] if liang else None, "— / —", "— / —", "+89"],
                ["小白", "4", "1 次", "4.0", "— / —", "— / —", "−20"]]
            and "peek-ref" not in team_cards
            and 'class="peek-more" href="/stats/mates?range=all"' in team_cards
            and "查看更多" in team_cards,
        "传奇数据只列当前模式的传奇，不再混入其他模式":
            [r[0] for r in table_rows(stats_pubs, "legend-data-table")] == ["恶灵"]
            and [r[0] for r in table_rows(stats_wild, "legend-data-table")] == ["寻血猎犬", "罗芭"]
            and [r[0] for r in table_rows(stats_other, "legend-data-table")] == ["命脉"]
            and [r[0] for r in table_rows(stats_ranked, "legend-data-table")] == ["罗芭"],
        "常一起玩的队友右下的查看更多指向全部好友统计；传奇已经整表列出，不再有详情跳转": (
            '<a class="peek-more" href="/stats/mates?range=all">' in team_cards
            and "/stats/legends?range=all" not in cards
            and "查看更多" in team_cards),
        "默认显示 4 个队友，查看更多页列出全部 6 个且不再重复队友摘要":
            len(peek_rows(team_many_card, "h-mates")) == 4
            and len(table_rows(team_many_detail, "mates-table")) == 6
            and "查看更多" in team_many_card
            and 'id="h-mate-picks"' not in team_many_detail,
        "没有武器的范围：卡片上写明，没有链接": "这个范围里还没有记下武器" in cards and "/stats/weapons" not in cards,
        "传奇数据直接列出当前模式全部 7 个传奇（不再只列 5 行）": (
            [r[0] for r in table_rows(many, "legend-data-table")] == sorted(seven)
            and [r[0] for r in table_rows(many_full, "legend-data-table")] == sorted(seven)),
        "完整的表格返回对应二级标签并保留范围，没有顶部标签，导航里\"数据\"还是选中的": (
            back_href(mates_detail) == "/stats?view=team&range=all"
            and back_href(legends_detail) == "/stats?range=all"
            and "stats-tabs" not in everything
            and active_sub(mates_detail) == ["组队统计"]
            and active_sub(legends_detail) == ["个人统计"]),
        "完整的表格：范围按钮留在这一页，组队详情保留组队状态":
            link_has(mates_detail, "/stats/mates", view="team")
            and link_has(mates_detail, "/stats/mates", view="team", range="all")
            and link_has(legends_detail, "/stats/legends")
            and link_has(legends_detail, "/stats/legends", range="all"),
        "不认识的完整表格：404": unknown == 404,
        "没有一起打过 2 局的队友：写明，不出空表（卡片和完整的表格都是）": all(
            "还没有一起打过 2 局以上的队友" in p and "mates-table" not in p and "<table" not in p.split('id="h-mates"')[1].split("</section>")[0]
            for p in (lonely_team, lonely_mates)),
        "改了名按 ID 算同一个人（12 局），显示最近用的名字": liang is not None and liang[1] == "12"
                                                  and cells(everything, "阿亮") is None and cells(everything, "阿 亮") is None,
        "鼠标停在名字上能看到 ID": 'title="ID 111"' in everything,
        "没有 ID 的行按名字对上 ID；同一局读出两次只算一次（小白 4 局）": bai is not None and bai[1] == "4",
        "只一起打过 1 局的不列": cells(everything, "路人") is None,
        "队友表下只有一句提示（悬停看 ID），没有别的说明": re.findall(r'<p class="stats-note">(.*?)</p>', mates_detail, re.S)
                                                 == ["*将鼠标停在队友名字上可以看到ID"],
        "没有可列的队友时不显示这句提示": "将鼠标停在队友名字上可以看到ID" not in lonely_team
                                  and "将鼠标停在队友名字上可以看到ID" not in lonely_mates,
        "捍卫者只显示冠军次数，不显示比例（阿亮那 12 局有 1 次冠军）": liang is not None and liang[2] == "1 次",
        "队友的 RP 走势累计只算排位局（小白 4 局里只有 1 局排位 −20）": bai is not None and bai[-1] == "−20",
        "队友的场均名次不算没读到名次的局（小白：1、3、8 → 4.0）": bai is not None and bai[3] == "4.0",
        "近 30 局：前 12 局的队友不在里面": cells(recent_mates, "阿亮亮") is None and cells(recent_mates, "小白") is not None
                                         and [r[0] for r in peek_rows(recent, "h-mates")] == ["小白"],
        "完整好友统计表不再放所有对局参照行，组队统计也不再显示 peek-ref；总览统计不变":
            cells(everything, "所有对局") is None
            and "peek-ref" not in team_cards
            and stat_values["场均名次"] == ref["avg_place"]
            and f">{stat_values['场均伤害']}<" in overview_all,
        "传奇统计标题不带副文本，不显示没认出传奇的局数、每项样本局数和表下说明":
            '<h2 id="h-legends">传奇统计' in legends_detail
            and "另有 1 局没认出传奇" not in legends_detail
            and "每项按各自读到的局计算" not in legends_detail
            and "stats-sub" not in legends_detail.split('id="h-legends"')[1].split("</section>")[0]
            and "stats-note" not in legends_detail.split('id="h-legends"')[1].split("</section>")[0],
        "读不到写\"—\"不写 0：恶灵都是匹配，没有 RP": table_rows(stats_pubs, "legend-data-table")[0][7].startswith("—"),
        "恶灵的场均击杀不算没读到的局（5、2 → 3.5）": table_rows(stats_pubs, "legend-data-table")[0][5].startswith("3.5"),
        "只看大号时没有小号的队友": "小黑" not in everything,
        "\"全部账号\"时算上小号的局（小白 5 局）": (cells(all_accounts, "小白") or [None, None])[1] == "5",
        "传奇组合：没有认出全队传奇的局时写明": "还没有认出全队传奇的对局" in lonely_team,
        "没有可列的队友时也没有 RP 走势的大图": "h-curves" not in lonely_mates,
        "个人统计的模式筛选只留排位、匹配、外卡、自定义、其他，没有全部":
            re.findall(r">([^<>]+)</a>", re.findall(r'aria-label="模式">(.*?)</div>', stats_wild, re.S)[0])
            == ["排位", "匹配", "外卡", "自定义", "其他"],
        "六维图默认排位时有；选了匹配、外卡、自定义、其他时没有（不画空卡片）":
            all('id="radar-card"' in html for html in (stats_all, stats_ranked))
            and not any('id="radar-card"' in html for html in (stats_pubs, stats_wild, stats_other)),
        "总览页支持模式筛选，联动统计横栏与传奇表现，切换范围和自选日期保留 mode，且排位专属模块标示仅排位":
            re.findall(r">([^<>]+)</a>", re.findall(r'aria-label="模式">(.*?)</div>', overview_all, re.S)[0])
            == ["全部", "排位", "匹配", "外卡", "自定义", "其他"]
            and overview_mode_ok and overview_legend_ok and overview_ranked_scope_tags
            and 'href="/?range=30&amp;mode=wildcard"' in overview_wild
            and '<input type="hidden" name="mode" value="wildcard">' in overview_wild
            and overview_custom_redirect.status_code == 302
            and parse_qs(urlsplit(overview_custom_redirect.location).query) == {"range": ["2026-11-01~2026-11-05"], "mode": ["wildcard"]}
            and "RP 走势" in overview_wild and "radar" in overview_wild.lower()
            and 'data-url="/share/overview.svg?range=all"' in overview_wild,
        "按模式筛：排位、匹配、外卡、其他加起来是全部；没认出模式的那局算其他":
            sum(mode_counts[key] for key in ("ranked", "pubs", "wildcard", "other")) == mode_counts[None]
            and mode_counts["other"] == 1,
        "外卡筛选：只列出外卡的传奇（罗芭、寻血猎犬各 1 局；局数一样时按名字排）":
            [r[0] for r in table_rows(stats_wild, "legend-data-table")] == ["寻血猎犬", "罗芭"],
        "其他筛选：只列出没认出模式的传奇（命脉 1 局）":
            [r[0] for r in table_rows(stats_other, "legend-data-table")] == ["命脉"],
        "匹配筛选里没有外卡和没认出模式的传奇": [r[0] for r in table_rows(stats_pubs, "legend-data-table")] == ["恶灵"],
        "近 30 局先筛模式再取（外卡两局都在近 30 局里）": len(br_order) == mode_counts["wildcard"],
        "总览页保留 RP 走势和六维图": "RP 走势" in overview_all and "radar" in overview_all.lower(),
        "战绩页也是同一套模式筛选：排位、匹配、外卡、其他加起来是全部，没认出模式的算其他":
            sum(matches_total[key] for key in ("ranked", "pubs", "wildcard", "other")) == matches_total[None]
            and matches_total["other"] == 1 and matches_total["wildcard"] == 2,
        **mode_parity_checks(path),
        **combos,
        **curve_checks(everything, team_cards, recent_mates),
        **detail,
        **map_checks(),
        **duos_checks(),
        **mate_merge,
        **kd_checks(),
    }
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
