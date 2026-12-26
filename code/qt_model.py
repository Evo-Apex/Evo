"""对局表的模型和取数（PySide6 壳，2026-12-18 起）：把 `storage` 查出来的一行行喂给 QTableView。

- **九列，顺序和 matches.html 的表头一模一样**：名次（徽章 `#7`）、时间、模式（中文）、地图、传奇、
  击杀 / 助攻 / 击倒（一格三数 `5 / 2 / 5`）、伤害（千分位）、生存（mm:ss）、RP（带符号 + 正负色）。
  每格的字直接借 `panel_rows.dash` / `time_text` / `MODES` / `signed` / `badge_class`——和网页
  `panel_rows.view()` 逐字一样，网页改了格式这边跟着变，不自己拼一遍
- 取数用 `storage.query_matches`，但**不自己拼条件**：`Query` 是"一次筛选的全部条件"（阶段 3，2026-12-18），
  账号、模式、传奇、地图、赛季范围、只看待确认、收藏、只看算进数据的局全在里面，`run()` 是调它的地方
- 排序在 Python 里做，而且只在当前这一页里：`query_matches` 的 ORDER BY 写死了 ended_at DESC，网页的
  表头排序也是在当前这一页里排的。空值降序最后、升序最前，和 SQLite 一样。"击杀 / 助攻 / 击倒"那一格
  没有数据库列名，按击杀排（SORT_FIELD）
- 颜色通过 ForegroundRole 给委托、底色由委托画成 44×22 的小方块，不写死在模型里（换主题不用换模型）
- 下拉的取值和网页同源：传奇、地图走 `storage.distinct_values`（跟着当前账号），模式是 `modes.LABELS`
  那四个键，地图最后加一项"地图未知"；账号那一份照 `panel_common.account_view` 的规则（Qt 壳没有 session，
  见 `accounts_view`）

单独试：`python code/qt_model.py [数据库路径]` 打一张表看看（要 QApplication，没有窗口）。
"""

import logging
from dataclasses import dataclass, replace

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, Qt, QEvent, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem, QStyledItemDelegate

import qt_theme
import storage
from panel_common import signed, time_text
from panel_ranges import MODES, UNKNOWN_MAP_FILTER
from panel_rows import badge_class, dash
from post_match import QUIT_EARLY_NOTE

#: 地图未知那一档（panel_ranges.UNKNOWN_MAP_FILTER）：下拉框里的一项，条件是 map_name=""
UNKNOWN_MAP = UNKNOWN_MAP_FILTER

log = logging.getLogger("evo")

# 对齐：和网页 .matches th.right 一致
LEFT = Qt.AlignmentFlag.AlignLeft
RIGHT = Qt.AlignmentFlag.AlignRight
CENTER = Qt.AlignmentFlag.AlignCenter

#: 传奇那一格的小头像（网页 `.legend-icon { width: 18px; height: 18px }` + `.legend-label { gap: 6px }`，
#: `style_base.css:548-551`）。第 93 轮抓图抓的：战绩页传奇那一列原来只有名字，网页那边名字前面
#: 永远有个 18 像素的单色剪影
LEGEND_ICON_PX = 18
LEGEND_ICON_GAP = 6

#: 一行的行高（网页 td 上下 12 像素 + 14 像素的字）；定义在 qt_theme（尺寸归主题管，免得循环 import）
ROW_H = qt_theme.ROW_H
#: 名次徽章的尺寸和圆角（.rank 那一块）
BADGE_W, BADGE_H, BADGE_R = 44, 22, 6
STAR_GAP = 6  # 徽章和星星之间（网页那边是 .fav-star 的 vertical-align + 按钮自己的内边距，看着约 6 像素）


@dataclass(frozen=True)
class Column:
    """一列：key 是数据库列名（拼出来的那一格为 None，比如击杀 / 助攻 / 击倒），title 表头，
    align 对齐，width 宽（像素），kind 是 cell_text 用哪个显示规则。"""

    key: str | None
    title: str
    align: int = LEFT
    width: int = 100
    kind: str = "text"


#: 战绩页的列，顺序和 matches.html 的表头一模一样：名次（第一列，带徽章和收藏星）、时间、模式、地图、
#: 传奇（后面跟"待确认"和录像）、击杀/助攻/击倒（**一格三个数**）、伤害、生存、RP。
#: 段位不是列——它在展开的对局详情和总览页里（网页上就没有这一列）。9 列加起来 924 像素，1280 宽的窗口放得下。
COLUMNS = (
    Column("placement", "名次", CENTER, 96, "badge"),
    Column("ended_at", "时间", LEFT, 112, "time"),
    Column("mode", "模式", LEFT, 84, "mode"),
    Column("map", "地图", LEFT, 118, "map"),
    Column("legend", "传奇", LEFT, 118, "legend"),
    Column(None, "击杀 / 助攻 / 击倒", RIGHT, 132, "kda"),
    Column("damage", "伤害", RIGHT, 92, "damage"),
    Column("survival_time", "生存", RIGHT, 88, "survival"),
    Column("rp_delta", "RP", RIGHT, 84, "rp"),
)

