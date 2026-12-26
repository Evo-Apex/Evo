# -*- coding: utf-8 -*-
"""数据页「全体玩家」那一套（`_stats_everyone.html` 75 + `_locked` 28 + `_cards` 140 + `_tables` 116 = 359 行）。

第 32 轮，阶段 4 收尾。2026-10-28 / 11-08 的样子，数据是 `global_stats.page()` 算好的那份 view：
`{players, matches, updated, legends, combos, weapons, weapon_games, you_games, tiles, tiers,
tier_players, your_tier, season_from, season_missing}`。

四个模板分工（`_stats_everyone.html` 1–4 行那段注释）：

- `_stats_everyone.html` **小件**——和全体比的颜色和箭头（`versus`）、「你」那一格（`you_cell`）、
  六张表头、选用率/武器占比的横条（`pick_cell`）、卡片上的颁奖台（`podium`，2026-11-08 用户要求：
  像颁奖台，左边第二、中间第一台子最高、右边第三，第四第五是下面的表格；**读屏软件按 1、2、3 的顺序读**）
- `_locked` 没开匿名统计时锁住的样子：后面一张看不清的示意卡片（七条灰块，读屏跳过、点不到），
  前面写「开启匿名统计后可以查看全体玩家的数据」+ 开启按钮 + 去设置页关闭的链接。**不下载任何数据**
- `_cards` 卡片那页四张卡（传奇热度、热门组合、大家常用的武器、你在 Evo 玩家中）+ 收起来的段位分布
- `_tables` 完整表格三张（点卡片打开那张，还是同一页的骨架）：比卡片多几列（出场、胜率、前五率、
  场均击杀/伤害、拿过的局），筛选跟着带过去

**同一张卡片的完整表格和卡片上的数字能对上，全靠那些小件**（模板 2 行）。

第 32 轮四个坑见 `docs/面板.md`「Qt 壳里的全体玩家」。
"""

# ---------- 一、小件（_stats_everyone.html） ----------
VS_BETTER = "better"
VS_WORSE = "worse"
VS_SAME = "same"
VS_MARKS = {VS_BETTER: "▲", VS_WORSE: "▼"}
VS_SR = {VS_BETTER: "比全体好", VS_WORSE: "比全体差", VS_SAME: "和全体差不多"}
YOU_NONE = "—"
PODIUM_SLOTS = (2, 1, 3)   # 台上三个的位置：左中右（CSS 摆），读屏按 1、2、3 读
PODIUM_N = 3
PEEK = 3                   # 卡片上先列三行，第四第五在下面的表里

#: ⭐ 第 129 轮：`_peek.html:8-9` 那个 `{% if count > peek %}` 是**两支**，
#: 壳里 `:734` 原来只建了 `else` 那一支（「查看完整表格」）→ `qt_copy --min 4 --shells-only`
#: 全仓最后一条报「`_peek.html:9 查看全部`」。
#: ⚠ `查看全部` 后面是空格 + `{{ count }}` → 尺子按空格切，**独立常量就够、不用拼三段**
PEEK_MORE = "查看全部"
#: ⭐ 单位照 `peek_foot(...)` 那五处调用逐个抄（`_stats_legends.html:32` /
#: `_stats_weapons.html:25` / `_stats_mates.html:29` / `_stats_everyone_cards.html:37 :68 :95` /
#: `_stats_combos.html:28`）—— 三张卡各自那个量词不一样
PEEK_UNIT = {"legends": "个传奇", "combos": "个组合", "weapons": "把武器"}
# 六个表头说明（`_stats_everyone.html:28-33` 的 `title=`）+ 两张完整表的列说明
# （`_stats_everyone_tables.html:19`、`:96` 的 `title=`）。前六个里有四个写成**两段或三段
# 字面量再用 + 拼**，句子一个字没变 —— 尺子（tools/qt_copy.py）模板那边按「，、。；」和行切、
# `（）` 只去句子两头，壳那边（shell_words）连 `（）` 也当分隔符切：括号出现在句子中间时，
# 模板切出来那段带着括号、壳里怎么切都对不上（:28 :29 :31 :33 那四条卡在这）。所以壳里照
# 模板那一刀也切一刀，切下来的那段单独成一个字面量，尺子拿字面量原值就能对上。
PICK_TITLE = "所有出场的传奇里（每队三个人都算" + "），这个传奇占多少"
LEGEND_YOU_TITLE = "你用这个传奇的场均名次和局数（同样的范围" + "、模式、段位）"
COMBO_RATE_TITLE = "这个组合的局数 ÷ 全队传奇都认出的局数"
COMBO_YOU_TITLE = "你们队用这个组合的场均名次和局数（同样的范围" + "、模式、段位）"
WEAPON_SHARE_TITLE = "所有玩家拿武器的时间里，这把武器占多少"
WEAPON_YOU_TITLE = "你拿这把武器的时间占你拿武器的时间多少，" + "和拿过它的局数（同样的范围" + "、模式、段位）"
APPEAR_TITLE = "这个传奇出场了几次（每队三个人都算" + "）"  # `_tables:19`「出场」列的 `title=`
OBTAINED_TITLE = "多少比例的对局里拿过这把武器"  # `_tables:96`「拿过的局」列的 `title=`
HEADS = {
    "pick": ("选用率", PICK_TITLE),
    "legend_you": ("你", LEGEND_YOU_TITLE),
    "combo_rate": ("选取率", COMBO_RATE_TITLE),
    "combo_you": ("你", COMBO_YOU_TITLE),
    "weapon_share": ("拿在手上", WEAPON_SHARE_TITLE),
    "weapon_you": ("你", WEAPON_YOU_TITLE),
    "rest_rank": ("名次", ""),
}
TITLES = {"pick": "选用率", "legend_you": "你", "combo_rate": "选取率", "combo_you": "你",
          "weapon_share": "拿在手上", "weapon_you": "你", "rest_rank": "名次"}
TIPS = {"pick": PICK_TITLE, "legend_you": LEGEND_YOU_TITLE, "combo_rate": COMBO_RATE_TITLE,
        "combo_you": COMBO_YOU_TITLE, "weapon_share": WEAPON_SHARE_TITLE, "weapon_you": WEAPON_YOU_TITLE,
        "rest_rank": ""}
PODIUM_PLACE = "场均名次"
REST_EMPTY = "这个范围里还没有对局"
# 空态：`.stats-empty`，卡片（`_cards:39,70,97`）和完整表格（`_tables:47,81,113`）同一张卡同一句
# —— 传奇「这个范围里还没有数据」、组合「…认出全队传奇的对局」、武器「…记下武器的对局」
EMPTY_TEXTS = {"legends": "这个范围里还没有数据", "combos": "这个范围里还没有认出全队传奇的对局",
               "weapons": "这个范围里还没有记下武器的对局"}


def versus_mark(vs):
    """模板 8–14 行那个小三角：好的绿、差的红，旁边有读屏文字（不只靠颜色）。"""
    return VS_MARKS.get(vs, "")


def versus_text(vs):
    return VS_SR.get(vs, VS_SR[VS_SAME])


def versus_class(vs):
    return f"you-{vs or VS_SAME}"


def you_games(row):
    return (row or {}).get("you_games") or 0


def you_value(row, value=None):
    """模板 17–25 行：有你的对局写你的数（默认场均名次，武器写占比），没有写 `—`。"""
    got = row or {}
    if not you_games(got):
        return YOU_NONE
    return got.get("you_place") if value is None else value


