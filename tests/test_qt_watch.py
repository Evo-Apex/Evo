# -*- coding: utf-8 -*-
"""看直播那一页的纯逻辑测试（阶段 5 第 43 轮，code/qt_watch.py）。

单独跑：python tests/test_qt_watch.py
三组：pinyin_checks 名单怎么排（拼音首字母那张 GBK 表、排序键、在播在前）
     + state_checks 状态、时间、能不能播、那一行那一栏写什么、多屏格子、提示条、选人和轮询
     + dm_checks 弹幕的设置和三个平台的解包

`esports_watch.html` 那 1499 行 JS 里能脱离 DOM 验的都是纯函数；DOM 那一半（多屏格子的 makeCell /
renderCell、弹幕的飘字层）第 44 轮连播放器一起搬的时候再补。
"""

import pathlib
import sys
import time
import zlib

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


import qt_watch as W  # noqa: E402

NOW = 1_800_000_000.0
REAL = time.time()

BY = {"p1": {"id": "p1", "name": "毛毛", "initial": "毛", "platform": "douyu", "play": True, "embed": True,
             "danmaku": True, "off": False, "platform_name": "斗鱼"},
      "p2": {"id": "p2", "name": "Alpha", "initial": "A", "platform": "bilibili", "play": True, "embed": True,
             "danmaku": True, "off": False, "platform_name": "B站"},
      "p3": {"id": "p3", "name": "巴德", "initial": "巴", "platform": "twitch", "play": True, "embed": False,
             "danmaku": False, "off": False, "platform_name": "Twitch"},
      "p4": {"id": "p4", "name": "四十二", "initial": "四", "platform": "douyu", "play": False, "embed": False,
             "danmaku": False, "off": True, "platform_name": "斗鱼"}}
PLAT = {"douyu": True, "bilibili": True, "twitch": True}
LOGIN = {"bilibili": {"start": "/a"}, "douyu": {"window": True, "state": "/b"}}
ST = {"p1": {"state": "live", "since": NOW - 8_000, "avatar": "https://x/a.png", "unreachable": False},
      "p2": {"state": "live", "since": NOW - 300, "unreachable": False},
      "p3": {"state": "live", "since": 0, "unreachable": True}}
IDS = ["p1", "p2", "p3", "p4"]

_good = 0
_total = 0


def ck(name, got, want):
    """一条检查。"""
    global _good, _total
    _total += 1
    if got == want:
        _good += 1
        return True
    print(f"  ❌ {name}: {got!r} 期望 {want!r}")
    return False


def reset():
    """每组开头清一下计数（ck 那两个是模块级的累计数）。"""
    global _good, _total
    _good = _total = 0


def report():
    return f"{_good} / {_total} 通过"


def pinyin_checks():
    reset()
    for ch, want in (("吧", "b"), ("在", "z"), ("长", "c"), ("毛", "m"), ("说", "s"), ("央", "y"), ("A", ""),
                     ("1", "")):
        ck(f"pinyin {ch} = {want}", W.pinyin_initial(ch), want)
    ck("23 个代表字都认得出", all(W.pinyin_initial(sample) == letter for letter, sample in W.ZH_SAMPLES), True)
    ck("23 段边界递增", [cut for cut, _letter in W.GB_CUTS], sorted(cut for cut, _ in W.GB_CUTS))
    ck("23 个字母", len(W.GB_CUTS), 23)
    ck("sort_key 汉字", W.sort_key("毛毛"), "0mm")
    ck("sort_key 字母", W.sort_key("Alpha"), "0alpha")
    ck("sort_key 数字", W.sort_key("42号"), "142h")  # 号 = hào
    ck("sort_key 符号", W.sort_key("·x"), "1·x")  # 模板 334 只把汉字换首字母，别的原样
    ck("sort_key 空", W.sort_key(""), "1")
    ck("by_name 毛 Alpha", W.by_name("毛毛", "Alpha"), 1)  # 0mm > 0alpha
    ck("by_name 一样", W.by_name("毛毛", "毛毛"), 0)
    ck("by_name 同键比后面", W.by_name("毛毛", "毛豆"), 1)  # 0mm > 0md
    ck("name_of", W.name_of(BY, "p1"), "毛毛")
    ck("name_of 没有", W.name_of(BY, "zz"), "")
    ck("sort_rows 在播在前", W.sort_rows(IDS, BY, lambda i: W.is_live(ST, i)), [1, 2, 0, 3])  # Alpha 巴德 毛毛 四十二
    ck("sort_rows 都没在播", W.sort_rows(IDS, BY, lambda i: False), [1, 2, 0, 3])  # Alpha 巴德 毛毛 四十二
    ck("sort_rows 稳定", W.sort_rows(["p1"], BY, lambda i: False), [0])
    ck("sort_rows 空", W.sort_rows([], {}, lambda i: False), [])
    ck("sort_rows order 参数", W.sort_rows(["p1", "p2"], BY, lambda i: False, order=[9, 1]) is not None, True)
    ck("MAIN_FOLD", W.MAIN_FOLD, 4)
    ck("MAIN_MAX", W.MAIN_MAX, 24)
    ck("STATUS_SECONDS", W.STATUS_SECONDS, 60_000)
    ck("GRID_LABELS", W.GRID_LABELS, ("单屏", "双屏", "三屏", "四屏", "四宫格"))
    return report()


