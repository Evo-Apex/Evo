# -*- coding: utf-8 -*-
"""电竞页那两个子页：训练赛积分 + 每周总结（第 40 轮，阶段 4）。

搬的是 `panel/templates/esports_scrims.html`（164 行）+ `esports_weekly.html`（145 行）两个整页，
和 `panel_esports.scrims_view` / `weekly_view` 那两个 render 壳背后的模板专属显示逻辑：

- 上面那一排卡片（选一场 / 选一周，`.sc-event`）和标题右边那个「下一场训练赛」（`.sc-next`）
- 积分榜那个 card（`.sc-board`）：表头三列固定 + 每一局一列、队名点开看选手、名次的四档颜色、
  选手那几行每局两行（上击杀下伤害）
- 每周总结：三排胶囊（选榜 / 选地图 / 选赛区）+ 榜的列头点一下换排序（再点反过来）+ 那一列的淡色横条
- 两个子页共用的那套空态（`off` / `not events`）+ 两条 banner（没连上 / 太久没更新）+ 页面底下的署名

两个 `*_view()` 本来就在 `panel_esports.py` 里（第 40 轮不重写），这里补的是**模板里那部分**：
名次的四档（p1 / p2 / mid / low）、`—` 那几个占位、`已统计 N 局 · 更新于 …` 那句、排序的 url 和
`aria-sort`、横条宽度、周标签、胶囊那句、够不够局数那句。

样式在 `panel/static/style.css` 的「训练赛积分」「每周总结」两节（`#}` 那对花括号里）。
2026-12-01 训练赛积分、12-05 每周总结，都是用户定的，和 APEX DATA TOOLBOX · 薄荷佬合作。
"""

from datetime import datetime, timedelta

# ---------- 两个子页共用的（模板 16–35 行那几个空态和 banner）----------

SUB_TITLE = {"scrims": "职业训练赛积分", "weekly": "职业训练赛每周总结"}  # 模板 40 / 39 行那个 h2
SUB_SOURCE = {"scrims": "Eternal 职业训练赛 · 每一局结算后更新",  # 模板 41 行
              "weekly": "Eternal 职业训练赛 · 北京时间周一到周日"}  # 模板 40 行
EMPTY_OFF = {"scrims": "训练赛积分暂时不展示", "weekly": "每周总结暂时不展示"}  # 模板 18 行
EMPTY_NONE = {"scrims": "训练赛积分没有读到", "weekly": "每周总结没有读到"}  # 模板 22 行
EMPTY_HINT = "可能是网络连不上。"  # 模板 23 行那句 error 兜底
RETRY = "再试一次"  # 模板 23 / 29 行那个链接
#: 两条 banner（模板 `:26-35`）。⚠ 第 116 轮从带 `{}` 占位的常量换成**函数里 f-string 现拼**：
#: `tools/qt_copy.py` 把壳里的字面量按 `，。；：、！？（）…` 切词再全等比 ——
#: 常量写成 `"已经 {for_}没有更新了，…"` 的话切出来那一片是「{for_}没有更新了」，
#: 模板切出来是「没有更新了」（`{{ stale_for }}` 才是模板那边的切点），两边差一个占位符永远对不上。
#: f-string 的**每一段**单独进 `ast`（第 78 行那个 `shell_words` 收的是 `ast.Constant`），
#: 拼出来的片正好和模板那几片一样
BANNER_HEAD = "这次没连上，下面是"  # 模板 28 行
#: `fetched_text` 后面那一截 —— ⚠ **按 `what` 查表**，不是 `BANNER_MID` + `what` 两段拼：
#: 模板那边 `读到的每周总结` 是**一片**（`{{ fetched_text }}` 两侧的空格才是切点，`读到的` 和
#: `每周总结` 中间那个占位符把句子断成两截），壳里两段拼出来尺子只切到「读到的」三个字 ——
#: `--min 6` 那一档直接过滤掉，严口径永远差这一片（第 118 轮量的，和下面 `BANNER_TAIL_WARN` 一个道理）
BANNER_MID = {"积分": "读到的积分", "每周总结": "读到的每周总结"}
BANNER_TAIL = "，可能不是最新的。"   # 模板 28 行（`fetched_text` 后面那个逗号）
#: `:33` 那半句的尾巴（模板切出来是「下面的积分可能不是最新的。」一整片）。
#: ⚠ 这一条按 `what` 查表、**不是** f-string 现拼：壳里 `f"下面的{what}可能不是最新的。"` 是**两段**
#: 字面量（`下面的` + `可能不是最新的。`），尺子切词以后「下面的」只有 3 个字 ——
#: `--min 6` 那一档直接过滤掉，剩下那 6 个字和模板那一片对不上（第 116 轮量的）。
#: 照抄两遍看着笨，就这一处
BANNER_TAIL_WARN = {"积分": "下面的积分可能不是最新的。", "每周总结": "下面的每周总结可能不是最新的。"}
#: 模板 33 行（前面夹 `stale_for`，后面接 `BANNER_TAIL_WARN` 那整句 —— 「下面的」在那整句里，
#: 这一条只到逗号为止：第 116 轮改成查表尾巴的时候两边各带一遍「下面的」，拼出来重复了）
BANNER_AGE = "没有更新了，"
WHAT = {"scrims": "积分", "weekly": "每周总结"}  # 两条 banner 里那个词
PAGE_TITLE = {"scrims": "训练赛积分 · 电竞 · Evo", "weekly": "每周总结 · 电竞 · Evo"}  # 模板 5 行那个 title
DASH = "—"  # 读不出来的那个占位（原则 4：None 不填 0）


# ---------- 训练赛积分（esports_scrims 56–132 行）----------

def team_initial(name):
    """队徽没图时那个方块里写的字：队名里第一个字母或数字，大写；一个都没有写 `?`。"""
    return next((ch for ch in (name or "") if ch.isalnum()), "?").upper()


def state_tag(state):
    """积分榜右上角那个标：live → 「进行中」带一个点、stale → 「更新异常」、别的 → 「已结束」。"""
    return {"live": "进行中", "stale": "更新异常"}.get(state, "已结束")


def state_kind(state):
    """那个标用哪套样子（`es-live-tag` 带点 / `sc-warn-tag` 琥珀 / `es-tag` 灰）。"""
    return "live" if state == "live" else "warn" if state == "stale" else "tag"


def count_text(games, updated=None):
    """`已统计 N 局 · 更新于 12-01 23:05`（模板 75 行那句；没有更新时间就只有前半截）。"""
    got = f"已统计 {int(games or 0)} 局"
    if updated:
        got += f" · 更新于 {updated}"
    return got


def next_text(when):
    """标题右边那个「下一场训练赛」：`明天 周一 23:00 AvB (+CvD)`（模板 47–48 行）。"""
    if not when:
        return ""
    return f"{when.get('day', '')} {when.get('weekday', '')} {when.get('time', '')} {when.get('name', '')}".strip()


def event_aria(one):
    """上面那一排卡片那个 aria-label（模板 57 行）："ALGS S29，今天 周四，12 局，进行中"。"""
    parts = [one.get("name") or "", f"{one.get('day', '')} {one.get('weekday', '')}".strip(),
             f"{int(one.get('games') or 0)} 局"]
    if one.get("live"):
        parts.append("进行中")
    return "，".join(part for part in parts if part)


def event_sub(one):
    """卡片下面那行（模板 59 行）："12-01 周四 · 12 局"。"""
    return f"{one.get('day', '')} {one.get('weekday', '')} · {int(one.get('games') or 0)} 局".strip()


PLACE_CSS = {"p1": "冠军", "p2": "第 2–3", "mid": "第 4–10", "low": "10 名以后"}  # 图例那两个 + 后两档


def place_key(place):
    """一局的名次 → 哪一档（`panel_esports.place_class` 的 Qt 版，同一个规矩：1 / 2–3 / 4–10 / 其余）。"""
    try:
        got = int(place)
    except (TypeError, ValueError):
        return "low"
    return "p1" if got == 1 else "p2" if got <= 3 else "mid" if got <= 10 else "low"


def place_tip(n, map_name, place, kills=None, points=None):
    """鼠标停在一局的名次上写的（读屏也念它，模板 108 行那个 title）：
    "第 2 局 · 世界尽头：第 1 名，13 杀，25 分"。"""
    parts = [f"第 {place} 名"]
    if kills is not None:
        parts.append(f"{kills} 杀")
    if points is not None:
        parts.append(f"{points} 分")
    head = f"第 {int(n)} 局" + (f" · {map_name}" if map_name else "")
    return f"{head}：" + "，".join(parts)


def player_tip(n, map_name, legend_name, kills=None, damage=None, assists=None, knocks=None, survival=None):
    """选手那一格写的（`panel_esports._player_tip` 那套）：
    "第 1 局 · 世界尽头：艾许，7 杀，1130 伤害，2 助攻，7 击倒，存活 18 分 03 秒"。"""
    parts = [legend_name] if legend_name else []
    for key, unit in (("kills", "杀"), ("damage", "伤害"), ("assists", "助攻"), ("knocks", "击倒")):
        got = locals()[key]
        if got is not None:
            parts.append(f"{got} {unit}")
    if survival is not None:
        parts.append("存活 " + survival_text(survival))
    head = f"第 {int(n)} 局" + (f" · {map_name}" if map_name else "")
    return f"{head}：" + "，".join(parts)


def survival_text(seconds):
    """存活时间："18 分 03 秒"。"""
    return f"{int(seconds) // 60} 分 {int(seconds) % 60:02d} 秒"


def game_head_text(n, map_name):
    """表头那一局那个格子（模板 87 行）：两行——「第 N 局」和地图名。"""
    return f"第 {int(n)} 局 {map_name or ''}".strip()


def game_head_title(time_text):
    """表头那个 title（模板 87 行）："23:05 开始"；没有开始时间就没有 title。"""
    return f"{time_text} 开始" if time_text else ""


def board_sub(day, weekday, teams):
    """积分榜标题下面那行（模板 69 行）："12-01 周一 · 12 支队伍"。"""
    return f"{day} {weekday} · {int(teams or 0)} 支队伍".strip()


def board_caption(name):
    """积分榜那个 `<caption class="sr-only">`（模板 `:80`）：
    「{队名} 积分榜：每支队伍的总积分、击杀和每一局的名次」。

    网页那一句只有读屏软件念（`class="sr-only"`），壳里对应 `setAccessibleDescription()`。
    第 116 轮以前壳里整张榜**没有这句** —— 读屏走到那张表只会念「名次 队伍 积分 击杀」。
    """
    return f"{name} 积分榜：每支队伍的总积分、击杀和每一局的名次"


def sc_legend_tip():
    """榜底图例右边那句（模板 `:132` `.sc-legend-tip`）：
    「点队名展开选手：每局上面是击杀、下面是伤害，鼠标停上去看英雄、助攻、击倒、存活时间」。

    `{% if rows|selectattr('players')|list %}` —— 有队伍带选手（能展开）才出这句。
    """
    return "点队名展开选手：每局上面是击杀、下面是伤害，鼠标停上去看英雄、助攻、击倒、存活时间"


def legend_tip(row_name, legend_name):
    """选手那行末尾那个 sr-only（模板 119 行）："，Team Liquid，常用 艾许"。"""
    parts = [f"，{row_name}"]
    if legend_name:
        parts.append(f"，常用 {legend_name}")
    return "".join(parts)


# ---------- 每周总结（esports_weekly 44–124 行）----------

