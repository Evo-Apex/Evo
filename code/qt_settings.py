"""设置页（侧边栏「设置」，最下面那一栏）。

搬的是 `panel/templates/settings.html`（1001 行）+ `style_settings.css`（392 行）+ `settings.js`（482 行）
+ `panel_settings.py` 那 20 个路由。

**这一页的 1001 行里 900 行是字段**：十栏、四十来个开关和单选，每行一个 `<form method="post">` 打到
自己的路由（`/settings/sidebar`、`/settings/autostart`、`/settings/maps`…）。左边一列分类，点了平滑滚
过去、滚动时高亮正在看的那一栏（2026-11-21 用户要的）。

壳里换成**配置驱动的十栏**（模板 14–17 行那个 `categories` + 下面那些 form 合成 `ROWS`）：

```
常规       侧边栏自动收起、开机自启、地图轮换、猎杀线、赛季倒计时
提示音     开关、声音包、音量、每一声试听
识别       分辨率、游戏语言、画面比例、截屏方式、录入赛季
录像       开关 + 画质 + 硬盘上限 + 保存位置（886 行的子模板，第 27 轮搬，这轮给入口）
数据与隐私  打开文件夹、更改数据位置、传到手机、截图留不留、自动识别 Steam 账号、清空数据
匿名统计   开关 + 一句说明
电竞       开播通知、代理
更新       自动更新、更新渠道、CDK、检查更新、公告
关于 Evo   版本、反馈、日志、支持我、鸣谢
```

**数据层全是纯的**：`app_settings.py` 144 行 flask 污染 0（`load` / `get` / `set_value` /
`update_value` / `remove`）；`autostart.status()`、`sounds.enabled()`、`map_rotation.enabled()`、
`predator_line.enabled()`、`platform_account.enabled()`、`telemetry.consent()`、
`mirrorchyan.channel()`、`update_check.known_newer()`、`updater.state()` 全是普通函数。482 行的
`panel_settings.py` 里那 39 处命中全在路由上。

第 26 轮五个坑见 `docs/面板.md` 那一节。还差的：`_settings_recording.html` 886 行那一栏、
CDK 那三个框、`send_logs` 弹窗、鸣谢那排头像（`tools/contributors.py` 下的 `static/avatars/`）。
"""

import json
from pathlib import Path

import app_settings

#: `:440-441` 那一行（自动识别本机 Steam / EA 账号）：`:441` 那句说明整句
#: （三个括号子句、六片说明，模板那个 `<div class="setting-desc">` 就是一句）
PLATFORM_ACCOUNT_DESC = ("默认关闭。开启后只在本机只读查看当前登录的 Steam / EA 客户端账号；"
                         "不存账号编号原文，只存一串对照用的编码（登录了 Evo 账户时会跟着云备份上传）。"
                         "关闭后会清空当前数据库里的平台绑定记录（已录制的录像和历史备份不受影响）")
#: 自动识别那一行的行名（`:440`，斜杠两边有空格）
PLATFORM_ACCOUNT_NAME = "自动识别本机 Steam / EA 账号"

#: ⚠ 第 144 轮（`qt_copy` 抓 `settings.html:468` 那条）：`data-switch-confirm-off` /
#: `data-evo-confirm` 那个确认框（`{% if platform_account_on %}` —— **只在关的时候**弹）。
#: 壳里以前拨了就拨了：关掉直接写占位、平台绑定记录不清、也不问。
#: 正文是模板里那个 `&#10;` 换行；标题 / 确认按钮 / danger 照 `:469` 那三个属性。
PLATFORM_ACCOUNT_CONFIRM = ("确定关闭自动识别本机 Steam / EA 账号吗？\n"
                            "关闭后会清空当前数据库里的平台绑定记录（已录制的录像和历史备份不受影响）。")
PLATFORM_ACCOUNT_CONFIRM_TITLE = "关闭平台账号自动识别"
PLATFORM_ACCOUNT_CONFIRM_OK = "确认关闭"

#: `:797-804` 那个 `<dialog id="mirror-notice" aria-label="国内渠道（Mirror酱）">`
#: （2026-11-04 用户写的原文，`settings.js:66-78`：点「国内渠道」那个单选时弹，
#: 「不再提示」POST 给 `updates.mirror_notice_off`、记 `mirrorchyan.NOTICE_KEY`）
MIRROR_ARIA = "国内渠道（Mirror酱）"
#: `:800`（`#mirror-notice-1`）
MIRROR_TEXT_1 = "国际渠道下载慢、下载失败时可以选择这个功能。使用 Mirror酱 提供的下载加速功能。"
#: `:801`（`#mirror-notice-2`，`aria-describedby` 第二片）
MIRROR_TEXT_2 = ("注：此功能需要前往 Mirror酱 官网购买 CDK，Mirror酱 和开发者（我）会根据金额分成。"
                 "我一直致力于为大家提供免费的使用体验，选择这项服务乃无奈之举。"
                 "因此优先推荐大家使用国际渠道！")
MIRROR_NEVER = "不再提示"
MIRROR_CLOSE = "关闭"
#: `mirrorchyan.NOTICE_KEY`（`mirrorchyan.py:55`）：点过「不再提示」就是 True
MIRROR_NOTICE_KEY = "mirrorchyan_notice_off"

#: `:357` 那一支：`data_move.check()` 回 `existing`（那个文件夹里已经有一份 Evo 的数据）时
#: `data/move.html:356-363` 那一块 —— 三片说明 + 一颗「改用那份数据」
MOVE_EXISTING = ("{0} 里已经有一份 Evo 的数据（{1}）。两份不会合并，也不会覆盖："
                 "可以改用那份数据（现在的数据留在原处），或者换一个文件夹。")
MOVE_EXISTING_UNKNOWN = "数据库读不出来"
MOVE_EXISTING_GAMES = "{0} 局，最近一局 {1}"
MOVE_EXISTING_GAMES_NO_LAST = "{0} 局"
MOVE_USE_EXISTING = "改用那份数据"
#: ⚠ 第 124 轮（lead 转 agent-2 定案的 B 类四条，`--min 4` 严口径）：`settings.html` 搬家那一支
#: 三个 `data-busy` + 确认那一屏那一句，壳里原来一个都没有。
#: `:339` 那个「正在检查…」以前**指望 `qt_update.BUSY["check"]` 一处覆盖两条** —— 宽口径对、
#: 严口径错（严口径按 `SHELLS` 路由走，`settings` 那七个模块里没有 `qt_update`）
#: · `:339` 检查那颗表单（`/data/check_data_move`）
#: · `:359` / `:370` 开始搬那颗（`/data/start_data_move`，两处同一个词）
#: · `:368` 「数据会搬到 X（约 N MB，那个盘还剩 N GB）」
#: `:370` 那颗 `btn-primary`（确认那一屏的「开始搬」）+ 那一句尾巴
MOVE_START = "开始搬"
MOVE_START_TAIL = "搬的时候 Evo 会关掉再自动打开，搬好后删掉旧位置的数据"
MOVE_CANCEL = "取消"
MOVE_CHECK_BUSY = "正在检查…"
MOVE_PREPARE_BUSY = "正在准备…"
MOVE_WILL_GO = "数据会搬到 {0}"
MOVE_SIZE_MB = "约 {0} MB"
MOVE_SIZE_TINY = "不到 1 MB"
MOVE_FREE = "，那个盘还剩 {0} GB"


def _name_clear_button(edit):
    """⚠ 第 505 轮（qt_audit「没名字」项）：`setClearButtonEnabled(True)` 造出来的那颗 ×
    是 Qt 内部的 QToolButton——没 objectName、没 accessibleName、文本空，审计一颗不落
    全标（设置页 text/hotkey 十行就是十颗）。顺手报名字。"""
    for btn in edit.findChildren(QToolButton):
        if not btn.objectName():
            btn.setAccessibleName("清除")


def move_text(target, size_mb=None, free_gb=None):
    """`:368` 那一句（壳里是搬之前那颗 toast）。

    网页那一整句尾巴还有「搬的时候 Evo 会关掉再自动打开，搬好后删掉旧位置的数据」，
    壳里 `_start_move` 的 toast 本来就带同样的话 —— 这里只管括号里那半截。"""
    size = MOVE_SIZE_MB.format(size_mb) if size_mb else MOVE_SIZE_TINY
    if free_gb is not None:
        size += MOVE_FREE.format(free_gb)
    return f"{MOVE_WILL_GO.format(target or '')}（{size}）"
#: `:460` 那个 `confirm()` 的第二行（`` 是网页那个模板里的换行）
CLEAR_CONFIRM_TAIL = "\n清空前会自动备份一份数据库。"

#: `:335` 那句（`move.name` 是用户选的那个文件夹名字、`videos` 为真时多一句「录像不搬，也不删」）


# ---------- 常量（照 settings.html 14–17 行那个 categories + 下面那些 form）----------
# (键, 标题, 说明, 类型)：类型 switch 开关 / choice 单选 / select 下拉 / button 按钮 / text 说明一行
#: 设置页左列那一格分类导航的宽度，照 `style_settings.css:4` 的 `132px`。
#: 壳里以前不设宽，`inner` 跟着最宽那颗按钮走 —— 只有 **58 px**，
#: 「数据与隐私」五个字加上左右 12 px 的内边距要 84 px，整列被压着挤
#: （`qt_audit.py` 抓图上量出来的；那个「文字被裁」的检查抓不到它 ——
#: 那一项只看 QLabel，导航是 QPushButton，文字裁了不报）。
NAV_W = 132
#: ⚠ 第 119 轮：右列 `.settings-side` 的宽（`style_settings.css:4` 那个
#: `grid-template-columns: 132px minmax(0,1fr) minmax(260px,320px)` 第三格，取中间那一档）
SIDE_W = 300

CATEGORIES = (("general", "常规"), ("sounds", "提示音"), ("recog", "识别"), ("video", "录像"),
              ("data", "数据与隐私"), ("stats", "匿名统计"), ("esports", "电竞"), ("update", "更新"),
              ("about", "关于 Evo"))
# ⚠ 第 84 轮：这一行网页**不是开关**，是一个 0–600 的数字框加「秒」
# （`settings.html:40-52`，`sidebar_auto_seconds()`：0 = 关）。壳里以前是个开关、
# 写 `sidebar_auto` 那个键，而侧边栏那边**谁都没读**（全仓库只有这一处提它）——
# 一整栏的开关拨了等于没拨。改成网页那个数字框、写 `sidebar_auto_seconds`
#: ⚠ 第 114 轮补 **「主题」** 那一行（`settings.html:31-40`，常规栏第一行）：
#: ```
#: <select id="theme-select" aria-label="主题">
#:   <option value="system">跟随系统</option>
#:   <option value="dark">黑夜</option>
#:   <option value="light">白天</option>
#: </select>
#: ```
#: 壳里**整行没有** —— 三档只有两档能选到：侧边栏那颗按钮
#: （`qt_app.py:144` `theme_btn` → `:1201` `toggle_theme()`）写的是
#: `"light" if self._theme == "dark" else "dark"`，**永远不会是 `system`**。
#: 于是 `qt_theme.FOLLOW`（`:31`「记在设置里的第三个值」）、`EvoWindow.apply_theme()` 里
#: `follow = theme == qt_theme.FOLLOW` 那一支、`qt_theme.follow_system()` 那 26 行
#: （`colorSchemeChanged` 那个监听 + `_system_theme_changed`）**全仓零消费者** ——
#: 「跟随系统」在壳里根本选不出来（第 114 类：方法搬过来、零消费者）
GENERAL_ROWS = (("theme", "主题", None, "select"),
                ("sidebar_seconds", "侧边栏自动收起",
                 "鼠标离开侧边栏后开始计时，键盘操作时暂停。0 表示关闭。", "seconds"),
                #: ⚠ 第 130 轮补 **「打开面板快捷键」** 那一整行（`settings.html:55-72`）——
                #: 网页那边 `<label class="setting-name" for="open-hotkey">` + 说明 + 环境变量覆盖
                #: 那一句 + 一个 `name="combo"` 的文本框 + 一颗 `name="clear"` 的「关闭」。
                #: 壳里**整行没有**：`panel_settings.hotkey_view()`（`:118`，不碰 flask 的纯函数）
                #: 和 `hotkey_setting()`（`:134`）都在，只有壳这一头缺 → `qt_copy --keys settings.html
                #: --min 6` 缺 4 条（全是 `:59-61` 那两句环境变量说明的碎话）
                #: ⚠ 说明照 `:57` 抄，`{{ hotkey.default }}` 用 `hotkey.DEFAULT_COMBO` 顶
                ("hotkey", "打开面板快捷键",
                 "留空即关闭，保存后重启 Evo 生效。至少包含 Ctrl、Alt 或 Win，例如 Ctrl+Alt+E。",
                 "hotkey"),
                ("autostart", "开机自动启动", "登录后自动打开 Evo，缩到托盘。", "switch"),
                #: ⚠ 第 114 轮：`:83` / `:100` 那两个 `setting-name` 是**「总览页显示当前地图」**和
                #: **「总览页显示猎杀线」**（壳里自己缩成「总览页的地图轮换」/「总览页的猎杀线」——
                #: 第 56 类那一族：搬的时候名字没照抄）
                ("maps", "总览页显示当前地图", "打开了才联网问今天的图。", "switch"),
                ("predator", "总览页显示猎杀线", "打开了才联网，所有账号都显示猎杀段位那条线。", "switch"),
                # ⚠ 第 118 轮：`:116` 那个行名是「总览页**显示**赛季倒计时」（壳里自己编了个
                # 「的」，第 56 类）—— 行名照抄，第 56 类那条规矩
                ("season_cd", "总览页显示赛季倒计时", "纯离线，按赛季结束时间倒数。", "switch"))
#: ⚠ 第 114 轮照 `settings.html:135-219` 那一栏对了一遍，改四处：
#: - `:139` 那个 `setting-name` 是**「对局结束时的提示音」**（壳里自己缩成「提示音」，
#:   和 `:136` 那个 `<h2>提示音</h2>` 撞了名字；第 56 类）
#: - `:155` 那个 `<label for="sound-pack">` 是**「声音」**（壳里写「声音包」）
#: - 前三行那三句说明（`:141` / `:157` / `:170`）**网页一个都没有** —— 那一栏有
#:   `setting-desc` 的只有 `{% for one in sound.list %}` 那三行（`{{ one.when }}`）。
#:   壳里给前三行各编了一句，删掉
#: - **三声那一族整块没有**（`:179-212` 那个 for）：`sounds.SOUNDS` 三行
#:   （对局结束 / 总结页读完了 / 经验值页），每行 `setting-desc` 是 `SOUND_WHEN[key]`
#:   那句「什么时候响」，右边一颗「试听」；声音包选到「自己的文件」时再补
#:   「选择文件…」和（有文件的时候）「恢复默认」，最后下面一句 `sound-note`。
#:   壳里原来只有**一颗全局的**「试听」（`preview` 那一行）—— 三声分不出来试听哪一声
SOUND_ROWS = (("sounds", "对局结束时的提示音", None, "switch"),
              ("pack", "声音", None, "select"),
              ("volume", "音量", None, "volume"),
              ("cue_match_end", "对局结束", None, "cue"),
              ("cue_summary", "总结页读完了", None, "cue"),
              ("cue_xp", "经验值页", None, "cue"),
              ("sound_note", None, None, "note"))


def sound_cues():
    """三声那一行（`settings.html:179` 那个 `{% for one in sound.list %}`）。

    回 `[(键, 名字, 什么时候响, 自己那个文件 or None)]`。`panel_sounds.SOUND_WHEN` 是
    Flask 那一支的（模块级一个 dict），壳里不 import 整个 Blueprint、只借那个 dict ——
    和 `RECOG_ROWS` 照 `settings.html:222` 抄一个路子（配置照模板）。"""
    try:
        import panel_sounds
        import sounds

        when = panel_sounds.SOUND_WHEN
        names = dict(sounds.SOUNDS)
        custom = sounds.custom_files() or {}
    except Exception:  # noqa: BLE001 —— 读不出来就不给那三行
        return []
    return [(key, names.get(key, key), when.get(key, ""), custom.get(key)) for key in names]
#: 识别那一栏。⚠ 第 112 轮照 `settings.html:222-310` 那五行对了一遍，改三处：
#: - 「截图分辨率」→ **「屏幕分辨率」**（`:226` 那个 `setting-name`；壳里那个名字是第 56 类）；
#:   说明是动态那句（`:227`「自动检测结果：…（当前主显示器）」），`_resolution_desc()` 给
#: - 补 **「识别区域校准」**（`:287` 那一行，右边一颗「打开校准中心」→ `ui_calibration.page`）
#:   —— 壳里从来没有这一行，`qt_complete` 六本账看不见「少一行」，抓图才看得出来
#: - 顺序：识别区域校准在**截屏方式前面**（网页那个顺序）
RECOG_ROWS = (("resolution", "屏幕分辨率", None, "select"),
              ("language", "游戏语言", "自动识别或者只按一种认。", "select"),
              ("aspect", "游戏画面比例", "拉伸分辨率时截图还是显示器的比例。", "select"),
              # 第 5 格是按钮的字（`settings.html:289` 那个 `<a class="btn">打开校准中心</a>`）
              ("calibration", "识别区域校准", None, "button", "打开校准中心"),
              ("capture", "截屏方式", "只抓窗口在一些电脑上会让游戏卡。", "select"),
              ("seasons", "录入历史赛季数据", "从排位分往回补。", "button"))


def _data_desc():
    """「战绩数据」那一行下面那句（`settings.html:320`：共 N 局（N 局待确认）· 文件名 · 大小）。
    量不到就空着（不写 0，原则 4）。"""
    try:
        import panel_common
        import storage

        conn = storage.connect()
        # ⚠ 用 `storage` 现成的那两个（可见那一列不叫 `visible`，自己写 SQL 当场
        # `no such column: visible` → 整句说明空着）
        total = int(storage.query_matches(conn, limit=1)[1])
        review = int(storage.count_review(conn))
        path = panel_common.db_path(conn)
        size = panel_common.size_text(path.stat().st_size) if path.exists() else "0 KB"
    except Exception:  # noqa: BLE001
        return ""
    name = panel_common.db_name(conn)
    return f"共 {total} 局" + (f"（{review} 局待确认）" if review else "") + f" · {name} · {size}"


def _version_desc():
    """「当前版本」那一行（`settings.html:613-620`）：名字里带版本号，说明是上次检查的结果。
    没检查过写「还没有检查过」，查过写「上次检查：<时间> · 已经是最新版本 / 有新版本 <版本>」。"""
    import storage

    try:
        version = storage.APP_VERSION
    except Exception:  # noqa: BLE001
        version = ""
    name = f"当前版本 {version}".strip()
    try:
        import app_settings

        last = app_settings.get("update_last_check")   # `panel_settings.py:160` 那个 last_check
        if not isinstance(last, dict):
            last = None
    except Exception:  # noqa: BLE001
        last = None
    if not last:
        return name, "还没有检查过"
    when = str(last.get("checked_at") or "")
    if not last.get("ok"):
        return name, f"上次检查：{when} · 没查到"
    if last.get("newer"):
        latest = last.get("latest") or {}
        return name, f"上次检查：{when} · 有新版本 {latest.get('version') or ''}".strip()
    return name, f"上次检查：{when} · 已经是最新版本"


def _follow_desc():
    """「关注的主播开播时通知我」那一行下面那句（`settings.html:500`）。
    尾巴照模板：一个没关注就写「你还没有关注任何人：在电竞页点主播旁边的星星。」，
    关注了就写「现在关注了 N 位。」。数不出来就不写尾巴（原则 4）。"""
    head = ("打开以后，Evo 每 5 分钟向直播平台问一次，只问你在电竞页关注的主播；"
            "Apex 开着时不问也不提醒，关了游戏再补。")
    try:
        import follows

        count = len(follows.ids())
    except Exception:  # noqa: BLE001
        return head
    tail = ("你还没有关注任何人：在电竞页点主播旁边的星星。" if not count
            else f"现在关注了 {count} 位。")
    return head + tail


def _proxy_desc():
    """代理地址那一行下面那句（`settings.html:527` 那个 `autosave-status`）：
    开了代理、地址又填得不像样子才有一句红字，平时是空的。"""
    try:
        import watch_proxy

        view = watch_proxy.view()
        if view.get("enabled") and not view.get("valid"):
            return "还没填代理地址，Twitch 连不上"
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _resolution_desc():
    """「屏幕分辨率」那一行下面那句（`settings.html:227`）。读不出来就空着（不写 0、不猜）。"""
    try:
        import panel_settings

        view = panel_settings.resolution_view()
    except Exception:  # noqa: BLE001
        return ""
    text = str(view.get("detected_text") or "")
    if not text:
        return "自动检测结果：暂未读到主显示器分辨率"
    out = f"自动检测结果：{text}（当前主显示器）"
    if view.get("mismatch"):
        out += " · 当前手动设置与检测结果不同，对局识别仍以游戏实际画面为准"
    return out
VIDEO_ROWS = ((  "video", "录像", "对局结束时录一段。内测中，默认关。", "switch"),)
#: 数据与隐私那一栏。⚠ 第 112 轮照 `settings.html:317-462` 那八行对了一遍，改四处：
#: - 第一行 **「打开数据文件夹」→「战绩数据」**（`:319` 那个 `setting-name`；壳里那个名字是
#:   第 56 类那一族：按钮的字当成了行名），说明是动态那句（`:320`「共 N 局（N 局待确认）· evo.db · 1.2 MB」，
#:   `_data_desc()` 给），右边**两颗**：「打开文件夹」+「导出全部 CSV」
#: - 传到手机右边那颗照 `:389` 写「显示二维码」（网页是 `<button id="phone-transfer-open">`）
#: - 顺序 `:428` 删除已识别完的截图 → `:440` 自动识别本机 Steam / EA 账号（壳里两行反着）
#: - 最后那行照 `:456-462`：「清空所有战绩」+「清空前会自动备份一份数据库；截图不会删除」+ 按钮「清空数据」
#: 数据与隐私那一栏。⚠ 第 114 轮补 **`captures`「截图」那一行**（`settings.html:391-404`）：
#: 网页那一行是名字「截图」+ `usage_desc(None)`（共 N 张 · X GB）+ `.setting-path` 那个
#: `captures_dir` 路径 + 右边一颗「打开文件夹」（POST `data.open_folder?which=captures`）。
#: 壳里以前**整行没有** —— `qt_shots.attach_block` 那个 `ShotsBlock` 把「共 N 张」那句话
#: 挂到了 `clean_shots` 下面（`:426-437` 那一行），于是网页那三样（名字、路径、打开按钮）全丢。
#: `captures` 那一行说明就是 `usage_desc` 那句，路径写在下头，右边一颗打开截图文件夹。
#: ⚠ `keep_shots` 的名字也照模板 `:410` 抄：网页那个 `setting-name` 是**「保留全部截图」**，
#: 壳里自己写成「截图留不留」（第 56 类那一族：搬的时候名字没照抄）。
#: `:410-412` 那个 `keep_shots` 说明的两种（`shots_locked` = 用源码跑、开关是死的）
KEEP_SHOTS_LOCKED = "用源码运行时总是保留全部：项目里的 captures/ 是测试集"
KEEP_SHOTS_OPEN = ("关着时，识别完就删，只留总结页截图（转成 JPG，每局约 0.5 MB）和待确认的局要用的截图。"
                   "打开后每局的截图都留着（原图），每局约 30–40 MB。改了从下一局开始生效")
DATA_ROWS = (("folder", "战绩数据", None, "button", "打开文件夹", "导出全部 CSV"),
             #: ⚠ 第 114 轮：`:335` / `:337` 那两句说明 + `:341` 那个 label + `:355` 那个
             #: 「不能搬到这里：X」照模板抄 → `MOVE_DESC` / `MOVE_DESC_DEFAULT` /
             #: `MOVE_FOLDER_LABEL` / `MOVE_BAD`
             ("move", "更改数据位置…", None, "button"),
             #: ⚠ 第 114 轮：`:385` 那句说明照模板抄（壳里自己缩成「安卓版扫码，经局域网收战绩。」）
             ("phone", "传到手机", "用安卓版 Evo Tracker（测试版）扫码，接收全部战绩。手机和电脑要连同一个 Wi-Fi",
              "button", "显示二维码"),
             ("captures", "截图", None, "button", "打开文件夹"),
             ("keep_shots", "保留全部截图", KEEP_SHOTS_OPEN, "switch"),
             ("clean_shots", "删除已识别完的截图", None, "button"),
             # ⚠ 第 118 轮：`:441` 那句说明整句照抄（`:440` 那个行名网页是「自动识别本机
             # Steam / EA 账号」，斜杠两边有空格 —— 壳里写成「与」也对不上，一并抄回来）
             ("platform_account", "自动识别本机 Steam / EA 账号", PLATFORM_ACCOUNT_DESC, "switch"),
             # ⚠ 第 112 轮：名字照 `settings.html:428` 的 `setting-name` 抄（「删除已识别完的截图」）——
             # 壳里原来写的是「删掉留下的截图」，自己编的一句（第 56 类那一族：搬的时候名字没照抄）。
             # `docs/面板.md` 和 `_shots.html` 第 1 行的注释用的都是网页那个说法
             ("clear", "清空所有战绩", "清空前会自动备份一份数据库；截图不会删除。", "danger", "清空数据"))
#: ⚠ 第 153 轮：`settings.html` 那两个 form 的 `data-busy`（`:454` 删除截图 / `:486` 清空全部）——
#: 网页那边按下之后 `base.html:939-962` 把按钮换字 + 禁掉；壳里走 `qt_clips.press_busy()`
CLEAN_BUSY = "正在清理…"
CLEAR_BUSY = "正在清空…"
# ⚠ 第 84 轮：名字和说明照 `settings.html:469-489` 那个 section 抄。网页那一栏的
# `setting-name` 是「发送匿名的对局数据，帮助改进 Evo」、说明是「Evo 会将数据用于改进识别和统计
# （对局数据、电脑配置、使用情况，详见隐私政策）」——壳里原来写的是「匿名统计 /
# 每小时发一次同意以后的对局。」（跟 `<h2>` 重名、说明是自己编的一句话），
# 截图上整栏就一行短字，跟网页对不上。键还是 `telemetry`（`read_switch` 按键查）
STATS_ROWS = (("telemetry", "发送匿名的对局数据，帮助改进 Evo",
               "Evo 会将数据用于改进识别和统计（对局数据、电脑配置、使用情况，详见隐私政策）", "switch"),)
# ⚠ 第 84 轮：网页那一栏是**三个** setting（`settings.html:496-540`）——
# 「关注的主播开播时通知我」「直播独立代理」「代理地址」（一个文本框 + 「测试代理」）。
# 壳里只有两个开关加一颗按钮，**代理地址那个文本框整个没有** ——
# 想填 `http://127.0.0.1:7890` 只能去改 app_settings.json。补一行 `text`
#: `text` 那一支的 placeholder / tooltip（照模板抄，没写的就不写）。
def hotkey_env_note(view):
    """快捷键那一行下面 `#open-hotkey-env` 那一句（`settings.html:58-62`，`update-hint`）。

    网页是 Jinja 两分支：环境变量**有值** → 「覆盖，重启后仍优先使用环境变量」；
    **置空** → 「置空覆盖，重启后仍保持关闭」。两种都以「这里的配置仅作持久化保存。」收尾。
    键名 / 变量名 / 值全从 `panel_settings.hotkey_view()` 那一份里取，不硬编码。"""
    import hotkey

    view = view if isinstance(view, dict) else {}
    name = str(view.get("env_name") or hotkey.ENV_NAME)
    value = str(view.get("env_value") or "")
    if value:
        return (f"当前由环境变量 {name}={value} 覆盖，"
                f"重启后仍优先使用环境变量，这里的配置仅作持久化保存。")
    return (f"当前由环境变量 {name} 置空覆盖，"
            f"重启后仍保持关闭，这里的配置仅作持久化保存。")


TEXT_HINTS = {"proxy_url": ("http://127.0.0.1:7890", "填了就直播走这一条，留空用系统里的"),
              "cdk": ("", "只说填没填；填过以后这里只显示填没填")}
#: ⚠ 第 114 轮：CDK 那一格网页是 `<input type="password" … maxlength="128"
#: placeholder="{{ '已填写，要换就粘贴新的' if cdk_set else '粘贴你的 CDK' }}">`（`settings.html:592-594`）。
#: 壳里 placeholder 是空的（`TEXT_HINTS["cdk"]` 那个 `""`），两个状态分不出来。
#: placeholder 跟着填没填变，所以给**函数**不给字串
TEXT_PLACE = {"cdk": lambda data: ("已填写，要换就粘贴新的" if (data or {}).get("update", {}).get("cdk_set")
                                   else "粘贴你的 CDK")}

#: 电竞那一栏（`settings.html:496-542`）。⚠ 第 112 轮：名字和说明照模板抄 ——
#: 壳里三行是自己编的短句（「开播通知」/「用 Evo 自己的播放器时问地址和清晰度。」），
#: 网页那边 `:500` 那个 `setting-name` 是「关注的主播开播时通知我」、说明一句 60 来字；
#: `:515` 那个「直播独立代理」下面**根本没有说明**；`:527` 代理地址那个位置留的是
#: **autosave 状态小字**（「还没填代理地址，Twitch 连不上」）—— `_proxy_desc()` 给
ESPORTS_ROWS = (("follow_notify", "关注的主播开播时通知我", "关注的主播开播时用 Windows 通知提醒。", "switch"),
                ("proxy", "直播独立代理", None, "switch"),
                ("proxy_url", "代理地址", None, "text"),
                ("proxy_test", "测试代理", None, "button"))
#: 更新那一栏（`settings.html:548-645`）。⚠ 第 112 轮：
#: - `:551` 「自动检查新版本」+ **没有说明**（壳里写「自动更新 / 有新版本时自己装上。」）
#: - `:568` 更新渠道那个 fieldset：两个单选，字是「国际渠道（免费）」/「国内渠道（Mirror酱，需要 CDK）」
#: - `:613` **「当前版本 0.8.7」** 那一行（名字里带版本号）+ 说明「还没有检查过 / 上次检查：… ·
#:   已经是最新版本」（`_version_desc()`），「检查更新」是那一行右边的动作（`:636` `upd.actions`）
#: - `:643` 公告和更新日志那一行右边一颗「查看」（壳里按钮的字写着行名）
#: - `:590` Mirror酱 CDK 那一行：壳里叫「CDK」，网页那个 label 是「Mirror酱 CDK」
#: ⚠ 第 114 轮又对了一遍 `:548-647`，改三处：
#: - `channel` 那一行下面**网页不是说明**，是一颗文字链（`:589`
#:   `<a class="text-link" href="{{ mirror_page }}">了解 Mirror酱、获取 CDK ↗</a>`）——
#:   壳里自己编了「国内渠道要花钱，开发者有分成。」
#: - `cdk` 那一行网页的输入框是 `type="password" maxlength="128"`，
#:   placeholder 跟着填没填变（`:593`），下面那句状态四种（`:595-600`），
#:   填过以后右边多一颗「清除 CDK」（`:607`）。壳里三样都没有
#:   → 说明走 `_cdk_desc()`、placeholder 走 `TEXT_PLACE`、第二颗按钮在 `fill()` 里露
#: - `:647` 最后那句 `<p class="setting-desc coming">`「每局结束后的通知、性能模式等功能
#:   还在开发中，做好后会出现在这里。」—— 壳里整句没有
UPDATE_ROWS = (("update_auto", "自动检查新版本", None, "switch"),
               ("channel", "更新渠道", None, "choice"),
               ("cdk", "Mirror酱 CDK", None, "text"),
               ("check", "当前版本", None, "button", "检查更新"),
               # `settings.html:643` 那颗「查看」：公告中心（2026-12-21 第 80 轮补）。
               # `qt_notice.open_notice_center` + `NoticeCenter` 一直写好了，`docs/面板.md:1995`
               # 还写着「第 57 轮：公告中心 `qt_notice` 还没挂」——**没挂的就是这一行**。
               ("notice", "公告和更新日志", None, "button", "查看"),
               ("update_coming", None, None, "note"))