SORT_KEYS = {c.title: c.key for c in COLUMNS if c.key}
SORT_KEYS["段位"] = "rank_tier"

#: 点表头按哪一列排：列的 key → 数据库列名。击杀 / 助攻 / 击倒是一格三个数，按击杀排（网页那一格也不单独排）
SORT_FIELD = {"placement": "placement", "ended_at": "ended_at", "mode": "mode", "map": "map",
              "legend": "legend", "damage": "damage", "survival_time": "survival_time",
              "rp_delta": "rp_delta", "kda": "kills"}


def mmss(seconds):
    """秒 → mm:ss（storage 里也有一个，这里转发，免得模型依赖它的实现细节）。"""
    return storage.mmss(seconds)


def rank_text(tier, division):
    """段位：「钻石 IV」。两个都读不出来就留空（不写"未定级"这种猜测）。"""
    t = (tier or "").strip()
    d = (division or "").strip()
    if not t and not d:
        return ""
    return f"{t} {d}".strip()


class MatchModel(QAbstractTableModel):
    """战绩表的模型。`set_rows` 换一批数据；`sort_by` 按某一列排（点表头调它）。"""

    def __init__(self, columns=COLUMNS, parent=None):
        super().__init__(parent)
        self._columns = tuple(columns)
        self._rows = []
        self._sort_key = None
        self._sort_desc = True
        self._theme = qt_theme.DEFAULT_THEME  # 名次徽章、RP 正负的字色按主题的键取，换主题要换一份

    # ---------- 数据 ----------
    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def set_theme(self, theme):
        """换主题时换一套色（qt_app 切深浅色时调）。"""
        if theme != self._theme:
            self._theme = theme
            self.layoutChanged.emit()

    def rows(self):
        return list(self._rows)

    def row_at(self, row):
        """第 row 行那条记录本身（委托画徽章时要用原始值，不给它开 list 副本）。"""
        return self._rows[row]

    def columns(self):
        return self._columns

    def sort_by(self, key, descending=True):
        """按某一列排（表头点出来的那一列的 key；空值排在降序最后、升序最前，和 SQLite 一样）。
        再点一次同一列就反过来。只排当前这一页——网页的表头排序也是在当前这一页里排的。"""
        if key == self._sort_key:
            descending = not self._sort_desc
        self._sort_key = key
        self._sort_desc = descending
        if key is not None:
            field = SORT_FIELD.get(key, key)
            self._rows.sort(key=lambda r: _sort_value(_sort_raw(r, field)), reverse=descending)
        self.layoutChanged.emit()
        return self._sort_key, self._sort_desc

    def sort_state(self):
        return self._sort_key, self._sort_desc

    # ---------- QAbstractTableModel ----------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        col = self._columns[section]
        return col.title

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        col = self._columns[index.column()]
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return _display(col, row)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(col.align)
        if role == Qt.ItemDataRole.UserRole:  # 原始值：详情、导出、排序都用它
            return _raw(row, col.key)
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = _tooltip(col, row)
            return tip if tip else None
        if role == Qt.ItemDataRole.AccessibleTextRole:
            #: ⚠ 第 207 轮：`QAccessibleTable` 读的就是这个 role——委托画的格子没有
            #: 控件，三个热区（徽章 :129 / 星 :131 / 录像链接 :137）的读屏通路
            if col.key == "placement":
                return f"展开第 {_raw(row, 'id')} 号对局的队友"
            if col.key == "legend" and _raw(row, "rec_link"):
                return f"看第 {_raw(row, 'id')} 号对局的录像"
            return _tooltip(col, row)
        if role == Qt.ItemDataRole.ForegroundRole:
            key = fg_key(col, row)
            return QColor(qt_theme.colors(self._theme)[key]) if key else None
        # 名次徽章的底色（bg_key）先不给：给了会铺满整格，要等委托（阶段 1B）画成 44 像素的小方块才好看
        return None


# 数据库列名 → `panel_rows.view()` 那份的键名（第 10 轮起 model 里那一行可能是 view 的输出）
VIEW_FIELD = {"rp_delta": "rp", "placement": "badge", "kills": "kda", "assists": "kda", "knockdowns": "kda"}
VIEW_PART = {"kills": 0, "assists": 1, "knockdowns": 2}  # 击杀 / 助攻 / 击倒拼在 kda 那一格（"5 / 2 / 1"）


