"""Evo 窗口要用微软的 WebView2 组件（Edge 用的同一个内核）。这里检查电脑上有没有可用的 WebView2，没有时问用户要不要下载。

为什么要自己检查：pywebview 找不到 WebView2 时不报错，悄悄改用老的 IE 内核；精简版系统或卸载脚本留下注册表 pv 但缺文件时，
又会导致黑屏卡死。所以打开窗口前先核验磁盘真实 msedgewebview2.exe（同时支持免安装目录）：
- 有：照常打开 Evo 窗口
- 没有（且系统 .NET >= 4.6.2）：弹 Windows 自带的对话框问要不要下载免安装版组件。用户点“是”后由 webview2_dl.py
  从白名单双源（dl.evotracker.cn R2 .zip 并发分片与微软官方 CDN .cab 兜底，强制 SHA-256 校验）下载并落盘到程序目录
  webview2-runtime（不可写时降级到 DATA_DIR/webview/runtime），完成后直接打开原生窗口。用户点“否”、取消或下载失败时，
  优先改用本机 Chromium 独立应用窗口，再不行退回默认浏览器（evo_app.py 的 PanelServer）。
联网：只有用户点了“是”才联网下载免安装组件，Evo 自己不发送任何战绩或隐私数据（原则 2 的例外）。

判断"有没有"在对齐 pywebview（webview/platforms/winforms.py 的 _is_chromium：WebView2 >= 86.0.622.0 且 .NET >= 4.6.2）
的基础上增加磁盘可执行文件核验，同时保留 install() 作为常青版安装程序工具入口。

下载标记（unblock，0.4.1 起）：用 Windows 自带的"全部解压缩"解开压缩包时，每个文件都带上"从网上下载的"标记
（文件的附加数据流 Zone.Identifier）。.NET Framework 不加载带这个标记的程序集，pythonnet 就报
"Failed to resolve Python.Runtime.Loader.Initialize"，窗口打不开、只能用浏览器（2026-10-25 玩家反馈）。
所以打包版每次启动时，先去掉窗口要用的那几个 DLL 上的标记。玩家已经在 SmartScreen 里点过"仍要运行"，
这个标记对 Evo 自己的文件没有别的用处。

单独试：python code/webview2.py   （只显示检查结果，不弹窗、不安装）
"""

import ctypes
import logging
import os
import subprocess
import webbrowser
import winreg
from pathlib import Path

from paths import APP_DIR, DATA_DIR, EXE_DIR, FROZEN

SETUP_NAME = "MicrosoftEdgeWebview2Setup.exe"
# 微软 WebView2 引导安装程序路径
SETUP = (APP_DIR / "webview2" if FROZEN else APP_DIR / "build" / "webview2") / SETUP_NAME
DOWNLOAD_PAGE = "https://developer.microsoft.com/microsoft-edge/webview2/"
INSTALL_TIMEOUT = 30 * 60
RUNTIME_EXE = "msedgewebview2.exe"
PORTABLE_DIR_NAME = "webview2-runtime"
PORTABLE_ENV = "EVO_WEBVIEW2_PATH"
SIMULATE_ENV = "EVO_WEBVIEW2_SIMULATE"

NET_FOLDERS = ("pythonnet", "clr_loader", "webview")
MARK = ":Zone.Identifier"

MIN_VERSION = (86, 0, 622, 0)
NET_462 = 394802
# 注册表 WebView2 正式版与预览版通道键
CLIENT_KEYS = ("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
               "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}", "{65C35B14-6C1D-4122-AC46-7148CC9D6497}")
CHANNEL_FOLDERS = {
    "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}": ("EdgeWebView",),
    "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}": ("Edge Beta", "EdgeWebView"),
    "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}": ("Edge Dev", "EdgeWebView"),
    "{65C35B14-6C1D-4122-AC46-7148CC9D6497}": ("Edge SxS", "EdgeWebView"),
}
CLIENT_PATHS = ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"))

MB_YESNO, MB_OK = 0x4, 0x0
MB_ICONQUESTION, MB_ICONWARNING = 0x20, 0x30
MB_SETFOREGROUND, MB_TOPMOST = 0x10000, 0x40000
IDYES = 6
TITLE = "Evo"
ASK_TEXT = (
    "电脑里缺少显示窗口所需的 WebView2 组件，现在下载吗？\n\n"
    "点“是”：自动下载免安装版组件，约 320 MB，完成后直接打开 Evo 窗口。不改系统设置，也不会上传你的数据。\n"
    "点“否”：改用独立窗口打开 Evo，战绩照常记录。下次启动时还会提醒你。"
)
FAILED_DETAIL_MAX_LEN = 220
FAILED_TEXT = (
    "WebView2 组件没有下载成功，已改用独立窗口打开 Evo，战绩照常记录。\n\n"
    "下次启动时可以再试，是否现在打开微软官网手动下载 WebView2 常青版引导程序？\n"
    f"{DOWNLOAD_PAGE}"
)


