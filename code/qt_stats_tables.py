# -*- coding: utf-8 -*-
"""数据页那三张表（第 37 轮，阶段 4 收尾）。

三个模板 253 行，**每个都是两个宏**：`xxx_card` 是数据页那一栏（`peek` 截前 N 行 + `peek_foot` 那个
「看全部 N 个」），`xxx_table` 是完整表格页（多几列 + `ref_row` 那条参照行 + `legend_key` 图例）：

| 片 | 宏 | 数据 | 完整表格多的列 |
|---|---|---|---|
| `_stats_legends` 95 | `legends_card` / `legends_table` | `panel_charts.legend_table(rows)` → `(列表, 没认出传奇的局数)` | 胜率、前五率、场均击杀、场均伤害、场均 RP |
| `_stats_combos` 75 | `combos_card` / `combos_table` | `combo_table(rows, mates)` → `(列表, 全队传奇都认出的局)` | 选取率（= 这个组合的局数 ÷ 全队传奇都认出的局数） |
| `_stats_mates` 83 | `mates_card` / `mates_table` | `teammate_table(rows, mates)` | RP 走势那列 |

三条口径值得记住：

- **传奇组合**（2026-10-22 用户要求）：全队用的传奇（自己 + 队友，不管谁用的哪个）每种一行，出现过
  `MIN_COMBO_GAMES = 2` 局以上才列。只算全队传奇都认出的局（队友的传奇 0.3.0 起才在对局中认）；同一局里有
  两个一样的传奇（认错了）也不算。**空那句有两态**——`combo_all` 有值说「还没有出现过 2 局以上的组合」，
  否则说「还没有认出全队传奇的对局」
- **队友认人**：有 ID 按 ID（改了名也认得出）；没有 ID 的行按名字找用过这个名字的 ID，找不到就按名字算一个人。
  显示的名字取最近 `MATE_NAME_GAMES = 5` 局里用得最多的（一样多时用最近的）——改名几局后就换成新名字，识别
  偶尔读错一个字也不影响
- **RP 走势**：只算读到了 RP 的排位局，读不到的**跳过、不当 0**；一起打满 `MIN_CURVE_GAMES = 5` 局才画线
  （2026-11-01 用户定的），完整表格页最多画 `CURVE_LINES = 5` 个人

第 37 轮的坑见 `docs/面板.md`「Qt 壳里的数据页那三张表」。
"""

# ---------- 一、那几个数和字 ----------
LEGENDS_TITLE = "传奇表现"
COMBOS_TITLE = "传奇组合"
MATES_TITLE = "常一起玩的队友"
#: ⚠ 第 123 轮：`_stats_mates.html:64-65` 名字那一格里是**两行** ——
#: `<span class="stats-name">名字</span>` + `<span class="stats-sub">上次一起：{{ m.last }}</span>`。
#: 壳里 `mate_row()` 存了 `last` 那一路（`:218`）**没人画**
MATES_SUB = "上次一起："
LEGENDS_COLUMNS = ("传奇", "局数", "名次分布", "胜率", "前五率", "场均名次", "场均击杀", "场均伤害", "场均 RP")
LEGENDS_PEEK_COLUMNS = ("传奇", "局数", "名次分布", "场均名次")
COMBOS_COLUMNS = ("组合", "局数", "选取率", "场均名次")
COMBOS_PEEK_COLUMNS = ("组合", "一起打", "场均名次")
MATES_COLUMNS = ("队友", "一起打", "场均名次", "RP 走势")
COMBOS_RATE_TIP = "这个组合的局数 ÷ 全队传奇都认出的局数"
COMBOS_RATE_ALL = "100%"
REF_LABEL = "所有对局"
REF_SUB = "参照"
REF_ALL_COMBOS = "所有组合"
LEGENDS_EMPTY = "这个范围里还没有认出传奇的对局"
COMBOS_EMPTY_KNOWN = "这个范围里还没有出现过 {min} 局以上的组合"
COMBOS_EMPTY_NONE = "这个范围里还没有认出全队传奇的对局"
MATES_REF = "所有对局：场均名次 {place}"
MATES_NAME_GAMES = 5
KEY_LABEL = "名次分布："
NO_LEGEND_PUSH = "另有 {count} 局没认出传奇，没有算进来"
RP_CLASS_FALLBACK = "none"


# ---------- 二、标题 ----------
def legends_title(range_label=""):
    """`card_head('h-legends', '传奇表现 · ' ~ range_label)`。"""
    return f"{LEGENDS_TITLE} · {range_label}" if range_label else LEGENDS_TITLE


def combos_title(range_label=""):
    return f"{COMBOS_TITLE} · {range_label}" if range_label else COMBOS_TITLE


def mates_title(range_label=""):
    return f"{MATES_TITLE} · {range_label}" if range_label else MATES_TITLE


def card_heading(kind):
    return {"legends": "h-legends", "combos": "h-combos", "mates": "h-mates"}.get(kind, "")


# ---------- 三、peek ----------
def peek_rows(rows, peek):
    """模板 18 行那个 `for x in rows[:peek]`。"""
    got = list(rows or [])
    return got if peek is None else got[: max(0, int(peek))]


def peek_foot_text(total, unit):
    """`peek_foot(url, 标题, 总数, 单位)` 那个数（第 30 轮 `_peek` 那半）。"""
    return f"看全部 {int(total or 0)} {unit}" if int(total or 0) else ""


def needs_foot(rows, peek):
    """截了才需要那个「看全部」。"""
    got = list(rows or [])
    return peek is not None and len(got) > int(peek)


# ---------- 四、legend ----------
def legend_row(one):
    """一行传奇：完整表格要 9 个字段，卡片那栏只要 4 个。"""
    got = dict(one or {})
    return {"name": got.get("name") or "", "icon": got.get("icon") or "", "games": got.get("games") or 0,
            "spread": got.get("spread") or "", "segments": list(got.get("segments") or []),
            "win_rate": got.get("win_rate") or "—", "top5": got.get("top5") or "—",
            "avg_place": got.get("avg_place") or "—", "avg_kills": got.get("avg_kills") or "—",
            "avg_damage": got.get("avg_damage") or "—", "avg_rp": got.get("avg_rp") or "—",
            "rp_class": got.get("rp_class") or RP_CLASS_FALLBACK}


def legend_cells(rows):
    return [legend_row(one) for one in (rows or [])]


def legend_peek_cells(rows, peek):
    """卡片那栏那四列。"""
    return [{"name": one["name"], "icon": one["icon"], "games": one["games"], "avg_place": one["avg_place"],
             "spread": one["spread"], "segments": one["segments"]} for one in legend_cells(rows)]


def legend_ref_cells(everyone):
    """`ref_row` 那条参照行（名次分布那格是空的）。"""
    got = legend_row(everyone)
    return {"label": REF_LABEL, "sub": REF_SUB, "games": got["games"], "win_rate": got["win_rate"],
            "top5": got["top5"], "avg_place": got["avg_place"], "avg_kills": got["avg_kills"],
            "avg_damage": got["avg_damage"], "avg_rp": got["avg_rp"], "rp_class": got["rp_class"]}


