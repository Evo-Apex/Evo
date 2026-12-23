"""联网出错的原因、国内备用线路的入口（net_route.py，2026-11-19）。不联网：备用线路用假的冒充，"正式地址"换成本机没有服务器的端口。

- 原因：连接被重置、超时、查不到地址、证书不对、服务器回的 HTTP 代码都写得出来；几个地址各写一段（COS 写"COS"）
- 4xx 不算"连不上"（换条线路也一样）；5xx、重置、超时算
- 没有备用线路（GitHub 上的 Evo 没有 cloud_relay.py）：只连 evotracker.cn，和以前一样
- 地址换成了测试地址（不是正式地址）：绝不走备用线路
- 公告、赛程、地图轮换、全体玩家：正式地址连不上时用备用线路取回来的，照样过各自的检查；两边都不行时写明两边的原因
- 走备用线路时省调用次数：公告 3 小时内不再读、赛程 15 分钟内不重下；地图轮换按备用线路给的"旧了多久"校准时间

运行：python tests/test_net_route.py
"""

import base64
import gc
import gzip
import http.server
import json
import os
import socket
import ssl
import threading
import time
import tracemalloc
import urllib.error

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import app_settings
import cloud_relay
import cloud_sync
import esports_data
import global_stats
import map_rotation
import net_route
import notice_check
import predator_line
import scrims_data
import telemetry

os.environ["no_proxy"] = "127.0.0.1,localhost"  # 电脑上设了代理时，本机的地址也直接连
DEAD = "http://127.0.0.1:9"  # 没有服务器的端口：连上去马上被拒绝


class FakeRelay:
    """冒充 cloud_relay：照它的规矩先 primary()，连不上再"走备用线路"（给 files 里的内容，或者说也不行）。"""

    def __init__(self, files=None, age=0, fail=None):
        self.files, self.age, self.fail, self.asked = files or {}, age, fail, []

    def get(self, name, primary):
        try:
            return primary(), net_route.DIRECT, 0
        except net_route.Unreachable as e:
            self.asked.append(name)
            if self.fail:
                raise net_route.Unreachable(f"{e}；备用线路：{self.fail}") from e
            return self.files[name], net_route.RELAY, self.age


def http_error(code):
    return urllib.error.HTTPError("https://dl.evotracker.cn/x", code, "x", {}, None)


def reason_checks(out):
    cert = ssl.SSLCertVerificationError(1, "certificate verify failed")
    cert.verify_message = "EE certificate key too weak"
    d = net_route.describe
    out["原因：重置、中止、拒绝、超时、DNS、证书、HTTP 代码各说各的"] = (
        d(ConnectionResetError(10054, "x")) == "连接被重置" and d(ConnectionAbortedError()) == "连接被中止"
        and d(ConnectionRefusedError()) == "连接被拒绝" and d(socket.timeout("timed out")) == "超时"
        and d(TimeoutError()) == "超时" and d(socket.gaierror(11001, "getaddrinfo failed")) == "查不到服务器的地址（DNS）"
        and d(cert) == "证书不对（EE certificate key too weak）" and d(http_error(451)) == "服务器回了 HTTP 451")
    out["urllib 包了一层的（URLError）也认得出里面的原因；认不出的照原话"] = (
        d(urllib.error.URLError(ConnectionResetError())) == "连接被重置"
        and d(urllib.error.URLError("_ssl.c:1015: The handshake operation timed out")) == "超时"
        and d(OSError("别的原因")) == "别的原因")
    out["地址的简称：COS 写\"COS\"，别的写主机名"] = (
        net_route.labeled("https://evo-dl-1.cos.ap-shanghai.myqcloud.com/notice.json", http_error(451))
        == "COS：服务器回了 HTTP 451"
        and net_route.labeled("https://dl.evotracker.cn/notice.json", ConnectionResetError()) == "dl.evotracker.cn：连接被重置")
    u = net_route.unreachable
    out["4xx 不算连不上（换条线路也一样）；5xx、重置算"] = (
        u("https://x.cn/a", http_error(404)) is None and isinstance(u("https://x.cn/a", http_error(503)), net_route.Unreachable)
        and str(u("https://x.cn/a", ConnectionResetError())) == "x.cn：连接被重置")