def _number(text):
    """"+7" / "−3" / "1,234" / "#7" 这种拼好的字转回数字（认不出返回 None）。"""
    cleaned = str(text).replace("−", "-").replace("+", "").replace(",", "").replace("#", "").strip()
    try:
        return int(cleaned)
    except ValueError:
        return None


def _sort_raw(row, field):
    """按一个列名从这一行取排序值。view 那一份键名不一样、值已经拼成字了（"+7" / "5 / 2 / 1"），
    所以先换键名、能转数字的转回数字——不转的话按字排，「+1」会排在「+7」前面。"""
    if _is_view(row):
        key = VIEW_FIELD.get(field, field)
        value = row.get(key)
        if key == "kda" and field in VIEW_PART:
            parts = str(value or "").split("/")
            value = parts[VIEW_PART[field]].strip() if len(parts) == 3 else None
        number = _number(value)
        return number if number is not None else value
    return _raw(row, field)


def _sort_value(value):
    """排序用的键：空值给一个最小的键，配上 reverse 就成了「升序在最前、降序在最后」——
    和 SQLite 的 ORDER BY 一样，网页上点表头就是这个顺序。数字比数字、文字比文字（不混类型）。"""
    if value is None:
        return (-1, 0.0)
    if isinstance(value, (int, float)):
        return (0, float(value))
    return (0, value) if isinstance(value, str) else (0, str(value))


def _raw(row, key):
    """从一行里取一个数据库列的值（sqlite3.Row 按名字取；缺列返回 None）。"""
    if key is None:
        return None
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def _is_view(row):
    """model 里那一行是不是 `panel_rows.view()` 的输出（有 form 那七个键的就是）。
    两种的键名不一样：数据库行是 placement / kills / damage / rp_delta（值是原始数字），
    view 那一份是 badge / kda / damage / rp（值已经拼好："#7" / "5 / 2 / 4" / "1,234" / "+7"）。"""
    return isinstance(row, dict) and "form" in row


def _display(col, row):
    """这一格显示什么，逐字和 panel_rows.view() 给网页的那一份一样：模式是中文（MODES）、
    名次是 `#7`（徽章里那串字）、击杀 / 助攻 / 击倒一格三数 `5 / 2 / 4`、伤害带千分位、
    生存 mmss、RP 带符号。空值是全角破折号 `—`（panel_rows.dash），不填 0（原则 4）。

    不自己拼是为了不漂移：网页哪天改了格式，这边跟着 panel_rows 一起变。
    """
    kind = col.kind
    if _is_calibration(row):
        # 校准行的判断看的是**这一行**的 kind（九列里没有哪一列叫 calibration，
        # col.kind 是 badge / time / rp 那一种）
        return _calibration_text(col, row)
    if _is_view(row):
        return _view_text(col, row)
    if kind == "badge":
        return dash(_raw(row, "placement"), "#{}")
    if kind == "time":
        return time_text(_raw(row, "ended_at"))
    if kind == "mode":
        return MODES.get(_raw(row, "mode"), "—")  # 认识不了的模式（以前留下的野值）显示破折号，同网页
    if kind == "map":
        return _raw(row, "map") or "—"
    if kind == "legend":
        return _raw(row, "legend") or "—"
    if kind == "kda":
        return " / ".join(dash(_raw(row, k)) for k in ("kills", "assists", "knockdowns"))
    if kind == "damage":
        return dash(_raw(row, "damage"), "{:,}")
    if kind == "survival":
        return storage.mmss(_raw(row, "survival_time")).replace("-", "—")
    if kind == "rp":
        value = _raw(row, "rp_delta")
        return "—" if value is None else signed(value)
    if kind == "review":
        return "待确认" if _raw(row, "needs_review") else ""
    if kind == "rank":
        return rank_text(_raw(row, "rank_tier"), _raw(row, "rank_division"))
    value = _raw(row, col.key)
    return dash(value) if not value else str(value)


