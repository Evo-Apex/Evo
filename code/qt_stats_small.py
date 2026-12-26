# -*- coding: utf-8 -*-
"""数据页那四个小件（第 36 轮，阶段 4 收尾）。

四个模板 93 行：

- `_stats_cells.html` 29：表格里反复出现的小格（「我的」和「全体玩家」共用）—— 传奇头像 + 名字、
  全队三个头像、占比的横条（武器）、名次分布的小条。同样的几行在两个页面的卡片和完整表格里写了十来处，
  改样子只改这里一次
- `_stats_card.html` 8：卡片和完整表格共用的标题行（`card_head(heading_id, title, extra)`）
- `_stats_banner.html` 13：数据页顶部的提醒条（有对局识别结果不确定时 → 「去确认」）
- `_stats_kd.html` 43：排位 / 匹配分开看（2026-12-07 需求 2），数据来自 `panel_charts.mode_kd`

**KD 的口径**（`panel_charts._kd_numbers`，2026-12-07）：`storage` 没有 `deaths` 列，也不加列——照
`squad_card.py` 的做法，用「局数 − 冠军局数」当阵亡数（吃鸡那一局没死）。`KD = 击杀总和 ÷ 阵亡数`，
阵亡 0 时按击杀数算（不给无穷大），封顶 99，保留两位小数。分子分母都只从 `kd_rows()` 里出，和曲线共用
同一份清单，两处不会对不上。

`mode_kd(rows)` 出三份（`all` / `ranked` / `pubs`），每份 `{name, numbers, avg_damage, damage, kd}`；
`damage` / `kd` 那两个曲线是 `_series()` 那套手写 SVG 的 `{w, h, area, line, n, y_ticks, end}`。
"""

# ---------- 一、那几个名字 ----------
MODES = ("all", "ranked", "pubs")
#: ⚠ 第 130 轮：`panel_charts.KD_MODES` 上游加了外卡（`code/panel_charts.py:166`
#: `(modes.RANKED, modes.PUBS, modes.WILDCARD)`）→ KD 那一节现在**动态 1–3 列**。
#: 名字照 `code/modes.py:30` 那个 `"label": "外卡"`，不自己编
MODE_NAMES = {"all": "全部", "ranked": "排位", "pubs": "匹配", "wildcard": "外卡"}
KD_TITLE = "排位 / 匹配分开看"
#: ⚠ 第 130 轮：那一节最多摆几张卡（`ranked` / `pubs` / `wildcard`；`all` 不是一列）
KD_KEYS = ("ranked", "pubs", "wildcard")


def kd_title(names):
    """`_stats_kd.html:34-36` 那两条：多列「排位 / 匹配 / 外卡分开看」、单列「外卡 KD 与伤害」。"""
    got = [name for name in names if name]
    if len(got) > 1:
        #: ⚠ 第 140 轮：Jinja 那个 `~ '分开看'` 是**直接拼**（`:35` `join(' / ') ~ '分开看'`），
        #: 中间没有空格——壳里原来写了个带空格的「 分开看」，跟 `KD_TITLE` 常量和网页都差一格
        return " / ".join(got) + "分开看"
    return f"{got[0]} KD 与伤害" if got else KD_TITLE
KD_NOTE = "KD = 击杀总数 ÷ 阵亡数（吃鸡那局不算阵亡）；曲线按对局先后"
KD_LABELS = ("KD", "场均伤害")
BANNER_TEXT = "有 {count} 局识别结果不确定，需要你确认"
BANNER_STRONG = "去确认 →"
BANNER_REVIEW = "1"
CHART_DAMAGE = ("damage", "伤害曲线（每局）")
CHART_KD = ("kd", "KD 曲线（累计）")
CHARTS = (CHART_DAMAGE, CHART_KD)
CHART_EMPTY = "还没有能画的数据"
DASH = "—"
COMBO_SLOTS = 3


# ---------- 二、legend_cell / combo_cell ----------
def legend_cell(icon, name):
    """`legend_cell(icon, name)`：表格第一列，头像 + 名字。"""
    return {"icon": icon, "name": name or "", "label": f"{icon or ''}{name or ''}"}


def combo_cell(legends):
    """`combo_cell(legends)`：传奇组合那一格，三个头像（名字在悬停和读屏里）。"""
    got = list(legends or [])[:COMBO_SLOTS]
    return {"icons": [one.get("icon") if isinstance(one, dict) else one for one in got],
            "names": [one.get("name") if isinstance(one, dict) else "" for one in got],
            "count": len(got), "label": "、".join(one.get("name", "") for one in got if isinstance(one, dict))}


def legend_label_text(icon, name):
    return f"{icon or ''}{name or ''}"


# ---------- 三、share_bar / spread_bar ----------
def share_bar(width, text=""):
    """`share_bar(width, text)`：横向的占比条 + 百分比数字。"""
    value = max(0.0, min(100.0, float(width or 0)))
    return {"width": value, "text": text or "", "label": f"{text or ''} {value:.0f}%"}


def spread_text(spread):
    return str(spread or "")


def spread_segments(segments):
    """`spread_bar(spread, segments)`：`segments` 是 `[(css, width), …]`，颜色和宽度都算好了。"""
    out = []
    for css, width in (segments or []):
        out.append({"css": css, "width": max(0.0, min(100.0, float(width or 0))),
                    "label": f"{css} {float(width or 0):.0f}%"})
    return out


def spread_label(spread, segments):
    """那个 `role="img"` 的 `aria-label`（`spread` 本身就是一句话）。"""
    return spread_text(spread)


