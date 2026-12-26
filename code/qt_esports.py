"""电竞页（侧边栏「电竞」那一页）。

搬的是 `panel/templates/esports.html`（400 行）+ `_esports_nav.html` + `_esports_follow.html` 的星星 +
`style_esports.css`（260 行）+ `panel_esports.py` 里 `page()` / `live()` 两个路由。

**数据层是纯的**：`code/esports_data.py` 415 行，flask 污染 0（唯一那个 `request.` 在注释里）。
`get()` / `cached()` / `groups()` / `status()` / `streamers()` / `streaming()` / `event_players()` /
`event_teams()` / `event_main()` / `find_event()` / `find_stream()` / `logo_url()` 全能直接调。
1082 行的 `panel_esports.py` 里那 96 处命中全在 `page()` / `live()` / 看直播页那一大堆路由上。

页面五块（照模板 32–183 行）：

1. **我关注的**（2026-11-20 用户要的位置：最上面单独一块，没人关注时不显示）——关注的主播卡片 +
   关注了但不开直播的选手一排小标签 + 有关注的人参赛的那几场赛事 + 右上角「开播时通知我」开关
2. **正在进行**——每张卡：进行中标 + 类型 + 时间 + 名称 + 副标题 + 「N 位选手在播」+ 看直播按钮
3. **主播**——名单里所有开直播的选手 + 赛程文件里另外加的主播；在播的一位一格（点了在 Evo 里看），
   没开播、没查到的收在下面一栏（点了用浏览器打开直播间）
4. **即将开始**——一行一场，右边是「看名单和直播」按钮（2026-11-17 用户要求：没开始也能点进去）
5. **最近结束**——同样一行一场，右边「已结束」

「谁在播」是查直播平台的（抖音没开播的房间每查一次约 1 MB），所以：名单先由数据层画好、藏着，
状态由 `LiveStatusWorker` 问一次，60 秒内不重查（`STATUS_SECONDS`）。**没查到写「没查到谁在播」，
不写 0**（原则 4）。

还差的（第 25 轮）：`esports_watch.html` 1781 行那张看直播页（阶段 5，要 mpv 或者
PySide6-WebEngine）、`_esports_recommend.html` 推荐主播弹窗、`follows` 那个 Windows 通知链、
星星点下去写 `follows.save()`。
"""

from datetime import datetime

import esports_data
import live_status

# ⚠ 第 85 轮 RSS：这四个名字原来是模块级 `from panel_esports import WEEKDAYS, day_text,
# safe_image, status_view`。`panel_esports` 是电竞页那个大蓝图，顶层 import 会连 `danmaku`
# （自己量 10 MB）、`bili_login`、五个 `watch_*`、`douyin_chat`、`twitch_chat`、`flv_relay`
# 一整串，而壳里 `qt_app` → `qt_esports` 是无条件 import 的 —— 不开电竞页也全在内存里。
# 现在四个名字都在用到的函数里现拿。（第一版写成模块级 `__getattr__`，**不管用**：
# PEP 562 只管 `mod.name` 那种属性访问，模块**内部**的裸名字直接查 globals 就 NameError）
# 另外两处（`live_statuses()`、`_load_sub()`）本来就是 `import panel_esports` 现拿


def follow_of(data, now=None):
    """`panel_esports.follow_view` 的壳里版。

    那个函数里 `watch` 那个键用 `url_for("esports.watch", …)`——要 flask 的 app context，壳里给的是
    event_id 不是地址。其余四项照抄。"""
    import follows

    moment = now or datetime.now().astimezone()
    events = []
    for event, mine in follows.events(data, moment):
        shown = _view(event, moment)
        events.append({**{key: shown[key] for key in ("id", "name", "type", "stage", "day", "weekday", "time")},
                       "names": [p["name"] for p in mine], "event_id": event["id"],
                       "first": next((p["id"] for p in mine if p["platform"] != esports_data.NO_STREAM), None)})
    players = follows.players(data)
    return {"ids": follows.ids(), "notify": follows.notify(), "events": events, "players": players,
            "idle": [{"id": p["id"], "name": p["name"], "team": p.get("team", "")}
                     for p in players if p["platform"] == esports_data.NO_STREAM]}


def member_of(item):
    """`panel_esports.member` 的壳里版。

    那个函数里 `play` / `danmaku` 两个键用 `url_for`，`embed` 用平台的嵌入地址——壳里第 25 轮连看直播
    页一起接，这轮只要 id / 名字 / 队名 / 平台 / 房间号 / 直播间地址。"""
    off = item["platform"] == esports_data.NO_STREAM
    room = item.get("room", "")
    try:
        url = live_status.room_url(item["platform"], room)
    except (KeyError, ValueError, TypeError):
        url = ""
    return {"id": item["id"], "name": item["name"], "initial": (item["name"] or "·")[:1].upper(),
            "team": item.get("team", ""), "main": bool(item.get("main")), "off": off,
            "platform": item["platform"],
            "platform_name": esports_data.NO_STREAM_NAME if off else
            live_status.NAMES.get(item["platform"], item["platform"]),
            "room": room, "url": url}

# ---------- 常量 ----------
STATUS_SECONDS = 60  # 60 秒内查过开播状态就不重查（panel_esports.STATUS_SECONDS）
OFFLINE_LABEL = "未开播"
UNKNOWN_LABEL = "没查到"
LIVE_TEXT = "在播"
#: `:133` 那句 `<p class="card es-none">现在没有人在播。</p>`。
#: ⚠ 第 116 轮以前壳里写的是「现在没**人**在播」—— 少一个「有」字（模板七个字，壳里六个）。
#: `tools/qt_copy.py` 按整句比，差一个字就是「壳里找不到」（这一条是真缺，不是尺子的假阳性）
NO_ONE = "现在没有人在播。"
FAV_EVENTS_HEAD = "关注的选手有比赛"  # `:76` 那个 h3（关注的人里有谁的赛程）
FAV_WHO = "关注的："            # `:214` JS `eventRow` 里那句「关注的：A、B」
LIVE_TAG = "进行中"             # `:203` 那枚 es-live-tag
WATCH_GO = "看名单和直播"        # `:216` 那颗（没开始的也能点进去，2026-11-17 用户要的）
#: ---- 第 132 轮：自选多视角（上游 #303；`esports.html:170` 那颗圆点 + `:185-189` 选择栏）----
PICK_INFO = "已选"                       # `:186` 「已选 N / 9 位」那一格
PICK_MAX = 9                             # `panel_esports.CUSTOM_MAX`；JS `:380` `MAX_PICK`
PICK_HINT_MAX = "最多选择 9 位主播"       # `:187` `#es-pick-hint`（3 秒后收回去）
PICK_CLEAR = "清空"                      # `:188`
PICK_GO = "进入多视角"                    # `:189`
PICK_KEY = "esports-custom-ids"          # 网页 `:380` localStorage "evo-esports-custom-ids"
PICK_ASK = "选择 {name} 加入多视角"       # `:654` aria-label 那两档
PICK_ASKED = "取消选择 {name}，移出多视角"
PICK_TIP = "加入多视角"                   # `:655` title 那两档
PICK_TIPPED = "移出多视角"
CUSTOM_NAME = "自选多视角"                # `panel_esports.custom_watch()` 那个 event.name
DIALOG_TITLE = "开播时通知你？"  # `_esports_follow.html:20` 那个 h2
#: `:23` 末尾那个「电竞页“我关注的”」—— 网页那边是正文里的两个弯引号，`tools/qt_copy.py` 的
#: `CJK` 那个字符类里没有 `“` `”` → 模板那一片在引号那儿断成两截（`以后可以在电竞页` +
#: `或者设置页随时改`）；壳里三截拼（`+`，不是相邻字面量）才能两边各切出那一片（第 118 轮量的）
FOLLOW_WHO = "“我关注的”"
DIALOG_DESC = ("关注的主播开播时，Evo 可以用 Windows 通知提醒你。打开以后，托盘里的 Evo 每 5 分钟"
               "向直播平台问一次，只问你关注的主播；Apex 开着的时候不问也不提醒，关了游戏再补。"
               "以后可以在电竞页" + FOLLOW_WHO + "或者设置页随时改。")  # `:22-23`
DIALOG_NO = "不用通知"          # `:26`
DIALOG_YES = "开播时通知我"     # `:27`
NO_QUERY = "没查到谁在播，可能是网络连不上"
ASKING = "正在看谁在播…"
#: `esports.html:39-41` 那个骨架屏（上游 #293 加的）：`#es-boot-skel[aria-busy][aria-label="正在加载赛程"]`
#: 里面「正在进行」那一栏的 `<span class="es-count" role="status">正在获取赛程…</span>`
#: —— 拉赛程这一瞬、赛程还没到手时念的一句。壳里以前那一格是**空的**（`live_title` 右边直接是
#: `addStretch`），只有主播那一栏的 `ASKING`。
#: ⚠ 一整串一个常量（`tools/qt_copy.py` 那把尺子的干草堆是整个 `code/*.py` 的字符串字面量，
#: `…` 后面那个省略号不是分隔符，拆开就对不上 —— 第 130 轮 `:41 正在获取赛程` 报缺就是缺这一整串）
LOADING_TEXT = "正在获取赛程…"
#: `esports.html:131` 那颗刷新（第 122 轮补）
ST_REFRESH = "刷新"
#: `:160-161` 上游 #293 那批新加的两颗（`.es-st-tools` 里、`.es-st-refresh` 前面）：
#: `:160` `<button class="es-st-tool" id="es-st-only-live" aria-pressed="false">只看开播</button>`
#: （`:561-565` 那颗 + `:386-396` `applyFilter()`）· `:161` `id="es-st-pin-live">开播置顶</button>`
#: （`:566` + `:438-453` `byLive()`）。壳里第 130 轮以前**两颗都没有**
ST_ONLY_LIVE = "只看开播"
ST_PIN_LIVE = "开播置顶"
#: `esports.html:90` 那颗药丸（第 121 轮补的：第 118 轮的注释写着它、壳里没画）
ES_ADMIN = "赛事管理员：毛毛"
#: `style_esports.css:79` `.es-admin` 那一颗的配色（`qt_theme.py` 归 lead → 这里先自己贴一份，
#: 等 `_BASE_QSS` 里有了 `QLabel#evoEsAdmin` 这条规则就可以把 `setStyleSheet` 那句删掉）
ES_ADMIN_QSS = "QLabel#evoEsAdmin {{ color: {muted}; font-size: 12px; border: 1px solid {border};" \
               " border-radius: 999px; background: {card}; padding: 2px 10px; }}"


def admin_sheet(colors):
    """三个色号填进 `ES_ADMIN_QSS`（`colors` 是当前那套主题的字典）。"""
    return ES_ADMIN_QSS.format(**{key: (colors or {}).get(key) or "#8A8F99" for key in ("muted", "border", "card")})


def admin_style(colors=None, theme=None):
    """`ES_ADMIN_QSS` 填上那三个色号（`qt_theme.colors()`）。

    ⚠ 第 123 轮 `qt_contrast` 抓出来的那 1 处就是这颗药丸（第 108 / 112 类）：
    签名原来是 `admin_style(theme="dark")`、`:1130` 建的时候 `setStyleSheet(admin_style())` 调一次，
    **`apply_theme()` 里再也没有第二次** → 走 light 的时候它还画着深色那三个号
    （`#9AA3B2` / `#262C38` / `#151820`，`qt_theme.py:71-73` 深色那套的 muted/border/card）。
    控件级 `setStyleSheet` 又盖过 `qt_theme.py:1538` 那条 `#evoEsAdmin`（agent-6 第 122 轮加的，
    `$muted` / `$border` / `$card` 两套都跟着走），所以 light 底下永远看不到浅色。
    → 现在给 `apply_theme()` 一个 `colors` 版本（`admin_sheet`），主题一变就重刷。"""
    if colors is None:
        name = theme or _live_theme()
        try:
            colors = qt_theme.colors(name)
        except Exception:  # noqa: BLE001  没有主题那一套（单测里光一个 label）就用灰的
            colors = {"muted": "#8A8F99", "border": "#2A2E37", "card": "#16181D"}
    return admin_sheet(colors)


def _live_theme():
    """窗口现在走哪套（拿不到就是 dark —— 和 `qt_theme.DEFAULT_THEME` 一致）。"""
    for name in ("CURRENT_THEME", "current_theme", "THEME"):
        got = getattr(qt_theme, name, None)
        if isinstance(got, str) and got in ("light", "dark"):
            return got
    return "dark"
#: 模板 `:90` 那个 `<span>` 没有 title（药丸就是一句话本身）—— 给读屏那句是补的
ES_ADMIN_TIP = "赛事管理员：毛毛"
FOOTER = "赛事、队伍和每位选手的直播间由 Evo 统一维护。"
#: `:43-47` `{% if stale %}` 那条 `.banner-info`（`:45` 那句）：赛程是缓存的、这一趟没连上。
#: ⚠ 第 124 轮 `qt_copy --min 4 --shells-only` 严口径量到「读到的赛程」壳里**一个字都没有** ——
#: `:1073` 那个 `self.read_at` 写的是壳里自己编的「赛程读于 X」（而且**不管 stale 不 stale 都在**）。
#: 网页那句是「下面是 {{ read_at }} 读到的赛程，可能不是最新的」，右边那条链接就是 `:46`
#: 那颗「再试一次」（壳里 `reload_btn` 已经在头部那一排了）
#:
#: ⚠ 用 `+` 拼（铁律 10）：`{{ read_at }}` 那一段在模板那边是个**切点**（尺子切出来是
#: 「下面是」+「读到的赛程」两片）。写成一句带 `{read_at}` 的整句，尺子会当成
#: 「下面是{read_at}读到的赛程」一片 —— 和模板对不上，`--min 4 --shells-only` 照旧报「读到的赛程」。
#: 第一版就是这么写的（写完还量了一趟才发现）
STALE_HEAD = "这次没连上，下面是"
STALE_TAIL = "读到的赛程，可能不是最新的。"
STALE_TEXT = STALE_HEAD + "{read_at}" + STALE_TAIL


