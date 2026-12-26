"""Evo 窗口的自带外框：34 像素的标题栏、三颗窗口按钮、无边框窗口的命中测试、Win11 的四角圆角。

Evo 窗口原来是 pywebview 的 `frameless=True` 加 Win32 那一套（code/app_window.py）：标题栏画在
HTML 里（panel/templates/base.html 的 .titlebar），拖动和改大小靠 WM_NCLBUTTONDOWN 假按下，
四角靠 DwmSetWindowAttribute。Qt 这边把同样的事做一遍，**尺寸和颜色照抄 style_base.css**
（原则 6：界面沿用面板那一套）：

    标题栏 34 高、底色 --titlebar-bg、下边一条 --border
    左边 EVO（12 像素、字距 2、muted），网页那边左边还有个 18 像素的应用图标
    右边三颗 46 宽的按钮，悬停 --nav-on-bg；关闭那颗悬停 #E81123
    改大小的热区照抄 .resize-edge：上 4、下 5、左右 5、四角 8

和 app_window.py 那套的区别只有一处，但是关键：命中测试走 **WM_NCHITTEST**（回 HTCAPTION），
不是先收到 WM_NCLBUTTONDOWN 再自己发假消息。回 HTCAPTION 之后拖动、双击最大化、Win + ↑ / ↓ / ← / →、
拖到屏幕顶最大化都还是 Windows 自己管，一行代码都不用写。

网页那边也有一条标题栏（base.html），阶段 4 逐页搬的时候模板要按「壳是不是 Qt」把它藏掉，
不然两条叠着——这条阶段 4 写进 docs/面板.md。

运行：python code/qt_chrome.py    （单开一条标题栏，截图到 %TEMP%\\qtchrome.png）
"""

import ctypes
import ctypes.wintypes
import logging
import os
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

import qt_theme

log = logging.getLogger("evo")

# WM_NCHITTEST 的返回码（winuser.h）
HT_CLIENT = 1
HT_CAPTION = 2
HT_LEFT = 10
HT_RIGHT = 11
HT_TOP = 12
HT_TOPLEFT = 13
HT_TOPRIGHT = 14
HT_BOTTOM = 15
HT_BOTTOMLEFT = 16
HT_BOTTOMRIGHT = 17
WM_NCHITTEST = 0x0084
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2

# 改大小的热区宽度（base.html 的 .resize-edge）
EDGE_TOP = 4
EDGE_BOTTOM = 5
EDGE_SIDE = 5
EDGE_CORNER = 8
ICON_PX = 10  # 三颗按钮的图标边长（base.html 里是 10×10）

#: 三颗按钮的图标（10×10 的 viewBox、1 像素描边，和 base.html 里那三个一模一样）
WIN_ICONS = {
    "min": '<path d="M0 5 H10"></path>',
    "max": '<rect x="0.5" y="0.5" width="9" height="9"></rect>',
    "restore": ('<rect x="0.5" y="2.5" width="7" height="7"></rect>'
                '<path d="M2.5 2.5 V0.5 H9.5 V7.5 H7.5"></path>'),
    "close": '<path d="M0 0 L10 10 M10 0 L0 10"></path>',
}

if sys.platform == "win32":
    try:
        _dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:  # 连 dwmapi 都没有的机器：不圆角就算了
        _dwmapi = None
else:
    _dwmapi = None


