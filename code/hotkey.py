"""打开 Evo 的全局快捷键（2026-12-08 用户要的：打游戏时按一个键就把面板叫出来）。

**为什么不算钩子（AGENTS.md 原则 1）**：这里用的是 Windows 自己的 `RegisterHotKey` / `UnregisterHotKey`
（user32）。它不监听按键流、不拦截、不改写别人的输入：只是跟系统说一句"按下这个组合键时，给这个窗口发一条
WM_HOTKEY 消息"，按下时别的程序照样收到自己的键。没有 SetWindowsHookEx、不装 DLL、不注入任何进程，也不模拟按键。
注册在 Evo 自己的托盘进程里，对着一个只收消息的小窗口（消息窗口，HWND_MESSAGE，不显示），不是游戏窗口。

- 在 Evo 主程序里默认关闭，按需开启：可在「设置 → 常规 → 打开面板快捷键」里配置并保存（写入数据文件夹
  settings.json 的 `open_hotkey`，推荐示例 `Ctrl+Alt+E`，重启 Evo 后生效），也可临时设环境变量
  `EVO_HOTKEY` 覆盖（置空即关闭；详见 docs/底座.md"打开软件的快捷键"）
- 注册失败（组合键被别的软件占了、写错了）**不抛异常、不影响托盘**：`error` 里是一句人话，
  由 evo_app.py 弹托盘通知告诉玩家（原则 2：不静默失败）
- 同一个组合键在一个 Evo 里只注册一次；退出时 UnregisterHotKey
- 只用 ctypes（Windows 自带），不加任何依赖

单独试：python code/hotkey.py        （按 Ctrl+Alt+E 打印一行；Ctrl+C 退出）
测试：python tests/test_hotkey.py
"""

import ctypes
import threading
import time
from ctypes import wintypes

DEFAULT_COMBO = "Ctrl+Alt+E"
SETTING_KEY = "open_hotkey"
ENV_NAME = "EVO_HOTKEY"
HOTKEY_ID = 0xE0E0

WM_HOTKEY = 0x0312
WM_DESTROY = 0x0002
WM_APP_STOP = 0x8000 + 1

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
HWND_MESSAGE = -3

ERROR_INVALID_WINDOW_HANDLE = 1400
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "cmd": MOD_WIN,
}
MODIFIER_ORDER = ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"), (MOD_WIN, "Win"))

KEYS = {}
for _letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    KEYS[_letter.lower()] = ord(_letter)
for _digit in "0123456789":
    KEYS[_digit] = ord(_digit)
for _n in range(1, 25):
    KEYS[f"f{_n}"] = 0x70 + _n - 1
KEYS.update({
    "space": 0x20, "空格": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "回车": 0x0D,
    "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "insert": 0x2D, "ins": 0x2D,
    "delete": 0x2E, "del": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "pause": 0x13, "printscreen": 0x2C,
})
KEY_NAMES = {}
for _key, _vk in KEYS.items():
    if len(_key) == 1 and _key.isalpha():
        KEY_NAMES.setdefault(_vk, _key.upper())
    elif len(_key) == 1 and _key.isdigit():
        KEY_NAMES.setdefault(_vk, _key)
    elif _key.startswith("f") and _key[1:].isdigit():
        KEY_NAMES.setdefault(_vk, _key.upper())
KEY_NAMES.update({
    0x20: "Space", 0x09: "Tab", 0x0D: "Enter", 0x1B: "Esc", 0x08: "Backspace", 0x2D: "Insert",
    0x2E: "Delete", 0x24: "Home", 0x23: "End", 0x21: "PageUp", 0x22: "PageDown", 0x26: "Up",
    0x28: "Down", 0x25: "Left", 0x27: "Right", 0x13: "Pause", 0x2C: "PrintScreen",
})

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_u32.RegisterHotKey.restype = wintypes.BOOL
_u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.UnregisterHotKey.restype = wintypes.BOOL
_u32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
]
_u32.CreateWindowExW.restype = ctypes.c_void_p
_u32.DestroyWindow.argtypes = [wintypes.HWND]
_u32.DestroyWindow.restype = wintypes.BOOL
_u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.PostMessageW.restype = wintypes.BOOL
_u32.PostQuitMessage.argtypes = [ctypes.c_int]
_u32.PostQuitMessage.restype = None
_u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.DefWindowProcW.restype = ctypes.c_ssize_t
_u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u32.GetMessageW.restype = wintypes.BOOL
_u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.TranslateMessage.restype = wintypes.BOOL
_u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.DispatchMessageW.restype = ctypes.c_ssize_t
_u32.RegisterClassW.argtypes = [ctypes.c_void_p]
_u32.RegisterClassW.restype = wintypes.ATOM
_u32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_u32.UnregisterClassW.restype = wintypes.BOOL
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_k32.GetModuleHandleW.restype = ctypes.c_void_p

