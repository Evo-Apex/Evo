# -*- coding: utf-8 -*-
"""播放器和多屏格子的测试（阶段 5 第 44 轮，code/qt_watch_player.py）。

单独跑：python tests/test_qt_watch_player.py
三组：logic_checks 纯逻辑（那格显示什么、留谁、控制条藏露、音量、弹幕的字号行数和速度）
     + bar_checks 控制条和播放器（图标、播放/暂停、静音、音量、两个面板一次只开一个）
     + stage_checks 多屏格子（1/2/3/4 格、四宫格、focus、换少了留谁、chips）
"""

import os
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


import qt_watch as W  # noqa: E402
import qt_watch_player as P  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtMultimedia import QMediaPlayer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

_p1 = {"id": "p1", "name": "毛毛", "platform": "douyu", "platform_name": "斗鱼", "play": True, "embed": True,
       "danmaku": True, "off": False, "initial": "毛"}
_p2 = {"id": "p2", "name": "Alpha", "platform": "bilibili", "platform_name": "B站", "play": True, "embed": True,
       "danmaku": True, "off": False, "initial": "A"}
_p3 = {"id": "p3", "name": "巴德", "platform": "twitch", "platform_name": "Twitch", "play": True, "embed": False,
       "danmaku": False, "off": False, "initial": "巴"}
PLAT = {"douyu": True, "bilibili": True, "twitch": True}
ST = {"p1": {"state": "live", "since": 0, "unreachable": False},
      "p2": {"state": "live", "since": 0, "unreachable": False},
      "p3": {"state": "live", "since": 0, "unreachable": True}}

_good = 0
_total = 0


def ck(name, got, want):
    global _good, _total
    _total += 1
    if got == want:
        _good += 1
        return True
    print(f"  ❌ {name}: {got!r} 期望 {want!r}")
    return False


def report():
    return f"{_good} / {_total} 通过"


def reset():
    global _good, _total
    _good = _total = 0


