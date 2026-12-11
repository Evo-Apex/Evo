"""一键更新：在 Evo 里下载新版本、安装、自动重新打开（2026-10-19 用户决定）。

和 update_check.py 一起是 Evo 仅有的联网代码（原则 2）：用户点了"立即更新"才下载安装包，下载完显示
"安装并重新启动"，再点一次才安装。从不在用户不知道时下载或安装。只有打包好的 Evo.exe 能用；用源码运行时只能去官网下载。

职责拆分（纯结构拆分，行为与公开接口不变）：
- update_common.py：版本号解析、共享异常与 JSON/文本读写（叶子模块）
- update_download.py：多线路断点续传、测速切换、Mirror酱 下载、补丁拼接与解压暂存
- update_install.py：目录检查、脱离作业启动子进程、--apply-update 替换回滚与启动后清理
- 本模块（updater.py）：任务状态机、面板进度查询与下载/安装入口调度
"""

import http.client
import threading
import zipfile

import app_settings
import mirrorchyan
import update_check
import update_download
import update_install
from paths import EXE_DIR, FROZEN
from storage import APP_VERSION
from update_common import RestoreError, UpdateError, read_json, version_tuple
from update_download import (
    CHUNK,
    FULL_SIZE_GUESS,
    KEPT_PREFIX,
    LOCKED_TEXT,
    MAX_TURNS,
    MIN_SPEED,
    READ_TIMEOUT,
    RETRY_PAUSE,
    SPEED_WINDOW,
    _Cancelled,
    _LineFailed,
    _TooSlow,
    extract,
)
from update_install import (
    CLEANUP_DELAY,
    OLD_DIR,
    OLD_EXIT_WAIT,
    QUIT_DELAY,
    RESULT_KEY,
    STARTED_WAIT,
    UNLOCK_WAIT,
    kept,
    spawn,
    wait_exit,
)

UPDATE_DIR = EXE_DIR / "_update"  # 下载、解压、安装记录都在这里

_lock = threading.Lock()
_job = {}  # 正在进行的下载 / 安装：{"phase", "version", "done", "total", "mirror", "channel", "checking", "error"}；空 = 没有
_task = None  # 现在这个任务（_Task）：每个任务有自己的取消开关；旧的下载线程收尾时不是这个任务，就不能改 _job
_task_number = 0
_hooks = None  # 托盘程序接上（connect）：{"game_running", "quit", "log"}；单独运行面板时没有，不能安装

__all__ = [
    "APP_VERSION",
    "CHUNK",
    "CLEANUP_DELAY",
    "EXE_DIR",
    "FROZEN",
    "FULL_SIZE_GUESS",
    "KEPT_PREFIX",
    "LOCKED_TEXT",
    "MAX_TURNS",
    "MIN_SPEED",
    "OLD_DIR",
    "OLD_EXIT_WAIT",
    "QUIT_DELAY",
    "READ_TIMEOUT",
    "RESULT_KEY",
    "RETRY_PAUSE",
    "SPEED_WINDOW",
    "STARTED_WAIT",
    "UNLOCK_WAIT",
    "UPDATE_DIR",
    "RestoreError",
    "UpdateError",
    "_Cancelled",
    "_LineFailed",
    "_TooSlow",
    "after_start",
    "apply_update",
    "cancel_download",
    "check_folder",
    "cleanup",
    "connect",
    "extract",
    "global_ok",
    "install_blocker",
    "kept",
    "replace_files",
    "spawn",
    "staged",
    "start_download",
    "start_install",
    "state",
    "supported",
    "take_result",
    "version_tuple",
    "wait_exit",
]


class _Task:
    """一次下载（或安装）：自己的取消开关和编号。新旧两个下载线程各用各的，不会互相取消、改状态。"""

    def __init__(self, number):
        self.number = number
        self.cancel = threading.Event()


def _next_task():
    """开一个新任务（调用前要拿着 _lock）。"""
    global _task_number
    _task_number += 1
    return _Task(_task_number)


def connect(game_running, quit_app, log=None):
    """托盘程序（evo_app.py）启动时接上：怎么知道 Apex 在不在运行、怎么让托盘程序退出、下载的经过写进哪个日志。"""
    global _hooks
    _hooks = {"game_running": game_running, "quit": quit_app, "log": log}


def _log(message):
    if _hooks is not None and _hooks.get("log"):
        _hooks["log"](f"一键更新：{message}")


# ---------- 面板显示什么 ----------

