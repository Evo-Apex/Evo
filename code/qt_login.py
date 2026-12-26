# -*- coding: utf-8 -*-
"""平台登录窗口（阶段 5 第 45 轮）：看直播页点「登录斗鱼看原画」时开的小窗口。

`code/login_window.py` 那 208 行的 Qt 版。**摘壳的最后一块** —— 它是仓库里最后一个 `import webview` 的用户，
它走了以后 `requirements.txt` 的 `pywebview==6.2.1` 和 `pythonnet==3.2.1` 一起摘。

为什么非要一个真浏览器（2026-11-21 用户定的，照 PureLive）：账号、密码、验证码都是玩家在平台自己的网页上填的，
Evo 不碰；Evo 只看这个平台几个地址（`login_domains`）下有没有出现「登录好了」的那几个 Cookie（`login_signals`），
出现了就把它们交给后台存起来（`douyu_login.py` 加密存那份），**再把浏览器里的删掉**，然后关窗口。

三条路都想过，只有 WebEngine 那条是干净的：
- **`PySide6-WebEngine`（用这条）**：`QWebEngineView` 加 `QWebEngineProfile` 的 cookie store，
  `login_window._watch` 那套逻辑照搬。解包约 90 MB，`evo.spec` 的 PySide6 钩子只带用得着的模块，
  打进 `_internal` 约 20–30 MB
- 系统默认浏览器 + 读 Edge 的 Cookie 库：0 体积，但 2024 年以后 Edge 的 Cookie 是 App-Bound Encryption
  加 DPAPI 套着，Python 解不开 → 死
- 斗鱼改成扫码：`bili_login.py` 那种扫码接口斗鱼没有 → 死

单独试：python tests/test_qt_login.py
"""
from __future__ import annotations

import re
import urllib.parse

# ---------- 常量（login_window.py 26–31）----------
SIZE = (460, 780)  # 小窗口的大小（斗鱼的登录页是手机版的）
MIN_SIZE = (360, 560)
SETTLE = 1.5  # 秒：看到登录好了以后再等一下，让平台把剩下的 Cookie 写完
POLL = 1.0  # 秒：多久看一次
BLANK = "<!doctype html><meta charset='utf-8'><body style='margin:0;background:#0D0F13'></body>"
BROWSER_READY_SECONDS = 10  # 等窗口里的浏览器准备好，最多 10 秒
BROWSER_TICK = 0.1  # 秒：多久问一次「浏览器好了没有」
SHOW_TIMEOUT = 10  # 秒：等窗口真的显示出来
POST_TIMEOUT = 10  # 秒：交给后台那一下
COOKIE_TIMEOUT = 5  # 秒：问一次 Cookie 最多等这么久
COOKIE_BYTES = 100_000  # 后台回包最多读这么多
DASH = "—"

TITLE_TEMPLATE = "登录{name} · Evo"
BTN_TEXT = "登录{name}看原画"
BTN_LOGIN = "登录斗鱼看原画"
HINT_TEXT = "在弹出的窗口里登录{name}，登录好了这里自动关。原画清晰度要登录了才有。"
HINT_OK = "{name}登录好了"
HINT_FAIL = "没存上：面板没收下凭证，再试一次。"
HINT_CLOSED = "登录窗口关了，什么都没存。"
HINT_NOCFG = "{name}没有官方登录页，去网页上看吧。"
STATE_IDLE = "idle"
STATE_OPEN = "open"
STATE_DONE = "done"
STATE_FAILED = "failed"
STATE_NOCFG = "nocfg"

HTTPS = "https://"
LOCAL = "127.0.0.1"
SAVE_PATH = "/esports/login/{platform}/save"
SIGNAL_RE = re.compile(r"^[A-Za-z0-9_\-]+$")

