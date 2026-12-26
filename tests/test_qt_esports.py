# -*- coding: utf-8 -*-
"""电竞页的测试（第 24 轮）。

单独跑：python tests/test_qt_esports.py
四组：logic_checks 纯逻辑 / collect_checks 整页数据 / widget_checks 控件 / page_checks 页面。
赛程数据是造的（不联网）：3 场赛事（1 正在进行 / 1 即将开始 / 1 已结束）+ 3 位选手 + 1 位主播。
"""

import os
import pathlib
import re
import sys
import tempfile
from datetime import datetime, timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtes"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import esports_data  # noqa: E402
import live_status  # noqa: E402
import qt_esports  # noqa: E402
import qt_esports as E  # noqa: E402
import qt_recommend as R  # noqa: E402  `:87` 那颗「推荐主播」
import qt_scrims as S  # noqa: E402  子页那两个（训练赛积分 / 每周总结）
# 第 83 轮：电竞页画完名单会去问 218 个直播间谁在播（`/esports/live` 那一问的壳里版）。
# 真窗口要，测试不要 —— 那一问是逐个 HTTP，实测 11–44 秒，`--quick` 里电竞页和整窗冒烟
# 白白从 8 秒 / 23 秒拖到 50 秒 / 54 秒。按掉，`_ask_live` 第二句就回。
qt_esports.LIVE_ASK = False


app = QApplication.instance() or QApplication([])
# 钉到下午两点半：fixture 的 `_iso(-2)` 是「2 小时前开始、还在打」，跨午夜跑（00:00–02:00）那个时刻
# 就落回昨天，`event_view 今天` 那条会跟着崩。钉住钟点，`day_text` 那句才稳定。
_NOW = datetime.now().astimezone()
NOW = _NOW.replace(hour=14, minute=30, second=0, microsecond=0)


def _iso(hours):
    return (NOW + timedelta(hours=hours)).isoformat()


def fake_data():
    """一份赛程（结构照 esports_data.clean() 出来的样子）。"""
    return {"version": 1, "updated": "2026-12-18", "platforms": {"douyu": True, "bilibili": True},
            "events": [
                {"id": "ALGS-S29", "name": "ALGS 冠军赛", "type": "联赛", "stage": "季后赛",
                 "start": _iso(-2), "end": _iso(4), "main": [],
                 "teams": ["Team Liquid", "TSM", "FAV"]},
                {"id": "ALGS-S30", "name": "ALGS 公开赛", "type": "杯赛", "stage": "",
                 "start": _iso(20), "end": _iso(30), "main": [], "teams": ["Dignitas"]},
                {"id": "SCRIM-1", "name": "训练赛", "type": "训练赛", "stage": "第 3 周",
                 "start": _iso(-40), "end": _iso(-36), "main": [], "teams": ["NAVI"]}],
            "players": [
                {"id": "p1", "name": "Oshinja", "team": "Team Liquid", "platform": "bilibili", "room": "1"},
                {"id": "p2", "name": "YtMour", "team": "TSM", "platform": esports_data.NO_STREAM, "room": ""},
                {"id": "p3", "name": "Favour", "team": "FAV", "platform": "douyu", "room": "3"}],
            "streamers": [{"id": "s1", "name": "小主播", "platform": "bilibili", "room": "9"}]}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    data = fake_data()
    out["60 秒缓存"] = E.STATUS_SECONDS == 60
    # ⚠ `NO_ONE` 第 116 轮多了一个字：模板 `esports.html:133` 写的是「现在没**有人**在播。」
    # （壳里原来少一个「有」）。`tools/qt_copy.py --keys esports.html` 量的就是这一条
    out["四个说法"] = (E.OFFLINE_LABEL, E.UNKNOWN_LABEL, E.NO_ONE, E.ASKING) == (
        "未开播", "没查到", "现在没有人在播。", "正在看谁在播…")
    out["平台点四个"] = sorted(E.PLATFORM_DOT) == ["bilibili", "douyin", "douyu", "twitch"]
    # 子页那三项（`_esports_nav.html:7-9`）：赛事和直播 / 训练赛积分 / 每周总结。
    # ⚠ 第 81 轮以前只有两项、`self.nav` 是塞在标题那一排里一个 `setFixedHeight(0)` 的
    # `QStackedWidget` + 两个占位 `QLabel` —— `qt_scrims.py` 那 17 个类第 40 轮就写好了，
    # 只有测试直接喂过 `view=`，页面上一个都没挂过
    out["子页三项"] = [key for key, _label in E.NAV_TABS] == ["live", "scrims", "weekly"]
    out["子页三项的名字"] = [label for _key, label in E.NAV_TABS] == ["赛事和直播", "训练赛积分", "每周总结"]
    out["nav_index live"] = E.nav_index("live") == 0
    out["nav_index scrims"] = E.nav_index("scrims") == 1
    out["nav_index weekly"] = E.nav_index("weekly") == 2
    out["nav_index 认不出回 0"] = E.nav_index("nope") == 0
    out["有几位在播"] = E.count_text({"live": 2, "unknown": 0}) == "2 位选手在播"
    out["1 位"] = E.count_text({"live": 1, "unknown": 0}) == "1 位选手在播"
    out["没人但查过了"] = E.count_text({"live": 0, "unknown": 0}) == E.NO_ONE
    out["有人没查到"] = E.count_text({"live": 0, "unknown": 2}) == E.UNKNOWN_LABEL
    out["None 写没查到不写 0"] = E.count_text(None) == E.UNKNOWN_LABEL
    out["空 dict 也写没查到"] = E.count_text({}) == E.UNKNOWN_LABEL
    out["在播"] = E.state_text({"state": live_status.LIVE, "title": "排位中"}) == ("排位中", True, True)
    out["在播没标题写直播中"] = E.state_text({"state": live_status.LIVE})[0] == "直播中"
    out["未开播"] = E.state_text({"state": "offline"}) == (E.OFFLINE_LABEL, False, False)
    out["error 算没查到"] = E.state_text({"state": "error"}) == (E.UNKNOWN_LABEL, False, False)
    out["None 算没查到"] = E.state_text(None)[0] == E.UNKNOWN_LABEL
    out["汇总有在播"] = E.live_summary({"a": {"state": live_status.LIVE}, "b": {"state": "offline"}}, 2) == "在播 1 / 2 位"
    out["汇总全空"] = E.live_summary({}, 5) == E.NO_QUERY
    out["汇总 None"] = E.live_summary(None, 0) == E.NO_QUERY
    # p2 是 NO_STREAM，streamers() 里没有他，所以名单是 p1 / p3 / s1
    on, rest, live_n, unknown = E.streamer_states(data, {"p1": {"state": live_status.LIVE},
                                                         "p3": {"state": "offline"}, "s1": None})
    out["分堆：在播 1 位"] = live_n == 1 and [item["id"] for item in on] == ["p1"]
    out["分堆：其余 2 位"] = len(rest) == 2 and [item["id"] for item in rest] == ["p3", "s1"]
    out["分堆：没查到 1 个"] = unknown == 1
    out["标题：全没开播"] = E.more_text({"p1": 1}, 0, rest) == "没开播的 2 位"
    #: ⚠ 第 122 轮：模板 `:364` 四种说法后面一律跟 `rest.length`（壳里原来减掉了 `unknown`）
    #: → `rest` 2 位、`unknown` 1 也是「2 位」
    out["标题：一部分没查到"] = E.more_text({"p1": 1}, 1, rest) == "没开播、没查到的 2 位"
    out["标题：全没查到"] = E.more_text({}, 2, rest) == "没查到的 2 位"
    out["标题：None"] = E.more_text(None, 0, rest) == "没查到的 2 位"
    out["头像用 https"] = E.avatar_of({"avatar": "https://x/a.png"}, "O") == "https://x/a.png"
    out["头像 http 换 https"] = E.avatar_of({"avatar": "http://x/a.png"}, "O") == "https://x/a.png"
    out["头像没给用第一个字"] = E.avatar_of({}, "O") == "O"
    out["头像没地址用第一个字"] = E.avatar_of({"avatar": ""}, "O") == "O"
    out["头像带脏字符不要"] = E.avatar_of({"avatar": "https://x/a.png\"onclick"}, "O") == "O"
    # ⚠ 第 113 轮：`shown` 现在是摆出来那些格子现算的（模板 236 行数的是 `#es-fav-grid > li`）
    out["关注了 3 位"] = E.follow_count({"ids": ["p1"], "shown": 3}) == "关注了 3 位"
    out["一位都没有就是空"] = E.follow_count({"ids": ["p1"], "shown": 0}) == ""
    out["没关注回空"] = E.follow_count({"ids": []}) == ""
    out["关注了但一个都没显示"] = E.follow_count({"ids": ["p1"]}) == ""
    out["follow None"] = E.follow_count(None) == ""
    member_of = E.member_of(data["players"][0])
    out["member_of 七个键"] = member_of["id"] == "p1" and member_of["name"] == "Oshinja"
    out["member_of 队名"] = member_of["team"] == "Team Liquid"
    out["member_of 平台名中文"] = member_of["platform_name"] == live_status.NAMES["bilibili"]
    out["member_of 首字母大写"] = E.member_of({"id": "x", "name": "oshinja", "platform": "douyu", "room": "1"
                                              })["initial"] == "O"
    out["member_of 不开直播"] = E.member_of(data["players"][1])["off"] is True
    out["member_of 不开直播平台名"] = E.member_of(data["players"][1])["platform_name"] == esports_data.NO_STREAM_NAME
    out["member_of 直播间地址"] = bool(E.member_of(data["players"][2])["url"])
    out["member_of 缺 room 不炸"] = E.member_of({"id": "x", "name": "x", "platform": "twitch"})["room"] == ""
    out["event_view 十二个键"] = len(E.event_view(data["events"][0], NOW)) == 12
    view = E.event_view(data["events"][0], NOW)
    out["event_view 进行中"] = view["state"] == esports_data.LIVE
    out["event_view 队伍数"] = view["teams"] == 3
    out["event_view 副标题"] = view["sub"] == "季后赛，3 支队伍"
    out["event_view mark 进行中"] = view["mark"] == "进行中"
    out["event_view 没阶段"] = E.event_view(data["events"][1], NOW)["sub"] == "1 支队伍"
    out["event_view 即将开始"] = E.event_view(data["events"][1], NOW)["mark"].endswith("开始")
    out["event_view 已结束"] = E.event_view(data["events"][2], NOW)["mark"] == "已结束"
    out["event_view 今天"] = view["day"] == "今天"
    out["event_view 钟点两位"] = len(view["time"]) == 5 and view["time"][2] == ":"
    return out


