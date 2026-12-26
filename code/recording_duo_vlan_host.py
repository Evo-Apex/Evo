"""虚拟局域网直连房主端 单端口 Keep-Alive TLS 监听 双向零落盘分段流与会话管理"""

from __future__ import annotations

import ipaddress
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

import recording_duo_ext
import recording_duo_vlan_net as net
import recording_duo_vlan_stream as stream_mod
import recording_room_media as media
import recording_share_pack
from recording_duo_vlan_net import DIAGNOSTIC_MESSAGES, VlanError


def _parse_int(params: dict[str, list[str]], key: str, default: int | None = None) -> int | None:
    raw = (params.get(key) or [""])[0].strip()
    if not raw:
        return default
    if raw.lstrip("-").isdigit():
        return int(raw)
    return None


class _HostHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = net.KEEPALIVE_TIMEOUT

    def log_message(self, *_args):
        pass

    def handle_one_request(self) -> None:
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        if session._closed_event.is_set():
            self.close_connection = True
            return
        try:
            self.connection.settimeout(net.KEEPALIVE_TIMEOUT)
            super().handle_one_request()
        except (TimeoutError, OSError):
            self.close_connection = True

    def _want_keepalive(self) -> bool:
        if self.close_connection:
            return False
        conn = (self.headers.get("Connection") or "").lower()
        if "close" in conn:
            return False
        return self.request_version == "HTTP/1.1" or "keep-alive" in conn

    def _send_headers(self, status: int, headers: list[tuple[str, str]], *, close: bool = False) -> None:
        keep = (not close) and self._want_keepalive()
        self.close_connection = not keep
        self.send_response(status)
        extra = [("Cache-Control", "private, no-store")]
        if keep:
            extra.append(("Connection", "keep-alive"))
            extra.append(("Keep-Alive", f"timeout={int(net.KEEPALIVE_TIMEOUT)}, max=200"))
        else:
            extra.append(("Connection", "close"))
        for key, value in (*headers, *extra):
            self.send_header(key, value)
        self.end_headers()

    def _send_json(self, payload: dict, status: int = 200, *, close: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(
            status,
            [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body)))],
            close=close,
        )
        if self.command != "HEAD":
            self.wfile.write(body)
            self.wfile.flush()

    def _send_err(self, code: str, status: int, message: str | None = None, *, close: bool = False) -> None:
        self._send_json(
            {"ok": False, "code": code, "error": message or DIAGNOSTIC_MESSAGES.get(code, DIAGNOSTIC_MESSAGES["closed"])},
            status,
            close=close,
        )

    def _auth_and_origin_ok(self) -> bool:
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        if self.headers.get("Origin"):
            self._send_err("unauthorized", 403, "拒绝来自浏览器的跨站请求。", close=True)
            return False
        ok, locked = session._verify_authorization(self.headers.get("Authorization", ""))
        if ok:
            return True
        self._send_err("locked" if locked else "unauthorized", 403 if locked else 401, close=True)
        if locked:
            session.close(reason="locked")
        return False

    def _parse_content_length(self, missing_msg: str, invalid_msg: str) -> int | None:
        raw_cl = self.headers.get("Content-Length")
        if raw_cl is None:
            self._send_err("invalid_clip", 411, missing_msg, close=True)
            return None
        try:
            return int(raw_cl.strip())
        except ValueError:
            self._send_err("invalid_clip", 400, invalid_msg, close=True)
            return None

    def _read_json_body(self) -> dict | None:
        cl = self._parse_content_length("请求缺少内容长度。", "内容长度无效。")
        if cl is None:
            return None
        if cl < 0 or cl > net.MAX_JSON_BYTES:
            self._send_err("invalid_clip", 413, "请求体超出限制。", close=True)
            return None
        try:
            parsed = json.loads((self.rfile.read(cl) if cl > 0 else b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_err("invalid_clip", 400, "请求 JSON 格式无效。", close=True)
            return None
        if not isinstance(parsed, dict):
            self._send_err("invalid_clip", 400, "请求体必须为 JSON 对象。", close=True)
            return None
        return parsed

    def _dispatch(self, routes: dict[str, Callable[[], None]]) -> None:
        if not self._auth_and_origin_ok():
            return
        route_path = urlsplit(self.path).path
        handler = routes.get(route_path)
        handler() if handler else self._send_err("closed", 404, "接口不存在。")

    def do_GET(self):
        s = self.server.vlan_session  # type: ignore[attr-defined]
        self._dispatch({
            "/vlan/state": lambda: self._send_json(s._guest_state_view(), 200),
            "/vlan/want": self._handle_want,
            "/vlan/part/host": self._handle_host_part,
        })

    def do_POST(self):
        self._dispatch({
            "/vlan/join": self._handle_join,
            "/vlan/guest-meta": self._handle_guest_meta,
            "/vlan/sync": self._handle_sync,
            "/vlan/control": self._handle_control,
            "/vlan/part/guest-error": self._handle_guest_part_error,
        })

    def do_PUT(self):
        self._dispatch({"/vlan/part/guest": self._handle_guest_part_push})

    def _call_json(self, fn: Callable[[dict], dict], err_status: Callable[[VlanError], int]) -> None:
        payload = self._read_json_body()
        if payload is None:
            return
        try:
            self._send_json(fn(payload), 200)
        except VlanError as exc:
            self._send_err(exc.code, err_status(exc), exc.message)

    def _handle_join(self):
        self._call_json(lambda p: self.server.vlan_session._guest_join(p.get("name")), lambda _e: 409)  # type: ignore[attr-defined]

    def _handle_guest_meta(self):
        self._call_json(
            lambda p: self.server.vlan_session._set_guest_meta(  # type: ignore[attr-defined]
                p.get("meta"), p.get("duration"), has_audio=bool(p.get("has_audio")), audio_note=str(p.get("audio_note") or ""),
            ),
            lambda e: 403 if e.code == "denied" else (409 if e.code == "not_ready" else 400),
        )

    def _handle_sync(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]

        def _run(p: dict) -> dict:
            action = str(p.get("action") or "").strip()
            if action == "leave":
                session.close(reason="guest_left")
                return {"ok": True, "state": "closed", "close_reason": "guest_left"}
            return {
                "ok": True,
                "sync": session.update_sync(
                    action, pos=p.get("pos"), rate=p.get("rate"), offset=p.get("offset"),
                    start=p.get("start"), length=p.get("length"), by="guest",
                ),
            }

        self._call_json(_run, lambda e: 409 if e.code == "not_ready" else 400)

    def _handle_control(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]

        def _run(p: dict) -> dict:
            snap = session.update_control(
                pause_transfer=p.get("pause_transfer") if "pause_transfer" in p else None,
                cap_mbps=p.get("cap_mbps") if "cap_mbps" in p else None,
                by="guest",
            )
            return {"ok": True, **snap}

        self._call_json(_run, lambda e: 409 if e.code in ("closed", "not_ready") else 400)

    def _handle_guest_part_error(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]

        def _run(p: dict) -> dict:
            session._stream.fail_peer_want(str(p.get("error") or "对方分段转码失败。"))
            return {"ok": True}

        self._call_json(_run, lambda _e: 400)

    def _handle_want(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        params = parse_qs(urlsplit(self.path).query)
        after = _parse_int(params, "after", 0)
        raw_wait = (params.get("wait") or ["4"])[0].strip()
        try:
            wait = max(0.0, min(8.0, float(raw_wait)))
        except ValueError:
            wait = 4.0
        session._touch_activity(renew_ttl=False)
        res = session._stream.poll_want(after_seq=after or 0, wait=wait)
        self._send_json(res, 200)

    def _handle_host_part(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        params = parse_qs(urlsplit(self.path).query)
        gen = _parse_int(params, "gen")
        index = _parse_int(params, "index")
        rate = _parse_int(params, "rate", 1500)
        serial = _parse_int(params, "serial")
        if gen is None or index is None or rate not in media.RATES:
            self._send_err("invalid_clip", 400, "分段请求参数无效。")
            return
        try:
            part = session.get_host_part(gen, index, rate=rate, serial=serial)
        except VlanError as exc:
            status = 409 if exc.code in ("not_ready", "paused", "stale_gen", "closed") else 400
            self._send_err(exc.code, status, exc.message)
            return
        data = part["bytes"]
        headers = [
            ("Content-Type", "video/mp4"),
            ("Content-Length", str(len(data))),
            ("X-Part-Hash", part["hash"]),
            ("X-Part-Index", str(part["index"])),
            ("X-Part-Rate", str(part["rate"])),
            ("X-Part-Gen", str(gen)),
            ("X-Part-Audio", "1" if part.get("audio") else "0"),
        ]
        self._send_headers(200, headers)
        try:
            self.connection.settimeout(30.0)
            session._stream.pacer.write_paced(self.wfile.write, data, session._closed_event)
            self.wfile.flush()
        except (VlanError, OSError):
            self.close_connection = True

    def _handle_guest_part_push(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        params = parse_qs(urlsplit(self.path).query)
        gen = _parse_int(params, "gen")
        index = _parse_int(params, "index")
        rate = _parse_int(params, "rate", 1500)
        serial = _parse_int(params, "serial", 0)
        cl = self._parse_content_length("分段推送缺少内容长度。", "分段长度无效。")
        if cl is None:
            return
        if gen is None or index is None or rate not in media.RATES:
            self._send_err("invalid_clip", 400, "分段推送参数无效。", close=True)
            return
        if cl <= 0 or cl >= media.PART_LIMIT:
            self._send_err("invalid_clip", 413 if cl >= media.PART_LIMIT else 400, "分段大小超出 4 MB 限制。", close=True)
            return
        # 纯内存接收分段 绝不落盘到房主硬盘
        buf = bytearray()
        remaining = cl
        try:
            self.connection.settimeout(20.0)
            while remaining > 0:
                if session._closed_event.is_set():
                    self._send_err("closed", 409, close=True)
                    return
                chunk = self.rfile.read(min(32768, remaining))
                if not chunk:
                    self._send_err("invalid_clip", 400, "分段推送流提前中断。", close=True)
                    return
                buf.extend(chunk)
                remaining -= len(chunk)
            expected_hash = (self.headers.get("X-Part-Hash") or "").strip()
            res = session._store_guest_part(gen, index, bytes(buf), rate=rate, serial=serial or 0, expected_hash=expected_hash)
            self._send_json(res, 200)
        except VlanError as exc:
            status = 409 if exc.code in ("closed", "stale_gen", "not_ready") else 400
            self._send_err(exc.code, status, exc.message)
        except OSError:
            self.close_connection = True


class _HostServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    timeout = 0.25

    def __init__(self, server_address, handler_class, vlan_session: "HostSession"):
        self.vlan_session = vlan_session
        self._slots = threading.BoundedSemaphore(net.MAX_CONCURRENT_REQUESTS)
        super().__init__(server_address, handler_class)

    def get_request(self):
        conn, addr = super().get_request()
        try:
            peer_ip = ipaddress.IPv4Address(addr[0])
        except ipaddress.AddressValueError:
            conn.close()
            raise OSError("Invalid peer address") from None
        # TLS 握手前严格按允许网段过滤 非允许网段立即断开
        if not any(peer_ip in net_obj for net_obj in self.vlan_session._allowed_nets) or self.vlan_session._closed_event.is_set():
            conn.close()
            raise OSError("Peer rejected")
        conn.settimeout(6.0)
        try:
            tls_conn = self.vlan_session._ssl_ctx.wrap_socket(conn, server_side=True, do_handshake_on_connect=False)
        except OSError:
            conn.close()
            raise
        self.vlan_session._track_socket(tls_conn)
        try:
            tls_conn.do_handshake()
        except OSError:
            self.vlan_session._untrack_socket(tls_conn)
            tls_conn.close()
            raise
        return tls_conn, addr

    def process_request(self, request, client_address):
        threading.Thread(
            target=self._process_request_guarded,
            args=(request, client_address),
            daemon=True,
            name="evo-duo-vlan-req",
        ).start()

    def _send_busy_503(self, request) -> None:
        body = json.dumps({"ok": False, "code": "busy", "error": DIAGNOSTIC_MESSAGES["busy"]}, ensure_ascii=False).encode("utf-8")
        resp = (
            f"HTTP/1.1 503 Service Unavailable\r\n"
            f"Content-Type: application/json; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Cache-Control: private, no-store\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("latin-1") + body
        try:
            # 先读走客户端请求头 避免 Windows 关套接字时因未读缓冲触发 RST
            request.settimeout(0.3)
            try:
                request.recv(4096)
            except OSError:
                pass
            request.settimeout(2.0)
            request.sendall(resp)
        except OSError:
            pass

    def _process_request_guarded(self, request, client_address):
        acquired = self._slots.acquire(timeout=self.vlan_session._slot_timeout)
        if not acquired:
            self._send_busy_503(request)
            self.vlan_session._untrack_socket(request)
            net._safe_shutdown_close(request)
            return
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)
            self.vlan_session._untrack_socket(request)
            self._slots.release()

    def handle_error(self, _request, _client_address):
        pass


class HostSession:
    """房主端单端口 Keep-Alive TLS 指纹固定双向分段流会话"""

    role = "host"

    def __init__(
        self,
        ip: str,
        allowed_network=None,
        *,
        ttl: float = net.TTL,
        max_ttl: float = net.MAX_TTL,
        lease: float = net.LEASE_SECONDS,
        allow_loopback: bool = False,
        label: str = "",
        scope=None,
        slot_timeout: float = net.SLOT_ACQUIRE_TIMEOUT,
    ):
        self.ip = str(net._validate_bind_ip(ip, allow_loopback=allow_loopback))
        self._allowed_nets = net.normalize_allowed_networks(allowed_network, self.ip, allow_loopback=allow_loopback)
        self._allowed_network = self._allowed_nets[0]
        self.label, self.scope = str(label or ""), scope
        self._ttl = max(1.0, float(ttl))
        self._max_ttl = max(self._ttl, float(max_ttl))
        self._lease = max(1.0, float(lease))
        self._slot_timeout = max(0.05, float(slot_timeout))
        self._ssl_ctx, self.fingerprint = net._make_tls_context_and_fingerprint(self.ip)
        self._token = secrets.token_urlsafe(24)
        self._auth_bytes = f"Bearer {self._token}".encode("ascii")
        self._lock, self._closed_event, self._active_sockets = threading.Lock(), threading.Event(), set()
        self._stream = stream_mod.StreamController(cancel_event=self._closed_event)
        self._state, self._close_reason, self._auth_failures = "waiting", None, 0
        self._guest_id, self._guest_name, self._last_heartbeat = None, "", None
        now_mono = time.monotonic()
        self._hard_deadline = now_mono + self._max_ttl
        self._deadline = min(now_mono + self._ttl, self._hard_deadline)
        self.expires_at = time.time() + max(0.0, self._deadline - now_mono)
        self._host_meta = self._host_duration = None
        self._host_audio = False
        self._host_audio_note = ""
        self._host_ready = self._guest_ready = False
        self._guest_meta = self._guest_duration = None
        self._guest_audio = False
        self._guest_audio_note = ""
        self._host_gen = 0
        self._guest_gen = 0
        self._sync = net._default_sync()
        self._server = _HostServer((self.ip, 0), _HostHandler, self)
        self.port = int(self._server.server_port)
        self.invite = net.format_invite(self.ip, self.port, self.fingerprint, self._token)
        self._serve_thread = threading.Thread(target=self._serve_loop, name="evo-duo-vlan-host", daemon=True)
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="evo-duo-vlan-watch", daemon=True)
        self._serve_thread.start()
        self._watchdog_thread.start()

    def _track_socket(self, sock) -> None:
        with self._lock:
            closed = self._closed_event.is_set()
            if not closed:
                self._active_sockets.add(sock)
        if closed:
            net._safe_shutdown_close(sock)

    def _untrack_socket(self, sock) -> None:
        with self._lock:
            self._active_sockets.discard(sock)

    def _touch_activity(self, *, renew_ttl: bool = True) -> None:
        now = time.monotonic()
        with self._lock:
            if self._state == "closed":
                return
            if self._state in ("pending_approval", "approved", "ready"):
                self._last_heartbeat = now
            if renew_ttl and self._state in ("approved", "ready"):
                self._deadline = min(now + self._ttl, self._hard_deadline)
                self.expires_at = time.time() + max(0.0, self._deadline - now)

    def _serve_loop(self) -> None:
        while not self._closed_event.is_set():
            try:
                self._server.handle_request()
            except OSError:
                break

    def _watchdog_loop(self) -> None:
        while not self._closed_event.wait(0.25):
            reason, now = None, time.monotonic()
            with self._lock:
                if self._state == "closed":
                    break
                if now >= self._deadline:
                    reason = "expired"
                elif self._state in ("pending_approval", "approved", "ready") and self._last_heartbeat is not None and now - self._last_heartbeat > self._lease:
                    reason = "timeout"
            if reason is not None:
                self.close(reason=reason)
                break

    def _verify_authorization(self, raw_auth: str) -> tuple[bool, bool]:
        with self._lock:
            if self._state == "closed" or not self._auth_bytes:
                return False, False
            expected = self._auth_bytes
        if secrets.compare_digest(raw_auth.encode("latin-1", "ignore"), expected):
            with self._lock:
                if self._state != "closed":
                    self._auth_failures = 0
            return True, False
        with self._lock:
            self._auth_failures += 1
            return False, self._auth_failures >= net.MAX_AUTH_FAILURES

    def _guest_join(self, raw_name) -> dict:
        name = net._safe_name(raw_name, "队友")
        with self._lock:
            if self._state != "waiting":
                raise VlanError("房间已存在连接或已关闭。", code="denied")
            self._state, self._guest_id = "pending_approval", secrets.token_urlsafe(12)
            self._guest_name, self._last_heartbeat = name, time.monotonic()
            return {"ok": True, "guest_id": self._guest_id, "state": self._state, "expires_at": self.expires_at}

    def _guest_state_view(self) -> dict:
        with self._lock:
            if self._state in ("pending_approval", "approved", "ready"):
                self._last_heartbeat = time.monotonic()
            show_host = self._state in ("approved", "ready") and self._host_ready
            stream_snap = self._stream.snapshot()
            return {
                "ok": True,
                "state": self._state,
                "host_ready": self._host_ready,
                "guest_ready": self._guest_ready,
                "host_meta": dict(self._host_meta) if (show_host and self._host_meta is not None) else None,
                "host_duration": self._host_duration if show_host else None,
                "host_audio": self._host_audio if show_host else False,
                "host_audio_note": self._host_audio_note if show_host else "",
                "guest_audio": self._guest_audio,
                "guest_audio_note": self._guest_audio_note,
                "host_gen": self._host_gen,
                "guest_gen": self._guest_gen,
                "clip_gen": self._host_gen + self._guest_gen,
                "pause_transfer": stream_snap["pause_transfer"],
                "pause_by": stream_snap["pause_by"],
                "cap_mbps": stream_snap["cap_mbps"],
                "sync": dict(self._sync),
                "expires_at": self.expires_at,
                "close_reason": self._close_reason,
            }

    def _set_guest_meta(self, meta, duration, *, has_audio: bool = False, audio_note: str = "") -> dict:
        clean_meta = net.sanitize_vlan_meta(meta)
        if not net._is_finite_number(duration) or not (
            recording_share_pack.MIN_CLIP_SECONDS <= float(duration) <= recording_share_pack.MAX_CLIP_SECONDS
        ):
            raise VlanError("访客片段时长需在 30 秒至 5 分钟之间。", code="invalid_clip")
        with self._lock:
            if self._state == "closed":
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            if self._state == "pending_approval":
                raise VlanError("房主尚未同意连接。", code="denied")
            if self._state not in ("approved", "ready"):
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
            self._guest_gen += 1
            guest_gen = self._guest_gen
            self._guest_meta = clean_meta
            self._guest_duration = round(float(duration), 3)
            self._guest_audio = bool(has_audio)
            self._guest_audio_note = str(audio_note or "")[:64]
            self._guest_ready = True
            if self._state == "approved" and self._host_ready:
                self._state = "ready"
            clip_gen = self._host_gen + self._guest_gen
            state = self._state
        self._stream.set_peer_gen(guest_gen)
        self._touch_activity(renew_ttl=True)
        return {"ok": True, "state": state, "guest_gen": guest_gen, "clip_gen": clip_gen}

    def approve(self, allow: bool) -> dict:
        """房主同意或拒绝访客加入请求"""
        if not allow:
            self.close(reason="denied")
            return self.status()
        with self._lock:
            if self._state == "pending_approval":
                self._state, self._last_heartbeat = "approved", time.monotonic()
                if self._host_ready and self._guest_ready:
                    self._state = "ready"
        return self.status()

    def set_host_clip(
        self,
        path,
        meta: dict,
        duration: float,
        *,
        clip_start: float = 0.0,
        ffmpeg: str | None = None,
        game_track: int | None = None,
        has_audio: bool | None = None,
        audio_note: str = "",
        encoder: media.SegmentEncoder | None = None,
    ) -> dict:
        """设置或切换房主分段流片段 支持 ready 态不关房直接换新段"""
        clean_meta = net.sanitize_vlan_meta(meta)
        if not net._is_finite_number(duration) or not (
            recording_share_pack.MIN_CLIP_SECONDS <= float(duration) <= recording_share_pack.MAX_CLIP_SECONDS
        ):
            raise VlanError(DIAGNOSTIC_MESSAGES["invalid_clip"], code="invalid_clip")
        enc = encoder
        if enc is None:
            clip_path = Path(path)
            if not clip_path.is_file():
                raise VlanError(DIAGNOSTIC_MESSAGES["invalid_clip"], code="invalid_clip")
            try:
                enc = media.SegmentEncoder(
                    ffmpeg, clip_path, clip_start=clip_start, clip_duration=float(duration),
                    game_track=game_track, cancel=self._closed_event,
                )
            except media.SegmentError as exc:
                raise VlanError(str(exc), code="invalid_clip") from None
        audio_flag = bool(has_audio) if has_audio is not None else (getattr(enc, "game_track", None) is not None)
        note = str(audio_note or ("仅传纯净游戏声" if audio_flag else "无独立游戏轨，已默认静音防泄语音/音乐"))[:64]
        with self._lock:
            if self._state == "closed":
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            self._host_gen += 1
            host_gen = self._host_gen
            self._host_meta = clean_meta
            self._host_duration = round(float(duration), 3)
            self._host_audio = audio_flag
            self._host_audio_note = note
            self._host_ready = True
            if self._state == "approved" and self._guest_ready:
                self._state = "ready"
        self._stream.set_local_encoder(host_gen, enc)
        self._touch_activity(renew_ttl=True)
        return self.status()

    def get_host_part(self, gen: int, index: int, *, rate: int = 1500, serial: int | None = None) -> dict:
        self._touch_activity(renew_ttl=True)
        with self._lock:
            if self._state != "ready":
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
        return self._stream.get_local_part(gen, index, rate=rate, serial=serial)

    def get_guest_part(self, gen: int, index: int, *, rate: int = 1500, serial: int = 0, timeout: float = stream_mod.PART_WAIT_TIMEOUT) -> dict:
        self._touch_activity(renew_ttl=True)
        with self._lock:
            if self._state != "ready":
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
        return self._stream.request_peer_part(gen, index, rate=rate, serial=serial, timeout=timeout)

    def _store_guest_part(self, gen: int, index: int, data: bytes, *, rate: int = 1500, serial: int = 0, expected_hash: str = "") -> dict:
        self._touch_activity(renew_ttl=True)
        with self._lock:
            if self._state != "ready":
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
        return self._stream.store_peer_part(gen, index, data, rate=rate, serial=serial, expected_hash=expected_hash)

    def update_control(self, *, pause_transfer: bool | None = None, cap_mbps: float | None = None, by: str = "host") -> dict:
        with self._lock:
            if self._state == "closed":
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
        self._touch_activity(renew_ttl=True)
        if cap_mbps is not None:
            self._stream.set_cap(cap_mbps)
        if pause_transfer is not None:
            self._stream.set_pause(bool(pause_transfer), by=by)
        return self._stream.snapshot()

    def update_sync(self, action: str, *, pos=None, rate=None, offset=None, start=None, length=None, by: str = "host") -> dict:
        """更新单调递增的同步播放状态并续期会话"""
        act = str(action or "").strip()
        if act not in net.VALID_SYNC_ACTIONS:
            raise VlanError("不支持的同步操作。", code="invalid_clip")
        if act == "leave":
            self.close(reason="guest_left" if by == "guest" else "closed")
            return self.status()["sync"]
        net.validate_sync_fields(pos=pos, rate=rate, offset=offset, start=start, length=length)
        with self._lock:
            if self._state != "ready":
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
            next_sync = {**self._sync, "seq": self._sync["seq"] + 1, "action": act, "updated_at": time.time(), "by": "guest" if by == "guest" else "host"}
            if act in ("play", "pause"):
                next_sync["playing"] = act == "play"
            for key, val, digits in (("pos", pos, 3), ("rate", rate, None), ("offset", offset, 3), ("start", start, 3), ("length", length, 3)):
                if val is not None:
                    next_sync[key] = float(val) if digits is None else round(float(val), digits)
            self._sync = next_sync
            result = dict(next_sync)
        self._touch_activity(renew_ttl=True)
        return result

    def status(self) -> dict:
        with self._lock:
            stream_snap = self._stream.snapshot()
            return {
                "active": self._state != "closed",
                "role": "host",
                "state": self._state,
                "ip": self.ip,
                "port": self.port,
                "label": self.label,
                "expires_at": self.expires_at,
                "guest_name": self._guest_name,
                "host_ready": self._host_ready,
                "guest_ready": self._guest_ready,
                "host_meta": dict(self._host_meta) if self._host_meta is not None else None,
                "guest_meta": dict(self._guest_meta) if self._guest_meta is not None else None,
                "host_duration": self._host_duration,
                "guest_duration": self._guest_duration,
                "host_audio": self._host_audio,
                "host_audio_note": self._host_audio_note,
                "guest_audio": self._guest_audio,
                "guest_audio_note": self._guest_audio_note,
                "host_gen": self._host_gen,
                "guest_gen": self._guest_gen,
                "clip_gen": self._host_gen + self._guest_gen,
                "has_host_meta": bool(self._host_meta and recording_duo_ext.has_valid_started(self._host_meta)),
                "has_guest_meta": bool(self._guest_meta and recording_duo_ext.has_valid_started(self._guest_meta)),
                "pause_transfer": stream_snap["pause_transfer"],
                "pause_by": stream_snap["pause_by"],
                "cap_mbps": stream_snap["cap_mbps"],
                "cache": {"local": stream_snap["local_cache"], "peer": stream_snap["peer_cache"]},
                "sync": dict(self._sync),
                "close_reason": self._close_reason,
                "error_code": self._close_reason if self._state == "closed" else None,
            }

    def close(self, reason: str = "closed") -> None:
        with self._lock:
            already_closed = self._state == "closed"
            if not already_closed:
                self._state, self._close_reason = "closed", str(reason or "closed")
                self._closed_event.set()
            sockets = list(self._active_sockets)
            self._active_sockets.clear()
            self._host_meta = self._guest_meta = None
            self._host_ready = self._guest_ready = False
            self._token, self._auth_bytes, self.invite = "", b"", ""
        if already_closed and not sockets:
            return
        # 锁外停止流转码并关闭所有套接字 避免持锁阻塞或死锁
        self._stream.close()
        for sock in sockets:
            net._safe_shutdown_close(sock)
        try:
            self._server.server_close()
        except OSError:
            pass
        for t in (self._serve_thread, self._watchdog_thread):
            if threading.current_thread() is not t:
                t.join(timeout=1.5)
