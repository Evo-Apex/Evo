"""联网出错时写清原因，和备用线路的入口：连 evotracker.cn 都经 urlopen（连不上改走香港备用线路，2026-12-04）、公开文件再加国内备用线路（2026-11-19 用户决定加；起因见 docs/底座.md"有的国内网络连不上 evotracker.cn"）。

1. 出错的原因写清楚：一句短的中文，分得清是连接被重置、超时、查不到地址、证书不对，还是服务器回了错误代码。
   以前只写"网络不通，或者服务器暂时不可用"，查玩家日志时看不出是哪种。检查新版本、公告、匿名统计、地图轮换、
   全体玩家、赛事数据都用它：describe(e) → "连接被重置"；labeled(url, e) → "dl.evotracker.cn：连接被重置"
2. 国内备用线路的入口：有的国内网络按域名拦了 evotracker.cn，公告、赛程、地图轮换、全体玩家都取不到。
   get(name, primary, official) 先照旧连 evotracker.cn，连不上再经派圈助手的云环境取同一个文件（cloud_relay.py）。
   打包时去掉了 cloud_relay.py（tools/evo.spec 的 WITH_CLOUD），就只连 evotracker.cn，别的照旧。
   official 是 False（测试、预览把地址换成了别的）时也只连那个地址，绝不走备用线路

3. 香港备用线路（2026-12-03 用户定的，12-04 做的；见 docs/底座.md「香港备用线路」，服务器那边 server/relay/）：
   Evo 所有连 evotracker.cn 的地方都用 urlopen(request, timeout) 代替 urllib.request.urlopen。先直连（第一次"连上 + 握手"
   最多等 CONNECT_TIMEOUT 秒，传东西照旧按原来的时间）；连不上（重置、超时、查不到地址、证书不对、5xx）就把同一个请求换成
   香港的地址（HK_HOSTS，*.cnevo.cn）再发一次，通了就在设置 hk_prefer_until 里记 HK_PREFER_SECONDS（30 分钟，托盘、窗口
   两个进程都看得到）：这段时间先走香港，香港不通再直连，直连通了就不再记（多半换了网络）。服务器回的 4xx（验证码不对、登录
   失效……）照原样抛，不换线路（换了也一样）。远程开关（公告文件里的 hk_first，notice_check 读到后用 set_remote 存下）打开时
   一直先走香港。只换 HK_HOSTS 里的正式地址，dl 上只换 HK_PATHS 里那几个小文件（安装包、补丁包不走香港，用户定的）；
   测试、预览换了地址的照常只连那个地址。走过香港、又不走了都在日志里写一行（logger "evo"）。
   以后新加连 evotracker.cn 的功能也要用它，并在 server/relay/Caddyfile 加上对应的子域名（AGENTS.md 的规矩）

primary() 的规矩：从 evotracker.cn 取，返回内容（bytes）；连不上（重置、超时、查不到地址、证书不对、服务器 5xx）
抛 Unreachable，原因用 labeled() 写好；服务器回的 4xx、格式不对这些照原样抛（换条线路也一样，不走备用）。
get() 返回 (内容, 从哪取的：DIRECT / RELAY, 内容有多旧：秒，直连是 0)；两条线路都不行抛 Unreachable，说的是两边各自的原因。
primary() 里用 urlopen 时，"直连"已经包括了香港：顺序是 直连 → 香港 → 派圈助手的国内备用线路（最后一道）。
"""

import errno
import http.client
import logging
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urljoin, urlparse, urlunparse

import app_settings

DIRECT, RELAY = "direct", "relay"
COS_SUFFIX = ".myqcloud.com"

# evotracker.cn 上的服务器 → 香港服务器上转发它的子域名（和 server/relay/Caddyfile 对应，新功能两边都要加）
HK_HOSTS = {
    "account.evotracker.cn": "account.cnevo.cn",
    "pool.evotracker.cn": "pool.cnevo.cn",
    "community.evotracker.cn": "community.cnevo.cn",
    "stats.evotracker.cn": "stats.cnevo.cn",
    "dl.evotracker.cn": "dl.cnevo.cn",
}
# 这些服务器上只有这几个地址走香港（以 / 结尾的是前缀）：公告、检查更新、赛程、收支公示、队徽、赞助位（清单和图片，
# 2026-12-03，promo_data.py）；安装包、补丁包不走
HK_PATHS = {
    "dl.evotracker.cn": ("/notice.json", "/latest.json", "/esports.json", "/esports_test.json", "/finance.json",
                         "/esports/logos/", "/promo/", "/webview2/manifest.json"),
}
HK_PREFER_KEY = "hk_prefer_until"
HK_REMOTE_KEY = "hk_first"
HK_PREFER_SECONDS = 30 * 60  # 走过一次香港，这么久以内先走香港（用户定的，和派圈那条一样）
CONNECT_TIMEOUT = 5  # 秒：第一次直连"连上 + 握手"最多等这么久（用户定的；原来有的地方要等 15 秒）
IPV4_PREFER_SECONDS = 30 * 60

