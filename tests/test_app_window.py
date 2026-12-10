"""Evo 窗口的无边框样式（app_window.py 的 native_style / style_missing / reframe_when / _native_frame / _frame_proc）。

为什么单独一组（2026-12-09）：点任务栏图标缩不下去（反馈版 #61）。维护者在 0.8.5 上用真鼠标实测：普通窗口、
最大化窗口都能缩能放，显示、最大化、还原、全屏进出、改大小、换缩放都不会把这三个位冲掉；只有手动调
UpdateStyles()（WinForms 把 CreateParams.Style 整体写回去）或句柄重建这类情况才会掉。这个 PR 是给这种情况
加保险，不是「上次没修好」。所以除了查位对不对，还要查「被刷回去以后补得回来」。

- native_style：只加这三个位，别的不动，补两遍和补一遍一样
- NATIVE_STYLE 的位互不重叠，也不和最大化 / 可调大小 / 可见 / 最小化中的位撞
- style_missing：WinForms 自己算出来的样式（FormBorderStyle=None，实测 0x02010000 / 0x16010000）算缺
- reframe_when：样式被刷回（WM_STYLECHANGED + GWL_STYLE）等对方写完再补；WM_SIZE 的普通 / 最大化马上补；
  其余消息（含 WM_NCCALCSIZE、WM_SIZE 的最小化中）不管
- _frame_proc：WM_NCCALCSIZE（wParam 非 0）仍然返回 0（标题栏和边框不占地方），别的消息交给 DefSubclassProc
- 真的建一个 WinForms 窗体（不显示）：FormBorderStyle=None 时 CreateParams.Style 里一个位都没有；_native_frame
  之后位齐了；form.UpdateStyles() 一刷就掉（唯一实测掉位的路径）；再 _native_frame 一次又齐（保险）
- 源码里该有的几处还在：显示前补一次、显示后再补一次、样式被刷回时补；不再设 MinimizeBox / MaximizeBox /
  ControlBox / ShowInTaskbar（换不来位，还每次触发 UpdateStyles，ShowInTaskbar 值一变还重建句柄）

运行：python tests/test_app_window.py
"""

import ctypes
from ctypes import wintypes
from pathlib import Path
from unittest import mock

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_window  # noqa: E402

WANT = 0x00CA0000  # WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX
WS_MAXIMIZEBOX = 0x00010000
WS_THICKFRAME = 0x00040000
WS_VISIBLE = 0x10000000
WS_MINIMIZE = 0x20000000
GWLP_GWL_STYLE = -16
SOURCE = Path(app_window.__file__).read_text(encoding="utf-8")


def style_checks():
    winforms_frameless = 0x16010000  # WinForms 给 FormBorderStyle=None 的窗口的样式（带 WS_VISIBLE 时）
    return {
        "补样式只加这三个位、别的不动": app_window.native_style(winforms_frameless) == 0x16CB0000
        and app_window.native_style(0x06010000) == 0x06CB0000,
        "补样式是幂等的（补两遍和补一遍一样）":
            app_window.native_style(app_window.native_style(0x16010000)) == app_window.native_style(0x16010000),
        "位互不重叠": (app_window.WS_CAPTION & app_window.WS_SYSMENU) == 0
        and (app_window.WS_CAPTION & app_window.WS_MINIMIZEBOX) == 0
        and (app_window.WS_SYSMENU & app_window.WS_MINIMIZEBOX) == 0
        and app_window.NATIVE_STYLE == WANT,
        "不和最大化 / 可调大小 / 可见 / 最小化中的位撞":
            (app_window.NATIVE_STYLE & (WS_MAXIMIZEBOX | WS_THICKFRAME | WS_VISIBLE | WS_MINIMIZE)) == 0,
        "WinForms 自己算出来的样式算缺位":
            app_window.style_missing(0x02010000) and app_window.style_missing(winforms_frameless),
        "补好了就不算缺": not app_window.style_missing(app_window.native_style(winforms_frameless)),
        "读不到样式（句柄还没建好）时不动它": not app_window.style_missing(0),
    }


def reframe_checks():
    return {
        "样式被刷回（WM_STYLECHANGED + GWL_STYLE）：等对方写完再补":
            app_window.reframe_when(app_window.WM_STYLECHANGED, app_window.GWL_STYLE) == "later",
        "窗口消息里 GWL_STYLE 是按无符号传过来的（-16 到手是 0xFFFFFFF0）也认":
            app_window.reframe_when(app_window.WM_STYLECHANGED, 0xFFFFFFFFFFFFFFF0) == "later"
            and app_window.reframe_when(app_window.WM_STYLECHANGED, 0xFFFFFFF0) == "later",
        "扩展样式变了不管":
            app_window.reframe_when(app_window.WM_STYLECHANGED, -20) is None,
        "WM_SIZE 普通 / 最大化：马上补":
            app_window.reframe_when(app_window.WM_SIZE, app_window.SIZE_RESTORED) == "now"
            and app_window.reframe_when(app_window.WM_SIZE, app_window.SIZE_MAXIMIZED) == "now",
        "WM_SIZE 最小化中：不管":
            app_window.reframe_when(app_window.WM_SIZE, 1) is None,
        "自己发的那条消息：马上补": app_window.reframe_when(app_window.WM_APP_REFRAME, 0) == "now",
        "别的消息（含 WM_NCCALCSIZE）不管":
            app_window.reframe_when(app_window.WM_NCCALCSIZE, 1) is None
            and app_window.reframe_when(0x0001, 0) is None,
    }


