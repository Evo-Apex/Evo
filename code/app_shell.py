"""缺 WebView2 或初始化失败时的独立应用窗口兜底与原生选目录（纯标准库 + Win32 ctypes，零重依赖）。

- 探测本机已安装的 Chromium 内核浏览器（Edge / Chrome / Brave / Vivaldi），以 --app= 模式与独占用户目录
  启动独立窗口（无地址栏、无标签页，任务栏独立图标），再次打开 Evo 时直接把现有窗口调到前台而不重复开标签页
- 提供不依赖 pywebview / tkinter 的 Win32 原生选目录对话框（IFileOpenDialog 优先，SHBrowseForFolderW 兜底）
"""

import ctypes
import logging
import os
import re
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

BROWSERS = (
    ("Edge", "msedge.exe", (
        ("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
        ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
        ("LOCALAPPDATA", r"Microsoft\Edge\Application\msedge.exe"),
    )),
    ("Chrome", "chrome.exe", (
        ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
        ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
        ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
    )),
    ("Brave", "brave.exe", (
        ("ProgramFiles", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ("ProgramFiles(x86)", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ("LOCALAPPDATA", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    )),
    ("Vivaldi", "vivaldi.exe", (
        ("LOCALAPPDATA", r"Vivaldi\Application\vivaldi.exe"),
        ("ProgramFiles", r"Vivaldi\Application\vivaldi.exe"),
    )),
)

APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
WINDOW_SIZE = (1280, 860)
CHROMIUM_CLASS_PREFIX = "Chrome_WidgetWin_"
SW_RESTORE = 9
WM_CLOSE = 0x0010
GW_OWNER = 4
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
COINIT_APARTMENTTHREADED = 0x2
COINIT_DISABLE_OLE1DDE = 0x4
CLSCTX_INPROC_SERVER = 0x1
FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
FOS_PATHMUSTEXIST = 0x00000800
SIGDN_FILESYSPATH = 0x80058000
S_OK = 0
BIF_RETURNONLYFSDIRS = 0x0001
BIF_EDITBOX = 0x0010
BIF_NEWDIALOGSTYLE = 0x0040
BFFM_INITIALIZED = 1
BFFM_SETSELECTIONW = 0x0467
OFN_OVERWRITEPROMPT = 0x00000002
OFN_HIDEREADONLY = 0x00000004
OFN_NOCHANGEDIR = 0x00000008
OFN_PATHMUSTEXIST = 0x00000800
OFN_FILEMUSTEXIST = 0x00001000
OFN_EXPLORER = 0x00080000

_PICK_LOCK = threading.Lock()


def _registry_value(root, path, name):
    try:
        with winreg.OpenKey(root, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _clean_path(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip().strip('"')
    return text or None


def find_chromium_browser(*, registry_value=_registry_value, exists=os.path.isfile, env=None):
    """查找本机可用的 Chromium 浏览器，返回 (显示名, 可执行文件 Path) 或 None。"""
    source = os.environ if env is None else env
    for label, exe_name, defaults in BROWSERS:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            hit = _clean_path(registry_value(root, rf"{APP_PATHS_KEY}\{exe_name}", ""))
            if hit and exists(hit):
                return label, Path(hit)
        for env_key, rel in defaults:
            base = source.get(env_key)
            if not base:
                continue
            candidate = os.path.join(base, rel)
            if exists(candidate):
                return label, Path(candidate)
    return None


def build_app_args(exe, url, profile_dir, *, size=WINDOW_SIZE):
    """构造独立应用窗口启动参数，使用独占用户目录隔离玩家日常浏览器。"""
    return [
        str(exe),
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={size[0]},{size[1]}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-mode",
    ]


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _pid_family(root_pid):
    """枚举 root_pid 及其后代进程号，兼容浏览器启动器转交主进程的场景。"""
    pids = {int(root_pid)}
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return pids
    edges = []
    try:
        entry = _ProcessEntry32W(dwSize=ctypes.sizeof(_ProcessEntry32W))
        if k32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                edges.append((entry.th32ProcessID, entry.th32ParentProcessID))
                if not k32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        k32.CloseHandle(snap)
    changed = True
    while changed:
        changed = False
        for child, parent in edges:
            if parent in pids and child not in pids:
                pids.add(child)
                changed = True
    return pids


def find_window_for_pids(pids):
    """查找属于指定进程集合的顶层 Chromium 可见窗口句柄，找不到返回 None。"""
    if not pids:
        return None
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    u32.GetWindow.restype = wintypes.HWND
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    found = []
    class_buf = ctypes.create_unicode_buffer(128)

    @enum_proc
    def visit(hwnd, _lparam):
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        if not u32.IsWindowVisible(hwnd) or u32.GetWindow(hwnd, GW_OWNER):
            return True
        if u32.GetClassNameW(hwnd, class_buf, len(class_buf)) and class_buf.value.startswith(CHROMIUM_CLASS_PREFIX):
            found.append((int(hwnd), int(pid.value)))
            return False
        return True

    u32.EnumWindows(visit, 0)
    return found[0] if found else None


def focus_window(hwnd, pid=None):
    """将已有独立应用窗口还原并激活到前台。"""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.IsWindow.argtypes = [wintypes.HWND]
    u32.IsIconic.argtypes = [wintypes.HWND]
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    if not hwnd or not u32.IsWindow(hwnd):
        return False
    if pid:
        u32.AllowSetForegroundWindow(int(pid))
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, SW_RESTORE)
    u32.SetForegroundWindow(hwnd)
    return True


def close_window(hwnd):
    """向独立应用窗口发送 WM_CLOSE 优雅关闭，不触碰玩家其他浏览器窗口。"""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.IsWindow.argtypes = [wintypes.HWND]
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    if hwnd and u32.IsWindow(hwnd):
        return bool(u32.PostMessageW(hwnd, WM_CLOSE, 0, 0))
    return False


class AppShell:
    """运行中的 Chromium 独立应用窗口句柄，支持存活检查、前台唤回与退出关闭。"""

    def __init__(self, name, proc, profile_dir):
        self.name = name
        self._proc = proc
        self.profile_dir = Path(profile_dir)
        self._hwnd = None
        self._win_pid = None
        self._seen_window = False

    def _locate(self):
        if self._hwnd:
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            u32.IsWindow.argtypes = [wintypes.HWND]
            if u32.IsWindow(self._hwnd):
                self._seen_window = True
                return self._hwnd, self._win_pid
            self._hwnd = None
            self._win_pid = None
        if self._proc is None:
            return None, None
        found = find_window_for_pids(_pid_family(self._proc.pid))
        if found is not None:
            self._hwnd, self._win_pid = found
            self._seen_window = True
            return self._hwnd, self._win_pid
        return None, None

    def is_alive(self):
        hwnd, _ = self._locate()
        if hwnd is not None:
            return True
        if self._seen_window:
            return False
        return self._proc is not None and self._proc.poll() is None

    def focus(self):
        hwnd, pid = self._locate()
        if hwnd is not None:
            return focus_window(hwnd, pid)
        if self._seen_window:
            return False
        return self._proc is not None and self._proc.poll() is None

    def wait_closed(self, poll_seconds=0.5):
        """等待该独立应用窗口关闭，供托盘在首次关窗时弹出后台运行提示。"""
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._locate()[0] is not None:
                break
            if self._proc is not None and self._proc.poll() is not None:
                break
            time.sleep(0.15)
        while self.is_alive():
            time.sleep(poll_seconds)

    def close(self):
        hwnd, _ = self._locate()
        if hwnd is not None:
            close_window(hwnd)
        elif self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass


def launch_app_window(url, profile_dir, *, browser=None, popen=subprocess.Popen, size=WINDOW_SIZE):
    """以独立应用窗口模式启动 Chromium 浏览器；本机无可用浏览器或启动失败时返回 None。"""
    picked = browser if browser is not None else find_chromium_browser()
    if picked is None:
        return None
    name, exe = picked
    profile = Path(profile_dir)
    profile.mkdir(parents=True, exist_ok=True)
    args = build_app_args(exe, url, profile, size=size)
    try:
        proc = popen(args)
    except OSError:
        return None
    return AppShell(name, proc, profile)


# 纯 Win32 原生选目录对话框

class _Guid(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text):
        parts = text.strip("{}").split("-")
        tail = bytes.fromhex(parts[3] + parts[4])
        return cls(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*tail))


CLSID_FILE_OPEN_DIALOG = _Guid.from_str("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}")
IID_IFILE_OPEN_DIALOG = _Guid.from_str("{D57C7288-D4AD-4768-BE02-9D969532D960}")
IID_ISHELL_ITEM = _Guid.from_str("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")


def _com_method(ptr, index, restype, *argtypes):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtable[index])


def _pick_folder_vista(start, title):
    ole32 = ctypes.WinDLL("ole32")
    shell32 = ctypes.WinDLL("shell32")
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_Guid), ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p),
    ]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long

    dialog = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(
        ctypes.byref(CLSID_FILE_OPEN_DIALOG), None, CLSCTX_INPROC_SERVER,
        ctypes.byref(IID_IFILE_OPEN_DIALOG), ctypes.byref(dialog),
    )
    if hr < 0 or not dialog.value:
        return None, False
    result_item = ctypes.c_void_p()
    init_item = ctypes.c_void_p()
    path_ptr = ctypes.c_void_p()
    try:
        get_options = _com_method(dialog, 10, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))
        set_options = _com_method(dialog, 9, ctypes.c_long, wintypes.DWORD)
        set_folder = _com_method(dialog, 12, ctypes.c_long, ctypes.c_void_p)
        set_title = _com_method(dialog, 17, ctypes.c_long, wintypes.LPCWSTR)
        show = _com_method(dialog, 3, ctypes.c_long, wintypes.HWND)
        get_result = _com_method(dialog, 20, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))

        opts = wintypes.DWORD(0)
        if get_options(dialog, ctypes.byref(opts)) >= 0:
            set_options(dialog, opts.value | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST)
        if title:
            set_title(dialog, str(title))
        if start and os.path.isdir(start):
            if shell32.SHCreateItemFromParsingName(
                str(start), None, ctypes.byref(IID_ISHELL_ITEM), ctypes.byref(init_item)
            ) == S_OK and init_item.value:
                set_folder(dialog, init_item)
        if show(dialog, None) != S_OK:
            return None, True
        if get_result(dialog, ctypes.byref(result_item)) != S_OK or not result_item.value:
            return None, True
        get_name = _com_method(result_item, 5, ctypes.c_long, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))
        if get_name(result_item, SIGDN_FILESYSPATH, ctypes.byref(path_ptr)) == S_OK and path_ptr.value:
            return ctypes.wstring_at(path_ptr.value), True
        return None, True
    finally:
        if path_ptr.value:
            ole32.CoTaskMemFree(path_ptr)
        for item in (result_item, init_item, dialog):
            if item.value:
                _com_method(item, 2, wintypes.ULONG)(item)