log = logging.getLogger("evo")
_state_lock = threading.Lock()
_ipv4_prefer: dict[str, float] = {}  # 此处有意为之 仅在纯内存字典按主机缓存 IPv4 偏好 不落盘 app_settings


class Unreachable(urllib.error.URLError):
    """连不上（说的是原因，已经带了地址）。是 URLError（也就是 OSError），原来接 OSError、URLError 的地方照样接得住。"""

    def __init__(self, text):
        super().__init__(text)

    def __str__(self):
        return str(self.reason)


def describe(e):
    """把联网时的异常说成一句短的中文。认不出的就用异常自己的话（最多 80 个字）。"""
    if isinstance(e, Unreachable):
        return str(e)
    if isinstance(e, urllib.error.HTTPError):
        return f"服务器回了 HTTP {e.code}"
    if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException):
        return describe(e.reason)
    if isinstance(e, ssl.SSLCertVerificationError):
        return f"证书不对（{e.verify_message or e.reason or e}）"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "超时"
    if isinstance(e, ConnectionResetError):
        return "连接被重置"
    if isinstance(e, ConnectionAbortedError):
        return "连接被中止"
    if isinstance(e, ConnectionRefusedError):
        return "连接被拒绝"
    if isinstance(e, socket.gaierror):
        return "查不到服务器的地址（DNS）"
    if isinstance(e, ssl.SSLError):
        return "加密连接出错" + (f"（{e.reason}）" if getattr(e, "reason", None) else "")
    text = str(getattr(e, "reason", None) or e).strip()
    if "timed out" in text:
        return "超时"
    return text[:80] or type(e).__name__


def host_label(url):
    """地址的简称：COS 的存储桶写"COS"，别的写主机名。"""
    host = urlparse(url).hostname or url
    return "COS" if host.endswith(COS_SUFFIX) else host


def labeled(url, e):
    if isinstance(e, Unreachable):  # 已经带了地址（比如直连、香港两边的原因）
        return str(e)
    return f"{host_label(url)}：{describe(e)}"


def unreachable(url, e):
    """primary() 里用：这个错误算不算"连不上"。是就返回 Unreachable（带上地址和原因），不是（4xx）返回 None。"""
    if isinstance(e, urllib.error.HTTPError) and e.code < 500:
        return None
    return Unreachable(labeled(url, e))


def gunzip_capped(data, limit):
    """有界流式解压 gzip（兼容拼接多段成员）；超限或流不完整抛 ValueError。"""
    if limit < 0:
        raise ValueError("limit 不能为负")
    chunks, total, remaining = [], 0, data
    while remaining:
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        room = limit - total + 1
        chunk = decompressor.decompress(remaining, room)
        if len(chunk) > limit - total or decompressor.unconsumed_tail:
            raise ValueError("gzip 解压后太大")
        if chunk:
            total += len(chunk)
            chunks.append(chunk)
        tail = decompressor.flush()
        if len(tail) > limit - total:
            raise ValueError("gzip 解压后太大")
        if tail:
            total += len(tail)
            chunks.append(tail)
        if not decompressor.eof:
            raise ValueError("gzip 不完整")
        remaining = decompressor.unused_data
    return chunks[0] if len(chunks) == 1 else b"".join(chunks)


