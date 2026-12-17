"""香港备用线路的公共入口（net_route.urlopen，2026-12-04）。不联网：本机起几个假服务器冒充"直连"和"香港"，
把 net_route.HK_HOSTS 换成本机的地址。

- 正式地址怎么换成香港的：只换 HK_HOSTS 里的；dl 上只换公告、检查更新、赛程、收支公示、队徽，安装包不换
- 直连被重置、5xx、回答乱了 → 同一个请求（方法、请求体、自己加的头）换成香港的再发，Host 是香港的；记 30 分钟
- 记着的时候先走香港、不碰直连；香港不通再直连，直连通了就不再记
- 4xx 不换线路（直连的、香港的都照原样抛）；两边都不通抛 Unreachable，写明两边的原因，不记
- 不在 HK_HOSTS 里的地址（测试、预览）：只连那个地址，和以前一样
- 远程开关（公告文件里的 hk_first）：开着一直先走香港；公告读到时跟着开关；测试地址不碰它
- 第一次直连"连上 + 握手"最多等 CONNECT_TIMEOUT 秒，连上以后照原来的 timeout
- 走香港时电竞页的队徽地址也换成香港的

运行：python tests/test_hk_route.py
"""

import datetime
import ipaddress
import json
import os
import shutil
import socket
import ssl
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_settings
import esports_data
import net_route
import notice_check

os.environ["no_proxy"] = "127.0.0.1,localhost"  # 电脑上设了代理时，本机的地址也直接连
DEAD = "127.0.0.1:9"  # 没有服务器的端口：连上去马上被拒绝


