"""总览页（PySide6 壳，阶段 4 第一页，2026-12-18）：范围按钮 + 段位卡 + RP 走势 + 统计条 + 最近对局 + 传奇表现。

- **取数和网页共用一份**：`panel_overview.summary()`（2026-12-18 从 `overview()` 那个路由里抽出来的纯函数）。
  壳里没有 flask 请求，账号那一份用 `qt_model.accounts_view` + `qt_model.account_shape` 拼成同形状的字典
- 走势图不是 Qt Charts（PySide6-Essentials 里没有那个模块），是 `RpChart` 自己画：`rp_chart()` 给的折线
  是 SVG 坐标串（viewBox 是 `CHART_W×CHART_H`、`preserveAspectRatio="none"`），按控件大小非等比拉伸，
  画面积、折线、段位分界虚线（含线上的名字）、末端圆点四样，和 `style_overview.css` 的 `.chart-*` 一致
- 段位卡：有铭牌就画铭牌（`panel/static/ranks/*.webp` 96×96 + 段数写在底部铭牌上）、没有就画 68×68 的字母徽章。
  边框是段位色、底色是段位色的 14%，QSS 里两张皮都写不出来，只能画
- 最近对局五行，字全借 `panel_rows.view()`（和战绩页那张表、和网页同一个来源，`title` / `subtitle` 就是它给的）
- 主题：每个画的控件自己记 `_theme`，`set_theme()` 换一套重画（和 `qt_model` 的模型、委托一个做法）
- 范围按钮旁边还有「自选日期」（`panel_ranges.range_pick` + `custom_key`）；「今日 RP」「今日局数」每 10 秒
  用 `today_summary()` 重算一次（网页那边是 `GET /overview/today`）
- 后面几轮再搬：右边赞助位、分享对话框、48 小时时间表

单独试：`python code/qt_overview.py [数据库路径]`
"""

import threading
import time
from datetime import datetime
from pathlib import Path

import urllib.request

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QDate, QEvent, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QTextDocument)
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QCheckBox, QDateEdit, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QTabBar,
                               QVBoxLayout, QWidget)

import game_window
import global_stats
import map_rotation
import panel_overview
import predator_line
import promo_data
import qt_model
import qt_theme
import ranks
import seasons
import storage
import app_settings
from panel_charts import latest_rank
from panel_overview import summary
from panel_ranges import (DEFAULT_RANGE, MODES, MODE_TITLES, custom_dates, custom_key, day_start, range_ended,
                          range_label, range_titles, ranges_now)

#: 提示条和横幅左边那个三角感叹号的边长（`.screen-alert svg { 22 }`、横幅 18）
ICON_SIZE = 22
#: 地图轮换「要不要联网下载」那个开关的设置键（写法和设置页 POST /settings/maps 一样）
MAPS_SETTING = map_rotation.SETTING_KEY
#: 猎杀线「要不要联网下载」那个开关的设置键（钻石以上的账号才问一句）
PREDATOR_SETTING = predator_line.SETTING_KEY

#: 六维图两根线的颜色（`style_radar.css` 的 --radar-you / --radar-avg：深色两套写死，
#: 浅色用强调色和 p3-bg）。键在主题里，深色主题才查得到
RADAR_YOU = {"dark": "#F25555"}
RADAR_AVG = {"dark": "#4691F5"}
#: 没开匿名统计时背后那几圈示意（`_radar.html` 的 .radar-ghost，写死的 points；
#: 前两个是圈，最后一个是看不清的形状）
GHOST = ("120,10 206.6,60 206.6,160 120,210 33.4,160 33.4,60",
         "120,60 163.3,85 163.3,135 120,160 76.7,135 76.7,85",
         "120,35 185,72 165,148 120,185 60,140 80,82")
#: 小图那张图 300 宽（.radar-small .radar-plot { max-width: 300px }），240 × 220 的 viewBox 等比 = 275 高
RADAR_PLOT_W = 300
RADAR_PLOT_H = 275
#: 猎杀线走势那一栏的柱子高（.predator-bars { height: 44px }）
PRED_BARS_H = 44
#: 六维图锁住时那个按钮写的设置键（设置页「匿名统计」那个开关，和 `global_stats.allowed()` 同一个）
TELEMETRY_SETTING = "telemetry_opt_in"
#: 「关注我」里那个图标的边长（`.follow-icon { width: 18px; height: 18px }`，跟着字色）
FOLLOW_ICON = 18
#: Evo Pool（段位卡和统计条之间那条：识别有问题去素材池帮忙校准模型，2026-12-03 用户要的）
POOL_URL = "https://pool.evotracker.cn/"
#: 「关注我」的四个链接（`panel_overview.FOLLOW_LINKS`，图标在 `panel/static/brands/`）——引用不重抄
FOLLOW_LINKS = panel_overview.FOLLOW_LINKS
#: 赞助位那张卡：图最宽 400（`.promo-card-img { max-width: 400px }`）、2:1、卡片 padding 24
#: （`.promo-card { padding: 24px }`——QSS 的 padding 不进 sizeHint，算图宽要自己减掉）
PROMO_IMG_W = 400
PROMO_PAD = 24
#: 时间表（`style_overview_cards.css`）：小时标签那一列 52 像素、列之间 10、列名那一行 26、
#: 页脚 10、滚动区最高 440（`.sched-scroll { max-height: min(440px, calc(100vh - 360px)) }`）
SCHED_LABEL_W = 52
SCHED_COL_GAP = 10
SCHED_HEAD_H = 26
SCHED_PAGE_PAD = 10
SCHED_SCROLL_H = 440
#: 一天 24 小时 × `map_rotation.HOUR_PX`（22）= 528，加页脚和列名
SCHED_MIN_W = 360

#: 分享对话框（第 8 轮）：`.dialog.share-dialog { width: min(800px, calc(100vw - 32px)) }`
SHARE_DLG_W = 800
SHARE_PREVIEW_PAD = 12  # `.share-preview { padding: 12px }`
SHARE_MAX_H = 520  # `.share-preview img { max-height: calc(100vh - 340px) }`（1280×860 的窗口算出来约这个数）
SHARE_SCALE = 2  # 网页那边 canvas 是 `o.w * 2`（2 倍大小的 PNG）
SHARE_TIMEOUT = 8  # 拿卡片 SVG 的超时（卡片里有内嵌的字体和图标，第一次会慢一点）
SHARE_COPIED = "已复制。在微信、QQ 的聊天框里按 Ctrl+V 就能发出去。"
SHARE_SAVE_FAILED = "没能保存，请再试一次。"
SHARE_COPY_FAILED = "没能复制到剪贴板，可以点「保存图片…」存下来再发。"
SHARE_DONE = "已保存到 {}"
SHARE_LOADING = "正在生成图片…"

#: 卡片 HTML 外面包的这一层：QTextDocument 要一段 HTML 才肯排版，卡片自己的 CSS 里
#: 只有 `.card` 那条规则，body 得有个底色（卡片是黑夜主题写死的，不跟随面板主题）
SHARE_HTML = "<html><body style=\"margin:0;background:#0D0F13\">{}</body></html>"

#: 段位的颜色（`style_overview.css` 的 `.tier-*`：两套主题共用一套，浅色没单独写）
TIER_COLORS = {
    "rookie": "#9AA3B2", "bronze": "#C0834F", "silver": "#A9B4C2", "gold": "#E5B94A",
    "platinum": "#3FBFC4", "diamond": "#4C9AFF", "master": "#B07CFF", "predator": "#FF5A5A",
}
#: 传奇表现横条上四段的颜色（`.seg-p1` … `.seg-other`）
SEG_COLOR = {"p1": "p1_bg", "p2": "p2_bg", "p3": "p3_bg", "p4": "seg_other"}
#: 铭牌 96×96、字母徽章 68×68、`.rank-head` 间距 18、`.chart` 最小 200 高
EMBLEM = 96
BADGE = 68
CHART_MIN_H = 200
RANK_W = 380  # .ov-top 那一列 minmax(300px, 410px)，取中间偏上
SIDE_W = 360  # .ov-side 那一列 minmax(280px, 360px)，取上限
STATS = 6  # .stat-row 是 6 列

#: ⚠ 第 123 轮：窄屏那两个断点，抄 `style_motion.css` 的 `@container page`（容器是 `.page`，
#: 也就是壳里这一页的宽度，不是窗口宽度）：
#:
#: ```css
#: @container page (max-width: 820px) {          /* :88-92 */
#:   .ov-top, .ov-bottom { grid-template-columns: 1fr; }        /* 一列 */
#:   .stat-row { grid-template-columns: repeat(3, minmax(0, 1fr)); }
#: }
#: @container page (max-width: 528px) {          /* :97-99 */
#:   .stat-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
#:   .recent-row .recent-kda { display: none; }
#: }
#: ```
#:
#: 壳里原来一个都没有：`RANK_W` / `SIDE_W` 都是 `setFixedWidth`，量出来 `body.sizeHint().width() = 1170`、
#: 窗口压到 1052 以下 `body` 就冻在 1116 不动（`QScrollArea` 视口夹住、右边那条裁掉）。
#: 1116 = 24 + 672（`MapTable`）+ 20 + 360 + 40 —— **最宽那件是地图表**（第 123 轮简报里 agent-3 那一条）
BREAK_STACK = 820  # .ov-top / .ov-bottom 折成一列、统计条 3 列
BREAK_STAT2 = 528  # 统计条 2 列、最近对局藏「击杀/助攻/击倒」那一格
#: `setMaximumWidth` 的「不限宽」。⚠ **不是** `0x7FFFFFFF` —— Qt 那个上限是 16777215
#: （`0xFFFFFF`），写大了每次 `setMaximumWidth` 一边截一边打一行
#: `QWidget::setMaximumSize: The largest allowed size is (16777215,16777215)`
#: （agent-4 第 123 轮复核抓的：三张卡各响一次）。`qt_theme` 这轮归 agent-6，不进去加常量
MAX_WIDTH = 16777215
#: 铭牌图在哪（打包后 code/ 和 panel/ 在同一个目录里）
STATIC = Path(__file__).resolve().parent.parent / "panel" / "static"


def _rp_color(colors, good):
    """RP 那一格的颜色：正数 good、负数 bad、没有值 muted（`.rp-good` / `.rp-bad` / `.rp-none`）。"""
    if good is None:
        return colors["muted"]
    return colors["good"] if good else colors["bad"]


def _tint(color, ratio):
    """段位色混 14% 透明（CSS 的 `color-mix(in srgb, var(--tier) 14%, transparent)`）。"""
    c = QColor(color)
    c.setAlphaF(ratio)
    return c


class _Themed:
    """画的控件都记着现在贴的是哪一套（没有 `qt_theme.current()`，`qt_model` 也是这么记的）。"""

    _theme = qt_theme.DEFAULT_THEME

    #: 网页那一档 `.dialog` 的宽（`style_base.css:427` `width: min(520px, calc(100vw - 32px))`，
    #: 各页用自己的 class 覆盖：`.cloud-dialog` 420、`.fav-dialog` 440、`.share-dialog` 800…）。
    #: 0 = 不指定。
    #:
    #: ⚠ 第 109 轮：网页那边宽度是 CSS 写死的，壳里 `QDialog` 只按内容算 `sizeHint` ——
    #: 「清空消息」那一档量出来只有 **178 宽**（网页是 520），分享战绩 262（网页 800）、
    #: 财务明细 284（720）、推荐主播 296（560）、云绑定 282（420）。
    #: `tools/qt_dialogs.py` 那把尺子 `sizeHint().width() < 240` 就警告「塌了」。
    #: 第一次显示的时候摆上（`showEvent` 那一支），每个类写一个 `DIALOG_WIDTH`
    DIALOG_WIDTH = 0
    #: 高也写死的那几个（只有公告中心 `.dialog.nc-dialog`：网页 `height: min(600px, …)`）
    DIALOG_HEIGHT = 0

    def __init__(self, parent=None):
        super().__init__(parent)
        # ⚠ 第 108 轮：**从父控件那边继承**现在这套，不要一律从 `DEFAULT_THEME` 起。
        # `qt_app.build(["--theme", "light"])` 那一句 `apply_theme` 跑的时候 `_pages` 还是空的
        # （第 61 轮那个骨架），页面和页面里的卡片都是之后建的 —— 建好就自带一套深色：
        # 工具页那四张卡（`ToolCard._theme` 是 `dark`，标题照 `#ECEEF2` 画在白底上，
        # 抓图上和纸一个颜色）、侧边栏两张小卡、当前地图那三格全是这一支。
        # `set_theme()` 往下传只能管到「当时已经建好的」，管不到以后建的。
        seen = self.parent()
        while seen is not None:
            theme = getattr(seen, "_theme", None)
            if theme is not None:
                self._theme = theme
                break
            seen = seen.parent()

    def set_theme(self, theme):
        """换主题。**往下每一个 `_Themed` 都换**，不只是收到那一声的这一个。

        ⚠ 第 108 轮：`qt_app._apply_actual()` 只对「建过的那几页」喊 `set_theme`，
        卡片里面的小控件全靠各自那张卡往下传 —— 传漏的地方就留一套旧色：
        侧边栏两张小卡的标题（`qt_side`）、当前地图那三格的模式名（`MapSlot.apply_theme`
        只重贴 `title`）、`qt_messages` / `qt_notice` 那一族全是这一支。
        表现是白字白底：浅色主题底下画的是 `#ECEEF2`，抓图上整块「空」了。
        换主题不常发生，一次 O(n) 比逐张卡补传便宜。"""
        self._theme = theme
        from shiboken6 import isValid

        for one in self.findChildren(_Themed):
            # ⚠ 第 109 轮：`findChildren` 返回的那一串里可以有**已经删掉的** C++ 对象 ——
            # 页面被换掉（`qt_app._swap_in` 那个 `singleShot(0, …)`）以后旧那一棵还在链表上，
            # 下一次 `_apply_actual()` 往下传主题就撞上它，`apply_theme()` 里那句
            # `self.name.setStyleSheet(...)` 抛 `RuntimeError: libshiboken: Internal C++ object
            # (QLabel) already deleted`，**新那一页的主题跟着半路断掉**。
            # `tools/qt_dead.py` 点工具页那颗按钮就复现（工具页于是 0 颗可点）
            if not isValid(one):
                continue
            try:
                one._theme = theme
                one.apply_theme()
            except RuntimeError:
                # 那一个自己身上的子控件（`self.name` 那种）已经被删掉了 ——
                # 上一棵拆的时候没把属性清干净。跳过它，别让整条链半路断掉
                continue
        self.apply_theme()
        self.update()

    def inherited(self):
        """现在该用哪一套：自己记的那套，**祖先记的优先**。

        ⚠ 第 108 轮：`_Themed.__init__` 里那次继承管不到「建的时候还没进窗口」的那些 ——
        工具页那四张卡（`ToolCard`）就是：`ToolsRoot.__init__` 里建卡片的时候页还没挂进窗口，
        `self.parent()` 是 None，往上走一步就断了，于是每格都从 `DEFAULT_THEME` 起，
        标题照 `#ECEEF2` 画在白底上（抓图上和纸一个颜色）。
        `ToolsRoot` 自己不是 `_Themed`（只有 `apply_theme`），祖先那一串 QWidget 也都不记，
        真正记着的是 `EvoWindow._theme` —— 画的时候它早就挂上去了。

        ⚠ 第 112 轮：**要最靠顶那一套，不是第一个爹**。原来是走到第一个记着主题的爹就 return，
        而 `showEvent` 是**子控件先到**（Qt 给整棵树发显示事件，从里往外），于是中间那一层
        「记着主题但自己还没认下来」的会把自己那套类默认值（`DEFAULT_THEME` = 深色）传下去 ——
        启动项那一页：`ToolsLaunchPage`（light）→ `LaunchPage`（dark，`showEvent` 比
        `ToolsLaunchPage` 先到）→ 19 个 `LaunchItem` 全是 `#ECEEF2`，
        浅色主题底下照白字画在白底上，抓图上那 19 行名字和说明**几乎看不见**
        （`qt_shots --nav --keys tools.page` 抓出来的）。现在一路走到顶、留下最靠顶那一套：
        最靠顶的准是 `EvoWindow`（它建的时候就知道自己是浅色还是深色）。"""
        top = None
        seen = self.parent()
        while seen is not None:
            theme = getattr(seen, "_theme", None)
            if theme is not None:
                top = theme
            seen = seen.parent()
        # ⚠ 顶层对话框（`parent=None`）一个爹都没有：`qt_login.LoginDialog` 那种签名
        # 走这一档，浅色底下不能画深色的字
        return top or qt_theme.current()

    def showEvent(self, event):
        """第一次被显示：往上把主题认下来，再重贴一遍。

        ⚠ 第 108 轮：`_Themed` 是混在 `QWidget` 前面的（`class ToolCard(_Themed, QFrame)`），
        所以这里盖得住 `QWidget.showEvent`，`super()` 那一句还得还回去。
        只跑第一次：`showEvent` 每回显示都来，`apply_theme()` 一天几百次没必要。"""
        super().showEvent(event)
        if not getattr(self, "_themed_done", False):
            self._themed_done = True
            self._theme = self.inherited()
            self.apply_theme()
            want = int(getattr(self, "DIALOG_WIDTH", 0) or 0)
            if want:
                self.setMinimumWidth(want)  # 网页那一条 CSS 宽度；已经更宽的不动
            # ⚠ 第 110 轮：高也要一档。网页 `.dialog.nc-dialog` 是
            # `width: min(880px, …); height: min(600px, calc(100vh - 64px))` ——
            # **宽高都写死**，壳里那句 `resize(880, 600)` 会被内容顶回去
            # （量出来 880×234，内容只有那么高）。只有一档 `DIALOG_WIDTH` 的话
            # 公告中心宽对了、高差一半
            tall = int(getattr(self, "DIALOG_HEIGHT", 0) or 0)
            if tall:
                self.setMinimumHeight(tall)

    def colors(self):
        return qt_theme.colors(self.inherited())

    def apply_theme(self):
        """换主题时重贴一遍（自己画的东西重写它）。"""


# ---------- 传奇名字前面那个小头像 ----------


class LegendIcon(_Themed, QLabel):
    """传奇名字前面那个 18 像素的单色剪影（`_legend.html` 的 `legend_icon` 宏）。

    ⚠ 第 379 轮复查：`overview.html:20/:70` follow-icon + legend svg aria-hidden="true"。
    网页那些 18 像素单色剪影（legend_icon / follow-icon）和 :77 christmas-background、
    :118 rank-emblem、:222 christmas-spark 全是装饰件。壳里 LegendIcon 是 QLabel setPixmap
    （qt_theme.legend_pixmap SourceIn 合成），图没 accessibleName 读屏天然不念——
    aria-hidden 等价，这条是复查。

    ⚠ 第 402 轮复查：`_legend.html:5-16` 3 处 aria-hidden="true"——legend-icon 背景图
    （:5 CSS mask 那张）+ legend-icon blank（:7 没图那张空 span）+ combo-name 空字（:16）。
    壳里 LegendIcon 同一支收（legend_icon 宏的壳版）——aria-hidden 等价，这条是复查。

    ⚠ 第 379 轮复查：`overview.html:20/:70` follow-icon + legend svg `aria-hidden="true"`——
    网页那些 18 像素单色剪影（legend_icon / follow-icon）和 :77 christmas-background、
    :118 rank-emblem、:222 christmas-spark 全是装饰件。壳里 LegendIcon 是 QLabel setPixmap
    （qt_theme.legend_pixmap SourceIn 合成），图没 accessibleName 读屏天然不念——
    aria-hidden 等价，这条是复查。

    网页是 CSS mask（`style_base.css:550`：`background: currentColor` + `mask: var(--icon)`），
    壳里 `qt_theme.legend_pixmap()` 用 `SourceIn` 合成是同一招 —— 那 28 份 svg
    既没有 `fill` 也没有 `currentColor`，直接 `QSvgRenderer` 画出来是黑的。

    查不到图的时候**照样占一样宽**（网页 `.legend-icon.blank { background: none }` 也是占位），
    一列的名字才左对得齐。「其他」那一档、没认出来的局都是这一支。

    ⚠ 第 93 轮补的接线。`qt_theme.legend_pixmap()` 第 81 轮就写好了，可全仓库只有数据页
    那三处喊它（`qt_stats.py:577`、`:1311`、`qt_stats_small.py:247`）——
    总览的最近对局、总览的传奇表现、录像页那些卡片、战绩页的详情卡全是光着名字。
    战绩页表格里那一格是委托画的，走 `qt_model._paint_legend`，不经这个控件。
    """

    def __init__(self, parent=None, size=18):
        QLabel.__init__(self, parent)
        self._name = ""
        self._key = "text"
        self.setFixedSize(size, size)
        # 纯装饰：名字就在旁边，读屏软件跳过它（网页是 aria-hidden="true"）
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName("")

    def set_legend(self, name, key="text"):
        """换传奇。`key` 是 `colors()` 里的哪个键（普通名字 `text`、「其他」那一档 `muted`）。"""
        self._name = str(name or "")
        self._key = key
        self._paint_icon()

    def apply_theme(self):
        self._paint_icon()

    def _paint_icon(self):
        from PySide6.QtGui import QPixmap

        shot = qt_theme.legend_pixmap(self._name, self.colors().get(self._key, "#fff"), self.width())
        self.setPixmap(shot if shot is not None and not shot.isNull() else QPixmap())


# ---------- 段位卡左边那一块 ----------


class RankBadge(_Themed, QWidget):
    """有铭牌的画铭牌（图 + 写在底部的段数），没有的画字母徽章。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setFixedSize(EMBLEM, EMBLEM)
        self._rank = None
        self._pixmaps = {}

    def set_rank(self, rank):
        self._rank = rank
        self.update()

    def _pixmap(self, name):
        """铭牌图读一次就留着（换主题不用重读文件）。"""
        if name not in self._pixmaps:
            path = STATIC / name
            self._pixmaps[name] = QPixmap(str(path)) if path.exists() else QPixmap()
        return self._pixmaps[name]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rank = self._rank or {}
        tier = TIER_COLORS.get(rank.get("tier_class")) or self.colors()["muted"]
        pix = self._pixmap(rank["icon"]) if rank.get("icon") else QPixmap()
        if not pix.isNull() and pix.width():
            painter.drawPixmap(0, 0, EMBLEM, EMBLEM, pix)
            plate = rank.get("plate") or {}
            if plate and rank.get("division"):
                # 段数写在铭牌上：字号是铭牌高度的 70%（.rank-numeral 的 calc(var(--h) * 0.7cqh)）
                font = qt_theme.number_font(max(8, round(EMBLEM * float(plate.get("h", 10)) / 100 * 0.7)))
                font.setBold(True)
                painter.setFont(font)
                center_x = EMBLEM * float(plate.get("x", 50)) / 100
                center_y = EMBLEM * float(plate.get("y", 80)) / 100
                box = QRectF(center_x - 40, center_y - 20, 80, 40)
                pen = QPen(QColor("#FFFFFF"))  # text-shadow 0 0 6px：描一圈白，深底浅底都看得清
                pen.setWidthF(2.5)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(rank["division"]))
            painter.end()
            return
        # 没有铭牌：68×68 的字母徽章，2 像素段位色边框 + 14% 段位色底
        top = (EMBLEM - BADGE) / 2
        box = QRectF(0, top, BADGE, BADGE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_tint(tier, 0.14))
        painter.drawRoundedRect(box, 8, 8)
        pen = QPen(QColor(tier))
        pen.setWidthF(2)
        painter.setPen(pen)
        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 7, 7)
        font = qt_theme.number_font(24)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor(tier)))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(rank.get("badge") or "?"))
        painter.end()


# ---------- RP 走势 ----------

#: `:140` 那个 `aria-label`（`{{ ranges[range_key] if dated else '最近' }} {{ chart.count }} 局的段位分数走势`）
CHART_ARIA = "{0} 局的段位分数走势"
#: `:137` 那个 `<div class="chart-empty">`（侧边栏「全部游戏账号」那一档）
CHART_ALL = "RP 走势按账号分开。在右上角选一个账号查看。"


class RpChart(_Themed, QWidget):
    """RP 走势：面积 + 折线 + 段位分界虚线（线上写段位名）+ 末端圆点

    ⚠ 第 382 轮复查：`_curves.html:8-45` 9 处 aria-hidden="true"——spark svg/spark-none +
    图例 i + svg 折线图 + ytick + curve-end + curve-cross + xaxis。壳里 RpChart 是
    QWidget 手绘 paintEvent（面积/折线/虚线/圆点全画的），没有子控件读屏天然不念——
    aria-hidden 等价，这条是复查。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self._chart = None
        self._all = False  # 全部账号那一档（`:137` 那句 `.chart-empty`）
        self.setMinimumHeight(CHART_MIN_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        #: `:140` 那个 `<svg role="img" aria-label="最近 12 局的段位分数走势">`
        self.setAccessibleName(CHART_ARIA)

    def set_chart(self, chart, all_accounts=False):
        """画图。`all_accounts=True` 是侧边栏「全部游戏账号」那一档 —— 网页那边
        `:137` 换成另一句 `.chart-empty`（「RP 走势按账号分开。在右上角选一个账号查看。」）。"""
        self._chart = chart
        self._all = bool(all_accounts)
        if self._all:
            self.setAccessibleName(CHART_ALL)
        else:
            self.setAccessibleName(CHART_ARIA)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        colors = self.colors()
        chart = self._chart or {}
        # 没有图时（None / 空字典）下面两点凑不齐，走空状态；除法和下标都等这一点过了再说
        points = []
        for pair in str(chart.get("line") or "").split():
            x, _, y = pair.partition(",")
            if y and chart.get("w"):
                points.append(QPointF(float(x) * w / float(chart["w"]), float(y) * h / float(chart["h"])))
        if len(points) < 2:
            self._empty(painter, w, h, colors)
            painter.end()
            return
        # 面积：折线加底边（.chart-area 的 fill-opacity 0.1）
        fill = QColor(colors["accent"])
        fill.setAlphaF(0.1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(QPolygonF([QPointF(0, h)] + points + [QPointF(w, h)]))
        # 分界线（p3 那个蓝、1.5 像素、5 5 虚线）和线上的段位名
        font = qt_theme.font_px(11)
        for line in chart.get("lines") or ():
            y = float(line["y"]) * h / float(chart["h"])
            pen = QPen(QColor(colors["p3_bg"]))
            pen.setWidthF(1.5)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(0, y), QPointF(w, y))
            name = str(line.get("name") or "")
            if name:
                painter.setFont(font)
                metrics = painter.fontMetrics()
                painter.setPen(QPen(QColor(colors["p3_bg"])))
                painter.setBrush(QColor(colors["card"]))  # .chart-mark 用卡片色垫一下，压住虚线
                box = QRectF(0, y - metrics.height() - 1, metrics.horizontalAdvance(name) + 8, metrics.height() + 2)
                painter.drawText(box, int(Qt.AlignmentFlag.AlignVCenter), name)
        # 折线（2.5 像素、圆接圆头）
        pen = QPen(QColor(colors["accent"]))
        pen.setWidthF(2.5)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))
        # 末端圆点（.chart-dot 10 像素）
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["accent"]))
        painter.drawEllipse(points[-1], 5, 5)
        painter.end()

    def _empty(self, painter, w, h, colors):
        """至少要有 2 局带段位的数据才能画（`.chart-empty`：虚线框 + 居中一句）。"""
        pen = QPen(QColor(colors["dashed"]))
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 6, 6)
        painter.setFont(qt_theme.font_px(13))
        painter.setPen(QPen(QColor(colors["muted"])))
        #: 网页 `:137` 那一句是 `all` 那一档的空态，和「局数不够」那一句不是一句
        text = CHART_ALL if self._all else "至少要有 2 局带段位的数据才能画走势图"
        painter.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, text)
        #: `:140` 那个 aria-label 带上局数（「最近 12 局的段位分数走势」）
        chart = self._chart or {}
        if chart.get("count") is not None:
            self.setAccessibleName(CHART_ARIA.replace("最近", str(chart["count"])))


