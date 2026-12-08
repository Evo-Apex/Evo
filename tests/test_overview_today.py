"""总览页的「今天」范围（2026-12-08 用户要的）：范围按钮在「本赛季 / 上赛季 / 近 30 局」之外多一个"今天"，
走势图和总览页上跟范围联动的数字都只算今天打的局。

不用截图，不开浏览器（Flask 自带的测试客户端）。

- 网址里写成 `range=today`，和别的范围一样一路带着走（panel_app.TODAY_RANGE、range_scope）
- 今天 = 电脑上的本地时间、**早上 5 点到现在**：`panel_app.today_start` 直接复用 `day_start`，和
  "今日 RP / 今日局数"、自选日期一套口径（2026-12-08 用户定的：凌晨 0–5 点打的局算前一天，
  不然同一个页面上"今天"和"今日局数"会差几局，玩家以为软件算错了）
- 选了以后：走势图、统计数字（含胜率、场均击杀）、传奇表现、六维图、最近对局、段位卡片都只算今天；
  窗口以前（凌晨 2 点那种、昨天、更早）的局不算
- 今天没打（或者打了、但不到 2 局读到段位）：走势图那张卡片写"今天还没打"，不报错、不拿 0 当数据画线；
  统计数字是"—"、统计局数 0
- 只有总览页有这个按钮：数据页"我的"、战绩页还是原来那几个；网址里写了 today 也当作默认的本赛季

运行：python tests/test_overview_today.py
"""

import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import panel_app  # noqa: E402
import storage  # noqa: E402

FOLDER = Path(tempfile.mkdtemp(prefix="evo-today-", dir=storage.DB_PATH.parent.parent))


def midnight():
    """今天 0 点（本地时间）——只用来拼"0–5 点那段算前一天"的测试数据，"今天"这个范围从 window() 算。"""
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)


def window():
    """「今天」这个范围从哪一刻算起：早上 5 点（和 panel_app.today_start 一样；凌晨 0–5 点跑测试时是前一天 5 点）。"""
    return panel_app.day_start(datetime.now())


def game(when, place, kills, rp, progress, mode="ranked"):
    """一局：名字都是 Me（一个账号），排位局带着段位，能画走势图。"""
    return {"ended_at": f"{when:%Y-%m-%d %H:%M:%S}", "player_name": "Me", "mode": mode, "map": "风暴点",
            "legend": "亡灵", "placement": place, "kills": kills, "assists": 1, "knockdowns": 2,
            "damage": 500 + (kills or 0) * 100, "rp_delta": rp, "rp_source": "经验值页",
            "rank_tier": "钻石", "rank_division": "II", "rank_progress": progress, "needs_review": 0}


def new_db(name, games):
    """games：每局的参数（game() 的结果）。返回测试客户端。"""
    path = FOLDER / f"{name}.db"
    path.unlink(missing_ok=True)
    conn = storage.connect(path)
    for row in games:
        storage.insert_match(conn, row)
    conn.close()
    panel_app.app.config.update(DB=path, TESTING=True)
    return panel_app.app.test_client()


def today_games():
    """窗口里 2 局（早上 6 点冠军 5 杀 +60、早上 7 点第 2 名 1 杀 +30）；
    窗口以前 3 局：凌晨 2 点那局（这条是 5 点口径的核心证据，算前一天）、前一天 23:00、3 天前。"""
    d = window()
    return [
        game(d + timedelta(hours=1), 1, 5, 60, 900),                      # 早上 6 点，冠军
        game(d + timedelta(hours=2), 2, 1, 30, 930),                      # 早上 7 点，第 2 名
        game(d - timedelta(hours=3), 9, 0, -20, 880),                     # 凌晨 2 点：不算今天
        game(d - timedelta(hours=6), 14, 0, -40, 840),                    # 前一天 23:00
        game(d - timedelta(days=3), 5, 2, 10, 700),
    ]


def stat(page, label):
    m = re.search(rf'<div class="label">{label}</div>\s*<div class="stat-value[^"]*"[^>]*>([^<]*)<', page)
    return m[1] if m else None


def on(page):
    """选中的范围按钮。"""
    return re.findall(r'aria-current="true"[^>]*>([^<]+)</a>', page)


def recent_count(page):
    return len(re.findall(r'class="recent-row"', page))


def chart_card(page):
    """走势图那张卡片（从 <h2>RP 走势</h2> 的卡片头到卡片结束）。"""
    return re.search(r'<section class="card chart-card".*?</section>', page, re.S)[0]


def button_checks(client):
    """「今天」能选：按钮在那一排里、网址 range=today、选中、悬停说明。"""
    get = lambda url: client.get(url).get_data(as_text=True)  # noqa: E731
    home, today, all_page = get("/"), get("/?range=today"), get("/?range=all")
    labels = re.findall(r'>(今天|本赛季|上赛季|近 30 局|全部)</a>', home)
    return {
        "范围按钮：今天排在最前，后面还是本赛季 / 近 30 局 / 全部，默认本赛季":
            labels[:4] == ["今天", "本赛季", "近 30 局", "全部"] and on(home) == ["本赛季"]
            and 'href="/?range=today"' in home and 'href="/?range=season"' not in home,
        f"网址里写 range=today：\"今天\"标成选中，别的都不选中（{on(today)}）；悬停写\"5 点到现在\"，本赛季回到网址里不写的那个":
            on(today) == ["今天"] and 'title="5 点到现在"' in today and '<a href="/" class=""' in today,
        "换到全部：今天这个按钮还在（不跟着范围消失）":
            'href="/?range=today"' in all_page and on(all_page) == ["全部"],
    }


