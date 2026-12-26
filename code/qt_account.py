# -*- coding: utf-8 -*-
"""账户页（PySide6 壳）：`panel/templates/account.html` 769 行的 Qt 那一半（第 116 轮）。

网页那边是 `panel_account.page()` 那个路由（`/account`）+ 这一个模板。两栏（`acct-layout`）：

- 左栏：**账户**（`:12-86` 没登录是那段隐私承诺 + 邮箱验证码两步登录；登录了是头像、昵称
  （30 天只能改一次，点保存先弹确认）、退出登录、注销账户）、**云备份**（`:88-106` 上次备份 +
  立即备份、从云端恢复）、**手机战绩同步**（`:109-121` 开启/暂停）
- 右栏：**游戏账号**（`:132-280` 原来设置页「账号」那一栏挪过来的：每个账号一块，标题是展示名
  加平台标签，展开是改展示名、把名字并到别的账号或拆开；两个以上时再加「打开 Evo 时先看」、
  「合并两个游戏账号」和「删除一个游戏账号」）

还有五个弹窗：换头像（`:287-342`，点一个就换好、颜色只对默认和传奇有用）、换邮箱（`:345-364`）、
昵称确认（`:367-376`）、注销账户（`:378-397`）、从云端恢复（`:401-417`，列出每台电脑的备份，
「合并进来」或「整份换成这份」）。

取数照 `panel_account.page()` 那份：`account.state()`（本机登录信息）、`game_accounts.list_accounts(conn)`
（+ `panel_common.display_accounts` 加展示名）、`cloud_backup.last()`、`match_sync.enabled/status()`、
`panel_account.default_view_for()`。做动作调的也是同一批模块（`account.send_code/login/…`、
`cloud_backup.backup_now/restore/merge`、`game_accounts.merge_accounts`、`storage.answer_name/…`），
和 `panel_game_accounts.py` 那几个路由一一对应。

⚠ 确认框走**信号 + 页面那侧接**（铁律 4）：昵称确认、合并游戏账号、删除游戏账号那三颗
`QMessageBox.question` 都在 `AccountPage` 的方法里弹（`qt_seasons.confirm_delete` 那一档）——
弹在子控件里 `qt_dead` 逐颗按会被卡住。合并那支：源账号、目标账号选两个 → 确认框
（`:238`「确定把选中的源账号合并到目标账号吗」）→ `storage.backup_db` 先另存 →
`game_accounts.merge_accounts(conn, source, target)`。

挂法：`qt_app.py` 侧边栏账户那一行（`asked_account` → `open_account`，`qt_app.py:818` 那一支）
建这一页；独立页就是 `qt_account.build(conn)`。

运行：python tests/test_qt_account.py
"""
from __future__ import annotations

import pathlib
from datetime import date, datetime, timedelta

from PySide6.QtCore import QAbstractTableModel, Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QStyle,
                               QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

import account
import app_settings
import cloud_backup
import game_accounts
import match_sync
import panel_account
import panel_common
import panel_packs
import screenshots
import storage
from qt_overview import _Themed
from qt_side import Avatar, color_options, rank_options
from qt_theme import CONTENT_PAD, GAP

# ==================== 文案（模板行号都标着，第 56 类：行名照抄）====================

# ---- 没登录那一支（`:54-84`）----
HERO_GUEST = "还没登录"  #: :58 `.acct-hero-name`
INTRO = ("为了有多端同步需求的玩家，Evo提供云端同步的功能，由于Evo社区项目的性质，"
         "我无法承诺提供一个稳定的账户登录体验。不过好消息是，你并不需要一个账户便可以使用Evo的全部核心功能，"
         "因此，登录功能并不是强制的，我也承诺永远不会像部分软件一样要求玩家一定要登录才能使用这个软件。")
#: ↑ :62 `.acct-intro`（2026-12-08 用户写的原话，一字不改）
EMAIL_NAME = "邮箱"  #: :65 `setting-name`
EMAIL_PLACE = "比如 12345678@qq.com"  #: :67 placeholder
SEND_CODE = "发送验证码"  #: :68 那颗按钮
EMAIL_HINT = "不用密码，每次用邮箱收验证码登录；第一次登录就是注册"  #: :70 `.setting-desc`
CODE_NAME = "验证码"  #: :73
CODE_SENT = "已发到 {email}，10 分钟内有效。没收到的话看看垃圾邮件"  #: JS :484（`#code-sent` 那句）
LOGIN_BTN = "登录"  #: :77
RESEND = "重新发送"  #: :81 `btn-text`
CODE_BACK = "换个邮箱"  #: :82 `btn-text`

# ---- 登录了那一支（`:14-53`）----
AV_ARIA = "换头像"  #: :16 `av-open` 的 aria-label
MAIL_CHANGE = "换邮箱…"  #: :22 `btn-text`
NICK_NAME = "昵称"  #: :30 `setting-name`
NICK_RULE = "30 天只能改一次"  #: :31
NICK_RULE_WAIT = "30 天只能改一次，{when} 以后才能再改"  #: :31（`nick_wait` 那一支）
NICK_SAVE = "保存"  #: :36（`nick_wait` 时不出）
NICK_MAX = 16  #: :35 maxlength
LOGOUT_NAME = "这台电脑"  #: :42
LOGOUT_DESC = "云端的备份不会被删除"  #: :43
LOGOUT_BTN = "退出登录"  #: :45
ACCT_DELETE_NAME = "注销账户"  #: :49（`danger-zone`）
ACCT_DELETE_DESC = "删掉云端的账户和所有备份，这台电脑上的战绩不受影响"  #: :50
ACCT_DELETE_BTN = "注销账户…"  #: :52

# ---- 云备份（`:88-106`）----
BACKUP_TITLE = "云备份"  #: :90
BACKUP_NAME = "上次备份"  #: :93
BACKUP_NONE = "还没备份过：Evo 开着、没在打游戏的时候会自动备份"  #: :94（没备份过那一支）
BACKUP_GAMES = "{n} 局"  #: :94（`{{ backup.matches }} 局`）
BACKUP_BTN = "立即备份"  #: :97
RESTORE_NAME = "从云端恢复"  #: :101
RESTORE_DESC = "换电脑、重装以后，把云端的战绩拿回这台电脑"  #: :102
RESTORE_BTN = "从云端恢复…"  #: :104

# ---- 手机战绩同步（`:109-121`）----
SYNC_TITLE = "手机战绩同步"  #: :111
SYNC_NAME = "自动同步战绩"  #: :114
SYNC_DESC = ("开启后，Evo 会上传历史战绩和之后的对局变更。用同一邮箱登录安卓版即可查看。"
             "暂停上传后，已同步的战绩仍可查看。")  #: :115
SYNC_SENT = "上次发送战绩 {when}"  #: :116
SYNC_WAIT = "等待首次同步"  #: :116
SYNC_PAUSE = "暂停同步"  #: :118（`aria-pressed=true` 那颗的字）
SYNC_START = "开启同步"  #: :118
SYNC_ON_NOTE = "已开启手机战绩同步"  #: panel_account.py:151
SYNC_OFF_NOTE = "已暂停这台电脑上传战绩"  #: panel_account.py:151

# ---- 游戏账号（`:132-280`）----
GAMES_TITLE = "游戏账号"  #: :133
GAMES_NONE = "还没认出过游戏账号：打完一局就有。"  #: :135 `.accounts-intro`
GAMES_INTRO = ("Evo 按游戏内玩家名区分游戏账号，开启本机 Steam / EA 识别后可把同名不同平台号分开、"
               "改名自动跟随；同一玩家在 Steam 和 EA 端各形成一个档案时可在下方手动合并。"
               "展示名只改 Evo 里的叫法，不影响识别。")  #: :137 `.accounts-intro`
GAMES_LINE = "{games} 局 · 最近 {last}"  #: :142
GAMES_PACKS = "{n} 次开箱"  #: :142（`{% if a.packs %}` 那一档）
GAMES_NAMES = "游戏里的名字：{names}"  #: :144
TAG_REVIEW = "待确认"  #: :141 `.tag-review`
MANAGE_DONE = "改展示名、合并或拆开…"  #: :149 `<summary>`（已确认那一支）
MANAGE_PENDING = "属于哪个游戏账号…"  #: :149 `<summary>`（待确认那一支）
DISPLAY_NAME = "展示名"  #: :157
DISPLAY_DESC = "只改 Evo 里的叫法（侧边栏、分享图），清空就用最近一局的名字。填好按回车或点别处就保存"  #: :158
DISPLAY_MAX = 32  #: :163 maxlength
BELONGS = "属于"  #: :178 `.account-label`
MOVE_NEW = "单独一个账号"  #: :183 `<option>`
MOVE_OK = "确定"  #: :186
NAME_LINE = "{games} 局 · 最近一局 {last}"  #: :174
PENDING_DESC = "改了名或同人老号就选原来的游戏账号，另一个号选“单独一个账号”"  #: :198
DEFAULT_VIEW_NAME = "打开 Evo 时先看"  #: :223（两个账号以上才有）
DEFAULT_RECENT = "最近玩过的"  #: :228
DEFAULT_ALL = "全部游戏账号"  #: :232
MERGE_NAME = "合并两个游戏账号"  #: :241（`#merge-account-name`）
MERGE_DESC = "同一玩家在 Steam 与 EA 端各形成一个档案时，可在这里合并为同一个账号（合并前自动备份数据库）"  #: :242
MERGE_SRC = "源账号"  #: :246 `<option>`（没选时）
MERGE_INTO = "并入"  #: :251 `.account-label`
MERGE_DST = "目标账号"  #: :253 `<option>`（没选时）
MERGE_BTN = "合并"  #: :258
MERGE_CONFIRM = ("确定把选中的源账号合并到目标账号吗？战绩、段位、开箱与平台绑定将合二为一"
                 "（合并前自动备份数据库）。")  #: :238 `confirm(...)`
#: ⚠ 第 153 轮：`:239` 那个 `data-evo-confirm-title` / `data-evo-confirm-ok` —— 网页那边确认框
#: 的按钮字是「确认合并」（`QMessageBox.question` 的默认「确定」对不上），标题是「合并游戏账号」
MERGE_CONFIRM_TITLE = "合并游戏账号"
MERGE_OK = "确认合并"
MERGE_SAME = "没有合并：请选择两个不同的游戏账号"  #: panel_game_accounts.py:172
MERGE_STALE = "没有合并：账号状态已变化，请刷新重试"  #: panel_game_accounts.py:177
DEL_ACCT_NAME = "删除一个游戏账号"  #: :265
DEL_ACCT_DESC = "删除这个账号的对局、大厅段位、历史赛季数据、开箱记录和初始包数。删前自动备份数据库"  #: :266
DEL_ACCT_SELECT = "选一个游戏账号"  #: :270 `<option>`（没选时）
DEL_ACCT_OPTION = "{name}（{games} 局）"  #: :272 `<option>`
DEL_ACCT_BTN = "删除"  #: :275

# ---- 换头像弹窗（`:287-342`）----
AV_TITLE = "换头像"  #: :292
AV_DONE = "完成"  #: :340
AV_HINT = "点一个就换好了"  #: :298（选了段位或自己的图片时出这一句、颜色收起来）
AV_SEC_LETTER = "默认"  #: :303
AV_SEC_LEGEND = "传奇"  #: :309
AV_SEC_RANK = "段位"  #: :317
AV_SEC_PHOTO = "自己的图片"  #: :325
AV_PICK_FILE = "从电脑里选一张…"  #: :333
AV_ARIA_LETTER = "昵称的第一个字"  #: :305
AV_COLORS_ARIA = "头像颜色"  #: :293 `av-colors` 的 aria-label
SENT_AVATAR = "已换好"  #: panel_account.py:285

# ---- 换邮箱弹窗（`:345-364`）----
EMAIL_TITLE = "换邮箱"  #: :347
EMAIL_NOW = "现在是 {masked}。换成新邮箱以后，用新邮箱收验证码登录。"  #: :348
NEW_EMAIL_NAME = "新邮箱"  #: :349
NEW_CODE_NAME = "验证码"  #: :355
DLG_CANCEL = "取消"  #: :360 / :393 / :412
DLG_OK = "确定"  #: :361

# ---- 昵称确认（`:367-376`）----
NICK_ASK_TITLE = "改成「{nick}」？"  #: :369 `<h2>`
NICK_ASK_UNTIL = "{when} 之前不能再改"  #: :370
NICK_ASK_BACK = "再想想"  #: :372
NICK_ASK_OK = "确定修改"  #: :373

# ---- 注销账户弹窗（`:378-397`）----
ACCT_DEL_TITLE = "注销账户？"  #: :380
ACCT_DEL_LEAD = "下面这些都会删掉，不能恢复："  #: :383
ACCT_DEL_ITEMS = ("云端的账户（{masked}）和所有电脑的备份",  #: :385
                  "已同步到手机的云端战绩",  #: :386
                  "你传到 Evo 素材池的截图和数据",  #: :387
                  "你分享的启动项方案，和你点过的赞、踩")  #: :388
ACCT_DEL_FOOT = "这台电脑上的战绩不受影响，这台电脑也会退出登录。"  #: :390
ACCT_DEL_OK = "注销账户"  #: :394

# ---- 从云端恢复弹窗（`:401-417` + JS :576-640）----
RESTORE_TITLE = "从云端恢复"  #: :403
RESTORE_WAY_MERGE = ("合并进来：把这份里这台电脑没有的局加进来，这台电脑现在的 {total} 局都不动"
                     "（同一局两边不一样时以这台电脑为准）")  #: :405