#: 关于那一栏。⚠ 第 112 轮：版本那一行从 `text`（右边一个空输入框）换成 `label` ——
#: 网页那边「关于 Evo」是右边那张卡（`settings.html:649`），头一句「版本 0.8.7 · AGPL-3.0 开源许可」
#: 是说明、没有控件
#: `:653-657`「关于 Evo」那张卡右边那三条原则（`.principles` 里 `pr-1` / `pr-3` / `pr-4`
#: —— 网页那个 `pr-2` 本来就不在，编号是历史遗留）。壳里以前一张卡就五行、三条原则整块没有
PRINCIPLES = (("只看不动", "只读取屏幕画面（另外只读 Apex 视频设置里的分辨率），不接触游戏进程，不模拟任何操作"),
              ("轻量", "后台运行占用低，不影响游戏帧数"),
              ("开源", "所有代码公开，任何人都可以检查"))


def principles_text(_data=None):
    """三条原则拼一段（「只看不动 — …」一行一条）。签名同 `DYNAMIC_DESC`，收一个用不上的参数。"""
    return "\n".join(f"{name} — {desc}" for name, desc in PRINCIPLES)


#: `base.html:339` 那个 `<img alt="派圈助手的小程序码">`（`open_partner()` 传进 `ImageDialog(alt=…)`）
PARTNER_QR_ALT = "派圈助手的小程序码"
#: ⚠ 第 118 轮：关于那张卡（`:650-693`）上那几颗的字照抄。`ABOUT_ROWS` 那张表留着
#: （`KEY_ROW` / `rows_of("about")` / 测试都用它），卡上这几颗是同一个词的另一个出处
ABOUT_CARD_TITLE = "关于 Evo"
ABOUT_SOURCE_LINK = "查看源代码 ↗"
ABOUT_FEEDBACK_BTN = "反馈版"
ABOUT_LOGS_BTN = "发送日志"
ABOUT_LOGS_SAVE_BTN = "导出日志文件"
ABOUT_SUPPORT_BTN = "支持我"
#: `:655-657` 那三个 `<li class="pr-1">` / `pr-3` / `pr-4`（`pr-2` 本来就不在）
#: —— 和 `PRINCIPLES` 一一对应（顺序、条数都要一样）
PR_CLASSES = ("pr-1", "pr-3", "pr-4")
#: `PRINCIPLES` + CSS 类名（卡上一条原则一个）
PRINCIPLES_ROWS = tuple((name, desc, css) for (name, desc), css in zip(PRINCIPLES, PR_CLASSES))
#: `data/move.html:350` 那一栏的标题（搬家框照它）
MOVE_EXISTING_TITLE = "更改数据位置"
#: 三个弹窗共用的宽（`.dialog` 那一档）：`SupportDialog` / `MirrorNoticeDialog` / `MoveExistingDialog`
SUPPORT_W = 460

#: `:681` 那个 `<div class="setting-desc" id="export-logs-desc">`
EXPORT_LOGS_DESC = ("导出日志文件只保存到桌面（EVOLogs-日期.zip），不会上传；"
                    "发送日志会上传到服务器，换一个短码发给开发者。")
#: `:667` 那颗「反馈版」底下那句说明（中间那个 `<a class="text-link">加 QQ 群 ↗</a>`
#: 后面跟着 `{{ feedback_group }}`；壳里 word-wrap 的 QLabel 塞不进链接 → 拼成一句）
FEEDBACK_DESC = "遇到问题、想要的功能发在反馈版，大家都能看到、能顶。想聊天、急事也可以加 QQ 群 {0} ↗"


def about_version_desc(_data=None):
    """`:652`「版本 0.8.7 · AGPL-3.0 开源许可」（版本号在句子里）。

    ⚠ 收一个用不上的参数：`DYNAMIC_DESC` 那张表里三个函数都是 `fn(data)` 一个签名
    （`SettingRow.set_row` 统一传 `self._data`），少写一个就是 TypeError、被那个
    `except Exception` 吃掉 → 那一行的说明静悄悄变空。"""
    import storage

    return f"版本 {storage.APP_VERSION} · AGPL-3.0 开源许可"


#: 说明要现算的那几行（键 → 函数）。`ABOUT_ROWS` 那张表是元组，说明写不进去：
#: 版本号、三条原则、反馈那句都得现算（`:652` / `:654-657` / `:667`）
DYNAMIC_DESC = {"version": about_version_desc,
                "principles": principles_text,
                "feedback": lambda _data: FEEDBACK_DESC.format(_feedback_group())}


def _feedback_group():
    import panel_settings

    return str(panel_settings.FEEDBACK_GROUP)


#: ⚠ 第 114 轮又对了一遍 `:649-687` 那张卡，改五处：
#: - `:652` 那句说明是**「版本 0.8.7 · AGPL-3.0 开源许可」**（版本号在句子里，
#:   壳里写的是行名「版本」+ 说明「AGPL-3.0 开源许可。」）
#: - `:654-657` 那三条原则整块没有 → `PRINCIPLES` / `principles_text()`
#: - `:665-667` 那颗按钮的字是**「反馈版」**（2026-11-30 用户定的：原来「意见反馈 ↗」开 QQ 群，
#:   改成去 Evo 里的「反馈」页；QQ 群退到说明里那个「加 QQ 群 ↗」链接）+
#:   说明是「遇到问题、想要的功能发在反馈版，大家都能看到、能顶。想聊天、急事也可以加 QQ 群…」
#:   —— 壳里写的是「意见反馈 ↗ / QQ 群。」
#: - `:681`「导出日志文件」那颗按钮 + `#export-logs-desc` 那句说明**整颗没有**
#:   （`:672-680` 那个 `.logs-actions` 是两个按钮）→ 新增 `logs_save` 那一行
#: - `:676`「查看源代码 ↗」那颗的字（壳里写「源码 ↗」）
ABOUT_ROWS = (("version", "版本", None, "label"),
              ("principles", None, None, "note"),
              ("feedback", "反馈版", None, "button"),
              ("logs", "发送日志", None, "button"),
              ("logs_save", "导出日志文件", EXPORT_LOGS_DESC, "button"),
              ("support", "支持我", "开发者的微信收款码。", "button"),
              ("source", "查看源代码 ↗", "AGPL-3.0。", "link"))
ROWS = {"general": GENERAL_ROWS, "sounds": SOUND_ROWS, "recog": RECOG_ROWS, "video": VIDEO_ROWS,
        "data": DATA_ROWS, "stats": STATS_ROWS, "esports": ESPORTS_ROWS, "update": UPDATE_ROWS,
        "about": ABOUT_ROWS}
KEY_ROW = {}  # 键 → (栏, 那一行)：从开关反查在哪一栏
for _cat, _rows in ROWS.items():
    for _row in _rows:
        KEY_ROW[_row[0]] = (_cat, _row)
SEASON_CD_KEY = "show_season_countdown"  # panel_settings.SEASON_CD_KEY
SOURCE_URL = "https://github.com/Evo-Apex/Evo"


# ---------- 发送日志 / 导出日志文件那个弹窗（settings.html:839-885）----------
# 网页是**一个** `<dialog id="send-logs">`、里面五个 `data-logs-step`（ask / busy /
# done / fail / saved）换着露；导出日志文件复用同一个弹窗（`:837` 那句注释）。
# 壳里原来只有一颗按钮直接 `send_logs.send("")`（`_press_logs`），四样全丢：
# 备注那个 textarea、会发送 / 不发送那两行、「只想保存到本地」那句说明、
# 发出去以后的短码那一屏（还有「复制」）和没发出去那一屏（「再试一次」「导出日志文件」）。
#: `:843` ask 那一屏顶上的说明
LOGS_ASK = "把 Evo 的运行记录发给开发者，方便查问题。发送后会得到一个短码，把它发到 QQ 群告诉开发者就行。"
#: `:844-846`「会发送」/「不发送」那两行
#: ⚠ 第 118 轮：`:845` 那句尾巴整段没有（壳里只抄到「Apex 的视频设置。」就断了）——
#: 「以及 Evo 里识别、录像、更新相关的设置；开过录像的话，还有录像用的内置 OBS 的运行记录
#: （里面有显卡、声音设备的名字）」四片。整句一个字面量：`:845` 中间没有 `{{ }}`，
#: 而 `qt_copy` 两侧的 `SPLIT` 是同一份（`（）「」“”` 都是分隔符），照着抄就对得上
LOGS_WHAT = (("会发送", "Evo 的运行记录（里面有你和队友的游戏名、识别结果、出错信息）、Evo 版本、系统和显卡、"
                        "屏幕分辨率、Apex 的视频设置，以及 Evo 里识别、录像、更新相关的设置；"
                        "开过录像的话，还有录像用的内置 OBS 的运行记录（里面有显卡、声音设备的名字）。"),
             ("不发送", "截图、录像、你的战绩数据库；路径里的 Windows 用户名会换成 ***。日志保存 30 天后自动删除。"))
#: `:848` 那句
LOGS_LOCAL = "只想保存到本地、不上传的话，关掉这个弹窗点「导出日志文件」。"
#: `:849` 那个 label（`<span class="muted">（可以不写）</span>` 是后半截）
LOGS_NOTE_LABEL = "遇到了什么问题？"
LOGS_NOTE_MUTED = "（可以不写）"
#: `:850` 那个 textarea 的 placeholder
LOGS_NOTE_PLACE = "比如：昨晚 10 点那局排位没记下来"
#: `:857` busy 那一屏
LOGS_BUSY = "正在打包、发送…"
#: `:861` done 那一屏（`{{ feedback_group }}` 是 `panel_settings.FEEDBACK_GROUP`）
LOGS_DONE = "发送成功！把下面的短码发到 QQ 群 {0}，再说说遇到了什么问题："
#: `:865` 短码右边那颗
LOGS_COPY = "复制"
#: `:872` fail 那一屏
LOGS_FAIL_TAIL = "可以先导出日志文件，再把压缩包发到 QQ 群 {0}。"
LOGS_RETRY = "再试一次"
#: `:880` saved 那一屏
LOGS_SAVED = "已导出日志文件："
#: `:881` 那句（资源管理器里选中了它）。⚠ 第 118 轮照抄：尾巴是「同一天再导出是
#: -2、-3…），把它发到 QQ 群 1128519951 就行。**这个文件没有上传。**」
#: （壳里以前编了「-3 这样往后加」，还少了最后那一句 → 那个 `{{ feedback_group }}` 走 `{0}`）
LOGS_SAVED_TAIL = ("已经在资源管理器里选中了它（文件名 EVOLogs-日期.zip，同一天再导出是 -2、-3…），"
                   "把它发到 QQ 群 {0} 就行。这个文件没有上传。")


def logs_steps(page=None):
    """那个弹窗五屏的字（照 `:839-885`）。`page` 给了就用它那个 `feedback_group`
    （`panel_app.py:305` 那一份，壳里走 `panel_settings.FEEDBACK_GROUP`）。"""
    import panel_settings

    group = str(panel_settings.FEEDBACK_GROUP)
    return {"ask": (LOGS_ASK, LOGS_WHAT, LOGS_LOCAL, LOGS_NOTE_LABEL + LOGS_NOTE_MUTED, LOGS_NOTE_PLACE),
            "busy": LOGS_BUSY,
            "done": LOGS_DONE.format(group),
            "fail": LOGS_FAIL_TAIL.format(group),
            "saved": LOGS_SAVED}


# ---------- 纯逻辑 ----------
def qt_app_update_known():
    """`update_check.known_newer()`（`_press_update` 里 `updater.start_download` 的第一个参数）。"""
    try:
        import update_check

        return update_check.known_newer()
    except Exception:  # noqa: BLE001
        return None


def update_page():
    """`offer.page` 读不出来时的兜底（`update_check.DEFAULT_PAGE`）。"""
    try:
        import update_check

        return update_check.DEFAULT_PAGE
    except Exception:  # noqa: BLE001
        return "https://evotracker.cn/#download"


def _video_shown(view):
    """录像那一栏显不显示（模板 21 行那个 `rec_view.shown`：没带 ffmpeg 又没开着就整栏不显示）。

    第 59 轮加的。以前 `collect` 里写死 `call(lambda: False, False)`，那一栏永远不显示，
    而 `qt_rec_settings.attach_page` 又靠 `pages["video"]` 在不在来决定替谁 —— 两头对不上，
    `RecPanel` 挂着 `parent=page` 没进布局，画在设置页左上角。`view` 是 None 就当不显示
    （外面没传的时候别凭空多一栏）。"""
    if not view:
        return False
    try:
        import qt_rec_settings

        return qt_rec_settings.shown(view)
    except Exception:  # noqa: BLE001 —— 那一栏读不出来不连累整页
        return False


def category_list(shown=None):
    """左列那九栏（`shown` 是模板 21 行那个 `if shown`：录像那一栏要 `rec_view.shown`）。"""
    shown = shown or {}
    out = []
    for key, label in CATEGORIES:
        flag = shown.get(key, True)
        if flag:
            out.append((key, label))
    return out


def rows_of(category):
    """某一栏的字段（不认识的栏回空）。"""
    return ROWS.get(category, ())


def row_of(key):
    """键 → (栏, 那一行)；不认识的栏回 (None, None)。"""
    return KEY_ROW.get(key, (None, None))


def switch_keys():
    """所有开关那一行的键（`set_row` 能切的）。"""
    return [row[0] for rows in ROWS.values() for row in rows if row[3] == "switch"]


def row_keys(category):
    return [row[0] for row in rows_of(category)]


def credits_data():
    """鸣谢卡片那一块的数据（`panel_settings.page()` 里 developers / contributors /
    more_contributors 那三行，名单和头像发版时数好打进安装包，不联网）。

    ⚠ `contributors` 给**全量**：`CreditsCard.fill` 自己按 `CONTRIB_TOP` 切前 5 名和展开墙
    （网页那边是模板里 `contributors[:CONTRIB_TOP]` 和 `contributors[CONTRIB_TOP:]`）。
    这儿再切一遍的话墙永远是空的，「查看全部贡献者」那颗按钮也跟着消失。
    """
    import panel_app

    return {"developers": [{**dev, "avatar": panel_settings.github_avatar(dev["login"])}
                           for dev in panel_settings.DEVELOPERS],
            "contributors": panel_settings.load_contributors(),
            "thanks": panel_settings.THANKS,
            "data_partner": panel_settings.data_partner(),
            "partner_icon": panel_app.PARTNER_ICON}


def collect(shown=None, rec_view=None):
    """整页的数据（`panel_settings.page()` 那个 render 的壳里版）。

    能调的全调；每个都包一层 try，因为 `sound_view()` / `move_view()` 那些要读文件、
    `updater.state()` 要看进程——一个坏了不该整页白。"""
    def call(func, default=None):
        try:
            return func()
        except Exception as error:  # noqa: BLE001 —— 一栏坏了不连累别的
            return default if default is not None else {"error": str(error)}

    import autostart
    import map_rotation
    import mirrorchyan
    import platform_account
    import watch_proxy
    import predator_line
    import sounds
    import telemetry

    auto = call(autostart.status, {}) or {}
    return {
        # 第 59 轮：那个 call(lambda: False, False) 是写死的 —— 录像那一栏永远不显示，
        # attach_page 又靠 pages["video"] 在不在来决定替谁，两头对不上。rec_view 由外面调
        # 一次传进来（_with_session 里那句 session.pop(NOTE_KEY) 只弹一次提示，调两次会吃掉）。
        "categories": category_list(shown or {"video": _video_shown(rec_view)}),
        # 第 81 轮：鸣谢卡片那三个（`panel_settings.page()` 那个 render 里对应的三行）——
        # 壳里以前整块没挂，collect 也就没给过
        "credits": credits_data(),
        # `theme` 那一档（第 114 轮）：`collect()` 是模块函数、拿不到窗口，
        # `SettingsPage.fill()` 里用 `current_theme()` 覆一遍（见那边）
        "general": {"theme": "",
                    "sidebar": app_settings.get("sidebar_auto", True) is True,
                    "sidebar_seconds": call(panel_settings.sidebar_auto_seconds, 0),
                    # ⚠ 第 130 轮：`panel_settings.page()` 那个 render 里的 `hotkey=hotkey_view()`
                    "hotkey": call(panel_settings.hotkey_view, {}),
                    "autostart": {**auto, "blocked": call(autostart.unavailable, None)},
                    "maps": call(map_rotation.enabled, False), "predator": call(predator_line.enabled, False),
                    "season_cd": app_settings.get(SEASON_CD_KEY, True) is not False},
        "sounds": call(sounds.enabled, False),
        "recog": {"resolution": app_settings.get("resolution", ""), "language": app_settings.get("game_lang", "auto"),
                  "aspect": app_settings.get("game_aspect", "auto"), "capture": app_settings.get("capture_method", "")},
        "data": {"keep_shots": app_settings.get("keep_shots", False) is True,
                 "platform_account": call(platform_account.enabled, False)},
        "stats": call(telemetry.consent, False) is True,
        "esports": {"follow_notify": app_settings.get("follow_notify", False) is True,
                    "proxy": app_settings.get("esports_proxy_enabled", False) is True,
                    "proxy_url": app_settings.get(watch_proxy.URL_KEY, "")},
        # 键名跟 ROWS 里那些行对齐（read_switch 是按键名查的）
        "update": {"update_auto": app_settings.get("update_auto", True) is True,
                   "channel": call(mirrorchyan.channel, "international"),
                   "cdk_set": call(lambda: mirrorchyan.cdk() is not None, False)},
        "about": {"source_url": SOURCE_URL},
    }


def read_current(key, data):
    """某一栏那一行**下拉**当前选的是哪一项（`collect()` 那一份）。读不到回 None。

    ⚠ 第 84 轮：`fill()` 以前只给 `switch` 那几行取值，下拉一律 None ——
    选项摆进去也停在第 0 项。声音包不在 `collect()` 里（那一栏整个是一个开关的布尔值），
    直接从 `sounds.pack()` 读。"""
    cat, _row = row_of(key)
    bucket = (data or {}).get(cat)
    if isinstance(bucket, dict) and bucket.get(key) not in (None, ""):
        return bucket.get(key)
    if key == "sidebar_seconds":
        return call_int(panel_settings.sidebar_auto_seconds, 0)
    if key == "pack":
        try:
            import sounds

            return sounds.pack()
        except Exception:  # noqa: BLE001
            return None
    return (data or {}).get(key) or None


def call_int(func, default=0):
    try:
        return int(func() or 0)
    except Exception:  # noqa: BLE001
        return default


def read_switch(key, data):
    """某一栏那一行的开关值（`collect()` 那一份）。不认识的键回 None。"""
    cat, _row = row_of(key)
    bucket = (data or {}).get(cat)
    if not isinstance(bucket, dict):
        return None
    # `write_switch` 写的那个占位键优先：模块接上以后这一支删掉（第 26 轮 write 先落盘）
    #: ⚠ 第 144 轮：`write_switch` 十个键都接上真模块了 —— 认识的键不再读占位
    #: （占位是第 26 轮 write 先落盘时代写的，`read_switch` 原来拿它**压过**模块真值，
    #: 老版本翻过一次开关的机器会一直读那个旧占位）。只给不认识的键留着兜底。
    if key not in switch_keys():
        written = app_settings.get(f"qt_{key}")
        if written is not None:
            return written is True
    if cat == "general":
        if key == "autostart":
            return bool((bucket.get("autostart") or {}).get("enabled"))
        if key == "sidebar":
            return bool(bucket.get("sidebar"))
        return bool(bucket.get(key))
    if isinstance(bucket.get(key), bool):
        return bucket[key]
    if cat in ("sounds", "stats", "esports", "update"):
        return bool(bucket.get(key)) if key in bucket else None
    return None


def write_switch(key, on):
    """写 `app_settings`（各栏那个 form 的壳里版）。

    ⚠ 第 144 轮（`qt_copy` 严口径抓出来的）：原来只有 `sidebar` 和 `season_cd`
    两个真分支，其余 10 个键全走 `else` 写 `qt_<key>` 占位——`read_switch` 里
    占位键优先于模块值，所以 UI 上翻了、**模块那边永远不知道**（`platform_account`
    翻了 `cloud_backup` 还是查 `consent()` 是 None；`telemetry` 翻了不发第一份；
    `autostart` 翻了注册表没动）。网页那边每个键都有路由（`panel_settings.py`
    `:342`/`:407`/`:473`/`:505`/`:515`、`panel_sounds.py:44`、`panel_esports.py:416`/`:485`、
    `panel_update.py:22`、`panel_recordings.py:2582`、`screenshots.KEEP_ALL_KEY`），
    壳里 `write_switch` 就是那些路由的壳里版——逐个对上。

    返回新值（照网页 `switch_saved` 之后 `read` 回来的那一档）。"""

    got = _dispatch_switch(key, on)
    _drop_placeholder(key)  # ⚠ 第 144 轮：老占位 `qt_<key>` 扫走（真分支写完以后）
    return got


def _dispatch_switch(key, on):
    """`write_switch` 的分派表（12 个真分支 + 不认识的键兜底占位）。"""
    import app_settings as _s

    if key == "sidebar":
        _s.set_value("sidebar_auto", bool(on))
        return _s.get("sidebar_auto", bool(on)) is True
    if key == "season_cd":
        _s.set_value(SEASON_CD_KEY, bool(on))
        return _s.get(SEASON_CD_KEY, bool(on)) is True
    if key == "autostart":
        import autostart

        if on:
            autostart.enable()
        else:
            autostart.disable()
            autostart.snooze()   # `panel_settings.py:352`：关掉也算推迟一次
        return autostart.status()["on"]
    if key == "maps":
        import map_rotation

        _s.set_value(map_rotation.SETTING_KEY, bool(on))
        return map_rotation.enabled()
    if key == "predator":
        import predator_line

        _s.set_value(predator_line.SETTING_KEY, bool(on))
        return predator_line.enabled()
    if key == "sounds":
        import sounds as _sounds

        _s.set_value(_sounds.SETTING_KEY, bool(on))
        return _sounds.enabled()
    if key == "video":
        import panel_recordings as _pr

        _s.set_value(_pr.ENABLED_KEY, bool(on))
        return bool(_s.get(_pr.ENABLED_KEY))
    if key == "keep_shots":
        import screenshots as _shots

        _s.set_value(_shots.KEEP_ALL_KEY, bool(on))
        return bool(_s.get(_shots.KEEP_ALL_KEY, False))
    if key == "platform_account":
        import platform_account

        platform_account.set_enabled(bool(on))
        if not on:
            # `panel_settings.py:524-527`：关掉时把库里的平台绑定清掉
            try:
                import game_accounts
                import qt_shots

                game_accounts.clear_identities(qt_shots._shell_db())
            except Exception:  # noqa: BLE001  库读不出来也不挡
                pass
        return platform_account.enabled()
    if key == "telemetry":
        import telemetry

        telemetry.set_consent(bool(on))
        if on:
            import threading

            threading.Thread(target=telemetry.send, name="settings-telemetry",
                             daemon=True).start()
        return telemetry.consent() is True
    if key == "follow_notify":
        import follows

        follows.set_notify(bool(on))
        try:
            import follow_alerts

            follow_alerts.wake.set()
        except Exception:  # noqa: BLE001
            pass
        return bool(_s.get("follow_notify", False))
    if key == "proxy":
        import watch_proxy

        watch_proxy.save(enabled_flag=bool(on))
        return watch_proxy.enabled()
    if key == "update_auto":
        _s.set_value("update_auto", bool(on))
        if on:
            _check_update_now()
        return _s.get("update_auto", bool(on)) is True
    # 不认识的键：占位（第 26 轮那一支留着兜底）
    _s.set_value(f"qt_{key}", bool(on))
    return _s.get(f"qt_{key}", bool(on)) is True


def _drop_placeholder(key):
    """⚠ 第 144 轮：真分支写完以后把老占位 `qt_<key>` 清掉。

    第 26 轮 write 先落盘时代翻过开关的机器上存着 `qt_platform_account` 这类占位；
    `read_switch` 改成认识的键不读占位以后它们永远读不到了 —— 顺手从文件里扫走。"""
    try:
        import app_settings

        if app_settings.get(f"qt_{key}") is not None:
            app_settings.remove(f"qt_{key}")
    except Exception:  # noqa: BLE001
        pass


def _check_update_now():
    """`panel_update.py:35` 那个 `check_now()`：开了自动检查马上后台查一次（页面不等）。"""
    import threading

    def run():
        try:
            import panel_update

            panel_update.check_now()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=run, name="settings-update-check", daemon=True).start()


def toggle(key, data):
    """读 → 反 → 写（`set_row` 那个壳里版）：回新的值。"""
    return write_switch(key, not bool(read_switch(key, data)))


#: ⚠ 第 114 轮照 `:59-63` 对了一遍，改两处：
#: - `:61` 那个 `elif` 是**「在 Windows 的"启动应用"里被关掉了，打开这里的开关会重新开启」**
#:   —— 壳里自己编了「Windows 里是关的（任务管理器里关掉了）」
#: - `:63` **`other` 那一档整档没有**（`autostart.status()` 第 12 轮就回这个键，零消费者）：
#:   「开机时打开的是另一个位置的 Evo：<那个路径>。打开这里的开关会改成现在这个」
AUTOSTART_BLOCKED_WIN = "在 Windows 的“启动应用”里被关掉了，打开这里的开关会重新开启"
AUTOSTART_OTHER = "开机时打开的是另一个位置的 Evo：{0}。打开这里的开关会改成现在这个"


#: ⚠ 第 118 轮：`{1}` 那个占位符**不能粘在中文字后面** —— `qt_copy` 把 `{1}` 当普通字符，
#: 「搬好后删掉旧位置的数据{1}」就成了一片、模板那片是「搬好后删掉旧位置的数据」。
#: 所以占位符单独一段（`+` 拼的，相邻字面量隐式拼接会粘回去）
MOVE_DESC = ('数据库、截图、运行记录和设置一起搬，放在你选的文件夹下面的“{0}”里。'
             "搬的时候 Evo 会关掉再自动打开，搬好后删掉旧位置的数据" + "{1}。")
MOVE_VIDEOS = "（录像不搬，也不删）"
#: `:337` 那句（`auto_target` / `auto_failed` 两种）
MOVE_DESC_DEFAULT = "数据还在 C 盘以前的默认位置。"
MOVE_DESC_TARGET = "Apex 没在运行时，Evo 会自动把它搬到程序旁边的 {0}。"
MOVE_DESC_FAILED = "自动搬到程序旁边没成功（{0}），可以在这里手动选一个位置。"
#: `:341` 那个 `<label class="label" for="move-folder">`
MOVE_FOLDER_LABEL = "放到哪个文件夹下面"
#: `:355` 那个 `<span class="update-error">`（文件夹对话框选了个不能搬的）
MOVE_BAD = "不能搬到这里：{0}"
#: `:475` 那句 `.stats-status`（匿名统计关着的时候多一行）
STATS_OFF = "已关闭：不发送任何数据"
#: `:255` 那个 `language.pending`（「X、Y 还没做好，做好以后就能选」）
LANG_PENDING = "{0} 还没做好，做好以后就能选"


def move_desc(data):
    """`:335` / `:337` 那两句（数据栏「更改数据位置…」那一行）。"""
    bucket = (data or {}).get("move") or {}
    name = str(bucket.get("name") or "Evo")
    videos = MOVE_VIDEOS if bucket.get("videos") else ""
    first = MOVE_DESC.format(name, videos)
    second = MOVE_DESC_DEFAULT
    if bucket.get("auto_target"):
        second += MOVE_DESC_TARGET.format(bucket["auto_target"])
    elif bucket.get("auto_failed"):
        second += MOVE_DESC_FAILED.format(bucket["auto_failed"])
    return first, second


def existing_text(target, existing):
    """`:357` 那一支：那个文件夹里已经有一份 Evo 的数据时怎么说。

    `data_move.check()` 回 `{"existing": {"games": 局数, "last": 最近一局}}`；
    `games is None` 是「数据库读不出来」那一档（模板 `{% if c.existing.games is not none %}`）。
    """
    got = existing or {}
    games = got.get("games")
    if games is None:
        how = MOVE_EXISTING_UNKNOWN
    elif got.get("last"):
        how = MOVE_EXISTING_GAMES.format(int(games), got["last"])
    else:
        how = MOVE_EXISTING_GAMES_NO_LAST.format(int(games))
    return MOVE_EXISTING.format(str(target or ""), how)


def autostart_note(state):
    """开机自启那一行下面那句（模板 59–66 行那四种）。

    ⚠ 第 114 轮以前**这个函数全仓零消费者** —— `Section.fill` 那一支只管 `resolution` /
    `version` / `check` / `channel` 四行，自启那一行的说明永远是 `GENERAL_ROWS` 里
    写死的那句「登录后自动打开 Evo，缩到托盘。」（模板 `:57-63` 那一栏
    **根本没有这句说明**，只有那四种状态）。"""
    state = state or {}
    if state.get("blocked"):
        return state["blocked"]
    if state.get("other"):
        return AUTOSTART_OTHER.format(state["other"])
    if state.get("off_in_windows"):
        return AUTOSTART_BLOCKED_WIN
    if state.get("failed"):
        return state["failed"]
    return ""


def size_text(n):
    """字节数 → 「1.2 MB」（`panel_common.size_text` 的壳里版）。"""
    try:
        value = float(n)
    except (TypeError, ValueError):
        return "0 KB"
    # 单位跟着除的次数走：不够 1024 就停。第 26 轮那个坑是「先判再除」配 ("KB","MB","GB")，
    # 3 MB 会被连除两次成 3.0 GB（B → KB → MB 要除三次才对）
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return "0 KB"


def version_text(version, update=None):
    """关于那一栏第一行（模板 652–660 行）。"""
    got = update or {}
    if got.get("ok") is False and got.get("error"):
        return f"Evo {version}（没查到最新版：{got['error']}）"
    if got.get("newer"):
        return f"Evo {version}（有新版 {got['newer']}）"
    return f"Evo {version}"


#: 更新渠道那两个单选（`settings.html:574-596` 那个 fieldset 的两个 `.choice-title`）。
#: ⚠ 第 112 轮：原来写 `[(key, name) for key, name in mirrorchyan.CHANNELS]` ——
#: **`mirrorchyan.CHANNELS` 全仓库没有**（第 56 类：搬的时候编了个常量名，没有消费者），
#: `AttributeError` 被那个 `except` 吞掉 → 永远走 fallback「国际 / 国内」那两个自己编的字。
#: 网页那边是 `global` →「国际渠道（免费）」、`cn` →「国内渠道（Mirror酱，需要 CDK）」，
#: `mirrorchyan.channel()` 读出来的也就是这两个值（`CHANNEL_KEY`）
CHANNELS = (("global", "国际渠道（免费）"), ("cn", "国内渠道（Mirror酱，需要 CDK）"))


def channel_options(current=""):
    """更新渠道那几个单选（模板 574–596 行那个 fieldset）。"""
    return list(CHANNELS)


#: ⚠ 第 119 轮删掉的 `about_lines()`（那三行「版本 / 源码 / 反馈」）：网页那边
#: `:649-687` 是 `aside.card.about-card` 那张卡（标题 + 版本那句 + 三条原则 + 五颗按钮），
#: 壳里 `AboutCard`（`:2376`）照着画了，那三行从来没人调过 —— 删（第 56 类那一族：
#: 壳里自己编的说明句，模板里没有）


