# -*- coding: utf-8 -*-
"""看直播那一页（阶段 5 第 43 轮起）：esports_watch.html 那 1781 行里不依赖播放器的部分。

模板 `panel/templates/esports_watch.html` 1781 行 = HTML 281 行 + 一个 `<script>` 1499 行。
这一片搬的是**行为逻辑那一半**（纯函数 + 骨架），播放器和弹幕的 socket 是第 44 轮：

- **名单怎么排**（313–358）：在播的在前，再按名字；汉字认拼音首字母（"毛毛"排在 M 里），数字符号开头的排 Z 后面
- **一栏怎么画**（400–479）：点亮在播的、掐掉没开播的、每支队写「N 人在播」、主舞台多于 4 路时收起没开播的
- **多屏格子**（503–730）：1 / 2 / 3 / 4 格、四宫格 2×2、哪一格有声音、点格子选中它
- **弹幕设置**（876–933）：不透明度、字号、速度、显示区域四档，记在这台电脑上
- **三个平台的解包**（964–1061）：斗鱼 protobuf 那些 `@S` / `@A` 转义、B站 zlib 帧、Twitch IRC 的 `\r\n` 分帧
- **选人和轮询**（1605–1662）：自动选第一位在播的、60 秒问一次、页面看不见时不问、赛事被拿掉回电竞页
- **三条提示条 + 侧栏**（1569–1601、1686–1735）：Apex 在跑、播砸退回官方播放器、未登录切不了清晰度

播放器那 319 行（mpegts.js + 控制条）和弹幕那 263 行（WebSocket + 解包 + 飘字）留给第 44 轮 ——
Qt 这边用 `QtMultimedia` 的 `QVideoWidget`（自带 FFmpeg，FLV 和 TS 都能放，不需要 WebEngine）+ `QWebSocket`。

后端不重写：`panel_esports.py` 的 `live()` 712、`status_view()` 735、`watch_page_data()` 742、
`streamers()` 761、`watch()` 799、`status()` 818、`game()` 833、`play()` 868、`danmaku_feed()` 914、
`stream()` 974 和登录那五个接口本来就在仓库里。这一片搬的是模板里那部分。

单独试：python tools/qt_watch_probe.py（还没有，第 43 轮用临时探针）
"""
from __future__ import annotations

import re
import time

# ---------- 常量（模板 285–399、876–886）----------
NOUN_DEFAULT = "选手"  # 页面上怎么称呼名单里的人：赛事是"选手"，主播名单是"主播"
MAIN_FOLD = 4  # 主舞台多于这么多路时，没开播的收起来（一两路的官方直播照旧都列着）
MAIN_MAX = 24  # 主舞台最多 24 路（2026-11-21 用户定的）
STATUS_SECONDS = 60_000  # 页面每 60 秒问一次谁在播（模板 tick() 那个 60000）
SIDES = ("all", "live")  # 筛选：全部 / 在播的
LAYOUTS = (1, 2, 3, 4)  # 同时看几路
GRID_LABELS = ("单屏", "双屏", "三屏", "四屏", "四宫格")
PINYIN_INITIALS = "abcdefghjklmnopqrstwxyz"  # 拼音没有 i、u、v 打头的
# GB2312 一级字（0xB0A1 起，3755 个）按拼音排 —— 下面 23 个码位是 23 个字母各自那一段的起点。
# 模板用的是 Intl.Collator("zh-Hans-CN") 那套拼音序；这里用 GBK 码表，x/y、s/t 交界那几个字会串一位
# （说、月、也、有、央、腰、要、由、松、速、四 这一批）。排错一个字的顺序比整页排不动好，而且 sort_rows
# 最后一档是原来的顺序，串了也只是相邻两行换个位置。
# 代表字（pinyin_initial 二分用）：每个字母段里确定归它的那几个字
ZH_SAMPLES = (("a", "阿"), ("b", "芭"), ("c", "蔡"), ("d", "答"), ("e", "蛾"), ("f", "发"), ("g", "嘎"),
              ("h", "哈"), ("j", "击"), ("k", "喀"), ("l", "垃"), ("m", "妈"), ("n", "拿"), ("o", "哦"),
              ("p", "啪"), ("q", "七"), ("r", "然"), ("s", "撒"), ("t", "塌"), ("w", "蛙"), ("x", "昔"),
              ("y", "压"), ("z", "杂"))
# 23 段起点（原始 GBK 码）：写死，不靠代表字算 —— 代表字自己可能落在段和段的交界上（"八" 0xB0CB 就在 b 段
# 里面而不是段首，拿它当边界会把 "吧" 归进 a）
GB_CUTS = (
    (0xB0A1, "a"), (0xB0C5, "b"), (0xB2C5, "c"), (0xB4F0, "d"), (0xB6EA, "e"), (0xB7A2, "f"),
    (0xB8C2, "g"), (0xB9FE, "h"), (0xBBF7, "j"), (0xBFA6, "k"), (0xC0AC, "l"), (0xC2E8, "m"),
    (0xC4C3, "n"), (0xC5B6, "o"), (0xC5BE, "p"), (0xC6DA, "q"), (0xC8BB, "r"), (0xC8F6, "s"),
    (0xCBFA, "t"), (0xCDDC, "w"), (0xCEF4, "x"), (0xD1B9, "y"), (0xD4D3, "z"),
)
HAN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
EN_START_RE = re.compile(r"^[a-z]")
SYMBOL = "~"  # 汉字认不出拼音首字母时当符号，排在字母后面
LIVE_STATE = "live"
ERROR_STATE = "error"