RESTORE_WAY_REPLACE = "整份换成这份：换掉这台电脑现在的 {total} 局"  #: :406
RESTORE_NOTE = "两种都会先把这台电脑现在的数据库另存一份。"  #: :408
RESTORE_STATUS = "正在问云端…"  #: :410 / JS :584
RESTORE_REPLACE = "整份换成这份"  #: :413
RESTORE_MERGE = "合并进来"  #: :414
RESTORE_EMPTY = "云端还没有备份：在有战绩的电脑上登录、点“立即备份”"  #: JS :591
RESTORE_PICKED = "选一份，再选合并进来还是整份换成它"  #: JS :592
RESTORE_DEVICE = "电脑"  #: JS :605（`b.label || "电脑"`）
RESTORE_MINE = "（这台电脑）"  #: JS :605
RESTORE_ASK = "整份换成这份备份吗？这台电脑现在的 {total} 局会被换掉（换之前先另存一份）。"  #: JS :627

# ---- 删除一个游戏账号的确认（JS :755-758 那个 `confirm(...)`）----
DEL_ACCT_CONFIRM = ("确定删除游戏账号 {name} 的全部记录吗？\n"
                    "{games} 局战绩（连同队友、武器）、大厅段位、历史赛季数据、开箱记录和初始包数都会删掉。\n"
                    "删除前会自动备份数据库。该账号独有的开箱凭证{shots}删后无法恢复。")
DEL_ACCT_SHOTS = "和对局截图"  #: JS :758（`keep_shots` 时不出这一句）

# ---- 动作结果那几句（flash / JSON `text`）----
SENT_LOGIN = "已登录：{nick}"  #: panel_account.py:182
SENT_LOGOUT = "已退出登录"  #: panel_account.py:204
SENT_LOGOUT_FULL = "已退出登录。云端的备份还在，再登录就回来"  #: panel_account.py:202
SENT_BACKUP = "已备份：{matches} 局，{size}"  #: panel_account.py:340
SENT_NICK = "已保存：{nick}"  #: panel_account.py:240
SENT_EMAIL = "邮箱已换成 {masked}"  #: panel_account.py:259
SENT_MERGE = "已将账号 {source} 合并到 {target}（合并前已自动备份）"  #: panel_game_accounts.py:184
SENT_DEL_ACCT = "已删除账号 {name} 的 {games} 局战绩"  #: panel_game_accounts.py:159
SENT_DELETE = "账户已注销，云端的 {n} 份备份也删了。这台电脑上的战绩不受影响"  #: panel_account.py:222
SENT_DELETE_0 = "账户已注销。这台电脑上的战绩不受影响"  #: panel_account.py:222（n=0）
SENT_RENAME = "账号展示名已改为 {name}；识别和战绩匹配仍使用游戏里的名字"  #: panel_game_accounts.py:133
SENT_RENAME_GONE = "已恢复使用识别名 {name}"  #: panel_game_accounts.py:131
SENT_VIEW_SAVED = "已保存"  #: panel_account.py:409
SENT_MOVE_NEW = "已把 {label} 记为单独一个账号"  #: panel_game_accounts.py:94
SENT_MOVE_SPLIT = "已把 {name} 拆成单独一个账号"  #: panel_game_accounts.py:97
SENT_MOVE_SAME = "{label} 本来就是单独一个账号，没有改动"  #: panel_game_accounts.py:91
SENT_MOVE_ONTOP = "{label} 本来就在这个账号下，没有改动"  #: panel_game_accounts.py:103
SENT_MOVED = "已把 {label} 并到 {target} 的账号下"  #: panel_game_accounts.py:113
SENT_MERGE_PICK = "没有保存：要并到的账号不存在"  #: panel_game_accounts.py:101
SENT_RENAME_BAD = "没有保存：账号不存在"  #: panel_game_accounts.py:124
SENT_RENAME_LONG = "没有保存：展示名最多 {n} 个字符"  #: panel_game_accounts.py:127

#: 头像颜色九个（`panel_account.AVATAR_COLORS`，`qt_side.COLORS` 同一份）
COLORS = color_options()
#: 段位七档（`panel_account.RANKS`）
RANKS = rank_options()


# ==================== 纯逻辑 ====================

def when(iso):
    """上次备份的时间：今天 18:07 / 昨天 18:07 / 11-30 18:07（`panel_account._when` :110 那份）。"""
    try:
        moment = datetime.fromisoformat(str(iso or ""))
    except (TypeError, ValueError):
        return None
    if moment.date() == date.today():
        return f"今天 {moment:%H:%M}"
    if moment.date() == date.today() - timedelta(days=1):
        return f"昨天 {moment:%H:%M}"
    return f"{moment:%m-%d %H:%M}"


def size_text(n):
    """备份多大（`panel_account._size` :325 那份）。"""
    n = int(n or 0)
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def me_view():
    """侧边栏、这一页都要的「我」（`panel_account.me_view()` :74：没登录是 None）。
    里面 `url_for` 那一支已经自己判了 `has_app_context()`，壳里直接调。"""
    try:
        return panel_account.me_view()
    except Exception:  # noqa: BLE001  没登录 / 读不出 settings：当没登录
        return None


def accounts_rows(conn):
    """游戏账号那一列（`panel_app.game_account_rows()` :330 那份）：`game_accounts.list_accounts`
    的每一份加 `display_name`（`panel_common.display_accounts`，第 112 轮起吃 conn）和
    `last_text` / `name_stats[].last_text`（`panel_common.time_text`）。"""
    rows = panel_common.display_accounts(game_accounts.list_accounts(conn), conn)
    for one in rows:
        one["last_text"] = panel_common.time_text(one.get("last"))
        one["name_stats"] = [{**s, "last_text": panel_common.time_text(s.get("last"))}
                             for s in one.get("name_stats") or []]
    return rows


def backup_line(backup, backup_text=None):
    """`:94` 那一句：备份过是「今天 18:07 · 20 局」，没有是 `BACKUP_NONE`。"""
    if not backup:
        return BACKUP_NONE
    text = backup_text if backup_text is not None else when(backup.get("at"))
    line = f"{text} · {BACKUP_GAMES.format(n=backup.get('matches') or 0)}" if text else \
        BACKUP_GAMES.format(n=backup.get("matches") or 0)
    return line


def sync_status(enabled, at):
    """`:116` 那一行：开着且传过是「上次发送战绩 …」，开着没传过是「等待首次同步」，没开是空。"""
    if not enabled:
        return ""
    text = when(at)
    return SYNC_SENT.format(when=text) if text else SYNC_WAIT


def nick_rule(wait_text):
    """`:31` 昵称那一行：等得到是「30 天只能改一次，12月20日 21:00 以后才能再改」。"""
    return NICK_RULE_WAIT.format(when=wait_text) if wait_text else NICK_RULE


def default_view_options(accounts, current):
    """`:227-233` 那个下拉：最近玩过的 / 各已确认账号 / 全部游戏账号。返回 `[(文字, 值)]`。"""
    out = [(DEFAULT_RECENT, "recent")]
    out += [(one["display_name"], str(one["id"])) for one in accounts if one.get("confirmed")]
    out += [(DEFAULT_ALL, "all")]
    return out


def restore_line(b):
    """恢复列表一行（JS :604-610）：标题「xx（这台电脑）」+ 说明「06-01 12:00 · 20 局 · 1.2 MB · Evo 1.4」。"""
    title = (b.get("label") or RESTORE_DEVICE) + (RESTORE_MINE if b.get("mine") else "")
    at = b.get("at")
    if at:
        try:
            moment = datetime.fromisoformat(str(at).replace("Z", "").split(".")[0])
            stamp = f"{moment:%m-%d} {moment:%H:%M}"
        except ValueError:
            stamp = str(b.get("day") or at)
    else:
        stamp = str(b.get("day") or "")
    matches = "?" if b.get("matches") is None else b.get("matches")
    desc = f"{stamp} · {matches} 局 · {b.get('size_text') or size_text(b.get('size'))}"
    if b.get("version"):
        desc += f" · Evo {b['version']}"
    return {"title": title, "desc": desc, "device": b.get("device") or "", "day": str(b.get("day") or "")}


def del_acct_confirm(name, games, keep_shots):
    """JS :755-758 那个 `confirm(...)`：删谁、几局、截图删不删。"""
    return DEL_ACCT_CONFIRM.format(name=name, games=games, shots="" if keep_shots else DEL_ACCT_SHOTS)


def accounts_for_merge(accounts):
    """合并那两支下拉的选项：源账号 = 全部，目标账号 = 只已确认的（`:247` / `:254`）。"""
    every = [(one["display_name"], one["id"]) for one in accounts]
    targets = [(one["display_name"], one["id"]) for one in accounts if one.get("confirmed")]
    return every, targets


# ==================== 卡片壳 ====================

class Section(_Themed, QFrame):
    """一张 `section.card.settings-card`（`account.html:12` 那种）：标题 + 一列行。
    `qt_theme.py:191` 那条 `QFrame[card="true"]` 管底色和圆角，这里只摆东西。"""

    def __init__(self, title, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAccountCard")
        self.setProperty("card", True)
        self._title = title
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 18, 24, 18)
        box.setSpacing(10)
        self.title = QLabel(title)
        self.title.setObjectName("evoAccountHead")
        #: ⚠ 第 323 轮：`account.html:12/:89/:110` h-acct / h-backup / h-match-sync
        #: `aria-labelledby`——网页读屏念 section 时带那个标题。壳里 title 是 QLabel
        #: （evoAccountHead），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("账户卡标题")
        box.addWidget(self.title)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        box.addLayout(self.body)
        self.apply_theme()

    def title_text(self):
        return self._title

    def set_title(self, title):
        self._title = title or ""
        self.title.setText(self._title)
        return self.title_text()

    def add(self, widget):
        self.body.addWidget(widget)
        return widget

    def add_layout(self, layout):
        self.body.addLayout(layout)
        return layout

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        return self