_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


class HotkeyError(ValueError):
    """快捷键的写法不对（给玩家看的说明在 str(e) 里）。"""


def parse(combo):
    """'Ctrl+Alt+E' → (修饰键, 主键的 VK)。写法不对抛 HotkeyError（一句人话）。
    至少要有 Ctrl / Alt / Win 里的一个：只有 Shift+F1 这种几乎一定会和游戏、系统撞上。"""
    if not isinstance(combo, str) or not combo.strip():
        raise HotkeyError("没有写快捷键")
    parts = [p.strip() for p in combo.replace("＋", "+").split("+")]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        raise HotkeyError(f"“{combo}”里只有一个键，快捷键要写成 Ctrl+Alt+E 这样（一个 Ctrl / Alt / Win 键加一个别的键）")
    *modifier_parts, key_part = parts
    mods = 0
    for part in modifier_parts:
        bit = MODIFIERS.get(part.lower())
        if bit is None:
            raise HotkeyError(f"“{part}”这个修饰键不认识：只能写 Ctrl、Alt、Shift、Win")
        mods |= bit
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise HotkeyError("快捷键里至少要有一个 Ctrl、Alt 或 Win 键（只有 Shift 的很容易和游戏、系统撞上）")
    vk = KEYS.get(key_part.lower())
    if vk is None:
        raise HotkeyError(
            f"“{key_part}”这个键不支持：可以写 A–Z、0–9、F1–F24，或者 Space、Tab、Enter、Esc、"
            "Insert、Delete、Home、End、PageUp、PageDown、方向键"
        )
    return mods, vk


def label(mods, vk):
    """(修饰键, VK) → 'Ctrl+Alt+E'（显示用）。"""
    names = [name for bit, name in MODIFIER_ORDER if mods & bit]
    names.append(KEY_NAMES.get(vk) or f"0x{vk:02X}")
    return "+".join(names)


def normalize(combo):
    """写法规整成 Ctrl+Alt+E 这样；写法不对抛 HotkeyError。"""
    return label(*parse(combo))


def reason(code):
    """RegisterHotKey 失败的错误码 → 给玩家看的一句话。"""
    if code == ERROR_HOTKEY_ALREADY_REGISTERED:
        return "这个组合键已经被别的软件占用了"
    if code == ERROR_INVALID_WINDOW_HANDLE:
        return "Evo 自己的窗口没准备好"
    if code == 87:
        return "系统不接受这个组合键"
    return f"系统不让注册（错误码 {code}）"


