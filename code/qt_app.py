"""Evo 的 Qt 壳（PySide6，代替 app_window.py 那套 pywebview + WebView2）：主窗口、侧边栏、页面栈。

阶段 1（2026-12-18 起）先铺地基，**不碰 evo_app.py**：托盘那套照旧，Qt 壳单独跑
（`python code/qt_app.py`）用来验证三件事——同进程 import storage、主题和面板一样、表格能显示真数据。
阶段 2 起 evo_app 的窗口走 qt_shell.run_window（同进程，不再起子进程），pywebview 和 pythonnet 一起删。

现在的样子：
- 左边侧边栏（216 像素，可收起 70）：EVO 标志、九个导航项、底部版本号和展开 / 收起；导航项就是
  `panel_common.NAV` 那九项，顺序、名字、选中态跟网页一致
- 右边内容区（QStackedWidget）：一页一个控件，点导航换页
- 「战绩」那一页是真的：账号 / 模式 / 传奇 / 地图四个下拉 + 只看待确认 / 只看收藏 + 搜索框 + 分页，
  九列 QTableView、点表头排序；条件收成一个 `qt_model.Query`，取数走 `qt_model.run`（qt_model.py）。
  搜索框是 Qt 这边加的（网页没有），只在当前这一页里筛
- 九页都在（`_make_page` 一条分支一个）：总览、战绩、录像、数据、开箱、电竞、工具、反馈、设置。
  连库那五页（总览、战绩、录像、数据、开箱）要 `conn`，没传时那五页是 `ComingPage`；
  给了 `--panel-url` 时 `ComingPage` 上多一个「在浏览器里打开」
- 主题跟面板同一套色值（qt_theme.py 抄的 style_base.css），深色 ↔ 浅色可切、记在数据文件夹里

以后（阶段 1E 起）：自定义标题栏 34 像素 + Win11 圆角、侧边栏的图标（_side.html 那 9 个 SVG）、
名次徽章委托、对局详情、录像 / 数据 / 开箱 / 电竞 / 工具 / 反馈 / 设置各页。

单独试：`python code/qt_app.py [--theme dark|light|system] [--db 数据库] [--limit 50]
[--panel-url http://127.0.0.1:5000]`

aria 面全量收口大账（第 367 轮普查起、497 轮收满，PR #297）：模板侧三类 aria
属性全部对上壳侧对偶——aria-hidden 283 条（decorative/壳侧文字或 painter 顶着，
443 轮收满）· aria-label 185 条 50 文件（壳侧 accessibleName/QLabel 文字顶着，444–493 轮
逐文件复查）· haspopup 6 条 + menuitem 3 条（壳侧 QMenu 原生菜单/accessibleDescription
顶着，494–496 轮收口）+ 长尾 2 条（497 轮）。壳侧等价物：setAccessibleName（label）·
setAccessibleDescription（弹出态/进度百分比）· QMenu（menu/menuitem 原生 role）·
QLabel 文字（链接/标题）· property（ariaLive/ariaLabel 动态值）。
"""

import argparse
import importlib
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, Signal, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap  # QPixmap：账户对话框「绑定微信」领到的那个码
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog,
                               QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QSizePolicy, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

import qt_chrome  # noqa: F401  ⚠ 在 `_LAZY` 里（`qt_app.py` 那一坨 `qt_*` 都要能懒），
# 但 `EvoWindow.__init__` 第一句就是 `qt_chrome.install(self)` —— 标题栏那三条是窗口自己的一部分，
# 启动就要。模块级 `__getattr__` **看不见**已经在 `globals()` 里的名字（PEP 562 只在找不到时兜底），
# 所以这一条既留着、也留在表里（两边都是它，不会走到两条路）
import qt_model  # noqa: F401  ⚠ `PAGE_LIMIT = qt_model.PER_PAGE` 是模块级常量，启动就要
import qt_overview  # noqa: F401  ⚠ 第一页就是总览页
import qt_side  # noqa: F401  ⚠ 侧边栏
import qt_theme  # noqa: F401
import storage
from nav import NAV, PAGES_URL, TITLES
from paths import DATA_DIR

log = logging.getLogger("evo")

#: 导航项的图标在 nav.py（和网页侧边栏一份来源）

#: 一页多少局：和网页的战绩页一致（qt_model.PER_PAGE）；`--limit` 改它
PAGE_LIMIT = qt_model.PER_PAGE
#: 默认窗口尺寸（网页那套的默认窗口）
WINDOW_SIZE = (1280, 860)
#: 侧边栏「Evo 占用」多久问一次（网页那段脚本是 2 秒；壳里量进程更贵，2 秒太密）
USAGE_MS = 5000
#: 没读的消息多久问一次（网页是 30 秒，只读本机文件，可以勤一点）
UNREAD_MS = 30000
#: 导航项后面那个小标签（`_side.html:169` `{% set testing = endpoint == 'packs.page' %}` →
#: `:173` `<span class="nav-tag">测试</span>`）。网页那边只有开箱那一页带；`nav.py` 里没有这一列，
#: 壳里照着模板写一个（`:176` 收起时的浮字也是「开箱（测试）」）
NAV_TAGS = {"packs.page": "测试"}


def panel_url(endpoint, base):
    """这一页在面板里的网址；base 没给就返回 None。"""
    if not base:
        return None
    return base.rstrip("/") + PAGES_URL.get(endpoint, "/")


# ---------- 侧边栏 ----------