class Row(_Themed, QFrame):
    """一行 `div.setting`：左边名字 + 至多两行说明，右边动作（`:41-45` 那种）。
    `desc` 传两行就是 `.setting-desc` ×2（退出登录、删除账号那两行下面各跟一行状态）。"""

    def __init__(self, name="", desc="", parent=None, actions=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        self.name = QLabel(name)
        self.name.setObjectName("evoSettingName")
        self.name.setWordWrap(True)
        text.addWidget(self.name)
        self.desc = QLabel(desc)
        self.desc.setObjectName("evoSettingDesc")
        self.desc.setWordWrap(True)
        text.addWidget(self.desc)
        self.status = QLabel("")
        self.status.setObjectName("evoSettingStatus")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        text.addWidget(self.status)
        box.addLayout(text, 1)
        self.actions = QWidget()
        act = QHBoxLayout(self.actions)
        act.setContentsMargins(0, 0, 0, 0)
        act.setSpacing(6)
        if actions is not None:
            act.addWidget(actions)
        box.addWidget(self.actions, 0, Qt.AlignmentFlag.AlignRight)
        self._act = act
        self.apply_theme()

    def add_action(self, widget):
        self._act.addWidget(widget)
        return widget

    def set_name(self, name):
        self.name.setText(name or "")
        return self

    def set_desc(self, desc):
        self.desc.setText(desc or "")
        self.desc.setVisible(bool(desc))
        return self

    def set_status(self, text):
        self.status.setText(text or "")
        #: ⚠ 第 257 轮：`account.html:32/:70/:79/:95/:336/:359/:392/:411` 那 8 个
        #: `acct-status`（`role="status" aria-live="polite"`）——网页读屏自动播报。
        #: 壳里 status 是 QLabel，变文字要 setAccessibleDescription 才播报——同步
        self.status.setAccessibleDescription(text or "")
        self.status.setVisible(bool(text))
        return self

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


# ==================== 左栏三张卡 ====================

class AccountCard(Section):
    """`:12-86`「账户」那张卡。没登录：hero + `:62` 那段 + 两步登录；登录了：hero + 昵称 + 退出 + 注销。

    ⚠ 第 447 轮复查（P2 aria-label 面）：`account.html` 11 条 aria-label 壳侧对账——
    换头像（:16 → :489 face_box AV_ARIA）· 属于哪个游戏账号（:179/:203 → :830 combo）·
    要被合并的源账号（:246 → :1085 source）· 合并到的目标账号（:253 → :1092 target）·
    头像颜色 radiogroup（:294 → AvatarDialog 色块 QButtonGroup）· av-swatch/av-pick
    radio（:296-329 → AvatarDialog 色块/预设顶着）——壳侧 accessibleName 全顶着，
    读屏念名字（aria-label 等价）。
    """

    asked_send = Signal(str)          # 发验证码（第一步）
    asked_login = Signal(str, str)    # (email, code) 第二步
    asked_logout = Signal()           # :45 退出登录
    asked_delete_acct = Signal()      # :52 注销账户…
    asked_mail = Signal()             # :22 换邮箱…
    asked_avatar = Signal()           # :16 换头像
    asked_nick = Signal(str)          # :36 保存（改了才发，页面那侧先弹确认）

    def __init__(self, parent=None):
        Section.__init__(self, "账户", parent)
        self._mode = None
        self._nick_now = ""
        # hero（`:15-24` / `:55-59`）
        hero = QHBoxLayout()
        hero.setContentsMargins(0, 0, 0, 0)
        hero.setSpacing(10)
        self.face_box = QPushButton()
        self.face_box.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.face_box.setProperty("_evo_hand_cursor", True)
        self.face_box.setCursor(Qt.CursorShape.PointingHandCursor)
        self.face_box.setAccessibleName(AV_ARIA)
        #: ⚠ 第 242 轮：`account.html:16` `aria-haspopup="dialog"`——网页 av-open
        #: 读屏念「会弹出对话框」。壳里 clicked→asked_avatar 对偶**弹出**，但
        #: haspopup 是**读屏态**——补 accessibleDescription
        #: ⚠ 第 341 轮复查：`account.html:16` av-open `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出对话框」。壳里 face_box 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.face_box.setAccessibleDescription("会弹出对话框")
        self.face_box.clicked.connect(self.asked_avatar.emit)
        self.face = Avatar(self.face_box, None, size="lg")  # 定死尺寸盖在按钮上（按钮自己不给 layout）
        hero.addWidget(self.face_box, 0, Qt.AlignmentFlag.AlignTop)
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(2)
        self.who = QLabel(HERO_GUEST)
        self.who.setObjectName("evoAcctName")
        self.who.setWordWrap(True)
        mid.addWidget(self.who)
        mail_row = QHBoxLayout()
        mail_row.setContentsMargins(0, 0, 0, 0)
        mail_row.setSpacing(6)
        self.mail = QLabel("")
        self.mail.setObjectName("evoAcctMail")
        self.mail.setWordWrap(True)
        mail_row.addWidget(self.mail, 1)
        self.mail_btn = QPushButton(MAIL_CHANGE)
        self.mail_btn.setObjectName("evoBtnText")
        self.mail_btn.setFlat(True)
        self.mail_btn.clicked.connect(self.asked_mail.emit)
        self.mail_btn.setVisible(False)
        mail_row.addWidget(self.mail_btn, 0, Qt.AlignmentFlag.AlignTop)
        mid.addLayout(mail_row)
        hero.addLayout(mid, 1)
        self.add_layout(hero)
        # :62 那段（只在没登录时出）
        self.intro = QLabel(INTRO)
        self.intro.setObjectName("evoAcctIntro")
        self.intro.setWordWrap(True)
        self.add(self.intro)
        # 登录两步（`:64-84`）
        self.login = LoginForm(self)
        self.login.asked_send.connect(self.asked_send.emit)
        self.login.asked_login.connect(self.asked_login.emit)
        self.add(self.login)
        # 昵称（`:27-38`）
        nick = Row("昵称", NICK_RULE, self)
        self.nick_row = nick
        input_box = QHBoxLayout()
        input_box.setContentsMargins(0, 0, 0, 0)
        input_box.setSpacing(6)
        self.nick = QLineEdit()
        self.nick.setObjectName("evoAcctNick")
        self.nick.setMaxLength(NICK_MAX)
        self.nick.textChanged.connect(self._nick_changed)
        input_box.addWidget(self.nick, 1)
        self.nick_save = QPushButton(NICK_SAVE)
        self.nick_save.setEnabled(False)
        self.nick_save.clicked.connect(lambda: self.asked_nick.emit(self.nick.text().strip()))
        input_box.addWidget(self.nick_save)
        nick.add_action(_plain(input_box))
        self.add(nick)
        # 退出登录（`:39-46`）
        out = Row(LOGOUT_NAME, LOGOUT_DESC, self, actions=QPushButton(LOGOUT_BTN))
        out.actions.findChild(QPushButton).clicked.connect(self.asked_logout.emit)
        self.logout_row = out
        self.add(out)
        # 注销账户（`:47-53`）
        kill = Row(ACCT_DELETE_NAME, ACCT_DELETE_DESC, self,
                   actions=QPushButton(ACCT_DELETE_BTN))
        kill.actions.findChild(QPushButton).clicked.connect(self.asked_delete_acct.emit)
        #: ⚠ 第 282 轮：`account.html:52` delete-open `aria-haspopup="dialog"`——
        #: 网页读屏念「弹出菜单」。壳里 delete 是 Row actions=QPushButton，
        #: 补 accessibleDescription 报弹出态
        kill.actions.findChild(QPushButton).setAccessibleDescription("弹出注销账户对话框")
        self.kill_row = kill
        self.add(kill)
        self.apply_theme()

    def _nick_changed(self, text=""):
        """改了、且不是原样，保存才亮（JS :520）。"""
        clean = " ".join((text or "").split())
        self.nick_save.setEnabled(bool(clean) and clean != " ".join(self._nick_now.split()))
        return self.nick_save.isEnabled()

    def set_nick_now(self, value):
        self._nick_now = value or ""
        return self._nick_now

    def set_me(self, me):
        """`set_data` 那一支：me 是 None 就整张卡换回没登录那一套。"""
        me = me or None
        signed_in = me is not None
        self._mode = "in" if signed_in else "out"
        if signed_in:
            self.face.deleteLater()
            self.face = Avatar(self.face_box, me, size="lg")
            self.face_box.resize(self.face_box.size())  # 定死尺寸那颗换掉后自己重摆
            self.who.setText(me.get("nickname") or "玩家")
            self.mail.setText(me.get("masked") or "")
            self.mail_btn.setVisible(True)
            self.nick.setText(me.get("nickname") or "")
            self.nick.setReadOnly(False)
        else:
            self.face.deleteLater()
            self.face = Avatar(self.face_box, None, size="lg")
            self.who.setText(HERO_GUEST)
            self.mail.setText("")
            self.mail_btn.setVisible(False)
        self.intro.setVisible(not signed_in)
        self.login.setVisible(not signed_in)
        for widget in (self.nick_row, self.logout_row, self.kill_row):
            widget.setVisible(signed_in)
        return self._mode

    def nick_waiting(self, wait_text):
        """`:31` + `:35`：还没到时间时输入框 disabled、说明写哪天能再改。"""
        rule = nick_rule(wait_text)
        self.nick_row.set_desc(rule)
        self.nick.setEnabled(not wait_text)
        self.nick_save.setVisible(not wait_text)
        return rule

    def show_code(self, email):
        """`:482-487`：发出去了 → 邮箱那半收起、验证码那半展开。"""
        return self.login.show_code(email)

    def show_mail(self):
        return self.login.show_mail()

    def login_mode(self):
        return self._mode


class LoginForm(_Themed, QFrame):
    """`:64-84` 登录两步：填邮箱发验证码 → 填验证码登录。壳里是一个控件两半（网页是两个 form）。"""

    asked_send = Signal(str)
    asked_login = Signal(str, str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        # —— 邮箱那一半（`:64-71`）——
        self.mail_half = QWidget()
        half = QVBoxLayout(self.mail_half)
        half.setContentsMargins(0, 0, 0, 0)
        half.setSpacing(4)
        name = QLabel(EMAIL_NAME)
        name.setObjectName("evoSettingName")
        half.addWidget(name)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.email = QLineEdit()
        self.email.setObjectName("evoAcctEmail")
        self.email.setPlaceholderText(EMAIL_PLACE)
        self.email.setInputMethodHints(Qt.InputMethodHint.ImhEmailCharactersOnly)
        self.email.setAccessibleName(EMAIL_NAME)
        row.addWidget(self.email, 1)
        self.send_btn = QPushButton(SEND_CODE)
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.send_btn)
        half.addLayout(row)
        self.hint = QLabel(EMAIL_HINT)
        self.hint.setObjectName("evoSettingDesc")
        self.hint.setWordWrap(True)
        half.addWidget(self.hint)
        box.addWidget(self.mail_half)
        # —— 验证码那一半（`:72-84`）——
        self.code_half = QWidget()
        code = QVBoxLayout(self.code_half)
        code.setContentsMargins(0, 0, 0, 0)
        code.setSpacing(4)
        name2 = QLabel(CODE_NAME)
        name2.setObjectName("evoSettingName")
        code.addWidget(name2)
        self.sent = QLabel("")
        self.sent.setObjectName("evoSettingDesc")
        self.sent.setWordWrap(True)
        code.addWidget(self.sent)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        self.code = QLineEdit()
        self.code.setObjectName("evoAcctCode")
        self.code.setMaxLength(6)
        self.code.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly)
        self.code.setAccessibleName(CODE_NAME)
        #: ⚠ 第 319 轮：`account.html:76` acct-code `aria-describedby="acct-code-hint"`
        #: ——网页读屏念验证码输入框时带那句说明。壳里 sent 是 QLabel（发送状态），
        #: 补 code accessibleDescription（describedby 等价，225-228 已收，这条是复查）
        self.code.setAccessibleDescription("验证码")
        row2.addWidget(self.code, 1)
        self.login_btn = QPushButton(LOGIN_BTN)
        self.login_btn.clicked.connect(self._login)
        row2.addWidget(self.login_btn)
        code.addLayout(row2)
        self.code_status = QLabel("")
        self.code_status.setObjectName("evoSettingDesc")
        self.code_status.setWordWrap(True)
        code.addWidget(self.code_status)
        links = QHBoxLayout()
        links.setContentsMargins(0, 0, 0, 0)
        self.resend = QPushButton(RESEND)
        self.resend.setObjectName("evoBtnText")
        self.resend.setFlat(True)
        self.resend.setEnabled(False)
        links.addWidget(self.resend)
        self.back = QPushButton(CODE_BACK)
        self.back.setObjectName("evoBtnText")
        self.back.setFlat(True)
        self.back.clicked.connect(self.show_mail)
        links.addWidget(self.back)
        links.addStretch(1)
        code.addLayout(links)
        box.addWidget(self.code_half)
        self.code_half.setVisible(False)
        self._email = ""
        self.apply_theme()

    def _send(self):
        self.asked_send.emit(self.email.text().strip())

    def _login(self):
        self.asked_login.emit(self._email, self.code.text().strip())

    def show_code(self, email):
        """`:482-487`：发出去了 → 换到验证码那一半。"""
        self._email = email or ""
        self.sent.setText(CODE_SENT.format(email=email))
        self.mail_half.setVisible(False)
        self.code_half.setVisible(True)
        self.code.setFocus()
        return self.sent.text()

    def show_mail(self):
        """`:493-498` 换个邮箱：回到邮箱那一半、状态那句写回去。"""
        self.code.clear()
        self.hint.setText(EMAIL_HINT)
        self.code_half.setVisible(False)
        self.mail_half.setVisible(True)
        return self.mail_half.isVisible()

    def apply_theme(self):
        colors = self.colors()
        for label in (self.hint, self.sent, self.code_status):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class BackupCard(Section):
    """`:88-106`「云备份」：上次备份 + 立即备份、从云端恢复。"""

    asked_backup = Signal()
    asked_restore = Signal()

    def __init__(self, parent=None):
        Section.__init__(self, BACKUP_TITLE, parent)
        self.last_row = Row(BACKUP_NAME, BACKUP_NONE, self, actions=QPushButton(BACKUP_BTN))
        self.last_row.actions.findChild(QPushButton).clicked.connect(self.asked_backup.emit)
        self.add(self.last_row)
        self.restore_row = Row(RESTORE_NAME, RESTORE_DESC, self, actions=QPushButton(RESTORE_BTN))
        #: ⚠ 第 282 轮：`account.html:104` restore-open `aria-haspopup="dialog"`
        self.restore_row.actions.findChild(QPushButton).setAccessibleDescription("弹出从云端恢复对话框")
        self.restore_row.actions.findChild(QPushButton).clicked.connect(self.asked_restore.emit)
        self.add(self.restore_row)

    def set_backup(self, backup, backup_text=None):
        self.last_row.set_desc(backup_line(backup, backup_text))
        return self.last_row.desc.text()


class SyncCard(Section):
    """`:109-121`「手机战绩同步」一行。"""

    asked_sync = Signal(bool)

    def __init__(self, parent=None):
        Section.__init__(self, SYNC_TITLE, parent)
        self.toggle_btn = QPushButton(SYNC_START)
        self.toggle_btn.setCheckable(False)
        self.toggle_btn.clicked.connect(self._clicked)
        self.row = Row(SYNC_NAME, SYNC_DESC, self, actions=self.toggle_btn)
        self.add(self.row)
        self._on = False

    def _clicked(self):
        self.asked_sync.emit(not self._on)

    def set_state(self, enabled, at):
        self._on = bool(enabled)
        self.row.set_status(sync_status(enabled, at))
        self.toggle_btn.setText(SYNC_PAUSE if self._on else SYNC_START)
        self.toggle_btn.setAccessibleName(SYNC_NAME)
        return self.toggle_btn.text()


def _plain(layout):
    """把一个小 layout 装进一个 QWidget（Row 的动作只收控件）。"""
    widget = QWidget()
    widget.setLayout(layout)
    return widget


# ==================== 右栏：游戏账号 ====================