def account_shape(accounts, account_id, names):
    """`panel_common.account_view()` 那一份在壳里的等价物（`qt_model.account_shape`）：取数函数只认
    `all` / `current` / `names` / `account_id` 这四个键，拼一个同形状的出来就能直接用网页那份取数。"""
    return qt_model.account_shape(accounts, account_id, names)


def chart_foot(chart, dated):
    """走势图下面那三格：左边第一局（不写时间时是"N 局前"）、中间"虚线 = 段位分界线"、右边最后一局。"""
    if not chart:
        return "", "", ""
    left = (chart.get("first_at") if dated else None) or f"{chart['count'] - 1} 局前"
    middle = "虚线 = 段位分界线" if chart.get("lines") else ""
    right = (chart.get("last_at") if dated else None) or "最近一局"
    return left, middle, right


# ---------- 最近对局的五行 ----------


class RecentRow(_Themed, QWidget):
    """一行最近对局：名次徽章、传奇和地图、击杀/助攻/击倒、伤害、RP。点一下跳到战绩页那一局。"""

    clicked = Signal(str)

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoRecentRow")
        self._row = None
        self._hover = False
        self.setMouseTracking(True)
        # ⑫ 假按钮那一族：整行可点，但它是个 QWidget —— Tab 走不到、读屏念不出、
        # `--click` 那颗扫描也点不着。`name` 跟着 `set_row` 那一行的字走
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("最近对局")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 12, 0, 12)  # .recent-row { padding: 12px 0 }
        box.setSpacing(16)
        self.badge = QLabel()
        self.badge.setObjectName("evoBadge")
        self.badge.setFixedWidth(44)
        self.badge.setFixedHeight(22)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFont(qt_theme.number_font(12))
        box.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("evoRecentTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.sub = QLabel()
        self.sub.setProperty("muted", True)
        self.sub.setObjectName("evoRecentSub")
        main.addWidget(self.title)
        main.addWidget(self.sub)
        # `.recent-title legend-label`（`overview.html:204`）：标题前面一个 18 像素的小头像，
        # `inline-flex; gap: 6px`。头像跟第一行对齐（下面那行小字不跟着往下推）
        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(6)
        self.icon = LegendIcon()
        mid.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        mid.addLayout(main, 1)
        box.addLayout(mid, 1)
        self.kda = self._num_column(box, "击杀/助攻/击倒")
        self.damage = self._num_column(box, "伤害")
        self.rp = QLabel()
        self.rp.setObjectName("evoRecentRp")
        self.rp.setFont(qt_theme.number_font(14))
        self.rp.setFixedWidth(56)
        self.rp.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.rp, 0, Qt.AlignmentFlag.AlignTop)

    def _num_column(self, box, label):
        """右边那种"上面一个数、下面一行小字"的列。"""
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        value = QLabel()
        value.setObjectName("evoRecentNum")
        value.setFont(qt_theme.number_font(14))
        value.setAlignment(Qt.AlignmentFlag.AlignRight)
        cap = QLabel(label)
        cap.setProperty("muted", True)
        cap.setObjectName("evoRecentSub")
        cap.setAlignment(Qt.AlignmentFlag.AlignRight)
        #: ⚠ 第 123 轮：这两格原来是 Preferred —— 那一行小字（「击杀/助攻/击倒」84 像素、
        #: 「伤害」24）把 `RecentRow` 的最小宽顶到 576，整页最小宽跟着 1116，窗口压到 1052
        #: 以下就冻住（`QScrollArea` 视口夹住、右边裁掉）。网页那边 `.recent-row` 是 grid：
        #: `auto 1fr auto auto 56px`（`style_overview.css:70`）—— **标题那一格是 `1fr`、
        #: 数那一族是 `auto`**，挤的是标题。
        #: ⚠ 第一版我给这两格也上了 `Ignored`，抓图 900 那一档核出来「0/0/0」和「伤害」
        #: 两列直接没了（布局按 0 分空间）—— `Minimum` 才是「保住 sizeHint、别人让」：
        #: 标题那格已经是 `Ignored` + stretch 1，它先被挤
        for widget in (value, cap):
            widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        column.addWidget(value)
        column.addWidget(cap)
        box.addLayout(column, 0)  # addLayout 只吃 stretch，对齐在标签自己身上
        return value

    def set_row(self, row):
        self._row = row
        self.icon.set_legend(row.get("legend"))
        self.title.setText(str(row.get("title") or ""))
        self.setAccessibleName(str(row.get("title") or "最近对局") + " · 回车跳到那一局")
        self.sub.setText(str(row.get("subtitle") or ""))
        self.badge.setText(str(row.get("placement") or "—"))
        self.kda.setText(str(row.get("kda") or "—"))
        self.damage.setText(str(row.get("damage") or "—"))
        self.rp.setText(str(row.get("rp") or "—"))
        self.apply_theme()

    def apply_theme(self):
        """徽章的底色和字色、RP 的正负色跟着主题走。"""
        row = self._row
        if not row:
            return
        colors = self.colors()
        tier = str(row.get("badge") or "p-none")  # view() 给的已经是 p1 / p2 / p3 / p4 / p-none
        if tier == "p-none":
            bg, fg = colors["inset"], colors["muted"]
        else:
            bg, fg = colors[f"{tier}_bg"], colors[f"{tier}_fg"]
        self.badge.setStyleSheet(  # 一行一个颜色，QSS 里按行选不了
            f"background: {bg}; color: {fg}; border-radius: 4px; font-weight: 700;")
        rp_color = {"good": colors["good"], "bad": colors["bad"]}.get(str(row.get("rp_class")), colors["muted"])
        self.rp.setStyleSheet(f"color: {rp_color};")
        self._title_color = colors["text"]
        self.title.setStyleSheet(f"color: {colors['text']};")
        self._underline()

    def _underline(self):
        #: 网页 `.recent-row:hover .recent-title { text-decoration: underline }`。
        #: ⚠ 第 180 轮从 font.setUnderline 换成 stylesheet 的 text-decoration：
        #: 探针查 hover 像素时发现两条路都能画出来（老路没坏——先前「被 QSS 吞了」
        #: 是 show() 触发 enterEvent 的探针污染假象），但 stylesheet 这条路
        #: 不依赖 hover 状态就能用像素验证；真机主路是 qt_theme 里那条
        #: `#evoRecentRow:hover #evoRecentTitle` QSS 规则，网页选择器同构。
        base = getattr(self, "_title_color", "#ECEEF2")
        ss = f"color: {base};"
        if self._hover:
            ss += " text-decoration: underline;"
        self.title.setStyleSheet(ss)

    def enterEvent(self, event):
        self._hover = True
        self._underline()

    def leaveEvent(self, event):
        self._hover = False
        self._underline()

    def mousePressEvent(self, event):
        if self._row and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(str(self._row.get("id")))

    def keyPressEvent(self, event):
        """回车和空格跟鼠标点一下一样（`qt_tools.ToolCard` 那个约定）。"""
        if self._row and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(str(self._row.get("id")))
            return
        QWidget.keyPressEvent(self, event)


# ---------- 传奇表现 ----------


class StackedBar(_Themed, QWidget):
    """按名次分段的一根横条（`.bar.stacked`：圆头、10 像素高，最宽的那条占 100%）。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setFixedHeight(10)
        self._segments = []

    def set_segments(self, segments):
        self._segments = list(segments)
        self.update()

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF as R
        from PySide6.QtGui import QPainterPath

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        path = QPainterPath()
        path.addRoundedRect(R(0, 0, w, h), h / 2, h / 2)
        painter.fillPath(path, QColor(self.colors()["row_border"]))
        painter.setClipPath(path)
        x = 0.0
        for css, percent in self._segments:
            width = w * float(percent) / 100
            painter.fillRect(R(x, 0, width, h),
                             QColor(self.colors()[SEG_COLOR.get(css, "seg_other")]))
            x += width
        painter.end()


class LegendCard(_Themed, QFrame):
    """传奇表现：用得最多的几个传奇（外加"其他"），每个一行名字 + 局数 + 一条分段横条，下面一行图例。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)  # .rank-card / .legend-card { padding: 24px }
        box.setSpacing(16)
        self.head = QLabel("传奇表现")
        self.head.setObjectName("evoCardHead")
        box.addWidget(self.head)
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(18)  # .legend-list { gap: 18px }
        box.addLayout(self.list, 1)
        self.key = QLabel()
        self.key.setObjectName("evoLegendKey")
        box.addWidget(self.key)

    def set_bars(self, bars, range_label):
        self.head.setText(f"传奇表现 · {range_label}")
        while self.list.count():  # 换范围重画：旧的连控件一起清掉
            item = self.list.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        if not bars:
            self.setVisible(False)
            return
        self.setVisible(True)
        for bar in bars:
            line = QVBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(6)  # .legend-label { gap: 6px }
            # `.legend-name legend-label`（`overview.html:232`）：名字前面那个小头像。
            # 「其他」那一档 `bars[i]["icon"]` 是 None → 查不到图，占位照留
            icon = LegendIcon()
            icon.set_legend(bar["name"], "muted" if bar.get("other") else "text")
            top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
            name = QLabel(str(bar["name"]))
            name.setObjectName("evoLegendName")
            top.addWidget(name)
            top.addStretch(1)  # 名字靠左、局数和均伤靠右（网页 .legend-head 是 space-between）
            right = QLabel(f"{bar['games']} 局" +
                           (f" · 均伤 {bar['avg_damage']}" if bar.get("avg_damage") else ""))
            right.setProperty("muted", True)
            top.addWidget(right)
            line.addLayout(top)
            stripe = StackedBar()
            stripe.set_theme(self._theme)
            stripe.set_segments(bar.get("segments") or ())
            #: ⚠ 第 215 轮：`_stats_cells.html:25` 那个 `role="img"` 的堆叠条——
            #: 网页 aria-label 是 spread（「冠军 2 局，亚军 5 局」那种）；壳里每行
            #: 图例自带 name + games，给 stripe 一句等价说明
            stripe.setAccessibleName(f"{bar['name']} {bar['games']} 局")
            line.addWidget(stripe)
            self.list.addLayout(line)
        self.key.setText("　".join(("■ 冠军", "■ 第 2–3", "■ 第 4–10", "■ 其余")))
        self.apply_theme()

    def apply_theme(self):
        self.head.setStyleSheet(f"color: {self.colors()['text']};")
        self.key.setStyleSheet(f"color: {self.colors()['muted']};")


# ---------- 顶部提示条和「有待确认」横幅 ----------

#: 三个提示条和横幅用的同一个三角感叹号（`base.html` / `overview.html` 里那段 path）
WARN_ICON = '<path d="M12 3 L22 20 L2 20 Z"/><path d="M12 10 L12 14"/><path d="M12 17 L12 17.5"/>'


class ScreenAlert(_Themed, QFrame):
    """顶部提示条：左边一个三角、右边标题加正文。程序文件夹、Apex 在副屏、Apex 窗口模式三条同一个样式
    （`.screen-alert`：4 像素左边框、warn 那三个色）。没有"知道了"——挪回去之前一直记不到。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoAlert")
        box = QHBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)  # .screen-alert { padding: 14px 18px }
        box.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(ICON_SIZE, ICON_SIZE)
        box.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)  # .screen-alert-text { margin-top: 4px }
        self.title = QLabel()
        self.title.setObjectName("evoAlertTitle")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setObjectName("evoAlertText")
        self.text.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.text)
        box.addLayout(col, 1)
        self.setVisible(False)

    def set_alert(self, title, text):
        self.title.setText(title)
        self.text.setText(text)
        self.apply_theme()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['warn_text']};")
        self.text.setStyleSheet(f"color: {colors['warn_text']};")
        self.icon.setPixmap(qt_theme.svg_pixmap(WARN_ICON, colors["warn_text"], ICON_SIZE))
        self.setVisible(self.title.text() != "")


class ReviewBanner(_Themed, QFrame):
    """「有 N 局识别结果不确定，需要你确认」：点一下切到战绩页、只看待确认那些。

    ⚠ 第 433 轮复查：`_stats_banner.html:8` 1 处 aria-hidden="true"——横幅左边那个 18×18
    的警告图标 svg（banner-warn 内部，旁边就写着「有 N 局…」那行字）。壳里那批是 QLabel
    文字顶着（self.text）+「去确认 →」那格 QLabel——读屏念横幅文字，图标 svg 天然不念
    （aria-hidden 等价，这条是复查）。
    """

    clicked = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoReview")
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⑫ 假按钮那一项抓的：整条横幅可点，但它是 QFrame —— Tab 走不到、读屏念不出。
        # 名字跟着文字走，`set_data` 那边填完 text 顺手 `setAccessibleName`。
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box = QHBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)  # .banner-warn { padding: 12px 16px }
        box.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        box.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignCenter)
        self.text = QLabel()
        self.text.setObjectName("evoReviewText")
        #: ⚠ 第 123 轮（agent-3 交账那条线）：`_stats_banner.html:6` 中间那个
        #: `<span class="grow">` 自己折（flex 的 grow 那一格），不开 wordWrap 的话
        #: 这一条的最小宽 = 整句一行 —— `qt_stats_small` 那个同名的收了（330 → 138），
        #: **这个是同名同类另一个类**，一样没开
        self.text.setWordWrap(True)
        box.addWidget(self.text, 1)
        self.go = QLabel("去确认 →")
        self.go.setObjectName("evoReviewGo")
        box.addWidget(self.go, 0, Qt.AlignmentFlag.AlignCenter)
        self.setVisible(False)

    def set_count(self, count):
        """0 局就收起（网页是 `{% if review_count %}`）。"""
        self.text.setText(f"有 {count:,} 局识别结果不确定，需要你确认" if count else "")
        # 读屏念的就是这一句（⑫ 假按钮那一项：它是 QFrame 不是按钮，没有 accessibleName）
        self.setAccessibleName(self.text.text())
        self.apply_theme()

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['warn_text']};")
        self.go.setStyleSheet(f"color: {colors['warn_text']}; font-weight: 600;")
        self.icon.setPixmap(qt_theme.svg_pixmap(WARN_ICON, colors["warn_text"], 18))
        self.setVisible(self.text.text() != "")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isVisible():
            self.clicked.emit()

    def keyPressEvent(self, event):
        """回车空格跳去战绩页（⑫ 假按钮那一项抓的：这条横幅只有鼠标能按）。"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.isVisible():
                self.clicked.emit()
                return
        QWidget.keyPressEvent(self, event)


# ---------- 当前地图 ----------


class MapSlot(_Themed, QFrame):
    """一个模式一格：模式名、现在的地图（轮换模式是玩法 + 地图）、还剩多久、下一张和换图的时刻。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoMapsSlot")
        self.setMinimumHeight(153)  # .maps-slot { min-height: 153px }
        self._end = None
        self._next_end = None
        self._next_title = None
        self._has_map = False
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)  # .maps-slot { padding: 14px 16px }
        box.setSpacing(2)
        self.name = QLabel()
        self.name.setProperty("muted", True)
        self.name.setObjectName("evoMapsName")
        self.title = QLabel()
        self.title.setObjectName("evoMapsTitle")
        self.title.setWordWrap(True)
        self.sub = QLabel()
        self.sub.setProperty("muted", True)
        self.sub.setObjectName("evoMapsSub")
        self.left = QLabel()
        self.left.setProperty("muted", True)
        self.left.setObjectName("evoMapsLeft")
        self.next = QLabel()
        self.next.setProperty("muted", True)
        self.next.setObjectName("evoMapsNext")
        self.next.setWordWrap(True)
        box.addWidget(self.name)
        box.addWidget(self.title)
        box.addWidget(self.sub)
        box.addWidget(self.left)
        box.addWidget(self.next)
        box.addStretch(1)

    def set_mode(self, mode, fetch=False, error=None):
        self._end = mode.get("end")
        #: 第 135 轮：到点挪下一张要用（网页 `slot.dataset.nextEnd` / `.next`，
        #: `map_rotation.view()` 的 `next_end` / `next` 两格）
        self._next_end = mode.get("next_end")
        self._next_title = mode.get("next")
        self._has_map = bool(mode.get("title"))  # 这一格有没有地图（守卫用它，不用 isVisible：卡收起时也是 False）
        self.name.setText(str(mode.get("name") or ""))
        has_map = self._has_map
        self.title.setText(str(mode["title"]) if has_map else "—")
        self.sub.setVisible(has_map and bool(mode.get("sub")))
        self.sub.setText(str(mode.get("sub") or ""))
        self.left.setVisible(has_map)
        if has_map:
            # 轮换模式那一格写「下一场」，另两格写「下一张」
            prefix = "下一场" if mode.get("key") == "mixtape" else "下一张"
            # at 是 view() 用 at_text() 算好的文本（"20:00"、"明天 03:00"），不是秒，别再算一遍
            self.next.setText(f"{prefix}：{mode.get('next') or '—'}" +
                              (f"（{mode['at']}）" if mode.get("at") else ""))
        else:
            # 这一格还没有数据：下载中就写"正在获取…"，下不来说原因（_maps.html 的 else 分支）
            self.next.setText("正在获取…" if fetch and not error else "暂时没有这个模式的数据")
        self.tick(time.time())
        self.apply_theme()

    def tick(self, now):
        """还剩多久：网页上每秒走，这里也一样（`map_rotation.left_text` 那个格式）。
        第 135 轮：到点了还接着挪一张（网页 `overview.html:463-473`——到点把下一张挪上来、
        副行摘掉、「下一张」写省略号、结束时刻换成下一张的），挪没挪告诉调用方
        （网页那边 `due = true` 收尾会再 POST 一次刷新，壳里是 `maps_rotated` 信号）。"""
        moved = False
        if self._end and self._has_map:
            left = float(self._end) - now
            self.left.setText("还剩 " + (map_rotation.left_text(left) if left > 0 else "00:00"))
            if left <= 0 and self._next_end and self._next_title:
                self.title.setText(str(self._next_title))
                self._has_map = True
                self.sub.setVisible(False)
                self.next.setText("…")
                self._end = float(self._next_end)
                self._next_end = None
                moved = True
        return moved

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")


class MapsCard(_Themed, QFrame):
    """当前地图：匹配 / 排位 / 轮换模式各一格。还没问过就只显示（隐私说明承诺过
    新的联网功能先问）。整张卡片由网页那边 POST 到 `map_answer`、数据由
    `map_rotation.fetch()`。48 小时时间表那个对话框下一轮搬。

    ⚠ 第 486 轮复查（P2 aria-label 面）：`_stats_maps.html` 0 条 aria-label（aria-labelledby
    顶着 + 表格 th scope=row 顶着）——壳侧 MapsCard 标题 QLabel + QTableWidget 顶着，
    读屏念标题和行头（aria-label 等价）。
    """

    maps_answered = Signal(str)  # 显示 = "1"、不用了 = "0"
    sched_open = Signal()  # 48 小时时间表（下一轮）
    #: 第 135 轮：有格到点挪了下一张（网页 `due = true` 那一档）——宿主收着再下一趟
    maps_rotated = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoMapsCard")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # 内边距交给 QSS 的 QFrame#evoMapsCard { padding: 24px }，这份别叠一遍
        box.setSpacing(16)
        head = QHBoxLayout()
        head.setSpacing(12)  # `.card-head` 那一族 gap 12（`style_overview.css:11-12`：格间 12 / 下间距 16）—— 第 124 轮按 CSS 走，壳里自己拍的 8 改了
        self.head = QLabel("当前地图")
        self.head.setObjectName("evoCardHead")
        head.addWidget(self.head)
        head.addStretch(1)
        self.sched = QPushButton("48 小时时间表")
        self.sched.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.sched.setProperty("_evo_hand_cursor", True)
        self.sched.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sched.setVisible(False)  # 有时间表才显示（网页是 maps.schedule 有才画）
        self.sched.clicked.connect(self.sched_open.emit)
        head.addWidget(self.sched)
        box.addLayout(head)

        # 「要不要联网」那一问（maps.ask）
        ask = QVBoxLayout()
        ask.setContentsMargins(0, 0, 0, 0)
        ask.setSpacing(14)
        self.ask_text = QLabel("显示匹配、排位、轮换模式现在的地图和倒计时？需要联网下载地图轮换，不发送任何战绩。")
        self.ask_text.setProperty("muted", True)
        self.ask_text.setWordWrap(True)
        ask.addWidget(self.ask_text)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.yes = QPushButton("显示")
        self.yes.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.yes.setProperty("_evo_hand_cursor", True)
        self.yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.yes.clicked.connect(lambda: self.maps_answered.emit("1"))
        self.no = QPushButton("不用了")
        self.no.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.no.setProperty("_evo_hand_cursor", True)
        self.no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.no.clicked.connect(lambda: self.maps_answered.emit("0"))
        self.foot = QLabel("以后可以在设置页更改")
        self.foot.setProperty("muted", True)
        self.foot.setObjectName("evoMapsAskFoot")
        row.addWidget(self.yes)
        row.addWidget(self.no)
        row.addWidget(self.foot)
        row.addStretch(1)
        ask.addLayout(row)
        self.ask = QWidget()
        self.ask.setObjectName("evoMapsAsk")  # 容器也要一个：QWidget 那条 QSS 给每个控件都涂了底色
        self.ask.setLayout(ask)
        box.addWidget(self.ask)

        self.row = QHBoxLayout()
        self.row.setSpacing(12)  # .maps-row { gap: 12px }
        self.slots = []
        for _ in range(3):
            slot = MapSlot()
            slot.set_theme(self._theme)
            self.slots.append(slot)
            self.row.addWidget(slot, 1)
        self.grid = QWidget()
        self.grid.setObjectName("evoMapsGrid")  # 同上：三格那一行也是容器
        self.grid.setLayout(self.row)
        box.addWidget(self.grid)
        self.grid.setVisible(False)

        self.error = QLabel()
        self.error.setProperty("muted", True)
        self.error.setObjectName("evoMapsError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("地图错误")
        self.error.setWordWrap(True)
        box.addWidget(self.error)
        self.error.setVisible(False)
        self._maps = None
        self._fetch = False
        self._error = None

    def set_maps(self, maps, error=None):
        self._maps = maps
        asking = bool(maps.get("ask"))
        self.ask.setVisible(asking)
        self.grid.setVisible(not asking)
        self.sched.setVisible(bool(maps.get("schedule")))
        self._fetch = bool(maps.get("fetch"))
        self._error = error
        if not asking:
            for slot, mode in zip(self.slots, maps.get("modes") or ()):
                slot.set_mode(mode, self._fetch, error)
            for slot in self.slots[len(maps.get("modes") or ()) :]:
                slot.setVisible(False)
        self.error.setVisible(bool(error))
        self.error.setText(f"没取到最新的地图轮换：{error}。过一会儿会自动再试" if error else "")
        self.apply_theme()

    def tick(self, now):
        moved = False
        if self._maps and not self._maps.get("ask"):
            for slot in self.slots:
                moved = slot.tick(now) or moved
        if moved:
            self.maps_rotated.emit()

    def apply_theme(self):
        self.head.setStyleSheet(f"color: {self.colors()['text']};")
        self.foot.setStyleSheet(f"color: {self.colors()['muted']};")


# ---------- 赛季倒计时 ----------


class ProgressTrack(_Themed, QWidget):
    """6 像素高的圆头进度条：track 是 row_border 色，fill 是 p3 色（`.season-cd-track`）。

    ⚠ 第 487 轮复查（P2 aria-label 面）：`_season_countdown.html:29` 1 条 aria-label——
    role="progressbar"（aria-label = N 进度 → :1143 setAccessibleDescription「进度条，42%」
    顶着，369 轮已收）——壳侧 accessibleDescription 顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setFixedHeight(6)
        self._pct = 0
        self._fill = QWidget(self)
        self._fill.setObjectName("evoCdFill")

    def set_pct(self, pct):
        self._pct = max(0, min(100, int(pct)))
        #: ⚠ 第 369 轮复查：`_season_countdown.html:29` role="progressbar" aria-valuenow
        #: ——网页读屏念「进度条，42%」。壳里 ProgressTrack 是手绘 6px 圆头条（_pct 画 fill），
        #: 补 accessibleDescription 报百分比（valuenow 等价，248/309 同族，这条是复查）
        self.setAccessibleDescription(f"进度条，{self._pct}%")
        self._fill.setGeometry(0, 0, round(self.width() * self._pct / 100), self.height())
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fill.setGeometry(0, 0, round(self.width() * self._pct / 100), self.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, float(self.width()), float(self.height())), 3, 3)
        painter.fillPath(path, QColor(self.colors()["row_border"]))
        painter.end()

    def apply_theme(self):
        colors = self.colors()
        self._fill.setStyleSheet(f"background: {colors['p3_bg']}; border-radius: 3px;")
        self.update()


