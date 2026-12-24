"""Windows 已知文件夹查询（code/win_folders.py）与三处调用方的契约测试：
- known_folder 显式声明 SHGetKnownFolderPath 与 CoTaskMemFree 的 argtypes/restype，并在异常路径仍执行 finally 释放
- 处理空指针、空字符串、must_exist 过滤以及非 Windows 平台（无 ctypes.WinDLL）均安全返回 None
- 导入 win_folders 不触发 paths 导入，也不在磁盘上创建任何文件或目录
- game_aspect._saved_games、send_logs.desktop_dir 与 tester_capture.default_out_dir 统一经 win_folders.known_folder 查询

运行：python tests/test_win_folders.py
"""

import ast
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))


def _report(checks):
    for label, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {label}")
    return all(checks.values())


def _make_fake_windll(path_value, hr=0):
    seen = []
    freed = []
    shell32 = mock.MagicMock()
    ole32 = mock.MagicMock()

    def fake_sh_get(rfid_ptr, flags, token, out_ptr):
        seen.append((bytes(rfid_ptr._obj), flags, token))
        out_ptr._obj.value = path_value
        return hr

    shell32.SHGetKnownFolderPath.side_effect = fake_sh_get
    ole32.CoTaskMemFree.side_effect = lambda ptr: freed.append(ptr.value)

    def fake_windll(name, *args, **kwargs):
        if name.lower() == "shell32":
            return shell32
        if name.lower() == "ole32":
            return ole32
        raise AssertionError(f"unexpected DLL: {name}")

    return fake_windll, shell32, ole32, seen, freed


def test_known_folder_contract():
    """契约 1：known_folder 显式声明 argtypes/restype、正常解析并在异常与边界路径安全释放。"""
    import win_folders

    desktop_bytes = uuid.UUID(win_folders.FOLDERID_DESKTOP).bytes_le
    saved_bytes = uuid.UUID(win_folders.FOLDERID_SAVED_GAMES).bytes_le

    with tempfile.TemporaryDirectory() as tmp:
        existing_dir = Path(tmp) / "桌面"
        existing_dir.mkdir()
        missing_dir = Path(tmp) / "不存在的目录"

        # 正常路径解析 + argtypes/restype 声明 + CoTaskMemFree 释放
        fake_windll, shell32, ole32, seen, freed = _make_fake_windll(str(existing_dir))
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll):
            got_exist = win_folders.known_folder(win_folders.FOLDERID_DESKTOP, must_exist=True)
        argtypes_ok = (
            shell32.SHGetKnownFolderPath.argtypes == [
                ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p),
            ]
            and shell32.SHGetKnownFolderPath.restype is ctypes.c_long
            and ole32.CoTaskMemFree.argtypes == [ctypes.c_void_p]
            and ole32.CoTaskMemFree.restype is None
        )
        normal_ok = (
            got_exist == existing_dir
            and seen == [(desktop_bytes, 0, None)]
            and freed == [str(existing_dir)]
        )

        # must_exist=True 过滤不存在目录，must_exist=False 允许返回
        fake_windll_m, _, _, _, freed_m = _make_fake_windll(str(missing_dir))
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll_m):
            got_missing_strict = win_folders.known_folder(win_folders.FOLDERID_SAVED_GAMES, must_exist=True)
            got_missing_loose = win_folders.known_folder(win_folders.FOLDERID_SAVED_GAMES, must_exist=False)
        must_exist_ok = (
            got_missing_strict is None
            and got_missing_loose == missing_dir
            and freed_m == [str(missing_dir), str(missing_dir)]
        )

        # Path(...) 抛异常时 finally 仍必须调用 CoTaskMemFree 释放指针
        fake_windll_err, _, ole32_err, _, freed_err = _make_fake_windll(str(existing_dir))
        err_caught = False
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll_err), \
                mock.patch.object(win_folders, "Path", side_effect=RuntimeError("boom")):
            try:
                win_folders.known_folder(win_folders.FOLDERID_DESKTOP)
            except RuntimeError:
                err_caught = True
        finally_free_ok = (
            err_caught
            and ole32_err.CoTaskMemFree.argtypes == [ctypes.c_void_p]
            and freed_err == [str(existing_dir)]
        )

        # 空指针与空字符串不触发 TypeError 且安全返回 None
        fake_windll_null, _, _, _, freed_null = _make_fake_windll(None)
        fake_windll_empty, _, _, _, freed_empty = _make_fake_windll("")
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll_null):
            got_null = win_folders.known_folder(win_folders.FOLDERID_SAVED_GAMES)
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll_empty):
            got_empty = win_folders.known_folder(win_folders.FOLDERID_SAVED_GAMES)
        empty_ok = (
            got_null is None
            and got_empty is None
            and freed_null == [None]
            and freed_empty == [""]
        )

        # 非 Windows 平台（WinDLL 抛 AttributeError）返回 None
        with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=AttributeError("no WinDLL")):
            got_non_win = win_folders.known_folder(win_folders.FOLDERID_DESKTOP)
        non_win_ok = got_non_win is None and saved_bytes == uuid.UUID("4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4").bytes_le

    return _report({
        "known_folder 显式声明 SHGetKnownFolderPath 与 CoTaskMemFree 的 argtypes 和 restype": argtypes_ok,
        "known_folder 正确解析 Unicode 路径并调用 CoTaskMemFree 释放": normal_ok,
        "known_folder 支持 must_exist 开关并在两种分支都释放指针": must_exist_ok,
        "known_folder 在 Path 构造抛异常时仍通过 finally 释放 CoTaskMemFree": finally_free_ok,
        "known_folder 对空指针与空字符串安全返回 None 不抛 TypeError": empty_ok,
        "known_folder 在非 Windows 平台安全捕获异常并返回 None": non_win_ok,
    })


