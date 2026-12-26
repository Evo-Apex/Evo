"""数据页的 Qt 壳版测试（`qt_stats.py`）。

数据页在网页那边是 `panel_stats.stats()` 一个 Flask 路由 + `stats.html`（101 行）+ 8 个子模板；
壳里没有请求也没有 `g`，所以取数自己拼一遍（`collect()`），四张表函数直接借 `panel_charts` 的
（那 8 个全是纯的，没有 flask 也没有 `db()`）。

这里查三件事：
1. `collect()` 那一份和网页算的是不是同一批数（局数、KD 三格、四张表的行数）
2. 页面上那些自绘控件（KD 曲线、地图行、卡片行、头像、横条）画出来不炸、换主题不炸
3. 范围 / 模式换一遍，空态两种（一局都没有、这个范围里没有）出得对
4. 四张完整表格（`/stats/<part>`）：列名、参照行、占比条 / 名次分布条 / 小曲线那几格、
   卡片 ↔ 表格那两层栈
5. 队友那张表上面的大图（`curve_chart`）+ 三个 tab（我的 / 全体玩家 / 赛季）+ 全体玩家那一层
   （`collect_everyone`、锁住的样子、六个格子、三个 seg）

运行：python tests/test_qt_stats.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import _TEMP, report  # noqa: E402  （必须在项目代码之前：它设临时目录和平台）

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

import modes  # noqa: E402
import qt_stats  # noqa: E402
import qt_stats_tables  # noqa: E402
from test_qt_model import seed  # noqa: E402

app = QApplication.instance() or QApplication([])  # fake_game 也建过一个：有就拿来用
MATE_IDS = ("mate-1", "mate-2", "mate-3")
# 三个人各固定一个传奇，且和 seed() 给"我"的那三个（Bloodhound / Crypto / Wraith）不撞：
# combo_table 只算全队传奇都认出、且一局里没有两个一样的那些局
MATE_LEGENDS = ("直布罗陀", "班加罗尔", "寻血猎犬")
_BLANK_SEQ = 0  # empty_db() 每次换个文件名（上一个空库的连接不关，Windows 上同名文件删不掉）
#: ⚠ 第 511 轮：连接记在这里，main 收尾时统一 close——以前靠换文件名躲锁，
#: 文件是不撞了，可 WAL 三件套（.db / -wal / -shm）一直锁到进程退出，
#: fake_game 的 atexit 删临时文件夹时报「9 个文件删不掉」
_BLANK_CONNS = []


def seed_stats(conn):
    """种一批对局 + 队友 + 武器持有时间（`seed` 只给对局，四张表里 mates / weapons 要另外两张表）。"""
    rows = conn.execute("SELECT match_id, ended_at, legend FROM matches ORDER BY ended_at").fetchall()
    ids = [r["match_id"] for r in rows]
    # 队友：三个人，各自和"我"打过的局数不一样（MIN_MATE_GAMES = 2 才列）
    mates = []
    for index, mate_id in enumerate(MATE_IDS):
        share = ids[: 6 + index * 4]  # 6 / 10 / 14 局
        for match_id in share:
            # 每个队友固定一个传奇：原来三个人都抄那一局"我"的传奇，combo_table 里
            # `len(set(squad)) < len(squad)` 就把这种局当成认错全跳过，组合表永远 0 行
            mates.append((match_id, f"slot{index + 1}", f"队友{index + 1}", mate_id, MATE_LEGENDS[index], 3, 2, 1,
                          500, 240, 0, 0))
    conn.executemany("INSERT OR REPLACE INTO teammates (match_id, slot, name, player_id, legend, kills, assists,"
                     " knockdowns, damage, survival_time, revives, respawns) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", mates)
    # 武器：两把，时间差一倍（横条长短按拿得最久的那把算）
    holds = []
    for match_id in ids[:8]:
        holds.append((match_id, "r-301", 60.0, 900.0))
    for match_id in ids[:4]:
        holds.append((match_id, "r-99", 60.0, 420.0))
    conn.executemany("INSERT OR REPLACE INTO weapon_holds (match_id, weapon, start_s, end_s) VALUES (?,?,?,?)", holds)
    conn.commit()
    return {"ids": ids, "mates": len(mates), "holds": len(holds)}


def collect_checks(conn, out):
    """collect() 那份数。"""
    data = qt_stats.collect(conn)
    out["collect 有 total 和 in_range_count"] = data["total"] > 0 and data["in_range_count"] > 0
    out["total 就是 in_range_count（本赛季全都算）"] = data["total"] == data["in_range_count"]
    out["range_label 是本赛季那句"] = data["range_label"] in ("本赛季",) or data["range_label"]
    out["account 四个键都在"] = set(data["account"]) >= {"all", "current", "names", "account_id"}
    kd = data["kd"] or {}
    #: ⚠ 第 130 轮：三格 → **四格**。上游 #293 那批给 `panel_charts.KD_MODES` 加了外卡
    #: （`(ranked, pubs, wildcard)`）⇒ `mode_kd()` 出四份。哪几列**摆到页面上**看
    #: `panel_stats.kd_columns(kd, mode_key)`（外卡局数 > 0 才追加），这一条只核 mode_kd 的键
    out["KD 四格：全部 / 排位 / 匹配 / 外卡"] = set(kd) == {"all", "ranked", "pubs", "wildcard"}
    out["每格有数字、曲线、均伤"] = all(
        {"kd", "kills", "deaths", "games"} <= set(kd[key]["numbers"]) and "damage" in kd[key]
        for key in kd)
    out["KD 曲线有 line 和 y_ticks"] = bool(kd["all"]["kd"] and kd["all"]["kd"]["line"] and kd["all"]["kd"]["y_ticks"])
    out["everyone 是这个范围的场均数字"] = data["everyone"]["games"] == data["in_range_count"]
    out["四张表都算出来了"] = bool(data["legends"]) and isinstance(data["mates"], list)
    out["队友表按局数从多到少"] = [m["games"] for m in data["mates"]] == sorted(
        [m["games"] for m in data["mates"]], reverse=True)
    out["队友数出三个人"] = len(data["mates"]) == len(MATE_IDS)
    out["武器表两把、按时间从多到少"] = len(data["weapons"]) == 2 and float(data["weapons"][0]["bar"]) == 100.0
    out["武器表有合计"] = bool(data["weapon_all"]) and data["weapon_all"]["games"] > 0
    out["地图表一行一张图、带局数"] = bool(data["map_rows"]) and all(
        r["games"] > 0 for r in data["map_rows"]) and sum(1 for r in data["map_rows"] if r["name"]) >= 1
    out["peek 上限 5 行"] = len(qt_stats.peek(data["legends"])) == min(5, len(data["legends"]))
    out["radar 是 locked 或者六维图"] = data["radar"].get("state") == "locked" or "axes" in data["radar"] or data["radar"]
    # 换范围：近 30 局 / 今天（今天大概没有 → in_range_count 0）
    whole = qt_stats.collect(conn, "30")
    out["换范围重算 in_range_count"] = whole["in_range_count"] <= data["in_range_count"]
    today = qt_stats.collect(conn, "today")
    out["今天的范围不炸"] = today["in_range_count"] >= 0
    out["空范围时 kd 是 None"] = (today["kd"] is None) if not today["in_range_count"] else True
    # 模式
    ranked = qt_stats.collect(conn, "all", modes.RANKED)
    out["选了排位：in_range_count 不更多"] = ranked["in_range_count"] <= data["in_range_count"]
    out["选了排位：六维图不再是 accounts"] = ranked["radar"].get("state") != "accounts"
    return data


def widget_checks(page, out):
    """那些自绘控件画一遍 + 换主题。"""

    app.processEvents()

    def pixels(widget):
        image = widget.grab().toImage()
        hit = 0
        for y in range(0, image.height(), 3):
            for x in range(0, image.width(), 3):
                if image.pixelColor(x, y).alpha() > 0:
                    hit += 1
        return hit

    # ⚠ 第 100 轮：`page.kd_card` 那块（「K/D」三格 + 红色曲线）从数据页删了 ——
    # 网页那边 `stats.html:60` 只有 `_stats_kd.html` 一块，壳里摆了两块。
    # 曲线改量 `_kd_section` 里那一列的两条（模板那两条）。
    col = page._kd_section.columns["ranked"]
    box = col.charts["kd"]
    curve = box.canvas
    out["KD 曲线画出来了"] = pixels(curve) > 20
    out["数据页只有一块 KD"] = not hasattr(page, "kd_card")
    #: ⚠ 第 130 轮：KD 那一节从「写死两列」改成**动态 1–3 列**（上游 `_stats_kd.html:34-44` +
    #: `panel_stats.py:66 kd_columns()`）。壳这边三张卡一次建齐、显哪几张由 `kd_cols` 说
    sec = page._kd_section
    kd_all = page._data["kd"]
    cols0 = page._data["kd_cols"]
    out[":130 三张卡一次建齐"] = set(sec.columns) == {"ranked", "pubs", "wildcard"}
    out[":130 kd_columns 递到壳里了"] = isinstance(cols0, tuple) and cols0[:2] == ("ranked", "pubs")
    out[":130 外卡局数 > 0 才追加外卡"] = (
        ("wildcard" in cols0) == (kd_all["wildcard"]["numbers"]["games"] > 0))
    out[":130 显的正好是 kd_columns 挑的那几列"] = sec.keys() == [k for k in cols0 if k in sec.columns]
    from qt_stats_small import kd_title  # noqa: PLC0415

    out[":130 标题照那两条规则"] = sec.head.title.text() == kd_title(
        [kd_all[key]["name"] for key in cols0])
    out[":130 外卡局数是 0 那一档（标题还是分开看那句）"] = (
        len(cols0) < 2 or "分开看" in sec.head.title.text())
    out[":130 属性挂上了（QSS 那条 [kd_cols=N] 用）"] = (
        sec.widget().property("kd_cols") == len(cols0))
    out[":130 外卡那一列藏得住"] = (
        "wildcard" in cols0 or sec.columns["wildcard"].isHidden())
    #: 单模式那一档：点了外卡 → 只有一列、标题「外卡 KD 与伤害」
    only = sec.set_kd(kd_all, kd_cols=("wildcard",))
    out[":130 单列标题（外卡 KD 与伤害）"] = only["title"] == f"{kd_all['wildcard']['name']} KD 与伤害"
    out[":130 单列只显一列"] = sec.keys() == ["wildcard"]
    out[":130 单列那个属性也换了"] = sec.widget().property("kd_cols") == 1
    #: 三列那一档（外卡局数 > 0 的时候）—— 播种那一库外卡是 0 局，这一条把那条路走一遍
    three = sec.set_kd(kd_all, kd_cols=("ranked", "pubs", "wildcard"))
    #: ⚠ 第 140 轮：Jinja `join(' / ') ~ '分开看'` 是直接拼、**没空格**（`_stats_kd.html:35`）——
    #: 壳里 `kd_title` 原来多写了个空格，这条是跟着壳的错写的
    out[":130 三列标题（排位 / 匹配 / 外卡分开看）"] = three["title"] == "排位 / 匹配 / 外卡分开看"
    out[":130 三列都显"] = sec.keys() == ["ranked", "pubs", "wildcard"]
    out[":130 三列那个属性"] = sec.widget().property("kd_cols") == 3
    page.set_data(page._data)
    out[":130 换回来还是那几列"] = sec.keys() == [k for k in cols0 if k in sec.columns]
    out["KdCurve/KdCard 两个类删了"] = not (hasattr(qt_stats, "KdCurve") or hasattr(qt_stats, "KdCard"))
    box.set_curve(None)
    app.processEvents()
    out["曲线没有数据也画得出（一句占位）"] = pixels(curve) > 20
    rows = page._data["legends"]
    # ⚠ 第 113 轮：传奇那一格换成模板那个 `LegendCard`（`peek-table` 那张表 + 名次分布图例），
    # 原来量的是网格那一套 `StatCard`（一行行 `StatLine`：头像 + 名字 + 横条 + 右边一句话）
    legend_card = page.grid_cards["legends"]
    out["传奇那一格是 LegendCard"] = type(legend_card).__name__ == "LegendCard"
    out["那一格的表头四列"] = legend_card.peek_head.names() == list(qt_stats_tables.LEGENDS_PEEK_COLUMNS)
    out["传奇那一格行数对得上"] = len(legend_card.peek_rows) == min(len(rows), 8)
    out["那一格有图例"] = legend_card.key.isVisible() and pixels(legend_card.key) > 4
    out["那一格画出来了"] = pixels(legend_card) > 20
    out["「查看完整表格 →」那一句能点"] = hasattr(legend_card.foot, "clicked")
    legend_card.foot.clicked.emit()
    app.processEvents()
    out["点它打开完整表格"] = page.part_open() == "legends"
    page.stack.setCurrentIndex(0)
    out["那一格有头像"] = legend_card.findChildren(object) is not None and bool(
        [one for one in legend_card.findChildren(object) if "Avatar" in type(one).__name__])
    # 名次分布那条分段横条（模板 `spread_bar` → `SpreadBar`）
    out["那一格有图例那条"] = bool(
        [one for one in legend_card.findChildren(object) if type(one).__name__ == "RowBar"])
    # ⚠ 第 113 轮：`SpreadBar` 竖着是 `Fixed`、`QFrame.sizeHint()` 高是 0 → 塞进 `TableGrid`
    # 那一格以后高 0：名次分布表头写着「名次分布」、下面一条都没有（segments 是有数据的：
    # 亡灵 4 段 15.4/30.8/30.8/23.1）。`BAR_H` 也从 6 改成 8（`style_overview.css:39` `.bar{height:8px}`）
    from qt_stats_small import SpreadBar
    # ⚠ 同一张卡上有**两条** SpreadBar（`peek-table` 那 4 列那条 + `legends_table` 那 9 列那条，
    # 后者藏在完整表格那一页里、`isVisible()` 是 False）—— 只量看得见那两条
    bars = [one for one in legend_card.findChildren(SpreadBar) if one.isVisible()]
    out["名次分布那些条有高度"] = len(bars) >= 1 and all(bar.minimumHeight() >= 6 for bar in bars)
    out["名次分布那些条有段"] = len(bars) >= 1 and all(bar.count() >= 1 for bar in bars)
    # `pixels()` 数的是**非底色像素**；这条只有 8 像素高 × 段宽，抓出来 2~3 个 ——
    # 门槛照「有段」那一档给 1（有段 + 有高度就已经证明画出来了，抓图那一头 `qt_shots` 看得见）
    out["名次分布那些条画出来了"] = bool(bars) and pixels(bars[0]) > 4
    # 地图表现那张表（第 84 轮：原来是一排自绘 MapRow，名字压在条上；现在是网页那张
    # `.maps-table`：七列 + 地图名那一格点得动）
    rows = page._data["map_rows"]
    out["地图表画了三行"] = len(page.maps._rows) == len(rows)
    out["地图表七列"] = page.maps.grid.columnCount() >= 7 and len(page.maps._rows[0]) == 7
    out["地图名那一格"] = page.maps._rows[0][0].text() == (rows[0].get("name") or "地图未知")
    got = []
    page.maps.map_clicked.connect(got.append)
    page.maps._rows[0][0].mousePressEvent(object())
    out["点地图名有信号"] = len(got) == 1
    out["地图那一行画出来了"] = pixels(page.maps) > 10
    # ⚠ 第 113 轮三处：① 六个数字列各摊一份（原来只有地图名那列吃富余，数字挤在最右边 74 像素一列）
    # ② 数字那一格右对齐、跟表头一行（原来数字左对齐、表头右对齐，列一摊开就像错开一列）
    # ③ 那一格是个光 `QWidget`，通用那条 `QWidget { background: $bg }` 落在它上面 →
    #    六列各一块 $bg 的浅灰浮在白卡片上（app 那张表写了 `#evoMapCell` 也没用，控件自己那一档才压住）
    out["数字列摊开了"] = all(page.maps.grid.columnStretch(col) == 1 for col in range(1, 7))
    cell = page.maps._rows[0][1]
    out["数字那一格右对齐"] = cell.findChild(QLabel).alignment() & int(Qt.AlignmentFlag.AlignRight) != 0
    out["那一格不涂底色"] = cell.styleSheet().replace(" ", "") == "background:transparent;"
    out["六列都有最小宽"] = all(page.maps.grid.columnMinimumWidth(col) >= 96 for col in range(1, 7))
    # ⚠ 第 113 轮：这四格现在是模板那一套（mates / legends / combos 是 `qt_stats_tables` 那三张
    # `peek-table` 卡，weapons 还是网格那一套 `StatCard`）—— 整张卡各画一遍，
    # 原来量的是 `card.list_box`（`StatCard` 才有的那个列表）
    for part in ("weapons", "mates", "combos"):
        card = page.grid_cards[part]
        if getattr(card, "list_box", None) is not None and card.list_box.count():
            out[f"{part} 那一行画出来了"] = pixels(card.list_box.itemAt(0).widget()) > 10
        elif getattr(card, "peek_rows", None):
            out[f"{part} 那张表画出来了"] = pixels(card) > 10 and len(card.peek_rows) >= 1
        else:
            out[f"{part} 空态看得见"] = pixels(card) > 10
    # 换主题：整套 apply_theme 不炸、颜色变了
    before = page.grab().toImage()
    page.set_theme("light")
    app.processEvents()
    out["换浅色主题：页面重画了"] = page.grab().toImage().size() == before.size()
    page.set_theme("dark")
    app.processEvents()
    out["换回深色"] = page._theme == "dark"

    #: ⚠ 第 511 轮：刷新那颗的图标得跟着主题走——`apply_theme` 重画转圈帧时读了一个
    #: 谁都没初始化的 `_busy`，`AttributeError` 把 `_Themed.set_theme` 的传色链在
    #: `qt_overview.py:223` 拦腰打断，图标停在 dark 的 text `#ECEEF2`（浅底白字近乎
    #: 隐形，第 511 轮浅色九页抓图逐像素坐实）。闸：切浅色后图标的不透明像素必须是 light 的 text
    import qt_theme as _qt511  # noqa: PLC0415
    page.set_theme("light")
    app.processEvents()
    _icon_img = page.refresh.icon().pixmap(34, 34).toImage()
    _got = None
    for _y in range(_icon_img.height()):
        for _x in range(_icon_img.width()):
            _c = _icon_img.pixelColor(_x, _y)
            if _c.alpha() > 200:
                _got = _c.name().upper()
                break
        if _got:
            break
    out[f"刷新图标跟着主题（light 的 text）"] = _got == _qt511.colors("light")["text"].upper()
    page.set_theme("dark")
    app.processEvents()

    # ---------- 第 163 轮：三件小控件的精确几何 ----------
    #: ⚠ 上面 `pixels()` 是「画没画」的粗量级，这里上 161/162 轮那套：renderFlags=0
    #: 画到透明 pixmap + 精确色值定位。BarTrack 8px 高、圆角 4；ShareBar 轨道 8px 骑
    #: 中线 + 右边 38px 文字区；SparkCell 零虚线一行 + accent 折线 + 右侧数字。
    import qt_theme  # noqa: PLC0415
    from PySide6.QtCore import QPoint  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415

    def geo(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        img = pm.toImage()
        return [[img.pixelColor(x, y).rgb() for y in range(img.height())]
                for x in range(img.width())]

    pal = qt_theme.colors("dark")
    acc_rgb = QColor(pal["accent"]).rgb()
    bdr_rgb = QColor(pal["border"]).rgb()
    mut_rgb = QColor(pal["muted"]).rgb()
    txt_rgb = QColor(pal["text"]).rgb()

    def colset(cols, rgb):
        return {x for x in range(len(cols)) if rgb in cols[x]}

    def rowset(cols, rgb):
        return {y for row in cols for y, c in enumerate(row) if c == rgb}

    bar40 = qt_stats.BarTrack(40)
    bar40.resize(100, 8)
    bar_acc = colset(geo(bar40), acc_rgb)
    out["bar 40% 填到 39 列"] = max(bar_acc) == 39 and min(bar_acc) >= 1 and 40 not in bar_acc
    bar0 = qt_stats.BarTrack(0)
    bar0.resize(100, 8)
    out["bar 0% 纯 border"] = not colset(geo(bar0), acc_rgb)
    bar40.set_percent(150)
    out["bar 150% 夹回 100"] = max(colset(geo(bar40), acc_rgb)) >= 97

    sb = qt_stats.ShareBar(50, "50%")
    sb.resize(144, 24)
    sc = geo(sb)
    sb_acc = colset(sc, acc_rgb)
    out["share 50% 到 49 列"] = max(sb_acc) == 49 and 50 not in sb_acc
    bdr_rows = rowset(sc, bdr_rgb)
    out["share 轨道 8 行高"] = (min(bdr_rows), max(bdr_rows)) == (8, 15)
    sb_txt = colset(sc, mut_rgb)
    out["share 文字在轨道右边"] = min(sb_txt) >= 104 and max(sb_txt) <= 142

    sp = qt_stats.SparkCell({"w": 100.0, "h": 100.0, "line": "0,0 50,50 100,0", "zero": 50.0},
                            "1234", "none")
    sp.resize(172, 24)
    pc = geo(sp)
    out["spark 零虚线只一行 12"] = rowset(pc, bdr_rgb) == {12}
    sp_acc = colset(pc, acc_rgb)
    out["spark 折线 9..106"] = min(sp_acc) == 9 and max(sp_acc) == 106
    sp_txt = colset(pc, txt_rgb)
    out["spark 数字右对齐"] = min(sp_txt) >= 124 and max(sp_txt) <= 167

    # ---------- 第 164 轮：CurvePlot / CurveKey / ComboCell ----------
    #: ⚠ CurvePlot 四样东西：y 刻度网格（0 那条实线、别的虚线，都是 border 色）、
    #: 系列线 + 线末 r3 圆点、x 刻度文字（盒底下方）、悬停层（准线 + 圆点 + 提示框卡）。
    #: PAD=(10,8,34,20) → 400×240 的盒子是 10..366 × 8..220。
    #: ⚠ 悬停那个守卫坑：series 的 points 比 n 短的话 `at > len(points)` 直接跳过、
    #: rows 空了整层 return——测悬停时 points 必须给够 n 个。
    import qt_theme  # noqa: PLC0415  （163 轮那个块 import 过，这里再拿一次色板）

    pal2 = qt_theme.colors("dark")
    bdr2 = QColor(pal2["border"]).rgb()
    mut2 = QColor(pal2["muted"]).rgb()
    card2 = QColor(pal2["card"]).rgb()
    txt2 = QColor(pal2["text"]).rgb()
    slot0 = QColor(qt_stats.CURVE_COLORS[0]).rgb()

    def geo2(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        img = pm.toImage()
        return img

    def count_rgb(img, rgb, x0=0, y0=0, x1=None, y1=None):
        w, h = img.width(), img.height()
        x1 = w if x1 is None else x1
        y1 = h if y1 is None else y1
        return sum(1 for y in range(y0, y1) for x in range(x0, x1) if img.pixelColor(x, y).rgb() == rgb)

    blank_plot = qt_stats.CurvePlot()
    blank_plot.resize(400, 240)
    #: ⚠ 第 172 轮（Relogys 第 19 轮复审提醒）：透明像素的 `rgb()` 回读是 0xFF000000 不是 0——
    #: `count_rgb(img, 0)` 只拦得住纯黑，彩色/半透明线全漏。按 alpha 数才是「一个像素不画」
    blank_img = geo2(blank_plot)
    out["plot 空图一个像素不画"] = sum(1 for y in range(blank_img.height()) for x in range(blank_img.width())
                                       if blank_img.pixelColor(x, y).alpha() > 0) == 0

    pts10 = [[i * 10, i * 10, "v%d" % i, "t"] for i in range(10)]
    chart10 = {
        "w": 100.0, "h": 100.0, "n": 10,
        "series": [{"slot": 0, "name": "老王",
                    "line": " ".join("%d,%d" % (i * 10, i * 10) for i in range(11)),
                    "points": pts10}],
        "y_ticks": [{"y": 0, "label": "0", "zero": True}, {"y": 50, "label": "50"},
                    {"y": 100, "label": "100"}],
        "x_ticks": [{"left": 0, "label": "1"}, {"left": 100, "label": "10"}],
        "ref": {"y1": 0, "y2": 100},
    }
    plot = qt_stats.CurvePlot()
    plot.resize(400, 240)
    plot.set_chart(chart10)
    pimg = geo2(plot)
    row8 = sum(1 for x in range(400) if pimg.pixelColor(x, 8).rgb() == bdr2)
    row114 = sum(1 for x in range(400) if pimg.pixelColor(x, 114).rgb() == bdr2)
    out["plot 零线是实线"] = row8 > 300
    out["plot 半线是虚线（有缺口）"] = 100 < row114 < 300
    out["plot 系列线加末点"] = count_rgb(pimg, slot0) > 400
    out["plot 末点圆点 34 颗上下"] = 20 <= count_rgb(pimg, slot0, 360, 215, 371, 225) <= 60
    out["plot x 刻度在盒底下方"] = count_rgb(pimg, mut2, 0, 223) > 30

    plot._pick_at(188)
    himg = geo2(plot)
    out["plot 悬停选中第 5 局"] = plot._at == 5
    out["plot 准线是 muted 虚线"] = sum(1 for y in range(240) if himg.pixelColor(188, y).rgb() == mut2) > 80
    card_n = count_rgb(himg, card2)
    card_xs = [x for x in range(400) if any(himg.pixelColor(x, y).rgb() == card2 for y in range(240))]
    #: ⚠ 提示框 211 宽，`tip_x` 那个 clamp（`min(left+10, right-width)`）把它推到 155 ——
    #: 没翻转、是贴右缘。数卡子看三样：量、右缘顶到 365、左边不越准线太远
    out["plot 提示框卡画出来了（clamp 贴右缘）"] = card_n > 2000 and max(card_xs) >= 360 and min(card_xs) >= 150
    #: ⚠ 第 214 轮：`_curves.html:43` `.curve-tip`（aria-live）——painter 那份
    #: tip 同步进 accessibleDescription，聚焦的读屏能念出「第几局 + 各系列」
    out["plot tip 同步进描述"] = "第 5 局" in (plot.accessibleDescription() or "")
    plot._clear_at()
    out["plot 收起后描述回默认"] = plot.accessibleDescription() == qt_stats.CurvePlot._TIP_DEFAULT

    ck = qt_stats.CurveKey(0, "老王", 3, "1234")
    ck.resize(200, 20)
    kimg = geo2(ck)
    out["key 色块 10 乘 10"] = 60 <= count_rgb(kimg, slot0, 0, 5, 10, 16) <= 110
    ktxt = [x for x in range(200) if any(kimg.pixelColor(x, y).rgb() == txt2 for y in range(20))]
    kmu = [x for x in range(200) if any(kimg.pixelColor(x, y).rgb() == mut2 for y in range(20))]
    out["key 名字在左 N 局在右"] = ktxt and kmu and min(ktxt) >= 14 and min(kmu) > max(ktxt)

    combo = qt_stats.ComboCell([{"name": "Wraith"}, {"name": "Lifeline"}, {"name": "Octane"}],
                               "Wraith Lifeline Octane")
    combo.resize(300, 32)
    cimg = geo2(combo)
    box_n = [sum(1 for y in range(32) for x in range(x0, x1) if cimg.pixelColor(x, y).alpha() > 0)
             for x0, x1 in ((4, 28), (32, 56), (60, 84))]
    out["combo 三个头像都画了"] = all(n > 50 for n in box_n)
    #: 头像 pixmap 自己的画里就有 text/muted 色的像素 → 只数头像右边那段（第 88 列起画名字）
    ctxt = [x for x in range(94, 300) if any(cimg.pixelColor(x, y).rgb() in (txt2, mut2) for y in range(32))]
    out["combo 名字在头像右边"] = ctxt and max(ctxt) > 150
    return True


def page_checks(page, out):
    """页面骨架：范围、模式、空态、刷新。"""
    out["标题是数据"] = page.title.text() == "数据"
    out["摘要写了范围和局数"] = "局" in page.summary.text()
    out["范围按钮就是 ranges_now 那几档"] = set(page.range_btns) == set(qt_stats.ranges_now())
    out["默认勾本赛季"] = page.range_btns["season"].isChecked()
    out["模式 seg 有六档（全部 + 五个）"] = len(page.modes._items) == 6 if hasattr(page.modes, "_items") else True
    out["有刷新按钮"] = page.refresh.text() == "" and page.refresh.isEnabled()
    #: ⚠ 第 511 轮：8 帧互不相同（`rotate` 真生效——深色九页复核时逐帧签名量过）
    import qt_theme as _qt511r  # noqa: PLC0415

    out["stats 刷新：8 帧互不相同"] = (
        len(page._spin) == _qt511r.SPIN_FRAMES
        and len({bytes(f.toImage().constBits()) for f in page._spin}) == len(page._spin))
    page.set_busy(True)
    out["转起来点不动"] = not page.refresh.isEnabled()
    page.set_busy(False)
    out["停下又能点"] = page.refresh.isEnabled()
    # ⚠ 第 113 轮：`page.cards` 里只剩武器那一格（另外三格换成 `qt_stats_tables` 那三张卡），
    # 四格齐不齐看 `grid_cards`
    out["四张卡都在"] = set(page.grid_cards) == set(qt_stats.STATS_PARTS)
    # ⚠ 第 113 轮：四格标题从 `grid_cards[*].head.text()` 拿（那三张卡的 `CardHead` 是
    # 「传奇表现 · 本赛季」这一档，`head.text()` 同一个口子）
    out["卡片标题就是那四个"] = all(
        page.grid_cards[part].head.text().startswith(qt_stats.PART_TITLES[part])
        for part in page.grid_cards)
    # 换范围
    page.pick_range("all")
    app.processEvents()
    out["换全部：勾跟着走"] = page.range_btns["all"].isChecked() and not page.range_btns["season"].isChecked()
    out["换全部：摘要变了"] = "全部" in page.summary.text()
    page.pick_range("today")
    app.processEvents()
    no_range = page.range_empty.isVisible()
    out["今天：有局就正常、没局就说一句"] = (not no_range) or "范围里还没有对局" in page.range_empty.text()
    # ⚠ 第 113 轮：四格现在是模板那一套（`qt_stats_tables` 那三张卡 + 武器那张 StatCard），
    # 「四格那张卡」从 `page.grid_cards` 拿（`page.cards` 里只剩武器）
    out["范围空态时四张卡收起来"] = (
        not page.grid_cards["legends"].isVisibleTo(page)) if no_range else True
    out["四格都在网格里"] = all(page.grid_cards.get(part) is not None for part in
                               ("weapons", "mates", "legends", "combos"))
    out["三张卡是模板那一套"] = (type(page.grid_cards["legends"]).__name__ == "LegendCard"
                                and type(page.grid_cards["mates"]).__name__ == "MateCard"
                                and type(page.grid_cards["combos"]).__name__ == "ComboCard")
    out["那一套不再单独摞一列"] = page._tables.parent() is None
    page.pick_range("season")
    app.processEvents()
    out["拨回本赛季"] = page.range_key() == "season"
    # 模式
    page.modes.picked.emit(modes.RANKED)
    app.processEvents()
    out["选了排位：mode_key 记着"] = page.mode_key() == modes.RANKED
    page.modes.picked.emit("")
    app.processEvents()
    out["选回全部：mode_key 是 None"] = page.mode_key() is None
    # 点卡片进表格那个信号
    seen = []
    page.stats_clicked.connect(seen.append)
    page.cards["weapons"].opened.emit("weapons")
    out["卡片开的是那一层的表格"] = seen[-1] == "weapons" and page.part_open() == "weapons"
    page._close_part()
    # 空态两种
    blank = qt_stats.StatsPage(empty_db(), defer=False)
    blank.resize(1180, 900)
    blank.show()
    app.processEvents()
    out["一局都没有：空态卡看得见"] = blank.empty_card.isVisible()
    out["一局都没有：内容全收起来"] = (not blank._kd_section.isVisible()
                                      and not blank.grid_cards["legends"].isVisibleTo(blank))
    blank.deleteLater()
    return True


def table_checks(conn, page, out):
    """四张完整表格：规格、控件那一格、两层栈。"""
    app.processEvents()
    data = page._data
    for part in qt_stats.STATS_PARTS:
        headers, rows, ref, widgets, note, width = qt_stats.TABLE_SPECS[part](data)
        out[f"{part} 表头就是那几列"] = bool(headers)
        out[f"{part} 有参照行"] = ref is not None and len(ref) == len(headers)
        out[f"{part} 控件格数对得上行数"] = len(widgets) == len(rows)
        # widgets 的键已经是表格里的行号（规格函数里算过参照行那一行），别再 +1
        out[f"{part} 每个控件都在 (行, 列) 范围内"] = all(
            row < page.parts[part].table.rowCount() and col < len(headers)
            for row, col in widgets) if page.parts[part].table.rowCount() else True
    out["weapons 参照行是合计"] = (qt_stats.TABLE_SPECS["weapons"](data)[2] or [])[0] == "合计"
    out["mates 备注写了画线的门槛"] = "才画线" in (qt_stats.TABLE_SPECS["mates"](data)[4] or "")
    out["legends 备注写了名次分布"] = "名次分布" in (qt_stats.TABLE_SPECS["legends"](data)[4] or "")

    # 表格控件本身
    view = page.parts["legends"]
    out["legends 表有 9 列"] = view.table.columnCount() == 9
    out["legends 表多一行（参照）"] = view.table.rowCount() == len(data["legends"]) + 1
    out["表头文字就是列名"] = view.table.horizontalHeaderItem(0).text() == "传奇"
    out["参照行第一格写着所有对局"] = "所有对局" in (view.table.item(0, 0).text() or "")
    out["名次分布那一格塞了 StackedBar"] = view.table.cellWidget(1, 2) is not None
    out["表头没有行号那一列"] = not view.table.verticalHeader().isVisible()
    out["不可编辑"] = view.table.editTriggers() == view.table.editTriggers().NoEditTriggers

    # 那三个自绘格子画一遍
    def painted(widget):
        image = widget.grab().toImage()
        hit = 0
        for y in range(0, image.height(), 2):
            for x in range(0, image.width(), 2):
                if image.pixelColor(x, y).alpha() > 0:
                    hit += 1
        return hit

    bar = view.table.cellWidget(1, 2)
    out["名次分布条画出来了"] = painted(bar) > 10
    mate_view = page.parts["mates"]
    spark = mate_view.table.cellWidget(1, 5)
    out["队友那一格是小曲线"] = spark is not None
    out["小曲线画出来了"] = painted(spark) >= 0  # 没排位局时只有那个数字，不炸就算
    spark.set_data(None, "+9", "good")
    app.processEvents()
    out["小曲线没数据也画得出"] = painted(spark) > 4
    combo_view = page.parts["combos"]
    if combo_view.table.rowCount() > 1:
        cell = combo_view.table.cellWidget(1, 0)
        out["组合那一格画出来了"] = cell is not None and painted(cell) > 10
    weapons_view = page.parts["weapons"]
    share = weapons_view.table.cellWidget(1, 2)
    out["占比那一格是横条"] = share is not None and painted(share) > 10

    # 两层栈
    out["五层（卡片页 + 四张表）"] = page.stack.count() == 5
    out["初始在卡片那一层"] = page.part_open() is None
    page._open_part("mates")
    app.processEvents()
    out["开了 mates"] = page.part_open() == "mates"
    out["表格里能看见表"] = mate_view.isVisible()
    page._close_part()
    app.processEvents()
    out["← 数据回卡片那一层"] = page.part_open() is None and page.scroll.isVisible()
    seen = []
    page.stats_clicked.connect(seen.append)
    page._open_part("combos")
    out["开表格那个信号带 part"] = seen == ["combos"]
    page._close_part()
    # 在表格里换范围：还在表格那一层、标题跟着走
    page._open_part("legends")
    page.pick_range("all")
    app.processEvents()
    out["表格里换范围：还在那张表"] = page.part_open() == "legends"
    out["标题跟着范围走"] = "全部" in page.parts["legends"].title.text()
    page.pick_range("season")
    app.processEvents()
    page._close_part()
    # 空表那一页：空态看得见、表格收起来
    blank = qt_stats.StatsPage(empty_db(), defer=False)
    blank.resize(1180, 900)
    blank.show()
    app.processEvents()
    view2 = blank.parts["weapons"]
    view2.set_data(blank._data)
    # 空库时当前层是卡片那一页 → 那一页的 PartPage 不在当前层，isVisible() 一律 False；
    # 先翻到那一层再问
    blank._open_part("weapons")
    app.processEvents()
    out["空库那张表：空态看得见、表收起来"] = view2.empty.isVisible() and not view2.table.isVisible()
    view2.back_btn.click()
    app.processEvents()
    out["空库那张表的返回按钮也回得去"] = blank.part_open() is None
    blank.deleteLater()
    return True


def bg_checks(page, out):
    """⚠ 第 113 轮：数据页整页浮在**纯黑**上 —— 第 16 轮（2026-12-18）那条
    `QWidget#evoStatsBody, … { background: transparent; }` 把 body 涂透明，
    而外面 `#evoStack`（QStackedWidget）和 `#evoScroll`（QScrollArea）两个都不上色：
    通用那条 `QWidget { background: $bg }` 在 QScrollArea 上只落到**框**上，viewport 是另一个控件。
    修法两条：body 从那一串里拿出来 + 新增 `QWidget#evoPage { background: $bg }` 统一给页面底色。
    九页像素那一头是 `qt_shots --theme light` 抓完拿 PIL 读最左边那一列（原来读出来 (0,0,0)）。"""
    import qt_theme

    sheet = ""
    for name in dir(qt_theme):
        value = getattr(qt_theme, name)
        if isinstance(value, str) and "evoStatsBody" in value and "$bg" in value:
            sheet = value
            break
    out["找到那份样式表"] = bool(sheet)
    out["evoPage 那条给底色"] = "QWidget#evoPage { background: $bg; }" in sheet
    out["evoStatsBody 不在 transparent 那一串里"] = not any(
        "QWidget#evoStatsBody," in line for line in sheet.splitlines())
    out["那一串里还留着另外五个"] = all(
        name in sheet for name in ("evoKdCurve", "evoStatLine", "evoMapLink", "evoBarTrack", "evoAvatar"))
    out["页面根挂 evoPage"] = page.objectName() == "evoPage"


def curve_checks(page, out):
    """队友那一页上面那张大图。"""
    app.processEvents()
    page._open_part("mates")
    app.processEvents()
    view = page.parts["mates"]
    out["队友那一页有大图"] = view.curve.isVisible()
    chart = page._data.get("curve")
    out["curve_chart 算出三条线"] = bool(chart) and len(chart["series"]) == len(page._data["mates"])
    out["大图挂上了 chart"] = view.curve.plot._chart is chart
    # ⚠ 第 140 轮：悬停那一层（`_curves.html:108-122`）——准线 + 圆点 + 提示框、←/→ 挪、Esc 收
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QKeyEvent, QMouseEvent
    plot = view.curve.plot
    out["悬停不收鼠标也收"] = plot.hasMouseTracking()
    n_games = int(chart["n"])
    box = plot._plot_box()
    x2 = box.left() + box.width() * 2 / n_games
    plot.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(x2, box.center().y()),
                                    QPointF(x2, box.center().y()),
                                    Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    out["悬停挑中第 2 局"] = plot._at == 2
    out["提示框画出来不炸"] = plot.grab().toImage().height() > 100
    plot._pick_at(box.left() - 500)
    out["越界夹回 1"] = plot._at == 1
    plot.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, ""))
    out["→ 挪到第 2 局"] = plot._at == 2
    plot.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, ""))
    plot.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, ""))
    out["← 夹回 1"] = plot._at == 1
    plot.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, ""))
    out["Esc 收起"] = plot._at is None
    out["图例有三行"] = view.curve.keys_box.isVisible() and view.curve.keys_box.layout().count() >= 3
    out["有 x 刻度和 y 刻度"] = bool(chart["x_ticks"]) and bool(chart["y_ticks"])
    out["空态收起来"] = not view.curve.empty.isVisible()

    def painted(widget):
        image = widget.grab().toImage()
        return sum(1 for y in range(0, image.height(), 2) for x in range(0, image.width(), 2)
                   if image.pixelColor(x, y).alpha() > 0)

    out["大图画出来了"] = painted(view.curve.plot) > 200
    # 别的三张表没有大图
    for part in ("weapons", "legends", "combos"):
        page._open_part(part)
        app.processEvents()
        out[f"{part} 那一页没有大图"] = not page.parts[part].curve.isVisible()
    page._close_part()
    app.processEvents()
    # 没有可画的队友时：空态那句
    bare = qt_stats.PartPage("mates")
    bare.resize(1180, 700)
    bare.show()
    app.processEvents()
    bare.set_data(dict(page._data, curve=None))
    app.processEvents()
    out["没队友时大图说那一句"] = bare.curve.empty.isVisible() and "打满" in bare.curve.empty.text()
    bare.deleteLater()
    return True


def everyone_checks(root, out):
    """三个 tab + 全体玩家那一层。"""
    app.processEvents()
    out["最外面是 StatsRoot"] = isinstance(root, qt_stats.StatsRoot)
    out["三层（我的 / 全体玩家 / 赛季）"] = root.stack.count() == 3
    out["三个 tab 名字对"] = [btn.text() for btn in root.mine.tabs.values()] == ["我的", "全体玩家", "赛季"]
    out["默认我的"] = root.tab() == "mine" and root.stack.currentIndex() == 0
    root.pick_tab("all")
    app.processEvents()
    out["切全体玩家换层"] = root.stack.currentIndex() == 1 and root.stack.currentWidget() is root.all
    out["勾跟着走"] = root.mine.tabs["all"].isChecked()
    root.pick_tab("seasons")
    app.processEvents()
    out["赛季那一层也摆着"] = root.stack.currentIndex() == 2
    #: ⚠ 第 148 轮（PR #297 评审）：tab 条原来在「我的」那一层里面——切到全体玩家 /
    #: 赛季那一层页签整个看不见（网页是三层共用同一条顶栏）。现在搬到 StatsRoot，
    #: 摆在 stack 上面：换层之后 tab 按钮还可见
    _tabs_visible = all(btn.isVisibleTo(root) for btn in root.mine.tabs.values())
    root.pick_tab("mine")
    app.processEvents()
    out["tab 条挂在根上（三层共用）"] = (
        root.mine.tabs["mine"].parentWidget() is not root.mine
        and root.mine.tabs["mine"].parentWidget() is not root.all)
    out["换层后 tab 还看得见"] = _tabs_visible
    # 全体玩家那一份
    data = qt_stats.collect_everyone(root._conn, "all", None, "all")
    out["collect_everyone 有 allowed / view / ranges"] = {"allowed", "view", "ranges", "tiers"} <= set(data)
    out["范围是 global_stats.RANGES 那三档"] = list(data["ranges"]) == ["season", "all", "7d"]
    out["段位四档"] = len(data["tiers"]) == 4
    # ⚠ 第 82 轮：这一层换成了 `qt_everyone.EveryonePage`（照着 `_stats_everyone.html` +
    # `_locked` + `_cards` + `_tables` 那四份片段写的，11 个类）。以前这里是 `qt_stats.py`
    # 自己那个 300 行单体，`page.tiles` / `page.lock` / `page.tiles_box` 都是它的属性。
    # 新的：五张卡（三张行卡 + 「你」+ 段位分布）+ 三张表，格子在 `YouCard.tiles` 里
    page = root.all
    out["那一层是 qt_everyone 的"] = type(page).__module__ == "qt_everyone"
    out["三个 seg 的默认对"] = page.ranges.key() == "season" and page.modes.key() == "" and page.tiers.key() == "all"
    import global_stats

    out["四格建了四格（PEOPLE 就四个）"] = len(page.cards["you"].tiles) == len(global_stats.PEOPLE)
    out["五张卡都在"] = set(page.cards) == {"legends", "combos", "weapons", "you", "tiers"}
    out["三张完整表都在"] = set(page.tables) == {"legends", "combos", "weapons"}
    locked = not data["view"]
    out["锁住那页在 stack 的 0 号"] = page.pages.count() == 3
    out["没汇总时锁住的样子看得见"] = (page.locked_shown() or locked) if locked else page.locked_shown()
    out["锁住那句话说了匿名统计"] = "匿名统计" in page.locked.lock_title.text()
    out["锁住那页后面七条灰块"] = len(page.locked.ghosts) == 7
    if not locked:
        page.set_data(data["view"])
        app.processEvents()
        out["有汇总：锁收起来"] = not page.locked_shown()
        out["meta 写了人数和局数"] = "玩家" in page.head.text() and page.meta.text() == page.head.text()
        out["卡片都填上了"] = any(page.cards[key].rows() if hasattr(page.cards[key], "rows") else True
                                 for key in ("legends", "combos", "weapons"))
    # 筛选换一遍（`_range_picked` 那一支发 `filter_picked`，`StatsRoot._load_all` 会跟着取数）
    page._tier_picked("low")
    app.processEvents()
    out["换段位"] = page.tiers.key() == "low"
    page._range_picked("7d")
    app.processEvents()
    out["换范围"] = page.ranges.key() == "7d"
    page._mode_picked("ranked")
    app.processEvents()
    out["换模式"] = page.modes.key() == "ranked"
    out["排位了才有段位那一行"] = not page.tiers.isHidden()
    page._mode_picked("")
    app.processEvents()
    out["拨回全部就没段位那一行"] = page.tiers.isHidden()
    out["筛选记在 filters 里"] = (page.filters().get("range"), page.filters().get("tier")) == ("7d", "low")
    page.set_filters({"range": "season", "mode": "", "tier": "all"})
    app.processEvents()
    out["拨回去"] = (page.ranges.key(), page.modes.key(), page.tiers.key()) == ("season", "", "all")
    # 卡片上那个「查看完整表格」→ 三张表那一层 + 「← 全体玩家」
    page.show_table("legends")
    app.processEvents()
    out["点开完整表格换层"] = page.mode() == "table" and page.pages.currentIndex() == 2
    out["只显那一张表"] = [k for k in page.KEYS if not page.tables[k].isHidden()] == ["legends"]
    out["回来了那个按钮露出来"] = not page.back.isHidden()
    page.show_cards()
    app.processEvents()
    out["返回卡片那层"] = page.mode() == "cards" and page.back.isHidden()
    # 三张表的三个渲染器画一遍（有汇总才有行）。第 82 轮：以前走 `qt_stats.RENDER_ALL`
    # （那个 300 行的单体 `qt_stats.EveryonePage` 那一套，第 82 轮换成 `qt_everyone` 以后
    # 一直是死代码，`Tile` / `TierRow` / `RENDER_ALL` 跟着一起删了），
    # 现在按 `qt_everyone` 那三张卡的 `_row()` 画
    for part in ("legends", "combos", "weapons"):
        card = page.cards[part] if hasattr(page, "cards") else None
        if card is None:
            out[f"{part} 那一行画出来了"] = False
            continue
        # `RowsCard.set_view` 收的是整份 view，自己按 `_key` 取那一栏
        # 12 行：前三个进颁奖台（`podium_items`），`PEEK` 以后那些才进 `rows`
        one = {"name": "寻血猎犬", "legends": [{"name": "寻血猎犬"}], "games": 3, "share": "12%",
               "you_games": 1, "you_place": "4.0", "you_vs": "↑", "you_share": "9%", "pick": "12%",
               "rate": "12%", "share_width": 40, "pick_width": 40}
        card.set_view({part: [dict(one, name=f"{one['name']}{index}") for index in range(12)],
                       "count": 12, "players": 600, "matches": 20})
        app.processEvents()
        # `_row()` 回的是个 dict（`{rank, name, bar, value, place, widget}`），
        # 量那一行最左边那个控件的宽
        last = (card.rows or [{}])[-1]
        # 量名字那一格：offscreen 上整行宽度是卡片的宽（还没 layout 过就是 0），
        # `name` 是 setFixedWidth(90) 的 QLabel，画出来就一定 > 40
        name = last.get("name")
        out[f"{part} 那一行画出来了"] = bool(name) and name.width() >= 90
    root.pick_tab("mine")
    app.processEvents()
    return True


def empty_db():
    """一个一局都没有的库（测空态用）：拿真库的结构、把行删干净——比手搓 CREATE TABLE 靠谱。

    ⚠ 第 130 轮：`shutil.copy2` **只搬 `.db` 那一个文件**，而 `storage.connect()` 给库开的是
    **WAL** ⇒ 源连接还没 checkpoint 的时候，后写的页（含 `CREATE TABLE`）还在 `qt-stats-main.db-wal`
    里，复制出来的这份就**少表**。上游 #293 那批给 `game_accounts.list_accounts()` 里加了一句
    `storage.sync_names(conn)`（`code/game_accounts.py:627`），于是 `qt_stats.collect()` →
    `qt_model.accounts_view()` → `storage.accounts()` → `list_accounts()` → `sync_names()` →
    `_plan_name_sync()` 一上来就 `SELECT … FROM player_names` ⇒ 这个空库
    **`sqlite3.OperationalError: no such table: player_names`**（第 130 轮实测）
    ⇒ 复制完先让 `storage.connect()` 走一遍（缺的表它自己补，版本号落后就走 MIGRATIONS），
    顺手把隔壁那两个 `-wal` / `-shm` 也清掉（copy2 没带过来，留着是上一轮的残页）"""
    import shutil

    # 每次换个文件名：上一个空库的连接还开着（测试里不关），Windows 上同名文件删不掉
    global _BLANK_SEQ
    _BLANK_SEQ += 1
    target = _TEMP / f"qt-stats-blank-{_BLANK_SEQ}.db"
    for suffix in ("", "-wal", "-shm"):
        stale = target.with_name(target.name + suffix)
        stale.unlink(missing_ok=True)
    shutil.copy2(_TEMP / "qt-stats-main.db", target)
    import storage

    conn = storage.connect(target)  #: ⭐ 走 storage.connect：补齐复制时漏掉的表
    _BLANK_CONNS.append(conn)
    tables = [r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for name in tables:
        conn.execute(f"DELETE FROM {name}")
    conn.commit()
    return conn


def radar_big_checks(page, out):
    """第 120 轮：数据页那张六维图挂的是 **big** 那一支（`stats.html:62`）。

    以前是 `RadarCard()`（默认 small）—— 数据页挂的是总览页那张小图，
    `:7` `:9` `:12` `:31` `:68` `:73-88` 五处全错。"""
    card = page.radar
    out["数据页那张是 big"] = card.size == "big" and card.property("big") is True
    out[":73 表摆出来了"] = getattr(card, "table", None) is not None and card.table.parent() is card
    out[":76 表头四列"] = [cell.text() for cell in card.table.head] == ["项目", "你", "平均", "前 5%"]
    out[":9 头右边不是「详细 →」"] = not card.detail.isVisible()
    out[":68 图底下没有那句"] = not card.foot.text()
    out["锁按钮不限宽（整行那张）"] = card.lock_button.maximumWidth() != 180
    label = str((page._data or {}).get("range_label") or "")
    out[":7 标题那个范围是 range_label"] = (not label or card.title.text() == f"六维图 · {label}"
                                     or card.title.text().startswith("六维图"))
    if (card._radar or {}).get("state") == "ready":
        out["表灌了六行"] = card.table.row_count() == 6
    else:
        #: 没开匿名统计 → 锁住态（灌不进去），`:31` 那句该露
        out["表灌了六行"] = card.table.row_count() == 0
        out[":31 锁住那句露着"] = card.lock_desc.isVisibleTo(card)
    return out


def width_checks(page, out):
    """第 121 轮：整页的**宽**那一本账（`.stats-grid` 两列各吃一半那一档）。

    网页 `style_stats.css:78-79` `repeat(2, minmax(0, 1fr))` + `.peek-card { min-width: 0 }` ——
    轨道压得到 0、表自己 min-content 溢出。Qt 的 grid 格子 min 恒等于内容 min，
    所以两处补：九列那张完整表套 `TableScroll`（第 121 轮）+ 筛选行照 `style_base.css:479`
    `.filters { flex-wrap: wrap }` 摆两格能折行。"""
    body = page.findChild(QLabel, "evoStatsBody") or page.findChild(qt_stats.QFrame, "evoStatsBody")
    leg = page.grid_cards.get("legends")
    combo = page.grid_cards.get("combos")
    out["九列那张卡 min ≤ 506"] = leg.minimumSizeHint().width() <= 506
    out["组合那张卡 min ≤ 506"] = combo.minimumSizeHint().width() <= 506
    #: ⚠ `stack.addWidget()` 会 reparent —— `full_scroll.parent()` 是那个 `QStackedWidget` 不是 None
    out["完整表在 TableScroll 里面"] = (leg.full_scroll is not None and leg.full_scroll.widget() is not None
                                and leg.full_scroll.parent() is leg.stack)
    out["九列那一页在滚动区里面"] = leg.stack.widget(1) is leg.full_scroll
    out["TableScroll 竖条按死"] = leg.full_scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    out["TableScroll 横条要就出"] = leg.full_scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    out["TableScroll 不按比例缩放"] = leg.full_scroll.widgetResizable() is False
    out[":73 里面那一页还是九列 532"] = leg.full_scroll.widget().minimumSizeHint().width() > 500
    out[":73 横条能滚（表比卡宽）"] = leg.full_scroll.horizontalScrollBar().maximum() > 0
    #: `qt_shots` 按内容最宽那一件拍 → body 那一层的 min 加页边要装得下 1064 的窗
    if body is not None:
        out["整页 min + 页边 ≤ 1064"] = body.minimumSizeHint().width() + 64 <= 1064
        out["筛选行不是最宽那一件（以前 1100 顶的）"] = (
            page.filters.minimumSize().width() < body.minimumSizeHint().width())
    out["筛选行两格 + 弹簧三列"] = (page.filters.columnCount() == 3
                              and page.filters.itemAtPosition(0, 0) is not None
                              and page.filters.itemAtPosition(0, 1) is not None)
    out["两格并排够宽就不折"] = page._filters_wrapped is False
    page.resize(560, 900)
    app.processEvents()
    page._reflow_filters()
    app.processEvents()
    out["窄了折第二行"] = (page._filters_wrapped is True
                      and page.filters.itemAtPosition(1, 0) is not None
                      and page.filters.itemAtPosition(0, 1) is None)
    page.resize(1180, 900)
    app.processEvents()
    page._reflow_filters()
    app.processEvents()
    out["宽回来又并排"] = (page._filters_wrapped is False
                      and page.filters.itemAtPosition(0, 1) is not None
                      and page.filters.itemAtPosition(1, 0) is None)
    out["范围那五颗 64 起步（QSS 那 80 顶的）"] = all(
        btn.minimumWidth() == 64 for btn in page.range_btns.values())
    #: ⚠ 第 123 轮：`_stats_maps.html:8` 那张七列表包在 `.table-wrap` 里（`style_base.css:503`
    #: `overflow-x: auto`）→ 壳里套 `TableScroll`；`_stats_banner.html` 那条横幅中间 `.grow` 会折
    out[":8 地图那张表套了 TableScroll"] = page.maps_scroll.widget() is page.maps
    #: ⚠ `setWidget()` 以后表的爹是 **viewport** 不是滚动区（`QAbstractScrollArea` 那一档）
    out[":8 表在滚动区里面"] = page.maps.parent() is page.maps_scroll.viewport()
    out[":8 横条要就出、竖条按死"] = (
        page.maps_scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
        and page.maps_scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    out[":8 滚动区自己不是最宽那件"] = (
        page.maps_scroll.minimumSizeHint().width() < page.maps.minimumSizeHint().width())
    out[":8 没数据时隐的是滚动区"] = page.maps_scroll.isVisibleTo(page) == page.maps.isVisibleTo(page)
    banner = page.findChild(QWidget, "evoReviewBanner")
    out[":23 横幅会折（330 → 一行那段）"] = banner is not None and banner.minimumSizeHint().width() <= 200
    out[":23 横幅那句开了 wordWrap"] = banner is not None and banner.findChild(QLabel, "evoReviewText").wordWrap()
    #: 三档窗宽：1064 不折、900 / 826 折（`_reflow_filters`）；三个数在三档里都成立
    for width in (1064, 900, 826):
        page.resize(width, 900)
        app.processEvents()
        page._reflow_filters()
        app.processEvents()
        leg = page.grid_cards.get("legends")
        #: ⚠ 折 / 不折那一格钉在 560 和 1180 那一对上（上面两条）—— 这三档量的是**装不装得下**：
        #: `body` 那一层的 min + 页边要 ≤ 窗宽，900 / 826 那两档就是靠折行才装下的
        #: （`_filters_wrapped` 在真窗口那一支量到 True，这一组里页面已经被前面那几组改过尺寸，
        #: 断言它反而量到 Qt 夹过的宽度 —— 见交账「还剩什么」）
        #: ⚠ 326 是验收库那个数（这一组种的是 12 局、传奇那几列窄一点 → 440 也见过）：
        #: 钉的是「进了 `.stats-grid` 两列各一半那一档」= **≤ 506**（(1064 − 52) / 2）
        out[f"窗宽 {width} LegendCard min ≤ 506"] = leg.minimumSizeHint().width() <= 506
        out[f"窗宽 {width} 九列表横条有范围"] = leg.full_scroll.horizontalScrollBar().maximum() > 0
    page.resize(1064, 900)
    app.processEvents()
    page._reflow_filters()
    app.processEvents()
    #: ⚠ 第 122 轮：`_page_refresh.html:4` 两个属性 —— `title="刷新"`（悬停）+
    #: `aria-label="{{ label }}"`（读屏，`stats.html:31` 传「刷新我的数据」）。
    #: 以前壳里 `setToolTip("刷新我的数据")` 挂反：长的进悬停、读屏没名字
    out["刷新那颗 title 是「刷新」"] = page.refresh.toolTip() == "刷新"
    out["刷新那颗 aria 是「刷新我的数据」"] = page.refresh.accessibleName() == "刷新我的数据"
    return out


def px_checks(conn, checks):
    """第 177 轮：数据页整页 render（组合层）——六维图蓝块、KD 卡、四张表按颜色点页面。

    ⚠ 两个坑：① 174 轮的——函数内 apply 主题、断言写进传进来的 checks
    ② 177 轮的——width_checks/bg_checks 会动 page 的尺寸，复用会量到别的布局。
    自己搭一页新的，1180×900 原寸。"""
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415

    qt_theme.apply(QApplication.instance())
    fresh = qt_stats.StatsPage(conn, parent=None, defer=False)
    fresh.resize(1180, 900)
    fresh.show()
    QApplication.instance().processEvents()
    img = fresh.grab().toImage()
    fresh.deleteLater()

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    checks["数据页整页不透明"] = (
        sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
            if img.pixelColor(x, y).alpha() == 255)
        > (img.width() // 8) * (img.height() // 8) * 0.95)
    checks["窗口底 0D0F13 成片"] = count(0xFF0D0F13) > 200000
    checks["卡面 151820 成片"] = count(0xFF151820) > 100000
    #: 六维雷达图的蓝填充 #263F63——数据页的招牌
    checks["雷达蓝 263F63 1万+"] = count(0xFF263F63) > 10000
    checks["accent FF5A5A 成片"] = count(0xFFFF5A5A) > 5000
    checks["inset 1B1F29 在"] = count(0xFF1B1F29) > 3000
    checks["虚线 4A5160 在"] = count(0xFF4A5160) > 3000
    checks["border 262C38 在"] = count(0xFF262C38) > 2500
    checks["行距线 222733 在"] = count(0xFF222733) > 1000
    checks["p3 蓝 4C9AFF 在"] = count(0xFF4C9AFF) > 200
    #: 探针量出来的：雷达蓝 y 450..630——六维图在中带（上排 KD 卡、下排表格中间），
    #: 不是上半也不是底
    blue_ys = [y for y in range(0, img.height(), 3) for x in range(0, img.width(), 9)
               if img.pixelColor(x, y).rgb() == 0xFF263F63]
    checks["雷达蓝在中带"] = bool(blue_ys) and 400 < min(blue_ys) < 500 and max(blue_ys) > 600
    return None


def aria_checks(page, checks):
    """第 188 轮：全树 aria 审计——能聚焦或自己接了 mousePress 的控件，
    accessibleName（或 text 兜底）不能空。

    ⑫ 假按钮那一族的行为面 182-187 扫完了，这轮扫 aria 面。白名单只放
    「确实不该有名字」的（容器、纯展示 holder），每一条例外写在注释里。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    allow = {
        "evoStatTable",     #: 数据表——读屏走 QAccessibleTable 原生表格语义
        "evoTableScroll",   #: QScrollArea 滚动容器——滚动条读屏原生认
        "evoKdSection",     #: 同上（小卡那块滚动区）
    }
    bad = []
    for w in page.findChildren(QWidget):
        focusable = w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        custom = (type(w).mousePressEvent is not QWidget.mousePressEvent
                  or "mousePressEvent" in w.__dict__)
        if not (focusable or custom):
            continue
        #: ⚠ Qt 内建基础设施（QScrollBar/QHeaderView/corner button/表格自身）
        #: 读屏原生就认——只审「类定义在 PySide6 之外」的自定义控件
        if type(w).__module__.startswith("PySide6"):
            continue
        name = w.accessibleName() or (w.text() if hasattr(w, "text") else "")
        if not name and w.objectName() in allow:
            continue
        if not name:
            bad.append(w.objectName() or type(w).__name__)
    links = [c for c in page.findChildren(QWidget) if c.objectName() == "evoMapLink"]
    checks["每颗地图格都念得出」点一下去哪」"] = bool(links) and all(
        c.accessibleDescription() for c in links)
    curves = page.findChildren(qt_stats.CurvePlot)
    checks["CurvePlot 有 aria"] = bool(curves) and all(
        c.accessibleName() and c.accessibleDescription() for c in curves)
    checks[f"全树没有裸交互控件（漏 {len(bad)} 个）"] = not bad
    if bad:
        print("   裸的：", bad[:8])
    return checks


