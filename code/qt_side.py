# -*- coding: utf-8 -*-
"""侧边栏那三个小块（`_usage.html` 53 行 + `_pool.html` 41 行 + `_avatar.html` 22 行）。

第 30 轮，阶段 4 收尾。三块都在侧边栏下面（`_side.html` 那 249 行里 include 进来），每一页都有。

**Evo 占用**（2026-11-15 用户要求，11-19 从总览页挪到侧边栏）：一张小卡片，上面「Evo 占用」、下面现在的
CPU 和内存（Evo 全部进程合计）。点了在侧边栏右边**展开一块**（不是弹窗，不挡导航；再点、点外面、Esc 收）：
现在那格写合计 + 托盘/窗口/记录分开，最近 N 局对局中那格写平均 + 内存最高。数字会变的地方用等宽数字并
**留出宽度**，按钮不跟着数字变宽变窄；每 2 秒问一次 `/usage`（最小化时不问），第一次 CPU 要等一秒，先写「—」。
`evo_usage.card()` 一次给全：`{"now": {"cpu", "memory", "parts"}, "recent": {n, cpu, memory, peak} | None}`，
449 行的模块 flask 污染 0。

**帮 Evo 变得更准**（素材池，2026-12-02 用户定样子、12-08 定内容）：Evo 不再自动上传，卡片只剩去
pool.evotracker.cn 的入口（开关、份数、名次、说明框都去掉了，不联网）。展开的浮层和「Evo 占用」一样
（模板 23–40 行那段脚本：点卡片展开、点外面收、Esc 收）→ 壳里 `ExpandCard` 一个基类管两块。

**头像**（2026-12-01 账户系统）：侧边栏账户块、菜单、账户页、换头像弹窗共用一个宏，四种 kind：
`letter` 昵称第一个字（默认）、`legend` 传奇头像（单色图标跟着颜色变）、`rank` 段位徽章（彩色图片）、
`photo` 自己的图片（只在这台电脑上）。颜色写在 `data-avcolor` 上（九种），只对字和传奇头像有用。

**账户那一条 + 演示数据那颗药丸**（第 114 轮末补）：`_side.html:39` 那颗 `pill-warn`
（`{% if is_demo %}` 「演示数据」，`title="当前读取的是 <库名>，不是正式数据库"`）和
`:56-100` 那个 `#acct-menu`（昵称邮箱 / 看哪个游戏账号 —— 每个账号一行 + 「全部游戏账号」/
「账户设置」）。壳里以前只有「头像 + 昵称」一颗，点下去直接开账户对话框：
演示库没有标记、**两个以上游戏账号也切不了**（`accounts_view()` 那个 current 永远是开窗口时算的那一个）。

第 30 轮四个坑见 `docs/面板.md`「Qt 壳里的侧边栏三块」。
"""


# ---------- 一、Evo 占用 ----------
USAGE_TITLE = "Evo 占用"
USAGE_NOW = "现在"
USAGE_RECENT = "最近 {n} 局对局中（平均）"
USAGE_RECENT_NONE = "最近 10 局对局中（平均）"
USAGE_FOOT_NONE = "打完一局以后显示"
DASH = "—"
ROLES = ("tray", "window", "record")
ROLE_LABELS = {"tray": "托盘", "window": "窗口", "record": "记录"}
KEEP = 10


def cpu_text(value):
    """和任务管理器一样一位小数（`evo_usage.cpu_text`：不到 0.05% 写 `0%`，没有写 `—`）。

    已经是字的（`evo_usage.card()` 出来的那些）原样走——第 30 轮踩过：`float("0.9%")` 抛 ValueError。"""
    if value is None:
        return DASH
    if isinstance(value, str):
        return value if value.strip() else DASH
    try:
        got = float(value)
    except (TypeError, ValueError):
        return DASH
    return "0%" if got < 0.05 else f"{got:.1f}%"


def mb_text(value):
    if isinstance(value, str):
        return value if value.strip() else DASH
    try:
        return f"{float(value):.0f} MB"
    except (TypeError, ValueError):  # 第 30 轮：`mb_text("x")` 原来是 ValueError，跟 cpu_text 一样回 —
        return DASH


def parts_text(reading):
    """`now_view()["parts"]`（模板 33 行那行小字）：`托盘 13 MB · 窗口 115 MB · 没在记录`。"""
    if not reading:
        return DASH
    parts = reading.get("parts") or {}
    shown = [f"{ROLE_LABELS[role]} {mb_text(parts.get(role))}" for role in ROLES if parts.get(role) is not None]
    if parts.get("record") is None:
        shown.append("没在记录")
    return " · ".join(shown) or DASH


def now_view(reading):
    """`evo_usage.now_view()` 的壳里版（读不到回三个 `—`）。"""
    if reading is None:
        return {"cpu": DASH, "memory": DASH, "parts": DASH}
    return {"cpu": cpu_text(reading.get("cpu")), "memory": mb_text(reading.get("memory")),
            "parts": reading.get("parts") if isinstance(reading.get("parts"), str) else parts_text(reading)}


def card(db_path=None):
    """`evo_usage.card()`：现在的 + 最近几局的平均。数不了就回一份 `—` 的。"""
    try:
        import evo_usage

        return evo_usage.card(db_path) if db_path else evo_usage.card()
    except Exception as error:  # noqa: BLE001
        return {"now": {"cpu": DASH, "memory": DASH, "parts": DASH}, "recent": None, "error": str(error)}


def recent_label(recent):
    if not recent:
        return USAGE_RECENT_NONE
    return USAGE_RECENT.format(n=recent.get("n", KEEP))


def recent_foot(recent):
    return f"内存最高 {recent['peak']}" if recent and recent.get("peak") else USAGE_FOOT_NONE


def recent_none_text():
    return USAGE_FOOT_NONE


def usage_lines(data):
    """两块展开的内容压成行：`[(label, key, value)]`（模板 27–51 行）。"""
    got = data or {}
    now = got.get("now") or {}
    out = [(USAGE_NOW, "cpu", now.get("cpu") or DASH), (USAGE_NOW, "memory", now.get("memory") or DASH)]
    recent = got.get("recent")
    if recent:
        out += [(recent_label(recent), "cpu", recent.get("cpu") or DASH),
                (recent_label(recent), "memory", recent.get("memory") or DASH)]
    return out


def button_text(data):
    """侧边栏收起时按钮上那两个数（模板 3 行「只剩图标和两个数字」）。

    cpu 可能是数字（`evo_usage.card()` 的 now_view 已经转成字，但壳里自己拼的那份没转）→ 都过一遍。"""
    now = ((data or {}).get("now") or {})
    return cpu_text(now.get("cpu")), mb_text(now.get("memory"))