class _BrowseInfoW(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND),
        ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", wintypes.LPWSTR),
        ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", wintypes.UINT),
        ("lpfn", ctypes.c_void_p),
        ("lParam", wintypes.LPARAM),
        ("iImage", ctypes.c_int),
    ]


def _pick_folder_legacy(start, title):
    shell32 = ctypes.WinDLL("shell32")
    ole32 = ctypes.WinDLL("ole32")
    u32 = ctypes.WinDLL("user32")
    shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(_BrowseInfoW)]
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.SendMessageW.restype = ctypes.c_ssize_t

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND, wintypes.UINT, wintypes.LPARAM, wintypes.LPARAM)
    init_path = str(start) if start and os.path.isdir(start) else ""

    @cb_type
    def callback(hwnd, msg, _lp, _data):
        if msg == BFFM_INITIALIZED and init_path:
            buf = ctypes.create_unicode_buffer(init_path)
            u32.SendMessageW(hwnd, BFFM_SETSELECTIONW, 1, ctypes.addressof(buf))
        return 0

    display = ctypes.create_unicode_buffer(260)
    info = _BrowseInfoW(
        hwndOwner=None,
        pidlRoot=None,
        pszDisplayName=ctypes.cast(display, wintypes.LPWSTR),
        lpszTitle=str(title or "选择文件夹"),
        ulFlags=BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE | BIF_EDITBOX,
        lpfn=ctypes.cast(callback, ctypes.c_void_p).value,
        lParam=0,
        iImage=0,
    )
    pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
    if not pidl:
        return None
    try:
        out = ctypes.create_unicode_buffer(32768)
        return out.value if shell32.SHGetPathFromIDListW(pidl, out) else None
    finally:
        ole32.CoTaskMemFree(pidl)