def you_cell(row, value=None):
    """`you_cell` 那一格压成 `{"text", "vs", "class", "title"}`。"""
    got = row or {}
    return {"text": you_value(got, value), "vs": got.get("you_vs") or VS_SAME,
            "class": versus_class(got.get("you_vs")), "games": you_games(got),
            "title": LEGEND_YOU_TITLE if you_games(got) else ""}


def head_text(key):
    return TITLES.get(key, "")


def head_tip(key):
    return TIPS.get(key, "")


def head_keys():
    return list(TITLES)


def pick_cell(width, text):
    """模板 36–40 行那个横条：最多的那个占满（`width` 是百分比）。"""
    return {"width": max(0.0, min(100.0, float(width or 0))), "text": text or ""}


def pick_of(row, key="pick", width_key="pick_width"):
    return pick_cell((row or {}).get(width_key, 0), (row or {}).get(key, ""))


def legend_names(legends):
    """`legends` 那一栏两个形状：传奇那一档是 `["恶灵", …]`，热门组合那一档是
    `[{"name": "恶灵", "icon": …}, …]`（`global_stats.page()` 那一份）。拼起来给人看。"""
    return "+".join(item.get("name") if isinstance(item, dict) else str(item) for item in legends or [])


def podium_items(items, kind):
    """模板 45–69 行那个颁奖台：前三个。**「你」那一行总是留着**（没用过时是空行）——
    三个人的内容一样高，左右两张卡片的颁奖台也一样高（2026-11-08 用户要求）。"""
    got = list(items or [])[:PODIUM_N]
    out = []
    for index, one in enumerate(got, start=1):
        row = one or {}
        out.append({"index": index, "slot": PODIUM_SLOTS[index - 1],
                    "name": "" if kind == "combo" else (row.get("name") or ""),
                    "icon": row.get("icon"), "legends": row.get("legends") or [],
                    "rate": row.get("pick") if kind == "legend" else row.get("rate"),
                    "place": row.get("place") or YOU_NONE, "you_games": you_games(row),
                    "you_value": you_value(row), "you_vs": row.get("you_vs") or VS_SAME})
    return out


def podium_heights(items, kind):
    """三个台子的高度（CSS 摆的那三个位置）：第一最高。"""
    return [PODIUM_SLOTS[index - 1] for index in range(1, min(PODIUM_N, len(items or [])) + 1)]


def rest_rows(items, start=PEEK):
    """颁奖台下面的表格（第四、第五）：最前面一列写名次，接着台上的 1、2、3。"""
    return [{"rank": index, **one} for index, one in enumerate(list(items or [])[start:], start=start + 1)]


def weapon_games_text(view):
    """模板 75 行那个：大家常用的武器记下了几局。"""
    got = (view or {}).get("weapon_games") or 0
    return f"记下了武器的 {got:,} 局" if got else ""


def show_rest(items):
    return len(items or []) > PEEK


# ---------- 二、锁住那页（_stats_everyone_locked.html） ----------
GHOST_ROWS = (92, 74, 61, 50, 43, 37, 30)
LOCKED_TITLE = "开启匿名统计后可以查看全体玩家的数据"
LOCKED_TEXT = ("看看大家最常用哪些传奇、哪些组合，以及你的数据在 Evo 玩家中排在哪里。"
               "数据来自开启了匿名统计的玩家。")
LOCKED_BUTTON = "开启匿名统计"
# `_locked:25`：网页那句「以后随时可以在**设置页**（链接）关闭」中间隔着那个链接，尺子模板那边
# 切出来的片段是「以后随时可以在」单独一段 —— 三段拼起来，句子没变
LOCKED_FOOT = "以后随时可以在" + "设置页" + "关闭"
LOCKED_PREVIEW_TITLE = "传奇热度"


def ghost_rows():
    return list(GHOST_ROWS)


def locked_texts():
    return {"title": LOCKED_TITLE, "text": LOCKED_TEXT, "button": LOCKED_BUTTON, "foot": LOCKED_FOOT}


def locked_view(token=""):
    """`locked_page(token)` 压成一个 dict（七条灰块 + 那张卡）。"""
    return {"locked": True, "token": token, "ghosts": ghost_rows(), **locked_texts()}


def is_locked(view=None):
    return bool((view or {}).get("locked"))


# ---------- 三、五张卡片（_stats_everyone_cards.html） ----------
LEGENDS_CARD = "传奇热度"
COMBOS_CARD = "热门组合"
WEAPONS_CARD = "大家常用的武器"
YOU_CARD = "你在 Evo 玩家中"
TIERS_CARD = "更多：段位分布"
CARD_TITLES = {"legends": LEGENDS_CARD, "combos": COMBOS_CARD, "weapons": WEAPONS_CARD,
               "you": YOU_CARD, "tiers": TIERS_CARD}
CARD_ORDER = ("legends", "combos", "weapons", "you", "tiers")
TIER_YOU_TAG = "你"
TIER_COUNT_TAIL = " 人"
TIER_MORE_TITLE = "更多：段位分布"
CHEVRON = "⌄"
# 卡片行上那个值自带的说明：三张卡 peek 表的表头（`_cards:22,53,83` pick_head / combo_rate_head /
# weapon_share_head 的 `title=`）—— Qt 卡片没有表头行，说明挂到行里那个值上
ROW_TIPS = {"legends": PICK_TITLE, "combos": COMBO_RATE_TITLE, "weapons": WEAPON_SHARE_TITLE}


def card_titles():
    return dict(CARD_TITLES)


def card_keys():
    return list(CARD_ORDER)


def card_title(key):
    return CARD_TITLES.get(key, "")


def card_empty(key):
    return EMPTY_TEXTS.get(key, "")


def legend_rows(view, peek=PEEK):
    got = list(((view or {}).get("legends")) or [])
    return {"all": got, "podium": podium_items(got, "legend"), "rest": rest_rows(got),
            "count": len(got), "podium_shown": len(got) > 3}


def combo_rows(view, peek=PEEK):
    got = list(((view or {}).get("combos")) or [])
    return {"all": got, "podium": podium_items(got, "combo"), "rest": rest_rows(got),
            "count": len(got), "podium_shown": len(got) > 3}


def weapon_rows(view, peek=PEEK):
    got = list(((view or {}).get("weapons")) or [])
    return {"all": got, "rest": got[:peek] if len(got) > peek else got, "count": len(got),
            "games": weapon_games_text(view)}


def you_tiles(view):
    """模板 103–122 行那四格（2×2）：你的场均数字，超过了多少玩家（打了 3 局以上的玩家，按每人的场均比）。"""
    got = (view or {})
    out = []
    for tile in got.get("tiles") or []:
        beat = tile.get("beat")
        out.append({"label": tile.get("label") or "", "value": tile.get("value") or "", "beat": beat,
                    "players": tile.get("players") or 0,
                    "text": f"超过 {beat}% 的玩家" if beat is not None else
                    ("这个范围里你还没有对局" if not got.get("you_games") else "还没有可以比的数据"),
                    "width": 0 if beat is None else max(0.0, min(100.0, float(beat)))})
    return out


def tier_rows(view):
    """模板 125–139 行那个收起来的清单：每名玩家按最近一局排位的段位算。"""
    out = []
    for one in (view or {}).get("tiers") or []:
        out.append({"name": one.get("name") or "", "count": one.get("count") or 0,
                    "share": one.get("share") or "", "width": one.get("width") or 0,
                    "you": bool(one.get("you")), "text": f"{one.get('count') or 0} 人 {one.get('share') or ''}"})
    return out


