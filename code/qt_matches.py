"""战绩页（PySide6 壳，阶段 4 第二页，2026-12-18）：筛选栏 + 九列的表 + 分页。

网页那边是 `matches.html`（459 行）+ `panel_matches.matches()` 那个路由。这一页搬的是**列表那一半**：

- 待确认横幅（`storage.count_review` 有数时出现，点它只看这一批）
- 筛选栏（`.filters`，第 11 轮拆到 `code/qt_filters.py`）：账号下拉、赛季 seg（2026-11-03 用户定的
  默认本赛季）、模式 seg、传奇、地图（含「地图未知」）、三个勾选（只看待确认 / 只看收藏 / 只看计入统计的
  对局）、导出 CSV、刷新；还有一个搜索框——网页没有，是 Qt 这边加的，在当前这一页里筛
- 表（`.card.table-wrap` 里的 `table.matches`）：九列（`qt_model.COLUMNS`），名次那一列由
  `BadgeDelegate` 画成 44×22 的小徽章，点表头在**当前这一页**里排（`query_matches` 的 ORDER BY 写死了），
  双击一行发 `row_clicked`
- 分页（`.pager`）：「共 N 局 · 当前显示 a–b」+ 上一页 / 下一页

取数不自己拼：`qt_model.Query` 收全部条件、`qt_model.run()` 查一页、`qt_model.pages()` 算页数——
第 2 轮就已经和 `panel_matches.matches()` 对过了。`_Themed` 从 `qt_overview` 借（那一页先用它写的，
搬过来要让两个文件互相改，不如借）。

第二半（第 10 轮）：

- RP 校准行（`merge_calibration` 插进这一页，`qt_model._display` 认 `kind == "calibration"`）
- 点开一行 → 表下面一张 `MatchDetail`：识别依据（截图或那段话）、队友两行（`mate_view`）、
  详情表单（本人游戏名、两个队友的名字和 ID、七个 `EDITABLE`、模式 / 地图 / 传奇）、
  「详情与修改」开关、收藏、看录像、删除这局、保存修改 / 确认无误
- 网页那边是表里插行（列跟表头对齐），壳里是表下面一张卡——点开哪一行、卡里就是哪一局

第 10 轮之后还差的（第 11 轮）：导出 CSV 的落盘、行内那颗收藏星（要动委托）、
取消收藏时「保留录像收藏吗」那个弹窗、`open=<id>` 从别的页进来自动展开。

运行：python tests/test_qt_matches.py
"""

import os
from datetime import date

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QTableView, QVBoxLayout, QWidget)

import panel_matches
import panel_rows
import panel_recordings
import qt_model
import qt_theme
import storage
from panel_ranges import (DEFAULT_RANGE, RANGES, UNKNOWN_MAP_FILTER, range_season,  # noqa: F401
                          ranges_now)
from qt_detail import (MATE_NONE, MatchDetail, delete_one, finish_favorite, panel_port, save_edit,  # noqa: F401
                       toggle_favorite)
from qt_filters import FilterBar, FilterPick, FilterSeg  # noqa: F401  名字留在这边（测试从这一份拿）
from qt_model import BadgeDelegate, Query, _raw
from panel_common import display_player_name
from panel_share import share_options
from qt_overview import ShareDialog, _Themed
from qt_stats_tables import TableScroll  # 九列那一族横向滚动（第 124 轮）
from seasons import bounds

CONTENT_PAD = qt_theme.CONTENT_PAD
GAP = qt_theme.GAP
PAGER_H = 38  # `.pager` 里 `.btn` 的高度
TABLE_MIN_H = 200  # 空表时那张卡片不至于塌成一条线


NOTE_SECS = 6  # 提示条几秒后自己收（网页 _favorite_note.html 里是 6000ms）
#: ⚠ 第 119 轮 `matches.html:273-274` 那句 `.action-hint`（第 56 类：壳里整句没有）。
#: 模板：`{% if r.evidence_recorded and not keep_shots and not r.evidence_summary %}`
#:       `<p class="action-hint">{{ '确认' if r.needs_review else '保存' }}后，这一局的截图会删除
#:        （确认过的局不再需要它；总结页截图才会一直留着）</p>`
#: 三个条件都照 `panel_rows.view()` 那三个键（`:95-96`）：记录程序存的截图 + 「保留全部截图」关着 +
#: 不是总结页那张。壳里以前只在**删的时候**那个确认框里说一句「它的截图也会一起删除，」
#: （`qt_detail.py:497`），**保存之前**从来不提 —— 玩家点「保存修改」之前不知道自己两张截图没了
SHOT_HINT = "{verb}后，这一局的截图会删除（确认过的局不再需要它；总结页截图才会一直留着）"


