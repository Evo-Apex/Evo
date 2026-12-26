# -*- coding: utf-8 -*-
"""第一次打开要问的那几件事（第 116 轮）：`base.html:82-405` 那一整块在壳里的样子。

网页那边是**七个页面顶上的提问卡**（`.card.ask-card`）+ **一个模态弹窗**（`#name-dialog`）
+ **顶部搬家提示条**（`.banner-info.move-banner`）+ **一条搬家结果的 flash**。
`base.html:80-400` 那三百来行里中文最多的一块，壳里**一行都没有** —— 全仓库 grep
`h-ask-update` / `ask_autostart` / `ask_old_data` / `ask_move` / `ask_stats` / `ask_source` /
`ask_platform_account` 只有 `code/panel_app.py` 一处（Flask 那一支的 `template_globals`），
`ask_desktop` / `ask_telemetry` 那两个函数（`installed.ask_desktop`、`telemetry.ask_source`）
在 `code/qt_*.py` 里零消费者。第 114 类里最大的一坨：
`tools/qt_copy.py --keys base.html --min 6` 那 37 条全在这儿。

## 顺序（照 `panel_app.py:243-252` 那一串 gate）

网页不是「弹出五个框」，是**七个布尔一个盖一个** —— 下面那一个要上面那一个已经答了才问
（模板注释里写着三遍：`:123`「比别的提问都先问」、`:171`「后面几个提问等它回答了再问」、
`:272`「前面的提问都答完了才问，一次只问一件事」）。所以 **`ask_pending()` 一次最多回一件**。

| 序 | 键 | 模板 | gate（`panel_app.py`） | 答完写哪儿 |
|---|---|---|---|---|
| 1 | `old_data` | `:124-144` | `old_data.offer()` | `old_data.use/decline` |
| 2 | `update_auto` | `:148-167` | `app_settings.get("update_auto") is None` | `app_settings.set_value` + 后台查一次 |
| 3 | `autostart` | `:172-199` | `autostart.remind_state()` | `autostart.enable/snooze/never_ask` |
| 4 | `desktop` | `:203-222` | `installed.ask_desktop()` | `installed.answer_desktop` |
| 5 | `telemetry` | `:227-246` | `telemetry.consent() is None` | `telemetry.set_consent` + 后台发一次 |
| 6 | `source` | `:274-288` | `telemetry.ask_source()` | `telemetry.set_source` |
| 7 | `platform_account` | `:250-269` | `platform_account.needs_prompt()` | `platform_account.set_enabled` |

第 1 个排最前面是因为**它一答就要重新打开 Evo**（`old_data.use` → `data_move.start(use_existing=True)`），
后面几问答的答案存在数据文件夹里、换了文件夹就没了（`panel_app.py:242` 那句注释）。
`old_data`（`:270` 的 `ask_autostart`）和 `source`（`:249`）还多一条 `request.endpoint == "overview"`——
壳里 `AskDialog` 是从窗口弹的、不看页，那一支当满足。

新玩家名那个弹窗（`:358-405`）**不在这条链上**：`panel_app.name_question()` 单独算的（`:292`），
有 2 个以上账号、又有没确认的账号时才弹，**比提问卡后弹、盖在上面**（网页是 `showModal()`）。

## 壳里怎么摆

一个 `AskDialog`（QDialog + `QStackedWidget`）：第 0 页是搬家那一块（`MoveBanner`，
`:91-116` 那四个 phase + `:86`/`:88` 那条一次性结果），第 1 页是那**一张**提问卡
（`AskCard`），第 2 页是新账号那一问（`NameAskCard`）。
答一件自动翻到下一页 —— 网页是 POST 回来重新渲染那一页，壳里没有「重新渲染」。

网页那七张卡是 `<form method="post">` 一颗按钮一个 form；壳里是
`answered = Signal(str, object)`（键 + 值）：确认那几颗按钮在框里，
`tools/qt_dead.py` 逐颗按会被模态卡住（铁律 4），所以**按下去发信号**，
写回走 `answer(key, value)`（照那几个路由那条路的默认实现），宿主接了信号可以自己再补
（`old_data` 那一支要重新打开 Evo）。

## 数据

七个 gate 全是纯函数（`autostart.remind_state()`、`old_data.offer()`、`telemetry.consent()`…），
壳里直接调。只有 `name_question()` 那个要 Flask（`g`、`session`、`db()`）—— 壳里版
`name_view(conn)` 走 `panel_common.display_accounts(storage.accounts(conn), conn)`
（`panel_common.account_view` 第 110 类那次已经给壳里留了 `conn` 那条路）。
「这个窗口里点过稍后再问」网页记在会话 cookie 里（`panel_game_accounts.py:189`），
壳里记在 `AskDialog._later` 上。

`tools/qt_copy.py --keys base.html --min 6`：37 条 → 0 条。
"""

from __future__ import annotations

import logging
import threading

# ---------- 界面字（照 base.html 抄；每条后面写模板行号）----------

#: `base.html:86` 那条 `.flash.flash-ok`（刚搬完 / 刚改用那份）。
#: `{{ '改' if move_result.kept else '搬' }}` 那个三元：`kept` 是「改用那份」
#: （`use_existing=True`，只改指路文件、没复制东西）—— 照抄，不统一成一个字
MOVE_KEPT_VERB = "改"
MOVE_MOVED_VERB = "搬"
#: `base.html:86` 主体（`kept` 那一支：原来位置的数据还在，不用了可以自己删掉）
#: ⚠ 第 119 轮：`数据文件夹已经` 那一头必须自己一段。`qt_copy` 模板侧走 `CJK.findall`
#: （`tools/qt_copy.py:282`，那把正则要求**每片以中文开头**）→ `:86` 那片是
#: 「数据文件夹已经」；壳侧走 `split_pieces()`（只按 `SPLIT` 切、不认中英边界）→
#: 一整句写下来是「数据文件夹已经{verb}到」一片，对不上。`{verb}` 挪进第二段就行
MOVE_OK_HEAD = "数据文件夹已经" + "{verb}到 {to}（{games} 局）。"
MOVE_OK_KEPT = "原来位置的数据还在 {src}，不用了可以自己删掉。"
#: `base.html:86` `left` 那一支：旧位置有几样没删掉
MOVE_OK_LEFT = "旧位置有几样没删掉（{left}），可以自己删：{src}。"
#: `base.html:86` 两支都没有那一支
MOVE_OK_CLEAN = "旧位置的数据已经删掉。"
#: `base.html:86` 尾巴那三句（录像不跟着搬，2026-12-10 定的）
MOVE_VIDEOS_THERE = "{videos} 个录像也在那里，别一起删了。"
MOVE_VIDEOS_KEPT = "{videos} 个录像没有搬，还在 {src}\\recordings。"
MOVE_VIDEOS_MOVABLE = "想在录像页里看，把 recordings 文件夹剪切到新位置。"

#: `base.html:88` 那条 `.flash.flash-error`（搬完了但新位置的库读不出来）。
#: ⚠ 那两句引号是**直的双引号**（`base.html:88` 内文，`0x22`）—— 下面 `:151`/`:206`/`:230`
#: 三处一样，模板里就是直的，照抄不换成弯的（这几行因此用单引号开字符串）
MOVE_ERROR = ('数据文件夹改到了 {to}，但那里的数据库读不出来，旧位置 {src} 的数据没有删。'
              '请在"设置"里打开数据文件夹，把 logs 里的 evo.log 发给我们。')