DOUYU_COLORS = {1: "#FF5A5A", 2: "#58A6FF", 3: "#7AC84B", 4: "#FF9F40", 5: "#B77BFF", 6: "#FF8FC7"}
DM_SPEEDS = (14000, 11000, 9000, 7000, 5000)  # 飘过画面要多少毫秒
DM_SPEED_NAMES = ("很慢", "慢", "适中", "快", "很快")
DM_AREAS = (25, 50, 75, 100)  # 从上往下占画面的百分之几
DM_AREA_NAMES = ("1/4 屏", "半屏", "3/4 屏", "满屏")
DM_FIELDS = (
    {"key": "opacity", "label": "不透明度", "min": 20, "max": 100, "step": 5, "initial": 100, "unit": "%"},
    {"key": "size", "label": "字号", "min": 60, "max": 160, "step": 10, "initial": 100, "unit": "%"},
    {"key": "speed", "label": "速度", "min": 1, "max": 5, "step": 1, "initial": 3, "unit": "档"},
    {"key": "area", "label": "显示区域", "min": 1, "max": 4, "step": 1, "initial": 2, "unit": "档"},
)
DM_LANES = 5  # 一层分几行（模板 shoot() 那个 5 行）
DOUYU_ESCAPE = (("@S", "/"), ("@A", "@"), ("@G", "#"))  # 斗鱼那三个转义（973 行 douyuValue）
BILI_MAGIC = 0x75646E00  # B站弹幕帧的头（\x00\x00\x00un）
TWITCH_SPLIT = "\r\n"
TWITCH_TAGS_RE = re.compile(r"^@([\w-]+(?:=[^ ]*)?)(?: |;)")
TWITCH_COLORS = ("#FF5A5A", "#58A6FF", "#7AC84B", "#FF9F40", "#B77BFF", "#FF8FC7")

SIDE_STORE = "evo-watch-side"  # 右边那一栏收起过（localStorage 那两个键）
DANMAKU_STORE = "evo-watch-danmaku"
QUALITY_STORE = "evo-watch-q-"
DM_STORE = "evo-watch-dm-"
DASH = "—"

__all__ = [
    "NOUN_DEFAULT", "MAIN_FOLD", "MAIN_MAX", "STATUS_SECONDS", "SIDES", "LAYOUTS", "GRID_LABELS",
    "PINYIN_INITIALS", "SYMBOL", "LIVE_STATE", "ERROR_STATE", "DOUYU_COLORS", "DM_SPEEDS", "DM_SPEED_NAMES",
    "DM_AREAS", "DM_AREA_NAMES", "DM_FIELDS", "DM_LANES", "DOUYU_ESCAPE", "BILI_MAGIC", "TWITCH_COLORS",
    "SIDE_STORE", "DANMAKU_STORE", "QUALITY_STORE", "DM_STORE", "DASH", "pinyin_initial", "zh_sort", "sort_key",
    "by_name", "sort_rows", "name_of", "minutes", "clock", "spoken", "can_embed", "can_play", "optional_login",
    "is_live", "info_of", "time_text", "time_tip", "team_live_text", "count_text", "more_text", "none_text",
    "down_text", "is_multi", "has_big", "free_slot", "note_focus", "set_layout", "layout_text", "grid_text",
    "cell_css", "apply_audio", "dm_defaults", "dm_clamp", "dm_value", "dm_opacity", "dm_speed_ms", "dm_area_pct",
    "danmaku_on", "danmaku_text", "shoot_lane", "lanes_free", "douyu_value", "douyu_packets", "douyu_color",
    "bili_frames", "twitch_lines", "twitch_message", "twitch_color", "fail_text", "embed_text",
    "apex_text", "side_toggle_text",
    "auto_pick", "select_into", "tick_due", "store_key", "state_of_player", "watch_view",
]


# ---------- 名单按名字排（模板 313–358）----------
def zh_sort(a, b):
    """两个名字比一下：首字母相同的再比后面的字。

    模板用的是 `Intl.Collator("zh-Hans-CN")` 那套拼音序（每个字母打头的地方有一个记号 `\\uFDD0` + 字母，
    汉字和记号比一下就知道是哪个字母，不另带拼音表）。Qt 这边用 `strcoll` —— 中文 Windows 上按 GBK/拼音，
    对不上时（比如 Linux）退回逐字比码点。
    """
    try:
        import locale

        return locale.strcoll(a, b)
    except Exception:
        return -1 if a < b else (1 if a > b else 0)


def _collator_ok() -> bool:
    """规则对不上就不用（模板 327 行那两句话：「吧」是 b、「在」是 z）。"""
    return pinyin_initial("吧") == "b" and pinyin_initial("在") == "z"


def pinyin_initial(ch):
    """一个汉字的拼音首字母；不是汉字回空串。

    模板 320–326 用 `Intl.Collator("zh-Hans-CN")` 那套拼音序（每个字母打头的地方有一个记号，汉字和记号
    比一下就知道是哪个字母）。Python 这边零依赖的同一件事：**GB2312 二级字在 GBK 编码下是按拼音排的**，
    所以拿这个字的 GBK 码和 23 个代表字的码比 —— 最后一个「不比代表字小」的那个的首字母就是答案。
    不另带拼音表，多音字按 GBK 那张表认的读音（"长" 在 GBK 里算 C、在 Intl 那套里算 Z，取 C）。

    `locale.strcoll` 试过：Windows 的 CRT 不认 Python 的 `setlocale`，编出来还是码点比（对 3/23），所以没用。
    """
    if not ch or not HAN_RE.match(ch):
        return ""
    try:
        code = int.from_bytes(ch.encode("gbk", "ignore"), "big")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return ""
    if not code:
        return ""
    letter = ""
    for cut, sample_letter in GB_CUTS:
        if code >= cut:
            letter = sample_letter
        else:
            break
    return letter


def sort_key(name):
    """一个名字的排序键（模板 329–339）：汉字换拼音首字母、字母开头的加个 `0` 前缀排前面、其余加 `1`。"""
    if not name:
        return "1"
    key = ""
    for ch in name.lower():
        key += pinyin_initial(ch) or (SYMBOL if HAN_RE.match(ch) else ch)
    return ("0" if EN_START_RE.match(key) else "1") + key


def by_name(a, b):
    """两个名字的先后：排序键不同的比键，相同的按拼音序（模板 340–344）。"""
    ka, kb = sort_key(a), sort_key(b)
    if ka != kb:
        return -1 if ka < kb else 1
    return zh_sort(a, b)


def name_of(by_id, id_):
    return (by_id.get(id_) or {}).get("name", "")


