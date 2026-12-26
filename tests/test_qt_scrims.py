# -*- coding: utf-8 -*-
"""电竞页那两个子页的测试（第 40 轮）。

单独跑：python tests/test_qt_scrims.py
四组：logic_checks 纯逻辑 + chip_checks 共用的几块和卡片 + board_checks 积分榜 + wk_checks 每周总结。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtsc"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import panel_esports as P  # noqa: E402
import qt_scrims as S  # noqa: E402

app = QApplication.instance() or QApplication([])

EV = [{"id": "a", "name": "ALGS S29", "day": "今天", "weekday": "周四", "games": 12, "on": True, "live": True,
       "state": "live"},
      {"id": "b", "name": "ALGS S30", "day": "11-24", "weekday": "周一", "games": 9, "on": False, "live": False,
       "state": "ended"}]
COLS = [{"n": 1, "map": "世界尽头", "time": "23:05"}, {"n": 2, "map": "风暴点", "time": "23:50"}]
ROWS = [{"rank": 1, "name": "Team Liquid", "initial": "T", "points": 120, "kills": 42,
         "cells": [{"p": 1, "cls": "p1", "tip": "第 1 局：第 1 名"}, {"p": 2, "cls": "p2", "tip": "第 2 局：第 2 名"}],
         "players": [{"name": "Alienwaredwight", "legend": None, "line": "伤害 7230", "kills": 18,
                      "cells": [{"kills": 9, "damage": 1130, "icon": None, "tip": "第 1 局：艾许"}, None]}]},
        {"rank": 2, "name": "TSM", "initial": "T", "points": 98, "kills": 35,
         "cells": [{"p": 4, "cls": "mid", "tip": "第 1 局"}, {"p": None, "cls": None, "tip": ""}], "players": []}]
SCRIMS = {"off": 0, "error": None, "fresh": 1, "fetched_text": "今天 23:05", "stale_for": None, "events": EV,
          "board": EV[0], "cols": COLS, "rows": ROWS, "updated": "12-01 23:50",
          "next": {"day": "明天", "weekday": "周一", "time": "23:00", "name": "AvB (+CvD)"}}
WK = {"off": 0, "error": None, "fresh": 1, "fetched_text": None, "stale_for": "3 小时",
      "weeks": [{"start": "2026-12-01", "label": "12-01 – 12-07", "live": True, "games": 12, "on": True, "url": "x"},
                {"start": "2026-11-24", "label": "11-24 – 11-30", "live": False, "games": 20, "on": False, "url": "y"}],
      "boards": [{"key": "teams", "label": "队伍", "on": True, "url": "a"},
                 {"key": "legends", "label": "英雄", "on": False, "url": "b"}],
      "maps": [{"name": "全部地图", "games": 12, "on": True, "url": "m"},
               {"name": "世界尽头", "games": 5, "on": False, "url": "m2"}],
      "regions": [{"name": "APAC-N", "on": True, "url": "r"}, {"name": "EMEA", "on": False, "url": "r2"}],
      "board": {"key": "teams", "label": "队伍", "week": "12-01 – 12-07", "map": "全部地图", "live": True},
      "cols": [{"key": "games", "label": "局数", "on": False, "aria": None, "arrow": None, "url": "s1"},
               {"key": "avg_points", "label": "场均积分", "on": True, "aria": "descending", "arrow": "desc",
                "url": "s2"}],
      "rows": [{"rank": 1, "name": "Team Liquid", "initial": "T",
                "cells": [{"text": "12", "on": False, "bar": None}, {"text": "98.6", "on": True, "bar": 100}]},
               {"rank": 2, "name": "TSM", "initial": "T",
                "cells": [{"text": "11", "on": False, "bar": None}, {"text": "92.1", "on": True, "bar": 93}]}],
      "scope_games": 12, "minimum": 3, "hidden": 2, "updated": "12-01 23:50"}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["team_initial 五个"] = [S.team_initial(x) for x in ("Team Liquid", "TEAM LIQUID", "?队", "", None)] == \
                          ["T", "T", "队", "?", "?"]
    out["state_tag 四个"] = [S.state_tag(x) for x in ("live", "stale", "ended", None)] == \
                        ["进行中", "更新异常", "已结束", "已结束"]
    out["state_kind"] = [S.state_kind(x) for x in ("live", "stale", "ended")] == ["live", "warn", "tag"]
    out["count_text 两截"] = S.count_text(12) == "已统计 12 局"
    out["count_text 三截"] = S.count_text(12, "12-01 23:05") == "已统计 12 局 · 更新于 12-01 23:05"
    out["next_text"] = S.next_text({"day": "明天", "weekday": "周一", "time": "23:00", "name": "AvB (+CvD)"}) == \
                       "明天 周一 23:00 AvB (+CvD)"
    out["next_text 空"] = S.next_text(None) == ""
    out["event_aria"] = S.event_aria({"name": "ALGS S29", "day": "今天", "weekday": "周四", "games": 12,
                                      "live": 1}) == "ALGS S29，今天 周四，12 局，进行中"
    out["event_aria 没播"] = S.event_aria({"name": "x", "day": "11-24", "weekday": "周一", "games": 9}) == \
                         "x，11-24 周一，9 局"
    out["event_sub"] = S.event_sub({"day": "12-01", "weekday": "周四", "games": 12}) == "12-01 周四 · 12 局"
    out["place_key 八个"] = [S.place_key(x) for x in (1, 2, 3, 4, 10, 11, None, "abc")] == \
                        ["p1", "p2", "p2", "mid", "mid", "low", "low", "low"]
    out["place_tip"] = S.place_tip(2, "世界尽头", 1, 13, 25) == "第 2 局 · 世界尽头：第 1 名，13 杀，25 分"
    out["place_tip 没图"] = S.place_tip(2, "", 1) == "第 2 局：第 1 名"
    out["place_tip 空值"] = S.place_tip(1, "", 2, None, None) == "第 1 局：第 2 名"
    out["player_tip"] = S.player_tip(1, "世界尽头", "艾许", 7, 1130, 2, 7, 1083) == \
                        "第 1 局 · 世界尽头：艾许，7 杀，1130 伤害，2 助攻，7 击倒，存活 18 分 03 秒"
    out["survival_text"] = (S.survival_text(1083), S.survival_text(59)) == ("18 分 03 秒", "0 分 59 秒")
    out["game_head_text"] = S.game_head_text(3, "世界尽头") == "第 3 局 世界尽头"
    out["game_head 没图"] = S.game_head_text(3, "") == "第 3 局"
    out["game_head_title"] = (S.game_head_title("23:05"), S.game_head_title(None)) == ("23:05 开始", "")
    out["board_sub"] = S.board_sub("12-01", "周一", 12) == "12-01 周一 · 12 支队伍"
    out["legend_tip"] = S.legend_tip("Team Liquid", "艾许") == "，Team Liquid，常用 艾许"
    out["legend_tip 没英雄"] = S.legend_tip("Team Liquid", None) == "，Team Liquid"
    out["week_label"] = S.week_label("2026-12-01") == "12-01 – 12-07"
    out["week_sub"] = S.week_sub("12-01 – 12-07", "全部地图", 12) == "12-01 – 12-07 · 全部地图 · 12 局"
    out["week_sub 两截"] = S.week_sub("12-01 – 12-07", "世界尽头") == "12-01 – 12-07 · 世界尽头"
    out["week_aria"] = S.week_aria({"label": "12-01 – 12-07", "live": 1, "games": 12}) == \
                       "12-01 – 12-07，这周还没过完，12 局"
    out["week_aria 两个"] = S.week_aria({"label": "11-24 – 11-30", "live": 0}) == "11-24 – 11-30"
    out["week_sub_text 三个"] = [S.week_sub_text({"live": 1, "games": 12}), S.week_sub_text({"live": 0}),
                                 S.week_sub_text({"live": 0, "games": 3})] == \
                            ["本周 · 进行中 · 12 局", "已结束", "已结束 · 3 局"]
    out["chip_aria"] = (S.chip_aria("队伍"), S.chip_aria("世界尽头", 12)) == ("队伍", "世界尽头 12")
    out["map_label 三个"] = [S.map_label(x) for x in ("all", None, "world's edge")] == \
                        ["全部地图", "全部地图", "world's edge"]
    out["bar_width 五个"] = [S.bar_width(50, 100, True, False), S.bar_width(50, 100, False, False),
                             S.bar_width(50, 100, True, True), S.bar_width(50, 0, True, False),
                             S.bar_width(None, 100, True, False)] == [50, None, None, None, None]
    out["sort_flip"] = (S.sort_flip("desc", False), S.sort_flip("asc", False)) == ("asc", "desc")
    out["sort_default"] = (S.sort_default(True), S.sort_default(False)) == ("asc", "desc")
    out["sort_aria"] = (S.sort_aria(True, "asc"), S.sort_aria(True, "desc"), S.sort_aria(False, "asc")) == \
                       ("ascending", "descending", None)
    out["wk_caption"] = S.wk_caption("12-01 – 12-07", "全部地图", "队伍",
                                     [{"on": True, "label": "场均积分", "arrow": "desc"}]) == \
                        "12-01 – 12-07，全部地图，队伍榜，按场均积分从大到小排。点列头可以换排序"
    out["wk_none"] = S.wk_none("队伍", 3) == "这一周、这张图还没有队伍够 3 局。"
    out["wk_legend 队伍"] = S.wk_legend("队伍", S.ALL_MAPS, 3, 12, "teams") == \
                           "全部地图至少打 3 局才上榜，另有 12 支队伍不够"
    out["wk_legend 选手"] = S.wk_legend("选手", "世界尽头", 3, None, "players") == "单张地图至少打 3 局才上榜"
    out["wk_legend 英雄"] = S.wk_legend("英雄", S.ALL_MAPS, 3, None, "legends") == \
                           "出场率：用了这个英雄的队伍局数 ÷ 全部队伍局数"
    out["wk_legend_extra"] = (S.wk_legend_extra("teams"), S.wk_legend_extra("players")) == ("平均名次越小越好", "")
    out["sub_state 六个"] = [S.sub_state({"off": 1}), S.sub_state({"missing": 1}), S.sub_state({"fresh": 0}),
                             S.sub_state({"fresh": 1, "stale_for": "3 小时"}), S.sub_state({"fresh": 1}),
                             S.sub_state({})] == ["off", "none", "info", "warn", "", "info"]
    # 空 dict 走 `not fresh` 那条 → info（缺 fresh 键等于没连上）
    out["sub_none_text"] = (S.sub_none_text("连不上"), S.sub_none_text(None), S.sub_none_text("")) == \
                           ("连不上", S.EMPTY_HINT, S.EMPTY_HINT)
    out["banner 两条"] = (S.banner_info("今天 23:05", "积分"), S.banner_warn("3 小时", "每周总结")) == \
                        ("这次没连上，下面是今天 23:05读到的积分，可能不是最新的。",
                         "已经 3 小时没有更新了，下面的每周总结可能不是最新的。")
    #: 第 118 轮两条（`tools/qt_copy.py --shells-only` 量的那两条）：
    #: `esports_weekly.html:121` 那个 `.sc-legend` 第一个 `<span>`；
    #: `:27` 那半句「读到的每周总结」是**一片**（`{{ fetched_text }}` 两侧的空格才是模板那边的切点）
    #: —— 壳里原来 `BANNER_MID` + `what` 两段拼，尺子只切到「读到的」三个字
    out["wk_legend_head"] = S.wk_legend_head() == S.WK_LEGEND_HEAD == "点列头换排序，再点一次反过来"
    out["banner 每周总结那半句"] = S.banner_info(None, "每周总结") == \
                               "这次没连上，下面是上次读到的每周总结，可能不是最新的。"
    out["BANNER_MID 两个词"] = sorted(S.BANNER_MID) == ["每周总结", "积分"]
    out["BANNER_MID 查表兜底"] = "读到的选手" in S.banner_info(None, "选手")
    out["powered_url"] = (S.powered_url(), S.powered_url("x")) == (S.POWERED_URL, "x")
    out["powered 对 panel"] = S.POWERED_URL == P.SCRIMS_POWERED_URL
    out["常量两个 title"] = sorted(S.SUB_TITLE) == ["scrims", "weekly"]
    out["常量两个空态"] = sorted(S.EMPTY_OFF) == ["scrims", "weekly"]
    out["常量两个 banner 词"] = sorted(S.WHAT) == ["scrims", "weekly"]
    out["两个 PAGE_TITLE"] = all("Evo" in value for value in S.PAGE_TITLE.values())
    out["DASH"] = S.DASH == "—"
    out["PLACE_CSS 四档"] = len(S.PLACE_CSS) == 4
    return out


# ---------- ② 共用的几块 + 卡片 ----------
def chip_checks():
    out = {}
    dot = S.LiveDot(size=9)
    dot.show()
    app.processEvents()
    out["dot 尺寸"] = dot.dot_size() == 9 and dot.width() == 9
    out["dot 画了"] = dot.grab().width() == 9
    dot.set_theme({"live": "#fff"})
    out["dot 没 colors 也不炸"] = dot.grab().width() == 9
    link = S.GhostLink(text="再试一次", url="https://x/")
    link.show()
    app.processEvents()
    out["link 文案"] = link.text() == "再试一次"
    out["link url"] = link.url() == "https://x/"
    out["link 换文案"] = link.set_text("重连") == "重连"
    out["link open"] = link.open() == "https://x/"
    empty = S.SubEmpty(key="scrims", state="off")
    empty.resize(420, 120)
    empty.show()
    app.processEvents()
    out["空 off 标题"] = empty.title.text() == S.EMPTY_OFF["scrims"]
    out["空 off 那句藏"] = empty.desc.isHidden()
    out["空 off 键藏"] = empty.retry.isHidden()
    out["空 off state"] = empty.set_state("off") == "off"
    empty.set_state("none", "连不上")
    out["空 none 标题"] = empty.title.text() == S.EMPTY_NONE["scrims"]
    out["空 none 那句"] = empty.desc.text() == "连不上"
    out["空 none 键显"] = not empty.retry.isHidden()
    empty.set_state("none")
    out["空 兜底那句"] = empty.desc.text() == S.EMPTY_HINT
    empty.set_state("none", None)
    out["空 空串也兜底"] = empty.desc.text() == S.EMPTY_HINT
    out["空 键名兜底"] = S.SubEmpty(key="zz")._key == "scrims"
    banner = S.SubBanner(key="scrims")
    banner.resize(520, 70)
    banner.show()
    app.processEvents()
    banner.set_state("info", "今天 23:05")
    out["banner info"] = banner.text.text() == S.banner_info("今天 23:05", "积分")
    out["banner info 键显"] = not banner.retry.isHidden()
    banner.set_state("warn", for_text="3 小时")
    out["banner warn"] = banner.text.text() == S.banner_warn("3 小时", "积分")
    out["banner warn 键藏"] = banner.retry.isHidden()
    out["banner kind"] = banner.kind() == "warn"
    powered = S.Powered(url="https://x/")
    powered.resize(320, 40)
    powered.show()
    app.processEvents()
    out["powered url"] = powered.url() == "https://x/"
    out["powered 换"] = powered.set_url("y") == "y" and powered.url() == "y"
    out["powered 兜底"] = S.powered_url() == "https://www.bohedata.site/"
    chip = S.ScrimChip(one=EV[0])
    chip.resize(240, 60)
    chip.show()
    app.processEvents()
    out["chip 名"] = chip.name.text() == "ALGS S29"
    out["chip sub"] = chip.sub.text() == "今天 周四 · 12 局"
    out["chip on"] = chip.on() is True
    out["chip live 点显"] = not chip.dot.isHidden()
    out["chip aria"] = chip.aria() == "ALGS S29，今天 周四，12 局，进行中"
    out["chip id"] = chip.one_id() == "a"
    chip.set_one(EV[1])
    out["chip 换一张"] = (chip.one_id(), chip.on(), chip.live(), chip.dot.isHidden()) == ("b", False, False, True)
    out["chip apply_theme"] = chip.apply_theme() is chip
    got = []
    chip.picked.connect(lambda key: got.append(key))
    chip.name.mousePressEvent(None)
    out["chip picked"] = got == ["b"]
    two = [S.ScrimChip(one=item) for item in EV]
    out["两张都建"] = [one.one_id() for one in two] == ["a", "b"]
    return out


# ---------- ③ 积分榜 ----------
def board_checks():
    out = {}
    cell = S.PlaceCell(cell={"p": 1, "tip": "第 1 局：第 1 名"})
    cell.show()
    app.processEvents()
    out["PlaceCell 文字"] = cell.text() == "1"
    out["PlaceCell 档"] = cell.key() == "p1"
    out["PlaceCell tip"] = cell.tip() == "第 1 局：第 1 名"
    out["PlaceCell set"] = cell.set_cell({"p": 11, "tip": "x"}) == "low"
    out["PlaceCell 认不出"] = S.place_key(None) == "low"
    pcell = S.PlayerCell(cell={"kills": 9, "damage": 1130, "tip": "第 1 局"})
    pcell.show()
    app.processEvents()
    out["PlayerCell 两个数"] = (pcell.kill_text(), pcell.damage_text()) == ("9", "1130")
    out["PlayerCell tip"] = pcell.tip() == "第 1 局"
    pcell.set_cell({"kills": None, "damage": None, "tip": ""})
    out["PlayerCell 占位"] = (pcell.kill_text(), pcell.damage_text()) == ("—", "—")
    # 每一局那一格前面的小头像（`esports_scrims.html:122` 的 `{{ legend_icon(x.icon) }}`，第 93 轮）。
    # `.sc-pg-top .legend-icon`（`style_esports.css:201`）是 **14 像素、muted**
    pcell.set_cell({"kills": 3, "damage": 500, "tip": "x", "icon": "legends/wraith.svg"})
    out["PlayerCell 头像是 14 见方的 LegendIcon"] = (
        isinstance(pcell.icon, S.LegendIcon) and pcell.icon.width() == 14
        and pcell.icon.height() == 14)
    out["PlayerCell 那一格有图（数据里给的是路径）"] = not pcell.icon.pixmap().isNull()
    pcell.set_cell({"kills": 3, "damage": 500, "tip": "x"})
    out["PlayerCell 没图：空图、照样 14 见方"] = pcell.icon.pixmap().isNull() and pcell.icon.width() == 14
    out["`_cell_legend` 取 icon 那个路径（每一局那一格没有中文名）"] = (
        S._cell_legend({"icon": "legends/wraith.svg"}) == "legends/wraith.svg"
        and S._cell_legend({}) == "")
    row = S.ScrimRow(row=ROWS[0], cols=COLS)
    row.resize(700, 40)
    row.show()
    app.processEvents()
    out["ScrimRow 名次"] = row.rank.text() == "1"
    out["ScrimRow 队名"] = row.name.text() == "Team Liquid"
    out["ScrimRow 有选手"] = row.has_players() is True
    out["ScrimRow 两格"] = len(row.cells) == 2
    # 选手那一行前面的小头像（`:116` 的 `{{ legend_icon(p.legend.icon if p.legend else None) }}`）
    # `.sc-player-in .legend-icon` 用默认的 **18 像素**（`style_esports.css:550`）
    line = next(iter(row.player_rows()), None)
    if line is None:  # ROWS[0] 那一队没有选手，单独造一个
        line = S.PlayerRow(row, {"name": "Alienwaredwight",
                                 "legend": {"zh": "艾许", "icon": "legends/wraith.svg"}}, COLS)
    out["选手行的头像是 18 见方的 LegendIcon"] = (
        isinstance(line.icon, S.LegendIcon) and line.icon.width() == 18)
    out["选手行那一格有图"] = not line.icon.pixmap().isNull()
    out["ScrimRow 收着"] = row.expanded() is False
    out["ScrimRow toggle"] = row.toggle() is True
    out["ScrimRow 再按"] = row.toggle() is False
    row2 = S.ScrimRow(row=ROWS[1], cols=COLS)
    out["ScrimRow 没选手"] = row2.has_players() is False
    out["ScrimRow 没图那格"] = row2.cells[1].text() == "None" or row2.cells[1].text() == ""
    row2.set_row({"rank": 9, "name": "FAV", "initial": "F", "points": None, "kills": None,
                  "cells": [{"p": 2}, {"p": 3}]}, COLS)
    out["ScrimRow set_row"] = (row2.rank.text(), row2.name.text(), row2.points.text()) == ("9", "FAV", "—")
    out["ScrimRow apply_theme"] = row2.apply_theme() is row2
    board = S.ScrimBoard(board=EV[0], cols=COLS, rows=ROWS, updated="12-01 23:50")
    board.resize(900, 320)
    board.show()
    app.processEvents()
    out["Board 标题"] = board.name.text() == "ALGS S29"
    out["Board 两行"] = board.row_count() == 2
    out["Board 两列"] = board.col_count() == 2
    out["Board 标"] = board.tag_text() == "进行中"
    out["Board 点显"] = not board.dot.isHidden()
    out["Board 句"] = board.count_text() == "已统计 2 局 · 更新于 12-01 23:50"
    out["Board 表头六个"] = len(board.heads) == 6
    # 第 85 轮：那一格是两行（「第 N 局」+ 地图名，网页是两个 span 各一行）
    out["Board 表头文字"] = board.heads[4].text() == "第 1 局\n世界尽头"
    out["Board 表头对齐"] = board.heads[4].width() == 76
    out["Board 表头重摆"] = (board.set_rows(ROWS, COLS[:1], None, EV[0]), len(board.heads))[1] == 5
    board.set_rows([], [], None, EV[1])
    out["Board 空"] = board.row_count() == 0 and board.tag_text() == "已结束"
    board.set_rows(ROWS, COLS, None, EV[0])
    out["Board 换回来"] = board.row_count() == 2 and board.tag_text() == "进行中"
    out["Board apply_theme"] = board.apply_theme() is board
    page = S.ScrimPage(view=SCRIMS)
    page.resize(1180, 820)
    page.show()
    app.processEvents()
    out["Page state 空串"] = page.state() == ""
    out["Page 两张卡片"] = page.chips_count() == 2
    out["Page 两行"] = page.row_count() == 2
    out["Page 榜标"] = page.board.tag_text() == "进行中"
    out["Page 下一场显"] = not page.next_box.isHidden()
    out["Page 下一场文案"] = page.next_when.text().startswith("明天 周一 23:00")
    out["Page 下一场名"] = page.next_name.text() == "AvB (+CvD)"
    out["Page banner 藏"] = page.banner.isHidden()
    out["Page 空藏"] = page.empty.isHidden()
    out["Page 署名"] = page.powered.url() == S.POWERED_URL
    out["Page apply_theme"] = page.apply_theme() is page
    out["Page objectName"] = page.objectName() == "evoScrimPage"
    page.set_view(dict(SCRIMS, off=1, events=[]))
    out["Page off"] = (page.state(), not page.empty.isVisible() or not page.empty.isHidden()) == \
                     ("off", True)
    out["Page off 空显"] = not page.empty.isHidden()
    out["Page off 卡片没"] = page.chips_count() == 0
    page.set_view(dict(SCRIMS, off=0, events=[]))
    out["Page none"] = page.state() == "none"
    page.set_view(dict(SCRIMS, fresh=0))
    out["Page info"] = (page.state(), not page.banner.isHidden()) == ("info", True)
    out["Page info 文案"] = page.banner.text.text() == S.banner_info("今天 23:05", "积分")
    page.set_view(dict(SCRIMS, fresh=1, stale_for="3 小时"))
    out["Page warn"] = (page.state(), page.banner.kind()) == ("warn", "warn")
    out["Page warn 键藏"] = page.banner.retry.isHidden()
    page.set_view(SCRIMS)
    out["Page 空 view"] = page.set_view({}) == ""  # 空 dict 沿用上一次那个 view
    asked = []
    page.asked_retry.connect(lambda: asked.append("retry"))
    page.empty.asked_retry.emit()
    out["Page asked_retry"] = asked == ["retry"]
    picked = []
    page.asked_pick.connect(lambda key: picked.append(key))
    page.chips[0].picked.emit("a")
    out["Page asked_pick"] = picked == ["a"]
    out["Page 画了"] = page.grab().width() == 1180
    return out


# ---------- ④ 每周总结 ----------
def wk_checks():
    out = {}
    chip = S.WkChip(one={"name": "世界尽头", "games": 5, "on": False, "url": "m2"}, kind="map")
    chip.resize(160, 30)
    chip.show()
    app.processEvents()
    out["WkChip 名"] = chip.text() == "世界尽头"
    out["WkChip 个数"] = chip.count_text() == "5"
    out["WkChip on"] = chip.on() is False
    chip.set_one({"name": "全部地图", "games": None, "on": True, "url": "m"})
    out["WkChip 换"] = (chip.text(), chip.count_text(), chip.on()) == ("全部地图", None, True)
    out["WkChip apply_theme"] = chip.apply_theme() is chip
    got = []
    chip.picked.connect(lambda url: got.append(url))
    chip.name.mousePressEvent(None)
    out["WkChip picked"] = got == ["m"]
    head = S.WkColHead(col={"label": "场均积分", "on": True, "aria": "descending", "arrow": "desc", "url": "s2"})
    head.show()
    app.processEvents()
    out["WkCol 文字"] = head.text() == "场均积分"
    out["WkCol on"] = head.on() is True
    out["WkCol aria"] = head.aria() == "descending"
    out["WkCol 箭头显"] = not head.arrow.isHidden()
    head.set_col({"label": "局数", "on": False, "arrow": None})
    out["WkCol 换"] = (head.text(), head.on(), head.arrow.isHidden()) == ("局数", False, True)
    out["WkCol apply_theme"] = head.apply_theme() is head
    line = S.WkRow(row=WK["rows"][0], cols=WK["cols"], key="teams")
    line.resize(700, 36)
    line.show()
    app.processEvents()
    out["WkRow 名次"] = line.rank.text() == "1"
    out["WkRow 两格"] = line.cells_count() == 2
    out["WkRow 值"] = (line.value(0), line.value(1)) == ("12", "98.6")
    out["WkRow 横条"] = line.bar_of(0) is None and line.bar_of(1) is not None
    out["WkRow 队徽显"] = not line.logo.isHidden()
    out["WkRow 英雄图标藏"] = line.icon.isHidden()
    out["WkRow 队名行藏"] = line.team.isHidden()
    line.set_row(WK["rows"][1], WK["cols"])
    out["WkRow set_row"] = (line.rank.text(), line.value(1)) == ("2", "92.1")
    out["WkRow apply_theme"] = line.apply_theme() is line
    out["WkRow 越界"] = line.value(9) == ""
    player = S.WkRow(row={"rank": 1, "name": "Alienwaredwight", "team": "Team Liquid",
                           "cells": [{"text": "1", "on": False}, {"text": "9.86", "on": True}]},
                     cols=WK["cols"], key="players")
    out["WkRow 选手那行队名显"] = not player.team.isHidden()
    legend_row = S.WkRow(row={"rank": 1, "name": "艾许", "cells": [{"text": "61.4%"}]},
                         cols=[{"label": "出场率", "key": "pick_rate"}], key="legends")
    out["WkRow 英雄图标显"] = not legend_row.icon.isHidden()
    out["WkRow 英雄那行队徽藏"] = legend_row.logo.isHidden()
    # `.wk-table .sc-team .legend-icon`（`style_esports.css:254`）是 **22 像素**；
    # 队伍榜那一档藏起来（`{% if board.key == 'legends' %}`）
    out["英雄榜那行头像是 22 见方的"] = (
        isinstance(legend_row.icon, S.LegendIcon) and legend_row.icon.width() == 22)
    out["英雄榜那行有图（「艾许」查得到）"] = not legend_row.icon.pixmap().isNull()
    unknown = S.WkRow(row={"rank": 1, "name": "没有这个传奇", "cells": [{"text": "1"}]},
                      cols=[{"label": "出场率", "key": "pick_rate"}], key="legends")
    out["查不到的英雄：空图、照样 22 见方（一列的名字才左对得齐）"] = (
        unknown.icon.pixmap().isNull() and unknown.icon.width() == 22)
    board = S.WkBoard(view=WK)
    board.resize(1000, 500)
    board.show()
    app.processEvents()
    out["WkBoard 标题"] = board.name.text() == "队伍榜"
    out["WkBoard 副标题"] = board.sub.text() == "12-01 – 12-07 · 全部地图 · 12 局"
    out["WkBoard 两行"] = board.row_count() == 2
    out["WkBoard 两个列头"] = board.head_count() == 2  # 只数能点的（排名/队伍那两个是 QLabel）
    out["WkBoard 两个死列头"] = len(board.plain_heads) == 2
    out["WkBoard 六个胶囊"] = len(board.chips) == 6
    out["WkBoard 标"] = board.tag.text() == "本周进行中"
    out["WkBoard 点显"] = not board.dot.isHidden()
    out["WkBoard 更新"] = board.count.text() == "更新于 12-01 23:50"
    out["WkBoard 那句藏"] = board.none.isHidden()
    #: 第 118 轮：`esports_weekly.html:121` 那个 `.sc-legend` 第一个 `<span>`（壳里以前只搬了后面两句）
    out["WkBoard 图例"] = board.legend.text() == "点列头换排序，再点一次反过来 · 全部地图至少打 3 局才上榜，" \
                                              "另有 2 支队伍不够 · 平均名次越小越好"
    out["WkBoard 图例第一句"] = board.legend.text().startswith(S.WK_LEGEND_HEAD) and \
        S.wk_legend_head() == S.wk_legend_head() == "点列头换排序，再点一次反过来"
    out["WkBoard apply_theme"] = board.apply_theme() is board
    page = S.WeeklyPage(view=WK)
    page.resize(1180, 820)
    page.show()
    app.processEvents()
    out["Weekly state warn"] = page.state() == "warn"
    out["Weekly 两周"] = page.week_count() == 2
    out["Weekly 两行"] = page.row_count() == 2
    out["Weekly banner 显"] = not page.banner.isHidden()
    out["Weekly banner 类型"] = page.banner.kind() == "warn"
    out["Weekly 空藏"] = page.empty.isHidden()
    out["Weekly apply_theme"] = page.apply_theme() is page
    out["Weekly objectName"] = page.objectName() == "evoWeeklyPage"
    page.set_view(dict(WK, fresh=1, stale_for=None))
    out["Weekly 切干净"] = (page.state(), page.banner.isHidden()) == ("", True)
    page.set_view(dict(WK, off=1, weeks=[]))
    out["Weekly off"] = (page.state(), not page.empty.isHidden()) == ("off", True)
    out["Weekly off 周没"] = page.week_count() == 0
    page.set_view(dict(WK, off=0, weeks=[]))
    out["Weekly none"] = page.state() == "none"
    page.set_view(WK)
    out["Weekly 空 view"] = page.set_view({}) == "warn"  # 空 dict 沿用上一次那个完整 view（stale_for 3 小时）
    out["Weekly 画了"] = page.grab().width() == 1180
    stack = S.sub_pages(page, SCRIMS, WK)
    out["sub_pages 五个"] = stack.count() == 5
    out["sub_pages 前两页"] = [stack.widget(i).objectName() for i in (0, 1, 2)] == \
                           ["evoEsNav", "evoEsNav", "evoEsNav"]
    out["sub_pages 后两页"] = [stack.widget(3).objectName(), stack.widget(4).objectName()] == \
                          ["evoScrimPage", "evoWeeklyPage"]
    asked = []
    page.asked_retry.connect(lambda: asked.append("retry"))
    page.empty.asked_retry.emit()
    out["Weekly asked_retry"] = asked == ["retry"]
    got = S.attach_scrims(page, SCRIMS, WK)
    out["attach 两页"] = got["scrims"] is not None and got["weekly"] is not None
    out["attach stack"] = page.sub_stack is not None and page.sub_stack.count() == 5
    out["attach 留引用"] = page._scrims is not None and page._weekly is not None
    return out


def double_checks():
    """`#evoPoweredBadge` 两套都挂（第 124 轮 `qt_qss.double_styles()` 那 13 处里的 1 处）。

    `qt_theme.py:1309` 那个名字也有规则，控件级那句永远赢。删掉之后半径跟着 QSS 的 999px
    （网页 `style_esports.css:215` 也是 999px，壳里原来写 20px）。
    ⚠ 规则要归 `qt_theme.py` 重算：那两个值是混出来的 ——
    `border: color-mix(in srgb, var(--pw-mint) 30%, var(--border))`、
    `background: color-mix(in srgb, var(--pw-mint) 6%, var(--card))`。
    """
    import qt_theme

    src = (REPO / "code" / "qt_scrims.py").read_text(encoding="utf-8")
    out = {}
    badge = S.Powered()  # 那个胶囊（`qt_scrims.Powered`，第 124 轮量出来的名字）
    out["徽章建得起来"] = badge.badge.objectName() == "evoPoweredBadge"
    out["不挂控件级表"] = badge.badge.styleSheet() == ""
    out["源码里那句删了"] = "#evoPoweredBadge {{ background:" not in src
    out["apply_theme 还认主题"] = badge.apply_theme() is badge
    #: 两个混色值还得算得出来（规则搬到 qt_theme 要用同两个数）
    mint = qt_theme.PW_MINT["dark"]
    out["color_mix 那个方向"] = qt_theme.color_mix(mint, "#FFFFFF", 6) != qt_theme.color_mix(mint, "#FFFFFF", 30)
    out["网页 `:215-216` 两句"] = all(bit in css_esports() for bit in (
        "color-mix(in srgb, var(--pw-mint) 30%, var(--border))",
        "color-mix(in srgb, var(--pw-mint) 6%, var(--card))"))
    out["网页那个半径 999px"] = "border-radius: 999px" in css_esports().split(".pw-badge ")[1][:260]
    return out


def css_esports():
    return (REPO / "panel" / "static" / "style_esports.css").read_text(encoding="utf-8")


def live_px_checks():
    """第 167 轮：直播圆点的像素验证——7×7 里整一颗 #e05c5c 实心圆。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    dot = S.LiveDot(size=7)
    dot.set_theme({"live": "#e05c5c"})
    pm = QPixmap(7, 7)
    pm.fill(Qt.GlobalColor.transparent)
    pp = QPainter(pm)
    dot.render(pp, QPoint(0, 0), dot.rect(), QWidget.RenderFlag(0))
    pp.end()
    img = pm.toImage()
    live = QColor("#e05c5c").rgb()
    out = {}
    core = sum(1 for y in range(7) for x in range(7) if img.pixelColor(x, y).rgb() == live)
    out["livedot 整圆 35 颗"] = core > 25
    out["livedot 四角透明圆心实"] = (img.pixelColor(0, 0).alpha() == 0 and img.pixelColor(3, 3).alpha() == 255)
    return out


groups = (("logic_checks", logic_checks), ("chip_checks", chip_checks), ("board_checks", board_checks),
          ("wk_checks", wk_checks), ("double_checks", double_checks), ("live_px_checks", live_px_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