def _pick_folder_sta(start, title):
    u32 = ctypes.WinDLL("user32")
    u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u32.AllowSetForegroundWindow(os.getpid())
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
    inited = hr >= 0
    try:
        chosen, used = _pick_folder_vista(start, title)
        if used:
            return chosen
        return _pick_folder_legacy(start, title)
    finally:
        if inited:
            ole32.CoUninitialize()


def pick_folder(start="", title="选择文件夹"):
    """在独立 STA 线程里弹出 Windows 原生选目录对话框，取消或已有对话框打开时返回 None。"""
    if not _PICK_LOCK.acquire(blocking=False):
        return None
    result = [None]

    def worker():
        try:
            result[0] = _pick_folder_sta(start, title)
        except Exception as exc:  # noqa: BLE001 对话框调用异常记日志并降级为空取消不炸面板
            logging.getLogger("evo").warning("弹出原生选目录对话框失败：%s", exc)
            result[0] = None

    try:
        thread = threading.Thread(target=worker, name="folder-picker", daemon=True)
        thread.start()
        thread.join()
        return result[0]
    finally:
        _PICK_LOCK.release()


class _OpenFileNameW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR),
        ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD),
        ("lpstrFile", wintypes.LPWSTR),
        ("nMaxFile", wintypes.DWORD),
        ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD),
        ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR),
        ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD),
        ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR),
        ("lCustData", wintypes.LPARAM),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


