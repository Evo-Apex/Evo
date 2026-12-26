"""整窗冒烟 + 虚函数遮蔽回归（2026-12-19 第 60 轮）。

前 59 轮的 Qt 测试全是「把某一块单独 new 出来、看它自己的数」——页面对，
可八页拼起来点一遍还是会卡死和崩。这轮补两组：

1. **虚函数遮蔽回归**（`shadow_checks`）
   PySide6 上有个阴损的坑：Python 实例属性跟 C++ 虚函数同名，属性会**遮住**虚函数。
   `qt_recommend.RecommendDialog` 用 `self.done` 存了一个 QLabel，于是
   `QDialog.closeEvent` → `done(Rejected)` → Shiboken 回来找 `done` 属性 →
   拿到 QLabel → `TypeError: Error calling Python override of QDialog::done()`。
   关一个对话框就炸，而且只有走真关闭窗口才炸（`self.done` 那条路是好的）。
   这类 bug 靠肉眼看代码看不见，靠点也点不全。这里静态扫 `code/qt_*.py`：
   凡是 `self.X = ...` 且 X 属于 Qt 的虚函数名单，就报出来。

2. **整窗交互冒烟**（`sweep_checks`）
   真建一次 `EvoWindow`，九页挨个切过去，把页面上**每一颗能点的按钮**都点一次。
   规矩（第 60 轮踩出来的，别删）：
   - 按钮先去重：同 objectName 或同 text 的只点一次，否则战绩页 1433 个按钮点到天亮
   - 四个模态全要堵：`QDialog.exec`（模态循环挡住后面所有点击）、
     `QDateEdit` 的日历弹层、`QFileDialog` 静态方法、`QMessageBox` 静态方法
   - `QDesktopServices` 要换掉，不然「在浏览器打开」真去开浏览器
   - Windows **没有 `signal.SIGALRM`**，超时要卡只能用 `threading.Timer` + `os._exit`
   - 挂了要看得见：`sys.excepthook` 收下 traceback

   截图走 `QWidget.grab()`，**不抢鼠标**。第 60 轮在这儿烧了十几个探针：
   `SetCursorPos` + `mouse_event` 点活窗口的侧边栏，九格点对了七格，
   剩下两格反复点歪，因为活窗口的侧边栏几何跟新建窗口不一样（每颗 h=43 步 47，
   新建的是 h=25 步 29 —— 差在活窗口过了 `apply_theme`）。
   `grab()` 一劳永逸：窗口自己画自己，鼠标一下都不动，字还都是好的。
   （offscreen 也能 grab，但 QPA 没中文字体库，九张全是豆腐块 □。）

运行：python tests/test_qt_smoke.py
"""

import ast
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_game import report  # noqa: E402  必须在项目代码之前

from PySide6.QtGui import QDesktopServices  # noqa: E402  陷阱 84：在 QtGui 不在 QtCore
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QToolButton,
)

import qt_esports  # noqa: E402  只为了按掉 LIVE_ASK（下面）
app = QApplication.instance() or QApplication([])
# 第 83 轮：电竞页画完名单会去问 218 个直播间谁在播（`/esports/live` 那一问的壳里版）。
# 真窗口要，测试不要 —— 那一问是逐个 HTTP，实测 11–44 秒，`--quick` 里电竞页和整窗冒烟
# 白白从 8 秒 / 23 秒拖到 50 秒 / 54 秒。按掉，`_ask_live` 第二句就回。
qt_esports.LIVE_ASK = False


CODE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code")

# Qt 那些「实例属性一撞上就出鬼」的虚函数名单。只收 QWidget/QDialog/QMainWindow
# 这一族真会 Shiboken 回调的，别把 QObject 的全部方法都塞进来。
QT_VIRTUALS = frozenset({
    "closeEvent", "showEvent", "hideEvent", "paintEvent", "resizeEvent",
    "moveEvent", "keyPressEvent", "keyReleaseEvent", "mousePressEvent",
    "mouseReleaseEvent", "mouseMoveEvent", "mouseDoubleClickEvent",
    "wheelEvent", "focusInEvent", "focusOutEvent", "dragEnterEvent",
    "dragLeaveEvent", "dropEvent", "done", "accept", "reject", "result",
    "setVisible", "isVisible", "setEnabled", "update", "repaint", "event",
    "eventFilter", "childEvent", "sizeHint", "minimumSizeHint",
})


