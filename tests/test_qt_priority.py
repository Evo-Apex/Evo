# -*- coding: utf-8 -*-
"""窗口优先级看门狗的测试（上游 b3080aa8 那套，Qt 壳移植版）。

单独跑：python tests/test_qt_priority.py

以前这套测试住在 `tests/test_splash.py` 的 `priority_checks()` / `focus_checks()` 里——
看门狗本体是 `app_window.py` 的 `_PriorityWatcher`，盯的是 pywebview 那个**窗口子进程**。
Qt 壳把 `app_window.py` 删了、窗口进了本进程，看门狗移植成 `code/qt_priority.py` 的
`PriorityWatcher`、接线点挪到 `qt_shell.run_window()`。两组：

- `priority_checks()`：上游那组原样搬（off→on→off 切换、稳态零重复、游戏/chrome/edge/obs/
  非后代进程绝不打开、PID 复用与退出清理、空快照保留 _applied、受限子进程不重试、
  自身失败下次重试、`set_process_priority` 句柄与非法 PID、`set_low_priority` 兼容）。
- `wiring_checks()`：Qt 版新加的——`run_window()` 驱动看门狗：`exec()` 前同步一轮、
  `show()` 后起线程、循环退出（含抛异常）后必停。
"""

import os
import pathlib
import sys
import tempfile
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("EVO_DATA_DIR", str(pathlib.Path(tempfile.mkdtemp(prefix="qtprio"))))

