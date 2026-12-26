"""数据页：常一起玩的队友、传奇表现、传奇组合（panel_charts.py 的"数据页的统计"、panel/templates/stats.html）。
不用截图，不开浏览器（用 Flask 自带的测试客户端）。

- 导航里有"数据"，在"战绩"和"赛季"之间（"赛季"2026-11-01 加的）；没有对局时显示空白提示
- 两列卡片（2026-10-28）：每张先列 5 行、只放几列，点卡片打开完整的表格（/stats/<part>，范围跟着带过去，
  "← 数据"回来）；下面这些表格上的检查都在完整的表格里
- 队友按 ID 认人：改了名也算同一个人，显示用得最多的名字；没有 ID 的行（没有总结页的局）按名字对上 ID；
  同一局读出两次只算一次；只一起打过 1 局的不列；表下只有一句"*将鼠标停在队友名字上可以看到ID"（2026-10-22 用户定的）
- 队友的名次、冠军、场均 RP 是自己这几局的；RP 只算排位局，读不到的写"—"不写 0
- 传奇表现列出每个传奇（不是前 3 个 + 其他），按局数从多到少；没认出传奇的局写明几局
- 第一行"所有对局"（参照）和总览页的统计数字一样
- 范围（近 30 局 / 全部）、多账号都和总览页一样筛选
- 地图表现和战绩地图筛选对账（panel/templates/_stats_maps.html、panel/templates/matches.html）
- 和队友一起的 RP 走势（2026-11-01）：每行最后是小曲线 + 累计 RP（只算读到了 RP 的排位局，读不到的跳过不当 0；
  一起打满 5 局排位才画线）；完整表格页上面是大图（横轴是一起打的第几局，前 5 个人一人一种颜色，颜色跟着人走）

- 模板拆成了这些片段（只改其中某个片段时，run_all --quick 靠这一行认出来要跑这组）：`_stats_banner.html`、`_stats_card.html`、`_stats_cells.html`、`_stats_combos.html`、`_stats_everyone.html`、`_stats_everyone_cards.html`、`_stats_everyone_locked.html`、`_stats_everyone_tables.html`、`_stats_kd.html`、`_stats_legends.html`、`_stats_mates.html`、`_stats_tabs.html`、`_stats_weapons.html`

运行：python tests/test_stats_page.py
"""

import json
import re
import tempfile
from datetime import datetime, timedelta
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
    for i, game in enumerate(games):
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
    """一张表（mates-table / legends-table）表身的每一行：各格的文字（去掉标签、多余空白）。第一行是"所有对局"。"""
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
        pages[name + " 卡片"] = client.get("/stats?range=all").get_data(as_text=True)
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
    }