class Echo(BaseHTTPRequestHandler):
    """正常的服务器：回 {方法, 路径, Host, 请求体多长, X-Test 头}；/404 回 404，/503 回 503。"""

    def _answer(self):
        self.server.hits += 1
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if self.path.startswith("/404") or self.path.startswith("/503"):
            code = int(self.path[1:4])
            data = json.dumps({"ok": False, "error": f"e{code}"}).encode()
        else:
            code = 200
            data = json.dumps({"method": self.command, "path": self.path, "host": self.headers.get("Host"),
                               "len": len(body), "x": self.headers.get("X-Test"),
                               "notices": [], **self.server.extra}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = _answer

    def log_message(self, *args):
        pass


def echo_server(extra=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    server.hits, server.extra = 0, extra or {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"127.0.0.1:{server.server_address[1]}"


class Raw:
    """只收连接的服务器：mode 是 "reset"（马上重置）、"garbage"（回一行乱码就关）、"hang"（一直不说话）。"""

    def __init__(self, mode):
        self.mode, self.hits, self.held = mode, 0, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.addr = f"127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.hits += 1
            if self.mode == "hang":
                self.held.append(conn)
                continue
            if self.mode == "garbage":
                try:
                    conn.recv(4096)
                    conn.sendall(b"HELLO\r\n\r\n")
                except OSError:
                    pass
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # 关的时候发重置
            conn.close()


def reset_state():
    app_settings.set_value(net_route.HK_PREFER_KEY, None)
    app_settings.set_value(net_route.HK_REMOTE_KEY, None)


def call(url, data=None, method=None, headers=None, timeout=10):
    """经 net_route.urlopen 发一个请求，回 (状态码, 回答的 JSON)；出错回 (异常, None)。"""
    request = urllib.request.Request(url, data=data, method=method, headers={"X-Test": "evo", **(headers or {})})
    try:
        with net_route.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except (OSError, ValueError) as e:
        return e, None


def mapping_checks(out):
    h = net_route.hk_url
    out["正式地址换成香港的：四个服务器整个换，查询参数照留"] = (
        h("https://account.evotracker.cn/v1/me") == "https://account.cnevo.cn/v1/me"
        and h("https://pool.evotracker.cn/v1/needs") == "https://pool.cnevo.cn/v1/needs"
        and h("https://community.evotracker.cn/v1/presets?sort=hot") == "https://community.cnevo.cn/v1/presets?sort=hot"
        and h("https://stats.evotracker.cn/v1/maps") == "https://stats.cnevo.cn/v1/maps")
    out["dl 上只换公告、检查更新、赛程、收支公示、队徽、赞助位（2026-12-03）；安装包、补丁包、首页不换"] = (
        all(h(f"https://dl.evotracker.cn/{p}") == f"https://dl.cnevo.cn/{p}"
            for p in ("notice.json", "latest.json", "esports.json", "esports_test.json", "finance.json",
                      "esports/logos/9048f587102c7593.webp", "promo/promo.json", "promo/acc_2612.webp"))
        and h("https://dl.evotracker.cn/Evo-0.8.1-win64.zip") is None
        and h("https://dl.evotracker.cn/Evo-0.8.1-patch-from-0.8.0.zip") is None
        and h("https://dl.evotracker.cn/") is None and h("https://dl.evotracker.cn/esports/other.json") is None)
    out["别的地址（官网、COS、本机的测试地址、写错的）不换"] = (
        h("https://evotracker.cn/") is None and h("https://evo-dl-1.cos.ap-shanghai.myqcloud.com/notice.json") is None
        and h("http://127.0.0.1:8787/v1/me") is None and h("https://account.evotracker.cn.evil.com/v1/me") is None
        and h("not a url") is None)


def route_checks(out):
    ok, ok_addr = echo_server()
    reset, garbage = Raw("reset"), Raw("garbage")
    real = dict(net_route.HK_HOSTS)
    try:
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS.update({reset.addr: ok_addr, garbage.addr: ok_addr, ok_addr: DEAD,
                                   DEAD: ok_addr})
        reset_state()

        status, got = call(f"http://{reset.addr}/v1/backup?day=1", data=b"x" * 1000, method="PUT",
                           headers={"Content-Length": "1000"})
        until = app_settings.get(net_route.HK_PREFER_KEY)
        out["直连被重置 → 同一个请求换成香港的（方法、请求体、自己加的头照搬，Host 是香港的）"] = (
            status == 200 and got["method"] == "PUT" and got["path"] == "/v1/backup?day=1" and got["len"] == 1000
            and got["x"] == "evo" and got["host"] == ok_addr and reset.hits == 1)
        out["换过一次就记 30 分钟"] = (
            isinstance(until, float) and 29 * 60 < until - time.time() <= 30 * 60 and net_route.prefer_hk())

        hits = reset.hits
        status, got = call(f"http://{reset.addr}/v1/me")
        out["记着的时候先走香港，不再去碰直连"] = status == 200 and reset.hits == hits

        # 记着的时候香港不通：ok_addr 当"直连"，它的"香港"是 DEAD
        status, got = call(f"http://{ok_addr}/v1/me")
        out["记着的时候香港不通 → 直连，直连通了就不再记（多半换了网络）"] = (
            status == 200 and got["host"] == ok_addr and app_settings.get(net_route.HK_PREFER_KEY) is None
            and not net_route.prefer_hk())

        before = ok.hits
        err, _ = call(f"http://{ok_addr}/404")
        out["直连回 4xx：照原样抛，不换线路、不记"] = (
            isinstance(err, urllib.error.HTTPError) and err.code == 404 and ok.hits == before + 1
            and app_settings.get(net_route.HK_PREFER_KEY) is None)

        # 直连 5xx：ok_addr 回 503 → 换成 DEAD（香港）也不通 → 两边的原因
        err, _ = call(f"http://{ok_addr}/503")
        out["直连 5xx、香港也不通：抛 Unreachable，写明两边的原因，不记"] = (
            isinstance(err, net_route.Unreachable) and str(err).startswith("127.0.0.1：服务器回了 HTTP 503；")
            and "连接被拒绝" in str(err) and isinstance(err, urllib.error.URLError)
            and app_settings.get(net_route.HK_PREFER_KEY) is None)

        # DEAD 当直连、ok 当香港：被拒绝 → 香港的 503 不算回答（也是连不上）
        err, _ = call(f"http://{DEAD}/503")
        out["直连被拒绝、香港回 5xx：也算两边都不通"] = isinstance(err, net_route.Unreachable) and "HTTP 503" in str(err)

        status, got = call(f"http://{garbage.addr}/v1/maps")
        out["直连回答乱了（不是 HTTP）也当连不上 → 换香港"] = status == 200 and got["host"] == ok_addr
        reset_state()

        err, _ = call(f"http://{reset.addr}/404")
        out["直连不通、香港回 4xx（比如邮箱写错）：照原样抛，也记下先走香港（香港连上了服务器）"] = (
            isinstance(err, urllib.error.HTTPError) and err.code == 404 and net_route.prefer_hk())
        reset_state()

        status, got = call(f"http://{DEAD}/v1/me")
        out["直连被拒绝 → 换香港"] = status == 200 and net_route.prefer_hk()
        err, _ = call(f"http://{DEAD}/404")
        out["记着的时候香港回 4xx：照原样抛（是服务器的回答），不再去试直连"] = (
            isinstance(err, urllib.error.HTTPError) and err.code == 404)
        reset_state()

        app_settings.set_value(net_route.HK_PREFER_KEY, time.time() - 1)
        stale = net_route.prefer_hk()
        app_settings.set_value(net_route.HK_PREFER_KEY, time.time() + 10 * 3600)
        far = net_route.prefer_hk()
        app_settings.set_value(net_route.HK_PREFER_KEY, "乱写的")
        junk = net_route.prefer_hk()
        out["记的时间过了、比 30 分钟还远（改了电脑时间）、乱写的：都不算"] = not stale and not far and not junk
        reset_state()

        net_route.HK_HOSTS.clear()
        before = ok.hits
        err, _ = call(f"http://{reset.addr}/v1/me")
        out["不在 HK_HOSTS 里的地址（测试、预览）：只连那个地址，错误照原样"] = (
            isinstance(err, OSError) and not isinstance(err, net_route.Unreachable) and ok.hits == before)
    finally:
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS.update(real)
        ok.shutdown()
        reset_state()


def paths_checks(out):
    ok, ok_addr = echo_server()
    reset = Raw("reset")
    real_hosts, real_paths = dict(net_route.HK_HOSTS), dict(net_route.HK_PATHS)
    try:
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS[reset.addr] = ok_addr
        net_route.HK_PATHS.clear()
        net_route.HK_PATHS[reset.addr] = ("/notice.json", "/esports/logos/")
        reset_state()
        err, _ = call(f"http://{reset.addr}/Evo-0.8.1-win64.zip")
        status, _ = call(f"http://{reset.addr}/esports/logos/a.webp")
        out["只换 HK_PATHS 里的：安装包连不上就是连不上，队徽换了香港"] = (
            isinstance(err, OSError) and not isinstance(err, net_route.Unreachable) and status == 200)
    finally:
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS.update(real_hosts)
        net_route.HK_PATHS.clear()
        net_route.HK_PATHS.update(real_paths)
        ok.shutdown()
        reset_state()


def remote_checks(out):
    reset_state()
    net_route.set_remote(True)
    on = net_route.prefer_hk() and net_route.remote_on() and app_settings.get(net_route.HK_PREFER_KEY) is None
    net_route.set_remote("true")  # 不是 True 就是关
    off = not net_route.prefer_hk()
    out["远程开关：打开就一直先走香港（不用先直连失败）；不是 true 就关"] = on and off
    h = notice_check.hk_first
    out["公告文件里的 hk_first：true 才算开；没有、false、字符串、文件坏了都算关"] = (
        h(b'{"notices": [], "hk_first": true}') and not h(b'{"notices": []}') and not h(b'{"hk_first": false}')
        and not h(b'{"hk_first": "true"}') and not h(b"<html>") and not h(b"[1]"))

    server, addr = echo_server({"hk_first": True})
    urls, default = notice_check.URLS, notice_check.DEFAULT_URL
    try:
        app_settings.set_value("update_auto", True)
        notice_check.URLS = [f"http://{addr}/notice.json"]
        notice_check.DEFAULT_URL = notice_check.URLS[-1]  # 当它是正式地址
        notice_check.check()
        turned_on = net_route.remote_on()
        server.extra = {}
        app_settings.set_value(notice_check.STATE_KEY, None)
        notice_check.check()
        turned_off = not net_route.remote_on()
        out["读到公告时跟着开关：有 hk_first 就开，下次没有了就关"] = turned_on and turned_off
        notice_check.DEFAULT_URL = "https://dl.evotracker.cn/notice.json"  # 现在读的是测试地址
        server.extra = {"hk_first": True}
        app_settings.set_value(notice_check.STATE_KEY, None)
        notice_check.check()
        out["测试换了公告地址时不碰远程开关"] = not net_route.remote_on()
    finally:
        notice_check.URLS, notice_check.DEFAULT_URL = urls, default
        server.shutdown()
        for key in ("update_auto", notice_check.STATE_KEY):
            app_settings.set_value(key, None)
        reset_state()


def quick_checks(out):
    hang = Raw("hang")
    real = net_route.CONNECT_TIMEOUT
    try:
        net_route.CONNECT_TIMEOUT = 0.5
        start = time.time()
        try:
            net_route._open(urllib.request.Request(f"https://{hang.addr}/"), timeout=10, quick=True)
            failed = False
        except OSError as e:
            failed = net_route.describe(e) == "超时"
        spent = time.time() - start
        out["第一次直连：握手不回话，等 CONNECT_TIMEOUT 就算超时（不等满 timeout）"] = failed and spent < 3
        start = time.time()
        try:
            net_route._open(urllib.request.Request(f"https://{hang.addr}/"), timeout=1.5)
        except OSError:
            pass
        out["不是第一次直连（走香港、记着时）照原来的 timeout"] = time.time() - start >= 1.4
    finally:
        net_route.CONNECT_TIMEOUT = real
    server, addr = echo_server()
    try:
        response = net_route._open(urllib.request.Request(f"http://{addr}/x"), timeout=7, quick=True)
        kept = response.fp.raw._sock.gettimeout()
        response.close()
        out["连上以后收发照原来的 timeout"] = kept == 7
    finally:
        server.shutdown()


def logo_checks(out):
    data = {"teams": {"示例战队": {"logo": "9048f587102c7593.webp"}}}
    reset_state()
    normal = esports_data.logo_url(data, "示例战队")
    net_route.set_remote(True)
    via_hk = esports_data.logo_url(data, "示例战队")
    reset_state()
    out["队徽地址：平常是 dl.evotracker.cn，走香港时换成 dl.cnevo.cn"] = (
        normal == "https://dl.evotracker.cn/esports/logos/9048f587102c7593.webp"
        and via_hk == "https://dl.cnevo.cn/esports/logos/9048f587102c7593.webp"
        and esports_data.logo_url(data, "没有的队") is None)


def _v6_loopback_ok():
    try:
        srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError:
        return False
    try:
        srv.bind(("::1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        cli = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            cli.settimeout(1.0)
            cli.connect(("::1", port))
            return True
        except OSError:
            return False
        finally:
            cli.close()
    except OSError:
        return False
    finally:
        srv.close()


def _make_tls_contexts(hosts):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])])
    now = datetime.datetime.now(datetime.timezone.utc)
    sans = [x509.DNSName(h) for h in hosts] + [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder = tempfile.mkdtemp(prefix="evo-tls-")
    cert_path = os.path.join(folder, "cert.pem")
    key_path = os.path.join(folder, "key.pem")
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()))
    sni_seen = []
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert_path, key_path)
    server_ctx.sni_callback = lambda _sock, sni, _ctx: sni_seen.append(sni) and None
    client_ctx = ssl.create_default_context(cafile=cert_path)
    return server_ctx, client_ctx, sni_seen, folder