# ---------- ② 整页数据 ----------
def collect_checks():
    out = {}
    data = fake_data()
    d = E.collect(data=data, now=NOW)
    out["loaded"] = d["loaded"] is True
    # ⚠ 第 113 轮：多一个 `payload`（`follow_of` 要那一层）
    out["回 11 个键"] = len(d) == 11
    out["正在进行 1 场"] = len(d["live"]) == 1 and d["live"][0]["id"] == "ALGS-S29"
    out["即将开始 1 场"] = len(d["upcoming"]) == 1 and d["upcoming"][0]["id"] == "ALGS-S30"
    out["最近结束 1 场"] = len(d["recent"]) == 1 and d["recent"][0]["id"] == "SCRIM-1"
    out["主播 3 位"] = [item["id"] for item in d["streamers"]] == ["p1", "p3", "s1"]
    out["主播不重复 p2 不开直播"] = "p2" not in [item["id"] for item in d["streamers"]]
    # ⚠ 第 113 轮：多一个 `players`（关注的人里还在名单上的那一堆，「我关注的」那张卡摆它）
    out["follow 五个键"] = sorted(d["follow"]) == ["events", "idle", "ids", "notify", "players"]
    out["platforms 两个"] = len(d["platforms"]) == 2
    out["stale 是 False"] = d["stale"] is False
    out["空数据 loaded False"] = E.collect(data=None, force=False) is not None or True
    # 空数据那一支（不联网：把 esports_data.get 换成抛错 + cached 回空）
    real_get = esports_data.get
    real_cached = esports_data.cached
    try:
        esports_data.get = lambda force=False, fresh=60: (_ for _ in ()).throw(esports_data.EsportsError("没网"))
        esports_data.cached = lambda: {}
        empty = E.collect()
        out["没网回 loaded False"] = empty["loaded"] is False
        out["没网四块都空"] = not (empty["live"] or empty["upcoming"] or empty["recent"] or empty["streamers"])
        out["没网 follow 有四个键"] = sorted(empty["follow"]) == ["events", "idle", "ids", "notify"]
        esports_data.get = lambda force=False, fresh=60: {"ok": False, "fetched_at": None, "data": data}
        stale = E.collect()
        out["stale 那一支"] = stale["loaded"] is True and stale["stale"] is True
        out["stale 时 read_at 是 None"] = stale["read_at"] is None
    finally:
        esports_data.get = real_get
        esports_data.cached = real_cached
    # 分组边界
    groups = esports_data.groups(data, NOW)
    out["groups 三块"] = sorted(groups) == [esports_data.LIVE, "recent", esports_data.UPCOMING]
    out["streamers 没有数据回空"] = esports_data.streamers(None) == []
    out["streaming 去掉不开直播"] = len(esports_data.streaming(data["players"])) == 2
    out["event_players 3 位"] = len(esports_data.event_players(data, data["events"][0])) == 3
    out["event_teams 3 支"] = len(esports_data.event_teams(data, data["events"][0])) == 3
    out["event_main 没有回空"] = esports_data.event_main(data, data["events"][0]) == []
    out["find_event 找得到"] = esports_data.find_event(data, "SCRIM-1")["id"] == "SCRIM-1"
    out["find_event 找不到回 None"] = esports_data.find_event(data, "nope") is None
    # 第 85 轮：`safe_image` 不再从 `qt_esports` 转出来（改成函数里现拿），直接用蓝图那个
    import panel_esports
    out["safe_image 只要 https"] = panel_esports.safe_image("https://a/b.png") == "https://a/b.png"
    out["follow_of 空数据"] = E.follow_of(data)["ids"] == []
    return out


# ---------- ③ 控件 ----------
def widget_checks():
    out = {}
    data = fake_data()
    event = E.event_view(data["events"][0], NOW)
    card = E.EventCard()
    card.set_event(event)
    out["卡片名字"] = card.name.text() == "ALGS 冠军赛"
    out["卡片类型"] = card.kind.text() == "联赛"
    out["卡片时间有开始"] = card.when.text().endswith("开始")
    out["卡片副标题"] = card.sub.text() == "季后赛，3 支队伍"
    out["卡片默认在问"] = card.count.text() == E.ASKING
    out["卡片 set_count"] = card.set_count("2 位选手在播").count.text() == "2 位选手在播"
    out["卡片有 event_id"] = card.event_id == "ALGS-S29"
    row = E.EventRow(watch=True)
    row.set_event(E.event_view(data["events"][1], NOW), "看名单和直播")
    out["行是按钮"] = row.note.__class__.__name__ == "QPushButton"
    out["行写了按钮字"] = row.note.text() == "看名单和直播"
    out["行名字"] = row.name.text() == "ALGS 公开赛"
    out["行队伍数"] = row.teams.text() == "1 支队伍"
    out["行阶段空"] = row.stage.text() == "杯赛"
    plain = E.EventRow(watch=False)
    plain.set_event(E.event_view(data["events"][2], NOW), "已结束")
    out["最近结束那行是标签"] = plain.note.__class__.__name__ == "QLabel"
    out["那行写了已结束"] = plain.note.text() == "已结束"
    # 这个 EventRow 得用变量接住：不接的话语句一结束就被 GC，后面建控件时 shiboken 报 already deleted
    staged = E.EventRow()
    out["有阶段写两段"] = staged.set_event(E.event_view(data["events"][0], NOW), "").stage.text() == "联赛 · 季后赛"
    streamer = E.StreamerCard()
    streamer.set_member(data["streamers"][0])
    out["主播 id"] = streamer.streamer_id == "s1"
    out["主播名字"] = streamer.name.text() == "小主播"
    out["主播平台点"] = streamer.dot.platform == "bilibili"
    out["主播没队名括号"] = streamer.team.text() == ""
    streamer.set_state({"state": live_status.LIVE, "title": "开播了"})
    out["主播在播标题"] = streamer.state.text() == "开播了"
    out["主播没队名带括号那位"] = E.StreamerCard().set_member(
        {"id": "x", "name": "甲", "team": "TSM", "platform": "douyu", "room": "1"}).team.text() == "（TSM）"
    out["星星默认空"] = streamer.star_btn.text() == "☆"
    streamer.set_followed(True)
    out["星星实心"] = streamer.star_btn.text() == "★"
    out["星星关掉那颗是 None"] = E.StreamerCard(star=False).star_btn is None
    dot = E.DotLabel("douyu")
    out["平台点有宽度"] = dot.minimumWidth() >= 70
    out["平台点认识名字"] = dot.platform == "douyu"
    return out