class FavNote(_Themed, QFrame):
    """网页 `_favorite_note.html` 那张卡：一行字 + 「查看录像」+ 关闭。收藏或取消收藏之后弹出来，
    六秒后自己收（网页那边鼠标停在里面就暂停计时，壳里不暂停）。

    摆在页面最下面、不浮在表上：它在 `QScrollArea` 里浮不起来，要真浮得再套一层，
    而这一条只在点完星星那一两秒有用。
    而这一条只在点完星星那一两秒有用。

    ⚠ 第 476 轮复查（P2 aria-label 面）：`_favorite_note.html:11` 1 条 aria-label——关闭提示
    （:11 那颗 × → 壳侧关闭 btn 顶着）。壳侧 accessibleName/文字全顶着，读屏念名字
    （aria-label 等价）。
    """

    watch = Signal(str)  # 录像 id

    #: `:7` 那一档：`(战绩 id, 要不要跟着收藏)`（页面那侧接，`toggle_star` 那一支）
    favorite_picked = Signal(object, bool)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        #: ⚠ 第 205 轮：`base.html:580` 那个 `#evo-toasts` role="region"
        #: aria-label="操作提示"——壳里的 flash 就是这条 FavNote（`show_note`）
        self.setAccessibleName("操作提示")

        self.setObjectName("evoFavNote")
        self.setProperty("card", True)
        box = QHBoxLayout(self)
        box.setContentsMargins(14, 9, 9, 9)
        box.setSpacing(10)
        self.label = QLabel("")
        self.label.setObjectName("evoFavNoteText")
        self.label.setWordWrap(True)
        box.addWidget(self.label, 1)
        self.video_id = None
        #: ⚠ 第 117 轮：`_favorite_note.html:7` 那个 `#favorite-action` ——
        #: `{% if shortcut %}` 那一档是**一颗按钮**，字随 `shortcut.enabled` 换：
        #: 「同时收藏战绩」/「同时取消战绩收藏」（点一下 = 这一局的战绩收藏跟着录像走）。
        #: 壳里原来只有 `:9` 那一档（`<a>查看录像</a>`），`:7` 那一档没有
        self.fav_btn = QPushButton(FOR_ON)
        self.fav_btn.setObjectName("evoFavAct")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.fav_btn.setProperty("_evo_hand_cursor", True)
        self.fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fav_btn.setVisible(False)
        self.fav_btn.clicked.connect(self._picked_favorite)
        box.addWidget(self.fav_btn)
        self.fav_match_id = None
        self.fav_enabled = True
        self.watch_btn = QPushButton("查看录像")
        self.watch_btn.setObjectName("evoFavWatch")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.watch_btn.setProperty("_evo_hand_cursor", True)
        self.watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.watch_btn.clicked.connect(lambda: self.watch.emit(str(self.video_id)))
        box.addWidget(self.watch_btn)
        self.watch_btn.setVisible(False)
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("evoFavNoteClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("关闭")
        self.close_btn.clicked.connect(self.hide)
        box.addWidget(self.close_btn)
        self.setVisible(False)

    def show_note(self, text, video_id=None, *, match_id=None, enabled=None):
        """`:4-12` 那一条。`shortcut` 那一档还要 `match_id` + `enabled`（`:7` 那颗的字随它换）。"""
        self.label.setText(text)
        self.video_id = video_id
        self.watch_btn.setVisible(bool(video_id))
        if match_id is not None:
            self.fav_match_id = match_id
        if enabled is not None:
            self.fav_enabled = bool(enabled)
        #: `{% if shortcut %}`：有那一档就把「查看录像」换成那颗按钮
        shortcut = self.fav_match_id is not None
        self.fav_btn.setText(FOR_ON if self.fav_enabled else FOR_OFF)
        #: ⚠ 第 274 轮：`matches.html:131` 行内收藏星 `aria-pressed`——网页读屏
        #: 念「已按下」。壳里 fav_btn 是普通 QPushButton（文字切 FOR_ON/FOR_OFF），
        #: 补 accessibleDescription
        self.fav_btn.setAccessibleDescription("已按下" if self.fav_enabled else "")
        self.fav_btn.setVisible(shortcut)
        self.watch_btn.setVisible(bool(video_id) and not shortcut)
        self.setVisible(True)
        self.raise_()
        QTimer.singleShot(NOTE_SECS * 1000, self._maybe_hide)
        return self.label.text()

    def _picked_favorite(self):
        """`:7` 那颗：发 `favorite_picked`（页面那侧接 `toggle_star`）。"""
        if self.fav_match_id is None:
            return None
        self.favorite_picked.emit(self.fav_match_id, not self.fav_enabled)
        return self.fav_match_id

    def _maybe_hide(self):
        if not self.watch_btn.underMouse() and not self.close_btn.underMouse():
            self.hide()

    def apply_theme(self):
        self._theme = self._theme  # 提示条只有颜色和字色跟着走，字色由 QSS 管


class UnfavDialog(QDialog):
    """取消战绩收藏时问一句「保留录像收藏吗」（网页 `matches.html` 304–315 那个 `<dialog>`）。

    四个按钮照网页：返回（什么都不改，战绩收藏也不动）、先看录像（打开录像页，录像收藏也留着）、
    同时取消录像收藏、保留录像收藏（主，回车）。后两个才真的写库。
    """

    def __init__(self, video_id=None, parent=None):
        QDialog.__init__(self, parent)
        self.setObjectName("evoUnfav")
        self.setWindowTitle("取消战绩收藏")
        self.video_id = video_id
        self.choice = "cancel"
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 16)
        box.setSpacing(10)
        title = QLabel("取消战绩收藏后，保留录像收藏吗？")
        title.setObjectName("evoUnfavTitle")
        desc = QLabel("不保留的话，录像以后可能被自动清理。")
        desc.setObjectName("evoUnfavDesc")
        desc.setWordWrap(True)
        box.addWidget(title)
        box.addWidget(desc)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.watch_btn = None
        for text, value, primary in (("返回", "cancel", False), ("先看录像", "watch", False),
                                     ("同时取消录像收藏", "remove", False), ("保留录像收藏", "keep", True)):
            button = QPushButton(text)
            button.setObjectName("evoUnfavPrimary" if primary else "evoUnfavButton")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if primary:
                button.setDefault(True)
            if value == "watch":
                self.watch_btn = button
            button.clicked.connect(lambda _c=False, v=value: self._pick(v))
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)

    def _pick(self, value):
        self.choice = value
        self.done(2 if value == "watch" else 1)


#: ⚠ 第 117 轮 `_favorite_note.html:7` 那颗 `#favorite-action` 的两个字
#: （`{{ '同时收藏战绩' if shortcut.enabled else '同时取消战绩收藏' }}`）
FOR_ON = "同时收藏战绩"
FOR_OFF = "同时取消战绩收藏"