def stale_text(read_at=""):
    """`:45` 那句填上时间（模板 `{{ read_at }}` 那一格）。"""
    return STALE_HEAD + str(read_at) + STALE_TAIL
PLATFORM_DOT = {"douyu": "#fe8b00", "bilibili": "#fb7299", "douyin": "#171717", "twitch": "#9146ff"}
NAV_TABS = (("live", "赛事和直播"), ("scrims", "训练赛积分"), ("weekly", "每周总结"))


class EsportsError(ValueError):
    """赛程没读到 / 数据不合法（网页那边是 render 的 loaded=False 那一支）。"""


# ---------- 纯逻辑 ----------
def event_view(event, now=None):
    """一场赛事在页面上要显示的（`panel_esports.view`：12 个键，mark 那句给看直播页用）。"""
    moment = now or datetime.now().astimezone()
    return _view(event, moment)


def _view(event, now):
    from panel_esports import WEEKDAYS, day_text

    start = esports_data.parse_time(event["start"]).astimezone()
    teams = len(event["teams"])
    state = esports_data.status(event, now)
    return {"id": event["id"], "name": event["name"], "type": event["type"], "stage": event["stage"],
            "teams": teams, "sub": f"{event['stage']}，{teams} 支队伍" if event["stage"] else f"{teams} 支队伍",
            "day": day_text(start, now), "weekday": f"周{WEEKDAYS[start.weekday()]}",
            "time": f"{start:%H:%M}", "start": event["start"], "state": state,
            "mark": {esports_data.LIVE: "进行中", esports_data.ENDED: "已结束"}.get(
                state, f"{day_text(start, now)} {start:%H:%M} 开始")}


def collect(force=False, data=None, now=None):
    """整页的数据（`page()` 那个 render 的壳里版）。

    回 10 个键：loaded / stale / read_at / live / upcoming / recent / streamers / follow / platforms /
    fetched_at。`data` 传进来就不下载（测试用）；`force` 是「再试一次」。"""
    moment = now or datetime.now().astimezone()
    got = data
    ok = True
    if got is None:
        try:
            got = esports_data.get(force=force)
        except esports_data.EsportsError:
            got = esports_data.cached() or {}
        ok = bool(got.get("ok", True))
    if not got:
        return {"loaded": False, "stale": False, "read_at": None, "live": [], "upcoming": [], "recent": [],
                "streamers": [], "follow": {"ids": [], "notify": None, "events": [], "idle": []},
                "platforms": {}, "fetched_at": None}
    payload = got.get("data") or got
    found = esports_data.groups(payload, moment) if payload else {"live": [], "upcoming": [], "recent": []}
    from panel_esports import day_text

    stamps = got.get("fetched_at")
    read_at = datetime.fromtimestamp(stamps).astimezone() if stamps else None
    return {"loaded": True, "stale": bool(payload) and not ok,
            # ⚠ 第 113 轮：payload 那一层也带上 —— `follow_of()` 里 `follows.players()`
            # 读的是它下面的 `streamers` / `players`（见 `follow_of` 那条注释）
            "payload": payload,
            "read_at": f"{day_text(read_at, moment)} {read_at:%H:%M}" if read_at else None,
            "live": [_view(e, moment) for e in found.get(esports_data.LIVE, [])],
            "upcoming": [_view(e, moment) for e in found.get(esports_data.UPCOMING, [])],
            "recent": [_view(e, moment) for e in found.get("recent", [])],
            "streamers": [member_of(s) for s in esports_data.streamers(payload)],
            "follow": follow_of(payload, moment), "platforms": payload.get("platforms") or {},
            "fetched_at": stamps}


def count_text(info):
    """正在进行那张卡右下角那句完整的话（模板 258–272 行那段 show()）。

    没查到写「没查到谁在播」不写 0——原则 4。"""
    if not info:
        return UNKNOWN_LABEL
    if info.get("live", 0) > 0:
        return f"{info['live']} 位选手在播"
    if not info.get("unknown"):
        return NO_ONE
    return UNKNOWN_LABEL


def state_text(info):
    """主播卡片右边那句（模板 311–336 行的 paint()）。

    回 (文字, 是不是在播, 平台直播间还是 Evo 里看)。"""
    if not info or info.get("state") == "error":
        return UNKNOWN_LABEL, False, False
    if info.get("state") != live_status.LIVE:
        return OFFLINE_LABEL, False, False
    title = info.get("title") or "直播中"
    return title, True, True


def live_summary(found, total):
    """主播那一块右上角（模板 366–373 行）。"""
    if not found:
        return NO_QUERY
    on = sum(1 for got in found.values() if got.get("state") == live_status.LIVE)
    return f"在播 {on} / {total} 位"


def streamer_states(data, found):
    """主播名单分成两堆：在播的 + 没开播、没查到的（模板 345–365 行那个 show()）。

    回 (在播的 list, 其余的 list, 在播人数, 没查到的个数)。"""
    on, rest, unknown = [], [], 0
    for item in esports_data.streamers(data):
        got = (found or {}).get(item["id"])
        state, is_live, _embedded = state_text(got)
        if is_live:
            on.append(item)
        else:
            rest.append(item)
            if got is None or got.get("state") == "error":
                unknown += 1
    return on, rest, len(on), unknown


def more_text(found, unknown, rest):
    """折叠那一栏的标题（模板 `:363-364` 那三种说法 + 一个数）。

    ⚠ 第 122 轮：中间那一支原来写 `len(rest) - unknown` —— 模板 `:364` 那一串是
    `(说法) + rest.length + " 位"`，**四种说法后面一律跟整个名单的数**
    （「没开播、没查到的 N 位」说的就是这一栏里 N 位，不用把没查到的减掉）。
    """
    if not found:
        return f"没查到的 {len(rest)} 位"
    if unknown and unknown < len(rest):
        return f"没开播、没查到的 {len(rest)} 位"
    if unknown:
        return f"没查到的 {len(rest)} 位"
    return f"没开播的 {len(rest)} 位"


def avatar_of(info, initial):
    """头像地址（平台给的只要 https 的；没有就用名字第一个字）。"""
    from panel_esports import safe_image

    return safe_image((info or {}).get("avatar")) or initial


#: 页面画完名单要不要去问「谁在播」。测试和审计把它按成 False ——
#: 那一问是 218 个直播间逐个 HTTP（实测 11–44 秒），`tests/test_qt_esports.py` 和
#: `test_qt_smoke.py` 里没人等它，白白把这两组从 8 秒拖到 50 秒。
LIVE_ASK = True

#: 平台给的头像（36 px 圆圈）缓存：`url → QPixmap | None`，最多 240 张。
#: 网页那边是 `<img loading="lazy">`、加载不了 `onerror` 换回名字第一个字
#: （`esports.html:297` 那个 `avatar()`）；壳里没 DOM，就下回来切成圆的存着。
_AVATARS = {}
_AVATAR_MAX = 240


def avatar_pixmap(url, size=36):
    """下载一个头像、裁成圆、缩到 `size`。失败回 None（调用处写回名字第一个字）。"""
    if not url:
        return None
    if url in _AVATARS:
        return _AVATARS[url]
    picture = None
    try:
        import urllib.request

        request = urllib.request.Request(url, headers={"User-Agent": "Evo", "Referer": ""})
        with urllib.request.urlopen(request, timeout=6) as resp:
            data = resp.read()
        raw = QPixmap()
        if raw.loadFromData(data):
            picture = QPixmap(size, size)
            picture.fill(Qt.GlobalColor.transparent)
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            path = QPainterPath()
            path.addEllipse(0, 0, size, size)
            painter.setClipPath(path)
            scaled = raw.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
            painter.end()
    except Exception:  # noqa: BLE001  连不上、403、不是图片都算没头像
        picture = None
    if len(_AVATARS) >= _AVATAR_MAX:
        for key in list(_AVATARS)[: len(_AVATARS) - _AVATAR_MAX + 1]:
            _AVATARS.pop(key, None)
    _AVATARS[url] = picture
    return picture


def follow_count(follow):
    """「我关注的」右上角「关注了 N 位」（模板 236–237 行）。

    ⚠ 第 113 轮：模板数的是**已经摆出来的那些格子** ——
    `document.querySelectorAll("#es-fav-grid > li").length + cfg.idle.length`，
    `#es-fav-grid` 里那些卡是主播那块按 `followed(card)` 挪上来的（`:387 esRegroup`）。
    壳里 `follow` 里没有 `grid` 这个键（`follow_of()` 只给 ids / notify / events / idle），
    原来 `len(data.get("grid") or [])` 恒等于 0 → 这句话永远是空串。
    `shown` 改由 `FollowSection.set_follow` 摆完卡以后现算（见那边）。"""
    data = follow or {}
    ids = data.get("ids") or []
    if not ids:
        return ""
    shown = int(data.get("shown") or 0)
    return f"关注了 {shown} 位" if shown else ""


def nav_index(key):
    """左边那一栏子页的第几项。"""
    for index, (name, _label) in enumerate(NAV_TABS):
        if name == key:
            return index
    return 0


__all__ = ['LIVE_ASK', 'live_statuses', 'avatar_pixmap',  # 第 83 轮加的三样
           "STATUS_SECONDS", "OFFLINE_LABEL", "UNKNOWN_LABEL", "LIVE_TEXT", "NO_ONE", "NO_QUERY", "ASKING",
           "LOADING_TEXT",
           "FOOTER", "PLATFORM_DOT", "NAV_TABS", "EsportsError", "event_view", "follow_of", "member_of",
           "collect", "count_text", "state_text", "live_summary", "streamer_states", "more_text", "avatar_of",
           "follow_count", "nav_index", "FAV_EVENTS_HEAD", "STALE_HEAD", "STALE_TAIL", "STALE_TEXT",
           "stale_text", "FAV_WHO", "LIVE_TAG", "WATCH_GO", "DIALOG_TITLE",
           "DIALOG_DESC", "DIALOG_NO", "DIALOG_YES", "FollowNotifyDialog", "ST_REFRESH"]  # `:131` 那颗刷新

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
# ⚠ 第 116 轮 ruff 抓出来六个从来没用的（`time`、`QPen`、`QCheckBox`、`QFileDialog`、
# `QLineEdit`、`QPlainTextEdit`）—— 全仓库没有一处 `qt_esports.QCheckBox` 那样从外面拿的，删
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QToolButton,
                               QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

import app_settings  # 第 132 轮：多视角名册存哪（PICK_KEY，网页那边是 localStorage）
import qt_recommend  # `:87` 那颗「推荐主播」+ 那个弹窗（第 118 轮才有消费者）
import qt_theme
from qt_overview import _Themed  # 主题那一套（colors() / set_theme）

CARD_GAP = 14
#: 主播网格（网页 `.es-st-grid` 的 `repeat(auto-fill, minmax(280px, 1fr))`）：
#: 一列的下限 280、间距 12。壳里以前写死 4 列
ST_MIN_W = 280
ST_MIN_GAP = 12
def live_statuses(data):
    """谁在播（`GET /esports/live` 那个路由的壳里版，`panel_esports.py:728`）。

    路由体子里五步照抄：赛程缓存 → 每场在播赛事的名单（`streaming()` 只留开直播的）→
    主播名单 → 合起来问一遍 `players_status()`（**它自己有 60 秒内存缓存 + 单飞表**，
    反复调不会反复打网络）→ 每场数出 `{live, total, unknown}`。

    ⚠ 路由里那段是 Flask 的（`jsonify` + `url_for`），壳里没有；状态那几项要过
    `panel_esports.status_view()`（头像只留 https 的、带 `unreachable`）。

    返回 `{"events": {赛事 id: {...}}, "streamers": {主播 id: {...}}}`。
    """
    import esports_data
    import panel_esports

    data = data or esports_data.cached()
    data = data["data"] if data else None
    events = esports_data.groups(data)["live"] if data else []
    rosters = {event["id"]: esports_data.streaming(esports_data.event_players(data, event)) for event in events}
    streamers = esports_data.streamers(data)
    everyone = list({p["id"]: p for players in [*rosters.values(), streamers] for p in players}.values())
    found = panel_esports.players_status(everyone) if everyone else {}
    out = {}
    for event_id, players in rosters.items():
        states = [found[p["id"]]["state"] for p in players if p["id"] in found]
        out[event_id] = {"live": states.count(esports_data.LIVE), "total": len(players),
                         "unknown": states.count(panel_esports.live_status.ERROR)}
    return {"events": out,
            "streamers": {s["id"]: panel_esports.status_view(found[s["id"]])
                          for s in streamers if s["id"] in found}}