class NameMoveRow(_Themed, QFrame):
    """`:167-212` 一个名字 / 一个待确认账号「属于」哪一支：下拉 + 确定。
    值是账号编号（字符串）或 `new`（单独一个账号，`:183`）。"""

    asked_move = Signal(int, str, str)  # (source_id, name, 账号编号或 "new")

    def __init__(self, source_id, name, desc="", accounts=None, selected=None, parent=None, pending=False):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self._source_id = source_id
        self._name = name
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        self.who = QLabel(name)
        self.who.setObjectName("evoSettingName")
        self.who.setWordWrap(True)
        text.addWidget(self.who)
        self.desc = QLabel(desc)
        self.desc.setObjectName("evoSettingDesc")
        self.desc.setWordWrap(True)
        self.desc.setVisible(bool(desc))
        text.addWidget(self.desc)
        box.addLayout(text, 1)
        act = QHBoxLayout()
        act.setContentsMargins(0, 0, 0, 0)
        act.setSpacing(6)
        label = QLabel(BELONGS)
        label.setObjectName("evoAccountLabel")
        act.addWidget(label)
        self.combo = QComboBox()
        self.combo.setAccessibleName(f"{name} 属于哪个游戏账号")  # :179 aria-label
        self.set_accounts(accounts or [], selected)
        act.addWidget(self.combo)
        ok = QPushButton(MOVE_OK)
        ok.clicked.connect(self._picked)
        act.addWidget(ok)
        box.addLayout(act)  # 右对齐靠 text 那一支 stretch 1（addLayout 不收 alignment）
        self.set_pending(pending)
        self.apply_theme()

    def set_accounts(self, accounts, selected=None):
        """`:180-184`：已确认的账号各一项 + 「单独一个账号」。`selected` 是当前归属。"""
        self.combo.clear()
        for one in accounts:
            if one.get("confirmed"):
                self.combo.addItem(one["display_name"], str(one["id"]))
        self.combo.addItem(MOVE_NEW, "new")
        if selected is not None:
            index = self.combo.findData(str(selected))
            self.combo.setCurrentIndex(max(0, index))
        return self.combo.count()

    def set_pending(self, on):
        """`:190-212` 待确认那一支：说明那句 + 默认选「单独一个账号」。"""
        self._pending = bool(on)
        if on:
            index = self.combo.findData("new")
            self.combo.setCurrentIndex(max(0, index))
        return self._pending

    def _picked(self):
        self.asked_move.emit(self._source_id, self._name, self.combo.currentData())

    def apply_theme(self):
        colors = self.colors()
        self.who.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class DisplayRow(_Themed, QFrame):
    """`:152-165` 展示名一行：填好按回车或点别处就保存（网页是 autosave，没有保存按钮）。"""

    asked_rename = Signal(int, str)

    def __init__(self, account_id, name, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self._account_id = account_id
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.name = QLabel(DISPLAY_NAME)
        self.name.setObjectName("evoSettingName")
        box.addWidget(self.name)
        self.desc = QLabel(DISPLAY_DESC)
        self.desc.setObjectName("evoSettingDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.edit = QLineEdit(name or "")
        self.edit.setObjectName("evoAcctDisplay")
        self.edit.setMaxLength(DISPLAY_MAX)
        self.edit.setPlaceholderText(name or "")
        self.edit.setAccessibleName(DISPLAY_NAME)
        self.edit.returnPressed.connect(self._save)
        self.edit.editingFinished.connect(self._save)
        row.addWidget(self.edit, 1)
        box.addLayout(row)
        self.apply_theme()

    def _save(self):
        self.asked_rename.emit(self._account_id, self.edit.text())

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class AccountBlock(_Themed, QFrame):
    """`:139-216` 一个游戏账号一块：标题（展示名 + 待确认 + 平台标签）、几局、名字，
    收在「改展示名、合并或拆开…」/「属于哪个游戏账号…」里（网页是 `<details>`，
    待确认的默认展开）。"""

    asked_rename = Signal(int, str)
    asked_move = Signal(int, str, str)

    def __init__(self, account_row, accounts=None, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAccountBlock")
        self._row = account_row
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 4, 0, 4)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.title = QLabel(account_row.get("display_name") or "")
        self.title.setObjectName("evoAccountTitle")
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        self.review = QLabel(TAG_REVIEW)
        self.review.setObjectName("evoTagReview")
        self.review.setVisible(not account_row.get("confirmed"))
        head.addWidget(self.review, 0, Qt.AlignmentFlag.AlignTop)
        self.tags = []
        for ident in account_row.get("identities") or []:
            tag = QLabel(f"{ident.get('label', '')} · {ident.get('short', '')}")
            tag.setObjectName("evoTagPlatform")
            head.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
            self.tags.append(tag)
        box.addLayout(head)
        packs = account_row.get("packs") or 0
        line = GAMES_LINE.format(games=account_row.get("games") or 0, last=account_row.get("last_text") or "—")
        if packs:
            line = f"{GAMES_PACKS.format(n=packs)} · {line}"
        self.line = QLabel(line)
        self.line.setObjectName("evoSettingDesc")
        box.addWidget(self.line)
        names = account_row.get("names") or []
        self.names = QLabel(GAMES_NAMES.format(names="、".join(names)) if names else "")
        self.names.setObjectName("evoSettingDesc")
        self.names.setWordWrap(True)
        self.names.setVisible(bool(names))
        box.addWidget(self.names)
        # `<details>`（`:148`）：点标题那行展开 / 收起
        self.summary = QPushButton(MANAGE_PENDING if not account_row.get("confirmed") else MANAGE_DONE)
        self.summary.setObjectName("evoAccountSummary")
        self.summary.setFlat(True)
        self.summary.setCheckable(True)
        self.summary.setChecked(bool(not account_row.get("confirmed")))  # 待确认的展开着
        self.summary.clicked.connect(self._toggled)
        box.addWidget(self.summary)
        self.manage = QWidget()
        manage = QVBoxLayout(self.manage)
        manage.setContentsMargins(0, 4, 0, 0)
        manage.setSpacing(8)
        self.manage_box = manage
        self.set_row(account_row, accounts)
        box.addWidget(self.manage)
        self.manage.setVisible(self.summary.isChecked())
        self.apply_theme()

    def _toggled(self):
        self.manage.setVisible(self.summary.isChecked())
        return self.manage.isVisible()

    def set_row(self, account_row, accounts=None):
        """填一块（`set_data` 那一支会重建 manage 那一半）。"""
        self._row = account_row
        accounts = accounts if accounts is not None else []
        self.title.setText(account_row.get("display_name") or "")
        self.review.setVisible(not account_row.get("confirmed"))
        while self.manage_box.count():
            item = self.manage_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if account_row.get("confirmed"):
            self.summary.setText(MANAGE_DONE)
            self.manage_box.addWidget(DisplayRow(account_row["id"], account_row.get("display_name") or "", self.manage))
            for one in account_row.get("name_stats") or []:
                row = NameMoveRow(account_row["id"], one.get("name") or "",
                                  NAME_LINE.format(games=one.get("games") or 0, last=one.get("last_text") or "—"),
                                  accounts, selected=account_row["id"], parent=self.manage)
                self.manage_box.addWidget(row)
        else:
            self.summary.setText(MANAGE_PENDING)
            row = NameMoveRow(account_row["id"], account_row.get("name") or "", PENDING_DESC,
                              accounts, selected="new", parent=self.manage, pending=True)
            self.manage_box.addWidget(row)
        return self._row

    def moves(self):
        return self.manage.findChildren(NameMoveRow)

    def display_row(self):
        return self.manage.findChild(DisplayRow)

    def is_open(self):
        return self.summary.isChecked()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: bold;")
        self.line.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.names.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.summary.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.review.setStyleSheet(f"color: {colors['warn_text'] if 'warn_text' in colors else colors['muted']};"
                                  f" font-size: 10px;")
        for tag in self.tags:
            tag.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self


class DefaultViewRow(_Themed, QFrame):
    """`:220-235`「打开 Evo 时先看」（两个账号以上才有）：下拉改了就存。"""

    picked_view = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self.name = QLabel(DEFAULT_VIEW_NAME)
        self.name.setObjectName("evoSettingName")
        box.addWidget(self.name, 1)
        self.combo = QComboBox()
        self.combo.setAccessibleName(DEFAULT_VIEW_NAME)
        self.combo.currentIndexChanged.connect(self._changed)
        box.addWidget(self.combo)
        self.apply_theme()

    def set_options(self, options, current="recent"):
        self.combo.blockSignals(True)
        self.combo.clear()
        for label, value in options:
            self.combo.addItem(label, value)
        index = self.combo.findData(str(current))
        self.combo.setCurrentIndex(max(0, index))
        self.combo.blockSignals(False)
        return self.combo.count()

    def _changed(self, _index):
        self.picked_view.emit(str(self.combo.currentData()))
        return self.combo.currentData()


class MergeRow(_Themed, QFrame):
    """`:237-260`「合并两个游戏账号」：源账号、目标账号各一个下拉 + 合并。
    确认框在页面那侧（`asked_merge` → `AccountPage._confirm_merge`，铁律 4）。"""

    asked_merge = Signal(object, object)  # (source_id, target_id)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.name = QLabel(MERGE_NAME)
        self.name.setObjectName("evoSettingName")
        self.name.setAccessibleName(MERGE_NAME)
        box.addWidget(self.name)
        self.desc = QLabel(MERGE_DESC)
        self.desc.setObjectName("evoSettingDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.source = QComboBox()
        self.source.setAccessibleName("要被合并的源账号")  # :245
        self.source.currentIndexChanged.connect(self._changed)
        row.addWidget(self.source, 1)
        label = QLabel(MERGE_INTO)
        label.setObjectName("evoAccountLabel")
        row.addWidget(label)
        self.target = QComboBox()
        self.target.setAccessibleName("合并到的目标账号")  # :252
        self.target.currentIndexChanged.connect(self._changed)
        row.addWidget(self.target, 1)
        self.btn = QPushButton(MERGE_BTN)
        self.btn.setEnabled(False)
        self.btn.clicked.connect(self._merge)
        row.addWidget(self.btn)
        box.addLayout(row)
        self.apply_theme()

    def set_accounts(self, accounts):
        """`:247` / `:254`：源账号 = 全部，目标账号 = 只已确认的。"""
        every, targets = accounts_for_merge(accounts)
        for combo, options in ((self.source, every), (self.target, targets)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("", None)
            for label, value in options:
                combo.addItem(label, value)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self._changed()
        return (self.source.count(), self.target.count())

    def _changed(self):
        both = self.source.currentData() not in (None, "") and self.target.currentData() not in (None, "")
        self.btn.setEnabled(bool(both))
        return self.btn.isEnabled()

    def _merge(self):
        self.asked_merge.emit(self.source.currentData(), self.target.currentData())

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class DeleteAccountRow(_Themed, QFrame):
    """`:262-277`「删除一个游戏账号」：选一个、删除才亮，确认框写清楚删谁、几局。"""

    asked_delete = Signal(object)  # account_id

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.name = QLabel(DEL_ACCT_NAME)
        self.name.setObjectName("evoSettingName")
        self.name.setAccessibleName(DEL_ACCT_NAME)
        box.addWidget(self.name)
        self.desc = QLabel(DEL_ACCT_DESC)
        self.desc.setObjectName("evoSettingDesc")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setAccessibleName(DEL_ACCT_NAME)
        self.combo.currentIndexChanged.connect(self._changed)
        row.addWidget(self.combo, 1)
        self.btn = QPushButton(DEL_ACCT_BTN)
        self.btn.setEnabled(False)
        self.btn.clicked.connect(self._delete)
        row.addWidget(self.btn)
        box.addLayout(row)
        self.apply_theme()

    def set_accounts(self, accounts):
        self.combo.clear()
        self.combo.addItem(DEL_ACCT_SELECT, "")
        for one in accounts:
            self.combo.addItem(DEL_ACCT_OPTION.format(name=one["display_name"], games=one.get("games") or 0),
                               one["id"])
        self.combo.setCurrentIndex(0)
        self._changed()
        return self.combo.count()

    def _changed(self):
        self.btn.setEnabled(self.combo.currentData() not in (None, ""))
        return self.btn.isEnabled()

    def _delete(self):
        self.asked_delete.emit(self.combo.currentData())

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class GamesCard(Section):
    """`:132-280`「游戏账号」那张卡：空态一句话、每个账号一块、（两个以上）先看 / 合并 / 删除。"""

    asked_rename = Signal(int, str)
    asked_move = Signal(int, str, str)
    asked_merge = Signal(object, object)
    asked_delete_acct = Signal(object)
    picked_view = Signal(str)

    def __init__(self, parent=None):
        Section.__init__(self, GAMES_TITLE, parent)
        self.intro = QLabel(GAMES_NONE)
        self.intro.setObjectName("evoSettingDesc")
        self.intro.setWordWrap(True)
        self.add(self.intro)
        self.blocks_box = QVBoxLayout()
        self.blocks_box.setContentsMargins(0, 0, 0, 0)
        self.blocks_box.setSpacing(8)
        self.add_layout(self.blocks_box)
        self.view_row = DefaultViewRow(self)
        self.view_row.picked_view.connect(self.picked_view.emit)
        self.view_row.setVisible(False)
        self.add(self.view_row)
        self.merge_row = MergeRow(self)
        self.merge_row.asked_merge.connect(self.asked_merge.emit)
        self.merge_row.setVisible(False)
        self.add(self.merge_row)
        self.delete_row = DeleteAccountRow(self)
        self.delete_row.asked_delete.connect(self.asked_delete_acct.emit)
        self.delete_row.setVisible(False)
        self.add(self.delete_row)
        self._blocks = []

    def blocks(self):
        return list(self._blocks)

    def block(self, account_id):
        return next((one for one in self._blocks if one._row.get("id") == account_id), None)

    def set_data(self, accounts):
        accounts = list(accounts or [])
        while self.blocks_box.count():
            item = self.blocks_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._blocks = []
        for one in accounts:
            block = AccountBlock(one, accounts, self)
            block.asked_rename.connect(self.asked_rename.emit)
            block.asked_move.connect(self.asked_move.emit)
            self.blocks_box.addWidget(block)
            self._blocks.append(block)
        many = len(accounts) >= 2  # `:218`：两个以上才有那三行
        self.intro.setText(GAMES_INTRO if accounts else GAMES_NONE)
        for widget, on in ((self.view_row, many), (self.merge_row, many), (self.delete_row, many)):
            widget.setVisible(on)
        if many:
            self.merge_row.set_accounts(accounts)
            self.delete_row.set_accounts(accounts)
        return len(self._blocks)

    def set_view_choice(self, options, current):
        return self.view_row.set_options(options, current)


# ==================== 三个弹窗 ====================

class _RestoreModel(QAbstractTableModel):
    """恢复列表（`:409` 那个 `restore-list`）：一行一份备份，选中打点。"""

    def __init__(self, parent=None):
        QAbstractTableModel.__init__(self, parent)
        self.rows = []

    def rowCount(self, parent=None):  # noqa: N802
        return len(self.rows)

    def columnCount(self, parent=None):  # noqa: N802
        return 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        # ⚠ PySide6 按位置调 `data(index, role)` —— 参数名反过来就全错（第 9 类那个坑的亲戚）
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.rows[index.row()] if index is not None and 0 <= index.row() < len(self.rows) else {}
        return None

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows or [])
        self.endResetModel()
        return len(self.rows)


class _RestoreDelegate(QStyledItemDelegate):
    """一行两行字 + 左边一个圆点（网页那个 `<input type="radio">`，JS :594-617）。
    颜色从 delegate 的宿主（`RestoreDialog`，一个 `_Themed`）那里拿。"""

    def __init__(self, owner=None, parent=None):
        QStyledItemDelegate.__init__(self, parent)
        self._owner = owner

    def sizeHint(self, option, index):  # noqa: N802
        from PySide6.QtCore import QSize
        return QSize(max(option.sizeHint.width(), 320), 44)

    def paint(self, painter, option, index, widget=None):  # noqa: N802
        from PySide6.QtCore import QRectF
        owner = self._owner
        colors = owner.colors() if hasattr(owner, "colors") else {}
        painter.save()
        rect = option.rect.adjusted(6, 4, -6, -4)
        text = QColor(colors.get("text") or "#ECEEF2")
        muted = QColor(colors.get("muted") or "#9AA3B2")
        accent = QColor(colors.get("accent") or "#E8B34B")
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.get("inset") or "#0D0F13"))
            painter.drawRoundedRect(rect, 4, 4)
        dot = QRectF(rect.left() + 4, rect.center().y() - 5, 10, 10)
        painter.setPen(accent)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(dot)
        row = index.data(Qt.ItemDataRole.DisplayRole) or {}
        title = rect.adjusted(22, 2, 0, 0)
        painter.setPen(text)
        painter.drawText(title.adjusted(0, 0, 0, -16),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), row.get("title", ""))
        painter.setPen(muted)
        painter.drawText(title.adjusted(0, 16, 0, 0),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), row.get("desc", ""))
        painter.restore()


