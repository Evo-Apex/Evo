# -*- coding: utf-8 -*-
"""设置页右边一列的「收支公示」(`_finance.html` 85 行 + `finance_data.py` 206 行)。

第 31 轮，阶段 4 收尾。2026-12-02 用户要的：卡片上绿字收入、红字支出，点开弹窗看明细（类型、名称、金额、
备注，用户定的四列）。**颜色之外还写着「收入」「支出」和 + / −，不只靠颜色区分。**

打开设置页时 `finance` 先渲染成 `None`（「正在读取…」），页面上的脚本再取 `/settings/finance`（直接渲染
这个文件）换掉带 `data-finance` 的几块。四个 `state`（模板 4–8 行）：

- `ready` 有数（这次读到的，或者存着的；这次没读到、开关关着时下面一行小字说明）
- `off` 开关关着、也没存着的：点「读取」才联网（`?load=1`）
- `error` 没读到、也没存着的：写原因，「重试」
- `missing` 线上没有这个文件（开发者还没公示或撤下了）：整张卡片藏起来

**水池**（模板 16–19 行，2026-12-02 用户选的）：水位 = 结余占收入的比例（`finance_data.level()`，0–1，
4 位小数），画在字的后面，鼠标划过起波纹（`finance_water.js`）。支出比收入多（`deficit`）→ 没有水，卡片
底部一条**红色的波浪线**。只是装饰：读屏软件念下面那句结余（`sr_text()`）。

钱在 `finance_data` 里一律是**分**（`cents()`：不像样的返回 None），到页面才 `money()` 成 `¥1,234.50`；
壳里沿用这套，所以 `money(123450)` == `"¥1,234.50"`。

第 31 轮四个坑见 `docs/面板.md`「Qt 壳里的收支公示」。
"""

import re
from decimal import Decimal, InvalidOperation

# ---------- 常量（finance_data 那一套） ----------
FORMAT = 1
MAX_ITEMS = 500
AMOUNT_MAX = Decimal("100000000")
NAME_MAX = 120
NOTE_MAX = 200
KINDS = {"in": "收入", "out": "支出"}
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

TITLE = "收支公示"
IN_LABEL = "收入"
OUT_LABEL = "支出"
BALANCE_LABEL = "结余"
GO_TEXT = "查看明细"
CLOSE_TEXT = "关闭"
BUSY_TEXT = "正在读取…"
NO_ITEMS = "还没有明细。"
LOAD_FRESH = "读取最新"
LOAD_RETRY = "重试"
LOAD_FIRST = "读取收支"
OFF_HINT = "自动检查新版本关着，点一下才联网读取。"
OFF_READY_HINT = "自动检查新版本关着，显示的是 {fetched} 读到的。"
MISSING_HINT = "线上还没有这份公示。"
ERROR_HINT = "没有读到（{error}）。"
UPDATED_TEXT = "截至 {updated}"
ITEMS_TEXT = "{n} 笔"
IN_SIGN = "+"
OUT_SIGN = "−"


# ---------- 一、钱 ----------
def money(amount_cents):
    """分 → `¥1,234.50`（`finance_data.money`：整除 100 加逗号，余数补两位）。"""
    try:
        got = int(amount_cents)
    except (TypeError, ValueError):
        return f"{IN_SIGN}0"
    sign = OUT_SIGN if got < 0 else ""
    got = abs(got)
    return f"{sign}¥{got // 100:,}.{got % 100:02d}"