def _build_filter_str(filters):
    """构造 Win32 GetOpenFileNameW 所需的双 NUL 结尾过滤串"""
    parts = []
    for label, pattern in (filters or ()):
        clean_label = str(label).replace("\x00", "")
        clean_pattern = str(pattern).replace("\x00", "")
        if clean_label and clean_pattern:
            parts.append(f"{clean_label}\0{clean_pattern}\0")
    return "".join(parts) + "\0" if parts else ""


def _pick_file_dialog(start, title, filters):
    comdlg32 = ctypes.WinDLL("comdlg32")
    comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(_OpenFileNameW)]
    comdlg32.GetOpenFileNameW.restype = wintypes.BOOL

    filter_text = _build_filter_str(filters)
    # 此处有意为之 保持缓冲区引用存活并按 LPCWSTR 传入避免内嵌 NUL 被截断
    filter_buf = ctypes.create_unicode_buffer(filter_text, len(filter_text)) if filter_text else None
    out = ctypes.create_unicode_buffer(32768)
    init_dir = str(start) if start and os.path.isdir(start) else None
    ofn = _OpenFileNameW(
        lStructSize=ctypes.sizeof(_OpenFileNameW),
        lpstrFilter=ctypes.cast(filter_buf, wintypes.LPCWSTR) if filter_buf is not None else None,
        nFilterIndex=1 if filter_buf is not None else 0,
        lpstrFile=ctypes.cast(out, wintypes.LPWSTR),
        nMaxFile=len(out),
        lpstrInitialDir=init_dir,
        lpstrTitle=str(title) if title else None,
        Flags=OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_EXPLORER | OFN_HIDEREADONLY,
    )
    if not comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
        return None
    return out.value or None


def _pick_file_sta(start, title, filters):
    u32 = ctypes.WinDLL("user32")
    u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u32.AllowSetForegroundWindow(os.getpid())
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
    inited = hr >= 0
    try:
        return _pick_file_dialog(start, title, filters)
    finally:
        if inited:
            ole32.CoUninitialize()