# ---------- 二、素材池 ----------
POOL_TITLE = "帮 Evo 变得更准"
POOL_TAG = "常驻"
POOL_CTA = "去网站上传 →"
POOL_CTA_SHORT = "上传 →"
POOL_BUTTON = "打开 Evo Pool ↗"
POOL_URL = "https://pool.evotracker.cn/"
POOL_DESC = ("Evo 是一个免费的开源项目，而开源项目离不开社区的支持；Evo 为了最大限度的避免大家的账号被封禁，"
             "采用的是纯识别图像的策略来进行数据的记录，因此，来自不同人的更多素材会对我校准、训练识别带来极大帮助，"
             #: ⚠ 第 119 轮 `_pool.html:16`：模板那句是「恳请喜欢 Evo 的**你积极**参与到这项长期活动中」
             # 壳里少一个「积极」（差一个字，`qt_copy` 按 6 字切点还是报出来了）
             "因此，恳请喜欢 Evo 的你积极参与到这项长期活动中，感谢每一个为 Evo 社区做贡献的人！")


def pool_desc(text=None):
    return text or POOL_DESC


def pool_cta(collapsed=False):
    """模板 10 行那个 `pool-cta-long`：收起时写「上传 →」，展开时写「去网站上传 →」。"""
    return POOL_CTA_SHORT if collapsed else POOL_CTA


# ---------- 三、头像 ----------
KINDS = (("letter", "昵称的第一个字"), ("legend", "传奇头像（单色图标，跟着颜色变）"),
         ("rank", "段位徽章（彩色图片）"), ("photo", "自己的图片（只在这台电脑上）"))
COLORS = (("red", "红"), ("orange", "橙"), ("yellow", "黄"), ("green", "绿"), ("teal", "青"),
          ("blue", "蓝"), ("purple", "紫"), ("pink", "粉"), ("gray", "灰"))
#: `_avatar.html:20` `empty_avatar`：没登录时虚线圈里那个人的两条路径
#: （`<circle cx="12" cy="8" r="4">` + `<path d="M4.5 20.5a7.5 7.5 0 0 1 15 0">`，24 的 viewBox）
EMPTY_HEAD = (12.0, 8.0, 4.0)
EMPTY_BODY = ("M4.5 20.5a7.5 7.5 0 0 1 15 0")
#: `style_account.css:58` `.avatar.empty`：虚线圈 + `--inset` 底色
EMPTY_DASH = 3

RANKS = (("predator", "猎杀者"), ("master", "大师"), ("diamond", "钻石"), ("platinum", "铂金"),
         ("gold", "黄金"), ("silver", "白银"), ("bronze", "青铜"))
SIZES = (("", 40), ("sm", 32), ("md", 40), ("lg", 56))
# data-avcolor 那九个值对应的色号（style.css「账户」一节的深浅两套取深那套）
AV_COLORS = {"red": "#d9534f", "orange": "#e08a3c", "yellow": "#d9b23c", "green": "#4fa361",
             "teal": "#3c9e9e", "blue": "#4a86c8", "purple": "#8a63c8", "pink": "#c85f9e", "gray": "#8a8f99"}


def me_view():
    """`panel_account.me_view()`：没登录是 None；登录了 `{id, nickname, email, masked, initial, avatar}`。"""
    try:
        import panel_account

        return panel_account.me_view()
    except Exception:  # noqa: BLE001
        return None


def avatar_choice():
    try:
        import panel_account

        return panel_account.avatar_choice()
    except Exception:  # noqa: BLE001
        return {"kind": "letter", "value": None, "color": "red"}


def avatar_view(me=None):
    """模板 4–17 行那个宏压成一个 dict：`{kind, value, color, text, src, css}`。"""
    got = me_view() if me is None else me
    if not got:
        return {"kind": "empty", "value": None, "color": "red", "text": "", "src": None, "css": "empty"}
    av = got.get("avatar") or avatar_choice()
    kind = av.get("kind") or "letter"
    value = av.get("value")
    return {"kind": kind, "value": value, "color": av.get("color") or "red", "text": got.get("initial") or "玩",
            "src": av.get("src"), "css": "letter" if kind == "letter" else f"is-{kind}"}


def initial_of(me):
    got = me_view() if me is None else me
    return ((got or {}).get("initial") or "玩")


def is_logged_in(me=None):
    return bool(me_view() if me is None else me)


def color_options():
    return list(COLORS)


def rank_options():
    try:
        import panel_account

        return [(key, name) for key, name in panel_account.RANKS]
    except Exception:  # noqa: BLE001
        return list(RANKS)


def legend_options():
    try:
        import panel_account

        return list(panel_account.LEGENDS)
    except Exception:  # noqa: BLE001
        return []


def size_px(size=""):
    return dict(SIZES).get(size, 40)


def kind_options():
    return list(KINDS)


def kind_name(key):
    return dict(KINDS).get(key, "昵称的第一个字")


def color_name(key):
    return dict(COLORS).get(key, "红")


def rank_name(key):
    return dict(RANKS).get(key, "")


__all__ = ["USAGE_TITLE", "USAGE_NOW", "USAGE_RECENT", "USAGE_RECENT_NONE", "USAGE_FOOT_NONE", "DASH", "ROLES",
           "ROLE_LABELS", "KEEP", "cpu_text", "mb_text", "parts_text", "now_view", "card", "recent_label",
           "recent_foot", "recent_none_text", "usage_lines", "button_text", "POOL_TITLE", "POOL_TAG",
           "POOL_CTA", "POOL_CTA_SHORT", "POOL_BUTTON", "POOL_URL", "POOL_DESC", "pool_desc", "pool_cta",
           "KINDS", "COLORS", "RANKS", "SIZES", "me_view", "avatar_choice", "avatar_view", "initial_of",
           "is_logged_in", "color_options", "rank_options", "legend_options", "size_px", "kind_options",
           "kind_name", "color_name", "rank_name"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QUrl, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QDesktopServices  # QDesktopServices 在 QtGui 不在 QtCore（第 30 轮踩过）
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QMenu, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget, QWidgetAction)

from qt_feedback import _Themed  # 主题那一套


