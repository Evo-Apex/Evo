# -*- coding: utf-8 -*-
"""Evo 窗口的「消息」页（`messages.html` 87 行 + `panel_messages.py` 那 61 行的视图逻辑，第 35 轮）。

消息中心，2026-12-05 用户定的；记录在 `messages.py`。开发者公告、关注的主播开播、新版本提示、对局中内存或
显存快用完了都在这里，**保留 30 天**；打开这一页就算读过（没读的照样标「新」）。

- `GET  /messages?kind=notice|live|update|pc`：最近 30 天的消息，新的在前；按种类筛
- `POST /messages/clear`：清空（要口令，页面上先确认「N 条消息都会删掉，不能恢复」）
- `GET  /messages/unread`：`{"unread": 没读的条数}`（只是一个数，不要口令；侧边栏铃铛每 30 秒问一次）

可以点的地址：Evo 里的页面（`/settings` 等）在窗口里打开；公告的链接是开发者写的网址，在浏览器里打开
（`external` 那个判断，按钮上多一个 `↗`）。`link` 既不是网址又不以 `/` 开头 → 丢掉（只认这两种）。
"""

# ---------- 一、那几个数 ----------
KEEP_DAYS = 30
MAX_ROWS = 500
LIST_LIMIT = 200
KINDS = {"notice": "公告", "live": "开播", "update": "新版本", "pc": "电脑"}
KIND_ORDER = ("notice", "live", "update", "pc")
LINK_TEXT = {"live": "去电竞页", "update": "去更新", "notice": "详情", "pc": "去录像设置"}
LINK_FALLBACK = "去看看"
ARROW = "↗"


# ---------- 二、时间 ----------
def day_text(at, now):
    """`when_text()` 那个前缀：今天 / 昨天 / 12月3日。"""
    import datetime

    got = datetime.datetime.fromtimestamp(float(at or 0))
    today = datetime.datetime.fromtimestamp(float(now or 0)).date()
    days = (today - got.date()).days
    return {0: "今天", 1: "昨天"}.get(days, f"{got.month}月{got.day}日")


def when_text(at, now=None):
    """`panel_messages.when_text()`：今天 21:03 / 昨天 21:03 / 12月3日 21:03。"""
    import datetime
    import time

    got = datetime.datetime.fromtimestamp(float(at or 0))
    return f"{day_text(at, now if now is not None else time.time())} {got:%H:%M}"


# ---------- 三、link ----------
def is_external(link):
    """模板 34 行那个判断：`http://` / `https://` 开头。"""
    return str(link or "").startswith(("https://", "http://"))


def clean_link(link):
    """`_view()` 那个：既不是网址又不以 `/` 开头 → 丢掉（只认 Evo 里的地址和网址）。"""
    got = link or None
    if not got:
        return None
    if is_external(got):
        return got
    return got if str(got).startswith("/") else None


def link_text_of(kind):
    return LINK_TEXT.get(kind, LINK_FALLBACK)


def link_label(one, external=False):
    """模板 49 / 51 行：外部的多一个 `↗`。"""
    got = (one or {}).get("link_text") or LINK_FALLBACK
    return f"{got} {ARROW}" if external else got


# ---------- 四、view ----------
def row_view(one, now=None):
    """`panel_messages._view()`。"""
    got = dict(one or {})
    link = clean_link(got.get("link"))
    return {**got, "when": when_text(got.get("at"), now), "link": link,
            "external": is_external(link), "kind_label": KINDS.get(got.get("kind"), str(got.get("kind") or "")),
            "link_text": link_text_of(got.get("kind"))}


def rows_view(rows, now=None):
    return [row_view(one, now) for one in (rows or [])]


def kind_label(kind):
    return KINDS.get(kind, "")


def kinds_items():
    """模板 26 行那个 `for key, label in kinds.items()`。"""
    return [(key, KINDS[key]) for key in KIND_ORDER if key in KINDS]


def allowed(kind):
    """`page()` 那个：不在 KINDS 里的当没筛。"""
    return kind if kind in KINDS else None


