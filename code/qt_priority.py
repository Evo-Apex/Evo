"""Qt 壳这一侧的窗口优先级看门狗：按 Apex 是否运行动态切换 Evo 进程及其自有子进程的优先级。

以前这里是 `app_window.py` 的 `_PriorityWatcher`（上游 b3080aa8 加的）——窗口是 pywebview
的**独立子进程**，看门狗盯住那个进程和它的 WebView2 子进程。Qt 壳同进程以后盯的对象没变、
范围反而更对：`process_info.set_priority()` 改的是**整个进程**——Apex 在跑的时候托盘、
识别循环、那条 0.3 秒的循环一起降到 BELOW_NORMAL，不跟游戏抢 CPU（原则 2「轻量」）；
自有子进程（`evo-collect` 记录子程序、登录弹窗的 QtWebEngineProcess）由
`evo_usage.own_descendants()` 一并带上。

接线点在 `qt_shell.run_window()`（窗口线程跑事件循环那一支，`app_window.run()` 的同进程对应）：
`exec()` 前 `sync_once()` 一次、`show()` 后 `start()`、循环退出后 `stop()`。

单独试：`python code/qt_priority.py`（打印当前该设的优先级，不动真进程）
"""

import logging
import os
import threading

import evo_usage
import game_detect
import process_info

PRIORITY_WATCH_INTERVAL = 5.0


class PriorityWatcher:
    """按 Apex 是否运行动态切换 Evo 进程及其自有子进程的优先级。

    六个注入点（`root` / `interval` / `game_running` / `snapshot` / `own_descendants` /
    `set_priority` / `set_process_priority`）都是给测试留的：不注就用真的。
    """

    def __init__(self, *, root=None, interval=PRIORITY_WATCH_INTERVAL, game_running=None,
                 snapshot=None, own_descendants=None, set_priority=None, set_process_priority=None):
        self._root = os.getpid() if root is None else root
        self._interval = interval
        self._game_running = game_detect.game_running if game_running is None else game_running
        self._snapshot = process_info.snapshot if snapshot is None else snapshot
        self._own_descendants = evo_usage.own_descendants if own_descendants is None else own_descendants
        self._set_priority = process_info.set_priority if set_priority is None else set_priority
        self._set_process_priority = (process_info.set_process_priority
                                      if set_process_priority is None else set_process_priority)
        self._self_priority = None
        self._applied = {}
        self._stop = threading.Event()
        self._thread = None

    def sync_once(self):
        """同步一轮：自己一个 `SetPriorityClass`，子进程逐个去重后设。返回这轮的目标优先级。"""
        running = bool(self._game_running())
        target = process_info.BELOW_NORMAL_PRIORITY_CLASS if running else process_info.NORMAL_PRIORITY_CLASS
        if self._self_priority != target:
            if self._set_priority(target):
                self._self_priority = target
        procs = self._snapshot()
        if not procs:
            return target
        # 此处有意为之 传 exe_path=None 确保不会对 OBS 或任何外部进程调用 OpenProcess
        desc = self._own_descendants(procs, self._root, exe_path=None)
        for pid in list(self._applied):
            if pid not in desc:
                del self._applied[pid]
        for pid in desc:
            if pid == self._root:
                continue
            proc = procs.get(pid)
            if proc is None or proc.name in game_detect.GAME_PROCESSES:
                continue
            key = (proc.created, target)
            if self._applied.get(pid) == key:
                continue
            self._set_process_priority(pid, target)
            # 此处有意为之 即使受限子进程返回 False 也记录键 避免稳态每 5 秒重复 OpenProcess
            self._applied[pid] = key
        return target

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()

        def _loop():
            while not self._stop.wait(self._interval):
                try:
                    self.sync_once()
                except Exception:  # noqa: BLE001 优先级同步异常不影响窗口运行
                    logging.getLogger("evo").debug("同步窗口进程优先级失败", exc_info=True)

        self._thread = threading.Thread(target=_loop, name="priority-watch", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)


if __name__ == "__main__":
    w = PriorityWatcher()
    print("Apex 在跑" if game_detect.game_running() else "Apex 没跑",
          "→", "BELOW_NORMAL" if game_detect.game_running() else "NORMAL")