class Avatar(_Themed, QFrame):
    """`_avatar.html` 那个宏（模板 4–17 行）：letter 一个字 / legend 传奇图标 / rank 段位图 / photo 照片。

    只是装饰（旁边就写着昵称，读屏软件跳过）→ 整个 `QFrame` 不给可聚焦角色。

    ⚠ 第 422 轮复查：`_avatar.html:6-21` 2 处 aria-hidden="true"——avatar 宏外层 span
    （:6 整个头像 span，旁边就写着昵称所以整块藏）+ empty_avatar 空头像（:21 没登录时
    虚线圆圈里那个 SVG 人像）。壳里那批就是本类（`set_avatar` 按 kind 换 QLabel 文字 /
    setPixmap / 虚线圈手画）——不给可聚焦角色，读屏天然不念（aria-hidden 等价，这条是复查）。
    """

    def __init__(self, parent=None, data=None, size=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAvatar")
        # data 收的是整份 me_view（`{id, nickname, initial, avatar}`），不是里面那个 avatar dict
        # ——第 30 轮踩过：直接当 avatar 用，`ME.get("kind")` 永远是 None
        self._data = avatar_view(data) if data is not None else avatar_view()
        self._size = size
        px = size_px(size)
        self.setFixedSize(px, px)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel(self._data.get("text") or "")
        self.text.setObjectName("evoAvatarText")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.text)

    def avatar(self):
        return self._data

    def kind(self):
        return self._data.get("kind")

    def empty(self):
        return self.kind() == "empty"

    def size_px(self):
        return size_px(self._size)

    def set_avatar(self, data):
        self._data = avatar_view(data) if data is not None else avatar_view()
        self.text.setText(self._data.get("text") or "")
        self.refresh()
        return self

    def paintEvent(self, event):
        """圆的：letter 填颜色、legend 单色图标跟着颜色变、rank/photo 画图（真图由 apply_theme 换成 QLabel）。"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        data = self._data
        path = QPainterPath()
        path.addEllipse(0, 0, self.width(), self.height())
        painter.setClipPath(path)
        colors = self.colors()
        kind = data.get("kind")
        if kind in ("letter", "empty"):
            # 九种颜色写在 data-avcolor 上（模板 6 行，style.css「账户」一节按深浅主题给色值）
            fill = QColor(AV_COLORS.get(data.get("color"), colors["accent"])) if kind == "letter" \
                   else QColor(colors["muted"])
            fill.setAlpha(190)
            painter.fillPath(path, fill)
        if kind == "empty":
            # `_avatar.html:19-21` `empty_avatar`：虚线圈 + 里面一个人像（头一个圆、肩膀一段弧）。
            # 以前和 letter 共用那圈实线 —— 没登录的账户块和「昵称第一个字」长得一模一样
            pen = QPen(QColor(colors.get("dashed") or colors["muted"]))
            pen.setWidth(1)
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([2.0, 2.0])
            painter.setPen(pen)
            painter.drawPath(path)
            scale = self.width() / 24.0  # svg 是 24×24 的 viewBox
            painter.save()
            painter.scale(scale, scale)
            painter.drawEllipse(QPointF(EMPTY_HEAD[0], EMPTY_HEAD[1]), EMPTY_HEAD[2], EMPTY_HEAD[2])
            body = QPainterPath()
            body.moveTo(4.5, 20.5)
            body.arcTo(4.5, 13.0, 15.0, 15.0, 0.0, -180.0)  # `a7.5 7.5 0 0 1 15 0`：往上拱的那半圈
            painter.drawPath(body)
            painter.restore()
            painter.end()
            return
        pen = QPen(QColor(colors["muted"]))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.drawPath(path)
        painter.end()

    def refresh(self):
        px = self.size_px()
        self.text.setFont(QFont("", int(px * 0.42), QFont.Weight.DemiBold))
        return self

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['text']};")
        self.refresh()
        self.update()
        return self


class ExpandCard(_Themed, QFrame):
    """「Evo 占用」和「帮 Evo 变得更准」共用的那块（模板 pool/usage 两段脚本：点卡片展开、点外面收、Esc 收）。"""

    # 第 31 条坑：信号不能和方法同名——`toggle = Signal(bool)` 被下面的 `def toggle()` 覆盖，
    # `self.toggle.emit` 就成了「function 对象没有 emit」
    toggled = Signal(bool)
    outside = Signal()

    def __init__(self, parent=None, title="", cta=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSideCard")
        self._open = False
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.label = QLabel(title)
        self.label.setObjectName("evoSideLabel")
        head.addWidget(self.label)
        head.addStretch(1)
        self.tag = QLabel("")
        self.tag.setObjectName("evoSideTag")
        head.addWidget(self.tag)
        self.tag.setVisible(False)
        box.addLayout(head)
        # 按钮（收起时也看得见那两个数 / 那句 CTA）
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.button = QPushButton(cta)
        self.button.setObjectName("evoSideButton")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.button.setProperty("_evo_hand_cursor", True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setFlat(True)
        self.button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        #: ⚠ 第 148 轮（PR #297 评审）：零参包装——`clicked` 带一个 `checked=False`，
        #: 原来直连 `toggle`，`force=False` 被当成「强制收起」，点开永远收着
        self.button.clicked.connect(lambda: self.toggle())
        #: ⚠ 第 288 轮：`_side.html:195` side-toggle `aria-controls="#side"`——
        #: 网页读屏念「控制 侧栏」。壳里 button 是普通 QPushButton，
        #: 补 accessibleDescription
        self.button.setAccessibleDescription("控制 侧栏")
        row.addWidget(self.button, 1)
        box.addLayout(row)
        # 浮层
        self.panel = QFrame(self)
        self.panel.setObjectName("evoSidePanel")
        #: ⚠ 第 216 轮：`_usage.html:23` / `_pool.html:12` 那两个
        #: `role="region" aria-labelledby`——展开那块就是 region，名字是标题
        self.panel.setAccessibleName(title)
        self.panel.setVisible(False)
        self.panel_box = QVBoxLayout(self.panel)
        self.panel_box.setContentsMargins(10, 8, 10, 10)
        self.panel_box.setSpacing(6)
        panel_head = QHBoxLayout()
        panel_head.setContentsMargins(0, 0, 0, 0)
        self.panel_title = QLabel(title)
        self.panel_title.setObjectName("evoSideTitle")
        panel_head.addWidget(self.panel_title)
        panel_head.addStretch(1)
        self.panel_box.addLayout(panel_head)
        box.addWidget(self.panel)

    # ---------- 状态 ----------
    def open(self):
        return self._open

    def toggle(self, force=None):
        """模板 33 行那个 `setOpen(panel.hidden)`：再点、点外面、Esc 都走这里。"""
        self.set_open(not self._open if force is None else bool(force))
        self.toggled.emit(self._open)
        return self._open

    def set_open(self, on):
        self._open = bool(on)
        self.panel.setVisible(self._open)
        #: ⚠ 第 240 轮：`_pool.html:8` / `_usage.html:13` / `_side.html:63` 那些
        #: `aria-expanded`——网页折叠卡按钮带 aria-expanded，读屏念「展开/收起」。
        #: panel.setVisible 对偶**露不露**，但 aria-expanded 是**读屏状态**——补
        #: accessibleDescription（UsageCard/PoolCard 共用这个基类，一处改两家）
        self.button.setAccessibleDescription("展开" if self._open else "收起")
        return self._open  # 按钮上那个字由子类自己刷（第 32 条坑：基类别碰）

    def set_tag(self, tag):
        self.tag.setText(tag or "")
        self.tag.setVisible(bool(tag))
        return self

    def add_panel(self, widget):
        """往浮层里塞一块（子类用）。"""
        self.panel_box.addWidget(widget)
        return self

    def panel_widget(self):
        return self.panel

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._open:
            self.set_open(False)
            event.accept()
            return
        QFrame.keyPressEvent(self, event)

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        self.panel_title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.button.setStyleSheet(f"color: {colors['muted']}; font-size: 11px; text-align: left;")
        return self


class UsageCard(ExpandCard):
    """侧边栏下面那张「Evo 占用」（`_usage.html` 53 行）。

    ⚠ 第 426 轮复查：`_usage.html:15` 1 处 aria-hidden="true"——usage-btn-icon 按钮里那个
    16px 的活动图标 svg（usage-open 那颗按钮内部，旁边就写着「Evo 占用」四个字）。壳里那批是
    ExpandCard 的标题 QLabel 顶着——读屏只念标题那行字，图标 svg 天然不念（aria-hidden 等价）。
    """
    """侧边栏下面那张「Evo 占用」（`_usage.html` 53 行）。"""

    asked = Signal()   # 该重新量一次了（模板那段脚本每 2 秒问一次 /usage）

    def __init__(self, parent=None, data=None):
        ExpandCard.__init__(self, parent, USAGE_TITLE, "…")
        self._data = data if data is not None else card()
        self.rows = {}
        for slot in ("now", "recent"):
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(3)
            label = QLabel(USAGE_NOW if slot == "now" else USAGE_RECENT_NONE)
            label.setObjectName("evoSideSlotLabel")
            label.setProperty("slot", slot)
            box.addWidget(label)
            for key, name in (("cpu", "CPU"), ("memory", "内存")):
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                key_label = QLabel(name)
                key_label.setObjectName("evoSideKey")
                row.addWidget(key_label)
                row.addStretch(1)
                value = QLabel(DASH)
                value.setObjectName("evoSideValue")
                value.setProperty("slot", slot)
                value.setProperty("key", key)
                value.setMinimumWidth(64)  # 等宽数字并留出宽度，按钮不跟着数字变宽变窄
                row.addWidget(value)
                box.addLayout(row)
                self.rows[(slot, key)] = value
            foot = QLabel("")
            foot.setObjectName("evoSideFoot")
            foot.setProperty("slot", slot)
            box.addWidget(foot)
            self.rows[(slot, "label")] = label
            self.rows[(slot, "foot")] = foot
            self.add_panel(self._slot(widget=box))
        self.set_data(self._data)

    def _slot(self, widget):
        frame = QFrame(self.panel)
        frame.setObjectName("evoSideSlot")
        holder = QVBoxLayout(frame)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addLayout(widget)
        return frame

    def data(self):
        return self._data

    def set_data(self, data):
        self._data = data or card()
        now = self._data.get("now") or {}
        recent = self._data.get("recent")
        cpu, memory = button_text(self._data)
        self.button.setText(f"CPU {cpu} · 内存 {memory}")
        self.rows[("now", "label")].setText(USAGE_NOW)
        # cpu 可能是数字（evo_usage.card 的 now_view 已经转成字，但测试塞的是数字）→ 都过一遍
        self.rows[("now", "cpu")].setText(str(now.get("cpu") or DASH))
        self.rows[("now", "memory")].setText(str(now.get("memory") or DASH))
        self.rows[("now", "foot")].setText(now.get("parts") or DASH)
        self.rows[("recent", "label")].setText(recent_label(recent))
        self.rows[("recent", "cpu")].setText(str((recent or {}).get("cpu") or DASH))
        self.rows[("recent", "memory")].setText(str((recent or {}).get("memory") or DASH))
        self.rows[("recent", "foot")].setText(recent_foot(recent))
        return self

    def reload(self):
        self.asked.emit()
        return self.set_data(card())

    def apply_theme(self):
        ExpandCard.apply_theme(self)
        colors = self.colors()
        for one in self.rows.values():
            one.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for key in ("cpu", "memory"):
            self.rows[("now", key)].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        return self


class PoolCard(ExpandCard):
    """「帮 Evo 变得更准」（`_pool.html` 41 行）：一段开发者的话 + 打开 pool 按钮。

    ⚠ 第 438 轮复查：`_pool.html:6` 1 处 aria-hidden="true"——pool-btn-icon 按钮里那个
    16px 的图标 svg（pool-open 那颗按钮内部，旁边就写着「帮 Evo 变得更准」几个字）。
    壳里那批是 ExpandCard 的标题 QLabel 顶着——读屏只念标题那行字，图标 svg 天然不念
    （aria-hidden 等价，这条是复查）。
    （aria-hidden 等价，这条是复查）。

    ⚠ 第 482 轮复查（P2 aria-label 面）：`_pool.html` 0 条 aria-label（aria-expanded +
    aria-labelledby 顶着）——壳侧 ExpandCard 标题 QLabel 顶着，读屏念标题那行字（aria-label
    等价）。
    """

    def __init__(self, parent=None, text=None):
        ExpandCard.__init__(self, parent, POOL_TITLE, POOL_CTA)
        self.set_tag(POOL_TAG)
        self.desc = QLabel(pool_desc(text))
        self.desc.setObjectName("evoSideDesc")
        self.desc.setWordWrap(True)
        self.add_panel(self.desc)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        # 叫 go_button 不叫 open：ExpandCard 有 `def open()`，实例属性一撞方法就没了（第 32 条坑）
        self.go_button = QPushButton(POOL_BUTTON)
        self.go_button.setObjectName("evoSideGo")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.go_button.setProperty("_evo_hand_cursor", True)
        self.go_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_button.clicked.connect(self.go)
        row.addWidget(self.go_button)
        self.add_panel(self._row(row))
        self.set_open(False)

    def set_open(self, on):
        ExpandCard.set_open(self, on)
        #: ⚠ 第 122 轮：这一行原来写的是 `POOL_CTA if not on else POOL_CTA` —— **两个分支一样**，
        #: 三元恒等（写的时候是想按展开与否换字）。模板那边是 CSS 在换：`:10` `<span class="pool-cta-long">去网站</span>上传 →`，
        #: 侧边栏收起时 `.pool-cta-long` 藏掉只剩「上传 →」（`:3` 那句写的就是这个），
        #: 浮层开不开跟它没关系 → 壳里这一行只需要恒等于 `POOL_CTA`，那就把恒等三元删掉；
        #: 收起那一档要的是 `pool_cta(collapsed=True)`（`POOL_CTA_SHORT`），
        #: 由侧边栏收起那条路喊（`qt_side` 自己不知道侧边栏收没收）
        self.button.setText(POOL_CTA)
        return self._open

    def _row(self, layout):
        frame = QFrame(self.panel)
        frame.setObjectName("evoSideSlot")
        holder = QVBoxLayout(frame)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addLayout(layout)
        return frame

    def url(self):
        return POOL_URL

    def go(self):
        """用系统浏览器打开 pool.evotracker.cn（模板 18 行 target="_blank"）。"""
        QDesktopServices.openUrl(QUrl(POOL_URL))
        return POOL_URL

    def apply_theme(self):
        ExpandCard.apply_theme(self)
        self.desc.setStyleSheet(f"color: {self.colors()['muted']}; font-size: 11px;")
        return self


class DemoPill(_Themed, QFrame):
    """`_side.html:39-43` 那颗 `pill pill-warn`：看的是演示库时露。

    ```html
    <div class="pill pill-warn" title="当前读取的是 {{ db_name }}，不是正式数据库">
      <span class="dot"></span><span class="pill-text">演示数据</span>
    </div>
    ```

    壳里以前没有：`account_store.is_demo_db(path)` 只有 `qt_cloud.CloudCard` 用
    （「现在看的是演示数据，不能绑定」那句），侧边栏这一颗从来没画。"""

    def __init__(self, parent=None, db_name=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSideDemo")
        self.setToolTip(f"当前读取的是 {db_name}，不是正式数据库")
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(5)
        self.dot = QLabel("●")
        self.dot.setObjectName("evoSideDemoDot")
        row.addWidget(self.dot)
        self.label = QLabel("演示数据")
        self.label.setObjectName("evoSideDemoText")
        row.addWidget(self.label)
        row.addStretch(1)
        self.setVisible(False)
        self.apply_theme()

    def set_state(self, demo, db_name=None):
        self.setVisible(bool(demo))
        if db_name:
            self.setToolTip(f"当前读取的是 {db_name}，不是正式数据库")
        return self

    def apply_theme(self):
        """⚠ 第 124 轮：这里原来 `setStyleSheet` 三句（`#evoSideDemo` / `…Dot` / `…Text`），
        而 `qt_theme.py:1213-1216` 那三条**同一批名字**的规则一直在 —— 两套都挂。

        控件级 `setStyleSheet` 的 specificity 永远赢（它直接挂在控件上），于是 QSS 那三条**白写**，
        换主题时只有 QSS 那一套会重刷、控件级那一套要等下一次 `setStyleSheet`。
        （`qt_qss.double_styles()` 那把尺子量的就是这个，全仓库 13 处，这一家 3 处。）

        规则归 `qt_theme.py`：`.pill-warn`（`style_base.css:222`）= `--warn-border` / `--warn-bg` /
        `--warn-text` 三个值，`.pill`（`:220`）`border-radius: 999px` + `font-size: 13px`
        —— 壳里那句写的是 9px / 11px，**删掉正好跟着 QSS 走对**（见 `docs/_brief124.md` 那张表）。
        方法留着是因为 `SideBlocks.apply_theme()` 往下喊它（主题变了要重刷）。"""
        return self


class PromoCard(_Themed, QFrame):
    """`_promo.html:4-13` 的 `side_promo`：侧边栏「Evo 占用」下面那张赞助小卡。

    ⚠ 第 401 轮复查：`_promo.html:5-29` 3 处 aria-hidden="true"——promo_x 关闭叉 svg（:5）+
    promo-tag 标签（:15 小卡那张「赞助」角标）+ promo-card-img 图（:29 大图那张 img，alt=""）。
    壳里那批全是 QLabel 文字/手搓字形/装饰 QFrame——读屏只念 accessibleName（小卡报
    「N：M（在浏览器里打开 …）」），装饰件天然不念（aria-hidden 等价，这条是复查）。
    **常驻、没有 ×**（用户 2026-12-03 定的，`card_promo` 那个才有）；清单空着 / 图片没下载好 /
    开关关着时整块不画也不占位置（`promo_data.pick` 回 None）。壳里以前只有总览页右列那个
    `card_promo`（`qt_overview.py:3448` `_show_promo`），侧边栏这个位置从来没画 ——
    同一份清单、同一个 `promo_data.pick("side")`，图片走 `promo_data.image_path()`。
    同一份清单、同一个 `promo_data.pick("side")`，图片走 `promo_data.image_url`。

    ⚠ 第 464 轮复查（P2 aria-label 面）：`_promo.html` 3 条 aria-label 壳侧对账——
    整条链接（:12 → :744 setAccessibleName tip「N：M（在浏览器里打开 …）」）· 关掉这条
    （:27 → promo-x btn 顶着）· 前往（:35 → 链接顶着）——壳侧 accessibleName/文字
    全顶着，读屏念名字（aria-label 等价）。
    """

    PROMO_TITLE = "合作推荐"

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSidePromo")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.face = QLabel()
        self.face.setObjectName("evoSidePromoImg")
        self.face.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.face.setFixedHeight(60)  # 2:1 那张图（模板 368×184）缩到侧边栏宽的一小条
        box.addWidget(self.face)
        #: 整块可点（模板那个 `<a>` 包着图）——「前往 xx ↗」那一行侧边栏放不下，图下面写标签 + 赞助商
        row = QHBoxLayout()
        row.setContentsMargins(2, 0, 2, 0)
        self.tag = QLabel()
        self.tag.setObjectName("evoSidePromoTag")
        row.addWidget(self.tag)
        self.sponsor = QLabel()
        self.sponsor.setObjectName("evoSidePromoSponsor")
        row.addWidget(self.sponsor, 1)
        box.addLayout(row)
        self._item: dict | None = None
        self.setVisible(False)
        self.apply_theme()

    def item(self):
        return self._item

    def set_card(self, item):
        """`{**promo_data.pick("side"), "path": …}` 或者 None（None 整块不占位）。"""
        self._item = item if isinstance(item, dict) else None
        self.setVisible(self._item is not None)
        if not self._item:
            self.face.setPixmap(QPixmap())  # 不能给 None（PySide6 只认 QPixmap / QImage）
            return self
        self.tag.setText(self._item.get("tag") or "广告")
        self.sponsor.setText(self._item.get("sponsor") or "")
        tip = (f"{self.tag.text()}：{self.sponsor.text()}"
               f"（在浏览器里打开 {self._item.get('domain') or ''}）")
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        path = self._item.get("path")
        pix = QPixmap(str(path)) if path else QPixmap()
        if not pix.isNull() and pix.height():
            scaled = pix.scaledToWidth(max(1, self.width() or SIDE_PROMO_W),
                                       Qt.TransformationMode.SmoothTransformation)
            self.face.setPixmap(scaled)
        return self

    def url(self):
        return (self._item or {}).get("link")

    def go(self):
        """系统浏览器打开（模板 `target="_blank" rel="noopener noreferrer sponsored"`）。

        鼠标按下去（`mousePressEvent`）或者回车 / 空格都走这里 —— 整块就是一个 `<a>`。"""
        link = self.url()
        if link:
            QDesktopServices.openUrl(QUrl(link))
        return link

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._item:
            self.go()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.go()
            return
        super().keyPressEvent(event)

    def apply_theme(self):
        """⚠ 第 124 轮删掉三句 `setStyleSheet`（`#evoSidePromo` / `…Tag` / `…Sponsor` 在
        `qt_theme.py:1218-1221` 都有规则 —— 两套都挂，控件级永远赢）。

        而且**壳里那三句是错的**，删掉反而对（`style_promo.css:6-7`）：
        `.promo-tag` 是 `font-size: 11px` + `color: var(--muted)` + `border: 1px solid var(--border)`
        + `background: var(--card)` —— 壳里写的是 accent、10px、没框；
        `.promo-side-link`（`:14`）只有 `border` + `border-radius: 8px`，**没有背景** —— 壳里多画了 `card`。
        """
        return self


#: 赞助位图片那一块的宽（侧边栏 216 减掉两边的边距）
SIDE_PROMO_W = 200


class SideBlocks(_Themed, QFrame):
    """三块一起（侧边栏下面那一列）：占用、素材池、头像/账户。

    ⚠ 第 378 轮复查：`_side.html:18-97` 13 处 aria-hidden="true"——svg 图标 18（sun/moon/
    caret/tick）+ side-badge（铃铛角标数字）+ side-holiday-lights + acct-chip-avatar。
    壳里那批全是 QLabel 文字/手搓字形/装饰 QFrame——读屏只念 accessibleName（badge 报
    数字、caret 报展开收起、tick 报选中），装饰 svg 天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 账户那一行第 82 轮改成能点的：网页那边 `_side.html:47` 是一个 `<button>`，点了弹
    `#acct-menu`（昵称邮箱、看哪个游戏账号、「账户设置」→ `account.page`）。壳里以前只是一行
    头像 + 昵称的纯装饰 —— **整个账户页从来没有入口**，`qt_cloud.CloudCard`（账户页左栏
    数字、caret 报展开收起、tick 报选中），装饰 svg 天然不念（aria-hidden 等价，
    这条是复查）。

    ⚠ 第 461 轮复查（P2 aria-label 面）：`_side.html` 4 条 aria-label 壳侧对账——
    消息 N 条没读（:17 → 铃铛 SideBtn tip 顶着）· 切换白天/黑夜（:23 → qt_app :177
    theme_btn）· 账户（:64 → :946 account.setAccessibleName）· 主导航（:163 → qt_app
    :190 nav_wrap）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    asked_account = Signal()
    #: 菜单里挑一个游戏账号（`:84` `name="account" value="{{ a.id }}"`、
    #: `:90` `value="all"`）→ 窗口那侧写 `panel_account` 那个 DEFAULT_VIEW_KEY
    picked_account = Signal(str)

    def __init__(self, parent=None, data=None, me=None, text=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSideBlocks")
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(6)
        #: 模板 `side-foot` 那个顺序（`_side.html:181-185`）：素材池 → Evo 占用 → 赞助位。
        #: 壳里以前是 占用 → 素材池（反的），赞助位整个没有
        self.pool = PoolCard(self, text)
        box.addWidget(self.pool)
        self.usage = UsageCard(self, data)
        box.addWidget(self.usage)
        #: `:185` `{{ side_promo() }}`（`_promo.html:4-13`）：清单空着时整块不占位
        self.promo = PromoCard(self)
        self.promo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # ⚠ 同上
        box.addWidget(self.promo)
        #: `:39` 那颗药丸在账户块**上面**（模板里是 brand 下面那个位置）
        self.demo = DemoPill(self)
        #: ⚠ 第 124 轮抓图量到的：这一列那个 `box` **没有 `addStretch`**，四块全是
        #: `Preferred/Preferred` → 多出来的高度 Qt 平摊给它们，`hint` 20 的药丸被拉到 **135**
        #: （赞助位那张 `hint` 80 也被拉到 136），圆角 999 在那么高的盒子上看着就是方角。
        #: 网页 `.pill`（`style_base.css:220`）是 `padding: 6px 12px` 一个 30 px 的小条 →
        #: 药丸和赞助位两块钉住高度，余量留给两张展开卡（它们本来就要长）
        self.demo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        box.addWidget(self.demo)
        self.account = QPushButton(self)
        self.account.setObjectName("evoSideAcct")
        self.account.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.account.setProperty("_evo_hand_cursor", True)
        self.account.setCursor(Qt.CursorShape.PointingHandCursor)
        self.account.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.account.setAccessibleName("账户设置")
        self.account.setToolTip("账户设置")
        #: ⚠ 第 242 轮：`_side.html:63` 那个 `aria-haspopup="menu"`——网页 acct-chip
        #: 读屏念「会弹出菜单」。壳里 clicked→asked_account 对偶**弹出**，但
        #: haspopup 是**读屏态**——补 accessibleDescription
        self.account.setAccessibleDescription("会弹出菜单")
        self.account.clicked.connect(self.asked_account.emit)
        row = QHBoxLayout(self.account)
        row.setContentsMargins(4, 3, 4, 3)
        row.setSpacing(6)
        #: ⚠ `me` 是那份 `me_view()`，`data` 是占用那份（`_usage.html`）—— 两个别写反
        self._me = me
        self.avatar = Avatar(self.account, me)
        row.addWidget(self.avatar)
        #: ⚠ 第 145 轮：`_side.html:66-68` `{% if christmas_until %}` 头像上那顶帽子
        #: （`.acct-chip-hat`：`style_account.css:198-204` 21×13、`top:-6 left:5`、
        #: 红色帽身 18×11 `#F45161` + 白色帽檐 15×4 `#FFF1DB`）。壳里盖在头像左上角
        self.hat = None
        import qt_theme  # noqa: PLC0415  （第 145 轮：这文件顶部没引它）

        if qt_theme.is_christmas():
            self.hat = QLabel(self.account)
            self.hat.setObjectName("evoChristmasHat")
            _hat = QPixmap(21, 13)
            _hat.fill(Qt.GlobalColor.transparent)
            _p = QPainter(_hat)
            _p.setRenderHint(QPainter.RenderHint.Antialiasing)
            _p.setPen(Qt.PenStyle.NoPen)
            _p.setBrush(QColor("#F45161"))
            _p.drawRoundedRect(0, 0, 18, 11, 5, 5)
            _p.setBrush(QColor("#FFF1DB"))
            _p.drawRoundedRect(1, 9, 15, 4, 2, 2)
            _p.end()
            self.hat.setPixmap(_hat)
            self.hat.setFixedSize(21, 13)
            self.hat.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.hat.move(5, -6)
            self.hat.raise_()
        #: `.acct-chip-name`（`:63`）是**两行**：上面昵称、下面小字写正在看的游戏账号
        #: （`style_account.css:13-14`：14px/500 和 12px/muted）
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.nickname = QLabel("")
        self.nickname.setObjectName("evoSideNick")
        col.addWidget(self.nickname)
        self.sub = QLabel("")
        self.sub.setObjectName("evoSideAcctSub")
        self.sub.setVisible(False)
        col.addWidget(self.sub)
        row.addLayout(col, 1)
        row.addStretch(1)
        box.addWidget(self.account)
        #: `:93-100` 那个 `#acct-menu`。壳里以前点下去直接开账户对话框 ——
        #: 两个以上游戏账号切不了。现在点一下先弹菜单（和网页一样），
        #: 「账户设置」那一颗才走 `asked_account`
        self._menu = None
        self._accounts = []
        self._current = None
        self.account.clicked.connect(self._open_menu)
        self.apply_theme()
        self._chip_refresh()

    # ---- `#acct-menu`（`:56-100`）----
    def set_accounts(self, accounts=None, current_id=None, db_name=None, demo=False):
        """照 `panel_common.account_view()` 那一份填：演示药丸 + 菜单里那几行。"""
        self._accounts = list(accounts or [])
        self._current = current_id
        self.demo.set_state(demo, db_name)
        self._chip_refresh()
        self._rebuild_menu()
        return self

    def _chip(self):
        """`:53-55` 那三行 Jinja 量出来的四个值：`(chip_name, sub, current_name, chip_sub)`。

        ⚠ `me` 是**登录的 Evo 账户**（`me_view()` 那一份，`:52` `{% set me = panel_account.me_view() %}`），
        不是昵称那个 label —— 第一版写 `self.nickname.text()`：没登录时那里是
        `initial_of(None)` 的「玩」，永远真 → `now` 那一路永远走不到。
        """
        me = getattr(self, "_me", None)
        accounts = self._accounts
        multi = len(accounts) >= 2
        #: `:53` `current_name = account_view.current.name if account_view.current else '全部游戏账号'`
        picked = next((a for a in accounts if a.get("id") == self._current), None) if self._current else None
        current_name = (picked.get("name") or "（未确认）") if picked else "全部游戏账号"
        #: `:54` `solo = accounts[0].name if accounts|length == 1 else '账户'`
        solo = (accounts[0].get("name") or "（未确认）") if len(accounts) == 1 else "账户"
        now = current_name if multi else solo
        #: `:55` `chip_name = me.nickname if me else now`
        name = str((me or {}).get("nickname") or now)
        #: `:54` `chip_sub = multi and me` —— 两个以上游戏账号**而且登录了**才有下面那行小字
        #: （`:63` `{{ chip_sub or now }}`：没登录时那一行写游戏账号本身）
        return name, current_name if (multi and me) else "", now, bool(multi and me)

    def _chip_refresh(self):
        """`:59-60` 那两句 + `:63` 那两行字刷到 chip 上（`set_accounts` / `set_avatar` 都要走）。"""
        name, sub, now, chip_sub = self._chip()
        self.nickname.setText(name or "账户")
        self.sub.setText(sub)
        self.sub.setVisible(bool(sub))
        #: `:59` `aria-label="账户：{{ chip_name }}{{ '，正在看 ' ~ current_name if chip_sub }}"`
        #: `:60` `data-tip="{{ chip_name }}{{ '：' ~ current_name if chip_sub }}"`
        self.account.setAccessibleName(f"账户：{name}" + (f"，正在看 {now}" if chip_sub else ""))
        self.account.setToolTip(f"{name}：{now}" if chip_sub else name)
        return self

    def _rebuild_menu(self):
        """菜单整个重建（账号会变、勾也会变；`:83` 那个 `aria-checked`）。"""
        if getattr(self, "_menu", None) is not None:
            self._menu.deleteLater()
        menu = QMenu(self)
        menu.setObjectName("evoAcctMenu")
        #: ⚠ 第 373 轮复查：`_side.html:92/:97` acct-menu-item `role="menuitemradio"`
        #: aria-checked——网页读屏念「已选中」。壳里那几行 QAction setCheckable+setChecked
        #: （QMenu 的 checkable action 读屏原生报 checked）——aria-checked 等价，这条是复查
        #: `:70-75` 菜单顶上那一块：头像（`avatar(me, "md")` = 40 像素）+ 昵称 + 打码的邮箱。
        #: 壳里以前一上来就是账号那几行 —— 登录的是谁、什么邮箱，菜单里看不出来
        menu.addAction(self._menu_head(menu))
        total = sum(int(a.get("games") or 0) for a in self._accounts)
        for one in self._accounts:
            #: `:84-88`：名字（没确认的带「（待确认）」）+ 右边 `N 局`
            label = f"{one.get('name') or '（未确认）'}" + ("" if one.get("confirmed", True) else "（待确认）")
            action = menu.addAction(f"{label}　　{one.get('games') or 0} 局")
            action.setData(str(one.get("id")))
            #: ⚠ `setChecked` 在**不可勾**的 QAction 上**被丢掉**（Qt 只在 `isCheckable()`
            #: 真时才存 checked）—— 孤立量过：`a.setChecked(True)` → `isChecked()` False，
            #: 补一句 `setCheckable(True)` 才 True。顺序也要在 setChecked 前面
            action.setCheckable(True)
            action.setChecked(self._current == one.get("id"))
        if len(self._accounts) >= 2:
            #: `:90-93` 「全部游戏账号」那一行（没勾具体账号时才勾着）
            action = menu.addAction(f"全部游戏账号　　{total} 局")
            action.setData("all")
            action.setCheckable(True)
            action.setChecked(self._current is None)
            menu.addSeparator()
        setting = menu.addAction("账户设置")
        setting.setData("")
        for action in menu.actions():
            action.triggered.connect(lambda _c=False, which=action.data(): self._picked(which))
        #: ⚠ 第 221 轮：`_side.html:86` 那个 `role="group" aria-labelledby="acct-menu-games"`
        #: （「看哪个游戏账号」那几行账号）——壳里是 QMenu 的 QAction 串，没有分组宿主；
        #: QMenu 本身挂上组名，读屏进菜单念得出「看哪个游戏账号」
        menu.setAccessibleName("看哪个游戏账号")
        #: ⚠ 第 312 轮：`_side.html:84/:103` acct-menu-sep `role="separator"`——
        #: 网页读屏念「分隔线」。壳里 QMenu.addSeparator() 是原生分隔线
        #: （读屏自带 role=separator），补 menu accessibleDescription 报分隔线
        menu.setAccessibleDescription("看哪个游戏账号，含分隔线")
        self._menu = menu
        return menu

    def _menu_head(self, menu):
        """`:70-75` 那块（`QWidgetAction` 塞一个真控件进 QMenu）。

        ```html
        <div class="acct-menu-head">
          {{ avatar(me, "md") }}
          <div><b>{{ me.nickname or '还没登录' }}</b><br><span>{{ me.masked }}</span></div>
        </div>
        ```

        `me` 是 None（没登录）时：头像走 `empty_avatar` 那个虚线人像、名字写「还没登录」、
        邮箱那一行模板里是空的（`:73` 没有兜底）→ 壳里也空着、不占位。"""
        me = getattr(self, "_me", None) or {}
        head = QWidget(menu)
        head.setObjectName("evoAcctMenuHead")
        hrow = QHBoxLayout(head)
        hrow.setContentsMargins(8, 7, 8, 7)
        hrow.setSpacing(8)
        hrow.addWidget(Avatar(head, me if me else None, size="md"), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        who = QLabel(me.get("nickname") or "还没登录")
        who.setObjectName("evoAcctMenuName")
        col.addWidget(who)
        self._head_mail = QLabel(me.get("masked") or "")
        self._head_mail.setObjectName("evoAcctMenuMail")
        self._head_mail.setVisible(bool(me.get("masked")))
        col.addWidget(self._head_mail)
        hrow.addLayout(col, 1)
        #: ⚠ 第 124 轮删掉两句 `setStyleSheet`（`#evoAcctMenuName` / `#evoAcctMenuMail` 在
        #: `qt_theme.py:1211-1212` 都有规则）。邮箱那一行**壳里写错了**：
        #: `style_account.css:71` 是 `font-size: 13px` + `var(--muted)`，壳里写 11px；
        #: 名字那一行 `:70` 是 15px / 600，壳里和 QSS 都写 13px → 两边一起归 QSS，规则见简报
        action = QWidgetAction(menu)
        action.setDefaultWidget(head)
        return action

    def _open_menu(self):
        """弹在账户那一颗下面（网页是 `#acct-menu` 绝对定位在 chip 下面）。"""
        menu = self._menu or self._rebuild_menu()
        point = self.account.mapTo(self.account.viewport() if hasattr(self.account, "viewport")
                                   else self.account, QPoint(0, self.account.height()))
        menu.popup(point)
        return menu

    def _picked(self, which):
        """挑一个：空的是「账户设置」（`:96` 那条 link），其余是 `name=account`。

        ⚠ `data` 取不出来是 `None`（`menu.addSeparator()` 那一项也会走 `triggered`），
        所以要 `not which` 而不是 `== ""`。"""
        if not which:
            self.asked_account.emit()
            return None
        self.picked_account.emit(str(which))
        return which

    def blocks(self):
        return {"usage": self.usage, "pool": self.pool, "avatar": self.avatar, "promo": self.promo}

    def set_data(self, data):
        return self.usage.set_data(data)

    def set_avatar(self, data):
        # data 是整份 me_view（昵称在 initial 里），不是 avatar_view 那份（第 30 轮踩过）
        self._me = data
        self.avatar.set_avatar(data)
        #: `:63` 那一行写的是 **chip_name**（登录了是昵称，没登录是游戏账号），
        #: 不是 `initial_of(data)` 那个头像里的一个字 —— 第 114 轮以前这里写的是后者
        self._chip_refresh()
        #: 菜单顶上那一块（`:70-75`）也写着昵称和邮箱，登录 / 换账号回来要跟着重建
        if getattr(self, "_menu", None) is not None:
            self._rebuild_menu()
        return self

    def close_panels(self):
        """点外面 / Esc（模板 34–39 行那两段）。"""
        for one in (self.usage, self.pool):
            one.set_open(False)
        return self

    def apply_theme(self):
        """往下传的时候**连 `_theme` 一起传**。


        ⚠ 第 108 轮：这里原来是 `one.apply_theme()`，`_Themed.colors()` 读的是各自那个 `_theme`，
        缺省 `dark` —— 只有 `set_theme()` 会改它。浅色主题下两张小卡的标题就按 `#ECEEF2` 画
        （白字白底，抓图上看不出来），`qt_app._apply_actual()` 喊破嗓子也没用。"""
        for one in (self.usage, self.pool, self.avatar, self.demo, self.promo):
            one.set_theme(self._theme)
        colors = self.colors()
        self.nickname.setStyleSheet(f"color:{colors['text']};font-size:13px;")
        self.sub.setStyleSheet(f"color:{colors['muted']};font-size:11px;")
        return self


def attach_side(page, data=None, me=None, text=None):
    """塞进 `qt_app` 侧边栏下面那一列（`_side.html` 那个位置）。"""
    block = SideBlocks(page if isinstance(page, QWidget) else None, data, me, text)
    if isinstance(page, QWidget):
        page._side = block
    return block


__all__ += ["Avatar", "ExpandCard", "UsageCard", "PoolCard", "DemoPill", "PromoCard", "SideBlocks",
            "attach_side"]
