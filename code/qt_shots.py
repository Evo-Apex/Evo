"""设置页「截图」那三行（`_shots.html` 41 行 + `settings.html:391-437`）。

第 28 轮第一个小模板，第 118 轮照模板重对了一遍。模板只有 41 行、三个宏：

```
usage_desc(shots)       `settings.html:394`「截图」那一行下面
                        「共 1234 张 · 3.0 GB」，还没数完时写「正在统计…」（`:7-9`）
clean_desc(shots, locked)
                        `settings.html:429`「删除已识别完的截图」那一行下面（`:12-24`）
                        源码运行 → 「用源码运行时不删截图」
                        没数完   → 「正在统计…」
                        能删     → 「可以腾出约 1.2 GB（删掉 800 张，12 张总结页截图转成 JPG）。
                                    总结页截图转成 JPG 留着，待确认的局要用的截图、正在记录的这一次」
                        删不了   → 「没有可以删的截图：剩下的是总结页截图、待确认的局要用的」
clean_button(shots, locked)
                        `settings.html:434` 那颗「删除截图」+ `data-confirm` 那段话（`:29-33`）
```

三行在网页上长这样（`settings.html`，数据栏那一节）：

| 行 | 行号 | 左边 `.setting-text` | 右边 |
|---|---|---|---|
| 截图 | `:391-404` | `usage_desc(None)` + `.setting-path`（`captures_dir`，`panel_settings.py:146` 给的是 `CAPTURES_DIR / "live"`） | 「打开文件夹」（POST `data.open_folder?which=captures`） |
| 保留全部截图 | `:405-425` | `:408-413` 那个说明（两种：源码运行 / 平时） | 一颗 `role="switch"` |
| 删除已识别完的截图 | `:426-437` | `clean_desc(None, shots_locked)` | `<form>` 里 `clean_button`，`onsubmit` 读 `clean-btn` 的 `data-confirm` 弹 `confirm()` |

壳里就是**两块**（`ShotsBlock(part=…)`）：`usage` 那块挂在「截图」那一行下面（第 394 行那句话 +
路径 + 打开文件夹），`clean` 那块挂在「删除已识别完的截图」那一行下面（说明 + 删除按钮）。
⚠ 以前只有**一块**、挂在 `clean_shots` 下面 —— 于是「共 N 张」跑到删除那一行去了，
「截图」那一行右边那颗「打开文件夹」也丢了（`_hide_taken()` 把行上那颗收掉了，块里没补）。
两块靠 `twin` 互相同步：`set_shots()` 打谁一块都一起更新，宿主只接 `clean` 那块（`shots_block()`）
也不用改（`qt_settings.reload_shots()` 只喊它一个）。

**打开设置页时先不数**（截图多时要好几秒，2026-11-11 群友反映设置页像是点不进去），三块先写
「正在统计…」，页面打开以后取 `/settings/shots` 再按 id 换掉（模板 1–5 行那段注释）。
壳里照搬：块先画等的那份，`asked` 信号 → 宿主 `QTimer.singleShot(0, reload_shots)`。

数据层白捡：`screenshots.usage(conn)` 回 `(文件数, 字节数, Cleaned)`，`Cleaned` 是
`(deleted, converted, freed)` 的具名元组（`screenshots.py:55`），282 行的模块 flask 污染 0。

第 118 轮改了七处（详见每处上面的 ⚠）：`clean_desc` 那两支的尾巴、`{"error": …}` 当没数、
拆成两块、路径那一行、打开文件夹那颗、确认框走页面级信号、删完那句计数照 `panel_data.py:119-137`
抄。第 28 轮那四个坑见 `docs/面板.md`「Qt 壳里的截图那三块」。
"""

from pathlib import Path

# ---------- 纯逻辑：模板那几句原样搬（第 56 类：壳里自己编的一律换掉） ----------
COUNTING = "正在统计…"
LOCKED_TEXT = "用源码运行时不删截图"
NO_CLEAN = "没有可以删的截图"
#: `:20` 能删那一支的尾巴（后面还可能接 `、正在记录的这一次`）
KEEP_TAIL = "总结页截图、待确认的局要用的截图"
#: `:20` `clean_convert` 那一支换掉上面那句
KEEP_TAIL_CONVERT = "总结页截图转成 JPG 留着，待确认的局要用的截图"
#: `:20` `shots.recording` 那一支接在尾巴后面
RECORDING_TAIL = "、正在记录的这一次"
#: `:21` 删不了那一支的尾巴 —— ⚠ 第 118 轮：`:21` 那句**没有**结尾那个「截图」二字
#: （`没有可以删的截图：剩下的是总结页截图、待确认的局要用的`），以前两支共用 `KEEP_TAIL`，
#: 多出来两个字（`qt_copy --keys _shots` 那唯一一条缺的就是它）
KEEP_LEFT = "总结页截图、待确认的局要用的"
#: `:21` `shots.recording` 那一支
KEEP_LEFT_RECORDING = "，或者正在记录"