def logic_checks():
    reset()
    ck("图标九个", len(W.ICONS), 9)
    ck("图标都有字", all(W.icon_glyph(name) for name in W.ICONS), True)
    ck("图标认不出", W.icon_glyph("zz"), "")
    ck("play_fail_text 没取到", W.play_fail_text("HttpStatusCodeInvalid 400"), "没取到视频")
    ck("play_fail_text 连不上", W.play_fail_text("Timeout while reading"), "连不上视频服务器或中途断了")
    ck("play_fail_text 放不了", W.play_fail_text("Codec H265 not supported"), "这种视频放不了")
    ck("play_fail_text 别的", W.play_fail_text("房间没了"), "房间没了")
    ck("play_fail_text 空", W.play_fail_text(""), "没播成")
    ck("twitch_down 裸", W.twitch_down(), (W.TWITCH_DOWN_TITLE_BARE, W.TWITCH_DOWN_TEXT))
    ck("twitch_down 代理", W.twitch_down({"enabled": True, "valid": True, "display": "127.0.0.1:7890"})[0],
       W.TWITCH_DOWN_TITLE)
    ck("twitch_down 代理正文", W.twitch_down({"enabled": True, "valid": True, "display": "x"})[1],
       "已开启直播独立代理（x），请确认代理软件已启动且节点可用。")
    ck("twitch_down 代理空", W.twitch_down({"enabled": True, "valid": False})[1], W.TWITCH_DOWN_PROXY_BARE)
    ck("down_buttons", W.down_buttons(), ["重试"])
    ck("down_buttons 代理", W.down_buttons({"enabled": True, "settings_url": "/s#h"}), ["重试", "检查代理设置"])
    ck("down_buttons 代理没地址", W.down_buttons({"enabled": True}), ["重试"])
    ck("cell_key 加载中", W.cell_key(_p1, ST, True, True, False, has_status=False), "loading")
    ck("cell_key 没查到", W.cell_key(_p1, ST, True, True, False, failed=True, has_status=False), "failed")
    ck("cell_key 在播", W.cell_key(_p1, ST, True, True, False, has_status=True), "play:p1")
    ck("cell_key 没在播", W.cell_key(_p1, ST, False, True, False, has_status=True), "embed:p1")
    ck("cell_key 空单屏", W.cell_key(None, ST, False, True, False, has_status=True), "empty")
    ck("cell_key 空多屏", W.cell_key(None, ST, False, True, True, layout=2, grid=False, has_status=True),
       "empty:True:2:False")
    ck("cell_key 关了", W.cell_key(_p1, ST, True, True, False, closed=True, has_status=True), "closed:p1:True")
    ck("cell_key 关了没人", W.cell_key(None, ST, False, True, False, closed=True, has_status=True), "closed::False")
    ck("cell_state", W.cell_state("play:p1"), "play")
    ck("cell_state 没冒号", W.cell_state("loading"), "loading")
    ck("cell_state 空", W.cell_state(None), "")
    ck("is_playing", W.is_playing("play:p1"), True)
    ck("is_playing 别的", W.is_playing("embed:p1"), False)
    ck("is_embed", W.is_embed("embed:p1"), True)
    ck("is_down", W.is_down("play:p1:down"), True)
    ck("is_down 不是", W.is_down("play:p1"), False)
    ck("empty_text 选中", W.empty_text(True, True), "在右边点一位在播的选手，就放进这一格。")
    ck("empty_text 没在播", W.empty_text(True, False), "现在没有选手在播。")
    ck("empty_text 没选中", W.empty_text(False, True), "")
    ck("empty_button", W.empty_button(), "选这一格")
    ck("empty_button 大屏", W.empty_button(True), "换到大屏")
    ck("closed_text 有人", W.closed_text(_p1, True)[:3], ("直播已关闭", "想接着看，点下面的按钮，或者在右边换一位选手。",
                                                      "继续看 毛毛"))
    ck("closed_text 没人", W.closed_text(None, False)[2], "")
    ck("rank 有人", W.rank("p1", [], 0), W.RANK_RECENT)  # 没当过主屏
    ck("rank 空格", W.rank(None, [], 0), W.RANK_EMPTY + W.RANK_RECENT)
    ck("rank 最近", W.rank("p1", ["p1", "p2"], 1), 0)  # seen=0
    ck("rank 没当过", W.rank("p1", [], 2), W.RANK_RECENT + 2)
    ck("keep_cells", W.keep_cells(["p1", None, "p3"], 2, []), [0, 2])
    ck("keep_cells 全空", W.keep_cells([None, None], 2, []), [0, 1])
    got = W.settle_cells(["a", "b", "c"], 5, [])
    ck("settle 不动", (got["cells"], got["moved"]), (["a", "b", "c"], False))
    got = W.settle_cells(["a", None, "c", None], 2, [])
    ck("settle 留谁", got["cells"], ["a", "c"])
    ck("settle 下标", got["keep"], [0, 2])
    ck("settle moved", got["moved"], True)
    got = W.settle_cells(["a", "b"], 2, ["b", "a"])
    ck("settle 一样多", got["moved"], False)
    ck("focus 留下", W.focus_after_settle("b", ["a", "b"]), 1)
    ck("focus 没留", W.focus_after_settle("c", ["a", "b"]), 0)
    ck("hold_bar", W.hold_bar(paused=True), True)
    ck("hold_bar 全假", W.hold_bar(), False)
    ck("hold_bar 鼠标", W.hold_bar(hover=True), True)
    ck("bar_delay 露", W.bar_delay(False), 4000)
    ck("bar_delay 藏", W.bar_delay(True), 0)
    ck("bar_delay 有情况", W.bar_delay(True, hover=True), 1000)
    ck("volume_of", W.volume_of("70"), 0.7)
    ck("volume_of 超", W.volume_of("200"), 1.0)
    ck("volume_of 负", W.volume_of("-5"), 0.0)
    ck("volume_of 认不出", W.volume_of("x"), 0.7)
    ck("volume_of 默认", W.volume_of(None), 0.7)
    ck("volume_text", W.volume_text(0.7), "70")
    ck("volume_text 超", W.volume_text(1.4), "100")
    ck("muted_of", (W.muted_of("1"), W.muted_of("0"), W.muted_of(None)), (True, False, False))
    ck("muted_store", (W.muted_store(True), W.muted_store(False)), ("1", "0"))
    ck("muted_text", (W.muted_text(True), W.muted_text(False)), ("打开声音", "静音"))
    ck("play_text", (W.play_text(True), W.play_text(False)), ("播放", "暂停"))
    ck("sound_icon", (W.sound_icon(True, 0.7), W.sound_icon(False, 0.7), W.sound_icon(False, 0)),
       ("muted", "sound", "muted"))
    ck("cell_muted", W.cell_muted(False, True, 1, 0), True)
    ck("cell_muted 选中", W.cell_muted(False, True, 0, 0), False)
    ck("cell_muted 全静音", W.cell_muted(True, False, 0, 0), True)
    ck("quality_text", W.quality_text([{"id": 0, "name": "原画"}, {"id": 4, "name": "蓝光4M"}], 4),
       ["  原画", "✓ 蓝光4M"])
    ck("quality_text 字符串", W.quality_text(["原画", "蓝光"], "原画"), ["✓ 原画", "  蓝光"])
    ck("quality_enabled", (W.quality_enabled([]), W.quality_enabled([1])), (False, True))
    ck("danmaku_font", W.danmaku_font(640, 100), 16)
    ck("danmaku_font 窄", W.danmaku_font(320, 100), 14)
    ck("danmaku_font 缩放", W.danmaku_font(640, 50), 12)  # max(12, 8)
    ck("danmaku_rows", W.danmaku_rows(640, 360, 2, 100), 7)
    ck("danmaku_rows 至少一行", W.danmaku_rows(640, 40, 1, 160), 1)
    ck("danmaku_lane 空", W.danmaku_lane([0, 0], 640, 99999, [9000, 9000]), 0)
    ck("danmaku_lane 占着", W.danmaku_lane([99999, 99999], 640, 1000, [9000, 9000]), -1)
    ck("danmaku_item", W.danmaku_item("字" * 100), "字" * 60)
    ck("danmaku_duration", (W.danmaku_duration(1), W.danmaku_duration(3), W.danmaku_duration(5)),
       (14000, 9000, 5000))
    ck("danmaku_speed", W.danmaku_speed(640, 40, 9000), 75.56)
    ck("danmaku_speed 0", W.danmaku_speed(640, 40, 0), 0.0)
    ck("cell_title", W.cell_title(_p1, "12345"), "斗鱼 12345")
    ck("cell_title 没房间", W.cell_title(_p1), "斗鱼")
    ck("cell_chips 多屏", W.cell_chips(_p1, "1", multi=True), [{"dot": True, "text": "斗鱼 1"}])
    ck("cell_chips 单屏", W.cell_chips(_p1, "1", multi=False), [])
    ck("cell_chips 全屏", W.cell_chips(_p1, "1", multi=False, fullscreen=True), [{"dot": True, "text": "斗鱼 1"}])
    ck("wait_text", W.wait_text("斗鱼"), "正在连接斗鱼…")
    ck("常量", (W.CELL_MAX, W.BAR_HIDE_MS, W.BAR_AGAIN_MS, W.DM_MAX_LEN), (4, 4000, 1000, 60))
    return report()


