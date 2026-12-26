# -*- coding: utf-8 -*-
"""七个片（第 39 轮，阶段 4 收尾）——真模板只剩这七个了。

| 片 | 行 | 是什么 |
|---|---|---|
| `_season_import.html` | 78 | 「录入历史赛季数据」那一块（`import_box` + `import_script` 两个宏）：设置页「识别」一节和赛季页最上面都用 |
| `_calibration_notices.html` | 63 | 识别校准那三条提醒 + 首次使用引导那 5 步 + 两个 `<template>`（挂在 `base.html`，每页都有） |
| `_phone_transfer.html` | 20 | 「传到手机」弹窗：安卓版可扫的一次性二维码 + 网卡下拉 |
| `_notice_log.html` | 19 | 公告卡片「更新日志」那一栏（`CHANGELOG.md` 所有版本，正在用的标「当前版本」） |
| `_rec_icons.html` | 18 | **9 个 24×24 线条图标的 SVG**（2026-11-21 用户要的：别只用颜色分，自己画图标） |
| `_apex_config_dialog.html` | 12 | 「应用到 Apex 游戏设置」确认弹窗（列出要改的几项，点「确认应用」才写） |
| `radar_fragment.html` | 2 | 只有六维图那张卡片（`GET /radar` 换掉旧卡片） |

一共 212 行，`panel/templates/*.html` 82 个里搬完 75 个；剩下 `esports_scrims`(164) `esports_weekly`(145)
两个整页 + 四个 JS 片（`_recordings_watch_edit_render` 254 / `_preview` 144 / `_keys` 109 / `_autosave_js` 79）。

**`_rec_icons` 那 9 条是真 SVG**，不是 path 名字表：`<circle>` 和 `<path d="…">` 混着，`d` 里 `M m L l H h V v
C c A a Z z` 都有。所以这一轮顺手写一个**极简 SVG 片段解析**（`svg_path`）——只认这 9 条里出现的那些元素和
命令，不是完整解析器。`A`（椭圆弧）转 `QPainterPath.arcTo`。`ev-assist-knock` 那个 `stroke-dasharray="3 2.4"`
要留成虚线（`Qt.PenStyle.DashLine`）。
"""

import re

# ---------- 一、录入历史赛季数据（_season_import 78 行）----------
SEASON_NAME = "录入历史赛季数据"
#: ⚠ 第 119 轮 `_season_import.html:19` 整句照抄。壳里原来把 `:17`（正在录入那一支）的尾巴
#: 「每读到一个响一声。鼠标别停在数字上，弹出的说明框会挡住。」也接在后面，还把「以前的赛季」
#: 写成「以前打过的赛季」—— `:19` 那支真正的尾巴是「Evo 会把每个赛季的合计读下来。
#: 读到的先放在"赛季"页面待核对，你看过、点保存才算数」（`qt_copy` 严口径缺的三条就是它）。
#: ⚠ 第 154 轮改口：模板那句尾巴上 `{% if on_settings and mode.pending %}（现在有 N 项待核对）
#: {% endif %}` **就在这句里**——设置页那一支有待核对就拼上（`SEASON_PENDING`）；同一个判断
#: `:24` 那个「去核对 →」按钮那一支也在用（`import_texts` 的 `go_review`）
SEASON_DESC = ('点"开始录入"以后的 {minutes} 分钟里，在游戏里打开"数据"页、一个一个点以前的赛季，'
               'Evo 会把每个赛季的合计读下来。读到的先放在"赛季"页面待核对，你看过、点保存才算数')
#: ⚠ 第 119 轮 `:17`：最后那两个字模板写的是「挡住**数字**」—— 鼠标停在数字上弹出来的那个说明框
#: 挡住的是**数字**（`:13` `season_stats.py` 那份说明也是这么说的：带 % ： 的字算被挡住）。
#: 壳里少这两个字，`qt_copy` 就把「弹出的说明框会挡住数字」整片报缺
SEASON_DESC_ACTIVE = ('在游戏里打开"数据"页（中间写着你的名字、右边能选赛季的那一页），一个一个点右边下拉菜单里的'
                      '赛季，每读到一个响一声。鼠标别停在数字上，弹出的说明框会挡住数字')
SEASON_LIVE = "正在录入 · 还剩 {clock}"
SEASON_LIVE_SR = "，{minutes} 分钟内有效"
#: ⚠ 第 119 轮 `:16`：模板那个 `#season-import-count` 里就一句「当前有 N 项待核对」
#: （`role="status" aria-atomic="true"`，每秒走、有变化才播报）。壳里自己接了一截
#: 「（修改完成后刷新页面，查看最新读数）」—— 第 56 类，壳里编的
SEASON_COUNT = "当前有 {pending} 项待核对"
#: 播报那一份：模板靠 `aria-atomic` 让读屏软件把同一句话再念一遍，壳里读屏念的也是它
SEASON_COUNT_NEW = "当前有 {pending} 项待核对"
#: ⚠ 第 154 轮 `_season_import.html:19` desc 那个尾巴：设置页那一支（`on_settings`）有待核对
#: 就拼上「（现在有 N 项待核对）」—— `qt_copy --min 3` 探出来缺的「现在有」就是它
SEASON_PENDING = "（现在有 {pending} 项待核对）"
SEASON_DEMO = "正在看演示数据，不能录入"
SEASON_START = "开始录入"
SEASON_STOP = "结束录入"
SEASON_GO_REVIEW = "去核对 →"
SEASON_TICK_MS = 1000
SEASON_POLL_MS = 3000


def mmss(seconds):
    """`import_script` 第 58 行那个 `mmss`：`Math.floor(s/60) + ":" + String(s%60).padStart(2,"0")`。"""
    got = max(0, int(seconds or 0))
    return f"{got // 60}:{str(got % 60).zfill(2)}"


def import_mode(mode):
    """`data-active` / `data-remaining` / `data-pending` / `data-latest-pending` 那四个 → 一份纯数据。"""
    got = dict(mode or {})
    return {"active": bool(got.get("active")), "remaining": int(got.get("remaining") or 0),
            "pending": int(got.get("pending") or 0), "latest_pending": int(got.get("latest_pending") or 0),
            "minutes": int(got.get("minutes") or 0), "demo": bool(got.get("demo"))}


def import_texts(mode, next_page="", on_settings=False):
    """`import_box` 那个宏：没开是说明 + 「开始录入」；开着是倒计时 + 读到几项 + 「结束录入」。

    ⚠ 第 154 轮：`desc` 的尾巴也是模板带条件的——`:19` `{% if on_settings and mode.pending %}`
    拼「（现在有 N 项待核对）」，跟 `go_review` 同一个判断，先算出来再拼句。"""
    got = import_mode(mode)
    go_review = bool(on_settings and got["pending"] > 0)
    desc = SEASON_DESC_ACTIVE if got["active"] else SEASON_DESC.format(minutes=got["minutes"])
    if go_review:
        desc += SEASON_PENDING.format(pending=got["pending"])
    out = {"title": SEASON_NAME, "next": next_page, "active": got["active"], "demo": got["demo"],
            "clock": mmss(got["remaining"]), "live": SEASON_LIVE.format(clock=mmss(got["remaining"])),
            "live_sr": SEASON_LIVE_SR.format(minutes=got["minutes"]),
            "count": SEASON_COUNT.format(pending=got["pending"]),
            "desc": desc,
            "go_review": go_review,
            "action": SEASON_STOP if got["active"] else SEASON_START,
            "start_disabled": not got["active"] and got["demo"]}
    return out


def import_should_reload(status, shown, latest, dirty):
    """`import_script` 那个 3 秒轮询的规矩：

    - 到时间了（`not status.active`）而且没在改 → 刷新（变回「开始录入」）
    - 读到新的（`pending` 或 `latest_pending` 变了）而且没在改 → 刷新
    - 正在改某一项时不刷新（免得改的东西丢了），在待核对那一行说一句
    """
    got = dict(status or {})
    new_pending = int(got.get("pending") or 0)
    new_latest = int(got.get("latest_pending") or 0)
    changed = new_pending != int(shown or 0) or new_latest != int(latest or 0)
    if dirty:
        return False, SEASON_COUNT_NEW.format(pending=new_pending) if changed else ""
    if not got.get("active"):
        return True, ""
    if changed:
        return True, ""
    return False, ""