def entry_checks(out):
    real = net_route._relay
    try:
        net_route._relay = lambda: None
        out["没有备用线路（GitHub 上的 Evo）：只连 evotracker.cn"] = (
            net_route.get("notice", lambda: b"x") == (b"x", net_route.DIRECT, 0))

        def must_not():
            raise AssertionError("不是正式地址，不该找备用线路")

        net_route._relay = must_not
        try:
            net_route.get("notice", lambda: (_ for _ in ()).throw(net_route.Unreachable("127.0.0.1：连接被拒绝")),
                          official=False)
            unofficial = False
        except net_route.Unreachable:
            unofficial = True
        out["不是正式地址（测试、预览）：连不上就是连不上，绝不走备用线路"] = unofficial
    finally:
        net_route._relay = real


def notice_checks(out):
    urls, default = notice_check.URLS, notice_check.DEFAULT_URL
    notice_check.URLS = [f"{DEAD}/cos/notice.json", f"{DEAD}/notice.json"]
    notice_check.DEFAULT_URL = notice_check.URLS[-1]  # 把"正式地址"换成连不上的本机地址
    app_settings.set_value("update_auto", True)
    app_settings.set_value(notice_check.STATE_KEY, None)
    body = json.dumps({"notices": [{"id": "n1", "level": "info", "text": "经备用线路读到的公告"}]}).encode("utf-8")
    relay = FakeRelay({"notice": body})
    real = net_route._relay
    net_route._relay = lambda: relay
    try:
        first = notice_check.check()
        out["公告：两个地址都连不上 → 用备用线路读到的（照样检查格式）"] = (
            first["ok"] and first["via"] == net_route.RELAY and [n["id"] for n in first["notices"]] == ["n1"]
            and [n["id"] for n in notice_check.visible()] == ["n1"])
        again = notice_check.check()
        out["公告：走备用线路读到的，3 小时内不再读（不联网、不写日志）"] = again is None and relay.asked == ["notice"]
        state = app_settings.get(notice_check.STATE_KEY)
        state["checked"] -= notice_check.RELAY_EVERY + 1
        app_settings.set_value(notice_check.STATE_KEY, state)
        relay.fail = "连不上云端（超时）"
        failed = notice_check.check()
        out["公告：过了 3 小时再读；两边都不行时写明每个地址和备用线路各自的原因，留着上次的"] = (
            not failed["ok"] and "COS" not in failed["error"] and failed["error"].count("127.0.0.1：连接被拒绝") == 2
            and "备用线路：连不上云端（超时）" in failed["error"] and [n["id"] for n in notice_check.visible()] == ["n1"])
        relay.fail = None
        relay.files["notice"] = b"<html>blocked</html>"
        junk = notice_check.check()
        out["公告：备用线路给的格式不对也不要"] = not junk["ok"] and "格式不对" in junk["error"]
    finally:
        net_route._relay = real
        notice_check.URLS, notice_check.DEFAULT_URL = urls, default
        for key in ("update_auto", notice_check.STATE_KEY):
            app_settings.set_value(key, None)