# ---------- 四、card_head ----------
def card_head(heading_id, title, extra=None):
    """`card_head(heading_id, title, extra)`：两个字段之间是「· 范围」的写法，调用时连在一起传。"""
    return {"id": heading_id or "", "title": title or "", "extra": extra or "",
            "text": f"{title or ''}{extra or ''}"}


def card_head_text(title, extra=None):
    return f"{title or ''}{extra or ''}"


# ---------- 五、review_banner ----------
def review_banner(count):
    """`review_banner(count)`：没有待确认的局时什么都不画（回 `None`）。"""
    got = int(count or 0)
    if not got:
        return None
    return {"count": got, "text": BANNER_TEXT.format(count=got), "strong": BANNER_STRONG,
            "link": f"/matches?review={BANNER_REVIEW}"}


def banner_text(count):
    return BANNER_TEXT.format(count=int(count or 0))


# ---------- 六、KD 那一节 ----------
def kd_numbers_text(numbers):
    """数字卡那两个：`{{ kills }} 杀 / {{ deaths }} 死`。"""
    got = numbers or {}
    return f"{got.get('kills') or DASH} 杀 / {got.get('deaths') or DASH} 死"


def kd_sub_text(numbers):
    """第二张卡那句：`共 N 局`。"""
    return f"共 {(numbers or {}).get('games') or 0} 局"


def kd_card(one):
    """`kd_card(one)`：名字 + 两张 stat-card + 两条曲线。"""
    got = one or {}
    numbers = got.get("numbers") or {}
    return {"name": got.get("name") or "", "numbers": numbers,
            "kd": numbers.get("kd") or DASH, "kd_sub": kd_numbers_text(numbers),
            "avg_damage": got.get("avg_damage") or DASH, "avg_sub": kd_sub_text(numbers),
            "damage": got.get("damage"), "kd_curve": got.get("kd"),
            "charts": [{"kind": kind, "curve": got.get(kind), "title": title} for kind, title in CHARTS]}


def kd_row(one):
    """那两条曲线在不在（`[damage 在, kd 在]`）。"""
    return [chart["curve"] is not None for chart in kd_card(one).get("charts", [])]


def kd_section(kd, kd_cols=None):
    """整节：1–3 列 + 那个 card-note。

    ⚠ 第 130 轮：上游 `_stats_kd.html:34-44` 把两列改成**动态**了 ——
    `code/panel_stats.py:66 kd_columns(kd, mode_key)`：没点模式按钮 → `[排位, 匹配]`、
    **外卡局数 > 0 才追加外卡**；点了某个模式 → 单那一列。列数走
    `<div class="stats-kd-row cols-N" style="--kd-cols: N">`（`:41`）。

    `kd_cols` **优先由调用方递进来**（`qt_stats.collect()` 跟模板同源，都是 `kd_columns()` 那一份）；
    没递的时候退回「排位 + 匹配」那一档（老调用方和测试）。"""
    got = kd or {}
    cols = tuple(kd_cols) if kd_cols else KD_KEYS[:2]
    cols = tuple(key for key in cols if got.get(key) is not None)
    columns = [kd_card(got.get(key)) for key in cols]
    return {"title": kd_title([column["name"] for column in columns]), "note": KD_NOTE,
            "cols": cols, "columns": columns}


def kd_has_data(section):
    """两列里有没有一条曲线。"""
    return any(any(kd_row(col) for col in [column]) for column in (section or {}).get("columns", []))


# ---------- 七、真取 ----------
def mode_kd(rows):
    try:
        import panel_charts

        return panel_charts.mode_kd(rows)
    except Exception:  # noqa: BLE001
        return {}


def kd_view(rows):
    """`mode_kd` → `kd_section` 那一路。"""
    return kd_section(mode_kd(rows))


def live_review_count(rows=None):
    """`/matches?review=1` 那个数（对局识别结果不确定的局）。"""
    try:
        import storage

        got = storage.rows() if hasattr(storage, "rows") else []
        return sum(1 for one in got if one.get("review"))
    except Exception:  # noqa: BLE001
        return 0