import process_info  # noqa: E402
import qt_priority  # noqa: E402
import qt_shell  # noqa: E402
from evo_usage import own_descendants as _real_own_descendants  # noqa: E402


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 看门狗本体（上游 test_splash.priority_checks 移植） ----------
def priority_checks():
    Proc = process_info.Proc
    normal = process_info.NORMAL_PRIORITY_CLASS
    below = process_info.BELOW_NORMAL_PRIORITY_CLASS

    state = {"running": False, "procs": {}}
    self_calls, proc_calls, exe_args = [], [], []

    def fake_own(procs, root, exe_path=None):
        exe_args.append(exe_path)
        return _real_own_descendants(procs, root, exe_path=exe_path)

    def make_procs(extra=None):
        procs = {
            100: Proc(100, 1, "python.exe", 10, 0.0, 10.0),
            # Qt 壳这一侧的两个真子进程：记录子程序（evo-collect，开发版是 python.exe）、
            # 登录弹窗的 QtWebEngine（两个名字都得在 evo_usage.OWN_PROCESSES 白名单里）
            101: Proc(101, 100, "python.exe", 20, 0.0, 10.0),
            # 外部/游戏进程（即使挂在子进程树下也不能打开）
            200: Proc(200, 100, "r5apex.exe", 30, 0.0, 10.0),
            201: Proc(201, 100, "r5apex_dx12.exe", 31, 0.0, 10.0),
            202: Proc(202, 100, "chrome.exe", 32, 0.0, 10.0),
            203: Proc(203, 100, "msedge.exe", 33, 0.0, 10.0),
            204: Proc(204, 100, "obs64.exe", 34, 0.0, 10.0),
            # 非后代进程
            300: Proc(300, 1, "QtWebEngineProcess.exe", 40, 0.0, 10.0),
        }
        if extra:
            procs.update(extra)
        return procs

    watcher = qt_priority.PriorityWatcher(
        root=100,
        interval=0.05,
        game_running=lambda: state["running"],
        snapshot=lambda: state["procs"],
        own_descendants=fake_own,
        set_priority=lambda p: (self_calls.append(p), True)[1],
        set_process_priority=lambda pid, p: (proc_calls.append((pid, p)), True)[1],
    )
    state["procs"] = make_procs()
    # off -> 稳态无重复调用 -> 新子进程加入 -> on -> PID 复用 -> 子进程退出清理 -> off
    r1 = watcher.sync_once()
    r2 = watcher.sync_once()
    state["procs"] = make_procs({102: Proc(102, 101, "QtWebEngineProcess.exe", 50, 0.0, 10.0)})
    r3 = watcher.sync_once()
    state["running"] = True
    r4 = watcher.sync_once()
    r5 = watcher.sync_once()
    # PID 102 复用（created 变更）
    state["procs"] = make_procs({102: Proc(102, 101, "QtWebEngineProcess.exe", 99, 0.0, 10.0)})
    r6 = watcher.sync_once()
    # PID 102 退出：应从 _applied 移除
    state["procs"] = make_procs()
    watcher.sync_once()
    pruned = 102 not in watcher._applied
    state["running"] = False
    r7 = watcher.sync_once()

    touched_pids = {pid for pid, _ in proc_calls}
    principle1_ok = (
        all(arg is None for arg in exe_args)
        and touched_pids.isdisjoint({100, 200, 201, 202, 203, 204, 300})
        and touched_pids == {101, 102}
    )

    # 防御性检查：即使 own_descendants 意外返回游戏进程名，也不得调用 set_process_priority
    game_guard_calls = []
    guard_watcher = qt_priority.PriorityWatcher(
        root=100,
        game_running=lambda: True,
        snapshot=lambda: {
            100: Proc(100, 1, "python.exe", 10, 0.0, 10.0),
            200: Proc(200, 100, "r5apex.exe", 20, 0.0, 10.0),
            201: Proc(200, 100, "r5apex_dx12.exe", 21, 0.0, 10.0),
        },
        own_descendants=lambda _p, _r, exe_path=None: {100, 200, 201},
        set_priority=lambda _p: True,
        set_process_priority=lambda pid, p: game_guard_calls.append((pid, p)) or True,
    )
    guard_watcher.sync_once()

    # process_info.set_process_priority 句柄关闭与非法 PID 检查
    fake_k32 = mock.Mock()
    fake_k32.OpenProcess.return_value = 777
    fake_k32.SetPriorityClass.return_value = 1
    with mock.patch.object(process_info, "_kernel32", fake_k32):
        ok_res = process_info.set_process_priority(1234, below)
        bad_results = [
            process_info.set_process_priority(bad, below)
            for bad in (False, True, 0, -5, "abc", None)
        ]
        open_calls_after_bad = fake_k32.OpenProcess.call_count
        closed_on_ok = fake_k32.CloseHandle.call_args_list == [mock.call(777)]
        fake_k32.SetPriorityClass.side_effect = OSError("denied")
        err_res = process_info.set_process_priority(1234, normal)
        closed_on_err = fake_k32.CloseHandle.call_args_list == [mock.call(777), mock.call(777)]

    # set_low_priority 保持兼容，委派给 set_priority(BELOW_NORMAL_PRIORITY_CLASS)
    with mock.patch.object(process_info, "set_priority") as set_prio:
        process_info.set_low_priority()
        compat_ok = set_prio.call_args_list == [mock.call(below)]

    # 瞬时快照为空时不清空 _applied；受限子进程返回 False 也记录避免稳态每 5 秒重试；set_priority 失败下次重试
    self_results = [False, True]
    self_attempts, denied_attempts = [], []
    edge_state = {"running": False, "procs": {100: Proc(100, 1, "python.exe", 10, 0.0, 10.0),
                                              105: Proc(105, 100, "QtWebEngineProcess.exe", 55, 0.0, 10.0)}}
    edge_watcher = qt_priority.PriorityWatcher(
        root=100,
        game_running=lambda: edge_state["running"],
        snapshot=lambda: edge_state["procs"],
        own_descendants=_real_own_descendants,
        set_priority=lambda p: (self_attempts.append(p), self_results.pop(0))[1],
        set_process_priority=lambda pid, p: (denied_attempts.append((pid, p)), False)[1],
    )
    edge_watcher.sync_once()
    applied_after_denied = dict(edge_watcher._applied)
    edge_state["procs"] = {}
    edge_watcher.sync_once()  # 瞬时空快照：不得清空 _applied
    applied_after_empty = dict(edge_watcher._applied)
    edge_state["procs"] = {100: Proc(100, 1, "python.exe", 10, 0.0, 10.0),
                           105: Proc(105, 100, "QtWebEngineProcess.exe", 55, 0.0, 10.0)}
    edge_watcher.sync_once()  # 恢复快照：受限子进程不重调，自身因上次失败重试一次并成功
    self_after_retry = edge_watcher._self_priority

    # TypeError 同样被 set_priority / set_process_priority 兜住返回 False
    type_k32 = mock.Mock()
    type_k32.OpenProcess.return_value = 888
    type_k32.SetPriorityClass.side_effect = TypeError("bad type")
    with mock.patch.object(process_info, "_kernel32", type_k32):
        type_err_self = process_info.set_priority(normal)
        type_err_proc = process_info.set_process_priority(1234, normal)
        type_err_closed = type_k32.CloseHandle.call_args_list == [mock.call(888)]

    return {
        "PriorityWatcher 按 Apex off->on->off 切换且稳态零重复调用": (
            (r1, r2, r3, r4, r5, r6, r7) == (normal, normal, normal, below, below, below, normal)
            and self_calls == [normal, below, normal]
            and proc_calls == [
                (101, normal),
                (102, normal),
                (101, below),
                (102, below),
                (102, below),
                (101, normal),
            ]
            and pruned),
        "PriorityWatcher 绝不打开游戏进程/chrome/msedge/obs64/非后代进程（exe_path=None + 游戏进程名兜底拦截）": (
            principle1_ok and game_guard_calls == []),
        "PriorityWatcher 空快照保留 _applied、受限子进程稳态不重试、自身失败下次重试": (
            applied_after_denied == {105: (55, normal)}
            and applied_after_empty == applied_after_denied
            and denied_attempts == [(105, normal)]
            and self_attempts == [normal, normal]
            and self_after_retry == normal),
        "process_info.set_process_priority 校验非法 PID、finally 必关句柄、兜住 TypeError 且 set_low_priority 向后兼容": (
            ok_res is True and bad_results == [False] * 6 and open_calls_after_bad == 1
            and closed_on_ok and err_res is False and closed_on_err and compat_ok
            and type_err_self is False and type_err_proc is False and type_err_closed),
    }