# ---------- 二、识别校准那三条提醒（_calibration_notices 63 行）----------
CORE_STEPS = (("lobby", "① 大厅界面", "待校准（进大厅自动完成）"),
              ("hud", "② 对局 HUD", "待校准（对局留帧，赛后自动完成）"),
              ("summary", "③ 战绩总结页区域", "待校准（打 1 把游戏后自动完成）"),
              ("xp", "④ 经验值页", "待校准（排位经验值页停 1–2 秒自动完成）"),
              ("pack", "⑤ 开箱计数器区域", "待校准（开 1 个箱子后自动完成）"))
PENDING_CORE = (("lobby", "大厅"), ("hud", "对局 HUD"), ("summary", "总结页"), ("xp", "经验值页"))
#: ⚠ 第 119 轮 `:6` `:7`：那两个 `<li>` 壳里原来只有「总结页」「开箱」两个字 ——
#: 模板那两个 li 整句是「战绩总结页区域（下一局总结页）」和「开箱计数器区域（下次开箱）」，
#: `data-cal-pending` 那个键才是 summary / pack（壳里 `pending_areas()` 比的是键，不受影响）
PENDING_AREAS = (("summary", "战绩总结页区域（下一局总结页）"), ("pack", "开箱计数器区域（下次开箱）"))
#: ⚠ 第 117 轮：`_calibration_notices.html:3` 那个 `<strong>` 是
#: 「检测到游戏分辨率变更为 <span class="num">1920×1080</span>」——
#: 模板那个片是「检测到游戏分辨率变更为」（`为` 在 span **前面**），
#: 壳里原来少了那个「为」，尺子就报缺。**数字在字后面**，所以常量收一个 `{0}`
RES_TITLE = "检测到游戏分辨率变更为 {0}"
RES_BODY = "以下区域将自动重新校准，并将 OpenCV 识别区域保存到本机。"
ASPECT_TITLE = "检测到非官方适配画面比例"
#: ⚠ 第 119 轮 `:14`：`<p>` 那句是「检测到非官方适配画面比例 **{标签}**，已将不匹配的旧本机校准
#: 置为不适用，请打 1 把排位赛完成大厅、对局 HUD、总结页与经验值页自动适配。」
#: 壳里只有 `ASPECT_TITLE` + `f"{ASPECT_TITLE} {extra}"`（extra 就是那个标签）——
#: 后半句整个没有，`qt_copy` 报三条（置为不适用 / 把排位赛完成大厅 / 总结页与经验值页自动适配）
ASPECT_BODY = "已将不匹配的旧本机校准置为不适用，请打 1 把排位赛完成大厅、对局 HUD、总结页与经验值页自动适配。"
ONBOARD_TITLE = "首次使用自适应校准：请先打 1 把游戏并开 1 个箱子"
#: ⚠ 第 119 轮 `:29` 整句照抄：壳里原来收在「…的 OpenCV 区域。」—— 模板是「…的 OpenCV
#: **识别**区域，各页独立生效、顺序不限。」（`各页独立生效` 那五个字 `qt_copy` 报的就是它）
ONBOARD_DESC = ("打 1 把排位赛（结算时在总结页和经验值页各停留 1–2 秒）再开 1 个组合包。Evo 会按分辨率自动定位并"
                "保存大厅、对局 HUD（赛后离线校准、对局中 0 OCR）、结算页与开箱的 OpenCV 识别区域，"
                "各页独立生效、顺序不限。")
ONBOARD_DISMISS = "我知道了"
PACK_PROMPT = "本局战绩区域已自动适配完成，请前往游戏内「组合包」页面开启 1 个组合包以自动完成开箱适配"


def size_label(size):
    """`status.current_screen_size|join('×')`。"""
    return "×".join(str(part) for part in (size or []))


def aspect_label(status):
    got = dict(status or {})
    return str(got.get("detected_aspect_label") or "")


def aspect_text(label=""):
    """`:14` 那个 `<p>` 整句（第 119 轮）：「检测到非官方适配画面比例 {标签}，已将不匹配的旧本机校准…」。

    模板那个标签是 `<strong class="num">` 夹在句子中间（前一个字是空格、后一个字是全角逗号），
    壳里是一个 `QLabel` 整句画 —— 数字那一段单独上一份 QSS（`evoCalSize` 那个等宽风格）。"""
    head = f"{ASPECT_TITLE} {str(label or '').strip()}".strip()
    return f"{head}，{ASPECT_BODY}" if head else ASPECT_TITLE


def notices_part(status, onboarding=None):
    """`base.html` 那个三分支：`needs_ranked_calibration` → 比例提醒；`should_show_onboarding` → 引导那一大块；
    `resolution_changed` → 分辨率提醒；都不是 → 空。"""
    state = dict(onboarding or {})
    if state.get("needs_ranked_calibration"):
        return "unadapted", aspect_label(state)
    if state.get("should_show_onboarding"):
        return "onboarding", ONBOARD_TITLE
    if state.get("resolution_changed"):
        return "resolution", size_label((status or {}).get("current_screen_size"))
    return "", ""


def pending_areas(status):
    """`data-cal-pending` 那两个（`summary` / `pack`）：`pending_types` 里有才显。"""
    got = dict(status or {})
    have = set(got.get("pending_types") or [])
    return [label for key, label in PENDING_AREAS if key in have]


def pending_core(status):
    """`data-cal-core-pending` 那四个：`pending_core_types` 里有才显。"""
    got = dict(status or {})
    have = set(got.get("pending_core_types") or [])
    return [label for key, label in PENDING_CORE if key in have]


def onboarding_steps(onboarding=None):
    """引导那 5 步：`{key, label, pending_text, ready}`。"""
    state = dict(onboarding or {})
    out = []
    for key, label, pending in CORE_STEPS:
        out.append({"key": key, "label": label, "pending_text": pending, "ready": bool(state.get(f"{key}_ready"))})
    return out


def pack_prompt(onboarding=None):
    got = dict(onboarding or {})
    return bool(got.get("prompt_pack") or got.get("pack_prompt"))


# ---------- 三、传到手机（_phone_transfer 20 行）----------
PHONE_TITLE = "传到手机"
PHONE_DESC = ("手机和电脑连同一个 Wi-Fi，在手机上的 Evo Tracker 里打开「我的 → 扫码导入」。Windows 问要不要允许 "
              "Evo 访问网络时，请点「允许」。")
PHONE_ADAPTER = "电脑的网络"
PHONE_CLOSE = "关闭"
PHONE_RETRY = "重新生成"


def phone_texts(ready=False, status=""):
    got = {"ready": bool(ready), "status": str(status or ""), "adapter_shown": bool(ready)}
    return got


# ---------- 四、公告卡片的更新日志（_notice_log 19 行）----------
NC_EMPTY = "没找到更新日志"
NC_CURRENT = "当前版本"


def log_versions(log, version=""):
    """`CHANGELOG.md` 所有版本，新的在上面；正在用的这一版标「当前版本」。"""
    out = []
    for index, one in enumerate(log or []):
        got = dict(one or {})
        out.append({"version": str(got.get("version") or ""), "date": str(got.get("date") or ""),
                    "current": str(got.get("version") or "") == str(version),
                    "groups": [group for group in (got.get("groups") or []) if group.get("items")]})
    return out


def log_empty(log):
    return not log


# ---------- 五、应用到 Apex 的确认弹窗（_apex_config_dialog 12 行）----------
APEX_TITLE = "应用到 Apex 游戏设置"
APEX_DESC = "请先退出 Apex。Evo 会先备份原配置，再应用以下改动。"
APEX_CANCEL = "取消"
APEX_ALLOW = "确认应用"
APEX_BACKUP_KEEP = 20


