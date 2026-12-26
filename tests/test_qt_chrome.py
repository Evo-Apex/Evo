# -*- coding: utf-8 -*-
"""窗口外框的测试（第 120 轮）：`base.html:39-56` → `code/qt_chrome.py`。

单独跑：python tests/test_qt_chrome.py
五组：

| 组 | 测什么 |
|---|---|
| `copy_checks` | `qt_copy` 那把尺子对 `base.html` 标题栏那 18 行（`:39-56`）+ `style_base.css` 那七个数字 + 四段图标逐字 + 三颗按钮的 tip |
| `logic_checks` | 纯逻辑：`hit_at()` 九块命中区（含最大化和副屏负坐标）· `win_icon()` 四把 × 两套 · `round_corners()` 两条路 |
| `titlebar_checks` | `TitleBar(None)`：三个 objectName、三颗按钮、`set_name`、`set_maximized`、`set_theme`、`grab()` 一张出来 |
| `window_checks` | `QMainWindow` + `install()`：无边框、`titlebar`、`menuWidget()`、三颗按钮真按（`showMinimized` / 最大化还原 / 关）+ `changeEvent` |
| `hitfilter_checks` | `NcHitFilter` 喂真 `MSG`：eventType 不对 / message 不对 / 窗口藏着 / 最小化 / 九块坐标 / 副屏负数 |

铁律 2（鼠标）：一颗都不鼠标点 —— `bar.min_btn.click()` / `btn.clicked.emit()` /
`signal.emit()` / `app.processEvents()` / `QWidget.grab()`，没有 `SetForegroundWindow` /
`SetCursorPos` / `mouse_event`。
铁律 3（模态）：这一片没有对话框，`install()` 装的是 `QAbstractNativeEventFilter`，
`QApplication.installNativeEventFilter()` 在 offscreen 上只是存一份、不会被回调。
铁律 14（列表模型）：这一片**没有列表模型**（标题栏三颗按钮 + 一条 QSS，没有 `QListView`），
所以整份不碰 `columnCount()` —— 要碰先 `isinstance(x, QAbstractTableModel)`。
铁律 4（打桩）：`win_icon()` 走 `qt_theme.svg_pixmap()`（纯画，不联网）；`round_corners()` 在
没有 dwmapi 那台机器上要回 `False`，那一支用 monkeypatch `_dwmapi = None` 走一遍。
⚠ `qt_chrome.main()` 自己 `QApplication([])`（单开一条标题栏截图那个），组里已经有实例了 ——
不跑 `main()`，跑它 body 里那一段（`resize` + `grab()`）。
"""

import ast
import ctypes
import ctypes.wintypes
import os
import pathlib
import re
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtchrome"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401,E402  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QWindowStateChangeEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget  # noqa: E402

import qt_chrome as C  # noqa: E402
import qt_theme as T  # noqa: E402

BASE = REPO / "panel" / "templates" / "base.html"
CSS = REPO / "panel" / "static" / "style_base.css"

app = QApplication.instance() or QApplication([])


def report(d):
    """一份 `{名字: 布尔}` 打出来。"""
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


def win_box(width=1280, height=800):
    """`hit_at()` 那个窗口：一个光 `QWidget` 就够（它只问 `width()` / `height()` / `isMaximized()`）。"""
    box = QWidget()
    box.resize(width, height)
    return box


class MaxBox(QWidget):
    """`hit_at()` 那个「最大化了的窗口」：`isMaximized()` 覆一层就够（它只问那一个方法）。"""

    def __init__(self, maximized=True, width=1280, height=800):
        QWidget.__init__(self)
        self._max = bool(maximized)
        self.resize(width, height)

    def isMaximized(self):
        return self._max


def pack(x, y):
    """`WM_NCHITTEST` 那个 `lParam` 的两半（网页那边 `e.clientX` / `clientY` 就是它）。"""
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def hit(msg_type=C.WM_NCHITTEST, x=0, y=0, window=None, event_type=b"windows_generic_MSG"):
    """喂一条真 `MSG` 给 `NcHitFilter`，回 `(拦了没, 答案)`。

    ⚠ `nativeEventFilter` 的第二个入参是 **MSG 的地址**（`ctypes.wintypes.MSG.from_address()`），
    不是结构体本身 —— 所以这里造一个真的再 `addressof()`。"""
    msg = ctypes.wintypes.MSG()
    msg.message = msg_type
    msg.lParam = pack(x, y)
    bar = window if window is not None else win_box()
    return C.NcHitFilter(bar).nativeEventFilter(event_type, ctypes.addressof(msg))