def esports_checks(out):
    url, default = esports_data.URL, esports_data.DEFAULT_URL
    esports_data.URL = esports_data.DEFAULT_URL = f"{DEAD}/esports.json"
    esports_data.CACHE_PATH.unlink(missing_ok=True)
    good = {"version": 1, "updated": "2026-11-19T20:00:00+08:00",
            "players": [{"id": "douyu-1", "name": "甲", "team": "示例战队", "platform": "douyu", "room": "1"},
                        {"id": "douyu-2", "name": "乙", "team": "示例战队", "platform": "douyu", "room": "不是数字"}],
            "events": []}
    relay = FakeRelay({"esports": json.dumps(good).encode("utf-8")})
    real = net_route._relay
    net_route._relay = lambda: relay
    try:
        got = esports_data.get()
        out["赛程：连不上 → 用备用线路取回来的，照样过 clean()（房间号不对的选手去掉）"] = (
            got["ok"] and [p["id"] for p in got["data"]["players"]] == ["douyu-1"]
            and esports_data.cached()["via"] == net_route.RELAY)
        saved = json.loads(esports_data.CACHE_PATH.read_text(encoding="utf-8"))
        saved["fetched_at"] -= 300  # 5 分钟前（看直播页开着时每 5 分钟重下一次）
        esports_data.CACHE_PATH.write_text(json.dumps(saved), encoding="utf-8")
        esports_data.get(fresh=300)
        out["赛程：走备用线路取的，15 分钟内不重下"] = relay.asked == ["esports"]
        esports_data.get(force=True)
        out["赛程：点刷新照样重下"] = relay.asked == ["esports", "esports"]
        relay.files["esports"] = json.dumps({**good, "version": 2}).encode("utf-8")
        newer = esports_data.get(force=True)
        out["赛程：备用线路给的格式不对：说没读到，用上次存下的"] = (
            not newer["ok"] and "格式不对" in newer["error"] and [p["id"] for p in newer["data"]["players"]] == ["douyu-1"])
        relay.fail = "连不上云端（超时）"
        both = esports_data.get(force=True)
        out["赛程：两边都不行：写明两边的原因"] = (
            not both["ok"] and "127.0.0.1：连接被拒绝" in both["error"] and "备用线路" in both["error"])
        esports_data.URL = f"{DEAD}/esports_test.json"  # 换成了测试地址
        relay.asked.clear()
        esports_data.get(force=True)
        out["赛程：地址换成了测试地址（EVO_ESPORTS_URL）：不走备用线路"] = relay.asked == []
    finally:
        net_route._relay = real
        esports_data.URL, esports_data.DEFAULT_URL = url, default
        esports_data.CACHE_PATH.unlink(missing_ok=True)


def stats_checks(out):
    url, default = telemetry.STATS_URL, telemetry.DEFAULT_STATS_URL
    telemetry.STATS_URL = telemetry.DEFAULT_STATS_URL = DEAD
    server_now = int(time.time()) + 120  # 服务器比电脑快 2 分钟
    modes = {"pubs": {"current": {"map": "Storm Point", "code": "storm_point_rotation", "event": None,
                                  "start": server_now - 600, "end": server_now + 3000}, "next": None}}
    stored = json.dumps({"v": 1, "now": server_now - 300, "modes": modes}).encode("utf-8")  # 备用线路存的是 5 分钟前的
    relay = FakeRelay({"maps": stored, "summary": b'{"not": "a summary"}'}, age=300)
    real = net_route._relay
    net_route._relay = lambda: relay
    app_settings.set_value(map_rotation.SETTING_KEY, True)
    app_settings.set_value(telemetry.CONSENT_KEY, True)
    try:
        maps = map_rotation.fetch()
        offset = json.loads(map_rotation.CACHE_PATH.read_text(encoding="utf-8"))["offset"]
        out["地图轮换：连不上 → 用备用线路的；按它旧了多久校准时间（不会差 5 分钟）"] = (
            maps["ok"] and relay.asked == ["maps"] and abs(offset - 120) <= 10)  # Windows 上连没开的端口要等约 2 秒
        summary = global_stats.fetch()
        out["全体玩家：备用线路给的照样检查格式"] = (
            not summary["ok"] and "格式不对" in summary["error"] and relay.asked == ["maps", "summary"])
        relay.fail = "连不上云端（连接被重置）"
        both = map_rotation.fetch()
        stats = global_stats.fetch()
        out["地图轮换、全体玩家：两边都不行时写明两边的原因"] = (
            "127.0.0.1：连接被拒绝" in both["error"] and "备用线路：连不上云端（连接被重置）" in both["error"]
            and stats["error"].startswith("连不上统计服务器（127.0.0.1：连接被拒绝；备用线路"))
    finally:
        net_route._relay = real
        telemetry.STATS_URL, telemetry.DEFAULT_STATS_URL = url, default
        map_rotation.CACHE_PATH.unlink(missing_ok=True)
        for key in (map_rotation.SETTING_KEY, telemetry.CONSENT_KEY):
            app_settings.set_value(key, None)