def state_checks():
    reset()
    ck("minutes", W.minutes(NOW - 8_000, NOW), 133)
    ck("minutes None", W.minutes(None, NOW), None)
    ck("minutes 0", W.minutes(0, NOW), None)
    ck("minutes 负的", W.minutes(NOW + 100, NOW), 0)
    ck("clock", W.clock(NOW - 8_000, NOW), "2:13")
    ck("clock 时", W.clock(NOW - 8_000_000, NOW), "2222:13")
    ck("clock 无", W.clock(None, NOW), "在播")
    ck("spoken 长", W.spoken(NOW - 8_000, NOW), "开播 2 小时 13 分")
    ck("spoken 短", W.spoken(NOW - 1_800, NOW), "开播 30 分")
    ck("spoken 无", W.spoken(None, NOW), "在播")
    ck("can_embed", W.can_embed(BY["p1"], ST, PLAT), True)
    ck("can_embed 关", W.can_embed(BY["p1"], ST, {"douyu": False}), False)
    ck("can_embed 没有", W.can_embed(BY["p4"], ST, PLAT), False)
    ck("optional_login 斗鱼", W.optional_login("douyu", LOGIN), True)
    ck("optional_login B站", W.optional_login("bilibili", LOGIN), False)
    ck("optional_login 没有", W.optional_login("twitch", LOGIN), False)
    ck("can_play 斗鱼", W.can_play(BY["p1"], ST, PLAT, {}, {}, LOGIN), True)
    ck("can_play B站没登录", W.can_play(BY["p2"], ST, PLAT, {}, {}, LOGIN), False)
    ck("can_play B站登录了", W.can_play(BY["p2"], ST, PLAT, {}, {"bilibili": {"logged_in": True}}, LOGIN), True)
    ck("can_play 播砸", W.can_play(BY["p1"], ST, PLAT, {"p1": True}, {}, LOGIN), False)
    ck("can_play 平台关", W.can_play(BY["p1"], ST, {"douyu": False}, {}, {}, LOGIN), False)
    ck("can_play 不播", W.can_play(BY["p4"], ST, PLAT, {}, {}, LOGIN), False)
    ck("can_play 没登录表", W.can_play(BY["p2"], ST, PLAT, {}, {}, {}), True)
    ck("is_live", W.is_live(ST, "p1"), True)
    ck("is_live 没", W.is_live(ST, "p4"), False)
    ck("is_live 空", W.is_live(None, "p1"), False)
    ck("info_of", W.info_of(ST, "p1")["state"], "live")
    ck("info_of 没有", W.info_of(ST, "zz"), None)
    ck("time_text 在播", W.time_text(BY["p1"], ST, "p1", ST, NOW), "2:13")
    ck("time_text off", W.time_text(BY["p4"], ST, "p4", ST, NOW), "斗鱼")
    ck("time_text 不知道多久", W.time_text(BY["p3"], ST, "p3", ST, NOW), "在播")  # since=0 → minutes 回 None
    ck("time_text 未开播", W.time_text(BY["p4"], ST, "p4", {"p4": {"state": "ok"}}, NOW), "斗鱼")
    ck("time_text 没查到档", W.time_text(dict(BY["p4"], off=False), {"p4": {"state": "error"}}, "p4", {"p4": 1},
                                    NOW), "没查到")
    ck("time_text 连不上档", W.time_text(dict(BY["p4"], off=False),
                                     {"p4": {"state": "x", "unreachable": True}}, "p4", {"p4": 1}, NOW), "连不上")
    ck("time_text 还没问", W.time_text(BY["p1"], ST, "p1", None, NOW), "…")
    ck("time_tip 在播", W.time_tip(BY["p1"], dict(ST, p1=dict(ST["p1"], since=REAL - 8_000)), "p1"),
       "开播 2 小时 13 分")
    ck("time_tip 连不上", W.time_tip(BY["p3"], dict(ST, p3=dict(ST["p3"], state="error", unreachable=True)), "p3"),
       "Twitch 在国内要能访问国外网站")
    ck("time_tip 未开播", W.time_tip(BY["p4"], {"p4": {"state": "ok"}}, "p4"), "")
    ck("time_tip off", W.time_tip(BY["p4"], ST, "p4"), "")
    ck("team_live_text 3", W.team_live_text(3), "● 3 人在播")
    ck("team_live_text 主", W.team_live_text(3, main=True), "● 3 路在播")
    ck("team_live_text 0", W.team_live_text(0), "没人在播")
    ck("team_live_text 0 主", W.team_live_text(0, main=True), "没在播")
    ck("team_live_text 没问", W.team_live_text(3, status=False), "…")
    ck("count_text", W.count_text(3, 24, ST), "在播 3 / 24")
    ck("count_text 正在", W.count_text(0, 24), "正在看谁在播…")
    ck("count_text 没查到", W.count_text(0, 24, failed=True), "没查到谁在播")
    ck("count_aria", W.count_aria(3, 24), "在播 3 位，共 24 位")
    ck("more_text", W.more_text(5), "没开播的 5 路")
    ck("more_text 开", W.more_text(5, True), "收起没开播的 5 路")
    ck("none_text", W.none_text(shown=0), "现在没有队伍在播。")
    ck("none_text solo", W.none_text(solo=True), "现在没有主播在播。")
    ck("none_text 有", W.none_text(shown=3), "")
    ck("down_text", W.down_text(list(BY.values()), ST), "连不上 Twitch：在国内要能访问国外网站")
    ck("down_text 代理", W.down_text(list(BY.values()), ST, {"enabled": True, "valid": True, "display": "127.0.0.1:7890"}),
       "直播代理不可用（127.0.0.1:7890），连不上 Twitch，请检查代理软件或在设置 → 电竞修改代理")
    ck("down_text 代理空", W.down_text(list(BY.values()), ST, {"enabled": True, "valid": False}),
       "已开启直播独立代理但未填写有效地址，无法连接 Twitch，请到设置 → 电竞填写代理地址")
    ck("down_text 没有", W.down_text([BY["p1"]], ST), "")
    ck("state_of_player play", W.state_of_player(BY["p1"], ST, PLAT, {}, {}, LOGIN), "play")
    ck("state_of_player embed", W.state_of_player(BY["p2"], ST, PLAT, {}, {}, LOGIN), "embed")
    ck("state_of_player off", W.state_of_player(BY["p4"], ST, PLAT, {}, {}, LOGIN), "off")
    ck("is_multi", (W.is_multi(2), W.is_multi(1)), (True, False))
    ck("has_big 3", W.has_big(3), True)
    ck("has_big 四宫格", W.has_big(4, grid=True), False)
    ck("has_big 四屏", W.has_big(4), True)
    ck("free_slot", W.free_slot({0: "p1", 1: None}, 2), 1)
    ck("free_slot 全占", W.free_slot({0: "p1", 1: "p2"}, 2), 0)
    ck("note_focus", W.note_focus([1, 2], 0), [0, 1, 2])
    ck("note_focus 只留4", W.note_focus([1, 2, 3, 4], 0), [0, 1, 2, 3])
    ck("set_layout 少", W.set_layout({0: "p1", 1: "p2"}, 1)["slots"], {0: "p1"})
    ck("set_layout 多", len(W.set_layout({0: "p1"}, 3)["slots"]), 3)
    ck("layout_text", W.layout_text(4, True), "四宫格")
    ck("layout_text 3", W.layout_text(3), "三屏")
    ck("grid_text", W.grid_text(4, True), "四格一样大（2×2）")
    ck("grid_text 不是", W.grid_text(4), "")
    ck("cell_css", W.cell_css(0, focus=0, live=True), "watch-cell is-focus is-live")
    ck("cell_css 空", W.cell_css(2), "watch-cell")
    ck("apply_audio", W.apply_audio({0: "p1", 1: "p2"}, 0), {0: True, 1: False})
    ck("apply_audio 静音", W.apply_audio_muted({0: "p1"}, 1), {0: True})
    ck("cell_label", W.cell_label(BY["p1"], "12345"), "斗鱼 12345")
    ck("cell_label 没房间", W.cell_label(BY["p1"]), "斗鱼")
    ck("fail_text", W.fail_text("房间没了"), "Evo 的播放器没播成，退回官方播放器（最高 720p）。房间没了")
    ck("fail_text 空", W.fail_text(), "Evo 的播放器没播成，退回官方播放器（最高 720p）。")
    ck("embed_text", W.embed_text("B站").startswith("B站不登录最高 720p"), True)
    ck("embed_text 默认", W.embed_text().startswith("B站不登录"), True)
    ck("embed_text 登录了", W.embed_text("B站", True).startswith("B站："), True)
    ck("apex_text", W.apex_text(True), "Apex 正在运行。看直播会占用显卡，可能让游戏掉帧。")
    ck("apex_text 关", W.apex_text(True, closed=True), "")
    ck("apex_text 没跑", W.apex_text(False), "")
    ck("side_toggle_text", W.side_toggle_text(True), "收起右边的队伍栏")
    ck("side_toggle_text 展开", W.side_toggle_text(False, "主播栏"), "展开右边的主播栏")
    ck("side_open", W.side_open("0"), False)
    ck("side_open 1", W.side_open("1"), True)
    ck("side_open 默认", W.side_open(None), True)
    ck("auto_pick", W.auto_pick(list(BY.values()), ST, PLAT, {}, {}, LOGIN), "p1")
    ck("auto_pick 没在播", W.auto_pick(list(BY.values()), {}, PLAT, {}, {}, LOGIN), None)
    ck("auto_pick 空", W.auto_pick([], {}, PLAT, {}, {}, LOGIN), None)
    got = W.select_into({0: "p1", 1: "p2"}, 0, "p2")
    ck("select_into 挪", (got["focus"], got["moved"]), (1, True))
    ck("select_into 空", W.select_into({0: None}, 0, "p3")["slots"], {0: "p3"})
    ck("select_into 清 closed", W.select_into({0: "p1"}, 0, "p2")["closed"], False)
    ck("tick_due", W.tick_due(0, now=NOW), True)
    ck("tick_due 刚问", W.tick_due(NOW, now=NOW), False)
    ck("tick_due 看不见", W.tick_due(0, now=NOW, visible=False), False)
    ck("tick_due 第一次", W.tick_due(None, now=NOW), True)
    ck("store_key", W.store_key(W.QUALITY_STORE, "douyu"), "evo-watch-q-douyu")
    got = W.watch_view(list(BY.values()), solo=True)
    ck("watch_view solo", (got["noun"], got["layout"], got["slots"], len(got["players"])), ("主播", 1, {0: None}, 4))
    ck("watch_view 赛事", W.watch_view(list(BY.values()))["noun"], "选手")
    ck("watch_view by_id", W.watch_view(list(BY.values()))["by_id"]["p1"]["name"], "毛毛")
    return report()