def sort_rows(ids, by_id, is_live, order=None):
    """一栏里的几行怎么排：在播的在前，再按名字，最后按原来的顺序（模板 348–359）。

    `ids` 是这一栏的行（选手 id），`order` 是原来的下标（模板 `data-order`）。回排好的下标。
    """
    order = order or list(range(len(ids)))

    def rank(index):
        id_ = ids[index]
        return (0 if is_live(id_) else 1, sort_key(name_of(by_id, id_)), name_of(by_id, id_), order[index])

    return [index for _key, index in sorted((rank(i), i) for i in range(len(ids)))]


# ---------- 时间（模板 368–377）----------
def minutes(since, now=None):
    """开播多久了（分钟）；没有 since 回 None（模板 368 行）。"""
    if not since:
        return None
    return max(0, int(((now or time.time()) - float(since)) / 60))


def clock(since, now=None):
    """名单那一行右边那个：「2:14」= 开播 2 小时 14 分；没查到 since 写「在播」（模板 369–372）。"""
    got = minutes(since, now)
    return "在播" if got is None else f"{int(got // 60)}:{int(got % 60):02d}"


def spoken(since, now=None):
    """悬停那句完整的话（模板 373–377）。"""
    got = minutes(since, now)
    if got is None:
        return "在播"
    head = f"{int(got // 60)} 小时 " if got >= 60 else ""
    return f"开播 {head}{int(got % 60)} 分"


# ---------- 能不能播（模板 360–367）----------
def can_embed(player, state, platforms):
    """平台官方的嵌入播放器（B站没登录时走这条），平台开关也开着。"""
    return bool(player.get("embed")) and (platforms or {}).get(player.get("platform")) is not False


def optional_login(platform, login):
    """登录是可选的平台（斗鱼，`login[平台].window`）：不登录也播，登录了才有原画（模板 363）。"""
    return bool((login or {}).get(platform, {}).get("window"))


def can_play(player, state, platforms, failed, accounts, login):
    """Evo 自己的播放器：平台开关开着、刚才没播砸；要登录的平台（B站）还得登录了（模板 364–367）。"""
    id_ = player.get("id")
    if not player.get("play") or (platforms or {}).get(player.get("platform")) is False:
        return False
    if (failed or {}).get(id_):
        return False
    if not (login or {}).get(player.get("platform")):
        return True
    return optional_login(player.get("platform"), login) or bool((accounts or {}).get(player.get("platform"), {}).get("logged_in"))


def is_live(state, id_):
    """这一位在不在播（模板 312 那个 isLive）。

    只留这一个：写的时候先写了 3 参的 `is_live(status, id_)`，又被下面 2 参的盖掉 —— 两个同名函数
    Python 只认后面那个，前面那个白写。
    """
    got = (state or {}).get(id_)
    return bool(got) and got.get("state") == LIVE_STATE


def info_of(state, id_):
    return (state or {}).get(id_)


# ---------- 那一行右边写什么（模板 414–418）----------
def time_text(player, state, id_, status, now=None):
    """选手行右边那几档字（模板 414–415 那个三元套）。"""
    if (player or {}).get("off"):
        return (player or {}).get("platform_name", "")
    if not status:
        return "…"
    if is_live(state, id_):
        return clock((state or {}).get(id_, {}).get("since"), now)
    got = (state or {}).get(id_)
    if got and got.get("unreachable"):
        return "连不上"
    if got and got.get("state") == ERROR_STATE:
        return "没查到"
    return "未开播"


def time_tip(player, state, id_):
    """那几档字的悬停说明（模板 416–418）；没说明回空串。"""
    if (player or {}).get("off") or not state:
        return ""
    if is_live(state, id_):
        return spoken((state.get(id_) or {}).get("since"))
    if (state.get(id_) or {}).get("unreachable"):
        return "Twitch 在国内要能访问国外网站"
    return ""


# ---------- 那一栏顶上写什么（模板 429–434、475–478）----------
def team_live_text(count, main=False, status=True):
    """每支队（或主播那一栏）顶上那个：「… / ● 3 人在播 / 没人在播」。

    `status` 是**查到过没有**（模板 431 行 `if (!st.status)`），不是数量 —— 默认 True。
    """
    if not status:
        return "…"
    if count > 0:
        return f"● {count} {'路在播' if main else '人在播'}"
    return "没在播" if main else "没人在播"


def count_text(live, total, status=None, failed=False):
    """侧栏顶上那句「在播 N / M」（模板 477–478）。"""
    if not status:
        return "没查到谁在播" if failed else "正在看谁在播…"
    return f"在播 {live} / {total}"


def count_aria(live, total):
    """读屏那句完整的（`aria-atomic`）。"""
    return f"在播 {live} 位，共 {total} 位"


def more_text(quiet, open_=False):
    """主舞台那行「没开播的 N 路」（模板 457）。"""
    return ("收起没开播的 " if open_ else "没开播的 ") + f"{quiet} 路"


def none_text(solo=False, shown=0):
    """名单底下那句「现在没有队伍在播」（模板 463、243）。"""
    return "" if shown > 0 else f"现在没有{'主播' if solo else '队伍'}在播。"


def down_text(players, state, proxy=None):
    """名单里 Twitch 连不上那一条（模板 465–474）。"""
    hit = False
    for player in players or []:
        got = (state or {}).get(player.get("id"))
        if player.get("platform") == "twitch" and got and got.get("unreachable"):
            hit = True
            break
    if not hit:
        return ""
    if proxy and proxy.get("enabled"):
        if proxy.get("valid"):
            return (f"直播代理不可用（{proxy.get('display', '')}），连不上 Twitch，"
                    "请检查代理软件或在设置 → 电竞修改代理")
        return "已开启直播独立代理但未填写有效地址，无法连接 Twitch，请到设置 → 电竞填写代理地址"
    return "连不上 Twitch：在国内要能访问国外网站"


def state_of_player(player, state, platforms, failed, accounts, login):
    """一个选手的三档：`embed` / `play` / 只有退路（模板 360–367 那个判断的收口）。"""
    if can_play(player, state, platforms, failed, accounts, login):
        return "play"
    if can_embed(player, state, platforms):
        return "embed"
    return "off"