class SeasonSlot(_Themed, QFrame):
    """赛季倒计时的一格：名字 + 徽章（预计 / 第 2 赛段 / 已结束）、还剩多久、进度条和百分比、结束时刻、误差提示。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoCdSlot")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)  # .season-cd-slot { padding: 12px 14px }
        box.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.name = QLabel()
        self.name.setProperty("muted", True)
        self.name.setObjectName("evoCdName")
        self.badge = QLabel()
        self.badge.setObjectName("evoCdBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.name, 1)
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(top)

        left = QHBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(6)
        self.prefix = QLabel("还剩")
        self.prefix.setProperty("muted", True)
        self.prefix.setObjectName("evoCdPrefix")
        self.value = QLabel()
        self.value.setObjectName("evoCdValue")
        self.value.setFont(qt_theme.number_font(20))
        left.addWidget(self.prefix, 0, Qt.AlignmentFlag.AlignBottom)
        left.addWidget(self.value, 0, Qt.AlignmentFlag.AlignBottom)
        left.addStretch(1)
        box.addLayout(left)

        prog = QHBoxLayout()
        prog.setContentsMargins(0, 0, 0, 0)
        prog.setSpacing(10)
        self.track = ProgressTrack()
        self.track.set_theme(self._theme)
        self.pct = QLabel()
        self.pct.setObjectName("evoCdPct")
        self.pct.setFixedWidth(34)
        self.pct.setAlignment(Qt.AlignmentFlag.AlignRight)
        prog.addWidget(self.track, 1)
        prog.addWidget(self.pct)
        box.addLayout(prog)

        self.at = QLabel()
        self.at.setProperty("muted", True)
        self.at.setObjectName("evoCdMeta")
        self.note = QLabel()
        self.note.setObjectName("evoCdNote")
        self.note.setWordWrap(True)
        box.addWidget(self.at)
        box.addWidget(self.note)
        box.addStretch(1)

    def set_slot(self, slot):
        """喂 seasons.countdown_card 的一格；到点自动切下一段、写"已结束"由 tick 负责。"""
        self.name.setText(str(slot.get("name") or ""))
        self._badge(slot)
        self.note.setText(str(slot.get("note") or ""))
        self.tick(slot)

    def _badge(self, slot):
        self.badge.setText(str(slot.get("badge") or ""))
        colors = self.colors()
        kind = str(slot.get("badge_kind") or "")
        palette = {"warn": (colors["warn_text"], colors["warn_bg"], colors["warn_border"]),
                   "info": (colors["info_text"], colors["info_bg"], colors["info_border"]),
                   "accent": (colors["accent"], colors["card"], colors["border"]),
                   "muted": (colors["muted"], colors["inset"], colors["border"])}
        fg, bg, border = palette.get(kind, (colors["muted"], "transparent", colors["border"]))
        self.badge.setStyleSheet(
            f"color: {fg}; background: {bg}; border: 1px solid {border}; border-radius: 999px; padding: 1px 8px;")

    def tick(self, slot):
        """还剩多久、走到百分之几、什么时候结束：全部用 seasons 那几个函数，不自己拼格式。"""
        ended = bool(slot.get("ended"))
        self.prefix.setVisible(not ended)
        self.value.setText(str(slot.get("left") or ""))
        self.pct.setText(f"{slot.get('pct', 0)}%")
        self.track.set_pct(slot.get("pct", 0))
        self.at.setText(str(slot.get("end_text") or "") + (" 已结束" if ended else " 结束"))
        self.note.setVisible(not ended and bool(self.note.text()))
        self._badge(slot)
        colors = self.colors()
        self.value.setStyleSheet(f"color: {colors['text']};")

    def apply_theme(self):
        self.track.apply_theme()
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['muted']};")
        self.prefix.setStyleSheet(f"color: {colors['muted']};")
        self.at.setStyleSheet(f"color: {colors['muted']};")
        self.note.setStyleSheet(f"color: {colors['thanks']};")
        self.value.setStyleSheet(f"color: {colors['text']};")


class SeasonCard(_Themed, QFrame):
    """赛季倒计时：排位赛段和整个赛季各一格。纯离线读 config/seasons.json；设置页「常规」里能关。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoSeasonCard")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # 内边距交给 QSS 的 QFrame#evoSeasonCard { padding: 24px }，这份别叠一遍
        box.setSpacing(16)
        head = QHBoxLayout()
        head.setSpacing(12)  # `.card-head` 那一族 gap 12（`style_overview.css:11-12`：格间 12 / 下间距 16）—— 第 124 轮按 CSS 走，壳里自己拍的 8 改了
        self.head = QLabel("赛季")
        self.head.setObjectName("evoCardHead")
        head.addWidget(self.head)
        head.addStretch(1)
        self.starts = QLabel()
        self.starts.setProperty("muted", True)
        self.starts.setObjectName("evoCdStarts")
        head.addWidget(self.starts)
        box.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(12)  # .season-cd-row { gap: 12px }
        self.slots = []
        for _ in range(2):
            slot = SeasonSlot()
            slot.set_theme(self._theme)
            self.slots.append(slot)
            row.addWidget(slot, 1)
        box.addLayout(row)
        self.setVisible(False)

    def set_card(self, card):
        """`seasons.countdown_card()` 的那一坨；没配结束时间时网页整张卡不画，这边也收起。"""
        if not card:
            self.setVisible(False)
            return
        self.setVisible(True)
        self.head.setText(str(card["label"]))
        self.starts.setText(f"{card['start_text']} 开赛")
        for slot, data in zip(self.slots, card.get("slots") or ()):
            slot.set_slot(data)
        for slot in self.slots[len(card.get("slots") or ()) :]:
            slot.setVisible(False)
        self.apply_theme()

    def tick(self, now=None):
        """每秒走：重算一遍（`seasons.countdown_card()` 是纯 CPU，SEASONS 和 meta 都在内存里）。"""
        if self.isVisible():
            self.set_card(seasons.countdown_card())

    def apply_theme(self):
        self.head.setStyleSheet(f"color: {self.colors()['text']};")
        self.starts.setStyleSheet(f"color: {self.colors()['muted']};")
        for slot in self.slots:
            slot.apply_theme()


# ---------- 六维图 ----------


class KeyLine(_Themed, QWidget):
    """图例里那一小段线（18 像素宽）：you = 2 像素实线、avg = 2 像素虚线、top = 1 像素细虚线。
    三种都是画出来的（QFrame 的 border-top 只有一两像素高，画不出虚线）。"""

    def __init__(self, kind="you", parent=None):
        super().__init__(parent)
        self.setObjectName("evoRadarKeyLine")
        self._kind = kind
        self.setFixedWidth(18)
        self.setFixedHeight(8)

    def sizeHint(self):
        return QSize(18, 8)

    def paintEvent(self, event):
        colors = self.colors()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            middle = self.height() / 2.0
            if self._kind == "top":
                pen = QPen(QColor(colors["dashed"]))
                pen.setWidthF(1)
                pen.setDashPattern([2.0, 2.0])
            elif self._kind == "avg":
                pen = QPen(QColor(colors.get("radar_avg") or RADAR_AVG.get(self._theme, "#4691F5")))
                pen.setWidthF(2)
                pen.setDashPattern([4.0, 3.0])
            else:
                pen = QPen(QColor(colors.get("radar_you") or RADAR_YOU.get(self._theme, "#F25555")))
                pen.setWidthF(2)
            painter.setPen(pen)
            painter.drawLine(0, middle, self.width(), middle)

    def apply_theme(self):
        self.update()


def _poly(points):
    """`radar._points()` 那种 "120.0,10.0 206.6,60.0 …" → QPolygonF（viewBox 240×220 的坐标）。"""
    poly = QPolygonF()
    for pair in str(points).split():
        x, _, y = pair.partition(",")
        try:
            poly.append(QPointF(float(x), float(y)))
        except ValueError:
            continue
    return poly


class RadarLabel(_Themed, QWidget):
    """六维图顶点旁边那两行字：项目名（12 muted）和你这一项的值（15）。
    网页是绝对定位的 span（left / top 百分比 + side 决定往哪边靠），壳里叠在图上自己摆。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoRadarLabel")
        self._left = 50.0
        self._top = 50.0
        self._side = "top"
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(1)  # .radar-label { gap: 1px }
        self.name = QLabel()
        self.name.setObjectName("evoRadarName")
        self.value = QLabel()
        self.value.setObjectName("evoRadarValue")
        box.addWidget(self.name)
        box.addWidget(self.value)

    def set_axis(self, axis):
        """一个轴：名字、你的值、还有摆在哪儿（left / top 是百分比，side 是 top/bottom/left/right）。"""
        self._left = float(axis.get("left") or 50)
        self._top = float(axis.get("top_pct") or 50)
        self._side = str(axis.get("side") or "top")
        self.name.setText(str(axis.get("label") or ""))
        self.value.setText(str(axis.get("you") or "—"))
        # 悬停提示：完整名字 + 你 / 平均 / 前 5%（网页是 title）
        self.setToolTip(f"{axis.get('full_label') or ''}：你 {axis.get('you') or '—'}"
                        f" · 平均 {axis.get('avg') or '—'} · 前 5% {axis.get('top') or '—'}")

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['muted']};")
        self.value.setStyleSheet(f"color: {colors['text']};")


class RadarPlot(_Themed, QWidget):
    """六维图那张图：四圈（最外一圈虚线）、六根辐条、同分段的平均（虚线）、你（半透明填充 + 六个圆点）。
    网页是 SVG（viewBox 240×220），壳里用 QPainter 按同一个 viewBox 等比缩放画。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoRadarPlot")
        self._view = {}
        self._rings = ()
        self._spokes = ()
        self._avg = ""
        self._you = ""
        self._dots = ()
        self.labels = []
        self.setFixedWidth(RADAR_PLOT_W)
        self.setFixedHeight(RADAR_PLOT_H)
        self.setMinimumSize(RADAR_PLOT_W, RADAR_PLOT_H)

    def set_view(self, view):
        """radar.view() 的那一坨。少于 3 项读得到的不画你的形状（view 给的 you_points 是 None）。"""
        self._rings = tuple(view.get("rings") or ())
        self._spokes = tuple(view.get("spokes") or ())
        self._avg = str(view.get("avg_points") or "")
        self._you = str(view.get("you_points") or "")
        self._dots = tuple(view.get("you_dots") or ())
        self._view = view
        self.update()

    def set_axes(self, axes):
        """六个标签（叠在图上）：项目名 + 你的值，位置照 axis 的 left / top_pct。"""
        while len(self.labels) < len(axes):
            # parent 是这张图（六个标签叠在图上按百分比摆位；不传 parent 就飘成六个独立窗口）
            label = RadarLabel(self)
            label.set_theme(self._theme)
            self.labels.append(label)
        for label, axis in zip(self.labels, axes):
            label.setVisible(True)
            label.set_axis(axis)
        for label in self.labels[len(axes):]:
            label.setVisible(False)
        self.place()

    def place(self):
        """标签摆位：side 决定往哪边靠（网页是 translate 的四个组合）。

        ⚠ 第 84 轮：先 `resize` 再摆。这六个标签是**叠在图上**的子控件、父级没有 layout，
        谁也不给它们尺寸 —— 原来只拿 `sizeHint()` 算坐标、自己从不 resize，六个标签停在
        父级给的 (0,0) 上，`RadarPlot` 又按 `RADAR_PLOT_W×H` 画满，于是每个标签只剩
        一个多字的宽：**「场均伤害」只剩「伤」、值「1,622」只剩「1」**，截图上就是六个
        孤零零的单字加一个数字（第 84 轮九页真窗口截图看出来的，控件数一切正常）。
        """
        w, h = self.width(), self.height()
        for label in self.labels:
            size = label.sizeHint()
            if label.width() != size.width() or label.height() != size.height():
                label.resize(size)
            x = w * label._left / 100.0
            y = h * label._top / 100.0
            if label._side == "top":
                label.move(int(x - size.width() / 2), int(y - size.height()))
            elif label._side == "bottom":
                label.move(int(x - size.width() / 2), int(y))
            elif label._side == "right":
                label.move(int(x), int(y - size.height() / 2))
            else:
                label.move(int(x - size.width()), int(y - size.height() / 2))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()

    def paintEvent(self, event):
        if not self._rings:
            return
        colors = self.colors()
        you = colors.get("radar_you") or RADAR_YOU.get(self._theme, "#F25555")
        avg = colors.get("radar_avg") or RADAR_AVG.get(self._theme, "#4691F5")
        scale = min(self.width() / 240.0, self.height() / 220.0)
        offset_x = (self.width() - 240 * scale) / 2.0
        offset_y = (self.height() - 220 * scale) / 2.0
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            def move(x, y):
                return QPointF(offset_x + float(x) * scale, offset_y + float(y) * scale)

            for index, ring in enumerate(self._rings):
                pen = QPen(QColor(colors["dashed"] if index == len(self._rings) - 1 else colors["row_border"]))
                pen.setWidthF(scale)
                if index == len(self._rings) - 1:
                    pen.setDashPattern([3 * scale, 3 * scale])  # .radar-ring.outer 是 var(--dashed)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(QPolygonF([move(*[float(v) for v in pair.split(",")])
                                              for pair in str(ring).split()]))
            for x, y in self._spokes:
                pen = QPen(QColor(colors["row_border"]))
                pen.setWidthF(scale)
                painter.setPen(pen)
                painter.drawLine(move(120, 110), move(x, y))
            if self._avg:
                pen = QPen(QColor(avg))
                pen.setWidthF(2 * scale)
                pen.setDashPattern([5 * scale, 4 * scale])  # .radar-avg { dasharray: 5 4 }
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(_scaled(_poly(self._avg), move))
            if self._you:
                tint = QColor(you)
                tint.setAlphaF(0.16)  # .radar-you { fill-opacity: 0.16 }
                pen = QPen(QColor(you), 2 * scale)  # .radar-you 描边 2（QPen 不吃 cap=/join= 关键字）
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(tint)
                painter.drawPolygon(_scaled(_poly(self._you), move))
            for x, y in self._dots:
                dot = QColor(you)
                painter.setBrush(dot)
                painter.setPen(QPen(QColor(colors["card"]), 2 * scale))
                painter.drawEllipse(QPointF(offset_x + float(x) * scale, offset_y + float(y) * scale),
                                    3.5 * scale, 3.5 * scale)

    def apply_theme(self):
        for label in self.labels:
            label.set_theme(self._theme)
        self.update()


def _scaled(polygon, move):
    """已经算好的 QPolygonF（viewBox 240×220 坐标）→ 画布坐标。"""
    out = QPolygonF()
    for point in polygon:
        out.append(move(point.x(), point.y()))
    return out


