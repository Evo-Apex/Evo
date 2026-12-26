"""Evo 的 Qt 主题：颜色、字体、样式表（PySide6 壳，2026-12-18 起，代替 app_window.py 那套 WebView2 + CSS）。

色值不是新设计的：一一对应 `panel/static/style_base.css` 里的 `:root`（深色）和 `[data-theme="light"]`（浅色），
一个不落，`tests/test_qt_shell.py` 会去解析那两个块逐个核对（AGENTS.md 原则 6：界面风格统一）。

QSS 不支持 CSS 变量，所以两套值在这里各存一份、用 string.Template 展开成样式表文本（占位 `$bg` 这种）。
控件只认控件类型和下面这几个 objectName，样式表里按名字选：
- `#evoSidebar` 侧边栏（216 像素，收起 70）
- `#evoBrand` 左上角 EVO 标志
- `#evoNav` 导航那几项（QButtonGroup，checkable）
- `#evoPages` 右边的内容区（QStackedWidget）
- `#evoTitlebar` 自定义标题栏（阶段 1E 才用）

字体：正文跟面板一样 14px 微软雅黑；数字和 EVO 字样用 Chakra Petch（OFL）。
**Chakra Petch 目前只有 woff2（panel/static/fonts/），QFontDatabase 认不了 woff2**——
所以 `number_font()` 先找 ttf/otf，没有就退回微软雅黑。等拿到 ttf 放进 fonts/ 就自动生效，不用改代码。

深浅两套：`apply(app, "dark" | "light")`；跟随系统见 `follow_system(app)`。
"""

import io
import json
import logging
from pathlib import Path
from string import Template

log = logging.getLogger("evo")

THEMES = ("dark", "light")
DEFAULT_THEME = "dark"
FOLLOW = "system"  # 记在设置里的第三个值：跟着 Windows 的深浅色

# ⚠ 第 108 轮：**现在贴的是哪一套**，给「没有爹」的那些控件兜底。
# `_Themed.inherited()` 顺着父控件往上找，顶层对话框（`parent=None`，
# `qt_login.LoginDialog` / `qt_overview.RangePickDialog` 都是这么签名的）一个爹都没有 →
# 一律退回 `DEFAULT_THEME`，浅色底下画的是深色的字。
# `qt_app._apply_actual()` 每回换主题写一次；不是权威值，只是兜底
_current = DEFAULT_THEME


def set_current(theme):
    """记下现在贴的是哪一套（`qt_app` 换主题时调）。不认的值退回深色。"""
    global _current
    _current = theme if theme in THEMES else DEFAULT_THEME
    return _current


def current():
    """现在贴的是哪一套（`_Themed.inherited()` 的最后一档）。"""
    return _current

# 尺寸：面板的 CSS 是像素，Qt 默认是点，这里一律用像素（QFont.setPixelSize）省掉换算
FONT_PX = 14  # 正文（面板 body 是 14px/1.5）
NAV_PX = 15  # 侧边栏导航那几项
BRAND_PX = 22  # 左上角 EVO
TITLEBAR_PX = 12  # 标题栏上 EVO 那行小字
SIDE_W = 216  # 侧边栏展开（style_base.css 的 --side-w）
SIDE_W_COLLAPSED = 70  # 收起
NAV_H = 40  # 导航每一项的最小高度
ROW_H = 40  # 表格一行的高度（网页 td 上下 12 像素 + 14 像素的字）
ICON_PX = 18  # 侧边栏图标的边长（网页的 svg 是 18×18）
NAV_GAP = 12  # 图标和导航文字之间的空（网页 .nav a 的 gap）
TITLEBAR_H = 34  # 自定义标题栏高度
WIN_BTN_W = 46  # 标题栏上一个按钮的宽度
CONTENT_MAX_W = 1200  # .wrap 的 max-width
CONTENT_PAD = (24, 40, 48)  # .wrap 的 padding：上、左右、下
GAP = 20  # 卡片之间的间距

# 深色（style_base.css 的 :root, [data-theme="dark"]）
DARK = {
    "bg": "#0D0F13", "card": "#151820", "inset": "#0D0F13", "text": "#ECEEF2", "muted": "#9AA3B2",
    "thanks": "#7D8594", "border": "#262C38", "row_border": "#222733", "input_border": "#262C38",
    "select_bg": "#151820", "nav_on_bg": "#1B1F29", "nav_on_text": "#FFFFFF", "side_bg": "#0A0C10",
    "side_on_bg": "#1B1F29", "side_hover_bg": "#12151B", "accent": "#FF5A5A", "good": "#7CE8B8",
    "bad": "#FF8A8A", "warn_text": "#F4D68A", "warn_bg": "#1E1A10", "warn_border": "#5A4A1E",
    "warn_pill_bg": "#3A3013", "warn_pill_border": "#3A3013", "warn_btn": "#F4D68A", "warn_btn_text": "#241B05",
    "dashed": "#4A5160", "danger_border": "#6B2A2E", "info_text": "#8EC0FF", "info_bg": "#0F1A2B",
    "info_border": "#24456E", "cal_bg": "#0F1C17", "cal_border": "#1F4A3A", "cal_text": "#7CE8B8",
    "p1_bg": "#FF5A5A", "p1_fg": "#2A0A0A", "p2_bg": "#B07CFF", "p2_fg": "#1E0B3A", "p3_bg": "#4C9AFF",
    "p3_fg": "#06172F", "p4_bg": "#E6E9EE", "p4_fg": "#0D0F13", "titlebar_bg": "#08090C",
    "seg_other": "#E6E9EE",  # 图表里"其它"那一段
    "series0": "#3987E5", "series1": "#D95926", "series2": "#199E70", "series3": "#C98500", "series4": "#D55181",
    "close_hover": "#E81123",  # .win-close:hover（面板里是写死的，两套主题一样）
    # 第 133 轮：上游 #298 那条吸顶滚动条的两个变量（`style_base.css:54-55`），
    # `test_qt_shell` 的 palette 闸抓出来漏搬的——网页那边 `.table-scroll-top`
    # 用 `scrollbar-color` 上色，壳里对应 `evoTableScroll` 那条横滚动条
    "table_scroll_thumb": "#737C8E", "table_scroll_track": "#0D0F13",
}

# 浅色（style_base.css 的 [data-theme="light"]）
LIGHT = {
    "bg": "#F6F6F3", "card": "#FFFFFF", "inset": "#F6F6F3", "text": "#17191E", "muted": "#5F6670",
    "thanks": "#6F7680", "border": "#E4E4DF", "row_border": "#EDEDEA", "input_border": "#D8D8D3",
    "select_bg": "#FFFFFF", "nav_on_bg": "#E7E7E2", "nav_on_text": "#17191E", "side_bg": "#EFEFEB",
    "side_on_bg": "#FFFFFF", "side_hover_bg": "#E7E7E2", "accent": "#D93636", "good": "#1E7A52",
    "bad": "#B42828", "warn_text": "#6B4E06", "warn_bg": "#FBF5E3", "warn_border": "#E8D9A8",
    "warn_pill_bg": "#FFFFFF", "warn_pill_border": "#E8D9A8", "warn_btn": "#E9C04F", "warn_btn_text": "#241B05",
    "dashed": "#C9C9C3", "danger_border": "#E3B4B4", "info_text": "#1D4F99", "info_bg": "#EEF4FC",
    "info_border": "#BCD3F0", "cal_bg": "#EEF7F2", "cal_border": "#BFE0CF", "cal_text": "#1E7A52",
    "p1_bg": "#D93636", "p1_fg": "#FFFFFF", "p2_bg": "#7A3FD1", "p2_fg": "#FFFFFF", "p3_bg": "#2266CC",
    "p3_fg": "#FFFFFF", "p4_bg": "#E7E7E2", "p4_fg": "#17191E", "titlebar_bg": "#EAEAE5",
    "seg_other": "#A3A8B0",
    "series0": "#2A78D6", "series1": "#EB6834", "series2": "#1BAF7A", "series3": "#EDA100", "series4": "#E87BA4",
    "close_hover": "#E81123",
    # 第 133 轮：同 DARK 那两个（`style_base.css:102-103` 浅色那档）
    "table_scroll_thumb": "#6E7580", "table_scroll_track": "#EFEFEB",
}

PALETTES = {"dark": DARK, "light": LIGHT}