#: `base.html:97` copying（`auto=True` 时前面多那一小句：从 C 盘自动搬到程序旁边）
MOVE_COPYING_AUTO = "Evo 的默认数据位置改到了程序旁边，"
MOVE_COPYING = "正在把数据搬到 {target}"
#: `base.html:97` `use_existing` 那一支。模板原样是 `正在把数据{{ '' if use_existing else '搬' }}到`
#: → 「正在把数据**到** X」（少一个动词；`old_data.use()` 走的就是这一支，照抄不改）
MOVE_COPYING_EXISTING = "正在把数据到 {target}"
#: `base.html:101` 进度条右边那行
MOVE_PROGRESS_TEXT = "{percent}% · {done_mb} / {total_mb} MB"
#: `base.html:104` verifying
MOVE_VERIFYING = "正在核对搬过去的数据…"
#: `base.html:106` restarting（两态：`use_existing` 是「已经改好」）
MOVE_RESTARTING_DONE = "数据搬好了，Evo 正在重新打开…"
MOVE_RESTARTING_KEPT = "数据已经改好，Evo 正在重新打开…"
#: `base.html:108` failed
MOVE_FAILED = "数据没搬成：{error}。数据还在原来的位置，照常记录。"
#: `base.html:112` 失败那条上那颗（`data.dismiss_data_move`）
MOVE_DISMISS = "知道了"
#: `base.html:94` 那个 `data-move-poll`：这三个 phase 每半秒问一次进度
MOVE_PHASES_BUSY = ("copying", "verifying", "restarting")

#: `base.html:126` `#h-ask-old-data`
ASK_OLD_DATA_TITLE = "找到了你以前的战绩，要接着用吗？"
#: `base.html:127` `.setting-desc`（「最近一局」那一小句是 `{% if ask_old_data.last %}` 的）
ASK_OLD_DATA_DESC = ("现在这个 Evo 用的数据文件夹里还没有战绩。在 {path} 找到了以前的战绩："
                     "{games} 局，最近一局 {last}。接着用的话 Evo 会重新打开一下，以后都记在那里；"
                     "现在这个空的数据文件夹留着，不用可以自己删。")
ASK_OLD_DATA_DESC_NO_LAST = ("现在这个 Evo 用的数据文件夹里还没有战绩。在 {path} 找到了以前的战绩："
                             "{games} 局。接着用的话 Evo 会重新打开一下，以后都记在那里；"
                             "现在这个空的数据文件夹留着，不用可以自己删。")
#: `base.html:135` / `:141`
ASK_OLD_DATA_YES = "接着用以前的战绩"
ASK_OLD_DATA_NO = "不用了"

#: `base.html:150` `#h-ask-update`
ASK_UPDATE_TITLE = "要不要自动检查新版本和公告？"
#: `base.html:151`（末尾那对引号是直的，见 `MOVE_ERROR` 上面那条注）
ASK_UPDATE_DESC = ('开启后，Evo 开着时每 8 小时检查一次新版本、每 30 分钟看一次有没有开发者公告，'
                   '只下载官网上公开的版本号和公告文件，不发送任何战绩、截图或电脑信息。'
                   '有新版本时提醒你，下不下载由你决定。以后可以在"设置"里随时更改。')
#: `base.html:158` / `:164`
ASK_UPDATE_YES = "自动检查"
ASK_UPDATE_NO = "不用了"

#: `base.html:174` `#h-ask-autostart`（2026-12-02 用户定的说法；`Evo` 前后没空格也照抄）
ASK_AUTOSTART_TITLE = "是否选择开机自启Evo？"
#: `base.html:175`（网页那边「设置」是 `<a class="text-link">` 链到设置页）
#: ⚠ 第 119 轮三条切点（同 `MOVE_OK_HEAD` 那条注）：`:175` 模板那边是
#: 「Evo在后台静默运行，…拒绝之后，你仍然可以在`<a>设置</a>`里打开。」——
#: 模板侧 `CJK.findall` 把 `Evo` 和 `设置` 各切出去（那两条正则要求中文开头），
#: 所以壳里也要在 `Evo` 后面和 `设置` 前面各留一个切点
ASK_AUTOSTART_DESC = ("Evo" + "在后台静默运行，占用内存和CPU极少，只会在APEX开启时才会在前台工作。"
                      "拒绝之后，你仍然可以在" + "设置里打开。")
#: `base.html:182` / `:188` / `:195`（第三颗只有推迟过一次才有，`:190`）
ASK_AUTOSTART_ON = "开启"
#: `:188` 那颗按钮。`15` 是数字、模板侧 `CJK.findall` 从「天」开始找 → 片是「天之后提醒我」
ASK_AUTOSTART_LATER = "15" + "天之后提醒我"
ASK_AUTOSTART_NEVER = "永远不再提醒我"

#: `base.html:205` `#h-ask-desktop`
ASK_DESKTOP_TITLE = "要在桌面加一个 Evo 的快捷方式吗？"
#: `base.html:206`（网页那边「应用和功能」用的也是直的双引号）
ASK_DESKTOP_DESC = ('Evo 已经变成安装版：开始菜单里有 Evo，也可以在 Windows 的"应用和功能"里卸载。'
                    '程序和战绩都还在原来的位置。')
#: `base.html:213` / `:219`
ASK_DESKTOP_YES = "加上"
ASK_DESKTOP_NO = "不用了"

#: `base.html:229` `#h-ask-stats`
ASK_TELEMETRY_TITLE = "愿意发送匿名的对局数据，帮助改进 Evo 吗？"
#: `base.html:230`（网页那边「设置页」是 `<a>`，链到 `settings.page#stats`；「全体玩家」那对引号是直的）
ASK_TELEMETRY_DESC = ('同意后，Evo 会把你以后每一局的传奇、名次、击杀、伤害、RP、段位和识别情况'
                      '（队友的传奇、击杀、伤害也一样），以及电脑配置（显卡、CPU、内存、刷新率）'
                      '和 Evo 的使用情况（各页面用了多久、在哪个平台看直播、几点打游戏），'
                      '连同一个随机编号发给开发者，用来统计有多少人在用、改进 Evo；'
                      '汇总以后你可以在数据页"全体玩家"里看到。不发送游戏名、ID、截图、日志，'
                      '也不发送你看了哪位主播。以后随时可以在设置页里关闭。')
#: `base.html:237` / `:243`（两颗一样的样式，不引导点哪个）
ASK_TELEMETRY_YES = "同意"
ASK_TELEMETRY_NO = "不了"

#: `base.html:252` `#h-ask-platform-account`
ASK_PLATFORM_TITLE = "是否开启本机 Steam / EA 账号识别？"
#: `base.html:253`
ASK_PLATFORM_DESC = ("开启后，Evo 只在本机查看当前登录的 Steam / EA 客户端账号，用来区分同名小号"
                     "以及开箱、录像归属。不存账号编号原文，只存一串对照用的编码"
                     "（登录了 Evo 账户时会跟着云备份上传），不随匿名统计上传。"
                     "默认关闭，随时可在设置页开关。")
#: `base.html:260` / `:266`
ASK_PLATFORM_YES = "开启"
ASK_PLATFORM_NO = "暂不开启"

#: `base.html:276` `#h-ask-source`
ASK_SOURCE_TITLE = "你是从哪儿知道 Evo 的？"
#: `base.html:277` `#ask-source-desc`
ASK_SOURCE_DESC = "选一个就好，答案会跟匿名统计一起发给开发者，让我们知道该在哪儿多宣传。"
#: `base.html:286`（`value="skip"`）
ASK_SOURCE_SKIP = "跳过"
#: 六个选项的名字。网页是 `panel_app.py:86` 那个 `SOURCE_LABELS`（值见 `telemetry.SOURCES`）——
#: `panel_app` 拖着 flask + 九个 blueprint 一整条链，壳里只要这张表，抄一份
SOURCE_LABELS = (("bilibili", "B站"), ("douyin", "抖音"), ("xiaoheihe", "小黑盒"),
                 ("qq", "QQ群"), ("friend", "朋友"), ("other", "其他"))
#: 跳过那个值（`telemetry.py:101` 的 `SKIPPED`）
SOURCE_SKIPPED = "skip"