def dm_checks():
    reset()
    ck("dm_defaults", W.dm_defaults(), {"opacity": 100, "size": 100, "speed": 3, "area": 2})
    ck("dm_clamp 超", W.dm_clamp("opacity", 999), 100)
    ck("dm_clamp 认不出", W.dm_clamp("opacity", "x"), 100)
    ck("dm_clamp 对", W.dm_clamp("speed", 5), 5)
    ck("dm_clamp 没这个", W.dm_clamp("zz", 1), None)
    ck("dm_value speed", W.dm_value("speed", 3), "适中")
    ck("dm_value area", W.dm_value("area", 4), "满屏")
    ck("dm_value 别的", W.dm_value("size", 120), "120%")
    ck("dm_opacity", W.dm_opacity(75), 0.75)
    ck("dm_opacity 超", W.dm_opacity(200), 1.0)
    ck("dm_speed_ms", (W.dm_speed_ms(1), W.dm_speed_ms(5)), (14000, 5000))
    ck("dm_area_pct", W.dm_area_pct(2), 50)
    ck("danmaku_on", W.danmaku_on(None), True)
    ck("danmaku_on 关", W.danmaku_on("0"), False)
    ck("danmaku_on 减少", W.danmaku_on(None, calm=True), False)
    ck("danmaku_text", (W.danmaku_text(False), W.danmaku_text(True)), ("打开弹幕", "关掉弹幕"))
    ck("shoot_lane", W.shoot_lane([("a", 1.0)], now=2.0, width=0.5), 0)
    ck("shoot_lane 占着", W.shoot_lane([("a", 2.0)], now=2.1, width=0.5), None)
    ck("lanes_free", W.lanes_free([("a", 1.0), ("", 0)]), [1])
    ck("douyu_value", W.douyu_value("a@Sb@c"), "a/b@c")
    ck("douyu_value 空", W.douyu_value(None), "")
    ck("douyu_packets", len(W.douyu_packets("type=dmscore@type=chat")), 2)
    ck("douyu_packets 空", W.douyu_packets(""), [])
    # 整串先转再分包：@S → / 、@A → @，转完是 "type=dmscore@//@/x=1" → 按 @ 分最后一块是 x=1
    ck("douyu_packets 转义", W.douyu_packets("type=dmscore@/@S@A/x=1")[-1]["x"], "1")
    ck("douyu_packets 转义顺序", W.douyu_value("type=dmscore@/@S@A/x=1"), "type=dmscore@//@/x=1")
    ck("douyu_color", W.douyu_color(3), "#7AC84B")
    ck("douyu_color 兜底", W.douyu_color(99), "#FF5A5A")
    ck("bili_frames 空", W.bili_frames(b""), [])
    ck("bili_frames 坏", W.bili_frames(b"xxxx"), [])
    body = b"[0,1,25,1,1,0,0,'hi']@@@0,0,5,0,0,1,1,0,0"
    frame = (W.BILI_MAGIC.to_bytes(4, "big") + len(zlib.compress(body)).to_bytes(4, "big") + zlib.compress(body))
    ck("bili_frames 一帧", len(W.bili_frames(frame)), 1)
    ck("twitch_lines", W.twitch_lines("PING x\r\nUSERNOTICE y"), ["USERNOTICE y"])
    ck("twitch_lines 空", W.twitch_lines(""), [])
    ck("twitch_color 标签", W.twitch_color({"color": "#0f0"}), "#0f0")
    ck("twitch_color 昵称", W.twitch_color({}, "abc") in W.TWITCH_COLORS, True)
    return report()


def main():
    good = 0
    total = 0
    for name, func in (("pinyin_checks", pinyin_checks), ("state_checks", state_checks), ("dm_checks", dm_checks)):
        print(f"[{name}]")
        func()  # ck 那两个是模块级累计数，跑完一组直接读，不从字符串里抠
        print(f"  {_good} 条里过了 {_good} 条" if _good == _total else f"  ❌ {_good} / {_total}")
        good += _good
        total += _total
    print(good, "/", total, "通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)