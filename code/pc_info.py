"""匿名统计里的电脑配置（2026-11-30 用户决定，用来找赞助商合作）：显卡型号、CPU 型号、内存档位、主显示器的刷新率、
是笔记本还是台式。只读 Windows 自带的接口（DXGI 列显卡、注册表里的 CPU 名字、内存大小、显示设置、电源状态），
不碰游戏进程，不加依赖。托盘进程第一次用到时读一次，之后一直用这一份（profile）。

只用标准库：托盘进程（telemetry.py）导入它，不能带上识别引擎、dxcam。
用法：python code/pc_info.py   → 打印读到的配置
"""

import ctypes
import re
import winreg
from ctypes import wintypes

RAM_STEPS = (4, 8, 12, 16, 24, 32, 48, 64, 96, 128)  # 内存档位（GB）：只发落在哪一档（取不超过它的最大一档）
CPU_KEY = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
DXGI_ADAPTER_FLAG_SOFTWARE = 2  # 软件模拟的显卡（微软基本呈现驱动）
DXGI_ERROR_NOT_FOUND = -2005270526  # 0x887A0002：显卡列完了
GPU_VENDORS = {0x10DE: "NVIDIA", 0x1002: "AMD", 0x8086: "Intel", 0x1414: "微软，软件模拟的"}
QDC_ONLY_ACTIVE_PATHS = 2
GET_SOURCE_NAME, GET_TARGET_NAME, GET_COLOR_INFO, GET_COLOR_INFO_2 = 1, 2, 9, 15
COLOR_MODE_HDR = 2
NO_BATTERY, UNKNOWN_BATTERY = 128, 255  # GetSystemPowerStatus 的 BatteryFlag
_cache = {}
_user32_dll = None


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _ADAPTER_DESC1(ctypes.Structure):  # DXGI_ADAPTER_DESC1
    _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint), ("DeviceId", ctypes.c_uint),
                ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint), ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID), ("Flags", ctypes.c_uint)]


class _POWER_STATUS(ctypes.Structure):  # SYSTEM_POWER_STATUS
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD),
                ("BatteryFullLifeTime", wintypes.DWORD)]


class _DEVMODEW(ctypes.Structure):  # DEVMODEW（显示器那一版的字段）：只用 dmDisplayFrequency
    _fields_ = [("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", wintypes.WORD),
                ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
                ("dmFields", wintypes.DWORD), ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
                ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
                ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32),
                ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD),
                ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD),
                ("dmICMIntent", wintypes.DWORD), ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]


class _RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class _PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("statusFlags", ctypes.c_uint32)]


class _PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32), ("scaling", ctypes.c_uint32),
                ("refreshRate", _RATIONAL), ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", wintypes.BOOL),
                ("statusFlags", ctypes.c_uint32)]


class _PATH(ctypes.Structure):
    _fields_ = [("sourceInfo", _PATH_SOURCE), ("targetInfo", _PATH_TARGET), ("flags", ctypes.c_uint32)]


class _MODE(ctypes.Structure):  # DISPLAYCONFIG_MODE_INFO：只占位（64 字节），不读里面的内容
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32), ("adapterId", _LUID),
                ("data", ctypes.c_uint64 * 6)]


class _HEADER(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int32), ("size", ctypes.c_uint32), ("adapterId", _LUID), ("id", ctypes.c_uint32)]


class _SOURCE_NAME(ctypes.Structure):
    _fields_ = [("header", _HEADER), ("viewGdiDeviceName", ctypes.c_wchar * 32)]