def legend_key(buckets):
    """`legend_key` 那个图例：`[(css, label, _)]`（`PLACE_BUCKETS` 那 5 档）。

    给二元组也认（测试和调用方有时只给 `("p1", "冠军")`）——`for css, label, *_ in …` 遇到长度 1 的
    会报 not enough values to unpack。"""
    out = []
    for item in buckets or []:
        bits = list(item)
        if not bits:
            continue
        out.append({"css": bits[0], "label": bits[1] if len(bits) > 1 else bits[0]})
    return out


def legend_key_label():
    return KEY_LABEL


def no_legend_text(count):
    """模板 89 行那句 `push-right`。"""
    return NO_LEGEND_PUSH.format(count=int(count or 0))


def has_no_legend(count):
    return bool(int(count or 0))


def legend_card(legends, peek, buckets, range_label="", peek_link=""):
    return {"heading": card_heading("legends"), "title": legends_title(range_label),
            "rows": legend_peek_cells(legends, peek), "key": legend_key(buckets),
            "total": len(legends or []),
            "foot": peek_foot_text(len(legends or []), "个传奇") if needs_foot(legends, peek) else "",
            "link": peek_link}


def legend_table_card(legends, everyone, buckets, no_legend, range_label=""):
    cells = legend_cells(legends)
    return {"heading": card_heading("legends"), "title": legends_title(range_label),
            "columns": list(LEGENDS_COLUMNS), "ref": legend_ref_cells(everyone) if everyone else None,
            "rows": cells, "key": legend_key(buckets),
            "no_legend": no_legend_text(no_legend) if has_no_legend(no_legend) else "",
            "empty": LEGENDS_EMPTY if not legends else ""}


# ---------- 五、combo ----------
def combo_row(one):
    got = dict(one or {})
    legends = list(got.get("legends") or [])
    return {"legends": legends, "icons": [one.get("icon") or "" for one in legends if isinstance(one, dict)],
            "names": [one.get("name") or "" for one in legends if isinstance(one, dict)],
            "games": got.get("games") or 0, "pick_rate": got.get("pick_rate") or "—",
            "avg_place": got.get("avg_place") or "—"}


def combo_cells(rows):
    return [combo_row(one) for one in (rows or [])]


def combo_ref_cells(combo_all):
    """`ref_row` 那条「所有组合 参照」：选取率写死 `100%`。"""
    got = dict(combo_all or {})
    return {"label": REF_ALL_COMBOS, "sub": REF_SUB, "games": got.get("games") or 0,
            "pick_rate": COMBOS_RATE_ALL, "avg_place": got.get("avg_place") or "—"}


def combo_rate_tip():
    return COMBOS_RATE_TIP


def combo_empty(combo_all, min_games):
    """模板 29–33 行那个两态：`combo_all` 有值 / 没有。"""
    if combo_all:
        return COMBOS_EMPTY_KNOWN.format(min=int(min_games or 0))
    return COMBOS_EMPTY_NONE


def combo_card(combos, peek, combo_all, min_games, range_label="", peek_link=""):
    return {"heading": card_heading("combos"), "title": combos_title(range_label),
            "rows": combo_cells(peek_rows(combos, peek)),
            # 那两句在模板 {% if combos %} 的 else 分支里：有行就没有空那句
            "empty": combo_empty(combo_all, min_games) if not combos else "",
            "total": len(combos or []),
            "rows_count": len(combos or []),
            "foot": peek_foot_text(len(combos or []), "个组合") if needs_foot(combos, peek) else "",
            "link": peek_link}


def combo_table_card(combos, combo_all, min_games, range_label=""):
    cells = combo_cells(combos)
    return {"heading": card_heading("combos"), "title": combos_title(range_label), "columns": list(COMBOS_COLUMNS),
            "rate_tip": combo_rate_tip(), "ref": combo_ref_cells(combo_all) if combo_all else None,
            "rows": cells, "empty": combo_empty(combo_all, min_games) if not combos else ""}


# ---------- 六、mates ----------
def mate_row(one):
    got = dict(one or {})
    return {"name": got.get("name") or "（没读到名字）", "games": got.get("games") or 0,
            "avg_place": got.get("avg_place") or "—", "rp_steps": list(got.get("rp_steps") or []),
            "rp_total": got.get("rp_total") or "—", "rp_class": got.get("rp_total_class") or RP_CLASS_FALLBACK,
            "last": got.get("last") or ""}


def mate_cells(rows):
    return [mate_row(one) for one in (rows or [])]


def mate_games_text(one):
    """模板 20 行那个 `{{ m.games }} 局`。"""
    return f"{(one or {}).get('games') or 0} 局"


def mate_ref_text(everyone):
    """`peek_ref` 那句。"""
    return MATES_REF.format(place=(everyone or {}).get("avg_place") or "—")


def mate_has_curve(one):
    """一起打满 `MIN_CURVE_GAMES` 局排位（读到了 RP 的）才画线。"""
    return len((mate_row(one)).get("rp_steps") or []) >= 5


def mate_curve_lines(listed):
    """完整表格页最多画几个人（一人一种颜色，只有 5 种）。"""
    return [one for one in (listed or []) if mate_has_curve(one)][:5]


def mates_card(mates, peek, everyone, min_games, min_curve, range_label="", peek_link=""):
    return {"heading": card_heading("mates"), "title": mates_title(range_label),
            "columns": list(MATES_COLUMNS), "rows": [mate_row(one) for one in peek_rows(mates, peek)],
            "ref": mate_ref_text(everyone) if everyone else "",
            "total": len(mates or []), "min_games": int(min_games or 0), "min_curve": int(min_curve or 0),
            "curves": mate_curve_lines(mates),
            "foot": peek_foot_text(len(mates or []), "人") if needs_foot(mates, peek) else "",
            "link": peek_link}


def mates_table_card(mates, everyone, min_games, min_curve):
    cells = mate_cells(mates)
    return {"heading": card_heading("mates"), "title": MATES_TITLE, "columns": list(MATES_COLUMNS),
            "rows": cells, "ref": mate_ref_text(everyone) if everyone else "",
            "min_games": int(min_games or 0), "min_curve": int(min_curve or 0),
            "curves": mate_curve_lines(cells)}


def mates_empty_text(min_games):
    return f"一起打满 {int(min_games or 0)} 局的队友还没有"


# ---------- 七、真取 ----------
def legend_table_live(rows):
    try:
        import panel_charts

        return panel_charts.legend_table(rows)
    except Exception:  # noqa: BLE001
        return [], 0


def combo_table_live(rows, mates=None):
    try:
        import panel_charts

        return panel_charts.combo_table(rows, mates or [])
    except Exception:  # noqa: BLE001
        return [], []


def teammate_table_live(rows, mates=None):
    try:
        import panel_charts

        return panel_charts.teammate_table(rows, mates or [])
    except Exception:  # noqa: BLE001
        return []


def place_buckets_live():
    try:
        import panel_charts

        return panel_charts.PLACE_BUCKETS
    except Exception:  # noqa: BLE001
        return (("p1", "冠军", "冠军"), ("p2", "第 2–3", "第 2–3 名"), ("p3", "第 4–10", "第 4–10 名"),
                ("p4", "第 11–20", "第 11–20 名"), ("p5", "20 名以后", "20 名以后"))


