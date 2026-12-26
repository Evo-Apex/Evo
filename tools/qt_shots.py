"""壳里九页各截一张真窗口图（第 84 轮）。

`qt_audit.py` 数的是控件数、文本数、按钮数 —— 数得出「这一页少了 40 个控件」，
数不出「卡片顶到边了」「两列错位」「中文字变成豆腐」。那三样只有**画出来**才看得见，
而离屏（`QT_QPA_PLATFORM=offscreen`）那条路 `win.grab()` 出来的中文全是方块：
离屏平台没有字体配置，`QFontDatabase` 找不到目录（审计输出里那句
`QFontDatabase: Cannot find font directory …` 就是它）。

所以这一趟**不开离屏**：建一个真的窗口摆在屏幕上（不抢鼠标、不抢焦点、不 `SetForegroundWindow`，
只 `show()`），一页一页 `show_page` 过去，`win.grab()` 存 PNG。真窗口走的是真字体、
真样式表、真 DPI，和玩家看到的一张脸。

    python tools/qt_shots.py                       # 九页 → %TEMP%\\evo-shots
    python tools/qt_shots.py --keys overview stats  # 只截这两页
    python tools/qt_shots.py --out D:\\shots --width 1920

⚠ 会真建一个窗口，屏幕上闪一下。跑完 `win.close()`。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import code_path  # noqa: E402,F401  tools/ → code_path → code/

ALL = ["overview", "matches", "recordings.page", "stats", "packs.page", "esports.page",
       "tools.page", "feedback.page", "settings.page"]
#: 第 120 轮：`ALL` 那九项是 `code/nav.py:11 NAV` 那九项；`account.page` 不在 NAV 里
#: （侧边栏账户那一行 `qt_app.open_account()` 才建），但 `qt_app.py:932` 确实把它塞进
#: `self._pages`，所以它也是一页 —— `--only account.page` 认。
#: ⚠ 校验就按这两份名单：**建窗之前**就报「没有这一页」，别让一个鬼页名悄悄走成
#: 「切不过去、截的是上一页」（`qt_copy --keys` 那个 `_recordings_watch_events.html` 同一个坑）
#: `messages` 第 14 个模板（`messages.html` 87 行），不在 NAV 九项里 —— 侧边栏铃铛那一支进。
#: ⚠ 骨架那一层要 pump：`show_page("messages")` 第一次返回 `True`（摆 `ComingPage`）+
#: **两层** `QTimer.singleShot(0)` 才建真页（`qt_app.py:1275` 那个 `key.split(".")[0] == "messages"`）
EXTRA = ["account.page", "messages", "ask"]
PAGES = ALL + EXTRA
#: ⚠ `ask` 不是页，是 `qt_ask.AskDialog`（第一运行那一族，`qt_app._ask_first_run()` 挂在
#: `singleShot(0, …)` 上弹的）。第 120 轮 lead 那趟要拍它，所以进名单、循环里单独一支
DIALOGS = {"ask"}


def _nav_buttons(page):
    """这一页**自己**的导航：`objectName == "evoNav"` 那些按钮（设置那九栏、电竞那三页），
    再加上整张卡是按钮那一族（工具页那四张 `ToolCard`）。"""
    import qt_audit  # noqa: PLC0415
    from PySide6.QtWidgets import QPushButton, QWidget  # noqa: PLC0415

    out = [b for b in page.findChildren(QPushButton) if b.objectName() == "evoNav"]
    # ⚠ 第 85 轮：数据页那三个 tab（我的 / 全体玩家 / 赛季，`_stats_tabs.html`）是
    # `QPushButton`、objectName 是 `evoRange` —— 上面那条只认 `evoNav`（设置那九栏、
    # 电竞那三页），于是 `--nav --keys stats` 一个 tab 都没点到，只捞到一个
    # `QLabel`（工具页那一族），三张图变一张
    for box_name in ("evoStatsTabs",):
        for box in page.findChildren(QWidget):
            if box.objectName() == box_name:
                out += [b for b in box.findChildren(QPushButton) if b.isCheckable()]
                break
    # ⚠ 第 85 轮：`scan_clickable` 那一支原来把 `QAbstractButton` **整个跳过**
    # （「整张卡那一族」只要非按钮的）—— 开箱页 14 个可点的全是 QPushButton，
    # 于是 `--nav --keys packs.page` 一个都没捞到、**0 张图**，输出还只有一行
    # 「0 张 → …」不报错（反馈页同一个毛病）。现在按钮也收，按 id 去重
    if out:
        # ⚠ 第 108 轮：**有那一栏就只点那一栏**。设置页 9 个 `evoNav` + 21 个别的可点
        # （识别那一节的击杀 / 助攻 / 击倒 / 成盒 / 被扶起 / 试录 / 测试麦克风 / 浏览… 全是
        # `isCheckable()` 或整张卡可点），`scan_clickable` 一进来就把 30 个全收走 ——
        # 30 张图里 24 张停在「关于 Evo」（点了别的按钮那一栏不动），
        # 文件名还是「击杀」「无字」（名字取的是**卡里第一个有字的 QLabel**）。
        # 那一栏本来就是 `_nav_buttons` 第一支要找的东西
        return out
    seen = {id(b) for b in out}
    for w in qt_audit.scan_clickable(page):
        if not hasattr(w, "clicked") or id(w) in seen:
            continue
        out.append(w)
        seen.add(id(w))
    return out


def _is_link(button) -> bool:
    """这一颗是不是「甩给系统浏览器」的外链（工具页那两条 ↗）。

    ⚠ 第 112 轮：`--nav` 掉到 `scan_clickable` 那一档时会连它们一起点，`os.startfile` 当场
    开浏览器 —— 尺子在维护者的机器上真开了两个窗口。判据两条：按钮自己的字带 ↗，
    或者旁边那个标签带 ↗（整张卡是按钮那一族，字不在按钮里）。"""
    from PySide6.QtWidgets import QLabel  # noqa: PLC0415
    for source in (button,):
        try:
            if "↗" in str(source.text() or ""):
                return True
        except Exception:  # noqa: BLE001
            pass
    from PySide6.QtWidgets import QAbstractButton  # noqa: PLC0415

    cell = button.parentWidget()
    for _ in range(3):
        if cell is None:
            break
        inside = cell.findChildren(QAbstractButton)
        if len(inside) > 4:
            # ⚠ 第 112 轮：这一格是**一整栏**（设置页左边那九栏）或者整页 ——
            # 里面那些 ↗（「关于 Evo」那一节的支持我 / 官网）**跟这颗没关系**。
            # 原来一路往上找三层，设置页九颗全被判成外链、`--nav --keys settings.page`
            # 直接 **0 张**（九页那一趟还好，九栏都在别的层）
            break
        for one in cell.findChildren(QLabel):
            if "↗" in one.text():
                return True
        cell = cell.parentWidget()
    return False


def _walk_nav(win, app, key, page, out, args, pump) -> list:
    """导航挨个点一遍，每格截一张。点完那一格要回到原处再点下一格（有些导航点了会换层）。"""

    buttons = _nav_buttons(page)
    # 设置页那种一栏几十颗按钮的，挨个点一遍能截出上百张 —— 给个上限
    if getattr(args, "nav_limit", 0):
        buttons = buttons[:int(args.nav_limit)]
    # ⚠ 第 112 轮：`--nav` 那一支会掉到 `scan_clickable` 那一档（没有 evoNav 那一栏的页），
    # 工具页于是把 25 张卡 + 2 条外链全点了一遍 —— 「EA App 帮助 ↗」「Apex 故障排查 ↗」
    # 是 `os.startfile`，**量尺子在维护者的机器上真开了两个浏览器**。带 ↗ 的跳过
    buttons = [b for b in buttons if not _is_link(b)]
    made = []
    for index, button in enumerate(buttons):
        win.show_page(key)
        page = settle(app, win, pump) or page
        pump(app, 250)
        try:
            button.click()
        except Exception:  # noqa: BLE001  整张卡那一族没有 click()
            widget = getattr(button, "_card", button)
            try:
                widget.clicked.emit()
            except TypeError:
                widget.clicked.emit(getattr(widget, "endpoint", lambda: "")())
        pump(app, 350)
        shot = win.current_page()
        target = shot if args.viewport else _tall(shot)
        pump(app, 60)   # `_tall` 可能 setFixedHeight，等布局跑一遍
        text = ""
        for attr in ("text", "title", "key", "endpoint"):
            value = getattr(button, attr, None)
            try:
                text = (value() if callable(value) else value) or ""
            except Exception:  # noqa: BLE001
                text = ""
            if text:
                break
        if not text:  # 整张卡是按钮那一族没有 text()：找卡里第一个标签
            for label in button.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel):
                if label.text().strip():
                    text = label.text().strip()
                    break
        # ⚠ `QLabel.text` 是方法、上面那一支 `callable(value)` 会调它；但**没有 text 的控件**
        # 会掉到 `title` / `key` / `endpoint` 那一串，`QPushButton.title()` 也是方法 ——
        # 统一在这里 str() 一次，不然文件名变成 `stats__<PySide6...QLabel(0x21..).png`
        if callable(text):
            try:
                text = text()
            except Exception:  # noqa: BLE001
                text = ""
        text = str(text).strip()
        if not text:
            # ⚠ 第 112 轮：`evoTextLink` 那一族整张卡是按钮、字在**旁边的 QLabel** 上
            # （不在按钮里），`findChildren(QLabel)` 一个都捞不到 → 25 张图文件名全是
            # 「无字」「无字_6」…25 个，谁也看不出是哪张卡。往上找三层的格子里第一个有字的标签，
            # 还没有就退到序号（至少 25 张图各不相同、能对上第几张）
            from PySide6.QtWidgets import QLabel  # noqa: PLC0415
            cell = button.parentWidget()
            for _ in range(3):
                if cell is None:
                    break
                for one in cell.findChildren(QLabel):
                    if one.text().strip():
                        text = one.text().strip()
                        break
                if text:
                    break
                cell = cell.parentWidget()
        text = text.strip() or f"{index + 1:02d}"
        # ⚠ 第 84 轮：原来截 10 个字符 —— 工具页那四张卡走的是 `endpoint()`
        # （tools.apex_settings / tools.apex_help），两个截完都是「tools.apex」，
        # **后一张把前一张覆盖了**（`--nav` 报 4 张、目录里只有 3 个文件）。
        # 现在留全名、重名的加个序号
        # ⚠ 再兜一道：`text` / `title` / `key` / `endpoint` 四个都没取到字的时候，
        # `str(text)` 可能是个控件的 repr（`<PySide6.QtWidgets.QLabel(0x2165…)>`）——
        # 数据页那个可点的 QLabel 就落在这儿，文件名变成 `stats__<PySide6…QLabel(0x.png`
        tag = str(text).split("<", 1)[0].replace("/", "·").replace(" ", "").replace(":", "_")[:28].strip()
        tag = tag or "无字"
        name = f"{str(key).replace('.', '_')}__{tag}"
        if any(one[0] == name for one in made):
            name = f"{name}_{len(made)}"
        path = out / f"{name}.png"
        target.grab().save(str(path))
        made.append((name, path, target.width(), target.height()))
        print(f"  {name:<28} {target.width():>4}×{target.height():<5} → {path}", flush=True)
        win.show_page(key)
        pump(app, 120)
    return made


#: 整页那一档最高截多高（像素）。反馈页那条列表几千条，`_tall` 量到 56079 ——
#: 一张 56079 高的 PNG，肉眼看要来回滚，审图工具又不是存档工具
TALL_MAX = 6000


def _tall(page):
    """这一页里**最高的那个滚动内容**：`win.grab()` 只画看得见的 826 高，
    六维图、当前地图那些在下面的就切掉了。滚动区里那个 widget 是整页的真身。"""
    from PySide6.QtWidgets import QScrollArea  # noqa: PLC0415

    best, best_h = page, page.height()
    wide = None  # 超过 TALL_MAX 的那个滚动区本身（见下面）
    #: ⚠ 第 120 轮：**窄栏不算「这一页的真身」**。设置页第 119 轮加了右列三列骨架
    #: （`132px minmax(0,1fr) minmax(260px,320px)`，右列 `SIDE_W=300` 自己套一层 `QScrollArea`）——
    #: 那个右列内容件 302×1005，比中间那一栏高，`_tall` 按「最高」挑就挑中它，
    #: 于是 `settings.page` 那张图拍出来是**光右列**（关于 / 贡献者 / 官方合作 / 特别鸣谢 / 收支公示），
    #: 宽 302。中间那一栏才是这一页。按宽度筛：不到页宽一半的滚动区是侧栏，跳过
    min_wide = page.width() * 0.9
    for area in page.findChildren(QScrollArea):
        inner = area.widget()
        # ⚠ 第 85 轮：`QStackedWidget` 里**没显示的那一层**也算 `QScrollArea` 的子孙 ——
        # 数据页三个 tab（我的 / 全体玩家 / 赛季）叠在一个 stack 里，点「赛季」以后
        # `stack.currentIndex() == 2`（探针打了），可 `_tall` 找到的是**隐藏着的**
        # 「我的」那一层（3473 高），`target.grab()` 抓的就是它 ——
        # 三张图内容一模一样。只认看得见的
        #: ⚠ 第 121 轮第二道闸（agent-4 量的电竞页）：高差不到 40 像素的不算「更高」。
        #: `best_h` 从 `page.height()` 起跳，电竞页 `evoEsScroll.widget()` 840×**699**、
        #: 整页 826 —— 差 127 换得上，那一趟内容比 826 高几个像素就换了，
        #: 拍出来 828 宽**光右列**（左列那 132 像素电竞导航整条被切掉）
        if inner is None or inner.height() <= best_h + 40 or not inner.isVisible():
            continue
        if inner.width() < min_wide:
            continue  # 右列 / 侧栏那种窄栏（第 120 轮 0.5 → 第 121 轮 0.9：828/1064 = 0.78）
        if not area.isVisible():
            continue
        best, best_h = inner, inner.height()
        if best_h > TALL_MAX:
            wide = area
    if best is not page and best.height() > TALL_MAX:
        # ⚠ 第 85 轮：反馈页那条列表 `_tall` 量到 56079 高。裁到 6000 以后抓出来是
        # **一片空**（只有一行行的边框）—— 滚动区里那个 widget 的 `grab()` 只画
        # backing store 里已经有的那一块，6000 高里只有视口那 866 画过。
        # 超长的就退回**滚动区本身**（抓看得见的那一屏，内容是对的）
        return wide if wide is not None else best
    return best


def _pick_db(data: str) -> str:
    """缺省那个库挑**有局的**那一个（第 120 轮）。

    原来一句 `Path(data) / "evo.db"` —— 验收库 `%TEMP%/evo-audit` 的布局是**两个** `evo.db`：
    根上那个 20 局（2 账号 / 6 批开箱 / 段位 II,I），`data/` 那个是 `storage` 平时读的那一份、
    **空的**。于是默认那一趟九张图全是空态：数据页只有「Evo 当前还没有任何对局记录」一条横幅、
    总览页那张六维图是 locked、四张表一个字都没有 —— 而九页抓图这一把尺子存在的理由就是
    **照着有数据的页面对模板**。`--db` 给过了就照给的用，`qt_audit.set_data_dir()` 那一档
    也是 `--db` 才走（`:417`）。"""
    import sqlite3  # noqa: PLC0415

    def _rows(path):
        try:
            with sqlite3.connect(path) as conn:
                return int(conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0])
        except Exception:  # noqa: BLE001  没有库 / 没有 matches 表
            return -1

    for cand in (Path(data) / "data" / "evo.db", Path(data) / "evo.db"):
        if cand.is_file() and _rows(str(cand)) > 0:
            return str(cand)
    return str(Path(data) / "evo.db")


def pump(app, times: int = 250) -> None:
    for _ in range(times):
        app.processEvents()
        time.sleep(0.001)


def settle(app, win, pump, rounds: int = 40) -> object:
    """切过去那一页**真建好了**没有：懒建的页先摆一张 `ComingPage` 骨架、两层 `singleShot`
    才把控件树换进来（`qt_app._swap_in`），`show_page` 返回的时候树上还只有那张骨架。

    ⚠ 第 85 轮抓图栽在这上面：`--keys matches.page` 截出来是那张骨架 ——
    整张图一行字「…加 --panel-url 就能在浏览器里打开它。」，看着像战绩页空的。
    判据是 `current_page()` 的类名不再是 `ComingPage`（`--nav` 那一支点的是按钮、
    按钮自己会触发换页，所以那边不受影响）。

    ⚠ 第 85 轮第二刀：光 `processEvents()` 不管用 —— 换页是**两层** `QTimer.singleShot(0, …)`
    （`show_page` → `_defer_build` → `_swap_in`），`processEvents()` 只处理已经投递到队列的
    事件，`singleShot(0)` 要等事件循环转一圈才排进去。实测 `matches.page` 连 pump
    7200 次（每次 1200 个 `processEvents`）还是 `ComingPage`。所以每轮除了 pump 还
    `app.sendPostedEvents(None, 0)` 把投递中的 timer 事件冲一遍，最多 30 轮；
    真建不出来（`_make_page` 抛穿）就把当时那一页交回去，图上看得见是骨架也不至于猜""",
    page = None
    for _ in range(rounds):
        page = win.current_page()
        if page is not None and type(page).__name__ != "ComingPage" and getattr(page, "_loaded", True):
            break
        pump(app, 40)
        try:
            app.sendPostedEvents(None, 0)
        except TypeError:  # 老 PySide6 的签名
            app.sendPostedEvents()
    return page


class _FlaskTrap:
    """这一趟有没有**把 Flask 踩响过**（第 112 轮）。

    抓图那一支把每个可点的东西都点一遍，很多处外面是 bare `except` —— 踩了 Flask 也不出声，
    只是那一下什么都没发生（战绩页那颗收藏星星就是这么被漏掉的：`qt_flask --click` 按的是
    页面级按钮，行里那颗够不着）。所以把 stderr 接一份，数
    「Working outside of application context」出现几段，末尾连着栈打出来。"""

    NEEDLE = "Working outside of application context"

    def __init__(self, stream):
        self._stream = stream
        self.hits: list[str] = []
        self._buf: list[str] = []

    def write(self, text):
        self._stream.write(text)
        try:
            self._stream.flush()
        except Exception:  # noqa: BLE001
            pass
        for line in str(text).splitlines():
            self._buf.append(line)
            if self.NEEDLE in line:
                start = 0
                for i in range(len(self._buf) - 1, -1, -1):
                    if "Traceback (most recent call last)" in self._buf[i]:
                        start = i
                        break
                frames = [x.strip() for x in self._buf[start:]
                          if 'File "' in x or "in " in x]
                own = [x for x in frames if "code" in x]
                self.hits.append(" ← ".join(x.split(" in ")[-1] for x in own[-6:]) or "（全是库里的帧）")
                self._buf = []
        return len(text)

    def flush(self):
        self._stream.flush()


def _ask_dialog(app, win, pump):
    """第一运行那一族那个对话框（第 120 轮）。没有就 `win._ask_first_run()` 弹一个。

    ⚠ 认类型靠**类名**不靠 import：`tools/qt_shots.py` 和 `code/qt_shots.py` 同名（铁律 11），
    在这儿 `import qt_ask` 是安全的（`qt_ask` 不叫 `qt_shots`），但顶层 widget 里捞一把
    更省事，也不给这个文件多一条 import 规矩。
    """
    from PySide6.QtWidgets import QDialog  # noqa: PLC0415

    def find():
        for widget in app.topLevelWidgets():
            if type(widget).__name__ == "AskDialog" and isinstance(widget, QDialog):
                return widget
        return None

    got = find()
    if got is None and hasattr(win, "_ask_first_run"):
        win._ask_first_run()
        pump(app, 400)
        got = find()
    #: ⚠ 第 120 轮：`box.grab()` 抓到一个 520×320 **全黑**的图（1153 字节）—— 那个对话框
    #: 是 `_ask_first_run()` 里 `show()` 出来的，`find()` 一捞到就抓，backing store 还没画。
    #: `raise_()` + 两轮 `repaint()` + **抓两遍**（第一遍逼它画、第二遍才是干净的）
    if got is not None:
        got.raise_()
        got.repaint()
        pump(app, 120)
        got.repaint()
        pump(app, 60)
    return got


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="九页各截一张真窗口图")
    parser.add_argument("--keys", nargs="*", default=ALL, help="要截哪几页（缺省九页）")
    parser.add_argument("--only", nargs="*", default=None,
                        help="= `--keys`，第 120 轮加的名字（认逗号：`--only recordings.page,settings.page`）。"
                             "页名不在名单里就报一行 ⚠ + 最像的几个，**建窗之前**就退，不白闪一次窗口")
    parser.add_argument("--list", action="store_true",
                        help="把认的页名打一遍就退（NAV 九项 + 账户页）")
    parser.add_argument("--db", default="", help="库（缺省 EVO_DATA_DIR/evo.db）")
    parser.add_argument("--out", default=os.path.expandvars(r"%TEMP%\\evo-shots"))
    parser.add_argument("--viewport", action="store_true", help="只截看得见的这一屏（缺省截整页）")
    parser.add_argument("--nav-limit", type=int, default=60,
                        help="--nav 那一支最多点多少颗（0 是不限）")
    parser.add_argument("--nav", action="store_true",
                        help="这一页**自己**的导航挨个走一遍：设置那九栏、电竞那三页、"
                             "工具那四张卡。每走一格截一张，名字后面加那一格的名字")
    parser.add_argument("--theme", default="dark", choices=("dark", "light"),
                        help="抓图前把窗口切到哪一套（缺省深色）")
    parser.add_argument("--no-exit", action="store_true",
                        help="末尾不要 `os._exit(0)`，`return 0` 回来 —— 别的尺子调它的时候用"
                             "（`qt_bgcheck.py` 抓完还要量像素）。⚠ 那些抓图线程会陪着走一段")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=860)
    args = parser.parse_args(argv)

    # -------------------------------------------------- 页名校验（第 120 轮）
    if args.list:
        for key in PAGES:
            mark = ("（NAV）" if key in ALL else
                    "（对话框，不是页：`_ask_first_run()` 弹的）" if key in DIALOGS else
                    "（不在 NAV，`open_account()` 才建）")
            print(f"  {key:<16} {mark}")
        return 0
    #: `--only` 是 `--keys` 的别名，顺手认逗号分隔（`--only a,b` 一颗当两页）
    wanted = args.only if args.only is not None else args.keys
    wanted = [piece for key in wanted for piece in str(key).split(",") if piece.strip()]
    wanted = [key.strip() for key in wanted] or list(ALL)
    import difflib  # noqa: PLC0415

    ghost = {}
    for key in list(wanted):
        if key not in PAGES:
            near = difflib.get_close_matches(key, PAGES, n=3, cutoff=0.6)
            ghost[key] = near
            print(f"  ⚠ 没有这一页：{key}" + (f"（最像的：{'、'.join(near)}）" if near else ""))
            wanted.remove(key)
    if not wanted:
        print("  → 一个都没对上，退（名单：`--list`）")
        return 1

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ.pop("QT_QPA_PLATFORM", None)  # **真窗口**：离屏那条路中文是豆腐

    data = os.environ.get("EVO_DATA_DIR") or str(Path(os.path.expandvars("%LOCALAPPDATA%")) / "Evo")
    db = args.db or _pick_db(data)
    import qt_app  # noqa: PLC0415
    import qt_audit  # noqa: PLC0415

    # ⚠ `--db` 落在别的数据文件夹（验收库 `%TEMP%/evo-audit`）时，`paths` 那一套也得跟着指过去：
    # `paths` 一导入就定下 `DATA_DIR`，`--db` 是后来才给 `qt_app.build` 的 ——
    # 不指过来就是「库满、`settings.json` 空」，六维图走 locked、消息 0 条（`qt_audit.set_data_dir`）
    if Path(db).is_file():
        #: ⚠ `set_data_dir()` 收的是**库的父目录**、不是 `EVO_DATA_DIR`：`storage.DB_PATH` 跟着它
        #: 变成 `<父目录>/evo.db`。验收库那个布局里两个 `evo.db`（根上 20 局、`data/` 那个空的），
        #: 给 `EVO_DATA_DIR` 就还是回到 `data/evo.db` 那个空库 —— 第 120 轮 `_pick_db()` 挑中了
        #: 也白挑，九页照旧全空态
        qt_audit.set_data_dir(Path(db).parent)

    app, win = qt_app.build(["--db", db, "--theme", args.theme])
    win.resize(args.width, args.height)
    win.show()
    pump(app, 400)

    trap = _FlaskTrap(sys.stderr)
    sys.stderr = trap
    made = []
    for key in wanted:
        # ------------------------------------------------------------ 对话框那一支（第 120 轮）
        if key in DIALOGS:
            box = _ask_dialog(app, win, pump)
            if box is None:
                print(f"  {key:<16} ⚠ 没弹出对话框（`_ask_first_run()` 那一支没跑？）")
                continue
            #: ⚠ 库里的题**都答过**时 `stack` 停在第 0 页 —— 那是搬家那一页（`MoveBanner`，
            #: 没有 job → 里面 17 个控件全 `isVisible()==0`），抓出来一张 1153 字节的空图。
            #: 抓之前翻到最后一页（题目那一页），第 120 轮量出来这么翻才有东西
            stack = getattr(box, "stack", None)
            if stack is not None and stack.count() > 1 and stack.currentIndex() == 0:
                stack.setCurrentIndex(stack.count() - 1)
                pump(app, 200)
            pump(app, 60)
            box.grab()          # 第一遍只为了逼它画（第 120 轮那张全黑的 1153 字节 PNG）
            pump(app, 60)
            pix = box.grab()
            path = out / f"{key}.png"
            pix.save(str(path))
            made.append((key, path, box.width(), box.height()))
            #: ⚠ 第 120 轮量到的：库里的题**都答过**的时候 `qt_ask.ask_dialog()` 还是弹一个
            #: （搬家那一页 `stack` 第 0 页，`MoveBanner` 里没有 job → 里面全 `isVisible()==0`），
            #: 抓出来就是 520×320 一张 1153 字节的空图。不是抓法的问题 —— `render()`、
            #: `grab(rect)`、`screen.grabWindow(winId)` 三条路都是空的，睡 2 秒也一样
            stack = getattr(box, "stack", None)
            where = (f"stack {stack.currentIndex()}/{stack.count() - 1}"
                     if stack is not None and hasattr(stack, "currentIndex") else "?")
            light = "  ⚠ 不到 3 KB —— 这一屏多半是空的（`ask_dialog()` 没题可问，" \
                    "停在搬家那一页；想看题目那一页先拿一个没答过的库）" if path.stat().st_size < 3000 else ""
            print(f"  {key:<16} {box.width():>4}×{box.height():<5} {where} → {path}{light}", flush=True)
            continue
        #: ⚠ 账户页不在 `self._pages` 里（`qt_app.py:932` 那一句在 `open_account()` 里），
        #: 直接 `show_page("account.page")` 只会摆一个 `ComingPage` 骨架 —— 先问它要一次
        if key not in getattr(win, "_pages", {}) and hasattr(win, "open_account"):
            win.open_account()
            pump(app, 200)
        win.show_page(key)
        pump(app, 350)
        page = settle(app, win, pump)
        if args.nav:
            made += _walk_nav(win, app, key, page, out, args, pump)
            continue
        name = str(key).replace(".", "_")
        path = out / f"{name}.png"
        target = _tall(page) if not args.viewport else page
        pump(app, 60)
        target.repaint()      # 上一栏那一块残影留在 backing store 里（第 84 轮量到过）
        pix = target.grab()
        pix.save(str(path))
        made.append((key, path, target.width(), target.height()))
        print(f"  {key:<16} {target.width():>4}×{target.height():<5} → {path}", flush=True)

    win.close()
    pump(app, 30)
    sys.stderr = trap._stream
    print(f"\n{len(made)} 张 → {out}")
    if trap.hits:
        print(f"\n⚠ 这一趟踩响了 Flask 的栈 {len(trap.hits)} 段"
              f"（第 110 类：`qt_*.py` 调到 `panel_*.py` 里要应用上下文的地方，"
              f"外面 bare except 吞掉 → 那一下什么都没发生）：")
        for one in trap.hits[:12]:
            print(f"   · {one}")
    else:
        print("\n✅ 没有一段「Working outside of application context」的栈")
    sys.stdout.flush()
    sys.stderr.flush()
    # ⚠ 第 112 轮：`--nav --keys matches` 走到「看录像」那一颗会真起 QMediaPlayer / 起流探针线程，
    # `win.close()` 之后进程**收不了尾**（挂在那儿不退出，20:33 那一趟和这一趟都是）。
    # 这把尺子没有别的事要干了：冲干净两个流以后 `_exit`，别陪那些线程
    # （`--no-exit`：`qt_bgcheck` 那一支还要接着量像素，硬退会把它一起带走）
    if getattr(args, "no_exit", False):
        sys.stdout.flush()
        sys.stderr.flush()
        return 0
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())