# ---------- 多屏格子（模板 503–672）----------
def is_multi(layout):
    return int(layout or 1) > 1


def has_big(layout, grid=False):
    """三屏、四屏（不是四宫格）：有一个大屏，点小格子就把它换到大屏（模板 516）。"""
    return int(layout or 1) == 3 or (int(layout or 1) == 4 and not grid)


def free_slot(slots, count):
    """第一个空着的格子（模板 517–522）；都占着回 0（换掉主屏那格）。"""
    taken = {slot for slot, id_ in (slots or {}).items() if id_}
    for index in range(count):
        if index not in taken:
            return index
    return 0


def note_focus(recent, index):
    """记一下哪几格当过主屏（最近的在前，模板 514、523–526）。最多留 4 个。"""
    out = [one for one in (recent or []) if one != index]
    out.insert(0, index)
    return out[:4]


def set_layout(slots, count, grid=None, recent=None):
    """换成几格（模板 635–672）：格子少了先留当过主屏的那几格。"""
    grid = bool(grid) if grid is not None else False
    out = {index: (slots or {}).get(index) for index in range(count)}
    if int(count) < len(slots or {}):
        keep = list(recent or [])
        for index in keep:
            if index < count and (slots or {}).get(index):
                out[index] = slots[index]
    return {"slots": out, "layout": int(count), "grid": grid, "focus": 0 if 0 not in out else out.get(0) and 0}


def layout_text(count, grid=None):
    """那五个按钮的当前文字（模板 40–44）。"""
    if int(count) == 4 and grid:
        return GRID_LABELS[4]
    return GRID_LABELS[min(len(GRID_LABELS) - 1, int(count) - 1)]


def grid_text(count, grid=None):
    return "四格一样大（2×2）" if int(count) == 4 and grid else ""


def cell_css(index, focus=0, live=False):
    """一格那一块的 class（模板 makeCell 528–543 那套 + 多屏时的 n1/n2/n3/n4）。"""
    bits = ["watch-cell"]
    if index == focus:
        bits.append("is-focus")
    if live:
        bits.append("is-live")
    return " ".join(bits)


def apply_audio(slots, focus):
    """哪一格有声音：只有选中那一格（模板 614–622）。"""
    return {index: (index == focus and bool(id_)) for index, id_ in (slots or {}).items()}


def cell_label(player, room=None):
    """格子左上角一直标着平台和房间号（用户定的底线：不藏平台，模板 78 行那句注释）。"""
    name = (player or {}).get("platform_name") or (player or {}).get("platform") or ""
    return f"{name} {room}" if room else name


def apply_audio_muted(slots, focus):
    return {index: not (index == focus and bool(id_)) for index, id_ in (slots or {}).items()}


# ---------- 弹幕的设置（模板 877–937）----------
def dm_defaults():
    """四个滑杆的默认值（模板 887–891）。"""
    return {field["key"]: field["initial"] for field in DM_FIELDS}


def dm_clamp(key, value):
    """存进来的值对不上就回默认（模板 889–890）。"""
    field = next((one for one in DM_FIELDS if one["key"] == key), None)
    if not field:
        return None
    try:
        got = int(value)
    except (TypeError, ValueError):
        return field["initial"]
    return got if field["min"] <= got <= field["max"] else field["initial"]


def dm_value(key, value):
    """滑杆右边那句文字（模板 882–885 那个 show）。"""
    got = int(value)
    if key == "speed":
        return DM_SPEED_NAMES[min(len(DM_SPEED_NAMES) - 1, max(0, got - 1))]
    if key == "area":
        return DM_AREA_NAMES[min(len(DM_AREA_NAMES) - 1, max(0, got - 1))]
    return f"{got}%"


def dm_opacity(value):
    """不透明度那一档 → 层的 CSS opacity（模板 893）。"""
    return round(min(1.0, max(0.0, int(value) / 100.0)), 2)


def dm_speed_ms(value):
    return DM_SPEEDS[min(len(DM_SPEEDS) - 1, max(0, int(value) - 1))]


def dm_area_pct(value):
    return DM_AREAS[min(len(DM_AREAS) - 1, max(0, int(value) - 1))]


def danmaku_on(stored, calm=False):
    """弹幕开关（模板 934–937）：系统设了「减少动态效果」时默认关。"""
    return (stored if stored is not None else ("0" if calm else "1")) == "1"


def danmaku_text(on_):
    return "关掉弹幕" if on_ else "打开弹幕"


def shoot_lane(lanes, now=None, width=1.0):
    """一条弹幕挑哪一行（模板 939–962）：前一条已经走远了的优先；都占着回 None（太密了不显示）。"""
    now = now or time.time()
    for index, (text, since) in enumerate(lanes):
        if now - float(since) >= float(width):
            return index
    return None


def lanes_free(lanes, now=None):
    """几个空行（读屏和测试用）。"""
    return [index for index, (_text, since) in enumerate(lanes) if not since]


# ---------- 三个平台的解包（模板 964–1061）----------
def douyu_value(text):
    """斗鱼那三个转义（模板 973）：`@S` → `/`、`@A` → `@`。"""
    out = str(text or "")
    for old, new in DOUYU_ESCAPE:
        out = out.replace(old, new)
    return out


def douyu_packets(text):
    """一帧里可能有几个包（模板 974–991）：先把整串那三个转义翻回来，再按 `@` 分。

    顺序要紧：模板的 `douyuRead` 是**先 `douyuValue` 整串转、再分包**（973 行那个函数收的是整帧）。
    分包完再转会把 `@/@S@A/x=1` 里做分隔符的那个 `@` 当成转义的开头，`@S` 就被切掉了。
    """
    whole = douyu_value(text)
    out = []
    for chunk in whole.split("@"):
        if not chunk:
            continue
        fields = {}
        for part in chunk.split("/"):
            if "=" in part:
                key, _value = part.split("=", 1)
                fields[key] = _value
        if fields:
            out.append(fields)
    return out


def douyu_color(index):
    return DOUYU_COLORS.get(int(index or 0), DOUYU_COLORS[1])