#: 删完那句（`panel_data.py:128-136` 那个 `/settings/clean-shots` 路由 flash 的四句）
CLEAN_DONE_HEAD = "已"
CLEAN_DONE_MID = "，腾出 "
CLEAN_LEFT_NOTE = "。还有 {0} 张没处理（可能正被别的程序打开），关掉后再试一次"
CLEAN_STUCK = "{0} 张截图没处理（可能正被别的程序打开），关掉后再试一次"
CLEAN_NONE = "没有可以删的截图"
#: 用源码运行时那一颗按下去（`qt_settings.py:3264` 那句 toast；网页那边是路由 `abort(400)`）
CLEAN_LOCKED = "源码运行时不删截图（怕删掉测试集。）"
#: `settings.html:400` 那颗按钮
FOLDER_BUTTON = "打开文件夹"


def size_text(n):
    """字节数 → 「1.2 GB」（`panel_common.size_text` 那份）。"""
    try:
        value = float(n)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def counted(shots):
    """是不是「数出来的那份」。

    ⚠ 第 118 轮：`collect()` 数不出来时回 `{"error": …}`（`:146` 那个 except），那是个**非空 dict**
    —— 以前 `if not shots` 判不出来，设置页于是显示「共 0 张 · 0 B」+「没有可以删的截图」，
    看上去像「数完了、一张都没有」，实际是数挂了（模板 `:7` 那支应该继续写「正在统计…」）。"""
    return bool(shots) and not shots.get("error") and shots.get("count") is not None


def usage_desc(shots):
    """第一行：`usage_desc` 那个宏（模板 `:6-10`）。没数出来时写「正在统计…」。"""
    if not counted(shots):
        return COUNTING
    return f"共 {shots.get('count', 0)} 张 · {shots.get('size') or size_text(shots.get('bytes', 0))}"


def clean_desc(shots, locked=False):
    """第二行：`clean_desc` 那个宏（模板 `:12-24`）。三支：源码运行 / 能删 / 删不了。"""
    if locked:
        return LOCKED_TEXT
    if not counted(shots):
        return COUNTING
    count = shots.get("clean_count") or 0
    convert = shots.get("clean_convert") or 0
    if count or convert:
        parts = []
        if count:
            parts.append(f"删掉 {count} 张")
        if count and convert:
            parts.append("，")
        if convert:
            parts.append(f"{convert} 张总结页截图转成 JPG")
        recording = RECORDING_TAIL if shots.get("recording") else ""
        tail = KEEP_TAIL_CONVERT if convert else KEEP_TAIL
        return f"可以腾出约 {shots.get('clean_size') or size_text(shots.get('clean_bytes', 0))}（{''.join(parts)}）。{tail}{recording}"
    #: `:21` 那一支 —— ⚠ 第 118 轮：`{%% if shots.count %%}` 那层壳以前没有，
    #: 一张截图都没有的时候网页只写「没有可以删的截图」，壳里多一句「剩下的是…」
    if not (shots.get("count") or 0):
        return NO_CLEAN
    recording = KEEP_LEFT_RECORDING if shots.get("recording") else ""
    return f"{NO_CLEAN}：剩下的是{KEEP_LEFT}{recording}"


def clean_confirm(shots):
    """确认框那段话（模板 `:29-33` 拼出来的 `what` + `data-confirm` 后面三行）。

    `&#10;` 就是换行 —— 网页 `onsubmit` 里 `return confirm(dataset.confirm)` 弹的是**三行**。"""
    s = shots or {}
    count = s.get("clean_count") or 0
    convert = s.get("clean_convert") or 0
    what = ""
    if count:
        what += f"删除 {count} 张已识别完的截图"
    if count and convert:
        what += "、"
    if convert:
        what += f"把 {convert} 张总结页截图转成 JPG"
    size = s.get("clean_size") or size_text(s.get("clean_bytes", 0))
    return (f"确定{what}吗？大约可以腾出 {size}。\n"
            "总结页截图会留着（转成 JPG），战绩页照样能看；待确认的局要用的截图也留着。\n"
            "删除后无法恢复。")