class MatchesPage(_Themed, QWidget):
    """战绩页。信号：`row_clicked(match_id)`（双击一行，第 10 轮展开）、`review_clicked()`（点横幅）、

    ⚠ 第 389 轮复查：`matches.html:15-173` 6 处 aria-hidden="true"——svg 图标 18/16/14 +
    legend_label 传奇剪影（:137 legend_icon）+ branch 树枝线（:147/:162 `.branch` 那一列
    第一列的装饰竖线/折线）。壳里那批全是 QLabel 文字/LegendIcon 剪影/手绘竖线——读屏
    只念 accessibleName（legend 报传奇名），装饰件天然不念（aria-hidden 等价，这条是复查）。
    `export_clicked()`（导出 CSV）、`watch_video(video_id)`（看这一局的录像，第 60 轮加的）。

    `watch_video` 为什么要发信号：以前 `_watch_video` 里直接
    `webbrowser.open("http://127.0.0.1:<端口>/recordings?v=<id>")`，
    于是壳里点「查看录像」会**弹一个浏览器标签**去开本机那个 Flask 面板 ——
    壳都已经是 Qt 应用了，录像页就在 `NAV` 里（`recordings.page`），
    应该窗内切页。第 60 轮写整窗冒烟测试（`tests/test_qt_smoke.py`）时
    点了战绩页那 11 颗按钮，这一颗每跑一次测试就抢一次浏览器，
    连着弹了七八个 `127.0.0.1:5000/recordings?v=…` 才被发现。
    单看代码完全看不出来 —— 它藏在一个 `import webbrowser` 里面。
    `watch_video` 为什么要发信号：以前 `_watch_video` 里直接
    `webbrowser.open("http://127.0.0.1:<端口>/recordings?v=<id>")`，

    ⚠ 第 454 轮复查（P2 aria-label 面）：`matches.html` 5 条 aria-label 壳侧对账——
    赛季（:26 → 赛季 seg 顶着）· 模式（:35 → 模式 seg 顶着）· 收起/展开（:129 → :528
    table.setAccessibleName）· 收藏第 N 局（:131 → fav btn 顶着）· legend-label
    传奇名（:137 → :231 legend 报传奇名）——壳侧 accessibleName/文字全顶着，读屏念
    名字（aria-label 等价）。
    """

    row_clicked = Signal(str)
    review_clicked = Signal()
    export_clicked = Signal()
    watch_video = Signal(str)

    def __init__(self, conn, parent=None, defer=False, limit=None):
        """`defer=True`（窗口里就是它）：第一次显示完才取数，壳先出来，数字下一帧落进来。
        `limit` 是 `--limit` 那一格（默认 `qt_model.PER_PAGE`，和网页一致）。"""
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        self._limit = limit or qt_model.PER_PAGE
        # ⚠ 第 100 轮：原来是一句裸的 `Query(limit=…)` —— `between` 是 None，也就是**全部赛季**，
        # 网页那边 `match_range()` 默认给的是 `DEFAULT_RANGE = season`（本赛季；只看待确认 /
        # 只看收藏那两格才落到 `all`）。现在照网页默认本赛季；
        # `FilterSeg` 那几项也照网页去掉了多出来的「全部赛季」（`qt_filters.py`）
        number = range_season(DEFAULT_RANGE)
        self._query = Query(limit=self._limit, between=bounds(number) if number is not None else None)
        self._rows = []  # 数据库原始行（panel_recordings.match_links 要它）
        self._views = []  # 显示行（panel_rows.view 那一份 + 插进来的校准行），表里是这个
        self._total = 0
        self._loaded = not defer
        self._defer = defer
        self._open_id = None  # 展开的是哪一局（点开一行的时候）
        self._export_dir = None  # 上次导出 CSV 的目录（下次从那儿开始）

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        shell.addWidget(self.scroll, 1)

        body = QWidget()
        body.setMinimumWidth(0)  # 不设的话 QScrollArea 按子控件的最小宽算视口，表一宽整页就横着滚
        self.scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(CONTENT_PAD[0], CONTENT_PAD[1], CONTENT_PAD[2], CONTENT_PAD[1])
        root.setSpacing(GAP)

        # 待确认横幅（`.banner-warn`：有识别不确定的局时出现，点它只看这一批）
        self.banner = QPushButton()
        self.banner.setObjectName("evoBanner")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.banner.setProperty("_evo_hand_cursor", True)
        self.banner.setCursor(Qt.CursorShape.PointingHandCursor)
        self.banner.clicked.connect(self._go_review)
        root.addWidget(self.banner)
        self.banner.setVisible(False)

        self.bar = FilterBar()
        self.bar.changed.connect(self._bar_changed)
        self.bar.account_changed.connect(self._account_changed)
        self.bar.export_clicked.connect(self._export)
        # ⚠ 第 114 轮：`FilterBar.refresh_clicked`（`qt_filters.py:168`）**零消费者**。
        # 网页 `_page_refresh.html` 那个宏写着「点下去图标转圈（base.html 里
        # [data-page-refresh] 那段设 aria-busy）」，壳里 `FilterBar` 整套转圈机器都搬来了
        # （`_spin` 八帧 / `_spin_timer` / `set_busy()` / `is_busy()` / `_idle_icon()`），
        # 可 `set_busy` 全仓**只有测试调**、`refresh_clicked` 全仓**没人接** ——
        # `tools/qt_dead.py` 于是量出「matches/刷新：按了什么都没发生」（重查同一个库、
        # 行一模一样、字一个不动、也不转圈）。`_bar_changed` 只管重取数，转圈这一半丢了。
        # 接上：转起来 → 走 `changed` 那条路重取 → 取完停下来
        self.bar.refresh_clicked.connect(self._refresh_now)
        self.bar.set_theme(self._theme)
        root.addWidget(self.bar)

        # 表（`.card.table-wrap` 里一张 `table.matches`）
        card = QFrame()
        card.setProperty("card", True)
        card.setObjectName("evoTableCard")
        card_box = QVBoxLayout(card)
        card_box.setContentsMargins(CONTENT_PAD[0], 14, CONTENT_PAD[0], 14)
        card_box.setSpacing(GAP)
        root.addWidget(card)

        self.model = qt_model.MatchModel()
        self.table = QTableView()
        self.table.setObjectName("evoMatches")
        self.table.setMinimumWidth(0)
        #: ⚠ 第 124 轮：九列的 min 加起来 724，`.table-wrap` 网页那边是 `overflow-x: auto`
        #: （`style_base.css:503`），壳里那一层原来是 `card_box` 直接摆表 —— 表把整页顶到 724，
        #: 页宽 528 以下 `body` 冻住。套 `TableScroll`（agent-3 第 121 轮那个）以后
        #: **卡片自己的 min 变成 0 那一档**，表在滚动区里横向溢出 = 浏览器那个性质。
        #: ⚠ `setWidgetResizable(False)`：里面那张表保持 `sizeHint()`（九列 724），
        #: 套 `True` 会被压到卡片那么宽、九列挤成一团
        self.table.setSizeAdjustPolicy(QAbstractItemView.SizeAdjustPolicy.AdjustToContents)
        self.table.setModel(self.model)
        self._delegate = BadgeDelegate(self.model.columns(), theme=self._theme)
        self.table.setItemDelegate(self._delegate)
        self._delegate.star.connect(self._star_clicked)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(qt_model.ROW_H)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_clicked)
        self.table.doubleClicked.connect(self._row_clicked)
        for index, column in enumerate(self.model.columns()):
            self.table.setColumnWidth(index, column.width)
        self.table_scroll = TableScroll(inner=self.table)
        #: ⚠ 第 125 轮：原来这里两行（视口 `Ignored` + `setMinimumHeight(0)`）—— 那是
        #: `TableScroll` 视口拿表的 sizeHint 当自己下限那一档的补丁，**挪进 `TableScroll.__init__`**
        #: 了（`qt_stats_tables.py`），谁套谁都不用再打一遍。这里两行撤掉
        card_box.addWidget(self.table_scroll, 1)

        self.empty = QLabel("")
        self.empty.setObjectName("evoEmpty")
        self.empty.setProperty("muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(TABLE_MIN_H)
        card_box.addWidget(self.empty)
        self.empty.setVisible(False)

        # 点开一局展开的那一块（网页那边是表里插的 mate-row + detail-row，壳里是表下面一张卡）
        self.detail = MatchDetail(self._conn)
        self.detail.saved.connect(self._detail_changed)
        self.detail.deleted.connect(self._detail_changed)
        self.detail.favorite_toggled.connect(lambda _on: self._detail_favorite())
        self.detail.share_requested.connect(self._open_share)  # 第 123 轮
        self.detail.set_theme(self._theme)
        #: ⚠ 第 124 轮：套完 `TableScroll` 之后整页的下限**换人**了 —— 详情卡（`#evoDetail`）
        #: 那一排五颗按下件 + 表单两栏 min **578**，body 还是冻在 724。网页那边 `.detail` 是 grid
        #: `2fr 3fr`、两栏都 `min-width: 0` —— 壳里照总览页第 123 轮那八张卡同一个办法放开
        self.detail.setMinimumWidth(0)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.detail)
        #: `:274` 那句 `.action-hint`（摆在展开那一块的**下面**）
        self.shot_hint = QLabel("")
        self.shot_hint.setObjectName("evoMatchShotHint")
        self.shot_hint.setWordWrap(True)
        self.shot_hint.setVisible(False)
        root.addWidget(self.shot_hint)

        # 分页（`.pager`）：共 N 局 · 当前显示 a–b，右边上一页 / 下一页 + 第 x–y 局 / 第 p–q 页
        pager = QHBoxLayout()
        pager.setContentsMargins(0, 0, 0, 0)
        pager.setSpacing(GAP)
        self.count = QLabel("")
        self.count.setObjectName("evoPagerCount")
        self.count.setProperty("muted", True)
        self.page_label = QLabel("")
        self.page_label.setProperty("muted", True)
        self.prev_btn = QPushButton("上一页")
        self.prev_btn.setObjectName("evoPagerPrev")
        self.prev_btn.clicked.connect(lambda: self.move_page(-1))
        self.next_btn = QPushButton("下一页")
        self.next_btn.setObjectName("evoPagerNext")
        self.next_btn.clicked.connect(lambda: self.move_page(1))
        for button in (self.prev_btn, self.next_btn):
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(PAGER_H)
        #: ⚠ 第 124 轮：这一行原来是 652 最小宽 —— 两句话（各 216）+ 两颗按钮（各 80）
        #: 排成一排，页宽 700 以下整页就冻在 724。网页那边 `.pager` 是
        #: `flex-wrap: wrap; gap: 16px`（`style_base.css:602`），按钮那一组自己又是一个
        #: flex（`.pager-buttons { gap: 4px }`）—— 窄下来**按钮那组整组换到下一行**，
        #: 两句话是被挤的那个（`1fr` 那一档的性质）。壳里：
        #: ① 两颗按钮收进 `.pager-buttons` 那一层（换行按组走、组内 gap 4）
        #: ② 两句话 `Ignored`（布局不看它们的 sizeHint，窄了就裁字）
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(4)
        buttons.addWidget(self.prev_btn)
        buttons.addWidget(self.next_btn)
        #: ⚠ 第 124 轮抓图核出来的：这一段原来把 `addWidget(count)` / `addStretch(1)` /
        #: `addWidget(page_label)` 那三行**整块换掉了**（old 那三行就在匹配范围里）→
        #: 抓图上分页那一行只剩两颗按钮、各自撑满半行，「共 17 局」和「第 1–17 局 / 第 1 页」
        #: 两句话**全没了**。摆回去（模板顺序：句子 · 推 · 第二句 · 按钮那一组）
        pager.addWidget(self.count)
        pager.addStretch(1)
        pager.addWidget(self.page_label)
        pager.addLayout(buttons)
        #: 130 那一句被裁成「当前显示 1-」。`Ignored` 那一档布局只看下限 → 下限得真够那句话
        #: ⚠ 第 128 轮第二版：120 还是不够 —— 量出来「第 1–20 局 / 第 1–2 页」`sizeHint` 123、
        #: 给 120 → `qt_squeeze` 压窄那一支（`0 < got < want - 2`）报一条。三位数页码那句更长
        #: → 给到 160（这一行不是整页最小宽的约束，约束是详情卡 556）
        #: ⚠ 第 511 轮：0 局的真库上抓图，「第 1–1 页」只剩一个「第」字 —— 循环里 count 那格
        #: 170 不够「共 1,234 局 · 当前显示 1,221–1,240」（12px 下要 240），抬到 240；
        #: page_label 那句 60 像素就够，160 富余、不动
        for label, room in ((self.count, 240), (self.page_label, 160)):
            #: ⚠ 第二版抓图核出来的：光 `Ignored` 不行 —— 那一档布局看的是 `minimumSizeHint()`，
            #: 不折行的 QLabel 那个值只有十几像素，右边又有 `addStretch(1)` 抢 →
            #: **两句话被压成零宽、整行看不见**（684 那张图核出来的）。给个下限，宽的时候照原样、
            #: 窄了裁字（`.pager` 那边 `flex-wrap` 是把按钮挤到下一行，壳里是裁字，一个性质）
            #: ⚠ 第 511 轮第三刀：`Ignored` 那一档**布局分 stretch 的时候当它是 0 宽** ——
            #: stretch 按 sizeHint 分完剩余全给它，等 minimumWidth 再把 label 撑回 160，
            #: label 的位置不变、右边又挤着 buttons 子布局 → **label 和按钮重叠 140px**，
            #: 抓图上「第 1–1 页」只露出「第」，后面全压在「上一页」底下（1280 和 1064
            #: 两种窗宽都量到：prev 的 x 恒等于 label.x + 20）。换 `Preferred`：sizeHint
            #: 参与分配、stretch 不再多吃那 160，minimumWidth 那道地板留着裁字
            label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            label.setMinimumWidth(room)
        self.pager = pager
        root.addLayout(pager)

        # 提示条（网页 _favorite_note.html）：摆在整页最下面。点收藏 / 取消收藏、导出失败都说一句话
        self.note = FavNote()
        self.note.watch.connect(self._watch_video)
        self.note.favorite_picked.connect(self._note_favorite)
        self.note.set_theme(self._theme)
        root.addWidget(self.note)
        # ⚠ 这一列原来**一个 stretch 都没有**：六个东西都是 Preferred，视口比它们高的时候
        # 多出来的地方按 sizeHint 比例摊给每一个 —— 真窗口量到筛选栏 111 高的东西被给了
        # **305**（网页那边 `.filters` 是文档流、就只有内容那么高，多出来的留在页面底部）。
        # 末尾补一个弹性项，多出来的地方留到最后（第 88 轮抓图抓出来的）
        root.addStretch(1)

        self.load_accounts()
        if not defer:
            self.reload()

    def showEvent(self, event):
        """第一次显示完才取数（窗口里那一份）：壳先出来，数字下一帧落进来。"""
        super().showEvent(event)
        if self._defer and not self._loaded:
            self.reload()

    # ---------- 账号 ----------

    def load_accounts(self):
        """账号下拉（表还没有就空着）。跟着账号走的两个下拉在 reload 里填。"""
        accounts, account_id, names = qt_model.accounts_view(self._conn)
        self.bar.set_accounts(accounts, account_id)
        self._query = self._query.with_(names=names, account_id=account_id)

    def _account_changed(self):
        """换了账号：账号那两维不在筛选栏上，条件重拼一遍、回第一页。"""
        accounts, _picked, names = qt_model.accounts_view(self._conn)
        account_id = self.bar.account_id()
        self._query = self.bar.query(names=names, account_id=account_id).with_(offset=0)
        self.reload()

    # ---------- 取数 ----------

    def query(self):
        """现在这套条件。"""
        return self._query

    def page(self):
        return self._query.page()

    def pages(self):
        return qt_model.pages(self._total, self._limit)

    def open_match(self, match_id):
        """翻到某一局所在的那一页并且展开它（总览页点最近对局的一行、通知栏点某一局时用）。
        网页那边是 `?open=<id>`（详情表单要再点一次「详情与修改」，这里一律全展开）。"""
        number = qt_model.page_of(self._conn, str(match_id), self._query)
        if number:
            self._query = self._query.paged(number)
            self.reload()
        self.expand(match_id, full=True)
        self.row_clicked.emit(str(match_id))

    def open_page(self, page):
        """翻到第 page 页（1 起）。"""
        self._query = self._query.paged(page)
        self.reload()

    def move_page(self, direction):
        target = self._query.offset + self._limit * direction
        if 0 <= target < max(self._total, 1):
            self._query = self._query.with_(offset=target)
            self.reload()

    def set_query(self, q, keep_page=False):
        """外面换条件（只看待确认、翻到某一局）：筛选栏跟着摆一遍。"""
        self._query = q if keep_page else q.with_(offset=0)
        self.reload()

    def expand(self, match_id, full=True, map_from_rotation=None):
        """展开这一局（点开一行、open_match 用）。同一条已经展开就收起（网页那边再点一次链接就是收起）。"""
        if str(self._open_id) == str(match_id) and self.detail.isVisibleTo(self):
            self.collapse()
            return
        view, mates = self._match_view(match_id)
        if view is None:
            self.collapse()
            return
        self._open_id = match_id
        #: `:129` 那个 `<a aria-expanded="true" aria-label="展开第 N 号对局的队友">`
        #: —— 壳里那一格不是控件（整行都能点、展开是表底那一块），只能记在表上
        #: ⚠ 第 333 轮复查：`matches.html:129` aria-expanded + `:171` 详情展开——
        #: 网页读屏念「已展开」。壳里 table 记展开态（setAccessibleName），补 accessibleDescription
        #: （expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        self.table.setAccessibleName(f"第 {match_id} 号对局的队友")
        self.table.setAccessibleDescription("已展开")
        videos = {}
        try:
            import panel_recordings

            # ⚠ 第 112 轮：conn 递进去（`match_links` → `_match_recordings` → `account_view`
            # 三处都要 Flask 的应用上下文，壳里没有）
            videos = panel_recordings.match_links(self._rows, self._conn)  # 原始行（它按 match_id 找）
        except Exception:  # noqa: BLE001  录像没开、或者库还没建：不影响展开
            videos = {}
        if map_from_rotation is None:
            map_from_rotation = _map_from_rotation(self._conn, match_id, view)
        self.detail.set_match(view, mates, video_id=videos.get(int(match_id) if str(match_id).isdigit() else match_id),
                              full=full, map_from_rotation=map_from_rotation, share=self._share_of(view))
        self.detail.set_theme(self._theme)
        self._set_shot_hint(view)

    def _share_of(self, view):
        """「分享这局」那一坨 payload —— 抄 `panel_matches.py:171-173` 那一支。

        ⚠ 门是 `not needs_review`：路由那边写着「分享这一局：待确认的局不能分享（数据还没确认）」
        （`panel_matches.py:157`）。`account_id` 从原始行里找（`view` 那一份不带它，
        `display_player_name` 拿不到就照原样显示）。"""
        if view["needs_review"]:
            return None
        account_id = None
        for row in self._rows:  # `sqlite3.Row`：没有 `.get()`，用 `.keys()` 探
            keys = row.keys()
            if "match_id" in keys and str(row["match_id"]) == str(view["id"]):
                account_id = row["account_id"] if "account_id" in keys else None
                break
        name = view["player_name"]
        player = None
        if name != "—":
            #: ⚠ `display_player_name` 里要 `account_view()`（Flask 上下文）—— 壳里没有，
            #: 掉出来 `RuntimeError: Working outside of application context`。照它自己那句
            #: 文档「找不到所属账号时照原样显示」降级（`qt_overview` 第 82 轮 `_share_view` 同一档）
            try:
                player = display_player_name(name, account_id=account_id)
            except Exception:  # noqa: BLE001
                player = name
        return {"player": player, "options": [{**share_options("match", match_id=view["id"]), "label": "单局战绩"}]}

    def _open_share(self, _match_id):
        """分享对话框（和总览页段位卡右上角那颗是同一个 `<dialog>`、同一个 `ShareDialog`）。

        ⚠ 基址照 `qt_detail.panel_port()` 拼（壳里没有 Flask 的请求上下文，
        `share_url()` 第 82 轮那一支已经把三个 `/share/<kind>.svg` 拼好了）。"""
        share = getattr(self.detail, "_share", None)
        if not share:
            return
        dialog = ShareDialog(share, base=f"http://127.0.0.1:{panel_port()}", parent=self)
        dialog.set_theme(self._theme)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._share_dialog = dialog
        dialog.show()

    def collapse(self):
        self._open_id = None
        #: `:129` 收起来那一档（`aria-expanded="false"`）
        self.table.setAccessibleName("")
        self.detail.setVisible(False)
        self.shot_hint.setVisible(False)

    def _match_view(self, match_id):
        """这一局的 `view()` + 队友（`mate_view` 的列表）。表里那一行是校准行时没有。"""
        view = next((v for v in self._views if str(_raw(v, "id")) == str(match_id)), None)
        if view is None:
            return None, []
        try:
            mates = [panel_rows.mate_view(m) for m in storage.teammates_of(self._conn, view["id"])]
        except Exception:  # noqa: BLE001
            mates = []
        return view, mates

    def _set_shot_hint(self, view):
        """`:273-274` 那句（第 119 轮）：这一局的截图存着、「保留全部截图」关着、又不是总结页那张
        → 保存 / 确认之前说一句「后，这一局的截图会删除（…）」。三个条件都不满足就藏着。"""
        import screenshots

        got = dict(view or {})
        text = ""
        try:
            if (got.get("evidence_recorded") and not screenshots.keep_all()
                    and not got.get("evidence_summary")):
                text = SHOT_HINT.format(verb="确认" if got.get("needs_review") else "保存")
        except Exception:  # noqa: BLE001  库还没建、app_settings 读不了：不显示就完了
            text = ""
        self.shot_hint.setText(text)
        self.shot_hint.setVisible(bool(text))
        return text

    def _detail_changed(self):
        """存好了 / 删掉了：重新取这一页（网页那边是 redirect 回列表）。"""
        match_id = self._open_id if self._open_id is not None else None
        self.reload()
        if match_id is not None and any(str(_raw(r, "id")) == str(match_id) for r in self._views):
            self.expand(match_id, full=self.detail.full())

    def _detail_favorite(self):
        """收藏变了：只把那一句改过来，不重新取数（网页那边是 POST 完改星）。"""
        pass

    def _bar_changed(self):
        """筛选栏动了：用它那一排重拼条件（回第一页）。排序是这一页内部的，重取以后自然没了，和网页一致。"""
        self._query = self.bar.query(names=self._query.names, account_id=self._query.account_id).with_(offset=0)
        self.reload()

    def _refresh_now(self):
        """刷新那颗（`_page_refresh.html`）：转起来 → 重取一页 → 停下来。

        `FilterBar.changed` 已经发了、`_bar_changed` 已经把数取回来了（信号顺序在前），
        这儿只是补上「转圈」那一半：先 `set_busy(True)` 让图标动起来并挡住连点，
        `reload()` 是同步的，末尾 `set_busy(False)` 回到第 0 帧。
        第 114 轮以前这个槽**根本不存在**（`refresh_clicked` 没人接），
        转圈那一半整个丢了 —— `qt_dead` 量的就是它。"""
        self.bar.set_busy(True)
        self.reload()
        self.bar.set_busy(False)
        return self.bar.is_busy()

    def reload(self):
        """按当前条件取一页（`qt_model.run` 那一处）。"""
        self._loaded = True
        self._fill_filters()
        self._load()

    def _fill_filters(self):
        """两个下拉的选项从库里来（和网页一样：`storage.distinct_values`）。
        筛的那个传奇 / 地图已经没有对局时照样列出来、选中（不然下拉写「全部」、列表还在按它筛）。"""
        q = self._query
        legends = qt_model.legends(self._conn, q)
        maps = qt_model.maps(self._conn, q)
        if q.legend and q.legend not in legends:
            legends.append(q.legend)
        if q.map_name and q.map_name not in maps:
            maps.append(q.map_name)
        self.bar.set_query(q, legends=legends, maps=maps)

    def _load(self):
        """真去查（库不在、表还没建时显示空表，别把窗口带崩）。
        排位（或全部模式）+ 没有别的筛选时，把 RP 校准行插进来（`merge_calibration`，同网页 168 行那个条件）。"""
        try:
            raw, total = qt_model.run(self._conn, self._query)
            rows = _with_calibration(self._conn, self._query, raw, self.pages())
        except Exception as exc:  # noqa: BLE001
            raw, rows, total = [], [], 0
            self._log_warn("对局查不出来：%s", exc)
        self._rows, self._views, self._total = list(raw), list(rows), total
        self.model.set_rows(self._views)
        self._apply_text()
        self._show_banner()

    def _log_warn(self, text, *args):
        import logging

        logging.getLogger("evo.qt").warning(text, *args)

    def _show_pager(self):
        page, total = self.page(), self._total
        first = self._query.offset + 1 if total else 0
        last = min(self._query.offset + self._limit, total)
        found = len(self.model.rows())  # 搜索框只在这一页里筛，所以另写一句「这一页找到 M」
        if found != total and self.search_text().strip():
            self.count.setText(f"共 {total:,} 局，这一页找到 {found} 局")
        else:
            self.count.setText(f"共 {total:,} 局" + (f" · 当前显示 {first}–{last}" if total else ""))
        self.page_label.setText(f"第 {first}–{last} 局 / 第 {page}–{self.pages()} 页" if total else "第 1–1 页")
        # pages() 要带 limit：--limit 5 时 27 局是 6 页，不传就是按 20 算成 2 页
        self.prev_btn.setEnabled(self._query.offset > 0)
        self.next_btn.setEnabled(self._query.offset + self._limit < total)

    def _fit_table(self):
        """表自己长到内容那么高，竖向让**整页**滚。

        网页那边 `.table-wrap` 只有 `overflow-x: auto`（`style_base.css:503`），
        20 局就是把卡撑到 20 行、整页滚。壳里原来是 `card_box.addWidget(self.table, 1)`：
        拉伸那一档给的是**视口剩下的**高度，于是 20 局压进 4 行、表里又冒一条竖滚动条
        （抓图上那条 4 行的滚动条，右边离卡边还有 12 像素）。

        用 `setMinimumHeight` 不用 `setFixedHeight`：行数少的时候 stretch 那一档还让它撑满，
        行数多的时候视口不够高、外层 `QScrollArea` 出滚动条。
        行高是 `verticalHeader().setDefaultSectionSize(ROW_H)` 定死的，算得准。"""
        head = self.table.horizontalHeader().sizeHint().height()
        want = head + self.model.rowCount() * qt_model.ROW_H + 2
        if want != self.table.minimumHeight():
            self.table.setMinimumHeight(want)
        #: ⚠ 第 128 轮：那个下限还得**传到 `TableScroll` 那一层** —— 表 min 725、卡却只有 102：
        #: 外壳那一档给卡的高度是 `sizeHint()` 算的，而 `QScrollArea` 的 `sizeHint()` 不看里面那张表
        #: （视口 `Ignored` 之后更是 -1）→ 卡 102、滚动区 72、表 725 → `qt_squeeze` 比视口对页面
        #: 就报「`evoTableScrollViewport ⊃ evoMatches` 溢出」（`test_tools_squeeze` 那一支抓的）。
        #: 下限挂在滚动区上，卡的最小高才跟着长（整页照旧一起滚）
        if want != self.table_scroll.minimumHeight():
            #: ⚠ 第 129 轮：滚动区**和视口**两层都要挂（`TableScroll.set_inner_min_height`）——
            #: 只挂滚动区的话视口拿「滚动区高 − 横条高」→ 竖条 range 永远是横条那 8 个像素
            self.table_scroll.set_inner_min_height(want)
        return want

    def _apply_text(self):
        """搜索框：在当前这一页里筛（网页没有这个框，SQL 里也没有模糊查询）。"""
        text = self.search_text().strip().lower()
        rows = self._views  # 显示行（model 里那一行就是它，展开时按 view 的 id 找）
        if text:
            # 校准行没有 legend / map（`_raw` 两种行都认）
            rows = [r for r in self._rows
                    if text in str(_raw(r, "legend") or "").lower() or text in str(_raw(r, "map") or "").lower()]
        self.model.set_rows(rows)
        self._show_pager()
        self._fit_table()
        self.empty.setVisible(not rows)
        if not rows:
            self.empty.setText(_empty_text(self._query, self._total, self.search_text()))

    def search_text(self):
        return self.bar.search.text()

    def _show_banner(self):
        """横幅：有识别结果不确定的局时出现（网页那边 `?review=1` 时整条不出来）。"""
        count = storage.count_review(self._conn, self._query.names, account_id=self._query.account_id)
        self.banner.setVisible(bool(count) and not self._query.only_review)
        if count:
            self.banner.setText(f"⚠ 有 {count} 局识别结果不确定，需要你确认　　去确认 →")

    def _star_clicked(self, row):
        """点了名次那一格里的星星（网页那边是 `button[data-favorite]`）。"""
        if 0 <= row < len(self._views):
            self.toggle_star(self._views[row])

    def toggle_star(self, view):
        """收藏 / 取消收藏这一局：翻转 → 有录像收藏的那一种要问一句 → 更新这一行 + 提示条。

        网页那边是 fetch POST 到 `/match/<id>/favorite`，回 `{}` / `{kept}` / `{confirm}` /
        `{warning}`；`confirm` 时弹 `#match-unfavorite`，答完再 POST 一次带上 choice。
        """
        match_id = int(_raw(view, "id"))
        row = storage.get_match(self._conn, match_id)
        on = not bool(row["favorite"]) if row is not None else not bool(_raw(view, "favorite"))
        result = toggle_favorite(self._conn, match_id, on)
        video = result.get("confirm") or result.get("kept")
        if result.get("confirm") and not on:
            dialog = UnfavDialog(video, self)
            answer = dialog.exec()
            if answer == 2:  # 先看录像：战绩收藏照样不写，只是把录像页开出来
                self._note("已取消战绩收藏，先看录像", video)
                self._watch_video(video)
                self._flip_star(view, match_id, on)
                return
            finish_favorite(self._conn, match_id, on, dialog.choice, video)
            if dialog.choice == "remove":
                self._note("已取消战绩收藏，手动收藏的录像也一起取消了", None)
            else:
                self._note("已取消战绩收藏，手动收藏的录像已保留", video)
        elif result.get("kept"):
            self._note("已取消战绩收藏，手动收藏的录像已保留", result["kept"])
        elif result.get("warning"):
            self._note(str(result["warning"]), None)
        elif on:
            #: `:7` 那一档：收藏完提示条上那颗变成「同时取消战绩收藏」，
            #: 点一下录像的收藏也跟着走（网页 `shortcut.enabled` 就是这一支翻的）
            self._note("已收藏这一局", video, match_id=match_id, enabled=True)
        else:
            self._note("已取消战绩收藏", video, match_id=match_id, enabled=False)
        self._flip_star(view, match_id, on)
        if self.bar.favorites.isChecked():  # 只看收藏时取消收藏，那一行该消失 → 重新取数
            self.reload()

    def _flip_star(self, view, match_id, on):
        """把这一行的 favorite 翻过来（不重新取数，免得选完排序和滚动位置都跳回第一页）。"""
        for index, item in enumerate(self._views):
            if int(_raw(item, "id")) == match_id:
                item = dict(item)
                item["favorite"] = on
                self._views[index] = item
                self.model.set_rows(self._views)
                break
        if str(self._open_id) == str(match_id):  # 展开的那张卡上那颗收藏按钮也要跟着换字
            self.expand(match_id, full=self.detail.full())

    def _watch_video(self, video_id):
        """看这一局的录像 —— 发信号让窗口切到录像页（第 60 轮，原来是 `webbrowser.open`）。

        两件事：

        1. **为什么不再打浏览器**：壳都已经是 Qt 应用了，录像页就在 `NAV` 里
           （`recordings.page`），该窗内切页。第 60 轮写整窗冒烟测试点了战绩页
           那 11 颗按钮，这一颗每跑一次就抢一次浏览器，连着弹了十几个标签。
        2. **为什么先判空**：`_note(text, video_id=None)` 那个默认值会一路漏下来 ——
           收藏那一行没带上录像 id 的时候，`FavNote.watch` 发出来的就是 `None`，
           拼出 `…/recordings?v=None` 这种网页。id 空的就只切页、不带参数。

        没人接的时候退回打浏览器：单独 `MatchesPage()` 出来跑测试、
        或者哪天 `_wire` 里那条 isinstance 分支被人删了，行为不至于变成「点了没反应」。
        `receivers` 要传信号本体，传实例上的属性会 TypeError（第 60 轮踩的）。

        **退回浏览器要记一行日志**（第 63 轮）：`tests/test_qt_matches.py` 的 `page_checks`
        在**裸 `MatchesPage`** 上测收藏那一路（没有窗口、没有接线），走的就是这条兜底。
        维护者的任务栏上因此堆了一排 `127.0.0.1:5000/recordings?v=777` —— 跑五遍
        `run_all.py --quick` 就是五个。产品侧没毛病（窗口里 `qt_app._wire` 一定接了），
        是测试没堵 `webbrowser.open`；`tests/fake_game.py` 那侧已经堵上一整片，
        这里再留一行日志，以后真弹了能一眼看出是哪一条路走的。
        """
        # `str(None)` 是 "None" 不是空串 —— `if not vid` 挡不住，拼出来正好是
        # `?v=None`（第 60 轮维护者看到的就是这个）。录像 id 是整数，所以
        # 直接要数字："" / None / "None" / "null" 全在这一步挡掉。
        vid = str(video_id or "").strip()
        if not vid.isdigit():
            vid = ""
        sig = self.__class__.watch_video
        try:
            if sig.receivers(sig) > 0:
                sig.emit(vid)
                return
        except (TypeError, AttributeError):
            pass
        if not vid:
            return  # id 是空的：网页那边只会给出 ?v=None，没意义，切页就够了
        url = f"http://127.0.0.1:{panel_port()}/recordings?v={vid}"
        self._log_warn("这一页没有窗口接「查看录像」（信号 0 个接收者），退回浏览器 %s", url)
        import webbrowser

        webbrowser.open(url)

    def _note(self, text, video_id=None, match_id=None, enabled=None):
        self.note.show_note(text, video_id, match_id=match_id, enabled=enabled)
        return self.note.label.text()

    def _note_favorite(self, match_id, on):
        """`:7` 那颗按下去：这一局的录像收藏跟着战绩走（网页 `favorite-shortcut` 那一支）。

        战绩收藏本身不动（`on` 就是现在那颗按钮要翻成的样子）。
        `panel_recordings` 那边录像收藏是 `toggle_favorite(video_id)`，
        没有 video 就只翻提示条那颗的字。"""
        row = storage.get_match(self._conn, int(match_id)) if self._conn is not None else None
        video = _raw(row, "video") if row is not None else None
        #: 录像的 id 就是那个 group（`panel_recordings.match_links()` 回
        #: `{战绩编号: 录像的 id}`，第 112 轮那条 conn 的老路）
        group = None
        try:
            import panel_recordings

            got = panel_recordings.match_links([row], self._conn) if row is not None else {}
            group = got.get(int(match_id) if str(match_id).isdigit() else match_id)
        except Exception:  # noqa: BLE001
            group = None
        if group:
            try:
                import qt_recordings

                #: ⚠ `qt_recordings.toggle_favorite(card, on)` 收的是**卡片那个 dict**
                #: （里面要 `group`），不是 id —— 第 117 轮写的时候差点传成 `video` 字符串
                qt_recordings.toggle_favorite({"group": str(group)}, not bool(on))
            except Exception:  # noqa: BLE001  录像不在磁盘上就算它没跟着
                pass
        self.note.fav_enabled = bool(on)
        self.note.fav_btn.setText(FOR_ON if on else FOR_OFF)
        self._note("同时收藏战绩" if on else "同时取消战绩收藏", video, match_id=match_id, enabled=on)
        return bool(on)

    def _export(self):
        """导出 CSV（网页是 `/export.csv` → `panel_data.export()`：`storage.write_csv` 写进 StringIO，
        `Content-Disposition: attachment` + 文件名 `evo_matches_YYYYMMDD.csv`）。

        壳里弹一次保存框，BOM 用 `utf-8-sig`（网页那边一样，Excel 打开才不乱码），
        `newline=""` 是为了不让 Python 把 csv 模块写的 \r\n 再换一遍（Windows 上会变成四个字节）。
        上次导出放哪儿就记着，下次从那个目录开始。
        """
        from paths import data_absolute

        name = f"evo_matches_{date.today():%Y%m%d}.csv"
        start = os.path.join(self._export_dir or data_absolute(""), name)
        target, _filter = QFileDialog.getSaveFileName(self, "导出全部对局", start, "CSV 文件（*.csv）")
        if not target:
            return None
        try:
            with open(target, "w", encoding="utf-8-sig", newline="") as handle:
                storage.write_csv(self._conn, handle)
        except OSError as e:
            self._log_warn("导出 CSV 失败：%s", e)
            self._note(f"导出失败：{e}", None)
            return None
        self._export_dir = os.path.dirname(target)
        self.export_clicked.emit()
        self._note(f"已导出到 {target}", None)
        return target

    def _go_review(self):
        """横幅点下去：只看这一批。勾上那个框会走 changed → reload。"""
        self.bar.review.setChecked(True)
        self.review_clicked.emit()

    # ---------- 表 ----------

    def _sort_clicked(self, section):
        """点表头：在当前这一页里排（网页也是）。击杀 / 助攻 / 击倒那一格是拼出来的（key 是 None），
        用 kind 去 SORT_FIELD 换（kda → kills）。"""
        columns = self.model.columns()
        column = columns[section] if section < len(columns) else None
        if column is None:
            return
        key = column.key or column.kind
        self._query = self._query.with_(sort_key=key)
        self.model.sort_by(key)
        self.table.horizontalHeader().setSortIndicator(
            section, Qt.SortOrder.AscendingOrder if not self.model.sort_state()[1]
            else Qt.SortOrder.DescendingOrder)

    def _row_clicked(self, index):
        """双击一行：展开 / 收起那一局（网页那边是点链接跳一次网址）。
        model 里那一行是 `panel_rows.view()` 的输出（键是 `id`，不是数据库的 `match_id`）。"""
        rows = self.model.rows()
        record = rows[index.row()] if 0 <= index.row() < len(rows) else None
        match_id = _raw(record, "id")
        if match_id is None:
            return  # 校准行（没有 id）
        self.expand(match_id)
        self.row_clicked.emit(str(match_id))

    # ---------- 主题 ----------

    def apply_theme(self):
        self.bar.set_theme(self._theme)
        self._delegate.set_theme(self._theme)
        self.model.set_theme(self._theme)
        self.detail.set_theme(self._theme)
        self.note.set_theme(self._theme)
        self.table.viewport().update()  # 星星的颜色是委托画的，换主题要重画



