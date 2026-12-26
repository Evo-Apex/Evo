# -*- coding: utf-8 -*-
"""全体玩家那一套的测试（第 32 轮）。

单独跑：python tests/test_qt_everyone.py
五组：parts_checks / locked_checks 纯逻辑 + card_checks / page_checks / copy_checks 控件
（copy_checks 是第 114 轮那把尺子的 11 条：表头 `title=` 说明、三种空态、锁住那页页脚）。
`VIEW` 是手搭的那份（五个传奇 → 台上三个 + 台下两个、四个组合、四把武器、四格 tile、五个段位），
`global_stats.allowed()` 本机没开匿名统计 → False，锁住那页拿它测。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtevery"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import qt_everyone as E  # noqa: E402

app = QApplication.instance() or QApplication([])


def legend(i):
    return {"name": f"传奇{i}", "icon": None, "games": 100 - i, "pick": f"{12.0 - i}%", "pick_width": 100 - i * 8,
            "win": "48%", "top5": "22%", "place": "4.2", "kills": "1.5", "damage": "1,800",
            "you_games": 5, "you_place": "3.8", "you_vs": "better"}


VIEW = {"players": 1234, "matches": 5678, "updated": "12-18 23:00", "you_games": 20, "weapon_games": 340,
        "legends": [legend(i) for i in range(5)],
        "combos": [{"legends": ["恶灵", "寻血", "命脉"], "games": 40, "place": "3.9", "rate": "8%",
                    "rate_width": 60, "you_games": 3, "you_place": "3.5", "you_vs": "worse"} for _ in range(4)],
        "weapons": [{"name": f"R-{chr(65 + i)}", "share": "20%", "share_width": 100 - i * 20, "rate": "60%",
                     "you_games": 4, "you_share": "18%"} for i in range(4)],
        "tiles": [{"label": label, "value": value, "beat": beat, "players": 900} for label, value, beat in
                  [("场均名次", "4.2", 62), ("胜率", "48%", 55), ("场均击杀", "1.5", 70), ("场均伤害", "1,800", 58)]],
        "tiers": [{"name": name, "count": count, "share": "12%", "width": 60, "you": name == "钻石"} for name, count in
                  [("青铜", 100), ("白银", 200), ("黄金", 300), ("钻石", 400), ("大师", 100)]],
        "tier_players": 1100, "your_tier": "钻石", "season_from": "11/04", "season_missing": False}
NO_YOU = {**VIEW, "legends": [{**legend(0), "you_games": 0}], "you_games": 0}
BEAT_NONE = {**VIEW, "tiles": [{**tile, "beat": None} for tile in VIEW["tiles"]]}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if key else '❌'} {key}" if False else f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 小件 ----------
def parts_checks():
    out = {}
    out["versus 三个"] = (E.versus_mark("better"), E.versus_mark("worse"), E.versus_mark(None)) == ("▲", "▼", "")
    out["versus 读屏"] = E.versus_text("better") == "比全体好" and E.versus_text(None) == "和全体差不多"
    out["versus class"] = E.versus_class("worse") == "you-worse" and E.versus_class(None) == "you-same"
    out["you_value 默认"] = E.you_value(VIEW["legends"][0]) == "3.8"
    out["you_value 传进去"] = E.you_value(VIEW["legends"][0], "18%") == "18%"
    out["you_value 没用过"] = E.you_value(NO_YOU["legends"][0]) == "—"
    out["you_cell 有"] = E.you_cell(VIEW["legends"][0]) == {"text": "3.8", "vs": "better", "class": "you-better",
                                                            "games": 5, "title": E.LEGEND_YOU_TITLE}
    out["you_cell 空"] = E.you_cell(NO_YOU["legends"][0])["class"] == "you-better"  # 没用过也照样带上 vs（模板 20 行）
    out["you_games 没有键"] = E.you_games({}) == 0
    out["六个表头"] = len(E.head_keys()) == 7
    out["表头字"] = (E.head_text("pick"), E.head_text("combo_rate"), E.head_text("weapon_share")) == \
                   ("选用率", "选取率", "拿在手上")
    out["表头说明"] = "每队三个人都算" in E.head_tip("pick")
    out["表头不认"] = (E.head_text("zz"), E.head_tip("zz")) == ("", "")
    out["pick_cell 夹住"] = (E.pick_cell(150, "8%")["width"], E.pick_cell(-5, "8%")["width"]) == (100.0, 0.0)
    out["pick_cell 文字"] = E.pick_cell(60, "8%") == {"width": 60.0, "text": "8%"}
    out["pick_of"] = E.pick_of(VIEW["legends"][0]) == {"width": 100.0, "text": "12.0%"}
    pod = E.podium_items(VIEW["legends"], "legend")
    out["台上三个"] = len(pod) == 3
    out["读屏顺序 1 2 3"] = [one["index"] for one in pod] == [1, 2, 3]
    out["摆位 2 1 3"] = [one["slot"] for one in pod] == [2, 1, 3]
    out["台上名字"] = pod[0]["name"] == "传奇0"
    out["台上率"] = pod[0]["rate"] == "12.0%"
    out["台上的你"] = pod[0]["you_value"] == "3.8"
    combo_pod = E.podium_items(VIEW["combos"], "combo")
    out["组合台上名字空"] = combo_pod[0]["name"] == ""
    out["组合台上三个头像"] = combo_pod[0]["legends"] == ["恶灵", "寻血", "命脉"]
    out["组合台上率"] = combo_pod[0]["rate"] == "8%"
    out["台上没用过那个"] = E.podium_items(NO_YOU["legends"], "legend")[0]["you_value"] == "—"
    out["空 items"] = E.podium_items([], "legend") == []
    out["heights"] = E.podium_heights(pod, "legend") == [2, 1, 3]
    out["heights 两个"] = E.podium_heights(pod[:2], "legend") == [2, 1]
    rest = E.rest_rows(VIEW["legends"])
    out["台下两个"] = [one["rank"] for one in rest] == [4, 5]
    out["台下接着名字"] = rest[0]["name"] == "传奇3"
    out["台上不超三个"] = len(E.podium_items(VIEW["legends"][:2], "legend")) == 2
    out["weapon_games"] = E.weapon_games_text(VIEW) == "记下了武器的 340 局"
    out["weapon_games 0"] = E.weapon_games_text({**VIEW, "weapon_games": 0}) == ""
    out["show_rest"] = (E.show_rest(VIEW["legends"]), E.show_rest(VIEW["legends"][:3])) == (True, False)
    out["rest_rows 空"] = E.rest_rows([]) == []
    out["legend_rows 五"] = (len(E.legend_rows(VIEW)["all"]), len(E.legend_rows(VIEW)["rest"])) == (5, 2)
    out["legend_rows 台上"] = len(E.legend_rows(VIEW)["podium"]) == 3
    out["legend_rows 空"] = E.legend_rows({})["count"] == 0
    out["combo_rows 四"] = E.combo_rows(VIEW)["count"] == 4
    out["weapon_rows"] = (E.weapon_rows(VIEW)["count"], len(E.weapon_rows(VIEW)["rest"])) == (4, 3)  # 超三个截 peek
    out["you_tiles 四格"] = len(E.you_tiles(VIEW)) == 4
    out["you_tiles 第一格"] = E.you_tiles(VIEW)[0] == {"label": "场均名次", "value": "4.2", "beat": 62,
                                                      "players": 900, "text": "超过 62% 的玩家", "width": 62.0}
    out["you_tiles beat None"] = E.you_tiles(BEAT_NONE)[0]["text"] == "还没有可以比的数据"
    out["you_tiles 没对局"] = E.you_tiles({**BEAT_NONE, "you_games": 0})[0]["text"] == "这个范围里你还没有对局"
    out["you_tiles 空"] = E.you_tiles({}) == []
    out["tier_rows 五"] = len(E.tier_rows(VIEW)) == 5
    out["tier_rows 那个你"] = [one["you"] for one in E.tier_rows(VIEW)] == [False, False, False, True, False]
    out["tier_rows 文字"] = E.tier_rows(VIEW)[3]["text"] == "400 人 12%"
    out["has_tiers"] = (E.has_tiers(VIEW), E.has_tiers({})) == (True, False)
    out["head_line"] = E.head_line(VIEW) == "1,234 名玩家 · 5,678 局 · 更新于 12-18 23:00"
    out["head_line 空"] = E.head_line({}) == ""
    out["season 有"] = E.season_note(VIEW) == "11/04 起"
    out["season 没有"] = E.season_note({**VIEW, "season_from": None, "season_missing": True}) == "服务器还没按赛季算"
    out["season 有数"] = E.season_note({**VIEW, "season_missing": False}) == "11/04 起"
    out["card_titles 五"] = len(E.card_titles()) == 5
    out["card_order"] = E.card_keys() == ["legends", "combos", "weapons", "you", "tiers"]
    out["card_title"] = E.card_title("you") == "你在 Evo 玩家中"
    out["card_title 不认"] = E.card_title("zz") == ""
    out["card_empty"] = "武器" in E.card_empty("weapons")
    return out


# ---------- ② 锁住那页 ----------
def locked_checks():
    out = {}
    out["七条灰块"] = E.ghost_rows() == [92, 74, 61, 50, 43, 37, 30]
    out["四句"] = E.locked_texts()["title"] == E.LOCKED_TITLE
    got = E.locked_view("tok")
    out["locked_view 有"] = (got["locked"] is True, got["token"], len(got["ghosts"])) == (True, "tok", 7)
    out["locked_view 那三句"] = (got["text"], got["button"], got["foot"]) == (E.LOCKED_TEXT, E.LOCKED_BUTTON,
                                                                            E.LOCKED_FOOT)
    out["is_locked"] = (E.is_locked(got), E.is_locked(VIEW), E.is_locked(None)) == (True, False, False)
    out["标题那句"] = E.LOCKED_TITLE == "开启匿名统计后可以查看全体玩家的数据"
    out["正文那些词"] = all(word in E.LOCKED_TEXT for word in ("传奇", "组合", "排在哪里", "匿名统计"))
    out["页脚说设置页"] = "设置页" in E.LOCKED_FOOT
    out["本机没开"] = E.allowed() is False
    out["ranges"] = E.ranges().get("season") == "本赛季"
    out["ranges 三个"] = len(E.ranges()) == 3
    out["tiers 四个"] = len(E.tiers_filter()) == 4
    out["modes 有"] = isinstance(E.modes_list(), dict)
    out["cached 不炸"] = E.cached() is None or isinstance(E.cached(), dict)
    out["page 不炸"] = isinstance(E.page({}), dict)
    out["page 空的那份"] = E.page({})["legends"] == []
    out["table 三个"] = E.table_keys() == ["legends", "combos", "weapons"]
    out["legends 九列"] = len(E.table_columns("legends")) == 9
    out["combos 五列"] = [name for name, _ in E.table_columns("combos")] == ["组合", "局数", "场均名次", "选取率", "你"]
    out["weapons 四列"] = [name for name, _ in E.table_columns("weapons")] == ["武器", "拿过的局", "拿在手上", "你"]
    out["table_rows legends"] = E.table_rows("legends", VIEW)[0][0] == "传奇0"
    out["table_rows 那八格"] = E.table_rows("legends", VIEW)[0][1] == ["100", "48%", "22%", "4.2", "1.5", "1,800",
                                                                     "12.0%", "3.8"]
    out["table_rows combos"] = E.table_rows("combos", VIEW)[0][0] == "恶灵+寻血+命脉"
    out["table_rows weapons"] = E.table_rows("weapons", VIEW)[0] == ("R-A", ["60%", "20%", "18%"])
    out["table_rows 空"] = E.table_rows("legends", {}) == []
    got = E.table_of("legends", VIEW)
    out["table_of 有"] = (got["title"], got["empty"], len(got["rows"])) == (E.LEGENDS_CARD, False, 5)
    out["table_of 空"] = E.table_of("weapons", {})["empty"] is True
    out["table_of 空那句"] = E.table_of("combos", {})["empty_text"] == E.EMPTY_TEXTS["combos"]
    out["table_title 不认"] = E.table_title("zz") == ""
    return out


# ---------- ③ 卡片 ----------
def card_checks():
    out = {}
    card = E.RowsCard(None, "legends")
    card.resize(680, 300)
    card.show()
    app.processEvents()
    got = card.set_view(VIEW)
    out["五全"] = got["count"] == 5
    out["台上有"] = card.podium is not None
    out["台上三个"] = len(card.podium.items()) == 3
    # 颁奖台那三个头像（`_stats_everyone.html:52-56`：传奇那一档「头像 + 名字」，
    # 组合那一档**三个头像不写名字**）。`style_stats.css:98-102`：传奇 36（第一名 44）、
    # 组合 26（第一名 32）
    podium_icons = [icon for slot in card.podium.slots for icon in slot["icons"]]
    out["台上三个头像（传奇那一档一人一个）"] = len(podium_icons) == 3
    out["第一名 44、另外两个 36"] = [one.width() for one in podium_icons] == [44, 36, 36]
    # `VIEW` 里 `icon` 是 None（查不到图）—— 照样 44/36 见方（网页 `.legend-icon.blank` 占位）
    real = [dict(legend(0), icon="legends/wraith.svg")] + VIEW["legends"][1:]
    drawn = E.Podium(None, [dict(one, icon="legends/wraith.svg" if one is real[0] else one.get("icon"))
                            for one in real], "legend")
    drawn.resize(680, 200)
    drawn.show()
    app.processEvents()
    out["有 icon 那个画出图来了"] = not drawn.slots[0]["icons"][0].pixmap().isNull()
    out["icon 是 None 那两个：空图、尺寸不变"] = all(
        one.pixmap().isNull() for one in drawn.slots[1]["icons"] + drawn.slots[2]["icons"])
    combo = E.Podium(None, VIEW["combos"], "combo")
    combo.resize(680, 200)
    combo.show()
    app.processEvents()
    combo_icons = [icon for slot in combo.slots for icon in slot["icons"]]
    out[f"组合那一档一人三个（{len(combo_icons)} 个）"] = len(combo_icons) == 9
    out["第一名三个 32、另外两个 26"] = sorted({one.width() for one in combo_icons}) == [26, 32]
    out["组合那一档不写名字"] = combo.slots[0]["who"].isHidden()
    combo.set_theme("light")
    out["Podium.set_theme 不炸（原来 apply_theme 没人喊）"] = combo.slots[0]["icons"][0].width() == 32
    card.podium.set_theme("light")
    out["RowsCard.apply_theme 把主题递到台上（原来没人喊）"] = card.podium.slots[0]["icons"][0].width() == 44
    out["摆位"] = card.podium.heights() == [2, 1, 3]
    out["台下两行"] = len(getattr(card, "rows", [])) == 2
    out["更多可见"] = not card.more.isHidden()
    out["空那句没写"] = card.empty.isHidden()
    out["空行数 0"] = len(getattr(card, "rows", [])) == 2  # RowsCard.rows 是列表不是方法（第 35 条坑的孪生）
    card.set_view({**VIEW, "legends": VIEW["legends"][:3]})
    out["三个时更多藏"] = card.more.isHidden()
    out["三个时空行"] = len(getattr(card, "rows", [])) == 0
    card.set_view({**VIEW, "legends": []})
    out["空那句写了"] = not card.empty.isHidden()
    out["空那句是那句"] = card.empty.text() == E.EMPTY_TEXTS["legends"]
    card.set_view(VIEW)
    out["换回来台上有"] = card.podium is not None
    card2 = E.RowsCard(None, "weapons")
    card2.resize(680, 200)
    card2.show()
    app.processEvents()
    card2.set_view(VIEW)
    out["武器卡没台"] = card2.podium is None
    out["武器卡四行"] = len(getattr(card2, "rows", [])) == 3  # 超三个截 peek（第 35 条坑的孪生）
    out["武器卡更多也藏"] = card2.more.isHidden()
    you = E.YouCard(None)
    you.resize(680, 220)
    you.show()
    app.processEvents()
    tiles = you.set_view(VIEW)
    out["四格"] = len(tiles) == 4
    out["第一格名字"] = you.tiles[0]["label"].text() == "场均名次"
    out["第一格值"] = you.tiles[0]["value"].text() == "4.2"
    out["第一格文字"] = you.tiles[0]["text"].text() == "超过 62% 的玩家"
    out["第一格条"] = you.tiles[0]["bar"].bar_width() == 62.0
    you.set_view(BEAT_NONE)
    out["beat None 那句"] = you.tiles[0]["text"].text() == "还没有可以比的数据"
    out["beat None 条 0"] = you.tiles[0]["bar"].bar_width() == 0
    you.set_view({**BEAT_NONE, "you_games": 0})
    out["没对局那句"] = you.tiles[0]["text"].text() == "这个范围里你还没有对局"
    you.set_view({**VIEW, "tiles": VIEW["tiles"][:2]})
    out["两格时另两格藏"] = you.tiles[2]["widget"].isHidden()
    you.set_view(VIEW)
    out["换回来四格都显"] = not you.tiles[3]["widget"].isHidden()
    #: ⚠ 第 124 轮：`.beat-row` 那一族（`style_stats.css:131` `.stats-grid .beat-row` 是 2 列、
    #: `style_motion.css:91` ≤820 那一档也是 2 列 → **壳里 2×2 就是窄屏常态，不用换档**，
    #: 缺的是 `minmax(0, 1fr)` 那一档：两列 min 0 + 各吃一半）
    beat = you.add_holder
    out[":131 两列"] = beat.columnCount() == 2
    out[":131 两行（2×2）"] = beat.rowCount() == 2
    out[":139 两列 min 0"] = all(beat.columnMinimumWidth(col) == 0 for col in range(2))
    out[":131 两列各吃一半"] = all(beat.columnStretch(col) == 1 for col in range(2))
    out[":140 四格都挂 evoBeatTile"] = all(
        slot["widget"].objectName() == "evoBeatTile" for slot in you.tiles)
    out[":140 内边距 16 / 18"] = all(
        slot["widget"].layout().getContentsMargins() == (18, 16, 18, 16) for slot in you.tiles)
    you.resize(420, 220)
    app.processEvents()
    out[":91 窄了压得下去（两列各 ≤ 卡一半）"] = (
        you.tiles[0]["widget"].width() <= you.width() // 2
        and you.tiles[1]["widget"].width() <= you.width() // 2)
    tiers = E.TiersCard(None)
    tiers.resize(680, 260)
    tiers.show()
    app.processEvents()
    rows = tiers.set_view(VIEW)
    out["五行"] = len(rows) == 5
    out["第一行名字"] = tiers.rows[0]["name"].text() == "青铜"
    out["那个你带字"] = tiers.rows[3]["name"].text() == "钻石 你"
    out["那行条 60"] = tiers.rows[3]["bar"].bar_width() == 60.0
    out["那行文字"] = tiers.rows[0]["count"].text() == "100 人 12%"
    tiers.set_view({})
    out["空 → 卡藏"] = tiers.isHidden()
    tiers.set_view(VIEW)
    out["换回来五行"] = len(tiers.rows) == 5
    out["卡标题"] = card.title.text() == "传奇热度"
    out["key"] = card.key() == "legends" and you.key() == "you"
    out["is_table"] = (card.is_table(), E.TableCard(None, "combos").is_table()) == (False, True)
    out["set_table"] = card.set_table(True) is True
    out["apply_theme 不炸"] = all(one.apply_theme() is one for one in (card, card2, you, tiers))
    asked = []
    card.asked.connect(lambda key: asked.append(key))
    card.open_table()
    out["发了 asked"] = asked == ["legends"]
    return out


# ---------- ④ 那一页 ----------
def page_checks():
    out = {}
    page = E.EveryonePage(data=VIEW)
    page.resize(780, 700)
    page.show()
    app.processEvents()
    out["满的不锁"] = page.locked_shown() is False
    out["索引 1"] = page.pages.currentIndex() == 1
    out["模式 cards"] = page.mode() == "cards"
    out["页头那句"] = page.head.text() == E.head_line(VIEW)
    out["返回键藏"] = page.back.isHidden()
    out["五张卡"] = len(page.cards) == 5
    out["三张表"] = len(page.tables) == 3
    out["传奇卡台上"] = page.card("legends").podium is not None
    page.card("legends").open_table()
    out["show_table → table"] = page.mode() == "table"
    out["索引 2"] = page.pages.currentIndex() == 2
    out["那张表可见"] = not page.table("legends").isHidden()
    out["另两张藏"] = (page.table("combos").isHidden(), page.table("weapons").isHidden()) == (True, True)
    out["表五行"] = page.table("legends").rows() == 5
    out["表标题"] = page.table("legends").title.text() == "传奇热度"
    out["九列"] = page.table("legends").table.columnCount() == 9
    out["第一格名字"] = page.table("legends").table.item(0, 0).text() == "传奇0"
    out["返回键显"] = not page.back.isHidden()
    page.show_cards()
    out["show_cards → cards"] = page.mode() == "cards"
    out["回索引 1"] = page.pages.currentIndex() == 1
    out["返回键又藏"] = page.back.isHidden()
    page.table("combos").set_view(VIEW)
    out["组合表五列"] = page.table("combos").table.columnCount() == 5
    out["组合表四行"] = page.table("combos").rows() == 4
    out["组合表第一格"] = page.table("combos").table.item(0, 0).text() == "恶灵+寻血+命脉"
    page.table("weapons").set_view(VIEW)
    out["武器表四列"] = page.table("weapons").table.columnCount() == 4
    out["武器表四行"] = page.table("weapons").rows() == 4
    page.set_filters({"range": "all", "mode": "", "tier": "diamond"})
    out["filters 给了"] = page.filters()["tier"] == "diamond"
    out["data 给了"] = page.data() is VIEW
    empty = E.EveryonePage(data={})
    empty.resize(780, 520)
    empty.show()
    app.processEvents()
    out["空的 → 锁住"] = empty.locked_shown() is True
    out["空的 → 索引 0"] = empty.pages.currentIndex() == 0
    out["七条灰块"] = len(empty.locked.ghosts) == 7
    out["灰块那些宽"] = empty.locked.ghost_widths() == list(E.GHOST_ROWS)  # GHOST_ROWS 是 tuple
    asked = []
    empty.locked.asked.connect(lambda token: asked.append(token))
    out["开启按钮那句"] = empty.locked.button.text() == E.LOCKED_BUTTON
    empty.locked.turn_on()
    out["发了 asked"] = asked == [""]
    out["四句都在"] = (empty.locked.lock_title.text(), empty.locked.foot.text()) == (E.LOCKED_TITLE, E.LOCKED_FOOT)
    out["token 存了"] = empty.locked.token() == ""
    out["apply_theme 不炸"] = (page.apply_theme() is page, empty.apply_theme() is empty) == (True, True)
    out["attach 塞得进"] = E.attach_page(page, VIEW) is not None
    out["_everyone 存了"] = page._everyone is not None
    out["attach 非 QWidget 不炸"] = E.attach_page(None) is not None
    out["everyone_page 给一份"] = E.everyone_page(VIEW) is not None
    out["everyone_data 透传"] = E.everyone_data(VIEW) is VIEW
    #: ⚠ 第 122 轮：`stats_all.html:32` 那颗刷新是**两个属性** ——
    #: `aria-label="刷新全体玩家的数据"` + `title="刷新"`（`_page_refresh.html:4` 同一个模子）。
    #: 壳里 `qt_everyone.py` 原来只挂了 title，而且挂的还是 JS 注释里那句「下载一次汇总」（`:120`）
    refresh = [one for one in page.findChildren(QWidget) if one.objectName() == "evoRefresh"]
    out[f"刷新那颗两个属性都对（找到 {len(refresh)} 颗）"] = (
        len(refresh) >= 1 and all(one.toolTip() == "刷新" and
                                  one.accessibleName() == "刷新全体玩家的数据" for one in refresh))
    return out


# ---------- ⑤ 表头说明与空态（尺子那 11 条） ----------
def copy_checks():
    out = {}
    # 四个 `title=`（`_stats_everyone.html:28,29,31,33`）：原值一个字没变（拆字面量不改句子），
    # 加上两张完整表那两列（`_tables:19,96`）
    out["选用率说明 :28"] = E.PICK_TITLE == "所有出场的传奇里（每队三个人都算），这个传奇占多少"
    out["传奇你说明 :29"] = E.LEGEND_YOU_TITLE == "你用这个传奇的场均名次和局数（同样的范围、模式、段位）"
    out["组合你说明 :31"] = E.COMBO_YOU_TITLE == "你们队用这个组合的场均名次和局数（同样的范围、模式、段位）"
    out["武器你说明 :33"] = (E.WEAPON_YOU_TITLE ==
                             "你拿这把武器的时间占你拿武器的时间多少，和拿过它的局数（同样的范围、模式、段位）")
    out["出场列说明 :19"] = E.APPEAR_TITLE == "这个传奇出场了几次（每队三个人都算）"
    out["拿过的局列说明 :96"] = E.OBTAINED_TITLE == "多少比例的对局里拿过这把武器"
    # 说明真挂上表头项（`TableCard.set_view`）：legends 九列 = 传奇/出场/胜率/前五率/场均名次/
    # 场均击杀/场均伤害/选用率/你，combos 五列、weapons 四列（`TABLE_COLUMNS`）
    for key, col, tip in (("legends", 1, E.APPEAR_TITLE), ("legends", 7, E.PICK_TITLE),
                          ("legends", 8, E.LEGEND_YOU_TITLE), ("combos", 3, E.COMBO_RATE_TITLE),
                          ("combos", 4, E.COMBO_YOU_TITLE), ("weapons", 1, E.OBTAINED_TITLE),
                          ("weapons", 2, E.WEAPON_SHARE_TITLE), ("weapons", 3, E.WEAPON_YOU_TITLE)):
        card = E.TableCard(None, key)
        card.set_view(VIEW)
        item = card.table.horizontalHeaderItem(col)
        out[f"表头说明挂上 {key} 第{col}列"] = item is not None and item.toolTip() == tip
    plain = E.TableCard(None, "legends")
    plain.set_view(VIEW)
    out["没说明的列空着"] = plain.table.horizontalHeaderItem(0).toolTip() == ""
    # 三种空态（`_cards:39,70` / `_tables:47,81` / 武器两边 `_cards:97` `_tables:113`）
    out["空态·传奇那句"] = E.EMPTY_TEXTS["legends"] == "这个范围里还没有数据"
    out["空态·组合那句"] = E.EMPTY_TEXTS["combos"] == "这个范围里还没有认出全队传奇的对局"
    out["空态·武器那句"] = E.EMPTY_TEXTS["weapons"] == "这个范围里还没有记下武器的对局"
    out["空态·表里同一句"] = (E.table_of("legends", {})["empty_text"],
                              E.table_of("combos", {})["empty_text"]) == (E.EMPTY_TEXTS["legends"],
                                                                          E.EMPTY_TEXTS["combos"])
    empty_card = E.RowsCard(None, "combos")
    empty_card.set_view({})
    out["空态·卡上真写了"] = (empty_card.empty.text(), empty_card.empty.isHidden()) == \
                             ("这个范围里还没有认出全队传奇的对局", False)
    # 锁住那页页脚（`_locked:25`）：整句没变 + 尺子那段单独在
    out["页脚那句"] = E.LOCKED_FOOT == "以后随时可以在设置页关闭" and "以后随时可以在" in E.LOCKED_FOOT
    # 卡片那侧的对位（peek 表头没有表头行，说明挂到控件上）：台上「你」那行 + 行里那个值
    pod = E.Podium(None, VIEW["legends"], "legend")
    out["台上你说明"] = pod.slots[0]["you"].toolTip() == E.LEGEND_YOU_TITLE
    out["台上你读屏名"] = pod.slots[0]["you"].accessibleName() == E.LEGEND_YOU_TITLE
    combo_pod = E.Podium(None, VIEW["combos"], "combo")
    out["台上组合你说明"] = combo_pod.slots[0]["you"].toolTip() == E.COMBO_YOU_TITLE
    rowcard = E.RowsCard(None, "legends")
    rowcard.set_view(VIEW)
    out["行值说明"] = rowcard.rows[0]["value"].toolTip() == E.PICK_TITLE
    out["行值读屏名"] = rowcard.rows[0]["value"].accessibleName() == E.PICK_TITLE
    return out


def px_checks():
    """第 170 轮：Bar 条形图的像素验证——顺带钉住那个 setBrush 缺失的修复。

    ⚠ 修复前 `track` 算好没 setBrush，QPainter 默认画刷是空的：width 0 时整根 Bar
    全透明（探针量到 1000 px 全 0）。修好后轨道回读 FF3A424D（muted alpha 70 那族）。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def n(img, rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    green = QColor("#4FA361").rgb()
    track_rgb = QColor(0x3A, 0x42, 0x4D).rgb()
    out = {}
    bar = E.Bar(width=60.0, height=5, color="#4fa361")
    bar.setFixedSize(200, 5)
    bi = img_of(bar)
    out["条 60% 绿 500+"] = n(bi, green) > 500
    out["条 60% 露轨道 300+"] = n(bi, track_rgb) > 300
    bar0 = E.Bar(width=0.0, height=5, color="#4fa361")
    bar0.setFixedSize(200, 5)
    b0 = img_of(bar0)
    out["条 0% 轨道整条可见"] = n(b0, track_rgb) > 900
    out["条 0% 没有绿"] = n(b0, green) == 0
    return out


def main():
    groups = (("parts_checks", parts_checks), ("locked_checks", locked_checks),
              ("card_checks", card_checks), ("page_checks", page_checks), ("copy_checks", copy_checks),
              ("px_checks", px_checks))
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    # 铁律 4：run_all.run_one() 是 `0 if ok else 1`，返回整数 0 会被当成 False
    sys.exit(0 if good == total else 1)


main()