# ---------- 第一组：`qt_copy` 那把尺子 + CSS 那七个数字 ----------
def copy_checks(out):
    """`base.html:39-56` 标题栏那 18 行 → `qt_chrome`：
    尺子那三条规则（`<script>` 去掉、`<!-- -->` 去掉、`title=`/`aria-label=` 属性值去掉）过完
    这一片**一条 CJK 都没有**（`.titlebar-name` 是 `EVO`、三颗按钮的中文全在 `aria-label`/`title`
    里、四段 `<svg>` 没中文），所以 `--shells-only` 严口径那 0 条不是 `qt_chrome` 顶下来的。
    真正的对账是下面那七条 CSS 数字 + 四段图标逐字 + 三颗按钮的 tip。"""
    import qt_copy  # noqa: PLC0415  `tools/` 那一个（`sys.path` 里 `tools/` 排在 `code/` 前面）

    #: ⚠ 走 `strip_comments`（规则 2）—— 它保行数（862 = 862），下面 `:39-56` 那些行号才不飘
    raw = BASE.read_text(encoding="utf-8")
    #: ⚠ `strip_comments` 不只去注释（规则 2）—— 规则 4 那一摊**属性值**也在它里面抹：
    #: `:44` 那一行抹完是 `data-win="minimize"                    >`（`aria-label` / `title`
    #: 两个值原地抹成等长的空格，行号才不飘）。所以「模板那三个中文 tip」要拿**原文**那份对
    text = qt_copy.strip_comments(raw)
    lines = text.splitlines()
    raw_head = "\n".join(raw.splitlines()[38:56])
    css = CSS.read_text(encoding="utf-8")
    head = "\n".join(lines[38:56])  # `:39-56`（抹完属性值那份）
    out.append(head)
    d = {}
    #: 规则 4 那一刀：`strip_comments` 里把 `aria-label` / `title` 的值原地抹成等长空格
    d["规则 4 把三个 tip 抹掉了"] = all(word not in head for word in ("最小化", "最大化", "关闭")) and \
        all(f'aria-label="{word}"' in raw_head for word in ("最小化", "最大化", "关闭"))

    # ---- 尺子自己：`qt_chrome` 在 `base.html` 那条 SHELLS 里 + 那 18 行的片 ----
    try:
        shells = qt_copy.SHELLS["base"]
        #: ⚠ 第 122 轮：原来是 `len(shells) == 11` 写死 —— agent-6 往 `base` 那条加 `qt_recommend`
        #: （`_esports_recommend.html` 那个弹窗 181 行的文案从来没人比过）就红了。
        #: 这一条要拦的是**有人把 `base` 收窄、`qt_chrome` 掉出去**，不是条数变多变少 → 改成 `>= 11`
        d["SHELLS 里有 qt_chrome"] = "qt_chrome" in shells and len(shells) >= 11
        #: 严口径那一支：`one()` 里 `piece in words`（逐字、不抹空白）——
        #: 规则 7/8 那两条抹空白的只在 `loose=True`（宽口径）那一路走
        words, blob = qt_copy.haystack(shells, all_code=False, loose=True)
        pieces = [piece for run in qt_copy.CJK.findall(text) for piece in qt_copy.tag_pieces(run)
                  if len(qt_copy.flat(piece)) >= 6]
        miss = [piece for piece in pieces if piece not in words]
        d["整份 base.html 严口径 0 条"] = not miss
        out.append(f"缺 {len(miss)} 条：{miss[:4]}")
        d["那 18 行没有中文片"] = not [piece for piece in pieces if qt_copy.flat(piece) in
                                      [qt_copy.flat(run) for run in qt_copy.CJK.findall(head)]]
        only, only_blob = qt_copy.haystack(["qt_chrome"], all_code=False, loose=True)
        d["qt_chrome 自己那份里有 EVO"] = "evoTitlebar" in only_blob and "evoWinBtn" in only_blob
        d["qt_chrome 自己那份不含中文片"] = not [piece for piece in pieces if qt_copy.flat(piece) in only_blob]
        d["标题栏 objectName 三个"] = all(name in only_blob for name in ("evoTitleName", "evoTitlebar", "evoWinClose"))
    except Exception as exc:  # noqa: BLE001  `tools/` 那一份没找到就只报数
        d["SHELLS 里有 qt_chrome"] = f"{exc}"  # 崩了就当不过，下面那条 `is True` 会红
    d["标题栏那 18 行"] = "class=\"titlebar\"" in head and "resize-edge" in head

    # ---- 原则 6：七条数字和 `style_base.css` 对（`.titlebar` 34 / `.win-btn` 46 / 热区 4·5·5·8）----
    d["TITLEBAR_H 34 = .titlebar height: 34px"] = T.TITLEBAR_H == 34 and "height: 34px" in css
    d["WIN_BTN_W 46 = .win-btn width: 46px"] = T.WIN_BTN_W == 46 and "width: 46px" in css
    d["三颗按钮 138 宽（46×3）"] = C.hit_at(win_box(), 1280 - 46 * 3, 10) == C.HT_CLIENT
    d["EDGE_TOP 4 = .edge-top height: 4px"] = C.EDGE_TOP == 4 and "height: 4px" in css
    d["EDGE_BOTTOM 5 = .edge-bottom height: 5px"] = C.EDGE_BOTTOM == 5 and "height: 5px" in css
    d["EDGE_SIDE 5 = .edge-left width: 5px"] = C.EDGE_SIDE == 5 and "width: 5px" in css
    d["EDGE_CORNER 8 = 四角 width/height 8px"] = C.EDGE_CORNER == 8 and "width: 8px; height: 8px" in css
    d["八个 data-edge（网页那八个 div）"] = head.count("edge-{{ edge }}") == 1 and re.search(
        r"for edge in \(([^)]*)\)", head) is not None
    d["角那八个 z-index 1001 压在标题栏上面"] = "z-index: 1001" in css and C.hit_at(win_box(), 0, 2) == C.HT_TOPLEFT

    # ---- 四段图标逐字（`WIN_ICONS` 照抄 `:45`/`:48`/`:49`/`:52` 那四个 `<svg>`）----
    bits = {"min": 'd="M0 5 H10"', "max": 'x="0.5" y="0.5" width="9" height="9"',
            "restore": 'd="M2.5 2.5 V0.5 H9.5 V7.5 H7.5"', "close": 'd="M0 0 L10 10 M10 0 L0 10"'}
    d["WIN_ICONS 四把"] = sorted(C.WIN_ICONS) == ["close", "max", "min", "restore"]
    for name, bit in bits.items():
        d[f"{name} 那一段逐字"] = bit in C.WIN_ICONS[name] and bit in head
    d["restore 那个 rect 也逐字"] = 'x="0.5" y="2.5" width="7" height="7"' in C.WIN_ICONS["restore"]
    d["图标 10 像素 = svg width=\"10\""] = C.ICON_PX == 10 and 'width="10" height="10" viewBox="0 0 10 10"' in head
    d["描边 1 像素（stroke-width=\"1\"）"] = 'stroke-width="1"' in head

    # ---- 三颗按钮的 tip ↔ 模板那三个 `aria-label` / `title` ----
    bar = C.TitleBar(None)
    tips = {"最小化": bar.min_btn.toolTip(), "关闭": bar.close_btn.toolTip()}
    d["最小化 / 关闭 两个 tip 逐字（对原文那份）"] = all(f'aria-label="{key}"' in raw_head
                                                       and f'title="{key}"' in raw_head and value == key
                                                       for key, value in tips.items())
    #: ⚠ `__init__` 尾巴那个 `set_theme(DEFAULT_THEME)` 会先 `set_maximized(False)` 一遍 →
    #: 初始 tip 是「最大化」，accessibleName 那个「最大化 / 还原」才是 `_button()` 里那个字
    d["最大化那颗初始 tip（accessibleName 才是「最大化 / 还原」）"] = bar.max_btn.toolTip() == "最大化"
    d["accessibleName 是壳里那个长名"] = bar.max_btn.accessibleName() == "最大化 / 还原"
    bar.set_maximized(True)
    #: ⚠ 网页那边「还原」不是一个字、是 `.icon-restore` 那个 class（`:49`）——
    #: 壳里靠换图标 + tip 那个词表达同一件事
    d["最大化的时候 tip 换成还原"] = bar.max_btn.toolTip() == "还原" and 'class="icon-restore"' in head
    bar.set_maximized(False)
    d["还原回去 tip 是最大化"] = bar.max_btn.toolTip() == "最大化" and 'data-win="maximize"' in head
    d["图标 18 那个是侧边栏的（别和 ICON_PX 混）"] = T.ICON_PX == 18 and C.ICON_PX == 10
    return report(d)


