"""Evo 的 Qt 窗口在托盘这一侧的宿主：开窗口、调到前面、关窗口，以及窗口和数据库的连接。

以前这里是三样东西：

- webview2.py 的 run_window：窗口子进程的入口，还要先检查电脑上有没有 WebView2、没有就问用
  户要不要装（约 100 行）
- app_window.py 的 run()：pywebview 的窗口、WindowApi、拖拽和改大小的 Win32 消息（525 行）
- splash.py：网页画好之前的启动画面（283 行）

Qt 壳一样都不用：窗口 0.6 秒就画得出来，没有「网页还没画好」的空窗；同进程里直接建，
子进程和那 7 个 pywebview 桥接调用也一起没了。剩下要管的只有三件事——

1. **窗口住在自己的线程里**。托盘（pystray）跑在 Win32 的消息循环上，QApplication 也得有
   自己的事件循环，所以窗口线程 = 建 QApplication + 跑 exec() 的那个线程（QApplication
   要住在跑事件循环的线程里；已经有 app 就复用，别在一个进程里造两个）。
2. **跨线程只发信号**。托盘线程调 focus_window() / close_window() 时不能直接碰 QWidget，
   发 EvoWindow 上那两个信号（focus_requested / close_requested），自动连接会排队到窗口
   那个线程去执行。同进程了，以前那句 AllowSetForegroundWindow(pid) 也不需要了。
3. **窗口关掉要告诉托盘**。以前靠子进程退出 + 队列，现在 EvoWindow.closeEvent 里调
   on_closed（PanelServer 传的 window_closed），托盘据此知道用户关了窗口。

单独试：python code/qt_shell.py    （开一个窗口，关掉就退）
"""

import logging
import os
import threading

log = logging.getLogger("evo")

#: 现在的窗口那几样（都在窗口那个线程里建，读的时候加锁）
_state = {"app": None, "window": None, "thread": None, "conn": None, "on_closed": None}
_lock = threading.RLock()


def open_db():
    """窗口自己那条数据库连接：sqlite 的连接不能跨线程用，谁跑窗口谁开一条。"""
    import storage

    return storage.connect()


def db_file():
    """数据文件夹里那个库文件的绝对路径（`--db` 没给就是 `storage.DB_PATH`）。
    `cloud_sync` 那几个函数按路径找设置，`sqlite3.Connection` 身上没有这个名字。"""
    import storage

    return str(getattr(storage, "DB_PATH", "")) or None


def build_window(url=None, conn=None, on_closed=None, theme=None, db_path=None):
    """建 QApplication 和窗口，**不跑事件循环**。返回 (app, window)。

    测试和单开都用它；run_window 在它后面补一句 exec()。
    """
    from PySide6.QtWidgets import QApplication

    import qt_app
    import qt_theme

    app = QApplication.instance() or QApplication([])
    qt_theme.register_fonts()
    with _lock:
        app.setApplicationName("Evo")
        app.setOrganizationName("Evo")
    # ⚠ `db_path` 要一路传下去：`cloud_sync` 那几个函数（绑定、问绑没绑上、解绑、
    # 「绑定前那几局要不要传」）都按库文件路径找设置，`sqlite3.Connection` 身上没有这个名字
    window = qt_app.EvoWindow(conn if conn is not None else open_db(), panel_base=url,
                              db_path=db_path or db_file())
    window.apply_theme(theme or qt_theme.load_theme(default=qt_theme.DEFAULT_THEME))
    window.on_closed = on_closed
    with _lock:
        _state.update(app=app, window=window)
    return app, window


def run_window(url=None, conn=None, on_closed=None, focus=True):
    """在当前线程里跑事件循环，窗口关掉才返回（返回 app.exec() 的值）。

    窗口关掉以后要**在这条线程里把窗口和 QApplication 都删掉**：app 是这条线程建的，
    留着的话进程退出时 Python 会从主线程拆它（QApplication 的事件派发器和线程绑在一起），
    实测踩内存——退出码 0xC0000005。Qt 那边的说法是「删 QApplication 要在它自己那个线程、
    在下一条 QApplication 出现之前」。删干净了下次开窗再 new 一个也没问题。
    """
    from PySide6.QtWidgets import QApplication

    app, window = build_window(url, conn, on_closed)
    window.show()
    try:
        return app.exec()
    finally:
        import shiboken6

        with _lock:
            if _state.get("window") is window:
                _state.update(window=None, app=None, conn=None, thread=None, on_closed=None)
        window.deleteLater()
        app.processEvents()  # deleteLater 要等事件循环再转一圈
        shiboken6.delete(window) if shiboken6.isValid(window) else None
        if app is QApplication.instance():
            shiboken6.delete(app)


def open_window(url=None, conn=None, on_closed=None):
    """开一个窗口（新线程）；已经开着就调到最前面。返回窗口，还没建好时返回 None。

    托盘线程调这个：不能在这儿跑 exec()，所以起一条线程，让那条线程跑。
    """
    with _lock:
        window = _state.get("window")
        if window is not None and window.isVisible():
            window.focus_requested.emit()
            return window
        thread = threading.Thread(target=run_window, kwargs={"url": url, "conn": conn, "on_closed": on_closed},
                                  name="evo-window", daemon=True)
        _state["thread"] = thread
        _state["on_closed"] = on_closed
        thread.start()
    return None


def is_open():
    with _lock:
        window = _state.get("window")
    return window is not None and window.isVisible()


def wait(timeout=8.0):
    """等窗口建好（测试和托盘用它确认开出来了）。返回窗口或 None。"""
    import time

    until = time.monotonic() + timeout
    while time.monotonic() < until:
        with _lock:
            window = _state.get("window")
        if window is not None and window.isVisible():
            return window
        time.sleep(0.02)
    return None


def focus_window():
    """调到最前面（同进程，不用 AllowSetForegroundWindow）。信号排队到窗口那个线程执行。"""
    with _lock:
        window = _state.get("window")
    if window is not None:
        window.focus_requested.emit()
        return True
    return False


def close_window():
    """关窗口（托盘要退出了）。返回有没有关。"""
    with _lock:
        window = _state.get("window")
    if window is not None:
        window.close_requested.emit()
        return True
    return False


def main():
    """单开一个窗口看看（关掉就退）。"""
    app, window = build_window(url=os.environ.get("EVO_PANEL"))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())