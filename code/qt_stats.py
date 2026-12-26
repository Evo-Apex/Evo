"""数据页（`stats.html`；阶段 4 第 11 个模板，2026-12-18 第 16 轮起）。

网页那边 `stats.html` 只有 101 行，因为它把活全外包给了 8 个子模板和 `panel_charts.py`：

1. `panel_stats.stats()` 是 Flask 路由，壳里没有请求也没有 `g`，所以取数自己拼一遍（`collect()`）——
   **只有一处是壳里自己的**：账号那一份网页走 `account_view()`（读 flask 的 `g` + session），
   壳里是 `qt_model.accounts_view(conn)` + `qt_model.account_shape(...)`（总览页那条老路）
2. `panel_charts.py` 那 8 个表函数**全是纯的**（没有 flask、没有 `db()`）：`mode_kd` / `teammate_table` /
   `legend_table` / `combo_table` / `weapon_table` / `group_numbers` / `curve_chart` / `map_table` 直接用
3. `panel_ranges.py` 也几乎全纯（只有 `picked_dates_redirect` 踩 `request`，壳里不需要——它是
   "网址带 from/to 时跳一次"）：`ranges_now` / `mode_scope` / `range_scope` / `MODES` 直接用
4. 六维图（`radar_card`）复用总览页那个 `qt_overview.RadarCard`

页面结构：卡片头（范围按钮 + 模式按钮 + 刷新）→ KD 数字卡 + 两条曲线 → 六维图 → 地图表 →
四张卡片 2×2（最常用武器 / 常一起玩的队友 / 传奇表现 / 传奇组合），每张先列 `PEEK_ROWS` 行。

运行：python tests/test_qt_stats.py
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QPushButton, QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)  # noqa: F401

import modes
import panel_charts
import panel_stats
import radar
import storage
from panel_ranges import MODES, UNKNOWN_MAP_FILTER, mode_scope, range_label, range_scope, ranges_now
from post_match import in_stats
from qt_filters import FilterSeg
from qt_overview import RadarCard, RangePick, StackedBar, _Themed
import qt_everyone
import qt_model
import qt_stats_small
import qt_stats_tables
import qt_theme

log = logging.getLogger("evo.qt_stats")

PEEK_ROWS = 5  # 每张卡片先列这么多行（panel_stats.PEEK_ROWS）
STATS_PARTS = ("weapons", "mates", "legends", "combos")  # 点卡片打开的那四张完整表格
DEFAULT_RANGE = "season"
CARD_GAP = 20


# ---------- 取数（panel_stats.stats() 的壳里那一份） ----------


def collect(conn, range_key=DEFAULT_RANGE, mode_key=None, part=None):
    """数据页「我的」那一页的数据。**和网页 `stats()` 同一套顺序**（`in_stats` 先滤掉开局就退的局）。

    `part` 是那四张完整表格（weapons / mates / legends / combos）；`None` 是卡片那页。
    网页那边按 part 少算几张表，壳里一次全算——四张表的输入都是 `in_range`，多算一遍不贵，
    而且点卡片进表格不用再取一次数。
    """
    accounts, account_id, names = qt_model.accounts_view(conn)
    account = qt_model.account_shape(accounts, account_id, names)
    rows = [r for r in storage.all_matches(conn, names, account_id=account_id) if in_stats(r)]
    in_range, rank_rows = mode_scope(rows, range_key, mode_key)
    rank_lobby = (range_scope(rows, storage.lobby_readings(conn, names, account_id=account_id), range_key)[2]
                  if mode_key in (None, modes.RANKED) else [])
    all_mates = storage.all_teammates(conn, names, account_id=account_id)
    mates = panel_charts.teammate_table(in_range, all_mates)
    legends, no_legend = panel_charts.legend_table(in_range)
    combos, combo_known = panel_charts.combo_table(in_range, all_mates)
    weapons, weapon_all = panel_charts.weapon_table(
        in_range, storage.all_weapon_holds(conn, names, account_id=account_id))
    show_maps = range_key == "season" and mode_key in (None, modes.RANKED)
    # 六维图只算排位局，选了匹配、外卡、其他时不画（网页那边同一个判断）
    all_accounts = bool(account["all"])
    if all_accounts or mode_key not in (None, modes.RANKED):
        card = {"state": "accounts"}
    else:
        rank = panel_charts.latest_rank(rank_rows, rank_lobby)
        card = radar.card(in_range, rank[0] if rank else None)
    return {
        "part": part,
        "range_key": range_key,
        "mode_key": mode_key,
        "range_label": range_label(range_key),
        "account": account,
        # 顶部那条黄提醒要几个（`panel_stats.py:133` 的 review_count）。网页那边是路由算好传进
        # `render_template`，壳里跟着 `collect()` 一起算 —— 反正 `names` / `account_id` 上面刚取过。
        "review_count": storage.count_review(conn, names, account_id=account_id),
        "total": len(rows),
        "in_range_count": len(in_range),
        "everyone": panel_charts.group_numbers(in_range),  # 参照：这个范围里的所有对局
        "kd": None if not in_range else panel_charts.mode_kd(in_range),
        #: ⚠ 第 130 轮：上游 `panel_stats.py:66 kd_columns(kd, mode_key)` 那一档 ——
        #: 没点模式按钮给 [排位, 匹配]、外卡局数 > 0 才追加外卡；点了某个模式给单那一列。
        #: `panel_stats.stats()` 是路由那边算好递进模板（`:131`），壳里跟着 `collect()` 一起算
        "kd_cols": panel_stats.kd_columns(None if not in_range else panel_charts.mode_kd(in_range), mode_key),
        "radar": card,
        "map_rows": panel_stats_map_table(in_range) if show_maps and not all_accounts else [],
        "unknown_map": UNKNOWN_MAP_FILTER,
        "mates": mates,
        "min_mate_games": panel_charts.MIN_MATE_GAMES,
        "legends": legends,
        "no_legend": no_legend,
        "buckets": panel_charts.PLACE_BUCKETS,
        "combos": combos,
        "combo_all": panel_charts.group_numbers(combo_known) if combo_known else None,
        "min_combo_games": panel_charts.MIN_COMBO_GAMES,
        "weapons": weapons,
        "weapon_all": weapon_all,
        # 大图（队友那一页上面那张）：网页是 stats.html 自己算好传进 curve_card 和 mates_card，
        # 壳里也在这儿算一次。**别在 table_mates 里算**——那函数每次渲染都跑，
        # 会把测试塞进来的 curve=None 又填回去
        "curve": None if not mates else panel_charts.curve_chart(mates, in_range, [m["key"] for m in mates]),
        "min_curve_games": panel_charts.MIN_CURVE_GAMES,
        "rows": in_range,
    }


def panel_stats_map_table(rows):
    """这个范围里各地图的场均数字（网页 `panel_stats.map_table`；它只用了 `mode_rows` 和 `group_numbers`，
    壳里自己写一份，免得为一个函数 import 整个 `panel_ranges` 的私有名字）。"""
    from panel_ranges import mode_rows

    groups = {}
    for row in mode_rows(rows, modes.RANKED):
        groups.setdefault(row["map"] or "", []).append(row)
    ordered = sorted(groups.items(), key=lambda group: (-len(group[1]), group[0]))
    return [{"name": name, **panel_charts.group_numbers(games)} for name, games in ordered]


def peek(rows, count=PEEK_ROWS):
    """卡片上先列这几行。"""
    return list(rows or [])[:count]


# ---------- KD 数字卡 + 两条曲线 ----------


# ---------- KD 那一节 ----------
# ⚠ 第 100 轮：这里原来有两个类 —— `KdCurve`（自绘一条曲线：面积 + 折线 + 最后一个点 + y 轴刻度）
# 和 `KdCard`（「K/D」标题 + 三格数字卡 全部/排位/匹配 + 上面两条曲线）。数据页 `StatsPage`
# 把它们摆进去了，可**网页那边数据页只有 `_stats_kd.html` 一块**：
# `stats.html:60` `{% if kd %}{% include "_stats_kd.html" %}`，那个 section 里
# `stats-kd-row` 摆 `kd_card(ranked)` + `kd_card(pubs)` **两列**，没有「全部」那一格、
# 没有红色曲线（红色那两条是 2026-12-07 需求 2 的上一版，模板后来换成两列 +
# `qt_stats_small.ChartBox` 那套蓝色手写 SVG）。
# 于是数据页 KD 摆了两块：上面那块 305 高、下面模板那块 526 高 —— 「排位 / 匹配分开看」
# 被顶到 y=608，1440×900 里只露出标题、说明和两张数字卡的顶（两条空灰条），
# 维护者看着就是「排位匹配分开看怎么是压缩的空间」。
# 两块都删，只留模板那一块（`qt_stats_small.KdSection`）。
# `qt_complete` 那一本账也跟着对：`KdCurve` 原来报「内联组件没挂上」1 个。


# ---------- 地图表（`_stats_maps.html` 那张） ----------


MAP_COLUMNS = (("地图", "name"), ("统计局数", "games"), ("场均 RP", "avg_rp"), ("前十率", "top10"),
               ("前五率", "top5"), ("场均伤害", "avg_damage"), ("场均击杀", "avg_kills"))
# 每一列的样本数看 `samples` 里哪一个（网页 `_stats_maps.html` 那个 `samples[sample] < m.games` 就补一行小字）
MAP_SAMPLE = {"avg_rp": "rp", "top10": "placement", "top5": "placement",
              "avg_damage": "damage", "avg_kills": "kills"}
MAP_ROW_H = 34


#: ⚠ 第 117 轮 `_stats_maps.html:4` / `:35` 那两个 `.stats-empty`
MAPS_EMPTY_ACCOUNT = "切换到一个游戏账号后查看地图表现"
MAPS_EMPTY_NONE = "本赛季还没有可统计的排位对局"
#: `_stats_mates.html:31` 那个 `.stats-empty`。`{0}` 是设置里那个门槛
#: （`panel_charts.MIN_MATE_GAMES` / `min_mate_games`，`qt_stats.py:102` 那一处）
MATES_EMPTY = "这个范围里还没有一起打过 {0} 局以上的队友"
MATE_GAMES = 3
#: `_stats_mates.html:77` 那条 `.stats-note`（全页那张大表下面那一行）
MATES_HINT = "*将鼠标停在队友名字上可以看到ID"
#: `_radar.html:73` 那个 `<caption class="sr-only">`（`radar.compare` = 「前 5% 玩家」/「同段位」那种）
RADAR_CAPTION = "六维图的数字：你、{0}玩家的平均、前 5% 的玩家"
#: `stats_all.html:81` 那句（统计服务器还没按赛季汇总）
ALL_STALE = "统计服务器还没有按赛季汇总，过一会儿点右上角的刷新再试。"


class MapTable(_Themed, QFrame):
    """地图表现 · 本赛季排位（`_stats_maps.html` 那张 `.stats-table.maps-table`）。

    ⚠ 第 84 轮以前这里是一排自绘 `MapRow`：地图名画在 x=0、横条也画在 x=0，**名字压在条上**，
    标题叫「各地图」，右边一坨「5 局 · 场均名次 …」。网页那边根本不是条 —— 是一张**表**：
    七列（地图 / 统计局数 / 场均 RP / 前十率 / 前五率 / 场均伤害 / 场均击杀），
    地图名是个 `<a>`，点过去是「本赛季 · 排位 · 这张图」的战绩；某一项的样本数少于总局数时
    那个数字底下补一行小字（「12 局」那种）。第 84 轮九页真窗口截图才看出来 —— 控件数
    两版都差不多，`qt_audit` 数不出来。
    两版都差不多，`qt_audit` 数不出来。

    ⚠ 第 431 轮复查：`_stats_maps.html:28` 1 处 aria-hidden="true"——map-go 箭头格
    （每行最后那个 td 里的 peek-arrow svg，整格 aria-hidden）。壳里那批是 StatTable
    每行最后一格手搓 `›` 字形顶着——读屏只念地图名那格，箭头格天然不念（aria-hidden 等价）。
    """

    map_clicked = Signal(str)   # 地图名那一格（网页 `map-match-link`）

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoMapTable")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        head = QLabel("地图表现 · 本赛季排位")
        head.setObjectName("evoCardHead")
        box.addWidget(head)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(0)
        self.grid.setColumnStretch(0, 1)
        #: 表头那七格留着引用：`:4` / `:35` 那两档要把整张 `<table>` 收起来
        #: （网页那边整个 `<table>` 都在 `{% elif %}` 里）。
        #: ⚠ `self.grid` 是 `QGridLayout`、**没有 `setVisible()`** —— 只能一格一格收
        self.heads = []
        for col, (name, _key) in enumerate(MAP_COLUMNS):
            cell = QLabel(name)
            cell.setObjectName("evoTHeadText")
            cell.setAlignment((Qt.AlignmentFlag.AlignRight if col else Qt.AlignmentFlag.AlignLeft)
                              | Qt.AlignmentFlag.AlignVCenter)
            #: ⚠ 第 370 轮复查：`_stats_maps.html:12` 统计局数 `aria-sort="descending"`
            #: ——网页读屏念「统计局数，降序排列」。壳里那一列 header 补 desc（sort 等价）
            if name == "统计局数":
                cell.setAccessibleDescription("统计局数，降序排列")
            self.grid.addWidget(cell, 0, col)
            self.heads.append(cell)
            # ⚠ 第 113 轮：原来只有 `setColumnStretch(0, 1)` —— 地图名那一列吃掉全部富余，
            # 六个数字列各 74 像素挤在最右边（抓图上 5 / +300 / 100% / 80% / 1,735 全贴在一起，
            # 「地图」那一列右边空着 500 多像素）。网页 `.maps-table` 是张 `<table>`，
            # 列宽按内容分、整张铺满 → 六个数字列各摊一份
            self.grid.setColumnMinimumWidth(col, 0 if col == 0 else 96)
            self.grid.setColumnStretch(col, 0 if col == 0 else 1)
        box.addLayout(self.grid)
        #: ⚠ 第 117 轮：`_stats_maps.html:3-35` 那个 `{% if %}/{% elif %}/{% else %}` 三档，
        #: 壳里原来**只有中间那一档**（有数据就画表），另两档各一句空态：
        #: - `:4` `account_view.all` → 「切换到一个游戏账号后查看地图表现」
        #: - `:35` `map_rows` 空 → 「本赛季还没有可统计的排位对局」
        #: 两张卡（`:2` 那个 `.card-head`）都还在，只有中间那块换
        self.empty = QLabel(MAPS_EMPTY_ACCOUNT)
        self.empty.setObjectName("evoRangeEmpty")
        self.empty.setProperty("muted", True)
        self.empty.setVisible(False)
        box.addWidget(self.empty)
        #: ⚠ `QGridLayout` **没有 `setVisible()`**（第 117 轮踩的）——
        #: 收起来是表头那七格一格一格收（`self.heads`），见 `set_rows()`
        box.addStretch(1)
        self._rows = []
        self._data = []

    def set_rows(self, rows, all_accounts=False):
        """重画那张表。`all_accounts=True` 是 `:4` 那一档（选的是「全部账号」）。"""
        self._data = list(rows or [])
        #: `:4` / `:35` 那两档：表头也收起来（网页那边整个 `<table>` 都在 `{% elif %}` 里）
        self.empty.setText(MAPS_EMPTY_ACCOUNT if all_accounts else MAPS_EMPTY_NONE)
        self.empty.setVisible(not self._data)
        for cell in self.heads:
            cell.setVisible(bool(self._data))
        while self._rows:
            for widget in self._rows.pop():
                self.grid.removeWidget(widget)
                widget.setParent(None)
                widget.deleteLater()
        for index, row in enumerate(self._data):
            line = index + 1
            cells = []
            for col, (_name, key) in enumerate(MAP_COLUMNS):
                widget = self._cell(row, key, col)
                cells.append(widget)
                self.grid.addWidget(widget, line, col)
                self.grid.setRowMinimumHeight(line, MAP_ROW_H)
            self._rows.append(cells)
        return self

    def _cell(self, row, key, col):
        games = int(row.get("games") or 0)
        if col == 0:
            cell = QLabel(row.get("name") or "地图未知")
            cell.setObjectName("evoMapLink")
            cell.setProperty("_evo_hand_cursor", True)
            cell.setCursor(Qt.CursorShape.PointingHandCursor)
            cell.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell.setToolTip(f"看「{row.get('name') or '地图未知'}」本赛季排位的战绩")
            #: ⚠ 第 188 轮：能点却只有 tooltip——读屏念 text 兜底（地图名）但不知道
            #: 「点一下会去哪」。tooltip 不念给读屏，accessibleDescription 才念
            cell.setAccessibleDescription(f"看「{row.get('name') or '地图未知'}」本赛季排位的战绩")
            cell.mousePressEvent = lambda event: self.map_clicked.emit(row.get("name") or "") or True
            return cell
        text = str(row.get(key) if row.get(key) is not None else "—")
        holder = QWidget()
        # ⚠ 第 113 轮：通用那条 `QWidget { background: $bg }`（`qt_theme.py:106`）落在**每一个**
        # QWidget 上 —— 这一格（数字 + 下面「N 局」那句小字）是个光 QWidget，
        # 于是六列各涂一块 $bg 的浅灰、浮在白色卡片上（列摊开以后特别明显）。
        # 挂个名字、进 QSS 那一串 transparent
        holder.setObjectName("evoMapCell")
        holder.setStyleSheet("background: transparent;")   # ⚠ 见 `qt_theme.py` 那一串：app 那张表上
        # 写了 `QWidget#evoMapCell { background: transparent }` 也没用（六列各一块 $bg 的浅灰浮在
        # 白卡片上），控件自己那一档才压得住 —— 和 `qt_overview.py` 里 `Sub`/`BarTrack` 那几处一样
        inner = QVBoxLayout(holder)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        num = QLabel(text)
        num.setObjectName("evoNum")
        # ⚠ 第 113 轮：数字那一格原来左对齐、表头那一行 `AlignRight` ——
        # 列窄的时候（74 像素）看不出，摊开以后（第 113 轮把六个数字列各摊一份）
        # 「统计局数」在列右边、下面的 5 在列左边，整张表看着像错开一列。
        # 网页那边 `.stats-table td.num.right { text-align: right }` + `th` 也跟着列走
        num.setAlignment((Qt.AlignmentFlag.AlignRight if key != "games" else Qt.AlignmentFlag.AlignRight)
                         | Qt.AlignmentFlag.AlignVCenter)
        inner.setAlignment(Qt.AlignmentFlag.AlignRight)
        if key == "avg_rp":
            num.setStyleSheet(f"color: {qt_theme.colors(self._theme)['good' if row.get('rp_class') == 'good' else 'text']};"
                              if row.get("rp_class") == "bad" else "")
        inner.addWidget(num)
        sample = (row.get("samples") or {}).get(MAP_SAMPLE.get(key, ""))
        if sample is not None and int(sample) < games:
            sub = QLabel(f"{sample} 局")
            sub.setObjectName("evoSub")
            inner.addWidget(sub)
        holder._num = num
        return holder

    def apply_theme(self):
        for row_cells in self._rows:
            for widget in row_cells:
                if hasattr(widget, "apply_theme"):
                    widget.apply_theme()


# ---------- 四张卡片（最常用武器 / 常一起玩的队友 / 传奇表现 / 传奇组合） ----------


PART_TITLES = {"weapons": "最常用武器", "mates": "常一起玩的队友", "legends": "传奇表现", "combos": "传奇组合"}
#: `_stats_weapons.html:27` 那个 `<div class="stats-empty">`（第 119 轮补：以前 `PART_EMPTY`
#: 只有 mates 那一条，武器那张卡空的时候落回 `:364` 那个「这个范围里还没有数据。」）
WEAPONS_EMPTY = "这个范围里还没有记下武器"
#: ⚠ 第 117 轮：四张卡片各自己一句空态（`_stats_mates.html:31` 那种带数字的照抄模板）
PART_EMPTY = {"weapons": WEAPONS_EMPTY, "mates": MATES_EMPTY.format(MATE_GAMES)}


class StatCard(_Themed, QFrame):
    """一张卡片：标题 + 先列 PEEK_ROWS 行 + 右下角"查看完整表格 →"（网页 `weapons_card` / `mates_card` /
    `legends_card` / `combos_card` 四张卡共用的那个骨架）。四张卡的区别只在**每一行长什么样**，
    所以行交给外面传的 `render` 画，卡片自己只管标题、几行、空态、点一下开哪张表。

    整张卡可点（网页那边是一个 `<a class="stat-card">` 包着）：`opened` 带的是 part。
    """

    opened = Signal(str)

    def __init__(self, part, render, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoStatCard")
        self.setProperty("card", True)
        self._part = part
        self._render = render
        self._count = 0
        self._theme = self._theme if hasattr(self, "_theme") else None
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)  # .stat-card { padding: 24px }
        box.setSpacing(16)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.head = QLabel(PART_TITLES.get(part, part))
        self.head.setObjectName("evoCardHead")
        head.addWidget(self.head)
        head.addStretch(1)
        self.note = QLabel("")
        self.note.setProperty("muted", True)
        head.addWidget(self.note)
        box.addLayout(head)
        self.list_box = QVBoxLayout()
        self.list_box.setContentsMargins(0, 0, 0, 0)
        self.list_box.setSpacing(14)
        box.addLayout(self.list_box, 1)
        #: ⚠ 第 117 轮：`_stats_mates.html:31` 那一档是**带数字**的一句
        #: 「这个范围里还没有一起打过 N 局以上的队友」（`min_mate_games`），
        #: 不是「这个范围里还没有数据。」
        self.empty = QLabel(PART_EMPTY.get(self._part, "这个范围里还没有数据。"))
        self.empty.setProperty("muted", True)
        box.addWidget(self.empty)
        self.empty.setVisible(False)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.open_btn = QPushButton("查看完整表格 →")
        self.open_btn.setObjectName("evoStatOpen")
        self.open_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.open_btn.setProperty("_evo_hand_cursor", True)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.clicked.connect(lambda _checked=False: self.opened.emit(self._part))
        foot.addWidget(self.open_btn)
        box.addLayout(foot)

    def set_rows(self, rows, note=""):
        """重画那几行。`rows` 空的时候显示那句空态、"查看完整表格"也收起来。"""
        self._count = len(rows or [])
        while self.list_box.count():
            item = self.list_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        rows = list(rows or [])
        self.empty.setVisible(not rows)
        self.open_btn.setVisible(bool(rows))
        self.note.setText(note)
        for row in rows:
            line = self._render(row, self)
            if line is not None:
                line.set_theme(self._theme) if hasattr(line, "set_theme") else None
                self.list_box.addWidget(line)
        self.apply_theme()

    def part(self):
        return self._part

    def row_count(self):
        return self._count

    def apply_theme(self):
        colors = self.colors()
        self.head.setStyleSheet(f"color: {colors['text']};")
        self.note.setStyleSheet(f"color: {colors['muted']};")
        self.empty.setStyleSheet(f"color: {colors['muted']};")
        self.open_btn.setStyleSheet(f"color: {colors['accent']}; border: none; background: transparent;")


class StatLine(_Themed, QWidget):
    """卡片里的一行：左边一段文字（可以带小横条或头像），右边几个数字。四张卡共用这个骨架，
    内容交给 `set_left` / `set_right` 塞进去的控件。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoStatLine")
        self.setMinimumHeight(34)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        self.left_box = QHBoxLayout()
        self.left_box.setContentsMargins(0, 0, 0, 0)
        self.left_box.setSpacing(10)
        box.addLayout(self.left_box, 1)
        self.right = QLabel("")
        self.right.setProperty("muted", True)
        self.right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.right)

    def add_left(self, widget):
        self.left_box.addWidget(widget)
        return widget

    def add_stretch(self):
        self.left_box.addStretch(1)

    def set_right(self, text):
        self.right.setText(text)
        return self

    def apply_theme(self):
        colors = self.colors()
        self.right.setStyleSheet(f"color: {colors['muted']};")
        for i in range(self.left_box.count()):
            item = self.left_box.itemAt(i)
            widget = item.widget()
            if widget is not None and hasattr(widget, "apply_theme"):
                widget.apply_theme()


