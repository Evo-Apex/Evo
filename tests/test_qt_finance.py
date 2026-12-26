# -*- coding: utf-8 -*-
"""收支公示的测试（第 31 轮）。

单独跑：python tests/test_qt_finance.py
四组：money_checks / state_checks 纯逻辑 + card_checks / dialog_checks 控件。
`finance_view()` 走真模块（本机有存着的 finance.json 就 ready，没有就 off）；卡片和弹窗那组用
手搭的 `RAW`（五种行：两笔收入、一笔支出、一行 kind 坏、一行没金额）+ `VIEW`。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtfin"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

import qt_finance as F  # noqa: E402

app = QApplication.instance() or QApplication([])

RAW = {"v": 1, "updated": "2026-12-01", "items": [
    {"kind": "in", "name": "赞助", "amount": 1000.0, "note": "微信"},
    {"kind": "in", "name": "赞助二", "amount": 500.5},
    {"kind": "out", "name": "服务器", "amount": 240.0, "note": "一年"},
    {"kind": "zz", "name": "坏行"},
    {"name": "没金额"},
    {"kind": "in", "name": "", "amount": 5.0}]}
DATA = F.clean(RAW)
VIEW = F.view({"data": DATA, "off": False, "error": None, "ok": True, "fetched": 1797600000,
               "fetched_text": "12-18 23:00"})
OFF = F.view({"data": None, "off": True, "error": None, "ok": True, "fetched_text": "12-01 09:00"})
ERROR = F.view({"data": None, "off": False, "error": "timeout", "ok": False})
MISSING = F.view({"data": None, "off": False, "error": None, "ok": True, "missing": True})
DEFICIT = F.view({"data": F.clean({"v": 1, "items": [{"kind": "in", "name": "小", "amount": 10.0},
                                                     {"kind": "out", "name": "大", "amount": 90.0}]}),
                  "off": False, "error": None, "ok": True, "fetched_text": "12-18 23:00"})


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 钱 ----------
def money_checks():
    out = {}
    out["money 三种"] = (F.money(123450), F.money(0), F.money(100)) == ("¥1,234.50", "¥0.00", "¥1.00")
    out["money 千分位"] = F.money(123456789) == "¥1,234,567.89"
    out["money 负的"] = F.money(-1500) == "−¥15.00"
    out["money 不是数"] = F.money("x") == "+0"
    out["cents 正常"] = F.cents(1234.5) == 123450 and F.cents(0) == 0 and F.cents(7) == 700
    out["cents 字"] = F.cents("1234.5") is None  # 只收数字
    out["cents True"] = F.cents(True) is None  # bool 不算
    out["cents 三位小数"] = F.cents(12.345) is None
    out["cents 负"] = F.cents(-1.0) is None
    out["cents 太大"] = F.cents(float(F.AMOUNT_MAX) + 1) is None
    out["cents 上限那个"] = F.cents(1.0) == 100
    out["clean 合计"] = (DATA["income"], DATA["expense"]) == (150050, 24000)
    out["clean 三笔"] = len(DATA["items"]) == 3  # 坏 kind、没名字、没金额都去掉
    out["clean 日期"] = DATA["updated"] == "2026-12-01"
    out["clean 日期坏"] = F.clean({**RAW, "updated": "2026-12-1"})["updated"] is None
    out["clean 不是 dict"] = F.clean([1]) is None
    out["clean v 不对"] = F.clean({**RAW, "v": 2}) is None
    out["clean 没 items"] = F.clean({"v": 1}) is None
    out["clean 空 dict"] = F.clean({}) is None
    out["clean 上限"] = len(F.clean({"v": 1, "items": [{"kind": "in", "name": "x", "amount": 1.0}] *
                                    (F.MAX_ITEMS + 20)})["items"]) == F.MAX_ITEMS
    out["clean 备注留着"] = DATA["items"][0]["note"] == "微信"
    out["clean 没备注是空"] = DATA["items"][1]["note"] == ""
    out["level 有结余"] = F.level(DATA) == 0.8401
    out["level 空的"] = F.level({"income": 0, "expense": 0}) == 0.0
    out["level 亏的"] = F.level({"income": 100, "expense": 900}) == 0.0
    out["level None"] = F.level(None) == 0.0
    out["kind_text"] = (F.kind_text("in"), F.kind_text("out"), F.kind_text("zz")) == ("收入", "支出", "")
    out["row_amount 两态"] = (F.row_amount(DATA["items"][0]), F.row_amount(DATA["items"][2])) == \
                   ("+¥1,000.00", "−¥240.00")
    out["row_class"] = (F.row_class(DATA["items"][0]), F.row_class(DATA["items"][2])) == ("finance-in", "finance-out")
    out["item_rows 四列"] = F.item_rows(VIEW)[0] == ["收入", "赞助", "+¥1,000.00", "微信"]
    out["item_rows 没备注"] = F.item_rows(VIEW)[1] == ["收入", "赞助二", "+¥500.50", ""]
    out["item_rows 空"] = F.item_rows({}) == []
    out["has_items"] = (F.has_items(VIEW), F.has_items({})) == (True, False)
    return out


# ---------- ② 四个 state ----------
def state_checks():
    out = {}
    out["四态"] = (F.state_of(VIEW), F.state_of(OFF), F.state_of(ERROR), F.state_of(MISSING)) == \
                   ("ready", "off", "error", "missing")
    out["busy 那态"] = F.state_of(None) == "busy"
    out["blank 是 None"] = F.blank_view() is None
    out["ready 那些数"] = (VIEW["income"], VIEW["expense"], VIEW["balance"]) == ("¥1,500.50", "¥240.00", "¥1,260.50")
    out["share 84"] = VIEW["share"] == 84
    out["deficit False"] = VIEW["deficit"] is False
    out["deficit True"] = DEFICIT["deficit"] is True
    out["亏的 balance 带减号"] = DEFICIT["balance"].startswith("−")
    out["亏的 share None"] = DEFICIT["share"] is None
    out["亏的 level 0"] = DEFICIT["level"] == 0.0
    out["items 带 amount"] = VIEW["items"][0]["amount"] == "¥1,000.00"
    out["items 带 kind_text"] = VIEW["items"][0]["kind_text"] == "收入"
    out["fetched 带上"] = VIEW["fetched"] == "12-18 23:00"
    out["visible 藏 missing"] = (F.visible(VIEW), F.visible(MISSING), F.visible(None)) == (True, False, True)
    out["is_missing"] = (F.is_missing(MISSING), F.is_missing(VIEW)) == (True, False)
    out["is_missing None"] = F.is_missing(None) is False
    out["hint ready error"] = F.hint_text(F.view({"data": DATA, "off": False, "error": "timeout", "ok": True,
                                                  "fetched_text": "12-01"})) == \
                   "这次没读到（timeout），显示的是 12-01 读到的。"
    out["hint ready off"] = "自动检查新版本关着" in F.hint_text(F.view({"data": DATA, "off": True, "error": None,
                                                                        "ok": True, "fetched_text": "12-01"}))
    out["hint 空"] = F.hint_text(VIEW) == ""
    out["show_hint"] = (F.show_hint(VIEW), F.show_hint(ERROR), F.show_hint(F.view({"data": DATA, "off": True,
                                                                                   "error": None, "ok": True}))) == \
                   (False, False, True)
    out["load 三个"] = (F.load_text(OFF), F.load_text(ERROR), F.load_text(VIEW)) == ("读取收支", "重试", "读取最新")
    out["load ready error"] = F.load_text(F.view({"data": DATA, "off": False, "error": "x", "ok": True,
                                                  "fetched_text": ""})) == "重试"
    out["first_button"] = (F.first_button(OFF), F.first_button(VIEW)) == (True, False)
    out["more 有日期"] = F.more_text(VIEW) == "截至 2026-12-01"
    out["more 没日期"] = F.more_text({**VIEW, "updated": None}) == "3 笔"
    out["sr 有 share"] = F.sr_text(VIEW) == "结余 ¥1,260.50，占收入的 84%"
    out["sr 没 share"] = F.sr_text(DEFICIT) == "结余 −¥80.00，支出比收入多"
    out["dialog_head"] = F.dialog_head(VIEW) == "截至 2026-12-01"
    out["dialog_head 没日期"] = F.dialog_head({**VIEW, "updated": None}) == ""
    out["off_hint"] = F.off_hint() == F.OFF_HINT
    out["empty_text"] = F.empty_text() == "还没有明细。"
    out["title"] = F.title_text() == "收支公示"
    out["deficit_note"] = (F.deficit_note(VIEW), F.deficit_note(DEFICIT)) == (False, True)
    out["state_names"] = F.state_names() == ["ready", "off", "error", "missing"]
    out["四态那个 off 字"] = OFF["off"] is True
    out["error 那个 ok"] = ERROR["ok"] is False
    out["finance_view 不炸"] = F.finance_view()["state"] in F.state_names()
    out["enabled 是 bool"] = isinstance(F.enabled(), bool)
    out["url 对"] = F.url().startswith("https://")
    return out


# ---------- ③ 卡片 ----------
def card_checks():
    out = {}
    card = F.FinanceCard(data=VIEW)
    card.resize(240, 220)
    card.show()
    app.processEvents()
    out["收入那行"] = card.rows["in"].text() == "+¥1,500.50"
    out["支出那行"] = card.rows["out"].text() == "−¥240.00"
    out["more"] = card.more.text() == "截至 2026-12-01"
    out["go 那句"] = card.go.text().startswith(F.GO_TEXT)
    out["水位"] = card.water.level() == 0.8401
    out["不是亏的"] = card.water.deficit() is False
    # ⚠ 第 108 轮那三条：`.finance-more` 是一行、上下顺序、水池铺满整张卡
    out["截至和查看明细在一行"] = (card.more.parentWidget(), card.go.parentWidget()) == (card.more_row,) * 2
    out["那一行右边是 stretch"] = card.more_row.layout().count() == 3
    order = [w.objectName() for w in card.ready_box.findChildren(QLabel)
             if w.objectName() in ("evoFinanceLabel",)]
    out["两行标签都在 ready 那一坨里"] = len(order) == 2
    card.water.setGeometry(0, 0, 400, 60)
    host = QWidget()
    hold = QVBoxLayout(host)
    hold.addWidget(card)
    host.resize(420, 120)
    host.show()
    for _ in range(4):
        QApplication.processEvents()
    got = (card.water.width(), card.water.height())
    out[f"水池铺满整张卡（不是 180×34）"] = got[0] > 300
    host.deleteLater()
    out["load 字"] = card.load.text() == F.LOAD_FRESH
    out["data 给了"] = card.data() is VIEW
    out["hint 空"] = card.hint.text() == ""
    card.set_data(DEFICIT)
    out["换亏的 → 水位 0"] = card.water.level() == 0.0
    out["换亏的 → deficit"] = card.water.deficit() is True
    out["换亏的 → 收入变了"] = card.rows["in"].text() == "+¥10.00"
    card.set_data(OFF)
    out["off 那句"] = card.hint.text() == F.OFF_HINT
    out["off 的 load 字"] = card.load.text() == F.LOAD_FIRST
    out["off 水位不动"] = card.water.deficit() is True
    card.set_data(ERROR)
    out["error 的 load 字"] = card.load.text() == F.LOAD_RETRY
    card.set_data(None)
    out["busy 那句"] = card.hint.text() == F.BUSY_TEXT
    out["busy state"] = F.state_of(card.data()) == "busy"
    card.set_data(VIEW)
    out["换回来"] = card.rows["in"].text() == "+¥1,500.50"
    # ⚠ 第 140 轮：鼠标划过起波纹（`finance_water.js:190-199` onMove 的壳版）——
    # 水面本来就是正弦线，壳里加高斯鼓包 + 每帧衰减；`_hover` 那对老半成品终于有人用了
    water = card.water
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    water._hover_amp = 0.0
    water._last_pos = None
    base_y = water.water_y() + 6.0

    def move(x):
        water.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(x, base_y), QPointF(x, base_y),
                                         Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    out["water 收鼠标事件"] = water.hasMouseTracking()
    move(40.0)
    move(120.0)                                  # 有位移才有速度
    out["划过有鼓包"] = water._hover_amp > 0 and water._hover_x == 120.0
    out["鼓包封顶 6"] = water._hover_amp <= 6.0
    dip = water._dip(120.0)
    out["鼠标底下有位移"] = dip > 0.5
    out["离得远就没了"] = water._dip(380.0) < 0.05
    water.paint()
    out["每帧衰减"] = water._hover_amp < dip * 1.0
    for _ in range(60):
        water.paint()
    out["衰减到零"] = water._hover_amp == 0.0
    out["不画不炸"] = water.grab().toImage().height() > 10
    asked = []
    card.asked.connect(lambda force: asked.append(force))
    out["点了要读"] = card.reload() is VIEW
    out["发了 asked"] = asked == [False]  # ready → force False（只是刷新）
    card.set_data(ERROR)
    card.reload()
    out["error 那个 force"] = asked == [False, True]
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["attach 塞得进"] = F.attach_card(card) is not None
    out["_finance 存了"] = card._finance is not None
    out["attach 非 QWidget 不炸"] = F.attach_card(None) is not None
    out["finance_card 给一份"] = F.finance_card() is not None
    return out


# ---------- ④ 弹窗 ----------
def dialog_checks():
    out = {}
    dialog = F.FinanceDialog(data=VIEW)
    dialog.resize(560, 420)
    dialog.show()
    app.processEvents()
    out["标题"] = dialog.title.text() == F.TITLE
    out["窗口标题"] = dialog.windowTitle() == F.TITLE
    out["截至"] = dialog.head_text() == "截至 2026-12-01"
    out["四列头"] = [dialog.table.horizontalHeaderItem(c).text() for c in range(4)] == list(FinanceColumns())
    out["三行"] = dialog.rows() == 3
    out["第一行"] = [dialog.table.item(0, c).text() for c in range(4)] == ["收入", "赞助", "+¥1,000.00", "微信"]
    out["第三行支出"] = dialog.table.item(2, 2).text() == "−¥240.00"
    out["备注留空那个"] = dialog.table.item(1, 3).text() == ""
    out["金额右对齐"] = dialog.table.item(0, 2).textAlignment() & int(F.Qt.AlignmentFlag.AlignRight) != 0
    out["收入那格"] = dialog.sums["in"].text() == "+¥1,500.50"
    out["支出那格"] = dialog.sums["out"].text() == "−¥240.00"
    out["表可见"] = dialog.table.isVisible() or not dialog.table.isHidden()
    out["empty 藏"] = dialog.empty.isHidden()
    out["不可编辑"] = dialog.table.editTriggers() == F.QTableWidget.EditTrigger.NoEditTriggers
    out["不可选行"] = dialog.table.selectionMode() == F.QTableWidget.SelectionMode.NoSelection
    out["竖头藏了"] = dialog.table.verticalHeader().isVisible() is False
    dialog.set_data({**VIEW, "items": []})
    out["空 → 0 行"] = dialog.rows() == 0
    out["空 → empty 显"] = not dialog.empty.isHidden()
    out["空 → 表藏"] = dialog.table.isHidden()
    out["空 → 收入还在"] = dialog.sums["in"].text() == "+¥1,500.50"
    dialog.set_data({**VIEW, "updated": None})
    out["没日期 → 截至空"] = dialog.head_text() == ""
    dialog.set_data(VIEW)
    out["换回来 3 行"] = dialog.rows() == 3
    out["close_button 是按钮"] = dialog.close_button.text() == F.CLOSE_TEXT
    out["不撞 QDialog.close"] = callable(dialog.close)
    out["apply_theme 不炸"] = dialog.apply_theme() is dialog
    out["open_finance"] = F.open_finance(dialog, VIEW).rows() == 3
    out["open_finance None 父"] = F.open_finance(None, VIEW).rows() == 3
    return out


def FinanceColumns():
    return ("类型", "名称", "金额", "备注")


def px_checks():
    """第 170 轮：WaterCanvas 水池的像素验证——半池水 + 亏空波线。"""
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
    water = img_of(F.WaterCanvas(level=0.5, width=180, height=34))
    #: 面积 alpha 70 回读 FF5B5B（accent 5A5A 挪一档，166 轮那族）；线 alpha 160 精确回读
    out["水池半池 面积 5B5B"] = n(water, QColor(0xFF, 0x5B, 0x5B).rgb()) > 2000
    out["水池 波线 accent 精确"] = n(water, QColor("#FF5A5A").rgb()) > 60
    deficit = img_of(F.WaterCanvas(deficit=True, width=180, height=34))
    out["亏空 红色波线 D9534F"] = n(deficit, QColor("#D9534F").rgb()) > 100
    return out


def hover_checks():
    """第 180 轮：hover 状态族——水池波线跟着指针鼓一个 gaussian 包。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    out = {}
    wc = F.WaterCanvas(level=0.5, width=180, height=34)
    wc.setFixedSize(180, 34)
    i0 = img_of(wc)
    wc._hover_x = 90.0
    wc._hover_amp = 1.0
    wc.update()
    i1 = img_of(wc)
    diff = sum(1 for y in range(i0.height()) for x in range(i0.width())
               if i0.pixelColor(x, y) != i1.pixelColor(x, y))
    #: 探针量过：amp 1.0 时波线在 hover_x 附近鼓起，321 颗像素不同
    out["hover 波线鼓包 200+"] = diff > 200
    wc._hover_amp = 0.0
    wc._hover_x = 20.0
    i2 = img_of(wc)
    diff2 = sum(1 for y in range(i0.height()) for x in range(i0.width())
                if i0.pixelColor(x, y) != i2.pixelColor(x, y))
    #: amp 0 时波线回原位——和 amp 0 的基线图完全相同（探针实测 d=0），
    #: 和鼓包那张差回来（321）
    out["amp 归零鼓包消失"] = diff2 == 0
    return out


groups = (("money_checks", money_checks), ("state_checks", state_checks),
          ("card_checks", card_checks), ("dialog_checks", dialog_checks), ("px_checks", px_checks),
          ("hover_checks", hover_checks))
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
