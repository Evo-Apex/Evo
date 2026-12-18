"""WebView2 检查（webview2.py）：电脑上没有 WebView2 时问用户要不要装，不装、没装上就用浏览器，不再悄悄用 IE 内核。

- 判断有没有：注册表里的版本号和 .NET Framework（用假的注册表），和 pywebview 在这台电脑上的判断一致
- 安装：找不到安装程序、装好了、装完还是没有、超时（假的安装程序，不真的装）
- 窗口子进程（evo_app.window_process）：有就开窗口；没有就问，不装 / 没装上告诉托盘程序，装好了再开窗口
- 托盘程序（evo_app.PanelServer）：没装上改用浏览器，这次运行里不再问；装好了记进日志；打不开窗口也用浏览器
- app_window.run：pywebview 要用的不是 WebView2 就报错（托盘程序改用浏览器），不打开 IE 内核的窗口
- 面板的 .css 一定是 text/css：哪怕注册表被别的软件改成了 text/plain
- 下载标记（webview2.unblock）：去掉窗口要用的 DLL 上"从网上下载的"标记；真的 Python.Runtime.dll 带着标记加载不了、去掉后能加载
全部用假的对话框、安装程序、浏览器，不弹窗、不装东西、不打开浏览器。

运行：python tests/test_webview2.py
"""

import os
import queue
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.request import ProxyHandler, build_opener

import pythonnet

from fake_game import CODE, report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_window  # noqa: E402
import evo_app  # noqa: E402
import webview2  # noqa: E402

NET_KEY = r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
RUNTIME = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
MACHINE = rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{RUNTIME}"
USER = rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{RUNTIME}"


def fake_registry(values):
    """values：{注册表路径: 值 或 {值名: 值}}（不分 HKLM / HKCU，路径本身已经不一样）。"""
    def read(_root, path, name):
        entry = values.get(path)
        if isinstance(entry, dict):
            return entry.get(name)
        return entry if name in ("Release", "pv") else None

    return mock.patch.object(webview2, "_registry_value", read)