class RestoreDialog(_Themed, QFrame):
    """`:401-417`「从云端恢复」：列出每台电脑的备份，选一份，「合并进来」或「整份换成这份」。

    ⚠ 不 `exec()`（铁律 4：模态框卡住 `qt_dead`）——页面 `show()` 它；
    列表是 `QTableView` + delegate；两个按钮 `asked_restore` 发信号到页面那侧。"""

    asked_backups = Signal()
    asked_restore = Signal(str, str, str)  # (device, day, way)

    DIALOG_WIDTH = 520  # `_Themed`：网页 `.dialog` 那一档

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRestoreDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        self.title = QLabel(RESTORE_TITLE)
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 359 轮复查：`account.html:404` h-restore tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        ways = QVBoxLayout()
        ways.setContentsMargins(0, 0, 0, 0)
        ways.setSpacing(2)
        self.way_merge = QLabel("")
        self.way_merge.setWordWrap(True)
        self.way_replace = QLabel("")
        self.way_replace.setWordWrap(True)
        ways.addWidget(self.way_merge)
        ways.addWidget(self.way_replace)
        box.addLayout(ways)
        self.note = QLabel(RESTORE_NOTE)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.table = QTableView()
        self.table.setObjectName("evoRestoreTable")
        self.table.setModel(_RestoreModel(self.table))
        self.table.setItemDelegate(_RestoreDelegate(self.table))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setVisible(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setFixedHeight(180)
        box.addWidget(self.table)
        self.status = QLabel(RESTORE_STATUS)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        cancel = QPushButton(DLG_CANCEL)
        cancel.clicked.connect(self.close)
        actions.addWidget(cancel)
        actions.addStretch(1)
        self.replace_btn = QPushButton(RESTORE_REPLACE)
        self.replace_btn.setEnabled(False)
        self.replace_btn.clicked.connect(lambda: self._go("replace"))
        actions.addWidget(self.replace_btn)
        self.merge_btn = QPushButton(RESTORE_MERGE)
        self.merge_btn.setEnabled(False)
        self.merge_btn.clicked.connect(lambda: self._go("merge"))
        actions.addWidget(self.merge_btn)
        box.addLayout(actions)
        self.apply_theme()

    def _go(self, way):
        row = self.picked()
        if row:
            self.asked_restore.emit(row.get("device", ""), row.get("day", ""), way)

    def picked(self):
        rows = self.table.model().rows
        index = self.table.currentIndex()
        if index.isValid() and index.row() < len(rows):
            return rows[index.row()]
        return rows[0] if rows else None

    def ready(self, on):
        """JS :580：选了才亮那两颗。"""
        self.replace_btn.setEnabled(bool(on))
        self.merge_btn.setEnabled(bool(on))
        return bool(on)

    def set_backups(self, items):
        """JS :587-618：拿到列表 → 填表、选第一份、状态那句。"""
        lines = [restore_line(one) for one in items or []]
        self.table.model().set_rows(lines)
        if lines:
            self.table.setCurrentIndex(self.table.model().index(0, 0))
            self.status.setText(RESTORE_PICKED)
            self.ready(True)
        else:
            self.status.setText(RESTORE_EMPTY)
            self.ready(False)
        return len(lines)

    def say(self, text):
        self.status.setText(text or "")
        return self.status.text()

    def set_totals(self, total):
        """`:405-406` 那两句里的 `{{ total }}`。"""
        self.way_merge.setText(RESTORE_WAY_MERGE.format(total=total))
        self.way_replace.setText(RESTORE_WAY_REPLACE.format(total=total))
        return self.way_merge.text()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        for label in (self.way_merge, self.way_replace, self.note, self.status):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class EmailDialog(_Themed, QFrame):
    """`:345-364`「换邮箱」：填新邮箱 → 收验证码 → 确定。两颗动作都发信号到页面那侧。"""

    asked_code = Signal(str)    # 发验证码
    asked_change = Signal(str, str)  # (email, code)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoEmailDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        self.title = QLabel(EMAIL_TITLE)
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 359 轮复查：`account.html:348` h-email tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.desc = QLabel("")
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        self.new_name = QLabel(NEW_EMAIL_NAME)
        self.new_name.setObjectName("evoSettingName")
        box.addWidget(self.new_name)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.email = QLineEdit()
        self.email.setObjectName("evoNewEmail")
        self.email.setPlaceholderText(EMAIL_PLACE)
        self.email.setInputMethodHints(Qt.InputMethodHint.ImhEmailCharactersOnly)
        self.email.setAccessibleName(NEW_EMAIL_NAME)
        self.email.textChanged.connect(self._changed)
        row.addWidget(self.email, 1)
        self.send_btn = QPushButton(SEND_CODE)
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.send_btn)
        box.addLayout(row)
        self.code_row = QWidget()
        code = QVBoxLayout(self.code_row)
        code.setContentsMargins(0, 0, 0, 0)
        code.setSpacing(4)
        self.code_name = QLabel(NEW_CODE_NAME)
        self.code_name.setObjectName("evoSettingName")
        code.addWidget(self.code_name)
        self.code = QLineEdit()
        self.code.setObjectName("evoNewCode")
        self.code.setMaxLength(6)
        self.code.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly)
        self.code.setAccessibleName(NEW_CODE_NAME)
        self.code.textChanged.connect(self._changed)
        code.addWidget(self.code)
        self.code_row.setVisible(False)
        box.addWidget(self.code_row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        cancel = QPushButton(DLG_CANCEL)
        cancel.clicked.connect(self.close)
        actions.addWidget(cancel)
        actions.addStretch(1)
        self.ok = QPushButton(DLG_OK)
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self._confirm)
        actions.addWidget(self.ok)
        box.addLayout(actions)
        self._code_sent = False
        self.apply_theme()

    def _changed(self):
        self.ok.setEnabled(bool(self.email.text().strip()) and self.code_row.isVisible()
                           and bool(self.code.text().strip()))
        return self.ok.isEnabled()

    def _send(self):
        self.asked_code.emit(self.email.text().strip())

    def _confirm(self):
        self.asked_change.emit(self.email.text().strip(), self.code.text().strip())

    def show_code(self, on=True):
        """JS :654-660：验证码发出去了 → 露出验证码那一行。"""
        self._code_sent = bool(on)
        self.code_row.setVisible(bool(on))
        self.code_name.setVisible(bool(on))
        return self.code_row.isVisible()

    def set_me(self, me):
        self.desc.setText(EMAIL_NOW.format(masked=(me or {}).get("masked") or ""))
        return self.desc.text()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        self.new_name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.code_name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class AccountDeleteDialog(_Themed, QFrame):
    """`:378-397`「注销账户？」：四项一行一条 + 注销。动作发信号到页面那侧。"""

    asked_delete = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAcctDeleteDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        self.title = QLabel(ACCT_DEL_TITLE)
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 360 轮复查：`account.html:381` h-delete tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.lead = QLabel(ACCT_DEL_LEAD)
        box.addWidget(self.lead)
        self.items = []
        for text in ACCT_DEL_ITEMS:
            label = QLabel("· " + text)
            label.setWordWrap(True)
            label.setObjectName("evoAcctDeleteItem")
            box.addWidget(label)
            self.items.append(label)
        self.foot = QLabel(ACCT_DEL_FOOT)
        self.foot.setWordWrap(True)
        box.addWidget(self.foot)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        cancel = QPushButton(DLG_CANCEL)
        cancel.clicked.connect(self.close)
        actions.addWidget(cancel)
        actions.addStretch(1)
        self.ok = QPushButton(ACCT_DEL_OK)
        self.ok.clicked.connect(self._go)
        actions.addWidget(self.ok)
        box.addLayout(actions)
        self.apply_theme()

    def _go(self):
        self.asked_delete.emit()

    def set_me(self, me):
        """`:385` 那句里的 `{{ me.masked }}`。"""
        masked = (me or {}).get("masked") or ""
        self.items[0].setText("· " + ACCT_DEL_ITEMS[0].format(masked=masked))
        return self.items[0].text()

    def say(self, text):
        self.status.setText(text or "")
        return self.status.text()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        for label in (self.lead, self.foot, self.status):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.lead.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        for label in self.items:
            label.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        return self


# ==================== 整页 ====================

def load_view(conn, db_name=None):
    """`panel_account.page()` 那一份（`:123-139`）的壳版：me、账号、备份、同步、先看哪个。"""
    name = db_name or storage.DB_PATH.name
    me = me_view()
    accounts = accounts_rows(conn) if conn is not None else []
    backup = None
    try:
        backup = cloud_backup.last()
    except Exception:  # noqa: BLE001  settings 坏了当没备份过
        backup = None
    sync_enabled = bool(me and match_sync.enabled(me["id"]))
    try:
        sync_at = match_sync.status(me["id"]) if me else None
    except Exception:  # noqa: BLE001  壳里没 Flask app：active_db 问不到，当没传过
        sync_at = None
    try:
        total = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] if conn is not None else 0
    except Exception:  # noqa: BLE001  还没建 matches 表
        total = 0
    wait = account.nick_next() if me else None
    choice = panel_account.default_view_for(name)
    return {"me": me, "accounts": accounts, "backup": backup,
            "backup_text": when(backup.get("at")) if backup else None,
            "nick_wait": account.nick_time_text(wait) if wait else None,
            "sync_enabled": sync_enabled, "sync_at": sync_at,
            "default_view": str(choice) if choice is not None else "recent",
            "total": total, "keep_shots": screenshots.keep_all() or screenshots.in_project()}


