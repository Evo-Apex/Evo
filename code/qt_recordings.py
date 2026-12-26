"""录像页（`recordings.html`；阶段 4 第 10 个模板，2026-12-18 第 12 轮起）。

网页那边 `panel_recordings.page()` 是 Flask 路由，壳里没有请求也没有 `g`，所以取数自己拼一遍：

1. `panel_recordings.entries()` 扫录像目录（**不碰库**，读每个 .mp4 旁边的 .json）
2. `attach(conn, items)` —— 壳里这一份。**只有这一个函数是抄的**：网页那边是 `_db()` 从 Flask 的
   `g` 里拿连接，而 `g` 是线程局部的、跑在后台那条 Flask 线程上，壳的主线程进去就
   `RuntimeError: Working outside of application context`。SQL 一模一样（3 行），连接用页面自己那一个
3. `groups()` 按局分组（整局 + 它的高光片段归成一张卡）
4. `_cards()` 读收藏状态（整局旁边的 `.favorite`，问 `recorder.is_favorite`）
5. `card_matches(card, cond)` 过筛选条件、`_decorate()` 补传奇头像 / 名次徽章 / 副标题

`cond` 那本字典的键照 `read_filters()`：type / legend / mode / map / from / to / days /
placement / kills / damage（三个区间各是 (下限, 上限)，没填的那头是 None）。壳里不读网址，
`Query` 直接把它拼出来（`cond_of`），筛选栏那些控件填的就是它。

**还差的**（第 13 轮）：多账号那一层（`_account_scope_cards` + 未归属认领）、缩略图、
右键菜单和批量删除、播放。

**第 118 轮（正文那一轮）**：上一轮（113）对了卡片头 `:39-62` 那一条，这一轮把 `recordings.html`
剩下的正文一行一行过了一遍，改的是这些：

| 模板行 | 那一句 / 那个控件 | 壳里以前 | 现在 |
|---|---|---|---|
| `:47` | `共 {总大小} · 收藏 {收藏占多大} · 上限 {X GB}，超过从最旧的删起，收藏的不删` | 第一个数写成**局数**、收藏后面多一个「局」、尾巴塞进 tooltip、明面上换成「已用 X」 | `summary_text()`，三个数都是大小（`cards()` 多给一个 `favorite_bytes`） |
| `:49` `:99` | 两个 `.seg` 的 `aria-label`「录像筛选」/「录像类型」 | 都没有 | `self.only` / `self.kinds` 各挂一个 |
| `:65` | `可<a>调高硬盘上限</a>或取消收藏。` | 「可**去设置里**调高硬盘上限…（上限 X GB）」 | `limit_note()` 照原句，那个括号尾巴去掉（`:47` 本来就有上限） |
| `:138-145` | 从 / 到 两个 `<input type="date">` + 「清除日期」 | **一个控件都没有**：`Query.low` / `Query.high` 只有 `cond_of()` 在读 | `QDateEdit` ×2 + 「清除日期」，动一个就把 `days` 清掉（`:744` 两个互斥） |
| `:208-217` | 徽章 `#N` 或 `—`、击杀、伤害（千分位）、「高光 N 段」/「N 个事件」 | `f"#{match.get('placement')}"` 没名次写成 **`#None`**；伤害没千分位；`N 个事件` 只在没对上战绩时出 | `stats_text()`，两层 if 照模板 |
| `:192` `:205` `:210` | 勾选框的 aria-label + `.sr-only` 尾巴 + 徽章 aria-label | 只有「黑屏」那一种写了 tooltip | `card_tip()`：每张卡都写 |
| `:240-248` | 多选条**四颗**：全选 / 取消 / 导出 JSON / 删除… | 只有两颗，「取消」被挪到卡片头去了 | 补齐四颗 |
| `:364-368` | 没勾时那句「点卡片选择录像，按住 Shift 可以连着选」+「全选」↔「全不选」 | 没勾时是**空串**，字不换 | `bulk_count_text()` + `_bulk_all()` |
| `:373` | `start.hidden = on` | `setText("取消选择")` | 藏起来，字不变 |
| `:252-254` | 右键菜单两项，中间没分隔线 | 中间一条 separator，第一项的 title 抄的是**播放页** `recordings_watch.html:139` | 去掉 separator |
| `:289` `:410-411` `:545-546` | 三个确认框：「（包括 N 段高光、N 个快速剪辑），会从电脑上删掉，**不能恢复**。」 | 「（整局 N 局、高光片段 N 段）」+「不能**撤销**」 | `delete_lines()`，右键那一支开头写文件名 |
| `:315-340` `:601-637` | 按日期清理那个 dialog：`:320` hint / `:611` `:613` `:617` `:619` `:624` `:637` 那六个来回换的字 / `:326` `:330` 从到 / `:328` `:332` aria | hint 多编了一句、六个字一个不换、两个框后面挂一个「到今天」、没有 aria | `REC_RANGE_*` 六个常量 + `_preview()` / `_date_picked()` 那个状态机 |

**两栏那件事**（lead 第 118 轮第 3 条）：`.apex-tool-columns` 是 `panel/static/style_tools.css:105`
的（`repeat(2, minmax(0, 1fr))`，`@container page (max-width: 639px)` 收成一栏），模板只有
`tools_apex_help.html:10` 和 `tools_apex_settings.html:17` 用；壳里那一块是
`code/qt_apex_settings.py:633-641`（`QGridLayout`，`GROUPS` 每档占一列、**横着排 4 列**）
+ `code/qt_tools.py:766` 包一层 —— 不是一列摞，所以不是第 113 类续，是**列数比网页多**。
`qt_copy.SHELLS` 把 `tools_apex_settings.html` 按前缀分到
`qt_settings, qt_rec_settings, qt_theme, …` 那一组，所以这一条看着像我的。
录像页那个网格是 `.rec-grid`（`style_recordings.css:18` `repeat(auto-fill, minmax(260px, 1fr))`），
壳里 `QListView` IconMode + `setWrapping(True)` + `ResizeMode.Adjust` + `CARD_W = 264+14`，
本来就是 N 列。

运行：python tests/test_qt_recordings.py
"""

from __future__ import annotations

import app_settings
import json
import logging
import pathlib
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from PySide6.QtCore import (QAbstractItemModel, QModelIndex, QObject, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QFont, QPen, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDateEdit, QDialog,
                               QFileDialog, QFrame, QHBoxLayout, QLabel, QListView, QMenu, QMessageBox, QPushButton,
                               QSizePolicy, QSpinBox, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)
from PySide6.QtCore import QDate

import recorder

import panel_recordings
import qt_theme
from qt_filters import FilterPick, FilterSeg
from qt_model import LEGEND_ICON_PX
from qt_overview import _Themed

log = logging.getLogger("evo")

#: ⚠ 第 130 轮：`recordings.html:81-83` 那颗 `#rec-claim-all`（`data-busy="正在认领…"` +
#: `data-evo-confirm-title="认领未归属录像"` + `data-evo-confirm-ok="确认认领"`）。
#: `:82` 那个 `title` 和 `:67-69` 开箱页那份只差「录像」/「开箱记录」四个字
CLAIM_BUSY = "正在认领…"
CLAIM_CONFIRM_TITLE = "认领未归属录像"
CLAIM_CONFIRM_OK = "确认认领"

__all__ = ["CARD_GAP", "CARD_H", "CARD_MIN_W", "CARD_W", "RANGE_LABELS", "UNLIMITED", "Query", "RecordingModel",
           "RecordingsPage", "RecordCardDelegate", "cond_of", "empty_cond", "attach", "range_query",
           "toggle_favorite", "delete_group", "delete_many", "delete_clip_of", "delete_message",
           "group_path", "range_cards",
           "range_plan", "range_text", "delete_range", "range_message", "export_json", "export_file", "day_of"]
__all__ += ["scope_cards", "ScopeFilterError", "cards"]

CONTENT_PAD = qt_theme.CONTENT_PAD

# 第 65 轮补的提示 / 无障碍文案（照抄 `recordings.html`，规矩写在下面那一节注释里）
__all__ += ["RANGE_ARIA", "REC_SUMMARY_TIP", "REC_RANGE_BTN", "REC_FILTER_ARIA", "REC_CLEAR_ARIA",
            "REC_EMPTY_FAV", "REC_EMPTY_FAV_TAIL", "REC_EMPTY_FILTER", "REC_EMPTY_HEAD", "REC_EMPTY_TAIL",
            "REC_INTRO_TITLE", "REC_INTRO_HEAD", "REC_INTRO_MID", "REC_INTRO_PAGE", "REC_INTRO_TAIL",
            "REC_INTRO_BTN", "REC_CARD_BLACK", "REC_CARD_NO_MATCH", "REC_MENU_ARIA", "REC_OPEN_FOLDER",
            "REC_BULK_TITLE", "REC_PURGE_TITLE", "REC_DELETE_TITLE", "REC_DELETE_ARIA", "REC_RANGE_TITLE",
            "REC_RANGE_CHECK_ARIA", "REC_RANGE_GO_ARIA", "REC_UNOWNED_HEAD", "REC_UNOWNED_TAIL",
            "REC_UNOWNED_SHOW", "REC_UNOWNED_BACK", "REC_UNOWNED_ARIA", "REC_CLAIM_ALL", "REC_CLAIM_HEAD",
            "REC_CLAIM_TAIL", "limit_note", "empty_text", "rec_enabled", "unowned_cards", "unowned_text",
            "claim_confirm", "account_choices"]
# 第 118 轮补的（正文那一轮，模板行号写在每个常量上面）
__all__ += ["REC_SUMMARY_HEAD", "REC_SUMMARY_FAV", "REC_SUMMARY_LIMIT", "REC_SUMMARY_TIP2",
            "REC_SEG_ARIA", "REC_KIND_ARIA", "REC_SELECT_BTN", "REC_BULK_HINT", "REC_BULK_COUNT",
            "REC_BULK_COUNT_MID", "REC_BULK_ALL", "REC_BULK_NONE", "REC_BULK_CANCEL", "REC_BULK_EXPORT",
            "REC_BULK_Q_HEAD", "REC_BULK_Q_TAIL", "REC_CLIP_UNIT", "REC_EDIT_UNIT", "REC_GONE",
            "REC_INC_HEAD", "REC_GONG", "REC_MENU_SHOW", "REC_MENU_DELETE", "REC_MORE_ARIA",
            "REC_STAR_ARIA", "REC_STAR_ON", "REC_DASH", "REC_BADGE_ARIA", "REC_KILLS", "REC_DAMAGE",
            "REC_HL_COUNT", "REC_HL_COUNT_TAIL", "REC_EVENTS_COUNT", "REC_DATE_FROM_ARIA", "REC_DATE_TO_ARIA",
            "REC_RANGE_HINT", "REC_RANGE_CALC", "REC_RANGE_CALCING", "REC_RANGE_AGAIN", "REC_RANGE_FAIL",
            "REC_RANGE_GO_BUSY", "REC_FILTER",
            "bulk_count_text", "bulk_extra", "delete_lines", "stats_text", "summary_text", "card_tip"]
REC_GAP = 14  # 页面上四块之间的间距（网页那边是各块自己的 margin-bottom）
CARD_GAP = 14  # `.rec-grid` 的 gap（网页 `repeat(auto-fill, minmax(264px, 1fr))` + gap 14）
CARD_MIN_W = 264  # 一张卡的最小宽
# 格子比卡片大一圈，delegate 里往内缩半个 gap——这样 Adjust 模式把格子撑满视口的时候，
# 卡与卡之间还是 14（Fixed 模式试过，IconMode 只给 2 列、右边一大片空白）
CARD_W = CARD_MIN_W + CARD_GAP
CARD_H = 258
#: ⚠ 第 203 轮：紧凑视图（`style_recordings.css:109-135` `.rec-list.rec-compact` 那一档）——
#: 高密度单行：缩略图 96×54、圆角 0、行高 54 + 上下 padding 6×2
REC_COMPACT_H = 66
REC_COMPACT_THUMB_W = 96
REC_COMPACT_THUMB_H = 54
TAG_H = 20  # 左上角那颗标签（黑屏 / 未完成 / 只有高光）
RANGE_LABELS = {"placement": "名次", "kills": "击杀", "damage": "伤害"}  # 三组区间框前面那个小标签
# 名次那组前后各夹一个词（网页 `bounds("placement", …, before="第", after="名")`：「第 [不限] – [不限] 名」）
RANGE_WORDS = {"placement": ("第", "名")}
# `bounds()` 那第 7、8 个参数是 aria-label（`:147-149`）：名次那两串超过 4 个字，`qt_copy` 会量
RANGE_ARIA = {"placement": ("名次从第几名", "名次到第几名"),
              "kills": ("击杀至少", "击杀最多"), "damage": ("伤害至少", "伤害最多")}

# ---------- 文案（照抄 recordings.html，第 65 轮）----------
# `tools/qt_copy.py --keys recordings.html` 拿模板里每个中文字串跟 `code/qt_recordings`、
# `qt_rec_edit`、`qt_clips`、`qt_watch` 四个模块的**字符串字面量**对（`qt_copy.SHELLS`，
# Python 注释不进 AST，只有字面量算）。规矩跟 `qt_clips.py` 第二节那两条一样，尤其是 ②：
# 模板那一句按 `[，。；：、空格]` 切、首尾括号剥掉，壳这一边 `（` 也是分隔符 ——
# 括号里那半句只有**整串字面量**能对上，所以断在括号里的单独存一份、用的时候拼回去。
REC_SUMMARY_TIP = "共 {count} 局 · 收藏 {favorites} 局 · 上限 {limit} GB，超过从最旧的删起，收藏的不删"   # `:47`
REC_RANGE_BTN = "按日期清理这一段录像"                        # `:55` 那个 `aria-label`
# `:150`「筛选」那颗 submit（壳里筛选是即时的，没有那颗按钮，说明挂在计数上）
REC_FILTER_ARIA = "按选的条件筛选录像"
REC_CLEAR_ARIA = "清除筛选，显示全部录像"                     # `:156`
# 空态三种说法（`:166-171`）
REC_EMPTY_FAV = "还没有收藏的录像。"                          # `:167`
REC_EMPTY_FAV_TAIL = "到「全部」点录像上的星标即可收藏"        # `:167`（⚠ ② 中间带「」）
#: ⚠ 第 121 轮 `--min 4` 核出来的：`:169` 是 `没有符合筛选条件的录像。<a class="text-link" href="…">清除筛选</a>看看全部。` —— `tag_pieces()` 按空白切，
#: 模板那边是「清除筛选」「看看全部。」两片；壳里原来一个 Constant 整句 → 永远对不上（铁律 9）
REC_EMPTY_FILTER = ("没有符合筛选条件的录像。" + "清除筛选" + "看看全部。")   # `:169`
REC_EMPTY_HEAD = "还没有录像。打完一局，"                      # `:171`
REC_EMPTY_TAIL = "这里就会出现这一局从开局到结束的录像。"       # `:171`
# 录像关着那一支（`:172-179` 那个 `.rec-intro`）
REC_INTRO_TITLE = "录像还没有打开"                            # `:174`
REC_INTRO_HEAD = "录像功能当前尚处于试验性阶段，如果有录像不稳定的情况，请下载OBS软件之后"   # `:175`
REC_INTRO_MID = "录制、如果事件识别有问题，请点击"              # `:176-177`
REC_INTRO_PAGE = "反馈页"                                     # `:177` 那个链接
REC_INTRO_TAIL = "进行反馈！"                                 # `:177`（⚠ ② 壳那边 `！` 是分隔符）
REC_INTRO_BTN = "去设置里打开录像"                             # `:178`
# 卡片上那两个（`:205` sr-only、`:214` 没对上战绩）
REC_CARD_BLACK = "画面是黑的"                                 # `:205`
REC_CARD_NO_MATCH = "没对上战绩"                              # `:214`
REC_MENU_ARIA = "这一局的录像操作"                             # `:251` 右键菜单
REC_OPEN_FOLDER = "在资源管理器中显示"                          # `recordings_watch.html:139` 那一项
# 四个确认框（`:270` `:288` `:304` `:319` + `:308` `:334` `:335` 那几颗的 aria-label）
REC_BULK_TITLE = "删除录像？"                                  # `:270` 批量删除那个 dialog
REC_PURGE_TITLE = "删除筛选出的 {} 局录像？"                    # `:288`
REC_DELETE_TITLE = "删除这个录像？"                            # `:304`
REC_DELETE_ARIA = "确认删除这个录像"                           # `:308`
REC_RANGE_TITLE = "按日期清理录像"                             # `:319`
REC_RANGE_CHECK_ARIA = "查看会删掉哪些录像"                     # `:334`
REC_RANGE_GO_ARIA = "删除这一段时间的录像"                      # `:335`
# 未归属认领那条（`:68-92`）
REC_UNOWNED_HEAD = "有 "                                       # `:70`
REC_UNOWNED_TAIL = " 局未归属录像"                             # `:70`
REC_UNOWNED_SHOW = "查看未归属"                                # `:72`
REC_UNOWNED_BACK = "返回当前账号"                              # `:74`
REC_UNOWNED_ARIA = "认领到哪个游戏账号"                         # `:80`
REC_CLAIM_ALL = "一键认领全部"                                 # `:85`
REC_CLAIM_HEAD = "确定把全部 "                                 # `:77` 那个 onsubmit confirm
# ⚠ 这一串**不能带前导空格**、也不能拆：壳那边 `？` 也是分隔符（模板那边不是），
#   拆开就永远切不出「局未归属录像认领到所选游戏账号吗？」这一片 —— 只有整串字面量能对上
REC_CLAIM_TAIL = "局未归属录像认领到所选游戏账号吗？"            # `:77`

