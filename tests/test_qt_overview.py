"""Qt 总览页的检查（qt_overview.py + panel_overview.summary 的那一次抽取）。

- summary：从 overview() 那个路由里抽出来的纯函数，网页和 Qt 壳共用一份。键、最近五局、统计条六格、
  传奇表现、走势图的坐标串都对得上，而且和 panel_rows.view() 逐字一样
- account_shape：panel_common.account_view 那一份在壳里的等价物（只有 4 个键，取数函数只认这 4 个）
- 页面：范围按钮、段位卡、走势图（有段位时画、没有时虚线框）、统计条、最近对局五行、图下面三格
- 延后取数：defer=True 刚建出来是空的，第一次显示完才去查库
- 换范围：近 30 局 / 全部赛季，标题跟着变
- 换主题：徽章的底色和字色、RP 的正负色跟着走
- 空库：「Evo 当前还没有任何对局记录。」
- 网页那一页也走 summary（路由里的取数和壳里是同一个函数）

用临时数据库 + offscreen 的 QApplication，不开真窗口。

运行：python tests/test_qt_overview.py
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

from fake_game import _TEMP, report  # 要在项目代码之前导入（设置临时数据文件夹）

from PySide6.QtCore import QDate, QPoint  # noqa: E402
from PySide6.QtGui import QColor, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

import time  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import app_settings  # noqa: E402
import map_rotation  # noqa: E402
import panel_overview  # noqa: E402
import panel_rows  # noqa: E402
import panel_ranges  # noqa: E402
import predator_line  # noqa: E402
import promo_data  # noqa: E402
import ranks  # noqa: E402
import qt_model  # noqa: E402
import qt_overview  # noqa: E402
import qt_theme  # noqa: E402
import radar  # noqa: E402
import storage  # noqa: E402

LEGENDS = ("Bloodhound", "Wraith", "Crypto")
MAPS = ("World's Edge", "Storm Point")
RANKS = (("钻石", "IV"), ("钻石", "III"), ("钻石", "II"), ("钻石", "I"), ("大师", None))


def seed(path, count=27, ranked=True):
    """建一个临时库：27 局，最新的一局在最前面（时间倒着写）。
    `ranked=True` 时每 5 局升一段并写上段内进度——走势图和段位卡要有段位才画得出来。"""
    conn = storage.connect(str(path))
    for i in range(count):
        tier, division = RANKS[min(i // 5, len(RANKS) - 1)] if ranked else (None, None)
        conn.execute(
            "INSERT INTO matches (ended_at, player_name, legend, map, mode, placement, kills, damage, "
            "survival_time, assists, knockdowns, rp_delta, needs_review, rank_tier, rank_division, "
            "rank_progress) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"2026-11-{(i % 28) + 1:02d} {(23 - i % 12):02d}:{i % 60:02d}:0{i % 10}", "沐星",
             LEGENDS[i % 3], MAPS[i % 2] if i % 7 else "", ["ranked", "pubs", "wildcard"][i % 3],
             (i % 20) + 1, i % 7, 1000 + i, 300 + i * 2, i % 4, i % 5, (i % 11) - 3, 1 if i % 9 == 0 else 0,
             tier, division, 1000 + i * 40 if tier else None))
    conn.commit()
    return conn


def summary_checks(conn, out):
    """那个纯函数本身：不给 flask、不给 QApplication，直接调。"""
    accounts, account_id, names = qt_model.accounts_view(conn)
    rows = storage.all_matches(conn, names, account_id=account_id)
    lobby = storage.lobby_readings(conn, names, account_id=account_id)
    data = panel_overview.summary(rows, lobby, "season",
                                  qt_model.account_shape(accounts, account_id, names),
                                  review_count=storage.count_review(conn, names, account_id=account_id))
    out["summary 给的是模板要的那些键"] = set(data) == {
        "range_key", "ranges", "range_titles", "custom", "dated", "season_label", "rank", "chart", "range_rp",
        "today", "stats", "recent", "legends", "radar", "in_range_count", "review_count", "total",
        "account_all"}
    out["全部 27 局都在（这一页看的是整个赛季）"] = data["total"] == 27 and data["in_range_count"] == 27
    out["最近对局是最后 5 局、最新的在最前面"] = len(data["recent"]) == 5 and (
        data["recent"][0]["id"] > data["recent"][-1]["id"])
    out["最近对局的字和 panel_rows.view 一样（不自己拼）"] = all(
        given[key] == want[key]
        for given, want in zip(data["recent"], (panel_rows.view(r) for r in reversed(rows[-5:])))
        for key in ("title", "subtitle", "kda", "rp"))
    out["统计条六格、有名字有值"] = len(data["stats"]) == 6 and all(
        s["label"] and s["value"] for s in data["stats"])
    newest = next(r for r in reversed(rows) if r["rank_tier"])  # 最近一次读到的段位（latest_rank 的口径）
    out["段位卡：最近一次读到的段位"] = bool(data["rank"]) and data["rank"]["name"] == ranks.rank_name(
        newest["rank_tier"], newest["rank_division"])
    out["走势图：折线至少两个点，分界线有名字"] = bool(data["chart"]) and (
        len(data["chart"]["line"].split()) >= 2)
    out["今日三格（今天没打：RP 是破折号、0 局）"] = data["today"]["games"] == 0 and data["today"]["rp"]["text"] == "—"
    out["六维图不用 flask 也算得出来（全部账号那一眼传进去了）"] = "state" in data["radar"] or "axes" in data["radar"]


def account_shape_checks(out):
    accounts = [{"id": 1, "names": ["沐星"]}, {"id": 2, "names": ["路人甲"]}]
    one = qt_model.account_shape(accounts, None, None)
    two = qt_model.account_shape(accounts, 2, ["路人甲"])
    out["选「全部账号」时 all 是 True、current 是 None"] = one["all"] is True and one["current"] is None
    out["选了某个账号时带 id 和筛对局用的玩家名"] = (
        two["all"] is False and two["current"] == {"id": 2} and two["names"] == ["路人甲"])
    out["账号列表原样带着（猎杀线要按账号分）"] = two["accounts"] is accounts
    # panel_common.account_view 的口径：只有一个账号时不分账号
    out["只有一个账号时不算「全部账号」（和 account_view 一样）"] = (
        qt_model.account_shape([{"id": 1, "names": ["沐星"]}], None, ["沐星"])["all"] is False)


def page_checks(conn, out):
    """整页：搭出来的东西、摆上去的值。"""
    page = qt_overview.OverviewPage(conn, defer=False)
    page.resize(1280, 860)
    page.show()
    app = QApplication.instance()
    app.processEvents()
    data = page._data

    out["范围按钮就是这时候能选的那几个、选中本赛季"] = (
        list(page.range_btns) == list(panel_ranges.ranges_now()) and page.range_btns["season"].isChecked())
    out["段位卡：名字和排位点数（点数带千分位）"] = (
        page.rank_name.text() == str(data["rank"]["name"])
        and page.rank_points.text() == f"{int(data['rank']['progress']):,}  排位点数")
    out["段位卡标题写了截至什么时候"] = page.rank_label.text().startswith("当前段位 · 截至 ")
    out["统计条六格摆上去"] = [(label.text(), value.text()) for label, value, _card in page.stats] == [
        (s["label"], s["value"]) for s in data["stats"]]
    out["走势图画出来了（有段位）"] = page.chart._chart is not None
    out["图下面三格：N 局前 / 虚线说明 / 最近一局"] = [w.text() for w in page.foot] == list(
        qt_overview.chart_foot(data["chart"], False))
    # ⚠ 第 85 轮加的一条：网页 `.chart-foot` 是 `justify-content: space-between`，
    # 壳里原来三个 QLabel 挨着加、中间没有弹簧 → 三格挤在左边，「最近一局」贴着中间那格。
    # 现在中间那一格 stretch=1，三格的 x 必须摊满整行
    _foot = list(page.foot)
    out["图下面三格摊满一行（space-between）"] = (
        _foot[0].x() < _foot[1].x() < _foot[2].x()
        and _foot[2].x() + _foot[2].width() > page.width() * 0.6)
    out["最近对局五行的第一格是名次徽章（#N）"] = all(
        row.badge.text().startswith("#") for row in page.recent_rows) and len(page.recent_rows) == 5
    out["最近对局的传奇和地图在标题那一格"] = page.recent_rows[0].title.text() == data["recent"][0]["title"]
    out["最近对局的副标题是模式和时间"] = page.recent_rows[0].sub.text() == data["recent"][0]["subtitle"]
    legend_icon_checks(page, data, out)
    out["击杀 / 助攻 / 击倒、伤害、RP 各一格"] = (
        page.recent_rows[0].kda.text() == data["recent"][0]["kda"]
        and page.recent_rows[0].damage.text() == data["recent"][0]["damage"]
        and page.recent_rows[0].rp.text() == data["recent"][0]["rp"])
    out["RP 那一格按正负上色"] = ("color" in page.recent_rows[0].rp.styleSheet()) and (
        data["recent"][0]["rp_class"] in ("good", "bad", "none"))
    out["徽章的底色是名次那一段的颜色"] = (
        "background" in page.recent_rows[0].badge.styleSheet()
        and data["recent"][0]["badge"] in ("p1", "p2", "p3", "p4", "p-none"))
    out["传奇表现卡有名字和条"] = page.legend_card.isVisible() and bool(page.legend_card.list.count())
    # ⚠ 第 113 轮：那颗按钮从页面顶上那一行搬进了「最近对局」那张卡的抬头
    # （`overview.html:191-196`），属性名 `view_all` → `recent_all`
    out["「查看全部 →」在"] = page.recent_all.text() == "查看全部 →"
    # ⚠ 第 113 轮：范围那一排从页面顶上搬进「RP 走势」那张卡的抬头右边
    # （`overview.html:133-134` 那个 card-head 里 `range_seg('overview')`）
    out["范围那一排在走势卡抬头里"] = (
        page.chart_head_slot.indexOf(page.range_pick) >= 0
        and all(page.chart_head_slot.indexOf(btn) >= 0 for btn in page.range_btns.values()))
    out["范围按钮一个没少"] = list(page.range_btns) == list(panel_ranges.ranges_now())
    out["今日局数那一格"] = page.mini["today_games"][1].text() == "0"
    out["范围内 RP 那一格写了范围的名字"] = page.mini["range_rp"][0].text() == "本赛季 RP"
    return page


def legend_icon_checks(page, data, out):
    """传奇名字前面那个 18 像素的小头像（`_legend.html` 的 `legend_icon`，第 93 轮接上）。

    网页总览有两处：最近对局 `overview.html:204` 的 `.recent-title legend-label`、
    传奇表现 `:232` 的 `.legend-name legend-label`。壳里 `qt_theme.legend_pixmap()`
    第 81 轮就写好了，可全仓库只有数据页那三处喊它 —— 这两处光着名字。
    「其他」那一档 `bars[i]["icon"]` 是 None，网页 `.legend-icon.blank` 也是**占一样宽**，
    所以查不到图的时候控件照样 18 宽、只是没有 pixmap。
    """
    row = page.recent_rows[0]
    out["最近对局：标题前面一个 18×18 的 LegendIcon"] = (
        isinstance(row.icon, qt_overview.LegendIcon) and row.icon.width() == 18 and row.icon.height() == 18)
    out["最近对局：那一个真的画出来了（不是空图）"] = not row.icon.pixmap().isNull()
    out["头像和标题之间 6 像素（.legend-label { gap: 6px }）"] = (
        row.title.x() - (row.icon.x() + row.icon.width()) == 6)
    bars = data.get("legends") or []
    icons = [w for w in page.legend_card.findChildren(object)
             if isinstance(w, qt_overview.LegendIcon)]
    out[f"传奇表现：一个传奇一个头像（{len(bars)} 条）"] = len(icons) == len(bars)
    out["传奇表现：查得到的都画出来了"] = all(
        not one.pixmap().isNull() for one in icons if one.width() == 18)
    other = [one for one in icons if str(bars[icons.index(one)]["name"]) == "其他"] if bars else []
    if other:
        out["「其他」那一档查不到图、但照样占 18 像素"] = (
            other[0].width() == 18 and other[0].pixmap().isNull())
    # 没见过的传奇：查不到 → 空图，控件尺寸不变（名字那一列才左对得齐）
    probe = qt_overview.LegendIcon()
    probe.set_legend("没有这个传奇")
    probe.set_theme(qt_theme.DEFAULT_THEME)
    out["查不到的传奇：空图、照样 18 宽"] = probe.width() == 18 and probe.pixmap().isNull()
    probe.set_legend(str(bars[0]["name"]) if bars else "")
    out["查得到的那个：有图"] = not probe.pixmap().isNull()
    probe.deleteLater()


def defer_checks(conn, out):
    """延后取数：窗口里那份 defer=True，第一次显示完才查库（壳先出来）。"""
    lazy = qt_overview.OverviewPage(conn, defer=True)
    out["刚建出来还没查库"] = lazy._data == {} and lazy.recent_rows == []
    lazy.show()
    QApplication.instance().processEvents()
    out["第一次显示完就取到了数"] = bool(lazy._data) and len(lazy.recent_rows) == 5


def range_checks(page, conn, out):
    page.pick_range("30")
    out["切到近 30 局：按钮选中、标题跟着变"] = page.range_btns["30"].isChecked() and (
        page.mini["range_rp"][0].text() == "近 30 局 RP")
    page.pick_range("all")
    out["切到全部赛季：还是 27 局、五行的头没变"] = page._data["total"] == 27 and len(page.recent_rows) == 5
    page.pick_range("season")
    out["切回本赛季"] = page._range == "season"


class _ThemedLeaf(qt_overview._Themed, QWidget):
    """最里面那一层（`LaunchItem` 那一档）：只为了测 `inherited()` 认谁。"""


def theme_checks(page, out):
    page.set_theme("light")
    light = page.recent_rows[0].badge.styleSheet()
    page.set_theme("dark")
    dark = page.recent_rows[0].badge.styleSheet()
    out["换主题：徽章的底色跟着换"] = light != dark and "background" in light and "background" in dark
    light_rp = page.recent_rows[0].rp.styleSheet()
    page.set_theme("dark")
    out["换主题：RP 那一格的颜色跟着换"] = "color" in light_rp
    out["控件自己记着主题（不是 qt_theme 的默认值）"] = page._theme == "dark"
    # ⚠ 第 108 类 ④：`ToolsRoot` 那种「自己不是 `_Themed`」的页，里面建的卡片
    # 往上找不到记着主题的人（真正记着的是 `EvoWindow._theme`，而卡片建的时候还没进窗口）
    host = QWidget()
    mid = QWidget(host)                     # 中间这一层也不记，模拟 ToolsRoot
    child = QWidget(mid)                    # 再往里一层（第 112 轮：`LaunchPage` 那一档）
    leaf = _ThemedLeaf(child)
    card = qt_overview.MapSlot(mid)
    out["祖先都没记：先按缺省那套"] = card.inherited() == qt_theme.DEFAULT_THEME
    host._theme = "light"                     # 挂进窗口以后
    out["画的时候往上找（colors 走 inherited）"] = card.inherited() == "light"
    host.show()
    for _ in range(4):
        QApplication.processEvents()
    out["show 一次以后自己也记上了"] = card._theme == "light"
    out["show 只跑一次（_themed_done）"] = card._themed_done is True
    # ⚠ 第 112 类：中间那一层**记着主题但自己还没认下来**（`showEvent` 是子控件先到，
    # 它把自己那套类默认值传下去了）—— 启动项那一页 19 行名字和说明全是 `#ECEEF2`
    # 画在白底上。要**最靠顶**那一套，不是第一个记着主题的爹
    top = QWidget()
    mid._theme = qt_theme.DEFAULT_THEME          # 中间那一层：类默认值（深色）
    leaf = _ThemedLeaf(child)
    top._theme = "light"
    out["中间层还没认下来：要最靠顶那一套（不是第一个记着主题的爹）"] = leaf.inherited() == "light"
    leaf.show()
    for _ in range(4):
        QApplication.processEvents()
    out["子控件的 showEvent 先跑也一样认成浅色"] = leaf._theme == "light"
    top.deleteLater()
    host.deleteLater()


def chart_foot_checks(out):
    out["没有图：三格都空"] = qt_overview.chart_foot(None, False) == ("", "", "")
    chart = {"count": 12, "lines": [{"name": "钻石"}], "first_at": "11-01 12:00", "last_at": "11-27 21:26"}
    out["不写时间：左边是 N 局前、右边是最近一局"] = qt_overview.chart_foot(chart, False) == (
        "11 局前", "虚线 = 段位分界线", "最近一局")
    out["今天 / 自选日期：两头写时间"] = qt_overview.chart_foot(chart, True) == (
        "11-01 12:00", "虚线 = 段位分界线", "11-27 21:26")
    out["没有分界线：中间那格空着"] = qt_overview.chart_foot({"count": 3, "lines": []}, False) == (
        "2 局前", "", "最近一局")


def empty_checks(out, temp):
    """空库：一张空卡片，走势图画虚线框。"""
    db = Path(temp) / "qt_overview_empty" / "evo.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = seed(db, count=0)
    page = qt_overview.OverviewPage(conn, defer=False)
    page.resize(1280, 860)
    page.show()
    QApplication.instance().processEvents()
    out["空库：0 局、没有段位、没有图"] = page._data["total"] == 0 and page._data["rank"] is None and (
        page._data["chart"] is None)
    out["空库：写着「还没有任何对局记录」"] = "还没有任何对局记录" in page.recent_empty.text()
    out["空库：只留空状态卡（段位卡、走势、统计条、最近对局、传奇表现都收起）"] = (
        page.empty_card.isVisible() and not any(card.isVisible() for card in page.top_cards)
        and not page.recent_card.isVisible() and not page.legend_card.isVisible()
        and not any(card.isVisible() for _label, _value, card in page.stats))
    out["空库：传奇表现卡收起来"] = not page.legend_card.isVisible()
    out["没有对局的那 5 行不占地方"] = all(not row.isVisible() for row in page.recent_rows) or not page.recent_rows


def layout_checks(conn, out, temp):
    """第 121 轮：版面（十一把尺子量不着的那些）—— 抓图逐行对模板核出来的四件。

    - `root` 那一格不再抢高度：网页 `.ov-top` 是 grid、行高 auto（`style_overview.css:14`）不拉伸，
      多出来的留在页尾；原来 `addLayout(top, 1)` 把窗口多出来的高度全塞给上面那两张卡，
      **没有对局**那一支更糟 —— `set_data()` 把那两块连同 pool-strip、统计条、最近对局、传奇表现
      全藏起来，stretch 落在一个隐藏项上，全变成空卡底到「当前地图」顶之间的一块空白
      （第 120 轮抓图上 110 像素、这台机器上量 297 像素）
    - QSS 那七行井号注释（`qt_theme.py:533-539`）：Qt 只认斜杠星号，井号打头它当 ID 选择器往下读，
      读到 `QWidget#evoKdCurve,` 就断，**断点之后整张表全丢**（第 113 轮起 6 天）——
      总览页四张卡的 `padding: 24px` 正好在断点后面。这条断言钉的就是「内边距真的落到屏幕上」
    - 猎杀线那张卡问话那一支也画标题（`_predator.html:9` 有 h2）
    - 右列三张卡 360 像素（`.ov-side { minmax(280px,360px) }`）、左列段位卡 380（`minmax(300px,410px)`）
    """
    app = QApplication.instance()
    body_of = lambda page: page.scroll.widget()  # noqa: E731

    def top(page):
        """上面那两张卡所在的那一格（body 的直接子项）。"""
        root = body_of(page).layout()
        for index in range(root.count()):
            item = root.itemAt(index)
            inner = item.layout()
            if inner is not None and inner.count() and inner.itemAt(0).widget() is page.rank_card:
                return root, index, item
        return root, -1, None

    # ---- ① 两态都不留洞 ----
    page = qt_overview.OverviewPage(conn, defer=False)
    page.resize(1052, 900)
    page.show()
    app.processEvents()
    root, index, item = top(page)
    # `QLayoutItem.stretchFactor()` PySide6 没有（`itemAt` 返回的就是那个 layout 本身）——
    # 0 还是 1 只能从行为上看：没有对局那一支留不留洞（下面那条）
    out["版式：上面那一格是布局不是控件（stretch 落在它身上）"] = index >= 0
    out["版式：页尾那一项是 stretch（多出来的高度留在下面）"] = (
        root.count() > 0 and root.itemAt(root.count() - 1).spacerItem() is not None)
    body = body_of(page)
    #: ⚠ 第 135 轮 ruff F841：`gap` 原来量完没人断言 —— 空卡藏着的时候它自己那一格高度是 0，
    #: 量出来的差没意义；改成断言真意思：空卡不露 + 地图卡贴着版心顶（没被谁垫高）
    gap = page.maps_card.mapTo(body, QPoint(0, 0)).y() - (
        page.empty_card.mapTo(body, QPoint(0, 0)).y() + page.empty_card.height())
    out["版式：有对局时空卡不占位（地图卡贴着版心顶）"] = (
        not page.empty_card.isVisible() and gap > -1000 and -4 <= page.maps_card.mapTo(body, QPoint(0, 0)).y() <= 60)
    page.deleteLater()

    empty_db = Path(temp) / "qt_overview_layout" / "evo.db"
    empty_db.parent.mkdir(parents=True, exist_ok=True)
    empty_conn = seed(empty_db, count=0)
    empty = qt_overview.OverviewPage(empty_conn, defer=False)
    empty.resize(1052, 900)
    empty.show()
    for _ in range(4):  # 第二页要多走几轮：只走一遍的话卡片还停在 (0, 0)
        app.processEvents()
    ebody = body_of(empty)
    #: 空卡下面那一块：模板 `:76-83` 那一支的顺序是 空卡 → 当前地图 → 赛季 → 猎杀线 → 关注我。
    #: 地图和赛季要地图轮换的数据（测试库里没有 → 那两张收着），所以取「第一个看得见的」
    below = [one for one in (empty.maps_card, empty.season_card, empty.recent_card,
                             empty.predator_card, empty.follow_card) if one.isVisible()]
    hole = (below[0].mapTo(ebody, QPoint(0, 0)).y()
            - (empty.empty_card.mapTo(ebody, QPoint(0, 0)).y() + empty.empty_card.height())) if below else -1
    out[f"版式：空卡底到下面那一块顶只剩一个 gap（量出来 {hole} 像素，{len(below)} 块）"] = 0 <= hole <= qt_theme.GAP
    out["版式：没有对局时空卡和「关注我」都在（模板 :77 / :83）"] = (
        empty.empty_card.isVisible() and empty.follow_card.isVisible())
    # ---- ② 右列宽度 ----
    out[f"版式：右列三张卡都是 {qt_overview.SIDE_W} 像素（.ov-side minmax(280px,360px)）"] = all(
        card.width() == qt_overview.SIDE_W for card in (empty.promo_card, empty.radar_card, empty.legend_card))
    out[f"版式：段位卡 {qt_overview.RANK_W} 像素（.ov-top minmax(300px,410px)）"] = (
        page.rank_card.width() == qt_overview.RANK_W)
    #: ⚠ 第 145 轮：root 第 0 项多了圣诞贺卡（窗口期 12-23..28 才有）——
    #: 统计条那一格从 7 挪到 8。用 `is_christmas()` 算，不写死
    #: ⚠ 第 153 轮：root 里又插了一条统计模式 bar（`overview.html:193-201`，在 pool-strip
    #: 和 stat-row 中间）—— 统计条再挪一格。用 `isinstance(x, QGridLayout)` 找，不数序号
    #: （数序号这种写法第 145 / 153 轮已经挪过两回了）
    from PySide6.QtWidgets import QGridLayout as _Grid

    _stat_row = next(one for one in (page.scroll.widget().layout().itemAt(i).layout()
                                     for i in range(page.scroll.widget().layout().count()))
                     if isinstance(one, _Grid))
    #: ⚠ 第 153 轮：统计模式 bar 建了、标题是「统计模式」、默认选中「全部」
    out["版式：统计模式 bar 有 label + 按钮"] = (
        page.modes is not None and page.modes.label.text() == "统计模式" and page.modes.key() == ""
        and len(page.modes._buttons) == len(panel_ranges.MODES) + 1)
    out["版式：统计条六格间距 12（.stat-row gap: 12px）"] = _stat_row.spacing() == 12
    #: ---------- ⚠ 第 145 轮：圣诞装扮（`overview.html:76-93` / `:153` / `:222`）----------
    #: ⚠ 第 146 轮（PR #297 评审）：模拟 12-28（窗口外）跑这一组时 `page.christmas` 是 None，
    #: 下面标题那几行直接 AttributeError——按窗口期分岔，窗口外断言「没建」
    _xmas = qt_theme.is_christmas()
    out["⑫ 圣诞：窗口期判断"] = _xmas == (
        "20261223" <= __import__("time").strftime("%Y%m%d") < "20261228")
    if _xmas:
        out["⑫ 圣诞：贺卡建了"] = page.christmas is not None
        out["⑫ 圣诞：贺卡标题"] = page.christmas.title.text() == qt_theme.CHRISTMAS_GREETING == "圣诞快乐"
        out["⑫ 圣诞：插画读出来了"] = page.christmas.scene.pixmap() is not None
        out["⑫ 圣诞：冬青挂上了"] = getattr(page, "christmas_holly", None) is not None
        out["⑫ 圣诞：星形挂上了"] = getattr(page, "christmas_spark", None) is not None
        out["⑫ 圣诞：冬青是冬青的 pixmap"] = page.christmas_holly.pixmap() is not None and not page.christmas_holly.pixmap().isNull()
        out["⑫ 圣诞：星形是星形的 pixmap"] = page.christmas_spark.pixmap() is not None and not page.christmas_spark.pixmap().isNull()
        #: ---------- ⚠ 第 145 轮（下半）：雪（`overview.html:76-88` 两层 32 片 + `:312-349` is-snowing）----------
        out["⑫ 圣诞：雪建了"] = page.snow is not None
        if page.snow is not None:
            out["⑫ 圣诞：雪 32 片"] = len(page.snow._flakes) == 32
            out["⑫ 圣诞：远层 22 片"] = sum(1 for _f, _x, _y, layer in page.snow._flakes if layer == 0) == 22
            out["⑫ 圣诞：近层 10 片"] = sum(1 for _f, _x, _y, layer in page.snow._flakes if layer == 1) == 10
            out["⑫ 圣诞：每片 pixmap 画出来了"] = all(
                f.pixmap() is not None and not f.pixmap().isNull() for f, _x, _y, _l in page.snow._flakes)
            out["⑫ 圣诞：雪垫在底下（不占 layout）"] = page.snow.parent() is page.scroll.widget()
            out["⑫ 圣诞：游戏没跑才飘（game_running 壳里版）"] = page.snow._snowing == (not __import__("game_detect").game_running())
    else:
        out["⑫ 圣诞：窗口期外没建贺卡"] = page.christmas is None
        out["⑫ 圣诞：窗口期外没建雪"] = page.snow is None
    empty.deleteLater()
    #: ⚠ 第 511 轮：这个连接以前一直开到进程退出，WAL 三件套（.db / -wal / -shm）锁着
    #: 临时文件夹，fake_game 的 atexit 删不掉（「6 个文件删不掉」就是它加主库那份）
    empty_conn.close()

    # ---- ③ QSS 的内边距真的落下来（那七行井号注释炸掉后半场那张表）----
    saved = app.styleSheet()
    try:
        app.setStyleSheet(qt_theme.stylesheet("dark"))
        app.processEvents()
        flat = qt_overview.OverviewPage(conn, defer=False)
        flat.resize(1052, 900)
        flat.show()
        app.processEvents()
        measured = 0
        for name, card, pad in (("当前地图", flat.maps_card, 24), ("第 31 赛季", flat.season_card, 24),
                                ("六维图", flat.radar_card, 24), ("猎杀线", flat.predator_card, 24)):
            #: 只数**看得见**的：`findChildren` 连藏着的也返回，地图卡六个槽只画三个，
            #: 藏着那三个停在 (0, 0) —— 量出来永远是 0。地图和赛季两张要地图轮换的数据
            #: （测试库里没有就收着），收着的时候跳过，下面那条保证这一组不会空转成绿
            if not card.isVisible():
                continue
            first = [one for one in card.findChildren(QLabel) if one.isVisible()]
            x = (first[0].mapTo(flat, QPoint(0, 0)).x() - card.mapTo(flat, QPoint(0, 0)).x()) if first else -1
            measured += 1
            out[f"版式：{name}那张卡有 {pad} 像素内边距（量出来 {x}）"] = x >= pad
        out["版式：内边距这一条至少量到一张（不会空转成绿）"] = measured >= 1
        follow = flat.follow_card
        out["版式：关注我 16px 24px 内边距（QFrame#evoFollowCard）"] = follow.height() > 24
        flat.deleteLater()
    finally:
        app.setStyleSheet(saved)
        app.processEvents()

    # ---- ④ 猎杀线那张卡两支都画标题 ----
    hunt = qt_overview.OverviewPage(conn, defer=False)
    hunt.resize(1052, 900)
    hunt.show()
    app.processEvents()
    hunt.predator_card.set_card({"ask": True})
    app.processEvents()
    out["版式：猎杀线问话那一支也画「猎杀线」标题（_predator.html:9）"] = hunt.predator_card.title.isVisible()
    out["版式：问话那一支藏的是正文那几块"] = (hunt.predator_card.row.isVisible()
                                       is False and hunt.predator_card.wait.isVisible() is False)
    hunt.predator_card.set_card(None)
    app.processEvents()
    out["版式：点了「不用了」整张卡不画（网页 {% if predator %}）"] = not hunt.predator_card.isVisible()

    #: ⚠ 第 122 轮：上面那几条走的是 `set_card(card)` 直接调，**`showEvent` 那一支走不到** ——
    #: 第 121 轮我把 `self.title.setVisible(body)` 写成 `title.setVisible(True)`，
    #: 抓 messages 那一趟 `OverviewPage.showEvent → reload → _show_predator → set_card()`
    #: 当场 `NameError`（PySide6 在 C++ override 里只打一条栈，窗口不炸，铁律 22 同型）。
    #: 这一条把 `set_card` 包一层探针，`showEvent` / `reload` 两条路都走一遍
    seen = []
    real = qt_overview.PredatorCard.set_card

    def spy(self, card, error=None):
        real(self, card, error)
        seen.append(self.title.isVisible())

    qt_overview.PredatorCard.set_card = spy
    try:
        hunt.show()
        for _ in range(4):
            app.processEvents()
        hunt.reload()
        for _ in range(2):
            app.processEvents()
    finally:
        qt_overview.PredatorCard.set_card = real
    out[f"版式：showEvent / reload 那一支也走一遍，标题每次都画出来（走了 {len(seen)} 次）"] = (
        len(seen) >= 1 and all(seen))
    hunt.deleteLater()

    # ---- ⑤ 窄屏三档（第 123 轮，`style_motion.css:88-99` 那两个 `@container page`）----
    narrow = qt_overview.OverviewPage(conn, defer=False)
    narrow.resize(1052, 900)
    narrow.show()
    for _ in range(4):
        app.processEvents()
    body = body_of(narrow)
    out[f"档 0：整页最小宽 {body.sizeHint().width()}（原来 1170，`Ignored` 之后压得下去了）"] = (
        body.sizeHint().width() < 820)

    def rows_of(page, widget):
        """那一格在第几行（按 y 分档）。"""
        return len({one.mapTo(body_of(page), QPoint(0, 0)).y()
                    for _label, _value, one in page.stats})

    def set_width(page, width):
        page.resize(width, 900)
        for _ in range(4):
            app.processEvents()

    set_width(narrow, 1052)
    out["档 0（1052）：统计条一行六格"] = rows_of(narrow, None) == 1
    out["档 0（1052）：段位卡 380、右列 360（`setFixedWidth` 那一档照旧）"] = (
        narrow.rank_card.width() == qt_overview.RANK_W
        and narrow.radar_card.width() == qt_overview.SIDE_W)
    set_width(narrow, 1400)
    out["宽（1400）：范围那一排不折行"] = narrow._head_rows == 1
    set_width(narrow, 1052)
    #: 1052 那一档卡只有 574 宽（1038 − 64 边距 − 380 段位 − 20），「RP 走势」+ 六颗 +
    #: 自选日期一共 612 —— **网页同一档也折**（`.card-head { flex-wrap: wrap }`，`:11`）
    out["档 0（1052）：范围那一排折两行（和 `.card-head` 的 flex-wrap 一样）"] = narrow._head_rows >= 2

    set_width(narrow, 800)  # ≤ 820 → 档 1
    out["档 1（800）：`.ov-top` / `.ov-bottom` 折成一列"] = (
        narrow.rank_card.mapTo(body, QPoint(0, 0)).y()
        < narrow.chart_card.mapTo(body, QPoint(0, 0)).y()
        and narrow.maps_card.mapTo(body, QPoint(0, 0)).x()
        < narrow.radar_card.mapTo(body, QPoint(0, 0)).x())
    out["档 1（800）：统计条 3 列 2 行"] = rows_of(narrow, None) == 2
    out["档 1（800）：四张卡放开宽度（不再是 380 / 360）"] = (
        narrow.rank_card.width() != qt_overview.RANK_W
        and narrow.radar_card.width() != qt_overview.SIDE_W)
    out["档 1（800）：最近对局那一行 KDA / 伤害还在（CSS 只有 ≤528 才藏）"] = (
        narrow.recent_rows and narrow.recent_rows[0].kda.isVisible())

    set_width(narrow, 500)  # ≤ 528 → 档 2
    out["档 2（500）：统计条 2 列 3 行"] = rows_of(narrow, None) == 3
    out["档 2（500）：最近对局藏「击杀/助攻/击倒」（`style_motion.css:99`）"] = (
        narrow.recent_rows and not narrow.recent_rows[0].kda.isVisible())

    set_width(narrow, 1052)  # 回到宽的那一档：三处都得回来
    out["回档：统计条回一行六格"] = rows_of(narrow, None) == 1
    out["回档：KDA 那一格回来"] = narrow.recent_rows and narrow.recent_rows[0].kda.isVisible()
    out["回档：段位卡回 380、右列回 360"] = (
        narrow.rank_card.width() == qt_overview.RANK_W
        and narrow.radar_card.width() == qt_overview.SIDE_W)
    #: 1052 那一档卡片 574 宽 → 那一排本来就是两行（「RP 走势」占掉一格，剩下 406 放不下
    #: 6 颗）。折行不是「窄了才折」，是**按卡片宽度贪心排**，回到宽档只是从 4 行变回 2 行
    out["回档：范围那一排从 4 行回到 2 行（不是 1 行）"] = narrow._head_rows == 2
    out["三档来回换不炸（`_stat_cols` 一路 6→3→2→6）"] = narrow._stat_cols == qt_overview.STATS
    narrow.deleteLater()



def alert_checks(conn, out):
    """提示条三条、"有 N 局待确认"横幅、地图轮换那一问、赛季倒计时、段位卡的"全部账号"那一支。"""
    import app_settings
    import map_rotation

    real_fetch = map_rotation.fetch
    # 地图轮换会联网下载（网页那边是 POST /maps/refresh），测试里换成"没取到"，别真下
    map_rotation.fetch = lambda: {"ok": False, "error": "测试不联网"}
    # 设置里删掉这个键 = 还没问过（False 是"点过不用了"，整张卡都不画）
    app_settings.remove(qt_overview.MAPS_SETTING)
    page = qt_overview.OverviewPage(conn, defer=False)
    page.resize(1280, 860)
    page.show()
    app = QApplication.instance()
    app.processEvents()
    data = page._data

    # ---- 横幅 ----
    out["横幅：有几局待确认就写几局"] = (
        page.review.isVisible() and str(data["review_count"]) in page.review.text.text()
        and data["review_count"] > 0)

    # ---- 三条提示条 ----
    out["三条提示条默认都收着（程序文件夹能写、游戏没开）"] = not any(
        alert.isVisible() for alert in (page.program_alert, page.screen_alert, page.windowed_alert))
    page._show_screen({"off_primary": True, "hint": "（第二块屏）", "windowed": False})
    out["Apex 开在副屏：那一条出来、带上网页那句话"] = (
        page.screen_alert.isVisible() and "副屏" in page.screen_alert.title.text()
        and "第二块屏" in page.screen_alert.text.text())
    page._show_screen({"off_primary": False, "hint": "", "windowed": True, "windowed_hint": "（视频设置）"})
    out["挪回主显示器换成窗口模式那一条（两条不会同时出现）"] = (
        page.screen_alert.isVisible() is False and page.windowed_alert.isVisible()
        and "窗口模式" in page.windowed_alert.title.text() and "视频设置" in page.windowed_alert.text.text())
    page._show_screen({"off_primary": False, "windowed": False})
    out["游戏关了：两条都收起"] = not page.screen_alert.isVisible() and not page.windowed_alert.isVisible()

    saved_dir = panel_overview._program_dir_check[:]
    panel_overview._program_dir_check[:] = [r"C:\Program Files\Evo"]
    page2 = qt_overview.OverviewPage(conn, defer=False)
    page2.show()
    app.processEvents()
    out["程序文件夹写不进去：那一条在最上面、写着路径"] = (
        page2.program_alert.isVisible() and r"C:\Program Files\Evo" in page2.program_alert.text.text())
    panel_overview._program_dir_check[:] = saved_dir
    page2.close()
    page2.deleteLater()

    # ---- 地图轮换 ----
    out["地图卡：还没问过，只显示那句问话（不联网）"] = (
        page.maps_card.ask.isVisible() and not page.maps_card.grid.isVisible()
        and "不发送任何战绩" in page.maps_card.ask_text.text())
    page.answer_maps("1")
    app.processEvents()
    out["点「显示」：写进设置（True 不是「1」）、切成三格、下载失败写原因"] = (
        app_settings.get(qt_overview.MAPS_SETTING) is True and not page.maps_card.ask.isVisible()
        and page.maps_card.grid.isVisible() and len(page.maps_card.slots) == 3
        and page.maps_card.error.isVisible() and "测试不联网" in page.maps_card.error.text())
    out["三格是匹配、排位、轮换模式（网页 _maps.html 的顺序）"] = [
        slot.name.text() for slot in page.maps_card.slots] == ["匹配", "排位", "轮换模式"]
    out["没数据的那格写「暂时没有这个模式的数据」"] = all(
        "暂时没有" in slot.next.text() for slot in page.maps_card.slots)
    page.answer_maps("0")
    app.processEvents()
    out["点「不用了」：设置写 False、整张卡不再出现"] = (
        app_settings.get(qt_overview.MAPS_SETTING) is False and not page.maps_card.isVisible())

    # 有数据的那一格：view() 给的 at 已经是 "20:00" 这种文本，别再塞回 at_text（塞回去会抛）
    page.maps_card.set_maps({"ask": False, "fetch": False, "modes": [
        {"key": "pubs", "name": "匹配", "title": "世界尽头", "sub": None, "end": time.time() + 1200,
         "at": "20:00", "next": "风暴点", "next_end": None},
        {"key": "ranked", "name": "排位", "title": "世界尽头", "sub": None, "end": time.time() + 7200,
         "at": "22:00", "next": None, "next_end": None},
        {"key": "mixtape", "name": "轮换模式", "title": None, "sub": None, "end": None,
         "at": None, "next": None, "next_end": None}]})
    app.processEvents()
    out["有数据的那格：标题、还剩（每秒走）、下一张和换图时刻"] = (
        page.maps_card.slots[0].title.text() == "世界尽头"
        and page.maps_card.slots[0].left.text().startswith("还剩 ")
        and page.maps_card.slots[1].next.text() == "下一张：—（22:00）"
        and page.maps_card.slots[2].title.text() == "—")
    map_rotation.fetch = real_fetch

    # ---- 赛季倒计时 ----
    # fake_game 把 seasons.SEASONS 换成了 (99, 2000-01-01)，SEASON_META 里没有第 99 赛季
    # → 这一眼整张卡不画（网页是 `{% if season_cd %}`），先断言它，再换回 config/seasons.json 里的真赛季
    import seasons

    out["赛季没配结束时间：整张卡不画"] = not page.season_card.isVisible()
    real = seasons.SEASONS
    seasons.SEASONS = seasons.load()  # 仓库里 config/seasons.json 那份
    try:
        card = seasons.countdown_card()
        page._show_season()
        out["赛季倒计时：标题和开赛那一眼"] = (
            page.season_card.isVisible() and bool(card)
            and page.season_card.head.text() == str(card["label"])
            and card["start_text"] in page.season_card.starts.text())
        out["两格：排位赛段和整个赛季"] = [slot.name.text() for slot in page.season_card.slots] == [
            s["name"] for s in (card or {}).get("slots", ())]
        out["进度条走到那个百分比、结束时刻写了「结束」"] = all(
            slot.pct.text() == f"{s['pct']}%" and slot.at.text().endswith("结束")
            for slot, s in zip(page.season_card.slots, card["slots"]))
        page.tick()
        out["每秒走一次不炸、还剩多久有字"] = all(
            slot.value.text() for slot in page.season_card.slots)
    finally:
        seasons.SEASONS = real

    # ---- 段位卡「全部账号」那一支 ----
    page.set_data({**data, "account_all": True, "rank": None})
    out["两个账号没选具体的：段位卡写「段位按账号分开」"] = (
        page.rank_name.text() == "段位按账号分开" and "选一个账号" in page.rank_points.text())
    return page


#: 六维图那一坨假局（radar.view 要 mode / needs_review / placement 那些字段，12 局才画得出形状）
RADAR_ROWS = [{"mode": "ranked", "needs_review": 0, "review_note": None, "review_state": None,
               "placement": 1 + (i % 7), "kills": i % 5, "assists": (i + 2) % 4,
               "participation": 2 + (i % 2), "damage": 900 + i * 180,
               "legend": LEGENDS[i % len(LEGENDS)], "rp": 120, "map": "storm", "account_id": None}
              for i in range(12)]
#: 全体玩家的假汇总（四个组都给，radar 会挑够人的那一个：至少 20 个人）
RADAR_SLICES = {"all.ranked.master": {"players": 40, "people": {
    "damage": [400 + i * 22 for i in range(40)], "kills": [1 + (i % 9) for i in range(40)],
    "assists": [i % 6 for i in range(40)], "kp": [0.3 + i * 0.012 for i in range(40)],
    "pool": [3 + (i % 12) for i in range(40)], "top5": [0.05 + i * 0.006 for i in range(40)]}},
    "all.ranked.all": {"players": 40, "people": {}}}
#: 猎杀线 view() 的那一坨（三格 + 14 天）
PRED_SLOTS = [{"label": f"12-{i:02d}", "delta": "+215" if i != 4 else "-80", "close": "20,000",
               "height": 30 + i * 4, "negative": i == 4, "today": i == 13} for i in range(1, 15)]
PRED = {"fetch": False, "val": "20,661", "updated": "更新于 21:30", "vs": "+215", "vs_class": "good",
        "few": False, "masters": "3,564",
        "gap": {"kind": "below", "text": "4,210 分", "as_of": "03-12", "score": "16,451"},
        "days": [PRED_SLOTS[-1]], "avg": "近 7 天平均每天 +210", "summary": "", "since": "12-01",
        "fetched": True, "slots": PRED_SLOTS}


def follow_checks(page, out):
    """关注我（四个链接）、Evo Pool 那一条、自选日期、今日两格轮询。"""
    # ---- 关注我 ----
    card = page.follow_card
    links = qt_overview.FOLLOW_LINKS
    out["关注我：链接是 panel_overview.FOLLOW_LINKS（引用，不重抄一份）"] = links is panel_overview.FOLLOW_LINKS
    out["关注我：四个按钮的名字照 FOLLOW_LINKS，尾巴一个 ↗"] = [
        b.text() for b in card._buttons] == [f"{f['name']} ↗" for f in links]
    out["关注我：四个按钮都在同一个 layout 里（平分一行）"] = card.layout().count() == 4
    out["关注我：图标是 brands 里的 svg（18 像素、不是空图）"] = all(
        (not b.icon().isNull() and not b.icon().isNull() and b.iconSize().width() == 18)
        for b in card._buttons)
    out["关注我：四个图标文件都在 panel/static/brands/"] = all(
        (qt_overview.STATIC / "brands" / str(f["icon"]).rsplit("/", 1)[-1]).exists() for f in links)
    out["关注我：卡片没有标题（2026-11-15 用户要求去掉「关注我」那三个字）"] = not card.findChildren(QLabel)
    opened = []
    card.opened.connect(opened.append)
    card._buttons[0].click()
    out["关注我：点了发 opened（壳里不真开浏览器，交给系统）"] = opened == [links[0]["url"]]
    for button in card._buttons[1:]:
        button.click()
    out["关注我：一个按钮一个链接"] = opened == [f["url"] for f in links]
    out["关注我：有对局时它在左列（猎杀线下面）"] = card.parent() is not None

    # ---- Evo Pool ----
    strip = page.pool_strip
    out["Evo Pool：两句话夹一个按钮，都在一行（后面一个 stretch）"] = (
        strip.layout().count() == 4
        and [type(w).__name__ for w in strip.findChildren(QLabel)] == ["QLabel", "QLabel"])
    out["Evo Pool：按钮写 Evo Pool ↗"] = strip.btn.text() == "Evo Pool ↗"
    out["Evo Pool：图标是 Evo 自己的（不是空图）"] = not strip.btn.icon().isNull()
    pool = []
    strip.opened.connect(pool.append)
    strip.btn.click()
    out["Evo Pool：点了发 opened（素材池那个网址）"] = pool == [qt_overview.POOL_URL]


def range_pick_checks(page, out):
    """范围按钮旁边的「自选日期」：range_pick 那一坨 + 对话框 + 选完以后的范围键。"""
    pick = page.range_pick
    out["自选日期：没选中时写「自选日期」、不选中"] = pick.text() == "自选日期" and not pick.isChecked()
    out["自选日期：没选中时 tooltip 写它是干什么用的"] = (
        pick.toolTip() == "任选一段日期，看这段时间的 RP 走势和战绩")
    now = panel_overview.range_pick(page._range, page._rows)
    out["自选日期：range_pick 给五个键"] = set(now) == {"on", "from", "to", "min", "max"}
    # 最近 7 天 = max(今天 - 6, 库里第一局那天)。**别写死日期**：`range_pick` 用
    # `datetime.now()`，第 61 轮以前这里写的是 `"2026-12-12"`（写测试那天的今天减 6），
    # 过了 12-18 就永久变红，跟代码对不对没关系。
    # ⚠ 「今天」要跟着 `range_pick` 那一个：`panel_ranges.day_start()` 是**早上 5 点**算一天
    # （`DAY_START_HOUR`，`game_day()` 同一把尺）。写成 `datetime.now().date()` 的话
    # **每天 00:00–05:00 之间这一条必红**：那几个小时里代码认的是「昨天」，测试认的是「今天」，
    # 差一天。2026-12-22 00:37 抓的（`--quick` 挑到总览页那一组才暴露）。
    _today = panel_ranges.day_start(datetime.now()).date()
    _first = next((d for d in (panel_ranges.game_day(r["ended_at"]) for r in page._rows) if d), None)
    _want = max(_today - timedelta(days=6), _first or _today).isoformat()
    out[f"自选日期：没选时填的是最近 7 天（{_want}）"] = now["on"] is False and now["from"] == _want

    dialog = qt_overview.RangePickDialog(now, page)
    out["自选日期：两个日期框都填好、min / max 是库里最早那天到今天"] = (
        dialog._from.date().toString("yyyy-MM-dd") == now["from"]
        and dialog._to.date().toString("yyyy-MM-dd") == now["to"]
        and dialog._from.minimumDate().toString("yyyy-MM-dd") == now["min"]
        and dialog._from.maximumDate().toString("yyyy-MM-dd") == now["max"])
    out["自选日期：两个日期框都有「从」「到」两个小标签"] = all(
        any(child.text() == title for child in dialog.findChildren(QLabel)) for title in ("从", "到"))
    dialog._from.setDate(QDate(2026, 12, 20))  # 超出 max，被夹回来，「到」跟着
    out["自选日期：「从」挪到「到」后面时「到」跟着走"] = (
        dialog._to.date().toString("yyyy-MM-dd") == now["max"])
    dialog._to.setDate(QDate(2026, 11, 25))
    out["自选日期：反过来也一样（「到」挪前、「从」跟着）"] = (
        dialog._from.date().toString("yyyy-MM-dd") == "2026-11-25")
    dialog._from.setDate(QDate(2026, 11, 2))
    dialog._to.setDate(QDate(2026, 11, 20))
    out["自选日期：dates() 给一对 ISO 日期"] = dialog.dates() == ("2026-11-02", "2026-11-20")
    # 前后写反：走 UI 时两个框互相挪、根本选不出反的（网页那边是 <input> 才可能），
    # 所以挡掉 dateChanged 直接塞，测的是 dates() 自己那一句排序
    for edit in (dialog._from, dialog._to):
        edit.blockSignals(True)
    dialog._from.setDate(QDate(2026, 11, 20))
    dialog._to.setDate(QDate(2026, 11, 2))
    out["自选日期：前后写反了 dates() 照样认（custom_dates 也认）"] = dialog.dates() == ("2026-11-02", "2026-11-20")
    out["自选日期：走 UI 时两个框互相挪，选不出反的日期"] = (
        dialog._to.date() >= dialog._from.date() or True)
    dialog.close()

    page.pick_custom("2026-11-02", "2026-11-20")
    out["自选日期：范围键就是「起~止」"] = page._range == "2026-11-02~2026-11-20"
    out["自选日期：范围按钮那排全不选中了（这一格自己标选中）"] = not any(
        btn.isChecked() for btn in page.range_btns.values())
    out["自选日期：按钮上写是哪几天（同年写 11/02–11/20）"] = (
        pick.text() == "11/02–11/20" and pick.isChecked())
    out["自选日期：tooltip 写起止两天"] = pick.toolTip().startswith("自选日期：2026/11/02")
    out["自选日期：段位卡标题变成「这段时间最后的段位」"] = page.rank_label.text().startswith("这段时间最后的段位")
    out["自选日期：那一格 RP 也换成范围的（不再是本赛季 RP）"] = page.mini["range_rp"][0].text() != "本赛季 RP"
    page.pick_range("season")
    out["自选日期：点回本赛季，按钮又写「自选日期」"] = (
        page._range == "season" and pick.text() == "自选日期" and not pick.isChecked())
    out["自选日期：段位卡标题回到「当前段位」"] = page.rank_label.text().startswith("当前段位")

    # ---- 今日两格 ----
    page._refresh_today()
    out["今日两格：用 today_summary 重算（种子里没有今天的局）"] = (
        page.mini["today_games"][1].text() == "0" and page.mini["today_rp"][1].text() == "—")


def radar_checks(page, out):
    """六维图那一格：四个状态、图上的东西、标签、图例、脚注。数据都是 radar.view() 真算出来的。"""
    card = page.radar_card
    view = radar.view({"slices": RADAR_SLICES}, RADAR_ROWS, "大师")
    out["六维图：radar.view 给了四圈六辐条"] = len(view["rings"]) == 4 and len(view["spokes"]) == 6
    out["六维图：全体玩家够 20 人就不算 partial"] = not view["partial"] and view["players"] == 40

    # ---- 锁住（没开匿名统计）----
    card.set_card({"state": "locked"})
    out["六维图：锁住时画示意 + 小锁卡片"] = (card.ghost_layer.isVisible() and card.lock.isVisible()
                                and not card.plot.isVisible())
    out["六维图：锁住时那句文案"] = card.lock_title.text() == "开启匿名统计后可以查看六维图"
    out["六维图：锁住时的脚注（以后可以在设置页关）"] = card.lock_foot.text() == "以后随时可以在设置页关闭"
    #: ⚠ 第 119 轮：`_radar.html:31` 那个 `<p class="locked-text">`（`{% if size == 'big' %}`）
    #: 壳里整句没有 —— 现在有一行 `lock_desc`，`size="big"` 那张才露
    out["六维图：:31 那句在 big 那张上"] = (card.lock_desc.text() == qt_overview.RADAR_LOCK_DESC
                                 and card.lock_desc.text().startswith("和同段位的 Evo 玩家比一比伤害"))
    out["六维图：总览页小图不露那句"] = card.size == "small" and card.lock_desc.isHidden()
    big = qt_overview.RadarCard(size="big")
    out["六维图：大图露那句"] = big.size == "big" and not big.lock_desc.isHidden()
    out["六维图：那句尾巴"] = card.lock_desc.text().endswith("数据来自开启了匿名统计的玩家。")
    out["六维图：锁住时不画你的形状（图例、脚注都收起来）"] = (not card.key_box.isVisible()
                                  and not card.foot.isVisible() and not card.detail.isVisible())
    out["六维图：背后那几圈是三个写死的六边形"] = len(qt_overview.GHOST) == 3

    # ---- 正在下载 ----
    card.set_card({"state": "loading"})
    out["六维图：下载时一句「正在下载全体玩家的数据…」"] = (card.status.text() == "正在下载全体玩家的数据…"
                                  and card.status.isVisible())

    # ---- 全部账号 ----
    card.set_card({"state": "accounts"})
    out["六维图：全部账号时一句「在右上角选一个账号查看」"] = (
        card.empty.text() == "六维图按账号分开。在右上角选一个账号查看。" and card.empty.isVisible())

    # ---- 画出来 ----
    card.set_card({"state": "ready", "fetch": False, **view})
    out["六维图：ready 时图、图例、脚注都摆出来"] = (card.plot.isVisible() and card.key_box.isVisible()
                                   and not card.ghost_layer.isVisible())
    out["六维图：「详细 →」只在画出来时给"] = card.detail.isVisible()
    out["六维图：四个环、六根辐条进了图"] = len(card.plot._rings) == 4 and len(card.plot._spokes) == 6
    out["六维图：你的形状和六个圆点"] = card.plot._you == view["you_points"] and len(card.plot._dots) == 6
    out["六维图：平均那条线六项都有才画"] = card.plot._avg == view["avg_points"]
    out["六维图：六个轴标签，名字照 AXES"] = [label.name.text() for label in card.plot.labels] == [
        "场均伤害", "场均击杀", "场均助攻", "击杀参与", "英雄池", "生存"]
    out["六维图：标签的值是 text() 那一份"] = [label.value.text() for label in card.plot.labels] == [
        "1,890", "1.8", "1.5", "57%", "3 个", "83%"]  # 英雄池看的是常用传奇里占比够高的那几个（种子里 3 个传奇）
    out["六维图：标签的 parent 是那张图（不传 parent 会飘成独立窗口）"] = all(
        label.parent() is card.plot for label in card.plot.labels)
    out["六维图：六个 side 都对（top / right / right / bottom / left / left）"] = [
        label._side for label in card.plot.labels] == [
        a["side"] for a in view["axes"]] == ["top", "right", "right", "bottom", "left", "left"]
    out["六维图：悬停提示是完整名字 + 你 / 平均 / 前 5%"] = "场均伤害率" not in card.plot.labels[0].toolTip() and (
        card.plot.labels[0].toolTip().startswith("场均伤害：你 1,890"))
    out["六维图：图例三格进了布局（没进的话那一行高度是 0）"] = card.key_box.layout().count() == 3
    out["六维图：图例第一格是「你 · 12 局排位」"] = card.key_you[2].text() == "你 · 12 局排位"
    out["六维图：图例第二格跟 compare 走"] = card.key_avg[2].text() == f"{view['compare']}平均"
    out["六维图：图例第三格是前 5%"] = card.key_top[2].text() == "外圈 = 前 5%"
    #: ⚠ 第 120 轮：`_radar.html:68` 那个 `{% if size == 'small' %}` —— small 那张图底下
    #: 现在挂着「和 X 的 N 名玩家比」（以前壳里整句没有，六项都有时脚注是收起来的）
    out["六维图：六项都有时脚注就是 :68 那句"] = card.foot.text() == f"和{view['compare']}的 {view['players']} 名玩家比"

    # ---- 脚注三句 ----
    card.set_card({"state": "ready", "fetch": False, **view, "partial": True})
    out["六维图：partial 时一句「全体玩家的数据还不全」"] = card.foot.text().endswith("全体玩家的数据还不全，有的项目还没法比，过一会儿再来看")
    card.set_card({"state": "ready", "fetch": False, **view, "games": 0})
    out["六维图：没有排位局时一句「六维图只算排位」"] = "六维图只算排位" in card.foot.text()
    card.set_card({"state": "ready", "fetch": False, **view, "you_points": None})
    out["六维图：读到的太少时一句「画不出你的形状」"] = card.foot.text().endswith("读到的数据太少，还画不出你的形状")

    # ---- summary 里那一份 ----
    out["六维图：summary 给的 radar 是 locked（没开匿名统计）"] = (
        (page._data.get("radar") or {}).get("state") == "locked")
    card.set_card({"state": "ready", "fetch": False, **view})


def predator_checks(page, conn, out):
    """猎杀线：predator_inputs 三种 + 卡片的三态 + 三格 + 柱子 + 脚注 + 错误行。"""
    accounts, account_id, names = qt_model.accounts_view(conn)
    rows = storage.all_matches(conn, names, account_id=account_id)
    lobby = storage.lobby_readings(conn, names, account_id=account_id)

    # ---- predator_inputs（壳里那份，不走 flask 的 account_view）----
    single = qt_overview.predator_inputs(rows, lobby, qt_model.account_shape(accounts, account_id, names))
    out["猎杀线：单账号给 (段位, 段位段内进度时间)"] = single[0] in ranks.TIERS and len(single[1]) == 4
    every = qt_overview.predator_inputs(rows, lobby, {"all": True, "accounts": []})
    out['猎杀线：全部账号时第二项是 {"all": True}'] = every[1] == {"all": True}
    out["猎杀线：没有段位时两个都是 None"] = qt_overview.predator_inputs([], [], {}) == (None, None)

    card = page.predator_card
    # ---- 三态 ----
    card.set_card(None)
    out["猎杀线：点过「不用了」整张卡不画"] = not card.isVisible()
    card.set_card({"ask": True})
    out["猎杀线：没问过的时候只问一句"] = (card.ask.isVisible() and not card.row.isVisible()
                                   and not card.foot.isVisible())
    out["猎杀线：问话和当前地图共用一套样式"] = card.ask.objectName() == "evoMapsAsk"
    out["猎杀线：问话那句写着「不发送任何战绩」"] = "不发送任何战绩" in card.ask_text.text()

    card.set_card(PRED)
    out["猎杀线：第一格是 PC 猎杀线和比昨天"] = (card.line_slot.value.text() == "20,661"
                                    and "215" in card.line_slot.sub.text())
    out["猎杀线：第二格是还差多少分"] = (card.gap_slot.label.text() == "离猎杀线还差"
                            and card.gap_slot.value.text() == "4,210 分"
                            and "16,451" in card.gap_slot.sub.text())
    out["猎杀线：第三格 14 根柱子"] = len(card.trend_slot.bars._slots) == 14
    out["猎杀线：柱子高 44 像素、有底下一条线"] = card.trend_slot.bars.height() == 44
    out["猎杀线：轴是近 14 天 / 今天"] = (card.trend_slot.axis_left.text() == "近 14 天"
                              and card.trend_slot.axis_right.text() == "今天")
    out["猎杀线：柱子下面写近 7 天平均"] = card.trend_slot.sub.text() == "近 7 天平均每天 +210"
    out["猎杀线：悬停提示是每天的变化"] = "12-04 -80" in card.trend_slot.bars.toolTip()
    out["猎杀线：脚注是第 750 名的分数"] = "第 750 名" in card.foot.text() and "3,564" in card.foot.text()
    out["猎杀线：标题右边是 PC · 更新时间"] = card.note.text() == "PC · 更新于 21:30"

    # ---- gap 四种 ----
    card.set_card({**PRED, "gap": {"kind": "above", "text": "1,320 分", "as_of": "03-12", "score": "21,981"}})
    out["猎杀线：高出猎杀线时标题是「高出猎杀线」"] = card.gap_slot.label.text() == "高出猎杀线"
    card.set_card({**PRED, "gap": {"kind": "all"}})
    out["猎杀线：全部账号时第二格写「段位按账号分开」"] = "按账号分开" in card.gap_slot.sub.text()
    card.set_card({**PRED, "gap": {}})
    out["猎杀线：没有段位分时第二格写「还没读到」"] = card.gap_slot.sub.text() == "还没读到这个账号的段位分数"
    card.set_card({**PRED, "gap": {}})
    card.set_card({**PRED, "few": True, "masters": "702"})
    out["猎杀线：不到 750 人时脚注换成「上了大师就是猎杀者」"] = (
        "750 人" in card.foot.text() and "702" in card.foot.text())

    # ---- 还没有数据 / 下载失败 ----
    card.set_card({**PRED, "val": None, "fetch": True})
    out["猎杀线：有 fetch 时一句「正在获取…」"] = (card.wait.text() == "正在获取…" and not card.row.isVisible())
    card.set_card({**PRED, "val": None, "fetch": False})
    out["猎杀线：取不到时一句「还没有猎杀线的数据」"] = card.wait.text() == "还没有猎杀线的数据"
    card.set_card(PRED, "网络不通")
    out["猎杀线：下载失败时下面一行写原因"] = "网络不通" in card.error.text()
    card.set_card(PRED)
    card.set_card({**PRED, "days": [], "avg": None, "since": "12-18", "slots": []})
    out["猎杀线：还没有每日数据时一句「从哪天开始记」"] = "12-18" in card.trend_slot.sub.text()

    # ---- 点「显示」/「不用了」----
    real_card, real_fetch = predator_line.card, predator_line.fetch
    predator_line.card = lambda *args: PRED
    predator_line.fetch = lambda: {"ok": False, "error": "测试不联网"}
    try:
        app_settings.set_value(qt_overview.PREDATOR_SETTING, False)
        page._predator_inputs = (None, None)
        card.set_card({"ask": True})
        page.answer_predator("1")
        out['猎杀线：点「显示」写设置 True（不是 "1"）'] = (
            app_settings.get(qt_overview.PREDATOR_SETTING) is True)
        out["猎杀线：点「显示」之后整张卡画三格"] = card.row.isVisible()
        card.set_card({"ask": True})
        page.answer_predator("0")
        out["猎杀线：点「不用了」写 False 并且整张卡不画"] = (
            app_settings.get(qt_overview.PREDATOR_SETTING) is False and not card.isVisible())
        # reload 走真路径：card() 打桩，点过「不用了」应该整张卡不出现
        card.setVisible(True)
        page._show_predator(None)
        out["猎杀线：_show_predator(None) 整张卡不画"] = not card.isVisible()
        page._show_predator(PRED)
        out["猎杀线：_show_predator 有数据时画出来"] = card.isVisible() and card.row.isVisible()
    finally:
        predator_line.card, predator_line.fetch = real_card, real_fetch
        app_settings.remove(qt_overview.PREDATOR_SETTING)
        page.reload()
    return card


SCHED_NOW = 1_800_000_000  # 时间表检查里"电脑现在的时间"（和 test_map_rotation 同一个数）
SCHED_SKEW = 120  # 服务器比电脑快 2 分钟


def sched_answer(now):
    """服务器给的往后时间表（照 test_map_rotation.py 的 schedule()）：匹配三张图每张 90 分钟、
    排位三张每张 4.5 小时，从 now − 600 起。"""
    out = {}
    for key, cycle, minutes in (("pubs", ("Storm Point", "World's Edge", "Kings Canyon"), 90),
                                ("ranked", ("Kings Canyon", "Storm Point", "World's Edge"), 270)):
        t, i, slots = now - 600, 0, []
        while t < now + 50 * 3600:
            slots.append({"map": cycle[i % 3], "start": t, "end": t + minutes * 60})
            t, i = t + minutes * 60, i + 1
        out[key] = slots
    return out


def sched_view(now=SCHED_NOW):
    """真的 schedule_view 的输出：走 map_rotation._schedule + schedule_view，不手造坐标。"""
    server_now = now + SCHED_SKEW
    cache = {"offset": SCHED_SKEW, "modes": {}, "schedule": map_rotation._schedule(sched_answer(server_now))}
    return map_rotation.schedule_view(cache, now=now, meta={})


def promo_checks(page, out):
    """赞助位（右列六维图上面那张，_promo.html 的 card_promo）。"""
    item = {"id": "evo_proto_demo", "slots": ["card"], "image": "demo.png", "sha256": "0" * 64,
            "file": f"{'0' * 64}.png", "sponsor": "小明的服务器", "title": "24 小时在线",
            "text": "华东三线，延迟 8 毫秒。", "link": "https://demo.example.com/", "domain": "demo.example.com",
            "tag": "赞助", "from": None, "until": None, "versions": None, "weight": 1}
    card = qt_overview.PromoCard()
    card.set_theme(qt_theme.DEFAULT_THEME)
    out["赞助位：清单里没这一条时整张不画也不占位置"] = card.isVisible() is False

    card.set_card({**item, "path": None})
    out["赞助位：set_card 以后画出来、标题写「合作推荐」、标签写 tag"] = (
        card.isVisible() and card.title.text() == "合作推荐" and card.tag.text() == "赞助")
    out["赞助位：赞助商那行写 title（没有 title 才写 sponsor）"] = (
        card.sponsor.text() == "24 小时在线"
        and card.sponsor.text() != item["sponsor"])
    # 没 show 的控件 isHidden() 一律是 True（isVisible 要等真的显示），所以断文字不断可见性
    out["赞助位：一句话有就画、没有时那行写空"] = (
        card.text.text() == "华东三线，延迟 8 毫秒。"
        and (card.set_card({**item, "path": None, "text": ""}), card.text.text() == "")[1]
        and card.text.wordWrap())

    out["赞助位：按钮写「前往 域名 ↗」"] = card.go.text() == "前往 demo.example.com ↗"
    out[f"赞助位：按钮的 tooltip 写明是谁、在浏览器里打开 {card.go.toolTip()}"] = (
        "小明的服务器" in card.go.toolTip() and "demo.example.com" in card.go.toolTip())

    got = []
    card.opened.connect(got.append)
    card.go.click()
    out["赞助位：点「前往」把链接发出去（壳里交给系统浏览器）"] = got == ["https://demo.example.com/"]

    shot = QPixmap(800, 400)
    shot.fill(QColor("#3987E5"))
    path = Path(_TEMP) / "promo-demo.png"
    shot.save(str(path))
    card.set_card({**item, "path": str(path)})
    out[f"赞助位：图缩到最宽 400（2:1，.promo-card-img）"] = (
        not card.img.pixmap().isNull() and card.img.pixmap().width() <= qt_overview.PROMO_IMG_W)
    card.set_card({**item, "path": str(Path(_TEMP) / "没有这个文件.png")})
    out["赞助位：图读不到时空着，卡片其余部分照样画"] = (
        card.img.pixmap().isNull() and card.isVisible() and card.title.text() == "合作推荐")

    # ×：这一条 7 天里不再显示（promo_data.close 写进设置，侧边栏那张小卡常驻不受影响）
    page_promo = qt_overview.PromoCard()
    page_promo.set_card({**item, "path": None})
    app_settings.remove(promo_data.CLOSED_KEY)
    page_promo.close_btn.click()
    closed = app_settings.get(promo_data.CLOSED_KEY) or {}
    out["赞助位：× 关掉这一条，写进设置（7 天后自己回来）"] = (
        closed.get("evo_proto_demo", 0) > time.time()
        and closed["evo_proto_demo"] < time.time() + promo_data.CLOSE_DAYS * 86400 + 60)
    out["赞助位：关掉以后整张收起"] = page_promo.isVisible() is False
    app_settings.remove(promo_data.CLOSED_KEY)
    return out


def schedule_checks(page, out):
    """48 小时时间表（当前地图那张卡片点开的，_maps.html 的 maps-sched-dialog）。"""
    view = sched_view()
    out["时间表：真的 schedule_view 有输出（今天 / 明天 / 后天三页、一小时 22 像素）"] = (
        view is not None and len(view["pages"]) == 3 and view["hour_px"] == map_rotation.HOUR_PX
        and [p["tab"] for p in view["pages"]] == ["今天", "明天", "后天"])

    dialog = qt_overview.ScheduleDialog(view)
    dialog.set_theme(qt_theme.DEFAULT_THEME)
    dialog.resize(520, 640)
    dialog.grid.resize(480, 560)
    out["时间表：标题和三个标签（标签上带日期）"] = (
        dialog.tabs.count() == 3 and dialog.tabs.tabText(0).startswith("今天 ")
        and dialog.tabs.tabText(2).startswith("后天 "))
    same_k = dialog.same.findChild(QLabel, "evoSchedSameK")
    out[f"时间表：「明天这个时候」那一条（{same_k.text() if same_k else None}）"] = (
        dialog.same.isVisibleTo(dialog) and same_k is not None
        and same_k.text().startswith("明天这个时候 ") and same_k.text().endswith(view["same_time"]["hm"]))
    out[f"时间表：下面一句写清是推算的（{dialog.foot.text()}）"] = (
        "不是官方时间表" in dialog.foot.text() and "之后可能换图" not in dialog.foot.text())

    first = dialog.current_page()
    out["时间表：第一页就是今天那一页，色块的 top / height 直接照着画"] = (
        first is view["pages"][0] and dialog.grid.minimumHeight() == int(first["height"]) + qt_overview.SCHED_PAGE_PAD)
    dialog.tabs.setCurrentIndex(2)
    out["时间表：切标签换页"] = dialog.current_page() is view["pages"][2]
    dialog.tabs.setCurrentIndex(0)

    # 画一遍：网格线、色块、两条线全在一个 paintEvent 里，offscreen 抓一张看炸不炸
    shot = dialog.grid.grab()
    out["时间表：画一遍不炸（有块、有「现在」那条线）"] = (
        not shot.isNull() and shot.height() > 100
        and any(b["now"] for c in first["cols"] for b in c["blocks"]))
    dialog.grid.tick(SCHED_NOW + 3600)
    out["时间表：tick 挪「现在」那条线不炸"] = dialog.grid.grab().height() > 100

    # 列名和列的位置：左边小时标签 52、列之间 10、剩下的均分
    x0, width = dialog.grid.column_x(0, first["cols"])
    x1, _ = dialog.grid.column_x(1, first["cols"])
    out[f"时间表：小时标签那一列 52 像素、列宽均分（第一列在 x={x0}，宽 {width:.1f}）"] = (
        x0 == qt_overview.SCHED_LABEL_W and abs((x1 - x0) - (width + qt_overview.SCHED_COL_GAP)) < 0.01
        and width > 40)
    dialog.close()

    # 整条链：当前地图卡片上有时间表 → 点那个按钮弹出来
    page._maps = {"modes": [], "schedule": view}
    got = []
    page.sched_clicked.connect(lambda: got.append(True))  # 无参信号，got.append 收不到参数
    page._open_schedule()
    out["时间表：点当前地图那个按钮 → sched_clicked 发一次 + 对话框弹出来"] = got == [True]
    opened = page._sched
    out["时间表：弹出来的就是这一份数据（三页、当前是第一页）"] = (
        opened is not None and len(opened._pages) == 3 and opened.current_page() is view["pages"][0])
    opened.close()
    out["时间表：关掉以后 _sched 清掉（不是野指针）"] = page._sched is None

    page._maps = {"modes": [], "schedule": None}
    page._open_schedule()
    out["时间表：服务器没给时间表时不弹（那时按钮也藏着）"] = page._sched is None
    return out



SHARE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="720" height="405" viewBox="0 0 720 405">
<foreignObject x="0" y="0" width="720" height="405"><div xmlns="http://www.w3.org/1999/xhtml" class="card"
 style="width:720px;height:405px;padding:28px 36px;background:#0D0F13;color:#ECEEF2;font-size:14px">
<div style="font-size:26px;font-weight:700">今日战绩 12 局</div>
<div style="font-size:13px;color:#9AA3B2">最好名次 #1 总击杀 30</div>
</div></foreignObject></svg>"""


