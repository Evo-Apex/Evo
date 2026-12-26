# -*- coding: utf-8 -*-
"""看直播那一页的壳（`esports_watch.html` 1781 行的 Qt 那一半，第 82 轮补的）。

`qt_watch.py` 是纯逻辑，`qt_watch_player.py` 是播放器和多屏格子那七个类 —— **两个都写好了，
中间那一页一直没有人建**：`qt_esports.EsportsPage` 有 `watch = Signal(str)`（`:610`），
信号发出来没人接，`attach_watch_stage()` 全仓库零个调用。网页那边这一页是 `panel_esports.watch()`
那个路由（`/esports/<赛事>/watch`，主播是 `/esports/streamers`，同一个页面 `solo=True`）。

布局照模板：占满整个窗口、**没有侧边栏**，顶上只有「← 电竞」；左边播放器（多屏格子）+
正在看的那一位 + 三个去平台的按钮 + 同队视角；右边队伍栏 / 主播栏，在播的可以点。
名单先画好（都不能点），每 `STATUS_MS` 毫秒问一次谁在播，把在播的点亮。

mpegts.js 那 270 KB 不用了：`QtMultimedia` 的 `QVideoWidget` 自带 FFmpeg。
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
# ⚠ 第 116 轮 ruff：`QSizePolicy`、`QStackedWidget`、`WatchPlayer` 三个从来没用到（也没有
# 一处 `qt_esports_watch.X` 那样从外面拿的），删
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

import logging

import qt_watch as W
from qt_overview import _Themed

log = logging.getLogger(__name__)  # 中转那一路的日志（`_stream_event`），和面板 `/esports/stream` 一个去处

THEME = "dark"


def set_theme(name):
    """整页跟着换主题（`qt_theme.colors(name)` 的键在两套里都有，只是值不同）。"""
    global THEME

    THEME = name or "dark"
    return THEME
from qt_watch_player import IconBtn, StageBox, attach_watch_stage

#: 布局那一排（模板 30–35 行）：`data-layout` 那个数 + `data-grid` 那个「四格一样大」
LAYOUTS = ((1, "单屏", False), (2, "双屏", False), (3, "三屏", False), (4, "四屏", False), (4, "四宫格", True))
#: 右边那一栏多久问一次谁在播（模板每 60 秒问一次 `/esports/<赛事>/status`）
STATUS_MS = 60000
SIDE_WIDTH = 300
EMPTY_TITLE = W.EMPTY_TITLE
EMPTY_TEXT = W.EMPTY_TEXT

# ---------- 第 116 轮补的几块（`tools/qt_copy.py` 量的那三条 + 顺着那三条查出来的）----------
DANMU_LINK = "发送弹幕"       # 模板 `:104`
GIFT_LINK = "给主播送礼物"    # 模板 `:104`
GO_LINK = "去平台看"          # 模板 `:107`
TEAM_EMPTY = "名单里还没有这支队的选手"  # 模板 `:234`（`.watch-empty`：这一队名单上一个人都没有）
#: `:245-247` 主播名单最下面那一行（模板那句 Jinja 注释：2026-12-08 反馈版 #136，用户定的字）。
#: 网页是**一颗** `<button class="watch-suggest">`，里面 `没找到你的爱播？<span>点击这里推荐主播</span>`
#: 两段 —— 尺子切出来是两片，所以壳里也存两片。
#: ⚠ 用 `SUGGEST_TEXT` 那个 `+` 拼（铁律 10）：`ast` 眼里 `A + " " + B` 是 `BinOp`，
#: 三个 `Constant` 各算一个词；写成一句 `"没找到你的爱播？ 点击这里推荐主播"` 也能对上，
#: 分开存是为了和模板那两段一一对上（`？` 和那个 `<span>` 都是模板那边的切点）
#: `:111-117` 「多屏全屏」那颗（2026-12-08 用户框的位置：「去X看」那一排下面、靠右）。
#: 整块多屏一起全屏、格子的摆法不变；只在多屏时有（`:1688-1691` 那个 `watchBox.requestFullscreen()`）
WALL_FULL = "多屏全屏"
#: `:53-60` 那条「Apex 正在运行」的横幅（`:57` 那句 + `:58` `:59` 两颗）
APEX_TEXT = "Apex 正在运行。看直播会占用显卡，可能让游戏掉帧。"
APEX_KEEP = "继续看"
APEX_CLOSE = "关闭直播"
#: ---- 第 132 轮：自选多视角（上游 #303；模板 `esports_watch.html:148-153,:267-271`）----
CUSTOM_NAME = "自选多视角"                  # `panel_esports.custom_watch()` event.name
CUSTOM_STAGE = "{n} 位"                    # 同上的 stage（`:1199` f"{len(members)} 位"）
CUSTOM_HINT = "右键可移出"                  # `:153` `.watch-custom-hint`（`style_watch.css:352`）
CUSTOM_REMOVE = "移出备选列表"              # `:292` `.watch-menu` 里那一项（data-act="remove"）
CUSTOM_MENU = "备选主播操作"                # `:291` 那个菜单的 aria-label（壳里挂 QMenu 标题）
CUSTOM_EMPTY = "备选列表已清空"             # `:269` `.watch-custom-empty` 里那句 `.watch-empty`
CUSTOM_BACK = "返回电竞页"                  # `:270` 那颗 `.watch-custom-back`
#: ⚠ 第 153 轮：右边那一栏块级标题（`:150` / `:156` 那两个 h2）—— 壳里 `TeamBlock` 的
#: `title` 对 solo / 自选永远是空串（`team=None`），侧栏那一块没有标题（qt_copy 严口径
#: 报的「自选主播」）。网页那边：自选 → 「自选主播」、solo → 「主播」、其余 → 「队伍」
CUSTOM_TITLE = "自选主播"
SOLO_TITLE = "主播"
TEAM_TITLE = "队伍"
# 第 135 轮：主舞台「没开播的 N 路」折叠（`:516` `var MAIN_FOLD = 4` + `:556-577` renderList 那一段）——
# 主舞台多于 4 路时没开播的收成最下面一行按钮，点了才列出来（都列出来队伍就被挤到很下面）。
# 那两句文案是 JS 拼的（`:576`），模板里没整句、`qt_copy` 抓不到 —— 对账时人肉比出来的
MAIN_FOLD = 4
MORE_CLOSED = "没开播的 {n} 路"             # `:576` `st.mainOpen` 假那一档
MORE_OPEN = "收起没开播的 {n} 路"           # `:576` 真那一档
# 第 136 轮：summary 那枚 `.watch-team-live` 徽标（`:548-553` JS 拼的）
LIVE_TAG_MAIN = "{n} 路在播"                # 主舞台说「路」
LIVE_TAG_TEAM = "{n} 人在播"                # 别的队说「人」
LIVE_TAG_MAIN_OFF = "没在播"
LIVE_TAG_TEAM_OFF = "没人在播"
#: `:160-163` 右边那一栏顶上的筛选（`:161` 那颗是 `全部 <span class="num">N</span> 支`）
FILTER_ALL = "全部"
FILTER_LIVE = "有人在播的"
SUGGEST_HEAD = "没找到你的爱播？"
SUGGEST_TAIL = "点击这里推荐主播"
SUGGEST_TEXT = SUGGEST_HEAD + " " + SUGGEST_TAIL

# 扫码登录那个框（模板 `:263-274` + `:1542-1553` 那个 `openLogin`）
LOGIN_TITLE = "扫码登录"          # `:265` 那个 h2（B站这一档；斗鱼那一档是 `{名字}登录`）
LOGIN_WIN = "登录"                # `:1546` `inWindow ? "登录" : "扫码登录"`
LOGIN_REFRESH = "换一个二维码"     # `:271` / `:1547`
LOGIN_REFRESH_WIN = "重新打开登录窗口"  # `:1547` 斗鱼那一档同一颗按钮
LOGIN_CLOSE = "关闭"              # `:272`
LOGIN_LOGOUT = "退出登录"          # `:270`
LOGIN_NOTE = "登录以后能在 Evo 里看{name}的原画。登录信息只存在这台电脑上（加密保存），Evo 只用它向{name}要播放地址。"  # `:1548`
LOGIN_ASKING = "正在向{name}要二维码…"          # `:1503`
LOGIN_SCAN = "请用{name} App 扫码：打开手机{name} → 我的 → 扫一扫。"  # `:1504`
LOGIN_SCANNED = "扫到了，请在手机上点确认。"      # `:1487`
LOGIN_EXPIRED = "二维码过期了，换一个再扫。"      # `:1491`
LOGIN_FAILED = "登录没成功，换一个二维码再试。"   # `:1491`
LOGIN_NO_QR = "没要到二维码：{detail}"           # `:1501`
LOGIN_DONE = "已登录：{name}。播放器右下角可以选原画了。"  # `:1472`
QR_SIZE = 220                 # `:266` `<img … width="220" height="220">`
POLL_MS = 2000                # `:1489` `setTimeout(loginPoll, 2000)`)


def login_map():
    """`watch_page_data()["login"]` 的壳里版：`{平台: {"window": …}}`。

    `window: True` = 登录是可选的、在另开的小窗口里登录（斗鱼，`WINDOW_LOGINS`）；
    没有这一项的是扫码登录、登录了才用 Evo 自己的播放器（B站，`LOGINS`）。
    壳里没有 Flask 路由，`state` / `logout` 那两个网址就是模块自己的函数。"""
    from panel_esports import LOGINS, WINDOW_LOGINS

    out = {key: {"window": False} for key in LOGINS}
    out.update({key: {"window": True} for key in WINDOW_LOGINS})
    return out


def accounts_view():
    """`watch_page_data()["accounts"]`：`{平台: {"logged_in", "name"}}`。
    网页那边 `account(check=True)` 会向平台核对一次（网络、六小时一次）；壳里画页时问，
    不核对 —— 本机存着的那份就够画那颗按钮。"""
    from panel_esports import LOGINS, WINDOW_LOGINS

    out = {}
    for key, module in {**LOGINS, **WINDOW_LOGINS}.items():
        try:
            out[key] = module.account()
        except Exception:  # noqa: BLE001  存着的那份读不出来就当没登录
            out[key] = {"logged_in": False, "name": ""}
    return out


def live_view(event_id=None, solo=False, selected=None, status=None, custom_ids=None):
    """`panel_esports.watch()` / `.streamers()` 那两个路由的壳里版：给页面要的那一份。

    `roster()` 和 `member()` 都是纯数据（`member` 那三个 `url_for` 第 82 轮加了
    `has_app_context()` 那道缝），拿得到名单就画名单，拿不到就一份空的 ——
    壳里不抛，页面上写「没有名单」。

    第 132 轮：`custom_ids` 那一档是上游 #303 `custom_watch()` 路由（`panel_esports.py:1193`）
    的壳里版——名册按选中的 id 过滤（去重、认 `ID_RE`、跳「不直播」、≤ `CUSTOM_MAX`，
    `_custom_streamers()` 那个函数原样复用），event 是「自选多视角 · N 位」。"""
    import esports_data

    got = esports_data.get()["data"]
    if not got:
        view = W.watch_view([], teams=[], event={"name": "主播" if solo else CUSTOM_NAME if custom_ids is not None
                                                 else "赛事", "stage": "", "state": None,
                                                "mark": None}, solo=solo, selected=selected, status=status,
                            login=login_map(), accounts=accounts_view())
        if custom_ids is not None:
            view["custom"] = True
            view["custom_ids"] = [str(i) for i in custom_ids]
        return view
    if custom_ids is not None:
        # 上游 `custom_watch()` 那一档：`_custom_streamers()` 过滤（去重、`ID_RE`、
        # 跳 NO_STREAM、截 `CUSTOM_MAX`），event 照 `:1199` 那个「自选多视角 · N 位」
        import panel_esports

        picked = panel_esports._custom_streamers(got, ",".join(str(i) for i in custom_ids))
        members = [panel_esports.member(s, s.get("team", "")) for s in picked]
        ids = [m["id"] for m in members]
        view = W.watch_view(members, teams=[],
                            event={"name": CUSTOM_NAME, "stage": CUSTOM_STAGE.format(n=len(members)),
                                   "state": None, "mark": None},
                            solo=True, noun="主播",
                            selected=(selected if selected in ids else (ids[0] if ids else None)),
                            status=status, login=login_map(), accounts=accounts_view())
        view["custom"] = True
        view["custom_ids"] = ids
        return view
    if solo:
        import panel_esports

        streamers = esports_data.streamers(got)
        members = [panel_esports.member(s, s.get("team", "")) for s in streamers]
        login = login_map()
        accounts = accounts_view()
        if not selected:
            # 模板 1619–1624：还没选人时自动选谁。以前 `selected` 一路 None 传到页面，
            # `by_id[None]` 是空的 → 「登录斗鱼看原画」那颗按钮永远不露
            # 没人在播时 `auto_pick` 回 None（网页那边就是这样，按钮跟着不露）；
            # 壳里退到名单第一位 —— 主播名单一进来就有个选中的人，那颗按钮才在
            selected = (W.auto_pick(members, status or {}, (got.get("platforms") or {}), {}, accounts, login)
                        or (members[0].get("id") if members else None))
        return W.watch_view(members, teams=[], event={"name": "主播", "stage": "", "state": None, "mark": None},
                            solo=True, noun="主播", selected=selected, status=status,
                            login=login, accounts=accounts)
    import panel_esports

    event = esports_data.find_event(got, event_id) if event_id else None
    if event is None:
        # 壳里从主播名单进来时手上没有赛事 id（`open_watch(None)`）：拿赛程第一场，别整页空 ——
        # 网页那边 `/esports/<id>/watch` 永远带着一个 id
        events = got.get("events") or []
        event = events[0] if events else None
    if event is None:
        return W.watch_view([], teams=[], event={"name": "赛事", "stage": "", "state": None, "mark": None},
                            solo=False, selected=selected, status=status,
                            login=login_map(), accounts=accounts_view())
    teams = panel_esports.roster(got, event)
    ids = [player["id"] for team in teams for player in team["players"] if not player["off"]]
    return W.watch_view([player for team in teams for player in team["players"]], teams=teams,
                        event=panel_esports.view(event, __import__("datetime").datetime.now().astimezone()),
                        solo=False, noun="选手", selected=selected or (ids[0] if ids else None), status=status,
                        login=login_map(), accounts=accounts_view())


class LayoutSeg(_Themed, QWidget):
    """多屏那一排（模板 28–35 行）：单屏 / 双屏 / 三屏 / 四屏 / 四宫格。"""

    picked = Signal(int, bool)

    def __init__(self, parent=None, count=1, grid=False):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoWatchSeg")
        self._group = QButtonGroup(self)
        #: ⚠ 第 203 轮：web `esports_watch.html:41`/`:141` 那两档 role="group"
        #: aria-label="同时看几路直播"——壳里这一颗零读屏名
        self.setAccessibleName("同时看几路直播")
        self._group.setExclusive(True)
        self.buttons = {}
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        for index, (number, label, is_grid) in enumerate(LAYOUTS):
            one = QPushButton(label)
            one.setObjectName("evoWatchSegBtn")
            one.setCheckable(True)
            one.setProperty("_evo_hand_cursor", True)
            one.setCursor(Qt.CursorShape.PointingHandCursor)
            one.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            one.setAccessibleName(label)
            one.setChecked(number == count and is_grid == bool(grid))
            one.clicked.connect(lambda _c=False, n=number, g=is_grid: self._pick(n, g))
            self._group.addButton(one, index)
            self.buttons[(number, is_grid)] = one
            box.addWidget(one)

    def _pick(self, count, grid):
        self.picked.emit(count, grid)
        return count, grid

    def count(self):
        """现在选着哪一个：`按钮 → (数, 是不是四宫格)`。"""
        one = self._group.checkedButton()
        for key, button in self.buttons.items():
            if button is one:
                return key
        return 1, False

    def select(self, count, grid=False):
        want = (int(count or 1), bool(grid))
        button = self.buttons.get(want) or self.buttons.get((1, False))
        if button is not None:
            button.setChecked(True)
            #: ⚠ 第 265 轮：`esports_watch.html:42-46` `aria-pressed="true"`——网页
            #: 读屏念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
            for key, one in self.buttons.items():
                one.setAccessibleDescription("已按下" if one is button else "")
        return want

    def apply_theme(self):
        from qt_theme import colors as _colors

        got = _colors(THEME)
        for button in self.buttons.values():
            button.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {got['muted']}; "
                f"font-size: 12px; padding: 4px 8px; }}"
                f"QPushButton:checked {{ color: {got['nav_on_text']}; }}"
                f"QPushButton:focus {{ border: 1px solid {got['accent']}; border-radius: 4px; }}")
        return self


class SideRow(_Themed, QFrame):
    """右边名单里的一位（模板 380–430 那一档）：头像 / 第一个字 + 名字 + 平台房间号 + 在播状态。

    `off`（不开直播的）和没在播的都不能点 —— 网页那边 `disabled` 就是这个意思。"""

    picked = Signal(object)
    #: 第 132 轮：自选多视角那一档（`:153` 「右键可移出」）——`removed` 是**类级**声明
    #: （⚠ 挂 `__init__` 里 `Signal` 那个名字拿不到 `.connect`，铁律那一族），
    #: 页面建完名单才把 `removable` 置 True，右键弹一颗「移出多视角」
    removed = Signal(object)

    def __init__(self, parent=None, one=None, status=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoWatchRow")
        #: ⚠ 第 503 轮（Relogys 复审 ⑤）：keyPressEvent（:386）处理 ContextMenu/Shift+F10，
        #: 但行自己没 focusPolicy——纯键盘导航焦点落不到行上，菜单键永远开不了。
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._one = dict(one or {})
        self._status = dict(status or {})
        self.removable = False
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(8)
        self.avatar = QLabel(self._one.get("initial") or "?")
        self.avatar.setObjectName("evoWatchAvatar")
        self.avatar.setFixedWidth(26)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.avatar, 0)
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(1)
        self.name = QLabel(self._one.get("name") or "?")
        self.name.setObjectName("evoWatchName")
        mid.addWidget(self.name)
        self.note = QLabel("")
        self.note.setObjectName("evoWatchNote")
        mid.addWidget(self.note)
        box.addLayout(mid, 1)
        self.go = QPushButton("看")
        self.go.setObjectName("evoWatchGo")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.go.setProperty("_evo_hand_cursor", True)
        self.go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.go.setAccessibleName("放进这一格")
        self.go.clicked.connect(lambda: self.picked.emit(self._one))
        box.addWidget(self.go, 0)
        self.go.setVisible(False)
        self.set_player(one)
        self.set_status(status)

    def player(self):
        return self._one

    def live(self):
        """在播、不是「不直播」、有房间号 —— 三个都满足才点得开。"""
        return (self._status.get("state") == "live" and not self._one.get("off")
                and bool(self._one.get("room")))

    def set_player(self, one=None):
        if one is not None:
            self._one = dict(one or {})
            self.name.setText(self._one.get("name") or "?")
            self.avatar.setText(self._one.get("initial") or "?")
        return self._one

    def set_status(self, status=None):
        if status is not None:
            self._status = dict(status or {})
        on = self.live()
        title = str(self._status.get("title") or "")
        bits = [self._one.get("platform_name") or "", (self._one.get("room") or "")]
        if on:
            bits.append(title or "在播")
        elif self._one.get("off"):
            bits.append("不直播")
        self.note.setText(" · ".join(bit for bit in bits if bit))
        self.go.setVisible(on)
        self.setProperty("live", on)
        return on

    def _open_menu(self, pos):
        """第 132 轮的菜单 + 第 200 轮的键盘触发共用这一份：
        web `esports_watch.html:2150` 那个 keydown（ContextMenu 键 / Shift+F10）
        也走 openMenu——壳里以前只有右键（contextMenuEvent）一条路。"""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.setWindowTitle(CUSTOM_MENU)   # `:291` aria-label「备选主播操作」那一格
        menu.addAction(CUSTOM_REMOVE, lambda: self.removed.emit(self._one.get("id")))
        menu.exec(pos)

    def contextMenuEvent(self, event):
        """第 132 轮：自选多视角那一档的「右键可移出」（`:653` 那个 `setContextMenuPolicy`
        + 模板 `:153` 那句提示）。`removable` 没置上的行走 Qt 默认（什么都不弹）。"""
        if not self.removable:
            return QFrame.contextMenuEvent(event)
        self._open_menu(event.globalPos())
        return None

    def keyPressEvent(self, event):
        """第 200 轮：ContextMenu 键 / Shift+F10 弹同一个菜单（web :2150 那套）。
        位置照抄网页 openMenu 的 `rect.left + 24, rect.bottom - 4`。"""
        menu_key = (event.key() == Qt.Key.Key_Menu
                    or (event.key() == Qt.Key.Key_F10
                        and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)))
        if menu_key and self.removable:
            from PySide6.QtCore import QPoint  # noqa: PLC0415

            pos = self.mapToGlobal(QPoint(24, max(0, self.geometry().height() - 4)))
            self._open_menu(pos)
            event.accept()
            return
        QFrame.keyPressEvent(self, event)

    def apply_theme(self):
        from qt_theme import colors as _colors

        got = _colors(THEME)
        self.name.setStyleSheet(f"color: {got['text']}; font-size: 12px;")
        self.note.setStyleSheet(f"color: {got['muted']}; font-size: 11px;")
        self.avatar.setStyleSheet(f"color: {got['muted']}; font-size: 13px; background: {got['inset']};")
        return self


def qr_pixmap(text, size=QR_SIZE):
    """二维码画成一张 `QPixmap`（模板 `:266` 那个 220×220 的 `<img>`，白底 —— 扫码要）。

    ⚠ 用 `qr.matrix()` + `QPainter` 一格一格画，不用 `qr.svg()` + `QSvgRenderer`：
    后者要 `PySide6.QtSvg`（打包多一个 dll、offscreen 下还未必有 QtSvg 插件），
    而 `qr.matrix()` 是纯 Python、返回一行一行的 `True/False`。
    """
    from PySide6.QtGui import QBrush, QColor, QPixmap
    from PySide6.QtCore import QPointF, QRectF

    import qr

    grid = qr.matrix(text)
    count = len(grid) or 1
    step = max(1, size // (count + 8))          # 四周留 4 格白边（`qr.svg` 那个 border=4）
    side = step * (count + 8)
    image = QPixmap(side, side)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor("#000000")))
    for row, cells in enumerate(grid):
        for col, dark in enumerate(cells):
            if dark:
                painter.drawRect(QRectF(QPointF((col + 4) * step, (row + 4) * step), QPointF(step, step)))
    painter.end()
    return image


class QrLoginDialog(QDialog):
    """`:263-274` 那个 `#login-dialog`：平台的扫码登录（现在只有 B站；`panel_esports.LOGINS`）。

    网页那边 `openLogin()`（`:1542`）：标题 `{名字}扫码登录`、下面那句说明、一颗二维码、
    一颗状态行、三颗按钮（退出登录 / 换一个二维码 / 关闭）。二维码是 **Evo 的后台**向平台要来、
    自己画的（`bili_login.start()` + `qr.matrix()`），登录信息只存在这台电脑上、不交给页面。

    每 `POLL_MS` 毫秒问一次扫了没有（`:1476 loginPoll`）：`waiting` 继续等、`scanned` 换一句、
    `ok` 就写「已登录：…」、`expired` / `error` 给一颗「换一个二维码」。

    ⚠ 三颗按钮**发信号到页面那侧接**（铁律：确认框发信号、页面接 —— 免得 `qt_dead` 逐颗按
    那一轮被真模态框卡住），`show()` 不用 `exec()`。
    为什么放在这一支、不放 `qt_login.py`：那一支是**斗鱼登录窗口**（Cookie 那一档），
    这一只是扫码；两件事没有共用。
    """

    asked_refresh = Signal()
    asked_logout = Signal()
    asked_close = Signal()

    def __init__(self, parent=None, platform="bilibili", name="B站"):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self._platform = platform
        self._name = name or "B站"
        self._key = ""
        self.setObjectName("evoQrLogin")
        self.setWindowTitle(f"{self._name}{LOGIN_TITLE}")
        self.setModal(False)          # ⚠ 非模态（同上：不卡住逐颗按那一轮）
        self.setFixedWidth(320)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(10)
        self.title = QLabel(f"{self._name}{LOGIN_TITLE}")
        self.title.setObjectName("evoDialogTitle")
        box.addWidget(self.title)
        self.qr = QLabel()
        self.qr.setObjectName("evoLoginQr")
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setAccessibleName("登录二维码")
        self.qr.setFixedSize(QR_SIZE, QR_SIZE)
        self.qr.setVisible(False)
        box.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignHCenter)
        self.status = QLabel("")
        self.status.setObjectName("evoLoginStatus")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.note = QLabel(LOGIN_NOTE.format(name=self._name))
        self.note.setObjectName("evoLoNote")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        bar = QHBoxLayout()
        self.logout = QPushButton(LOGIN_LOGOUT)
        self.logout.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.logout.setProperty("_evo_hand_cursor", True)
        self.logout.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logout.clicked.connect(self.asked_logout.emit)
        self.logout.setVisible(False)
        bar.addWidget(self.logout)
        bar.addStretch(1)
        self.refresh = QPushButton(LOGIN_REFRESH)
        self.refresh.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.refresh.setProperty("_evo_hand_cursor", True)
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.clicked.connect(self.asked_refresh.emit)
        self.refresh.setVisible(False)
        bar.addWidget(self.refresh)
        self.close_button = QPushButton(LOGIN_CLOSE)
        self.close_button.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_button.setProperty("_evo_hand_cursor", True)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.asked_close.emit)
        bar.addWidget(self.close_button)
        box.addLayout(bar)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)

    # ---------- 三颗按钮那一半 ----------
    def say(self, text, qr=False, refresh=False, logout=False):
        """`:1465-1471` 那个 `loginShow(text, opts)`。"""
        self.status.setText(text)
        self.qr.setVisible(bool(qr))
        self.refresh.setVisible(bool(refresh))
        self.logout.setVisible(bool(logout))
        return text

    def ask_qr(self):
        """`:1496 loginQr`：向平台要一个二维码，画出来，开始每 2 秒问一次。"""
        import panel_esports

        self._key = ""
        self.say(LOGIN_ASKING.format(name=self._name))
        module = panel_esports.LOGINS.get(self._platform)
        if module is None:
            self.say(LOGIN_NO_QR.format(detail="这个平台没有扫码登录"))
            self.refresh.setVisible(True)
            return False
        try:
            found = module.start()
        except Exception as error:  # noqa: BLE001  平台那边的错、二维码内容太长画不下：给一颗「换一个」
            self.say(LOGIN_NO_QR.format(detail=error))
            self.refresh.setVisible(True)
            return False
        if not found:
            self.say(LOGIN_NO_QR.format(detail="这个平台没有扫码登录"))
            self.refresh.setVisible(True)
            return False
        self._key = found.get("key") or ""
        self.qr.setPixmap(qr_pixmap(found.get("url") or ""))
        self.say(LOGIN_SCAN.format(name=self._name), qr=True)
        self._timer.start()
        return True

    def poll(self):
        """`:1476 loginPoll`：扫了没有。"""
        import panel_esports

        module = panel_esports.LOGINS.get(self._platform)
        if not self._key or module is None:
            return ""
        try:
            found = module.poll(self._key)
        except Exception:  # noqa: BLE001  问一次没问成就下一轮再问（网页那边 catch 里也是 setTimeout）
            return ""
        state = found.get("state")
        if state == "ok":
            self._timer.stop()
            self._key = ""
            self.say(LOGIN_DONE.format(name=found.get("name") or f"{self._name}用户"), logout=True)
        elif state == "scanned":
            self.say(LOGIN_SCANNED, qr=True)
        elif state in ("expired", "error"):
            self._timer.stop()
            self._key = ""
            self.say(LOGIN_EXPIRED if state == "expired" else LOGIN_FAILED, refresh=True)
        return state

    def done_logged_in(self, name):
        """页面那侧知道登录好了（`asked_logout` 之外那一档：窗口登录回来也走这里）。"""
        self._timer.stop()
        return self.say(LOGIN_DONE.format(name=name or f"{self._name}用户"), logout=True)

    def key(self):
        return self._key

    def apply_theme(self):
        from qt_theme import colors as _colors

        colors = _colors(THEME)
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.status.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        return self


class TeamBlock(_Themed, QWidget):
    """右边那一栏里的一队（主播那一版 `solo` 不分队，就一块）。"""

    picked = Signal(object)
    #: 第 132 轮：行里那颗「移出多视角」（只转发，摘行的活是页面的）
    row_removed = Signal(object)

    def __init__(self, parent=None, team=None):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoWatchTeam")
        self.title = QLabel(team.get("name") or "" if isinstance(team, dict) else "")
        self.title.setObjectName("evoWatchTeamTitle")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        #: 第 136 轮：`:185` / `:238` summary 里那枚 `.watch-team-live`（「N 路在播」/
        #: 「没在播」那个）——队名一行、徽标靠右。主播那一支（solo，`team` 不是 dict）
        #: 模板那边没有这一格（`:185` 在 `{% if team_count %}` 里面），不建
        self.live_tag = None
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        head.addWidget(self.title)
        head.addStretch(1)
        if isinstance(team, dict):
            self.live_tag = QLabel("…")
            self.live_tag.setObjectName("evoWatchTeamLive")
            head.addWidget(self.live_tag)
        outer.addLayout(head)
        self.box = QVBoxLayout()
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(1)
        outer.addLayout(self.box)
        self.rows = {}
        # 第 135 轮：`:262` 主舞台那一支（`team.main`）才有「没开播的 N 路」折叠按钮
        # ——挂在 box 最底下，行都插在它前面（`add` 那边 `insertWidget`）
        self.main = bool(isinstance(team, dict) and team.get("main"))
        self.main_open = False
        self.more = None
        if self.main:
            self.more = QPushButton(MORE_CLOSED.format(n=0))
            self.more.setObjectName("evoWatchMore")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.more.setProperty("_evo_hand_cursor", True)
            self.more.setCursor(Qt.CursorShape.PointingHandCursor)
            self.more.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.more.setCheckable(True)   # `aria-expanded` 那一格（`:577`）
            self.more.setVisible(False)
            self.more.clicked.connect(self._more_clicked)
            self.box.addWidget(self.more)
        # 模板 `:234`：`{% else %}<p class="watch-empty">名单里还没有这支队的选手</p>{% endfor %}`
        # —— 这一队的 `players` 是空的（赛程文件里只写了队名）就露这句
        self.empty = QLabel(TEAM_EMPTY)
        self.empty.setObjectName("evoWatchEmpty")
        self.empty.setWordWrap(True)
        self.empty.setVisible(False)
        outer.addWidget(self.empty)
        #: `apply_fold` 收着的「查过谁在播没有」（网页 `!!st.status` 那一半判据）
        self._status_known = False

    def add(self, one, status=None):
        row = SideRow(self, one, status)
        row.picked.connect(self.picked.emit)
        row.removed.connect(self.row_removed.emit)
        if self.more is not None:
            self.box.insertWidget(self.box.count() - 1, row)   # more 按钮钉在最后一行
        else:
            self.box.addWidget(row)
        self.rows[one.get("id")] = row
        return row

    def _more_clicked(self):
        self.main_open = not self.main_open
        self.apply_fold()
        return self.main_open

    def apply_fold(self, status_known=None):
        """`:556-577` 主舞台那一段的壳版：在播的排前面（稳定序、原顺序垫底）、多于
        `MAIN_FOLD` 路时没开播的收起来；more 按钮跟着露/藏、换文案。
        `status_known` = 网页 `!!st.status`（还没查到谁在播时前几路照列、按钮不露）。
        非主舞台那一支没有 more（主播/自选那块），但 summary 徽标要刷——所以早转
        放在 `refresh_live_tag` **后面**（第 136 轮）。"""
        if status_known is not None:
            self._status_known = bool(status_known)
        self.refresh_live_tag()
        if self.more is None:
            return False
        rows = sorted(self.rows.values(), key=lambda row: 0 if row.live() else 1)
        while self.box.count() > 1:      # 最后一格是 more，行全摘下来按新序重插
            self.box.takeAt(0)
        fold = len(rows) > MAIN_FOLD
        for i, row in enumerate(rows):
            self.box.insertWidget(i, row)
            #: `:567` `row.hidden = fold && !on && !st.mainOpen && (!!st.status || i >= MAIN_FOLD)`
            #: ——排前面头 MAIN_FOLD 条照列，后面的没开播的收起来
            row.setVisible(not (fold and not row.live() and not self.main_open
                                and (self._status_known or i >= MAIN_FOLD)))
        quiet = sum(1 for row in rows if not row.live())
        self.more.setChecked(self.main_open)
        self.more.setText((MORE_OPEN if self.main_open else MORE_CLOSED).format(n=quiet))
        #: `:575` `more.hidden = !fold || !st.status || quiet === 0`
        self.more.setVisible(fold and self._status_known and quiet > 0)
        self.refresh_live_tag()
        return self.more.isVisible()

    def refresh_live_tag(self):
        """`:548-553` summary 那枚徽标：没查到谁在播写「…」、有人写「N 路在播」/
        「N 人在播」、一个没有写「没在播」/「没人在播」。红点那一格（`.on` 时
        `--bad` 色）壳里一格 label QSS 分不了两色——整条用 `--bad`（`:312` 那条
        注释的口径：浅色下 `--accent` 不到 4.5:1，`.on` 用的就是 `--bad`），
        没在播那档 `apply_theme` 里换回 `--muted`。`partialSeed` 那个细节
        （部分种子时 0 也写「…」）不搬：壳里 status 一把全到，没有部分种子那一态。"""
        if self.live_tag is None:
            return
        n = self.live_count()
        if not self._status_known:
            self.live_tag.setText("…")
        elif n > 0:
            self.live_tag.setText((LIVE_TAG_MAIN if self.main else LIVE_TAG_TEAM).format(n=n))
        else:
            self.live_tag.setText(LIVE_TAG_MAIN_OFF if self.main else LIVE_TAG_TEAM_OFF)
        #: ⚠ 第 143 轮（复审第 7 轮问题 2）：颜色原来只在 `apply_theme` 里上——
        #: `set_status` 让在播人数 0↔>0 翻过去时没人再调 apply_theme，文字变了颜色
        #: 停在旧档。上色抽出来这儿跟着刷
        self._paint_tag()
        #: ⚠ 第 411 轮复核（Relogys review 5053239370）：在播人数 0↔>0 翻过去时颜色
        #: 不跟着变——第 143 轮（复审第 7 轮问题 2）已补这行 `_paint_tag()`，上色抽出来
        #: 跟着刷。`apply_theme` 和 `refresh_live_tag` 都走它。闸门 425 ✅ 绿。

    def _paint_tag(self):
        """徽标上色那一小截（`:311-312` 的口径）：有人直播（`.on`）整条 `--bad`、
        其余 `--muted`。`refresh_live_tag` 和 `apply_theme` 都走它。"""
        from qt_theme import colors as _colors

        if self.live_tag is None:
            return
        got = _colors(THEME)
        color = got["bad"] if (self._status_known and self.live_count() > 0) else got["muted"]
        self.live_tag.setStyleSheet(f"color: {color}; font-size: 12px; padding: 6px 8px 2px 0;")

    def remove(self, pid):
        """第 132 轮：「移出多视角」摘掉一行（网页那边 `customIds`  splice 之后重画
        roster 那一支）。摘完 `set_empty` 跟着刷——空了露那句「名单里还没有」。"""
        row = self.rows.pop(pid, None)
        if row is None:
            return False
        for i in range(self.box.count()):
            item = self.box.itemAt(i)
            if item is not None and item.widget() is row:
                self.box.takeAt(i)
                break
        row.setParent(None)
        row.deleteLater()
        self.set_empty(True)
        self.apply_fold()      # 摘掉一行「没开播的」之后 N 和露/藏跟着重算
        return True

    def set_status(self, pid, status):
        row = self.rows.get(pid)
        #: ⚠ 第 143 轮：回包里没这个 pid = 「没在播」（网页 `st.status[pid]` undefined
        #: 即假）——`row.set_status(None)` 那 None 的口径是「不动」，可页面那个循环
        #: 是拿 `got.get(pid)` 给**每一行**都递一遍的，查回来的那一把没在名单里的
        #: 行会被「不动」按在旧档（全下线翻不成没在播）→ 这里 None 换成 `{}`。
        #: 排序/折叠不用这儿管：页面 set_status 收完尾对每块 `apply_fold(True)`
        ok = row.set_status({} if status is None else status) if row is not None else False
        if ok:
            self.apply_fold()   # 在播翻落点：排序和折叠都要重算
        return ok

    def live_count(self):
        return sum(1 for row in self.rows.values() if row.live())

    def set_empty(self, empty=None):
        """这一队有没有人（`:234` 那句跟着露 / 藏）。"""
        self.empty.setVisible(bool(empty) and not self.rows)
        return self.empty.isVisible()

    def apply_theme(self):
        from qt_theme import colors as _colors

        got = _colors(THEME)
        self.title.setStyleSheet(f"color: {got['muted']}; font-size: 11px; padding: 6px 8px 2px 8px;")
        self._paint_tag()      # `:311-312` 那个口径抽出去了（第 143 轮）
        for row in self.rows.values():
            row.apply_theme()
        return self


class EsportsWatchPage(_Themed, QWidget):
    """整页。`asked_back` → `qt_app` 切回电竞页。

    ⚠ 第 450 轮复查（P2 aria-label 面）：`esports_watch.html` 8 条 aria-label 壳侧对账——
    同时看几路直播（:41/:141 → LayoutSeg :234 + :247）· 多屏全屏（:48 → watch-wall-full
    顶着）· 侧栏开关（:53 → watch-side-toggle）· 筛选主播/队伍（:161/:166 → :1150/:1154）·
    移出（:206 → watch-row-rm 顶着）· 备选主播操作（:291 → watch-menu 顶着）——壳侧
    accessibleName 全顶着，读屏念名字（aria-label 等价）。
    accessibleName 全顶着，读屏念名字（aria-label 等价）。

    ⚠ 第 496 轮复查（P3 menuitem 面）：`esports_watch.html:292` 1 条 role="menuitem"——
    移出备选（:292 watch-menu-item → :376 QMenu.addAction(CUSTOM_REMOVE) 顶着，QMenu 原生
    菜单读屏自带 role=menuitem）——壳侧 QMenu 顶着，纯记录收口。
    """
    asked_back = Signal()
    asked_status = Signal()
    #: 主播名单最下面那颗「没找到你的爱播？」（模板 `:246`，`:244` 那句注释：点了是推荐主播的弹窗）。
    #: ⚠ 页面级信号（铁律 3）：宿主接在窗口那一层；页面自己那份 `qt_recommend.open_dialog()`
    #: 是 `show()` 不是 `exec()`，非模态 —— `qt_dead` / `run_all` 逐颗按的时候不会被它堵死
    asked_recommend = Signal()
    #: `:1688` 整块多屏一起全屏（宿主也可以自己接）
    asked_wall_full = Signal(bool)
    #: `:53-60` 那条横幅上两颗：`继续看` / `关闭直播`（关闭 = 退出这一页回电竞页）
    asked_apex = Signal(bool)

    def __init__(self, parent=None, data=None, solo=False, event_id=None):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoWatchPage")
        self._data = data or W.watch_view([], solo=solo)
        self._solo = bool(solo)
        self._event_id = event_id
        #: 第 132 轮：自选多视角那一档（`live_view(custom_ids=…)` 给的 `custom` / `custom_ids`）
        self._custom = bool(self._data.get("custom"))
        self._custom_ids = [str(i) for i in (self._data.get("custom_ids") or [])]
        self._side_open = W.side_open(None, True)
        noun = self._data.get("noun") or "选手"

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)
        root.addLayout(self._head(noun))

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        stage_holder = QWidget()
        stage_box = QVBoxLayout(stage_holder)
        stage_box.setContentsMargins(0, 0, 0, 0)
        stage_box.setSpacing(8)
        #: `:53-60` 那条（⚠ 网页是 JS 检测到 Apex 开着才露；壳里由宿主 `set_apex(True)`）
        self.apex = QWidget(stage_holder)
        self.apex.setObjectName("evoWatchApex")
        apex_box = QHBoxLayout(self.apex)
        apex_box.setContentsMargins(10, 6, 10, 6)
        apex_box.setSpacing(8)
        self.apex_text = QLabel(APEX_TEXT)
        self.apex_text.setObjectName("evoWatchApexText")
        apex_box.addWidget(self.apex_text, 1)
        self.apex_keep = QPushButton(APEX_KEEP)
        self.apex_keep.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.apex_keep.setProperty("_evo_hand_cursor", True)
        self.apex_keep.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apex_keep.clicked.connect(lambda: self.asked_apex.emit(False))
        self.apex_close = QPushButton(APEX_CLOSE)
        self.apex_close.setObjectName("evoWatchApexClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.apex_close.setProperty("_evo_hand_cursor", True)
        self.apex_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apex_close.clicked.connect(lambda: self.asked_apex.emit(True))
        apex_box.addWidget(self.apex_keep, 0)
        apex_box.addWidget(self.apex_close, 0)
        self.apex.setVisible(False)
        stage_box.addWidget(self.apex, 0)
        self.stage = StageBox(stage_holder)
        stage_box.addWidget(self.stage, 1)
        # ⚠ 第 116 轮补的（模板 `:96-107`）：正在看的那一位下面那三颗 —— 发弹幕、送礼物、
        # 去平台看，三颗都是**用系统浏览器打开这位主播的直播间**（发弹幕和送礼物要登录平台，
        # 玩家一般在浏览器里登录过）。壳里以前一颗都没有：三颗按钮的 href 是 JS 填的，
        # `qt_copy` 只报出「给主播送礼物」那一条（另两颗在 `panel_esports.py` 里有同样的字，
        # 干草堆是整个 `code/*.py` → 那两条被 Flask 那一支「替」上了）
        links = QHBoxLayout()
        links.setContentsMargins(0, 0, 0, 0)
        links.setSpacing(8)
        self.links = {}
        for kind, text in (("danmu", DANMU_LINK), ("gift", GIFT_LINK), ("go", GO_LINK)):
            one = QPushButton(text)
            one.setObjectName("evoWatchLink")
            one.setProperty("_evo_hand_cursor", True)
            one.setCursor(Qt.CursorShape.PointingHandCursor)
            one.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            one.clicked.connect(lambda _=False, which=kind: self._open_link(which))
            one.setVisible(False)
            links.addWidget(one)
            self.links[kind] = one
        links.addStretch(1)
        #: `:113-117` 靠右那一颗（模板 `watch-wall-row` 就在这一排下面）
        self.wall_full = QPushButton(WALL_FULL)
        self.wall_full.setObjectName("evoWatchWall")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.wall_full.setProperty("_evo_hand_cursor", True)
        self.wall_full.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wall_full.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.wall_full.clicked.connect(self.toggle_wall_full)
        self.wall_full.setVisible(False)
        links.addWidget(self.wall_full, 0)
        stage_box.addLayout(links)
        self.hint = QLabel(EMPTY_TEXT.format(noun=noun))
        self.hint.setObjectName("evoWatchHint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stage_box.addWidget(self.hint)
        body.addWidget(stage_holder, 1)

        self.side = QScrollArea()
        self.side.setObjectName("evoWatchSide")
        self.side.setWidgetResizable(True)
        self.side.setFixedWidth(SIDE_WIDTH)
        side_host = QWidget()
        self.side_box = QVBoxLayout(side_host)
        self.side_box.setContentsMargins(0, 0, 0, 0)
        self.side_box.setSpacing(6)
        self.side_box.addStretch(1)
        self.side.setWidget(side_host)
        body.addWidget(self.side, 0)
        root.addLayout(body, 1)

        attach_watch_stage(self, self.stage)
        self.set_data(self._data)

        self._timer = QTimer(self)
        self._timer.setInterval(STATUS_MS)
        self._timer.timeout.connect(self._poll)

    # ---------- 顶上那一行 ----------
    def _head(self, noun):
        out = QVBoxLayout()
        out.setContentsMargins(0, 0, 0, 0)
        out.setSpacing(6)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.back = QPushButton("← 电竞")
        self.back.setObjectName("evoWatchBack")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.back.setProperty("_evo_hand_cursor", True)
        self.back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.back.setAccessibleName("回电竞")
        self.back.clicked.connect(self.asked_back.emit)
        top.addWidget(self.back, 0)
        self.title = QLabel(self._data.get("event", {}).get("name") or "")
        self.title.setObjectName("evoWatchTitle")
        top.addWidget(self.title, 1)
        self.mark = QLabel("")
        self.mark.setObjectName("evoWatchMark")
        top.addWidget(self.mark, 0)
        # 「登录斗鱼看原画」（模板 99 那个 `#watch-login`、832–841 那句字、1542 那个 `openLogin`）：
        # 第 83 轮量到 `qt_login.LoginDialog` 是孤儿 —— 这颗按钮全仓库没有建过
        self.login = QPushButton("")
        self.login.setObjectName("evoWatchLogin")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.login.setProperty("_evo_hand_cursor", True)
        self.login.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.login.clicked.connect(self._ask_login)
        top.addWidget(self.login, 0)
        self.login.setVisible(False)
        self.seg = LayoutSeg(self, self._data.get("layout", 1), self._data.get("grid", False))
        # ⚠ 不叫 `set_layout`：`QWidget.setLayout` 是虚函数，同名就把它盖了
        # （第 32 条坑那一类：`go_button` 盖 `QDialog.done` 那次）
        self.seg.picked.connect(self.set_screen)
        top.addWidget(self.seg, 0)
        self.side_toggle = IconBtn("close", "收起右边的" + noun, self)
        self.side_toggle.setCheckable(True)
        self.side_toggle.setChecked(self._side_open)
        self.side_toggle.clicked.connect(self._toggle_side)
        #: ⚠ 第 330 轮：`esports_watch.html:53` watch-side-toggle `aria-controls="watch-side"`
        #: ——网页读屏念「控制 侧栏」。壳里 side_toggle 是 IconBtn，
        #: 补 accessibleDescription（controls 等价，285-289 已收，这条是复查）
        #: ⚠ 第 335 轮复查：`esports_watch.html:53` aria-expanded
        #: ——网页读屏念「已展开/已收起」。壳里 side_toggle 补 accessibleDescription
        #: （expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        self.side_toggle.setAccessibleDescription("控制 侧栏，点击展开或收起")
        top.addWidget(self.side_toggle, 0)
        out.addLayout(top)
        return out

    # ---------- 数据 ----------
    def data(self):
        return self._data

    def set_data(self, data):
        self._data = data or self._data
        got = self._data
        #: 第 132 轮：宿主重发一份视图（换名册那条路）时 custom 那两个键跟着刷
        self._custom = bool(got.get("custom"))
        self._custom_ids = [str(i) for i in (got.get("custom_ids") or [])]
        event = got.get("event") or {}
        self.title.setText(event.get("name") or "")
        state = event.get("state")
        self.mark.setText(str(event.get("mark") or ("进行中" if state == "live" else "")))
        self.seg.select(got.get("layout", 1), got.get("grid", False))
        self.stage.set_layout(got.get("layout", 1), got.get("grid", False))
        self._layout = (int(got.get("layout", 1) or 1), bool(got.get("grid", False)))
        self._set_login(got)
        self._fill_links(got)
        self._fill_side(got)
        self.set_side(self._side_open)
        return self

    def _fill_links(self, data):
        """`:96-107` 那三颗：选中那位有直播间地址才露（没名单、或者那位 `url` 是空的就没有）。"""
        player = (data.get("by_id") or {}).get(data.get("selected")) or {}
        url = str(player.get("url") or "")
        self._link_player = player
        for one in self.links.values():
            one.setVisible(bool(url))
        self._sync_wall()
        return len(url)

    def _sync_wall(self):
        """`:112` 「只在多屏时有」—— `_fill_links()` 和 `set_screen()` 两处都要喊。"""
        self.wall_full.setVisible(self.stage.count() > 1)
        return self.stage.count() > 1

    def link_url(self, kind="go"):
        """这一颗要用哪个地址（测试和 `_open_link` 都用它）。"""
        return str((getattr(self, "_link_player", {}) or {}).get("url") or "")

    def _open_link(self, kind="go"):
        """模板 `:1556` 那三颗 `<a target="_blank">`：壳里是系统浏览器（原则 1：只看不动，
        不在这个窗口里打开平台网页）。"""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        url = self.link_url(kind)
        if not url:
            return False
        self._opened = url
        return bool(QDesktopServices.openUrl(QUrl(url)))

    def toggle_wall_full(self, on=None):
        """`:1686-1691`：整块多屏一起全屏（格子的摆法不变）。

        网页是 `document.fullscreenElement` 那一档：已经在里面就 `exitFullscreen()`，
        不在里面且 `multi()` 才 `requestFullscreen()`。壳里就 `StageBox` 自己那个
        `showFullScreen()`（`:923` 那个 `toggle_full` 是**一格**的，别混）。
        全屏时右边那一栏滑出来换人是宿主的事（`asked_wall_full` 发出去给窗口）。"""
        want = self.stage.isFullScreen() if on is None else bool(on)
        if want:
            self.stage.showFullScreen()
        else:
            self.stage.showNormal()
        self.asked_wall_full.emit(want)
        return want

    def set_apex(self, on=True):
        """`:53-60` 那条横幅：Apex 开着的时候露出来（`:57` 那句字 + 两颗按钮）。"""
        self.apex.setVisible(bool(on))
        return bool(on)

    def _set_login(self, data):
        """选中那位的平台要登录才能看原画时才有这颗按钮（模板 832–841）。"""
        player = (data.get("by_id") or {}).get(data.get("selected")) or {}
        platform = str(player.get("platform") or "")
        self._login_platform = platform
        self._login_player = player
        if platform not in (data.get("login") or {}):
            self.login.setVisible(False)
            return self
        account = (data.get("accounts") or {}).get(platform) or {}
        name = str(player.get("platform_name") or platform)
        done = bool(account.get("logged_in"))
        self.login.setText((name + "：" + (account.get("name") or "已登录")) if done
                           else "登录" + name + "看原画")
        self.login.setToolTip(("已经登录" + name + "，点开可以退出登录") if done else
                              name + "不登录最高只有蓝光4M（30 帧），登录以后能看原画（主播推 60 帧就是 60 帧）")
        self.login.setAccessibleName(self.login.toolTip())
        self.login.setVisible(True)
        return self

    def _ask_login_dialog(self, platform, name):
        """`:1542 openLogin` 那一支的壳里版：扫码那一档（`LOGINS`，现在只有 B站）。

        斗鱼那一档是 `WINDOW_LOGINS` —— 另开一个 `qt_login.LoginDialog`（Cookie 登录），
        走下面 `_ask_login` 那条老路。
        """
        import panel_esports

        if platform not in (panel_esports.LOGINS or {}):
            return self._ask_login()
        dialog = QrLoginDialog(self, platform, name or platform)
        dialog.asked_refresh.connect(lambda: self._login_refresh(dialog))
        dialog.asked_logout.connect(lambda: self._login_logout(platform))
        dialog.asked_close.connect(dialog.close)
        self._login_dialog = dialog
        dialog.show()
        dialog.ask_qr()
        return dialog

    def _login_refresh(self, dialog):
        """`:1553` 那颗「换一个二维码」。"""
        return dialog.ask_qr()

    def _login_logout(self, platform):
        """`:1554` 那颗「退出登录」：删本机那份；B站还会告诉平台让这次登录失效。"""
        import panel_esports

        module = (panel_esports.LOGINS.get(platform)) or {}
        module.logout()
        dialog = getattr(self, "_login_dialog", None)
        if dialog is not None:
            dialog.close()
        got = dict(self._data)
        got["accounts"] = {**(got.get("accounts") or {}), platform: {"logged_in": False, "name": ""}}
        self.set_data(got)
        return platform

    def _ask_login(self):
        """模板 1542 那个 `openLogin`：斗鱼是**登录窗口**那一档（`WINDOW_LOGINS`），
        壳里就是 `qt_login.open_login` + 一个 `saver` —— 没有面板可以 POST，
        登录好了 `douyu_login.save` 直接加密存到 `evo.db` 旁边那个文件。"""
        import qt_login
        from panel_esports import WINDOW_LOGINS

        platform = getattr(self, "_login_platform", "")
        if not platform:
            # 这一页是骨架时代建的（`data=None` → 空名单）：现取一份再问
            self.set_data(live_view(solo=self._solo, event_id=self._event_id))
            platform = getattr(self, "_login_platform", "")
        # 兜底挑**有登录窗口**那一档（斗鱼）：名单第一位可能是 Twitch / 抖音（扫码那一档），
        # 壳里那些只能回网页登录
        windows = {key for key, one in (self._data.get("login") or {}).items() if one.get("window")}
        if platform not in windows:
            platform = next(iter(windows), "")
        module = WINDOW_LOGINS.get(platform)
        if not platform or module is None:
            self.hint.setText("这个平台没有登录窗口（只有斗鱼有），回网页那边扫码登录。")
            return False
        player = getattr(self, "_login_player", {}) or {}
        result = qt_login.open_login(self, platform, "", saver=lambda text: module.save(text)["ok"])
        if not result.get("ok"):
            self.hint.setText(f"打不开{platform}的登录窗口（config/watch.json 里那一档没配全）。")
            return False
        self.hint.setText(f"登录{player.get('platform_name') or platform}好了以后原画就能看了。")
        return True

    def _fill_side(self, data):
        status = data.get("status") or {}
        # ⚠ 上一轮那颗「没找到你的爱播？」也在这个圈里被摘下来（`takeAt` + `setParent(None)`）——
        # 它跟着名单一起重摆，`self.suggest` 下面重新建一颗
        while self.side_box.count():
            item = self.side_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.suggest = None
        self.teams = {}
        teams = data.get("teams") or []
        #: ⚠ 第 204 轮：`:161` / `:166` 两颗 `.watch-seg` —— solo 那一颗「全部 N 位 /
        #: 在播的」（aria 筛选主播），队伍那一颗「全部 N 支 / 有人在播的」（aria 筛选队伍）。
        #: 第 203 轮给队伍包名字时标成「筛选主播」（注释还指着 solo 分支前的老行号
        #: `:160-163`）；solo 那颗壳里**整颗没有**。这轮一起修：两颗共用一套接线，
        #: 字和读屏名按分支给
        self.filter_live = False
        solo = self._solo
        players = data.get("players") or []
        if (solo and players) or (not solo and teams):
            seg = QHBoxLayout()
            seg.setContentsMargins(0, 0, 0, 0)
            seg.setSpacing(2)
            #: QHBoxLayout 没有名字，包一层带读屏名的 QWidget（web role="group"）
            seg_host = QWidget()
            seg_host.setLayout(seg)
            if solo:
                seg_host.setAccessibleName("筛选主播")
                count, word = len(players), " 位"
                live_text = "在播的"
            else:
                seg_host.setAccessibleName("筛选队伍")
                count, word = len(teams), " 支"
                live_text = FILTER_LIVE
            self.filter_all = QPushButton(FILTER_ALL + " " + str(count) + word)
            self.filter_live_button = QPushButton(live_text)
            for one in (self.filter_all, self.filter_live_button):
                one.setObjectName("evoWatchFilter")
                one.setCheckable(True)
                one.setProperty("_evo_hand_cursor", True)
                one.setCursor(Qt.CursorShape.PointingHandCursor)
                one.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                seg.addWidget(one)
            seg.addStretch(1)
            self.filter_all.setChecked(True)
            self.filter_all.clicked.connect(lambda: self.set_filter(False))
            self.filter_live_button.clicked.connect(lambda: self.set_filter(True))
            self.side_box.addWidget(seg_host)
        if self._solo or not teams:
            block = TeamBlock(self)
            self.side_box.addWidget(block)
            self.teams["all"] = block
            #: ⚠ 第 153 轮：`:150` / `:156` 那两个 h2 —— 块级标题原来永远是空串
            block.title.setText(CUSTOM_TITLE if self._custom else (SOLO_TITLE if self._solo else TEAM_TITLE))
            #: ⚠ 第 148 轮（PR #297 评审）：块级 `picked` 原来零消费者——行转发到块
            #: 就断在半空，页面 `pick` 收到 0 次（组控件明明转发 1 次）
            block.picked.connect(self.pick)
            for one in data.get("players") or []:
                block.add(one, status.get(one.get("id")))
            if self._custom:
                # 第 132 轮：「右键可移出」（`:148-153` 那一格）+ 行级右键菜单
                self.custom_hint = QLabel(CUSTOM_HINT)
                self.custom_hint.setObjectName("evoWatchCustomHint")
                self.side_box.insertWidget(0, self.custom_hint)
                block.row_removed.connect(self._remove_pick)
                for row in block.rows.values():
                    row.removable = True
        else:
            for team in teams:
                block = TeamBlock(self, team)   # 第 135 轮：`team` 要递进去（`main` 那一格）
                self.side_box.addWidget(block)
                self.teams[team.get("key") or team.get("name")] = block
                block.picked.connect(self.pick)  # ⚠ 第 148 轮：同 solo 那一支，块级 picked 原来没人接
                for one in team.get("players") or []:
                    block.add(one, status.get(one.get("id")))
                # 模板 `:234`：这一队名单上一个人都没有 → 「名单里还没有这支队的选手」
                # （第 116 轮补的；主播那一支（上面那个 `all` 块）没有队名那一层，不露这句）
                block.set_empty(True)
        #: 第 135 轮：主舞台「没开播的 N 路」。⚠ 必须排在 `apply_filter` **后面** ——
        #: filter 那一刷会按筛选把行逐个 `setVisible`，排前面它会把折好的又全露出来
        #: （第 135 轮头一遍就栽在这：fold_checks 两条红，probe 出来 p2 全 visible）
        self.apply_filter()
        for block in self.teams.values():
            block.apply_fold(bool(status))
        # `:245-247`：主播名单最下面那一行（只有主播那一支 `solo` 有 —— 网页 `{% if solo %}`）。
        # 第 118 轮补的：壳里以前一颗都没有，`qt_recommend.attach_button` 那个函数建完没人接
        # （第 114 类：搬过来一个符号、消费者为零）。
        # ⚠ 第 134 轮：`:274` 那个条件是 `{% if solo and not is_custom %}` —— 自选多视角
        # 那一档**不露**这颗（第 132 轮我漏了 `not is_custom`，`qt_copy` 没抓出来，量的时候补的）
        if self._solo and not self._custom:
            self.suggest = QPushButton(SUGGEST_TEXT)
            self.suggest.setObjectName("evoWatchSuggest")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.suggest.setProperty("_evo_hand_cursor", True)
            self.suggest.setCursor(Qt.CursorShape.PointingHandCursor)
            self.suggest.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.suggest.setAccessibleDescription(SUGGEST_TAIL)
            self.suggest.clicked.connect(self.ask_recommend)
            self.side_box.addWidget(self.suggest)
        #: `:267-271` `.watch-custom-empty`：自选多视角一个都没选（或全移出了）那一片——
        #: 一句字 + 一颗「返回电竞页」（网页是 `<a>` 回 `/esports`，壳里走 `asked_back`）
        self.custom_empty = QWidget()
        self.custom_empty.setObjectName("evoWatchCustomEmpty")
        empty_box = QVBoxLayout(self.custom_empty)
        empty_box.setContentsMargins(24, 24, 24, 24)
        empty_box.setSpacing(10)
        self.custom_empty_text = QLabel(CUSTOM_EMPTY)
        self.custom_empty_text.setObjectName("evoWatchCustomEmptyText")
        self.custom_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.custom_empty_text.setWordWrap(True)
        empty_box.addWidget(self.custom_empty_text)
        self.custom_empty_back = QPushButton(CUSTOM_BACK)
        self.custom_empty_back.setObjectName("evoWatchCustomBack")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.custom_empty_back.setProperty("_evo_hand_cursor", True)
        self.custom_empty_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_empty_back.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.custom_empty_back.clicked.connect(self.asked_back.emit)
        empty_box.addWidget(self.custom_empty_back, 0, Qt.AlignmentFlag.AlignHCenter)
        if self._custom:
            self.side_box.addWidget(self.custom_empty)
            self.custom_empty.setVisible(not self._custom_ids)
        self.side_box.addStretch(1)
        return len(self.teams)

    def _remove_pick(self, pid):
        """第 132 轮：行里右键「移出多视角」。摘行、`custom_ids` 同步、名册存回
        `app_settings`（电竞页那条栏跟着少一位）；全移出了露那一片空态。
        正在播的那一格**不动**——网页那边移出也不停视频（`customIds` 只管名单和状态轮询）。"""
        pid = str(pid)
        if pid not in self._custom_ids:
            return False
        self._custom_ids.remove(pid)
        block = self.teams.get("all")
        if block is not None:
            block.remove(pid)
        self.custom_empty.setVisible(not self._custom_ids)
        import app_settings

        from qt_esports import PICK_KEY

        app_settings.set_value(PICK_KEY, list(self._custom_ids))
        return True

    def set_filter(self, live_only):
        """`:160-163` 那两颗：只看有人在播的。"""
        self.filter_live = bool(live_only)
        self.filter_all.setChecked(not live_only)
        self.filter_live_button.setChecked(bool(live_only))
        #: ⚠ 第 266 轮：`esports_watch.html:162-168` `aria-pressed`——网页读屏
        #: 念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
        self.filter_all.setAccessibleDescription("已按下" if not live_only else "")
        self.filter_live_button.setAccessibleDescription("已按下" if live_only else "")
        return self.apply_filter()

    def apply_filter(self):
        """筛掉不在播的那些行（`SideRow.live()` 那一档：在播、不是「不直播」、有房间号）。"""
        shown = 0
        for block in getattr(self, "teams", {}).values():
            for row in block.rows.values():
                on = (not self.filter_live) or row.live()
                row.setVisible(on)
                shown += 1 if on else 0
        return shown

    def ask_recommend(self):
        """那颗「没找到你的爱播？」：发 `asked_recommend` + 自己开 `qt_recommend` 那个弹窗。

        弹窗的 `parent` 是这一页 → `_rec_dialog` 存在页上，再点一次是同一个框（`open_dialog`
        那一支认 `page._rec_dialog`）。宿主那边只想接信号也行（返回的是那个框）。"""
        self.asked_recommend.emit()
        import qt_recommend

        self._rec_dialog = None   # `open_dialog` 那一支读的是 `page._rec_dialog`
        return qt_recommend.open_dialog(self)

    def set_status(self, status):
        """问回来那一份 `{选手 id: {"state", "title", …}}`：在播的点亮。"""
        got = status or {}
        for block in getattr(self, "teams", {}).values():
            for pid in list(block.rows):
                block.set_status(pid, got.get(pid))
            #: ⚠ 第 143 轮（复审第 7 轮问题 1）：页面以 `status={}` 建出来时
            #: `_fill_side` 那句 `apply_fold(False)` 把 `_status_known` 按在 False，
            #: 上面那一圈 `block.set_status` 里的 `apply_fold()` 不带参 → known 永远
            #: 翻不过来：more 折叠按钮永久藏、徽标永远「…」。网页那边是 `!!st.status`
            #: ——查过一次就是 known（空回包 `{}` 在 JS 里也是真）→ 这里补一句
            block.apply_fold(True)
            #: ⚠ 第 410 轮复核（Relogys review 5053239368）：页面以 `status={}` 初始化时
            #: `_status_known` 为 False，上面那一圈 `block.set_status` 里的 `apply_fold()` 不带参
            #: 翻不过来 → more 折叠按钮永久藏、徽标永远「…」。第 143 轮已补这行 `True`，
            #: 闸门 425 ✅ 绿。
        live = sum(block.live_count() for block in getattr(self, "teams", {}).values())
        self.hint.setText(EMPTY_TEXT.format(noun=self._data.get("noun") or "选手") if not live
                          else f"{live} 位在播 · 点一下就放进选中的那一格")
        return live

    def _poll(self):
        self.asked_status.emit()
        return True

    # ---------- 几屏 ----------
    def set_screen(self, count, grid=False):
        """切成几格（模板 635–672）：那五个按钮点一下。"""
        count, grid = self.seg.select(count, grid)
        self._layout = (count, grid)
        self.stage.set_layout(count, grid)
        self._sync_wall()
        self.apply_theme()
        return count, grid

    def screen(self):
        return getattr(self, "_layout", (1, False))

    # ---------- 右边那一栏 ----------
    def side_open(self):
        return bool(self._side_open)

    def _toggle_side(self):
        self.set_side(not self._side_open)
        return self._side_open

    def set_side(self, on):
        self._side_open = bool(on)
        self.side.setVisible(bool(on))
        self.side_toggle.set_icon("close" if on else "sliders")
        self.side_toggle.set_label("收起右边的队伍栏" if on else "展开")
        return self._side_open

    def pick(self, one):
        """点右边一位：放进选中的那一格（几格就摆几格，选中的那格有声音）。"""
        got = dict(one or {})
        count, grid = self.seg.count()
        self.stage.set_layout(count, grid)
        index = self.stage.focus()
        self.stage.focus_cell(index)
        cells = self.stage.cells()
        if 0 <= index < len(cells):
            self._play_in(cells[index], got)
        self.hint.setText(f"正在看 {got.get('name') or ''}（{got.get('platform_name') or ''}）")
        self._picked = got
        return got

    def _play_in(self, cell, one):
        """一格里那个播放器：第一次点才建（`danmaku` 只有用 Evo 自己播放器的平台才有）。

        ⚠ 第 96 轮以前这里只 `WatchPlayer(...)` 就交出去了 —— 没有画面、没有源。
        `qt_watch.py:16` 和这个文件第 13 行的文件头都写着「QtMultimedia 的 QVideoWidget
        自带 FFmpeg，FLV 和 TS 都能放」，`WatchPlayer` 第 44 轮也留了 `set_video()` 那个口子，
        **就是没人喊**。现在走 `qt_watch_player.build_player()`（画面 + `QMediaPlayer`
        一起建好、画面摆进版面的那一个 layout），再由 `qt_watch_stream.play()`
        把 `panel_esports.open_relay()` 那一路中转的字节接上去。
        """
        import qt_watch_stream  # noqa: PLC0415
        from qt_watch_player import build_player  # noqa: PLC0415

        player = cell.player()
        if player is None:
            player = build_player(cell, danmaku=bool(one.get("danmaku")))
            cell.set_player(player)
        cell.set_chips(W.cell_chips(one, one.get("room"), multi=self.stage.count() > 1))
        # 换一位就重开一路（同一个 id 不重开）；这一格的上一路 `open_relay` 里自己停
        if getattr(player, "_watch_id", None) != str((one or {}).get("id") or ""):
            qt_watch_stream.play(player, one, slot=str(cell.index), on_event=self._stream_event)
        player.apply_mute(self.stage.count() > 1, cell.index, self.stage.focus())
        return player

    def _stream_event(self, text):
        """中转那一路的日志（换段、断了、没接上）—— 和面板 `/esports/stream` 那条日志一个去处。"""
        log.info("看直播（壳）：%s", text)

    def picked(self):
        return getattr(self, "_picked", None)

    # ---------- 主题 ----------
    def apply_theme(self):
        from qt_theme import colors as _colors

        got = _colors(THEME)
        self.title.setStyleSheet(f"color: {got['text']}; font-size: 15px; font-weight: 600;")
        self.mark.setStyleSheet(f"color: {got['warn_text']}; font-size: 12px;")
        self.login.setStyleSheet(
            f"QPushButton {{ color: {got['muted']}; background: transparent; border: 1px solid "
            f"{got['border']}; border-radius: 4px; font-size: 12px; padding: 3px 9px; }}"
            f"QPushButton:hover {{ color: {got['text']}; border-color: {got['row_border']}; }}"
            f"QPushButton:focus {{ border-color: {got['accent']}; }}")
        self.hint.setStyleSheet(f"color: {got['muted']}; font-size: 12px;")
        self.seg.apply_theme()
        for block in getattr(self, "teams", {}).values():
            block.apply_theme()
        self.stage.apply_theme()
        for cell in self.stage.cells():
            cell.apply_theme()
        return self


def watch_page(parent=None, data=None, solo=False, event_id=None):
    """建一页（`qt_app` 那个 `_make_page` 里用）。"""
    page = EsportsWatchPage(parent, data, solo, event_id)
    page.setObjectName("evoWatchPage")
    page.setAccessibleName("看直播")
    page.apply_theme()
    return page


__all__ = ["LAYOUTS", "STATUS_MS", "SIDE_WIDTH", "live_view", "login_map", "accounts_view", "LayoutSeg",
           "SideRow", "TeamBlock", "EsportsWatchPage", "watch_page", "qr_pixmap", "QrLoginDialog",
           "DANMU_LINK", "GIFT_LINK", "GO_LINK", "TEAM_EMPTY", "SUGGEST_HEAD", "SUGGEST_TAIL", "SUGGEST_TEXT",
           "WALL_FULL", "APEX_TEXT", "APEX_KEEP", "APEX_CLOSE", "FILTER_ALL", "FILTER_LIVE",
           "LOGIN_TITLE", "LOGIN_WIN", "LOGIN_REFRESH",
           "LOGIN_REFRESH_WIN", "LOGIN_CLOSE", "LOGIN_LOGOUT", "LOGIN_NOTE", "LOGIN_ASKING", "LOGIN_SCAN",
           "LOGIN_SCANNED", "LOGIN_EXPIRED", "LOGIN_FAILED", "LOGIN_NO_QR", "LOGIN_DONE", "QR_SIZE", "POLL_MS"]