class RadarGhost(_Themed, QWidget):
    """没开匿名统计时背后那几圈看不清的六边形（`.radar-ghost`：虚线描边 + 中间一块 p3 的 30%）。
    网页用 filter: blur(2px)，Qt 这边直接画细一点。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoRadarGhost")

    def sizeHint(self):
        return QSize(RADAR_PLOT_W, RADAR_PLOT_H)

    def paintEvent(self, event):
        scale = min(self.width() / 240.0, self.height() / 220.0)
        offset_x = (self.width() - 240 * scale) / 2.0
        offset_y = (self.height() - 220 * scale) / 2.0
        colors = self.colors()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for index, points in enumerate(GHOST):
                poly = _scaled(_poly(points), lambda x, y: QPointF(offset_x + float(x) * scale,
                                                                    offset_y + float(y) * scale))
                pen = QPen(QColor(colors["p3_bg"] if index == 2 else colors["dashed"]))
                pen.setWidthF(1.5 * scale)
                painter.setPen(pen)
                if index == 2:
                    tint = QColor(colors["p3_bg"])
                    tint.setAlphaF(0.3)
                    painter.setBrush(tint)
                else:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(poly)

    def apply_theme(self):
        self.update()


#: `_radar.html:73` 那个 `<caption class="sr-only">`（第 117 轮）
RADAR_CAPTION = "六维图的数字：你、{0}玩家的平均、前 5% 的玩家"


#: `_radar.html:12`（big 那张头右边那个 `.radar-meta`）和 `:68`（small 那张图底下那个
#: `.radar-foot`）—— **同一句话，两张卡挂两个地方**：big 挪到头右边、small 留在图底下
RADAR_META = "和{compare}的 {players} 名玩家比"

#: `_radar.html:76` 那个 `<thead>`（四列，后三列靠右）
RADAR_TABLE_COLUMNS = ("项目", "你", "平均", "前 5%")

#: ⚠ 第 120 轮量 `style_radar.css:10`：`.radar-body { grid-template-columns:
#: minmax(280px, 440px) minmax(min-content, 1fr); gap: 24px 40px; align-items: center }`
#: —— **第一列（图）才是窄的**（280–440），第二列（表）吃掉剩下的
RADAR_PLOT_MAX = 440
RADAR_PLOT_MIN = 280
#: 表那一列的 min-content（第 121 轮量的）：表头四格 `22 / 11 / 22 / 44` + 三个 8 像素间距
#: = **123**，数据行那四格更窄（`48 / 12 / 36 / 36`）。第 120 轮随手写了 280 —— 白胖 157 像素，
#: 整张卡的 min 从 480 涨到 600。网页那边是 `minmax(min-content, 1fr)`，没有这个地板
RADAR_TABLE_MINW = 160

#: `_radar.html:31` 那句（`{% if size == 'big' %}` 那个 `<p class="locked-text">`，
#: 只有数据页「我的」那张大图有；总览页小图没有）
#: ⚠ 两个切点（第 119 轮）：模板侧 `CJK.findall` 从「和同段位的」和「玩家比一比伤害」
#: 各起一片（中间那个 `Evo` 是 ASCII、被切出去）
RADAR_LOCK_DESC = ("和同段位的 " + "Evo 玩家比一比伤害、击杀、助攻、击杀参与、英雄池和生存。"
                   "数据来自开启了匿名统计的玩家。")


class RadarTable(_Themed, QFrame):
    """`_radar.html:73-88` 那张 `<table class="stats-table radar-table">`。

    四列（`:76` 那个 `<thead>`）：项目 / 你 / 平均 / 前 5%，后三列右对齐；六个轴一行一个。

    ⚠ **只有 `big` 那张摆它**：模板 `:73` 是
    `<table class="stats-table radar-table{{ ' sr-only' if size == 'small' }}">` ——
    `small` 那张挂 `sr-only`（读屏才念得到，`qt_overview.py:1462` 那个 `RADAR_CAPTION`
    就是那个 `<caption class="sr-only">`），第 117 轮壳里照着做成了「整张卡的读屏名」；
    `big` 那张是真摆在图右边（`.radar-body` 图 + 表两列，`:47`）。

    ⚠ 表头和数据行**共用一个 `QGridLayout`**（`qt_stats_tables.TableGrid` 第 81 轮那条教训）：
    一行一个 layout 的话各自算列宽，六个数字列会串位。
    """

    ROW_H = 28  # `.stats-table td` 那一档（`style_stats.css` 的 padding 合起来）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoRadarTable")
        self.setProperty("card", False)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        #: 表头 + 数据行一个 grid（第 81 轮那条：几列要对得齐）
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(0)
        host = QWidget()
        host.setObjectName("evoRadarTableBody")
        host.setLayout(self.grid)
        box.addWidget(host)
        self.head = []
        for col, name in enumerate(RADAR_TABLE_COLUMNS):
            cell = self._label(name, col > 0)
            cell.setObjectName("evoRadarTableHead")
            self.grid.addWidget(cell, 0, col)
            self.head.append(cell)
        self.rows = []

    def _label(self, text, right=False):
        label = QLabel(text)
        label.setObjectName("evoRadarTableCell")
        label.setAlignment((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                           | Qt.AlignmentFlag.AlignVCenter)
        return label

    def set_rows(self, axes):
        """六个轴一行一个（`{full_label: (you, avg, top)}`）。每次重画前先拆旧的。"""
        for widgets, line in self.rows:
            for widget in widgets:
                widget.setParent(None)
                widget.deleteLater()
            line.setParent(None)
            line.deleteLater()
        self.rows = []
        for index, axis in enumerate(axes or ()):
            row = index + 1
            you, avg, top = axis.get("you"), axis.get("avg"), axis.get("top")
            cells = [self._label(str(axis.get("full_label") or axis.get("label") or ""), False),
                     self._label(str(you if you is not None else ""), True),
                     self._label(str(avg if avg is not None else ""), True),
                     self._label(str(top if top is not None else ""), True)]
            for col, cell in enumerate(cells):
                self.grid.addWidget(cell, row, col)
            line = QFrame(self)
            line.setObjectName("evoRadarTableRow")
            line.setFixedHeight(1)
            self.grid.addWidget(line, row + 1, 0, 1, len(RADAR_TABLE_COLUMNS))
            self.rows.append((cells, line))
        return len(self.rows)

    def row_count(self):
        """⚠ 不叫 `count`（`QGridLayout.count()` 是 Qt 虚函数，第 46 条坑）。"""
        return len(self.rows)

    def apply_theme(self):
        colors = self.colors()
        for cell in self.head:
            cell.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for index, (cells, _line) in enumerate(self.rows):
            # 第一列那个项目名是正文色（`<th scope="row">`），后三列里「你」是正文、
            # 平均和前 5% 是 muted（`.radar-you-cell` / `.muted`）
            cells[0].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            for cell, on in ((cells[1], True), (cells[2], False), (cells[3], False)):
                cell.setStyleSheet(f"color: {colors['text' if on else 'muted']}; font-size: 12px;")
        return self


class RadarCard(_Themed, QFrame):
    """六维图卡片（总览页用小图）：标题 + 右边"详细 →"、四个状态（按账号分开 / 锁住 / 正在下载 / 画出来）、
    图例三格、脚注。数据是 `summary()["radar"]`（`panel_stats.radar_card`）。

    ⚠ 第 119 轮多一个 `size`、第 120 轮那一支真挂上：`_radar.html` 那个宏是
    `{% macro radar_card(radar, size, range_label) %}`，同一个模板画两张 ——
    `overview.html:223` 传 `small`（小图 + 「详细 →」）、**`stats.html:62` 传 `big`**
    （图 + 右边的数字表、标题带范围、锁住时多 `:31` 那句）。默认 `small`。

    五处差别（第 120 轮全做了）：

    | 模板行 | `small` | `big` |
    |---|---|---|
    | `:7` | 六维图 | `六维图 · {range_label}` |
    | `:9` `:12` | 头右边「详细 →」 | 头右边 `.radar-meta`「和 X 的 N 名玩家比」 |
    | `:31` | 没那句 | 锁住态多 `locked-text`（`RADAR_LOCK_DESC`） |
    | `:68` | `radar-foot` 那句 | 没有（挪到头右边了） |
    | `:73-88` | `sr-only` | 表可见，摆图右边（`.radar-body` 两列） |

    `range_label` 走 `set_card(radar, range_label=…)`：网页是路由那边传进来的

    ⚠ 第 490 轮复查（P2 aria-label 面）：`_radar.html:49` 1 条 aria-label——六维图 svg
    role="img"（aria-label = 六维图：你和… → 壳侧 RadarCanvas 顶着，图例三格 + 数字表
    顶着同样的信息）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    radar_answered = Signal(str)  # "开启匿名统计"
    stats_open = Signal()  # "详细 →" → 数据页
    fetched = Signal()  # 后台下载好了（整张卡重画）

    def __init__(self, parent=None, size="small"):
        super().__init__(parent)
        #: `small` / `big`（`:31` 那句 + 那张表只在 big 那张上）
        self.size = "big" if str(size) == "big" else "small"
        #: 标题尾巴（`:7`「六维图 · {range_label}」），`set_card(range_label=…)` 换
        self._range_label = ""
        self.setObjectName("evoRadarCard")
        if self.size == "big":
            self.setProperty("big", True)
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # 内边距交给 QSS 的 QFrame#evoRadarCard { padding: 24px }，这份别叠一遍  # .radar-card { padding: 24px }
        box.setSpacing(16)

        head = QHBoxLayout()
        head.setSpacing(12)
        self.title = QLabel("六维图")
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.meta = QLabel()
        self.meta.setObjectName("evoRadarMeta")
        head.addWidget(self.meta)
        self.meta.setVisible(False)
        self.detail = QPushButton("详细 →")
        self.detail.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.detail.setProperty("_evo_hand_cursor", True)
        self.detail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail.clicked.connect(self.stats_open.emit)
        head.addWidget(self.detail)
        self.detail.setVisible(False)
        box.addLayout(head)

        # 三种"没画出来"的状态和图那一片叠在同一个格子里（网页 .radar-locked 两层叠一格）
        self.stack = QWidget()
        self.stack.setObjectName("evoRadarStack")
        stack_box = QVBoxLayout(self.stack)
        stack_box.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel()
        self.status.setObjectName("evoRadarStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setVisible(False)
        self.empty = QLabel()
        self.empty.setObjectName("evoRadarEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setVisible(False)

        self.ghost_layer = QWidget()
        ghost_box = QVBoxLayout(self.ghost_layer)
        ghost_box.setContentsMargins(0, 0, 0, 0)
        self.ghost = RadarGhost()
        self.ghost.set_theme(self._theme)
        ghost_box.addWidget(self.ghost)
        self.lock = QFrame()
        self.lock.setObjectName("evoRadarLock")
        lock_box = QVBoxLayout(self.lock)
        lock_box.setContentsMargins(18, 16, 18, 16)  # .radar-small .radar-lock-panel { padding: 18px 16px }
        lock_box.setSpacing(8)
        self.lock_icon = QLabel()
        self.lock_icon.setObjectName("evoRadarLockIcon")
        self.lock_title = QLabel("开启匿名统计后可以查看六维图")
        self.lock_title.setObjectName("evoRadarLockTitle")
        self.lock_title.setWordWrap(True)
        #: ⚠ 第 119 轮：`:31` 那个 `<p class="locked-text">` 壳里**整句没有**（第 114 类）
        #: —— 网页是 title → **locked-text** → 按钮 → foot 四样，壳里少中间那一行
        self.lock_desc = QLabel(RADAR_LOCK_DESC)
        self.lock_desc.setObjectName("evoRadarLockDesc")
        self.lock_desc.setWordWrap(True)
        self.lock_desc.setProperty("muted", True)
        self.lock_desc.setVisible(self.size == "big")
        self.lock_button = QPushButton("开启匿名统计")
        self.lock_button.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.lock_button.setProperty("_evo_hand_cursor", True)
        self.lock_button.setCursor(Qt.CursorShape.PointingHandCursor)
        #: ⚠ 第 148 轮（PR #297 评审）：零参包装——`clicked` 带 `checked=False`，
        #: 原来直连过去 `value=False`，`value != "1"` 直接 return，一个字节没写
        self.lock_button.clicked.connect(lambda: self.answer_telemetry())
        #: ⚠ 第 120 轮：`qt_stats.py:772` 那句 `setMaximumWidth(180)` 搬进来 ——
        #: 数据页那张卡是整行宽（总览页那边只占半行），small 那一档限一下别拉满。
        #: big 那张整行就是它的样子，不限
        if self.size == "small":
            self.lock_button.setMaximumWidth(180)
        self.lock_foot = QLabel("以后随时可以在设置页关闭")
        self.lock_foot.setObjectName("evoRadarLockFoot")
        self.lock_foot.setWordWrap(True)
        for widget in (self.lock_icon, self.lock_title, self.lock_desc, self.lock_button, self.lock_foot):
            lock_box.addWidget(widget)
        self.lock.setVisible(False)
        self.ghost_layer.setVisible(False)
        stack_box.addWidget(self.status)
        stack_box.addWidget(self.empty)
        stack_box.addWidget(self.ghost_layer)
        stack_box.addWidget(self.lock)

        self.plot = RadarPlot()
        self.plot.set_theme(self._theme)
        self.plot.setVisible(False)
        stack_box.addWidget(self.plot)
        # 后台下载好以后换上这一段（`radar_fragment` 那 2 行，网页是 GET /radar 回一段 HTML 换掉整张卡片）：
        # `qt_notices_small.RadarFragment` + `radar_replace()` 第 61 轮就写好了，**全仓库零个调用**。
        # 换上去的是同一片 `RadarPlot`，只是那一趟是「数据来了换掉旧的」而不是「刚建出来」
        # ⚠ 局部 import：`qt_notices_small` → `qt_feedback._Themed` → `qt_overview._Themed`，
        # 放在文件头是个循环（`qt_esports` 也引 `qt_overview._Themed`，第 18 类那个坑的亲戚）
        from qt_notices_small import RadarFragment

        self.fragment = RadarFragment(self.stack)
        self.fragment.setVisible(False)
        stack_box.addWidget(self.fragment)
        #: ⚠ 第 120 轮：`.radar-body`（`:47`）—— `big` 那张是**图 + 表两列**，
        #: `small` 那张只有图这一列。图那一片（stack / 图例 / 脚注）先装进这一层，
        #: 下面按 `size` 决定这层是单独占一行、还是跟 `RadarTable` 并排
        body = QWidget()
        body.setObjectName("evoRadarBody")
        body_box = QVBoxLayout(body)
        body_box.setContentsMargins(0, 0, 0, 0)
        body_box.setSpacing(16)
        body_box.addWidget(self.stack)
        self.body = body

        self.key_box = QWidget()
        self.key_box.setObjectName("evoRadarKeyBox")
        self.key = QHBoxLayout(self.key_box)
        self.key.setContentsMargins(0, 0, 0, 0)
        self.key.setSpacing(18)  # .radar-key { gap: 6px 18px }
        self.key_you = self._key_item("你 · — 局排位", "you")
        self.key_avg = self._key_item("平均", "avg")
        self.key_top = self._key_item("外圈 = 前 5%", "top")
        for item in (self.key_you, self.key_avg, self.key_top):
            self.key.addWidget(item[0])  # item[0] 是那一格本身（线 + 字），别只往它自己的 layout 里塞
        body_box.addWidget(self.key_box)
        self.key_box.setVisible(False)
        self.foot = QLabel()
        self.foot.setObjectName("evoRadarFoot")
        self.foot.setWordWrap(True)
        body_box.addWidget(self.foot)
        self.foot.setVisible(False)
        body_box.addStretch(1)
        if self.size == "big":
            #: 两列，`style_radar.css:10` 那个 grid 照搬：**图 280–440 那一格 + 表吃掉剩下的**，
            #: 列间距 40、`align-items: center`。
            #: ⚠ 第 120 轮第一版写反了（图 `1fr` + 表 `setFixedWidth(280)`）——
            #: 图撑满整行、表挤在右边一条
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(40)  # `.radar-body { gap: 24px 40px }` 的列间距
            self.body.setMinimumWidth(RADAR_PLOT_MIN)
            self.body.setMaximumWidth(RADAR_PLOT_MAX)
            row.addWidget(self.body, 0)
            self.table = RadarTable()
            self.table.setMinimumWidth(RADAR_TABLE_MINW)
            self.table.set_theme(self._theme)
            row.addWidget(self.table, 1, Qt.AlignmentFlag.AlignVCenter)
            box.addLayout(row)
        else:
            box.addWidget(self.body)
        self._radar = None

    def _key_item(self, text, kind):
        """图例一格：一小段线（18 像素宽）+ 字。线的样子照 CSS：你 = 2 像素实线、平均 = 2 像素虚线、
        外圈 = 1 像素细虚线。三种都自己 paintEvent（QFrame 的 border-top 只有 2 像素高，画不出虚线）。"""
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        line = KeyLine(kind)
        line.set_theme(self._theme)
        row.addWidget(line, 0, Qt.AlignmentFlag.AlignVCenter)
        label = QLabel(text)
        label.setObjectName("evoRadarKey")
        row.addWidget(label)
        return widget, line, label

    def set_card(self, radar, fragment=False, range_label=None):
        """`summary()["radar"]`：state 四种（accounts / locked / loading / ready）。

        ⚠ `fragment=True`：后台那一趟下载好了（`_radar_fetched`）—— 网页是拿 `radar_fragment`
        那 2 行换掉整张卡片，壳里就是把同一片图塞进 `RadarFragment` 那块画布。

        ⚠ 第 120 轮 `range_label`：网页是路由那边传进来的（`stats.html:62`
        `radar_card(radar, 'big', ranges[range_key])`），`big` 那张标题是「六维图 · 全部时间」
        那种（`:7`）。范围一切标题要跟着换 → 走参数、不进 `__init__`。
        `qt_stats.py:937` 传的是 `data["range_label"]`（`panel_ranges.range_label(range_key)`）。"""
        self._radar = radar or {}
        if range_label is not None:
            self._range_label = str(range_label or "")
        state = str(self._radar.get("state") or "loading")
        locked = state == "locked"
        ready = state == "ready"
        #: `:7` `{% if size == 'big' %} · {{ range_label }}{% endif %}`
        self.title.setText("六维图" + (f" · {self._range_label}" if self.size == "big" and self._range_label else ""))
        self.title.setVisible(True)
        #: `:9` `:12`：small 头右边是「详细 →」、big 是那个 `.radar-meta`，**两个不同时露**
        self.detail.setVisible(ready and self.size == "small")
        self.meta.setVisible(ready and self.size == "big")
        if self.size == "big":
            self.meta.setText(RADAR_META.format(compare=self._radar.get("compare") or "",
                                                players=self._radar.get("players") or 0))
        self.status.setVisible(state == "loading")
        self.empty.setVisible(state == "accounts")
        self.ghost_layer.setVisible(locked)
        self.lock.setVisible(locked)
        self.plot.setVisible(ready)
        self.key_box.setVisible(ready)
        if not ready:
            self.fragment.setVisible(False)
        else:
            self.fragment.setVisible(fragment)
        self.plot.setVisible(ready and not fragment)
        self.foot.setVisible(ready)
        if state == "loading":
            self.status.setText("正在下载全体玩家的数据…")
        elif state == "accounts":
            self.empty.setText("六维图按账号分开。在右上角选一个账号查看。")
        elif ready:
            axes = self._radar.get("axes") or ()
            self.plot.set_view(self._radar)
            self.plot.set_axes(axes)
            if fragment:
                self._fill_fragment()
            self.key_you[2].setText(f"你 · {self._radar.get('games') or 0} 局排位")
            self.key_avg[2].setText(f"{self._radar.get('compare') or ''}平均")
            #: ⚠ 第 117 轮：`_radar.html:72-73` 那张 `<table class="stats-table radar-table">`
            #: 跟着图走，顶上是一个 `<caption class="sr-only">`「六维图的数字：你、X玩家的平均、
            #: 前 5% 的玩家」—— 壳里那张表在 `RadarFragment` 里（`qt_notices_small`），
            #: 平时是 `sr-only` 那一档，所以这句话挂成整张卡的读屏名
            compare = str(self._radar.get("compare") or "")
            self.setAccessibleName(RADAR_CAPTION.format(compare))
            self.plot.setAccessibleName(RADAR_CAPTION.format(compare))
            #: ⚠ 第 120 轮：`big` 那张把表摆出来了（`:73-88` 真表）—— 六个轴灌进去。
            #: 表头那四格 `__init__` 就写好了，这里只灌数据行
            if self.size == "big":
                self.table.set_rows(self._radar.get("axes") or ())
            self.foot.setText(self._foot_text())
            self.foot.setVisible(bool(self.foot.text()))
        self.apply_theme()

    def _fill_fragment(self):
        """`radar_replace()` 那一段（`qt_notices_small.RadarFragment`，第 61 轮写好、零个调用）：
        网页是 `GET /radar` 回一段 HTML 换掉整张卡片，壳里没有"回一段 HTML"这回事，
        就是同一片 `RadarPlot` 再画一遍、塞进 `RadarFragment` 那块画布。"""
        label = f"和 {self._radar.get('players') or 0} 名玩家比"
        self.fragment.set_card(self._radar, self.plot.width() or 220, label)
        self.plot.setVisible(True)  # grab() 隐藏的控件也画得出来，先亮着省得踩到平台的坑
        self.fragment.canvas.setPixmap(self.plot.grab())
        self.plot.setVisible(False)
        return self.fragment.range_text()

    def _foot_text(self):
        """脚注（网页的顺序）：**「和 X 的 N 名玩家比」→ partial → 没有排位局 → 读到的太少**。

        ⚠ 第 120 轮：第一句是 `:68` 那个 `{% if size == 'small' %}` —— `small` 那张图底下有它，
        `big` 那张挪到了头右边那个 `.radar-meta`（`:12`），**不该重复**。"""
        if self.size == "small":
            head = RADAR_META.format(compare=self._radar.get("compare") or "",
                                     players=self._radar.get("players") or 0)
            tail = self._status_text()
            return f"{head}。{tail}" if tail else head
        return self._status_text()

    def _status_text(self):
        """脚注那三句（partial / 没有排位局 / 读到的太少），照网页 `:69-71` 的顺序。"""
        if self._radar.get("partial"):
            return "全体玩家的数据还不全，有的项目还没法比，过一会儿再来看"
        if not self._radar.get("games"):
            return "这段时间还没有排位局（六维图只算排位）"
        if not self._radar.get("you_points"):
            return "读到的数据太少，还画不出你的形状"
        return ""

    def answer_telemetry(self, value="1"):
        """小锁卡片上那个按钮：写设置 + 后台下载一次（网页是 POST /stats/everyone/refresh）。

        ⚠ 第 148 轮（PR #297 评审）：原来写 `telemetry_opt_in`——全仓库只有这一处写、
        没有一处读的死键；业务读的是 `telemetry_consent`（`telemetry.py:81`）。走现有
        同意流程 `telemetry.set_consent`（顶部提问、设置页开关同一条：带 id/since，
        关的时候清 daily）。"""
        import telemetry  # noqa: PLC0415

        consent = str(value) == "1"
        telemetry.set_consent(consent)
        if not consent:
            return
        self.set_card({"state": "loading", "fetch": True})
        threading.Thread(target=self._fetch_radar, daemon=True, name="evo-radar").start()

    def _fetch_radar(self):
        """下载全体玩家的汇总，好了发 fetched（总览页拿 summary 重画这一张卡）。"""
        result = global_stats.fetch()
        self.fetched.emit(result)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.meta.setStyleSheet(f"color: {colors['muted']};")
        self.status.setStyleSheet(f"color: {colors['muted']};")
        self.empty.setStyleSheet(f"color: {colors['muted']};")
        self.foot.setStyleSheet(f"color: {colors['muted']};")
        self.lock_title.setStyleSheet(f"color: {colors['text']};")
        self.lock_foot.setStyleSheet(f"color: {colors['muted']};")
        for widget, line, label in (self.key_you, self.key_avg, self.key_top):
            label.setStyleSheet(f"color: {colors['muted']};")
            line.set_theme(self._theme)
        for label in self.plot.labels:
            label.set_theme(self._theme)
        self.plot.set_theme(self._theme)
        self.ghost.set_theme(self._theme)
        if self.size == "big":
            self.table.apply_theme()
        self.update()

# ---------- 猎杀线 ----------

def predator_inputs(rows, lobby, account):
    """`panel_overview.predator_inputs()` 在壳里的等价物：那个函数走 flask 的 `account_view()`，
    壳里账号那一份是 `qt_model.account_shape` 拼的，所以传进来。
    "全部账号"时看几个账号里最高的段位（有一个到了钻石就出现）、不算还差多少。"""
    if account.get("all"):
        tiers = []
        for item in account.get("accounts") or ():
            account_id = item.get("id")
            a_rows = [r for r in rows if "account_id" in r.keys() and r["account_id"] == account_id]
            a_lobby = [r for r in lobby if "account_id" in r.keys() and r["account_id"] == account_id]
            found = latest_rank(a_rows, a_lobby)
            if found and found[0] in ranks.TIERS:
                tiers.append(found[0])
        return max(tiers, key=ranks.TIERS.index, default=None), {"all": True}
    found = latest_rank(rows, lobby)
    return (found[0], found[:4]) if found else (None, None)


class PredatorBars(_Themed, QWidget):
    """猎杀线每天涨了多少：14 根柱子（`.predator-bars`，44 像素高、gap 3）。
    今天那根淡一些（今天还没过完），跌了的用 bad 色，没数据的画底色。

    ⚠ 第 437 轮复查：`_predator.html:66` 1 处 aria-hidden="true"——predator-axis 那行
    轴文字（「近 14 天」+ 日期刻度，整行 aria-hidden）。壳里那批是 painter 画的柱子
    底下没有独立 QLabel 顶轴文字（tooltip 那串 `set_slots` 拼的「最近每天猎杀线的变化」
    已经报了同样的信息）——轴文字天然不念（aria-hidden 等价，这条是复查）。
    已经报了同样的信息）——轴文字天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 481 轮复查（P2 aria-label 面）：`_predator.html:57` 1 条 aria-label——role="img"
    （aria-label = predator.summary → :2090 setAccessibleName「猎杀线走势：N 天，最近变化」
    顶着，215 轮已收）——壳侧 accessibleName 顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPredatorBars")
        self.setFixedHeight(PRED_BARS_H)
        self._slots = ()
        self._tip = ""

    def set_slots(self, slots):
        self._slots = tuple(slots or ())
        days = [d for d in self._slots if d]
        if days:
            self._tip = "最近每天猎杀线的变化：" + "，".join(
                f"{d['label']} {d['delta']}" for d in days)
        self.setToolTip(self._tip)
        self.update()

        #: ⚠ 第 215 轮：`_predator.html:57` 那个 `role="img"`（aria-label =
        #: predator.summary）——壳里从 slots 算一句等价说明
        days = [d for d in (slots or ()) if d]
        if days:
            last = days[-1].get("delta")
            self.setAccessibleName(f"猎杀线走势：{len(days)} 天" +
                                   (f"，最近变化 {last}" if last is not None else ""))
        else:
            self.setAccessibleName("")

    def paintEvent(self, event):
        colors = self.colors()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(colors["row_border"]))
            pen.setWidthF(1)
            painter.setPen(pen)
            painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
            count = max(len(self._slots), 1)
            gap = 3.0
            width = (self.width() - gap * (count - 1)) / count
            if width < 3:
                width = 3.0
            for index, day in enumerate(self._slots):
                if not day:
                    continue
                x = index * (width + gap)
                height = max(1.0, PRED_BARS_H - 1 - (PRED_BARS_H - 1) * float(day.get("height") or 0) / 100.0)
                color = colors["bad"] if day.get("negative") else colors["p3_bg"]
                brush = QColor(color)
                if day.get("today"):
                    brush.setAlphaF(0.5)  # .is-today { opacity: 0.5 }
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawRoundedRect(QRectF(x, height, width, PRED_BARS_H - 1 - height), 2, 2)

    def apply_theme(self):
        self.update()


class PredatorSlot(_Themed, QFrame):
    """猎杀线的前两格：一行小标题、一个大数字（24/600）、底下一行小字（贴着卡片底部）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPredatorSlot")
        self.setMinimumHeight(96)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)  # .predator-slot { padding: 14px 16px }
        box.setSpacing(2)
        self.label = QLabel()
        self.label.setObjectName("evoPredatorLabel")
        self.value = QLabel()
        self.value.setObjectName("evoPredatorValue")
        self.value.setFont(qt_theme.number_font(24, QFont.Weight.DemiBold))
        self.value.setWordWrap(True)
        self.sub = QLabel()
        self.sub.setObjectName("evoPredatorSub")
        self.sub.setWordWrap(True)
        box.addWidget(self.label)
        box.addWidget(self.value)
        box.addStretch(1)  # .predator-sub { margin-top: auto }
        box.addWidget(self.sub)

    def set_slot(self, label, value, sub, good=None):
        self.label.setText(str(label or ""))
        self.value.setText(str(value or "—"))
        self.sub.setText(str(sub or ""))
        self.apply_theme(good)

    def apply_theme(self, good=None):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']};")
        self.sub.setStyleSheet(f"color: {colors['muted']};")
        self.value.setStyleSheet(f"color: {_rp_color(colors, good)};")


class PredatorTrend(_Themed, QFrame):
    """猎杀线第三格：标题、14 根柱子、下面一行「近 14 天 / 今天」、再下面一句平均。
    和前两格同一个样子（浅底 + 一圈边框），差别是中间那一坨是图不是字。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPredatorSlot")
        self.setMinimumHeight(96)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(2)
        self.label = QLabel("每天涨了多少")
        self.label.setObjectName("evoPredatorLabel")
        box.addWidget(self.label)
        self.bars = PredatorBars()
        self.bars.set_theme(self._theme)
        self.bars.setContentsMargins(0, 8, 0, 0)  # .predator-bars { margin-top: 8px }
        box.addWidget(self.bars)
        box.addLayout(self._axis_row())
        self.sub = QLabel()
        self.sub.setObjectName("evoPredatorSub")
        self.sub.setWordWrap(True)
        box.addWidget(self.sub)

    def _axis_row(self):
        row = QHBoxLayout()
        row.setSpacing(0)
        self.axis_left = QLabel()
        self.axis_left.setObjectName("evoPredatorAxis")
        self.axis_right = QLabel()
        self.axis_right.setObjectName("evoPredatorAxis")
        self.axis_right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.axis_left)
        row.addStretch(1)
        row.addWidget(self.axis_right)
        return row

    def set_days(self, slots, count, avg, since):
        days = [d for d in (slots or ()) if d]
        self.bars.setVisible(bool(days))
        self.axis_left.setVisible(bool(days))
        self.axis_right.setVisible(bool(days))
        if days:
            self.axis_left.setText(f"近 {count} 天")
            self.axis_right.setText("今天")
            self.bars.set_slots(slots)
            self.sub.setText(str(avg or f"今天 {days[-1].get('delta')}"))
        else:
            self.sub.setText(f"每天的变化从 {since or '今天'} 开始记，过两天这里就有走势")

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']};")
        self.sub.setStyleSheet(f"color: {colors['muted']};")
        self.axis_left.setStyleSheet(f"color: {colors['muted']};")
        self.axis_right.setStyleSheet(f"color: {colors['muted']};")
        self.bars.set_theme(self._theme)


class PredatorCard(_Themed, QFrame):
    """总览页的猎杀线（predator_line.py）：PC 排位第 750 名的分数、比昨天变了多少、这个账号离它还差多少、
    最近 14 天每天涨了多少。三态和地图轮换一样：没问过 {"ask": True}、开着是 view()、点过"不用了"是 None。"""

    predator_answered = Signal(str)  # 显示 = "1"、不用了 = "0"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPredatorCard")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # 内边距交给 QSS 的 QFrame#evoPredatorCard { padding: 24px }，这份别叠一遍  # .predator-card { padding: 24px }
        box.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        self.title = QLabel("猎杀线")
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.note = QLabel()
        self.note.setObjectName("evoPredatorNote")
        head.addWidget(self.note)
        self.note.setVisible(False)
        box.addLayout(head)

        # 没问过时那一片（问话 + 两个按钮，和当前地图同一套样式）
        self.ask = QWidget()
        self.ask.setObjectName("evoMapsAsk")
        ask = QVBoxLayout(self.ask)
        ask.setContentsMargins(0, 0, 0, 0)
        ask.setSpacing(14)
        self.ask_text = QLabel("显示 PC 猎杀线（排位第 750 名的分数）、每天的变化和你离它还差多少分？"
                               "需要联网下载猎杀线，不发送任何战绩。")
        self.ask_text.setObjectName("evoMapsAskText")
        self.ask_text.setWordWrap(True)
        ask.addWidget(self.ask_text)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.yes = QPushButton("显示")
        self.yes.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.yes.setProperty("_evo_hand_cursor", True)
        self.yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.yes.clicked.connect(lambda: self.predator_answered.emit("1"))
        self.no = QPushButton("不用了")
        self.no.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.no.setProperty("_evo_hand_cursor", True)
        self.no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.no.clicked.connect(lambda: self.predator_answered.emit("0"))
        self.ask_foot = QLabel("以后可以在设置页更改")
        self.ask_foot.setObjectName("evoMapsAskFoot")
        for widget in (self.yes, self.no, self.ask_foot):
            actions.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        actions.addStretch(1)
        ask.addLayout(actions)
        self.ask.setVisible(False)
        box.addWidget(self.ask)

        self.wait = QLabel()
        self.wait.setObjectName("evoPredatorWait")
        box.addWidget(self.wait)
        self.wait.setVisible(False)

        self.row = QWidget()
        self.row.setObjectName("evoPredatorRow")
        row = QHBoxLayout(self.row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.line_slot = PredatorSlot()
        self.gap_slot = PredatorSlot()
        self.trend_slot = PredatorTrend()
        self.trend_slot.set_theme(self._theme)
        for slot, stretch in ((self.line_slot, 1), (self.gap_slot, 1), (self.trend_slot, 1.25)):
            row.addWidget(slot, stretch)
        box.addWidget(self.row)
        self.row.setVisible(False)

        self.foot = QLabel()
        self.foot.setObjectName("evoPredatorFoot")
        self.foot.setWordWrap(True)
        box.addWidget(self.foot)
        self.foot.setVisible(False)
        self.error = QLabel()
        self.error.setObjectName("evoMapsError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("地图错误")
        self.error.setWordWrap(True)
        box.addWidget(self.error)
        self.error.setVisible(False)
        self._predator = None

    def set_card(self, card, error=None):
        """`predator_line.card()`：None 整张卡不画、{"ask": True} 只问一句、其余是 view()。"""
        self._predator = card or {}
        # None 是点过"不用了"（网页那边是 {% if predator %}，整张卡不画）——卡片自己也隐藏一次
        self.setVisible(card is not None)
        asking = bool(self._predator.get("ask"))
        self.ask.setVisible(asking)
        body = not asking
        #: ⚠ 第 121 轮：这一句原来是 `self.title.setVisible(body)` —— 问话那一支把「猎杀线」
        #: 三个字的标题藏了，抓图上那张卡第一行直接是问话。模板**两支都有标题**：
        #: `_predator.html:9`（问话那一支）`<div class="card-head"><h2 id="h-predator">猎杀线</h2></div>`、
        #: `:27-28`（有数据那一支同一个 h2 加一个 `.predator-note`）。
        #: 「当前地图」那张两个分支也都是 `card-head`（`_maps.html:9`）—— 壳里只有猎杀线这一张少了
        self.title.setVisible(True)
        self.note.setVisible(body and bool(self._predator.get("updated")))
        self.row.setVisible(body and bool(self._predator.get("val")))
        self.wait.setVisible(body and not self._predator.get("val"))
        self.foot.setVisible(body and bool(self._predator.get("val")))
        self.error.setVisible(bool(error))
        if asking:
            self.apply_theme()
            return
        if body:
            self.note.setText(f"PC · {self._predator.get('updated')}")
            if not self._predator.get("val"):
                self.wait.setText("正在获取…" if self._predator.get("fetch") and not error
                                  else "还没有猎杀线的数据")
            else:
                self._show_body()
        self.error.setText(f"没取到最新的猎杀线：{error}。过一会儿会自动再试" if error else "")
        self.apply_theme()

    def _show_body(self):
        data = self._predator
        self.line_slot.set_slot("PC 猎杀线", data.get("val"),
                                (f"比昨天 {data.get('vs')}" if data.get("vs") else "比昨天：暂时没有"))
        if data.get("vs"):
            self.line_slot.apply_theme("good" if data.get("vs_class") == "good" else "bad")
        gap = data.get("gap") or {}
        kind = gap.get("kind")
        if kind == "above":
            self.gap_slot.set_slot("高出猎杀线" if gap.get("text") else "当前段位",
                                   gap.get("text") or "猎杀者",
                                   f"按你 {gap.get('as_of')} 的 {gap.get('score')} 分算", "good")
        else:
            self.gap_slot.set_slot("离猎杀线还差",
                                   gap.get("text") if kind == "below" else "—",
                                   {"below": f"按你 {gap.get('as_of')} 的 {gap.get('score')} 分算",
                                    "all": "段位按账号分开，在侧边栏选一个账号就能看到"}.get(
                                       kind, "还没读到这个账号的段位分数"),
                                   "good" if kind == "below" else None)
        slots = data.get("slots") or ()
        self.trend_slot.set_days(slots, len(slots), data.get("avg"), data.get("since"))
        if data.get("few"):
            self.foot.setText(f"PC 大师和猎杀者还不到 750 人"
                              + (f"（现在 {data.get('masters')} 人）" if data.get("masters") else "")
                              + "：上了大师就是猎杀者")
        else:
            self.foot.setText("猎杀线是 PC 排位第 750 名的分数"
                              + (f" · 大师和猎杀者共 {data.get('masters')} 人" if data.get("masters") else ""))

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.note.setStyleSheet(f"color: {colors['muted']};")
        self.foot.setStyleSheet(f"color: {colors['muted']};")
        self.wait.setStyleSheet(f"color: {colors['muted']};")
        self.error.setStyleSheet(f"color: {colors['warn_text']};")
        for slot in (self.line_slot, self.gap_slot, self.trend_slot):
            slot.set_theme(self._theme)
        self.ask_text.setStyleSheet(f"color: {colors['text']};")
        self.ask_foot.setStyleSheet(f"color: {colors['muted']};")


# ---------- 赞助位、48 小时时间表 ----------


class PromoCard(_Themed, QFrame):
    """右列「六维图」上面那张（2026-12-03 用户定的）：标题「合作推荐」+ 标签 + ×（关掉 7 天）+ 2:1 的图 +
    赞助商写的标题和一句话 + 「前往 某网站 ↗」。清单里没有、图片还没下载好时整张不画也不占位置
    （`promo_data.pick("card")`），玩家看不出这里埋了位置。链接都在系统浏览器里打开；
    服务器回来的文字只当纯文字显示（网页那边是 Jinja 转义）。"""

    opened = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("evoPromoCard")
        self.setProperty("card", True)
        self.setVisible(False)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # padding 24 在 QSS 里（.promo-card { padding: 24px }）
        box.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("合作推荐")
        self.title.setObjectName("evoCardHead")
        self.tag = QLabel()
        self.tag.setObjectName("evoPromoTag")
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("evoPromoX")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFixedSize(24, 24)  # .promo-x { width: 24px; height: 24px }
        self.close_btn.setToolTip("关掉这一条，7 天内不再显示")
        self.close_btn.clicked.connect(self._close)
        head.addWidget(self.title)
        head.addStretch(1)  # .card-head h2 { margin-right: auto }
        head.addWidget(self.tag)
        head.addWidget(self.close_btn)
        box.addLayout(head)
        self.img = QLabel()
        self.img.setObjectName("evoPromoImg")
        self.img.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.img)
        self.sponsor = QLabel()
        self.sponsor.setObjectName("evoPromoSponsor")
        self.sponsor.setWordWrap(True)
        box.addWidget(self.sponsor)
        self.text = QLabel()
        self.text.setObjectName("evoPromoText")
        self.text.setWordWrap(True)
        box.addWidget(self.text)
        self.go = QPushButton()
        self.go.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.go.setProperty("_evo_hand_cursor", True)
        self.go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go.clicked.connect(self._open)
        self.go_row = QHBoxLayout()
        self.go_row.setContentsMargins(0, 12, 0, 0)  # .promo-go { margin-top: 12px }
        self.go_row.addWidget(self.go)
        self.go_row.addStretch(1)
        box.addLayout(self.go_row)
        box.addStretch(1)
        self._item = None

    def set_card(self, card):
        """`promo_data.pick("card")` 那一条（+ `image_path()` 找到的本地图片）；None 整张收起。"""
        self._item = card
        if not card:
            self.setVisible(False)
            return
        self.tag.setText(str(card.get("tag") or ""))
        self.sponsor.setText(str(card.get("title") or card.get("sponsor") or ""))
        self.text.setVisible(bool(card.get("text")))
        self.text.setText(str(card.get("text") or ""))
        name = str(card.get("domain") or "")
        self.go.setText(f"前往 {name} ↗")
        self.go.setToolTip(f"{card.get('tag')}：{card.get('sponsor')}，在浏览器里打开 {name}")
        self.setVisible(True)
        self._paint_img(card)

    def _paint_img(self, card):
        """贴 2:1 的图，最宽 400（`.promo-card-img { max-width: 400px }`）；读不到就空着——
        卡片其余部分照样有用，不为一张图把整张卡收起来。QLabel.setPixmap 不认 None，得 clear()。"""
        image = QPixmap(str(card.get("path"))) if card.get("path") else QPixmap()
        if image.isNull():
            self.img.clear()
            return
        # 卡片宽度里要减掉左右 padding（QSS 的 padding 不进 sizeHint，不减就会溢出 48 像素）
        room = max(80, (self.width() or PROMO_IMG_W) - 2 * PROMO_PAD)
        self.img.setPixmap(image.scaledToWidth(min(PROMO_IMG_W, room), Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        """卡片宽度变了重贴一遍图（网页那边是 `width: 100%; height: auto`，窗口窄的时候图跟着缩）。
        `set_card` 那一步 `setVisible(True)` 刚生效、宽度还没定下来，靠这里补上。"""
        super().resizeEvent(event)
        if self.isVisible() and self._item:
            self._paint_img(self._item)

    def _open(self):
        self.opened.emit(str((self._item or {}).get("link") or ""))

    def _close(self):
        """×：这一条在总览页 7 天里不再显示（`promo_data.close`，写在设置里；侧边栏那张小卡常驻不受影响）。"""
        pid = str((self._item or {}).get("id") or "")
        promo_data.close(pid)
        self.setVisible(False)

    def apply_theme(self):
        if self.isVisible() and self._item:
            self._paint_img(self._item)


class ScheduleGrid(_Themed, QWidget):
    """时间表的一页：左边小时标签（52 像素）、右边每个模式一列，全在一个 `paintEvent` 里画出来——
    网页那边是 DOM（`.sched-hours` / `.sched-grid i` / `.sched-blk` / `.sched-line`），
    壳里照着 `schedule_view` 给的像素坐标摆。色块的高度是网页算好的，这里不再算第二遍。

    ⚠ 第 392 轮复查：`_maps.html:28-90` 6 处 aria-hidden="true"——svg 16 + sched-heads 表头 +
    sched-hours 小时标签 + sched-grid 网格线 + sched-line 现在线/同线。网页那些是 DOM 装饰件
    （读屏只念 sched-blk 色块）；壳里全画在 paintEvent 里没有子控件——aria-hidden 等价，
    这条是复查。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page = None
        self._now = time.time()
        self.setMinimumWidth(SCHED_MIN_W)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_page(self, page):
        self._page = page
        self.setMinimumHeight(int(page["height"]) + SCHED_PAGE_PAD if page else 0)
        self.updateGeometry()
        self.update()

    def tick(self, now):
        """「现在」那条线往下走（网页那边是脚本每 30 秒挪一次）。"""
        self._now = now
        self.update()

    def sizeHint(self):
        page = self._page or {}
        return QSize(self.width() or SCHED_MIN_W, int(page.get("height") or 0) + SCHED_PAGE_PAD)

    def column_x(self, index, cols):
        """第 index 列的左边（小时标签那一列 + 列之间的缝）。"""
        count = max(1, len(cols))
        width = max(40.0, (self.width() - SCHED_LABEL_W - SCHED_COL_GAP * (count - 1)) / count)
        return SCHED_LABEL_W + index * (width + SCHED_COL_GAP), width

    def paintEvent(self, event):
        page = self._page
        if not page:
            return
        c = self.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cols = page["cols"]
        # 列名（顶部那一行 26 像素）
        for index, col in enumerate(cols):
            x, width = self.column_x(index, cols)
            painter.setFont(qt_theme.number_font(12, QFont.Weight.Medium))
            painter.setPen(QColor(c["muted"]))
            painter.drawText(QRectF(x, 0, width, SCHED_HEAD_H),
                             Qt.AlignmentFlag.AlignCenter, str(col["name"]))
        top = SCHED_HEAD_H + 4  # .sched-body { margin-top: 4px }
        # 小时标签 + 网格线（每 2 小时一条）
        for label, offset in page["hours"]:
            y = top + offset
            pen = QPen(QColor(c["row_border"]))
            pen.setWidth(1)
            painter.setPen(pen)
            left = SCHED_LABEL_W + SCHED_COL_GAP
            painter.drawLine(int(left), int(y), self.width() - 1, int(y))
            painter.setFont(qt_theme.number_font(11, QFont.Weight.Medium))
            painter.setPen(QColor(c["muted"]))
            painter.drawText(QRectF(0, y - 8, SCHED_LABEL_W - 6, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(label))
        # 色块：左边 3 像素那条是模式的颜色，底色是它和卡片色各占 26% / 74%（网页的 color-mix）
        card_color = QColor(c["card"])
        for index, col in enumerate(cols):
            x, width = self.column_x(index, cols)
            for block in col["blocks"]:
                color = QColor(c.get(f"series{block['color'] % 5}") or c["accent"])
                rect = QRectF(x, top + block["top"], width, block["height"])
                fill = QColor(int(color.red() * 0.26 + card_color.red() * 0.74),
                              int(color.green() * 0.26 + card_color.green() * 0.74),
                              int(color.blue() * 0.26 + card_color.blue() * 0.74))
                if block["past"]:  # .sched-blk.past { opacity: 0.45 }
                    fill.setAlpha(115)
                    color.setAlpha(115)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(rect, 3, 3)
                if block["now"]:  # .sched-blk.now { box-shadow: inset 0 0 0 1px var(--c) }
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(color, 1))
                    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                painter.setPen(QPen(color, 3))
                painter.drawLine(int(rect.left()) + 1, int(rect.top()) + 1,
                                 int(rect.left()) + 1, int(rect.top() + rect.height()) - 1)
                if block["height"] < 15:  # 一格放不下字（不到一小时半的局）
                    continue
                painter.setPen(QColor(c["text"]))
                painter.setFont(qt_theme.number_font(13, QFont.Weight.DemiBold))
                box = rect.adjusted(8, 0, -4, 0)
                painter.drawText(box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                                 | Qt.TextFlag.TextSingleLine, str(block["map"]))
        # 「现在」「这个时候」两条线
        self._line(painter, page, top, cols)
        painter.end()

    def _line(self, painter, page, top, cols):
        """两条线都从 62 像素（小时标签那一列 + 缝）画到最右，标签贴在右端上方。"""
        right = self.width() - 1
        left = SCHED_LABEL_W + SCHED_COL_GAP
        rows = (("现在", (self._now - page["start"]) / 3600 * map_rotation.HOUR_PX,
                 QColor(self.colors()["accent"]), False),
                ("这个时候", page.get("same_top"), QColor(self.colors()["info_text"]), True))
        for label, offset, color, dashed in rows:
            if offset is None:
                continue
            y = int(top + offset)
            if y <= SCHED_HEAD_H or y > self.height():
                continue
            pen = QPen(color, 2)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(left, y, right, y)
            painter.setFont(qt_theme.number_font(11, QFont.Weight.Medium))
            painter.setPen(color)
            painter.drawText(QRectF(right - 60, y - 19, 60, 14),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)


class ScheduleDialog(_Themed, QDialog):
    """当前地图那张卡片点开的「往后 48 小时的地图」：明天这个时候（如果还在）、今天 / 明天 / 后天三个标签、
    竖排日历（一天一页）、下面一句「按现在的轮换规律推算，不是官方时间表」。
    服务器还没给（没摸清规律、老的服务器）不画那个按钮——`map_rotation.card()` 的 schedule 是 None。

    DIALOG_WIDTH = 640  # 网页 `.dialog` 那一档的宽

    ⚠ 第 472 轮复查（P2 aria-label 面）：`_maps.html` 2 条 aria-label 壳侧对账——哪一天
    （:66 sched-tabs → 壳侧竖排日历 tabs 顶着）· 列（:81 sched-col → 壳侧列顶着）——
    壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """
    DIALOG_WIDTH = 640  # 网页 `.dialog` 那一档的宽

    closed = Signal()  # 关掉了（page 靠这个把 _sched 清掉，不是靠 WA_DeleteOnClose 的时序）

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.setWindowTitle("往后 48 小时的地图")
        self.setObjectName("evoSchedDialog")
        self._view = view or {}
        self._pages = list(self._view.get("pages") or [])
        self._index = 0
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(12)
        title = QLabel("往后 48 小时的地图")
        title.setObjectName("evoCardHead")
        #: ⚠ 第 365 轮复查：`_maps.html:57` h-maps-sched tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）。
        #: `:69` tab tabindex 0/-1 壳侧是 QTabBar tab（252 已收）
        title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(title)
        self.same = self._same_box()
        box.addWidget(self.same)
        self.tabs = QTabBar()
        self.tabs.setObjectName("evoSchedTabs")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for page in self._pages:
            self.tabs.addTab(f"{page['tab']} {page['date']}")
        self.tabs.currentChanged.connect(self._picked)
        #: ⚠ 第 305 轮：`_maps.html:68` sched-tab `role="tab"`——网页读屏念「标签页」。
        #: 壳里 QTabBar 是原生 tab（读屏自带 role=tab），但 desc 报「标签页，已选中」
        #: ——补 host accessibleDescription（QTabBar 整块）
        self.tabs.setAccessibleDescription("标签页，已选中")
        box.addWidget(self.tabs)
        self.grid = ScheduleGrid()
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoSchedScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFixedHeight(SCHED_SCROLL_H)  # .sched-scroll { max-height: 440px }
        self.scroll.setWidget(self.grid)
        box.addWidget(self.scroll)
        cut = self._view.get("cut")
        self.foot = QLabel("按现在的轮换规律推算，不是官方时间表"
                           + (f"。{cut.get('text')} {cut.get('why')}，之后可能换图" if cut else "；赛季更新、活动时可能变"))
        self.foot.setObjectName("evoSchedFoot")
        self.foot.setWordWrap(True)
        box.addWidget(self.foot)
        actions = QHBoxLayout()
        actions.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("evoGhost")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        box.addLayout(actions)
        self._set_same()
        if self._pages:
            self._picked(0)

    def _same_box(self):
        """「明天这个时候」那一条：几个模式那会儿各是什么图（那时候已经过了 cut 就没有）。"""
        same = self._view.get("same_time")
        card = QWidget()
        card.setObjectName("evoSchedSame")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)  # .sched-same { padding: 12px 16px }
        row.setSpacing(24)
        if not same:
            card.setVisible(False)
            return card
        key = QLabel(f"明天这个时候 {same.get('hm')}")
        key.setObjectName("evoSchedSameK")
        row.addWidget(key)
        for name, map_name in same.get("maps") or ():
            column = QWidget()
            column.setObjectName("evoSchedSameV")
            one = QVBoxLayout(column)
            one.setContentsMargins(0, 0, 0, 0)
            one.setSpacing(0)
            mode = QLabel(str(name))
            mode.setObjectName("evoSchedSameLabel")
            value = QLabel(str(map_name))
            value.setObjectName("evoSchedSameValue")
            one.addWidget(mode)
            one.addWidget(value)
            row.addWidget(column)
        row.addStretch(1)
        return card

    def _set_same(self):
        same = bool(self._view.get("same_time"))
        self.same.setVisible(same)

    def _picked(self, index):
        self._index = index
        page = self._pages[index] if index < len(self._pages) else None
        self.grid.set_page(page)
        #: ⚠ 第 348 轮复查：`_maps.html:69` sched-tab `aria-selected`
        #: ——网页读屏念「已选中/未选中」。壳里 QTabBar 切页时报「标签页，已选中 X」
        #: （selected 等价，297 已收 JS 动态 selected，这条是复查）
        if index < len(self._pages):
            self.tabs.setAccessibleDescription(
                "标签页，已选中 " + str(self._pages[index].get("tab", "")))

    def apply_theme(self):
        """换主题：只有画图那块要颜色，推下去重画一遍。"""
        self.grid.set_theme(self._theme)

    def tick(self, now):
        self.grid.tick(now)

    def current_page(self):
        return self._pages[self._index] if self._index < len(self._pages) else None

    def closeEvent(self, event):
        super().closeEvent(event)
        self.closed.emit()