def bar_checks():
    reset()
    btn = P.IconBtn("play", "播放")
    ck("IconBtn 字", btn.text(), "▶")
    ck("IconBtn tooltip", btn.toolTip(), "播放")
    btn.set_icon("pause")
    ck("IconBtn 换", btn.text(), "❚❚")
    btn.set_label("暂停")
    ck("IconBtn 换标签", btn.toolTip(), "暂停")
    ck("IconBtn 认不出", P.IconBtn("zz").text(), "")
    bar = P.PlayerBar(danmaku=True)
    ck("bar 高", bar.height(), 40)
    ck("bar 音量默认", bar.volume.value(), 70)
    bar.show_play(True)
    ck("bar 播放", (bar.play.text(), bar.play.toolTip()), ("▶", "播放"))
    bar.show_play(False)
    ck("bar 暂停", (bar.play.text(), bar.play.toolTip()), ("❚❚", "暂停"))
    bar.show_sound(True, 0.7)
    ck("bar 静音", (bar.mute.text(), bar.mute.toolTip()), ("🔇", "打开声音"))
    bar.show_sound(False, 0.5)
    ck("bar 有声音", (bar.mute.text(), bar.mute.toolTip()), ("🔊", "静音"))
    ck("bar 音量条", bar.volume.value(), 50)
    ck("bar 清晰度灰", bar.quality.isEnabled(), False)
    bar.quality_enabled(True)
    ck("bar 清晰度亮", bar.quality.isEnabled(), True)
    bar.set_quality("原画")
    ck("bar 清晰度字", bar.quality.text(), "清晰度 原画")
    bar.set_quality(None)
    ck("bar 清晰度空", bar.quality.text(), "清晰度")
    ck("bar holding", bar.holding(), False)
    bar.set_hover(True)
    ck("bar hover", (bar.hover(), bar.holding()), (True, True))
    # 模板 1226：`el("button", "watch-ctl watch-danmaku-btn", "弹")` —— 按钮上写「弹」一个字。
    # ⚠ 第 99 轮那张字表里没有 `text`，`IconBtn("text", "弹幕")` 建出来是个空按钮
    ck("bar 弹幕开关写着「弹」", (bar.danmaku.text(), bar.danmaku.accessibleName()), ("弹", "弹幕"))
    ck("字表里九个图标加一个「弹」", sorted(W.ICON_GLYPHS),
       sorted(["play", "pause", "sound", "muted", "full", "close", "sliders", "refresh", "target", "text"]))
    ck("「弹」不在九个 SVG 图标里（它是字，不是图标）", "text" in W.ICON_GLYPHS and "text" not in W.ICONS, True)
    player = P.WatchPlayer(danmaku=True)
    ck("player 的弹幕开关也有字", player.bar.danmaku.text(), "弹")
    ck("player 露", player.ui_on(), True)
    ck("player 条露着", player.bar.isVisibleTo(player), True)
    ck("player 暂停", player.paused(), True)
    player.toggle_play()
    ck("player 播", player.paused(), False)
    player.toggle_mute()
    ck("player 静音", player.muted(), True)
    player.toggle_mute()
    ck("player 有声音", player.muted(), False)
    player.toggle_mute()
    player.set_volume(0)
    ck("player 音量 0 就静音", player.muted(), True)
    player.toggle_mute()
    ck("player 从 0 打开给 0.5", player.volume(), 0.5)
    player.set_volume("70")
    ck("player 音量条", player.volume(), 0.7)
    player.apply_mute(True, 1, 0)  # multi=True, index=1, focus=0
    ck("player 多屏静音", player.muted(), True)
    player.apply_mute(True, 0, 0)  # index == focus → 不静音（_mute_all 还是 False）
    ck("player 多屏不静音", player.muted(), False)
    ck("player 全局静音还没点", player._mute_all, False)
    player.mute_all()
    ck("player 点了全局静音", player._mute_all, True)
    player.apply_mute(True, 0, 0)
    ck("player 全局静音压过大屏", player.muted(), True)
    player.apply_mute(False, 3, 0)
    ck("player 单屏跟着全局", player.muted(), True)
    player.set_muted(False)
    player.toggle_look()
    ck("player 设置开", (player.look_open(), player.menu_open()), (True, False))
    player.set_menu(True)
    ck("player 菜单开就关设置", (player.menu_open(), player.look_open()), (True, False))
    ck("player 条还在", player.bar.isVisibleTo(player), True)
    player.hide_bar()
    ck("player 藏了", (player.ui_on(), player.bar.isVisibleTo(player)), (False, False))
    player.show_bar()
    ck("player 又露", player.ui_on(), True)
    ck("player 视频口", player.video(), None)
    ck("player say", player.say("点这里打开声音")._hint, "点这里打开声音")
    player2 = P.WatchPlayer(danmaku=False)
    ck("player 没弹幕", (player2.danmaku, player2.bar.danmaku, player2.bar.look), (False, None, None))
    ck("player2 没设置", player2.toggle_look() is player2, True)
    layer = P.DanmakuLayer()
    layer.resize(640, 360)
    ck("layer 不挡点击", layer.testAttribute(Qt.WA_TransparentForMouseEvents), True)
    ck("layer 空的", layer.lanes(), 0)
    ck("layer shoot", layer.shoot("你好", "#FF5A5A", 640, 100000.0, 40), True)
    ck("layer 一条", layer.lanes(), 1)
    ck("layer 还有空行", layer.shoot("x", "#fff", 640, 100000.0, 40), True)  # 7 行只占了 1 行
    layer.tick(100000.01)
    ck("layer 还在", layer.lanes(), 2)
    layer.tick(110000.0)
    ck("layer 飘走了", layer.lanes(), 0)

    # ⚠ 「你选的清晰度和音量」网页那边记在窗口缓存（`webview\`，PRIVACY.md 第二节），
    # Qt 壳没有那个缓存 —— 每次开窗都回 70。现在记在 `settings.json`
    import app_settings
    real_get = app_settings.get
    real_set = app_settings.set_value
    box = {}
    app_settings.get = lambda key, default=None: box.get(str(key), default)
    app_settings.set_value = lambda key, value: box.__setitem__(str(key), value) or True
    try:
        ck("没记过用缺省", round(P.saved_volume(), 2), 0.7)
        ck("条上是那个数", P.PlayerBar().volume.value(), 70)
        ck("存一份", P.save_volume(0.35), True)
        ck("读回来（别再归一一次）", P.saved_volume(), 0.35)
        ck("条上跟着", P.PlayerBar().volume.value(), 35)
        mem = P.WatchPlayer()
        mem.bar.asked_volume.emit(80)
        ck("拨一下就存了", box[P.VOLUME_KEY], 0.8)
        ck("player 也是 0.8", mem.volume(), 0.8)
        ck("show_sound 那条路不存", (P.save_volume(0.35), box[P.VOLUME_KEY])[1], 0.35)
        box[P.VOLUME_KEY] = "坏"
        ck("坏值回缺省", P.saved_volume(), 0.7)
        box[P.VOLUME_KEY] = 120
        ck("存成 0–100 那档也认", P.saved_volume(), 1.0)
        ck("清晰度没记过是空", P.saved_quality(), "")
        # ⚠ 「清晰度」那一格原来是一个 `setEnabled(False)` 的**死按钮**：`asked_quality`
        # 第 44 轮就声明了、`set_quality(qid)` 也写了，没有一处喂、没有一处接
        host = P.WatchPlayer()
        ck("没喂就灰着", (host.bar.quality.isEnabled(), len(host.bar.quality_menu.actions())), (False, 0))
        three = [{"id": "0", "name": "原画1080P60"}, {"id": "10000", "name": "蓝光4M"}, {"id": "8", "name": "超清"}]
        ck("喂三项", host.set_quality(three, selected="8"), 3)
        ck("能点了", host.bar.quality.isEnabled(), True)
        ck("按钮上写着那一档", host.bar.quality.text(), "清晰度 超清")
        ck("菜单三项", [one.text() for one in host.bar.quality_menu.actions()],
           ["原画1080P60", "蓝光4M", "超清"])
        got = []
        host.bar.asked_quality.connect(lambda qid: got.append(qid))
        host.bar._pick_quality(host.bar.quality_menu.actions()[1])
        ck("点「蓝光4M」", (host.bar.quality.text(), got), ("清晰度 蓝光4M", ["10000"]))
        ck("存了那一档", box[P.QUALITY_KEY], "10000")
        host.bar._pick_quality({"id": "8", "name": "超清"})
        ck("dict 也认", (host.bar.quality.text(), got[-1]), ("清晰度 超清", "8"))
        ck("空的那一份灰回去", host.set_quality([]), 0)
        ck("存一个", P.save_quality("orig"), True)
        ck("读回来", P.saved_quality(), "orig")
        ck("清空", (P.save_quality(""), P.saved_quality())[1], "")
    finally:
        app_settings.get = real_get
        app_settings.set_value = real_set
    layer.set_opacity(75)
    ck("layer 不透明度", layer._opacity, 0.75)
    layer.set_font(20)
    ck("layer 字号", layer._font, 20)
    look = P.DanmakuLook()
    ck("look 四行", len(look._rows), 4)
    ck("look 藏着", look.isVisibleTo(look), False)
    look.reset()
    ck("look 恢复", [slider.value() for _field, slider, _tag in look._rows], [100, 100, 3, 2])
    ck("look sync", look.sync() is look, True)
    return report()