def _registry_value(root, path, name):
    try:
        with winreg.OpenKey(root, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _version(text):
    """"130.0.2849.80" → (130, 0, 2849, 80)；读不懂的（比如卸载后留下的空值）当作 (0,)。"""
    try:
        return tuple(int(part) for part in str(text).split("."))
    except ValueError:
        return (0,)


def simulated(env=None):
    """返回测试模拟模式（missing_file / init_fail / shell），未设置返回空串。"""
    source = os.environ if env is None else env
    return str(source.get(SIMULATE_ENV) or "").strip().lower()


def _netfx_ok(registry_value=None):
    reader = _registry_value if registry_value is None else registry_value
    release = reader(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release")
    return isinstance(release, int) and release >= NET_462


def _resolve_portable_dir(candidate):
    """检查候选目录自身或一级子目录里是否存在 msedgewebview2.exe，返回解析后的绝对目录。"""
    if not candidate:
        return None
    folder = Path(candidate)
    if (folder / RUNTIME_EXE).is_file():
        return folder.resolve()
    if folder.is_dir():
        try:
            children = sorted((p for p in folder.iterdir() if p.is_dir()), reverse=True)
        except OSError:
            return None
        for child in children:
            if (child / RUNTIME_EXE).is_file():
                return child.resolve()
    return None


def portable_runtime_dir(*, app_dir=APP_DIR, exe_dir=None, data_dir=None, env=None):
    """探测绿色 Fixed Version WebView2 目录（环境变量、程序目录、数据目录或旧 LOCALAPPDATA），不存在返回 None。"""
    source = os.environ if env is None else env
    if simulated(source) == "missing_file":
        return None
    candidates = []
    explicit = source.get(PORTABLE_ENV)
    if explicit:
        candidates.append(explicit)
    app_root = Path(app_dir)
    if exe_dir is not None:
        candidates.append(Path(exe_dir) / PORTABLE_DIR_NAME)
    elif app_root == APP_DIR:
        candidates.append(EXE_DIR / PORTABLE_DIR_NAME)
    else:
        candidates.append(app_root.parent / PORTABLE_DIR_NAME)
    candidates.append(app_root / PORTABLE_DIR_NAME)
    data_root = Path(DATA_DIR if data_dir is None else data_dir)
    candidates.append(data_root / "webview" / "runtime")
    local_app = source.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Evo" / PORTABLE_DIR_NAME)
    for item in candidates:
        found = _resolve_portable_dir(item)
        if found is not None:
            return found
    return None


def find_runtime_exe(version, *, location=None, root=None, client=None, env=None, exists=os.path.isfile):
    """核验注册表记录的 WebView2 版本在磁盘上是否真实存在 msedgewebview2.exe，防假阳性黑屏。"""
    source = os.environ if env is None else env
    candidates = []
    if isinstance(location, str) and location.strip():
        loc = location.strip().strip('"')
        candidates.append(os.path.join(loc, version, RUNTIME_EXE))
        candidates.append(os.path.join(loc, RUNTIME_EXE))
    channels = CHANNEL_FOLDERS.get(client, ("EdgeWebView",))
    if root == winreg.HKEY_CURRENT_USER:
        env_keys = ("LOCALAPPDATA",)
    elif root == winreg.HKEY_LOCAL_MACHINE:
        env_keys = ("ProgramFiles(x86)", "ProgramFiles")
    else:
        env_keys = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
    for env_key in env_keys:
        base = source.get(env_key)
        if not base:
            continue
        for channel in channels:
            app_root = os.path.join(base, "Microsoft", channel, "Application")
            candidates.append(os.path.join(app_root, version, RUNTIME_EXE))
            candidates.append(os.path.join(app_root, RUNTIME_EXE))
    for path in candidates:
        if exists(path):
            return Path(path)
    return None


def _inspect_details(*, registry_value=None, env=None, exists=os.path.isfile):
    """返回 (状态码, 可用版本号或 None, 真实可执行文件路径或 None, 诊断文案)。"""
    reader = _registry_value if registry_value is None else registry_value
    source = os.environ if env is None else env
    if simulated(source) == "missing_file":
        return "stale", None, None, f"模拟：注册表有 WebView2 版本 159.0.0.0，但磁盘缺失 {RUNTIME_EXE}"
    if not _netfx_ok(reader):
        return "no_netfx", None, None, ".NET Framework 版本低于 4.6.2 或未安装"
    stale = []
    for root, path in CLIENT_PATHS:
        for client in CLIENT_KEYS:
            key_path = rf"{path}\{client}"
            version = reader(root, key_path, "pv")
            if not version or _version(version) < MIN_VERSION:
                continue
            ver_text = str(version)
            location = reader(root, key_path, "location")
            exe = find_runtime_exe(ver_text, location=location, root=root, client=client, env=source, exists=exists)
            if exe is not None:
                return "ok", ver_text, exe, f"系统 WebView2 可用（版本 {ver_text}，{exe}）"
            stale.append(ver_text)
    if stale:
        return "stale", None, None, f"注册表残留 WebView2 版本 {stale[0]}，但磁盘未找到 {RUNTIME_EXE}"
    return "missing", None, None, "未检测到已安装的 WebView2 运行时"


def _inspect_system(*, registry_value=None, env=None, exists=os.path.isfile):
    """返回 (可用版本号或 None, 真实可执行文件路径或 None, 诊断文案)。"""
    _, version, exe, reason = _inspect_details(registry_value=registry_value, env=env, exists=exists)
    return version, exe, reason


def installed_version():
    """电脑上真实可用的 WebView2 版本号；缺失、版本过旧、.NET 过旧或仅剩注册表残留时返回 None。"""
    version, _, _ = _inspect_system()
    return version


def diagnose():
    """返回人类可读的 WebView2 体检结论，供日志排查区分未安装与注册表残留。"""
    portable = portable_runtime_dir()
    if portable is not None and _netfx_ok():
        return f"已找到绿色 WebView2 运行时：{portable}"
    _, _, reason = _inspect_system()
    return reason


def available():
    if simulated() == "missing_file":
        return False
    if portable_runtime_dir() is not None and _netfx_ok():
        return True
    return installed_version() is not None


def _message(text, flags):
    # 此处有意为之 不传 MB_TOPMOST 遵循不在游戏上放置顶窗口红线
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags | MB_SETFOREGROUND)


def _format_failed_text(detail=""):
    cleaned = " ".join(str(detail or "").split())
    if not cleaned:
        return FAILED_TEXT
    if len(cleaned) > FAILED_DETAIL_MAX_LEN:
        cleaned = cleaned[: FAILED_DETAIL_MAX_LEN - 1].rstrip() + "…"
    return (
        "WebView2 组件没有下载成功，已改用独立窗口打开 Evo，战绩照常记录。\n\n"
        f"失败原因：{cleaned}\n\n"
        "下次启动时可以再试，是否现在打开微软官网手动下载 WebView2 常青版引导程序？\n"
        f"{DOWNLOAD_PAGE}"
    )


def ask():
    """问用户要不要安装 WebView2，点了"是"返回 True。"""
    return _message(ASK_TEXT, MB_YESNO | MB_ICONQUESTION) == IDYES


def tell_failed(detail="", *, open_url=None):
    """提示免安装组件下载失败并展示具体原因，点“是”时打开微软官方下载页。"""
    opener = webbrowser.open if open_url is None else open_url
    if _message(_format_failed_text(detail), MB_YESNO | MB_ICONWARNING) == IDYES:
        try:
            opener(DOWNLOAD_PAGE)
        except Exception:  # noqa: BLE001 打开浏览器失败不能阻断独立窗口兜底
            pass


def install():
    """运行微软的安装程序（带它自己的进度窗口），等它结束。返回 (装好了没有, 说明)，说明写进日志。"""
    if not SETUP.exists():
        return False, f"找不到 WebView2 安装程序：{SETUP}"
    try:
        result = subprocess.run([str(SETUP), "/install"], timeout=INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, f"WebView2 安装程序 {INSTALL_TIMEOUT // 60} 分钟还没结束"
    except OSError as e:  # 被杀毒软件拦住等
        return False, f"WebView2 安装程序运行不了：{e}"
    version = installed_version()
    if version:
        return True, f"WebView2 装好了（版本 {version}，安装程序返回 {result.returncode}）"
    return False, f"WebView2 安装程序结束了（返回 {result.returncode}），但还是找不到 WebView2"


def unblock(log, root=APP_DIR):
    """去掉窗口要用的 DLL 上"从网上下载的"标记（见本文件开头），去掉了、去不掉都写进日志。返回去掉了几个。"""
    removed, failed = 0, []
    for folder in NET_FOLDERS:
        for path in sorted((root / folder).rglob("*.dll")):
            mark = f"{path}{MARK}"
            if not os.path.exists(mark):  # 没有标记；不是 NTFS 的盘（FAT32、exFAT）也没有
                continue
            try:
                os.remove(mark)
                removed += 1
            except OSError:  # 程序文件夹不能写入（如 C:\Program Files）、被杀毒软件拦住
                failed.append(path)
    if removed:
        log(f"去掉了 {removed} 个文件上\"从网上下载的\"标记（Windows 自带的解压缩会加上，带着它 Evo 窗口打不开）")
    if failed:
        log(f"{len(failed)} 个文件去不掉\"从网上下载的\"标记，Evo 窗口可能打不开、改用浏览器：{failed[0]} 等")
    return removed


class _WindowLogHandler(logging.Handler):
    """把独立窗口子进程写进 evo 日志器的记录通过既有队列转发回托盘主进程。"""

    def __init__(self, queue):
        super().__init__(logging.INFO)
        self.queue = queue
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record):
        try:
            self.queue.put(("log", (record.levelno, self.format(record))))
        except Exception:  # noqa: BLE001 窗口日志转发失败不能阻断界面交互
            pass


def install_portable(*, progress=True, log=None):
    """下载免安装版 WebView2 运行时到程序目录或数据目录。返回 (ok, detail, runtime_dir 或 None)。"""
    import webview2_dl

    return webview2_dl.download_and_install(progress=progress, log=log)


def run_window(url, focus, queue):
    """窗口子进程的轻量入口（放这里避免 multiprocessing spawn 重导 evo_app 里的 pystray/icons 等托盘模块）。
    电脑上没有可用 WebView2 时先问用户要不要下载免安装版；取消、失败或初始化黑屏，就让托盘程序切独立应用窗或浏览器。"""
    evo_logger = logging.getLogger("evo")
    pwv_logger = logging.getLogger("pywebview")
    old_level, old_propagate = evo_logger.level, evo_logger.propagate
    old_pwv_level, old_pwv_propagate = pwv_logger.level, pwv_logger.propagate
    q_handler = _WindowLogHandler(queue)
    pwv_handler = _WindowLogHandler(queue)
    pwv_handler.setLevel(logging.WARNING)
    evo_logger.setLevel(logging.INFO)
    evo_logger.propagate = False
    evo_logger.addHandler(q_handler)
    pwv_logger.setLevel(logging.WARNING)
    pwv_logger.propagate = False
    pwv_logger.addHandler(pwv_handler)
    try:
        installed_dir = None
        if not available():
            state, _, _, reason = _inspect_details()
            evo_logger.warning("WebView2 体检未通过：%s", reason)
            if state == "no_netfx":
                # 此处有意为之 缺少 .NET 4.6.2 时下载免安装 WebView2 也无法启动窗口 直接切独立窗口
                queue.put(("no-webview2", f"{reason}，直接改用独立窗口"))
                return
            if not ask():
                queue.put(("no-webview2", f"用户选了先不装（{reason}）"))
                return
            ok, detail, installed_dir = install_portable(log=evo_logger.info)
            if not ok:
                if detail != "用户取消了组件下载":
                    tell_failed(detail)
                queue.put(("no-webview2", detail))
                return
            queue.put(("installed", detail))
        portable = installed_dir or portable_runtime_dir()
        import app_window

        try:
            if portable is not None:
                app_window.run(url, focus, runtime_path=str(portable))
            else:
                app_window.run(url, focus)
        except app_window.WebView2InitError as exc:
            kind = "webview2-timeout" if getattr(exc, "timeout", False) else "webview2-failed"
            queue.put((kind, str(exc)))
    except Exception:  # noqa: BLE001
        import traceback

        queue.put(("error", traceback.format_exc()))
    finally:
        evo_logger.removeHandler(q_handler)
        evo_logger.setLevel(old_level)
        evo_logger.propagate = old_propagate
        pwv_logger.removeHandler(pwv_handler)
        pwv_logger.setLevel(old_pwv_level)
        pwv_logger.propagate = old_pwv_propagate


if __name__ == "__main__":
    print(f"WebView2：{installed_version() or '没有（或注册表残留无文件 / 版本太旧 / .NET Framework 太旧）'}")
    print(f"体检结论：{diagnose()}")
    print(f"绿色运行时：{portable_runtime_dir() or '无'}")
    print(f"安装程序：{SETUP}（{'有' if SETUP.exists() else '没有'}）")