__all__ = [
    "SIZE", "MIN_SIZE", "SETTLE", "POLL", "BLANK", "BROWSER_READY_SECONDS", "BROWSER_TICK", "SHOW_TIMEOUT",
    "POST_TIMEOUT", "COOKIE_TIMEOUT", "COOKIE_BYTES", "DASH", "TITLE_TEMPLATE", "BTN_TEXT", "BTN_LOGIN",
    "HINT_TEXT", "HINT_OK", "HINT_FAIL", "HINT_CLOSED", "HINT_NOCFG", "STATE_IDLE", "STATE_OPEN", "STATE_DONE",
    "STATE_FAILED", "STATE_NOCFG", "HTTPS", "LOCAL", "SAVE_PATH", "SIGNAL_RE", "window_title", "login_button",
    "hint_text", "login_config", "save_url", "signed_in", "cookie_text", "cookie_names", "signal_found",
    "state_after", "openable", "watch_plan", "poll_once", "delete_plan", "attach_login", "open_login", "close_login",
]


# ---------- 文案（看直播页那个按钮和那行提示）----------
def window_title(name):
    """小窗口的标题（模板那句 `登录{name} · Evo`）。"""
    return TITLE_TEMPLATE.format(name=name)


def login_button(name):
    """看直播页那个按钮（配置里给了 `login_button` 就用它，没有就照名字拼）。"""
    return BTN_TEXT.format(name=name) if name else BTN_LOGIN


def hint_text(state, name="", detail=""):
    """播放器上面那一行提示（模板 1583–1601 那个 renderLogin 的四种）。"""
    if state == STATE_DONE:
        return HINT_OK.format(name=name)
    if state == STATE_FAILED:
        return detail or HINT_FAIL
    if state == STATE_NOCFG:
        return HINT_NOCFG.format(name=name)
    return HINT_TEXT.format(name=name)


# ---------- 纯逻辑（照搬 login_window.py 35–78，Qt 那边和测试都用它）----------
def login_config(found, platform):
    """这个平台登录要的几项；没有官方登录页（或者写得不对）返回 None。

    `found` 是 `config/watch.json` 的 `platforms` 那一段。三项都要对：
    `login_page` 是 https 的字符串、`login_domains` 是非空的全 https 列表、`login_signals` 是非空列表。
    """
    one = (found or {}).get(str(platform))
    if not isinstance(one, dict):
        return None
    page, domains, signals = one.get("login_page"), one.get("login_domains"), one.get("login_signals")
    if not isinstance(page, str) or not page.startswith(HTTPS):
        return None
    if not isinstance(domains, list) or not domains:
        return None
    if not all(isinstance(d, str) and d.startswith(HTTPS) for d in domains):
        return None
    if not isinstance(signals, list) or not signals:
        return None
    return {"name": str(one.get("name") or platform), "page": page, "domains": list(domains),
            "signals": {str(s) for s in signals}, "user_agent": str(one.get("user_agent") or "")}


def save_url(panel_url, platform):
    """后台收登录凭证的地址：只能是本机的面板（http://127.0.0.1:端口）；不是返回 None。

    凭证只发给本机那一下，别的地方（页面里的脚本、日志）都不经手。
    """
    parts = urllib.parse.urlsplit(str(panel_url or ""))
    if parts.scheme != "http" or parts.hostname != LOCAL or not parts.port:
        return None
    return f"http://{LOCAL}:{parts.port}" + SAVE_PATH.format(platform=urllib.parse.quote(str(platform), safe=""))


def signed_in(cookies, signals):
    """这些 Cookie（[(名字, 值, ...)]）里有没有表示「登录好了」的：名字在 signals 里、值非空。"""
    return any(name in signals and value for name, value, *_ in (cookies or []))


def cookie_text(cookies):
    """[(名字, 值, ...)] → `"名字=值; 名字=值"`（同名的留后面的；空的不要）。"""
    merged = {}
    for name, value, *_ in (cookies or []):
        if name and value:
            merged[name] = value
    return "; ".join(f"{name}={value}" for name, value in merged.items())


def cookie_names(cookies):
    """这些 Cookie 的名字（挑出来给日志看，不带值）。"""
    return [name for name, value, *_ in (cookies or []) if name and value]


def signal_found(cookies, signals):
    """命中的那几个信号的名字（模板 167 只判有没有；这里回名字方便日志）。"""
    return [name for name, value, *_ in (cookies or []) if name in (signals or ()) and value]