def _view_text(col, row):
    """view() 那一份：字已经拼好了，按列挑那一格就行（顺序和网页那一行一样）。"""
    kind = col.kind
    if kind == "badge":
        # view 的 badge 是 badge_class 那个名字（网页拿它当 CSS 类：class="badge p3"），
        # 格子里的字是名次本身（"#7"）——数字从 placement 那一格剥
        place = _placement(row)
        return f"#{place}" if place is not None else "—"
    if kind == "time":
        return row["time"]
    if kind == "mode":
        return row["mode"]
    if kind == "map":
        return row["map"] or "—"
    if kind == "legend":
        return row["legend"] or "—"
    if kind == "kda":
        return row["kda"]
    if kind == "damage":
        return row["damage"]
    if kind == "survival":
        return row["survival"]
    if kind == "rp":
        return row["rp"]
    if kind == "review":
        return "待确认" if row.get("needs_review") else ""
    if kind == "rank":
        return rank_text(_raw(row, "rank_tier"), _raw(row, "rank_division"))
    value = _raw(row, col.key)
    return dash(value) if not value else str(value)


def _placement(row):
    """名次那个数字。view 那一份的 placement 已经是 "#7" 那种字（badge_class 要数字），剥一下。"""
    place = _raw(row, "placement")
    if isinstance(place, str):
        digits = place.lstrip("#")
        return int(digits) if digits.isdigit() else None
    return place


def _calibration_text(col, row):
    """校准行那一格显示什么（网页是 merge_calibration 插进来的，kind 是 "calibration"、没有 id）。
    名次格写「校准」（`.badge.cal`，12 像素、边框是 cal-border、不填底色），时间格是它自己的时间，
    中间六格是「校准分数」（网页那边 colspan=6 合成一格，Qt 里每格都写一遍有点吵，所以只在第一格写），
    RP 格是差值。"""
    kind = col.kind
    if kind == "badge":
        return "校准"
    if kind == "time":
        return row["time"] or "—"
    if kind == "rp":
        return row["rp"] or "—"
    if kind == "mode":  # 中间那一整段只写一次（第一格），后面几格留空
        return "校准分数"
    return "" if kind in ("map", "legend", "kda", "damage", "survival") else None


def _is_calibration(row):
    """这一行是不是校准行（校准行没有 match_id，kind 是 calibration）。"""
    return _raw(row, "kind") == "calibration"


#: `:118` 校准行那一格 `title` 的整句（网页 `<tr class="cal-row" title="…">`）：
#: 「两次回大厅之间，段位分数的实际变化和 Evo 记下的各局 RP 加起来差的分数
#: （可能是某局 RP 读错、没开 Evo 时打过、升段奖励或降段保护）。不算进 RP 合计。」
CAL_TIP = ("两次回大厅之间，段位分数的实际变化和 Evo 记下的各局 RP 加起来差的分数"
           "（可能是某局 RP 读错、没开 Evo 时打过、升段奖励或降段保护）。不算进 RP 合计。")
#: `:132` 名次那一格那颗星的 `title`（收藏 / 取消收藏）
STAR_ON = "取消战绩收藏"
STAR_OFF = "收藏战绩（有录像时一并收藏）"
#: `:137` 传奇那一列后面那颗录像链接的 `title`
REC_TIP = "{0} 号对局的录像"
#: `:151` 队友名字没读到那一格的 `title`（有 player_id 才给）
MATE_NAME_TIP = "名字没读到"


def _tooltip(col, row):
    """悬停提示：时间和传奇给全（表格里窄，截断了）；
    `:118` 校准行那一格给整句、`:132` 名次那一格按收藏状态给两句。"""
    if _is_calibration(row):
        #: `:118` 那个 `<tr class="cal-row" title="…">` 是挂在**整行**上的 —— 壳里
        #: `QTableView` 没有行级 tooltip，只能挂在这一行每一格的委托上
        return CAL_TIP
    if col.key == "placement":
        #: `:132` 那颗 `<button class="fav-star" title="…">`（星是委托画的，
        #: tooltip 只能给整格 —— 网页也只在这颗按钮上）
        on = bool(_raw(row, "favorite")) if _is_view(row) else False
        return STAR_ON if on else STAR_OFF
    if col.key == "legend" and _raw(row, "rec_link"):
        #: `:137` 那颗 `<a class="rec-link" aria-label="看第 N 号对局的录像"
        #: data-label="看录像">`（模板 title 那份是 `{{ r.id }} 号对局的录像`）。
        #: ⚠ 这个键是 `qt_matches` 拼视图时塞进去的 —— `panel_rows.view()` 不给
        #: （网页那边 `recordings` 是**另一个参数**，一张 id → 录像 的表）
        return REC_TIP.format(_raw(row, "id"))
    if col.key == "ended_at":
        value = _raw(row, "ended_at")
        return str(value) if value else None
    if col.key == "legend":
        value = _raw(row, "legend")
        name = _raw(row, "player_name")
        if value and name:
            return f"{value}（{name}）"
    return None


def _short_time(value):
    """2026-10-16 21:03:15 → 10-16 21:03（年份一样的时候年份不占地方）。"""
    text = str(value or "")
    if len(text) >= 16 and text[4:5] == "-" and text[7:8] == "-":
        return text[5:16]
    return text


