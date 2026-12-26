"""战绩页点开一局以后展开的那一块（第 10 轮从 qt_matches.py 拆出来）。

网页那边是 `matches.html` 143–300：每局下面插三行——队友行（`.mate-row`）、
展开的详情行（`.detail`：左边识别依据 `.evidence`，右边队友 + `.edit` 表单 + `.actions`）、
底下那一条（分享 + 「详情与修改」）。三个动作在 `panel_matches.py` 的路由里：
`update()`（272–360）、`delete()`、`match_favorite()`。

壳里的形状不一样：**网页是表里插行（列要跟表头对齐），壳是表下面一张卡**——
`qt_matches.MatchesPage` 双击一行、把那一局交给 `MatchDetail`，卡里就是它。理由：`QTableView` 插行要
自己实现 `insertRow` + 行号映射 + 排序后的落点，而 `merge_calibration` 已经在插校准行了；
一张卡省掉三行的高度，`flex` 那两栏也直接换成 `QHBoxLayout` 的权重。

拆出来的另一个原因是长度：两个文件加起来对 `matches.html` + 那三个路由（445 + 约 250 行）还在线内，
挤在 `qt_matches.py` 里就是 1292 行对 445 行的 2.9 倍。

运行：python tests/test_qt_matches.py（detail_checks / mate_checks / save_checks / delete_checks /
favorite_checks 那几段查的就是这里）
"""

from PySide6.QtCore import QRegularExpression, Qt, Signal
from PySide6.QtGui import QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

import panel_matches
import panel_rows
import storage
import screenshots
from qt_overview import _Themed, LegendIcon
import qt_model  # noqa: F401  常量（ROW_H 之类）以后要用；现在只用 _Themed
import qt_theme

CONTENT_PAD = qt_theme.CONTENT_PAD
GAP = qt_theme.GAP
FILTER_LABEL_GAP = 8  # 标签和输入框之间

# ---------- 展开那一块（网页的 .mate-row + .detail-row）----------

MATE_NONE_REVIEW = "这局没有总结页，对局中也没认出队友"
MATE_NONE = "没有队友的数据"
#: ⚠ 第 153 轮：`matches.html:263` 那个删除 form 的 `data-busy` —— 网页那边按下之后按钮
#: 换字 + 禁掉（`base.html:939-962`），壳里走 `qt_clips.press_busy()`（`_delete` 里接）
DELETE_BUSY = "正在删除…"


def _pick(combo, value):
    """下拉选中某个值（找不到就停在第一项）。"""
    index = combo.findData(value if value is not None else "")
    combo.setCurrentIndex(max(0, index))


def _info_text(view, map_from_rotation=False):
    """识别依据下面那串小字（matches.html 194）：玩家名 · 老板分 · 小队总击杀 · 急救 · 重生 · RP 来自 · 地图轮换。"""
    text = (f"玩家名 {view['player_name']} · 老板分 {view['participation']} · 小队总击杀 {view['squad_kills']}"
            f" · 急救 {view['revives']} · 重生 {view['respawns']}")
    if view.get("rp_source"):
        text += f" · RP 来自{view['rp_source']}"
    if map_from_rotation:
        text += " · 地图按当时的轮换补上"
    return text