#: 旧名字（第 28–117 轮叫这个），留着别炸
confirm_text = clean_confirm


def clean_enabled(shots, locked=False):
    """按钮能不能点（模板 `:34` `disabled if locked or not (clean_count or clean_convert)`）。"""
    if locked:
        return False
    if not counted(shots):
        return False
    s = shots or {}
    return bool((s.get("clean_count") or 0) or (s.get("clean_convert") or 0))


def button_text(shots, locked=False):
    """`clean_button` 那颗按钮的字（模板 `:34` 最后那两个字）。"""
    return "删除截图"


def clean_result(done, left):
    """删完那句（`panel_data.py:128-136`）。`done` / `left` 是 `screenshots.Cleaned`。

    四句：删掉了点什么 → 「已删除 3 张截图，腾出 1.2 MB」；删掉了还剩几张没处理 →
    后面接「。还有 N 张没处理（可能正被别的程序打开），关掉后再试一次」；
    一张没删但有卡住的 → 只有那句；全干净 → 「没有可以删的截图」。"""
    deleted = getattr(done, "deleted", 0) or 0
    converted = getattr(done, "converted", 0) or 0
    freed = getattr(done, "freed", 0) or 0
    stuck = (getattr(left, "deleted", 0) or 0) + (getattr(left, "converted", 0) or 0)
    if deleted or converted:
        parts = [f"删除 {deleted} 张截图"] if deleted else []
        parts += [f"把 {converted} 张总结页截图转成了 JPG"] if converted else []
        text = f"{CLEAN_DONE_HEAD}{'，'.join(parts)}{CLEAN_DONE_MID}{size_text(freed)}"
        return text + CLEAN_LEFT_NOTE.format(stuck) if stuck else text
    if stuck:
        return CLEAN_STUCK.format(stuck)
    return CLEAN_NONE


def shots_data(count=0, size=0, cleaned=(0, 0, 0), recording=False):
    """把 `screenshots.usage()` 那个 `(文件数, 字节数, Cleaned)` 整成上面那几个函数吃的那个 dict。

    ⚠ 八个键，一个不多一个不少（`tests/test_qt_extras.py:74` 那个「键全」按 `sorted()` 比）。"""
    deleted, converted, bytes_free = (list(cleaned) + [0, 0, 0])[:3]
    return {"count": count, "bytes": size, "size": size_text(size),
            "clean_count": deleted, "clean_convert": converted,
            "clean_bytes": bytes_free, "clean_size": size_text(bytes_free),
            "recording": bool(recording)}


def _shell_db():
    """壳里那个连接（`panel_common.db()` 那一支的壳里版）。

    网页是 Flask 的 `g` 缓存一份；壳里没有请求上下文，照 `qt_notices_small.py:1251` 走
    `account_store.active_db(storage.DB_PATH)` —— 多账号时读的是当前那个账号的库。"""
    import account_store
    import storage

    return storage.connect(account_store.active_db(storage.DB_PATH))


def collect(conn=None):
    """真的去数一遍（`/settings/shots` 那个路由的壳里版）。

    几万张截图时要好几秒 → 块先画等的那份，这个在 show 以后才跑。"""
    try:
        import screenshots

        #: ⚠ 第 118 轮以前是 `from panel_common import db` 再 `db()` —— 那个 `db()` 是
        #: **Flask 那一支**（`panel_common.py:110`，`if "db" not in g`），壳里没有请求上下文，
        #: `g` 一 import 就找不到 → 整段被下面那个 `except` 吃掉、返回 `{"error": …}`，
        #: 于是设置页那一行永远是空说明（`tools/qt_flask.py` 量的就是这条）。
        #: 壳里连库照 `qt_notices_small.py:1251` 那三行：`account_store.active_db` + `storage.connect`
        connection = conn if conn is not None else _shell_db()
        count, size, cleaned = screenshots.usage(connection)
        return shots_data(count, size, cleaned)
    except Exception as error:  # noqa: BLE001 —— 数不了就当没数（`counted()` 认得 `error`）
        return {"error": str(error)}


