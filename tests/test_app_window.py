"""Evo 软件窗口的任务栏最小化与还原（app_window.py 的 _enable_taskbar_minimize / _style_window）。

- 无边框窗口（FormBorderStyle.None）补回 WS_MINIMIZEBOX 和 WS_SYSMENU，且不带系统标题栏 / 边框（ClientSize == Size）
- 反复调用幂等，经历最大化 → 还原后样式不丢
- 通过系统命令 SC_MINIMIZE 可以最小化，SW_RESTORE 可以恢复

运行：python tests/test_app_window.py
"""

from ctypes import wintypes

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_window  # noqa: E402

WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020


def winforms_checks():
    result = {}

    def run():
        from System.Windows.Forms import Form, FormBorderStyle, FormWindowState

        form = Form()
        form.FormBorderStyle = getattr(FormBorderStyle, "None")
        form.Width = 960
        form.Height = 640
        hwnd = wintypes.HWND(form.Handle.ToInt64())

        before = app_window._user32.GetWindowLongW(hwnd, app_window.GWL_STYLE)
        result["无边框默认没有 WS_MINIMIZEBOX"] = not bool(before & app_window.WS_MINIMIZEBOX)

        app_window._enable_taskbar_minimize(form)
        after = app_window._user32.GetWindowLongW(hwnd, app_window.GWL_STYLE)
        result["补回 WS_MINIMIZEBOX 和 WS_SYSMENU"] = bool(
            (after & app_window.WS_MINIMIZEBOX) and (after & app_window.WS_SYSMENU)
        )
        result["不带系统标题栏和边框（客户区尺寸不变）"] = (
            not bool(after & WS_CAPTION)
            and not bool(after & WS_THICKFRAME)
            and (form.ClientSize.Width, form.ClientSize.Height) == (form.Width, form.Height)
        )

        # 幂等性
        app_window._enable_taskbar_minimize(form)
        again = app_window._user32.GetWindowLongW(hwnd, app_window.GWL_STYLE)
        result["重复调用样式不变"] = again == after

        # 最大化 → 还原后样式保留
        form.WindowState = FormWindowState.Maximized
        form.WindowState = FormWindowState.Normal
        after_toggle = app_window._user32.GetWindowLongW(hwnd, app_window.GWL_STYLE)
        result["最大化并还原后仍保留任务栏最小化样式"] = bool(
            (after_toggle & app_window.WS_MINIMIZEBOX) and (after_toggle & app_window.WS_SYSMENU)
        )

        # 任务栏最小化会向窗口发送 WM_SYSCOMMAND / SC_MINIMIZE
        app_window._user32.SendMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
        result["收到 SC_MINIMIZE 后进入最小化状态"] = form.WindowState == FormWindowState.Minimized

        app_window._user32.ShowWindow(hwnd, app_window.SW_RESTORE)
        result["SW_RESTORE 后退出最小化状态"] = form.WindowState != FormWindowState.Minimized

        form.Dispose()

    from webview.platforms import winforms  # noqa: F401  加载 pythonnet 和 WinForms

    import System.Threading as T

    error = []

    def guarded():
        try:
            run()
        except Exception as e:  # noqa: BLE001
            error.append(repr(e))

    thread = T.Thread(T.ThreadStart(guarded))
    thread.SetApartmentState(T.ApartmentState.STA)
    thread.Start()
    thread.Join()
    if error:
        print("  WinForms 检查出错：", error[0])
        return {"任务栏最小化样式检查执行成功": False}
    return result


def main():
    print("Evo 软件窗口（任务栏最小化与还原）")
    return report(winforms_checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
