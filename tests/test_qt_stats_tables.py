# -*- coding: utf-8 -*-
"""数据页那三张表的测试（第 37 轮）。

单独跑：python tests/test_qt_stats_tables.py
四组：logic_checks 纯逻辑 + legend_checks / combo_checks / mate_checks 三张卡的控件。
`LEG` 两个传奇（一个 RP 好一个 RP 差）、`COMB` 两个组合、`MATE` 两个队友（老王的走势够 5 局、小李的不够）。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtstatstables"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_stats_tables as T  # noqa: E402

app = QApplication.instance() or QApplication([])

BUCK = [("p1", "冠军", "冠军"), ("p2", "第 2–3", "第 2–3 名"), ("p3", "第 4–10", "第 4–10 名")]
LEG = [{"name": "恶犬", "icon": "bh", "games": 40, "spread": "冠军 10 局", "segments": [("p1", 25.0), ("p2", 40.0)],
        "win_rate": "25%", "top5": "65%", "avg_place": "2.4", "avg_kills": "3.1", "avg_damage": "980",
        "avg_rp": "+42", "rp_class": "good"},
       {"name": "寻路客", "icon": "pf", "games": 22, "spread": "第 2–3 8 局", "segments": [("p2", 36.0)],
        "win_rate": "18%", "top5": "50%", "avg_place": "3.1", "avg_kills": "2.4", "avg_damage": "860",
        "avg_rp": "-8", "rp_class": "bad"}]
EVERY = {"games": 62, "win_rate": "22%", "top5": "58%", "avg_place": "2.7", "avg_kills": "2.9",
         "avg_damage": "940", "avg_rp": "+30", "rp_class": "good"}
COMB = [{"legends": [{"name": "恶犬", "icon": "bh"}, {"name": "寻路客", "icon": "pf"}],
         "games": 12, "pick_rate": "20%", "avg_place": "2.2"},
        {"legends": [{"name": "甲", "icon": "a"}, {"name": "乙", "icon": "b"}],
         "games": 6, "pick_rate": "10%", "avg_place": "3.0"}]
COMBA = {"games": 60, "avg_place": "2.7"}
MATE = [{"name": "老王", "games": 30, "avg_place": "2.5", "rp_steps": [{"total": index * 12} for index in range(8)]},
        {"name": "小李", "games": 9, "avg_place": "3.4", "rp_steps": [{"total": -index * 8} for index in range(3)]}]
#: ⚠ 第 123 轮：`_stats_mates.html:64-65` 名字那一格里是**两行**，`last` 只有第一行有
MATE[0]["last"] = "2026-12-20"


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def tablescroll_checks():
    """第 129 轮：`TableScroll.set_inner_min_height()` 两层都要挂。"""
    from PySide6.QtWidgets import QTableWidget  # noqa: PLC0415

    out = {}
    scroll = T.TableScroll(None, inner=QTableWidget(3, 2))
    scroll.set_inner_min_height(725)
    out[":129 滚动区吃下限"] = scroll.minimumHeight() == 725
    out[":129 视口也吃下限"] = scroll.viewport().minimumHeight() == 725
    out[":129 视口那个名字"] = scroll.viewport().objectName() == "evoTableScrollViewport"
    out[":129 视口 policy 还是 Ignored"] = (
        scroll.viewport().sizePolicy().verticalPolicy() == T.QSizePolicy.Policy.Ignored)
    scroll.set_inner_min_height(0)
    out[":129 摘得回去"] = (scroll.minimumHeight(), scroll.viewport().minimumHeight()) == (0, 0)
    return out


def logic_checks():
    out = {}
    out["legends_title 带范围"] = T.legends_title("全部") == "传奇表现 · 全部"
    out["legends_title 空"] = T.legends_title("") == "传奇表现"
    out["combos_title"] = T.combos_title("全部") == "传奇组合 · 全部"
    out["mates_title"] = T.mates_title("") == "常一起玩的队友"
    out["card_heading 三个"] = [T.card_heading(kind) for kind in ("legends", "combos", "mates")] == \
                          ["h-legends", "h-combos", "h-mates"]
    out["card_heading 空"] = T.card_heading("zz") == ""
    out["peek_rows 截"] = len(T.peek_rows(LEG, 1)) == 1
    out["peek_rows None"] = len(T.peek_rows(LEG, None)) == 2
    out["peek_rows 空"] = T.peek_rows(None, 8) == []
    out["peek_foot_text"] = T.peek_foot_text(12, "个传奇") == "看全部 12 个传奇"
    out["peek_foot 0"] = T.peek_foot_text(0, "个") == ""
    out["needs_foot 截了"] = T.needs_foot(LEG, 1) is True
    out["needs_foot 没截"] = T.needs_foot(LEG, 8) is False
    out["needs_foot None"] = T.needs_foot(LEG, None) is False
    got = T.legend_row(LEG[0])
    out["legend_row 那些"] = (got["name"], got["games"], got["rp_class"]) == ("恶犬", 40, "good")
    out["legend_row 空"] = T.legend_row({})["name"] == "" and T.legend_row({})["win_rate"] == "—"
    out["legend_cells"] = [one["name"] for one in T.legend_cells(LEG)] == ["恶犬", "寻路客"]
    out["legend_cells 空"] = T.legend_cells(None) == []
    got = T.legend_peek_cells(LEG, 8)
    out["legend_peek 四列"] = sorted(got[0]) == ["avg_place", "games", "icon", "name", "segments", "spread"]
    out["legend_ref"] = (T.legend_ref_cells(EVERY)["label"], T.legend_ref_cells(EVERY)["sub"]) == ("所有对局", "参照")
    out["legend_ref RP"] = T.legend_ref_cells(EVERY)["avg_rp"] == "+30"
    out["legend_key"] = [one["label"] for one in T.legend_key(BUCK)] == ["冠军", "第 2–3", "第 4–10"]
    out["legend_key 空"] = T.legend_key(None) == []
    # `RowBar` 那个图例：**别 `for css, name in legend_key(...)` 拆 dict**（拆出来是键，
    # 四个小方块全写着「label」，第 84 轮截图看出来的）。这里建出来数一遍字
    bar = T.RowBar(buckets=BUCK, label=T.legend_key_label())
    chips = [one["text"].text() for one in bar.items]
    out["RowBar 图例字"] = chips == ["冠军", "第 2–3", "第 4–10"]
    out["RowBar 点色"] = [one["css"] for one in bar.items] == [one[0] for one in BUCK]
    bar.set_key(BUCK, "名次分布：", "")
    out["set_key 也不拆"] = [one["text"].text() for one in bar.items] == ["冠军", "第 2–3", "第 4–10"]
    out["RowBar 前缀"] = bar.label.text() == "名次分布："
    out["legend_key_label"] = T.legend_key_label() == "名次分布："
    out["no_legend_text"] = T.no_legend_text(7) == "另有 7 局没认出传奇，没有算进来"
    out["has_no_legend"] = (T.has_no_legend(7), T.has_no_legend(0)) == (True, False)
    got = T.legend_card(LEG, 1, BUCK, "全部")
    out["legend_card foot"] = got["foot"] == "看全部 2 个传奇"
    out["legend_card 标题"] = got["title"] == "传奇表现 · 全部"
    out["legend_card 有行"] = len(got["rows"]) == 2
    out["legend_card 没截"] = T.legend_card(LEG, 8, BUCK)["foot"] == ""
    got = T.legend_table_card(LEG, EVERY, BUCK, 7, "全部")
    out["legend_table 九列"] = len(got["columns"]) == 9
    out["legend_table 参照"] = got["ref"]["label"] == "所有对局"
    out["legend_table no_legend"] = got["no_legend"] == "另有 7 局没认出传奇，没有算进来"
    out["legend_table 没参照"] = T.legend_table_card(LEG, None, BUCK, 0)["ref"] is None
    out["legend_table 空"] = T.legend_table_card([], None, BUCK, 0)["empty"] == T.LEGENDS_EMPTY
    got = T.combo_row(COMB[0])
    out["combo_row 那些"] = (got["names"], got["icons"], got["pick_rate"]) == (["恶犬", "寻路客"], ["bh", "pf"], "20%")
    out["combo_row 空"] = T.combo_row({})["games"] == 0
    out["combo_cells"] = [one["games"] for one in T.combo_cells(COMB)] == [12, 6]
    out["combo_ref"] = T.combo_ref_cells(COMBA)["pick_rate"] == "100%"
    out["combo_ref 名"] = T.combo_ref_cells(COMBA)["label"] == "所有组合"
    out["combo_rate_tip"] = "÷" in T.combo_rate_tip()
    out["combo_empty 有 known"] = T.combo_empty(COMBA, 2) == "这个范围里还没有出现过 2 局以上的组合"
    out["combo_empty 无 known"] = T.combo_empty([], 2) == T.COMBOS_EMPTY_NONE
    got = T.combo_card(COMB, 1, COMBA, 2, "全部")
    out["combo_card foot"] = got["foot"] == "看全部 2 个组合"
    out["combo_card 有行"] = got["rows_count"] == 2
    got = T.combo_table_card(COMB, COMBA, 2, "")
    out["combo_table 四列"] = got["columns"] == ["组合", "局数", "选取率", "场均名次"]
    out["combo_table 参照"] = got["ref"]["games"] == 60
    out["combo_table tip"] = got["rate_tip"] == T.COMBOS_RATE_TIP
    got = T.mate_row(MATE[0])
    out["mate_row 那些"] = (got["name"], got["games"], got["avg_place"]) == ("老王", 30, "2.5")
    out["mate_row 走势"] = len(got["rp_steps"]) == 8
    out["mate_row 空"] = T.mate_row({})["name"] == "（没读到名字）"
    out["mate_cells"] = [one["name"] for one in T.mate_cells(MATE)] == ["老王", "小李"]
    out["mate_games_text"] = T.mate_games_text(MATE[0]) == "30 局"
    out["mate_games_text 空"] = T.mate_games_text({}) == "0 局"
    out["mate_ref_text"] = T.mate_ref_text({"avg_place": "2.7"}) == "所有对局：场均名次 2.7"
    out["mate_ref_text 空"] = T.mate_ref_text({}) == "所有对局：场均名次 —"
    out["mate_has_curve"] = (T.mate_has_curve(MATE[0]), T.mate_has_curve(MATE[1])) == (True, False)
    out["mate_curve_lines"] = len(T.mate_curve_lines(MATE)) == 1
    out["mate_curve_lines 上限 5"] = len(T.mate_curve_lines([MATE[0]] * 9)) == 5
    out["mates_empty_text"] = T.mates_empty_text(2) == "一起打满 2 局的队友还没有"
    got = T.mates_card(MATE, 8, {"avg_place": "2.7"}, 2, 5, "全部")
    out["mates_card 四列"] = got["columns"] == ["队友", "一起打", "场均名次", "RP 走势"]
    out["mates_card ref"] = got["ref"] == "所有对局：场均名次 2.7"
    out["mates_card 走势"] = len(got["curves"]) == 1
    out["mates_table_card"] = T.mates_table_card(MATE, {"avg_place": "2.7"}, 2, 5)["min_curve"] == 5
    out["MATES_NAME_GAMES"] = T.MATES_NAME_GAMES == 5
    out["REF 那三个"] = (T.REF_LABEL, T.REF_SUB, T.REF_ALL_COMBOS) == ("所有对局", "参照", "所有组合")
    out["真取不炸"] = isinstance(T.legend_table_live([]), tuple) and T.combo_table_live([], []) == ([], [])
    out["真取 队友"] = T.teammate_table_live([], []) == []
    out["buckets 五档"] = len(T.place_buckets_live()) >= 3
    return out


# ---------- ② 传奇那张卡 ----------
def legend_checks():
    out = {}
    card = T.LegendCard(legends=LEG, everyone=EVERY, buckets=BUCK, no_legend=7, peek=8)
    card.resize(780, 340)
    card.show()
    app.processEvents()
    out["卡行两条"] = len(card.peek_rows) == 2
    out["表行两条"] = len(card.full_rows) == 2
    out["参照行在"] = card.ref_row is not None
    out["图例三个"] = card.key.count() == 3
    out["push 那句"] = card.key.push_text() == "另有 7 局没认出传奇，没有算进来"
    out["空那句藏"] = card.empty.isHidden()
    out["标题"] = card.head.text() == "传奇表现"
    out["模式 卡"] = card.mode() == 0
    card.set_mode("table")
    out["切 table"] = card.mode() == 1
    out["heading_id"] = card.head.heading_id == "h-legends"
    out["RP 样式三个"] = (card._rp_style("good"), card._rp_style("bad"), card._rp_style("zz")) == \
                    ("color: #7fb069;", "color: #d08a80;", "color: #8a9099;")
    out["rp 挂上了"] = card.full_rows[0]["cells"]["rp"]._rp_class == "good"
    out["rp 第二个"] = card.full_rows[1]["cells"]["rp"]._rp_class == "bad"
    out["表头九列"] = card.full_head.names() == list(T.LEGENDS_COLUMNS)
    out["卡表头四列"] = card.peek_head.names() == list(T.LEGENDS_PEEK_COLUMNS)
    card.grab()
    out["画了"] = card.grab().width() == 780
    out["foot 那句"] = card.foot.text() == ""  # peek=8 两行不截，本来就没有那句
    card.set_data([], everyone=EVERY, buckets=BUCK, no_legend=0, peek=8)
    out["空 → 空那句显"] = not card.empty.isHidden()
    out["空 → 图例那句清"] = card.key.push_text() == ""
    out["空 → 参照行还在"] = card.ref_row is not None
    out["空 → foot 清"] = card.foot.text() == ""
    card.set_data(LEG, EVERY, BUCK, 7, 1)
    out["截一行 → foot"] = card.foot.text() == "看全部 2 个传奇"
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["objectName"] = card.objectName() == "evoLegendsCard"
    bar = T.RowBar(None, BUCK, "名次分布：", "另有 7 局")  # 第一个位置参数是 parent
    bar.resize(400, 26)
    bar.show()
    app.processEvents()
    out["RowBar 三个"] = bar.count() == 3
    out["RowBar push"] = bar.push_text() == "另有 7 局"
    out["RowBar label 显"] = not bar.label.isHidden()
    out["dot 颜色"] = (bar.dot_color("p1"), bar.dot_color("p3"), bar.dot_color("zz")) == \
                     (QColor("#c8a05a"), QColor("#7b8492"), QColor("#5a6270"))
    bar.set_key([("p1", "冠军", "冠军"), ("p2", "第 2–3", "第 2–3 名")], None, "")
    out["换两个"] = bar.count() == 2 and bar.push_text() == ""
    bar.grab()
    out["画了"] = bar.grab().width() > 0
    out["apply_theme 不炸"] = bar.apply_theme() is bar
    head = T.HeadRow(None, ("传奇", "局数"), (False, True))
    head.resize(200, 24)
    head.show()
    app.processEvents()
    out["HeadRow 两个"] = head.names() == ["传奇", "局数"]
    head.cells[1].set_text("场数")
    out["换字"] = head.names() == ["传奇", "场数"]
    head.grab()
    out["画了"] = head.grab().width() > 0
    out["apply_theme 不炸"] = head.apply_theme() is head
    out["HeadCell 对齐"] = head.cells[1].text.alignment() & int(T.Qt.AlignmentFlag.AlignRight) != 0
    out["HeadCell 左对齐"] = head.cells[0].text.alignment() & int(T.Qt.AlignmentFlag.AlignRight) == 0
    return out


# ---------- ③ 组合那张卡 ----------
def combo_checks():
    out = {}
    card = T.ComboCard(combos=COMB, combo_all=COMBA, min_games=2, peek=8)
    card.resize(560, 300)
    card.show()
    app.processEvents()
    out["卡行两条"] = card.count() == 2
    out["全表两条"] = len(card.full_rows) == 2
    out["参照行在"] = card.ref_row is not None
    out["标题"] = card.head.text() == "传奇组合"
    out["heading_id"] = card.head.heading_id == "h-combos"
    out["模式 卡"] = card.mode() == 0
    card.set_mode("table")
    out["切 table"] = card.mode() == 1
    out["rate_tip"] = card.rate_tip() == T.COMBOS_RATE_TIP
    out["卡表头三列"] = card.peek_head.names() == ["组合", "一起打", "场均名次"]
    out["全表头四列"] = card.full_head.names() == list(T.COMBOS_COLUMNS)
    out["头像"] = card.rows[0]["cells"].icons() == ["bh", "pf"]
    out["tip"] = card.rows[0]["cells"].tip() == "恶犬、寻路客"
    out["空那句藏"] = card.empty.isHidden()
    card.grab()
    out["画了"] = card.grab().width() == 560
    out["foot"] = card.foot.text() == ""  # peek=8 不截
    card.set_data(COMB, COMBA, 2, 8)
    out["换一次不炸"] = card.count() == 2 and len(card.full_rows) == 2
    card.set_data([], COMBA, 2, 8)
    out["空 + known"] = card.empty.text() == "这个范围里还没有出现过 2 局以上的组合"
    out["空 → 显"] = not card.empty.isHidden()
    card.set_data([], [], 2, 8)
    out["空 无 known"] = card.empty.text() == T.COMBOS_EMPTY_NONE
    card.set_data(COMB, COMBA, 2, 8)
    out["换回来"] = card.count() == 2 and card.empty.isHidden()
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["objectName"] = card.objectName() == "evoCombosCard"
    return out


# ---------- ④ 队友那张卡 ----------
def mate_checks():
    out = {}
    card = T.MateCard(mates=MATE, everyone={"avg_place": "2.7"}, min_games=2, min_curve=5, peek=8)
    card.resize(560, 300)
    card.show()
    app.processEvents()
    out["两行"] = card.count() == 2
    out["标题"] = card.head.text() == "常一起玩的队友"
    out["heading_id"] = card.head.heading_id == "h-mates"
    out["ref 那句"] = card.ref_text() == "所有对局：场均名次 2.7"
    out["ref 显"] = not card.ref.isHidden()
    out["走势够一个"] = card.curve_count() == 1
    out["表头四列"] = card.columns.names() == list(T.MATES_COLUMNS)
    out["空那句藏"] = card.empty.isHidden()
    out["foot"] = card.foot.text() == ""
    card.grab()
    out["画了"] = card.grab().width() == 560
    row = card.rows[0]
    out["第一行名字"] = row.label() == "老王"
    out["第一行局数"] = row.games_text() == "30 局"
    out["第一行走势点"] = row.spark.count() == 8
    out["第一行有曲线"] = row.spark.has_curve() is True
    out["第二行没曲线"] = card.rows[1].spark.has_curve() is False
    out["totals"] = row.spark.totals()[:3] == [0, 12, 24]
    row.set_row(MATE[1])
    out["换一行"] = row.label() == "小李" and row.games_text() == "9 局"
    out["换 → 走势 3 点"] = row.spark.count() == 3
    #: ---------- 第 123 轮：`:65` 那一行 `.stats-sub`「上次一起：…」----------
    #: ⚠ 拿一个**新行**量 —— 放在上面那段里会被 `set_row(MATE[1])` 那一路换掉，
    #: 后面「第一行局数 / 走势点 / 有曲线 / totals」四条一起红
    solo = T.MateRow(parent=None, one=MATE[0])
    out["③ 常量 = :65 原句"] = T.MATES_SUB == "上次一起："
    out["③ 第一行画了那一句"] = solo.sub_text() == "上次一起：2026-12-20"
    out["③ 那一格是两行的竖排"] = solo.cells()["name"] is solo.cell
    out["③ 竖排里两个"] = solo.cell.layout().count() == 2
    out["③ sub 有 objectName"] = solo.sub.objectName() == "evoMateSub"
    out["③ 竖排有 objectName"] = solo.cell.objectName() == "evoMateNameCell"
    out["③ 小李没 last 就空"] = row.sub_text() == ""
    row.set_row({"name": "小王", "games": 3, "avg_place": "1.0", "last": "2026-12-24"})
    out["③ 铁律 24：换了数据跟着刷"] = row.sub_text() == "上次一起：2026-12-24"
    row.set_row({"name": "小王", "games": 3, "avg_place": "1.0"})
    out["③ 没 last 就空回去"] = row.sub_text() == ""
    card.set_data(MATE, {"avg_place": "2.7"}, 2, 5, 8)
    out["换一次不炸"] = card.count() == 2
    card.set_data([], {"avg_place": "2.7"}, 2, 5, 8)
    out["空 → 空那句"] = card.empty.text() == "一起打满 2 局的队友还没有"
    out["空 → 显"] = not card.empty.isHidden()
    out["空 → ref 还在"] = card.ref_text() == "所有对局：场均名次 2.7"
    card.set_data(MATE, None, 2, 5, 8)
    out["没 everyone → ref 清"] = card.ref_text() == ""
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["objectName"] = card.objectName() == "evoMatesCard"
    spark = T.SparkCell(one=MATE[0])
    spark.resize(90, 20)
    spark.show()
    app.processEvents()
    out["SparkCell 八点"] = spark.count() == 8
    out["有曲线"] = spark.has_curve() is True
    spark.set_steps([{"total": 1}])
    out["一点 → 不画"] = spark.count() == 1
    spark.grab()
    out["画了不炸"] = spark.grab().width() == 90
    out["空"] = T.SparkCell().count() == 0
    out["空 → 没曲线"] = T.SparkCell().has_curve() is False
    return out


def spark_px_checks():
    """第 168 轮：队友走势小图的像素验证——涨绿跌红、两点以下不画。"""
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

    out = {}
    up = T.SparkCell()
    up.setFixedSize(90, 24)
    up.set_steps([{"total": 1}, {"total": 5}, {"total": 3}])
    ui = img_of(up)
    out["走势涨是绿 7FB069"] = n(ui, QColor(127, 176, 105).rgb()) > 30
    down = T.SparkCell()
    down.setFixedSize(90, 24)
    down.set_steps([{"total": 5}, {"total": 1}, {"total": 3}])
    di = img_of(down)
    out["走势跌是红 D08A80"] = n(di, QColor(208, 138, 128).rgb()) > 20
    flat = T.SparkCell()
    flat.setFixedSize(90, 24)
    flat.set_steps([{"total": 3}])
    fi = img_of(flat)
    out["一个点不画"] = sum(1 for y in range(24) for x in range(90) if fi.pixelColor(x, y).alpha() > 0) == 0
    return out


groups = (("tablescroll_checks", tablescroll_checks), ("logic_checks", logic_checks),
          ("legend_checks", legend_checks),
          ("combo_checks", combo_checks), ("mate_checks", mate_checks), ("spark_px_checks", spark_px_checks))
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