def bili_frames(data):
    """B站弹幕帧（模板 1002–1026）：4 字节头（`\\x00\\x00\\x00un`）+ 4 字节长度 + zlib 包体。"""
    out = []
    blob = bytes(data or b"")
    cursor = 0
    while cursor + 8 <= len(blob):
        magic = int.from_bytes(blob[cursor:cursor + 4], "big")
        size = int.from_bytes(blob[cursor + 4:cursor + 8], "big")
        if magic != BILI_MAGIC or size <= 0 or cursor + 8 + size > len(blob):
            break
        import zlib

        try:
            out.append(zlib.decompress(blob[cursor + 8:cursor + 8 + size]).decode("utf-8", "replace"))
        except Exception:
            pass
        cursor += 8 + size
    return out


def twitch_lines(text):
    """Twitch IRC 一帧可能有好几行（模板 1037–1061）：按 `\\r\\n` 分，跳掉 PING。"""
    out = []
    for line in str(text or "").replace("\x00", "").split(TWITCH_SPLIT):
        stripped = line.strip()
        if stripped and not stripped.upper().startswith("PING"):
            out.append(stripped)
    return out


TWITCH_ACTION_RE = re.compile(r"^\x01ACTION ([\s\S]*?)\x01?$")
TWITCH_NICK_RE = re.compile(r"^:([^!@ ]+)!")


def twitch_message(line):
    """一行 IRC → `(颜色, 文字)`；不是聊天行返回 `(None, None)`（模板 1037–1061 那个 twitchRead）。

    以前只有一半：`twitch_lines` 分完行、`twitch_color` 拿一个**已经解析好的** tags 字典取颜色，
    可**没有任何地方把 `@badge=…;color=#RRGGBB ;nick!x@x.tmi.twitch.tv PRIVMSG #频道 :文字`
    拆开**（`TWITCH_TAGS_RE` 定义了没人用）→ 颜色永远走昵称哈希那一条。
    表情就显示成文字，不加载表情图；`/me` 那层 `\x01ACTION …\x01` 包装去掉。
    """
    stripped = str(line or "").strip()
    at_chat = stripped.find(" PRIVMSG #")
    if at_chat < 0:
        return None, None
    colon = stripped.find(" :", at_chat)
    if colon < 0:
        return None, None
    content = stripped[colon + 2:]
    tags = TWITCH_TAGS_RE.match(stripped)
    nick = TWITCH_NICK_RE.match(stripped)
    return twitch_color({"color": _twitch_color_tag(tags.group(1)) if tags else None},
                        nick.group(1) if nick else ""), content


def _twitch_color_tag(raw):
    """标签串里那个 `color=`（要 `#RRGGBB`，别的不认）。"""
    for tag in str(raw or "").split(";"):
        if tag.startswith("color=") and re.fullmatch(r"#[0-9A-Fa-f]{6}", tag[6:]):
            return tag[6:]
    return None


def twitch_color(tags, nick=""):
    """Twitch 那条消息的颜色（模板 1037–1061）：标签里有就用，没有按昵称挑一个。"""
    got = (tags or {}).get("color")
    if got:
        return got
    total = sum(ord(ch) for ch in (nick or ""))
    return TWITCH_COLORS[total % len(TWITCH_COLORS)]


# ---------- 三条提示条 + 侧栏（模板 1569–1601、1686–1735）----------
def fail_text(detail=""):
    """播砸退回官方播放器那条（模板 62–63、1569–1576）。"""
    head = "Evo 的播放器没播成，退回官方播放器（最高 720p）。"
    return f"{head}{detail}" if detail else head


def embed_text(name="", logged_in=False):
    """未登录切不了清晰度那条（模板 70–73、1588–1597）。"""
    who = name or "B站"
    if logged_in:
        return f"{who}：点清晰度切不了的话，退出登录再试。"
    return f"{who}不登录最高 720p，点清晰度会被平台拦掉。登录后用 Evo 自己的播放器能看原画。"


def apex_text(running=True, closed=False):
    """Apex 正在运行那条（模板 54–60、1598–1602）。"""
    if closed:
        return ""
    return "Apex 正在运行。看直播会占用显卡，可能让游戏掉帧。" if running else ""


def side_toggle_text(open_, noun="队伍栏"):
    """收起 / 展开那个按钮（模板 1726 行那句「收起右边的队伍栏」）。"""
    return ("收起" if open_ else "展开") + "右边的" + noun


def side_open(stored, default=True):
    """右边那一栏收起来过没有（模板 22 行 localStorage 那个 `evo-watch-side`）。"""
    if stored is None:
        return bool(default)
    return str(stored) != "0"


# ---------- 选人和轮询（模板 1605–1662）----------
def auto_pick(players, state, platforms, failed, accounts, login):
    """还没选人时自动选谁（模板 1619–1624）：先挑能在窗口里播的，都没有就第一位在播的。"""
    live = [player for player in players or [] if is_live(state, player.get("id"))]
    if not live:
        return None
    for player in live:
        if can_play(player, state, platforms, failed, accounts, login) or can_embed(player, state, platforms):
            return player.get("id")
    return live[0].get("id")


def select_into(slots, focus, id_):
    """点一位（模板 1605–1616）：已经在别的格子里就选中那一格，不放两遍。"""
    for index, slot in (slots or {}).items():
        if slot == id_:
            return {"slots": slots, "focus": index, "sel": id_, "closed": False, "moved": True}
    out = dict(slots or {})
    out[focus] = id_
    return {"slots": out, "focus": focus, "sel": id_, "closed": False, "moved": False}


def tick_due(last_try, now=None, visible=True, gap=STATUS_SECONDS):
    """该不该问一次（模板 1659–1662）：页面看不见时不问，超过 60 秒没问就马上问。"""
    if not visible:
        return False
    return (now or time.time()) - float(last_try or 0) >= gap


def store_key(prefix, name=""):
    """localStorage 那些键（模板 308、889）。"""
    return f"{prefix}{name}"