class AccountPage(_Themed, QWidget):
    """整页（网页 `/account`）：左栏账户 / 云备份 / 手机同步，右栏游戏账号。

    挂进 `qt_app`（侧边栏「账户设置」那一颗）或者独立页 `qt_account.build(conn)`。
    `__init__` 就取一次数、`_loaded` 留 True —— `StatsRoot.pick_tab` 和 `defer=True` 两个挂法
    都不会「进来是空的」（`qt_seasons.SeasonsPage` 那一套）。"""

    asked_back = Signal()

    def __init__(self, conn, parent=None, defer=False):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        self._data = {}
        self._loaded = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setProperty("page", True)
        body = QWidget()
        # ⚠ `evoStatsBody` 这个 objectName 是**借**的（`qt_theme.py:397` 那条透明底），
        # 换个名字卡片缝里露黑（`qt_seasons.py` 同款）
        body.setObjectName("evoStatsBody")
        self.scroll.setWidget(body)
        shell.addWidget(self.scroll, 1)
        root = QVBoxLayout(body)
        root.setContentsMargins(CONTENT_PAD[0], CONTENT_PAD[1], CONTENT_PAD[1], CONTENT_PAD[2])
        root.setSpacing(GAP)
        # ---------- 两栏（`:10-282` `acct-layout`）----------
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(GAP)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(GAP)
        self.account = AccountCard(self)
        left.addWidget(self.account)
        self.backup_card = BackupCard(self)
        left.addWidget(self.backup_card)
        self.sync_card = SyncCard(self)
        left.addWidget(self.sync_card)
        #: ⚠ 第 118 轮：`account.html:123-125` 那个 `{% if cloud_view is defined %}{% include "_cloud.html" %}
        #: {% endif %}` —— 网页把「微信小程序」那一块（`_cloud.html:7-57`）排在**左栏最下面、
        #: 紧跟云备份和手机同步**，壳里以前只挂在 `qt_app._account_dialog()` 那个 460×520 的
        #: 回落对话框里（`qt_app.py:996`）。第 117 轮账户从对话框改成整页以后，那一块
        #: **整页上没有** —— `_cloud.html:86` 那句「以后也可以在账户页的这一块回答」指的就是
        #: 这里（补问块 `:35-55`）。`qt_cloud.attach_cloud()` 那句 docstring 自己写着
        #: 「塞进账户页左栏最下面那一块」，第 100 轮以后一直零调用（第 56 类）
        self.cloud_card = None
        try:
            import qt_cloud

            self.cloud_card = qt_cloud.attach_cloud(self, qt_cloud.live_view(str(_db_file(conn)) if conn else None))
            left.addWidget(self.cloud_card)
        except Exception:  # noqa: BLE001  打包时去掉了 panel_cloud 就没有这一块（模板那个 if 的意思）
            self.cloud_card = None
        left.addStretch(1)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(GAP)
        self.games = GamesCard(self)
        right.addWidget(self.games)
        right.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        root.addLayout(columns, 1)
        # flash 那几句落在这（网页是 `base.html` 顶上一条，壳里摆在两栏下面）
        self.note = QLabel("")
        self.note.setObjectName("evoRecNote")
        self.note.setWordWrap(True)
        self.note.setAccessibleName("提示")
        self.note.setVisible(False)
        root.addWidget(self.note)
        # ---------- 信号（每一颗都接到页面上，第 103 类）----------
        self.account.asked_send.connect(self._send_code)
        self.account.asked_login.connect(self._login)
        self.account.asked_logout.connect(self._logout)
        self.account.asked_delete_acct.connect(self._open_delete_dialog)
        self.account.asked_mail.connect(self._open_email_dialog)
        self.account.asked_avatar.connect(self._open_avatar_dialog)
        self.account.asked_nick.connect(self._confirm_nick)
        self.backup_card.asked_backup.connect(self._backup_now)
        self.backup_card.asked_restore.connect(self._open_restore)
        self.sync_card.asked_sync.connect(self._toggle_sync)
        #: `_cloud.html:17` `:30` `:32` 那三颗 + `:46` `:51` 补问那两颗
        #: （`qt_app.py:1031-1088` 那四个 handler 的页面级版本 —— 这一页是自足的）
        if self.cloud_card is not None:
            self.cloud_card.asked_bind.connect(self._cloud_bind)
            self.cloud_card.asked_sync.connect(self._cloud_sync)
            self.cloud_card.asked_unbind.connect(self._cloud_unbind)
            self.cloud_card.answered.connect(self._cloud_answer)
        self.games.asked_rename.connect(self._rename)
        self.games.asked_move.connect(self._move)
        self.games.asked_merge.connect(self._confirm_merge)
        self.games.asked_delete_acct.connect(self._confirm_delete_acct)
        self.games.picked_view.connect(self._set_default_view)
        # 弹窗
        self.email_dialog = EmailDialog(self)
        self.email_dialog.asked_code.connect(self._email_code)
        self.email_dialog.asked_change.connect(self._change_email)
        self.delete_dialog = AccountDeleteDialog(self)
        self.delete_dialog.asked_delete.connect(self._delete_account)
        self.restore_dialog = RestoreDialog(self)
        self.restore_dialog.asked_restore.connect(self._restore)
        #: ⚠ 第 511 轮：这三个是内联 QFrame（铁律 4 不 exec()，页面 show() 它），直接挂 parent、
        #: 不进 layout——`showEvent` 那支（`_Themed` 的 DIALOG_WIDTH）只管第一次 show() 之后的
        #: 摆位，**初始态没人 hide**，QFrame 默认可见 ⇒ 账户页顶上三条 100×30（恢复那份 520 宽）
        #: 的黑碎片（深浅两版截图都有）。开弹窗走 _open_*_dialog 的 show()，不冲突
        self.email_dialog.hide()
        self.delete_dialog.hide()
        self.restore_dialog.hide()
        if not defer:
            self.reload()

    # ---------- 微信小程序那一块（`_cloud.html` 那四颗，第 118 轮）----------
    def _cloud_db(self):
        """问云端是哪一份库（`qt_cloud` 那几个函数都要）。没连库时让它自己算。

        ⚠ 不能直接用 `storage.DB_PATH`：临时库 / 多库面板会指错（`_db_file()` 那句 docstring）。
        """
        if self._conn is not None:
            return str(_db_file(self._conn))
        return None

    def _cloud_refresh(self):
        """把那一块换成最新的（`cloud_sync.status()` 问一遍）。"""
        import qt_cloud

        try:
            if self.cloud_card is not None:
                self.cloud_card.set_view(qt_cloud.live_view(self._cloud_db()))
        except Exception:  # noqa: BLE001  问不到不算事（卡还是原来那一态）
            pass
        return getattr(self, "cloud_card", None)

    def _cloud_bind(self):
        """「绑定微信」（`_cloud.html:17` → `POST /cloud/bind`）：领一个码、拿回二维码开那个对话框。

        云端码池里有小程序码就是 PNG（微信扫一扫直接打开小程序），没有就是 Evo 自己画的
        SVG（要在小程序里点「扫码绑定」扫）。两种都是同步 HTTP（网页那边也是一次 POST）。
        """
        import qt_cloud

        db = self._cloud_db()
        got = qt_cloud.start_bind(db)
        image = None
        raw = str(got.get("image") or "")
        if raw:
            pix = QPixmap()
            pix.loadFromData(raw.encode("utf-8"))  # 云端给的本来就是 base64 文本
            image = pix if not pix.isNull() else None
        box = qt_cloud.open_bind(parent=self.window() if self.window() is not None else self,
                                 view=(self.cloud_card.view() if self.cloud_card is not None else None),
                                 image=image, svg=str(got.get("svg") or ""), db_path=db)
        box.feed_bind(got)
        if not got.get("image") and not got.get("svg"):
            box.feed_error(got.get("error") or "领不到二维码，过一会儿再试")
        box.finished.connect(lambda _r=0: self._cloud_refresh())
        return box

    def _cloud_sync(self):
        """「立即同步」（`_cloud.html:30` → `POST /cloud/sync`）。

        ⚠ 第 153 轮：`_cloud.html:28` 那个 form 带 `data-busy="正在同步…"` —— 网页那边按下之后
        按钮换字 + 禁掉；壳里 `qt_clips.press_busy()`（`qt_rec_settings.py:1522` 那一族）。"""
        import qt_clips
        import qt_cloud

        def _run():
            ok = qt_cloud.sync_now(self._cloud_db())
            self._cloud_refresh()
            return ok

        return qt_clips.press_busy(getattr(self.cloud_card, "sync_button", None), qt_cloud.SYNC_BUSY, _run)

    def _cloud_unbind(self):
        """「解绑…」（`_cloud.html:32`）：确认一次 → `POST /cloud/unbind`（云端的数据一起删）。

        ⚠ 第 153 轮：`:107` 解绑框那个 form 带 `data-busy="正在解绑…"` —— busy 包在
        `confirmed` 那一头（`ok_button.clicked → confirm() → confirmed`，框里那颗才是
        模板 `:107` 那个 form 的提交按钮）。"""
        import qt_clips
        import qt_cloud

        box = qt_cloud.open_unbind(parent=self.window() if self.window() is not None else self)

        def _run():
            qt_cloud.do_unbind(self._cloud_db())
            self._cloud_refresh()

        button = getattr(box, "ok_button", None)
        if button is not None:
            #: `restore=False`：解绑成功整块卡换掉、框也关了 —— 换回字没意义
            box.confirmed.connect(lambda: qt_clips.press_busy(button, qt_cloud.UNBIND_BUSY, _run, restore=False))
        else:
            box.confirmed.connect(_run)
        return box

    def _cloud_answer(self, on):
        """「只传以后的」/「也传上去」（`_cloud.html:46` `:51` → `POST /cloud/old`）。

        ⚠ 第 153 轮：`:43` / `:48` 那两个 form 各带一句 busy（保存 / 上传）—— 按的是哪颗
        就 busy 哪颗。"""
        import qt_clips
        import qt_cloud

        def _run():
            ok = qt_cloud.answer_old(bool(on), self._cloud_db())
            self._cloud_refresh()
            return ok

        button = getattr(self.cloud_card, "old_yes" if on else "old_no", None)
        busy = qt_cloud.OLD_UPLOAD_BUSY if on else qt_cloud.OLD_SAVE_BUSY
        return qt_clips.press_busy(button, busy, _run)

    # ---------- 取数和重画 ----------
    def showEvent(self, event):
        QWidget.showEvent(self, event)
        if not self._loaded:
            self.reload()

    def reload(self):
        if self._conn is None:
            return self._data
        self._data = load_view(self._conn)
        self._loaded = True
        self.set_data(self._data)
        return self._data

    def set_data(self, data):
        self._data = data or {}
        me = self._data.get("me")
        # ⚠ set_nick_now 赶在 set_me 前（set_me 里 nick.setText 会触发 _nick_changed，
        # _nick_now 还是旧的 → 保存键一开始就亮）
        self.account.set_nick_now((me or {}).get("nickname") or "")
        self.account.set_me(me)
        self.account.nick_waiting(self._data.get("nick_wait"))
        self.backup_card.set_backup(self._data.get("backup"), self._data.get("backup_text"))
        self.sync_card.set_state(self._data.get("sync_enabled"), self._data.get("sync_at"))
        accounts = self._data.get("accounts") or []
        self.games.set_data(accounts)
        self.games.set_view_choice(default_view_options(accounts, self._data.get("default_view")),
                                   self._data.get("default_view") or "recent")
        self.backup_card.setVisible(me is not None)
        self.sync_card.setVisible(me is not None)
        self.apply_theme()
        return self

    def data(self):
        return self._data

    def note_text(self):
        return self.note.text()

    def set_note(self, text):
        self.note.setText(text or "")
        self.note.setVisible(bool(text))
        return self.note_text()

    # ---------- 登录、退出、注销 ----------
    def _send_code(self, email):
        """:68 发送验证码（`account.send_code`）→ 换到验证码那一半。"""
        try:
            account.send_code(email)
        except account.AccountError as e:
            self.account.login.code_status.setText(str(e))
            return str(e)
        return self.account.show_code(email)

    def _login(self, email, code):
        """:77 登录（`account.login`；第一次登录就是注册，建议昵称 = 打得最多的账号）。"""
        try:
            me = account.login(email, code, nickname=_nickname_hint(self._data.get("accounts") or []))
        except account.AccountError as e:
            self.account.login.code_status.setText(str(e))
            return str(e)
        self._reconnect_db()
        self.reload()
        return self.set_note(SENT_LOGIN.format(nick=(me or {}).get("nickname") or ""))

    def _logout(self):
        """:45 退出登录（`account.logout`；云端的备份还在）。"""
        account.logout()
        cloud_backup.clear_last()
        self._reconnect_db()
        self.reload()
        return self.set_note(SENT_LOGOUT_FULL)

    def _reconnect_db(self):
        """⚠ 第 146 轮（PR #297 评审 #1）：登录/退出可能换库（隔离库 `evo_<账户>.db`）——
        窗口按当前账户重开连接、丢掉页缓存再重摆当前页。原来这里只 `reload()` 账户页自己，
        窗口和其它页还握着旧连接。这一页自己也会被丢掉重摆，所以下面的 `reload()`/
        `set_note()` 落在旧对象上无妨，新页从新连接重建。"""
        hook = getattr(self.window(), "reconnect_db", None)
        if callable(hook):
            try:
                hook()
            except Exception:  # noqa: BLE001  换库失败不挡登录/退出本身
                pass

    def _open_delete_dialog(self):
        """:52 注销账户…：弹 `:378-397` 那个（`show()`，不 `exec()`）。"""
        self.delete_dialog.set_me(self._data.get("me"))
        self.delete_dialog.say("")
        self.delete_dialog.show()
        return self.delete_dialog

    def _delete_account(self):
        """:394 注销账户（`account.delete_account`：服务器上删账户和所有备份）。"""
        try:
            n = account.delete_account()
        except account.AccountError as e:
            self.delete_dialog.say(str(e))
            return str(e)
        cloud_backup.clear_last()
        self.delete_dialog.close()
        self.reload()
        return self.set_note(SENT_DELETE.format(n=n) if n else SENT_DELETE_0)

    # ---------- 昵称、换邮箱、头像 ----------
    def _confirm_nick(self, text):
        """:523-531：点保存先弹确认（30 天只能改一次）。"""
        until = datetime.now() + timedelta(days=30)
        got = QMessageBox.question(self, NICK_ASK_TITLE.format(nick=text),
                                   NICK_ASK_UNTIL.format(when=f"{until.month}月{until.day}日"),
                                   QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                   QMessageBox.StandardButton.Ok)
        if got != QMessageBox.StandardButton.Ok:
            return NICK_ASK_BACK
        try:
            me = account.set_nickname(text)
        except account.AccountError as e:
            self.account.nick_row.set_status(str(e))
            return str(e)
        self.reload()
        return self.set_note(SENT_NICK.format(nick=(me or {}).get("nickname") or text))

    def _open_email_dialog(self):
        self.email_dialog.set_me(self._data.get("me"))
        self.email_dialog.show_code(False)
        self.email_dialog.email.clear()
        self.email_dialog.code.clear()
        self.email_dialog.status.setText("")
        self.email_dialog.show()
        return self.email_dialog

    def _email_code(self, email):
        """:352 换邮箱第一步（`account.email_code`）。"""
        try:
            account.email_code(email)
        except account.AccountError as e:
            self.email_dialog.status.setText(str(e))
            return str(e)
        self.email_dialog.show_code(True)
        return self.email_dialog.code_row.isVisible()

    def _change_email(self, email, code):
        """:361 确定（`account.change_email`）。"""
        try:
            me = account.change_email(email, code)
        except account.AccountError as e:
            self.email_dialog.status.setText(str(e))
            return str(e)
        self.email_dialog.close()
        self.reload()
        return self.set_note(SENT_EMAIL.format(masked=(me or {}).get("masked") or ""))

    def _open_avatar_dialog(self):
        return self.avatar_dialog()

    def avatar_dialog(self):
        """换头像（`:287-342`）：懒建一个 —— 默认 / 传奇 / 段位 / 自己的图片四段 + 九个颜色。"""
        dialog = getattr(self, "_av_dialog", None)
        if dialog is None:
            dialog = AvatarDialog(self)
            dialog.picked.connect(self._set_avatar)
            dialog.picked_color.connect(self._set_avatar_color)
            self._av_dialog = dialog
        me = self._data.get("me")
        dialog.set_me(me)
        dialog.show()
        return dialog

    def _set_avatar(self, kind, value=None):
        """:305-328 点一个就换好（`panel_account.set_avatar` 那一支：写 settings.json）。"""
        now = dict(panel_account.avatar_choice())
        if kind == "legend" and value not in dict(panel_account.LEGENDS):
            return SENT_AVATAR
        if kind == "rank" and value not in dict(panel_account.RANKS):
            return SENT_AVATAR
        if kind == "photo" and value:
            return self._set_avatar_photo(value)
        now.update(kind=kind, value=value)
        app_settings.set_value(panel_account.AVATAR_KEY, now)
        self.set_data(self._data)
        if self._av_dialog is not None:
            self._av_dialog.set_me(self._data.get("me"))
        return SENT_AVATAR

    def _set_avatar_photo(self, path):
        """`:333` 从电脑里选一张（`panel_account.py:288-312` 那一支移植：中间裁正方形
        → 256×256 → 数据库旁边的 avatar.png，只在这台电脑上、不上传）。cv2 用到时才加载。"""
        import cv2  # 用到时才加载：面板平时不加载识别用的库（轻量）
        import numpy as np

        try:
            data = pathlib.Path(str(path)).read_bytes()
        except OSError:
            return "读不出这张图片（支持 PNG、JPG、BMP、WEBP）"
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return "读不出这张图片（支持 PNG、JPG、BMP、WEBP）"
        h, w = image.shape[:2]
        side = min(h, w)
        top, left = (h - side) // 2, (w - side) // 2
        square = cv2.resize(image[top:top + side, left:left + side],
                            (panel_account.PHOTO_SIZE, panel_account.PHOTO_SIZE), interpolation=cv2.INTER_AREA)
        ok, png = cv2.imencode(".png", square)
        if not ok:
            return "图片存不下来"
        target = _photo_path(self._conn)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png.tobytes())
        app_settings.set_value(panel_account.AVATAR_KEY,
                               {**panel_account.avatar_choice(), "kind": "photo", "value": None})
        self.set_data(self._data)
        if self._av_dialog is not None:
            self._av_dialog.set_me(self._data.get("me"))
        return SENT_AVATAR

    def _set_avatar_color(self, color):
        """:293-296 颜色只对默认和传奇有用。"""
        now = dict(panel_account.avatar_choice())
        now["color"] = color if color in dict(COLORS) else "red"
        app_settings.set_value(panel_account.AVATAR_KEY, now)
        self.set_data(self._data)
        if self._av_dialog is not None:
            self._av_dialog.set_me(self._data.get("me"))
        return now["color"]

    # ---------- 云备份、恢复 ----------
    def _backup_now(self):
        """:97 立即备份（`cloud_backup.backup_now(force=True)`）。"""
        try:
            result = cloud_backup.backup_now(force=True)
        except account.AccountError as e:
            self.backup_card.last_row.set_status(str(e))
            return str(e)
        except Exception as e:  # noqa: BLE001  打包、读数据库出的错
            self.backup_card.last_row.set_status(f"没备份上（{e}）")
            return str(e)
        if result is None:
            return self.set_note("还没登录")
        self.reload()
        return self.set_note(SENT_BACKUP.format(matches=result.get("matches"), size=size_text(result.get("size"))))

    def _open_restore(self):
        """:104 从云端恢复…：弹窗、状态「正在问云端…」、然后拉列表。"""
        dialog = self.restore_dialog
        dialog.set_totals(self._data.get("total") or 0)
        dialog.say(RESTORE_STATUS)
        dialog.ready(False)
        dialog.show()
        self._list_backups()
        return dialog

    def _list_backups(self):
        """`:343-349` backups：`cloud_backup.list_backups()`（要联网，问不到就写状态）。"""
        dialog = self.restore_dialog
        try:
            items = cloud_backup.list_backups()
        except account.AccountError as e:
            dialog.say(str(e))
            return []
        except Exception:  # noqa: BLE001  连不上：Evo 没有回答
            dialog.say("Evo 没有回答")
            return []
        dialog.set_backups(items)
        return items

    def _restore(self, device, day, way):
        """`:355-390` restore / merge：整份换成这份之前再确认一句（JS :627）。"""
        if way != "merge" and (self._data.get("total") or 0) > 0:
            got = QMessageBox.question(self, RESTORE_REPLACE,
                                       RESTORE_ASK.format(total=self._data.get("total") or 0),
                                       QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                       QMessageBox.StandardButton.Ok)
            if got != QMessageBox.StandardButton.Ok:
                return ""
        self.restore_dialog.say("正在下载、核对、合并…" if way == "merge" else "正在下载、核对、恢复…")
        try:
            done = (cloud_backup.merge(device, day) if way == "merge" else cloud_backup.restore(device, day))
        except account.AccountError as e:
            self.restore_dialog.say(str(e))
            return str(e)
        except Exception as e:  # noqa: BLE001
            self.restore_dialog.say(f"没恢复成（{e}）" if way != "merge" else f"没合并成（{e}）")
            return str(e)
        self.restore_dialog.close()
        self.reload()
        if way == "merge":
            also = "".join(f"、{n} {what}" for n, what in ((done.get("lobby"), "次大厅段位"),
                                                           (done.get("seasons"), "条赛季数据"),
                                                           (done.get("packs"), "次开箱记录")) if n)
            if done.get("matches") or also:
                return self.set_note(f"已合并：加进来 {done.get('matches') or 0} 局{also}；这台电脑原来有的没动")
            return self.set_note("这份备份里的记录这台电脑都有了，没有要加的")
        return self.set_note(f"已从云端恢复 {done.get('matches') or 0} 局。"
                             f"这台电脑原来的数据库另存在 {done.get('saved') or ''}")

    # ---------- 手机同步 ----------
    def _toggle_sync(self, enabled):
        """`:549-561` 开启 / 暂停（`panel_account.phone_sync`：写 `match_sync.SETTING`）。"""
        me = self._data.get("me") or {}
        app_settings.set_value(match_sync.SETTING, me.get("id") if enabled else None)
        self.reload()
        return self.set_note(SYNC_ON_NOTE if enabled else SYNC_OFF_NOTE)

    # ---------- 游戏账号 ----------
    def _rename(self, account_id, text):
        """`:117-133` display-name（改了就存，清空恢复识别名）。"""
        target = next((one for one in (self._data.get("accounts") or []) if one["id"] == account_id), None)
        if target is None or not target.get("confirmed"):
            return self.set_note(SENT_RENAME_BAD)
        name = " ".join((text or "").split())
        if len(name) > DISPLAY_MAX:
            return self.set_note(SENT_RENAME_LONG.format(n=DISPLAY_MAX))
        if not name or name == target.get("name"):
            panel_common.set_account_display_name(account_id, None)
            self.reload()
            return self.set_note(SENT_RENAME_GONE.format(name=target.get("name") or ""))
        panel_common.set_account_display_name(account_id, name)
        self.reload()
        return self.set_note(SENT_RENAME.format(name=name))

    def _move(self, source_id, name, choice):
        """`:76-114` move-name（`storage.answer_name` / `answer_account`）。"""
        everyone = self._data.get("accounts") or []
        owner = next((one for one in everyone if one["id"] == source_id), None)
        if owner is None:
            return self.set_note(SENT_RENAME_BAD)
        whole = not owner.get("confirmed")
        label = "、".join(owner.get("names") or []) if whole and owner.get("names") else (name or owner["display_name"])
        if choice == "new":
            if len(owner.get("names") or []) == 1 and owner.get("confirmed"):
                return self.set_note(SENT_MOVE_SAME.format(label=label))
            if whole:
                storage.answer_account(self._conn, owner["id"])
                self.reload()
                return self.set_note(SENT_MOVE_NEW.format(label=label))
            storage.answer_name(self._conn, name, source_id=owner["id"])
            self.reload()
            return self.set_note(SENT_MOVE_SPLIT.format(name=name))
        target = next((one for one in everyone if one.get("confirmed") and str(one["id"]) == str(choice)), None)
        if target is None:
            return self.set_note(SENT_MERGE_PICK)
        if target["id"] == owner["id"]:
            return self.set_note(SENT_MOVE_ONTOP.format(label=label))
        if whole:
            storage.answer_account(self._conn, owner["id"], target["id"])
        else:
            storage.answer_name(self._conn, name, target["id"], source_id=owner["id"])
        self.reload()
        return self.set_note(SENT_MOVED.format(label=label, target=target["display_name"]))

    def _confirm_merge(self, source_id, target_id):
        """`:237-260` + JS :238 那个 confirm：**页面这侧弹**（铁律 4），过了才备份 + 合并。"""
        everyone = self._data.get("accounts") or []
        source = next((one for one in everyone if str(one["id"]) == str(source_id)), None)
        target = next((one for one in everyone if one.get("confirmed") and str(one["id"]) == str(target_id)), None)
        if source is None or target is None or source["id"] == target["id"]:
            return self.set_note(MERGE_SAME)
        #: ⚠ 第 153 轮：`:239` `data-evo-confirm-ok="确认合并"` —— 原来 `question()` 的默认
        #: 按钮是「确定」，网页那边是自定义的「确认合并」（框抽成 `merge_confirm()`，
        #: 测试那侧 `asks()` 连着它一起换掉）
        box = merge_confirm(self)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return ""
        storage.backup_db(self._conn, _backup_file(self._conn, "merge-account"))
        if not game_accounts.merge_accounts(self._conn, source["id"], target["id"]):
            return self.set_note(MERGE_STALE)
        panel_common.set_account_display_name(source["id"], None)
        self.reload()
        return self.set_note(SENT_MERGE.format(source=source["display_name"], target=target["display_name"]))

    def _confirm_delete_acct(self, account_id):
        """:262-277 + JS :755-758：先问一句（删谁、几局、截图），再备份 + 删。"""
        everyone = self._data.get("accounts") or []
        target = next((one for one in everyone if str(one["id"]) == str(account_id)), None)
        if target is None or len(everyone) < 2:
            return self.set_note(SENT_MERGE_PICK)
        got = QMessageBox.question(self, DEL_ACCT_NAME,
                                   del_acct_confirm(target["display_name"], target.get("games") or 0,
                                                    self._data.get("keep_shots")),
                                   QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                   QMessageBox.StandardButton.Ok)
        if got != QMessageBox.StandardButton.Ok:
            return ""
        storage.backup_db(self._conn, _backup_file(self._conn, "account"))
        receipts = []
        rows, counts = storage.delete_account(self._conn, target["id"], pack_receipts=receipts)
        panel_common.set_account_display_name(target["id"], None)
        try:
            panel_packs.retire_pity_base(storage.DB_PATH.name, target["id"], everyone)
            panel_packs.discard_receipts(self._conn, receipts)
        except Exception:  # noqa: BLE001  开箱那两样删不成不拦着
            pass
        for row in rows:
            try:
                screenshots.discard(self._conn, row, removing=True)
            except Exception:  # noqa: BLE001
                pass
        self.reload()
        return self.set_note(SENT_DEL_ACCT.format(name=target["display_name"], games=counts.get("matches") or 0))

    def _set_default_view(self, choice):
        """`:220-235` + `panel_account.default_view` :395-409：改了就存（按库名分开存）。"""
        db = storage.DB_PATH.name
        everything = app_settings.get(cloud_backup.DEFAULT_VIEW_KEY, {})
        everything = dict(everything) if isinstance(everything, dict) else {}
        if choice == "recent":
            everything.pop(db, None)
        else:
            everything[db] = choice if choice == "all" else int(choice)
        app_settings.set_value(cloud_backup.DEFAULT_VIEW_KEY, everything)
        return SENT_VIEW_SAVED

    # ---------- 主题 ----------
    def apply_theme(self):
        colors = self.colors()
        for label in (self.account.intro,):
            label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.account.who.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        self.account.mail.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.games.intro.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for card in (self.backup_card, self.sync_card, self.games):
            card.apply_theme()
        self.account.apply_theme()
        return self


