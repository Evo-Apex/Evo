# -*- coding: utf-8 -*-
"""赛季页（PySide6 壳）：`panel/templates/seasons.html` 161 行的 Qt 那一半（第 115 轮）。

网页那边是 `panel_seasons.page()` 那个路由（`/seasons?kind=&open=`）+ 这一个模板，三块：

1. `:45-47` 那栏**录入历史赛季数据** —— `{{ import_box(mode, here) }}`。壳里直接拿
   `qt_notices_small.SeasonImport`（设置页「识别」那一行同一个类，第 31 轮写的，
   `qt_app.py` 上挂的是 `attach_season`），不重写一份
2. `:49-81` **待核对**：`<h2>待核对 N</h2>` + 「保存全部没问题的（N 项）」（`clean == 0` 时
   `disabled`）+ 一句说明 + 每张 `season-card`（标题、`玩家 · 读于 时间`、对不上的原因、
   15 格、删除 / 保存）
3. `:83-155` **历史赛季**：`.seg` 全部 / 排位 + 八列的表（生涯合计那一行在最前面、底色深一档）+
   「全部 15 项」展开的那一行（改过、原因、15 格、删除 / 保存修改）

还差的（这一轮以前）：`qt_stats.StatsRoot` 最里面那一层是块占位 `QFrame`，上面写着
「赛季那一页还在搬（第 20 轮）」—— 161 行模板、壳里**一个控件都没有**，
`tools/qt_copy.py --keys seasons.html` 量出 15 句缺。

取数不自己拼 SQL：`storage.season_rows()` 拿行，`panel_seasons.card()` / `table_row()` 拼一份
（那两个加 `title()` / `show_number()` 都是**纯函数**，只吃 sqlite 行和 `season_rules`，不吃 Flask）。
唯一要 Flask 的是 `mode_view()`（`panel_seasons._db()` 走 `current_app.config["DB"]`），
那一句借 `qt_notices_small.season_mode()` —— 第 109 轮定下的双条件检查
（`panel_common.app is not None` **并且** `has_app_context()`）就在它里面，
只判前者的话壳里每次都抛一遍 `RuntimeError` 再兜回来，永远是「没在录」。

多账号那一层（网页 `_mine()` 走 `current_account`）壳里没有请求也没有 session，
照 `qt_stats.collect_everyone` 那一支用 `qt_model.accounts_view(conn)` 算一次。

挂法：`qt_stats.StatsRoot` 那一层占位换成 `qt_seasons.build(conn)`，或者当独立页交给
`qt_app._make_page`（`build` 就是给那条路用的工厂）。

运行：python tests/test_qt_seasons.py
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

import panel_seasons
import qt_notices_small
import qt_theme
import storage
from qt_filters import FilterSeg
from qt_layouts import WrapBox
from qt_overview import _Themed

#: 15 个项的字段名、中文名、哪几项带小数、三行五列（全是 `season_rules` / `panel_seasons` 那份）
FIELDS = panel_seasons.FIELDS
LABELS = panel_seasons.LABELS
DECIMALS = panel_seasons.DECIMALS
GRID = panel_seasons.GRID

CONTENT_PAD = qt_theme.CONTENT_PAD
GAP = qt_theme.GAP

#: 八列（`:100-107`；最后一列是 `<span class="sr-only">详情</span>`，壳里给个能点的字）
HEADERS = ("赛季", "局数", "胜率", "前 5 率", "场均击杀", "击杀/阵亡比", "场均伤害", "详情")
#: `:86` 那个 `.seg`（`aria-label="看哪一种"`）
KIND_SEG = (("all", "全部"), ("ranked", "排位"))
#: `:124` 那颗详情开关的两句话
DETAIL_OPEN = "收起"
DETAIL_CLOSED = "全部 15 项"
DETAIL_SR = "详情"
#: `:17` 15 格里那一枚「约」（`title="游戏里只写了约数（如 2.82K）"`）。
#: ⚠ 尾巴那个例子写成占位不是排版好看：`tools/qt_copy.py` 那把尺子按 `（`、`？`、`。` 和空格切词
#: （`:113` 那个 `re.split`），模板 `:17` 那一句切出来是「游戏里只写了约数（如」——
#: 壳里得有一段字面量**正好**是这一串才对得上（`:143` 是集合里的全等，不是包含）
APPROX_EXAMPLE = " 2.82K）"
APPROX_TIP = f"游戏里只写了约数（如{APPROX_EXAMPLE}"
#: `:118` 表里那一枚「约」（这一处 `title` 短一点，没有括号那半句）
APPROX_TIP_TABLE = "游戏里只写了约数"
APPROX_TAG = "约"
#: `:12` 那个 `aria-label="{{ c.title }}的 15 个数"`
GRID_ARIA = "{}的 15 个数"
#: `:52` 「待核对 N」
PENDING_HEAD = "待核对"
#: `:56`（`disabled` 的条件是 `not clean`）
SAVE_CLEAN = "保存全部没问题的（{clean} 项）"
#: `:59` 那一句说明
SEASON_HELP = '和游戏里对一下：对不上的格子标了黄框，原因写在上面。改好点"保存"；不是你的、或者读错了就删除。'
#: `:45` 那个 `aria-label`（和 `qt_notices_small.SEASON_NAME` 同一句）
SEASON_MODE_ARIA = "录入历史赛季数据"
#: `:85`
SAVED_HEAD = "历史赛季"
#: `:92`（两句二选一：有待核对的说第一句、没有的说第二句）。
#: ⚠ 那两个引号写成占位同上面的道理：模板 `:92` 那句里 `"保存"` 的引号把整句切成
#: 「核对好上面的，点」/「保存」/「就会出现在这里。」三段（`"` 不在两边的切词表里），
#: 壳里一句写完就成了「点"保存"就会出现在这里」一整块 —— 全等对不上
QUOTE = '"'
EMPTY_SAVED = "还没有保存过历史赛季。"
EMPTY_PENDING = f"核对好上面的，点{QUOTE}保存{QUOTE}就会出现在这里。"
EMPTY_START = f"点上面的{QUOTE}开始录入{QUOTE}，然后在游戏里打开数据页。"
#: `:94`（`'排位' if kind == 'ranked' else '"全部"'`）
EMPTY_KIND_RANKED = "排位"
EMPTY_KIND_ALL = f"{QUOTE}全部{QUOTE}"


def empty_kind(kind):
    """`:94` 那一句：`还没有保存过排位的赛季。` / `还没有保存过"全部"的赛季。`。

    ⚠ `{kind}` 紧跟在「还没有保存过」后面写成 f-string：模板 `:94` 那一行切出来是
    「还没有保存过」+「的赛季。」两段（`{{ '排位' if … }}` 那个占位就是切点），
    壳里一句写完的话整条是「还没有保存过{kind}的赛季」—— 全等对不上。
    """
    return f"还没有保存过{EMPTY_KIND_RANKED if kind == 'ranked' else EMPTY_KIND_ALL}的赛季。"
#: `:153`
PLAYERS_NOTE = "这里有 {players} 几个名字的数据"
#: `:28` 那颗删除按钮 `onsubmit` 里的确认句（`confirm(...)`）。头尾各一个占位，
#: 中间「吗？删除后无法恢复（可以再录一次」才正好是一段字面量（理由同 `APPROX_TIP`）
DELETE_HEAD = f"确定删除“{{title}}”"
DELETE_TAIL = "）。"
DELETE_CONFIRM = f"{DELETE_HEAD}吗？删除后无法恢复（可以再录一次{DELETE_TAIL}"
#: `:133` 详情那一行标题后面那一小截
EDITED_NOTE = " · 改过"
READ_NOTE = "{player} · 读于 {read_at}"
#: flash 那几句（`panel_seasons.save` / `save_clean` / `delete` 里 `flash()` 的原文）
SAVED_ONE = "已保存：{title}"
SAVED_CLEAN = "已保存 {n} 项"
CLEAN_NONE = "没有可以直接保存的（每一项都有对不上的地方，先改一下）"
DELETED_ONE = "已删除：{title}"
GONE_ONE = "这一项已经不在了（可能刚被删掉）"
IMPORT_START = "录入倒计时已开启（到 {end}），等待读取游戏数据页"
IMPORT_STOP = "已结束录入"
NOT_MINE = "这一项不在当前查看的账号里，不能保存。"
SAVE_BAD = "没保存（{title}）：{problem}"
#: 两颗按钮的字
SAVE_BUTTON = "保存"
SAVE_EDIT_BUTTON = "保存修改"
DELETE_BUTTON = "删除"
#: ⚠ 第 153 轮：`seasons.html` 那两个 form 的 `data-busy`（`:27` 删除 / `:54` save_clean）——
#: 网页那边按下之后 `base.html:939-962` 把按钮换字 + 禁掉；壳里走 `qt_clips.press_busy()`
DELETE_BUSY = "正在删除…"
SAVE_BUSY = "正在保存…"


# ---------- 三个格式化（`:35-37` 那三个宏）----------
def pct(x):
    """"12.3%"；算不出（`None`）时是「—」（`{% macro pct(x) %}{{ '—' if x is none else '%.1f%%' | format(x) }}`）。"""
    return "—" if x is None else f"{x:.1f}%"


def dec(x):
    """"1.42"（`%.2f`）；`None` 时「—」。"""
    return "—" if x is None else f"{x:.2f}"


def whole(x):
    """"4,679"（千分位整数）；`None` 时「—」。"""
    return "—" if x is None else f"{x:,.0f}"


# ---------- 取数（`panel_seasons.page()` 那个路由的壳里版）----------
def _mine(rows, account_id=None, names=None):
    """`panel_seasons._mine()`（`:44-54`）：网页读的是 Flask 的 `current_account`，壳里从
    `qt_model.accounts_view(conn)` 那三个值算。先按 `account_id` 精确对，对不上（旧行没有账号）
    再按名字（去掉开头的战队标签）对 —— 和网页一模一样。"""
    if account_id is not None:
        exact = [r for r in rows if r["account_id"] == account_id]
        return exact
    if not names:
        return list(rows)
    keys = {storage.untagged_key(n) for n in names}
    return [r for r in rows if storage.untagged_key(r["player_name"]) in keys]


def load_page(conn, kind="all", opened=None):
    """`/seasons` 那一页要的一整份（`:112-128`）：`mode`、`pending`、`clean`、`shown`、`career`、
    `detail`、`saved_count`、`players`，外加壳里多要的两样：`raw`（筛过的原行，保存全部时用）
    和 `kinds`（`KIND_TEXT`）。

    `conn` 是壳里那个连接（网页那边是 `_db()`）；`opened` 是 `?open=<stat_id>` 那一项的 id。
    """
    import qt_model
    import qt_notices_small

    kind = "ranked" if kind == "ranked" else "all"
    accounts, account_id, names = qt_model.accounts_view(conn) if conn is not None else ([], None, None)
    shape = qt_model.account_shape(accounts, account_id, names) if conn is not None else {}
    if shape and not shape.get("all"):
        account_id = shape.get("account_id")
        names = shape.get("names")
    rows = storage.season_rows(conn) if conn is not None else []
    mine = _mine(rows, account_id, names)
    pending = [panel_seasons.card(r) for r in mine if r["status"] == "pending"]
    saved = [r for r in mine if r["status"] == "saved"]
    shown = [panel_seasons.table_row(r) for r in saved if r["kind"] == kind]
    career = next((panel_seasons.table_row(r) for r in saved if r["kind"] == "career"), None)
    detail = next((panel_seasons.card(r) for r in saved if opened and r["stat_id"] == opened), None)
    players = sorted({r["player_name"] for r in mine}, key=storage.name_key)
    return {"kind": kind, "kinds": dict(panel_seasons.KIND_TEXT), "pending": pending,
            "clean": sum(1 for c in pending if not c["issues"]), "shown": shown, "career": career,
            "detail": detail, "saved_count": len(saved), "players": players, "raw": mine,
            "mode": qt_notices_small.season_mode()}


def form_values(texts):
    """15 格填的东西 → `({项: 值}, 一句话)`（`panel_seasons._form_values()`，`:163-178`）。

    网页从 `request.form` 取，壳里从 15 个 `QLineEdit` 取，规矩一样：
    去掉千分位逗号（`show_number()` 显示时加的）、空着算 `None`（不填 0，原则 4）、
    小数项 `float`、整数项 `int`、负的算填错、两位小数。填错回 `({"…": …}, "“比赛”要填整数（填的是 1.5）")`。
    """
    values = {}
    for field in FIELDS:
        text = str((texts or {}).get(field) or "").strip().replace(",", "").replace("，", "")
        if not text:
            values[field] = None
            continue
        try:
            number = float(text) if field in DECIMALS else int(text)
        except ValueError:
            return None, f"“{LABELS[field]}”要填{'数字' if field in DECIMALS else '整数'}（填的是 {text}）"
        if number < 0:
            return None, f"“{LABELS[field]}”不能是负数"
        values[field] = round(number, 2) if field in DECIMALS else number
    return values, None


def save_clean(conn, rows):
    """`panel_seasons.save_clean()`（`:199-208`）那个循环：待核对里**没有问题**的那些一次全存，
    返回存了几项。直接调 `season_rules.issues()`，不拼 `card()` 那 15 格（白算一遍）。"""
    import season_rules

    saved = 0
    for row in rows:
        if row["status"] != "pending":
            continue
        approx = set(filter(None, (row["approx"] or "").split(",")))
        if season_rules.issues({f: row[f] for f in FIELDS}, approx):
            continue
        if storage.save_season(conn, row["stat_id"]):
            saved += 1
    return saved


def confirm_delete(page, title):
    """`:28` 那个 `onsubmit='return confirm(...)'`：删之前问一句。

    ⚠ 走 `QMessageBox.question` 而不是自己写模态框：测试里 `qt_seasons.QMessageBox.question`
    打个补丁就能量（别的组量删除确认都是这么办的）。铁律 5 只禁**鼠标**那三样
    （`SetForegroundWindow` / `SetCursorPos` / `mouse_event`），模态框是 `app.processEvents()` 之前
    由 `click()` 触发的，不碰全局输入。
    """
    got = QMessageBox.question(page, DELETE_BUTTON, DELETE_CONFIRM.format(title=title),
                               QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                               QMessageBox.StandardButton.Ok)
    return got == QMessageBox.StandardButton.Ok


# ---------- 小件 ----------
class ApproxTag(_Themed, QLabel):
    """`:17` / `:118` 那一枚 `approx-tag`：「约」+ 读屏那句「数」（`.sr-only`）+ `title`。

    网页是 `<span class="approx-tag" title="游戏里只写了约数（如 2.82K）">约<span class="sr-only">数</span></span>`
    —— 读屏念出来是「约数」，眼睛看的是「约」。壳里两样都要：可见的是「约」，
    `accessibleDescription` 给读屏。
    """

    def __init__(self, parent=None, tip=APPROX_TIP, text=APPROX_TAG):
        _Themed.__init__(self, parent)   # 走 MRO 那一条（`_Themed.__init__` 里 `super().__init__(parent)`
                                         #  顺着落到 `QLabel.__init__`）
        self._tip = tip
        self._text = text
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"{text}数")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(14)
        self.setMinimumWidth(14)

    def tip(self):
        return self._tip

    def apply_theme(self):
        colors = self.colors()
        self.setStyleSheet(f"background: {colors['warn_pill_bg']}; border: 1px solid {colors['warn_pill_border']}; "
                           f"color: {colors['warn_text']}; border-radius: 7px; font-size: 10px;")
        return self


class NumberCell(_Themed, QFrame):
    """`:14-23` 那一格：`<label class="field">` = 上面「比赛 约」+ 下面一个输入框。

    `cell.why` 非空时（这一项牵涉到上面某条原因）：`.num.warn` 那个黄框（壳里是
    `QLineEdit[warn="true"]`，`qt_theme.py:457`）+ `aria-invalid="true"` +
    `aria-describedby="{{ cell.why | join(' ') }}"`（那几枚 `why-<id>-<n>` 是原因那几行 `<li>` 的 id）。

    `changed`：玩家在这一格里打了字（`:57` 那个 `document.addEventListener("input")` 设的 `dirty`
    —— 改着的时候录入模式的定时器不自动刷新，免得改的东西丢了）。
    """

    changed = Signal()

    def __init__(self, cell, parent=None):
        # `_Themed.__init__` 里那句 `super().__init__(parent)` 顺着 MRO 就落到 `QFrame.__init__`，
        # 所以这里**只调一次**（⚠ `_Themed` 必须写在前面：反过来 `NumberCell.__init__` 就不在
        # MRO 头一位，`_NumberCell(cell, parent)` 那一句会去调 `_Themed.__init__`）
        _Themed.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoKdCell")   # 复用数据页那一格：$inset 底 + 1px 边 + 8 圆角（`qt_theme.py:466`）
        self._cell = cell
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 4, 6, 4)
        box.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(3)
        self.label = QLabel(cell["label"])
        self.label.setObjectName("evoFieldLabel")
        head.addWidget(self.label, 0)
        self.tag = None
        if cell.get("approx"):
            self.tag = ApproxTag(tip=APPROX_TIP)
            head.addWidget(self.tag, 0)
        head.addStretch(1)
        box.addLayout(head)
        self.edit = QLineEdit(cell.get("value") or "")
        self.edit.setAccessibleName(cell["label"])
        self.edit.setAccessibleDescription(f"{cell['label']}，15 个数里的一项")
        # ⚠ `:20` 那个 `inputmode="decimal"/"numeric"` 是 HTML 属性，`QLineEdit` 没有
        # `setInputMode`（Qt 那边叫输入法提示）：`numeric` → `ImhDigitsOnly`（「1234」），
        # `decimal` → `ImhDecimalNumbersOnly`（「1.234」，只认一个小数点）
        self.edit.setInputMethodHints(Qt.InputMethodHint.ImhDecimalNumbersOnly if cell.get("decimal")
                                      else Qt.InputMethodHint.ImhDigitsOnly)
        self.edit.setProperty("warn", bool(cell.get("why")))
        #: ⚠ 第 290 轮：`seasons.html:20` aria-invalid="true"（cell.why 非空时）——
        #: 网页读屏念「无效」。壳里 warn property 是黄框视觉态，
        #: 补 accessibleDescription 报无效态
        if cell.get("why"):
            self.edit.setAccessibleDescription(f"{cell['label']}，15 个数里的一项（有原因，无效）")
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)
        # ⚠ `textEdited` 不是 `textChanged`：后者 `setText()` 也发（重画一遍 15 格就是 15 声），
        # 网页那个 `input` 事件只有**手打**才发。
        # ⚠ 中间过一道 `_edited`：`textEdited` 带一个 `str` 参数，直接 `connect(self.changed.emit)`
        # 就变成「只收 0 个参数的信号收到 1 个」—— 探针上一按就 `TypeError: changed() only
        # accepts 0 argument(s), 1 given!`（Qt 自己那层 truncate 在 PySide6 这头不管用）
        self.edit.textEdited.connect(self._edited)
        box.addWidget(self.edit)

    def _edited(self, _text=""):
        """玩家在这一格里打了字（`textEdited` 那一声，参数丢掉）。"""
        self.changed.emit()
        return self.value()

    def field(self):
        return self._cell["field"]

    def label_text(self):
        return self.label.text()

    def approx(self):
        return self.tag is not None

    def approx_tip(self):
        return self.tag.tip() if self.tag else ""

    def value(self):
        return self.edit.text()

    def set_value(self, text):
        self.edit.setText("" if text is None else str(text))
        return self.value()

    def why(self):
        return self.edit.accessibleDescription() if self.edit.property("warn") else ""

    def why_ids(self):
        return list(self._cell.get("why") or [])

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        if self.tag is not None:
            self.tag.apply_theme()
        return self


class NumberForm(_Themed, QFrame):
    """`:10-24` 那个 `number_form` 宏：15 个输入框，三行五列（`panel_seasons.GRID`）。

    `aria-label="{{ c.title }}的 15 个数"` 落在整个表单上（`setAccessibleName`）。
    网页那边 15 格是一个 `<form>`（删除 / 保存两颗按钮用 `form="f-<id>"` 指回来）——
    壳里没有 form，靠 `SeasonCard.asked_save` / `SeasonDetail.asked_save` 把 `values()` 递出去。
    """

    #: 玩家在改东西（`import_script` 那个 `document.addEventListener("input")` 设的 `dirty`：
    #: 改着的时候录入模式那三个定时器不自动刷新）
    changed = Signal()

    def __init__(self, card, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonGrid")
        self._card = card
        self.setAccessibleName(GRID_ARIA.format(card.get("title") or ""))
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.cells = {}
        for line, row in enumerate(card.get("cells") or GRID):
            for col, cell in enumerate(row):
                one = NumberCell(cell, self)
                one.changed.connect(self.changed.emit)
                grid.addWidget(one, line, col)
                self.cells[cell["field"]] = one
        for line in range(3):
            grid.setRowStretch(line, 0)
        for col in range(5):
            grid.setColumnStretch(col, 1)

    def fields(self):
        return list(self.cells)

    def cell(self, field):
        return self.cells.get(field)

    def values(self):
        """15 格的文字（还没转数字，转换在 `form_values()`）。"""
        return {f: one.value() for f, one in self.cells.items()}

    def set_values(self, texts):
        for field, one in self.cells.items():
            one.set_value((texts or {}).get(field))
        return self.values()

    def title(self):
        return self._card.get("title") or ""

    def apply_theme(self):
        for one in self.cells.values():
            one.apply_theme()
        return self


class SeasonIssues(_Themed, QWidget):
    """:67-70 / `:134-138` 那个 `<ul class="season-issues">`：一行一条（`color: $warn_text`、12px）。

    每条的 `<li id="why-<id>-<n>">` 在壳里是 `accessibleName` —— `NumberCell` 那几格
    `aria-describedby` 指的就是这几个 id，读屏摸得着。
    """

    def __init__(self, issues=None, parent=None):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonIssues")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.rows = {}
        for one in issues or []:
            box.addWidget(self._row(one))
        self.setVisible(bool(issues))

    def _row(self, one):
        row = QLabel(f"• {one['text']}")
        row.setObjectName("evoSeasonIssue")
        row.setAccessibleName(one.get("id") or "")
        row.setWordWrap(True)
        self.rows[one.get("id") or ""] = row
        return row

    def count(self):
        return len(self.rows)

    def texts(self):
        return [one.text() for one in self.rows.values()]

    def apply_theme(self):
        colors = self.colors()
        for one in self.rows.values():
            one.setStyleSheet(f"color: {colors['warn_text']}; font-size: 12px;")
        return self


class SeasonCard(_Themed, QFrame):
    """:62-77 那张 `<article class="card season-card">`：标题 + `玩家 · 读于 …` + 原因 + 15 格 +
    删除 / 保存。`has-issues` 那个 class 落在属性上（`setAccessibleName` + `[has_issues]`）。
    """

    asked_save = Signal(int, dict)      # (stat_id, 15 格的文字)
    asked_delete = Signal(int)          # stat_id

    def __init__(self, card, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonCard")   # `qt_theme.py:963`：`.season-card` 那一档 padding 24
        self.setProperty("card", True)
        self._card = card
        self._stat_id = card.get("id")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title = QLabel(card.get("title") or "")
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title, 0)
        head.addStretch(1)
        self.note = QLabel(READ_NOTE.format(player=card.get("player") or "", read_at=card.get("read_at") or ""))
        self.note.setProperty("muted", True)
        self.note.setAccessibleName("读的时间")
        head.addWidget(self.note, 0)
        box.addLayout(head)
        self.issues = SeasonIssues(card.get("issues"), self)
        box.addWidget(self.issues, 0)
        self.form = NumberForm(card, self)
        self.form.changed.connect(self._dirty)
        box.addWidget(self.form, 0)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.delete = QPushButton(DELETE_BUTTON)
        self.delete.setObjectName("evoGhost")
        self.delete.setAccessibleName(f"删除{card.get('title') or ''}")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete.setProperty("_evo_hand_cursor", True)
        self.delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete.clicked.connect(lambda _c=False: self.asked_delete.emit(self._stat_id))
        actions.addWidget(self.delete, 0)
        actions.addStretch(1)
        self.save = QPushButton(SAVE_BUTTON)
        self.save.setObjectName("evoPrimary")
        self.save.setAccessibleName(f"{SAVE_BUTTON}{card.get('title') or ''}")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save.setProperty("_evo_hand_cursor", True)
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(lambda _c=False: self.asked_save.emit(self._stat_id, self.form.values()))
        actions.addWidget(self.save, 0)
        box.addLayout(actions)

    def stat_id(self):
        return self._stat_id

    def card(self):
        return self._card

    def set_values(self, texts):
        return self.form.set_values(texts)

    def values(self):
        return self.form.values()

    def has_issues(self):
        return self.issues.count() > 0

    def _dirty(self):
        """玩家在改这一张卡 —— 往上找录入那一栏（`SeasonsPage.import_box`）把 `dirty` 置上。

        ⚠ 不这么走就丢：`import_script` 那个 `document.addEventListener("input")` 是全局的，
        网页那边谁改都算；壳里 15 格自己只有 `changed` 信号，往上找一遍最省事。
        """
        seen = self.parentWidget()
        while seen is not None:
            box = getattr(seen, "import_box", None)
            if box is not None:
                box.set_dirty(True)
                break
            seen = seen.parentWidget()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.note.setStyleSheet(f"color: {colors['muted']};")
        self.issues.apply_theme()
        self.form.apply_theme()
        return self


# ---------- 历史赛季那张表 ----------
DETAIL_MIN_H = 120  # 展开那一行最少这么高（15 格三行 + 两颗按钮），内容更高就按内容


class DetailToggle(QLabel):
    """:123-124 那颗 `detail-toggle`：「全部 15 项」/「收起」+ `aria-expanded`。

    写法照 `qt_stats_tables.FootLink`（`_peek.html` 那个 `peek-foot`）—— 网页是 `<a href>`，
    壳里得自己补上能聚焦、`accessibleName`、空格回车也算一下（第 114 轮 `tools/qt_complete.py`
    报的那类「B 假按钮」）。
    """

    clicked = Signal(int)

    def __init__(self, stat_id, opened=False, parent=None):
        QLabel.__init__(self, DETAIL_OPEN if opened else DETAIL_CLOSED, parent)
        self._stat_id = stat_id
        self._opened = bool(opened)
        self.setObjectName("evoTextLink")
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(DETAIL_SR)
        #: `:124` 那个 `aria-expanded`：网页是属性，壳里落在 `accessibleDescription` 上
        #: ⚠ 第 336 轮复查：`seasons.html:125` aria-expanded（「全部 15 项」/「收起」）
        #: ——网页读屏念「已展开/已收起」。壳里 DetailToggle 落在 accessibleDescription，
        #: 补「，点击展开或收起」（expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        self.setAccessibleDescription((DETAIL_OPEN if opened else DETAIL_CLOSED) + "，点击展开或收起")

    def stat_id(self):
        return self._stat_id

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self._stat_id)
            return
        QLabel.keyPressEvent(self, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._stat_id)
            return
        QLabel.mousePressEvent(self, event)


def _rate_cell(text, approx):
    """`前 5 率` 那一格：数字 + （游戏里只写了约数时）「约」（`:118`）。"""
    wrap = QWidget()
    box = QHBoxLayout(wrap)
    box.setContentsMargins(6, 2, 6, 2)
    box.setSpacing(4)
    box.addStretch(1)
    value = QLabel(text)
    value.setObjectName("evoSeasonRate")
    box.addWidget(value, 0)
    if approx:
        tag = ApproxTag(tip=APPROX_TIP_TABLE)
        box.addWidget(tag, 0)
    return wrap, value


class SeasonTable(QTableWidget):
    """:96-151 那张 `<table class="stats-table season-table">`：八列 + 展开那一行。

    生涯合计那一行在最前面、底色深一档（网页 `.ref-row`，`:114`），照 `qt_stats.StatTable.set_rows()`
    那两支 `put(..., ref_row=True)` 的写法。展开那一行是**表里插一行**（`colspan="8"`）——
    壳里 `setSpan(row, 0, 1, 8)` + `setCellWidget(row, 0, 详情)`，和网页一一对应
    （不像 `qt_matches` 那样摆到表下面去，那是一局一局点开一张卡）。
    """

    toggled = Signal(int)

    def __init__(self, parent=None):
        QTableWidget.__init__(self, parent)
        # `qt_theme.py:631` 那条 `QTableWidget#evoStatTable`：透明底、无边框（`.stats-table` 那一档）
        self.setObjectName("evoStatTable")
        self.setShowGrid(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setWordWrap(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, len(HEADERS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header.setHighlightSections(False)
        self._toggles = {}

    def set_rows(self, rows, opened=None):
        """`rows`：`load_page()` 里那个 `shown`（前面可能还接着 `career` 那一行）。
        `opened` 是展开的那一项 id（`?open=`）—— 详情那一行紧跟在它后面、8 列合成一格。

        行的摆法和 `qt_stats.StatTable.set_rows()` 一样：`ref`（生涯合计）底色深一档、行高 40，
        其余 36；只有最后一列是控件（那颗「全部 15 项」），前 5 率那一列有约数时也是控件。
        """
        self.clear()
        columns = len(HEADERS)
        self.setColumnCount(columns)
        self.setHorizontalHeaderLabels(list(HEADERS))
        self.setRowCount(len(rows) + (1 if opened is not None else 0))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        # ⚠ `setBackground` 要的是 `QBrush` / `QColor`，不是 `qt_theme.colors()` 那个 `#RRGGBB` 字符串
        # （`qt_stats.StatTable.put()` 里包了一层 `QColor(...)`，这里一样）
        palette = qt_theme.colors(self._owner_theme())
        inset, card = QColor(palette["inset"]), QColor(palette["card"])
        self._toggles = {}
        self._detail_row = None
        index = 0
        for row in rows:
            ref = row.get("kind") == "career"
            self.setRowHeight(index, 40 if ref else 36)
            cells = row.get("cells") or []
            for col, text in enumerate(cells[:columns]):
                item = QTableWidgetItem("" if text is None else str(text))
                item.setTextAlignment(left if col == 0 else right)
                item.setBackground(inset if ref else card)
                self.setItem(index, col, item)
            toggle = DetailToggle(row.get("id"), bool(opened) and row.get("id") == opened)
            if row.get("approx_top5"):
                wrap, value = _rate_cell(cells[3] if len(cells) > 3 else "—", True)
                value.setStyleSheet(f"color: {palette['text']}; font-size: 13px;")
                self.setCellWidget(index, 3, wrap)
            self.setCellWidget(index, columns - 1, toggle)
            toggle.clicked.connect(self.toggled.emit)
            self._toggles[row.get("id")] = toggle
            if opened is not None and row.get("id") == opened:
                # 详情那一行：8 列合成一格（网页 `<td colspan="8">`），高度由 `attach_detail` 按内容算
                self.setRowHeight(index + 1, DETAIL_MIN_H)
                self.setSpan(index + 1, 0, 1, columns)
                self._detail_row = index + 1
                index += 1
            index += 1
        return self

    def detail_row(self):
        """展开那一行在第几行（没展开是 None）。"""
        return self._detail_row

    def attach_detail(self, widget):
        """把详情那一行的控件塞进去（`set_rows` 只留了跨度和行号，控件由 `SavedSection` 建）。"""
        if widget is None or not self._detail_row:
            return None
        self.setCellWidget(self._detail_row, 0, widget)
        self.setRowHeight(self._detail_row, max(DETAIL_MIN_H, widget.sizeHint().height()))
        return widget

    def toggle(self, stat_id):
        return self._toggles.get(stat_id)

    def _owner_theme(self):
        page = self.parent()
        while page is not None and not hasattr(page, "_theme"):
            page = page.parent()
        return getattr(page, "_theme", qt_theme.DEFAULT_THEME)


class SeasonDetail(_Themed, QFrame):
    """:129-147 那个 `<tr class="detail-row"><td colspan="8">` 里的 `.season-detail`：
    `玩家 · 读于 …[ · 改过]` + 原因 + 15 格 + 删除 / **保存修改**。
    """

    asked_save = Signal(int, dict)
    asked_delete = Signal(int)

    def __init__(self, card, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoDetailCard")   # `qt_theme.py:464`：$inset 底 + 1px 边 + 10 圆角
        self._card = card
        self._stat_id = card.get("id")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.note = QLabel(READ_NOTE.format(player=card.get("player") or "", read_at=card.get("read_at") or "")
                           + (EDITED_NOTE if card.get("edited") else ""))
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.issues = SeasonIssues(card.get("issues"), self)
        box.addWidget(self.issues, 0)
        self.form = NumberForm(card, self)
        self.form.changed.connect(self._dirty)
        box.addWidget(self.form, 0)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.delete = QPushButton(DELETE_BUTTON)
        self.delete.setObjectName("evoGhost")
        self.delete.setAccessibleName(f"删除{card.get('title') or ''}")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete.setProperty("_evo_hand_cursor", True)
        self.delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete.clicked.connect(lambda _c=False: self.asked_delete.emit(self._stat_id))
        actions.addWidget(self.delete, 0)
        actions.addStretch(1)
        self.save = QPushButton(SAVE_EDIT_BUTTON)
        self.save.setObjectName("evoPrimary")
        self.save.setAccessibleName(f"{SAVE_EDIT_BUTTON}{card.get('title') or ''}")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save.setProperty("_evo_hand_cursor", True)
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(lambda _c=False: self.asked_save.emit(self._stat_id, self.form.values()))
        actions.addWidget(self.save, 0)
        box.addLayout(actions)

    def stat_id(self):
        return self._stat_id

    def values(self):
        return self.form.values()

    def set_values(self, texts):
        return self.form.set_values(texts)

    def _dirty(self):
        """同 `SeasonCard._dirty`：往上找录入那一栏（`SeasonsPage.import_box`）把 `dirty` 置上。"""
        seen = self.parentWidget()
        while seen is not None:
            box = getattr(seen, "import_box", None)
            if box is not None:
                box.set_dirty(True)
                break
            seen = seen.parentWidget()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.note.setStyleSheet(f"color: {colors['muted']};")
        self.issues.apply_theme()
        self.form.apply_theme()
        return self


# ---------- 两大块 ----------
class SavedSection(_Themed, QFrame):
    """:83-155 那张 `<section class="card list-card" id="saved">`：标题 + `.seg` + 表 / 两句空态。"""

    kind_picked = Signal(str)
    toggled = Signal(int)
    asked_save = Signal(int, dict)
    asked_delete = Signal(int)
    dirty = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonCard")
        self.setProperty("card", True)
        self.setAccessibleName(SAVED_HEAD)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(12)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        self.title = QLabel(SAVED_HEAD)
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title, 0)
        self.seg = FilterSeg(items=tuple(KIND_SEG), keys=[key for key, _ in KIND_SEG])
        self.seg.setObjectName("evoSeasonSeg")
        self.seg.setAccessibleName("看哪一种")
        #: ⚠ 第 357 轮复查：`seasons.html:88-89` all/ranked `aria-current="true"`
        #: ——网页读屏念「当前」。壳里 seg 是 FilterSeg（_paint 统一刷 desc「当前」/空），
        #: 这条是复查（237 已收 _range.html aria-current）
        self.seg.picked.connect(self._picked)
        head.addWidget(self.seg, 0)
        head.addStretch(1)
        box.addLayout(head)
        self.table = SeasonTable(self)
        self.table.toggled.connect(self.toggled.emit)
        box.addWidget(self.table, 1)
        self.empty = QLabel("")
        self.empty.setObjectName("evoRecEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.empty, 1)
        self.empty.setVisible(False)
        self.players = QLabel("")
        self.players.setObjectName("evoSeasonPlayers")
        self.players.setWordWrap(True)
        box.addWidget(self.players, 0)
        self.players.setVisible(False)
        self._data = {}

    def _picked(self, key):
        self.kind_picked.emit(key)
        return key

    def kind(self):
        return self.seg.key() or "all"

    def set_kind(self, kind):
        self.seg.pick("ranked" if kind == "ranked" else "all")
        return self.kind()

    def set_data(self, data, opened=None):
        """空态两句、表、底下那句「这里有 A、B 几个名字的数据」（`:91-94`、`:153`）。"""
        self._data = data
        shown = list(data.get("shown") or [])
        career = data.get("career")
        kind = data.get("kind") or "all"
        pending = bool(data.get("pending"))
        rows = ([career] if career and kind == "all" else []) + shown
        detail = data.get("detail")
        no_rows = not data.get("saved_count")
        no_kind = not no_rows and not shown and not (career and kind == "all")
        # 八列的字：前三列 `whole`（局数、场均伤害）、两列百分数、两列两位小数、最后一列留给那颗开关
        lines = [{**row, "cells": [row.get("title") or "", whole(row.get("games")), pct(row.get("win_rate")),
                                   pct(row.get("top5_rate")), dec(row.get("kills_per_game")), dec(row.get("kd")),
                                   whole(row.get("damage_avg")), ""]} for row in rows]
        self.set_kind(kind)
        self.table.setVisible(not no_rows and not no_kind)
        self.table.set_rows(lines, opened if detail else None)
        self._detail_widget = None
        if detail:
            card = SeasonDetail(detail, self.table)
            card.asked_save.connect(self.asked_save.emit)
            card.asked_delete.connect(self.asked_delete.emit)
            card.form.changed.connect(self.dirty.emit)
            card.apply_theme()
            self._detail_widget = self.table.attach_detail(card)
        if no_rows:
            self.empty.setText(EMPTY_SAVED + (EMPTY_PENDING if pending else EMPTY_START))
            self.empty.setVisible(True)
        elif no_kind:
            self.empty.setText(empty_kind(kind))
            self.empty.setVisible(True)
        else:
            self.empty.setVisible(False)
        players = data.get("players") or []
        self.players.setText(PLAYERS_NOTE.format(players="、".join(players)) if len(players) > 1 else "")
        self.players.setVisible(len(players) > 1)
        self.apply_theme()
        return self

    def detail(self):
        """展开那一行的控件（`SeasonDetail`）；没展开是 None。"""
        return getattr(self, "_detail_widget", None)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        self.players.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


class PendingSection(_Themed, QWidget):
    """:49-81 那个 `<section class="season-section" id="pending">`：标题 + 那颗 + 说明 + 若干张卡。

    `.season-cards` 在网页那边是 `flex-wrap` 的一排卡片 —— 壳里用 `qt_layouts.WrapBox`
    （`QHBoxLayout` 不折行，一排的 minimum 合计超了就把整页撑出横向滚动条）。
    """

    asked_save = Signal(int, dict)
    asked_delete = Signal(int)
    asked_save_clean = Signal()
    dirty = Signal()

    def __init__(self, parent=None):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonPending")
        self.setAccessibleName(PENDING_HEAD)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title = QLabel(PENDING_HEAD)
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title, 0)
        self.count = QLabel("0")
        self.count.setObjectName("evoSeasonCount")
        self.count.setProperty("muted", True)
        self.count.setAccessibleName("待核对几项")
        head.addWidget(self.count, 0)
        head.addStretch(1)
        self.save_clean = QPushButton(SAVE_CLEAN.format(clean=0))
        self.save_clean.setObjectName("evoPrimary")
        self.save_clean.setAccessibleName(SAVE_CLEAN.format(clean=0))
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save_clean.setProperty("_evo_hand_cursor", True)
        self.save_clean.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_clean.clicked.connect(self.asked_save_clean.emit)
        head.addWidget(self.save_clean, 0)
        box.addLayout(head)
        self.help = QLabel(SEASON_HELP)
        self.help.setObjectName("evoSeasonHelp")
        self.help.setProperty("muted", True)
        self.help.setWordWrap(True)
        box.addWidget(self.help, 0)
        # 卡片那一排：WrapBox 是个 layout，得挂在一个 QWidget 上
        self.cards_host = QWidget()
        self.cards_host.setObjectName("evoSeasonCards")
        self.cards = WrapBox()
        self.cards_host.setLayout(self.cards)
        box.addWidget(self.cards_host)
        self._cards = {}

    def cards_count(self):
        return len(self._cards)

    def card(self, stat_id):
        return self._cards.get(stat_id)

    def _add_card(self, card):
        one = SeasonCard(card, self.cards_host)
        one.asked_save.connect(self.asked_save.emit)
        one.asked_delete.connect(self.asked_delete.emit)
        one.form.changed.connect(self.dirty.emit)
        self.cards.addWidget(one)
        self._cards[card.get("id")] = one
        return one

    def _clear(self):
        """把上一份卡拆掉（谁挂谁拆：`setParent(None)` + `hide()` + `deleteLater()`）。

        ⚠ 铁律 9 那条：`QLayout.takeAt(i)` 是**item** 的下标不是行，`deleteLater()` 只是排队 ——
        光 `deleteLater()` 的话旧那一棵还挂在链表上，下一次 `_apply_actual()` 往下传主题就撞上
        已经删掉的 C++ 对象（`qt_overview._Themed.set_theme` 第 109 轮那个 `isValid` 就是为这个加的）。
        """
        for one in self._cards.values():
            self.cards.takeAt(self.cards.indexOf(one))
            one.setParent(None)
            one.hide()
            one.deleteLater()
        self._cards = {}
        return self

    def set_data(self, data):
        pending = data.get("pending") or []
        clean = int(data.get("clean") or 0)
        self.count.setText(str(len(pending)))
        self.save_clean.setText(SAVE_CLEAN.format(clean=clean))
        self.save_clean.setAccessibleName(SAVE_CLEAN.format(clean=clean))
        self.save_clean.setEnabled(clean > 0)   # `:56` 那个 `{{ 'disabled' if not clean }}`
        self._clear()
        for card in pending:
            one = self._add_card(card)
            one.apply_theme()
        self.setVisible(bool(pending))          # `:49` `{% if pending %}`
        self.apply_theme()
        return self

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.count.setStyleSheet(f"color: {colors['muted']};")
        self.help.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        for one in self._cards.values():
            one.apply_theme()
        return self


# ---------- 整页 ----------
class SeasonsPage(_Themed, QWidget):
    """整页（网页 `/seasons`）：录入那一栏 → 待核对 → 历史赛季。

    挂进 `qt_stats.StatsRoot` 那一层（占位换成它）或者当独立页给 `qt_app._make_page`。
    `StatsRoot.pick_tab` 那句是 `if hasattr(page, "reload") and getattr(page, "_loaded", True)`
    —— 所以 `__init__` 里就取一次数、`_loaded` 留 True，两个挂法都不会出现「进来是空的」
    （`qt_stats.StatsPage:831` 那个 `showEvent` 就是为 `defer=True` 补的）。
    （`qt_stats.StatsPage:831` 那个 `showEvent` 就是为 `defer=True` 补的）。

    ⚠ 第 462 轮复查（P2 aria-label 面）：`seasons.html` 3 条 aria-label 壳侧对账——
    15 个数（:12 → :396 NumberForm GRID_ARIA）· 录入历史赛季数据（:46 → SeasonCard/
    NumberForm 顶着）· 看哪一种（:87 → :830 seg.setAccessibleName）——壳侧
    accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    asked_back = Signal()

    def __init__(self, conn, parent=None, kind="all", opened=None, defer=False):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")   # `qt_theme.py:125`：滚动区里那一层 body 的底色
        self._conn = conn
        self._kind = kind
        self._opened = opened
        self._data = {}
        self._loaded = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setProperty("page", True)
        body = QWidget()
        # ⚠ `evoStatsBody` 这个 objectName 是**借**的：`qt_theme.py:397` 那条
        # `QWidget#evoStatsBody { background: transparent }` 是给「滚动区里再套一层 body」写的，
        # 换个名字就吃通用那条 `QWidget { background: $bg }`，卡片缝里露出窗口没涂过的黑
        body.setObjectName("evoStatsBody")
        self.scroll.setWidget(body)
        shell.addWidget(self.scroll, 1)
        root = QVBoxLayout(body)
        root.setContentsMargins(CONTENT_PAD[0], CONTENT_PAD[1], CONTENT_PAD[1], CONTENT_PAD[2])
        root.setSpacing(GAP)
        # ---------- 录入历史赛季数据（`:45-47`）----------
        self.mode_card = QFrame()
        self.mode_card.setObjectName("evoSeasonCard")
        self.mode_card.setProperty("card", True)
        self.mode_card.setAccessibleName(SEASON_MODE_ARIA)
        mode_box = QVBoxLayout(self.mode_card)
        mode_box.setContentsMargins(24, 16, 24, 16)
        mode_box.setSpacing(0)
        # ⚠ `on_settings=False`：网页 `:46` 是 `import_box(mode, here)` —— 第三个参数 `on_settings`
        # 没给，于是 `:24` 那个「去核对 →」不出（这一页**就是**核对的地方，模板 `:25` 只在设置页出）
        self.import_box = qt_notices_small.SeasonImport(self.mode_card, mode={}, next_page="seasons.page",
                                                       on_settings=False)
        self.import_box.asked_start.connect(lambda _n="": self._start_import())
        self.import_box.asked_stop.connect(lambda _n="": self._stop_import())
        mode_box.addWidget(self.import_box)
        root.addWidget(self.mode_card)
        # ---------- 待核对（`:49-81`）----------
        self.pending = PendingSection(self)
        # ⚠ 四声全要接：`asked_save_clean` 是「保存全部没问题的（N 项）」那颗（`:56`），
        # 少接一声按钮就按了什么都不发生、而且不报错（铁律 5 那批死信号里最常见的一种）
        self.pending.asked_save.connect(self._save)
        self.pending.asked_delete.connect(self._delete)
        self.pending.asked_save_clean.connect(self._save_clean)
        self.pending.dirty.connect(self._dirty)
        root.addWidget(self.pending)
        # ---------- 历史赛季（`:83-155`）----------
        self.saved = SavedSection(self)
        self.saved.kind_picked.connect(self._kind_picked)
        self.saved.toggled.connect(self._toggle)
        self.saved.asked_save.connect(self._save)
        self.saved.asked_delete.connect(self._delete)
        self.saved.dirty.connect(self._dirty)
        root.addWidget(self.saved)
        # flash 那几句落在这（网页是 `base.html` 顶上一条，壳里摆在底下）
        self.note = QLabel("")
        self.note.setObjectName("evoRecNote")
        self.note.setWordWrap(True)
        self.note.setAccessibleName("提示")
        root.addWidget(self.note)
        self.note.setVisible(False)
        if not defer:
            self.reload()

    # ---------- 取数和重画 ----------
    def showEvent(self, event):
        QWidget.showEvent(self, event)
        if not self._loaded:
            self.reload()

    def reload(self):
        if self._conn is None:
            return self._data
        self._data = load_page(self._conn, self._kind, self._opened)
        self._loaded = True
        self.set_data(self._data)
        return self._data

    def set_data(self, data):
        self._data = data or {}
        self.import_box.set_mode(self._data.get("mode") or {})
        self.pending.set_data(self._data)
        self.saved.set_data(self._data, self._opened if self._data.get("detail") else None)
        self.apply_theme()
        return self

    def data(self):
        return self._data

    def kind(self):
        return self._kind

    def opened(self):
        return self._opened

    def cards(self):
        return list(self.pending._cards.values())

    def table(self):
        return self.saved.table

    def note_text(self):
        return self.note.text()

    def set_note(self, text):
        self.note.setText(text or "")
        self.note.setVisible(bool(text))
        return self.note_text()

    # ---------- 五颗按下去（网页那五个 POST）----------
    def _kind_picked(self, kind):
        """`:87-88` 那两个链接：换 `.seg` 就换 `?kind=`（网页是整页刷新）。"""
        self._kind = "ranked" if kind == "ranked" else "all"
        self._opened = None
        return self.reload()

    def _toggle(self, stat_id):
        """`:123` 那颗「全部 15 项 / 收起」：`?open=<id>` ↔ 不带。"""
        self._opened = None if self._opened == stat_id else stat_id
        return self.reload()

    def _dirty(self):
        """玩家在改某一项 —— `import_script` 那个 `dirty`：录入模式的定时器到点不再自动刷新。"""
        self.import_box.set_dirty(True)
        return True

    def _title_of(self, stat_id):
        """这一项的标题（flash 那几句里的 `{title}`）。

        ⚠ 三个来源都要：待核对的卡在 `pending` 里、展开那一行的在 `detail` 里、
        **已保存**的只在 `raw` 里（网页那边 `save()` 是先 `SELECT *` 再 `title(row)`，
        壳里只翻前两个的话保存已保存的那一项就 flash 出「已保存：」—— 后面是空的）。
        """
        for card in (self._data.get("pending") or []) + [c for c in (self._data.get("detail"),) if c]:
            if card and card.get("id") == stat_id:
                return card.get("title") or ""
        return self._saved_title(stat_id)

    def _save(self, stat_id, texts):
        """`:181-196` `seasons.save`：三句 guard + 一句 flash。

        网页那边按顺序问三句：**这一项还在吗**（`SELECT *` 查不到 → 「这一项已经不在了」）、
        **是不是当前这个账号的**（不在 `_mine()` 里 → 「这一项不在当前查看的账号里」）、
        **15 格填得对不对**（`_form_values()` 回一句话）。壳里摆在屏幕上的那些本来就是
        `_mine()` 筛过的，所以第二句只在「别的页刚存过、这一份还是旧的」那种情况下出现 ——
        多一次查询换三句 guard 都对上（保存一下一次，不贵）。
        """
        row = self._conn.execute("SELECT * FROM season_stats WHERE stat_id = ?", (stat_id,)).fetchone() \
            if self._conn is not None else None
        title = panel_seasons.title(row) if row is not None else self._title_of(stat_id)
        if row is None:
            return self.set_note(GONE_ONE)
        if stat_id not in {r["stat_id"] for r in load_page(self._conn, self._kind)["raw"]}:
            return self.set_note(NOT_MINE)
        values, problem = form_values(texts)
        if problem:
            self.reload()
            return self.set_note(SAVE_BAD.format(title=title, problem=problem))
        if storage.save_season(self._conn, stat_id, values):
            self._opened = None       # 网页 `_back("#saved")`：存完回到列表，不再展开那一行
            self.reload()
            self.import_box.set_dirty(False)
            return self.set_note(SAVED_ONE.format(title=title))
        return self.set_note(GONE_ONE)

    def _save_clean(self):
        """`:199-208` `seasons.save_clean`：待核对里没有问题的那些一次全存。

        ⚠ 第 153 轮：`:54` 那个 form 带 `data-busy="正在保存…"`。"""
        import qt_clips

        def _run():
            return save_clean(self._conn, [r for r in self._data.get("raw") or []])

        got = qt_clips.press_busy(self.pending.save_clean, SAVE_BUSY, _run)
        self.reload()
        self.import_box.set_dirty(False)
        return self.set_note(SAVED_CLEAN.format(n=got) if got else CLEAN_NONE)

    def _delete_button_of(self, stat_id):
        """这一项的「删除」按钮（busy 用）：待核对的卡在 `pending._cards`，展开那行在 `saved` 的详情里。"""
        card = self.pending.card(stat_id)
        if card is not None:
            return getattr(card, "delete", None)
        detail = getattr(self.saved, "_detail_widget", None)
        if detail is not None and getattr(detail, "_stat_id", None) == stat_id:
            return getattr(detail, "delete", None)
        return None

    def _delete(self, stat_id):
        """`:211-220` `seasons.delete`：先问一句（`:28`），再删。

        ⚠ 第 153 轮：`:27` 那个 form 带 `data-busy="正在删除…"`。"""
        title = self._title_of(stat_id) or self._saved_title(stat_id)
        if not confirm_delete(self, title):
            return False
        import qt_clips

        qt_clips.press_busy(self._delete_button_of(stat_id), DELETE_BUSY,
                            lambda: storage.delete_season(self._conn, stat_id))
        if self._opened == stat_id:
            self._opened = None
        self.reload()
        self.import_box.set_dirty(False)
        return self.set_note(DELETED_ONE.format(title=title))

    def _saved_title(self, stat_id):
        for row in self._data.get("raw") or []:
            if row["stat_id"] == stat_id:
                return panel_seasons.title(row)
        return ""

    # ---------- 录入那两颗（`:146-160`）----------
    def _start_import(self):
        """`:146-153` `/seasons/import/start`：`season_import.start()` + flash 一句 + 回到这一栏。
        演示数据那个库开不了（`_is_demo()`），壳里 `mode["demo"]` 那颗按钮本来就 `disabled`。"""
        import season_import

        end = season_import.start()
        self.reload()
        self.import_box.set_dirty(False)
        return self.set_note(IMPORT_START.format(end=f"{end:%H:%M}"))

    def _stop_import(self):
        """`:156-160` `/seasons/import/stop`。"""
        import season_import

        season_import.stop()
        self.reload()
        return self.set_note(IMPORT_STOP)

    def apply_theme(self):
        for one in (self.pending, self.saved):
            one.apply_theme()
        return self


def build(conn, parent=None, kind="all", opened=None):
    """工厂（`qt_app._make_page` 那条路只要一行）：`qt_seasons.build(conn)`。

    `kind` / `opened` 是 `?kind=` / `?open=` 那两个参数（从别的页跳过来时带上）。
    """
    return SeasonsPage(conn, parent=parent, kind=kind, opened=opened)


__all__ = ["HEADERS", "KIND_SEG", "APPROX_TIP", "APPROX_TIP_TABLE", "SEASON_HELP", "SAVE_CLEAN", "DELETE_CONFIRM",
           "EMPTY_SAVED", "EMPTY_PENDING", "EMPTY_START", "PLAYERS_NOTE", "SAVED_HEAD",
           "pct", "dec", "whole", "load_page", "form_values", "save_clean", "empty_kind", "confirm_delete",
           "ApproxTag",
           "NumberCell", "NumberForm", "SeasonIssues", "SeasonCard", "DetailToggle", "SeasonTable", "SeasonDetail",
           "SavedSection", "PendingSection", "SeasonsPage", "build"]