def _with_calibration(conn, q, raw, pages):
    """这一页的显示行（`view()` 那一份），排位 / 全部模式且没有别的筛选时把 RP 校准行插进来。
    照 `panel_matches.matches()` 168–173：`above` 是上一页最后一局的结束时间，比它晚的校准行在上一页。"""
    #: `:137` 那颗录像链接：`match_links` 那张表塞进每一行（第 114 轮末补的）
    try:
        links = panel_recordings.match_links(raw, conn)
    except Exception:  # noqa: BLE001  录像表还没建：这一格没链接而已
        links = {}
    views = []
    for one in raw:
        view = panel_rows.view(one)
        view["rec_link"] = links.get(one["match_id"]) or None
        views.append(view)
    if not (q.mode in (None, "ranked") and not (q.only_review or q.favorites_only or q.legend or q.map_name
                                                or q.stats_only)):
        return views
    try:
        # ⚠ `conn=conn` 是第 110 轮补的：不给的话 `calibration_rows` 走 `db()`（Flask 的 `g`）
        # → RuntimeError → 下面那个 `except Exception` 吞掉 → 校准行整块不显示
        cals = panel_matches.calibration_rows(names=q.names, between=q.between, account_id=q.account_id, conn=conn)
        above = None
        if q.page() > 1:
            prev, _ = storage.query_matches(conn, limit=1, offset=max(0, q.offset - 1), **q.args())
            above = prev[0]["ended_at"] if prev else None
        return panel_matches.merge_calibration(views, raw, cals, above, q.page() >= max(1, pages))
    except Exception:  # noqa: BLE001  校准表还没建：照样显示对局
        return views


