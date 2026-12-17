"""工具脚本编码与系统文件夹查询（tools/install.py、tools/build.py、tools/build_ffmpeg.py）：
- install.special_folder 用 SHGetKnownFolderPath 查 Desktop / Programs，不走 PowerShell，保留中文路径，成功后释放指针，不支持的名字抛 ValueError
- install.make_shortcut、build.get_webview2_setup 的 PowerShell 命令统一设无 BOM UTF-8 输出，子进程显式传 encoding="utf-8" 与 errors="replace"
- build_ffmpeg.self_check 显式传 encoding="utf-8" 与 errors="replace"

运行：python tests/test_tools_encoding.py
"""

import ctypes
import subprocess
import sys
import tempfile
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

DESKTOP_GUID = uuid.UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641").bytes_le
PROGRAMS_GUID = uuid.UUID("A77F5D77-2E2B-44C3-A6A2-ABA601054A51").bytes_le


def _import_tools():
    with ExitStack() as stack:
        if sys.platform != "win32":
            # 非 Windows 环境仅在导入时补齐系统依赖桩 避免测试无法脱离 Windows 复核
            stack.enter_context(mock.patch.object(ctypes, "WinDLL", create=True, return_value=mock.MagicMock()))
            stack.enter_context(mock.patch.dict(sys.modules, {"winreg": mock.MagicMock()}))
        import build
        import build_ffmpeg
        import install
    return install, build, build_ffmpeg


def _report(checks):
    ok = True
    for name, passed in checks.items():
        print(f"  {'✅' if passed else '❌'} {name}")
        ok = ok and bool(passed)
    return ok


def test_install_known_folders_and_shortcut(install):
    """契约 1：install.special_folder 走 SHGetKnownFolderPath 且 install.make_shortcut 强制无 BOM UTF-8。"""
    expected_paths = {
        DESKTOP_GUID: r"C:\Users\测试用户\OneDrive\桌面",
        PROGRAMS_GUID: r"C:\Users\测试用户\AppData\Roaming\Microsoft\Windows\Start Menu\Programs",
    }
    seen_guids = []
    freed = []

    shell32 = mock.MagicMock()

    def fake_sh_get_known_folder_path(rfid_ptr, flags, token, out_ptr):
        raw = bytes(rfid_ptr._obj)
        seen_guids.append((raw, flags, token))
        out_ptr._obj.value = expected_paths[raw]
        return 0

    shell32.SHGetKnownFolderPath.side_effect = fake_sh_get_known_folder_path

    ole32 = mock.MagicMock()
    ole32.CoTaskMemFree.side_effect = lambda ptr: freed.append(ptr.value)

    def fake_windll(name, *args, **kwargs):
        if name.lower() == "shell32":
            return shell32
        if name.lower() == "ole32":
            return ole32
        raise AssertionError(f"unexpected DLL: {name}")

    with mock.patch.object(ctypes, "WinDLL", create=True, side_effect=fake_windll), \
            mock.patch.object(install.subprocess, "run") as mock_run:
        try:
            desktop = install.special_folder("Desktop")
            programs = install.special_folder("Programs")
            folder_err = None
        except Exception as exc:
            desktop = programs = None
            folder_err = exc
        no_powershell_for_folders = mock_run.call_count == 0

        try:
            install.special_folder("Downloads")
            unsupported_raises = False
        except ValueError:
            unsupported_raises = True
        except Exception:
            unsupported_raises = False

    with mock.patch.object(install.subprocess, "run") as mock_shortcut_run:
        link = Path(r"C:\Users\测试用户\OneDrive\桌面\Evo.lnk")
        target = Path(r"D:\工具'目录\Evo\Evo.exe")
        folder = Path(r"D:\工具'目录\Evo")
        install.make_shortcut(link, target, folder)
        shortcut_cmd = mock_shortcut_run.call_args.args[0]
        shortcut_kwargs = mock_shortcut_run.call_args.kwargs

    ps_script = shortcut_cmd[-1]
    return _report({
        "special_folder(Desktop/Programs) 不调用 PowerShell 并返回完整中文路径":
            folder_err is None
            and no_powershell_for_folders
            and desktop == Path(expected_paths[DESKTOP_GUID])
            and programs == Path(expected_paths[PROGRAMS_GUID]),
        "special_folder 传入正确的 FOLDERID_Desktop / FOLDERID_Programs GUID 且调用 CoTaskMemFree":
            seen_guids == [(DESKTOP_GUID, 0, None), (PROGRAMS_GUID, 0, None)]
            and freed == [expected_paths[DESKTOP_GUID], expected_paths[PROGRAMS_GUID]],
        "special_folder 对不支持的目录名抛出 ValueError": unsupported_raises,
        "make_shortcut 设无 BOM UTF-8 且显式传 encoding='utf-8' 与 errors='replace'":
            "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false);" in ps_script
            and "$OutputEncoding = [Console]::OutputEncoding;" in ps_script
            and shortcut_kwargs.get("encoding") == "utf-8"
            and shortcut_kwargs.get("errors") == "replace"
            and shortcut_kwargs.get("check") is True,
    })