def locked():
    """用源码运行（`screenshots.in_project()`）：永远保留全部，开关和删除按钮都不能用。"""
    try:
        import screenshots

        return bool(screenshots.in_project())
    except Exception:  # noqa: BLE001
        return False


def captures_dir():
    """`.setting-path` 那一行的字（`settings.html:396` `{{ captures_dir }}`）。

    `panel_settings.py:146` 给的是 `CAPTURES_DIR / "live"`（截图真落在那个文件夹里）。"""
    try:
        import screenshots

        return str(Path(screenshots.CAPTURES_DIR) / "live")
    except Exception:  # noqa: BLE001
        return ""


def keep_all_text(locked_=False):
    """「保留全部截图」那一行的说明（`settings.html:408-413`）。

    ⚠ 第 118 轮：以前这儿是壳里自己编的三句（「记录程序每局结束时看一眼，从下一局开始生效。
    识别完就删…」「全部保留：一张都不删。」「用源码运行：永远保留全部截图」）—— 第 56 类。
    模板那个 `setting-desc` **只看 `shots_locked`**（`keep_shots` 只改开关自己的 `aria-checked`，
    `:418-421`）。

    ⚠ 第 120 轮：原来第一个参数是 `keep_on`（`keep_all_text(keep_on, locked_)`），
    **模板那一路根本不看它** —— 第 114 类（一个只有定义和测试在用的参数）。删了：
    `keep_all_text()` = 平时那句、`keep_all_text(True)` = 锁住那句。
    字串取 `qt_settings.KEEP_SHOTS_LOCKED / KEEP_SHOTS_OPEN` 那两份（第 114 轮照模板抄过一遍，
    别在这儿再抄第三遍）。"""
    try:
        from qt_settings import KEEP_SHOTS_LOCKED, KEEP_SHOTS_OPEN
    except Exception:  # noqa: BLE001  单测里 `qt_settings` 没装上的时候
        return ""
    return KEEP_SHOTS_LOCKED if locked_ else KEEP_SHOTS_OPEN