# ---------- 分享战绩 ----------


def card_html(svg):
    """`share/*.svg` 里只有一个 `foreignObject`（排版是一段 HTML）→ 把里面那段剥出来给 `QTextDocument`。

    为什么要剥：卡片模板 `{% extends "share/_base.svg" %}`，SVG 那一层除了 `foreignObject` 一个元素都没有，
    `QSvgRenderer` 画出来是**空白**；网页那边是 `fetch` 拿 SVG 源码 → `new Image()` 用 `data:` 网址解码
    （浏览器认 `foreignObject`）→ `canvas` 画成 2 倍 PNG。Qt Widgets 里没有浏览器，
    于是退而求其次：把 HTML 那段交给 Qt 自带的 `QTextDocument`（它认 HTML + CSS 的子集）——
    颜色、数字、内嵌的头像和铭牌都对，`flex` / `grid` 会退成竖着排。
    第 6 轮打包时要是愿意背 `PySide6-WebEngine`（一百多兆），`SharePreview` 换成
    `QWebEngineView.load(url)` 就是和网页一模一样的画面，这个函数留着当没装时的退路。
    """
    _, _, rest = str(svg).partition("<foreignObject")
    body = rest.partition("</foreignObject>")[0]
    return body.partition(">")[2] if ">" in body else body


def fetch_card(url, timeout=SHARE_TIMEOUT):
    """拿一张卡片的 SVG 源码（面板那个 `/share/….svg` 网址）。壳里不走 pywebview 的 `api.save_image`，
    直接问本机那个 Flask——和网页拿的是同一份。"""
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