class TextLabel(_Themed, QLabel):
    """一个会跟着主题变色的 QLabel（卡片行里那些名字）。"""

    def __init__(self, text="", head=False, parent=None):
        QLabel.__init__(self, text, parent)
        self._head = head

    def apply_theme(self):
        colors = self.colors()
        color = colors["text"] if self._head else colors["muted"]
        self.setStyleSheet(f"color: {color}; background: transparent;")


class BarTrack(_Themed, QWidget):
    """一条横条（武器占比、传奇名次分布之外的普通比例都用它）：底色 + 红条。"""

    def __init__(self, percent=0, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoBarTrack")
        self.setFixedHeight(8)  # 固定 8：setMinimumHeight 的话在 QHBoxLayout 里会被拉成一条粗柱子
        self._percent = max(0.0, min(100.0, float(percent or 0)))

    def set_percent(self, percent):
        self._percent = max(0.0, min(100.0, float(percent or 0)))
        #: ⚠ 第 250 轮：`_stats_cells.html:25` `role="img" aria-label="{{ spread }}"`
        #: ——网页读屏念「超过 X% 的玩家」这类图说明。壳里 BarTrack 是 painter 画的
        #: 横条，读屏看不见——补 accessibleDescription 报百分比
        self.setAccessibleDescription(f"{self._percent:.0f}%")
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = self.colors()
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["border"]))
        painter.drawRoundedRect(box, 4, 4)
        if self._percent > 0:
            fill = QRectF(box.left(), box.top(), box.width() * self._percent / 100.0, box.height())
            painter.setBrush(QColor(colors["accent"]))
            painter.drawRoundedRect(fill, 4, 4)

    def apply_theme(self):
        self.update()