# ---------- 轮询那套的算法（Qt 那一半照这个走，测试不碰窗口）----------
def watch_plan(cfg, url, token):
    """登录窗口那套的三步：开 → 等浏览器 → 每秒轮。返回给 Qt 那边的那张表。"""
    return {"title": window_title(cfg["name"]), "page": cfg["page"], "url": url, "token": str(token),
            "domains": list(cfg["domains"]), "signals": set(cfg["signals"]), "user_agent": cfg["user_agent"],
            "size": SIZE, "min": MIN_SIZE, "poll": POLL, "settle": SETTLE}


def openable(cfg, url, token, already=None):
    """开了没有（模板 186 那个 open_login 的前半）：平台没登录页、面板不是本机的、没口令 → 不开。"""
    if not cfg or not url or not token:
        return {"ok": False, "why": STATE_NOCFG if not cfg else ("nourl" if not url else "notoken")}
    return {"ok": True, "raise": bool(already), "why": ""}


def poll_once(cookies, signals, closed):
    """看一次（模板 167 那个 `if not signed_in(...): continue`）。"""
    if closed:
        return False
    return signed_in(cookies, signals)


def delete_plan(cookies):
    """要从浏览器里删掉哪些（模板 169–172）：全部那些地址下的 Cookie 都删。"""
    return [(name, value) for name, value, *_ in (cookies or []) if name and value]


def state_after(saved, cfg=None):
    """后台收下了没有 → 下一个状态。"""
    return STATE_DONE if saved else STATE_FAILED


def attach_login(page, dialog=None):
    """把登录那一套挂到某一页上（qt_esports_watch 或者别的容器里调）。"""
    return {"dialog": dialog, "page": page, "open": {}, "state": STATE_IDLE}


# ==================== Qt 那一半 ====================
from PySide6.QtCore import QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout  # noqa: E402