def fg_key(col, row):
    """这一格的**字色**用主题里的哪个键：徽章按 panel_rows.badge_class（p1_fg … p4_fg），
    RP 按网页的 rp_class（≥0 是 good，<0 是 bad，读不出来是 muted），待确认是 warn_text。
    委托要底色就用 bg_key。"""
    kind = col.kind
    if kind == "rp":
        if _is_calibration(row):
            return "cal_text"  # 校准行的差值也是绿的 / 红的，网页那边是 rp-good / rp-bad
        value = _raw(row, "rp_delta")
        if value is not None:
            return "good" if value >= 0 else "bad"  # 网页：rp_class 是 "good" if rp >= 0
        return {"good": "good", "bad": "bad"}.get(_raw(row, "rp_class"), "muted")
    if kind == "review":
        return "warn_text" if _raw(row, "needs_review") else None
    if kind == "legend":
        # 网页 `.legend-label` 没写颜色，跟着 td 的 `--text`；地图未知 / 没认出来那一档
        # 模板上是 `class="muted"`（`matches.html:137` 那一支没有，第 93 轮只给名字这一档）。
        # `fg_key` 原来 legend 那一档掉到最后的 `return None` → 委托里 `palette[None]` 直接 KeyError
        return "text"
    if kind == "badge":
        if _is_calibration(row):
            return "cal_text"  # .badge.cal 是绿字（cal-text）
        place = _placement(row)
        if place is None:
            return "muted"
        return f"{badge_class(place)}_fg"  # p1_fg … p4_fg
    return None


def bg_key(col, row):
    """名次徽章的底色（.p1 .p2 .p3 .p4）：委托画小方块时用。没读到名次的那一格是 inset，
    校准行是 None（`.badge.cal` 不填底色，只有一圈 cal-border 的边框）。"""
    if col.kind != "badge":
        return None
    if _is_calibration(row):
        return None
    place = _placement(row)
    if place is None:
        return "inset"
    return f"{badge_class(place)}_bg"