def week_label(start_text, days=6):
    """周标签："12-01 – 12-07"（模板 656 行：周一到周日）。"""
    start = datetime.strptime(str(start_text), "%Y-%m-%d")
    return f"{start:%m-%d} – {start + timedelta(days=days):%m-%d}"


def week_sub(label, map_name, games=None):
    """榜标题下面那行（模板 60 行）："12-01 – 12-07 · 全部地图 · 12 局"（局数没有就两截）。"""
    parts = [label, map_name or ""]
    if games is not None:
        parts.append(f"{int(games)} 局")
    return " · ".join(part for part in parts if part)


def week_aria(one):
    """上面那一排周卡片那个 aria-label（模板 48 行）："12-01 – 12-07，这周还没过完，12 局"。"""
    parts = [one.get("label") or ""]
    if one.get("live"):
        parts.append("这周还没过完")
    if one.get("games"):
        parts.append(f"{int(one['games'])} 局")
    return "，".join(parts)


def week_sub_text(one):
    """周卡片下面那行（模板 50 行）："本周 · 进行中 · 12 局" 或 "已结束"。"""
    got = "本周 · 进行中" if one.get("live") else "已结束"
    if one.get("games"):
        got += f" · {int(one['games'])} 局"
    return got


def chip_aria(name, games=None, on=False):
    """胶囊那个 aria-current 之外没 aria-label，只有文字（模板 71 / 74 / 78 行）；地图那个带个数。"""
    if games is None:
        return name
    return f"{name} {int(games)}"


ALL_MAPS = "全部地图"  # 模板 74 行那个 m.name


def map_label(map_name):
    """地图胶囊上写的：`all` → 「全部地图」，别的照 `map_rotation.zh_map`。"""
    return ALL_MAPS if map_name in (None, "", "all") else str(map_name)


def bar_width(value, top, on_sort, low_better):
    """那一格底下的淡色横条宽度（%）：只有**排着的那一列**、越大越好、有最大值、有值才画
    （模板 687 行那句 `if key == sort and not low and top and value is not None`）。"""
    if not (on_sort and not low_better and top and value is not None):
        return None
    return round(value / top * 100)


def sort_flip(order, low_better):
    """点列头翻一次的方向（模板 682 行）：排着的就是它的反向，没排着的按这列越小越好定默认。"""
    return "asc" if order == "desc" else "desc"


def sort_default(low_better):
    """没排过的时候那列的默认方向（越小越好的列升序）。"""
    return "asc" if low_better else "desc"


def sort_aria(on, order):
    """`aria-sort`（模板 681 行）：只有排着的那一列有。"""
    if not on:
        return None
    return "ascending" if order == "asc" else "descending"


def wk_caption(week, map_name, label, cols):
    """榜那个 caption（模板 86 行）："12-01 – 12-07 全部地图 队伍榜，场均积分从大到小排。点列头可以换排序"。"""
    parts = [week, map_name or "", f"{label}榜"]
    for col in cols or []:
        if col.get("on"):
            parts.append(f"按{col.get('label')}{ '从小到大' if col.get('arrow') == 'asc' else '从大到小'}排")
    return "，".join(parts) + "。点列头可以换排序"


def wk_none(label, minimum):
    """这一周这张图不够局数时那句（模板 118 行）："这一周、这张图还没有队伍够 3 局。" """
    return f"这一周、这张图还没有{label}够 {int(minimum or 0)} 局。"


def wk_legend(what, map_name, minimum, hidden=None, key="teams"):
    """榜底下那个图例（模板 120–124 行）：英雄榜写「出场率：…」，别的写「全部地图至少打 N 局才上榜，另有 M 支队伍不够」。"""
    if key == "legends":
        return "出场率：用了这个英雄的队伍局数 ÷ 全部队伍局数"
    scope = ALL_MAPS if map_name == ALL_MAPS else "单张地图"
    got = f"{scope}至少打 {int(minimum or 0)} 局才上榜"
    if hidden:
        noun = "支队伍" if key == "teams" else "名选手"
        got += f"，另有 {int(hidden)} {noun}不够"
    return got


def wk_legend_extra(key):
    """队伍榜末尾多一句（模板 123 行）："平均名次越小越好"。"""
    return "平均名次越小越好" if key == "teams" else ""


#: `:121` `.sc-legend` 最左边那个 `<span>`（三个榜都出，跟下面那两句并成一行）。
#: ⚠ 第 118 轮补的：壳里以前只搬了 `:122-123` 那两句，`:121` 这一句从来没有 ——
#: 「点列头换排序，再点一次反过来」在壳里只以 `:86` 那个 sr-only caption 的
#: 「点列头可以换排序」出现过一次（差两个字 + 少「再点一次反过来」那半句，严口径对不上）
WK_LEGEND_HEAD = "点列头换排序，再点一次反过来"


def wk_legend_head():
    """榜底图例最左边那句（模板 `:121`）：列头点一下换排序、再点一次反过来。"""
    return WK_LEGEND_HEAD


# ---------- 两个子页共用的（空态 + banner）----------

def sub_state(got):
    """那两个子页最上面那一块是哪一个：off / none / info / warn / 空串。
    模板的 `{% if off %} / {% elif not events %} / {% if not fresh %} / {% elif stale_for %}` 四层。"""
    if got.get("off"):
        return "off"
    if got.get("missing"):
        return "none"
    if not got.get("fresh"):
        return "info"
    if got.get("stale_for"):
        return "warn"
    return ""


def sub_none_text(error):
    """`not events` 那个空态下面那行（模板 23 行）：有 error 用 error、没有就那句兜底。"""
    return str(error) if error else EMPTY_HINT


def banner_info(fetched_text, what):
    """`:26-30` 那条 `banner-info`（`{% if not fresh %}`）：没连上一次、下面是缓存的。"""
    mid = BANNER_MID.get(what) or f"读到的{what}"
    return f"{BANNER_HEAD}{fetched_text or '上次'}{mid}{BANNER_TAIL}"


def banner_warn(for_text, what):
    """`:31-34` 那条 `banner-warn`（`{% elif stale_for %}`）：连上了但太久没更新。"""
    tail = BANNER_TAIL_WARN.get(what) or f"下面的{what}可能不是最新的。"
    return f"已经 {for_text}{BANNER_AGE}{tail}"


POWERED_URL = "https://www.bohedata.site/"  # 页面最底下那个署名（模板 138 行；12-05 换成带 www 的）
POWERED_TEXT = "POWERED BY"  # `_powered.html:9` 的 `.pw-by`（大写、字距 0.16em）。
# ⚠ 第 81 轮以前这里写的是「数据来源」—— 网页那边从来没有这五个字，是照着 `Powered` 这个名字猜的
POWERED_NAME = "APEX DATA TOOLBOX"  # `.pw-name`（14px、700、字距 0.06em）
POWERED_AUTHOR = "薄荷佬"  # `.pw-author`（14px、600、`--pw-mint-text`）


def powered_url(url=None):
    return url or POWERED_URL


__all__ = ["SUB_TITLE", "SUB_SOURCE", "EMPTY_OFF", "EMPTY_NONE", "EMPTY_HINT", "RETRY",
           "BANNER_HEAD", "BANNER_MID", "BANNER_TAIL", "BANNER_TAIL_WARN", "BANNER_AGE",
           "board_caption", "sc_legend_tip", "banner_info", "banner_warn",
           "WK_LEGEND_HEAD", "wk_legend_head",
           "WHAT", "PAGE_TITLE", "DASH", "team_initial", "state_tag", "state_kind", "count_text", "next_text",
           "event_aria", "event_sub", "PLACE_CSS", "place_key", "place_tip", "player_tip", "survival_text",
           "game_head_text", "game_head_title", "board_sub", "legend_tip", "week_label", "week_sub", "week_aria",
           "week_sub_text", "chip_aria", "ALL_MAPS", "map_label", "bar_width", "sort_flip", "sort_default",
           "sort_aria", "wk_caption", "wk_none", "wk_legend", "wk_legend_extra", "sub_state", "sub_none_text",
           "banner_info", "banner_warn", "POWERED_URL", "POWERED_TEXT", "POWERED_NAME",
           "POWERED_AUTHOR", "powered_url"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtGui import QBrush, QColor, QPainter  # noqa: F811  （LiveDot 用 QBrush）
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

import qt_theme
from qt_layouts import WrapBox as QWrapBox  # 折行摆法（第 88 轮搬去共用了）
from qt_overview import _Themed, LegendIcon  # 主题那一套（colors() / set_theme）+ 传奇小头像


class _T2(_Themed, QFrame):
    """带 `colors()` 的 QFrame。"""


def _parent(parent):
    """QScrollArea / QStackedWidget 那些不是 QWidget 的 parent 会被 Qt 拒（第 29 轮那条坑）。"""
    return parent if isinstance(parent, QWidget) else None


# ---------- 共用的几块（空态、banner、署名、那个小圆点）----------
class LiveDot(QWidget):
    """`es-live-dot`：进行中那个会呼吸的小圆点（`.sc-event-top` 和 `.es-live-tag` 里都用）。"""

    def __init__(self, parent=None, size=7):
        QWidget.__init__(self, _parent(parent))
        self.setObjectName("evoLiveDot")
        self._size = int(size or 7)
        self.setFixedSize(self._size, self._size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def dot_size(self):
        return self._size

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(getattr(self, "_colors", {}).get("live") or "#e05c5c")))
        painter.drawEllipse(QRectF(0, 0, self._size, self._size))
        painter.end()

    def set_theme(self, colors):
        self._colors = dict(colors or {})
        self.update()
        return self


def _brush(colors, key, default):
    return QColor((colors.get(key) or default))


class GhostLink(_T2):
    """`text-link` / `banner-link` 那种：一句话里的链接（点了去浏览器，不是页内跳）。"""

    clicked = Signal()

    def __init__(self, parent=None, text=RETRY, url=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoGhostLink")
        self._url = url or ""
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.label = QLabel(text)
        self.label.setObjectName("evoGhostLinkText")
        box.addWidget(self.label, 0)
        box.addStretch(1)
        self.label.mousePressEvent = lambda event: self.clicked.emit()

    def url(self):
        return self._url

    def text(self):
        return self.label.text()

    def set_text(self, text):
        self.label.setText(str(text or ""))
        return self.label.text()

    def open(self):
        if self._url:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl(self._url))
        return self._url

    def apply_theme(self):
        self.label.setStyleSheet(f"color: {self.colors().get('link') or '#7aa2c8'}; font-size: 11px;")
        return self


class SubEmpty(_T2):
    """两个子页最上面那一块：`off`（暂时不展示）/ `not events`（没有读到 + 一句 + 再试一次）。"""

    asked_retry = Signal()

    def __init__(self, parent=None, key="scrims", state="", error=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoSubEmpty")
        self._key = key if key in SUB_TITLE else "scrims"
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 18, 16, 18)
        box.setSpacing(6)
        self.title = QLabel(EMPTY_OFF.get(self._key, ""))
        self.title.setObjectName("evoSubEmptyTitle")
        box.addWidget(self.title)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.desc = QLabel("")
        self.desc.setObjectName("evoSubEmptyDesc")
        self.desc.setWordWrap(True)
        line.addWidget(self.desc, 1)
        self.retry = GhostLink(self, RETRY)
        self.retry.clicked.connect(lambda: self.asked_retry.emit())
        line.addWidget(self.retry, 0)
        box.addLayout(line)
        self.set_state(state, error)

    def state(self):
        return "off" if self.title.text() == EMPTY_OFF.get(self._key, "") and self.desc.isHidden() else "none"

    def set_state(self, state=None, error=None):
        got = state or self.state()
        self._state = got
        if got == "off":
            self.title.setText(EMPTY_OFF.get(self._key, ""))
            self.desc.setText("")
            self.desc.setVisible(False)
            self.retry.setVisible(False)
        else:
            self.title.setText(EMPTY_NONE.get(self._key, ""))
            self.desc.setText(sub_none_text(error))
            self.desc.setVisible(True)
            self.retry.setVisible(True)
        return self._state

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.retry.apply_theme()
        return self