def detect_checks():
    net = {NET_KEY: 528372}  # .NET Framework 4.8

    root = Path(tempfile.mkdtemp(prefix="evo-wv2-detect-"))
    try:
        machine_dir = root / "machine"
        user_dir = root / "user"
        empty_dir = root / "empty"
        portable_dir = root / "portable"
        nested_portable = root / "nested_portable"
        (machine_dir / "155.0.4283.62").mkdir(parents=True)
        (machine_dir / "155.0.4283.62" / "msedgewebview2.exe").write_bytes(b"mz")
        (user_dir / "130.0.2849.80").mkdir(parents=True)
        (user_dir / "130.0.2849.80" / "msedgewebview2.exe").write_bytes(b"mz")
        empty_dir.mkdir(parents=True)
        portable_dir.mkdir(parents=True)
        (portable_dir / "msedgewebview2.exe").write_bytes(b"mz")
        (nested_portable / "135.0.0.1").mkdir(parents=True)
        (nested_portable / "135.0.0.1" / "msedgewebview2.exe").write_bytes(b"mz")

        def found(values, *, env=None):
            clean_env = {"ProgramFiles(x86)": str(empty_dir), "ProgramFiles": str(empty_dir), "LOCALAPPDATA": str(empty_dir)}
            if env:
                clean_env.update(env)
            with fake_registry(values), mock.patch.dict(os.environ, clean_env, clear=False):
                return webview2.installed_version()

        def diag(values, *, env=None):
            clean_env = {"ProgramFiles(x86)": str(empty_dir), "ProgramFiles": str(empty_dir), "LOCALAPPDATA": str(empty_dir)}
            if env:
                clean_env.update(env)
            with fake_registry(values), mock.patch.dict(os.environ, clean_env, clear=False):
                return webview2.diagnose()

        stale_reg = {**net, MACHINE: {"pv": "155.0.4283.62", "location": str(empty_dir)}}
        stale_ver = found(stale_reg)
        stale_diag = diag(stale_reg)
        with fake_registry(net), mock.patch.dict(os.environ, {"EVO_WEBVIEW2_PATH": str(portable_dir)}, clear=False):
            portable_hit = webview2.portable_runtime_dir()
            portable_ok = webview2.available()
        with fake_registry(net), mock.patch.dict(os.environ, {"EVO_WEBVIEW2_PATH": str(nested_portable)}, clear=False):
            nested_hit = webview2.portable_runtime_dir()
        with fake_registry(net), mock.patch.dict(os.environ, {"EVO_WEBVIEW2_PATH": str(empty_dir)}, clear=False):
            missing_portable = webview2.portable_runtime_dir()

        from webview.platforms import winforms

        return {
            "装给本机所有用户的 WebView2：认得出版本号":
                found({**net, MACHINE: {"pv": "155.0.4283.62", "location": str(machine_dir)}}) == "155.0.4283.62",
            "只装给当前用户的：也认得出":
                found({**net, USER: {"pv": "130.0.2849.80", "location": str(user_dir)}}) == "130.0.2849.80",
            "有注册表 pv 但磁盘缺失 msedgewebview2.exe：算没有并报残留诊断":
                stale_ver is None and "155.0.4283.62" in stale_diag and "msedgewebview2.exe" in stale_diag,
            "无系统注册表但存在绿色 Fixed Version 目录：直接识别可用":
                portable_hit == portable_dir.resolve() and portable_ok and nested_hit == (nested_portable / "135.0.0.1").resolve() and missing_portable is None,
            "卸载后留下的 0.0.0.0：算没有": found({**net, MACHINE: {"pv": "0.0.0.0", "location": str(machine_dir)}}) is None,
            "版本太旧（低于 86.0.622.0）：算没有": found({**net, MACHINE: {"pv": "85.0.564.40", "location": str(machine_dir)}}) is None,
            "注册表里什么都没有：算没有": found(net) is None,
            ".NET Framework 低于 4.6.2：算没有（pywebview 这时也用不了 WebView2）":
                found({NET_KEY: 394000, MACHINE: {"pv": "155.0.4283.62", "location": str(machine_dir)}}) is None,
            "这台电脑上的真实判断和 pywebview 一致": webview2.available() == winforms._is_chromium(),
        }
    finally:
        shutil.rmtree(root, ignore_errors=True)


class FakeSetup:
    def __init__(self, exists=True):
        self._exists = exists

    def exists(self):
        return self._exists

    def __str__(self):
        return "setup.exe"


def install_checks():
    fake_setup = FakeSetup()

    def install(run=None, after=None, setup=fake_setup):
        with mock.patch.object(webview2, "SETUP", setup), \
             mock.patch.object(webview2.subprocess, "run", run or (lambda *a, **k: SimpleNamespace(returncode=0))), \
             mock.patch.object(webview2, "installed_version", lambda: after):
            return webview2.install()

    def timeout(*_a, **_k):
        raise subprocess.TimeoutExpired("setup.exe", 1)

    missing = FakeSetup(exists=False)
    calls = []
    install(run=lambda args, **k: calls.append(args) or SimpleNamespace(returncode=0), after="155.0")
    return {
        "找不到安装程序：没装上，说明里写着找不到": install(setup=missing)[0] is False and "找不到" in install(setup=missing)[1],
        "运行微软的安装程序时只带 /install（显示它自己的进度窗口，不是悄悄装）": calls == [["setup.exe", "/install"]],
        "装完能找到 WebView2：装好了": install(after="155.0")[0] is True,
        "安装程序结束了但还是找不到（比如用户点了取消）：没装上": install(after=None)[0] is False,
        "超时：没装上": install(run=timeout)[0] is False,
    }


