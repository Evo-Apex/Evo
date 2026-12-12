"""一键更新安装、文件替换与启动后清理模块（无全局状态，由 updater.py 显式传参调度）。

负责目录可写与空间检查、脱离作业启动子进程、--apply-update 等旧进程退出与回滚替换、
以及新版启动后的结果记录与旧版本目录清理。不导入 updater.py。
"""

import ctypes
import os
import shutil
import subprocess
import threading
import time
import traceback
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import app_settings
from update_common import RestoreError, UpdateError, read_json, read_text, version_tuple, write_json

OLD_DIR = "_old_version"  # 安装时旧文件先挪到这里，装好后删掉；出错就挪回去
FAILED_PREFIX = ".evo-failed-"  # 回滚时残缺新文件被占着删不掉：先改名腾出原路径，下次启动由 cleanup 删掉
STARTED_WAIT = 20  # 秒：新版本的 Evo.exe 这么久还没说"已经开始"，就当作没能启动（多半被杀毒软件拦住了）
QUIT_DELAY = 1.0  # 秒：确认新版本跑起来后，旧的 Evo 等一下再退出，让页面先显示"正在安装"
OLD_EXIT_WAIT = 120  # 秒：新版本最多等旧的 Evo 退出这么久
UNLOCK_WAIT = 30  # 秒：旧的 Evo 刚退出时文件可能还被占着几秒，挪不动就重试
CLEANUP_DELAY = 60  # 秒：Evo 启动后等这么久再删装过的版本（安装程序要先退出）
RESULT_KEY = "update_result"  # app_settings：上次一键更新的结果，窗口顶部显示一次


class _OldStillRunning(Exception):
    pass


def check_folder(size, folder):
    """下载前确认程序文件夹能写入、硬盘空间够。不够时抛出 UpdateError。
    空间按压缩包的 5 倍算：压缩包 + 解压出来约 2.2 倍 + 换的时候再复制一份进程序文件夹。"""
    # 带上线程编号：正在下旧版本的线程和改下新版本的线程可能同时来检查，不能用同一个探测文件
    probe = folder / f".evo-write-test-{os.getpid()}-{threading.get_ident()}"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        raise UpdateError(f"Evo 所在的文件夹（{folder}）不能写入，没法在 Evo 里更新。请去官网下载新版本") from None
    need, free = size * 5, shutil.disk_usage(folder).free
    if free < need:
        raise UpdateError(f"硬盘空间不够：更新要约 {need / 2**20:.0f} MB，{folder.anchor} 只剩 {free / 2**20:.0f} MB")