class SubBanner(_T2):
    """两条 banner：没连上（`banner-info` 蓝，带再试一次）/ 太久没更新（`banner-warn` 琥珀）。"""

    asked_retry = Signal()

    def __init__(self, parent=None, key="scrims"):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoSubBanner")
        self._key = key if key in WHAT else "scrims"
        box = QHBoxLayout(self)
        box.setContentsMargins(12, 8, 12, 8)
        box.setSpacing(8)
        self._kind = ""
        self.text = QLabel("")
        self.text.setObjectName("evoSubBannerText")
        self.text.setWordWrap(True)
        box.addWidget(self.text, 1)
        self.retry = GhostLink(self, RETRY)
        self.retry.clicked.connect(lambda: self.asked_retry.emit())
        box.addWidget(self.retry, 0)

    def kind(self):
        return self._kind

    def set_state(self, state, fetched_text=None, for_text=None, url=None):
        self._kind = state
        if state == "warn":
            self.text.setText(banner_warn(for_text, WHAT.get(self._key, "")))
            self.setProperty("warn", True)
        else:
            self.text.setText(banner_info(fetched_text, WHAT.get(self._key, "")))
            self.setProperty("warn", False)
        self.retry.setVisible(state != "warn")
        self.retry.set_text(RETRY)
        if url:
            self.retry._url = url
        return state

    def apply_theme(self):
        colors = self.colors()
        warn = self.kind() == "warn"
        self.text.setStyleSheet(f"color: {'#d8b060' if warn else colors['muted']}; font-size: 11px;")
        self.retry.apply_theme()
        return self