def apex_diff_lines(diff):
    """`tools_apex_config.js:26-31` 填的那几项 → 一行一句。

    ⚠ 第 113 轮：JS 那边 `change` 的键是 **`before` / `after`**（`preview.append({"key", "before", "after"})`，
    `apex_config_edit.py:264`），不是 `old` / `new`；`before === ""` 显示「空」、`?? "未设置"`。
    壳里原来读 `old` / `new` 两个键 → 每一行都是「：→ None」。`qt_apex_settings.diff_of()`
    现在直接把拼好的 `text` 递过来（走 `text` 那一支），这一支留给别的调用方。"""
    out = []
    for one in diff or []:
        got = one if isinstance(one, dict) else {"text": str(one)}
        if got.get("text"):
            out.append(str(got["text"]))
        elif "before" in got or "after" in got:
            before = got.get("before")
            after = got.get("after")
            out.append(f"{got.get('key') or ''}：{'未设置' if before is None else ('空' if before == '' else before)}"
                       f" → {'空' if after == '' else after}")
        else:
            out.append(f"{got.get('file') or ''}：{got.get('key') or ''} → {got.get('new')}")
    return out


# ---------- 六、六维图那张卡片（radar_fragment 2 行）----------
RADAR_FRAGMENT_URL = "/radar"


def radar_replace(card, size, range_label):
    """`{% from "_radar.html" import radar_card with context %}{{ radar_card(radar, size, range_label) }}`——
    后台下载好全体玩家的数据以后，用这一段换掉旧的卡片。"""
    return {"url": RADAR_FRAGMENT_URL, "size": int(size or 0), "range_label": str(range_label or ""),
            "card": card if isinstance(card, dict) else {}}


# ---------- 七、录像页那 9 个图标（_rec_icons 18 行）----------
EV_ICON_VIEWBOX = 24
EV_ICON_STROKE = 2.2
EV_ICON_FALLBACK = '<circle cx="12" cy="12" r="5"/>'
EV_ICON_PATHS = {
    "ev-knock": '<circle cx="12" cy="12" r="6"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    "ev-assist-knock": '<circle cx="12" cy="12" r="6" stroke-dasharray="3 2.4"/>'
                       '<path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    "ev-kill": '<path d="M12 3a8 8 0 0 0-8 8c0 2.6 1.3 4.6 3 5.8V20h10v-3.2c1.7-1.2 3-3.2 3-5.8a8 8 0 0 0-8-8z"/>'
               '<circle cx="9" cy="11.5" r="1.4" fill="currentColor"/>'
               '<circle cx="15" cy="11.5" r="1.4" fill="currentColor"/>'
               '<path d="M10 20v-2.5M14 20v-2.5"/>',
    "ev-assist": '<path d="M2 9.5h3.5l2.5-2h4l-3.2 3.2a1.4 1.4 0 0 0 2 2l1.7-1.7 5.2 5.2"/>'
                 '<path d="M22 9.5h-3.5l-2.5-2"/>'
                 '<path d="M5.5 9.5v5l5 5a1.3 1.3 0 0 0 1.8-1.8l.4.4a1.3 1.3 0 0 0 1.8-1.8l.4.4a1.3 1.3 0 0 0 '
                 '1.8-1.8l.4.4a1.3 1.3 0 0 0 1.8-1.8l-.2-.2V9.5"/>',
    "ev-knocked": '<path d="M12 3v11M7 9.5l5 5 5-5M4 20h16"/>',
    "ev-revived": '<path d="M12 17V6M7 10.5l5-5 5 5M4 20h16"/>',
    "ev-dead": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/>'
               '<path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    "ev-respawned": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 3.5v4.5H15"/>',
    "ev-champion": '<path d="M4 19h16M5 16 4 7l5 3.5L12 5l3 5.5L20 7l-1 9z"/>',
}
EV_ICON_CSS = {
    "ev-knock": "#e0b44c",
    "ev-assist-knock": "#c79b4a",
    "ev-kill": "#e06a5c",
    "ev-assist": "#d08a80",
    "ev-knocked": "#e0b44c",
    "ev-revived": "#6cb8a0",
    "ev-dead": "#8a9099",
    "ev-respawned": "#6cb8a0",
    "ev-champion": "#e8c860",
}


def ev_icon_svg(css):
    """`(EV_ICON_PATHS.get(css) or EV_ICON_FALLBACK) | safe`。"""
    return EV_ICON_PATHS.get(css) or EV_ICON_FALLBACK


def ev_icon_color(css, colors=None):
    got = dict(colors or {})
    return got.get(css) or EV_ICON_CSS.get(css) or "#8a9099"


def ev_icon_dash(css):
    """`ev-assist-knock` 那个 `stroke-dasharray="3 2.4"`（虚线准星）。"""
    got = ev_icon_svg(css)
    match = re.search(r'stroke-dasharray="([0-9.]+)[ ,]+([0-9.]+)"', got)
    return (float(match.group(1)), float(match.group(2))) if match else None


_EV_TAGS = re.compile(r"<(circle|path)\b([^>]*?)/?>")
_ATTR = re.compile(r'([a-zA-Z-]+)="([^"]*)"')


def svg_pieces(svg):
    """把那段 SVG 抠成 `[{"kind", ...}]`：`circle` 有 `cx cy r` 和 `fill`，`path` 有 `d`。

    只认这 9 条里出现的那些元素——不是完整 SVG 解析器。
    """
    out = []
    for match in _EV_TAGS.finditer(svg or ""):
        attrs = dict(_ATTR.findall(match.group(2)))
        if match.group(1) == "circle":
            out.append({"kind": "circle", "cx": float(attrs.get("cx") or 0), "cy": float(attrs.get("cy") or 0),
                        "r": float(attrs.get("r") or 0), "fill": attrs.get("fill") or "",
                        "dash": attrs.get("stroke-dasharray") or ""})
        else:
            out.append({"kind": "path", "d": attrs.get("d") or "", "fill": attrs.get("fill") or "",
                        "dash": attrs.get("stroke-dasharray") or ""})
    return out


def ev_icon_pieces(css):
    return svg_pieces(ev_icon_svg(css))


# ---------- 八、那个极简 SVG path 解析（第 39 轮自己写的）----------
def svg_path(d):
    """SVG 的 `d` → `QPainterPath`。只支持这 9 条图标里用到的命令：

    `M m`（落笔）`L l`（直线）`H h`（横绝对）`V v`（纵绝对）`C c`（三次贝塞尔）`A a`（椭圆弧）`Z z`（闭合）。

    切法：命令字母和数字用同一个正则一次切出来（`[Mm…Zz]|[-+]?\\d…`），一个游标走到底。`M` 后面跟的隐式
    `L` 要自己换（SVG 规范：`M x y x2 y2` 是「落笔再画一条」）。`A` 转 `_add_arc`。
    """
    from PySide6.QtGui import QPainterPath

    order = "MmLlHhVvCcSsQqTtAaZz"
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)", str(d or ""))
    path = QPainterPath()
    cursor = [0.0, 0.0]
    start = [0.0, 0.0]
    index = 0
    cmd = "M"

    def nxt():
        """读一个数**并推进游标**——外面别再加 `index += N`，否则连读两次拿到同一个数。"""
        nonlocal index
        got = float(tokens[index]) if index < len(tokens) else 0.0
        index += 1
        return got

    while index < len(tokens):
        token = tokens[index]
        if token in order:
            cmd = token
            index += 1
            if cmd in "Zz":
                cursor[0], cursor[1] = start
                if path.elementCount() > 1:
                    path.closeSubpath()
            continue
        if cmd in "Mm":
            # `nxt()` 自己推进游标（第一版是外面 `index += 2`，结果 `nxt()` 连读两次拿到同一个数）
            x, y = nxt(), nxt()
            if cmd == "m":
                x += cursor[0]
                y += cursor[1]
            path.moveTo(x, y)
            cursor[0], cursor[1] = x, y
            start[0], start[1] = x, y
            cmd = "l" if cmd == "M" else "L"  # M 后面跟的是隐式 L
            continue
        if cmd in "Ll":
            x, y = nxt(), nxt()
            if cmd == "l":
                x += cursor[0]
                y += cursor[1]
            path.lineTo(x, y)
            cursor[0], cursor[1] = x, y
            continue
        if cmd in "Hh":
            x = nxt()
            if cmd == "h":
                x += cursor[0]
            path.lineTo(x, cursor[1])
            cursor[0] = x
            continue
        if cmd in "Vv":
            y = nxt()
            if cmd == "v":
                y += cursor[1]
            path.lineTo(cursor[0], y)
            cursor[1] = y
            continue
        if cmd in "Cc":
            x1, y1, x2, y2, x, y = nxt(), nxt(), nxt(), nxt(), nxt(), nxt()
            if cmd == "c":
                x1 += cursor[0]
                y1 += cursor[1]
                x2 += cursor[0]
                y2 += cursor[1]
                x += cursor[0]
                y += cursor[1]
            path.cubicTo(x1, y1, x2, y2, x, y)
            cursor[0], cursor[1] = x, y
            continue
        if cmd in "Aa":
            rx, ry, rot, large, sweep, x, y = nxt(), nxt(), nxt(), nxt(), nxt(), nxt(), nxt()
            if cmd == "a":
                x += cursor[0]
                y += cursor[1]
            _add_arc(path, rx, ry, rot, large, sweep, cursor[0], cursor[1], x, y)
            cursor[0], cursor[1] = x, y
            continue
        index += 1  # 不认识的命令：跳一个 token
    return path