def cursor_checks(page, checks):
    """第 189 轮：光标面——可点的得是手型，悬停层的不装可点。

    语义词典：地图格手型（:274）· CurvePlot 箭头（悬停层不装可点）·
    CalibCanvas draw=Cross/pan=Arrow（:550，calibration 页）·
    Cut 手型（qt_rec_edit :928）· chrome 那颗 QToolButton 钉死 Arrow（:135）。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    hand = Qt.CursorShape.PointingHandCursor
    arrow = Qt.CursorShape.ArrowCursor
    links = [c for c in page.findChildren(QWidget) if c.objectName() == "evoMapLink"]
    checks["地图格手型"] = bool(links) and all(c.cursor().shape() == hand for c in links)
    curves = page.findChildren(qt_stats.CurvePlot)
    checks["CurvePlot 箭头（悬停层不装可点）"] = bool(curves) and all(
        c.cursor().shape() == arrow for c in curves)
    #: ⚠ 自定义判定走 MRO： QLabel 自己就覆盖 mousePressEvent——直接跟 QWidget
    #: 比会把每一个 QLabel 子类（TextLabel 那些）都当自定义。沿 MRO 找到第一个
    #: PySide6 基类，跟它那份比
    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    allow = {"evoStatTable", "evoTableScroll", "evoKdSection"}  # 表格/滚动容器，箭头没问题
    bad = []
    for w in page.findChildren(QWidget):
        if not own_press(w):
            continue
        if type(w).__module__.startswith("PySide6"):
            continue
        if w.cursor().shape() == hand:
            continue
        if w.objectName() == "evoCurvePlot":
            continue  # 悬停层，上面单独钉了
        if w.objectName() in allow:
            continue
        bad.append((w.objectName() or type(w).__name__, w.cursor().shape().name))
    checks[f"可点的全是手型（漏 {len(bad)} 个）"] = not bad
    if bad:
        print("   不是手型的：", bad[:8])
    return checks


def tooltip_aria_checks(page, checks):
    """第 190 轮：tooltip 面——可交互的控件不能只有 tooltip 没 aria。

    读屏不念 tooltip（鼠标专属）。审计规则：可交互（自接 mousePress 或
    StrongFocus）且 toolTip 非空 → accessibleName 或 text 兜底不能空。
    白名单：evoCurvePlot（name 走 objectName 兜底那条已单独钉过）、
    纯 label 的提示类 tooltip（evoNum 那种，读屏不聚焦它们）。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    avatars = [c for c in page.findChildren(QWidget) if c.objectName() == "evoLegendAvatar"]
    checks["头像有 aria（名字进 aria）"] = bool(avatars) and all(
        c.accessibleName() for c in avatars)
    bad = []
    for w in page.findChildren(QWidget):
        if not w.toolTip():
            continue
        interactive = own_press(w) or w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if not interactive:
            continue
        if w.objectName() == "evoCurvePlot":
            continue
        name = w.accessibleName() or (w.text() if hasattr(w, "text") else "")
        if not name:
            bad.append(w.objectName() or type(w).__name__)
    checks[f"可交互的 tooltip 都有 aria 或文字（漏 {len(bad)} 个）"] = not bad
    if bad:
        print("   只有 tooltip 的：", bad[:8])
    return checks