def window_process_checks():
    def run(has, answer=False, installed=(True, "装好了")):
        q, events = queue.Queue(), []
        with mock.patch.object(webview2, "available", lambda: has), \
             mock.patch.object(webview2, "ask", lambda: events.append("问") or answer), \
             mock.patch.object(webview2, "install", lambda: events.append("装") or installed), \
             mock.patch.object(webview2, "tell_failed", lambda: events.append("说没装上")), \
             mock.patch.object(app_window, "run", lambda url, focus: events.append("开窗口")):
            evo_app.window_process("http://127.0.0.1:5000/", None, q)
        messages = []
        while not q.empty():
            kind = q.get()[0]
            if kind != "log":
                messages.append(kind)
        return events, messages

    stale_q, stale_events = queue.Queue(), []
    stale_root = Path(tempfile.mkdtemp(prefix="evo-wv2-stale-"))
    try:
        clean_env = {"ProgramFiles(x86)": str(stale_root), "ProgramFiles": str(stale_root), "LOCALAPPDATA": str(stale_root)}
        stale_values = {NET_KEY: 528372, MACHINE: {"pv": "155.0.4283.62", "location": str(stale_root)}}
        with fake_registry(stale_values), \
             mock.patch.dict(os.environ, clean_env, clear=False), \
             mock.patch.object(webview2, "portable_runtime_dir", lambda: None), \
             mock.patch.object(webview2, "ask", lambda: stale_events.append("问") or True), \
             mock.patch.object(webview2, "install", lambda: stale_events.append("装") or (True, "ok")), \
             mock.patch.object(app_window, "run", lambda url, focus: stale_events.append("开窗口")):
            evo_app.window_process("http://127.0.0.1:5000/", None, stale_q)
    finally:
        shutil.rmtree(stale_root, ignore_errors=True)
    stale_msgs = []
    while not stale_q.empty():
        item = stale_q.get()
        if item[0] != "log":
            stale_msgs.append(item)
    stale_skipped_ok = (
        stale_events == []
        and len(stale_msgs) == 1
        and stale_msgs[0][0] == "no-webview2"
        and "155.0.4283.62" in stale_msgs[0][1]
        and "跳过安装" in stale_msgs[0][1]
    )
    copy_clean_ok = not any(ch in (webview2.ASK_TEXT + webview2.FAILED_TEXT) for ch in "()（）")

    return {
        "有 WebView2：不问，直接开窗口": run(True) == (["开窗口"], []),
        "没有，用户点“否”：不装、不开窗口，告诉托盘程序": run(False, answer=False) == (["问"], ["no-webview2"]),
        "没有，用户点“是”、装好了：开窗口，告诉托盘程序装好了":
        run(False, answer=True) == (["问", "装", "开窗口"], ["installed"]),
        "没有，用户点“是”、没装上：告诉用户，不开窗口":
        run(False, answer=True, installed=(False, "x")) == (["问", "装", "说没装上"], ["no-webview2"]),
        f"注册表残留无文件时跳过必败安装询问直接切独立窗口（events={stale_events}, msgs={stale_msgs}）": stale_skipped_ok,
        "WebView2 提示弹窗文案不含括号": copy_clean_ok,
    }


class FakeProcess:
    def is_alive(self):
        return False