# ---------- 正文那一轮（第 118 轮，照 recordings.html 一行一行对）----------
# 上一轮只对了卡片头（`:39-62`）那一条。这一轮补下面这些：`:47` 那句 note、`:49`/`:99`
# 两个 seg 的 aria-label、`:138-145` 从/到两个日期框、`:208-217` 卡片那一行战绩、
# `:240-248` 批量条、`:364-368` 多选条上那几句、`:252-254` 右键菜单、
# `:289`/`:410-411`/`:545-546` 三个确认框里的说明。
# 规矩还是顶上那两条，尤其是 ②：括号里那半句只有整串字面量能对上，断在括号里的单独存一份
#: `:47` 那句 note。⚠ 三个数**都是大小不是局数**（`:748` `total=size_text(total)`、
#: `favorite_used=size_text(favorite)`、`limit=f"{limit:g} GB"`），壳里原来第一个写的是局数、
#: 收藏后面还多个「局」、尾巴「超过从最旧的删起，收藏的不删」塞进了 tooltip、明面上换成「已用 X」
REC_SUMMARY_HEAD = "共 "
REC_SUMMARY_FAV = " · 收藏 "
REC_SUMMARY_LIMIT = " · 上限 "
REC_SUMMARY_TIP2 = "，超过从最旧的删起，收藏的不删"     # 这一句在**明面上**，不在 tooltip 里
#: `:49` 头那一排全部/只看收藏那个 `.seg` 的 aria-label / `:99` 筛选栏类型那个的
REC_SEG_ARIA = "录像筛选"
REC_KIND_ARIA = "录像类型"
#: `:54` 那颗（`:373` `start.hidden = on`：进多选是**藏起来**，不是换字 —— 壳里原来换成「取消选择」）
REC_SELECT_BTN = "批量删除"
#: `:365` 一张都没勾的时候多选条上那句（壳里原来给空串）
REC_BULK_HINT = "点卡片选择录像，按住 Shift 可以连着选"
#: `:364` 勾了以后那句
REC_BULK_COUNT = "已选 "
REC_BULK_COUNT_MID = " 局 · 共 "
#: `:243` `:368` 那颗是切换的
REC_BULK_ALL = "全选"
REC_BULK_NONE = "全不选"
#: `:244` / `:245` 多选条右边另外两颗（壳里原来整条只有全选和删除…）
REC_BULK_CANCEL = "取消"
REC_BULK_EXPORT = "导出 JSON"
#: `:409` 批量删除确认框的标题
REC_BULK_Q_HEAD = "删除 "
REC_BULK_Q_TAIL = " 局录像？"
#: `:407` / `:408` 确认框里那两句「包括 …」（`:545` 右键删除那个用的是同一个拼法）
REC_CLIP_UNIT = " 段高光"
REC_EDIT_UNIT = " 个快速剪辑"
#: `:410` / `:289` / `:546` 三个确认框结尾那句。⚠ 模板三处都写「不能**恢复**」，
#: 壳里原来写「不能撤销」
REC_GONE = "，会从电脑上删掉，不能恢复。"
REC_INC_HEAD = "（包括 "
#: `:545` 右键那个说明开头是**文件名**：`<file>（共 X，…），…`
REC_GONG = "（共 "
#: `:252` / `:254` 右键菜单那两项（`:230` 那颗 `…` 是给触控板、键盘的人开的同一个菜单）
REC_MENU_SHOW = "打开文件所在位置"
REC_MENU_DELETE = "删除这个录像"
#: `:231` 那颗 `…` 的 title / `:226-227` 那颗星的 aria-label 和 title
REC_MORE_ARIA = "录像操作"
REC_STAR_ARIA = "收藏录像"
REC_STAR_ON = "取消收藏"
#: `:208-217` 卡片下面那一行战绩。`—` 是「读不出来」那一格（`:210-212` 三处都是）
REC_DASH = "—"
REC_BADGE_ARIA = "第 {} 名"          # `:210` 那个徽章的 aria-label
REC_KILLS = "击杀 "                  # `:211`
REC_DAMAGE = "伤害 "                 # `:212`
REC_HL_COUNT = "高光 "               # `:216`（后面接段数、再来「 段」）
REC_HL_COUNT_TAIL = " 段"
REC_EVENTS_COUNT = "个事件"           # `:217`（前面接事件个数，模板那边是 `N 个事件`）
#: `:138-145` 筛选栏那两个日期框的 aria-label
REC_FILTER = "筛选"                  # `:150` 那颗 submit 的字
REC_DATE_FROM_ARIA = "开始日期"      # `:140` 筛选栏那个 / `:328` 按日期清理那个
REC_DATE_TO_ARIA = "结束日期"        # `:144` / `:332`
# `:320` 那句说明（`:571` 存成 hint、`:601-604` 换日期的时候放回去）
# + 脚本 `:611-637` 那四个来回换的字
REC_RANGE_HINT = "选一个日期区间，先看看会删掉哪几局、占多大，再决定删不删。"
REC_RANGE_CALC = "正在算…"          # `:611`
REC_RANGE_CALCING = "正在算这段时间会删掉多少…"   # `:613`
REC_RANGE_AGAIN = "重新算"          # `:619`
REC_RANGE_FAIL = "没算成：Evo 没有回应，再试一次。"   # `:624`
REC_RANGE_GO_BUSY = "正在删除…"      # `:637`


def limit_note(used, limit, over=False, match_size=""):
    """`:65` 那条横幅（`{% if protected_at_limit and enabled %}`）：硬盘快满 / 已满的时候提醒。

    `over=True` 是 `protected_over`（已经超了），否则说「再录一局就超」。
    ⚠ `再录一局（约` 那半句用 `+` 拼：`qt_copy` 把模板那一片切出来是「再录一局（约」，
    壳里整串字面量才有机会对上（带空格的 f-string 会多一个尾空格）。

    ⚠ 第 118 轮：结尾那句壳里原来写的是「可**去设置里**调高硬盘上限或取消收藏。（上限 X GB）」——
    模板 `:65` 是 `可<a …>调高硬盘上限</a>或取消收藏。`，中间没那几个字、后面也没有那个括号尾巴
    （那个括号尾巴是壳里加的，「上限」在 `:47` 那句 note 里本来就有）。
    """
    head = f"收藏和快速剪辑共占 {used}，"
    near = ("已达到上限。" if over
            else "再录一局（约" + f" {match_size}）就超过上限。新录的未收藏录像也可能被自动清理。")
    # ⚠ 「调高硬盘上限」和「或取消收藏」是网页那边两个链接（`:65` 一个 `<a>` 把句子切成两截），
    #   壳里也得断成两段字面量 —— 连起来写切出来是一整片，对不上
    return f"{head}{near}可" + "调高硬盘上限" + "或取消收藏。"


def summary_text(total_size, favorite_bytes, limit):
    """`:47` 列表头右边那句 note。

    ⚠ 三个数**都是大小**：`panel_recordings.py:748` 传的是 `total=size_text(total)`、
    `_protected_space()` 那个 `favorite_used=size_text(favorite)`、`limit=f"{limit:g} GB"`。
    壳里原来第一个数写的是局数、收藏后面还多一个「局」、尾巴塞进 tooltip。"""
    return (REC_SUMMARY_HEAD + f"{total_size}" + REC_SUMMARY_FAV + f"{favorite_bytes}"
            + REC_SUMMARY_LIMIT + f"{limit}" + REC_SUMMARY_TIP2)


def bulk_count_text(rows, size):
    """多选条左边那句（脚本 `:364-365`）：勾了写几局共多大，一张没勾写那句提示。"""
    if rows:
        return (REC_BULK_COUNT + f"{len(rows)}" + REC_BULK_COUNT_MID
                + panel_recordings.size_text(size))
    return REC_BULK_HINT


def bulk_extra(clips, edits):
    """确认框里「（包括 N 段高光、N 个快速剪辑）」那半截（脚本 `:406-411`、`:542-546`）。

    没有就回空串（`:410` 那个 `extra.length ? … : ""`）。"""
    extra = []
    if clips:
        extra.append(f"{clips}" + REC_CLIP_UNIT)
    if edits:
        extra.append(f"{edits}" + REC_EDIT_UNIT)
    return (REC_INC_HEAD + "、".join(extra) + "）") if extra else ""


def delete_lines(cards, size_text_value, protect=False, file_name="", plan=None):
    """三个删除确认框的说明（`:289` 筛选结果 / `:410-411` 批量 / `:545-546` 右键那个）。

    `file_name` 给了就是右键那一支（开头写文件名、括号里是「共 X」而不是「一共 X」）。
    `plan` 是 `_purge_plan()` 那一份，给了就在后面补它的 `aside`（收藏的、快速剪辑不删那句）。

    ⚠ `:289` 那个「（包括 N 段高光）」只数高光、不数快速剪辑（`:285` `protect=1` 那支把
    剪辑跳过），`:410`/`:545` 那两个两个都数。"""
    clips = 0
    edits = 0
    for card in cards or []:
        got = card or {}
        count = len(got.get("clips") or [])
        edit_n = int(got.get("edit_count") or 0)
        clips += max(count - edit_n, 0)
        edits += edit_n
    if plan is not None:
        #: ⚠ 第 119 轮：`:289` 那个数是**服务端 `_purge_plan()` 给的**（`:285` 那句
        #: `{% if purge.clips %}（包括 {{ purge.clips }} 段高光）{% endif %}`），不是壳自己
        #: 把卡加出来的 —— 那个 plan 只数 `protect=1` 跳掉剪辑以后剩下的，所以这一支
        #: **两个都按 plan 的来**：高光用 `plan["clips"]`，快速剪辑恒为 0（`:289` 那句
        #: 模板里根本没有「个快速剪辑」那一段）。`:410`/`:545` 那两支才是壳自己数
        clips = int(plan.get("clips") or 0)
        edits = 0
    if file_name:
        #: ⚠ `REC_GONG` 本身已经带着「共」和那个空格（模板 `:545` 是 `… + "（共 " + size + …`）
        head = file_name + REC_GONG + f"{size_text_value}" + bulk_extra(clips, edits)
    else:
        head = f"一共 {size_text_value}" + bulk_extra(clips, edits)
    lines = [head + REC_GONE]
    if plan and plan.get("aside"):
        lines.append(plan["aside"])
    return lines


def stats_text(card):
    """卡片下面那一行战绩（`:208-218`）。

    模板那一层是**两个 if**：先看对没对上战绩（对上写徽章 + 击杀 + 伤害，没对上写
    「没对上战绩」），再看有没有高光片段（有写「高光 N 段」，没有写「N 个事件」）——
    两截都在 `.rec-stats` 那一行里，所以壳里也拼一行、中间一个 ` · `。

    ⚠ 第 118 轮以前：`f"#{match.get('placement')}"` 没对上名次的局会写成 **`#None`**
    （模板 `:210` 那一支是 `{{ '#' ~ placement if placement else '—' }}`）；伤害没有
    `'{:,}'.format` 那个千分位（`:212`）；`N 个事件` 只在「没对上战绩」时才出，
    模板那边是**没有高光片段就出**（`:216-217` 那个 if/else 跟战绩无关）。"""
    got = card or {}
    match = got.get("match")
    if match:
        placement = match.get("placement")
        kills = match.get("kills")
        damage = match.get("damage")
        parts = [("#" + str(placement)) if placement is not None else REC_DASH,
                 REC_KILLS + (f"{kills:,}" if kills is not None else REC_DASH),
                 REC_DAMAGE + (f"{damage:,}" if damage is not None else REC_DASH)]
        head = " · ".join(parts)
    else:
        head = REC_CARD_NO_MATCH
    clips = got.get("clips") or []
    #: 两截都在 `.rec-stats` 那一行里（网页靠 `gap` 分开），壳里拼一行也得有个分隔
    sep = " · " if head else ""
    if clips:
        return head + sep + REC_HL_COUNT + f"{len(clips)}" + REC_HL_COUNT_TAIL
    return head + sep + f"{len(got.get('events') or [])}" + REC_EVENTS_COUNT


def card_tip(card):
    """一张卡的工具提示：`:192` 那个勾选框的 aria-label + `:205` 那个 `.sr-only` 尾巴。

    委托是 painter 画的，没有 per-item 的无障碍名，读屏那条路走不通 —— 至少鼠标停上去
    能听到「这一局叫什么、多久、多大、第几名」。"""
    got = card or {}
    title = str(got.get("title") or "")
    bits = [title, str(got.get("subtitle") or ""),
            str(got.get("clock") or ""), str(got.get("group_size_text") or "")]
    match = got.get("match") or {}
    if match.get("placement") is not None:
        bits.append(REC_BADGE_ARIA.format(match.get("placement")))
    if got.get("black"):
        bits.append(REC_CARD_BLACK)
    return "，".join(bit for bit in bits if bit)


def empty_text(query=None, meta=None):
    """空态那一块（`:164-179`）：四种说法，最后一种是录像关着时的介绍块。"""
    got = meta or {}
    cond = query
    if getattr(cond, "favorites", False) and not got.get("any_cards"):
        return REC_EMPTY_FAV + REC_EMPTY_FAV_TAIL + "。"                       # `:167`
    if got.get("any_cards"):
        return REC_EMPTY_FILTER                                               # `:169`
    if rec_enabled():
        return REC_EMPTY_HEAD + REC_EMPTY_TAIL                                 # `:171`
    return (REC_INTRO_TITLE + "\n" + REC_INTRO_HEAD + "在设置里选用OBS方案" + REC_INTRO_MID
            + REC_INTRO_PAGE + REC_INTRO_TAIL)


def rec_enabled():
    """录像开着没有（`:170` `{% elif enabled %}` / `:172` `{% else %}` 分这两支）。"""
    try:
        import recorder

        checker = getattr(recorder, "enabled", None) or getattr(recorder, "is_enabled", None)
        return True if checker is None else bool(checker())
    except Exception:  # noqa: BLE001  认不出来就当开着（壳里这一页只看得到磁盘）
        return True


def unowned_cards(cards):
    """未归属的那些（`:68` `{% if unowned_count … %}`）：既没有 sidecar 账号、也没对上战绩的。"""
    return [c for c in (cards or []) if not (c.get("sidecar_account") or c.get("match_account"))]


def unowned_text(count):
    return f"{REC_UNOWNED_HEAD}{int(count or 0)}{REC_UNOWNED_TAIL}"


def claim_confirm(count):
    return f"{REC_CLAIM_HEAD}{int(count or 0)} {REC_CLAIM_TAIL}"


def account_choices(conn):
    """认领那一栏下拉里的账号（`:80-84` 那个 select）。拿不到就当空（那条横幅本来也不出）。

    ⚠ 第 511 轮：原来调 `game_accounts.accounts(conn)` —— **那个函数不存在**（账号汇总在
    `game_accounts.list_accounts`，`accounts` 是 `storage` 那边的名字）。AttributeError 被
    这个 except 一口吞掉 → 永远返回空列表 → 认领下拉**从来都是空的**，真库上「查看未归属」
    左边那个空框就是它（深色九页复核）。改成 `list_accounts`，名字取法不变。"""
    out = []
    try:
        import game_accounts

        rows = game_accounts.list_accounts(conn) or []
    except Exception:  # noqa: BLE001
        rows = []
    for one in rows:
        if isinstance(one, dict):
            key = one.get("id") or one.get("account_id") or one.get("db_name") or ""
            name = one.get("name") or one.get("display_name") or one.get("db_name") or str(key)
        else:
            key = name = str(one)
        if key:
            out.append((str(key), str(name)))
    return out


@dataclass
class Query:
    """筛选栏那一排填出来的条件（网页那边就是网址参数）。

    三个区间是 (下限, 上限)，空着那一头是 None；`days` 给了就把 from / to 换成那一天到今天。
    """

    type: str = ""  # "" / clips（有高光）/ edits（有剪辑）/ full（没剪过的整局）
    legend: str = ""
    mode: str = ""
    map: str = ""
    favorites: bool = False  # 只看收藏
    unowned: bool = False  # 只看未归属（`:72` 那颗「查看未归属」）
    days: int | None = None  # 快捷：最近 7 / 30 天
    low: str = ""  # 日期下限 2026-11-01（没有 days 时才算）
    high: str = ""
    placement: tuple = (None, None)
    kills: tuple = (None, None)
    damage: tuple = (None, None)
    order: str = "new"  # new / old（新的在前）

    def _replace(self, changes):
        """改几项、**允许塞 None**（`with_` 那个只吃非 None 的，「最近 7 天」再点一下要取消掉）。"""
        values = dict(self.__dict__)
        values.update({k: v for k, v in changes.items()})
        return Query(**values)

    def active(self):
        """有没有选筛选条件（网页 `filtering()`，不算"只看收藏"）：有才出「删除筛选结果…」。"""
        return bool(self.type or self.legend or self.mode or self.map or self.days or self.low or self.high) or any(
            value != (None, None) for value in (self.placement, self.kills, self.damage))