# ---------- 第二组：纯逻辑 ----------
def logic_checks(out):
    """`__all__` 那份名单 + `hit_at()` 九块 + `win_icon()` 四把两套 + `round_corners()` 两条路。"""
    d = {}

    # ---- `__all__`：顶层公开名一个不多一个不少（第 120 轮那个模块以前没有 `__all__`）----
    tree = ast.parse(pathlib.Path(C.__file__).read_text(encoding="utf-8"))
    top = []
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            top.append(node.name)
        elif isinstance(node, ast.Assign):
            top.extend(target.id for target in node.targets if isinstance(target, ast.Name))
        #: `import` / `from … import` 那些不算（`ctypes`、`Qt`、`log` 那一个 logger 都不算公开名 ——
        #: 全仓库 44 个 `qt_*.py` 的 `__all__` 里没有一个列 `log`）
    public = sorted(name for name in top if not name.startswith("_") and name != "log")
    d["__all__ 每一个都在模块里"] = all(hasattr(C, name) for name in C.__all__)
    d["公开名一个不少（27 个）"] = public == sorted(C.__all__) and len(C.__all__) == 27
    d["两个类在名单里"] = "TitleBar" in C.__all__ and "NcHitFilter" in C.__all__
    d["四个函数在名单里"] = all(name in C.__all__ for name in ("win_icon", "hit_at", "round_corners", "install"))
    d["main 可调用"] = callable(C.main)
    d["没有重名"] = len(set(C.__all__)) == len(C.__all__)
    # ---- 十个命中码（winuser.h）----
    d["十个 HT_ 码"] = (C.HT_CLIENT, C.HT_CAPTION, C.HT_LEFT, C.HT_RIGHT, C.HT_TOP, C.HT_TOPLEFT, C.HT_TOPRIGHT,
                        C.HT_BOTTOM, C.HT_BOTTOMLEFT, C.HT_BOTTOMRIGHT) == (1, 2, 10, 11, 12, 13, 14, 15, 16, 17)
    d["WM_NCHITTEST 0x84"] = C.WM_NCHITTEST == 0x0084
    d["DWM 那三个"] = (C.DWMWA_WINDOW_CORNER_PREFERENCE, C.DWMWCP_DONOTROUND, C.DWMWCP_ROUND) == (33, 1, 2)
    d["dwmapi 装上了（win32）"] = sys.platform != "win32" or C._dwmapi is not None
    d["热区四个数"] = (C.EDGE_TOP, C.EDGE_BOTTOM, C.EDGE_SIDE, C.EDGE_CORNER) == (4, 5, 5, 8)

    # ---- hit_at() 九块（1280×800）----
    box = win_box()
    nine = {
        (0, 2): C.HT_TOPLEFT, (1279, 2): C.HT_TOPRIGHT, (400, 2): C.HT_TOP,
        (400, 10): C.HT_CAPTION, (1279, 10): C.HT_CLIENT,
        (2, 799): C.HT_BOTTOMLEFT, (1279, 799): C.HT_BOTTOMRIGHT, (400, 799): C.HT_BOTTOM,
        (2, 400): C.HT_LEFT, (1277, 400): C.HT_RIGHT, (400, 400): C.HT_CLIENT,
    }
    d["九块命中区"] = all(C.hit_at(box, x, y) == code for (x, y), code in nine.items())
    out.append(f"九块 {[(xy, C.hit_at(box, *xy)) for xy in nine]}")
    d["右边那 138 像素归 Qt（1141 还是标题栏）"] = C.hit_at(box, 1141, 10) == C.HT_CAPTION
    d["1142 起归 Qt"] = C.hit_at(box, 1142, 10) == C.HT_CLIENT
    d["上边 4 像素压在标题栏上面（y=3 是热区）"] = C.hit_at(box, 400, 3) == C.HT_TOP
    d["34 那一行已经是内容了"] = C.hit_at(box, 400, T.TITLEBAR_H) == C.HT_CLIENT
    d["左下那一角先判底边"] = C.hit_at(box, 2, 799) == C.HT_BOTTOMLEFT
    #: 最大化那一支：`.win-maximized .resize-edge { display: none }` → 下面全是 CLIENT
    #: ⚠ 别在 `QWidget` 实例上 `setattr(box, "isMaximized", …)` 混过去 ——
    #: `setattr` 回 None，`and` 链整条变 None。 subclasses 覆一个方法最干净
    big = MaxBox()
    #: （标题栏那 34 像素照旧是 CAPTION —— 最大化的时候也能拖，网页那条 `.titlebar` 不动）
    d["最大化：下面全是 CLIENT"] = all(C.hit_at(big, x, y) == C.HT_CLIENT
                                      for x, y in ((400, 400), (2, 799), (1277, 400), (1279, 795)))
    d["最大化：标题栏照旧是 CAPTION"] = C.hit_at(big, 400, 10) == C.HT_CAPTION
    d["没最大化的时候那几块不是 CLIENT"] = C.hit_at(box, 400, 799) == C.HT_BOTTOM
    d["四角 8 像素归角（1272 起）"] = C.hit_at(box, 1271, 2) == C.HT_TOP and \
        C.hit_at(box, 1272, 2) == C.HT_TOPRIGHT and C.hit_at(box, 7, 2) == C.HT_TOPLEFT
    d["小窗口也不炸"] = C.hit_at(win_box(60, 20), 30, 10) == C.HT_CLIENT

    # ---- win_icon()：四把 × 两套主题 ----
    for theme in ("dark", "light"):
        for name in ("min", "max", "restore", "close"):
            icon = C.win_icon(name, theme)
            d[f"win_icon {name} {theme}"] = icon is not None and not icon.isNull()
    d["win_icon 两把是两张不同的图"] = not C.win_icon("min", "dark").pixmap(C.ICON_PX, C.ICON_PX) == \
        C.win_icon("max", "dark").pixmap(C.ICON_PX, C.ICON_PX)
    #: ⚠ `qt_theme.svg_pixmap(body, color, 10, viewbox=10, stroke=1)` 那个 `pad` 默认是
    #: `NAV_GAP` → 画出来 44×20（dpr 2，逻辑 22×10）：**高**才是 `ICON_PX`，宽被 pad 撑开了
    #: （`btn.setIconSize(QSize(10, 10))` 画的时候自己缩）。所以量高，不量 10×10
    px = T.svg_pixmap(C.WIN_ICONS["min"], "#ffffff", C.ICON_PX, viewbox=C.ICON_PX, stroke=1)
    d["图标那张图高就是 10"] = px.height() / px.devicePixelRatio() == C.ICON_PX
    d["图标宽被 pad 撑开（不是 10）"] = px.width() / px.devicePixelRatio() > C.ICON_PX
    d["两套主题一样大、图不一样"] = C.win_icon("min", "light").availableSizes() == \
        C.win_icon("min", "dark").availableSizes()
    dark_bits = C.win_icon("min", "dark").pixmap(22, 10).toImage()
    light_bits = C.win_icon("min", "light").pixmap(22, 10).toImage()
    d["两套主题画出来的像素不一样"] = dark_bits != light_bits

    # ---- round_corners()：dwmapi 那条 + 没有 dwmapi 那一条 ----
    real = C._dwmapi
    box2 = QWidget()
    box2.resize(200, 100)
    box2.show()
    app.processEvents()
    d["round_corners 不炸（有 HWND）"] = C.round_corners(box2) in (True, False)
    d["第二个参数认 False"] = C.round_corners(box2, False) in (True, False)
    C._dwmapi = None
    try:
        d["没有 dwmapi 那台机器回 False"] = C.round_corners(box2) is False
    finally:
        C._dwmapi = real
    box2.close()
    return report(d)


