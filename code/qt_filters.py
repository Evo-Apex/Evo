"""战绩页的筛选栏（`.filters`；第 11 轮从 qt_matches.py 拆出来）。

网页那边是 `matches.html` 46–100 那一整块 form：账号下拉、赛季 seg、模式 seg、传奇、地图（含「地图未知」）、
三个勾选（只看待确认 / 只看收藏 / 只看计入统计的对局）、搜索框、导出 CSV、刷新。三件事：

- `FilterSeg`：一排互斥的按钮（赛季 / 模式）。**`pick()` 故意不发信号**——`set_query()` 往回摆的时候
  不能把用户刚选的那一项又弹回默认，所以它只是把按钮点亮，用户点哪个由 `clicked` 信号出去
- `FilterPick`：一个 `QComboBox` 套小标签（传奇 / 地图）。第一项永远是 `(全部, None)`——
  第 9 轮踩过：把「地图未知」摆在第一项，`set_query` 一填就把 27 局筛成 4 局
- `FilterBar`：把上面那些摆成两排（第 7 批定的）。第一排「按什么筛」，第二排「勾什么 + 右边那三个」。
  一排的时候 FilterBar 要 1686 像素宽，滚动视口才 1064，勾三个框、搜索框、导出、刷新全跑到视口外面去了
- 出口只有一个：`changed` 信号（无参），`MatchesPage` 收到就 `set_query(bar.query())` 重新取数

运行：python tests/test_qt_matches.py（filter_bar_checks / pick_checks / search_checks 查的就是这里）
"""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QToolButton, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import qt_model
import qt_theme
from panel_ranges import UNKNOWN_MAP_FILTER, range_season, ranges_now
from qt_model import Query
from qt_layouts import WrapBox
from qt_overview import _Themed
from seasons import bounds

CONTENT_PAD = qt_theme.CONTENT_PAD
FILTER_GAP = 16  # `.filters, .filter-form { gap: 16px }`（网页 `style_base.css:479`）
FILTER_LABEL_GAP = 6  # `.filter { flex-direction: column; gap: 6px }`：小标签在**上面**
FILTER_LABEL_PX = 12  # `.label { font-size: 12px }`


class FilterSeg(_Themed, QWidget):
    """一排互斥的按钮（`.seg`：圆角 8 的一条，选中的那块底色 `nav_on_bg`）。
    第一项是「全部」——网页那边 `mode=None` 就是全部、`range_key=""` 是全部赛季。"""

    picked = Signal(str)  # 选中的键（全部是 ""）

    def __init__(self, items, keys=None, parent=None, title=""):
        """`title` 给了就在这一排上面加一个小标签（网页 `.filter` 是 `flex-direction: column`，
        `matches.html:24` 那个「赛季」、`:33` 那个「模式」都是这么摆的；壳里原来两排都没标签，
        抓图上「本赛季 / 上赛季 / 全部」和「全部模式 / 排位 / 匹配 / 外卡 / 其他」
        两坨按钮挤在一起、看不出各管什么）。"""
        QWidget.__init__(self, parent)
        #: ⚠ 第 218 轮：`matches.html:26` 那个 `role="group" aria-labelledby`——
        #: title 给了就同时挂成读屏名（网页 label 就是 group 的名字）
        if title:
            self.setAccessibleName(title)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(FILTER_LABEL_GAP)
        self.label = None
        if title:
            self.label = QLabel(title)
            self.label.setObjectName("evoFilterLabel")
            self.label.setProperty("muted", True)
            outer.addWidget(self.label)
        row = QWidget(self)
        self.row = row
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self._buttons = []
        self._keys = list(keys) if keys is not None else [key for key, _ in items]
        first = self._keys[0] if self._keys else ""
        for key, name in items:
            button = QPushButton(name)
            button.setObjectName("evoSegItem")
            button.setCheckable(True)
            button.setChecked(key == first)  # 第一项是「全部」，默认选中（不设的话 key() 一直是 None）
            button.setProperty("seg_on", key == first)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, k=key: self._pick(k))
            self._buttons.append(button)
            box.addWidget(button)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for button in self._buttons:
            self._group.addButton(button)
        box.addStretch(1)
        outer.addWidget(row)

    def _paint(self, key):
        """选中的那块换底色（QSS 的 `[seg_on="true"]` 属性选择器，换了要重贴）。"""
        for index, button in enumerate(self._buttons):
            on = self._keys[index] == key
            button.setChecked(on)
            button.setProperty("seg_on", on)
            #: ⚠ 第 237 轮：`_range.html:12/:18` 那个 `aria-current="true"`——
            #: 网页选中那个 chip 带 aria-current，读屏念「当前」。壳里 chec
            #: ⚠ 第 352 轮复查：`stats_all.html:62/:71` mode/tier `aria-current="true"`
            #: ——网页读屏念「当前」。壳里 modes/tiers 都是 FilterSeg，_paint 统一刷
            #: desc（current 等价，237 已收，这条是复查）ked
            #: 对偶底色，但 aria-current 是**读屏状态**不是视觉——补 accessibleDescription
            button.setAccessibleDescription("当前" if on else "")
            button.style().unpolish(button)
            button.style().polish(button)

    def _pick(self, key):
        self._paint(key)
        self.picked.emit(key)

    def pick(self, key):
        """外面换条件时摆一下（不发信号）。"""
        self._paint(key)

    def keys(self):
        """这一排有哪几个键（`set_query` 摆回去的时候要用它兜底）。"""
        return list(self._keys)

    def key(self):
        for index, button in enumerate(self._buttons):
            if button.isChecked():
                return self._keys[index]
        return None