# ⚠ 第 114 轮：这儿原来是一个 `AvatarIcon` 类（36 行：`set_name` / `paintEvent` / `apply_theme`，
# 画 `qt_theme.legend_pixmap` 那张头像、没有就画一个首字）。
# `tools/qt_complete.py` 一直报「A 内联组件没挂上：qt_stats.py:AvatarIcon」——
# 唯一两个用它的地方是 `render_legend()` / `render_combo()`，第 113 轮把网格四格改成
# `qt_stats_tables` 那三张卡以后**这两个 renderer 就没有消费者了**，于是那个类整个是死的。
# 而 `qt_stats_small.LegendAvatar` 是**同一个东西的完整版**（`legend_pixmap` + `letter()` 兜底
# + `set_icon()` 收路径），`qt_stats_small.LegendCell` 就是模板 `_stats_cells.html:11` 那个
# `legend_cell(icon, name)`（`<th><span class="legend-label">{{ legend_icon(icon) }}{{ name }}</span></th>`）。
# 所以：类删掉，两个 renderer 改用 `LegendCell` —— 一份实现、模板那一格、活的。


# ---------- 四张卡的行 ----------


def render_weapon(row, parent):
    """最常用武器：名字 + 横条（和拿得最久的那把比）+ 拿多久、占比、几局。"""
    line = StatLine(parent)
    line.add_left(TextLabel(row.get("name") or "", head=True, parent=line))
    bar = BarTrack(row.get("bar") or 0, parent=line)
    bar.setMinimumWidth(96)
    bar.setMaximumWidth(160)
    line.add_left(bar)
    line.add_stretch()
    line.set_right(f"{row.get('time')} · {row.get('share')} · {row.get('games')} 局")
    return line


def render_mate(row, parent):
    """常一起玩的队友：名字 + 一起几局、场均名次、RP 走势。

    ⚠ 第 117 轮：名字那一格挂 `:77` 那条 `.stats-note`「*将鼠标停在队友名字上可以看到ID」
    说的就是**这个 ID**（网页那边 `mate-name` 那个 `<a>` 的 `title` 是 `名字没读到　ID N`，
    `qt_detail.MATE_NAME_TIP` 第 112 轮抄过）—— 名字下面那行小字 + tooltip 都补上"""
    line = StatLine(parent)
    ident = str(row.get("id") or "").strip()
    tip = MATES_HINT if not ident else f"{MATES_HINT}\nID {ident}"
    label = TextLabel(row.get("name") or "（没读到名字）", head=True, parent=line)
    label.setToolTip(tip)
    label.setAccessibleName(tip)
    line.add_left(label)
    line.add_stretch()
    total = row.get("rp_total") or "—"
    line.set_right(f"{row.get('games')} 局 · 场均名次 {row.get('avg_place')} · 场均击杀 {row.get('avg_kills')}"
                   f" · RP {total}")
    line.setToolTip(f"最近一起打：{row.get('last') or '—'}")
    return line


def render_legend(row, parent):
    """传奇表现：头像 + 名字 + 名次分布那条分段横条 + 局数、场均名次。

    ⚠ 第 114 轮：那一格改成模板 `legend_cell(icon, name)`（`qt_stats_small.LegendCell`）。"""
    line = StatLine(parent)
    line.add_left(qt_stats_small.LegendCell(parent, row.get("icon") or "", row.get("name") or ""))
    from qt_overview import StackedBar

    stripe = StackedBar(parent=line)
    stripe.set_segments(row.get("segments") or ())
    stripe.setMinimumWidth(90)
    line.add_left(stripe)
    line.add_stretch()
    line.set_right(f"{row.get('games')} 局 · 场均名次 {row.get('avg_place')} · 场均伤害 {row.get('avg_damage')}")
    line.setToolTip(row.get("spread") or "")
    return line


def render_combo(row, parent):
    """传奇组合：三个头像（名字在悬停里）+ 局数、场均名次、选取率。"""
    line = StatLine(parent)
    legends = row.get("legends") or []
    for legend in legends[:3]:
        #: 第 114 轮：`AvatarIcon` → 模板 `_legend.html:12` 那个 `combo_icons`
        #: （`<span class="legend-label">{{ legend_icon(l.icon) }}{{ l.name }}</span>`）
        name = legend.get("name") if isinstance(legend, dict) else legend
        icon = legend.get("icon") if isinstance(legend, dict) else ""
        avatar = qt_stats_small.LegendCell(parent, icon or "", name or "")
        avatar.setToolTip(name or "")
        line.add_left(avatar)
    line.add_stretch()
    names = "、".join((l.get("name") if isinstance(l, dict) else str(l)) for l in legends[:3])
    line.set_right(f"{row.get('games')} 局 · 场均名次 {row.get('avg_place')} · 选取率 {row.get('pick_rate')}")
    line.setToolTip(names)
    return line


RENDERERS = {"weapons": render_weapon, "mates": render_mate, "legends": render_legend, "combos": render_combo}


# ---------- 页面 ----------