class _TARGET_NAME(ctypes.Structure):
    _fields_ = [("header", _HEADER), ("flags", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                ("edidManufactureId", ctypes.c_uint16), ("edidProductCodeId", ctypes.c_uint16),
                ("connectorInstance", ctypes.c_uint32), ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
                ("monitorDevicePath", ctypes.c_wchar * 128)]


class _COLOR_INFO(ctypes.Structure):  # DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO；_2（Windows 11 24H2 起）多一项 activeColorMode
    _fields_ = [("header", _HEADER), ("value", ctypes.c_uint32), ("colorEncoding", ctypes.c_uint32),
                ("bitsPerColorChannel", ctypes.c_uint32), ("activeColorMode", ctypes.c_uint32)]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", ctypes.c_wchar * 32)]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                      wintypes.LPARAM)


def clean_name(text, limit=80):
    """型号名字整理成一样的写法，统计时同一型号算在一起：去掉 (R)、(TM)，CPU 名字后面的频率、"8-Core Processor"
    这类，多余的空格。空的返回 None。"""
    text = re.sub(r"\((R|TM|tm|C)\)|®|™", "", str(text or ""))
    text = re.sub(r"\s+@\s*[\d.]+\s*[GM]Hz.*$", "", text)  # Intel 老型号："... CPU @ 3.60GHz"
    text = re.sub(r"\s+\d+-Core Processor\s*$", "", text, flags=re.I)  # AMD："... 5800X 8-Core Processor"
    text = re.sub(r"\s+(CPU|Processor)\s*$", "", text, flags=re.I)
    text = " ".join(text.split())
    return text[:limit] or None


def _com_call(obj, index, restype, *argtypes):
    """调 COM 对象虚函数表里第 index 个函数（不用 comtypes）。"""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _dxgi_adapters():
    """枚举 DXGI 看到的全部显卡适配器：[(名字, 厂商 ID, 专用显存字节数, Flags)]。"""
    dxgi = ctypes.WinDLL("dxgi")
    iid = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
    factory = ctypes.c_void_p()
    if dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0 or not factory:
        return []
    found = []
    try:
        enum = _com_call(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))  # EnumAdapters1
        for index in range(16):
            adapter = ctypes.c_void_p()
            if enum(factory, index, ctypes.byref(adapter)) != 0 or not adapter:  # DXGI_ERROR_NOT_FOUND：列完了
                break
            try:
                desc = _ADAPTER_DESC1()
                if _com_call(adapter, 10, ctypes.c_long, ctypes.POINTER(_ADAPTER_DESC1))(adapter, ctypes.byref(desc)) == 0:
                    found.append((desc.Description, int(desc.VendorId), int(desc.DedicatedVideoMemory), int(desc.Flags)))
            finally:
                _com_call(adapter, 2, ctypes.c_ulong)(adapter)  # Release
    finally:
        _com_call(factory, 2, ctypes.c_ulong)(factory)
    return found


def gpus():
    """DXGI 看到的显卡（包括双显卡笔记本上没接显示器的那块，不含软件模拟的）：[(名字, 专用显存字节数)]。"""
    return [(name, memory) for name, _vendor_id, memory, flags in _dxgi_adapters()
            if not flags & DXGI_ADAPTER_FLAG_SOFTWARE]


def gpu_labels(adapters=None):
    """电脑上所有的显卡（DXGI 看到的，包括没接显示器的和软件模拟的）：["名字（厂商）", ...]。"""
    items = _dxgi_adapters() if adapters is None else adapters
    return [f"{item[0]}（{GPU_VENDORS.get(item[1], f'厂商 {item[1]:#06x}')}）" for item in items]


def main_gpu(found=None):
    """打游戏用的那块显卡：专用显存最多的（独立显卡比核显多得多）。没有返回 None。"""
    found = gpus() if found is None else found
    names = [(memory, clean_name(name)) for name, memory in found if clean_name(name)]
    return max(names, key=lambda item: item[0])[1] if names else None


def cpu():
    """CPU 型号（注册表里 Windows 记的名字，整理过）。"""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CPU_KEY) as key:
        return clean_name(winreg.QueryValueEx(key, "ProcessorNameString")[0])


def ram_step(gb):
    """内存大小 → 档位：不超过它的最大一档（20 GB 算 16 档）；比最小一档还小也算最小一档。"""
    return max([step for step in RAM_STEPS if step <= gb + 0.5] or [RAM_STEPS[0]])


def ram_gb():
    """内存档位（GB）：按装了多少内存算（比 Windows 能用的多一点，16 GB 就是 16）；读不到时按能用的算。"""
    kernel32 = ctypes.WinDLL("kernel32")
    kb = ctypes.c_ulonglong()
    if kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)) and kb.value:
        return ram_step(kb.value / 1024 ** 2)

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = _MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return ram_step(status.ullTotalPhys / 1024 ** 3)