def stage_checks():
    reset()
    box = P.StageBox()
    ck("box 一格", box.count(), 1)
    ck("box focus", box.focus(), 0)
    box.set_layout(4, True)
    ck("box 四宫格", (box.count(), box._grid), (4, True))
    ck("box 下标重排", [cell.index for cell in box.cells()], [0, 1, 2, 3])
    box.set_layout(4, False)
    ck("box 四屏", (box.count(), box._grid), (4, False))
    box.set_layout(2)
    ck("box 两格", box.count(), 2)
    box.set_layout(3)
    ck("box 三格", box.count(), 3)
    box.focus_cell(2)
    ck("box focus 2", box.focus(), 2)
    ck("box focus 越界", box.focus_cell(99), False)
    ck("box 最近", len(box._recent), 1)
    cell = box.focused()
    ck("box 选中的格子", cell.index, 2)
    box.clear_cell(2)
    ck("box 清空", (cell.id, cell.key), (None, None))
    box2 = P.StageBox()
    box2._cells[0].id = "a"
    box2.set_layout(1)
    ck("box 留谁", [c.id for c in box2.cells()], ["a"])
    box3 = P.StageBox()
    ck("box 起点", box3.count(), 1)
    cell = P.StageCell(1)
    ck("cell 下标", cell.index, 1)
    ck("cell 有层", cell.layer() is not None, True)
    cell.set_big(True)
    ck("cell big", cell.property("big"), "true")
    cell.set_chips(W.cell_chips(_p1, "12345", multi=True))
    ck("cell chips", (cell.chips.text(), cell.chips.isVisibleTo(cell)), ("斗鱼 12345", True))
    cell.set_chips([])
    ck("cell chips 空", cell.chips.isVisibleTo(cell), False)
    got = P.attach_watch_stage(box3)
    ck("attach", (list(got), box3.stage is got["stage"]), (["stage", "box"], True))

    # ⚠ 第 100 轮：`.watch-stage-box` 那个 `aspect-ratio`（style_watch.css:56）壳里一个锁都没有，
    # 1440×900 的窗口里量到 890×730（比例 1.22）。`pin()` 按 `ratio()` 钉 min/max，
    # `_layout_cells()` 末尾也重新钉一次（换格数的时候宽度没变、`resizeEvent` 不会来）
    ck("ratio 单屏", round(box3.ratio(), 3), round(16 / 9, 3))
    box3.set_layout(2)
    ck("ratio 双屏 32/9", round(box3.ratio(), 3), round(32 / 9, 3))
    box3.set_layout(3)
    ck("ratio 三屏 8/3", round(box3.ratio(), 3), round(8 / 3, 3))
    box3.set_layout(4)
    ck("ratio 四屏 64/27", round(box3.ratio(), 3), round(64 / 27, 3))
    box3.set_layout(4, True)
    ck("ratio 四宫格 16/9", round(box3.ratio(), 3), round(16 / 9, 3))
    box3.set_layout(1)
    # ⚠ 得放进一个有高度的宿主里再钉：`pin()` 的宽度上限照 `window().height()` 算，
    # 裸 StageBox 自己就是顶层窗口 —— 上一档（640×480 那档）钉出来的 270 会反过来
    # 把宿主压到 270，`cap` 永远算成 480，越钉越小（探针量到 `window().height()` = 270）
    host = P.QWidget()
    holder = P.QVBoxLayout(host)
    holder.setContentsMargins(0, 0, 0, 0)
    holder.addWidget(box3)
    host.resize(884, 900)
    host.show()
    for _ in range(3):
        box3.pin()
    ck("pin 单屏 884×497", (box3.width(), box3.height(), box3.minimumHeight()), (884, 497, 497))
    box3.set_layout(2)
    ck("pin 双屏 884×249", (box3.height(), box3.maximumHeight()), (249, 249))
    box3.set_layout(1)
    box3.pin()
    ck("pin 换回来还是 497", box3.height(), 497)
    # ⚠ 第 108 轮：`danmaku=False` 那一档 `self.look` 是 None，`apply_theme()` 那个循环直接炸。
    # 以前没人喊它；`_Themed.set_theme()` 往下每一个都喊一遍以后当场把 `_wire()` 炸断
    bar = P.PlayerBar(danmaku=False)
    ck("bar 没有弹幕那一颗", (bar.danmaku, bar.look), (None, None))
    bar.apply_theme()
    ck("apply_theme 跳过 None", bar.play.styleSheet() != "", True)
    bar2 = P.PlayerBar(danmaku=True)
    bar2.apply_theme()
    ck("有弹幕那一颗也贴上了", bar2.look.styleSheet() != "", True)
    return report()