def counts_of(rows):
    """`page()` 里那个 `counts`（四个种类各几条）。

    ⚠ 第 121 轮以前 docstring 写着「模板没用」—— `messages.html:25`/`:27` 那两个
    `<span class="num msg-tab-n">` **就在用**（全部后面写 total、四个种类各写自己那个数），
    壳里 `set_tab_counts()` 现在拿它填五个标签。铃铛那个数是另一条路（`/messages/unread`）。"""
    return {key: sum(1 for one in (rows or []) if one.get("kind") == key) for key in KIND_ORDER}


def empty_text(kind=None):
    """模板 60 行：'还没有公告的消息' / '还没有消息'。"""
    got = allowed(kind)
    return f"还没有{KINDS[got]}的消息" if got else "还没有消息"


def total_text(count):
    """模板 69 行。"""
    return f"{int(count or 0)} 条消息都会删掉，不能恢复"


def item_new(one):
    """模板 34 行那个 `is-new`。"""
    return not bool((one or {}).get("read"))


def item_has_body(one):
    return bool((one or {}).get("body"))


def item_has_link(one):
    return bool(clean_link((one or {}).get("link")))


def unread_ids(rows):
    """`page()` 第 49 行那个 `mark_read`：这一页上没读的。"""
    return [one.get("id") for one in (rows or []) if not one.get("read")]


def icon_name(kind):
    """模板 35 行那个 `msg-icon-{{ kind }}`。"""
    return f"msg-icon-{kind or ''}"


def icon_paths(kind):
    """模板 7–12 行那张 `kind_icons`：四个 SVG 的 path 段。Qt 那边用 QPainter 画（第 15 条坑）。"""
    return {"notice": 4, "live": 2, "update": 3, "pc": 2}.get(kind, 0)


def head_text(total):
    """标题右边那个「清空」按钮：有消息才显（模板 19 行）。"""
    return {"total": int(total or 0), "clear": bool(total)}


# ---------- 五、清空确认框 ----------
CLEAR_TITLE = "清空全部消息？"
ALL_TAB = "全部"
CLEAR_BUTTON = "清空"
CLEAR_CANCEL = "再想想"


def clear_texts(count):
    return {"title": CLEAR_TITLE, "desc": total_text(count), "button": CLEAR_BUTTON, "cancel": CLEAR_CANCEL}


def page_data(rows=None, kind=None, total=None):
    """`page()` 那一整包：rows / kind / kinds / counts / total / unread / empty。"""
    got = allowed(kind)
    items = rows_view(rows)
    everything = rows or []
    return {"rows": items, "kind": got, "kinds": dict(KINDS), "counts": counts_of(everything),
            "total": int(total if total is not None else len(everything)),
            "unread": sum(1 for one in items if not one.get("read")), "new_ids": unread_ids(items),
            "empty": empty_text(got)}


# ---------- 六、真取 ----------
def live_rows(limit=LIST_LIMIT, kind=None, path=None):
    try:
        import messages

        return messages.recent(limit, kind, path)
    except Exception:  # noqa: BLE001
        return []


def live_unread(path=None):
    try:
        import messages

        return int(messages.unread(path) or 0)
    except Exception:  # noqa: BLE001
        return 0


def live_mark(ids, path=None):
    try:
        import messages

        return messages.mark_read(ids, path)
    except Exception:  # noqa: BLE001
        return False


def live_clear(path=None):
    """`/messages/clear`。"""
    try:
        import messages

        return messages.clear(path)
    except Exception:  # noqa: BLE001
        return False


def live_count(kind=None, path=None):
    return len(live_rows(MAX_ROWS, kind, path))


def live_page(kind=None, path=None):
    """`/messages` 那一整趟：取 → 过 view → 标读过 → 打包。"""
    got = allowed(kind)
    items = live_rows(LIST_LIMIT, got, path)
    everything = live_rows(MAX_ROWS, None, path)
    total = len(everything)
    data = page_data(items, got, total)
    live_mark(data["new_ids"], path)  # 打开就算读过；侧边栏的数在这之后才算
    return data