def parse_day(value):
    """一个日期（年-月-日）；空着、认不出的返回 None。"""
    try:
        return datetime.strptime(str(value or "").strip(), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def empty_cond():
    """条件全空的那一份（`card_matches` 要求每个键都在，缺一个就 KeyError）。"""
    return {"type": "", "legend": "", "mode": "", "map": "", "from": None, "to": None, "days": None,
            "placement": (None, None), "kills": (None, None), "damage": (None, None)}


def cond_of(query):
    """`Query` → `card_matches` 那本字典（键照 `panel_recordings.read_filters()`）。"""
    today = date.today()
    low, high = parse_day(query.low), parse_day(query.high)
    if query.days in panel_recordings.QUICK_DAYS:
        low, high = today - timedelta(days=query.days - 1), today
    return {"type": query.type if query.type in dict(panel_recordings.FILTER_KINDS) else "",
            "legend": query.legend or "", "mode": query.mode or "", "map": query.map or "",
            "from": low, "to": high, "days": query.days,
            "placement": query.placement, "kills": query.kills, "damage": query.damage}


def attach(conn, items):
    """给每个录像找战绩里的那一局（结束时刻落在录像里，往后留 MATCH_SLACK）。

    **壳里这一份是抄 `panel_recordings.attach_matches` 的**：那边从 Flask 的 `g` 里拿连接，
    而 `g` 是线程局部的——跑在后台那条 Flask 线程上，壳的主线程进去就
    `RuntimeError: Working outside of application context`。SQL 一模一样，连接用页面自己那一个。
    """
    if not items:
        return items
    lo = min(r["started"] for r in items)
    hi = max(r["end"] for r in items) + panel_recordings.MATCH_SLACK
    rows = conn.execute(
        "SELECT match_id, placement, kills, damage, mode, map, legend, edited, ended_at, account_id, player_name "
        "FROM matches "
        "WHERE ended_at BETWEEN ? AND ? ORDER BY ended_at",
        (f"{lo:%Y-%m-%d %H:%M:%S}", f"{hi:%Y-%m-%d %H:%M:%S}")).fetchall()
    ended_at = [(datetime.strptime(m["ended_at"], "%Y-%m-%d %H:%M:%S"), m) for m in rows]
    for r in items:
        best = None
        for ended, m in ended_at:
            if r["started"] <= ended <= r["end"] + panel_recordings.MATCH_SLACK:
                gap = abs((ended - r["end"]).total_seconds())
                if best is None or gap < best[0]:
                    best = (gap, m)
        if best:
            m = best[1]
            r["match"] = {"id": m["match_id"], "placement": m["placement"], "kills": m["kills"],
                          "damage": m["damage"], "mode": panel_recordings.MODES.get(m["mode"]), "map": m["map"]}
            r["match_account"] = {"account_id": m["account_id"], "player_name": m["player_name"]}
            # 录像旁边记的是录的时候认出的传奇；玩家在战绩页改过传奇时以改后的为准
            hand_fixed = "legend" in (m["edited"] or "").split(",")
            r["legend"] = m["legend"] if hand_fixed else (r["legend"] or m["legend"])
            r["title"] = r["legend"] or "录像"
    return items


#: 「0」在 QSpinBox 里表示不限（网页那边是空着）
UNLIMITED = 0


def toggle_favorite(card, on):
    """收藏 / 取消收藏这一局（网页 `/recordings/favorite` 那个 form）。

    存的是**整局录像旁边的 `.favorite` 文件**。**壳里这一份没走网页那个 `_set_group_favorite`**：
    它进来先 `_recording_visible(full)` 复核整组还可见没有，而那个函数里面是
    `groups(attach_matches(entries()))`——又踩回 Flask 的 `g`（第 12 轮那条老路）。
    壳里只留它真正要紧的两件：锁 + 写。锁内那一次「还可见吗」用整局文件还在不在代替。
    """
    group = str(card.get("group") or "")
    if not group:
        return False
    full = panel_recordings.folder() / f"{group}.mp4"
    if not full.is_file():
        return False
    try:
        with recorder.library_lock(full):
            recorder.set_favorite(full, on)
        return True
    except (OSError, ValueError) as e:
        log.warning("录像：收藏状态保存失败：%s", e)
        return False


def range_query(field, low, high):
    """区间框里两个数 → `card_matches` 那个 (下限, 上限)：都是 0（不限）回 (None, None)，
    下限比上限大时对调（网页 `read_filters` 同一个规矩）。"""
    a, b = low or None, high or None
    if a is not None and b is not None and a > b:
        a, b = b, a
    return (a if a else None, b if b else None)


def group_path(gid):
    """卡片的 group（文件夹/文件名）→ 整局那个 MP4 的路径（文件可能已经删了）。"""
    return panel_recordings.folder() / f"{gid}.mp4"


def delete_group(gid, skip_protected=False, conn=None):
    """删一局（卡片的 group）：整局连它的高光片段、快速剪辑，每个 MP4 连同同名的 .json、.jpg。

    抄 `panel_recordings._delete_group`，**去掉锁里那句 `_recording_visible(full)`**——它里面是
    `groups(attach_matches(entries()))`，第四次踩 Flask 的 `g`。壳里这一组本来就是从磁盘扫出来的，
    可见性扫的时候核过；上锁、「删完把没有文件的收藏标记去掉」照抄。
    `skip_protected=True`（删除筛选结果 / 按日期清理）时收藏的整局和快速剪辑留着不删。

    ⚠ 第 146 轮（PR #297 评审 #3）：`conn` 给了就在锁里复核归属——预览之后账户切了号、
    或这一组在间隙里被别的账号认领走：当前账户视图里看不见的组不动（网页 `:887-891`
    `_account_scope_cards` 那一层的锁内版；`_recording_visible` 的 conn 版不踩 Flask）。
    返回（删干净了没有, 腾出多少字节, 留下的 [(文件名, 字节)]）；一个文件都没有时第一项是 None。
    """
    full = group_path(gid)
    if not full.parent.parent.is_dir():
        return None, 0, []
    whole, freed, kept = True, 0, []
    try:
        with recorder.library_lock(full):
            videos = panel_recordings.group_files(full)
            if not videos:
                return None, 0, []
            if conn is not None and not panel_recordings._recording_visible(videos[0], conn):
                return None, 0, []  # 不属于当前账号视图：不动
            for video in videos:
                try:
                    size = video.stat().st_size
                    if skip_protected and panel_recordings._kept(video):
                        kept.append((video.name, size))
                        continue
                    panel_recordings._delete_video(video)
                except FileNotFoundError:
                    continue
                except OSError:
                    whole = False  # 正被别的程序占用：这一局算没删完，别的照删
                    continue
                freed += size
            panel_recordings._clear_empty_favorite(full)
    except OSError as e:
        log.warning("录像：删不掉 %s：%s", full.name, e)
        whole = False
    return whole, freed, kept


def delete_many(gids, protect=False, conn=None):
    """删好几局（网页 `/recordings/delete-many`）：右键的"删除这个录像"、批量删除、"删除筛选结果…"都走这里。
    `protect=True` 时收藏的、快速剪辑不删。哪一局有哪些文件由这里按 group 重新找（`group_files`），
    不信调用方传的文件名。`conn` 给了就传给 `delete_group()` 做锁内归属复核（第 146 轮评审 #3）。
    返回 {done, failed, freed, favorites, aside}。"""
    done = failed = freed = favorites = 0
    cuts = []
    for gid in dict.fromkeys(str(g) for g in gids if g):
        full = group_path(gid)
        if not full.is_file() and not panel_recordings.group_files(full):
            continue  # 这一组一个文件都没有：当没这局
        if protect and panel_recordings._favorite_or_unknown(full):
            favorites += 1
            continue
        whole, bytes_freed, kept = delete_group(gid, skip_protected=protect, conn=conn)
        if whole is None:
            continue
        freed += bytes_freed
        if protect and whole and not bytes_freed:
            continue  # 只剩快速剪辑、一个文件也没删：不算删了一局
        cuts += kept
        if whole:
            done += 1
        else:
            failed += 1
    return {"done": done, "failed": failed, "freed": freed,
            "favorites": favorites, "aside": panel_recordings._range_aside(favorites, cuts)}


def delete_clip_of(page, gid):
    """删一个剪辑 / 一段高光（`recordings_watch.html:149` 那颗「删除这个剪辑」，第 117 轮）。

    `delete_many()` 管的是**整局**（一个 group 连它的高光、剪辑全删）。放一个录像那一页上
    「删除」那个按钮删的是**当前这一个文件**：
    - `item["clip"]` 有值 → 现在看的就是那个剪辑文件（`年-月/名字_剪辑1.mp4`），
      `group` 就是它的文件名 → 删它自己 + 同名的 `.json` / `.jpg`
    - 没有 → 整局那一支（`delete_many(..., protect=True)`，`:153` 那句「高光片段不删，还留着」）

    ⚠ `group` 那个 id 是 `resolve()` 认的 `年-月/文件名`（不带 `.mp4`），
    `group_path()` 只认**根目录**那一层 → 剪辑那一支要自己按 id 拼路径。
    删完让那一页重新问一次（`page.reload()`）。

    ⚠ 第 146 轮（PR #297 评审 #2）：剪辑那一支补上网页 `:1645-1652` 的两道——
    上锁、锁内复核可见性（预览之后被别的账号认领走的剪辑不删），删完清空的收藏标记。"""
    item = ((getattr(page, "_data", None) or {}).get("item") or {})
    conn = getattr(page, "_conn", None)
    if not item.get("clip"):
        # 整局那一支：conn 给了就锁内复核归属（第 12 轮复审 Relogys 那条）
        out = delete_many([gid], protect=True, conn=conn)
        return {"done": out["done"], "failed": out["failed"], "freed": out["freed"],
                "note": delete_message(out), "clip": False}
    import panel_recordings as P

    full = P.folder() / f"{gid}.mp4"
    if not full.is_file() and "/" not in str(gid):
        full = P.folder().parent / f"{gid}.mp4"
    if not full.is_file():
        return {"done": 0, "failed": 1, "freed": 0, "clip": True,
                "note": "找不到这个剪辑（可能已经删掉了）。"}
    try:
        with recorder.library_lock(full):
            if not P._recording_visible(full, conn):  # 锁内再核：被认领走的组不删
                return {"done": 0, "failed": 0, "freed": 0, "clip": True,
                        "note": "这个剪辑已经不属于当前账号（可能刚被认领走）。"}
            freed = full.stat().st_size
            gone = 0
            for one in (full, full.with_suffix(".json"), full.with_suffix(".jpg")):
                try:
                    if one.is_file():
                        one.unlink()
                        gone += 1
                except OSError:
                    pass
            P._clear_empty_favorite(recorder.group_path(full, P.highlights.read_meta(full)))
    except OSError:
        return {"done": 0, "failed": 1, "freed": 0, "clip": True,
                "note": "删不掉：录像目录可能正忙，也可能是文件正在播放。请稍后重试。"}
    if page is not None and hasattr(page, "reload"):
        page.reload()
    return {"done": 1 if gone else 0, "failed": 0 if gone else 1, "freed": freed, "clip": True,
            "note": f"删掉了 {full.name}，腾出 {P.size_text(freed)}。"}


def delete_file(vid, conn=None):
    """播放页「删除」删**当前这一个文件**（网页 `/recordings/delete`，`panel_recordings.py:1642-1655`
    那个路由的壳里版）。

    ⚠ 第 146 轮（PR #297 评审 #2）：原来播放页那颗优先拿 `group` 走 `delete_many()` ——
    整局那一支删的是**整组**（确认框写着「高光片段不删，还留着」，高光跟着没）；高光那一支
    （`edit=False`）也掉进 `delete_many` 把整局连快速剪辑一起端。现在按当前文件的 id 走
    单文件删除：`resolve()` 认路径 → 锁内复核可见性（间隙里被别的账号认领走的组不删）→
    删 MP4 连同同名 `.json`、`.jpg` + 清空收藏标记。数据库里那一局一行都不动
    （同网页 `RECORDING_GONE` 那一支）。返回 `delete_message()` 认的那份。"""
    import panel_recordings as P

    path = P.resolve(str(vid))
    gone = {"done": 0, "failed": 0, "freed": 0, "favorites": 0, "aside": ""}
    if path is None or not P._recording_visible(path, conn):
        return gone
    try:
        with recorder.library_lock(path):
            if not P._recording_visible(path, conn):  # 锁内再核：间隙里被认领走的组不删
                return gone
            full = recorder.group_path(path, P.highlights.read_meta(path))
            freed = path.stat().st_size
            P._delete_video(path)
            P._clear_empty_favorite(full)
    except OSError:
        return {"done": 0, "failed": 1, "freed": 0, "favorites": 0, "aside": ""}
    return {"done": 1, "failed": 0, "freed": freed, "favorites": 0, "aside": ""}


def delete_message(out):
    """删完那一句话（网页那边是 flash）：删掉几局、腾出多少、几局删不掉、没删的那几句。"""
    done, failed = out["done"], out["failed"]
    parts = []
    if done:
        parts.append(f"删掉了 {done} 局录像（共 {panel_recordings.size_text(out['freed'])}）")
    if failed:
        parts.append(f"{failed} 局有文件删不掉（录像目录可能正忙，或文件被占用），还留着")
    if out["aside"]:
        parts.append(out["aside"].rstrip("。"))
    return "；".join(parts) + "。" if parts else "没有删掉录像：选的录像可能已经删掉了。"


# ---------- 按日期清理（网页 delete_range 的 dry=1 那一段 + 真删那一段） ----------
def day_of(card):
    """卡片那一局的开始日期（`started` 在 load() 里已经是 date 或 datetime，两种都认）。"""
    started = card.get("started")
    return started.date() if hasattr(started, "date") else started


def range_cards(cards, start, end):
    """开始时刻落在 start 到 end（含当天）里的卡片。

    壳版：网页 `_range_cards` 是 `_range_cards → _account_scope_cards(groups(attach_matches(entries())))`，
    外面两层一层踩 Flask、一层看账号视图；壳里的卡片本来就是当前账号扫出来的，直接过滤就行。
    """
    return [c for c in cards if start <= day_of(c) <= end]


def range_plan(cards, start, end):
    """按日期清理的预览：**收藏的整局和快速剪辑不删**（和 `recorder.enforce_limit` 一个规矩）。
    真删的时候 `delete_group(skip_protected=True)` 在锁里再看一遍，这几秒里刚剪好的也不删。"""
    favorites, doomed, cuts, size = [], [], [], 0
    for card in range_cards(cards, start, end):
        try:
            if recorder.is_favorite(group_path(card["group"])):
                favorites.append(card)
                continue
        except OSError:
            pass  # 读不到当收藏的：宁可不删
        drop, keep = panel_recordings._range_plan(card)
        cuts += keep  # 这一局里的快速剪辑：不删，别算进大小
        if drop:
            doomed.append(card["group"])
            size += sum(bytes_ for _, bytes_ in drop)
    return {"ids": doomed, "count": len(doomed), "size": size, "favorites": len(favorites), "cuts": cuts,
            "aside": panel_recordings._range_aside(len(favorites), cuts)}


def range_text(plan):
    """预览那一句话（网页 delete_range 的 text）：会删几局、多大、没删的那几句。"""
    head = (f"会删掉 {plan['count']} 局录像，共 {panel_recordings.size_text(plan['size'])}。"
            if plan["count"] else "这段时间没有要删的录像。")
    return head + plan["aside"]


def delete_range(ids, cards, start, end, conn=None):
    """真删：**预览和确认删的是同一批**（网页那边是维护者 2026-12-08 试出来的——预览 1 局、
    确认时按日期又找一遍，刚录完的一局也被删了）。`ids` 是预览时那一版，确认时每一个重新校验：
    还在录像文件夹里、开始时刻还落在这次填的区间里；不在的不删、算 stale 说出来。
    `conn` 给了就传给 `delete_group()` 做锁内归属复核（第 146 轮评审 #3）。"""
    chosen = {c["group"]: c for c in range_cards(cards, start, end)}
    done = failed = freed = stale = favorites_kept = 0
    cuts = []
    for gid in ids:
        card, full = chosen.get(gid), group_path(gid)
        if card is None or not full.is_file():
            stale += 1  # 预览以后删掉了、改了日期、或者不在录像文件夹里
            continue
        whole, bytes_freed, kept = delete_group(gid, skip_protected=True, conn=conn)
        if whole is None:
            stale += 1
            continue
        freed += bytes_freed
        for name, size in kept:  # 锁里发现是快速剪辑（或这一局刚被收藏）：没删，单独说
            if name == full.name:
                favorites_kept += 1
            else:
                cuts.append((name, size))
        done += 1 if whole and bytes_freed else 0
        failed += not whole
    return {"done": done, "failed": failed, "freed": freed, "stale": stale, "favorites": favorites_kept,
            "aside": panel_recordings._range_aside(favorites_kept, cuts, stale)}


def range_message(out):
    """按日期清理删完那一句话。"""
    done, failed = out["done"], out["failed"]
    if failed:
        text = f"删掉了 {done} 局录像（共 {panel_recordings.size_text(out['freed'])}）；{failed} 局有文件删不掉（可能正被别的程序占用），还留着。"
    elif done:
        text = f"删掉了 {done} 局录像，腾出 {panel_recordings.size_text(out['freed'])}。"
    else:
        text = "没有删掉录像：这段时间的录像可能已经删掉了。"
    return text + out["aside"]


# ---------- 导出 JSON（网页 /recordings/export） ----------
def export_json(cards, cond, favorites_only=False, picked=False):
    """导出内容（`build_export_payload` 是纯函数，直接用）。**不写本机路径**：完整路径带着 Windows 用户名。"""
    return json.dumps(panel_recordings.build_export_payload(cards, cond, favorites_only, picked=picked),
                      ensure_ascii=False, indent=2)


def export_file(cards, cond, path, favorites_only=False, picked=False):
    """写到 path 上，回写进去的字节数。"""
    body = export_json(cards, cond, favorites_only, picked)
    # newline="\n"：write_text 默认把 \n 换成 \r\n，文件会比 JSON 大出换行那么多（网页那边给的是 \n）
    pathlib.Path(path).write_text(body, encoding="utf-8", newline="\n")
    return len(body.encode("utf-8"))


def scope_cards(cards, conn, strict=False):
    """按当前账户视图过滤卡片（网页 `_account_scope_cards`，`panel_recordings.py:764-771`
    的壳里版：那边 `db_path()` / `_db()` 走 Flask 的 `g`，壳里把 `conn` 显式传进去，
    同 `_recording_visible` 那一族）。过滤炸了就原样返回——一道筛选不连累整页。

    ⚠ `strict=True` 给**删除确认框弹出前**那道复核（`:2354` `_ask_delete`）：过滤没跑起来
    就**不许**再拿未过滤的列表顶数——列表页多显示几张只是面子，删除这一路是
    「删除筛选结果」「按日期清理」连着别的账号、别的库的卡一起端（Relogys 第 12 轮复审
    那条 fail-open）。炸了抛 `ScopeFilterError`，调用方接住、 refuse 删。"""
    try:
        import game_accounts
        import panel_common
        import recording_accounts

        view = panel_common.account_view(conn)
        cur_db = panel_common.db_path(conn)
        kept, _count, _ids = recording_accounts.filter_cards_for_view(
            cards, view, db_name=cur_db.name, only_unowned=False,
            isolated=panel_recordings._is_isolated_db(conn), conn=conn,
            path_stamp=game_accounts.path_change_stamp(cur_db),
            cache_epoch=recording_accounts.video_cache_epoch(), db_file=cur_db)
        return kept
    except Exception as exc:  # noqa: BLE001
        log.warning("录像：账号归属过滤没跑起来（%s）", "删除那一档，先不删" if strict else "列表页，按全部显示",
                    exc_info=True)
        if strict:
            raise ScopeFilterError("账号归属过滤没跑起来") from exc
        return cards


class ScopeFilterError(Exception):
    """账号归属过滤没跑起来（`scope_cards(strict=True)` 那一档，`:2354` 删除复核用）。

    ⚠ 定义在 `scope_cards` 后面是因为它只在那一处抛、一处接——放前面也行，
    放这儿是为了跟函数挨着好读。"""


def cards(conn, query=None):
    """这一页的卡片（一局一张）+ 几个总数。

    返回 `(shown, meta)`：`shown` 是筛过的那几张（`_decorate` 那一份），
    `meta` 有 all_count / any_cards / total_size / limit_text / favorite_used / unreadable。
    """
    query = query or Query()
    cond = cond_of(query)
    items = panel_recordings.entries()
    raw_cards, unreadable = panel_recordings._cards(attach(conn, items))
    #: ⚠ 第 146 轮（PR #297 评审 #3）：账号归属范围——网页 `:887-891` 在 `_cards` 之后过一道
    #: `_account_scope_cards`（按当前账户视图剔掉别的账号、别的库的卡）；壳里原来没有这一道：
    #: 同目录里 A / B / 异库三组全列出来，「删除筛选结果」「按日期清理」一起端
    raw_cards = scope_cards(raw_cards, conn)
    # ⚠ 未归属那几条要在「只看收藏 / 只看未归属」过滤**之前**数：筛过去以后那批本来就全是
    #   未归属，再数一遍的话「有 N 局」变 0，`:74` 那颗「返回当前账号」就再也点不回来了
    unowned_n = len(unowned_cards(raw_cards))
    if query.favorites:
        raw_cards = [c for c in raw_cards if c["favorite"]]
    if query.unowned:
        raw_cards = unowned_cards(raw_cards)
    shown = [panel_recordings._decorate(c) for c in raw_cards if panel_recordings.card_matches(c, cond)]
    if query.order == "old":
        shown.reverse()
    return shown, {"all_count": len(raw_cards), "any_cards": bool(raw_cards),
                   "total_size": sum(r["size"] for r in items),
                   "favorite_used": sum(1 for c in raw_cards if c["favorite"]),
                   # ⚠ 第 118 轮：`:47` 那句 note 里「收藏」后面那个数是**大小**不是个数
                   #（`:748` 传的是 `favorite_used=size_text(favorite)`）。壳里只有上面那个个数
                   "favorite_bytes": sum(int(c.get("size") or 0) for c in raw_cards if c["favorite"]),
                   "unreadable": unreadable, "unowned_count": unowned_n}


class RecordingModel(QAbstractItemModel):
    """卡片行（一局一张）。列只有一列（`QListView` 的 IconMode 只看第一列）。

    和 `qt_model.MatchModel` 一样是 `_Themed` 那一路：行是 `panel_recordings` 那些字典，
    显示用的文字（`clock` / `size_text` / 名次徽章）在 `panel_recordings` 里已经算好了。
    """

    def __init__(self, parent=None):
        QAbstractItemModel.__init__(self, parent)
        self._rows: list[dict] = []
        self._theme = qt_theme.DEFAULT_THEME

    # ---------- 给外面用的 ----------
    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows or [])
        self.endResetModel()

    def rows(self):
        return self._rows

    def row_at(self, index):
        return self._rows[index] if 0 <= index < len(self._rows) else {}

    def set_theme(self, theme):
        self._theme = theme

    # ---------- Qt 那五件 ----------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 1

    def index(self, row, column, parent=QModelIndex()):
        if parent.isValid() or not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(row, column)

    def parent(self, index=QModelIndex()):
        return QModelIndex()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index.row())
        if not row:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return row.get("title") or "录像"
        if role == Qt.ItemDataRole.AccessibleTextRole:
            #: ⚠ 第 207 轮：`QAccessibleTable` 读的就是这个 role——卡片是委托画的、
            #: 没有控件，读屏要知道「这张卡是什么」全走这里（web `:198` 那个
            #: aria-label "{{ r.title }}，{{ r.subtitle }}，{{ r.group_size_text }}"）
            parts = [str(row.get("title") or "录像")]
            if row.get("subtitle"):
                parts.append(str(row["subtitle"]))
            size = row.get("group_size_text") or row.get("size_text")
            if size:
                parts.append(str(size))
            return "，".join(parts)
        if role == Qt.ItemDataRole.AccessibleDescriptionRole:
            return card_tip(row)
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(CARD_W, CARD_H)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        if role == _CARD_ROLE:
            return row
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        return None


#: 自定义 role：整个卡片那个字典（delegate 直接拿，不用一个字段一个字段过 data）
_CARD_ROLE = int(Qt.ItemDataRole.UserRole) + 100