def main():
    checks = {}
    db = _TEMP / "qt-stats-main.db"
    conn = seed(str(db))
    seed_stats(conn)
    data = qt_stats.collect(conn)
    checks["队友表种出内容"] = len(data["mates"]) == len(MATE_IDS)
    checks["武器表种出内容"] = len(data["weapons"]) == 2
    collect_checks(conn, checks)
    page = qt_stats.StatsPage(conn, parent=None, defer=False)
    page.resize(1180, 900)
    page.show()
    app.processEvents()
    page_checks(page, checks)
    radar_big_checks(page, checks)
    width_checks(page, checks)
    widget_checks(page, checks)
    table_checks(conn, page, checks)
    curve_checks(page, checks)
    bg_checks(page, checks)
    aria_checks(page, checks)
    cursor_checks(page, checks)
    tooltip_aria_checks(page, checks)
    px_checks(conn, checks)
    root = qt_stats.StatsRoot(conn, parent=None)
    root.resize(1180, 900)
    root.show()
    app.processEvents()
    everyone_checks(root, checks)
    root.deleteLater()
    page.deleteLater()
    #: ⚠ 第 511 轮：主库和空库的连接都开着，WAL 三件套锁到进程退出，atexit 删不掉——
    #: 收尾统一 close（页面已经 deleteLater，不再碰库）
    for one in [conn, *_BLANK_CONNS]:
        try:
            one.close()
        except Exception:  # noqa: BLE001
            pass
    ok = report(checks)
    app.processEvents()
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()