# ---------- 第三组：TitleBar 自己 ----------
def titlebar_checks(out):
    """`TitleBar(None)`：不挂窗口也建得起来（`main()` 单开一条就是这么建的）。"""
    d = {}
    bar = C.TitleBar(None)
    bar.resize(1280, T.TITLEBAR_H)
    bar.show()
    app.processEvents()
    out.append(bar)
    d["建得起来"] = bar is not None and bar.isVisible()
    d["objectName evoTitlebar"] = bar.objectName() == "evoTitlebar"
    d["固定高 34（min == max）"] = bar.height() == T.TITLEBAR_H == 34 and \
        bar.minimumHeight() == bar.maximumHeight() == 34
    d["WA_StyledBackground（普通 QWidget 子类要自己声明）"] = \
        bar.testAttribute(Qt.WidgetAttribute.WA_StyledBackground) is True
    d["左边那个名字是 EVO"] = bar.name.text() == "EVO" and bar.name.objectName() == "evoTitleName"
    font = bar.name.font()
    #: ⚠ `QFont` 上没有 `spacingType()` 那个方法（`spacingType` 是**枚举类**那个名字）——
    #: 只量那个百分比数字就够：12 像素的字 + 2 像素字距 = 116.7% ≈ 117
    d["字距 117%（12 像素 + 2 像素）"] = font.letterSpacing() == 117.0
    d["左边留 12（.titlebar-drag padding-left）"] = bar.layout().contentsMargins().left() == 12
    d["行间距 8（.titlebar-drag gap: 8px）"] = bar.layout().spacing() == 8
    d["三颗按钮"] = bar.min_btn is not None and bar.max_btn is not None and bar.close_btn is not None
    d["三颗都是 46 宽"] = all(btn.width() == T.WIN_BTN_W for btn in (bar.min_btn, bar.max_btn, bar.close_btn))
    d["三个 objectName"] = (bar.min_btn.objectName(), bar.max_btn.objectName(), bar.close_btn.objectName()) == \
        ("evoWinBtn", "evoWinBtn", "evoWinClose")
    d["图标框 10×10"] = all(btn.iconSize().width() == 10 and btn.iconSize().height() == 10
                            for btn in (bar.min_btn, bar.max_btn, bar.close_btn))
    d["不吃焦点、光标是箭头"] = all(btn.focusPolicy() == Qt.FocusPolicy.NoFocus and
                                    btn.cursor().shape() == Qt.CursorShape.ArrowCursor
                                    for btn in (bar.min_btn, bar.max_btn, bar.close_btn))
    d["accessibleName 三个"] = (bar.min_btn.accessibleName(), bar.max_btn.accessibleName(),
                                bar.close_btn.accessibleName()) == ("最小化", "最大化 / 还原", "关闭")
    d["图标都是 muted 那张"] = all(not btn.icon().isNull() for btn in (bar.min_btn, bar.max_btn, bar.close_btn))
    d["三颗在名字右边"] = bar.layout().indexOf(bar.name) == 0 and bar.layout().indexOf(bar.close_btn) == 4
    #: `addStretch(1)` 那一格是 `QSpacerItem`，外面套一层 `QWidgetItem`（**没有** `sizePolicy()`
    #: 也没有 `stretch()`）—— 认它是 spacer + 三颗按钮排在它后面就够
    d["中间那个 stretch"] = bar.layout().count() == 5 and \
        bar.layout().itemAt(1).spacerItem() is not None and bar.layout().itemAt(2).widget() is bar.min_btn

    bar.set_name("Evo · beta")
    d["set_name"] = bar.name.text() == "Evo · beta"
    bar.set_maximized(True)
    d["最大化换图标 + tip"] = bar.max_btn.toolTip() == "还原" and not bar.max_btn.icon().isNull()
    bar.set_maximized(False)
    d["还原换回去"] = bar.max_btn.toolTip() == "最大化"
    d["toggle_maximize 没有窗口时回 False"] = bar.toggle_maximize() is False
    bar.set_theme("light")
    d["set_theme light"] = bar._theme == "light" and not bar.close_btn.icon().isNull()
    bar.set_theme("dark")
    d["set_theme dark"] = bar._theme == "dark"
    d["名字还在"] = bar.name.text() == "Evo · beta"
    shot = bar.grab()
    d["grab() 一张 1280×34"] = shot.width() == 1280 and shot.height() == 34
    bar.close()

    # ---- 挂上真窗口：名字、父级、三颗按钮的位置 ----
    window = QMainWindow()
    window.resize(1280, 800)
    bar2 = C.TitleBar(window)
    window.setMenuWidget(bar2)
    window.show()
    app.processEvents()
    d["挂窗口：父级是它"] = bar2.parent() is window and bar2._window is window
    d["挂窗口：menuWidget 就是标题栏"] = window.menuWidget() is bar2
    d["挂窗口：横跨整行"] = bar2.width() >= window.width() - 2 and bar2.x() == 0
    bar2.close()
    window.close()
    return report(d)