class RangeDialog(QDialog):
    """「按日期清理…」（网页 #rec-range-dialog）：选一段日期，**先看看会删掉哪几局、占多大**，再决定删不删。

    「查看会删掉什么」跑一次 `range_plan` 把要删的那几局的 group 记下来（`self.ids`），
    「删除」只删这几个——预览和确认删的是同一批（网页那边是维护者 2026-12-08 试出来的规矩：
    确认时按日期又找一遍的话，预览之后刚录完的一局也会被删）。删除键一开始是灰的，看过才亮。
    「删除」只删这几个——预览和确认删的是同一批（网页那边是
    确认时按日期又找一遍的话，预览之后刚录完的一局也会被删）。

    ⚠ 第 471 轮复查（P2 aria-label 面）：`_range.html` 2 条 aria-label 壳侧对账——
    区间 seg（:10 → 壳侧日期选择控件顶着）· 自定义区间（:22 range-pick-pop → 本弹窗
    顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    """

    cleaned = Signal(str)  # 删完了，带上那一句话（页面拿去显示提示条 + 重扫）

    def __init__(self, cards, start=None, end=None, parent=None, conn=None):
        QDialog.__init__(self, parent)
        #: ⚠ 第 146 轮（PR #297 评审 #3）：库连接带着，真删时传给 `delete_range()` 做锁内归属复核
        self._conn = conn
        self.setObjectName("evoRecRangeDialog")
        self.setWindowTitle(REC_RANGE_TITLE)          # `:319` 那个 `<h2>`「按日期清理录像」
        self._cards = list(cards or [])
        self.ids = []
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(10)
        title = QLabel(REC_RANGE_TITLE)
        title.setObjectName("evoDialogTitle")
        #: ⚠ 第 252 轮：`recordings.html:353` `<h2 tabindex="-1">` 那个 autofocus
        #: ——网页 dialog 打开焦点落标题（Tab 第一跳到内容）。壳里 QDialog 默认
        #: focus 第一颗按钮——补 title 可聚焦 + dialog 打开 focus 落标题
        #: ⚠ 第 358 轮复查：`recordings.html:304/:322/:338/:353` 四个 h2 tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦 + dialog 打开 focus 落标题
        #: （tabindex 等价，252 已收，这条是复查）
        title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        root.addWidget(title)
        #: ⚠ 第 118 轮：原来这里写的是 hint **加一句**「收藏的整局和快速剪辑不会删。」——
        #: 模板 `:320` 只有前一句，后面那句是壳里编的（第 56 类）。而且 `_date_picked()`
        #: 换日期的时候要把它放回去（`:601` `desc.textContent = hint`），两句一起放回去
        #: 就对不上了 —— 所以这里就是 `REC_RANGE_HINT` 一个字
        desc = QLabel(REC_RANGE_HINT)
        desc.setObjectName("evoDialogDesc")
        desc.setWordWrap(True)
        #: ⚠ 第 317 轮：`recordings.html:349` rec-range-dialog `aria-describedby="rec-range-desc"`
        #: ——网页读屏念对话框时带那句说明。壳里 desc 是 QLabel，补 accessibleDescription
        #: （describedby 等价，225-228 已收，这条是复查）
        desc.setAccessibleDescription("说明")
        desc.setProperty("muted", True)
        self.desc = desc  # 测试要读它那句话
        root.addWidget(desc)
        #: `:324-333` 那两个 `.filter`：各自**前面**一个名字（`:326` 从 / `:330` 到）。
        #: 壳里原来两个框光秃秃并排、后面挂一个「到今天」，谁是谁靠猜
        row = QHBoxLayout()
        row.setSpacing(8)
        self.start = QDateEdit(start or QDate.currentDate().addYears(-1))
        self.end = QDateEdit(end or QDate.currentDate())
        for name, box, label, aria in (("start", self.start, "从", REC_DATE_FROM_ARIA),
                                       ("end", self.end, "到", REC_DATE_TO_ARIA)):
            row.addWidget(_range_word(self, label))
            box.setCalendarPopup(True)
            box.setDisplayFormat("yyyy-MM-dd")
            box.setObjectName("evoRecDate")
            box.setMinimumWidth(126)
            #: `:328` / `:332` 那两个 aria-label
            box.setAccessibleName(aria)
            box.dateChanged.connect(self._date_picked)
            row.addWidget(box)
            self._dates = getattr(self, "_dates", {})
            self._dates[name] = box
        row.addStretch(1)
        root.addLayout(row)
        self.plan = QLabel("")
        self.plan.setObjectName("evoRangePlan")
        self.plan.setWordWrap(True)
        self.plan.setProperty("muted", True)
        root.addWidget(self.plan)
        self.ids_label = QLabel("")
        self.ids_label.setObjectName("evoRangeIds")
        self.ids_label.setWordWrap(True)
        self.ids_label.setProperty("muted", True)
        root.addWidget(self.ids_label)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.back = QPushButton("取消")
        self.back.setObjectName("evoRecQuick")
        self.back.clicked.connect(self.reject)
        btns.addWidget(self.back)
        self.check = QPushButton("查看会删掉什么")
        self.check.setObjectName("evoRecQuick")
        self.check.setAccessibleName(REC_RANGE_CHECK_ARIA)     # `:334` aria-label="查看会删掉哪些录像"
        self.check.clicked.connect(self._preview)
        btns.addWidget(self.check)
        self.go = QPushButton("删除")
        self.go.setObjectName("evoRecDanger")
        self.go.setEnabled(False)
        self.go.setAccessibleName(REC_RANGE_GO_ARIA)           # `:335` aria-label="删除这一段时间的录像"
        self.go.clicked.connect(self._delete)
        btns.addWidget(self.go)
        root.addLayout(btns)

    def _span(self):
        start = self.start.date().toPython()
        end = self.end.date().toPython()
        return start, end

    def _date_picked(self, *_args):
        """改了日期：上一次预览的结果就不作数了（删的是预览那一版）。

        `:601-604` 那四行：清 id、删除键灰掉、说明放回 `:320` 那句 hint、
        「查看会删掉什么」那颗的字也放回去（算过一次以后它叫「重新算」）。"""
        self.ids = []
        self.go.setEnabled(False)
        self.go.setText("删除")
        self.desc.setText(REC_RANGE_HINT)
        self.check.setText("查看会删掉什么")
        self.plan.setText("")
        self.ids_label.setText("")

    def _preview(self):
        #: `:611-613`：按下去先禁用、说明换成「正在算…」。壳里是同步算的，所以那两句一闪
        #: 就过去，但**字**得是模板那两句（`:617` 算完换成结果那句）
        self.desc.setText(REC_RANGE_CALCING)
        self.check.setText(REC_RANGE_CALC)
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
        start, end = self._span()
        if start > end:
            #: `:624-626` 算不出来那一支（网页是 fetch 挂了；壳里能出现的只有日期反了）
            self.desc.setText(REC_RANGE_FAIL)
            self.plan.setText("日期不对：开始不能晚于结束。")
            self.ids = []
            self.go.setEnabled(False)
            self.go.setText("删除")
            self.check.setText("查看会删掉什么")
            self.ids_label.setText("")
            return
        plan = range_plan(self._cards, start, end)
        self.ids = plan["ids"]
        #: `:617-620`：说明写结果那句（网页 `data.text` 就是 `range_text`）、那颗换「重新算」、
        #: 有 id 才亮删除键
        self.desc.setText(range_text(plan))
        self.plan.setText(range_text(plan))
        self.check.setText(REC_RANGE_AGAIN)
        self.ids_label.setText("、".join(self.ids[:8]) + ("…" if len(self.ids) > 8 else "") if self.ids else "")
        self.go.setEnabled(bool(self.ids))
        self.go.setText("删除")

    def _delete(self):
        start, end = self._span()
        out = delete_range(self.ids, self._cards, start, end, conn=self._conn)
        self.cleaned.emit(range_message(out))

    def accept(self):
        super().accept()


#: 一次最多补几张缩略图（第 83 轮）：一张 480 宽的 jpg 零点几秒，12 张几秒；
#: 补完还剩下的下一屏滚到再补（`ensure_thumbs` 每次 reload 都会再问一遍）。
THUMB_BATCH = 12


class _ThumbAsk(QObject):
    """给没有 `.jpg` 的卡补缩略图（第 83 轮）。

    网页那边 `/recordings/thumb` 那条路由本来就会补：`.jpg` 不在就用 ffmpeg 现截一张存着
    再 send_file。壳里的 `RecordCardDelegate.thumb()` **只读不补**，于是没截成的那几张
    全是黑的（验收库那 12 个 2 KB 的壳 mp4 一张都没截过）。这里照那条路由做，
    但**不在 paint 里跑**：ffmpeg 一张零点几秒，20 张卡就是十几秒的白屏。

    线程里只出 `QImage`（`QPixmap` 只能在 GUI 线程碰），截好 emit 一张 `(id, QImage)`，
    主线程收到再转 `QPixmap` 塞回缓存、重画。⚠ `Signal(object)` 不是 `Signal(str)`：
    带元组走 `str` 会被 Shiboken 吞掉（第 74 轮那个坑）。
    """

    got = Signal(object)
    done = Signal()  # ⚠ 第 100 轮加的：一批跑完（一张都没截着也算）

    def __init__(self, ffmpeg, jobs, parent=None):
        QObject.__init__(self, parent)
        self._ffmpeg = ffmpeg
        self._jobs = jobs

    def run(self):
        """⚠ `finally` 里那句 `done` 是第 100 轮补的。

        `RecordCardDelegate._ask` 原来**只赋值、从来不清**（`:638` 设成 None、`:701` 拿它当闸门、
        `:718` 赋值，全文件没有第四处）—— 于是第一批跑完以后（哪怕一张都没截着）
        `ensure_thumbs()` 永远从 `if self._ask is not None: return None` 那一行出去，
        **这一页整场都不会再去补缩略图**，九张卡全黑到重启（验收库那 12 个 mp4 就是这么黑的）。
        """
        try:
            for key, video, at in self._jobs:
                try:
                    out = recorder.make_thumbnail(self._ffmpeg, video, at)
                except Exception:  # noqa: BLE001  ffmpeg 没了、盘拔了、录像正在写：这张跳过
                    continue
                if not out:
                    continue
                image = QImage()
                if image.load(str(out)):
                    self.got.emit((key, image))
        finally:
            self.done.emit()