def read_capped(response, limit, chunk_size=65536):
    """按块读取 HTTP 响应体并在 gzip 场景边读边解压；压缩态或解压态超限立即抛 ValueError。"""
    if limit < 0:
        raise ValueError("limit 不能为负")
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    headers = getattr(response, "headers", None)
    encoding = (headers.get("Content-Encoding") or "").strip().lower() if headers else ""
    gzipped = encoding == "gzip"
    chunks = []
    raw_total = 0
    out_total = 0
    decompressor = None
    while True:
        # 有意为每次至多读剩余上限加 1 字节 避免小上限场景多读网络数据
        to_read = min(chunk_size, limit - raw_total + 1)
        part = response.read(to_read)
        if not part:
            break
        raw_total += len(part)
        if raw_total > limit:
            raise ValueError("响应体太大")
        if not gzipped:
            chunks.append(part)
            continue
        pending = part
        while pending:
            if decompressor is None:
                decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
            room = limit - out_total + 1
            out = decompressor.decompress(pending, room)
            if len(out) > limit - out_total or decompressor.unconsumed_tail:
                raise ValueError("gzip 解压后太大")
            if out:
                out_total += len(out)
                chunks.append(out)
            if decompressor.eof:
                tail = decompressor.flush()
                if len(tail) > limit - out_total:
                    raise ValueError("gzip 解压后太大")
                if tail:
                    out_total += len(tail)
                    chunks.append(tail)
                pending = decompressor.unused_data
                decompressor = None
            else:
                pending = b""
    if decompressor is not None:
        tail = decompressor.flush()
        if len(tail) > limit - out_total:
            raise ValueError("gzip 解压后太大")
        if tail:
            out_total += len(tail)
            chunks.append(tail)
        if not decompressor.eof:
            raise ValueError("gzip 不完整")
    return chunks[0] if len(chunks) == 1 else b"".join(chunks)


def _relay():
    try:
        import cloud_relay  # 只在开发者电脑上（国内备用线路），GitHub 上没有
    except ImportError:
        return None
    return cloud_relay


def get(name, primary, official=True):
    """取一个公开文件（name：notice / esports / maps / summary / predator）。见文件开头。"""
    relay = _relay() if official else None
    if relay is None:
        return primary(), DIRECT, 0
    return relay.get(name, primary)


# ---------- 香港备用线路（见文件开头第 3 条）----------

def hk_url(url):
    """这个地址在香港备用线路上的地址；不走香港的（不是正式地址、dl 上的安装包……）返回 None。"""
    try:
        parts = urlparse(url)
    except ValueError:
        return None
    backup = HK_HOSTS.get(parts.netloc)
    if backup is None:
        return None
    paths = HK_PATHS.get(parts.netloc)
    if paths is not None and not any(parts.path == p or (p.endswith("/") and parts.path.startswith(p)) for p in paths):
        return None
    return urlunparse(parts._replace(netloc=backup))


def _remembered():
    until = app_settings.get(HK_PREFER_KEY)
    now = time.time()
    return isinstance(until, (int, float)) and now < until <= now + HK_PREFER_SECONDS


def remote_on():
    """远程开关（公告文件里的 hk_first）开着没有。"""
    return app_settings.get(HK_REMOTE_KEY) is True


def prefer_hk():
    """现在先走香港吗：最近直连不通走过香港，或者远程开关开着。"""
    return remote_on() or _remembered()


def set_remote(on):
    """notice_check 读到公告文件以后调：hk_first 是 true 就打开远程开关，否则关上。变了才写设置、写日志。"""
    on = on is True
    with _state_lock:
        if remote_on() == on:
            return
        try:
            app_settings.set_value(HK_REMOTE_KEY, on)
        except OSError:
            return
    log.info("联网：开发者%s了远程开关，%s", "打开" if on else "关上", "先走香港备用线路（cnevo.cn）" if on else "照常先直连 evotracker.cn")