def curve_checks(everything, cards, recent_mates, ref):
    """和队友一起的 RP 走势（2026-11-01）：每行的小曲线 + 累计，完整表格页上面的大图。
    测试数据里阿亮亮 12 局排位，RP 10、9、8、7、6、5、4、10、9、8、7、6（累计 +89）；小白 4 局里只有 1 局排位（−20）。"""
    def mate_row(name):
        found = re.search(rf'<tr[^>]*>\s*<th scope="row">\s*<span class="stats-name"[^>]*>{name}</span>.*?</tr>',
                          everything.split('class="stats-table mates-table"')[-1], re.S)
        return found.group(0) if found else ""

    data = re.search(r'<script type="application/json" class="curve-data">(.*?)</script>', everything, re.S)
    chart = json.loads(data.group(1)) if data else {"n": 0, "series": []}
    liang = chart["series"][0] if chart["series"] else {"name": None, "points": []}

    # 读不到 RP 的局跳过（不当 0）、匹配不算：直接调 teammate_table
    def game(i, rp):
        return {"match_id": i, "ended_at": f"2026-10-20 {10 + i}:00:00", "rp_delta": rp, "placement": 5, "kills": 1,
                "damage": 100, "review_note": None}
    six = [game(i, rp) for i, rp in enumerate([10, None, -5, 20, None, 7, 3])]
    four = [game(10 + i, rp) for i, rp in enumerate([10, 20, 30, 40])]
    table = {m["name"]: m for m in panel_charts.teammate_table(six + four, [
        *({"match_id": r["match_id"], "name": "甲", "player_id": "1"} for r in six),
        *({"match_id": r["match_id"], "name": "乙", "player_id": "2"} for r in four)])}

    return {
        "RP 走势：读到了 RP 的排位局一局局加起来（阿亮亮 +89；小白只有 1 局排位 −20）": (
            (cells(everything, "阿亮亮") or [None])[-1] == "+89" and (cells(everything, "小白") or [None])[-1] == "−20"),
        "读不到 RP 的局跳过，不当 0（10、−5、20、7、3 → 累计 10、5、25、32、35）":
            [s["total"] for s in table["甲"]["rp_steps"]] == [10, 5, 25, 32, 35] and table["甲"]["rp_total"] == "+35",
        "一起打满 5 局排位才画线：5 局有，4 局没有（只写累计）":
            table["甲"]["spark"] is not None and table["乙"]["spark"] is None and table["乙"]["rp_total"] == "+100",
        "表里阿亮亮那一行有小曲线（大图里那种颜色），小白没有": (
            '<svg class="spark series-0"' in mate_row("阿亮亮") and "<svg" not in mate_row("小白")),
        "大图只在完整的表格页（卡片那页没有）": 'id="h-curves"' in everything and 'id="h-curves"' not in cards,
        "大图：阿亮亮一条线，横轴 12 局；鼠标停在第 i 局显示到这局的累计、这局的 RP": (
            chart["n"] == 12 and [s["name"] for s in chart["series"]] == ["阿亮亮"]
            and [p[1] for p in liang["points"]][:3] == ["+10", "+19", "+27"] and liang["points"][-1][1] == "+89"
            and liang["points"][7][2] == "+10"),
        "大图的图例：名字和累计；灰色虚线是所有对局的场均 RP": (
            re.search(r'data-hl="0"><i aria-hidden="true"></i>阿亮亮<span class="num rp-good">\+89</span>', everything) is not None
            and f'你的平均<span class="num">每局 {ref["avg_rp"]}</span>' in everything),
        "大图有给读屏软件的文字（每个人几局、累计），能用方向键逐局看":
            'aria-label="累计 RP：阿亮亮 12 局 +89；' in everything and 'tabindex="0" data-curves' in everything,
        "近 30 局：没有一起打满 5 局排位的队友时写明，不画空图": (
            "这个范围里还没有和同一名队友一起打满 5 局排位" in recent_mates and "curve-data" not in recent_mates),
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
        game(1, placement=5, kills=0, damage=0, rp_delta=0, legend="恶灵"),
        game(2, placement=6, kills=4, rp_delta=60),
        game(3, placement=10, damage=600),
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
        "地图表现按局数排序，各指标展示独立样本数并计入真实 0":
            [[unescape(cell) for cell in row] for row in summary] == [
                [map_name, "23", "+10 3 局", "75% 4 局", "25% 4 局", "300 2 局", "2.0 2 局", ""],  # 最后一格是箭头
                ["地图未知", "2", "+0 1 局", "— 0 局", "— 0 局", "0 1 局", "0.0 1 局", ""],
                [legacy_map, "1", "— 0 局", "— 0 局", "— 0 局", "— 0 局", "— 0 局", ""],
            ],
        "打开地图后，战绩两页合计与汇总一致，排除退出局和校准行":
            match_ids(first) + match_ids(second) == ids[::-1]
            and "共 23 局" in first and "共 23 局" in second
            and "校准分数" not in first + second and abandoned in match_ids(manual)
            and "校准分数" in get("/matches?range=season&mode=ranked"),
        "翻页和查看详情保留筛选，直接打开一局也按筛选后的顺序定位":
            parse_qs(urlsplit(detail_url).query) == {
                "range": ["season"], "mode": ["ranked"], "map": [map_name],
                "stats": ["1"], "page": ["2"], "open": [str(ids[0])], "detail": ["1"],
            } and match_ids(details) == ids[:3][::-1] and "收起详情" in details
            and 'class="mate-row' in boundary and match_ids(boundary) == ids[3:][::-1],
        "地图筛选能叠加赛季、模式、传奇和待确认":
            bool(history) and match_ids(get(history)) == [last]
            and match_ids(get("/matches", query_string={**query, "mode": "pubs"})) == [pubs]
            and match_ids(get("/matches", query_string={**query, "legend": "恶灵"})) == [ids[0]]
            and match_ids(get("/matches", query_string={**query, "review": "1"})) == [ids[4]],
        "地图未知同时匹配空字符串和 NULL，历史地图也能从表格打开":
            bool(unknown_target) and match_ids(get(unknown_target)) == unknown[::-1]
            and bool(href(stats_page, "旧地图 A&amp;B"))
            and "共 1 局" in get(href(stats_page, "旧地图 A&amp;B")),
        "地图表现只显示本赛季排位":
            "maps-table" in get("/stats?mode=ranked")
            and all("maps-table" not in get(f"/stats?{args}") for args in ("mode=pubs", "range=last", "range=all")),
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
    checks["样本齐全时沿用统计局数，只标注缺记录的指标"] = table_rows(alt_stats, "maps-table") == [
        [map_name, "1", "— 0 局", "100%", "100%", "9,999", "99.0", ""],
    ]
    with client.session_transaction() as session:
        session["account"] = "all"
    checks["全部账号视图不汇总地图表现"] = "maps-table" not in get("/stats")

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
    out["曲线坐标都在画布里、刻度不超过 3 个"] = (
        all(0 <= x <= curve["w"] and 0 <= y <= curve["h"] for x, y in coords) and len(curve["y_ticks"]) <= 3)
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
    out["数据页有这块、两颗 KD 都对"] = ("排位 / 匹配分开看" in page and "3.00" in page and "3.20" in page)
    out["无外卡对局时保持排位与匹配两列布局"] = (
        'class="stats-kd-row cols-2"' in page
        and re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', page) == ["排位", "匹配"])
    out["这块在筛选按钮下面（不挡着筛选）"] = page.index("排位 / 匹配分开看") > page.index("统计范围")
    out["完整表格页不重复摆这一块"] = (
        "排位 / 匹配分开看" not in client.get("/stats/weapons?range=all").get_data(as_text=True))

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
    page_3col = client.get("/stats?range=all").get_data(as_text=True)
    out["存在外卡对局时全部模式动态呈现排位、匹配与外卡三列"] = (
        'class="stats-kd-row cols-3"' in page_3col
        and "排位 / 匹配 / 外卡分开看" in page_3col
        and re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', page_3col) == ["排位", "匹配", "外卡"]
        and "4.00" in page_3col)
    page_wild_only = client.get("/stats?range=all&mode=wildcard").get_data(as_text=True)
    out["选中外卡模式时仅展示外卡单列且包含有效统计与曲线"] = (
        'class="stats-kd-row cols-1"' in page_wild_only
        and re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', page_wild_only) == ["外卡"]
        and "4.00" in page_wild_only and "外卡伤害曲线" in page_wild_only and "外卡KD 曲线" in page_wild_only)
    page_ranked_only = client.get("/stats?range=all&mode=ranked").get_data(as_text=True)
    page_other_only = client.get("/stats?range=all&mode=other").get_data(as_text=True)
    out["选中排位模式仅展示排位单列，选中其他模式不画空 KD 模块"] = (
        'class="stats-kd-row cols-1"' in page_ranked_only
        and re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', page_ranked_only) == ["排位"]
        and 'id="h-stats-kd"' not in page_other_only)
    storage.insert_match(db, {"ended_at": "2026-11-25 19:00:00", "mode": "custom", "placement": 4,
                              "kills": 5, "damage": 1111, "player_name": "测试玩家", "needs_review": 0})
    custom = client.get("/stats?range=all&mode=custom").get_data(as_text=True)
    mixed = client.get("/stats?range=all").get_data(as_text=True)
    out["自定义单独筛选，不混入排位，四种模式都有数据时分四列"] = (
        re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', custom) == ["自定义"]
        and "5.00" in custom and 'class="stats-kd-row cols-4"' in mixed
        and re.findall(r'<h3 class="stats-kd-mode">([^<]+)</h3>', mixed) == ["排位", "匹配", "外卡", "自定义"])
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


def main():
    print("数据页：常一起玩的队友、传奇表现、传奇组合、和队友一起的 RP 走势")
    path = new_db("stats")
    panel_app.app.config.update(DB=path, TESTING=True)
    conn = storage.connect(path)
    main_id = next(a["id"] for a in storage.accounts(conn) if "ImperialHzd" in a["raw"])
    rows = storage.all_matches(conn, ["ImperialHzd"])
    conn.close()
    client = panel_app.app.test_client()
    with client.session_transaction() as s:
        s["account"] = main_id  # 大号（没选时默认看最近玩过的小号）
    recent = client.get("/stats?range=30").get_data(as_text=True)  # 默认是本赛季（2026-11-03），这里测近 30 局
    cards = client.get("/stats?range=all").get_data(as_text=True)
    everything = "".join(client.get(f"/stats/{part}?range=all").get_data(as_text=True) for part in ("mates", "legends"))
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
    legends = table_rows(everything, "legends-table")[1:]  # [名字, 局数, 横条, 胜率, 前五率, 场均名次, 场均击杀, 场均伤害, 场均 RP]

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
    storage.save_teammates(conn, storage.insert_match(conn, {"ended_at": "2026-10-01 20:00:00", "legend": "恶灵"}),
                           [{"slot": "left", "name": "路人", "player_id": "333"}])
    conn.close()
    panel_app.app.config["DB"] = lonely_path
    lonely = panel_app.app.test_client().get("/stats").get_data(as_text=True)
    lonely_mates = panel_app.app.test_client().get("/stats/mates").get_data(as_text=True)
    # 卡片最多列 5 行：7 个传奇各 1 局
    many_path = FOLDER / "many.db"
    many_path.unlink(missing_ok=True)
    conn = storage.connect(many_path)
    seven = ["恶灵", "命脉", "直布罗陀", "罗芭", "寻血猎犬", "沃特森", "希尔"]
    for i, name in enumerate(seven):
        storage.insert_match(conn, {"ended_at": f"2026-10-01 {10 + i}:00:00", "legend": name, "placement": i + 1})
    conn.close()
    panel_app.app.config["DB"] = many_path
    many = panel_app.app.test_client().get("/stats").get_data(as_text=True)
    many_full = panel_app.app.test_client().get("/stats/legends").get_data(as_text=True)
    combos = combo_checks()
    panel_app.app.config["DB"] = path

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
        "数据页打开时导航里\"数据\"是选中的": 'class="active"' in re.findall(r'<a href="/stats"[^>]*>', nav)[0],
        "没有对局：显示\"还没有任何对局记录\"": "还没有任何对局记录" in empty,
        "我的数据：空页、卡片和完整表格都能手动刷新": all(
            'aria-label="刷新我的数据"' in page for page in (empty, cards, recent_mates)),
        "两列卡片：最常用武器、常一起玩的队友、传奇表现、传奇组合": re.search(
            r'<div class="stats-grid">.*id="h-weapons".*id="h-mates".*id="h-legends".*id="h-combos"', cards, re.S) is not None,
        "卡片上的队友：一起打几局、场均名次、RP 走势（累计）；下面一行是所有对局的场均名次": peek_rows(cards, "h-mates") == [
            ["阿亮亮", "12 局", liang[3] if liang else None, "+89"], ["小白", "4 局", "4.0", "−20"]]
            and f'所有对局：场均名次 <span class="num">{ref["avg_place"]}</span>' in cards,
        "卡片上的传奇：局数、名次分布、场均名次": [r[:2] + r[3:] for r in peek_rows(cards, "h-legends")] == [
            [r[0], r[1], r[5]] for r in legends],
        "行都列出来了：右下角写\"查看完整表格\"，链接带着范围": (
            '<a class="peek-more" href="/stats/mates?range=all">' in cards
            and '<a class="peek-more" href="/stats/legends?range=all">' in cards and "查看完整表格" in cards),
        "没有武器的范围：卡片上写明，没有链接": "这个范围里还没有记下武器" in cards and "/stats/weapons" not in cards,
        "卡片最多列 5 行，\"查看全部 7 个传奇\"打开完整的表格（7 个）": (
            [r[0] for r in peek_rows(many, "h-legends")] == sorted(seven)[:5]  # 局数一样时按名字排
            and "查看全部 <span class=\"num\">7</span> 个传奇" in many
            and [r[0] for r in table_rows(many_full, "legends-table")[1:]] == sorted(seven)),
        "完整的表格：\"← 数据\"回到卡片那页（带范围），没有\"我的 / 全体玩家\"切换，导航里\"数据\"还是选中的": (
            '<a class="back-link" href="/stats?range=all">' in everything and "stats-tabs" not in everything
            and 'class="active"' in re.findall(r'<a href="/stats"[^>]*>', everything)[0]),
        "完整的表格：范围按钮留在这一页": 'href="/stats/mates"' in everything and 'href="/stats/mates?range=all"' in everything,
        "不认识的完整表格：404": unknown == 404,
        "没有一起打过 2 局的队友：写明，不出空表（卡片和完整的表格都是）": all(
            "还没有一起打过 2 局以上的队友" in p and "mates-table" not in p and "<table" not in p.split('id="h-mates"')[1].split("</section>")[0]
            for p in (lonely, lonely_mates)),
        "改了名按 ID 算同一个人（12 局），显示最近用的名字": liang is not None and liang[1] == "12 局"
                                                  and cells(everything, "阿亮") is None and cells(everything, "阿 亮") is None,
        "鼠标停在名字上能看到 ID": 'title="ID 111"' in everything,
        "没有 ID 的行按名字对上 ID；同一局读出两次只算一次（小白 4 局）": bai is not None and bai[1] == "4 局",
        "只一起打过 1 局的不列": cells(everything, "路人") is None,
        "队友表下只有一句提示（悬停看 ID），没有别的说明": re.findall(r'<p class="stats-note">(.*?)</p>', everything, re.S)
                                                 == ["*将鼠标停在队友名字上可以看到ID"],
        "没有可列的队友时不显示这句提示": "stats-note" not in lonely,
        "队友的冠军是自己的名次（阿亮那 12 局有 1 次冠军）": liang is not None and liang[2] == "1 次 8%",
        "队友的场均 RP 只算排位局（小白 4 局里只有 1 局排位 −20）": bai is not None and bai[4] == "−20",
        "队友的场均名次不算没读到名次的局（小白：1、3、8 → 4.0）": bai is not None and bai[3] == "4.0",
        "近 30 局：前 12 局的队友不在里面": cells(recent_mates, "阿亮亮") is None and cells(recent_mates, "小白") is not None
                                         and [r[0] for r in peek_rows(recent, "h-mates")] == ["小白"],
        "参照行（全部）和总览页的统计数字一样（RP 走势那一格空着）": cells(everything, "所有对局") == [
            "所有对局 参照", f"{ref['games']} 局", f"{ref['wins']} 次 {ref['win_rate']}", ref["avg_place"], ref["avg_rp"], ""]
                                         and stat_values["场均名次"] == ref["avg_place"]
                                         and f">{stat_values['场均伤害']}<" in overview_all,
        "传奇表现：每个传奇都列出（不合并成\"其他\"），按局数从多到少": [r[0] for r in legends] == ["罗芭", "恶灵", "命脉", "寻血猎犬"],
        "没认出传奇的局写明几局": "另有 1 局没认出传奇" in everything,
        "读不到写\"—\"不写 0：恶灵都是匹配，没有 RP": len(legends) > 1 and legends[1][8] == "—",
        "恶灵的场均击杀不算没读到的局（5、2 → 3.5）": len(legends) > 1 and legends[1][6] == "3.5",
        "名次分布的横条有文字说明（读屏软件、悬停）": re.search(r'aria-label="冠军 1 局，第 2–3 名 \d+ 局', everything) is not None,
        "只看大号时没有小号的队友": "小黑" not in everything,
        "\"全部账号\"时算上小号的局（小白 5 局）": (cells(all_accounts, "小白") or [None, None])[1] == "5 局",
        "传奇组合：没有认出全队传奇的局时写明": "还没有认出全队传奇的对局" in lonely,
        "没有可列的队友时也没有 RP 走势的大图": "h-curves" not in lonely_mates,
        "数据页的模式筛选：全部、排位、匹配、外卡、自定义、其他（没有大逃杀、未知）":
            re.findall(r">([^<>]+)</a>", re.findall(r'aria-label="模式">(.*?)</div>', stats_wild, re.S)[0])
            == ["全部", "排位", "匹配", "外卡", "自定义", "其他"],
        "六维图只算排位：全部、排位时有；选了匹配、外卡、其他时没有（不画空卡片）":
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
        "外卡筛选：只列出外卡的局（罗芭、寻血猎犬各 1 局；局数一样时场均名次好的在前）":
            [r[0] for r in peek_rows(stats_wild, "h-legends")] == ["寻血猎犬", "罗芭"],
        "其他筛选：只列出没认出模式的局（命脉 1 局）":
            [r[0] for r in peek_rows(stats_other, "h-legends")] == ["命脉"],
        "匹配筛选里没有外卡和没认出模式的局": [r[0] for r in peek_rows(stats_pubs, "h-legends")] == ["恶灵"],
        "近 30 局先筛模式再取（外卡两局都在近 30 局里）": len(br_order) == mode_counts["wildcard"],
        "总览页保留 RP 走势和六维图": "RP 走势" in overview_all and "radar" in overview_all.lower(),
        "战绩页也是同一套模式筛选：排位、匹配、外卡、其他加起来是全部，没认出模式的算其他":
            sum(matches_total[key] for key in ("ranked", "pubs", "wildcard", "other")) == matches_total[None]
            and matches_total["other"] == 1 and matches_total["wildcard"] == 2,
        **mode_parity_checks(path),
        **combos,
        **curve_checks(everything, cards, recent_mates, ref),
        **map_checks(),
        **duos_checks(),
        **kd_checks(),
    }
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