def _user32():
    """按需初始化并缓存 user32.dll 的显示查询函数签名。"""
    global _user32_dll
    if _user32_dll is None:
        dll = ctypes.WinDLL("user32")
        dll.GetDisplayConfigBufferSizes.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
                                                    ctypes.POINTER(ctypes.c_uint32)]
        dll.QueryDisplayConfig.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p, ctypes.c_void_p]
        dll.DisplayConfigGetDeviceInfo.argtypes = [ctypes.c_void_p]
        dll.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, _MONITORENUMPROC, wintypes.LPARAM]
        dll.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
        dll.EnumDisplaySettingsW.restype = wintypes.BOOL
        dll.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(_DEVMODEW)]
        set_dpi = getattr(dll, "SetThreadDpiAwarenessContext", None)
        if set_dpi is not None:
            set_dpi.restype = ctypes.c_void_p
            set_dpi.argtypes = [ctypes.c_void_p]
        _user32_dll = dll
    return _user32_dll


def _hdr(target):
    """一个显示器的 HDR 状态：{"hdr": "开" / "关（支持 HDR）" / "不支持" / ..., "bits": 每种颜色几位}。"""
    user32 = _user32()
    info = _COLOR_INFO()
    info.header = _HEADER(GET_COLOR_INFO_2, ctypes.sizeof(_COLOR_INFO), target.adapterId, target.id)
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)) == 0:  # Windows 11 24H2 起：分得清 HDR 和自动颜色管理
        supported = bool(info.value & (1 << 4))
        text = "开" if info.activeColorMode == COLOR_MODE_HDR else ("关（支持 HDR）" if supported else "不支持")
        return {"hdr": text, "bits": info.bitsPerColorChannel}
    info = _COLOR_INFO()
    info.header = _HEADER(GET_COLOR_INFO, ctypes.sizeof(_COLOR_INFO) - 4, target.adapterId, target.id)
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)) == 0:
        supported, enabled = bool(info.value & 1), bool(info.value & 2)
        text = "开" if enabled else ("关（支持 HDR）" if supported else "不支持")
        return {"hdr": text, "bits": info.bitsPerColorChannel}
    return {"hdr": "读不到", "bits": None}


def display_paths():
    """Windows 显示设置里正在用的显示器：{"\\\\.\\DISPLAY1": {"name": 显示器型号, "refresh": 刷新率, "hdr", "bits"}}。"""
    user32 = _user32()
    n_paths, n_modes = ctypes.c_uint32(), ctypes.c_uint32()
    if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), ctypes.byref(n_modes)):
        raise OSError("GetDisplayConfigBufferSizes 失败")
    paths = (_PATH * max(1, n_paths.value))()
    modes = (_MODE * max(1, n_modes.value))()
    if user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes,
                                 None):
        raise OSError("QueryDisplayConfig 失败")
    found = {}
    for path in paths[:n_paths.value]:
        source = _SOURCE_NAME()
        source.header = _HEADER(GET_SOURCE_NAME, ctypes.sizeof(_SOURCE_NAME), path.sourceInfo.adapterId,
                                path.sourceInfo.id)
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(source)):
            continue
        target = _TARGET_NAME()
        target.header = _HEADER(GET_TARGET_NAME, ctypes.sizeof(_TARGET_NAME), path.targetInfo.adapterId,
                                path.targetInfo.id)
        name = target.monitorFriendlyDeviceName if not user32.DisplayConfigGetDeviceInfo(ctypes.byref(target)) else ""
        rate = path.targetInfo.refreshRate
        found[source.viewGdiDeviceName] = {"name": name or None,
                                           "refresh": round(rate.Numerator / rate.Denominator, 2) if rate.Denominator else None,
                                           **_hdr(path.targetInfo)}
    return found