def watch_view(players, teams=None, event=None, solo=False, noun=None, selected=None, status=None,
               login=None, accounts=None):
    """`watch_page_data()` 那一份给页面用的最小子集（模板 284–300 那个 `st` 初值）。"""
    by_id = {player.get("id"): player for player in players or []}
    return {
        "players": players or [],
        "by_id": by_id,
        "teams": teams or [],
        "event": event or {},
        "solo": bool(solo),
        # solo（主播名单）时默认叫「主播」：模板 47 行 {% set side_name = "主播栏" if solo else "队伍栏" %}
        "noun": noun or ("主播" if solo else NOUN_DEFAULT),
        "selected": selected,
        "status": status,
        "filter": "all",
        "layout": 1,
        "focus": 0,
        "grid": False,
        "main_open": False,
        "closed": False,
        "failed": False,
        "slots": {0: selected},
        "recent": [],
        "play_failed": {},
        "unreachable": {},
        "quality": {},
        "embed_hint_closed": {},
        # 要登录才能看高画质的平台（模板 832 那个 `data.login` / `data.accounts`）：
        # `{平台: {"window": …}}` 和 `{平台: {"logged_in", "name"}}`
        "login": login or {},
        "accounts": accounts or {},
    }


# ==================== 播放器和多屏格子那半边（第 44 轮）====================
# 模板 esports_watch.html 的 503–735（多屏格子）和 1137–1455（Evo 自己的播放器）。
# mpegts.js 那 270 KB 不用了：QtMultimedia 的 QVideoWidget 自带 FFmpeg，FLV（斗鱼）和 MPEG-TS（抖音、
# 登录了的 B站、Twitch 经本机中转）都能直接放。

CELL_MAX = 4  # 最多四格（slot 0–3：问播放地址、弹幕时带的 s，后台每路一格）
BAR_HIDE_MS = 4000  # 鼠标在画面上一动，控制条露 4 秒
BAR_AGAIN_MS = 1000  # 该藏的时候有情况（暂停、菜单开着、鼠标在控制条上）：等 1 秒再看
DM_MAX_LEN = 60  # 一条弹幕最多几个字（模板 953）
DM_MIN_SIZE = 12  # 字号下限（像素）
DM_SIZE_MIN = 14
DM_SIZE_MAX = 24
DM_SIZE_DIV = 40  # 字号按画面宽度算：宽 / 40
DM_ROW_GAP = 8  # 行高留的边距
DM_LANES = 5  # 最多几行

ICONS = ("play", "pause", "sound", "muted", "full", "close", "sliders", "refresh", "target")
# 九个图标 + 一个「弹」字。前九个是模板 1138–1148 那九个 SVG path 换成一个字符；
# `text` 是模板 1226 那个弹幕开关 —— 它不是图标，`el("button", "watch-ctl watch-danmaku-btn", "弹")`
# 里按钮上写的就是「弹」一个字（aria-label 才是「弹幕」）。
# ⚠ 第 99 轮：`IconBtn("text", "弹幕")` 建它的时候这张表里没有 `text`，`icon_glyph()` 返回空串 →
# 控制条右边那个开关**是一个 31×23 的空按钮**，只有鼠标移上去才知道是弹幕。
ICON_GLYPHS = {"play": "▶", "pause": "❚❚", "sound": "🔊", "muted": "🔇", "full": "⛶",
               "close": "✕", "sliders": "☰", "refresh": "↻", "target": "◎", "text": "弹"}
BAR_ORDER = ("play", "reload", "mute", "volume", "grow", "danmaku", "look", "quality", "full")

FAIL_PATTERNS = (
    (re.compile(r"HttpStatusCodeInvalid", re.IGNORECASE), "没取到视频"),
    (re.compile(r"Exception|Timeout|EarlyEof|Network", re.IGNORECASE), "连不上视频服务器或中途断了"),
    (re.compile(r"Format|Codec|Media|MSE", re.IGNORECASE), "这种视频放不了"),
)
TWITCH_DOWN_TITLE = "直播代理不可用，连不上 Twitch"
TWITCH_DOWN_TITLE_BARE = "啊哦，看起来你不具备看Twitch的“环境”，重试一下吧"
TWITCH_DOWN_TEXT = "你知道怎么做的，对吧"
TWITCH_DOWN_PROXY = "已开启直播独立代理（{display}），请确认代理软件已启动且节点可用。"
TWITCH_DOWN_PROXY_BARE = "已开启直播独立代理，但还没有填写有效的代理地址。"

CLOSED_TITLE = "直播已关闭"
EMPTY_TITLE = "这一格是空的"
LOADING_TITLE = "正在看谁在播…"
FAILED_TITLE = "没查到谁在播"
FAILED_TEXT = "可能是网络连不上，一分钟后会再试。"
EMPTY_TEXT = "在右边点一位在播的{noun}，就放进这一格。"
EMPTY_TEXT_NONE = "现在没有{noun}在播。"
CLOSED_TEXT = "想接着看，点下面的按钮，或者在右边换一位{noun}。"
CLOSED_TEXT_NONE = "在右边选一位在播的{noun}可以重新看。"
PICK_TEXT_BIG = "换到大屏"
PICK_TEXT = "选这一格"
AGAIN_TEXT = "继续看 {name}"
WAIT_TEXT = "正在连接{name}…"
SOUND_HINT = "点这里打开声音"

KEY_LOADING = "loading"
KEY_FAILED = "failed"
KEY_EMPTY = "empty"
KEY_CLOSED = "closed"
KEY_PLAY = "play"
KEY_EMBED = "embed"
KEY_DOWN = "down"
RANK_FILLED = 0
RANK_RECENT = 1000
RANK_EMPTY = 2000

VOLUME_STORE = "evo-watch-volume"
MUTED_STORE = "evo-watch-muted"
VOLUME_DEFAULT = 70


def icon_glyph(name):
    """控制条上那个图标用哪个字（模板 1138–1148 那九个 SVG path → 一个字符）。"""
    return ICON_GLYPHS.get(name, "")