class _V6RstServer:
    """本机 AF_INET6 监听收到握手或请求后发 SO_LINGER RST"""

    def __init__(self, use_v4_mapped):
        self.hits = 0
        self.use_v4_mapped = use_v4_mapped
        self.sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        if use_v4_mapped:
            self.sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            self.sock.bind(("::", 0))
            self.connect_ip = "::ffff:127.0.0.1"
        else:
            self.sock.bind(("::1", 0))
            self.connect_ip = "::1"
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.hits += 1
            try:
                conn.settimeout(1.0)
                conn.recv(4096)
            except OSError:
                pass
            try:
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            except OSError:
                pass
            conn.close()

    def close(self):
        self.sock.close()


class _V6HTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def __init__(self, server_address, RequestHandlerClass, use_v4_mapped):
        self.use_v4_mapped = use_v4_mapped
        super().__init__(server_address, RequestHandlerClass)

    def server_bind(self):
        if self.use_v4_mapped:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


class _TunnelProxy:
    """最小显式 HTTP CONNECT 隧道代理"""

    def __init__(self):
        self.connects = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while True:
            try:
                cli, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(cli,), daemon=True).start()

    def _relay(self, src, dst):
        try:
            while True:
                chunk = src.recv(4096)
                if not chunk:
                    break
                dst.sendall(chunk)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _handle(self, cli):
        upstream = None
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = cli.recv(4096)
                if not chunk:
                    return
                buf += chunk
            head = buf.split(b"\r\n", 1)[0].decode("latin-1")
            self.connects.append(head)
            target = head.split()[1]
            port = int(target.rsplit(":", 1)[1])
            upstream = socket.create_connection(("127.0.0.1", port), timeout=5)
            cli.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            t1 = threading.Thread(target=self._relay, args=(cli, upstream), daemon=True)
            t2 = threading.Thread(target=self._relay, args=(upstream, cli), daemon=True)
            t1.start()
            t2.start()
            t1.join(5)
            t2.join(5)
        except OSError:
            pass
        finally:
            cli.close()
            if upstream is not None:
                upstream.close()

    def close(self):
        self.sock.close()