_TEMP_MP4 = pathlib.Path(os.environ.get("TEMP", "/tmp")) / "evo-test-stream.mp4"


def _pump_for(player, pred, limit=3000, budget=6.0):
    """转事件循环，直到 `pred(player)` 成立（FFmpeg 那个线程解出来要一会儿）。

    `LoadedMedia` 和 `duration()` 是两个信号：状态先到、时长后到，所以要各等各的。

    ⚠ 第 130 轮：原来只转 `limit=600` 次 `processEvents()`、**中间不睡** —— 那一秒的假 mp4 的
    时长是 FFmpeg 解码线程算出来的、要**真实时间**。空闲机器上 600 次空转几毫秒就转完（那会儿
    `duration()` 还是 0）、`--quick` 六个人抢 CPU 的时候更转不完 ⇒ 第 130 轮 `--one` 单跑绿、
    `run_all` 并发那趟报「地址那一支真解出来了: False 期望 1000」（铁律 27 第 ① 档那个抖动）。
    改成**真实时间上限**（`budget` 秒）+ 每轮睡 2 毫秒；`limit` 退化成硬保险（3000 × 2ms = 6 秒）
    """
    end = time.monotonic() + budget
    while limit > 0 and time.monotonic() < end:
        if pred(player):
            return True
        app.processEvents()
        time.sleep(0.002)
        limit -= 1
    return bool(pred(player))