def _cdk_desc():
    """「Mirror酱 CDK」那一行下面那句（`settings.html:595-600` 那四种）。

    ```jinja
    {%- if cdk_set and cdk_check and cdk_check.ok %}CDK 有效{% if cdk_check.expires %}，到 X 到期{% endif %}（<核对时间> 核对）
    {%- elif cdk_set and cdk_check %}<span class="update-error">CDK 没核对通过：<error></span>
    {%- elif cdk_set %}已填写
    {%- else %}还没填。CDK 只保存在这台电脑上，只在核对和一键更新时发给 Mirror酱
    ```
    """
    try:
        import app_settings
        import mirrorchyan

        got = mirrorchyan.cdk()
        if not got:
            return "还没填。CDK 只保存在这台电脑上，只在核对和一键更新时发给 Mirror酱"
        check = app_settings.get(mirrorchyan.CHECK_KEY)
        if check and check.get("ok"):
            expires = str(check.get("expires") or "").strip()
            when = str(check.get("checked_at") or "").strip()
            text = f"CDK 有效{('，到 ' + expires + ' 到期') if expires else ''}"
            return f"{text}（{when} 核对）" if when else text
        if check:
            return f"CDK 没核对通过：{check.get('error') or '没通过'}"
        return "已填写"
    except Exception:  # noqa: BLE001
        return ""


def cdk_text(check):
    """CDK 那一格（模板 596–606 行那三种）。"""
    if not check:
        return ""
    if check.get("ok"):
        return f"CDK 有效，到 {check.get('expires')}" if check.get("expires") else "CDK 有效"
    return f"CDK 过期了（{check.get('error')}）" if check.get("error") else "CDK 没通过"


def highlight(items, active):
    """左列高亮哪一项（模板 22 行 `aria-current="location"`）。"""
    for index, (key, _label) in enumerate(items):
        if key == active:
            return index
    return 0


__all__ = ["CATEGORIES", "GENERAL_ROWS", "SOUND_ROWS", "RECOG_ROWS", "VIDEO_ROWS", "DATA_ROWS", "STATS_ROWS",
           "ESPORTS_ROWS", "UPDATE_ROWS", "ABOUT_ROWS", "ROWS", "KEY_ROW", "SEASON_CD_KEY", "SOURCE_URL",
           "category_list", "rows_of", "row_of", "switch_keys", "row_keys", "collect", "read_switch",
           "write_switch", "toggle", "autostart_note", "size_text", "version_text", "channel_options",
           "cdk_text", "highlight"]

# ---------- Qt 那一半 ----------
#: ⚠ 第 125 轮：`QTimer` 提到模块级 —— `_apply_layout` 要在 `resizeEvent` 里丢一发
#: `singleShot(0)`（当场翻布局那一版崩在 `show()` 那一发上）
from PySide6.QtCore import QRect, Qt, QTimer, Signal
#: ⚠ 第 123 轮补：`QPen`（`:1877` 那个字母头像 `paintEvent` 里 `painter.setPen(QPen(...))`）
#: 从来没 import 过 —— 第 108 轮那个类建出来画第一个字母就 `NameError`，而 `ruff --select F821`
#: 到第 123 轮 agent-2 量 `--min 4` 那六条的时候才顺带报出来
from PySide6.QtGui import QPen
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSlider,
                               QSizePolicy, QSpinBox, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

import panel_common
import panel_settings
import qt_rec_edit
import qt_theme
from qt_overview import _Themed  # 主题那一套（colors() / set_theme）

#: ⚠ 第 121 轮对 `style_settings.css:105`：`.setting { padding: 14px 0 }` —— 上下各 14。
#: 以前是 10（每一行矮 8 像素：一行说明的那行 60 → 68）。九栏 × 六行 = 一栏高出一截，
#: 网页那边整页一起滚、说明不压控件，所以**高一点算对**
ROW_PAD = 14


class SwitchBox(_Themed, QWidget):
    """那个开关（模板里是 `<input type="checkbox">` 加标签；壳里自己画：轨道 + 圆点）。"""

    # ⚠ 第 376 轮复查：`settings.html:98/:99` 等 11 处 switch-track + switch-state
    # `aria-hidden="true"`——网页把开关的轨道/旋钮/状态字藏出读屏（只念 button 本身）。
    # 壳里 SwitchBox 是 QWidget 手搓 paintEvent 画 track+knob，整个就是装饰件——
    # 读屏只念 accessibleName（set_label 喂的行名），track/knob 天然不念
    # （aria-hidden 等价，283 条 hidden 面最大一支）。

    toggled = Signal(bool)

    def __init__(self, parent=None, on=False):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSwitch")
        self._on = bool(on)
        self.setFixedSize(44, 24)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # **整张开关可点，但它是 QWidget + `mousePressEvent`**（2026-12-21 第 64 轮完整复查
        # 的 ⑫ 假按钮那一项抓出来的：设置页 10 个开关全是）。模板里是 `<input type="checkbox">`，
        # 天然能 Tab、能被空格翻、读屏念「未选中 / 已选中」。壳里自己画之后三样都丢了：
        # 键盘走不到、读屏什么都念不出、`QAbstractButton` 扫描点不着。
        # `accessibleName` 由外面 `set_switch_label()` 或者调用方设（一行字说明这个开关管什么）。
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("回车或空格切换")

    def set_label(self, text):
        """这一格开关管的是什么 —— 读屏念的就是它。"""
        self.setAccessibleName(text)
        return self

    def on(self):
        return self._on

    def set_on(self, on):
        self._on = bool(on)
        #: ⚠ 第 246 轮：`settings.html:95` 那 11 个 `role="switch"` + `aria-checked`
        #: ——网页是 `<button role="switch" aria-checked>`，读屏念「开关，已选中/未选中」。
        #: 壳里 SwitchBox 是 QWidget 手搓，没有 role=switch——读屏只念 accessibleName。
        #: 补 accessibleDescription 报开/关状态
        #: ⚠ 第 374 轮复查：`settings.html:95-587` 11 个 role="switch" aria-checked
        #: ——网页读屏念「开关，已选中/未选中」。壳里 SwitchBox 是 QWidget 手搓，
        #: 补 accessibleDescription「开」/「关」（checked 等价，246 已收，这条是复查）。
        #: `_settings_recording.html:35/:345` 两颗 switch 同路（SettingRow switch kind → SwitchBox）
        self.setAccessibleDescription("开" if self._on else "关")
        self.update()
        return self._on

    def toggle(self):
        """自己翻一下并发 `toggled`（鼠标点的那一支走 `mousePressEvent`，程序翻的走这里）。"""
        on = self.set_on(not self._on)
        self.toggled.emit(on)
        return on

    def mousePressEvent(self, event):
        self.toggle()  # toggle 里已经发了 toggled，这里别再发一次
        return super().mousePressEvent(event)

    def keyPressEvent(self, event):
        """空格和回车翻一下 —— Qt 的 `QCheckBox` 就是这个约定（方向键是单选组的事，不管）。"""
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggle()
            return
        QWidget.keyPressEvent(self, event)

    def focusInEvent(self, event):
        self.update()

    def focusOutEvent(self, event):
        self.update()

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter
        colors = self.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QColor(colors["accent"] if self._on else colors["border"])
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)
        painter.setBrush(QColor(colors["text"] if self._on else colors["muted"]))
        left = self.width() - 20 if self._on else 4
        painter.drawEllipse(QRectF(left, 4, 16, 16))
        painter.end()


def _tint(palette, color):
    """QPalette 的 WindowText 和 Text 两个角色换成那个色（别的角色不动）。

    第 59 轮：SettingRow 那三个 label 改成走 setPalette 而不是 setStyleSheet，
    字就不双影了。QLabel 取色先看 WindowText 再看 Text，两个都设上。"""
    from PySide6.QtGui import QColor

    for role in (palette.ColorRole.WindowText, palette.ColorRole.Text):
        palette.setColor(role, QColor(color))
    return palette


#: ⚠ 第 124 轮：`.setting { flex-direction: column }`（`style_motion.css:103`，**≤528 那一档**）。
#: 容器查询挂在 **`.page`** 上、不是行自己 —— 壳里的等价物是**设置页整页宽度**，
#: 不是行宽（三列骨架把中间那一列压到 400 上下，按行宽判会一直折着）。
#: `SettingsPage.resizeEvent` 现算写进 `_page_stacked`，`SettingRow.set_row` 现读
SETTING_STACKED_AT = 528
#: ⚠ 第 125 轮：`.settings-layout` 塌成一列那一档（`style_motion.css:80-86`，≤**679**）——
#: 网页 `grid-template-areas: "nav" "main" "side"` 三行一列。不先落它，设置页三列的最小宽
#: 是 581（导航 132 + 中间栏 + 右列 300），`resize(520)` 被夹回 581 → `@container page
#: (max-width: 528px)` 那一档**永远不触发**
SETTING_SIDE_BELOW = 679
#: 挪下来以后右列自己最高（内部滚动；不封顶的话鸣谢那张展开墙把整页顶得老长）
SIDE_MAX_H = 420
#: 药丸那一档每行折行时的字间距（`.settings-nav ul { gap: 6px }`，`style_motion.css:84`）
NAV_PILL_GAP = 6


#: ⚠ 第 124 轮：这一档放**模块级**，不从控件往上爬 `parentWidget()` ——
#: 设置页的行在 114 轮那次「关于」搬家时在几个 section 之间重新认过爹，
#: Python 那边留着一批旧 wrapper，`parentWidget()` 摸到已经析构的 C++ 对象 →
#: `show()` 那一发直接 `0xC0000005`（第 124 轮探针连着三次）。
#: 代价：一个进程里两页设置页时后建的那页说了算 —— 壳里只有一页，测试一页一页跑
STACKED_NOW = False


def _set_page_stacked(flag):
    global STACKED_NOW
    STACKED_NOW = bool(flag)


class SettingRow(_Themed, QWidget):
    """一行设置（标题 + 说明 + 右边那个控件）。"""

    toggled = Signal(str, bool)   # (键, 新值)
    pressed = Signal(str)         # 按钮那一支

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self._stacked = False
        box = QHBoxLayout(self)
        self._box = box  # `set_stacked` 翻方向用
        box.setContentsMargins(0, ROW_PAD, 0, ROW_PAD)
        box.setSpacing(12)
        #: ⚠ 第 128 轮：折下去那一档 `gap: 10px`、回宽档复原 → 记一份原值。
        #: ⚠ **记在 `setSpacing(12)` 之后** —— 记在前面拿到的是样式默认那个 6（第 128 轮抓的）
        self._box_spacing = box.spacing()
        text = QVBoxLayout()
        text.setSpacing(2)
        self.label = QLabel("")
        self.label.setObjectName("evoLoFieldName")
        #: ⚠ 第 322 轮：`settings.html:96/:113` autostart-name / maps-name `aria-labelledby`
        #: ——网页读屏念控件时带那个名字。壳里 label 挂 setAccessibleName（set_row setText
        #: 同步），补 label accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.label.setAccessibleDescription("名称")
        text.addWidget(self.label)
        self.desc = QLabel("")
        self.desc.setObjectName("evoLoNote")
        self.desc.setProperty("muted", True)
        # 第 59 轮：不折。折了就叠 —— QLabel 报的 sizeHint 只有一行高，折成两行那第二行
        # 压在下一行头上（第 1、4、5 条说明长所以糊，第 2、3 条短没折所以清楚）。那一轮的前提是
        # 「这一列有 876 px 宽」，最长那句 11 px 下 253 px，一行放得下。
        # ⚠ 第 120 轮：三列骨架（agent-3）把这一列压到 500 px 上下，抓图上
        # `shots119nav/settings_page__数据与隐私.png` 里「保留全部截图」和「自动识别本机 Steam / EA 账号」
        # 那两句 80 字的说明**半截被切掉**（`…都留着（原图` 就断了）。折行开回来，
        # 第 59 轮那个「叠」由 `row_height()` 按 `heightForWidth()` 现算高度解决。
        self.desc.setWordWrap(True)
        text.addWidget(self.desc)
        self.error = QLabel("")
        self.error.setObjectName("evoLoNote")
        self.error.setWordWrap(False)  # 同上，第 59 轮
        text.addWidget(self.error)
        self.error.setVisible(False)
        #: ⚠ 第 130 轮：`#open-hotkey-env` 那一句（`settings.html:58-62`）。只有快捷键那一行用，
        #: 每一行都建一个（默认藏着）—— `row_height()` 那一支按可见与否加高
        self.env_note = QLabel("")
        self.env_note.setObjectName("evoLoNote")
        self.env_note.setWordWrap(True)
        self.env_note.setVisible(False)
        text.addWidget(self.env_note)
        box.addLayout(text, 1)
        self.widget = None
        self.key = ""
        self.kind = ""
        #: 那一行下面 `AutosaveForm` 那个小字（`data-autosave-status`）。只有 `select` /
        #: `text` 两支建（`:561`、`:577`），所以 `__init__` 里先给 None ——
        #: `_note_of()` 走的是 `getattr(row, "note", None)`，不给就 AttributeError
        self.note = None
        box.addLayout(self._holder, 1) if False else None
        self._slot = QHBoxLayout()
        self._slot.setContentsMargins(0, 0, 0, 0)
        self._slot.addStretch(1)
        box.addLayout(self._slot)

    @property
    def _holder(self):
        return self._slot

    def set_stacked(self, stacked):
        """≤528 那一档：说明和控件上下叠（`.setting` 翻成 `flex-direction: column`）。

        ⚠ 第 127 轮：跟着翻**每个格子的对齐** —— CSS 那一档是 `align-items: stretch`，
        壳里竖过来以后那颗开关会停在行中间（抓图核的：说明左边贴齐、开关往中间跑了）。
        竖着那一档每格 `AlignLeft`、横着那一档清空（`QLayoutItem.setAlignment`，
        不是 `removeWidget` + 重加 —— 铁律 32）。"""
        if bool(stacked) == self._stacked:
            return
        self._stacked = bool(stacked)
        direction = (QBoxLayout.Direction.TopToBottom if self._stacked
                     else QBoxLayout.Direction.LeftToRight)
        self._box.setDirection(direction)
        #: ⚠ 第 128 轮：`.setting { gap: 10px }`（`style_motion.css:103` 那一档）—— 折下去说明和
        #: 控件之间给 10；回宽档复原（横着那一档 12 是靠 stretch 分，够宽）
        self._box.setSpacing(10 if self._stacked else self._box_spacing)
        flag = Qt.AlignmentFlag.AlignLeft if self._stacked else Qt.AlignmentFlag(0)
        for index in range(self._box.count()):
            item = self._box.itemAt(index)
            if item.widget() is not None:  # 弹簧那些不管
                item.setAlignment(flag)

    def set_row(self, row, value=None, options=None):
        self.set_stacked(STACKED_NOW)  # 建好/重填那一发按页面当前的档位对齐
        self.key, label, desc, kind = row[0], row[1], row[2], row[3]
        #: 说明要现算的那几行（`DYNAMIC_DESC`：版本号 / 三条原则 / 反馈那句）
        dynamic = DYNAMIC_DESC.get(self.key)
        if dynamic is not None and not desc:
            try:
                desc = dynamic(getattr(self, "_data", None))
            except Exception:  # noqa: BLE001  算不出来就当没有说明
                desc = None
        self.kind = kind
        self.label.setText(label)
        self.desc.setText(desc or "")
        self.desc.setVisible(bool(desc))
        while self._slot.count():
            item = self._slot.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.widget = None
        if kind == "switch":
            switch = SwitchBox(self)
            switch.set_on(bool(value))
            switch.toggled.connect(lambda on, key=self.key: self.toggled.emit(key, on))
            #: ⚠ 第 193 轮：SwitchBox 的 set_label 写好了却零调用方——死接线。
            #: 行标签（「这一格开关管什么」）就攥在手里，喂进去读屏才念得出
            switch.set_label(label)
            #: ⚠ 第 227 轮：行里的 desc 挂到 switch 的 accessibleDescription
            #: （网页 `_settings_recording.html:26` 那颗开关 form 的
            #: `aria-describedby="rec-blocked"` 同款——开关离那句说明有点远）
            if desc:
                switch.setAccessibleDescription(desc)
            self._slot.addWidget(switch)
            self.widget = switch
        elif kind in ("select", "choice"):
            combo = QComboBox()
            for one in options or []:
                combo.addItem(one[1], one[0])
            # 下拉框改了 0.3 秒后存、结果写在那一行下面（模板 40 / 223 / 251 / 269 / 294 行那五个
            # `data-autosave` 表单）。`qt_rec_edit.AutosaveForm` 第 61 轮就写好了，一直没人建 ——
            # 以前这里直接 `pressed.emit`，用户改了**没有任何回话**，存没存上全靠猜
            note = qt_rec_edit.AutosaveForm(self, kind="select-one", field=self.key)
            # ⚠ `fire=False`：刚填进去不算改（第 100 轮以前是光一句 `note.changed()`，
            # 它照样 arm 那个 300 ms 的表 → 300 ms 一圈 `fill` 重建到底，见 `changed()`）
            note.changed(fire=False)
            combo.currentIndexChanged.connect(
                lambda _i, key=self.key, combo=combo, note=note: (
                    self.pressed.emit(f"{key}={combo.currentData()}"), note.changed("select-one")))
            note.asked_save.connect(lambda _field, key=self.key, combo=combo: self.pressed.emit(
                f"{key}={combo.currentData()}"))
            # 当前那一项（第 84 轮）：原来只 addItem 从不选中，永远停在第 0 项 ——
            # 玩家选过 2560 × 1440、换个声音包，回到设置页看到的还是第一项
            if value is not None:
                index = combo.findData(value)
                if index >= 0:
                    # ⚠ 挡信号：填进去的那一下**不是玩家改的**（模板那边是 `<select>` 的
                    # change 事件，脚本填 value 不触发）。不挡的话每填一次九栏就等于
                    # 玩家按了一次下拉 → 白存一遍 + 那行小字亮一次 + 上面那个递归
                    combo.blockSignals(True)
                    combo.setCurrentIndex(index)
                    combo.blockSignals(False)
            self._slot.addWidget(combo)
            self._slot.addWidget(note)
            self.widget = combo
            self.note = note
        elif kind == "text":
            # ⚠ 第 84 轮：`text` 那一支以前跟 button / danger / link 共用一个 `else`，
            # 于是「代理地址」那一行右边是**一颗写着「代理地址」的按钮**（`set_row` 那句
            # 「按钮那一格统一用那行的标题当字」）—— 点它发 `pressed("proxy_url")`、
            # 地址是空的。网页那边是一个 `<input type="text">`（`settings.html:530`）
            edit = QLineEdit(str(value or ""))
            edit.setObjectName("evoSearch")
            edit.setFixedWidth(260)   # 网页那个框 260 左右；不给就跟着格子里最小的那个走
            # ⚠ 第 112 轮：placeholder / tooltip 原来是**写死在这一支里**的代理地址那两句
            # （第 84 轮补这一支的时候设置页只有「代理地址」一个文本框），于是更新那一栏
            # 「Mirror酱 CDK」那一行右边写着 `http://127.0.0.1:7890`
            hint, tip = TEXT_HINTS.get(str(self.key), ("", ""))
            #: ⚠ 第 114 轮：CDK 那一格的 placeholder 跟着填没填变（`:593` 那个 Jinja 三元），
            #: 所以 `TEXT_PLACE` 那一支给的是函数、拿整个 data 算
            place = TEXT_PLACE.get(str(self.key))
            if place is not None:
                try:
                    hint = str(place(getattr(self, "_data", None)) or hint)
                except Exception:  # noqa: BLE001
                    pass
            edit.setPlaceholderText(hint)
            edit.setClearButtonEnabled(True)
            _name_clear_button(edit)
            edit.setToolTip(tip)
            edit.editingFinished.connect(
                lambda key=self.key, edit=edit: self.pressed.emit(f"{key}={edit.text()}"))
            self._slot.addWidget(edit)
            self.widget = edit
        elif kind == "hotkey":
            #: ⚠ 第 130 轮：`settings.html:55-72` 那一行。右边两样：文本框（`:67`
            #: `<input type="text" name="combo">`，placeholder 是 `{{ hotkey.default }}`）
            #: +「关闭」（`:68` `name="clear" value="1"`，`:68` 尾部 `{{ ' disabled' if not hotkey.combo }}`）
            #: —— 也就是空的时候那颗是灰的。数据是 `panel_settings.hotkey_view()` 那一份字典
            import hotkey as _hotkey

            view = value if isinstance(value, dict) else {}
            combo = str(view.get("combo") or "")
            edit = QLineEdit(combo)
            edit.setObjectName("evoSearch")
            edit.setFixedWidth(260)   # 网页那个框 260 左右（`:67` 那一族同一个宽度）
            edit.setPlaceholderText(str(view.get("default") or _hotkey.DEFAULT_COMBO))
            edit.setClearButtonEnabled(True)
            _name_clear_button(edit)
            edit.setToolTip("至少包含 Ctrl、Alt 或 Win，例如 Ctrl+Alt+E。留空即关闭")
            edit.editingFinished.connect(
                lambda key=self.key, edit=edit: self.pressed.emit(f"{key}={edit.text()}"))
            self._slot.addWidget(edit)
            self.widget = edit
            clear = QPushButton("关闭")
            clear.setObjectName("evoGhost")
            clear.setProperty("_evo_hand_cursor", True)
            clear.setCursor(Qt.CursorShape.PointingHandCursor)
            clear.setEnabled(bool(combo))
            clear.clicked.connect(lambda _c=False, key=self.key: self.pressed.emit(f"{key}@关闭"))
            self._slot.addWidget(clear)
            self.clear = clear
            #: `:58` 那句只在 `{% if hotkey.env_override %}` 的时候露
            note = hotkey_env_note(view) if view.get("env_override") else ""
            self.env_note.setText(note)
            self.env_note.setVisible(bool(note))
        elif kind == "label":
            # ⚠ 第 112 轮：关于那一栏「版本」那一行右边原来是个**空输入框**（`kind="text"`、
            # 没有值）。网页那边「关于 Evo」是右边那张卡（`settings.html:649` aside.about-card），
            # 头一句是说明「版本 0.8.7 · AGPL-3.0 开源许可」、**没有控件** ——
            # 这一支就是「只写一行字、不能点」的那种（值照第 5 格或者 `fill()` 写进来）
            label = QLabel(str(value or ""))
            label.setObjectName("evoDesc")
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._slot.addWidget(label)
            self.widget = label
        elif kind == "cue":
            #: ⚠ 第 114 轮：三声那一行（`settings.html:179-212`）。右边最多三颗：
            #: 「试听」（`:190` 那个 form，不管开关响一声）+「选择文件…」（`:198`）
            #: +「恢复默认」（`:205`，只有这一声已经有文件时）。后两颗只在声音包是
            #: 「自己的文件」时露，露不露在 `SettingsSection.fill()` 里照 `sound_cues()` 定
            button = QPushButton("试听")
            button.setObjectName("evoGhost")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            #: ⚠ 第 114 轮：按下去只**响一声**，屏幕上一个像素都不动（网页那边
            #: `settings.html:190` 那个 form 也一样）—— `tools/qt_dead.py` 量不出声，
            #: 挂这个属性让那一栏认出来（第三条豁免，见 `qt_dead.py:340`）
            button.setProperty("evoSideEffect", "sound")
            button.clicked.connect(lambda _c=False, key=self.key: self.pressed.emit(key))
            #: ⚠ 第 225 轮：`_settings_recording.html:26` 那颗「重新检测」的
            #: `aria-describedby="rec-blocked"`——壳等价：行里的 desc（blocked_note）
            #: 挂到按钮的 accessibleDescription，聚焦按钮时念得出那句被挡的原因
            if desc:
                button.setAccessibleDescription(desc)
            #: ⚠ 第 315 轮：`settings.html:219` 试听按钮 `aria-describedby="sound-<key>"`
            #: ——网页读屏念「试听，什么时候响」。壳里 desc（blocked_note）挂 button
            #: （describedby 等价，225-228 已收，这条是复查）
            else:
                button.setAccessibleDescription("试听")
            self._slot.addWidget(button)
            self.widget = button
            self.pick = QPushButton("选择文件…")
            self.pick.setObjectName("evoGhost")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.pick.setProperty("_evo_hand_cursor", True)
            self.pick.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pick.clicked.connect(lambda _c=False, key=self.key: self.pressed.emit(f"{key}@选择文件"))
            self._slot.addWidget(self.pick)
            self.clear = QPushButton("恢复默认")
            self.clear.setObjectName("evoGhost")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.clear.setProperty("_evo_hand_cursor", True)
            self.clear.setCursor(Qt.CursorShape.PointingHandCursor)
            self.clear.clicked.connect(lambda _c=False, key=self.key: self.pressed.emit(f"{key}@恢复默认"))
            self._slot.addWidget(self.clear)
            #: 那一句「没存上：…」写在行下面（`panel_sounds.sound_file` 那个
            #: `session["sound_failed"]` → `:196` 那个 `#sound-error-<键>`）
            note = qt_rec_edit.AutosaveForm(self, kind="cue", field=self.key)
            note.changed(fire=False)
            note.asked_save.connect(lambda _field, key=self.key: self.pressed.emit(key))
            self._slot.addWidget(note)
            self.note = note
        elif kind == "note":
            #: ⚠ 第 114 轮：`:216` 那个 `<p class="setting-desc sound-note">` ——
            #: 只在声音包是「自己的文件」时露，一句说明、右边没有控件
            label = QLabel(str(value or ""))
            label.setObjectName("evoDesc")
            label.setWordWrap(True)
            self._slot.addWidget(label)
            self.widget = label
        elif kind == "seconds":
            # 0–600 秒那一支（`settings.html:48` 那个 `<input type="number" min=0 max=600>`）。
            # 0 = 关，跟网页一个意思
            spin = QSpinBox()
            spin.setRange(0, 600)
            spin.setSuffix(" 秒")
            spin.setValue(int(value or 0))
            spin.setMinimumWidth(110)
            spin.setToolTip("鼠标离开侧边栏以后几秒收起，0 到 600；0 表示不自动收起")
            spin.valueChanged.connect(lambda v, key=self.key: self.pressed.emit(f"{key}={v}"))
            self._slot.addWidget(spin)
            self.widget = spin
        elif kind == "volume":
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setFixedWidth(160)
            slider.setValue(int(value or 0))
            #: ⚠ 第 275 轮：`settings.html:196` `aria-valuetext`——网页读屏念
            #: 「音量 N%」。壳里 slider 是 QSlider，补 accessibleDescription
            #: 报当前值（QSlider 有原生 valuenow，但 valuetext 要补）
            #: ⚠ 第 372 轮复查：`_settings_recording.html:380` 麦克风音量 aria-valuetext
            #: ——同一条路（volume kind → QSlider + desc「音量 N%」），275 已收，这条是复查
            slider.setAccessibleDescription(f"音量 {int(value or 0)}%")
            slider.valueChanged.connect(lambda v, key=self.key: self.pressed.emit(f"{key}={v}"))
            self._slot.addWidget(slider)
            self.widget = slider
        else:  # button / danger / link
            # 按钮那一格统一用那行的标题当字（「打开数据文件夹」「清空全部数据」「试录」「测试麦克风」）——
            # 第 26 轮写的是 button 给「打开」，六个按钮全一样字，看不出来点谁。
            # ⚠ 第 112 轮：那一行可以带**第 5 格**当按钮的字 —— 「识别区域校准」那一行
            # 网页右边是 `<a class="btn">打开校准中心</a>`（`settings.html:289`），
            # 跟行名不一样字，用行名的话那颗按钮写着「识别区域校准」、跟左边一模一样的两行字
            text = str(label or "")
            if len(row) > 4 and str(row[4]).strip():
                text = str(row[4]).strip()
            button = QPushButton(text or "打开")
            button.setObjectName("evoDanger" if kind == "danger" else "evoGhost")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, key=self.key: self.pressed.emit(key))
            #: ⚠ 第 280 轮：`settings.html` 那批 `aria-haspopup="dialog"` 按钮
            #: （phone-transfer/notice-center/send-logs/support/partner）——网页读屏
            #: 念「弹出菜单」。壳里 button 是普通 QPushButton，补
            #: accessibleDescription 报弹出态（row[4] 当按钮文字，desc 当弹出说明）
            if desc:
                button.setAccessibleDescription(f"弹出{desc}")
            else:
                #: ⚠ 第 339 轮复查：`settings.html:411/:671/:700` aria-haspopup="dialog"
                #: ——网页读屏念「弹出对话框」。壳里 button 无 desc 时补 accessibleDescription
                #: （haspopup 等价，279-284 已收，这条是复查）
                button.setAccessibleDescription("弹出对话框")
            self._slot.addWidget(button)
            self.widget = button
            # ⚠ 第 112 轮：那一行可以带**第 6 格**当第二颗按钮 —— 「战绩数据」那一行网页右边
            # 是**两颗**（`:322-327`：「打开文件夹」那个 form + 「导出全部 CSV」那个 `<a class="btn">`），
            # 壳里原来只有第一颗
            if len(row) > 5 and str(row[5]).strip():
                second = QPushButton(str(row[5]).strip())
                second.setObjectName("evoGhost")
                second.setProperty("_evo_hand_cursor", True)
                second.setCursor(Qt.CursorShape.PointingHandCursor)
                second.clicked.connect(
                    lambda _c=False, key=self.key: self.pressed.emit(f"{key}@{row[5].strip()}"))
                self._slot.addWidget(second)
                #: ⚠ 第 114 轮：记一份，`fill()` 里要按「CDK 填没填」决定露不露
                self.second = second
        return self

    def set_value(self, value):
        if self.widget is not None and self.kind == "switch":
            self.widget.set_on(bool(value))
        return self

    def set_error(self, text):
        self.error.setText(text)
        #: ⚠ 第 256 轮：`_settings_recording.html:60/:106/:130/:236/:327/:358` 那 6 个
        #: `data-autosave-status`（autosave 结果写这一行：存好绿字/没存上红字）——
        #: 网页读屏自动播报。壳里 error 是 QLabel，变文字要 setAccessibleDescription
        #: 才播报——同步
        self.error.setAccessibleDescription(text)
        self.error.setVisible(bool(text))
        return text

    def minimumSizeHint(self):
        """这一行真正要的高度：标题 + 说明（+ 出错那句）+ 上下各 `ROW_PAD`。

        第 59 轮：`QGridLayout` 拿 `sizeHint()` 分最小高度，而 `QVBoxLayout` 里那三个
        `QLabel` 的 `sizeHint` 只按 `fontMetrics().height()` 算 —— 13 px 那个报 19、
        11 px 那个报 11，加起来 32 再加上下 20 得 52；真画出来标题 19、说明 16（11 px
        带 leading），加上间距是 57，溢出的 14 px 压到下一行头上，五条设置项看着全叠在
        一起（维护者 2026-12-19 那张截图）。这里自己把三个 label 的真实高度加起来，
        `grid` 就按它分。"""
        from PySide6.QtCore import QSize

        def one_height(widget):
            """那个 label 要多少。

            `desc` 和 `error` 是 wordWrap 的，说明长的时候（「打开以后侧边栏自动收起，
            鼠标移上去才展开。」）会折成两行 —— `sizeHint().height()` 只报一行，
            于是第二行压在下一行头上（维护者那张截图里第 1、4、5 条就是这么糊的，
            第 2、3 条说明短没折就清楚）。这里按 label 自己的宽算 `boundingRect`，
            折几行算几行。"""
            if widget is None or not widget.text():
                return 0
            metrics = widget.fontMetrics()
            single = max(metrics.height(), widget.sizeHint().height())
            width = widget.width() or widget.parent().width() or 900
            if not widget.wordWrap():
                return single
            rect = metrics.boundingRect(QRect(0, 0, max(width, 40), 10000),
                                        int(Qt.TextFlag.TextWordWrap), widget.text())
            return max(rect.height(), single)

        text_h = one_height(self.label) + one_height(self.desc) + one_height(self.error)
        # 中间那两个间距（text.setSpacing(2) 各一个），出错那句没显示就少一个
        visible = sum(1 for w in (self.label, self.desc, self.error) if w.text())
        text_h += 2 * max(visible - 1, 0)
        slot_h = (self.widget.sizeHint().height() if self.widget is not None else 0)
        return QSize(0, max(text_h, slot_h) + 2 * ROW_PAD)

    def apply_theme(self):
        colors = self.colors()
        # 第 59 轮：不用 setStyleSheet 给这三行上色上字号，改成 setFont + setPalette。
        # widget 级 setStyleSheet 会让 QLabel 走 QStyleSheetStyle 那条路画，
        # 亚像素位置跟全局 QSS 那条路不一样 —— 设置页那五条设置项在真窗口上
        # 每一行都是双影（标题的字混进说明那行），而上面「常规」那个 15 px 的
        # 栏标题走的是 SettingsSection.apply_theme 的 setStyleSheet，反而清楚。
        # 二分过：行高、行距、文字内容全对（probe_win4 量 label y=10 h=17、desc y=29 h=16、
        # 不叠），糊只在渲染层。setPalette 那条路不碰 stylesheet，字就干净了。
        from PySide6.QtGui import QFont

        for widget, key, size in ((self.label, "text", 13), (self.desc, "muted", 11),
                                  (self.error, "danger_border", 11)):
            font = QFont(widget.font())
            font.setFamily("Microsoft YaHei UI")
            font.setPixelSize(size)
            widget.setFont(font)
            widget.setStyleSheet("")   # 别留着上一轮那三句
            widget.setPalette(_tint(widget.palette(), colors[key]))