def play_fail_text(detail):
    """后端回来的错翻成人话（模板 1569–1575 那三条正则，顺序一样：先「没取到视频」）。

    和第 43 轮那个 fail_text 不是一回事：那个是 renderFailed（模板 1577）里
    「退回了官方播放器」那句前缀，这个只有三条正则的翻译。**重名会互相盖掉**（陷阱 77）。
    """
    text = str(detail or "")
    for pattern, want in FAIL_PATTERNS:
        if pattern.search(text):
            return want
    return text or "没播成"


def twitch_down(proxy=None, detail=""):
    """连不上 Twitch 那一格：标题 + 正文（模板 680–689）。"""
    if proxy and proxy.get("enabled"):
        body = detail or (TWITCH_DOWN_PROXY.format(display=proxy.get("display", "")) if proxy.get("valid")
                          else TWITCH_DOWN_PROXY_BARE)
        return TWITCH_DOWN_TITLE, body
    return TWITCH_DOWN_TITLE_BARE, TWITCH_DOWN_TEXT


def down_buttons(proxy=None):
    """那底下两个按钮（模板 690–698）：「重试」总有一个；开了代理还多一个「检查代理设置」。"""
    out = ["重试"]
    if proxy and proxy.get("enabled") and proxy.get("settings_url"):
        out.append("检查代理设置")
    return out


def cell_key(player, status, live, focused, multi, layout=1, grid=False, closed=False, failed=False,
             has_status=True):
    """这一格现在「该显示什么」那个键（模板 703–808 那个 key）。

    **只在它变了的时候重画**：每分钟刷新状态时不能把正在播的画面重新加载一遍 —— 所以这个键要包含所有影响画面的东西，
    又不能包含「开播多久了」这种每分钟都变的。
    """
    if not has_status:
        return KEY_FAILED if failed else KEY_LOADING
    if closed:
        return f"{KEY_CLOSED}:{player.get('id', '') if player else ''}:{bool(live)}"
    if not player:
        if multi:
            return f"{KEY_EMPTY}:{bool(focused)}:{layout}:{bool(grid)}"
        return KEY_EMPTY
    if live:
        return f"{KEY_PLAY}:{player['id']}"
    return f"{KEY_EMBED}:{player['id']}"


def cell_state(key):
    """键的开头那一截（模板 598、1579 那些正则）。"""
    text = str(key or "")
    return text.split(":", 1)[0] if ":" in text else text


def is_playing(key):
    """真的在用 Evo 自己的播放器放（模板 598 那个 indexOf("play:") === 0）。"""
    return str(key or "").startswith(KEY_PLAY + ":")


def is_embed(key):
    return str(key or "").startswith(KEY_EMBED + ":")


def is_down(key):
    """那一格现在是「连不上」的界面（模板 1646 那个 /:down$/）。"""
    return str(key or "").endswith(":" + KEY_DOWN)


def empty_text(focused, any_live, noun="选手"):
    """空着那一格写什么（模板 727–733）。"""
    if not focused:
        return ""
    return EMPTY_TEXT.format(noun=noun) if any_live else EMPTY_TEXT_NONE.format(noun=noun)


def empty_button(big=False):
    """非选中那格给一个「选这一格」的按钮；三屏、四屏写「换到大屏」（模板 729）。"""
    return PICK_TEXT_BIG if big else PICK_TEXT


def closed_text(player, live, noun="选手"):
    """「直播已关闭」那格（模板 713–722）：标题、正文、还播着就给「继续看 X」。"""
    body = CLOSED_TEXT.format(noun=noun) if player else CLOSED_TEXT_NONE.format(noun=noun)
    again = AGAIN_TEXT.format(name=(player or {}).get("name", "")) if player and live else ""
    return CLOSED_TITLE, body, again


def rank(cell, recent, index):
    """换成更少的格子时谁留下（模板 646–649）：放着人的在前，再按最近当过主屏的先后。"""
    seen = list(recent or []).index(cell) if cell in (recent or []) else -1
    filled = RANK_FILLED if cell else RANK_EMPTY
    return filled + (seen if seen >= 0 else RANK_RECENT + int(index))


def keep_cells(cells, count, recent):
    """留下哪几格（模板 650）：回留下那些格原来的下标。"""
    order = sorted(range(len(cells)), key=lambda i: rank(cells[i], recent, i))
    return order[:max(0, int(count))]


def settle_cells(cells, count, recent):
    """换成几格以后剩下的样子（模板 644–661）。

    留下的照原来的先后排、**不挪动**（挪了嵌入的平台播放器会重新加载）；格子的 index 重排 0..n-1。
    """
    total = len(cells)
    if total <= int(count):
        return {"cells": list(cells), "layout": int(count), "moved": False}
    keep = keep_cells(cells, count, recent)
    out = [cells[i] for i in sorted(keep)]
    recent_left = [cell for cell in (recent or []) if cell in out]
    return {"cells": out, "layout": int(count), "moved": True, "keep": keep, "recent": recent_left}


def focus_after_settle(was, kept):
    """换成更少的格子以后选中哪一格（模板 658）：选中的那格留下了就还是它，否则第一格。"""
    return list(kept).index(was) if was in kept else 0


def hold_bar(paused=False, waiting=False, menu=False, look=False, hover=False, keyboard=False):
    """控制条一直显示的那六个条件（模板 1292 那个 holdBar）。"""
    return bool(paused or waiting or menu or look or hover or keyboard)


def bar_wants_hide(**kwargs):
    """该藏的时候有情况就先等 1 秒再看（模板 1298）。"""
    return hold_bar(**kwargs)


def bar_delay(hiding, **kwargs):
    """藏之前等多久：真该藏 0，有情况 1000，刚露出来 4000（模板 1299、1304）。"""
    if hiding:
        return BAR_AGAIN_MS if bar_wants_hide(**kwargs) else 0
    return BAR_HIDE_MS


def volume_of(stored=None, default=VOLUME_DEFAULT):
    """音量条那个值 → 0–1 的音量（模板 1188 那个 parseInt(...) / 100 || 0，还要夹在 0–1）。"""
    try:
        got = float(stored if stored is not None else default)
    except (TypeError, ValueError):
        got = float(default)
    return min(1.0, max(0.0, got / 100.0))