# 除了下面这几个，别的色都走样式表
_BASE_QSS = """
* { outline: none; }

QWidget {
  background: $bg;
  color: $text;
  font-family: "Microsoft YaHei UI", "Microsoft YaHei";
  font-size: $font_px px;
}

/* ---------- 外框和内容区 ---------- */
/* 自定义控件在 QSS 里认不了类名（Python 子类没有 Q_OBJECT，metaObject().className() 还是 QFrame 这种基类），
   所以一律用动态属性选：[muted="true"]、[card="true"]、[page="true"]。
   同分时后写的赢，所以属性选择器都放在通用规则后面 */
QScrollArea[page="true"] { background: $bg; }
/* ⚠ 第 113 轮：页面自己那块底色。`QScrollArea` 的底色 QSS 只落到**框**上，
   viewport 是 `QAbstractScrollAreaViewport` 另一个控件（默认透明）——
   数据页那种「滚动区里再套一层 body」的结构，body 一 transparent 就露出窗口没涂过的黑。
   每一页的根都挂 `evoPage` 这个 objectName（`qt_stats.py:554` 那一支），统一在这给 */
QWidget#evoPage { background: $bg; }

/* ⚠⚠ 第 113 轮：卡片**里面**那些光 `QWidget` 各吃通用那条 `QWidget { background: $bg }` ——
   白卡片上各一块页面底色的方块。`tools/qt_bgcheck.py --cards` 数出来一片：
   工具页四张 `evoToolCard` 中间 64% 是 (246,246,243)、开箱页 `evoPacksBanner` 91%、
   总览页 `evoRadarCard` 89%、数据页地图表六列各一块（第 113 轮那三条）。
   网页那边 `<section class="card">` 里面是一堆 `<div>` / `<td>`，没有一个是自带底色的。
   进卡片就透明：要底色的那些都是带名字或带属性的（`#evoInput`、`#evoBarTrack`、`#evoSeg`），
   ID / 属性选择器比 `QFrame[card="true"] QWidget` 更具体，压得住 */
QFrame[card="true"] QWidget { background: transparent; }

/* ---------- 侧边栏 ---------- */
#evoSidebar { background: $side_bg; border-right: 1px solid $border; }
#evoBrand {
  color: $text;
  font-size: $brand_px px;
  font-weight: 700;
  letter-spacing: 3px;
}

QToolButton#evoNav {
  background: transparent;
  border: 0;
  border-radius: 6px;
  color: $muted;
  font-size: $nav_px px;
  text-align: left;
  padding: 0 12px;
  min-height: $nav_h px;
}
QToolButton#evoNav:hover { background: $side_hover_bg; color: $text; }
QToolButton#evoNav:checked { background: $side_on_bg; color: $nav_on_text; font-weight: 500; }
QToolButton#evoNav::menu-indicator { width: 0; }

QToolButton#evoSideBtn {
  background: transparent;
  border: 0;
  border-radius: 6px;
  color: $muted;
  min-width: 36px;
  min-height: 36px;
}
QToolButton#evoSideBtn:hover { background: $side_on_bg; color: $text; }

#evoSideFoot { background: transparent; border-top: 1px solid $border; }

/* ---------- 标题栏（阶段 1E 才显示）---------- */
#evoTitlebar { background: $titlebar_bg; border-bottom: 1px solid $border; }
#evoTitleName { color: $muted; font-size: $titlebar_px px; font-weight: 700; letter-spacing: 2px; }
QToolButton#evoWinBtn, QToolButton#evoWinClose {
  background: transparent; border: 0; color: $muted;
  min-width: $win_btn_w px; min-height: $titlebar_h px;
}
QToolButton#evoWinBtn:hover, QToolButton#evoWinClose:hover { background: $nav_on_bg; color: $text; }
QToolButton#evoWinClose:hover { background: $close_hover; color: #FFFFFF; }

/* ---------- 文字 ---------- */
/* 上面 QWidget 那条给**每个**控件都涂了 $bg（QSS 的 QWidget 匹配所有控件），QLabel 也不例外——
   标签自己不需要底，贴在卡片上就在卡片里留一块深色的字框。这里还回去。
   要底色的标签（最近对局的名次徽章）是控件自己 setStyleSheet，比这条赢 */
QLabel { background: transparent; }
[muted="true"] { color: $muted; }
#evoEmpty { color: $muted; font-size: $font_px px; }

/* ---------- 卡片 ---------- */
QFrame[card="true"] {
  background: $card;
  border: 1px solid $border;
  border-radius: 8px;
}

/* ---------- 按钮 ---------- */
QPushButton {
  background: $card;
  border: 1px solid $input_border;
  border-radius: 4px;
  color: $text;
  padding: 8px 16px;
  min-height: 20px;
}
QPushButton:hover { border-color: $muted; }
QPushButton:disabled { color: $muted; }
QPushButton#evoPrimary { background: $accent; border: 0; color: #FFFFFF; font-weight: 500; padding: 9px 20px; }
QPushButton#evoPrimary:hover { background: $accent; border: 0; }
QPushButton#evoWarn { background: $warn_btn; border: 0; color: $warn_btn_text; font-weight: 500; padding: 9px 20px; }
QPushButton#evoGhost { background: transparent; border: 0; color: $muted; padding: 6px 10px; }
QPushButton#evoGhost:hover { background: $nav_on_bg; color: $text; }
/* ⚠ 第 108 轮：文字链接那个 objectName 壳里用了 8 处（反馈卡的「展开全文」/「举报」/「删除」、
   反馈对话框的「取消」/「返回」、空态那个按钮、开箱那个链接…），`qt_theme` 里**一条规则都没有**
   → 全都落到上面那条通用 `QPushButton`：`$card` 底 + `$input_border` 边，
   `setFlat(True)` 只去分隔线不去边框。模板那边是 `.btn-text`
   （`style_base.css:411`：`border: 0`、`background: transparent`、`color: var(--muted)`）
   ⭐ 第 129 轮那条铁律的第二支：`css_cards()` 抽依据时**注释里反引号包着的那个 id** 也算
   一条依据（`#` 那一档）→ 这段注释上面原来写着「这个 objectName 是 evoTextLink」（带反引号），
   于是「写了依据但 CSS 里没有」那 2 条就是它自己造出来的。
   ⚠ ⇒ **这一族的注释里别写反引号包着的 id、也别写反引号包着的 class 名**（第 123 轮
   `evoRecDelDialog` 那条铁律的第一支）—— 依据就是上面 `.btn-text` 那个。
   ⚠ 另外 `style_settings.css:242` 那个 `.text-link`（设置页带下划线的文字链接那种）
   是**另一个东西**，别拿它当这一族的依据 */
QPushButton#evoTextLink { background: transparent; border: 0; color: $muted; padding: 6px 10px; }
QPushButton#evoTextLink:hover { background: transparent; color: $text; }

/* ---------- 输入 ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
  background: $select_bg;
  border: 1px solid $input_border;
  border-radius: 4px;
  color: $text;
  padding: 8px 12px;
  min-height: 20px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: $muted; }
/* ⚠ 第 108 轮：`QSpinBox` 跟着上面那条一起吃了 `padding: 8px 12px` —— 加减那两颗按钮
   被算进 padding 里，抓图上是一高一低两个空框压在右边（设置页「侧边栏自动收起」那一行）。
   右边留出按钮的位置，按钮自己贴在边上、不吃 padding */
QSpinBox, QDoubleSpinBox { padding: 8px 26px 8px 12px; }
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
  subcontrol-origin: padding; width: 18px;
}
QSpinBox::up-button { subcontrol-position: top right; }
QSpinBox::down-button { subcontrol-position: bottom right; }
QDoubleSpinBox::up-button { subcontrol-position: top right; }
QDoubleSpinBox::down-button { subcontrol-position: bottom right; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView {
  background: $select_bg; border: 1px solid $input_border; color: $text;
  selection-background-color: $nav_on_bg; selection-color: $nav_on_text;
}
QCheckBox { background: transparent; spacing: 8px; min-height: 20px; }
QCheckBox::indicator { width: 16px; height: 16px; }

/* ---------- 表格（.matches）---------- */
QTableView {
  background: $card;
  border: 1px solid $border;
  border-radius: 8px;
  padding: 0;
  gridline-color: transparent;
}
/* 网页是一行一条 .row-border（1 像素、row-border 色），不是网格线：所以只给下边，右边不给 */
QTableView::item {
  padding: 0 12px;
  border: 0;
  border-bottom: 1px solid $row_border;
  min-height: $row_h px;
}
QTableView::item:selected { background: $nav_on_bg; color: $text; }
QTableCornerButton::section { background: $card; border: 0; }
QHeaderView { background: $card; border: 0; border-radius: 8px; }
QHeaderView::section {
  background: $card;
  border: 0;
  color: $muted;
  font-size: 12px;
  font-weight: 500;
  padding: 14px 12px;
}
QHeaderView::section:first { padding-left: 20px; }

/* ---------- 提示 ---------- */
QToolTip {
  background: $text; color: $bg;
  border: 0; border-radius: 6px; padding: 5px 10px;
}

/* ---------- 总览页（style_overview.css；段位的颜色和徽章底色是画的时候取的，不在这儿）---------- */
QPushButton#evoRange {
  background: transparent; border: 0; border-radius: 6px; color: $muted;
  padding: 6px 14px; min-height: 28px;
}
QPushButton#evoRange:hover { background: $nav_on_bg; color: $text; }
QPushButton#evoRange:checked { background: $side_on_bg; color: $nav_on_text; font-weight: 500; }
#evoCardHead { font-size: 16px; font-weight: 600; }
/* 设置页录像栏那个小标题（`.rec-subhead`，`style_recordings.css:356`）：把开关、设备、音量归成一组 */
QLabel#evoSubHead { font-size: 13px; font-weight: 600; color: $muted; padding-top: 10px; }
#evoRankLabel { color: $muted; font-size: 13px; }
#evoRankName { font-size: 26px; font-weight: 700; }
#evoRankPoints { font-size: 28px; font-weight: 600; }
/* **段位卡空态那一格降成正文号**（2026-12-21 第 64 轮完整复查）。
   `qt_overview.py` 的 `_rank_big(big)` 原来用 `setFont(number_font(28 if big else 13))` 分字号，
   可 QSS 的 `#evoRankPoints { font-size: 28px }` 优先级**高过** `setFont()` —— 控件每次
   `polish`（切主题、`apply_theme`、窗口尺寸变）都被 QSS 打回 28 px，空态那 40 个字又折成
   5 行占满整张卡。**QSS 管字号的控件，字号就得在 QSS 里分档**，靠 `setProperty("big", …)`
   选两档；`_rank_big` 那边改成设属性 + `style().polish()`。 */
#evoRankPoints[big="true"] { font-size: 28px; font-weight: 600; }
#evoRankPoints[big="false"] { font-size: 13px; font-weight: 400; }
#evoMini { font-size: 22px; font-weight: 600; }
#evoStatValue { font-size: 30px; font-weight: 600; }
#evoChartFoot { color: $muted; font-size: 12px; }
#evoLegendName { font-weight: 600; }
#evoLegendKey { color: $muted; font-size: 12px; }
#evoRecentRow { background: transparent; border: 0; border-bottom: 1px solid $row_border; }
#evoRecentTitle { font-size: $font_px px; font-weight: 500; }
/* 网页 `.recent-row:hover .recent-title { text-decoration: underline }`（overview.html）。
   ⚠ 第 180 轮加的行级 :hover 伪状态——真机上悬停走这条（style 引擎管，不依赖
   enterEvent）；RecentRow._underline 的 stylesheet 切换保留做像素可测的等价物。
   ⚠ 注释必须用 QSS 的 *​/ 语法——先用 Python 的 #: 写在模板里，QSS 解析器当垃圾
   吃掉后面的规则，两张卡的 24px 内边距量成 1（版式两条红，二分到的）。 */
#evoRecentRow:hover #evoRecentTitle { text-decoration: underline; }
#evoRecentSub { color: $muted; font-size: 12px; }
#evoRecentNum { font-size: 14px; }
#evoEmpty { color: $muted; font-size: $font_px px; }

/* ---------- 关注我、Evo Pool、自选日期（style_overview.css 的 .follow-* / .pool-strip、
   style_promo.css 的 .range-pick）---------- */
QPushButton#evoRangePick {
  background: transparent; border: 0; border-radius: 6px; color: $muted;
  padding: 6px 14px; min-height: 28px;
}
QPushButton#evoRangePick:hover { background: $nav_on_bg; color: $text; }
QPushButton#evoRangePick:checked { background: $side_on_bg; color: $nav_on_text; font-weight: 500; }
QFrame#evoFollowCard { padding: 16px 24px; }
QPushButton#evoFollow {
  background: $card; border: 1px solid $border; border-radius: 6px; color: $text;
  padding: 6px 14px; min-height: 26px;
}
QPushButton#evoFollow:hover { background: $nav_on_bg; color: $text; }
QFrame#evoPoolStrip { padding: 6px 20px; }
QFrame#evoPoolStrip QLabel { color: $muted; font-size: 14px; }
QDialog#evoRangePickDialog { background: $card; }
QDialog#evoRangePickDialog QLabel { color: $text; font-size: 13px; }
QDialog#evoRangePickDialog #evoRangePickNote { color: $muted; font-size: 12px; }
QDateEdit { background: $select_bg; border: 1px solid $border; border-radius: 4px; padding: 6px 10px; }
/* 赞助位（右列六维图上面，.promo-card）：清单空着时整张不画 */
QFrame#evoPromoCard { padding: 24px; }
QFrame#evoPromoCard QLabel { background: transparent; }
QLabel#evoPromoTag {
  color: $muted; border: 1px solid $border; border-radius: 4px; font-size: 11px; font-weight: 600;
  padding: 2px 6px;
}
QPushButton#evoPromoX { background: transparent; border: 0; color: $muted; font-size: 15px; }
QPushButton#evoPromoX:hover { background: $side_hover_bg; color: $text; border-radius: 4px; }
QLabel#evoPromoSponsor { color: $text; font-weight: 600; }
QLabel#evoPromoText { color: $muted; font-size: 13px; }
/* 48 小时时间表：一天一页的竖排日历，色块由 ScheduleGrid 自己画，这里只管壳子 */
QDialog#evoSchedDialog { background: $card; }
QDialog#evoSchedDialog QLabel { background: transparent; color: $text; }
QWidget#evoSchedSame { background: $inset; border-radius: 6px; }
QLabel#evoSchedSameK { color: $info_text; font-size: 13px; }
QLabel#evoSchedSameLabel { color: $muted; font-size: 12px; }
QLabel#evoSchedSameValue { color: $text; font-size: 17px; font-weight: 600; }
/* ⚠ 第 122 轮：`QTabBar#evoShareTabs` 那 5 条删了 —— 壳里那两个 QTabBar
   （`qt_overview.py:2485` / `:2707`）都没挂 objectName，5 条规则一条也选不中。
   要救的话给分享对话框那个挂 `evoShareTabs`，`qt_qss` 的表 3 会认它 */
QTabBar#evoSchedTabs { background: transparent; }
QTabBar#evoSchedTabs::tab {
  min-height: 36px; padding: 6px 14px; border: 1px solid $input_border; border-radius: 4px;
  background: transparent; color: $muted; margin-right: 6px;
}
QTabBar#evoSchedTabs::tab:hover { color: $text; }
QTabBar#evoSchedTabs::tab:selected { background: $nav_on_bg; border-color: $nav_on_bg; color: $nav_on_text; }
QScrollArea#evoSchedScroll { background: transparent; border: 0; }
QScrollArea#evoSchedScroll > QWidget > QWidget { background: transparent; }
QLabel#evoSchedFoot { color: $muted; font-size: 12px; }
/* 分享对话框（阶段 4 第六批）：.dialog.share-dialog 800 宽、.share-preview 一个有边框的内嵌框 */
QDialog#evoShareDialog { background: $bg }
QDialog#evoShareDialog QLabel { background: transparent }
QLabel#evoDlgTitle { font-size: 18px; font-weight: 700 }
QLabel#evoShareHint { color: $text }
QLabel#evoShareNote { color: $muted; font-size: 13px }
QLabel#evoShareReview { color: $warn_text; font-size: 13px }
QLabel#evoShareStatus { font-size: 13px }
QPushButton#evoShareOpen {
  padding: 2px 10px; border: 1px solid $input_border; border-radius: 4px;
  background: transparent; color: $muted; font-size: 13px
}
QPushButton#evoShareOpen:hover { background: $side_hover_bg; color: $text }
QFrame#evoSharePreview { background: $inset; border: 1px solid $border; border-radius: 8px }

/* ---------- 战绩页（阶段 4 第七批）：.filters 那一排、.matches 那张表、.pager ---------- */
/* 容器不要底（上面 QWidget 那条给每个控件都涂了 $bg） */
QWidget#evoFilterBar, QWidget#evoSeg { background: transparent }  /* ⚠ `QFrame#evoFilterPick` 第 122 轮删：壳里没有这个名字 */
QPushButton#evoSegItem {
  background: transparent; border: 1px solid transparent; border-radius: 8px;
  color: $muted; padding: 6px 12px; min-height: 20px;
}
QPushButton#evoSegItem:hover { color: $text }
/* 选中的那块：QSS 的属性选择器（FilterSeg._paint 换了属性以后 unpolish + polish 重贴） */
QPushButton#evoSegItem[seg_on="true"] { background: $nav_on_bg; border-color: $nav_on_bg; color: $nav_on_text }
QLabel#evoFilterLabel { color: $muted; font-size: 13px; background: transparent }
QComboBox#evoFilterCombo, QComboBox#evoFilterAccount { padding: 6px 10px; }
QCheckBox#evoFilterCheck { color: $text; font-size: 13px }
QLineEdit#evoSearch { padding: 6px 10px }
/* 横幅（.banner-warn）：有识别结果不确定的局时一条（战绩页 #evoBanner）、
   开箱页「有 N 次开箱待核对」那条（#evoBannerWarn）。
   ⚠ 第 100 轮：`#evoBannerWarn` 原来**没有这一条** —— 抓图上它是一颗默认的
   QPushButton（灰底、字居中），而网页 `packs.html:52` 那条是 `.banner-warn`：
   黄底、`padding: 12px 16px`、`<strong>` 靠左 + `<span class="push-right">` 靠右 */
QPushButton#evoBanner {
  background: $warn_bg; border: 1px solid $warn_border; border-radius: 8px;
  color: $text; padding: 10px 14px; text-align: left; font-size: 14px;
}
QPushButton#evoBanner:hover { border-color: $warn_btn }
/* 开箱页那条：左 QLabel（加粗）+ 右 QLabel，整条可点（`packs.html:52`） */
QFrame#evoBannerWarn {
  background: $warn_bg; border: 1px solid $warn_border; border-radius: 6px;
}
QLabel#evoBannerWarnText { color: $warn_text; font-size: 14px; font-weight: 600; background: transparent }
QLabel#evoBannerWarnGo { color: $warn_text; font-size: 14px; background: transparent }
/* 有新版本那一条（`base.html:118` 那条 `.banner-info.update-banner`，第 114 轮补）。
   网页 `style_base.css:294`：`flex-wrap: wrap`、`padding: 8px 8px 8px 16px`、
   `border: 1px solid var(--info-border)`、`background: var(--info-bg)`、`color: var(--info-text)`；
   `style_settings.css:224` 那条 `.update-banner .btn { padding: 6px 14px }` 是按钮矮一点。
   进度条 `style_settings.css:227-233`：底 6 高、圆角 999、`--info-text` 兑 22% 当底、
   那条 `--p3-bg` 实色（网页是 `transition: width .45s linear`，壳里每半秒重摆一次） */
QFrame#evoUpdateBanner {
  background: $info_bg; border: 1px solid $info_border; border-radius: 6px;
}
QLabel#evoUpdateText { color: $info_text; font-size: 14px; background: transparent }
QLabel#evoUpdateIcon { background: transparent }
QLabel#evoProgressText { color: $info_text; font-size: 13px; background: transparent }
QFrame#evoUpdateProgress { background: transparent }
QFrame#evoProgressTrack { background: $info_bg; border: 1px solid $info_border; border-radius: 3px }
QFrame#evoProgressBar { background: $p3_bg; border: 0; border-radius: 3px }
/* 表（.card.table-wrap 里一张 table.matches） */
/* `.stats-card`（style_stats.css:4）padding 24 那一族的外框（圆角 8 走 `.card`） */
QFrame#evoTableCard { background: $card; border: 1px solid $border; border-radius: 8px }
QTableView#evoMatches { background: transparent; border: 0; outline: 0 }
QTableView#evoMatches QTableCornerButton::section { background: $card; border: 0 }
QTableView#evoMatches > QHeaderView::section {
  background: $card; color: $muted; border: 0; border-bottom: 1px solid $row_border;
  padding: 8px 6px; font-size: 13px; font-weight: 600;
}
QTableView#evoMatches > QHeaderView::section:hover { color: $text }
QTableView#evoMatches > QTableView-item { }
/* ---------- 展开那一块（阶段 4 第八批）：点开一行的详情卡（.detail 两栏）---------- */
QFrame#evoDetailCard { background: $card; border: 1px solid $border; border-radius: 6px }
QFrame#evoDetailCard[review="true"] { border-color: $warn_border }  /* 待确认的那一局：.detail-review */
QLabel#evoEvidenceTitle { color: $muted; font-size: 13px; background: transparent }
QFrame#evoDetailCard[review="true"] QLabel#evoEvidenceTitle { color: $warn_text }
/* 识别截图那一格：没截图时是 150 高的虚线框（.evidence-empty） */
QLabel#evoEvidence {
  background: $inset; border: 1px dashed $dashed; border-radius: 4px;
  color: $muted; font-size: 13px;
}
QLabel#evoDetailNote { color: $muted; font-size: 13px; background: transparent }
/* 队友那两行（.mate-row：nav-on-bg 的底、数字右对齐） */
/* `.legend-line`（style_overview.css:80）justify-content space-between + gap 12，壳里给个浅底 */
QWidget#evoMateLine { background: $nav_on_bg; border-radius: 4px }
QLabel#evoMateName, QLabel#evoMateExtra, QLabel#evoMateLegend, QLabel#evoMateNum { background: transparent }
/* 表单（.form-grid 三列，label 在上）；warn 的字段描一圈 warn_btn（.field input.warn） */
QWidget#evoDetailField { background: transparent }  /* 上面 QWidget 那条给每个控件都涂了 $bg，还回去 */
QLabel#evoFieldLabel { font-size: 13px; background: transparent }
QLineEdit[warn="true"] { border: 2px solid $warn_btn }
QComboBox[warn="true"] { border: 2px solid $warn_btn }
/* 底下那一条：左边三个文字按钮、右边删除 + 保存 */
QLabel#evoDetailStatus { color: $warn_text; font-size: 13px; background: transparent }
QPushButton#evoDetailToggle, QPushButton#evoDetailFav, QPushButton#evoDetailReplay {
  background: transparent; border: 1px solid $input_border; border-radius: 4px;
  color: $muted; padding: 4px 10px; font-size: 13px; min-height: 20px;
}
QPushButton#evoDetailToggle:hover, QPushButton#evoDetailFav:hover, QPushButton#evoDetailReplay:hover {
  background: $side_hover_bg; color: $text;
}
QPushButton#evoDeleteMatch { padding: 6px 14px }

/* 收藏的提示条（.fav-note → FavNote）：网页是右下角一张卡，壳里摆在整页最下面 */
QFrame#evoFavNote { background: $inset; border: 1px solid $border; border-radius: 6px; }
QLabel#evoFavNoteText { color: $text; font-size: 13px; background: transparent; border: none; }
QPushButton#evoFavWatch, QPushButton#evoFavNoteClose {
  background: transparent; border: 1px solid $border; border-radius: 4px; color: $text;
  font-size: 13px; padding: 3px 10px; min-height: 24px;
}
QPushButton#evoFavWatch:hover, QPushButton#evoFavNoteClose:hover { border-color: $muted; }
QPushButton#evoFavNoteClose { padding: 3px 8px; color: $muted; }

/* 取消战绩收藏后那一句（#match-unfavorite 那个 <dialog>） */
QDialog#evoUnfav { background: $card; border: 1px solid $border; border-radius: 8px; }
QLabel#evoUnfavTitle { color: $text; font-size: 15px; font-weight: 600; background: transparent; border: none; }
QLabel#evoUnfavDesc { color: $muted; font-size: 13px; background: transparent; border: none; }
QPushButton#evoUnfavButton, QPushButton#evoUnfavPrimary {
  background: transparent; border: 1px solid $border; border-radius: 4px; color: $text;
  font-size: 13px; padding: 6px 14px; min-height: 26px;
}
QPushButton#evoUnfavButton:hover { border-color: $muted; }
QPushButton#evoUnfavPrimary { background: $accent; border-color: $accent; color: $warn_btn_text; }
QPushButton#evoUnfavPrimary:hover { border-color: $accent; color: $warn_btn_text; }

/* 录像页（.rec-head / .rec-grid / .rec-card / .rec-filters）2026-12-18 第 12 轮 */
QFrame#evoRecHead, QFrame#evoRecList { background: $card; border: 1px solid $border; border-radius: 8px; }
QLabel#evoRecTitle { font-size: 17px; font-weight: 600; }
/* ⚠ `QLabel#evoRecSummary` 第 122 轮删（表 3）：agent-2 把那一格删了
   （`qt_recordings.py:1445` 那条注释「第 122 轮 ⑥ 删了一格」）*/
QLabel#evoRecTitle[muted="true"], QLabel#evoRecEmpty[muted="true"] { color: $muted; }
QPushButton#evoRecQuick { min-height: 30px; padding: 4px 12px; border: 1px solid $border; border-radius: 6px;
  background: $card; color: $text; font-size: 13px; }
QPushButton#evoRecQuick:checked { background: $nav_on_bg; border-color: $accent; }
QLabel#evoRecEmpty { padding: 44px 20px; font-size: 13px; }
QListView#evoRecGrid { background: transparent; border: none; }

/* 批量删除那一行 + 「删除…」那颗红按钮 + 右键菜单（.rec-bulk-bar / .rec-menu）2026-12-18 第 14 轮 */
QFrame#evoRecBulk { background: transparent; border: none; border-top: 1px solid $border; }
QLabel#evoRecBulkCount { font-size: 13px; }
QPushButton#evoRecDanger { min-height: 30px; padding: 4px 14px; border: 1px solid $warn_pill_border;
  border-radius: 6px; background: $card; color: $warn_text; font-size: 13px; }
QPushButton#evoRecDanger:hover { background: $warn_pill_bg; }
QPushButton#evoRecDanger:disabled { color: $muted; border-color: $border; }
QMenu#evoRecMenu { background: $card; border: 1px solid $border; border-radius: 6px; padding: 4px; }
QMenu#evoRecMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu#evoRecMenu::item:selected { background: $nav_on_bg; }
QMenu#evoRecMenu::separator { height: 1px; background: $border; margin: 4px 8px; }

/* 按日期清理那个框 + 底部提示条 2026-12-18 第 15 轮 */
QDialog#evoRecRangeDialog { background: $card; }
QLabel#evoDialogTitle { font-size: 16px; font-weight: 600; }
QLabel#evoDialogDesc[muted="true"], QLabel#evoRangePlan[muted="true"], QLabel#evoRangeIds[muted="true"],
QLabel#evoRecNote[muted="true"] { color: $muted; }
QLabel#evoDialogDesc { font-size: 13px; }
QLabel#evoRangeIds { font-size: 12px; }
QDateEdit#evoRecDate { min-height: 28px; padding: 2px 8px; border: 1px solid $border; border-radius: 6px;
  background: $inset; color: $text; font-size: 13px; }
QDateEdit#evoRecDate:focus { border-color: $accent; }
QLabel#evoRecNote { padding: 10px 14px; border: 1px solid $border; border-radius: 6px; background: $inset;
  font-size: 13px; }

/* 数据页 2026-12-18 第 16 轮 */
QFrame#evoKdCard, QFrame#evoStatCard, QFrame#evoMapTable { padding: 24px; }
/* `.stat-card`（style_stats.css:193）圆角 8 + 浅底那一档 */
QFrame#evoKdCell { background: $inset; border: 1px solid $border; border-radius: 8px; }
QLabel#evoKdValue { font-size: 26px; font-weight: 700; }
QLabel#evoRangeEmpty { font-size: 13px; }
/* ⚠ 第 121 轮：下面这七行注释原来是 Python 的井号开头 —— 写在 `_BASE_QSS` 字符串**里面**，
   Qt 的样式表引擎只认斜杠星号那一对，井号打头它当成 ID 选择器往下读，读到
   `QWidget#evoKdCurve,` 那一行就断了 —— **断点之后整张表全丢**（Qt 只在 stderr
   说一句 "Could not parse application stylesheet"，不抛异常）。第 113 轮（2026-12-18）
   加的，到第 121 轮活了 6 天：那张 56572 字符的表里 21000 往后那 63% 一条都没生效 ——
   总览页四张卡的 `padding: 24px`（`QFrame#evoMapsCard, QFrame#evoSeasonCard` 和
   `QFrame#evoRadarCard, QFrame#evoPredatorCard` 那两条）、数据页后半张、录像 / 套装 /
   电竞 / 消息 / 设置那些字号、`#evoMapsName` 那一族全在断点后面。

   量法：整张表喂给 `app.setStyleSheet`，末尾再补一条 `QFrame#evoMapsCard` 的 24 像素
   padding，看卡片里第一个控件的 x —— 断点前面 25（1 像素边框 + 24 内边距）、后面 1。
   ⚠ 这段注释自己别再写那一对斜杠星号：**注释里嵌一个就当场再炸一次**（第 121 轮踩的），
   写「斜杠星号」三个字就行。

   ⚠ 第 113 轮原文（那七行井号说的事）：`evoStatsBody` 从这一串里拿出来 ——
   它就是数据页那块底色。那一行是第 16 轮（2026-12-18）加的，那时候 body 上面还有一层
   会涂 `$bg` 的东西；现在 body 外面是 `QStackedWidget#evoStack` + `QScrollArea#evoScroll`
   （两个都没上色，通用那条 `QWidget { background: $bg }` 在 QScrollArea 上只落到框上、
   viewport 是另一个控件），于是整页的底色是窗口没涂过的那块黑：抓图上 KD 那两列、
   六维图、四张卡片浮在纯黑上，卡片之间的缝、页边全是黑的，`模式` 那一排 seg
   （`#evoSeg` 也是 transparent）也一样透出去。页面底色改由 `QWidget#evoPage` 那条统一给
   （见上面 `QScrollArea[page="true"]` 那一档）。 */
/* ⚠ `QWidget#evoKdCurve` 第 122 轮删（表 3）：KD 曲线壳里叫 `evoCurvePlot`（下面 :931 那串里有）*/
QWidget#evoStatLine, QWidget#evoMapLink, QWidget#evoBarTrack,
QWidget#evoAvatar, QWidget#evoMapCell { background: transparent; }

/* 数据页的完整表格 2026-12-18 第 17 轮 */
QFrame#evoPartPage { padding: 24px; }
QTableWidget#evoStatTable { background: transparent; border: 0; color: $text; font-size: 13px;
  gridline-color: transparent; }
QTableWidget#evoStatTable QHeaderView::section { background: transparent; border: 0;
  border-bottom: 1px solid $border; color: $muted; padding: 6px 8px; font-size: 12px; }
QTableWidget#evoStatTable QTableWidget { background: transparent; border: 0; }
QTableWidget#evoStatTable QAbstractItemView { border: 0; outline: 0; }
QTableWidget#evoStatTable QTableWidgetItem { padding: 4px 8px; }
QLabel#evoStatsNote { font-size: 12px; }
QWidget#evoSparkCell, QWidget#evoShareBar, QWidget#evoComboCell { background: transparent; }

/* 开箱页 2026-12-18 第 20–21 轮 */
QFrame#evoPacksBanner, QFrame#evoPacksCard { padding: 18px 20px; }
QWidget#evoPackDetail { background: transparent; }
QWidget#evoPackShot { border: 1px solid $border; border-radius: 8px; }
/* `.beat-tile`（style_stats.css:140）padding 16 18 + 圆角 6 + inset 底（内边距在壳里那一层） */
QFrame#evoBeatTile { background: $inset; border: 1px solid $row_border; border-radius: 6px; }
QWidget#evoPackShot QLabel#evoTileLabel { font-size: 12px; }
QWidget#evoApexSettings QLabel#evoSectionTitle { font-size: 13px; font-weight: 600; }
QWidget#evoSwatches { background: transparent; }
/* 识别校准中心 2026-12-18 第 23 轮 */
QWidget#evoCalibration QLabel#evoSectionTitle { font-size: 13px; font-weight: 600; }
QWidget#evoCalCanvas { border: 1px solid $border; border-radius: 8px; }
QWidget#evoCalCell { background: $inset; border: 1px solid $border; border-radius: 6px; }
QLabel#evoCalBadge { font-size: 11px; }
/* 电竞页 2026-12-18 第 24 轮 */
QWidget#evoEsCard { background: $card; border: 1px solid $border; border-radius: 10px; }
QWidget#evoEsRow { border-bottom: 1px solid $inset; }
QWidget#evoEsStreamer { background: $card; border: 1px solid $border; border-radius: 8px; }
QLabel#evoEsName { font-size: 13px; }
QLabel#evoEsAvatar { background: $inset; border-radius: 18px; font-size: 13px; }
/* 反馈页 2026-12-18 第 25 轮 */
QWidget#evoFbCard { background: $card; border: 1px solid $border; border-radius: 10px; }
QWidget#evoFbState { background: $card; border: 1px dashed $border; border-radius: 10px; }
QWidget#evoFbDialog { background: $card; border: 1px solid $border; border-radius: 12px; }
QLabel#evoFbTitle { font-size: 14px; }
/* ⚠ 第 108 轮：`.fb-reply` 那个盒子（style_feedback.css:59）——
   `padding: 10px 14px` + 左边 3px `--cal-border` + `border-radius: 0 6px 6px 0` + `--inset` 底，
   头一行 `.fb-reply-head` 是 `--cal-text` 那个绿、13px、500 */
QFrame#evoFbReply { background: $inset; border-left: 3px solid $cal_border; border-radius: 0 6px 6px 0; }
QLabel#evoFbReplyHead { color: $cal_text; font-size: 13px; font-weight: 500; }
QLabel#evoFbReplyText { font-size: 13px; }
QPushButton#evoFbVote { background: $inset; border: 1px solid $border; border-radius: 8px; font-size: 12px; }
/* ---------- 设置页导航那八颗药丸（第 129 轮 lead ①）----------
   ⭐ agent-1 第 128 轮给八颗各一个 `setObjectName`（`qt_settings.py:3114` 拼出来的
   `"evoNav" + str(key).capitalize()`）—— 原来八颗全叫 `evoNav`，`:hover` 那一支写不开。
   ⚠ ⭐ 那八颗是 `QPushButton`，跟侧边栏那族 `QToolButton#evoNav`（`qt_app.py:166`、
   `qt_esports.py:1122` 两处）**类型和名字都对不上** → `:155` 那三条打不中它们。
   ⚠ 八颗名字是**拼出来的**（`qt_qss` 走「名字是拼出来的」那一档，表 1 扫不出字面量）
   ⇒ 这八条只能靠人肉核对，工具看不见。
   依据 `.settings-nav a` 那一族（`style_settings.css:11-14`）：
   ```
   .settings-nav a         { min-height: 36px; padding: 0 12px; border-radius: 6px;
                              color: var(--muted); font-size: 14px; }
   .settings-nav a:hover   { color: var(--text); background: var(--side-hover-bg); }
   .settings-nav a[aria-current] { color: var(--text); background: var(--card); font-weight: 500; }
   ```
   ⭐ `:hover` 那个底色**两套主题各一个值、调色板里已经有了**：`--side-hover-bg` 深色
   `#12151B`（`style_base.css:25`「侧边栏里没选中的那几项悬停」）/ 浅色 `#E7E7E2`（`:72`），
   Qt 这边 `$side_hover_bg` 两套都在（`DARK:74` / `LIGHT:91`）⇒ **不用再往 `colors()` 里加键**。
   ⚠ `style_motion.css:84` 那个 999 圆角是 `@container page (max-width: 679px)` **窄档**的药丸
   （`min-height: 32px` + 1px 边），宽档是 `:11` 的 6px 圆角无边 —— 壳里跟宽档走
   （`_relayout_nav` 窄档换的是布局不是样式）。
   ⚠ 走 QSS 不走路里 `setStyleSheet`：`double_styles()` 的判据是「壳里写了 `#名` **而且 QSS
   那个名字也有规则**」→ 走 QSS 不撞（agent-4 第 124 轮那条保险）。 */
QPushButton#evoNavGeneral, QPushButton#evoNavSounds, QPushButton#evoNavRecog, QPushButton#evoNavVideo, QPushButton#evoNavData, QPushButton#evoNavStats, QPushButton#evoNavEsports, QPushButton#evoNavUpdate { min-height: 36px; padding: 0 12px; border-radius: 6px; border: 0;
          background: transparent; color: $muted; font-size: 14px; text-align: left; }
QPushButton#evoNavGeneral, QPushButton#evoNavSounds, QPushButton#evoNavRecog, QPushButton#evoNavVideo, QPushButton#evoNavData, QPushButton#evoNavStats, QPushButton#evoNavEsports, QPushButton#evoNavUpdate:hover { background: $side_hover_bg; color: $text; }
QPushButton#evoNavGeneral, QPushButton#evoNavSounds, QPushButton#evoNavRecog, QPushButton#evoNavVideo, QPushButton#evoNavData, QPushButton#evoNavStats, QPushButton#evoNavEsports, QPushButton#evoNavUpdate:checked { background: $card; color: $text; font-weight: 500; }

/* 设置页 2026-12-18 第 26 轮 */
QWidget#evoSettingsSection { background: transparent; }
QLabel#evoLoFieldName { font-size: 13px; }
/* 录像设置栏 2026-12-18 第 27 轮 */
QCheckBox#evoRecCheck { font-size: 12px; spacing: 5px; }
/* 截图三块 + 推荐主播弹窗 2026-12-18 第 28 轮 */
QPlainTextEdit#evoRecUrl, QPlainTextEdit#evoRecReason { font-size: 12px; border: 1px solid $input_border; border-radius: 4px; background: $select_bg; color: $text; padding: 4px 6px; }
QComboBox#evoRecKind, QComboBox#evoRecPlatform { font-size: 12px; padding: 3px 6px; }
QFrame#evoShots { background: transparent; }
QDialog#evoRecDialog { background: $card; }
/* 公告卡片 2026-12-18 第 29 轮 */
QDialog#evoNcDialog { background: $card; }
QPushButton#evoNcTab { text-align: left; border: none; border-radius: 4px; background: transparent; padding: 7px 10px; }
QPushButton#evoNcTab:checked { background: $nav_on_bg; }
QLabel#evoNcBrand { font-size: 13px; font-weight: 700; letter-spacing: 1px; }
QLabel#evoNcTitle { font-size: 16px; font-weight: 600; }
QFrame#evoNcPage { background: transparent; }
/* 侧边栏三块 2026-12-18 第 30 轮 */
QFrame#evoSideBlocks { background: transparent; }
QFrame#evoSideCard { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoSidePanel { background: $inset; border-top: 1px solid $border; }
QFrame#evoAvatar { background: transparent; border-radius: 20px; }
/* 收支公示 2026-12-18 第 31 轮 */
QFrame#evoFinanceCard { background: $card; border: 1px solid $border; border-radius: 6px; }
/* ⚠ 第 108 轮：`.finance-more` 是**一行**（`style_settings.css:301`：
   `display: flex; justify-content: space-between` + `border-top: 1px solid var(--row-border)`
   + `padding-top: 8px` + `margin-top: 4px`），左边「截至 2026-12-08」（`--muted`）、
   右边「查看明细 ›」（`.finance-go` 是 `--text`）。
   壳里原来是两个 QLabel 竖着摆，整张卡高出一行；`WaterCanvas` 那道水面
   （结余只占收入 0.7%）就横着穿过「支出 −¥1,385.72」。
   `border-top` 交给这个 QFrame，`padding-top` 用布局的 contentsMargins 给
   （QSS 的 padding 在 QFrame 上只管内容区，两边一起写会打架） */
QFrame#evoFinanceMore { border-top: 1px solid $row_border; background: transparent; }
QLabel#evoFinanceMoreText { color: $muted; font-size: 12px; }
QLabel#evoFinanceGo { color: $text; font-size: 12px; }
QFrame#evoFinanceReady { background: transparent; }
QLabel#evoFinanceTitle { font-size: 15px; font-weight: 600; }
QTableWidget#evoFinanceTable { background: transparent; border: none; }
QDialog#evoFinanceDialog { background: $card; }
/* 全体玩家 2026-12-18 第 32 轮 */
QScrollArea#evoEveryonePage { background: transparent; border: none; }
QFrame#evoEveryoneCard { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoLockedPreview { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoLockedPanel { background: $card; border: 1px solid $border; border-radius: 6px; }
QLabel#evoGhostName { background: $border; border-radius: 3px; }
QLabel#evoCardTitle { font-size: 14px; font-weight: 600; }
QPushButton#evoCardMore { background: transparent; border: none; }
QTableWidget#evoEveryoneTable { background: transparent; border: none; }
QStackedWidget#evoEveryoneStack { background: transparent; }
/* 高光和剪辑 2026-12-18 第 33 轮 */
QScrollArea#evoClipsPanel { background: transparent; border: none; }
QFrame#evoClips { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoEditPanel { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoEditZoom { background: $card; border: 1px solid $border; border-radius: 6px; }
QPushButton#evoClipTile { background: transparent; border: 1px solid $border; border-radius: 5px; }
QLabel#evoClipThumb { background: $inset; border-radius: 4px; }
QLabel#evoClipNow { color: #ffffff; background: #b0483c; border-radius: 3px; }
QLabel#evoClipDuration { color: #cfd4dc; font-size: 10px; }
QPushButton#evoNudgeButton { background: $card; border: 1px solid $border; border-radius: 4px; }
/* 微信小程序那块 2026-12-18 第 34 轮 */
QFrame#evoCloudCard { background: $card; border: 1px solid $border; border-radius: 6px; }
QDialog#evoCloudDialog { background: $card; }
QDialog#evoCloudUnbindDialog { background: $card; }
/* `.cloud-qr`（style_settings.css:376）：232×232 **白底**方块、`padding: 6px`、
   `border-radius: 8px`、`box-shadow: 0 0 0 1px var(--border)`。
   白底两套主题都是白（二维码本身要印在白纸上），只有那圈 1px 描边跟主题 */
QFrame#evoCloudQr { background: #FFFFFF; border: 1px solid $border; border-radius: 8px; }
QLabel#evoCloudQrImage { background: #FFFFFF; color: $muted; }
QLabel#evoCloudWarn { color: #c8a05a; }
QLabel#evoCloudError { color: #d08a80; }
/* 消息页 2026-12-18 第 35 轮 */
QScrollArea#evoMessagesPage { background: transparent; border: none; }
QFrame#evoMsgItem { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoMsgList { background: transparent; border: none; }
QFrame#evoMsgEmpty { background: $card; border: 1px solid $border; border-radius: 6px; }
QLabel#evoMsgKind { color: $muted; }
QLabel#evoMsgNew { color: #ffffff; background: #b0483c; border-radius: 3px; padding: 0 4px; font-size: 10px; }
QLabel#evoMsgTitle { color: $text; }
QLabel#evoMsgTime { color: $muted; }
QLabel#evoMsgBody { color: $muted; }
QDialog#evoMsgClearDialog { background: $card; }
/* 数据页小件 2026-12-18 第 36 轮 */
/* `.legend-key`（style_overview.css:86）这一层只摆小方块和字 */
QFrame#evoLegendCell { background: transparent; border: none; }
/* `.combo-icons`（style_stats.css:122）gap 10、vertical-align middle */
QFrame#evoComboCell { background: transparent; border: none; }
QFrame#evoShareBar { background: transparent; border: none; }
QFrame#evoShareTrack { background: $border; border-radius: 3px; }
QFrame#evoShareFill { background: #6b8fb0; border-radius: 3px; }
QFrame#evoCardHead { background: transparent; border: none; }
/* ⚠ 第 108 轮：数据页顶部那条待确认提醒原来是 #2a2418 / #4a3f24 写死的，
   浅色主题底下是深褐底 + 深褐字（抓图上整条几乎看不见字）。总览页那条同名同义的用
   `$warn_bg` / `$warn_border`（`qt_theme.py:837` 那个 `QFrame#evoReview`），这一条跟着走 */
QFrame#evoReviewBanner { background: $warn_bg; border: 1px solid $warn_border; border-radius: 6px; }
/* `.stat-card`（style_stats.css:193）padding 10px 12px + 圆角 8 那一族 */
/* ⭐ 第 126 轮 `--csscards` 量出来的第一条真差异（agent-3 那条）：这条原来写 **6px**，
   依据 `.stat-card`（`style_stats.css:193`）是 **8px** —— 换成 `.card`（`style_base.css`）
   也是 8。⇒ 壳里跟网页走。⚠ 这一条是 `css_cards()` 那个 `pending` 窗口 reset 之后
   才露出来的（前面一直漏用上一条的依据、两条互相盖着看不见）*/
QFrame#evoKdCard { background: $card; border: 1px solid $border; border-radius: 8px; }
QFrame#evoStatCard { background: $card; border: 1px solid $border; border-radius: 5px; }
/* `.stats-kd-chart`（style_stats.css:198）壳里这一层是 QScrollArea，只当容器 */
QScrollArea#evoKdSection { background: transparent; border: none; }
/* `.chart-title`（style_stats.css:201）muted 12px + 下 4px */
QLabel#evoChartTitle { color: $muted; }
/* 数据页三张表 2026-12-18 第 37 轮 —— 第 125 轮按 --csscards 逐条写紧贴依据。
   ⚠ 一条规则一条注释、注释里**只写一个 class**：`qt_bgcheck.css_cards()` 那个 `pending`
   攒最近 6 条注释里的 class（`[-6:]`），写两个就串到上一条去了（第 125 轮实测：
   `evoKdCard` 的依据被抽成 `legend-key combo-icons`）。数值写在这一行里没事 ——
   抽的是 `.xxx`，`8px` / `11px 12px` 那种带不出点 */
/* `.peek-card`（style_stats.css:79）min-width 0 + 竖排，圆角 8 那一圈走 `.card` */
QFrame#evoLegendsCard { background: $card; border: 1px solid $border; border-radius: 6px; }
/* `.peek-card`（style_stats.css:79）四张卡同型，圆角 6 */
QFrame#evoCombosCard { background: $card; border: 1px solid $border; border-radius: 6px; }
/* `.peek-card`（style_stats.css:79）四张卡同型，圆角 6 */
QFrame#evoMatesCard { background: $card; border: 1px solid $border; border-radius: 6px; }
/* `.stats-table`（style_stats.css:19）行只有一条下边线、没底色 */
QFrame#evoTableRow { background: transparent; border: none; border-bottom: 1px solid $card; }
/* `.ref-row`（style_stats.css:38）muted 400；壳里那圈 `$inset` + 边框是第 37 轮自己加的 */
QFrame#evoRefRow { background: $inset; border: 1px solid $border; border-radius: 4px; }
/* `.stats-table`（style_stats.css:22）表头那一行没底色、12px */
QFrame#evoTableHeadRow { background: transparent; border: none; }
/* `.ref-row`（style_stats.css:38）跟着那一行、没底色 */
QFrame#evoRefLabel { background: transparent; border: none; }
QLabel#evoNum { color: $muted; font-size: 12px; }
QLabel#evoMateName { color: $text; }
QLabel#evoRefText { color: $text; font-size: 12px; }
QLabel#evoRefSub { color: $muted; font-size: 10px; }
QLabel#evoPeekRef { color: $muted; font-size: 11px; }
QLabel#evoPeekFoot { color: $muted; font-size: 11px; }
QLabel#evoTableEmpty { color: $muted; font-size: 12px; }
QWidget#evoSpark { background: transparent; }
/* 启动项那页 2026-12-19 第 38 轮 */
QFrame#evoLoItem { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoLoCmd { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoLoTips { background: transparent; border: none; }
QFrame#evoLoTipRow { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoLoCopy { background: $card; border: 1px solid $border; border-radius: 4px; }
QFrame#evoLoField { background: transparent; border: none; }
QLabel#evoLoLabel { color: $text; font-size: 12px; }
QLabel#evoLoNote { color: $muted; font-size: 11px; }
QLabel#evoLoArgs { color: $muted; font-size: 11px; }
QLabel#evoLoErr { color: #d08a80; font-size: 11px; }
QLabel#evoLoDesc { color: $muted; font-size: 11px; }
QLabel#evoLoHint { color: $muted; font-size: 10px; }
QLabel#evoLoWarn { color: #d8b060; font-size: 11px; }
QLabel#evoLoCount { color: $muted; font-size: 11px; }
QLabel#evoLoNameLen { color: $muted; font-size: 11px; }
QLabel#evoLoTipArgs { color: $text; font-size: 12px; }
QLabel#evoLoTipEffect { color: $muted; font-size: 11px; }
/* 七个片 2026-12-19 第 39 轮 */
QFrame#evoSeasonImport { background: $inset; border: 1px solid $border; border-radius: 6px; }
QWidget#evoSeasonDot { background: #6cb8a0; border-radius: 3px; }
QFrame#evoCalAspect { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoCalGuide { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoCalRes { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoCalStep { background: transparent; border: none; }
QFrame#evoNcVersion { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoRadarFragment { background: transparent; border: none; }
QWidget#evoEventIcon { background: transparent; }
QLabel#evoSeasonName { color: $text; font-size: 12px; }
QLabel#evoSeasonLive { color: $text; font-size: 11px; }
QLabel#evoSeasonLiveSr { color: $muted; font-size: 10px; }
QLabel#evoSeasonCount { color: $text; font-size: 11px; }
QLabel#evoSeasonDesc { color: $muted; font-size: 11px; }
QLabel#evoCalTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#evoCalDesc { color: $muted; font-size: 11px; }
QLabel#evoCalList { color: $text; font-size: 11px; }
QLabel#evoCalSize { color: $muted; font-size: 11px; }
QLabel#evoCalStepLabel { color: $text; font-size: 11px; }
QLabel#evoCalStepState { color: $muted; font-size: 11px; }
QLabel#evoCalPack { color: #d8b060; font-size: 11px; }
QLabel#evoPhoneTitle { color: $text; font-size: 14px; font-weight: 600; }
QLabel#evoPhoneDesc { color: $muted; font-size: 11px; }
QLabel#evoNcVersionNum { color: $text; font-size: 12px; font-weight: 600; }
QLabel#evoNcCurrent { color: #6cb8a0; font-size: 10px; }
QLabel#evoNcEmpty { color: $muted; font-size: 11px; }
QLabel#evoApexTitle { color: $text; font-size: 14px; font-weight: 600; }
QLabel#evoApexDesc { color: $muted; font-size: 11px; }
QLabel#evoRadarLabel { color: $muted; font-size: 11px; }
/* 电竞那两个子页 2026-12-19 第 40 轮 */
QFrame#evoSubEmpty { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoSubBanner { background: $card; border: 1px solid $border; border-radius: 6px; }
QFrame#evoScrimChip { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoScrimRow { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoPlaceCell { background: transparent; border: none; }
QFrame#evoPlayerCell { background: transparent; border: none; }
QFrame#evoPowered { background: transparent; border: none; }
QFrame#evoGhostLink { background: transparent; border: none; }
QFrame#evoWkChip { background: $inset; border: 1px solid $border; border-radius: 11px; }
QFrame#evoWkCol { background: transparent; border: none; border-bottom: 1px solid $border; }
QFrame#evoWkRow { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoScTeam { background: transparent; border: none; }
QFrame#evoWkWho { background: transparent; border: none; }
QWidget#evoWkBar { background: $dashed; border-radius: 1px; }
QLabel#evoSubEmptyTitle { color: $text; font-size: 13px; font-weight: 600; }
QLabel#evoSubEmptyDesc { color: $muted; font-size: 11px; }
QLabel#evoSubBannerText { color: $muted; font-size: 11px; }
QLabel#evoGhostLinkText { color: #7aa2c8; font-size: 11px; }
QLabel#evoScrimChipName { color: $text; font-size: 12px; font-weight: 600; }
QLabel#evoScrimChipSub { color: $muted; font-size: 10px; }
QLabel#evoScBoardName { color: $text; font-size: 13px; font-weight: 600; }
QLabel#evoScBoardSub { color: $muted; font-size: 11px; }
QLabel#evoScSource { color: $muted; font-size: 11px; }
QLabel#evoScNextLabel { color: $muted; font-size: 10px; }
QLabel#evoScNextWhen { color: $text; font-size: 11px; }
QLabel#evoScNextName { color: #e8a33d; font-size: 11px; }
QLabel#evoScTag { color: $text; font-size: 10px; }
QLabel#evoScCount { color: $muted; font-size: 10px; }
QLabel#evoScLegend { color: $muted; font-size: 10px; }
QLabel#evoScRank { color: $text; font-size: 11px; }
QLabel#evoScName { color: $text; font-size: 12px; }
QLabel#evoScPts { color: $text; font-size: 11px; }
QLabel#evoScKills { color: $text; font-size: 11px; }
QLabel#evoScChev { color: $muted; font-size: 12px; }
QLabel#evoScLogo { color: $muted; font-size: 11px; background: $card; border-radius: 4px; }
QLabel#evoScHeadRank { color: $muted; font-size: 10px; }
QLabel#evoScHeadTeam { color: $muted; font-size: 10px; }
QLabel#evoScHeadNum { color: $muted; font-size: 10px; }
QLabel#evoScHeadGame { color: $muted; font-size: 10px; }
QLabel#evoPlaceValue { color: $text; font-size: 11px; }
QLabel#evoPlayerIcon { color: #e8a33d; font-size: 9px; }
QLabel#evoPlayerKills { color: $text; font-size: 11px; }
QLabel#evoPlayerDamage { color: $muted; font-size: 10px; }
QLabel#evoPoweredText { color: $muted; font-size: 10px; }
QLabel#evoWkChipText { color: $text; font-size: 11px; }
QLabel#evoWkChipCount { color: $muted; font-size: 10px; }
QLabel#evoWkColText { color: $muted; font-size: 10px; }
QLabel#evoWkArrow { color: $muted; font-size: 9px; }
QLabel#evoWkRank { color: $text; font-size: 11px; }
QLabel#evoWkName { color: $text; font-size: 12px; }
QLabel#evoWkTeam { color: $muted; font-size: 10px; }
QLabel#evoWkIcon { color: #e8a33d; font-size: 12px; }
QLabel#evoWkVal { color: $text; font-size: 11px; }
QLabel#evoWkLogo { color: $muted; font-size: 11px; background: $card; border-radius: 4px; }
QLabel#evoWkBoardName { color: $text; font-size: 13px; font-weight: 600; }
QLabel#evoWkBoardSub { color: $muted; font-size: 11px; }
QLabel#evoWkHeadText { color: $muted; font-size: 10px; }
QLabel#evoWkTag { color: $text; font-size: 10px; }
QLabel#evoWkCount { color: $muted; font-size: 10px; }
QLabel#evoWkNone { color: $muted; font-size: 11px; }
QLabel#evoWkLegend { color: $muted; font-size: 10px; }
/* 平台登录那个小窗口 2026-12-19 第 45 轮 */
QDialog#evoLoginDialog { background: #0D0F13; }
QLabel#evoLoginTitle { color: #E8EAF0; font-size: 12px; font-weight: 600; }
QLabel#evoLoginTip { color: #9BA0AC; font-size: 11px; padding: 6px 10px;
    border-bottom: 1px solid #23262E; }
QPushButton#evoLoginCancel { color: #9BA0AC; background: transparent; border: 1px solid #23262E;
    border-radius: 4px; font-size: 11px; padding: 2px 8px; }
QPushButton#evoLoginCancel:hover { color: #F0B4C8; border-color: #3A3E4A; }

/* 看直播那一页 + Evo 自己的播放器 2026-12-19 第 44 轮 */
QFrame#evoWatchStage { background: transparent; border: none; }
QFrame#evoWatchCell { background: #0D0F13; border: 1px solid #23262E; border-radius: 6px; }
QFrame#evoWatchCell[big="true"] { border-color: #33363F; }
QWidget#evoWatchScreen { background: #07080A; border-radius: 5px; }
QFrame#evoWatchPlayer { background: #07080A; border: none; border-radius: 5px; }
QLabel#evoWatchChips { color: #E8EAF0; font-size: 11px; padding: 2px 6px; }
QToolButton#evoWatchCtl { color: #C8CCD6; background: transparent; border: none; border-radius: 4px;
    padding: 2px 6px; font-size: 14px; }
QToolButton#evoWatchCtl:hover { background: #23262E; color: #FFFFFF; }
QToolButton#evoWatchCtl:checked { background: $select_bg; color: #F0B4C8; }
QFrame#evoWatchBar { background: rgba(7, 8, 10, 214); border: none; border-radius: 5px; }
QSlider#evoWatchVolume::Groove-horizontal { height: 4px; background: #33363F; border-radius: 2px; }
QSlider#evoWatchVolume::Handle { width: 10px; height: 10px; border-radius: 5px; background: #F0B4C8; }
QPushButton#evoWatchQuality { color: #C8CCD6; background: transparent; border: none; font-size: 12px;
    padding: 2px 6px; }
QPushButton#evoWatchQuality:hover { background: #23262E; color: #FFFFFF; }
QPushButton#evoWatchQuality:disabled { color: $muted; }
QFrame#evoWatchDmPanel { background: $inset; border: 1px solid #23262E; border-radius: 6px; }
QLabel#evoWatchDmHead { color: #E8EAF0; font-size: 12px; font-weight: 600; }
QLabel#evoWatchDmValue { color: #9BA0AC; font-size: 11px; min-width: 42px; }
QSlider#evoWatchDmRange::Groove-horizontal { height: 4px; background: #33363F; border-radius: 2px; }
QSlider#evoWatchDmRange::Handle { width: 10px; height: 10px; border-radius: 5px; background: #F0B4C8; }
QPushButton#evoWatchDmReset { color: #9BA0AC; background: transparent; border: 1px solid #23262E;
    border-radius: 4px; font-size: 11px; padding: 2px 8px; }
QPushButton#evoWatchDmReset:hover { color: #F0B4C8; border-color: #3A3E4A; }

/* 快速剪辑那四片 + 改了就存 2026-12-19 第 41 轮 */
QFrame#evoRecEdit { background: $inset; border: 1px solid $border; border-radius: 6px; }
QFrame#evoRecZoom { background: $inset; border: 1px solid $card; border-radius: 6px; }
QFrame#evoRecLane { background: $inset; border: 1px solid $card; border-radius: 4px; }
QFrame#evoRecPiece { background: transparent; border: none; border-bottom: 1px solid $card; }
QFrame#evoRecPiece[selected="true"] { background: $select_bg; }
QFrame#evoAutosave { background: transparent; border: none; }
QWidget#evoRecCut { background: $dashed; border-radius: 3px; }
QWidget#evoRecCut[selected="true"] { background: $muted; }
QWidget#evoRecZoomTrack { background: $inset; border-radius: 3px; }
QLabel#evoRecTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#evoRecHelp { color: $muted; font-size: 10px; }
QLabel#evoRecTotal { color: $text; font-size: 12px; font-weight: 600; }
QLabel#evoRecBtn { color: $text; font-size: 11px; background: $card; border-radius: 4px; padding: 3px 8px; }
QLabel#evoRecSuggest { color: #7aa2c8; font-size: 11px; }
QLabel#evoRecZoomNo { color: $muted; font-size: 11px; }
QLabel#evoRecZoomLabel { color: $text; font-size: 11px; }
QLabel#evoRecZoomRange { color: $text; font-size: 11px; }
QLabel#evoRecZoomLen { color: $muted; font-size: 11px; }
QLabel#evoRecZoomSpan { color: $muted; font-size: 10px; }
QLabel#evoRecZoomStep { color: $muted; font-size: 12px; }
QLabel#evoRecZoomPlay { color: #e8a33d; font-size: 11px; }
QLabel#evoRecZoomLo { color: $muted; font-size: 9px; }
QLabel#evoRecZoomMid { color: $muted; font-size: 9px; }
QLabel#evoRecZoomHi { color: $muted; font-size: 9px; }
QLabel#evoRecPieceNo { color: $muted; font-size: 11px; }
QLabel#evoRecPieceRange { color: $text; font-size: 11px; }
QLabel#evoRecPieceLen { color: $muted; font-size: 11px; }
QLabel#evoRecPieceAct { color: $muted; font-size: 11px; }
QLabel#evoRecTool { color: $text; font-size: 11px; background: $card; border-radius: 4px; padding: 3px 8px; }
QLabel#evoRecStatus { color: $muted; font-size: 10px; }
QLabel#evoRecError { color: #e05c5c; font-size: 10px; }
/* ⚠ 第 509 轮：evoRecEmpty 原来混在录像页 10/11px 小字堆里，后写把 :519 那条
   13px 压成 11px——空态那句话在网页是 .empty-card 正文大小（13px muted）。
   字号交还 :519，这里只留颜色。
   ⚠ 第 511 轮：这三行当时写成了 Python 的井号注释——Qt 把 `#:` 当 ID 选择器读，
   当场断在 849 行，后面 1156 行（五张卡 24 像素内边距、滚动条 4A5160、虚线、
   行距线、开箱/工具页）整段静默丢。第 121 轮的病发第二遍，重新包回斜杠星号。 */
QLabel#evoRecEmpty { color: $muted; }
QLabel#evoAutosaveNote[kind="ok"] { color: #5cb87a; font-size: 10px; }
QLabel#evoAutosaveNote[kind="error"] { color: #e05c5c; font-size: 10px; }

QFrame#evoPacksBanner, QFrame#evoPacksCard { padding: 18px 20px; }
QWidget#evoPacksBody, QWidget#evoPacksText, QWidget#evoPacksCell { background: transparent; }
QLabel#evoPacksLead { font-size: 13px; font-weight: 600; }
QLabel#evoPacksValue { font-size: 26px; font-weight: 700; }
QLabel#evoPacksTag { font-size: 12px; }
QPushButton#evoPackChip { padding: 4px 12px; border-radius: 999px; }
/* ⚠ 第 100 轮：装 chip 那一排的那个 QWidget（右边一列 stretch 吃多余宽度，`qt_packs.TypeChips`）。
   它没有 objectName、QSS 也没提它，父级 `#evoPacksCard` 是 QFrame + 样式表背景 →
   这一块被按 `backgroundRole` 刷了一层**窗口底色**，抓图上 chip 右边多出一条 616 宽的深方块。
   显式一句 transparent 就不刷了 */
QWidget#evoPackChips { background: transparent }
/* `.pack-chip .num`（style_packs.css:35）：数字那个胶囊，inset 底、999 圆角 */
QLabel#evoPackChipNum { background: $inset; border-radius: 999px; color: $text; font-size: 12px }
/* `.packs-chip-kind`（:36）：火花 / 活动，muted、12 像素 */
QLabel#evoPackChipKind { color: $muted; font-size: 12px }
QLabel#evoPackChipName { color: $text; font-size: 13px }
QPushButton#evoPackChip:checked QLabel#evoPackChipName,
QPushButton#evoPackChip:checked QLabel#evoPackChipNum { color: $nav_on_text }

/* 工具页 2026-12-18 第 19 轮 */
/* ⚠ `QFrame#evoLoBox` 第 122 轮换成 `QFrame#evoLoRow`：壳里 `qt_apex_settings.py:450` 挂的是后者 */
QFrame#evoToolsHead, QFrame#evoToolCard, QFrame#evoToolSection, QFrame#evoLoRow, QFrame#evoLoGroup {
  padding: 18px 20px; }
QWidget#evoToolsBody, QWidget#evoToolText, QWidget#evoLoItem { background: transparent; }
QLabel#evoToolsH1 { font-size: 24px; font-weight: 700; color: $text; }
QLabel#evoToolName { font-size: 15px; font-weight: 600; }
QLabel#evoToolBlurb { font-size: 13px; }
QLabel#evoToolSteps { font-size: 13px; }
QLabel#evoLoLabel { font-size: 13px; }
QLabel#evoLoArgs { font-size: 12px; font-family: Consolas, monospace; }
QLabel#evoLoNote, QLabel#evoLoCredit, QLabel#evoLoFieldName { font-size: 12px; }
/* ⚠ `evoLoWhere` / `evoLoUnit` 第 122 轮删（表 3）：壳里改名了 —— `evoLoWhereName` / `evoLoFieldUnit` */
QLabel#evoLoLine { font-size: 13px; font-family: Consolas, monospace; }
QLabel#evoLoErr { font-size: 12px; }  /* ⚠ `evoLoGroupName` 第 122 轮删：壳里是 evoLoGroupTitle */
QFrame#evoLoItem { border: 1px solid $border; border-radius: 8px; }

/* 数据页的大图和三个 tab 2026-12-18 第 18 轮 */
/* ⚠ `QWidget#evoTierRow` 第 122 轮删（表 3）：全员榜那一行壳里不挂名字 */
QFrame#evoCurveCard, QWidget#evoCurvePlot, QWidget#evoCurveKey, QWidget#evoStatsTabs {
  background: transparent; }
QFrame#evoCurveCard { padding: 20px 24px; }
QLabel#evoTileLabel { font-size: 12px; }

/* 分页（.pager）：左边一句话，右边两个按钮 */
QLabel#evoPagerCount { color: $muted; font-size: 13px; background: transparent }
QPushButton#evoPagerPrev, QPushButton#evoPagerNext { padding: 6px 16px }

/* ---------- 提示条、空状态卡、地图卡、赛季卡 ---------- */
QFrame#evoAlert {
  background: $warn_bg;
  border: 1px solid $warn_border;
  border-left: 4px solid $warn_btn;
  border-radius: 6px;
}
#evoAlertTitle { font-size: 16px; font-weight: 600; }
#evoAlertText { font-size: 14px; }
QFrame#evoReview {
  background: $warn_bg;
  border: 1px solid $warn_border;
  border-radius: 6px;
}
#evoReviewText, #evoReviewGo { font-size: 14px; }
QFrame#evoMapsCard, QFrame#evoSeasonCard { padding: 24px; }
/* 卡片里的两个容器：QWidget 那条给每个控件都涂了 $bg，贴在卡片上就是深色框 */
QWidget#evoMapsAsk, QWidget#evoMapsGrid { background: transparent; }
#evoMapsName, #evoMapsSub, #evoMapsLeft, #evoMapsNext, #evoMapsError, #evoMapsAskFoot, #evoCdStarts { font-size: 12px; }
QWidget#evoMapsSlot {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}
#evoMapsTitle { font-size: 18px; font-weight: 600; }
QWidget#evoCdSlot {
  background: $card;
  border: 1px solid $row_border;
  border-radius: 6px;
}
#evoCdName, #evoCdPrefix { font-size: 13px; }
#evoCdBadge { font-size: 11px; font-weight: 500; }
#evoCdValue { font-size: 20px; font-weight: 700; }
#evoCdPct, #evoCdMeta { font-size: 12px; }
#evoCdNote { font-size: 11px; }

/* ---------- 六维图、猎杀线（2026-12-18，阶段 4 总览页第三批）---------- */
/* `settings.html:650-693` 那张 `<aside class="card about-card">`（右列最上面那块）。
   ⚠ 第 121 轮 `qt_qss` 表 1 抓出来的：`qt_settings.py:2472` 挂着名字、QSS 里一条按名字的都没有，
   卡框和圆角全靠通用那条 `QFrame[card="true"]` —— 补一条和 `evoRadarCard` 并排 */
QFrame#evoRadarCard, QFrame#evoPredatorCard, QFrame#evoAboutCard { padding: 24px; }
#evoCardTitle, #evoMapsTitle { font-size: 18px; font-weight: 600; }
#evoRadarMeta, #evoRadarStatus, #evoRadarEmpty, #evoRadarFoot, #evoRadarKey, #evoRadarLockFoot {
  font-size: 12px;
}
#evoRadarName { font-size: 12px; }
#evoRadarValue { font-size: 15px; }
#evoRadarLockIcon { font-size: 22px; }
#evoRadarLockTitle { font-size: 14px; }
/* 卡片里那几个容器：QWidget 那条给每个控件都涂了 $bg，贴在卡片上就是深色框 */
QWidget#evoRadarStack, QWidget#evoRadarPlot, QWidget#evoRadarLabel, QWidget#evoRadarGhost, QWidget#evoRadarKeyBox,
QWidget#evoRadarKeyLine, QWidget#evoPredatorRow, QWidget#evoPredatorBars { background: transparent; }
/* 锁住时那张小卡片：和地图三格一样的浅底 */
QFrame#evoRadarLock {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}
#evoPredatorLabel, #evoPredatorSub, #evoPredatorAxis, #evoPredatorFoot, #evoPredatorNote,
#evoPredatorWait { font-size: 12px; }
#evoPredatorAxis { font-size: 11px; }
QFrame#evoPredatorSlot {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}

/* ---------- 放一个录像那一页 + 启动项 + 账户/弹窗（2026-12-23 第 117 轮）----------
   ⚠ 这一批 objectName 是第 116–117 轮搬 `recordings_watch.html` / `tools_launch*.html` /
   `account.html` / `base.html` 那几族进来的，`qt_theme` 里一条规则都没有。
   没上色的那些不是「看不出来」——`QWidget` 那条通用规则给**每个**控件涂了 `$bg`，
   所以贴在卡片上的容器全是一块深色框（第 16 轮六维图那一族踩过同一个）。
   分三类：容器还底色、小字定字号、按钮定高度。 */

/* 容器：还底色 */
QWidget#evoRecWatchPage, QWidget#evoRecWatchRight, QWidget#evoRecEvents, QWidget#evoRecEventRow,
QWidget#evoLoPage, QWidget#evoLoStack, QWidget#evoLoBasket, QWidget#evoLoChips, QWidget#evoLoPresetRow,
QWidget#evoLoShareStack, QWidget#evoLoTipStack, QWidget#evoLoTipsTitle,
QWidget#evoAskStack, QWidget#evoAskCard, QWidget#evoAskMove, QWidget#evoAskMoveBar,
QWidget#evoAccountCard, QWidget#evoAccountHead, QWidget#evoAccountBlock, QWidget#evoAccountSummary,
QWidget#evoPhoneDialog, QWidget#evoApexDialog, QWidget#evoEmailDialog, QWidget#evoAvatarDialog,
QWidget#evoAvatarScroll, QWidget#evoAvatarSection, QWidget#evoRestoreDialog, QWidget#evoRestoreTable {
  background: transparent;
}

/* 事件列表那一行 + 剪辑轨的提示条 */
QFrame#evoRecEventRow { border-bottom: 1px solid $row_border; }
#evoRecEventText { font-size: 13px; }
#evoRecEventWhen, #evoRecEventKind { font-size: 12px; color: $muted; }
/* ⚠ `#evoRecEventKfs` 第 122 轮删（表 3）：`qt_recordings_watch.py:389` 挂的是 evoRecEventKind */
#evoRecNoEvents { color: $muted; font-size: 13px; }
#evoRecBlackNote, #evoRecLimitNote, #evoRecUnowned, #evoRecLaneHint,
#evoRecWatchNote, #evoRecTools { font-size: 12px; color: $muted; }
/* ⚠ `#evoRecWatchMeta` 第 122 轮从上面那串挪出来单写（agent-2 交账）：网页那边
   `recordings_watch.html:25-38` 那一格是 11px、而且**可点**（点一下跳到那一局的战绩）→
   加一条 `:hover` 下划线。壳里 `qt_recordings_watch.py:650` 挂了名字、`:711` 那行也写着样式 */
#evoRecWatchMeta { font-size: 11px; color: $muted; }
#evoRecWatchMeta:hover { text-decoration: underline; }
#evoRecBlackNote {
  padding: 8px 12px;
  border: 1px solid $warn_pill_border;
  border-radius: 6px;
  background: $warn_pill_bg;
  color: $text;
}
#evoRecLaneHint {
  border: 1px dashed $dashed;
  border-radius: 6px;
  padding: 6px 10px;
}
#evoRecBack, #evoRecEditToggle, #evoRecMergeToggle { min-height: 26px; padding: 2px 10px; }

/* 启动项那一页：非官方那一栏 + 读 Steam 那个框 + 提示条那颗 */
#evoLoTipsNote, #evoLoTipsState, #evoLoSteam, #evoLoGroupTitle, #evoLoBasketTitle, #evoLoCmdTitle {
  font-size: 12px;
  color: $muted;
}
/* ⚠ `QFrame#evoLoTipsBox` 第 122 轮删：壳里是 evoLoTips */
QFrame#evoLoSteam, QFrame#evoLoBasket {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}
QPushButton#evoFavAct, QPushButton#evoLoSteam { min-height: 26px; padding: 3px 12px; }
/* ⚠ `#evoLoSteamBtn` 第 122 轮删：壳里是 evoLoSteam */

/* 那一族弹窗：标题、说明、进度 */
#evoAccountTitle, #evoAccountHead { font-size: 16px; font-weight: 600; }
/* ⚠ `#evoAcctDesc` 第 122 轮删（表 3）：账户页那一行壳里用的是 `evoSettingDesc` */
#evoAccountLabel, #evoAccountSummary, #evoAcctIntro, #evoAskHint {
  font-size: 12px;
  color: $muted;
}
#evoAcctNick, #evoAcctName, #evoAcctCode { font-size: 13px; }
QFrame#evoAcctDeleteItem, QFrame#evoAskChoice {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}
#evoAcctDeleteItem { padding: 10px 12px; }
#evoAskChoiceTitle { font-size: 13px; font-weight: 600; }
#evoAskChoiceDesc { font-size: 12px; color: $muted; }
#evoAskMoveText { font-size: 12px; color: $muted; }
QProgressBar#evoAskMoveBar {
  min-height: 6px;
  max-height: 6px;
  border: 0;
  border-radius: 3px;
  background: $inset;
}
#evoPodiumRank, #evoPodiumRate, #evoPodiumMeta { font-size: 12px; color: $muted; }
#evoPodiumName { font-size: 13px; font-weight: 600; }
#evoPhoneQr {
  background: #FFFFFF;
  border: 1px solid $border;
  border-radius: 6px;
}
#evoPhoneDesc, #evoPhoneStatus, #evoAcctMail { font-size: 12px; color: $muted; }

/* ---------- 截图那三行（`_shots.html` + `settings.html:391-437`，第 118 轮 agent-1）---------- */
/* ⚠ `evoShots` 那块要 transparent：简报第 6 条那条通用的 `QWidget { background: $bg }`
   会给它涂一块深色框，而网页那边 `.shots-block` 是透明的（就两行小字挂在设置行下面）*/
QFrame#evoShots { background: transparent; border: none; }
QLabel#evoShotsUsage, QLabel#evoShotsPath, QLabel#evoShotsClean { font-size: 11px; color: $muted; }
/* `ShotsBlock.apply_theme()` 已经用 `colors()["muted"]` 写过一遍行内样式，这几条是锦上添花 */
QMessageBox#evoShotsConfirm { background: $bg; }
QMessageBox#evoShotsConfirm QLabel { background: transparent; }

/* ---------- 第 156 轮：`qt_qss` 表 1 最后那 6 个（上限 0，多一个就红）---------- */
/* 153/154 轮那三颗自建确认框——校准 guard、认领确认、账户合并——跟上面
   `evoShotsConfirm` 同一 `clean_dialog` 血统（带类名前缀：不进 csscards 的裸名账） */
QMessageBox#evoCalGuard, QMessageBox#evoClaimConfirm, QMessageBox#evoMergeConfirm { background: $bg; }
QMessageBox#evoCalGuard QLabel, QMessageBox#evoClaimConfirm QLabel, QMessageBox#evoMergeConfirm QLabel { background: transparent; }
/* 校准页脏徽标（`:210` `#ui-cal-dirty`，第 153 轮）：跟通用那条 muted 同款，名字规则补个字号 */
QLabel#evoCalDirty { color: $muted; font-size: 11px; }
/* 总览页统计模式药丸那一排（`overview.html:193` 那个 `.ov-mode-bar`，第 153 轮）：
   透明容器，药丸本身归 evoGhost/evoPrimary */
QWidget#evoOverviewModes { background: transparent; }
/* 放大条底下事件点那层（第 154 轮，网页那边就是 `.rec-zoom-evs`，`style_recordings.css:380`）：
   贴在轨道上的透明 overlay，只画点 */
QWidget#evoRecZoomEvs { background: transparent; }

/* ---------- 看直播名单最下面那一颗（`esports_watch.html:246`，第 118 轮 agent-4）---------- */
/* 网页 `.watch-suggest` 是名单栏最下面一行**文字按钮**（`btn-text` 那一档）：
   不给它还底色就是一块 `--bg` 的深色方框（铁律 6 那条通用的 `QWidget { background: $bg }`）*/
QPushButton#evoWatchSuggest {
  background: transparent;
  border: none;
  color: $muted;
  font-size: 12px;
  text-align: left;
  padding: 6px 2px;
}
QPushButton#evoWatchSuggest:hover { color: $accent; }

/* ---------- 战绩页那颗小字提示（第 120 轮 agent-1）---------- */
/* `qt_shots.py` 那一行下面那句「共 N 张 · 0 B」——`.setting-desc` 那一档 */
QLabel#evoMatchShotHint { color: $muted; font-size: 11px; }

/* ---------- 完整表格外面那层 `TableScroll`（第 121 轮 agent-3）---------- */
/* `qt_stats_tables.py` 新类：`setWidgetResizable(False)` + 横 AsNeeded + 竖 AlwaysOff + NoFrame。
   `LegendCard` min 556 → 326，九列那一页的 532 从卡的 min 链摘掉（`stats.png` 1172 → 1052）。
   viewport 那一层挂 `evoTableScrollViewport` —— 铁律 7 那条通用 `QWidget { background: $bg }`
   不给它挂就是一块页面底色的方块 */
/* `.table-wrap`（style_base.css:503）overflow-x auto 那一层，壳里换成 QScrollArea */
QScrollArea#evoTableScroll { background: transparent; border: 0; }
/* `.table-wrap`（style_base.css:503）里面那个视口，铁律 7 透明 */
QWidget#evoTableScrollViewport { background: transparent; }
/* 第 133 轮：上游 #298 那条吸顶滚动条（`.table-scroll-top`，style_base.css:602-613）——
   网页 `scrollbar-color: var(--table-scroll-thumb) var(--table-scroll-track)` 上两个色；
   壳里落点就是这条横滚动条：轨用 --table-scroll-track、把手用 --table-scroll-thumb
   + 999px 圆角（`:630` webkit 那两行的意思） */
QScrollArea#evoTableScroll QScrollBar:horizontal { height: 8px; margin: 2px; background: $table_scroll_track; border-radius: 4px; }
QScrollArea#evoTableScroll QScrollBar::handle:horizontal { min-width: 40px; background: $table_scroll_thumb; border-radius: 4px; }
QScrollArea#evoTableScroll QScrollBar::handle:horizontal:hover { background: $muted; }

/* ---------- 六维图 big 那张数字表（第 121 轮 agent-3）---------- */
/* `RadarTable`（`qt_overview.py:1509`）：表头 + 数据行一个 grid（第 81 轮那条「几列要对得齐」）。
   `evoRadarTableBody` / `evoRadarBody` 两个是透明容器 —— 铁律 7 那条通用 `QWidget { background }`
   会给它们各涂一块。行线是 1 像素高的 `QFrame`（`:1557`），网页那边是 `<tr>` 的 border-bottom */
QWidget#evoRadarBody { background: transparent; }
QWidget#evoRadarTableBody { background: transparent; }
QLabel#evoRadarTableHead { background: transparent; border: 0; border-bottom: 1px solid $row_border; color: $muted; }
QLabel#evoRadarTableCell { background: transparent; border: 0; }
QFrame#evoRadarTableRow { background: $row_border; border: 0; }
/* 右列那一层 `QScrollArea`：窄栏配细一点的槽（通用那条 12 像素在 300 宽那一列里太粗） */
QScrollArea#evoSettingsSide QScrollBar:vertical { width: 8px; margin: 2px; }
QScrollArea#evoSettingsSide QScrollBar::handle:vertical { min-height: 40px; }

/* ---------- 设置页右列 + 六维图（第 119 轮 agent-3 建议的三条）---------- */
/* ⚠ 铁律 7：通用那条 `QWidget { background: $bg }` 会给透明容器涂一块深色框。
   右列自己套一层 QScrollArea（网页那边整页一起滚、右列跟着走），
   滚动区那层框和内容件那一层都要显式透明 */
QScrollArea#evoSettingsSide { background: transparent; border: none; }
QWidget#evoSettingsSideBody { background: transparent; }
/* `.locked-text` 那一档（`_radar.html:31`「玩家比一比伤害」「英雄池和生存」）：
   `apply_theme` 里给了兜底、QSS 没给 */
QLabel#evoRadarLockDesc { font-size: 12px; color: $muted; }

/* ---------- 录像那几页（第 119 轮 agent-2 建议的三条）---------- */
/* ⚠ `evoRecBulkCount` 要定宽：空着的时候那句「点卡片选择录像，按住 Shift 可以连着选」
   比「已选 N 局 · 共 X」长一倍，不定宽右边那四颗会左右跳 */
QLabel#evoRecBulkCount { min-width: 240px; }
/* 「筛出 N 个 / 共 M 个」那颗同理：数字位数一变右边四颗就左右跳 */
QLabel#evoRecCount { min-width: 130px; }
/* 试录那一格是活状态（`正在录制，已录 N 秒` 每秒变），比行名小一号 */
/* ⚠ 第 121 轮：`.setting-desc { font-size: 13px }`（`style_settings.css:109`）——
   第 119 轮那三条跟着启动页那条写的 12，设置页 `SettingRow.desc` 用的也是这个名 */
QLabel#evoLoNote { font-size: 13px; color: $muted; }
/* `RangeDialog` 那两个日期框开了 `setCalendarPopup(True)`：默认 16px 的箭头在 126px 宽的框里挤 */
QDateEdit#evoRecDate { padding: 4px 8px; }
QDateEdit#evoRecDate::down-arrow { width: 12px; }

/* ---------- 关于那张卡（`settings.html:650-693`，第 118 轮 agent-3）---------- */
/* ⚠ `evoAboutPrinciple` 要 transparent：铁律 6 那条通用的 `QWidget { background: $bg }`
   会把它涂成一块深色框（网页那边 `.principles li` 是透明的）*/
QWidget#evoAboutPrinciple { background: transparent; }
/* 编号那个圆牌：网页是 `.principles .pr-N::before` 用 CSS 画的，壳里是一个 QLabel */
QLabel#evoAboutPrNum {
  background: $card;
  border-radius: 9px;
  min-width: 18px;
  min-height: 18px;
  max-width: 18px;
  max-height: 18px;
  font-size: 11px;
  color: $muted;
}
QLabel#evoAboutPrName { font-size: 12px; font-weight: 600; color: $text; }
/* `:659` 那颗「查看源代码 ↗」：照 `.source-link` 那一档（文字按钮，不是方框） */
QPushButton#evoAboutLink {
  background: transparent;
  border: none;
  color: $accent;
  font-size: 12px;
  text-align: left;
  padding: 0;
}
/* 这两个框 460 宽（`setFixedWidth` 过了），底色跟 `SupportDialog` 一致就行 */
QDialog#evoMirrorNotice, QDialog#evoMoveExisting { background: $bg; }
/* ⚠ `evoDesc` 这个名字第 116 轮起就在用，`qt_theme` 里一条规则都没有（第 118 轮补） */
QLabel#evoDesc { font-size: 11px; color: $muted; }
/* 同欠着的两颗（`LogDialog` / `SupportDialog` / 镜像提示 / 改用那份数据 四个框都在用） */
QLabel#evoDialogClose, QLabel#evoDialogNext, QPushButton#evoDialogClose, QPushButton#evoDialogNext {
  font-size: 12px;
}
QPushButton#evoDialogNext { padding: 4px 14px; }

/* ---------- 滚动条（面板里是浏览器自带的，这里给一条细的）---------- */
QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: $dashed; border-radius: 5px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle:horizontal { background: $dashed; border-radius: 5px; min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* =====================================================================
   第 122 轮：`tools/qt_qss.py` 表 1 那 346 个「有名没按名字的规则」按模块补族
   =====================================================================
   每一行右边写着**依据** —— `panel/static/style_*.css` 里那个 class 的声明。
   ⚠ 别凭 objectName 猜样式（第 122 轮简报第 ⑥ 节那条）：`qt_clips` 那 29 个不是
   `.lane-*`（CSS 里根本没有这一族），是 `style_recordings.css` 的 `.rec-clip*` / `.rec-edit*`。
   ⚠ 一律用**裸 `#名`** 选择器，不写 `QLabel#名`：壳里那些变量的类型在 `ast` 里
   一半是 `?`（`self._boxes.get(…)` 那种），写死类型就选不中；裸 id 的 specificity
   （1 个 id）压得住上面 `QFrame[card="true"] QWidget { background: transparent }`。
   ⚠ 只给**字**和**框**的属性：字号、字重、颜色、边框、圆角、内边距。
   布局（padding 之外）归 `code/qt_*.py`，底色归 `[card="true"]` 那一档。 */

/* ---------- 录像剪辑那一套（29 个，`style_recordings.css` `.rec-clip*` / `.rec-edit*`）---------- */
/* `.rec-clip { border: 1px solid var(--border); border-radius: 8px; background: var(--card) }` */
#evoClipTile { border: 1px solid $border; border-radius: 8px; background: $card; }
/* `.rec-clip-thumb { aspect-ratio: 16/9; background: var(--inset) }` */
#evoClipThumb { background: $inset; border-radius: 8px 8px 0 0; }
/* `.rec-duration { padding: 2px 6px; border-radius: 4px; background: rgba(0,0,0,.72);
   color: #fff; font-size: 12px }` —— 压在缩略图右下角那一块 */
#evoClipDuration { background: rgba(0, 0, 0, 190); color: #FFFFFF; font-size: 12px; border-radius: 4px; }
#evoClipNow { color: $accent; font-size: 12px; font-weight: 600; }        /* `.rec-clip.current` */
/* `.rec-clip-name { font-size: 14px; font-weight: 600 }` */
#evoClipName { font-size: 14px; font-weight: 600; }
/* `.rec-clip-range { font-size: 12px; color: var(--muted); font-weight: 500 }` */
#evoClipRange { font-size: 12px; color: $muted; font-weight: 500; }
/* `.rec-clip-note { margin-top: 8px; font-size: 13px }` */
#evoClipNote { font-size: 13px; color: $muted; }
/* `.rec-clip-icons { display: flex; gap: 6px }` —— 事件图标那一排，只给颜色 */
#evoClipKinds { color: $muted; font-size: 12px; }
/* `.rec-clips-head h3 { font-size: 16px; font-weight: 600 }` / `.rec-count { color: var(--muted);
   font-size: 13px }` / `.rec-clip-count { color: var(--info-text) }` */
#evoClipsTitle { font-size: 16px; font-weight: 600; }
#evoClipsCount { font-size: 13px; color: $muted; }
#evoClipsEmpty, #evoEditEmpty { font-size: 13px; color: $muted; }         /* `.rec-edit-empty` */
/* `.rec-clips-actions .btn` —— 那一排文字按钮里的主按钮 */
#evoClipsSave { padding: 4px 14px; font-size: 13px; }
/* `.rec-edit { padding: 14px 16px 16px; border: 1px solid var(--border); border-radius: 8px;
   background: var(--inset) }` */
#evoEditPanel { border: 1px solid $border; border-radius: 8px; background: $inset; }
#evoEditTitle { font-size: 16px; font-weight: 600; }                      /* `.rec-edit h3` */
#evoEditHelp { font-size: 13px; color: $muted; }                          /* `.rec-edit-help` */
#evoEditStatus { font-size: 13px; color: $muted; }                        /* `.rec-edit-status` */
#evoEditTotal { font-size: 13px; color: $muted; }                         /* `.rec-count` */
#evoEditError { font-size: 12px; color: $bad; }                           /* `.rec-edit-error` */
/* `.rec-edit-no { width: 22px; height: 22px; border-radius: 50%; background: var(--p3-bg);
   color: var(--p3-fg); font-size: 12px; text-align: center }` */
#evoPieceNo { background: $p3_bg; color: $p3_fg; font-size: 11px; border-radius: 10px;
             min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; }
#evoPieceRange { font-size: 12px; color: $muted; }                        /* `.rec-edit-range` */
#evoPieceLen { font-size: 12px; color: $muted; }                          /* `.rec-edit-len` */
#evoNudgeGroup { font-size: 12px; color: $muted; }                        /* `.rec-edit-tools` */
#evoNudgeLabel { font-size: 12px; color: $muted; font-weight: 500; }      /* `.lo-set-title` */
/* 缩放那一排（`.rec-cut-no` 那个圆牌 + `.lo-num` 那一族） */
#evoZoomNo { background: $p3_bg; color: $p3_fg; font-size: 11px; border-radius: 9px;
             min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }
#evoZoomLabel { font-size: 12px; color: $muted; font-weight: 500; }
#evoZoomRange, #evoZoomSpan, #evoZoomStep { font-size: 12px; color: $muted; }

/* ---------- 启动器（26 个，`style_tools.css` `.lo-*` / `.logs-*`）---------- */
#evoLoFieldLabel { font-size: 12px; color: $muted; }                      /* `.lo-field` 那个 label */
#evoLoFieldInput { background: $select_bg; border: 1px solid $input_border; border-radius: 4px;
                   padding: 4px 8px; color: $text; }                      /* `.logs-note` 那一档 */
#evoLoFieldUnit { font-size: 12px; color: $muted; }                       /* `.lo-num` */
#evoLoPick { color: $text; font-weight: 500; }                            /* `.lo-pick` */
#evoLoLabel2 { font-size: 13px; font-weight: 500; }                       /* `.lo-label` */
#evoLoExtra, #evoLoWhereName { font-size: 12px; color: $muted; }          /* `.lo-note` */
/* `.lo-set-tag { border: 1px solid var(--border); border-radius: 999px; font-size: 11px;
   line-height: 18px }` —— 匿名 / 已登录那两个小牌 */
#evoLoAnon, #evoLoSigned { border: 1px solid $border; border-radius: 999px; font-size: 11px;
                           color: $muted; }
#evoLoShareTitle, #evoLoTipsTitle { font-size: 16px; font-weight: 600; }   /* `.dialog h2`（壳里是 Tips 不是 Tip） */
#evoLoShareName { font-size: 13px; font-weight: 500; }
#evoLoShareCmd, #evoLoCode { font-size: 12px; color: $muted; }             /* `.lo-args` */
#evoLoShareOpen, #evoLoTipOpen { font-size: 13px; }
/* `.lo-basket-head` 那一排上下移 + 方案名 */
#evoLoPresetName { font-size: 13px; font-weight: 600; }
#evoLoPresetWho { font-size: 12px; color: $muted; }
#evoLoPresetUp, #evoLoPresetDown, #evoLoTipUp, #evoLoTipDown { font-size: 12px; color: $muted; }
#evoLoTipArgsInput, #evoLoTipEffectInput { background: $select_bg; border: 1px solid $input_border;
                                           border-radius: 4px; padding: 3px 8px; }
#evoLoShareDialog, #evoLoTipDialog { background: $bg; }

/* ---------- 侧边栏（25 个，`style_base.css` `.side-*` / `.acct-*` + `style_promo.css`）---------- */
#evoSideSlot, #evoSideSlotLabel { font-size: 11px; color: $muted; }
#evoSideTitle { font-size: 13px; font-weight: 600; color: $text; }          /* `.nc-group-name` */
#evoSideLabel { font-size: 12px; color: $muted; }                           /* `.setting-desc` */
#evoSideDesc { font-size: 12px; color: $muted; }
#evoSideAcctSub { font-size: 12px; color: $muted; }                        /* `.acct-menu-mail`（壳里是 SideAcctSub） */
#evoSideNick { font-size: 13px; font-weight: 600; color: $text; }
#evoSideValue { font-size: 13px; color: $text; }
#evoSideKey { font-size: 12px; color: $muted; }
#evoSideTag { border: 1px solid $border; border-radius: 999px; font-size: 11px; color: $muted; }
#evoSideButton { font-size: 13px; }
#evoSideGo { font-size: 12px; color: $info_text; }                          /* `.nc-link` */
/* `.avatar { border-radius: 50%; background: var(--nav-on-bg) }` */
#evoAvatarText { font-size: 13px; font-weight: 600; color: $text;
                 background: $nav_on_bg; border-radius: 13px; min-width: 26px; min-height: 26px; }
/* `.acct-menu` / `.acct-menu-head` / `.acct-menu-mail` */
/* ⚠ 第 123 轮 `--csscards` 报的：`.acct-menu` 那一族圆角是 10（继承 `.menu` 那一档），我写了 8 */
#evoAcctMenu { background: $card; border: 1px solid $border; border-radius: 10px; }
#evoAcctMenuHead { font-size: 12px; color: $muted; }
/* `.acct-menu` 那个名字行（`style_account.css:70`：15px / 600 / `var(--text)`）。
   ⚠ 第 124 轮 `double_styles()` 那一档对出来的：壳里内联写的是 13px，**两边一起错** */
#evoAcctMenuName { font-size: 15px; font-weight: 600; color: $text; }
#evoAcctMenuMail { font-size: 13px; color: $muted; }
/* `.side-demo` 那一块（演示模式的药丸）*/
#evoSideDemo { border: 1px solid $warn_border; border-radius: 999px; background: $warn_bg; }
/* ⚠ `style_base.css:220` `.pill-demo` 那个字是 **13px** —— 壳里内联和这条 QSS 原来都写 11px，
   第 124 轮 `double_styles()` 对出来**两边一起错**（agent-4 抓图核的）*/
#evoSideDemoText { font-size: 13px; color: $warn_text; }
#evoSideDemoDot { background: $warn_text; border-radius: 4px; min-width: 6px; max-width: 6px;
                  min-height: 6px; max-height: 6px; }
#evoSidePromo { border: 1px solid $border; border-radius: 8px; }            /* `.promo-side-link` */
#evoSidePromoImg { background: $inset; border-radius: 8px 8px 0 0; }
/* `.promo-side-tag`（`style_promo.css:6-7`：11px / 600 / `var(--muted)` / 1px `--border` /
   `--card` 底 / 圆角 4）。⚠ 壳里内联**三个值全错**（用了 accent、10px、没框）——
   第 124 轮 agent-4 那条「壳里删掉、QSS 补上」，这条原来就是对的 */
#evoSidePromoTag { font-size: 11px; font-weight: 600; color: $muted; border: 1px solid $border;
                   background: $card; border-radius: 4px; }
#evoSidePromoSponsor { font-size: 12px; color: $muted; }                    /* `.promo-text` */

/* ---------- 全员榜（27 个，`style.css` `.podium*` / `.tier-*` / `.locked-*`）---------- */
/* `.podium-cap, .podium-meta { color: var(--muted); font-size: 12px }` */
#evoPodiumWho, #evoPodiumYou { font-size: 12px; color: $muted; }
/* `.podium-step .num { color: var(--step); font-size: 18px; font-weight: 700 }` */
#evoPodiumStep { font-size: 18px; font-weight: 700; color: $text; }
#evoPodiumRate { font-size: 12px; color: $muted; }
/* `.podium-name { line-height: 20px }` + `.es-fav-chip-name { font-weight: 600 }` */
#evoPodium { background: $card; border: 1px solid $border; border-radius: 8px; }
/* `.tier-name { }` / `.tier-count { text-align: right; color: var(--muted) }` */
#evoTierName { font-size: 13px; font-weight: 500; }
#evoTierCount { font-size: 13px; color: $muted; }
/* `.everyone-meta .num { color: var(--text); font-weight: 500 }` */
#evoEveryoneHead, #evoEveryoneMeta { font-size: 13px; color: $muted; }
#evoEveryoneBack { font-size: 13px; color: $muted; }                       /* `.watch-back` */
/* `.podium-rest .rest-rank { color: var(--muted); font-size: 15px; font-weight: 700 }` */
#evoRowRank { font-size: 14px; font-weight: 700; color: $muted; }
#evoRowName { font-size: 14px; font-weight: 600; color: $text; }
#evoRowValue { font-size: 14px; color: $text; }
#evoRowMeta { font-size: 12px; color: $muted; }
/* `.tile-label` / `.tile-value` / `.tile-text`（`.es-count { font-size: 13px; color: muted }`）*/
#evoTileText { font-size: 12px; color: $muted; }
#evoTileValue { font-size: 15px; font-weight: 600; color: $text; }
/* `.stats-empty { padding: 28px; text-align: center; color: var(--muted); font-size: 13px;
   border: 1px dashed var(--dashed); border-radius: 6px }` */
#evoStatsEmpty { font-size: 13px; color: $muted; }
/* `.locked-panel h2 { font-size: 18px; font-weight: 600 }` / `.locked-text { muted 13 }` /
   `.locked-foot { muted 12 }` */
#evoLockedTitle { font-size: 16px; font-weight: 600; color: $text; }
#evoLockedText { font-size: 13px; color: $muted; }
#evoLockedFoot { font-size: 12px; color: $muted; }
#evoLockedButton { font-size: 13px; }
/* `.ghost-bar { height: 8px; border-radius: 999px; background: p3 55% }` */
#evoBar { background: $p3_bg; border-radius: 999px; }
#evoGhostDot { background: $p3_bg; border-radius: 4px; min-width: 6px; max-width: 6px;
               min-height: 6px; max-height: 6px; }
/* `.all-modes` 那一排筛选按钮（`.fb-sort button { color: var(--muted) }`）*/
#evoAllModes, #evoAllRanges, #evoAllTiers { font-size: 13px; color: $muted; }
#evoRefresh { font-size: 13px; }

/* ---------- 观战页（21 个，`style_watch.css` `.watch-*`）---------- */
#evoWatchPage, #evoWatchSide { background: $bg; }
#evoWatchTitle { font-size: 15px; font-weight: 700; color: $text; }          /* `.watch-title` */
#evoWatchBack { font-size: 13px; color: $muted; }                            /* `.watch-back` */
#evoWatchName { font-size: 14px; font-weight: 600; color: $text; }           /* `.es-st-name` */
#evoWatchTeam { font-size: 12px; color: $muted; }                            /* `.es-st-team` */
#evoWatchTeamTitle { font-size: 16px; font-weight: 600; }                    /* `.es-section > h2` */
#evoWatchAvatar { font-size: 13px; font-weight: 600; color: $text; }
#evoWatchMark { background: $bad; color: #FFFFFF; font-size: 11px; border-radius: 4px; }
#evoWatchNote, #evoWatchHint { font-size: 13px; color: $muted; }
#evoWatchLink { font-size: 13px; color: $info_text; }
#evoWatchGo { font-size: 13px; font-weight: 600; }
#evoWatchEmpty { font-size: 13px; color: $muted; }                           /* `.stats-empty` */
#evoWatchRow { font-size: 13px; }
/* `.watch-dm-panel { font-size: 13px }` / `.watch-dm-head { 12px 600 #B4BAC6 }` */
#evoWatchSeg, #evoWatchSegBtn { font-size: 12px; }
/* 扫码登录那一族（`.cloud-qr-wait { color: #5F6670; font-size: 13px }`）*/
#evoLoginQr, #evoQrLogin { background: $card; border-radius: 8px; }
#evoLoginStatus { font-size: 13px; color: $muted; }

/* ---------- 云备份（18 个，`style_account.css` `.cloud-*`）---------- */
#evoCloudTitle { font-size: 17px; font-weight: 600; color: $text; }          /* `.cloud-body h2` */
#evoCloudName { font-size: 14px; font-weight: 600; color: $text; }
#evoCloudDesc { font-size: 13px; color: $muted; }                            /* `.setting-desc` */
#evoCloudLast, #evoCloudStatus { font-size: 12px; color: $muted; }
#evoCloudStep { font-size: 13px; color: $muted; }                            /* `.cloud-wait` */
#evoCloudHowto { font-size: 13px; color: $muted; }
#evoCloudOldYes, #evoCloudOldNo { font-size: 13px; color: $muted; }
#evoCloudBind, #evoCloudSync { font-size: 13px; }
#evoCloudUnbind { font-size: 13px; }
#evoCloudAction { font-size: 13px; }
#evoCloudUnbindDesc { font-size: 13px; color: $muted; }
#evoCloudCancel { font-size: 12px; }
#evoCloudUnbindOk { font-size: 13px; }
#evoCloudDialogTitle { font-size: 17px; font-weight: 600; color: $text; }
#evoCloudWait { font-size: 13px; color: $muted; }

/* ---------- 赛事 / 周榜（17 个，`style_esports.css` `.sc-*` / `.wk-*` / `.powered-*`）---------- */
#evoScrimPage, #evoWeeklyPage { background: $bg; }
#evoEsNav { font-size: 13px; color: $muted; }                                /* `.settings-nav a` */
#evoScBoard, #evoWkBoard { background: $card; border: 1px solid $border; border-radius: 8px; }
#evoScLegendTip { font-size: 12px; color: $muted; }                          /* `.legend-key` */
#evoScrimPlayer, #evoScPlayerIn, #evoScPlayerLine { font-size: 13px; }
#evoScPlayerName { font-size: 13px; font-weight: 600; color: $text; }        /* `.sc-table .sc-team` */
/* `.sc-next { border: 1px solid var(--border); border-radius: 6px; background: var(--card);
   font-size: 13px; color: var(--muted) }` */
#evoScLegend { font-size: 12px; color: $muted; }
/* `.powered-*`（`.es-foot { font-size: 12px; color: var(--muted) }`）*/
/* ⭐ `.pw-badge`（`style_esports.css:214-215`）。网页那两个值是**混出来的**：
   `border: color-mix(in srgb, var(--pw-mint) 30%, var(--border))` /
   `background: color-mix(in srgb, var(--pw-mint) 6%, var(--card))`。
   QSS 没有 `color-mix()` → `colors()` 那两个键（`pw_badge_bg` / `pw_badge_border`）在这儿混好发下来。
   ⚠ 抓图证据：第 124 轮那张图上报的是 QSS 那条 `#262C38` 纯边、底没有薄荷调 —— 图上直接证明
   那两个混色还没进。圆角 999 在 QSS 里会被夹到高度一半（40 px 高 → 20），跟网页一样是药丸 */
#evoPoweredBadge { background: $pw_badge_bg; border: 1px solid $pw_badge_border;
                   border-radius: 999px; font-size: 11px; color: $text; }
#evoPoweredName { font-size: 13px; font-weight: 500; color: $text; }
#evoPoweredAuthor { font-size: 12px; color: $muted; }
#evoPoweredSep { font-size: 12px; color: $muted; }
#evoPoweredLeaf { font-size: 12px; color: $thanks; }
#evoPoweredGo { font-size: 12px; color: $info_text; }
/* `.es-live-tag { color: var(--bad); font-size: 12px; font-weight: 600 }` */
#evoLiveDot { background: $bad; color: $bg; font-size: 11px; border-radius: 4px; }

/* ---------- 设置页 + 对话框那一族（16 + 4 个，`style_settings.css`）---------- */
/* `.setting-name { display: block; font-weight: 500 }` */
#evoSettingsSection { font-size: 13px; }
#evoSettingName, #evoLoFieldName { font-weight: 500; color: $text; }
/* `.setting-desc { color: var(--muted); font-size: 13px }` */
#evoSettingDesc { font-size: 13px; color: $muted; }
#evoSettingStatus { font-size: 12px; color: $muted; }
/* `.settings-card h2, .about-card h2 { font-size: 16px; font-weight: 600 }` */
#evoSettings, #evoStack { background: $bg; }
#evoSwitch { font-size: 13px; }
/* `.credit h3 { font-size: 14px }` / `.credit-head small { 12px muted }` / `.credit-dev-name { 16/600 }` */
#evoCreditsCard, #evoCreditRow { font-size: 13px; }
#evoCreditName { font-size: 14px; font-weight: 600; color: $text; }
#evoCreditRank { font-size: 12px; color: $muted; }
#evoCreditCount { font-size: 13px; color: $muted; }
#evoCreditMore { font-size: 12px; color: $muted; }
#evoThanks { font-size: 13px; color: $thanks; }                              /* `.thanks-list` */
/* `.dialog h2 { font-size: 17px; font-weight: 600 }` / `.dialog-desc { muted }` */
#evoDialogKicker { font-size: 12px; color: $muted; }
#evoDialogQR { font-size: 13px; color: $muted; }
#evoDialogPartner { font-size: 13px; color: $muted; }
#evoLogsNote, #evoLogsStep { font-size: 12px; color: $muted; }
/* `.ask-card h2 { font-size: 16px; font-weight: 600 }` */
#evoAskDialog { background: $bg; }
#evoAskName { font-size: 16px; font-weight: 600; color: $text; }
#evoAskPrimary { font-size: 13px; }
#evoAskMovePercent { font-size: 12px; color: $muted; }
/* `.tag-platform` / `.tag-review`（`style_base.css`）*/
#evoTagPlatform { border: 1px solid $info_border; border-radius: 999px; background: $info_bg;
                  color: $info_text; font-size: 11px; font-weight: 500; }
#evoTagReview { border: 1px solid $warn_pill_border; border-radius: 999px; background: $warn_pill_bg;
                color: $warn_text; font-size: 11px; }

/* ---------- 账户页剩下那 13 个（`style_account.css`）---------- */
#evoStatsBody { background: $bg; }
#evoScroll { background: transparent; }
#evoBtnText { font-size: 13px; }
#evoAcctDeleteDialog { background: $bg; }
#evoAcctDisplay { font-size: 14px; font-weight: 600; color: $text; }
#evoAcctEmail, #evoNewEmail { font-size: 13px; color: $muted; }
/* `.acct-code { font-size: 20px; font-weight: 600; letter-spacing: 8px }` */
#evoNewCode { font-size: 20px; font-weight: 600; letter-spacing: 6px; color: $text; }

/* ---------- 通知中心（12 + 12 个，`style_base.css` `.nc-*` / `.cal-*`）---------- */
/* `.nc-empty-title { color: var(--text); font-size: 15px; font-weight: 600 }` */
#evoNcEmptyTitle, #evoNcTitle { font-size: 15px; font-weight: 600; color: $text; }
#evoNcBadge { background: $accent; color: #FFFFFF; font-size: 11px; border-radius: 9px; }
/* `.nc-date { color: var(--muted); font-size: 12px }` */
#evoNcDate { font-size: 12px; color: $muted; }
#evoNcKeep { font-size: 13px; color: $muted; }
/* `.nc-link { color: var(--info-text); font-size: 14px }` */
#evoNcLink { font-size: 13px; color: $info_text; }
#evoNcList { background: transparent; }
/* `.nc-new { background: var(--p3-bg); color: var(--p3-fg); font-size: 12px; font-weight: 600 }` */
#evoNcNew { background: $p3_bg; color: $p3_fg; font-size: 11px; font-weight: 600; border-radius: 4px; }
/* `.nc-notice-tag { font-size: 13px; font-weight: 600; color: var(--info-text) }` */
#evoNcNotice, #evoNcNoticeText { font-size: 13px; }
#evoNcNoticeTag { font-size: 13px; font-weight: 600; color: $info_text; }
#evoNcOk { font-size: 13px; }
#evoNcX { font-size: 13px; color: $muted; }                                  /* `.nc-x` */
/* `.nc-ver-date { muted 13 500 }` / `.nc-group-name { 13 600 }` */
#evoNcVersionDate { font-size: 13px; font-weight: 500; color: $muted; }
#evoNcGroup { font-size: 13px; font-weight: 600; color: $text; }
#evoNoticeLog { font-size: 12px; color: $muted; }
/* `.cal-*`（校准/适配那一族，`ui_calibration.css`）*/
#evoCalNotices, #evoCalFields, #evoCalSteps { background: transparent; }
#evoCalDismiss, #evoCalCenter { font-size: 13px; }
#evoCalConfirm { font-size: 13px; }
#evoPhoneAdapter { font-size: 13px; }
#evoApexDiff { font-size: 12px; color: $muted; }
/* `.season-cd-badge` / `.season-*`（`style_seasons.css`）*/
#evoSeasonButton { font-size: 13px; }
#evoSeasonImportBlock { font-size: 13px; color: $muted; }
#evoSeasonReview { font-size: 12px; color: $muted; }
/* 数据页那两个小图（`.chart-*`）*/
#evoRadarCanvas { background: transparent; }

/* ---------- 消息中心（11 个，`style_messages.css` `.msg-*`）---------- */
#evoMsgHead { font-size: 15px; font-weight: 600; color: $text; }             /* `.msg-title` */
#evoMsgHeadTitle { font-size: 15px; font-weight: 600; color: $text; }
#evoMsgIcon { background: $side_on_bg; color: $muted; border-radius: 8px; }   /* `.msg-icon` */
#evoMsgTab { font-size: 13px; color: $muted; }                               /* `.msg-tabs a` */
#evoMsgGo { font-size: 13px; color: $info_text; }
#evoMsgEmptyTitle { font-size: 15px; font-weight: 600; color: $text; }        /* `.msg-empty-title` */
#evoMsgClearTitle { font-size: 16px; font-weight: 600; color: $text; }
#evoMsgClearDesc, #evoMsgClearOpen { font-size: 13px; color: $muted; }
#evoMsgClearCancel, #evoMsgClearOk { font-size: 13px; }

/* ---------- 总览页（11 个，`style_overview*.css`）---------- */
#evoBadge { border: 1px solid $border; border-radius: 4px; font-weight: 700; }   /* `.badge` */
#evoCdFill { background: $accent; border-radius: 999px; }
/* `.maps-ask-text { color: var(--muted); line-height: 1.7 }` */
#evoMapsAskText { font-size: 13px; color: $muted; }
#evoOverviewBody { background: $bg; }
/* `.podium-rate .num { font-size: 20px; font-weight: 600 }` */
#evoPredatorValue { font-size: 18px; font-weight: 700; color: $text; }
#evoRecentRp { font-size: 13px; color: $muted; }                              /* `.recent-sub` */
/* `.sched-same-v b { font-size: 17px; font-weight: 600 }` */
#evoSchedSameV { font-size: 14px; font-weight: 600; color: $text; }
#evoPromoImg { background: $inset; border-radius: 8px 8px 0 0; }
#evoShareName { font-size: 13px; font-weight: 500; }
/* `.empty-card { padding: 40px; text-align: center; color: var(--muted) }` */
#evoEmptyCard { font-size: 13px; color: $muted; }
#evoRadarTable { background: transparent; }

/* ---------- 电竞页（11 个，`style_esports.css` `.es-*`）---------- */
#evoEsports, #evoEsScroll { background: $bg; }
/* `.es-section > h2 { font-size: 16px; font-weight: 600 }` */
#evoEsSection { font-size: 16px; font-weight: 600; color: $text; }
#evoEsSubTitle { font-size: 13px; color: $muted; }                            /* `.es-card-sub` */
/* `.es-tag { border: 1px solid var(--border); border-radius: 4px; font-size: 12px; color: muted }` */
#evoEsTag { border: 1px solid $border; border-radius: 4px; font-size: 11px; color: $muted; }
#evoEsChip { border: 1px solid $border; border-radius: 4px; font-size: 12px; color: $muted; }
/* `.es-admin { border: 1px solid var(--border); border-radius: 999px; font-size: 12px; muted }` */
#evoEsAdmin { border: 1px solid $border; border-radius: 999px; font-size: 11px; color: $muted; }
/* `.es-none { padding: 20px 24px; color: var(--muted); border: dashed }` */
#evoEsNone { font-size: 13px; color: $muted; }
#evoEsKind { font-size: 12px; color: $muted; }
#evoEsFavEvents { font-size: 13px; color: $muted; }
#evoFollowDialog { background: $bg; }

/* ---------- 数据页小图 + 图例（15 + 9 个，`style_stats.css` `.chart-*` / `.legend-*`）---------- */
/* `.card-head h2 { font-size: 16px; font-weight: 600 }` */
#evoCardHeadTitle { font-size: 15px; font-weight: 600; color: $text; }
#evoCardHeadExtra { font-size: 12px; color: $muted; }
/* `.chart-empty { color: var(--muted); font-size: 13px; border: 1px dashed var(--dashed) }` */
/* `.chart-box`（style_stats.css:203）高 140、relative，壳里只当容器 */
#evoChartBox { background: transparent; }
/* `.chart-box`（style_stats.css:204）画布那一层透明 */
#evoChartCanvas { background: transparent; }
#evoChartEmpty { font-size: 13px; color: $muted; }
/* `.chart-foot { color: var(--muted); font-size: 12px }` */
#evoKdMode, #evoKdNote { font-size: 12px; color: $muted; }
#evoSpreadBar { background: $p3_bg; border-radius: 999px; }
/* `.stat-label` / `.stat-sub`（`.packs-stats dt { muted 13 }` 那一档）*/
#evoStatLabel { font-size: 12px; color: $muted; }
#evoStatSub { font-size: 12px; color: $muted; }
#evoStatsSmall { background: transparent; }
/* `.legend-name { font-weight: 600 }` / `.legend-key { muted 12 }` */
/* `.legend-key`（style_overview.css:86）那一项 gap 6 + 12px */
#evoLegendChip { border: 1px solid $border; border-radius: 4px; font-size: 12px; }
/* `.legend-key`（style_overview.css:87）10×10 圆角 2 那个小方块（点阵那一档取 8×8） */
#evoLegendDot { border-radius: 4px; min-width: 8px; max-width: 8px; min-height: 8px; max-height: 8px; }
#evoLegendText { font-size: 12px; font-weight: 600; color: $text; }
#evoLegendKeyLabel { font-size: 12px; color: $muted; }
#evoLegendPush { font-size: 12px; color: $muted; }
#evoLegendAvatar { font-size: 11px; font-weight: 600; color: $text; }
#evoCombosStack, #evoLegendsStack, #evoMatesStack { background: transparent; }
/* 表头那一格（`.sc-table thead th { font-size: 12px; font-weight: 500; color: muted }`）*/
#evoTHeadCell, #evoTHeadText { font-size: 12px; font-weight: 500; color: $muted; }
/* `.review-strong`（`.sched-same-v b { 600 }` 那一档）*/
#evoReviewStrong { font-weight: 600; color: $text; }
#evoShareText { font-size: 12px; color: $muted; }
/* `.warning-icon` 那一颗（`.es-live-tag` 的 warn 那一档）*/
#evoWarningIcon { color: $warn_text; font-size: 13px; }

/* ---------- 反馈页（9 个，`style_feedback.css` `.fb-*`）---------- */
#evoFeedback, #evoFbScroll { background: $bg; }
#evoFbBody { background: $bg; }
#evoFbTags { font-size: 12px; }
/* `.fb-chip { border: 1px solid var(--border); border-radius: 999px; color: var(--muted) }` */
#evoChip { border: 1px solid $border; border-radius: 999px; color: $muted; font-size: 12px; }
/* `.fb-kind-bug { color: var(--bad); border-color: var(--danger-border) }` */
#evoDanger { font-size: 13px; color: $bad; }
#evoFbErr { font-size: 12px; color: $bad; }
#evoFbConfirm { font-size: 13px; }
/* `.fb-search { border: 1px solid var(--input-border); background: var(--select-bg) }` */
#evoInput { background: $select_bg; border: 1px solid $input_border; border-radius: 4px; padding: 4px 8px; }

/* ---------- 录像页剩下 9 个（`style_recordings.css` `.rec-*`）---------- */
/* `.rec-bounds input[type="number"]`（`.rec-bounds-wide` 那一档）*/
#evoRecRange, #evoRecRangeLabel { font-size: 13px; }
#evoRecRangeSpin { background: $select_bg; border: 1px solid $input_border; border-radius: 4px; }
#evoRecRangeWord { font-size: 13px; color: $muted; }
/* `.rec-bulk-count { color: var(--muted); font-size: 13px }` */
#evoRecLimitText { font-size: 13px; color: $muted; }
#evoRecPrimary { font-size: 13px; }
/* `.tag-review` 那一档（「不是你的账号」那个提示）*/
#evoRecUnownedAccount, #evoRecUnownedText { font-size: 12px; color: $warn_text; }
/* 删除确认对话框那一层。⚠ 第 123 轮 `--csscards` 把它跟上面那条「不是你的账号」的提示
   认成了同一条依据（两条挨着、中间没空行），单开一行说清楚：这条只管对话框底色。
   ⚠ 这段注释里**别写反引号包着的 class 名** —— `--csscards` 抽依据就是抽反引号里的
   `.名字`，写一个进去就又被当成依据了（第一版就栽在这儿）*/
#evoRecDelDialog { background: $bg; }
#evoRecWatchTitle { font-size: 16px; font-weight: 600; color: $text; }
#evoRecKfs { font-size: 12px; color: $muted; }

/* ---------- 赛季页（9 个，`style_seasons.css`）---------- */
#evoSeasonCards, #evoSeasonGrid, #evoSeasonIssues { background: transparent; }
/* `.season-cd-meta { muted 12 }` */
#evoSeasonIssue { font-size: 12px; color: $muted; }
#evoSeasonPending { font-size: 12px; color: $warn_text; }
#evoSeasonPlayers { font-size: 13px; color: $muted; }
/* `.season-cd-value { font-size: 20px; font-weight: 700 }` */
#evoSeasonRate { font-size: 14px; font-weight: 600; color: $text; }
#evoSeasonSeg { font-size: 12px; }
#evoSeasonHelp { font-size: 12px; color: $muted; }

/* ---------- 收支那一族（8 个，`style_account.css` `.finance-*`）---------- */
/* `.finance-card h3 { font-size: 14px }` */
#evoFinanceWater { background: transparent; }
#evoFinanceLabel { font-size: 13px; color: $muted; }                          /* `.finance-label` */
#evoFinanceAmount { font-size: 20px; color: $text; }                          /* `.finance-amount` */
#evoFinanceDate { font-size: 12px; color: $muted; }                           /* `.finance-date` */
#evoFinanceHint { font-size: 12px; color: $muted; }                           /* `.finance-hint` */
#evoFinanceOpen { background: $inset; border: 1px solid $border; border-radius: 6px; }
#evoFinanceLoad, #evoFinanceClose { font-size: 13px; }

/* ---------- 开箱页 + 壳子 + 校准 + 零散 ---------- */
/* `.packs-*`（`style_packs.css`）*/
#evoPackTable { font-size: 13px; }
#evoPackText { font-size: 13px; color: $muted; }
#evoPackShotDialog, #evoDialog, #evoConfirm { background: $bg; }
/* `.dialog-body img` 那一档：圆角跟 `.dialog` 那个 8 一致（agent-2 交账）*/
#evoPackShotImage { background: $inset; border-radius: 8px; }
/* `.icon-btn { width: 36px; height: 36px; border: 1px solid var(--border); border-radius: 4px;
   background: var(--card); color: var(--muted) }` */
#evoIconBtn { border: 1px solid $border; border-radius: 4px; background: $card; color: $muted; }
#evoLine { background: $row_border; }
/* 壳子那 7 个（`style_base.css` 侧边栏 + `.dialog`）*/
#evoPages, #evoAccountDialog, #evoNoticesTop { background: $bg; }
#evoAccountName { font-size: 14px; font-weight: 600; color: $text; }
#evoAccountMail { font-size: 13px; color: $muted; }                           /* `.acct-menu-mail` */
#evoBrandFace { font-size: 13px; font-weight: 600; color: $text; }
/* 游戏设置方案（`ui_calibration.css` / `style_tools.css`）*/
#evoPageTitle { font-size: 16px; font-weight: 600; color: $text; }             /* `.es-section > h2` */
/* `.combo`（style_stats.css:10）inline-flex + gap 4 列 18 那一格 */
#evoCombo { background: $select_bg; border: 1px solid $input_border; border-radius: 4px; }
#evoLoNum, #evoLoRow { font-size: 13px; }
#evoLoText, #evoLoOut { font-size: 12px; color: $muted; }
#evoToolIcon, #evoToolGo { font-size: 14px; color: $muted; }
#evoToolsApexSettings, #evoToolsCalibration { font-size: 13px; }
/* 剪辑那五颗按钮（`.rec-edit-tools .btn`）*/
#evoEditAdd, #evoEditSuggest, #evoEditClear, #evoEditPreview, #evoEditExport { font-size: 13px; }
/* 零散 */
#evoSideAcct, #evoSideAcctSub { font-size: 12px; color: $muted; }
#evoLoCopyText { font-size: 12px; color: $muted; }
#evoLoPresetGo { font-size: 13px; }
#evoDetail { background: $bg; }
/* ⚠ `#evoEsStRefresh` 第 122 轮从这一族里挪走了：壳里 `qt_esports.py:1155` 挂的是
   **QPushButton**（不是 `.es-st-more > summary` 那个 QLabel），按名字 + 伪状态写更准 ——
   挪到文件末尾「第 122 轮收账」那一节，跟 agent-4 报来的一起 */
#evoExport { font-size: 13px; }
#evoLocked { background: $card; border: 1px solid $border; border-radius: 8px; }
#evoWatchLogin { font-size: 13px; font-weight: 600; }
#evoWatchQualityMenu { font-size: 13px; }
#evoStatOpen { font-size: 13px; }
#evoStatsModes { font-size: 13px; color: $muted; }
#evoSub { font-size: 12px; color: $muted; }

/* ---------- 第 122 轮收账：别人报来的 ---------- */
/* agent-4（`cd660f79`）：主播那一族的刷新按钮。壳里 `qt_esports.py:1155` 是 QPushButton，
   照 `style_esports.css` 的 `.es-st-more > summary`（13px muted）+ 它那个下划线 hover。
   ⚠ 上面「零散」那一节里原来有一条 `#evoEsStRefresh { font-size: 12px; color: $muted }`，
   两条撞 —— 按 `qt_qss` 表 3 那个口径「后写的赢」，**留这条**（带伪状态、类型也对），
   上面那条删了。`.es-st-more > summary` 那条依据以后真派上用场，再单写一条 */
QPushButton#evoEsStRefresh {
  color: $accent;
  font-size: 12px;
  background: transparent;
  border: none;
  padding: 2px 4px;
}
QPushButton#evoEsStRefresh:hover { text-decoration: underline; }

/* ⭐ 第 131 轮：主播那一行 `:159` 那组的另外两颗（`qt_esports.py:1259` 「只看开播」
   开关 + `:1267` 「开播置顶」），都挂名 `evoEsStTool`。依据 `style_esports.css:91-96`
   的 `.es-st-tool`：高 28、内边距 0 10、1px $border 边、圆角 6、$card 底、$muted 字、
   12px；hover $text 字 + $dashed 边（:93）；`[aria-pressed="true"]` 那一档（:94）=
   QSS 的 `:checked`（`st_only` 是 `setCheckable` 那颗开关）→ $text 字和边 + $nav_on_bg
   底 + 加粗 600。网页 `:disabled { opacity: .5 }`（:96）QSS 没有 opacity 那一说，
   按 `:206` `QPushButton:disabled` 那个惯例用 $muted 字顶 */
QPushButton#evoEsStTool {
  min-height: 28px;
  padding: 0 10px;
  border: 1px solid $border;
  border-radius: 6px;
  background: $card;
  color: $muted;
  font-size: 12px;
}
QPushButton#evoEsStTool:hover { color: $text; border-color: $dashed; }
QPushButton#evoEsStTool:checked { color: $text; border-color: $text; background: $nav_on_bg; font-weight: 600; }
QPushButton#evoEsStTool:disabled { color: $muted; }

/* ---------- 第 132 轮：自选多视角（上游 #303；主播卡圆点 + 选择栏 + 看直播页那几片）---------- */

/* `.es-st-pick` + `.es-st-pick-dot`（`style_esports.css:105-111`）：网页是 26×26 透明按钮
   里面套一颗 18×18 的圆点（1.5px $dashed 边、$card 底）；壳里按钮自己就是那颗点——
   26 的按钮、18 的点、边和底画在按钮上。「✓」常态 $card 色藏在自己底上，
   勾上那一档（`:111` aria-pressed = `:checked`）$accent 底 + 白勾（那个 11px 的 SVG
   对勾，壳里用字形顶）。hover 边换 $text（`:110`） */
QPushButton#evoEsStPick { min-width: 26px; min-height: 26px; max-width: 26px; max-height: 26px; padding: 0; border-radius: 13px; border: 1px solid $dashed; background: $card; color: $card; font-size: 12px; font-weight: 700; }
QPushButton#evoEsStPick:hover { border-color: $text; }
QPushButton#evoEsStPick:checked { border-color: $accent; background: $accent; color: #FFFFFF; }

/* `.es-pick-bar`（:112-113）：网页 sticky bottom + 1px $border 边 + 那圈投影 + $card 底
   （继承 `.card`）。sticky 是网页滚动的说法，壳里跟网格后面。投影 CSS 那边是 box-shadow，
   QSS 不认这个属性（写了每次上色打一行 Unknown property box-shadow）→ 第 143 轮删，
   1px 边和 $card 底留着，肉眼丢的就是那圈影 */
QFrame#evoEsPickBar { padding: 10px 14px; border: 1px solid $border; border-radius: 8px; background: $card; }

/* `.es-pick-info`（:115-117）：14px $muted；`.num` 那一截 $text —— 壳里一格 label
   写全句（「已选 N / 9 位」），分色那一档 QSS 分不了，取 14px $text 那一半（数在句尾） */
QLabel#evoEsPickInfo { font-size: 14px; color: $text; }

/* `.es-pick-hint`（:118）：12px、`--warn-text` 那一档（满了那句「最多选择 9 位主播」，3 秒收回）。
   ⚠ 注释里指认变量要写 CSS 那种 `--` 连字符、别写「美元符 + 名字」那种占位：`stylesheet()`
   只展开真占位，注释里的没人认；而且 `test_qt_shell` 三道闸（「展开干净」「切浅色换了
   样式表」「占位全展开了」）都是裸查一个美元符字符，注释里连「没有 X 占位」这句里的
   那个字都不行 —— 第 133 轮量的 */
QLabel#evoEsPickHint { font-size: 12px; color: $warn_text; }

/* `.watch-btn` + `.es-pick-go`（:23-24 + :120）：38 高那档压到 32、内边距 0 14、13px；
   底是 `.watch-btn` 的 `--p1-bg` / `--p1-fg` 加粗 600（`:120` 只改高、边距、字号）。
   ⚠ 注释里别写占位那种写法（同上一条：注释里的美元符没人展开，闸会红） */
QPushButton#evoEsPickGo { min-height: 32px; padding: 0 14px; border: 0; border-radius: 6px; background: $p1_bg; color: $p1_fg; font-size: 13px; font-weight: 600; }
QPushButton#evoEsPickGo:hover { background: $p1_bg; color: $p1_fg; }
QPushButton#evoEsPickGo:disabled { background: $p1_bg; color: $p1_fg; }

/* `.watch-custom-hint`（`style_watch.css:352`）：名单顶上那句「右键可移出」 */
QLabel#evoWatchCustomHint { font-size: 12px; color: $muted; }

/* `.watch-custom-empty`（:359-361）：竖排居中一片 + `.watch-custom-back` 那颗
   （`.btn` 那一族，:361 只把下划线去掉）。网页的 gap 10 / padding 24 12 在布局里 */
QWidget#evoWatchCustomEmpty { background: transparent; border: none; }
QLabel#evoWatchCustomEmptyText { font-size: 13px; color: $muted; }
QPushButton#evoWatchCustomBack { min-height: 28px; padding: 2px 12px; border: 1px solid $border; border-radius: 6px; background: $card; color: $text; font-size: 12px; }
QPushButton#evoWatchCustomBack:hover { color: $text; border-color: $dashed; }

/* ⚠ 第 123 轮 `QSS_CEILING` 降 0 当天量出来的两个（正是那一档该拦的）：
   agent-4 把主播那一行的「平台」挪到 `evoEsPlat`（`qt_esports.py:657`，
   `.es-st-plat { flex: none }` 那一格），agent-3 给地图表套了 `TableScroll`
   （`qt_stats.py:825`）—— 两个都新挂了名字没写规则 */
/* `.es-st-plat`：主播那一行右边那一格平台名，跟 `.es-st-more` 那一档同一个字号 */
#evoEsPlat { font-size: 12px; color: $muted; }
/* ⚠ 第 123 轮当天又冒出来的三个（agent-4 把「Apex 开着」那条横幅挂上名字，
   `qt_esports_watch.py:585` / `:590` / `:597`）。依据 `style_watch.css:45-46`
   `.watch-apex { padding: 8px 8px 8px 14px; border-radius: 8px; font-size: 13px;
   border: 1px solid var(--warn-border); background: var(--warn-bg); color: var(--warn-text) }`
   —— 一条**黄底黄边**的提示条，跟 `.banner-warn` 那一档同一个色 */
#evoWatchApex {
  background: $warn_bg;
  border: 1px solid $warn_border;
  border-radius: 8px;
  font-size: 13px;
  color: $warn_text;
}
#evoWatchApexText { font-size: 13px; color: $warn_text; }

/* ⚠ 第 144 轮：`_settings_recording.html:430` 那个 `#rec-sidecar-warning`
   （`banner-warn rec-limit-note` 那一档：黄底黄边提示条）。壳里挂保存位置那一行
   按钮下面（`qt_rec_settings.py` `_folder_block`），跟 `.banner-warn` 同一个色 */
#evoRecSidecar {
  background: $warn_bg;
  border: 1px solid $warn_border;
  border-radius: 8px;
  font-size: 12px;
  color: $warn_text;
  padding: 6px 10px;
}

/* ⚠ 第 145 轮：圣诞装扮（`style_overview.css:118-133` / `style_base.css:203-227`）。
   窗口期 12-23..28 才建这些控件，QSS 常驻不碍事（没控件时规则空转） */
#evoChristmasGreeting { background: transparent; border: 0; }
#evoChristmasTitle {
  font-size: 30px;
  font-weight: 600;
  color: $christmas_text;
}
#evoChristmasScene { background: transparent; border: 0; }
#evoChristmasLights { background: transparent; border: 0; }
#evoChristmasHolly, #evoChristmasSpark { background: transparent; border: 0; }
#evoChristmasHat { background: transparent; border: 0; }
#evoSnowBackground { background: transparent; border: 0; }
/* `.watch-apex .btn { padding: 6px 14px; font-size: 13px }` 那一档的关闭件 */
#evoWatchApexClose { font-size: 13px; }
/* agent-3（`qt_stats_tables.py:1071`）：常一起打那一格从 QLabel 换成竖排 QWidget
   （`.mate-name` 里 `.name` + `.sub` 两行）—— 外层那个 QWidget 挂上名字，
   照 `.mate-name .name { font-weight: 500 }` 那一档，两行各自继承 */
#evoMateNameCell { font-size: 13px; }
#evoMateNameCell QLabel { font-size: 13px; color: inherit; }
/* ⚠ 同一格第二行 `.stats-sub`（`qt_stats_tables.py:1066`，`上次一起：…` 那句）。
   它吃 `QFrame[muted="true"]` 那条属性规则（`--all-shells` 那一档算「属性兜底」）——
   但 `QSS_CEILING = 0` 连属性兜底也拦，所以补一条按名字的 */
/* `.stats-sub { color: var(--muted); font-size: 12px; font-weight: 400 }`（`style_stats.css`）*/
#evoMateSub { font-size: 12px; }
/* agent-1（`qt_detail.py:230`）：「分享这局」那颗（模板 `share_button('分享这局')`，
   `.mate-foot` 那一排靠右）。照 `.btn` 那一档 + `.mate-foot` 靠右那一格 */
#evoDetailShare { font-size: 13px; padding: 4px 12px; }
/* ⭐ `qt_everyone.py:883`（第 124 轮，壳里那行注释直接点了名）。依据
   `style_stats.css` `.beat-tile { padding: 16px 18px; border: 1px solid var(--row-border);
   border-radius: 6px; background: var(--inset); min-width: 0 }`
   —— ⚠ **内边距壳里已经用 `contentsMargins(18,16,18,16)` 补上去了**（壳里补的比 QSS 准），
   这一条只管那一圈边 / 圆角 / 底色。底色是 `$inset`（浅色 `#F6F6F3`，跟页面同色）*/
QWidget#evoBeatTile {
  background: $inset;
  border: 1px solid $row_border;
  border-radius: 6px;
}
/* ⚠ 第 124 轮启动项那两个（`qt_launch.py:1177` / `:1734`，壳里那两行注释都写了第几轮）。
   依据 `style_tools.css` `.lo-mine-title { margin: 0; font-size: 15px; font-weight: 600 }`
   —— 两个都是「一整段说明的标题」那一档（`.lo-mine` 那个竖排里 15 px 粗体）*/
#evoLoTipsMine { font-size: 15px; font-weight: 600; }
#evoLoMineTitle { font-size: 15px; font-weight: 600; }

/* ⭐ 第 124 轮 `double_styles()` 那 13 处的三处「壳里删了、QSS 补上」——
   agent-2 删 `qt_recordings_watch.py:399` `EventRow.apply_theme()` 那句、
   agent-3 删 `qt_ask.py:792` / `:999` 那两句（壳里内联 + QSS 各写一遍，铁律 28）。
   删完抓图核过 `styleSheet() == ''`、107×36 没走形 —— **但 QSS 这边没补 → 三样全没** */

/* `.rec-event` 那个**药丸**（`style_recordings.css:185`：`min-height: 36px; padding: 6px 12px;
   border: 1px solid var(--border); border-radius: 999px`）。
   ⚠ 圆角写 18 = 36/2：Qt 会把半径夹到高度的一半，药丸就是药丸（写 999 在 QSS 里不保证）*/
QFrame#evoRecEventRow { background: $card; border: 1px solid $border; border-radius: 18px; }

/* `qt_ask.py:792` 删的那两句（壳里 f-string 拼 `info_border` / `p3_bg`）。
   ⚠ `::chunk` 那条是**子控件伪状态**，跟上面那条一起才完整 —— 只写上面那条进度条是空槽 */
QProgressBar#evoAskMoveBar { background: $info_border; border: 0; border-radius: 3px; }
QProgressBar#evoAskMoveBar::chunk { background: $p3_bg; border-radius: 3px; }

/* `qt_ask.py:999` 删的那句（选项那一格）。网页那边 `.ask-choice` 在 `style_ask.css` 那一本
   里查不到（`--csscards` 报「依据不在 CSS 里」那一档），依据是壳里那句内联原样搬过来 */
QFrame#evoAskChoice { background: $card; border: 1px solid $input_border; border-radius: 6px; }
/* ⚠ `qt_esports.py:1085`（第 124 轮 agent-4 那页 `:44` 那个 `<span class="grow">`，
   「这次没连上，下面是…读到的赛程」那句，只有 `stale` 才露）。
   依据 `.banner-info` 那一族（`--info-bg` 底、`--info-text` 字）+ `.grow { flex: 1 }`
   —— 壳里那一格就是横幅正文那一档 */
#evoBannerText { font-size: 13px; color: $info_text; background: transparent; }
/* agent-4（`qt_esports_watch.py:882`）：筛选那一排两颗可切换的按钮。
   依据 `style_watch.css` `.watch-seg { padding: 3px; border: 1px solid var(--border);
   border-radius: 8px; background: var(--bg) }` + `.watch-seg button { height: 30px;
   border: 0; border-radius: 6px; background: transparent; color: var(--muted); font-size: 13px }`
   + `:hover { color: var(--text) }` —— 壳里那两颗就是 `.watch-seg button` 那一档 */
#evoWatchFilter {
  height: 30px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: $muted;
  font-size: 13px;
}
#evoWatchFilter:hover { color: $text; }
/* 选中那一颗：壳里是 `setCheckable(True)` + `aria-pressed` → `:checked` 那一档
   （网页那边是 `class="on"`，跟 `#evoRecEditToggle:checked` 一个道理）*/
#evoWatchFilter:checked { background: $nav_on_bg; color: $text; }
/* `.watch-more`（`style_watch.css:316-319`）：主舞台「没开播的 N 路」那一颗（第 135 轮）——
   透明底、12px `--muted`、36 高、左对齐；hover 那档 CSS 是 `color-mix(text 6%)` 加一层
   底 + 文字提亮，壳里 hover 用 `--nav-on-bg` 那一层 + `$text` */
QPushButton#evoWatchMore {
  height: 36px;
  padding: 0 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: $muted;
  font-size: 12px;
  text-align: left;
}
QPushButton#evoWatchMore:hover { background: $nav_on_bg; color: $text; }
QPushButton#evoWatchMore:checked { color: $text; }
/* `.watch-team-live`（`style_watch.css:311-312`）：summary 队名那枚「N 路在播 / 没在播」
   徽标（第 136 轮）。底色 `--muted`、有人那档 `--bad` 两档由 `apply_theme` 直接上
   （一格 label QSS 分不了两色，同 `evoEsPickInfo` 那个口径）——这条是按名字的地基 */
QLabel#evoWatchTeamLive { font-size: 12px; color: $muted; }
/* ⚠ 弹幕墙那一排的「全屏」件（`qt_esports_watch.py:627`）：模板那边只有
   `.watch-wall-row { justify-content: flex-end }`（`.btn` 那一档），照 `.btn` 写 */
#evoWatchWall { font-size: 13px; }
/* `TableScroll` 那一层：照 `#evoTableScroll`（`:1130`）—— 滚动区自己透明、底色是卡片给的 */
/* ⚠ `#evoMapScroll` 那两条第 123 轮当天写了又删：agent-3 把 `qt_stats.py:824` 改成
   「objectName 用 `TableScroll` 自带那个 `evoTableScroll`，不要另起 `evoMapScroll`」——
   `#evoTableScroll`（`:1130`）本来就有，壳里没人挂 `evoMapScroll` 了，表 3 立刻报一个真死 */
/* ⚠ `svg.es-st-chev` 那个 14×14 小箭头（path `M9 6l6 6-6 6`）**留壳里画**（第 122 轮我拍的）：
   QSS 只能定 background / border / width / height，画不了 path —— 网页那边是内联 svg，
   壳里是 QPainter 画的折线，两边本来就该各画各的 */

/* agent-2（第 122 轮 ④）：`qt_recordings_watch.py:620` / `:624` 拆出来的三颗独立 QLabel。
   `.rec-tag { padding: 2px 8px; border-radius: 999px; font-size: 12px;
   background: var(--warn-pill-bg); border: 1px solid var(--warn-pill-border); color: var(--warn-text) }`
   —— 「未完成」「黑屏」那两个牌就是它 */
#evoRecTag {
  padding: 2px 8px;
  border: 1px solid $warn_pill_border;
  border-radius: 999px;
  background: $warn_pill_bg;
  color: $warn_text;
  font-size: 12px;
  font-weight: 400;
}
/* 标题右边那一格剪辑名：壳里是独立 QLabel（原来拼在标题串里），照 `.recent-sub` 那一档 */
/* `.rec-watch-clip { font-weight: 500 }`（agent-2：`style_recordings.css:194`）*/
#evoRecWatchClip { font-size: 12px; color: $muted; font-weight: 500; }
/* `.rec-edit-toggle.active { border-color: var(--p3-bg); box-shadow: 0 0 0 1px var(--p3-bg) }`
   —— 壳里那颗是 `setCheckable(True)` 的 QPushButton（`qt_recordings_watch.py:681`），
   所以「active」在 QSS 里写 `:checked`（`setChecked(True)` 那一档），不是属性选择器 */
QPushButton#evoRecEditToggle:checked {
  border-color: $p3_bg;
}

/* ---------- 第 131 轮收账：qt_qss 表 1 那批欠账（挂名没写规则）----------
   第 129/130 轮挂上的名字一个都没配规则：合并那一块（`qt_clips.py:801-877`，
   模板 `_recordings_watch_clips.html:10,:46-60`）、chip（`_recordings_watch_merge.html:68-78`）、
   KD 行（`qt_stats_small.py:996`）、开始迁移（`qt_rec_settings.py:1292`）。
   依据：`style_recordings.css:283-302,:431-440` · `style_settings.css:235` ·
   `style_base.css:717` · `style_stats.css:187` */

/* `.rec-merge-toggle`（:283）：底色是 `.btn` 那一档（壳里吃通用 QPushButton），
   `.active` = `:checked`（`setCheckable` 那颗），跟上面 `#evoRecEditToggle` 同一个写法 */
QPushButton#evoRecMergeToggle:checked {
  border-color: $p3_bg;
}

/* `.rec-merge-bar`（:292-293）：1px $border 边、圆角 8、$inset 底。
   padding 12px 14px 壳里写成布局的 setContentsMargins(10,8,10,8)，不叠第二份 */
QFrame#evoRecMergeBar { border: 1px solid $border; border-radius: 8px; background: $inset; }

/* `.note rec-merge-summary`（模板 :48 + style_base.css:717 `.note`） */
QLabel#evoRecMergeSummary { color: $muted; font-size: 12px; }

/* `.rec-merge-order`（:297）：全是排版（flex wrap gap 8），没有视觉——
   这条为「按名字有规则」那个口径在，gap 是布局的 setSpacing(6) */
QFrame#evoRecMergeOrder { background: transparent; border: none; }

/* `.update-error`（style_settings.css:235 `$bad`）+ `.rec-merge-error`（:302 13px） */
QLabel#evoRecMergeError { color: $bad; font-size: 13px; }

/* `.note`（模板 :53 + style_base.css:717） */
QLabel#evoRecMergeNote { color: $muted; font-size: 12px; }

/* `.btn .btn-primary`（模板 :57，跟 `#evoPrimary`（:207）同一族） */
QPushButton#evoRecMergeSubmit { background: $accent; border: 0; color: #FFFFFF; font-weight: 500; padding: 9px 20px; }
QPushButton#evoRecMergeSubmit:hover { background: $accent; border: 0; }

/* `#rec-move-start-btn`（`_settings_recording.html:465`，`.btn .btn-primary`，同上那一族） */
QPushButton#evoRecMoveStart { background: $accent; border: 0; color: #FFFFFF; font-weight: 500; padding: 9px 20px; }
QPushButton#evoRecMoveStart:hover { background: $accent; border: 0; }

/* `.rec-merge-chip`（:298-299） */
QFrame#evoRecMergeChip { padding: 4px 6px 4px 8px; border: 1px solid $border; border-radius: 6px; background: $card; font-size: 13px; }

/* `.rec-merge-chip-name`（:300） */
QLabel#evoRecMergeChipName { font-weight: 500; }

/* `.rec-edit-no`（:431）：22×22 圆牌、p3 底 p3 字。line-height/text-align 那半由 Qt 的对角管 */
QLabel#evoRecEditNo { min-width: 22px; min-height: 22px; max-width: 22px; max-height: 22px; border-radius: 11px; background: $p3_bg; color: $p3_fg; font-size: 12px; }

/* `.rec-edit-icon`（:436-440）：36×36 透明底图标按钮。hover 那个 color-mix 8% QSS 写不了，
   取字色 $text 那一半；del 那颗的红色 hover（:440）壳里分不出来（没挂 act 属性）；
   disabled 按 :206 `QPushButton:disabled` 那个惯例（网页是 opacity .35） */
QPushButton#evoRecEditIcon { min-width: 36px; min-height: 36px; max-width: 36px; max-height: 36px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: $muted; }
QPushButton#evoRecEditIcon:hover { color: $text; }
QPushButton#evoRecEditIcon:disabled { color: $muted; background: transparent; }

/* `.stats-kd-row`（style_stats.css:187）：`grid-template-columns: repeat(var(--kd-cols), …)`
   —— QSS 没有 grid，那一排是 host 上 QHBoxLayout 的 stretch 摆的；`kd_cols` 属性（cols-2/cols-3）
   和 :189-190 两个容器查询是网页那边跟着宽度折列用的。这条为口径在，记下依据 */
QWidget#evoKdRow { background: transparent; border: none; }

/* `#evoEsLoading`（`qt_esports.py:1207`）：模板 `:41` 那个 `.es-count[role=status]`
   的格子（「正在获取赛程…」/「正在看谁在播…」，第 130 轮补的那颗）——
   `style_esports.css:21` `.es-count { font-size: 13px; color: var(--muted) }`；
   `muted` 属性只是把字色的依据记在控件身上 */
QLabel#evoEsLoading { font-size: 13px; color: $muted; }

/* ⚠ 第 506 轮（qt_qss 表 1 清账）：那 12 个「只吃通用」的名字——全是无障碍
   宿主/状态件，网页那边是 div/span 没自己的视觉规则（组宿主网页就是 role="group"
   的 div；两条 role=status 横幅走 `.banner-info` 族、wf-status 只有一条字号）。
   壳里 QWidget/QFrame/QLabel 挂名字给读屏，QSS 表 1 就判「没规则」。逐条补依据 */
/* 组宿主 × 9（问答来源/编辑模式/缩放/同队/反馈类型/反馈排序/开箱批量/数据模式
   /数据段位）：网页就是透明 div，壳里跟着透明——背景透、边框无，读屏进组念名字 */
QWidget#evoAskActionsGroup, QWidget#evoCalModeGroup, QWidget#evoCalZoomGroup,
QWidget#evoDetailMatesGroup, QWidget#evoFbKindGroup, QWidget#evoFbSortGroup,
QWidget#evoPacksReviewBulk, QWidget#evoStatsModeGroup, QWidget#evoStatsRangeGroup {
  background: transparent; border: none;
}
/* 电竞页收藏提示（`esports.html:81` `#es-fav-msg.banner-info`）：
   `.banner-info` 族（style_base.css）——`--info-bg` 底、圆角 6 */
QFrame#evoEsMsg { background: $info_bg; border: none; border-radius: 6px; }
/* 反馈页横幅（`feedback.html` `#fb-msg.banner-info`）：同一族 */
QFrame#evoFbMsg { background: $info_bg; border: none; border-radius: 6px; }
/* 剪辑波形状态（`style_recordings.css:377` `.rec-zoom-wf-status { font-size: 12px }`） */
QLabel#evoRecZoomWfStatus { font-size: 12px; background: transparent; }
"""

