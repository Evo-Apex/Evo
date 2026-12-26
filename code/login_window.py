"""平台登录窗口里不用窗口的那几步（阶段 5 第 45 轮起；窗口那一半在 code/qt_login.py）。

原来这文件自己开 WebView2 的小窗口（2026-11-21 用户定的，照 PureLive）。壳换成 Qt 以后窗口那一半搬到
qt_login.py 的 LoginDialog（PySide6-WebEngine 的 QWebEngineView），这里只剩配置、地址和 Cookie 那几步 ——
tests/test_douyu_login.py 用的就是这几步。

看直播页点"登录斗鱼看原画"时打开：
1. 开一个小窗口，打开平台官方的登录页（地址写在 config/watch.json 的 login_page，只认 https 的；页面给的地址不听）。
   账号、密码、验证码都是玩家在平台自己的网页上填的，Evo 不碰
2. 每秒看一次这个平台几个地址（login_domains）下的 Cookie：出现了表示"登录好了"的那几个（login_signals）之一，
   就把这些 Cookie 交给 Evo 的后台存起来（POST 面板的 /esports/login/<平台>/save，只发给本机的面板、带着面板的口令），
   **再把浏览器里的这些 Cookie 删掉**（登录凭证只留后台加密存的那一份，见 douyu_login.py），然后关掉小窗口
3. 玩家自己关了小窗口：什么都不存

登录凭证不经过页面里的脚本（页面只知道"登录好了没有"），不写进日志。
"""

import json
import threading
import urllib.parse
import urllib.request


from paths import CONFIG_DIR

PLATFORMS = json.loads((CONFIG_DIR / "watch.json").read_text(encoding="utf-8"))["platforms"]
SIZE = (460, 780)       # 小窗口的大小（斗鱼的登录页是手机版的）
SETTLE = 1.5            # 秒：看到登录好了以后再等一下，让平台把剩下的 Cookie 写完（qt_login 用）
POLL = 1.0              # 秒：多久看一次
BLANK = "<!doctype html><meta charset='utf-8'><body style='margin:0;background:#0D0F13'></body>"
_open = {}              # 平台 → 开着的登录窗口（一个平台一次只开一个）
_lock = threading.Lock()


def config(platform):
    """这个平台登录要的几项；没有官方登录页（或者写得不对）返回 None。"""
    found = PLATFORMS.get(platform)
    if not isinstance(found, dict):
        return None
    page, domains, signals = found.get("login_page"), found.get("login_domains"), found.get("login_signals")
    if (not isinstance(page, str) or not page.startswith("https://") or not isinstance(domains, list) or not domains
            or not all(isinstance(d, str) and d.startswith("https://") for d in domains)
            or not isinstance(signals, list) or not signals):
        return None
    return {"name": str(found.get("name") or platform), "page": page, "domains": domains,
            "signals": {str(s) for s in signals}, "user_agent": str(found.get("user_agent") or "")}


def save_url(panel_url, platform):
    """后台收登录凭证的地址：只能是本机的面板（http://127.0.0.1:端口）；不是返回 None。"""
    parts = urllib.parse.urlsplit(str(panel_url or ""))
    if parts.scheme != "http" or parts.hostname != "127.0.0.1" or not parts.port:
        return None
    return f"http://127.0.0.1:{parts.port}/esports/login/{urllib.parse.quote(platform, safe='')}/save"


def signed_in(cookies, signals):
    """这些 Cookie（[(名字, 值, ...)]）里有没有表示"登录好了"的。"""
    return any(name in signals and value for name, value, *_ in cookies)


def cookie_text(cookies):
    """[(名字, 值, ...)] → "名字=值; 名字=值"（同名的留后面的；空的不要）。"""
    merged = {}
    for name, value, *_ in cookies:
        if name and value:
            merged[name] = value
    return "; ".join(f"{name}={value}" for name, value in merged.items())


def post(url, token, cookie):
    """把登录凭证交给本机的面板。返回它存下了没有。"""
    data = urllib.parse.urlencode({"token": token, "cookie": cookie}).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=10) as response:
            return bool(json.loads(response.read(100_000).decode("utf-8")).get("ok"))
    except (OSError, ValueError):
        return False