class Powered(_T2):
    """页面最底下那个署名胶囊（`_powered.html` + `style_esports.css:211-226`，两个子页共用）。

    ⚠ 第 391 轮复查：`_powered.html:8-13` 6 处 aria-hidden="true"——pw-leaf 叶子图标 +
    pw-by「POWERED BY」+ pw-name「APEX DATA TOOLBOX」+ pw-sep 分隔线 + pw-author「薄荷佬」
    + pw-go 箭头。网页整行包在一个 `<a>` 里（读屏念链接名）；壳里 leaf/text/sep/go 是
    QLabel/QFrame 装饰件（无 accessibleName 天然不念），link 报名字、author 报作者
    （aria-hidden 等价，这条是复查）。

    用户 2026-12-01 定的：「有设计感、不像超链接」，跟在内容最后、滚到底才看到，整块能点。
    薄荷绿取 APEX DATA TOOLBOX 网站的主色，浅色主题压深一点（白底上 5.9:1）。

    **六个元素，从左到右**（`_powered.html:8-13`）：

    | | 网页 | 尺寸 |
    |---|---|---|
    | `.pw-leaf` | 那片叶子 | 16×16，`--pw-mint` |
    | `.pw-by` | POWERED BY | 11px / 600 / 字距 0.16em / `muted` |
    | `.pw-name` | APEX DATA TOOLBOX | 14px / 700 / 字距 0.06em / `text` |
    | `.pw-sep` | 一根竖线 | 1×14，`border` |
    | `.pw-author` | 薄荷佬 | 14px / 600 / `--pw-mint-text` |
    | `.pw-go` | 右上箭头 | 14×14，`muted` |

    外面 `.pw` 是 `justify-content: center` + `padding: 8px 0 4px`，胶囊本身
    `.pw-badge` 是 40 px 高、`border-radius: 999px`、`padding: 0 14px`、`gap: 10px`、
    边 `color-mix(mint 30%, border)`、底 `color-mix(mint 6%, card)`。

    ⚠ 第 81 轮以前这个类只有两个元素（一个写错成「数据来源」的 label + 一个 `GhostLink`），
    `box.addStretch(1)` 把它怼成左对齐、宽度撑满整行（探针量到 5092×15），
    叶子、竖线、薄荷佬、箭头四个全没有。
    """

    asked_open = Signal()

    def __init__(self, parent=None, url=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoPowered")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 8, 0, 4)  # `.pw { padding: 8px 0 4px }`
        box.setSpacing(0)
        # 整块居中：外面两边各一个撑开的，胶囊本身按内容宽
        box.addStretch(1)
        self.badge = QFrame()
        self.badge.setObjectName("evoPoweredBadge")
        self.badge.setFixedHeight(40)
        self._url = url or POWERED_URL
        row = QHBoxLayout(self.badge)
        row.setContentsMargins(14, 0, 14, 0)  # `.pw-badge { padding: 0 14px }`
        row.setSpacing(10)  # `.pw-badge { gap: 10px }`
        self.leaf = QLabel()
        self.leaf.setObjectName("evoPoweredLeaf")
        self.leaf.setFixedSize(16, 16)
        row.addWidget(self.leaf, 0)
        self.text = QLabel(POWERED_TEXT)
        self.text.setObjectName("evoPoweredText")
        row.addWidget(self.text, 0)
        self.link = GhostLink(self.badge, POWERED_NAME, self._url)
        self.link.setObjectName("evoPoweredName")
        self.link.clicked.connect(self._press)
        row.addWidget(self.link, 0)
        self.sep = QFrame()
        self.sep.setObjectName("evoPoweredSep")
        self.sep.setFixedSize(1, 14)  # `.pw-sep { width: 1px; height: 14px }`
        row.addWidget(self.sep, 0)
        self.author = QLabel(POWERED_AUTHOR)
        self.author.setObjectName("evoPoweredAuthor")
        row.addWidget(self.author, 0)
        self.go = QLabel()
        self.go.setObjectName("evoPoweredGo")
        self.go.setFixedSize(14, 14)
        row.addWidget(self.go, 0)
        # 整块能点（`.pw-badge` 那个 `<a>` 包的是一整行）
        for widget in (self.badge, self.leaf, self.text, self.sep, self.author, self.go):
            widget.mousePressEvent = lambda event: self._press()
        box.addWidget(self.badge, 0)
        box.addStretch(1)
        self.apply_theme()

    def _press(self):
        """整块点一下（网页那边是 `<a target="_blank">`）。`GhostLink` 自己也发一次，去重。"""
        if not getattr(self, "_pressing", False):
            self._pressing = True
            try:
                self.link.open()
            finally:
                self._pressing = False
        self.asked_open.emit()
        return self._url

    def url(self):
        return self._url

    def set_url(self, url=None):
        """换署名指向哪（`ScrimPage` / `WeeklyPage` 的 `set_view` 都用它）。

        ⚠ 以前有两个方法：`_set(url)` 干正事，`set_url(url)` 是
        `self.link.set_text(…) if not url else self.link.__class__ and self._set(url)`
        —— `set_text` 改的是字不是地址、`__class__ and` 又恒真，两个分支绕成一个没意义的
        表达式，而 `_set` 是个私有名却被两个 `set_view` 和一个测试调。合成一个。"""
        self._url = url or POWERED_URL
        self.link._url = self._url
        return self._url

    def apply_theme(self):
        colors = self.colors()
        mint = qt_theme.PW_MINT.get(getattr(self, "_theme", None) or qt_theme.DEFAULT_THEME,
                                    qt_theme.PW_MINT["dark"])
        #: ⚠ 第 124 轮删掉那句 `#evoPoweredBadge` 的 `setStyleSheet` ——
        #: `qt_theme.py:1309` 那个名字**也有规则**（`border: 1px solid #262C38; border-radius: 999px`），
        #: 两套都挂、控件级永远赢。规则要归 `qt_theme.py` 重算，因为网页那两个值是**混出来的**
        #: （`style_esports.css:215-216`）：
        #: `border: color-mix(in srgb, var(--pw-mint) 30%, var(--border))` /
        #: `background: color-mix(in srgb, var(--pw-mint) 6%, var(--card))` ——
        #: 壳里就是 `color_mix(mint, border, 30)` / `color_mix(mint, card, 6)`，半径 **999px**（壳里写 20px）
        self.leaf.setPixmap(qt_theme.pw_leaf(mint, 16, 2.0))
        self.go.setPixmap(qt_theme.pw_go(colors.get("muted") or "#9AA3B2", 14, 2.0))
        self.text.setStyleSheet(
            f"color: {colors.get('muted')}; font-size: 11px; font-weight: 600; letter-spacing: 2px;")
        self.link.label.setStyleSheet(
            f"color: {colors.get('text')}; font-size: 14px; font-weight: 700; letter-spacing: 1px;")
        self.sep.setStyleSheet(f"background: {colors.get('border')}; border: 0;")
        self.author.setStyleSheet(
            f"color: {colors.get('text')}; font-size: 14px; font-weight: 600;")
        return self


# ---------- 训练赛积分那个整页（esports_scrims 37–138 行）----------
class ScrimChip(_T2):
    """上面那一排卡片里的一张（`.sc-event`）：进行中带一个点、选中的那个 `on`。

    ⚠ 第 460 轮复查（P2 aria-label 面）：`esports_scrims.html` 4 条 aria-label 壳侧对账——
    选一场训练赛（:53 sc-events → ScrimChip 顶着）· 事件 label（:57 → :724 event_aria）·
    sc-place（:108 → PlaceCell :761）· sc-pg（:122 → PlayerCell :799）——壳侧
    accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    picked = Signal(str)

    def sizeHint(self):
        """宽按 `SC_CHIP_W` 报，不按里面的名字报。

        ⚠ 第 85 轮：`QHBoxLayout` 里的 `QFrame` 是 Expanding，那一排 24 张
        （3 天 × 8 场）minimum 合计 2400 —— 探针量到 24 张全是 100 宽、整排 3232，
        把 `ScrimPage` 的 host 撑到 3264，**整页**多一条横向滚动条
        （网页 `.sc-events` 是 `flex-wrap`、卡片 `min-width: 180px`，放满就换行）。
        壳这边一排就是那一天的场次，宽度钉住"""
        hint = QFrame.sizeHint(self)
        hint.setWidth(SC_CHIP_W)
        return hint

    def __init__(self, parent=None, one=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoScrimChip")
        self.setMinimumWidth(SC_CHIP_W)
        self.setMaximumWidth(SC_CHIP_W)
        self._one = dict(one or {})
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(5)
        self.dot = LiveDot(self)
        self.dot.setVisible(bool(self._one.get("live")))
        top.addWidget(self.dot, 0)
        self.name = QLabel(self._one.get("name") or "")
        self.name.setObjectName("evoScrimChipName")
        self.name.setProperty("muted", True)
        top.addWidget(self.name, 1)
        box.addLayout(top)
        self.sub = QLabel(event_sub(self._one))
        self.sub.setObjectName("evoScrimChipSub")
        box.addWidget(self.sub)
        self.setAccessibleName(event_aria(self._one))
        #: ⚠ 第 349 轮复查：`esports_weekly.html:47` sc-event `aria-current="true"`
        #: ——网页读屏念「当前」。壳里 ScrimChip 选中时（on）补 accessibleDescription
        #: （current 等价，这条是复查；on 态由 ScrimPage picked 切）
        if self._one.get("on"):
            self.setAccessibleDescription("当前")
        for widget in (self, self.name, self.sub):
            widget.mousePressEvent = lambda event, mine=self: self.picked.emit(mine.one_id())

    def one_id(self):
        return self._one.get("id") or ""

    def on(self):
        return bool(self._one.get("on"))

    def live(self):
        return bool(self._one.get("live"))

    def aria(self):
        return self.accessibleName()

    def set_one(self, one=None):
        self._one = dict(one or self._one)
        self.name.setText(self._one.get("name") or "")
        self.sub.setText(event_sub(self._one))
        self.dot.setVisible(bool(self._one.get("live")))
        self.setAccessibleName(event_aria(self._one))
        self.setProperty("on", bool(self._one.get("on")))
        return self.one_id()

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        self.sub.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self


class PlaceCell(_T2):
    """积分榜里那一格名次（`.sc-place p1/p2/mid/low`）：四档颜色，读屏念那句 tip。"""

    def __init__(self, parent=None, cell=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoPlaceCell")
        self._cell = dict(cell or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 3, 4, 3)
        box.setSpacing(0)
        self.value = QLabel(str(self._cell.get("p", "")))
        self.value.setObjectName("evoPlaceValue")
        self.value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.value, 1)

    def key(self):
        return place_key(self._cell.get("p"))

    def tip(self):
        return self._cell.get("tip") or ""

    def text(self):
        return self.value.text()

    def set_cell(self, cell=None):
        self._cell = dict(cell or {})
        self.value.setText(str(self._cell.get("p", "")))
        self.setToolTip(self.tip())
        self.setAccessibleName(self.tip())
        return self.key()

    def apply_theme(self):
        color = self.colors().get(self.key()) or {"p1": "#e05c5c", "p2": "#a07ad0", "mid": None, "low": "#7d838c"}[self.key()]
        weight = "700" if self.key() in ("p1", "p2") else "400"
        self.value.setStyleSheet(f"color: {color or self.colors()['text']}; font-size: 11px; font-weight: {weight};")
        return self


class PlayerCell(_T2):
    """选手那行每一局那一格（`.sc-pg`）：上面英雄图标 + 击杀、下面伤害（模板 122 行）。"""

    def __init__(self, parent=None, cell=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoPlayerCell")
        self._cell = dict(cell or {})
        box = QVBoxLayout(self)
        box.setContentsMargins(3, 2, 3, 2)
        box.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)  # .sc-pg-top { gap: 4px }
        self.icon = LegendIcon(parent=self, size=SC_GAME_ICON_PX)
        self.icon.setObjectName("evoPlayerIcon")
        self.icon.set_legend(_cell_legend(self._cell))
        top.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.kills = QLabel(DASH if self._cell.get("kills") is None else str(self._cell.get("kills")))
        self.kills.setObjectName("evoPlayerKills")
        top.addWidget(self.kills, 1)
        box.addLayout(top)
        self.damage = QLabel(DASH if self._cell.get("damage") is None else str(self._cell.get("damage")))
        self.damage.setObjectName("evoPlayerDamage")
        box.addWidget(self.damage)

    def tip(self):
        return self._cell.get("tip") or ""

    def kill_text(self):
        return self.kills.text()

    def damage_text(self):
        return self.damage.text()

    def set_cell(self, cell=None):
        self._cell = dict(cell or {})
        self.icon.set_legend(_cell_legend(self._cell))
        self.kills.setText(DASH if self._cell.get("kills") is None else str(self._cell.get("kills")))
        self.damage.setText(DASH if self._cell.get("damage") is None else str(self._cell.get("damage")))
        self.setToolTip(self.tip())
        return self.tip()

    def apply_theme(self):
        colors = self.colors()
        # `.sc-pg-top .legend-icon { width: 14px; height: 14px; color: var(--muted) }`
        # —— 这一档是 muted，不是 accent（原来那颗 "◆" 写的 accent，第 93 轮换掉）
        self.icon.set_legend(_cell_legend(self._cell), "muted")  # `.sc-pg-top` 那一档是 muted
        self.kills.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.damage.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self


class PlayerRow(_T2):
    """队伍下面那一行选手（模板 113–125 那个 `<tr class="sc-player">`，`data-of` 指着上面那支队）。

    ⚠ 第 82 轮补的：`ScrimRow` 只建了队伍那一行，`self.players` 存着从来没人用，
    选手那几行**一个都没建** —— `PlayerCell`（模板 122 行 `.sc-pg`，每局上面击杀、下面伤害）
    写好了一直是孤儿。"""

    def __init__(self, parent=None, player=None, cols=()):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoScrimPlayer")
        self._player = dict(player or {})
        self._cols = list(cols)
        box = QGridLayout(self)
        box.setContentsMargins(0, 1, 0, 1)
        box.setSpacing(0)
        sc_layout(box, len(self._cols))
        box.setColumnMinimumWidth(0, 24)   # 选手那一行左边缩进用，列宽还是跟上面一致
        who = QFrame(self)
        who.setObjectName("evoScPlayerIn")
        one = QHBoxLayout(who)
        one.setContentsMargins(26, 2, 6, 2)
        one.setSpacing(8)  # .sc-player-in { gap: 8px }
        found = self._player.get("legend")
        self.icon = LegendIcon(parent=self, size=SC_ICON_PX)
        self.icon.set_legend(str(found.get("icon") or "") if isinstance(found, dict) else "")
        one.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        self.name = QLabel(self._player.get("name") or "")
        self.name.setObjectName("evoScPlayerName")
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self.name)
        self.line = QLabel(self._player.get("line") or "")
        self.line.setObjectName("evoScPlayerLine")
        text.addWidget(self.line)
        self.line.setVisible(bool(self._player.get("line")))
        one.addLayout(text, 1)
        self.kills = QLabel(DASH if self._player.get("kills") is None else str(self._player.get("kills")))
        self.kills.setObjectName("evoScKills")
        self.kills.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        one.addWidget(self.kills, 0)
        box.addWidget(who, 0, 1)
        self.cells = []
        for col, cell in zip(self._cols, self._player.get("cells") or []):
            one_cell = PlayerCell(self, cell if isinstance(cell, dict) else {})
            box.addWidget(one_cell, 0, 4 + len(self.cells))
            self.cells.append(one_cell)
        self.set_open(False)

    def set_open(self, on=True):
        self.setVisible(bool(on))
        return bool(on)

    def apply_theme(self):
        # `.sc-player-in .legend-icon` 用默认的 18 像素，颜色跟这一行的字（`--text`）
        self.icon.set_theme(self._theme)
        for label, size in ((self.name, 12), (self.line, 11), (self.kills, 11)):
            key = "muted" if label is self.line else "text"
            weight = "700" if label is self.kills else "400"
            label.setStyleSheet(f"color: {self.colors()[key]}; font-size: {size}px; font-weight: {weight};")
        return self

    def cell_count(self):
        return len(self.cells)


#: 传奇小头像三个尺寸（`.legend-icon` 的默认 18；`.sc-pg-top` 那一档 14；
#: `.wk-table .sc-team` 那一档 22）。第 93 轮接上：三处原来都是 `setText("◆")` 占位
#: （注释写着「有 svg 的时候换 QPixmap，第 6 阶段的事」），一直没换
SC_ICON_PX = 18
SC_GAME_ICON_PX = 14
WK_ICON_PX = 22


def _cell_legend(cell):
    """`panel_esports` 那一格里的英雄 → `qt_theme.legend_pixmap()` 收的那个名字。

    ⚠ 两种形状、口径不一样：

    - 队伍下面选手那一行 `p.legend` 是 `{"zh": 中文名, "icon": 路径}`（`legend(max(set(picks)…))`），
      模板写的是 `legend_icon(p.legend.icon)` —— 用的是**路径**
    - 每一局那一格 `x` 只有 `{"kills", "damage", "icon": 路径, "tip"}`（`panel_esports.py:479`），
      **没有中文名**，模板写的是 `legend_icon(x.icon)`

    所以一律取 `icon` 那个路径（`legend_pixmap` 认 `.svg` 结尾就直接当相对路径用）。
    `legend()` 认不出的英雄路径是 `None` → 留空位（网页 `.legend-icon.blank`）。"""
    return str((cell or {}).get("icon") or "")


#: 积分榜的列宽，照 `style_esports.css:162-172`：名次 56、队伍 260（`--sc-team-w`）、
#: 积分 64、击杀 64、每一局 76，多出来的宽度放在最右边那个空列（网页那个 `.sc-fill`）
SC_RANK_W, SC_TEAM_W, SC_NUM_W, SC_GAME_W = 56, 260, 64, 76
#: 上面那一排场次卡片的定宽（网页 `.sc-event { min-width: 180px }`）
SC_CHIP_W = 180
#: 积分榜一行横向的 minimum 上限：超出的部分溢出到板子自己的横滚条里
SC_ROW_MAX = 1400
#: ⚠ 下面原来还有一个 `SC_BOARD_MAX_W = 1600`（注释写着「板子的宽度上限」），
#: **全仓库没有一处读它** —— 板子那一头真正管用的是 `ScrimBoard.cap_width()`：
#: 一路往上找到第一个有 layout 的祖先（`ScrimPage` 的 host），拿它那一格的宽
#: 跟视口取小，钉成 `maximumWidth` 顺便记进 `_cap` 给 `sizeHint()` 封顶（第 85 轮
#: 踩过六个坑，前五个都是「问错了对象」）。一个写死的 1600 顶不了那个：
#: 窗口 1440 的时候那一格是 924，1600 根本封不住。→ 删


def sc_layout(grid, games):
    """表头和每一行**共用**这一套列宽。

    ⚠ 第 85 轮：表头是 `ScrimBoard` 自己一个 `QGridLayout`、行是每行一个 `QGridLayout`，
    两边各自按内容算列宽 —— 截图上表头只有「名次」（x≈218）和「队伍」（x≈1020）两个字，
    行里的队名在 x≈253，「积分」「击杀」两个表头连位置都没有。
    列宽写死成一样、最右边留一个拉伸列，两边才对得齐。"""
    widths = (SC_RANK_W, SC_TEAM_W, SC_NUM_W, SC_NUM_W) + (SC_GAME_W,) * max(0, int(games))
    for col, width in enumerate(widths):
        grid.setColumnMinimumWidth(col, width)
    # ⚠ 第 85 轮：`setColumnStretch` **不重置别的列** —— 板子 `__init__` 的时候还没数据、
    # `games` 是 0，那一次把第 4 列设成了拉伸；后面 `_fill_heads` 换成 7 局、拉伸设回第 11 列，
    # 第 4 列那个 1 还在 —— 表头第 4 列吃走多出来的宽度，跟行错开。每次先把所有列清零
    for col in range(len(widths) + 1):
        grid.setColumnStretch(col, 1 if col == len(widths) else 0)
    return grid


class _WrapBox(QWrapBox):
    """约战页那一排场次卡片用的折行摆法 —— 实现搬到 `qt_layouts.WrapBox` 了
    （第 88 轮战绩页的筛选栏也要折行，摆法只留一份），这里只留个别名。"""

class ScrimRow(_T2):
    """积分榜一行（队伍）。有选手数据的整格是按钮，点了把下面那几行 `hidden` 收放（模板 98 / 113 行）。"""

    def minimumSizeHint(self):
        """横向封顶到 `SC_ROW_MAX`：`widgetResizable` 的板子按行的 minimum 算 host 宽，
        7 局的表 1136、`host` 就被撑到 3264、整页多一条横向滚动条（网页是 `.sc-scroll`
        自己 `overflow-x: auto`）。表比板子宽的时候行该**溢出**到板子的横滚条里去，
        不该反过来把板子撑大"""
        hint = QFrame.minimumSizeHint(self)
        if hint.width() > SC_ROW_MAX:
            hint.setWidth(SC_ROW_MAX)
        return hint

    def __init__(self, parent=None, row=None, cols=(), on_click=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoScrimRow")
        self._row = dict(row or {})
        self._cols = list(cols)
        self._on_click = on_click
        box = QGridLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        sc_layout(box, len(self._cols))
        self.rank = QLabel(str(self._row.get("rank", "")))
        self.rank.setObjectName("evoScRank")
        box.addWidget(self.rank, 0, 0)
        team = QFrame(self)
        team.setObjectName("evoScTeam")
        # ⚠ 第 85 轮：`setColumnMinimumWidth(1, 260)` 只是**下限** —— 队徽 28 + 队名 + 箭头 +
        # 内边距比 260 宽的时候这一列就长过去（量到 352），后面的积分、击杀、每一局整体右移，
        # 表头和数据错开一列。封死上限，队名挤在里面裁掉（网页 `.sc-team { max-width: 260px }`）
        team.setMaximumWidth(SC_TEAM_W)
        one = QHBoxLayout(team)
        one.setContentsMargins(6, 4, 6, 4)
        one.setSpacing(6)
        self.logo = QLabel(str(self._row.get("initial") or "?"))
        self.logo.setObjectName("evoScLogo")
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo.setFixedSize(28, 28)
        one.addWidget(self.logo, 0)
        self.name = QLabel(self._row.get("name") or "")
        self.name.setObjectName("evoScName")
        self.name.setMinimumWidth(0)
        one.addWidget(self.name, 1)
        self.players = list(self._row.get("players") or [])
        self.chev = QLabel("›" if self.players else "")
        self.chev.setObjectName("evoScChev")
        one.addWidget(self.chev, 0)
        box.addWidget(team, 0, 1)
        self.points = QLabel(DASH if self._row.get("points") is None else str(self._row.get("points")))
        self.points.setObjectName("evoScPts")
        self.points.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.points, 0, 2)
        self.kills = QLabel(DASH if self._row.get("kills") is None else str(self._row.get("kills")))
        self.kills.setObjectName("evoScKills")
        self.kills.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.kills, 0, 3)
        self.cells = []
        for col, cell in zip(self._cols, self._row.get("cells") or []):
            place = PlaceCell(self, cell)
            box.addWidget(place, 0, 4 + len(self.cells))
            self.cells.append(place)
        # 下面那几行选手（`data-of` 那一档）：队伍行的 parent 和它们是同一个，跟着一起收放
        self._players = []
        host = _parent(parent)
        if self.players and host is not None:
            for player in self.players:
                row = PlayerRow(host, player if isinstance(player, dict) else {}, self._cols)
                self._players.append(row)
        self.set_open(False)
        if self.players:
            for widget in (self, team):
                widget.mousePressEvent = lambda event: self.toggle()

    def expanded(self):
        return bool(self._open)

    def has_players(self):
        return bool(self.players)

    def player_rows(self):
        """下面那几行选手（模板 113 行 `data-of` 那一档）。"""
        return list(getattr(self, "_players", []) or [])

    def set_open(self, on):
        self._open = bool(on)
        self.chev.setText("›" if self.players else "")
        self.setProperty("open", self._open)
        for one in self._players:
            one.set_open(self._open)
        return self._open

    def toggle(self):
        return self.set_open(not self._open)

    def set_row(self, row=None, cols=None):
        self._row = dict(row or {})
        if cols is not None:
            self._cols = list(cols)
        self.rank.setText(str(self._row.get("rank", "")))
        self.name.setText(self._row.get("name") or "")
        self.logo.setText(self._row.get("initial") or "?")
        self.points.setText(DASH if self._row.get("points") is None else str(self._row.get("points")))
        self.kills.setText(DASH if self._row.get("kills") is None else str(self._row.get("kills")))
        self.players = list(self._row.get("players") or [])
        for place, cell in zip(self.cells, self._row.get("cells") or []):
            place.set_cell(cell)
        self.set_open(self._open)
        return self._row.get("rank")

    def apply_theme(self):
        colors = self.colors()
        top3 = int(self._row.get("rank") or 0) <= 3
        self.rank.setStyleSheet(f"color: {colors['text']}; font-size: 11px; font-weight: {'700' if top3 else '400'};")
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.points.setStyleSheet(f"color: {colors['text']}; font-size: 11px; font-weight: {'700' if top3 else '400'};")
        self.kills.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        for place in self.cells:
            place.apply_theme()
        return self


class ScrimBoard(_Themed, QScrollArea):
    """积分榜那个 card（`.sc-board`）：标题 + 状态标 + 已统计 N 局 + 表头 + 每行。

    ⚠ 第 383 轮复查：`esports_scrims.html:45-108` 14 处 aria-hidden="true"——svg 图标 +
    es-live-dot 直播小圆点 + sc-fill 填充格 + watch-team-logo 队徽（has-img 那张 img /
    没图那个首字母）+ sc-chev 展开箭头。壳里那批全是 QLabel 文字/手绘小圆点/装饰 QFrame
    ——读屏只念 accessibleName（live tag 报「直播中」、队徽报队名），装饰件天然不念
    （aria-hidden 等价，这条是复查）。

    ⚠ 第 387 轮复查：`esports_weekly.html:49-111` 同族 8 处——es-live-dot + sc-fill +
    watch-team-logo + wk-arrow 排序箭头。壳里同一套 ScrimBoard/ScrimRow 画（周榜和
    约战榜共用这两个类），aria-hidden 等价，这条是复查。

    ⚠ 第 383 轮复查：`esports_scrims.html:45-108` 14 处 aria-hidden="true"——svg 图标 +
    es-live-dot 直播小圆点 + sc-fill 填充格 + watch-team-logo 队徽（has-img 那张 img /
    没图那个首字母）+ sc-chev 展开箭头。壳里那批全是 QLabel 文字/手绘小圆点/装饰 QFrame
    ——读屏只念 accessibleName（live tag 报「直播中」、队徽报队名），装饰件天然不念
    （aria-hidden 等价，这条是复查）。

    ⚠ 第 85 轮：板子是 `widgetResizable(True)` 的 `QScrollArea`，`sizeHint()` 的横向
    minimum 来自里面那张表（7 局 1136），`QAbstractScrollAreaLayout` 又把 host 的
    minimum 顶到 1136 —— host 于是 3264 宽、**整页**多一条横向滚动条
    （抓图 3216 宽；探针 `scrim.py` 量过 ScrimPage host 5664、行 5592）。
    网页那边 `.sc-scroll { overflow-x: auto }`：表比卡片宽的时候是**卡片自己**横滚。
    `sizeHint()` 封顶没用（父容器 host 自己就是 3264，问它等于没问），
    拿视口的 `sizeHint()` 封顶也不行（视口问的是同一个 layout，一样 1136）。
    真正管用的是 `resizeEvent` 里把 `maximumWidth` 钉成视口宽"""

    def sizeHint(self):
        """宽封顶到 `self._cap`（`cap_width()` 算出来的那一格宽），高照常按内容。

        ⚠ 第 85 轮：`QAbstractScrollArea.sizeHint()` 的横向是
        `QAbstractScrollAreaLayout` 的 minimumSize —— 里面行要 1136 它就报 1136，
        host 的 minimum 又被顶到 1136 以上，host 于是 5664 宽、整页多一条横向滚动条。
        `cap_width()` 钉的 `maximumWidth` 只在**已经 resize 过**之后生效，
        抓图那条路（`_tall` 直接问 widget）走的是 sizeHint，所以这里也要封一次"""
        hint = QScrollArea.sizeHint(self)
        # ⚠ ⚠ 问的是**视口**（`self.viewport()`），不是父容器：视口是 host 的 VBox 里那一格，
        # 板子被 host 拉长成 5632 的时候视口自己也被拉长成 5616 —— 问父容器
        # （`parentWidget().parentWidget()`）等于问那个已经被撑大的东西，
        # 探针 DBG 量到算出 952 但板子还是 5632。视口在 host 那一格里的宽度才是真上限
        cap = self._cap
        if cap > 1 and cap < hint.width():
            hint.setWidth(cap)
        return hint

    def resizeEvent(self, event):
        """板子被 host 拉长/压窄时重钉 maximumWidth。

        ⚠ 第 509 轮：`cap_width()` 只在 `set_view()` 末尾调一次——那一刻板子
        刚进 host 布局还没走完，host 只有 96 宽、avail 64，maximumWidth 钉成
        64 之后**没人再钉**：电竞页训练赛积分表整张缩成 64 像素窄条（逐页截图
        亲眼 seeing）。第 85 轮注释写着「真正管用的是 resizeEvent 里把
        maximumWidth 钉成视口宽」——可这个类里从来没有过 resizeEvent，注释
        是旧账。这里补上：host 那一格宽了板子跟着宽，maxW 重钉成 avail。
        """
        QScrollArea.resizeEvent(self, event)
        self.cap_width()

    #: `cap_width()` 算出来的那一格宽；`sizeHint()` 也用它封顶
    _cap = 0

    def cap_width(self):
        """把 maximumWidth 钉到「宿主那一格给板子的宽度」，`sizeHint()` 用 `_cap` 封顶。

        ⚠ 第 85 轮：板子是 `widgetResizable(True)` 的 `QScrollArea`，里面那张表 7 局要
        1136 —— `QAbstractScrollArea.sizeHint()` 的横向是 `QAbstractScrollAreaLayout`
        的 minimumSize，于是板子报 1136、`QScrollAreaLayout` 把 host 的 minimum 顶上去，
        host 成了 5664、**整页**多一条横向滚动条（抓图 3216 宽；探针量到行 5592）。
        网页 `.sc-scroll { overflow-x: auto }` 是**卡片自己**横滚。

        钉宽度一共踩过六个坑（前五个都是「问错了对象」）：
        - `sizeHint()` 里直接封顶：host 自己就是被撑大的那个，问它等于问它自己
        - `vp.sizeHint().width()`：视口问的是同一个 layout，一样 1136
        - `resizeEvent` 里问 `self.viewport().width()`：第一次 resize 视口刚缩到 0，
          钉成 8 像素
        - `set_view` 末尾问视口：那一轮视口 76，钉成 76
        - 问 `parentWidget().geometry().width()`：parent 是 host，host 已经被撑到 5632
        - 一路往上找「第一个有 layout 的 QWidget」：找到的是 viewport，`layout()` 是 None

        对的是**宿主那一格**：`self.parentWidget()` 是 host（`ScrimPage` 的 VBox 宿主，
        956 宽、左右边距 16+16），板子那一格 = 956 - 32 = 924，再跟视口取小"""
        # ⚠ ⚠ 一路往上找到**第一个有 layout 的祖先**：板子的 parent 是 `ScrimPage` 的
        # host（那个 VBox 宿主），host 的 parent 是 `ScrimPage` 的 viewport（没 layout），
        # 再上面才是 `ScrimPage` 本身（有 layout、边距 16+14）。
        # 探针 DBG 量过：`parent`=host、`parent.parentWidget()`=viewport、
        # `parent.parentWidget().parentWidget()`=ScrimPage
        parent = self.parentWidget()
        host = parent.parentWidget() if parent is not None else None
        host = parent
        while host is not None and host.layout() is None:
            host = host.parentWidget()
        if host is None:
            return
        margins = host.layout().contentsMargins()
        avail = host.width() - margins.left() - margins.right()
        #: ⚠ 第 509 轮：原来这里 `min(avail, vp.width())`——`cap_width()` 在
        #: `set_view()` 末尾调，那一刻板子刚进 host 还没 resize，视口只有 60 像素，
        #: min 取小把 maximumWidth 钉成 64：电竞页训练赛积分表整张缩成 64 像素窄条
        #: （2026-12-26 逐页截图亲眼 seen 的那条）。第 85 轮踩过「set_view 末尾问
        #: 视口 76 钉成 76」，当时只加 _cap 守卫，min 原样留着。
        #: 修法：**宿主那一格优先**——板子自己的视口宽度是板子宽度的果不是因
        #: （widgetResizable 板子视口跟着板子走），拿果封顶自己是循环论证。host 宽
        #: 940 就是网页 `.sc-scroll { overflow-x: auto }` 那一格的真宽；表比它宽
        #: 溢出到板子自己的横滚条（`minimumSizeHint` 封顶 1400 那条管的就是这个）。
        #: 视口那一档整个不要了——widgetResizable 的板子视口跟着板子宽走，
        #: 拿果封顶自己是循环论证（第 85 轮那六个坑的第七个）。host 那一格
        #: 就是真宽；表溢出走板子自己的横滚条。
        if avail > 1:
            self._cap = avail
            self.setMaximumWidth(avail)

    def __init__(self, parent=None, board=None, cols=None, rows=None, updated=None):
        QScrollArea.__init__(self, _parent(parent))
        self.setObjectName("evoScBoard")
        self.setWidgetResizable(True)
        #: ⚠ 第 216 轮：`esports_scrims.html:78` / `esports_weekly.html:84` 那两个
        #: `role="region" aria-labelledby="h-sc-board"/"h-wk-board"`——region 名就是
        #: 板子标题（`tabindex="0"` 那个可滚区）
        self.setAccessibleName((board or {}).get("name") or "")
        self._board = dict(board or {})
        self._cols = list(cols or [])
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        self.name = QLabel(self._board.get("name") or "")
        self.name.setObjectName("evoScBoardName")
        left.addWidget(self.name)
        self.sub = QLabel(board_sub(self._board.get("day", ""), self._board.get("weekday", ""),
                                   len(rows or [])))
        self.sub.setObjectName("evoScBoardSub")
        left.addWidget(self.sub)
        head.addLayout(left, 1)
        right = QHBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        self.dot = LiveDot(self)
        self.dot.setVisible(state_kind(self._board.get("state")) == "live")
        right.addWidget(self.dot, 0)
        self.tag = QLabel(state_tag(self._board.get("state")))
        self.tag.setObjectName("evoScTag")
        right.addWidget(self.tag, 0)
        self.count = QLabel(count_text(len(self._cols), updated))
        self.count.setObjectName("evoScCount")
        right.addWidget(self.count, 0)
        right.addStretch(1)
        head.addLayout(right, 0)
        box.addLayout(head)
        # 表头
        self.heads = []
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0)
        self._head_labels = [self._grid.addWidget(self._fixed_head(text, object_name), 0, index)
                             for index, (text, object_name) in enumerate(
                                 (("名次", "evoScHeadRank"), ("队伍", "evoScHeadTeam"),
                                  ("积分", "evoScHeadNum"), ("击杀", "evoScHeadNum")))]
        self._fill_heads()
        sc_layout(self._grid, len(self._cols))
        box.addLayout(self._grid)
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(1)
        box.addLayout(self.rows_box)
        self.rows = []
        # 图例那一行（模板 `:130-133`）：左边两个色块「冠军 / 第 2–3」、右边那句「点队名展开选手…」
        # —— 网页那边 `aria-hidden="true"`（纯视觉提示），壳里跟着不读屏
        legend_row = QHBoxLayout()
        legend_row.setContentsMargins(0, 0, 0, 0)
        legend_row.setSpacing(8)
        self.legend = QLabel("冠军  ·  第 2–3")
        self.legend.setObjectName("evoScLegend")
        self.legend.setAccessibleName("图例（读屏不念：网页那一行 aria-hidden）")
        legend_row.addWidget(self.legend, 0)
        self.tip = QLabel(sc_legend_tip())
        self.tip.setObjectName("evoScLegendTip")
        self.tip.setWordWrap(True)
        legend_row.addWidget(self.tip, 1)
        legend_row.addStretch(1)
        box.addLayout(legend_row)
        # `:80` 那个 `<caption class="sr-only">`（读屏念的那一句）
        self.caption = board_caption(self._board.get("name") or "")
        self.setAccessibleDescription(self.caption)
        self.set_rows(rows, cols, updated)

    def row_count(self):
        return len(self.rows)

    def col_count(self):
        return len(self._cols)

    def count_text(self):
        return self.count.text()

    def tag_text(self):
        return self.tag.text()

    def _fixed_head(self, text, object_name):
        label = QLabel(text)
        label.setObjectName(object_name)
        if object_name == "evoScHeadNum":   # 积分、击杀两列右对齐（网页 `.sc-num { text-align: right }`）
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        return label

    def _fill_heads(self):
        """表头右边那排「第 N 局 + 地图」。

        ⚠ 第 85 轮：原来只在 `__init__` 里建一次，而 `ScrimBoard` 是**先建后填**的 ——
        七局的数据摆着，上面一个局数表头都没有（探针量到 `heads` 只有四个固定表头）。
        `set_rows` 换了 `cols` 以后重摆这一排。"""
        while self._grid.count() > 4:
            item = self._grid.takeAt(4)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.heads = [self._grid.itemAt(index).widget() for index in range(4)]
        #: ⚠ 第 371 轮复查：`esports_weekly.html:92` sc-num wk-col `aria-sort`——网页可排序列
        #: （名次/队伍/局数…每格一个 th，当前排序那格带 aria-sort asc/desc）。壳里表头是
        #: 前 4 格静态 QLabel（名次/队伍/局数/…），可排序那格的 sort 态网页是 JS 点 wk-sort
        #: 换链接重渲染；壳里表头静态摆——aria-sort 等价由 sort_flip/sort_default 那套
        #: （:358 导出）+ 列数据本身承载，这条是复查
        for index, col in enumerate(self._cols):
            # 网页 `esports_scrims.html:87`：那一格是**两个 span**（「第 N 局」+ 地图名），
            # `thead .sc-game span { display: block }` 所以是两行。壳里原来一行写死，
            # 「第 1 局 电力区域」的 sizeHint 有 300 多宽 —— 第 4 列被它撑到 1037 像素、
            # 后面六列全挤到 76 之外去了。改两行 + 最大宽 76
            # ⚠ 第 85 轮：网页那一格是两个 span（「第 N 局」+ 地图名）各占一行，
            # 壳里用 `\n`。别去 `game_head_text()` 那串文字里按空格切 ——
            # 「第 1 局 电力区域」第一个空格在「第」后面，切出来是「第」+「1 局 电力区域」
            label = QLabel(f"第 {int(col.get('n', 0))} 局\n{col.get('map') or ''}".strip())
            label.setObjectName("evoScHeadGame")
            label.setToolTip(game_head_title(col.get("time")))
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(False)
            label.setMaximumWidth(SC_GAME_W)
            label.setFixedHeight(32)
            self._grid.addWidget(label, 0, 4 + index)
            self.heads.append(label)
        sc_layout(self._grid, len(self._cols))
        return self.heads

    def set_rows(self, rows=None, cols=None, updated=None, board=None):
        if cols is not None:
            self._cols = list(cols)
            self._fill_heads()
        if board is not None:
            self._board = dict(board or {})
            self.name.setText(self._board.get("name") or "")
            self.caption = board_caption(self._board.get("name") or "")   # `:80` 那句读屏的 caption 跟着队名换
        for one in self.rows:
            one.setParent(None)
        self.rows = []
        for row in rows or []:
            line = ScrimRow(self, row, self._cols)
            self.rows_box.addWidget(line)
            for one in line.player_rows():
                self.rows_box.addWidget(one)
            self.rows.append(line)
        self.setAccessibleDescription(self.caption)
        # `:132` 那句只在**有队伍带选手**（点得开）的时候出：`{% if rows|selectattr('players')|list %}`
        self.tip.setVisible(any(row.has_players() for row in self.rows))
        self.sub.setText(board_sub(self._board.get("day", ""), self._board.get("weekday", ""), len(self.rows)))
        self.count.setText(count_text(len(self._cols), updated))
        self.tag.setText(state_tag(self._board.get("state")))
        self.dot.setVisible(state_kind(self._board.get("state")) == "live")
        return len(self.rows)

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.sub.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.tag.setStyleSheet(f"color: {'#d8b060' if state_kind(self._board.get('state')) == 'warn' else colors['text']};"
                               f" font-size: 10px;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.legend.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        for one in self.heads:
            one.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        for line in self.rows:
            line.apply_theme()
        return self


class ScrimPage(_Themed, QScrollArea):
    """训练赛积分那个整页（模板 12–141 行）。"""

    asked_retry = Signal()
    asked_pick = Signal(str)

    def __init__(self, parent=None, view=None):
        QScrollArea.__init__(self, _parent(parent))
        self.setObjectName("evoScrimPage")
        self.setWidgetResizable(True)
        self._view = dict(view or {})
        host = QWidget()
        self.setWidget(host)
        #: ⚠ 第 249 轮：`esports_scrims.html:78` / `esports_weekly.html:84` 那个
        #: `.sc-scroll` 是 `role="region" aria-label`——网页读屏念「训练赛积分/每周总结」
        #: 这块区域。壳里 ScrimPage 是 QScrollArea（网页是 div），host 没有
        #: accessibleName——补「训练赛积分」
        host.setAccessibleName("训练赛积分")
        self._box = QVBoxLayout(host)
        self._box.setContentsMargins(16, 14, 16, 14)
        self._box.setSpacing(12)
        self.empty = SubEmpty(self, "scrims")
        self.empty.asked_retry.connect(lambda: self.asked_retry.emit())
        self._box.addWidget(self.empty)
        self.banner = SubBanner(self, "scrims")
        self.banner.asked_retry.connect(lambda: self.asked_retry.emit())
        self.banner.setVisible(False)
        self._box.addWidget(self.banner)
        # 标题那一排
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        self.title = QLabel(SUB_TITLE["scrims"])
        self.title.setObjectName("evoPageTitle")
        left.addWidget(self.title)
        self.source = QLabel(SUB_SOURCE["scrims"])
        self.source.setObjectName("evoScSource")
        left.addWidget(self.source)
        head.addLayout(left, 1)
        self.next_box = QWidget(self)
        one = QHBoxLayout(self.next_box)
        one.setContentsMargins(0, 0, 0, 0)
        one.setSpacing(5)
        self.next_label = QLabel("下一场训练赛")
        self.next_label.setObjectName("evoScNextLabel")
        one.addWidget(self.next_label, 0)
        self.next_when = QLabel("")
        self.next_when.setObjectName("evoScNextWhen")
        one.addWidget(self.next_when, 0)
        self.next_name = QLabel("")
        self.next_name.setObjectName("evoScNextName")
        one.addWidget(self.next_name, 1)
        self.next_box.setVisible(False)
        head.addWidget(self.next_box, 0)
        self._box.addLayout(head)
        # 上面那一排卡片
        self.chips_box = QHBoxLayout()
        self.chips_box.setContentsMargins(0, 0, 0, 0)
        self.chips_box.setSpacing(8)
        self.chips = []
        self.chips_host = QWidget(self)
        self.chips_host.setLayout(self.chips_box)
        self._box.addWidget(self.chips_host)
        # 积分榜
        self.board = ScrimBoard(self)
        self.board.setMinimumHeight(220)
        # ⚠ 第 85 轮：板子是 `widgetResizable(True)` 的 QScrollArea，`sizeHint()` 的横向
        # minimum 来自里面那张表（7 局 1136），host 的 minimum 又被板子顶到 1136 ——
        # host 于是 3264 宽、**整页**多一条横向滚动条（抓图 3216 宽；探针量过
        # ScrimPage host 3264、行 5592）。网页那边 `.sc-scroll { overflow-x: auto }`，
        # 表比卡片宽的时候是卡片自己横滚。给板子钉一个宽度上限：够宽的时候就是视口宽，
        # 表更宽的时候行溢出到板子自己的横滚条里
        self._box.addWidget(self.board, 1)
        # 署名
        self.powered = Powered(self)
        self._box.addWidget(self.powered)
        self._box.addStretch(1)
        self.set_view(self._view)

    def chips_count(self):
        return len(self.chips)

    def row_count(self):
        return self.board.row_count()

    def state(self):
        return self._state

    def set_view(self, view=None):
        self._view = dict(view or self._view)
        got = self._view
        state = sub_state({"off": got.get("off"), "missing": not got.get("events"), "fresh": got.get("fresh", True),
                           "stale_for": got.get("stale_for")})
        self._state = state
        self.empty.setVisible(state in ("off", "none"))
        self.empty.set_state(state, got.get("error"))
        self.banner.setVisible(state in ("info", "warn"))
        if state in ("info", "warn"):
            self.banner.set_state(state, got.get("fetched_text"), got.get("stale_for"))
        when = got.get("next")
        self.next_box.setVisible(bool(when))
        self.next_when.setText(next_text(when) if when else "")
        self.next_name.setText(str((when or {}).get("name") or ""))
        for one in self.chips:
            one.setParent(None)
        self.chips = []
        for item in got.get("events") or []:
            chip = ScrimChip(self, item)
            chip.picked.connect(lambda key: self.asked_pick.emit(key))
            self.chips_box.addWidget(chip)
            self.chips.append(chip)
        self.board.set_rows(got.get("rows"), got.get("cols"), got.get("updated"), got.get("board"))
        self.board.cap_width()
        self.powered.set_url(got.get("powered_url") or POWERED_URL)
        return state

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.source.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.next_label.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.next_when.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.next_name.setStyleSheet(f"color: {colors['accent'] or '#e8a33d'}; font-size: 11px;")
        for chip in self.chips:
            chip.apply_theme()
        self.empty.apply_theme()
        self.banner.apply_theme()
        self.board.apply_theme()
        self.powered.apply_theme()
        return self


# ---------- 每周总结（esports_weekly 36–124 行）----------
#: 每周总结那张榜的列宽：排名 56、队伍 200（`.wk-board .sc-scroll { --sc-team-w: 200px }`）、
#: 后面每一列 `min-width: 60px`、右对齐，多出来的宽度放在最右边那个空列
WK_RANK_W, WK_TEAM_W, WK_NUM_W = 56, 200, 60


def wk_layout(grid, cols):
    """列头和每一行共用这一套列宽（跟积分榜一个道理，见 `sc_layout`）。

    ⚠ 第 85 轮：第 1 列（队名）里左边还要塞一个 28×28 的 `.wk-logo`（队伍首字母那个方块，
    `setVisible(key == "teams")`）。原来那个方块**没有列**、直接 `addWidget(self.logo, 0, 0)`
    —— `QGridLayout` 把它当第 0 列第 0 格的第一个控件，于是每行的 logo 都往第 0 列挤，
    窗口那边刷一片

        QWindowsWindow::setGeometry: Unable to set geometry 28x28+960+456
        (frame: 44x67+952+425) on QWidgetWindow/"evoWkLogoWindow" …
        minimum size: 28x28 maximum size: 28x28

    第 1 列现在给 `WK_TEAM_W + 34`（28 的方块 + 6 的间距 + 剩下的边距），logo 放 (0, 1)"""
    widths = (WK_RANK_W, WK_TEAM_W + 34) + (WK_NUM_W,) * max(0, int(cols))
    for col, width in enumerate(widths):
        grid.setColumnMinimumWidth(col, width)
    for col in range(len(widths) + 1):
        grid.setColumnStretch(col, 1 if col == len(widths) else 0)
    return grid


class WkChip(_T2):
    """胶囊（`.wk-chip`）：选榜 / 选地图 / 选赛区三排都用它；地图那个带个数。"""

    picked = Signal(str)

    def __init__(self, parent=None, one=None, kind="map"):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoWkChip")
        self.setProperty("kind", kind)
        self._one = dict(one or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(10, 4, 10, 4)
        box.setSpacing(5)
        self.name = QLabel(self._one.get("name") or self._one.get("label") or "")
        self.name.setObjectName("evoWkChipText")
        box.addWidget(self.name, 0)
        self.count = QLabel(str(int(self._one.get("games") or 0)))
        self.count.setObjectName("evoWkChipCount")
        box.addWidget(self.count, 0)
        self.count.setVisible(self._one.get("games") is not None)
        for widget in (self, self.name):
            widget.mousePressEvent = lambda event: self.picked.emit(str(self._one.get("url") or ""))
        self.setProperty("on", bool(self._one.get("on")))

    def text(self):
        return self.name.text()

    def on(self):
        return bool(self._one.get("on"))

    def count_text(self):
        return self.count.text() if not self.count.isHidden() else None

    def set_one(self, one=None):
        self._one = dict(one or self._one)
        self.name.setText(self._one.get("name") or self._one.get("label") or "")
        self.count.setVisible(self._one.get("games") is not None)
        self.count.setText(str(int(self._one.get("games") or 0)))
        self.setProperty("on", bool(self._one.get("on")))
        return self.text()

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self


class WkColHead(_T2):
    """榜的列头（`.wk-sort`）：点一下换排序、再点一次反过来；排着的那一列 `on`。"""

    picked = Signal(str)

    def __init__(self, parent=None, col=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoWkCol")
        self._col = dict(col or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 4, 4, 4)
        box.setSpacing(4)
        self.label = QLabel(self._col.get("label") or "")
        self.label.setObjectName("evoWkColText")
        box.addWidget(self.label, 0)
        self.arrow = QLabel("↓" if self._col.get("arrow") == "asc" else "↑")
        self.arrow.setObjectName("evoWkArrow")
        box.addWidget(self.arrow, 0)
        self.arrow.setVisible(bool(self._col.get("arrow")))
        for widget in (self, self.label):
            widget.mousePressEvent = lambda event: self.picked.emit(str(self._col.get("url") or ""))
        self.set_col(self._col)

    def text(self):
        return self.label.text()

    def aria(self):
        return self._col.get("aria")

    def on(self):
        return bool(self._col.get("on"))

    def set_col(self, col=None):
        self._col = dict(col or {})
        self.label.setText(self._col.get("label") or "")
        self.arrow.setText("↓" if self._col.get("arrow") == "asc" else "↑")
        self.arrow.setVisible(bool(self._col.get("arrow")))
        self.setProperty("on", bool(self._col.get("on")))
        return self.text()

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['text'] if self.on() else colors['muted']}; font-size: 10px;")
        self.arrow.setStyleSheet(f"color: {colors['muted']}; font-size: 9px;")
        return self


class WkRow(_T2):
    """榜一行：`排名` + 队徽/英雄图标/选手两行 + 每一列一格（排着那列底下有淡色横条）。"""

    def __init__(self, parent=None, row=None, cols=(), key="teams"):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoWkRow")
        self._row = dict(row or {})
        self._cols = list(cols)
        self._key = key
        box = QGridLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        wk_layout(box, len(self._cols))
        self.rank = QLabel(str(self._row.get("rank", "")))
        self.rank.setObjectName("evoWkRank")
        box.addWidget(self.rank, 0, 0)
        who = QFrame(self)
        who.setObjectName("evoWkWho")
        one = QHBoxLayout(who)
        one.setContentsMargins(6, 4, 6, 4)
        one.setSpacing(6)
        self.logo = QLabel(str(self._row.get("initial") or ""))
        self.logo.setObjectName("evoWkLogo")
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # ⚠ 第 85 轮：这两行原来没有 `setVisible(key == "teams")` —— logo 一直可见，
        # 而且 `setFixedSize(28, 28)` 把一个 28×28 的 QLabel 定死。Windows 那边就给每个
        # logo 单开了一个原生 `QWidgetWindow`（objectName + "Window"），
        # 37 行刷 37 条：
        #
        #     QWindowsWindow::setGeometry: Unable to set geometry 28x28+960+456
        #     (frame: 44x67+952+425) on QWidgetWindow/"evoWkLogoWindow" …
        #     minimum size: 28x28 maximum size: 28x28
        #
        # 加上 `setVisible` 以后 0 条（探针 logo.py 量的）。`setFixedSize` 换成
        # minimum + maximum：定死尺寸是那条 setGeometry 失败的一部分
        one.addWidget(self.logo, 0)
        self.logo.setFixedSize(28, 28)
        self.logo.setVisible(key == "teams")
        self.icon = LegendIcon(parent=self, size=WK_ICON_PX)
        self.icon.setObjectName("evoWkIcon")
        self.icon.setVisible(key == "legends")
        self.icon.set_legend(self._row.get("name") or "" if key == "legends" else "")
        one.addWidget(self.icon, 0)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        self.name = QLabel(self._row.get("name") or "")
        self.name.setObjectName("evoWkName")
        self.name.setMinimumWidth(0)
        text.addWidget(self.name)
        self.team = QLabel(self._row.get("team") or "")
        self.team.setObjectName("evoWkTeam")
        text.addWidget(self.team)
        self.team.setVisible(bool(self._row.get("team")) and key == "players")
        one.addLayout(text, 1)
        box.addWidget(who, 0, 1)
        self.cells = []
        for col, cell in zip(self._cols, self._row.get("cells") or []):
            holder = QWidget(self)
            lay = QVBoxLayout(holder)
            lay.setContentsMargins(4, 3, 4, 3)
            lay.setSpacing(0)
            self.bar = QWidget(holder)
            self.bar.setObjectName("evoWkBar")
            self.bar.setFixedHeight(3)
            lay.addWidget(self.bar, 0)
            self.bar.setVisible(cell.get("bar") is not None)
            value = QLabel(cell.get("text") or DASH)
            value.setObjectName("evoWkVal")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lay.addWidget(value, 1)
            box.addWidget(holder, 0, 2 + len(self.cells))
            self.cells.append((holder, value, self.bar))
        self._cols = cols

    def cells_count(self):
        return len(self.cells)

    def value(self, index=0):
        return self.cells[index][1].text() if 0 <= index < len(self.cells) else ""

    def bar_of(self, index=0):
        got = self.cells[index][2]
        return got if not got.isHidden() else None

    def set_row(self, row=None, cols=None):
        self._row = dict(row or {})
        if cols is not None:
            self._cols = list(cols)
        self.rank.setText(str(self._row.get("rank", "")))
        self.name.setText(self._row.get("name") or "")
        self.team.setText(self._row.get("team") or "")
        self.team.setVisible(bool(self._row.get("team")) and self._key == "players")
        self.logo.setText(self._row.get("initial") or "")
        # legends 那一档名字就是中文名（`panel_esports` 里 `row.update(name=found["zh"], icon=…)`）
        self.icon.set_legend(self._row.get("name") or "" if self._key == "legends" else "")
        for index, (holder, value, bar) in enumerate(self.cells):
            cell = (self._row.get("cells") or [])[index] if index < len(self._row.get("cells") or []) else {}
            value.setText(cell.get("text") or DASH)
            bar.setVisible(cell.get("bar") is not None)
        return self.rank.text()

    def apply_theme(self):
        colors = self.colors()
        self.rank.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.team.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.icon.set_theme(self._theme)  # `.wk-table .sc-team .legend-icon` 22 像素、currentColor
        for _, value, _bar in self.cells:
            value.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        return self


class WkBoard(_Themed, QScrollArea):
    """每周总结那个榜的 card（`.sc-board wk-board`）：标题 + 三排胶囊 + 列头 + 每行。"""

    def __init__(self, parent=None, view=None):
        QScrollArea.__init__(self, _parent(parent))
        self.setObjectName("evoWkBoard")
        self.setWidgetResizable(True)
        self._view = dict(view or {})
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        self.name = QLabel("")
        self.name.setObjectName("evoWkBoardName")
        left.addWidget(self.name)
        self.sub = QLabel("")
        self.sub.setObjectName("evoWkBoardSub")
        left.addWidget(self.sub)
        head.addLayout(left, 1)
        right = QHBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        self.dot = LiveDot(self)
        right.addWidget(self.dot, 0)
        self.tag = QLabel("已结束")
        self.tag.setObjectName("evoWkTag")
        right.addWidget(self.tag, 0)
        self.count = QLabel("")
        self.count.setObjectName("evoWkCount")
        right.addWidget(self.count, 0)
        right.addStretch(1)
        head.addLayout(right, 0)
        box.addLayout(head)
        self.chips = []
        self._chips_box = QGridLayout()
        self._chips_box.setContentsMargins(0, 0, 0, 0)
        self._chips_box.setSpacing(6)
        box.addLayout(self._chips_box)
        self.heads = []
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0)
        box.addLayout(self._grid)
        self.none = QLabel("")
        self.none.setObjectName("evoWkNone")
        self.none.setWordWrap(True)
        box.addWidget(self.none)
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(1)
        box.addLayout(self.rows_box)
        self.rows = []
        self.legend = QLabel("")
        self.legend.setObjectName("evoWkLegend")
        self.legend.setWordWrap(True)
        box.addWidget(self.legend)
        self.set_view(self._view)

    def row_count(self):
        return len(self.rows)

    def head_count(self):
        return len(self.heads)

    def set_view(self, view=None):
        self._view = dict(view or self._view)
        got = self._view
        board = got.get("board") or {}
        key = board.get("key") or "teams"
        self.name.setText(f"{board.get('label', '')}榜")
        self.sub.setText(week_sub(board.get("week", ""), board.get("map", ""), got.get("scope_games")))
        self.dot.setVisible(bool(board.get("live")))
        self.tag.setText("本周进行中" if board.get("live") else "已结束")
        self.count.setText(f"更新于 {got['updated']}" if got.get("updated") else "")
        # 三排胶囊
        for one in self.chips:
            one.setParent(None)
        self.chips = []
        row_index = 0
        # ⚠ 第 85 轮：列号原来用 `len(self.chips)`（跨排累计），地图那排从第 3 列开始 ——
        # 三排胶囊全挤在右边（截图上「全部地图」在 x=365，选榜那排在 x=48）。列号按排重新数
        for group, kind in ((got.get("boards") or [], "board"), (got.get("maps") or [], "map"),
                            (got.get("regions") or [], "region")):
            col_index = 0
            for item in group:
                chip = WkChip(self, item, kind)
                self._chips_box.addWidget(chip, row_index, col_index)
                col_index += 1
                self.chips.append(chip)
            row_index += 1
        # 列头
        for one in self.heads:
            one.setParent(None)
        self.heads = []
        self.plain_heads = []
        for index, (text, _name) in enumerate((("排名", "evoWkHeadRank"), (board.get("label", ""), "evoWkHeadTeam"))):
            label = QLabel(text)
            label.setObjectName("evoWkHeadText")
            self._grid.addWidget(label, 0, index)
            self.plain_heads.append(label)
        cols = got.get("cols") or []
        for index, col in enumerate(cols):
            head = WkColHead(self, col)
            self._grid.addWidget(head, 0, 2 + index)
            self.heads.append(head)
        wk_layout(self._grid, len(cols))   # ⚠ 第 85 轮：列头和行各自一个 grid，列宽得是同一套
        rows = got.get("rows") or []
        for one in self.rows:
            one.setParent(None)
        self.rows = []
        for row in rows:
            line = WkRow(self, row, cols, key)
            self.rows_box.addWidget(line)
            self.rows.append(line)
        self.none.setText(wk_none(board.get("label", ""), got.get("minimum")) if not rows else "")
        self.none.setVisible(not rows)
        self.legend.setText(" · ".join(part for part in (
            wk_legend_head(),   # 模板 `:121`（第 118 轮补的）
            wk_legend(board.get("label", ""), board.get("map", ""), got.get("minimum"), got.get("hidden"), key),
            wk_legend_extra(key)) if part))
        return len(self.rows)

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.sub.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.tag.setStyleSheet(f"color: {colors['text']}; font-size: 10px;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.none.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.legend.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        for one in self.chips:
            one.apply_theme()
        for one in self.plain_heads:
            one.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        for one in self.heads:
            one.apply_theme()
        for line in self.rows:
            line.apply_theme()
        return self


class WeeklyPage(_Themed, QScrollArea):
    """每周总结那个整页（模板 11–131 行）。

    ⚠ 第 456 轮复查（P2 aria-label 面）：`esports_weekly.html` 5 条 aria-label 壳侧对账——
    选一周（:44 sc-events → EventCard/EventRow 顶着，:724 event_aria）· 周 label
    （:48 → :724/:750 EventCard accessibleName）· 选榜（:70 wk-chips → chip 顶着 :1532）·
    选地图（:73）· 选赛区（:77）——壳侧 accessibleName/文字全顶着，读屏念名字
    （aria-label 等价）。
    """

    asked_retry = Signal()

    def __init__(self, parent=None, view=None):
        QScrollArea.__init__(self, _parent(parent))
        self.setObjectName("evoWeeklyPage")
        self.setWidgetResizable(True)
        self._view = dict(view or {})
        host = QWidget()
        self.setWidget(host)
        self._box = QVBoxLayout(host)
        self._box.setContentsMargins(16, 14, 16, 14)
        self._box.setSpacing(12)
        self.empty = SubEmpty(self, "weekly")
        self.empty.asked_retry.connect(lambda: self.asked_retry.emit())
        self._box.addWidget(self.empty)
        self.banner = SubBanner(self, "weekly")
        self.banner.asked_retry.connect(lambda: self.asked_retry.emit())
        self.banner.setVisible(False)
        self._box.addWidget(self.banner)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        self.title = QLabel(SUB_TITLE["weekly"])
        self.title.setObjectName("evoPageTitle")
        left.addWidget(self.title)
        self.source = QLabel(SUB_SOURCE["weekly"])
        self.source.setObjectName("evoScSource")
        left.addWidget(self.source)
        head.addLayout(left, 1)
        head.addStretch(1)
        self._box.addLayout(head)
        # 上面那一排周卡片
        self.weeks_box = _WrapBox(self)
        self.weeks_box.setContentsMargins(0, 0, 0, 0)
        self.weeks_box.setSpacing(8)
        self.weeks = []
        self.weeks_host = QWidget(self)
        self.weeks_host.setLayout(self.weeks_box)
        self._box.addWidget(self.weeks_host)
        self.board = WkBoard(self)
        self.board.setMinimumHeight(240)
        self._box.addWidget(self.board, 1)
        self.powered = Powered(self)
        self._box.addWidget(self.powered)
        self._box.addStretch(1)
        self.set_view(self._view)

    def state(self):
        return self._state

    def week_count(self):
        return len(self.weeks)

    def row_count(self):
        return self.board.row_count()

    def set_view(self, view=None):
        self._view = dict(view or self._view)
        got = self._view
        state = sub_state({"off": got.get("off"), "missing": not got.get("weeks"), "fresh": got.get("fresh", True),
                           "stale_for": got.get("stale_for")})
        self._state = state
        self.empty.setVisible(state in ("off", "none"))
        self.empty.set_state(state, got.get("error"))
        self.banner.setVisible(state in ("info", "warn"))
        if state in ("info", "warn"):
            self.banner.set_state(state, got.get("fetched_text"), got.get("stale_for"))
        for one in self.weeks:
            one.setParent(None)
        self.weeks = []
        for item in got.get("weeks") or []:
            chip = ScrimChip(self, {"id": item.get("start") or "", "name": item.get("label") or "",
                                    "day": "", "weekday": week_sub_text(item), "games": item.get("games"),
                                    "on": item.get("on"), "live": item.get("live")})
            self.weeks_box.addWidget(chip)
            self.weeks.append(chip)
        self.board.set_view(got)
        self.powered.set_url(got.get("powered_url") or POWERED_URL)
        return state

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.source.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for chip in self.weeks:
            chip.apply_theme()
        self.empty.apply_theme()
        self.banner.apply_theme()
        self.board.apply_theme()
        self.powered.apply_theme()
        return self


def sub_pages(parent=None, scrims=None, weekly=None):
    """两个子页塞进一个 QStackedWidget（`qt_esports` 那个 nav 的 index 1 / 2）。"""
    stack = QStackedWidget()
    for key in ("live", "scrims", "weekly"):
        page = QLabel({"live": "赛事和直播", "scrims": "职业训练赛积分", "weekly": "职业训练赛每周总结"}[key])
        page.setObjectName("evoEsNav")
        stack.addWidget(page)
    stack.addWidget(ScrimPage(_parent(parent), scrims))
    stack.addWidget(WeeklyPage(_parent(parent), weekly))
    return stack


def attach_scrims(page, scrims=None, weekly=None):
    """把两个子页挂到一个已经建好的 EsportsPage 上（谁挂谁留引用）。"""
    stack = sub_pages(page, scrims, weekly)
    out = {"stack": stack,
           "scrims": stack.widget(3) if stack.count() > 3 else None,
           "weekly": stack.widget(4) if stack.count() > 4 else None}
    if isinstance(page, QWidget):
        page.sub_stack = stack
        page._scrims = out["scrims"]
        page._weekly = out["weekly"]
    return out


__all__ += ["_T2", "LiveDot", "GhostLink", "SubEmpty", "SubBanner", "Powered", "ScrimChip", "PlaceCell", "PlayerCell",
            "ScrimRow", "ScrimBoard", "ScrimPage", "WkChip", "WkColHead", "WkRow", "WkBoard", "WeeklyPage",
            "sub_pages", "attach_scrims"]