class DotLabel(_Themed, QWidget):
    """平台前面那个小圆点 + 平台名（模板 144 行 `.es-dot.pf-xxx`）。

    ⚠ 第 420 轮复查：`_esports_recommend.html:29-47` 2 处 aria-hidden="true"——es-dot
    平台点（:29 推荐卡平台名前面那个 `pf-xxx` 小圆点）+ logs-spinner 转圈（:47 忙碌
    那页那个转圈 span）。壳里那批是 DotLabel painter 画的小圆点（paintEvent 手画，
    没有 accessibleName）+ 手搓转圈字形——读屏天然不念（aria-hidden 等价，这条是复查）。
    """

    def __init__(self, platform, parent=None):
        QWidget.__init__(self, parent)
        self.platform = platform
        self.setFixedHeight(16)
        self.setMinimumWidth(70)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(PLATFORM_DOT.get(self.platform, "#6b6f76")))
        painter.drawEllipse(1, 4, 8, 8)
        colors = self.colors()
        painter.setPen(QColor(colors.get("muted", "#8a8f98")))
        font = painter.font()
        font.setPointSize(8)
        painter.setFont(font)
        painter.drawText(QRect(14, 0, self.width() - 14, 16), Qt.AlignmentFlag.AlignLeft |
                         Qt.AlignmentFlag.AlignVCenter, live_status.NAMES.get(self.platform, self.platform))
        painter.end()


class EventCard(_Themed, QFrame):
    """正在进行那张卡（模板 95–112 行）：进行中标 + 类型 + 时间 + 名称 + 副标题 + N 位选手在播 + 看直播。"""

    opened = Signal(str)  # event_id

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoEsCard")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.event_id = ""
        top = QHBoxLayout()
        top.setSpacing(6)
        tag = QLabel("● 进行中")
        tag.setObjectName("evoEsTag")
        top.addWidget(tag)
        self.kind = QLabel("")
        self.kind.setObjectName("evoEsKind")
        top.addWidget(self.kind)
        top.addStretch(1)
        self.when = QLabel("")
        self.when.setObjectName("evoLoNote")
        top.addWidget(self.when)
        box.addLayout(top)
        self.name = QLabel("")
        self.name.setObjectName("evoEsName")
        self.name.setWordWrap(True)
        box.addWidget(self.name)
        self.sub = QLabel("")
        self.sub.setObjectName("evoLoNote")
        self.sub.setProperty("muted", True)
        box.addWidget(self.sub)
        foot = QHBoxLayout()
        self.count = QLabel(ASKING)
        self.count.setObjectName("evoLoNote")
        self.count.setProperty("muted", True)
        foot.addWidget(self.count)
        foot.addStretch(1)
        button = QPushButton("看直播")
        button.setObjectName("evoPrimary")
        button.setProperty("_evo_hand_cursor", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self.opened.emit(self.event_id))
        foot.addWidget(button)
        box.addLayout(foot)

    def set_event(self, event):
        self.event_id = event.get("id", "")
        self.kind.setText(event.get("type", ""))
        self.when.setText(f"{event.get('day', '')} {event.get('time', '')} 开始")
        self.name.setText(event.get("name", ""))
        self.sub.setText(event.get("sub", ""))
        return self

    def set_count(self, text):
        self.count.setText(text)
        #: ⚠ 第 292 轮：`esports.html:137` es-count `role="status" aria-atomic="true"`
        #: ——网页读屏整块念。壳里 QLabel 变文字，补 accessibleDescription 同步
        self.count.setAccessibleDescription(text)
        return self

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for widget in (self.sub, self.count, self.when):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class EventRow(_Themed, QFrame):
    """即将开始 / 最近结束那行（模板 13–30 行那个 row 宏）：日期 + 钟点 + 名称 + 阶段 + 队伍数 + 右边一句话。"""

    opened = Signal(str)

    def __init__(self, parent=None, watch=False):
        QFrame.__init__(self, parent)
        self.setObjectName("evoEsRow")
        self.event_id = ""
        self.watch = watch
        box = QHBoxLayout(self)
        box.setContentsMargins(14, 9, 14, 9)
        box.setSpacing(12)
        when = QVBoxLayout()
        when.setSpacing(1)
        self.day = QLabel("")
        self.day.setObjectName("evoLoFieldName")
        self.day.setProperty("muted", True)
        when.addWidget(self.day)
        self.time = QLabel("")
        self.time.setObjectName("evoLoNum")
        when.addWidget(self.time)
        box.addLayout(when)
        main = QVBoxLayout()
        main.setSpacing(1)
        self.name = QLabel("")
        self.name.setObjectName("evoEsName")
        main.addWidget(self.name)
        self.stage = QLabel("")
        self.stage.setObjectName("evoLoNote")
        self.stage.setProperty("muted", True)
        main.addWidget(self.stage)
        box.addLayout(main, 1)
        self.teams = QLabel("")
        self.teams.setObjectName("evoLoNum")
        box.addWidget(self.teams)
        # 「关注的：A、B」（模板 `:214` JS `eventRow` 里那个 `.es-fav-who`）——
        # 只有「我关注的」那一块那一行有这一句，所以平时是空的
        self.names = QLabel("")
        self.names.setObjectName("evoLoNote")
        self.names.setProperty("muted", True)
        self.names.hide()
        self.names.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.names.setAccessibleName(FAV_WHO.rstrip("："))   # 网页那边 `who.title` 是同一串名字
        self.who = self.names
        self.note = QPushButton("") if watch else QLabel("")
        if watch:
            self.note.setObjectName("evoGhost")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.note.setProperty("_evo_hand_cursor", True)
            self.note.setCursor(Qt.CursorShape.PointingHandCursor)
            self.note.clicked.connect(lambda: self.opened.emit(self.event_id))
        else:
            self.note.setObjectName("evoLoNote")
            self.note.setProperty("muted", True)
        box.addWidget(self.note)

    def set_event(self, event, note):
        self.event_id = event.get("id", "")
        self.day.setText(f"{event.get('day', '')} {event.get('weekday', '')}")
        self.names.setVisible(False)
        self.time.setText(event.get("time", ""))
        self.name.setText(event.get("name", ""))
        bits = [event.get("type", "")]
        if event.get("stage"):
            bits.append(event["stage"])
        self.stage.setText(" · ".join(bit for bit in bits if bit))
        self.teams.setText(f"{event.get('teams', 0)} 支队伍")
        self.note.setText(note)  # watch 与否在 __init__ 里定了（按钮还是标签），文字一样
        return self

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 13px;")
        for widget in (self.day, self.stage, self.teams):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class ElideLabel(QLabel):
    """宽度一变就自己重画省略号：模板 `style_esports.css:7`
    `.es-ell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap }`。

    ⚠ QLabel **没有** `text-overflow` 那个属性（那是 CSS 的），只 clip、不给「…」。
    ⚠ 也不能挂在 `StreamerCard.resizeEvent` 上：量出来 `set_member()` 那一刻两个 label
    还是 640 宽（版面的下一轮才把它们压到 67），卡片自己的 resizeEvent 早就跑完了 ——
    手调 `_elide()` 才有省略号。所以挂在 **label 自己**的 resizeEvent 上。
    ⚠ 幂等：`elidedText(t, w)` 不超 `w`，再拿同一个 `w` elide 一遍还是它自己 ——
    不会「越 resize 越短」。
    """

    def set_full(self, text):
        """整句话记在 `evoFull` 里，`text()` 是画出来的那一版。"""
        self.setProperty("evoFull", text or "")
        self._apply()
        return self

    def re_elide(self):
        self._apply()
        return self

    def _apply(self):
        full = str(self.property("evoFull") or "")
        if not full:
            QLabel.setText(self, "")
            return self
        want = self.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, max(1, self.width()))
        if QLabel.text(self) != want:
            QLabel.setText(self, want)
        return self

    def resizeEvent(self, event):
        QLabel.resizeEvent(self, event)
        self._apply()
        return None


