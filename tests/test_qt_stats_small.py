# -*- coding: utf-8 -*-
"""数据页那四个小件的测试（第 36 轮）。

单独跑：python tests/test_qt_stats_small.py
四组：logic_checks 纯逻辑 + cell_checks / chart_checks / section_checks 控件。
`CURVE` 是 `_series()` 那种 `{w, h, area, line, n, y_ticks, end}`；`ONE` 一份完整的 KD（排位）；
`KD` 三份里 `pubs` 那列故意没曲线（验 `chart-empty` 那句）。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtstatssmall"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtCore import QEvent, QPointF  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402


def _press(widget):
    """往控件上发一次左键按下（`QMouseEvent` 那个 6 参数构造要 modifiers 那一格）。"""
    event = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(10.0, 10.0), QPointF(10.0, 10.0),
                        QPointF(10.0, 10.0), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)
    return widget
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

import qt_stats_small as S  # noqa: E402

app = QApplication.instance() or QApplication([])

CURVE = {"w": 320, "h": 90, "area": "0,90 80,60 160,30 240,50 320,20", "line": "0,90 80,60 160,30 240,50 320,20",
         "n": 5, "y_ticks": [{"top": 0, "label": "40"}, {"top": 50, "label": "20"}], "end": {"top": 22}}
FLAT = {"w": 320, "h": 90, "area": "", "line": "", "n": 0, "y_ticks": [], "end": {}}
ONE = {"name": "排位", "numbers": {"kd": "1.80", "kills": "120", "deaths": "60", "games": 62},
       "avg_damage": "986", "damage": CURVE, "kd": CURVE}
PUBS = {"name": "匹配", "numbers": {"kd": "1.20", "kills": "60", "deaths": "50", "games": 55},
        "avg_damage": "—", "damage": None, "kd": None}
KD = {"all": ONE, "ranked": ONE, "pubs": PUBS}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    got = S.legend_cell("bloodhound", "恶犬")
    out["legend_cell 那些"] = (got["icon"], got["name"], got["label"]) == ("bloodhound", "恶犬", "bloodhound恶犬")
    out["legend_cell 空"] = S.legend_cell("", "")["label"] == ""
    out["legend_label_text"] = S.legend_label_text("a", "甲") == "a甲"
    got = S.combo_cell([{"icon": "a", "name": "甲"}, {"icon": "b", "name": "乙"}])
    out["combo_cell icons"] = got["icons"] == ["a", "b"]
    out["combo_cell names"] = got["names"] == ["甲", "乙"]
    out["combo_cell label"] = got["label"] == "甲、乙"
    out["combo_cell 三个上限"] = S.combo_cell([1, 2, 3, 4])["count"] == 3
    out["combo_cell 空"] = S.combo_cell(None)["count"] == 0
    got = S.combo_cell(["a", "b"])
    out["combo_cell 裸字符串"] = (got["icons"], got["names"]) == (["a", "b"], ["", ""])
    got = S.share_bar(42.7, "R-301")
    out["share_bar 那些"] = (got["width"], got["text"], got["label"]) == (42.7, "R-301", "R-301 43%")
    out["share_bar 夹 0"] = S.share_bar(-5)["width"] == 0.0
    out["share_bar 夹 100"] = S.share_bar(180)["width"] == 100.0
    out["share_bar 空"] = S.share_bar(None)["width"] == 0.0
    segs = S.spread_segments([("p1", 12.0), ("p2", 30.0), ("p3", 58.0)])
    out["spread 三段"] = [one["label"] for one in segs] == ["p1 12%", "p2 30%", "p3 58%"]
    out["spread 夹"] = [S.spread_segments([("p1", 180)])[0]["width"], S.spread_segments([("p1", -3)])[0]["width"]] == \
                   [100.0, 0.0]
    out["spread 空"] = S.spread_segments(None) == []
    out["spread_label"] = S.spread_label("冠军 12%", None) == "冠军 12%"
    got = S.card_head("h-x", "武器", "· 前 3")
    out["card_head 那些"] = (got["id"], got["title"], got["extra"], got["text"]) == ("h-x", "武器", "· 前 3", "武器· 前 3")
    out["card_head 没 extra"] = S.card_head("h-x", "武器")["extra"] == ""
    out["card_head 空"] = S.card_head(None, None) == {"id": "", "title": "", "extra": "", "text": ""}
    out["card_head_text"] = S.card_head_text("武器", "· 前 3") == "武器· 前 3"
    out["banner 0"] = S.review_banner(0) is None
    out["banner 有"] = S.review_banner(3) == {"count": 3, "text": "有 3 局识别结果不确定，需要你确认",
                                              "strong": "去确认 →", "link": "/matches?review=1"}
    out["banner 空"] = S.review_banner(None) is None
    out["banner_text"] = S.banner_text(12) == "有 12 局识别结果不确定，需要你确认"
    out["kd_numbers_text"] = S.kd_numbers_text({"kills": "120", "deaths": "60", "games": 62}) == "120 杀 / 60 死"
    out["kd_numbers_text 空"] = S.kd_numbers_text({}) == "— 杀 / — 死"
    out["kd_sub_text"] = S.kd_sub_text({"games": 62}) == "共 62 局"
    out["kd_sub_text 空"] = S.kd_sub_text({}) == "共 0 局"
    got = S.kd_card(ONE)
    out["kd_card 那些"] = (got["name"], got["kd"], got["avg_damage"]) == ("排位", "1.80", "986")
    out["kd_card 两图"] = [chart["title"] for chart in got["charts"]] == ["伤害曲线（每局）", "KD 曲线（累计）"]
    out["kd_card 空"] = S.kd_card({})["kd"] == "—" and S.kd_card({})["avg_damage"] == "—"
    out["kd_row 有曲线"] = S.kd_row(ONE) == [True, True]
    out["kd_row 没曲线"] = S.kd_row(PUBS) == [False, False]
    out["kd_row 空"] = S.kd_row({}) == [False, False]  # kd_card({}) 建两条空图
    sec = S.kd_section(KD)
    out["kd_section 标题"] = sec["title"] == S.KD_TITLE
    out["kd_section note"] = sec["note"] == S.KD_NOTE
    out["kd_section 两列"] = [col["name"] for col in sec["columns"]] == ["排位", "匹配"]
    out["kd_section 缺 pubs"] = len(S.kd_section({"ranked": ONE})["columns"]) == 1
    out["kd_section 空"] = S.kd_section({})["columns"] == []
    out["kd_has_data"] = S.kd_has_data(sec) is True
    out["MODES 三个"] = S.MODES == ("all", "ranked", "pubs")
    out["MODE_NAMES"] = S.MODE_NAMES["pubs"] == "匹配"
    out["CHARTS 两个"] = [kind for kind, _ in S.CHARTS] == ["damage", "kd"]
    out["COMBO_SLOTS"] = S.COMBO_SLOTS == 3
    out["DASH"] = S.DASH == "—"
    out["mode_kd 不炸"] = isinstance(S.mode_kd([]), dict)
    out["kd_view 不炸"] = isinstance(S.kd_view([]), dict)
    out["live_review_count 不炸"] = isinstance(S.live_review_count(), int)
    return out


# ---------- ② 那四个小格 ----------
def cell_checks():
    out = {}
    cell = S.LegendCell(icon="bloodhound", name="恶犬")
    cell.resize(120, 30)
    cell.show()
    app.processEvents()
    out["名字"] = cell.label() == "恶犬"
    out["图标"] = cell.icon() == "bloodhound"
    # 第 81 轮：圆里那个兜底字优先取**名字**首字（网页那边图标是 CSS mask，名字一直在旁边；
    # 壳里没图时画灰圆，写路径首字只会是个 "l"）。两条都没了才是空
    out["首字"] = cell.avatar.letter() == "恶"
    out["首字 退路径"] = cell.avatar.set_icon("wraith").__class__ is str and cell.avatar.letter() == "恶"
    out["首字 空"] = cell.avatar.set_icon("", "") == "" and cell.avatar.letter() == ""
    out["头像尺寸"] = (cell.avatar.width(), cell.avatar.height()) == (S.AVATAR, S.AVATAR)
    cell.grab()
    out["头像画了"] = cell.avatar.grab().width() == S.AVATAR
    out["set_cell 换"] = cell.set_cell("pathfinder", "寻路客") == "寻路客"
    out["set_cell 图标"] = cell.icon() == "pathfinder"
    out["apply_theme 不炸"] = cell.apply_theme() is cell
    out["objectName"] = cell.objectName() == "evoLegendCell"
    combo = S.ComboCell(legends=[{"icon": "a", "name": "甲"}, {"icon": "b", "name": "乙"}])
    combo.resize(100, 30)
    combo.show()
    app.processEvents()
    out["combo 两个"] = combo.count() == 2
    out["combo icons"] = combo.icons() == ["a", "b"]
    out["combo tip"] = combo.tip() == "甲、乙"
    combo.set_cell(["c", "d", "e", "f"])
    out["换 → 上限三个"] = combo.count() == 3 and combo.icons() == ["c", "d", "e"]
    combo.grab()
    out["combo 画了"] = combo.grab().width() > 0
    out["apply_theme 不炸"] = combo.apply_theme() is combo
    bar = S.ShareBar(width=42.7, text="R-301")
    bar.resize(180, 26)
    bar.show()
    app.processEvents()
    out["share 值"] = bar.value() == 42.7
    out["share 宽按 84"] = bar.width_pct() == 35.0
    out["share 字"] = bar.label() == "R-301"
    bar.set_width(100)
    out["share 100 → 满"] = bar.width_pct() == 84
    bar.set_width(0)
    out["share 0 → 0 宽"] = bar.width_pct() == 0
    out["apply_theme 不炸"] = bar.apply_theme() is bar
    out["objectName"] = bar.objectName() == "evoShareBar"
    sp = S.SpreadBar(spread="冠军 12%，第 2–3 30%", segments=[("p1", 12.0), ("p2", 30.0), ("p3", 58.0)])
    sp.resize(240, 26)
    sp.show()
    app.processEvents()
    out["spread 三段"] = sp.count() == 3
    out["spread tip"] = sp.spread() == "冠军 12%，第 2–3 30%"
    # 第 81 轮：条现在撑满列宽、段按百分比画。以前 track 写死 BAR_W*2=168、段是那次算的像素
    out["spread 三段填满"] = abs(sum(sp.widths()) - 240) < 1
    out["seg_color 四个"] = (sp.seg_color("p1"), sp.seg_color("p5"), sp.seg_color("zz")) == \
                       (QColor("#c8a05a"), QColor("#454b56"), QColor("#5a6270"))
    sp.set_spread(segments=[("p1", 100.0)])
    out["换 → 一段"] = sp.count() == 1
    sp.grab()
    out["spread 画了"] = sp.grab().width() > 0
    out["apply_theme 不炸"] = sp.apply_theme() is sp
    head = S.CardHead(heading_id="h-x", title="武器", extra="· 前 3")
    head.resize(260, 30)
    head.show()
    app.processEvents()
    out["标题"] = head.text() == "武器"
    out["extra 显"] = head.has_extra() is True
    out["heading_id"] = head.heading_id == "h-x"
    head.set_head("传奇")
    out["set_head → extra 藏"] = head.text() == "传奇" and head.has_extra() is False
    head.set_head("武器", "· 前 3")
    out["换回来"] = head.has_extra() is True
    out["apply_theme 不炸"] = head.apply_theme() is head
    out["objectName"] = head.objectName() == "evoCardHead"
    banner = S.ReviewBanner(count=3)
    banner.resize(340, 36)
    banner.show()
    app.processEvents()
    out["banner 数"] = banner.count() == 3
    out["banner 字"] = banner.text.text() == "有 3 局识别结果不确定，需要你确认"
    out["banner link"] = banner.data()["link"] == "/matches?review=1"
    out["strong"] = banner.strong.text() == "去确认 →"
    asked = []
    banner.clicked.connect(lambda data: asked.append(data["count"]))
    # ⚠ 第 100 轮：右边那颗 `QPushButton("")`（空字 64×40 的灰块）删了，整条横幅可点
    _press(banner)
    out["clicked 发了"] = asked == [3]
    out["整条是手型"] = banner.cursor().shape() == Qt.CursorShape.PointingHandCursor
    out["没有空的按下件"] = not [b for b in banner.findChildren(QPushButton) if not b.text()]
    asked.clear()
    banner.set_count(0)
    _press(banner)
    out["0 局按了不算"] = asked == []
    banner.set_count(3)
    banner.set_count(0)
    out["0 → 藏"] = banner.isHidden()
    banner.set_count(5)
    out["换回来显"] = not banner.isHidden() and banner.count() == 5
    out["图标画了"] = banner.icon.grab().width() == 18
    out["set_color"] = banner.icon.set_color("#ffffff") == QColor("#ffffff")
    out["apply_theme 不炸"] = banner.apply_theme() is banner
    out["objectName"] = banner.objectName() == "evoReviewBanner"
    return out


# ---------- ③ 曲线 ----------
def chart_checks():
    out = {}
    canvas = S.ChartCanvas(curve=CURVE)
    canvas.resize(320, 90)
    canvas.show()
    app.processEvents()
    out["有数据"] = canvas.has_data() is True
    out["aria"] = canvas.aria() == "5 局"
    out["刻度两个"] = canvas.tick_labels() == ["40", "20"]
    out["刻度 top"] = canvas.tick_tops() == [0.0, 50.0]
    out["end top"] = canvas.end_top() == 22.0
    pts = canvas.points("line")
    out["points 五个"] = len(pts) == 5
    out["第一个点 0,90"] = pts[0] == (0.0, 90.0)
    out["缩放了"] = abs(pts[1][0] - 80.0) < 0.5
    canvas.grab()
    out["画了"] = canvas.grab().width() == 320
    out["set_curve None"] = canvas.set_curve(None) is None
    out["None → 没数据"] = canvas.has_data() is False
    out["None → 点空"] = canvas.points("line") == []
    canvas.set_curve(FLAT)
    out["空 points 也空"] = canvas.points("area") == []
    canvas.set_curve({"w": 0, "h": 0, "line": "1,2"})  # float(0 or CHART_W) → 按默认宽算，不是除零
    out["w=0 → 按默认宽"] = len(canvas.points("line")) == 1
    canvas.set_curve({"w": 100, "h": 100, "line": "1,2 bad 3,4"})
    out["坏的一段跳过"] = len(canvas.points("line")) == 2
    out["tick_labels 空"] = S.ChartCanvas().tick_labels() == []
    out["end_top 空"] = S.ChartCanvas().end_top() == 0.0
    out["aria 空"] = S.ChartCanvas().aria() == "0 局"
    canvas.set_colors("#111111", "#222222")
    out["set_colors 字串"] = canvas._muted == QColor("#111111")
    canvas.set_colors(QColor(1, 2, 3), QColor(4, 5, 6))
    out["set_colors QColor"] = canvas._text == QColor(4, 5, 6)
    box = S.ChartBox(curve=CURVE, title="伤害曲线（每局）")
    box.resize(340, 140)
    box.show()
    app.processEvents()
    out["标题"] = box.chart_title.text() == "伤害曲线（每局）"
    out["有数据"] = box.has_data() is True
    out["空那句藏"] = box.empty.isHidden()
    out["aria"] = box.aria() == "5 局"
    out["curve() 那些"] = box.curve()["n"] == 5
    box.set_curve(None)
    out["None → 空那句显"] = not box.empty.isHidden()
    out["None → canvas 藏"] = box.canvas.isHidden()
    box.set_curve(CURVE)
    out["换回来"] = box.has_data() is True and box.canvas.isHidden() is False
    out["set_title"] = box.set_title("KD 曲线（累计）") == "KD 曲线（累计）"
    box.set_title("")
    out["空标题藏"] = box.chart_title.isHidden()
    out["apply_theme 不炸"] = box.apply_theme() is box
    out["objectName"] = box.objectName() == "evoChartBox"
    return out


# ---------- ④ KD 那一节 ----------
def section_checks():
    out = {}
    card = S.KdCard(one=ONE)
    card.resize(380, 440)
    card.show()
    app.processEvents()
    out["名字"] = card.name() == "排位"
    out["KD"] = card.value("kd") == "1.80"
    out["KD 那句"] = card.sub("kd") == "120 杀 / 60 死"
    out["场均"] = card.value("avg") == "986"
    out["场均那句"] = card.sub("avg") == "共 62 局"
    out["两个标签"] = [card.cards[key]["tag"].text() for key in ("kd", "avg")] == ["KD", "场均伤害"]
    out["图两个"] = card.chart("damage").has_data() is True and card.chart("kd").has_data() is True
    out["图标题"] = card.chart("damage").chart_title.text() == "伤害曲线（每局）"
    card.set_card(PUBS)
    out["换匹配"] = card.name() == "匹配" and card.value("kd") == "1.20"
    out["换 → 图空那句显"] = not card.chart("damage").empty.isHidden()
    out["换 → 场均那句"] = card.sub("avg") == "共 55 局"
    card.set_card(ONE)
    out["换回来"] = card.chart("damage").has_data() is True
    card.set_card({})
    out["空 → 全是破折号"] = card.value("kd") == "—" and card.value("avg") == "—"
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["objectName"] = card.objectName() == "evoKdCard"
    sec = S.KdSection(kd=KD)
    sec.resize(780, 680)
    sec.show()
    app.processEvents()
    out["两列"] = sec.keys() == ["ranked", "pubs"]
    out["标题"] = sec.head.text() == S.KD_TITLE
    out["note"] = sec.note.text() == S.KD_NOTE
    out["排位那张"] = sec.columns["ranked"].value("kd") == "1.80"
    out["匹配那张"] = sec.columns["pubs"].value("kd") == "1.20"
    out["匹配没曲线"] = sec.columns["pubs"].chart("damage").has_data() is False
    out["排位有曲线"] = sec.columns["ranked"].chart("damage").has_data() is True
    out["heading_id"] = sec.head.heading_id == "h-stats-kd"
    sec.set_kd({"ranked": ONE})
    out["pubs 缺 → 藏"] = sec.keys() == ["ranked"]
    sec.set_kd(KD)
    out["换回来两列"] = sec.keys() == ["ranked", "pubs"]
    sec.set_kd(None)
    out["空 KD → 两列都藏"] = sec.keys() == []  # kd_section({}) 的 columns 是空的
    out["apply_theme 不炸"] = sec.apply_theme() is sec
    out["objectName"] = sec.objectName() == "evoKdSection"
    out["stats_small_kd 给一份"] = S.stats_small_kd(KD) is not None
    got = S.attach_stats_small(sec, KD, 3)
    out["attach 那三个"] = sorted(got) == ["banner", "host", "section"]
    out["banner 显"] = got["banner"].count() == 3
    out["section 两列"] = got["section"].keys() == ["ranked", "pubs"]
    out["_stats_small 存了"] = sec._stats_small is not None
    out["attach 非 QWidget 不炸"] = S.attach_stats_small(None) is not None
    return out


def px_checks():
    """第 168 轮：qt_stats_small 四件自绘的像素验证。

    ⚠ 透明画布回读族又添两员：ChartCanvas 0.14 的 chart-fill `#5AA0FF` 回读 `FF5C9CFF`
    （R +2 / G −4）、0.5px 刻度线 muted `8A9099` 回读 `FF8B8F97`。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def n(img, rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out = {}

    #: ⚠ LegendAvatar：legend_pixmap 没缓存走兜底——border 色实心椭圆 + 名字首字（muted 粗体）
    la = S.LegendAvatar(name="幽灵队友")
    la.setFixedSize(24, 24)
    lai = img_of(la)
    out["头像兜底 border 椭圆"] = n(lai, QColor("#262C38").rgb()) > 250
    out["头像兜底首字 muted"] = n(lai, QColor("#9AA3B2").rgb()) > 15

    #: ⚠ SpreadBar：百分比段、圆角裁剪、p1 金 / p3 灰；40+60 满格时轨道看不见
    sb = S.SpreadBar()
    sb.setFixedSize(200, 8)
    sb.set_spread(segments=[("p1", 40), ("p3", 60)])
    sbi = img_of(sb)
    p1 = {x for x in range(200) if any(sbi.pixelColor(x, y).rgb() == QColor("#C8A05A").rgb() for y in range(8))}
    p3 = {x for x in range(200) if any(sbi.pixelColor(x, y).rgb() == QColor("#7B8492").rgb() for y in range(8))}
    out["分布条 p1 0..79"] = bool(p1) and (min(p1), max(p1)) == (0, 79)
    out["分布条 p3 80..199"] = bool(p3) and (min(p3), max(p3)) == (80, 199)
    sb2 = S.SpreadBar()
    sb2.setFixedSize(200, 8)
    sb2.set_spread(segments=[("p1", 30), ("p2", 40)])
    sbi2 = img_of(sb2)
    trk = {x for x in range(200) if any(sbi2.pixelColor(x, y).rgb() == QColor("#262C38").rgb() for y in range(8))}
    out["分布条 70% 露轨道"] = bool(trk) and min(trk) >= 138

    #: ⚠ WarningIcon：24 viewBox 三角 + 竖 + 点，2px 圆接圆头，#e0c07a
    wi = S.WarningIcon(size=48, color="#e0c07a")
    wimg = img_of(wi)
    out["警告三角金 231 颗"] = n(wimg, QColor("#E0C07A").rgb()) > 150
    out["警告三角角上透明"] = wimg.pixelColor(1, 1).alpha() == 0 and wimg.pixelColor(46, 1).alpha() == 0

    #: ⚠ ChartCanvas：GUTTER 44 右侧刻度槽、面积 0.14、线 2px、0.5px 刻度线、末端 6×6 点
    cc = S.ChartCanvas()
    cc.setFixedSize(200, 120)
    cc.set_curve({"w": 100.0, "h": 100.0, "area": "0,100 50,50 100,20", "line": "0,100 50,50 100,20",
                  "y_ticks": [{"top": 0, "label": "5000"}, {"top": 50, "label": "2500"}], "end": {"top": 20}})
    cci = img_of(cc)
    line = QColor(74, 158, 255).rgb()
    out["曲线线 2px 150+ 颗"] = sum(1 for y in range(120) for x in range(156) if cci.pixelColor(x, y).rgb() == line) > 150
    out["面积 0.14 回读 5C9CFF"] = n(cci, QColor(0x5C, 0x9C, 0xFF).rgb()) > 300
    out["刻度线 0.5px 回读 8B8F97"] = n(cci, QColor(0x8B, 0x8F, 0x97).rgb()) > 100
    out["末端点在刻度槽边"] = sum(1 for y in range(18, 31) for x in range(157, 164)
                                if cci.pixelColor(x, y).rgb() == line) > 15
    return out


groups = (("logic_checks", logic_checks), ("cell_checks", cell_checks),
          ("chart_checks", chart_checks), ("section_checks", section_checks), ("px_checks", px_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