def range_checks(client):
    """只算今天那几局：统计数字、走势图、传奇表现、最近对局跟着变；昨天、更早的局不算。"""
    get = lambda url: client.get(url).get_data(as_text=True)  # noqa: E731
    home, today, all_page = get("/"), get("/?range=today"), get("/?range=all")
    chart = chart_card(today)
    return {
        "today_start：今天从早上 5 点算（本地时间，和今日 RP 一致；不是 0 点、不是 UTC）":
            panel_app.today_start() == window() and panel_app.today_start() != midnight(),
        f"选今天：只算今天的 2 局（统计 {stat(today, '统计局数')} 局），昨天、3 天前的 4 局不算":
            stat(today, "统计局数") == "2" and recent_count(today) == 2 and stat(all_page, "统计局数") == "5"
            and stat(home, "统计局数") == "5",
        f"统计数字跟着变：胜率 {stat(today, '胜率')}（1/2）、场均击杀 {stat(today, '场均击杀')}（5+1）/2、"
        f"场均名次 {stat(today, '场均名次')}":
            stat(today, "胜率") == "50%" and stat(today, "场均击杀") == "3.0"
            and stat(today, "场均名次") == "1.5" and stat(all_page, "胜率") == "20%",
        f"走势图：今天 2 局都读到段位，画出来了（{chart.count('polyline')} 处折线），图下面写今天几点打的、不写局前":
            "<polyline" in chart and f"今天 {(window() + timedelta(hours=1)):%H:%M}" in chart
            and f"今天 {(window() + timedelta(hours=2)):%H:%M}" in chart and "局前" not in chart
            and 'aria-label="今天 2 局的段位分数走势"' in chart,
        "传奇表现、最近对局也只算今天（传奇表现写着今天，横条还在）":
            "传奇表现 · 今天" in today and re.search(r'class="legend-list".*?</section>', today, re.S) is not None,
        "段位卡片是今天最后读到的（钻石 II 930），标题写今天最后的段位":
            "今天最后的段位" in today and "钻石 II" in today and ">930<" in today,
        "今天 RP 那格不重复摆（右边本来就有今日 RP）":
            "今天 RP</div>" not in today and "今日 RP</div>" in today,
    }


def empty_checks():
    """今天没打：图上写"今天还没打"，不报错、不拿 0 当数据。"""
    d = window()
    only_old = new_db("old", [game(d - timedelta(hours=3), 4, 2, 10, 500),      # 今天凌晨 2 点（不到 5 点，算前一天）
                              game(d - timedelta(days=2), 7, 1, -10, 490)])
    get = lambda url: only_old.get(url).get_data(as_text=True)  # noqa: E731
    page, all_page = get("/?range=today"), get("/?range=all")
    chart = chart_card(page)
    # 今天打了、但只有 1 局读到段位：走势图还是不画，说清楚差在哪（不是"今天还没打"）
    no_rank = dict(game(d + timedelta(hours=1), 3, 1, None, None),
                   rank_tier=None, rank_division=None, rank_progress=None)
    one_point = new_db("one", [no_rank, game(d + timedelta(hours=2), 6, 2, None, None)])
    one_page = one_point.get("/?range=today").get_data(as_text=True)
    return {
        "今天没打：走势图那张卡片写今天还没打，不画线":
            "今天还没打" in chart and "<polyline" not in chart and "chart-empty" in chart,
        f"今天没打：统计数字是—、统计局数是 0，不拿 0 当数据（胜率 {stat(page, '胜率')}）":
            stat(page, "胜率") == "—" and stat(page, "场均击杀") == "—" and stat(page, "场均名次") == "—"
            and stat(page, "统计局数") == "0",
        "今天没打：最近对局提示今天还没有对局，段位卡片写今天还没打，页面照常打开":
            "今天（5 点到现在）还没有对局" in page and "今天还没打。" in page and stat(all_page, "统计局数") == "2",
        "今天打了但不到 2 局读到段位：写打了 2 局、还画不了线（不说\"今天还没打\"）":
            "今天打了 2 局，还没有 2 局读到段位" in chart_card(one_page) and "今天还没打" not in one_page,
    }


def scope_checks():
    """只有总览页有今天：数据页我的、战绩页照旧（网址里写 today 当作默认的本赛季），六维图卡片不报错。"""
    client = new_db("all", today_games())
    get = lambda url: client.get(url).get_data(as_text=True)  # noqa: E731
    home, stats, matches = get("/"), get("/stats"), get("/matches")
    radar = client.get("/radar?size=small&range=today")
    radar_page = radar.get_data(as_text=True)
    return {
        "只有总览页有今天：数据页我的、战绩页还是原来那几个按钮":
            "今天</a>" not in stats and on(stats)[-1:] == ["本赛季"]
            and "今天</a>" not in matches and "近 30 局" not in matches,
        f"数据页、战绩页网址里写了 today：当作默认的本赛季，不报错（{client.get('/stats?range=today').status_code}）":
            client.get("/stats?range=today").status_code == 200
            and client.get("/matches?range=today").status_code == 200
            and on(get("/stats?range=today"))[-1:] == ["本赛季"],
        f"总览页选今天时后台换六维图那张卡片（GET /radar）：还是 200、范围还是今天（{radar.status_code}）":
            radar.status_code == 200 and "range=today" in radar_page,
        "总览页选今天：分享还是近 30 局概况（分享的卡片没按今天做）":
            "近 30 局概况" in home,
        "总览页选今天：查看全部照旧去战绩页（今天那几局在里面的本赛季里）":
            'href="/matches">查看全部' in home,
    }


def main():
    print("总览页的「今天」范围")
    checks = {}
    checks.update(button_checks(new_db("buttons", today_games())))
    checks.update(range_checks(new_db("ranges", today_games())))
    checks.update(empty_checks())
    checks.update(scope_checks())
    panel_app.app.config["DB"] = storage.DB_PATH
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