class SettingsSection(_Themed, QFrame):
    """一栏（标题 + 若干行 + 底部一条分隔线）。"""

    toggled = Signal(str, bool)
    pressed = Signal(str)

    def __init__(self, category, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoSettingsSection")
        self.category = category
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 16, 0)
        box.setSpacing(4)
        self.title = QLabel("")
        self.title.setObjectName("evoSectionTitle")
        box.addWidget(self.title)
        self.rows = {}
        #: 行外面挂进来的块（`add_under`）：(控件, 挂在哪个键下面, 偏移, 那一行自己的控件留不留)
        #: ⚠ 最后一档第 119 轮才加（`keep_control`）；老调用只给三个 → 一律走 `_extras()` 补齐
        self.extras = []
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(0)
        box.addLayout(self.grid)
        box.addStretch(1)

    def fill(self, rows, values=None, options=None, data=None):
        """填一栏。**先清空再填**（第 84 轮修的双影）。

        页面 `_build` 里 `fill()` 一次、`showEvent` 里再 `fill()` 一次（真数据来了重填一遍），
        原来这里只 `addWidget` 不清 —— 九栏每一行的 `SettingRow` 在树里出现**两份**、
        叠在同一个位置上，`findChildren` 数出来「侧边栏自动收起」「开机自动启动」各两个。
        第 59 轮把它当成 backing store 的残影，加了个 `_wipe()` 擦一遍：擦得掉那一次的重绘，
        擦不掉树里多出来的那份 —— 截图上就是每行标题和说明糊在一起。
        """
        values = values or {}
        options = options or {}
        #: ⚠ 第 114 轮：CDK 那一格的 placeholder 跟着填没填变（`settings.html:593`），
        #: 要整个 data 才判得出来 —— 塞给每一行（`SettingRow._data`）
        self._data = data if data is not None else {}
        self.title.setText(next((label for key, label in CATEGORIES if key == self.category), self.category))
        #: ⚠ 第 118 轮：这一栏是「关于 Evo」那张卡的时候，标题和那些行都藏起来
        #: （`set_card()` 干的事，`fill()` 每趟都要重做一遍 —— 底下那个清空循环会把
        #: `setVisible(False)` 冲掉：行是 `deleteLater()` 重建的，新行默认可见）
        has_card = getattr(self, "card", None) is not None
        for key in list(self.rows):
            line = self.rows.pop(key)
            self.grid.removeWidget(line)
            line.setParent(None)
            line.deleteLater()
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                continue
        for index, row in enumerate(rows):
            line = SettingRow(self)
            line._data = self._data
            line.set_row(row, values.get(row[0]), options.get(row[0]))
            line.toggled.connect(self.toggled)
            line.pressed.connect(self.pressed)
            # 第 59 轮：不给行高就叠 —— grid 的 spacing 是 0，分给每行 52 px，
            # 而 SettingRow 的 sizeHint 要 67（标题 15 + 间距 2 + 说明 15 + ROW_PAD 上下各 10，
            # 加上 wordWrap 那个 desc 的最小高度），溢出的 15 px 压到下一行头上。
            # 真正的数在 SettingRow.minimumSizeHint 里算，这儿只是把它落到 grid 的行上。
            self.rows[row[0]] = line
            if has_card:
                line.setVisible(False)
        if has_card:
            self.title.setVisible(False)
        # ⚠ 两行动态说明（第 112 轮）：识别栏「屏幕分辨率」照 `settings.html:227`，
        # 数据栏「战绩数据」照 `:320`
        line = self.rows.get("resolution")
        if line is not None:
            desc = _resolution_desc()
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
        #: ⚠ 第 114 轮：这个 `line = self.rows.get("version")` 原来在**更新那一栏**里
        #: （`:613`「当前版本 0.8.7」那一行）。`:326` 关于那一栏也加了一个叫 `version` 的键以后
        #: 这一句把**关于**那一行的行名改成了「版本 0.8.7」（`rows_of()` 那张 KEY_ROW 只认一个栏、
        #: 后写的那句把它顶掉了）—— 行名归行名、说明是 `:652` 那句「版本 0.8.7 · AGPL-3.0 开源许可」，
        #: 说明走 `DYNAMIC_DESC["version"]`，行名保持「版本」。
        #: 更新那一栏那行叫 `check`、下面 `self.rows.get("check")` 那一支管它的说明
        line = self.rows.get("principles")
        if line is not None:
            #: `:654-657` 那三条原则（网页是 `.principles` 那个 `<ul>`，壳里一行三小段）
            line.desc.setVisible(bool(line.desc.text()))
        line = self.rows.get("check")
        if line is not None:
            name = _version_desc()
            line.label.setText(name[0])
            desc = name[1]
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
        line = self.rows.get("channel")
        if line is not None:
            #: ⚠ 第 114 轮：`:589` 那颗文字链「了解 Mirror酱、获取 CDK ↗」
            #: （`<a class="text-link" href="{{ mirrorchyan.PAGE }}" target="_blank">`）。
            #: 网页那边它是**渠道那个 fieldset 下面的一行**、不是说明；壳里 `desc` 那一格
            #: 正好在同一位置，摆进去 + `OpenExternalLinks`（`mirrorchyan.PAGE`）
            try:
                import mirrorchyan

                line.desc.setText(f'<a href="{mirrorchyan.PAGE}">了解 Mirror酱、获取 CDK ↗</a>')
                line.desc.setTextFormat(Qt.TextFormat.RichText)
                line.desc.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction
                                                  | Qt.TextInteractionFlag.LinksAccessibleByMouse)
                line.desc.setOpenExternalLinks(True)
                line.desc.setToolTip(mirrorchyan.PAGE)
                line.desc.setVisible(True)
            except Exception:  # noqa: BLE001
                pass
        line = self.rows.get("cdk")
        if line is not None:
            #: ⚠ 第 114 轮：`:595-600` 那句状态（四种）。`cdk_text()` 那个函数第 112 轮
            #: 就写好了、**只有测试调**（第 56 类：函数在、没人喊）—— 而且它少两种
            #: （`cdk_set` 而没核对过 → 「已填写」；没填 → 「还没填。CDK 只保存在…」），
            #: 也不带「（<时间> 核对）」。真填的时候用 `_cdk_desc()`
            desc = _cdk_desc()
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
            #: `:607` 那颗「清除 CDK」（`{% if cdk_set %}`）—— 第二颗按钮，填了才露
            clear = getattr(line, "second", None)
            if clear is None:
                #: `UPDATE_ROWS` 里 cdk 那一行没写第 6 格（那一格是**静态**的，
                #: 而「清除 CDK」要按填没填露）—— 这一行自己补一颗，跟 `:607` 那个 form 一样
                #: 挂在 `line._slot` 的最右边那一列
                clear = QPushButton("清除 CDK")
                clear.setObjectName("evoGhost")
                clear.setProperty("_evo_hand_cursor", True)
                clear.setCursor(Qt.CursorShape.PointingHandCursor)
                #: ⚠ 这一段在 `SettingsSection.fill()` 里（不是 `SettingRow.set_row()`）——
                #: `self` 是**那一栏**，键在 `line.key` 上（第一版写 `self.key` 当场
                #: `AttributeError: 'SettingsSection' object has no attribute 'key'`）
                clear.clicked.connect(
                    lambda _c=False, key=line.key: line.pressed.emit(f"{key}@清除"))
                line._slot.addWidget(clear)  #: `_slot` 是 QBoxLayout，不是 QGridLayout
                line.second = clear
            try:
                import mirrorchyan

                clear.setVisible(mirrorchyan.cdk() is not None)
            except Exception:  # noqa: BLE001
                pass
        line = self.rows.get("check")
        if line is not None and self.category == "update":
            #: ⚠ 第 114 轮：`_update.html:105` 那个 `status` 宏 + `:129` 那个 `actions` 宏。
            #: 「当前版本」那一行下面那句 + 右边那几颗**跟着 phase 变**：
            #: 正在下载 / 正在解压 / 要 CDK / 没下载成功 / 已下载好 / 正在安装。
            #: 壳里以前那一行永远是「检查更新」一颗 —— `updater.state()` 全仓库没人问
            #: （横幅那一支挂在 `qt_app._build_update()`，这一支是设置页那份）
            import qt_update

            got = qt_update.current()
            text, bad = qt_update.status_lines(got)
            line.desc.setText(text)
            line.desc.setVisible(bool(text))
            if bad:
                colors = qt_theme.colors(self._theme)
                line.desc.setStyleSheet(f"color: {colors['bad']}")
            else:
                line.desc.setStyleSheet("")
            #: `actions` 那几颗：挂在第二颗的位置上（跟「清除 CDK」一个路子）
            slot = getattr(line, "second", None)
            for key, label, _primary in qt_update.settings_plan(got):
                if slot is None:
                    slot = QPushButton(label)
                    slot.setObjectName("evoGhost")
                    slot.setProperty("_evo_hand_cursor", True)
                    slot.setCursor(Qt.CursorShape.PointingHandCursor)
                    slot.clicked.connect(
                        lambda _c=False, which=key: line.pressed.emit(f"update@{which}"))
                    line._slot.addWidget(slot)  #: `_slot` 是 QBoxLayout
                    line.second = slot
                slot.setText(label)
                slot.setVisible(True)
                break
            if slot is not None and not qt_update.settings_plan(got):
                slot.setVisible(False)
        line = self.rows.get("update_coming")
        if line is not None:
            #: `:647` 那句（`<p class="setting-desc coming">`）
            text = "每局结束后的通知、性能模式等功能还在开发中，做好后会出现在这里。"
            line.widget.setText(text)
        #: ⚠ 第 114 轮补五处（`autostart` / `move` / `keep_shots` / `telemetry` / `language`）。
        #: 这五行的说明在网页那边**都是跟着状态变的**，壳里以前一律是表里写死的那一句：
        #: - `:59-63` 自启那四种状态（`autostart_note()` 第 12 轮就写好了、零消费者）
        #: - `:335` / `:337` 数据位置那两句
        #: - `:410-412` 截图留不留（用源码跑的时候开关是死的，说明也换一句）
        #: - `:475` 匿名统计关着的时候多一行「已关闭：不发送任何数据」
        #: - `:255` 语言那几个没做好的档（「X、Y 还没做好，做好以后就能选」）
        line = self.rows.get("autostart")
        if line is not None:
            note = autostart_note((self._data.get("general") or {}).get("autostart"))
            line.desc.setText(note)
            line.desc.setVisible(bool(note))
        line = self.rows.get("move")
        if line is not None:
            first, second = move_desc(self._data)
            #: 网页是**两个** `<p class="setting-desc">`（`:335` 一句、`:337` 一句），
            #: 壳里那一格塞得下两行 → 中间一个换行
            line.desc.setText(f"{first}\n{second}")
            line.desc.setVisible(True)
        line = self.rows.get("keep_shots")
        if line is not None:
            try:
                import screenshots

                locked = screenshots.in_project()
            except Exception:  # noqa: BLE001  读不出来按没锁算
                locked = False
            text = KEEP_SHOTS_LOCKED if locked else KEEP_SHOTS_OPEN
            line.desc.setText(text)
            line.desc.setVisible(bool(text))
            #: `:407` 那个 `{% if not shots_locked %}`：用源码跑的时候开关和删除按钮都不能用
            switch = getattr(line, "widget", None)
            if locked and switch is not None:
                #: ⚠ 第 120 轮 `:418-422`：`{% set keep_on = keep_shots or shots_locked %}` ——
                #: 用源码运行时那颗开关**显示在开那一档**（`.switch-state` 写「已开启」）再 `disabled`。
                #: 壳里以前只 `setEnabled(False)`，库里 `keep_shots` 关着的时候画成关的那一档，
                #: 跟上面那句「用源码运行时总是保留全部」对不上
                if hasattr(switch, "set_on"):
                    switch.set_on(True)
                switch.setEnabled(False)
        line = self.rows.get("telemetry")
        if line is not None:
            #: `:474` + `:475` 两句（关着的时候多一行「已关闭：不发送任何数据」）
            on = bool((self._data.get("stats") if isinstance(self._data.get("stats"), bool) else True))
            line.desc.setText(STATS_OFF if not on else line.desc.text())
            line.desc.setVisible(True)
        line = self.rows.get("language")
        if line is not None:
            pending = str((self._data.get("recog") or {}).get("pending") or "")
            if pending:
                line.desc.setText(LANG_PENDING.format(pending))
                line.desc.setVisible(True)
        line = self.rows.get("follow_notify")
        if line is not None:
            desc = _follow_desc()
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
        line = self.rows.get("proxy_url")
        if line is not None:
            desc = _proxy_desc()
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
        #: ⚠ 第 114 轮：三声那一族（`settings.html:179-216`）—— 名字、`when` 那句说明、
        #: 有没有自己的文件、最后那句 `sound-note`，全照 `sound_cues()` 填。
        #: 声音包不是「自己的文件」的时候「选择文件…」「恢复默认」和那句 note 都藏起来
        if self.category == "sounds":
            import sounds as _sounds

            cues = sound_cues()
            #: ⚠ `own` 读**存着的那个包**，不读下拉当前那一项 —— 这块在 `fill()` 尾巴上，
            #: 而 `set_row` 刚把三颗按钮全 addWidget 进去（都是露的），露不露在这儿定。
            #: 下拉当前项在「第一次填」的时候还没被 `setCurrentIndex` 过（`values` 里是 `None`）
            own = str(_sounds.pack()) == _sounds.CUSTOM
            for key, label, when, one_file in cues:
                line = self.rows.get("cue_" + key)
                if line is None:
                    continue
                line.label.setText(label)
                #: `:181-183` 那两行 `setting-desc`：什么时候响 + （自己的文件那一档）
                #: 「你的文件：<名字>（N 秒）」/「还没选文件，响的是默认的<默认包名>」
                text = when
                if own:
                    default_name = next((one["name"] for one in _sounds.packs()
                                         if one["key"] == _sounds.DEFAULT_PACK), "声音")
                    if one_file:
                        got = f"你的文件：{one_file.get('file') or ''}"
                        secs = one_file.get("seconds")
                        if secs:
                            got += f"（{float(secs):.1f} 秒）"
                        text = f"{when}{got}" if when else got
                    else:
                        text = f"{when}还没选文件，响的是默认的{default_name}" if when \
                            else f"还没选文件，响的是默认的{default_name}"
                line.desc.setText(text)
                line.desc.setVisible(bool(text))
                pick = getattr(line, "pick", None)
                clear = getattr(line, "clear", None)
                if pick is not None:
                    pick.setVisible(own)
                if clear is not None:
                    clear.setVisible(own and bool(one_file))
            note = self.rows.get("sound_note")
            if note is not None:
                try:
                    import sounds as _s

                    limit = _s.MAX_SECONDS
                except Exception:  # noqa: BLE001
                    limit = 10
                text = (f"支持 MP3、WAV、M4A 等常见格式，每段最长 {limit} 秒。"
                        f"Evo 会转成 WAV 存在数据文件夹里，原来的文件不动。")
                note.widget.setText(text)
                note.widget.setVisible(own)
                note.setVisible(own)
        line = self.rows.get("folder")
        if line is not None and line.key == "folder" and self.category in ("data", "video"):
            desc = _data_desc() if self.category == "data" else ""
            line.desc.setText(desc)
            line.desc.setVisible(bool(desc))
        #: 「截图」那一行（第 114 轮，`settings.html:391-396`）：名字下头先是
        #: `{{ usage_desc(None) }}`（共 N 张 · X GB / 正在统计…），再下头一行 `.setting-path`
        #: 那个截图目录。`ShotsBlock` 挂上来以后那句归它，这儿就不重复写了
        line = self.rows.get("captures")
        if line is not None and self.category == "data":
            from paths import CAPTURES_DIR

            folder = Path(CAPTURES_DIR) / "live"
            block = getattr(self, "_shots", None)
            if block is not None:
                #: ⚠ 第 119 轮：块挂上来的时候这儿原来是 `""`，往下 `setText(desc or str(folder))`
                #: 于是**那一行自己画一遍截图目录** —— 下面那一块又画一遍（`.setting-path` 那份），
                #: 抓图上两行一样的路径上下叠着。网页那边路径是那一行的 `.setting-path`，
                #: 壳里 usage 块画的也是路径（`:396`）—— 二选一，选块那一份，行上这句空着
                line.desc.setText("")
                line.desc.setVisible(False)
                self.restack()
                return self
            else:
                import qt_shots

                #: `SettingsSection` 身上没有 `_conn`（第 114 轮第一版写 `self._conn`
                #: 直接 AttributeError），`collect()` 走自己的 `_shell_db()`。
                #: ⚠ 第 118 轮：`collect()` 原来拿 `panel_common.db()` —— 那是 **Flask 那一支**
                #: （`panel_common.py:110`，`if "db" not in g`），壳里没有请求上下文，
                #: 整段被 `except` 吃掉回 `{"error": …}`，这一行永远是空说明
                #: （`tools/qt_flask.py`：壳里踩 Flask 的地方 1 处 → **0 处**）
                desc = qt_shots.usage_desc(qt_shots.collect())
            line.desc.setText(desc or str(folder))
            line.desc.setVisible(bool(desc or folder))
        self.restack()
        return self

    #: 行外面挂了块、**那一行整行收掉**的（网页那边那一行就是块本身）。默认只收右边那颗控件
    TAKEN_ROWS = ("seasons",)

    def _extras(self):
        """`extras` 补成四档 `(控件, 键, 偏移, 留不留那一行自己的控件)`（第 119 轮）。

        `keep_control` 那一档是后来加的，老调用（`qt_notices_small.attach_season`、
        `qt_shots.attach_block` 的 `clean` 那一块）只给三个 —— 在这儿补齐，省得四处 `len()`。"""
        out = []
        for one in self.extras:
            items = list(one) + [False] * (4 - len(one))
            out.append(tuple(items[:4]))
        return out

    def _hide_taken(self):
        """行外面挂了块进来的那一行，**它自己那颗按钮收掉**（第 112 轮）。

        `clean_shots` 那一行原来 `kind="button"` → 右边一个「删除已识别完的截图」文字按钮，
        下面那块 `ShotsBlock` 里还有一颗「删除截图」（带确认框、没得删时是灰的）——
        抓图上右边**上下两颗**。「删除截图」那颗才是网页那一颗
        （`settings.html:431-436`：那一行是 `.setting`，左边 `.setting-text`、右边 `<form>` 里
        `clean_button`）。⚠ 放在 `fill()` 末尾而不是 `attach_block()` 里：`fill()` 每次重填
        都 `deleteLater()` 掉旧行重建，藏在 `attach_block` 里的那一次几秒就没了。

        **第 119 轮反了一半**：`captures`（截图）那一行挂 `keep_control=True` —— 网页那边那一行
        右边**本来就有**一颗「打开文件夹」（`settings.html:400`，POST `data.open_folder?which=captures`）；
        以前 `_hide_taken()` 把它收掉、`qt_shots` 的 usage 块里再自带一颗，抓图上两颗一模一样。
        现在那一行留着自己那颗（`_press_captures` 接的），块里只画「共 N 张」和路径。
        `clean_shots` 那一支不动：网页那一行右边是 `<form>` 里的 `clean_button`，那颗带确认框"""
        for widget, row_key, _offset, _keep in self._extras():
            line = self.rows.get(row_key)
            if line is None:
                continue
            if str(row_key) in self.TAKEN_ROWS:
                # ⚠ **整行收掉**（第 112 轮）：网页那边那一行**就是那一块** ——
                # `settings.html:309` 那句 `import_box(...)` 直接顶在截屏方式那个 form 后面，
                # 壳里却是「seasons 那一行（名字 + 说明 + 一颗按钮）+ 下面挂上来的 SeasonImport
                # 那一整块」，抓图上**两行一样的名字上下叠着**（第 82 轮 `attach_season` 那一支）。
                # `clean_shots` 不一样：网页那一行有名字有说明、只有右边那颗按钮归块 → 只收控件
                line.hide()
                continue
            control = getattr(line, "widget", None)
            if control is not None and not _keep:
                control.hide()
        return self

    def add_under(self, widget, row_key, offset=1, keep_control=False):
        """行**外面**挂一块进来（第 84 轮）。

        `qt_shots.attach_block` 那个截图块、`qt_notices_small.attach_season` 那个录入赛季块都是
        自己 `grid.addWidget(box, indexOf(那一行) + 1, 0)` 塞进来的 —— **那一格已经被下一行占了**：
        `clean_shots` 是第 5 行、+1 = 6 正好是 `clear` 那一行，两块叠在同一个格子一起画
        （截图上「共 0 张 · 0 B」「清空全部数据」跟上一行的说明糊在一起）。
        现在只记「挂在哪个键下面」，位置由 `restack()` 统一排（那一行自己那颗按钮也在这里收掉，见
        `_hide_taken()` —— `fill()` 每次重填都 `deleteLater()` 掉旧行重建，只藏在 `fill()` 里
        或者只藏在 `attach_block()` 里都会丢）。

        `keep_control=True`（第 119 轮）：那一行**自己那颗控件留着** —— `captures` 就是这种，
        网页那边「打开文件夹」在行里（`settings.html:400`），不在块里"""
        self.extras.append((widget, str(row_key), int(offset), bool(keep_control)))
        self.restack()
        return widget

    def row_height(self, row):
        """这一行要占多高（`restack()` 用；第 120 轮）。

        ⚠ 说明那格折行开回来了（第 59 轮关的，见 `SettingRow.__init__` 那段），可
        `QLabel.sizeHint()` 在**没 show 过**的时候只报一行高 —— 第二行就压在下一行头上，
        第 59 轮那个坑。所以折行的时候按 `heightForWidth(这一行现在的宽)` 现算一遍：
        宽度和高度都取不到的时候退回 `minimumSizeHint()`（原来那一支）。"""
        height = row.minimumSizeHint().height()
        desc = getattr(row, "desc", None)
        if desc is None or not desc.wordWrap():
            return height
        #: ⚠ 宽度取不到（刚 `fill()` 完、还没 show 过）就按这一列的实宽算 ——
        #: `row.width()` 那时候是 100 上下，拿它算出来五行的、行高翻三倍（第 120 轮抓图量的）。
        #: 480 是三列骨架那一搬之后这一列里说明那一格的实际宽度（`heightForWidth` 480 → 两行）
        width = 480
        for candidate in (desc.width(), row.width()):
            if candidate > 200:
                width = candidate
                break
        try:
            extra = desc.heightForWidth(width)
        except Exception:  # noqa: BLE001  没字体度量（offscreen 头一趟）：退回原来那一支
            return height
        label = getattr(row, "label", None)
        top = label.sizeHint().height() if label is not None else 0
        #: ⚠ 第 130 轮：快捷键那一行下面 `#open-hotkey-env` 那句（`settings.html:58-62`）露出来的
        #: 时候要**加在 max 外面** —— 加在里面的时候被 `minimumSizeHint()` 那一档（75）压住，
        #: 露不露都是 75（第 130 轮那条钉抓的）
        note_extra = 0
        note = getattr(row, "env_note", None)
        if note is not None and note.isVisible() and note.wordWrap():
            try:
                note_extra = max(1, note.heightForWidth(width)) + 2
            except Exception:  # noqa: BLE001  没字体度量：算它一行
                note_extra = max(1, note.sizeHint().height()) + 2
        return max(height, extra + top) + note_extra

    def restack(self):
        """行 + 行外面那些块按顺序摆一遍（挂在哪一行下面就跟在哪一行后面）。

        ⚠ 上一版用 `grid.getItemPosition(i)` 记位置再放回去 —— 那个 API 返回的是**格子序号**
        对应的位置，越界会夹到最后一行，于是录入赛季那块跟 seasons 那一行重叠。"""
        #: 「整行收掉」那一族（`TAKEN_ROWS`）**不进 plan** —— 网页那边那一行就是块本身。
        #: 只 `hide()` 的话 grid 那一行的高度还留着（抓图上截屏方式和录入赛季那块之间
        #: 空出 100 px），所以在这儿就跳过
        taken = {str(one[1]) for one in self._extras()}
        plan = []
        for key in self.rows:
            if str(key) in self.TAKEN_ROWS and str(key) in taken:
                continue
            plan.append((True, key))
            for widget, row_key, _offset, _keep in self._extras():
                if row_key == key:
                    plan.append((False, widget))
        taken = {id(widget) for is_row, widget in plan if not is_row}
        for widget, _row_key, _offset, _keep in self._extras():
            if id(widget) not in taken:
                plan.append((False, widget))
        for index, (is_row, item) in enumerate(plan):
            widget = self.rows[item] if is_row else item
            self.grid.addWidget(widget, index, 0)
            if is_row:
                self.grid.setRowMinimumHeight(index, self.row_height(widget))
        self._hide_taken()
        return self

    def set_card(self, widget):
        """整栏换成**一张卡**（`settings.html:650` 那个 `<aside class="card about-card">`）。

        卡插在标题下面（原来那些 `SettingRow` 全藏起来）。⚠ 行**不删**：`rows_of("about")` /
        `KEY_ROW` / `SettingsPage.row("about", "cdk")` / 测试里 `page.section("about").rows`
        都还认它们，`fill()` 一趟一趟重画也不会把卡冲掉。"""
        self.card = widget
        box = self.layout()
        #: 标题是第 0 个（`__init__` 里 `box.addWidget(self.title)`），插在第 1 个
        box.insertWidget(1, widget)
        for line in self.rows.values():
            line.setVisible(False)
        self.title.setVisible(False)
        return widget

    def add_bottom(self, widget):
        """底部挂一块（那个 `addStretch(1)` 之前）。第 81 轮用来挂鸣谢卡片。"""
        self.bottom = widget
        box = self.layout()
        box.insertWidget(box.count() - 1, widget)
        return widget

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for line in self.rows.values():
            # ⚠ 第 113 轮：录像栏里那个小标题（`evoSubHead`）是个光 `QLabel`、没有 `apply_theme()`
            # —— 挨个行调的那一支会 AttributeError（录像栏那一支自己修过，这一支是壳那一层）
            if hasattr(line, "apply_theme"):
                line.apply_theme()
        if getattr(self, "bottom", None) is not None:
            self.bottom.apply_theme()


def open_url(url):
    """交给系统浏览器（网页那边是 `<a target="_blank">`）。没地址就不动。"""
    text = str(url or "").strip()
    if text:
        import os
        os.startfile(text)


_AVATAR_PIXMAPS = {}


def avatar_pixmap(avatar, size):
    """`panel/static/avatars/<login>.png` 缩成 size 的圆头像（缓存按 `(路径, size)`）。

    `panel_settings.github_avatar` 给的是 `avatars/<login>.png` 那条相对路径，
    拼的时候走 `PANEL_DIR / "static"` —— 和 `panel_common.load_legend_icons` 同一个坑：
    `LEGEND_ICONS` 那些值也是相对 `panel/static/` 的，拼 `PANEL_DIR / rel` 会丢一层 `static`。
    """
    rel = str(avatar or "").strip()
    if not rel:
        return None
    key = (rel, int(size))
    shot = _AVATAR_PIXMAPS.get(key)
    if shot is None:
        from PySide6.QtCore import QRect, QRectF, Qt
        from PySide6.QtGui import QPainter, QPainterPath, QPixmap

        path = panel_common.PANEL_DIR / "static" / rel
        source = QPixmap(str(path))
        if source.isNull() or source.width() < 1:
            return None
        shot = QPixmap(int(size) * 2, int(size) * 2)
        shot.setDevicePixelRatio(2)
        shot.fill(Qt.GlobalColor.transparent)
        painter = QPainter(shot)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        # 圆形裁剪（网页那边是 border-radius: 50%）
        clip = QPainterPath()
        # ⚠ `drawPixmap` 只有 QPoint / QRect 那两个重载，**没有 QRectF 的**（第 6 次踩）
        box = QRect(0, 0, size * 2, size * 2)
        clip.addEllipse(QRectF(box))
        painter.setClipPath(clip)
        painter.drawPixmap(box, source)
        painter.end()
        if len(_AVATAR_PIXMAPS) < 60:
            _AVATAR_PIXMAPS[key] = shot
    return shot


class CreditAvatar(_Themed, QWidget):
    """`credit_avatar(src, name, size)`：圆头像，没有那张图时画名字第一个字。

    网页那边没图是 `<span class="credit-av credit-av-letter">`（`settings.html:703-705`）。
    """

    def __init__(self, parent=None, avatar="", name="", size=28):
        QWidget.__init__(self, parent)
        self._avatar = str(avatar or "")
        self._name = str(name or "")
        self._size = int(size)
        self.setFixedSize(self._size, self._size)

    def letter(self):
        return self._name[:1]

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QPainter

        colors = self.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        shot = avatar_pixmap(self._avatar, self._size)
        if shot is not None and not shot.isNull():
            painter.drawPixmap(0, 0, self.width(), self.height(), shot)
            painter.end()
            return
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["border"]))
        painter.drawEllipse(rect)
        font = QFont(painter.font())
        font.setPixelSize(max(9, int(self._size * 0.44)))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor(colors["muted"])))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.letter())
        painter.end()

    def apply_theme(self):
        self.update()
        return self