def _closed_v4_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ipv4_fallback_checks(out):
    use_v4_mapped = not _v6_loopback_ok()
    hosts = ["account.evotracker.cn", "account.cnevo.cn", "target.example.com", "v6only.example.com"]
    server_ctx, client_ctx, sni_seen, tls_dir = _make_tls_contexts(hosts)
    bad_ctx, _unused_client, _unused_sni, bad_tls_dir = _make_tls_contexts(["wrong-cert.example.com"])

    def tls_echo_server(ctx=server_ctx):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        server.hits, server.extra = 0, {}
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, server.server_address[1]

    v6_rst = _V6RstServer(use_v4_mapped)
    v4_tls, v4_port = tls_echo_server()
    hk_tls, hk_port = tls_echo_server()

    v6_bind_ip = "::" if use_v4_mapped else "::1"
    v6_conn_ip = "::ffff:127.0.0.1" if use_v4_mapped else "::1"
    v6_ok = _V6HTTPServer((v6_bind_ip, 0), Echo, use_v4_mapped)
    v6_ok.hits, v6_ok.extra = 0, {}
    v6_ok.socket = server_ctx.wrap_socket(v6_ok.socket, server_side=True)
    v6_ok_port = v6_ok.server_address[1]
    threading.Thread(target=v6_ok.serve_forever, daemon=True).start()

    v6_bad_cert = _V6HTTPServer((v6_bind_ip, 0), Echo, use_v4_mapped)
    v6_bad_cert.hits, v6_bad_cert.extra = 0, {}
    v6_bad_cert.socket = bad_ctx.wrap_socket(v6_bad_cert.socket, server_side=True)
    v6_bad_cert_port = v6_bad_cert.server_address[1]
    threading.Thread(target=v6_bad_cert.serve_forever, daemon=True).start()

    proxy = _TunnelProxy()
    dead_v4_port = _closed_v4_port()

    # 有意为测试环境不支持 ::1 直连时才为 AF_INET6 套接字开启双栈映射 结束在 finally 还原
    real_socket_cls = socket.socket
    real_getaddrinfo = socket.getaddrinfo
    real_wrap_socket = ssl.SSLContext.wrap_socket
    real_hk_hosts = dict(net_route.HK_HOSTS)
    real_no_proxy = os.environ.get("no_proxy")
    real_http_proxy = os.environ.get("http_proxy")

    dns_map = {
        "account.evotracker.cn": ((v6_rst.connect_ip, v6_rst.port), ("127.0.0.1", v4_port)),
        "account.cnevo.cn": (None, ("127.0.0.1", hk_port)),
        "v6only.example.com": ((v6_rst.connect_ip, v6_rst.port), None),
        "proxy.example.com": ((v6_rst.connect_ip, v6_rst.port), ("127.0.0.1", proxy.port)),
        "badcert.example.com": ((v6_conn_ip, v6_bad_cert_port), ("127.0.0.1", v4_port)),
    }

    def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if host not in dns_map:
            return real_getaddrinfo(host, port, family, type, proto, flags)
        v6_ep, v4_ep = dns_map[host]
        entries = []
        if family in (0, socket.AF_INET6) and v6_ep is not None:
            entries.append((socket.AF_INET6, socket.SOCK_STREAM, 0, "", (v6_ep[0], v6_ep[1], 0, 0)))
        if family in (0, socket.AF_INET) and v4_ep is not None:
            entries.append((socket.AF_INET, socket.SOCK_STREAM, 0, "", (v4_ep[0], v4_ep[1])))
        if not entries:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return entries

    def dual_v6_socket(family=-1, type=-1, proto=-1, fileno=None):
        sock = real_socket_cls(family, type, proto, fileno)
        if fileno is None and family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        return sock

    def test_wrap_socket(ctx, sock, server_side=False, do_handshake_on_connect=True,
                         suppress_ragged_eofs=True, server_hostname=None, session=None):
        if not server_side and ctx is not client_ctx and server_hostname in (*hosts, "badcert.example.com"):
            ctx = client_ctx
        return real_wrap_socket(ctx, sock, server_side=server_side,
                                do_handshake_on_connect=do_handshake_on_connect,
                                suppress_ragged_eofs=suppress_ragged_eofs,
                                server_hostname=server_hostname, session=session)

    try:
        if use_v4_mapped:
            socket.socket = dual_v6_socket
        socket.getaddrinfo = fake_getaddrinfo
        ssl.SSLContext.wrap_socket = test_wrap_socket
        os.environ["no_proxy"] = "127.0.0.1,localhost," + ",".join([*hosts, "proxy.example.com", "badcert.example.com"])
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS[f"account.evotracker.cn:{v4_port}"] = f"account.cnevo.cn:{hk_port}"
        reset_state()
        if hasattr(net_route, "_ipv4_prefer"):
            net_route._ipv4_prefer.clear()

        sni_seen.clear()
        status1, got1 = call(f"https://account.evotracker.cn:{v4_port}/v1/me")
        out["HTTPS 双栈 IPv6 握手 RST → 回退 IPv4 成功且保持原域名 SNI 不误切香港"] = (
            status1 == 200 and got1["host"] == f"account.evotracker.cn:{v4_port}"
            and sni_seen == ["account.evotracker.cn"] and v6_rst.hits == 1 and hk_tls.hits == 0
            and not net_route.prefer_hk() and app_settings.get(net_route.HK_PREFER_KEY) is None)

        hits_before_second = v6_rst.hits
        status2, _ = call(f"https://account.evotracker.cn:{v4_port}/v1/me")
        dns_map["account.evotracker.cn"] = ((v6_conn_ip, v6_ok_port), ("127.0.0.1", dead_v4_port))
        status3, _ = call(f"https://account.evotracker.cn:{v4_port}/v1/me")
        out["同主机二次优先 IPv4 不撞 IPv6 且 IPv4 失效后清除偏好并回退默认"] = (
            status2 == 200 and v6_rst.hits == hits_before_second
            and status3 == 200 and v6_ok.hits == 1
            and "account.evotracker.cn" not in getattr(net_route, "_ipv4_prefer", {}))

        err_v6only, _ = call(f"https://v6only.example.com:{v6_rst.port}/v1/me")
        out["无 IPv4 记录的纯 IPv6 主机保留原 ConnectionResetError 而非 gaierror"] = (
            isinstance(err_v6only, urllib.error.URLError)
            and isinstance(err_v6only.reason, ConnectionResetError)
            and not isinstance(err_v6only.reason, socket.gaierror))

        sni_seen.clear()
        if hasattr(net_route, "_ipv4_prefer"):
            net_route._ipv4_prefer.clear()
        hits_before_proxy = v6_rst.hits
        proxy_req = urllib.request.Request(f"https://target.example.com:{v4_port}/v1/me", headers={"X-Test": "evo"})
        proxy_req.set_proxy(f"proxy.example.com:{proxy.port}", "http")
        try:
            with net_route.urlopen(proxy_req, timeout=10) as resp:
                proxy_got = json.loads(resp.read())
                proxy_status = resp.status
        except OSError:
            proxy_got, proxy_status = None, None
        out["显式代理 _tunnel_host 场景回退 IPv4 仍保留目标主机 SNI"] = (
            proxy_status == 200 and proxy_got is not None
            and v6_rst.hits == hits_before_proxy + 1
            and sni_seen == ["target.example.com"]
            and any(f"target.example.com:{v4_port}" in line for line in proxy.connects))

        v4_hits_before_cert = v4_tls.hits
        if hasattr(net_route, "_ipv4_prefer"):
            net_route._ipv4_prefer.clear()
        err_cert, _ = call(f"https://badcert.example.com:{v6_bad_cert_port}/v1/me")
        out["IPv6 证书校验异常直接抛出且不回退 IPv4 不写入 _ipv4_prefer"] = (
            isinstance(err_cert, urllib.error.URLError)
            and isinstance(err_cert.reason, ssl.SSLCertVerificationError)
            and v4_tls.hits == v4_hits_before_cert
            and "badcert.example.com" not in getattr(net_route, "_ipv4_prefer", {}))

        http_srv, http_addr = echo_server()
        try:
            dns_map["dynproxy.example.com"] = (None, ("127.0.0.1", http_srv.server_address[1]))
            os.environ["http_proxy"] = f"http://127.0.0.1:{dead_v4_port}"
            proxy_err, _ = call(f"http://dynproxy.example.com:{http_srv.server_address[1]}/v1/me")
            hits_via_dead_proxy = http_srv.hits
            os.environ.pop("http_proxy", None)
            after_status, after_got = call(f"http://dynproxy.example.com:{http_srv.server_address[1]}/v1/me")
            out["运行期动态增删 http_proxy 立即生效不沿用导入期代理快照"] = (
                isinstance(proxy_err, OSError) and hits_via_dead_proxy == 0
                and after_status == 200 and after_got is not None and http_srv.hits == 1)
        finally:
            http_srv.shutdown()
            http_srv.server_close()
    finally:
        socket.socket = real_socket_cls
        socket.getaddrinfo = real_getaddrinfo
        ssl.SSLContext.wrap_socket = real_wrap_socket
        if real_no_proxy is None:
            os.environ.pop("no_proxy", None)
        else:
            os.environ["no_proxy"] = real_no_proxy
        if real_http_proxy is None:
            os.environ.pop("http_proxy", None)
        else:
            os.environ["http_proxy"] = real_http_proxy
        net_route.HK_HOSTS.clear()
        net_route.HK_HOSTS.update(real_hk_hosts)
        if hasattr(net_route, "_ipv4_prefer"):
            net_route._ipv4_prefer.clear()
        reset_state()
        v6_rst.close()
        v4_tls.shutdown()
        v4_tls.server_close()
        hk_tls.shutdown()
        hk_tls.server_close()
        v6_ok.shutdown()
        v6_ok.server_close()
        v6_bad_cert.shutdown()
        v6_bad_cert.server_close()
        proxy.close()
        shutil.rmtree(tls_dir, ignore_errors=True)
        shutil.rmtree(bad_tls_dir, ignore_errors=True)


def main():
    print("香港备用线路的公共入口（net_route.urlopen）")
    out = {}
    mapping_checks(out)
    route_checks(out)
    paths_checks(out)
    remote_checks(out)
    quick_checks(out)
    logo_checks(out)
    ipv4_fallback_checks(out)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