def tray_checks():
    import app_shell

    def watch(messages, has_later=False):
        logs, browser, closed = [], [], []
        panel = evo_app.PanelServer(logs.append, on_window_closed=lambda: closed.append(True))
        q = queue.Queue()
        for m in messages:
            q.put(m)
        with mock.patch.object(app_shell, "launch_app_window", lambda *a, **k: None), \
             mock.patch.object(evo_app.webbrowser, "open", browser.append):
            panel._watch_window(FakeProcess(), q, "URL")
            # 再点一次打开 Evo 没装上的话这次运行里不再问直接走兜底
            with mock.patch.object(panel, "_start_server", lambda: "URL"), \
                 mock.patch.object(webview2, "available", lambda: has_later), \
                 mock.patch.object(evo_app.multiprocessing, "get_context", side_effect=RuntimeError("开窗口")):
                try:
                    panel.open()
                    again = "浏览器"
                except RuntimeError:
                    again = "窗口"
        return logs, browser, closed, again

    no_logs, no_browser, no_closed, no_again = watch([("no-webview2", "用户选了先不装")])
    later = watch([("no-webview2", "用户选了先不装")], has_later=True)[3]
    ok_logs, ok_browser, ok_closed, ok_again = watch([("installed", "WebView2 装好了（版本 155）")])
    err_logs, err_browser, _, _ = watch([("error", "Traceback ...")])
    panel = evo_app.PanelServer(lambda _msg: None)
    panel._window = mock.Mock(pid=123)
    panel._window.is_alive.return_value = True
    panel._focus = mock.Mock()
    calls = mock.Mock()
    calls.attach_mock(panel._focus, "focus")
    with mock.patch.object(panel, "_start_server", return_value="URL"), \
         mock.patch.object(evo_app, "_user32", calls):
        restored = panel.open()
    changes = []
    rec = evo_app.Recorder(lambda _msg: None, on_change=lambda: changes.append(rec.state))
    rec._set_state("waiting")
    rec._set_state("recording")
    rec._set_state("recording")
    rec._set_state("paused")
    rec._set_state("paused")
    return {
        "没装上：用浏览器打开面板，日志写着没有 WebView2": no_browser[:1] == ["URL"] and "没有 WebView2" in no_logs[0],
        "没装上：不算用户关了窗口（不弹“Evo 还在托盘里”的通知）": no_closed == [],
        "没装上以后再打开：直接用浏览器，不再开窗口子进程（不再问）": no_again == "浏览器" and no_browser == ["URL", "URL"],
        "用户后来自己装好了 WebView2：再打开就照常开窗口": later == "窗口",
        "装好了：记进日志；窗口关掉时照常算用户关了窗口，不打开浏览器":
        ok_logs == ["WebView2 装好了（版本 155）"] and ok_browser == [] and ok_closed == [True] and ok_again == "窗口",
        "窗口打不开（别的错误）：还是用浏览器": err_browser == ["URL"] and "打不开" in err_logs[0],
        "用户再次打开 Evo：先授权给现有面板进程，再发送还原信号":
        restored == "URL" and calls.mock_calls == [mock.call.AllowSetForegroundWindow(123), mock.call.focus.set()],
        f"托盘状态未变化时不重复重绘图标与菜单（changes={changes}）": changes == ["recording", "paused"],
    }


def panel_port_checks():
    from werkzeug.serving import BaseWSGIServer

    original_bind = BaseWSGIServer.server_bind

    def bind(server):
        if server.server_address[1] == 5000:
            raise PermissionError(13, "测试：端口被 Windows 保留", None, 10013)
        original_bind(server)

    logs = []
    panel = evo_app.PanelServer(logs.append)
    try:
        with mock.patch.object(evo_app, "port_free", return_value=True), \
             mock.patch.object(BaseWSGIServer, "server_bind", bind):
            with mock.patch.object(evo_app, "PANEL_PORTS", (5000,)):
                unavailable = panel.open(window=False)
            # 端口 0 由系统挑空闲端口，避免测试依赖本机的端口分配。
            with mock.patch.object(evo_app, "PANEL_PORTS", (5000, 0)):
                url = panel.open(window=False)
                reopened = panel.open(window=False)
        opener = build_opener(ProxyHandler({}))
        with opener.open(url + "static/style.css", timeout=5) as response:
            status = response.status
    finally:
        panel.close()

    return {
        "端口都无法绑定时返回失败，并在日志里写出 WinError 10013":
        unavailable is None and any("10013" in line for line in logs),
        "跳过被 Windows 保留的端口，同次运行可以重开并访问面板": status == 200 and url == reopened,
    }


def renderer_checks():
    from webview.platforms import winforms

    created = []
    with mock.patch.object(winforms, "renderer", "mshtml"), \
         mock.patch.object(app_window.webview, "create_window", lambda *a, **k: created.append(True)):
        try:
            app_window.run("http://127.0.0.1:5000/")
            refused = False
        except RuntimeError:
            refused = True
    return {"pywebview 要用 IE 内核时：报错（托盘程序改用浏览器），不打开窗口": refused and created == []}