def capped_gzip_checks(out):
    now = int(time.time())
    maps_obj = {"v": 1, "now": now, "modes": {
        "pubs": {"current": {"map": "Storm Point", "code": "storm_point_rotation", "event": None,
                             "start": now - 600, "end": now + 3000}, "next": None}}}
    pred_obj = {"v": 1, "pc": {"val": 20000, "found": 750, "masters": 3000, "updated": now - 60},
                "points": [[now - 3600, 19900], [now, 20000]], "fetched": now - 30, "now": now}
    scrims_obj = {"v": 1, "off": False, "lag": 10, "feed": {"sessions": []}}
    summary_obj = {"v": 1, "slices": {}, "tiers": {}}

    maps_json = json.dumps(maps_obj).encode("utf-8")
    pred_json = json.dumps(pred_obj).encode("utf-8")
    scrims_json = json.dumps(scrims_obj).encode("utf-8")
    summary_json = json.dumps(summary_obj).encode("utf-8")

    payloads = {
        "/v1/maps": (gzip.compress(b" " * (4 * 1024 * 1024) + maps_json), "gzip"),
        "/v1/predator": (gzip.compress(b" " * (4 * 1024 * 1024) + pred_json), "gzip"),
        "/v1/scrims": (gzip.compress(b" " * (8 * 1024 * 1024) + scrims_json), "gzip"),
        "/v1/summary": (gzip.compress(b" " * (16 * 1024 * 1024) + summary_json), "gzip"),
        "/v1/maps-ok": (gzip.compress(maps_json[:20]) + gzip.compress(maps_json[20:]), "GZIP"),
        "/v1/maps-corrupt": (b"\x1f\x8b\x08\x00corrupt-gzip-body", "gzip"),
    }
    route_override = {"/v1/maps": "/v1/maps"}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            key = route_override.get(self.path, self.path)
            body, enc = payloads[key]
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", enc)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    old_stats_url, old_default = telemetry.STATS_URL, telemetry.DEFAULT_STATS_URL
    old_relay = net_route._relay
    old_urlopen = net_route.urlopen
    old_post = cloud_sync._post
    old_token = cloud_sync._token["value"]

    telemetry.STATS_URL = base
    telemetry.DEFAULT_STATS_URL = base
    relay = FakeRelay({"maps": maps_json}, age=0)
    net_route._relay = lambda: relay
    app_settings.set_value(map_rotation.SETTING_KEY, True)
    app_settings.set_value(predator_line.SETTING_KEY, True)
    app_settings.set_value(telemetry.CONSENT_KEY, True)
    for p in (map_rotation.CACHE_PATH, predator_line.CACHE_PATH, scrims_data.CACHE_PATH, global_stats.CACHE_PATH):
        p.unlink(missing_ok=True)
    scrims_data.forget()

    try:
        maps_bomb = map_rotation.fetch()
        pred_bomb = predator_line.fetch()
        scrims_bomb = scrims_data.get(force=True)

        gc.collect()
        tracemalloc.start()
        try:
            summary_bomb = global_stats.fetch()
            _cur, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        out["四个统计 HTTP 入口均拒绝高压缩比超限 gzip 响应且不误切备用线路"] = (
            not maps_bomb["ok"] and "格式不对" in maps_bomb["error"]
            and not pred_bomb["ok"] and "格式不对" in pred_bomb["error"]
            and not scrims_bomb["ok"] and "格式不对" in scrims_bomb["error"]
            and not summary_bomb["ok"] and "格式不对" in summary_bomb["error"]
            and relay.asked == [])
        out["global_stats.fetch 拒绝 16 MiB gzip 炸弹时峰值内存低于 12 MiB"] = (
            not summary_bomb["ok"] and peak < 12 * 1024 * 1024)

        # cloud_relay.fetch 拒绝高压缩比超限 gzip、超长 base64 与损坏 gzip
        bomb_b64 = base64.b64encode(payloads["/v1/maps"][0]).decode("ascii")
        oversized_b64 = "A" * ((cloud_relay.MAX_SIZES["maps"] + 2) // 3 * 4 + 4) if hasattr(cloud_relay, "MAX_SIZES") else "A" * (90 * 1024)
        corrupt_b64 = base64.b64encode(b"\x1f\x8b\x08\x00bad").decode("ascii")
        relay_errors = []
        for gz_val in (bomb_b64, oversized_b64, corrupt_b64):
            def fake_post(path, body, headers=None, _gz=gz_val):
                if path.endswith("/signin/anonymously"):
                    return {"token_type": "Bearer", "access_token": "t", "expires_in": 7200}
                return {"ok": True, "name": body.get("name"), "gz": _gz, "at": 1000, "now": 1000}
            cloud_sync._post = fake_post
            cloud_sync._token["value"] = None
            try:
                cloud_relay.fetch("maps")
                relay_errors.append("OK")
            except net_route.Unreachable as e:
                relay_errors.append(str(e))
        out["cloud_relay.fetch 拒绝超限 gzip、超长 base64 与损坏 gzip"] = (
            relay_errors == ["备用线路：回答的格式不对"] * 3)

        # 大小写不敏感 Content-Encoding: GZIP 与多段拼接 gzip 正常解码
        route_override["/v1/maps"] = "/v1/maps-ok"
        maps_ok = map_rotation.fetch()
        out["流式读取支持大小写不敏感 Content-Encoding: GZIP 与多段 gzip 成员"] = maps_ok["ok"]

        # 损坏 gzip 走格式错误不误切备用线路
        route_override["/v1/maps"] = "/v1/maps-corrupt"
        relay.asked.clear()
        maps_corrupt = map_rotation.fetch()
        out["损坏 gzip 返回格式错误且不误切备用线路"] = (
            not maps_corrupt["ok"] and "格式不对" in maps_corrupt["error"] and relay.asked == [])

        # 流式读取中途断连（OSError）仍准确触发 net_route.unreachable 并回退备用线路
        class DroppingResponse:
            headers = {"Content-Encoding": "gzip"}

            def __init__(self):
                self._n = 0

            def read(self, size=-1):
                self._n += 1
                if self._n == 1:
                    return gzip.compress(maps_json)[:12]
                raise ConnectionResetError(10054, "connection reset during stream")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        relay.asked.clear()
        net_route.urlopen = lambda req, timeout, **kw: DroppingResponse()
        maps_fallback = map_rotation.fetch()
        out["流式读取中途发生 OSError 仍触发 net_route.unreachable 并回退备用线路"] = (
            maps_fallback["ok"] and relay.asked == ["maps"])
    finally:
        server.shutdown()
        server.server_close()
        net_route.urlopen = old_urlopen
        net_route._relay = old_relay
        cloud_sync._post = old_post
        cloud_sync._token["value"] = old_token
        telemetry.STATS_URL, telemetry.DEFAULT_STATS_URL = old_stats_url, old_default
        for p in (map_rotation.CACHE_PATH, predator_line.CACHE_PATH, scrims_data.CACHE_PATH, global_stats.CACHE_PATH):
            p.unlink(missing_ok=True)
        scrims_data.forget()
        for key in (map_rotation.SETTING_KEY, predator_line.SETTING_KEY, telemetry.CONSENT_KEY, cloud_sync.DEVICE_KEY):
            app_settings.set_value(key, None)


def main():
    print("联网出错的原因、国内备用线路的入口（net_route.py）")
    out = {}
    reason_checks(out)
    entry_checks(out)
    notice_checks(out)
    esports_checks(out)
    stats_checks(out)
    capped_gzip_checks(out)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