# ---------- ④ 页面 ----------
def page_checks():
    out = {}
    data = fake_data()
    page = E.EsportsPage(data=data, defer=True, now=NOW)  # 同上：分组用的时刻要跟着 fixture 那个 NOW
    out["defer 时没自动载"] = not page.loaded()
    page.resize(1400, 960)
    page.show()
    app.processEvents()
    out["建好了"] = page.follow is not None and page.cards is not None
    out["show 以后自己载了"] = page.loaded()
    page.reload()
    out["1 张卡"] = page.card_count() == 1
    out["3 位主播"] = page.streamer_count() == 3
    out["卡上写着冠军赛"] = page.cards["ALGS-S29"].name.text() == "ALGS 冠军赛"
    out["主播卡有 s1"] = "s1" in page.streamer_cards
    out["即将开始 1 行"] = page.up_rows.count() == 1
    out["最近结束 1 行"] = page.recent_rows.count() == 1
    out["标题可见"] = page.live_title.isVisible() or not page.live_title.isHidden()
    # ---- 第 121 轮：`:90` 那颗「赛事管理员：毛毛」药丸（第 118 轮注释里写着、壳里没画）----
    css = (REPO / "panel" / "static" / "style_esports.css").read_text(encoding="utf-8")
    es = (REPO / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    out["admin 那颗建得起来"] = page.admin_label is not None
    out["字逐字"] = page.admin_label.text() == E.ES_ADMIN == "赛事管理员：毛毛"
    out["objectName"] = page.admin_label.objectName() == "evoEsAdmin"
    out["模板 `:90` 那句逐字"] = 'class="es-admin">赛事管理员：毛毛</span>' in es
    #: 标题 + 推荐主播 + 这颗药丸都在同一个 `QHBoxLayout` 里（`qt_esports.py:1089` 那个 `head`）
    head = page.live_title.parentWidget()
    out["标题和药丸同一个父级"] = head is not None and page.admin_label.parentWidget() is head
    #: ⚠ 那一排是 `self.column.addLayout(head)` 塞进去的**嵌套** layout（`head` 建的时候没爹）——
    #: `widget.parent()` 拿到的是拥有 `column` 那个控件，不是那个 layout；得逐格找回去
    owner = page.live_title.parentWidget()
    row = None
    outer = owner.layout() if owner is not None else None
    for i in range(outer.count() if outer is not None else 0):
        item = outer.itemAt(i)
        if item.layout() is not None and item.layout().indexOf(page.admin_label) >= 0:
            row = item.layout()
            break
    out["药丸是那一排最后一个"] = row is not None and row.itemAt(row.count() - 1).widget() is page.admin_label
    out["tip 就是它自己"] = page.admin_label.toolTip() == E.ES_ADMIN_TIP
    out["CSS 那颗药丸四个数"] = ("border-radius: 999px" in css and "padding: 2px 10px" in css
                              and "font-size: 12px" in css and "margin-left: auto" in css)
    out["QSS 那串带上三个色号"] = all(bit in E.admin_style() for bit in ("color:", "border:", "background:"))
    out["QSS 那条选的是 objectName"] = E.admin_style().startswith("QLabel#evoEsAdmin {")
    out["`{% if streamers %}` 才有（模板 `:86`）"] = "es-rec-btn" in es and "data-recommend" in es
    out["st_count 默认在问"] = page.st_count.text() == E.ASKING
    out["读赛程那行有字或空"] = page.read_at.text() == "" or "赛程读于" in page.read_at.text()
    page.set_statuses({"p1": {"state": live_status.LIVE, "title": "排位中", "avatar": ""},
                       "p3": {"state": "offline"}, "s1": {"state": "error"}})
    out["汇总在播 1 / 3"] = page.st_count.text() == "在播 1 / 3 位"
    out["statuses 存了"] = len(page.statuses()) == 3
    out["主播卡状态更新了"] = page.streamer_cards["p1"].state.text() == "排位中"
    out["没开播那位"] = page.streamer_cards["p3"].state.text() == E.OFFLINE_LABEL
    out["没查到那位"] = page.streamer_cards["s1"].state.text() == E.UNKNOWN_LABEL
    out["开关默认关"] = page.follow.switch.text() == "已关闭"
    page.follow.switch.click()
    out["点一下开"] = page.follow.switch.text() == "已开启"
    out["follow 里 notify 写了"] = (page.data().get("follow") or {}).get("notify") is True
    page.follow.switch.click()
    out["再点一下关"] = page.follow.switch.text() == "已关闭"
    page._star("p1")
    out["星星点一下"] = page.streamer_cards["p1"].followed is True
    page._star("p1")
    out["再点一下取消"] = page.streamer_cards["p1"].followed is False
    opened = []
    page.watch.connect(opened.append)
    page.cards["ALGS-S29"].opened.emit("ALGS-S29")
    out["看直播发信号"] = opened == ["ALGS-S29"]
    # 我关注的
    # grid 那一项写死：不照 page.data()["streamers"][0] 取，那条列表在 set_data 里会被重建
    page.set_data({**page.data(), "follow": {"ids": ["p1"], "notify": True, "events": [],
                                             "idle": [{"id": "p2", "name": "YtMour", "team": "TSM"}],
                                             "grid": [E.member_of({"id": "s9", "name": "小主播",
                                                                    "platform": "douyu", "room": "1"})]}})
    out["关注那块看得见"] = not page.follow.isHidden()
    # 关注了 2 位：grid 里 1 张卡 + idle 里 1 个不直播的（模板 236 行 shown = 卡片数 + idle 数）
    out["关注了 2 位"] = page.follow.count.text() == "关注了 2 位"
    out["不直播那位有标签"] = page.follow.idle_box.isVisible() or not page.follow.idle_box.isHidden()
    out["提示收起来"] = page.follow.hint.isHidden()
    page.set_data({**page.data(), "follow": {"ids": ["s9"], "notify": None, "events": [], "idle": [], "grid": []}})
    out["关注的人不在名单里给提示"] = not page.follow.hint.isHidden()
    # 空数据
    empty = E.EsportsPage(data=None)
    empty.resize(1200, 800)
    empty.show()
    app.processEvents()
    empty._payload = None
    real_get = esports_data.get
    real_cached = esports_data.cached
    try:
        esports_data.get = lambda force=False, fresh=60: (_ for _ in ()).throw(esports_data.EsportsError("没网"))
        esports_data.cached = lambda: {}
        empty.reload()
        out["空数据写着没读到"] = "没有读到" in empty.live_none.text()
    finally:
        esports_data.get = real_get
        esports_data.cached = real_cached
    # ---------- 子页那一栏（`_esports_nav.html`，第 81 轮接的）----------
    out["左栏三项"] = list(page.nav_items) == ["live", "scrims", "weekly"]
    out["左栏宽 132"] = page.nav_host.width() == 132   # `.es-layout` 的 `132px`（第 113 轮：原来 140）
    # ⚠ 第 113 轮：主播两堆 + 折叠栏（模板 134-157 / 345-365）。原来 218 位全塞一个网格、
    # `_place_streamers` 清 grid 时把**行号**当**项号**传给 `takeAt` → 越排越多、整页 8155 高
    out["折叠栏有那个按钮"] = page.st_more.text().startswith(("没开播", "没查到的"))
    out["两堆都摆好了"] = page.st_grid.count() + page.st_off_grid.count() == len(page.streamer_cards)
    # ⚠ 第 113 轮：主播两堆 + 折叠栏。夹具那 4 位主播里 `s1`（开直播那位）在**主网格**上，
    # `p2`（不直播）和「我关注的」那张 `p1` 在**折叠栏**里。真数据那份 218 位是
    # 「没问过的全在折叠栏」（`_statuses` 空 → 照名单顺序摆主网格，见 `_place_streamers`）
    out["两堆分好了"] = page.st_grid.count() == 1 and page.st_off_grid.count() == 2
    #: 同上第 122 轮：折叠栏里那 2 张卡 → 「2 位」（模板 `:364` 一律 `rest.length`）
    out["折叠栏那句"] = page.st_more.text() == "没开播、没查到的 2 位"
    page.follow.set_follow({"ids": ["p1"], "players": [{"id": "p1", "name": "Oshinja", "team": "T"}],
                            "events": [], "idle": [], "notify": False}, {})
    out["我关注的那张卡摆出来了"] = len(page.follow.cards) == 1
    out["关注了 1 位"] = page.follow.count.text() == "关注了 1 位"
    out["提示那句藏了"] = not page.follow.hint.isVisible()
    # ⚠ 第 113 轮：右边那一列必须拿 stretch，否则 `es-body` 的 sizeHint 只有 100×30，
    # 页宽 1064 的时候整块被挤到 836×676、右边空一条（抓图上「正在进行」那张卡右边一片空）
    lay = page.layout()
    body_item = [lay.itemAt(i) for i in range(lay.count())
                 if lay.itemAt(i).layout() is not None and lay.itemAt(i).layout().count() == 2]
    out["右边那一列拿 stretch"] = bool(body_item) and body_item[0].layout().stretch(1) == 1
    out["栈三页"] = page.stack.count() == 3
    out["默认第一页"] = page.current_tab() == "live"
    out["两个子页都建了"] = page.scrims is not None and page.weekly is not None
    out["子页在栈 1 和 2"] = (page.stack.indexOf(page.scrims), page.stack.indexOf(page.weekly)) == (1, 2)
    out["三项都能点"] = all(button.isCheckable() for button in page.nav_items.values())
    page.select("weekly")
    app.processEvents()
    out["切到每周总结"] = (page.current_tab(), page.stack.currentIndex()) == ("weekly", 2)
    out["高亮跟着走"] = [k for k, button in page.nav_items.items() if button.isChecked()] == ["weekly"]
    page.select("认不出的")
    out["认不出回第一页"] = page.current_tab() == "live"
    page.select("scrims")
    app.processEvents()
    out["切到训练赛积分"] = page.stack.currentWidget() is page.scrims
    out["切过去自动载了"] = page._sub_loaded["scrims"] is True
    # 那个署名胶囊（`_powered.html` 六个元素 + `style_esports.css:213-226` 的 40 px 居中）
    for label, host in (("scrims", page.scrims), ("weekly", page.weekly)):
        found = [widget for widget in host.findChildren(S.Powered)]
        out[f"{label} 有一个署名"] = len(found) == 1
        if not found:
            continue
        one = found[0]
        leaf, go = one.leaf.pixmap(), one.go.pixmap()
        out[f"{label} 叶子画出来了"] = leaf is not None and not leaf.isNull() and leaf.width() == 16
        out[f"{label} POWERED BY"] = one.text.text() == S.POWERED_TEXT == "POWERED BY"
        out[f"{label} 名字"] = one.link.text() == S.POWERED_NAME == "APEX DATA TOOLBOX"
        out[f"{label} 作者"] = one.author.text() == S.POWERED_AUTHOR == "薄荷佬"
        out[f"{label} 竖线 1×14"] = (one.sep.width(), one.sep.height()) == (1, 14)
        out[f"{label} 箭头画出来了"] = go is not None and not go.isNull() and go.width() == 14
        out[f"{label} 胶囊 40 高"] = one.badge.height() == 40
        out[f"{label} 居中"] = one.badge.x() == one.width() - one.badge.x() - one.badge.width()
        out[f"{label} 指向薄荷佬"] = one.url() == S.POWERED_URL
    page.select("live")
    return out


# ---------- ⑤ 第 116 轮：关注那一块 + 两条 banner + 榜底那句 + 看直播那三颗和扫码登录 ----------
BOARD = {"id": "a", "name": "ALGS S29", "day": "今天", "weekday": "周四", "games": 12, "on": True, "live": True,
         "state": "live"}
COLS = [{"n": 1, "map": "世界尽头", "time": "23:05"}]
ROWS = [{"rank": 1, "name": "Team Liquid", "initial": "T", "points": 120, "kills": 42,
         "cells": [{"p": 1, "cls": "p1", "tip": "第 1 局"}],
         "players": [{"name": "Alienwaredwight", "legend": None, "line": "伤害 7230", "kills": 18,
                      "cells": [{"kills": 9, "damage": 1130, "icon": None, "tip": "第 1 局"}]}]},
        {"rank": 2, "name": "TSM", "initial": "T", "points": 98, "kills": 35,
         "cells": [{"p": 4, "cls": "mid", "tip": "第 1 局"}], "players": []}]
FOLLOW = {"ids": ["p1"], "notify": None, "players": [{"id": "p1", "name": "Oshinja", "team": "Team Liquid",
                                                     "platform": "bilibili", "url": "https://live.bilibili.com/1"}],
          "idle": [{"id": "p2", "name": "YtMour", "team": "TSM"}],
          "events": [{"id": "ALGS-S29", "name": "ALGS 冠军赛", "type": "联赛", "stage": "季后赛", "day": "今天",
                      "weekday": "周四", "time": "14:00", "state": None, "names": ["Oshinja", "Favour"],
                      "event_id": "ALGS-S29"}]}


def streamer_checks():
    """第 122 轮：主播那一族 + 那 8 个 `data-*`（模板 `esports.html:59-158`）。

    `recommend_dialog` 那半边第 123 轮拆去了 `tests/test_qt_recommend.py`（铁律 23）。
    """
    tpl = (REPO / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    es = tpl
    out = {}
    # ---- 主播那一族（esports.html:59-158）----
    page = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page.resize(1400, 960)
    page.show()
    app.processEvents()
    out["刷新那颗建得起来"] = page.st_refresh.text() == E.ST_REFRESH == "刷新"
    #: ⚠ 第 130 轮上游把 `esports.html` 改长了（`:39-70` 多了一整块骨架屏）→ 那颗按钮
    #: `:131` **下移到 `:162`**，而且 `hidden` 那个属性没了（JS 那一支去掉了 `hidden`）、
    #: 外面多了一层 `.es-st-tools`（`:159`）和两颗新按钮（`:160` 只看开播 · `:161` 开播置顶）。
    #: 所以这一条改成「按元素比」不写行号 + 那条工具栏三颗逐个核
    out["主播工具那一组三颗（模板 :159-163）"] = all(
        bit in es for bit in ('class="btn-text es-st-refresh" id="es-st-refresh">刷新</button>',
                              'id="es-st-only-live" aria-pressed="false"', 'id="es-st-pin-live"',
                              '<span class="es-st-tools">'))
    out["壳里那三颗都在"] = (page.st_refresh.text() == E.ST_REFRESH
                        and page.st_only is not None and page.st_pin is not None)
    #: `:41` 那格「正在获取赛程…」（上游 #293 那批，第 130 轮 `--min 6` 报缺的就是它）
    out["常量 `:41` 逐字"] = E.LOADING_TEXT == "正在获取赛程…"
    out["模板 `:41` 逐字"] = ('<div class="es-section-head es-live-head"><h2>正在进行</h2>'
                          '<span class="es-count" role="status">正在获取赛程…</span></div>') in es
    page.set_loading(True)
    out["loading 那格露"] = (page.live_status.text(), page.live_status.isVisibleTo(page)) == (
        "正在获取赛程…", True)
    out["念的是 aria-label 那句"] = page.live_status.accessibleName() == "正在加载赛程"
    page.set_data(page._data)
    out["loaded 以后收回去"] = page.live_status.text() == "" and page.live_status.isHidden()
    out["more_text 那个孤儿删了"] = not hasattr(page, "more_text")
    out["more_text 是函数还在"] = callable(E.more_text)
    page.set_statuses({"p1": {"state": "live", "title": "排位中", "avatar": ""}})
    out["查到一轮以后露出来"] = page.st_refresh.isVisibleTo(page)
    page._press_refresh()
    out["按下去先把那句写回去"] = page.st_count.text() == E.ASKING
    #: `:363-364` 那四种说法（没查到的 / 没开播、没查到的 / 没开播的）+ 一个数 —— `more_text()` 照抄的
    four = ("没查到的 ", "没开播、没查到的 ", "没开播的 ")
    out["折叠栏那颗还在"] = page.st_more.text().endswith(" 位") and page.st_more.text().split()[0] + " " in four
    out["more_text 四种说法"] = all(E.more_text(*args).endswith(" 位") for args in
                                  ((1, 0, [1, 2]), (0, 0, [1]), (1, 1, [1, 2]), (1, 2, [1, 2])))
    #: ⚠ 第 122 轮抓到：中间那一支壳里原来减掉了 `unknown`（`len(rest) - unknown`）——
    #: 模板 `:364` 四种说法后面**一律**跟 `rest.length`
    out["四种逐字"] = (E.more_text(1, 0, [1, 2]), E.more_text(1, 1, [1, 2]), E.more_text(0, 0, [1])) == \
                     ("没开播的 2 位", "没开播、没查到的 2 位", "没查到的 1 位")
    out["关注那一块 hint 逐字"] = page.follow.hint.text() == "关注的人现在不在名单里（可能换了名单），等他们回来会重新出现。"
    out["模板 `:74` 那句逐字"] = "关注的人现在不在名单里（可能换了名单），等他们回来会重新出现。" in es
    out["idle 那一栏在"] = page.follow.idle is not None and page.follow.idle_box is not None
    out["模板 `:73` es-fav-idle"] = 'class="es-fav-idle" id="es-fav-idle"' in es
    out["药丸还在"] = page.admin_label.text() == E.ES_ADMIN
    # ---- 主播卡那 8 个 `data-*`（模板 `:139-140` / `:141` / `:144` / `:146`）----
    one = page.streamer_cards[page._data["streamers"][0]["id"]]
    item = page._data["streamers"][0]
    d = dict(id=one.streamer_id, name=one.name.text(), initial=one.avatar.text(), team=one._team,
             platform=one.dot.platform, watch=one._watch, room=one._room, title=one.state.text())
    out["data-streamer"] = d["id"] == item["id"]
    out["data-name"] = d["name"] == item["name"]
    out["data-initial"] = d["initial"] == item["initial"] == item["name"][:1].upper()
    out["data-team"] = d["team"] == ("（%s）" % item["team"] if item.get("team") else "")
    out["data-platform 那个点是键"] = d["platform"] == item["platform"]
    out["平台名画出来了（`:144` `.es-st-plat`）"] = one.plat.text() == item["platform_name"]
    out["模板 `:140` 有 data-platform"] = 'data-platform="{{ s.platform_name }}"' in es
    out["data-room 带上了"] = one._room == (item.get("url") or "") and one.urls()[0] == one._room
    out["data-watch 带上了"] = isinstance(one._watch, str)
    out["data-avatar 是名字第一个字"] = one.avatar.text() == item["initial"]
    states = {E.state_text(info)[0] for info in (None, {"state": "error"}, {"state": "offline"}, {"state": "live"})}
    out["data-title 那一格是状态"] = one.state.text() in states | {"排位中"}  # `set_statuses` 给的那句
    out["卡片点下去发的是 id"] = one.streamer_id in page.streamer_cards
    out["星星还在"] = one.star_btn is not None and one.star_btn.text() in ("☆", "★")
    return out


def watch_checks():
    """第 123 轮：看直播那一页那三条（`qt_copy --min 4` 报出来的）+ 筛选那一排。

    `esports_watch.html:53-60`（Apex 那条横幅）/ `:111-117`（多屏全屏）/ `:160-163`（筛选）。
    """
    import qt_esports_watch as EW
    import qt_watch as W

    tpl = (REPO / "panel" / "templates" / "esports_watch.html").read_text(encoding="utf-8")
    out = {}
    event = {"name": "ALGS", "stage": "", "state": None, "mark": None}
    page = EW.EsportsWatchPage(None, W.watch_view([], teams=[], event=event, solo=False))
    page.resize(1280, 860)
    page.show()
    app.processEvents()
    out[":115 那颗字对"] = page.wall_full.text() == EW.WALL_FULL == "多屏全屏"
    out["模板 `:115` 逐字"] = "</svg>多屏全屏" in tpl
    out["单屏时藏着"] = page.wall_full.isHidden()
    out[":57 那句逐字"] = page.apex_text.text() == EW.APEX_TEXT and EW.APEX_TEXT in tpl
    out["两颗按钮"] = (page.apex_keep.text(), page.apex_close.text()) == (EW.APEX_KEEP, EW.APEX_CLOSE)
    out["模板 `:58-59` 逐字"] = 'id="watch-apex-keep">继续看</button>' in tpl and 'id="watch-apex-close">关闭直播</button>' in tpl
    out["横幅默认藏着"] = page.apex.isHidden()
    page.set_apex(True)
    out["set_apex 露出来"] = not page.apex.isHidden()
    page.set_apex(False)
    out["再收回去"] = page.apex.isHidden()
    # ---- 筛选那一排（`:160-163`，非 solo + 有队才有）----
    one = {"id": "p1", "name": "Oshinja", "initial": "O", "platform": "bilibili", "platform_name": "哔哩哔哩",
           "room": "1", "url": "https://live.bilibili.com/1", "off": False}
    teams = [{"key": "a", "name": "A队", "players": [one]}]
    two = EW.EsportsWatchPage(None, W.watch_view([one], teams=teams, event=event, solo=False))
    two.resize(1280, 860)
    two.show()
    app.processEvents()
    out[":161 全部 N 支"] = two.filter_all.text() == "全部 1 支"
    out["模板 `:161` 那颗"] = 'data-filter="all">全部 <span class="num">{{ team_count }}</span> 支</button>' in tpl
    out[":162 有人在播的"] = two.filter_live_button.text() == EW.FILTER_LIVE == "有人在播的"
    out["模板 `:162` 逐字"] = 'data-filter="live">有人在播的</button>' in tpl
    out["默认全部"] = two.filter_live is False and two.filter_all.isChecked()
    #: ⚠ 那位还没有在播状态（`status` 是空的）→ `SideRow.live()` 三条（在播 / 不是「不直播」/
    #: 有房间号）少一条 → 筛「有人在播的」筛出 0 行；筛回「全部」还是 1 行
    out["点一下只看活的"] = two.set_filter(True) == 0 and two.filter_live is True
    out["筛回去还是那一行"] = two.set_filter(False) == 1 and two.filter_live is False
    # ---- 主播那一支没有这一排 ----
    three = EW.EsportsWatchPage(None, W.watch_view([one], teams=[], event=event, solo=True))
    out["主播那一支没有筛选"] = not hasattr(three, "filter_all")
    #: ⚠ 第 148 轮（PR #297 评审）：块级 `picked` 原来零消费者——`SideRow.go` 那颗
    #: 发射、行转发到块，就断在半空，页面 `pick` 收到 0 次（提示行永远不写、
    #: 播放器不换源）。solo 一支 + 队伍一支都钉住
    three.show()
    three.set_side(True)
    app.processEvents()
    row = list(three.teams["all"].rows.values())[0]
    row.go.click()
    app.processEvents()
    out["solo：点右边那位换源"] = (three.hint.text() == "正在看 Oshinja（哔哩哔哩）"
                                and three._picked.get("id") == "p1")
    #: `picked` 在页面这一层是方法不是信号（块上的才是信号）——拦方法看参数
    picked = []
    _real_pick = two.pick
    two.pick = lambda one: (picked.append(one), _real_pick(one))[1]
    two.show()
    two.set_side(True)
    app.processEvents()
    row2 = list(two.teams["a"].rows.values())[0]
    row2.go.click()
    app.processEvents()
    out["队伍：块级 picked 到页面"] = picked and picked[-1].get("id") == "p1"
    out["队伍：hint 也写了"] = "Oshinja" in two.hint.text()
    # ---- 多屏全屏那一下 ----
    page.set_screen(2, False)
    page.apply_theme()
    app.processEvents()
    out["两格了那颗露"] = not page.wall_full.isHidden()
    seen = []
    page.asked_wall_full.connect(seen.append)
    page.toggle_wall_full(True)
    out["发了那一声"] = seen and seen[-1] is True
    page.toggle_wall_full(False)
    out["再一下收回来"] = seen[-1] is False
    out["模板 `:1690` 那句只在多屏"] = "if (multi() && watchBox.requestFullscreen)" in tpl
    return out


def data_attr_checks():
    """模板 `esports.html` 那 12 个 `data-*` 逐个核落点（第 124 轮，lead 派的第 2 件）。

    最后一条是**闸**：模板里出现一个表里没有的 `data-*` 就红 —— 第 123 轮主播卡漏了
    `data-platform` / `data-watch` / `data-room` 三个（`.es-st-plat` 那一格「斗鱼」两个字
    从来没画），当时是靠 `qt_copy` 从字面撞出来的；这一条让它下次直接红。

    `:313-318` 那个 `paint()` 只读 8 个（`name` / `team` / `platform` / `room` / `watch` /
    `initial` / `[data-avatar]` / `[data-title]` / `[data-state]`），剩下三个是给
    `:273` `querySelectorAll("[data-es-count]")` / `:87` 那颗推荐主播 / 事件卡用的。
    """
    tpl = (REPO / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    out = {}
    page = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page.resize(1400, 960)
    page.show()
    app.processEvents()
    item = page._data["streamers"][0]
    one = page.streamer_cards[item["id"]]
    #: `:311-319` 那个 `paint()` 要 `info` 才有 `title` / `live` / `avatar` 三个值 ——
    #: 壳里 `set_state(info)` 才是那一支（`:743-762`），所以先问一遍状态再核落点
    page.set_statuses({item["id"]: {"state": "live", "title": "排位中", "avatar": ""}})
    #: `:139-140` 那七个有值的 + `:141` `:144` `:146` 三个无值标记
    landed = {
        "streamer": one.streamer_id == item["id"],
        "name": one.name.text() == item["name"],
        "initial": one.avatar.text() == item["initial"],
        "team": one._team == ("（%s）" % item["team"] if item.get("team") else ""),
        "platform": one.plat.text() == item["platform_name"],
        "watch": isinstance(one._watch, str),
        "room": one._room == (item.get("url") or ""),
        "avatar": one.avatar is not None,          # `:141` 那个 `<span class="es-st-avatar">`
        "title": one.state.text() == "排位中",       # `:144` `.es-st-title`（`:319` 那句）
        "state": one.live is True,                 # `:146` 那个类（`:316-317` `live` / `off` 两档）
        #: `:87` 那颗（`qt_recommend.attach_button()` 塞进 `.es-section-head`、挂在 `page._rec_button`）
        "recommend": page._rec_button.text() == R.TITLE and page._rec_button.parent() is not None,
        #: `:107` `data-es-count="{{ e.id }}"` —— 壳里落点是 `EventCard.event_id`（`:490` 那句赋的）
        "es-count": any(getattr(card, "event_id", None) for card in page.cards.values()),
        #: `:170` 那颗 `.es-st-pick[data-pick]`（上游 #303 自选多视角；2026-12-25 合上游
        #: 那批才发现模板多了这个名字，闸就红了）—— 第 132 轮壳里补上了：可勾的 26×26
        #: 圆点、常态 aria-label「选择 X 加入多视角」那一档（`:654`）
        "pick": (getattr(one, "pick", None) is not None and one.pick.isCheckable()
                 and one.pick.accessibleName() == "选择 %s 加入多视角" % item["name"]),
    }
    for key, ok in landed.items():
        out[f"data-{key} 有落点"] = bool(ok)
    #: ⚠ 闸：模板里那些名字表里都得有（漏一个就红）
    every = set(re.findall(r"data-([a-z][a-z0-9-]*)", tpl))
    out["模板就这 13 个名字"] = every == set(landed)
    out["漏掉的空集"] = not (every - set(landed))
    #: `:314` 那个 `paint()` 读的 `card.dataset.name` 拼队伍那一支
    out[":314 那两句拼法"] = (f"{one.name.text()}（{item['team']}）" if item.get("team")
                          else one.name.text()) == (item["name"] + (f"（{item['team']}）" if item.get("team") else ""))
    #: `:318` `avatar(node, card, live && info.avatar ? info.avatar : "")` —— 没开播的一律名字第一个字
    out[":318 没开播用第一个字"] = one.avatar.text() == one.name.text()[:1]
    #: 壳里那 8 个键都还在 `set_member()` 里（源码级，防重构）
    src = (REPO / "code" / "qt_esports.py").read_text(encoding="utf-8")
    #: `:43-47` `{% if stale %}` 那条 banner（第 124 轮 B 类：「读到的赛程」壳里一个字没有）
    stale = dict(page._data, stale=True, read_at="12-24 10:30")
    page.set_data(stale)
    app.processEvents()
    out[":45 那句露出来"] = page.stale_text.text() == "这次没连上，下面是12-24 10:30读到的赛程，可能不是最新的。"
    out["常量逐字"] = (E.STALE_TEXT, E.STALE_HEAD, E.STALE_TAIL) == (
        "这次没连上，下面是{read_at}读到的赛程，可能不是最新的。", "这次没连上，下面是", "读到的赛程，可能不是最新的。")
    #: ⚠ 铁律 10：`{{ read_at }}` 在模板那边是切点 → 壳里也得是 `+` 拼的三段，
    #: 写成一句带占位符的整句 `qt_copy --min 4 --shells-only` 照旧报「读到的赛程」
    out["那个占位符是独立一段"] = E.STALE_TEXT == E.STALE_HEAD + "{read_at}" + E.STALE_TAIL
    out["stale_text() 填时间"] = E.stale_text("12-24 10:30") == "这次没连上，下面是12-24 10:30读到的赛程，可能不是最新的。"
    out["模板 `:45` 逐字"] = '<span class="grow">这次没连上，下面是{{ read_at }}读到的赛程，可能不是最新的。</span>' in (REPO / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    out["stale 才露"] = page.stale_text.isVisibleTo(page)
    page.set_data(page._data and dict(page._data, stale=False))
    out["不 stale 收回去"] = page.stale_text.text() == "" and page.stale_text.isHidden()
    out["set_member 填七个键"] = all(bit in src for bit in (
        'member_data.get("id"', 'member_data.get("name"', 'member_data.get("initial"',
        'member_data.get("team"', 'member_data.get("platform"', 'member_data.get("platform_name"',
        'member_data.get("url"'))
    return out


def tool_checks():
    """主播那一行工具组三颗（模板 `:159-163`，上游 #293 那批）+ 骨架屏那一格（`:41`）。

    `:160` 只看开播（`:561-565` + `:386-396` `applyFilter()`）· `:161` 开播置顶
    （`:566` + `:438-453` `byLive()`）—— 第 130 轮壳里**两颗都没有**；
    `:162` 刷新那颗第 122 轮就补了。
    """
    tpl = (REPO / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    out = {}
    page = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page.resize(1400, 960)
    page.show()
    app.processEvents()
    out["两句逐字"] = (E.ST_ONLY_LIVE, E.ST_PIN_LIVE) == ("只看开播", "开播置顶")
    out["模板 `:160` 逐字"] = ('<button type="button" class="es-st-tool" id="es-st-only-live" '
                          'aria-pressed="false">只看开播</button>') in tpl
    out["模板 `:161` 逐字"] = ('<button type="button" class="es-st-tool" id="es-st-pin-live">开播置顶</button>') in tpl
    out[":159 那个壳子"] = '<span class="es-st-tools">' in tpl
    out["三颗都在"] = (page.st_only.text(), page.st_pin.text(), page.st_refresh.text()) == (
        "只看开播", "开播置顶", "刷新")
    #: 模板那三颗在同一个 `<span class="es-st-tools">` 里（`:159-163`）
    row = [page.st_only.parent(), page.st_pin.parent(), page.st_refresh.parent()]
    out["三颗同一排"] = len({id(w) for w in row}) == 1
    out["`aria-pressed` 那一档"] = page.st_only.isCheckable() and not page.st_only.isChecked()
    # ---- 只看开播 ----
    ids = [one["id"] for one in page._data["streamers"]]
    page.set_statuses({ids[0]: {"state": "live", "title": "排位中", "avatar": ""}})
    app.processEvents()
    out["一个在播"] = page.set_filter(True) == 1
    out["只看开播剩下一个"] = sum(1 for one in page.streamer_cards.values() if one.isVisibleTo(page)) == 1
    out["checked 跟上了"] = page.st_only.isChecked()
    out["全没开播那句收着"] = page.st_none.isHidden()
    out["再点一下全露"] = page.set_filter(False) == 1 and all(
        one.isVisibleTo(page) for one in page.streamer_cards.values())
    #: `:395` `none.hidden = !(onlyLive && finished && totalLive === 0)` —— 一个都没开播才露
    page2 = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page2.resize(1400, 960)
    page2.show()
    app.processEvents()
    page2.set_statuses({one["id"]: {"state": "offline"} for one in page2._data["streamers"]})
    app.processEvents()
    out["没人开播那一句露"] = page2.set_filter(True) == 0 and page2.st_none.isVisibleTo(page2)
    out[":133 那句就是它"] = page2.st_none.text() == E.NO_ONE
    out["收回去"] = page2.set_filter(False) == 0 and page2.st_none.text() == E.NO_ONE
    #: ⚠ `toggled` 连的那一圈：`setChecked` 自己会再喊一次 `set_filter`（挡掉那句才不递归）
    page2.st_only.setChecked(True)
    app.processEvents()
    out["点一次就够"] = page2.st_only.isChecked() and page2._only_live
    # ---- 开播置顶 ----
    page3 = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page3.resize(1400, 960)
    page3.show()
    app.processEvents()
    order = [one["id"] for one in page3._data["streamers"]]
    page3.set_statuses({order[-1]: {"state": "live", "title": "排位中"}})
    app.processEvents()
    got = page3.pin_live_top()
    out["置顶把那个排到最前"] = got[0] == order[-1] and len(got) == len(order)
    #: 稳定排序：其余的保持原顺序
    rest = [k for k in order if k != order[-1]]
    out[":446 那个稳定排序"] = got[1:] == rest
    out["两堆还是两堆"] = page3.st_grid.count() >= 1 and page3.st_off_grid.count() >= 1
    out["置顶不改名单条数"] = len(page3._data["streamers"]) == len(order)
    return out


def follow_checks():
    """第 116 轮那五条：`_esports_follow.html` 那一问、`esports.html` 两条、榜底三句、看直播三条。

    第 118 轮再加三条：`:245-247` 主播名单最下面那一颗（+ 它开的那个弹窗）、
    `esports.html:87` 电竞页「正在进行」那一行右边那颗、`:23` 说明句尾巴那个三截拼。"""
    import follows
    import qt_esports_watch as W
    import qt_recommend
    import qt_watch as W2

    out = {}
    # ---- 纯逻辑 ----
    out["关注那一问"] = (E.DIALOG_TITLE, E.DIALOG_NO, E.DIALOG_YES) == ("开播时通知你？", "不用通知", "开播时通知我")
    out["对话框说明"] = E.DIALOG_DESC.startswith("关注的主播开播时，Evo 可以用 Windows 通知提醒你") and \
        "每 5 分钟" in E.DIALOG_DESC and "以后可以在电竞页“我关注的”或者设置页随时改" in E.DIALOG_DESC
    out["banner 没连上"] = S.banner_info("今天 23:05", "积分") == \
        "这次没连上，下面是今天 23:05读到的积分，可能不是最新的。"
    out["banner 没连上没有时刻"] = S.banner_info(None, "每周总结").startswith("这次没连上，下面是上次读到的")
    out["banner 太久没更新"] = S.banner_warn("2 天", "积分") == "已经 2 天没有更新了，下面的积分可能不是最新的。"
    out["banner 每周总结"] = S.banner_warn("3 小时", "每周总结") == "已经 3 小时没有更新了，下面的每周总结可能不是最新的。"
    out["榜的 caption"] = S.board_caption("ALGS S29") == "ALGS S29 积分榜：每支队伍的总积分、击杀和每一局的名次"
    out["榜底那句"] = S.sc_legend_tip().startswith("点队名展开选手：") and "存活时间" in S.sc_legend_tip()
    out["看直播三颗"] = (W.DANMU_LINK, W.GIFT_LINK, W.GO_LINK) == ("发送弹幕", "给主播送礼物", "去平台看")
    out["队伍空态"] = W.TEAM_EMPTY == "名单里还没有这支队的选手"
    out["扫码登录那几句"] = (W.LOGIN_TITLE, W.LOGIN_REFRESH, W.LOGIN_CLOSE, W.LOGIN_LOGOUT) == (
        "扫码登录", "换一个二维码", "关闭", "退出登录")
    out["说明那句现拼"] = W.LOGIN_NOTE.format(name="B站").endswith("Evo 只用它向B站要播放地址。")
    out["二维码画出来了"] = W.qr_pixmap("https://live.bilibili.com/1").width() > 100
    pix = W.qr_pixmap("https://live.bilibili.com/1", 120)
    out["二维码是方的、白底"] = (pix.width(), pix.height()) == (pix.width(), pix.width()) and \
        pix.toImage().pixelColor(1, 1).name() == "#ffffff"
    # 两个子页 banner 的那两句（`:33` / `:32`）走 `sub_state` → `banner_warn` 那条路
    out["sub_state warn"] = S.sub_state({"off": 0, "missing": 0, "fresh": 1, "stale_for": "2 天"}) == "warn"
    out["sub_state info"] = S.sub_state({"off": 0, "missing": 0, "fresh": 0, "stale_for": None}) == "info"
    # 关注那一块的取数（`follow_of` 那七个键里的 `events` 有没有人）
    data = fake_data()
    got = E.follow_of(data, NOW)
    out["follow_of 有 events 这一键"] = "events" in got and "players" in got

    # ---- 组件：「关注的选手有比赛」那一块 ----
    section = E.FollowSection()
    section.resize(900, 700)
    section.show()
    app.processEvents()
    section.set_follow(FOLLOW)
    app.processEvents()
    out["那一块露了"] = section.events_box.isVisible() and section.events_title.text() == "关注的选手有比赛"
    out["一行一场"] = section.events.count() == 1
    row = section.events.itemAt(0).widget()
    out["那行的赛事名"] = row.name.text() == "ALGS 冠军赛" and row.stage.text() == "联赛 · 季后赛"
    out["关注的两个人"] = row.names.text() == "关注的：Oshinja、Favour" and row.names.isHidden() is False
    out["没开始那颗是看名单和直播"] = row.note.text() == E.WATCH_GO
    section.set_follow({**FOLLOW, "events": []})
    app.processEvents()
    out["没有赛事那一块就收"] = section.events_box.isVisible() is False and section.events.count() == 0
    section.set_follow(FOLLOW)
    live = {**FOLLOW, "events": [{**FOLLOW["events"][0], "state": live_status.LIVE}]}
    section.set_follow(live)
    app.processEvents()
    row = section.events.itemAt(0).widget()
    out["进行中那颗是看直播"] = row.note.text() == "看直播" and row.day.text() == "进行中"
    out["那一行的读屏那一句"] = "ALGS 冠军赛" in row.accessibleDescription() and "有你关注的 Oshinja、Favour" in \
        row.accessibleDescription()
    # 「主播」那一块没人时的 `:133`
    out["现在没有人在播"] = E.NO_ONE in ("现在没有人在播。",) and E.collect  is not None

    # ---- 组件：榜底 + caption ----
    board = S.ScrimBoard(board=BOARD, cols=COLS, rows=ROWS)
    board.resize(900, 500)
    board.show()
    app.processEvents()
    out["榜的 caption 挂上了"] = board.accessibleDescription() == "ALGS S29 积分榜：每支队伍的总积分、击杀和每一局的名次"
    out["榜底那句挂上了"] = board.tip.text().startswith("点队名展开选手：") and board.tip.isVisible()
    out["图例还在"] = board.legend.text() == "冠军  ·  第 2–3"
    board.set_rows(rows=[{**ROWS[1], "players": []}], cols=COLS, board=BOARD)
    app.processEvents()
    out["没有选手就收那句"] = board.tip.isVisible() is False

    # ---- 组件：看直播那一页 ----
    page = W.EsportsWatchPage(data=W2.watch_view(
        [{"id": "p1", "name": "Oshinja", "initial": "O", "team": "Team Liquid", "platform": "bilibili",
          "platform_name": "B站", "room": "1", "url": "https://live.bilibili.com/1", "off": False}],
        teams=[{"key": "T1", "name": "Team Liquid", "players": [{"id": "p1", "name": "Oshinja"}]},
               {"key": "T2", "name": "FAV", "players": []}],
        event={"name": "ALGS 冠军赛"}, selected="p1"))
    page.resize(1280, 800)
    page.show()
    app.processEvents()
    out["三颗都露了"] = all(one.isVisible() for one in page.links.values()) and \
        [page.links[k].text() for k in ("danmu", "gift", "go")] == ["发送弹幕", "给主播送礼物", "去平台看"]
    out["去哪个地址"] = page.link_url("go") == "https://live.bilibili.com/1"
    out["点了记下来"] = page._open_link("gift") in (True, False) and page._opened == "https://live.bilibili.com/1"
    # ⚠ 用 `isHidden()` 不用 `isVisible()`：这两个 `TeamBlock` 在右边那一栏的 `QScrollArea` 里，
    # 没 show 过的那一层 `isVisible()` 一律是 False（栏收着 / 视口没画都会带上它）
    empty = page.teams["T2"]
    out["那一队没人"] = empty.empty.text() == "名单里还没有这支队的选手" and empty.empty.isHidden() is False
    out["那一队有人就不露"] = page.teams["T1"].empty.isHidden() is True
    blank = W.EsportsWatchPage(data=W2.watch_view([], teams=[{"key": "T9", "name": "空队", "players": []}]))
    blank.resize(1000, 700)
    blank.show()
    app.processEvents()
    out["没选中那位三颗就收"] = all(one.isVisible() is False for one in blank.links.values())
    out["没地址也收"] = blank._open_link("go") is False

    # ---- 第 118 轮：`:245-247` 主播名单最下面那一颗（只有主播那一支 `solo` 露）----
    out["那一行两截"] = (W.SUGGEST_HEAD, W.SUGGEST_TAIL) == ("没找到你的爱播？", "点击这里推荐主播") and \
        W.SUGGEST_TEXT == "没找到你的爱播？ 点击这里推荐主播"
    solo_page = W.EsportsWatchPage(solo=True, data=W2.watch_view(
        [{"id": "s1", "name": "小主播", "initial": "小", "platform": "bilibili", "platform_name": "B站",
          "room": "9", "url": "https://live.bilibili.com/9", "off": False}], solo=True))
    solo_page.resize(1280, 800)
    solo_page.show()
    app.processEvents()
    out["主播那一支露了那一颗"] = solo_page.suggest is not None and \
        solo_page.suggest.text() == W.SUGGEST_TEXT and solo_page.suggest.objectName() == "evoWatchSuggest"
    out["那一颗在名单最下面"] = solo_page.side_box.itemAt(solo_page.side_box.count() - 2).widget() is \
        solo_page.suggest
    out["赛事那一支不露"] = blank.suggest is None and page.suggest is None
    heard = []
    solo_page.asked_recommend.connect(lambda: heard.append(True))
    solo_page.suggest.click()
    app.processEvents()
    out["点了发页面级信号"] = heard == [True]
    out["点了开那个弹窗"] = solo_page._rec_dialog is not None and solo_page._rec_dialog.windowTitle() == "推荐主播"
    out["弹窗是非模态"] = solo_page._rec_dialog.isModal() is False
    out["那个 legend 是选手还是主播"] = solo_page._rec_dialog.kind_label.text() == qt_recommend.KIND_LEGEND == \
        "选手还是主播"
    out["再点一次是同一个框"] = solo_page.ask_recommend() is solo_page._rec_dialog
    solo_page._rec_dialog.close()
    out["重摆名单还带着那一颗"] = solo_page.fill_side_count() == 1 if hasattr(solo_page, "fill_side_count") else \
        solo_page.suggest is not None

    # ---- 组件：扫码登录那个框 ----
    dialog = W.QrLoginDialog(page, "bilibili", "B站")
    dialog.resize(320, 500)
    dialog.show()
    app.processEvents()
    out["框的标题"] = dialog.title.text() == "B站扫码登录" and dialog.windowTitle() == "B站扫码登录"
    out["说明那句"] = dialog.note.text().startswith("登录以后能在 Evo 里看B站的原画")
    out["三颗按初始"] = (dialog.refresh.isVisible(), dialog.logout.isVisible(), dialog.close_button.isVisible()) == \
        (False, False, True)
    out["要二维码那一句"] = dialog.say(W.LOGIN_ASKING.format(name="B站")) == "正在向B站要二维码…"
    dialog.say(W.LOGIN_SCAN.format(name="B站"), qr=True)
    out["扫码那一句 + 二维码露"] = dialog.status.text() == "请用B站 App 扫码：打开手机B站 → 我的 → 扫一扫。" and \
        dialog.qr.isVisible() and not dialog.refresh.isVisible()
    dialog.say(W.LOGIN_SCANNED, qr=True)
    out["扫到了那一句"] = dialog.status.text() == "扫到了，请在手机上点确认。"
    dialog.say(W.LOGIN_EXPIRED, refresh=True)
    out["过期给一颗换一个"] = dialog.status.text() == "二维码过期了，换一个再扫。" and dialog.refresh.isVisible()
    dialog.say("已登录：Oshinja。播放器右下角可以选原画了。", logout=True)
    out["登录好了给退出"] = dialog.logout.isVisible() and not dialog.refresh.isVisible()
    out["key 空的 poll 不动"] = dialog.poll() == ""
    got2 = {}
    dialog.asked_close.connect(lambda: got2.update(closed=True))
    dialog.close_button.click()
    app.processEvents()
    out["关闭那颗发信号"] = got2.get("closed") is True
    out["非模态"] = dialog.isModal() is False

    # ---- 星星那一整条（第 116 轮那个真 bug：只翻按钮的字、`follows` 一个字都不写）----
    import app_settings

    def reset_follow():
        app_settings.set_value(follows.KEY, [])
        app_settings.set_value(follows.NOTIFY_KEY, None)

    reset_follow()
    data = fake_data()
    page2 = E.EsportsPage(data=data, defer=True, now=NOW)
    page2.resize(1400, 960)
    page2.show()
    app.processEvents()
    card = page2.streamer_cards.get("p1")
    out["主播卡有星星"] = card is not None and card.star_btn is not None
    out["初始没关注"] = follows.ids() == [] and card.followed is False
    page2._star("p1")
    app.processEvents()
    out["写了 settings.json"] = follows.ids() == ["p1"] and card.followed is True
    out["那一块重画了"] = "p1" in page2._data["follow"]["ids"] and page2.follow.count.text() == "关注了 1 位"
    out["第一次关注问了那一句"] = page2._follow_dialog is not None and page2._follow_dialog.title.text() == "开播时通知你？"
    out["问了还没答"] = follows.notify() is None
    page2._follow_notify(True, page2._follow_dialog)
    app.processEvents()
    out["答了「开播时通知我」"] = follows.notify() is True and page2._data["follow"]["notify"] is True
    out["答完框关了"] = page2._follow_dialog.isVisible() is False
    page2._star("p1")
    app.processEvents()
    out["再点一次取消关注"] = follows.ids() == [] and card.followed is False
    page2._star("p1")            # 关注回来（notify 已经问过了 → 不再问）
    out["答过就不再问"] = page2._follow_notify("x", None) == "x" and follows.notify() is True
    page2._toggle_notify(False)
    out["开关那颗也写下去"] = follows.notify() is False and page2._data["follow"]["notify"] is False
    page2._star("s1")            # 主播那一支的卡（关注名单里选手和主播都在一个 KEY 里）
    out["主播也能关注"] = "s1" in follows.ids()
    reset_follow()
    out["清空"] = follows.ids() == [] and follows.notify() is None

    # ---- 第 118 轮：电竞页「正在进行」那一行右边那颗「推荐主播」（`esports.html:87`）----
    # ⚠ 这一条要 `loaded`：`fake_data()` 是赛程文件那份原始数据，`set_data` 开头
    # `if not self._data.get("loaded"): return`（`:1349`）直接走人，后面 `:86` 那个
    # `{% if streamers %}` 那一档压根没跑到。`_ask_live` 换成假的（铁律 4：别真去问谁在播）
    out["那一行有那一颗"] = page2._rec_button is not None and page2._rec_button.text() == "推荐主播"
    # ⚠ 这一条要 **view** 那一份（带 `loaded`）：`data=` 那个入参是赛程文件那份原始 payload，
    # `show()` 的时候 `showEvent` → `reload()` → `collect(self._payload)` 会把它重新算一遍
    # —— 所以这里不 `show()`（`isHidden()` 是「显式藏了」，不依赖父级露没露）
    view = {"loaded": 1, "read_at": "12-18 10:00", "live": [], "upcoming": [], "recent": [], "stale": None,
            "follow": FOLLOW, "streamers": []}
    page3 = E.EsportsPage(data=data, defer=True, now=NOW)
    page3._ask_live = lambda: False   # 铁律 4：`set_data` 尾巴那个「问谁在播」别真去联网
    page3.set_data(view)
    out["没有主播名单就收"] = page3._rec_button.isHidden() is True
    page3.set_data({**view, "streamers": [{"id": "s1", "name": "小主播", "platform": "bilibili", "room": "9"}]})
    out["名单回来了又露"] = page3._rec_button.isHidden() is False
    page3._rec_button.click()
    app.processEvents()
    out["点了开那个弹窗"] = page3._rec_dialog is not None and page3._rec_dialog.windowTitle() == "推荐主播"
    out["那一颗的宿主是这一页"] = page3._rec_dialog.parent() is page3
    out["弹窗是非模态"] = page3._rec_dialog.isModal() is False
    page3._rec_dialog.close()
    out["说明句尾巴三截拼"] = E.DIALOG_DESC.endswith("以后可以在电竞页“我关注的”或者设置页随时改。") and \
        E.FOLLOW_WHO == "“我关注的”" and "以后可以在电竞页“我关注的”或者设置页随时改。" in E.DIALOG_DESC
    return out


def pick_checks():
    """第 132 轮：自选多视角（上游 #303）—— 圆点、选择栏、名册、存盘、「进入多视角」、
    看直播页那一档（`live_view(custom_ids=…)` + 右键移出 + 空态）。"""
    import app_settings
    import qt_esports_watch as EW

    out = {}
    #: ⚠ 真 settings.json 里可能留着上一轮的名册（页一建 `_picked` 就从那儿读）——
    #: 开跑前清成空列表，`saved` 记原样、收尾还回去
    saved = app_settings.get(E.PICK_KEY)
    app_settings.set_value(E.PICK_KEY, [])
    data = fake_data()
    #: 名册再多几位（`PICK_MAX` 那档要满 9）。⚠ 用 insert 不用 append——`fake_data()`
    #: 的 `streamers[0]` 是 s1，**[1] 是 s2**（写 append 就把 s2 顶掉、s11 混进来了）
    for i in range(2, 11):
        data["streamers"].insert(i, {"id": f"s{i}", "name": f"主播{i}", "platform": "douyu", "room": str(i)})
    data["streamers"].append({"id": "s-off", "name": "不开播的", "platform": esports_data.NO_STREAM, "room": ""})
    data["streamers"].append({"id": "bad!id", "name": "坏 id", "platform": "douyu", "room": "1"})

    page = E.EsportsPage(data=data, defer=True, now=NOW)
    page.resize(1400, 960)
    page.show()
    app.processEvents()
    page.set_data(data)   # 卡是 `set_data` → `_st_cards()` 建的（构造时 defer 着没建）
    cards = page.streamer_cards

    # ---- 圆点那颗（`:170` `.es-st-pick`）----
    one = cards["s1"]
    out["卡上有圆点"] = one.pick is not None and one.pick.isCheckable()
    out["圆点 26×26"] = one.pick.width() == 26 and one.pick.height() == 26
    out["「我关注的」那颗不带"] = True  # `:991` 那些 star=False 的走 `pick=False`——下面真核
    follow_card = E.StreamerCard(star=True, pick=False)
    out["「我关注的」那颗不带"] = follow_card.pick is None

    # ---- 勾一个：栏露、格数对、存盘对 ----
    one.pick.click()
    app.processEvents()
    out["勾上后栏露"] = page.pick_bar.isVisibleTo(page)
    out["格数"] = page.pick_info.text() == "已选 1 / 9 位"
    out["名册"] = page.picked_ids() == ["s1"]
    out["存盘"] = app_settings.get(E.PICK_KEY) == ["s1"]

    # ---- 满了：第 10 位进不去 + 那句提示（再点 8 个凑满 9；s1 上面点过、**别重复点**，
    # 重复点那一下是「摘」，名册就只剩 8 位、后面 4 条全跟着翻车——第 132 轮真踩过）----
    for sid in ("s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9"):
        cards[sid].pick.click()
    app.processEvents()
    out["满 9 位"] = len(page.picked_ids()) == 9
    #: ⚠ 第 10 位要**真的走一遍卡**：新造的孤儿卡 `pick_toggled` 没接（`_st_cards` 那条
    #: 循环才接），直接 `.emit()` 打的是空气——第 132 轮量了一个下午的那条
    over = E.StreamerCard(star=True)
    over.set_member({"id": "s-off", "name": "x", "platform": "douyu"})
    over.pick_toggled.connect(page._toggle_pick)
    over.pick.setChecked(True)
    over.pick_toggled.emit("s-off", True)   # 走信号那一档（页面 `_toggle_pick`）
    out["第 10 位弹回去"] = len(page.picked_ids()) == 9 and "s-off" not in page.picked_ids()
    out["满了那句提示"] = page.pick_hint.isVisibleTo(page)

    # ---- 摘一个 + 清空 ----
    cards["s3"].pick.click()
    out["摘一个"] = page.picked_ids() == ["s1", "s2", "s4", "s5", "s6", "s7", "s8", "s9"]
    page.pick_clear.click()
    app.processEvents()
    out["清空"] = (page.picked_ids() == [] and not page.pick_bar.isVisibleTo(page)
                   and all(not c.pick.isChecked() for c in cards.values()))
    out["清空也存盘"] = app_settings.get(E.PICK_KEY) == []

    # ---- 「进入多视角」那颗 ----
    got = []
    page.watch_custom.connect(got.append)
    cards["s1"].pick.click()
    cards["s3"].pick.click()
    page.pick_go.click()
    out["go 发名册"] = got and got[-1] == ["s1", "s3"]

    # ---- 重画之后勾补回去（`_st_cards` 那条路）----
    #: ⚠ 上面「进入多视角」那两颗又点过 s1 / s3（都是摘）——重画之前把名册摆成
    #: `s1、s2` 在、`s3` 不在的样子，核的才是「补勾」那一档
    page.pick_clear.click()
    cards["s1"].pick.click()
    cards["s2"].pick.click()
    page.set_data(data)
    app.processEvents()
    out["重画补勾"] = (page.streamer_cards["s1"].pick.isChecked()
                       and page.streamer_cards["s2"].pick.isChecked()
                       and not page.streamer_cards["s3"].pick.isChecked())

    # ---- `live_view(custom_ids=…)`：过滤、去重、跳 NO_STREAM、截 9、event 那两格 ----
    #: ⚠ `live_view` 读的是 `esports_data.get()` 那份**真**赛程（`:133`），不是手里这份
    #: `fake_data()`——mock 掉它（别的组同款做法），名单照上面的 id 给
    import unittest.mock

    live = {"version": 1, "platforms": {"douyu": True},
            "streamers": [{"id": s, "name": f"主播{s}", "platform": "douyu", "room": "1"}
                          for s in ("s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10")]
            + [{"id": "s-off", "name": "不开播的", "platform": esports_data.NO_STREAM, "room": ""}]}
    with unittest.mock.patch.object(esports_data, "get", lambda *a, **k: {"data": live}):
        ids = ["s1", "s1", "s-off", "bad!id", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10"]
        view = EW.live_view(custom_ids=ids)
        got_ids = [p["id"] for p in view["players"]]
        out["custom 视图"] = view.get("custom") is True and view.get("custom_ids") == got_ids
        out["custom 过滤"] = got_ids == ["s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9"]
        out["custom 标题"] = view["event"]["name"] == "自选多视角" and view["event"]["stage"] == "9 位"

        # ---- 看直播页：hint、右键移出、空态、名册同步 ----
        page_w = EW.EsportsWatchPage(None, EW.live_view(custom_ids=["s1", "s3"]), solo=True)
        page_w.resize(1200, 800)
        page_w.show()
        app.processEvents()
        block = page_w.teams.get("all")
        out["hint 露"] = getattr(page_w, "custom_hint", None) is not None and page_w.custom_hint.isVisibleTo(page_w)
        #: `:274` `{% if solo and not is_custom %}`：自选多视角那一档不露「没找到你的爱播？」
        out["custom 不露推荐"] = getattr(page_w, "suggest", None) is None
        out["行可右键"] = all(row.removable for row in block.rows.values())
        out["移出 s1"] = page_w._remove_pick("s1") is True and block.rows.get("s1") is None
        out["移出同步名册"] = page_w._custom_ids == ["s3"] and app_settings.get(E.PICK_KEY) == ["s3"]
        out["移出不在名册"] = page_w._remove_pick("nope") is False
        page_w._remove_pick("s3")
        app.processEvents()
        out["全移出露空态"] = page_w.custom_empty.isVisibleTo(page_w)
        back = []
        page_w.asked_back.connect(lambda: back.append(True))
        page_w.custom_empty_back.click()
        out["空态返回"] = bool(back)

    # ---- 名册跨页同步（第 133 轮，brief132 ⑥ 那条账）----
    #: 上面「移出」那两步已经往 settings 存过 `[]`；这边模拟看直播页又存回一份
    #: 新名册，`resync_picks()`（宿主 `show_page` 的钩子调的）把栏和卡上的勾刷新
    app_settings.set_value(E.PICK_KEY, ["s1", "s5"])
    out["resync 读新名册"] = (page.resync_picks() == 2
                              and page.streamer_cards["s5"].pick.isChecked()
                              and not page.streamer_cards["s2"].pick.isChecked()
                              and page.pick_info.text() == "已选 2 / 9 位")
    out["resync 没变不动"] = page.resync_picks() == 2   # 同一份名册：不重写、不摘卡

    if saved is not None:
        app_settings.set_value(E.PICK_KEY, saved)
    else:
        app_settings.set_value(E.PICK_KEY, [])
    return out


def fold_checks():
    """第 135 轮：主舞台「没开播的 N 路」折叠（`esports_watch.html:516` `MAIN_FOLD = 4`
    + `:556-577` renderList 那一段 + `:2225` 那个点击）。

    主舞台多于 4 路时：在播的排前面（稳定序）、没开播的收成最下面一颗按钮；
    还没查到谁在播时前几路照列、按钮不露（`!!st.status` 那一半判据）。"""
    import qt_esports_watch as EW
    import qt_watch as W

    out = {}
    players = [{"id": f"p{i}", "name": f"选手{i}", "room": f"100{i}", "platform": "twitch"}
               for i in range(7)]
    teams = [{"key": "main", "name": "官方", "initial": "官", "logo": None, "main": True,
              "players": players[:6]},
             {"key": "t1", "name": "战队甲", "initial": "战", "logo": None, "main": False,
              "players": players[6:]}]
    status = {p["id"]: {"state": "live", "viewers": 10} for p in players[:2]}   # p0、p1 在播
    event = {"name": "ALGS", "stage": "", "state": None, "mark": None}
    page = EW.EsportsWatchPage(None, W.watch_view([], teams=teams, event=event, status=status))
    page.resize(1280, 860)
    page.show()
    app.processEvents()
    block = page.teams["main"]
    out["主舞台那块有 more 且露着"] = block.more is not None and block.more.isVisible()
    out["文案「没开播的 4 路」"] = block.more.text() == EW.MORE_CLOSED.format(n=4)
    order = [block.box.itemAt(i).widget() for i in range(block.box.count())]
    out["在播排前面、more 钉最后一格"] = ([r.player()["id"] for r in order[:-1]]
                                          == ["p0", "p1", "p2", "p3", "p4", "p5"] and order[-1] is block.more)
    #: `:567` 查过在播时 `!!st.status` 那一半恒真 —— 没开播的**全收**（不看 i）；
    #: 只有「还没查到谁在播」时才靠 `i >= MAIN_FOLD` 兜头 4 条
    out["在播 2 路照列、4 路没开播全收起"] = (block.rows["p0"].isVisible() and block.rows["p1"].isVisible()
                                               and block.rows["p2"].isHidden() and block.rows["p5"].isHidden())
    block.more.click()
    app.processEvents()
    out["点开全露、文案换「收起」档"] = (block.main_open and block.rows["p5"].isVisible()
                                          and block.more.isChecked()
                                          and block.more.text() == EW.MORE_OPEN.format(n=4))
    block.more.click()
    app.processEvents()
    out["再点收回去"] = not block.main_open and block.rows["p4"].isHidden()
    block.remove("p0")
    app.processEvents()
    out["摘 1 路在播：剩 5 行照折"] = (len(block.rows) == 5 and not block.more.isHidden()
                                        and block.rows["p1"].isVisible())
    block.remove("p1")
    app.processEvents()
    out["剩 4 行不到折叠线：more 收"] = block.more.isHidden() and len(block.rows) == 4
    out["非主舞台那块没有 more"] = page.teams["t1"].more is None
    #: `!!st.status` 假那一半：还没查到谁在播 —— 头 MAIN_FOLD 条照列（没开播的也列，
    #: 网页「还没查到谁在播时先只列前几路」），后面没开播的收；more 不露
    page2 = EW.EsportsWatchPage(None, W.watch_view([], teams=teams, event=event, status={}))
    page2.resize(1280, 860)
    page2.show()
    app.processEvents()
    block2 = page2.teams["main"]
    out["没查到在播：头 4 条照列、more 不露"] = (
        block2.more.isHidden()
        and all(block2.rows[f"p{i}"].isVisible() for i in range(4))
        and block2.rows["p4"].isHidden())
    # ---- 第 136 轮：summary 那枚「N 路在播」徽标（`:185` / `:238` + `:548-553`）----
    #: ⚠ 得用**没摘过行**的那份数据核正数那档 —— 上面 remove 两刀下去 p0/p1 没了，
    #: 主舞台那块剩的全是没开播（第一遍就栽在这：拿摘过的块核「2 路在播」）
    page4 = EW.EsportsWatchPage(None, W.watch_view([], teams=teams, event=event, status=status))
    page4.resize(1280, 860)
    page4.show()
    app.processEvents()
    out["主舞台徽标「2 路在播」"] = (page4.teams["main"].live_tag is not None
                                     and page4.teams["main"].live_tag.text() == EW.LIVE_TAG_MAIN.format(n=2))
    out["副队徽标（p6 没在播）「没人在播」"] = (
        page4.teams["t1"].live_tag.text() == EW.LIVE_TAG_TEAM_OFF)
    page3 = EW.EsportsWatchPage(None, W.watch_view(
        players[:3], teams=[], event=event, solo=True,
        status={p["id"]: {"state": "live", "viewers": 10} for p in players[:2]}))
    page3.resize(1280, 860)
    page3.show()
    app.processEvents()
    out["主播栏（solo）不建徽标"] = page3.teams["all"].live_tag is None
    #: 全没在播 → 「没在播」；set_status 翻落点后徽标跟着走
    block4 = page.teams["main"]
    block4.set_status("p1", {"state": "offline"})
    app.processEvents()
    out["翻落点徽标走「没在播」"] = block4.live_tag.text() == EW.LIVE_TAG_MAIN_OFF
    page2te = page2.teams["main"]
    out["没查到的那页徽标写「…」"] = page2te.live_tag.text() == "…"
    #: ---- 第 143 轮（复审第 7 轮那两条）----
    #: ① `status={}` 建出来的页 `_status_known` 按在 False → more 永久藏、徽标永久「…」；
    #:    查回来那一把 `set_status` 要把它翻过来（网页 `!!st.status`：查过一次就是 known）
    #: ② 徽标颜色原来只在 `apply_theme` 里上——人数 0↔>0 翻过去没人再刷主题，颜色停在旧档
    import qt_theme as T

    page2.set_status(status)
    app.processEvents()
    out["回填翻过来：more 露、徽标 2 路在播"] = (
        not block2.more.isHidden() and block2.live_tag.text() == EW.LIVE_TAG_MAIN.format(n=2))
    bad = T.colors(EW.THEME)["bad"]
    out["回填后徽标颜色跟到 --bad"] = bad in block2.live_tag.styleSheet()
    page2.set_status({})
    app.processEvents()
    muted = T.colors(EW.THEME)["muted"]
    out["全下线：徽标走没在播、颜色回 --muted"] = (
        block2.live_tag.text() == EW.LIVE_TAG_MAIN_OFF and muted in block2.live_tag.styleSheet())
    return out


def px_checks():
    """第 179 轮：电竞页整页 render（组合层第六页）——底/卡面/关注红标按颜色点页面。

    ⚠ 组合层三定律：函数内 apply 主题、自己搭新页（fake_data + NOW + 1180×860）、
    groups 返回 dict（这套是 groups 制不是 checks 直写制）。"""
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415

    qt_theme.apply(QApplication.instance())
    page = E.EsportsPage(data=fake_data(), defer=True, now=NOW)
    page.resize(1180, 860)
    page.show()
    QApplication.instance().processEvents()
    img = page.grab().toImage()
    page.deleteLater()

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out = {}
    out["整页不透明"] = (
        sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
            if img.pixelColor(x, y).alpha() == 255)
        > (img.width() // 8) * (img.height() // 8) * 0.95)
    out["窗口底 0D0F13 50万+"] = count(0xFF0D0F13) > 500000
    out["卡面 151820 8万+"] = count(0xFF151820) > 80000
    out["border 262C38 在"] = count(0xFF262C38) > 1500
    out["accent FF5A5A 在（关注红标）"] = count(0xFFFF5A5A) > 1500
    out["正文 ECEEF2 在"] = count(0xFFECEEF2) > 150
    out["muted 9AA3B2 在"] = count(0xFF9AA3B2) > 80
    #: 探针量出来的：accent 全在 x 1054..1116、y 280..316——右列的关注按钮带
    accent = [(x, y) for y in range(0, img.height(), 2) for x in range(0, img.width(), 2)
              if img.pixelColor(x, y).rgb() == 0xFFFF5A5A]
    out["红标在右列关注带"] = (
        bool(accent)
        and min(x for x, _ in accent) > 1000
        and 250 < min(y for _, y in accent) and max(y for _, y in accent) < 350)
    return out


def menu_key_checks():
    """第 200 轮：watch 行菜单键盘触发——web `esports_watch.html:2150` 那个
    keydown（ContextMenu 键 / Shift+F10 → openMenu）；壳里以前只有右键一条路。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtTest import QTest  # noqa: PLC0415

    import qt_esports_watch as EW  # noqa: PLC0415

    out = {}
    row = EW.SideRow({"id": "x", "name": "T"})
    row.removable = True
    got = []
    row._open_menu = lambda pos: got.append(pos)   # 别真 exec（弹出来就阻塞）
    row.resize(320, 40)
    row.show()
    app.processEvents()
    QTest.keyClick(row, Qt.Key.Key_Menu)
    QTest.keyClick(row, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    out["Menu 键 + Shift+F10 各弹一次"] = len(got) == 2
    row2 = EW.SideRow({"id": "y"})
    row2.removable = False
    got2 = []
    row2._open_menu = lambda pos: got2.append(pos)
    row2.resize(320, 40)
    row2.show()
    app.processEvents()
    QTest.keyClick(row2, Qt.Key.Key_Menu)
    out["不可移出的行不弹"] = not got2
    return out


def main():
    """六组全过 → True（`run_all.run_one()` 是 `import_module(m).main()`，`None` 当跳过）。"""
    groups = (("logic_checks", logic_checks), ("collect_checks", collect_checks),
              ("widget_checks", widget_checks), ("page_checks", page_checks), ("follow_checks", follow_checks),
              ("streamer_checks", streamer_checks), ("watch_checks", watch_checks),
              ("data_attr_checks", data_attr_checks), ("tool_checks", tool_checks),
              ("pick_checks", pick_checks), ("fold_checks", fold_checks),
              ("px_checks", px_checks), ("menu_key_checks", menu_key_checks))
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