#: `base.html:370` `#h-name-dialog`（有局的那一支是「新的玩家名」）
NAME_TITLE_GAMES = "检测到新的玩家名"
NAME_TITLE_ACCOUNT = "检测到新的游戏账号"
#: `base.html:373`
NAME_DESC_GAMES = "Evo 在 {games} 局里认出了 {name}（最近一局：{last}）。"
#: `base.html:374`
NAME_DESC_GAMES_TAIL = "是同一个人改了名，还是另一个账号？回答之前，这几局先单独记在这个名字下。"
#: `base.html:376`（「N 次开箱」那一小句是 `{% if q.packs %}` 的）
NAME_DESC_ACCOUNT = "Evo 检测到新账号 {name}（{packs} 次开箱）。"
NAME_DESC_ACCOUNT_NO_PACKS = "Evo 检测到新账号 {name}。"
#: `base.html:377`
NAME_DESC_ACCOUNT_TAIL = "它和你已有的哪个游戏账号是同一个人，还是单独一个账号？"
#: `base.html:386` / `:387` 那几个候选（`similar` 那个「名字很像」是 `:387` 尾巴上的 `.choice-hint`）
NAME_CHOICE_SAME = "同一个人：{name} 改了名"
NAME_CHOICE_DESC = "{games} 局，最近一局 {last}"
NAME_CHOICE_HINT = " · 名字很像"
#: `base.html:394` / `:395` 最后那一项（`value="new"`）
NAME_CHOICE_NEW = "不是，这是另一个账号"
NAME_CHOICE_NEW_DESC = "单独记成一个账号，战绩和统计分开"
#: `base.html:399`（`q.more` 那一行）
NAME_MORE = "回答后还有 {more} 个新名字要确认。"
#: `base.html:401` / `:402`
NAME_LATER = "稍后再问"
NAME_OK = "确定"

# ---------- `answered` 那一支的键和值 ----------
#: 七个提问的键（顺序就是问的顺序）
ASK_KEYS = ("old_data", "update_auto", "autostart", "desktop", "telemetry", "source", "platform_account")
#: 新账号那一问
NAME_KEY = "name"
#: 新账号那一问的三个值：并到某个账号（账号编号）、单独一个、稍后再问
NAME_NEW = "new"
NAME_LATER_VALUE = "later"
#: 开机自启那一问的三个值（网页是三颗按钮三个 form）
AUTOSTART_ON = "on"
AUTOSTART_LATER = "later"
AUTOSTART_NEVER = "never"

#: 新名字和某个账号的名字这么像就提示「名字很像」（`panel_app.py:105` 那个 `SIMILAR_NAME`）
SIMILAR_NAME = 0.6

__all__ = [
    "MOVE_KEPT_VERB", "MOVE_MOVED_VERB", "MOVE_OK_HEAD", "MOVE_OK_KEPT", "MOVE_OK_LEFT", "MOVE_OK_CLEAN",
    "MOVE_VIDEOS_THERE", "MOVE_VIDEOS_KEPT", "MOVE_VIDEOS_MOVABLE", "MOVE_ERROR", "MOVE_COPYING_AUTO",
    "MOVE_COPYING", "MOVE_COPYING_EXISTING", "MOVE_PROGRESS_TEXT", "MOVE_VERIFYING",
    "MOVE_RESTARTING_DONE", "MOVE_RESTARTING_KEPT", "MOVE_FAILED", "MOVE_DISMISS", "MOVE_PHASES_BUSY",
    "ASK_OLD_DATA_TITLE", "ASK_OLD_DATA_DESC", "ASK_OLD_DATA_DESC_NO_LAST", "ASK_OLD_DATA_YES",
    "ASK_OLD_DATA_NO", "ASK_UPDATE_TITLE", "ASK_UPDATE_DESC", "ASK_UPDATE_YES", "ASK_UPDATE_NO",
    "ASK_AUTOSTART_TITLE", "ASK_AUTOSTART_DESC", "ASK_AUTOSTART_ON", "ASK_AUTOSTART_LATER",
    "ASK_AUTOSTART_NEVER", "ASK_DESKTOP_TITLE", "ASK_DESKTOP_DESC", "ASK_DESKTOP_YES", "ASK_DESKTOP_NO",
    "ASK_TELEMETRY_TITLE", "ASK_TELEMETRY_DESC", "ASK_TELEMETRY_YES", "ASK_TELEMETRY_NO",
    "ASK_PLATFORM_TITLE", "ASK_PLATFORM_DESC", "ASK_PLATFORM_YES", "ASK_PLATFORM_NO", "ASK_SOURCE_TITLE",
    "ASK_SOURCE_DESC", "ASK_SOURCE_SKIP", "SOURCE_LABELS", "SOURCE_SKIPPED", "NAME_TITLE_GAMES",
    "NAME_TITLE_ACCOUNT", "NAME_DESC_GAMES", "NAME_DESC_GAMES_TAIL", "NAME_DESC_ACCOUNT",
    "NAME_DESC_ACCOUNT_NO_PACKS", "NAME_DESC_ACCOUNT_TAIL", "NAME_CHOICE_SAME", "NAME_CHOICE_DESC",
    "NAME_CHOICE_HINT", "NAME_CHOICE_NEW", "NAME_CHOICE_NEW_DESC", "NAME_MORE", "NAME_LATER", "NAME_OK",
    "ASK_KEYS", "NAME_KEY", "NAME_NEW", "NAME_LATER_VALUE", "AUTOSTART_ON", "AUTOSTART_LATER",
    "AUTOSTART_NEVER", "SIMILAR_NAME", "move_result_text", "move_phase_text", "move_progress_text",
    "move_state", "old_data_desc", "name_desc", "ask_pending", "asks", "name_view", "answer",
    "answer_note", "answer_name", "busy",
]


# ---------- 纯逻辑 ----------


def move_result_text(result):
    """`base.html:82-89` 那两条（刚搬完 / 刚改用那份，只显示一次）。没有结果返回 `""`。

    `result` 是 `data_move.take_result()` 那一份：`{"ok", "to", "from", "games", "kept", "left",
    "videos", "videos_movable"}`。`ok` 假的走 `:88` 那条红字（新位置的库读不出来）。"""
    if not result:
        return ""
    to, src = str(result.get("to") or ""), str(result.get("from") or "")
    if not result.get("ok"):
        return MOVE_ERROR.format(to=to, src=src)
    text = MOVE_OK_HEAD.format(verb=MOVE_KEPT_VERB if result.get("kept") else MOVE_MOVED_VERB,
                               to=to, games=result.get("games", 0))
    left = result.get("left")
    if result.get("kept"):
        text += MOVE_OK_KEPT.format(src=src)
    elif left:
        text += MOVE_OK_LEFT.format(left="、".join(str(one) for one in left), src=src)
    else:
        text += MOVE_OK_CLEAN
    videos = result.get("videos")
    if videos:
        text += (MOVE_VIDEOS_THERE.format(videos=videos) if (result.get("kept") or left)
                 else MOVE_VIDEOS_KEPT.format(videos=videos, src=src))
    if result.get("videos_movable"):
        text += MOVE_VIDEOS_MOVABLE
    return text


def move_phase_text(job):
    """`base.html:96-113` 那四个 phase 各一句。没在搬返回 `""`。

    `job` 是 `data_move.state()` 那一份：`{"phase", "target", "percent", "done_mb", "total_mb",
    "error", "auto", "use_existing"}`。"""
    if not job:
        return ""
    phase = job.get("phase")
    if phase == "copying":
        head = MOVE_COPYING_AUTO if job.get("auto") else ""
        key = MOVE_COPYING_EXISTING if job.get("use_existing") else MOVE_COPYING
        return head + key.format(target=job.get("target", ""))
    if phase == "verifying":
        return MOVE_VERIFYING
    if phase == "restarting":
        return MOVE_RESTARTING_KEPT if job.get("use_existing") else MOVE_RESTARTING_DONE
    if phase == "failed":
        return MOVE_FAILED.format(error=job.get("error", ""))
    return ""


def move_progress_text(job):
    """`base.html:101` 进度条右边那行：`N% · 已搬 / 一共 MB`。不在 copying 时返回 `""`。"""
    if not job or job.get("phase") != "copying":
        return ""
    return MOVE_PROGRESS_TEXT.format(percent=job.get("percent", 0), done_mb=job.get("done_mb", 0),
                                     total_mb=job.get("total_mb", 0))