class BadgeDelegate(QStyledItemDelegate):
    """名次那一列画成一个小徽章（网页的 .rank：44×22、圆角 6、底色 p*_bg、字色 p*_fg），
    传奇那一列画成「小头像 + 名字」（网页 `_legend.html` 的 `legend_icon`），
    其余列交给 Qt 默认的委托。行高也在这里定死 40 像素，免得表头一画把行挤矮。

    为什么不用 BackgroundRole：模型给的底色会铺满整格（一列 70 像素宽全染成红的），
    网页上是 44 像素的小方块居中。色值取 `bg_key` / `fg_key`，换主题跟着换。

    ⚠ ⚠ 传奇那一列第 93 轮才接上。网页 `matches.html:137` 是
    `{{ legend_icon(r.legend_icon) }}{{ r.legend }}`，`.legend-label` 是 `inline-flex`
    （18 像素剪影 + `gap: 6` + 名字）；壳里那一格走的是 Qt 默认委托 —— **一个真头像都没有**，
    28 份 `panel/static/legends/*.svg` 只在数据页那三处用上了
    （`qt_stats.py:577`、`qt_stats.py:1311`、`qt_stats_small.py:247`）。
    委托只认 `nav.ICONS` 那 9 个片段和 `THEME_ICONS` 那 2 个也管不着 —— 头像是整份文件，
    走 `qt_theme.legend_pixmap()`。
    """

    star = Signal(int)  # 点了名次那一格里的收藏星（第几行）

    def __init__(self, columns=COLUMNS, theme=None, parent=None):
        super().__init__(parent)
        self._columns = tuple(columns)
        self._place = next((i for i, c in enumerate(self._columns) if c.kind == "badge"), -1)
        self._theme = theme or qt_theme.DEFAULT_THEME
        self._stars = {}  # 行号 → 那一行星星的矩形：paint 时记下来，editorEvent 拿它判断点在不在星上

    def set_theme(self, theme):
        if theme != self._theme:
            self._theme = theme

    def theme(self):
        return self._theme

    def sizeHint(self, option, index):
        return QSize(max(option.rect.width(), BADGE_W), ROW_H)

    def star_rect(self, row):
        """第 row 行那颗星星的矩形（页面想画提示、算位置的时候问它）。"""
        return self._stars.get(row)

    def editorEvent(self, event, model, option, index):
        """星星那一下自己接：网页那边是 `<button class="fav-star" data-favorite="…">`，
        壳里星星是委托画出来的、不是真控件，所以只能在这儿收鼠标松开。"""
        if (event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton):
            rect = self._stars.get(index.row())
            if rect is not None and rect.contains(event.pos()):
                self.star.emit(index.row())
                return True
        return super().editorEvent(event, model, option, index)

    def paint(self, painter, option, index):
        model = index.model()
        col = self._columns[index.column()] if index.column() < len(self._columns) else None
        if col is not None and col.kind == "legend" and model is not None:
            self._paint_legend(painter, option, index, col, model)
            return
        if col is None or col.kind != "badge" or self._place < 0 or model is None:
            QStyledItemDelegate.paint(self, painter, option, index)
            return
        record = model.row_at(index.row())
        place = _placement(record)
        cal = _is_calibration(record)  # 校准行：「校准」两个字，绿字 + 一圈边框，不填底色
        palette = qt_theme.colors(self._theme)
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(palette["nav_on_bg"]))  # 选中的行底色（网页是 nav-on-bg）
        # 徽章 + 星星（网页 td.first 里 `<a class="badge">` 后面跟 `<button class="fav-star">`）整组居中；
        # 校准行没有对局号、收藏不了，那一格还是徽章单独居中
        star = None
        if not cal:
            span = BADGE_W + STAR_GAP + qt_theme.STAR_PX
            left = rect.left() + (rect.width() - span) / 2.0
            star = QRectF(left + BADGE_W + STAR_GAP, rect.center().y() - qt_theme.STAR_PX / 2.0,
                          qt_theme.STAR_PX, qt_theme.STAR_PX)
            self._stars[index.row()] = star
            on = bool(_raw(record, "favorite"))
            shot = qt_theme.star_pixmap(palette["warn_text"] if on else palette["muted"], filled=on)
            if not shot.isNull():
                # x/y/w/h 那个重载最稳：图是 2 倍图（devicePixelRatio=2，实际 32×32），
                # 传 QRectF 目标 + QRectF 源会被 PySide6 的重载解析吃错（要么参数不对、要么画不出来）
                painter.drawPixmap(int(star.left()), int(star.top()), int(star.width()), int(star.height()), shot)
        box = QRectF(0, 0, BADGE_W, BADGE_H)
        if star is None:
            box.moveCenter(QRectF(rect).center())
        else:
            box.moveTo(star.left() - STAR_GAP - BADGE_W, rect.center().y() - BADGE_H / 2.0)
        text = _display(col, record)
        if cal or place is not None:
            path = QPainterPath()
            path.addRoundedRect(box, BADGE_R, BADGE_R)
            if cal:
                # .badge.cal { border: 1px solid var(--cal-border); color: var(--cal-text) }——没有底色
                pen = QPen(QColor(palette["cal_border"]))
                pen.setWidthF(1.0)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            else:
                painter.fillPath(path, QColor(palette[bg_key(col, record)]))
                painter.setPen(QColor(palette[fg_key(col, record)]))
            font = qt_theme.number_font(13 if not cal else 12)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _paint_legend(self, painter, option, index, col, model):
        """传奇那一格：18 像素单色剪影 + 6 像素 + 名字（网页 `.legend-label`）。

        头像的颜色跟字色走 —— 网页是 CSS mask（`background: currentColor` + `mask: var(--icon)`），
        `qt_theme.legend_pixmap()` 用 `SourceIn` 合成是同一招，所以这里把 `fg_key` 那个色值传进去。
        「地图未知 / 没认出来」那一格是「—」，`legend_icon()` 查不到 → `None` → 只画名字，
        但**空位照留**（网页 `.legend-icon.blank` 也是占一样宽），一列的名字才左对得齐。

        没选中那行不用自己填底色：QSS 的 `QTableView::item` 只有下边那条 1 像素的行分隔线，
        透明处直接透出表格底色；选中行才需要 `nav_on_bg`（网页是 `.row:hover` / 选中那一档）。
        """
        record = model.row_at(index.row())
        name = _raw(record, "legend") or "—"
        palette = qt_theme.colors(self._theme)
        fg = palette[fg_key(col, record)]
        rect = option.rect
        # ⚠ `option.rect` 是**整格**（量到 9 列的 left 就是 0 / 96 / 208 / 292 / 410），
        # QSS 那句 `QTableView::item { padding: 0 12px }` 是样式在画字的时候才减掉的 ——
        # 直接拿 `rect.left()` 当起点，头像比隔壁「地图」那一列的字**左边 12 像素**。
        # 问样式要「文字那一块」：`SE_ItemViewItemText` 就是默认委托画字用的那一块
        # （⚠ 不叫 `SE_ItemTextEditContents`，那是 `QStyle` 的 C++ 名，PySide6 的
        # `SubElement` 枚举里只有 `SE_ItemViewItemText`）
        inner = rect
        widget = option.widget
        if widget is not None:
            opt = QStyleOptionViewItem(option)
            got = widget.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, widget)
            if got.isValid() and got.width() > 0:
                inner = got
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, QColor(palette["nav_on_bg"]))
        left = inner.left()
        top = inner.center().y() - LEGEND_ICON_PX / 2.0
        # ⚠ **空位照留**：网页 `legend_icon(None)` 展开的是 `<span class="legend-icon blank">`，
        # 照样占 18 像素（`style_base.css:553`）。没认出传奇那一行标题是「—」，
        # 不留这一格的话整列的名字就左对不齐了
        left += LEGEND_ICON_PX + LEGEND_ICON_GAP
        shot = qt_theme.legend_pixmap(name, fg, LEGEND_ICON_PX)
        if shot is not None and not shot.isNull():
            painter.drawPixmap(int(left - LEGEND_ICON_PX - LEGEND_ICON_GAP), int(top),
                               LEGEND_ICON_PX, LEGEND_ICON_PX, shot)
        painter.setFont(option.font)
        painter.setPen(QColor(fg))
        box = QRectF(left, inner.top(), max(1.0, inner.right() - left - 2.0), inner.height())
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        flags |= Qt.TextFlag.TextShowMnemonic
        painter.drawText(box, flags, _display(col, record))
        painter.restore()