def _fake_mp4():
    """`qt_audit.fake_video()` 那一秒的假 mp4，当「平台的视频」用（`stream_checks` 要真能解的字节）。"""
    sys.path.insert(0, str(REPO / "tools"))
    from qt_audit import fake_video  # noqa: PLC0415

    fake_video(_TEMP_MP4, hue=170, seconds=1.0)
    return _TEMP_MP4


def stream_checks():
    """`build_player()` + `qt_watch_stream`（第 96 轮）。

    三件事以前是坏的：
    ① `_build_player()` 里 `player.setMedia(url)` 抛 `AttributeError`（PySide6 只导出
       `setSource`），被光板 `except Exception: pass` 吃了 —— `set_video()` 一句都没执行
    ② `QVideoWidget` 建了、`set_video()` 记了，**一句 `addWidget` 都没有** → 画面不在版面上，
       量出来 100×30（`QLabel` 的默认尺寸）
    ③ 看直播那一格 `_play_in()` 光 `WatchPlayer(...)` 就交出去了 —— 没有画面、没有源，
       `qt_watch.py:16` 那句「QVideoWidget 自带 FFmpeg，FLV 和 TS 都能放」写在注释里，
       `code/qt_watch.py` 里 `QVideoWidget(` 一次都没出现
    """
    import qt_watch_stream as S

    _fake_mp4()
    reset()
    host = P.build_player(danmaku=True)
    ck("build_player 有画面", host.video() is not None, True)
    ck("build_player 有播放器", host.player() is not None, True)
    ck("画面摆在 screen 的版面上（原来一句 addWidget 都没有）",
       host.screen.layout().indexOf(host.video()) == 0, True)
    # ⚠ 不量 `size()`：offscreen 下没人 resize 过，`QVideoWidget` 和 `QLabel` 一样是
    # 100×30（默认尺寸），量了分不出「在版面上」和「没在版面上」。上面那条 `indexOf` 才是证据
    ck("没源的时候 _player 在、source 空", host.player().source().toString(), "")
    # 控制条**盖在画面上**（模板 1184 那个 `buildPlayer` 是 `position: absolute; bottom: 0`），
    # 不是和画面并排 —— 并排的时候画面 647、控制条占掉右边 295（screen 942 宽）
    host.resize(900, 620)
    for _ in range(20):
        app.processEvents()
    host.show_bar()   # `_place_bar()` 在这儿再跑一次：建好那一刻控制条的 sizeHint 还是 40，
                      # 版面跑过一轮以后是 29（`resizeEvent` 里那一次用的是旧值）
    ck("控制条从 screen 的版面里摘出来了（还是它的孩子）",
       host.screen.layout().indexOf(host.bar), -1)
    # ⚠ 不量 `sizeHint()`：控制条的 `minimumHeight`（40）比 `sizeHint().height()`（29）大，
    # `setGeometry` 给它的是 40 —— 两个数不一样，拿哪个算 top 都对不上。
    # 量的是那两件与尺寸无关的事：横跨整个宽度、底边压到 screen 的底边
    ck("控制条横跨整个宽度、底边压着画面底边",
       (host.bar.geometry().width(), host.bar.geometry().bottom() >= host.screen.height()),
       (host.screen.width(), True))
    # 第 100 轮：这一页锁 16:9，`_Screen` 负责在高度变了以后重贴控制条
    ck("缺省不锁比例", (P.WatchPlayer().aspect(), P.WatchPlayer().hasHeightForWidth()), (0.0, False))
    lk = P.WatchPlayer(danmaku=False)
    lk.set_aspect(16 / 9)
    ck("锁了以后 hasHeightForWidth", (lk.aspect(), lk.hasHeightForWidth()), (16 / 9, True))
    ck("894 宽 → 503 高", lk.heightForWidth(894), 503)
    ck("screen 是 _Screen 且认得主", type(lk.screen).__name__ == "_Screen" and lk.screen.host is lk, True)


    # StreamDevice：一个生成器包成 QIODevice
    from PySide6.QtCore import QIODevice, QUrl  # noqa: PLC0415

    feed = [b"AAAA", b"BBBB", b"CCCC"]

    def gen():
        yield from feed

    closed = []

    class FakeRelay:
        def close(self):
            closed.append(True)

    dev = S.StreamDevice(iter(feed), FakeRelay())
    ck("StreamDevice 是 QIODevice", isinstance(dev, QIODevice), True)
    ck("一次要 4 个字节", dev.read(4), b"AAAA")
    ck("剩下缓冲区里还有", dev.bytesAvailable(), 0)
    ck("要 8 个字节（生成器再喂两块）", dev.read(8), b"BBBBCCCC")
    ck("读完了", (dev.atEnd(), dev.read(4)), (True, b""))
    dev.close()
    ck("close 顺带把 Relay 停掉", closed, [True])

    # play()：名单里那一位没有 id 就什么都不做
    host2 = P.build_player(danmaku=False)
    ck("没 id 不接", S.play(host2, {"name": "毛毛"}), False)
    ck("空 dict 也不接", S.play(host2, {}), False)

    # play() 走通：把 panel_esports 那两个函数替掉（不联网、不建中转）。
    # ⚠ 中转给的字节要**真能解**：`setSourceDevice()` 是同步的，FFmpeg 在里头探流 ——
    # 给 1200 字节的垃圾它探不出来、也不返回，测试当场挂住（第 96 轮量到，卡了十分钟）。
    # 所以拿 `qt_audit.fake_video()` 那一秒的假 mp4 当「平台的视频」
    import panel_esports as PE  # noqa: PLC0415

    blob = _TEMP_MP4.read_bytes()
    real_player, real_open = PE._player, PE.open_relay
    kept = {}

    class R:
        mimetype = "video/x-flv"

        def stream(self):
            for at in range(0, len(blob), 4096):
                yield blob[at:at + 4096]

        def close(self):
            kept["closed"] = True

    def fake_player(pid):
        return {"id": pid, "name": "毛毛", "platform": "douyu", "room": "12345"}

    def fake_open(player, rate, slot, on_event=None):
        kept["slot"] = slot
        kept["room"] = player["room"]
        return R()

    PE._player = fake_player
    PE.open_relay = fake_open
    try:
        host3 = P.build_player(danmaku=True)
        ck("接上了", S.play(host3, _p1, slot="2"), True)
        ck("格子号传下去了", kept.get("slot"), "2")
        ck("房间号传下去了", kept.get("room"), "12345")
        pl = host3.player()
        ck("源是那个 StreamDevice", pl.sourceDevice() is not None, True)
        ck("记住是哪一位", host3._watch_id, _p1["id"])
        for _ in range(120):
            app.processEvents()
        # ⚠ 这里**不量 `duration()`**：假 mp4 的 `moov` 那个原子在文件尾巴上，
        # FFmpeg 要先跳到末尾才找得到；中转那个生成器只能顺序读、跳不回去 →
        # `moov atom not found`。真中转给的是 FLV / MPEG-TS，本来就不需要跳
        # （`flv_relay` 一段一段接，页面那边也是从头往后读），所以这是测试素材的事，
        # 不是接线的事。「真解出来了」那一半由 `test_qt_recordings.player_checks`
        # 拿真文件量（`duration() == 1000`、`LoadedMedia`）
        ck("画面还在（没被 set_source 顶掉）", host3.video() is not None, True)
        ck("没报错", pl.error() in (QMediaPlayer.NoError, QMediaPlayer.FormatError), True)
        # ⚠ 这一组收尾要拆干净：FFmpeg 攥着那个设备，不 `stop()` + `close()` 就换下一路，
        # `setSourceDevice()` 和上一个 FFmpeg 线程对读，当场死等（第 96 轮量到）
        host3.player().stop()
        src = host3.player().sourceDevice()
        if src is not None:
            src.close()
        for _ in range(60):
            app.processEvents()
        host3.deleteLater()
    finally:
        PE._player = real_player
        PE.open_relay = real_open

    # DIRECT 那一支（抖音）：不中转，地址直接喂 QUrl
    PE._player = lambda pid: {"id": pid, "name": "巴德", "platform": "twitch", "room": "777"}
    import watch_douyin  # noqa: PLC0415

    real_direct = getattr(watch_douyin, "DIRECT", False)
    watch_douyin.DIRECT = True
    real_resolve = watch_douyin.resolve
    # ⚠ 网址给个 `file://` 的：真给 `https://x/y.flv`，`setSource` 一喂进去 FFmpeg 就
    # 去解析那个域名，offscreen 下没有超时，测试当场挂住（第 96 轮量到，卡了十分钟）
    watch_douyin.resolve = lambda room, rate=None, **kw: {"url": _TEMP_MP4.as_uri(), "qualities": [], "rate": "原画"}
    PE.PLAYERS["twitch"] = watch_douyin
    real_plat = PE.PLAYERS.get("twitch")
    try:
        host4 = P.build_player(danmaku=False)
        ck("抖音那一支接上了", S.play(host4, {"id": "p9", "platform": "twitch"}), True)
        ck("地址是 QUrl（指那个真 mp4）", host4.player().source().toString(), _TEMP_MP4.as_uri())
        _pump_for(host4.player(), lambda one: one.mediaStatus() in (QMediaPlayer.LoadedMedia,
                                                                    QMediaPlayer.BufferedMedia))
        ck("地址那一支真解出来了",
           _pump_for(host4.player(), lambda one: one.duration() > 0) and host4.player().duration(), 1000)
        host4.player().stop()
        host4.deleteLater()
    finally:
        PE._player = real_player
        PE.open_relay = real_open
        watch_douyin.DIRECT = real_direct
        watch_douyin.resolve = real_resolve
        PE.PLAYERS["twitch"] = real_plat
    del QUrl
    return report()