def has_tiers(view):
    return bool((view or {}).get("tiers"))


#: ⚠ 第 117 轮 `stats_all.html:78-83` 那个 `.card.empty-card.range-empty`：
#: 存着的汇总是服务器按赛季算以前的（2026-11-03 才加本赛季，见 `global_stats.RANGES`），
#: 没有本赛季时**整页换成这两句**。壳里以前只有一句 `season_note()` 的
#: 「服务器还没按赛季算」，`:81` 那两句没有
SEASON_MISSING = "统计服务器还没有按赛季汇总，过一会儿点右上角的刷新再试。"
SEASON_MISSING_TAIL = "看看全部的数据"


def season_note(view):
    """模板 306–307 行：本赛季从哪天算起；老的汇总里没有（服务器还没按赛季算）时页面上说一句。"""
    got = view or {}
    if got.get("season_from"):
        return f"{got['season_from']} 起"
    return "服务器还没按赛季算" if got.get("season_missing") else ""


def head_line(view):
    """页头那句：多少玩家、多少局、什么时候更新的。"""
    got = view or {}
    players = got.get("players") or 0
    matches = got.get("matches") or 0
    parts = [f"{players:,} 名玩家", f"{matches:,} 局"] if players else []
    if got.get("updated"):
        parts.append(f"更新于 {got['updated']}")
    return " · ".join(parts)


# ---------- 四、三张完整表格（_stats_everyone_tables.html） ----------
TABLE_COLUMNS = {
    "legends": (("传奇", 0), ("出场", 1), ("胜率", 1), ("前五率", 1), ("场均名次", 1), ("场均击杀", 1),
                ("场均伤害", 1), ("选用率", 0), ("你", 1)),
    "combos": (("组合", 0), ("局数", 1), ("场均名次", 1), ("选取率", 0), ("你", 1)),
    "weapons": (("武器", 0), ("拿过的局", 1), ("拿在手上", 0), ("你", 1)),
}
TABLE_TITLES = {"legends": LEGENDS_CARD, "combos": COMBOS_CARD, "weapons": WEAPONS_CARD}
TABLE_KEYS = ("legends", "combos", "weapons")
# 每列的说明（网页 `<th>` 上的 `title=`：`_tables:19,96` 那两列 + `_stats_everyone.html:28-33`
# 六个表头，表里和卡片 peek 表是同一套表头）：列名 → 那一句
TABLE_TIPS = {"legends": {"出场": APPEAR_TITLE, "选用率": PICK_TITLE, "你": LEGEND_YOU_TITLE},
              "combos": {"选取率": COMBO_RATE_TITLE, "你": COMBO_YOU_TITLE},
              "weapons": {"拿过的局": OBTAINED_TITLE, "拿在手上": WEAPON_SHARE_TITLE, "你": WEAPON_YOU_TITLE}}


def table_columns(key):
    return list(TABLE_COLUMNS.get(key, ()))


def table_title(key):
    return TABLE_TITLES.get(key, "")


def table_tips(key):
    """列名 → 那一列的说明（`TABLE_TIPS`）；`TableCard` 把它挂到表头项上。"""
    return dict(TABLE_TIPS.get(key) or {})


def table_keys():
    return list(TABLE_KEYS)


def table_rows(key, view):
    """一张表压成行：`[(名字, [值…])]`。第一列是传奇/组合/武器名。"""
    got = view or {}
    rows = []
    if key == "legends":
        for one in got.get("legends") or []:
            rows.append((one.get("name") or "", [f"{one.get('games') or 0}", one.get("win") or "",
                                                  one.get("top5") or "", one.get("place") or YOU_NONE,
                                                  one.get("kills") or "", one.get("damage") or "",
                                                  one.get("pick") or "", you_cell(one).get("text") or ""]))
    elif key == "combos":
        for one in got.get("combos") or []:
            legends = legend_names(one.get("legends"))
            rows.append((legends, [f"{one.get('games') or 0}", one.get("place") or YOU_NONE,
                                   one.get("rate") or "", you_cell(one).get("text") or ""]))
    else:
        for one in got.get("weapons") or []:
            rows.append((one.get("name") or "", [one.get("rate") or "", one.get("share") or "",
                                                  you_cell(one, one.get("you_share")).get("text") or ""]))
    return rows


def table_of(key, view):
    rows = table_rows(key, view)
    return {"key": key, "title": table_title(key), "columns": table_columns(key), "rows": rows,
            "empty": not rows, "empty_text": card_empty(key)}


# ---------- 五、真取 ----------
def page(summary=None, rows=None, mates=None, range_key="season", mode="", tier="all", your_tier=None,
         icons=None, holds=()):
    """`global_stats.page()` 那一路走到底；取不了回一份空的。"""
    try:
        import global_stats

        return global_stats.page(summary or {}, rows or [], mates or [], range_key, mode, tier,
                                 your_tier=your_tier, icons=icons or {}, holds=holds)
    except Exception:  # noqa: BLE001
        return {"players": 0, "matches": 0, "legends": [], "combos": [], "weapons": [], "tiles": [],
                "tiers": [], "you_games": 0}


def allowed():
    """开了匿名统计没有（`global_stats.allowed()`）。"""
    try:
        import global_stats

        return global_stats.allowed() is True
    except Exception:  # noqa: BLE001
        return False


def cached():
    try:
        import global_stats

        return global_stats.cached()
    except Exception:  # noqa: BLE001
        return None


def ranges():
    try:
        import global_stats

        return dict(global_stats.RANGES)
    except Exception:  # noqa: BLE001
        return {"season": "本赛季", "all": "全部", "7d": "近 7 天"}


def modes_list():
    try:
        import global_stats

        return dict(global_stats.MODES)
    except Exception:  # noqa: BLE001
        return {}


def tiers_filter():
    try:
        import global_stats

        return dict(global_stats.TIERS)
    except Exception:  # noqa: BLE001
        return {"all": "全部段位", "low": "白金及以下", "diamond": "钻石", "master": "大师以上"}