def supported(latest):
    """这个新版本能不能在 Evo 里更新：打包好的 Evo、托盘程序接上了，而且玩家选的渠道下得到——
    国际渠道要 latest.json 里有安装包信息；国内渠道（Mirror酱）点了"立即更新"再问下载地址，这里不用。"""
    if not (FROZEN and _hooks is not None and latest):
        return False
    return mirrorchyan.channel() == "cn" or global_ok(latest)


def global_ok(latest):
    """这个版本能不能从国际渠道（dl.evotracker.cn）一键更新：latest.json 里有安装包信息。"""
    return bool(latest and update_check.safe_download(latest.get("download")))


def staged(version):
    """这个版本已经下载、解压好了吗（_update/<版本号>/ready.json）。"""
    folder = UPDATE_DIR / str(version)
    info = read_json(folder / "ready.json")
    return bool(info and info.get("version") == version and (folder / "Evo" / "Evo.exe").is_file())


def install_blocker():
    """现在不能安装的原因（显示在按钮旁边）；可以安装返回 None。"""
    if _hooks is not None and _hooks["game_running"]():
        return "Apex 正在运行：关掉游戏后再安装，免得丢掉正在记录的这一局"
    return None


def state(latest):
    """面板显示什么。latest 是 update_check.known_newer() 的结果，没有新版本时返回 None。返回字典，phase 是：
    manual（只能去官网下载）/ need_cdk（选了国内渠道、还没填 CDK）/ available（可以点"立即更新"）/
    downloading（checking：正在重新查最新版本；asking：正在问 Mirror酱 要下载地址）/ extracting / failed /
    ready（下载好了，blocked 是现在不能安装的原因）/ installing。channel 是这次用的渠道（"cn" / "global"），
    global_ok 是能不能改用国际渠道一键更新。"""
    with _lock:
        job = dict(_job)
    # 正在重新查最新版本：check() 可能已经写入了比 _job 新的版本，这一瞬间也照样返回这个任务，
    # 免得面板闪一下"立即更新"、进度条没了（后台线程查完马上会把 _job 的版本改过来）
    if job.get("checking") and job.get("phase") == "downloading":
        return _shown_job(job)
    if not latest:
        return None
    version = latest["version"]
    if job.get("version") == version and job.get("phase"):
        return _shown_job(job)
    if not supported(latest):
        return {"phase": "manual", "version": version}
    if staged(version):
        return {"phase": "ready", "version": version, "blocked": install_blocker()}
    if mirrorchyan.channel() == "cn":
        phase = "available" if mirrorchyan.cdk() else "need_cdk"
        return {"phase": phase, "version": version, "size_mb": None, "channel": "cn", "global_ok": global_ok(latest)}
    info = update_check.safe_download(latest["download"])
    return {"phase": "available", "version": version, "size_mb": max(1, round((_patch_for(info) or info)["size"] / 2**20)),
            "channel": "global", "global_ok": True}


def _shown_job(job):
    """下载进度要显示的字段（百分比、MB、asking）。"""
    if job["phase"] == "downloading":
        done, total = job.get("done", 0), job.get("total", 0)
        job["percent"] = min(100, int(done * 100 / total)) if total else 0
        job["done_mb"], job["total_mb"] = round(done / 2**20), round(total / 2**20)
        job["asking"] = job.get("channel") == "cn" and not total and not job.get("checking")  # 国内渠道还在问 Mirror酱 要地址
    return job


def _patch_for(info):
    """从现在这个版本升上来的补丁包（latest.json 的 download.patches 里）；没有返回 None。"""
    return info.get("patches", {}).get(APP_VERSION)


def take_result():
    """上次一键更新的结果（窗口顶部显示一次就不再显示）：{"ok", "version", "from" 或 "error"}；没有返回 None。"""
    result = app_settings.get(RESULT_KEY)
    if result is not None:
        app_settings.set_value(RESULT_KEY, None)
    return result


# ---------- 下载调度 ----------