def _mark(reason, backup):
    with _state_lock:
        was = _remembered()
        try:
            app_settings.set_value(HK_PREFER_KEY, time.time() + HK_PREFER_SECONDS)
        except OSError:
            return
    if not was:
        log.info("联网：%s，改走香港备用线路（%s）；%d 分钟内先走香港", reason, urlparse(backup).hostname,
                 HK_PREFER_SECONDS // 60)


def _clear(reason):
    with _state_lock:
        if not _remembered():
            return
        try:
            app_settings.set_value(HK_PREFER_KEY, None)
        except OSError:
            return
    log.info("联网：%s，又能直连 evotracker.cn 了，照常先直连", reason)


class RedirectBlocked(urllib.error.URLError):
    """重定向目标未通过白名单校验，直接中止且不切备用线路重试。"""


def _is_unreachable(e):
    """这个错误算不算"连不上"（换条线路可能就好）：4xx 与被拦的重定向不算。"""
    if isinstance(e, RedirectBlocked):
        return False
    if isinstance(e, urllib.error.HTTPError):
        if e.code < 500:
            return False
        try:
            e.close()
        except Exception:  # noqa: BLE001  关不上也不要紧
            pass
    return True


def _moved(request, url):
    """同一个请求换个地址：方法、请求体、自己加的头都照搬（Host、Content-Type 这些 urllib 加的不搬，新地址自己加）。"""
    return urllib.request.Request(url, data=request.data, headers=dict(request.headers), method=request.get_method())


def _quick_timeout(timeout):
    return min(timeout, CONNECT_TIMEOUT) if isinstance(timeout, (int, float)) else CONNECT_TIMEOUT


def _prefer_ipv4(host):
    now = time.monotonic()
    with _state_lock:  # 有意为复用 _state_lock 只做纯内存字典读写 严禁 IO 阻塞
        until = _ipv4_prefer.get(host)
        if until is None:
            return False
        if now < until <= now + IPV4_PREFER_SECONDS:
            return True
        _ipv4_prefer.pop(host, None)
        return False


def _mark_ipv4(host):
    now = time.monotonic()
    with _state_lock:
        expired = [k for k, until in _ipv4_prefer.items() if not (now < until <= now + IPV4_PREFER_SECONDS)]
        for k in expired:
            del _ipv4_prefer[k]
        was = host in _ipv4_prefer
        _ipv4_prefer[host] = now + IPV4_PREFER_SECONDS
    return not was


def _clear_ipv4(host):
    with _state_lock:
        return _ipv4_prefer.pop(host, None) is not None


def _close_sock(conn):
    sock = conn.sock
    conn.sock = None
    if sock is not None:
        try:
            sock.close()
        except OSError:
            pass


def _create_ipv4_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    host, port = address
    last_err = None
    for af, socktype, proto, _canonname, sa in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        sock = None
        try:
            sock = socket.socket(af, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            return sock
        except OSError as e:
            last_err = e
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    if last_err is not None:
        raise last_err
    raise socket.gaierror("getaddrinfo returns an empty IPv4 list")


def _connect_ipv4(conn, *, tls):
    sys.audit("http.client.connect", conn, conn.host, conn.port)
    try:
        conn.sock = _create_ipv4_connection((conn.host, conn.port), conn.timeout, conn.source_address)
        try:
            conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError as e:
            if e.errno != errno.ENOPROTOOPT:
                raise
        if conn._tunnel_host:
            conn._tunnel()
        if tls:
            conn.sock = conn._context.wrap_socket(conn.sock, server_hostname=conn._tunnel_host or conn.host)
    except BaseException:
        _close_sock(conn)
        raise


def _connect_pair(conn, step_connect, *, tls, host):
    if _prefer_ipv4(host):
        try:
            _connect_ipv4(conn, tls=tls)
            return
        except ssl.SSLCertVerificationError:
            # 此处有意为之 证书校验失败绝不清除偏好或降级重试
            _close_sock(conn)
            raise
        except OSError:
            _clear_ipv4(host)
            _close_sock(conn)
            try:
                step_connect(conn)
                return
            except OSError:
                _close_sock(conn)
                raise
    try:
        step_connect(conn)
    except OSError as first_err:
        # 有意为仅在 IPv6 建连成功但非证书类握手或隧道失败时回退 IPv4
        used_v6 = conn.sock is not None and getattr(conn.sock, "family", None) == socket.AF_INET6
        _close_sock(conn)
        if isinstance(first_err, ssl.SSLCertVerificationError) or not used_v6:
            raise
        try:
            _connect_ipv4(conn, tls=tls)
        except socket.gaierror:
            # 此处有意为之 无 IPv4 记录时重抛首次 IPv6 异常 保留真实失败原因
            raise first_err from None
        if _mark_ipv4(host):
            log.info("联网：%s 的 IPv6 握手失败，已切换 IPv4", conn.host)


def _connect_with_fallback(conn, parent_connect, *, tls, quick):
    normal = conn.timeout
    if quick:
        conn.timeout = _quick_timeout(normal)
    host = (conn.host or "").lower()
    try:
        if conn._tunnel_host:
            # 有意为将代理隧道建连与目标站 TLS 分离 避免目标站失败污记代理主机
            _connect_pair(conn, http.client.HTTPConnection.connect, tls=False, host=host)
            if tls:
                try:
                    conn.sock = conn._context.wrap_socket(conn.sock, server_hostname=conn._tunnel_host)
                except BaseException:
                    _close_sock(conn)
                    raise
        else:
            _connect_pair(conn, parent_connect, tls=tls, host=host)
    finally:
        conn.timeout = normal
    if quick and conn.sock is not None and isinstance(normal, (int, float)):
        conn.sock.settimeout(normal)


class _DirectHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        _connect_with_fallback(self, http.client.HTTPConnection.connect, tls=False, quick=False)


class _DirectHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        _connect_with_fallback(self, http.client.HTTPSConnection.connect, tls=True, quick=False)


class _QuickHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        _connect_with_fallback(self, http.client.HTTPConnection.connect, tls=False, quick=True)


class _QuickHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):  # HTTPSConnection.connect 先建连接再握手，两样都在这段时间里
        _connect_with_fallback(self, http.client.HTTPSConnection.connect, tls=True, quick=True)


class _DirectHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_DirectHTTPConnection, req)