class CreditRow(_Themed, QWidget):
    """排行榜一行（`.contrib-row`）：名次 · 头像 28 · 名字 · PR 数。前三名胜旗、银、铜。

    整行点一下用系统浏览器打开那个人的 GitHub 主页（网页那边是 `<a target="_blank">`）。
    """

    MEDALS = {1: "#c8a05a", 2: "#a8b0bc", 3: "#7b8492"}

    def __init__(self, parent=None, rank=1, person=None, on_open=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoCreditRow")
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._one = dict(person or {})
        self._rank = int(rank)
        self._on_open = on_open
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 3, 4, 3)
        box.setSpacing(8)
        self.mark = QLabel(str(self._rank))
        self.mark.setObjectName("evoCreditRank")
        self.mark.setFixedWidth(16)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.mark)
        self.face = CreditAvatar(self, self._one.get("avatar"), self._one.get("login") or "", 28)
        box.addWidget(self.face)
        self.name = QLabel(self._one.get("login") or "")
        self.name.setObjectName("evoCreditName")
        self.name.setMinimumWidth(0)
        box.addWidget(self.name, 1)
        self.count = QLabel(f"{self._one.get('merged') or 0} PR")
        self.count.setObjectName("evoCreditCount")
        box.addWidget(self.count)
        self.setToolTip(f"第 {self._rank} 名 {self._one.get('login') or ''}，"
                        f"合并了 {self._one.get('merged') or 0} 个 PR")
        self.setAccessibleName(f"第 {self._rank} 名 {self._one.get('login') or ''}")
        self.setAccessibleDescription(self.toolTip())
        self._hover = False

    def url(self):
        return self._one.get("url") or ""

    def open(self):
        self._on_open(self.url()) if self._on_open else open_url(self.url())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open()
            return
        QWidget.keyPressEvent(self, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.open()
            return
        QWidget.mousePressEvent(self, event)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter, QPen

        painter = QPainter(self)
        if self._hover:
            painter.setPen(QPen(QColor(self.colors()["border"])))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 6, 6)
        painter.end()

    def apply_theme(self):
        colors = self.colors()
        medal = self.MEDALS.get(self._rank)
        self.mark.setStyleSheet(f"color: {medal or colors['muted']}; font-size: 12px; font-weight: 600;")
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.face.apply_theme()
        return self