# ---------- 取数（阶段 3：一次筛选的全部条件收成一个值对象）----------

#: 一页几条：和网页一致（panel_matches.PER_PAGE）。以前这儿是 50，改回 20 才和网页翻出来的页对得上
PER_PAGE = 20


@dataclass(frozen=True)
class Query:
    """一次取数的全部条件。网页那边是 request.args + account_view() 拼出来的 filters 字典
    （panel_matches.py 的 matches()）；Qt 壳没有请求和网址，就用这个值对象。

    `args()` 给 storage.query_matches / storage.match_index（两边参数一样），别的键（limit / offset /
    排序）是 Qt 这边的分页和排序。**排序不在 SQL 里**：storage.query_matches 的 ORDER BY 写死了
    ended_at DESC, match_id DESC，网页的表头排序也是在当前那一页里排的——所以这里也在当前这一页里排。
    """

    names: tuple | None = None  # 筛对局用的玩家名（账号的 raw 名单；None = 不按账号筛）
    account_id: int | None = None
    mode: str | None = None  # 模式的键（ranked / pubs / wildcard / other；None = 全部）
    legend: str | None = None
    map_name: str | None = None  # 认出的地图名；"" 或 UNKNOWN_MAP = 地图未知
    between: tuple | None = None  # (起, 止) 赛季范围，见 seasons.bounds
    only_review: bool = False
    favorites_only: bool = False
    stats_only: bool = False  # 只看算进数据的局（提前退出的不算，同 in_stats 那一条规则）
    limit: int = PER_PAGE
    offset: int = 0
    sort_key: str | None = None
    sort_desc: bool = True

    def args(self):
        """给 storage 的那一份（只放它认的参数）。"""
        return dict(mode=self.mode, only_review=self.only_review, legend=self.legend, names=self.names,
                    between=self.between, account_id=self.account_id,
                    map_name="" if self.map_name == UNKNOWN_MAP_FILTER else self.map_name,
                    exclude_note=QUIT_EARLY_NOTE if self.stats_only else None,
                    favorites_only=self.favorites_only)

    def page(self):
        """当前是第几页（1 起）。"""
        return self.offset // self.limit + 1 if self.limit else 1

    def with_(self, **changes):
        """换几个条件，其余照旧（分页、排序键、换账号都走它）。"""
        return replace(self, **changes)

    def paged(self, page):
        """第 page 页（1 起）。"""
        return self.with_(offset=max(0, page - 1) * self.limit)


def run(conn, q):
    """查一页：返回 (行, 总局数)。全项目只有这一处调 storage.query_matches 拿对局列表。"""
    return storage.query_matches(conn, limit=q.limit, offset=q.offset, **q.args())