def _map_from_rotation(conn, match_id, view):
    """地图是按当时的轮换补上的（开局画面没认出来、玩家后来没改过）——识别依据下面那串小字要写一句。"""
    try:
        from post_match import SOURCE_ROTATION

        row = storage.get_match(conn, match_id)
        if row is None:
            return False
        edited = (row["edited"] or "").split(",")
        return "map" not in edited and any(
            x["value"] == (view.get("form") or {}).get("map") for x in storage.readings_of(conn, match_id, "map")
            if x["source"] == SOURCE_ROTATION)
    except Exception:  # noqa: BLE001
        return False


def _empty_text(q, total, search=""):
    """空态那句话。前四种和 `matches.html` 282–288 一样；最后那条「这一页没有匹配的」是搜索框的
    （网页没有搜索框，所以没有这一句）——搜索只在这一页里筛，说清是这一页的事。"""
    if search:
        return "这一页没有匹配的对局。"
    if q.favorites_only:
        return "没有符合条件的收藏对局。"
    if q.mode or q.legend or q.only_review or q.map_name or q.stats_only:
        return "没有符合条件的对局。"
    if q.between is not None:
        # 网页那一句是 `_range.html:52` 的 `range_empty_text`（两段、还带「看看 上赛季、全部 的战绩」
        # 那两个链接）。壳里是一行，默认范围那一档照它的措辞说清是哪个赛季
        if tuple(q.between) == bounds(range_season(DEFAULT_RANGE)):
            return RANGES[DEFAULT_RANGE] + "还没有对局，打完一局就会算进来。"
        return "这个范围里还没有对局。"
    return "Evo 当前还没有任何对局记录。"


def review_count(conn, q):
    """这一批里有几局待确认（横幅和「去确认」用）。"""
    return storage.count_review(conn, q.names, account_id=q.account_id)


__all__ = ["FavNote", "FilterBar", "FilterPick", "FilterSeg", "MatchesPage", "PAGER_H", "TABLE_MIN_H",
           "MatchDetail", "UnfavDialog", "review_count"]  # 筛选栏来自 qt_filters、详情卡来自 qt_detail