def move_state():
    """`data_move.state()` 那一份（源码运行、没接 `connect()` 时是 None）。"""
    try:
        import data_move

        return data_move.state()
    except Exception:  # noqa: BLE001
        return None


def busy(job=None):
    """在搬（三个 phase 之一）—— `:94` 那个 `data-move-poll` 的判据。"""
    phase = (job if job is not None else move_state()) or {}
    return phase.get("phase") in MOVE_PHASES_BUSY


def old_data_desc(found):
    """`base.html:127` 那一句。没有 `last` 就不写「最近一局」。"""
    if not found:
        return ""
    if found.get("last"):
        return ASK_OLD_DATA_DESC.format(path=found.get("path", ""), games=found.get("games", 0),
                                        last=found["last"])
    return ASK_OLD_DATA_DESC_NO_LAST.format(path=found.get("path", ""), games=found.get("games", 0))


def name_desc(question):
    """`base.html:371-379` 那个 `#name-dialog-desc`：两支（有局的是玩家名、没局的是账号）。

    ⚠ `:399` 那句「回答后还有 N 个新名字要确认。」**不在这一段里** —— 模板里它是 `</fieldset>`
    后面自己一个 `<p class="dialog-desc">`，壳里是 `NameAskCard.more` 那个 label。"""
    if not question:
        return ""
    if question.get("games"):
        return (NAME_DESC_GAMES.format(games=question.get("games", 0), name=question.get("name", ""),
                                       last=question.get("last", "")) + NAME_DESC_GAMES_TAIL)
    head = NAME_DESC_ACCOUNT if question.get("packs") else NAME_DESC_ACCOUNT_NO_PACKS
    return head.format(name=question.get("name", ""), packs=question.get("packs", 0)) + NAME_DESC_ACCOUNT_TAIL


def ask_pending(conn=None):
    """该问哪一件、带什么数据（`panel_app.py:243-252` 那一串 gate 的壳里版）。

    **一次最多一件**（下面那一个要上面那个答了才问）。`[(键, 数据)]`，没有可问的返回 `[]`。
    `conn` 给壳里用（新账号那一问要读库）。"""
    try:
        import old_data

        found = old_data.offer()
    except Exception:  # noqa: BLE001 没接 `connect()` 时 `supported()` 是 False
        found = None
    if found:  # 它一答就重新打开 Evo，别的等它答完（`panel_app.py:242`）
        return [("old_data", found)]
    if not asked_update():
        return [("update_auto", {})]
    start = autostart_ask()
    if start:
        return [("autostart", start)]
    if desktop_ask():
        return [("desktop", {})]
    if telemetry_consent() is None:
        return [("telemetry", {})]
    if source_ask():
        return [("source", {})]
    if platform_ask():
        return [("platform_account", {})]
    return []


def asked_update():
    """`app_settings.get("update_auto") is None`：还没问过要不要自动检查（`panel_app.py:244`）。"""
    try:
        import app_settings

        return app_settings.get("update_auto") is not None
    except Exception:  # noqa: BLE001
        return True


def autostart_ask():
    """`autostart.remind_state()`（`panel_app.py:317` 那个 `ask_autostart` 就是它）。"""
    try:
        import autostart

        return autostart.remind_state()
    except Exception:  # noqa: BLE001
        return None


def desktop_ask():
    """`installed.ask_desktop()`（`panel_app.py:246`）。"""
    try:
        import installed

        return bool(installed.ask_desktop())
    except Exception:  # noqa: BLE001
        return False


def telemetry_consent():
    """`telemetry.consent()`：True / False / None 还没问过。"""
    try:
        import telemetry

        return telemetry.consent()
    except Exception:  # noqa: BLE001
        return None


def source_ask():
    """`telemetry.ask_source()`：开了匿名统计、还没答过也没跳过（`panel_app.py:250`）。"""
    try:
        import telemetry

        return bool(telemetry.ask_source())
    except Exception:  # noqa: BLE001
        return False


def platform_ask():
    """`platform_account.needs_prompt()`（`panel_app.py:252`）。"""
    try:
        import platform_account

        return bool(platform_account.needs_prompt())
    except Exception:  # noqa: BLE001
        return False


# ---------- 提问卡那张表 ----------


def _ask_row(key, data):
    """一件 → `{"key", "title", "desc", "actions", "hint", "data"}`。

    `actions` 是 `[(值, 字, 样式)]`，样式 `primary` / `plain` / `text`
    （网页 `.btn.btn-primary` / `.btn` / `.btn-text`）。"""
    data = data or {}
    if key == "old_data":
        return {"key": key, "title": ASK_OLD_DATA_TITLE, "desc": old_data_desc(data), "data": data,
                "hint": data.get("blocked") or "",
                "actions": [(True, ASK_OLD_DATA_YES, "primary"), (False, ASK_OLD_DATA_NO, "plain")]}
    if key == "update_auto":
        return {"key": key, "title": ASK_UPDATE_TITLE, "desc": ASK_UPDATE_DESC, "data": data, "hint": "",
                "actions": [(True, ASK_UPDATE_YES, "primary"), (False, ASK_UPDATE_NO, "plain")]}
    if key == "autostart":
        actions = [(AUTOSTART_ON, ASK_AUTOSTART_ON, "primary"), (AUTOSTART_LATER, ASK_AUTOSTART_LATER, "plain")]
        if data.get("snoozed"):  # `:190`：推迟过一次才多这一颗（文字按钮，和「跳过」一样不抢眼）
            actions.append((AUTOSTART_NEVER, ASK_AUTOSTART_NEVER, "text"))
        return {"key": key, "title": ASK_AUTOSTART_TITLE, "desc": ASK_AUTOSTART_DESC, "data": data,
                "hint": "", "actions": actions}
    if key == "desktop":
        return {"key": key, "title": ASK_DESKTOP_TITLE, "desc": ASK_DESKTOP_DESC, "data": data, "hint": "",
                "actions": [(True, ASK_DESKTOP_YES, "primary"), (False, ASK_DESKTOP_NO, "plain")]}
    if key == "telemetry":
        # `:226` 「两个按钮一样的样式，不引导用户点同意」—— 两颗都是 plain
        return {"key": key, "title": ASK_TELEMETRY_TITLE, "desc": ASK_TELEMETRY_DESC, "data": data, "hint": "",
                "actions": [(True, ASK_TELEMETRY_YES, "plain"), (False, ASK_TELEMETRY_NO, "plain")]}
    if key == "source":
        actions = [(value, label, "plain") for value, label in SOURCE_LABELS]
        actions.append((SOURCE_SKIPPED, ASK_SOURCE_SKIP, "text"))
        return {"key": key, "title": ASK_SOURCE_TITLE, "desc": ASK_SOURCE_DESC, "data": data, "hint": "",
                "actions": actions}
    if key == "platform_account":
        return {"key": key, "title": ASK_PLATFORM_TITLE, "desc": ASK_PLATFORM_DESC, "data": data, "hint": "",
                "actions": [(True, ASK_PLATFORM_YES, "plain"), (False, ASK_PLATFORM_NO, "plain")]}
    return None


def asks(conn=None):
    """`ask_pending()` 那个配上标题、说明和按钮：`[一张卡]`（一件都没有时是 `[]`）。"""
    row = None
    for key, data in ask_pending(conn):
        row = _ask_row(key, data)
        break
    return [row] if row else []


# ---------- 新账号那一问（`panel_app.py:341-373` 的壳里版）----------