class StreamerCard(_Themed, QFrame):
    """主播一格（模板 139–147 行）：头像 + 名字 + 队名 + 平台点 + 关注星按钮。

    ⚠ 第 440 轮复查：`_esports_follow.html:8` 1 处 aria-hidden="true"——star_icon 宏
    那个 16px 的星 svg（fav-star 按钮内部，按钮本体带 aria-label「关注 N」）。壳里那批是
    star_btn 顶着——「★/☆」字形文字 + accessibleName「关注/取消关注」（295/301 轮已补），
    读屏只念 accessibleName，星 svg 天然不念（aria-hidden 等价，这条是复查）。
    """

    clicked = Signal(str)  # streamer id
    starred = Signal(str)
    #: 第 132 轮：那颗圆点开关（`:170` `.es-st-pick`）—— (id, 勾上没有)
    pick_toggled = Signal(str, bool)

    def __init__(self, parent=None, star=True, pick=True):
        QFrame.__init__(self, parent)
        self.setObjectName("evoEsStreamer")
        self.streamer_id = ""
        box = QHBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(8)
        #: `:170` 那颗 `.es-st-pick`：26×26 圆点（CSS :105），网页是绝对定位压在卡左上角、
        #: 卡本身 `padding-left: 38px`（:103）—— 壳里卡是横向一条摆的，圆点当第一列更省
        #: 版面。「我关注的」那一排（`:991` 那些 `star=False` 的）网页没有这颗（不在
        #: `.es-st-grid` 里），`pick=False` 连建都不建
        self.pick = None
        if pick:
            self.pick = QPushButton("✓")
            self.pick.setObjectName("evoEsStPick")
            self.pick.setCheckable(True)
            self.pick.setFixedSize(26, 26)
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.pick.setProperty("_evo_hand_cursor", True)
            self.pick.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pick.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.pick.setToolTip(PICK_TIP)
            self.pick.clicked.connect(self._pick_clicked)
            box.addWidget(self.pick, 0)
        self.avatar = QLabel("·")
        self.avatar.setObjectName("evoEsAvatar")
        self.avatar.setFixedSize(36, 36)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.avatar)
        main = QVBoxLayout()
        main.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(5)
        self.name = ElideLabel("")
        self.name.setObjectName("evoEsName")
        row.addWidget(self.name)
        self.team = ElideLabel("")
        self.team.setObjectName("evoLoNote")
        row.addWidget(self.team)
        row.addStretch(1)
        main.addLayout(row)
        self.dot = DotLabel("")
        #: `:144` `.es-st-sub` 那一行照模板是 **点 + 平台名 + 标题** 三项：
        #: 第 123 轮以前壳里只有点和状态两项，「斗鱼」「虎牙」那两个字**从来没画**
        #: （`data-platform="{{ s.platform_name }}"` 那一格没人接，`dot.platform` 存的是**键**不是名）
        self.plat = QLabel("")
        self.plat.setObjectName("evoEsPlat")
        foot_plat = self.plat  # `foot` 下面才建，先记一笔
        # **在播状态挪到平台点这一行**（2026-12-21 第 64 轮）。原来 `state` 和名字、队名
        # 挤在第一行：242 px 的格子减掉头像 36 + 星星 30 + 边距 20 + 三个间距，
        # 文字只剩 132 px 还要装名字 + 队名 + 在播状态三项，而「（DreamFire）」要 84、「在播」还要 40 —— 审计报 182 条
        # 「文字被裁」，145 张卡的队名和 37 张卡的名字全被右边裁掉一截。
        # 网页模板（`esports.html` 那一块主播卡）本来就是「名字 +（队名）」一行、
        # 「● 平台 + 在播状态」一行，挪过去之后两行各自都装得下。
        foot = QHBoxLayout()
        foot.setSpacing(5)
        foot.addWidget(self.dot)
        foot.addWidget(foot_plat)
        # ⚠ 第 85 轮：初始文字原来是「…」—— 那份 `/esports/live` 是后台线程拿的，
        # 拿失败（网络不通、60 秒超时）的时候只改了右上角那句「没查到谁在播」，
        # **一张卡都没重画** → 218 张卡底下全挂着一个「…」。
        # 网页那边 `paint(card, undefined)` 照样画，标题写「没查到」
        self.state = QLabel("")
        self.state.setObjectName("evoLoNote")
        self.state.setProperty("muted", True)
        foot.addWidget(self.state)
        foot.addStretch(1)
        main.addLayout(foot)
        box.addLayout(main, 1)
        self.star_btn = QPushButton("☆") if star else None
        if self.star_btn is not None:
            self.star_btn.setObjectName("evoGhost")
            self.star_btn.setFixedWidth(30)
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.star_btn.setProperty("_evo_hand_cursor", True)
            self.star_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.star_btn.clicked.connect(lambda: self.starred.emit(self.streamer_id))
            box.addWidget(self.star_btn)
        self.followed = False
        self._name = ""
        self._team = ""
        #: `:139-140` 那 8 个 `data-*` 里壳里原来没带的两个：`data-room`（房间地址，
        #: `member_of` 算出来的 `url`）和 `data-watch`（Evo 自己那个看直播页的地址）
        self._room = ""
        self._watch = ""

    # ---------- 省略号（模板 `.es-ell`） ----------
    def resizeEvent(self, event):
        QFrame.resizeEvent(self, event)
        self._elide()
        return None

    def _elide(self):
        """名字和队名各画一个「…」：`style_esports.css:7` `.es-ell { overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap }`。

        ⚠ QLabel **没有** elide 那个属性（`text-overflow` 是 CSS 的），`QLabel` 只 clip，
        不给省略号 —— `tools/qt_squeeze.py --width` 在电竞页量到 8 条
        `evoLoNote 89..133 / 128..187`，全是队名（「（Titan Esports Club Black）」）
        被右边硬裁掉一截，网页那边是「（Titan Esports Clu…」。

        ⚠ 拿 label **自己分到的宽**算，不拿这一行的可用宽去分：`elidedText()` 之后
        `sizeHint` 变小 → 版面给更少 → 越 elide 越短，每 resize 一次掉几个字。
        用 `width()` 的时候是幂等的 —— `elidedText(t, w)` 不超 `w`，再拿同一个 `w`
        elide 一遍还是它自己。
        """
        self.name.re_elide()
        self.team.re_elide()
        return self

    #: 一列最少要 242 px。`tools/qt_audit.py --live` 的「文字被裁」那一项量的：
    #: 160 的时候主播队名「（DreamFire）」要 84 px 只给到 70、名字「BJJS_012」要 56 只给到 52，
    #: 182 张卡的字全被右边裁掉一截；220 还是不够（差 3 px），242 才装得下
    #: 「（Titan Esports Club Black）」以外的队名（242 × 4 列 + 3 个间距 = 1010，窗口 1016 装得下，
    #: 第一行只剩名字和队名两项要装 —— 在播状态挪到平台点那一行之后省出来的）。
    #: **剩下的裁是物理上限**：146 px 的格子装不下「Peterseng6974」93 +「（Black Hole）」86 = 179，
    #: 网页模板 4 列那边同样裁。要一行都不裁得改 3 列（281 × 3 = 843 < 1016）。
    #: `minimumSizeHint()` 不覆盖的话，`QGridLayout` 拿里面三个 QLabel
    #: 的 `minimumSizeHint()` 加起来当这一格的下限 —— 而 QLabel 的那个值是**整行文字的宽度**，
    #: 「主播名 +（队名）+ 在播」正好 297 px。主播是 4 列 grid，窗口 1064 可用时一列只剩 254，
    #: 于是两条路都坏：要么 grid 的 minimum 把窗口从 1280 顶到 **2433 px 宽**（探针 4570 量到的，
    #: 多跑 12 轮 processEvents 之后窗口自己长上去的），要么反过来把 55 行卡片压成 30 px 的细线 ——
    #: 36 px 的头像溢出卡片外面，抓图上「主播」标题下面只剩 6 条线、218 张卡一个都看不见。
    #: 2026-12-21 第 64 轮 `tools/qt_audit.py` 抓图抓出来的。
    MIN_W = 242
    #: 一列的**下限**照网页 `minmax(280px, 1fr)` 的 280 来：窗口够宽就 4 列、5 列，
    #: 窄到 1100 就 3 列（280 × 3 + 2 × 12 = 864）。242 是「一列最少多少还装得下字」，
    #: 280 是「网页什么时候换列」—— 两个数不一样，别合
    MIN_W = 242

    def minimumSizeHint(self):
        return QSize(self.MIN_W, 54)

    def set_member(self, member_data):
        self.streamer_id = member_data.get("id", "")
        self.avatar.setText((member_data.get("initial") or "·"))
        self._name = member_data.get("name", "")
        self._team = f"（{member_data['team']}）" if member_data.get("team") else ""
        self.name.set_full(self._name)
        self.team.set_full(self._team)
        self.dot.platform = member_data.get("platform", "")
        self.dot.update()
        #: 平台名（模板 `data-platform` 那一格写的是 `s.platform_name`，不是键）
        self.plat.setText(member_data.get("platform_name") or "")
        #: `data-room="{{ s.url }}"`（外部房间地址）+ `data-watch="{{ s.watch }}"`
        #: （Evo 自己的看直播页 —— `:47` 那条注释：那个键用 `url_for("esports.watch", …)`）
        self._room = member_data.get("url") or ""
        self._watch = member_data.get("watch") or ""
        self._elide()
        return self

    # ---------- 第 132 轮：自选多视角那颗圆点 ----------
    def _pick_clicked(self):
        """用户那一下（`:840-862` 那个委托）：aria-label / title 跟着两档换，
        `pick_toggled` 发给页面去记名册。上限和选择栏是页面的事。"""
        on = bool(self.pick is not None and self.pick.isChecked())
        if self.pick is not None:
            self.pick.setToolTip(PICK_TIPPED if on else PICK_TIP)
            self.pick.setAccessibleName((PICK_ASKED if on else PICK_ASK).format(name=self._name or "?"))
        self.pick_toggled.emit(self.streamer_id, on)

    def set_picked(self, on=None):
        """页面重摆卡片之后把勾补回去（`:651` `syncPickCard` 那一档）。
        `setChecked` 不发 `clicked`，所以不会绕回 `_pick_clicked`。"""
        if self.pick is None:
            return None
        self.pick.setChecked(bool(on))
        self.pick.setToolTip(PICK_TIPPED if on else PICK_TIP)
        self.pick.setAccessibleName((PICK_ASKED if on else PICK_ASK).format(name=self._name or "?"))
        #: ⚠ 第 271 轮：`esports.html:170` `.es-st-pick` `aria-pressed`——网页读屏
        #: 念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
        self.pick.setAccessibleDescription("已按下" if on else "")
        return self

    def urls(self):
        """`(房间地址, 看直播页地址)`（模板 `:140` 那两个 `data-*`）。"""
        return (self._room, self._watch)

    def set_state(self, info):
        """直播状态那一行 + 头像。

        网页 `paint()`（`esports.html:314`）三条规矩：
        - **只有 `state === "live"` 且平台给了头像才 `<img>`**，没开播的一律名字第一个字
          （以前壳里 `avatar_of(info, …)` 不分直播与否，218 张卡全把头像地址当文字塞进
          36 px 的圆里 —— 探针量到第一张的 `text()` 是一整条 `https://apic.douyucdn.cn/…`）
        - 标题：直播中是 `title or "直播中"`，没开播是「未开播」，查不到是「没查到」
        - `live` / `off` 两个类切换样式（`.es-st.off .es-st-avatar` 没开播是描边不加底）
        """
        from panel_esports import safe_image

        text, is_live, _embedded = state_text(info)
        self.state.setText(text)
        self.live = bool(is_live)
        initial = self.name.text()[:1]
        src = safe_image((info or {}).get("avatar")) if is_live else ""
        picture = avatar_pixmap(src) if src else None
        self.avatar.setPixmap(picture if picture is not None else QPixmap())
        self.avatar.setText(initial if picture is None else "")
        self.avatar.setProperty("off", not is_live)
        style = self.avatar.style()
        if style is not None:
            style.unpolish(self.avatar)
            style.polish(self.avatar)
        return self

    def set_followed(self, followed):
        self.followed = bool(followed)
        if self.star_btn is not None:
            self.star_btn.setText("★" if self.followed else "☆")
            #: ⚠ 第 295 轮：`_esports_follow.html:55` JS setAttribute("aria-pressed")
            #: ——网页读屏念「已按下」。壳里 star_btn 是普通 QPushButton（文字切 ★/☆），
            #: 补 accessibleDescription 报按下态
            #: ⚠ 第 301 轮：`_esports_follow.html:56` JS setAttribute("aria-label")
            #: ——网页读屏念「取消关注/关注」。壳里 star_btn 补 setAccessibleName 同步
            self.star_btn.setAccessibleDescription("已按下" if self.followed else "")
            self.star_btn.setAccessibleName("取消关注" if self.followed else "关注")
        return self

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 13px;")
        for widget in (self.team, self.state):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class FollowNotifyDialog(QDialog):
    """`_esports_follow.html:15-30` 那个 `follow_dialog`：第一次关注别人时问一句「开播时通知你？」。

    网页那边是 `toggle()` 里 `on && cfg.notify === null && !asked` 那一支（`:76`）——
    **第一次**关注才问（`follows.notify()` 是 `None` = 还没问过），答了就记住、以后不再问，
    按 Esc 关掉等于这次没答（下次关注别人时再问）。

    三颗按钮都**发信号到页面那侧接**（铁律：确认框发信号、页面接 —— 直接 `exec()` 的话
    `qt_dead` 逐颗按的那一轮会被一个真模态框卡住，测试里也一样）。

    为什么放在电竞页这一支、不放 `qt_login.py`：那一支是**斗鱼登录窗口**（Cookie 那一档），
    这一只是关注名单的开关，两件事没有共用。
    """

    asked_notify = Signal(bool)

    def __init__(self, parent=None, name=""):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self._name = name or ""
        self.setObjectName("evoFollowDialog")
        self.setWindowTitle(DIALOG_TITLE)
        self.setModal(False)          # ⚠ 非模态：模态 `exec()` 会把 `qt_dead` / 测试那一轮卡住
        self.setFixedWidth(420)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(10)
        self.title = QLabel(DIALOG_TITLE)
        self.title.setObjectName("evoDialogTitle")
        box.addWidget(self.title)
        self.desc = QLabel(DIALOG_DESC)
        self.desc.setObjectName("evoLoNote")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.no = QPushButton(DIALOG_NO)
        self.no.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.no.setProperty("_evo_hand_cursor", True)
        self.no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.no.clicked.connect(lambda: self.asked_notify.emit(False))
        bar.addWidget(self.no)
        self.yes = QPushButton(DIALOG_YES)
        self.yes.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.yes.setProperty("_evo_hand_cursor", True)
        self.yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.yes.clicked.connect(lambda: self.asked_notify.emit(True))
        bar.addWidget(self.yes)
        box.addLayout(bar)

    def answer(self, on):
        """照网页那两颗按钮答一句（页面那侧收到信号以后走这里）。"""
        import follows

        follows.set_notify(on)
        if self.parent() is not None and hasattr(self.parent(), "_follow_notify"):
            self.parent()._follow_notify(on, self)
        return on

    def apply_theme(self):
        colors = self.colors()
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