class SharePreview(_Themed, QWidget):
    """卡片预览（`.share-preview`：一个有边框、内嵌底色的框，图居中）。

    网页是 `<img src="/share/today.svg?name=1">`（浏览器把 SVG 当图片画）；
    壳里用 `QTextDocument` 画剥出来的 HTML，按宽度等比缩到框里。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSharePreview")
        #: `_share.html:31` 那个 `alt="要分享的图片"` —— 读屏软件念得出这块是什么。
        #: 壳里原来没有 accessibleName，那一片是纯 `paintEvent` 画的，读屏念「未命名」
        self.setAccessibleName("要分享的图片")
        self._doc = None
        self._size = (720, 405)  # 卡片本身的大小（导出 PNG 时按它算 2 倍）
        self.setMinimumHeight(160)

    def sizeHint(self):
        return QSize(SHARE_DLG_W - 2 * SHARE_PREVIEW_PAD, SHARE_MAX_H)

    def set_card(self, svg, size=None):
        """摆上一张卡片（`svg` 是源码，`size` 是 `(宽, 高)`）。"""
        if size:
            self._size = (int(size[0]), int(size[1]))
        doc = QTextDocument()
        doc.setDefaultFont(qt_theme.number_font(qt_theme.FONT_PX))
        # 钉住卡片本身的宽度（`.card { width: 720px }`）：QTextDocument 默认按内容的最小宽度排，
        # 卡片会缩成一条 204 像素宽的窄柱子。钉住以后里面的 div 才按 720 排（flex 不支持，只能竖着排）
        doc.setTextWidth(float(self._size[0]))
        doc.setHtml(SHARE_HTML.format(card_html(svg)))
        self._doc = doc
        self.updateGeometry()
        self.update()

    def clear_card(self):
        self._doc = None
        self.update()

    def paintEvent(self, event):
        box = qt_theme.colors(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(box["border"]), 1))
        painter.setBrush(QColor(box["inset"]))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        if self._doc is None:
            painter.end()
            return
        doc_h = max(1.0, float(self._doc.size().height()))
        card_w, card_h = self._size
        # 框里可用多大（左右各 SHARE_PREVIEW_PAD 的内边距）
        room_w = max(40, self.width() - 2 * SHARE_PREVIEW_PAD)
        room_h = max(40, self.height() - 2 * SHARE_PREVIEW_PAD)
        scale = min(room_w / max(1.0, float(card_w)), room_h / doc_h, 1.0)
        draw_w = card_w * scale
        draw_h = doc_h * scale
        painter.translate(SHARE_PREVIEW_PAD + (room_w - draw_w) / 2.0,
                          SHARE_PREVIEW_PAD + (room_h - draw_h) / 2.0)
        painter.scale(scale, scale)
        self._doc.drawContents(painter, QRectF(0, 0, card_w, doc_h))
        painter.end()

    def export_image(self):
        """2 倍大小的 PNG（网页那边 canvas 是 `o.w * 2`）。竖排以后内容比卡片高，高度就按内容算。"""
        if self._doc is None:
            return None
        card_w, card_h = self._size
        doc_h = max(float(card_h), float(self._doc.size().height()))
        image = QImage(int(card_w * SHARE_SCALE), int(doc_h * SHARE_SCALE), QImage.Format.Format_ARGB32)
        image.fill(QColor("#0D0F13"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(float(SHARE_SCALE), float(SHARE_SCALE))
        self._doc.drawContents(painter, QRectF(0, 0, card_w, doc_h))
        painter.end()
        return image


class ShareDialog(_Themed, QDialog):
    """分享战绩（`_share.html` 的 `share_dialog`）：选哪一种卡片、预览、图上写不写游戏名、复制 / 保存。

    `share` 是 `summary()` 给的那一坨（`{"player": 游戏名或 None, "options": [一种卡片一个]}`）；
    `base` 是面板的网址前缀（`options` 里的 `url` 是相对路径，如 `/share/today.svg?range=30`）；
    `fetch` 拿 SVG 源码的函数，测试里注入一个就不用真起服务器。

    ⚠ 第 479 轮复查（P2 aria-label 面）：`_share.html:20` 1 条 aria-label——分享哪一种
    （:20 share-kinds radiogroup → :2921 title.setAccessibleDescription 顶着，QTabBar
    顶着选项）。壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """
    DIALOG_WIDTH = 800  # 网页 `.dialog` 那一档的宽

    def __init__(self, share, base=None, fetch=None, save_dialog=None, parent=None):
        """`save_dialog` 换掉「另存为」那一步（测试里不用真弹 Windows 的对话框）。"""
        QDialog.__init__(self, parent)
        self.setObjectName("evoShareDialog")
        self.setWindowTitle("分享战绩")
        self._share = share or {}
        self._base = (base or "").rstrip("/")
        self._fetch = fetch or fetch_card
        self._save_dialog = save_dialog
        self._error = False
        self._picked = None  # 测试和「点复制 / 保存」共用：当前那一种卡片
        self._loaded = None  # 上一次取的网址：换主题、setCurrentIndex 的信号都会绕回来一次

        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        title = QLabel("分享战绩")
        title.setObjectName("evoDlgTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.options = list((self._share or {}).get("options") or [])
        # 默认停在第一个没被禁用的（模板里 `share.options|selectattr('disabled','none')|first`）
        first = next((o for o in self.options if not o.get("disabled")), (self.options or [None])[0])
        self._tabs = QTabBar()
        self._tabs.setObjectName("evoSchedTabs")
        self._tabs.setExpanding(False)
        self._tabs.setDrawBase(False)
        for index, option in enumerate(self.options):
            self._tabs.addTab(option.get("label") or option.get("kind") or "")
            if option.get("disabled"):
                # `.share-kinds label.disabled { opacity: .45; cursor: default }` + title 写原因
                self._tabs.setTabToolTip(index, str(option["disabled"]))
                self._tabs.setTabEnabled(index, False)
        self._tabs.currentChanged.connect(self._changed)
        head.addWidget(self._tabs)
        #: ⚠ 第 114 轮：`_share.html:24` 那个 `{% if share.options|length < 2 %} hidden` ——
        #: 只有一种卡片的时候**那一排整个藏起来**（战绩页就只有「单局战绩」一种）。
        #: 壳里原来永远摆着：一个只有一格的 QTabBar，看着像个能点的分类条、其实点不了别的
        self._tabs.setVisible(len(self.options) > 1)
        box.addLayout(head)
        self.tabs = self._tabs
        #: ⚠ 第 114 轮：`:20` `{% comment %} 打开时焦点在标题上（和"检测到新的玩家名"弹窗一样），
        #: 按 Tab 到选项和按钮 {% endcomment %}` + `:22` `<h2 id="h-share" tabindex="-1" autofocus>`。
        #: 壳里那个标题是个光 `QLabel`、不聚焦 → 框弹出来焦点落在**最后加进去的那颗**
        #: （复制图片），按回车就是复制
        #: ⚠ 第 362 轮复查：`base.html:460` `#evo-dialog-title` tabindex="-1"
        #: （通用 dialog 标题占位）+ `:408` h-name-dialog tabindex="-1" autofocus
        #: ——网页 dialog 打开焦点落标题。壳里 title setFocusPolicy(StrongFocus)
        #: 可聚焦 + showEvent focus 落标题（tabindex 等价，114/252 已收，这条是复查）
        title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        title.setAccessibleName("分享战绩")
        title.setAccessibleDescription("分享哪一种卡片、预览、复制或者保存")

        self.preview = SharePreview()
        self.preview.set_theme(self._theme)
        box.addWidget(self.preview, 1)

        self.name_row = None
        self.name_box = None
        player = self._share.get("player")
        if player:
            self.name_box = QCheckBox()
            self.name_box.setObjectName("evoShareName")
            self.name_box.setChecked(True)
            self.name_box.toggled.connect(self._changed)
            self.name_row = QHBoxLayout()
            self.name_row.setSpacing(8)
            self.name_row.addWidget(self.name_box)
            hint = QLabel(f"在图上显示我的游戏名（{player}）")
            hint.setObjectName("evoShareHint")
            hint.setTextFormat(Qt.TextFormat.PlainText)
            self.name_row.addWidget(hint)
            self.name_row.addStretch(1)
            box.addLayout(self.name_row)

        note = QLabel("队友只显示传奇和这局的数据，不写名字。")
        note.setProperty("muted", True)
        note.setObjectName("evoShareNote")
        box.addWidget(note)

        self.review_row = QLabel()
        self.review_row.setObjectName("evoShareReview")
        box.addWidget(self.review_row)
        self.review_row.setVisible(False)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.status = QLabel()
        self.status.setObjectName("evoShareStatus")
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("evoGhost")
        close_btn.setProperty("_evo_hand_cursor", True)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        foot.addWidget(close_btn)
        self.save_btn = QPushButton("保存图片…")
        self.save_btn.setObjectName("evoRange")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save_btn.setProperty("_evo_hand_cursor", True)
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        foot.addWidget(self.save_btn)
        self.copy_btn = QPushButton("复制图片")
        self.copy_btn.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.copy_btn.setProperty("_evo_hand_cursor", True)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        foot.addWidget(self.copy_btn)
        box.addLayout(foot)

        self.close_btn = close_btn
        self._first = first
        if first is not None:
            index = self.options.index(first)
            self._tabs.setCurrentIndex(index)
        self.resize(SHARE_DLG_W, 640)
        self.reload()

    def showEvent(self, event):
        """打开时焦点在标题上（`_share.html:22` 那个 `autofocus` + `tabindex="-1"`）。

        和「检测到新的玩家名」那个弹窗一样：焦点落在标题上，按 Tab 到选项和按钮。
        不这么做的话焦点落在**最后 addWidget 的那颗**（复制图片）—— 框一弹出来按回车就复制。"""
        QDialog.showEvent(self, event)
        for child in self.findChildren(QLabel):
            if child.objectName() == "evoDlgTitle":
                child.setFocus()
                break

    # ---------- 数据 ----------
    def current_option(self):
        index = self._tabs.currentIndex()
        if 0 <= index < len(self.options):
            return self.options[index]
        return None

    def _card_url(self, option=None):
        option = option or self.current_option()
        if not option:
            return ""
        url = f"{self._base}{option.get('url') or ''}"
        return url + ("&" if "?" in url else "?") + "name=" + ("1" if self.name_on() else "0")

    def name_on(self):
        return bool(self.name_box is None or self.name_box.isChecked())

    def reload(self):
        """换一种卡片、或者改「显示游戏名」时重画预览（网页那边的 `preview()`）。"""
        option = self.current_option()
        self._picked = option
        if option is None:
            self.preview.clear_card()
            return
        review = int(option.get("review") or 0)
        self.review_row.setText(f"其中有 {review} 局待确认，确认后图上的数字更准。")
        self.review_row.setVisible(review > 0)
        self._say("")
        url = self._card_url(option)
        if url == self._loaded:  # 同一个网址刚取过（setCurrentIndex 的信号 + 这里的 reload 会撞一次）
            return
        self._loaded = url
        try:
            svg = self._fetch(url)
        except Exception:  # 面板还没起来、网址 404：框里空着，提示走状态行
            self.preview.clear_card()
            return
        self.preview.set_card(svg, (option.get("w"), option.get("h")))

    def _changed(self, _value=None):
        self.reload()

    def _say(self, text, error=False):
        """状态行（`.share-status`，出错时换成 `.share-error` 那个红）。"""
        self.status.setText(text)
        self._error = bool(error)
        c = qt_theme.colors(self._theme)
        self.status.setStyleSheet(f"color: {c['bad'] if error else c['good']}")

    # ---------- 复制、保存 ----------
    def png_image(self):
        return self.preview.export_image()

    def _set_busy(self, on):
        """`busy(on)`（`:117`）：生成图片那一下把「复制图片」「保存图片…」「关闭」三颗都禁用。

        网页那边是异步的（`fetch` + `canvas`），所以那一下看得见；壳里 `QImage.save()` 是同步的，
        但状态行那句「正在生成图片…」得先写上去（`:126` `say("正在生成图片…")`）。"""
        for button in (self.copy_btn, self.save_btn, self.close_btn):
            button.setEnabled(not on)

    def _copy(self):
        image = self.png_image()
        if image is None:
            self._say(SHARE_COPY_FAILED, True)
            return
        self._set_busy(True)
        self._say(SHARE_LOADING)
        QApplication.processEvents()
        clip = QApplication.clipboard()  # 没有剪贴板（测试里的极端情况）就当复制失败
        if clip is None:
            self._set_busy(False)
            self._say(SHARE_COPY_FAILED, True)
            return
        clip.setImage(image)
        self._set_busy(False)
        self._say(SHARE_COPIED)

    def _save(self):
        image = self.png_image()
        if image is None:
            self._say(SHARE_SAVE_FAILED, True)
            return
        option = self._picked or {}
        default = option.get("file") or "Evo战绩.png"
        self._say(SHARE_LOADING)
        self._set_busy(True)
        try:
            picker = self._save_dialog or QFileDialog.getSaveFileName
            path, _filter = picker(self, "保存图片", default, "PNG 图片 (*.png)")
            if not path:
                return
            if image.save(str(path), "PNG"):
                self._say(SHARE_DONE.format(path))
            else:
                self._say(SHARE_SAVE_FAILED, True)
        finally:
            self._set_busy(False)

    # ---------- 主题 ----------
    def apply_theme(self):
        self.preview.set_theme(self._theme)
        self._say(self.status.text(), self._error)  # 红绿跟着主题走
        self.update()

    def current_page(self):
        return self.current_option()


# ---------- 关注我、Evo Pool、自选日期 ----------


def open_browser(url):
    """链接交给系统浏览器（网页那边是 `target="_blank"`，Evo 自己不联网）。"""
    QDesktopServices.openUrl(QUrl(url))


class FollowButton(_Themed, QPushButton):
    """「关注我」里的一个按钮：单色图标（`brands/*.svg` 是 `fill="currentColor"`，跟着字色换）+ 名字 + ↗。
    图标只是装饰、名字就在旁边（2026-11-15 用户要求去掉「关注我」那三个字，读屏软件照样念得出）。"""

    opened = Signal(str)

    def __init__(self, link):
        super().__init__(f"{link.get('name')} ↗")
        self._link = link or {}
        self.setObjectName("evoFollow")
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(FOLLOW_ICON, FOLLOW_ICON))
        self.clicked.connect(self._open)

    def _open(self):
        self.opened.emit(str(self._link.get("url") or ""))

    def apply_theme(self):
        """图标跟着字色重画（QSS 换不了图标的颜色）。读屏时图标是装饰，文字照旧。"""
        icon = qt_theme.brand_pixmap(STATIC / "brands" / str(self._link.get("icon") or "").rsplit("/", 1)[-1],
                                     self.colors()["text"], FOLLOW_ICON)
        self.setIcon(QIcon(icon))


class FollowCard(_Themed, QFrame):
    """关注我：开发者的 B 站、小黑盒主页、Evo 官网和 Oopz 频道。有对局时在左列「最近对局」下面，
    没有对局时在提示下面（2026-10-28 用户要求放左边一列）。四个按钮平分一行宽（`.btn { flex: 1 1 auto }`）。"""

    opened = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("evoFollowCard")
        self.setProperty("card", True)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # padding 在 QSS 里（16px 24px），再写一遍就叠成 32
        box.setSpacing(10)
        self._buttons = []
        self._box = box

    def set_links(self, links=FOLLOW_LINKS):
        while len(self._buttons) < len(links):
            button = FollowButton(links[len(self._buttons)])
            button.opened.connect(self.opened.emit)
            self._box.addWidget(button, 1)
            self._buttons.append(button)
        for index, (button, link) in enumerate(zip(self._buttons, links)):
            button.setVisible(True)
            button._link = link
            button.setText(f"{link.get('name')} ↗")
            button.apply_theme()
        for button in self._buttons[len(links):]:
            button.setVisible(False)


class PoolStrip(_Themed, QFrame):
    """段位卡和统计条之间那一条：「Evo 的识别有问题？前往：Evo Pool ↗ 帮助我快速校准模型！」"""

    opened = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("evoPoolStrip")
        self.setProperty("card", True)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)  # padding 6px 20px 在 QSS 里
        box.setSpacing(10)
        lead = QLabel("Evo 的识别有问题？前往：")
        lead.setProperty("muted", True)
        self.btn = QPushButton("Evo Pool ↗")
        self.btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.btn.setProperty("_evo_hand_cursor", True)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setIconSize(QSize(20, 20))
        self.btn.setIcon(QIcon(qt_theme.brand_pixmap(STATIC / "brands" / "evo.svg",
                                                     qt_theme.colors(self._theme)["text"], 20)))
        self.btn.clicked.connect(lambda _checked=False: self.opened.emit(POOL_URL))
        #: ⚠ 第 299 轮：`_pool.html:31` pool-open JS setAttribute("aria-expanded")
        #: ——网页读屏念「已展开」。壳里 btn 是普通 QPushButton（点开浏览器），
        #: 补 accessibleDescription 报展开态
        self.btn.setAccessibleDescription("已展开")
        tail = QLabel("帮助我快速校准模型！")
        tail.setProperty("muted", True)
        box.addWidget(lead)
        box.addWidget(self.btn)
        box.addWidget(tail)
        box.addStretch(1)


class RangePickDialog(QDialog):
    """自选日期：从 / 到两个日期框、一句说明、「取消」「查看」。
    网页那边是 `<details>` 里的一个 GET 表单（`?from=…&to=…`），壳里是模态对话框；
    网页那个脚本的规矩也搬过来：「从」挪到「到」后面时「到」跟着走，反过来也一样，免得选出一段倒着的日期。"""

    def __init__(self, pick, parent=None):
        super().__init__(parent)
        self.setWindowTitle("自选日期")
        self.setObjectName("evoRangePickDialog")
        pick = pick or {}
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 16, 16, 16)  # .range-pick-pop { padding: 16px }
        box.setSpacing(12)
        fields = QHBoxLayout()
        fields.setSpacing(12)
        self._from = self._field(fields, "从", pick, "from")
        self._to = self._field(fields, "到", pick, "to")
        box.addLayout(fields)
        note = QLabel("每天从早上 5 点算起，打到凌晨的局仍算前一天")
        note.setObjectName("evoRangePickNote")
        box.addWidget(note)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("evoGhost")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("查看")
        ok.setObjectName("evoRange")
        ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        box.addLayout(buttons)
        # 互相挪（blockSignals 挡回环）
        self._from.dateChanged.connect(self._moved_from)
        self._to.dateChanged.connect(self._moved_to)

    def _field(self, box, title, pick, key):
        cap = QLabel(title)
        cap.setProperty("muted", True)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        edit = QDateEdit(QDate.fromString(str(pick.get(key)), "yyyy-MM-dd"))
        edit.setCalendarPopup(True)  # PySide6 里没有 QCalendarPopup 这个类，只有这个方法
        edit.setDisplayFormat("yyyy-MM-dd")
        low = QDate.fromString(str(pick.get("min")), "yyyy-MM-dd")
        high = QDate.fromString(str(pick.get("max")), "yyyy-MM-dd")
        if low.isValid():
            edit.setMinimumDate(low)
        if high.isValid():
            edit.setMaximumDate(high)
        column.addWidget(cap)
        column.addWidget(edit)
        cap.setBuddy(edit)
        box.addLayout(column, 1)
        return edit

    def _moved_from(self, value):
        if self._to.date() < value:
            self._to.setDate(value)

    def _moved_to(self, value):
        if self._from.date() > value:
            self._from.setDate(value)

    def dates(self):
        """(从, 到) 两个 ISO 日期字符串（前后写反了照网页那个 custom_dates 认）。"""
        first = self._from.date().toString("yyyy-MM-dd")
        last = self._to.date().toString("yyyy-MM-dd")
        return (last, first) if last < first else (first, last)


class RangePick(_Themed, QPushButton):
    """范围按钮旁边的「自选日期」：点开是两个日期框和「查看」按钮。
    （和别的按钮一样标成选中，`range_label()` 那一份：同年写 11/01 – 12/18，跨年各写年。）

    ⚠ 第 436 轮复查：`_range.html:19` 1 处 aria-hidden="true"——range-pick summary 里
    那个 16px 的日历图标 svg（「自选日期」文字左边那个）。壳里那批是 QPushButton 文字
    顶着——读屏只念按钮名「自选日期」，图标 svg 天然不念（aria-hidden 等价，这条是复查）。
    """

    picked = Signal(str, str)

    def __init__(self):
        super().__init__("自选日期")
        self.setObjectName("evoRangePick")
        self.setCheckable(True)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._open)
        self._pick = {}
        self._on = False
        self._range = DEFAULT_RANGE

    def set_pick(self, pick, range_key):
        """`pick` 是 `panel_ranges.range_pick()` 那一份（on / from / to / min / max）。
        选中时按钮写是哪几天、悬停写「自选日期：起 到 止」；没选中时和别的范围按钮不一样，
        写的是这一格干什么用的。"""
        self._pick = pick or {}
        self._on = bool(self._pick.get("on"))
        self._range = range_key
        self.setText(range_label(range_key) if self._on else "自选日期")
        self.setChecked(self._on)
        titles = range_titles(range_key) if self._on else {}
        self.setToolTip(str(titles.get(range_key) or "任选一段日期，看这段时间的 RP 走势和战绩"))

    def _open(self):
        dialog = RangePickDialog(self._pick, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            first, last = dialog.dates()
            self.picked.emit(first, last)



# ---------- 整页 ----------


#: ⚠ 第 145 轮（下半）：`overview.html:78-87` 那两层雪。第一层 22 片（3×3、远）、
#: 第二层 10 片（9×9、近、十字形 clip-path）。位置是百分比（`--x` / `--y`）
SNOW_FAR = [(0.4, 16), (0.2, 35), (0.6, 68), (0.2, 86), (14, 15), (21, 8), (30, 25), (37, 17),
            (42, 30), (48, 23), (52, 12), (58, 28), (63, 17), (67, 22), (72, 12), (76, 26),
            (84, 16), (93, 23), (99.5, 16), (99.2, 43), (99.6, 60), (99.4, 86)]
SNOW_NEAR = [(0.1, 50), (0.3, 77), (25, 21), (44, 12), (56, 26), (70, 27), (82, 11), (95, 19),
             (99.2, 34), (99.4, 71)]


class SnowBackground(QWidget):
    """⚠ 第 145 轮（下半）：`overview.html:76-88` 那个 `.christmas-background`（两层雪）+
    `:312-349` 那段 `is-snowing` 逻辑。

    网页：两层各一堆 `<span>`（远 22 片 3×3、近 10 片 9×9 十字形），绝对定位 `inset: 0 -12px`、
    `max-height: min(78vh, 560px)`、`pointer-events: none`、`z-index: -1` 垫在整页底下。
    飘的条件（`:318` `canSnow()`）：`!stopped && visibilityState === 'visible' && motion.matches`
    —— 还要 `:327` 那个 fetch `/esports/game` 问一句游戏没在跑（`running === false`）才 `is-snowing`。
    动画（`style_overview.css:153-163`）：两层错开淡入淡出（远 8s、近 6s delay -3s），
    `--snow-start`/`--snow-end` 位移，15%/85% 之间满 opacity。

    壳里：两层各一堆 `QLabel`（pixmap 画点/十字），`QTimer` 逐帧挪 + 淡入淡出。
    游戏检测走 `game_detect.game_running()`（网页那个 fetch 的壳里版），每 5 秒问一次
    （`:335` `setInterval(check, 5000)`）。`showEvent` 才开（网页是 `visibilitychange` + `pageshow`）。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSnowBackground")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._flakes = []  # (label, x_pct, y_pct, layer)
        self._phase = 0.0  # 0..1 动画相位
        self._snowing = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._check_timer = QTimer(self)
        self._check_timer.timeout.connect(self._check_game)
        self._build()

    def _build(self):
        colors = qt_theme.colors(getattr(self, "_theme", None) or qt_theme.current())
        snow_color = QColor(colors.get("text", "#E2F5ED"))
        for layer, flakes, px in ((0, SNOW_FAR, 3), (1, SNOW_NEAR, 9)):
            for x, y in flakes:
                flake = QLabel(self)
                flake.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self._flakes.append((flake, x, y, layer))
        self._paint_flakes(snow_color)

    def _paint_flakes(self, color):
        for flake, _x, _y, layer in self._flakes:
            px = 3 if layer == 0 else 9
            pix = QPixmap(px, px)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            if layer == 0:
                p.drawEllipse(0, 0, px, px)
            else:
                #: 近层十字形（`style_overview.css:134-136` clip-path polygon）
                from PySide6.QtGui import QPolygonF
                from PySide6.QtCore import QPointF
                s = px
                pts = [(0.36, 0.0), (0.64, 0.0), (0.64, 0.36), (1.0, 0.36), (1.0, 0.64),
                       (0.64, 0.64), (0.64, 1.0), (0.36, 1.0), (0.36, 0.64), (0.0, 0.64),
                       (0.0, 0.36), (0.36, 0.36)]
                p.drawPolygon(QPolygonF([QPointF(a * s, b * s) for a, b in pts]))
            p.end()
            flake.setPixmap(pix)
            flake.setFixedSize(px, px)

    def _place(self):
        """按百分比摆每一片（`--x` / `--y`）。"""
        w, h = self.width(), self.height()
        for flake, x, y, _layer in self._flakes:
            flake.move(int(x / 100 * w), int(y / 100 * h))

    def _tick(self):
        """动画一帧（`style_overview.css:158-163` christmas-fall）：相位 0→1，
        两层各自 translate（远 ±10/±24、近 ±18/±42）+ opacity 0→1→0（15%/85% 之间满）。

        壳里 12fps（96 帧 ≈ 8s），网页 rAF 60fps —— 省点 CPU（原则 2）。
        opacity 用 `QGraphicsOpacityEffect`（QLabel 子控件没有 windowOpacity）。"""
        from PySide6.QtWidgets import QGraphicsOpacityEffect

        self._phase = (self._phase + 1.0 / 96) % 1.0
        t = self._phase
        for flake, x, y, layer in self._flakes:
            if layer == 0:
                dx, dy = -10 + 20 * t, -24 + 48 * t
            else:
                dx, dy = -18 + 36 * t, -42 + 84 * t
            flake.move(int(x / 100 * self.width() + dx), int(y / 100 * self.height() + dy))
        #: opacity：0→1（0..0.15）、1（0.15..0.85）、1→0（0.85..1）
        if t < 0.15:
            alpha = t / 0.15
        elif t > 0.85:
            alpha = (1 - t) / 0.15
        else:
            alpha = 1.0
        for flake, _x, _y, layer in self._flakes:
            base = 0.31 if layer == 0 else 0.49
            eff = flake.graphicsEffect()
            if eff is None:
                eff = QGraphicsOpacityEffect(flake)
                flake.setGraphicsEffect(eff)
            eff.setOpacity(base * alpha)

    def _check_game(self):
        """每 5 秒问一次游戏在不在跑（`:327` 那个 fetch `/esports/game`）。"""
        try:
            import game_detect
            running = game_detect.game_running()
        except Exception:  # noqa: BLE001
            running = True
        self._set_snowing(not running)

    def _set_snowing(self, on):
        on = bool(on)
        if on == self._snowing:
            return
        self._snowing = on
        if on:
            self._timer.start(83)  # ~12fps
        else:
            self._timer.stop()
            for flake, _x, _y, _layer in self._flakes:
                flake.hide()
        if on:
            for flake, _x, _y, _layer in self._flakes:
                flake.show()

    def showEvent(self, event):
        QWidget.showEvent(self, event)
        self._place()
        self._check_game()
        self._check_timer.start(5000)

    def hideEvent(self, event):
        self._check_timer.stop()
        self._timer.stop()
        QWidget.hideEvent(self, event)

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        self._place()