def name_view(conn=None):
    """`panel_app.name_question()` 的壳里版：要问的新玩家名 + 可以并到的账号。

    网页那边 `g` 缓存、`session.get("names_later")`、`db()` 三样都要 Flask。壳里：
    - 「这个窗口里点过稍后再问」记在 `AskDialog._later` 上（网页是会话 cookie）
    - 没有可合并的账号时直接当作一个账号（`:352-355` 那一支：原来的账号局都删光了）
    """
    from panel_common import display_accounts, time_text  # noqa: PLC0415  拉一条 flask 的链，用到才 import

    import storage

    try:
        everyone = display_accounts(storage.accounts(conn), conn)
    except Exception:  # noqa: BLE001  宿主没递 conn、库又读不出来（第 110 类那一族）—— 先不问这一件
        return None
    pending = [a for a in everyone if not a["confirmed"]]
    known = [a for a in everyone if a["confirmed"]]
    if not pending:
        return None
    new = pending[0]
    if not known:
        storage.answer_account(conn, new["id"])
        return None
    choices = []
    for one in known:
        choices.append({
            "id": one["id"], "name": one["display_name"], "games": one["games"], "last": time_text(one["last"]),
            "similar": max((storage.name_similarity(n, new["name"]) for n in one["names"]),
                           default=0.0) >= SIMILAR_NAME,
            "order": one["last"],
        })
    # 名字很像的排在前面，其余按最近玩过的排（`panel_app.py:364`）
    choices.sort(key=lambda one: (one["similar"], one["order"]), reverse=True)
    return {"id": new["id"], "name": new["name"], "games": new["games"], "packs": new.get("packs", 0),
            "last": time_text(new["last"]), "more": len(pending) - 1, "accounts": choices}


# ---------- 答完写哪儿（照 panel_app.py 那几个路由）----------


def _log():
    return logging.getLogger("evo").info


def answer_note(key, value, removed=None):
    """答完网页 flash 的那一句（`panel_settings.py` / `panel_data.py` 那几个 `flash(...)`，逐字抄）。
    壳里给宿主用（写进顶部那条 flash）。认不出、或者网页那边也不 flash 的，返回 `""`。

    `removed`：关掉平台账号识别时清掉了几个平台绑定（`game_accounts.clear_identities`）——
    `panel_settings.py:479` 那个路由按这个数分三种说法。"""
    if key == "old_data":
        # `panel_data.py:69-79`：`use=1` 那一支成功时不 flash（Evo 要重新打开了）
        return ('好的，接着用现在这个数据文件夹。以后想换，可以在"设置"→"数据与隐私"里改。' if not value else "")
    if key == "update_auto":
        return ('已开启自动检查：Evo 开着时每 8 小时检查一次新版本、每 30 分钟看一次有没有公告。' if value
                else '已关闭自动检查，也不再显示公告。需要时可以在设置页手动检查更新。')
    if key == "autostart":
        if value == AUTOSTART_ON:
            return "已开启开机自动启动：开机后 Evo 会在托盘里运行（不弹出窗口），打游戏时自动记录。"
        if value == AUTOSTART_LATER:
            import autostart  # noqa: PLC0415

            return (f'好的，{autostart.REMIND_DAYS} 天之后再提醒你。'
                    f'也可以随时在"设置"里打开开机自动启动。')
        return '以后不再提醒。需要时可以在"设置"里打开开机自动启动。'
    if key == "desktop":
        return "已在桌面加上 Evo 的快捷方式。" if value else ""
    if key == "telemetry":
        return ('已开启匿名统计：Evo 开着时每小时发送一次同意以后的新对局。谢谢你帮助改进 Evo！' if value
                else '好的，不发送。以后可以在"设置"里打开。')
    if key == "source":
        return "谢谢！" if value != SOURCE_SKIPPED else ""
    if key == "platform_account":
        if value:
            return "已开启自动识别本机 Steam / EA 账号（仅本机只读；登录了 Evo 账户时会跟着云备份上传）。"
        if not removed:  # 第一次问就选了不开、也没有绑定：网页说「暂不开启」
            return "好的，暂不开启本机 Steam / EA 账号识别，以后可以在「设置」里打开。"
        return ("已关闭自动识别本机 Steam / EA 账号，并清空当前数据库里的平台绑定记录（已录制的录像和历史备份"
                "不受影响），后续仅按游戏内玩家名区分。")
    return ""


def answer_name(question, value, conn=None):
    """新账号那一问：并到某个账号，或者单独一个（`panel_game_accounts.py:34-60`）。

    `value` 是账号编号、`NAME_NEW`（单独一个）或者 `NAME_LATER_VALUE`（稍后再问，
    网页记在会话里、什么都不写）。返回 `{"ok", "note", "later"}`。"""
    if value == NAME_LATER_VALUE:
        return {"ok": True, "note": "", "later": True}
    import storage  # noqa: PLC0415

    account_id = (question or {}).get("id")
    if account_id is None:
        return {"ok": False, "note": "", "later": False}
    into = None if value == NAME_NEW else value
    try:
        storage.answer_account(conn, account_id, into)
    except Exception as exc:  # noqa: BLE001  宿主没递 conn 进来时 `db()` 要应用上下文（第 110 类那一族）
        return {"ok": False, "note": "", "later": False, "error": str(exc)}
    label = (question or {}).get("name", "")
    games = (question or {}).get("games", 0)
    if into is None:
        return {"ok": True, "note": f"已记为另一个账号：{label}（{games} 局）", "later": False}
    return {"ok": True, "note": f"已合并：{label} 是同一个账号", "later": False}


def answer(key, value, conn=None, question=None):
    """答一件、写回去。返回 `{"ok", "note"}`（写不回去时多一个 `error`）。

    照 `panel_app.py` 那几个路由：

    | 键 | 网页那条路由 | 写哪儿 |
    |---|---|---|
    | `old_data` | `data.old_data_answer`（`use=1/0`） | `old_data.use` / `.decline` |
    | `update_auto` | `updates.update_auto`（`auto=1/0`） | `app_settings.set_value` + 后台查一次 |
    | `autostart` | `settings.autostart_setting` / `.autostart_remind` | `autostart.enable/snooze/never_ask` |
    | `desktop` | `settings.desktop_shortcut` | `installed.answer_desktop` |
    | `telemetry` | `settings.telemetry_setting` | `telemetry.set_consent` + 后台发一次 |
    | `source` | `settings.telemetry_source` | `telemetry.set_source` |
    | `platform_account` | `settings.platform_account_setting` | `platform_account.set_enabled` |
    | `name` | `game_accounts.answer_name` | `answer_name(question, value, conn)` |
    """
    note = answer_note(key, value)  # 写不回去时那句话还在（网页那边 flash 也照发）
    try:
        if key == NAME_KEY:
            return answer_name(question, value, conn)
        if key == "old_data":
            import old_data  # noqa: PLC0415

            (old_data.use if value else old_data.decline)(_log())
        elif key == "update_auto":
            import app_settings  # noqa: PLC0415

            app_settings.set_value("update_auto", bool(value))
            #: ⚠ 第 148 轮（PR #297 评审）：网页 `panel_update.py:26-28` 只在**开**的时候
            #: 马上查一次；原来拒绝那一支也查——拒完自动检查转头又跑一趟
            if value:
                _check_now()
        elif key == "autostart":
            import autostart  # noqa: PLC0415

            if value == AUTOSTART_ON:
                autostart.enable()
            elif value == AUTOSTART_NEVER:
                autostart.never_ask()
            else:
                autostart.snooze()
        elif key == "desktop":
            import installed  # noqa: PLC0415

            if not installed.answer_desktop(_log(), bool(value)):
                note = "没加上桌面快捷方式，可能被杀毒软件拦住了。可以从开始菜单打开 Evo。"
        elif key == "telemetry":
            import telemetry  # noqa: PLC0415

            telemetry.set_consent(bool(value))
            if value:
                threading.Thread(target=telemetry.send, name="ask-telemetry", daemon=True).start()
        elif key == "source":
            import telemetry  # noqa: PLC0415

            if not telemetry.set_source(value):
                return {"ok": False, "note": ""}
        elif key == "platform_account":
            import platform_account  # noqa: PLC0415

            platform_account.set_enabled(bool(value))
            removed = 0
            if not value:  # `panel_settings.py:490`：关掉时把库里的平台绑定清掉（录像和历史备份不动）
                try:
                    import game_accounts  # noqa: PLC0415

                    removed = game_accounts.clear_identities(conn)
                except Exception:  # noqa: BLE001
                    removed = 0
            note = answer_note(key, value, removed)
        else:
            return {"ok": False, "note": ""}
    except Exception as exc:  # noqa: BLE001 写不回去也让它翻到下一件（网页那边是 flash 一条红的）
        return {"ok": False, "note": note, "error": str(exc)}
    return {"ok": True, "note": note}