__all__ = ["KEEP_DAYS", "MAX_ROWS", "LIST_LIMIT", "KINDS", "KIND_ORDER", "LINK_TEXT", "LINK_FALLBACK", "ARROW",
           "day_text", "when_text", "is_external", "clean_link", "link_text_of", "link_label", "row_view",
           "rows_view", "kind_label", "kinds_items", "allowed", "counts_of", "empty_text", "total_text", "item_new",
           "item_has_body", "item_has_link", "unread_ids", "icon_name", "icon_paths", "head_text", "CLEAR_TITLE",
           "CLEAR_BUTTON", "CLEAR_CANCEL", "clear_texts", "page_data", "live_rows", "live_unread", "live_mark",
           "live_clear", "live_count", "live_page"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QRectF, Qt, Signal
#: `QPainterPath` 第 121 轮加的（`_bell()` 那个铃铛要画路径）；
#: `QSizePolicy` / `qt_theme` 那两条是 ruff 报的 F401 —— 全文件没用过（同一个文件里
#: `QUrl` 那个是**漏 import**，见下面 `open_messages` 那条）
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from qt_feedback import _Themed

ICON_SIZE = 20
ICON_BOX = 34


def _icon_pen(color):
    """模板那些 `<svg stroke-width="2">`：2 px、圆头圆角、`currentColor`。"""
    pen = QPen(color if isinstance(color, QColor) else QColor(str(color or "")))
    pen.setWidthF(2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


class MessageIcon(QWidget):
    """模板 7–12 行那张 `kind_icons` 的 QPainter 版（第 15 条坑：`○` `☆` 那些字形画不好）。

    四个：`notice` 喇叭（梯形 + 那个小圆）、`live` 显示器 + 播放三角、`bell` 铃铛、
    `pc` 两个方框。`currentColor` 那个是 `set_color()` 存的（主题换了刷新一遍）。

    ⚠ 第 441 轮复查：`messages.html:35` 1 处 aria-hidden="true"——msg-icon span 整格
    （里面那个 20px svg，旁边就是消息标题 QLabel）。壳里那批就是本类 painter 画的
    QWidget（没有 accessibleName）——读屏念标题那行字，图标天然不念（等价）。
    ⚠ `messages.html:59` 空态那个 28px 铃铛 svg 同格 aria-hidden——壳里空态那支
    也是 MessageIcon（kind="bell"）顶着，同理不念。
    """

    def __init__(self, parent=None, kind="notice"):
        super().__init__(parent)
        self.setObjectName("evoMsgIcon")
        self.setFixedSize(ICON_BOX, ICON_BOX)
        #: ⚠ 这一句和下面那个 `set_kind()` 是**两份**（第 121 轮踩过：只改了 `set_kind`，
        #: 空态那个铃铛还是画成喇叭 —— 构造走的是这一句）
        self._kind = kind if (kind in KINDS or kind == "bell") else "notice"
        self._color = QColor(207, 212, 220)

    def kind(self):
        return self._kind

    def color(self):
        return self._color

    def set_color(self, color):
        self._color = color if isinstance(color, QColor) else QColor(str(color or ""))
        self.update()
        return self._color

    #: `_side.html:5` 那个铃铛 / `messages.html:59` 空态那张卡那个（同一个 svg）。
    #: ⚠ 它不在 `KINDS` 那张表里（四种消息各一个图标），是空态那一张专用的
    BELL = "bell"
    BELL_PATHS = ("M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z", "M10 20.5a2 2 0 0 0 4 0")

    def set_kind(self, kind):
        #: 空态那个走 `"bell"`（第 121 轮以前这里只认 KINDS 那四个 → 空态画的是喇叭）
        self._kind = kind if (kind in KINDS or kind == self.BELL) else "notice"
        self.update()
        return self._kind

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(_icon_pen(self._color))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        kind = self._kind
        if kind == "notice":
            self._notice(painter)
        elif kind == "live":
            self._live(painter)
        elif kind == "update":
            self._update(painter)
        elif kind == self.BELL:
            self._bell(painter)
        else:
            self._pc(painter)

    def _bell(self, painter):
        """`_side.html:5` / `messages.html:59` 那个铃铛：钟体一段弧 + 下面那条舌。

        ```svg
        <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z"></path>
        <path d="M10 20.5a2 2 0 0 0 4 0"></path>
        ```

        坐标和 `Avatar` 那个空头像同一套（24 的 viewBox → `ICON_BOX / 24` 缩放）。"""
        s = ICON_BOX / 24.0
        body = QPainterPath()
        body.moveTo(6 * s, 16 * s)
        body.lineTo(6 * s, 11 * s)
        #: `a6 6 0 0 1 12 0`：从 (6,11) 往上拱到 (18,11) 的那半圈 —— 外接框 (6,5,12,12)
        body.arcTo(QRectF(6 * s, 5 * s, 12 * s, 12 * s), 0.0, -180.0)
        body.lineTo(18 * s, 16 * s)
        body.lineTo(19.5 * s, 18 * s)
        body.lineTo(4.5 * s, 18 * s)
        body.closeSubpath()
        painter.drawPath(body)
        clapper = QPainterPath()
        clapper.moveTo(10 * s, 20.5 * s)
        #: `a2 2 0 0 0 4 0`：(10,20.5) → (14,20.5) 往下拱的那半圈，外接框 (10,18.5,4,4)
        clapper.arcTo(QRectF(10 * s, 18.5 * s, 4 * s, 4 * s), 180.0, -180.0)
        painter.drawPath(clapper)
        painter.end()

    def _notice(self, painter):
        """`M3 11 L21 6 V18 L3 14 Z` + 那个小圆。"""
        poly = [(3, 11), (21, 6), (21, 18), (3, 14)]
        painter.drawPolygon(polygon(poly))
        painter.drawEllipse(QRectF(4.4, 13.8, 6.0, 6.0))

    def _live(self, painter):
        """`rect 3 6 18 12 rx2` + 那个播放三角。"""
        painter.drawRoundedRect(QRectF(3, 6, 18, 12), 2.0, 2.0)
        painter.drawPolygon(polygon([(10.5, 9.5), (14.5, 12), (10.5, 14.5)]))

    def _update(self, painter):
        """`M12 4v11` + 那个箭头 + `M5 19.5h14`。"""
        painter.drawLine(12, 4, 12, 15)
        painter.drawPolyline(polygon([(7.5, 10.5), (12, 15), (16.5, 10.5)]))
        painter.drawLine(5, 19.5, 19, 19.5)

    def _pc(self, painter):
        """两个方框：外 `5 5 14 14 rx2`、内 `9 9 6 6 rx1`。"""
        painter.drawRoundedRect(QRectF(5, 5, 14, 14), 2.0, 2.0)
        painter.drawRoundedRect(QRectF(9, 9, 6, 6), 1.0, 1.0)


def polygon(points):
    """24×24 那套 viewBox 坐标 → `QPolygonF`。"""
    from PySide6.QtGui import QPolygonF
    from PySide6.QtCore import QPointF

    scale = ICON_BOX / 24.0
    out = QPolygonF()
    for x, y in points:
        out.append(QPointF(x * scale, y * scale))
    return out


class MessageItem(_Themed, QFrame):
    """模板 34–54 行那一条：图标 + 种类 + 「新」+ 标题 + 时间 + 正文 + 右边那个按钮。"""

    clicked = Signal(object)

    def __init__(self, parent=None, one=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoMsgItem")
        # ⚠ 第 113 轮：`style_messages.css:13` 那个 `.msg-item` 只写 padding / gap，
        # 底色和边框是 `<li class="card msg-item">` 从 `.card` 拿的（`:36` `li.card.msg-item`）。
        # 壳里这个 objectName 在 QSS 里没有对应规则、`card` 属性也没设 → QSS 那条通用的
        # `QWidget { background: $bg }` 落到它上面，四条消息各一块页面底色、没有边框、
        # 整页看着是散的（抓图上「消息」下面四条光秃秃）
        self.setProperty("card", True)
        got = row_view(one)
        self._one = got
        box = QHBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)   # `.msg-item { padding: 14px 18px }`
        box.setSpacing(14)                        # `.msg-item { gap: 14px }`
        self.icon = MessageIcon(self, got.get("kind"))
        box.addWidget(self.icon, 0)
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.kind_label = QLabel(got.get("kind_label") or "")
        self.kind_label.setObjectName("evoMsgKind")
        top.addWidget(self.kind_label)
        self.new_tag = QLabel("新")
        self.new_tag.setObjectName("evoMsgNew")
        top.addWidget(self.new_tag)
        self.title = QLabel(got.get("title") or "")
        self.title.setObjectName("evoMsgTitle")
        self.title.setMinimumWidth(0)
        top.addWidget(self.title, 1)
        self.time = QLabel(got.get("when") or "")
        self.time.setObjectName("evoMsgTime")
        top.addWidget(self.time)
        main.addLayout(top)
        self.body = QLabel(got.get("body") or "")
        self.body.setObjectName("evoMsgBody")
        self.body.setWordWrap(True)
        main.addWidget(self.body)
        holder = QWidget(self)
        holder.setLayout(main)
        box.addWidget(holder, 1)
        self.go = QPushButton(link_label(got, got.get("external")))
        self.go.setObjectName("evoMsgGo")
        self.go.clicked.connect(lambda: self.clicked.emit(self._one))
        box.addWidget(self.go, 0)
        self.set_one(got)

    def one(self):
        return self._one

    def is_new(self):
        return self.new_tag.isVisible()

    def set_one(self, one=None):
        if one is not None:
            self._one = row_view(one)
            got = self._one
            self.icon.set_kind(got.get("kind"))
            self.kind_label.setText(got.get("kind_label") or "")
            self.title.setText(got.get("title") or "")
            self.time.setText(got.get("when") or "")
            body = got.get("body") or ""
            self.body.setText(body)
            self.body.setVisible(bool(body))
            self.go.setText(link_label(got, got.get("external")))
            self.go.setVisible(bool(got.get("link")))
            self.new_tag.setVisible(item_new(got))
        self.setProperty("new", item_new(self._one))
        return self._one

    def apply_theme(self):
        colors = self.colors()
        self.kind_label.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        self.time.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.body.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.icon.set_color(colors["text"])
        return self


class ClearDialog(_Themed, QDialog):
    """模板 65–75 行那个确认框。"""
    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽

    confirmed = Signal()

    def __init__(self, parent=None, count=0):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoMsgClearDialog")
        self.setWindowTitle(CLEAR_TITLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        self.title = QLabel(CLEAR_TITLE)
        self.title.setObjectName("evoMsgClearTitle")
        box.addWidget(self.title)
        self.desc = QLabel(total_text(count))
        self.desc.setObjectName("evoMsgClearDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = QPushButton(CLEAR_CANCEL)
        self.cancel_button.setObjectName("evoMsgClearCancel")
        self.cancel_button.clicked.connect(self.close)
        row.addWidget(self.cancel_button)
        self.ok_button = QPushButton(CLEAR_BUTTON)
        self.ok_button.setObjectName("evoMsgClearOk")
        self.ok_button.clicked.connect(self.confirm)
        row.addWidget(self.ok_button)
        box.addLayout(row)

    def set_count(self, count):
        self.desc.setText(total_text(count))
        return self.desc.text()

    def confirm(self):
        self.confirmed.emit()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


class MessagesPage(_Themed, QScrollArea):
    """整页：`msg-head`（标题 + 清空）+ `msg-tabs`（全部 + 四个）+ 列表 / 空态。

    ⚠ 第 406 轮复查：`messages.html:35-59` 2 处 aria-hidden="true"——msg-icon 消息图标
    （:35 每条消息左边那颗 msg-icon-{{ kind }}）+ svg 28（:59 空态那张卡那个铃铛/喇叭）。
    壳里那批是 MessageIcon QWidget 手搓图标（:259）+ 空态手搓字形——图没 accessibleName
    读屏天然不念（aria-hidden 等价，这条是复查）。
    读屏天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 466 轮复查（P2 aria-label 面）：`messages.html` 2 条 aria-label 壳侧对账——
    看哪种消息（:24 → :603 tab_host.setAccessibleName）· 消息，新的在前（:32 → 列表
    顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    asked_clear = Signal()
    picked_kind = Signal(object)
    opened_link = Signal(object)

    def __init__(self, parent=None, rows=None, kind=None, total=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoMessagesPage")
        self.setWidgetResizable(True)
        self._kind = allowed(kind)
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(8)
        #: 模板 `:15` `<section class="card msg-head">` —— 标题和清空都在那张卡里。
        #: ⚠ 第 121 轮：壳里以前是**光一个 QHBoxLayout**（没有 `QFrame`、也没设 `card` 属性），
        #: 于是 QSS 那条通用的 `QWidget { background: $bg }` 落到页面上，头那一块没有卡框 ——
        #: 第 113 轮给 `MessageItem` 补 `card` 的时候漏了头这一张（抓图上「消息」两字光秃秃）
        head_card = QFrame(host)
        head_card.setObjectName("evoMsgHead")
        head_card.setProperty("card", True)
        hbox = QVBoxLayout(head_card)
        hbox.setContentsMargins(14, 12, 14, 12)
        hbox.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("消息")
        self.title.setObjectName("evoMsgHeadTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.clear_button = QPushButton(CLEAR_BUTTON)
        self.clear_button.setObjectName("evoMsgClearOpen")
        #: ⚠ 第 345 轮：`messages.html:20` msg-clear-open `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出对话框」。壳里 clear_button 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.clear_button.setAccessibleDescription("弹出清空确认对话框")
        self.clear_button.clicked.connect(lambda: self.asked_clear.emit())
        head.addWidget(self.clear_button)
        hbox.addLayout(head)
        box.addWidget(head_card)
        self.head_card = head_card
        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(4)
        self.tabs = {}
        for key, label in [("", "全部")] + kinds_items():
            button = QPushButton(label)
            button.setObjectName("evoMsgTab")
            button.clicked.connect(lambda _c=False, k=key: self.set_kind(k))
            tabs.addWidget(button)
            self.tabs[key] = button
        #: ⚠ 第 200 轮：标签之间方向键循环——web `_notice_center.html:143` 那套
        #: （四方向 + Home/End）；壳里五颗 QPushButton 零键盘。select(tabs[j], true)
        #: 的壳里等价物：set_kind 换内容 + setFocus 挪焦点
        order = list(self.tabs)
        n_tabs = len(order)
        for i, button in enumerate(self.tabs.values()):
            def _tab_keys(evt, i=i, btn=button):  # ⚠ 第 501 轮：button 也要绑——原来晚绑定，全指向最后一个
                if evt.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up):
                    j = (i - 1) % n_tabs
                elif evt.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down):
                    j = (i + 1) % n_tabs
                elif evt.key() == Qt.Key.Key_Home:
                    j = 0
                elif evt.key() == Qt.Key.Key_End:
                    j = n_tabs - 1
                else:
                    QPushButton.keyPressEvent(btn, evt)
                    return
                evt.accept()
                nxt = order[j]
                self.set_kind(nxt or None)
                self.tabs[nxt].setFocus()
            button.keyPressEvent = _tab_keys
        tabs.addStretch(1)
        #: ⚠ 第 205 轮：`messages.html:24` 那个 `<nav aria-label="看哪种消息">`——
        #: QHBoxLayout 没有名字，包一层带读屏名的 QWidget
        tab_host = QWidget()
        tab_host.setAccessibleName("看哪种消息")
        tab_host.setLayout(tabs)
        box.addWidget(tab_host)
        self.list_card = QFrame(host)
        self.list_card.setObjectName("evoMsgList")
        self.rows = []
        box.addWidget(self.list_card, 1)
        self.empty_card = QFrame(host)
        self.empty_card.setObjectName("evoMsgEmpty")
        #: `style_messages.css:27` `.msg-empty { flex-direction: column; align-items: center; gap: 6px;
        #: padding: 40px 24px; text-align: center }` —— 竖排、居中、上下 40 左右 24。
        #: ⚠ 第 122 轮以前是 `12, 20, 12, 20` 且不居中（抓图上「还没有消息」贴着左上角）
        ebox = QVBoxLayout(self.empty_card)
        ebox.setContentsMargins(24, 40, 24, 40)
        ebox.setSpacing(6)
        #: ⚠ 第 121 轮：模板 `:59` 空态那张卡里画的是**铃铛**（和侧边栏那颗同一个 svg），
        #: 壳里以前传 `"notice"` → 空态那个喇叭（第 114 类：有类没人用、用上的画错了）
        #: ⚠ 第 122 轮：模板 `:59` 那个铃铛**是露着的**（markup 里没有 `hidden`），
        #: 壳里这三行建完立刻 `setVisible(False)`、后面再没人打开 → 我第 121 轮把 kind
        #: 从 `notice` 改成 `bell` 其实白改（抓图上空态那张卡只有五个字，一个图标都没有）
        self.empty_icon = MessageIcon(self.empty_card, MessageIcon.BELL)
        self.empty_icon.setFixedSize(28, 28)
        self.empty_icon.setVisible(True)
        ebox.addWidget(self.empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_title = QLabel("")
        self.empty_title.setObjectName("evoMsgEmptyTitle")
        ebox.addWidget(self.empty_title, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty = self.empty_card  # 别名：模板那个 class 就叫 msg-empty（第 38 条坑：建的是 empty_card、用的是 empty）
        self.empty_card.setVisible(False)
        box.addWidget(self.empty_card)
        box.addStretch(1)
        self.set_rows(rows, total=total)

    def kind(self):
        return self._kind

    def count(self):
        return len(self.rows)

    def tab_keys(self):
        return list(self.tabs)

    def empty_title_text(self):
        return self.empty_title.text()

    def set_kind(self, kind=None):
        self._kind = allowed(kind)
        for key, button in self.tabs.items():
            on = (key or None) == self._kind
            button.setProperty("on", on)
            #: ⚠ 第 357 轮复查：`messages.html:25-27` 全部/四个 `aria-current="page"`
            #: ——网页读屏念「当前页」。壳里 tab button 补 accessibleDescription
            #: （current 等价，这条是复查；选中态由 set_kind 切）
            button.setAccessibleDescription("当前页" if on else "")
        self.empty_title.setText(empty_text(self._kind))
        self.picked_kind.emit(self._kind)
        return self._kind

    def set_rows(self, rows=None, total=None):
        got = [row_view(one) for one in (rows or [])]
        self.clear_rows()
        for one in got:
            self.add_item(one)
        count = int(total if total is not None else len(got))
        self._total = count
        self.clear_button.setVisible(bool(count))
        self.set_tab_counts(counts_of(got), total=count)
        self.empty_title.setText(empty_text(self._kind))
        self.empty.setVisible(not got)
        self.empty_card.setVisible(not got)
        self.list_card.setVisible(bool(got))
        return len(self.rows)

    def set_tab_counts(self, counts=None, total=None):
        """`:25`/`:27` 每个标签后面那条数（`<span class="num msg-tab-n">{{ … }}</span>`）。

        ⚠ `counts_of()` 第 39 轮就写好了，docstring 还写着「模板没用」—— 模板 `:25`/`:27`
        **在用**（全部后面写 `total`、四个种类后面各写自己那个数），壳里一直没人调（第 114 类）。
        网页那边是 `<a>` + 一个 `<span>`；壳里一颗按钮放不下两个控件，就写进按钮的字里。"""
        got = dict(counts or {})
        shown = int(total if total is not None else self._total)
        self.tabs[""].setText(ALL_TAB + " " + str(shown))
        for key, button in self.tabs.items():
            if not key:
                continue
            label = KINDS.get(key, key)
            button.setText(f"{label} {int(got.get(key) or 0)}")
        return self

    def clear_rows(self):
        for item in self.rows:
            self.list_card.layout().removeWidget(item)
            item.setParent(None)
            item.deleteLater()
        self.rows = []
        return 0

    def add_item(self, one):
        layout = self.list_card.layout()
        if layout is None:
            layout = QVBoxLayout(self.list_card)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)   # `.msg-list { gap: 8px }`
        item = MessageItem(self.list_card, one)
        item.clicked.connect(lambda data: self.opened_link.emit(data))
        layout.addWidget(item)
        self.rows.append(item)  # 第 39 条坑：add_item 也得塞进 rows，不然 apply_theme 和 count 看不见它
        return item

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        for item in self.rows:
            item.apply_theme()
        #: `style_messages.css:28` `.msg-empty-title { margin: 6px 0 0; color: var(--text); font-weight: 600 }`
        #: —— 是 `$text` 不是 `$muted`，还要 600（壳里以前按 muted 12 像素画的）
        self.empty_title.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        return self


def messages_page(rows=None, kind=None, total=None):
    return MessagesPage(rows=rows, kind=kind, total=total)


def attach_messages(page, rows=None, kind=None, total=None):
    """塞进 `qt_app` 那一栏（`_side.html` 那个铃铛走 `live_unread()`）。"""
    body = MessagesPage(page if isinstance(page, QWidget) else None, rows, kind, total)
    if isinstance(page, QWidget):
        page._messages = body
    return body


def reload_page(page, kind=None):
    """重新取一遍（`/messages` 那一整趟：取 → 过 view → 标读过 → 打包）。
    标读过那一步做在这儿，所以取完顺手把侧边栏铃铛的数也刷一次。

    ⚠ 不能走 `page.set_kind()`：那个会 emit `picked_kind`，而 `open_messages` 正拿这条信号
    接「换 tab 重新取一遍」—— 一来二去无限递归。所以 kind 和 tab 的 `on` 直接摆。
    （`set_rows` 也不收 `kind`，签名是 `set_rows(rows, total)`。）"""
    data = live_page(kind)
    page.set_rows(data["rows"], total=data["total"])
    page._kind = allowed(data["kind"])
    for key, button in page.tabs.items():
        button.setProperty("on", (key or None) == page._kind)
    page.empty_title.setText(empty_text(page._kind))
    page.apply_theme()
    return data


def open_messages(win):
    """侧边栏那个铃铛走的那一下（`_side.html:14-21`）。

    `MessagesPage` 不在 `nav.NAV` 九项里 —— 网页那边铃铛是 header 上的一个 `<a>`，不是导航项。
    所以 `EvoWindow._make_page` 给它留了一个 `messages` 分支（第 14 个模板），铃铛只发信号、
    由窗口切页。三个信号在这儿接：

    - `picked_kind` 换 tab → 重新取一遍（网页是四个 `<a>` 四个网址）
    - `asked_clear` → `ClearDialog` 确认 → `live_clear()`
    - `opened_link` → 有链接就系统浏览器打开，没链接就标读过（网页 `messages.page` 那一趟）

    **第 82 轮才接上**：`MessagesPage` / `MessageItem` / `MessageIcon` 第 39 轮写完，
    全仓库没有一处 `attach_messages`。"""
    page = getattr(win, "_messages_page", None)
    if page is None:
        return None

    # 三条信号只接一次：`_make_page` 每次骨架换真页都会跑一遍，接两遍就取两遍数
    if getattr(page, "_messages_wired", False):
        return page
    page._messages_wired = True

    def pick(kind):
        reload_page(page, kind)
        win.sidebar.set_unread(live_unread())

    def clear():
        dialog = ClearDialog(page)
        dialog.apply_theme()
        done = []

        def go():
            done.append(True)
            live_clear()
            pick(page.kind())
            win.sidebar.set_unread(0)

        dialog.confirmed.connect(go)
        dialog.exec()
        dialog.deleteLater()
        return bool(done)

    def opened(data):
        link = clean_link((data or {}).get("link"))
        if link:
            #: ⚠ 第 121 轮 ruff 报出来的：`QUrl` 这个模块里**从来没 import 过** ——
            #: 玩家点一颗「详情 ↗」就走 `NameError: name 'QUrl' is not defined`
            #: （信号处理里抛的，PySide6 只打一条栈、窗口不炸，所以一直没人发现）
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl(link))
            live_mark([str((data or {}).get("id"))])
            pick(page.kind())
        return link

    page.picked_kind.connect(pick)
    page.asked_clear.connect(clear)
    page.opened_link.connect(opened)
    reload_page(page)
    page.apply_theme()
    return page


__all__ += ["ALL_TAB", "MessageIcon", "MessageItem", "ClearDialog", "MessagesPage", "messages_page",
            "attach_messages", "reload_page", "open_messages"]