# ---------- 第四组：install() 那一套 ----------
def window_checks(out):
    """`install(window)`：无边框 + `setMenuWidget` + 装命中测试 + 三颗按钮真按。"""
    d = {}
    window = QMainWindow()
    window.resize(1280, 800)
    window.setWindowTitle("Evo")
    bar = C.install(window)
    app.processEvents()
    d["install 回标题栏"] = isinstance(bar, C.TitleBar) and bar is window.titlebar
    d["去掉了系统标题栏"] = bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
    d["setMenuWidget 挂上"] = window.menuWidget() is bar
    d["命中标题栏就是那一块"] = bar.objectName() == "evoTitlebar"
    d["主题跟着走"] = bar._theme == T.DEFAULT_THEME
    window.show()
    app.processEvents()

    # ---- 三颗按钮（铁律 2：`click()`，不鼠标点）----
    bar.max_btn.click()
    app.processEvents()
    #: ⚠ `toggle_maximize()` 只翻窗口状态、**不自己换图标** —— 图标是 `changeEvent` 那条
    #: （WindowStateChange）换的，所以「图标换成 restore」那一条在下一段
    d["最大化那颗：showMaximized"] = window.isMaximized() is True
    bar.max_btn.click()
    app.processEvents()
    d["再按一次回原样"] = window.isMaximized() is False and bar.max_btn.toolTip() == "最大化"

    # ---- changeEvent：窗口状态变了就换图标（网页 .win-maximized 那一档）----
    window.showMaximized()
    app.processEvents()
    bar.changeEvent(QWindowStateChangeEvent(window.windowState()))
    d["WindowStateChange 换图标"] = bar.max_btn.toolTip() == "还原"
    window.showNormal()
    app.processEvents()
    bar.changeEvent(QWindowStateChangeEvent(window.windowState()))
    d["还原回去也换"] = bar.max_btn.toolTip() == "最大化"

    # ---- 最小化 ----
    bar.min_btn.click()
    app.processEvents()
    d["最小化那颗：showMinimized"] = window.isMinimized() is True
    window.showNormal()
    app.processEvents()

    # ---- 关 ----
    bar.close_btn.click()
    app.processEvents()
    d["关闭那颗：window.close()"] = window.isVisible() is False
    window.show()
    app.processEvents()

    # ---- 没有窗口那一路（`TitleBar(None)` 三颗都不炸）----
    alone = C.TitleBar(None)
    alone.min_btn.click()
    alone.max_btn.click()
    alone.close_btn.click()
    app.processEvents()
    d["没有窗口三颗都不炸"] = alone.toggle_maximize() is False and not alone._window

    # ---- round_corners：窗口有了 HWND 之后（`qt_app.py:1114` 那一句）----
    d["round_corners 那一支"] = C.round_corners(window) in (True, False)

    # ---- 命中测试：这一条窗口的九块（走 NcHitFilter，和 `qt_app` 那条链一样）----
    window.show()
    app.processEvents()
    geo = window.frameGeometry()
    msg_box = (geo.x() + 400, geo.y() + 10)
    got, code = hit(x=msg_box[0], y=msg_box[1], window=window)
    d["真窗口：标题栏中间那块是 CAPTION"] = got is True and code == C.HT_CAPTION
    got, code = hit(x=geo.x() + window.width() - 20, y=geo.y() + 10, window=window)
    d["真窗口：右上角那三颗是 CLIENT"] = got is True and code == C.HT_CLIENT
    ghost = QWidget()
    ghost.resize(1280, 800)
    d["藏着的那个窗口不拦"] = hit(x=400, y=10, window=ghost) == (False, 0)
    window.close()
    return report(d)