class MateLine(_Themed, QWidget):
    """队友一行（`.mate-row`）：名字（悬停看 ID）+ 急救重生，右边传奇、击杀 / 助攻 / 击倒、伤害、生存。
    网页那边是表里插的一行（colspan=3 的名字格，底色 `nav_on_bg`），壳里是一个横向的小条——
    列不用跟表头对齐了，值一样借 `panel_rows.mate_view()`。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoMateLine")
        box = QHBoxLayout(self)
        box.setContentsMargins(10, 6, 10, 6)
        box.setSpacing(12)
        self.name = QLabel("")
        self.name.setObjectName("evoMateName")
        self.extra = QLabel("")
        self.extra.setObjectName("evoMateExtra")
        left = QHBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        left.addWidget(self.name)
        left.addWidget(self.extra)
        box.addLayout(left, 1)
        # 传奇那一格前面那个 18 像素的小头像（`matches.html:154` 的
        # `<td class="muted"><span class="legend-label">{{ legend_icon(m.legend_icon) }}…`）。
        # 第 93 轮接上：网页有、壳里光着名字。网页 `.mate-row` 那一档 td 是 muted，
        # 所以头像跟着 muted 走（`.legend-icon` 是 `background: currentColor`）
        self.legend_cell = QHBoxLayout()
        self.legend_cell.setContentsMargins(0, 0, 0, 0)
        self.legend_cell.setSpacing(6)  # .legend-label { gap: 6px }
        self.icon = LegendIcon()
        self.legend_cell.addWidget(self.icon)
        self.legend = QLabel("")
        self.legend.setObjectName("evoMateLegend")
        self.legend.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.legend_cell.addStretch(1)
        self.legend_cell.addWidget(self.legend)
        self.kda = QLabel("")
        self.kda.setObjectName("evoMateNum")
        self.kda.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.damage = QLabel("")
        self.damage.setObjectName("evoMateNum")
        self.damage.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.survival = QLabel("")
        self.survival.setObjectName("evoMateNum")
        self.survival.setAlignment(Qt.AlignmentFlag.AlignRight)
        # 四格定宽 84：传奇那一格是「头像 + 名字」一个 HBox，另外三格是 QLabel
        for label in (self.legend, self.kda, self.damage, self.survival):
            label.setMinimumWidth(84)
        box.addLayout(self.legend_cell)
        box.addWidget(self.kda)
        box.addWidget(self.damage)
        box.addWidget(self.survival)
        self._labels = [self.legend, self.kda, self.damage, self.survival]

    def set_mate(self, mate):
        """`panel_rows.mate_view()` 的那一行（名字没读到时写「名字没读到」，ID 放悬停提示里）。"""
        name = mate.get("name")
        self.name.setText(name or "名字没读到")
        self.name.setProperty("muted", not name)
        #: `:150-151` 那个 `<span class="muted"{% if m.player_id %} title="ID N">名字没读到</span>`
        tip = f"ID {mate['player_id']}" if mate.get("player_id") else ""
        self.name.setToolTip(f"{name or '名字没读到'}　{tip}".strip())
        self.name.setAccessibleName(f"{name or '名字没读到'}{('　' + tip) if tip else ''}")
        self.extra.setText(f"急救 {mate['revives']} · 重生 {mate['respawns']}")
        self.icon.set_legend(mate["legend"], "muted")
        self.legend.setText(mate["legend"])
        self.kda.setText(mate["kda"])
        self.damage.setText(mate["damage"])
        self.survival.setText(mate["survival"])

    def set_text(self, text):
        """一个队友也没有：`.mate-none` 那一句（网页那边是 colspan=8 一格）。"""
        for label in [self.name, self.extra] + self._labels:
            label.setText("")
        self.icon.set_legend("")
        self.name.setText(text)
        self.name.setProperty("muted", True)
        self.name.setToolTip("")

    def apply_theme(self):
        palette = qt_theme.colors(self._theme)
        for label in [self.name, self.extra] + self._labels:
            label.setStyleSheet(f"color: {palette['text']}; background: transparent;")
        self.legend.setProperty("muted", True)
        self.icon.set_theme(self._theme)


class MatchDetail(_Themed, QWidget):
    """点开一局展开的那一块（`.detail-row` 里的 `.detail`）：左边识别依据，右边队友两行 + 详情表单
    （本人游戏名、两个队友的名字和 ID、`panel_rows.EDITABLE` 那七个整数、模式 / 地图 / 传奇三个下拉），
    底下一条「详情与修改 / 收藏 / 看录像 …… 删除这局 / 保存修改（确认无误）」。

    网页那边是表里插三行（列跟表头对齐），壳里改成表下面一张卡：点开哪一行、卡里就是哪一局。
    表单照 `.form-grid`（三列、gap 12），带 `warn` 的字段描一圈 `warn_btn`。
    """

    saved = Signal()  # 存好了（页面重新取数）
    deleted = Signal()  # 删掉了这一局
    favorite_toggled = Signal(int)  # 收藏变了（0 / 1）
    #: ⚠ 第 123 轮：「分享这局」那一颗（`matches.html:169` `{% if share %}`）——
    #: 弹窗在 `qt_overview.ShareDialog`（和总览页段位卡右上角那颗同一个 `<dialog>`），
    #: 这张卡只发信号，`qt_matches` 接过去开（壳里那边有 `_theme` 和面板端口）
    share_requested = Signal(str)  # 点开分享对话框（带这一局的 id）

    def __init__(self, conn, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoDetail")
        self._conn = conn
        self._id = None
        self._view = None
        self._mates = []
        self._video_id = None
        self._full = True
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(GAP)

        self.card = QFrame()
        self.card.setObjectName("evoDetailCard")
        cols = QHBoxLayout(self.card)
        cols.setContentsMargins(16, 16, 16, 16)
        cols.setSpacing(GAP)
        box.addWidget(self.card)

        # ---- 左：识别依据（`.evidence`，网页 flex 1 1 360px）----
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        self.evidence_title = QLabel("识别依据（本局结算截图）")
        self.evidence_title.setObjectName("evoEvidenceTitle")
        self.evidence = QLabel("")
        self.evidence.setObjectName("evoEvidence")
        self.evidence.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.evidence.setWordWrap(True)
        self.evidence.setMinimumHeight(150)  # `.evidence-empty` 是 150 高的虚线框
        self.note = QLabel("")
        self.note.setObjectName("evoDetailNote")
        self.note.setWordWrap(True)
        self.info = QLabel("")
        self.info.setObjectName("evoDetailNote")
        self.info.setWordWrap(True)
        left.addWidget(self.evidence_title)
        left.addWidget(self.evidence)
        left.addWidget(self.note)
        left.addWidget(self.info)
        left.addStretch(1)
        cols.addLayout(left, 2)

        # ---- 右：队友 + 表单 + 底下那一条 ----
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(GAP)
        #: ⚠ 第 223 轮：`esports_watch.html:119` 那个 `role="group"
        #: aria-labelledby="watch-mates-label"`（「同队视角」）——网页是
        #: `watch-mates-list` 那个 span；壳里 mates_box 是纯 layout 没有宿主控件，
        #: 包一层 QWidget 挂名字（同队那几行 MateLine 挂进去）
        mates_host = QWidget()
        mates_host.setObjectName("evoDetailMatesGroup")
        mates_host.setAccessibleName("同队视角")
        mates_box = QVBoxLayout(mates_host)
        mates_box.setContentsMargins(0, 0, 0, 0)
        mates_box.setSpacing(4)
        #: ⚠ 第 229 轮：`esports_watch.html:117` 那个 `#watch-mates` 是 `hidden`
        #: （没同队时整个不显示）——壳里 mates_host 初始也收起来，`_fill_mates`
        #: 有人才露
        mates_host.setVisible(False)
        self.mates_box = mates_box
        right.addWidget(mates_host)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        right.addLayout(self.grid, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(8)
        #: ⚠ 第 123 轮：`mate-foot` 那一行**第一个**是分享（`matches.html:169`），
        #: 「详情与修改」跟在后面 —— 壳里原来整颗没有（`--min 4` 那一条就是它）。
        #: 门是 `{% if share %}`：路由里那一支写着「分享这一局：待确认的局不能分享
        #: （数据还没确认）」（`panel_matches.py:157`），所以 `set_match(share=…)`
        #: 只在 `not needs_review` 时给一坨 payload，其余时候这颗藏着
        self.share_btn = QPushButton("分享这局")
        self.share_btn.setObjectName("evoDetailShare")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.share_btn.setProperty("_evo_hand_cursor", True)
        self.share_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.share_btn.setToolTip("把这一局做成一张图片，发给别人")
        self.share_btn.setVisible(False)
        #: ⚠ 第 123 轮：方法叫 `_share_clicked` 不叫 `_share` —— payload 那个属性也叫
        #: `self._share`（`set_match` 里赋值），**同名会把绑定方法盖掉**，点下去是
        #: `TypeError: 'dict' object is not callable`，而它是在 Qt 的信号槽里抛的 →
        #: 只打一条栈、窗口活着（铁律 30 那一档，264 条全绿也抓不到）
        self.share_btn.clicked.connect(self._share_clicked)
        self.toggle_btn = QPushButton("详情与修改 ▾")
        self.toggle_btn.setObjectName("evoDetailToggle")
        self.toggle_btn.clicked.connect(self._toggle)
        self.fav_btn = QPushButton("收藏这一局")
        self.fav_btn.setObjectName("evoDetailFav")
        self.fav_btn.clicked.connect(self._toggle_favorite)
        self.replay_btn = QPushButton("看录像")
        self.replay_btn.setObjectName("evoDetailReplay")
        self.replay_btn.setVisible(False)
        self.replay_btn.clicked.connect(self._watch)
        self.status = QLabel("")
        self.status.setObjectName("evoDetailStatus")
        self.delete_btn = QPushButton("删除这局")
        self.delete_btn.setObjectName("evoDeleteMatch")
        self.delete_btn.clicked.connect(self._delete)
        self.save_btn = QPushButton("保存修改")
        self.save_btn.setObjectName("evoPrimary")
        self.save_btn.clicked.connect(self._save)
        for widget in (self.toggle_btn, self.fav_btn, self.replay_btn, self.delete_btn):
            widget.setProperty("_evo_hand_cursor", True)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
        foot.addWidget(self.share_btn)
        foot.addWidget(self.toggle_btn)
        foot.addWidget(self.fav_btn)
        foot.addWidget(self.replay_btn)
        foot.addStretch(1)
        foot.addWidget(self.status)
        foot.addWidget(self.delete_btn)
        foot.addWidget(self.save_btn)
        right.addLayout(foot)
        cols.addLayout(right, 3)

        self._build_fields()
        self.setVisible(False)

    # ---- 表单 ----

    def _build_fields(self):
        """表单那些格子（`.form-grid` 三列）。队友的名字和 ID 各占一格（网页的 `.identity-group` 内部也是两列），
        七个 `EDITABLE` 各一格，三个下拉各一格。两个 ID 框只收半角数字（网页那边也是，全角会存成对不上的 ID）。"""
        self.player = QLineEdit()
        self.player.setMaxLength(64)
        self.player.setPlaceholderText("这一局记的是谁")
        cell = self._cell(0, "本人游戏名", self.player)

        self.mate_names = []
        self.mate_ids = []
        for i in (1, 2):
            name = QLineEdit()
            name.setMaxLength(64)
            name.setPlaceholderText("游戏名")
            ident = QLineEdit()
            ident.setPlaceholderText("数字 ID")
            ident.setMaxLength(32)
            ident.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]*"), ident))
            self.mate_names.append(name)
            self.mate_ids.append(ident)
            cell = self._cell(cell, f"队友 {i} 游戏名", name)
            cell = self._cell(cell, f"队友 {i} 数字 ID", ident)

        self.fields = {}
        for name, (label, low, high) in panel_rows.EDITABLE.items():
            edit = QLineEdit()
            edit.setPlaceholderText("如 -7" if name == "rp_delta" else f"{low}–{high}")
            edit.setValidator(QRegularExpressionValidator(QRegularExpression("-?[0-9]*"), edit))
            self.fields[name] = edit
            cell = self._cell(cell, label, edit)

        self.mode_box = QComboBox()
        self.mode_box.addItem("", "未识别")
        for key, label in panel_matches.MODES.items():
            self.mode_box.addItem(label, key)
        self.map_box = QComboBox()
        self.legend_box = QComboBox()
        cell = self._cell(cell, "模式", self.mode_box)
        cell = self._cell(cell, "地图", self.map_box)
        self._cell(cell, "传奇", self.legend_box)
        for combo in (self.mode_box, self.map_box, self.legend_box):
            combo.currentIndexChanged.connect(lambda _i: self.status.setText(""))

    def _cell(self, cell, label, widget):
        """塞一格进表单（三列，满了换行）。返回下一格的位置。"""
        wrap = QWidget()
        wrap.setObjectName("evoDetailField")
        box = QVBoxLayout(wrap)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(FILTER_LABEL_GAP)
        caption = QLabel(label)
        caption.setObjectName("evoFieldLabel")
        caption.setProperty("muted", True)
        box.addWidget(caption)
        box.addWidget(widget)
        row, col = divmod(cell, 3)
        self.grid.addWidget(wrap, row, col)
        return cell + 1

    def _fill_form(self, view):
        form = view.get("form") or {}
        warn = view.get("warn_fields") or set()
        # 玩家名不在 form 里（form 只有七个 EDITABLE + 模式/地图/传奇），在 view 那一层
        current_name = view.get("player_name")
        self.player.setText("" if current_name in (None, "—") else str(current_name))
        for i in range(2):
            mate = self._mates[i] if i < len(self._mates) else None
            self.mate_names[i].setText(str(mate.get("name") or "") if mate else "")
            self.mate_ids[i].setText(str(mate.get("player_id") or "") if mate else "")
        for name, edit in self.fields.items():
            value = form.get(name)
            edit.setText("" if value in (None, "") else str(value))
            edit.setProperty("warn", name in warn)  # `.field input.warn`：描一圈 warn_btn
            edit.style().unpolish(edit)
            edit.style().polish(edit)
        self._fill_mode(form)
        self._fill_maps(form)
        self._fill_legends(form)

    def _fill_mode(self, form):
        self.mode_box.clear()
        #: ⚠ 第 147 轮（PR #297 评审）：占位那项 data 得是**空串**——原来 data 是「未识别」
        #: 四个字，`form_values()` 收出来 mode="未识别"，`save_edit` 拿它跟名单一比：不在名单、
        #: 也不等于原值 → 「模式选项无效」，改个伤害都存不下去。网页那边占位就是 value=""
        self.mode_box.addItem("未识别", "")
        for key, label in panel_matches.MODES.items():
            self.mode_box.addItem(label, key)
        current = form.get("mode") or ""
        if current and current not in panel_matches.MODES:
            self.mode_box.addItem(current, current)  # 名单外的野值也列出来，免得改别的项时清空它
        _pick(self.mode_box, current)

    def _fill_maps(self, form):
        self.map_box.clear()
        self.map_box.addItem("未识别", "")  # 同 `_fill_mode`：data 空串
        current = form.get("map") or ""
        for name in panel_matches.MATCH_MAPS:
            self.map_box.addItem(name, name)
        if current and current not in panel_matches.MATCH_MAPS:
            self.map_box.addItem(current, current)
        _pick(self.map_box, current)

    def _fill_legends(self, form):
        """传奇下拉（网页那边是五个 optgroup：突击 / 游击 / …）。组名那一项 data 是 None，
        `currentData()` 拿到 None 就当成「未识别」。占位那项 data 也是空串（同 `_fill_mode`）。"""
        self.legend_box.clear()
        self.legend_box.addItem("未识别", "")
        legend = form.get("legend") or ""
        known = set()
        for group, names in panel_matches.LEGEND_GROUPS:
            self.legend_box.addItem(f"—— {group} ——", None)
            for name in names:
                known.add(name)
                self.legend_box.addItem(f"    {name}", name)
        if legend and legend not in known:
            self.legend_box.addItem(legend, legend)
        _pick(self.legend_box, legend)

    def form_values(self):
        """表单现在的值（给 `save_edit` 校验）。队友按 `storage` 的 slot 摆。"""
        values = {"player_name": self.player.text().strip()}
        for mate, name, ident in zip(self._mates, self.mate_names, self.mate_ids):
            values[f"mate_name_{mate['slot']}"] = name.text().strip()
            values[f"mate_id_{mate['slot']}"] = ident.text().strip()
        for name, edit in self.fields.items():
            values[name] = edit.text().strip()
        values["mode"] = self.mode_box.currentData() or ""
        values["map"] = self.map_box.currentData() or ""
        values["legend"] = self.legend_box.currentData() or ""
        return values

    # ---- 填 ----

    def set_match(self, view, mates=None, video_id=None, full=True, map_from_rotation=False, share=None):
        """展开这一局。`view` 是 `panel_rows.view()` 的那一份，`mates` 是 `mate_view` 的列表，
        `share` 是 `panel_matches.py:171-173` 那一坨（`{"player": …, "options": [单局战绩]}`）——
        只有不需要确认的局才有（第 123 轮）。"""
        self._id = view["id"]
        self._share = share or None
        self.share_btn.setVisible(bool(share))
        self._view = view
        self._mates = list(mates or [])
        self._video_id = video_id
        self._full = bool(full)
        review = bool(view["needs_review"])
        if view["has_evidence"]:
            self._show_shot()
        else:
            self.evidence.clear()
            self.evidence.setText("没有截图：这一局没进总结页（识别完、确认过就不留截图），"
                                  "或者截图在以前的版本里识别完删掉了，或者存截图时出错了（比如磁盘满了）")
        self.note.setText(view.get("review_note") or "")
        self.note.setVisible(bool(view.get("review_note")))
        self.info.setText(_info_text(view, map_from_rotation))
        self._fill_mates()
        self._fill_form(view)
        self.fav_btn.setText("已收藏" if view.get("favorite") else "收藏这一局")
        self.replay_btn.setVisible(video_id is not None)
        self.save_btn.setText("确认无误" if review else "保存修改")
        self._restyle(self.save_btn, "evoWarn" if review else "evoPrimary")
        self.toggle_btn.setText("收起详情 ▴" if self._full else "详情与修改 ▾")
        self.status.setText("")
        self.card.setProperty("review", review)
        self._restyle(self.card, "evoDetailCard")
        self._show_grid(self._full)
        self.setVisible(True)

    def _restyle(self, widget, name):
        """换 objectName 以后 QSS 才认（保存按钮在「保存修改」和「确认无误」之间换样式）。"""
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _show_shot(self):
        """识别截图（网页那边是 /evidence/<id> 一张图）。文件不在（挪走了、磁盘满）就当没有。"""
        from paths import data_absolute

        row = storage.get_match(self._conn, self._id)
        path = data_absolute(row["evidence_path"]) if row is not None else None
        shot = QPixmap(str(path)) if path else QPixmap()
        if shot.isNull():
            self.evidence.clear()
            self.evidence.setText("截图登记着，但文件打不开（可能挪走了）")
            return
        #: `:187` 那个 `<img alt="第 N 号对局的总结页截图">`
        self.evidence.setAccessibleName(f"第 {self._id} 号对局的总结页截图")
        #: ⚠ 第 201 轮：web `:186` 那个 `<a href=/evidence/<id> target="_blank"
        #: title="点击查看大图">` —— tooltip + 手型光标 + 点开出浏览器（壳里以前
        #: 光贴图，`<a>` 那条路没接）
        self.evidence.setToolTip("点击查看大图")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.evidence.setProperty("_evo_hand_cursor", True)
        self.evidence.setCursor(Qt.CursorShape.PointingHandCursor)
        match_id = self._id

        def _open_shot(_event, _id=match_id):
            import webbrowser  # noqa: PLC0415

            webbrowser.open(f"http://127.0.0.1:{panel_port()}/evidence/{_id}")
            _event.accept()

        self.evidence.mousePressEvent = _open_shot
        width = max(240, (self.width() or 720) // 2)
        self.evidence.setPixmap(shot.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation))

    def _fill_mates(self):
        """队友两行；一个也没有时一行 `.mate-none`（网页那边是 colspan=8 一句）。"""
        while self.mates_box.count():
            item = self.mates_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        #: ⚠ 第 229 轮：有同队才露（网页 `#watch-mates` 那组 hidden 切换）
        for item in self.card.findChildren(QWidget):
            if item.objectName() == "evoDetailMatesGroup":
                item.setVisible(bool(self._mates))
        lines = [MateLine(self.card) for _ in self._mates]
        for line, mate in zip(lines, self._mates):
            line.set_mate(mate)
            line.set_theme(self._theme)
            self.mates_box.addWidget(line)
        if not lines:
            line = MateLine(self.card)
            line.set_text(MATE_NONE_REVIEW if (self._view or {}).get("no_summary") else MATE_NONE)
            line.set_theme(self._theme)
            self.mates_box.addWidget(line)

    def match_id(self):
        return self._id

    def view(self):
        """展开的那一局（`panel_rows.view()` 的那一份）。"""
        return self._view

    def full(self):
        return self._full

    def _show_grid(self, on):
        """「详情与修改」那个开关：收起时只留队友两行（网页那边 detail 是 `detail=1` 才出来）。"""
        for i in range(self.grid.count()):
            widget = self.grid.itemAt(i).widget()
            if widget is not None:
                widget.setVisible(on)
        self.save_btn.setVisible(on)
        self.delete_btn.setVisible(on)

    def _toggle(self):
        self._full = not self._full
        self.toggle_btn.setText("收起详情 ▴" if self._full else "详情与修改 ▾")
        self._show_grid(self._full)

    # ---- 三个动作 ----

    def _save(self):
        """保存修改 / 确认无误（网页那边 POST /matches/<id>/update）。

        ⚠ 第 147 轮（PR #297 评审）：原来只 `update_match(fields)` + `_touch_account`，
        比网页路由少四件事——队友白丢（`__mate_*` 那几个键被列白名单扔掉，改名存不进去）、
        `needs_review` 不清（「确认无误」按完还挂着待确认）、`edited` 不记（匿名统计的
        「识别情况」少一笔）、截图不丢（确认过了还留着）。照 `panel_matches.update()` 补齐。"""
        values = self.form_values()
        fields, errors = save_edit(self._conn, self._id, values, mates=self._mates)
        if errors:
            self.status.setText("；".join(errors))
            return
        row = storage.get_match(self._conn, self._id)
        if row is not None:  # 记下改过哪几项（只记改了哪项，不记原来的值；见 telemetry.py）
            edited = {f for f in (row["edited"] or "").split(",") if f} | {
                k for k in panel_rows.EDITABLE if fields.get(k) != row[k]
            } | {k for k in ("mode", "map", "legend", "player_name") if k in fields and fields.get(k) != row[k]}
            if edited:
                fields["edited"] = ",".join(sorted(edited))
        fields["needs_review"] = 0  # 人工确认过了，不再标记待确认（review_note 保留）
        fields = write_mates(self._conn, self._id, fields)  # `__mate_*` 摘出来写进队友表
        deleted = screenshots.discard(self._conn, row)  # 确认过了，截图不再需要（原则 2）
        if deleted:
            fields["evidence_path"] = None
        storage.update_match(self._conn, self._id, fields)
        _touch_account(self._conn, self._id, values.get("player_name") or "")
        self.status.setText("")  # 上一次报错的那句清了（存成功）
        self.saved.emit()

    def _delete(self):
        """删除这局（网页那边是 POST /matches/<id>/delete + 一个 confirm）。"""
        row = storage.get_match(self._conn, self._id)
        keep_shots = screenshots.keep_all()
        hint = "" if (keep_shots or row is None or not screenshots.recorded(row["evidence_path"])) else "它的截图也会一起删除，"
        answer = QMessageBox.question(
            self, "删除这一局",
            f"确定删除第 {self._id} 号对局吗？{hint}删除后无法恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        #: ⚠ 第 153 轮：`matches.html:263` 那个 form 带 `data-busy="正在删除…"` —— busy 包在
        #: `delete_one` 外面（`deleted.emit()` 之后页面会重画这一行，字换回来不换回来无所谓）
        import qt_clips

        qt_clips.press_busy(self.delete_btn, DELETE_BUSY, lambda: delete_one(self._conn, self._id))
        self.deleted.emit()

    def _share_clicked(self):
        """「分享这局」→ 发信号，`qt_matches` 拿去开 `ShareDialog`。"""
        self.share_requested.emit(str(self._id))

    def _watch(self):
        """看录像（网页那边是一个链接）。"""
        import webbrowser

        if self._video_id:
            webbrowser.open(f"http://127.0.0.1:{panel_port()}/recordings/{self._video_id}")

    def _toggle_favorite(self):
        """收藏这一局（网页那边 POST /matches/<id>/favorite）。有录像时那个「保留录像收藏吗」的弹窗第 11 轮叠。"""
        on = 0 if self.fav_btn.text() == "已收藏" else 1
        toggle_favorite(self._conn, self._id, on)
        self.fav_btn.setText("已收藏" if on else "收藏这一局")
        self.favorite_toggled.emit(on)

    def apply_theme(self):
        for label in (self.evidence_title, self.note, self.info, self.status):
            label.setStyleSheet("")


# ---------- 三个动作的实现（照 panel_matches 那三个路由）----------


def panel_port():
    """面板此刻在哪个端口（「看录像」拼网址用；起不来时 5000）。"""
    try:
        import panel_app

        return panel_app.app.config.get("PORT") or 5000
    except Exception:  # noqa: BLE001
        return 5000


def save_edit(conn, match_id, values, mates=None):
    """照 `panel_matches.update()` 那一套收表单：七个 `EDITABLE` 整数字段（空 = 清掉、越界或不是整数就报错）、
    模式 / 地图 / 传奇从下拉（`legend_was` 那个规则：没动传奇就不写，免得盖掉刚认出的）、本人游戏名和两个队友。
    返回 (要写的列, 报错那几句话)。"""
    fields, errors = {}, []
    row = storage.get_match(conn, match_id)
    if row is None:
        return {}, [f"没有保存：第 {match_id} 号对局已经不在了"]
    for name, label, allowed in (("mode", "模式", panel_matches.MODES), ("map", "地图", panel_matches.MATCH_MAPS),
                                 ("legend", "传奇", panel_matches.LEGEND_NAMES)):
        value = (values.get(name) or "").strip()
        if name == "legend":
            was = (values.get("legend_was") or "").strip()
            if was and value == was:
                continue  # 玩家没动传奇：不写
        if value and value not in allowed and value != row[name]:
            errors.append(f"{label}选项无效")
        else:
            fields[name] = value or None
    for name, (label, low, high) in panel_rows.EDITABLE.items():
        raw = (values.get(name) or "").strip().replace(",", "").replace("−", "-")
        if raw == "":
            fields[name] = None
            continue
        try:
            value = int(raw)
        except ValueError:
            errors.append(f"{label}必须是整数")
            continue
        if not low <= value <= high:
            errors.append(f"{label}应在 {low} 到 {high} 之间")
            continue
        fields[name] = value
    player_name = " ".join((values.get("player_name") or "").split()) or None
    if player_name and len(storage.name_key(player_name)) > 64:
        errors.append("本人游戏名最多 64 个字符")
    else:
        fields["player_name"] = player_name
    for number, mate in enumerate(mates or []):
        slot = mate["slot"]
        name = " ".join((values.get(f"mate_name_{slot}") or "").split()) or None
        ident = (values.get(f"mate_id_{slot}") or "").strip() or None
        if name and len(storage.name_key(name)) > 64:
            errors.append(f"队友 {number + 1} 的游戏名最多 64 个字符")
        # 只认半角 0–9：isdigit() 也认全角数字（中文输入法打的全角），存进去和识别读到的对不上，同一个人会拆成两个
        if ident and not (ident.isascii() and ident.isdigit() and len(ident) <= 32):
            errors.append(f"队友 {number + 1} 的 ID 只能填 0–9 的数字（半角，最多 32 位）")
        if not errors:
            fields[f"__mate_{slot}"] = (name, ident)
    return fields, errors


def write_mates(conn, match_id, fields):
    """把 save_edit 收出来的队友写进库（`fields` 里 `__mate_<slot>` 那几个）。"""
    mates = [fields.pop(key) for key in [k for k in fields if k.startswith("__mate_")]]
    for (name, ident), mate in zip(mates, storage.teammates_of(conn, match_id)):
        updates = {}
        if name and name != mate["name"]:
            updates["name"] = name
        if ident and ident != str(mate["player_id"] or ""):
            updates["player_id"] = ident
        if updates:
            storage.update_teammate(conn, match_id, mate["slot"], updates)
    return fields


def delete_one(conn, match_id):
    """删掉这一局（连同登记过的截图，除非设置里留全部截图）。"""
    row = storage.get_match(conn, match_id)
    if row is None:
        return False
    screenshots.discard(conn, row, removing=True)
    storage.delete_match(conn, match_id)
    return True


def toggle_favorite(conn, match_id, on):
    """收藏 / 取消收藏（有录像时走 `panel_recordings.favorite_for_match`，它自己处理没录像的情况）。

    返回它那个 dict：`{}` 完事、`{"warning": …}` 战绩收藏写了但录像那边没动成、
    `{"kept": 录像 id}` 录像是手动收藏的（保留）、`{"confirm": 录像 id}` 要问「保留录像收藏吗」——
    问到答案之后调 `finish_favorite`。注意 `confirm` 那一次**战绩收藏还没写**（路由那边也是这个顺序）。
    """
    import panel_recordings

    result = panel_recordings.favorite_for_match(match_id, bool(on), None, None, conn=conn)
    if "confirm" not in result:
        storage.update_match(conn, match_id, {"favorite": int(on)})
    return result


def finish_favorite(conn, match_id, on, choice, expected_id):
    """「取消战绩收藏后，保留录像收藏吗」答完之后的第二次调用（网页那边是同一个按钮再 POST 一次，
    body 里多一个 choice）。`expected_id` 是问的时候那个录像 id——锁内再核对一次，
    这中间录像变了就只更新战绩收藏、不动录像。"""
    import panel_recordings

    result = panel_recordings.favorite_for_match(match_id, bool(on), choice, expected_id, conn=conn)
    if "confirm" not in result:
        storage.update_match(conn, match_id, {"favorite": int(on)})
    return result


def _touch_account(conn, match_id, player_name):
    """改了游戏名就把 account_id 对上（照 update 路由那一段：能唯一对上一个账号就挂它，对不上就清空）。

    ⚠ 第 147 轮：名字清空那一路网页是显式 `account_id = None`；壳里原来直接拿 None 去
    `same_name()` → `name_key(None).split()` 当场 AttributeError。"""
    row = storage.get_match(conn, match_id)
    if row is None or player_name == row["player_name"]:
        return
    if not player_name:
        storage.update_match(conn, match_id, {"account_id": None})
        return
    matched = {a["id"] for a in storage.accounts(conn) if any(storage.same_name(n, player_name) for n in a["names"])}
    if row["account_id"] in matched:
        fields = {"account_id": row["account_id"]}
    else:
        fields = {"account_id": matched.pop() if len(matched) == 1 else None}
    storage.update_match(conn, match_id, fields)


__all__ = ["MATE_NONE", "MATE_NONE_REVIEW", "MateLine", "MatchDetail", "delete_one", "finish_favorite",
           "panel_port", "save_edit", "toggle_favorite", "write_mates"]