class SideBar(QWidget):
    """左边的侧边栏：标志、九个导航项、底部的版本号和展开 / 收起（_side.html 那一块的 Qt 版）。

    对外三个信号：`page_chosen(str)` 点了哪一项、`theme_chosen(str)` 按了主题按钮（要换成哪一套）、
    `messages_chosen()` 按了铃铛（`_side.html:14-21` 那个 `bell_link`）。

    下面那一列是 `qt_side.SideBlocks`（`_usage.html` + `_pool.html` + 账户块三块一起，
    `_side.html:178-190` 那个 `side-foot` 的顺序：素材池、Evo 占用、铃铛、主题、收起）。
    **第 82 轮才挂上**：`qt_side.py` 第 30 轮写完，`attach_side` 除了它自己的测试没人调，
    侧边栏 foot 里只有一个版本号的 QLabel。
    """

    page_chosen = Signal(str)
    theme_chosen = Signal(str)
    messages_chosen = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoSidebar")
        self.setFixedWidth(qt_theme.SIDE_W)
        self._collapsed = False
        self._titles = dict(NAV)
        self._buttons = {}
        # 自动收起（base.html:509-530 那一段的 Qt 版）：`sidebar_auto_seconds` 秒没碰就收起，
        # 0 = 关。第 84 轮加的 —— 设置页那一栏以前是个开关、写 `sidebar_auto`，
        # 全仓库除了 `qt_settings` 那三行**没人读**，拨了等于没拨
        self._auto_seconds = 0
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._auto_collapse)
        self._keyboard = False
        try:
            import panel_settings

            self._auto_seconds = panel_settings.sidebar_auto_seconds()
        except Exception:  # noqa: BLE001
            self._auto_seconds = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 14, 12, 12)
        root.setSpacing(12)

        #: ⚠ 第 145 轮：`_side.html:30-34` 那七颗节日灯（`.side-holiday-lights`：
        #: `inset: -14px 4px auto`、7 颗 space-evenly、红金银红绿…）。网页是 absolute 叠在
        #: `.side-head` 上面 —— 壳里 root 顶边距 14px 正好放得下一条 15px 的灯排，
        #: 摆在 head **上面**那一行（不是叠着，差 14px 肉眼看不出来）
        self.lights = None
        if qt_theme.is_christmas():
            self.lights = QWidget(self)
            self.lights.setObjectName("evoChristmasLights")
            lights_box = QHBoxLayout(self.lights)
            lights_box.setContentsMargins(4, 0, 4, 0)
            lights_box.setSpacing(0)
            _lc = qt_theme.CHRISTMAS_LIGHT_COLORS.get(self._theme if hasattr(self, "_theme") else "dark")
            for _name in qt_theme.CHRISTMAS_LIGHTS:
                _lamp = QLabel(self.lights)
                _lamp.setPixmap(qt_theme.light_pixmap(_lc.get(_name, "#FFD264"), 6))
                _lamp.setFixedSize(14, 16)
                _lamp.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                lights_box.addWidget(_lamp, 0, Qt.AlignmentFlag.AlignHCenter)
            lights_box.addStretch(1)
            self.lights.setFixedHeight(16)
            root.addWidget(self.lights)

        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 0, 0)
        head.setSpacing(2)
        # 图标 + 「EVO」（`_side.html:30-33`：`.brand` 是 flex、gap 10，
        # 左边 `/app-icon.png` 30×30、右边 `.brand-name` 22px 字距 3）。
        # ⚠ 第 85 轮：壳里原来只有那三个字 —— `qt_theme.brand_icon()` / `brand_pixmap()`
        # 都写好了、零调用
        self.brand_face = QLabel()
        self.brand_face.setObjectName("evoBrandFace")
        self.brand_face.setFixedSize(30, 30)
        #: ⚠ 第 145 轮：`style_base.css:204` `[data-christmas] :is(.brand, .titlebar-drag) img`
        #: —— 圣诞期间品牌图标换成 `christmas-icon.png`（读不出来退回普通那份）
        _face = qt_theme.christmas_icon() if qt_theme.is_christmas() else QPixmap()
        self.brand_face.setPixmap(_face if not _face.isNull() else qt_theme.brand_icon())
        head.addWidget(self.brand_face, 0, Qt.AlignmentFlag.AlignVCenter)
        self.brand = QLabel("EVO")
        self.brand.setObjectName("evoBrand")
        self.brand.setFont(qt_theme.number_font(qt_theme.BRAND_PX))
        head.addWidget(self.brand, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addSpacing(10)
        head.addStretch(1)
        # 铃铛（`_side.html:14-21`）：展开时在主题按钮左边。没读的条数写在按钮上（网页是右上角那个
        # `side-badge`，QToolButton 没有徽标，就写在文字位）+ 读屏名。图标不在 `nav.ICONS` 那 9 个里，
        # 照模板 18 行那两条 path 拼（第 6 类坑：只活在模板里的内联 SVG 得有个 `qt_theme` builder）
        self.bell = QToolButton()
        self.bell.setObjectName("evoSideBtn")
        #: `:16` `aria-label="消息{{ '，' ~ n ~ ' 条没读' if n }}"` —— `set_unread()` 里跟着条数改
        self.bell.setAccessibleName("消息")
        self.bell.setIconSize(qt_theme.icon_size(pad=0))
        self.bell.clicked.connect(lambda: self.messages_chosen.emit())
        head.addWidget(self.bell)
        self.theme_btn = QToolButton()
        self.theme_btn.setObjectName("evoSideBtn")
        #: `:23` `aria-label="切换白天/黑夜"`（网页的 `data-tip` 也是这一句；壳里的浮字写
        #: 「换成浅色 / 换成深色」，读屏名照模板）
        self.theme_btn.setAccessibleName("切换白天/黑夜")
        self.theme_btn.setToolTip("换成浅色")
        self.theme_btn.setIconSize(qt_theme.icon_size(pad=0))
        self.theme_btn.clicked.connect(lambda: self.theme_chosen.emit(self.property("next_theme") or "light"))
        head.addWidget(self.theme_btn)
        root.addLayout(head)

        nav_box = QVBoxLayout()
        nav_box.setContentsMargins(0, 0, 0, 0)
        nav_box.setSpacing(4)
        #: ⚠ 第 203 轮：web `_side.html:163` 那个 `<nav aria-label="主导航">`——
        #: QVBoxLayout 没有名字，包一层带读屏名的 QWidget（root.addLayout 那一路换掉）
        nav_wrap = QWidget()
        nav_wrap.setAccessibleName("主导航")
        nav_wrap.setLayout(nav_box)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for index, (key, title) in enumerate(NAV):
            btn = QToolButton()
            btn.setObjectName("evoNav")
            #: `_side.html:169-172` `{% set testing = endpoint == 'packs.page' %}` →
            #: `:173` `<span class="nav-tag">测试</span>`（`style_base.css` 那个小圆角标签）
            #: 和 `:176` `data-tip="{{ label }}（测试）"`。QToolButton 没有徽标，照铃铛那个办法写进文字
            tag = NAV_TAGS.get(key)
            btn.setText(f"{title}　{tag}" if tag else title)
            btn.setProperty("navTag", tag or "")
            btn.setProperty("nav", key)
            btn.setIconSize(qt_theme.icon_size())
            btn.setCheckable(True)  # QButtonGroup 的 exclusive 只管互斥，可点不点还得自己说
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.page_chosen.emit(k))
            self._group.addButton(btn, index)
            self._buttons[key] = btn
            nav_box.addWidget(btn)
        nav_box.addStretch(1)
        root.addWidget(nav_wrap, 1)
        self.set_icons(qt_theme.DEFAULT_THEME)

        # 三块（Evo 占用、素材池、头像 + 昵称）。`attach_side` 顺手挂成 `self.side`
        self.side = qt_side.attach_side(self)
        self.side.setAccessibleName("侧边栏下面那三块")

        foot = QFrame()
        foot.setObjectName("evoSideFoot")
        foot_box = QVBoxLayout(foot)
        foot_box.setContentsMargins(0, 12, 0, 0)
        foot_box.setSpacing(8)
        foot_box.addWidget(self.side)
        self.usage = QLabel(f"Evo {storage.APP_VERSION}")
        self.usage.setProperty("muted", True)
        self.usage.setFont(qt_theme.font_px(13))
        foot_box.addWidget(self.usage)
        self.toggle_btn = QToolButton()
        self.toggle_btn.setObjectName("evoSideBtn")
        self.toggle_btn.setText("«  收起")
        self.toggle_btn.setToolTip("收起侧边栏")
        self.toggle_btn.clicked.connect(self.toggle)
        foot_box.addWidget(self.toggle_btn)
        root.addWidget(foot)

    # ---------- 对外 ----------
    def set_usage(self, data):
        """Evo 占用那张卡刷新（网页是那段脚本每 2 秒问一次 `/usage`，最小化时不问）。"""
        self.side.usage.set_data(data)
        return self

    def set_avatar(self, me):
        """账户块那份 me（`panel_account.me_view()`，没登录是 None）。"""
        self.side.set_avatar(me)
        return self

    def set_unread(self, count):
        """铃铛上没读的条数（网页 `aria-label` + 右上角徽标；0 就不写）。"""
        try:
            unread = int(count or 0)
        except (TypeError, ValueError):
            unread = 0
        self._unread = unread
        if unread:
            self.bell.setText("99+" if unread > 99 else str(unread))
            self.bell.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.bell.setToolTip(f"消息（{unread} 条没读）")
            #: `:16` `aria-label="消息，N 条没读"`（`:236` 那段轮询脚本也改这一句）
            self.bell.setAccessibleName(f"消息，{unread} 条没读")
        else:
            self.bell.setText("")
            self.bell.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.bell.setToolTip("消息")
            self.bell.setAccessibleName("消息")
        return self

    def select(self, key):
        """导航选中哪一项（换页时调）。"""
        btn = self._buttons.get(key)
        if btn is not None:
            btn.setChecked(True)

    def toggle(self):
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed):
        self._collapsed = collapsed
        self.setFixedWidth(qt_theme.SIDE_W_COLLAPSED if collapsed else qt_theme.SIDE_W)
        #: ⚠ 第 114 轮：`theme_btn` 原来跟着一起藏 —— 网页那边收起时主题按钮只是**挪到最下面**
        #: （`:187` `{% import "_side.html" as side %}… side.theme_button('side-theme-bottom')`，
        #: 顶部那个 `:37` 的 `side-theme-top` 由 `style_base.css` 的 `body.collapsed` 藏掉），
        #: 壳里藏掉就**再也没有主题按钮**了。壳里 bell / theme 都在顶上那一行，收起时两个都留着
        for widget in (self.brand, self.brand_face, self.usage):
            widget.setVisible(not collapsed)
        # 三块整块收掉：网页那边素材池收起时只剩一个图标，壳里 `ExpandCard` 没有收起态，
        # 留着那两张卡会把 70 像素的侧边栏撑开
        if getattr(self, "side", None) is not None:
            self.side.setVisible(not collapsed)
        self.toggle_btn.setText("»" if collapsed else "«  收起")
        self.toggle_btn.setToolTip("展开侧边栏" if collapsed else "收起侧边栏")
        for key, btn in self._buttons.items():
            title = self._titles.get(key, "")
            #: `:173` 那个 `nav-tag`「测试」收起时跟着文字一起没了（网页那边
            #: `body.collapsed .nav-tag { display: none }`），读屏名和浮字里留着
            btn.setText("" if collapsed else (f"{title}　{NAV_TAGS[key]}" if NAV_TAGS.get(key) else title))
            tips = [title + ("（测试）" if NAV_TAGS.get(key) else "")]
            btn.setToolTip(tips[0] if collapsed else "")
            btn.setAccessibleName(tips[0])

    # ---------- 自动收起（base.html:509-530）----------
    def set_auto_seconds(self, seconds):
        """设置页那个数字框改完调一下（网页那边是 `window.evoSetAutoSeconds`）。"""
        try:
            self._auto_seconds = max(0, min(600, int(seconds)))
        except (TypeError, ValueError):
            self._auto_seconds = 0
        self.arm_auto()
        return self._auto_seconds

    def auto_seconds(self):
        return self._auto_seconds

    def _auto_collapse(self):
        if self._collapsed or not self.isVisible():
            return
        self.set_collapsed(True)
        return True

    def arm_auto(self):
        """鼠标离开、焦点变化、按了键以后重新计时。不满足条件就不计（网页 `armAutoCollapse`）。

        ⚠ 网页那边还看 `document.hidden` 和占用/素材池两个浮层开没开；壳里对应的判据是
        窗口可见 + `activePopupWidget()`（占用和素材池在壳里是弹层，开着的时候鼠标在外面，
        不判的话会在浮层底下收起）。"""
        self._auto_timer.stop()
        if not self._auto_seconds or self._collapsed or not self.isVisible():
            return self
        from PySide6.QtWidgets import QApplication

        if QApplication.activePopupWidget() is not None:
            return self
        self._auto_timer.start(self._auto_seconds * 1000)
        return self

    def clear_auto(self):
        self._auto_timer.stop()
        return self

    def auto_collapse_side(self):
        """设置页点分类那一下调的（`base.html:501`）：开着就收起，已经收起的不记成自动收的。"""
        if self._auto_seconds and not self._collapsed:
            self.set_collapsed(True)
        return self._collapsed

    def enterEvent(self, event):
        self.clear_auto()
        return QWidget.enterEvent(self, event)

    def leaveEvent(self, event):
        self.arm_auto()
        return QWidget.leaveEvent(self, event)

    def focusInEvent(self, event):
        self.arm_auto()
        return QWidget.focusInEvent(self, event)

    def focusOutEvent(self, event):
        self.arm_auto()
        return QWidget.focusOutEvent(self, event)

    def set_theme_icon(self, theme, next_theme):
        """主题按钮上显示当前那套的对面（深色时画太阳、浅色时画月亮），并记住按下去要换成哪套。"""
        self.setProperty("next_theme", next_theme)
        self.theme_btn.setIcon(qt_theme.nav_icon("sun" if theme == "dark" else "moon", theme))
        self.theme_btn.setText("")  # 有图标就不写字了
        self.theme_btn.setToolTip("换成浅色" if theme == "dark" else "换成深色")

    def set_icons(self, theme):
        """九个导航项的图标（平时 muted、选中 text）。收起时图标还在，只是文字没了。"""
        for key, btn in self._buttons.items():
            btn.setIcon(qt_theme.nav_icon(key, theme))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        colors = qt_theme.colors(theme)
        self.bell.setIcon(qt_theme.pw_icon(
            ["M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z", "M10 20.5a2 2 0 0 0 4 0"],
            colors["text"], size=18, width=2))


# ---------- 战绩页 ----------


# ---------- 占位页 ----------