def start_download(latest, channel=None):
    """点了"立即更新"：在后台开始下载（已经在下载、已经下载好了就什么也不做）。不能下载时抛出 UpdateError。
    channel：这次用哪个渠道，默认是玩家在设置页选的；国内渠道没下成、玩家点了"这次改用国际渠道下载"时是 "global"。
    后台线程第一步先重新查一次最新版本（update_check.check）：查到更新的就改下新的。正在下旧版本时点这里，
    会停掉旧的、改下新的。"""
    global _task
    if not (FROZEN and _hooks is not None and latest):
        raise UpdateError("这个版本不能在 Evo 里更新，请去官网下载")
    channel = channel if channel in ("cn", "global") else mirrorchyan.channel()
    version = latest["version"]
    if version_tuple(version) <= version_tuple(APP_VERSION):
        raise UpdateError(f"已经是 {APP_VERSION}，不用更新")
    if channel == "cn":
        key = mirrorchyan.cdk()
        if not key:
            raise UpdateError("国内渠道要先在设置页填 Mirror酱 CDK")
    else:
        key = None
        if update_check.safe_download(latest.get("download")) is None:
            raise UpdateError("这个版本不能从国际渠道一键更新，请去官网下载")
    switched_from = None
    with _lock:
        phase, current = _job.get("phase"), _job.get("version")
        if phase == "installing":
            return
        # 正在下 / 解压的是一个比这次点的旧的版本：停掉旧的、改下新的；一样或更新就什么也不做
        older = bool(phase in ("downloading", "extracting") and current
                     and version_tuple(version) > version_tuple(current))
        if phase in ("downloading", "extracting") and not older:
            return
        if staged(version):
            if older:  # 新版本早就下载好了：旧的不用再下
                if _task is not None:
                    _task.cancel.set()
                _task = None
                _job.clear()
            return
        if older:
            switched_from = current
            if _task is not None:
                _task.cancel.set()  # 旧线程下一块数据到了就停；它收尾时不会动下面的新任务
        task = _next_task()
        _task = task
        _job.clear()
        # total 先写 0：后台线程还要先查一次最新版本，查完才知道下哪个、多大（checking=True 时页面显示"正在查最新版本…"）
        _job.update(phase="downloading", version=version, done=0, total=0, mirror=False, channel=channel,
                    global_ok=global_ok(latest), checking=True)
    if switched_from:
        _log(f"正在下 {switched_from}，改成下 {version}")
    threading.Thread(target=_run, args=(task, version, latest, channel, key),
                     name=f"update-download-{version}-{task.number}", daemon=True).start()


def _run(task, version, latest, channel, key):
    """下载的后台线程：先重新查一次最新版本，再按渠道下载。"""
    try:
        picked = _recheck(version)
        with _lock:
            stale = _task is not task or task.cancel.is_set()
        if stale:  # 查的时候点了取消，或者已经被更新的版本顶掉
            raise _Cancelled
        if picked is None:  # 最新版本不比现在装的新（比如新版被撤回了）：不下载
            _end_job(task)
            return
        new_version, fresh = picked["version"], picked["latest"] or latest
        _set_job(task, version=new_version, checking=False, global_ok=global_ok(fresh))
        if channel == "cn":
            update_download.run_mirror_download(
                UPDATE_DIR,
                EXE_DIR,
                APP_VERSION,
                new_version,
                key,
                task,
                log=_log,
                set_job=_set_job,
                end_job=_end_job,
                check_folder_fn=check_folder,
                extract_fn=extract,
                speed_window=SPEED_WINDOW,
                min_speed=MIN_SPEED,
                retry_pause=RETRY_PAUSE,
            )
            return
        info = update_check.safe_download(fresh.get("download"))
        if info is None:  # 比如 latest.json 读不到、只拿到了 Mirror酱 的版本号
            raise UpdateError("这个版本不能从国际渠道一键更新，请去官网下载")
        _set_job(task, done=0, total=(_patch_for(info) or info)["size"], mirror=False)
        update_download.run_global_download(
            UPDATE_DIR,
            EXE_DIR,
            APP_VERSION,
            new_version,
            info,
            task,
            log=_log,
            set_job=_set_job,
            end_job=_end_job,
            check_folder_fn=check_folder,
            extract_fn=extract,
            patch_for_fn=_patch_for,
            speed_window=SPEED_WINDOW,
            min_speed=MIN_SPEED,
            retry_pause=RETRY_PAUSE,
        )
    except _Cancelled:
        _log("下载取消了")
        _end_job(task)
    except UpdateError as e:
        _log(f"没下载好：{e}")
        _end_job(task, str(e))
    except (OSError, http.client.HTTPException, zipfile.BadZipFile) as e:
        _log(f"没下载好：{update_download.short_error(e)}")
        _end_job(task, update_download.describe_error(e))
    except Exception as e:  # noqa: BLE001 下载线程不能带着"正在下载"的状态死掉，面板会一直转圈
        _log(f"没下载好：{update_download.short_error(e)}")
        _end_job(task, f"下载出错了（{update_download.short_error(e)}），请重试")


