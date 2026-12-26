# -*- coding: utf-8 -*-
"""每页扫「按下去什么都没发生」的按下件（2026-12-22 第 109 轮）。

`tools/qt_place.py` 数的是「挂上去没摆进去」和「空字的按下件」，
`tools/qt_complete.py` 数的是活着的类和素材，`tests/test_qt_smoke.py` 点的是
**51 颗**（每个页面挑一颗代表）。三把都不问一件事：

> 这颗按钮点下去，**界面变了没有**？

第 109 轮那一批全是这一类：`CloudCard` 四个信号声明了没人接（四颗按钮全死）、
`PlayerBar.quality` 永远 `setEnabled(False)`、`ToolsLaunchPage._dialog(kind)` 两个弹窗
永远是空的、`RecordCardDelegate._ask` 一个闸门只关不开。

**为什么不能只数 `receivers()`**：`FilterSeg` 那一族每个 item 自己一个 `clicked` 都不接，
是**父级**那个 seg 发 `changed`、页面接 `changed`；自定义信号的名字
`receivers()` 又枚举不出来（PySide 只认 `receivers("clicked()")` 这种）。
数接收者要么漏（自定义信号）要么误判（父级接的），所以这里直接**按下去看变没变**：

- 快照 = 窗口和页面那一棵树的可见控件数 + 前 40 条可见文字 + 页面高 + 顶层可见窗口的数
- 按一颗 → 泵 6 轮事件 → 再快照 → 不一样就算「活着」
- 每颗按完发一个 `Esc` 关掉可能弹出来的对话框/菜单，再回那一页

⚠ 用**库的副本**跑：反馈页那 1519 颗投票按钮是真的会写库的（`evoFbVote`）。
`--db` 给真库时复制到 `%TEMP%/qt-dead-<pid>/evo.db`。

⚠ 鼠标规矩：全在进程内（`btn.click()` 走 `QApplication.sendEvent`），
不 `SetForegroundWindow`、不 `SetCursorPos`、不 `mouse_event`。

用法：

    python tools/qt_dead.py --db %TEMP%/evo-audit/evo.db
    python tools/qt_dead.py --keys stats  --verbose
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

#: ⚠ **`code/` 排前面**：`tools/` 里也有一个 `qt_shots.py`（截图那把尺子），
#: 排后面的话 `qt_settings.attach_shots()` 里那句 `import qt_shots` 会拿到**尺子**那个
#: 半吊子模块（没有 `attach_block`）—— 设置页建到一半 `AttributeError`，
#: `qt_flask --click` 走到设置页那一栏当场炸。`code_path` 在 `tools/` 里，两个都得在
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "code"), str(Path(__file__).resolve().parent)]

import code_path  # noqa: F401  EVO

from PySide6.QtWidgets import QAbstractButton  # noqa: E402  collect()/sweep() 在函数外也要用

KEYS = ["overview", "matches", "recordings.page", "stats", "packs.page", "esports.page",
        "tools.page", "feedback.page", "settings.page"]


def copy_db(raw):
    """库的副本（反馈页那些投票按钮会写真库）。"""
    src = Path(raw)
    if not src.is_file():
        return src
    root = Path(os.environ.get("TEMP", ".")) / f"qt-dead-{os.getpid()}"
    root.mkdir(parents=True, exist_ok=True)
    out = root / src.name
    if not out.is_file():
        shutil.copy2(src, out)
    return out


def snapshot(leaf, win):
    """这一棵树现在长什么样（按下去以后比这个）。

    ⚠ 只要 `len(findChildren(QWidget))` 加**每颗按下件的字**：
    - 第一版把前 40 条可见文字也塞进来，每个控件问四次 `text/title/currentText/toPlainText`
      （`isVisibleTo(leaf)` 又是 3000 次）→ 一次 0.16 秒，每颗按钮两遍 × 一千多颗 = 一个下午；
    - `leaf.widgetCount()` 不是 QWidget 的方法（`QObject` 那边才有 `children()`）。
    """
    from PySide6.QtCore import QAbstractTableModel
    from PySide6.QtWidgets import (QApplication, QAbstractButton, QAbstractItemView, QPlainTextEdit,
                                   QStackedWidget, QWidget)

    allbtn = leaf.findChildren(QAbstractButton)
    words = [b.text().strip()[:24] for b in allbtn]
    # ⚠ 可勾选那一族：勾上/取消本身就是要看的东西（筛选栏那三个勾选、
    # 「只看收藏」），字一个字不动 —— 不记 isChecked() 就全判成死的
    checked = tuple((b.objectName(), b.isChecked()) for b in allbtn if b.isCheckable())
    tree = leaf.findChildren(QWidget)
    # ⚠ 还差两样（第 109 轮试出来的）：
    # - **看得见的控件数**：设置页左列九颗（`clicked` → `self.select(name)` 换 `QStackedWidget`
    #   那一页）点下去，颗数、按钮的字、行都不变，变的只有「哪些控件看得见」
    # - **每个 QStackedWidget 的当前页号**：换栏就是这个数在动
    shown = sum(1 for one in tree if one.isVisibleTo(leaf))
    stack = [one.currentIndex() for one in leaf.findChildren(QStackedWidget)]
    # ⚠ 光数按下件的字看不出筛选变没变：战绩页那 14 颗（赛季 / 模式 / 三个勾选 / 导出 / 刷新）
    # 点下去换的是**表里的行**，一颗按钮的字都不动 → 全判成死的
    rows = []
    for view in leaf.findChildren(QAbstractItemView):
        model = view.model()
        if model is None:
            continue
        #: ⚠ 第 119 轮：`columnCount()` **只有 `QAbstractTableModel` 那一路能问**。
        #: 列表模型（`QAbstractListModel` 那一支，录像页卡片、消息中心那些）走的是
        #: `columnCount(self, section, role=…)` 那个签名，从 Python 少传一个参数进去
        #: 不是 AttributeError 也不是 TypeError —— 是 **0xC0000409 fastfail，整个进程当场没了**
        #: （`tools/qt_dead.py` 退出码 -1073740791）。所以先 isinstance 再问
        cols = model.columnCount() if isinstance(model, QAbstractTableModel) else 1
        head = []
        for col in range(min(4, cols)):
            item = model.index(0, col)
            head.append(str(item.data()) if item.isValid() else "")
        rows.append((model.rowCount(), cols, tuple(head)))
    # ⚠ 对话框是 `win` 的孩子、不是 `page` 的孩子：「48 小时时间表」「分享」点开一个模态，
    # 只数 page 那棵树的话前后一模一样
    tops = sum(1 for one in QApplication.topLevelWidgets() if one.isVisible())
    # ⚠ 对话框是 `win` 的孩子、不在 page 那棵树上（「分享」「自选日期」「48 小时时间表」
    # 三个模态点开时 page 那棵树一个字都不变）—— 所以连 win 那棵一起数
    win_tree = win.findChildren(QWidget)
    allshown = sum(1 for one in win_tree if one.isVisible())
    edits = [len(one.toPlainText()) for one in leaf.findChildren(QPlainTextEdit)]
    # ⚠ 提示条：「删除筛选结果…」筛出来的全是收藏时不弹框、只说一句
    # 「筛出来的这些里没有能删的」—— 那也是个 QLabel，不在按下件那一串里
    from PySide6.QtWidgets import QLabel

    # ⚠ 第 114 轮还差两样，都是「刷新」那一颗：
    # - **跑着的 QTimer**：录像页和战绩页那颗刷新按下去起一个转圈动画的定时器
    #   （`qt_recordings.py:976` 那个 `_spin_timer`），它一跑就证明「按下去了」
    # - **刷新那颗当前那一帧图标**：`setIcon(self._frames[self._spin_frame])`，
    #   帧在动就是活的（`QIcon.cacheKey()` 是 C++ 指针，每一帧不一样）
    from PySide6.QtCore import QTimer

    timers = sum(1 for one in win.findChildren(QTimer) if one.isActive())
    icons = []
    for one in allbtn:
        icon = one.icon()
        if not icon.isNull():
            icons.append(icon.cacheKey())
    notes = []
    # ⚠ 扫 **win** 那一棵，不是那一栏：`SettingsPage._toast()` 是
    # `for section in self.pages.values(): …; break` —— toast 那个 QLabel 挂在
    # **第一栏**（general）身上，你按的是第五栏那颗按钮，栏里一个字都不多
    for one in win_tree:
        if not isinstance(one, QLabel):
            continue
        name = (one.objectName() or "").lower()
        if any(part in name for part in ("note", "summary", "tip", "hint", "empty", "desc", "aside")):
            notes.append(one.text()[:48])
    return (len(tree), shown, allshown, len(win_tree), tuple(stack), tuple(words), leaf.height(), tops,
            tuple(rows), tuple(edits), tuple(notes), checked, timers, tuple(icons))


def close_all(app, win):
    """把弹出来的那一层关掉（对话框、菜单）。

    ⚠ **模态那一颗会把整趟探针堵死**：`btn.click()` 走 `QDialog.exec()`，
    那是**它自己的事件循环**，`click()` 在里面转圈不回来（「分享」「自选日期」「清空消息」
    全是模态）。所以在按之前先挂一个 `QTimer.singleShot`：`exec()` 里面那个循环
    会把它跑掉 → `close()` → `exec()` 返回 → `click()` 才回来。
    """
    from PySide6.QtWidgets import QApplication

    for top in QApplication.topLevelWidgets():
        if top is win or not top.isVisible():
            continue
        top.close()


def safe(fn, fallback):
    """点完之后那一页可能已经被删掉了（换页、重扫），量不到就沿用上一口。"""
    try:
        return fn()
    except RuntimeError:
        return fallback


def pump(app, rounds=6):
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.004)


def wait_page(app, win, key, tries=600):
    """切到那一页、等它建好（`show_page` 插一个 `ComingPage` 占位，两层 `singleShot` 之后换真的）。"""
    for _ in range(tries):
        pump(app, 4)
        page = win.page(key)
        if page is not None and page.__class__.__name__ != "ComingPage":
            return page
    return None


def sub_pages(page):
    """这一页里面还分栏/分层的那一族：返回 `[(名字, 怎么切过去)]`。

    设置页九栏是 `nav_items`（九颗 QPushButton）+ `pages`（九个 `SettingsSection`），
    工具页五层是 `_pages`（三颗常驻 + 两颗懒建）。其余页面返回空。
    """
    out = []
    nav = getattr(page, "nav_items", None)
    sections = getattr(page, "pages", None)
    if isinstance(nav, dict) and isinstance(sections, dict) and nav and set(nav) == set(sections):
        for name, button in nav.items():
            out.append((name, (lambda b=button: b.click())))
        return out
    inner = getattr(page, "_pages", None)
    if isinstance(inner, dict) and inner:
        for name, widget in inner.items():
            out.append((name, (lambda w=widget: page.setCurrentWidget(w))))
        return out
    return out


def sub_leaf(page, name):
    """那一栏对应的控件（设置页取 `pages[name]`，工具页取 `_pages[name]`）。"""
    for attr in ("pages", "_pages"):
        got = getattr(page, attr, None)
        if isinstance(got, dict) and name in got:
            return got[name]
    return None


def in_hidden_dialog(widget):
    """这颗是不是在**还没弹出来的对话框**里。

    ⚠ 第 114 轮：`isVisibleTo(leaf)` 挡不住这个。发反馈弹窗的失败页上有一颗「再试一次」
    （`qt_feedback.py:757` 那个 `again`），弹窗挂在页面身上、没 `show()` 过 ——
    它的孩子 `isVisibleTo(page)` 还是 True（`isVisible()` 才是 False）。
    `findChildren` 的顺序把它排在 `state_btn` 前面，`qt_dead` 于是一路按的是**弹窗里那颗**
    （框没开、按了当然什么都没发生），状态块上那颗「再试一次」反而一次都没按到。
    判据：往上走撞到 `QDialog` 而它自己没露 → 跳过。

    ⚠ 第一版写的是 `node.isWindow() and isinstance(node, QDialog)` —— **`isWindow()` 那一半是错的**：
    `FeedbackDialog` 是挂在 `FeedbackPage` 身上的（父链 `QWidget < QStackedWidget < FeedbackDialog < FeedbackPage`），
    带爹的 `QDialog` **不是顶层窗口**，`isWindow()` 返回 False，于是这个判据一次都没成立过，
    弹窗里那颗「再试一次」照样被按（`--debug` 打出来是 `露 True/幂等 None`）。
    只看类型 + 露没露就够 —— 弹窗没开的时候它和里面每一颗都是不露的。"""
    from PySide6.QtWidgets import QDialog

    node = widget.parent()
    while node is not None:
        if isinstance(node, QDialog) and not node.isVisible():
            return True
        node = node.parent()
    return False


def collect(leaf, seen_sig=("clicked()", "pressed()", "released()")):
    """这一棵上「自己没接」的按下件（当筛子用，不是判据 —— 见文件头）。"""
    out = []
    for one in leaf.findChildren(QAbstractButton):
        if not one.isEnabled() or not one.isVisibleTo(leaf):
            continue
        if in_hidden_dialog(one):
            continue
        if any(one.receivers(sig) for sig in seen_sig):
            continue
        label = (one.text() or one.toolTip() or one.accessibleName() or "").strip()[:16]
        if label:
            out.append((one, label))
    #: ⚠ 第 114 轮：**真的露着的那几颗排前面**（`sort` 是稳的，组内顺序不变）。
    #: `sweep` 一轮只按一颗、按 `label` 去重，同名的第二颗永远轮不到 ——
    #: 反馈页上「再试一次」有**两个**（状态块上那颗 + 弹窗失败页那颗，
    #: 后者 `isVisibleTo(leaf)` 是 True 但 `isVisible()` 是 False），
    #: `findChildren` 的顺序把没露的那个排在前面，于是按的全是它。
    #: 光靠 `in_hidden_dialog` 不够：那颗的父链是 `FeedbackPage < QStackedWidget < …`，
    #: 中间没有 QDialog（页面缓存里那一份 FeedbackPage 还挂在栈上）
    out.sort(key=lambda pair: 0 if pair[0].isVisible() else 1)
    return out


def sweep(app, win, leaf, prefix, opened, debug, page, key, dialogs=None, sound=None):
    """把一棵树上的按下件逐颗按下去。

    回 `(按了几颗, [死的], [本来就勾着的], [重读一遍的那种], [只出声的那种])`。"""
    from PySide6.QtCore import QTimer

    dead = []
    already = []
    same = []
    effect = []
    tried = set()
    token = 0
    count = 0
    labels = [label for _b, label in collect(leaf)]
    for _round in range(len(labels)):
        #: ⚠ 第 114 轮：**每一轮先把上一轮弹出来的那一层关掉**再重新 `collect`。
        #: 原来只在 `peek2` 那个 `singleShot(260)` 里关，而 `pump(30)+pump(20)` 才 200 ms ——
        #: 下一轮 `collect()` 的时候弹窗**还开着**（`isVisible()` 还是 True、
        #: `in_hidden_dialog` 也放它过去），于是量到的是弹窗失败页上那颗「再试一次」
        #: （反馈页量出来的就是它：按下去 `state_btn` 在框里、`leaf` 那棵树一个字不动）。
        #: 调试那行打出来是 `露 True/幂等 None`，而状态块那颗带着 `evoIdempotent`
        close_all(app, win)
        pump(app, 6)
        fresh = collect(leaf)
        pick = None
        for btn, label in fresh:
            if label in tried:
                continue
            pick = (btn, label)
            break
        if pick is None:
            break
        btn, label = pick
        tried.add(label)
        count += 1
        before = safe(lambda: snapshot(leaf, win), (0,) * 15)
        box = {}

        token_check = [token]

        def peek2():
            if token_check[0] != token:
                return
            box["snap"] = safe(lambda: snapshot(leaf, win), before)
            close_all(app, win)

        QTimer.singleShot(260, peek2)
        #: ⚠ 第 114 轮：按之前把这一颗的 `evoSideEffect` 记一笔 —— 只出声那种
        #: 按完屏幕上什么都不动，`snapshot()` 量不出来（`settings.html:190` 那三颗「试听」）
        if sound is not None and btn.property("evoSideEffect"):
            sound.append(btn.property("evoSideEffect"))
        try:
            btn.click()
        except RuntimeError:
            continue
        pump(app, 30)
        first = box.get("snap") or safe(lambda: snapshot(leaf, win), before)
        pump(app, 20)
        second = safe(lambda: snapshot(leaf, win), first)
        n_open = len(opened) + len(dialogs)
        opened.clear()
        dialogs.clear()
        if debug:
            print(f"    · {prefix}/{label}：控件 {before[0]}→{first[0]}→{second[0]}、"
                  f"看得见 {before[1]}→{first[1]}→{second[1]}、"
                  f"露 {btn.isVisible()}/幂等 {btn.property('evoIdempotent')}")
        if first == before and second == before and not n_open:
            #: ⚠ 第 114 轮两条豁免，各有一个理由写在这儿：
            #: ① `FilterSeg` / chip 那一族是**互斥单选**，点本来就勾着的那一颗
            #:    状态不变是**它自己的定义**（网页那边 `aria-pressed` 已经是 true）
            #: ② 按钮自己挂着 `evoIdempotent` 属性 —— 那颗的活是「把这一页重新读一遍」
            #:    （`_page_refresh.html` 那个宏、`feedback.html:352` 那个「再试一次」）：
            #:    筛选、滚动位置、行全留着，**读出来的东西本来就一样**。网页靠 CSS 的
            #:    evo-spin 转圈让人看见，壳里靠 `FilterBar.set_busy()`；`snapshot()` 现在
            #:    连跑着的 QTimer 和图标 cacheKey 一起记，转起来的算活的，同步取完没转过帧的
            #:    就落进这一栏。挂属性而不是猜字，见 `code/qt_filters.py:266`
            if btn.isCheckable() and btn.isChecked():
                already.append(f"{prefix}/{label}")
            elif btn.property("evoIdempotent"):
                same.append(f"{prefix}/{label}")
            elif sound and sound.pop():
                #: ③ ⚠ 第 114 轮：**只出声那种**。设置页「提示音」三声那一行右边三颗
                #: 「试听」（`settings.html:190`），按下去 `sounds.preview(键)` ——
                #: 屏幕上**一个像素都不动**（网页那边也一样：那个 form 提交完就是响一声），
                #: `snapshot()` 量不出声。挂 `evoSideEffect="sound"` 属性认，不猜按钮的字
                effect.append(f"{prefix}/{label}")
            else:
                dead.append(f"{prefix}/{label}")
        # ⚠ 点的那一颗可能把**整页换掉**（总览页六维图「详细 →」就是切数据页）：
        # 旧那棵下一拍就被删，后面每颗都在按一个死对象
        now = win.page(key)
        if now is not page:
            win.show_page(key)
            pump(app, 80)
            again = win.page(key)
            if again is not None and again.__class__.__name__ != "ComingPage":
                page = again
                leaf = sub_leaf(page, prefix.split("/", 1)[1]) if "/" in prefix else page
    return count, dead, already, same, effect


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(Path(os.environ.get("TEMP", ".")) / "evo-audit" / "evo.db"))
    ap.add_argument("--keys", nargs="*", default=KEYS)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--debug", action="store_true", help="每颗按钮前后各量一次，打出来")
    args = ap.parse_args()

    db = copy_db(args.db)
    root = db.parent
    os.environ["EVO_DATA_DIR"] = str(root)
    import qt_audit

    qt_audit.set_data_dir(root)

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    import qt_app

    _, win = qt_app.build(["--db", str(db), "--theme", "light"])
    win.resize(1440, 900)
    win.show()
    pump(app, 200)

    # 「Evo 官网 ↗」「哔哩哔哩 ↗」这一族是 `QDesktopServices.openUrl` 交给系统浏览器的，
    # 界面上一格都不变 —— 挡住它、记一笔，别当成死的
    from PySide6.QtGui import QDesktopServices

    opened = []
    real_open = QDesktopServices.openUrl
    QDesktopServices.openUrl = lambda url: opened.append(str(url)) or True
    # ⚠ 还有一条路：`qt_settings.open_url()` 是 `os.startfile`（网页那边 `target="_blank"`），
    # 开箱页「发到反馈渠道 ↗」走的是它 —— 不挡的话按下去真会弹一个浏览器出来
    import qt_settings

    real_startfile = qt_settings.open_url
    qt_settings.open_url = lambda url: opened.append(str(url))
    # `os.startfile` 还有一族（「打开数据文件夹」「Evo Pool ↗」那些），
    # 挡不住的话按下去真会弹一个资源管理器出来
    import os as _os

    real_os_startfile = _os.startfile
    _os.startfile = lambda *a, **k: opened.append(str(a[0] if a else ""))

    # ⚠ 第 114 轮：`QFileDialog.getExistingDirectory` 那一族是**静态阻塞**的 ——
    # `btn.click()` 走进它自己的事件循环，`close_all()` 那个 `singleShot(260)` 在里头把框关掉，
    # 于是它返回空串、`_press_move` 直接 `return None`、前后快照一模一样 → 判成死的。
    # 框**确实开了**，只是没人来得及挑。跟 `openUrl` / `startfile` 一个路子挡住、记一笔
    dialogs = []
    #: ⚠ 第 114 轮：只出声那种（试听）——`sweep()` 按之前往这儿塞一颗
    sound = []
    from PySide6.QtWidgets import QFileDialog

    for _name in ("getExistingDirectory", "getOpenFileName", "getSaveFileName", "getOpenFileNames",
                  "getExistingDirectoryUrl", "getOpenFileNames"):
        def _make(name):
            real = getattr(QFileDialog, name)

            def wrapped(*a, **k):
                dialogs.append(name)
                return real(*a, **k)

            return wrapped

        setattr(QFileDialog, _name, _make(_name))

    total = bad = skip = again = effect_count = 0
    for key in args.keys:
        win.show_page(key)
        page = wait_page(app, win, key)
        if page is None:
            print(f"=== {key}：还是 ComingPage")
            continue
        # ⚠ 设置页九栏、工具页五层是**一栏一栏换着摆**的：不点进每一栏，
        # 其余八栏的按钮永远是隐藏的，一颗都量不到
        subs = sub_pages(page)
        if subs:
            for name, activate in subs:
                activate()
                pump(app, 60)
                leaf = sub_leaf(page, name) or page
                n, d, idle, rerun, eff = sweep(app, win, leaf, f"{key}/{name}", opened, args.debug,
                                               page, key, dialogs, sound)
                total += n
                bad += len(d)
                skip += len(idle)
                again += len(rerun)
                effect_count += len(eff)
                print(f"=== {key}/{name}  {leaf.__class__.__name__}：按了 {n} 颗、什么都没发生 {len(d)} 颗")
                for label in d[:10]:
                    print(f"    · {label}")
        else:
            n, d, idle, rerun, eff = sweep(app, win, page, key, opened, args.debug, page, key, dialogs, sound)
            total += n
            bad += len(d)
            skip += len(idle)
            again += len(rerun)
            effect_count += len(eff)
            print(f"=== {key}  {page.__class__.__name__}：按了 {n} 颗、什么都没发生 {len(d)} 颗")
            for label in d[:14]:
                print(f"    · {label}")

    QDesktopServices.openUrl = real_open
    qt_settings.open_url = real_startfile
    import os as _os

    _os.startfile = real_os_startfile
    tail = ""
    if skip:
        tail += f"、本来就勾着 {skip} 颗（互斥单选，幂等）"
    if again:
        tail += f"、重读一遍那种 {again} 颗（刷新：读出来本来就一样）"
    if effect_count:
        tail += f"、只出声那种 {effect_count} 颗（试听：屏幕上本来就不动）"
    print(f"\n{'✅' if bad == 0 else '❌'} 共按 {total} 颗、什么都没发生 {bad} 颗" + tail)
    if dialogs:
        print(f"   （{len(dialogs)} 次弹了文件对话框：{', '.join(sorted(set(dialogs)))} —— 挡住了，没真挑）")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