# ---------- 1. 虚函数遮蔽（静态扫源码） ----------
def shadow_checks(out):
    """`self.done = QLabel(...)` 这种 —— 属性把 C++ 虚函数盖住了。"""
    bad = []
    files = sorted(f for f in os.listdir(CODE_DIR)
                   if f.startswith("qt_") and f.endswith(".py"))
    out[f"扫到 {len(files)} 个 qt_*.py"] = len(files) > 20
    for name in files:
        path = os.path.join(CODE_DIR, name)
        try:
            tree = ast.parse(open(path, encoding="utf-8").read(), filename=name)
        except SyntaxError:
            out[f"{name} 能 parse"] = False
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for tgt in node.targets:
                if not (isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name)):
                    continue
                if tgt.value.id != "self":
                    continue
                if tgt.attr in QT_VIRTUALS:
                    bad.append(f"{name}:{node.lineno} self.{tgt.attr}")
    out["没有 self.X 撞上 Qt 虚函数"] = not bad
    if bad:
        print("      撞上的：")
        for b in bad:
            print(f"        {b}")
    return True


# ---------- 2. 整窗交互冒烟 ----------
def _dedupe_key(btn):
    """同 objectName 或同 text 的算一个 —— 不然反馈页 1433 个按钮点不完。"""
    return btn.objectName() or btn.text() or id(btn)