class _DirectHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_DirectHTTPSConnection, req, context=self._context)


class _QuickHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_QuickHTTPConnection, req)


class _QuickHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_QuickHTTPSConnection, req, context=self._context)


def _make_redirect_handler(check_redirect):
    class _CheckedRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            resolved = urljoin(req.full_url, newurl)
            if not check_redirect(resolved):
                try:
                    fp.close()
                except Exception:  # noqa: BLE001 关闭被拦跳转的响应体失败不影响拦截异常抛出
                    pass
                raise RedirectBlocked(f"拒绝跳转到未授权地址：{resolved}")
            return super().redirect_request(req, fp, code, msg, headers, resolved)

    return _CheckedRedirectHandler


def _build_opener(quick, check_redirect=None):
    # 有意为每次按当前代理快照构建 opener 避免常驻进程切换系统代理后沿用旧代理
    proxy_handler = urllib.request.ProxyHandler(urllib.request.getproxies())
    handlers = [proxy_handler, _QuickHTTPHandler, _QuickHTTPSHandler] if quick else [proxy_handler, _DirectHTTPHandler, _DirectHTTPSHandler]
    if check_redirect is not None:
        handlers.append(_make_redirect_handler(check_redirect))
    return urllib.request.build_opener(*handlers)


def _open(request, timeout, quick=False, check_redirect=None):
    """打开一个请求。urllib 自己的 HTTPException（回答乱了，比如被半路改了）也当成连不上（OSError）。"""
    try:
        return _build_opener(quick, check_redirect=check_redirect).open(request, timeout=timeout)
    except http.client.HTTPException as e:
        raise urllib.error.URLError(f"回答乱了（{type(e).__name__}）") from e


def urlopen(request, timeout, *, check_redirect=None):
    """代替 urllib.request.urlopen（见文件开头第 3 条）。返回的和 urlopen 一样；4xx 照样抛 HTTPError；
    两条线路都连不上抛 Unreachable（说的是两边各自的原因）。"""
    if isinstance(request, str):
        request = urllib.request.Request(request)
    backup = hk_url(request.full_url)
    if backup is None:
        return _build_opener(False, check_redirect=check_redirect).open(request, timeout=timeout)
    if prefer_hk():
        try:
            return _open(_moved(request, backup), timeout, check_redirect=check_redirect)
        except OSError as e:
            if not _is_unreachable(e):
                raise
            hk_error = labeled(backup, e)
        try:
            response = _open(request, timeout, quick=True, check_redirect=check_redirect)
        except OSError as e:
            if not _is_unreachable(e):
                raise
            raise Unreachable(f"{labeled(request.full_url, e)}；{hk_error}") from e
        _clear(hk_error)
        return response
    try:
        return _open(request, timeout, quick=True, check_redirect=check_redirect)
    except OSError as e:
        if not _is_unreachable(e):
            raise
        direct_error = labeled(request.full_url, e)
    try:
        response = _open(_moved(request, backup), timeout, check_redirect=check_redirect)
    except OSError as e:
        if not _is_unreachable(e):
            if not isinstance(e, RedirectBlocked):
                _mark(direct_error, backup)  # 经香港连到了服务器（4xx 是服务器正常的回答，比如邮箱写错）：照样记下
            raise
        raise Unreachable(f"{direct_error}；{labeled(backup, e)}") from e
    _mark(direct_error, backup)
    return response