def _recheck(version):
    """重新查一次最新版本。返回 {"version": 要下的版本, "latest": 刚查到的版本信息（没查到时 None）}；
    查到的最新版本不比现在装的新（比如新版被撤回了）返回 None。没查到（网络不通等）就按玩家点的那个版本下。"""
    result = update_check.check(attempts=1)
    if not result["ok"]:
        _log(f"没查到最新版本（{result['error']}），按上次查到的 {version} 下载")
        return {"version": version, "latest": None}
    latest = result["latest"]
    newest = latest["version"]
    if version_tuple(newest) <= version_tuple(APP_VERSION):
        _log(f"重新查了一下，最新版本是 {newest}，不比现在装的 {APP_VERSION} 新，不下载了")
        return None
    if newest != version:
        _log(f"先查了一下，最新版本是 {newest}（上次查到的是 {version}），改下 {newest}")
    return {"version": newest, "latest": latest}


def cancel_download():
    """下载中点了"取消"：取消现在这个任务，下一块数据到了就停下，删掉没下完的文件。"""
    with _lock:
        task = _task
    if task is not None:
        task.cancel.set()


def _set_job(task, **fields):
    """更新这个任务的进度。只有 _job 还是这个任务的时候才改：旧版本的下载线程收尾时不能动新任务的。"""
    with _lock:
        if _task is task and _job:
            _job.update(fields)


def _end_job(task, error=None):
    """下载结束：成功或取消就清掉（面板看 ready.json 显示"已下载好"），失败就留着原因。
    不是现在这个任务了（已经被新版本顶掉）就什么也不做。"""
    global _task
    with _lock:
        if _task is not task:
            return
        _task = None
        if error:
            _job.update(phase="failed", error=error)
        else:
            _job.clear()


def _kept_path(info, version):
    return update_download.kept_path(UPDATE_DIR, info, version)


# ---------- 安装与清理边界 ----------

def check_folder(size, folder=None):
    update_install.check_folder(size, folder or EXE_DIR)


def _launch_installer(version):
    update_install.launch_installer(UPDATE_DIR, EXE_DIR, APP_VERSION, version, spawn_fn=spawn, started_wait=STARTED_WAIT)


def _message_box(text):
    update_install.message_box(text)


def start_install(version):
    """点了"安装并重新启动"：打开新版本的 Evo.exe 帮忙安装，确认它跑起来了，1 秒后让托盘程序退出。
    出问题抛出 UpdateError（旧的 Evo 照常运行）。"""
    global _task
    if not FROZEN or _hooks is None:
        raise UpdateError("只有打包好的 Evo 能在 Evo 里更新")
    reason = install_blocker()
    if reason:
        raise UpdateError(reason)
    if not staged(version):
        raise UpdateError("新版本还没下载好")
    with _lock:
        if _job.get("phase") in ("downloading", "extracting", "installing"):
            raise UpdateError("正在下载或安装，请稍等")
        task = _next_task()
        _task = task
        _job.clear()
        _job.update(phase="installing", version=version)
    try:
        check_folder(0)
        _launch_installer(version)
    except BaseException:
        _end_job(task)  # 只清掉这次安装的；别的线程要是已经开了新任务，不动它
        raise
    threading.Timer(QUIT_DELAY, _hooks["quit"]).start()


def apply_update(target, wait_pid, from_version):
    update_install.apply_update(
        target,
        wait_pid,
        from_version,
        exe_dir=EXE_DIR,
        app_version=APP_VERSION,
        old_exit_wait=OLD_EXIT_WAIT,
        unlock_wait=UNLOCK_WAIT,
        spawn_fn=spawn,
        message_box_fn=_message_box,
    )


def replace_files(target, new, log=print):
    update_install.replace_files(target, new, log=log, unlock_wait=UNLOCK_WAIT)


def after_start(log):
    return update_install.after_start(
        log,
        update_dir=UPDATE_DIR,
        app_version=APP_VERSION,
        cleanup_fn=cleanup,
        cleanup_delay=CLEANUP_DELAY,
    )


def cleanup():
    update_install.cleanup(update_dir=UPDATE_DIR, exe_dir=EXE_DIR, app_version=APP_VERSION, kept_prefix=KEPT_PREFIX)