class Hotkey:
    """注册一个组合键：按下时调用 on_press（在 Evo 自己的消息线程里调，很轻，只该转手去做别的事）。

    start() 之后用 wait(秒) 等注册结果：True = 注册上了；False = 没注册上，原因在 error 里（一句人话）。
    stop() 注销并让消息线程退出。注册不上不影响 Evo 别的功能（双击图标、托盘菜单照样能打开面板）。"""

    def __init__(self, combo=DEFAULT_COMBO, on_press=None, log=None):
        self.raw = combo
        self.on_press = on_press
        self.log = log or (lambda _msg: None)
        self.error = None
        self.presses = 0
        self.handle = None
        self._lock = threading.Lock()
        self._thread = None
        # 此处有意为之 必须一直留着防止窗口过程回调被垃圾回收
        self._wndproc = None
        self._ready = threading.Event()
        self._stopping = False
        self._id = HOTKEY_ID
        try:
            self.mods, self.vk = parse(combo)
            self.text = label(self.mods, self.vk)
            self._bad = None
        except HotkeyError as e:
            self.mods, self.vk = 0, 0
            self.text = str(combo or "")
            self.error, self._bad = str(e), str(e)

    def start(self):
        with self._lock:
            if self._stopping or self._thread is not None:
                return
            if self._bad is not None:
                self._ready.set()
                return
            self._thread = threading.Thread(target=self._loop, name="hotkey", daemon=True)
            self._thread.start()

    def wait(self, timeout=3.0):
        """等注册结果：注册上了 True；没注册上（被占用、写法不对、超时）False，原因在 error 里。"""
        self._ready.wait(timeout)
        return self._ready.is_set() and self.error is None

    def press(self, wait=1.0):
        """对着自己的消息窗口发一条 WM_HOTKEY，等于"按了一下"（不模拟真的按键输入，只走自己这一条路）。
        窗口还没建好、或者消息线程没理它时返回 False。"""
        with self._lock:
            hwnd = self.handle
        if not hwnd:
            return False
        before = self.presses
        if not _u32.PostMessageW(hwnd, WM_HOTKEY, self._id, 0):
            return False
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self.presses > before:
                return True
            time.sleep(0.02)
        return False

    def _loop(self):
        class_name = f"EvoHotkey{id(self):x}"
        instance = _k32.GetModuleHandleW(None)
        class_registered = False
        registered = False
        hwnd = None
        destroyed = False

        def proc(hwnd_arg, msg, wparam, lparam):
            nonlocal destroyed
            if msg == WM_HOTKEY:
                try:
                    if self.on_press is not None:
                        self.on_press()
                except Exception as e:
                    self.log(f"打开面板的快捷键：按下去要做的动作出错了（{type(e).__name__}: {e}）")
                finally:
                    self.presses += 1
                return 0
            if msg == WM_APP_STOP:
                _u32.DestroyWindow(hwnd_arg)
                return 0
            if msg == WM_DESTROY:
                destroyed = True
                _u32.PostQuitMessage(0)
                return 0
            return _u32.DefWindowProcW(hwnd_arg, msg, wparam, lparam)

        self._wndproc = _WNDPROC(proc)
        wc = _WNDCLASS(
            style=0, lpfnWndProc=self._wndproc, cbClsExtra=0, cbWndExtra=0, hInstance=instance,
            hIcon=None, hCursor=None, hbrBackground=None, lpszMenuName=None, lpszClassName=class_name,
        )
        try:
            if not _u32.RegisterClassW(ctypes.byref(wc)):
                with self._lock:
                    self.error = "Evo 自己的窗口没建起来"
                return
            class_registered = True
            hwnd = _u32.CreateWindowExW(
                0, class_name, "Evo 快捷键", 0, 0, 0, 0, 0,
                ctypes.c_void_p(HWND_MESSAGE), None, instance, None,
            )
            if not hwnd:
                with self._lock:
                    self.error = "Evo 自己的窗口没建起来"
                return
            err_msg = None
            with self._lock:
                if self._stopping:
                    _u32.DestroyWindow(hwnd)
                    return
                if _u32.RegisterHotKey(hwnd, self._id, self.mods | MOD_NOREPEAT, self.vk):
                    registered = True
                    self.handle = hwnd
                    self.error = None
                else:
                    err_msg = reason(ctypes.get_last_error())
                    self.error = err_msg
            if err_msg is not None:
                self.log(f"打开面板的快捷键 {self.text} 没注册上：{err_msg}")
                self._ready.set()
                _u32.DestroyWindow(hwnd)
                return
            self._ready.set()
            msg = wintypes.MSG()
            while not self._stopping:
                got = _u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if got in (0, -1):
                    break
                _u32.TranslateMessage(ctypes.byref(msg))
                _u32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if registered:
                _u32.UnregisterHotKey(hwnd, self._id)
            if hwnd and not destroyed:
                _u32.DestroyWindow(hwnd)
            with self._lock:
                self.handle = None
            if class_registered:
                _u32.UnregisterClassW(class_name, instance)
            self._ready.set()

    def stop(self):
        """注销快捷键、让消息线程退出。没注册上 / 没启动时什么都不做。可以重复调。"""
        with self._lock:
            self._stopping = True
            hwnd = self.handle
            thread = self._thread
        if hwnd:
            _u32.PostMessageW(hwnd, WM_APP_STOP, 0, 0)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)
            if thread.is_alive():
                self.log("打开面板的快捷键：消息线程没退出，先不管它了")


def main():
    """单独试：按 Ctrl+Alt+E 打印一行，Ctrl+C 退出。"""
    key = Hotkey(DEFAULT_COMBO, lambda: print("按下了！（真的要做的动作是打开 Evo 面板）"), log=print)
    key.start()
    if not key.wait(3):
        print(f"{key.text} 没注册上：{key.error}")
        return 1
    print(f"快捷键 {key.text} 注册上了，按一下试试（Ctrl+C 退出）")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    key.stop()
    print("已注销")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