class LoginDialog(QDialog):
    """那个小窗口（模板 login_window.py 186 那个 open_login 的 Qt 版）。

    **独立的一个内存 profile**（`persistentName=None`）：斗鱼的登录页会往几个域下写 Cookie，
    `QWebEngineCookieStore` 只有 `cookieAdded` / `cookieRemoved` 两个信号、没有「列出全部」的 API，
    所以登录过程中把加进来的都收着，按 `login_signals` 找命中的那几个；存完以后 `clearAllCookies()` 清掉 ——
    清的是这个窗口自己的 profile，不动玩家面板那个主 profile。
    """

    asked_close = Signal(str)
    asked_done = Signal(str)

    def __init__(self, cfg, url, token, parent=None, saver=None):
        super().__init__(parent)
        self.cfg = cfg
        # `saver` = 交凭证那一步（壳里那一档：没有面板可以 POST，直接 `douyu_login.save`）
        self._saver = saver
        self.plan = watch_plan(cfg, url, token)
        self.state = STATE_OPEN
        self.found = []  # 收着的 Cookie：[(名字, 值)]
        self._profile = None
        self._view = None
        self.setObjectName("evoLoginDialog")
        self.setWindowTitle(window_title(cfg["name"]))
        self.resize(*SIZE)
        self.setMinimumSize(*MIN_SIZE)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.tip = QLabel(HINT_TEXT.format(name=cfg["name"]))
        self.tip.setObjectName("evoLoginTip")
        self.tip.setWordWrap(True)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 6)
        self.title = QLabel(window_title(cfg["name"]))
        self.title.setObjectName("evoLoginTitle")
        self.cancel = QPushButton("自己登录（不存凭证）")
        self.cancel.setObjectName("evoLoginCancel")
        self.cancel.clicked.connect(lambda: self.cancelled())
        bar.addWidget(self.title)
        bar.addStretch(1)
        bar.addWidget(self.cancel)
        col.addWidget(self.tip)
        col.addLayout(bar)
        self._build_view(col)
        self._timer = QTimer(self)
        self._timer.setInterval(int(POLL * 1000))
        self._timer.timeout.connect(self._on_poll)

    def _build_view(self, col):
        """页面上那个浏览器。没装 PySide6-WebEngine 时退化成一句提示（第 45 轮的账写在文件头）。"""
        try:
            # ⚠ `QWebEngineUrlRequestInterceptor` 这一趟**只探「WebEngine 装没装」**（ruff 报 F401
            # 是因为函数体里没真用它）—— 第 124 轮 F401 全量清那趟 185 个自动修里唯一没修的那个，
            # 加 `noqa` 留着：删了那三个名字就只剩前两个，探测的还是同一件事，但下一趟 ruff
            # 会连 `QWebEnginePage` / `QWebEngineProfile` 一起盯上（那两个真在用）
            from PySide6.QtWebEngineCore import (  # noqa: F401
                QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor)
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except ImportError:
            self.tip.setText(HINT_NOCFG.format(name=self.cfg["name"]))
            self.state = STATE_NOCFG
            return self
        self._profile = QWebEngineProfile(self)  # 不给 persistentName = 只放内存、不落盘
        store = self._profile.cookieStore()
        store.cookieAdded.connect(self._on_cookie)
        view = QWebEngineView(self)
        # ⚠ **PySide6 没有 `QWebEngineView.setProfile()`**（C++ 那边有、`dir()` 里查不到，
        # 只有 `setPage` / `page` / `forPage` / `setPageAction` 那几个）。原来写的是
        # `view.setProfile(self._profile)` → `AttributeError: 'QWebEngineView' object has
        # no attribute 'setProfile'`。**这一支一直没人量过**：`PySide6-WebEngine` 是
        # requirements.txt 里注释掉的那个可选包，没装的时候 `except ImportError` 直接退化成
        # 一句提示，测试走的是那一支 —— 装上了才第一次跑到这一行（第 96 轮 2026-12-22）。
        # profile 挂在 **page** 上（cookie store 是 profile 的，page 才持有它）
        page = QWebEnginePage(self._profile, view)
        view.setPage(page)
        page.setHtml(BLANK)
        view.urlChanged.connect(lambda _url: self._on_load())
        self._view = view
        col.addWidget(view, 1)
        return self

    # ---------- Cookie ----------
    def _hosts(self):
        """配置里那几个地址的**主机名**（`https://www.douyu.com` → `www.douyu.com`）。

        要拿主机名比：Cookie 的 `domain` 是不带 scheme、带前导点的（`.www.douyu.com`），
        拿整条 URL 去比一个都命中不了（陷阱 78）。
        """
        if not hasattr(self, "_host_cache"):
            self._host_cache = []
            for one in self.plan["domains"]:
                host = urllib.parse.urlsplit(str(one)).hostname
                self._host_cache.append(str(host or "").lower())
        return self._host_cache

    def _on_cookie(self, cookie):
        """浏览器往任何域下加了个 Cookie（模板 167 那个轮询的信号版）。"""
        name = str(getattr(cookie, "name", "") or "")
        value = str(getattr(cookie, "value", "") or "")
        domain = str(getattr(cookie, "domain", "") or "").lstrip(".").lower()
        if not name or not value:
            return
        if self.plan["domains"] and not any(one == domain or one.endswith("." + domain)
                                            for one in self._hosts()):
            return
        if (name, value) not in self.found:
            self.found.append((name, value))
        if signed_in(self.found, self.plan["signals"]):
            self._settle()
        return self

    def _on_load(self):
        """页面换了一次地址：浏览器准备好了（模板 158 那个 _browser_ready）。"""
        if self._view is not None and self.state == STATE_OPEN:
            self._view.setHtml("")  # 第二次进来别再画那张白底
        return self

    def _settle(self):
        """看到登录好了：再等一下让平台把剩下的 Cookie 写完（模板 169 那个 SETTLE）。"""
        self._timer.stop()
        QTimer.singleShot(int(SETTLE * 1000), self._hand_over)
        return self

    def _hand_over(self):
        """交给后台，清掉浏览器里那份，关窗口（模板 170–173）。"""
        #: ⚠ 第 148 轮（PR #297 评审）：`post` 住在 `login_window.py:71`——原来写成
        #: `from qt_login import post` 从自己导入一个不存在的名字，走 POST 那一支
        #: （网页档、没给 saver）当场 ImportError
        from login_window import post

        cookies = [(name, value) for name, value in self.found]
        text = cookie_text(cookies)
        # 两条路：网页那一档 POST 面板的 `/esports/login/<平台>/save`；壳里那一档没有
        # Flask 面板可以 POST，`saver` 就是 `douyu_login.save` 本身
        saved = self._saver(text) if self._saver is not None else post(self.plan["url"], self.plan["token"], text)
        self._clear_cookies()
        self.state = state_after(saved)
        self.tip.setText(HINT_OK.format(name=self.cfg["name"]) if saved else HINT_FAIL)
        self.asked_done.emit(self.state)
        self.close()
        return self

    def _clear_cookies(self):
        """清掉这个窗口那个 profile 的全部 Cookie（凭证只留后台加密那一份）。"""
        if self._profile is not None:
            try:
                self._profile.cookieStore().clearAllCookies()
            except (AttributeError, RuntimeError):
                pass
        return self

    def _on_poll(self):
        """每秒看一次（模板 166 那个 while）。信号版基本用不上，留着兜底。"""
        if not self.found:
            return False
        if signed_in(self.found, self.plan["signals"]):
            self._settle()
        return self

    # ---------- 开、关 ----------
    def start(self):
        """打开（模板 165 那个 window.load_url）：Evo 的 UA 里有 EvoApp，平台的登录页不认识 → 用配置里那个。"""
        if self._view is not None:
            if self.plan["user_agent"]:
                try:
                    self._view.page().setUserAgent(self.plan["user_agent"])
                except (AttributeError, RuntimeError):
                    pass
            self._view.setUrl(self.plan["page"])
            self._timer.start()
        self.show()
        return self

    def cancelled(self):
        """玩家自己关了：什么都不存（模板 10）。"""
        self._timer.stop()
        self._clear_cookies()
        self.state = STATE_IDLE
        self.asked_close.emit(self.state)
        return self

    def closeEvent(self, event):
        if self.state == STATE_OPEN:
            self.cancelled()
        return super().closeEvent(event)

    def cookies(self):
        return list(self.found)

    def apply_theme(self):
        return self