def monitors():
    """每个显示器：[{"device": "\\\\.\\DISPLAY1", "rect": [左, 上, 右, 下], "primary": 是不是主显示器, "scale": 缩放（%）,
    "name", "refresh", "hdr", "bits"}]。"""
    user32 = _user32()
    shcore = ctypes.WinDLL("shcore")
    shcore.GetDpiForMonitor.argtypes = [wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT),
                                        ctypes.POINTER(wintypes.UINT)]
    found = []

    def callback(hmon, _hdc, _rect, _data):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return True
        dpi_x, dpi_y = wintypes.UINT(), wintypes.UINT()
        scale = round(dpi_x.value / 96 * 100) if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x),
                                                                        ctypes.byref(dpi_y)) == 0 else None
        r = info.rcMonitor
        rect = [r.left, r.top, r.right, r.bottom]
        mode = _DEVMODEW()
        mode.dmSize = ctypes.sizeof(mode)
        if user32.EnumDisplaySettingsW(info.szDevice, -1, ctypes.byref(mode)):
            if mode.dmPelsWidth > 0 and mode.dmPelsHeight > 0:
                left = int(mode.dmPositionX) if (mode.dmFields & 0x20) else r.left
                top = int(mode.dmPositionY) if (mode.dmFields & 0x20) else r.top
                rect = [left, top, left + int(mode.dmPelsWidth), top + int(mode.dmPelsHeight)]
        found.append({"device": info.szDevice, "rect": rect,
                      "primary": bool(info.dwFlags & 1), "scale": scale})
        return True

    set_dpi = getattr(user32, "SetThreadDpiAwarenessContext", None)
    old_dpi = None
    if set_dpi is not None:
        try:
            old_dpi = set_dpi(ctypes.c_void_p(-4))
        except (AttributeError, OSError, ctypes.ArgumentError):
            old_dpi = None
    try:
        user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(callback), 0)
    finally:
        if old_dpi and set_dpi is not None:
            set_dpi(old_dpi)
    try:
        extra = display_paths()
    except OSError:
        extra = {}
    for mon in found:
        mon.update(extra.get(mon["device"], {"name": None, "refresh": None, "hdr": "读不到", "bits": None}))
    return found


def format_monitor_line(index, mon):
    """将 monitors() 的单条结果格式化为可读的一行摘要。"""
    left, top, right, bottom = mon["rect"]
    parts = [f"{right - left}×{bottom - top}", f"位置 ({left}, {top})"]
    if mon.get("refresh"):
        parts.append(f"刷新率 {mon['refresh']:g} Hz")
    if mon.get("scale"):
        parts.append(f"缩放 {mon['scale']}%")
    parts.append(f"HDR {mon.get('hdr', '读不到')}")
    if mon.get("bits"):
        parts.append(f"每种颜色 {mon['bits']} 位")
    name = f"「{mon['name']}」" if mon.get("name") else ""
    primary = "（主显示器）" if mon["primary"] else ""
    return f"  屏幕 {index}：{mon['device']}{name}{primary}：{'，'.join(parts)}"


def refresh_rate():
    """主显示器现在的刷新率（Hz，整数）。0、1 是"硬件默认"，当作读不到。"""
    mode = _DEVMODEW()
    mode.dmSize = ctypes.sizeof(mode)
    if not ctypes.WinDLL("user32").EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):  # -1：ENUM_CURRENT_SETTINGS
        return None
    return int(mode.dmDisplayFrequency) if mode.dmDisplayFrequency > 1 else None


def is_laptop():
    """有电池 = 笔记本（台式机接了 UPS 的少数会算成笔记本）；读不到返回 None。"""
    status = _POWER_STATUS()
    if not ctypes.WinDLL("kernel32").GetSystemPowerStatus(ctypes.byref(status)):
        return None
    if status.BatteryFlag == UNKNOWN_BATTERY:
        return None
    return status.BatteryFlag != NO_BATTERY


def _safe(func):
    try:
        return func()
    except Exception:  # noqa: BLE001  读不到哪一项就空着，不影响别的
        return None


def profile():
    """电脑配置：{"gpu", "cpu", "ram_gb", "refresh", "laptop"}，读不到的项是 None。第一次读完存着（进程里只读一次）。"""
    if not _cache:
        _cache.update(gpu=_safe(main_gpu), cpu=_safe(cpu), ram_gb=_safe(ram_gb), refresh=_safe(refresh_rate),
                      laptop=_safe(is_laptop))
    return dict(_cache)


if __name__ == "__main__":
    print("全部显卡：", _safe(gpus))
    for key, value in profile().items():
        print(f"{key}: {value}")