class FollowSection(_Themed, QFrame):
    """我关注的（模板 59–79 行）：关注的主播卡片 + 不直播的小标签。

    ⚠ 第 475 轮复查（P2 aria-label 面）：`_esports_follow.html:12` 1 条 aria-label——关注/取消关注
    （:12 fav-star → 壳侧 star_btn :909 setAccessibleName 顶着）。壳侧 accessibleName/文字
    全顶着，读屏念名字（aria-label 等价）。
    """

    notify_toggled = Signal(bool)
    opened = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoEsSection")
        self.event_id = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("我关注的")
        title.setObjectName("evoSectionTitle")
        head.addWidget(title)
        self.count = QLabel("")
        self.count.setObjectName("evoLoNote")
        head.addWidget(self.count)
        head.addStretch(1)
        head.addWidget(QLabel("开播时通知我"))
        self.switch = QPushButton("已关闭")
        self.switch.setObjectName("evoGhost")
        self.switch.setCheckable(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.switch.setProperty("_evo_hand_cursor", True)
        self.switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch.toggled.connect(self._toggled)
        head.addWidget(self.switch)
        box.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(CARD_GAP)
        self.cards = {}
        box.addLayout(self.grid)
        self.idle_box = QFrame()
        idle_layout = QHBoxLayout(self.idle_box)
        idle_layout.setContentsMargins(0, 0, 0, 0)
        idle_layout.setSpacing(6)
        self.idle = idle_layout
        box.addWidget(self.idle_box)
        self.hint = QLabel("关注的人现在不在名单里（可能换了名单），等他们回来会重新出现。")
        self.hint.setObjectName("evoLoNote")
        self.hint.setProperty("muted", True)
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        # ⚠ 第 116 轮补的（模板 `:75-78`）：`<div id="es-fav-events-box" hidden>` 那一块 ——
        # `<h3>关注的选手有比赛</h3>` + 关注的人参赛的那几场。`follow_of()` 从第 25 轮起
        # **一直在算** `events`（`follows.events(data, moment)`），壳里一个消费者都没有 →
        # 第 114 类缺陷：数据算好了没人画
        self.events_box = QFrame()
        self.events_box.setObjectName("evoEsFavEvents")
        events_layout = QVBoxLayout(self.events_box)
        events_layout.setContentsMargins(0, 4, 0, 0)
        events_layout.setSpacing(6)
        self.events_title = QLabel(FAV_EVENTS_HEAD)
        #: ⚠ 第 325 轮：`esports.html:107` h-es-fav-events `aria-labelledby`
        #: ——网页读屏念 es-fav-events ul 时带那个标题。壳里 events_title 是 QLabel
        #: （FAV_EVENTS_HEAD），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.events_title.setAccessibleDescription("赛事标题")
        self.events_title.setObjectName("evoEsSubTitle")
        events_layout.addWidget(self.events_title)
        self.events = QVBoxLayout()
        self.events.setContentsMargins(0, 0, 0, 0)
        self.events.setSpacing(4)
        events_layout.addLayout(self.events)
        self.events_box.setVisible(False)
        box.addWidget(self.events_box)
        box.addStretch(1)

    def _toggled(self, on):
        self.switch.setText("已开启" if on else "已关闭")
        #: ⚠ 第 375 轮复查：`esports.html:95` es-fav-notify `role="switch" aria-checked`
        #: ——网页读屏念「开关，已选中/未选中」。壳里 switch 是 checkable QPushButton，
        #: 补 accessibleDescription 报开/关（checked 等价，246 同族，这条是复查）
        self.switch.setAccessibleDescription("开关，已开启" if on else "开关，已关闭")
        self.notify_toggled.emit(on)

    def set_follow(self, follow, statuses=None):
        data = follow or {}
        statuses = statuses or {}
        ids = data.get("ids") or []
        self.setVisible(bool(ids))
        self.switch.blockSignals(True)
        self.switch.setChecked(data.get("notify") is True)
        self.switch.blockSignals(False)
        self.switch.setText("已开启" if data.get("notify") is True else "已关闭")
        # 卡片
        for key in list(self.cards):
            self.cards[key].setParent(None)
            self.cards[key].deleteLater()
        self.cards = {}
        # ⚠ 第 113 轮：`data["grid"]` 是「主播那块按 `followed()` 挪上来的那几张」，
        # `set_data` 那一趟还是空的（要等谁在播问完才有）。`follow_of` 新给的 `players`
        # 是「关注的人里还在名单上的」—— 照模板 `:387 esRegroup`「还没问到谁在播时
        # 只把关注的挪上去」那一支，grid 空的时候摆它
        mine = list(data.get("grid") or [])
        if not mine and ids:
            wanted = set(ids)
            mine = [item for item in (data.get("players") or []) if item.get("id") in wanted]
        for index, item in enumerate(mine):
            card = StreamerCard(self, star=False)
            card.set_member(item)
            card.set_followed(True)   # 模板那边这几张是从主播堆挪上来的，本来就带着 followed
            card.set_state(statuses.get(item.get("id")))
            self.grid.addWidget(card, index // 3, index % 3)
            self.cards[item["id"]] = card
        # 不直播的小标签
        while self.idle.count():
            chip = self.idle.takeAt(0)
            if chip.widget() is not None:
                chip.widget().deleteLater()
        for person in data.get("idle") or []:
            chip = QLabel(f"{person.get('name', '')}{'（' + person['team'] + '）' if person.get('team') else ''} "
                          f"不直播")
            chip.setObjectName("evoEsChip")
            self.idle.addWidget(chip)
        self.idle_box.setVisible(bool(data.get("idle")))
        # 模板 `:236-238`：`shown` 数的是**摆出来的格子**（网格里的卡 + 那几个小标签），
        # 一句话是「关注的人现在都不在名单里」还是「关注了 N 位」全看它
        shown = len(self.cards) + len(data.get("idle") or [])
        self.hint.setVisible(bool(ids) and not shown)
        self.count.setText(follow_count({**data, "shown": shown}))
        self.count.setAccessibleDescription(follow_count({**data, "shown": shown}))
        self._fill_events(data.get("events") or [])
        self.apply_theme()
        return self

    def _fill_events(self, events):
        """`:75-78` 那一块：关注的人参赛的那几场（`follows.events()` 那一列，一行一场）。

        一行照 `:197-218` 那个 `eventRow`：日期 + 钟点（进行中的换成一枚「进行中」标）+
        名称 + 「类型 · 阶段」+「关注的：A、B」+ 右边一颗（进行中的「看直播」、别的「看名单和直播」）。
        """
        while self.events.count():
            item = self.events.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.hide()
                widget.deleteLater()
        for event in events:
            live = event.get("state") == "live"
            row = EventRow(self, watch=True)
            # 右边那颗：进行中的「看直播」、没开始的「看名单和直播」（`:215` `go.href` 那三元）
            row.set_event(event, "看直播" if live else WATCH_GO)
            # `when` 那一格：进行中换成一枚「进行中」标（`:201-206`），别的写日期 + 星期
            row.day.setText(LIVE_TAG if live else f"{event.get('day', '')} {event.get('weekday', '')}")
            row.teams.setText("")
            row.names.setText(f"{FAV_WHO}{'、'.join(event.get('names') or [])}")
            row.names.setVisible(True)
            row.names.setToolTip("、".join(event.get("names") or []))
            # `:217` 那个 `go.setAttribute('aria-label', …)`：网页那边念给读屏的一整句
            row.setAccessibleDescription(f"{'看直播：' if live else '看名单和直播：'}{event.get('name', '')}"
                                         f"，有你关注的 {'、'.join(event.get('names') or [])}"
                                         f"{'' if live else '，' + str(event.get('day', '')) + ' ' + str(event.get('time', '')) + ' 开始'}")
            row.opened.connect(self._open_event)
            self.events.addWidget(row)
        self.events_box.setVisible(bool(events))
        return len(events)

    def _open_event(self, event_id):
        self.opened.emit(event_id)
        return event_id

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.count, self.hint):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for widget in self.findChildren(QLabel):
            if widget.objectName() == "evoEsChip":
                widget.setStyleSheet(f"color: {colors['text']}; background: {colors['card']}; "
                                     f"border: 1px solid {colors['border']}; border-radius: 10px; padding: 3px 10px;"
                                     f" font-size: 11px;")


class EsportsPage(_Themed, QWidget):
    """电竞页（模板 32–183 行那一整块）。

    ⚠ 第 385 轮复查：`esports.html:44-170` 11 处 aria-hidden="true"——es-skel-card 骨架卡
    （加载中那两格）+ switch-track/knob 轨道旋钮（:97/:98 那颗 es-fav-notify）+ svg 图标 14
    + es-live-dot 直播小圆点。壳里那批全是手绘 paintEvent/QLabel 文字/装饰 QFrame——
    读屏只念 accessibleName（switch 报「开播时通知我」、live tag 报「进行中」），
    装饰件天然不念（aria-hidden 等价，这条是复查）。
    装饰件天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 452 轮复查（P2 aria-label 面）：`esports.html` 6 条 aria-label 壳侧对账——
    看名单和直播（:26 → 赛事行链接顶着）· 正在加载赛程（:39 → :1342 live_status）·
    关注了、不开直播的选手（:103 → es-fav-idle 顶着）· 搜索（:160 → QLineEdit placeholder
    顶着）· es-st-pick（:170 → :852/:862 pick）· 多视角选择栏（:185 → :1469 pick_bar）
    ——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    ——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。

    ⚠ 第 474 轮复查（P2 aria-label 面）：`_esports_nav.html:5` 1 条 aria-label——电竞 nav
    （:5 es-nav → 壳侧导航栏 nav_items :1268 顶着）。壳侧 accessibleName/文字全顶着，
    读屏念名字（aria-label 等价）。
    """

    back = Signal()
    watch = Signal(str)  # event_id → 看直播页
    #: 第 132 轮：选择栏「进入多视角」那颗（`:189`，网页那边是带 `?ids=` 的 `<a>`）——
    #: 发选中的 id 名册（有序、去重、≤ 9），宿主接去 `open_watch(custom_ids=…)`
    watch_custom = Signal(object)

    def __init__(self, parent=None, defer=True, data=None, now=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoEsports")
        self._loaded = not defer
        self._data = data or {}
        self._payload = data  # 传进来的赛程留着，「再试一次」不用重新联网
        self._now = now  # 分组用的时刻（测试钉住它；缺省用真 now）
        self._statuses = {}
        #: 第 132 轮：自选多视角的名册（`:380` `pickedIds`，有序）。存 `app_settings`
        #: （网页那边是 localStorage "evo-esports-custom-ids"，键名照搬去掉前缀）
        self._picked = [str(i) for i in (app_settings.get(PICK_KEY) or []) if str(i)]
        self._pick_hint_t = QTimer(self)
        self._pick_hint_t.setSingleShot(True)
        self._pick_hint_t.setInterval(3000)   # `:644` 那个 3000 ms
        self._pick_hint_t.timeout.connect(lambda: self.pick_hint.setVisible(False))
        self._asking = False  # 正在问谁在播（`:378` `ask()` 开头 `button.disabled = true` 那一档）
        box = QVBoxLayout(self)
        # `CONTENT_PAD` 是三元「上、左右、下」= (24, 40, 48)，照 `style_base.css:120`
        # 的 `.wrap { padding: 24px 40px 48px }` 来的。第三个位置原来写成 `CONTENT_PAD[0]`
        # （2026-12-21 第 64 轮完整复查抓的）—— 上下都是 24，**电竞页底部少 24 px 边距**，
        # 主播网格最后一行贴着窗口下沿。`qt_matches.py:207` 和 `qt_recordings.py:830`
        # 那两处是对的，照着写。
        box.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                               qt_theme.CONTENT_PAD[2], qt_theme.CONTENT_PAD[1])
        box.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("电竞")
        self.title.setObjectName("evoPageTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        #: ⚠ 第 114 轮：网页 `esports.html` 那两处「再试一次」都是**有条件**的 ——
        #: `:40` 那个在 `{% if not loaded %}` 的空卡里、`:46` 那个在 `{% if stale %}` 那条
        #: `banner-info` 里，平时页面上**一颗都没有**。壳里原来常驻在头上（`qt_dead` 就量它：
        #: 赛程读到了、重下一遍还是那些）。改成跟着 `loaded` / `stale` 露，见 `set_data`
        self.reload_btn = QPushButton("再试一次")
        self.reload_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.reload_btn.setProperty("_evo_hand_cursor", True)
        self.reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload_btn.clicked.connect(self.reload)
        self.reload_btn.setVisible(False)
        head.addWidget(self.reload_btn)
        box.addLayout(head)
        self.read_at = QLabel("")
        self.read_at.setObjectName("evoLoNote")
        self.read_at.setProperty("muted", True)
        box.addWidget(self.read_at)
        #: `:44` 那个 `<span class="grow">`（只有 `stale` 才露 —— 平时页面上没有）
        self.stale_text = QLabel("")
        self.stale_text.setObjectName("evoBannerText")
        self.stale_text.setWordWrap(True)
        self.stale_text.setVisible(False)
        box.addWidget(self.stale_text)
        #: ⚠ 第 233 轮：`esports.html:81` 那个 `#es-fav-msg`（`role="status"` hidden）
        #: ——网页 `F.onFail`（`:329-335`）setNotify 失败写红字 8 秒收；壳里 `_say`
        self.msg = QFrame()
        self.msg.setObjectName("evoEsMsg")
        msg_box = QVBoxLayout(self.msg)
        msg_box.setContentsMargins(16, 10, 16, 10)
        self.msg_text = QLabel("")
        self.msg_text.setObjectName("evoBannerText")
        self.msg_text.setWordWrap(True)
        msg_box.addWidget(self.msg_text)
        self.msg.setVisible(False)
        box.addWidget(self.msg)
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.setInterval(8000)
        self._msg_timer.timeout.connect(lambda: self.msg.setVisible(False))
        # 左边一栏子页 + 右边三页一栏一栏切（`_esports_nav.html`：赛事和直播 / 训练赛积分 /
        # 每周总结）。用户 2026-12-01 要的「像设置那样，在侧边栏右侧再生成子项，而不是直接
        # 占据左侧侧边栏的空间」，网页那边和设置页分类栏共用 `.settings-nav`，
        # 壳里照 `qt_settings.SettingsPage` 那个左列摆。
        # ⚠ 第 81 轮以前这块是 head 那一排里一个 `QStackedWidget` + 两个占位 `QLabel` +
        # `setFixedHeight(0)` —— `qt_scrims.py` 那 17 个类（`ScrimPage`、`WeeklyPage`、
        # `Powered`…）第 40 轮就写好了，只有测试直接喂过 `view=`，页面上一个都没挂过。
        # ⚠ 第 113 轮：模板 `.es-layout { grid-template-columns: 132px minmax(0, 1fr); gap: 20px }`
        # （`style_esports.css:123`）—— 左边那一栏 **132** 宽、和右边差 **20**。
        # 壳里原来 140 / 16。左边一栏是 `setFixedWidth`、右边 `body.addWidget(self.stack, 1)`
        # 拿 stretch 1 剩下的，所以这两处不炸布局，只是跟网页差 8 px
        body = QHBoxLayout()
        body.setSpacing(20)
        nav_inner = QWidget()
        nav_box = QVBoxLayout(nav_inner)
        nav_box.setContentsMargins(0, 0, 0, 0)
        nav_box.setSpacing(2)
        self.nav_items = {}
        for key, label in NAV_TABS:
            button = QPushButton(label)
            button.setObjectName("evoNav")
            button.setCheckable(True)  # 网页那边是 `aria-current="page"`（`_esports_nav.html:7-9`）
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, name=key: self.select(name))
            nav_box.addWidget(button)
            self.nav_items[key] = button
        nav_box.addStretch(1)
        nav_host = QWidget()
        nav_host.setLayout(nav_box)
        nav_host.setFixedWidth(132)   # `.es-layout` 的 `132px`
        body.addWidget(nav_host)
        # 右边：三页
        self.pages = {}
        self.stack = QStackedWidget()
        live_page = QWidget()
        live_box = QVBoxLayout(live_page)
        live_box.setContentsMargins(0, 0, 0, 0)
        live_box.setSpacing(0)
        self.stack.addWidget(live_page)
        self.pages["live"] = live_page
        import qt_scrims
        self.scrims = qt_scrims.ScrimPage(self.stack)
        self.scrims.asked_retry.connect(lambda: self._load_sub("scrims"))
        self.scrims.asked_pick.connect(self._pick_scrim)
        self.stack.addWidget(self.scrims)
        self.pages["scrims"] = self.scrims
        self.weekly = qt_scrims.WeeklyPage(self.stack)
        self.weekly.asked_retry.connect(lambda: self._load_sub("weekly"))
        self.stack.addWidget(self.weekly)
        self.pages["weekly"] = self.weekly
        body.addWidget(self.stack, 1)
        box.addLayout(body, 1)
        self.nav_host = nav_host
        self._sub_loaded = {"scrims": False, "weekly": False}
        self._tab = "live"
        self._scrim_pick = ""  # 上面那排卡片点的一场（网页那边写在网址的 e 里）
        self._wk_pick = {}  # 每周总结那三排胶囊选的（w / r / m / b / s / o）
        # 滚动区里那一列
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoEsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.column = QVBoxLayout(inner)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(16)
        self.scroll.setWidget(inner)
        self._inner = inner
        # 主播网格几列跟着 `inner` 的宽度走（`.es-st-grid` 的 auto-fill），所以盯的是
        # **它**的 resize：页面自己 resize 的时候滚动区还没缩，读到的是上一帧
        inner.installEventFilter(self)
        live_box.addWidget(self.scroll)
        # 我关注的
        self.follow = FollowSection()
        self.follow.notify_toggled.connect(self._toggle_notify)
        self.follow.opened.connect(self._open)          # 「看名单和直播」那一颗（模板 `:216`）
        self.column.addWidget(self.follow)
        # 正在进行
        #: `esports.html:82-91` 那个 `.es-section-head`：标题 + 右边一颗「推荐主播」（`:87`，
        #: `.es-rec-btn { margin-left: auto }` → 靠右）+ 「赛事管理员：毛毛」。
        #: 第 118 轮补的：壳里以前只有那个标题，`qt_recommend.attach_button` 建完没人接（第 114 类）。
        #: 露不露跟着主播名单走（`:86` 那个 `{% if streamers %}`，`set_data` 里切）
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.live_title = QLabel("正在进行")
        self.live_title.setObjectName("evoSectionTitle")
        head.addWidget(self.live_title)
        #: `:41` `.es-count[role=status]`「正在获取赛程…」那一格（只有赛程还没到手时露，
        #: 见 `set_loading()` / `set_data()`）
        self.live_status = QLabel("")
        self.live_status.setObjectName("evoEsLoading")
        self.live_status.setProperty("muted", True)
        self.live_status.setAccessibleName("正在加载赛程")   # `:39` 那个 aria-label
        self.live_status.setVisible(False)
        head.addWidget(self.live_status)
        head.addStretch(1)
        head.addWidget(qt_recommend.attach_button(self))
        #: `:90` `<span class="es-admin">赛事管理员：毛毛</span>`（`style_esports.css:79` 那颗药丸：
        #: 1 像素边 + 圆角 999 + `$card` 底 + 12 像素 `$muted` 字 + `padding: 2px 10px`）。
        #: `:84` `.es-rec-btn + .es-admin { margin-left: 0 }` —— 推荐主播那颗已经把它推到右边了，
        #: 所以壳里也不用再 stretch 一次，直接跟在后面。
        #: 上面那段注释第 118 轮就写着它，**壳里从来没画**（第 114 类）
        self.admin_label = QLabel(ES_ADMIN)
        self.admin_label.setObjectName("evoEsAdmin")
        self.admin_label.setToolTip(ES_ADMIN_TIP)
        #: ⚠ 第 123 轮：这句只在建的时候刷一次、色号永远是 dark 那套 → `apply_theme()` 里重刷
        self.admin_label.setStyleSheet(admin_style())
        head.addWidget(self.admin_label)
        self.column.addLayout(head)
        self.live_none = QLabel("")
        self.live_none.setObjectName("evoEsNone")
        self.column.addWidget(self.live_none)
        self.live_grid = QGridLayout()
        self.live_grid.setContentsMargins(0, 0, 0, 0)
        self.live_grid.setSpacing(CARD_GAP)
        self.cards = {}
        self.column.addLayout(self.live_grid)
        # 主播
        self.st_title = QLabel("主播")
        self.st_title.setObjectName("evoSectionTitle")
        self.column.addWidget(self.st_title)
        self.st_count = QLabel(ASKING)
        self.st_count.setObjectName("evoLoNote")
        self.st_count.setProperty("muted", True)
        self.column.addWidget(self.st_count)
        #: `:131` `<button type="button" class="btn-text es-st-refresh" id="es-st-refresh" hidden>刷新</button>`
        #: —— 第 122 轮补。网页 `:374-375` 是**查到一轮以后就露**（`show()` 尾巴上 `button.hidden = false`，
        #: 成功 `disabled = false`、`:378` `ask()` 开头 `disabled = true`）；`:385` 点下去
        #: 先把那句写回「正在看谁在播…」再 `ask(true)` 重新问。
        #: 壳里以前根本没这颗按钮
        self.st_refresh = QPushButton(ST_REFRESH)
        self.st_refresh.setObjectName("evoEsStRefresh")
        self.st_refresh.setProperty("text_btn", True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.st_refresh.setProperty("_evo_hand_cursor", True)
        self.st_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.st_refresh.setToolTip("再问一遍谁在播")
        self.st_refresh.setVisible(False)
        self.st_refresh.clicked.connect(self._press_refresh)
        #: `:159` 那个 `<span class="es-st-tools">` 那一组三颗（壳里以前只有刷新那颗）
        self.st_tools = QHBoxLayout()
        self.st_tools.setContentsMargins(0, 0, 0, 0)
        self.st_tools.setSpacing(8)
        self.st_tools.addWidget(self.st_refresh)
        self.st_only = QPushButton(ST_ONLY_LIVE)
        self.st_only.setObjectName("evoEsStTool")
        self.st_only.setCheckable(True)                      # `:160` 那个 `aria-pressed`
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.st_only.setProperty("_evo_hand_cursor", True)
        self.st_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.st_only.setToolTip("只留在播的主播")
        self.st_only.setVisible(False)
        self.st_only.toggled.connect(self.set_filter)
        self.st_tools.addWidget(self.st_only)
        self.st_pin = QPushButton(ST_PIN_LIVE)
        self.st_pin.setObjectName("evoEsStTool")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.st_pin.setProperty("_evo_hand_cursor", True)
        self.st_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self.st_pin.setToolTip("在播的排前面")
        self.st_pin.setVisible(False)
        self.st_pin.clicked.connect(self.pin_live_top)
        self.st_tools.addWidget(self.st_pin)
        self.st_tools.addStretch(1)
        self.column.addLayout(self.st_tools)
        self.st_none = QLabel(NO_ONE)
        self.st_none.setObjectName("evoEsNone")
        self.column.addWidget(self.st_none)
        self.st_grid = QGridLayout()
        self.st_grid.setContentsMargins(0, 0, 0, 0)
        self.st_grid.setSpacing(CARD_GAP)
        # 网页 `.es-st-grid`（`style_esports.css:87`）是
        # `repeat(auto-fill, minmax(280px, 1fr))` —— 几列跟着容器宽度走。壳里以前写死
        # `index // 4, index % 4`：1100 宽的窗口一列只剩 242 px（网页那边是 3 列 × 318），
        # 1920 宽还是 4 列（网页 5 列）。改成按宽度算，见 `_st_columns`
        self.st_columns = 4
        # ⚠ 第 113 轮：`st_cards` 是**所有**主播卡的总表（id → 卡）；主播按在播与否
        # 分两个 layout 摆，`streamer_cards` 是同一批的别名（`_st_cards()` 读它）
        self.st_cards = {}
        self.streamer_cards = {}
        self.column.addLayout(self.st_grid)
        # ⚠ 第 113 轮：模板 `esports.html:150-157` 那个
        # `<details class="es-st-more"><summary>…没开播的…</summary><ul id="es-st-off"></ul></details>`
        # —— 没开播、没查到的收在这一栏里（`:364` `more.open = rest.length <= 12`）。
        # 壳里原来只有 `more_text` 一个光 `QLabel`，218 位全摊在主网格上
        #: `:151` `<details class="es-st-more">` 那个 `<summary>` 左边有个 14×14 的小箭头
        #: （`:153` `svg.es-st-chev` `M9 6l6 6-6 6`）—— 壳里这颗 `QToolButton` 是 `checkable`，
        #: 但箭头要自己画（`qt_qss` 表 3 那条 `::down-arrow` 得 agent-6 给），先按文字按钮
        self.st_more = QToolButton()
        self.st_more.setObjectName("evoGhost")
        self.st_more.setText("没开播的")
        self.st_more.setCheckable(True)
        self.st_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.st_more.setProperty("_evo_hand_cursor", True)
        self.st_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.st_more.setToolTip("没开播、没查到的主播（点开看）")
        self.st_more.setVisible(False)
        self.column.addWidget(self.st_more)
        self.st_off_host = QWidget()
        self.st_off_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.st_off_box = QVBoxLayout(self.st_off_host)
        self.st_off_box.setContentsMargins(0, 0, 0, 0)
        self.st_off_box.setSpacing(CARD_GAP)
        self.st_off_grid = QGridLayout()
        self.st_off_grid.setContentsMargins(0, 0, 0, 0)
        self.st_off_grid.setSpacing(CARD_GAP)
        self.st_off_box.addLayout(self.st_off_grid)
        self.st_off_host.setVisible(False)
        self.column.addWidget(self.st_off_host)
        #: ⚠ 第 122 轮删：这三行原来建了一个 `self.more_text` 的 `QLabel`，**从来没塞进任何
        #: layout**（下面 `st_more.toggled` 紧跟着就接信号了）—— `apply_theme` 还在给它刷样式，
        #: 抓图上一辈子看不见。模板那边那个位置是 `<summary>` 里的 `span#es-st-more-text`
        #: （`:154`），壳里对应的是 `st_more` 自己的字（`:1330` `setText(more_text(...))`）
        self.st_more.toggled.connect(self._toggle_more)
        # ---------- 第 132 轮：多视角选择栏（`:185-189`，网页 sticky bottom，壳里跟在网格后面）----------
        self.pick_bar = QFrame()
        self.pick_bar.setObjectName("evoEsPickBar")
        #: ⚠ 第 216 轮：`esports.html:185` 那个 `role="region" aria-label="多视角选择栏"`
        self.pick_bar.setAccessibleName("多视角选择栏")
        pick_row = QHBoxLayout(self.pick_bar)
        pick_row.setContentsMargins(10, 8, 10, 8)
        pick_row.setSpacing(12)
        self.pick_info = QLabel("")
        self.pick_info.setObjectName("evoEsPickInfo")
        pick_row.addWidget(self.pick_info, 0)
        self.pick_hint = QLabel(PICK_HINT_MAX)
        self.pick_hint.setObjectName("evoEsPickHint")
        self.pick_hint.setProperty("ariaLive", "polite")   # `:187` role="status" aria-live
        self.pick_hint.setVisible(False)
        pick_row.addWidget(self.pick_hint, 0)
        pick_row.addStretch(1)
        self.pick_clear = QPushButton(PICK_CLEAR)
        self.pick_clear.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.pick_clear.setProperty("_evo_hand_cursor", True)
        self.pick_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_clear.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pick_clear.clicked.connect(self._clear_picks)
        pick_row.addWidget(self.pick_clear, 0)
        self.pick_go = QPushButton(PICK_GO)
        self.pick_go.setObjectName("evoEsPickGo")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.pick_go.setProperty("_evo_hand_cursor", True)
        self.pick_go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_go.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pick_go.clicked.connect(lambda: self.watch_custom.emit(list(self._picked)))
        pick_row.addWidget(self.pick_go, 0)
        self.pick_bar.setVisible(False)
        self.column.addWidget(self.pick_bar)
        self._sync_pick_bar()
        # 即将开始 / 最近结束
        self.up_title = QLabel("即将开始")
        self.up_title.setObjectName("evoSectionTitle")
        self.column.addWidget(self.up_title)
        self.up_rows = QVBoxLayout()
        self.up_rows.setContentsMargins(0, 0, 0, 0)
        self.up_rows.setSpacing(1)
        self.column.addLayout(self.up_rows)
        self.recent_title = QLabel("最近结束")
        self.recent_title.setObjectName("evoSectionTitle")
        self.column.addWidget(self.recent_title)
        self.recent_rows = QVBoxLayout()
        self.recent_rows.setContentsMargins(0, 0, 0, 0)
        self.recent_rows.setSpacing(1)
        self.column.addLayout(self.recent_rows)
        foot = QLabel(FOOTER)
        foot.setObjectName("evoLoNote")
        foot.setProperty("muted", True)
        self.column.addWidget(foot)
        self.column.addStretch(1)
        self.reload() if not defer else None
        self.apply_theme()

    # ---------- 子页（训练赛积分 / 每周总结）----------
    def select(self, key):
        """左栏点一项（`_esports_nav.html` 那三个链接的壳里版：切页 + 高亮）。"""
        if key not in self.pages:
            key = NAV_TABS[0][0]
        self._tab = key
        self.stack.setCurrentIndex(nav_index(key))
        for name, button in self.nav_items.items():
            button.setChecked(name == key)
            #: ⚠ 第 353 轮复查：`_esports_nav.html:7-9` live/scrims/weekly
            #: `aria-current="page"`——网页读屏念「当前页」。壳里 nav button
            #: 补 accessibleDescription（current 等价，这条是复查；选中态由 setChecked 切）
            button.setAccessibleDescription("当前页" if name == key else "")
        if key in self._sub_loaded and not self._sub_loaded[key]:
            self._load_sub(key)
        return key

    def current_tab(self):
        return self._tab

    def _load_sub(self, key):
        """那两个子页的数据（`panel_esports.scrims` / `.weekly` 那两条路由的壳里版）。

        打开一次下载一遍（`scrims_data.get()` 60 秒内不重下），不在后台定时下载。
        队徽用电竞页赛程文件里存着的那些，不为它另外下载。
        """
        import panel_esports
        import scrims_data

        kind = "weekly" if key == "weekly" else "scrims"
        got = scrims_data.get(kind=kind)
        now = datetime.now().astimezone()
        logos = panel_esports.team_logos()
        if key == "weekly":
            view = panel_esports.weekly_view(got, logos, self._wk_pick, now,
                                             link_fn=lambda **kw: "")
            self.weekly.set_view(view)
        else:
            view = panel_esports.scrims_view(got, logos, self._scrim_pick, now)
            self.scrims.set_view(view)
        self._sub_loaded[key] = True
        self.apply_theme()
        return got

    def _pick_scrim(self, event_id):
        """上面那排卡片点一场（`asked_pick` 给的是赛事 id，网页那边写在网址的 `e` 里）。"""
        self._scrim_pick = event_id
        return self._load_sub("scrims")

    # ---------- 数据 ----------
    def showEvent(self, event):
        QWidget.showEvent(self, event)
        if not self._loaded:
            self._loaded = True
            self.reload()

    def set_filter(self, live_only=None):
        """`:160` 那颗「只看开播」（`:561-565` 那颗 + `:386-396` `applyFilter()`）。

        网页是 `card.parentNode.hidden = onlyLive && !isLive`（`:393`）—— 主播卡藏的是
        外面那个 `<li>`，壳里就是卡片自己。`:395` 那句
        `none.hidden = !(onlyLive && finished && totalLive === 0)`：
        **只看开播 + 问完一轮 + 一个都没开播** 才露「现在没有人在播。」
        """
        self._only_live = (bool(getattr(self, "_only_live", False)) if live_only is None
                           else bool(live_only))
        if self.st_only.isChecked() != self._only_live:       # `toggled` 会再喊一次，挡掉
            self.st_only.setChecked(self._only_live)
            #: ⚠ 第 272 轮：`esports.html:161` `aria-pressed`——网页读屏念「已按下」。
            #: 壳里 setChecked 是视觉态，补 accessibleDescription
            self.st_only.setAccessibleDescription("已按下" if self._only_live else "")
        total = 0
        for card in self.streamer_cards.values():
            is_live = bool(getattr(card, "live", False))
            total += 1 if is_live else 0
            card.setVisible(not (self._only_live and not is_live))
        self.st_none.setVisible(self._only_live and bool(self._statuses) and total == 0)
        return total

    def pin_live_top(self):
        """`:161` 那颗「开播置顶」（`:438-453` `byLive()`）。

        网页 `:452-453` 是 `byLive(favGrid)` + `byLive(grid)` 两次、**稳定排序**、没有开关。
        ⚠ 壳里 `:1442-1451` 本来就把在播的塞主网格、其余进折叠栏 —— **默认就是置顶的**；
        这颗是那颗按钮的落点：点一下把名单本身按「在播的在前」稳定排一遍再重排网格，
        所以两堆内部那个顺序也是「在播优先」（网页 `byLive` 那一档）。

        ⭐ **第 130 轮 lead 拍板：这颗在壳里是幂等的稳定排序，不是开关** ——
        没有 `pressed` 态、没有「取消置顶」那一支（网页也没有），点第二次结果一样、看着像没反应，
        **那是幂等不是坏掉**，别当 bug 修。
        要让「点了才有可见变化」得改的是**默认行为**（默认按名单顺序摆、点过才置顶 =
        第 113 轮 `split_streamers()` 那笔账，网页那边是不是也该一起改要先想清楚）——
        单独一条提交、单独想，第 130 轮**不进 PR #297**，记成遗留。
        """
        order = sorted(self._data.get("streamers") or [],
                       key=lambda one: 0 if (self._statuses or {}).get(one["id"], {}).get("state") == "live" else 1)
        data = dict(self._data or {})
        data["streamers"] = order
        self._data = data
        self._place_streamers()
        return [one["id"] for one in order]

    def set_loading(self, on=True):
        """`:39` 那个骨架屏的状态位：赛程还没到手 → `:41` 那格写「正在获取赛程…」。

        网页那边是 `{% if not loaded %}{% if refreshing %}` 那一支（整页换成骨架屏 +
        `aria-busy="true"`）；壳里赛程是线程下好再 `set_data()` 的，所以露不露只看
        `loaded`：没到手就念一句，到手了收回去。
        """
        self.live_status.setText(LOADING_TEXT if on else "")
        #: ⚠ 第 264 轮：`esports.html:39` es-boot-skel `aria-busy="true" aria-label="正在加载赛程"`
        #: ——网页读屏念「正在加载赛程」。壳里 live_status 是 QLabel，变文字要
        #: setAccessibleDescription 才播报——同步
        self.live_status.setAccessibleDescription(LOADING_TEXT if on else "")
        self.live_status.setVisible(bool(on))
        return self.live_status

    def reload(self):
        """「再试一次」（模板 40 行那个链接）：有传进来的赛程就用它，没有就联网重下。"""
        self._data = collect(data=self._payload, now=self._now)
        self.set_data(self._data)
        return self._data

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        QTimer.singleShot(0, self._place_streamers)
        return self

    def eventFilter(self, obj, event):
        """`inner` 的宽度变了就重算主播网格几列。

        ⚠ 盯这一处而不是只盯 `resizeEvent`：页面 resize 到这一页时滚动区里面那个 `inner`
        还没跟着缩，一次 `singleShot(0)` 读到的还是上一帧（探针量到 1440 → 1100 那一趟
        `st_avail` 停在 1266、算成 4 列，`inner` 后来才变成 1010 —— 而 `inner` 缩的时候
        **页面自己不再发 resizeEvent**，就这么卡住了）。"""
        if obj is self._inner and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._place_streamers)
        return QWidget.eventFilter(self, obj, event)

    def _st_columns(self, avail):
        """主播网格几列：网页 `.es-st-grid` 的 `repeat(auto-fill, minmax(280px, 1fr))`。

        `floor((可用宽 + 间距) / (280 + 间距))`，至少一列。骨架还没摆好时（offscreen 上
        整棵树报 100×30）算出来是 0，`max(1, …)` 兜住。"""
        return max(1, (max(0, avail) + ST_MIN_GAP) // (ST_MIN_W + ST_MIN_GAP))

    def _place_streamers(self):
        """把主播卡按现在的列数重新摆一遍（列数和可用宽都没变就不动）。

        ⚠ 宽度还在追的时候就**再排一次**：`resizeEvent` 到这一页时滚动区里面那个 `inner`
        还没跟着缩，一次 `singleShot(0)` 有可能读到上一帧的宽度（探针量到 1440 → 1100
        那一趟停在 4 列，1184 那一帧算出来的）。"""
        avail = self._inner.width() if getattr(self, "_inner", None) is not None else self.width()
        was = getattr(self, "st_avail", None)
        if was != avail:
            self.st_avail = avail
            QTimer.singleShot(0, self._place_streamers)
        columns = self._st_columns(avail)
        # ⚠ 第 113 轮：原来这儿有一句「列数没变就 return」—— 两堆分好以后，
        # 谁在播一变（`set_statuses` → `_place_streamers`）两堆的内容就变了，
        # 列数没变也得重排
        # ⚠ 第 113 轮：**两堆**（模板 `esports.html:345-365` 那个 `show()`）：
        # 在播的进主网格 `#es-st-grid`，其余（没开播 / 没查到）进 `#es-st-off` 那个
        # `<details class="es-st-more">` 折叠栏里。名单 218 位全塞一个网格 → 215 张卡
        # 32 行、整页 8000 多高，右边那一列被最小宽撑到 836。
        # `split_streamers()` 那个函数第 38 轮就写好了，一直没人调
        # ⚠ 还没问过谁在播（`_statuses` 空）的时候**照名单顺序**摆：模板那边服务器先画
        # 218 张卡（`:134-149`，状态那一格是 `…`）、脚本问完了才 `show()` 分两堆 ——
        # 拿空 `_statuses` 去 split 会把 218 张全塞进折叠栏（`more.open = rest.length <= 12`
        # 那条注释说明的就是这一档：没查过的时候折叠栏是开的）
        self._follow_wanted()
        if self._statuses:
            on, rest, _live, _unknown = streamer_states(self._data, self._statuses)
        else:
            on, rest = [], list(self._data.get("streamers") or [])
            _live, _unknown = 0, len(rest)
        wanted = {"grid": [self.streamer_cards[one["id"]] for one in on if one["id"] in self.streamer_cards],
                  "off": [self.streamer_cards[one["id"]] for one in rest if one["id"] in self.streamer_cards]}
        for name, grid in (("grid", self.st_grid), ("off", self.st_off_grid)):
            items = wanted[name]
            for _ in range(grid.count()):
                item = grid.takeAt(0)
                if item is not None and item.widget() is not None:
                    item.widget().setParent(None)
            for index, card in enumerate(items):
                grid.addWidget(card, index // columns, index % columns)
        self.st_none.setVisible(not self._statuses and not wanted["grid"])
        self.st_more.setVisible(bool(wanted["off"]))
        self.st_more.setText(more_text(self._statuses, _unknown, [1] * len(wanted["off"])))
        #: `:374-375`：查到一轮以后那颗刷新才露出来（`:131` 那个 `hidden` 去掉）
        self.st_refresh.setVisible(bool(self._statuses))
        self.st_refresh.setEnabled(not self._asking)
        # `more.open = rest.length <= 12`（模板 `:364`）：第一趟按这条摆折叠栏，用户点过就不动
        if not getattr(self, "st_more_pinned", False) and hasattr(self.st_more, "setChecked"):
            self.st_more.setChecked(len(wanted["off"]) <= 12)
        self.st_off_host.setVisible(self.st_more.isChecked())
        self.st_columns = self._st_columns(avail)
        return self.st_columns

    # ⚠ 第 113 轮：原来这里是 `for row in reversed(range(self.st_grid.count())): self.st_grid.takeAt(row)`
    # —— `takeAt` 拿的是**第几个**项（`QLayout.itemAt(i)`），传进去的却是**行号**：
    # 215 张卡摆 108 行，循环只走 0..107 → 后面 110 项留在 grid 里、卡的 parent 还是那个 host
    # → 主播那张网格**越排越多**（抓图上 218 项、整页 8155 高、右边那一列被撑到 836）

    def _follow_wanted(self):
        """关注的那几个 id（`follows.KEY`，`follows.ids()`）。

        ⚠ 第 113 轮：`follow_of()` 里的 `follows.players(data)` 要的是 **payload** 形状
        （内层 `data` 键下面才有 `streamers` / `players`），`collect()` 传进去的是整个
        `{data, fetched_at, via}` 包装 → `follows.players()` 里 `data.get("streamers")`
        恒为 None → `follow` 里 `grid` 那一堆永远空、「我关注的」那张卡永远不画。
        这四处只用来把卡从主播那两堆挪到「我关注的」（模板 `:387 esRegroup`）。"""
        if not hasattr(self, "_follow_ids"):
            import follows  # noqa: PLC0415

            self._follow_ids = set(follows.ids())
        return self._follow_ids

    def sync_follow(self):
        """把主播两堆里的卡按关注重画一遍（模板 `esRegroup()`：关注了的那几张挪上去）。

        ⚠ 第 113 轮：模板那边卡是**同一批 DOM 节点**挪来挪去；壳里两个 layout 塞不了同一个
        widget，所以照同样的规则各画一份（`set_data` 和 `set_statuses` 各调一次）。"""
        wanted = self._follow_wanted()
        for key in list(self.st_cards):
            self.st_cards[key].setParent(None)
        self.st_cards = {}
        for item in self._data.get("streamers") or []:
            card = StreamerCard(self)
            card.set_member(item)
            card.clicked.connect(self._open)
            card.starred.connect(self._star)
            card.pick_toggled.connect(self._toggle_pick)
            card.set_followed(item["id"] in wanted)
            card.set_picked(item["id"] in self._picked)   # 重画之后把勾补回去
            self.st_cards[item["id"]] = card
        self.streamer_cards = dict(self.st_cards)
        self.follow.set_follow(self._data.get("follow") or {}, self._statuses)
        self._place_streamers()
        return self

    # ---------- 第 132 轮：选择栏那三件事（`:640-680` 那几个 JS 函数）----------
    def _toggle_pick(self, streamer_id, on):
        """圆点那一下（`:840-862` 委托）：进名册 / 出名册；满了弹那句话 3 秒。"""
        if on:
            if streamer_id in self._picked:
                return self._sync_pick_bar()
            if len(self._picked) >= PICK_MAX:
                self.pick_hint.setVisible(True)
                self._pick_hint_t.start()
                card = self.streamer_cards.get(streamer_id)
                if card is not None:
                    card.set_picked(False)   # 没进去，弹回去（`:656-658` 那档）
                return self._sync_pick_bar()
            self._picked.append(streamer_id)
        else:
            if streamer_id not in self._picked:
                return self._sync_pick_bar()
            self._picked.remove(streamer_id)
            self.pick_hint.setVisible(False)
        return self._sync_pick_bar()

    def _clear_picks(self):
        """`:864` 那颗「清空」：名册清零、卡上的勾全摘、栏收回去。"""
        self._picked = []
        self.pick_hint.setVisible(False)
        for card in self.streamer_cards.values():
            card.set_picked(False)
        return self._sync_pick_bar()

    def _sync_pick_bar(self):
        """`:659-667` `syncPickBar()`：格数、栏的露藏、存一份名册。"""
        n = len(self._picked)
        self.pick_info.setText(f"{PICK_INFO} {n} / {PICK_MAX} 位")
        self.pick_bar.setVisible(n > 0)
        app_settings.set_value(PICK_KEY, self._picked)
        return n

    def picked_ids(self):
        """名册的只读一份（看直播页那边「右键移出」之后同步回来也用这个口径）。"""
        return list(self._picked)

    def resync_picks(self):
        """第 133 轮（brief132 ⑥ 那条账）：看直播页右键移出把新名册存回 settings 之后，
        **这边当前这份**的栏不会自己知道——宿主 `show_page` 切回电竞页时调这个重读
        （和 `open_match` 那个 getattr 钩子同款口径）。没变就不动卡、不重写文件。"""
        fresh = [str(i) for i in (app_settings.get(PICK_KEY) or []) if str(i)]
        if fresh == self._picked:
            return len(self._picked)
        self._picked = fresh
        for sid, card in self.st_cards.items():
            card.set_picked(sid in fresh)
        self._sync_pick_bar()
        return len(self._picked)

    def _press_refresh(self):
        """`:385` 那颗：先把 `es-st-count` 写回「正在看谁在播…」，再问一遍（`ask(true)`）。

        网页是 `fetch` + `disabled` 两下；壳里 `set_statuses()` 就是那个 `show()` 的入口
        （`qt_esports_watch.py` 那条路回来调它），所以这里只管把两句话摆回去、把按钮按下去。"""
        self._asking = True
        self.st_refresh.setEnabled(False)
        self.st_count.setText(ASKING)
        self._asking = False
        self.st_refresh.setEnabled(True)
        if hasattr(self, "ask_statuses"):
            self.ask_statuses()
        return self

    def _toggle_more(self, on):
        """折叠栏那一下（模板 `more.open`）：用户点过就记住，别再被 `_place_streamers` 改回去。"""
        self.st_more_pinned = True
        self.st_off_host.setVisible(bool(on))

    def set_data(self, data):
        self._data = data or {}
        #: 第 114 轮：「再试一次」跟着 `loaded` / `stale` 露（`esports.html:40` / `:46`）
        self.reload_btn.setVisible(not self._data.get("loaded") or bool(self._data.get("stale")))
        if not self._data.get("loaded"):
            #: `:37-41` 那一支：赛程没到手 → 「正在获取赛程…」（骨架屏那一格）
            self.set_loading(True)
            self.live_none.setText("赛事信息没有读到，可能是网络连不上。")
            return self._data
        self.set_loading(False)
        self.read_at.setText(f"赛程读于 {self._data['read_at']}" if self._data.get("read_at") else "")
        #: `:43` `{% if stale %}`：那句「下面是 … 读到的赛程，可能不是最新的」（`:44` `.grow` 那一格）
        stale = bool(self._data.get("stale"))
        self.stale_text.setText(STALE_TEXT.format(read_at=self._data.get("read_at") or "") if stale else "")
        self.stale_text.setVisible(stale)
        # 正在进行
        live = self._data.get("live") or []
        for key in list(self.cards):
            self.cards[key].setParent(None)
            self.cards[key].deleteLater()
        self.cards = {}
        for index, event in enumerate(live):
            card = EventCard(self)
            card.set_event(event)
            card.opened.connect(self._open)
            self.live_grid.addWidget(card, index // 2, index % 2)
            self.cards[event["id"]] = card
        self.live_none.setText("") if live else self.live_none.setText(
            "现在没有正在进行的赛事")
        # 主播（218 位全建好，摆哪一堆由 `_place_streamers` 按在播与否分）
        self.sync_follow()
        self.st_title.setVisible(bool(self._data.get("streamers")))
        # `:86` 那个 `{% if streamers %}`：有主播名单才有「推荐主播」那颗（`qt_recommend.attach_button`）
        if getattr(self, "_rec_button", None) is not None:
            self._rec_button.setVisible(bool(self._data.get("streamers")))
        # 即将开始 / 最近结束
        self._fill_rows(self.up_rows, self._data.get("upcoming") or [], "看名单和直播", True)
        self.up_title.setVisible(bool(self._data.get("upcoming")))
        self._fill_rows(self.recent_rows, self._data.get("recent") or [], "已结束", False)
        self.recent_title.setVisible(bool(self._data.get("recent")))
        # 我关注的
        self.follow.set_follow(self._data.get("follow") or {}, self._statuses)
        # 还没问过谁在播就是「正在看谁在播…」；问过了才写「在播 N / M 位」或「没查到」
        total = len(self._data.get("streamers") or [])
        self.st_count.setText(ASKING if not self._statuses else live_summary(self._statuses, total))
        #: ⚠ 第 294 轮：`esports.html:158` es-st-count `role="status" aria-atomic="true"`
        #: ——网页读屏整块念「正在播 N 个」。壳里 QLabel 变文字，补 accessibleDescription 同步
        self.st_count.setAccessibleDescription(ASKING if not self._statuses else live_summary(self._statuses, total))
        self.apply_theme()
        if not self._statuses and not getattr(self, "_live_pending", False):
            self._ask_live()  # 名单画完了才去问谁在播（网页那边也是先画再问）
        return self._data

    def _fill_rows(self, layout, events, note, watch):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for event in events:
            row = EventRow(self, watch=watch)
            row.set_event(event, note)
            row.opened.connect(self._open)
            layout.addWidget(row)

    def _open(self, event_id):
        self.watch.emit(event_id)
        return event_id

    def _star(self, streamer_id):
        """星星（`_esports_follow.html:11` 那个 `star()` + `:70` `toggle()`）。

        ⚠ 第 116 轮以前这个方法只把卡上那颗按钮的字从 ☆ 翻成 ★ —— `follows.set_following()`
        全仓库零个调用，**关掉这一页名单就没了**（文档里还写着「第 25 轮接 `follows.save()`」）。
        现在照网页那一支：写 `settings.json` → 重画「我关注的」→ `notify` 还没问过的话
        问一句「开播时通知你？」（`:76` 那一问）。
        """
        import follows

        card = self.streamer_cards.get(streamer_id)
        known = streamer_id in (follows.ids() or [])
        want = not (card.followed if card is not None else known)
        follows.set_following(streamer_id, want)
        # ⚠ 名单一变，`players` / `events` / `idle` 三样都得跟着重算 —— 网页那边是
        # `F.onChange(render)` 现算的（`:236`），壳里以前只把 `ids` 塞回去：关注栏拿到一份
        # 空的 `players`，一格都不画、`follow_count` 数出「关注了 0 位」（第 116 轮量的）
        # ⚠ 喂进去的是 `self._payload`（原始赛程那一列：`events` / `players` / `streamers`），
        # 不是 `self._data` —— 那一份是 `collect()` 分好组的（没有 `events` 这个键）
        follow = follow_of(self._payload, self._now)
        self._data["follow"] = follow
        if card is not None:
            card.set_followed(want)
        self.follow.set_follow(follow, self._statuses)
        if want and follow.get("notify") is None:
            self._ask_follow_notify(card.name.text() if card is not None else "")
        return streamer_id

    def _say(self, text):
        """`esports.html:81` `#es-fav-msg` 的壳等价：顶部一条 role=status 横幅，8 秒收。

        ⚠ 第 233 轮：网页 `F.onFail`（`:329-335`）写红字；壳里 setNotify 失败喊这句。"""
        if not text:
            self.msg.setVisible(False)
            return
        self.msg_text.setText(text)
        self.msg.setVisible(True)
        self._msg_timer.start()

    def _toggle_notify(self, on):
        """右上角那颗开关（模板 `:66-68` + `:242` `F.setNotify`）：`follows.set_notify()` 写下去。"""
        import follows

        #: ⚠ 第 233 轮：`esports.html:81` 那个 `#es-fav-msg`（`role="status"` hidden）
        #: ——网页 `F.onFail`（`:329-335`）setNotify 失败写红字 8 秒收；壳里原来
        #: set_notify 炸了静默
        try:
            follows.set_notify(on)
        except Exception:  # noqa: BLE001
            self._say("没能" + ("开启" if on else "关闭") + "开播通知，请重试。")
            return
        follow = follow_of(self._payload, self._now)
        self._data["follow"] = follow
        self.follow.set_follow(follow, self._statuses)
        return on

    def _ask_follow_notify(self, name=""):
        """`:76` 那一问：`follows.notify()` 是 `None`（还没问过）才问，答过一次就不问了。"""
        import follows

        if follows.notify() is not None:
            return None
        dialog = FollowNotifyDialog(self, name)
        dialog.asked_notify.connect(self._follow_notify)
        self._follow_dialog = dialog
        dialog.show()   # ⚠ `show()` 不是 `exec()`（铁律 5：不卡住逐颗按那一轮）
        return dialog

    def _follow_notify(self, on, dialog=None):
        """对话框那两颗按钮落到页面上这侧：`follows.set_notify` + 重画那一块 + 关掉框。"""
        import follows

        follows.set_notify(on)
        follow = follow_of(self._payload, self._now)
        self._data["follow"] = follow
        self.follow.set_follow(follow, self._statuses)
        if dialog is not None:
            dialog.close()
        return on

    # ---------- 谁在播（第 83 轮：`set_statuses` 以前零个调用）----------
    # 网页那边是页面脚本问 `GET /esports/live` 再一张一张填（`esports.html:346` 那段）；
    # 壳里 `set_statuses()` 写好了、**全仓库零个调用** → 主播卡永远「…」、
    # 「主播」那一行永远「正在看谁在播…」、赛事卡永远没有「N / M 在播」、
    # 「我关注的」那组在播的永远不进格子。
    # 查状态要联网问直播间，扔线程里，回来一个 `QTimer` 在主线程上收。

    def _ask_live(self):
        import esports_data
        import threading

        data = self._payload or esports_data.cached()
        streamers = (self._data or {}).get("streamers") or []
        live = (self._data or {}).get("live") or []
        if not streamers and not live:
            return None  # 没名单也没赛事，问了也是空
        if not LIVE_ASK:
            return None  # 测试按掉了（`_ask_live_off()`）
        self._live_pending = True
        self._live_box = None
        self._live_wait = 0

        def work():
            box = {}
            try:
                box["got"] = live_statuses(data)
            except Exception as error:  # noqa: BLE001  连不上就留着 ASKING 那句
                box["error"] = str(error)
            self._live_box = box

        threading.Thread(target=work, name="evo-live", daemon=True).start()
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(400)
        self._live_timer.timeout.connect(self._live_tick)
        self._live_timer.start()
        return True

    def _live_tick(self):
        """线程回来了没有：没回来接着等（400 ms 一次、150 次 = 60 秒，超了当没查到）。

        60 秒就是 `panel_esports.STATUS_SECONDS` —— 网页那边页面每 60 秒问一次，
        壳里这个上限跟它对齐。218 个直播间实测 11–20 秒回来，卡太紧会误报「没查到」。"""
        self._live_wait = getattr(self, "_live_wait", 0) + 1
        box = getattr(self, "_live_box", None)
        if box is None:
            if self._live_wait > 150:
                self._live_timer.stop()
                self._live_pending = False
                self.st_count.setText("没查到谁在播，可能是网络连不上")
                self.set_statuses({})   # 每张卡照网页 `paint(card, undefined)` 写「没查到」
            return None
        self._live_timer.stop()
        self._live_pending = False
        if box.get("error"):
            self.st_count.setText("没查到谁在播，可能是网络连不上")
            self.set_statuses({})
            return box
        self._data["event_counts"] = box["got"].get("events") or {}
        self.set_statuses(box["got"].get("streamers") or {})
        return box["got"]

    def set_statuses(self, found):
        """`/esports/live` 那份（`{主播 id: {state, title, …}}`）。"""
        self._statuses = found or {}
        for item_id, card in self.streamer_cards.items():
            card.set_state(self._statuses.get(item_id))
        follow = dict(self._data.get("follow") or {})
        follow["grid"] = [item for item in (self._data.get("streamers") or []) if item["id"] in self._statuses
                          and state_text(self._statuses[item["id"]])[1]]
        self.follow.set_follow(follow, self._statuses)
        self._place_streamers()   # 谁在播一变，两堆的内容就变（模板 `show()` 那一支）
        self.st_count.setText(live_summary(self._statuses, len(self._data.get("streamers") or [])))
        for event_id, card in self.cards.items():
            info = (self._data.get("event_counts") or {}).get(event_id)
            card.set_count(count_text(info))
        self.apply_theme()
        return self._statuses

    # ---------- 测试要看的 ----------
    def data(self):
        return self._data

    def loaded(self):
        return self._loaded

    def statuses(self):
        return self._statuses

    def card_count(self):
        return len(self.cards)

    def streamer_count(self):
        return len(self.streamer_cards)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.read_at.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.st_count.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.st_more.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        #: ⚠ 第 123 轮 `qt_contrast` 那 1 处：药丸那三个色号照当前主题重刷（原来只在建时刷一次 dark）
        self.admin_label.setStyleSheet(admin_sheet(colors))
        for widget in self.findChildren(QLabel):
            if widget.objectName() == "evoSectionTitle":
                widget.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
            elif widget.objectName() == "evoEsNone":
                widget.setStyleSheet(f"color: {colors['muted']}; font-size: 12px; padding: 6px 0;")
            elif widget.objectName() == "evoEsPlat":
                widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
            elif widget.objectName() == "evoEsNav":
                widget.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for button in self.nav_items.values():
            on = button.isChecked()
            button.setStyleSheet(
                f"QPushButton {{ text-align: left; padding: 7px 10px; border: 0; border-radius: 7px;"
                f" font-size: 12.5px; color: {colors['text'] if on else colors['muted']};"
                f" background: {colors['card'] if on else 'transparent'}; }}"
                f"QPushButton:hover {{ background: {colors['card']}; }}")


from PySide6.QtCore import QRect  # noqa: E402  （DotLabel 用）


__all__ += ["DotLabel", "ElideLabel", "EventCard", "EventRow", "StreamerCard", "FollowSection", "EsportsPage",
            "ES_ADMIN", "ES_ADMIN_TIP", "ES_ADMIN_QSS", "admin_style"]  # 第 121 轮：`:90` 那颗药丸