TEMPLATE = Template(_BASE_QSS)

#: 字体文件在哪（tools/evo.spec 也把它打进安装包）
FONT_DIRS = ("panel/static/fonts", "assets/fonts")
_number_font_path = None


def colors(theme=DEFAULT_THEME):
    """这一套主题的色值字典。认不出的名字当深色（和 splash.py 的 remember_theme 一样，不抛异常）。

    ⭐ 比调色板**多两个键**：`pw_badge_bg` / `pw_badge_border`（第 124 轮）。网页那两个是
    `color-mix(in srgb, var(--pw-mint) 6%/30%, var(--card)/var(--border))`（`style_esports.css:214-215`）
    —— Qt 的 QSS **没有 `color-mix()`**，只能在这儿按通道混好、当成普通色值发下去。
    ⚠ 混在 `colors()` 里算、不写在 `PALETTES` 那张表里：那两张表是**手写的原始调色板**，
    混出来的值每次改 `PW_MINT` 或 `card`/`border` 都得重算，写进去就是第二份要同步的账。"""
    base = PALETTES.get(theme, DARK)
    mint = PW_MINT.get(theme, PW_MINT[DEFAULT_THEME])
    out = dict(base)
    out["pw_badge_bg"] = color_mix(mint, base["card"], 6)
    out["pw_badge_border"] = color_mix(mint, base["border"], 30)
    #: ⚠ 第 145 轮：圣诞贺卡那个标题色（`style_overview.css:126` 深色 `#F9F1E3`、
    #: 浅色 `:126` `#143D33`）—— QSS 没有 CSS 变量，在这儿算好发下去
    out["christmas_text"] = "#143D33" if theme == "light" else "#F9F1E3"
    return out