class FilterPick(_Themed, QFrame):
    """下拉框那两项（`.filter`）。

    ⚠ ⚠ 第 88 轮：网页那边 `.filter { display: flex; **flex-direction: column**; gap: 6px }` ——
    **小标签在上、下拉框在下**，两个东西宽度一样、左边对齐。壳里原来是一排 `QHBoxLayout`
    （标签在左、框在右、中间 `FILTER_LABEL_GAP = 8`），而且 `combo.setMinimumWidth(120)` 没有上限、
    `QHBoxLayout` 又按 stretch 分剩下的地方 —— 真机截图上「传奇」这个标签和它的下拉框之间
    空出 **250 像素**（标签在 x=20、框在 x=272），整排看着像四组不相干的东西。

    改成竖排以后标签就在框上面，框的宽度回到内容宽（`AdjustToContents`）。
    """

    picked = Signal(str)

    def __init__(self, label, all_label, parent=None):
        QFrame.__init__(self, parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(FILTER_LABEL_GAP)
        self.label = QLabel(label)
        self.label.setObjectName("evoFilterLabel")
        self.label.setProperty("muted", True)
        self.combo = QComboBox()
        self.combo.setObjectName("evoFilterCombo")
        # 网页那个 `select` 没有 `width`，就是内容宽（`padding: 8px 12px`）；
        # `AdjustToContents` 才跟着最长那一项走，缺省的 `PreferFixed` 会被布局压回去
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.combo.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        box.addWidget(self.label)
        box.addWidget(self.combo)
        self.combo.currentIndexChanged.connect(lambda _i: self.picked.emit(self.value()))
        self._all = all_label
        self.set_items([], None)

    def set_items(self, items, value=None):
        """换选项（[(键, 显示), …]），选中的是 `value`。
        第一项永远是「全部」（值是 None——以前地图那个下拉第一项塞的是「地图未知」的键，
        结果一打开就只筛地图未知的局，2026-12-18 第 9 轮改的）；「地图未知」是列表里的一项，由调的人给。"""
        wanted = value if value is not None else self.combo.currentData()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem(self._all, None)
        for key, name in items:
            self.combo.addItem(name, key)
        index = self.combo.findData(wanted)
        self.combo.setCurrentIndex(index if index >= 0 else 0)
        self.combo.blockSignals(False)

    def value(self):
        return self.combo.currentData()


class FilterBar(_Themed, QWidget):
    """筛选栏（`.filters`）。改了任何一项就重新取一次数（网页那边 `filter-form` 里
    所有 input 都带 `form` 属性，改一个就 submit）。

    ⚠ 第 439 轮复查：`_page_refresh.html:5` 1 处 aria-hidden="true"——page_refresh 宏里
    那个 16px 的刷新图标 svg（按钮内部，按钮本体带 aria-label「刷新战绩」）。壳里那批是
    self.refresh 那颗 QPushButton 顶着——accessibleName「刷新战绩」+ 图标是 8 帧转的
    （qt_theme.refresh_frames），读屏只念 accessibleName，图标 svg 天然不念（等价）。

    ⚠ 第 477 轮复查（P2 aria-label 面）：`_page_refresh.html:4` 1 条 aria-label——刷新
    （:4 那颗 icon-btn → :288 refresh.setAccessibleName 顶着，122 轮已收）。壳侧
    accessibleName 顶着，读屏念名字（aria-label 等价）。
    """

    changed = Signal()  # 条件变了（页面去重拼 Query、回第一页）
    account_changed = Signal()  # 换了账号（账号那两维不在这一排上，页面自己换）
    export_clicked = Signal()
    refresh_clicked = Signal()  # 只刷新（页面在这一发和取数结束之间转圈）

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoFilterBar")
        # 两排（网页的 .filters 是 flex-wrap，窄下来也会换行）：一排「按什么筛」，一排「勾什么 + 右边那几个按钮」。
        # 以前是一排 QHBoxLayout，真机上那一排 sizeHint 加起来 1686 像素，把 QScrollArea 的视口撑破，
        # 勾选、搜索框、导出、刷新全跑到视口外面看不见（2026-12-18 第 9 轮真机截图抓的）
        # ⚠ ⚠ 第 88 轮：三排 `QHBoxLayout` 换成一个 `WrapBox`（网页 `.filters` 是
        # `display: flex; flex-wrap: wrap; align-items: flex-end; gap: 16px`）。
        # 原来那三排是第 84 轮**照网页折出来的样子**手切的（「摆不下自动折行，壳里的
        # QHBoxLayout 不折，就照网页折出来的样子分成三排」）—— 切的时候用的是当时那一屏的宽度，
        # 1064 宽看着对，窗口一窄一宽就错：网页是**按内容顺序**摆满一行才折，
        # 壳里是死三排，于是「全部模式」那一组永远贴在最右边（网页那边它紧跟在赛季后面）、
        # 三个勾选框和搜索框永远在第三排（网页那边地图那个下拉后面还有地方就跟着走）。
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.box = WrapBox(spacing=FILTER_GAP)
        box.addLayout(self.box)
        # ⚠ 得自己报「我有 heightForWidth」：`WrapBox.hasHeightForWidth()` 是 True，可
        # `QSizePolicy.hasHeightForWidth()` 只看控件自己那一面 —— 不报的话上面那层布局
        # 按 Preferred 分剩下的地方，真窗口里这一条 111 高的东西被给了 **305**（第 88 轮量到）
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

        self.account = QComboBox()
        self.account.setObjectName("evoFilterAccount")
        self.account.setMinimumWidth(132)
        self.account.currentIndexChanged.connect(lambda _i: self.account_changed.emit())
        self.box.addItem(self.account)

        # ⚠ 第 100 轮：赛季这一格原来是 `[("", "全部赛季")] + panel_seasons()`，键是 `[""] + [season, last, all]`
        # —— **「全部赛季」和「全部」是同一个意思的两项**（网页 `RANGES` 只有
        # `season / last / 30 / today / all`，战绩页滤掉 30 和 today，剩 `本赛季 / 上赛季 / 全部` 三项，
        # `panel_matches.match_ranges()`）。而且 `FilterSeg` 默认勾第一项，
        # 壳里默认就落在「全部赛季」上、网页默认是 `DEFAULT_RANGE = season`（本赛季）。
        # 现在照网页三项，默认自然落在本赛季。
        seasons = panel_seasons()
        self.season = FilterSeg(list(seasons.items()), title="赛季")
        self.season.picked.connect(lambda _k: self.changed.emit())
        self.box.addWidget(self.season)

        # 模式那一格的「全部」是真有一项的（`matches.html:36` `<a …>全部</a>` = `mode=None`），不重复
        # ⚠ 第 113 轮：这一项字写的是「全部模式」—— 模板 `matches.html:36` 那个
        # `<a href="…" class="on">全部</a>` 就两个字（上面那行注释自己都抄了 `:36`）。
        # 第 56 类：名字搬的时候顺手加了个后缀
        self.mode = FilterSeg([("", "全部")] + [(k, v) for k, v in qt_model.mode_options()], title="模式")
        self.mode.picked.connect(lambda _k: self.changed.emit())
        self.box.addWidget(self.mode)

        # 传奇、地图挪到第二排（第 84 轮）：第一排原来五组，`sizeHint` 加起来 1300 多，
        # 滚动视口才 1064 —— 撑破视口的不只是原来那一排 1686，拆成两排以后**第一排自己**
        # 还是超的：截图上「地图」那个下拉直接被切掉一半，分页那条「下一页」也跟着跑到视口外面
        # （同一个滚动内容被最宽的-child 撑大）。网页那边 `.filters` 是 `flex-wrap: wrap`，
        # 摆不下自动折行；壳里的 QHBoxLayout 不折，就照网页折出来的样子分成三排
        self.legend = FilterPick("传奇", "全部传奇")
        self.legend.picked.connect(lambda _v: self.changed.emit())
        self.box.addWidget(self.legend)

        # ⚠ 第 113 轮：占位字原来写的是「地图未知」—— 模板 `matches.html:52` 第一项是
        # `<option value="">全部地图</option>`，「地图未知」是**最后一项真选项**
        # （`{{ unknown_map }}`，库里可能一局都没认出地图）。壳里拿它当"没筛"的占位，
        # 于是下拉框关着的时候看上去一直在按地图未知筛
        self.map_name = FilterPick("地图", "全部地图")
        self.map_name.picked.connect(lambda _v: self.changed.emit())
        self.box.addWidget(self.map_name)

        self.review = self._check("只看待确认")
        self.review.toggled.connect(lambda _v: self.changed.emit())
        self.favorites = self._check("只看收藏")
        self.favorites.toggled.connect(lambda _v: self.changed.emit())
        self.stats = self._check("只看计入统计的对局")
        self.stats.toggled.connect(lambda _v: self.changed.emit())

        self.search = QLineEdit()
        self.search.setObjectName("evoSearch")
        self.search.setPlaceholderText("在这一页里找")
        self.search.setClearButtonEnabled(True)
        # ⚠ 第 505 轮：内部 × 按钮没名字（qt_audit「没名字」项）——报名字
        for _btn in self.search.findChildren(QToolButton):
            if not _btn.objectName():
                _btn.setAccessibleName("清除")
        self.search.setFixedWidth(132)  # 定死：不然下拉和它抢地方，被压成「在这一…」
        self.search.textChanged.connect(lambda _t: self.changed.emit())
        self.box.addWidget(self.search)

        self.export = QPushButton("导出 CSV")
        self.export.setObjectName("evoExport")
        self.export.setToolTip("导出全部对局（每局带玩家名，可以自己按账号筛）")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.export.setProperty("_evo_hand_cursor", True)
        self.export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export.clicked.connect(self.export_clicked.emit)
        self.box.addWidget(self.export)
        # 刷新（网页 _page_refresh.html 那个 icon-btn refresh-btn）：图标 + 点了转圈。
        # 图标是 8 帧转的（qt_theme.refresh_frames），转着的时候点不动——网页那边是 aria-busy 时直接 return
        self.refresh = QPushButton("")
        self.refresh.setObjectName("evoRefresh")
        self.refresh.setToolTip("刷新")
        #: ⚠ 第 122 轮：`_page_refresh.html:4` 是**两个属性** ——
        #: `aria-label="{{ label }}"` + `title="刷新"`。壳里原来只有 title 那一半，
        #: aria 那一半补上：这一排只有战绩页在用，`matches.html:94` 传的是「刷新战绩」
        #: （录像页「刷新录像」、数据页「刷新我的数据」各自走自己那颗，见 `recordings.html:44` / `stats.html:31`）
        self.refresh.setAccessibleName("刷新战绩")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.refresh.setProperty("_evo_hand_cursor", True)
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.setIconSize(qt_theme.spin_size())
        self.refresh.setFixedSize(34, 34)
        self.refresh.clicked.connect(self._refresh_clicked)
        # ⚠ 第 114 轮：这颗的活是「把这一页重新读一遍」——筛选、滚动、行全留着，
        # 读出来的东西本来就一样，`tools/qt_dead.py` 光看快照永远量不出它活着。
        # 挂一个 `evoIdempotent` 属性说明这件事，尺子认它（转圈那一半由 `set_busy()` 补）
        self.refresh.setProperty("evoIdempotent", True)
        self._spin = qt_theme.refresh_frames(self._spin_color())
        self._spin_frame = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.timeout.connect(self._spin_tick)
        self._busy = False
        self._idle_icon()
        self.box.addWidget(self.refresh)
        # 导出和刷新靠右（网页 `.filters-end.push-right` 的 `margin-left: auto`）
        self.box.push_right(self.export)
        self.box.push_right(self.refresh)
        self.apply_theme()
        self.updateGeometry()

    def _check(self, text):
        """`.check`：一个方框加一句话（网页那边勾上就提交）。`.check { gap: 8px; min-height: 38px }`"""
        button = QCheckBox(text)
        button.setObjectName("evoFilterCheck")
        button.setProperty("_evo_hand_cursor", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(38)
        self.box.addWidget(button)
        return button

    def set_accounts(self, accounts, account_id=None):
        """账号下拉（`qt_model.accounts_view` 的那一份）。第一个是「全部账号」。"""
        box = self.account
        box.blockSignals(True)
        box.clear()
        box.addItem("全部账号", None)
        for account in accounts:
            box.addItem(qt_model.account_label(account), account["id"])
        picked = box.findData(account_id)
        box.setCurrentIndex(picked if picked >= 0 else 0)
        box.blockSignals(False)
        # ⚠ 第 113 轮：模板 `matches.html:92-95` 那颗按钮写的是
        # `导出 CSV{% if account_view.accounts|length >= 2 %}（全部账号）{% endif %}` ——
        # 两个账号以上时把「（全部账号）」写在名字里（导出的总是全部对局，怕以为只导这个账号的）
        self.export.setText("导出 CSV（全部账号）" if len(accounts) >= 2 else "导出 CSV")

    def account_id(self):
        return self.account.currentData()

    def query(self, names=None, account_id=None):
        """这一栏拼出来的 `Query`（赛季那一格换算成起止时刻；空键是「全部赛季」，不换算）。"""
        key = self.season.key()
        number = range_season(key) if key else None
        return Query(names=names, account_id=account_id, mode=self.mode.key() or None,
                     legend=self.legend.value() or None, map_name=self.map_name.value() or None,
                     between=bounds(number) if number is not None else None,
                     only_review=self.review.isChecked(), favorites_only=self.favorites.isChecked(),
                     stats_only=self.stats.isChecked())

    def set_query(self, q, legends=(), maps=()):
        """反着摆回去（换账号、翻到某一局之后）。下拉的选项从库里来，由调的人给。"""
        keys = self.season.keys()
        picked = "all" if q.between is None else _range_key(q.between)
        self.season.pick(picked if picked in keys else ("all" if "all" in keys else keys[0]))
        self.mode.pick(q.mode or "")
        self.legend.set_items([(n, n) for n in legends], q.legend)
        items = [(n, "地图未知" if n == UNKNOWN_MAP_FILTER else n) for n in maps]
        if UNKNOWN_MAP_FILTER not in [key for key, _ in items]:
            items.append((UNKNOWN_MAP_FILTER, "地图未知"))  # 「地图未知」永远有这一项（库里可能一局都没认出来）
        self.map_name.set_items(items, q.map_name)
        for box, value in ((self.review, q.only_review), (self.favorites, q.favorites_only),
                           (self.stats, q.stats_only)):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)

    # ---------- 刷新转圈 ----------
    def _spin_color(self):
        """图标跟着主题的正文色走（网页那边是 currentColor）。"""
        return qt_theme.colors(self._theme)["text"]

    def _idle_icon(self):
        self.refresh.setIcon(QIcon(self._spin[0] if self._spin else qt_theme.refresh_icon(self._spin_color())))

    def set_busy(self, on):
        """转起来 / 停下来。网页是 `aria-busy="true"` + CSS 的 evo-spin，转着的时候再点不算。"""
        self._busy = bool(on)
        self.refresh.setEnabled(not self._busy)
        if self._busy:
            self._spin_frame = 0
            self.refresh.setIcon(QIcon(self._spin[0]))
            self._spin_timer.start(qt_theme.SPIN_MS)
        else:
            self._spin_timer.stop()
            self._idle_icon()

    def is_busy(self):
        return self._busy

    def _spin_tick(self):
        self._spin_frame = (self._spin_frame + 1) % max(1, len(self._spin))
        self.refresh.setIcon(QIcon(self._spin[self._spin_frame]))

    def _refresh_clicked(self):
        """网页那边转着时直接 return；壳里靠 setEnabled(False)，这里再挡一道（防连点排队）。

        发两件事：`changed`（重拼条件、回第一页）+ `refresh_clicked`（页面要转圈）——
        分成两个是因为筛选栏里别的控件也发 `changed`，只有这个按钮该转。
        """
        if not self._busy:
            self.changed.emit()
            self.refresh_clicked.emit()

    def apply_theme(self):
        for widget in (self.season, self.mode, self.legend, self.map_name):
            widget.set_theme(self._theme)
        if self._spin:  # 换主题重画那几帧（颜色跟着正文色）
            self._spin = qt_theme.refresh_frames(self._spin_color())
        if not self._busy:
            self._idle_icon()


def panel_seasons():
    """战绩页的赛季筛选（本赛季 / 上赛季 / 全部）：没有「近 30 局」「今天」——列表本来就是从新到旧分页的。
    （网页那边是 `panel_matches.match_ranges()`；壳里不 import 那个模块，照它的规则写一遍。）"""
    return {k: v for k, v in ranges_now().items() if k not in ("30", "today")}


def _range_key(between):
    """起止时刻反查赛季的键（对不上就回「全部赛季」——比如自选日期那种 between）。"""
    for key in ranges_now():
        number = range_season(key)
        if number is not None and bounds(number) == between:
            return key
    return ""