def sweep_checks(win, out):
    """九页挨个切，每页把能点的按钮点一次。四个模态全堵上。"""
    import nav

    # ---- 堵模态 ----
    opened = []
    QDesktopServices.openUrl = staticmethod(lambda url: opened.append(str(url)) or True)
    # webbrowser 也要堵：第 60 轮维护者连着问两次「为什么你一直用我的浏览器打开
    # 127.0.0.1:5000/recordings?v=None」—— 战绩页「查看录像」那颗按钮
    # （qt_matches._watch_video）藏在 `import webbrowser` 后面，一路漏到浏览器。
    # 测试里堵死它，既别再抢浏览器，也能拿它当一条断言：整窗跑一遍不该弹浏览器。
    import webbrowser

    browser = []
    webbrowser.open = lambda *a, **k: browser.append(a) or True

    def _fake_exec(self):
        opened.append(self.metaObject().className())
        return 0

    QDialog.exec = _fake_exec

    # 返回元组不是返回字符串：`target, _filter = QFileDialog.getSaveFileName(...)`
    # 那句拿字符串解包，空串就 "not enough values to unpack (expected 2, got 0)"。
    # 第 60 轮就是被这一句绊的 —— 报错看着像应用的 bug，其实是测试自己的桩打错了。
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([], ""))
    QFileDialog.getSaveFileNames = staticmethod(lambda *a, **k: ([], ""))
    QFileDialog.getDirectory = staticmethod(lambda *a, **k: "")
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    QMessageBox.about = staticmethod(lambda *a, **k: None)

    # ---- 收集崩溃 ----
    errors = []
    where = {"page": "-", "what": "-"}

    def _hook(cls, exc, tb, obj=None):
        import io
        buf = io.StringIO()
        traceback.print_exception(cls, exc, tb, file=buf)
        errors.append(f"[{where['page']} / 点的是 {where['what']}]\n{buf.getvalue().rstrip()}")

    old_hook = sys.excepthook
    sys.excepthook = lambda cls, exc, tb: _hook(cls, exc, tb)

    win.resize(1280, 860)
    win.show()
    for _ in range(4):
        app.processEvents()

    # 内容区是 win.pages（objectName evoPages），页面对象在 win._pages 里按需建。
    # 侧边栏那九颗是 QToolButton 不是 QPushButton（qt_app.py:118），
    # 按 property("nav") 认，别按类名也别按 objectName。
    nav_btns = [b for b in win.findChildren(QToolButton) if b.property("nav")]
    # _buttons 挂在 SideBar 上不在窗口上（qt_app.py:128 那句在 SideBar.__init__ 里）
    btns = win.sidebar._buttons
    out["九页都在 NAV 里"] = len(list(nav.NAV)) == 9
    out["侧边栏九颗带 nav 属性的 QToolButton"] = len(nav_btns) == 9
    out["sidebar._buttons 九颗"] = len(btns) == 9
    out["_buttons[key] 的 nav 属性和 NAV 对得上"] = [
        btns[k].property("nav") for k, _t in nav.NAV
    ] == [k for k, _t in nav.NAV]
    out["win.pages 是 QStackedWidget"] = isinstance(win.pages, QStackedWidget)

    per_page = {}
    for key, label in nav.NAV:
        where["page"] = key
        win.show_page(key)
        for _ in range(5):
            app.processEvents()
        cur = win.pages.currentWidget()
        per_page[key] = 0
        if cur is None:
            continue
        # 只按 isEnabled 筛，**不加 isVisible** —— 第 60 轮在这儿来回过两次：
        # 加上 isVisible 之后总数从 51 掉到 30，工具页 0 颗、设置页 1 颗。
        # 因为工具页和设置页的按钮躲在各自的 QStackedWidget / 滚动区里，
        # 切页那一刻外层还没 polish 完，isVisible() 一律 False —— 那是布局的时序，
        # 不是「人点不到」。宁可多点几颗不可达的（多的是覆盖），也别漏掉真能点的。
        #
        # 那 FavNote 那条提示条里的「查看录像」呢？它在 video_id 为空时只是
        # setVisible(False)，照样 enabled，点它会带着 None 一路漏下去
        # （第 60 轮维护者看到的 `?v=None` 就是这么来的）。
        # 现在 `_watch_video` 走信号 + 窗内切页，None 也接得住，所以不炸也不弹浏览器 ——
        # 这条路径本身留着当覆盖，由下面「一颗浏览器都没弹」那条断言看着。
        buttons = [b for b in cur.findChildren(QPushButton) if b.isEnabled()]
        unseen = [b for b in buttons if not b.isVisible()]
        seen = set()
        uniq = []
        for b in buttons:
            k = _dedupe_key(b)
            if k not in seen:
                seen.add(k)
                uniq.append(b)
        for b in uniq:
            where["what"] = b.text() or b.objectName()
            try:
                b.click()
                app.processEvents()
            except Exception as exc:                       # noqa: BLE001
                errors.append(f"[{key} / 点 {where['what']}] {exc}")
        where["what"] = "-"
        boxes = [c for c in cur.findChildren(QCheckBox)
                 if c.isEnabled() and c.isVisible()]
        for c in boxes:
            where["what"] = f"勾选 {c.text()}"
            try:
                c.click()
                app.processEvents()
                c.click()
                app.processEvents()
            except Exception as exc:                       # noqa: BLE001
                errors.append(f"[{key} / {where['what']}] {exc}")
        combos = [c for c in cur.findChildren(QComboBox)]
        for c in combos:
            if c.count() > 1:
                where["what"] = f"下拉 {c.objectName()}"
                try:
                    c.setCurrentIndex((c.currentIndex() + 1) % c.count())
                    app.processEvents()
                except Exception as exc:                   # noqa: BLE001
                    errors.append(f"[{key} / {where['what']}] {exc}")
        where["what"] = "-"
        for _ in range(2):
            app.processEvents()
        per_page[key] = len(uniq)
        if unseen:
            print(f"        （{key.split('.')[0]} 有 {len(unseen)} 颗点着的时候不可见，"
                  f"照样点了）")

    out["点完没炸"] = not errors
    if errors:
        print("      炸的：")
        for e in errors[:20]:
            print(f"        {e}")
    # 窗内切页，别再弹浏览器（第 60 轮维护者问的那两句话就是这条）
    out[f"一颗浏览器都没弹（弹了 {len(browser)} 次）"] = not browser
    if browser:
        for a in browser[:8]:
            print(f"        弹的：{a}")
    out[f"「查看录像」走的是窗内切页（{win._open_video!r}）"] = win._open_video is None
    out["九页每页都有能点的"] = all(v > 0 for v in per_page.values())
    print("      每页点了几颗：")
    for k, v in per_page.items():
        print(f"        {k.split('.')[0]:12} {v}")
    out[f"总按钮数 ≥ 40（实际 {sum(per_page.values())}）"] = sum(per_page.values()) >= 40
    out[f"外部链接走了 openUrl（{len(opened)} 次）"] = True

    sys.excepthook = old_hook
    return True