def palette(theme=DEFAULT_THEME):
    """QPalette：把面板那套色搬到 Qt 的角色上（控件没写样式表的地方也看得清）。"""
    from PySide6.QtGui import QColor, QPalette

    c = colors(theme)
    p = QPalette()
    role = QPalette.ColorRole
    p.setColor(role.Window, QColor(c["bg"]))
    p.setColor(role.WindowText, QColor(c["text"]))
    p.setColor(role.Base, QColor(c["inset"]))
    p.setColor(role.AlternateBase, QColor(c["card"]))
    p.setColor(role.Text, QColor(c["text"]))
    p.setColor(role.Button, QColor(c["card"]))
    p.setColor(role.ButtonText, QColor(c["text"]))
    p.setColor(role.BrightText, QColor(c["text"]))
    p.setColor(role.Highlight, QColor(c["nav_on_bg"]))
    p.setColor(role.HighlightedText, QColor(c["nav_on_text"]))
    p.setColor(role.Link, QColor(c["info_text"]))
    p.setColor(role.PlaceholderText, QColor(c["muted"]))
    # 深浅两套色本身就是完整的一份，Qt 的 Active / Inactive / Disabled 三组不用分开写：
    # 失焦时 Windows 自己会调淡，样式表里写死的颜色不受影响
    return p