class StatsPage(_Themed, QWidget):
    """数据页（`stats.html`）：范围按钮 + 模式按钮 + 刷新 → KD 数字卡 → 六维图 → 地图表 → 四张卡片 2×2。
    最上面那三个 tab（我的 / 全体玩家 / 赛季）是这一页和 `EveryonePage` 共用的——网页那边是三个网址
    （`/stats`、`/stats?view=all`、`/seasons`），壳里靠 `tab_changed` 让外面那个 `StatsRoot` 换层。

    ⚠ 第 493 轮复查（P2 aria-label 面）：`_stats_tabs.html:5` 1 条 aria-label——看哪些数据
    （:5 nav seg → :691 tab_box.setAccessibleName 顶着）——壳侧 accessibleName 顶着，读屏念名字
    （aria-label 等价）。
    """

    stats_clicked = Signal(str)  # 点卡片进完整表格
    tab_changed = Signal(str)  # "mine" / "all" / "seasons"
    review_chosen = Signal()  # 顶部那条黄提醒点一下 → 去战绩页看待确认的局（第 80 轮）
    map_opened = Signal(str)  # 地图表现那张表里点一个地图名（网页 `map-match-link`，第 84 轮）

    def __init__(self, conn, parent=None, defer=True):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        self._range = DEFAULT_RANGE
        self._mode = None
        self._data = {}
        self._defer = defer
        self._loaded = not defer

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        # 两层：第 0 层是卡片那一页（KD / 六维图 / 地图 / 四张卡片），第 1..4 层是四张完整表格
        self.stack = QStackedWidget()
        self.stack.setObjectName("evoStack")
        shell.addWidget(self.stack, 1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("evoStatsBody")
        self.scroll.setWidget(body)
        self.stack.addWidget(self.scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[2])
        root.setSpacing(qt_theme.GAP)

        # ---------- 最上面那一行（网页 `stats.html:24` 那个 `.stats-top`）----------
        # ⚠ 第 85 轮：这一行原来是「标题 + 刷新 + 范围按钮 + 自选日期 + 摘要」五样挤一起，
        # 抓图上「数据」那个标题被压成 **14 px 宽**（两个字的竖条，截图上是个豆腐块），
        # 摘要和范围按钮互相盖。网页 `.stats-top` 只有两样：三个 tab + 刷新按钮
        # （`_stats_tabs.html` + `page_refresh`），**没有标题** ——「数据」两个字只在
        # `part` 那一支的 `back_link` 里出现。范围那一排属于下面 `.filters` 的「统计范围」，
        # 摘要在网页那边是每张卡自己的小字（`ranges[range_key]` 当 sub）
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        self.title = QLabel("数据")
        self.title.setObjectName("evoRecTitle")
        self.title.setVisible(False)   # 网页没有；留着给读屏和审计那个名字用
        top_row.addWidget(self.title)
        # 刷新（网页 _page_refresh.html 那个 icon-btn）：图标 + 点了转 8 帧，转着点不动
        self.refresh = QPushButton("")
        self.refresh.setObjectName("evoRefresh")
        self.refresh.setFixedSize(34, 34)
        self.refresh.setIconSize(qt_theme.spin_size())
        #: ⚠ 第 122 轮：`_page_refresh.html:4` 是 `aria-label="{{ label }}" title="刷新"` **两个属性** ——
        #: `title` 是**短的那个**（鼠标悬停「刷新」），`aria-label` 才是 `stats.html:31` 传进来的
        #: `page_refresh('刷新我的数据')`（读屏念的那句）。以前壳里把长的塞进了 tooltip →
        #: 悬停念一长串、读屏那边一个名字都没有（`qt_recordings.py:1427` `:1433` 那一对是对的）
        self.refresh.setToolTip("刷新")
        self.refresh.setAccessibleName("刷新我的数据")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.refresh.setProperty("_evo_hand_cursor", True)
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.clicked.connect(self._refresh_clicked)
        self._spin = qt_theme.refresh_frames(qt_theme.colors(self._theme)["text"])
        self._spin_frame = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.timeout.connect(self._spin_tick)
        #: ⚠ 第 511 轮：`FilterBar` 那边一直有这颗（`qt_filters.py:316`），数据页这份漏了——
        #: `set_busy` / `_refresh_clicked` 只写不读所以没人发现，直到 `apply_theme` 重画
        #: 转圈帧时第一次读它：`AttributeError` 把 `_Themed.set_theme` 的传色链拦腰打断
        #: （浅主题下按钮上的图标停在 init 那套 dark 帧，`:223` 那个 except 只接
        #: RuntimeError，第一枪在 singleShot 里被 Qt 的 excepthook 吞了）
        self._busy = False
        self._idle_icon()
        self.range_btns = {}
        self._group = QButtonGroup(self)

        # ---------- 三个 tab（我的 / 全体玩家 / 赛季；_stats_tabs.html 那三个链接） ----------
        self.tabs = {}
        tab_box = QWidget()
        tab_box.setObjectName("evoStatsTabs")
        #: ⚠ 第 205 轮：`_stats_tabs.html:5` 那个 nav 的 aria-label
        tab_box.setAccessibleName("看哪些数据")
        tab_row = QHBoxLayout(tab_box)
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(6)
        # ⚠ 第 85 轮：三颗 tab 各是 `setCheckable(True)` 的独立按钮，`QButtonGroup` 那个
        # `self._group` 是**范围**那一排用的 —— 探针点一遍：checked=[True, True, True]，
        # 三个一直全亮（网页 `_stats_tabs.html` 是三个 `<a>`，`aria-current="page"` 只有一个）。
        # 自己一个互斥组
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        for key, name in TABS:
            btn = QPushButton(name)
            btn.setObjectName("evoRange")
            btn.setCheckable(True)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.pick_tab(k))
            self._tab_group.addButton(btn)
            self.tabs[key] = btn
            tab_row.addWidget(btn)
        tab_row.addStretch(1)
        self.tabs["mine"].setChecked(True)
        top_row.addWidget(tab_box, 0)
        top_row.addWidget(self.refresh, 0)   # 刷新紧跟着 tab（网页 `.stats-top` 就这两个）
        top_row.addStretch(1)
        root.addLayout(top_row)

        # ---------- 统计范围（网页 `stats.html:40` 那个 `.filters`）----------
        #: ⚠ 第 121 轮：`style_base.css:479` `.filters { display: flex; flex-wrap: wrap; gap: 16px }`
        #: + `:481` `.filter { display: flex; flex-direction: column; gap: 6px }` —— **两格、每格竖排、
        #: 窄了折行**。以前壳里是一条 `QHBoxLayout` 从头排到尾（label + 五颗范围 + 自选 + label + 模式 seg），
        #: `QHBoxLayout` 不会折 → min = 一串加起来 = **1100**，整页 min 1164、`stats.png` 1172 宽 > 窗宽。
        #: （第 121 轮我以为是四格卡片 556×2 顶的 —— 数字撞巧了，量到 layout 那一层才看见是这一条）
        #: 现在照模板摆：两格 `.filter`（各是「label 上面 / 控件下面」），格间 16、格内 6，窄了折第二行
        box_range = QWidget()
        #: ⚠ 第 220 轮：`stats.html:52` 那个 `role="group" aria-label="统计范围"`
        #: （`.filter` 那格竖排的宿主）——网页 label 就是组名
        box_range.setObjectName("evoStatsRangeGroup")
        box_range.setAccessibleName("统计范围")
        range_col = QVBoxLayout(box_range)
        range_col.setContentsMargins(0, 0, 0, 0)
        range_col.setSpacing(6)
        range_label = QLabel("统计范围")
        range_label.setObjectName("evoFilterLabel")   # ⚠ 第 85 轮：没给名字 → QSS 那条
        # `QLabel#evoFilterLabel { font-size: 13px }` 落不上，抓图上这一格被切成上下两半
        range_label.setProperty("muted", True)
        range_col.addWidget(range_label)
        range_row = QHBoxLayout()
        range_row.setContentsMargins(0, 0, 0, 0)
        range_row.setSpacing(10)
        range_box = QHBoxLayout()
        range_box.setSpacing(6)
        for key, name in ranges_now().items():
            btn = QPushButton(name)
            btn.setObjectName("evoRange")
            btn.setCheckable(True)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            #: ⚠ 第 121 轮：QSS 那条 `QPushButton#evoRange { min-width: 80px }` 五颗 = 400 像素，
            #: 加上自选日期 + 「共 N 局」那一格 → 筛选行 min 966、整页 1030，`stats.png` 顶到窗宽外面。
            #: 网页 `.seg a` 没有 min-width（`padding: 8px 14px` 撑到 70 左右）→ 六颗字宽那一档，
            #: 五颗省 80 像素，整页 998 上下，1064 的窗宽装得下
            btn.setMinimumWidth(64)
            btn.clicked.connect(lambda _checked=False, k=key: self.pick_range(k))
            self._group.addButton(btn)
            self.range_btns[key] = btn
            range_box.addWidget(btn, 0)
        range_row.addLayout(range_box, 0)
        self.range_pick = RangePick()
        self.range_pick.picked.connect(lambda first, last: self.pick_custom(first, last))
        range_row.addWidget(self.range_pick, 0)
        self.summary = QLabel("")
        self.summary.setProperty("muted", True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        #: ⚠ 「共 N 局」那句原来在筛选行的**第四列**（grid 里就多吃一列 + 一个 16 的间距 →
        #: 整行 min 1020、整页 1084）。搬进这一格最右边：弹簧在 grid 那一层（第 2 列 stretch 1），
        #: 这一行不加弹簧（加了 min 一样，摆位反而顶到中间）
        range_row.addWidget(self.summary, 0)
        range_col.addLayout(range_row)
        # 模式那一格（网页 `.filters` 里第二格，和统计范围并排）
        self.modes = FilterSeg(items=(("", "全部"),) + tuple(MODES.items()))  # MODES 是 dict（值 → 名字）
        self.modes.setObjectName("evoStatsModes")
        self.modes.picked.connect(self._mode_picked)
        mode_label = QLabel("模式")
        mode_label.setObjectName("evoFilterLabel")
        mode_label.setProperty("muted", True)
        box_mode = QWidget()
        #: ⚠ 第 220 轮：`stats.html:60` 那个 `role="group" aria-label="模式"`
        box_mode.setObjectName("evoStatsModeGroup")
        box_mode.setAccessibleName("模式")
        mode_col = QVBoxLayout(box_mode)
        mode_col.setContentsMargins(0, 0, 0, 0)
        mode_col.setSpacing(6)
        mode_col.addWidget(mode_label)
        mode_col.addWidget(self.modes)
        #: 三列：0 = 统计范围那格、1 = 模式那格、2 = 弹簧（summary 在 0 那一格里面靠右）
        self.filters = QGridLayout()
        self.filters.setContentsMargins(0, 0, 0, 0)
        self.filters.setHorizontalSpacing(16)   # `.filters { gap: 16px }`
        self.filters.setVerticalSpacing(10)
        self.filters.setColumnStretch(2, 1)
        self._mode_box = box_mode
        self.filters.addWidget(box_range, 0, 0)
        self.filters.addWidget(box_mode, 0, 1)
        root.addLayout(self.filters)
        #: 两格并排要这么宽（折行的门槛）。⚠ 第 123 轮从 `__init__` 一次性算改成
        #: `_reflow_filters` 里**每次现算**：这里是建的时候算一次，那会儿控件还没走完
        #: layout —— 真窗口 900 折、测试那一支不折（页面被前面几组 resize 过、
        #: `minimumSizeHint` 变了），同一个宽度两档结论不一样，测试就没法钉在某个窗宽上
        self._filters_range_box = box_range
        self._filters_wrapped = False


        # ---------- 空态 ----------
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

        self.range_empty = QLabel("")
        self.range_empty.setObjectName("evoRangeEmpty")
        self.range_empty.setProperty("card", True)
        self.range_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.range_empty)
        self.range_empty.setVisible(False)

        # ---------- 顶部提醒条 + KD 那一节（第 80 轮补的接线）----------
        # `qt_stats_small.attach_stats_small`（`_stats_banner.html` 13 行 + `_stats_kd.html` 43 行）
        # 第 36 轮就写好了，`docs/面板.md:1766` 把它记在「还差的」里 —— **缺的就是这一声**。
        # 它返回 {host, banner, section} 三样，这里按模板拆开摆：
        #   `stats.html:23` review_banner 在最上面（三个 tab 之前）
        #   `stats.html:60` `_stats_kd.html` 在地图之前（下面 `kd_card` 那一支）
        # 所以不用它那个 host，直接把 banner 和 section 分别塞进去。
        self._banner = qt_stats_small.ReviewBanner(self)
        self._banner.clicked.connect(lambda _c=None: self.review_chosen.emit())
        root.insertWidget(0, self._banner)   # ⚠ 第 85 轮：原来 addWidget 在筛选后面 —— 抓图上
        # 那条「N 局待确认」横幅压在模式那一排上面（网页 `stats.html:23` 在 `.stats-top` 之前）
        self._kd_section = qt_stats_small.KdSection(self)
        # ---------- 内容 ----------
        # ⚠ 第 100 轮：这里原来还有一块 `self.kd_card = KdCard()`（「K/D」那个标题、
        # 三格数字卡 全部/排位/匹配、下面两条**红色**曲线）。网页那边数据页只有
        # `_stats_kd.html` 一块 —— `stats.html:60` `{% if kd %}{% include %}`，
        # 那个 section 里 `stats-kd-row` 摆 `kd_card(ranked)` + `kd_card(pubs)` **两列**，
        # 没有「全部」那一格、没有红色曲线那两条（红色那个是三格的旧版移植，
        # 2026-12-07 需求 2 的上一版，模板后来换成两列了）。
        # 于是数据页 **KD 摆了两块**：上面那块 305 高、下面那块 526 高 ——
        # 「排位 / 匹配分开看」被顶到 y=608，1440×900 的窗口里只露出标题、说明和
        # 两张数字卡的顶（两个空灰条），维护者看着就是「怎么是压缩的空间」。
        # 删掉多的一块，`KdCurve` / `KdCard` 两个类一起删（见文件上面那段说明）。
        root.addWidget(self._kd_section)
        #: ⚠ **第 120 轮**：`stats.html:62` 是 `radar_card(radar, 'big', ranges[range_key])` ——
        #: 数据页这张是 **big** 那一支（图 + 右边那张数字表、标题带范围、锁住时多 `:31` 那句、
        #: 头右边是 meta 不是「详细 →」）。以前这里光写 `RadarCard()`，默认 small ——
        #: **数据页挂的是总览页那张小图**（`:9` `:12` `:31` `:68` `:73-88` 五处全错）
        self.radar = RadarCard(size="big")
        root.addWidget(self.radar)
        self.maps = MapTable()
        self.maps.map_clicked.connect(self.map_opened.emit)
        #: ⚠ 第 123 轮：`_stats_maps.html:8` 那张七列表包在 `<div class="table-wrap">` 里，
        #: `style_base.css:503` `.table-wrap { overflow-x: auto; }` —— **模板本来就有横向溢出那一档**
        #: （`.maps-table` 自己没 `min-width`，七列 nowrap → 浏览器把表撑出去、外面出横条）。
        #: 壳里 `MapTable` 直接摆进 `root` → 七列的 672 变成整页最宽那件（窗宽再压就轮到它）。
        #: 套上 `TableScroll`（第 121 轮那个，`qt_stats_tables.py`）就是浏览器那一档
        #: ⚠ objectName 用 `TableScroll` 自带那个 `evoTableScroll`，**不要另起 `evoMapScroll`** ——
        #: `qt_qss` 表 1（「有名没按名字的规则」）上限是 0，另起一个名字就多一条（实测 +1 红）
        self.maps_scroll = qt_stats_tables.TableScroll(self, self.maps)
        root.addWidget(self.maps_scroll)
        # ⚠⚠ 第 113 轮：这四格原来摆的是**两套卡**。
        # 网页 `stats.html:66-78` 那个 `.stats-grid` 里是四个宏：`weapons_card` / `mates_card` /
        # `legends_card` / `combos_card` —— 四个都是 `<table class="stats-table peek-table">`，
        # 各带一行 `<thead>`（武器|占比 / 队友|一起打|场均名次 / 传奇|局数|名次分布|场均名次 /
        # 组合|局数|场均名次），最后一句 `peek_foot` 那个「查看完整表格 →」。
        # 壳里有两套：网格这一套是 `StatCard` + `RENDERERS`（一行行的 `StatLine`：头像 + 名字 +
        # 横条 + 右边一句话，没有 thead），下面还有一套 `qt_stats_tables.stats_tables_kd()`
        # 那三张 `LegendCard` / `ComboCard` / `MateCard`（第 36 轮那套，**才是模板那个表格样子**，
        # 带 thead 和名次分布那条图例）。两套都灌数据、两套都摆出来 → 抓图上「传奇表现」
        # 在页面上出现**两次**（一次是横条那一套、一次是表格那一套 + 图例）。
        # 改法：网格四格里放模板那一套（武器那格没有对应类，还是网格那一套 ——
        # `_stats_weapons.html:13-25` 那个两列表，横条那一套离得最近），
        # `stats_tables_kd()` 那个 host 只当数据源、**不进布局**，三张卡 reparent 到格子里；
        # 「查看完整表格 →」那一声从 `FootLink`（第 113 轮给 `qt_stats_tables` 加的那个能点的 QLabel）来
        self._tables = qt_stats_tables.stats_tables_kd()
        self.cards = {}
        grid = QGridLayout()
        grid.setSpacing(CARD_GAP)
        parts_order = ("weapons", "mates", "legends", "combos")
        for index, part in enumerate(parts_order):
            if part in self._tables._cards:
                card = self._tables._cards[part]
                card.opened.connect(self._open_part)
            else:
                card = StatCard(part, RENDERERS[part])
                card.opened.connect(self._open_part)
                self.cards[part] = card       # 网格那一套只有武器这一张（喂数据走 set_rows）
            grid.addWidget(card, index // 2, index % 2)
        self.grid_cards = {part: self._tables._cards.get(part) or self.cards.get(part)
                           for part in parts_order}
        root.addLayout(grid)
        root.addStretch(1)

        # 完整表格那一层：四张表各一页，和上面这个滚动区叠在同一个 QStackedWidget 里
        # （网页那边是四个网址 /stats/<part>，壳里没有网址，就用栈）
        self.parts = {}
        for part in STATS_PARTS:
            view = PartPage(part)
            view.back.connect(self._close_part)
            self.parts[part] = view
            self.stack.addWidget(view)

        default = self.range_btns.get(DEFAULT_RANGE)
        if default is not None:
            default.setChecked(True)  # 默认本赛季（网页 choose_range 那一档）
        if not defer:
            self.reload()

    # ---------- 刷新转圈（网页是 aria-busy 时直接 return） ----------
    def _idle_icon(self):
        self.refresh.setIcon(QIcon(self._spin[0] if self._spin else qt_theme.refresh_icon(
            qt_theme.colors(self._theme)["text"])))

    def set_busy(self, on):
        """转起来 / 停下来。"""
        self.refresh.setEnabled(not bool(on))
        if on:
            self._spin_frame = 0
            self.refresh.setIcon(QIcon(self._spin[0]))
            self._spin_timer.start(qt_theme.SPIN_MS)
        else:
            self._spin_timer.stop()
            self._idle_icon()

    def _spin_tick(self):
        self._spin_frame = (self._spin_frame + 1) % max(1, len(self._spin))
        self.refresh.setIcon(QIcon(self._spin[self._spin_frame]))

    def _refresh_clicked(self):
        self.reload()
        self.set_busy(False)

    # ---------- 卡片 ↔ 完整表格 ----------
    def _open_part(self, part):
        """点卡片下面那句「查看完整表格 →」：换到那张表那一层。"""
        view = self.parts.get(part)
        if view is None:
            return
        view.set_data(self._data)
        self.stack.setCurrentWidget(view)
        self.scroll.verticalScrollBar().setValue(0)
        self.stats_clicked.emit(part)

    def _close_part(self):
        """表格左上角「← 数据」：回卡片那一页。"""
        self.stack.setCurrentWidget(self.scroll)

    def pick_tab(self, key):
        """三个 tab（网页是三个网址）：勾跟着走 + 发信号让外面换层。"""
        btn = self.tabs.get(key)
        if btn is not None:
            btn.setChecked(True)
            #: ⚠ 第 350 轮复查：`_stats_tabs.html:6-8` aria-current="page"
            #: ——网页读屏念「当前页」。壳里 tab btn 补 accessibleDescription
            #: （current 等价，这条是复查；选中态由 setChecked 切）
            btn.setAccessibleDescription("当前页")
        for other, other_btn in self.tabs.items():
            if other != key:
                other_btn.setAccessibleDescription("")
        self.tab_changed.emit(key)

    def tab(self):
        for key, btn in self.tabs.items():
            if btn.isChecked():
                return key
        return "mine"

    def part_open(self):
        """现在在哪一层：None 是卡片页，其余是那张表的 part。"""
        current = self.stack.currentWidget()
        for part, view in self.parts.items():
            if current is view:
                return part
        return None

    def resizeEvent(self, event):
        """`.filters { flex-wrap: wrap }` 那一档：两格并排不够宽就把「模式」那格折到第二行。

        Qt Widgets 没有 flexbox，`QHBoxLayout` 也不会折 —— 只有这一条路（网页那边浏览器自己算）。
        """
        QWidget.resizeEvent(self, event)
        self._reflow_filters()

    def _reflow_filters(self):
        """并排 / 折行两档之间切（`flex-wrap: wrap`）。够宽就并排，不够就模式那格独占第二行。"""
        grid = getattr(self, "filters", None)
        #: ⚠ 认 `self._mode_box` 那个件、**不认 (0,1) 那一格** —— 折了以后 (0,1) 是空的，
        #: 拿格子去找就永远回不了并排那一档
        box = getattr(self, "_mode_box", None)
        if grid is None or box is None:
            return
        rbox = getattr(self, "_filters_range_box", None)
        if rbox is None:
            return
        #: 每次现算（第 123 轮）：`minimumSizeHint()` 跟着字号 / 按钮数变，`__init__` 那一趟算的不作数
        need = rbox.minimumSizeHint().width() + 16 + box.minimumSizeHint().width()
        avail = self.width() - self.contentsMargins().left() - self.contentsMargins().right() - 48
        wrapped = avail < need
        if wrapped == self._filters_wrapped:
            return
        self._filters_wrapped = wrapped
        grid.removeWidget(box)
        if wrapped:
            grid.addWidget(box, 1, 0, 1, 2)   # 第二行、跨两列（`.filters` 折行后独占一行）
        else:
            grid.addWidget(box, 0, 1)

    def showEvent(self, event):
        """第一次显示就取数（第 80 轮补的）。

        **以前没有这一支，`defer=True` 那一页谁都不喊 `reload()`**：
        `__init__` 末尾是 `if not defer: self.reload()`，`StatsRoot` 传的就是 `defer=True`；
        `EvoWindow._swap_in` 只 `_make_page` + `_wire` + `setCurrentWidget`；
        `StatsRoot.pick_tab` 那句是 `if hasattr(page, "reload") and getattr(page, "_loaded", True)`
        —— `_loaded` 是 False 时**正好不调**。`range_btns` 那三个按钮用 `setChecked(True)`
        （不发 clicked）把默认档勾上，也没有信号发出去。

        于是从侧边栏点「数据」进来，「我的」那一层是空的：只有标题、范围按钮、四个空卡片，
        要再点一下范围按钮才出数。隔壁 `EveryonePage` 没这个毛病，是因为它 `__init__` 末尾
        有 `for seg in (self.ranges, self.modes, self.tiers): seg.pick(seg.key())`，
        `pick` 会发 `picked` → `_range_picked` → `reload()`。

        放在 `showEvent` 而不是 `__init__`：`defer=True` 的全部意义就是「别在 `_make_page`
        那一帧算数」——数据页要扫全库算四张表 + 六维图 + 地图，塞进 `_swap_in` 就把切页那一帧堵住了。
        """
        QWidget.showEvent(self, event)
        if not self._loaded:
            self.reload()

    # ---------- 取数和重画 ----------
    def reload(self):
        if self._conn is None:
            return
        self._data = collect(self._conn, self._range, self._mode)
        self._loaded = True
        self.set_data(self._data)

    def set_data(self, data):
        self._data = data
        total = data.get("total") or 0
        count = data.get("in_range_count") or 0
        self.title.setText("数据")
        self.summary.setText(f"{data.get('range_label', '')} · {count} 局" if count else "还没有对局")
        self.empty_card.setVisible(total == 0)
        no_range = total > 0 and count == 0
        self.range_empty.setVisible(no_range)
        if no_range:
            self.range_empty.setText(f"{data.get('range_label', '')}这个范围里还没有对局。")
        # 用数判断、不读 isVisible()：这一份在 __init__ 里跑（页面还没 show），
        # 没显示的控件 isVisible() 一律 False，照着它算就全"该显示"了
        body_shown = total > 0 and not no_range
        # ⚠ 第 100 轮：KD 那一节和地图表原来不在这一圈里 —— 网页 `stats.html:57`
        # 是 `{% if not in_range_count %}` 空态卡 `{% elif not part %}` KD 节 / 雷达 / 地图 / 网格
        # （注释写着「不摆一排空卡片，只说清楚」），壳里只收了雷达和三张表，
        # 于是空库那一页空态卡下面还挂着「排位 / 匹配分开看」的标题 + 说明（76 像素高、
        # 两列都隐了、里面什么都没有）
        # ⚠ 第 113 轮：四格换成 `grid_cards`（`cards` 里只剩武器）
        for widget in (self.radar, self._kd_section, self.maps_scroll, *self.grid_cards.values()):
            widget.setVisible(body_shown)
        #: `:7` 那个标题尾巴（`ranges[range_key]`）跟着范围走 —— 网页是路由那边传进宏的
        self.radar.set_card(data.get("radar"), range_label=data.get("range_label"))
        # KD 那一节（排位 / 匹配分开看）+ 三张表（第 80 轮）：数据都是 collect() 那一份带出来的。
        # ⚠ 第 100 轮：原来这里两次 `set_kd`（上面一行 `kd_card.set_data`、下面一行给 section），
        # 删掉多那块 KdCard 以后只剩一次
        self._banner.set_count(data.get("review_count") or 0)
        self._kd_section.set_kd(data.get("kd"), kd_cols=data.get("kd_cols"))
        # 三张表（`LegendCard` / `ComboCard` / `MateCard` 的 `set_data`，第 36 轮那套）：
        # `everyone` / `buckets` / `min_*_games` 都是 `collect()` 那一份带出来的，不用另取
        cards = self._tables._cards
        cards["legends"].set_data(legends=data.get("legends") or [], everyone=data.get("everyone"),
                                  buckets=data.get("buckets"), no_legend=data.get("no_legend") or 0,
                                  peek=8, range_label=data.get("range_label"), mode=self._mode)
        cards["combos"].set_data(combos=data.get("combos") or [], combo_all=data.get("combo_all"),
                                 min_games=data.get("min_combo_games"), peek=8,
                                 range_label=data.get("range_label"), mode=self._mode)
        cards["mates"].set_data(mates=data.get("mates") or [], everyone=data.get("everyone"),
                                min_games=data.get("min_mate_games"), min_curve=None, peek=8,
                                range_label=data.get("range_label"), mode=self._mode)
        rows = data.get("map_rows") or []
        #: ⚠ 隐的是**滚动区**那一层（`self.maps` 在它里面，隐了里面那张表外面还挂着一圈空滚动区）
        self.maps_scroll.setVisible(bool(rows))
        if rows:
            self.maps.set_rows(rows)
        weapons = data.get("weapons") or []
        weapon_all = data.get("weapon_all") or {}
        self.cards["weapons"].set_rows(weapons, (f"共 {weapon_all.get('time')} · {weapon_all.get('games')} 局"
                                                 if weapon_all else ""))
        # ⚠ 第 113 轮：mates / legends / combos 这三格现在摆的是模板那一套（`qt_stats_tables`
        # 那三张卡，上面 `cards[...].set_data(...)` 已经灌过），网格那一套 `set_rows` 只剩武器
        # 表格那一层也重新填一遍：在表格里换了范围的话，回去还是那张表、但数据是新的
        open_part = self.part_open()
        for part, view in self.parts.items():
            view.set_data(data)
        if open_part is not None:
            self.stack.setCurrentWidget(self.parts[open_part])
        self.apply_theme()

    # ---------- 范围和模式 ----------
    def pick_range(self, key):
        self._range = key
        btn = self.range_btns.get(key)
        if btn is not None:
            btn.setChecked(True)
            #: ⚠ 第 351 轮复查：`stats_all.html:54` range `aria-current="true"`
            #: ——网页读屏念「当前」。壳里 range btn 补 accessibleDescription
            #: （current 等价，这条是复查；选中态由 setChecked 切）
            btn.setAccessibleDescription("当前")
        for other, other_btn in self.range_btns.items():
            if other != key:
                other_btn.setAccessibleDescription("")
        self.reload()

    def pick_custom(self, first, last):
        """自选日期（范围键就是 `2026-11-01~2026-12-03`，`custom_dates` 认它；总览页那条老路）。"""
        from datetime import datetime

        from panel_ranges import custom_key

        self._range = custom_key(datetime.strptime(first, "%Y-%m-%d"), datetime.strptime(last, "%Y-%m-%d"))
        for btn in self.range_btns.values():
            btn.setChecked(False)
        self.reload()

    def _mode_picked(self, key):
        self._mode = None if key == "" else key
        self.reload()

    def range_key(self):
        return self._range

    def mode_key(self):
        return self._mode

    def data(self):
        return self._data

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.summary.setStyleSheet(f"color: {colors['muted']};")
        self.range_empty.setStyleSheet(f"color: {colors['muted']}; background: {colors['card']}; "
                                       f"border: 1px solid {colors['border']}; border-radius: 10px; padding: 32px;")
        self._kd_section.apply_theme()
        self.radar.apply_theme()
        self.maps.apply_theme()
        for card in self.cards.values():
            card.apply_theme()
        #: ⚠ 第 511 轮：刷新那颗的转圈帧在 `__init__`（:683）用 `colors(self._theme)["text"]`
        #: 建完就再没人重画——浅色窗里画的是 dark 的 text `#ECEEF2`，白底上近乎隐形（浅主题
        #: 九页抓图量像素坐实）。`qt_filters.FilterBar.apply_theme:416` 同款修法
        if self._spin:
            self._spin = qt_theme.refresh_frames(qt_theme.colors(self._theme)["text"])
        if not self._busy:
            self._idle_icon()
# ---------- 四张完整表格（_stats_weapons / _mates / _legends / _combos 那四个 *_table 宏） ----------


class SparkCell(_Themed, QWidget):
    """队友那一格的小曲线（`_curves.html` 的 spark_cell）：左边一条累计 RP 的折线、右边一个数字。
    `add_sparks` 把坐标算好放在 `m["spark"]`（`w` / `h` / `line` / `zero` / `end`），这里只负责画。"""

    def __init__(self, spark=None, total="—", good="none", parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSparkCell")
        self.setMinimumHeight(24)
        self._spark = spark
        self._total = total
        self._good = good

    def set_data(self, spark, total="—", good="none"):
        self._spark = spark
        self._total = total
        self._good = good
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = self.colors()
        spark = self._spark
        width = min(96, max(40, self.width() - 76))
        height = self.height() - 6
        if spark and spark.get("line") and width > 20 and height > 8:
            span_w = max(1.0, float(spark.get("w") or 1))
            span_h = max(1.0, float(spark.get("h") or 1))
            sx, sy = width / span_w, height / span_h
            top = (self.height() - height) / 2
            pts = []
            for item in spark["line"].split():
                x, _, y = item.partition(",")
                pts.append((10 + float(x) * sx, top + float(y) * sy))
            zero = spark.get("zero")
            if zero is not None:
                painter.setPen(QPen(QColor(colors["border"]), 1, Qt.PenStyle.DashLine))
                painter.drawLine(10, int(top + float(zero) * sy), 10 + width, int(top + float(zero) * sy))
            if len(pts) >= 2:
                from PySide6.QtCore import QPointF

                painter.setPen(QPen(QColor(colors["accent"]), 1.5))
                for start, end in zip(pts, pts[1:]):
                    painter.drawLine(QPointF(*start), QPointF(*end))
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QPen(QColor(colors["text"] if self._good != "bad" else colors["muted"])))
        painter.drawText(QRectF(self.width() - 64, 0, 64, self.height()),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._total)


class StatTable(QTableWidget):
    """网页那张 `.stats-table` 的壳里版：表头 + **第一行参照**（`.ref-row`：所有对局 / 合计）+ 若干行。

    几列是控件不是文字（武器的占比条、传奇的名次分布条、队友的小曲线），用 `setCellWidget` 塞进去——
    `QTableWidget` 的 `setCellWidget` 会把那一格盖住，正好就是网页那几格 `<td>` 里放 `<span class="share">` 的意思。
    """

    def __init__(self, parent=None):
        QTableWidget.__init__(self, parent)
        self.setObjectName("evoStatTable")
        self.setShowGrid(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setHighlightSections(False)

    def set_rows(self, headers, rows, ref=None, widgets=None, first_width=132):
        """`headers` 是列名；`ref` 是第一行参照（None 就不出）；`widgets` 是 `{(行号, 列号): 控件}`，
        行号从 0 数（有 ref 时参照行占第 0 行，所以数据行的行号要 +1）。"""
        self.clear()
        columns = len(headers)
        self.setColumnCount(columns)
        self.setHorizontalHeaderLabels(list(headers))
        count = len(rows) + (1 if ref is not None else 0)
        self.setRowCount(count)
        self.setRowHeight(0, 34)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        def put(row, col, text, align=right, ref_row=False):
            item = QTableWidgetItem("" if text is None else str(text))
            item.setTextAlignment(align)
            item.setBackground(QColor(qt_theme.colors(self._owner_theme())["inset"]) if ref_row
                               else QColor(qt_theme.colors(self._owner_theme())["card"]))
            self.setItem(row, col, item)

        if ref is not None:
            for col, text in enumerate(ref[:columns]):
                put(0, col, text, right if col else left, ref_row=True)
            self.setRowHeight(0, 40)
        for index, row in enumerate(rows):
            line = index + (1 if ref is not None else 0)
            self.setRowHeight(line, 36)
            cells = row if isinstance(row, (list, tuple)) else row.get("cells", ())
            for col, text in enumerate(cells[:columns]):
                put(line, col, text, right if col else left)
        for (row, col), widget in (widgets or {}).items():
            self.setCellWidget(row, col, widget)
        # 列宽：第一列定宽（ResizeToContents 在 9 列那张表里会把它压到 60 px，"所有对局 参照"折两行、
        # 传奇名字被 Qt 截成 "Bloodho…"、组合那格三个头像也折），第 1 列按内容，其余均分剩下的
        header = self.horizontalHeader()
        header.setMinimumSectionSize(56)
        for col in range(2, columns):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(0, first_width)

    def _owner_theme(self):
        page = self.parent()
        while page is not None and not hasattr(page, "_theme"):
            page = page.parent()
        return getattr(page, "_theme", qt_theme.DEFAULT_THEME)


class ShareBar(_Themed, QWidget):
    """占比那一格：底色横条 + 百分比数字（`share_bar` 那个宏）。

    ⚠ 第 432 轮复查：`_stats_cells.html:20` 1 处 aria-hidden="true"——share_bar 宏里
    那个底色横条 span（bar + share-fill 两层，整条 aria-hidden）。壳里那批就是本类
    painter 画的底色横条（paintEvent 手画，没有 accessibleName）——读屏只念旁边那个
    百分比 QLabel，横条天然不念（aria-hidden 等价，这条是复查）。
    """

    def __init__(self, percent=0, text="", parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoShareBar")
        self._percent = max(0.0, min(100.0, float(percent or 0)))
        self._text = text

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = qt_theme.colors(self._theme)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bar_w = max(40.0, box.width() - 44)
        track = QRectF(box.left(), box.center().y() - 4, bar_w, 8)  # QRectF 没有 center_y()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["border"]))
        painter.drawRoundedRect(track, 4, 4)
        if self._percent > 0:
            painter.setBrush(QColor(colors["accent"]))
            painter.drawRoundedRect(QRectF(track.left(), track.top(), bar_w * self._percent / 100.0, track.height()),
                                    4, 4)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QPen(QColor(colors["muted"])))
        painter.drawText(QRectF(box.left() + bar_w + 6, box.top(), 38, box.height()),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)


# 四张表的规格：列名、参照行怎么拼、数据行怎么拼、哪几列塞控件
def table_weapons(data):
    weapons = data.get("weapons") or []
    total = data.get("weapon_all") or {}
    headers = ["武器", "拿在手上", "占比", "局数"]
    ref = ["合计", total.get("time", "—"), "100%", str(total.get("games", "—"))] if total else None
    rows = [[w.get("name"), w.get("time"), "", str(w.get("games"))] for w in weapons]
    widgets = {(index + (1 if ref else 0), 2): ShareBar(w.get("bar") or 0, w.get("share") or "")
               for index, w in enumerate(weapons)}
    return headers, rows, ref, widgets, "", 132


def table_mates(data):
    mates = data.get("mates") or []
    every = data.get("everyone") or {}
    # 大图在 collect() 里算好（data["curve"]），这里只管表
    headers = ["队友", "一起打", "冠军", "场均名次", "场均 RP", "RP 走势"]
    ref = (["所有对局 参照", f"{every.get('games', 0)} 局", f"{every.get('wins', 0)} 次 {every.get('win_rate', '—')}",
            every.get("avg_place", "—"), every.get("avg_rp", "—"), ""] if every else None)
    rows = []
    widgets = {}
    for index, mate in enumerate(mates):
        line = index + (1 if ref else 0)
        rows.append([mate.get("name"), f"{mate.get('games')} 局",
                     f"{mate.get('wins')} 次 {mate.get('win_rate', '—')}", mate.get("avg_place"),
                     mate.get("avg_rp"), ""])
        widgets[(line, 5)] = SparkCell(mate.get("spark"), mate.get("rp_total") or "—", mate.get("rp_total_class"))
    note = "*一起打满 %d 局排位才画线；鼠标停在名字上看到 ID" % (data.get("min_curve_games") or 5)
    return headers, rows, ref, widgets, note, 148


def table_legends(data):
    legends = data.get("legends") or []
    every = data.get("everyone") or {}
    headers = ["传奇", "局数", "名次分布", "胜率", "前五率", "场均名次", "场均击杀", "场均伤害", "场均 RP"]
    ref = (["所有对局 参照", str(every.get("games", 0)), "", every.get("win_rate", "—"), every.get("top5", "—"),
            every.get("avg_place", "—"), every.get("avg_kills", "—"), every.get("avg_damage", "—"),
            every.get("avg_rp", "—")] if every else None)
    rows = []
    widgets = {}
    for index, legend in enumerate(legends):
        line = index + (1 if ref else 0)
        rows.append([legend.get("name"), str(legend.get("games")), "", legend.get("win_rate"), legend.get("top5"),
                     legend.get("avg_place"), legend.get("avg_kills"), legend.get("avg_damage"),
                     legend.get("avg_rp")])
        stripe = StackedBar()
        stripe.set_segments(legend.get("segments") or ())
        widgets[(line, 2)] = stripe
    no_legend = data.get("no_legend") or 0
    note = (f"名次分布：冠军 · 第 2–3 · 第 4–10 · 其余；另有 {no_legend} 局没认出传奇，没有算进来"
            if no_legend else "名次分布：冠军 · 第 2–3 · 第 4–10 · 其余")
    return headers, rows, ref, widgets, note, 168


def table_combos(data):
    combos = data.get("combos") or []
    all_known = data.get("combo_all") or {}
    headers = ["组合", "局数", "选取率", "场均名次"]
    ref = (["所有组合 参照", str(all_known.get("games", 0)), "100%", all_known.get("avg_place", "—")]
           if all_known else None)
    rows = []
    widgets = {}
    for index, combo in enumerate(combos):
        line = index + (1 if ref else 0)
        names = "、".join((l.get("name") if isinstance(l, dict) else str(l)) for l in (combo.get("legends") or []))
        rows.append([names, str(combo.get("games")), combo.get("pick_rate"), combo.get("avg_place")])
        widgets[(line, 0)] = ComboCell(combo.get("legends") or [], names)
    return headers, rows, ref, widgets, "", 220


class ComboCell(_Themed, QWidget):
    """组合那一格：三个头像（名字在悬停里）+ 名字。"""

    def __init__(self, legends, names="", parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoComboCell")
        self.setMinimumHeight(32)
        self._legends = legends
        self._names = names

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = qt_theme.colors(self._theme)
        side = min(24, self.height() - 6)
        x = 4.0
        for legend in (self._legends or [])[:3]:
            name = legend.get("name") if isinstance(legend, dict) else legend
            # ⚠ 第 81 轮：以前是 `icon_pixmap(icon, …)`，`icon` 是 `legends/wraith.svg` 那条
            # 路径 —— `icon_pixmap` 查的是 `nav.ICONS` 那 9 个导航图标的 SVG 片段，永远 None，
            # 三个头像全是灰圆。`qt_stats_small.ComboCell` 是同名不同类的另一个，两处都修了
            shot = qt_theme.legend_pixmap(name, colors["muted"], 20) if isinstance(legend, dict) else None
            box = QRectF(x, (self.height() - side) / 2, side, side)
            if shot is not None and not shot.isNull():
                painter.drawPixmap(box.toRect(), shot)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colors["border"]))
                painter.drawEllipse(box)
                font = painter.font()
                font.setPixelSize(11)
                painter.setFont(font)
                painter.setPen(QPen(QColor(colors["muted"])))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, (name or "？")[:1])
            x += side + 4
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QPen(QColor(colors["muted"])))
        # 全队传奇都认出的一局最多四个名字，220 px 那一列放不下 → 截断加省略号（网页那边 title 属性给全文）
        room = max(12.0, self.width() - x - 8)
        painter.drawText(QRectF(x + 6, 0, room, self.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(self._names, Qt.TextElideMode.ElideRight, int(room)))
        self.setToolTip(self._names)  # 和网页 title 那个属性一个意思


TABLE_SPECS = {"weapons": table_weapons, "mates": table_mates, "legends": table_legends, "combos": table_combos}


class PartPage(_Themed, QFrame):
    """完整表格那一页（网页 `/stats/<part>`）：左上角「← 数据」+ 标题 + 那张表 + 底下一句话。
    四张表共用这一页，表是哪一张由 `part` 定（`set_data` 的时候按 `TABLE_SPECS` 拼）。"""

    back = Signal()

    def __init__(self, part, parent=None):
        QFrame.__init__(self, parent)
        self._theme = self._theme if hasattr(self, "_theme") else None
        self.setObjectName("evoPartPage")
        self.setProperty("card", True)
        self._part = part
        self._data = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(16)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.back_btn = QPushButton("← 数据")
        self.back_btn.setObjectName("evoGhost")
        self.back_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.back_btn.setProperty("_evo_hand_cursor", True)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self.back.emit)
        head.addWidget(self.back_btn)
        self.title = QLabel(PART_TITLES.get(part, part))
        self.title.setObjectName("evoCardHead")
        head.addWidget(self.title)
        head.addStretch(1)
        self.meta = QLabel("")
        self.meta.setProperty("muted", True)
        head.addWidget(self.meta)
        box.addLayout(head)
        # 队友那一页上面那张大图（别的三张表没有）
        self.curve = CurveChart()
        self.curve.setVisible(False)
        box.addWidget(self.curve)
        self.table = StatTable()
        box.addWidget(self.table, 1)
        self.note = QLabel("")
        self.note.setObjectName("evoStatsNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.note.setVisible(False)
        self.empty = QLabel("这个范围里还没有数据。")
        self.empty.setObjectName("evoRangeEmpty")
        self.empty.setProperty("muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.empty)
        self.empty.setVisible(False)

    def part(self):
        return self._part

    def set_data(self, data):
        """按这一页那张表的规格拼行。表空的时候收掉表格、显示那句空话。"""
        self._data = data
        spec = TABLE_SPECS[self._part]
        headers, rows, ref, widgets, note, first_width = spec(data)
        self.table.set_rows(headers, rows, ref, widgets, first_width)
        # 队友那一页上面还有那张大图（前 5 个人一人一条线 + 灰色虚线平均）。
        # 整块永远在（网页 curve_card 是"有 chart 画线、没有就说那一句"），只有另外三张表才整块收起来
        if self._part == "mates":
            self.curve.setVisible(True)
            self.curve.set_chart(data.get("curve"), data.get("range_label", ""), data.get("min_curve_games") or 5)
        else:
            self.curve.setVisible(False)
        has = bool(rows)
        self.table.setVisible(has)
        self.empty.setVisible(not has)
        self.note.setText(note)
        self.note.setVisible(has and bool(note))
        self.title.setText(f"{PART_TITLES.get(self._part, self._part)} · {data.get('range_label', '')}")
        self.meta.setText(f"{len(rows)} 行 · {data.get('range_label', '')}")
        self.apply_theme()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.meta.setStyleSheet(f"color: {colors['muted']};")
        self.note.setStyleSheet(f"color: {colors['muted']};")
        self.empty.setStyleSheet(f"color: {colors['muted']};")


# ---------- 大图：和队友一起的 RP 走势（_curves.html 的 curve_card） ----------

# 五条线各一种颜色（网页是 .series-0 … .series-4 五个类）：跟着人走、不跟着排第几（curve_slots）
CURVE_COLORS = ("#FF5A5A", "#8EC0FF", "#7BD88F", "#F4D68A", "#C9A0FF")


class CurveKey(_Themed, QWidget):
    """大图上面那行图例：一条颜色块 + 名字 + 「N 局 · 累计 X」。"""

    def __init__(self, slot=0, name="", games=0, total="—", parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoCurveKey")
        self.setMinimumHeight(20)
        self._slot = slot
        self._name = name
        self._games = games
        self._total = total

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = self.colors()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(CURVE_COLORS[self._slot % len(CURVE_COLORS)]))
        painter.drawRoundedRect(QRectF(0.0, self.height() / 2 - 5, 10, 10), 2, 2)
        painter.setPen(QPen(QColor(colors["text"])))
        text = self._name
        width = painter.fontMetrics().horizontalAdvance(text) + 6
        painter.drawText(QRectF(14, 0, width, self.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        painter.setPen(QPen(QColor(colors["muted"])))
        painter.drawText(QRectF(14 + width, 0, max(40.0, self.width() - 14 - width), self.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         f"{self._games} 局 · 累计 {self._total}")


class CurveChart(_Themed, QFrame):
    """完整表格页（队友那张）上面那张大图（`panel_charts.curve_chart`）：
    横轴是一起打的第几局、纵轴是累计 RP（都从 0 开始），最多五条线；
    灰色虚线是参照——这个范围里所有排位局的场均 RP 一直打下去的样子。

    网页那边刻度、圆点、悬停那层是 HTML 盖在 SVG 上的（`curve_script` 那段 JS 做鼠标逐局看）；
    壳里全画在一个 `paintEvent` 里，悬停那一层还没做（第 19 轮）。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoCurveCard")
        self.setProperty("card", True)
        self._chart = None
        self._min_games = 5
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 20)
        box.setSpacing(12)
        self.title = QLabel("和队友一起的 RP 走势")
        self.title.setObjectName("evoCardHead")
        box.addWidget(self.title)
        self.keys = QHBoxLayout()
        self.keys.setSpacing(16)
        self.keys_box = QWidget()
        self.keys_box.setObjectName("evoCurveKey")  # 和 QSS 那条单数的对上（复数那个名没写进 QSS，黑条）
        self.keys_box.setLayout(self.keys)
        box.addWidget(self.keys_box)
        self.keys_box.setVisible(False)
        self.plot = CurvePlot()
        self.plot.set_theme(self._theme)
        box.addWidget(self.plot, 1)
        self.caption = QLabel("横轴：一起打的第几局（只算读到了 RP 的排位局）")
        self.caption.setObjectName("evoStatsNote")
        self.caption.setProperty("muted", True)
        box.addWidget(self.caption)
        self.empty = QLabel()
        self.empty.setObjectName("evoRangeEmpty")
        self.empty.setProperty("muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.setMinimumHeight(300)

    def set_chart(self, chart, range_label="", min_games=5):
        self._chart = chart
        self._min_games = min_games
        self.title.setText(f"和队友一起的 RP 走势 · {range_label}" if range_label else "和队友一起的 RP 走势")
        while self.keys.count():
            item = self.keys.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        for widget in (self.empty,):
            pass
        self.plot.set_chart(chart)
        if chart:
            self.empty.setVisible(False)
            self.keys_box.setVisible(True)
            for series in chart.get("series") or []:
                self.keys.addWidget(CurveKey(series.get("slot") or 0, series.get("name") or "",
                                             series.get("games") or 0, series.get("total") or "—"))
            if chart.get("ref"):
                self.keys.addStretch(1)
                right = CurveKey(0, "你的平均", 0, f"每局 {chart['ref'].get('avg', 0)}")
                self.keys.addWidget(right)
        else:
            self.empty.setText(f"这个范围里还没有和同一名队友一起打满 {min_games} 局排位")
            self.empty.setVisible(True)
            self.keys_box.setVisible(False)
        self.apply_theme()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.caption.setStyleSheet(f"color: {colors['muted']};")
        self.empty.setStyleSheet(f"color: {colors['muted']};")
        self.plot.set_theme(self._theme)


class CurvePlot(_Themed, QWidget):
    #: ⚠ 第 214 轮：`_curves.html:43` `.curve-tip`（aria-live="polite"）——
    #: 壳里提示框是 painter 画的，读屏看不见；hover 变了就把当前那份同步进
    #: accessibleDescription，聚焦的读屏能念出「第几局 + 各系列」。默认描述。
    _TIP_DEFAULT = "鼠标移到第几局看那局；←/→ 一局一局挪、Esc 收起提示框"
    """大图那一片：五边形坐标系 + 线 + 刻度文字，全画在这里。

    **悬停那一层**（第 140 轮补，`_curves.html:108-122`）：鼠标移到第几局就竖一条
    准线、每条线那颗点上圆点、旁边一个提示框（「一起打的第 N 局」+ 每人一行：
    累计、名字、「这局 X · 时间」）；靠左 55% 之后提示框翻到竖线左边（`:97` 那个
    `flip`）。数据是 chart dict 里现成的 `points`（`panel_charts.py:489` 那行注释
    写着就是给这一层留的）。←/→ 一局一局挪、Esc 收起（`:115-122`）。"""

    PAD = (10.0, 8.0, 34.0, 20.0)  # 左、上、右、下

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoCurvePlot")
        self._chart = None
        self._at = None
        self._tip_text = ""
        self.setMinimumHeight(240)
        #: 网页 `pointermove` 不按着也来——壳里就是 mouse tracking
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        #: ⚠ 第 188 轮：StrongFocus + 鼠标 + ←/→/Esc 键盘全有，aria 一个字没有——
        #: 读屏走到这里只念得出 objectName
        self.setAccessibleName("对局走势大图")
        self.setAccessibleDescription(CurvePlot._TIP_DEFAULT)

    def set_chart(self, chart):
        self._chart = chart
        self._at = None
        self.update()

    def _plot_box(self):
        return QRectF(self.rect()).adjusted(self.PAD[0], self.PAD[1], -self.PAD[2], -self.PAD[3])

    def _pick_at(self, x):
        """鼠标横坐标 → 第几局（`:108-111` 那个 `round((e.clientX - box.left) / box.width * data.n)`，
        夹到 1..n）。"""
        chart = self._chart
        n = int((chart or {}).get("n") or 0)
        if n < 1:
            return
        box = self._plot_box()
        frac = (float(x) - box.left()) / max(1.0, box.width())
        self._at = max(1, min(n, int(round(frac * n))))
        self.update()

    def _clear_at(self):
        self._at = None
        self.setAccessibleDescription(self._TIP_DEFAULT)
        self.update()

    def mouseMoveEvent(self, event):
        self._pick_at(event.position().x())

    def mousePressEvent(self, event):
        self._pick_at(event.position().x())

    def leaveEvent(self, event):
        #: `:112` 那个 `if (document.activeElement !== plot)`——壳里键盘也管得到，
        #: 焦点还在图上就不收（和网页一个意思）
        if self.focusWidget() is not self:
            self._clear_at()
        QWidget.leaveEvent(self, event)

    def keyPressEvent(self, event):
        """`:115-122`：←/→ 一局一局挪、Esc 收起。"""
        chart = self._chart or {}
        n = int(chart.get("n") or 0)
        if event.key() == Qt.Key.Key_Escape:
            self._clear_at()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and n >= 1:
            step = 1 if event.key() == Qt.Key.Key_Right else -1
            box = self._plot_box()
            self._pick_at(box.left() + box.width() * ((self._at or n) + step) / n)
            return
        QWidget.keyPressEvent(self, event)

    def _paint_hover(self, painter, colors, chart, box):
        """准线 + 圆点 + 提示框。"""
        at = self._at
        n = int(chart.get("n") or 0)
        if not at or n < 1:
            return
        left = box.left() + box.width() * at / n
        painter.setPen(QPen(QColor(colors["muted"]), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(left, box.top()), QPointF(left, box.bottom()))
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        rows = []
        for series in chart.get("series") or []:
            points = series.get("points") or []
            if at > len(points):
                continue                                   # `:93` 那条线到头了，不列
            p = points[at - 1]
            dot_y = box.top() + float(p[0]) / 100.0 * box.height()
            color = CURVE_COLORS[(series.get("slot") or 0) % len(CURVE_COLORS)]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(left, dot_y), 3, 3)
            rows.append((color, f"{p[1]}  {series.get('name') or ''}  这局 {p[2]} · {p[3]}"))
        if not rows:
            return
        head = f"一起打的第 {at} 局"
        #: ⚠ 第 214 轮：painter 那份 tip 同步给读屏（aria-live 的壳等价物）
        self._tip_text = head + "：" + "；".join(row[1] for row in rows)
        self.setAccessibleDescription(self._tip_text)
        fm = painter.fontMetrics()
        width = max(fm.horizontalAdvance(head), max(fm.horizontalAdvance(row[1]) for row in rows)) + 26
        height = 20 + 16 * len(rows) + 8
        flip = (left - box.left()) / max(1.0, box.width()) > 0.55      # `:97` 那个 flip
        tip_x = left - width - 10 if flip else left + 10
        tip_x = max(box.left(), min(tip_x, box.right() - width))
        tip_y = box.top() + 4
        painter.setPen(QPen(QColor(colors["border"]), 1))
        painter.setBrush(QColor(colors["card"]))
        painter.drawRoundedRect(QRectF(tip_x, tip_y, width, height), 6, 6)
        painter.setPen(QPen(QColor(colors["muted"])))
        painter.drawText(QRectF(tip_x + 8, tip_y + 4, width - 16, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, head)
        for index, (color, text) in enumerate(rows):
            row_y = tip_y + 22 + 16 * index
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(tip_x + 8, row_y + 4, 7, 7), 2, 2)
            painter.setPen(QPen(QColor(colors["text"])))
            painter.drawText(QRectF(tip_x + 20, row_y, width - 28, 14),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    def paintEvent(self, _event):
        painter = QPainter(self)
        colors = self.colors()
        chart = self._chart
        pad = self.PAD
        box = QRectF(self.rect()).adjusted(pad[0], pad[1], -pad[2], -pad[3])
        if not chart or box.width() < 40 or box.height() < 40:
            return
        span_w = max(1.0, float(chart.get("w") or 1))
        span_h = max(1.0, float(chart.get("h") or 1))
        sx, sy = box.width() / span_w, box.height() / span_h

        def point(x, y):
            return QPointF(box.left() + float(x) * sx, box.top() + float(y) * sy)

        # 网格：y 刻度那几条横线，0 那条粗一点
        for tick in chart.get("y_ticks") or []:
            y = box.top() + float(tick.get("y") or 0) * sy
            zero = bool(tick.get("zero"))
            # 0 那条实线、别的是虚线，但颜色一样（用 muted 画 0 线在深色主题下刺眼，像一根白杠）
            painter.setPen(QPen(QColor(colors["border"]), 1,
                                Qt.PenStyle.SolidLine if zero else Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            font = painter.font()
            font.setPixelSize(11)
            painter.setFont(font)
            painter.setPen(QPen(QColor(colors["muted"])))
            painter.drawText(QRectF(box.right() + 4, y - 8, 32, 16),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(tick.get("label", "")))
        # 灰色虚线：你的平均
        ref = chart.get("ref")
        if ref:
            painter.setPen(QPen(QColor(colors["muted"]), 1, Qt.PenStyle.DashLine))
            painter.drawLine(point(0, ref.get("y1") or 0), point(span_w, ref.get("y2") or 0))
        # 五条线
        for series in chart.get("series") or []:
            pts = []
            for item in (series.get("line") or "").split():
                x, _, y = item.partition(",")
                pts.append(point(x, y))
            if len(pts) < 2:
                continue
            color = CURVE_COLORS[(series.get("slot") or 0) % len(CURVE_COLORS)]
            pen = QPen(QColor(color), 1.8)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            for start, end in zip(pts, pts[1:]):
                painter.drawLine(start, end)
            # 线末那个圆点
            end = pts[-1]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(end, 3, 3)
        # x 刻度
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QPen(QColor(colors["muted"])))
        for tick in chart.get("x_ticks") or []:
            left = box.left() + box.width() * float(tick.get("left") or 0) / 100.0
            painter.drawText(QRectF(left - 12, box.bottom() + 3, 24, 14),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, str(tick.get("label", "")))
        #: 悬停那一层（第 140 轮）：准线 + 圆点 + 提示框，画在最上面
        self._paint_hover(painter, colors, chart, box)


# ---------- 「我的 / 全体玩家」（_stats_tabs.html + stats_all.html，数字在 global_stats.py） ----------

TABS = (("mine", "我的"), ("all", "全体玩家"), ("seasons", "赛季"))


def collect_everyone(conn, range_key="season", mode=None, tier="all"):
    """全体玩家那一份（`panel_stats.stats_everyone` 的壳里版）。
    `global_stats.page()` 是纯的（只 `storage.weapon_totals` 是纯的），所以这里也只差三样：
    开了匿名统计没（`allowed()`）、存着的汇总（`cached()`）、自己的那些局。
    没开或者还没下载过时 `view` 是 None，页面上是锁住的样子。"""
    import global_stats

    out = {"tab": "all", "range_key": range_key, "mode": mode, "tier": tier, "allowed": False,
           "cache": None, "stale": False, "view": None, "error": None,
           "ranges": dict(global_stats.RANGES), "modes": dict(global_stats.MODES),
           "tiers": list(global_stats.TIERS.items())}
    try:
        out["allowed"] = bool(global_stats.allowed())
    except Exception:  # telemetry 读不到配置时当没开
        out["allowed"] = False
    cache = global_stats.cached() if out["allowed"] else None
    out["cache"] = cache
    out["stale"] = bool(cache) and global_stats.stale(cache)
    if cache is None or conn is None:
        return out
    try:
        accounts, account_id, names = qt_model.accounts_view(conn)
        shape = qt_model.account_shape(accounts, account_id, names)
        names = shape.get("names") if not shape.get("all") else None
        account_id = None if shape.get("all") else shape.get("account_id")
        rows = storage.all_matches(conn, names, account_id=account_id)
        readings = storage.lobby_readings(conn, names, account_id=account_id)
        rank = panel_charts.latest_rank(rows, readings)
        from panel_common import LEGEND_ICONS

        out["view"] = global_stats.page(cache["summary"], rows, storage.all_teammates(conn, names, account_id=account_id),
                                        range_key, mode, tier, your_tier=rank[0] if rank else None,
                                        icons=LEGEND_ICONS,
                                        holds=storage.all_weapon_holds(conn, names, account_id=account_id))
    except Exception as exc:  # 汇总的形状对不上（服务器换了版本）时页面说一句，别整页崩
        out["error"] = str(exc)
    return out


class StatsRoot(_Themed, QWidget):
    """数据页最外面那一层：上面那三个 tab 换的是这一层。
    网页是三个网址（`/stats`、`/stats?view=all`、`/seasons`），壳里是三个控件叠在 `QStackedWidget` 里。
    「赛季」那一页还没搬（第 20 轮），先摆个占位。"""

    def __init__(self, conn, parent=None, panel_base=None, defer=True):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.stack = QStackedWidget()
        self.stack.setObjectName("evoStack")
        box.addWidget(self.stack, 1)
        self.mine = StatsPage(conn, parent=self, defer=True)
        # ⚠ 第 82 轮：以前这里是 `EveryonePage(conn, parent=self, defer=True)` —— `qt_stats.py`
        # 自己那个 300 行的单体。网页那边 2026-12-06 拆成了四个片段（`_stats_everyone.html` 小件 +
        # `_locked` + `_cards` + `_tables`），`qt_everyone.py` 就是照着那四份写的，11 个类，
        # 而且**除了它自己的测试没人 import**。换成它，网页的片段和壳里的类才一对一对上
        self.all = qt_everyone.attach_page(None)
        self.all._loaded = False   # 第一次进「全体玩家」才取数
        #: `seasons.html` 那一整页（161 行）。第 20 轮起在这儿摆着一张「还在搬」的占位卡，
        #: 第 114 轮换成 `qt_seasons.SeasonsPage`（1243 行、21 个类）。
        #: ⚠ `qt_seasons` 在模块级 import（它要 `qt_notices_small.SeasonImport`），
        #: `StatsRoot` 本来就在 `qt_stats` 里、不是启动那一支
        import qt_seasons

        self.seasons = qt_seasons.SeasonsPage(self._conn, parent=self, defer=False)
        self.stack.addWidget(self.mine)
        self.stack.addWidget(self.all)
        self.stack.addWidget(self.seasons)
        #: ⚠ 第 148 轮（PR #297 评审）：那排 tab 原来长在个人页（mine）的顶行里——
        #: 切到「全体玩家」或「赛季」，mine 一藏三个页签跟着藏，回也回不来。网页
        #: `_stats_tabs.html` 是三个模板各 include 一份、摆在 view 上面的共用条，
        #: 这里把 tab_box 从 mine 的布局挪到 root、摆在 stack 上面。
        tab_box = self.mine.tabs["mine"].parentWidget()
        if tab_box is not None:
            box.insertWidget(0, tab_box)
        self.mine.tab_changed.connect(self.pick_tab)
        # `qt_everyone.EveryonePage` 自己不收 conn，筛选和刷新都发信号出来，数据从这儿递进去
        self.all.filter_picked.connect(self._load_all)
        self.all.asked_refresh.connect(self._load_all)

    def apply_theme(self):
        """`_Themed.set_theme` 的末尾会调 `self.apply_theme()`（`qt_overview.py:228`）——
        StatsRoot 自己不画任何东西，底下三层（mine / all / seasons）全是 `_Themed`，
        `set_theme` 的 `findChildren` 那一圈已经把它们逐个传下去了。这个方法存在只为
        让那句话不炸：**第 511 轮**之前它不存在，`stats.page` 建好以后在别的页上一切
        深浅，`set_theme` 走到那句 `self.apply_theme()` 就是 `AttributeError`（平时没人
        撞上，因为切主题时多半正站在数据页上——而当前页那一支恰好被
        `qt_app._apply_actual` 的 `built is not page` 守卫让开了，两处正好互相掩盖）。"""

    def pick_tab(self, key):
        """换层。勾按钮用 setChecked（不发 clicked）——走 mine.pick_tab 会 emit tab_changed，
        这个信号正是自己接的那个，一来二去无限递归、栈直接溢出（0xC0000409，没有任何输出）。"""
        btn = self.mine.tabs.get(key)
        if btn is not None:
            btn.setChecked(True)
        self.stack.setCurrentIndex({"mine": 0, "all": 1, "seasons": 2}.get(key, 0))
        if key == "all" and not self.all._loaded:
            # 第一次进「全体玩家」才取数（网页是 `panel_stats.stats_everyone` 那个视图）
            self._load_all()
            self.all._loaded = True
            return
        page = self.stack.currentWidget()
        if hasattr(page, "reload") and getattr(page, "_loaded", True):
            page.reload()

    def _load_all(self, _what=None):
        """「全体玩家」那一层取数。`qt_everyone.EveryonePage` 是纯视图（不收 conn），
        数字走 `collect_everyone` → `global_stats.page()`，算好的 `view` 直接 `set_data`。"""
        got = self.all.filters()
        # 筛选条件的默认值走 `global_stats.choose()`（网页那边 `panel_stats` 那个路由就是它：
        # 模式默认排位、段位只在排位时有意义）。以前这里写 `got.get("mode") or None`，
        # `global_stats.page()` 拼出来的键是 `season.None.all` —— 一份 slice 都捞不着，
        # 六张表全空、颁奖台（`qt_everyone.Podium`）永远不建
        import global_stats

        range_key, mode, tier = global_stats.choose({"range": got.get("range"), "mode": got.get("mode"),
                                                     "tier": got.get("tier")})
        data = collect_everyone(self._conn, range_key=range_key, mode=mode, tier=tier)
        self.all.set_data(data.get("view") or {})
        return data

    def show_page(self, key):
        """外面（侧边栏那一下、导航那一下）直接切到某个 tab。"""
        self.pick_tab(key)
        self.stack.setCurrentIndex({"mine": 0, "all": 1, "seasons": 2}.get(key, 0))

    def everyone(self):
        """「全体玩家」那一层（`tools/qt_complete.py` 和测试要拿它数卡片的实例）。"""
        return self.all

    def tab(self):
        return self.mine.tab()


__all__ = ["PEEK_ROWS", "STATS_PARTS", "PART_TITLES", "collect", "panel_stats_map_table", "peek",
           # ⚠ 第 140 轮 ruff F822：`KdCard` 从这儿删了——类第 114 轮搬去
           # `qt_stats_small`（:885），名字留在 qt_stats 的 `__all__` 里是个空号
           "MapTable", "StatCard", "StatLine", "TextLabel", "BarTrack",  # `AvatarIcon` 同 `KdCard`：第 114 轮搬去 qt_stats_small，空号删掉
           "RENDERERS", "render_weapon", "render_mate", "render_legend", "render_combo", "StatsPage", "StatTable",
           "SparkCell", "ShareBar", "ComboCell", "PartPage", "TABLE_SPECS", "table_weapons", "table_mates",
           "table_legends", "table_combos", "CURVE_COLORS", "CurveKey", "CurveChart", "CurvePlot", "TABS",
           "collect_everyone", "StatsRoot"]
#: ⚠ 第 140 轮 ruff F822：`__all__` 里的 `KdCard` 删了——类第 114 轮搬去
#: `qt_stats_small`（:885），这个名字留在 qt_stats 的 `__all__` 里就是个空号