def win_icon(name, theme):
    """三颗按钮的图标：平时 muted 字色，选中 / 激活换 text 字色（网页 .win-btn:hover 就是换 color）。

    PySide6 的 QIcon.Mode 没有 C++ 那个 Preferred，悬停跟着激活那张走。
    """
    from PySide6.QtGui import QIcon

    palette = qt_theme.colors(theme)
    body = WIN_ICONS[name]
    icon = QIcon()
    icon.addPixmap(qt_theme.svg_pixmap(body, palette["muted"], ICON_PX, viewbox=ICON_PX, stroke=1),
                   QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(qt_theme.svg_pixmap(body, palette["text"], ICON_PX, viewbox=ICON_PX, stroke=1),
                   QIcon.Mode.Active, QIcon.State.Off)
    return icon


class TitleBar(QWidget):
    """标题栏：左边 EVO、右边最小化 / 最大化 / 关闭。盖在窗口最上面（QMainWindow.setMenuWidget）。

    ⚠ 第 390 轮复查：`base.html:45-121` 6 处 aria-hidden="true"——min/max/restore/close
    窗口按钮 svg（10 像素那种小图标）+ window-frame 装饰框 + svg 18。壳里那三颗按钮是
    QToolButton setText(glyph) 手搓字形 + accessibleName（「最小化」「最大化 / 还原」「关闭」）
    ——字形是装饰、name 是语义（aria-hidden 等价，这条是复查）。window-frame 壳里没有
    （原生 Qt 窗口自带外框）。:121 那颗 svg 18 是页面顶部装饰，同路。

    拖动、改大小都是 WM_NCHITTEST 那套（见 install()），这三颗按钮自己收点击：
    标题栏右边 138 像素在命中测试里回 HT_CLIENT，所以点得到。
    标题栏右边 138 像素在命中测试里回 HT_CLIENT，所以点得到。

    ⚠ 第 457 轮复查（P2 aria-label 面）：`base.html` 5 条 aria-label 壳侧对账——
    最小化/最大化/关闭（:44/:47/:51 → :142 btn.setAccessibleName，390 轮已收）·
    搬数据的进度（:125 → 壳侧 QProgressBar 顶着）· 操作提示（:580 → toast-stack
    顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, window, name="EVO"):
        super().__init__(window)
        self.setObjectName("evoTitlebar")
        self.setFixedHeight(qt_theme.TITLEBAR_H)
        # 普通 QWidget 子类不画 QSS 的背景和边框，得先声明自己是个能上样式的 QWidget
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._window = window
        self.name = QLabel(name)
        self.name.setObjectName("evoTitleName")
        # letter-spacing 不是 QSS 属性，只能给字体加（网页 12 像素的字加 2 像素 = 117%）
        font = self.name.font()
        font.setLetterSpacing(font.SpacingType.PercentageSpacing, 117)
        self.name.setFont(font)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 0, 0)  # 网页 .titlebar-drag 的 padding-left
        row.setSpacing(8)
        row.addWidget(self.name)
        row.addStretch(1)
        self.min_btn = self._button("evoWinBtn", "最小化")
        self.max_btn = self._button("evoWinBtn", "最大化 / 还原")
        self.close_btn = self._button("evoWinClose", "关闭")
        for btn in (self.min_btn, self.max_btn, self.close_btn):
            btn.setFixedWidth(qt_theme.WIN_BTN_W)
            row.addWidget(btn)
        self.min_btn.clicked.connect(self._minimize)
        self.max_btn.clicked.connect(self.toggle_maximize)
        self.close_btn.clicked.connect(self._close)
        self.set_theme(qt_theme.DEFAULT_THEME)

    def _button(self, object_name, tip):
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setToolTip(tip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.ArrowCursor)
        btn.setAccessibleName(tip)
        btn.setIconSize(QSize(ICON_PX, ICON_PX))
        btn.setAutoRaise(False)
        return btn

    # ---------- 三颗按钮 ----------
    def _minimize(self):
        window = self._window
        if window is not None:
            window.showMinimized()

    def _close(self):
        window = self._window
        if window is not None:
            window.close()

    def toggle_maximize(self):
        window = self._window
        if window is None:
            return False
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        return window.isMaximized()

    def set_maximized(self, maximized):
        """最大化 / 还原时换图标（网页是 .win-maximized 换 .icon-restore）。"""
        name = "restore" if maximized else "max"
        self.max_btn.setIcon(win_icon(name, self._theme))
        self.max_btn.setToolTip("还原" if maximized else "最大化")

    # ---------- 主题 ----------
    def set_theme(self, theme):
        self._theme = theme
        self.set_maximized(self._window.isMaximized() if self._window is not None else False)
        self.min_btn.setIcon(win_icon("min", theme))
        self.close_btn.setIcon(win_icon("close", theme))

    def set_name(self, text):
        self.name.setText(text)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and self._window is not None:
            self.set_maximized(self._window.isMaximized())


def hit_at(win, x, y):
    """窗口里一个点（相对左上角的逻辑坐标）该算哪块命中区。

    纯函数：测试直接喂坐标验那九块区域，不用造 MSG。
    上边那 4 像素压在标题栏上面先判——网页那边 .resize-edge 的 z-index（1001）也比 .titlebar
    （1000）高，右上角那 8 像素同理归角。
    """
    width, height = win.width(), win.height()
    if y < EDGE_TOP:
        if x < EDGE_CORNER:
            return HT_TOPLEFT
        if x >= width - EDGE_CORNER:
            return HT_TOPRIGHT
        return HT_TOP
    if y < qt_theme.TITLEBAR_H:
        # 标题栏：右边三颗按钮那块留给 Qt 收点击，其余都算标题栏（可拖、可双击最大化）
        if x >= width - qt_theme.WIN_BTN_W * 3:
            return HT_CLIENT
        return HT_CAPTION
    if win.isMaximized():
        return HT_CLIENT  # 最大化时不给热区（网页 .win-maximized .resize-edge 也是 display:none）
    if y >= height - EDGE_BOTTOM:
        if x < EDGE_CORNER:
            return HT_BOTTOMLEFT
        if x >= width - EDGE_CORNER:
            return HT_BOTTOMRIGHT
        return HT_BOTTOM
    if x < EDGE_SIDE:
        return HT_LEFT
    if x >= width - EDGE_SIDE:
        return HT_RIGHT
    return HT_CLIENT


class NcHitFilter(QAbstractNativeEventFilter):
    """把 WM_NCHITTEST 的答案改成 hit_at() 算的那块。装一次，管所有装过外框的窗口。

    答案不写在 MSG 里：Qt 的签名是 nativeEventFilter(eventType, message) -> (bool, qintptr)，
    第二个返回值就是 Windows 要的 LRESULT（ctypes 的 wintypes.MSG 连 lResult 那个字段都没有）。
    """

    def __init__(self, window):
        super().__init__()
        self._window = window

    def nativeEventFilter(self, eventType, message):
        if eventType != b"windows_generic_MSG":
            return False, 0
        msg = ctypes.wintypes.MSG.from_address(int(message))
        if msg.message != WM_NCHITTEST:
            return False, 0
        win = self._window
        if not win.isVisible() or win.isMinimized():
            return False, 0
        packed_x, packed_y = msg.lParam & 0xFFFF, (msg.lParam >> 16) & 0xFFFF
        x = packed_x - 65536 if packed_x > 32767 else packed_x  # 副屏在左边或上面时是负数
        y = packed_y - 65536 if packed_y > 32767 else packed_y
        geo = win.frameGeometry()
        return True, hit_at(win, x - geo.x(), y - geo.y())


def round_corners(widget, rounded=True):
    """Win11 的四角：2 = 圆角，1 = 直角（真全屏时给直角）。旧版 Windows 不认就算了。"""
    if _dwmapi is None:
        return False
    value = ctypes.c_int(DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND)
    try:
        _dwmapi.DwmSetWindowAttribute(int(widget.winId()), DWMWA_WINDOW_CORNER_PREFERENCE,
                                      ctypes.byref(value), ctypes.sizeof(value))
    except OSError as exc:
        log.debug("四角圆角设不上：%s", exc)
        return False
    return True


def install(window):
    """给窗口装上自己的外框：去掉系统标题栏、加一条标题栏、接上命中测试。

    标题栏用 QMainWindow.setMenuWidget()——那个槽就是「盖在 centralWidget 上面的一条」，
    正好横跨侧边栏和页面（网页那条是 position:fixed 铺满整行）。
    """
    from PySide6.QtWidgets import QApplication

    window.setWindowFlags(window.windowFlags() | Qt.WindowType.FramelessWindowHint)
    titlebar = TitleBar(window)
    window.titlebar = titlebar
    window.setMenuWidget(titlebar)
    app = QApplication.instance()
    if app is not None:
        app.installNativeEventFilter(NcHitFilter(window))
    return titlebar


#: 第 120 轮补的（`tests/test_qt_chrome.py` 那一组要拿它数公开名）：这个模块以前没有
#: `__all__`，全仓库 45 个 `qt_*.py` 就它一个没有。名单 = 顶层那些不以 `_` 开头的名字，
#: 一个不多一个不少（`_dwmapi` / `re` / `sys` 那些都不算）
__all__ = ["HT_CLIENT", "HT_CAPTION", "HT_LEFT", "HT_RIGHT", "HT_TOP", "HT_TOPLEFT", "HT_TOPRIGHT",
           "HT_BOTTOM", "HT_BOTTOMLEFT", "HT_BOTTOMRIGHT", "WM_NCHITTEST", "DWMWA_WINDOW_CORNER_PREFERENCE",
           "DWMWCP_DONOTROUND", "DWMWCP_ROUND", "EDGE_TOP", "EDGE_BOTTOM", "EDGE_SIDE", "EDGE_CORNER",
           "ICON_PX", "WIN_ICONS", "win_icon", "TitleBar", "hit_at", "NcHitFilter", "round_corners", "install",
           "main"]


def main():
    """单开一条标题栏看看长什么样（不用整个窗口）。"""
    from PySide6.QtWidgets import QApplication

    qt_theme.register_fonts()
    app = QApplication([])
    qt_theme.apply(app, "dark")
    bar = TitleBar(None)
    bar.resize(1280, qt_theme.TITLEBAR_H)
    bar.show()
    shot = bar.grab()
    path = os.path.join(os.environ.get("TEMP", r"C:\Windows\Temp"), "qtchrome.png")
    shot.save(path)
    print(f"{path}  {shot.width()}×{shot.height()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())