def font_px(px=None):
    """正文的 QFont（面板的 14px/1.5 微软雅黑）。"""
    from PySide6.QtGui import QFont

    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(px or FONT_PX)
    return f


def number_font(px=None, weight=None):
    """数字、EVO 字样用的字体：Chakra Petch（OFL）。

    仓库里只有 woff2，QFontDatabase 认不了；所以先在 panel/static/fonts、assets/fonts 里找 ttf/otf，
    找到就注册一次、之后一直用它；没有就退回微软雅黑（数字宽度不一样，其它没差）。
    """
    from PySide6.QtGui import QFont, QFontDatabase

    path = _locate()
    family = "Microsoft YaHei UI"
    if path is not None:
        hit = [f for f in QFontDatabase.families() if f.lower().startswith("chakra petch")]
        if hit:
            family = hit[0]
    f = QFont(family)
    f.setPixelSize(px or FONT_PX)
    if weight:
        f.setWeight(weight)
    return f


def register_fonts():
    """把找到的 Chakra Petch 注册进 Qt（QApplication 建好以后调一次）。返回注册了几个。"""
    from PySide6.QtGui import QFontDatabase

    #: ⚠ 第 143 轮（复审 + 启动报错）：QApplication 底下第一次枚举字体时，Windows 那套
    #: 字体库会去找 `<PySide6 包目录>/lib/fonts`——不存在就打两句
    #: `QFontDatabase: Cannot find font directory ...` + `Note that Qt no longer ships
    #: fonts`（每次启动控制台两行，玩家和开发都当报错看）。Qt 只认「目录在不在」，
    #: 空目录就闭嘴 → 建一个。打包版 `_internal` 只读时 mkdir 失败也不碍事，
    #: 最坏退回原样（那两句本来就是无害的提示）
    try:
        import PySide6

        (Path(PySide6.__path__[0]) / "lib" / "fonts").mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001  建不出来就算了，本来就无害
        pass

    loaded = 0
    for name in ("ChakraPetch-500.ttf", "ChakraPetch-600.ttf", "ChakraPetch-700.ttf",
                 "ChakraPetch-500.otf", "ChakraPetch-600.otf", "ChakraPetch-700.otf"):
        path = _find(name)
        if path is not None and QFontDatabase.addApplicationFont(str(path)) >= 0:
            loaded += 1
    return loaded