__all__ = ["MODES", "MODE_NAMES", "KD_TITLE", "KD_NOTE", "KD_LABELS", "BANNER_TEXT", "BANNER_STRONG",
           "BANNER_REVIEW", "CHART_DAMAGE", "CHART_KD", "CHARTS", "CHART_EMPTY", "DASH", "COMBO_SLOTS",
           "legend_cell", "combo_cell", "legend_label_text", "share_bar", "spread_text", "spread_segments",
           "spread_label", "card_head", "card_head_text", "review_banner", "banner_text", "kd_numbers_text",
           "kd_sub_text", "kd_card", "kd_row", "kd_section", "kd_has_data", "mode_kd", "kd_view",
           "live_review_count"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

import qt_theme
from qt_feedback import _Themed

AVATAR = 22
COMBO_GAP = 4
BAR_W = 84
BAR_H = 8   # style_overview.css:39 `.bar { height: 8px }`（原来写 6，两条横条都比网页细一号）
CHART_W = 320
CHART_H = 90


class LegendAvatar(_Themed, QWidget):
    """`legend_icon(icon)` 那个头像：真 svg 剪影，没有就圆底 + 名字首字。

    第 81 轮修的两处（原来这两处让 28 份 svg 一个都画不出来）：

    1. **只画圆、从没画过图**。`paintEvent` 是 `setBrush(QColor(60, 68, 80))` + `drawEllipse`
       加一个字符 —— 那个字符还取的是 `icon` 的**首字**，而 `icon` 是 `legends/wraith.svg`
       这种路径，首字是小写 `l`。`icon` 空着的时候连 `l` 都没有，就只剩一个灰点。
    2. **`_color()` 写死 `QColor(60, 68, 80)`**，不吃主题 —— 浅色主题下也是深灰圆。

    现在走 `qt_theme.legend_pixmap(name, …)`（那边用 `SourceIn` 合成，等价于网页的 CSS mask），
    颜色跟主题的文字色走。查不到的传奇（以后出的新传奇）退回圆底 + **名字**首字。

    ⚠ 收 `icon` 是为了 `set_cell(icon, name)` 那个口径不动，**画图用的是 `name`** ——
    `LEGEND_ICONS` 的键是中文名，路径是查出来的值。两个都收着，缺一个也画得出另一个。
    """

    def __init__(self, parent=None, icon="", name="", size=AVATAR):
        super().__init__(parent)
        self.setObjectName("evoLegendAvatar")
        got = int(size or AVATAR)
        self.setFixedSize(got, got)
        self._icon = icon or ""
        self._name = name or ""
        self.setToolTip(name or "")
        #: ⚠ 第 190 轮：头像没字没 aria——读屏走到这里一片安静，名字只在
        #: tooltip 里（读屏不念 tooltip）。tooltip 留着给鼠标，aria 给读屏
        self.setAccessibleName(self._name)

    def icon(self):
        return self._icon

    def name(self):
        return self._name

    def set_icon(self, icon, name=None):
        self._icon = icon or ""
        if name is not None:
            self._name = name or ""
            self.setToolTip(name or "")
            self.setAccessibleName(self._name)  # ⚠ 第 190 轮：同 __init__
        self.update()
        return self._icon

    def letter(self):
        """兜底那个字：优先名字的首字（中文），没名字才退到路径首字。"""
        got = str(self._name or "").strip() or str(self._icon or "").strip()
        return got[0] if got else ""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors()
        size = self.size()
        shot = qt_theme.legend_pixmap(self._name or self._icon, colors["text"], 18)
        if shot is not None and not shot.isNull():
            side = min(size.width(), size.height())
            # ⚠ `drawPixmap` 只有 QPoint / QRect 那两个重载，没有 QRectF 的（第 5 次踩）
            painter.drawPixmap(QRect((size.width() - side) / 2, (size.height() - side) / 2, side, side), shot)
            painter.end()
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["border"]))
        painter.drawEllipse(QRectF(0, 0, size.width(), size.height()))
        letter = self.letter()
        if letter:
            font = painter.font()
            font.setPixelSize(max(8, int(size.height() * 0.55)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(QColor(colors["muted"])))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, letter)
        painter.end()