def test_build_and_ffmpeg_utf8(build, build_ffmpeg):
    """契约 2：build.get_webview2_setup 与 build_ffmpeg.self_check 显式使用 UTF-8 解码子进程输出。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_setup = tmp / "测试目录" / "MicrosoftEdgeWebview2Setup.exe"
        fake_setup.parent.mkdir(parents=True)
        fake_setup.write_bytes(b"setup")

        fake_result = subprocess.CompletedProcess(
            args=["powershell"],
            returncode=0,
            stdout="Valid\nCN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond\n",
            stderr="",
        )
        with mock.patch.object(build, "WEBVIEW2_SETUP", fake_setup), \
                mock.patch.object(build.subprocess, "run", return_value=fake_result) as mock_build_run:
            build.get_webview2_setup()
            build_cmd = mock_build_run.call_args.args[0]
            build_kwargs = mock_build_run.call_args.kwargs

        fake_ffmpeg = tmp / "ffmpeg.exe"
        fake_ffmpeg.write_bytes(b"bin-" + build_ffmpeg.NV_MIN_DRIVER.encode() + b"-end")
        all_tokens = []
        for kind, names in build_ffmpeg.ENABLE.items():
            for name in names:
                all_tokens.append(build_ffmpeg.LISTED_AS.get((kind, name), name))
        fake_ffmpeg_out = subprocess.CompletedProcess(
            args=[str(fake_ffmpeg)],
            returncode=0,
            stdout="\n".join(all_tokens) + "\n",
            stderr="",
        )
        with mock.patch.object(build_ffmpeg.subprocess, "run", return_value=fake_ffmpeg_out) as mock_ff_run:
            build_ffmpeg.self_check(fake_ffmpeg)
            ff_calls = list(mock_ff_run.call_args_list)

    build_ps = build_cmd[-1]
    return _report({
        "build.get_webview2_setup 在 PowerShell 设无 BOM UTF-8 且 subprocess.run 显式 UTF-8":
            "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false);" in build_ps
            and build_kwargs.get("capture_output") is True
            and build_kwargs.get("text") is True
            and build_kwargs.get("encoding") == "utf-8"
            and build_kwargs.get("errors") == "replace"
            and build_kwargs.get("check") is True,
        "build_ffmpeg.self_check 每次 subprocess.run 均显式传 encoding='utf-8' 与 errors='replace'":
            len(ff_calls) == 8
            and all(
                c.kwargs.get("capture_output") is True
                and c.kwargs.get("text") is True
                and c.kwargs.get("encoding") == "utf-8"
                and c.kwargs.get("errors") == "replace"
                for c in ff_calls
            ),
    })


def main():
    print("工具脚本编码与系统文件夹查询")
    install, build, build_ffmpeg = _import_tools()
    ok1 = test_install_known_folders_and_shortcut(install)
    ok2 = test_build_and_ffmpeg_utf8(build, build_ffmpeg)
    return ok1 and ok2


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