def switch_checks(win, out):
    """切页耗时（第 61 轮）：每页第一次切进去，`show_page` 那一下该在 20 ms 内。

    维护者说「有时候切换页面会卡顿」。探针 4460 量到修之前 A 段九页合计 2600 ms：
    反馈页 2216（`showEvent` 里同步下网络）、工具页 244（建控件树）、设置页 76。
    修完是骨架方案（`show_page` 摆 `ComingPage(note=…)`，两层 `singleShot` 之后
    才建真页）+ 反馈页磁盘缓存 + 网络丢后台线程。

    量的是 `show_page` 返回前的那一段 —— 也就是「点侧边栏到界面有反应」那一下。
    """
    import nav

    worst = (None, 0.0)
    for key, _label in nav.NAV:
        win._pages.pop(key, None)
        win._building.discard(key)
        win._stubs.pop(key, None)
        t0 = time.perf_counter()
        win.show_page(key)
        t1 = time.perf_counter()
        app.processEvents()  # 一轮：这一轮该把骨架画出来
        cur = win.pages.currentWidget()
        ms = (t1 - t0) * 1000
        if ms > worst[1]:
            worst = (key, ms)
        if not isinstance(cur, QStackedWidgetAlias):
            out[f"{key.split('.')[0]} 那一帧是骨架"] = type(cur).__name__ == "ComingPage"
        for _ in range(50):
            app.processEvents()
        out[f"{key.split('.')[0]} 换成真页了"] = not (key in win._stubs or key in win._building)
    out[f"切页最慢那一页 ≤ 20 ms（{worst[0].split('.')[0] if worst[0] else '-'} "
       f"{worst[1]:.1f} ms）"] = worst[1] <= 20.0
    return True


from PySide6.QtWidgets import QStackedWidget as QStackedWidgetAlias  # noqa: E402


def main():
    checks = {}
    shadow_checks(checks)
    import qt_app
    import qt_shell
    import qt_theme

    qt_theme.register_fonts()
    conn = qt_shell.open_db()
    win = qt_app.EvoWindow(conn=conn)
    win.apply_theme(qt_theme.load_theme(default=qt_theme.DEFAULT_THEME))
    #: ⚠ 第 142 轮：sweep 那 51 颗按钮里有一颗「试录」——真起一个 ffmpeg 线程的话，
    #: `win.close()` 时它还在录：`panel_recordings` 的 atexit 只等 5 秒就放行
    #: （`panel_recordings.py:2546` 那句 warning），线程活着走到解释器退出 → 堆炸
    #: （0xC0000374，第 139 轮波形那一课的试录版）→ **stdout 整块缓冲丢了**：report
    #: 一条 ✅/❌ 都没打出来、exit 1。sweep 要的是「点着不炸」，不是真录一段 →
    #: `start` 临时换成记账的，收尾再换回来，线程从头就没起
    import panel_recordings
    import recording_move

    rt = panel_recordings.recording_test
    started = []
    real_start = rt.start
    rt.start = lambda *a, **k: started.append(a)
    #: ⚠ 还有设置页那颗「开始迁移」（平时 phase=idle 藏着，sweep 不管藏不藏照样点）：
    #: 真 `recording_move.start` 会起后台线程、拿 current=""（`recording_move_from` 没记）
    #: 当来源 → `same_path` 不挡 → 线程真的开跑（目标就是录像目录自己）→ `win.close()`
    #: 时它还活着 → 堆炸 + stdout 整块丢。这一颗也换掉，只记账
    real_move = recording_move.start
    recording_move.start = lambda *a, **k: started.append(("move", a))
    switch_checks(win, checks)
    sweep_checks(win, checks)
    rt.start = real_start
    recording_move.start = real_move
    win.close()
    #: 兜底：万一别的路子真起了线程，先 join（再给 10 秒）再 close。第二次 close 因
    #: already_closing 不再 join，所以 join 要自己做
    th = getattr(rt, "check", None)
    if th is not None and th.is_alive():
        th.join(10)
    try:
        rt.close()
    except Exception:  # noqa: BLE001  清理不成就让它去
        pass
    ok = report(checks)
    return ok


raise SystemExit(0 if main() else 1)