def _add_arc(path, rx, ry, rot, large, sweep, x1, y1, x2, y2):
    """`A` 那段椭圆弧 → 按圆心角每 45° 一段折线。

    （`QPainterPath.arcTo` 要外接矩形和起止角，`A` 给的是 rx/ry/旋转/两个标志位，先转成圆心参数化更直接。）
    退化情况（`rx` 或 `ry` 是 0、两端重合）当直线。
    """
    import math

    if rx <= 0 or ry <= 0 or (x1 == x2 and y1 == y2):
        path.lineTo(x2, y2)
        return
    angle = math.radians(rot)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    ex = math.cos(angle) * dx + math.sin(angle) * dy
    ey = -math.sin(angle) * dx + math.cos(angle) * dy
    lam = (ex * ex) / (rx * rx) + (ey * ey) / (ry * ry)
    if lam > 1:
        rx *= math.sqrt(lam)
        ry *= math.sqrt(lam)
    sign = -1.0 if bool(large) == bool(sweep) else 1.0
    sq = max(0.0, (rx * rx * ry * ry - rx * rx * ey * ey - ry * ry * ex * ex)
             / (rx * rx * ey * ey + ry * ry * ex * ex))
    coef = sign * math.sqrt(sq) if sq > 0 else 0.0
    cx = coef * ((rx * ey) / ry)
    cy = coef * (-((ry * ex) / rx))
    cx += (x1 + x2) / 2.0
    cy += (y1 + y2) / 2.0
    # 起止角用**绝对坐标**相对圆心（第一版用了中心坐标系的半弦 ex/ey，跟绝对坐标的 cx/cy 混了 →
    # ev-respawned 那个 270° 的大弧缩成 0.7×0.7 一小块）
    theta1 = math.atan2((y1 - cy) / ry, (x1 - cx) / rx) + angle
    theta2 = math.atan2((y2 - cy) / ry, (x2 - cx) / rx) + angle
    dtheta = theta2 - theta1
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    if sweep and dtheta < 0:
        dtheta += 2 * math.pi
    steps = max(1, int(abs(dtheta) / (math.pi / 4)))
    for step in range(steps + 1):
        theta = theta1 + dtheta * (step / steps)
        px = cx + rx * math.cos(theta)
        py = cy + ry * math.sin(theta)
        if step == 0:
            path.moveTo(px, py)
        else:
            path.lineTo(px, py)