def _locate():
    global _number_font_path
    if _number_font_path is None:
        for name in ("ChakraPetch-600.ttf", "ChakraPetch-500.ttf", "ChakraPetch-700.ttf"):
            found = _find(name)
            if found is not None:
                _number_font_path = found
                break
    return _number_font_path


def _find(name):
    """在 panel/static/fonts、assets/fonts 里找文件（源码运行和打包后都能找到：前者按仓库根、后者按程序文件夹）。"""
    here = Path(__file__).resolve().parent
    roots = [here.parent, here, here.parent.parent]
    for root in roots:
        for sub in FONT_DIRS:
            path = root / sub / name
            if path.exists():
                return path
    return None


def stylesheet(theme=DEFAULT_THEME, font_px=FONT_PX):
    """这一套主题的样式表文本。占位全展开；`safe_substitute` 兜底，漏一个也不至于炸。"""
    values = dict(colors(theme))
    values["font_px"] = font_px
    values["nav_px"] = NAV_PX
    values["brand_px"] = BRAND_PX
    values["titlebar_px"] = TITLEBAR_PX
    values["nav_h"] = NAV_H
    values["row_h"] = ROW_H
    values["titlebar_h"] = TITLEBAR_H
    values["win_btn_w"] = WIN_BTN_W
    return TEMPLATE.safe_substitute(**values)