def static_pixmap(rel, width=None, height=None):
    """`panel/static/` 里那张图（派圈小程序码、微信收款码这些）。"""
    from PySide6.QtGui import QPixmap

    path = panel_common.PANEL_DIR / "static" / str(rel).strip("/")
    if not path.is_file():
        return None
    shot = QPixmap(str(path))
    if shot.isNull() or shot.width() < 1:
        return None
    if width and height:
        shot = shot.scaled(int(width), int(height),
                           Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    return shot


def _open_url(row, url):
    """官方合作那行点一下：交给系统浏览器。"""
    import qt_overview

    qt_overview.open_browser(url)


def _win10_border():
    """Windows 10 上「只抓窗口」有没有那圈系统画的黄框（`recorder.window_capture_has_border()`）。

    ⚠ 读不出来当有 —— 网页那边也是问一句，问不出来就不拦（`capture_method_setting` 那句
    `recorder.window_capture_has_border()` 直接抛就 500）。壳里读不出来就当「有」，
    于是玩家最多被拦一次、按第二下照样存（黄框判断第二次会再问一遍）。
    """
    import recorder

    try:
        return bool(recorder.window_capture_has_border())
    except Exception:  # noqa: BLE001 —— 读不出来不拦
        return False


def _press_link(row, event):
    if event.button() == Qt.MouseButton.LeftButton:
        row._open()
        return
    QWidget.mousePressEvent(row, event)


def _press_key(row, event):
    """官方合作那行的 Enter / Space（`.partner-link` 是个 `<a>`，键盘天然能进）。"""
    if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
        row._open()
        return
    QWidget.keyPressEvent(row, event)


class ImageDialog(_Themed, QDialog):
    """`base.html:335` 那个 `partner-dialog` / `settings.html:828` 那个收款码弹窗：
    标题 + 一张白底的码（扫码要白底，深色主题也一样）+ 一行说明 + 关闭。

    ⚠ 第 81 轮补的：`static/partner/paiquan.png`（78 KB 的小程序码）和
    `static/support/wechat-pay.jpg`（114 KB 的收款码）壳里**一张都没调过** ——
    「支持我」那颗按钮当时是拿 `FEEDBACK_URL` 凑的，点了开浏览器进 QQ 群页面。
    """
    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽

    def __init__(self, parent=None, kicker="", title="", image="", desc="", size=(220, 220),
                 on_partner=None, alt=""):
        QDialog.__init__(self, parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._image = str(image or "")
        self._size = size
        self._on_partner = on_partner
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.kicker = QLabel(kicker)
        self.kicker.setObjectName("evoDialogKicker")
        box.addWidget(self.kicker)
        self.kicker.setVisible(bool(kicker))
        self.title = QLabel(title)
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 361 轮复查：`settings.html:838/:848` h-support tabindex="-1" autofocus
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.face = QLabel()
        self.face.setObjectName("evoDialogQR")
        self.face.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.face.setFixedSize(int(size[0]), int(size[1]))
        #: ⚠ 第 119 轮：`base.html:339` 那个 `<img … alt="派圈助手的小程序码">` ——
        #: 网页靠 `alt` 给读屏念，壳里那张 `QLabel` 以前什么名都没有（第 56/114 类）
        #: `alt` 有就用 `alt`（`base.html:339` 那个 `<img alt=…>`），没有回落到标题。
        #: ⚠ 只动 `accessibleName`：`accessibleDescription` 归「图片加载成功 / 不在」那一路
        self.face.setAccessibleName(str(alt) or str(title or ""))
        box.addWidget(self.face, 0, Qt.AlignmentFlag.AlignHCenter)
        self.desc = QLabel(desc)
        self.desc.setObjectName("evoDialogDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        self.desc.setVisible(bool(desc))
        if on_partner is not None:
            self.partner_btn = QPushButton("派圈助手")
            self.partner_btn.setObjectName("evoDialogPartner")
            #: ⚠ 第 346 轮复查：`overview.html:24` data-partner-open `aria-haspopup="dialog"`
            #: ——网页读屏念「弹出对话框」（Evo 官方合作小程序按钮）。壳里 partner_btn
            #: 补 accessibleDescription（haspopup 等价，279-284 已收，这条是复查）
            self.partner_btn.setAccessibleDescription("弹出派圈助手小程序码")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.partner_btn.setProperty("_evo_hand_cursor", True)
            self.partner_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.partner_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.partner_btn.clicked.connect(lambda: on_partner(self))
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.partner_btn)
            box.addLayout(row)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("evoDialogClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_btn.clicked.connect(self.close)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        row2.addWidget(self.close_btn)
        box.addLayout(row2)
        self.reload_image()

    def reload_image(self):
        shot = static_pixmap(self._image, self._size[0], self._size[1])
        if shot is None:
            self.face.setText("（没有这张图）")
            self.face.setAccessibleDescription("图片文件不在")
            return None
        self.face.setPixmap(shot)
        self.face.setAccessibleName(self.title.text() or "码")
        self.face.setAccessibleDescription(self._image)
        return shot

    def apply_theme(self):
        colors = self.colors()
        self.setWindowTitle(self.title.text() or "Evo")
        self.kicker.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


class LogDialog(_Themed, QDialog):
    """「发送日志」/「导出日志文件」那个弹窗（`settings.html:839-885`）。

    网页是**一个** `<dialog id="send-logs">` 里面五个 `data-logs-step` 换着露
    （ask / busy / done / fail / saved），导出日志文件复用同一个弹窗
    （`:837` 那句注释写着）。壳里以前只有一颗按钮直接 `send_logs.send("")` ——
    备注那个 textarea、会发送 / 不发送那两行、「只想保存到本地」那句说明、
    发出去以后的短码那一屏（还有「复制」）、没发出去那一屏（「再试一次」/
    「导出日志文件」）**四样全丢**。

    五屏做成一个 `QStackedWidget`，`show_step("ask")` 换。按钮那三颗照模板：
    ask 是「取消 / 发送」，done 只有「关闭」，fail 是「关闭 / 再试一次 / 导出日志文件」，
    saved 只有「关闭」。"""

    DIALOG_WIDTH = 460

    def __init__(self, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("发送日志")
        self.note_text = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.title = QLabel("发送日志")
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 361 轮复查：`settings.html:869` h-send-logs tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.stack = QStackedWidget()
        self.stack.setObjectName("evoStack")
        box.addWidget(self.stack, 1)
        self.steps = {}
        for key in ("ask", "busy", "done", "fail", "saved"):
            page = QWidget()
            page.setObjectName("evoLogsStep")
            stack = QVBoxLayout(page)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(8)
            self.stack.addWidget(page)
            self.steps[key] = (page, stack)
        self._build_ask()
        self._build_busy()
        self._build_done()
        self._build_fail()
        self._build_saved()
        self.show_step("ask")
        self.apply_theme()

    # ---- 五屏 ----
    def _say(self, key, text, name=None, muted=False):
        page, stack = self.steps[key]
        label = QLabel(text)
        label.setObjectName(name or "evoDialogDesc")
        if muted:
            label.setProperty("muted", True)
        label.setWordWrap(True)
        stack.addWidget(label)
        return label

    def _build_ask(self):
        ask = logs_steps()["ask"]
        self._say("ask", ask[0])
        #: `:844-846` 那两行「会发送 / 不发送」
        for name, text in ask[1]:
            row = QHBoxLayout()
            row.setSpacing(6)
            left = QLabel(name)
            left.setObjectName("evoLoFieldName")
            left.setProperty("muted", True)
            row.addWidget(left)
            right = QLabel(text)
            right.setObjectName("evoDialogDesc")
            right.setProperty("muted", True)
            right.setWordWrap(True)
            row.addWidget(right, 1)
            page, stack = self.steps["ask"]
            stack.addLayout(row)
        self._say("ask", ask[2], muted=True)
        #: `:849-850` 那个 label + textarea（`rows="3" maxlength="2000"`）
        head = QLabel(ask[3])
        head.setObjectName("evoLoFieldName")
        page, stack = self.steps["ask"]
        stack.addWidget(head)
        self.note = QPlainTextEdit()
        self.note.setObjectName("evoLogsNote")
        self.note.setPlaceholderText(ask[4])
        self.note.setFixedHeight(64)
        self.note.setPlainText("")
        stack.addWidget(self.note)
        self.ask_actions = self._buttons("ask", (("取消", "cancel", False), ("发送", "send", True)))

    def _build_busy(self):
        #: `:857`（网页那个转圈是个 `<span class="logs-spinner">`，壳里就是一句话）
        self.busy = self._say("busy", logs_steps()["busy"])

    def _build_done(self):
        self.done_text = self._say("done", logs_steps()["done"])
        row = QHBoxLayout()
        self.code = QLabel("")
        self.code.setObjectName("evoLoCode")
        row.addWidget(self.code)
        self.copy_btn = QPushButton(LOGS_COPY)
        self.copy_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.copy_btn.setProperty("_evo_hand_cursor", True)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        page, stack = self.steps["done"]
        stack.addLayout(row)
        self._buttons("done", (("关闭", "close", False),))

    def _build_fail(self):
        self.fail_text = self._say("fail", "")
        #: `:871-875` 那三颗（`logs-error` 是 role="alert" 那一行）
        self._buttons("fail", (("关闭", "close", False), (LOGS_RETRY, "send", False),
                               ("导出日志文件", "save", True)))

    def _build_saved(self):
        self.saved_text = self._say("saved", LOGS_SAVED)
        #: `:881`「已经在资源管理器里选中了它…」
        self.saved_tail = self._say("saved", LOGS_SAVED_TAIL, muted=True)
        self._buttons("saved", (("关闭", "close", False),))

    def _buttons(self, key, spec):
        """那一屏底下那一排（`dialog-actions`）。"""
        page, stack = self.steps[key]
        row = QHBoxLayout()
        row.addStretch(1)
        out = []
        for text, value, primary in spec:
            button = QPushButton(text)
            button.setObjectName("evoDialogNext" if primary else "evoDialogClose")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.clicked.connect(lambda _c=False, v=value: self._press(v))
            row.addWidget(button)
            out.append(button)
        stack.addLayout(row)
        return out

    # ---- 换屏 + 那四颗 ----
    def show_step(self, key):
        self.stack.setCurrentWidget(self.steps.get(key, self.steps["ask"])[0])
        return key

    def _copy(self):
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.code.text())
        return self.code.text()

    def _press(self, value):
        if value == "cancel":
            self.close()
        elif value == "close":
            self.close()
        elif value == "send":
            self.send()
        elif value == "save":
            self.save()
        return value

    def note_value(self):
        return self.note.toPlainText().strip()

    def ask(self, note=""):
        """回到 ask 那一屏（`note` 预填，网页那边每次开都是空的）。"""
        self.note.setPlainText(note or "")
        self.show_step("ask")
        return "ask"

    def send(self):
        """`:853` 那颗「发送」：busy → done / fail（`:857-875`）。"""
        import send_logs

        self.note_text = self.note_value()
        self.title.setText("发送日志")
        self.show_step("busy")
        result = send_logs.send(self.note_text)
        if result.get("ok"):
            self.code.setText(str(result.get("code") or ""))
            self.show_step("done")
        else:
            self.fail_text.setText(str(result.get("error") or "没发出去。"))
            self.show_step("fail")
        return result

    def save(self):
        """`:874` 那颗「导出日志文件」：saved 那一屏（`:880-881`，还带 reveal）。"""
        import send_logs

        self.note_text = self.note_value()
        self.title.setText("导出日志文件")
        self.show_step("busy")
        result = send_logs.save(self.note_text)
        if result.get("ok"):
            path = str(result.get("path") or "")
            self.saved_text.setText(f"{LOGS_SAVED}{path}")
            try:
                send_logs.reveal(result.get("path"))
            except Exception:  # noqa: BLE001  资源管理器打不开不影响导出
                pass
            self.show_step("saved")
        else:
            self.fail_text.setText(str(result.get("error") or "存不了。"))
            self.show_step("fail")
        return result

    def apply_theme(self):
        colors = self.colors()
        for label in (self.title, self.done_text, self.fail_text, self.saved_text):
            label.setStyleSheet(f"color: {colors['text']};")


class MirrorNoticeDialog(_Themed, QDialog):
    """`:797-804` 那个 `<dialog id="mirror-notice" aria-label="国内渠道（Mirror酱）">`。

    2026-11-04 用户写的原文两段（`settings.html:800-801`），`aria-describedby` 就是那两段。
    `settings.js:66-78`：点「国内渠道」那个单选时弹；「不再提示」POST 给
    `updates.mirror_notice_off`、记 `mirrorchyan.NOTICE_KEY`（`mirrorchyan.py:55`），以后不再弹。

    ⚠ 爹给 `self.window()`（铁律 3：弹窗别弹在子控件里，`qt_dead` 逐颗按会卡死），
    `exec()` 只发生在 `SettingsPage._mirror_notice()` 里 —— `_mirror_notice_dialog()`
    **只建不弹**，测试和探针按铁律 2 只看控件。"""

    asked_never = Signal()

    def __init__(self, parent=None):
        QDialog.__init__(self, parent)
        self.setObjectName("evoMirrorNotice")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle(MIRROR_ARIA)
        self.setAccessibleName(MIRROR_ARIA)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.title = QLabel(MIRROR_ARIA)
        self.title.setObjectName("evoDialogTitle")
        box.addWidget(self.title)
        #: `:800` `#mirror-notice-1`
        self.text_1 = QLabel(MIRROR_TEXT_1)
        self.text_1.setObjectName("evoDialogDesc")
        self.text_1.setWordWrap(True)
        box.addWidget(self.text_1)
        #: `:801` `#mirror-notice-2`（`aria-describedby` 第二片）
        self.text_2 = QLabel(MIRROR_TEXT_2)
        self.text_2.setObjectName("evoDialogDesc")
        self.text_2.setWordWrap(True)
        self.text_2.setProperty("muted", True)
        box.addWidget(self.text_2)
        row = QHBoxLayout()
        row.addStretch(1)
        #: `:803` 那颗 `btn-text`
        self.never_btn = QPushButton(MIRROR_NEVER)
        self.never_btn.setObjectName("evoDialogClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.never_btn.setProperty("_evo_hand_cursor", True)
        self.never_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.never_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.never_btn.clicked.connect(self._never)
        row.addWidget(self.never_btn)
        #: `:804` 那颗 `btn`（`autofocus`）
        self.close_btn = QPushButton(MIRROR_CLOSE)
        self.close_btn.setObjectName("evoDialogNext")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_btn.clicked.connect(self.close)
        row.addWidget(self.close_btn)
        box.addLayout(row)
        self.setFixedWidth(SUPPORT_W)
        self.apply_theme()

    def _never(self):
        """「不再提示」：先发信号（页面那侧写 `NOTICE_KEY`），再关。"""
        self.asked_never.emit()
        self.close()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for label in (self.text_1, self.text_2):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class MoveExistingDialog(_Themed, QDialog):
    """`data/move.html:356-363`：那个文件夹里已经有一份 Evo 的数据时问一句。

    网页是设置页搬家那一栏里换出来的一块（`.move-actions` 里一个 `use_existing=1` 的 form），
    壳里做成一个框 —— 三片说明 + 一颗「改用那份数据」。
    选「留在原处」就是关掉（网页那边取消也就是不搬）。"""

    def __init__(self, parent=None):
        QDialog.__init__(self, parent)
        self.setObjectName("evoMoveExisting")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("更改数据位置")
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.title = QLabel(MOVE_EXISTING_TITLE)
        self.title.setObjectName("evoDialogTitle")
        box.addWidget(self.title)
        #: `:357` 那一句（目标文件夹 + 那份数据的情况）
        self.desc = QLabel("")
        self.desc.setObjectName("evoDialogDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.addStretch(1)
        #: `:363` 那颗（**只在目标文件夹里已经有一份数据那一档**出）
        self.use_btn = QPushButton(MOVE_USE_EXISTING)
        self.use_btn.setObjectName("evoDialogNext")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.use_btn.setProperty("_evo_hand_cursor", True)
        self.use_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.use_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.use_btn.setVisible(False)
        self.use_btn.clicked.connect(lambda: self._pick(True))
        row.addWidget(self.use_btn)
        #: `:370` 那颗 `btn-primary`（确认那一屏的「开始搬」）—— 网页那一屏是
        #: `/data/check_data_move` 回到设置页显示的 `c` 那一块；壳里一个框两态
        self.start_btn = QPushButton(MOVE_START)
        self.start_btn.setObjectName("evoDialogNext")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.start_btn.setProperty("_evo_hand_cursor", True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.start_btn.clicked.connect(lambda: self._pick(False))
        row.addWidget(self.start_btn)
        #: `:376` 那颗「取消」（网页是 `btn-ghost`）
        self.keep_btn = QPushButton(MOVE_CANCEL)
        self.keep_btn.setObjectName("evoDialogClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.keep_btn.setProperty("_evo_hand_cursor", True)
        self.keep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.keep_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.keep_btn.clicked.connect(self.reject)
        row.addWidget(self.keep_btn)
        box.addLayout(row)
        self.setFixedWidth(SUPPORT_W)
        self._folder = ""
        self._picked = False
        self.apply_theme()

    def _pick(self, use_existing):
        """「改用那份数据」 / 「开始搬」：记住选了哪一颗再 accept。"""
        self._picked = bool(use_existing)
        self.accept()
        return None

    def folder(self):
        return self._folder

    def set_text(self, text, folder=""):
        """只有 `:357` 那一句（目标文件夹里已经有一份数据）那一档。"""
        self.desc.setText(text)
        self._folder = str(folder or "")
        self.use_btn.setVisible(True)
        return self.desc.text()

    def set_confirm(self, target, folder="", size_mb=None, free_gb=None, videos=None, existing=None):
        """`:368` 确认那一屏：「数据会搬到 X（约 N MB，那个盘还剩 N GB）。搬的时候…」。

        `videos` 那半截（`:368` 尾巴）：录像不搬、也不删。
        `existing` = `:357` 那一句（目标文件夹里已经有一份数据）→ 摆在上面、
        顺手把「改用那份数据」露出来（**网页是两段话，壳里一个框两段**）。

        ⚠ 别 `set_text()` 完再 `set_confirm()` —— 两个都写 `self.desc`，后写的把前面的盖掉。"""
        text = move_text(target, size_mb, free_gb)
        text += f"。{MOVE_START_TAIL}" + ("（录像不搬，也不删）" if videos else "")
        if existing is not None:
            self.use_btn.setVisible(True)
            text = f"{existing}\n\n{text}"
        self.desc.setText(text)
        self._folder = str(folder or "")
        return self.desc.text()

    def got(self):
        """按了哪一颗（`data_move.start(folder, use_existing=…)`）。"""
        return {"use_existing": bool(self._picked), "folder": self._folder}

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class AboutCard(_Themed, QFrame):
    """`settings.html:650-693` 那张 `<aside class="card about-card">`。

    ⚠ 第 118 轮：网页是**页面右边一列最上面那张卡**（`.settings-side` 里的
    `aside.card.about-card`，`style_settings.css:4` 那个三列 `132px minmax(0,1fr) minmax(260px,320px)`），
    壳里以前是左列九个分类里的**第九栏**（`ABOUT_ROWS` 七行 SettingRow）。
    现在照模板摆：卡自己一块（标题 + 版本那句 + 三条原则各一行 + 五颗按钮），
    `SettingsSection.set_card()` 把它插进那一栏、原来那七行全藏起来
    （留着不删：`rows_of("about")` / `KEY_ROW` / `page.row("about", "cdk")` 那些照旧）。

    三条原则网页是 `<ul class="principles">` 里三个 `<li class="pr-1">` / `pr-3` / `pr-4`
    （`pr-2` 本来就不在，编号是历史遗留），每颗按钮下面各带自己那句说明。"""

    #: 五颗按钮按下去发出去的键（跟 `ABOUT_ROWS` 那几行一个词，`SettingsPage.press` 直接认）
    pressed = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoAboutCard")
        self.setProperty("card", True)
        #: `:651` `aria-labelledby="h-about"`
        self.setAccessibleName(ABOUT_CARD_TITLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(6)
        #: `:652` `<h2 id="h-about">关于 Evo</h2>`
        self.title = QLabel(ABOUT_CARD_TITLE)
        self.title.setObjectName("evoSectionTitle")
        box.addWidget(self.title)
        #: `:653` `<div class="setting-desc">版本 0.8.7 · AGPL-3.0 开源许可</div>`
        self.version = QLabel(about_version_desc())
        self.version.setObjectName("evoDesc")
        self.version.setWordWrap(True)
        self.version.setProperty("muted", True)
        box.addWidget(self.version)
        #: `:654-658` 那三条（每条一个 `<li class="pr-N">`：行名 + 说明两行）
        self.principles = []
        for name, desc, css in PRINCIPLES_ROWS:
            self.principles.append(self._principle(name, desc, css))
            box.addWidget(self.principles[-1])
        #: `:659` 那颗 `<a class="source-link">查看源代码 ↗</a>`
        self.source = QPushButton(ABOUT_SOURCE_LINK)
        self.source.setObjectName("evoAboutLink")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.source.setProperty("_evo_hand_cursor", True)
        self.source.setCursor(Qt.CursorShape.PointingHandCursor)
        self.source.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.source.clicked.connect(lambda _c=False: self.pressed.emit("source"))
        box.addWidget(self.source, 0, Qt.AlignmentFlag.AlignLeft)
        #: `:662-667` 反馈版那颗 + 底下那句说明
        self.feedback = QPushButton(ABOUT_FEEDBACK_BTN)
        self.feedback.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.feedback.setProperty("_evo_hand_cursor", True)
        self.feedback.setCursor(Qt.CursorShape.PointingHandCursor)
        self.feedback.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.feedback.clicked.connect(lambda _c=False: self.pressed.emit("feedback"))
        box.addWidget(self.feedback, 0, Qt.AlignmentFlag.AlignLeft)
        self.feedback_desc = QLabel(FEEDBACK_DESC.format(_feedback_group()))
        self.feedback_desc.setObjectName("evoDesc")
        self.feedback_desc.setWordWrap(True)
        self.feedback_desc.setProperty("muted", True)
        box.addWidget(self.feedback_desc)
        #: `:672-680` `.logs-actions` 那两颗
        logs_row = QHBoxLayout()
        logs_row.setContentsMargins(0, 0, 0, 0)
        logs_row.setSpacing(8)
        #: `:673` 那颗「发送日志」
        self.logs = QPushButton(ABOUT_LOGS_BTN)
        self.logs.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.logs.setProperty("_evo_hand_cursor", True)
        self.logs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.logs.clicked.connect(lambda _c=False: self.pressed.emit("logs"))
        logs_row.addWidget(self.logs)
        #: `:677` 那颗「导出日志文件」（`:677` 那个 `aria-describedby="export-logs-desc export-logs-status"`）
        self.logs_save = QPushButton(ABOUT_LOGS_SAVE_BTN)
        self.logs_save.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.logs_save.setProperty("_evo_hand_cursor", True)
        self.logs_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logs_save.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.logs_save.setAccessibleDescription(EXPORT_LOGS_DESC)
        self.logs_save.clicked.connect(lambda _c=False: self.pressed.emit("logs_save"))
        logs_row.addWidget(self.logs_save)
        logs_row.addStretch(1)
        box.addLayout(logs_row)
        #: `:681` 那句 `#export-logs-desc`
        self.export_desc = QLabel(EXPORT_LOGS_DESC)
        self.export_desc.setObjectName("evoDesc")
        self.export_desc.setWordWrap(True)
        self.export_desc.setProperty("muted", True)
        box.addWidget(self.export_desc)
        #: `:676-681` 那颗「支持我」（`:808/818/828` 那三连）
        self.support = QPushButton(ABOUT_SUPPORT_BTN)
        self.support.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.support.setProperty("_evo_hand_cursor", True)
        self.support.setCursor(Qt.CursorShape.PointingHandCursor)
        self.support.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.support.clicked.connect(lambda _c=False: self.pressed.emit("support"))
        #: ⚠ 第 279 轮：`settings.html:715` support-open `aria-haspopup="dialog"`——
        #: 网页读屏念「弹出菜单」。壳里 support 是普通 QPushButton，补
        #: accessibleDescription 报弹出态
        self.support.setAccessibleDescription("弹出支持对话框")
        box.addWidget(self.support, 0, Qt.AlignmentFlag.AlignLeft)
        box.addStretch(1)
        self.apply_theme()

    def _principle(self, name, desc, css):
        """一条原则（`:655-657` 那个 `<li>`：左边编号、右边行名 + 说明）。"""
        holder = QWidget(self)
        holder.setObjectName("evoAboutPrinciple")
        holder.setProperty("pr", css)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(8)
        #: 网页那个编号是 CSS 画的（`.principles .pr-1::before`），壳里摆一颗
        badge = QLabel(css.replace("pr-", ""))
        badge.setObjectName("evoAboutPrNum")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(badge, 0)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        who = QLabel(name)
        who.setObjectName("evoAboutPrName")
        text.addWidget(who)
        what = QLabel(desc)
        what.setObjectName("evoDesc")
        what.setWordWrap(True)
        what.setProperty("muted", True)
        text.addWidget(what)
        holder.setLayout(row)
        # ⚠ 上面那句 `setLayout(row)` 会顶掉刚摆进去的那个 `text`：重新把 `text` 塞进去
        # （`row` 里只有 badge，`text` 单独一个 QWidget 挂在 badge 右边）
        side = QWidget(holder)
        side.setLayout(text)
        row.addWidget(side, 1)
        holder.badge = badge
        holder.name = who
        holder.desc = what
        return holder

    def set_view(self, data=None):
        """版本号 + 反馈那句里的群号（跟着 `panel_settings.FEEDBACK_GROUP` 变）。"""
        self.version.setText(about_version_desc())
        self.feedback_desc.setText(FEEDBACK_DESC.format(_feedback_group()))
        return self.version.text()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        for label in (self.version, self.feedback_desc, self.export_desc):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for one in self.principles:
            one.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
            one.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class SupportDialog(_Themed, QDialog):
    """「支持我」那三连（`settings.html:808/818/828`）：先劝一遍、再劝一遍、然后出收款码。

    网页那边是三个 `<dialog>` 依次换，壳里做成一个窗口换内容 —— 按钮文字照抄：
    「是的，我就是想真金白银支持你」→「我真的想好了！发码！」→ 收款码。
    """
    #: 网页 `.dialog` 那一档的宽 —— 和第 119 轮那两个弹窗（`MirrorNoticeDialog` /
    #: `MoveExistingDialog`）共用 `SUPPORT_W` 一个数（以前两份 460 各写一遍）
    DIALOG_WIDTH = SUPPORT_W

    STEPS = ("谢谢你对我的支持！Evo 承诺给大家一个免费的使用体验，除非你真的喜欢这个产品，"
             "并且有余力，否则我强烈不建议你破费！",
             "看样子你真的很喜欢 Evo，我再一次感谢你的支持！不过，任何消费之前还请三思！"
             "你还有机会退出去")
    NEXT = ("是的，我就是想真金白银支持你", "我真的想好了！发码！")

    def __init__(self, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("支持我")
        self._step = 0
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.title = QLabel("支持我")
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 254 轮：`settings.html:838/:848` 那个 `<h2 tabindex="-1">` autofocus
        #: ——网页 dialog 打开焦点落标题。壳里 SupportDialog 默认 focus 第一颗
        #: 按钮——补 title 可聚焦
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.desc = QLabel(self.STEPS[0])
        self.desc.setObjectName("evoDialogDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        self.face = QLabel()
        self.face.setObjectName("evoDialogQR")
        self.face.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.face, 0, Qt.AlignmentFlag.AlignHCenter)
        self.face.setVisible(False)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("evoDialogClose")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_btn.clicked.connect(self.close)
        row.addWidget(self.close_btn)
        self.next_btn = QPushButton(self.NEXT[0])
        self.next_btn.setObjectName("evoDialogNext")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.next_btn.setProperty("_evo_hand_cursor", True)
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.next_btn.clicked.connect(self.advance)
        row.addWidget(self.next_btn)
        box.addLayout(row)
        self.setFixedSize(336, 300)
        self.apply_theme()

    def advance(self):
        """往前一步：0 → 1（再劝一遍）→ 2（发码）。"""
        self._step = min(2, self._step + 1)
        if self._step < 2:
            self.desc.setText(self.STEPS[self._step])
            self.desc.setVisible(True)
            self.face.setVisible(False)
            self.next_btn.setText(self.NEXT[self._step])
            self.setFixedSize(336, 300)
            return 2
        shot = static_pixmap("support/wechat-pay.jpg", 276, 375)
        self.desc.setVisible(False)
        self.face.setFixedSize(276, 375)
        self.face.setVisible(True)
        self.face.setPixmap(shot) if shot is not None else None
        self.face.setAccessibleName("开发者的微信收款码")
        self.face.setAccessibleDescription("support/wechat-pay.jpg")
        self.next_btn.setText("关闭")
        self.next_btn.clicked.disconnect()
        self.next_btn.clicked.connect(self.close)
        self.setFixedSize(336, 480)
        return 2

    def step(self):
        return self._step

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        return self


class CreditsCard(_Themed, QFrame):
    """`settings.html:706` 那个 `credits-card`：开发者 + 贡献者排行榜（前 5 名，其余点
    「查看全部贡献者」展开成一排头像）+ 官方合作。

    名单在 `panel_settings` 里（`DEVELOPERS`、`load_contributors()`、`DATA_PARTNER`），
    头像是发版时 `tools/contributors.py` 下到 `panel/static/avatars/` 的 96×96 PNG，不联网。

    ⚠ 第 81 轮补的：**`static/avatars/` 那 14 张图以前壳里一张都没画** —— `qt_settings.py`
    的文件头注释里写着「鸣谢那排头像」，实际整个块没挂，设置页「关于 Evo」那一栏只有
    版本、反馈、日志、支持我四行。网页那边这张卡在 `.settings-side` 右列，壳里没右列，
    挂在「关于 Evo」那栏底部。
    """

    def __init__(self, parent=None, data=None, on_open=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoCreditsCard")
        #: ⚠ 第 120 轮抓图：右列「开发者」「贡献者」那两块**没有卡框** —— 网页 `.settings-side`
        #: 里三块都是 `<section class="card">`，壳里只有 `AboutCard` 挂了 `card` 那个 property
        #:（`qt_theme` 的 QSS 按 `[card="true"]` 找）→ 背景、圆角、边框全没有
        self.setProperty("card", True)
        self._on_open = on_open or open_url
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(10)
        self._devs = []
        self._rows = []
        self._wall = []
        got = data if data is not None else credits_data()
        # 开发者
        self.dev_head = QLabel("开发者")
        self.dev_head.setObjectName("evoSectionTitle")
        box.addWidget(self.dev_head)
        self.dev_box = QVBoxLayout()
        self.dev_box.setContentsMargins(0, 0, 0, 0)
        self.dev_box.setSpacing(4)
        box.addLayout(self.dev_box)
        # 贡献者
        self.contrib_head = QLabel("贡献者")
        self.contrib_head.setObjectName("evoSectionTitle")
        box.addWidget(self.contrib_head)
        self.board = QVBoxLayout()
        self.board.setContentsMargins(0, 0, 0, 0)
        self.board.setSpacing(2)
        box.addLayout(self.board)
        self.more_btn = QToolButton()
        self.more_btn.setObjectName("evoCreditMore")
        self.more_btn.setCheckable(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.more_btn.setProperty("_evo_hand_cursor", True)
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.more_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.more_btn.clicked.connect(self.toggle_more)
        self.board.addWidget(self.more_btn)
        self.wall = QVBoxLayout()
        self.wall.setContentsMargins(0, 4, 0, 0)
        self.wall.setSpacing(6)
        self.wall_host = QWidget()
        self.wall_host.setLayout(self.wall)
        self.board.addWidget(self.wall_host)
        self.wall_host.setVisible(False)
        # 官方合作（派圈助手那颗按钮 + APEX DATA TOOLBOX 那行署名）
        self.partner_head = QLabel("官方合作")
        self.partner_head.setObjectName("evoSectionTitle")
        box.addWidget(self.partner_head)
        self.partner_box = QVBoxLayout()
        self.partner_box.setContentsMargins(0, 0, 0, 0)
        self.partner_box.setSpacing(4)
        box.addLayout(self.partner_box)
        # 特别鸣谢（浅灰、名字一样大；名单空了整块不显示）
        self.thanks_head = QLabel("特别鸣谢")
        self.thanks_head.setObjectName("evoSectionTitle")
        box.addWidget(self.thanks_head)
        self.thanks = QLabel()
        self.thanks.setObjectName("evoThanks")
        self.thanks.setWordWrap(True)
        self.thanks.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.thanks.setAccessibleName("特别鸣谢")
        box.addWidget(self.thanks)
        self.fill(got)

    # ---- 数据 ----
    def fill(self, data=None):
        got = data or {}
        people = list(got.get("developers") or [])
        contribs = list(got.get("contributors") or [])
        while self.dev_box.count():
            item = self.dev_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._devs = []
        for one in people:
            self._devs.append(self._dev_row(one))
        # ⚠ 第 100 轮：这个 drain 循环原来是
        #     `while self.board.count(): item = self.board.takeAt(0)` + 「是 more_btn / wall_host 就跳过 deleteLater」
        # `takeAt` 是**取出来**（从布局里摘掉），跳过 deleteLater 只是不删 —— **没人放回去**。
        # 于是第一次 `fill()` 以后 board 空了，`more_btn`（「查看全部贡献者（还有 8 位）」）和
        # `wall_host`（收起那一坨）变成挂在卡上、不在任何布局里的孤儿（640×480，
        # 抓图上那颗按钮压在最后一名那一行上，「收起」永远打不开）——
        # 第 104 类②「挂上去 ≠ 摆进去」的第四例。
        # 现在只摘那几行，more_btn / wall_host 留在原位；行用 insertWidget(index) 插到它们前面。
        for index in reversed(range(self.board.count())):
            item = self.board.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is None or widget is self.more_btn or widget is self.wall_host:
                continue
            self.board.takeAt(index)
            widget.deleteLater()
        self._rows = []
        for index, one in enumerate(contribs[:panel_settings.CONTRIB_TOP]):
            row = CreditRow(None, index + 1, one, self._on_open)
            self.board.insertWidget(index, row)
            self._rows.append(row)
        self._wall = []
        for index, one in enumerate(contribs[panel_settings.CONTRIB_TOP:]):
            face = CreditAvatar(None, one.get("avatar"), one.get("login") or "", 34)
            face.setToolTip(f"第 {panel_settings.CONTRIB_TOP + index + 1} 名 {one.get('login') or ''} · "
                            f"{one.get('merged') or 0} PR")
            self.wall.addWidget(face)
            self._wall.append(face)
        while self.partner_box.count():
            item = self.partner_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        partner = got.get("data_partner") or {}
        if partner:
            self.partner_box.addWidget(self._partner_row(partner, got.get("partner_icon")))
        names = list(got.get("thanks") or panel_settings.THANKS)
        self.thanks.setText("、".join(names))
        self.thanks.setToolTip("、".join(names))
        extra = len(contribs) - panel_settings.CONTRIB_TOP
        self._more_text = f"查看全部贡献者（还有 {extra} 位）" if extra > 0 else "收起"
        self.contrib_head.setVisible(bool(contribs))
        self.more_btn.setVisible(extra > 0)
        self.more_btn.setChecked(False)
        self.more_btn.setText(self._more_text)
        self.wall_host.setVisible(False)
        # 官方合作 + 特别鸣谢（`settings.html:758-785`）
        self.partner_head.setVisible(bool(got.get("data_partner")))
        self.thanks_head.setVisible(bool(got.get("thanks")))
        self.thanks.setVisible(bool(got.get("thanks")))
        return got

    def open_partner(self):
        """「派圈助手」那颗按钮（`data-partner-open`）：弹小程序码。没有那张码时不显示按钮。

        ⚠ 第 119 轮：`base.html:339` 那个 `<img … alt="派圈助手的小程序码">` —— 网页靠 `alt`
        给读屏念，壳里那张 `QLabel` 以前什么名都没有（`:340` 那句说明倒是有）。"""
        import panel_app

        rel = panel_app.partner_qr()
        if not rel:
            return None
        dialog = ImageDialog(self.window(), kicker="Evo 官方合作小程序", title="派圈助手",
                             image=rel, desc="打开手机微信，点右上角的\"+\"→\"扫一扫\"",
                             alt=PARTNER_QR_ALT, size=(220, 220))
        dialog.apply_theme()
        dialog.exec()
        return dialog

    def _dev_row(self, one):
        row = CreditRow(None, 0, {"login": one.get("name") or "", "avatar": one.get("avatar"),
                                  "merged": "", "url": one.get("url") or ""}, self._on_open)
        row.face.setFixedSize(44, 44)
        row.name.setText(one.get("name") or "")
        row.count.setText(f"{one.get('role') or ''} · GitHub ↗")
        row.mark.setText("")
        row.setToolTip(f"{one.get('name') or ''}（{one.get('role') or ''}），打开 GitHub 主页")
        return row

    def toggle_more(self, checked=None):
        """「查看全部贡献者」展开 / 收起（网页那边是个 `<details>`）。"""
        # ⚠ `QToolButton.clicked` 是 `clicked(bool)`，checkable 的会把 checked 传进来；
        # 直接调 `toggle_more()` 不传参时按「取反」算，别拿 isVisible() 当默认（那会永远收起）
        shown = (not self.wall_host.isVisible()) if checked is None else bool(checked)
        self.wall_host.setVisible(shown)
        self.more_btn.setText("收起" if shown else getattr(self, "_more_text", "收起"))
        return shown

    def _partner_row(self, partner, icon_rel):
        """官方合作那行：叶子图标 + 「APEX DATA TOOLBOX · 薄荷佬」+ ↗（`.partner-link`）。
        叶子和电竞页「训练赛积分」最底下那个署名是同一个（薄荷绿，`.pw-*`）。"""

        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(4, 3, 4, 3)
        box.setSpacing(8)
        row._partner = partner  # noqa: SLF001
        if icon_rel:
            face = QLabel()
            icon = static_pixmap(icon_rel, 20, 20)
            face.setFixedSize(20, 20)
            if icon is not None:
                face.setPixmap(icon)
            face.setAccessibleName("派圈助手")
            face.setAccessibleDescription(icon_rel)
            box.addWidget(face)
            row.icon = face
        # 叶子是内联 SVG（`settings.html:770`），不是 emoji —— 薄荷绿跟电竞页「训练赛积分」
        # 最底下那个署名同一个色（`--pw-mint`：深 #A8F4E9、浅 #0E8F80）
        row.mark = QLabel()
        row.mark.setFixedSize(13, 13)
        mint = qt_theme.PW_MINT.get(getattr(self, "theme", "dark") or "dark", "#A8F4E9")
        row.mark.setPixmap(qt_theme.pw_leaf(mint, 13))
        row.mark.setAccessibleName("")  # aria-hidden="true"
        box.addWidget(row.mark)
        row.name = QLabel()
        box.addWidget(row.name, 1)
        row.go = QLabel("↗")
        box.addWidget(row.go)
        row.name.setText(f"{partner.get('name') or ''} · {partner.get('author') or ''}")
        row.name.setToolTip(f"{partner.get('name') or ''} · {partner.get('author') or ''}")
        row.setProperty("_evo_hand_cursor", True)
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        row.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        row.setAccessibleName(f"{partner.get('name') or ''} · {partner.get('author') or ''}")
        row.setAccessibleDescription("用浏览器打开他的网站")

        row._open = lambda: _open_url(row, partner.get("url") or "")
        row.mousePressEvent = lambda event: _press_link(row, event)
        row.keyPressEvent = lambda event: _press_key(row, event)
        return row

    def dev_count(self):
        return len(self._devs)

    def row_count(self):
        return len(self._rows)

    def wall_count(self):
        return len(self._wall)

    def apply_theme(self):
        colors = self.colors()
        self.dev_head.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.contrib_head.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.more_btn.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for row in self._devs:
            row.apply_theme()
        for row in self._rows:
            row.apply_theme()
        for face in self._wall:
            face.apply_theme()
        for head in (self.partner_head, self.thanks_head):
            head.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.thanks.setStyleSheet(f"color: {colors['muted']}; font-size: 12px; font-style: italic;")
        return self


#: ⚠ 第 148 轮（PR #297 评审）：行里**第二颗**按钮（`key@按钮字`）按字分派——
#: 「战绩数据」那行的「导出全部 CSV」网页是 `<a href="{{ url_for('data.export') }}">`，
#: 跟「打开文件夹」那个 form 是两条入口；原来两颗都落 `_press_folder`
_WORD_HANDLERS = {("folder", "导出全部 CSV"): "_press_export"}


class SettingsPage(_Themed, QWidget):
    """设置页：左列九栏 + 右边一栏一栏切。

    ⚠ 第 446 轮复查（P2 aria-label 面）：`settings.html` 12 条 aria-label 壳侧对账——
    设置分类（:19 → :3481 nav_inner）· 主题（:34 → theme-select QComboBox 文字顶着）·
    宽/高（:263/:267 → 数字输入 accessibleName）· 鸣谢（:734 → :2922 ABOUT_CARD_TITLE）·
    开发者链接（:739 → :2447 face）· 排行榜（:755/:776 → :2303）· 数据伙伴（:797 → :3373）·
    国内渠道（:825 → :2741 MIRROR_ARIA）· 微信收款码（:856 → :3140）· 短码（:890 → :2490）
    ——壳侧 accessibleName 全顶着，读屏念名字（aria-label 等价）。
    """

    back = Signal()

    def __init__(self, parent=None, defer=True, data=None, rec_view=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSettings")
        self._loaded = not defer
        import qt_rec_settings  # 录像那一栏的数据

        #: 录像那一栏要不要显示，外面算好传进来（collect 和 showEvent 都用它，别调两次）
        self._rec_view = rec_view if rec_view is not None else qt_rec_settings.collect()
        self._data = data if data is not None else collect(rec_view=self._rec_view)
        #: 设置页那一档（`SettingRow.set_stacked` 现读它，第 124 轮）
        self._page_stacked = False
        box = QVBoxLayout(self)
        box.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                               qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1])
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("设置")
        self.title.setObjectName("evoPageTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        box.addLayout(head)
        body = QHBoxLayout()
        #: ⚠ 第 121 轮：`.settings-layout { gap: 20px }`（`style_settings.css:4`）—— 以前 16
        body.setSpacing(20)
        # 左列：九个分类（网页 `.settings-nav`，`style_settings.css:4` 那个
        # `grid-template-columns: 132px minmax(0, 1fr) minmax(260px, 320px)` 的第一格）
        inner = QWidget()
        inner.setFixedWidth(NAV_W)
        #: ⚠ 第 127 轮：换成 `QGridLayout` —— ≤679 那一档九项要**横着排 + 折行**
        #: （`style_motion.css:83-86` `flex-direction: row; flex-wrap: wrap`）。
        #: `QBoxLayout` 不会折行，所以这一族跟第 123 轮 `card-head` 是同一件事：
        #: 摆格子、每行几颗自己算（`_relayout_nav`）
        nav_box = QGridLayout(inner)
        nav_box.setContentsMargins(0, 0, 0, 0)
        nav_box.setHorizontalSpacing(6)
        nav_box.setVerticalSpacing(4)
        nav_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        #: ⚠ 第 119 轮：「关于 Evo」搬去右列了 → 导航里**没有这一项**
        #: （网页 `settings.html:7-27` 那个 `<nav class="settings-nav">` 就八项）
        #: 那一栏的 `SettingsSection` 还在栈里，`select("about")` 照样切得过去
        self.nav_items = {}
        for index, (key, label) in enumerate(self._data.get("categories") or category_list()):
            if key == "about":
                continue
            button = QPushButton(label)
            #: ⚠ 第 128 轮：一颗一个名字（`evoNavGeneral` / `evoNavSounds` …）—— 原来八颗全叫
            #: `evoNav`，QSS 那一支要写 `:hover` 就分不开（lead 第 128 轮③：药丸 hover 走 QSS）
            button.setObjectName("evoNav" + str(key).capitalize())
            button.setProperty("navKey", key)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, name=key: self.select(name))
            #: ⚠ 第 128 轮：宽档就是「一列、每行一颗」（`nav_box.addWidget(button, index, 0)`）。
            #: 行容器只在药丸那一档建（`_relayout_nav`）—— 建的时候不建、不摆，省掉一发
            #: 「先 add 再挪」（第 128 轮 `0xC0000005`：grid 的 item 指着被换爹的控件）
            nav_box.addWidget(button, index, 0)
            self.nav_items[key] = button
        #: 顺序 + 那一栏（`_relayout_nav` 按档重摆）
        self.nav_order = list(self.nav_items)
        self.nav_box = nav_box
        self.nav_inner = inner
        #: ⚠ 第 203 轮：web `settings.html:19` 那个 `<nav aria-label="设置分类">`
        self.nav_inner.setAccessibleName("设置分类")
        #: 第 128 轮：每行几颗的清单（`[]` = 宽档一列）+ 行容器（`_relayout_nav` 用）
        self.nav_rows = []
        self._nav_boxes = []
        body.addWidget(inner)
        # 右边：一栏一栏
        self.pages = {}
        self.stack = QStackedWidget()
        for key, _label in self._data.get("categories") or category_list():
            section = SettingsSection(key, self.stack)
            self.stack.addWidget(section)
            self.pages[key] = section
        body.addWidget(self.stack, 1)
        #: ⚠ **第 119 轮：右列**（网页第三格 `.settings-side`，`aside.card.about-card` +
        #: 鸣谢卡 + 收支公示三块竖着排）。以前壳里把「关于 Evo」当左列第九栏、
        #: 鸣谢和收支用 `about.add_bottom()` 堆在那一栏底下 —— 现在照模板三列：
        #: 左列 132（八个分类，网页那个 `.settings-nav` 里没有「关于」这一项）
        #: · 中间一栏一栏切 · 右列 300（关于卡 / 鸣谢 / 收支）。
        #: 「关于」那一栏的 `SettingsSection` **留在栈里**（`section("about")` / `rows_of("about")` /
        #: `KEY_ROW` / 测试都还认），只是没有导航按钮、卡搬到右列。
        #: 右列套一层 `QScrollArea`：三块加起来比窗口高（鸣谢那张有展开墙）
        side_scroll = QScrollArea()
        side_scroll.setObjectName("evoSettingsSide")
        self.side_scroll = side_scroll
        #: ⚠ 第 120 轮抓图（`settings_page.png` 右列 y≈778 那根横条）：右列三块加起来比窗口高，
        #: 宽度那边 `setFixedWidth(SIDE_W)` 写死了、横向永远不超 → 横条按死。
        #: QSS 管不着 `horizontalScrollBarPolicy`，只有这一行硬（竖的留给 AsNeeded）
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        side_scroll.setWidgetResizable(True)
        side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        side_scroll.setFixedWidth(SIDE_W)
        side = QWidget()
        side.setObjectName("evoSettingsSideBody")
        self.side = side
        side_box = QVBoxLayout(side)
        side_box.setContentsMargins(0, 0, 0, 0)
        side_box.setSpacing(20)  # `.settings-side { gap: 20px }`（`.settings-main` 那一档同一个数）
        side_scroll.setWidget(side)
        self.side_box = side_box
        self.about_card = None
        about = self.pages.get("about")
        if about is not None:
            card = AboutCard(side)
            #: 五颗按钮走 `SettingsPage.press()`（`_press_feedback` / `_press_logs` / …
            #: 那五个 handler 第 114 轮就写好了，键跟 `ABOUT_ROWS` 一个词）
            card.pressed.connect(self.press)
            about.set_card(card)
            side_box.addWidget(card)
            self.about_card = card
        # 鸣谢卡（右列第二块，`:700` 那张 `<section class="card">`）
        self.credits = CreditsCard(side, data=self._data.get("credits"))
        side_box.addWidget(self.credits)
        # 收支公示（`settings.html:789` 那张卡，右列最下面，紧跟鸣谢卡）：`qt_finance` 第 62 轮就写好了，
        # `finance_card()` / `attach_card()` 那两个工厂**全仓库零个调用** —— 网页那边是页面脚本
        # 再取 `/settings/finance` 换上，壳里 `FinanceCard` 自己会取。没有文件时整张藏起来
        self.finance = None
        try:
            import qt_finance

            self.finance = qt_finance.attach_card(self, qt_finance.finance_view())
            side_box.addWidget(self.finance)
        except Exception:  # noqa: BLE001  取不到钱的数据不该带走整张设置页
            self.finance = None
            try:
                self.credits.setParent(side)
            except Exception:  # noqa: BLE001
                pass
        side_box.addStretch(1)
        body.addWidget(side_scroll)
        box.addLayout(body, 1)
        #: ⚠ 第 125 轮：body 那一支的**方向**就是「一行三格 / 三行一列」的开关（`_swap_side`）
        self.body_layout = body
        self._side_below = False
        self.fill(self._data)
        self.select(self._data.get("categories")[0][0] if self._data.get("categories") else "general")
        self.apply_theme()

    def showEvent(self, event):
        QWidget.showEvent(self, event)
        if not self._loaded:
            self._loaded = True
            self._data = collect(rec_view=self._rec_view)
            self.fill(self._data)
            # 第 59 轮：第一次显示就双影，切走再切回来才干净。
            #
            # 顺序是 setCurrentWidget(page) → showEvent → fill() 里 addWidget 九个
            # Section + setRowMinimumHeight 改行高 → QStackedWidget 的尺寸跟着变 →
            # 再画一遍。两遍之间 backing store 上留了第一遍的残影：第一遍画的时候
            # 那九个 label 还没进布局，全在 (0,0)，标题的字压在说明那行的位置上。
            # 切走再切回来只走第二遍，所以干净。
            #
            # updateGeometry 让 QStackedWidget 重新算尺寸（行高刚改过），
            # 整页 repaint 把第一遍的残影擦掉。放在事件队列的空档里跑，
            # 不挡这一次 show。
            self.updateGeometry()
            self.update()
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self._wipe)
        # 截图统计取真数（第 80 轮）：放在 `_loaded` 那个 if 外面 —— 切走再切回来
        # `busy()` 已经是 False 了，`reload_shots` 自己会跳过，不用重复判断
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self.reload_shots)

    def _wipe(self):
        """第一次显示那一遍的残影擦干净（showEvent 里 updateGeometry 之后跑）。"""
        self.updateGeometry()
        self.update()
        for section in self.pages.values():
            section.update()

    # ---------- 画 ----------
    def current_theme(self):
        """主题那一行的当前值（第 114 轮）：窗口记着的是**实际那一套**（dark / light），
        `system` 只有在 `qt_theme.json` 里才分得出来 —— 所以先看存的，存的认不出再看窗口。"""
        try:
            from paths import DATA_DIR

            got = json.loads((Path(DATA_DIR) / "qt_theme.json").read_text(encoding="utf-8"))
            if str(got.get("theme") or "") in (qt_theme.FOLLOW, "dark", "light"):
                return str(got["theme"])
        except Exception:  # noqa: BLE001 —— 没存过、存坏了都走窗口那一档
            pass
        window = self.window()
        #: ⚠ `self.window()` 在**还没挂进窗口**的那个 `SettingsPage` 身上返回**它自己**
        #: （`QWidget.window()`：没有父级就回自己）→ `current_theme()` 调自己 →
        #: `RecursionError: maximum recursion depth exceeded`（测试和 `qt_shots --keys settings.page`
        #: 都是直接 new 出来不挂窗口的）。这一档读 `qt_theme.json` 就够 ——
        #: `remember_theme()` 写的就是那个文件，三档都在里面
        if window is self:
            return qt_theme.load_theme()
        return getattr(window, "current_theme", lambda: qt_theme.load_theme())()

    def options_for(self, key):
        """那一行的下拉选项（分辨率 / 语言 / 比例 / 截屏 / 渠道 / 声音包）。

        ⚠ 第 84 轮：这四张 view **形状不一样**，原来一律 `one.get(...)`：

        - `resolution_view` / `language_view` 的 `options` 是一串 dict ✓
        - `aspect_view` 的 `options` 是**一串字符串** `["16:9", …]` → `str.get` 抛
          `AttributeError`，被那个 `except` 吞掉 → **下拉一格都没有**
        - `capture_view` 压根没有 `options` 这一项，只有 `screen` / `window` / `window_ok`
          三个键 → `view.get("options") or []` 是空的 → **下拉一格都没有**

        截图上是「游戏画面比例」和「截屏方式」两行右边各一个**空白下拉**。现在照
        `settings.html:277-302` 那两个 `<select>` 摆：比例第一项「自动检测（推荐）」
        （值取 `view["auto"]`），截屏两项「截整个屏幕（推荐）」「只抓 Apex 的窗口」
        （`window_ok` 假的时候后面补「（Windows 10 上用不了）」，跟网页那个 `disabled` 一个意思）
        """
        if key in ("resolution", "language", "aspect", "capture"):
            try:
                import panel_settings

                view = {"resolution": panel_settings.resolution_view, "language": panel_settings.language_view,
                        "aspect": panel_settings.aspect_view, "capture": panel_settings.capture_view}[key]()
                pairs = []
                for one in view.get("options") or []:
                    if isinstance(one, str):
                        pairs.append((one, one))
                    else:
                        pairs.append((str(one.get("value") or one.get("key") or ""),
                                      str(one.get("name") or one.get("label") or "")))
                if key == "language":
                    pairs.insert(0, (str(view.get("auto") or "auto"), "自动识别（推荐）"))
                if key == "aspect":
                    pairs.insert(0, (str(view.get("auto") or "auto"), "自动检测（推荐）"))
                elif key == "capture":
                    pairs = [(str(view.get("screen") or "screen"), "截整个屏幕（推荐）"),
                             (str(view.get("window") or "window"),
                              "只抓 Apex 的窗口" + ("" if view.get("window_ok") else "（Windows 10 上用不了）"))]
                return pairs
            except Exception:  # noqa: BLE001 —— 选项读不出来就不给下拉
                return []
        if key == "pack":
            # ⚠ 第 84 轮：`SOUND_ROWS` 里那一行是 `select`，可这个函数压根没有 `pack` 这一支 ——
            # 落到最后 `return []`，截图上「声音包」右边是个**空下拉**（跟比例、截屏一样）
            try:
                import sounds

                return [(one["key"], one["name"]) for one in sounds.packs()]
            except Exception:  # noqa: BLE001
                return []
        if key == "channel":
            return channel_options()
        if key == "theme":
            #: 第 114 轮：`settings.html:33-37` 那三个 option，顺序照抄
            return [(qt_theme.FOLLOW, "跟随系统"), ("dark", "黑夜"), ("light", "白天")]
        return []

    def fill(self, data):
        """照 `collect()` 那一份把九栏都画一遍。

        ⚠ **重入守卫**（第 100 轮）：`_press_resolution` / `_press_pack` 存完调一次
        `self.fill(collect())`（网页那边是 `reload=True` / `back_to_sounds()`）。而 `fill()`
        里那句 `combo.setCurrentIndex(index)` 会发 `currentIndexChanged` → 那一行的 lambda
        `pressed.emit(f"{key}=…")` → `press()` → 又是 `fill(collect())` → **无穷递归**，
        `qt_complete` 那一组 20 分钟没跑完被当卡住。
        加了守卫以后递归那层直接返回，但按下那一下还是白写一次 —— 所以 ② 还要挡住信号。
        """
        if getattr(self, "_filling", False):
            return self._data
        self._filling = True
        try:
            return self._fill(data)
        finally:
            self._filling = False

    def _fill(self, data):
        self._data = data or {}
        for key, section in self.pages.items():
            if getattr(section, "own_rows", False):
                # 录像那一栏（qt_rec_settings.attach_page 塞进来的 RecPanel）：数据是另一套，
                # 它自己照 row_plan 画，这里跳过（第 27 轮踩过：SettingsPage.fill 挨个调 fill() 就炸。
                # 一开始判的是 hasattr(section, "fill_plan")，可 fill_plan 挂在 RecSection 上不是 RecPanel）
                continue
            rows = rows_of(key)
            #: 第 114 轮：主题那一档要问窗口（`collect()` 是模块函数、拿不到）。
            #: ⚠ 要在下面那个取值循环**前面**写进去 —— 第一版写在 `options` 后面，
            #: 而 `values["theme"]` 已经用 `read_current` 从 `""` 取过了，下拉永远停在第 0 项
            if data.get("general") is not None:
                data["general"]["theme"] = self.current_theme()
            values = {}
            for row in rows:
                if row[3] == "switch":
                    values[row[0]] = read_switch(row[0], self._data)
                #: ⚠ 第 130 轮：`hotkey` 那一支的值是 `hotkey_view()` 那一份**字典**
                elif row[3] in ("select", "choice", "seconds", "hotkey"):
                    values[row[0]] = read_current(row[0], self._data)
            options = {row[0]: self.options_for(row[0]) for row in rows if row[3] in ("select", "choice")}
            section.fill(rows, values, options, data)
            # 接线只接一次：`fill()` 一趟一趟调，原来每趟都 `connect`，
            # 第二趟以后一个开关切下去 `set_switch` 跑两遍、按钮那一支也跑两遍
            if not getattr(section, "_wired", False):
                section.toggled.connect(self.set_switch)
                section.pressed.connect(self.press)
                section._wired = True
        #: 第 118 轮：版本号 / 反馈群号跟着数据走（`AboutCard.set_view`）
        if self.about_card is not None:
            self.about_card.set_view(data)
        return self._data

    def set_switch(self, key, on):
        """切一个开关（`write_switch`）。

        ⚠ 第 144 轮：`platform_account` 那颗**关掉之前**弹确认框
        （`settings.html:468` `data-switch-confirm-off` + `:469` `data-evo-confirm`，
        模板里 `{% if platform_account_on %}` —— 只有开着→关这一趟问）。
        取消的话把开关**翻回开那一档**（`set_on` 不发信号，不会再走一趟）。"""
        if key == "platform_account" and not on and not self._confirm_platform_off():
            return on
        write_switch(key, on)
        return on

    def _confirm_platform_off(self):
        """平台账号自动识别那个确认框（网页是 JS 弹的 `QMessageBox` 等价物）。"""
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(self.window() if self.window() is not None else self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(PLATFORM_ACCOUNT_CONFIRM_TITLE)
        box.setText(PLATFORM_ACCOUNT_CONFIRM)
        ok = box.addButton(PLATFORM_ACCOUNT_CONFIRM_OK, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)  #: danger 那颗不是默认
        box.exec()
        if box.clickedButton() is ok:
            return True
        #: 取消：开关翻回开那一档（`set_on` 不 emit —— 不然 `toggled` 又走一趟 set_switch）
        section = self.pages.get("data")
        line = section.rows.get("platform_account") if section is not None else None
        switch = getattr(line, "widget", None) if line is not None else None
        if switch is not None and hasattr(switch, "set_on"):
            switch.set_on(True)
        return False

    def press(self, text):
        """按钮 / 下拉那一支（`键=值` 或者光一个键）。

        **2026-12-21 第 80 轮以前这里只有一句 `return text`。** 链子是通的 ——
        `SettingRow.pressed`（`qt_settings.py:478` 按钮 `clicked`、`:461` 下拉 `currentIndexChanged`、
        `:469` 滑块 `valueChanged`）→ `:582` Section → `:726` SettingsPage ——
        **末端落在一个空壳上**，全仓库 grep 「pressed.connect」只有那一处、没有别的接收者。
        于是设置页二十来颗按钮、六个下拉、音量那一根滑块，按下去什么都不会发生，
        而且**不报错**（`Qt` 的空信号不花钱），所以一直没露出来。

        分派按名字找 `_press_<键>`：有这个方法就调它，没有的键原样返回（还是 no-op，
        但看得见是哪个键没人接）。"""
        key, _, value = str(text).partition("=")
        # ⚠ 第 112 轮：`f"{键}@按钮字"` 是行里**第二颗**按钮（`set_row` 那一支发的）——
        # 认键不认字（字改了名字不用改代码）
        head = str(key).split("@", 1)[0] if "@" in str(key) else key
        #: ⚠ 第 114 轮：`@` 后面那个词也**得传进去**。原来只用来认键、后半截丢掉，
        #: 于是「战绩数据」那行两颗按钮（打开文件夹 / 导出全部 CSV）按哪颗都是同一个 handler
        #: 拿同一个 value。提示音那三行更狠：试听 / 选择文件 / 恢复默认 三颗共用
        #: `_press_cue_<名字>`，不传这个字就分不出按的是哪颗
        word = str(key).split("@", 1)[1] if "@" in str(key) else ""
        if word and not value:
            value = f"@{word}"
        #: ⚠ 第 148 轮（PR #297 评审）：第二颗按钮的字原来只塞进 value，`_press_folder`
        #: 不看 value——实点「导出全部 CSV」打开的还是文件夹。网页那边是两条入口：
        #: form POST `open_folder`、`<a>` 走 `data.export`。认字分派
        routed = _WORD_HANDLERS.get((head, word))
        handler = getattr(self, routed, None) if routed else getattr(self, "_press_" + head, None)
        got = handler(value or None) if handler is not None else text
        self._saved_note(key, got)
        return got

    def _press_update(self, value=None):
        """「当前版本」那一行右边那几颗（`_update.html:129-149` 那个 `actions` 宏）。

        `@` 后面那个词就是 `settings_plan()` 给的键：`page`（去官网，`offer.page`）/
        `download`（立即更新 / 重试）/ `download-global`（这次用国际渠道下载，只这一次、
        不改设置 —— 2026-11-04 用户决定不替玩家换渠道）/ `install`（安装并重新启动）/
        `cancel`（取消下载）。顶部横幅那一份在 `qt_app._update_asked()`，两处的活一样。"""
        import qt_update

        which = str(value or "").lstrip("@")
        if not which:
            return None
        import qt_overview  # noqa: PLC0415  `open_browser`（`page` 那一颗）
        try:
            import updater

            offer = qt_app_update_known()
        except Exception:  # noqa: BLE001
            offer, updater = None, None
        if which in ("download", "download-global"):
            channel = "global" if which == "download-global" else None
            try:
                updater.start_download(offer, channel)
            except Exception as error:  # noqa: BLE001 UpdateError 也在里面
                return self._toast(f"没开始下载：{error}")
            return self._toast("开始下载了，下面会显示进度")
        if which == "install":
            try:
                updater.start_install((qt_update.current(offer) or {}).get("version"))
            except Exception as error:  # noqa: BLE001
                return self._toast(f"没开始安装：{error}")
            return self._toast("Evo 要关闭几秒钟，装好后自己打开")
        if which == "cancel":
            try:
                updater.cancel_download()
            except Exception:  # noqa: BLE001
                pass
            return self._toast("取消了")
        if which == "page":
            qt_overview.open_browser(str((offer or {}).get("page") or update_page()))
            return None
        return None

    def _note_of(self, key):
        """那一行下面 `AutosaveForm` 那个小字标签（`data-autosave-status` 那个）。"""
        for section in self.pages.values():
            row = (getattr(section, "rows", None) or {}).get(key)
            note = getattr(row, "note", None)
            if note is not None:
                return note
        return None

    def _saved_note(self, key, text):
        """结果写在那一行下面。

        ⚠ 第 100 轮：`qt_rec_edit.AutosaveForm` 第 84 轮就挂在五个下拉那一行了
        （`:550` 那段注释写着「以前这里直接 `pressed.emit`，用户改了**没有任何回话**」），
        可**没有人喊过它** —— `say()` 全仓库只有 `qt_rec_edit.py:1276` 那个高光的调用点、
        `take_note()` 那条要跳页回来（壳里不跳页）。于是那一行永远是空字符串，
        六个下拉改了以后只有右上角一条 toast 一闪，行下面什么都没有（模板那边写的就是行下面）。
        """
        note = self._note_of(key)
        if note is None or not text:
            return None
        return note.say(str(text))

    # ---------- 五个下拉那一支（`data-autosave` 那五个表单） ----------
    def _press_resolution(self, value=None):
        """屏幕分辨率（`/settings/resolution`）：自动检测 / 预设。

        ⚠ 第 100 轮以前 `_press_resolution` **根本不存在**：下拉改了 → `pressed("resolution=2560x1440")`
        → `press()` 找不到 handler → `return text`，一个字没写、一句没说。
        `language` / `aspect` / `capture` / `pack` 四个一样（第 56 类：搬过来了没人接）。
        """
        import game_window

        raw = str(value or "").strip()
        auto = str(game_window.RESOLUTION_AUTO)
        if raw == auto:
            saved = auto
        else:
            parsed = game_window.parse_resolution(raw)
            if parsed is None or parsed not in game_window.RESOLUTION_PRESETS:
                return self._toast("没保存：不是可选的预设")
            saved = f"{parsed[0]}x{parsed[1]}"
        app_settings.set_value(game_window.RESOLUTION_KEY, saved)
        self.fill(collect())   # 那一行右边跟着重画（网页那边 `reload=True`）
        return self._toast("已保存")

    def _press_language(self, value=None):
        """游戏语言（`/settings/game-language`）。"""
        import game_lang

        raw = str(value or "")
        if raw != game_lang.AUTO and raw not in game_lang.languages():
            return self._toast("没保存：不是能认的语言")
        app_settings.set_value(game_lang.SETTING_KEY, raw)
        return self._toast("已保存：正在记录的话，几秒内就按新的设置识别")

    def _press_aspect(self, value=None):
        """游戏画面比例（`/settings/game-aspect`）。"""
        import game_aspect

        raw = str(value or "")
        if raw != game_aspect.AUTO and raw not in game_aspect.CHOICES:
            return self._toast("没保存：不是可选的比例")
        app_settings.set_value(game_aspect.SETTING_KEY, raw)
        return self._toast("已保存：正在记录的话，几秒内就按新的比例识别")

    def _press_capture(self, value=None):
        """截屏方式（`/settings/capture-method`）：Windows 10 上只抓窗口有一圈黄框。"""
        import game_window

        raw = str(value or "")
        if raw not in game_window.CAPTURE_CHOICES:
            return self._toast("没保存：不是可选的方式")
        if raw == game_window.CAPTURE_WINDOW and _win10_border():
            # ↑ `recorder.window_capture_has_border()`（`panel_settings.capture_method_setting`
            # 那一支同一句）：Windows 10 上只抓窗口有一圈系统画的黄框
            return self._toast("没改：Windows 10 上只抓窗口时屏幕上会有一圈黄框"
                               "（系统画的，关不掉）")
        app_settings.set_value(game_window.CAPTURE_KEY, raw)
        return self._toast("已保存：正在记录的话，几秒内就换过去")

    def _press_pack(self, value=None):
        """声音包（`/settings/sound-pack` → `sounds.set_pack`，三声一起换）。"""
        import sounds

        try:
            sounds.set_pack(str(value or ""))
        except ValueError:
            return self._toast("没保存：没有这个声音包")
        self.fill(collect())   # 换成「自己的文件」下面要长出选文件那几个按钮
        return self._toast("已保存")

    # ---------- 每一颗按钮干什么（`_press_<键>`）----------
    def _press_notice(self, _value=None):
        """公告和更新日志那一行（`settings.html:643` 的「查看」按钮，
        以及 `[data-notice-center-open]` 那个铃铛）：弹公告中心。"""
        import qt_notice

        data = getattr(self, "_notice_data", None)
        if data is None:
            try:
                data = qt_notice.view()
            except Exception:  # noqa: BLE001 —— 读不出来就当没公告，弹一个空壳好过不弹
                data = qt_notice.blank_view()
        # ⚠ 没设过 `_notice_changelog` 就**传 None**，让 `notice_center.changelog()` 用它自己的
        # 缺省 `CHANGELOG_PATH`（`notice_center.py:28` 的 `APP_DIR / "CHANGELOG.md"`，安装包里的）。
        #
        # ⚠ 以前这里写的是数据文件夹下面那个 changelog.txt（不是 CHANGELOG.md）：
        # 全仓只有这一行提那个文件名、**没有任何地方写它**、磁盘上也不存在
        # → `changelog()` 第一句 `path.stat()` 抛 OSError 就 `return []`
        # → 公告中心「更新日志」那一栏永远是空的。第 81 轮翻素材时抓的。
        #
        # 附带一个更绕的后果：`tests/test_data_move.py:243` 那条守卫用一条正则扫
        # code/ 下所有 .py，把「数据文件夹常量后面跟一个带引号的名字」全捞出来，
        # 逼着每样东西都加进搬家名单 `data_move.ITEMS` 和 `tools/evo.iss` 的卸载清单。
        # 它只看写法、不管读还是写，也**不区分注释** —— 所以这段注释头一版里照着源码
        # 抄了那行写法，自己把自己捞出来了一遍（守卫立刻报「漏了 changelog.txt」）。
        # 守卫是对的，错的是那行代码。
        path = getattr(self, "_notice_changelog", None)
        self._notice_dialog = qt_notice.open_notice_center(self, data, path)
        return self._notice_dialog

    def _press_export(self, _value=None):
        """导出全部 CSV（`settings.html:326` 那个 `<a class="btn" href="{{ url_for('data.export') }}">`
        → `panel_data.export()`：`storage.write_csv` 写进 `StringIO`，`attachment` + `evo_matches_YYYYMMDD.csv`）。
        壳里弹一次保存框，落盘那一支跟对局页那颗「导出CSV」一样（`qt_matches._export`）。"""
        import storage

        #: ⚠ 第 123 轮三处 F821 一起收（`ruff --select F821` 报的，全是存量）：
        #: - `:1877` `QPen` 缺 import（字母头像 `paintEvent`，画第一个字母就炸）
        #: - `:3428` `DATA_DIR` 走 `paths.DATA_DIR` —— 原来那句是
        #:   `DATA_DIR if False else __import__('paths', …).DATA_DIR`，`if False` 短路
        #:   **从不炸**（PEP 562 那一族：模块级 `__getattr__` 对模块内全局不生效，
        #:   所以每个用懒名字的函数都要自己 `from paths import DATA_DIR`）
        #: - `:3429` `QFileDialog` **真按下去就 `NameError`**（铁律 22 那一族：
        #:   信号处理/方法里抛的，窗口不炸）—— 上面那串 QtWidgets 里补进来了
        #: 三处 `git show HEAD:` 那一份一样报，不是这一轮改红的
        import paths

        name = f"evo_matches_{__import__('datetime').date.today():%Y%m%d}.csv"
        start = str(Path(paths.DATA_DIR) / name)
        target, _filter = QFileDialog.getSaveFileName(self, "导出全部对局", start, "CSV 文件（*.csv）")
        if not target:
            return None
        try:
            conn = storage.connect()
            with open(target, "w", encoding="utf-8-sig", newline="") as handle:
                storage.write_csv(conn, handle)
        except OSError as exc:  # noqa: BLE001
            return self._toast(f"导出失败：{exc}")
        return self._toast(f"导出了 {target}")

    def _press_folder(self, _value=None):
        """打开数据文件夹。

        **不是 `panel_data.open_folder()`** —— 那个是 Flask 路由（`@bp.post("/settings/…")`，
        第一句就 `request.form.get("which")`、末尾 `flash` + `redirect`），壳里没有 request。
        照着它那一行的逻辑走纯的那一半：`DATA_DIR` 建出来、资源管理器打开。"""
        import os

        from paths import DATA_DIR

        folder = Path(DATA_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)
        self._toast(f"已在资源管理器中打开 {folder}")
        return folder

    def _press_captures(self, _value=None):
        """打开截图文件夹（`panel_data.open_folder` 那个路由 `which=captures` 那一支）。

        ⚠ 第 114 轮：那个路由只能开两个固定的地方 —— `{"data": db_path().parent,
        "captures": CAPTURES_DIR / "live"}`，**截图那个是 `CAPTURES_DIR / "live"`**、
        不是 `CAPTURES_DIR` 本身（第 186 行那支开的是 `db_path().parent`）。"""
        import os

        from paths import CAPTURES_DIR

        folder = Path(CAPTURES_DIR) / "live"
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)
        self._toast(f"已在资源管理器中打开 {folder}")
        return folder

    def _press_feedback(self, _value=None):
        """`:665` 那颗「反馈版」。

        ⚠ 第 114 轮：2026-11-30 用户定过 —— 原来「意见反馈 ↗」开 QQ 群
        （`panel_settings.FEEDBACK_URL`），改成**去 Evo 里的「反馈」页**
        （`url_for('feedback.page')`）；QQ 群退到 `:667` 说明里那个「加 QQ 群 ↗」。
        壳里那一页在 `qt_feedback`，宿主的 `show_page("feedback.page")` 就是它 ——
        发 `asked_page` 那一档；没有宿主的探针里回落到 QQ 群（网页那边 `_blank` 也是浏览器）"""
        import panel_settings
        import qt_overview

        window = self.window()
        host = getattr(window, "asked_page", None)
        if host is not None and hasattr(host, "emit"):
            host.emit("feedback.page")
            return "feedback.page"
        if hasattr(window, "show_page"):
            window.show_page("feedback.page")
            return "feedback.page"
        return qt_overview.open_browser(panel_settings.FEEDBACK_URL)

    def _press_support(self, _value=None):
        """支持我（`settings.html:808` 那三连，最后出微信收款码）。

        ⚠ 第 81 轮：以前是 `qt_overview.open_browser(SUPPORT_URL or FEEDBACK_URL)` ——
        拿 QQ 群那个地址凑的，点了开浏览器进群页面，`static/support/wechat-pay.jpg`
        那张收款码壳里从来没人调过。
        """
        dialog = SupportDialog(self.window() if self.window() is not None else self)
        dialog.apply_theme()
        dialog.exec()
        return dialog

    def _press_source(self, _value=None):
        """源码 ↗（AGPL-3.0）。"""
        import qt_overview

        return qt_overview.open_browser(SOURCE_URL)

    def _logs_dialog(self):
        """`settings.html:839` 那个 `<dialog id="send-logs">`。

        ⚠ **第 116 轮：每按一次新建一个**（原来建一次留着）。两个理由：

        1. 网页那边是同一个 `<dialog>` 换 `data-logs-step`，可壳里那个弹窗**按完就留在
           `done` 那一屏**（短码 + 复制）。第二次按「导出日志文件」进来还是上一轮的短码屏
        2. `tools/qt_dead.py:319` 那把尺子量「按下去有没有开东西」——
           弹窗已经在 `self._logs` 上、再 `show()` 一次不进它的 `dialogs` 那一栏，
           于是「导出日志文件」那颗被判成**按了什么都不发生**（第 116 轮实测 113 颗 1 死）

        老的引用挂在 `self._logs_box` 上（爹是这一页，页死了它一起死；
        `QDialog` 没有 `isValid()`，PySide6 6.12 这个装法连 `sip` 都没有，探不了 C++ 活没活）"""
        old = getattr(self, "_logs", None)
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        dialog = LogDialog(self)
        self._logs = dialog
        self._logs_box = (getattr(self, "_logs_box", []) or []) + [dialog]
        del self._logs_box[:-4]
        return dialog

    def _press_logs(self, _value=None):
        """发送日志（`:839-860` 那个弹窗）。

        ⚠ 第 114 轮：以前这里是「壳里没有那张填备注的弹窗，直接发（`send_logs.send("")`）」
        —— 备注、会发送/不发送那两行、短码那一屏、没发出去那一屏四样全丢。现在开弹窗，
        五屏都在 `LogDialog` 里（ask → busy → done / fail）。"""
        return self._logs_dialog().ask()

    def _press_logs_save(self, _value=None):
        """导出日志文件（`:676` 那颗按钮 + `:880-881` 那一屏）。同一个弹窗，标题换一下。"""
        dialog = self._logs_dialog()
        dialog.ask()
        dialog.title.setText("导出日志文件")
        return "logs_save"

    # ---------- 第 83 轮：按钮那一档剩下这几个（`/settings/…` 那些 POST 的壳里版） ----------
    # 探针量过：设置页 87 行 SettingRow，其中 button / danger / link 29 行（去掉重画的重复项
    # 是 10 个键），只有 6 个有 `_press_*`。剩下这些按下去什么都不发生 —— `SettingsPage.press`
    # 按名字找 `_press_<键>`，找不到就原样返回，**Qt 的空信号不报错**。
    # 每一个都是网页那个路由里「纯的那一半」：模块函数 + 一行 `_toast`。

    def _press_check(self, _value=None):
        """检查更新（`_update.html:146` 那个表单 → `/update/check` → `update_check.check()`）。"""
        import app_settings
        import storage
        import update_check

        result = update_check.check()
        if not result.get("ok"):
            return self._toast(f"没查到版本信息：{result.get('error')}。稍后再试一次。")
        if result.get("newer"):
            version = (result.get("latest") or {}).get("version") or ""
            # 你主动查的：之前点过「以后再说」也重新显示；托盘不用再弹一次
            app_settings.set_value("update_dismissed", None)
            app_settings.set_value("update_notified", version)
            return self._toast(f"发现新版本 {version}。在下面「更新」一栏里更新；"
                               f"不能一键更新时去官网下载：{update_check.DEFAULT_PAGE}")
        return self._toast(f"已经是最新版本（{storage.APP_VERSION}）。")

    def _press_sidebar_seconds(self, value=None):
        """侧边栏自动收起那几秒（`settings.js:235` → `/settings/sidebar` → `panel_settings`）。
        ⚠ 第 84 轮以前是一个开关写 `sidebar_auto`，侧边栏那边没人读。"""
        try:
            seconds = int(str(value or 0).strip())
        except ValueError:
            seconds = 0
        seconds = max(0, min(600, seconds))
        app_settings.set_value("sidebar_auto_seconds", seconds)
        side = getattr(self.window(), "sidebar", None)
        if side is not None and hasattr(side, "set_auto_seconds"):
            side.set_auto_seconds(seconds)   # 存好了马上按新的算（网页 evoSetAutoSeconds）
        self._toast("已保存" if seconds else "已保存：不自动收起")
        return seconds

    def _press_hotkey(self, value=None):
        """「打开面板快捷键」那一行（`settings.html:55-72` → `settings.js` 那个 `data-autosave`
        → `/settings/hotkey` → `panel_settings.hotkey_setting()`）。

        `@关闭` 那颗就是网页 `:68` 的 `name="clear" value="1"`。存的时候照 `hotkey_setting()`：
        非空复用 `hotkey.parse` + `hotkey.label` 规整一遍（`Ctrl+alt+e` 存成 `Ctrl+Alt+E`），
        存不成把那句人话弹出来（`HotkeyError`，注册失败那一档也是这句）。
        ⚠ **不重新注册** —— 网页那边写的就是「保存后重启 Evo 生效」，壳里照旧。"""
        import hotkey

        raw = "" if value is None or str(value).startswith("@") else str(value).strip()
        if not raw:
            app_settings.set_value(hotkey.SETTING_KEY, "")
            note = "已关闭，重启 Evo 后生效"
        else:
            try:
                mods, vk = hotkey.parse(raw)
            except hotkey.HotkeyError as e:
                return self._toast(str(e))
            note = "已保存，重启 Evo 后生效"
            app_settings.set_value(hotkey.SETTING_KEY, hotkey.label(mods, vk))
        self.fill(collect())   # 那颗「关闭」的灰/亮跟着存没存变（网页那边 reload 回来一个意思）
        return self._toast(note)

    def _press_proxy_url(self, value=None):
        """代理地址那一行（`settings.html:530` 那个 `<input name="url">` + `data-autosave`）：
        存进 `esports_proxy_url`（`watch_proxy.save`，格式不对它抛 `ProxyConfigError`）。
        ⚠ 第 84 轮以前壳里根本没有这一行。"""
        import watch_proxy

        try:
            watch_proxy.save(address="" if value is None else value)
        except Exception as exc:  # noqa: BLE001 —— ProxyConfigError 也在里面
            return self._toast(f"代理地址没存上：{exc}")
        self.fill(collect())   # 地址读回来（跟网页那边存完 redirect 回来一个意思）
        return self._toast("代理地址已保存")

    def _press_proxy_test(self, _value=None):
        """测试代理（`settings.js:434` 那颗 → `/esports/proxy/test` → `watch_proxy.test_proxy`）。
        不给地址就是设置里存的那个。"""
        import watch_proxy

        result = watch_proxy.test_proxy()
        shown = result.get("display") or ""
        if result.get("ok"):
            return self._toast(f"连上了（{result.get('ms')} ms）{shown}")
        return self._toast(f"没连上：{result.get('error')}{f'（{shown}）' if shown else ''}")

    def _press_cue_match_end(self, value=None):
        """三声那一行的「试听」（`settings.html:190` 那个 form）。"""
        return self._press_cue("match_end", value)

    def _press_cue_summary(self, value=None):
        return self._press_cue("summary", value)

    def _press_cue_xp(self, value=None):
        return self._press_cue("xp", value)

    def _press_channel(self, value=None):
        """更新渠道（`settings.html:570-588` 那个 fieldset 的两个单选）。

        ⚠ 第 114 轮：**这一支原来没有**。`UPDATE_ROWS` 里 `channel` 那一行是 `choice`、
        `set_row` 那一支（`kind in ("select", "choice")`）把两个单选画成一个下拉，
        改了发 `pressed("channel=cn")` → `press()` 找不到 `_press_channel` →
        `return text`，一个字没写（第 56/114 类：信号链末端落在空壳上）。
        网页那边是同一个 form POST 给 `/update/channel`（`panel_update.update_channel`）：
        `app_settings.set_value(mirrorchyan.CHANNEL_KEY, choice)`，只换渠道不用重开页面。

        网页那个 `data-autosave-busy="正在向 Mirror酱 核对…"` 是「保存 + 核对」那条链的小字
        （渠道选了国内**并且**填了 CDK 才走核对），核对那一段在 `_press_cdk()` 里。"""
        import app_settings
        import mirrorchyan

        choice = "cn" if str(value or "") == "cn" else "global"
        app_settings.set_value(mirrorchyan.CHANNEL_KEY, choice)
        #: ⚠ 第 118 轮：`settings.js:66-78` —— 选「国内渠道」那一下弹 `#mirror-notice`
        #: （`:797-804` 那个 dialog，两段说明 + 「不再提示」/「关闭」），点过「不再提示」
        #: 以后记 `mirrorchyan.NOTICE_KEY`、不再弹。壳里以前只有那一句 toast
        if choice == "cn" and app_settings.get(mirrorchyan.NOTICE_KEY) is not True:
            self._mirror_notice()
        return "已改用国内渠道（Mirror酱）" if choice == "cn" else "已改用国际渠道"

    def _mirror_notice_dialog(self):
        """`:797` 那个 `<dialog id="mirror-notice">`（**建、不弹**，同 `_move_existing_dialog`）。"""
        old = getattr(self, "_mirror_box", None)
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        box = MirrorNoticeDialog(self.window() if self.window() is not None else self)
        self._mirror_box = box
        return box

    def _mirror_notice(self):
        """选「国内渠道」时弹一次（点过「不再提示」就不弹）。"""
        import app_settings
        import mirrorchyan

        box = self._mirror_notice_dialog()
        box.asked_never.connect(lambda: app_settings.set_value(mirrorchyan.NOTICE_KEY, True))
        box.exec()
        return box

    def _press_cdk(self, value=None):
        """CDK 那一格（`settings.html:592` 那个 `#cdk-input`）+「清除 CDK」（`:607`）。

        网页那边是同一个 form POST 给 `/update/channel`（`panel_update.update_channel`）：
        `clear=1` 清；填了并且渠道是国内 → `clean_cdk()` 洗一遍 → 存 → `check_cdk()`
        核对一次，结果写进设置、那行状态跟着变。留空就保留原来填的。"""
        import mirrorchyan

        word = str(value or "")
        if word.startswith("@"):
            word = word[1:]
        if word == "清除":
            app_settings.set_value(mirrorchyan.CDK_KEY, None)
            app_settings.set_value(mirrorchyan.CHECK_KEY, None)
            self.fill(collect())
            return "已清除 Mirror酱 CDK"
        typed = str(word or "").strip()
        if not typed:
            return None
        key = mirrorchyan.clean_cdk(typed)
        if key is None:
            return "没有保存：CDK 的格式不对（不能有空格，最长 128 个字符）"
        app_settings.set_value(mirrorchyan.CDK_KEY, key)
        result = mirrorchyan.check_cdk(key)
        if result["ok"]:
            expires = str(result.get("expires") or "").strip()
            return "CDK 有效" + (f"，到 {expires} 到期" if expires else "")
        return f"CDK 已保存，但没核对通过：{result.get('error') or '没通过'}"

    def _press_cue(self, name, value=None):
        """试听一声（`:190`）/ 选自己的文件（`:198`）/ 恢复默认（`:205`）。

        `press()` 把 `f"{键}@按钮字"` 的 `@` 那一段丢了（第 112 轮那句
        `head = str(key).split("@", 1)[0]`），所以哪一颗是按的**看不出来** ——
        这三行用第 6 格当第二、三颗按钮，`@` 后面那个词得传进来。
        `SettingRow` 那一支发的是 `f"{key}@选择文件"` / `f"{key}@恢复默认"`，
        `press()` 里补一句把尾巴留在 `value` 前面。"""
        import sounds

        word = str(value or "")
        if word.startswith("@"):
            word = word[1:]
        if word == "选择文件":
            return self._pick_cue(name)
        if word == "恢复默认":
            try:
                sounds.clear_custom(name)
            except Exception as error:  # noqa: BLE001
                return self._toast(f"没清掉：{error}")
            self.fill(collect())
            return "恢复默认：这一声用回默认的那套"
        try:
            ok = sounds.preview(name)
        except Exception as error:  # noqa: BLE001
            return self._toast(f"没响：{error}")
        return None if ok else "没响：这一声没有可用的文件"

    def _pick_cue(self, name):
        """「选择文件…」（`:198` 那个 form 里 `accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.opus,.flac"`）。

        ⚠ 网页那边是**窗口先转成 WAV**（`settings.html` 下面那段脚本 + `Web Audio`），
        再 multipart POST 给 `/settings/sound-file`；壳里直接选文件交给
        `sounds.save_custom()`（它自己收 `data` + `filename`，转码那一步在 `sounds` 里）。"""
        import sounds

        from PySide6.QtWidgets import QFileDialog

        path, _filter = QFileDialog.getOpenFileName(
            self, "选一个声音文件", "", "声音（*.mp3 *.wav *.m4a *.aac *.ogg *.opus *.flac）")
        if not path:
            return None
        raw = Path(path).read_bytes()
        try:
            sounds.save_custom(name, raw, Path(path).name)
        except Exception as error:  # noqa: BLE001 —— SoundFileError 也在里面
            return self._toast(f"没存上：{error}")
        self.fill(collect())
        return f"存好了：{Path(path).name}（转成 WAV 存在数据文件夹里，原来的文件不动）"

    def _press_theme(self, value=None):
        """主题那一行（`settings.html:33` 那个 `#theme-select`，第 114 轮补）。

        三档 `system` / `dark` / `light`，前两个走 `EvoWindow.apply_theme()`
        （`:1130` 那一支：`follow = theme == qt_theme.FOLLOW` → `qt_theme.follow_system()`
        挂 `colorSchemeChanged`），`system` 之外那一档和原来一样。
        `remember_theme()` 写进 `qt_theme.json`，下次启动读回来。

        ⚠ 侧边栏那颗按钮**不动**（`qt_app.py:144` 那个 `theme_btn` 只管 dark ↔ light 快速切换，
        `toggle_theme()` 里 `remember_theme` 一写就把 `system` 顶掉 —— 网页那边也是这个意思：
        `<select>` 是三档、右上角那颗是快捷切换）。"""
        want = str(value or "").strip()
        if want not in (qt_theme.FOLLOW, "dark", "light"):
            return "没保存：认不出这个主题"
        window = self.window()
        if window is self:
            #: ⚠ 第 114 轮：`QWidget.window()` 在**没挂进窗口**的控件上返回**它自己**
            #: （`current_theme()` 那一支同一个坑、那个当场 RecursionError）。测试和
            #: `qt_shots --keys settings.page` 都是直接 new 出来不挂窗口的 →
            #: `getattr(self, "apply_theme")` 拿到的是**设置页自己那个零参数的**
            #: → `setter(want)` 当场 `TypeError: apply_theme() takes 1 positional argument
            #: but 2 were given`。走没窗口那一档：换 app 那一层 + 记进 json + 自己重画
            actual = want if want in qt_theme.THEMES else qt_theme.DEFAULT_THEME
            app = QApplication.instance()
            if app is not None:
                qt_theme.apply(app, actual)
            self._theme = actual
            self.apply_theme()
            qt_theme.remember_theme(self, want)
            return {"system": "跟随系统", "dark": "黑夜", "light": "白天"}[want]
        setter = getattr(window, "apply_theme", None)
        if setter is None:
            return "没保存：这一行要在窗口里才换得了主题"
        setter(want)
        qt_theme.remember_theme(window, want)
        return {"system": "跟随系统", "dark": "黑夜", "light": "白天"}[want]

    def _press_move(self, _value=None):
        """更改数据位置…（`data/move.html` 那个三步 → `/data/check` + `/data/move`）。

        网页那边先 POST 一次「检查能不能搬」、回到设置页显示结果和「开始搬」；
        壳里一个文件夹对话框 + 一次 `data_move.check` 就够：有问题写清楚，没问题就搬。"""
        import data_move
        from PySide6.QtWidgets import QFileDialog
        from paths import DATA_DIR

        folder = QFileDialog.getExistingDirectory(self, "选择新的数据文件夹", str(Path(DATA_DIR)))
        if not folder:
            return None
        #: `:339` `data-busy="正在检查…"`：壳里 `check()` 是同步的（读两个目录、数一遍库），
        #: 网页那边那颗按钮转圈的那一会儿，壳里就是这颗提示
        self._toast(MOVE_CHECK_BUSY)
        got = data_move.check(folder)
        problem = got.get("problem")
        if problem:
            return self._toast(f"没搬：{problem}")
        #: ⚠ 第 118 轮：`data/move.html:356-363` 那一支**整块没有** —— `check()` 回的
        #: `existing`（那个文件夹里已经有一份 Evo 的数据）没人看，直接 `start()` 盖过去。
        #: 网页那边先问一句：三片说明 + 一颗「改用那份数据」（`use_existing=1`）
        #: ⚠ 第 125 轮：`:366-376` 确认那一屏也一起落了（原来只是颗 toast）—— 网页是
        #: `/data/check_data_move` 回到设置页显示 `c` 那一块，壳里是同一个框的第二态
        return self._ask_move(folder, got)

    def _ask_move(self, folder, got):
        """`:356-376` 那一屏：确认「数据会搬到 X（约 N MB，那个盘还剩 N GB）」。

        目标文件夹里已经有一份数据的话（`:357` 那一支）多一颗「改用那份数据」。
        框建在 `_move_existing_dialog()` 里（缓存挂在 `_move_box`，铁律 3 那个爹的教训）。"""
        box = self._move_existing_dialog()
        box.set_confirm(got.get("target"), folder, got.get("size_mb"), got.get("free_gb"),
                        videos=bool(got.get("videos")) if got.get("videos") is not None else None,
                        existing=(existing_text(got.get("target"), got["existing"])
                                  if got.get("existing") is not None else None))
        result = box.exec()
        picked = box.got()
        #: ⚠ `_start_move` 认的是 `self._move_use_existing`（第 118 轮那一支留的），
        #: 框里按的是哪一颗得记在这儿 —— 不记就永远 `use_existing=False`，
        #: 「改用那份数据」白按
        self._move_use_existing = bool(picked["use_existing"])
        return self._start_move(picked["folder"] or folder, got) if result else None

    def _start_move(self, folder, got=None):
        """真搬（`data_move.start`）。`use_existing` 那一档由 `_ask_existing` 传进来。"""
        import data_move

        got = got or {}
        #: `:359` / `:370` `data-busy="正在准备…"` + `:368` 那一句（约 N MB / 那个盘还剩 N GB）
        self._toast(MOVE_PREPARE_BUSY)
        try:
            data_move.start(folder, use_existing=bool(self._move_use_existing))
        except data_move.MoveError as error:  # noqa: BLE001  有东西挡着（比如正在录）
            return self._toast(f"没开始搬：{error}")
        self._move_use_existing = False
        return self._toast(move_text(got.get("target") or folder, got.get("size_mb"), got.get("free_gb"))
                           + "。搬的时候 Evo 会关掉再自动打开，搬好后自己重新打开。")

    def _move_existing_dialog(self):
        """`:356-363` 那个框（**建、不弹** —— 探针和测试按铁律 2 只看控件不 `exec()`）。

        ⚠ 弹窗别弹在子控件里（铁律 3）：爹给 `self.window()`，跟 `SupportDialog` 一样；
        缓存挂在 `_move_box` 上（**不叫** `_move_existing_dialog`，方法名撞属性名那个教训）。
        """
        old = getattr(self, "_move_box", None)
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        box = MoveExistingDialog(self.window() if self.window() is not None else self)
        self._move_box = box
        return box

    def _ask_existing(self, target, existing, folder=""):
        """`:356-363` 那一支单拿出来问一句（第 118 轮那个入口；第 125 轮起 `_press_move`
        走 `_ask_move`，这一支留着给「只问一句、先不报大小」的调用方 —— 探针和测试用它）。"""
        box = self._move_existing_dialog()
        box.set_text(existing_text(target, existing))
        result = box.exec()
        picked = box.got()
        return self._start_move(picked["folder"] or folder, {}) if result else None

    def _press_phone(self, _value=None):
        """传到手机（`phone_transfer.html` → `PhoneTransferDialog`：一次性二维码 + 网卡下拉）。

        ⚠ 第 148 轮（PR #297 评审）：原来只建框 `exec()`——**没人起会话**，`set_ready(False)`
        把二维码和重新生成按到框外，扫个寂寞。网页 `phone_transfer.js` 那套：
        打开 → start（选网卡 + 生成二维码）→ 每秒 poll state → sent/失效翻状态字；
        重新生成、换网卡各 start 一次；关框 cancel。"""
        import io
        import time

        import phone_transfer
        import qt_cloud
        import qt_notices_small
        import storage
        from PySide6.QtCore import QTimer

        adapters = phone_transfer.interfaces()  # ip → (name, _)
        adapter_list = [{"ip": ip, "name": name} for ip, (name, _) in adapters.items()]
        dialog = qt_notices_small.PhoneTransferDialog(self.window() if self.window() is not None else self,
                                                     adapters=adapter_list)
        dialog.apply_theme()
        state = {"transfer": None, "session": 0, "timer": None}

        def finish(message, again):
            """JS 那个 `finish()`：收二维码、写状态、看要不要露「重新生成」。"""
            if state["timer"] is not None:
                state["timer"].stop()
            dialog.qr.setVisible(False)
            dialog.retry.setVisible(bool(again))
            dialog.status.setText(str(message))
            dialog.status.setVisible(True)

        def stop():
            state["session"] += 1
            if state["timer"] is not None:
                state["timer"].stop()
                state["timer"] = None
            if state["transfer"] is not None:
                state["transfer"].stop()
                state["transfer"] = None

        def poll(session_id, deadline):
            timer = QTimer(dialog)

            def tick():
                transfer = state["transfer"]
                if session_id != state["session"] or transfer is None:
                    timer.stop()
                    return
                got = transfer.state()
                remaining = deadline - time.monotonic()
                if got == "sent":
                    finish("已发送，请在手机上查看导入结果。", True)
                elif got != "waiting" or remaining <= 0:
                    finish("二维码已失效，请重新生成。手机扫了却连不上的话，看看手机和电脑是不是"
                           "连着同一个 Wi-Fi，或者 Windows 防火墙有没有拦住 Evo。", True)

            timer.timeout.connect(tick)
            timer.start(1000)
            state["timer"] = timer

        def start():
            stop()
            session_id = state["session"]
            dialog.qr.setVisible(False)
            dialog.retry.setVisible(False)
            dialog.status.setText("正在生成二维码…")
            dialog.status.setVisible(True)
            name = dialog.current_adapter()
            ip = next((a["ip"] for a in adapter_list if a["name"] == name),
                      next(iter(adapters), ""))
            if ip not in adapters:
                finish("电脑没有可用的局域网地址，请检查网络连接。", True)
                return
            buf = io.StringIO()
            if not storage.write_csv(self._conn(), buf):
                finish("这台电脑还没有可传输的战绩。", True)
                return
            payload = buf.getvalue().encode("utf-8-sig")
            if len(payload) > phone_transfer.MAX_BYTES:
                finish("战绩超过 16 MB，无法导入当前版本的 App。", True)
                return
            try:
                transfer = phone_transfer.Transfer(ip, adapters[ip][1], payload)
            except (OSError, ImportError):  # 路由 :213-215 那一支
                finish("暂时无法开启传输，请检查网络，然后重试。", True)
                return
            state["transfer"] = transfer
            if session_id != state["session"]:  # start 期间被 cancel/新 start 顶掉
                transfer.stop()
                return
            dialog.set_qr(qt_cloud.svg_pixmap(transfer.svg(), size=220),
                          f"等待手机扫码 · 二维码 {phone_transfer.TTL // 60} 分钟内有效")
            poll(session_id, time.monotonic() + phone_transfer.TTL)

        dialog.asked_generate.connect(start)
        dialog.asked_retry.connect(start)
        dialog.finished.connect(lambda _result=None: stop())
        start()  # 网页 `open.onclick` 就是开框即 start(true)
        dialog.exec()
        return dialog

    def _press_clean_shots(self, _value=None):
        """删掉留下的截图（`/settings/clean-shots` → `screenshots.clean_up`）。

        ⚠ 第 153 轮：`settings.html:454` 那个 form 带 `data-busy="正在清理…"` —— 网页那边按下之后
        按钮换字 + 禁掉；壳里 busy 包在块里那颗「删除截图」上（两个入口都走这儿：窗口层
        `_asked_clean` 确认完那一条、`asked_delete` 直接删那一条）。"""
        import screenshots

        if screenshots.in_project():
            return self._toast("源码运行时不删截图（怕删掉测试集）。")
        conn = self._conn()
        block = self.shots_block()
        button = getattr(block, "button", None) if block is not None else None
        if button is not None:
            import qt_clips

            return qt_clips.press_busy(button, CLEAN_BUSY, lambda: self._clean_shots(conn))
        return self._clean_shots(conn)

    def _clean_shots(self, conn):
        """真删那一截（`screenshots.clean_up` + 一句 flash）。"""
        import screenshots

        done = screenshots.clean_up(conn)
        left = screenshots.cleanable(conn)
        stuck = left.deleted + left.converted
        if done.deleted or done.converted:
            parts = ([f"删除 {done.deleted} 张截图"] if done.deleted else []) + (
                [f"把 {done.converted} 张总结页截图转成了 JPG"] if done.converted else [])
            text = f"已{'，'.join(parts)}，腾出 {size_text(done.freed)}"
            text += (f"。还有 {stuck} 张没处理（可能正被别的程序打开），关掉后再试一次" if stuck else "")
            self.reload_shots()
            return self._toast(text)
        if stuck:
            return self._toast(f"{stuck} 张截图没处理（可能正被别的程序打开），关掉后再试一次")
        self.reload_shots()
        return self._toast("没有可以删的截图")

    def _press_clear(self, _value=None):
        """清空全部数据（`/settings/clear`）：先备份一份数据库，再删；截图不删。"""
        import storage
        from panel_common import db_path
        from PySide6.QtWidgets import QMessageBox

        conn = self._conn()
        #: ⚠ 第 146 轮（PR #297 评审 #1）：写之前核归属——窗口的连接可能还是启动时开的
        #: 主库（登录隔离库那一刻没接上窗口重建）。账户解析出来的库和连接实际开着的不是
        #: 一个，先让窗口重连再拿连接；不然备份文件名按 B 算、内容和删除都落在 A 上。
        #: ⚠ 第 149 轮（Relogys 第 12 轮复审）：核不了归属**不接着走**——这是清空全部
        #: 那颗按钮，核不出要清哪个库就不清（原来 `except: pass` 拿着旧连接往下走，
        #: fail-open：视图在 B、连接在 A，清掉的是 A）
        scoped = True
        try:
            from account_store import active_db

            want = Path(active_db(storage.DB_PATH)).resolve()
            got = Path(db_path(conn)).resolve()
            if want != got:
                hook = getattr(self.window(), "reconnect_db", None)
                if callable(hook):
                    hook()
                    conn = self._conn()
        except Exception:  # noqa: BLE001
            scoped = False
        if not scoped:
            return self._toast("核不出要清空的是哪个库：关掉设置再开一次，再试。")
        total = storage.query_matches(conn, limit=1)[1]
        if not total:
            return self._toast("没有可清空的战绩")
        box = QMessageBox(self.window() if self.window() is not None else self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("清空全部数据")
        #: ⚠ 第 118 轮：`:459-460` 那个 `onsubmit="return confirm(…)"` 是
        #: 「确定清空全部 N 局战绩吗？\\n清空前会自动备份一份数据库。」——
        #: 壳里自己编了「清空全部 N 局战绩？」+「清空前先把数据库备份一份；截图不删。」
        #: （f-string 那个占位符正好把「确定清空全部」和后面的数字切开，所以模板那片对得上）
        box.setText(f"确定清空全部 {total} 局战绩吗？" + CLEAR_CONFIRM_TAIL)
        box.setInformativeText("清空前先把数据库备份一份；截图不删。")
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return None
        path = Path(db_path(conn))  # ⚠ 第 150 轮：问**正在清的那条连接**，不二次解析（隔离库备份名跟着走）
        backup = path.with_name(f"{path.name}.bak-clear-{__import__('datetime').datetime.now():%Y%m%d-%H%M%S}")
        #: ⚠ 第 153 轮：`settings.html:486` 那个 form 带 `data-busy="正在清空…"` —— busy 包在
        #: 「清空所有战绩」那一行右边的按钮上（`_hide_taken` 收的是 clean_shots 那一行，
        #: clear 这一行自己的按钮留着）
        section = self.section("data")
        row = section.rows.get("clear") if section is not None else None
        button = getattr(row, "widget", None) if row is not None else None
        if button is not None:
            import qt_clips

            qt_clips.press_busy(button, CLEAR_BUSY,
                                lambda: (storage.backup_db(conn, backup), storage.delete_all_matches(conn)))
        else:
            storage.backup_db(conn, backup)
            storage.delete_all_matches(conn)
        return self._toast(f"已清空 {total} 局战绩。清空前的数据备份在 {backup}")

    def _press_calibration(self, _value=None):
        """识别区域校准（`settings.html:287` 那一行，右边一颗「打开校准中心」）。

        壳里那一页在**工具页那一层栈**里（`EvoWindow.open_calibration()`：`show_page("tools.page")`
        → `root.open_tool("ui_calibration.page")`，那一壳第一次点才建）。"""
        opener = getattr(self.window(), "open_calibration", None)
        if opener is None:
            return self._toast("这一层壳里没有校准中心。")
        opener()
        return self

    def _press_seasons(self, _value=None):
        """录入历史赛季数据（`settings.html:309` 那句 `import_box`）：那一块挂在识别栏
        `seasons` 那行下面（第 82 轮 `attach_season` 接的）—— 这颗按钮就是「滚过去、把模式取回来」。"""
        block = self.season_block()
        if block is None:
            self.attach_season()
            block = self.season_block()
        if block is None:
            return self._toast("识别那一栏还没挂上录入赛季那一块。")
        section, _row = row_of("seasons")
        if section:
            self.select(section)
        self.reload_season()
        return block

    def _press_preview(self, value=None):
        """试听（`settings.html:193` 那个 `data-sound-preview` 表单 → `/settings/sound-preview`）。
        网页那边**每一声一颗按钮**（`name` 是隐藏字段）；壳里只有一行，
        值里带名字就放那个，没带就放第一声。"""
        import sounds

        name = str(value or "").strip()
        if name not in sounds.SOUNDS:
            name = next(iter(sounds.SOUNDS))
        return self._toast(f"{sounds.SOUNDS[name]}：{'放出来了' if sounds.preview(name) else '放不出来'}")

    # ---------- 试录 / 测试麦克风（第 83 轮）----------
    # 网页那边 `_settings_recording.html:786` 每 250 ms 读一次状态、下面挂个 `<video>`；
    # 麦克风那段还要把录好的 MP4 取回来按滑块音量放。壳里没那两个东西，改成
    # 「一颗 QTimer 读状态 + 那一行小字」，录完麦克风的直接放一遍。

    ACTIVE = ("starting", "recording", "saving")

    def _press_test(self, _value=None):
        """试录（`_settings_recording.html:87` → `/settings/recording/test` →
        `panel_recordings.recording_test`）。按已保存的设置录一段，手动停；临时文件不进录像库。"""
        import panel_recordings

        test = panel_recordings.recording_test
        problem = test.start()
        if problem:
            return self._toast(problem)
        self._toast("开始试录…")
        self._poll(test, {"starting": lambda s: "正在准备试录…",
                          "recording": lambda s: f"正在录制，已录 {int(s.get('elapsed') or 0)} 秒",
                          "saving": lambda s: "正在处理试录视频…"},
                   done=lambda s: self._toast(f"试录完成 · {s.get('summary') or '存好了'}"))
        return test

    def _press_mic_test(self, _value=None):
        """测试麦克风（`/settings/recording/mic-test` → `panel_recordings.mic_test`）：
        录 `MIC_TEST_SECONDS` 秒，录完放一遍给自己听。设备取设置里存的那个。"""
        import app_settings
        import panel_recordings
        from panel_recordings import recorder

        test = panel_recordings.mic_test
        device = app_settings.get(recorder.MIC_DEVICE_KEY, "")
        problem = test.start(device or "")
        if problem:
            return self._toast(problem)
        self._toast("正在准备麦克风…")

        def play(_status):
            self._toast("录好了，放一遍")
            self._play_file(test.path)

        self._poll(test, {"starting": lambda s: "正在准备麦克风…",
                          "recording": lambda s: f"在录，音量 {round(float(s.get('level') or 0) * 100)}%"},
                   done=play)
        return test

    def _play_file(self, path):
        """放一个文件（麦克风采回来的 MP4：画面是空的，声音是 AAC）。没有 QtMultimedia 就算了。"""
        if path is None:
            return None
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtCore import QUrl
        except Exception:  # noqa: BLE001  Essentials 里应该有，装坏了也不该炸
            return None
        player = getattr(self, "_mic_player", None)
        if player is None:
            player = QMediaPlayer(self)
            player.setAudioOutput(QAudioOutput())
            self._mic_player = player
        player.setSource(QUrl.fromLocalFile(str(path)))
        player.play()
        return player

    def _poll(self, target, texts, done=None, interval=500):
        """每秒两次读 `target.status()`，状态没变就写同一行字，done / error / discarded 停。

        `target` 是 `panel_recordings.recording_test` 或 `mic_test`（都有 `status()`）。
        网页那边是 250 ms 一次 + 一个 `<video>`；壳里 500 ms 够用（状态就四五种）。"""
        from PySide6.QtCore import QTimer

        timer = getattr(self, "_test_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(interval)
            timer.timeout.connect(self._poll_tick)
            self._test_timer = timer
        elif timer.isActive():
            timer.stop()
        self._test_target = target
        self._test_texts = texts
        self._test_done = done
        timer.start()
        return timer

    def _poll_tick(self):
        target = getattr(self, "_test_target", None)
        if target is None:
            return
        try:
            status = target.status()
        except Exception:  # noqa: BLE001  读不了就停，别一直报错
            self._test_timer.stop()
            return
        state = str(status.get("state") or "idle")
        if state in self.ACTIVE:
            say = self._test_texts.get(state)
            self._toast(say(status) if say is not None else state)
            return
        self._test_timer.stop()
        if state == "done" and self._test_done is not None:
            return self._test_done(status)
        if state == "error":
            return self._toast(f"没录成：{status.get('error') or '不知道'}")
        if state == "discarded":
            return self._toast("试录已丢弃")
        return None

    def _conn(self):
        """连库（第 83 轮补）：窗口那一个优先，没有就自己开一个。

        ⚠ 不写 `panel_common.db()` —— 那是 **Flask 那一档**（`current_app` 上下文里查库），
        壳里没有 request、没有 app context，第一句就 `RuntimeError: Working outside of
        application context`。同一个坑第 9 类：`panel_account.me_view()`、`panel_share.share_url()`
        那一批都靠 `has_app_context()` 缝过，这两个是新加的、没缝。
        """
        conn = getattr(self.window(), "_conn", None)
        if conn is not None:
            return conn
        import sqlite3
        from panel_common import db_path

        return sqlite3.connect(str(db_path()))

    def _toast(self, message):
        """一行小结果（网页那边是那一行按钮下面的说明文字）。"""
        for section in self.pages.values():
            grid = getattr(section, "grid", None)
            if grid is None:
                continue
            note = getattr(section, "_toast_label", None)
            if note is None:
                from PySide6.QtWidgets import QLabel

                note = QLabel("")
                note.setObjectName("evoLoNote")
                note.setProperty("muted", True)
                note.setWordWrap(True)
                section._toast_label = note
                grid.addWidget(note, grid.rowCount(), 0)
            note.setText(str(message))
            break
        return message

    def select(self, category):
        """左列点一项（模板 7–27 行那个平滑滚动的壳里版：直接切页 + 高亮）。"""
        keys = [key for section in self.pages.values() for key in (section.category,)]
        if category not in keys:  # 认不出的分类回第一栏（active 也得跟着改，不然高亮对不上栈）
            category = keys[0] if keys else "general"
        self.stack.setCurrentIndex(keys.index(category))
        for name, button in self.nav_items.items():
            button.setChecked(name == category)
        self.active = category
        self.apply_theme()  # 高亮的颜色在 apply_theme 里刷，不刷就还是上一栏那个亮着
        # 网页 `base.html:501` 那个 `evoAutoCollapseSide`：设置页点分类那一下，
        # 侧边栏开着就收起（自动收起开着的时候）
        side = getattr(self.window(), "sidebar", None)
        if side is not None and hasattr(side, "auto_collapse_side"):
            side.auto_collapse_side()
        return category

    def active_category(self):
        return getattr(self, "active", "")

    def data(self):
        return self._data

    def section(self, category):
        return self.pages.get(category)

    def row(self, category, key):
        section = self.pages.get(category)
        return section.rows.get(key) if section else None

    def season_block(self):
        """识别栏 `seasons` 那行下面挂的录入赛季那一块（`settings.html:309`，第 82 轮补的接线）。"""
        return getattr(getattr(self, "pages", {}).get("recog"), "_season", None)

    def attach_season(self, mode=None):
        import qt_notices_small

        return qt_notices_small.attach_season(self, mode)

    def reload_season(self):
        """录入赛季那一块取真数（网页那边是 3 秒一次的 `/seasons/mode`，按 `import_should_reload`
        那三条规矩换那行字）。"""
        import qt_notices_small

        block = self.season_block()
        if block is None:
            return None
        got = qt_notices_small.season_mode()
        block.set_mode(got, on_settings=True)
        return got

    def shots_block(self):
        """数据栏下面挂的那一块截图统计（第 28 轮 `_shots.html` 那三块）。"""
        block = getattr(getattr(self, "pages", {}).get("data"), "_shots", None)
        return block

    def attach_shots(self, shots=None, locked_=False):
        import qt_shots

        return qt_shots.attach_block(self, shots, locked_)

    def reload_shots(self):
        """数据栏那一块截图统计取真数（2026-12-21 第 80 轮补的接线）。

        网页那边是 `/settings/shots` 那个**懒路由**：设置页先打开、两行写着「正在统计…」，
        页面上的脚本再来取，按 id 换掉（`panel_data.shots_usage`）。为什么这么分 ——
        `screenshots.usage()` 要走一遍 `captures/live/` 整个文件夹，几万张截图时要十几秒，
        2026-11-11 群友反映设置页「像点不进去」，就是它卡在 `showEvent` 里。
        壳里等价物就是 `showEvent` 之后 `QTimer.singleShot(0, …)`：不挡这一次 show。

        `ShotsBlock.asked` 那个信号是同一个口子的另一半（删完要重数，`delete_now()` 发它）；
        第 28 轮声明了信号、`delete_now` 也 emit 了，**全仓库没有一个 connect**。"""
        block = self.shots_block()
        if block is None or not block.busy():
            return block
        import qt_shots
        import screenshots

        #: ⚠ 第 118 轮：原来这儿自己 `screenshots.usage()` 又拼了一份六键字典，
        #: 和 `qt_shots.collect(conn)` 那份**重复**（`_shots.html` 那三个宏认的键就是
        #: `collect()` 那份）。换成一句 `collect()` —— 两个 `ShotsBlock`（usage + clean，
        #: twin 互指）都从这一份走，`error` / `count is None` 那两支也归 `counted()` 判
        try:
            block.set_shots(qt_shots.collect(self._shots_conn()), screenshots.in_project())
        except Exception:  # noqa: BLE001
            # 数不出来就当没数：留着「正在统计…」，别把整页带崩
            block.refresh()
        return block

    def _shots_conn(self):
        """截图统计要连库（`_other_db_refs` 要问「这张图有没有被哪一局引用」）。
        `SettingsPage` 的第一个参数是 parent 不是连接，所以自己开一个。"""
        import storage

        return storage.connect()

    def apply_theme(self):
        block = self.shots_block()
        if block is not None:
            block.apply_theme()
        self.apply_nav_theme()
        for section in self.pages.values():
            section.apply_theme()

    def apply_nav_theme(self):
        """八颗导航按钮：宽档左对齐圆角 6、≤679 药丸（`style_motion.css:84-86`）。"""
        colors = self.colors()
        pill = self._nav_pill()
        for name, button in self.nav_items.items():
            on = name == getattr(self, "active", "")
            radius = 999 if pill else 6
            pad = "6px 14px" if pill else "6px 10px"
            height = "min-height: 32px;" if pill else ""
            align = "center" if pill else "left"
            button.setStyleSheet(
                f"color: {colors['text'] if on else colors['muted']}; background: {colors['card'] if on else 'transparent'};"
                f" border: none; border-radius: {radius}px; padding: {pad}; {height}"
                f" text-align: {align}; font-size: 12px;")
            button.setCheckable(True)
            button.setChecked(on)
        return self

    def _apply_layout(self):
        """宽度变了看一眼要不要换档（≤679 右列挪到下面、≤528 行折成两行）。"""
        below = 0 < self.width() <= SETTING_SIDE_BELOW
        if below == self._side_below:
            return
        #: ⚠ 第 124/125 轮：`show()` 那一发 resize 里页面还没上映、`width()` 读到 0，
        #: 当场搬控件 → `0xC0000005`；`QTimer.singleShot(0)` 延后那一版离屏还是 `0xC0000003`
        #: （回调落在布局激活的路上）。第 125 轮换了做法：**不搬控件**、只翻 body 那一支的方向
        #: ⚠ 第 127 轮：**档位带进去**，别在回调里重新算 —— 那一发跑起来的时候页面可能正在
        #: 重新布局、`width()` 读到 0 → `below` 算成 False → 300 那一档又翻回宽档（测试抓的）
        self._side_below = below
        QTimer.singleShot(0, lambda: self._swap_side(below))

    def _nav_pill(self):
        """≤679 那一档九颗按钮变药丸（`style_motion.css:84-86`）。

        ⚠ `getattr`：`_relayout_nav(force=True)` 在 `__init__` 里建导航那一发就要跑，
        那会儿 `_side_below` 还没建（第 128 轮那个 `AttributeError`）。"""
        return bool(getattr(self, "_side_below", False))

    def _nav_rows(self):
        """药丸那一档**每行几颗**的清单（纯算，不动布局）。宽档回 `[]`（一列九行）。

        ⚠ 第 128 轮：从「一个数」改成「清单」—— 按最宽那颗算出每行放几颗，八颗就是 `[6, 2]`
        这种；清单没变就不摆格子。"""
        keys = list(self.nav_order)
        if not keys or not self._nav_pill():
            return []
        room = max(120, self.width() - 48)
        widest = max(self.nav_items[key].sizeHint().width() for key in keys) or 60
        per_row = max(1, (room + NAV_PILL_GAP) // (widest + NAV_PILL_GAP))
        rows, left = [], len(keys)
        while left > 0:
            rows.append(min(per_row, left))
            left -= per_row
        return rows

    def _nav_per_row(self):
        """第一行几颗（宽档回 0）—— `resizeEvent` 只比个数，不摆格子。"""
        rows = self._nav_rows()
        return rows[0] if rows else 0

    def _relayout_nav(self, force=False):
        """导航两档重摆：宽档一列九行、≤679 横着排折行（`flex-wrap: wrap`）。

        ⚠⚠ 第 128 轮：**每行一个嵌套 `QHBoxLayout`**，`QGridLayout` 只留一列（一行一个容器）。
        原来八颗全摆在 grid 的第一行 → 那一行**最小宽是八颗之和**（611）→ 整页最小宽 611、
        药丸那一档从 1052 一步跳 528 被夹回（拖着一路窄下去才没事）。一行一个容器以后
        **一行的最小宽 = 最宽那颗** → 整页最小宽回到一颗药丸。

        ⚠ 按钮在容器之间**挪**（`addWidget` 时它已经在别的布局里 = 挪过去）；行容器本身不动、
        不 `removeWidget`、不 `deleteLater`（铁律 32 + 第 124/125 轮那两发段错误那一族）。
        宽档走同一套：`[1] * 8` = 八行各一颗 = 看着就是一列。"""
        rows = self._nav_rows()
        if not force and rows == self.nav_rows:
            return
        #: ⚠ 第 128 轮：**清单先记**，再分支 —— 宽档那一支是 `return` 走的，写在后面就永远
        #: 留着药丸那一档的清单（第 128 轮那条「回宽档：清单 [7, 1]」的钉法抓的）
        self.nav_rows = rows
        if not rows:
            #: 宽档：一列九行，按钮直接回格子。⚠ 行容器也要**从格子里摘掉**（`takeAt`，
            #: 不 delete —— 留着下次用）：第 128 轮探针核的，不摘的话格子里 8 颗 + 2 个容器
            #: = 10 项，容器还占着第 0、1 行（抓图上导航上面多两条空白）
            while self.nav_box.count():
                self.nav_box.takeAt(0)
            for index, key in enumerate(self.nav_order):
                self.nav_box.addWidget(self.nav_items[key], index, 0)
            for box in self._nav_boxes:
                box.setVisible(False)
                box.setParent(self.nav_inner)
            self.nav_inner.setFixedWidth(NAV_W)
            self.apply_nav_theme()
            return self.nav_rows
        counts = rows
        while len(self._nav_boxes) < len(counts):
            box = QWidget()
            line = QHBoxLayout(box)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(NAV_PILL_GAP)
            self.nav_box.addWidget(box)
            self._nav_boxes.append(box)
        index = 0
        for row, count in enumerate(counts):
            line = self._nav_boxes[row].layout()
            #: ⚠ 第 128 轮抓图核的两发：一行尾巴要有一根弹簧（`QPushButton` 横向是 Preferred，
            #: 没弹簧就**摊满整行**、第 2 行三颗拉开到右边）；⚠ 弹簧**必须在最后** ——
            #: `addStretch` 第一发插的是第 0 项，八颗全被推到右边去（第二张抓图）
            tail = line.takeAt(line.count() - 1) if line.count() else None
            for key in self.nav_order[index:index + count]:
                #: ⚠ 已经在别的行容器里 → 这一发就是把它挪过来
                line.addWidget(self.nav_items[key])
            index += count
            line.addItem(tail) if tail is not None else line.addStretch(1)
        for row, box in enumerate(self._nav_boxes):
            box.setVisible(row < len(counts))
        #: ⚠ 铁律 40：`setFixedWidth` 两头一起钉 → 药丸那一档两头都放掉
        self.nav_inner.setMinimumWidth(0)
        self.nav_inner.setMaximumWidth(16777215)
        self.apply_nav_theme()
        return self.nav_rows

    def _swap_side(self, below=None):
        """`.settings-layout` 两档：宽档一行三格（`nav | main | side`）、≤679 三行一列。

        ⚠ **不搬控件** —— 第 124 轮那两版一个在 `resizeEvent` 里 `addWidget` 换格子、一个换父，
        两版都崩在 `show()` 那一发（`0xC0000005` / `0xC0000003`）。body 是 `QHBoxLayout`，
        `setDirection(TopToBottom)` 就把三格竖着排 = CSS 那个 `grid-template-areas` 三行一列，
        一个控件都不动、布局也不用重新认爹。

        ⚠ 挪下来那一档右列的**固定宽 300 得放掉**（不然最小宽还是 300 上下、528 照样进不来），
        换成吃满一行 + 最高 `SIDE_MAX_H` 内部滚动 —— 网页那一档 `.settings-side` 也是这个性质。"""
        below = (0 < self.width() <= SETTING_SIDE_BELOW) if below is None else bool(below)
        self._side_below = below
        self.body_layout.setDirection(QBoxLayout.Direction.TopToBottom if below
                                     else QBoxLayout.Direction.LeftToRight)
        #: ⚠ 第 127 轮：那一档的第二半 —— 导航九项横着排、折行、药丸（`_relayout_nav`）
        self._relayout_nav(force=True)
        if below:
            #: ⚠ `setFixedWidth` 是**两头一起钉**（min 和 max 都 300）→ 只放 min 没用，
            #: max 那 300 还在，第 125 轮探针量出来右列在 660 那一档还是 300 宽
            self.side_scroll.setMinimumWidth(0)
            self.side_scroll.setMaximumWidth(16777215)
            self.side_scroll.setMaximumHeight(SIDE_MAX_H)
            self.side_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        else:
            self.side_scroll.setFixedWidth(SIDE_W)
            #: ⚠ Qt 那个上限是 16777215，`0x7FFFFFFF` 会刷一行 `setMaximumSize` 警告（第 123 轮同族）
            self.side_scroll.setMaximumHeight(16777215)
            self.side_scroll.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):
        """两档一起在这里翻：≤679 右列挪到下面、≤528 行折成上下两行。

        `.setting { flex-direction: column }`（`style_motion.css:103`）· `.settings-layout`
        塌成一列（`style_motion.css:80-86`）。

        容器查询挂在 **`.page`** 上 → 壳里的等价物是**设置页整页宽度**，不是行宽
        （三列骨架把中间那一列压到 400 上下，按行宽判满窗也一直在折）。"""
        QWidget.resizeEvent(self, event)
        self._apply_layout()
        #: ⚠ 第 127 轮：每行几颗跟着宽度走（660 八颗一行、300 三颗一行）→ 每次 resize 算一下，
        #: 数字没变就是空跑。**变了要丢 `singleShot(0)`** —— 当场 `addWidget` 重摆格子照样是
        #: 段错误那一族（第 124/125 轮那两发），第一版当场摆，离屏跑到 `flip(300)` 那一发就崩
        #: ⚠⚠ 第 128 轮：`self.nav_per_row` 那个**属性**改名成清单 `self.nav_rows` 了 →
        #: 这里再写 `!= self.nav_per_row` 就是拿 int 比方法/属性没了（第 128 轮那个
        #: `AttributeError` 落在 `resizeEvent` 这个 C++ override 里 → 铁律 30 只印一行，
        #: 事件半处理 → `page_checks` 的 `show()` 直接 `0xC0000005`）
        if self._nav_rows() != self.nav_rows:
            QTimer.singleShot(0, self._relayout_nav)
        stacked = self.width() <= SETTING_STACKED_AT
        if stacked == self._page_stacked:
            return
        self._page_stacked = stacked
        _set_page_stacked(stacked)
        for row in self.findChildren(SettingRow):
            row.set_stacked(stacked)


__all__ += ["SwitchBox", "SettingRow", "SettingsSection", "SettingsPage"]

# 第 118 轮：「关于 Evo」那张卡 + 两个弹窗 + 那几处照抄的文案
__all__ += ["ABOUT_CARD_TITLE", "ABOUT_SOURCE_LINK", "ABOUT_FEEDBACK_BTN", "ABOUT_LOGS_BTN",
            "ABOUT_LOGS_SAVE_BTN", "ABOUT_SUPPORT_BTN", "PR_CLASSES", "PRINCIPLES_ROWS",
            "MIRROR_ARIA", "MIRROR_TEXT_1", "MIRROR_TEXT_2", "MIRROR_NEVER", "MIRROR_CLOSE",
            "MIRROR_NOTICE_KEY", "MOVE_EXISTING", "MOVE_CHECK_BUSY", "MOVE_PREPARE_BUSY",
            "MOVE_WILL_GO", "MOVE_SIZE_MB", "MOVE_SIZE_TINY", "MOVE_FREE", "move_text", "MOVE_EXISTING_UNKNOWN", "MOVE_EXISTING_GAMES",
            "MOVE_EXISTING_GAMES_NO_LAST", "MOVE_EXISTING_TITLE", "MOVE_USE_EXISTING", "MOVE_START", "MOVE_START_TAIL", "MOVE_CANCEL",
            "CLEAR_CONFIRM_TAIL", "PLATFORM_ACCOUNT_DESC", "PLATFORM_ACCOUNT_NAME", "SUPPORT_W",
            "existing_text", "AboutCard", "MirrorNoticeDialog", "MoveExistingDialog", "PARTNER_QR_ALT",
            "SIDE_W", "SETTING_STACKED_AT", "SETTING_SIDE_BELOW", "SIDE_MAX_H", "NAV_PILL_GAP"]
