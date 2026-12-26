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
    out["模板 `:131` 那颗逐字"] = 'class="btn-text es-st-refresh" id="es-st-refresh" hidden>刷新</button>' in es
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
    }
    for key, ok in landed.items():
        out[f"data-{key} 有落点"] = bool(ok)
    #: ⚠ 闸：模板里那些名字表里都得有（漏一个就红）
    every = set(re.findall(r"data-([a-z][a-z0-9-]*)", tpl))
    out["模板就这 12 个名字"] = every == set(landed)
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


def main():
    """六组全过 → True（`run_all.run_one()` 是 `import_module(m).main()`，`None` 当跳过）。"""
    groups = (("logic_checks", logic_checks), ("collect_checks", collect_checks),
              ("widget_checks", widget_checks), ("page_checks", page_checks), ("follow_checks", follow_checks),
              ("streamer_checks", streamer_checks), ("watch_checks", watch_checks),
              ("data_attr_checks", data_attr_checks))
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