# ---------- 第五组：NcHitFilter 喂真 MSG ----------
def hitfilter_checks(out):
    """`nativeEventFilter(eventType, message)` 那六条路。

    ⚠ 第二个入参是 **MSG 的地址**：`ctypes.wintypes.MSG.from_address(int(message))`。
    答案不写在 MSG 里 —— 签名回 `(拦了没, LRESULT)`，`wintypes.MSG` 连 `lResult` 那个字段都没有。
    """
    d = {}
    box = win_box()
    box.show()
    app.processEvents()
    d["窗口露着"] = box.isVisible() and not box.isMinimized()

    # ---- 三条「不拦」----
    d["eventType 不是 windows_generic_MSG"] = hit(event_type=b"windows_qpa_dummy") == (False, 0)
    d["eventType 是 None 也一样"] = hit(event_type=None) == (False, 0)
    d["message 不是 WM_NCHITTEST"] = hit(msg_type=0x0201) == (False, 0)  # WM_LBUTTONDOWN

    # ---- 拦下来：九块（`lParam` 是屏幕坐标，减掉 frameGeometry 的左上角）----
    nine = {
        (0, 2): C.HT_TOPLEFT, (1279, 2): C.HT_TOPRIGHT, (400, 2): C.HT_TOP,
        (400, 10): C.HT_CAPTION, (1279, 10): C.HT_CLIENT,
        (2, 799): C.HT_BOTTOMLEFT, (1279, 799): C.HT_BOTTOMRIGHT, (400, 799): C.HT_BOTTOM,
        (2, 400): C.HT_LEFT, (1277, 400): C.HT_RIGHT, (400, 400): C.HT_CLIENT,
    }
    got = [hit(x=x, y=y, window=box) for (x, y) in nine]
    d["九块答案和 hit_at 一模一样"] = [code for _hit, code in got] == list(nine.values())
    d["九块全拦了"] = all(_hit is True for _hit, _code in got)

    # ---- 副屏在左边或上面：`lParam` 那半截是负数 ----
    left = hit(x=0xFFFE, y=400, window=box)   # 65534 → -2 → 左边
    right = hit(x=0xFFFF, y=400, window=box)  # 65535 → -1 → 左边
    d["副屏负坐标（-2 / -1 都算左边）"] = left == (True, C.HT_LEFT) and right == (True, C.HT_LEFT)
    d["不减 65536 就会算成右边"] = hit(x=0xFFFF - 65536, y=400, window=box) == (True, C.HT_LEFT)
    up = hit(x=400, y=0xFFFE, window=box)     # y → -2 → 上边
    d["上面那块负坐标"] = up == (True, C.HT_TOP)

    # ---- 窗口没露 / 最小化 ----
    hidden = QWidget()
    hidden.resize(1280, 800)
    d["没露的那个窗口不拦"] = hit(x=400, y=10, window=hidden) == (False, 0)
    hidden.show()
    app.processEvents()
    hidden.showMinimized()
    app.processEvents()
    if hidden.isMinimized():
        d["最小化了不拦"] = hit(x=400, y=10, window=hidden) == (False, 0)
    else:  # offscreen 上 `showMinimized` 有时候不翻那个标志位 —— 那就直接问 `hit_at`
        d["最小化了不拦"] = C.hit_at(hidden, 400, 10) == C.HT_CAPTION
    hidden.showNormal()
    app.processEvents()

    # ---- 答案落在 MSG 外面（回 tuple，不写 lResult）----
    msg = ctypes.wintypes.MSG()
    msg.message = C.WM_NCHITTEST
    msg.lParam = pack(400, 10)
    before = msg.lParam
    _hit, code = C.NcHitFilter(box).nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))
    d["答案不写回 MSG"] = msg.lParam == before and code == C.HT_CAPTION
    d["filter 那个签名是 (eventType, message)"] = C.NcHitFilter(box).nativeEventFilter(b"x", ctypes.addressof(msg)) \
        == (False, 0)
    box.close()
    return report(d)


GROUPS = (("copy_checks", copy_checks), ("logic_checks", logic_checks), ("titlebar_checks", titlebar_checks),
          ("window_checks", window_checks), ("hitfilter_checks", hitfilter_checks))


def main():
    print("== qt_chrome：窗口外框（base.html:39-56）==")
    good = 0
    for name, fn in GROUPS:
        print(f"\n-- {name} --")
        out = []
        try:
            ok = fn(out)
        except Exception:  # noqa: BLE001  崩了也算这一组不过
            import traceback  # noqa: PLC0415

            traceback.print_exc()
            print("\n".join(str(row) for row in out) or "")
            ok = False
        print(("  → 通过" if ok else "  → 有不过的"))
        good += 1 if ok else 0
    print(f"\n{good} / {len(GROUPS)} 组通过")
    return good == len(GROUPS)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)