def volume_text(volume):
    """音量条那个值（0–1 → 0–100 的整数）。"""
    return str(int(round(min(1.0, max(0.0, float(volume))) * 100)))


def muted_of(stored=None):
    return (stored if stored is not None else "0") == "1"


def muted_store(muted):
    return "1" if muted else "0"


def muted_text(muted):
    """静音那个按钮的悬停（模板 1248）。"""
    return "打开声音" if muted else "静音"


def play_text(paused):
    """播放 / 暂停那个按钮的悬停（模板 1254）。"""
    return "播放" if paused else "暂停"


def sound_icon(muted, volume):
    return "muted" if (muted or float(volume) == 0) else "sound"


def cell_muted(muted_all, multi, index, focus):
    """这一格该不该静音（模板 618 那个 off || (multi() && cell.index !== st.focus)）。"""
    return bool(muted_all or (multi and index != focus))


def quality_text(items, selected=None):
    """清晰度菜单那几项的文字；selected 那个打勾。"""
    out = []
    for item in items or []:
        if isinstance(item, dict):
            got = str(item.get("id"))
            name = item.get("name")
        else:
            got, name = str(item), str(item)
        out.append(("✓ " if selected is not None and got == str(selected) else "  ") + str(name))
    return out


def quality_enabled(items):
    """没取到清晰度清单时那个按钮是灰的（模板 1211）。"""
    return bool(items)


def danmaku_font(width, size_pct):
    """字号（模板 947）：max(12, round(max(14, min(24, round(宽 / 40))) * 字号 / 100))。"""
    base = max(DM_SIZE_MIN, min(DM_SIZE_MAX, int(round(float(width) / DM_SIZE_DIV))))
    return max(DM_MIN_SIZE, int(round(base * float(size_pct) / 100.0)))


def danmaku_rows(width, height, area_pct, size_pct):
    """分几行（模板 948）：max(1, floor((高 * 区域% - 8) / 行高))。"""
    pct = DM_AREAS[min(len(DM_AREAS) - 1, max(0, int(area_pct) - 1))]
    line = danmaku_font(width, size_pct) + DM_ROW_GAP
    span = float(height) * pct / 100.0 - DM_ROW_GAP
    return max(1, int(span // line))


def danmaku_lane(rows_used, width, now, durations):
    """挑一行（模板 950–956）：这一行的上一条已经飘出画面左边了就用它；都占着回 -1（不显示）。"""
    for index, since in enumerate(rows_used):
        if index < len(durations) and now - float(since) >= float(durations[index]):
            return index
    return -1


def danmaku_item(text):
    """一条弹幕的文字（模板 953 那个 String(text).slice(0, 60)）。"""
    return str(text)[:DM_MAX_LEN]


def danmaku_duration(speed_pct):
    """飘过画面要多少毫秒（模板 958 那个 DM_SPEEDS[dm.speed - 1]）。"""
    return DM_SPEEDS[min(len(DM_SPEEDS) - 1, max(0, int(speed_pct) - 1))]


def danmaku_speed(width, own, duration_ms):
    """每秒走几个像素（模板 958 那个 (width + own) / duration）。"""
    span = float(width) + float(own)
    if span <= 0 or float(duration_ms) <= 0:
        return 0.0
    return round(span / (float(duration_ms) / 1000.0), 2)


def cell_title(player, room=None):
    """画面左上角那个：平台和房间号（2026-11-21 用户要的：去掉「直播中」三个字）。

    单屏时**不标**（样式表里藏起来，写在播放器下面主播名字那一块）；多屏和全屏时每格照旧标着。
    """
    name = (player or {}).get("platform_name") or (player or {}).get("platform") or ""
    return f"{name} {room}" if room else name


def cell_chips(player, room=None, multi=True, fullscreen=False):
    """这一格画面上要不要标（模板 531 那个单屏时 hidden = true）。"""
    if multi or fullscreen:
        return [{"dot": True, "text": cell_title(player, room)}]
    return []


def wait_text(name):
    return WAIT_TEXT.format(name=name)


__all__ += [
    "CELL_MAX", "BAR_HIDE_MS", "BAR_AGAIN_MS", "DM_MAX_LEN", "DM_MIN_SIZE", "DM_SIZE_MIN", "DM_SIZE_MAX",
    "DM_SIZE_DIV", "DM_ROW_GAP", "DM_LANES", "ICONS", "ICON_GLYPHS", "BAR_ORDER", "FAIL_PATTERNS",
    "TWITCH_DOWN_TITLE", "TWITCH_DOWN_TITLE_BARE", "TWITCH_DOWN_PROXY", "TWITCH_DOWN_PROXY_BARE",
    "CLOSED_TITLE", "EMPTY_TITLE", "LOADING_TITLE", "FAILED_TITLE", "FAILED_TEXT", "EMPTY_TEXT",
    "EMPTY_TEXT_NONE", "CLOSED_TEXT", "CLOSED_TEXT_NONE", "PICK_TEXT_BIG", "PICK_TEXT", "AGAIN_TEXT",
    "WAIT_TEXT", "SOUND_HINT", "KEY_LOADING", "KEY_FAILED", "KEY_EMPTY", "KEY_CLOSED", "KEY_PLAY", "KEY_EMBED",
    "KEY_DOWN", "RANK_FILLED", "RANK_RECENT", "RANK_EMPTY", "VOLUME_STORE", "MUTED_STORE", "VOLUME_DEFAULT",
    "icon_glyph", "play_fail_text", "twitch_down", "down_buttons", "cell_key", "cell_state", "is_playing", "is_embed",
    "is_down", "empty_text", "empty_button", "closed_text", "rank", "keep_cells", "settle_cells",
    "focus_after_settle", "hold_bar", "bar_wants_hide", "bar_delay", "volume_of", "volume_text", "muted_of",
    "muted_store", "muted_text", "play_text", "sound_icon", "cell_muted", "quality_text", "quality_enabled",
    "danmaku_font", "danmaku_rows", "danmaku_lane", "danmaku_item", "danmaku_duration", "danmaku_speed",
    "cell_title", "cell_chips", "wait_text",
]