__all__ = ["COUNTING", "LOCKED_TEXT", "NO_CLEAN", "KEEP_TAIL", "KEEP_TAIL_CONVERT", "KEEP_LEFT",
           "RECORDING_TAIL", "KEEP_LEFT_RECORDING", "CLEAN_LEFT_NOTE", "CLEAN_STUCK", "CLEAN_NONE",
           "CLEAN_LOCKED", "FOLDER_BUTTON", "size_text", "counted", "usage_desc", "clean_desc",
           "clean_confirm", "confirm_text", "clean_enabled", "button_text", "clean_result",
           "shots_data", "collect", "locked", "captures_dir", "keep_all_text"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

import qt_theme  # noqa: F401  `colors()` 那一套在它身上（`_Themed`）；留着给以后 `qt_theme.xxx` 用
from qt_settings import _Themed  # 主题那一套


class ShotsBlock(_Themed, QFrame):
    """设置页「截图」那一行或者「删除已识别完的截图」那一行（模板 1–5 行那个先画等的的壳里版）。

    `part` 三档：`"usage"`（共 N 张 + 路径 + 打开文件夹）、`"clean"`（说明 + 删除截图）、
    `"both"`（第 28–117 轮那一整块，测试和老调用用）。
    两块之间靠 `twin` 互相同步 —— 宿主只接 `clean` 那块（`qt_settings.shots_block()`），
    「共 N 张」那一块自己跟着更新。"""

    asked = Signal()          # 该去数了（showEvent 以后发一次；`qt_app.py:1233` 接的就是它）
    asked_folder = Signal()   # 打开文件夹那颗（`data.open_folder?which=captures`）
    asked_clean = Signal(str)  # 删除截图 → 确认框那段话（**页面级信号**，宿主在窗口那层弹）
    asked_delete = Signal(str)  # 确认完 → 真删（宿主接 `_press_clean_shots`）

    def __init__(self, parent=None, shots=None, locked_=False, part="both"):
        QFrame.__init__(self, parent)
        self.setObjectName("evoShots")
        self._shots = shots
        self._locked = bool(locked_)
        self._part = str(part)
        #: 另一块（`attach_block` 里互指）；`set_shots()` 打谁两块一起更新
        self.twin = None
        #: ⚠ 正在往另一块同步（两块互指，不拦就是 A→B→A→B 无限递归，第 118 轮写的时候踩了 991 层）
        self._syncing = False
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 6, 0, 6)
        box.setSpacing(3)
        #: 左边那一列：说明（+ 路径）。网页那边是 `.setting-text`，右边是 `.setting-actions`
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)
        self.usage = None
        self.path = None
        self.clean = None
        self.button = None
        if self._part in ("usage", "both"):
            #: `settings.html:394` `usage_desc(None)` + `:396` 那个 `.setting-path`
            self.usage = QLabel("")
            self.usage.setObjectName("evoShotsUsage")
            self.usage.setProperty("muted", True)
            self.usage.setWordWrap(True)
            self.usage.setAccessibleName("截图数量")
            left.addWidget(self.usage)
            self.path = QLabel(captures_dir())
            self.path.setObjectName("evoShotsPath")
            self.path.setProperty("muted", True)
            self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            left.addWidget(self.path)
        if self._part in ("clean", "both"):
            #: `settings.html:429` `clean_desc(None, shots_locked)`
            self.clean = QLabel("")
            self.clean.setObjectName("evoShotsClean")
            self.clean.setProperty("muted", True)
            self.clean.setWordWrap(True)
            self.clean.setAccessibleName("可以删除的截图")
            left.addWidget(self.clean)
            #: `settings.html:434` 那颗 `btn btn-danger`「删除截图」
            self.button = QPushButton(button_text(shots, self._locked))
            self.button.setObjectName("evoDanger")
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.button.setProperty("_evo_hand_cursor", True)
            self.button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.button.clicked.connect(self._press)
            self.button.setFixedWidth(96)
        row.addLayout(left, 1)
        if self.button is not None:
            #: 说明高的时候按钮对齐第一行（网页那边 `.setting` 是 `align-items: center`，
            #: 说明一长就整体往下 —— 第 112 轮抓图上对不齐，先按顶对齐）
            row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(row)
        self.refresh()

    # ---------- 状态 ----------
    def shots(self):
        return self._shots

    def part(self):
        return self._part

    def busy(self):
        """还没数完（数不出来、或者 `collect()` 回了 `error`）。"""
        return not counted(self._shots) and not self._locked

    def error(self):
        """`collect()` 数挂时那句（`:147`），数好了是 None。"""
        return (self._shots or {}).get("error")

    def set_shots(self, shots, locked_=None):
        self._shots = shots
        if locked_ is not None:
            self._locked = bool(locked_)
        self.refresh()
        #: 两块共用一份数据（模板那三行本来就是一次 `/settings/shots` 一起换的）
        if self.twin is not None and self.twin is not self and not self._syncing:
            self._syncing = True
            try:
                self.twin.set_shots(shots, locked_)
            finally:
                self._syncing = False
        return self

    def refresh(self):
        """三处字 + 按钮能不能点 + 读屏那个「还在数」（模板 `:7` / `:13` 那个 `aria-busy`）。"""
        if self.usage is not None:
            #: ⚠ 第 120 轮：读屏那句跟着**字**走，不跟 `busy()` 走 —— `busy()` 认 `locked`
            #: （锁住就不算「还在等」，`:429` clean 那一支是对的），可 `usage_desc` **不看 locked**
            #: （模板 `:394` 那个宏只收 `shots`，`:7` 那个 `aria-busy` 也是 `not shots`）——
            #: 用源码运行时锁住了，那一行还是写「正在统计…」，读屏就得跟着念「正在统计」
            text = usage_desc(self._shots)
            self.usage.setText(text)
            self.usage.setAccessibleDescription(COUNTING if text == COUNTING else "")
        if self.path is not None:
            self.path.setText(captures_dir())
        if self.clean is not None:
            self.clean.setText(clean_desc(self._shots, self._locked))
            self.clean.setAccessibleDescription(COUNTING if self.busy() else "")
        if self.button is not None:
            self.button.setEnabled(clean_enabled(self._shots, self._locked))
        return self

    def _press(self):
        """「删除截图」那颗：还没数完就先去数，数完了弹确认框。

        ⚠ 第 118 轮以前是 `clicked.connect(self.confirm)` —— `confirm()` 回一个字符串，
        **谁也不接**（模板 `:33` 那段 `data-confirm` 白拼了）。确认框走 `asked_clean`
        这个页面级信号（简报第 3 条：模态框别弹在子控件里）。"""
        if self.busy():
            self.asked.emit()
            return ""
        text = self.confirm()
        if text:
            self.asked_clean.emit(text)
        return text

    def confirm(self):
        """确认框那段话（模板 `:29-33`）。没数完的时候是空串（按钮本来是灰的）。"""
        if self.busy():
            return ""
        return clean_confirm(self._shots)

    def delete_now(self):
        """真删（`/settings/clean-shots` 那个路由的壳里版）：发 `asked_delete`，宿主去删再重数。"""
        text = self.confirm()
        self.asked_delete.emit(text)
        return self.shots()

    def apply_theme(self):
        colors = self.colors()
        muted = colors.get("muted") or colors.get("text") or "#888888"
        for one in (self.usage, self.path, self.clean):
            if one is not None:
                one.setStyleSheet(f"color: {muted}; font-size: 11px;")
        return self