def test_zero_import_side_effects():
    """契约 2：导入 win_folders 不连带导入 paths，也不在工作目录创建任何文件或目录。"""
    with tempfile.TemporaryDirectory() as tmp:
        probe = (
            f"import sys; sys.path.insert(0, {str(CODE)!r}); "
            "import win_folders; "
            "print('paths_loaded=' + str('paths' in sys.modules))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        created = list(Path(tmp).iterdir())
    return _report({
        "导入 win_folders 零副作用（未加载 paths 且未创建任何磁盘目录）": (
            proc.returncode == 0
            and "paths_loaded=False" in proc.stdout
            and not created
        ),
    })


def test_callers_converged():
    """契约 3：三处调用方均复用 win_folders.known_folder，不再保留重复的 SHGetKnownFolderPath 样板。"""
    import game_aspect
    import win_folders

    targets = (
        CODE / "game_aspect.py",
        CODE / "send_logs.py",
        CODE / "tester_capture.py",
    )
    no_dup_boilerplate = True
    for path in targets:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
        imports_win_folders = any(
            (isinstance(n, ast.Import) and any(a.name == "win_folders" for a in n.names))
            or (isinstance(n, ast.ImportFrom) and n.module == "win_folders")
            for n in ast.walk(tree)
        )
        if not imports_win_folders or "SHGetKnownFolderPath" in text or "CoTaskMemFree" in text:
            no_dup_boilerplate = False

    with tempfile.TemporaryDirectory() as tmp:
        fake_saved = Path(tmp) / "SavedGames"
        with mock.patch.object(win_folders, "known_folder", return_value=fake_saved) as mocked:
            got_saved = game_aspect._saved_games()
        saved_routed = (
            got_saved == fake_saved
            and mocked.call_args == mock.call(win_folders.FOLDERID_SAVED_GAMES)
        )
        with mock.patch.object(win_folders, "known_folder", return_value=None):
            fallback_saved = game_aspect._saved_games()
        saved_fallback = fallback_saved == Path.home() / "Saved Games"

        # 在隔离数据目录下验证 send_logs.desktop_dir 复用 win_folders.known_folder
        fake_desktop = Path(tmp) / "Desktop"
        fake_desktop.mkdir()
        env = dict(os.environ, EVO_DATA_DIR=str(Path(tmp) / "evo_data"))
        send_logs_probe = "\n".join([
            f"import ctypes, sys; sys.path.insert(0, {str(CODE)!r})",
            "from pathlib import Path",
            "from unittest import mock",
            "if sys.platform != 'win32':",
            "    ctypes.WinDLL = getattr(ctypes, 'WinDLL', mock.MagicMock(return_value=mock.MagicMock()))",
            "    ctypes.windll = getattr(ctypes, 'windll', mock.MagicMock())",
            "    ctypes.WINFUNCTYPE = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)",
            "    sys.modules.setdefault('winreg', mock.MagicMock())",
            "import send_logs, win_folders",
            f"target = Path({str(fake_desktop)!r})",
            "with mock.patch.object(win_folders, 'known_folder', return_value=target) as m:",
            "    got = send_logs.desktop_dir()",
            "    assert got == target and m.call_args == mock.call(win_folders.FOLDERID_DESKTOP, must_exist=True)",
            "with mock.patch.object(win_folders, 'known_folder', return_value=None):",
            "    fb = send_logs.desktop_dir()",
            "    expected_fb = Path.home() / 'Desktop'",
            "    assert fb == (expected_fb if expected_fb.is_dir() else Path.home())",
            "print('send_logs_ok')",
        ])
        proc = subprocess.run(
            [sys.executable, "-c", send_logs_probe],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        send_logs_routed = proc.returncode == 0 and "send_logs_ok" in proc.stdout

    return _report({
        "game_aspect / send_logs / tester_capture 均导入 win_folders 且无重复 Win32 ctypes 样板": no_dup_boilerplate,
        "game_aspect._saved_games 经 win_folders.known_folder 查询并保留回退": saved_routed and saved_fallback,
        "send_logs.desktop_dir 保留公开函数并经 win_folders.known_folder(must_exist=True) 查询": send_logs_routed,
    })


def main():
    print("Windows 已知文件夹查询模块（code/win_folders.py）")
    ok1 = test_known_folder_contract()
    ok2 = test_zero_import_side_effects()
    ok3 = test_callers_converged()
    return ok1 and ok2 and ok3


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