# ==================== 头像弹窗（独立一段：`qt_side.Avatar` 那一套）====================

class AvatarDialog(_Themed, QFrame):
    """`:287-342` 换头像：预览 + 九个颜色（只对默认、传奇有用）+ 四段色。

    动作发信号到页面那侧（`picked(kind, value)` / `picked_color(key)`）。

    ⚠ 第 414 轮复查：`account.html:18-331` 2 处 aria-hidden="true"——av-edit-badge
    编辑角标（:18 头像右上角那个铅笔小 svg）+ av-pick 头像单选（:331 九宫格里
    当前选中那格的勾选 svg）。壳里那批是 QLabel 文字/手搓铅笔字形/选中框描边——
    读屏只念 accessibleName（那格报头像名），装饰件天然不念（aria-hidden 等价）。
    """

    picked = Signal(str, object)     # kind + value（"letter" / "legend" / "rank" / "photo"）
    picked_color = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoAvatarDialog")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        self.preview = Avatar(self, None, size="lg")
        self.preview_box = self.preview
        head.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        self.title = QLabel(AV_TITLE)
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 360 轮复查：`account.html:293` h-av tabindex="-1"
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        right.addWidget(self.title)
        self.colors_box = QWidget()
        colors = QHBoxLayout(self.colors_box)
        colors.setContentsMargins(0, 0, 0, 0)
        colors.setSpacing(4)
        self.swatches = []
        self.colors_box.setAccessibleName(AV_COLORS_ARIA)
        #: ⚠ 第 243 轮：`account.html:302` `aria-labelledby="h-av"`——网页那一排
        #: 颜色选择是 radiogroup，名字挂在弹窗标题「换头像」（h-av）。壳里
        #: colors_box accessibleName=AV_COLORS_ARIA「头像颜色」——名字不一样：
        #: 网页念「换头像」（标题），壳里念「头像颜色」。补 labelledby 等价
        self.colors_box.setAccessibleDescription("名字是标题「换头像」")
        for key, label in COLORS:
            swatch = QPushButton(label)
            swatch.setFlat(True)
            swatch.setFixedSize(18, 18)
            swatch.setAccessibleName(label)
            swatch.setToolTip(label)
            #: ⚠ 第 308 轮：`account.html:296` av-swatch `role="radio" aria-checked`
            #: ——网页读屏念「单选按钮，已选中」。壳里 swatch 是 QPushButton（点击 emit），
            #: 补 accessibleDescription 报 radio 角色（246-251 已收 role 面，这条是逐 swatch 补）
            swatch.setAccessibleDescription("单选按钮")
            swatch.clicked.connect(lambda _c=False, k=key: self.picked_color.emit(k))
            colors.addWidget(swatch)
            self.swatches.append((key, swatch))
        colors.addStretch(1)
        right.addWidget(self.colors_box)
        self.hint = QLabel(AV_HINT)
        self.hint.setWordWrap(True)
        self.hint.setVisible(False)
        right.addWidget(self.hint)
        right.addStretch(1)
        head.addLayout(right, 1)
        box.addLayout(head)
        # 四段（`:301-339`）
        scroll = QScrollArea()
        scroll.setObjectName("evoAvatarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        grid_host = QWidget()
        grid = QVBoxLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        grid.addWidget(self._section(AV_SEC_LETTER))
        self.legends_box = self._section(AV_SEC_LEGEND)
        grid.addWidget(self.legends_box)
        grid.addWidget(self._section(AV_SEC_RANK))
        grid.addLayout(self._photo_section())
        grid.addStretch(1)
        scroll.setWidget(grid_host)
        scroll.setFixedHeight(300)
        box.addWidget(scroll, 1)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch(1)
        done = QPushButton(AV_DONE)
        done.clicked.connect(self.close)
        actions.addWidget(done)
        box.addLayout(actions)
        self.apply_theme()

    def _section(self, title):
        host = QWidget()
        box = QVBoxLayout(host)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        label = QLabel(title)
        label.setObjectName("evoAvatarSection")
        box.addWidget(label)
        return host

    def _photo_section(self):
        box = QVBoxLayout()
        label = QLabel(AV_SEC_PHOTO)
        label.setObjectName("evoAvatarSection")
        box.addWidget(label)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.photo_btn = QPushButton("")
        self.photo_btn.setFixedSize(44, 44)
        self.photo_btn.setAccessibleName(AV_SEC_PHOTO)
        self.photo_btn.clicked.connect(self._pick_file)  # `:325-331` 那一格 = 文件选择
        row.addWidget(self.photo_btn, 0, Qt.AlignmentFlag.AlignTop)
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        pick = QPushButton(AV_PICK_FILE)
        pick.clicked.connect(self._pick_file)
        side.addWidget(pick)
        box.addLayout(row)
        box.addLayout(side)
        return box

    def _pick_file(self):
        path, _filter = QFileDialog.getOpenFileName(self, AV_PICK_FILE, "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.picked.emit("photo", path)
        return path or ""

    def set_me(self, me):
        """预览 + 颜色/提示的显隐（`:293` `:298` 那两个 `hidden`）。预览那颗换掉、新的顶上。"""
        old = self.preview
        self.preview = Avatar(self, me, size="lg")
        head = self.layout().itemAt(0).layout()
        head.removeWidget(old)
        old.deleteLater()
        head.insertWidget(0, self.preview)
        kind = ((me or {}).get("avatar") or {}).get("kind") or "letter"
        color = ((me or {}).get("avatar") or {}).get("color") or "red"
        self.colors_box.setVisible(kind in ("letter", "legend"))  # `:293` 只对默认、传奇
        self.hint.setVisible(kind in ("rank", "photo"))  # `:298` 反过来
        for key, swatch in self.swatches:
            swatch.setChecked(key == color)
            #: ⚠ 第 375 轮复查：`account.html:296` av-swatch `role="radio" aria-checked`
            #: ——网页读屏念「单选按钮，已选中/未选中」。壳里 swatch setChecked（checked 等价）
            #: + accessibleDescription「单选按钮」（308 已收 role），这条是复查
            swatch.setAccessibleDescription("单选按钮，已选中" if key == color else "单选按钮")
        return kind

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: bold;")
        self.hint.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for section in self.findChildren(QLabel):
            if section.objectName() == "evoAvatarSection":
                section.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


# ==================== 小工具 ====================

def _db_file(conn):
    """conn 自己的数据库文件（`PRAGMA database_list`）——`storage.DB_PATH` 是模块级的，
    临时库 / 多库面板会指错地方（铁律 10 那条教训的亲戚）。内存库退回模块级那个。"""
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
        if row is not None and row[2]:
            return pathlib.Path(str(row[2]))
    except Exception:  # noqa: BLE001  内存库 / 没有行
        pass
    return storage.DB_PATH


def _photo_path(conn):
    """头像照片存哪（`panel_account.py:32` `PHOTO_PATH`：数据库旁边的 avatar.png，只在这台电脑上）。"""
    return _db_file(conn).parent / "avatar.png"


def _backup_file(conn, kind):
    """合并 / 删除前的那份数据库备份（`panel_game_accounts.py:174,146` 那个文件名）。"""
    base = _db_file(conn)
    return base.with_name(f"{base.name}.bak-{kind}-{datetime.now():%Y%m%d-%H%M%S}")


def merge_confirm(parent):
    """合并确认框（`account.html:237-260` 那个 form + JS :238 的 confirm）。

    ⚠ 第 153 轮抽出来的：`:239` `data-evo-confirm-ok="确认合并"` —— `QMessageBox.question()`
    的默认按钮是「确定」，对不上；自建框才能换按钮字（`qt_shots.clean_dialog` 同一写法）。
    抽成模块级函数是给测试留的口子：`test_qt_account.asks()` 把 `question` 换成记话的，
    这个框跟着一起换（铁律 4：模态框不真弹）。"""
    box = QMessageBox(parent)
    box.setObjectName("evoMergeConfirm")
    box.setWindowTitle(MERGE_CONFIRM_TITLE)
    box.setText(MERGE_CONFIRM)
    box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
    box.button(QMessageBox.StandardButton.Ok).setText(MERGE_OK)
    #: ⚠ 第 155 轮（Relogys 第 14 轮复审备注②）：原来这儿一颗 `Ok.setDefault(True)`，
    #: 下一行 `setDefaultButton(Cancel)` 把它盖掉——生效的从来是 Cancel（默认落 Cancel
    #: 也正是安全那侧），那行冗余，删
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return box


def _nickname_hint(accounts):
    """第一次登录时建议的昵称（`panel_account._nickname_hint` :103）：打得最多的那个。"""
    best = max(accounts or [], key=lambda a: a.get("games") or 0, default=None)
    return best["display_name"] if best else ""


def build(conn, parent=None):
    """工厂（`qt_app` 那条路只要一行）：`qt_account.build(conn)`。"""
    return AccountPage(conn, parent=parent)


__all__ = ["HERO_GUEST", "INTRO", "EMAIL_NAME", "EMAIL_PLACE", "SEND_CODE", "EMAIL_HINT", "CODE_NAME", "CODE_SENT",
           "LOGIN_BTN", "RESEND", "CODE_BACK", "AV_ARIA", "MAIL_CHANGE", "NICK_NAME", "NICK_RULE", "NICK_RULE_WAIT",
           "NICK_SAVE", "NICK_MAX", "LOGOUT_NAME", "LOGOUT_DESC", "LOGOUT_BTN", "ACCT_DELETE_NAME",
           "ACCT_DELETE_DESC", "ACCT_DELETE_BTN", "BACKUP_TITLE", "BACKUP_NAME", "BACKUP_NONE", "BACKUP_GAMES",
           "BACKUP_BTN", "RESTORE_NAME", "RESTORE_DESC", "RESTORE_BTN", "SYNC_TITLE", "SYNC_NAME", "SYNC_DESC",
           "SYNC_SENT", "SYNC_WAIT", "SYNC_PAUSE", "SYNC_START", "SYNC_ON_NOTE", "SYNC_OFF_NOTE", "GAMES_TITLE",
           "GAMES_NONE", "GAMES_INTRO", "GAMES_LINE", "GAMES_PACKS", "GAMES_NAMES", "TAG_REVIEW", "MANAGE_DONE",
           "MANAGE_PENDING", "DISPLAY_NAME", "DISPLAY_DESC", "DISPLAY_MAX", "BELONGS", "MOVE_NEW", "MOVE_OK",
           "NAME_LINE", "PENDING_DESC", "DEFAULT_VIEW_NAME", "DEFAULT_RECENT", "DEFAULT_ALL", "MERGE_NAME",
           "MERGE_DESC", "MERGE_SRC", "MERGE_INTO", "MERGE_DST", "MERGE_BTN", "MERGE_CONFIRM", "MERGE_SAME",
           "MERGE_STALE", "MERGE_CONFIRM_TITLE", "MERGE_OK", "DEL_ACCT_NAME", "DEL_ACCT_DESC", "DEL_ACCT_SELECT", "DEL_ACCT_OPTION", "DEL_ACCT_BTN",
           "AV_TITLE", "AV_DONE", "AV_HINT", "AV_SEC_LETTER", "AV_SEC_LEGEND", "AV_SEC_RANK", "AV_SEC_PHOTO",
           "AV_PICK_FILE", "AV_ARIA_LETTER", "AV_COLORS_ARIA", "SENT_AVATAR", "EMAIL_TITLE", "EMAIL_NOW",
           "NEW_EMAIL_NAME", "NEW_CODE_NAME", "DLG_CANCEL", "DLG_OK", "NICK_ASK_TITLE", "NICK_ASK_UNTIL",
           "NICK_ASK_BACK", "NICK_ASK_OK", "ACCT_DEL_TITLE", "ACCT_DEL_LEAD", "ACCT_DEL_ITEMS", "ACCT_DEL_FOOT",
           "ACCT_DEL_OK", "RESTORE_TITLE", "RESTORE_WAY_MERGE", "RESTORE_WAY_REPLACE", "RESTORE_NOTE",
           "RESTORE_STATUS", "RESTORE_REPLACE", "RESTORE_MERGE", "RESTORE_EMPTY", "RESTORE_PICKED",
           "RESTORE_DEVICE", "RESTORE_MINE", "RESTORE_ASK", "DEL_ACCT_CONFIRM", "DEL_ACCT_SHOTS", "COLORS", "RANKS",
           "when", "size_text", "me_view", "accounts_rows", "backup_line", "sync_status", "nick_rule",
           "default_view_options", "restore_line", "del_acct_confirm", "accounts_for_merge", "merge_confirm",
           "Section", "Row",
           "AccountCard", "LoginForm", "BackupCard", "SyncCard", "NameMoveRow", "DisplayRow", "AccountBlock",
           "DefaultViewRow", "MergeRow", "DeleteAccountRow", "GamesCard", "RestoreDialog", "EmailDialog",
           "AccountDeleteDialog", "AvatarDialog", "AccountPage", "build"]