def clean_dialog(parent, text):
    """确认框（`clean_confirm` 那三行）。**宿主弹**（简报第 3 条：`exec()` 弹在子控件里会卡死
    `qt_dead` / `run_all` 逐颗按的时候），接 `asked_clean` 那一头用它。

    两个按钮照网页那个 `confirm()`：删除 / 取消。回 True 就删。"""
    box = QMessageBox(parent)
    box.setObjectName("evoShotsConfirm")
    box.setWindowTitle("删除已识别完的截图")
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
    box.button(QMessageBox.StandardButton.Ok).setText("删除截图")
    box.button(QMessageBox.StandardButton.Ok).setDefault(True)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return box


def shots_pair(section):
    """数据栏那两块 `(usage, clean)`；只挂了一块就回 `(那一块, None)`。"""
    pair = getattr(section, "_shots_pair", None)
    if pair:
        return tuple(pair)
    return (getattr(section, "_shots_usage", None), getattr(section, "_shots", None))


def attach_block(page, shots=None, locked_=False):
    """塞进设置页数据栏：**usage 那块挂在「截图」那一行下面，clean 那块挂在
    「删除已识别完的截图」那一行下面**（`settings.html:391-437` 就是相邻两行）。

    第 118 轮以前只挂一块、挂在 `clean_shots` 下面 → 「共 N 张」跑到删除那一行去了，
    「截图」那一行只剩名字、`captures_dir` 那个路径和「打开文件夹」全丢。

    ⚠ `_hide_taken()`（`qt_settings.py`）把挂了块的那一行**自己那颗按钮收掉** —— usage 那块里
    从来没有那颗「打开文件夹」（`asked_folder` 声明了、`qt_app` 也接了，**就是没人 emit**：
    第 119 轮 `tools/qt_dead.py` 逐颗按的时候按不到它）。第 119 轮的解法是**别收那一行**：
    `captures` 挂 `keep_control=True`，网页那边那颗「打开文件夹」本来就在行里
    （`settings.html:400`），行上那颗由 `qt_settings` 自己的按钮派发接 `_press_captures`。
    `clean_shots` 那一支照旧收掉（那一行右边是 `<form>` 里的 `clean_button`，块里那颗带确认框）
    第 84 轮那个坑还在：不能自己 `grid.addWidget(box, indexOf(行) + 1, 0)`，
    `clean_shots` 是第 5 行、+1 = 6 正好是 `clear`（清空全部数据）那一行，两块会叠在同一个格子里。
    现在只记「挂在哪个键下面」，位置由 `restack()` 统一排。

    回 clean 那一块（宿主 `shots_block()` / 老测试拿的都是它，`.clean` / `.button` 在它身上）。"""
    section = getattr(page, "pages", {}).get("data")  # __new__ 出来的 SettingsPage 没有 pages（第 28 轮那条测试）
    if section is None:
        return None
    usage = ShotsBlock(section, shots, locked_, part="usage")
    clean = ShotsBlock(section, shots, locked_, part="clean")
    usage.twin = clean
    clean.twin = usage
    section.add_under(usage, "captures", keep_control=True)  # 第 119 轮：那一行自己的按钮留着
    section.add_under(clean, "clean_shots")
    section._shots = clean  # 留着给测试和 apply_theme（QGridLayout 不能直接迭代）
    section._shots_usage = usage
    section._shots_pair = (usage, clean)
    clean._usage = usage
    usage._clean = clean
    clean.apply_theme()
    usage.apply_theme()
    return clean


__all__ += ["ShotsBlock", "attach_block", "clean_dialog", "shots_pair"]