class RecordCardDelegate(QStyledItemDelegate):
    """一张卡（网页 `.rec-card`：`flex-direction: column`）。

    ```
    ┌────────────────────────────┐
    │ [黑屏]            (⭐) (…)  │  ← tag 左上，收藏星和"…"右上（.rec-card-actions）
    │      16:9 的缩略图   4:02   │  ← .rec-thumb + 右下角时长
    ├────────────────────────────┤
    │ Crypto                      │  ← .rec-title
    │ 外卡 · World's Edge · 今天  │  ← .rec-subtitle
    │ #7 · 击杀 5 · 伤害 126      │  ← .rec-stats（没对上战绩就写几个事件）
    │ 高光 1 段          2.4 GB   │  ← .rec-clip-count + 大小
    └────────────────────────────┘
    ```

    网页那边是 4 层 div + 一堆 `<a>`；壳里整张卡自己画——20 张卡就是 200 多个 QWidget，滚动会顿。
    **点一张卡是打开播放**（网页整张 `<li>` 包着一个 `<a>` 去 /recordings/watch），
    收藏星和"…"那两个按钮的位置用 `star_rect()` / `more_rect()` 给，第 13 轮靠它收点击。
    """

    favorite = Signal(int)  # 点了卡片右上角那颗星（第几行）
    check = Signal(int)  # 点了左上角那个勾选框（第几行）：批量删除那一套
    thumb_ed = Signal(str)  # 补好一张缩略图（录像 id）：页面拿它重画那一张

    def __init__(self, model, parent=None):
        QStyledItemDelegate.__init__(self, parent)
        self._model = model
        self._theme = qt_theme.DEFAULT_THEME
        self._thumbs = {}  # 录像 id → QPixmap：同一张卡反复画不要每次都读磁盘
        self._ask = None  # 正在补缩略图的那一批（_ThumbAsk）：一批跑完才问下一批
        self._stars = {}  # 行号 → 星星那一块：paint 时记下来，editorEvent 拿它判断点在不在星上
        self._checks = {}  # 行号 → 勾选框那一块（同上）
        self._picked = set()  # 勾中的 group：存 group 不存行号，重扫一遍之后还是那几局
        self._bulk = False  # 批量模式：勾选框只在批量模式画（网页 .rec-check 是 hidden 的）
        #: ⚠ 第 203 轮：紧凑视图（网页 `.rec-compact` class 的壳里等价物）——
        #: paint / sizeHint / 三个热区都分这两档
        self.compact = False

    def bulk(self, on):
        """进出批量删除模式（网页 `setMode(on)`：勾选框显出来，"批量删除"按钮变"取消"）。"""
        if self._bulk == bool(on):
            return
        self._bulk = bool(on)
        if not on:
            self._picked.clear()
        self._model.layoutChanged.emit()

    def picked(self):
        return set(self._picked)

    def pick_all(self, groups):
        self._picked = {str(g) for g in groups}
        self._model.layoutChanged.emit()

    def toggle(self, group, only=None):
        """勾上 / 取消一局；only 给了就按它设（网页那个 `picked()` 之后统一刷）。返回勾上没有。"""
        group = str(group)
        want = bool(only) if only is not None else group not in self._picked
        if want:
            self._picked.add(group)
        else:
            self._picked.discard(group)
        self._model.layoutChanged.emit()
        return want

    def check_rect(self, box):
        """左上角那个勾选框（.rec-check）：20×20，缩略图左上角往里 10 像素。
        紧凑档（第 203 轮）挪到左边竖居中（`style_recordings.css:134`）。"""
        if self.compact:
            return QRectF(box.left() + 10, box.center().y() - 10, 20, 20)
        return QRectF(box.left() + 10, box.top() + 10, 20, 20)

    def set_theme(self, theme):
        self._theme = theme

    def thumb(self, card):
        """这一局的缩略图（网页 `/recordings/thumb` 那条路由读的就是 mp4 旁边那个 .jpg；
        没截成的壳里先不补——补要调 ffmpeg，第 14 轮再说）。"""
        key = str(card.get("id") or "")
        if key not in self._thumbs:
            shot = QPixmap()
            jpg = panel_recordings.folder() / f"{key}.jpg"
            if jpg.is_file():
                shot.load(str(jpg))
            self._thumbs[key] = shot
        return self._thumbs[key]

    def clear_thumbs(self):
        self._thumbs.clear()

    def ensure_thumbs(self, rows):
        """这一屏里 `.jpg` 还不在的卡交给后台去截（网页 `/recordings/thumb` 那条路由的做法）。
        找不到 ffmpeg 就什么都不做（源码跑、玩家没装：卡上和网页一样是黑底）。
        已经在跑的那一批不管 —— 一批 12 张，跑完 `reload()` 会再问一遍。"""
        if self._ask is not None or not rows:
            return None
        ffmpeg = recorder.find_ffmpeg(panel_recordings.DATA_DIR)
        if not ffmpeg:
            return None
        folder = panel_recordings.folder()
        jobs = []
        for row in rows:
            key = str(row.get("id") or "")
            video = row.get("path") or row.get("full_path")
            if not key or not video or (folder / f"{key}.jpg").is_file():
                continue
            jobs.append((key, str(video), self._thumb_at(row)))
            if len(jobs) >= THUMB_BATCH:
                break
        if not jobs:
            return None
        self._ask = _ThumbAsk(ffmpeg, jobs)
        self._ask.got.connect(self._thumb_got)
        self._ask.done.connect(self._thumb_done)
        threading.Thread(target=self._ask.run, name="evo-thumbs", daemon=True).start()
        return len(jobs)

    def _thumb_done(self):
        """那一批结束了（成功或全失败都算）：把闸门放开，下一屏 / 下一次 reload 再问一遍。"""
        self._ask = None
        return None

    @staticmethod
    def _thumb_at(row):
        """截哪一秒：和网页那条路由一样用 `recorder.thumbnail_time`（事件中间那一帧）。
        卡上就带着 `events` 和 `duration`，不用再读一遍 `.json`。"""
        try:
            return recorder.thumbnail_time([{"t": e["t"]} for e in (row.get("events") or [])],
                                           row.get("duration") or 0)
        except (KeyError, TypeError, ValueError):
            return 0.0

    def _thumb_got(self, payload):
        key, image = payload
        shot = QPixmap.fromImage(image)
        if not shot.isNull():
            self._thumbs[key] = shot
        self.thumb_ed.emit(key)

    def editorEvent(self, event, model, option, index):
        """星星那一下自己接：网页那边是卡片上一个 `<button>`，壳里星是委托画的、不是真控件。"""
        if (event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton):
            rect = self._stars.get(index.row())
            if rect is not None and rect.contains(event.pos()):
                self.favorite.emit(index.row())
                return True
            box = option.rect.toRectF().adjusted(CARD_GAP / 2, CARD_GAP / 2, -CARD_GAP / 2, -CARD_GAP / 2)
            check = self._checks.get(index.row())
            if self._bulk and check is not None and check.contains(event.pos()):
                self.check.emit(index.row())
                return True
            del box
        return super().editorEvent(event, model, option, index)

    def sizeHint(self, option, index):
        if self.compact:
            #: ListMode 行高按这个走（宽由 gridSize 那边给）
            return QSize(400, REC_COMPACT_H)
        return QSize(CARD_W, CARD_H)

    # ---------- 三个热区（第 13 轮收点击用） ----------
    def star_rect(self, box):
        """收藏星那一块（缩略图右上角、"…"左边）：22×22 的热区，里面画 STAR_PX 那么大。
        紧凑档（第 203 轮）：右侧竖居中 34×34（`.rec-favorite .fav-star` 那一档）。"""
        if self.compact:
            return QRectF(box.right() - 74, box.center().y() - 17, 34, 34)
        top = box.top() + 8
        return QRectF(box.right() - 32 - 26, top, 22, 22)

    def more_rect(self, box):
        """「…」那一块（最右上）。紧凑档右侧竖居中 34×34。"""
        if self.compact:
            return QRectF(box.right() - 34, box.center().y() - 17, 34, 34)
        top = box.top() + 8
        return QRectF(box.right() - 32, top, 26, 22)

    def paint(self, painter, option, index):
        row = index.data(_CARD_ROLE)
        if not row:
            QStyledItemDelegate.paint(self, painter, option, index)
            return
        palette = qt_theme.colors(self._theme)
        # 格子往内缩半个 gap：卡与卡之间就是 14（`.rec-grid` 的 gap）
        box = option.rect.toRectF().adjusted(CARD_GAP / 2, CARD_GAP / 2, -CARD_GAP / 2, -CARD_GAP / 2)
        selected = bool(option.state & QStyle.State_Selected)
        painter.save()
        if self.compact:
            self._paint_compact(painter, option, index, row, palette, box, selected)
            painter.restore()
            return
        # ---------- 卡片底 ----------
        painter.setPen(QPen(QColor(palette["p3"] if selected else palette["border"]), 1))
        painter.setBrush(QColor(palette["card"]))
        painter.drawRoundedRect(box, 8, 8)
        # ---------- 缩略图（全宽贴顶，`.rec-thumb` 的 aspect-ratio 16 / 9，高度跟着格宽走） ----------
        thumb = QRectF(box.left(), box.top(), box.width(), round(box.width() * 9 / 16))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette["inset"]))
        painter.drawRoundedRect(thumb, 8, 8)
        # 缩略图（.rec-thumb img 的 object-fit: cover：按比例放大到盖满那块，多的裁掉）
        shot = self.thumb(row)
        if not shot.isNull() and thumb.width() > 0 and shot.width() > 0:
            scale = max(thumb.width() / shot.width(), thumb.height() / shot.height())
            wide, tall = shot.width() * scale, shot.height() * scale
            painter.setClipRect(thumb)
            painter.drawPixmap(thumb.left() + (thumb.width() - wide) / 2,
                               thumb.top() + (thumb.height() - tall) / 2, wide, tall, shot)
            painter.setClipping(False)
        # 批量删除那个勾选框（.rec-check，只在批量模式画；网页那边是 hidden 的属性）
        if self._bulk:
            cr = self.check_rect(box)
            on = str(row.get("group")) in self._picked
            palette = qt_theme.colors(self._theme)
            painter.setClipRect(box)
            painter.setPen(QPen(QColor(palette["accent"] if on else palette["muted"]), 1))
            painter.setBrush(QColor(palette["accent"] if on else "rgba(13, 15, 19, 200)"))
            painter.drawRoundedRect(cr, 4, 4)
            if on:
                painter.setPen(QPen(QColor(palette["bg"]), 2))
                cx, cy = cr.left() + cr.width() / 2, cr.top() + cr.height() / 2
                painter.drawLine(int(cx - 4), int(cy), int(cx - 1), int(cy + 3))
                painter.drawLine(int(cx - 1), int(cy + 3), int(cx + 5), int(cy - 4))
            painter.setClipping(False)
            self._checks[index.row()] = cr
        # 收藏星和"…"（.rec-card-actions：缩略图右上角，实心星 = 收藏了）
        for rect, on, star in ((self.star_rect(box), bool(row.get("favorite")), True),
                               (self.more_rect(box), False, False)):
            if star:
                icon = qt_theme.star_pixmap(palette["warn_text"] if on else palette["muted"], filled=on)
                if not icon.isNull():
                    painter.drawPixmap(int(rect.x()), int(rect.y()),
                                       int(rect.width()), int(rect.height()), icon)
            else:
                painter.setPen(QPen(QColor(palette["muted"]), 2))
                for i in range(3):
                    painter.drawPoint(int(rect.x() + 8 + i * 5), int(rect.y() + rect.height() / 2))
            self._stars[index.row()] = rect
        # 时长那一块（右下角）
        clock = str(row.get("clock") or "")
        if clock:
            painter.setFont(qt_theme.number_font(12))
            width = painter.fontMetrics().horizontalAdvance(clock) + 14
            chip = QRectF(thumb.right() - width - 8, thumb.bottom() - 22, width, 16)
            painter.setBrush(QColor("#CC000000"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(chip, 3, 3)
            painter.setPen(QPen(QColor("#FFFFFF"), 1))
            painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), clock)
        # 左上角那颗标签（黑屏 / 未完成 / 只有高光，网页 .rec-tag）
        tag = next((name for flag, name in ((row.get("black"), "黑屏"), (row.get("unfinished"), "未完成"),
                                            (row.get("only_clips"), "只有高光")) if flag), "")
        if tag:
            painter.setFont(option.font)
            width = painter.fontMetrics().horizontalAdvance(tag) + 16
            chip = QRectF(thumb.left() + 8, thumb.top() + 8, width, TAG_H)
            painter.setBrush(QColor(palette["warn_pill_bg"]))
            painter.setPen(QPen(QColor(palette["warn_pill_border"]), 1))
            painter.drawRoundedRect(chip, TAG_H / 2, TAG_H / 2)
            painter.setPen(QPen(QColor(palette["warn_text"]), 1))
            painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), tag)
        # ---------- 下面 rec-body 那四行 ----------
        left, right = box.left() + 14, box.right() - 14
        top = thumb.bottom() + 12
        painter.setFont(self._bold(option))
        painter.setPen(QPen(QColor(palette["text"]), 1))
        # 标题前面那个 18 像素的小头像（`recordings.html:205` 的
        # `<span class="legend-label">{{ legend_icon(r.legend_icon) }}{{ r.title }}</span>`，
        # `.legend-label { gap: 6px }`）。第 93 轮接上：网页有、壳里光着名字。
        # 查不到的（对不上战绩、以后出的新传奇）空位照留，一列的标题才左对得齐
        title = str(row.get("title") or "录像")
        # ⚠ **空位照留**：网页 `legend_icon(None)` 展开的是 `<span class="legend-icon blank">`，
        # 照样占 18 像素（`style_base.css:553`）。对不上战绩那些卡标题写「录像」，
        # 不留这一格的话同一行几张卡的标题就左对不齐了
        text_left = left + LEGEND_ICON_PX + 6
        shot = qt_theme.legend_pixmap(title, palette["text"], LEGEND_ICON_PX)
        if shot is not None and not shot.isNull():
            painter.drawPixmap(int(left), int(top + (22 - LEGEND_ICON_PX) / 2),
                               LEGEND_ICON_PX, LEGEND_ICON_PX, shot)
        painter.drawText(QRectF(text_left, top, right - text_left, 22), _LEFT, title)
        # `:205` 那个 `.sr-only` 尾巴（「，画面是黑的」）：网页靠 sr-only 给读屏，壳里的委托
        # 没有 sr-only，就写进工具提示 —— 第 118 轮挪到下面跟整张卡的提示一起写（`card_tip()`）
        painter.setFont(option.font)
        top += 22
        subtitle = str(row.get("subtitle") or "")
        if subtitle:
            painter.setPen(QPen(QColor(palette["muted"]), 1))
            painter.drawText(QRectF(left, top, right - left, 18), _LEFT, subtitle)
            top += 18
        #: ⚠ 第 118 轮：以前是 `f"#{match.get('placement')} · 击杀 {…} · 伤害 {…}"` ——
        #: 没对上名次的局写成 **`#None`**（`:210` 那一支是 `{{ '#' ~ placement if placement else '—' }}`）、
        #: 击杀/伤害读不出来写成 `None`（`:211`-`:212` 那一支是 `—`）、伤害没有 `:212`
        #: 那个 `'{:,}'.format` 千分位、`N 个事件` 只在「没对上战绩」时才出
        #: （`:216-217` 那个 if/else 跟战绩无关，是「有高光就写高光几段、没有就写几个事件」）
        stats = stats_text(row)
        clips = row.get("clips") or []
        painter.setPen(QPen(QColor(palette["info_text"] if clips else palette["muted"]), 1))
        painter.drawText(QRectF(left, top, right - left, 18), _LEFT, stats)
        #: `:192` 勾选框那个 aria-label + `:205` 那个 `.sr-only` 尾巴 + `:210` 徽章那个
        #: aria-label。委托是 painter 画的、没有 per-item 的无障碍名，读屏那条路走不通，
        #: 至少鼠标停上去能听到这一局叫什么、多久、多大、第几名、是不是黑屏
        widget = option.widget
        if widget is not None:
            widget.setToolTip(card_tip(row))
        # 底部一行：大小靠右（网页 .rec-size 在 rec-body 最后一行）
        size_text = str(row.get("group_size_text") or row.get("size_text") or "")
        if size_text:
            painter.setPen(QPen(QColor(palette["muted"]), 1))
            painter.drawText(QRectF(left, box.bottom() - 30, right - left, 18), _RIGHT, size_text)
        painter.restore()

    def _paint_compact(self, painter, option, index, row, palette, box, selected):
        """紧凑档（第 203 轮）：高密度单行——`style_recordings.css:109-135` 那套。

        横排：缩略图 96×54 竖居中 → 标题列（标题 14 bold + 副题 12 muted，各带省略号）
        → 战绩列（stats + 时钟，一行）→ 右侧星和"…"（34×34 竖居中）。
        圆角 0（`:111` `border-radius: 0`）。"""
        # ---------- 行底 ----------
        painter.setPen(QPen(QColor(palette["p3"] if selected else palette["border"]), 1))
        painter.setBrush(QColor(palette["card"]))
        painter.drawRect(box)
        cy = box.center().y()
        # ---------- 缩略图（96×54 竖居中，cover 裁切跟卡片档同款） ----------
        pad_left = 8 + (38 if self._bulk else 0)   # `:134` selecting 那一档 padding-left 38
        thumb = QRectF(box.left() + pad_left, cy - REC_COMPACT_THUMB_H / 2,
                       REC_COMPACT_THUMB_W, REC_COMPACT_THUMB_H)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette["inset"]))
        painter.drawRect(thumb)
        shot = self.thumb(row)
        if not shot.isNull() and shot.width() > 0:
            scale = max(thumb.width() / shot.width(), thumb.height() / shot.height())
            wide, tall = shot.width() * scale, shot.height() * scale
            painter.setClipRect(thumb)
            painter.drawPixmap(thumb.left() + (thumb.width() - wide) / 2,
                               thumb.top() + (thumb.height() - tall) / 2, wide, tall, shot)
            painter.setClipping(False)
        # ---------- 标签（`:114` right 4 bottom 4 那颗小的） ----------
        tag = next((name for flag, name in ((row.get("black"), "黑屏"), (row.get("unfinished"), "未完成"),
                                            (row.get("only_clips"), "只有高光")) if flag), "")
        if tag:
            painter.setFont(qt_theme.number_font(10))
            width = painter.fontMetrics().horizontalAdvance(tag) + 10
            chip = QRectF(thumb.right() - width - 4, thumb.bottom() - 18, width, 14)
            painter.setBrush(QColor(palette["warn_pill_bg"]))
            painter.setPen(QPen(QColor(palette["warn_pill_border"]), 1))
            painter.drawRect(chip)
            painter.setPen(QPen(QColor(palette["warn_text"]), 1))
            painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), tag)
        # ---------- 批量勾选框（竖居中，`:134`） ----------
        if self._bulk:
            cr = self.check_rect(box)
            on = str(row.get("group")) in self._picked
            painter.setPen(QPen(QColor(palette["accent"] if on else palette["muted"]), 1))
            painter.setBrush(QColor(palette["accent"] if on else "rgba(13, 15, 19, 200)"))
            painter.drawRoundedRect(cr, 4, 4)
            if on:
                painter.setPen(QPen(QColor(palette["bg"]), 2))
                painter.drawLine(int(cr.center().x() - 4), int(cr.center().y()),
                                 int(cr.center().x() - 1), int(cr.center().y() + 3))
                painter.drawLine(int(cr.center().x() - 1), int(cr.center().y() + 3),
                                 int(cr.center().x() + 5), int(cr.center().y() - 4))
            self._checks[index.row()] = cr
        # ---------- 右侧星和"…"（34×34 竖居中） ----------
        for rect, on, star in ((self.star_rect(box), bool(row.get("favorite")), True),
                               (self.more_rect(box), False, False)):
            if star:
                icon = qt_theme.star_pixmap(palette["warn_text"] if on else palette["muted"], filled=on)
                if not icon.isNull():
                    painter.drawPixmap(int(rect.x()), int(rect.y()),
                                       int(rect.width()), int(rect.height()), icon)
            else:
                painter.setPen(QPen(QColor(palette["muted"]), 2))
                for i in range(3):
                    painter.drawPoint(int(rect.x() + 10 + i * 5), int(rect.center().y()))
            self._stars[index.row()] = rect
        # ---------- 中间两列 ----------
        body_left = thumb.right() + 12                      # `:111` gap 12
        actions_w = 74 + 12                                  # 星 + "…" + gap
        body_right = box.right() - actions_w
        #: `:120-122` 两列 grid：标题列 minmax(160px, 1.15fr)、战绩列 minmax(240px, 1.5fr)
        body_w = max(0, body_right - body_left)
        title_w = int(body_w * 1.15 / 2.65)
        stats_x = body_left + title_w + 16
        title = str(row.get("title") or "录像")
        top = cy - 20
        # 标题：legend 图标 + 14 bold + 省略号
        painter.setFont(self._bold(option))
        painter.setPen(QPen(QColor(palette["text"]), 1))
        legend_x = body_left
        text_left = body_left + LEGEND_ICON_PX + 6
        legend = qt_theme.legend_pixmap(title, palette["text"], LEGEND_ICON_PX)
        if legend is not None and not legend.isNull():
            painter.drawPixmap(int(legend_x), int(top + (20 - LEGEND_ICON_PX) / 2),
                               LEGEND_ICON_PX, LEGEND_ICON_PX, legend)
        fm = painter.fontMetrics()
        painter.drawText(QRectF(text_left, top, max(40, title_w - LEGEND_ICON_PX - 6), 20), _LEFT,
                         fm.elidedText(title, Qt.TextElideMode.ElideRight,
                                       max(40, title_w - LEGEND_ICON_PX - 6)))
        # 副题：subtitle · size（12 muted 省略号）
        sub = " · ".join(part for part in (str(row.get("subtitle") or ""),
                                           str(row.get("group_size_text") or row.get("size_text") or ""))
                         if part)
        if sub:
            painter.setFont(option.font)
            painter.setPen(QPen(QColor(palette["muted"]), 1))
            painter.drawText(QRectF(body_left, top + 22, max(40, title_w), 18), _LEFT,
                             painter.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight,
                                                              max(40, title_w)))
        # 战绩列：stats + 时钟（`:123` grid-column 2 竖居中一行；`:249` compact-clock 就露这颗）
        clock = str(row.get("clock") or "")
        stats = stats_text(row) + (f" · {clock}" if clock else "")
        clips = row.get("clips") or []
        painter.setFont(option.font)
        painter.setPen(QPen(QColor(palette["info_text"] if clips else palette["muted"]), 1))
        stats_w = max(40, body_right - stats_x)
        painter.drawText(QRectF(stats_x, cy - 9, stats_w, 18), _LEFT,
                         painter.fontMetrics().elidedText(stats, Qt.TextElideMode.ElideRight, stats_w))
        # 鼠标提示（跟卡片档同一句）
        widget = option.widget
        if widget is not None:
            widget.setToolTip(card_tip(row))

    def _bold(self, option):
        bold = QFont(option.font)  # QFont(font, px, weight) 那个重载没有：copy 一份再设
        bold.setPixelSize(14)
        bold.setWeight(QFont.Weight.DemiBold)
        return bold


_LEFT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_RIGHT = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

def _range_word(parent, text):
    """区间筛选里那两个字（「第」「名」）和中间那个「–」（网页 `.rec-bounds-word`，`aria-hidden`）。

    ⚠ 第 380 轮复查：`recordings.html:29/:32/:35` rec-bounds-word aria-hidden="true"——
    网页那些「第」「–」「名」是区间筛选的装饰字（读屏只念两个 spin 的值）。
    壳里那三个 QLabel 没有 accessibleName、读屏照样念字——网页那边是刻意藏掉
    （避免读屏念三遍）；壳里多念两个装饰字不算错，aria-hidden 等价（这条是复查）。
    :200 rec-thumb 遮罩 / :230 rec-play 播放图标同路（recordings 卡片装饰件，壳里手绘）。
    """
    word = QLabel(text)
    word.setObjectName("evoRecRangeWord")
    word.setProperty("muted", True)
    word.setParent(parent)
    return word


