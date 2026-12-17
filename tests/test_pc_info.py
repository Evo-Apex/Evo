"""硬件与显示器探测单点收口测试（pc_info.py 与 tester_info.py 透传）。

运行：py -3.14 tests/test_pc_info.py
"""

import ast
import ctypes
import sys
from pathlib import Path
from unittest import mock

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹与 sys.path）

import pc_info
import tester_info

ROOT = Path(__file__).resolve().parent.parent
PC_INFO_PATH = ROOT / "code" / "pc_info.py"
TESTER_INFO_PATH = ROOT / "code" / "tester_info.py"


def _imported_roots(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.append(node.module.split(".")[0])
    return roots


def ast_checks():
    """静态检查：pc_info 仅导入标准库，tester_info 不再引用 dxcam._libs。"""
    pc_imports = _imported_roots(PC_INFO_PATH)
    non_stdlib = [name for name in pc_imports if name not in sys.stdlib_module_names]
    assert not non_stdlib, ("pc_info 仅允许导入标准库", non_stdlib, pc_imports)

    tester_src = TESTER_INFO_PATH.read_text(encoding="utf-8")
    assert "dxcam._libs" not in tester_src, ("tester_info 不应引用 dxcam._libs", TESTER_INFO_PATH)
    assert "dxcam.util.io" not in tester_src, ("tester_info 不应引用 dxcam.util.io", TESTER_INFO_PATH)
    return {
        "pc_info 仅导入 Python 标准库": not non_stdlib,
        "tester_info 不再引用 dxcam._libs": "dxcam._libs" not in tester_src,
    }


def format_checks():
    """格式化检查：gpu_labels 厂商映射与回退、format_monitor_line 渲染。"""
    adapters = [
        ("NVIDIA GeForce RTX 4060", 0x10DE, 8 << 30, 0),
        ("AMD Radeon Graphics", 0x1002, 512 << 20, 0),
        ("Intel UHD Graphics", 0x8086, 128 << 20, 0),
        ("Microsoft Basic Render Driver", 0x1414, 0, pc_info.DXGI_ADAPTER_FLAG_SOFTWARE),
        ("Custom GPU", 0x1234, 0, 0),
    ]
    labels = pc_info.gpu_labels(adapters)
    expected_labels = [
        "NVIDIA GeForce RTX 4060（NVIDIA）",
        "AMD Radeon Graphics（AMD）",
        "Intel UHD Graphics（Intel）",
        "Microsoft Basic Render Driver（微软，软件模拟的）",
        "Custom GPU（厂商 0x1234）",
    ]
    assert labels == expected_labels, ("gpu_labels 格式化不一致", labels, expected_labels)

    mon_primary = {
        "device": r"\\.\DISPLAY1",
        "rect": [0, 0, 2560, 1440],
        "primary": True,
        "scale": 100,
        "name": "ROG PG27AQDM",
        "refresh": 240.0,
        "hdr": "开",
        "bits": 10,
    }
    line_primary = pc_info.format_monitor_line(1, mon_primary)
    expected_primary = (
        r"  屏幕 1：\\.\DISPLAY1「ROG PG27AQDM」（主显示器）："
        "2560×1440，位置 (0, 0)，刷新率 240 Hz，缩放 100%，HDR 开，每种颜色 10 位"
    )
    assert line_primary == expected_primary, ("主显示器渲染不一致", line_primary, expected_primary)

    mon_minimal = {
        "device": r"\\.\DISPLAY2",
        "rect": [2560, 0, 4480, 1080],
        "primary": False,
        "scale": None,
        "name": None,
        "refresh": None,
        "hdr": "不支持",
        "bits": None,
    }
    line_minimal = pc_info.format_monitor_line(2, mon_minimal)
    expected_minimal = r"  屏幕 2：\\.\DISPLAY2：1920×1080，位置 (2560, 0)，HDR 不支持"
    assert line_minimal == expected_minimal, ("副显示器最小字段渲染不一致", line_minimal, expected_minimal)

    return {
        "gpu_labels 已知厂商与未知十六进制回退正确": labels == expected_labels,
        "format_monitor_line 主/副显示器渲染正确": line_primary == expected_primary and line_minimal == expected_minimal,
    }


def windows_live_checks():
    """真实 Windows 环境检查：pc_info 与 tester_info 透传一致且安全返回列表。"""
    hw_gpus = pc_info.gpus()
    all_labels = pc_info.gpu_labels()
    tester_labels = tester_info.gpus()
    assert isinstance(hw_gpus, list), ("pc_info.gpus 应返回 list", type(hw_gpus), hw_gpus)
    assert all(isinstance(item, tuple) and len(item) == 2 for item in hw_gpus), ("pc_info.gpus 元素格式", hw_gpus)
    assert isinstance(all_labels, list) and all(isinstance(x, str) for x in all_labels), ("gpu_labels 格式", all_labels)
    assert tester_labels == all_labels, ("tester_info.gpus 应与 pc_info.gpu_labels 一致", tester_labels, all_labels)

    pc_mons = pc_info.monitors()
    tester_mons = tester_info.monitors()
    assert isinstance(pc_mons, list), ("pc_info.monitors 应返回 list", type(pc_mons), pc_mons)
    assert tester_mons == pc_mons, ("tester_info.monitors 应与 pc_info.monitors 一致", tester_mons, pc_mons)
    assert tester_info.display_paths is pc_info.display_paths, ("display_paths 透传绑定", tester_info.display_paths)
    assert tester_info._monitor_line is pc_info.format_monitor_line, ("_monitor_line 透传绑定", tester_info._monitor_line)
    assert tester_info.GPU_VENDORS is pc_info.GPU_VENDORS, ("GPU_VENDORS 透传绑定", tester_info.GPU_VENDORS)

    rendered = [tester_info._monitor_line(i, m) for i, m in enumerate(tester_mons, 1)]
    expected_rendered = [pc_info.format_monitor_line(i, m) for i, m in enumerate(pc_mons, 1)]
    assert rendered == expected_rendered, ("真实显示器行渲染一致", rendered, expected_rendered)

    return {
        "真实 Windows 下 pc_info.gpus / gpu_labels 与 tester_info.gpus 一致": True,
        "真实 Windows 下 pc_info.monitors 与 tester_info.monitors / _monitor_line 一致": True,
    }


def dpi_physical_checks():
    """monitors() 必须切到 Per-Monitor V2 并在 finally 恢复，且通过 EnumDisplaySettingsW 获取物理尺寸。"""
    dpi_log = []
    old_ctx = ctypes.c_void_p(99)

    class FakeUser32:
        def SetThreadDpiAwarenessContext(self, ctx):
            dpi_log.append(ctypes.cast(ctx, ctypes.c_void_p).value)
            return old_ctx

        def EnumDisplayMonitors(self, _hdc, _clip, cb, data):
            cb(ctypes.c_void_p(1), None, None, data)
            return 1

        def GetMonitorInfoW(self, _hmon, info_ptr):
            info = ctypes.cast(info_ptr, ctypes.POINTER(pc_info._MONITORINFOEXW)).contents
            info.szDevice = r"\\.\DISPLAY1"
            info.dwFlags = 1
            info.rcMonitor.left, info.rcMonitor.top = 0, 0
            info.rcMonitor.right, info.rcMonitor.bottom = 3200, 1800  # 模拟系统 DPI 锁存导致的虚高尺寸
            return 1

        def EnumDisplaySettingsW(self, _dev, _num, mode_ptr):
            mode = ctypes.cast(mode_ptr, ctypes.POINTER(pc_info._DEVMODEW)).contents
            mode.dmFields = 0x20
            mode.dmPositionX, mode.dmPositionY = 0, 0
            mode.dmPelsWidth, mode.dmPelsHeight = 2560, 1440
            return 1

    fake_shcore = mock.Mock()
    fake_shcore.GetDpiForMonitor.return_value = 1

    with (mock.patch.object(pc_info, "_user32", return_value=FakeUser32()),
          mock.patch.object(pc_info, "display_paths", return_value={}),
          mock.patch("ctypes.WinDLL", return_value=fake_shcore)):
        mons = pc_info.monitors()

    assert len(mons) == 1, mons
    assert mons[0]["rect"] == [0, 0, 2560, 1440], ("应采用 EnumDisplaySettingsW 的物理像素尺寸", mons)
    assert dpi_log == [ctypes.c_void_p(-4).value, 99], ("应先设 Per-Monitor V2 再恢复原上下文", dpi_log)
    assert "2560×1440" in pc_info.format_monitor_line(1, mons[0])

    class NoDpiUser32(FakeUser32):
        SetThreadDpiAwarenessContext = None

        def EnumDisplayMonitors(self, _hdc, _clip, cb, data):
            raise RuntimeError("boom")

    class RestoreCheckUser32(FakeUser32):
        def EnumDisplayMonitors(self, _hdc, _clip, cb, data):
            raise RuntimeError("boom")

    dpi_log.clear()
    try:
        with (mock.patch.object(pc_info, "_user32", return_value=RestoreCheckUser32()),
              mock.patch("ctypes.WinDLL", return_value=fake_shcore)):
            pc_info.monitors()
    except RuntimeError:
        pass
    assert dpi_log == [ctypes.c_void_p(-4).value, 99], ("异常时也应恢复 DPI 上下文", dpi_log)

    with (mock.patch.object(pc_info, "_user32", return_value=NoDpiUser32()),
          mock.patch("ctypes.WinDLL", return_value=fake_shcore)):
        try:
            pc_info.monitors()
        except RuntimeError:
            pass

    return {
        "pc_info.monitors 使用 Per-Monitor V2 并按 EnumDisplaySettingsW 修正物理矩形": True,
        "pc_info.monitors 异常恢复与无 SetThreadDpiAwarenessContext 时安全回退": True,
    }


def main():
    checks = {}
    checks.update(ast_checks())
    checks.update(format_checks())
    checks.update(dpi_physical_checks())
    checks.update(windows_live_checks())
    print("pc_info 与 tester_info 单点收口测试")
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