def apply(app, theme=DEFAULT_THEME):
    """把主题贴到 QApplication 上（样式表 + QPalette + 正文字体）。

    样式优先 windows11（Qt 6.12 自带，圆角、悬停跟系统一致）；这台机器上没有就留着系统给的。
    """
    from PySide6.QtWidgets import QStyleFactory

    if "windows11" in QStyleFactory.keys():
        app.setStyle("windows11")
    app.setPalette(palette(theme))
    app.setFont(font_px())
    app.setStyleSheet(stylesheet(theme))
    register_fonts()


def remember_theme(app, theme):
    """记住选的主题（阶段 2 换成 app_settings 里的设置，这里先自己存一个文件）。"""
    from paths import DATA_DIR

    path = Path(DATA_DIR) / "qt_theme.json"
    try:
        path.write_text(json.dumps({"theme": theme}), encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 存不上下次用默认的，不值得报
        log.debug("主题没存上：%s", exc)


def load_theme(default=DEFAULT_THEME):
    """上次选的主题；没存过、存坏了、认不出都返回 default。"""
    from paths import DATA_DIR

    path = Path(DATA_DIR) / "qt_theme.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    theme = data.get("theme") if isinstance(data, dict) else None
    if theme in THEMES:
        return theme
    return FOLLOW if theme == FOLLOW else default


def svg_pixmap(body, color, size, pad=NAV_GAP, viewbox=24, stroke=2):
    """一段 SVG 片段 → QPixmap（QSvgRenderer 画，2 倍图给高分屏）。

    描边是 currentColor，QSvgRenderer 不认，所以颜色在这里换掉。
    `pad` 是右边留的空白：QToolButton 的 QSS 没有可靠的 spacing，导航项图标和字之间那
    12 像素（网页 .nav a 的 gap）就画进图里。
    """
    import nav

    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    svg = nav.svg(body, color=color, size=size, viewbox=viewbox, stroke=stroke)
    renderer = QSvgRenderer(svg.encode("utf-8"))
    pixmap = QPixmap(int(size + pad) * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, size, size))  # 画在左边，右边留 pad 那么宽
    painter.end()
    return pixmap