class RecordingsPage(_Themed, QWidget):
    """录像页（`recordings.html` 的列表那一半，第 10 个模板）。

    从上到下四块：
    1. **卡片头**（`.rec-head`）：「录像 N」+ 刷新 + 右边「共 N 局 · 收藏 N 局 · 上限 30 GB · 已用 X GB」+ 全部 / 只看收藏
    2. **筛选栏**（`.rec-filters`，网页是一行 flex-wrap）：类型 seg + 传奇 / 模式 / 地图三个下拉
    3. **快捷那一行**（`.rec-filters-bar`）：最近 7 天 / 30 天
    4. **卡片网格**（`.rec-grid`）+ 空态

    网格是 `QListView` 的 IconMode + `setWrapping(True)` + `setResizeMode(Adjust)`：
    网页是 `grid-template-columns: repeat(auto-fill, minmax(264px, 1fr))`，Qt 这边就是这一套。
    卡片自己画（`RecordCardDelegate`），一张卡 4 层 div 换成委托里的 30 行 painter。

    **取数是扫磁盘**（`entries()` 走录像目录），不像战绩页查库，所以每次 reload 都真的重扫一遍。
    **取数是扫磁盘**（`entries()` 走录像目录），不像战绩页查库，每次进页面都重新扫。

    ⚠ 第 444 轮复查（P2 aria-label 面）：`recordings.html` 22 条 aria-label 壳侧对账——
    REC_SEG_ARIA（:49 录像筛选）· REC_RANGE_BTN（:60 按日期清理）· REC_UNOWNED_ARIA（:86
    认领到哪个游戏账号）· REC_KIND_ARIA（:105 录像类型）· REC_DATE_FROM/TO_ARIA（:146/:150
    开始/结束日期）· REC_FILTER_ARIA（:156 筛选）· REC_CLEAR_ARIA（:162 清除筛选）·
    REC_MENU_ARIA（:285 这一局的录像操作）· REC_DELETE_ARIA（:288/:342 删除）·
    REC_RANGE_CHECK/GO_ARIA（:368/:369 查看/删除）· spin aria[0]/aria[1]（:31/:34 不限
    数字输入）· 行 badge 第 N 名（:243）· 收藏 aria-pressed（:260）· rec-more delegate
    （:265 录像操作）——壳侧 accessibleName 全顶着，读屏念名字（aria-label 等价）。
    （:265 录像操作）——壳侧 accessibleName 全顶着，读屏念名字（aria-label 等价）。

    ⚠ 第 495 轮复查（P3 haspopup 面）：`recordings.html` 3 条 aria-haspopup——
    rec-filter-delete（:165 删除筛选结果 → :2067 purge_btn「删除筛选结果…」顶着，点开确认框）
    · rec-more（:264 → :2594 menu.setAccessibleDescription「已展开」，338 轮已收）·
    rec-bulk-delete（:280 → 壳侧批量删除 btn 顶着，点开确认框）——壳侧文字/描述全顶着，
    读屏念弹出态（haspopup 等价）。
    读屏念弹出态（haspopup 等价）。

    ⚠ 第 496 轮复查（P3 menuitem 面）：`recordings.html:286/:287` 2 条 role="menuitem"——
    打开文件所在位置 + 删除这个录像（:285 rec-menu role=menu → :2608/:2609 QMenu.addAction
    顶着，QMenu 原生菜单读屏自带 role=menuitem）——壳侧 QMenu 顶着，纯记录收口。
    """

    opened = Signal(str)  # 双击 / 回车：这一局的 id（第 13 轮接播放页）

    def __init__(self, conn, defer=True, parent=None):
        QWidget.__init__(self, parent)
        self._conn = conn
        self._defer = defer
        self._loaded = False
        self._theme = qt_theme.DEFAULT_THEME
        self._query = Query()
        self._cards, self._meta = [], _empty_meta()
        #: 第 139 轮：`:462-464` Escape 退多选那一根——键盘焦点得能落在页子上
        #: （卡片是委托画的、不吃焦点，点空白处焦点就回到页面）
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        root = QVBoxLayout(self)
        root.setContentsMargins(CONTENT_PAD[0], CONTENT_PAD[1], CONTENT_PAD[2], CONTENT_PAD[1])
        root.setSpacing(REC_GAP)

        # ---------- 卡片头 ----------
        head = QFrame()
        head.setObjectName("evoRecHead")
        head_box = QHBoxLayout(head)
        head_box.setContentsMargins(18, 8, 14, 8)
        head_box.setSpacing(12)
        self.title = QLabel("录像")
        self.title.setObjectName("evoRecTitle")
        self.title.setProperty("muted", True)
        #: ⚠ 第 326 轮：`recordings.html:39` h-rec `aria-labelledby`
        #: ——网页读屏念 rec-list section 时带那个标题「录像」。壳里 title 是 QLabel
        #: （evoRecTitle），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("录像标题")
        head_box.addWidget(self.title)
        self.refresh = QPushButton("")
        self.refresh.setObjectName("evoRefresh")
        self.refresh.setToolTip("刷新")
        #: ⚠ 第 121 轮抓图逐行对模板：`_page_refresh.html:4` 那个宏是
        #: `aria-label="{{ label }}" title="刷新"` —— **两个属性**。壳里四颗刷新
        #: （`qt_recordings` / `qt_filters` / `qt_stats` / `qt_everyone`）全都只挂了
        #: `setToolTip`，`aria-label` 一个都没挂；`--min 6` 那一档量不着是因为
        #: 「刷新录像」只有 4 个字（`--min 4` 才看得见，`recordings.html:44` 报的就是它）
        self.refresh.setAccessibleName("刷新录像")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.refresh.setProperty("_evo_hand_cursor", True)
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.setIconSize(qt_theme.spin_size())
        self.refresh.setFixedSize(34, 34)
        self._frames = qt_theme.refresh_frames(qt_theme.colors(self._theme)["muted"])
        self._spin_frame = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.timeout.connect(self._spin_tick)
        self.refresh.setIcon(self._frames[0])
        self.refresh.clicked.connect(self.reload)
        head_box.addWidget(self.refresh)
        head_box.addStretch(1)
        #: ⚠ 第 122 轮 ⑥ 删了一格：`evoRecSummary`（`summary_text()` 那一句
        #: 「共 X · 收藏 X · 上限 X GB，超过从最旧的删起，收藏的不删」）。
        #: 模板 `.rec-head-side`（`recordings.html:46-54`）里**没有这一句** ——
        #: `:47` 那个 `<p class="note">` 在 `.card-head` 下面，位置是 `:65` 那条横幅
        #: （壳里 `evoRecLimitNote` 那一格，对得上）。壳里把它塞进列表头 = 第 56 类
        #: （壳里编的说明句），同一句在壳里出现了两次。
        #:
        #: 下面那段是当年为这一格写的收缩注释，留着当第 64 轮那个坑的档案：
        #: **必须能收缩**。QLabel 的 `minimumSizeHint()` 是整行文字
        # 的宽度 —— 这一句写满「共 9 局 · 收藏 3 局 · 上限 50 GB · 已用 1.2 GB」是 468 px。
        # 头那一排九项（标题 + 刷新 + 这一句 + 四颗按钮 + 那个 FilterSeg）加起来最小要
        # 1420 px，窗口只有 1032 可用 → `QStackedWidget` 拿最宽那页的 minimum 当自己的，
        # **窗口从 1280 被顶到 1522，而且切回哪一页都不缩回来**。探针 4550 量的：
        # 切一次录像页就 1522，之后七页全是 1522。
        # `Ignored` 让它不参与最小宽度计算、可以压到任意小（右边超出就裁掉，
        # 「共 N 局」那几个字在左边，先看不见的是后面的 GB）。
        # `self.summary.setMinimumWidth(0)` + `SizePolicy.Ignored` + `head_box.addWidget(...)`
        # 三行跟着那一格一起删了（`Ignored` 让它不参与最小宽度计算、可以压到任意小）。
        # 少一格头那一排只松不紧，1522 那个坑不会回来
        # ⚠ 第 113 轮照 `recordings.html:39-62` 那个 card-head 对了一遍：右边那一组
        # （`rec-head-side`）只有四样 —— 全部/只看收藏、
        # 「批量删除」（`#rec-select-btn`）、按日期清理…（`#rec-range-btn`）、
        # **「打开文件夹」**（`:56-60` 那个 form）。壳里原来把「导出 JSON」和
        # 「删除筛选结果…」也塞在这一行 —— 网页那边两颗都在**筛选区下面那一行**
        # （`recordings.html:152-162` 那个 `.rec-filters-bar`，对着筛出来的这些）
        self.only = FilterSeg([("", "全部"), ("1", "只看收藏")])
        #: `:49` 那个 `<div class="seg" role="group" aria-label="录像筛选">`（筛选栏类型那个是
        #: `:99` 的「录像类型」，两个不一样）
        self.only.setAccessibleName(REC_SEG_ARIA)
        #: ⚠ 第 355 轮复查：`recordings.html:50-51` 全部/只看收藏 `aria-current="page"`
        #: ——网页读屏念「当前页」。壳里 only 是 FilterSeg（_paint 统一刷 desc「当前」/空），
        #: 这条是复查（237 已收 _range.html aria-current）
        self.only.picked.connect(self._only_picked)
        head_box.addWidget(self.only)
        self.bulk_btn = QPushButton("批量删除")
        self.bulk_btn.setObjectName("evoRecQuick")
        self.bulk_btn.setCheckable(True)
        self.bulk_btn.clicked.connect(lambda _on: self.set_bulk(self.bulk_btn.isChecked()))
        #: ⚠ 第 289 轮：`recordings.html:59` rec-select-btn `aria-controls="#rec-bulk-bar"`
        #: ——网页读屏念「控制 批量操作栏」。壳里 bulk_btn 是 checkable QPushButton，
        #: 补 accessibleDescription
        self.bulk_btn.setAccessibleDescription("控制 批量操作栏")
        head_box.addWidget(self.bulk_btn)
        self.range_btn = QPushButton("按日期清理…")
        self.range_btn.setObjectName("evoRecQuick")
        self.range_btn.setToolTip(REC_RANGE_BTN)          # `:55` aria-label="按日期清理这一段录像"
        self.range_btn.setAccessibleName(REC_RANGE_BTN)
        self.range_btn.clicked.connect(self._ask_range)
        head_box.addWidget(self.range_btn)
        self.folder_btn = QPushButton("打开文件夹")
        self.folder_btn.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.folder_btn.setProperty("_evo_hand_cursor", True)
        self.folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_btn.clicked.connect(self._open_folder)
        head_box.addWidget(self.folder_btn)
        root.addWidget(head)

        # ---------- 两条横幅（`:63-92`：硬盘快满 / 有未归属录像） ----------
        # ⚠ 第 65 轮补：网页这两条是服务端渲的（`protected_at_limit` / `unowned_count`），
        # 壳里以前整块没有。占的空间够大就提醒、有未归属就出认领条。
        limit_note = QFrame()
        limit_note.setObjectName("evoRecLimitNote")
        limit_box = QHBoxLayout(limit_note)
        limit_box.setContentsMargins(14, 8, 14, 8)
        limit_box.setSpacing(10)
        self.limit_text = QLabel("")
        self.limit_text.setObjectName("evoRecLimitText")
        self.limit_text.setWordWrap(True)
        self.limit_text.setProperty("muted", True)
        limit_box.addWidget(self.limit_text, 1)
        limit_note.setVisible(False)
        root.addWidget(limit_note)
        self.limit_note = limit_note

        unowned_bar = QFrame()
        unowned_bar.setObjectName("evoRecUnowned")
        unowned_box = QHBoxLayout(unowned_bar)
        unowned_box.setContentsMargins(14, 8, 14, 8)
        unowned_box.setSpacing(10)
        self.unowned_text = QLabel("")
        self.unowned_text.setObjectName("evoRecUnownedText")
        self.unowned_text.setProperty("muted", True)
        unowned_box.addWidget(self.unowned_text, 0)
        unowned_box.addStretch(1)
        self.unowned_account = QComboBox()
        self.unowned_account.setObjectName("evoRecUnownedAccount")
        self.unowned_account.setAccessibleName(REC_UNOWNED_ARIA)      # `:80` aria-label
        self.unowned_account.setMaximumWidth(180)
        unowned_box.addWidget(self.unowned_account)
        self.unowned_toggle = QPushButton(REC_UNOWNED_SHOW)           # `:72` / `:74`
        self.unowned_toggle.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.unowned_toggle.setProperty("_evo_hand_cursor", True)
        self.unowned_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unowned_toggle.clicked.connect(self._unowned_toggled)
        unowned_box.addWidget(self.unowned_toggle)
        self.unowned_claim = QPushButton(REC_CLAIM_ALL)               # `:85`
        self.unowned_claim.setObjectName("evoRecPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.unowned_claim.setProperty("_evo_hand_cursor", True)
        self.unowned_claim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unowned_claim.clicked.connect(self._claim_all)
        unowned_box.addWidget(self.unowned_claim)
        unowned_bar.setVisible(False)
        root.addWidget(unowned_bar)
        self.unowned_bar = unowned_bar

        # ---------- 筛选栏（`recordings.html:91-146` 那个 `<form class="rec-filters">`）----------
        #: ⚠ 第 119 轮：`.rec-filters` 的 CSS 是 `style_recordings.css:87`
        #: `display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px 16px` —— **会折行**。
        #: 壳里原来把它当成一行，于是名次/击杀/伤害那六个框只能挤到「最近 N 天」那一行去
        #: （那是 `:148` 的 `.rec-filters-bar`）。这一轮按模板分：
        #: 第 0 行 = 类型 seg + 三个下拉（`:97-136`），第 1 行 = 三组区间 + 从/到（`:99-145`），
        #: 折行位置就是网页折行位置。两行各自一根弹簧（网页是 `align-items: flex-end`）
        filters_box = QVBoxLayout()
        filters_box.setContentsMargins(0, 0, 0, 0)
        filters_box.setSpacing(12)          # `gap: 12px 16px` 的行间距
        filters = QHBoxLayout()             # 第 0 行
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setSpacing(16)              # `gap: 12px 16px` 的列间距
        # 「类型」那个 label（`recordings.html:97-99`：类型 → seg → 传奇 → 模式 → 地图 →
        # 名次/击杀/伤害 →「筛选」）。壳里四组条件只有后三组带名字，第一组光一个 seg
        kind_label = QLabel("类型")
        kind_label.setProperty("muted", True)
        kind_label.setObjectName("evoRecRangeLabel")
        #: ⚠ 第 120 轮抓图核出来的：这个 label 在 `QHBoxLayout` 里跟着一起长 ——
        #: 实测 24 → **178** 宽（和三个 `FilterPick` 分同一份余量），文字左对齐，
        #: 于是「类型」和 seg 之间空出 140 像素（lead 那张图上 seg 左边那一大段空就是它）。
        #: `Maximum` = 上限是 sizeHint，窄了还能缩
        kind_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        filters.addWidget(kind_label)
        self.kinds = FilterSeg([(key, name) for key, name in panel_recordings.FILTER_KINDS])
        #: ⚠ 第 356 轮复查：`recordings.html:107` kinds `aria-current="true"`
        #: ——网页读屏念「当前」。壳里 kinds 是 FilterSeg（_paint 统一刷 desc「当前」/空），
        #: 这条是复查（237 已收 _range.html aria-current）
        self.kinds.picked.connect(self._kind_picked)
        #: ⚠ 第 120 轮抓图核出来的：`FilterSeg` 横向上是 Expanding，第 0 行那根弹簧一让
        #: 它就把它全吃了 —— 实测 332 → **786**（三根下拉被顶到最右、seg 里四颗档只占
        #: 左边 396，中间一大段空，lead 那张图上「seg 和传奇之间那一大段空」就是它）。
        #: ⚠ 量过：`FilterSeg.sizeHint()` 是 **332×20**（对），横向 policy 默认
        #: `Preferred`，它里面是 `QVBoxLayout` 套一个无限宽的容器 —— 弹簧一让就长。
        #: 试了 `Minimum`（sizeHint 当最小值）它照样长到 786，因为 `Minimum` 只管下界。
        #: **`Maximum`** 才是「上限 = sizeHint、窄了还能缩」
        self.kinds.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        #: `:99` 那个 `<div class="seg" role="group" aria-label="录像类型">`
        self.kinds.setAccessibleName(REC_KIND_ARIA)
        filters.addWidget(self.kinds)
        # ⚠ 第 113 轮：三格占位照模板 `recordings.html:109 / :121 / :131`
        # 那三个 `<option value="">`：全部传奇 / 全部模式 / 全部地图（壳里原来都写「全部」）
        self.legend = FilterPick("传奇", "全部传奇")
        self.mode = FilterPick("模式", "全部模式")
        self.map_name = FilterPick("地图", "全部地图")
        self._picks = {"legend": self.legend, "mode": self.mode, "map": self.map_name}
        for name, widget in self._picks.items():
            widget.picked.connect(lambda value, key=name: self._pick_picked(key, value))
            filters.addWidget(widget)
        #: 「清除日期」那颗**模板里没有**，摆在下面那一行（日期那一组）。
        filters_box.addLayout(filters)
        #: 第 1 行（网页那边 flex-wrap 折下来的那一行）
        #: 第 1 行（模板 `:137-148` 那一串）：从 / 到 / 名次 / 击杀 / 伤害 / 清除日期 / 筛选。
        #: ⚠ 第 120 轮抓图核出来的两个毛病：① 从/到 原来写在 `filters` 上（那一行已经
        #: `addStretch(1)` 封箱了，`addWidget` 只是追加到尾部 → 它们又跑回第 0 行），
        #: ② 三组区间框在 `quick` 那一块里才建、后 `addWidget` 到 wide → 排到了清除日期后面。
        #: 现在整块搬上来，顺序就是模板 `:137-148` 那个顺序。列距 12（行距也是 12）——
        #: `gap: 12px 16px` 那个 16 是列距，可 964 宽那一档实测要 12 才不溢
        wide = QHBoxLayout()
        wide.setContentsMargins(0, 0, 0, 0)
        wide.setSpacing(12)
        # ---------- `:138-145` 从 / 到 两个日期框（`{% if range_enabled %}`）----------
        #: 壳里原来只有「最近 7 天 / 30 天」两个快捷档：`Query.low` / `Query.high` 这两个键
        #: `cond_of()` 一直在读（`:254`），却没有任何控件写它们 —— 从/到整条路是断的。
        #: ⚠ `QDateEdit` + 日历弹窗，不是 `QLineEdit`：网页那两个是 `<input type="date">`，
        #: 选出来的值就是 `YYYY-MM-DD`（`parse_day()` 认的正是这个格式）
        date_from_label = QLabel("从")
        date_from_label.setProperty("muted", True)
        date_from_label.setObjectName("evoRecRangeLabel")
        wide.addWidget(date_from_label)
        self.date_from = QDateEdit()
        self.date_from.setObjectName("evoRecRangeSpin")
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("yyyy-MM-dd")
        self.date_from.setDate(QDate.currentDate().addDays(-30))
        self.date_from.setAccessibleName(REC_DATE_FROM_ARIA)      # `:140`
        #: ⚠ 第 120 轮抓图三次：112 → 100 → 118 → **132**。100 那一档只剩 `2026-11`、
        #: 118 那一档 `2026-11-2` 末一位被日历箭头吃掉；网页那边是 `style_recordings.css:92`
        #: `.rec-filters .filter input[type="date"] { min-width: 148px }`
        self.date_from.setFixedWidth(132)
        self.date_from.dateChanged.connect(self._date_picked)
        wide.addWidget(self.date_from)
        #: ⚠ 第 120 轮抓图核出来的：`:141` 那个 `<span class="label">` 里就一个**「到」**字
        #: （第 118 轮我写成「到今天」，模板全文 `grep 到今天` 是 0 命中 —— 壳里编的，
        #: 第 56 类。宽 50 的标签挤掉三组区间框 30 像素，964 宽那一档就是这么溢出的）
        date_to_label = QLabel("到")
        date_to_label.setProperty("muted", True)
        date_to_label.setObjectName("evoRecRangeLabel")
        wide.addWidget(date_to_label)
        self.date_to = QDateEdit()
        self.date_to.setObjectName("evoRecRangeSpin")
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("yyyy-MM-dd")
        self.date_to.setDate(QDate.currentDate())
        self.date_to.setAccessibleName(REC_DATE_TO_ARIA)          # `:144`
        self.date_to.setFixedWidth(132)
        self.date_to.dateChanged.connect(self._date_picked)
        wide.addWidget(self.date_to)
        #: ⚠ 「清除日期」那颗**模板里没有**（`:93-148` 那个 form 逐行核过：从/到 两个
        #: `<input type="date">` 后面直接就是三组 bounds，没有第三颗按钮 —— 第 118 轮我
        #: 从旧行号抄了个 `#rec-date-clear`，抓图那一趟才看出来是我编的）。壳里加它是为了
        #: 「日期框改乱了能一键回去」，所以它不占模板的位置：**摆第 0 行**（第 1 行 964 宽
        #: 实测差 80 像素，那颗按钮就是差的那 80）
        self.date_clear = QPushButton("清除日期")
        self.date_clear.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.date_clear.setProperty("_evo_hand_cursor", True)
        self.date_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.date_clear.clicked.connect(self._date_clear)
        wide.addWidget(self.date_clear)
        wide.addStretch(1)
        filters_box.addLayout(wide)
        #: ---------- 第 2 行：三组区间 + 筛选（模板 `:147-150`）----------
        ranges = QHBoxLayout()
        ranges.setContentsMargins(0, 0, 0, 0)
        ranges.setSpacing(12)
        # 三组区间（网页 .rec-filters 里那六个 input[type=number]：名次 1–60、击杀 0–999、伤害 0–999999）
        self.ranges = {}
        for field, _low_key, _high_key, low, high in panel_recordings.RANGE_FIELDS:
            pair = QWidget()
            pair.setObjectName("evoRecRange")
            box = QHBoxLayout(pair)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(6)
            name = QLabel(RANGE_LABELS.get(field, field))
            name.setObjectName("evoRecRangeLabel")
            name.setProperty("muted", True)
            box.addWidget(name)
            # 网页那个 `bounds()` 宏：名字 →（名次还夹「第」「名」两个词）→ 下限 →「–」→ 上限。
            # 壳里原来只有名字 + 两个框，两个「不限」并排看不出哪个是哪个（第 84 轮截图）
            before, after = RANGE_WORDS.get(field, ("", ""))
            if before:
                box.addWidget(_range_word(pair, before))
            cells = []
            for which in ("lo", "hi"):
                if len(cells) == 1:
                    box.addWidget(_range_word(pair, "–"))   # 网页那个 `rec-bounds-word` 的「–」，夹在两个框中间
                spin = QSpinBox()
                spin.setObjectName("evoRecRangeSpin")
                # 下限那一格也从 0 起：RANGE_FIELDS 里名次的 low 是 1，直接 setRange(1, 60) 的话
                # 「不限」那一格（0）会被 QSpinBox 夹回 1，取消不掉
                spin.setRange(0, high)
                spin.setSpecialValueText("不限")  # 网页那边是空着 = 不限；QSpinBox 只能用 0 那一格当"不限"
                spin.setToolTip(f"{RANGE_LABELS.get(field, field)}{'下限' if which == 'lo' else '上限'}")
                # `:147-149` `bounds()` 那第 7、8 个参数就是 aria-label
                aria = RANGE_ARIA.get(field, ("下限", "上限"))
                spin.setAccessibleName(aria[0] if which == "lo" else aria[1])
                # ⚠ 第 511 轮：52 太窄——`setSpecialValueText("不限")` 那两个字在框里只剩一个点
                # （深色九页复核：六个框全成了小圆点）。网页那边 `.rec-bounds input[type=number]`
                # 是 72（`style_recordings.css:157`，宽档 96），跟它对齐
                spin.setFixedWidth(72)
                # 六个框挤一行，上下箭头那两条占掉 16 像素还老点错 → 去掉（网页那边是 input[type=number]）
                spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
                spin.valueChanged.connect(lambda _v, f=field: self._range_picked(f))
                box.addWidget(spin)
                cells.append(spin)
            if after:
                box.addWidget(_range_word(pair, after))
            self.ranges[field] = tuple(cells)
            ranges.addWidget(pair)

        #: ⚠ 第 119 轮：`recordings.html:150` 那颗「筛选」submit。壳里筛选是即时的、
        #: 这一颗平时没有活干，**但**从/到那两个 `QDateEdit` 是可以打字进去的 ——
        #: 敲了一半日期（比如只剩 `2026-01`）焦点还在框里的时候，网页那边按回车就提交了，
        #: 壳里没人提交。这颗就是那个回车：`_filter_go()` 按框里**现在显示的值**读一遍、
        #: 重新取数。`:145` 那颗「筛选」（`#rec-apply`）和它是同一个 form 的同一个动作
        self.filter_btn = QPushButton(REC_FILTER)
        self.filter_btn.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.filter_btn.setProperty("_evo_hand_cursor", True)
        self.filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_btn.setAutoDefault(True)
        self.filter_btn.setAccessibleName(REC_FILTER_ARIA)   # `:150` aria-label
        self.filter_btn.clicked.connect(self._filter_go)
        ranges.addWidget(self.filter_btn)
        ranges.addStretch(1)
        filters_box.addLayout(ranges)
        root.addLayout(filters_box)

        # ---------- 快捷那一行（`recordings.html:148-163` 那个 `.rec-filters-bar`）----------
        quick = QHBoxLayout()
        quick.setContentsMargins(0, 0, 0, 0)
        quick.setSpacing(12)
        # 「最近」两个字（`recordings.html:153` 那个 `<span class="rec-quick">最近</span>`）
        quick_word = QLabel("最近")
        quick_word.setProperty("muted", True)
        quick_word.setObjectName("evoRecRangeLabel")
        quick.addWidget(quick_word)
        self.quick = {}
        for days in panel_recordings.QUICK_DAYS:
            button = QPushButton(f"最近 {days} 天")
            button.setObjectName("evoRecQuick")
            button.setCheckable(True)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, d=days: self._set(days=d if self._query.days != d else None))
            quick.addWidget(button)
            self.quick[days] = button
        # ⚠ 第 113 轮：`recordings.html:152-162` 那一行右边还有四样 ——
        # 「筛出 N 个 / 共 M 个」那颗计数（`role="status"`，筛选是即时的，网页那个
        # 「筛选」submit 按钮在有 JS 的壳里用不上，计数和「清除筛选」才是看得见的反馈）、
        # 「清除筛选」、「导出 JSON」、「删除筛选结果…」（有筛选条件才出）
        self.count_label = QLabel()
        self.count_label.setProperty("muted", True)
        self.count_label.setObjectName("evoRecCount")
        #: 第 119 轮：`REC_FILTER_ARIA` 那句话原来挂在**这颗计数**上（`:1652` 那个理由：
        #: 壳里没有「筛选」按钮）。`:150-154` 那一行现在是按钮 + 计数各一份：
        #: 按钮上有（模板 `:150` 自带），计数上还留着（它 `role="status"`，读屏念的时候
        #: 那句 aria-label 是唯一的说明）。tooltip 只留计数那一颗
        self.count_label.setToolTip(REC_FILTER_ARIA)
        self.count_label.setAccessibleName(REC_FILTER_ARIA)
        quick.addWidget(self.count_label)
        self.clear_btn = QPushButton("清除筛选")
        self.clear_btn.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.clear_btn.setProperty("_evo_hand_cursor", True)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setToolTip(REC_CLEAR_ARIA)        # `:156` aria-label="清除筛选，显示全部录像"
        self.clear_btn.setAccessibleName(REC_CLEAR_ARIA)
        self.clear_btn.clicked.connect(self._clear_filters)
        quick.addWidget(self.clear_btn)
        self.export_btn = QPushButton("导出 JSON")
        self.export_btn.setObjectName("evoRecQuick")
        self.export_btn.clicked.connect(self._export)
        quick.addWidget(self.export_btn)
        self.purge_btn = QPushButton("删除筛选结果…")
        self.purge_btn.setObjectName("evoRecQuick")
        self.purge_btn.clicked.connect(self._ask_purge)
        quick.addWidget(self.purge_btn)
        quick.addStretch(1)
        root.addLayout(quick)

        # ---------- 网格 + 空态 ----------
        card = QFrame()
        card.setObjectName("evoRecList")
        card_box = QVBoxLayout(card)
        card_box.setContentsMargins(14, 12, 14, 14)
        card_box.setSpacing(0)
        self.model = RecordingModel()
        self._delegate = RecordCardDelegate(self.model)
        self._delegate.favorite.connect(self._star_clicked)
        self._delegate.thumb_ed.connect(self._thumb_painted)
        self.grid = QListView()
        self.grid.setObjectName("evoRecGrid")
        self.grid.setModel(self.model)
        self.grid.setItemDelegate(self._delegate)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setWrapping(True)
        # Adjust：格子撑满视口的宽（网页 auto-fill 那个意思），gap 由 delegate 内缩出来
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setItemAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.grid.setUniformItemSizes(True)
        self.grid.setGridSize(QSize(CARD_W, CARD_H))
        self.grid.setSpacing(CARD_GAP)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.grid.setFrameShape(QFrame.Shape.NoFrame)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._card_menu)
        self.grid.activated.connect(self._grid_activated)
        self.grid.doubleClicked.connect(self._grid_activated)
        self._delegate.check.connect(self._check_clicked)
        # ---------- 批量删除条（.rec-bulk-bar：勾上之后出现在网格上面一行） ----------
        bar = QFrame()
        bar.setObjectName("evoRecBulk")
        bar_box = QHBoxLayout(bar)
        bar_box.setContentsMargins(0, 0, 0, 10)
        bar_box.setSpacing(10)
        self.bulk_count = QLabel("")
        self.bulk_count.setObjectName("evoRecBulkCount")
        self.bulk_count.setProperty("muted", True)
        bar_box.addWidget(self.bulk_count)
        bar_box.addStretch(1)
        #: ⚠ 第 118 轮：`:242-247` 那个 `.rec-bulk-actions` 一共**四颗** —— 全选、取消、
        #: 导出 JSON、删除…。壳里原来只有全选和删除…，「取消」那颗被挪到了卡片头
        #: （把「批量删除」改名叫「取消选择」），「导出 JSON」根本没有
        self.bulk_all = QPushButton(REC_BULK_ALL)
        self.bulk_all.setObjectName("evoRecQuick")
        self.bulk_all.clicked.connect(self._bulk_all)
        bar_box.addWidget(self.bulk_all)
        self.bulk_cancel = QPushButton(REC_BULK_CANCEL)
        self.bulk_cancel.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.bulk_cancel.setProperty("_evo_hand_cursor", True)
        self.bulk_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bulk_cancel.clicked.connect(lambda _c=False: self.set_bulk(False))
        bar_box.addWidget(self.bulk_cancel)
        self.bulk_export = QPushButton(REC_BULK_EXPORT)
        self.bulk_export.setObjectName("evoRecQuick")
        self.bulk_export.setEnabled(False)
        self.bulk_export.clicked.connect(self._export)
        bar_box.addWidget(self.bulk_export)
        self.bulk_delete = QPushButton("删除…")
        self.bulk_delete.setObjectName("evoRecDanger")
        self.bulk_delete.setEnabled(False)
        self.bulk_delete.clicked.connect(self._ask_bulk_delete)
        #: ⚠ 第 284 轮：`recordings.html:280` rec-bulk-delete `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出菜单」。壳里 bulk_delete 是普通 QPushButton，
        #: 补 accessibleDescription 报弹出态
        #: ⚠ 第 343 轮复查：`recordings.html:280` aria-haspopup="dialog"——
        #: 网页读屏念「弹出对话框」。壳里 bulk_delete 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.bulk_delete.setAccessibleDescription("弹出批量删除对话框")
        bar_box.addWidget(self.bulk_delete)
        self.bulk_bar = bar
        self.bulk_bar.setVisible(False)
        card_box.addWidget(self.bulk_bar)
        #: ⚠ 第 203 轮：卡片 / 列表视图切换（`recordings.html:55` `rec-view-switch`——
        #: web 是 `bar.hidden = false` 无条件露、localStorage "evo-rec-view" 持久；
        #: 壳里走 app_settings "rec_view"）。两颗复用 evoRecQuick 那档（:checked 有 QSS）
        view_bar = QWidget()
        view_box = QHBoxLayout(view_bar)
        view_box.setContentsMargins(0, 0, 0, 6)
        view_box.setSpacing(2)
        self.view_card_btn = QPushButton("卡片")
        self.view_list_btn = QPushButton("列表")
        for btn in (self.view_card_btn, self.view_list_btn):
            btn.setObjectName("evoRecQuick")
            btn.setCheckable(True)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            view_box.addWidget(btn)
        view_box.addStretch(1)
        self.view_card_btn.clicked.connect(lambda _c=False: self.set_view("card"))
        self.view_list_btn.clicked.connect(lambda _c=False: self.set_view("compact"))
        #: ⚠ 第 204 轮：`recordings.html:55` 那个 role="group" aria-label="录像视图"
        self.view_bar = view_bar
        #: ⚠ 第 207 轮修：204 那两行顺序反了——`self.view_bar` 还没赋值就调
        #: setAccessibleName，RecordingsPage 一建就 AttributeError（204 只跑了
        #: aria/titles 两组，没回头跑 recordings 组，雷带了一轮）
        self.view_bar.setAccessibleName("录像视图")
        card_box.addWidget(view_bar)
        card_box.addWidget(self.grid)
        #: ⚠ 第 203 轮：存的视图开机恢复（web 那边是 localStorage "evo-rec-view"）
        self._view = "card"
        self._view_sync()
        if (app_settings.get("rec_view") or "card") == "compact":
            self.set_view("compact")
        self.empty = QLabel("")
        self.empty.setObjectName("evoRecEmpty")
        self.empty.setProperty("muted", True)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_box.addWidget(self.empty)
        self.empty.setVisible(False)
        # `:173-179` 那个介绍块（录像关着的时候）：标题在 `empty` 那句话里，
        # 底下那颗按钮单独一个控件（`:178`「去设置里打开录像」）
        self.empty_go = QPushButton(REC_INTRO_BTN)
        self.empty_go.setObjectName("evoRecPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.empty_go.setProperty("_evo_hand_cursor", True)
        self.empty_go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_go.clicked.connect(self._open_rec_settings)
        card_box.addWidget(self.empty_go, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_go.setVisible(False)
        root.addWidget(card, 1)

        # ---------- 底部提示条（网页是 flash + FavNote 那条：说完一句话，六秒后自己收） ----------
        self.note = QLabel("")
        self.note.setObjectName("evoRecNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        self.note.setVisible(False)

        self._note_t = QTimer(self)
        self._note_t.setSingleShot(True)
        self._note_t.setInterval(6000)
        self._note_t.timeout.connect(self._note_off)
        self.reload()

    # ---------- 刷新那颗图标 ----------
    def _spin_tick(self):
        self._spin_frame = (self._spin_frame + 1) % len(self._frames)
        self.refresh.setIcon(self._frames[self._spin_frame])

    def _idle_icon(self):
        self._spin_timer.stop()
        self._spin_frame = 0
        self.refresh.setIcon(self._frames[0])

    def _spin(self, on):
        """转起来的时候按钮禁用（网页那边是 aria-busy + CSS 转 8 帧）。"""
        self.refresh.setEnabled(not on)
        if on:
            self._spin_timer.start(qt_theme.SPIN_MS)
        else:
            self._idle_icon()

    # ---------- 取数 ----------
    def reload(self):
        """重新扫一遍录像目录 + 查一次库找对上的战绩。"""
        self._loaded = True
        self._spin(True)
        try:
            shown, meta = cards(self._conn, self._query)
        finally:
            self._spin(False)
        self._cards, self._meta = shown, meta
        self.model.set_rows(shown)
        self._delegate.ensure_thumbs(shown)  # 没截成的那些交给后台（第 83 轮）
        self._sync_controls()
        self._apply_head(len(shown))
        self._apply_text(meta, len(shown))
        self._bulk_update()

    def _apply_head(self, count):
        """卡片头那五个按钮：一张卡都没有的时候不出（网页那边是 hidden）。

        ⚠ 第 110 轮补 `purge_btn` 那一层：网页 `recordings.html:157-159` 是**两层** if ——
        `{% if items %}` 包住「导出 JSON」和「删除筛选结果…」，里面再套一层
        `{% if purge %}`（`panel_recordings.filtering(cond)`：选了筛选条件才有）。
        壳里只做了外面那层，于是没筛的时候那颗也在，点下去
        `_ask_delete(筛出来的这些, protect=True)` —— 网页那边根本没这颗按钮。
        """
        for widget in (self.bulk_btn, self.range_btn, self.folder_btn):
            widget.setVisible(bool(count))
        #: ⚠ 第 235 轮：`recordings.html:55` 那个 `#rec-view-switch` 是 `hidden`
        #: 起步（JS `:383` `bar.hidden = false` 无条件露）——壳里 view_bar 跟着
        #: count 走：有录像才露视图切换
        self.view_bar.setVisible(bool(count))
        for widget in (self.purge_btn, self.export_btn):
            widget.setVisible(bool(count))
        active = getattr(self._query, "active", None)
        self.purge_btn.setVisible(bool(count) and bool(active()))
        # 「筛出 N 个 / 共 M 个」（`recordings.html:155` 那个 `.rec-count` role="status"）
        # + 「清除筛选」：筛选是即时的，这两颗才是「我筛了 / 怎么回去」的反馈
        self.count_label.setText(f"筛出 {count} 个 / 共 {self._meta.get('all_count') or 0} 个")
        #: ⚠ 第 291 轮：`recordings.html:161` rec-count `role="status" aria-atomic="true"`
        #: ——网页读屏整块念「筛出 N 个 / 共 M 个」。壳里 QLabel 变文字，
        #: 补 accessibleDescription 同步（aria-atomic 等价）
        self.count_label.setAccessibleDescription(f"筛出 {count} 个 / 共 {self._meta.get('all_count') or 0} 个")
        self.clear_btn.setVisible(bool(active()))

    def _apply_text(self, meta, count):
        self.title.setText(f"录像 {count}" if count else "录像")
        limit = panel_recordings.limit_gb()
        #: ⚠ 第 118 轮：`:47` 那句原句，三个数都是**大小**（原来第一个写的是局数、
        #: 收藏后面多个「局」、尾巴塞进 tooltip、明面上换成「已用 X」—— 网页那个「已用」
        #: 在 `:65` 那条横幅里，列表头根本没有）
        #: ⚠ 第 122 轮 ⑥：原来这里 setText + setToolTip 两句都打在 `self.summary` 那一格上
        #: （`:47` 那句原句 + 一个「已用」tooltip）。那一格删了 —— `summary_text()` 那个纯函数
        #: 留着（`:966` 那条测试照模板 `:47` 对它的返回值），别处要用直接调
        text = "" if count else self._empty_text(meta)  # 有卡就没有空态（那几个分支都是「一张都没有」的说法）
        self.empty.setText(text)
        self.empty.setVisible(bool(text))
        self.grid.setVisible(not text)
        # `:178` 那颗「去设置里打开录像」：只在录像关着那一支出（网页那边是介绍块里的按钮）
        intro = bool(text) and not count and not rec_enabled()
        self.empty_go.setVisible(intro)
        self._apply_limit(meta, limit)
        self._apply_unowned(meta)

    def _apply_limit(self, meta, limit):
        """:63-66 那条横幅：收藏和快速剪辑占的空间到顶了就提醒（录像关着不提醒，网页那个 `enabled`）。

        网页的 `protected_used` / `protected_over` / `match_size` 是服务端算的；壳里只有
        `total_size`，所以用「总空间」比上限，差一档的时候按一张卡的平均大小估一局。
        """
        used = int(meta.get("total_size") or 0)
        cap = float(limit or 0) * (1024 ** 3)
        if not cap or not rec_enabled():
            self.limit_note.setVisible(False)
            return False
        cards = [int(c.get("size") or 0) for c in (self._cards or []) if c.get("size")]
        one = int(sum(cards) / len(cards)) if cards else 0
        over = used >= cap
        near = (not over) and used + one >= cap
        if not (over or near):
            self.limit_note.setVisible(False)
            return False
        self.limit_text.setText(limit_note(panel_recordings.size_text(used), f"{limit:g}", over=over,
                                           match_size=panel_recordings.size_text(one)))
        self.limit_note.setVisible(True)
        return True

    def _apply_unowned(self, meta):
        """`:68-92` 那条：有未归属录像**且账号够选**才出——网页是
        `{% if unowned_count and account_view.accounts|length >= 2 %}`（`:73` 那个 select 得有意义）。

        ⚠ 第 511 轮：原来只看 count（docstring 里那句「账号拿不到就当够」）——真库 9 局未归属、
        游戏账号表 0 行：网页整条横幅不出，壳里出，**账号下拉是个空 QComboBox**
        （深色九页复核：「查看未归属」左边一个空框），而且 `setEnabled(count > 0)` 让
        「一键认领全部」对着空下拉也是亮的。"""
        count = int(meta.get("unowned_count") or 0)
        choices = account_choices(self._conn) if count else []
        if not count or len(choices) < 2:
            self.unowned_bar.setVisible(False)
            return False
        self.unowned_text.setText(unowned_text(count))
        only = bool(getattr(self._query, "unowned", False))
        self.unowned_toggle.setText(REC_UNOWNED_BACK if only else REC_UNOWNED_SHOW)
        if self.unowned_account.count() == 0:
            self.unowned_account.addItems([name for _key, name in choices])
        self.unowned_claim.setEnabled(not only)
        self.unowned_bar.setVisible(True)
        return True

    def _unowned_toggled(self):
        """`:72`「查看未归属」/ `:74`「返回当前账号」那一颗。"""
        self._set(unowned=not bool(getattr(self._query, "unowned", False)))
        return bool(getattr(self._query, "unowned", False))

    def _claim_all(self):
        """`:85`「一键认领全部」：先问一句（`:77` 那个 onsubmit `confirm`），再按选中的账号认领。"""
        count = int(self._meta.get("unowned_count") or 0)
        account = self.unowned_account.currentData() or self.unowned_account.currentText()
        if not count or not account:
            return 0
        answer = QMessageBox.question(self, REC_CLAIM_ALL, claim_confirm(count),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.Yes)
        if answer != QMessageBox.StandardButton.Yes:
            return 0
        ids = [c.get("group") for c in unowned_cards(self._cards or []) if c.get("group")]
        try:
            import panel_recordings as _pr
            import recording_accounts

            recording_accounts.claim_groups(ids, account, folder=_pr.folder(), db_name=str(self._conn),
                                            resolve_group_files=lambda group: [], resolver=None)
        except Exception as exc:  # noqa: BLE001  后端那一条要 Flask 的 g，壳里失败就说一句
            self._note(f"没能认领：{exc}")
            return 0
        self.reload()
        self._note(f"认领了 {len(ids)} 局到 {account}")
        return len(ids)

    def _empty_text(self, meta):
        """空态那四种说法（`:164-179`）：收藏 / 筛过 / 没录过 / 录像关着（介绍块）。"""
        if self._query.favorites and not meta["any_cards"]:
            return REC_EMPTY_FAV + REC_EMPTY_FAV_TAIL + "。"
        if meta["any_cards"]:
            return REC_EMPTY_FILTER
        if rec_enabled():
            return REC_EMPTY_HEAD + REC_EMPTY_TAIL
        return empty_text(self._query, meta)

    # ---------- 筛选 ----------
    def _set(self, **changes):
        """改条件 + 重新取数。走 `_replace` 不走 `Query.with_`：后者只吃非 None 的改动，
        而「最近 7 天」再点一下要把 days 取消掉——那一格塞的正是 None。"""
        self._query = self._query._replace(changes)
        self.reload()

    def _clear_filters(self):
        """「清除筛选」（`recordings.html:156` 那个 `#rec-clear` → `clear_href`）：
        条件全回默认（类型全部、三个下拉全部、六个框不限、最近几天取消、只看收藏取消）。"""
        fields = {name: "" for name in self._picks}
        fields.update({field: (None, None) for field in self.ranges})
        #: 第 118 轮：从/到那两个框也一起清（原来只有 days）
        self.date_from.setDate(QDate.currentDate().addDays(-30))
        self.date_to.setDate(QDate.currentDate())
        self._set(type="", days=None, low="", high="", **fields)
        self.only._paint("")

    def _open_folder(self):
        """「打开文件夹」（`recordings.html:56-60` 那个 form → `recordings.open_folder`）。
        目录不存在就现建一个（网页那边 `paths.CAPTURES_DIR` / `videos_dir` 一样 mkdir 过）。"""
        import os

        import panel_recordings

        folder = panel_recordings.folder()      # 设置里选的那个，没选是数据文件夹里的 recordings
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as exc:  # noqa: BLE001
            self.count_label.setText(f"打不开：{exc}")
            return None
        return folder

    def _kind_picked(self, key):
        self._set(type=key)

    def _only_picked(self, key):
        self._set(favorites=key == "1")

    def _pick_picked(self, name, value):
        self._set(**{name: value or ""})

    def _sync_controls(self):
        """把条件摆回控件上（FilterSeg 的 _paint 和下拉的 set_items 都会发信号，所以先按住）。"""
        for widget in self._picks.values():
            widget.combo.blockSignals(True)
        self.only._paint("" if self._query.favorites else "1")
        self.kinds._paint(self._query.type)
        for name, widget in self._picks.items():
            widget.set_items(self._choices(name), getattr(self._query, name) or None)
        for widget in self._picks.values():
            widget.combo.blockSignals(False)
        for days, button in self.quick.items():
            button.setChecked(days == self._query.days)
        for field, spins in self.ranges.items():
            low, high = getattr(self._query, field) or (None, None)
            for spin, value in zip(spins, (low, high)):
                spin.blockSignals(True)
                spin.setValue(value if value else 0)
                spin.blockSignals(False)

    def _choices(self, name):
        """下拉的选项从现有的录像里去重（网页 `filter_options`）。

        **传奇在卡片上，模式和地图在对上的那一局里**（`match_of(card)`）——只有高光、整局已经删了的那些，
        模式地图取的是片段那边的 match。
        """
        out = []
        for card in self._cards:
            if name == "legend":
                value = str(card.get("legend") or "").strip()
            else:
                match = panel_recordings.match_of(card) or {}
                value = str(match.get(name) or "").strip()
            if value and value not in out:
                out.append(value)
        return [(value, value) for value in sorted(out)]

    def _filter_go(self):
        """`:150` 那颗「筛选」submit（`aria-label="按选的条件筛选录像"`）。

        网页那边它是 `:91` 那个 `<form method="get">` 的提交键，壳里筛选是即时的
        （每个控件自己 `_set()` + `reload()`），所以这颗平时点着是重算一遍。
        **它真正不可替代的地方只有一个**：从/到那两个 `QDateEdit` 打字进去的时候，
        `dateChanged` 只在框里的值变成一个完整日期以后才发 —— 敲到 `2026-01-3`
        焦点还在框里、或者日历弹窗刚关掉还没敲回车，这一颗（和回车）就是提交点。"""
        self._set(days=None, low=self.date_from.date().toString("yyyy-MM-dd"),
                  high=self.date_to.date().toString("yyyy-MM-dd"))

    def _date_picked(self, _value):
        """`:138-145` 那两个日期框：写进 `Query.low` / `Query.high`，顺带把「最近 N 天」取消掉。

        ⚠ 网页那边 `days` 和 `from`/`to` 是互斥的（`:744` `filter_href({"days": d, "from": None,
        "to": None})` —— 点快捷档的时候把 from/to 清掉），`cond_of()` 里也是
        `if query.days in QUICK_DAYS: 覆盖 low/high`。所以动了日期框就得把 days 清掉，
        不然 `cond_of()` 会拿 days 把刚选的日期盖回去。"""
        for days, button in self.quick.items():
            if self._query.days == days:
                button.setChecked(False)
        self._set(days=None, low=self.date_from.date().toString("yyyy-MM-dd"),
                  high=self.date_to.date().toString("yyyy-MM-dd"))

    def _date_clear(self):
        """`:145` 那颗「清除日期」：框回到 30 天前 / 今天，条件全清。"""
        self.date_from.setDate(QDate.currentDate().addDays(-30))
        self.date_to.setDate(QDate.currentDate())
        self._set(days=None, low="", high="")

    def _range_picked(self, field):
        """六个区间框里任何一个动了：读回 (下限, 上限) 重新取数。"""
        lo, hi = (spin.value() for spin in self.ranges[field])
        self._set(**{field: (lo or None, hi or None)})

    def _star_clicked(self, row):
        """卡片右上角那颗星：网页那边是提交一个 form 再跳回来，壳里写完文件重扫一遍。"""
        card = self.model.row_at(row)
        if not card:
            return
        on = not card.get("favorite")
        ok = toggle_favorite(card, on)
        self.reload()  # 先重扫（摘要里的收藏数要跟着变），再覆盖成那一句提示
        self._note("已收藏这一局" if (ok and on) else ("已取消收藏" if ok else "找不到这局录像（可能已经删掉了）"))

    # ---------- 批量删除 ----------
    def set_view(self, mode):
        """卡片 / 列表两档（第 203 轮，`recordings.html:377-395` 那段的壳里版）：
        列表 = ListMode 单列 + 委托紧凑档（96×54 缩略图、行高 66）+ app_settings 持久。"""
        compact = mode == "compact"
        self._view = "compact" if compact else "card"
        self._delegate.compact = compact
        self.grid.setViewMode(QListView.ViewMode.ListMode if compact
                              else QListView.ViewMode.IconMode)
        self.grid.setWrapping(not compact)
        #: ListMode 那档宽交给一个超大 gridSize + 关折行 + 横向滚动条 AlwaysOff——
        #: 一行占满、往下摞（web `.rec-compact .rec-grid` 的 flex column 一个意思）
        self.grid.setGridSize(QSize(100000, REC_COMPACT_H) if compact else QSize(CARD_W, CARD_H))
        self._view_sync()
        self.grid.updateGeometries()
        app_settings.set_value("rec_view", self._view)
        return self._view

    def _view_sync(self):
        compact = self._view == "compact"
        for btn, on in ((self.view_card_btn, not compact), (self.view_list_btn, compact)):
            btn.setChecked(on)
            btn.setProperty("on", on)
            #: ⚠ 第 269 轮：`recordings.html:56-57` `aria-pressed`——网页读屏
            #: 念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
            btn.setAccessibleDescription("已按下" if on else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def set_bulk(self, on):
        """进出批量删除模式（网页 `setMode(on)`，脚本 `:371-378`）。

        ⚠ 第 118 轮：`:373` 那句是 `start.hidden = on` —— 进多选是把卡片头那颗「批量删除」
        **藏起来**，不是改名。壳里原来 `setText("取消选择")`，于是那张卡片头多了一颗
        模板里不存在的按钮，而 `:244` 那条上的「取消」反倒没有。"""
        on = bool(on)
        self.bulk_btn.setChecked(on)
        self.bulk_btn.setText(REC_SELECT_BTN)
        self.bulk_btn.setVisible(not on)          # `:373` `start.hidden = on`
        self.bulk_bar.setVisible(on)
        self._delegate.bulk(on)
        self._bulk_update()

    def keyPressEvent(self, event):
        """`:462-464`：Escape 退多选。弹窗开着的时候键被弹窗自己吃掉（模态），
        这里只挡「正在多选」那一支——第 139 轮键盘对账。"""
        if event.key() == Qt.Key.Key_Escape and self.bulk_btn.isChecked():
            self.set_bulk(False)
            return
        QWidget.keyPressEvent(self, event)

    def _check_clicked(self, row):
        card = self.model.row_at(row)
        if card:
            self._delegate.toggle(card.get("group"))
            self._bulk_update()

    def _bulk_all(self):
        """全选 / 全不选（网页 #rec-bulk-all 那个按钮是切换的，`:367-369` 那个回调换字）。"""
        picked = self._delegate.picked()
        groups = [str(c.get("group")) for c in self.model.rows()]
        self._delegate.pick_all([] if len(picked) >= len(groups) else groups)
        self._bulk_update()

    def _bulk_update(self):
        picked = self._delegate.picked()
        rows = [c for c in self.model.rows() if str(c.get("group")) in picked]
        size = sum(int(c.get("size") or 0) for c in rows)
        #: ⚠ 第 118 轮：`:365` 一张都没勾的时候那句是「点卡片选择录像，按住 Shift 可以连着选」
        #: （壳里原来给空串）；`:368` 全选那颗的字也跟着换成「全不选」
        self.bulk_count.setText(bulk_count_text(rows, size))
        #: ⚠ 第 293 轮：`recordings.html:275` rec-bulk-count `role="status" aria-atomic="true"`
        #: ——网页读屏整块念「已选 N 个」。壳里 QLabel 变文字，补 accessibleDescription 同步
        self.bulk_count.setAccessibleDescription(bulk_count_text(rows, size))
        self.bulk_all.setText(REC_BULK_NONE if len(rows) >= len(self.model.rows()) and rows else REC_BULK_ALL)
        self.bulk_delete.setEnabled(bool(rows))
        self.bulk_export.setEnabled(bool(rows))

    def _picked_cards(self):
        picked = self._delegate.picked()
        return [c for c in self.model.rows() if str(c.get("group")) in picked]

    # ---------- 右键菜单 ----------
    def _card_menu(self, pos):
        """右键卡片（网页那层 .rec-menu div 菜单）：打开文件所在位置 / 删除这个录像。"""
        index = self.grid.indexAt(pos)
        if not index.isValid():
            return
        card = self.model.row_at(index.row())
        if not card:
            return
        self.grid.setCurrentIndex(index)
        menu = QMenu(self.grid)
        menu.setObjectName("evoRecMenu")
        menu.setAccessibleName(REC_MENU_ARIA)          # `:251` role="menu" aria-label="这一局的录像操作"
        #: ⚠ 第 313 轮：`recordings.html:286` role="menu"——网页读屏念「菜单，这一局的录像操作」。
        #: 壳里 QMenu 是原生菜单（读屏自带 role=menu），补 accessibleDescription 报菜单角色
        #: ⚠ 第 338 轮复查：`recordings.html:264` rec-more `aria-expanded`
        #: ——网页读屏念「已展开/已收起」。壳里 menu 由 rec-more 展开，补 accessibleDescription
        #: （expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        menu.setAccessibleDescription(REC_MENU_ARIA + "，已展开")
        #: ⚠ 第 118 轮：`:251-254` 那层 div 菜单就这两项、**中间没有分隔线**，两项的字分别是
        #: 「打开文件所在位置」（`:252`）和「删除这个录像」（`:254`）。壳里原来「打开文件所在位置」
        #: 的 title 抄的是**播放页** `recordings_watch.html:139` 那一项的「在资源管理器中显示」
        show = menu.addAction(REC_MENU_SHOW)
        show.setToolTip(REC_OPEN_FOLDER)               # 资源管理器里选中那个文件（`:1762` 那条链）
        show.triggered.connect(lambda _on, c=card: self._open_location(c))
        drop = menu.addAction(REC_MENU_DELETE)
        drop.triggered.connect(lambda _on, c=card: self._ask_delete([c]))
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _open_location(self, card):
        """网页 `/recordings/show` → `_open_file_location`：explorer 打开文件夹并选中那个文件。"""
        try:
            panel_recordings._open_file_location(panel_recordings.folder() / f"{card['group']}.mp4")
            self._note("已经在资源管理器里打开了")
        except OSError as e:
            self._note(f"打不开文件夹：{e}")

    # ---------- 按日期清理 + 导出 ----------
    def _ask_range(self):
        """网页 #rec-range-dialog：壳里是一个 QDialog（两个 QDateEdit + 预览 + 删除）。"""
        # 筛选栏上选了「最近 7 天 / 30 天」的话两个日期框就按那一档填好（网页那边
        # `rec-range-dialog` 打开时读的就是筛选栏那两个 `days`）。以前这里写的是
        # `self._query.days and None or None` —— 怎么算都是 None，那句注释自己承认是占位
        start = None
        days = getattr(self._query, "days", None)
        if days:
            start = QDate.currentDate().addDays(-(int(days) - 1))
        dialog = RangeDialog(self._cards or [], start=start, parent=self, conn=self._conn)
        dialog.cleaned.connect(self._range_done)
        dialog.exec()

    def _thumb_painted(self, key):
        """后台补好一张：缓存已经在 delegate 里了，这里只重画视口（可见那几张）。"""
        if self.grid.viewport():
            self.grid.viewport().update()

    def _range_done(self, text):
        self._delegate.clear_thumbs()
        self.reload()
        self._note(text)

    def _export(self):
        """导出 JSON（网页 /recordings/export）：只读，另存为。批量模式里勾了那几局就只导那几局。"""
        picked = self._picked_cards() if self._delegate._bulk else []
        cards = picked or list(self._cards or [])
        if not cards:
            self._note("没有可导出的录像。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出录像 JSON", f"evo-recordings-{datetime.now():%Y%m%d-%H%M%S}.json", "JSON (*.json)")
        if not path:
            return
        try:
            size = export_file(cards, cond_of(self._query), path, favorites_only=bool(self._query.favorites),
                               picked=bool(picked))
        except OSError as e:
            self._note(f"没能导出：{e}")
            return
        self._note(f"导出了 {len(cards)} 局到 {path}（{panel_recordings.size_text(size)}）")

    # ---------- 三个确认框 ----------
    def _ask_delete(self, cards, protect=False, title=None):
        """删除确认（网页 #rec-del-dialog / #rec-bulk-dialog）：先说清删什么、多大、几段高光。

        `protect=True` 是"删除筛选结果…"：收藏的、快速剪辑不删，说的时候把这句带上。
        """
        if not cards:
            return
        #: ⚠ 第 146 轮（PR #297 评审 #3）：预览之后账户可能切了号——确认框弹之前按当前
        #: 视图再过一遍归属，切走了的组不进框、也不删（评审要求「预览后切号」那条测试）。
        #: ⚠ 第 149 轮（Relogys 第 12 轮复审）：这一道是 `strict=True`——归属核不出来
        #: 就**不删**（原来 fail-open 拿未过滤的列表进框，别的账号的卡跟着一起端）
        try:
            cards = scope_cards(list(cards), self._conn, strict=True)
        except ScopeFilterError:
            self._note("这几局的账号归属核不出来：先不删，重开一次录像页再试。")
            return
        if not cards:
            self._note("筛出来的这几局都不属于当前账号了。")
            return
        size = panel_recordings.size_text(sum(int(c.get("size") or 0) for c in cards))
        #: ⚠ 第 118 轮：说明换成模板原句。原来是「共 N 局（整局 N 局、高光片段 N 段）」+
        #: 「一共 X，会从电脑上删掉，不能**撤销**。」—— 模板 `:289`/`:410-411`/`:545-546`
        #: 三处都写「（包括 N 段高光、N 个快速剪辑），会从电脑上删掉，不能**恢复**。」
        plan = panel_recordings._purge_plan(cards) if protect else None
        if protect and not plan:
            self._note("筛出来的这些里没有能删的（都是收藏的，或者只剩快速剪辑）。")
            return
        #: `:545` 右键那一支开头写的是**文件名**（`:539` `data-file` = `r.path.name`），
        #: 括号里是「共 X」不是「一共 X」
        file_name = ""
        if not protect and len(cards) == 1:
            file_name = pathlib.Path(str((cards[0] or {}).get("path") or "")).name
        lines = delete_lines(cards, size, file_name=file_name, plan=plan)
        # `:288`「删除筛选出的 N 局录像？」/ `:304`「删除这个录像？」+ `:308` 那颗的 aria-label。
        # `:270` 那个 `<h3>删除录像？</h3>` 只是静态默认值，脚本 `:409` 一按就换成
        # 「删除 N 局录像？」—— 所以 `:2069` 那颗传的标题在这里被盖掉
        if not title and not protect and len(cards) > 1:
            title = REC_BULK_Q_HEAD + f"{len(cards)}" + REC_BULK_Q_TAIL
        title = title or (REC_PURGE_TITLE.format(len(cards)) if protect else REC_DELETE_TITLE)
        if not self._confirm_delete(title, "\n\n".join(lines)):
            return
        out = delete_many([c.get("group") for c in cards], protect=protect, conn=self._conn)
        self._delegate.clear_thumbs()
        self.reload()
        self._note(delete_message(out))

    def _confirm_delete(self, title, lines):
        """三个删除确认框共用的那一下（`:270` `:288` `:304`）。

        ⚠ 抽成一个方法是为了能被打桩：`QMessageBox.exec()` 是模态的，offscreen 下真弹出来
        测试就卡死在那儿。`_ask_delete` 那条老路走的是 `QMessageBox.question`，测试打桩
        打的是那个静态方法 —— 现在统一打 `_confirm_delete`。
        ⚠ `addButton(str, StandardButton)` 那个重载不存在（只有 `(str, ButtonRole)`），
        所以用标准按钮再拿 `button()` 出来设 `aria-label`，`exec()` 的返回值才还是 `StandardButton.Yes`。
        """
        box = QMessageBox(self)
        box.setObjectName("evoRecDelDialog")
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText("\n\n".join(lines))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.button(QMessageBox.StandardButton.Yes).setAccessibleName(REC_DELETE_ARIA)   # `:308`
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _ask_bulk_delete(self):
        cards = self._picked_cards()
        #: ⚠ 第 118 轮：标题以前传的是 `REC_BULK_TITLE`（`:270` 那个静态 `<h3>`「删除录像？」）。
        #: 脚本 `:409` 一按就把它换成「删除 N 局录像？」—— 标题在这里传 None，
        #: `_ask_delete()` 里照 `:409` 拼
        self._ask_delete(cards)
        if cards:
            self.set_bulk(False)

    def _ask_purge(self):
        """「删除筛选结果…」（网页 #rec-purge-dialog）：现在筛出来的这些里，收藏的和快速剪辑不删。"""
        self._ask_delete(list(self._cards or []), protect=True)

    def _grid_activated(self, index):
        row = self.model.row_at(index.row())
        video_id = str(row.get("id") or "")
        if video_id:
            self.opened.emit(video_id)

    # ---------- 主题 ----------
    def _note(self, text):
        """删完 / 收藏完 / 导出完在最下面说一句话（网页那边是 flash，条子就是 FavNote 那个：六秒后自己收）。"""
        self.note.setText(text)
        self.note.setVisible(True)
        self._note_t.start()

    def _note_off(self):
        self.note.setVisible(False)

    def _open_rec_settings(self):
        """`:178`「去设置里打开录像」：跳到设置页（照 `qt_notices_small` 那个 `show_page` 的走法）。"""
        window = self.window()      # ⚠ PySide6 那个坑：没有真窗口时 `window()` 返回自己
        if window is not None and window is not self and hasattr(window, "show_page"):
            window.show_page("settings.page")
            return True
        return False

    def apply_theme(self):
        self._delegate.set_theme(self._theme)
        self._delegate.clear_thumbs()
        self.model.set_theme(self._theme)
        self.kinds.set_theme(self._theme)
        for widget in self._picks.values():
            widget.set_theme(self._theme)
        self._frames = qt_theme.refresh_frames(qt_theme.colors(self._theme)["muted"])
        self._idle_icon()
        self.grid.viewport().update()

    # ---------- 给外面用的 ----------
    def set_query(self, query):
        self._query = query
        self.reload()

    def query(self):
        return self._query


def _empty_meta():
    """一张卡都没有那一轮的 meta（`_apply_text` 和 `_choices` 都要读它）。"""
    return {"all_count": 0, "any_cards": False, "total_size": 0, "favorite_used": 0, "unreadable": False}