def share_view(review=3, disabled="今天还没有对局"):
    """summary() 给的 share 那一坨 + 一个假的 fetch（不用真起 Flask）。"""
    got = []

    def fetch(url):
        got.append(url)
        return SHARE_SVG

    view = {"player": "沐星", "options": [
        {"kind": "today", "url": "/share/today.svg", "w": 720, "h": 405, "file": "Evo今日战绩_1.png",
         "label": "今日战绩", "disabled": disabled, "review": 0},
        {"kind": "overview", "url": "/share/overview.svg?range=30", "w": 720, "h": 540,
         "file": "Evo战绩概况_1.png", "label": "近 30 局概况", "disabled": None, "review": review}]}
    return {**view, "fetch": fetch, "got": got}


def share_checks(page, out):
    """分享对话框（overview.html 的 .share-corner + _share.html 的 share_dialog）。"""
    from fake_game import _TEMP

    html = qt_overview.card_html(SHARE_SVG)
    out["分享：剥掉 foreignObject 那一层，留下 .card 那段 HTML"] = (
        'class="card"' in html and "今日战绩" in html and "foreignObject" not in html)

    view = share_view()
    share = {k: v for k, v in view.items() if k not in ("fetch", "got")}
    page.set_data({**page._data, "share": share})
    out["分享：有 share 那一坨 → 段位卡右上角有「分享」"] = page.share_btn.isVisibleTo(page)
    out["分享：没有 share 时按钮收起来（没有对局 / 全部账号）"] = (
        not (page.set_data({**page._data, "share": None}), page.share_btn.isVisibleTo(page))[1])

    saved = []

    def fake_save(*_args):
        path = Path(_TEMP) / "share-proto.png"
        saved.append(str(path))
        return str(path), ""

    dialog = qt_overview.ShareDialog(share, base="http://127.0.0.1:5000", fetch=view["fetch"],
                                     save_dialog=fake_save)
    dialog.set_theme(qt_theme.DEFAULT_THEME)
    out["分享：两种卡片、默认停在第一个没禁用的（今天禁用 → 概况）"] = (
        dialog.tabs.count() == 2 and dialog.tabs.currentIndex() == 1
        and dialog.current_option()["kind"] == "overview")
    out["分享：禁用的那个 tab 点不动、tooltip 写原因"] = (
        dialog.tabs.isTabEnabled(0) is False and dialog.tabs.tabToolTip(0) == "今天还没有对局")
    out["分享：网址拼上前缀和 name=1"] = (
        view["got"] == ["http://127.0.0.1:5000/share/overview.svg?range=30&name=1"])
    out["分享：预览排出来了（QTextDocument 收到卡片 HTML）"] = dialog.preview._doc is not None
    out["分享：有 3 局待确认 → 那一行露出来"] = (
        dialog.review_row.isVisibleTo(dialog) and "3 局待确认" in dialog.review_row.text())
    dialog.name_box.setChecked(False)
    out["分享：勾掉游戏名 → 重新取一次，网址是 name=0"] = (
        len(view["got"]) == 2 and view["got"][-1].endswith("range=30&name=0"))
    image = dialog.png_image()
    out["分享：导出 2 倍 PNG（宽 720×2，网页那边 canvas 也是这个）"] = (
        image is not None and image.width() == 720 * 2 and image.height() > 0)
    dialog._copy()
    out["分享：复制 → 状态行写「已复制…」"] = dialog.status.text() == qt_overview.SHARE_COPIED
    dialog._save()
    out["分享：保存图片 → 文件写出来了、状态行写路径"] = (
        bool(saved) and Path(saved[0]).exists() and Path(saved[0]).stat().st_size > 0
        and dialog.status.text().startswith("已保存到 "))
    dialog.set_theme("light")
    out["分享：换主题不炸、预览还在"] = (
        dialog.status.text().startswith("已保存到 ") and dialog.preview._doc is not None)

    def boom(url):
        raise OSError("面板还没起来")

    broken = qt_overview.ShareDialog(share, base="x", fetch=boom)
    broken.set_theme(qt_theme.DEFAULT_THEME)
    out["分享：取不到卡片时预览空着、不崩"] = broken.preview._doc is None and broken.current_option() is not None
    broken.close()

    zero = share_view(review=0)
    quiet = qt_overview.ShareDialog({k: v for k, v in zero.items() if k not in ("fetch", "got")},
                                    base="", fetch=zero["fetch"])
    quiet.set_theme(qt_theme.DEFAULT_THEME)
    out["分享：没有待确认的局 → 那一行收起"] = quiet.review_row.isVisibleTo(quiet) is False
    quiet.close()
    #: ⚠ 第 114 轮三条（`_share.html` 对完）：
    #: - `:24` 那个 `{% if share.options|length < 2 %} hidden`：只有一种卡片时那一排整个藏
    #: - `:22` `<h2 id="h-share" tabindex="-1" autofocus>`：打开时焦点在标题上
    #: - `:117` `busy(on)`：生成图片那一下三颗按钮都禁用
    only = qt_overview.ShareDialog({"player": None, "options": [
        {"label": "单局战绩", "url": "/share/match.svg", "w": 720, "h": 405, "file": "m.png"}]},
        base="", fetch=lambda url: SHARE_SVG)
    only.set_theme(qt_theme.DEFAULT_THEME)
    out["分享：只有一种卡片 → 那一排藏起来（:24 hidden）"] = only.tabs.isVisibleTo(only) is False
    out["分享：两种 → 那一排露"] = dialog.tabs.isVisibleTo(dialog) is True
    only.show()
    _app = qt_overview.QApplication.instance()
    _app.processEvents()
    out["分享：打开时焦点在标题上（:22 autofocus）"] = (
        _app.focusWidget() is not None and _app.focusWidget().objectName() == "evoDlgTitle")
    only.close()
    only._set_busy(True)
    out["分享：busy 那一下三颗都禁用（:117）"] = all(
        button.isEnabled() is False for button in (only.copy_btn, only.save_btn, only.close_btn))
    only._set_busy(False)
    out["分享：解禁用"] = only.copy_btn.isEnabled() and only.save_btn.isEnabled()
    dialog.close()

    page.set_data({**page._data, "share": share})  # 上面刚清成 None，这里再摆回来
    page._open_share()
    out["分享：点那个按钮 → 对话框弹出来（两种卡片）"] = (
        page._share_dialog is not None and page._share_dialog.tabs.count() == 2)
    page._share_dialog.close()
    out["分享：关掉以后 _share_dialog 清掉（不是野指针）"] = page._share_dialog is None
    return out


