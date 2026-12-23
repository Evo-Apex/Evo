"""Windows 已知文件夹查询（SHGetKnownFolderPath）：零导入副作用，仅依赖 Python 标准库。

game_aspect.py 与 tester_capture.py 会被测试工具（evo_tester.py）导入，不能连带导入 paths.py
（paths.py 一导入就会在程序旁边建数据文件夹），所以把共享的 Win32 已知文件夹查询单独放在本模块。
"""

import ctypes
from ctypes import wintypes
from pathlib import Path
import uuid

FOLDERID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"
FOLDERID_SAVED_GAMES = "4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4"


def known_folder(guid, *, must_exist=False):
    """按 KNOWNFOLDERID 查询 Windows 系统文件夹实际位置，查不到或非 Windows 平台返回 None。"""
    try:
        uid = guid if isinstance(guid, uuid.UUID) else uuid.UUID(guid)
        buf = (ctypes.c_ubyte * 16).from_buffer_copy(uid.bytes_le)
        path = ctypes.c_wchar_p()
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        if shell32.SHGetKnownFolderPath(ctypes.byref(buf), 0, None, ctypes.byref(path)) != 0:
            return None
        try:
            value = path.value
            found = Path(value) if value else None
        finally:
            ole32 = ctypes.WinDLL("ole32")
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree.restype = None
            ole32.CoTaskMemFree(path)
        if found is None:
            return None
        if must_exist and not found.is_dir():
            return None
        return found
    except (OSError, AttributeError, ValueError):
        return None