class LegendCell(_Themed, QFrame):
    """`legend_cell(icon, name)`：表格第一列，头像 + 名字。"""

    def __init__(self, parent=None, icon="", name=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLegendCell")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.avatar = LegendAvatar(self, icon, name)
        box.addWidget(self.avatar, 0)
        self.name = QLabel(name or "")
        self.name.setObjectName("evoLegendName")
        box.addWidget(self.name, 1)

    def icon(self):
        return self.avatar.icon()

    def label(self):
        return self.name.text()

    def set_cell(self, icon=None, name=None):
        if icon is not None:
            self.avatar.set_icon(icon)
        if name is not None:
            self.name.setText(name or "")
        return self.label()

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        return self


class ComboCell(_Themed, QFrame):
    """`combo_cell(legends)`：三个头像横着排（名字在 tooltip 里）。"""

    def __init__(self, parent=None, legends=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoComboCell")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(COMBO_GAP)
        self.cells = []
        self.set_cell(legends)

    def count(self):
        return len(self.cells)

    def icons(self):
        return [cell.icon() for cell in self.cells]  # cells 存的就是 LegendAvatar

    def tip(self):
        return self.toolTip()

    def set_cell(self, legends=None):
        got = combo_cell(legends)
        for cell in self.cells:
            cell.setParent(None)
            cell.deleteLater()
        self.cells = []
        box = self.layout()
        # ⚠ 第 81 轮：以前只喂 icon（`legends/wraith.svg` 那条路径），`LegendAvatar`
        # 的兜底字母就取路径首字母 "l"、真图也查不到。`combo_cell` 一直有 names，
        # 只是这儿没读
        for index, icon in enumerate(got["icons"]):
            name = got["names"][index] if index < len(got["names"]) else ""
            cell = LegendAvatar(self, icon, name)
            box.addWidget(cell)
            self.cells.append(cell)
        self.setToolTip(got["label"])
        return got

    def apply_theme(self):
        return self


class ShareBar(_Themed, QFrame):
    """`share_bar(width, text)`：横向的占比条 + 百分比数字。"""

    def __init__(self, parent=None, width=0.0, text=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoShareBar")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.track = QFrame(self)
        self.track.setObjectName("evoShareTrack")
        self.track.setFixedWidth(BAR_W)
        self.track.setFixedHeight(BAR_H)
        self.fill = QFrame(self.track)
        self.fill.setObjectName("evoShareFill")
        self.fill.setGeometry(0, 0, 0, BAR_H)
        self.text = QLabel(text or "")
        self.text.setObjectName("evoShareText")
        box.addWidget(self.track, 0)
        box.addWidget(self.text, 0)
        self.set_width(width, text)

    def width_pct(self):
        return float(self.fill.width())

    def value(self):
        return float(self._value or 0)

    def label(self):
        return self.text.text()

    def set_width(self, width, text=None):
        got = share_bar(width, text if text is not None else self.text.text())
        self._value = got["width"]
        self.fill.setFixedWidth(int(BAR_W * got["width"] / 100.0))
        self.text.setText(got["text"])
        return got

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.track.setStyleSheet("background: #2c313a; border-radius: 3px;")
        self.fill.setStyleSheet("background: #6b8fb0; border-radius: 3px;")
        return self


class SpreadBar(_Themed, QFrame):
    """`spread_bar(spread, segments)`：名次分布那条小条。

    网页那边是一个 `<td class="dist-col">` 里塞一个
    `<div class="bar stacked" role="img" aria-label title>`，里面几段
    `<span class="seg-p1" style="width: 33%">` —— **百分比宽度，跟着列宽走**，
    那句人话只活在 `title` / `aria-label` 里，**没有单独的 QLabel**
    （`_stats_cells.html:23-29`）。

    ⚠ 以前是每段一个子 `QFrame` + `setGeometry(left, 0, int(track.width() * N / 100), BAR_H)`，
    三个毛病叠在一起，条就彻底看不见了：

      ① `apply_theme` 只给 `track` 上了底色（`background: #2c313a`），**从没遍历
         `self.segs` 上色** —— `COLORS` 那张表和 `seg_color()` 全仓库没有调用者，
         于是几段全是透明，只看见一条深灰槽；
      ② 宽度是 `__init__` 里算的像素（那时 `track` 还没进过 layout，只有写死的
         `BAR_W * 2`），列宽后来变了也不重算；
      ③ 右边那个 `tip` QLabel 把文字整句摊在条旁边，`flex: 1` 的 track 反被挤窄。

    现在自己 paint：**按百分比算、每次 paint 重算**，整条圆角当裁剪区
    （等价于 CSS 的 `overflow: hidden`），段是直角 `fillRect`。

    ⚠ 第 483 轮复查（P2 aria-label 面）：`_stats_cells.html:25` 1 条 aria-label——bar stacked
    role="img"（aria-label = spread → :462 setAccessibleName 顶着，第 108 轮那条）。壳侧
    accessibleName 顶着，读屏念名字（aria-label 等价）。
    """

    COLORS = {"p1": "#c8a05a", "p2": "#a8b0bc", "p3": "#7b8492", "p4": "#5a6270", "p5": "#454b56"}
    MIN_W = 96  # style_stats.css:86  .peek-table .dist-col .bar { min-width: 96px }
    RADIUS = 3

    def __init__(self, parent=None, spread="", segments=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSpreadBar")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(self.MIN_W)
        # ⚠ 第 113 轮：还要给**高度**。竖着是 `Fixed`、`QFrame` 自己 `sizeHint()` 高是 0，
        # 塞进 `TableGrid` 那一格（行高 `ROW_H` 30）以后这一格就照 0 算 ——
        # 名次分布那一列的表头写着「名次分布」、下面**一条都没有**（`segments` 是有数据的：
        # 亡灵 4 段 15.4/30.8/30.8/23.1）。`paintEvent` 按 `rect.height()` 居中画，
        # 高度 0 → 整条落在 0 像素里，抓图上什么都看不见
        self.setMinimumHeight(BAR_H)
        self._spread = spread_text(spread)
        self._segs = spread_segments(segments)
        self.setToolTip(self._spread)
        self.setAccessibleName("名次分布")
        self.setAccessibleDescription(self._spread)  # 网页那边是 role="img" + aria-label

    # ---- 读 ----
    def count(self):
        return len(self._segs)

    def widths(self):
        """每段**画出来多少像素**（按当前宽度算，不是百分比）。"""
        rect = self.rect()
        return [rect.width() * one["width"] / 100.0 for one in self._segs]

    def spread(self):
        return self._spread

    @property
    def segs(self):
        """`spread_segments` 那份 dict 列表（`css` / `width` / `label`）。"""
        return self._segs

    # ---- 写 ----
    def set_spread(self, spread=None, segments=None):
        if spread is not None:
            self._spread = spread_text(spread)
            self.setToolTip(self._spread)
            self.setAccessibleDescription(self._spread)
        if segments is not None:
            self._segs = spread_segments(segments)
        self.update()
        return self._segs

    def seg_color(self, css):
        return QColor(self.COLORS.get(css, "#5a6270"))

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter, QPainterPath
        rect = self.rect()
        if rect.width() < 2 or rect.height() < 1:
            return
        top = (rect.height() - BAR_H) / 2.0
        whole = QRectF(rect.left(), top, rect.width(), BAR_H)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        # 底槽（没有段的地方就是这个色，等价于 CSS 那条 .bar 的 background）
        painter.setBrush(QColor(self.colors()["border"]))
        painter.drawRoundedRect(whole, self.RADIUS, self.RADIUS)
        if self._segs:
            clip = QPainterPath()
            clip.addRoundedRect(whole, self.RADIUS, self.RADIUS)
            painter.setClipPath(clip)
            left = rect.left()
            for one in self._segs:
                width = rect.width() * one["width"] / 100.0
                if width > 0:
                    painter.fillRect(QRectF(left, top, width, BAR_H), self.seg_color(one["css"]))
                left += width
        painter.end()

    def apply_theme(self):
        """段现在是 paint 里按 `colors()["border"]` 画的，换主题只要重画一次。"""
        self.update()
        return self


class CardHead(_Themed, QFrame):
    """`card_head(heading_id, title, extra)`：卡片和完整表格共用的标题行。"""

    def __init__(self, parent=None, heading_id="", title="", extra=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        #: `style_overview.css:11` `.card-head { display: flex; flex-wrap: wrap; align-items: center;
        #: justify-content: space-between; gap: 12px; margin-bottom: 16px; }` +
        #: `:12` `.card-head h2 { margin: 0; font-size: 16px; font-weight: 600; }`
        #: ⚠ 数值：格间 **12**（壳里现在是 8）/ 下间距 **16** / 标题 **16px · 600** · `flex-wrap: wrap`
        #: （窄了右边那句折到下一行）
        self.setObjectName("evoCardHead")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.heading_id = heading_id or ""
        self.title = QLabel(title or "")
        self.title.setObjectName("evoCardHeadTitle")
        box.addWidget(self.title, 1)
        self.extra = QLabel(extra or "")
        self.extra.setObjectName("evoCardHeadExtra")
        box.addWidget(self.extra, 0)
        self.extra.setVisible(bool(extra))

    def text(self):
        return self.title.text()

    def has_extra(self):
        return self.extra.isVisible()

    def set_head(self, title=None, extra=None):
        got = card_head(self.heading_id, title if title is not None else self.text(), extra)
        self.title.setText(got["title"])
        self.extra.setText(got["extra"])
        self.extra.setVisible(bool(got["extra"]))
        return got

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.extra.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class ReviewBanner(_Themed, QFrame):
    """`review_banner(count)`：顶部那条黄提醒，点一下去战绩页只看待确认的局。

    ⚠ 第 478 轮复查（P2 aria-label 面）：`_stats_banner.html` 0 条 aria-label（纯链接 a
    标签，读屏念链接文字）——壳侧 ReviewBanner :609 setAccessibleName(banner_text) 顶着，
    读屏念那句「有 N 局识别结果不确定，需要你确认」（链接文字等价）。
    """

    clicked = Signal(object)

    def __init__(self, parent=None, count=0):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoReviewBanner")
        box = QHBoxLayout(self)
        box.setContentsMargins(10, 6, 10, 6)
        box.setSpacing(8)
        self.icon = WarningIcon(self)
        box.addWidget(self.icon, 0)
        self.text = QLabel(banner_text(count))
        self.text.setObjectName("evoReviewText")
        #: ⚠ 第 123 轮：`.banner-warn`（`style_base.css:292`）是 flex 一行，中间那个
        #: `<span class="grow">` 吃剩下的宽、**长句自己折**。壳里这个 label 没开 wordWrap →
        #: min = 整句一行的宽（「有 12 局识别结果不确定，需要你确认」≈ 240）+ 图标 + 「去确认 →」
        #: = **330**，窄窗那一档横幅比表还宽。开了折行 min 就跟着最长那一段走
        self.text.setWordWrap(True)
        box.addWidget(self.text, 1)
        self.strong = QLabel(BANNER_STRONG)
        self.strong.setObjectName("evoReviewStrong")
        box.addWidget(self.strong, 0)
        # ⚠ 第 100 轮：这一格原来是一颗 `QPushButton("")` —— **文字是空串**，64×40 的
        # 空白灰块摆在「去确认 →」右边（抓图上就是横幅右端那个空格子）。
        # 网页那边 `stats.html:23` 整条横幅就是那个链接（`review-banner` 那个 `<a>`），
        # 右边只有 `.review-strong`「去确认 →」那几个字、没有按钮。
        # 改成整条可点：`mousePressEvent` + 手型光标（`clicked` 那个信号不变）。
        # ⚠ 第 99 类那一族：一颗没有字、没有图标的 QPushButton —— `qt_complete` 的
        # 「空按下」那一栏量的就是它
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⚠ 第 108 轮：`qt_complete` 的「B 假按钮」量的是这一个 ——
        # 整条可点的 `QFrame`，三样（`StrongFocus` + `accessibleName` + `keyPressEvent`）
        # 一样都没有，Tab 走不到、读屏也念不出。
        # ⚠ 两个模块都有 `ReviewBanner`（总览页那个和这个），`qt_complete` 的账按类名记
        # 会互相盖 —— 它报 `qt_overview.py:ReviewBanner` 的时候活的其实是这一个
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(banner_text(count))
        self.set_count(count)

    def mousePressEvent(self, event):
        """整条横幅按下去（网页那边是那个 `<a>`）。0 局的时候整条是藏的，不会走到这里。"""
        if event.button() == Qt.MouseButton.LeftButton and int(self._count or 0):
            self.clicked.emit(self.data())
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        """回车空格跳去战绩页（和 `mousePressEvent` 一个意思）"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.isVisible() and int(self._count or 0):
                self.clicked.emit(self.data())
                return
        QWidget.keyPressEvent(self, event)

    def data(self):
        return review_banner(int(self._count or 0))

    def count(self):
        return int(self._count or 0)

    def set_count(self, count):
        got = review_banner(count)
        if got is None:
            self.setVisible(False)
            self._count = 0
            return None
        self._count = got["count"]
        self.text.setText(got["text"])
        self.setAccessibleName(got["text"])   # 读屏念的是这一句（第 108 轮那条）
        self.setVisible(True)
        return got

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.strong.setStyleSheet("color: #e0c07a; font-size: 12px;")
        self.icon.set_color("#e0c07a")
        return self


class WarningIcon(QWidget):
    """`review_banner` 里那个 18×18 的感叹号三角。"""

    def __init__(self, parent=None, size=18, color="#e0c07a"):
        super().__init__(parent)
        self.setObjectName("evoWarningIcon")
        self.setFixedSize(size, size)
        self._color = QColor(color)

    def color(self):
        return self._color

    def set_color(self, color):
        self._color = color if isinstance(color, QColor) else QColor(str(color or ""))
        self.update()
        return self._color

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._color)
        pen.setWidthF(2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        step = float(self.width()) / 24.0
        painter.drawPolygon(polygon([(12, 3), (22, 20), (2, 20), (12, 3)], self.width()))
        painter.drawLine(_pt(12, 10), _pt(12, 15))  # 感叹号那一竖
        painter.drawEllipse(QRectF(11.2 * step, 16.6 * step, 1.6 * step, 1.6 * step))  # 下面那个点
        painter.end()


def _pt(x, y):
    from PySide6.QtCore import QPointF

    return QPointF(float(x), float(y))


def polygon(points, size=24):
    """24×24 那套 viewBox 坐标 → `QPolygonF`，按 `size`（这个控件的宽/高）缩。

    第 40 条坑：`qt_messages.py` 里也有一个同名的，但那是模块级的、这个文件里没有 —— 直接调 `polygon(...)`
    报 NameError，而且 `paintEvent` 里抛了异常 painter 就没了 `end()`，后面还会连锁报「active painter」
    和「Cannot destroy paint device」。"""
    out = QPolygonF()
    step = float(size or 24) / 24.0
    for x, y in points:
        out.append(_pt(float(x) * step, float(y) * step))
    return out


class ChartBox(_Themed, QFrame):
    """`_series()` 那套手写 SVG 的 Qt 版：`chart-area` 那个多边形 + `chart-line` 那条线 + y 轴刻度 +
    `chart-end` 那个小点。`curve` 是 `{w, h, area, line, n, y_ticks[{top, label}], end{top}}`。"""

    def __init__(self, parent=None, curve=None, title=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoChartBox")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.chart_title = QLabel(title or "")
        self.chart_title.setObjectName("evoChartTitle")
        box.addWidget(self.chart_title)
        self.chart_title.setVisible(bool(title))
        self.canvas = ChartCanvas(self)
        self.canvas.setMinimumHeight(CHART_H)
        box.addWidget(self.canvas)
        self.empty = QLabel(CHART_EMPTY)
        self.empty.setObjectName("evoChartEmpty")
        box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.set_curve(curve)

    def curve(self):
        return self.canvas.curve()

    def has_data(self):
        return self.canvas.has_data()

    def aria(self):
        return self.canvas.aria()

    def set_curve(self, curve):
        got = self.canvas.set_curve(curve)
        self.empty.setVisible(got is None)
        self.canvas.setVisible(got is not None)
        self.chart_title.setVisible(bool(self.chart_title.text()))
        return got

    def set_title(self, title):
        self.chart_title.setText(title or "")
        self.chart_title.setVisible(bool(title))
        return self.chart_title.text()

    def apply_theme(self):
        colors = self.colors()
        self.chart_title.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.canvas.set_colors(colors.get("muted", "#8a9099"), colors.get("text", "#eceef2"),
                               colors.get("p3_bg", "#4a9eff"))
        return self


class ChartCanvas(QWidget):
    """真正画的那块：`points` 是 `"x,y x,y …"` 那种字符串（`_series()` 出的 `area` / `line`）。"""

    def __init__(self, parent=None, curve=None):
        super().__init__(parent)
        self.setObjectName("evoChartCanvas")
        self.setMinimumHeight(CHART_H)
        self._curve = None
        self._muted = QColor(138, 144, 153)
        self._text = QColor(236, 238, 242)
        self._line = QColor(74, 158, 255)   # --p3-bg
        self._fill = QColor(90, 160, 255)   # --chart-fill
        self._ticks = []
        if curve:
            self.set_curve(curve)

    def curve(self):
        return self._curve

    def has_data(self):
        return self._curve is not None

    def aria(self):
        got = self._curve or {}
        return f"{got.get('n') or 0} 局"

    def set_colors(self, muted, text, line=None, fill=None):
        """四个色：刻度/网格的 muted、末端点的正文色、曲线（`.chart-line` 的 `--p3-bg`）、
        面积（`.chart-area` 的 `--chart-fill`，`.14` 透明度）。

        ⚠ 第 85 轮：原来只有前两个，曲线和面积写死 `QColor(107, 143, 176, 60)` / `self._text`
        —— 深色主题上那两条曲线画成**白的**，网页那边是 `--p3-bg` 那个蓝（`style_stats.css:207-208`）"""
        self._muted = QColor(str(muted or "")) if not isinstance(muted, QColor) else muted
        self._text = QColor(str(text or "")) if not isinstance(text, QColor) else text
        if line:
            self._line = QColor(str(line))
        if fill:
            self._fill = QColor(str(fill))
        self.update()
        return self

    def points(self, key):
        """`"1,2 3,4"` → `[(1.0, 2.0), (3.0, 4.0)]`；比例按 `curve` 的 `w` / `h`。"""
        got = self._curve or {}
        raw = str(got.get(key) or "")
        out = []
        width = float(got.get("w") or CHART_W)
        height = float(got.get("h") or CHART_H)
        if width <= 0 or height <= 0:
            return out
        for chunk in raw.split():
            bits = chunk.split(",")
            if len(bits) != 2:
                continue
            try:
                x, y = float(bits[0]), float(bits[1])
            except ValueError:
                continue
            out.append((self.width() * x / width, self.height() * y / height))
        return out

    def set_curve(self, curve):
        self._curve = dict(curve) if curve else None
        self.update()
        return self._curve

    def tick_labels(self):
        return [one.get("label") for one in (self._curve or {}).get("y_ticks", [])]

    def tick_tops(self):
        return [float(one.get("top") or 0) for one in (self._curve or {}).get("y_ticks", [])]

    def end_top(self):
        return float((self._curve or {}).get("end", {}).get("top") or 0)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        got = self._curve
        if not got:
            painter.end()
            return
        # 网页 `.stats-kd-chart .chart-box svg { width: calc(100% - 44px) }` +
        # `.chart-tick { right: 0; width: 40px; text-align: right }` + `.chart-end { right: 41px }`：
        # 图只画左边那一段，右边 44 像素是**刻度那一条竖着的空槽**，字右对齐贴在最右边。
        # ⚠ 第 85 轮：原来图铺满整宽、刻度画在**图里面左上**（`drawText(0, …, AlignLeft)`）、
        # 横线只画到 0.7 宽 —— 抓图上「5000」压在曲线上、右边空着一大片
        GUTTER = 44.0
        height = float(self.height())
        width = float(self.width())
        plot = max(1.0, width - GUTTER)
        area = [(x * plot / max(1.0, width), y) for x, y in self.points("area")]
        line = [(x * plot / max(1.0, width), y) for x, y in self.points("line")]
        if len(area) > 2:
            poly = QPolygonF()
            for x, y in area:
                poly.append(_pt(x, y))
            painter.setPen(Qt.PenStyle.NoPen)
            fill = QColor(self._fill)
            fill.setAlphaF(0.14)
            painter.setBrush(fill)
            painter.drawPolygon(poly)
        if len(line) > 1:
            path = QPolygonF()
            for x, y in line:
                path.append(_pt(x, y))
            pen = QPen(QColor(self._line))
            pen.setWidthF(2.0)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(path)
        # y 轴刻度：槽里右对齐的字 + 图里那条 0.5 像素的横线
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        for top, label in zip(self.tick_tops(), self.tick_labels()):
            y = height * float(top) / 100.0
            pen = QPen(QColor(self._muted))
            pen.setWidthF(0.5)
            painter.setPen(pen)
            painter.drawLine(0, y, plot, y)
            painter.setPen(QColor(self._muted))
            painter.drawText(QRectF(plot + 2, y - 7, GUTTER - 2, 14),
                             int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(label))
        # 末端那个小点（`.chart-end` 6×6、right: 41）
        top = self.end_top()
        if top:
            y = height * float(top) / 100.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._line))
            painter.drawEllipse(QRectF(plot + 1, y - 3, 6, 6))
        painter.end()


class KdCard(_Themed, QFrame):
    """`kd_card(one)`：名字 + 两张 stat-card + 两条曲线。

    ⚠ 第 492 轮复查（P2 aria-label 面）：`_stats_kd.html:19` 1 条 aria-label——曲线 svg
    （aria-label = N + 标题 + 共 N 局 → 壳侧 ChartCanvas :766 顶着 + KdCard 标题 QLabel
    顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None, one=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoKdCard")
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(6)
        self.mode = QLabel("")
        self.mode.setObjectName("evoKdMode")
        self._box.addWidget(self.mode)
        self.cards = {}
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for key, label in zip(("kd", "avg"), KD_LABELS):
            card = QFrame(self)
            card.setObjectName("evoStatCard")
            box = QVBoxLayout(card)
            box.setContentsMargins(8, 6, 8, 6)
            box.setSpacing(2)
            tag = QLabel(label)
            tag.setObjectName("evoStatLabel")
            box.addWidget(tag)
            value = QLabel(DASH)
            value.setObjectName("evoStatValue")
            box.addWidget(value)
            sub = QLabel("")
            sub.setObjectName("evoStatSub")
            box.addWidget(sub)
            row.addWidget(card, 1)
            self.cards[key] = {"tag": tag, "value": value, "sub": sub, "frame": card}
        self._box.addLayout(row)
        self.charts = {}
        for kind, title in CHARTS:
            box = self.charts[kind] = ChartBox(self, title=title)
            self._box.addWidget(box)
        self.set_card(one)

    def name(self):
        return self.mode.text()

    def value(self, key):
        return self.cards[key]["value"].text()

    def sub(self, key):
        return self.cards[key]["sub"].text()

    def chart(self, kind):
        return self.charts.get(kind)

    def set_card(self, one=None):
        got = kd_card(one)
        self._one = got
        self.mode.setText(got["name"])
        self.cards["kd"]["value"].setText(got["kd"])
        self.cards["kd"]["sub"].setText(got["kd_sub"])
        self.cards["avg"]["value"].setText(got["avg_damage"])
        self.cards["avg"]["sub"].setText(got["avg_sub"])
        self.charts["damage"].set_curve(got["damage"])
        self.charts["kd"].set_curve(got["kd_curve"])
        return got

    def apply_theme(self):
        colors = self.colors()
        self.mode.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        for card in self.cards.values():
            card["tag"].setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
            card["value"].setStyleSheet(f"color: {colors['text']}; font-size: 18px; font-weight: 600;")
            card["sub"].setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.charts["damage"].apply_theme()
        self.charts["kd"].apply_theme()
        return self


class KdSection(_Themed, QScrollArea):
    """整节：`card_head` + 那个 card-note + 1–3 列（排位 / 匹配 / 外卡，第 130 轮动态）。"""

    def __init__(self, parent=None, kd=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoKdSection")
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(8)
        self.head = CardHead(host, "h-stats-kd", KD_TITLE)
        box.addWidget(self.head)
        self.note = QLabel(KD_NOTE)
        self.note.setObjectName("evoKdNote")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.columns = {}
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)          # `.stats-kd-row { gap }` 那一档（壳里三张卡也走这一条）
        #: ⚠ 第 130 轮：三张卡**一次建齐**（`KD_KEYS`），显哪几张由 `kd_cols` 说 ——
        #: 上游 `kd_columns()` 那一档最多三列、没数据的时候一列都没有（第 41 条坑那一类：
        #: 按 `cols[0]` 取会越界，所以按 key 建、按 key 显）
        for key in KD_KEYS:
            card = KdCard(host)
            row.addWidget(card, 1)
            card.setVisible(False)
            self.columns[key] = card
        #: 网页那边 `<div class="stats-kd-row cols-N" style="--kd-cols: N">`（`_stats_kd.html:41`）——
        #: 壳里对应的是 `host` 上那个 `kd_cols` 动态属性，QSS 写
        #: `QWidget#evoKdRow[kd_cols="3"] { … }`（缺哪条报 lead 转 agent-6；属性这边先挂上）。
        #: ⚠ 名字挂 **`host`** 不挂 `row` —— `row` 是 `QHBoxLayout`，**QSS 选择器只认控件**
        #: （`QLayout.setObjectName` 挂上去没人匹配，第 21 条铁律那一族）
        host.setObjectName("evoKdRow")
        host.setProperty("kd_cols", 0)
        self._row_host = host
        box.addLayout(row)
        box.addStretch(1)
        self.set_kd(kd)

    def sizeHint(self):
        """按**内容**要高度。

        ⚠ 第 85 轮：`QScrollArea` 自己的 `sizeHint` 只有卡片头 + 那行说明那么高
        （实测 86 像素），里面 `host` 要 527 —— 数据页那一排布局给它 stretch 0，
        于是整节被切成 86 像素：抓图上只剩标题、说明和**两张卡的顶**（两个空灰块），
        「排位」「匹配」、四张 stat-card、四条曲线全在裁剪线下面。
        网页那边 `_stats_kd.html` 是 `flex: none` 的普通卡片、多高摆多高。
        这里照那个来：问 host 要 sizeHint；真装不下时滚动条还在"""
        host = self.widget()
        if host is None:
            return QScrollArea.sizeHint(self)
        return host.sizeHint()

    def minimumSizeHint(self):
        """⚠ 第 100 轮：**最小**高度也要按内容要，光覆写 `sizeHint()` 不够。

        网页那边 `.stats-kd` 是 `flex: none` 的普通卡片 —— 多高摆多高、整页滚动。
        壳里这一节是 `QScrollArea`，`QScrollArea::minimumSizeHint()` 横向按内容、
        **纵向是 0**（它本来就"能滚"）。于是父布局 `evoStatsBody` 那个 VBox 在
        内容总高超过视口的时候按 minimum 分：这一节被压成 45 像素，
        两列只剩两张数字卡的顶 —— 抓图上就是「排位 / 匹配分开看」标题 + 说明 +
        **两条空灰条**，维护者看着就是「怎么是压缩的空间」。

        （第 85 轮那次只覆写 `sizeHint()` 的时候上面还压着一块 `KdCard`（305 高）
        把总高顶过视口、这一节恰好分到了 526；把那块重复的删掉以后总高变了，
        分配一变就露出来了 —— 同一类坑的第二次发作。）"""
        host = self.widget()
        got = QScrollArea.minimumSizeHint(self)
        if host is not None:
            got.setHeight(host.sizeHint().height())
        return got

    def keys(self):
        return [key for key, card in self.columns.items() if not card.isHidden()]

    def set_kd(self, kd=None, kd_cols=None):
        got = kd_section(kd, kd_cols)
        self.head.set_head(got["title"])
        self.note.setText(got["note"])
        cols = set(got["cols"])
        for key, card in self.columns.items():
            one = (kd or {}).get(key)
            if one is not None:
                card.set_card(one)
            #: ⚠ 两件事一起：**这一列有数据** 且 **`kd_columns()` 挑了它** ——
            #: 单模式那一档（点了外卡）只有外卡那一列有数据，但 `kd` 里四份都在，
            #: 光看「有没有数据」会把另外两列也摆出来
            card.setVisible(one is not None and key in cols)
        self._row_host.setProperty("kd_cols", len(cols))
        self._row_host.style().polish(self._row_host)
        # ⚠ `sizeHint()` 现在问 host 要高度，而 host 的高度是 `set_card` 摆完才定下来的 ——
        # 不喊一声，父布局还拿着**上一次**那个 86（第一次 layout 时里面还空着）
        self.updateGeometry()
        return got

    def apply_theme(self):
        colors = self.colors()
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.head.apply_theme()
        for card in self.columns.values():
            card.apply_theme()
        return self


def stats_small_kd(kd=None):
    return KdSection(kd=kd)


def attach_stats_small(page, kd=None, banner=0):
    """塞进数据页那一栏：顶部提醒条 + KD 那一节。"""
    host = QFrame(page if isinstance(page, QWidget) else None)
    host.setObjectName("evoStatsSmall")
    box = QVBoxLayout(host)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(8)
    bar = ReviewBanner(host, banner)
    box.addWidget(bar)
    section = KdSection(host, kd)
    box.addWidget(section, 1)
    if isinstance(page, QWidget):
        page._stats_small = {"host": host, "banner": bar, "section": section}
    return {"host": host, "banner": bar, "section": section}


__all__ += ["LegendAvatar", "LegendCell", "ComboCell", "ShareBar", "SpreadBar", "CardHead", "ReviewBanner",
            "WarningIcon", "ChartBox", "ChartCanvas", "KdCard", "KdSection", "stats_small_kd",
            "attach_stats_small"]