def mime_checks():
    """在另一个 Python 进程里：先把 .css 的类型改成 text/plain（像被别的软件改了注册表），再导入面板。"""
    code = ("import mimetypes; mimetypes.init(); mimetypes.add_type('text/plain', '.css'); "
            "before = mimetypes.guess_type('a.css')[0]; import panel_app; "
            "r = panel_app.app.test_client().get('/static/style.css'); print(before, r.status_code, r.mimetype)")
    out = subprocess.run([sys.executable, "-c", code], cwd=CODE, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout.split()
    return {"注册表里 .css 是 text/plain 时，面板的样式表照样是 text/css": out == ["text/plain", "200", "text/css"]}


ZONE = "[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://dl.evotracker.cn/\r\n"  # 浏览器下载、Windows 解压缩时写的标记


def mark(path):
    with open(f"{path}{webview2.MARK}", "w", encoding="ascii") as f:
        f.write(ZONE)


def marked(path):
    return os.path.exists(f"{path}{webview2.MARK}")


def load_runtime(dll):
    """在另一个 Python 进程里像 pywebview 的 import clr 那样（.NET Framework）加载 Python.Runtime.dll。"""
    code = ("import sys; from clr_loader import get_netfx\n"
            "try:\n    get_netfx().get_assembly(sys.argv[1]).get_function('Python.Runtime.Loader.Initialize')\n"
            "except RuntimeError as e:\n    print(e)\nelse:\n    print('OK')")
    return subprocess.run([sys.executable, "-c", code, str(dll)], capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout.strip()


def unblock_checks():
    """像 Windows 自带的解压缩那样给文件加上标记（%TEMP% 在 NTFS 的 C 盘上），看 unblock 去掉了哪些。"""
    root = Path(tempfile.mkdtemp(prefix="evo-unblock-"))
    try:
        files = [root / "pythonnet" / "runtime" / "Python.Runtime.dll",
                 root / "clr_loader" / "ffi" / "dlls" / "amd64" / "ClrLoader.dll",
                 root / "webview" / "lib" / "Microsoft.Web.WebView2.Core.dll",
                 root / "webview" / "lib" / "Microsoft.Web.WebView2.WinForms.dll"]
        clean = root / "webview" / "lib" / "WebBrowserInterop.x64.dll"  # 本来就没有标记
        other = root / "cv2" / "opencv_videoio_ffmpeg.dll"  # 不是 .NET 的，不用管
        runtime = Path(pythonnet.__file__).parent / "runtime" / "Python.Runtime.dll"  # 第一个用真的
        for path in files + [clean, other]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"dll")
        shutil.copyfile(runtime, files[0])
        for path in files + [other]:
            mark(path)
        before = load_runtime(files[0])
        logs = []
        removed = webview2.unblock(logs.append, root)
        after = load_runtime(files[0])
        unchanged = files[0].read_bytes() == runtime.read_bytes() and files[1].read_bytes() == b"dll"
        left = marked(other) and not marked(clean)
        again = []
        removed_again = webview2.unblock(again.append, root)

        for path in files:
            mark(path)
        stuck = []
        with mock.patch.object(webview2.os, "remove", side_effect=PermissionError("拒绝访问")):
            webview2.unblock(stuck.append, root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return {
        "带着标记：Python.Runtime.dll 加载不了（和玩家日志里一样的报错）": "Failed to resolve Python.Runtime.Loader.Initialize" in before,
        "去掉标记：pythonnet、clr_loader、webview 里的 4 个 DLL，记进日志": removed == 4 and len(logs) == 1 and "4 个" in logs[0],
        "去掉以后：Python.Runtime.dll 能加载，文件内容没变": after == "OK" and unchanged,
        "别的文件夹里的文件不动": left,
        "再启动一次：没有要去掉的，日志里不写": removed_again == 0 and again == [],
        "去不掉（程序文件夹不能写入）：日志里说窗口可能打不开": len(stuck) == 1 and "去不掉" in stuck[0] and "4 个" in stuck[0],
    }


def blackscreen_and_shell_checks():
    """防黑屏与兜底契约：CoreWebView2 初始化失败/超时主动逃生关窗 + 独立应用窗兜底单实例唤回 + 原生选目录路由。"""
    import app_shell
    import panel_app

    closed_ui = []
    removed_splash = []
    api = app_window.WindowApi("http://127.0.0.1:5000/")
    api._splash = SimpleNamespace(remove=lambda: removed_splash.append(True))
    api._window = SimpleNamespace(destroy=lambda: closed_ui.append("destroy"))
    api._on_ui = lambda fn: fn()
    api._on_core_ready(None, SimpleNamespace(IsSuccess=False, InitializationException=RuntimeError("missing runtime")))
    fail_escaped = bool(api._init_error) and "missing runtime" in api._init_error and closed_ui == ["destroy"] and removed_splash == [True]

    timed_closed = []
    api2 = app_window.WindowApi("http://127.0.0.1:5000/")
    api2._window = SimpleNamespace(destroy=lambda: timed_closed.append("destroy"))
    api2._on_ui = lambda fn: fn()
    api2._on_init_timeout()
    timeout_escaped = bool(api2._init_error) and api2._init_timeout and "超时" in api2._init_error and timed_closed == ["destroy"]

    q = queue.Queue()
    with mock.patch.object(webview2, "portable_runtime_dir", lambda: None), \
         mock.patch.object(webview2, "available", lambda: True), \
         mock.patch.object(app_window, "run", side_effect=app_window.WebView2InitError("WebView2 初始化失败")):
        evo_app.window_process("http://127.0.0.1:5000/", None, q)
    q_msgs = []
    while not q.empty():
        q_msgs.append(q.get())
    init_err_reported = any(kind == "webview2-failed" and "初始化失败" in str(detail) for kind, detail in q_msgs)

    q_to = queue.Queue()
    with mock.patch.object(webview2, "portable_runtime_dir", lambda: None), \
         mock.patch.object(webview2, "available", lambda: True), \
         mock.patch.object(app_window, "run", side_effect=app_window.WebView2InitError("WebView2 初始化超时", timeout=True)):
        evo_app.window_process("http://127.0.0.1:5000/", None, q_to)
    q_to_msgs = []
    while not q_to.empty():
        q_to_msgs.append(q_to.get())
    timeout_reported = any(kind == "webview2-timeout" and "超时" in str(detail) for kind, detail in q_to_msgs)

    root = Path(tempfile.mkdtemp(prefix="evo-shell-"))
    try:
        edge = root / "msedge.exe"
        chrome = root / "chrome.exe"
        chrome.write_bytes(b"mz")
        picked = app_shell.find_chromium_browser(
            registry_value=lambda _r, path, _n: str(edge) if "msedge.exe" in path else (str(chrome) if "chrome.exe" in path else None),
            exists=os.path.isfile,
            env={"ProgramFiles(x86)": str(root / "none"), "ProgramFiles": str(root / "none"), "LOCALAPPDATA": str(root / "none")},
        )
        browser_fallback_ok = picked == ("Chrome", chrome)

        launched = []
        focused = []

        class FakeShell:
            name = "Chrome"

            def is_alive(self):
                return True

            def focus(self):
                focused.append(True)
                return True

            def close(self):
                pass

        shell_inst = FakeShell()
        logs, browser_opens = [], []
        panel = evo_app.PanelServer(logs.append)
        q2 = queue.Queue()
        q2.put(("no-webview2", "注册表残留"))
        with mock.patch.object(app_shell, "launch_app_window", lambda url, profile_dir, **kw: launched.append((url, profile_dir)) or shell_inst), \
             mock.patch.object(evo_app.webbrowser, "open", browser_opens.append), \
             mock.patch.object(panel, "_watch_shell", lambda _s: None):
            panel._watch_window(FakeProcess(), q2, "http://127.0.0.1:5000/")
            with mock.patch.object(panel, "_start_server", lambda: "http://127.0.0.1:5000/"), \
                 mock.patch.object(webview2, "available", lambda: False):
                panel.open()
        shell_dedupe_ok = len(launched) == 1 and focused == [True] and browser_opens == []

        retry_logs, retry_spawns, retry_shells = [], [], []
        retry_panel = evo_app.PanelServer(retry_logs.append)
        cache_dir = root / "webview"
        cache_dir.mkdir(parents=True)
        (cache_dir / "EBWebView.tmp").write_bytes(b"corrupt")
        q_retry1, q_retry2 = queue.Queue(), queue.Queue()
        q_retry1.put(("webview2-failed", "CoreWebView2 崩溃"))
        q_retry2.put(("webview2-failed", "第二次仍崩溃"))
        with mock.patch.object(evo_app, "DATA_DIR", root), \
             mock.patch.object(webview2, "simulated", lambda: ""), \
             mock.patch.object(webview2, "portable_runtime_dir", lambda: None), \
             mock.patch.object(webview2, "installed_version", lambda: "155.0.4283.62"), \
             mock.patch.object(webview2, "available", lambda: True), \
             mock.patch.object(retry_panel, "_start_server", lambda: "http://127.0.0.1:5000/"), \
             mock.patch.object(retry_panel, "_spawn_window", retry_spawns.append), \
             mock.patch.object(retry_panel, "_watch_shell", lambda _s: None), \
             mock.patch.object(app_shell, "launch_app_window", lambda url, _p, **kw: retry_shells.append(url) or shell_inst):
            retry_panel._watch_window(FakeProcess(), q_retry1, "http://127.0.0.1:5000/")
            retry_panel._watch_window(FakeProcess(), q_retry2, "http://127.0.0.1:5000/")
            focused.clear()
            retry_panel.open()
        cache_retry_ok = (
            retry_spawns == ["http://127.0.0.1:5000/"]
            and retry_shells == ["http://127.0.0.1:5000/"]
            and focused == [True]
            and not (cache_dir / "EBWebView.tmp").exists()
            and any(p.name.startswith("broken-") and (p / "EBWebView.tmp").is_file() for p in cache_dir.iterdir())
        )

        # 超时不挪动现有缓存 直接切独立应用窗 且 broken 隔离目录最多保留 MAX_BROKEN_BACKUPS 份
        to_root = root / "timeout_case"
        to_cache = to_root / "webview"
        to_cache.mkdir(parents=True)
        (to_cache / "Cookies").write_bytes(b"login")
        to_logs, to_spawns, to_shells = [], [], []
        to_panel = evo_app.PanelServer(to_logs.append)
        q_timeout = queue.Queue()
        q_timeout.put(("webview2-timeout", "超过 25 秒未就绪"))
        with mock.patch.object(evo_app, "DATA_DIR", to_root), \
             mock.patch.object(to_panel, "_spawn_window", to_spawns.append), \
             mock.patch.object(to_panel, "_watch_shell", lambda _s: None), \
             mock.patch.object(app_shell, "launch_app_window", lambda url, _p, **kw: to_shells.append(url) or shell_inst):
            to_panel._watch_window(FakeProcess(), q_timeout, "http://127.0.0.1:5000/")
        timeout_keeps_cache_ok = (
            to_spawns == []
            and to_shells == ["http://127.0.0.1:5000/"]
            and (to_cache / "Cookies").is_file()
            and not any(p.name.startswith("broken-") for p in to_cache.iterdir())
        )

        prune_dir = root / "prune_webview"
        prune_dir.mkdir(parents=True)
        for old_name in ("broken-20260101-000001", "broken-20260102-000001", "broken-20260103-000001"):
            (prune_dir / old_name).mkdir()
        (prune_dir / "EBWebView.dat").write_bytes(b"x")
        evo_app._quarantine_webview_cache(prune_dir, lambda _m: None)
        remaining_broken = sorted(p.name for p in prune_dir.iterdir() if p.is_dir() and p.name.startswith("broken-"))
        broken_capped_ok = len(remaining_broken) == evo_app.MAX_BROKEN_BACKUPS and "broken-20260101-000001" not in remaining_broken

        # 已出现过窗口后若窗口关闭 即使进程滞留 is_alive 和 focus 也必须返回 False
        ghost = app_shell.AppShell("Edge", SimpleNamespace(pid=999999, poll=lambda: None), root / "ghost")
        ghost._seen_window = True
        with mock.patch.object(ghost, "_locate", return_value=(None, None)):
            seen_closed_ok = (not ghost.is_alive()) and (not ghost.focus())

        # _on_core_ready 成功后滞后触发 _on_init_timeout 不能误关健康窗口
        race_closed = []
        race_api = app_window.WindowApi("http://127.0.0.1:5000/")
        race_api._window = SimpleNamespace(destroy=lambda: race_closed.append("destroy"))
        race_api._detach_unused_resource_hooks = lambda _c=None: None
        race_api._sync_memory_target = lambda _c=None: None
        race_api._on_core_ready(SimpleNamespace(CoreWebView2=None), SimpleNamespace(IsSuccess=True))
        race_api._on_init_timeout()
        ready_race_ok = race_api._init_error is None and race_closed == []

        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        r_no_tok = client.post("/data/pick-folder", headers={"Host": "127.0.0.1:5000"})
        with mock.patch.object(app_shell, "pick_folder", return_value=r"D:\EvoData"):
            r_ok = client.post("/data/pick-folder", data={"token": token, "start": r"D:\Games"},
                               headers={"Host": "127.0.0.1:5000"})
        r_settings = client.get("/settings", headers={"Host": "127.0.0.1:5000", "User-Agent": "Mozilla/5.0 Chrome/130"})
        pick_route_ok = (
            r_no_tok.status_code == 403
            and r_ok.status_code == 200
            and r_ok.get_json() == {"ok": True, "folder": r"D:\EvoData"}
            and b"data-pick-folder" in r_settings.data
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)

    return {
        "CoreWebView2 初始化失败时主动关闭窗口并记错（不留黑屏）": fail_escaped,
        "WebView2 初始化超时看门狗主动关闭窗口并记错（不留黑屏）": timeout_escaped,
        "窗口子进程遇到 WebView2InitError 时分别回报 webview2-failed 与 webview2-timeout": init_err_reported and timeout_reported,
        "Chromium 独立应用窗探测跳过不存在路径并回退到真实已装浏览器": browser_fallback_ok,
        "缺 WebView2 时优先开独立应用窗且二次唤回聚焦旧窗不重复开标签页": shell_dedupe_ok,
        "WebView2 首次初始化失败隔离缓存重试一次 二次仍失败切独立应用窗且再打开不再重拉坏窗": cache_retry_ok,
        "WebView2 初始化超时保留现有缓存不误挪登录态并直接切独立应用窗": timeout_keeps_cache_ok,
        f"WebView2 隔离目录超出上限时自动裁剪仅留最近 {evo_app.MAX_BROKEN_BACKUPS} 份（remaining={remaining_broken}）": broken_capped_ok,
        "独立应用窗关闭后即使后台进程滞留也不误判存活或吞掉重开请求": seen_closed_ok,
        "CoreWebView2 就绪后再触发超时看门狗不误关健康窗口": ready_race_ok,
        "非 WebView2 环境下设置页保留浏览按钮且原生选目录接口受口令保护": pick_route_ok,
    }


def main():
    print("WebView2 检查：没有时问要不要装，不装就用浏览器，不用 IE 内核")
    checks = {}
    for part in (detect_checks, install_checks, window_process_checks, tray_checks, panel_port_checks,
                 renderer_checks, mime_checks, unblock_checks, blackscreen_and_shell_checks):
        checks.update(part())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