def _check_now():
    """`panel_update.check_now()`：开自动检查时马上在后台查一次（页面不等）。"""
    def run():
        try:
            import update_check  # noqa: PLC0415

            update_check.check()
            import notice_check  # noqa: PLC0415

            notice_check.check()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=run, name="ask-update-check", daemon=True).start()


# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, Signal  # noqa: E402
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QRadioButton,  # noqa: E402
                               QLabel, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from qt_overview import _Themed  # noqa: E402  主题那一套（colors() / set_theme / DIALOG_WIDTH 那一档）


class MoveBanner(_Themed, QFrame):
    """搬家那一块：`:91-116` 那个 `.banner-info.move-banner`（四个 phase）
    + `:82-89` 那条刚搬完的 flash（`data_move.take_result()`，只显示一次）。

    网页是页面顶部一条；壳里摆在 `AskDialog` 第 0 页（没在搬、也没有结果时整条不占位）。"""

    dismissed = Signal()

    def __init__(self, parent=None):
        _Themed.__init__(self, parent)
        self.setObjectName("evoAskMove")
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(6)
        self.text = QLabel("")
        self.text.setObjectName("evoAskMoveText")
        self.text.setWordWrap(True)
        box.addWidget(self.text)
        #: `:98-102` `.update-progress`：一根进度条（6 px、`$p3_bg`）+ 下面那行 `N% · x / y MB`
        self.bar = QProgressBar()
        self.bar.setObjectName("evoAskMoveBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 100)
        box.addWidget(self.bar)
        self.percent = QLabel("")
        self.percent.setObjectName("evoAskMovePercent")
        box.addWidget(self.percent)
        #: `:109-113` 失败那条上那颗「知道了」（`data.dismiss_data_move`）
        row = QHBoxLayout()
        row.addStretch(1)
        self.dismiss_btn = QPushButton(MOVE_DISMISS)
        self.dismiss_btn.setObjectName("evoTextLink")
        self.dismiss_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.dismiss_btn.setProperty("_evo_hand_cursor", True)
        self.dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss_btn.clicked.connect(self.dismiss)
        row.addWidget(self.dismiss_btn)
        box.addLayout(row)
        self._job = None
        self.dismiss_btn.setVisible(False)
        self.set_job(None)

    def set_job(self, job):
        """`:96-113` 那四个 phase。传 `None` 表示「没在搬」，这时候摆结果那一句。"""
        self._job = job or None
        text = move_phase_text(self._job)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        copying = bool(self._job) and self._job.get("phase") == "copying"
        self.bar.setVisible(copying)
        self.percent.setVisible(copying)
        if copying:
            self.bar.setValue(int(self._job.get("percent") or 0))
            self.percent.setText(move_progress_text(self._job))
        self.dismiss_btn.setVisible(bool(self._job) and self._job.get("phase") == "failed")
        return text

    def set_result(self, result):
        """`:82-89` 那条 flash（搬完 / 搬砸了那一次）。在搬的时候不盖掉进度。"""
        if self._job:
            return move_phase_text(self._job)
        text = move_result_text(result)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        self.bar.setVisible(False)
        self.percent.setVisible(False)
        self.dismiss_btn.setVisible(False)
        return text

    def dismiss(self):
        """`:112` 那颗「知道了」：`data_move.dismiss()`（只有 failed 那一支清得掉）。"""
        try:
            import data_move  # noqa: PLC0415

            data_move.dismiss()
        except Exception:  # noqa: BLE001
            pass
        self.dismissed.emit()
        return True

    def apply_theme(self):
        colors = self.colors()
        self.text.setStyleSheet(f"color: {colors['text']}; font-size: 13px; background: transparent;")
        self.percent.setStyleSheet(f"color: {colors['muted']}; font-size: 12px; background: transparent;")
        #: ⚠ 第 124 轮：这一条原来是 `self.bar.setStyleSheet("QProgressBar#evoAskMoveBar {…} ::chunk {…}")`
        #: —— 壳里内联 + `qt_theme.py` 那个名字各写一遍（`qt_qss` 的 `double_styles()` 量的就是这个）。
        #: 删掉，规则走 QSS（两条报给 agent-6）：
        #: `QProgressBar#evoAskMoveBar { background: {info_border}; border: 0; border-radius: 3px; }`
        #: `QProgressBar#evoAskMoveBar::chunk { background: {p3_bg}; border-radius: 3px; }`
        return self


class AskCard(_Themed, QFrame):
    """一张提问卡（`base.html:124-288` 那七张 `.card.ask-card`）：
    `<h2>` 标题 + `.setting-desc` 说明 + `.ask-actions` 那几颗按钮（+ `:128` 那条 `.update-hint`）。

    按钮全由外面那张表给（`asks()`）：`source` 那一支是六个选项 + 跳过（`:283-286`）、
    `autostart` 推迟过一次多一颗文字按钮（`:190-197`）、`telemetry` 两颗一样不引导（`:226`）。"""

    answered = Signal(str, object)

    def __init__(self, row, parent=None):
        _Themed.__init__(self, parent)
        self.setObjectName("evoAskCard")
        self.key = (row or {}).get("key", "")
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(8)
        self.title = QLabel((row or {}).get("title", ""))
        self.title.setObjectName("evoDialogTitle")
        self.title.setWordWrap(True)
        #: ⚠ 第 324 轮：`base.html:151/:175/:199/:230` h-ask-* `aria-labelledby`
        #: ——网页读屏念 ask-card section 时带那个标题。壳里 title 是 QLabel
        #: （evoDialogTitle），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("询问卡标题")
        box.addWidget(self.title)
        self.desc = QLabel((row or {}).get("desc", ""))
        self.desc.setObjectName("evoDialogDesc")
        self.desc.setProperty("muted", True)
        self.desc.setWordWrap(True)
        #: ⚠ 第 314 轮：`base.html:307` ask-source group `aria-describedby="ask-source-desc"`
        #: ——网页读屏念组时带那句说明。壳里 desc 是 QLabel（有文字），title 挂上 desc
        #: （accessibleDescription 同步，describedby 等价）
        self.desc.setAccessibleDescription("说明")
        box.addWidget(self.desc)
        #: `:128` 那个 `.update-hint`（老数据那一问：现在不能改的原因，比如 Apex 开着）
        self.hint = QLabel((row or {}).get("hint", ""))
        self.hint.setObjectName("evoAskHint")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        self.hint.setVisible(bool((row or {}).get("hint")))
        #: `.ask-actions`（`:418` `flex-wrap: wrap`、右对齐那一档靠 `addStretch`）
        self.buttons = []
        #: ⚠ 第 224 轮：网页 `.ask-actions` 是个 form，带 `role="group"
        #: aria-labelledby`（source 那张 `base.html:307` 指 `h-ask-source`）——
        #: 壳里 actions 是纯 QHBoxLayout 没有宿主控件，包一层 QWidget 挂卡片标题
        #: （「你是从哪儿知道 Evo 的？」那几张问句都是 group 名）
        actions_host = QWidget()
        actions_host.setObjectName("evoAskActionsGroup")
        actions_host.setAccessibleName((row or {}).get("title", ""))
        actions_box = QHBoxLayout(actions_host)
        actions_box.setContentsMargins(0, 0, 0, 0)
        self.actions = actions_box
        box.addWidget(actions_host)
        self.actions.setSpacing(8)
        self.actions.addStretch(1)
        #: ⚠ 第 412 轮（Relogys review 5057249591）：原来这儿还有一句
        #: `box.addLayout(self.actions)`——`self.actions` 就是 `actions_box`，
        #: 宿主 `actions_host` 已经 `addWidget` 进 `box` 了，再把 layout
        #: 挂回 `box` 是重复挂载已有父级布局，Qt 运行时警告。删。
        for value, label, style in (row or {}).get("actions", []):
            button = QPushButton(label)
            button.setObjectName({"primary": "evoAskPrimary", "text": "evoTextLink"}.get(style, "evoAskPlain"))
            button.setProperty("evoAskStyle", style)
            if style == "text":
                button.setFlat(True)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, one=value: self.answer(one))
            self.actions.insertWidget(self.actions.count() - 1, button)
            self.buttons.append((value, button))
        #: `:123` 「Apex 开着时不能改：主按钮不能点，写原因」
        self.set_blocked((row or {}).get("hint", ""))

    def answer(self, value):
        """一颗按钮按下去：发 `answered`（键 + 值）。写回由宿主决定（铁律 4：模态别自己 exec）。"""
        self.answered.emit(self.key, value)
        return value

    def set_blocked(self, text):
        """`:128` 现在不能改的原因（`data_move.blocker()`）；空串收起来、主按钮恢复。"""
        self.hint.setText(text or "")
        self.hint.setVisible(bool(text))
        if self.buttons:
            self.buttons[0][1].setEnabled(not text)
        return text or ""

    def styles(self):
        return [(value, button.property("evoAskStyle")) for value, button in self.buttons]

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        self.hint.setStyleSheet(f"color: {colors['warn_text']}; font-size: 13px;")
        for value, button in self.buttons:
            style = button.property("evoAskStyle")
            if style == "primary":
                button.setStyleSheet(f"background: {colors['p3_bg']}; color: {colors['p3_fg']}; border: 0; "
                                     f"border-radius: 6px; padding: 7px 16px; font-size: 13px;")
            elif style == "text":
                button.setStyleSheet(f"background: transparent; border: 0; color: {colors['info_text']}; "
                                     f"font-size: 13px; padding: 7px 6px;")
            else:
                button.setStyleSheet(f"background: {colors['inset']}; color: {colors['text']}; "
                                     f"border: 1px solid {colors['input_border']}; border-radius: 6px; "
                                     f"padding: 7px 16px; font-size: 13px;")
        return self