def proc_checks():
    """_frame_proc 对 WM_NCCALCSIZE 的返回，以及别的消息交给 DefSubclassProc（不真的碰窗口：hwnd 用 0）。"""
    checks = {"WM_NCCALCSIZE（wParam 非 0）返回 0：标题栏和边框不占地方":
              app_window._frame_proc(0, app_window.WM_NCCALCSIZE, 1, 0, 0, 0) == 0}
    with mock.patch.object(app_window._comctl32, "DefSubclassProc", lambda *a: 4242):
        checks["别的消息交给 DefSubclassProc"] = app_window._frame_proc(0, 0x0001, 0, 0, 0, 0) == 4242
        checks["WM_NCCALCSIZE（wParam 为 0）也交给 DefSubclassProc"] = \
            app_window._frame_proc(0, app_window.WM_NCCALCSIZE, 0, 0, 0, 0) == 4242
    with mock.patch.object(app_window._user32, "PostMessageW") as post, \
            mock.patch.object(app_window._comctl32, "DefSubclassProc", lambda *a: 0):
        app_window._frame_proc(0, app_window.WM_STYLECHANGED, 0xFFFFFFFFFFFFFFF0, 0, 0, 0)  # 窗口消息里按无符号
        checks["样式被刷回时给自己发一条补样式的消息（不在它的 SetWindowLong 里重入）"] = \
            post.call_count == 1 and post.call_args[0][1] == app_window.WM_APP_REFRAME
    return checks


def winforms_checks():
    """真的建一个 WinForms 窗体（不显示）：查 CreateParams.Style、查补样式、查被 UpdateStyles 冲掉、查补得回来。
    WinForms 要在 STA 线程里。"""
    result = {}

    def run():
        user32 = ctypes.WinDLL("user32")
        user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t

        from System.Windows.Forms import Form, FormBorderStyle

        def style_of(form):
            return user32.GetWindowLongPtrW(form.Handle.ToInt64(), GWLP_GWL_STYLE) & 0xFFFFFFFF

        form = Form()
        form.FormBorderStyle = getattr(FormBorderStyle, "None")
        form.CreateControl()
        result["WinForms 自己算的样式里一个位都没有"] = \
            (form.CreateParams.Style & WANT) == 0 and (style_of(form) & WANT) == 0

        app_window._native_frame(form)
        result["补上以后位齐了"] = (style_of(form) & WANT) == WANT
        result["再补一次不多事（幂等）"] = (app_window._native_frame(form), style_of(form) & WANT) == (None, WANT)

        form.UpdateStyles()  # WinForms 把 CreateParams.Style 整体写回去（唯一实测掉位的路径）
        result["手动 UpdateStyles() 一刷位就掉——样式被刷回时要能补"] = (style_of(form) & WANT) == 0

        app_window._native_frame(form)
        result["刷掉以后再补得回来"] = (style_of(form) & WANT) == WANT
        form.Dispose()

    from webview.platforms import winforms  # noqa: F401  加载 pythonnet 和 WinForms（和窗口进程里一样）

    import System.Threading as T

    error = []

    def guarded():
        try:
            run()
        except Exception as exc:  # noqa: BLE001
            error.append(repr(exc))

    thread = T.Thread(T.ThreadStart(guarded))
    thread.SetApartmentState(T.ApartmentState.STA)
    thread.Start()
    thread.Join()
    if error:
        print("  建窗体的时候出错：", error[0])
        return {"真的建一个 WinForms 窗体试一遍": False}
    return result


def source_checks():
    return {
        "窗口显示之前补一次（任务栏第一次看到窗口时就能最小化）":
            "_native_frame(form)  # 让任务栏第一次看到窗口时就能识别它可以最小化" in SOURCE,
        "窗口显示之后再补一次": "api._on_ui(lambda: _native_frame(window.native))" in SOURCE,
        "不设 WinForms 的 MinimizeBox / MaximizeBox / ControlBox / ShowInTaskbar"
        "（换不来位，还每次触发 UpdateStyles、ShowInTaskbar 值一变就重建句柄）":
            not any(f"form.{name} =" in SOURCE
                    for name in ("MinimizeBox", "MaximizeBox", "ControlBox", "ShowInTaskbar")),
        "样式被刷回、最大化 / 还原时会再补": "WM_STYLECHANGED" in SOURCE and "reframe_when" in SOURCE
            and "_apply_style(hwnd)" in SOURCE,
        "补样式还是 ctypes 直接调，没加新依赖": "SetWindowSubclass" in SOURCE and "win32" not in SOURCE.lower(),
    }


def main():
    print("Evo 窗口的无边框样式：点任务栏图标能最小化（样式被刷回也补得回来，加个保险）")
    checks = {}
    for part in (style_checks, reframe_checks, proc_checks, winforms_checks, source_checks):
        checks.update(part())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