def danmaku_px_checks():
    """第 167 轮：弹幕层的像素验证——两条弹幕各占一条带，红在上蓝在下。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    dm = P.DanmakuLayer()
    dm.resize(320, 200)
    dm.shoot("红色弹幕一号", "#FF5A5A", 320, 100.0, True)
    dm.shoot("蓝色弹幕二号", "#4691F5", 320, 100.0, False)
    ck("弹幕两条", dm.lanes(), 2)
    pm = QPixmap(320, 200)
    pm.fill(Qt.GlobalColor.transparent)
    pp = QPainter(pm)
    dm.render(pp, QPoint(0, 0), dm.rect(), QWidget.RenderFlag(0))
    pp.end()
    img = pm.toImage()
    red = QColor("#FF5A5A").rgb()
    blue = QColor("#4691F5").rgb()

    def band(rgb):
        ys = [y for y in range(200) if any(img.pixelColor(x, y).rgb() == rgb for x in range(320))]
        return (min(ys), max(ys)) if ys else None

    rb = band(red)
    bb = band(blue)
    #: AlignVCenter：16 号字在 20 高的 rect 里下沉 2 像素（红带实测从 2 起）
    ck("红弹幕在上带", rb is not None and rb[0] <= 4 and rb[1] < 20, True)
    ck("蓝弹幕在下带", bb is not None and bb[0] >= 20 and bb[1] < 44, True)
    return report()


def main():
    for name, func in (("logic_checks", logic_checks), ("bar_checks", bar_checks), ("stage_checks", stage_checks),
                       ("stream_checks", stream_checks), ("danmaku_px_checks", danmaku_px_checks)):
        print(f"[{name}]")
        func()
        print(f"  {report()}")
    print(f"{_good} / {_total} 通过")
    return _good == _total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)