# ---------- ② run_window 接线（Qt 版新加） ----------
def wiring_checks():
    """`run_window()` 那一支：sync_once → build → show → start → exec → stop；
    exec 抛异常也要停（finally 那一支），异常照抛。"""
    out = {}

    def run_with(exec_side=None):
        calls = []
        watcher = mock.Mock()
        watcher.sync_once.side_effect = lambda: calls.append("sync")
        watcher.start.side_effect = lambda: calls.append("start")
        watcher.stop.side_effect = lambda: calls.append("stop")
        app, window = mock.Mock(), mock.Mock()

        def fake_exec():
            calls.append("exec")
            if exec_side is not None:
                raise exec_side
            return 0

        app.exec.side_effect = fake_exec

        def fake_build(*args, **kwargs):
            calls.append("build")
            window.show.side_effect = lambda: calls.append("show")
            return app, window

        with mock.patch.object(qt_priority, "PriorityWatcher", return_value=watcher), \
             mock.patch.object(qt_shell, "build_window", side_effect=fake_build), \
             mock.patch("shiboken6.isValid", return_value=False):
            qt_shell.run_window()
        return calls

    out["顺序是 sync→build→show→start→exec→stop"] = run_with() == [
        "sync", "build", "show", "start", "exec", "stop"]
    boom = RuntimeError("循环炸了")
    try:
        run_with(exec_side=boom)
        raised = None
    except RuntimeError as e:  # noqa: PERF203 测试里就这一处
        raised = e
    out["exec 抛异常照抛"] = raised is boom
    # 异常那轮 stop 也要调一次（finally 那一支）——run_with 里 stop 已记进 calls，
    # 但异常那轮没断言过顺序，这里单独核 stop 的次数
    calls = []
    watcher = mock.Mock()
    watcher.stop.side_effect = lambda: calls.append("stop")
    app, window = mock.Mock(), mock.Mock()
    app.exec.side_effect = RuntimeError("x")
    with mock.patch.object(qt_priority, "PriorityWatcher", return_value=watcher), \
         mock.patch.object(qt_shell, "build_window", return_value=(app, window)), \
         mock.patch("shiboken6.isValid", return_value=False):
        try:
            qt_shell.run_window()
        except RuntimeError:
            pass
    out["异常那轮 stop 调了一次"] = calls == ["stop"] and watcher.stop.call_count == 1
    return out


def main():
    groups = (("priority_checks", priority_checks), ("wiring_checks", wiring_checks))
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)