def spawn(args, cwd):
    """另开一个独立的进程：打开它的 Evo 退出后，它照样运行。
    去掉 PyInstaller 留在环境变量里的东西（PYINSTALLER_RESET_ENVIRONMENT）：新开的是另一个 Evo.exe，不是自己的子进程。"""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    kwargs = {"cwd": str(cwd), "env": env, "close_fds": True, "stdin": subprocess.DEVNULL,
              "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        return subprocess.Popen(args, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
    except OSError:  # 所在的"作业"不允许脱离（比如从某些终端里打开的 Evo）：不脱离也能用
        return subprocess.Popen(args, creationflags=flags, **kwargs)


def launch_installer(update_dir, exe_dir, app_version, version, *, spawn_fn=spawn, started_wait=STARTED_WAIT):
    exe = update_dir / version / "Evo" / "Evo.exe"
    started, pending = update_dir / "started", update_dir / "pending.json"
    for name in ("started", "result.json", "install.log"):
        (update_dir / name).unlink(missing_ok=True)
    # 安装程序万一半路被杀掉、没写结果，下次打开 Evo 时靠这个知道"上次更新没有完成"
    write_json(pending, {"from": app_version, "to": version, "time": f"{datetime.now():%Y-%m-%d %H:%M:%S}"})
    blocked = ("安装程序没能启动，可能被杀毒软件拦住了。可以把 Evo 所在的文件夹加入杀毒软件的信任后重试，"
               "或者去官网下载新版本")
    try:
        proc = spawn_fn([str(exe), "--apply-update", str(exe_dir), "--wait-pid", str(os.getpid()),
                         "--from-version", app_version], exe.parent)
    except OSError:
        pending.unlink(missing_ok=True)
        raise UpdateError(blocked) from None
    deadline = time.monotonic() + started_wait
    while not started.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            if proc.poll() is None:
                proc.kill()
            pending.unlink(missing_ok=True)
            raise UpdateError(blocked)
        time.sleep(0.1)


def finish(work, result):
    """结果写进 result.json（新打开的 Evo 读），去掉"正在安装"的标记。"""
    write_json(work / "result.json", result)
    (work / "pending.json").unlink(missing_ok=True)


def wait_exit(pid, timeout):
    """等这个进程退出，最多 timeout 秒。退出了（或者本来就没有）返回 True。"""
    if not pid:
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE：只能等它退出，别的什么也做不了
    if not handle:
        return True  # 已经退出了
    try:
        return k32.WaitForSingleObject(handle, int(timeout * 1000)) == 0  # WAIT_OBJECT_0
    finally:
        k32.CloseHandle(handle)


def kept(name):
    """程序文件夹里安装时不动的东西。"""
    return name in ("_update", "data_location.txt") or name.startswith((OLD_DIR, FAILED_PREFIX))


def retry_locked(func, *args, unlock_wait=UNLOCK_WAIT):
    deadline = time.monotonic() + unlock_wait
    while True:
        try:
            return func(*args)
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


def remove_path(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def replace_files(target, new, log=print, *, unlock_wait=UNLOCK_WAIT):
    """把 new（新版本的 Evo 文件夹）里的东西换进 target（程序文件夹）。旧的先挪进 target/_old_version，
    全部复制好才算装上；中途出错就删掉复制了一半的新文件、把旧的挪回来，抛出 UpdateError。
    连恢复都失败时抛出 RestoreError。"""
    names = sorted(p.name for p in new.iterdir() if not kept(p.name))
    replace = sorted({*names, "Evo.exe", "_internal"})
    old = target / OLD_DIR
    if old.exists():  # 上次留下的，还没删掉
        shutil.rmtree(old, ignore_errors=True)
        if old.exists():
            old = target / f"{OLD_DIR}-{time.strftime('%Y%m%d-%H%M%S')}"
    old.mkdir()
    moved, copied = [], []
    try:
        for name in replace:
            if (target / name).exists():
                retry_locked(os.replace, target / name, old / name, unlock_wait=unlock_wait)  # 旧的 Evo 刚退出时，文件可能还被占着几秒
                moved.append(name)
        log(f"旧文件已挪进 {old.name}：{'、'.join(moved)}")
        for name in names:
            copied.append(name)
            src, dst = new / name, target / name
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        log(f"新文件已复制：{'、'.join(names)}")
    except Exception as e:
        log(f"出错了，恢复原来的版本：{e!r}")
        try:
            for i, name in enumerate(copied):
                p = target / name
                if not p.exists() and not p.is_symlink():
                    continue
                try:
                    retry_locked(remove_path, p, unlock_wait=unlock_wait)
                except PermissionError:
                    # 残缺新文件被杀软锁住删不掉时先改名腾出原路径，优先把旧版本还原回去；下次启动由 cleanup 清理
                    aside = target / f"{FAILED_PREFIX}{name}-{int(time.time())}-{i}"
                    retry_locked(os.replace, p, aside, unlock_wait=unlock_wait)
                    log(f"残缺新文件 {name} 暂时删不掉，已先改名为 {aside.name} 避让")
            for name in moved:
                retry_locked(os.replace, old / name, target / name, unlock_wait=unlock_wait)
        except OSError as restore_error:
            raise RestoreError(f"更新没装上，也没能恢复原来的版本（{restore_error}）") from e
        reason = e.strerror if isinstance(e, OSError) and e.strerror else e
        raise UpdateError(f"更新没装上，已恢复原来的版本（{reason}）") from e


def message_box(text):
    """安装程序没有窗口，出了大问题只能弹个框告诉用户。"""
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "Evo 更新", 0x30)  # 黄色感叹号
    except (AttributeError, OSError):
        print(text)


def file_log(path):
    path.parent.mkdir(parents=True, exist_ok=True)

    def log(msg):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")

    return log


def apply_update(
    target,
    wait_pid,
    from_version,
    *,
    exe_dir,
    app_version,
    old_exit_wait=OLD_EXIT_WAIT,
    unlock_wait=UNLOCK_WAIT,
    spawn_fn=spawn,
    message_box_fn=message_box,
):
    """新版本的 Evo.exe 带 --apply-update 运行时做的事（它在 _update/<版本号>/Evo 里运行，exe_dir 是那里）：
    等旧的 Evo 退出，换掉程序文件，打开换好的 Evo。结果写进程序文件夹的 _update/result.json，过程写进 install.log。"""
    target = Path(target).resolve()
    work = target / "_update"
    log = file_log(work / "install.log")
    log(f"开始安装 {app_version}（原来是 {from_version}）：{exe_dir} → {target}")
    (work / "started").write_text("", encoding="utf-8")  # 告诉旧的 Evo：已经跑起来了，可以退出了
    result = {"from": from_version, "to": app_version, "ok": False}
    try:
        if not wait_exit(wait_pid, old_exit_wait):
            raise _OldStillRunning("原来的 Evo 2 分钟内没有退出，没有安装")
        replace_files(target, exe_dir, log, unlock_wait=unlock_wait)
        result["ok"] = True
        log("安装完成")
    except _OldStillRunning as e:  # 旧的还开着：什么也没动，也不能再开一个
        result["error"] = str(e)
        log(str(e))
        finish(work, result)
        message_box_fn(f"Evo 更新没有完成：{e}。请右键托盘图标退出 Evo，再重新打开。")
        return
    except RestoreError as e:  # 程序文件夹可能缺东西，打不开了
        result["error"] = str(e)
        log(f"没装上，也没能恢复：\n{traceback.format_exc()}")
        finish(work, result)
        message_box_fn(f"{e}\n\n请去官网 evotracker.cn 重新下载 Evo。你的战绩数据不受影响。")
        return
    except Exception as e:  # noqa: BLE001 不管什么错都要写结果、把 Evo 重新打开（已经恢复成原来的版本）
        result["error"] = str(e) or type(e).__name__
        log(f"没装上：\n{traceback.format_exc()}")
    finish(work, result)
    log("重新打开 Evo")  # 先写：新打开的 Evo 会读完、删掉这份记录，打开以后再写就可能留下一个删不掉的新文件
    try:
        spawn_fn([str(target / "Evo.exe")], target)
    except OSError as e:
        log(f"重新打开 Evo 失败：{e}")
        message_box_fn(f"Evo {'已更新到 ' + app_version if result['ok'] else '更新没装上'}，但没能自动打开。请双击 {target / 'Evo.exe'} 打开。")


def after_start(log, *, update_dir, app_version, cleanup_fn, cleanup_delay=CLEANUP_DELAY):
    """打包好的 Evo 启动时调用：上次一键更新的结果写进日志、交给面板显示一次；1 分钟后清理装过的版本。
    返回这次是不是刚一键更新好（压缩包版这时原地变成安装版，见 installed.py）。"""
    result, pending = read_json(update_dir / "result.json"), read_json(update_dir / "pending.json")
    info = result or pending
    updated = False
    if info:
        details = read_text(update_dir / "install.log")
        if info.get("to") == app_version:  # 现在运行的就是要装的版本：装上了
            message = {"ok": True, "version": app_version, "from": info.get("from")}
            updated = True
            log(f"一键更新：已从 {info.get('from')} 更新到 {app_version}")
        else:
            error = (result or {}).get("error") or "安装程序没有做完，可能被杀毒软件拦住了"
            message = {"ok": False, "version": info.get("to"), "error": error}
            log(f"一键更新：{info.get('to')} 没装上（{error}）")
        if details:
            log("安装记录：\n" + details.rstrip())
        app_settings.set_value(RESULT_KEY, message)
    for name in ("result.json", "pending.json", "install.log", "started"):
        (update_dir / name).unlink(missing_ok=True)
    timer = threading.Timer(cleanup_delay, cleanup_fn)
    timer.daemon = True  # 1 分钟内退出 Evo 就不等它了，下次启动再删
    timer.start()
    return updated


def cleanup(*, update_dir, exe_dir, app_version, kept_prefix="kept-"):
    """删掉 _update 里装过的（不比现在新的）版本、给它们留着的安装包（kept-<版本号>-….zip）、0.8.0 及以前留下的
    <版本号>.tmp，和换下来的旧版本。删不掉的（还被占用）下次启动再删。"""
    current = version_tuple(app_version)
    if update_dir.is_dir():
        for p in update_dir.iterdir():
            name = p.name.removesuffix(".tmp") if p.is_dir() else p.name.removeprefix(kept_prefix).split("-")[0]
            v = version_tuple(name)
            if v is None or v > current:
                continue
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.name.startswith(kept_prefix) and p.suffix == ".zip":
                p.unlink(missing_ok=True)
        try:
            update_dir.rmdir()  # 空了就删掉
        except OSError:
            pass
    for p in exe_dir.glob(f"{OLD_DIR}*"):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for p in exe_dir.glob(f"{FAILED_PREFIX}*"):
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
        except OSError:
            pass  # 还被杀软占着：下次启动再删