class ComingPage(QWidget):
    """还没搬过来的那一页：写清叫什么；给了 --panel-url 就多一个「在浏览器里打开」。

    第 61 轮多了一个用法：`note=` 当**切页骨架**。第一次切进某一页要现建控件树，
    实测反馈页 2.7 秒、工具页 262 ms（探针 4460），全压在切页那一下界面僵住。
    于是 `show_page` 先摆一张 `note="正在准备…"` 的 ComingPage（0 ms），
    控件树丢到下一帧建好再换进来。`note` 给了就换文案、也不出「在浏览器里打开」。
    """

    def __init__(self, title, url=None, note=None, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPage")
        box = QVBoxLayout(self)
        box.setContentsMargins(40, 40, 40, 40)
        box.setSpacing(12)
        head = QLabel(title)
        head.setFont(qt_theme.font_px(20))
        box.addWidget(head)
        tip = QLabel(note or ("这一页还没搬到 Qt 壳里。"
                             + (f"网址 {url}。" if url else "加 --panel-url 就能在浏览器里打开它。")))
        tip.setProperty("muted", True)
        box.addWidget(tip)
        box.addStretch(1)
        if url and not note:
            row = QHBoxLayout()
            open_btn = QPushButton("在浏览器里打开")
            open_btn.setObjectName("evoPrimary")
            open_btn.clicked.connect(lambda _c=False, u=url: _open_browser(u))
            row.addWidget(open_btn)
            row.addStretch(1)
            box.addLayout(row)


def _open_browser(url):
    import webbrowser

    webbrowser.open(url)


# ---------- 主窗口 ----------

#: 整幅铺满的那两页（`.wrap.watch-wrap { max-width: none }`，见 `_clamp_body`）
WRAP_PAGES = ("recordings_watch", "esports_watch")


class EvoWindow(
    QMainWindow
):
    """主窗口：左边侧边栏、右边页面栈。conn 是 sqlite3 连接（None 时战绩页显示空表）。"""

    #: 托盘那侧调进来的两件事（跨线程只发信号，自动连接会排队到窗口这个线程执行）
    focus_requested = Signal()
    close_requested = Signal()
    #: 别的线程要在这个窗口的线程里干一件事（截图、改尺寸之类）：把可调用对象塞进来
    do = Signal(object)

    def __init__(self, conn=None, panel_base=None, parent=None, db_path=None):
        super().__init__(parent)
        self._conn = conn
        #: 库文件路径（`cloud_sync` 那几个函数要它；`sqlite3.Connection` 身上没有）。
        #: 托盘那侧建窗口时也得传，不然账户页「绑定微信」问的是**默认那一份**库
        self._db_path = str(db_path) if db_path else None
        self._panel_base = panel_base
        self._theme = qt_theme.DEFAULT_THEME
        self._current = None
        self._open_video = None  # 战绩页「查看录像」带过来的录像 id（第 60 轮）
        self._building = set()  # 正在摆骨架等下一帧的页（第 61 轮切页卡顿）
        self._stubs = {}  # key -> 那张骨架（ComingPage note=…），换完就删
        self._rounded = False
        #: 窗口关掉时告诉托盘（qt_shell 传的；退出程序时 PanelServer 先置 _closing，就不会调）
        self.on_closed = None
        self.focus_requested.connect(self.bring_to_front)
        self.close_requested.connect(self.close)
        self.do.connect(self._run_on_window_thread)

        self.pages = QStackedWidget()
        self.pages.setObjectName("evoPages")
        self.sidebar = SideBar()
        self.sidebar.installEventFilter(self)   # 键盘 / 鼠标按下去那两下（自动收起要用）
        self.sidebar.page_chosen.connect(self.show_page)
        self.sidebar.theme_chosen.connect(self.apply_theme)
        # 占用那张卡自己喊「该量一次了」；铃铛的没读数每 5 秒问一次本机那个文件
        self.sidebar.side.usage.asked.connect(self._refresh_usage)
        # 账户那一行：网页是弹 `#acct-menu`（看哪个游戏账号 / 账户设置），
        # 壳里第 82 轮起直接开账户对话框 —— 第 114 轮末补上菜单那一层（`qt_side.DemoPill`
        # + `SideBlocks._rebuild_menu`），「账户设置」那一颗还是走 `open_account`
        self.sidebar.side.asked_account.connect(self.open_account)
        self.sidebar.side.picked_account.connect(self._pick_account)
        self.sidebar.messages_chosen.connect(self.open_messages)
        self._usage_timer = QTimer(self)
        self._usage_timer.setInterval(USAGE_MS)
        self._usage_timer.timeout.connect(self._refresh_usage)
        self._watch_event = None
        self._watch_solo = False
        #: 第 132 轮：自选多视角的名册（上游 #303 `custom_watch()` 那一档；空 = 普通进法）
        self._watch_custom = []
        self._unread_timer = QTimer(self)
        self._unread_timer.setInterval(UNREAD_MS)
        self._unread_timer.timeout.connect(self._refresh_unread)
        self._refresh_usage()
        self._refresh_unread()
        # ⚠ ⚠ 第 100 轮：这两个定时器**建了从来没 start**。`_refresh_usage()` /
        # `_refresh_unread()` 各只跑一次（就上面那两句），之后侧边栏「Evo 占用」按钮上
        # 那两个数**永远是开窗口那一瞬的**：抓图上写「CPU — · 内存 66 MB」，
        # 而窗口那时候刚建、页还没填、库还没读 —— 玩家看到的 66 是**开窗口那一刻**的
        # 工作集，之后涨到 200 多它也不动（维护者：「内存占用怎么是虚假的」）。
        # 未读铃铛同一个毛病（30 秒问一次 `/messages/unread`，网页那边 `_side.html`
        # 那段脚本一直在问）。
        # `asked` 那个信号（`UsageCard.reload()`）也白接了一半：只有人点才量。
        # 模板那边是 `_usage.html` 的脚本每 2 秒问一次 /usage —— 壳里 5 秒一次够了。
        self._usage_timer.start()
        self._unread_timer.start()
        self.set_avatar()
        #: `_side.html:39` 那颗演示药丸 + `:56` 那个账户菜单（两个以上游戏账号才切得了）
        self._side_accounts()

        # 右边那一列：顶上是校准提醒那一条（`base.html` 的 `{% block calibration_notices %}`，
        # 每一页顶上都有，没内容时整条不占位），下面才是页
        self.notices = self._build_notices()
        #: ⚠ 第 114 轮：有新版本那一条（`base.html:118` `{{ upd.banner(offer, job) }}`）。
        #: 模板里的顺序是校准提醒（`:68`）在上面、更新那条（`:118`）在下面，跟着摆
        self.update_bar = self._build_update()

        body = QWidget()
        self._body = body
        vbox = QVBoxLayout(body)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        vbox.addWidget(self.notices)
        vbox.addWidget(self.update_bar)
        vbox.addWidget(self.pages, 1)
        holder = QWidget()
        hbox = QHBoxLayout(holder)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(0)
        # 右边那一列最宽 1200（`style_base.css:120` 的 `.wrap { max-width: 1200px; margin: 0 auto }`）：
        # body 的宽由 `_place_body` 定死（min(可用, 1200)），左右各一段等权弹簧分掉多出来的。
        # 试过三种都不对：弹簧夹着（body Preferred）弹簧全赢、body 缩回 648；
        # 只留右边一段弹簧 body 还是 648；三格全 0 时 Qt 把多出来的当间距摊开，侧栏 x=63 就歪了
        hbox.addWidget(self.sidebar)
        hbox.addStretch(1)
        hbox.addWidget(body, 0)
        hbox.addStretch(1)
        self.setCentralWidget(holder)
        self._clamp_body()

        #: 建过的那几页。**第一次点到才建**：九页全建要 0.17 秒，点一次才建就只花那一页的
        self._pages = {}

        self.set_icon()
        self.setWindowTitle("Evo")
        self.resize(*WINDOW_SIZE)
        self.show_page(NAV[0][0])
        qt_chrome.install(self)
        #: `base.html:80-400` 那七个「第一次打开要问的」`<dialog>`（第 117 轮）。
        #: 第一帧不等它 —— 没一道门该问的时候 `ask_dialog()` 直接回 None
        QTimer.singleShot(0, self._ask_first_run)

    # ---------- 顶上那几条校准提醒 ----------
    def _build_update(self):
        """有新版本那一条（`_update.html` 的 `banner` 宏，第 114 轮才挂上）。

        `updater.py` 447 行、`panel_update.py` 那七个路由、设置页「检查更新」那一颗全在，
        可全仓库 `grep updater code/qt_*.py` **只有两行注释** —— 壳里能查有没有新版本，
        **查完不能下载、不能安装、不能取消、不能重试**。这一条就是那八个 phase 的壳。"""
        import qt_update

        bar = qt_update.UpdateBanner(self)
        bar.asked.connect(self._update_asked)
        bar.setVisible(False)
        #: ⚠ 得**先挂到 self 上**再刷：`refresh_update()` 里读的是 `self.update_bar`，
        #: 而调用方是 `self.update_bar = self._build_update()` —— 赋值在 return 以后才发生
        self.update_bar = bar
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(qt_update.POLL_MS)
        #: 下载 / 解压时半秒一次；下好了但 Apex 开着 2 秒一次（`data-update-poll`）
        self._update_timer.timeout.connect(self.refresh_update)
        #: ⚠ 第一刷**延后到事件循环转起来**：`qt_bench` 那一档量的是「解释器起来到窗口
        #: 画完第一帧」（`tools/qt_bench.py:137` `cold = t4 - t0`），而 `refresh_update()`
        #: 要 `import updater` + `update_check.known_newer()` 读一次设置 —— 在 `__init__` 里
        #: 同步跑就把这一跳算进第一帧了（量过：0.30 → 0.36 秒）。
        #: 网页那边是模板渲染时就带着，可那一页本来就要重画；壳里第一帧不该等它
        QTimer.singleShot(0, self.refresh_update)
        return bar

    def _side_accounts(self):
        """侧边栏账户那一块：演示药丸 + 菜单里那几行（`_side.html:39`、`:56-100`）。

        `qt_model.accounts_view(conn)` 就是网页 `panel_common.account_view()` 那份
        （账号列表、现在看的是哪个、筛对局用的名字）。演示库那个判定 `qt_cloud` 也在用
        （`account_store.is_demo_db`），侧边栏这一颗以前没人画。"""
        block = getattr(self.sidebar, "side", None)
        if block is None:
            return None
        db = self._db_path or str(storage.DB_PATH)
        accounts, current_id = [], None
        if self._conn is not None:
            try:
                accounts, current_id, _names = qt_model.accounts_view(self._conn)
            except Exception:  # noqa: BLE001  库读不出来就不画菜单
                accounts, current_id = [], None
        demo = False
        try:
            import account_store

            demo = account_store.is_demo_db(db)
        except Exception:  # noqa: BLE001
            demo = False
        block.set_accounts(accounts, current_id, Path(db).name, demo)
        self._refresh_promo()
        return block

    def _refresh_promo(self):
        """侧边栏那个赞助位（`_side.html:185` `{{ side_promo() }}`，第 114 轮补的）。

        网页那边是模板渲染时 `promo_pick('side')` 现挑；壳里没有渲染，照 `qt_overview._show_promo()`
        那个 card 位子的样子挑一次。清单空着、图片没下载好、开关关着 → None，整块不占位。
        ⚠ 和 card 那个位子一样：挑出来记在卡片里，**换主题时不重新挑**（不然按 weight 随机会换一条）"""
        block = getattr(self.sidebar, "side", None)
        if block is None:
            return None
        try:
            import promo_data

            item = promo_data.pick("side")
        except Exception:  # noqa: BLE001  清单坏了、图片目录不在：不画，不挡整列
            item = None
        if not item:
            return block.promo.set_card(None)
        try:
            import promo_data

            path = promo_data.image_path(item["file"])
        except Exception:  # noqa: BLE001
            path = None
        return block.promo.set_card({**item, "path": path})

    def _pick_account(self, which):
        """菜单里挑一个游戏账号（`_side.html:84` `name="account" value="…"` →
        `panel_account.default_view()` 那个 POST：写 `DEFAULT_VIEW_KEY`，`recent` 是删掉那一条）。

        `which` 是账号编号（字符串）、`all`、或者空（分隔线那一颗 → `asked_account`）。
        ⚠ 网页那边还校验「这个游戏账号存在且确认过」（`:399`），这里 `accounts_view`
        给的列表就是那一列，不用重查。"""
        import app_settings
        import panel_account

        db = Path(self._db_path or str(storage.DB_PATH)).name
        try:
            everything = app_settings.get(panel_account.cloud_backup.DEFAULT_VIEW_KEY, {})
            everything = dict(everything) if isinstance(everything, dict) else {}
            if which in ("all", "recent"):
                everything.pop(db, None)
                if which == "all":
                    everything[db] = "all"
            else:
                everything[db] = int(which)
            app_settings.set_value(panel_account.cloud_backup.DEFAULT_VIEW_KEY, everything)
        except Exception:  # noqa: BLE001  写不进去也让菜单弹着，下一刷再说
            pass
        self._side_accounts()
        #: 总览、战绩跟着变（`:57` 那句注释：「两个以上才有，总览、战绩跟着变」）
        #: ⚠ 第 147 轮（PR #297 评审）：两个坑——① `_pages` 的键带后缀（开箱那张是
        #: `packs.page`，`:1201` 那条注释），原来按裸键 `"packs"` 拿永远是 None；
        #: ② 战绩页 `reload()` 只重取数，`_query` 里的 account_id 还是旧的——同库账号
        #: 从 1 切 2，列表还按 1 查。先 `load_accounts()` 把条件重拼一遍再取数。
        for key in list(self._pages):
            base = key.split(".")[0]
            if base not in ("overview", "matches", "stats", "packs"):
                continue
            page = self._pages[key]
            load_ = getattr(page, "load_accounts", None)
            if callable(load_):
                try:
                    load_()
                except Exception:  # noqa: BLE001
                    pass
            reload_ = getattr(page, "reload", None) or getattr(page, "refresh", None)
            if callable(reload_):
                try:
                    reload_()
                except Exception:  # noqa: BLE001
                    pass
        self.show_page(self.page_name if hasattr(self, "page_name") else "overview")
        return which

    def reconnect_db(self):
        """⚠ 第 146 轮（PR #297 评审 #1）：换库重建。窗口的连接是启动时 `qt_shell.open_db()`
        开的；账户页登录/退出可能把库换成隔离库（`evo_<账户>.db`），账户页自己 `reload()`
        只刷它那一页，窗口和其它页还握着旧连接——清空按钮的备份文件名按新账户算、内容和
        删除却落在旧库上。这里：关掉旧连接、按当前账户重开、丢掉按连接建出来的页缓存
        （那一批是拿着旧连接建的），当前页重摆。"""
        import qt_shell

        old = self._conn
        self._conn = qt_shell.open_db()
        self._db_path = qt_shell.db_file()
        qt_shell.remember_conn(self._conn)
        if old is not None and old is not self._conn:
            try:
                old.close()
            except Exception:  # noqa: BLE001  旧连接关不关得掉不影响新连接
                pass
        #: 页缓存全丢：骨架机制会在切回来时重摆
        for page in list(self._pages.values()):
            self.pages.removeWidget(page)
            page.deleteLater()
        self._pages = {}
        self._stubs = {}
        self._building = set()
        current = getattr(self, "_current", None) or "overview"
        self.show_page(current)
        return self._conn

    def refresh_update(self):
        """重算那一条（`panel_app.py:283-284` 那两行：`updater.state(offer)` + `take_result()`）。

        没有新版本、没有刚更新完的结果 → 整条不占位。节拍跟着 phase 走（`poll_ms()`）。"""
        import qt_update

        try:
            import updater

            offer = updater_known()
            job = updater.state(offer) if offer else None
            result = updater.take_result()
        except Exception:  # noqa: BLE001 没打包、没有 latest.json 都走这一支
            offer, job, result = None, None, None
        version = ""
        try:
            import storage

            version = str(storage.APP_VERSION)
        except Exception:  # noqa: BLE001
            pass
        if not job and not result:
            self.update_bar.setVisible(False)
            self._update_timer.stop()
            return ""
        self.update_bar.set_state(job, version, offer, result)
        self.update_bar.apply_theme()
        every = qt_update.poll_ms(job)
        if every:
            self._update_timer.setInterval(max(qt_update.POLL_MS, every))
            self._update_timer.start()
        else:
            self._update_timer.stop()
        return self.update_bar.phase()

    def _update_asked(self, key):
        """横幅右边那几颗（`plan()` 那七种键 → `panel_update.py` 那七个路由）。"""

        try:
            import updater
            import update_check

            offer = updater_known()
        except Exception:  # noqa: BLE001
            offer, updater, update_check = None, None, None  # noqa: F841  三个一起解包
        if key == "dismiss":
            #: `updates.dismiss_update`（`:91`）：这个版本不再提示，出了更新的版本会再提示
            try:
                import app_settings

                app_settings.set_value("update_dismissed", str((self.update_bar._job or {}).get("version") or ""))
            except Exception:  # noqa: BLE001
                pass
        elif key in ("download", "download-global"):
            channel = "global" if key == "download-global" else None
            try:
                #: `updates.download_update`：`channel=global` 是「这次改用国际渠道下载」
                #: （只这一次、不改设置，2026-11-04 用户决定不替玩家换渠道）
                updater.start_download(offer, channel)
            except Exception as error:  # noqa: BLE001 UpdateError 也在里面
                return self.update_bar and str(error)
        elif key == "install":
            try:
                updater.start_install((self.update_bar._job or {}).get("version"))
            except Exception:  # noqa: BLE001
                pass
        elif key == "cancel":
            try:
                updater.cancel_download()
            except Exception:  # noqa: BLE001
                pass
        elif key in ("page", "settings"):
            #: `page` 是 `offer.page`（`https://evotracker.cn/#download`）；
            #: `settings` 是 `{{ url_for('settings.page') }}#h-update`
            url = str((offer or {}).get("page") or "") if key == "page" else ""
            if url:
                qt_overview.open_browser(url)
            else:
                self.show_page("settings.page")
        self.refresh_update()
        return key

    def _build_notices(self):
        """`base.html:68-71` 那个 `{% block calibration_notices %}`：`_calibration_notices.html`，
        三个分支（非官方比例 / 引导那一大块 / 分辨率变了）+ 引导 5 步 + 开箱那句，全在
        `qt_notices_small.CalNotices` 里。

        **第 82 轮才挂上**：`CalNotices` 第 31 轮写完，全仓库没有一处建它 ——
        分辨率变了、四页要重新校准、第一次装要引导，壳里一个字都不显示。"""
        import qt_notices_small

        box = qt_notices_small.CalNotices(self, status=self._cal_status(), onboarding=self._cal_status())
        box.setObjectName("evoNoticesTop")
        box.asked_dismiss.connect(self._dismiss_notices)
        box.asked_center.connect(self.open_calibration)
        box.setVisible(False)
        return box

    @staticmethod
    def _cal_status():
        """`build_calibration_status()` 一份就够两个参数：那个 dict 是 `{**state, **ready, ...}`，
        `should_show_onboarding` / `needs_ranked_calibration` / `<页>_ready` 全在里面（模板那边
        是同一个 dict 分别当 `cal_onboarding` 和 `status` 传）。"""
        try:
            from ui_calibration.state import build_calibration_status

            return build_calibration_status()
        except Exception:  # noqa: BLE001  本机没有校准配置时别把整窗带崩
            return {}

    def refresh_notices(self):
        """重算那一条（三分支都不是就整条不占位）。"""
        got = self._cal_status()
        self.notices.set_status(got, got)
        self.notices.setVisible(bool(self.notices.part()))
        self.notices.apply_theme()
        return self.notices.part()

    def _dismiss_notices(self):
        """引导那一大块上的「不再显示」（`/api/ui-calibration/onboarding-dismiss`）。"""
        try:
            from ui_calibration.state import set_onboarding_dismissed

            set_onboarding_dismissed(True)
        except Exception:  # noqa: BLE001
            pass
        return self.refresh_notices()

    def open_calibration(self):
        """「去校准」：工具页那一层栈里的识别校准中心（`ui_calibration.page`，懒建那个壳）。

        ⚠ 第 511 轮：工具页**没来过**的那一次会空放一枪——`show_page` 冷路径摆的是骨架
        （`ComingPage`，:1546 那一支）就返回，`page()` 拿回来的是骨架、身上没有 `open_tool`，
        原来这里 `opener is None` 一声不吭跳过；等两层 singleShot 把真页换进来，用户看见
        的只是落在工具页——第一下「去校准」白点。修法：开层排在建页后面，撞上骨架就
        下帧再试（`show_page` 自己就是两层：先摆骨架、第二层才建真页，:1558 那段注释）——
        第 511 轮逐帧探针量到真页在第 1 帧换进来，重试 6 帧封顶。"""
        self.show_page("tools.page")
        root = self.page("tools.page")
        opener = getattr(root, "open_tool", None)
        if opener is not None:
            opener("ui_calibration.page")
            return self

        def _open_later(left=6):
            real = self._pages.get("tools.page")
            got = getattr(real, "open_tool", None)
            if got is None:
                if left > 0:
                    QTimer.singleShot(0, lambda: _open_later(left - 1))
                return
            got("ui_calibration.page")

        QTimer.singleShot(0, _open_later)
        return self

    def _refresh_usage(self):
        """Evo 占用（`evo_usage.card()` 一次给全）。量不到就留着上一次的字，不写 0。"""
        try:
            import evo_usage

            self.sidebar.set_usage(evo_usage.card())
        except Exception:  # noqa: BLE001  读不到进程列表时别把整页带崩
            pass
        return self

    def set_avatar(self):
        """账户块那份 me。⚠ `panel_account.me_view()` 在 kind == "photo" 时调 `url_for`
        （Flask 的应用上下文），壳里没有 —— 那个函数自己分岔（第 9 类坑）。"""
        try:
            import panel_account

            self.sidebar.set_avatar(panel_account.me_view())
        except Exception:  # noqa: BLE001  没登录、配置读不到都算没有
            self.sidebar.set_avatar(None)
        return self

    def _refresh_unread(self):
        """没读的消息条数（`messages.unread()` 只读本机那个文件，不联网）。"""
        try:
            import messages

            self.sidebar.set_unread(messages.unread())
        except Exception:  # noqa: BLE001
            self.sidebar.set_unread(0)
        return self

    def open_messages(self):
        """铃铛那一下：切到消息页（`_make_page` 那一支顺手取数、标读过）。"""
        self.show_page("messages.page")
        return self

    def open_watch(self, event_id=None, solo=False, custom_ids=None):
        """电竞页名单里点一位赛事（`qt_esports.EsportsPage.watch` 那个信号）、
        或者主播名单那个入口 → 看直播那一页。

        `qt_esports` 那个 `watch = Signal(str)` 第 25 轮就发了，**一直没人接**：
        `qt_esports_watch.py` 那 447 行写好了、`qt_watch_player.py` 那七个类也写好了，
        中间那一页从第 44 轮到现在没有人建。

        第 132 轮：`custom_ids` 是电竞页选择栏「进入多视角」那颗
        （`watch_custom` 信号）——上游 #303 `custom_watch()` 路由的壳里版。"""
        self._watch_event = event_id
        self._watch_solo = bool(solo)
        self._watch_custom = [str(i) for i in (custom_ids or [])]
        self.show_page("esports_watch.page")
        page = getattr(self, "_watch_page", None)
        if page is not None:
            import qt_esports_watch  # noqa: PLC0415

            page.set_data(qt_esports_watch.live_view(event_id, solo=solo,
                                                     custom_ids=self._watch_custom or None))
            page.asked_back.connect(lambda: self.show_page("esports.page"))
            page.asked_status.connect(lambda: self._watch_status(page))
        return page

    def _delete_recording(self, payload, page=None):
        """`recordings_watch.html:153-158` 那个确认框 + 真删（第 117 轮接的）。

        payload 是 `qt_recordings_watch` 那一颗发出来的
        `{"name","size","edit","whole","has_clips","group","id","confirm"}`：
        - `whole=True` 删整个录像（`:153` 那句「高光片段不删，还留着」）
        - `edit=True` 只删那一段高光剪辑（`:144` 那句「确定删除这一段高光吗」）
        - 否则删一个剪辑（`:149`「删除这个剪辑」）

        确认框弹在**这一层**、不在子控件里 —— 弹在子控件里 `tools/qt_dead.py` 逐颗按按钮
        会被模态卡死（第 107 轮那个坑）"""
        #: ⚠ 第 118 轮 ruff F821：下面 `:851-854` 用 `qt_recordings`，这个函数里只 import 了
        #: `qt_recordings_watch` —— 走到 `_delete_recording` 就 `NameError`。补上
        import qt_recordings

        got = dict(payload or {})
        box = QMessageBox(self)
        box.setObjectName("evoConfirm")
        box.setWindowTitle(str(got.get("confirm") or "").split("？")[0] + "？")
        box.setText(str(got.get("confirm") or "确定删除吗？"))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setAccessibleName(str(got.get("confirm") or ""))
        yes = box.button(QMessageBox.StandardButton.Yes)
        if yes is not None:
            yes.setAccessibleName("删除")
            box.setDefaultButton(QMessageBox.StandardButton.Yes)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return False
        #: ⚠ 第 146 轮（PR #297 评审 #2）：这颗删的是**当前这一个文件**，按 `id` 走单文件
        #: 删除——原来优先拿 `group` 走 `delete_many()`：整局那一支把高光和快速剪辑一起端
        #: （`:153` 那句确认框写着「高光片段不删，还留着」），高光那一支（`edit=False`）
        #: 也掉进整组删除。现在整局走 `delete_file()`（只删它自己的 MP4），剪辑/高光走
        #: `delete_clip_of()` 的剪辑那一支（单文件 + 锁内复核）
        target = str(got.get("id") or got.get("group") or "")
        if got.get("whole"):
            out = qt_recordings.delete_file(target, conn=self._conn)
            out = qt_recordings.delete_message(out)
        else:
            out = qt_recordings.delete_clip_of(page, target)
        self._rec_watch_page = None if page is None else page
        self.show_page("recordings.page")
        return out

    def _ask_first_run(self):
        """第一次打开要问的几件事（`base.html:80-400` 那七个 `<dialog>`，第 117 轮挂的）。

        `panel_app.py` 那一支是**七道门**（老数据 / 搬家 / 装成安装版 / 自动检查更新 /
        开机自启 / 匿名统计 / 本机账号识别 / 新名字），一次问一件、答完写回设置。
        壳里以前**一道都没有** —— `ask_autostart()` 那七个函数全仓库只有 `panel_app.py` 用。
        ⚠ 第一帧不等它（照 `:535` 那个 `refresh_update` 的做法）"""
        import qt_ask

        box = qt_ask.ask_dialog(conn=self._conn, parent=self)
        if box is None:
            return None
        box.answered.connect(lambda key, value: self._ask_answered(box, key, value))
        box.show()
        self._ask_box = box
        return box

    def _ask_answered(self, box, key, value):
        """答完那一笔：`answer()` 框里已经写回设置/库了（照 `panel_app.py` 那几个路由），
        宿主这边只补两件事 —— 顶部那条 flash + 老数据那一支要重开 Evo"""
        import qt_ask

        note = box.note() if hasattr(box, "note") else ""
        if note:
            self._flash_asked(note)
        if key == "old_data" and value and hasattr(qt_ask, "offer_old_data"):
            qt_ask.offer_old_data(self._conn)
        return note

    def _flash_asked(self, text):
        """顶上那条 flash（`base.html:86` 那个 `.flash.flash-ok`）。没有那条槽就只出声。"""
        for attr in ("notice", "flash", "toast"):
            got = getattr(self, attr, None)
            if got is not None and hasattr(got, "show_note"):
                try:
                    return got.show_note(text)
                except Exception:  # noqa: BLE001
                    break
        return text

    def _account_page(self):
        """账户那一整页（`account.html` → `qt_account`）。建不出来（没库）就回 None 走对话框。"""
        got = getattr(self, "_account_view", None)
        if got is not None:
            return got
        import qt_account

        try:
            page = qt_account.build(self._conn, parent=self)
        except Exception:  # noqa: BLE001  库读不出来 → 回落那个 460×520 的对话框
            return None
        page.setAccessibleName("账户")
        page.asked_back.connect(lambda: self.show_page(NAV[0][0]))
        self._account_view = page
        return page

    def open_account(self):
        """侧边栏账户那一行（`_side.html:47` 那个 `<button>`，网页是弹 `#acct-menu` 再点「账户设置」）。

        ⚠ **第 117 轮换成一整页**：网页 `/account` 是 `account.html` 415 行的**整页**
        （两栏：左账户 / 云备份 / 手机同步，右游戏账号 + 合并 / 删除），壳里以前是一个
        460×520 的对话框 —— `qt_copy --keys account.html` 缺 **47 条**全在那儿。
        `qt_account.AccountPage`（2300 行）把整页搬进来了，`asked_back` 回面板。
        下面那个对话框留着当**没有页面那一层**时的回落（探针、独立窗口）。"""
        page = self._account_page()
        if page is not None:
            #: ⚠ 第 117 轮：`_account_page()` 只**建**、没人**摆** —— 侧边栏那颗的信号槽是
            #: `open_account`，返回值没人接，于是点「账户设置」什么都不发生（连下面那个回落
            #: 对话框也进不来，因为 `page is not None` 提前 return 了）。
            #: 和 `recordings_watch` / `esports_watch` 一路：塞进 `self.pages` 那个
            #: `QStackedWidget`、切过去，`asked_back` 回 NAV 第一项
            if self.pages.indexOf(page) < 0:
                self.pages.addWidget(page)
            self._pages["account.page"] = page
            self._current = "account.page"
            self.pages.setCurrentWidget(page)
            self.sidebar.select("account.page")
            self._clamp_body("account.page")
            page.raise_()
            return page
        return self._account_dialog()

    def _account_dialog(self):
        """那个 460×520 的回落对话框（**没有页面那一层**时才用：探针、独立窗口）。

        ⚠ 第 117 轮拆成方法：`tools/qt_complete.py` 那本账要量 `qt_cloud.CloudCard` 的挂载点
        —— 侧边栏那颗现在走整页（`_account_page()`），回落这一支只有探针进得来，
        不拆出来它永远算「有盘无客」

        ⚠ 缓存那个属性叫 `_account_box` **不叫** `_account_dialog`：方法名和属性名撞一起的话
        `self._account_dialog = dialog` 一执行，方法就被实例属性盖掉，下一次
        `self._account_dialog()` 调的是那个对话框本身（第 117 轮量到
        `'function' object has no attribute 'show'`，`self.page()` / `self._pages` 同款）"""
        dialog = getattr(self, "_account_box", None)
        if dialog is None:
            import qt_cloud

            dialog = QDialog(self)
            dialog.setObjectName("evoAccountDialog")
            dialog.setWindowTitle("账户")
            dialog.resize(460, 520)
            box = QVBoxLayout(dialog)
            box.setContentsMargins(16, 14, 16, 14)
            box.setSpacing(10)
            try:
                import panel_account

                me = panel_account.me_view()
            except Exception:  # noqa: BLE001
                me = None
            head = QHBoxLayout()
            head.setContentsMargins(0, 0, 0, 0)
            head.setSpacing(8)
            face = qt_side.Avatar(dialog, me, size="lg")
            head.addWidget(face)
            mid = QVBoxLayout()
            mid.setContentsMargins(0, 0, 0, 0)
            mid.setSpacing(2)
            who = QLabel((me or {}).get("nickname") or "没登录")
            who.setObjectName("evoAccountName")
            mid.addWidget(who)
            mail = QLabel((me or {}).get("masked") or (me or {}).get("email") or "登录 Evo 账户以后云备份")
            mail.setObjectName("evoAccountMail")
            mid.addWidget(mail)
            head.addLayout(mid, 1)
            box.addLayout(head)
            try:
                import panel_cloud

                view = panel_cloud.view()
            except Exception:  # noqa: BLE001
                view = None
            # ⚠ 第 100 轮：`attach_cloud` 只做两件事 —— `CloudCard(parent)` + `page._cloud = card`，
            # **它不管摆**。原来这里光调它、不 `addWidget`，那张卡挂在对话框上但
            # `box` 里没有它 → 0×0 看不见 → 对话框 460×520 里只有头像、昵称、
            # 「登录 Evo 账户以后云备份」三行，下面 440 像素**全空**（维护者：「登录页面混乱」）。
            # 网页那边 `account.html:90` 那一块是排在头部下面的普通一块。
            card = qt_cloud.attach_cloud(dialog, view)
            box.addWidget(card)
            # ⚠ 第 108 轮：`CloudCard` 那四个信号（绑定微信 / 立即同步 / 解绑… / 只传以后的）
            # **一个都没接** —— `asked_bind` 之类第 61 轮就声明了、按钮也 emit 了，
            # 这一层只 `addWidget`，于是四个按钮按下去什么都不发生（第 103 类：链末端落在空壳上）。
            # 网页那边是四个普通表单 POST `/cloud/bind|sync|unbind|old`
            card.asked_bind.connect(lambda: self._cloud_bind(dialog, card))
            card.asked_sync.connect(lambda: self._cloud_sync(card))
            card.asked_unbind.connect(lambda: self._cloud_unbind(dialog, card))
            card.answered.connect(lambda on: self._cloud_answer(on, card))
            box.addStretch(1)
            self._account_box = dialog
            #: 第 114 轮：在这个对话框里登录 / 退出 / 改昵称 / 换头像，回来侧边栏那一颗还是老的
            #: —— 网页那边是 POST 完重画整页（`_side.html:63` 那个 `chip_name`）。
            #: 关掉的时候把 me 和菜单里那几行重新拿一遍
            dialog.finished.connect(lambda _r: (self.set_avatar(), self._side_accounts()))
            # 高度按内容要：原来写死 `resize(460, 520)`，而对话框的 sizeHint 只有 254×84
            # —— 补上云备份那块以后照内容走，别留一大片空
            dialog.resize(460, max(200, dialog.sizeHint().height()))
        dialog.show()
        dialog.raise_()
        return dialog

    def _cloud_db(self):
        """云同步问的是哪一份库（`cloud_sync` 那几个函数都要它）。没连库时让它自己算。"""
        name = getattr(self, "_db_path", None)
        if name:
            return str(name)
        conn = getattr(self, "_conn", None)
        for attr in ("name", "database", "db_path"):
            got = getattr(conn, attr, None) if conn is not None else None
            if isinstance(got, str) and got:
                return got
        return None

    def _cloud_bind(self, dialog, card):
        """「绑定微信」→ `POST /cloud/bind`：领一个码，拿回二维码开那个对话框。

        云端码池里有小程序码就是 PNG（微信扫一扫直接打开小程序），没有就是 Evo 自己画的 SVG
        （要在小程序里点「扫码绑定」扫）。两种都是同步 HTTP（网页那边也是一次 POST）。"""
        import qt_cloud

        db = self._cloud_db()
        got = qt_cloud.start_bind(db)
        image = None
        raw = str(got.get("image") or "")
        if raw:
            pix = QPixmap()
            pix.loadFromData(raw.encode("utf-8"))  # 云端给的本来就是 base64 文本
            image = pix if not pix.isNull() else None
        box = qt_cloud.open_bind(parent=dialog, view=card.view(), image=image, svg=str(got.get("svg") or ""),
                                 db_path=db)
        box.feed_bind(got)
        if not got.get("image") and not got.get("svg"):
            box.feed_error(got.get("error") or "领不到二维码，过一会儿再试")
        return box

    def _cloud_sync(self, card):
        """「立即同步」→ `POST /cloud/sync`：绑着就后台传一次，问一遍状态把那一块刷新。"""
        import qt_cloud

        ok = qt_cloud.sync_now(self._cloud_db())
        try:
            card.set_view(qt_cloud.live_view(self._cloud_db()))
        except Exception:  # noqa: BLE001
            pass
        return ok

    def _cloud_unbind(self, dialog, card):
        """「解绑…」→ 确认框 → `POST /cloud/unbind`（云端的数据一起删）。"""
        import qt_cloud

        def once():
            got = qt_cloud.do_unbind(self._cloud_db())
            try:
                card.set_view(qt_cloud.live_view(self._cloud_db()))
            except Exception:  # noqa: BLE001
                pass
            return got

        box = qt_cloud.open_unbind(parent=dialog)
        box.confirmed.connect(once)
        return box

    def _cloud_answer(self, on, card):
        """「只传以后的」/「也传上去」→ `POST /cloud/old`。"""
        import qt_cloud

        ok = qt_cloud.answer_old(bool(on), self._cloud_db())
        try:
            card.set_view(qt_cloud.live_view(self._cloud_db()))
        except Exception:  # noqa: BLE001
            pass
        return ok

    def _watch_status(self, page=None):
        """谁在播（每 60 秒一次，模板 60 秒问 `/esports/<赛事>/status`）。
        问不到就当 nobody 在播 —— 名单照画，只是点不开。"""
        page = page or getattr(self, "_watch_page", None)
        if page is None:
            return 0
        import panel_esports

        got = {}
        try:
            ids = [one.get("id") for one in (page.data().get("players") or []) if one.get("room")]
            found = panel_esports.players_status(
                [{"id": pid, "platform": one.get("platform"), "room": one.get("room")}
                 for pid, one in zip(ids, page.data().get("players") or []) if pid], 60)
            got = {pid: panel_esports.status_view(got_) for pid, got_ in found.items()}
        except Exception:  # noqa: BLE001  问不到就不点亮
            got = {}
        return page.set_status(got)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._rounded:
            self._rounded = True
            qt_chrome.round_corners(self)  # Win11 四角圆角要等窗口有了 HWND 才设得上
            # 那一条校准提醒每次显示重算一次（网页是每次请求重算）
            self.refresh_notices()

    def bring_to_front(self):
        """调到最前面（托盘点「打开面板」时窗口已经开着）。"""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _run_on_window_thread(self, func):
        """do 信号的槽：在窗口这个线程里跑别的线程塞进来的东西。"""
        func()

    def closeEvent(self, event):
        """用户关窗口：告诉托盘（Evo 还在托盘里）。只报一次。"""
        super().closeEvent(event)
        callback, self.on_closed = self.on_closed, None
        if callback is not None:
            callback()

    def _make_page(self, key):
        """这一页的控件。NAV 九个键，一条分支一页。

                键要按 `.` 取第一段再比 —— `NAV` 给的是 `settings.page` / `packs.page` 这种带后缀的
                （第 1 轮定的键，那会儿一个 `NAV` 项就是一页）；`_make_page` 里四条写成了全等，
                开箱、电竞、反馈、设置那四页的活干到第 27 轮都搬完了，点进去还是「Coming soon」。
                连库那五页（总览、战绩、录像、数据、开箱）要 `self._conn`，托盘那侧传的是
                `qt_shell.open_db()` 那个连接；`qt_tools.ToolsRoot()` 自己不要连接也不要窗口。
                """
        import qt_feedback  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_matches  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_messages  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_packs  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_rec_settings  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_recordings  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_recordings_watch  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_settings  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_stats  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_tools  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        if key == "overview" and self._conn is not None:
            # 第一次显示完才取数；网址前缀给分享对话框用（要 GET 本机那个 Flask 的 /share/….svg）
            return qt_overview.OverviewPage(self._conn, defer=True, panel_base=self._panel_base)
        if key == "matches" and self._conn is not None:
            # 第一次显示完才取数；--limit 那一格传进去（网页那边是 panel_matches.PER_PAGE = 20）
            return qt_matches.MatchesPage(self._conn, defer=True, limit=PAGE_LIMIT)
        if key.split(".")[0] == "recordings" and self._conn is not None:
            # 第 10 个模板（2026-12-18 第 12 轮）：列表那一半。取数是扫录像目录，也要连库找对上的战绩
            # 双击 / 回车一张卡 → 放那一页（那个 `opened` 信号第 13 轮就在 emit，一直没人接）
            page = qt_recordings.RecordingsPage(self._conn, defer=True)
            page.opened.connect(self.open_video)
            return page
        if key.split(".")[0] == "stats" and self._conn is not None:
            # 第 11 个模板（2026-12-18 第 16 轮）：四张表 + KD + 六维图 + 地图
            return qt_stats.StatsRoot(self._conn, defer=True, panel_base=self._panel_base)
        if key.split(".")[0] == "tools":
            # 第 12 个模板（2026-12-18 第 19 轮）：工具页 + 启动项 + 排查（三个网址一层栈）。
            # 游戏设置方案和识别校准中心那两个壳第一次点才建（`ToolsRoot._build`），校准要连库
            return qt_tools.ToolsRoot(conn=self._conn)
        if key.split(".")[0] == "recordings_watch":
            # 第 16 个页面（`recordings_watch.html` 298 行）：放一个录像。**不在 `nav.NAV` 九项里**
            # —— 录像页双击一张卡进来（`RecordingsPage.opened` 第 13 轮就在 emit，一直没人接）
            import qt_recordings_watch

            page = qt_recordings_watch.watch_page(None, qt_recordings_watch.load_watch(self._open_video, self._conn),
                                                  conn=self._conn)
            page.setAccessibleName("放一个录像")
            page.asked_back.connect(lambda: self.show_page("recordings.page"))
            #: ⚠ 第 117 轮：`asked_delete` 那一个信号 agent-3 建完就**零消费者**
            #: —— `recordings_watch.html:134-158` 那一整排（删除 / 在资源管理器中显示）
            #: 壳里一颗按钮都没有，补上了、信号发出来没人接（第 114 类）
            page.asked_delete.connect(lambda payload: self._delete_recording(payload, page))
            self._rec_watch_page = page
            return page
        if key.split(".")[0] == "esports_watch":
            # 第 15 个页面（`esports_watch.html` 1781 行，第 82 轮补的）：看直播那一页，
            # **不在 `nav.NAV` 九项里** —— 和消息页一样从别处进来（电竞页名单里点一位赛事）。
            # 占满整个窗口、没有侧边栏；右边点一位就放进选中的那一格
            import qt_esports_watch

            # ⚠ `event_id` 也要给：以前这里只给 `solo`，赛事那一档 `find_event(got, None)`
            # 是 None → 整页空名单（`open_watch` 那条路上 `set_data` 补过一次，
            # 骨架换真页那条路没有）

            page = qt_esports_watch.watch_page(
                None, qt_esports_watch.live_view(self._watch_event, solo=self._watch_solo,
                                                 custom_ids=self._watch_custom or None),
                solo=self._watch_solo, event_id=self._watch_event)
            page.setAccessibleName("看直播")
            page.asked_back.connect(lambda: self.show_page("esports.page"))
            page.asked_status.connect(lambda: self._watch_status(page))
            self._watch_page = page
            return page
        if key.split(".")[0] == "settings":
            # 录像那一栏换成 qt_rec_settings 的 RecPanel（18 行、五张下拉、勾排；第 27 轮）
            # 第 59 轮：录像那一栏要不要显示，在这里算一次传给 SettingsPage（collect 和
            # showEvent 都用它）。以前 _make_page 算一次、SettingsPage 的 showEvent 又算一次，
            # 而 _with_session 里那句 session.pop(NOTE_KEY) 只弹一次提示 —— 调两次会吃掉它。
            page = qt_settings.SettingsPage(self, defer=True, rec_view=qt_rec_settings.collect())
            qt_rec_settings.attach_page(page, page._rec_view)
            #: ⚠ 第 119 轮：试录那一格（`正在录制，已录 N 秒` 那个 `RecPanel.status`）原来只有
            #: `changed` 信号走到的时候才 start 那个 250 ms 的 `_test_t`（`qt_rec_settings.py:1743`）
            #: —— 从别处启动试录就没人刷。lead 在这儿接过一根（包 `RecPanel.showEvent` 调
            #: `test_watch()`），第 119 轮 agent-2 把同一件事做进了 `RecPanel` 自己身上
            #: （`qt_rec_settings.py:1774` `showEvent` + `:1791` `hideEvent` 停定时器，还带 try/except
            #: 兜没装 ffmpeg 的机器）。**根在这儿、外面那根不要了**：模块里那份切页、最小化回来都盖到，
            #: 而且 `hideEvent` 会把定时器停掉（不然切走以后那 250 ms 白转一整晚）
            # 数据栏下面那一块截图统计（`_shots.html` 那三块，2026-12-21 第 80 轮补的接线）。
            # `SettingsPage.attach_shots` 第 28 轮就写好了，`apply_theme` 也守了 `shots_block()`，
            # **就是没人喊这一声** —— 全仓库 grep `\.attach_shots(` 零命中，测试直接调
            # `S.attach_shots(page, FULL)`，于是 `ShotsBlock` 在运行时零实例、
            # 「共 N 张 · X GB」和「删除已识别完的截图」那一整块谁也看不见。
            # `shots=None` 是「正在统计…」那一态，`locked_` 是源码运行不删截图。
            try:
                import screenshots as _shots_mod
                page.attach_shots(None, bool(_shots_mod.in_project()))
            except Exception:  # noqa: BLE001
                page.attach_shots()
            # 识别栏 `seasons` 那行下面那一块录入赛季（`settings.html:309` 那句 import_box，
            # 2026-12-21 第 82 轮补的接线）
            page.attach_season()
            block = page.shots_block()
            if block is not None:
                # `asked` 是「删完了，重数一遍」（`ShotsBlock.delete_now` 发它）。
                # 第 28 轮声明了信号也 emit 了，全仓库没有一个 connect。
                block.asked.connect(page.reload_shots)
                #: ⚠ 第 118 轮 agent-1 那边新出来的三根（`code/qt_shots.py:293-296`）：
                #: 不接就是第 114 类（信号声明了、emit 了、零消费者）
                #: ① `asked_folder`：usage 那块自带的「打开文件夹」（`settings.html:400`）——
                #:    `_hide_taken()` 把挂了块那一行自己那颗按钮收掉了，所以块里补了一颗
                import qt_shots

                usage, _clean = qt_shots.shots_pair(page.pages["data"])
                if usage is not None:
                    usage.asked_folder.connect(lambda: page._press_captures())
                #: ② `asked_clean`：删除那颗发的是**确认框那段话**（模板 `:29-33` 那个
                #:    `data-confirm`）—— 页面级信号，确认框由**窗口这一层**弹。
                #:    ⚠ 和 `_press_clear()`（`qt_settings.py:3765` 那个 `box.exec()`）同一个写法：
                #:    `asked_clean` 是**块上**那颗按钮发的，`qt_dead` 逐颗按按到的是它、
                #:    不是这个框里的按钮，所以 `exec()` 卡不住那把尺子
                def _asked_clean(text, _page=page):
                    from PySide6.QtWidgets import QMessageBox
                    box = qt_shots.clean_dialog(_page, text)
                    if box.exec() != QMessageBox.StandardButton.Ok:
                        return None
                    page._press_clean_shots()
                    return box
                block.asked_clean.connect(_asked_clean)
                #: ③ `asked_delete`：`delete_now()` 那条路（已经确认过、直接删）
                block.asked_delete.connect(lambda _text: page._press_clean_shots())
            return page
        if key.split(".")[0] == "feedback":
            return qt_feedback.FeedbackPage(self, defer=True)
        if key.split(".")[0] == "esports":
            # 名单里点一位赛事 → 看直播那一页（那个 `watch` 信号第 25 轮就发，一直没人接）
            # ⚠ 就地 import（第 108 轮 `tools/qt_bench.py` 量的）：`qt_esports` 那 200 ms
            # 连 `esports_data` 一起，冷启动那 0.613 秒里它占五分之一。只有点进电竞页才要它
            import qt_esports  # noqa: PLC0415

            page = qt_esports.EsportsPage(self, defer=True)
            page.watch.connect(lambda event_id: self.open_watch(event_id))
            #: 第 132 轮：选择栏「进入多视角」那颗（上游 #303 自选多视角）
            page.watch_custom.connect(lambda ids: self.open_watch(custom_ids=ids))
            return page
        if key.split(".")[0] == "messages":
            # 第 14 个模板（`messages.html`，消息中心 2026-12-05）：侧边栏铃铛那一下进来的。
            # **不在 NAV 九项里** —— 网页那边铃铛是 header 上的一个 `<a>`，不是导航项，所以
            # `sidebar.select` 九项都不亮，这是对的（`_side.html:17` 那个 `aria-current` 同理）
            page = qt_messages.attach_messages(None)
            page.setAccessibleName("消息")
            self._messages_page = page
            qt_messages.open_messages(self)
            return page
        if key.split(".")[0] == "packs" and self._conn is not None:
            # 第 13 个模板（2026-12-18 第 20 轮）：开箱页
            return qt_packs.PacksPage(self._conn, defer=True)
        return ComingPage(self._title(key), panel_url(key, self._panel_base))

    def open_match(self, match_id):
        """总览页点最近对局的某一局：切到战绩页、翻到那一页。"""
        page = self.page("matches")
        self.show_page("matches")
        page.open_match(match_id)  # 翻到那一局所在的那一页，再滚到它、发 row_clicked

    def open_video(self, video_id):
        """战绩页点「查看录像」：切到录像页。

        网页那边是 `http://127.0.0.1:<端口>/recordings?v=<id>`，壳里录像页就在
        `NAV` 里（`recordings.page`），所以直接切页。`id` 先记下来说不定以后
        录像页认了它再滚到那一张卡 —— 现在录像页只认双击发出来的 `opened`，
        没有「按 id 打开」的入口，先切过去。
        """
        import qt_recordings_watch  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        self._open_video = str(video_id)
        self.show_page("recordings_watch.page")
        page = getattr(self, "_rec_watch_page", None)
        if page is not None:
            page.set_data(qt_recordings_watch.load_watch(self._open_video, self._conn))
        return self

    def page(self, key):
        """这一页的控件：第一次看它才建。"""
        page = self._pages.get(key)
        if page is None:
            page = self._make_page(key)
            self._pages[key] = page
            self.pages.addWidget(page)
            self._wire(page, key)
        return page

    def _title(self, key):
        """这一页叫什么。

        `TITLES[key]` 直接下标会炸：键有**两段式和一段式两套**。`NAV` 给的是
        `recordings.page` / `settings.page` 这种（第 1 轮定的，第 27 轮 `_make_page`
        才改成按 `.` 取第一段再比），但调用方两套都在用 ——
        `tests/test_qt_recordings.py:492` 那句 `win.show_page("recordings")` 是一段式，
        第 61 轮骨架方案一上就 `KeyError: 'recordings'`（坑 #81 的第三次翻版）。
        `SideBar` 那边 `:169` 一直是 `self._titles.get(key, "")` —— 但那是 **SideBar 自己的**
        `self._titles = dict(NAV)`（`:89`），`EvoWindow` 上没有，别照着写 `self._titles`。
        """
        return TITLES.get(key) or key.split(".")[0]

    def _defer_build(self, key, open_id):
        """骨架那一帧画完了，再排一帧建真页（见 `show_page` 里那两层 singleShot）。"""
        QTimer.singleShot(0, lambda k=key, oid=open_id: self._swap_in(k, oid))
        return True

    def _swap_in(self, key, open_id=None):
        """骨架换成真页（`show_page` 摆在 `QTimer.singleShot(0)` 里的那个下一帧）。

        位置要接着骨架：`insertWidget(骨架的 index)`，删骨架，建真页，接线，换过去。

        ⚠ 第 148 轮（PR #297 评审）：迟到的建页回调要防两件事——
        ① 回调 fire 的时候真页可能已经建好了（同步 `page()` 建的、或重连以后重建的），
        原来照建不误，总览就这么被建了两份；
        ② 用户可能已经切去别的页了（快速点反馈再点总览），原来末尾那句
        `setCurrentWidget(real)` 照样抢回来——又切回反馈。现在只有这一页
        **还是当前在看的那页**才切，否则只建不抢。
        """
        self._building.discard(key)
        stub = self._stubs.pop(key, None)
        existing = self._pages.pop(key, None)  # 骨架那一份（或者中间到的真页）
        #: ⚠ 要在摘骨架**之前**问「现在看的是不是它」——`removeWidget` 之后
        #: `currentWidget()` 就再也不是那个骨架了（第 148 轮头一遍就栽在这：
        #: stay 永远 False，工具页/播放页换进去不切过来，完善度总账 7 个孤儿）
        was_current = self.pages.currentWidget() is stub
        already = stub is None and existing is not None
        if already:
            real = existing  # 真页已经在栈里（同步建的），别再建一份
        else:
            index = self.pages.indexOf(stub) if stub is not None else self.pages.count()
            if stub is not None:
                self.pages.removeWidget(stub)
                stub.deleteLater()
            real = self._make_page(key)
            self._pages[key] = real
            self.pages.insertWidget(max(index, 0), real)
            self._wire(real, key)
        #: 还是当前这页才切过去；用户已经切走就只建不抢
        stay = was_current or (already and self._current == key)
        if stay:
            self.pages.setCurrentWidget(real)
            self.sidebar.select(key)
            self._current = key
            if open_id is not None:  # 网页那个 ?open=<id>：切过去顺手展开那一局
                opener = getattr(real, "open_match", None)
                if opener is not None:
                    opener(open_id)
        # ⚠ 有几页的 `_loaded` 是 `showEvent` 里翻的（战绩、开箱、数据、设置…），
        # 而 `insertWidget` + `setCurrentWidget` 这一路**不保证**给它一个 show 事件：
        # 第 82 轮量到 `_swap_in` 完 `MatchesPage._loaded` 还是 False，`show_page` + 240 次
        # processEvents 以后表里 20 行一行都没落。这条路补一刀（`showEvent` 那条照旧，
        # 已经翻过的不动）。
        if getattr(real, "_loaded", True) is False:
            loader = getattr(real, "reload", None)
            if callable(loader):
                try:
                    loader()
                except Exception:  # noqa: BLE001  取数炸了不该带走整页
                    pass
        self._apply_actual(self._theme)  # 新建的这页也要跟着当前主题
        return True

    def _wire(self, page, key):
        """一页建好以后接线：总览页的两个信号（点某一局 → 战绩页翻到那一页、"查看全部"）和主题。

        末尾那句 page_chosen 转发是给第 59 轮那个交互体检用的（探针 3530/3540 拦
        `clicked` 去点每个按钮，点出来的对话框和页内跳转走这条）——平时没人连它，
        Qt 的空信号连接不花钱。"""
        import qt_matches  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        if isinstance(page, qt_overview.OverviewPage):
            page.match_opened.connect(self.open_match)
            page.all_matches.connect(lambda: self.show_page("matches"))
            # ⚠ 第 109 轮：六维图那张卡「详细 →」的信号链**末端落在空壳上** ——
            # `RadarCard.stats_open` → `OverviewPage.stats_clicked`（`qt_overview.py:2820`）
            # 一路都在，窗口这一头**没有一个人接**（只接了 `match_opened` 和 `all_matches`）。
            # `tools/qt_dead.py` 按下去量出来「什么都没发生」，网页那边这颗是去数据页
            if hasattr(page, "stats_clicked"):
                page.stats_clicked.connect(lambda: self.show_page("stats"))
            page.set_theme(self._theme)
        if isinstance(page, qt_matches.MatchesPage):
            # 战绩页「查看录像」：窗内切到录像页，别再弹浏览器（第 60 轮）
            page.watch_video.connect(self.open_video)
        if hasattr(page, "map_opened"):
            # 数据页地图表现里点一个地图名（网页 `/matches?range=season&mode=ranked&map=<图>&stats=1`）：
            # 壳里没有网址，先切到战绩页；带上地图筛选是 `open_id` 那条路以后干的事
            page.map_opened.connect(lambda _name="": self.show_page("matches"))
        if hasattr(page, "review_chosen"):
            # 数据页顶部那条黄提醒（第 80 轮）：网页那边是 `<a href="/matches?review=1">`，
            # 壳里没有网址，先切到战绩页（`open_id` 那条路留给以后带上筛选）
            page.review_chosen.connect(lambda: self.show_page("matches"))
        if hasattr(page, "page_chosen"):
            try:
                page.page_chosen.connect(self.show_page)
            except (TypeError, RuntimeError):
                pass
        # ⚠ 第 108 轮：**每一页**建好都贴一遍现在这套主题。
        # 原来只有 `OverviewPage` 那一支写了 `page.set_theme(self._theme)`，别的页全留缺省的深色：
        # `qt_app.build()` 里那一句 `apply_theme("light")` 跑的时候 `_pages` 还是空的，
        # 页面是之后 `show_page` → `_swap_in` → `_make_page` 才建的（第 61 轮那个骨架）。
        # 于是数据页 `ReviewBanner` / `KdCard` / `RadarCard` 自己 paint 的那些字全按 `#ECEEF2`
        # 画在白底上（KD 4.82、六维图标题、那条黄提醒的文字），QSS 管得到的地方反倒都对。
        setter = getattr(page, "set_theme", None)
        if setter is not None:
            setter(self._theme)
        else:
            applier = getattr(page, "apply_theme", None)
            if applier is not None:
                applier()

    def show_page(self, key, open_id=None):
        """切到某一页。`open_id` = 网页那个 `?open=<id>`：切过去以后顺手把那一局展开
        （录像页点「这一局」、通知里点某一局都用它；有 `open_match` 的页才认）。

        **第一次来这一页先摆骨架**（第 61 轮）：控件树丢到下一帧建。
        以前 `show_page` 里 `self.page(key)` 同步建，实测（探针 4460）
        反馈页 2732 ms、工具页 262 ms、设置页 110 ms 全压在切页那一下，
        界面僵住 —— 维护者的原话是「有时候切换页面会卡顿」。
        摆骨架 0 ms，用户立刻看见这一页的框和「正在准备…」，下一帧真页换进来。
        已经建过的页走下面那条原样的路，一个 `singleShot` 都不多。
        """
        self._clamp_body(key)
        page = self._pages.get(key)
        if page is None and key not in self._building:
            self._building.add(key)
            stub = ComingPage(self._title(key), note="正在准备这一页…")
            self._pages[key] = stub
            self._stubs[key] = stub
            self.pages.addWidget(stub)
            self.pages.setCurrentWidget(stub)
            self.sidebar.select(key)
            self._current = key
            # **两层 singleShot**：第一层让事件循环去画骨架，第二层才建真页。
            # 只套一层的话 `_swap_in` 紧跟在 show_page 后面跑，那一帧还没 paint 过，
            # 骨架白摆 —— 用户看到的一秒钟空白跟以前一模一样（第 61 轮量到的：
            # 反馈页 A 段 2 ms 但 B 段还是 1494 ms，就是骨架没画出来）。
            # 套两层：show_page 返回 → paint 骨架 → 处理第一个 timer → 第二个 timer
            # 里 `_swap_in` 建真页。
            QTimer.singleShot(0, lambda k=key, oid=open_id: self._defer_build(k, oid))
            return True
        self.pages.setCurrentWidget(page)
        self.sidebar.select(key)
        self._current = key
        if open_id is not None:
            opener = getattr(page, "open_match", None)
            if opener is not None:
                opener(open_id)
        #: 第 133 轮：重读钩子（`open_match` 同款 getattr 口径，只有电竞页挂了这个名字）——
        #: 看直播页「右键移出」把新名册存回 settings，切回电竞页时栏和卡上的勾跟着刷新
        #: （brief132 ⑥ 那条账；骨架那条路不用管，真页建的时候 `__init__` 就读文件了）
        resync = getattr(page, "resync_picks", None)
        if resync is not None:
            resync()
        return True

    def _clamp_body(self, key=None):
        """右边那一列最宽 1200（第 83 轮接上 `qt_theme.CONTENT_MAX_W`）。

        网页那边是 `style_base.css:120` 的 `.wrap { max-width: 1200px; margin: 0 auto }` ——
        壳里一直只有那个常量，没人用：1920 的屏上内容会摊满 1680 宽，卡片之间的间距、
        表格的列宽全跟着变。两个观看页是例外，`.wrap.watch-wrap { max-width: none }`
        （`style_watch.css:20`）整幅铺满。
        """
        body = getattr(self, "_body", None)
        if body is None:
            return None
        key = key if key is not None else (self._current or "")
        full = str(key).split(".")[0] in WRAP_PAGES
        cap = 16777215 if full else qt_theme.CONTENT_MAX_W
        body.setMaximumWidth(cap)
        # 宽度下一帧再定：resizeEvent 里侧栏的宽还没跟上，当场算会偏
        QTimer.singleShot(0, self._place_body)
        return None if full else cap

    def _auto_collapse_side(self):
        """设置页点分类那一下：开着就收起（`base.html:501` 那个 `evoAutoCollapseSide`）。"""
        return self.sidebar.auto_collapse_side()

    def eventFilter(self, watched, event):
        """键盘在操作的时候不自动收起（`base.html:521-523`：keydown 记一笔、pointerdown 抹掉）。"""
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            self.sidebar._keyboard = True
            self.sidebar.arm_auto()
        elif kind == QEvent.Type.MouseButtonPress:
            self.sidebar._keyboard = False
            self.sidebar.arm_auto()
        return QMainWindow.eventFilter(self, watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clamp_body()

    def _place_body(self):
        """`.wrap` 的 `margin: 0 auto`：可用宽没到 1200 就铺满，超出的由两边弹簧平分。"""
        body = self._body
        if body is None:
            return None
        avail = max(0, self.width() - (self.sidebar.width() or 240))
        want = min(avail, body.maximumWidth())
        if body.width() != want:
            body.setFixedWidth(want)
        return want

    def current_page(self):
        """现在这一页是哪一个。

        骨架还没换成真页就**先排干**（第 61 轮）：切页摆骨架之后真页要等两层
        `singleShot` 才建，测试里 `show_page` 完立刻 `current_page()` 拿到的是那张
        `ComingPage`，六个测试全挂在 `isinstance(page, 真页类)` 上
        （`AttributeError: 'ComingPage' object has no attribute 'query'` 之类）。
        窗口里永远不进这个分支 —— 事件循环自己就把两个 timer 跑完了。
        """
        if self._current in self._stubs:
            self._swap_in(self._current)
        return self._pages.get(self._current)

    # ---------- 主题 ----------
    def apply_theme(self, theme):
        """贴一套主题：app 上的样式表和 QPalette + 战绩页模型的字色 + 侧边栏那颗按钮。

        `system` = 跟着 Windows 的深浅色走（阶段 1 里侧边栏的按钮按下去就变成具体那一套）。
        """
        follow = theme == qt_theme.FOLLOW
        actual = theme if theme in qt_theme.THEMES else qt_theme.DEFAULT_THEME
        self._theme = actual
        qt_theme.set_current(actual)  # 顶层对话框那些没有爹的控件走这一档
        app = QApplication.instance()
        if app is not None:
            if follow:
                qt_theme.apply(app, actual)
                qt_theme.follow_system(app, on_change=self._system_theme_changed)
            else:
                qt_theme.apply(app, actual)
        self._apply_actual(actual)

    def _apply_actual(self, theme):
        """当前这一页 + 建过的那几页一起换主题（页面自己画的徽章、走势线、横条都记着主题）。"""
        import qt_matches  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        import qt_settings  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）
        page = self.current_page()
        if isinstance(page, qt_matches.MatchesPage):
            page.set_theme(theme)
        for built in self._pages.values():
            setter = getattr(built, "set_theme", None)
            if setter is not None:
                #: ⚠ 第 511 轮：`built is not page` 那个守卫摘了——老守卫把**当前页**让给
                #: 下面 `apply_theme` 那一支，可 `StatsRoot`（`stats.page` 的值）是只带
                #: `set_theme`（`_Themed` 的）、没有 `apply_theme` 的页：当前页是数据页时
                #: 两条支都接不住，**数据页深 ↔ 浅一切整棵子树留旧色**——刷新图标的转圈帧
                #: 停在 dark 的 text `#ECEEF2`（浅主题九页抓图量像素坐实：帧是浅的、
                #: 按钮上挂的还是深的那张）。`_Themed.set_theme` 末尾自己会调
                #: `self.apply_theme()`（`qt_overview.py:228`），两个都有的页多跑一次，无害。
                setter(theme)
                continue
            # ⚠ 第 108 轮：没有 `set_theme` 的页原来只有 `SettingsPage` 那一支被捞起来，
            # 别的页**一次都没人喊**（`getattr` 按名字找，`_Themed` 那一族才有 `set_theme`）。
            # 数据页就是这一支：QSS 管得到的地方都对，自己 paint 的那些数字和标题留在深色
            # （KD 4.82、六维图标题在白底上几乎看不见）
            applier = getattr(built, "apply_theme", None)
            if applier is not None:
                applier()
                continue
            if isinstance(built, qt_settings.SettingsPage):
                # `SettingsPage` 只有 `apply_theme()`，不吃主题参数（2026-12-21 第 80 轮）：
                # 它是 `_Themed` 那一族的老写法，颜色在 `apply_theme` 里自己 `colors()`。
                # 上面那个 `getattr(built, "set_theme", None)` 按名字找，抓不到 →
                # **设置页深 ↔ 浅一切就留一套旧色**（`qt_side` / `qt_messages` / `qt_notice`
                # 那一族也是只有 `apply_theme`，以后挂上去照样吃这一支）。
                built.apply_theme()
        self.sidebar.set_icons(theme)
        self.sidebar.set_theme_icon(theme, "light" if theme == "dark" else "dark")
        # ⚠ 第 108 轮：侧边栏下面那三块（Evo 占用、素材池、头像）**不是页面**，
        # 上面那个循环走的是 `self._pages`。`qt_side` 那一族只有 `apply_theme()`、没有 `set_theme()`，
        # 深浅一切就留一套旧色 —— 两张小卡的标题在浅色底下是 `#ECEEF2`（白字白底，看不见）。
        # 上面那段注释里点名的 `qt_side` / `qt_messages` / `qt_notice`，页面那一支修了、这一支漏了
        side = getattr(self.sidebar, "side", None)  # ⚠ 是**侧边栏**那个 `side`（`qt_app.py:183`），不是窗口的
        if side is not None:
            setter = getattr(side, "set_theme", None)
            if setter is not None:
                setter(theme)  # `qt_side` 那一族是 `_Themed`，`set_theme` 会连着 `_theme` 一起换
            else:
                side.apply_theme()
        titlebar = getattr(self, "titlebar", None)
        if titlebar is not None:
            titlebar.set_theme(theme)

    def _system_theme_changed(self, theme):
        """跟随系统时系统变了：换掉模型和侧边栏（样式表跟 QPalette 是 follow_system 自己换的）。"""
        self._theme = theme
        self._apply_actual(theme)

    def toggle_theme(self):
        theme = "light" if self._theme == "dark" else "dark"
        self.apply_theme(theme)
        qt_theme.remember_theme(self, theme)
        return theme

    def current_theme(self):
        return self._theme

    # ---------- 图标 ----------
    def set_icon(self):
        assets = Path(__file__).resolve().parent.parent / "assets"
        for name in ("evo.ico", "icon.ico", "evo.png"):
            for root in (assets, DATA_DIR):
                path = Path(root) / name
                if path.exists():
                    self.setWindowIcon(QIcon(str(path)))
                    return


# ---------- 入口 ----------

def updater_known():
    """`update_check.known_newer()`（上次检查发现的新版本，确实比现在装的新）。

    ⚠ 横幅和那几颗按钮都要它：`updater.state(latest)` 的第一个参数就是它。
    单独一个函数是因为 `qt_update.current()` 那边也调，两边要的是**同一份**（测试里换得掉）。"""
    try:
        import update_check

        return update_check.known_newer()
    except Exception:  # noqa: BLE001
        return None


def build(argv=None):
    """建好 QApplication 和窗口，不 exec（测试用）。返回 (app, window)。"""
    global PAGE_LIMIT
    parser = argparse.ArgumentParser(description="Evo 的 Qt 壳")
    parser.add_argument("--theme", choices=("dark", "light", "system"), help="主题；不写用上次记的")
    parser.add_argument("--db", help="数据库文件（不写用数据文件夹里的）")
    parser.add_argument("--limit", type=int, default=PAGE_LIMIT, help="一页多少局")
    parser.add_argument("--panel-url", help="面板的地址；占位页的「在浏览器里打开」用它")
    args, rest = parser.parse_known_args(argv)

    if args.limit and args.limit > 0:
        PAGE_LIMIT = args.limit

    app = QApplication.instance() or QApplication(rest or sys.argv[:1])
    app.setApplicationName("Evo")
    qt_theme.register_fonts()
    #: ⚠ 第 209 轮：禁用面——:disabled 的光标回落（web 那边全是 cursor:default）
    import qt_cursor

    qt_cursor.install(app)

    #: ⚠ 第 504 轮：`storage.connect(None)` 炸 `Path(None)` TypeError——不写 --db 时
    #: args.db 是 None，conn 恒 None、连库那五页（总览/战绩/录像/数据/开箱）全落
    #: ComingPage 占位「这一页还没搬到 Qt 壳里」。解析成 storage.DB_PATH（paths 那边
    #: DATA_DIR/data/evo.db，跟托盘 evo_app 同一条路）再连。
    db = args.db or str(storage.DB_PATH)
    conn = None
    try:
        conn = storage.connect(db)
    except Exception as exc:  # noqa: BLE001 库打不开也要能开窗（表格显示空的）
        log.warning("数据库打不开：%s", exc)

    window = EvoWindow(conn=conn, panel_base=args.panel_url, db_path=db)
    window.apply_theme(args.theme if args.theme in qt_theme.THEMES else qt_theme.load_theme())
    return app, window


def main(argv=None):
    app, window = build(argv)
    window.show()
    return app.exec()


# 第 108 轮：`qt_esports` / `qt_esports_watch` 改成用到了才 import（冷启动 0.613 → 0.42 秒）。
# 这两条名字留在模块级 `__getattr__` 里，`qt_app.qt_esports.Xxx` 那种写法照旧 ——
# 第一次访问时真 import 一下、缓存进 `globals()`，之后就是普通属性
# 第 108 轮 `tools/qt_bench.py` 量的：`import qt_app` 那 0.255 秒里，十一个**页面**模块各带一条
# 依赖链（`qt_feedback` 202 ms → `feedback` 55 ms、`qt_overview` 145 ms → `panel_overview`
# 101 ms → `flask` 82 ms、`qt_esports` 200 ms → `esports_data` 60 ms）。
# 页面全是**用到才建**的（`page()` 一条分支一个），那 11 条链在冷启动里纯属白拉。
# 摘掉模块级 import、留在这个表里：`qt_app.qt_matches.Xxx` 那种写法照旧能用
# （第一次访问真 import 一下、缓存进 `globals()`，之后就是普通属性）。
# 留下的三条是真·启动就要的：`qt_side`（侧边栏）、`qt_overview`（第一页）、
# `qt_model`（`PAGE_LIMIT = qt_model.PER_PAGE` 是模块级常量）
_LAZY = ("qt_account", "qt_ask", "qt_chrome", "qt_esports", "qt_esports_watch", "qt_feedback", "qt_matches",
         "qt_messages", "qt_packs", "qt_rec_settings", "qt_recordings", "qt_recordings_watch",
         "qt_settings", "qt_stats", "qt_tools")


def __getattr__(name):
    if name in _LAZY:
        module = importlib.import_module(name)
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    raise SystemExit(main())