class ChristmasGreeting(_Themed, QFrame):
    """⚠ 第 145 轮：`overview.html:89-92` 那个 `<header class="christmas-greeting">`。

    h1「圣诞快乐」（`clamp(27px, 3vw, 38px)`，`style_overview.css:127`，下面一条 34×2 的
    渐变线 `:128-129`）+ 右边那张插画（`:130-132` `.christmas-scene`：绝对定位右边、
    `width: min(53%, 430px)`、`max-height: 148px`、`opacity: .64`、底部 mask 渐隐）。
    网页是 `.page:has(> .christmas-background)` 那一档相对定位 —— 壳里 greeting 自己
    就是容器：插画 `QLabel` 叠在右边（`lower()` 垫底、`stackUnder` 不行因为只有一层），
    字压在上面。窗口期外（`qt_theme.is_christmas()` 假）整块不建。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoChristmasGreeting")
        self.setMinimumHeight(110)  # `style_overview.css:121` min-height: 110px
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        #: h1「圣诞快乐」
        self.title = QLabel(qt_theme.CHRISTMAS_GREETING)
        self.title.setObjectName("evoChristmasTitle")
        self.title.setAccessibleName(qt_theme.CHRISTMAS_GREETING)
        #: 插画（右边、垫底）
        self.scene = QLabel(self)
        self.scene.setObjectName("evoChristmasScene")
        self.scene.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.scene.setScaledContents(False)
        self._load_scene()
        box.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addStretch(1)

    def _load_scene(self):
        from PySide6.QtGui import QPixmap

        path = qt_theme._static_file(qt_theme.CHRISTMAS_SCENE)
        if path is None:
            return
        pix = QPixmap(str(path))
        if pix.isNull():
            return
        #: `:130-131` `width: min(53%, 430px); max-height: 148px; object-fit: contain`
        scaled = pix.scaled(430, 148, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self.scene.setPixmap(scaled)
        self.scene.setFixedSize(scaled.size())
        #: 字压在上面（网页 `.christmas-greeting` 是 relative、`.christmas-scene` 是 absolute z-index:-1）
        self.title.raise_()

    def resizeEvent(self, event):
        #: 窗口窄的时候插画跟着缩（网页 `width: min(53%, 430px)`）
        from PySide6.QtGui import QPixmap

        QFrame.resizeEvent(self, event)
        if self.scene.pixmap() is None:
            return
        path = qt_theme._static_file(qt_theme.CHRISTMAS_SCENE)
        if path is None:
            return
        pix = QPixmap(str(path))
        if pix.isNull():
            return
        wide = min(int(self.width() * 0.53), 430)
        #: ⚠ `qt_squeeze` 溢出：网页 `.christmas-scene` `max-height: 148px` 但
        #: `.christmas-greeting` `min-height: 110px` —— 148 高的图压在 110 高的爹身上，
        #: CSS 不 clip（absolute + 无 overflow）所以网页看不出、壳里尺子算「孩子越出爹」。
        #: 缩到爹那么高（110），宽按比例跟着
        tall = min(148, max(self.height(), 110))
        scaled = pix.scaled(wide, tall, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self.scene.setPixmap(scaled)
        self.scene.setFixedSize(scaled.size())
        self.scene.move(self.width() - scaled.width(), 0)
        self.title.raise_()


class OverviewPage(_Themed, QWidget):
    """总览页：范围按钮 + 上面两块（段位卡、走势）+ 统计条 + 下面两块（最近对局、传奇表现）。

    ⚠ 第 434 轮复查：`_share.html:8` 1 处 aria-hidden="true"——share_button 宏里那个 15px
    的分享图标 svg（「分享」/「分享这局」按钮内部）。壳里那批是 share_btn（QPushButton）
    文字顶着——读屏只念按钮名「分享」，图标 svg 天然不念（aria-hidden 等价，这条是复查）。
    ⚠ 第 434 轮复查：`_share.html:8` 1 处 aria-hidden="true"——share_button 里那个 18 的分享图标 svg（「分享」/「分享这局」按钮内部）。壳里那批全是 QLabel 文字顶着——读屏只念按钮名「分享」，图标 svg 天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 451 轮复查（P2 aria-label 面）：`overview.html` 7 条 aria-label 壳侧对账——
    关注我、官方合作小程序（:16 → follow 卡顶着）· 当前段位（:107 → :3953 rank 卡）·
    RP 走势（:151 → chart 卡）· 走势图 svg（:160 → CHART_ARIA :440/:450/:521）·
    模式（:195 → 模式 seg 顶着）· 最近对局（:220 → :559 list 卡）· 传奇表现（:257 →
    LegendCard :727）——壳侧 accessibleName/标题 QLabel 全顶着，读屏念名字（aria-label 等价）。
    """

    match_opened = Signal(str)  # 点最近对局的某一局 → 窗口切到战绩页并翻到那一局
    all_matches = Signal()  # "查看全部 →"
    review_clicked = Signal()  # "有 N 局待确认"横幅 → 战绩页只看待确认
    sched_clicked = Signal()  # 地图卡的"48 小时时间表"点开了（壳里自己弹对话框，这个信号给外面看）
    stats_clicked = Signal()  # 六维图的"详细 →" → 数据页

    def __init__(self, conn, parent=None, defer=True, panel_base=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        # 面板的网址前缀（分享卡片要 GET 本机那个 Flask 的 /share/….svg；窗口建页时传进来）
        self._panel_base = panel_base or ""
        self._range = DEFAULT_RANGE
        #: ⚠ 第 153 轮：统计模式筛选（`overview.html:193-201` 那个 `.ov-mode-bar`）——
        #: `summary()` 的 `mode_key` 第 141 轮就传回来了，壳里一直没人给值（None = 全部）
        self._mode_key = None
        self._data = {}
        self._defer = defer
        self._loaded = not defer
        self._screen = game_window.panel_view()  # 提示条要的两件事（建页时问一次，之后每 10 秒问一次）
        self._program_dir = None  # 程序文件夹写不写进去（只问一次，和面板那边一样缓存）

        # 网页那边 .content 是会滚的；这一页也套一层滚动区，内容比窗口高就滚，
        # 顺手把窗口最小高度按内容算的那份掐掉（不然 860 的窗口会被内容顶成 958）
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("evoOverviewBody")
        self.scroll.setWidget(body)
        shell.addWidget(self.scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[2])
        root.setSpacing(qt_theme.GAP)

        #: ⚠ 第 145 轮：`overview.html:76-93` 圣诞装饰（窗口期 12-23..28 才有）——
        #: 雪（`.christmas-background` 两层 32 片 + `is-snowing` 动画）垫在最底下，
        #: 贺卡（`<header class="christmas-greeting">`）压在雪上面（网页在 banner 和空卡**前面**）
        self.christmas = None
        self.snow = None
        if qt_theme.is_christmas():
            #: 雪垫在整页底下（网页 `position: absolute; z-index: -1; inset: 0 -12px`）——
            #: 壳里挂 body（滚动区里面那个内容 widget）上、`lower()` 垫底，不占 layout 格子。
            #: body 尺寸跟着内容变，雪跟着铺满（`_snow_resize` 接 body 的 resize）
            self.snow = SnowBackground(body)
            self.snow.setGeometry(0, 0, body.width(), body.height())
            self.snow.lower()
            body.installEventFilter(self)
            self.christmas = ChristmasGreeting(self)
            self.christmas.set_theme(self._theme)
            root.addWidget(self.christmas)

        # 顶部提示条（三条同一个样式、没有"知道了"）和"有 N 局待确认"横幅
        self.program_alert = ScreenAlert()
        self.screen_alert = ScreenAlert()
        self.windowed_alert = ScreenAlert()
        self.review = ReviewBanner()
        self.review.clicked.connect(self.review_clicked.emit)
        for alert in (self.program_alert, self.screen_alert, self.windowed_alert, self.review):
            alert.set_theme(self._theme)
            root.addWidget(alert)

        self.empty_card = QFrame()
        self.empty_card.setObjectName("evoEmptyCard")
        self.empty_card.setProperty("card", True)
        empty_box = QVBoxLayout(self.empty_card)
        empty_box.setContentsMargins(24, 40, 24, 40)
        self.empty_text = QLabel("Evo 当前还没有任何对局记录。")
        self.empty_text.setProperty("muted", True)
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_box.addWidget(self.empty_text)
        self.empty_card.setVisible(False)
        root.addWidget(self.empty_card)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.range_btns = {}

        top = QHBoxLayout()
        top.setSpacing(qt_theme.GAP)
        self.rank_card, self.rank_label, self.rank_name, self.rank_points, self.rank_badge = self._rank_card(top)
        self.chart_card, self.chart, self.foot = self._chart_card(top)
        # ⚠ 第 113 轮：范围那一排搬到「RP 走势」那张卡的抬头右边（`overview.html:134`）。
        # 顺序：先有卡片（`_chart_card` 留好 `chart_head_slot`），再建按钮塞进去；
        # 顶上那一行只留「查看全部 →」（网页那一条 banner 右边没有别的东西，
        # 那一个链接在「最近对局」抬头上 —— 见 `_recent_head`）
        for key, title in ranges_now().items():
            btn = QPushButton(title)
            btn.setObjectName("evoRange")
            btn.setCheckable(True)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.pick_range(k))
            self._group.addButton(btn)
            self.range_btns[key] = btn
            self.chart_head_slot.addWidget(btn)
        self.range_pick = RangePick()
        self.range_pick.set_theme(self._theme)
        self.range_pick.picked.connect(self.pick_custom)
        self.chart_head_slot.addWidget(self.range_pick)
        #: 折行要用每一颗的宽度（第 123 轮）
        self._head_items = [(btn, btn.sizeHint().width()) for btn in self.range_btns.values()]
        self._head_items.append((self.range_pick, 132))
        self._relayout_chart_head()
        # ⚠ 第 113 轮：「查看全部 →」搬进「最近对局」那张卡的抬头（`_recent_card`）——
        # 网页总览页顶上那一行**只有横幅**（`overview.html:76-79` 那条 banner-warn），
        # 右边没有东西
        self.top_cards = (self.rank_card, self.chart_card)
        self._top_box = top  # 窄屏那一档要翻方向（第 123 轮）
        #: ⚠ 第 123 轮：`.ov-top` 右那一格是 `minmax(0, 1fr)`（`style_overview.css:14`）——
        #: 走势卡里面那一排范围按钮（六颗 + 自选日期，`#evoRange` min-width 64）把卡片最小宽顶到
        #: **652**，1116 = 64 边距 + 380 段位 + 20 + 652。放开成 0：窄下来该挤的是那一排按钮
        #: （网页那边同理，`.range-btns` 不折行、挤的是格子），不是整张卡。
        #: ⚠ 光 `setMinimumWidth(0)` 不够 —— `QScrollArea` 拿 `widgetResizable` 那一支量的是
        #: **`sizeHint()`**（`QScrollAreaPrivate::updateWidgetPosition` 拿 `sizeHint` 当下限），
        #: 卡片 sizeHint 652 照样把 body 顶到 1116。`Ignored` 才是「布局不看我的 sizeHint」
        #: —— 统计条那六格第 100 轮办的同一件事
        self.chart_card.setMinimumWidth(0)
        self.chart_card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        #: ⚠ 第 123 轮第三版：折行**挂在卡片自己的 Resize 上**。`resizeEvent` 那一层进来时
        #: 布局还没重排、卡片还是上一档的宽度（抓图 1052 那张核了两遍：页面 824、卡应该 360，
        #: 读到 574 就按 574 排，塞进 360 的卡里六颗挤成一行、每颗只剩个笔画）。
        #: 卡片自己那一发 Resize 是布局排完之后来的，那才是真宽度
        self.chart_card.installEventFilter(self)
        #: ⚠ 第 121 轮：这一格原来是 `addLayout(top, 1)`（stretch 1）—— 窗口比内容高时
        #: 多出来的高度全塞给上面那两张卡。网页那边 `.ov-top` 是 grid、行高 auto（`style_overview.css:14`），
        #: **不拉伸**，多出来的留在页尾。更要紧的是**没有对局**那一支：`set_data()` 把上面两块
        #: 连同 `pool_strip`、统计条六格、最近对局、传奇表现全藏起来，只剩空卡 + 当前地图 + 赛季 +
        #: 猎杀线 + 关注我（模板 `:76-83`）—— 那个 stretch 落在一个**隐藏项**上，277 px 全变成
        #: 空卡底到当前地图顶之间的一块空白（量出来：空卡 y=40 h=92、当前地图 y=429，
        #: 中间 297 px；lead 第 120 轮那张图上是 110 px，同一个洞）。
        #: 改成 0 + 页尾一个 stretch：两态都对，洞永远在页尾
        root.addLayout(top, 0)

        # 段位卡和统计条之间那条（网页 .pool-strip，2026-12-03 用户要的）
        # ⚠ 第 109 类下半：`PoolStrip.opened` 声明了、按钮也 emit 了，**没有一个人接**
        # —— `qt_dead` 按出来是死的（隔壁 `PromoCard.opened`、`FollowCard.opened` 都接了）
        self.pool_strip = PoolStrip()
        self.pool_strip.set_theme(self._theme)
        self.pool_strip.opened.connect(open_browser)
        root.addWidget(self.pool_strip)

        # ---------- 统计模式那一格（`.ov-mode-bar`，`overview.html:193-201`）----------
        # ⚠ 第 153 轮：壳里整条没有 —— 网页 pool-strip 和 stat-row 中间那一排「统计模式」
        # （`:194` 那个 label + `:196-199` 全部 / 排位 / 匹配 / 外卡 / 其他 几颗，有说明的
        # 挂 title）。`summary()` 的 `mode_key` 第 141 轮就补回来了，壳里一直传 None。
        # ⚠ 懒 import：`qt_filters` 顶上有 `from qt_overview import _Themed` —— 模块级互引会炸
        from qt_filters import FilterSeg  # noqa: PLC0415

        self.modes = FilterSeg(items=(("", "全部"),) + tuple(MODES.items()), title="统计模式")
        self.modes.setObjectName("evoOverviewModes")
        self.modes.picked.connect(self._mode_picked)
        #: 模板 `:198`：有说明的那颗挂 title（`MODE_TITLES` 只有 other 一个）
        for _button, (_key, _name) in zip(self.modes._buttons, (("", "全部"),) + tuple(MODES.items())):
            if MODE_TITLES.get(_key):
                _button.setToolTip(MODE_TITLES[_key])
        root.addWidget(self.modes)

        self.stats = []
        #: ⚠ 第 123 轮：原来是 `QHBoxLayout`（永远一行六格）。`.stat-row` 是 grid，
        #: 窄屏 3 列、再窄 2 列（`style_motion.css:91` / `:98`）—— 换 `QGridLayout` 才能换列数。
        #: `spacing` 一个数管两个方向，网页那边 `gap: 12px` 也是横竖都 12
        stat_row = QGridLayout()
        stat_row.setSpacing(12)  # .stat-row { gap: 12px }
        self._stat_grid = stat_row
        self._stat_cols = 0
        for _ in range(STATS):
            card = QFrame()
            card.setProperty("card", True)
            card_box = QVBoxLayout(card)
            card_box.setContentsMargins(20, 18, 20, 18)  # .stat { padding: 18px 20px }
            card_box.setSpacing(4)
            label = QLabel()
            label.setProperty("muted", True)
            value = QLabel("—")
            value.setObjectName("evoStatValue")
            value.setFont(qt_theme.number_font(30))
            # 网页那边这一行是 repeat(6, 1fr)：格子跟着窗口缩，字不撑最小宽度（Ignored = 布局不看它的大小提示）。
            # 不设这一句，六个 30 像素的数字加内边距会把整个窗口顶宽 140 像素，标题栏的按钮区就出界了
            for widget in (label, value):
                widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            card_box.addWidget(label)
            card_box.addWidget(value)
            self.stats.append((label, value, card))
        self._relayout_stats(STATS)
        root.addLayout(stat_row)

        # 地图轮换和赛季倒计时在最近对局上面（网页那边是 .ov-main 那一列的顺序）；
        # 没有对局时上面两块和下面两块都收起，这两张照旧出现
        self.maps_card = MapsCard()
        self.maps_card.set_theme(self._theme)
        self.maps_card.maps_answered.connect(self.answer_maps)
        self.maps_card.sched_open.connect(self._open_schedule)
        #: 第 135 轮：到点挪了下一张 → 再下一趟真的（网页 `due = true` 收尾那一发）
        self.maps_card.maps_rotated.connect(self._rotate_refetch)
        self.season_card = SeasonCard()
        self.season_card.set_theme(self._theme)
        self.predator_card = PredatorCard()
        self.predator_card.set_theme(self._theme)
        self.predator_card.predator_answered.connect(self.answer_predator)
        self.predator_card.setVisible(False)
        self._predator_inputs = (None, None)
        self._maps = None  # map_rotation.card() 的最后一次结果，时间表要用里面的 schedule
        self._sched = None  # 开着的时间表对话框（tick 里喂"现在"）
        self._share = None  # summary() 给的 share 那一坨（player + options），右上角那个按钮的开关
        self._share_dialog = None  # 开着的分享对话框

        self.promo_card = PromoCard()
        self.promo_card.set_theme(self._theme)
        self.promo_card.setFixedWidth(SIDE_W)
        self.promo_card.opened.connect(open_browser)

        self.radar_card = RadarCard()
        self.radar_card.set_theme(self._theme)
        self.radar_card.stats_open.connect(self.stats_clicked.emit)
        self.radar_card.fetched.connect(self._radar_fetched)

        bottom = QHBoxLayout()
        bottom.setSpacing(qt_theme.GAP)
        self._bottom_box = bottom  # 窄屏那一档要翻方向（第 123 轮）
        left = QVBoxLayout()
        left.setSpacing(qt_theme.GAP)
        left.addWidget(self.maps_card)
        left.addWidget(self.season_card)
        self.recent_card, self.recent_list, self.recent_empty = self._recent_card()
        left.addWidget(self.recent_card)
        left.addWidget(self.predator_card)  # 猎杀线在最近对局下面（没对局时就在空卡下面）
        self.follow_card = FollowCard()  # 有对局时在猎杀线下面，没有对局时也在（网页两个分支都有它）
        # ⚠ 第 109 轮：`FollowCard.opened` 建好了没人接 —— 里面四个 FollowButton 各自
        # `self.opened.emit(url)` 到这一层就断了，四颗（B站 / 小黑盒 / Evo 官网 / Oopz）
        # 按下去什么都没发生。`PromoCard` 那一颗（Evo Pool ↗）是接了的，就漏了这一族
        self.follow_card.opened.connect(open_browser)
        self.follow_card.set_theme(self._theme)
        self.follow_card.set_links()
        left.addWidget(self.follow_card)
        bottom.addLayout(left, 1)
        self.recent_rows = []
        # 右列：赞助位 + 六维图 + 传奇表现（网页 .ov-side 就是这个顺序，清单空着时赞助位不占位置）
        side = QVBoxLayout()
        side.setSpacing(qt_theme.GAP)
        self.radar_card.setFixedWidth(SIDE_W)
        side.addWidget(self.promo_card)
        side.addWidget(self.radar_card)
        self.legend_card = LegendCard()
        self.legend_card.setFixedWidth(SIDE_W)
        side.addWidget(self.legend_card)
        side.addStretch(1)
        bottom.addLayout(side, 0)
        root.addLayout(bottom)
        #: ⚠ 第 121 轮：页尾这个 stretch 是上面那一笔的另一半 ——
        #: ⚠ 第 123 轮：这一族卡片的横向 sizePolicy 全放开。网页那边 `.ov-top` / `.ov-bottom` /
        #: `.ov-main` / `.ov-side` 四个 grid 的列全是 `minmax(0, 1fr)` 或 `minmax(0,1fr) 280-360`
        #: —— **窄下来该挤的是卡片里面的东西**（标签裁掉），不是整张卡把页面顶宽。
        #: 壳里原来每一张都是 Preferred：走势卡里那一排范围按钮（652）、赛季卡两个槽（528）、
        #: 当前地图三格（474）、关注我（510）各自把整页顶宽，量出来 1116 → 窗口 1052 以下冻住
        for card in (self.maps_card, self.season_card, self.recent_card, self.predator_card,
                     self.follow_card, self.pool_strip, self.review, self.empty_card):
            card.setMinimumWidth(0)
            card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        #: `.ov-bottom` 那个 grid 是 `align-items: start`（`style_overview.css:66`），
        #: 内容比窗口矮的时候多出来的留在下面，不摊给任何一张卡
        root.addStretch(1)

        # 每秒走（地图还剩多久、赛季倒计时）、每 10 秒问一次游戏窗口在哪块屏上
        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self.tick)
        self._poll = QTimer(self)
        self._poll.setInterval(10000)
        self._poll.timeout.connect(self.refresh_screen)
        # 今日两格也每 10 秒重算一次（网页那边是 GET /overview/today，同一个 today_summary）
        self._today = QTimer(self)
        self._today.setInterval(10000)
        self._today.timeout.connect(self._refresh_today)
        self._rows, self._lobby, self._account = [], [], {}
        self._apply_breakpoint()  # 建完就量一次（第一帧可能比 820 窄）

        if not defer:
            self.reload()

    # ---------- 窄屏那一档（第 123 轮）----------
    def _relayout_chart_head(self, card_width=None):
        """「RP 走势」抬头那一排范围按钮折行（`.card-head { flex-wrap: wrap }`）。

        网页那边 flex 一行放不下就换行；壳里 `QHBoxLayout` 不会折，六颗按钮加自选日期
        一共 552 像素，卡片压到 360 就把右边几颗裁掉。这里按卡片宽度贪心分成几行。
        ⚠ 8 像素以内不重排（拖窗口的时候每像素都会进 `resizeEvent`）。
        """
        items = getattr(self, "_head_items", None)
        if not items:
            return
        #: ⚠ 第 123 轮第二版：**不能用 `chart_card.width()`**。`resizeEvent` 是在页面那一层进来的，
        #: 那一刻布局还没重排、卡片还是上一档的宽度（抓图 1052 那张核出来：页面 824、
        #: 卡片应该是 360，可 `_relayout_chart_head` 读到的是 574 → 按 574 排成 4+2 两行，
        #: 塞进 360 的卡里每颗被压到 90，「本赛季」只剩个「赛」）。
        #: 从页面宽度推卡片宽度：左右各 24/40 边距，档 0 还要减掉段位卡 380 和那道 20 的缝
        if card_width is None:  # 从页面宽度推（`resizeEvent` 那一支）
            card_width = self.width() - qt_theme.CONTENT_PAD[0] - qt_theme.CONTENT_PAD[1]
            if self._mode < 1:
                card_width -= RANK_W + qt_theme.GAP
        width = card_width
        if abs(width - getattr(self, "_head_at", -1)) <= 8:
            return
        self._head_at = width
        avail = max(120.0, width - 48 - 120)  # 卡片 24+24 内边距，再让出「RP 走势」那一格
        rows = [[]]
        used = 0
        for widget, hint in items:
            if used + hint > avail and rows[-1]:
                rows.append([])
                used = 0
            rows[-1].append((widget, hint))
            used += hint + 6
        grid = self.chart_head_slot
        while grid.count():
            grid.takeAt(0)  # takeAt 不删控件（removeWidget 会删）
        for row, line in enumerate(rows):
            for col, (widget, _hint) in enumerate(line):
                grid.addWidget(widget, row, col)
        self._head_rows = len(rows)

    # ---------- 窄屏那一档 ----------
    def _relayout_stats(self, cols):
        """统计条换列数：6 → 3 → 2（`.stat-row` 那三个 `repeat()`）。

        ⚠ `QGridLayout.removeWidget()` 会**把控件删掉**（Qt 文档：`addWidget()` 加的就归它删）——
        用 `takeAt()` 只摘项不删控件，再按新列数塞回去。
        """
        if cols == self._stat_cols:
            return
        while self._stat_grid.count():
            self._stat_grid.takeAt(0)
        for col in range(cols):
            self._stat_grid.setColumnStretch(col, 1)
        for index, (_label, _value, card) in enumerate(self.stats):
            self._stat_grid.addWidget(card, index // cols, index % cols)
        self._stat_cols = cols

    def _apply_breakpoint(self):
        """按这一页的宽度换档（`BREAK_STACK` / `BREAK_STAT2`，抄 `style_motion.css:88-99`）。

        - 档 0（> 820）：`.ov-top` / `.ov-bottom` 两列，段位卡 `RANK_W`、右列三张 `SIDE_W`（照旧钉死）
        - 档 1（529–820）：两个 grid 折成**一列**（`setDirection(TopToBottom)`）、四张卡放开宽度、
          统计条 3 列
        - 档 2（≤ 528）：统计条 2 列、最近对局那一行藏「击杀/助攻/击倒」（`:99`）
        """
        width = self.width()
        mode = 2 if width <= BREAK_STAT2 else (1 if width <= BREAK_STACK else 0)
        if mode == self._mode:
            return
        self._mode = mode
        stacked = mode >= 1
        direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        self._top_box.setDirection(direction)
        self._bottom_box.setDirection(direction)
        self._relayout_stats((6, 3, 2)[mode])
        for card, fixed in ((self.rank_card, None if stacked else RANK_W),
                            (self.promo_card, None if stacked else SIDE_W),
                            (self.radar_card, None if stacked else SIDE_W),
                            (self.legend_card, None if stacked else SIDE_W)):
            card.setMinimumWidth(0 if fixed is None else fixed)
            card.setMaximumWidth(MAX_WIDTH if fixed is None else fixed)
        for row in self.recent_rows:
            row.kda.setVisible(mode < 2)

    def eventFilter(self, obj, event):
        #: 走势卡自己的宽度变了（布局排完之后）→ 按真宽度重排那一排范围按钮
        if obj is getattr(self, "chart_card", None) and event.type() == QEvent.Type.Resize:
            self._relayout_chart_head(self.chart_card.width())
        #: ⚠ 第 145 轮：body（滚动区里面那个内容 widget）尺寸变了 → 雪跟着铺满
        if getattr(self, "snow", None) is not None and obj is self.snow.parent() and event.type() == QEvent.Type.Resize:
            self.snow.setGeometry(0, 0, obj.width(), obj.height())
        return QWidget.eventFilter(self, obj, event)

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        self._relayout_chart_head()
        #: 网页那边这两个断点是 `@container page`（量 `.page` 那一格），壳里的等价物就是
        #: 这一页自己的宽度 —— `QScrollArea` 的视口给多宽就是多宽
        self._apply_breakpoint()

    # ---------- 搭起来 ----------
    def _rank_card(self, box):
        """段位卡：标题、铭牌 + 段位名和排位点数、底下三格 RP 小统计（贴着卡片底部）。"""
        rank = QFrame()
        rank.setProperty("card", True)
        rank.setFixedWidth(RANK_W)
        rank_box = QVBoxLayout(rank)
        rank_box.setContentsMargins(24, 24, 24, 24)
        rank_box.setSpacing(16)
        label_row = QHBoxLayout()
        label_row.setContentsMargins(0, 0, 0, 0)
        label_row.setSpacing(8)
        label = QLabel("当前段位")
        label.setProperty("muted", True)
        label.setObjectName("evoRankLabel")
        label_row.addWidget(label)
        label_row.addStretch(1)
        # `.share-corner { position: absolute; top: 14px; right: 14px }`：卡片右上角那个「分享」
        # （`overview.html` 88 行，`{% if share %}` 才有）。没有对局、或者选了「全部账号」时没有它
        self.share_btn = QPushButton("分享")
        self.share_btn.setObjectName("evoShareOpen")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.share_btn.setProperty("_evo_hand_cursor", True)
        self.share_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.share_btn.setToolTip("把战绩做成一张图片，发给别人")
        self.share_btn.clicked.connect(self._open_share)
        label_row.addWidget(self.share_btn)
        self.share_btn.setVisible(False)
        rank_box.addLayout(label_row)

        head = QHBoxLayout()
        head.setSpacing(18)  # .rank-head { gap: 18px }
        badge = RankBadge()
        badge.set_theme(self._theme)
        head.addWidget(badge)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        name = QLabel("—")
        name.setObjectName("evoRankName")
        points = QLabel()
        points.setObjectName("evoRankPoints")
        # 初始就当「空态」那一档：QSS 的 `#evoRankPoints[big="false"]` 是 13 px，
        # 不设这个属性的话第一次 polish 之前吃的是没有档位的那条规则。
        points.setProperty("big", False)
        points.setFont(qt_theme.number_font(28))
        # **读不出段位那一句要折行**（2026-12-21 第 64 轮 `tools/qt_audit.py --live` 抓的）：
        # 「本赛季还没有读到段位。回到大厅，或者每局结束后回一次大厅就能看到。」单行 924 px，
        # 这张卡只有 216 px 宽，没设 wordWrap 的话右边 700 多个字全裁掉，玩家只看得见
        # 「本赛季还没有读到」。有段位的时候那一格是「钻石 IV」+ 一个大数字，折行不影响。
        points.setWordWrap(True)
        text.addWidget(name)
        text.addWidget(points)
        text.addStretch(1)
        head.addLayout(text, 1)
        rank_box.addLayout(head, 1)  # .rank-card .rank-head { flex: 1 }

        mini = QHBoxLayout()
        mini.setContentsMargins(0, 18, 0, 0)  # .mini-stats { margin-top: 20px; padding-top: 18px; border-top }
        mini.setSpacing(28)
        self.mini = {}
        for key, title in (("range_rp", "RP"), ("today_rp", "今日 RP"), ("today_games", "今日局数")):
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            cap = QLabel(title)
            cap.setProperty("muted", True)
            cap.setObjectName("evoRankLabel")
            value = QLabel("—")
            value.setObjectName("evoMini")
            value.setFont(qt_theme.number_font(22))
            column.addWidget(cap)
            column.addWidget(value)
            mini.addLayout(column)
            self.mini[key] = (cap, value)
        rank_box.addLayout(mini)  # .rank-card .mini-stats { margin-top: auto }
        box.addWidget(rank)
        return rank, label, name, points, badge

    def _chart_card(self, box):
        chart = QFrame()
        chart.setProperty("card", True)
        chart_box = QVBoxLayout(chart)
        chart_box.setContentsMargins(24, 24, 24, 24)
        chart_box.setSpacing(16)
        # ⚠ 第 113 轮：范围那一排按钮在**这一张卡的抬头右边**（`overview.html:133-134`
        # `<div class="card-head"><h2>RP 走势</h2>{{ range_seg('overview') }}</div>`）——
        # 壳里原来把整排摆到页面顶上（段位卡和走势卡上面一行），抓图上那一行孤零零横在最上面，
        # 而「RP 走势」抬头右边是空的。这里只把位置换回来，建按钮还是 `build()` 里那一支
        # （`self.range_btns` / `self.range_pick` 由 `build()` 填），`_chart_card` 只留一个格子
        card_head = QHBoxLayout()
        card_head.setSpacing(8)
        card_head.addWidget(QLabel("RP 走势"), 0)
        #: ⚠ 第 145 轮：`overview.html:153` `{% if christmas_until %}` 那颗冬青（`.christmas-holly`：
        #: 右上 `-11px/-5px`、24×14 两片叶 + 两颗果）。壳里挂在抬头右边（网页是 absolute 定位
        #: 挂在 h2 上，壳里 h2 没有那个定位上下文，紧跟它摆一颗）
        if qt_theme.is_christmas():
            holly = QLabel(self)
            holly.setObjectName("evoChristmasHolly")
            holly.setPixmap(qt_theme.holly_pixmap(qt_theme.colors(self._theme).get("good", "#3BA55D"), 24))
            holly.setFixedSize(24, 14)
            holly.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_head.addWidget(holly, 0, Qt.AlignmentFlag.AlignTop)
            self.christmas_holly = holly
        head_spacer = QLabel("")
        head_spacer.setObjectName("evoCardHead")
        card_head.addWidget(head_spacer, 1)
        chart_box.addLayout(card_head)
        #: ⚠ 第 123 轮：`QHBoxLayout` → `QGridLayout` —— `.card-head` 是
        #: `flex-wrap: wrap`（`style_overview.css:11`），窄下来范围那一排要**折行**，
        #: QHBoxLayout 不会折（铁律 26 那一条）。折几行由 `_relayout_chart_head()` 按宽度算
        self.chart_head_slot = QGridLayout()      # `build()` 把那一排搬进来
        self.chart_head_slot.setSpacing(6)
        self.chart_head_slot.setContentsMargins(0, 0, 0, 0)
        self._head_items = []   # [(控件, 一行的宽度提示)]，`build()` 填
        self._mode = 0          # 现在在哪一档（第 123 轮）—— `_chart_card` 里就先设上，
                                # `build()` 末尾那一次 `_relayout_chart_head()` 要读它
        card_head.addLayout(self.chart_head_slot)
        plot = RpChart()
        plot.set_theme(self._theme)
        chart_box.addWidget(plot, 1)
        # 网页 `.chart-foot` 是 `justify-content: space-between` —— 三格摊满一行。
        # ⚠ 第 85 轮：原来三个 QLabel 直接加进去、中间没有弹簧，三格挤在**左边**，
        # 「最近一局」贴在「虚线 = 段位分界线」后面（抓图上中间那格和右边那格连成一片）。
        # 中间那格 `AlignCenter` 也白写了：没有弹簧时它只占自己的 sizeHint
        foot = QHBoxLayout()
        labels = []
        for index in range(3):
            label = QLabel()
            label.setProperty("muted", True)
            label.setObjectName("evoChartFoot")
            foot.addWidget(label, 1 if index == 1 else 0)
            labels.append(label)
        labels[0].setAlignment(Qt.AlignmentFlag.AlignLeft)
        labels[1].setAlignment(Qt.AlignmentFlag.AlignCenter)
        labels[2].setAlignment(Qt.AlignmentFlag.AlignRight)
        chart_box.addLayout(foot)
        box.addWidget(chart, 1)
        return chart, plot, labels

    def _recent_card(self):
        card = QFrame()
        card.setProperty("card", True)
        box = QVBoxLayout(card)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(16)
        head = QHBoxLayout()
        title = QLabel("最近对局")
        title.setObjectName("evoCardHead")
        head.addWidget(title)
        #: ⚠ 第 145 轮：`overview.html:222` 那颗四角星（`.christmas-spark`：10×10、
        #: `--warn-text` 色、`margin-left: 8px`、`vertical-align: middle`）
        if qt_theme.is_christmas():
            spark = QLabel(self)
            spark.setObjectName("evoChristmasSpark")
            spark.setPixmap(qt_theme.spark_pixmap(
                qt_theme.colors(self._theme).get("warn_text", "#E8B33D"), 10))
            spark.setFixedSize(10, 10)
            spark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            head.addWidget(spark, 0, Qt.AlignmentFlag.AlignVCenter)
            self.christmas_spark = spark
        head.addStretch(1)
        # ⚠ 第 113 轮：「查看全部 →」在**这一张卡的抬头右边**（`overview.html:191-196`
        # 那个 `<a class="muted small">`，链到战绩页并把范围折过去：近 30 局 / 自选日期 /
        # 全部 → 全部赛季，今天 → 本赛季）。壳里原来把它摆在页面顶上那一行的右边，
        # 于是顶上多出一行只有这一颗按钮的空条
        self.recent_all = QPushButton("查看全部 →")
        self.recent_all.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.recent_all.setProperty("_evo_hand_cursor", True)
        self.recent_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recent_all.clicked.connect(self.all_matches.emit)
        head.addWidget(self.recent_all)
        box.addLayout(head)
        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        box.addLayout(rows, 1)
        empty = QLabel()
        empty.setProperty("muted", True)
        empty.setObjectName("evoEmpty")
        empty.setVisible(False)
        box.addWidget(empty)
        return card, rows, empty

    # ---------- 对外 ----------
    def pick_range(self, key):
        self._range = key
        btn = self.range_btns.get(key)
        if btn is not None:
            btn.setChecked(True)
        self.reload()

    def pick_custom(self, first, last):
        """自选日期：范围键就是 `2026-11-01~2026-12-03`（网页那边是 `?range=起~止`，`custom_dates` 认它）。
        点了别的范围按钮就换回去——`pick_range` 直接覆盖 `self._range`。"""
        self._range = custom_key(datetime.strptime(first, "%Y-%m-%d"), datetime.strptime(last, "%Y-%m-%d"))
        for btn in self.range_btns.values():
            btn.setChecked(False)
        self.reload()

    def range_label(self):
        return ranges_now().get(self._range, "") or range_label(self._range)

    def _mode_picked(self, key):
        """统计模式那一格（`.ov-mode-bar`）：换模式重新取数（网页是整页刷新带 `?mode=`）。"""
        self._mode_key = key or None
        return self.reload()

    def reload(self):
        """取一次数：`panel_overview.summary()`，网页那一页走的同一个函数。"""
        if self._conn is None:
            return
        accounts, account_id, names = qt_model.accounts_view(self._conn)
        rows = storage.all_matches(self._conn, names, account_id=account_id)
        lobby = storage.lobby_readings(self._conn, names, account_id=account_id)
        account = account_shape(accounts, account_id, names)
        self._rows, self._lobby, self._account = rows, lobby, account
        # 猎杀线要抢在 summary 前面算：它算好了才知道走势图上要不要多画一条虚线（网页 overview() 同一个顺序）
        self._predator_inputs = predator_inputs(rows, lobby, account)
        predator = predator_line.card(*self._predator_inputs)
        extra = None if (self._range == "last" or range_ended(self._range)) else predator_line.chart_line(predator)
        self._data = summary(rows, lobby, self._range, account,
                             review_count=storage.count_review(self._conn, names, account_id=account_id),
                             chart_extra=extra, mode_key=self._mode_key)
        self._loaded = True
        self._data["share"] = self._share_view(rows)
        self.set_data(self._data)
        self._show_maps()
        self._show_season()
        self._show_predator(predator)

    def set_data(self, data):
        """把 summary 的那一坨摆到控件上（单独拆出来，测试不用连库）。"""
        self._data = data
        label = ranges_now().get(data.get("range_key", self._range), self.range_label())
        # QButtonGroup 是 exclusive 的（至少选一个），「自选日期」不在那一组里：
        # 选了自选日期时五颗都要取消，得先关掉 exclusive 才设得进去
        self._group.setExclusive(False)
        for key, btn in self.range_btns.items():
            btn.setChecked(key == data.get("range_key", self._range))
        self._group.setExclusive(True)
        self._show_rank(data, label)
        self._show_chart(data)
        self._show_stats(data)
        self._show_recent(data)
        self.legend_card.set_bars(data.get("legends") or (), label)
        self.review.set_count(data.get("review_count") or 0)
        self.radar_card.set_card(data.get("radar"))
        self.range_pick.set_pick(panel_overview.range_pick(self._range, self._rows), self._range)
        self._show_promo()  # 赞助位每次取数重新挑一条（按 weight 随机）
        self._show_share(data)

        # 没有对局时网页只画：空卡片 + 当前地图 + 赛季倒计时 + 猎杀线 + 关注我，
        # 段位卡、走势图、统计条、最近对局、传奇表现都不画
        empty = not data.get("total")
        self.empty_card.setVisible(empty)
        self.pool_strip.setVisible(not empty)  # 没有对局时网页也只画那六块，这条不在里面
        #: ⚠ 第 153 轮：统计模式 bar 跟着藏 —— 网页那边 `summary()` 没对局时整个
        #: `{% block content %}` 只剩空卡那一支，`.ov-mode-bar` 也在里面（模板 `:193` 在
        #: content 流里，不在 pool-strip 那个 `{% if %}` 里，但网页整页都没画出来）。
        #: 壳里不藏的话「空卡 → 模式 bar → 下面那一块」中间多一条，版式测试量出 78 像素
        self.modes.setVisible(not empty)
        for card in self.top_cards:
            card.setVisible(not empty)
        for _label, _value, card in self.stats:
            card.setVisible(not empty)
        self.recent_card.setVisible(not empty)
        self.legend_card.setVisible(not empty)
        self.apply_theme()

    def _show_rank(self, data, label):
        rank = data.get("rank")
        titles = {"last": "上赛季结束时的段位"}
        # 自选日期的范围键是「起~止」，不在 titles 里：这段时间里最后读到的段位不一定是现在的
        text = (titles.get(self._range) or
                ("这段时间最后的段位" if custom_dates(self._range) else "当前段位"))
        # 网页那个段位卡有五个分支（overview.html 的 account_view.all / rank / last / custom / else），
        # 文案照抄。壳里"全部账号"看 summary 给的 account_all
        self.rank_label.setText(f"{text} · 截至 {rank['as_of']}" if rank and rank.get("as_of") else text)
        if data.get("account_all"):
            self.rank_badge.set_rank(None)
            #: `:92` 那句原文是**一句**「段位按账号分开。在右上角选一个账号，就能看到它的段位。」
            #: （网页没有 `rank_name` + `rank_points` 两行，就一个 `.rank-empty` div）
            self.rank_name.setText("段位按账号分开")
            self.rank_points.setText("段位按账号分开。在右上角选一个账号，就能看到它的段位。")
            self._rank_big(False)
        elif rank:
            self.rank_badge.set_rank(rank)
            self.rank_name.setText(str(rank["name"]))
            self.rank_points.setText(f"{int(rank['progress']):,}  排位点数")
            self._rank_big(True)
        else:
            shown = data.get("ranges") or {}
            self.rank_badge.set_rank(None)
            # **空态别和小标题重复**（2026-12-21 第 64 轮 `--live` 抓图抓的）：
            # 上面 `rank_label` 已经写着「当前段位」，`rank_name` 又写一遍 ——
            # 抓图上同一个词出现两次。而且空态那两句是说明文字，跟着 28 px 的大字
            # 走会撑满整张卡（216 px 宽的格子里折成 5 行）。空态就把名字那行收起来、
            # 字号降回正文：网页那边空态也是一句小字说明，没有大数字。
            self.rank_name.setText("")      # 初值是「—」，不清掉会留一个孤零零的横杠
            self.rank_points.setText(
                "上赛季没有读到段位。" if data.get("range_key") == "last" else
                (f"{shown.get(self._range, '')} 没有读到段位。" if data.get("custom") else
                 #: `:119` 原文：「本赛季还没有读到段位。回到大厅，或者每局结束后切到经验值页、
                 #: 等数字停下再离开，这里就会显示段位。」/「还没有段位数据。每局结束后…」
                 ("本赛季还没有读到段位。回到大厅，或者" if self._range == "season" else "还没有段位数据。")
                 + "每局结束后切到经验值页、等数字停下再离开，这里就会显示段位。"))
            self._rank_big(False)

        today = data.get("today") or {}
        range_rp = data.get("range_rp") or {}
        self.mini["range_rp"][0].setText(f"{label} RP")
        self.mini["range_rp"][1].setText(str(range_rp.get("text") or "—"))
        self.mini["today_rp"][1].setText(str((today.get("rp") or {}).get("text") or "—"))
        self.mini["today_games"][1].setText(str(today.get("games", 0)))

    def _rank_big(self, big):
        """有段位那一格是「钻石 IV」+ 一个大数字，用 28 px；空态那两句是说明文字，用正文号。

        第一版插错了地方 —— 插在 `_show_rank` 中间，把后面 `today = data.get(...)` 那几行
        吞进了函数体，`showEvent` → `reload` 当场 `NameError: name 'data' is not defined`。

        **第二版用 `setFont()` 分字号，活不过一次 polish**（2026-12-21 第 64 轮完整复查）。
        `qt_theme.py:245` 有 `#evoRankPoints { font-size: 28px }`，**QSS 的优先级高过 `setFont()`**：
        控件每次 `polish`（切主题、`apply_theme`、窗口尺寸变）都被 QSS 打回 28 px，
        空态那 40 个字又折成 5 行占满整张卡 —— 刚切进去看着对，动一下就回去了。
        **QSS 管着字号的控件，字号就得在 QSS 里分档**：改成设 `big` 属性（动态属性会进
        QSS 选择器），两档写在 `qt_theme.py` 的 `#evoRankPoints[big="true"]` / `[big="false"]`，
        然后 `style().polish()` 让当前这张表马上重算。"""
        self.rank_name.setVisible(bool(big) or bool(self.rank_name.text()))
        self.rank_points.setProperty("big", bool(big))
        self.rank_points.style().unpolish(self.rank_points)
        self.rank_points.style().polish(self.rank_points)

    def _show_chart(self, data):
        chart = data.get("chart")
        #: `:136-138` 那个 `{% if account_view.all %}`：全部账号那一档换一句空态
        self.chart.set_chart(chart, bool(data.get("account_all")))
        for widget, text in zip(self.foot, chart_foot(chart, data.get("dated", False))):
            widget.setText(text)

    def _show_stats(self, data):
        stats = data.get("stats") or ()
        for (label, value, _card), stat in zip(self.stats, stats):
            label.setText(str(stat.get("label") or ""))
            value.setText(str(stat.get("value") or "—"))
        for label, value, _card in self.stats[len(stats):]:
            label.setText("")
            value.setText("—")

    def _show_recent(self, data):
        rows = data.get("recent") or ()
        self.recent_empty.setVisible(not rows)
        self.recent_empty.setText("这个范围里还没有对局。" if data.get("total") else "Evo 当前还没有任何对局记录。")
        while len(self.recent_rows) < len(rows):
            widget = RecentRow()
            widget.set_theme(self._theme)
            widget.clicked.connect(self.match_opened.emit)
            self.recent_rows.append(widget)
            self.recent_list.addWidget(widget)
        for index, widget in enumerate(self.recent_rows):
            widget.setVisible(index < len(rows))
            if index < len(rows):
                widget.set_row(rows[index])

    def apply_theme(self):
        """换主题：徽章、RP、统计条那几格重贴一遍（颜色是贴的时候取的）。
        行和传奇卡自己也记着主题，所以是 `set_theme` 推下去，不是只调它们的 apply_theme。"""
        colors = self.colors()
        # 地图、赛季、三条提示条和横幅自己也记着主题，set_theme 推下去
        for widget in (self.maps_card, self.season_card, self.program_alert, self.screen_alert,
                       self.windowed_alert, self.review, self.radar_card, self.predator_card,
                       self.range_pick, self.follow_card, self.pool_strip, self.promo_card):
            widget.set_theme(self._theme)
        for widget in self.recent_rows:
            widget.set_theme(self._theme)
        self.legend_card.set_theme(self._theme)
        self._paint_mini_colors(colors)

    # ---------- 提示条、地图轮换、赛季倒计时 ----------

    def answer_maps(self, value):
        """地图轮换那一问：「显示」写进设置（和设置页 POST /settings/maps 同一个键）再联网下载一次，
        「不用了」只写设置。下载在后台线程里（会联网，不挡窗口）。"""
        # 设置页 POST 过来的是 True / False（map_rotation.enabled 是 `is True`），不是 "1" / "0"
        app_settings.set_value(MAPS_SETTING, value == "1")
        if value != "1":
            self.maps_card.setVisible(False)  # "不用了"：整张卡不再出现（设置页能改回来）
            return
        cached = map_rotation.cached()
        self.maps_card.set_maps(map_rotation.view(cached) if cached
                                else {"ask": False, "modes": (), "schedule": None})
        threading.Thread(target=self._fetch_maps, daemon=True, name="evo-maps").start()

    def _fetch_maps(self):
        """下载地图轮换，好了换掉整张卡（网页那边是 POST /maps/refresh 回一段 HTML）。"""
        self._maps_busy = True
        try:
            result = map_rotation.fetch()
            self.maps_card.set_maps(map_rotation.view(map_rotation.cached()),
                                    None if result["ok"] else result["error"])
        finally:
            self._maps_busy = False

    def _rotate_refetch(self):
        """第 135 轮：格子里的倒计时走到头、挪了下一张上去（`MapSlot.tick` 那条路）——
        网页 `:476` `due = true`，收尾会再 POST 一次刷新拿真的；壳里同样再下一趟。
        `_maps_busy` 那道闸是防两格同 tick 各发一发、以及上一趟还没落地又来一发。"""
        if getattr(self, "_maps_busy", False):
            return
        threading.Thread(target=self._fetch_maps, daemon=True, name="evo-maps").start()

    def _show_maps(self):
        """当前地图：没问过就只显示一句"要不要联网"；问过就直接用缓存画，过期了后台再下一次。"""
        try:
            maps = map_rotation.card()
        except Exception as exc:  # 配置坏掉之类：整张卡不画，不挡别的块
            self._maps_error = str(exc)
            self._maps = None
            return
        # card() 三态：没问过 {"ask": True}、开着是 view()、**点过"不用了"是 None（整张卡不画）**
        self.maps_card.setVisible(maps is not None)
        if maps is None:
            return
        self.maps_card.set_maps(maps)
        self._maps = maps  # 时间表要用里面的 schedule
        # 网页是 maps.fetch 为真才 POST /maps/refresh（没有缓存、或者过了点）
        if maps.get("fetch"):
            threading.Thread(target=self._fetch_maps, daemon=True, name="evo-maps").start()

    def _show_promo(self):
        """右列赞助位（网页 card_promo 是模板里直接调 promo_pick("card")，壳里自己挑）：
        清单里没有这一条、图片还没下载好、开关关着、刚被 × 关掉 → 全是 None，整张不画也不占位置。
        每次 reload 挑一次；挑出来记在卡片里，换主题时不重新挑（不然按 weight 随机会换一条）。"""
        try:
            item = promo_data.pick("card")
        except Exception:  # 清单坏了、图片目录不在：不画赞助位，不挡整页
            item = None
        if not item:
            self.promo_card.set_card(None)
            return
        self.promo_card.set_card({**item, "path": promo_data.image_path(item["file"])})

    def _show_share(self, data):
        """分享那一坨（`summary()` 给的 `share`）：有就露出卡片右上角的「分享」，没有就收起来。
        没有对局、或者账号选的是「全部账号」（几个账号的段位混在一起没意义）时 `share` 是 None。

        ⚠ `summary()` **不算这一份** —— 网页那边是 `panel_overview.overview()` 那个路由里现加的
        （`share=share`），壳里没有路由，`reload()` 自己算（`_share_view()`）。以前只写了这个函数、
        没人喂，卡片右上角那个按钮永远藏着，`ShareDialog` + `SharePreview` 就永远建不出来。"""
        self._share = data.get("share")
        self.share_btn.setVisible(bool(self._share))

    def _share_view(self, rows):
        """`panel_overview.overview()` 那个路由里现算的那一份：今日战绩 + 概况两种卡片。

        「全部账号」时不能分享（几个账号的段位混在一起没意义）。"""
        if not rows or (self._data or {}).get("account_all"):
            return None
        from panel_overview import RANGES
        from panel_share import SHARE_RANGES, share_options, share_player

        key = self._range
        share_range = key if key in SHARE_RANGES else "30"
        shared = rows if share_range == "all" else rows[-30:]
        today = (self._data or {}).get("today") or {}
        return {"player": share_player(rows, self._account), "options": [
            {**share_options("today"), "label": "今日战绩",
             "disabled": None if today.get("records") else "今天还没有对局", "review": today.get("review") or 0},
            {**share_options("overview", range=share_range), "label": f"{RANGES[share_range]}概况",
             "review": sum(1 for one in shared if one["needs_review"])}]}

    def _open_share(self):
        """段位卡右上角「分享」→ 分享对话框（网页那边是同一个 `<dialog>`）。"""
        if not self._share:
            return
        dialog = ShareDialog(self._share, base=self._panel_base, parent=self)
        dialog.set_theme(self._theme)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.finished.connect(self._share_closed)
        self._share_dialog = dialog
        dialog.show()

    def _share_closed(self, _result=None):
        """关掉时把引用清掉（`WA_DeleteOnClose` 是 deleteLater，时序不能靠——和时间表一个做法）。"""
        self._share_dialog = None

    def _open_schedule(self):
        """当前地图那张卡片点开的「往后 48 小时的地图」：数据是 maps 里的 schedule（`card()` 里算好的，
        服务器没摸清规律时是 None——那时按钮也藏着）。开着的时候每秒挪一下「现在」那条线。"""
        self.sched_clicked.emit()
        schedule = (self._maps or {}).get("schedule")
        if not schedule or not (schedule.get("pages") or []):
            return
        dialog = ScheduleDialog(schedule, self)
        dialog.set_theme(self._theme)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.closed.connect(self._sched_closed)
        self._sched = dialog
        dialog.show()

    def _sched_closed(self):
        """时间表关掉了：记着的那份丢掉（控件带 WA_DeleteOnClose 自己删）。"""
        self._sched = None

    def _show_season(self):
        """赛季倒计时：设置页「常规」里那个开关（默认开）。纯离线读 config/seasons.json。"""
        #: ⚠ 第 118 轮：`panel_settings` 改成**用到才 import** —— 它 `:33` 那一族是
        #: flask 的蓝图（`Blueprint` / `render_template` / …），启动时 import 就是
        #: 143 ms 的 flask（`qt_bench` ③）。壳这边全窗口只有这一处用它
        import panel_settings

        self.season_card.set_card(seasons.countdown_card() if panel_settings.season_countdown_on() else None)

    def answer_predator(self, value):
        """猎杀线那一问：和当前地图同一个规矩——写设置（True / False，不是 "1" / "0"）、
        「显示」再联网下载一次、「不用了」只写设置、整张卡不再出现。"""
        app_settings.set_value(PREDATOR_SETTING, value == "1")
        if value != "1":
            self.predator_card.setVisible(False)
            return
        card = predator_line.card(*self._predator_inputs)
        self.predator_card.set_card(card or {})
        self.predator_card.setVisible(True)
        threading.Thread(target=self._fetch_predator, daemon=True, name="evo-predator").start()

    def _fetch_predator(self):
        """下载猎杀线，好了换掉整张卡（网页那边是 POST /predator/refresh 回一段 HTML）。
        下载以后还要重算一遍卡片：「离猎杀线还差多少分」是拿新分数减你的段位分算的。"""
        result = predator_line.fetch()
        card = predator_line.card(*self._predator_inputs)
        self._show_predator(card, None if result["ok"] else result["error"])

    def _show_predator(self, card, error=None):
        """三态：None（点过"不用了"、或者段位不到钻石）整张卡不画、{"ask": True} 只问一句、其余画三格。"""
        self.predator_card.setVisible(card is not None)
        if card is None:
            return
        self.predator_card.set_card(card, error)
        if card.get("fetch") and not card.get("ask"):
            threading.Thread(target=self._fetch_predator, daemon=True, name="evo-predator").start()

    def _radar_fetched(self, _result=None):
        """全体玩家的汇总下载好了：换掉六维图那一格（网页是拿 `radar_fragment` 那 2 行换整张卡片，
        所以 `fragment=True` —— 换过去的那一段才是 `RadarFragment`）。"""
        self.radar_card.set_card((self._data or {}).get("radar"), fragment=True)

    def _refresh_today(self):
        """「今日 RP」「今日局数」每 10 秒重算（网页是 GET /overview/today 回 JSON，
        两边都是 `today_summary()` 那一个函数）。从早上 5 点算起，打到凌晨的局仍算前一天。"""
        if self._conn is None:
            return
        accounts, account_id, names = qt_model.accounts_view(self._conn)
        account = account_shape(accounts, account_id, names)
        since = f"{day_start(datetime.now()):%Y-%m-%d %H:%M:%S}"
        rows, _total = storage.query_matches(self._conn, names=names, account_id=account_id,
                                             between=(since, None), limit=-1)
        today = panel_overview.today_summary(rows, account)
        self.mini["today_rp"][1].setText(str((today.get("rp") or {}).get("text") or "—"))
        self.mini["today_games"][1].setText(str(today.get("games", 0)))
        self._paint_mini_colors(self.colors())

    def _paint_mini_colors(self, colors):
        """「RP」和「今日 RP」两格的红绿（涨绿跌红是 `rp_good` 说的，读不出是 None 就写字本色）。"""
        for key in ("range_rp", "today_rp"):
            good = None
            if key == "range_rp":
                good = (self._data.get("range_rp") or {}).get("good")
            else:
                good = ((self._data.get("today") or {}).get("rp") or {}).get("good")
            self.mini[key][1].setStyleSheet(f"color: {_rp_color(colors, good)};")

    def _show_screen(self, screen=None):
        """三条提示条：程序文件夹写不进去、Apex 开在副屏、Apex 开成窗口模式。
        后两条每 10 秒问一次（网页是 /game/screen），改好了收起、挪过去出现。"""
        if screen is not None:
            self._screen = screen
        screen = self._screen or {}
        if self._program_dir is None:
            self._program_dir = panel_overview.unwritable_program_dir()
        # 三条每次都写一遍：条件不成立就清空（标题空了整条收起）。网页那边是每 10 秒重画一次
        # `hidden`，只在成立时写的话挪回主显示器、关掉游戏以后这条会一直挂着
        self.program_alert.set_alert(*(
            ("Evo 放在了需要管理员权限的文件夹里，因此录像和一键更新等功能无法正常使用。",
             #: ⚠ `:43` 原文是「…（例如你电脑的D盘或E盘）。」—— `D盘` 中间**没有空格**
             #: （壳里第 109 轮加了两个空格当排版，尺子按 `：、。` 切出来的是带空格那一版）
             f"{self._program_dir} 需要管理员权限才能写入。请退出 Evo，把 Evo 文件夹移到其他存储路径再打开"
             "（例如你电脑的D盘或E盘）。") if self._program_dir else ("", "")))
        self.screen_alert.set_alert(*((
            "Apex 开在了副屏上，Evo 现在记不到战绩",
            #: `:55` 原文（`:56` 那半句「或者在 Windows 的 设置 → 系统 → 屏幕里…」）
            "Evo 只看主显示器的画面。请把游戏挪到主显示器上（窗口化、无边框时可以按 Win + Shift + ← / →），"
            "或者在 Windows 的 设置 → 系统 → 屏幕里，把游戏所在的那块屏幕设为主显示器。"
            f"{screen.get('hint') or ''}") if screen.get("off_primary") else ("", "")))
        self.windowed_alert.set_alert(*((
            "Apex 开在了窗口模式，Evo 现在记不到战绩",
            #: `:64` 原文是「请在 Apex 的 设置 → 视频 → 显示模式 里改成…」——
            #: 「里」前面那个空格是网页 `</span>` 闭合之后那个，照抄
            "Evo 按整个屏幕找游戏界面，窗口模式下认不出。请在 Apex 的 设置 → 视频 → 显示模式 里改成全屏或无边框窗口。"
            f"{screen.get('windowed_hint') or ''}") if screen.get("windowed") else ("", "")))

    def refresh_screen(self):
        self._show_screen(game_window.panel_view())

    def tick(self):
        """每秒走：地图还剩多久、赛季倒计时（网页上是两段 JS，这里是一个 QTimer）；
        时间表开着时「现在」那条线也跟着走（网页那边是脚本每 30 秒挪一次）。"""
        now = time.time()
        self.maps_card.tick(now)
        self.season_card.tick()
        if self._sched is not None and self._sched.isVisible():
            self._sched.tick(now)

    def showEvent(self, event):
        """第一次显示完才取数：先让用户看见壳和卡片骨架，数字下一帧落进来。"""
        super().showEvent(event)
        if self._defer and not self._loaded:
            self.reload()
        self._show_screen()
        self._refresh_today()
        self._ticker.start()
        self._poll.start()
        self._today.start()

    def hideEvent(self, event):
        """离开这一页就停表（网页上那两段脚本也只在总览页加载）。"""
        self._ticker.stop()
        self._poll.stop()
        self._today.stop()
        super().hideEvent(event)


if __name__ == "__main__":
    import sys

    from PySide6.QtWidgets import QApplication

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    app = QApplication.instance() or QApplication([])
    import qt_cursor  # ⚠ 第 212 轮：开发探针也挂
    qt_cursor.install(app)
    qt_theme.register_fonts()
    qt_theme.apply(app, qt_theme.DEFAULT_THEME)
    db = sys.argv[1] if len(sys.argv) > 1 else storage.DB_PATH
    qt_theme.apply(app, qt_theme.load_theme())
    page = OverviewPage(storage.connect(db), defer=False)
    page.resize(1280, 860)
    page.show()
    print(f"范围 {page._range}：段位 {page._data.get('rank')}，最近 {len(page._data.get('recent') or ())} 行")
    sys.exit(app.exec())