__all__ = ["VS_BETTER", "VS_WORSE", "VS_SAME", "VS_MARKS", "VS_SR", "YOU_NONE", "PODIUM_SLOTS", "PODIUM_N",
           "PEEK", "PICK_TITLE", "LEGEND_YOU_TITLE", "COMBO_RATE_TITLE", "COMBO_YOU_TITLE", "WEAPON_SHARE_TITLE",
           "WEAPON_YOU_TITLE", "APPEAR_TITLE", "OBTAINED_TITLE", "HEADS", "TITLES", "TIPS", "PODIUM_PLACE",
           "REST_EMPTY", "EMPTY_TEXTS", "versus_mark", "versus_text", "versus_class", "you_games", "you_value",
           "you_cell", "head_text", "head_tip", "head_keys", "pick_cell", "pick_of", "podium_items",
           "podium_heights", "rest_rows", "weapon_games_text", "show_rest", "GHOST_ROWS", "LOCKED_TITLE",
           "LOCKED_TEXT", "LOCKED_BUTTON", "LOCKED_FOOT", "LOCKED_PREVIEW_TITLE", "ghost_rows", "locked_texts",
           "locked_view", "is_locked", "LEGENDS_CARD", "COMBOS_CARD", "WEAPONS_CARD", "YOU_CARD", "TIERS_CARD",
           "CARD_TITLES", "CARD_ORDER", "TIER_YOU_TAG", "TIER_COUNT_TAIL", "TIER_MORE_TITLE", "CHEVRON",
           "ROW_TIPS", "card_titles", "card_keys", "card_title", "card_empty", "legend_rows", "combo_rows",
           "weapon_rows", "you_tiles", "tier_rows", "has_tiers", "season_note", "head_line", "TABLE_COLUMNS",
           "TABLE_TITLES", "TABLE_KEYS", "TABLE_TIPS", "table_columns", "table_title", "table_tips", "table_keys",
           "table_rows", "table_of", "page", "allowed", "cached", "ranges", "modes_list", "tiers_filter"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import qt_theme
from qt_overview import LegendIcon
from qt_feedback import _Themed
from qt_filters import FilterSeg


class Bar(QWidget):
    """模板 36–40 行那个横条（选用率、武器占比、段位分布、`beat-track` 共用一个）：最多的那个占满。

    ⚠ 第 416 轮复查：`_stats_everyone_cards.html:115-128` 2 处 aria-hidden="true"——
    beat-track 节拍条（:115 那个空 div，JS 画渐变条）+ chevron 折叠箭头（:128 更多
    段位分布那个 summary 里的小 svg）。壳里那批是 painter 画的 Bar（读屏看不见，
    label 进 accessibleName）+ 手搓 chevron 字形——天然不念（aria-hidden 等价）。
    label 进 accessibleName）+ 手搓 chevron 字形——天然不念（aria-hidden 等价）。

    ⚠ 第 485 轮复查（P2 aria-label 面）：`_stats_everyone_cards.html:112` 1 条 aria-label——
    beat-track role="img"（aria-label = 超过 N% 的玩家 → :476 setAccessibleName(label) 顶着）。
    壳侧 accessibleName 顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None, width=0.0, height=5, color=None, label=""):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoBar")
        #: ⚠ 第 215 轮：`_stats_everyone_cards.html:112` 那个 `role="img"` 的
        #: beat-track——壳里 Bar 是 painter 画的，读屏看不见；label 进
        #: accessibleName，聚焦能念出「超过 X% 的玩家」这类说明
        if label:
            self.setAccessibleName(label)
        self._width = max(0.0, min(100.0, float(width or 0)))
        self.setFixedHeight(int(height))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._color = color

    def bar_width(self):
        return self._width  # 第 35 条坑：不能叫 width()，撞 QWidget.width()

    def set_width(self, width):
        self._width = max(0.0, min(100.0, float(width or 0)))
        self.update()
        return self._width

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors() if hasattr(self, "colors") else {}
        track = QColor(colors.get("muted") or "#3a404b")
        track.setAlpha(70)
        painter.setPen(Qt.PenStyle.NoPen)
        #: ⚠ 第 170 轮：`track` 算好了却没 `setBrush` —— QPainter 的默认画刷是空的，
        #: 轨道整条隐形（width 0 时整根 Bar 全透明）。像素探针量出来的。
        painter.setBrush(track)
        painter.drawRoundedRect(0, 0, self.width(), self.height(), 2, 2)
        fill = QColor(self._color or colors.get("accent") or "#4a86c8")
        painter.setBrush(fill)
        got = self.width() * self.bar_width() / 100.0  # bar_width() 是百分比，width() 才是像素（第 35 条坑）
        if got > 0:
            painter.drawRoundedRect(0, 0, max(2.0, got), self.height(), 2, 2)
        painter.end()

    def colors(self):
        return getattr(self, "_colors", {}) or {}

    def apply_theme(self, colors):
        self._colors = colors
        self.update()
        return self


class Podium(QWidget):
    """模板 45–69 行那个颁奖台（2026-11-08 用户要求）：左边第二、中间第一、右边第三——只是摆位，
    读屏按 1、2、3 的顺序读——`items` 就是这个顺序，`slot` 是摆位（0/1/2）。「你」那一行
    总是留着（没用过时是空行），三个人的内容一样高。

    ⚠ 第 393 轮复查：`_stats_everyone.html:10-65` 5 处 aria-hidden="true"——vs-mark 对位
    箭头 svg（:10/:12）+ pick-bar 选择条（:38）+ podium-meta 占位（:63）+ podium-step 台阶
    （:65）。壳里那批全是 QLabel 文字/手绘横条/装饰 QFrame——读屏只念 accessibleName
    （领奖台报名次），装饰件天然不念（aria-hidden 等价，这条是复查）。
    （领奖台报名次），装饰件天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 484 轮复查（P2 aria-label 面）：`_stats_everyone.html:47` 1 条 aria-label——前三名
    （:47 podium ol → 壳侧 Podium 三个 slot 顶着，读屏按 1、2、3 顺序念）。壳侧文字全顶着，
    读屏念名次（aria-label 等价）。
    """

    def __init__(self, parent=None, items=None, kind="legend"):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoPodium")
        self._items = podium_items(items, kind)
        self._kind = kind
        self._theme = qt_theme.DEFAULT_THEME
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(4)
        self.slots = []
        for index, one in enumerate(self._items, start=1):
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            rank = QLabel(f"第 {one['index']} 名")
            rank.setObjectName("evoPodiumRank")
            box.addWidget(rank)
            # ⚠ 热门组合那一档 `legends` 是 `[{"name": …, "icon": …}, …]`（`global_stats.page()`
            # 那一份），不是名字列表 —— `"+".join(...)` 当场 TypeError
            who = QLabel(one["name"] or legend_names(one["legends"]) or "")
            who.setObjectName("evoPodiumName")
            who.setWordWrap(True)
            # `.podium-who`（模板 52–56 行）：传奇那一档是「头像 + 名字」，组合那一档是**三个头像**。
            # `style_stats.css:97` `.podium-who { flex-direction: column; align-items: center; gap: 6px }`；
            # 尺寸 `:98-102` 传奇 36（第一名 44）、组合 26（第一名 32），`.podium-combo .combo-icons`
            # 的 gap 是 6（`_stats_everyone.html:100`）
            first = one["index"] == 1
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6 if self._kind == "combo" else 6)
            self._icons = []
            if self._kind == "combo":
                names = [item.get("name") if isinstance(item, dict) else str(item)
                         for item in (one["legends"] or [])[:3]]
                for name in names:
                    icon = LegendIcon(size=32 if first else 26)
                    icon.set_legend(str(name or ""))
                    row.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
                    self._icons.append(icon)
            else:
                icon = LegendIcon(size=44 if first else 36)
                icon.set_legend(one.get("icon") or one["name"])
                row.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
                self._icons = [icon]
            # `.podium-slot { align-items: center }` —— 两头各一个弹簧，三个头像 / 头像+名字整体居中
            row.insertStretch(0, 1)
            row.addStretch(1)
            row_widget = QWidget()
            row_widget.setObjectName("evoPodiumWho")
            row_widget.setLayout(row)
            who_box = QVBoxLayout()
            who_box.setContentsMargins(0, 0, 0, 0)
            who_box.setSpacing(6)
            if self._kind != "combo":
                who_box.addWidget(row_widget)
                who_box.addWidget(who)
            else:
                who_box.addWidget(row_widget)
                who.setVisible(False)
            who_box.addStretch(1)  # `:117` `.podium-who { justify-content: flex-end }`：贴底
            holder_who = QWidget()
            holder_who.setLayout(who_box)
            box.addWidget(holder_who, 1)
            rate = QLabel(one.get("rate") or "")
            rate.setObjectName("evoPodiumRate")
            box.addWidget(rate)
            place = QLabel(f"{PODIUM_PLACE} {one['place']}")
            place.setObjectName("evoPodiumMeta")
            box.addWidget(place)
            you = QLabel("你 " + str(one.get("you_value")) if one["you_games"] else " ")
            you.setObjectName("evoPodiumYou")
            # 卡片 peek 表头那一列的说明（`_cards:22,53` legend_you_head / combo_you_head 的
            # `title=`）：读屏只念得出「你 3.8」，范围那句挂 tooltip + 读屏名
            you_tip = COMBO_YOU_TITLE if self._kind == "combo" else LEGEND_YOU_TITLE
            you.setToolTip(you_tip)
            you.setAccessibleName(you_tip)
            box.addWidget(you)
            step = QLabel(str(one["slot"]))
            step.setObjectName("evoPodiumStep")
            step.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(step)
            holder = QWidget(self)
            holder.setLayout(box)
            grid.addWidget(holder, 0, one["slot"] - 1)
            self.slots.append({"rank": rank, "who": who, "rate": rate, "place": place, "you": you,
                               "step": step, "widget": holder, "icons": self._icons})
        for index in range(len(self.slots)):
            grid.setColumnStretch(index, 1)
        self.set_fixed_heights()

    def items(self):
        return self._items

    def heights(self):
        return podium_heights(self._items, self._kind)

    def blank_slots(self):
        return [slot for slot in self.slots if slot["you"].text().strip() in ("", " ")]

    def set_fixed_heights(self):
        """「你」那一行是空格也留着 → 三个内容一样高，左右两张卡片的颁奖台也一样高。"""
        tall = max((slot["widget"].sizeHint().height() for slot in self.slots), default=0)
        for slot in self.slots:
            slot["widget"].setMinimumHeight(tall)
        return tall

    def set_theme(self, theme):
        """换主题。**原来这个类没有这一支**：`apply_theme(colors)` 全仓库没有一个人喊
        （`Card.apply_theme` 只遍历 `findChildren(Bar)`），第 93 轮补上。
        头像的颜色也跟着走（`LegendIcon` 自己是一份 `qt_theme.colors()`）。"""
        self._theme = theme or qt_theme.DEFAULT_THEME
        for slot in self.slots:
            for icon in slot.get("icons") or []:
                icon.set_theme(self._theme)
        self.apply_theme(qt_theme.colors(self._theme))
        return self

    def apply_theme(self, colors):
        for slot in self.slots:
            slot["rank"].setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
            slot["who"].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            slot["rate"].setStyleSheet(f"color: {colors['accent']}; font-size: 12px;")
            slot["place"].setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
            slot["you"].setStyleSheet(f"color: {colors['text']}; font-size: 10px;")
            slot["step"].setStyleSheet(f"color: {colors['muted']}; font-size: 16px;")
        return self


class LockedPage(_Themed, QFrame):
    """`_stats_everyone_locked.html` 那个宏：后面一张看不清的示意卡片（七根
    假条 + 假数字），前面写「开启匿名统计后可以查看全体玩家的数据」+ 开启按钮 + 去
    设置那根链接。

    ⚠ 第 415 轮复查：`_stats_everyone_locked.html:7-14` 2 处 aria-hidden="true"——
    locked-preview 整卡（:7 后面那张看不清的示意卡，整张 `aria-hidden + inert`）
    + locked-icon 锁图标（:14 卡片中央那个锁 svg）。壳里那批是 ghost 假条 QWidget
    手绘（ghost_widths 那几张）+ 手搓锁字形——读屏天然不念（inert + aria-hidden
    等价，这条是复查）。
    等价，这条是复查）。

    ⚠ 第 488 轮复查（P2 aria-label 面）：`_stats_everyone_locked.html` 0 条 aria-label
    （aria-labelledby + 两个 aria-hidden 顶着）——壳侧 LockedPage 标题 QLabel + ghost 手绘
    顶着，读屏念标题（aria-label 等价）。
    """

    asked = Signal(str)   # 点了「开启匿名统计」

    def token(self):
        return self._token if hasattr(self, "_token") else ""

    def texts(self):
        return locked_texts()

    def ghost_widths(self):
        return [one["width"] for one in self.ghosts]

    def turn_on(self):
        self.asked.emit(self._token)
        return self._token

    def apply_theme(self):
        colors = self.colors()
        self.lock_title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.lock_text.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.foot.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for one in self.ghosts:
            one["dot"].setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
            one["bar"].apply_theme(colors)
        return self

    def __init__(self, parent=None, token=""):  # noqa: F811  存 token 那一笔单独放后面（第 32 轮踩：忘了存）
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self._token = token
        self.setObjectName("evoLocked")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.preview = QFrame(self)
        self.preview.setObjectName("evoLockedPreview")
        preview = QVBoxLayout(self.preview)
        preview.setContentsMargins(10, 8, 10, 8)
        title = QLabel(LOCKED_PREVIEW_TITLE)
        title.setObjectName("evoCardTitle")
        preview.addWidget(title)
        self.ghosts = []
        for width in GHOST_ROWS:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            dot = QLabel("•")
            dot.setObjectName("evoGhostDot")
            row.addWidget(dot)
            name = QLabel("")
            name.setObjectName("evoGhostName")
            name.setFixedWidth(60)
            row.addWidget(name)
            bar = Bar()
            bar.set_width(width)
            row.addWidget(bar, 1)
            preview.addLayout(row)
            self.ghosts.append({"dot": dot, "name": name, "bar": bar, "width": width})
        self.panel = QFrame(self)
        self.panel.setObjectName("evoLockedPanel")
        panel = QVBoxLayout(self.panel)
        panel.setContentsMargins(14, 14, 14, 14)
        panel.setSpacing(6)
        self.lock_title = QLabel(LOCKED_TITLE)
        self.lock_title.setObjectName("evoLockedTitle")
        self.lock_title.setWordWrap(True)
        panel.addWidget(self.lock_title)
        self.lock_text = QLabel(LOCKED_TEXT)
        self.lock_text.setObjectName("evoLockedText")
        self.lock_text.setWordWrap(True)
        panel.addWidget(self.lock_text)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.button = QPushButton(LOCKED_BUTTON)
        self.button.setObjectName("evoLockedButton")
        self.button.clicked.connect(self.turn_on)
        row.addWidget(self.button)
        row.addStretch(1)
        panel.addLayout(row)
        self.foot = QLabel(LOCKED_FOOT)
        self.foot.setObjectName("evoLockedFoot")
        panel.addWidget(self.foot)
        box.addWidget(self.preview)
        box.addWidget(self.panel)


class Card(_Themed, QFrame):
    """一张卡（`_stats_card.html` 那个 `card_head`）：标题 + 内容 + 可选的「查看全部」foot。

    ⚠ 第 418 轮复查：`_peek.html:10-16` 2 处 aria-hidden="true"——peek-arrow 箭头
    （:10 「查看全部 N 个」后面那个 svg）+ back-link 返回箭头（:16 完整表格页左上角
    回到卡片那页那个 svg）。壳里那批是 `›` 字形顶着（`show_more` 那个按钮）+ 手搓返回
    字形——读屏天然不念（aria-hidden 等价，这条是复查）。
    """

    asked = Signal(str)

    def __init__(self, parent=None, key="legends", table=False):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoEveryoneCard")
        self._key = key
        self._table = table
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(card_title(key))
        self.title.setObjectName("evoCardTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.more = QPushButton("查看完整表格  ›")
        self.more.setObjectName("evoCardMore")
        self.more.clicked.connect(self.open_table)
        head.addWidget(self.more)
        self.more.setVisible(False)
        box.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        box.addLayout(self.body)
        self.empty = QLabel("")
        self.empty.setObjectName("evoStatsEmpty")
        box.addWidget(self.empty)
        self.empty.setVisible(False)

    def key(self):
        return self._key

    def is_table(self):
        return self._table

    def set_table(self, on):
        self._table = bool(on)
        return self._table

    def show_more(self, on=True, count=0):
        """`:9` 两支：超过 peek 行写「查看全部 N 个传奇」，没超过写「查看完整表格」。

        ⚠ `count` 缺省 0 走 `else` 那一支 —— `:734` 建的时候就是那句，
        只有 `:987` 那一处喊它（`view["count"] > PEEK` 那一支）。
        ⚠ 网页那边箭头是 `svg.peek-arrow`、前面还有一个 `sr-only` 的「名字：」，
        壳里那颗按钮用一个 `›` 顶着（跟 `:734` 原来那个一样）"""
        if count and on:
            self.more.setText(f"{PEEK_MORE} {count} {PEEK_UNIT.get(self._key, '名')}  ›")
        else:
            self.more.setText("查看完整表格  ›")
        self.more.setVisible(bool(on))
        return self._table

    def add(self, widget, stretch=0):
        self.body.addWidget(widget, stretch)
        return widget

    def clear_body(self):
        """`QLayout` 不能直接迭代（第 28 轮那条坑）→ 按 count 倒着取。"""
        while self.body.count():
            item = self.body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        return self

    def set_empty(self, text):
        self.empty.setText(text or "")
        self.empty.setVisible(bool(text))
        return self

    def open_table(self):
        self.asked.emit(self._key)
        return self._key

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.more.setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for one in self.findChildren(Bar):
            one.apply_theme(colors)
        # 颁奖台那几个 QLabel + 那几个头像（第 93 轮：`Podium.apply_theme` 原来没人喊）
        podium = getattr(self, "podium", None)
        if podium is not None:
            podium.set_theme(self._theme)
        return self


class TableCard(Card):
    """完整表格那张（`_tables.html` 三个宏）：列头 + 若干行。"""

    def __init__(self, parent=None, key="legends"):
        Card.__init__(self, parent, key, table=True)
        self.table = QTableWidget(0, 0)
        self.table.setObjectName("evoEveryoneTable")
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.add(self.table, 1)

    def set_view(self, data):
        got = table_of(self._key, data or {})
        columns = got["columns"]
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels([name for name, _right in columns])
        # 网页 `<th title=…>` 那句（`_stats_everyone.html:28-33` 六个表头 + `_tables:19,96`
        # 那两列）：挂到表头项上；ToolTipRole 再写一份给读屏 / 无障碍那条路
        tips = table_tips(self._key)
        for c, (name, _right) in enumerate(columns):
            head_item = self.table.horizontalHeaderItem(c)
            if head_item is None:
                continue
            tip = tips.get(name) or ""
            head_item.setToolTip(tip)
            if tip:
                head_item.setData(Qt.ItemDataRole.ToolTipRole, tip)
        self.table.setRowCount(len(got["rows"]))
        for r, (name, values) in enumerate(got["rows"]):
            self.table.setItem(r, 0, QTableWidgetItem(name))
            for c, value in enumerate(values, start=1):
                item = QTableWidgetItem("" if value is None else str(value))
                if columns[c][1]:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)
        for c, (_name, right) in enumerate(columns):
            self.table.setColumnWidth(c, 120 if c == 1 else (60 if right else 84))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.set_empty(got["empty_text"] if got["empty"] else "")
        self.title.setText(got["title"])
        return got

    def rows(self):
        return self.table.rowCount()


class YouCard(Card):
    """「你在 Evo 玩家中」那四格（2×2）：你的场均数字，超过了多少玩家。"""

    def __init__(self, parent=None):
        Card.__init__(self, parent, "you")
        #: ⚠ 第 124 轮：`style_stats.css:139` `.beat-row { display: grid; grid-template-columns:
        #: repeat(4, minmax(0, 1fr)); gap: 12px }` —— **基线四列**；`:131`
        #: `.stats-grid .beat-row { repeat(2, …) }` 这一张在 `.stats-grid` 里面（`_stats_everyone_cards.html:106`
        #: 那个 `you_card` 就是数据页网格里那张）→ **2×2**；`style_motion.css:91`
        #: （`@container page (max-width: 820px)`）那条 `repeat(2, …)` 是窄屏那一档，
        #: **壳里本来就 2×2**（`index // 2, index % 2`）→ 窄档不用换，缺的是 `minmax(0, 1fr)` 那一档：
        #: 两列各 `min-width: 0` + 各吃一半，窄窗压得下去（`index % 2` 只管摆位，轨道还是内容宽）
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)          # `.beat-row { gap: 12px }` + `.beat-tile` 那一圈边距 → 格间 8
        for col in range(2):
            grid.setColumnMinimumWidth(col, 0)      # minmax(0, 1fr) 那个 0
            grid.setColumnStretch(col, 1)           # 两列各吃一半
        self.tiles = []
        for index in range(4):
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            label = QLabel("")
            label.setObjectName("evoTileLabel")
            box.addWidget(label)
            value = QLabel("")
            value.setObjectName("evoTileValue")
            box.addWidget(value)
            bar = Bar()
            box.addWidget(bar)
            text = QLabel("")
            text.setObjectName("evoTileText")
            box.addWidget(text)
            holder = QWidget(self)
            #: ⚠ `.beat-tile { padding: 16px 18px; border: 1px solid row-border; border-radius: 6px;
            #: background: inset; min-width: 0 }` —— 内边距壳里补（`contentsMargins` 上得去），
            #: 那一圈边 / 底色 / 圆角走 QSS（`evoBeatTile` 这个名报给 agent-6，铁律 7 要 transparent 那条）
            holder.setObjectName("evoBeatTile")
            box.setContentsMargins(18, 16, 18, 16)
            holder.setLayout(box)
            grid.addWidget(holder, index // 2, index % 2)
            self.tiles.append({"label": label, "value": value, "bar": bar, "text": text, "widget": holder})
        self.add_holder = grid
        self.body.addLayout(grid)

    def set_view(self, data):
        got = you_tiles(data)
        for index, slot in enumerate(self.tiles):
            tile = got[index] if index < len(got) else None
            slot["label"].setText(tile["label"] if tile else "")
            slot["value"].setText(tile["value"] if tile else "")
            slot["bar"].set_width(tile["width"] if tile else 0)
            #: ⚠ 第 215 轮：beat-track 的 aria-label「超过 X% 的玩家」
            slot["bar"].setAccessibleName(tile["text"] if tile else "")
            slot["text"].setText(tile["text"] if tile else "")
            slot["widget"].setVisible(tile is not None)
        return got

    def apply_theme(self):
        Card.apply_theme(self)
        colors = self.colors()
        for slot in self.tiles:
            slot["label"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            slot["value"].setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
            slot["text"].setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self


class TiersCard(Card):
    """收起来的「更多：段位分布」（模板 127 行那个 `<details>`）。"""

    def __init__(self, parent=None):
        Card.__init__(self, parent, "tiers")
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(3)
        self.body.addLayout(self.rows_box)
        self.rows = []

    def set_view(self, data):
        while self.rows_box.count():
            item = self.rows_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.rows = []
        for one in tier_rows(data):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            name = QLabel(one["name"] + (f" {TIER_YOU_TAG}" if one["you"] else ""))
            name.setObjectName("evoTierName")
            name.setFixedWidth(96)
            row.addWidget(name)
            bar = Bar()
            bar.set_width(one["width"])
            #: ⚠ 第 215 轮：选用率条的读屏说明（跟旁边 count 同一句）
            bar.setAccessibleName(one.get("text") or "")
            row.addWidget(bar, 1)
            count = QLabel(one["text"])
            count.setObjectName("evoTierCount")
            row.addWidget(count)
            holder = QWidget(self)
            holder.setLayout(row)
            self.rows_box.addWidget(holder)
            self.rows.append({"name": name, "bar": bar, "count": count, "widget": holder, "data": one})
        self.setVisible(bool(self.rows))
        return self.rows

    def apply_theme(self):
        Card.apply_theme(self)
        colors = self.colors()
        for one in self.rows:
            one["name"].setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
            one["count"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            one["bar"].apply_theme(colors)
        return self


class RowsCard(Card):
    """传奇热度 / 热门组合 / 大家常用的武器三张卡（模板 cards 那三个宏）：
    多于三个时台上摆前三、下面接第四第五（带名次列）。"""

    def __init__(self, parent=None, key="legends"):
        Card.__init__(self, parent, key)
        self._key = key
        self.podium = None

    def set_view(self, data, peek=PEEK):
        got = data or {}
        self.clear_body()
        self.podium = None
        self.rows = []
        if self._key == "legends":
            view = legend_rows(got, peek)
        elif self._key == "combos":
            view = combo_rows(got, peek)
        else:
            view = weapon_rows(got, peek)
        if not view["all"]:
            self.set_empty(card_empty(self._key))
            return view
        if view.get("podium"):
            self.podium = Podium(self, view["podium"], "legend" if self._key == "legends" else "combo")
            self.add(self.podium)
            self.show_more(view["count"] > PEEK, view["count"])
        for one in view["rest"]:
            self.rows.append(self._row(one))
        self.set_empty("")
        return view

    def _row(self, one):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        rank = QLabel(str(one.get("rank", "")))
        rank.setObjectName("evoRowRank")
        rank.setFixedWidth(20)
        row.addWidget(rank)
        name = QLabel(one.get("name") or legend_names(one.get("legends")))
        name.setObjectName("evoRowName")
        name.setFixedWidth(90)
        row.addWidget(name)
        bar = Bar()
        bar.set_width(one.get("pick_width") or one.get("share_width") or 0)
        #: ⚠ 第 215 轮：选用/占比条的读屏说明
        bar.setAccessibleName(one.get("text") or one.get("name") or "")
        row.addWidget(bar, 1)
        value = QLabel(one.get("pick") or one.get("share") or one.get("rate") or "")
        value.setObjectName("evoRowValue")
        # peek 表头那句说明（`_cards:22,53,83`）—— Qt 卡片没有表头行，挂在这个值上
        row_tip = ROW_TIPS.get(self._key) or ""
        value.setToolTip(row_tip)
        value.setAccessibleName(row_tip)
        row.addWidget(value)
        place = QLabel(str(one.get("place") or ""))
        place.setObjectName("evoRowMeta")
        row.addWidget(place)
        holder = QWidget(self)
        holder.setLayout(row)
        self.add(holder)
        return {"rank": rank, "name": name, "bar": bar, "value": value, "place": place, "widget": holder}

    def apply_theme(self):
        Card.apply_theme(self)
        colors = self.colors()
        for one in getattr(self, "rows", []):
            one["rank"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            one["name"].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            one["value"].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            one["place"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            one["bar"].apply_theme(colors)
        return self


class EveryonePage(_Themed, QScrollArea):
    """「全体玩家」那一页（`stats_all.html` 那个骨架）：没开 → 锁定卡；开了 → 三张卡；
    点「查看完整表格」换成三张完整表格（还是同一页，不是新页）。

    ⚠ 第 425 轮复查：`stats_all.html:33` 1 处 aria-hidden="true"——刷新按钮里那个 16px
    的循环箭头 svg（`:32` everyone-refresh 图标按钮内部）。壳里那批是 QToolButton 文字
    顶着（accessibleName「刷新全体玩家的数据」已报，svg 天然不念，aria-hidden 等价）。
    顶着（accessibleName「刷新全体玩家的数据」已报，svg 天然不念，aria-hidden 等价，
    这条是复查）。

    ⚠ 第 459 轮复查（P2 aria-label 面）：`stats_all.html` 4 条 aria-label 壳侧对账——
    刷新全体玩家的数据（:32 → refresh btn 顶着，:1100 已报）· 统计范围（:52 seg →
    壳侧 FilterSeg 顶着）· 模式（:60 seg）· 段位（:69 seg）——壳侧 accessibleName/
    文字全顶着，读屏念名字（aria-label 等价）。
    """

    KEYS = ("legends", "combos", "weapons")

    filter_picked = Signal(str)   # 范围 / 模式 / 段位换了（值是 "range" / "mode" / "tier"）
    asked_refresh = Signal()      # 右上角那个刷新 = 网页的 POST /stats/everyone/refresh

    def __init__(self, parent=None, data=None, filters=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoEveryonePage")
        self.setWidgetResizable(True)
        self._data = data or {}
        self._filters = dict(filters or {})
        self._mode = "cards"
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        pad = list(qt_theme.CONTENT_PAD[:4]) + [16] * (4 - len(qt_theme.CONTENT_PAD[:4]))
        box.setContentsMargins(*pad)  # 四个 int（第 22 条坑又踩：[:2] 只给两个）
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.head = QLabel("")
        self.head.setObjectName("evoEveryoneHead")
        head.addWidget(self.head)
        head.addStretch(1)
        self.back = QPushButton("← 全体玩家")
        self.back.setObjectName("evoEveryoneBack")
        self.back.clicked.connect(self.show_cards)
        head.addWidget(self.back)
        self.back.setVisible(False)
        # 右边那句「N 名玩家 · N 局 · 更新于 X」（`head_line` 算的，就在 self.head 上）+ 刷新。
        # 网页只在开了匿名统计时显示整块 everyone-meta（`stats_all.html:29-36`），锁住那页没有
        self.meta = QLabel("")
        self.meta.setObjectName("evoEveryoneMeta")
        self.meta.setProperty("muted", True)
        self.meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.meta)
        self.refresh = QPushButton("")
        self.refresh.setObjectName("evoRefresh")
        self.refresh.setFixedSize(34, 34)
        #: ⚠ 第 122 轮：`stats_all.html:32` 那颗是**两个属性** ——
        #: `aria-label="刷新全体玩家的数据"` + `title="刷新"`（`_page_refresh.html:4` 同一个模子）。
        #: 壳里原来只挂了 title 那一半，而且挂的还是 JS 注释里那句「下载一次汇总」（`stats_all.html:120`）
        self.refresh.setToolTip("刷新")
        self.refresh.setAccessibleName("刷新全体玩家的数据")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.refresh.setProperty("_evo_hand_cursor", True)
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.clicked.connect(self.asked_refresh)
        head.addWidget(self.refresh)
        box.addLayout(head)
        # 三行筛选（`stats_all.html:60-84`）：统计范围、模式，段位那一行**只在模式是排位时**出现
        # （模板 74 行那个 `{% if mode == 'ranked' %}`）。FilterSeg 默认勾第一项，所以「本赛季」得排最前
        got_ranges = ranges()
        range_items = [(k, got_ranges[k]) for k in ("season", "all", "7d") if k in got_ranges] \
            or list(got_ranges.items())
        self.ranges = FilterSeg(items=range_items or [("season", "本赛季")], title="统计范围")
        self.ranges.setObjectName("evoAllRanges")
        self.ranges.picked.connect(self._range_picked)
        box.addWidget(self.ranges)
        mode_items = [("", "全部")] + [(k, v) for k, v in modes_list().items() if k]
        self.modes = FilterSeg(items=mode_items or [("", "全部")], title="模式")
        self.modes.setObjectName("evoAllModes")
        self.modes.picked.connect(self._mode_picked)
        box.addWidget(self.modes)
        tier_items = [("all", "全部段位")] + [(k, v) for k, v in tiers_filter().items() if k != "all"]
        self.tiers = FilterSeg(items=tier_items or [("all", "全部段位")], title="段位")
        self.tiers.setObjectName("evoAllTiers")
        self.tiers.picked.connect(self._tier_picked)
        box.addWidget(self.tiers)
        # 老的汇总里没有本赛季时页面上说一句（`stats_all.html:87-95` 那张 empty-card）
        self.missing = QLabel("")
        self.missing.setObjectName("evoRangeEmpty")
        self.missing.setProperty("card", True)
        self.missing.setWordWrap(True)
        box.addWidget(self.missing)
        self.missing.setVisible(False)
        # 锁住那页 / 那四张卡 / 那三张表 三块换着显。第 34 条坑：`QVBoxLayout` 没有 setVisible，
        # 三个 QStackedWidget 的页得是 QWidget，不能直接是布局
        self.pages = QStackedWidget(self)
        self.pages.setObjectName("evoEveryoneStack")
        self.locked = LockedPage(self.pages)
        self.pages.addWidget(self.locked)
        self.cards_host = QWidget(self.pages)
        self.cards_box = QVBoxLayout(self.cards_host)
        self.cards_box.setContentsMargins(0, 0, 0, 0)
        self.cards_box.setSpacing(8)
        self.cards = {"legends": RowsCard(self, "legends"), "combos": RowsCard(self, "combos"),
                      "weapons": RowsCard(self, "weapons"), "you": YouCard(self), "tiers": TiersCard(self)}
        for key in CARD_ORDER:
            self.cards[key].asked.connect(self.show_table)
            self.cards_box.addWidget(self.cards[key])
        self.cards_box.addStretch(1)
        self.pages.addWidget(self.cards_host)
        self.tables_host = QWidget(self.pages)
        self.tables_box = QVBoxLayout(self.tables_host)
        self.tables_box.setContentsMargins(0, 0, 0, 0)
        self.tables_box.setSpacing(8)
        self.tables = {key: TableCard(self.tables_host, key) for key in self.KEYS}
        for key in self.KEYS:
            self.tables_box.addWidget(self.tables[key])
        self.tables_box.addStretch(1)
        self.pages.addWidget(self.tables_host)
        box.addWidget(self.pages, 1)
        self.set_data(self._data)

    # ---------- 状态 ----------
    def data(self):
        return self._data

    def filters(self):
        return dict(self._filters)

    def mode(self):
        return self._mode

    def set_filters(self, filters):
        """换筛选条件。`pick` 不发信号 —— 外面是「换完条件顺手把勾摆对」，再 emit 就绕回来了。"""
        self._filters = dict(filters or {})
        self.ranges.pick(self._filters.get("range") or "season")
        self.modes.pick(self._filters.get("mode") or "")
        self.tiers.pick(self._filters.get("tier") or "all")
        self._tier_row()
        return self._filters

    def _tier_row(self):
        """段位那一行只在排位时出现（`stats_all.html:74`）。"""
        self.tiers.setVisible((self._filters.get("mode") or "") == "ranked")

    # 三个 `_picked` 里都先 `pick` 一下：点按钮那条路 `FilterSeg._pick` 已经画过了，
    # 但外面直接调（测试、`set_filters` 之后重摆）就没人画 —— `key()` 读的是 isChecked，
    # 不画就还是旧的勾
    def _range_picked(self, key):
        self.ranges.pick(key)
        self._filters["range"] = key
        self.filter_picked.emit("range")

    def _mode_picked(self, key):
        self.modes.pick(key)
        self._filters["mode"] = key
        self._tier_row()
        self.filter_picked.emit("mode")

    def _tier_picked(self, key):
        self.tiers.pick(key)
        self._filters["tier"] = key
        self.filter_picked.emit("tier")

    def set_data(self, data):
        self._data = data or {}
        line = head_line(self._data)
        self.head.setText(line)
        # 网页那句是 head 右边那个 span，这里分两处写：左边一句 + 右边一句同样的字（读屏读两遍也不冲突，
        # 因为锁住那页两处都是空的）。没数据时整块空着
        self.meta.setText("" if line == self.head.text() else line)
        #: ⚠ 第 259 轮：`stats_all.html:31` everyone-status `role="status" aria-live="polite"`
        #: ——网页读屏自动播报「N 名玩家 · N 局 · 更新于 X」。壳里 meta 是 QLabel，
        #: 变文字要 setAccessibleDescription 才播报——同步
        self.meta.setAccessibleDescription("" if line == self.head.text() else line)
        #: `:78-83`：`season_missing` 那一档整块换成那两句（`:281` 那个 `season_note()`
        #: 是页头那一句，两个不是一处）
        note = SEASON_MISSING if self._data.get("season_missing") else season_note(self._data)
        self.missing.setText(note)
        self.missing.setVisible(bool(note) and bool(self._data.get("season_missing")))
        for key in CARD_ORDER:
            self.cards[key].set_view(self._data)
        for key in self.KEYS:
            self.tables[key].set_view(self._data)
        # 第 34 条坑的下半：stack 的索引 0 就是「锁住那页」，数据满的时候也得切走一次
        if self._mode != "table":
            self.show_cards()
        return self

    def _locked(self):
        """数据满不满（不看 stack 索引——第 34 条坑的下半：`locked_shown()` 读的就是索引，会绕回来）。"""
        return is_locked(self._data) or not (self._data.get("legends") or self._data.get("combos") or
                                            self._data.get("weapons"))

    def show_cards(self, _key=None):
        self._mode = "cards"
        self.back.setVisible(False)
        self.pages.setCurrentIndex(0 if self._locked() else 1)
        return self._mode

    def show_table(self, key):
        """点卡片那个「查看完整表格」（模板 5–8 行：还是同一页的骨架，不是新页面）。"""
        self._mode = "table"
        for one in self.KEYS:
            self.tables[one].setVisible(one == key)
        self.pages.setCurrentIndex(2)
        self.back.setVisible(True)
        return self._mode

    def locked_shown(self):
        return self.pages.currentIndex() == 0

    def apply_theme(self):
        colors = self.colors()
        self.head.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for one in (self.locked, *self.cards.values(), *self.tables.values(),
                    self.ranges, self.modes, self.tiers):
            one.apply_theme()
        return self

    def card(self, key):
        return self.cards.get(key)

    def table(self, key):
        return self.tables.get(key)


def everyone_page(data=None, filters=None):
    return EveryonePage(data=everyone_data(data) if data is None else data, filters=filters)


def everyone_data(data=None, **kwargs):
    return page(**kwargs) if data is None else data


def attach_page(page_host, data=None, filters=None):
    """塞进 `qt_app` 的数据页（`view="all"` 那一栏）。"""
    area = EveryonePage(page_host if isinstance(page_host, QWidget) else None, data, filters)
    if isinstance(page_host, QWidget):
        page_host._everyone = area
    return area


__all__ += ["Bar", "Podium", "LockedPage", "Card", "TableCard", "YouCard", "TiersCard", "RowsCard", "EveryonePage",
            "everyone_page", "everyone_data", "attach_page"]