def pick_file(start="", title="选择视频文件", filters=(("MP4 视频 (*.mp4)", "*.mp4"),)):
    """在独立 STA 线程里弹出 Windows 原生选文件对话框 取消或已有对话框打开时返回 None"""
    if not _PICK_LOCK.acquire(blocking=False):
        return None
    result = [None]

    def worker():
        try:
            result[0] = _pick_file_sta(start, title, filters)
        except Exception as exc:  # noqa: BLE001 对话框调用异常记日志并降级为空取消不炸面板
            logging.getLogger("evo").warning("弹出原生选文件对话框失败：%s", exc)
            result[0] = None

    try:
        thread = threading.Thread(target=worker, name="file-picker", daemon=True)
        thread.start()
        thread.join()
        return result[0]
    finally:
        _PICK_LOCK.release()


def _default_ext(filters):
    """从过滤器第一项提取默认扩展名 不含点号 非简单通配格式返回 None"""
    if not filters:
        return None
    first = filters[0]
    if not isinstance(first, (tuple, list)) or len(first) < 2:
        return None
    pattern = str(first[1] or "").strip().replace("\x00", "")
    if not pattern.startswith("*.") or ";" in pattern or " " in pattern:
        return None
    ext = pattern[2:].strip().lower()
    if not ext or any(ch in ext for ch in "*?/\\:"):
        return None
    return ext


def _ensure_default_ext(path_str, filters):
    """用户未输入扩展名时按过滤器首项补全默认后缀"""
    if not path_str:
        return path_str
    ext = _default_ext(filters)
    if ext and not path_str.lower().endswith(f".{ext}"):
        return f"{path_str}.{ext}"
    return path_str


def _save_file_dialog(start, default_name, title, filters):
    comdlg32 = ctypes.WinDLL("comdlg32")
    comdlg32.GetSaveFileNameW.argtypes = [ctypes.POINTER(_OpenFileNameW)]
    comdlg32.GetSaveFileNameW.restype = wintypes.BOOL

    filter_text = _build_filter_str(filters)
    # 此处有意为之 保持缓冲区引用存活并按 LPCWSTR 传入避免内嵌 NUL 被截断
    filter_buf = ctypes.create_unicode_buffer(filter_text, len(filter_text)) if filter_text else None
    clean_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(default_name or "")).strip(" .")[:200]
    out = ctypes.create_unicode_buffer(clean_name, 32768)
    init_dir = str(start) if start and os.path.isdir(start) else None
    ofn = _OpenFileNameW(
        lStructSize=ctypes.sizeof(_OpenFileNameW),
        lpstrFilter=ctypes.cast(filter_buf, wintypes.LPCWSTR) if filter_buf is not None else None,
        nFilterIndex=1 if filter_buf is not None else 0,
        lpstrFile=ctypes.cast(out, wintypes.LPWSTR),
        nMaxFile=len(out),
        lpstrInitialDir=init_dir,
        lpstrTitle=str(title) if title else None,
        lpstrDefExt=_default_ext(filters),
        Flags=OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_EXPLORER | OFN_HIDEREADONLY,
    )
    if not comdlg32.GetSaveFileNameW(ctypes.byref(ofn)):
        return None
    return out.value or None


def _save_file_sta(start, default_name, title, filters):
    u32 = ctypes.WinDLL("user32")
    u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u32.AllowSetForegroundWindow(os.getpid())
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
    inited = hr >= 0
    try:
        return _save_file_dialog(start, default_name, title, filters)
    finally:
        if inited:
            ole32.CoUninitialize()


def save_file(start="", default_name="", title="保存复盘包", filters=(("Evo 复盘包 (*.zip)", "*.zip"),)):
    """在独立 STA 线程里弹出 Windows 原生保存文件对话框 取消或已有对话框打开时返回 None"""
    if not _PICK_LOCK.acquire(blocking=False):
        return None
    result = [None]

    def worker():
        try:
            result[0] = _save_file_sta(start, default_name, title, filters)
        except Exception as exc:  # noqa: BLE001 对话框调用异常记日志并降级为空取消不炸面板
            logging.getLogger("evo").warning("弹出原生保存文件对话框失败：%s", exc)
            result[0] = None

    try:
        thread = threading.Thread(target=worker, name="file-saver", daemon=True)
        thread.start()
        thread.join()
        return _ensure_default_ext(result[0], filters) if result[0] else None
    finally:
        _PICK_LOCK.release()
