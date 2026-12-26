"""剪掉 qtwebengine_devtools_resources.pak 以后，F12 打不打得开 —— 走 Chromium 的远程调试协议量。

第 122 轮 `evo.spec` 把那份 11.1 MB 的 pak 剪掉了（`--devtools` 才留）。第 121 轮量过「挪走它页面照样
解得出来」（它不在启动路径上），但「F12 还开不开得出来」只有进程内开面板那四条路可走，第 123 轮
逐条堵死了：

  · `QWebEnginePage.Action` 枚举只有 Back / Forward / Stop / Reload，没有 OpenDevToolsWindow
    —— `triggerAction` 直接 AttributeError
  · Chromium 命令行 `--auto-open-devtools-for-tabs` 传过去，`page().devToolsPage()` 还是 None
  · 真发 F12：`GetForegroundWindow()` 返回 0（从终端跑没有前台窗口）、SendInput 进 0 号窗口；
    `AttachThreadInput` 绑不了；`app.sendEvent(view, QKeyEvent(F12))` 也没反应
  · `QTWEBENGINE_RESOURCES_PATH` 那个替代判据也不成立：连运行时那份 qtwebengine_resources.pak
    挪走都还是 loadFinished True，Qt 有 fallback

所以绕开面板：**Chromium 的远程调试协议**。`--remote-debugging-port` 起 QtWebEngineProcess，
它的 stderr 打一行 `DevTools listening on ws://127.0.0.1:9222/devtools/browser/<uuid>`，
连上去 `Target.getTargets` → `Target.attachToTarget` → `Page.navigate` 到
`devtools://devtools/bundled/inspector.html` → `Runtime.evaluate` 读 DOM。
**那个 devtools 前端页面正是从 pak 里 serve 出来的**：拿得到 DOM = 资源链真的在读 resources 目录。

⚠ Qt 的远程调试**只有 WebSocket、没有 HTTP JSON 接口**：`/json/version`、`/json/list`、`/json`
三个端点全回空（实测），所以 browser endpoint 那个 uuid 只能从 stderr 抓。
⚠ `websockets` / `websocket-client` / `aiohttp` 都没装，握手是手写的（`CDP` 那 40 行）。
⚠ 端口只绑 127.0.0.1、只在跑这个脚本时开着（`PRIVACY.md`「远程调试端口」）。

用法：
    python tools/qt_devtools.py                      # CDP：起子进程、连它的 9222、量 devtools 前端
    python tools/qt_devtools.py --direct             # 绕开 CDP：直接 load devtools:// 那个地址
    python tools/qt_devtools.py --edge               # 判据自检：拿真 Edge headless 量一遍（见下）
    python tools/qt_devtools.py --pak                # 只看 resources 目录里那份 pak 在不在
    python tools/qt_devtools.py --paths              # 七个 endpoint 各回什么（诊断 Qt 那个 server）

两档：`resources/qtwebengine_devtools_resources.pak` 留下 → 期望「前端加载出来了」；挪走 → 期望
「拿不到前端」。**不用重编**，挪那个文件就是两档。

⚠ **第 123 轮的结果：判据和客户端都是对的，是 Qt 那个 server 不接**。
`--edge` 拿真 Edge headless（9223）量：CDP 握手 101、`Page.navigate` 进 `devtools://` 成功、
`document.title` = `DevTools`、52 个节点 —— 同一套代码、同一个判据。
换 Qt（`QTWEBENGINE_RESOURCES_PATH` 指打包版的 `resources` + `--remote-debugging-port=9222`）：
stderr 照样打 `DevTools listening on ws://127.0.0.1:9222/devtools/browser/<uuid>`、裸连 9222 也通，
但**七个 endpoint 路径全回 0 字节**（server 收完 GET 就关连接，`netstat` 里只剩 TIME_WAIT）：
`/devtools/browser/<uuid>`、`/devtools/page/<uuid>`、`/devtools/page/xxx`、`/json/list`、`/json`、
`/`、`/devtools/inspector.html?ws=…`。**没有 LISTENING 那行、没有 HTTP 响应、没有 101**。
⇒ Qt WebEngine 的 `--remote-debugging-port` 不是标准的 Chromium DevTools HTTP/WS server。

⚠ `--direct` 那条也量不了：`QWebEngineView.load(QUrl("devtools://devtools/bundled/inspector.html"))`
两档都是 `loadFinished [False]` + `chrome-error://chromewebdata/` + `ERR_FAILED` —— 普通页面没有
devtools scheme 的权限（CDP 的 `Page.navigate` 才有，Edge 那趟就是这么进去的）。

⚠ **第 124 轮 `--window` 那条也堵死**：`--auto-open-devtools-for-tabs` 开的是**独立顶层窗口**
（`devToolsPage()` 拿的是 in-view 那一档，它返回 None 是正常的 —— 第 123 轮量错了 accessor），
改成 `EnumWindows` 找「开发者工具」那个窗口 + `QScreen.grabWindow` 抓图量非背景像素 ——
**窗口 24 秒不出现**（`QGuiApplication.topLevelWindows()` 全程只有 `['Offscreen', 'evo 探针页']`，
那些 Offscreen 是 Chromium 的 offscreen surface）。`--webengine-resources-path` 那条**是**透传的
（renderer 命令行里能看到），透传没问题、是 Qt 不给这个 flag 开窗口。
抓图两条都不行：`view.grab()` 全白 5396 字节（Chromium 的内容在 offscreen surface 里，widget
自己的绘制是空的），`QScreen.grabWindow` 会抛。CDP 换端口 9333 还是 0 字节 → 不是端口冲突。

⇒ **剩 orca 那条，两条招都要爸爸点头**（`--help` 原文都写着 ask the user first）：
`orca open`（「Run `orca open` only if the user asks」）+
`orca computer press-key --app <Evo> --key F12 --restore-window`
（「takes over the user's screen, so ask the user first」）。
`orca` 在 `C:\\Users\\YM\\AppData\\Local\\Programs\\orca\\resources\\bin\\orca.exe`（`which orca` 空是不在 PATH）。
⚠ orca 不抢屏那部分（`list-windows` / `get-app-state`）在这儿没用：devtools 窗口要 F12 才出现，
而 F12 要 orca 抢屏 —— 循环依赖。

⇒ 剩下唯一能开 devtools 的入口还是 F12，而它要**窗口在前台**：`app.sendEvent(view, QKeyEvent(F12))`
和 `QTest.keyClick(view, Qt.Key_F12)` 都不动，因为 `QApplication.focusWidget()` 是 `None`
（从终端跑、窗口没前台，`GetForegroundWindow()` 返回 0）。**`orca computer`** 正好补这一格
（后台驱动窗口、不抢前台），这台 `which orca` 是空的。
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import socket
import struct
import subprocess
import threading
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 9222
PAK = "qtwebengine_devtools_resources.pak"


# ---------- CDP 最小客户端（握手 + 发 + 收，只处理文本帧） ----------

def _recvn(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(f"连接断了（要 {n} 给了 {len(buf)}）")
        buf += chunk
    return buf


class CDP:
    """DevTools 协议的最小客户端。Qt 只给 browser endpoint，所以命令都带 sessionId
    （`Target.attachToTarget` 拿回来的）。"""

    def __init__(self, ws_path, port=PORT, timeout=25):
        self.timeout = timeout
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET {ws_path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        self.sock.settimeout(timeout)
        try:
            while b"\r\n\r\n" not in head:
                head += _recvn(self.sock, 1)
        except (socket.timeout, TimeoutError):
            raise ConnectionError(f"服务器不收这个握手（{ws_path}），回了 {len(head)} 字节：{head[:120]!r}")
        if not head.startswith(b"HTTP/1.1 101"):
            raise ConnectionError(f"握手不是 101：{head[:120]!r}")
        self.n = 0

    def _send(self, method, params, session=None):
        payload = json.dumps({"id": self.n, "method": method, "params": params,
                              **({"sessionId": session} if session else {})}).encode()
        self.n += 1
        mask = os.urandom(4)
        out = b"\x81"
        n = len(payload)
        if n < 126:
            out += bytes([0x80 | n])
        elif n < 65536:
            out += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            out += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(out + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        return self.n - 1

    def _read(self):
        head = _recvn(self.sock, 2)
        op = head[0] & 0x0F
        n = head[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", _recvn(self.sock, 2))[0]
        elif n == 127:
            n = struct.unpack(">Q", _recvn(self.sock, 8))[0]
        return op, _recvn(self.sock, n) if n else b""

    def call(self, method, timeout=None, session=None, **params):
        """发一条、等它的 id（中间的事件帧跳过）。"""
        want = self._send(method, params, session)
        end = time.monotonic() + (timeout or self.timeout)
        while time.monotonic() < end:
            self.sock.settimeout(max(0.5, end - time.monotonic()))
            try:
                op, data = self._read()
            except (socket.timeout, TimeoutError, ConnectionError):
                continue
            if op == 8:
                return None
            if op not in (1, 2):
                continue
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == want:
                return msg
        return None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def _eval(cdp, session, expr):
    msg = cdp.call("Runtime.evaluate", expression=expr, session=session)
    return ((msg or {}).get("result", {}).get("result", {}) or {}).get("value")


# ---------- 真窗口那条：--auto-open-devtools-for-tabs 开的独立窗口 ----------

USER32 = ctypes.windll.user32
GDI32 = ctypes.windll.gdi32


def find_devtools_window(timeout=35):
    """`--auto-open-devtools-for-tabs` 开的是**独立顶层窗口**，不是嵌在 view 里那一档
    —— 所以 `page().devToolsPage()` 返回 None 是正常的（第 123 轮量错了 accessor）。
    找标题带 Developer Tools / 开发者工具 的那个。"""
    end = time.monotonic() + timeout
    seen = []
    while time.monotonic() < end:
        for h, title in _tops():
            low = title.lower()
            if "developer tools" in low or "开发者工具" in title or low.startswith("devtools"):
                return h, title
            if title not in seen:
                seen.append(title)
        time.sleep(0.5)
    return None, seen


def _tops():
    """(hwnd, 标题) 一张表。EnumWindows 的回调要往外面带东西，用闭包列表。"""
    out = []

    def _cb(h, _l):
        if USER32.IsWindowVisible(h):
            n = USER32.GetWindowTextLengthW(h)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                USER32.GetWindowTextW(h, buf, n + 1)
                out.append((h, buf.value))
        return True

    USER32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(_cb), 0)
    return out


def grab(hwnd, path):
    """PrintWindow 存一张（PW_RENDERFULLCONTENT=2，DWM 合成的窗口只有这个模式抓得到内容）。
    返回 (宽, 高, 非背景像素占比)。"""
    rect = wt.RECT()
    USER32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    screen = USER32.GetDC(None)
    mem = GDI32.CreateCompatibleDC(screen)
    bmp = GDI32.CreateCompatibleBitmap(screen, w, h)
    GDI32.SelectObject(mem, bmp)
    USER32.PrintWindow(wt.HWND(hwnd), mem, 2)
    info = ctypes.create_string_buffer(40)  # BITMAPINFOHEADER
    ctypes.memmove(info, b"\x28\x00\x00\x00", 4)
    ctypes.memmove(ctypes.addressof(info) + 4, struct.pack("<iiHHii", w, -h, 1, 24, 0, 0), 32)
    buf = ctypes.create_string_buffer(w * h * 4)
    got = GDI32.GetDIBits(mem, bmp, 0, h, buf, info, 0)
    GDI32.DeleteObject(bmp)
    GDI32.DeleteDC(mem)
    USER32.ReleaseDC(None, screen)
    raw = buf.raw
    if got == 0:
        return w, h, 0, raw
    # BGRX，数「不是纯黑/纯白/纯灰底」的像素
    distinct = set()
    lit = 0
    for i in range(0, len(raw), 4 * 17):  # 每 17 个像素采一个，够判「画出来没有」
        px = raw[i:i + 3]
        if len(px) < 3:
            break
        distinct.add(px)
        if max(px) > 24 or min(px) < 230:
            lit += 1
    total = len(range(0, len(raw), 4 * 17)) or 1
    try:
        from PIL import Image
        img = Image.frombytes("RGBX", (w, h), raw)
        img = img.transpose(Image.FLIP_TOP_BOTTOM).convert("RGB")  # GetDIBits 是自下而上的
        img.save(path)
    except Exception:
        pass
    return w, h, lit / total, raw


def window_checks(res_dir, argv):
    """两档判定：devtools 那个独立窗口出不出现、里面画出来东西没有。

    抓图在**子进程**里做（它有 QApplication）：父进程那套 PrintWindow 对 DWM 合成的
    Qt 窗口会一直阻塞（第 123 轮实测，卡在 grab() 里直到超时）。
    """
    print(f"资源目录：{res_dir}")
    print(f"  {PAK}：{'在' if (res_dir / PAK).is_file() else '不在'}"
          f"（{((res_dir / PAK).stat().st_size if (res_dir / PAK).is_file() else 0):,} 字节）", flush=True)
    shot = ROOT / "Temp" / f"devtools_window_{'pak' if (res_dir / PAK).is_file() else 'nopak'}.png"
    shot.parent.mkdir(exist_ok=True)
    flags = argv[argv.index("--flags") + 1] if "--flags" in argv else (
        "--no-sandbox --disable-gpu --auto-open-devtools-for-tabs")
    env = dict(os.environ, QTWEBENGINE_RESOURCES_PATH=str(res_dir),
               QTWEBENGINE_LIBRARY_PATH=str(res_dir.parent), QTWEBENGINE_CHROMIUM_FLAGS=flags)
    child = [sys.executable, "-u", str(Path(__file__).resolve()), "--child-window",
             "--shot", str(shot),
             "--timeout", argv[argv.index("--timeout") + 1] if "--timeout" in argv else "30"]
    if "--url" in argv:
        child += ["--url", argv[argv.index("--url") + 1]]
    if "--grab-main" in argv:
        child.append("--grab-main")
    return subprocess.call(child, env=env, cwd=str(ROOT))


def _title(hwnd):
    n = USER32.GetWindowTextLengthW(wt.HWND(hwnd))
    buf = ctypes.create_unicode_buffer(n + 1)
    USER32.GetWindowTextW(wt.HWND(hwnd), buf, n + 1)
    return buf.value


def child_window(url=None):
    """子进程：真窗口的 QWebEngineView + `--auto-open-devtools-for-tabs`。
    自己找那个 devtools 顶层窗口、自己抓图、自己打判定。

    找两处：`QGuiApplication.topLevelWindows()`（Qt 建的）和 EnumWindows（Chromium 自己建的），
    两个都算 —— 第 123 轮不确定 `--auto-open-devtools-for-tabs` 那个窗口归谁建。
    """
    import ctypes
    import ctypes.wintypes as wt2
    user32 = ctypes.windll.user32
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication, QScreen
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView

    args = sys.argv[1:]
    shot = Path(args[args.index("--shot") + 1]) if "--shot" in args else ROOT / "Temp" / "devtools_window.png"
    wait_s = float(args[args.index("--timeout") + 1]) if "--timeout" in args else 30.0
    app = QApplication(sys.argv)  # noqa: F841 —— 实例得活着
    view = QWebEngineView()
    view.resize(1200, 800)
    view.setWindowTitle("evo 探针页")
    view.show()
    view.load(QUrl(url or "data:text/html,"
                   "<title>probe page</title><body style='background:#0a0'><h1>hello</h1></body>"))

    def tops():
        out = []
        cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wt2.HWND, wt2.LPARAM)

        def _cb(h, _l):
            if user32.IsWindowVisible(h):
                n = user32.GetWindowTextLengthW(h)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(h, buf, n + 1)
                    out.append((int(h), buf.value))
            return True

        user32.EnumWindows(cb(_cb), 0)
        return out

    end = time.monotonic() + wait_s
    found = None
    titles = []
    while time.monotonic() < end:
        app.processEvents()
        for w in QGuiApplication.topLevelWindows():
            # QWindow 用 title()（windowTitle() 是 QWidget 的）
            titles.append(("qt", w.title()))
            low = w.title().lower()
            if "developer tools" in low or "开发者工具" in w.title():
                found = ("qt", w.title(), int(w.winId()))
        if found is None:
            for h, title in tops():
                low = title.lower()
                if "developer tools" in low or "开发者工具" in title or low.startswith("devtools"):
                    found = ("win", title, h)
        if found:
            break
        time.sleep(0.3)
    if found is None:
        seen = [t for _, t in titles if t and t not in ("", "evo 探针页", "Offscreen")]
        for h, title in tops():
            if title not in seen and title != "evo 探针页":
                seen.append(title)
        if "--grab-main" in args:  # 不等 devtools 窗口，抓主窗口那页（配 chrome://version 看 flag）
            wid = int(view.window().winId())
            time.sleep(1)
            QScreen.grabWindow(QGuiApplication.primaryScreen().handle(), wid).save(str(shot))
            print(f"  主窗口抓了 → {shot}", flush=True)
            return 0
        print(f"  ❌ {wait_s:.0f} 秒内没等到 devtools 窗口", flush=True)
        print(f"  顶层窗口：{seen[:14]}", flush=True)
        return 2
    kind, title, wid = found
    print(f"  ✅ 窗口出来了（{kind} 建的）：标题 {title!r} winId {hex(wid)}", flush=True)
    time.sleep(3)
    app.processEvents()
    pix = QScreen.grabWindow(QGuiApplication.primaryScreen().handle(), wid)
    pix.save(str(shot))
    img = pix.toImage().convertToFormat(4)  # RGB32
    w, h = img.width(), img.height()
    lit = 0
    total = 0
    for y in range(0, h, 13):
        for x in range(0, w, 13):
            c = img.pixel(x, y)
            r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
            total += 1
            if max(r, g, b) > 24 or min(r, g, b) < 230:
                lit += 1
    ratio = lit / max(total, 1)
    print(f"  抓图 {w}×{h} → {shot}（非背景像素 {ratio:.1%}）", flush=True)
    if ratio > 0.05:
        print(f"✅ devtools 前端真的渲染出来了（{w}×{h}、非背景像素 {ratio:.1%}）"
              f" —— 那个 pak 被读出来、页面画了东西", flush=True)
        return 0
    print(f"❌ 窗口有了但里面是空的（{w}×{h}、非背景像素 {ratio:.1%}）"
          f" —— pak 没被读出来或者前端加载失败", flush=True)
    return 2


# ---------- --show-login：把窗口摆出来，F12 那一手交给人手或 orca ----------

def show_login(res_dir):
    """摆 qt_login.LoginDialog（斗鱼那一档 cfg）+ 打 PID，让 orca 或者爸爸按 F12。

    第 124 轮 orca 六条路全走到头的结论：**不是代码缺口，是会话边界** ——
    `GetForegroundWindow()` 返回 0 不是「终端的子进程没有前台窗口」，是整条自动化链
    （DSH bash + Orca 运行时）都在一个「这台机器报告不出前台窗口」的上下文里：

      orca computer press-key --key F12 --restore-window → `window_not_focused`
        （「restoreWindow was requested but the target window is still not focused，
          Windows 拒绝把它带到前面」）
      press-key 不带 --restore-window / click --x 400 --y 12（真鼠标点标题栏）
        → `background_unavailable`（Windows 上键只发给前台窗口）
      ctypes 直干：AttachThreadInput 借目标线程 → SetForegroundWindow → **False**，
        而且 GetForegroundWindow() 照样 0x0
      PostMessageW(hwnd, WM_SYSKEYDOWN / WM_KEYDOWN, VK_F12) → 投了，没有开发者工具窗口
      再来一次 --restore-window → 同 window_not_focused

    **窗口看得见**（UI Automation 量得到 title / x / y / 尺寸：`list-windows --app pid:<n>`
    报 id 74387794 title「登录斗鱼 · Evo」1116 宽）、**就是拿不到前台**。

    ⚠ `--resources` 指哪一档就量哪一档：不给 = `.venv` 那份 PySide6（devtools pak 在，
    期望弹出开发者工具窗口 = pak 真的被读出来）；指 `dist/Evo/_internal/PySide6/resources`
    = 发版档（pak 剪掉了，期望不弹 = 代价那一侧）。要在 `import QtWebEngine` 之前设，
    所以这里设完才 import。

        .venv\\Scripts\\python.exe tools/qt_devtools.py --show-login
        .venv\\Scripts\\python.exe tools/qt_devtools.py --show-login --resources dist/Evo/_internal/PySide6/resources
    """
    #: ⚠ ⭐ 第 129 轮实测（agent-5 那半句「只打了前两行」的真身）：
    #: `--resources` 指**别的树**（发版档 `dist/Evo/_internal/PySide6/resources`）的时候，
    #: Chromium 打一行 `Failed to parse extension manifest` 然后 **0xC0000005**
    #: （`-1073740791`，第一次画就踩空）。
    #: 根因：**资源树和 Python 侧那棵树不是同一棵** ——
    #: `import PySide6` 从 `.venv` 走、`QTWEBENGINE_LIBRARY_PATH` 指着发版档那套 DLL
    #: ⇒ 发版的 Chromium 二进制配 `.venv` 的 `QtWebEngineCore.pyd`。
    #: 同源那一档（`.venv/Lib/site-packages/PySide6/resources`）跑起来窗口正常出来、`app.exec()` 跑
    #: 到 timeout。⇒ 要量发版档就**跑发版那个 `Evo.exe`**（它自带同一棵树的 PySide6），
    #: 别从 `.venv` 指过去
    if res_dir is not None:
        os.environ["QTWEBENGINE_RESOURCES_PATH"] = str(res_dir)
        os.environ["QTWEBENGINE_LIBRARY_PATH"] = str(res_dir.parent)
    sys.path[:0] = [str(ROOT / "code")]
    import code_path  # noqa: F401  铁律 16：`tools/` 那一份先入路

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])

    import qt_login
    import qt_theme

    qt_theme.register_fonts()
    qt_theme.apply(app, "dark")

    #: 斗鱼那一档的 cfg（`watch_plan()` 要 name / page / domains / signals / user_agent 五样）
    cfg = {"name": "斗鱼", "page": "https://www.douyu.com/LOGIN_PAGE", "domains": ["douyu.com"],
           "signals": ["douyu.com"], "user_agent": ""}
    res = os.environ.get("QTWEBENGINE_RESOURCES_PATH")
    print(f"资源目录：{res or '（.venv 那份）'}")
    if res:
        #: ⚠ 第 129 轮：`.venv` 那一档只有 **`.debug.pak`**（`qtwebengine_devtools_resources.debug.pak`）
        #: → 只找 `PAK` 那个名字会**永远报「不在」**（假阴性）。两个都找
        for name in (PAK, PAK.replace(".pak", ".debug.pak")):
            hit = Path(res) / name
            if hit.is_file():
                print(f"  {name}：在（{hit.stat().st_size:,} 字节）")
                break
        else:
            print(f"  {PAK}（和 .debug.pak）：都不在 —— **这一档没有开发者工具前端**")
        #: ⭐ 同源判定：Python 侧那棵树 vs 资源那一棵
        import PySide6
        side = Path(PySide6.__file__).resolve().parent
        #: ⚠ `res` 是 `<PySide6>/resources` → **`parents[0]`** 才是那棵树的根
        #: （第一版写 `parents[1]` = `site-packages` → 同源那一档也报混档）
        try:
            same = side == Path(res).resolve().parents[0]
        except (IndexError, OSError):
            same = False
        print(f"  Python 侧 PySide6：{side}")
        if not same:
            print("  ⚠ **混档**：资源不是 Python 侧那棵树的 → 窗口还没画就崩"
                  "（第 129 轮实测，退出码撞过三个：`0xC0000005` / `0xC0000409` / `0x80000003`）"
                  "。**要量发版档就跑发版那个 `Evo.exe`**（它自带同一棵树的 PySide6）", flush=True)
    #: ⚠ 顺带一句：从 MSYS bash 传 `--resources /d/Github/...` 会变成 `\d\Github\...`
    #: → Chromium 报「searched for … could not find any」然后 0xC0000005。
    #: 写 `D:/…`（正斜杠）或者相对路径
    print("  ⚠ 从 MSYS bash 传路径写 `D:/…` 或相对路径 —— `/d/…` 会被传成 `\\d\\…`", flush=True)
    dlg = qt_login.LoginDialog(cfg, url="", token="")
    dlg.resize(1100, 760)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    for _ in range(20):
        app.processEvents()
    view = getattr(dlg, "_view", None)
    print(f"PID={os.getpid()}  标题={dlg.windowTitle()!r}  view={type(view).__name__ if view else None}")
    if view is not None:
        print(f"URL={view.url().toString()!r}  页={type(view.page()).__name__}")
    print("orca 找它：orca computer list-windows --app pid:" + str(os.getpid()))
    print("按键：orca computer press-key --app pid:" + str(os.getpid()) + " --key F12 --restore-window")
    print("     （或者人手：窗口出来后按 F12，弹「开发者工具」窗口 = pak 真的被读出来了）")
    dlg._timer.start()
    return app.exec()


# ---------- 判据自检：拿真 Edge headless 量一遍 ----------

def measure_devtools(cdp, session):
    """在给定 session 上开 devtools 前端、读它的 DOM。返回 (ok, 明细)。"""
    cdp.call("Runtime.enable", session=session)
    cdp.call("Page.enable", session=session)
    msg = cdp.call("Page.navigate", session=session, url="devtools://devtools/bundled/inspector.html")
    err = ((msg or {}).get("result", {}) or {}).get("errorText")
    time.sleep(5)
    title = _eval(cdp, session, "document.title")
    nodes = _eval(cdp, session, "document.querySelectorAll(String.fromCharCode(42)).length")
    mono = _eval(cdp, session, "document.querySelectorAll('.monospace').length")
    href = _eval(cdp, session, "location.href")
    body = _eval(cdp, session, "document.body ? document.body.innerHTML.length : -1")
    print(f"  Page.navigate → {err or '没报错'}")
    print(f"  href={href!r}  title={title!r}  节点 {nodes} 个  .monospace {mono} 个  body {body} 字节")
    return bool(nodes) and nodes > 50, (title, nodes, mono, body)


def edge_selftest():
    """判据自检：真 Edge headless 起 9223，跑同一套 CDP 客户端 + 同一个判据。

    Edge 有标准的 DevTools HTTP 接口（`/json/list` 回 JSON），所以能拿到 page target 的
    ws URL、握手 101、`Target.attachToTarget`、`Page.navigate` 进 devtools scheme。
    **量的是 Edge 自己那份 pak**，不是 Evo 的 —— 它证明的是「客户端 + 判据」这套东西有效。
    """
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not edge.is_file():
        edge = Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
    if not edge.is_file():
        print("❌ 找不到 msedge.exe")
        return 1
    profile = Path(os.environ.get("TEMP", "C:/Users/YM/AppData/Local/Temp")) / "edgecdp"
    proc = subprocess.Popen([str(edge), "--headless=new", f"--remote-debugging-port={PORT + 1}",
                             f"--user-data-dir={profile}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import urllib.request
    targets = None
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT + 1}/json/list", timeout=3) as r:
                targets = json.loads(r.read())
            break
        except Exception:
            time.sleep(0.5)
    if not targets:
        print("❌ Edge 的 /json/list 拿不到")
        proc.kill()
        return 1
    page = next((t for t in targets if t.get("type") == "page"), None)
    ws = page["webSocketDebuggerUrl"].split(f":{PORT + 1}", 1)[1]
    cdp = CDP(ws, port=PORT + 1)
    print(f"  ✅ Edge 握手 101（page target {page['url'][:32]}）")
    ok, (title, nodes, mono, body) = measure_devtools(cdp, session=None)
    print(f"  1+1 = {_eval(cdp, None, '1+1')}")
    cdp.close()
    proc.kill()
    if ok:
        print(f"✅ 判据自检通过：真 Edge 那边 devtools 前端加载出来了"
              f"（标题 {title!r}、节点 {nodes} 个、.monospace {mono} 个）")
        print("   ⇒ 客户端和判据都是对的；Evo 那边量不出来是 Qt 的 server 不接握手")
        return 0
    print(f"❌ 判据自检也没量出来（节点 {nodes} 个）—— 客户端有问题，不是 Qt 的问题")
    return 2


# ---------- 绕开 CDP：直接让页面加载 devtools 前端 ----------

def direct(res_dir):
    """子进程：把 devtools 前端那个地址当普通网页加载，读它的 DOM。

    devtools://devtools/bundled/inspector.html 那个前端（HTML / CSS / JS）正是从
    qtwebengine_devtools_resources.pak 里 serve 出来的 —— pak 在就解得出来、pak 剪了就白屏。
    这条不需要 CDP、不需要按键、不需要窗口在前台（CDP 那条 Qt 的 server 不回握手，见文件头）。
    """
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView

    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"--no-sandbox --disable-gpu --remote-allow-origins=*"
    app = QApplication(sys.argv)  # noqa: F841 —— QApplication 的实例得活着
    view = QWebEngineView()
    view.resize(1100, 750)
    view.show()
    print(f"资源目录：{res_dir}")
    print(f"  {PAK}：{'在' if (res_dir / PAK).is_file() else '不在'}"
          f"（{((res_dir / PAK).stat().st_size if (res_dir / PAK).is_file() else 0):,} 字节）", flush=True)

    done = []
    view.page().loadFinished.connect(lambda ok: (done.append(ok), loop.quit()))
    loop = QEventLoop()
    view.load(QUrl("devtools://devtools/bundled/inspector.html"))
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    print(f"  loadFinished：{done}（devtools://devtools/bundled/inspector.html）", flush=True)


    def js(expr):
        got = {}

        def cb(v):
            got["v"] = v
            inner.quit()

        inner = QEventLoop()
        QTimer.singleShot(8000, inner.quit)
        view.page().runJavaScript(expr, cb)
        inner.exec()
        return got.get("v")

    title = js("document.title")
    nodes = js("document.querySelectorAll(String.fromCharCode(42)).length")
    mono = js("document.querySelectorAll('.monospace').length")
    href = js("location.href")
    body = js("document.body ? document.body.innerHTML.length : -1")
    text = js("document.body ? document.body.innerText.slice(0, 120) : ''")
    print(f"  title={title!r}  节点 {nodes} 个  .monospace {mono} 个  body.innerHTML {body} 字节", flush=True)
    print(f"  href={href!r}  文字 {text!r}", flush=True)
    ok = bool(nodes) and nodes > 50
    if ok:
        print(f"✅ devtools 前端加载出来了（标题 {title!r}、.monospace {mono} 个、节点 {nodes} 个）"
              f" —— 资源链真的在读 {PAK}", flush=True)
    else:
        print(f"❌ 拿不到前端（节点 {nodes} 个、body {body} 字节、loadFinished {done}）"
              f" —— {PAK} 剪掉的代价就是 F12 打不开", flush=True)
    return 0 if ok else 2


# ---------- 子进程：一个 QWebEngineView，听 9222 ----------

def child(res_dir):
    os.environ.setdefault("QTWEBENGINE_REMOTE_DEBUGGING", str(PORT))
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (f"--no-sandbox --disable-gpu --remote-debugging-port={PORT}"
                                                " --remote-allow-origins=*")
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView
    app = QApplication(sys.argv)  # noqa: F841 —— QApplication 的实例得活着
    view = QWebEngineView()
    view.resize(1100, 750)
    view.setWindowTitle("qt_devtools 探针")
    view.show()
    view.load(QUrl("data:text/html,<title>devtools probe</title><h1>hello</h1>"))
    end = time.monotonic() + 240
    while time.monotonic() < end:  # 活着就行：父进程从外面量
        time.sleep(0.5)
    return 0


# ---------- 父进程：抓 stderr 拿 ws URL、连上去量 ----------

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    res = Path(argv[argv.index("--resources") + 1] if "--resources" in argv
               else ROOT / "dist" / "Evo" / "_internal" / "PySide6" / "resources")
    if "--pak" in argv:
        print(f"{res / PAK}：{'在' if (res / PAK).is_file() else '不在'}")
        return 0
    if "--child" in argv:
        return child(res)
    if "--child-direct" in argv:
        return direct(Path(os.environ["QTWEBENGINE_RESOURCES_PATH"]))
    if "--direct" in argv:  # 子进程那半（父进程用 subprocess 起它）
        return direct(res)
    if "--edge" in argv:
        return edge_selftest()
    if "--window" in argv:
        return window_checks(res, argv)
    if "--show-login" in argv:
        return show_login(res if "--resources" in argv else None)
    if "--child-window" in argv:
        return child_window(argv[argv.index("--url") + 1] if "--url" in argv else None)

    print(f"资源目录：{res}")
    print(f"  {PAK}：{'在' if (res / PAK).is_file() else '不在'}"
          f"（{((res / PAK).stat().st_size if (res / PAK).is_file() else 0):,} 字节）")
    if "--direct" in argv:
        env = dict(os.environ, QTWEBENGINE_RESOURCES_PATH=str(res),
                   QTWEBENGINE_LIBRARY_PATH=str(res.parent))
        return subprocess.call([sys.executable, str(Path(__file__).resolve()), "--child-direct"
                                if False else "--direct"], env=env, cwd=str(ROOT))
    env = dict(os.environ, QTWEBENGINE_RESOURCES_PATH=str(res),
               QTWEBENGINE_LIBRARY_PATH=str(res.parent),
               QTWEBENGINE_REMOTE_DEBUGGING=str(PORT),
               QTWEBENGINE_CHROMIUM_FLAGS=f"--no-sandbox --disable-gpu --remote-debugging-port={PORT}"
                                          " --remote-allow-origins=*")
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, text=True)
    ws_path = None
    # ⚠ stderr 要后台线程一直排空：QtWebEngineProcess 往 stderr 灌一堆 GPU / GLES 报错，
    # 64 KB 的 PIPE 缓冲一满子进程就写不进去、卡在那儿，父进程的 readline() 也就永远等不到
    # `DevTools listening on` 那行（第 123 轮踩的：握手 10 秒超时）
    seen = []

    def drain():
        for line in proc.stderr:
            seen.append(line)

    threading.Thread(target=drain, daemon=True).start()
    end = time.monotonic() + 60
    while time.monotonic() < end and proc.poll() is None:
        for line in seen:
            if "DevTools listening on" in line:
                ws_path = line.split("ws://", 1)[1].strip()
                break
        if ws_path:
            break
        time.sleep(0.2)
    if ws_path is None:
        print("❌ 60 秒内 stderr 里没有 `DevTools listening on`（QtWebEngineProcess 没起？）")
        proc.kill()
        return 1
    if "--dump" in argv:
        time.sleep(2)
        print("--- stderr 全部：")
        for line in seen[:60]:
            print("  | " + line.rstrip())
    if "--dump" in argv:
        time.sleep(2)
        print("--- stderr 全部：")
        for line in seen[:60]:
            print("  | " + line.rstrip())
    print(f"  {ws_path.split('/devtools/')[0]}devtools/browser/<uuid>（从 stderr 抓的：Qt 没有 HTTP JSON 接口）")

    if "--paths" in argv:  # 试几个 endpoint 路径，看哪个有响应（Qt 的 server 收 GET 就关连接）
        import base64 as _b64
        uuid_path = "/" + ws_path.split("/", 1)[1]
        cands = [uuid_path, "/devtools/page/" + uuid_path.rsplit("/", 1)[-1], "/devtools/page/xxx",
                 "/json/list", "/json", "/", "/devtools/inspector.html?ws=" + uuid_path]
        for path in cands:
            try:
                sk = socket.create_connection(("127.0.0.1", PORT), timeout=4)
                key = _b64.b64encode(os.urandom(16)).decode()
                sk.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\n"
                            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                            f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
                sk.settimeout(4)
                got = b""
                while len(got) < 200:
                    try:
                        chunk = sk.recv(4096)
                    except (socket.timeout, TimeoutError):
                        break
                    if not chunk:
                        break
                    got += chunk
                sk.close()
                print(f"  {path[:56]:58s} → {len(got)} 字节 {got[:70]!r}")
            except OSError as e:
                print(f"  {path[:56]:58s} → <{e}>")
        proc.kill()
        return 0

    # 诊断：握手之前裸连一下 9222，看端口到底听不听
    try:
        probe = socket.create_connection(("127.0.0.1", PORT), timeout=5)
        probe.close()
        print("  裸连 9222 通了")
    except OSError as e:
        print(f"  ❌ 裸连 9222 就不通：{e}（子进程 poll={proc.poll()}）")
    try:
        cdp = CDP("/" + ws_path.split("/", 1)[1])
    except (ConnectionError, OSError) as e:
        print(f"❌ 握手失败：{e}")
        proc.kill()
        return 1
    print("  WebSocket 握手 101 通了")

    msg = cdp.call("Target.getTargets")
    targets = ((msg or {}).get("result", {}) or {}).get("targetInfos") or []
    page = next((t for t in targets if t.get("type") == "page"), None)
    print(f"  target：{[(t.get('type'), (t.get('title') or '')[:24]) for t in targets]}")
    if page is None:
        print("❌ 没有 page 类型的 target")
        proc.kill()
        cdp.close()
        return 1

    attached = cdp.call("Target.attachToTarget", targetId=page["targetId"], flatten=True)
    session = ((attached or {}).get("result", {}) or {}).get("sessionId")
    if not session:
        print(f"❌ attach 不上：{json.dumps(attached)[:200]}")
        proc.kill()
        cdp.close()
        return 1
    cdp.call("Runtime.enable", session=session)
    cdp.call("Page.enable", session=session)
    print(f"  attach 上了（sessionId {session[:16]}…）")

    print(f"  探针页：title={_eval(cdp, session, 'document.title')!r}"
          f"  body 里 {_eval(cdp, session, 'document.querySelectorAll(String.fromCharCode(42)).length')} 个元素")

    msg = cdp.call("Page.navigate", session=session, url="devtools://devtools/bundled/inspector.html")
    err = ((msg or {}).get("result", {}) or {}).get("errorText")
    print(f"  Page.navigate → {err or '没报错'}")
    time.sleep(5)
    cdp.call("Runtime.enable", session=session)

    title = _eval(cdp, session, "document.title")
    nodes = _eval(cdp, session, "document.querySelectorAll(String.fromCharCode(42)).length")
    mono = _eval(cdp, session, "document.querySelectorAll('.monospace').length")
    href = _eval(cdp, session, "location.href")
    body = _eval(cdp, session, "document.body ? document.body.innerHTML.length : -1")
    print(f"  devtools 那页：href={href!r}")
    print(f"    title={title!r}  节点 {nodes} 个  .monospace {mono} 个  body.innerHTML {body} 字节")
    ok = bool(nodes) and nodes > 50
    if ok:
        print(f"✅ devtools 前端加载出来了（标题 {title!r}、.monospace {mono} 个、节点 {nodes} 个）"
              f" —— 资源链真的在读 {PAK}")
    else:
        print(f"❌ 拿不到前端（节点 {nodes} 个、body {body} 字节）"
              f" —— {PAK} 剪掉的代价就是 F12 打不开")
    proc.kill()
    cdp.close()
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())