"""语音软件（OOPZ、Discord、KOOK 这类）：找出装了哪些、正在跑哪些，给设置页和内置 OBS 用。

为什么需要它（2026-12-07）：耳机把声音分成 GAME / CHAT 两个设备的玩家，可以按设备抓；
但**大多数人的电脑只有一个输出设备**，游戏声和语音混在一起，按设备抓不开。OBS 里有
"应用程序音频采集"，按进程抓一路，Evo 照这个做：认软件 → 找它的窗口 → 让 OBS 只抓这个进程的声音。

只读进程列表和窗口（和 game_detect.py 一样用 Toolhelp32 / EnumWindows），**不打开、不注入**
语音软件（原则 1）。
"""

import ctypes
import glob
import os
from ctypes import wintypes
from pathlib import Path

# 认得的语音软件：日志/界面上的名字 → 进程名（不分大小写）。
# 常见的都列上：OOPZ、Discord、KOOK（原开黑啦）、YY、TeamSpeak、Mumble、微信/QQ 语音不走这里。
KNOWN = (
    ("OOPZ", ("oopz.exe",)),
    ("Discord", ("discord.exe",)),
    ("KOOK", ("kook.exe",)),
    ("YY", ("yy.exe", "yyclient.exe")),
    ("TeamSpeak", ("ts3client_win64.exe", "ts3client_win32.exe")),
    ("Mumble", ("mumble.exe",)),
    ("QQ", ("qq.exe", "qqnt.exe")),
    ("微信", ("wechat.exe", "weixin.exe")),
)

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


_kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE


def processes():
    """[(进程名（小写）, 进程号)]：和任务管理器看到的一样，只列名字。"""
    snapshot = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        return []
    found = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            found.append((entry.szExeFile.lower(), entry.th32ProcessID))
            ok = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snapshot)
    return found


def label_of(exe):
    """进程名 → 界面上的名字（认不出来的用进程名本身）。"""
    exe = (exe or "").lower()
    for name, names in KNOWN:
        if exe in names:
            return name
    return exe


def running():
    """正在跑的语音软件：[{"exe": "discord.exe", "name": "Discord", "pid": 1234}]（同一个软件多开只留第一个）。"""
    seen, out = set(), []
    for exe, pid in processes():
        name = label_of(exe)
        if name in seen or name == exe:  # 不是认得的语音软件
            continue
        seen.add(name)
        out.append({"exe": exe, "name": name, "pid": pid})
    out.sort(key=lambda one: [n for n, _ in KNOWN].index(one["name"]) if one["name"] in dict(KNOWN) else 99)
    return out


def pid_of(exe):
    """这个进程名现在跑着的进程号（没了返回 None）。"""
    exe = (exe or "").lower()
    for name, pid in processes():
        if name == exe:
            return pid
    return None


# 已安装检测（2026-12-07）：读注册表的"卸载"项，拿 InstallLocation 再在里面找 exe。
# 为什么不用固定路径：玩家的软件可能装在 D:、E:（本机 OOPZ 在 D:\\oopz、KOOK 在 D:\\KOOK），
# 写死 %PROGRAMFILES% 就找不到；扫全盘又要好几秒，设置页每次打开都会卡。
# 兜底：注册表里没有的（绿色版、免安装版）再看这几个标准位置
INSTALL_HINTS = {
    "oopz.exe": [r"%LOCALAPPDATA%\Programs\oopz\oopz.exe", r"%LOCALAPPDATA%\oopz\oopz.exe"],
    "discord.exe": [r"%LOCALAPPDATA%\Discord\app-*\Discord.exe"],
    "kook.exe": [r"%PROGRAMFILES%\KOOK\KOOK.exe", r"%LOCALAPPDATA%\Programs\KOOK\KOOK.exe"],
    "yy.exe": [r"%PROGRAMFILES%\YY\YY.exe"],
    "ts3client_win64.exe": [r"%PROGRAMFILES%\TeamSpeak 3 Client\ts3client_win64.exe"],
    "mumble.exe": [r"%PROGRAMFILES%\Mumble\mumble.exe"],
}

UNINSTALL_ROOTS = (
    (r"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall", "HKEY_LOCAL_MACHINE"),
    (r"SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall", "HKEY_LOCAL_MACHINE"),
    (r"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall", "HKEY_CURRENT_USER"),
)
# 注册表里的显示名 → 我们的进程名（DisplayName 里常带版本号/后缀，所以用"包含"）
DISPLAY_HINTS = {
    "oopz": "oopz.exe",
    "discord": "discord.exe",
    "kook": "kook.exe",
    "开黑啦": "kook.exe",
    "yy": "yy.exe",
    "teamspeak": "ts3client_win64.exe",
    "mumble": "mumble.exe",
}


def _registry_apps():
    """读注册表卸载项：{进程名: 安装位置}（读不到就当没有，不能让设置页报错）。"""
    import winreg

    found = {}
    for path, hive in UNINSTALL_ROOTS:
        try:
            root = winreg.OpenKey(getattr(winreg, hive), path)
        except OSError:
            continue
        try:
            index = 0
            while True:
                try:
                    child = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                try:
                    key = winreg.OpenKey(root, child)
                except OSError:
                    continue
                with key:
                    def value(name):
                        try:
                            return str(winreg.QueryValueEx(key, name)[0])
                        except OSError:
                            return ""

                    display = value("DisplayName").lower()
                    for hint, exe in DISPLAY_HINTS.items():
                        if hint in display and exe not in found:
                            folder = value("InstallLocation") or ""
                            if folder:
                                found[exe] = folder
                    # DisplayIcon 里也常写着 exe 的完整路径（本机 OOPZ 就是 D:\oopz\\oopz.exe）
                    icon = value("DisplayIcon").strip('"').split(",")[0]
                    if icon.lower().endswith(".exe"):
                        exe = Path(icon).name.lower()
                        if exe in {name for _n, names in KNOWN for name in names} and exe not in found:
                            found[exe] = str(Path(icon).parent)
        finally:
            root.Close()
    return found


def _exe_in(folder, names):
    """安装位置里有没有这几个 exe（往下找一层，Discord 那种 app-*\\Discord.exe 也找得到）。"""
    folder = Path(folder)
    for name in names:
        direct = folder / name
        if direct.is_file():
            return str(direct)
        hits = list(folder.glob(f"*/{name}")) + list(folder.glob(f"*/*/{name}"))
        if hits:
            return str(hits[0])
    return None


def installed():
    """装了但没在运行的：["oopz.exe", "discord.exe"]（按 KNOWN 的顺序）。"""
    found = []
    by_registry = _registry_apps()
    for _name, names in KNOWN:
        for exe in names:
            folder = by_registry.get(exe)
            if folder and _exe_in(folder, [exe]):
                found.append(exe)
                break
            for hint in INSTALL_HINTS.get(exe, []):
                if glob.glob(os.path.expandvars(hint)):
                    found.append(exe)
                    break
            if exe in found:
                break
    return found


def options():
    """设置页的下拉框：正在运行的在前面，装了没开的在后面（标"没在运行"）。

    value 是 `app:<进程名>`（按软件抓，OBS 的"应用程序音频采集"就是这条路）；播放设备那几项由
    panel_recordings 拼在后面（value 是 `dev:<设备 ID>`）。
    """
    live = running()
    out = [{"value": f"app:{one['exe']}", "name": f"{one['name']}（正在运行）"} for one in live]
    seen = {one["exe"] for one in live}
    for exe in installed():
        if exe in seen:
            continue
        out.append({"value": f"app:{exe}", "name": f"{label_of(exe)}（没在运行，开了游戏时记）"})
    return out