_OPEN = {}


def open_login(parent, platform, token, cfg=None, saver=None):
    """开这个平台的登录窗口（模板 186 那个 open_login）。

    `cfg` 不给就从 `config/watch.json` 的 `platforms` 里找。已经开着就把它调到前面。
    返回开了没有（平台没有官方登录页、面板不是本机的、没口令：不开）。

    `saver`：交凭证那一步。网页那一档是 POST 面板（要 `parent.url` 那个本机地址 + 口令）；
    **壳里那一档**没有面板可以 POST，`saver` 直接是 `douyu_login.save`，
    这时候 `url` 空着也算数（第 83 轮：`open_login` 全仓库没有调用方，
    `save_url(parent.url, …)` 在壳里永远 None）。"""
    from login_window import PLATFORMS

    got = login_config(cfg if cfg is not None else PLATFORMS, platform)
    from login_window import save_url as _save_url

    url = _save_url(getattr(parent, "url", "") or "", platform)
    if not got or (not url and saver is None):
        return {"ok": False, "why": STATE_NOCFG}
    already = _OPEN.get(str(platform))
    if already is not None:
        #: ⚠ 第 148 轮（PR #297 评审）：右上角 X 关掉的那个不走 `close_login`，
        #: `destroyed` 也不会发——缓存里躺着一个**看不见的**弹窗，再开命中它
        #: `raise_()` 一下返回 ok，屏幕上什么都没有。看不见就当没开过，重新建
        try:
            visible = already.isVisible()
        except RuntimeError:
            visible = False
        if visible:
            already.raise_()
            already.activateWindow()
            return {"ok": True, "raise": True, "why": ""}
        _OPEN.pop(str(platform), None)
    box = LoginDialog(got, url, str(token), parent, saver=saver)
    _OPEN[str(platform)] = box
    box.destroyed.connect(lambda *_a, key=str(platform): _OPEN.pop(key, None))
    box.start()
    return {"ok": True, "raise": False, "why": ""}


def close_login(platform):
    """关掉那个平台的登录窗口（测试和托盘用）。"""
    box = _OPEN.pop(str(platform), None)
    if box is None:
        return False
    try:
        box.cancelled()
        box.close()
    except RuntimeError:
        pass
    return True


def open_login_of(platform):
    return close_login(platform)