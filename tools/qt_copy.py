# -*- coding: utf-8 -*-
"""照模板查字串（第 114 轮；第 115 轮把噪声压掉）：`panel/templates/*.html` 里每一句中文，壳里有没有。

十把尺子那一趟全绿以后剩的都是**内容级**的毛病 —— 组件挂上了、按钮有、素材对得上、
一列都不歪，可那一行写的字和模板不一样、或者整个块模板里有壳里没有。
`qt_complete` 的 E 那一栏只查「设置页按钮没人接」，查不出「说明少一句」。

怎么量：

1. 模板那边用正则抓连续的中文（≥4 个字）：`[一-鿿][一-鿿\\p{P}]{3,}`。
   `{% %}` `{# #}` 里的**留着**（`{% if %}` 里的字串照样是界面字），
   `{# #}` Jinja 注释里的**去掉**（那是写给人看的）
2. 壳那边 `ast` 走一遍 `code/*.py`，收**所有字符串字面量**（含 f-string 的每段）
3. 模板那一句按占位符、按括号切成几段（`{{ job.error }}` 这种切开），**每一段**去壳里找
4. 报「壳里找不到」的那些，按模板分组、按出现次数排序

第 115 轮压噪声（`--min 6` 那一档从 685 条压到 200 条以内，`_side.html` / `_share.html` /
`_update.html` 三个都是 0）。六条机械规则，一条一条都是量出来的假阳性：

| # | 规则 | 为什么 |
|---|---|---|
| 1 | `<script>…</script>` 整块去掉（原来就有） | 模板里那些脚本的中文**全是 JS 注释**，行为那一半壳里是 `QTimer` / 事件过滤器 |
| 2 | `<!-- … -->` HTML 注释去掉 | `_recordings_watch_edit_*.html` 开头那几行注释就占了十几条 |
| 3 | `{% … %}` 里**带引号的字面量**去掉 | `{% set x = "已完成" %}`、宏的参数默认值 `{% macro m(t="去网站上传") %}` —— 是默认值不是界面上那一行 |
| 4 | `title=` / `aria-label=` / `data-tip=` / `placeholder=` / `alt=` 的属性值去掉 | 壳里浮字是 `setToolTip`、读屏名是 `setAccessibleName`，字串本来就该不一样（`settings.html` 那些「打开这里的开关会重新开启…」全是 `title`） |
| 5 | 按 `，。；：、！？、空白、（）「」『』（）《》…—·` 再切一刀，**每片必须含中文**、够长 | 原来一整串算一片，`（推荐）` `（kbps）` 这种括号尾巴把整句拖成一个对不上的长片；纯 ASCII 的碎片（`Evo`、`N 局`）根本不该报 |
| 6 | 干草堆从 `code/qt_*.py` 换成**整个 `code/*.py`** | `base.html` 那些搬家 / 首次运行 / 开机自启的话在 `data_move_fs.py`、`autostart.py`、`notice_center.py`、`panel_update.py` 里；设置页那些在 `screenshots.py`、`live_collect.py` 里。只查 `qt_*.py` 把这几百条全报成缺（量过：504 vs 296） |
| 7 | 匹配从「逐字相等」换成**抹掉空白的包含式**（可以跨字面量边界） | 壳里写 `f"数据文件夹已经从 {old} 搬到了 {new}"`，模板写 `数据文件夹已经<b>{{ old }}</b>搬到了…` —— 两边都是半句，逐字比谁也不像谁。抹掉空白以后「壳里那句把模板这半句包住了」就算有 |
| 8 | **整行覆盖**：一行里只要有一片对上，这一行其余的半句不算缺 | `sr-only` 和行内 `<b>` 把一句话切成几段，壳里有一句完整的 → 每段都「缺」。一行只报一次 |

⚠ 规则 6、7 会让尺子变松：真缺的那句要是刚好被壳里另一句话包住，就看不出来了。
`--shells-only` 退回第 114 轮那个严口径（只查 `qt_*.py`、逐字相等），量噪声用它。

用法：

    python tools/qt_copy.py                  # 全部模板
    python tools/qt_copy.py --keys _share _update
    python tools/qt_copy.py --min 6          # 只查 6 个字以上的（噪声少）
    python tools/qt_copy.py --top 20         # 每个模板列前 20 条
    python tools/qt_copy.py --json           # 每个模板一行 JSON（喂别的脚本）
    python tools/qt_copy.py --shells-only    # 严口径：只查 qt_*.py、逐字相等

退出码：有缺就 1（这一把是给人看的，不进门槛表；`--json` 那条路也一样）。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tools"))

CODE = ROOT / "code"
TEMPLATES = ROOT / "panel" / "templates"

#: 模板注释 `{# … #}`（可以跨行）
JINJA_COMMENT = re.compile(r"\{#.*?#\}", re.S)
#: 一段中文（含中文标点），前后允许别的字符
CJK = re.compile(r"[一-鿿][一-鿿，。、：；？！…—「」『』（）《》·0-9A-Za-z ]{3,}")
#: Jinja 的取值 / 过滤：`{{ … }}`、`{% … %}`
JINJA_TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)

#: ⚠ **两档口径、两个上限**（第 122 轮 agent-6 拍的板）。
#: 缺省 `--min 6` 是**严档**：缺 0 条才算过（第 115 轮起一直这样）。
#: `--min 4` 是**宽档**：4 个字的中文短句在模板里满屏都是（「正在检查」「全部状态」「我顶过的」），
#: 严档那把 0 条的尺子压不住它 —— 第 122 轮量出来 15 条，全是这一档的。
#: 于是宽档单独记一个上限：**那个数只许降**（跟 `qt_qss` 的 `QSS_CEILING` 一个道理）。
#: 那 15 条分别是：`_recordings_watch_edit_drag` 正在选段 ·
#: `_recordings_watch_edit_keys` 正在导出 · `_stats_mates` 上次一起 ·
#: `_tools_launch_dialogs` 显示你的 / 账户昵称 · `_update` 正在检查 ·
#: `esports_watch` 有人在播的 / 多屏全屏 · `feedback` 全部状态 / 解决了的 / 我顶过的 / 正在发送 ·
#: `matches` 分享这局 · `settings` 正在检查 · `tools_apex_settings` 准星颜色。
#: 补掉一条就把它降到 14。
#: ⚠ 第 123 轮 15 → **1**：agent-4 修了 5 条（`多屏全屏` `有人在播的` `关闭直播`
#: `feedback.html:32/34/36` `正在发送…` —— 后两条是**整颗没有**，他补了 `busy_page` + `STEPS`）。
#: 剩那 1 条 `tools_apex_settings.html:66 准星颜色` 归 agent-5 —— 第 124 轮 agent-5 修了
#: （壳里是 `QLabel(label + "颜色")` **运行时拼的**、`qt_copy` 静态扫不到 → `COLORS` 改存全名）
#: ⇒ **`--min 4` 宽 0 · `--min 6` 0**，上限跟着降 0
#:
#: ⚠ 第 156 轮全复测（PR #297 第 152–155 轮那批改动之后）：严口径 `--shells-only`
#: 的 min **1 / 2 / 3 / 4** 全部缺 0（第 154/155 轮把最后三条「定位到 / 现在有 / 显示卡」
#: 用真行为补齐），宽口径 `--min 4`、缺省 `--min 6` 也是 0，`--check-shells` 全部模板
#: 都有映射——**这把尺子从 min 1 到 6 每一档都到底了**，往后缺一条就是回退
LOOSE_CEILING = 0
#: 模板路径 → 壳里对得上的那几支。第 115 轮起只当**标签**用（干草堆换成整个 `code/*.py` 了），
#: `--shells-only` 那个严口径下才真的拿它去筛文件（第 114 轮量 685 条时用的是这一份）
SHELLS = {
    #: ⚠ 第 118 轮重记账（三条规矩，都是量出来的）：
    #: 1. **少写一个模块 = 凭空多一堆缺**。严口径只在这几个模块里找字串，所以每一条都拿
    #:    `tools/_probe118.py` 量过：条目那条的缺条数必须 **≤** 「全部 `qt_*.py`」那条。
    #:    收窄错了的就补上真正装着那些字串的模块（`_pool` 补 `qt_side`、`_radar` 补
    #:    `qt_everyone`、`base` 补 `qt_update`/`qt_settings`、`settings` 补 `qt_ask`、
    #:    `stats_all` 补 `qt_overview`、`esports_watch` 补 `qt_recommend`）。
    #: 2. **写一个不存在的模块名 = 悄悄把干草堆收窄**。原来有三个鬼：`qt_pool`（英雄池那一支
    #:    的壳其实在 `qt_side.py:138` 的 `POOL_DESC`）、`qt_notices`、`qt_tools_launch` ——
    #:    `shell_words()` 挑文件时按名字过滤，挑不到就只剩别的那几个，`_pool.html` 因此
    #:    从 1 条变成 9 条。现在三个都换成真的，`--strict-json` 也顺手校验一遍。
    #: 3. 一个模板配几个模块**只到「够装下它那几页字」为止** —— 再宽就退化成
    #:    `--all-shells`（全部 `qt_*.py`），那把尺子就不叫记账了。
    "settings": ["qt_settings", "qt_rec_settings", "qt_theme", "qt_calibration", "qt_notices_small",
                 "qt_apex_settings", "qt_ask"],
    "share": ["qt_overview", "qt_side"],
    "update": ["qt_update", "qt_app", "qt_settings"],
    "notice": ["qt_notice", "qt_notices_small"],
    "seasons": ["qt_stats", "qt_stats_small", "qt_overview", "qt_seasons", "qt_stats_tables"],
    "stats_all": ["qt_stats", "qt_stats_tables", "qt_stats_small", "qt_everyone", "qt_seasons", "qt_overview"],
    "side": ["qt_side", "qt_app", "qt_overview"],
    #: `base.html` 那十几条：第一运行那一族（搬家四个 phase、新账号那一问）全在 `qt_ask`，
    #: 更新那两句在 `qt_update`、小程序码那两句在 `qt_settings`（第 118 轮补的这三个）
    #: ⚠ 第 122 轮加 `qt_recommend`（agent-4 量的，lead 转的）：`_esports_recommend.html`
    #: 181 行那个推荐弹窗，壳里编了九处句子（`选一个平台` / `发出去了…` / `没连上反馈版` /
    #: `没发出去，再试一次` / 为什么推荐那一长句 …），`--min 6` 宽严两档**一条都没报** ——
    #: 因为这 11 个模块里没有 `qt_recommend`，连比都没比过。
    "base": ["qt_app", "qt_side", "qt_shell", "qt_ask", "qt_chrome", "qt_tools", "qt_launch", "qt_account",
             "qt_update", "qt_settings", "qt_everyone", "qt_recommend"],
    "esports": ["qt_esports", "qt_scrims", "qt_recommend", "qt_esports_watch"],
    "cloud": ["qt_cloud", "qt_account"],
    "recordings": ["qt_recordings", "qt_rec_edit", "qt_clips", "qt_watch"],
    "feedback": ["qt_feedback"],
    "packs": ["qt_packs"],
    "tools": ["qt_tools", "qt_launch", "qt_apex_settings", "qt_calibration"],
    "tools_apex_settings": ["qt_apex_settings", "qt_tools", "apex_config_edit"],
    "tools_ui_calibration": ["qt_calibration", "qt_tools", "qt_notices_small"],
    "tools_launch_copy": ["qt_tools", "qt_launch"],
    "tools_launch_mine": ["qt_launch", "qt_tools"],   # ⚠ 原来头一个是鬼 `qt_tools_launch`
    "matches": ["qt_matches", "qt_filters", "qt_detail", "qt_model", "qt_notices_small"],
    "messages": ["qt_messages"],
    "finance": ["qt_finance"],
    "everyone": ["qt_everyone", "qt_stats"],
    "shots": ["qt_shots", "qt_settings", "qt_recordings"],
    #: ⚠ `_pool.html:16` 那一整段致谢在 `qt_side.py` 的 `POOL_DESC`（**没有** `qt_pool.py`
    #: 这个文件）—— 第 118 轮以前条目写的是 `qt_pool`，干草堆收窄成两个模块、9 条全缺
    "pool": ["qt_side", "qt_stats_small", "qt_stats"],
    "stats_weapons": ["qt_stats", "qt_stats_tables", "qt_everyone"],
    "season_import": ["qt_seasons", "qt_notices_small", "qt_stats"],
    "esports_scrims": ["qt_scrims", "qt_esports"],
    "esports_watch": ["qt_esports_watch", "qt_esports", "qt_watch", "qt_recommend"],
    "esports_weekly": ["qt_esports", "qt_scrims"],
    "esports_follow": ["qt_esports", "qt_scrims"],
    "account": ["qt_account", "qt_cloud", "qt_side"],
    "recordings_watch": ["qt_recordings_watch", "qt_rec_edit", "qt_clips", "qt_recordings"],
    "favorite_note": ["qt_matches", "qt_recordings"],
    "calibration_notices": ["qt_notices_small", "qt_calibration", "qt_notice"],
    "phone_transfer": ["qt_notices_small", "qt_settings"],
    "radar": ["qt_overview", "qt_notices_small", "qt_everyone"],
    "stats_maps": ["qt_stats", "qt_stats_tables"],
    "stats_mates": ["qt_stats", "qt_stats_tables"],
    "stats_banner": ["qt_stats", "qt_everyone", "qt_matches"],
    "tools_launch": ["qt_launch", "qt_tools"],
    # ------------------------------------------------------------- 第 119 轮补的 12 个
    # 上一轮交账里那 23 个「没条目」的模板，这一轮用 `tools/_probe119.py` 贪心集合覆盖挑出来：
    # 每个模板把 `--min 6` 切出来的片全列一遍，每一轮挑「补上最多没覆盖片」的那个模块，
    # 直到一条不缺。12 个模板各有片、11 个**一片都没有**（`--min 6` 之下全是 3 字以下的片，
    # 或者整份是 JS include —— `_autosave_js.html` 那种），后者不记条目。
    # ⚠ 条目名 = 模板名去掉开头的下划线（`shells_for()` 拿 `p.name` 做**最长前缀**匹配，
    # 所以新加一个光秃秃的 `stats` 不会把 `stats_all` / `stats_maps` 抢走 —— 长的赢）。
    "overview": ["qt_overview", "qt_settings"],          # 35 片，两个模块才够
    "stats": ["qt_stats"],
    "maps": ["qt_overview"],                             # 地图轮换那一块
    "predator": ["qt_overview"],                         # 猎杀榜
    "range": ["qt_matches", "qt_overview"],              # 范围选择
    "curves": ["qt_stats"],                              # 那两张小折线
    "stats_combos": ["qt_stats_tables"],
    "stats_kd": ["qt_stats_small"],
    "stats_legends": ["qt_stats_tables"],
    "usage": ["qt_side"],                                # 侧边栏底部那一小块用量
    "peek": ["qt_everyone"],                             # 偷看别人那一块
    "apex_config_dialog": ["qt_notices_small"],           # 非官方比例那个对话框
    #: 第 120 轮：`_stats_everyone*.html` 那四个 partial 原来靠**子串**落到 `everyone`
    #: 那条上（`--check-shells` 那一列里唯一四个「子串」）—— 对是蒙对的，补成精确的
    "stats_everyone": ["qt_everyone", "qt_stats"],
}
#: 一句里再切一刀的地方（规则 5）。全角半角括号都算，`…` `—` `·` 是模板里常见的连接符。
#:
#: ⚠ **第 118 轮：模板那一侧和壳那一侧统一用这一张表。**
#: 以前 `SPLIT`（模板侧的 `tag_pieces()`）和 `shell_words()` 里另抄的那一份不是同一张：
#: 壳那张少 `『』`、两侧都少弯引号 `“ ”` 和直引号 `"`。后果是模板句里一个句中的 `“` 或
#: `『` 就把一次匹配打断 —— `_esports_follow.html:23` 那句「以后可以在电竞页“我关注的”或者
#: 设置页随时改」在模板那边断成两片（`CJK` 那个字符类本来就不含引号），壳那边一整片，
#: 严口径逐字相等对不上；`_cloud.html:70` 的 `点"绑定"` 同理（直引号）。
#: 壳那边多切几刀只会让词集合变大 → 严口径只能变少不能变多（第 118 轮量 83 → 78）
SPLIT = re.compile(r"[，。；：、！？\s（）()「」『』“”\"《》…—·]+")
#: 一片两头去掉的符号（两侧同一份：模板侧原来 `strip()` 的就是这堆、壳侧原来只 `strip()` 空白）。
#: ⚠ `*` 和反引号是第 118 轮加的：`_stats_mates.html:77` 模板那边是
#: 「*将鼠标停在队友名字上可以看到ID」，壳那边字面量是 `"*将鼠标停在队友名字上可以看到ID"` ——
#: 模板侧 `CJK` 那个正则从**第一个中文字**开始收，片里永远没有那个 `*`，壳那边有 → 差一个字符。
#: 模板那边剥不剥都一样（片里本来就没有），壳那边剥掉才对得上
TRIM = "「」『』（）()《》“”\"…—·*`"


def split_pieces(text: str, minimum: int = 0, need_cjk: bool = False) -> list[str]:
    """一句 → 片。`minimum` 数的是**抹掉空白以后**的字数，`need_cjk` 是「有中文才要」。

    两侧都走这一支（第 118 轮）：模板侧 `need_cjk=True`（`Evo`、`12`、`kbps` 那种纯 ASCII
    碎片在壳的干草堆里永远对不上），壳侧 `minimum=4`。"""
    out = []
    for piece in SPLIT.split(text):
        piece = piece.strip(TRIM)
        if not piece:
            continue
        if need_cjk and not HAS_CJK.search(piece):
            continue
        if len(flat(piece)) < minimum:
            continue
        out.append(piece)
    return out
#: 「这一片里有中文吗」（`（kbps）`、`Evo 12` 这种碎片不算）
HAS_CJK = re.compile(r"[一-鿿]")
#: `<script>…</script>` 整块去掉。模板里那些脚本的中文**全是 JS 注释**
#: （`_autosave_js.html` 27 条里 26 条是注释），行为那一半壳里是 `QTimer` /
#: `data-autosave` 那套 Qt 实现，字串对不上是正常的
SCRIPT = re.compile(r"<script\b.*?</script>", re.S | re.I)
#: `<!-- … -->`（规则 2）
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
#: ⭐ **规则 2 的另一半**（第 130 轮补）：**整行** `//` 开头的 JS 行注释。
#: `SCRIPT` 那个正则只认 `<script>…</script>` **包住**的脚本，而录像播放页那几片
#: （`_recordings_watch_edit_drag.html` 287 行、`_recordings_watch_edit_render.html` 308 行、
#: `_recordings_watch_edit_keys.html` 114 行）**本身就是裸 JS 片段** —— 它们被别的模板
#: `{% include %}` 进 `<script>` 里面，文件里没有 `<script>` 标签（287 行里只有 5 行带尖括号）
#: ⇒ 上游 #293 那批往这几片里加了 14 行带中文的 `//` 注释，`strip_comments()` 全留在干草堆里，
#: `tests/test_qt_clips.py` 就报「一条不缺」红了 4 个模板（缺 `轻点仍定位事件`、`全片剪辑轨拖拉选段` 那些）。
#: ⚠ 只认**整行**注释（行首到 `//` 之间只有空白）：一行的中间也有 `//` 的话
#: 可能是 URL（`https://…`、协议相对的 `src="//cdn…"`），那种一律不动。
#: ⚠ 换成空格、换行留着 ⇒ 行号照样对得上（`tests/test_qt_ask.py` 那张 `WANT_LINES` 表
#: 19 行实测**没有一行**是整行 `//`，37 那个总数不动）
JS_LINE_COMMENT = re.compile(r"^[ \t]*//[^\n]*$", re.M)
#: ⭐ **行尾那种**（同一行代码后面跟一句注释）：`_recordings_watch_edit_drag.html:189`
#: 那种 `foo(); // 点击微调条的事件图标：定位到该事件时刻对照音轨与画面`，整行正则抓不到
#: （实测还差 2 片：`事件图标留给点击跳播`、`不触发拖拉选段`）。
#: ⚠ 两道闸防误伤 —— ① `//` 前面那个 `//` 之前**不许有 `<`**（HTML 标签行整个不动，
#: 免得 `<img src="//cdn…">` 那种协议相对地址被当注释吃掉）；② 必须**空白**在前
#: （`src="//…"`、`"https://…"` 前面是 `=` 和 `:`，都不匹配）
JS_TAIL_COMMENT = re.compile(r"^(?=[^<\n]*[ \t]//)[^\n]*$", re.M)
#: `{% … %}` 里那些**带引号的字面量**（规则 3）：`{% set t = "去网站上传" %}`、
#: `{% macro pill(text="演示数据") %}`。整个 `%…%` 换成空格再找引号对，位置不变
TAG_LITERAL = re.compile(r"(\"[^\"]*\"|'[^']*')")
#: 浮字 / 读屏名 / 占位符 / 替代文字那几样属性（规则 4）。
#: ⚠ `alt=` 是第 119 轮补的：`base.html:339` 那个侧边栏派圈二维码是 `<img alt="派圈助手的小程序码">`，
#: 只有读屏软件念 —— 壳里对应的一个字都不写（那张图在 `qt_side.py`），于是它一直算一条缺项。
#: 和 `title=` / `aria-label=` 同一类：字串本来就该不一样
TOOLTIP_ATTR = re.compile(r"(?:title|aria-label|data-tip|placeholder|aria-description|aria-title|alt)"
                          r"\s*=\s*(\"[^\"]*\"|'[^']*')")


def blank(match):
    """整段换成等长的空格 —— 换行要留着，行号才还能对上。"""
    return re.sub(r"[^\n]", " ", match.group(0))


def flat(text: str) -> str:
    """抹掉所有空白（规则 7）：壳里 f-string 那几段和模板那半句就是差在空格上。"""
    return re.sub(r"\s+", "", text)


#: ⭐ HTML 那一档（第 124 轮加）：`<span class="grow">` / `</div>` 那种整颗换空格。
#: ⚠ 只吃 `<字母` 开头的 —— `{{ … }}` 里 `{% if a > b %}` 那种裸 `>` 不在 `[^>]*` 的范围里，
#: 而 Jinja 那一趟先跑（`JINJA_TAG.sub` 在前），槽里的尖括号已经没了
HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")


def tag_pieces(text: str) -> list[str]:
    """把一句里的 `{{ … }}` / `{% … %}` / `<标签>` 换成空格，再按规则 5 切一刀。

    ⚠ 每一片还要**含中文**：切完剩下的 `Evo`、`12`、`kbps` 那种纯 ASCII 碎片
    在壳的干草堆里永远对不上，原来 685 条里有一百多条是这种。

    ⭐ 第 124 轮 agent-2 口径定案：**`--min 4 --shells-only` 那 20 条里 A 类 10 条一半是尺子的病**
    —— 模板那边 `<span>` / `{{ }}` 把一片完整句子切成两半 → 词形对不上、壳里明明有那句也报。
    原来只剥 Jinja 槽（`JINJA_TAG`），**HTML 标签留着** →
    `<span class="grow">这次没连上，下面是…</span>` 切出来头一片带着 `class="grow">` 那截。
    剥完 A 类那 10 条自己消（`_maps`/`_predator:20` · `_peek:9` · `_radar:73` ·
    `base:86/97/106/253` · `esports_scrims:104` · `settings:667`），落点全有。"""
    return split_pieces(HTML_TAG.sub(" ", JINJA_TAG.sub(" ", text)), need_cjk=True)


def shell_words(modules: list[str] | None = None, all_code: bool = True) -> set[str]:
    """壳里那些模块的所有字符串字面量，切成词。

    `all_code=True`（默认）走整个 `code/*.py`（规则 6）；`False` 只走 `qt_*.py`，
    `modules` 再窄一层（`--shells-only --all-shells` 那一路）。"""
    files = sorted(CODE.glob("*.py")) if all_code else sorted(CODE.glob("qt_*.py"))
    if modules:
        #: ⚠ 第 118 轮：点名了模块就**在整个 `code/*.py` 里挑**，不再只挑 `qt_*.py`。
        #: 以前这里从 `qt_*.py` 里挑，于是 `recommend.py` / `data_move.py` / `live_collect.py` /
        #: `panel_app.py` 这些**不是 `qt_` 开头**的模块永远进不了严口径的干草堆 ——
        #: `_esports_recommend.html:18` 那句「选手还是主播」壳里真在 `recommend.py` 里，
        #: 条目里写了 `qt_recommend`（壳那一版）也白搭。现在条目里写谁就是谁
        want = {f"{name}.py" for name in modules}
        all_files = sorted(CODE.glob("*.py"))
        picked = [path for path in all_files if path.name in want]
        if picked:
            files = picked
        elif not all_code:
            files = [path for path in all_files if path.name.startswith("qt_")]
    words: set[str] = set()
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # noqa: PERF203
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.add(node.value)
                #: ⚠ 第 118 轮多存一份**抹掉空白**的：`_stats_mates.html:77` 模板那边是
                #: 「将鼠标停在队友名字上可以看到ID」（`ID` 挨着中文写、没有空格），
                #: 壳那边是「…可以看到 ID」—— 严口径逐字相等就对不上（差一个空格）。
                #: 规则 7（抹空白包含式）宽口径一直在用，这一份把它补给严口径
                words.add(flat(node.value))
                for piece in split_pieces(node.value, minimum=4):
                    words.add(piece)
    return words


#: 开头那一整块 Jinja 注释（规则 9）。
#: ⚠ `\{#.*?#\}` 那个非贪婪匹配**会在注释自己提到的 `-#}` 上提前收工** ——
#: `_stats_banner.html:1-4` 那块说明里有一句「开头、结尾的减号（{#- 和 -#}）是为了…」，
#: 于是 `:4` 尾巴上那三片（「是为了不往页面里多塞换行」「拆分前后渲染出来的」「要逐字节一样」）
#: 泄漏到正文里，被当成界面字。所以开头那一块**单独走一趟**：从文件头一直涂到
#: 第一个以 `{%` 或 `<` 开头的行为止。
LEADING_COMMENT = re.compile(r"\A\s*\{#.*?(?=^\s*(?:\{%|<)|\Z)", re.S | re.M)


def strip_js_template(text: str) -> str:
    """规则 10：**整个文件一个 `<` 都没有**的就是 JS include，整份不量。

    `_autosave_js.html`（9 片）、`_tools_launch_*_script.html` 那一族、
    `tools_launch_files.js` 都是 `{% block scripts %}<script>` 里 include 进去的**纯 JS**：
    父模板带着 `<script>` 标签、它们自己没有，所以 `SCRIPT` 那条剥不掉。
    那 9 片全是 JS 注释（「这类表单里的按钮也走这里」「路径一般是粘贴的」），
    壳里对应的是 Qt 的信号槽，不是字面量。"""
    if "<" not in text:
        return ""
    return text


def strip_comments(text: str) -> str:
    """`<script>` 整块 + `{# … #}` 换成空格、**换行留着**（行号要能对上），
    再去掉 HTML 注释（规则 2）、`{% %}` 里的字面量（规则 3）和那四个属性（规则 4）。

    ⚠ 那个 Jinja 注释可以跨行 —— 按行去掉注释再抓就白去了：`_share.html:1-4`
    那四行说明、`_update.html:1-10` 那一整段都是注释，全是给人看的、不是界面字。
    """
    text = strip_js_template(text)
    text = LEADING_COMMENT.sub(blank, text)
    text = SCRIPT.sub(blank, text)
    text = JINJA_COMMENT.sub(blank, text)
    text = HTML_COMMENT.sub(blank, text)
    text = JS_LINE_COMMENT.sub(blank, text)  #: ⭐ 第 130 轮：裸 JS 片段那几片的整行 // 注释
    text = JS_TAIL_COMMENT.sub(blank, text)  #: ⭐ 同行的行尾 // 注释（上面那两道闸之内）
    text = TAG.sub(lambda m: TAG_LITERAL.sub(blank, m.group(0)), text)
    return TOOLTIP_ATTR.sub(blank, text)


#: `{% … %}` 整段（规则 3 要在里面找引号对）
TAG = re.compile(r"\{%.*?%\}", re.S)


def pieces_of(text: str, minimum: int) -> list[tuple[str, int]]:
    """一行一行的候选片：`[(片, 行号)]`（行号从 1 数）。"""
    out = []
    for line_no, line in enumerate(text.splitlines(), 1):
        for hit in CJK.findall(line):
            for piece in tag_pieces(hit):
                if len(flat(piece)) >= minimum:
                    out.append((piece, line_no))
    return out


def haystack(modules: list[str] | None, all_code: bool, loose: bool) -> tuple[set[str], str]:
    """干草堆：`(词集合, 抹掉空白并接起来的一整坨)`。

    ⚠ 那一坨是**直接接**的、中间不加分隔符：壳里 `f"数据文件夹已经从 {a} 搬到了 {b}"`
    切成两段字面量，模板那半句正好横跨这个边界 —— 接起来才找得到。"""
    words = shell_words(modules, all_code)
    return words, flat("\n".join(sorted(words)))


def one(path: Path, words: set[str], blob: str, minimum: int, top: int, loose: bool):
    """一个模板：缺哪些（`{片: 行号}`）+ 按长度排好的前 `top` 条。

    `loose` 是规则 7 + 8：抹掉空白的包含式、整行覆盖。"""
    text = strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    missing: dict[str, int] = {}
    lines = text.splitlines()
    hits = [CJK.findall(line) for line in lines]
    for line_no, found in enumerate(hits, 1):
        if not found:
            continue
        pieces = [piece for run in found for piece in tag_pieces(run)]
        pieces = [piece for piece in pieces if len(flat(piece)) >= minimum]
        if not pieces:
            continue
        if loose and any(flat(piece) in blob for piece in pieces):
            continue  # 规则 8：这一行壳里有对应的话，剩下的半句是 `{{ }}` 切开造成的
        for piece in pieces:
            #: ⭐ 第 125 轮：严口径原来走 `piece in words`（**逐词相等**）—— 模板那句被
            #: `{{ }}` 切成 `正在把数据` + `到`，壳里那个词是 `正在把数据搬到`，逐词相等
            #: 永远对不上 ⇒ `base.html:86/97/106/253` 四条全是这么报的（壳里 `qt_ask.py:98-108`
            #: 的 `MOVE_COPYING` 那几句**明明有**，`qt_ask` 也在 `base` 那个 SHELLS 名单里）。
            #: ⇒ 两档都走 `in blob`（抹掉空白的包含式，`haystack()` 那个接起来的一坨）；
            #: `loose` 只管上面「整行覆盖」那一档
            if flat(piece) in blob:
                continue
            missing.setdefault(piece, line_no)
    ranked = sorted(missing.items(), key=lambda kv: (-len(kv[0]), kv[1]))
    #: `--top 0` = 全列（第 117 轮：原来 `ranked[:0]` 是**空表**，
    #: 「全列」写成 0 反而一条都不列）
    return path, missing, ranked if not top else ranked[:top]


def key_of(name: str):
    """这个模板归哪一条 → `(条目名, 模块, 怎么匹配上的)`。

    三档，一档比一档松（第 120 轮）：

    1. **精确**：`SHELLS` 里有和 `stem` 一模一样的名字（`base` → `base`）
    2. **前缀**：条目名是 `stem` 的开头（`_esports_follow` ← `esports`、
       `recordings_watch` ← `recordings`）
    3. **子串**：条目名在 `stem` 中间（第 117 轮那条老路：`stats` 匹配
       `_stats_maps.html`、`tools` 匹配 `tools_ui_calibration.html`）

    ⚠ 第 117 轮只有第 3 档 —— `prefix in stem` 一把梭，取最长的那个。碰巧都对过
    （`_recordings_watch` 匹配 `recordings_watch.html`），也碰错过（`tools_launch`
    收走 `tools_launch_mine`，条目里那个鬼模块就是这么来的）。现在三档分开记，
    `--check-shells` 那本账把「怎么匹配上的」印出来：**靠子串蒙对的那些一眼看得见**。

    第 120 轮量完的分布（`--check-shells` 那一列）：精确 21 个模板、前缀 53 个、
    **子串 0 个**、没条目 8 个。原来子串有 4 个 —— `_stats_everyone` / `_cards` /
    `_locked` / `_tables` 那四片靠子串落到 `everyone` 那条上，这一轮补了精确的
    `stats_everyone`，那一列从此归零：**以后这一列再出现东西，就是有人新加了一个
    夹在中间的条目名，该去看看是不是该补精确条目。**
    """
    stem = name[:-5] if name.endswith(".html") else name
    if stem in SHELLS:
        return stem, tuple(SHELLS[stem]), "精确"
    hits = [(prefix, tuple(v)) for prefix, v in SHELLS.items() if prefix and prefix in stem]
    if not hits:
        return None, None, ""
    hits.sort(key=lambda pair: len(pair[0]), reverse=True)
    prefix, modules = hits[0]
    #: ⚠ 前缀那一档要拿**去掉开头下划线**的 stem 比：`_pool.html` 的 stem 是 `_pool`，
    #: 直接 `"_pool".startswith("pool")` 是 False —— 于是 51 个 partial 全被记成「子串」，
    #: 这一列就废了。`_esports_nav` → `esports_nav` → 前缀 `esports` ✓
    plain = stem.lstrip("_")
    how = "前缀" if plain.startswith(prefix) else "子串"
    return prefix, modules, how


def shells_for(name: str):
    """这个模板归哪几个模块（`--shells-only` 那个严口径的干草堆）。`key_of()` 的中间那一项。"""
    return key_of(name)[1]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="照模板查字串")
    parser.add_argument("--keys", nargs="*", help="只查这几个模板（文件名不带 .html）")
    parser.add_argument("--min", type=int, default=6, help="最少几个字（默认 6）")
    parser.add_argument("--loose-ceiling", default=None,
                        help="`--min 4` 那一档的缺省上限（文件里 `LOOSE_CEILING`）；`auto` 同一个数")
    parser.add_argument("--top", type=int, default=12, help="每个模板列前几条（默认 12；0 = 全列）")
    parser.add_argument("--all-shells", action="store_true",
                        help="每个模板都查全部模块（只在 --shells-only 那个严口径下有意义："
                             "宽口径本来就查整个 code/*.py）")
    parser.add_argument("--shells-only", action="store_true",
                        help="严口径：只查 qt_*.py、逐字相等（第 114 轮那个量法）")
    parser.add_argument("--json", action="store_true", help="每个模板一行 JSON")
    parser.add_argument("--strict-json", action="store_true",
                        help="= `--shells-only --json --top 0`：记账用（每行带口径和对的那几个模块）")
    parser.add_argument("--quiet", action="store_true", help="只出总数那一行")
    parser.add_argument("--check-shells", action="store_true",
                        help="只自检那张 SHELLS 表：写了 `code/` 下不存在的模块、或者一个条目里"
                             "重复的模块（第 118 轮量出过三个鬼：`qt_pool`、`qt_notices`、"
                             "`qt_tools_launch` —— 写错的后果是干草堆悄悄收窄），"
                             "末尾再摆一本「模板 → 条目」的账（第 119 轮）")
    parser.add_argument("--strict-keys", action="store_true",
                        help="配 `--keys`：名单里有对不上的模板名就 exit 1（第 120 轮）。"
                             "以前 `--keys` 是**子串**匹配，一个不存在的名字被别人的名字收进来"
                             "就「过了」—— 第 120 轮 `_recordings_watch_events.html` 被 "
                             "`_recordings_watch_clips.html` 收了，一本收进来就没人再查")
    parser.add_argument("--no-count", action="store_true",
                        help="配 `--check-shells`：只查幽灵和重复，不逐个模板量严口径"
                             "（那一趟要扫 45 个模块的 AST，十几秒）")
    args = parser.parse_args(argv)
    if args.strict_json:
        args.shells_only = True
        args.json = True
        args.top = 0

    if args.check_shells:
        have = {path.stem for path in CODE.glob("*.py")}
        ghosts = {}
        for key, modules in SHELLS.items():
            for name in modules:
                if name not in have:
                    ghosts.setdefault(name, []).append(key)
            dup = {name for name in modules if modules.count(name) > 1}
            if dup:
                print(f"重复：{key} → {'、'.join(sorted(dup))}")
        for name, keys in sorted(ghosts.items()):
            print(f"幽灵模块：{name}（写在 {'、'.join(keys)}）—— code/ 下没有这个文件")
        all_templates = sorted(TEMPLATES.rglob("*.html"))
        no_key = [path.name for path in all_templates if shells_for(path.name) is None]
        print(f"条目 {len(SHELLS)} 个、幽灵 {len(ghosts)} 个、有模板没条目的 {len(no_key)} 个（落回全部 qt_*.py）")
        for name in no_key:
            print(f"  没条目：{name}")
        if args.no_count:
            return 1 if ghosts else 0

        # ---------------------------------------------------------------- 模板 → 条目那本账
        # 第 119 轮：`qt_complete` 的 F 那本是「模块 → 声明几个类 / 挂上几个」，这一本是反方向
        # 「模板 → 记了哪几个模块 / 按那几条还缺几条」。两本对着看就知道哪一页的壳没人记账。
        # ⚠ 逐模板量要扫 45 个模块的 AST（十几秒），`--no-count` 跳过
        cache: dict = {}
        rows = []
        for path in all_templates:
            prefix, key, how = key_of(path.name)
            if key not in cache:
                cache[key] = haystack(list(key) if key else None, False, False)
            words, blob = cache[key]
            _p, missing, _ranked = one(path, words, blob, args.min, 0, False)
            rows.append((path.name, key, how, prefix, len(missing)))
        counted = sum(1 for row in rows if row[1])
        print(f"\n模板 → 条目（{len(rows)} 个模板、{counted} 个记了条目、"
              f"{len(rows) - counted} 个落回全部）　--min {args.min} 严口径")
        #: ⚠ 「怎么匹配上的」那一列（第 120 轮）：`子串·esports` 那种是**蒙对的** ——
        #: 条目名不在开头、只是恰好夹在中间。以后模板多了，这一列就是该补精确条目的清单
        for name, key, how, prefix, count in rows:
            who = "、".join(key) if key else "（没条目 → 全部 qt_*.py）"
            tag = f"{how}·{prefix}" if key else "没条目"
            print(f"  {name:<34} {count:>3} 条　{tag:<18} {who}")
        return 1 if ghosts else 0

    templates = sorted(TEMPLATES.rglob("*.html"))
    ghosts: list = []
    if args.keys:
        #: ⚠ 第 120 轮改成**精确**对（`p.name` 全名，或者 `p.stem` 纯名），带 `*` 的走 fnmatch。
        #: 以前是 `any(key in p.name …)` 子串匹配，坑在这儿：`--keys _recordings_watch_events.html`
        #: （那个文件不存在）被 `_recordings_watch_clips.html` 的**子串**收进来 —— 收进来一本、
        #: 量出 0 条、退出码 0，看起来「这一页过了」。现在对不上就打一行 ⚠ + `difflib` 最像的
        #: 三个，`--strict-keys` 还能让它 exit 1。
        #: ⚠ 另一半老坑：`p.stem` 会把开头的下划线吃掉（`_side.html` → `side`），所以
        #: 先按 `p.name` 全名找、再按 `p.stem` 纯名找（`--keys base` 和 `--keys base.html` 都认）
        import fnmatch  # noqa: PLC0415
        by_name = {path.name: path for path in templates}
        by_stem = {}
        for path in templates:
            by_stem.setdefault(path.stem, path)
        names = [path.name for path in templates]
        picked, ghosts = [], []
        for key in args.keys:
            plain = key[:-5] if key.lower().endswith(".html") else key
            if "*" in key:
                hits = [by_name.get(name) for name in names if fnmatch.fnmatch(name, key)]
                hits += [by_stem.get(stem) for stem in by_stem if fnmatch.fnmatch(stem, plain)]
            else:
                hits = [by_name.get(key), by_stem.get(plain)]
            got = [path for path in hits if path is not None]
            if not got:
                import difflib  # noqa: PLC0415
                ghosts.append((key, difflib.get_close_matches(key, names, n=3, cutoff=0.5)))
            #: ⚠ 这个循环变量原来叫 `one`，把模块级那个 `one()` 函数**盖掉了** ——
            #: 后面 `--check-shells` 那本账里 `one(path, words, blob, …)` 当场
            #: `TypeError: 'WindowsPath' object is not callable`（ruff F823 抓的）
            for path in got:
                if path not in picked:
                    picked.append(path)
        for key, near in ghosts:
            print(f"  ⚠ 没有这个模板：{key}" + (f"（最像的：{'、'.join(near)}）" if near else ""))
        templates = sorted(picked)
    if not templates:
        print("没对上的模板（全部 82 个的名字见 `--check-shells`）")
        return 1 if args.strict_keys or ghosts else 1

    loose = not args.shells_only
    words = blob = None
    cache: dict = {}
    total = 0
    if not args.json and not args.quiet:
        print(f"模板 {len(templates)} 个、最少 {args.min} 个字、"
              f"口径 {'整个 code/*.py + 包含式' if loose else '只 qt_*.py + 逐字相等'}")
    for path in templates:
        key = None if args.all_shells or loose else shells_for(path.name)
        cache_key = (key, loose)
        if cache_key not in cache:
            cache[cache_key] = haystack(list(key) if key else None, loose, loose)
        words, blob = cache[cache_key]
        one_path, missing, ranked = one(path, words, blob, args.min, args.top, loose)
        total += len(missing)
        who = "、".join(key) if key else ("全部 code/*.py" if loose else "全部 qt_*.py")
        if args.json:
            #: 一个模板一行：模板、对谁、缺几条、前几条（`[行号, 字串]`）
            #: ⚠ 第 118 轮：每行带上**口径**和**真正对的那几个模块**（`--strict-json` 那条路
            #: 就是靠这两样记账的：模块列是 `None` 的落回了全部 `qt_*.py`，说明 SHELLS 里没条目）
            print(json.dumps({"template": one_path.name, "shells": who, "modules": list(key) if key else None,
                              "mode": "loose" if loose else "strict", "minimum": args.min,
                              "missing": len(missing), "items": [[line_no, piece] for piece, line_no in ranked]},
                             ensure_ascii=False))
        elif not args.quiet:
            print(f"\n=== {one_path.relative_to(TEMPLATES)}　缺 {len(missing)} 条（对 {who}）")
            for piece, line_no in ranked:
                print(f"    :{line_no:<4} {piece}")
    if args.json:
        print(json.dumps({"total": total, "templates": len(templates), "minimum": args.min,
                          "loose": loose}, ensure_ascii=False))
    else:
        print(f"\n共缺 {total} 条")
    #: `--strict-keys`：模板都量完了，名单里对不上的那个名字也算一趟没过
    if ghosts and args.strict_keys:
        print(f"⚠ {len(ghosts)} 个 `--keys` 名字对不上（`--strict-keys`）")
    #: ⚠ 两档两个上限：`--min 6`（缺省）缺 0 才算过；`--min 4` 那一档走 `LOOSE_CEILING`。
    #: ⚠ **只有宽口径**（不带 `--shells-only`）才套这个上限：严口径是「只查 `qt_*.py` + 逐字相等」，
    #: `--min 4` 之下天然缺得多（第 122 轮量到 38 条），套上去就是**假红**
    ceiling = LOOSE_CEILING if (args.min < 6 and loose) else 0
    if args.loose_ceiling is not None and str(args.loose_ceiling).lower() != "auto":
        ceiling = int(args.loose_ceiling)
    bad = total > ceiling
    if bad:
        #: ⚠ 严口径（`--shells-only`）那一趟 `ceiling` 恒 0 —— 它是「逐字相等」量出来的，
        #: `--min 4` 之下天然缺得多，那一趟的数只当**看**，不当闸（见上面 `LOOSE_CEILING`）
        how = "宽口径" if loose else "严口径 `--shells-only`（这一趟的数只当看，不当闸）"
        print(f"❌ 缺 {total} 条 > 上限 {ceiling} 条（`--min {args.min}`、{how}）")
    return 1 if (bad or (ghosts and args.strict_keys)) else 0


if __name__ == "__main__":
    raise SystemExit(main())