def brand_icon(size=30):
    """左上角那个 Evo 图标（`_side.html:31` 的 `<img src="/app-icon.png" width="30" height="30">`）。

    ⚠ 第 85 轮补的接线：`brand_pixmap()` 第 6 轮就写好了、**全仓库零调用** —— 侧边栏顶只有一个
    「EVO」文字标签，网页那边是**图标 + 文字**（`.brand { display: flex; gap: 10px }`）。

    走 `icons.base_icon()`，和网页 `/app-icon.png`（`panel_app.icon_png`）、托盘、exe 是同一份
    `assets/icon/evo.png` —— 三处一个口径。出图 2 倍给高分屏。读不出来返回空图，
    标签上只剩「EVO」三个字（`brand_pixmap()` 那条 SVG 路子留给 `panel/static/brands/*.svg`
    那几个平台图标）。"""
    from PySide6.QtGui import QPixmap

    import icons

    try:
        image, _source = icons.base_icon(size * 2)
    except (OSError, ValueError):
        return QPixmap()
    buf = io.BytesIO()
    try:
        image.save(buf, "PNG")
    except (OSError, ValueError):
        return QPixmap()
    shot = QPixmap()
    if not shot.loadFromData(buf.getvalue()):
        return QPixmap()
    shot.setDevicePixelRatio(2)
    return shot


def brand_pixmap(path, color, size):
    """`panel/static/brands/*.svg` → QPixmap：品牌图标整份文件是 `fill="currentColor"`，
    QSvgRenderer 不认 currentColor（和 `svg_pixmap` 走 `nav.svg` 是同一个毛病），颜色在这里换掉。
    `size` 是 CSS 像素，出图 2 倍给高分屏。读不到、画坏了返回空图，按钮上只剩名字。"""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    try:
        svg = Path(path).read_text(encoding="utf-8").replace("currentColor", color)
        renderer = QSvgRenderer(svg.encode("utf-8"))
    except (OSError, ValueError):
        return pixmap
    if not renderer.isValid():
        return pixmap
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


_LEGEND_PIXMAPS = {}  # (相对路径, 颜色, 边长) → QPixmap：28 份 svg 每个头像都渲染一遍太亏


# 薄荷佬那个叶子（`_powered.html:8` 的 `.pw-leaf`、`settings.html:770` 的 `.partner-mark`
# 是同一个形状）：`--pw-mint` 深色 #A8F4E9、浅色 #0E8F80（`style_esports.css:211-212`）
PW_LEAF = ("M5 19c0-8.5 5.5-13.5 14-14-.5 8.5-5.5 14-14 14Z", "M5 19l7.5-7.5")
PW_GO = ("M8 16 16 8", "M9.5 8H16v6.5")  # `_powered.html:13` 的 `.pw-go`：右上角那个箭头
PW_MINT = {"dark": "#A8F4E9", "light": "#0E8F80"}


def color_mix(first, second, pct):
    """CSS `color-mix(in srgb, A N%, B)` 的 Qt 版：返回混合后的 `#rrggbb`。

    面板那套 CSS 里 `color-mix` 用得不少（`.pw-badge` 的边和底、banner、chip），
    Qt 的样式表只认 `#rrggbb`，算出来写死不行、每处手算两套主题也不行。

    `pct` 是**第一个颜色占百分之几**。`color-mix(in srgb, #A8F4E9 6%, #151820)`
    → `color_mix("#A8F4E9", "#151820", 6)` → `$inset`。
    """
    def rgb(text):
        text = (text or "").lstrip("#")
        if len(text) == 3:  # #abc 那种缩写
            text = "".join(ch * 2 for ch in text)
        if len(text) != 6:
            return (0, 0, 0)
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))

    share = max(0.0, min(100.0, float(pct))) / 100.0
    a, b = rgb(first), rgb(second)
    return "#" + "".join(f"{round(a[i] * share + b[i] * (1 - share)):02X}" for i in range(3))


def pw_icon(paths, color, size=13, width=2.4):
    """薄荷绿那个叶子（`fill:none` + `stroke:currentColor`，两条 path）。

    网页那边是内联 SVG，`stroke` 跟 `--pw-mint`；壳里得自己拼一份出来 —— 它不在
    `nav.ICONS` 那 9 个片段里，也不在 `assets/legends/` 那 28 个文件里，
    `icon_pixmap` 和 `legend_pixmap` 都查不到。

    `paths` 是那几条 `<path d="…">` 的 `d`；`pw_leaf` 和 `pw_go` 都是它的转发。
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    size = int(size)
    paths = "".join(f'<path d="{d}"/>' for d in paths)
    body = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size * 2}" height="{size * 2}" '
            f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="{width}" '
            f'stroke-linecap="round" stroke-linejoin="round">{paths}</svg>').encode("utf-8")
    renderer = QSvgRenderer(body)
    shot = QPixmap(size * 2, size * 2)
    shot.setDevicePixelRatio(2)
    shot.fill(Qt.GlobalColor.transparent)
    painter = QPainter(shot)
    renderer.render(painter)
    painter.end()
    return shot


def pw_leaf(color, size=13, width=2.4):
    """薄荷佬那片叶子（`_powered.html:8` 的 `.pw-leaf`，16×16，`stroke-width: 2`）。"""
    return pw_icon(PW_LEAF, color, size, width)


def pw_go(color, size=14, width=2.0):
    """署名胶囊右边那个右上箭头（`_powered.html:13` 的 `.pw-go`）：跟 `muted`，悬停才变薄荷绿。"""
    return pw_icon(PW_GO, color, size, width)


def legend_pixmap(name, color, size=18):
    """传奇头像：中文名 → `panel/static/legends/*.svg` → QPixmap（`_legend.html` 那个 `legend_icon`）。

    **网页那边是 CSS mask**（`style_base.css:550`）：

        .legend-icon { width: 18px; height: 18px; background: currentColor;
          mask: var(--icon) center / contain no-repeat; }

    svg 只出形状，颜色是 `background: currentColor` 跟着文字走 —— 单色剪影，深浅主题都看得清。
    壳里没有 mask，`SourceIn` 合成是同一招：那 28 份 svg **既没有 `fill` 也没有 `currentColor`**
    （`tools/legend_icons.py` 生成的单色剪影，默认黑），`QSvgRenderer` 画出来是黑的，
    再用 `SourceIn` 把整张图换成要的颜色 —— 只落在 alpha>0 的地方，正好等于 mask。

    ⚠ **不能走 `icon_pixmap()`**：那个查的是 `nav.ICONS`（9 个导航图标的 **SVG 片段**），
    传奇头像是 `panel/static/legends/` 下**整份文件** —— 两个目录两个口径。
    第 81 轮修的就是这个：`AvatarIcon` 调 `icon_pixmap(LEGEND_ICONS.get(name), 24)`，
    ① 第二个参数是 `color` 不是 size，② `nav.ICONS` 里查 `legends/wraith.svg` 永远是 `None`。
    两条叠一起 = 每个头像都退回灰圆 + 首字，一个真图都没有。

    查不到、读不出来返回 `None`，调用方自己画灰圆 + 名字首字。

    ⚠ 名字也可以直接给**相对路径**（`legends/wraith.svg`）：电竞那两个子页的数据里带的就是路径
    （`panel_esports.legend()` 出 `{"zh": 中文名, "icon": "legends/wraith.svg"}`，
    模板 `{{ legend_icon(x.icon) }}` 直接塞进 `--icon: url(...)`），而训练赛每一局那一格
    **只有路径、没有中文名**。这种直接当 `rel` 用，不查表。
    """
    from panel_common import PANEL_DIR, legend_icon

    key = str(name or "").strip()
    if not key:
        return None
    if key.lower().endswith(".svg"):
        rel = key  # 数据里带的路径，不用再查一遍表
    else:
        rel = legend_icon(key)  # ⚠ 不是 LEGEND_ICONS.get(key)：那个键只有 28 个官中名
    if not rel:
        return None
    cache_key = (rel, color, size)
    shot = _LEGEND_PIXMAPS.get(cache_key)
    if shot is None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QPainter, QPixmap
        from PySide6.QtSvg import QSvgRenderer

        shot = QPixmap(size * 2, size * 2)
        shot.setDevicePixelRatio(2)
        shot.fill(Qt.GlobalColor.transparent)
        try:
            svg = (Path(PANEL_DIR) / "static" / rel).read_text(encoding="utf-8")
        except (OSError, ValueError):
            svg = ""
        if svg:
            renderer = QSvgRenderer(svg.replace("currentColor", color).encode("utf-8"))
            if renderer.isValid():
                painter = QPainter(shot)
                renderer.render(painter, QRectF(0, 0, size, size))
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                painter.fillRect(QRectF(0, 0, size, size), QColor(color))
                painter.end()
        if len(_LEGEND_PIXMAPS) < 400:
            _LEGEND_PIXMAPS[cache_key] = shot
    return shot


def icon_pixmap(name, color, size=ICON_PX, pad=NAV_GAP):
    """nav.py 里的一个导航图标 → QPixmap（平时 muted 字色、选中 text 字色）。

    ⚠ 这条只管 `nav.ICONS` 那 9 个 + `THEME_ICONS` 那 2 个 —— 传奇头像走 `legend_pixmap`。
    """
    import nav

    return svg_pixmap(nav.ICONS.get(name) or nav.THEME_ICONS.get(name) or "", color, size, pad)


def icon_size(pad=NAV_GAP):
    """按钮的 iconSize 要跟上，不然 Qt 会按 18×18 把带空白的图再缩一遍。"""
    from PySide6.QtCore import QSize

    return QSize(ICON_PX + pad, ICON_PX)


_ICONS = {}  # (名字, 主题, 大小, 空白) → QIcon：切主题、开第二个窗口时不必重画一遍 SVG


def nav_icon(name, theme, size=ICON_PX, pad=NAV_GAP):
    """导航按钮的图标：平时 muted 的字色，选中（Selected）用正文色。

    QSS 换不了图标的颜色，所以一个 QIcon 里放两张图，Qt 按状态挑。（PySide6 的 QIcon.Mode
    只有 Normal / Disabled / Active / Selected，没有 C++ 那个 Preferred）
    """
    key = (name, theme, size, pad)
    icon = _ICONS.get(key)
    if icon is None:
        icon = _ICONS[key] = _build_icon(name, theme, size, pad)
    return icon


def _build_icon(name, theme, size, pad):
    from PySide6.QtGui import QIcon

    palette = colors(theme)
    icon = QIcon()
    icon.addPixmap(icon_pixmap(name, palette["muted"], size, pad), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(icon_pixmap(name, palette["text"], size, pad), QIcon.Mode.Selected, QIcon.State.Off)
    icon.addPixmap(icon_pixmap(name, palette["text"], size, pad), QIcon.Mode.Active, QIcon.State.Off)
    return icon


STAR_PX = 16  # 星星 16×16（网页 .fav-star 里那个 svg 就是 16）
STAR_D = "M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"


def star_pixmap(color, filled=False, size=STAR_PX):
    """收藏星：网页 `_esports_follow.star_icon()` 那个 16×16 的 svg（viewBox 0 0 24 24、描边 1.8）。

    两条状态照 CSS（`style_esports.css` 54–55）：没收藏只有描边（`.fav-star` 继承的 color 是 muted），
    收藏了 `.fav-star[aria-pressed="true"]` 把 color 换成 warn-text 并且 `svg { fill: currentColor }`
    ——描边和填充同一个颜色。pad 给 0：星星右边不留导航图标那种空白。
    """

    # fill 写死色值、不用 currentColor：外壳 nav.ICON_SVG 的根元素上有一句 fill="none"，
    # QSvgRenderer 不做层叠，path 自己写 fill 才盖得住（描边那个 currentColor 由 nav.svg 换成色值）
    body = '<path d="%s"%s></path>' % (STAR_D, f' fill="{color}"' if filled else "")
    return svg_pixmap(body, color, size, pad=0, viewbox=24, stroke=1.8)


#: 刷新按钮那个图标（_page_refresh.html：一条弧线 + 一个箭头）。网页的转圈是 CSS 的
#: `animation: evo-spin 0.9s linear infinite`（style_base.css 227–228，aria-busy="true" 时生效）。
SPIN_D = '<path d="M20 11a8 8 0 1 0-2.3 5.7"></path><path d="M20 4v7h-7"></path>'
SPIN_FRAMES = 8
SPIN_MS = 112  # 0.9 秒 / 8 帧


def spin_size(px=16):
    """转圈那几帧的 iconSize（QSize）。做成函数是因为这个模块**顶部一个 PySide6 import 都没有**——
    全塞在函数里，为的是没有 Qt 也能 import 它（测试里解析 CSS 色值那一组就不建 QApplication）。
    （别和上面那个 icon_size(color, …) 搞混：那个是画 QIcon 的。）"""
    from PySide6.QtCore import QSize

    return QSize(px, px)


def refresh_frames(color, frames=SPIN_FRAMES, size=16):
    """刷新按钮转起来的那几帧：同一个图标绕中心转 0°/45°/90°…

    壳里不用 QPropertyAnimation 是因为按钮的 icon 没有「转」这个属性——转控件会把字和边框一起转了。
    帧数 8、每帧 112 毫秒，和网页那个 0.9 秒一圈对得上。
    """
    out = []
    for i in range(frames):
        angle = 360.0 * i / frames
        body = f'<g transform="rotate({angle:.1f} 12 12)">{SPIN_D}</g>'
        out.append(svg_pixmap(body, color, size, pad=0, viewbox=24, stroke=2))
    return out


def refresh_icon(color, size=16):
    """不转的时候那一个图标（第 0 帧）。"""
    return refresh_frames(color, frames=1, size=size)[0]


# ---------- ⚠ 第 145 轮：圣诞装扮（`_side.html:30` / `overview.html:76-93` / `base.html:67`）----------
#: `panel_app.christmas_until()` 的壳里版：只在本机 2026 年圣诞期间返回截止时间（毫秒）。
#: 网页是 Jinja 全局（`base.html:3` `data-christmas` + `_side.html:30` 灯 + `overview.html:76` 雪和贺卡），
#: 壳里各处自己问这一句。窗口期 12-23 .. 12-28（`:247` 那个 `20261223 <= … < 20261228`）
def christmas_until():
    """圣诞装扮截止时间（毫秒）；不在窗口期回 0。"""
    import time

    if "20261223" <= time.strftime("%Y%m%d") < "20261228":
        return int(time.mktime((2026, 12, 28, 0, 0, 0, 0, 0, -1))) * 1000
    return 0


def is_christmas():
    """在不在圣诞窗口期（各页建装扮时问这一句）。"""
    return christmas_until() > 0


#: `overview.html:89-92` 那个 `<header class="christmas-greeting">`：h1「圣诞快乐」
#: （`clamp(27px, 3vw, 38px)`，壳里按窗口宽算一档）+ 右边那张插画
CHRISTMAS_GREETING = "圣诞快乐"
#: `:92` 那张插画的相对路径（`panel/static/christmas-scene.webp`，720×328 RGBA）
CHRISTMAS_SCENE = "christmas-scene.webp"
#: `_side.html:33` 那七颗灯的颜色（`red gold blue green gold red green`）
CHRISTMAS_LIGHTS = ("red", "gold", "blue", "green", "gold", "red", "green")
#: `style_base.css:209-212` 灯的颜色（深浅两套）
CHRISTMAS_LIGHT_COLORS = {
    "dark": {"red": "#FF5466", "gold": "#FFD264", "blue": "#5ABFFF", "green": "#6BEA88"},
    "light": {"red": "#CF304B", "gold": "#B87713", "blue": "#1879C5", "green": "#20884D"},
}


def christmas_icon(size=30):
    """`style_base.css:204` `[data-christmas] :is(.brand, .titlebar-drag) img { content: url("christmas-icon.png") }`
    —— 圣诞期间品牌图标换成那张。读不出来回空图（调用方退回普通 `brand_icon()`）。"""
    from PySide6.QtGui import QPixmap

    path = _static_file("christmas-icon.png")
    if path is None:
        return QPixmap()
    shot = QPixmap(str(path))
    if shot.isNull():
        return QPixmap()
    shot.setDevicePixelRatio(1)
    return shot


def holly_pixmap(color, size=24):
    """`style_overview.css:143-149` 那两棵冬青叶 + 两颗果（`.christmas-holly`，RP 走势抬头右上角）。

    网页是 CSS 画的：两片 12×6 的 `--good` 色椭圆叶（±30° 转）+ 两颗 2px `--accent` 果点。
    壳里拿 QPainter 画同一份。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap, QTransform

    size = int(size)
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale = size * 2 / 24.0
    leaf = QColor(color)
    for angle, x0 in ((30.0, 0.0), (-30.0, 12.0)):
        p.setTransform(QTransform().translate(x0 * scale, 4 * scale).rotate(angle), True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(leaf)
        p.drawRoundedRect(0, 0, 12 * scale, 6 * scale, 6 * scale, 0.72 * scale)
        p.resetTransform()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(8 * scale, 6 * scale, 4 * scale, 4 * scale)
    p.drawEllipse(13 * scale, 7 * scale, 4 * scale, 4 * scale)
    p.end()
    return pix


def spark_pixmap(color, size=10):
    """`style_overview.css:150-152` 那颗四角星（`.christmas-spark`，最近对局抬头右边）。

    网页是 `clip-path: polygon(50% 0, 63% 37%, 100% 50%, 63% 63%, 50% 100%, 37% 63%, 0 50%, 37% 37%)`
    的 10×10 星形、`--warn-text` 色。壳里拿 QPolygonF 画同一份。"""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygonF

    size = int(size)
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size * 2
    pts = [(0.50, 0.00), (0.63, 0.37), (1.00, 0.50), (0.63, 0.63),
           (0.50, 1.00), (0.37, 0.63), (0.00, 0.50), (0.37, 0.37)]
    poly = QPolygonF([QPointF(x * s, y * s) for x, y in pts])
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(poly)
    p.end()
    return pix


def light_pixmap(color, size=6):
    """`style_base.css:215-217` 那颗灯泡（`.side-holiday-lights span`：6×8、圆角 2/50%、
    高光 + 外发光）。壳里拿 QPainter 画：圆角矩形 + 顶部高光点 + 一圈光晕。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap

    size = int(size)
    w, h = size, int(size * 8 / 6)
    pad = 4  # 光晕一圈
    pix = QPixmap((w + pad * 2) * 2, (h + pad * 2) * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color)
    # 光晕（两层：5px + 9px，网页 box-shadow 0 0 5px / 0 0 9px currentColor）
    for radius, alpha in ((9, 60), (5, 110)):
        glow = QColor(col)
        glow.setAlpha(alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect((pad - radius) * 2, (pad - radius) * 2,
                          (w + radius * 2) * 2, (h + radius * 2) * 2,
                          w * 2, (w / 2) * 2)
    # 灯泡本体
    p.setBrush(col)
    p.drawRoundedRect(pad * 2, pad * 2, w * 2, h * 2, 2 * 2, (w / 2) * 2)
    # 高光（radial-gradient at 42% 30%）
    hi = QColor(255, 255, 255, 200)
    p.setBrush(hi)
    p.drawEllipse(int((pad + w * 0.42) * 2 - 1 * 2), int((pad + h * 0.30) * 2 - 1 * 2), 2 * 2, 2 * 2)
    p.end()
    return pix


def _static_file(name):
    """`panel/static/<name>` 的绝对路径（`paths.APP_DIR`：源码是项目文件夹、打包版是 `_MEIPASS`）。"""
    from paths import APP_DIR

    cand = APP_DIR / "panel" / "static" / name
    return cand if cand.exists() else None


def follow_system(app, on_change=None):
    """跟着 Windows 的深浅色走：系统一变就换主题（探针实测 styleHints().colorScheme() 在 Windows 上会给值）。

    on_change(theme)：换完调一次（窗口用它更新侧边栏那颗按钮和模型的字色）。返回换主题那个函数。
    """
    from PySide6.QtCore import Qt

    hints = app.styleHints()
    state = {"theme": None}

    def switch():
        scheme = hints.colorScheme()
        theme = "light" if scheme == Qt.ColorScheme.Light else "dark"
        if theme != state["theme"]:
            state["theme"] = theme
            app.setPalette(palette(theme))
            app.setStyleSheet(stylesheet(theme))
            if on_change is not None:
                on_change(theme)

    hints.colorSchemeChanged.connect(switch)
    switch()
    return switch