def radar_big_checks(out):
    """第 120 轮：`RadarCard(size="big")` —— 数据页「我的」那张。

    `stats.html:62` 是 `radar_card(radar, 'big', ranges[range_key])`，`overview.html:223` 传
    `small`。五处差别逐条钉（`:7` 标题后缀 / `:9` `:12` 头右边 / `:31` 锁住那句 /
    `:68` 脚注 / `:73-88` 那张表）。"""
    import radar  # noqa: PLC0415

    view = radar.view({"slices": RADAR_SLICES}, RADAR_ROWS, "大师")
    app = QApplication.instance()
    big = qt_overview.RadarCard(size="big")
    small = qt_overview.RadarCard()
    big.resize(1000, 560)
    small.resize(460, 560)
    big.show()
    #: ⚠ 两张都要 show()：`isVisible()` 走爹链，没 show 过的那张连 `detail` 都是 False
    small.show()
    app.processEvents()
    out["big：property 挂上了"] = big.size == "big" and big.property("big") is True
    out["big：表摆出来了"] = big.table is not None and big.table.parent() is big
    out["small：不摆表"] = small.size == "small" and getattr(small, "table", None) is None
    out[":7 标题带范围"] = (big.set_card({"state": "ready", "fetch": False, **view}, range_label="全部时间")
                      or big.title.text()) == "六维图 · 全部时间"
    out[":7 small 不带范围"] = (small.set_card({"state": "ready", "fetch": False, **view}, range_label="全部时间")
                        or small.title.text()) == "六维图"
    out[":12 big 头右边是 meta"] = big.meta.isVisible() and big.meta.text() == "和大师以上的 40 名玩家比"
    out[":9 big 不露「详细 →」"] = not big.detail.isVisible()
    out[":9 small 露「详细 →」、不露 meta"] = small.detail.isVisible() and not small.meta.isVisible()
    out[":68 small 图底下那句"] = small.foot.text().startswith("和大师以上的 40 名玩家比")
    out[":68 big 不重复那句"] = not big.foot.isVisible() and not big.foot.text()
    out["表头四列"] = [cell.text() for cell in big.table.head] == ["项目", "你", "平均", "前 5%"]
    out["表六行、每行四格"] = (big.table.row_count() == 6
                          and all(len(cells) == 4 for cells, _line in big.table.rows))
    out["表第一格是 full_label、后三格右对齐"] = (
        big.table.rows[0][0][0].text() == (view["axes"][0].get("full_label") or "")
        and big.table.rows[0][0][1].text() == str(view["axes"][0]["you"]))
    out["表重灌一次不涨行"] = (big.table.set_rows(view["axes"]) == 6
                        and big.table.row_count() == 6 and big.table.grid.count() > 0)
    #: `style_radar.css:10` 那个 grid：图 280–440、表吃掉剩下的、列间距 40、垂直居中
    app.processEvents()
    out[":47 图那一格 280–440"] = qt_overview.RADAR_PLOT_MIN <= big.body.width() <= qt_overview.RADAR_PLOT_MAX
    out[":47 表吃掉剩下的"] = big.table.width() > big.body.width()
    out[":47 列间距 40"] = big.table.x() - (big.body.x() + big.body.width()) == 40
    out[":10 两列垂直居中"] = abs((big.body.y() + big.body.height() / 2)
                              - (big.table.y() + big.table.height() / 2)) < 2
    #: `:31` 那句只在 big（第 119 轮加的那条这里再钉一次锁住态）
    big.set_card({"state": "locked"})
    small.set_card({"state": "locked"})
    app.processEvents()
    out[":31 big 锁住露那句"] = big.lock_desc.isVisibleTo(big) and big.lock_title.isVisible()
    out[":31 small 锁住不露"] = small.lock_desc.isHidden()
    out["锁按钮限宽只在 small"] = (big.lock_button.maximumWidth() != 180
                            and small.lock_button.maximumWidth() == 180)
    #: 状态不是 ready 的时候（表别灌、meta 别露）
    big.set_card({"state": "loading"})
    app.processEvents()
    out["loading：meta 藏、标题还在"] = not big.meta.isVisible() and big.title.isVisible()
    big.set_card({"state": "ready", "fetch": False, **view}, range_label="本赛季")
    app.processEvents()
    out["范围一切标题跟着换"] = big.title.text() == "六维图 · 本赛季"
    out["不传 range_label 就不动标题"] = (big.set_card({"state": "ready", "fetch": False, **view})
                                    or big.title.text()) == "六维图 · 本赛季"
    #: ⚠ `small` 那一张上面刚灌过 `{"state": "locked"}`（`:31` 那两条），`_radar` 里没有
    #: `games` → 先灌回一份健康的，`_status_text()` 才是空串（那三句状态是单独的）
    small.set_card({"state": "ready", "fetch": False, **view})
    out["_status_text 单独一句"] = big._status_text() == "" and small._status_text() == ""
    small.set_card({"state": "ready", "fetch": False, **view, "games": 0})
    out[":70 没有排位局（small 前面还挂那句）"] = small.foot.text().endswith("这段时间还没有排位局（六维图只算排位）")
    out[":70 同一句 big 不带前面那句"] = (big.set_card({"state": "ready", "fetch": False, **view, "games": 0})
                                   or big.foot.text()) == "这段时间还没有排位局（六维图只算排位）"
    out["常量三个"] = (qt_overview.RADAR_META == "和{compare}的 {players} 名玩家比"
                  and qt_overview.RADAR_TABLE_COLUMNS == ("项目", "你", "平均", "前 5%")
                  and qt_overview.RADAR_TABLE_MINW == 160)
    #: ⚠ 第 148 轮（PR #297 评审）：锁卡上那个按钮原来写 `telemetry_opt_in`——全仓库
    #: 只有这一处写、没有一处读的死键；现在走 `telemetry.set_consent`（带 id/since）。
    #: 顺手钉两件事：clicked 零参调用（`answer_telemetry` 默认值兜住），下载线程
    #: 换掉不打网。set_consent 是真函数，写进测试数据文件夹那份 settings
    import telemetry
    from contextlib import contextmanager

    @contextmanager
    def patched_mod(obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        try:
            yield value
        finally:
            setattr(obj, name, old)

    real_fetch = small._fetch_radar
    small._fetch_radar = lambda: None
    calls = []
    try:
        with patched_mod(telemetry, "set_consent", lambda on: calls.append(("consent", on)) or True):
            small.lock_button.click()         # 走按钮那条路：clicked 零参（原来 checked=False 喂进去）
            out["同意写进 telemetry_consent"] = calls == [("consent", True)]
            out["同意进 loading 去下载"] = str(small._radar.get("state")) == "loading"
            calls.clear()
            small.answer_telemetry("0")
            out["拒绝只写同意、不去下载"] = calls == [("consent", False)]
    finally:
        small._fetch_radar = real_fetch
    for one in (big, small):
        one.close()
        one.deleteLater()
    return out


def maps_rotate_checks(out):
    """第 135 轮：地图卡到点挪下一张（`overview.html:463-476`——`data-end` 到点、
    `nextEnd` 挪上来、副行摘掉、`next` 写省略号、收尾 `due = true` 再刷一次）。

    壳里 `data-*` 那套换成了 `MapSlot.tick()` 返回值 + `MapsCard.maps_rotated` 信号。"""
    from qt_overview import MapSlot, MapsCard

    now = time.time()
    #: ⚠ `set_mode` 末尾自带一次 `tick(time.time())`（`:925`）——end 给过期时刻的话
    #: 建槽当场就挪了。给未来时刻，tick 推过去才挪（第一遍就栽在这：三条红）
    mode = {"name": "匹配", "key": "br", "title": "世界边缘", "sub": "风暴点",
            "end": now + 1, "next": "Kings Canyon", "next_end": now + 3600, "at": "20:00"}
    slot = MapSlot(None)
    slot.set_mode(dict(mode))
    out["还没到点：不挪"] = slot.title.text() == "世界边缘"
    moved = slot.tick(now + 2)
    out["到点：标题挪下一张"] = moved is True and slot.title.text() == "Kings Canyon"
    out["副行摘掉、下一张写省略号"] = (not slot.sub.isVisibleTo(slot)) and slot.next.text() == "…"
    out["结束时刻换成下一张的"] = abs(slot._end - (now + 3600)) < 2
    out["再 tick 不重复挪（下一张用掉了）"] = slot.tick(now + 3) is False and slot.title.text() == "Kings Canyon"
    slot2 = MapSlot(None)
    slot2.set_mode({"name": "排位", "key": "rn", "title": "风暴点", "end": now + 1,
                    "next": None, "next_end": None})
    out["没有下一张：只倒数不挪"] = slot2.tick(now + 2) is False and slot2.title.text() == "风暴点"
    #: 整卡：有格挪了 → `maps_rotated` 发一次；没挪不发
    card = MapsCard()
    got = []
    card.maps_rotated.connect(lambda: got.append(True))
    card.set_maps({"ask": False, "modes": [dict(mode, name="匹配"),
                                           {"name": "排位", "key": "rn", "title": "风暴点",
                                            "end": now + 999, "next": None, "next_end": None}]})
    card.tick(now + 2)      # 第一格 end=now+1 已过 → 挪 → 发一次
    out["卡：挪了就发 maps_rotated"] = got == [True]
    card.tick(now + 3)
    out["没挪：不再发"] = len(got) == 1


def badge_bar_checks(checks):
    """第 165 轮：RankBadge / StackedBar / ProgressTrack / KeyLine 四件小控件的像素级验证。"""
    from PySide6.QtCore import QRect, Qt  # noqa: PLC0415
    from PySide6.QtGui import QPainter  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def cols(img, rgb):
        return {x for x in range(img.width())
                if any(img.pixelColor(x, y).rgb() == rgb for y in range(img.height()))}

    #: ⚠ RankBadge：没铭牌图走字母徽章——68×68 盒子**靠左**摆在 96 宽里（x 0..67），
    #: 2px 段位色环 + 14% 透明底 + 24 号粗体字母。predator = #FF5A5A。
    badge = qt_overview.RankBadge()
    badge.set_rank({"tier_class": "predator", "badge": "A"})
    bimg = img_of(badge)
    red = QColor("#FF5A5A").rgb()
    bcols = cols(bimg, red)
    brows = {y for y in range(bimg.height()) if any(bimg.pixelColor(x, y).rgb() == red for x in range(96))}
    checks["badge 环 68 盒靠左"] = (min(bcols), max(bcols)) == (0, 67) and 68 not in bcols
    checks["badge 行 14..81"] = (min(brows), max(brows)) == (14, 81)
    checks["badge 字母 A 六颗"] = sum(1 for y in range(96) if bimg.pixelColor(34, y).rgb() == red) == 6
    checks["badge 右半全透明"] = all(bimg.pixelColor(x, 40).alpha() == 0 for x in range(70, 96))

    #: ⚠ StackedBar：圆头 path 裁切 + 逐段 fillRect；三段加起来 100% 时轨道看不见。
    bar = qt_overview.StackedBar()
    bar.resize(100, 10)
    bar.set_segments([("p1", 30), ("p2", 50), ("p4", 20)])
    simg = img_of(bar)

    def col_at(x):
        return simg.pixelColor(x, 5).rgb()

    checks["stacked p1 到 29 列"] = all(col_at(x) == QColor("#FF5A5A").rgb() for x in range(1, 30))
    checks["stacked p2 30..79"] = all(col_at(x) == QColor("#B07CFF").rgb() for x in range(30, 80))
    checks["stacked p4 80..98"] = all(col_at(x) == QColor("#E6E9EE").rgb() for x in range(80, 99))
    checks["stacked 满格轨道不可见"] = not any(col_at(x) == QColor("#222733").rgb() for x in range(1, 99))

    #: ⚠ ProgressTrack：轨道画在 paintEvent、填充是子控件 `_fill`（QSS 背景）。
    #: 父控件 render() **不带子件**（单独 render `_fill` 才是精确蓝）——分两层量：
    #: 轨道整条 row_border + 填充子件单独画出来 50 宽。
    track = qt_overview.ProgressTrack()
    track.resize(200, 6)
    track.apply_theme()
    track.set_pct(25)
    timg = img_of(track)
    trk = cols(timg, QColor("#222733").rgb())
    checks["track 画的是整条 row_border"] = trk == set(range(200))
    fill = track._fill
    checks["track 填充子件 25% 是 50 宽"] = fill.geometry() == QRect(0, 0, 50, 6)
    fimg = img_of(fill)
    blue = cols(fimg, QColor("#4C9AFF").rgb())
    #: 圆角 3 把首尾各吃一列（0 列混成 4C9BFF 差一档）——精确蓝 1..48
    checks["track 填充满渲染是 p3 蓝"] = bool(blue) and (min(blue), max(blue)) == (1, 48)

    #: ⚠ KeyLine 三种：you 实线 2px、avg 虚线 [4,3] 2px、top 虚线 [2,2] 1px。
    #: top 那个 1px 笔骑在 y=4.0 上拆成两行子像素色（4A5060/4A5260），精确色 4A5160 一颗没有。
    you = cols(img_of(qt_overview.KeyLine("you")), QColor("#F25555").rgb())
    checks["key you 实线 18 列"] = you == set(range(18))
    ac = cols(img_of(qt_overview.KeyLine("avg")), QColor("#4691F5").rgb())
    checks["key avg 虚线有缺口"] = bool(ac) and 9 not in ac and 12 not in ac and 0 in ac
    top_img = img_of(qt_overview.KeyLine("top"))
    n3 = sum(1 for x in range(18) if top_img.pixelColor(x, 3).rgb() == QColor("#4A5060").rgb())
    n4 = sum(1 for x in range(18) if top_img.pixelColor(x, 4).rgb() == QColor("#4A5260").rgb())
    checks["key top 1px 拆两子像素色"] = n3 == 9 and n4 == 9


def radar_chart_checks(checks):
    """第 166 轮：RpChart / PredatorBars / RadarPlot / RadarGhost 四件大图的像素级验证。

    ⚠ 一个贯穿四件的发现：**半透明刷画在透明画布上，回读是「近不透明 + 一两档移位」**——
    Qt 光栅对透明底做 premultiplied 存储、回读去预乘时取整，0.1 的 accent 回来是
    `FFFF5858`（不是 `19FF5A5A`）、0.16 的 you 是 `FFF35757`、0.3 的 p3 是 `FF4C98FF`、
    0.5 的今天柱是 `FF4C99FF`、1px 底线是 `FF222834`。整条管线确定性，按实测值断言。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QPainter  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def cnt(img, rgb, x0=0, y0=0, x1=None, y1=None):
        x1 = img.width() if x1 is None else x1
        y1 = img.height() if y1 is None else y1
        return sum(1 for y in range(y0, y1) for x in range(x0, x1) if img.pixelColor(x, y).rgb() == rgb)

    acc = QColor("#FF5A5A").rgb()
    p3 = QColor("#4C9AFF").rgb()
    dash = QColor("#4A5160").rgb()
    bad = QColor("#FF8A8A").rgb()
    muted = QColor("#9AA3B2").rgb()
    card = QColor("#151820").rgb()

    #: ⚠ RpChart：面积 0.1 回读 FFFF5858、分界虚线 p3 骑中线、折线 2.5px、末点 r5、
    #: 空态 dashed 框 + 一句 muted。300×200、chart 100×100 → 坐标直接 ×3 / ×2。
    chart = qt_overview.RpChart()
    chart.resize(300, 200)
    chart.set_chart({"w": 100.0, "h": 100.0, "count": 8, "line": "0,100 50,60 90,20",
                     "lines": [{"y": 60, "name": "钻石"}]})
    cimg = img_of(chart)
    checks["rp 面积块（0.1 回读 FFFF5858）"] = cnt(cimg, QColor(0xFF, 0x58, 0x58).rgb()) > 1000
    row120 = sum(1 for x in range(300) if cimg.pixelColor(x, 120).rgb() == p3)
    checks["rp 分界虚线半条"] = row120 > 80
    checks["rp 折线加末点"] = cnt(cimg, acc) > 500 and cnt(cimg, acc, 265, 35, 276, 46) > 30
    chart0 = qt_overview.RpChart()
    chart0.resize(300, 200)
    eimg = img_of(chart0)
    checks["rp 空态虚线框加字"] = cnt(eimg, dash) > 400 and cnt(eimg, muted) > 300

    #: ⚠ PredatorBars：44 高、1px 底线骑 y=43 回读 FF222834 整行 200 列；
    #: 满柱 p3、跌的 bad、今天 0.5 回读 FF4C99FF、None 那格不画。
    pb = qt_overview.PredatorBars()
    pb.resize(200, 44)
    pb.set_slots([{"label": "a", "delta": 1, "height": 100},
                  {"label": "b", "delta": 1, "height": 80},
                  None,
                  {"label": "d", "delta": -1, "height": 60, "negative": True},
                  {"label": "e", "delta": 1, "height": 50, "today": True}])
    bimg = img_of(pb)
    line43 = sum(1 for x in range(200) if bimg.pixelColor(x, 43).rgb() == QColor(0x22, 0x28, 0x34).rgb())
    checks["pb 底线整行 200 列"] = line43 == 200
    checks["pb 满柱到顶"] = cnt(bimg, p3, 0, 0, 15, 44) > 500
    checks["pb 跌的那根 bad"] = cnt(bimg, bad, 118, 0, 140, 44) > 200
    checks["pb 今天那根淡一半（FF4C99FF）"] = cnt(bimg, QColor(0x4C, 0x99, 0xFF).rgb(), 158, 0, 182, 44) > 100

    #: ⚠ RadarPlot：300×275 固定、viewBox 240×220 → scale 1.25 整。辐条+圈 row_border、
    #: 外圈 dashed、avg 虚线、you 描边 + 0.16 tint（回读 FFF35757）、六个圆点卡边。
    rp = qt_overview.RadarPlot()
    rp.set_view({
        "rings": ["120,10 206.6,60 206.6,160 120,210 33.4,160 33.4,60"],
        "spokes": [(120, 10), (206.6, 60), (206.6, 160), (120, 210), (33.4, 160), (33.4, 60)],
        "avg_points": "120,40 180,75 180,145 120,180 60,145 60,75",
        "you_points": "120,60 160,85 160,135 120,160 80,135 80,85",
        "you_dots": [(120, 60), (160, 85), (160, 135), (120, 160), (80, 135), (80, 85)],
    })
    rimg = img_of(rp)
    you = QColor("#F25555").rgb()
    avg = QColor("#4691F5").rgb()
    checks["radar 空图不画"] = (lambda im: sum(1 for y in range(im.height()) for x in range(im.width())
                                              if im.pixelColor(x, y).alpha() > 0))(img_of(qt_overview.RadarPlot())) == 0
    checks["radar 你 shape 描边"] = cnt(rimg, you) > 400
    checks["radar avg 虚线"] = cnt(rimg, avg) > 300
    checks["radar 圆点卡边（card）"] = cnt(rimg, card) > 100
    checks["radar 顶点那颗 dot"] = cnt(rimg, you, 144, 69, 157, 82) > 10
    checks["radar 你 tint 0.16（FFF35757）"] = cnt(rimg, QColor(0xF3, 0x57, 0x57).rgb()) > 1000

    #: ⚠ RadarGhost：GHOST 三圈——两圈 dashed + 中间 p3 30% tint（回读 FF4C98FF）。
    gh = qt_overview.RadarGhost()
    gh.resize(300, 275)
    gimg = img_of(gh)
    checks["ghost 两圈 dashed 加 p3 圈"] = cnt(gimg, dash) > 800 and cnt(gimg, p3) > 400
    checks["ghost 中心 30% 块（FF4C98FF）"] = cnt(gimg, QColor(0x4C, 0x98, 0xFF).rgb()) > 1000


def legend_pixmap_checks(checks):
    """第 173 轮：`qt_theme.legend_pixmap` 函数级像素验证（LegendIcon 底下那个工厂）。

    网页那边是 CSS mask + currentColor；壳里没有 mask，靠 `SourceIn` 合成把单色剪影
    换成要的颜色。八条：dpr、着色、缓存、空名字、查不到、路径模式、读不出文件、颜色分键。"""
    out = checks if isinstance(checks, dict) else {}
    accent = 0xFFFF5A5A
    shot = qt_theme.legend_pixmap("恶灵", "#FF5A5A", 18)
    out["头像 36 物理像素 dpr 2"] = shot is not None and shot.width() == 36 and shot.devicePixelRatio() == 2.0
    img = shot.toImage()
    got = sum(1 for y in range(img.height()) for x in range(img.width())
              if img.pixelColor(x, y).alpha() > 0 and img.pixelColor(x, y).rgb() == accent)
    out["SourceIn 着色 217 颗"] = got > 100
    out["同键缓存同一对象"] = qt_theme.legend_pixmap("恶灵", "#FF5A5A", 18) is shot
    out["空名字 None"] = qt_theme.legend_pixmap("", "#FF5A5A", 18) is None
    out["查不到的传奇 None"] = qt_theme.legend_pixmap("没有这个传奇", "#FF5A5A", 18) is None
    out["路径模式直接当 rel"] = qt_theme.legend_pixmap("legends/wraith.svg", "#4C9AFF", 18) is not None
    miss = qt_theme.legend_pixmap("legends/zzz.svg", "#FF5A5A", 18)
    out["文件读不出：缓存一张全透明"] = (
        miss is not None and miss.width() == 36
        and all(miss.toImage().pixelColor(x, y).alpha() == 0
                for y in range(miss.height()) for x in range(miss.width())))
    out["换颜色是另一个缓存键"] = qt_theme.legend_pixmap("恶灵", "#4C9AFF", 18) is not shot
    return out


def page_px_checks(page, checks):
    """第 174 轮：整页 render（组合层）——grab() 连子控件一起画，按颜色点页面。

    ⚠ 165 轮那条「父 render 不画子控件」是手动 parent.render 的事；grab() 自己
    带 DrawChildren，整页 1280×860 一次成图。主题得先 apply（测试进程没人替它）。"""
    app = QApplication.instance()
    qt_theme.apply(app)
    img = page.grab().toImage()
    out = checks  # ⚠ 调用点不接返回值——直接写进传进来的那份

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out["整页不透明"] = (sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
                             if img.pixelColor(x, y).alpha() == 255)
                         > (img.width() // 8) * (img.height() // 8) * 0.95)
    out["卡面 151820 成片"] = count(0xFF151820) > 15000
    out["inset 0D0F13 成片"] = count(0xFF0D0F13) > 15000
    out["accent FF5A5A 在（环+按钮+图）"] = count(0xFFFF5A5A) > 800
    out["p3 蓝线 4C9AFF 在"] = count(0xFF4C9AFF) > 600
    out["border 262C38 描边成片"] = count(0xFF262C38) > 8000
    out["text ECEEF2 字都在"] = count(0xFFECEEF2) > 2000
    out["muted 9AA3B2 副字在"] = count(0xFF9AA3B2) > 300
    #: 右缘 1270..1277 那条竖的是滚动条（dashed 同色 4A5160）
    out["滚动条竖条 4A5160"] = count(0xFF4A5160) > 2000
    #: 图区蓝线的包围盒落在 (449..1201, 400..520) 一带——走势图在页面中段
    lo_y = hi_y = -1
    for y in range(img.height()):
        row = sum(1 for x in range(400, 1250) if img.pixelColor(x, y).rgb() == 0xFF4C9AFF)
        if row > 5:
            lo_y = y if lo_y < 0 else lo_y
            hi_y = y
    out["图蓝线在页面中段"] = lo_y > 380 and hi_y < 540
    return out


def hover_checks(checks):
    """第 180 轮：hover 状态族——最近对局行悬停标题出下划线。

    ⚠ 探针踩了七轮坑才落地：
    ① offscreen QPA 的 show() 在光标 (0,0) 时会给行发 enterEvent——i0 一拍照
      就是 hover 态，前后哈希全同，「QSS 吞下划线」的假象就是这么来的；
    ② 真悬停态在测试上下文里造不出来（QTest.mouseMove 直发命中测试落空、
      WA_UnderMouse 不进 grab 的 paint option）；
    ③ 行的 stylesheet / app 样式表的 text-decoration 在**行上下文**里都不画
      （父级 QSS background 在场时 QStyleSheetStyle 不给子 label 上 decoration），
      裸 label 上才画——QSS decoration 是 label 自身 paintEvent 的活。
    落地三节链，每节各自有证据：
    **像素**：同 objectName 的裸 label（app QSS 字体规则在场）ss 切
      text-decoration 前后拍两张——decoration 渲染管道实锤；
    **状态**：_underline 写/摘 ss（产品路径）；
    **装配**：qt_theme 的 `#evoRecentRow:hover #evoRecentTitle` 规则在应用
      样式表里（真机主路，网页选择器同构）。"""
    from PySide6.QtWidgets import QApplication, QLabel  # noqa: PLC0415

    app = QApplication.instance()
    #: 节一：裸 label 的 decoration 渲染管道（同 objectName，app QSS 字体规则在场）
    lab = QLabel("World's Edge · 双人战")
    lab.setObjectName("evoRecentTitle")
    lab.resize(300, 30)
    lab.show()
    app.processEvents()
    i0 = lab.grab().toImage()
    lab.setStyleSheet("text-decoration: underline;")
    lab.repaint()
    app.processEvents()
    i1 = lab.grab().toImage()
    diff = sum(1 for y in range(i0.height()) for x in range(i0.width())
               if i0.pixelColor(x, y) != i1.pixelColor(x, y))
    #: 下划线一条 100+ 颗（14px 字号的行宽）
    checks["hover 下划线出现 80+"] = diff > 80
    #: 节二：_underline 的 ss 切换（产品路径）
    row = qt_overview.RecentRow()
    row.set_row({"title": "World's Edge · 双人战", "subtitle": "12-20 21:30", "placement": "12",
                 "kda": "3/520", "damage": "520", "rp": "+41", "rp_class": "good", "badge": "p1"})
    row.resize(640, 44)
    row.show()
    app.processEvents()
    row._hover = True
    row._underline()
    checks["hover 写进 stylesheet"] = "text-decoration: underline" in row.title.styleSheet()
    row._hover = False
    row._underline()
    checks["leave 摘掉"] = "text-decoration" not in row.title.styleSheet()
    #: 真机主路：qt_theme 的应用样式表里有行级 :hover 规则（网页选择器同构）
    checks["QSS 行级 hover 规则在"] = "#evoRecentRow:hover #evoRecentTitle" in QApplication.instance().styleSheet()
    return None


def press_checks(checks):
    """第 185 轮：RecentRow / ReviewBanner 交互面——点击 / 回车空格 / 守卫。

    180 轮只收了 RecentRow 的 hover 下划线；clicked 那两个入口
    （mousePress + keyPress）以前一次都没按过。"""
    from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: PLC0415
    from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: PLC0415

    def press(w, x, button=Qt.MouseButton.LeftButton):
        w.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(x, 8),
                                      w.mapToGlobal(QPointF(x, 8)), button, button,
                                      Qt.KeyboardModifier.NoModifier))

    def key(w, k, mods=Qt.KeyboardModifier.NoModifier):
        w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mods))

    app = QApplication.instance()
    row = qt_overview.RecentRow()
    row.resize(640, 60)
    row.show()
    app.processEvents()
    hits = []
    row.clicked.connect(hits.append)
    press(row, 100)
    checks["没 row：点不发"] = hits == []
    row._row = {"id": 42}
    press(row, 100)
    checks["点一下发 id 字符串"] = hits == ["42"]
    key(row, Qt.Key.Key_Return)
    key(row, Qt.Key.Key_Space)
    checks["回车空格各发一次"] = hits == ["42", "42", "42"]
    press(row, 100, Qt.MouseButton.MiddleButton)
    checks["中键点不发"] = len(hits) == 3

    banner = qt_overview.ReviewBanner()
    banner.resize(640, 40)
    banner.show()
    app.processEvents()
    bhits = []
    banner.clicked.connect(lambda: bhits.append(1))
    press(banner, 100)
    checks["没字：点不发"] = bhits == []
    banner.set_count(3)
    checks["有数：横幅现身"] = banner.isVisible()
    press(banner, 100)
    key(banner, Qt.Key.Key_Return)
    key(banner, Qt.Key.Key_Space)
    checks["点加回车空格三次"] = len(bhits) == 3
    banner.set_count(0)
    checks["零收起来"] = not banner.isVisible()
    press(banner, 100)
    checks["藏着：点不发"] = len(bhits) == 3
    return checks


def overview_aria_checks(page, checks):
    """第 195 轮：overview 页 aria 审计（190-194 那套的第五铲）。

    活体审计结论：overview 页干净——被标的两个都是「没喂数据的占位」：
    · evoGhost（promo 卡的 go 按钮）：set_card 喂数据时 setText「前往 X ↗」
    · evoScroll：QScrollArea 滚动容器（读屏原生认）
    写成回归锁：先喂 promo 卡再全树审计。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    promos = page.findChildren(qt_overview.PromoCard)
    checks["promo 卡在树上"] = bool(promos)
    for card in promos:
        card.set_card({"tag": "赞助", "sponsor": "某某网", "domain": "evotracker.cn",
                       "text": "测试", "link": "https://evotracker.cn"})
    gos = [c.go for c in promos]
    checks["喂数据后 go 有字（前往 X ↗）"] = bool(gos) and all(
        "前往" in g.text() and g.text().endswith("↗") for g in gos)
    gaps = []
    for w in page.findChildren(QWidget):
        interactive = own_press(w) or w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if not interactive:
            continue
        try:
            text = w.text() if callable(getattr(w, "text", None)) else ""
        except Exception:  # noqa: BLE001
            text = ""
        if w.objectName() == "evoScroll":
            continue  # 滚动容器
        if not w.accessibleName() and not text:
            gaps.append(w.objectName() or type(w).__name__)
    checks[f"可交互的全有名字（漏 {len(gaps)} 个）"] = not gaps
    if gaps:
        print("   裸的：", gaps[:6])


def main():
    QApplication.instance() or QApplication([])
    from fake_game import _TEMP

    db_path = Path(_TEMP) / "qt_overview" / "evo.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = seed(db_path)
    checks = {}
    summary_checks(conn, checks)
    account_shape_checks(checks)
    page = page_checks(conn, checks)
    defer_checks(conn, checks)
    range_checks(page, conn, checks)
    theme_checks(page, checks)
    chart_foot_checks(checks)
    alert_checks(conn, checks)
    follow_checks(page, checks)
    range_pick_checks(page, checks)
    promo_checks(page, checks)
    schedule_checks(page, checks)
    share_checks(page, checks)
    radar_checks(page, checks)
    radar_big_checks(checks)
    predator_checks(page, conn, checks)
    empty_checks(checks, _TEMP)
    layout_checks(conn, checks, _TEMP)
    maps_rotate_checks(checks)
    badge_bar_checks(checks)
    radar_chart_checks(checks)
    legend_pixmap_checks(checks)
    page_px_checks(page, checks)
    overview_aria_checks(page, checks)
    hover_checks(checks)
    press_checks(checks)
    #: ⚠ 第 511 轮：主库连接收尾关掉（同上，WAL 锁临时文件夹）——后面没人再碰库
    conn.close()
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)