__all__ = ["LEGENDS_TITLE", "COMBOS_TITLE", "MATES_TITLE", "LEGENDS_COLUMNS", "LEGENDS_PEEK_COLUMNS",
           "COMBOS_COLUMNS", "COMBOS_PEEK_COLUMNS", "MATES_COLUMNS", "MATES_SUB", "COMBOS_RATE_TIP",
           "COMBOS_RATE_ALL",
           "REF_LABEL", "REF_SUB", "REF_ALL_COMBOS", "LEGENDS_EMPTY", "COMBOS_EMPTY_KNOWN", "COMBOS_EMPTY_NONE",
           "MATES_REF", "MATES_NAME_GAMES", "KEY_LABEL", "NO_LEGEND_PUSH", "RP_CLASS_FALLBACK",
           "legends_title", "combos_title", "mates_title", "card_heading", "peek_rows", "peek_foot_text",
           "needs_foot", "legend_row", "legend_cells", "legend_peek_cells", "legend_ref_cells", "legend_key",
           "legend_key_label", "no_legend_text", "has_no_legend", "legend_card", "legend_table_card",
           "combo_row", "combo_cells", "combo_ref_cells", "combo_rate_tip", "combo_empty", "combo_card",
           "combo_table_card", "mate_row", "mate_cells", "mate_games_text", "mate_ref_text", "mate_has_curve",
           "mate_curve_lines", "mates_card", "mates_table_card", "mates_empty_text", "legend_table_live",
           "combo_table_live", "teammate_table_live", "place_buckets_live"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from qt_feedback import _Themed
from qt_stats_small import CardHead, ComboCell, LegendCell, SpreadBar

ROW_H = 30
SEG_COLORS = {"p1": "#c8a05a", "p2": "#a8b0bc", "p3": "#7b8492", "p4": "#5a6270", "p5": "#454b56"}
CURVE_W = 90
CURVE_H = 20


# ---------- 通用：表头 + 行 ----------
class _Themed2(_Themed, QFrame):
    """带 `colors()` 的 QFrame（下面那些行、图例、表头都要用）。"""


class FootLink(QLabel):
    """`peek_foot` 那一句 —— 网页是 `<a class="peek-foot">查看完整表格 →</a>`（`_peek.html`），
    壳里原来是个光 QLabel（只写「共 N 个传奇」，点不动）。
    ⚠ 第 113 轮：数据页那四张卡要摆进 `.stats-grid`，「查看完整表格 →」这一声只能从这颗来
    （原来那一声响在网格里的 `StatCard` 上，两套卡各响一次、内容也是两套）。"""

    clicked = Signal()

    def __init__(self, text="", parent=None):
        QLabel.__init__(self, text, parent)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        #: ⚠ 第 114 轮：`tools/qt_complete.py` 报「B 假按钮：FootLink（无焦点、无 accessibleName）」——
        #: 网页那一颗是 `<a class="peek-foot">`（`_peek.html` 那个 `peek_foot`），`<a href>` 天生
        #: 能聚焦、读屏念得出来；壳里是个 `QLabel` 加了手型光标和 `mousePressEvent`，
        #: 键盘和读屏都摸不着。补三样：能聚焦、`accessibleName`、按空格/回车也走那一声
        #: （`QLabel` 默认 `focusPolicy` 是 NoFocus）
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("查看完整表格")
        self.setAccessibleDescription("打开这一栏的完整表格")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        QLabel.keyPressEvent(self, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        QLabel.mousePressEvent(self, event)


class HeadCell(_Themed2):
    """表头那一格（`<th>`）：右边对齐的那几列数字都靠右。"""

    def __init__(self, parent=None, text="", right=False):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        #: `style_stats.css:19` `.stats-table th, .stats-table td { padding: 11px 12px; text-align: left;
        #: white-space: nowrap; }` + `:20` 第一格 `padding-left: 0` + `:22` `thead th { padding-top: 0;
        #: font-weight: 500; font-size: 12px; color: var(--muted); }`
        self.setObjectName("evoTHeadCell")
        box = QHBoxLayout(self)
        box.setContentsMargins(6, 4, 6, 4)
        box.setSpacing(0)
        self.text = QLabel(text or "")
        self.text.setObjectName("evoTHeadText")
        self.text.setAlignment((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                               | Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.text, 1)
        self.right = bool(right)

    def label(self):
        return self.text.text()

    def set_text(self, text):
        self.text.setText(text or "")
        return self.text.text()

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class RowBar(_Themed2):
    """`legend_key` 那个图例：一排小方块 + 字（「名次分布：」那句在前）。"""

    def __init__(self, parent=None, buckets=None, label="", push_right=""):
        super().__init__(parent if isinstance(parent, QWidget) else None)
        #: `style_overview.css:85` `.legend-key { display: flex; flex-wrap: wrap; gap: 14px;
        #: margin-top: 24px; padding-top: 16px; border-top: 1px solid var(--border); color: var(--muted);
        #: font-size: 12px; }` + `:86` `.legend-key span { display: flex; align-items: center; gap: 6px; }`
        #: + `style_stats.css:47` `.legend-key .label { font-size: 12px; }`
        #: ⚠ 数值三处：格间 **14** / 上间距 **24** / 上内边距 **16** / 那条 1px 上边框 / 字 **12px**
        self.setObjectName("evoLegendKey")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 2)
        box.setSpacing(10)
        self.label = QLabel(label or "")
        self.label.setObjectName("evoLegendKeyLabel")
        box.addWidget(self.label, 0)
        self.label.setVisible(bool(label))
        self.items = []
        for item in legend_key(buckets):
            css, name = item["css"], item["label"]   # 同上：dict 列表，不是二元组
            chip = QFrame(self)
            #: `style_overview.css:86` `.legend-key span` 那一项：`gap: 6px`（小方块到字之间 6）
            chip.setObjectName("evoLegendChip")
            row = QHBoxLayout(chip)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            dot = QFrame(chip)
            #: `style_overview.css:87` `.legend-key i { width: 10px; height: 10px; border-radius: 2px;
            #: display: inline-block; }` —— **10×10、圆角 2**（`seg-p1..p4` 那四个色在 `:82`）
            dot.setObjectName("evoLegendDot")
            dot.setFixedSize(9, 9)
            dot._css = css
            row.addWidget(dot, 0)
            text = QLabel(name or "")
            text.setObjectName("evoLegendText")
            row.addWidget(text, 0)
            box.addWidget(chip, 0)
            self.items.append({"dot": dot, "text": text, "css": css})
        box.addStretch(1)
        self.push = QLabel(push_right or "")
        self.push.setObjectName("evoLegendPush")
        box.addWidget(self.push, 0)
        self.push.setVisible(bool(push_right))

    def count(self):
        return len(self.items)

    def set_key(self, buckets=None, label=None, push_right=None):
        if buckets is not None:
            for item in self.items:
                item["dot"].setParent(None)
                item["text"].setParent(None)
            self.items = []
            box = self.layout()
            for item in legend_key(buckets):
                css, name = item["css"], item["label"]   # `legend_key` 给的是 dict 列表；
                # 直接 `for css, name in …` 拆的是 **dict 的键** → 每个小方块的字都成了「label」
                chip = QFrame(self)
                chip.setObjectName("evoLegendChip")
                row = QHBoxLayout(chip)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(4)
                dot = QFrame(chip)
                dot.setObjectName("evoLegendDot")
                dot.setFixedSize(9, 9)
                dot._css = css
                row.addWidget(dot, 0)
                text = QLabel(name or "")
                text.setObjectName("evoLegendText")
                row.addWidget(text, 0)
                box.insertWidget(len(self.items), chip, 0)
                self.items.append({"dot": dot, "text": text, "css": css})
        if label is not None:
            self.label.setText(label or "")
            self.label.setVisible(bool(label))
        if push_right is not None:
            self.push.setText(push_right or "")
            self.push.setVisible(bool(push_right))
        return [item["css"] for item in self.items]

    def push_text(self):
        return self.push.text()

    def dot_color(self, css):
        return QColor(SEG_COLORS.get(css, "#5a6270"))

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.push.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for item in self.items:
            item["text"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            item["dot"].setStyleSheet(f"background: {SEG_COLORS.get(item['css'], '#5a6270')}; border-radius: 1px;")
        return self


# ---------- 传奇 ----------
class LegendCard(_Themed2):
    opened = Signal(str)  # 「查看完整表格 →」那一句（网页 `peek_foot` 那个 `<a>`）
    """`legends_card` 那栏（4 列）和 `legends_table` 那张（9 列 + 参照行）共用一个类，靠 `set_mode` 换。"""

    PEEK_COLUMNS = LEGENDS_PEEK_COLUMNS
    FULL_COLUMNS = LEGENDS_COLUMNS

    def __init__(self, parent=None, legends=None, everyone=None, buckets=None, no_legend=0, peek=None,
                 range_label="", mode="card"):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLegendsCard")
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(12, 12, 12, 12)
        self._box.setSpacing(8)
        self.head = CardHead(self, "h-legends", legends_title(range_label))
        self._box.addWidget(self.head)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoLegendsStack")
        self._box.addWidget(self.stack, 1)
        # 卡片那页：4 列。**表头和数据行共用一个 grid**（`TableGrid`，第 81 轮）——
        # 以前是 HeadRow 一层 + 每行一层 QHBoxLayout，四列各算各的宽，整张表串位
        card = QWidget()
        self.peek_head = TableGrid(self.PEEK_COLUMNS, (False, True, True, True),
                                   min_widths=(0, 60, 96, 88), stretch={0: 1, 2: 42}, host=card)
        self.peek_rows = []
        self.peek_box = card
        # 完整表格那页：9 列 + 参照行
        full = QWidget()
        full_box = QVBoxLayout(full)
        full_box.setContentsMargins(0, 0, 0, 0)
        full_box.setSpacing(4)
        self.full_head = HeadRow(full, self.FULL_COLUMNS, (False, True, True, True, True, True, True, True, True))
        full_box.addWidget(self.full_head)
        self.ref_row = None
        self.full_rows = []
        self.rows_box = full_box
        #: ⚠ 第 121 轮：九列那一页（`HeadRow` 532 宽）套进 `TableScroll` —— 不套的话这张卡的 min
        #: 是 556，`.stats-grid` 两列各 556 + gap → 整页 1164，`stats.png` 比窗宽还宽
        self.full_scroll = TableScroll(self, full)
        self.stack.addWidget(card)
        self.stack.addWidget(self.full_scroll)
        self.key = RowBar(self, buckets, "", "")
        self._box.addWidget(self.key)
        self.empty = QLabel(LEGENDS_EMPTY)
        #: `style_stats.css:46` `.stats-empty { padding: 28px; text-align: center; color: var(--muted);
        #: font-size: 13px; border: 1px dashed var(--dashed); border-radius: 6px; }`
        #: —— 内边距 **28**、居中、13px、**虚线** 1px 边框 + 圆角 6
        self.empty.setObjectName("evoTableEmpty")
        self._box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.foot = FootLink("")
        #: `style_stats.css:126` `.peek-foot { margin-top: auto; padding-top: 14px; display: flex;
        #: justify-content: flex-end; }` —— 上内边距 **14**、靠右（`margin-top: auto` = 那一支弹簧）
        self.foot.setObjectName("evoPeekFoot")
        self._box.addWidget(self.foot)
        # ⚠ 第 113 轮：网格四格里两张卡同高（`QGridLayout` 那一行取高的那张），
        # 矮的那张里内容全顶在**上面**、底下留白 —— 网页 `.stats-grid` 是
        # `align-items: stretch` + 内容从上往下排，卡片自己只有内容那么高。
        # 壳里没有那个「内容顶上去」的性质，最后补一根弹簧：foot 贴着表格，空的那截在下面
        self._box.addStretch(1)
        self.foot.setVisible(False)
        self.foot.clicked.connect(lambda _c=False: self.opened.emit("legends"))
        self.set_data(legends, everyone, buckets, no_legend, peek, range_label, mode)

    def mode(self):
        return self.stack.currentIndex()

    def count(self):
        return len(self.rows)

    def set_mode(self, mode):
        self.stack.setCurrentIndex(1 if mode == "table" else 0)
        return self.mode()

    def set_data(self, legends=None, everyone=None, buckets=None, no_legend=None, peek=None, range_label=None,
                 mode=None):
        got = legend_card(legends, peek if peek is not None else 8, buckets if buckets is not None else [],
                          range_label if range_label is not None else "")
        cells = legend_peek_cells(legends, peek if peek is not None else 8)
        full = legend_table_card(legends, everyone, buckets if buckets is not None else [],
                                 no_legend if no_legend is not None else 0,
                                 range_label if range_label is not None else "")
        self.head.set_head(got["title"])
        self.set_mode(mode if mode is not None else self.mode_str)
        # 卡片那 4 列（那些行是 dict，控件在 parts 里）
        self.peek_head.clear_rows()
        self.peek_rows = []
        for one in cells:
            self.peek_rows.append(self.peek_head.add_row(self._peek_cells(one)))
        # 完整表格那 9 列（同样是 dict，row 才是控件）
        for one in self.full_rows:
            one["row"].setParent(None)
        if self.ref_row:
            self.ref_row["row"].setParent(None)
        self.ref_row = None
        self.full_rows = []
        if full.get("ref"):
            self.ref_row = self._build_ref_row(full["ref"])
            self.rows_box.insertWidget(1, self.ref_row["row"])  # dict 里那个 row 才是控件
        for one in full["rows"]:
            built = self._build_full_row(one)
            self.rows_box.addWidget(built["row"])
            self.full_rows.append(built)
        # 空串也要传（`"" if … else None` 会让那句清不掉）
        self.key.set_key(buckets if buckets is not None else [], None, full["no_legend"])
        self.empty.setVisible(not cells)
        self.foot.setText(got["foot"])
        self.foot.setVisible(bool(got["foot"]))
        self._data = got
        return got

    mode_str = "card"

    def _build_peek_row(self, one):
        """一行四个控件（塞进共用那个 grid）。留着给外面那些直接调 `_peek_cells` 的地方。"""
        return self._peek_cells(one)

    def _peek_cells(self, one):
        """卡片那 4 列：`{键: 控件}`，**键的顺序就是列的顺序**。

        ⚠ 以前返回的是一层 `QHBoxLayout` —— 那一行一个 layout，四列各算各的宽，整张表串位。
        """
        name = LegendCell(None, one["icon"], one["name"])
        name.setMinimumWidth(0)
        bar = SpreadBar(None, one["spread"], one["segments"])
        bar.setMinimumWidth(0)
        return {"name": name, "games": self._num(one["games"]), "bar": bar, "place": self._num(one["avg_place"])}

    def _build_full_row(self, one):
        row = RowFrame(self)
        grid = row.layout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        cells = {"name": LegendCell(None, one["icon"], one["name"])}
        grid.addWidget(cells["name"], 1)
        grid.addWidget(self._num(one["games"]), 0)
        cells["bar"] = SpreadBar(None, one["spread"], one["segments"])
        cells["bar"].setMinimumWidth(0)
        grid.addWidget(cells["bar"], 0)
        for key in ("win_rate", "top5", "avg_place", "avg_kills", "avg_damage"):
            grid.addWidget(self._num(one[key]), 0)
        rp = self._num(one["avg_rp"])
        rp._rp_class = one["rp_class"]
        grid.addWidget(rp, 0)
        cells["rp"] = rp
        return {"row": row, "cells": cells}

    def _build_ref_row(self, one):
        row = RowFrame(self)
        row.setObjectName("evoRefRow")
        grid = row.layout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        label = QFrame(row)
        label.setObjectName("evoRefLabel")
        box = QHBoxLayout(label)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        text = QLabel(REF_LABEL)
        text.setObjectName("evoRefText")
        box.addWidget(text, 0)
        sub = QLabel(REF_SUB)
        sub.setObjectName("evoRefSub")
        box.addWidget(sub, 0)
        grid.addWidget(label, 1)
        cells = {}
        grid.addWidget(self._num(one["games"]), 0)
        grid.addWidget(self._num(""), 0)  # 名次分布那格是空的
        for key in ("win_rate", "top5", "avg_place", "avg_kills", "avg_damage"):
            grid.addWidget(self._num(one[key]), 0)
        rp = self._num(one["avg_rp"])
        rp._rp_class = one["rp_class"]
        grid.addWidget(rp, 0)
        cells["rp"] = rp
        return {"row": row, "cells": cells, "text": text}

    def _num(self, text):
        label = QLabel(str(text if text is not None else "—"))
        label.setObjectName("evoNum")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label._rp_class = RP_CLASS_FALLBACK
        return label

    def apply_theme(self):
        colors = self.colors()
        self.head.apply_theme()
        self.key.apply_theme()
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.foot.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.peek_head.apply_theme()
        self.full_head.apply_theme()
        for cell in self.peek_rows:
            cell["name"].apply_theme()
            cell["bar"].apply_theme()
        for one in self.full_rows:
            for key, widget in one["cells"].items():
                widget.apply_theme() if hasattr(widget, "apply_theme") else None
            one["cells"]["rp"].setStyleSheet(self._rp_style(one["cells"]["rp"]._rp_class))
        if self.ref_row:
            for key, widget in self.ref_row["cells"].items():
                widget.apply_theme() if hasattr(widget, "apply_theme") else None
            self.ref_row["cells"]["rp"].setStyleSheet(self._rp_style(self.ref_row["cells"]["rp"]._rp_class))
        return self

    def _rp_style(self, rp_class):
        return {"good": "color: #7fb069;", "bad": "color: #d08a80;",
                "none": "color: #8a9099;"}.get(rp_class, "color: #8a9099;")


class RowFrame(QFrame):
    """一行（`<tr>`）：高 `ROW_H`，底下那条线。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoTableRow")
        self.setFixedHeight(ROW_H)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)


class TableGrid(QGridLayout):
    """表头 + **全部**数据行共用一个 `QGridLayout`，几列才对得齐（第 81 轮）。

    以前是 `HeadRow` 一层 `QHBoxLayout`、每一行**又**是一层独立的 `QHBoxLayout`
    （`LegendCard._peek_cells` 里那个），一张表 N+1 个 layout，**各自算自己的列宽**：
    「名次分布」那格文字长的行（「冠军 2 局，第 2–3 名 2 局，第 4–10 名 3 局，其余 1 局」）
    把 `SpreadBar` 撑宽、把左边的局数挤到左边去；`spread` 是空串的那些行 `SpreadBar` 宽 0，
    局数就落到中间那一列的位置上 —— 整张表看着像串了行。截图里探路者那个「6」
    出现在第 562 像素、名次分布反而是空的，就是这么来的。

    网页那边是一张 `<table class="stats-table peek-table">`（`_stats_legends.html:15`），
    浏览器天然把所有行的列对齐；壳里没有 table，**一个 layout 装全部行**就是那个效果。

    列宽照 `style_stats.css:85` 那条 `.peek-table .dist-col { width: 42%; min-width: 96px }`：
    第 0 列吃掉剩下的，名次分布那一列按 42 份比例分，两个数字列固定宽。

    行高还是 `ROW_H`；底下那条线以前是 `QFrame#evoTableRow` 的 `border-bottom`
    （`qt_theme.py:579`）—— 一个 1 px 的 `QFrame` 跨所有列放在这一行下面。
    """

    def __init__(self, columns=(), rights=(), min_widths=(), stretch=None, host=None):
        # ⚠ `QGridLayout.__init__` 不吃 parent（layout 不是 widget），要 `host.setLayout(this)`
        QGridLayout.__init__(self)
        self.setContentsMargins(0, 0, 0, 0)
        self.setHorizontalSpacing(8)
        self.setVerticalSpacing(0)
        self.cells = [HeadCell(host, name, bool(rights[index]) if index < len(rights) else False)
                      for index, name in enumerate(columns)]
        for col, cell in enumerate(self.cells):
            self.addWidget(cell, 0, col)
        for col, wide in enumerate(min_widths):
            if wide:
                self.setColumnMinimumWidth(col, int(wide))
        for col, ratio in (stretch or {}).items():
            self.setColumnStretch(col, ratio)
        if host is not None:
            host.setLayout(self)
        self.row = 1
        self._rows = []

    def names(self):
        return [cell.label() for cell in self.cells]

    def apply_theme(self):
        """表头那几个格子跟着换色。`LegendCard.apply_theme` 以前调的是 `HeadRow.apply_theme`。"""
        for cell in self.cells:
            cell.apply_theme()
        return self

    def row_count(self):
        """⚠ 不叫 `count` —— `QGridLayout.count()` 是 Qt 虚函数，`host.setLayout(self)`
        那一句话 Qt 立刻回头调它，那时 `_rows` 还没赋值（第 46 条坑的翻版）。"""
        return len(self._rows)

    def add_row(self, widgets):
        """一行：`widgets` 是 `{键: 控件}`，**键的顺序就是列的顺序**。返回那个 dict。"""
        keys = list(widgets)
        self.setRowMinimumHeight(self.row, ROW_H)  # 行高（不是 setColumnMinimumHeight）
        for col, key in enumerate(keys):
            self.addWidget(widgets[key], self.row, col, Qt.AlignmentFlag.AlignVCenter)
        line = QFrame(self.parentWidget())
        line.setObjectName("evoTableRow")
        line.setFixedHeight(1)
        line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.addWidget(line, self.row + 1, 0, 1, max(len(keys), 1))
        self._rows.append((dict(widgets), line))
        self.row += 2
        return widgets

    def clear_rows(self):
        """把数据行拆掉（表头留着）。`set_data` 每次重画前调。"""
        for widgets, line in self._rows:
            for widget in widgets.values():
                widget.setParent(None)
                widget.deleteLater()
            line.setParent(None)
            line.deleteLater()
        self._rows = []
        self.row = 1


class TableScroll(QScrollArea):
    """完整表格那一层外面这一层（第 121 轮 lead 拍 ①）。

    网页那边 `style_stats.css:78-79`：

    ```css
    .stats-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }
    .peek-card  { min-width: 0; }        /* ← 轨道压得到 0，表自己 min-content 溢出 */
    ```

    `minmax(0, 1fr)` + `min-width: 0` 是**浏览器独有**的：Qt 的 `QGridLayout` 格子 min 恒等于内容 min，
    `setColumnMinimumWidth(col, 0)` 也压不下去 → `LegendCard` 那张九列完整表的 532 把整页顶到
    `evoStatsBody` min 1164（`556 × 2 + gap`），抓图出来 `stats.png` 1172 宽 > 窗宽。
    套这一层以后**卡片自己的 min 变成 0 那一档**（标题 + 说明 + 卡片那页四列 ≈ 400），
    表在滚动区里横向溢出 —— 就是浏览器那个性质。

    ⚠ `setWidgetResizable(False)`：里面那一页保持 `sizeHint()`（九列 532），滚动区按它算滚动范围；
    `True` 的话表会被压到卡片那么宽、九列挤成一团。
    ⚠ 横向 `AsNeeded`（要就出，不常出）、竖向 `AlwaysOff`：整页一起滚（`.settings` 那一档同一条性质），卡里再套一根竖滚动条就两根了。
    ⚠ 透明那一档要 QSS：`QScrollArea#evoTableScroll, QWidget#evoTableScrollViewport
      { background: transparent; }`（铁律 7：透明容器不给 background 就一块白）"""

    def __init__(self, parent=None, inner=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoTableScroll")
        self.setViewportMargins(0, 0, 0, 0)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        #: 横向能伸（吃 `.stats-grid` 那一半），竖向按内容（整页一起滚）
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        view = self.viewport()
        view.setObjectName("evoTableScrollViewport")
        #: ⚠ 第 125 轮（根治，`qt_matches.py:334` 那两行的挪进来）：视口那一层拿里面那张表的
        #: `sizeHint()` 当**自己的下限** —— 九列那张 698 高的表塞进只有几百像素的卡片，
        #: `qt_squeeze` 比 `height()` 对 `sizeHint()` 就报「`evoTableScrollViewport ⊃ evoMatches` 溢出」
        #: （它比的是视口对页面，不是表对表）。视口给 `Ignored` + 下限 0：布局不看它的 sizeHint、
        #: **表的 sizeHint 一个数不变**（横条照出、表照滚），谁套谁都不用再打一遍这两行。
        #: ⚠ 两行都要：只 `Ignored` 不行 —— 那一档布局看的是 `minimumSizeHint()`（第 124 轮量的）
        view.setMinimumHeight(0)
        view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        if inner is not None:
            self.setWidget(inner)

    def set_inner_min_height(self, px):
        """调用方把里面那张表的**内容高**传进来（`qt_matches._fit_table` 那一档）。

        网页那边 `.table-wrap` 只有 `overflow-x: auto`（`style_base.css:503`）—— 20 局就是把卡
        撑到 20 行、**整页**一起滚。壳里那个下限得挂两个地方：

        - **滚动区**：`QScrollArea::sizeHint()` 不看里面那张表（视口 `Ignored` 之后更是 -1），
          只挂表的话外壳那一档算出来的卡高是 `sizeHint()` → 卡 102、滚动区 72、表 725
        - **视口**：视口 `Ignored` 之后 `minimumHeight()` 是 0，它拿到的是「滚动区高 − 横条高」。
          表 725、横条 8 → 视口 717 → `verticalScrollBar().maximum()` = **8**，那条竖条的 range
          是**横条自己挤掉的那 8 个像素**（第 129 轮量的：表 725 / 视口 717 / 滚动区 725 / 横 214 / 竖 8）。
          现在竖条 policy 是 `AlwaysOff`（121 轮定的「整页一起滚」）所以**不画**，
          哪天有人改成 `AsNeeded` 就冒出一条 8 像素的假条

        ⚠ **封顶治不了这个**：`setMaximumHeight(620)` 之后量出来跟没改一样（第 129 轮 A/B 实测
        ③ ① 一模一样的数）—— `minimumHeight()` 725 压过 `maximumHeight()` 620，Qt 取 min 那一档。
        要封顶得连着把这个下限一起摘"""

        self.setMinimumHeight(px)
        self.viewport().setMinimumHeight(px)


class HeadRow(_Themed2):
    """表头那一行：列名 + 靠右的那几个。

    ⚠ 只在**单独一页**上用（数据页那些卡片现在走 `TableGrid`：表头和数据行要在同一个
    layout 里列宽才对得齐）。`HeadRow` 自己是一层 `QHBoxLayout`，几格各算各的宽。
    """

    def __init__(self, parent=None, columns=(), rights=()):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoTableHeadRow")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.cells = []
        for index, name in enumerate(columns):
            cell = HeadCell(self, name, bool(rights[index]) if index < len(rights) else False)
            box.addWidget(cell, 0)
            self.cells.append(cell)

    def names(self):
        return [cell.label() for cell in self.cells]

    def apply_theme(self):
        for cell in self.cells:
            cell.apply_theme()
        return self


# ---------- 传奇组合 ----------
class ComboCard(_Themed2):
    opened = Signal(str)  # 「查看完整表格 →」那一句（网页 `peek_foot` 那个 `<a>`）
    """`combos_card` 那栏（组合 / 一起打 / 场均名次）和 `combos_table` 那张（+ 选取率 + 参照行）。"""

    def __init__(self, parent=None, combos=None, combo_all=None, min_games=2, peek=None, range_label="",
                 mode="card"):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        #: `style_stats.css:8` `.combos-table { min-width: 560px; }` + `:9` `thead th + th { width: 130px; }`
        #: + `:10` `.combo { display: inline-flex; flex-wrap: wrap; gap: 4px 18px; }`（一个组合三个传奇一行、
        #: 窄了换行：行 4 列 18）· `:122` `.combo-icons { gap: 10px; vertical-align: middle }` ·
        #: `:123` `.combo-name { font-size: 12px; font-weight: 400; }`
        self.setObjectName("evoCombosCard")
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(12, 12, 12, 12)
        self._box.setSpacing(8)
        self.head = CardHead(self, "h-combos", combos_title(range_label))
        self._box.addWidget(self.head)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoCombosStack")
        self._box.addWidget(self.stack, 1)
        # 两页都是 TableGrid（第 81 轮）：表头和数据行共用一个 layout，几列才对得齐
        self.page = QWidget()
        self.peek_head = TableGrid(COMBOS_PEEK_COLUMNS, (False, True, True),
                                   min_widths=(0, 72, 88), stretch={0: 1}, host=self.page)
        self.rows_box = self.page
        self.stack.addWidget(self.page)
        self.full_page = QWidget()
        self.full_head = TableGrid(COMBOS_COLUMNS, (False, True, True, True),
                                   min_widths=(0, 72, 88, 88), stretch={0: 1}, host=self.full_page)
        #: 同 `LegendCard`（这张只有四列、248 宽压不到 506 以下，套着是为了两张对称）
        self.full_scroll = TableScroll(self, self.full_page)
        self.stack.addWidget(self.full_scroll)
        self.rows = []
        self.full_rows = []
        self.ref_row = None
        self.empty = QLabel("")
        self.empty.setObjectName("evoTableEmpty")
        self.empty.setWordWrap(True)
        self._box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.foot = FootLink("")
        self.foot.setObjectName("evoPeekFoot")
        self._box.addWidget(self.foot)
        # ⚠ 第 113 轮：网格四格里两张卡同高（`QGridLayout` 那一行取高的那张），
        # 矮的那张里内容全顶在**上面**、底下留白 —— 网页 `.stats-grid` 是
        # `align-items: stretch` + 内容从上往下排，卡片自己只有内容那么高。
        # 壳里没有那个「内容顶上去」的性质，最后补一根弹簧：foot 贴着表格，空的那截在下面
        self._box.addStretch(1)
        self.foot.setVisible(False)
        self.foot.clicked.connect(lambda _c=False: self.opened.emit("combos"))
        self.set_data(combos, combo_all, min_games, peek, range_label, mode)

    def mode(self):
        return self.stack.currentIndex()

    def count(self):
        return len(self.rows)

    def rate_tip(self):
        return combo_rate_tip()

    def set_mode(self, mode):
        self.stack.setCurrentIndex(1 if mode == "table" else 0)
        return self.mode()

    def set_data(self, combos=None, combo_all=None, min_games=None, peek=None, range_label=None, mode=None):
        got = combo_card(combos, peek if peek is not None else 8, combo_all if combo_all else [],
                         min_games if min_games is not None else 2,
                         range_label if range_label is not None else "")
        full = combo_table_card(combos, combo_all if combo_all else [],
                                min_games if min_games is not None else 2,
                                range_label if range_label is not None else "")
        self.head.set_head(got["title"])
        self.set_mode(mode if mode is not None else "card")
        self.peek_head.clear_rows()
        self.full_head.clear_rows()
        self.rows = []
        for one in got["rows"]:
            self.rows.append(self._build_row(one, False))
        self.full_rows = []
        for one in full["rows"]:
            self.full_rows.append(self._build_row(one, True))
        self.ref_row = None
        if full.get("ref"):
            self.ref_row = self._build_ref_row(full["ref"])
        self.empty.setText(got["empty"])
        self.empty.setVisible(bool(got["empty"]))
        self.foot.setText(got["foot"])
        self.foot.setVisible(bool(got["foot"]))
        self._data = got
        return got

    def _build_row(self, one, full):
        """一行：四个控件塞进共用那个 grid。`full` 是完整表格页（多一列选取率）。"""
        grid = self.full_head if full else self.peek_head
        cells = ComboCell(None, one["legends"])
        cells.setMinimumWidth(0)
        widgets = {"combo": cells, "games": self._num(one["games"])}
        if full:
            rate = self._num(one["pick_rate"])
            rate.setToolTip(self.rate_tip())
            widgets["rate"] = rate
        widgets["place"] = self._num(one["avg_place"])
        grid.add_row(widgets)
        return {"row": None, "cells": cells, "grid": grid}

    def _build_ref_row(self, one):
        """「所有组合 参照」那一行：第一格是两个标签并排（QFrame 套一层），其余三格数字。

        ⚠ 参照行要排在**表头下面第一行**，所以先把 `row` 拨回 1，加完再往后让一格。
        """
        self.full_head.row = 1
        label = QFrame(self.full_page)
        label.setObjectName("evoRefLabel")
        box = QHBoxLayout(label)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        text = QLabel(one["label"])
        text.setObjectName("evoRefText")
        box.addWidget(text, 0)
        sub = QLabel(one["sub"])
        sub.setObjectName("evoRefSub")
        box.addWidget(sub, 0)
        self.full_head.add_row({"label": label, "games": self._num(one["games"]),
                                "rate": self._num(one["pick_rate"]), "place": self._num(one["avg_place"])})
        self.full_head.row += 1
        return {"row": None, "text": text}

    def _num(self, text):
        label = QLabel(str(text if text is not None else "—"))
        label.setObjectName("evoNum")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    def apply_theme(self):
        colors = self.colors()
        self.head.apply_theme()
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.foot.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.peek_head.apply_theme()
        self.full_head.apply_theme()
        for one in self.rows:
            one["cells"].apply_theme()
        return self


# ---------- 常一起玩的队友 ----------
class SparkCell(QWidget):
    """`spark_cell(m)` 那个小走势：一起打的那几局，RP 累计起来画一条线（5 格一档，读不到的跳过）。"""

    def __init__(self, parent=None, one=None):
        super().__init__(parent)
        self.setObjectName("evoSpark")
        self.setFixedWidth(CURVE_W)
        self.setFixedHeight(CURVE_H)
        self._steps = list((mate_row(one)).get("rp_steps") or [])

    def count(self):
        return len(self._steps)

    def has_curve(self):
        return mate_has_curve({"rp_steps": self._steps})

    def set_steps(self, steps):
        self._steps = list(steps or [])
        self.update()
        return self._steps

    def totals(self):
        return [one.get("total") for one in self._steps]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        steps = self._steps
        if len(steps) < 2:
            painter.end()
            return
        values = [float(one.get("total") or 0) for one in steps]
        low, high = min(values), max(values)
        span = (high - low) or 1.0
        width, height = float(self.width()), float(self.height())
        step = width / max(1, len(values) - 1)
        pen = QPen(QColor(127, 176, 105) if values[-1] >= values[0] else QColor(208, 138, 128))
        pen.setWidthF(1.2)
        painter.setPen(pen)
        for index in range(len(values) - 1):
            x0, y0 = index * step, height - (values[index] - low) / span * (height - 2) - 1
            x1, y1 = (index + 1) * step, height - (values[index + 1] - low) / span * (height - 2) - 1
            painter.drawLine(int(x0), int(y0), int(x1), int(y1))
        painter.end()


class MateRow(_Themed2):
    """队友那一行：名字 + 一起打几局 + 场均名次 + 走势。

    ⚠ 第 81 轮起它**不是布局容器**，只是那四个控件的工厂 —— `MateCard` 把 `cells()` 塞进
    共用的 `TableGrid`（表头和全部行在同一个 layout 里，四列才对得齐）。以前每行一个
    `QHBoxLayout`，走势那一列 90 px 固定、名字那列 stretch 1，各行的内容宽度不一样，
    三个数字列就一行一个位置。
    """

    def __init__(self, parent=None, one=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoTableRow")
        self.setFixedHeight(ROW_H)
        self._one = mate_row(one)
        self.name = QLabel(self._one.get("name") or "")
        self.name.setObjectName("evoMateName")
        #: ⚠ 第 123 轮：`:65` 那一行（`.stats-sub`「上次一起：…」）。`last` 空的时候整条藏着
        self.sub = QLabel((MATES_SUB + str(self._one.get("last") or "")) if self._one.get("last") else "")
        self.sub.setObjectName("evoMateSub")
        self.sub.setProperty("muted", True)
        #: `:64-65` 名字那一格里是**两行**（`.stats-name` + `.stats-sub`）—— 名字那一格
        #: 从 QLabel 换成一个竖排（`TableGrid.add_row:770` 那个 `addWidget` 吃任意 QWidget）
        self.cell = QWidget()
        self.cell.setObjectName("evoMateNameCell")
        _cell = QVBoxLayout(self.cell)
        _cell.setContentsMargins(0, 0, 0, 0)
        _cell.setSpacing(0)
        _cell.addWidget(self.name)
        _cell.addWidget(self.sub)
        self.sub.setVisible(bool(self._one.get("last")))
        self.games = QLabel(mate_games_text(one))
        self.games.setObjectName("evoNum")
        self.games.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.place = QLabel(self._one.get("avg_place") or "—")
        self.place.setObjectName("evoNum")
        self.place.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.spark = SparkCell(None, one)

    def cells(self):
        """那四个控件（键的顺序就是列的顺序，`TableGrid.add_row` 按这个排）。

        ⚠ 第 123 轮：`name` 那一格是**两行的竖排**（名字 + 「上次一起：…」），不是 QLabel"""
        return {"name": self.cell, "games": self.games, "place": self.place, "spark": self.spark}

    def sub_text(self):
        return self.sub.text()

    def label(self):
        return self.name.text()

    def games_text(self):
        return self.games.text()

    def set_row(self, one=None):
        self._one = mate_row(one)
        self.name.setText(self._one["name"])
        #: ⚠ 第 123 轮：换了数据那一行也得跟着刷（铁律 24）
        last = str(self._one.get("last") or "")
        self.sub.setText(MATES_SUB + last if last else "")
        self.sub.setVisible(bool(last))
        self.games.setText(mate_games_text(self._one))
        self.place.setText(self._one["avg_place"])
        self.spark.set_steps(self._one["rp_steps"])
        return self._one

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.games.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.place.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.sub.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class MateCard(_Themed2):
    opened = Signal(str)  # 「查看完整表格 →」那一句（网页 `peek_foot` 那个 `<a>`）
    """`mates_card` 那栏 + 那句 `peek_ref`（「所有对局：场均名次 N」）。"""

    def __init__(self, parent=None, mates=None, everyone=None, min_games=2, min_curve=5, peek=None,
                 range_label="", mode="card"):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoMatesCard")
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(12, 12, 12, 12)
        self._box.setSpacing(8)
        self.head = CardHead(self, "h-mates", mates_title(range_label))
        self._box.addWidget(self.head)
        self.rows = []
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoMatesStack")
        # 表头和全部行共用一个 grid（第 81 轮）：`TableGrid` 自己 `host.setLayout`，
        # 表头占第 0 行、数据行从第 1 行起
        host = QWidget()
        self.columns = TableGrid(MATES_COLUMNS, (False, True, True, False),
                                 min_widths=(0, 72, 72, 90), stretch={0: 1}, host=host)
        self.rows_box = host
        self.stack.addWidget(host)
        self.full_page = QWidget()  # 第二页得有自己的布局，不然 host.layout() 是 None
        self._box2 = QVBoxLayout(self.full_page)
        self._box2.setContentsMargins(0, 0, 0, 0)
        self._box2.setSpacing(2)
        self.stack.addWidget(self.full_page)
        self._box.addWidget(self.stack, 1)
        self.ref = QLabel("")
        self.ref.setObjectName("evoPeekRef")
        self._box.addWidget(self.ref)
        self.ref.setVisible(False)
        self.empty = QLabel("")
        self.empty.setObjectName("evoTableEmpty")
        self._box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.foot = FootLink("")
        self.foot.setObjectName("evoPeekFoot")
        self._box.addWidget(self.foot)
        # ⚠ 第 113 轮：网格四格里两张卡同高（`QGridLayout` 那一行取高的那张），
        # 矮的那张里内容全顶在**上面**、底下留白 —— 网页 `.stats-grid` 是
        # `align-items: stretch` + 内容从上往下排，卡片自己只有内容那么高。
        # 壳里没有那个「内容顶上去」的性质，最后补一根弹簧：foot 贴着表格，空的那截在下面
        self._box.addStretch(1)
        self.foot.setVisible(False)
        self.foot.clicked.connect(lambda _c=False: self.opened.emit("mates"))
        self.set_data(mates, everyone, min_games, min_curve, peek, range_label, mode)

    def mode(self):
        return self.stack.currentIndex()

    def count(self):
        return len(self.rows)

    def ref_text(self):
        return self.ref.text()

    def curve_count(self):
        return len((self._data or {}).get("curves") or [])

    def set_mode(self, mode):
        self.stack.setCurrentIndex(1 if mode == "table" else 0)
        return self.mode()

    def set_data(self, mates=None, everyone=None, min_games=None, min_curve=None, peek=None, range_label=None,
                 mode=None):
        got = mates_card(mates, peek if peek is not None else 8, everyone if everyone else {},
                         min_games if min_games is not None else 2, min_curve if min_curve is not None else 5,
                         range_label if range_label is not None else "")
        self.head.set_head(got["title"])
        self.set_mode(mode if mode is not None else "card")
        self.columns.clear_rows()
        self.rows = []
        for one in got["rows"]:
            row = MateRow(self.rows_box, one)
            self.columns.add_row(row.cells())
            self.rows.append(row)
        self.ref.setText(got["ref"])
        self.ref.setVisible(bool(got["ref"]))
        self.empty.setText(mates_empty_text(got["min_games"]) if not got["rows"] else "")
        self.empty.setVisible(not got["rows"])
        self.foot.setText(got["foot"])
        self.foot.setVisible(bool(got["foot"]))
        self._data = got
        return got

    def apply_theme(self):
        colors = self.colors()
        self.head.apply_theme()
        self.columns.apply_theme()
        self.ref.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.foot.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for row in self.rows:
            row.apply_theme()
        return self


# ---------- 装一起 ----------
def stats_tables_kd(legends=None, combos=None, mates=None, everyone=None, buckets=None, peek=8):
    """三张表摞一列（数据页那一栏的样子）。"""
    host = QWidget()
    box = QVBoxLayout(host)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(8)
    cards = {"legends": LegendCard(host, legends, everyone, buckets, 0, peek),
             "combos": ComboCard(host, combos, None, 2, peek),
             "mates": MateCard(host, mates, everyone, 2, 5, peek)}
    for card in cards.values():
        box.addWidget(card)
    host._cards = cards
    return host


def attach_stats_tables(page, legends=None, combos=None, mates=None, everyone=None, buckets=None, peek=8):
    host = stats_tables_kd(legends, combos, mates, everyone, buckets, peek)
    if isinstance(page, QWidget):
        page._stats_tables = host
    return host


__all__ += ["HeadCell", "RowBar", "RowFrame", "HeadRow", "LegendCard", "ComboCard", "SparkCell", "MateRow",
            "MateCard", "stats_tables_kd", "attach_stats_tables"]