__all__ = ["SEASON_NAME", "SEASON_DESC", "SEASON_DESC_ACTIVE", "SEASON_LIVE", "SEASON_LIVE_SR", "SEASON_COUNT",
           "SEASON_COUNT_NEW", "SEASON_PENDING", "SEASON_DEMO", "SEASON_START", "SEASON_STOP", "SEASON_GO_REVIEW",
           "SEASON_TICK_MS",
           "SEASON_POLL_MS", "mmss", "import_mode", "import_texts", "import_should_reload",
           "CORE_STEPS", "PENDING_CORE", "PENDING_AREAS", "RES_TITLE", "RES_BODY", "ASPECT_TITLE", "ASPECT_BODY",
           "ONBOARD_TITLE",
           "ONBOARD_DESC", "ONBOARD_DISMISS", "PACK_PROMPT", "size_label", "aspect_label", "notices_part",
           "pending_areas", "pending_core", "onboarding_steps", "pack_prompt",
           "PHONE_TITLE", "PHONE_DESC", "PHONE_ADAPTER", "PHONE_CLOSE", "PHONE_RETRY", "phone_texts",
           "NC_EMPTY", "NC_CURRENT", "log_versions", "log_empty",
           "APEX_TITLE", "APEX_DESC", "APEX_CANCEL", "APEX_ALLOW", "APEX_BACKUP_KEEP", "apex_diff_lines",
           "RADAR_FRAGMENT_URL", "radar_replace",
           "EV_ICON_VIEWBOX", "EV_ICON_STROKE", "EV_ICON_FALLBACK", "EV_ICON_PATHS", "EV_ICON_CSS",
           "ev_icon_svg", "ev_icon_color", "ev_icon_dash", "svg_pieces", "ev_icon_pieces",
           "svg_path"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from qt_feedback import _Themed


class _T2(_Themed, QFrame):
    """带 `colors()` 的 QFrame。"""


# ---------- 一、录像页那 9 个图标（_rec_icons 18 行）----------
class EventIcon(QWidget):
    """24×24 的线条图标（2026-11-21 用户要的：别只用颜色分，自己画一套）。

    颜色跟着事件（`EV_ICON_CSS`）；`ev-assist-knock` 那个圈是**虚线**准星。认不出的
    画兜底那个圆（模板 `or '<circle cx="12" cy="12" r="5"/>'`）。

    ⚠ 第 435 轮复查：`_rec_icons.html:17` 1 处 aria-hidden="true"——ev_icon 宏那个 svg
    本体（`focusable="false"` + aria-hidden，每个事件图标都带）。壳里那批就是本类
    painter 画的 QWidget（paintEvent 手画线条，没有 accessibleName）——旁边就是
    kind_name 那个中文 QLabel（「击倒」「成盒」那些），图标天然不念（aria-hidden 等价）。
    kind_name 那个中文 QLabel（「击倒」「成盒」那些），图标天然不念（aria-hidden 等价）。

    ⚠ 第 480 轮复查（P2 aria-label 面）：`_rec_icons.html` 0 条 aria-label（纯 svg 图标宏，
    aria-hidden 已收）——壳侧 EventIcon painter 画的 QWidget + 旁边 kind_name QLabel 顶着，
    读屏念事件名（图标天然不念，aria-label 等价）。
    """

    def __init__(self, parent=None, css="ev-knock", size=14):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoEventIcon")
        self._css = css or ""
        self._size = int(size or 14)
        self._pieces = ev_icon_pieces(self._css)
        self._paths = {}
        for one in self._pieces:
            if one["kind"] == "path":
                self._paths[one["d"]] = svg_path(one["d"])
        self.setMinimumSize(self._size, self._size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        from PySide6.QtCore import QSize

        return QSize(self._size, self._size)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        side = min(self.width(), self.height())
        scale = side / float(EV_ICON_VIEWBOX)
        painter.scale(scale, scale)
        color = QColor(ev_icon_color(self._css))
        for one in self._pieces:
            if one["kind"] == "circle":
                pen = QPen(color, EV_ICON_STROKE, Qt.PenStyle.SolidLine,
                           Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                if one["dash"]:
                    parts = re.split(r"[ ,]+", one["dash"])
                    if len(parts) == 2:
                        pen.setStyle(Qt.PenStyle.DashLine)
                        pen.setDashPattern([float(parts[0]), float(parts[1])])
                painter.setPen(pen)
                rect = (one["cx"] - one["r"], one["cy"] - one["r"], one["r"] * 2, one["r"] * 2)
                painter.drawEllipse(*rect)
                if one["fill"] == "currentColor":
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(color))
                    painter.drawEllipse(*rect)
            else:
                painter.setPen(QPen(color, EV_ICON_STROKE, Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                path = self._paths.get(one["d"])
                if path is not None:
                    painter.drawPath(path)
        painter.end()

    def css_name(self):
        return self._css

    def icon_size(self):
        return self._size

    def set_css(self, css):
        self._css = css or ""
        self._pieces = ev_icon_pieces(self._css)
        self._paths = {}
        for one in self._pieces:
            if one["kind"] == "path":
                self._paths[one["d"]] = svg_path(one["d"])
        self.update()
        return self._css

    def apply_theme(self):
        return self


# ---------- 二、录入历史赛季数据（_season_import 78 行）----------
class SeasonImport(_T2):
    """`import_box` 那个宏：没开是说明 + 「开始录入」；开着是倒计时（还剩多久、
    已录入多少局、去待核对）。

    `import_script` 那两个定时器变成 Qt 的：1 秒走一下倒计时、3 秒问一句
    （`dirty`）不喊刷新，在待核对那一行说一句。

    ⚠ 第 417 轮复查：`_season_import.html:12-13` 2 处 aria-hidden="true"——season-dot
    圆点（:12 倒计时前面那个会跳的小圆点）+ season-clock 倒计时数字（:13 那个
    `{{ mode.remaining }}` 的 num span）。壳里那批是手搓圆点 QLabel/装饰字形 + 倒计时
    QLabel 文字——读屏只念 accessibleName（那格报「录入中」），装饰件天然不念
    （aria-hidden 等价，这条是复查）。
    """

    asked_stop = Signal(str)
    asked_start = Signal(str)
    asked_review = Signal()

    def __init__(self, parent=None, mode=None, next_page="", on_settings=False):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoSeasonImport")
        self._next = next_page or ""
        self._dirty = False
        box = QHBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(10)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(3)
        self.name = QLabel(SEASON_NAME)
        self.name.setObjectName("evoSeasonName")
        text.addWidget(self.name)
        live = QHBoxLayout()
        live.setContentsMargins(0, 0, 0, 0)
        live.setSpacing(5)
        self.dot = QWidget()
        self.dot.setObjectName("evoSeasonDot")
        self.dot.setFixedSize(7, 7)
        live.addWidget(self.dot, 0)
        self.live = QLabel("")
        self.live.setObjectName("evoSeasonLive")
        live.addWidget(self.live, 1)
        self.live_sr = QLabel("")
        self.live_sr.setObjectName("evoSeasonLiveSr")
        live.addWidget(self.live_sr, 0)
        text.addLayout(live)
        self.count = QLabel("")
        self.count.setObjectName("evoSeasonCount")
        self.count.setWordWrap(True)
        text.addWidget(self.count)
        self.desc = QLabel("")
        self.desc.setObjectName("evoSeasonDesc")
        self.desc.setWordWrap(True)
        # ⚠ 第 84 轮：`setWordWrap` 的标签在 QBoxLayout 里最小宽可以缩到一个字，
        # 右边那列（`side`）却把整条宽全拿走 —— 量到的是说明 96 像素、按钮盒 726，
        # 一行挤三四个字。给个下限，右边那两盒再钉住最多 200（`Maximum` 单独钉没用）
        self.desc.setMinimumWidth(320)
        # ⚠ `Expanding`：`setWordWrap` 的标签默认 `Preferred`，那个嵌套 VBox 报出来的
        # **最大宽**就跟着卡在 320 —— 外面那条 HBox 一分宽，多出来的 412 像素全给了右边
        # 那列，这一列被**居中**摆（探针：控件在 x=110、右边那盒在 x=540，中间空一大条）
        self.desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        text.addWidget(self.desc)
        self.demo = QLabel(SEASON_DEMO)
        self.demo.setObjectName("evoSeasonDesc")
        self.demo.setMinimumWidth(320)
        self.demo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        text.addWidget(self.demo)
        box.addLayout(text, 1)
        # ⚠ 第 84 轮：这一列比标签本身宽得多，竖排布局把每一项**居中**摆 ——
        # 名字、说明、演示全从 100 像素那儿开始，右边空一大条（截图上录入赛季那一块
        # 比上面每一行都往里缩了一截）。全部左对齐
        for label in (self.name, self.live, self.live_sr, self.count, self.desc, self.demo):
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(6)
        # ⚠ 第 84 轮：右边那列两个 `QDialogButtonBox` 得钉住 `Maximum`。
        # 它们在 HBox 里跟说明那一列抢宽，`Preferred` 的策略加上按钮盒自己那套横排布局，
        # 一算就把整条宽都拿走了 —— 量到的是说明那一列 96 像素、按钮盒 726 像素，
        # 「点"开始录入"以后的 10 分钟里……」每行挤三四个字。`Maximum` = 只按 sizeHint 那么宽
        self.review = QDialogButtonBox(self)
        self.review.setObjectName("evoSeasonReview")
        self.review.addButton(SEASON_GO_REVIEW, QDialogButtonBox.ButtonRole.ActionRole)
        self.review.rejected.connect(lambda: self.asked_review.emit())
        side.addWidget(self.review, 0)
        self.button = QDialogButtonBox(self)
        self.button.setObjectName("evoSeasonButton")
        self.go = self.button.addButton(SEASON_START, QDialogButtonBox.ButtonRole.AcceptRole)
        self.button.accepted.connect(self._on_click)
        side.addWidget(self.button, 0)
        for _box in (self.review, self.button):
            _box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            _box.setMaximumWidth(200)
        box.addLayout(side, 0)
        self._mode = import_mode(mode)
        self._texts = import_texts(mode, next_page, on_settings)
        self._tick = QTimer(self)
        self._tick.setInterval(SEASON_TICK_MS)
        self._tick.timeout.connect(self._on_tick)
        self.set_mode(mode, next_page, on_settings)

    def active(self):
        return self._mode["active"]

    def remaining(self):
        return self._mode["remaining"]

    def live_text(self):
        return self.live.text()

    def count_text(self):
        return self.count.text()

    def desc_text(self):
        return self.desc.text()

    def button_text(self):
        return self.go.text()

    def go_review_shown(self):
        return not self.review.isHidden()

    def dirty(self):
        return self._dirty

    def set_dirty(self, on=True):
        """玩家正在改某一项（模板那个 `document.addEventListener("input")`）。"""
        self._dirty = bool(on)
        return self._dirty

    def set_mode(self, mode=None, next_page=None, on_settings=None):
        if mode is not None:
            self._mode = import_mode(mode)
        if next_page is not None:
            self._next = next_page
        if on_settings is not None:
            self._texts = import_texts(self._mode, self._next, on_settings)
        else:
            self._texts = import_texts(self._mode, self._next, self._texts["go_review"])
        got = import_mode(self._mode)
        texts = import_texts(got, self._next, self._texts["go_review"])
        self.live.setText(texts["live"] if got["active"] else "")
        self.live_sr.setText(texts["live_sr"] if got["active"] else "")
        self.dot.setVisible(got["active"])
        self.live.setVisible(got["active"])
        self.live_sr.setVisible(got["active"])
        self.count.setText(texts["count"] if got["active"] and got["pending"] else "")
        self.count.setVisible(bool(got["active"] and got["pending"]))
        self.desc.setText(texts["desc"])
        self.demo.setVisible(got["demo"] and not got["active"])
        self.review.setVisible(texts["go_review"])
        self.go.setText(texts["action"])
        self.go.setEnabled(not texts["start_disabled"])
        if got["active"]:
            self._tick.start()
        else:
            self._tick.stop()
        return got["active"]

    def _on_click(self):
        if self._mode["active"]:
            self.asked_stop.emit(self._next)
        else:
            self.asked_start.emit(self._next)
        return self._next

    def _on_tick(self):
        """每秒走一下：到 0 停下（模板那边没在改就 reload）。"""
        self._mode["remaining"] = max(0, int(self._mode["remaining"]) - 1)
        self.live.setText(SEASON_LIVE.format(clock=mmss(self._mode["remaining"])))
        if int(self._mode["remaining"]) <= 0:
            self._tick.stop()
        return self._mode["remaining"]

    def poll(self, status):
        """3 秒那一次的等价物：`import_should_reload` 那三条规矩。"""
        got, line = import_should_reload(status, self._mode["pending"], self._mode["latest_pending"],
                                         self._dirty)
        if line:
            self.count.setText(line)
            self.count.setVisible(True)
        return got

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.live.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.live_sr.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.count.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.demo.setStyleSheet(f"color: #d8b060; font-size: 11px;")
        return self


# ---------- 三、识别校准那三条提醒（_calibration_notices 63 行）----------
class CalNotices(_T2):
    """`base.html` 那个三分支 + 引导那 5 步 + `cal-pack-prompt` + 两个 `<template>`。

    ⚠ 第 473 轮复查（P2 aria-label 面）：`_calibration_notices.html` 2 条 aria-label
    壳侧对账——待重新校准区域（:5 cal-res-pending → 本栏两个列表顶着）· 待适配页面
    （:15 同格顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    asked_dismiss = Signal()
    asked_center = Signal()

    def __init__(self, parent=None, status=None, onboarding=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCalNotices")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self._stack_parts = {}
        # 分支一：非官方比例
        aspect = QFrame(self)
        aspect.setObjectName("evoCalAspect")
        one = QVBoxLayout(aspect)
        one.setContentsMargins(12, 10, 12, 10)
        one.setSpacing(4)
        self.aspect_title = QLabel(ASPECT_TITLE)
        self.aspect_title.setObjectName("evoCalTitle")
        one.addWidget(self.aspect_title)
        self.aspect_list = QLabel("")
        self.aspect_list.setObjectName("evoCalList")
        self.aspect_list.setWordWrap(True)
        one.addWidget(self.aspect_list)
        self.aspect_box = aspect
        self._stack_parts["unadapted"] = aspect
        # 分支二：引导那 5 步
        guide = QFrame(self)
        guide.setObjectName("evoCalGuide")
        two = QVBoxLayout(guide)
        two.setContentsMargins(12, 10, 12, 10)
        two.setSpacing(4)
        self.guide_title = QLabel(ONBOARD_TITLE)
        self.guide_title.setObjectName("evoCalTitle")
        two.addWidget(self.guide_title)
        self.guide_desc = QLabel(ONBOARD_DESC)
        self.guide_desc.setObjectName("evoCalDesc")
        self.guide_desc.setWordWrap(True)
        two.addWidget(self.guide_desc)
        self.steps = []
        self.steps_box = QVBoxLayout()
        self.steps_box.setContentsMargins(0, 0, 0, 0)
        self.steps_box.setSpacing(2)
        two.addLayout(self.steps_box)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.dismiss = QDialogButtonBox(guide)
        self.dismiss.setObjectName("evoCalDismiss")
        self.dismiss.addButton(ONBOARD_DISMISS, QDialogButtonBox.ButtonRole.AcceptRole)
        self.dismiss.accepted.connect(lambda: self.asked_dismiss.emit())
        actions.addWidget(self.dismiss, 0)
        self.center = QDialogButtonBox(guide)
        self.center.setObjectName("evoCalCenter")
        self.center.addButton("识别校准中心", QDialogButtonBox.ButtonRole.ActionRole)
        self.center.rejected.connect(lambda: self.asked_center.emit())
        actions.addWidget(self.center, 0)
        actions.addStretch(1)
        two.addLayout(actions)
        self.guide_box = guide
        self._stack_parts["onboarding"] = guide
        # 分支三：分辨率变了
        res = QFrame(self)
        res.setObjectName("evoCalRes")
        three = QVBoxLayout(res)
        three.setContentsMargins(12, 10, 12, 10)
        three.setSpacing(4)
        self.res_title = QLabel(RES_TITLE.format("—"))
        self.res_title.setObjectName("evoCalTitle")
        three.addWidget(self.res_title)
        self.res_size = QLabel("")
        self.res_size.setObjectName("evoCalSize")
        three.addWidget(self.res_size)
        self.res_body = QLabel(RES_BODY)
        self.res_body.setObjectName("evoCalDesc")
        self.res_body.setWordWrap(True)
        three.addWidget(self.res_body)
        self.res_list = QLabel("")
        self.res_list.setObjectName("evoCalList")
        self.res_list.setWordWrap(True)
        three.addWidget(self.res_list)
        self.res_box = res
        self._stack_parts["resolution"] = res
        # 开箱那条提示（跟上面三个分支叠着显）
        self.pack = QLabel(PACK_PROMPT)
        self.pack.setObjectName("evoCalPack")
        self.pack.setWordWrap(True)
        box.addWidget(self.pack)
        box.addWidget(aspect)
        box.addWidget(guide)
        box.addWidget(res)
        self.set_status(status, onboarding)

    def part(self):
        return notices_part(self._status, self._onboarding)[0]

    def title_text(self):
        got = self.part()
        if got == "unadapted":
            return self.aspect_title.text()
        if got == "onboarding":
            return self.guide_title.text()
        if got == "resolution":
            return self.res_title.text()
        return ""

    def set_status(self, status=None, onboarding=None):
        self._status = dict(status or {})
        self._onboarding = dict(onboarding if onboarding is not None else {})
        part, extra = notices_part(self._status, self._onboarding)
        for name, widget in self._stack_parts.items():
            widget.setVisible(name == part)
        self.aspect_title.setText(aspect_text(extra))
        self.aspect_list.setText("、".join(pending_core(self._status)))
        self.res_size.setText(size_label(self._status.get("current_screen_size")))
        self.res_list.setText("、".join(pending_areas(self._status)))
        for row in self.steps:
            row.setParent(None)
        self.steps = []
        for step in onboarding_steps(self._onboarding):
            row = StepRow(self, step)
            self.steps_box.addWidget(row)
            self.steps.append(row)
        self.pack.setVisible(pack_prompt(self._onboarding))
        return part

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.aspect_title, self.guide_title, self.res_title):
            widget.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        for widget in (self.guide_desc, self.res_body):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for widget in (self.aspect_list, self.res_list):
            widget.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.res_size.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.pack.setStyleSheet("color: #d8b060; font-size: 11px;")
        for row in self.steps:
            row.apply_theme()
        return self


class StepRow(_T2):
    """引导那一步：`① 大厅界面` + 那句 `待校准（…）`；`ready` 了换个颜色。"""

    def __init__(self, parent=None, step=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCalStep")
        self._step = dict(step or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 2)
        box.setSpacing(6)
        self.label = QLabel(self._step.get("label") or "")
        self.label.setObjectName("evoCalStepLabel")
        box.addWidget(self.label, 0)
        self.state = QLabel(self._step.get("pending_text") or "")
        self.state.setObjectName("evoCalStepState")
        box.addWidget(self.state, 1)

    def key(self):
        return self._step.get("key") or ""

    def ready(self):
        return bool(self._step.get("ready"))

    def state_text(self):
        return self.state.text()

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        self.state.setStyleSheet(f"color: {'#6cb8a0' if self.ready() else colors['muted']}; font-size: 11px;")
        return self


# ---------- 四、传到手机（_phone_transfer 20 行）----------
#: `_phone_transfer.html:11` 那个 `alt`（第 117 轮）
PHONE_QR_ARIA = "战绩传输二维码"


class PhoneTransferDialog(_Themed, QDialog):
    """`phone-transfer-dialog`：安卓版可扫的一次性二维码 + 网卡下拉 + 状态 + 关闭/重新生成。"""
    DIALOG_WIDTH = 420  # 网页 `.dialog` 那一档的宽

    asked_generate = Signal()
    asked_retry = Signal()

    def __init__(self, parent=None, adapters=None, url=""):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoPhoneDialog")
        self._url = url or ""
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.title = QLabel(PHONE_TITLE)
        self.title.setObjectName("evoPhoneTitle")
        box.addWidget(self.title)
        self.desc = QLabel(PHONE_DESC)
        self.desc.setObjectName("evoPhoneDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        adapter = QHBoxLayout()
        adapter.setContentsMargins(0, 0, 0, 0)
        adapter.setSpacing(6)
        self.adapter_label = QLabel(PHONE_ADAPTER)
        self.adapter_label.setObjectName("evoPhoneDesc")
        adapter.addWidget(self.adapter_label, 0)
        self.adapter = QComboBox()
        self.adapter.setObjectName("evoPhoneAdapter")
        adapter.addWidget(self.adapter, 1)
        box.addLayout(adapter)
        self.qr = QLabel("")
        self.qr.setObjectName("evoPhoneQr")
        #: `_phone_transfer.html:11` 那个 `<img width="220" height="220" alt="战绩传输二维码">`
        #: —— 壳里那一格是个 QLabel，`alt` 就是它的读屏名
        self.qr.setAccessibleName(PHONE_QR_ARIA)
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setFixedSize(220, 220)
        box.addWidget(self.qr, 0)
        self.status = QLabel("")
        self.status.setObjectName("evoPhoneStatus")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.buttons = QDialogButtonBox()
        self.buttons.addButton(PHONE_CLOSE, QDialogButtonBox.ButtonRole.ResetRole)
        self.retry = self.buttons.addButton(PHONE_RETRY, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(lambda: self.asked_retry.emit())
        self.buttons.rejected.connect(self.close)
        box.addWidget(self.buttons)
        self.adapter.currentIndexChanged.connect(lambda _=None: self.asked_generate.emit())
        for name in adapters or []:
            self.adapter.addItem(str(name))
        self.set_ready(False, "")

    def adapter_count(self):
        return self.adapter.count()

    def current_adapter(self):
        return self.adapter.currentText()

    def status_text(self):
        return self.status.text()

    def qr_ready(self):
        return not self.qr.isHidden()

    def set_ready(self, ready, status=""):
        self.qr.setVisible(bool(ready))
        self.adapter_label.setVisible(bool(ready) and self.adapter_count() > 1)
        self.retry.setVisible(bool(ready))
        self.status.setText(str(status or ""))
        self.status.setVisible(bool(status))
        return bool(ready)

    def set_qr(self, pixmap, status=""):
        if pixmap is not None:
            self.qr.setPixmap(pixmap)
        self.set_ready(True, status)
        return True

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.adapter_label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.status.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        return self


# ---------- 五、公告卡片的更新日志（_notice_log 19 行）----------
class VersionBlock(_T2):
    """一个版本一段：版本号 + 日期 + 「当前版本」标 + 下面那几组条目。"""

    def __init__(self, parent=None, one=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoNcVersion")
        self._one = dict(one or {})
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 6, 0, 6)
        box.setSpacing(3)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.version = QLabel(self._one.get("version") or "")
        self.version.setObjectName("evoNcVersionNum")
        head.addWidget(self.version, 0)
        self.date = QLabel(self._one.get("date") or "")
        self.date.setObjectName("evoNcVersionDate")
        head.addWidget(self.date, 0)
        self.current = QLabel(NC_CURRENT)
        self.current.setObjectName("evoNcCurrent")
        head.addWidget(self.current, 0)
        self.current.setVisible(bool(self._one.get("current")))
        head.addStretch(1)
        box.addLayout(head)
        self.groups = []
        for group in self._one.get("groups", ()):
            row = QLabel(f"{group.get('name') or ''}：" + "、".join(str(item) for item in group.get("items") or []))
            row.setObjectName("evoNcGroup")
            row.setWordWrap(True)
            box.addWidget(row)
            self.groups.append(row)

    def version_text(self):
        return self.version.text()

    def is_current(self):
        """`isHidden()` 不是 `isVisible()`——`set_log` 重建的 block 还没走过一遍完整的显示流程
        （未 show 的父级下 `isVisible()` 一律 False，第 1 条 Qt 坑）。"""
        return not self.current.isHidden()

    def group_count(self):
        return len(self.groups)


class NoticeLog(_Themed, QScrollArea):
    """公告卡片「更新日志」那一栏：`CHANGELOG.md` 所有版本，新的在上面。

    （多继承 `_Themed` 是为了 `colors()`——`QScrollArea` 自己没那个方法，第 34 轮 `qt_cloud` 那条坑的翻版。）
    """

    def __init__(self, parent=None, log=None, version=""):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoNoticeLog")
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        self._box = QVBoxLayout(host)
        self._box.setContentsMargins(10, 10, 10, 10)
        self._box.setSpacing(4)
        self.empty = QLabel(NC_EMPTY)
        self.empty.setObjectName("evoNcEmpty")
        self._box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.blocks = []
        self.set_log(log, version)

    def count(self):
        return len(self.blocks)

    def set_log(self, log=None, version=None):
        for one in self.blocks:
            one.setParent(None)
        self.blocks = []
        got = log_versions(log, version if version is not None else getattr(self, "_version", ""))
        self._version = version if version is not None else getattr(self, "_version", "")
        for one in got:
            block = VersionBlock(self, one)
            self._box.addWidget(block)
            self.blocks.append(block)
        self.empty.setVisible(log_empty(log))
        return len(self.blocks)

    def apply_theme(self):
        colors = self.colors()
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for block in self.blocks:
            block.apply_theme()
        return self


# ---------- 六、应用到 Apex 的确认弹窗（_apex_config_dialog 12 行）----------
class ApexConfigDialog(_Themed, QDialog):
    """`apex-config-dialog`：列出要改的几项，点「确认应用」才写（原则 1 例外二）。

    Steam 启动项只读，不用它。
    """
    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽

    allowed = Signal(bool)

    def __init__(self, parent=None, diff=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoApexDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.title = QLabel(APEX_TITLE)
        self.title.setObjectName("evoApexTitle")
        box.addWidget(self.title)
        self.desc = QLabel(APEX_DESC)
        self.desc.setObjectName("evoApexDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        self.lines = []
        self._diff_box = QVBoxLayout()
        self._diff_box.setContentsMargins(0, 0, 0, 0)
        self._diff_box.setSpacing(2)
        box.addLayout(self._diff_box)
        self.buttons = QDialogButtonBox()
        self.cancel = self.buttons.addButton(APEX_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.go = self.buttons.addButton(APEX_ALLOW, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(lambda: self.allowed.emit(True))
        self.buttons.rejected.connect(lambda: self.allowed.emit(False))
        #: ⚠ 第 148 轮（PR #297 评审）：按钮盒是手动 addWidget 的，accept/reject 谁都没连——
        #: 框自己关不上、`exec()` 的回值也悬着。连上对话框的 accept/reject，
        #: 调用方拿 `exec() == Accepted` 判定（`qt_apex_settings.apply_to_game` 那条链）
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        box.addWidget(self.buttons)
        self.set_diff(diff)

    def count(self):
        return len(self.lines)

    def texts(self):
        return [one.text() for one in self.lines]

    def set_diff(self, diff=None):
        for one in self.lines:
            one.setParent(None)
        self.lines = []
        for line in apex_diff_lines(diff):
            row = QLabel(line)
            row.setObjectName("evoApexDiff")
            row.setWordWrap(True)
            self._diff_box.addWidget(row)
            self.lines.append(row)
        return len(self.lines)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for one in self.lines:
            one.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        return self


# ---------- 七、六维图那张卡片（radar_fragment 2 行）----------
class RadarFragment(_T2):
    """`GET /radar` 那一段：后台下载好全体玩家的数据以后，用它换掉旧那张卡。

    ⚠ 第 400 轮复查：`_radar.html:23-57` 3 处 aria-hidden="true"——radar-ghost 幽灵卡
    （:23 加载中那张底卡，inert）+ locked-icon 锁图标（:27 没登录/没数据那颗）+
    radar-label 标签（:57 六维图周围那些小字）。壳里那批全是 QLabel 文字/手绘标签/
    装饰 QFrame——读屏只念 accessibleName（六维图报「六维图」），装饰件天然不念
    （aria-hidden 等价，这条是复查）。
    """

    def __init__(self, parent=None, size=220, range_label=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRadarFragment")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.label = QLabel(range_label or "")
        self.label.setObjectName("evoRadarLabel")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.label, 0)
        self.canvas = QLabel("")
        self.canvas.setObjectName("evoRadarCanvas")
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas.setFixedSize(int(size or 0), int(size or 0))
        #: ⚠ 第 251 轮：`_radar.html:49` `<svg role="img" aria-label>`——网页读屏
        #: 念雷达图说明。壳里 canvas 是 painter 画的，读屏看不见——补
        #: accessibleName（label 那行 range_label 是另一格）
        self.canvas.setAccessibleName(range_label or "雷达图")
        box.addWidget(self.canvas, 1)
        self._size = int(size or 0)

    def size_value(self):
        return self._size

    def range_text(self):
        return self.label.text()

    def set_card(self, card=None, size=None, range_label=None):
        got = radar_replace(card, size if size is not None else self._size,
                            range_label if range_label is not None else self.label.text())
        if size is not None:
            self._size = int(size)
            self.canvas.setFixedSize(self._size, self._size)
        if range_label is not None:
            self.label.setText(str(range_label))
        return got

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


def season_mode():
    """录入模式现在的样子（`panel_seasons.mode_view()`，网页那边是 `settings.html:309` 那个
    `season_mode()`）。读不出来就当没在录。

    ⚠ **第 109 轮**：壳里以前是 `return panel_seasons.mode_view()` 一句 ——
    `mode_view()` 第一句 `storage.season_rows(_db(), "pending")`，而 `_db()` 是
    `panel_common.app is not None` → `panel_common.db()`，否则
    `g.db = …current_app.config["DB"]`，**两条路都要 Flask**（app context 或者 `g`）。
    壳里 `panel_app` 被 `_make_page` 那条路 import 过、`panel_common.app` 设上了，
    于是走第一支 → `RuntimeError: Working outside of application context` →
    下面那个 `except` 一口吞掉 → **永远是「没在录」**：按了「开始录入」`set_mode()`
    拿到的还是那份兜底 dict，倒计时不亮、键还是「开始录入」（`tools/qt_dead.py` 按出来
    就是这颗）。和第 109 轮 `qt_cloud.live_view()` 走 `panel_cloud.view()` 同一个毛病：
    **`panel_common.app is not None` 只说明 `panel_app` 被 import 过，不说明有 app context。**
    """
    import panel_common
    from flask import has_app_context  # noqa: PLC0415

    # ⚠ 两个条件都要：`app is not None` 只说明 `panel_app` 被 import 过，
    # `has_app_context()` 才说明这一句真能跑。只判前者的话壳里每次都要抛一遍
    # `RuntimeError` 再兜回来（`tools/qt_flask.py` 量的就是这个）
    if panel_common.app is not None and has_app_context():
        import panel_seasons

        return panel_seasons.mode_view()
    try:
        import account_store
        import panel_seasons
        import season_import
        import storage

        path = account_store.active_db(storage.DB_PATH)
        conn = storage.connect(path)
        rows = storage.season_rows(conn, "pending")
        # `_mine` 那两句是 `account_id_fn()` / `account_names()` —— `panel_app.py:323-324` 设的
        # 两个 lambda，读的是 Flask 的 `current_account`。壳里 import 过 `panel_app` 就设上了，
        # 一调就抛（`tools/qt_flask.py` 量的就是这条）。待核对几项只影响「读到 N 项」那一行
        pending = panel_seasons._mine(rows) if has_app_context() else rows
        remaining = season_import.remaining()
        return {"active": remaining > 0, "remaining": remaining, "minutes": season_import.MINUTES,
                "pending": len(pending), "latest_pending": max((r["stat_id"] for r in pending), default=0),
                "demo": account_store.is_demo_db(path)}
    except Exception:  # noqa: BLE001  数据库读不到、演示判定炸了都不该挡整栏
        return {"active": False, "remaining": 0, "minutes": 10, "pending": 0, "latest_pending": 0, "demo": False}


def attach_season(page, mode=None, next_page="settings.page", on_settings=True):
    """设置页「识别」那一栏 `seasons` 那一行**下面**挂录入赛季那一块。

    `settings.html:309`：`{{ import_box(season_mode(), url_for('settings.page'), on_settings=True) }}`
    —— 就在截屏方式那个 form 后面、同一个 `<section>` 里。挂法同 `qt_shots.attach_block`
    （第 28 轮那个 `clean_shots` 行下面）。

    **第 82 轮才挂上**：`SeasonImport` 第 31 轮写完，`attach_notices_small` 里建了它，
    可全仓库没有一处调 `attach_notices_small` —— 设置页那一行只有个按钮，没有这一整块。"""
    section = getattr(page, "pages", {}).get("recog")  # __new__ 出来的 SettingsPage 没有 pages
    if section is None:
        return None
    box = SeasonImport(section, mode=season_mode() if mode is None else mode, next_page=next_page,
                       on_settings=on_settings)
    box.setObjectName("evoSeasonImportBlock")
    section.add_under(box, "seasons")   # 同 attach_block：以前算的 +1 那一格是 seasons 下面第一行
    section._season = box
    # ⚠ 第 109 轮：那三个信号**全仓库没有一个人接**（只有 `tests/test_qt_notices_small.py`
    # 连着）—— 「开始录入」「结束录入」「去看数据页」三颗按下去什么都不发生，
    # 而且不报错（Qt 的空信号不花钱）。`tools/qt_dead.py` 逐颗按出来就是这个：
    # 网页那边是三个 POST（`/seasons/import/start`、`/seasons/import/stop`）+ 一个 redirect
    box.asked_start.connect(lambda _next="": _season_press(page, "start"))
    box.asked_stop.connect(lambda _next="": _season_press(page, "stop"))
    box.asked_review.connect(lambda _next=next_page: _season_press(page, "review", _next))
    return box


def _season_press(page, what, target=""):
    """录入赛季那一块的三颗（网页 `/seasons/import/start`、`/stop`、`_back()` 那个 redirect）。

    ⚠ `_next` 那个参数是 `url_for(...)` 出来的**网页地址**（`/settings.page`、`/seasons`），
    壳里认不得 → 只认最后一段是不是 `settings.page`（`attach_season` 的缺省 `next_page`）。
    """
    import season_import

    if what == "review":
        key = "settings.page" if str(target or "").rstrip("/").endswith("settings.page") else ""
        window = page.window() if hasattr(page, "window") else None
        if key and window is not None and hasattr(window, "show_page"):
            window.show_page(key)
            return key
        return target
    if what == "start":
        season_import.start()
        page.reload_season()
        return "start"
    season_import.stop()
    page.reload_season()
    return "stop"


def attach_notices_small(page, mode=None, next_page="", on_settings=False, status=None, onboarding=None,
                         log=None, version=""):
    """把七个片一次性挂到一个页上（谁挂谁留引用）。"""
    out = {"season": SeasonImport(mode=mode, next_page=next_page, on_settings=on_settings),
           "cal": CalNotices(status=status, onboarding=onboarding),
           "log": NoticeLog(log=log, version=version)}
    if isinstance(page, QWidget):
        page._notices_small = out
    return out


__all__ += ["_T2", "EventIcon", "SeasonImport", "CalNotices", "StepRow", "PhoneTransferDialog", "VersionBlock",
            "NoticeLog", "ApexConfigDialog", "RadarFragment", "attach_notices_small", "attach_season", "season_mode"]