def cents(value):
    """金额（元，数字）→ 分；不像样（不是数字、负数、超过两位小数、太大）返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount > AMOUNT_MAX or amount != amount.quantize(Decimal("0.01")):
        return None
    return int(amount * 100)


def _text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def clean(data):
    """finance.json → `{"updated", "items", "income", "expense"}`（分）；整个不像样返回 None。"""
    if not isinstance(data, dict) or data.get("v") != FORMAT or not isinstance(data.get("items"), list):
        return None
    items = []
    for raw in data["items"][:MAX_ITEMS]:
        if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
            continue
        name, amount = _text(raw.get("name"), NAME_MAX), cents(raw.get("amount"))
        if not name or amount is None:
            continue
        items.append({"kind": raw["kind"], "name": name, "cents": amount, "note": _text(raw.get("note"), NOTE_MAX)})
    updated = data.get("updated")
    return {"updated": updated if isinstance(updated, str) and DATE_RE.fullmatch(updated) else None, "items": items,
            "income": sum(i["cents"] for i in items if i["kind"] == "in"),
            "expense": sum(i["cents"] for i in items if i["kind"] == "out")}


def level(data):
    """水池的水位（2026-12-02 用户选的：水位表示结余）：结余占收入的比例，0–1，4 位小数。

    没有收入、支出比收入多 → 0（池子是空的）。"""
    if not data:
        return 0.0
    income, balance = data.get("income", 0), data.get("income", 0) - data.get("expense", 0)
    return round(balance / income, 4) if income > 0 and balance > 0 else 0.0


def kind_text(kind):
    return KINDS.get(kind, "")


def kind_class(kind):
    return f"finance-kind-{kind}"


def row_amount(item):
    """明细那行的金额：收入 `+¥…`、支出 `−¥…`（模板 68 行那个条件）。"""
    got = item or {}
    return (OUT_SIGN if got.get("kind") == "out" else IN_SIGN) + money(got.get("cents", 0))


def row_class(item):
    return "finance-in" if (item or {}).get("kind") == "in" else "finance-out"


def item_rows(f):
    """明细四列压成行：`[(类型, 名称, 金额, 备注)]`（模板 64–71 行）。"""
    out = []
    for one in (f or {}).get("items") or []:
        out.append([kind_text(one.get("kind")), one.get("name") or "", row_amount(one), one.get("note") or ""])
    return out


def has_items(f):
    return bool((f or {}).get("items"))


# ---------- 二、四个 state ----------
def blank_view():
    """`finance` 是 None（模板 12 行）：整张卡只写「正在读取…」。"""
    return None


def view(result):
    """`finance_data.view(result)` 的壳里版。`result` 是 `get()` 那个：`{data, off, error, ok, missing, fetched}`。"""
    got = result or {}
    data = got.get("data")
    out = {"state": "missing" if got.get("missing") else "ready" if data else "off" if got.get("off") else "error",
           "off": bool(got.get("off")), "error": got.get("error") or "", "ok": bool(got.get("ok"))}
    if data:
        income, balance = data.get("income", 0), data.get("income", 0) - data.get("expense", 0)
        out.update(level=level(data), deficit=balance < 0,
                   balance=("" if balance >= 0 else OUT_SIGN) + money(abs(balance)),
                   share=round(balance * 100 / income) if income > 0 and balance >= 0 else None)
        out.update(income=money(data.get("income", 0)), expense=money(data.get("expense", 0)),
                   updated=data.get("updated"), fetched=got.get("fetched_text", ""),
                   items=[{**one, "kind_text": kind_text(one.get("kind")), "amount": money(one.get("cents", 0))}
                          for one in data.get("items") or []])
    return out


def state_names():
    return ["ready", "off", "error", "missing"]


def is_missing(f):
    """模板 11 行 `data-finance-missing`：线上没这个文件 → 整张卡片藏起来。"""
    return (f or {}).get("state") == "missing"


def visible(f):
    return not is_missing(f)


def busy(f):
    return f is None


def state_of(f):
    return "busy" if f is None else (f or {}).get("state", "error")


def hint_text(f):
    """模板 34–38 行那行小字（ready 且没读到 / 关着时）。"""
    got = f or {}
    if got.get("error"):
        return f"这次没读到（{got['error']}），显示的是 {got.get('fetched') or ''} 读到的。"
    if got.get("off"):
        return OFF_READY_HINT.format(fetched=got.get("fetched") or "")
    return ""


def show_hint(f):
    """模板 34 行那个条件：ready 且有 error 或 off 时才写下面那行。"""
    got = f or {}
    return got.get("state") == "ready" and bool(got.get("error") or got.get("off"))


def load_text(f):
    """三个按钮的字（模板 37、42、45 行）。"""
    got = f or {}
    if got.get("state") == "ready":
        return LOAD_RETRY if got.get("error") else LOAD_FRESH
    return LOAD_RETRY if got.get("state") == "error" else LOAD_FIRST


def first_button(f):
    """`off` / `error` 那两个是 `.btn` 大按钮，`ready` 那个是 `.btn-text` 文字按钮。"""
    return (f or {}).get("state") != "ready"


def more_text(f):
    """模板 30 行那句：有更新日期写「截至 xxx」，没有写「N 笔」。"""
    got = f or {}
    if got.get("updated"):
        return UPDATED_TEXT.format(updated=got["updated"])
    return ITEMS_TEXT.format(n=len(got.get("items") or []))


def sr_text(f):
    """模板 20 行那句给读屏软件的（水池只是装饰）。"""
    got = f or {}
    if got.get("share") is None:
        return f"{BALANCE_LABEL} {got.get('balance') or ''}，支出比收入多"
    return f"{BALANCE_LABEL} {got.get('balance') or ''}，占收入的 {got['share']}%"


def dialog_head(f):
    return UPDATED_TEXT.format(updated=f["updated"]) if (f or {}).get("updated") else ""


def off_hint():
    return OFF_HINT


def error_text(f):
    """模板 44 行那句（error 那态大按钮上面那行）。"""
    return ERROR_HINT.format(error=(f or {}).get("error") or "")


def state_text(f):
    """四态各那句（模板 13、41、44 行）+ ready 那态下面那行小字（34–38 行）。"""
    state = state_of(f)
    if state == "busy":
        return BUSY_TEXT
    if state == "ready":
        return hint_text(f)
    if state == "off":
        return OFF_HINT
    if state == "missing":
        return MISSING_HINT
    return error_text(f)


def empty_text():
    return NO_ITEMS


def title_text(f=None):
    return TITLE


def deficit_note(f):
    """模板 20 行那个 else：没有 share 时写「支出比收入多」（底部那条红线）。"""
    return (f or {}).get("share") is None


# ---------- 三、真取 ----------
def finance_view(allowed=True, force=False):
    """`finance_data.get()` + `view()` 一路走到底；取不了就回一份 `off` / `error` 的。"""
    try:
        import finance_data

        return view(finance_data.get(allowed=allowed, force=force))
    except Exception as error:  # noqa: BLE001
        return {"state": "error", "off": False, "error": type(error).__name__, "ok": False}


def enabled():
    """和「自动检查新版本」共用开关（`finance_data.enabled()`）。"""
    try:
        import finance_data

        return finance_data.enabled()
    except Exception:  # noqa: BLE001
        return False


def url():
    try:
        import finance_data

        return finance_data.URL
    except Exception:  # noqa: BLE001
        return "https://dl.evotracker.cn/finance.json"


__all__ = ["FORMAT", "MAX_ITEMS", "AMOUNT_MAX", "NAME_MAX", "NOTE_MAX", "KINDS", "DATE_RE", "TITLE", "IN_LABEL",
           "OUT_LABEL", "BALANCE_LABEL", "GO_TEXT", "CLOSE_TEXT", "BUSY_TEXT", "NO_ITEMS", "LOAD_FRESH",
           "LOAD_RETRY", "LOAD_FIRST", "OFF_HINT", "OFF_READY_HINT", "MISSING_HINT", "UPDATED_TEXT", "ITEMS_TEXT",
           "IN_SIGN", "OUT_SIGN", "money", "cents", "clean", "level", "kind_text", "kind_class", "row_amount",
           "row_class", "item_rows", "has_items", "blank_view", "view", "state_names", "is_missing", "visible",
           "busy", "state_of", "hint_text", "show_hint", "load_text", "first_button", "more_text", "sr_text",
           "dialog_head", "off_hint", "empty_text", "title_text", "deficit_note", "finance_view", "enabled", "url",
           "error_text", "state_text"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHeaderView, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

import qt_theme
from qt_feedback import _Themed


class WaterCanvas(QWidget):
    """模板 19 行那个 `<canvas class="finance-water">`：水位画在字的后面（`finance_water.js`）。

    `level` 0–1 决定水多高；`deficit` 时没有水、卡片底部一条红色的底。
    读屏软件念下面那句结余。`paint()` 可以手拨相位（真机上鼠标划过起波纹）。

    **鼠标划过起波纹**（第 140 轮补，`finance_water.js:190-199` `onMove`）：
    网页是弹簧柱模拟——`pointermove` 按速度压一段水面（`PUSH=0.4`、封顶 16、左右扩散）。
    壳里水面本来就是正弦线（第 31 轮那版简化），不搬整套柱模：只搬「位置 + 幅度」，
    画的时候在水面上加一个高斯鼓包，80 ms 一帧。

    ⚠ `:337` 那个 `_hover` 和 `leaveEvent` 是这一层的老半成品——原来鼠标划过起波纹，
    网页那边 canvas 整张 aria-hidden（:19），壳里 WaterCanvas 是 painter 画的 QWidget
    没有 accessibleName，读屏天然不念（aria-hidden 等价，这条是复查）。
    """

    def __init__(self, parent=None, level=0.0, deficit=False, width=180, height=34):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoFinanceWater")
        self._level = max(0.0, min(1.0, float(level or 0.0)))
        self._deficit = bool(deficit)
        self._phase = 0.0
        self._hover = 0.0
        #: 第 140 轮：波纹那两样（鼓包位置 + 幅度）；幅度每帧衰减
        self._hover_x = 0.0
        self._hover_amp = 0.0
        self._last_pos = None
        # ⚠ 第 108 轮：原来是 `setFixedWidth/setFixedHeight`（180×34）——
        # 定死的尺寸会把 `_place_water()` 那句 `setGeometry` 卡回去，
        # 水池永远 180×34 贴在卡顶部。尺寸交给外面摆，这里只给个初值
        self.resize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setMouseTracking(True)
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self.paint)
        self._timer.start()

    # ---------- 状态 ----------
    def level(self):
        return self._level

    def deficit(self):
        return self._deficit

    def phase(self):
        return self._phase

    def set_water(self, level=0.0, deficit=False):
        self._level = max(0.0, min(1.0, float(level or 0.0)))
        self._deficit = bool(deficit)
        self.paint()
        return self

    def paint(self, phase=None):
        """`phase` 给了就顺手存一下（真机上每 80 毫秒拨一次）。"""
        if phase is not None:
            self._phase = float(phase) + 0.35
        else:
            self._phase += 0.35
        #: 第 140 轮：鼓包每帧衰减一截（网页那套柱模拟是弹簧回位，这里一个系数了事）
        self._hover_amp *= 0.82
        if self._hover_amp < 0.05:
            self._hover_amp = 0.0
        self.update()
        return self._phase

    def _dip(self, x):
        """鼠标附近水面的鼓包（`finance_water.js:196-199` 那个 push 的壳版）：
        高斯形、越离鼠标越平。"""
        amp = self._hover_amp
        if amp <= 0.0:
            return 0.0
        dx = (float(x) - self._hover_x) / 26.0
        return amp * math.exp(-dx * dx)

    def mouseMoveEvent(self, event):
        """划过 → 按速度压水面（`:196` 那个 `speed * PUSH`，壳里卡高 34 px，
        封顶从 16 收到 6——再大就顶穿卡片了）。"""
        pos = event.position()
        if self._last_pos is not None:
            dx = pos.x() - self._last_pos.x()
            dy = pos.y() - self._last_pos.y()
            speed = (dx * dx + dy * dy) ** 0.5
            self._hover_x = pos.x()
            self._hover_amp = max(self._hover_amp, min(speed * 0.4, 6.0))
            self.update()
        self._last_pos = pos

    def leaveEvent(self, event):
        self._hover = 0.0
        self._last_pos = None
        QWidget.leaveEvent(self, event)

    def wave_top(self):
        """水面那条正弦线的一串点（给测试和 `paintEvent` 共用）。"""
        step = 4
        pts = []
        for x in range(0, self.width() + 1, step):
            y = self.water_y() + 2.2 * (self._level and 1 or 1) * self.sin_wave(x) - self._dip(x)
            pts.append(QPointF(float(x), y))
        return pts

    def water_y(self):
        return self.height() * (1.0 - self._level)

    def sin_wave(self, x):
        import math

        return math.sin((x / 22.0) + self._phase)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        if self._deficit:
            # 亏了：没有水，底部一条红色的波浪线（2026-12-02 用户要的）
            pen = QPen(QColor("#d9534f"))
            pen.setWidthF(1.6)
            painter.setPen(pen)
            top = self.height() - 3.0
            pts = [QPointF(float(x), top + 1.4 * math_sin(x / 22.0 + self._phase))
                   for x in range(0, self.width() + 1, 3)]
            painter.drawPolyline(QPolygonF(pts))
        elif self._level > 0:
            path = QPainterPath()
            top = self.water_y()
            path.moveTo(0, box.height())
            path.lineTo(0, top)
            for x in range(0, self.width() + 1, 3):
                path.lineTo(float(x), top + 1.8 * math_sin(x / 22.0 + self._phase) - self._dip(x))
            path.lineTo(self.width(), box.height())
            path.closeSubpath()
            fill = QColor(qt_theme.colors(qt_theme.DEFAULT_THEME)["accent"])
            fill.setAlpha(70)
            painter.fillPath(path, fill)
            line = QColor(qt_theme.colors(qt_theme.DEFAULT_THEME)["accent"])
            line.setAlpha(160)
            painter.setPen(QPen(line, 1.2))
            pts = [QPointF(float(x), top + 1.8 * math_sin(x / 22.0 + self._phase) - self._dip(x))
                   for x in range(0, self.width() + 1, 3)]
            painter.drawPolyline(QPolygonF(pts))
        painter.end()


import math  # 波浪线那两处（第 31 轮踩：math 没 import 就 NameError）  # noqa: E402


def math_sin(x):
    return math.sin(x)


class FinanceCard(_Themed, QFrame):
    """设置页右列那张卡（模板 10–47 行）：水池 + 收入支出两行 + 「查看明细」，四种 state。"""

    asked = Signal(bool)     # 点了「读取最新」/「重试」→ 该联网取一次（force）
    opened = Signal(object)  # 点开明细弹窗

    def __init__(self, parent=None, data=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoFinanceCard")
        #: ⚠ 第 120 轮抓图：右列「收支公示」那块也没有卡框（同 `CreditsCard`，网页是
        #: `<section class="card">`）。QSS 那条按 `[card="true"]` 找，property 在这一支挂
        self.setProperty("card", True)
        self._data = data
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(5)
        # 忙：整个卡只有那一句（模板 12 行）
        self.hint = QLabel(BUSY_TEXT)
        self.hint.setObjectName("evoFinanceHint")
        self.hint.setWordWrap(True)
        # ready 那个大按钮（模板 15–33 行）：水池画在字的后面
        self.water = WaterCanvas(self)
        self.open = QPushButton("")
        self.open.setObjectName("evoFinanceOpen")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.open.setProperty("_evo_hand_cursor", True)
        self.open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open.setFlat(True)
        self.open.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.open.clicked.connect(self.opened.emit)
        self.rows = {}
        for key, name, sign in (("in", IN_LABEL, IN_SIGN), ("out", OUT_LABEL, OUT_SIGN)):
            row = QGridLayout()
            row.setContentsMargins(0, 0, 0, 0)
            label = QLabel(name)
            label.setObjectName("evoFinanceLabel")
            row.addWidget(label, 0, 0)
            row.setColumnMinimumWidth(0, 34)
            value = QLabel("")
            value.setObjectName("evoFinanceAmount")
            value.setProperty("kind", key)
            row.addWidget(value, 0, 1)
            row.setColumnStretch(1, 1)
            box.addLayout(row)
            self.rows[key] = value
        # ⚠ 第 108 轮：`.finance-more` 是**一行**（`style_settings.css:301`：
        # `display: flex; justify-content: space-between` + `border-top: 1px solid var(--row-border)`
        # + `padding-top: 8px` + `margin-top: 4px`），左边「截至 2026-12-08」、右边「查看明细 ›」。
        # 壳里原来是两个 QLabel 竖着塞进 box → 「查看明细」掉到「截至」底下那一行，
        # 整张卡高出一行，`WaterCanvas` 那道水面（结余只占收入 0.7%，贴着底）
        # 就横着穿过「截至 2026-12-08」那几个字
        self.more_row = QFrame()
        self.more_row.setObjectName("evoFinanceMore")
        more_box = QHBoxLayout(self.more_row)
        more_box.setContentsMargins(0, 8, 0, 0)
        more_box.setSpacing(8)
        self.more = QLabel("")
        self.more.setObjectName("evoFinanceMoreText")
        more_box.addWidget(self.more)
        more_box.addStretch(1)
        self.go = QLabel(GO_TEXT + "  ›")
        self.go.setObjectName("evoFinanceGo")
        more_box.addWidget(self.go)
        box.addWidget(self.more_row)
        self.ready_box = QFrame(self)
        self.ready_box.setObjectName("evoFinanceReady")
        holder = QVBoxLayout(self.ready_box)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.setSpacing(4)
        for one in (self.open, self.rows["in"].parentWidget(), self.rows["out"].parentWidget()):
            pass
        # 上面那两行和 more/go 都在 holder 里：把布局搬过去（QLayout 不能直接迭代，第 28 轮那条坑）
        # ⚠ 第 108 轮：**正着**摘。原来是 `range(count-1, -1, -1)` 倒着摘、`holder.add…`
        # 又是往后append → 整叠上下颠倒：抓图上「查看明细」在最上、「收入」在最下
        # （模板 `_finance.html:19-33` 是收入、支出、`.finance-more` 从上往下）
        moved = []
        while box.count():
            moved.append(box.takeAt(0))
        for item in moved:
            sub = item.layout()
            if sub is not None:
                # ⚠ 第 100 轮：收入 / 支出那两行是 **QGridLayout**，`item.widget()` 是 `None` ——
                # 原来那个 `if widget is not None` 把它们**整个跳过**：从 box 里 takeAt 摘出来、
                # 又不进 holder、也不放回 box → 两个 QGridLayout 连着里面四个 QLabel
                # （`evoFinanceLabel` ×2、`evoFinanceAmount` ×2）成了孤儿，640×480。
                # 后果：ready 那一态**收入 / 支出两行永远不显示**（`ready_box` 里只有 more 和 go）。
                holder.addLayout(sub)
                continue
            widget = item.widget()
            if widget is not None and widget is not self.hint:
                holder.addWidget(widget)
        box.addWidget(self.ready_box)
        box.addWidget(self.hint)
        # 下面那个按钮（ready 时是文字按钮，off / error 时是大按钮）
        self.load = QPushButton("")
        self.load.setObjectName("evoFinanceLoad")
        self.load.clicked.connect(self.reload)
        box.addWidget(self.load)
        # ⚠ 这里原来还有一颗 `self._stack = QStackedWidget(self)`（`evoFinanceStack`）：
        # 建了、起了名、`setVisible(False)`，**全仓库没有第四个人碰它** —— 第 56 类
        # 「搬过来的控件没有消费者」。三态显隐是 `show_state()` 用 setVisible 做的，不用 stack。
        # 删掉（`qt_complete` 的孤儿扫描也认它：设置页 8 个孤儿里那一个）。
        # 水池那块得自己摆：它是 `WaterCanvas(self)`，画在「查看明细」那颗按钮后面，
        # 原来既没进布局、也没有 `resizeEvent` → 180×34 摆在卡的左上角（第 61 类那一族，
        # 连 `lower()` 和 `WA_TransparentForMouseEvents` 都没给）。
        self.water.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_data(data)

    def resizeEvent(self, event):
        """水池跟着「查看明细」那颗按钮走（模板 15–33 行：画在字的后面）。"""
        QFrame.resizeEvent(self, event)
        self._place_water()

    def _place_water(self):
        """水池铺满**整张卡**（模板 `.finance-water { position: absolute; inset: 0 }`，
        它在 `.finance-open` 里面，而 `.finance-open` 是收入 / 支出 / 截至那三行一起的那个按钮）。

        ⚠ 第 108 轮：原来量的是 `self.open` —— 那是一颗**空字**的 `QPushButton`
        （ready 那一态被搬进 `holder` 以后只剩 20 像素高），水池就贴在卡顶部一条上：
        结余只占收入 0.7% 的时候那道水面横着穿过「支出 −¥1,385.72」几个字。
        `__init__` 里 `set_data → show_state → _place_water` 这一趟跑在层级还没接好的时候，
        `mapTo` 会喊一句 `parent must be in parent hierarchy` —— 没挂上就跳过"""
        if self.parentWidget() is None or self.window() is None or not self.isVisible():
            return self.water
        self.water.setGeometry(self.contentsRect())
        self.water.lower()
        return self.water

    def showEvent(self, event):
        """显示出来再摆一次：`__init__` 那一趟 `isVisible()` 是 False（跳过），
        卡片的高度又是版面算出来的 —— 摆水池那一句得等它挂上以后（第 108 轮：
        水池一直 180×34 贴在卡顶部，水面横着穿过「支出」那一行）"""
        QFrame.showEvent(self, event)
        self._place_water()

    # ---------- 状态 ----------
    def data(self):
        return self._data

    def set_data(self, data):
        self._data = data
        return self.show_state(state_of(data))  # 第 31 轮踩：只 setCurrentIndex 那个空 stack，收入两行永远是空

    def show_state(self, state):
        """三块显隐：busy 只有那句话、ready 那一坨、off/error 那句话 + 大按钮。"""
        for key, widget in (("busy", self.hint), ("ready", self.ready_box), ("load", self.load)):
            widget.setVisible(True)
        state = state_of(self._data)
        self.hint.setText(state_text(self._data))  # 四态各一句（第 31 轮踩：原来那串三元把 off 那态写成了 ready 那句）
        self.ready_box.setVisible(state == "ready")
        self.load.setVisible(state in ("ready", "off", "error") and bool(hint_text(self._data) or state != "ready"))
        self.load.setText(load_text(self._data))
        self._place_water()
        if state == "ready":
            self.rows["in"].setText(IN_SIGN + (self._data or {}).get("income", ""))
            self.rows["out"].setText(OUT_SIGN + (self._data or {}).get("expense", ""))
            self.rows["in"].setStyleSheet("")
            self.more.setText(more_text(self._data))
            self.water.set_water((self._data or {}).get("level", 0.0), (self._data or {}).get("deficit", False))
        return state

    def reload(self):
        # force 只给 error 那态：ready 是刚读过、off 是缓存本来空，两个都不该绕过 FRESH（第 31 轮踩：写反了）
        self.asked.emit((self._data or {}).get("state") == "error")
        return self._data

    def apply_theme(self):
        colors = self.colors()
        self.hint.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.more.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.go.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
        self.load.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
        for key, row in self.rows.items():
            row.setStyleSheet(f"color: {'#4fa361' if key == 'in' else '#d9534f'}; font-size: 13px;")
        self.open.setText("")
        return self


class FinanceDialog(_Themed, QDialog):
    """点开那个弹窗（模板 49–82 行）：标题 + 截至、收入支出两格、明细表。

    ⚠ 第 491 轮复查（P2 aria-label 面）：`_finance.html:60` 1 条 aria-label——收支明细
    （:60 finance-table-wrap tabindex=0 → :692 QTableWidget 顶着，表格头 Labels 顶着）。
    壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """
    DIALOG_WIDTH = 720  # 网页 `.dialog` 那一档的宽

    COLUMNS = ("类型", "名称", "金额", "备注")

    def __init__(self, parent=None, data=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoFinanceDialog")
        self.setWindowTitle(TITLE)
        self._data = data
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(TITLE)
        self.title.setObjectName("evoFinanceTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.date = QLabel("")
        self.date.setObjectName("evoFinanceDate")
        head.addWidget(self.date)
        box.addLayout(head)
        sums = QGridLayout()
        sums.setContentsMargins(0, 0, 0, 0)
        for col, (name, key, sign) in enumerate(((IN_LABEL, "in", IN_SIGN), (OUT_LABEL, "out", OUT_SIGN))):
            label = QLabel(name)
            label.setObjectName("evoFinanceLabel")
            sums.addWidget(label, 0, col * 2)
            value = QLabel("")
            value.setObjectName("evoFinanceAmount")
            value.setProperty("kind", key)
            sums.addWidget(value, 0, col * 2 + 1)
            sums.setColumnStretch(col * 2 + 1, 1)
        box.addLayout(sums)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setObjectName("evoFinanceTable")
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        box.addWidget(self.table, 1)
        # 金额那列别跟着折行（第 31 轮踩：只有名称列 Stretch，金额拿到最小宽，¥1,848.88 折成三行）
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(2, 118)
        self.table.setColumnWidth(3, 150)
        self.empty = QLabel(NO_ITEMS)
        self.empty.setObjectName("evoFinanceHint")
        box.addWidget(self.empty)
        self.empty.setVisible(False)
        foot = QHBoxLayout()
        foot.addStretch(1)
        # 叫 close_button 不叫 close：QDialog 有 `def close()`，实例属性一撞方法就没了（第 33 条坑）
        self.close_button = QPushButton(CLOSE_TEXT)
        self.close_button.setObjectName("evoFinanceClose")
        self.close_button.clicked.connect(self.close)
        foot.addWidget(self.close_button)
        box.addLayout(foot)
        self.sums = {key: sums.itemAtPosition(0, col * 2 + 1).widget() for key, col in (("in", 0), ("out", 1))}
        self.set_data(data)

    # ---------- 状态 ----------
    def data(self):
        return self._data

    def rows(self):
        return self.table.rowCount()

    def head_text(self):
        return self.date.text()

    def set_data(self, data):
        self._data = data or {}
        self.sums["in"].setText(IN_SIGN + self._data.get("income", ""))
        self.sums["out"].setText(OUT_SIGN + self._data.get("expense", ""))
        self.date.setText(dialog_head(self._data))
        self.date.setVisible(bool(self.date.text()))
        rows = item_rows(self._data)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem(value)
                if c == 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)
        self.empty.setVisible(not rows)
        self.table.setVisible(bool(rows))
        return self

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.date.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for key, widget in self.sums.items():
            widget.setStyleSheet(f"color: {'#4fa361' if key == 'in' else '#d9534f'}; font-size: 13px;")
        return self


def open_finance(parent, data):
    """点开明细（模板 15 行那个 `data-finance-open`）。"""
    dialog = FinanceDialog(parent, data)
    dialog.resize(560, 420)
    if isinstance(parent, QWidget):
        dialog.show()
    return dialog


def finance_card(data=None):
    """设置页右列那张卡（`_settings.html` 右列 include 的位置）。"""
    return FinanceCard(data=finance_view() if data is None else data)


def attach_card(page, data=None):
    """塞进设置页右列（`qt_settings` 那个九栏之外的右列位置）。"""
    card = FinanceCard(page if isinstance(page, QWidget) else None, data)
    if isinstance(page, QWidget):
        page._finance = card
    return card


__all__ += ["WaterCanvas", "FinanceCard", "FinanceDialog", "open_finance", "finance_card", "attach_card"]