def pages(total, limit=PER_PAGE):
    """一共几页（0 局算 1 页，翻页按钮才好画）。"""
    return max(1, -(-total // limit)) if limit else 1


def page_of(conn, match_id, q):
    """这一局在同条件的列表里在第几页（1 起）；不在结果里返回 None。走 storage.match_index。"""
    index = storage.match_index(conn, match_id, **q.args())
    return None if index is None else index // q.limit + 1


def legends(conn, q):
    """传奇下拉框的选项（网页同名同来源：storage.distinct_values）。"""
    return storage.distinct_values(conn, "legend", q.names, account_id=q.account_id)


def maps(conn, q):
    """地图下拉框的选项：空的不要，最后加一项"地图未知"（map_name=""）。"""
    names = [name for name in storage.distinct_values(conn, "map", q.names, account_id=q.account_id) if name]
    return [*names, UNKNOWN_MAP]


def mode_options():
    """模式筛选的四项（和网页的模式按钮同一套）：[(键, 显示名), ...]，全部 = None。

    panel_ranges.MODES 就是 modes.LABELS：模式键 → 中文名（排位、匹配、外卡、其他）。
    """
    return list(MODES.items())


def accounts_view(conn, db_name=None):
    """「现在看的是哪个账号」：返回 (账号列表, 当前账号 id 或 None, 筛对局用的玩家名或 None)。

    网页那边每次请求算一次（panel_common.account_view：flask 的 g + session）。Qt 壳没有请求也没有
    session，开窗口时算一次，规则照抄：只有 1 个账号（或还没认出过玩家名）时不分账号，看全部；
    2 个以上时看账户页设的"打开 Evo 时先看"（没设就看最近玩过的——在小号上打完、打开 Evo 看到的就是小号）。

    和网页那两处不同的一点：选账号不走 flask 的 session（这里没有），显示名在有 Flask 应用时用面板
    那一套（自定义展示名、同名时带平台标签），没有就用账号本名。
    """
    db_name = db_name or storage.DB_PATH.name
    accounts = storage.accounts(conn)
    everyone = _display_names(accounts)
    if len(accounts) < 2:
        return everyone, None, None
    import panel_account

    choice = panel_account.default_view_for(db_name)
    if choice == "all":
        return everyone, None, None
    newest = max(accounts, key=lambda a: a.get("last") or 0)["id"]
    target = choice if any(a["id"] == choice for a in accounts) else newest
    current = next(a for a in everyone if a["id"] == target)
    return everyone, target, current.get("raw")


def account_shape(accounts, account_id, names):
    """`accounts_view` 那三个返回值 → `panel_common.account_view()` 同形状的一个字典。

    总览页的取数（`panel_overview.summary`、`today_summary`）只认 `all`、`current`、`names`、`account_id`
    这四个键；网页那边是 flask 请求里现算的，壳里就用这个拼一个同形状的出来，取数函数一行都不用改。

    `all` 的口径和 `panel_common.account_view` 一样：**只有一个账号时不分账号**（就算 account_id 是 None
    也看那个账号），两个以上账号、又没选具体哪个才是"全部账号"。总览页段位卡那句"段位按账号分开"
    走的就是这个键。
    """
    return {"all": account_id is None and len(accounts) > 1,
            "current": {"id": account_id} if account_id is not None else None,
            "names": names, "account_id": account_id, "accounts": accounts}


def _display_names(accounts):
    """账号列表加 display_name。面板里跑（有 Flask 应用）就用 panel_common 那套；Qt 壳里用本名。"""
    from flask import has_app_context

    from panel_common import display_accounts

    if has_app_context():
        return display_accounts(accounts)
    return [dict(a, display_name=a.get("name") or f"账号 {a['id']}") for a in accounts]


def modes(conn, q=None):
    """出现过的模式（去重、空的不要、按名字排）。

    筛选栏用 mode_options() 那四个键；这个是"库里到底有哪些模式值"，修改表单的下拉框用得上。
    """
    seen = []
    for row in storage.all_matches(conn):
        mode = row["mode"]
        if mode and mode not in seen:
            seen.append(mode)
    return sorted(seen)


def account_label(account):
    """账号下拉里显示的名字：认不出键就用编号（game_accounts.list_accounts 的键以后可能变）。"""
    for key in ("display_name", "name", "player_name", "account_name"):
        try:
            value = account[key]
        except (KeyError, IndexError, TypeError):
            continue
        if value:
            return str(value)
    try:
        return f"账号 {account['account_id']}"
    except (KeyError, IndexError, TypeError):
        return "账号"


if __name__ == "__main__":  # 单独试：python code/qt_model.py
    import sys

    from PySide6.QtWidgets import QApplication, QTableView

    app = QApplication(sys.argv)
    db = sys.argv[1] if len(sys.argv) > 1 else None
    conn = storage.connect(db)
    query = Query()
    rows, total = run(conn, query)
    model = MatchModel()
    model.set_rows(rows)
    view = QTableView()
    view.setModel(model)
    view.resize(1280, 700)
    print(f"{total} 局，第 {query.page()} / {pages(total)} 页，显示 {model.rowCount()} 行 × {model.columnCount()} 列")
    view.show()
    sys.exit(app.exec())