class NameAskCard(_Themed, QFrame):
    """新账号那一问（`base.html:362-405` 那个 `#name-dialog`）：标题 + 说明 +
    一排 `.choice`（每个已有账号一个 + 最后「不是，这是另一个账号」）+
    「回答后还有 N 个新名字要确认。」+「稍后再问」「确定」。

    ⚠ 网页是 `<label class="choice">` 里套 `<input type="radio">`，`:368` 那个注释说
    **焦点在标题上**（读屏先读标题和说明），不放在第一个选项上；`:384` 那个 `required`
    意味着**不选一项「确定」按不动** —— 壳里 `ok_btn` 一开始就是 disabled。"""

    answered = Signal(str, object)

    def __init__(self, question, parent=None):
        _Themed.__init__(self, parent)
        self.setObjectName("evoAskName")
        self.question = question or {}
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(8)
        self.title = QLabel(NAME_TITLE_GAMES if self.question.get("games") else NAME_TITLE_ACCOUNT)
        self.title.setObjectName("evoDialogTitle")
        self.title.setWordWrap(True)
        box.addWidget(self.title)
        self.desc = QLabel(name_desc(self.question))
        self.desc.setObjectName("evoDialogDesc")
        self.desc.setProperty("muted", True)
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        #: `:380-398` 那个 `<fieldset class="choices">`：每个候选一个 `.choice`
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.choices = []  # [(单选钮, 那个框, 说明那行, 值)]
        for one in self.question.get("accounts") or []:
            self._add_choice(box, NAME_CHOICE_SAME.format(name=one.get("name", "")),
                             NAME_CHOICE_DESC.format(games=one.get("games", 0), last=one.get("last", ""))
                             + (NAME_CHOICE_HINT if one.get("similar") else ""),
                             one.get("id"))
        self._add_choice(box, NAME_CHOICE_NEW, NAME_CHOICE_NEW_DESC, NAME_NEW)  # `:391-397`
        self.group.buttonClicked.connect(lambda *_: self.ok_btn.setEnabled(True))
        #: `:399` 「回答后还有 N 个新名字要确认。」（`q.more` 那一行，网页是独立的一个 `<p>`）
        self.more = QLabel(NAME_MORE.format(more=self.question.get("more") or 0) if self.question.get("more") else "")
        self.more.setObjectName("evoDialogDesc")
        self.more.setProperty("muted", True)
        self.more.setWordWrap(True)
        box.addWidget(self.more)
        self.more.setVisible(bool(self.question.get("more")))
        #: `:400-403` `.dialog-actions`：右对齐，「稍后再问」是文字按钮、`formnovalidate`
        self.ok_btn = QPushButton(NAME_OK)
        self.ok_btn.setObjectName("evoAskPrimary")
        self.ok_btn.setProperty("evoAskStyle", "primary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.ok_btn.setProperty("_evo_hand_cursor", True)
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.confirm)
        self.later_btn = QPushButton(NAME_LATER)
        self.later_btn.setObjectName("evoTextLink")
        self.later_btn.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.later_btn.setProperty("_evo_hand_cursor", True)
        self.later_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.later_btn.clicked.connect(lambda: self.answer(NAME_LATER_VALUE))
        row = QHBoxLayout()
        row.addWidget(self.later_btn)
        row.addStretch(1)
        row.addWidget(self.ok_btn)
        box.addLayout(row)

    def _add_choice(self, box, title, desc, value):
        """一个 `.choice`（`:436-443`）：单选钮 + 标题 + 说明那行。"""
        frame = QFrame()
        frame.setObjectName("evoAskChoice")
        row = QHBoxLayout(frame)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(12)
        pick = QRadioButton(title, frame)
        pick.setObjectName("evoAskChoiceTitle")
        pick.setProperty("_evo_hand_cursor", True)
        pick.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(pick, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        note = QLabel(desc)
        note.setObjectName("evoAskChoiceDesc")
        note.setWordWrap(True)
        col.addWidget(note)
        row.addLayout(col, 1)
        box.addWidget(frame)
        self.group.addButton(pick)
        pick.setProperty("evoAskValue", value)
        self.choices.append((pick, frame, note, value))
        return pick

    def picked(self):
        """选中那一项的值（账号编号 或 `NAME_NEW`）；没选返回 `None`。"""
        for pick, _frame, _note, value in self.choices:
            if pick.isChecked():
                return value
        return None

    def confirm(self):
        """`:402` 那颗「确定」（不选一项按不动）。"""
        value = self.picked()
        if value is None:
            return None
        return self.answer(value)

    def answer(self, value):
        self.answered.emit(NAME_KEY, value)
        return value

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 16px; font-weight: 600;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        self.more.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for pick, frame, note, _value in self.choices:
            pick.setStyleSheet(f"color: {colors['text']}; font-size: 14px; background: transparent;")
            note.setStyleSheet(f"color: {colors['muted']}; font-size: 13px; background: transparent;")
            #: ⚠ 第 124 轮：同上那一类 —— `QFrame#evoAskChoice` 壳里内联一遍、QSS 里一遍。删掉，
            #: 规则报给 agent-6：`QFrame#evoAskChoice { background: {card}; border: 1px solid
            #: {input_border}; border-radius: 6px; }`
        self.ok_btn.setStyleSheet(f"background: {colors['p3_bg']}; color: {colors['p3_fg']}; border: 0; "
                                  f"border-radius: 6px; padding: 7px 16px; font-size: 13px;")
        self.later_btn.setStyleSheet(f"background: transparent; border: 0; color: {colors['info_text']}; "
                                     f"font-size: 13px; padding: 7px 6px;")
        return self


class AskDialog(_Themed, QDialog):
    """一次问完那一族：搬家那一块（第 0 页）+ 那一张提问卡（第 1 页）+ 新账号那一问（第 2 页）。

    网页是七张卡 + 一个模态弹窗全渲染在页面上（新账号那个还 `showModal()`）；壳里做成
    `QStackedWidget` 一次摆一件、答完翻到下一页 —— 网页是 POST 回来重新渲染那一页，
    壳里没有「重新渲染」这一步。

    `answered = Signal(str, object)`（键 + 值）：确认那几颗按钮在框里，
    `tools/qt_dead.py` 逐颗按会被模态卡住（铁律 4）—— 按下去发信号，写回走 `answer()`，
    宿主接了信号可以自己再补（`old_data` 那一支答完要重新打开 Evo）。
    `asked_done`：最后一件也答完了，框自己关掉（照发一遍给宿主）。

    宿主那一支（`code/qt_app.py`，`EvoWindow.__init__` 末尾 `qt_chrome.install(self)` 之后）：

        QTimer.singleShot(0, self._ask_first_run)   # 窗口起来、托盘接好以后（照 :535 那一支）

        def _ask_first_run(self):
            box = qt_ask.ask_dialog(conn=self._conn, parent=self)   # :416 那个库连接
            if box is None:
                return
            box.answered.connect(lambda key, value: self._ask_answered(box, key, value))
            box.show()

        def _ask_answered(self, box, key, value):
            if box.note():
                self.flash(box.note())            # 顶部那条 flash
            if key == "old_data" and value:
                qt_relaunch.relaunch()            # old_data.use() 那一支要重新打开 Evo
    """

    answered = Signal(str, object)
    asked_done = Signal()

    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽（`_Themed.DIALOG_WIDTH` 那一档）

    def __init__(self, parent=None, conn=None, rows=None, question=None, job=None, result=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAskDialog")
        self.setWindowTitle("Evo")
        self._conn = conn
        self._question = question
        self._later = False  # 「稍后再问」：网页记在会话里（`panel_game_accounts.py:189`）
        self._note = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoAskStack")
        box.addWidget(self.stack, 1)
        self._move = MoveBanner(self.stack)
        self.stack.addWidget(self._move)
        self._cards = {}
        if rows is None:
            rows = asks(conn)
        for row in rows:
            card = AskCard(row, self.stack)
            card.answered.connect(self._answered)
            self.stack.addWidget(card)
            self._cards[row.get("key", "")] = card
        self._name = None
        if question:
            self._name = NameAskCard(question, self.stack)
            self._name.answered.connect(self._answered)
            self.stack.addWidget(self._name)
        #: 翻到最后一页再翻 → 关掉自己（网页是 POST 回来重新渲染那一页，没有「翻」这一步）。
        #: `asked_done` 照发：宿主还接得到（`old_data` 那一支答完要重新打开 Evo）
        self.asked_done.connect(self.close)
        self.stack.setCurrentIndex(0)
        self.set_move(job, result)
        #: ⚠ 第 148 轮（PR #297 评审）：没搬家任务、也没「刚搬完」那条 flash 时，
        #: 空横幅不占首屏——网页 `:91-116` 那个 banner 是有 job 或 result 才渲染的。
        #: 原来首屏停在空白 move 页，首次询问要手动翻一页才看得见（可见按钮 0 个）
        if job is None and result is None and self.stack.count() > 1:
            self.stack.setCurrentIndex(1)
        self.apply_theme()

    # ---------- 摆哪一件 ----------
    def current_key(self):
        """现在那一件是什么（`"move"` / 提问的键 / `"name"`）。"""
        widget = self.stack.currentWidget()
        #: ⚠ 第 244 轮：`base.html:126-205` 那六个 dialog 是 `aria-labelledby="h-ask-*"`
        #: ——网页 dialog 名字挂标题 h2。壳里 AskDialog.setWindowTitle 固定 "Evo"
        #: （读屏念 "Evo" 不念卡标题）——翻到哪个卡，窗口标题跟卡标题走
        title = getattr(widget, "title", None)
        if title is not None and hasattr(title, "text"):
            text = title.text()
            if text:
                self.setWindowTitle(text)
        if widget is self._move:
            return "move"
        if widget is self._name:
            return NAME_KEY
        return getattr(widget, "key", "")

    def first(self):
        """从头摆（搬家那一块在最前面）。返回现在那一件的键。"""
        self.stack.setCurrentIndex(0)
        return self.current_key()

    def advance(self):
        """翻到下一页；翻完了返回 `""`（并发 `asked_done`）。"""
        if self.stack.currentIndex() + 1 >= self.stack.count():
            self.asked_done.emit()
            return ""
        self.stack.setCurrentIndex(self.stack.currentIndex() + 1)
        return self.current_key()

    def move_banner(self):
        return self._move

    def name_card(self):
        return self._name

    def set_move(self, job=None, result=None):
        """搬家那一块：在搬的 phase（`job`），或者刚搬完那一条 flash（`result`）。

        ⚠ 第 148 轮（PR #297 评审）：在搬就把横幅翻回前台（`poll_job` 半秒一次，
        首屏可能已经停在提问那一页了）。"""
        if job is not None:
            self.stack.setCurrentWidget(self._move)
            return self._move.set_job(job)
        return self._move.set_result(result)

    def set_blocked(self, key, text):
        """`:128` 那一行（老数据那一问：现在不能改的原因）。"""
        card = self._cards.get(key)
        return card.set_blocked(text) if card is not None else ""

    # ---------- 答一件 ----------
    def _answered(self, key, value):
        """一颗按钮按下去：写回 → 发信号 → 翻下一页。

        `answered` 在**写回之后**发：宿主接到的时候 `answer_note()` 那一支已经写完了，
        拿 `self.note()` 就是现成的那句 flash。"""
        if key == NAME_KEY:
            got = answer_name(self._question, value, self._conn)
            if got.get("later"):
                self._later = True  # 网页是会话 cookie：这个窗口开着期间不再弹
                self.answered.emit(key, value)
                return self.advance()
        else:
            got = answer(key, value, self._conn, self._question)
        self._note = got.get("note") or ""
        self.answered.emit(key, value)
        if self.stack.currentIndex() + 1 >= self.stack.count():
            self.asked_done.emit()
            return ""
        return self.advance()

    def note(self):
        """刚才那一件的 flash（网页 `panel_settings.py` 那几句）。"""
        return self._note

    def later(self):
        """这个窗口里点过「稍后再问」没有（下次 `ask_dialog(later=…)` 传回来）。"""
        return self._later

    def asked(self):
        """一共几件（搬家那一块不算）：提问卡 + 新账号那一问。"""
        return len(self._cards) + (1 if self._name is not None else 0)

    def apply_theme(self):
        from shiboken6 import isValid  # noqa: PLC0415

        for one in self.findChildren(_Themed):
            if not isValid(one):
                continue  # 第 109 轮那个坑：拆掉的旧那一棵还在链表上
            try:
                one.apply_theme()
            except RuntimeError:  # noqa: PERF203
                continue
        return self

    def showEvent(self, event):
        QDialog.showEvent(self, event)
        width = getattr(self, "DIALOG_WIDTH", 0)
        if width and self.width() < width:
            self.resize(width, max(self.height(), 320))
        return None


def ask_dialog(conn=None, parent=None, job=None, result=None, later=False):
    """该弹就弹一个、一件都没有就 `None`（宿主 `qt_app` 那一支用）。

    `job` / `result` 给宿主传 `data_move.state()` / `take_result()`（都没传才可能不弹）。
    新账号那一问**压轴**（网页是 `showModal()` 盖在上面，壳里摆在最后一页）。
    `later`：这个窗口里点过「稍后再问」—— 网页记在会话 cookie 里，壳里没有会话，
    由宿主记住（`box._later` 就是这个值，宿主拿 `dialog.later()` 存一份下次传回来）。"""
    rows = asks(conn)
    question = None if later else name_view(conn)
    if not rows and question is None and job is None and result is None:
        return None
    return AskDialog(parent, conn=conn, rows=rows, question=question, job=job, result=result)


def poll_job(box):
    """`:92-94` 那个 `data-move-poll`：三个 phase 每半秒问一次 `data_move.state()`。
    返回现在这份（没在搬是 `None`）。宿主拿它接 `QTimer`。"""
    job = move_state()
    if box is not None:
        box.set_move(job)
    return job


__all__ += ["MoveBanner", "AskCard", "NameAskCard", "AskDialog", "ask_dialog", "poll_job"]