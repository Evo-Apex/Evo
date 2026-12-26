"""虚拟局域网直连访客端指纹固定会话 零落盘流式代理与单槽位管理器"""

from __future__ import annotations

import atexit
import hashlib
import json
import secrets
import socket
import ssl
import threading
from pathlib import Path
from typing import Callable

import recording_duo_ext
import recording_share_pack
from recording_duo_vlan_net import (
    DIAGNOSTIC_MESSAGES,
    HEARTBEAT_INTERVAL,
    MAX_GUEST_UPLOAD_BYTES,
    STREAM_CHUNK_SIZE,
    VALID_SYNC_ACTIONS,
    VlanError,
    _default_sync,
    _is_finite_number,
    _read_http_response_head,
    _run_cleanup_safely,
    _safe_name,
    _safe_shutdown_close,
    parse_invite,
    sanitize_vlan_meta,
    validate_sync_fields,
)


class GuestSession:
    """访客端 TLS 指纹固定直连会话，房主视角流式代理零落盘。"""

    role = "guest"

    def __init__(
        self,
        invite_code: str,
        *,
        name: str = "队友",
        allow_loopback: bool = False,
        connect_timeout: float = 6.0,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
        scope=None,
    ):
        parsed = parse_invite(invite_code, allow_loopback=allow_loopback)
        self.ip = parsed["ip"]
        self.port = int(parsed["port"])
        self.fingerprint = parsed["fingerprint"]
        self._token = parsed["token"]
        self._guest_name = _safe_name(name, "队友")
        self._connect_timeout = max(0.5, float(connect_timeout))
        self._heartbeat_interval = max(0.2, float(heartbeat_interval))
        self.scope = scope

        self._ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self._ssl_ctx.check_hostname = False
        self._ssl_ctx.verify_mode = ssl.CERT_NONE

        self._lock = threading.Lock()
        self._closed_event = threading.Event()
        self._active_sockets: set = set()
        self._heartbeat_thread: threading.Thread | None = None

        self._state = "init"
        self._close_reason: str | None = None
        self._guest_id: str | None = None
        self._expires_at: float | None = None
        self._host_ready = self._guest_ready = False
        self._host_meta: dict | None = None
        self._host_duration: float | None = None
        self._guest_clip_path: Path | None = None
        self._guest_clip_cleanup: Callable[[], None] | None = None
        self._guest_meta: dict | None = None
        self._guest_duration: float | None = None
        self._sync = _default_sync()

    def _track_socket(self, sock) -> None:
        with self._lock:
            closed = self._closed_event.is_set()
            if not closed:
                self._active_sockets.add(sock)
        if closed:
            _safe_shutdown_close(sock)
            raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")

    def _untrack_socket(self, sock) -> None:
        with self._lock:
            self._active_sockets.discard(sock)

    def _open_pinned_socket(self, *, timeout: float | None = None):
        eff_timeout = self._connect_timeout if timeout is None else float(timeout)
        raw_sock = tls_sock = None
        try:
            raw_sock = socket.create_connection((self.ip, self.port), timeout=eff_timeout)
            raw_sock.settimeout(eff_timeout)
            tls_sock = self._ssl_ctx.wrap_socket(raw_sock, server_hostname=self.ip)
            raw_sock = None
            # 此处有意为之 发送任何 HTTP 字节或口令前先完成证书指纹比对
            peer_der = tls_sock.getpeercert(binary_form=True) or b""
            actual_fp = hashlib.sha256(peer_der).hexdigest()
            if not secrets.compare_digest(actual_fp, self.fingerprint):
                _safe_shutdown_close(tls_sock)
                raise VlanError(DIAGNOSTIC_MESSAGES["fingerprint_mismatch"], code="fingerprint_mismatch")
            return tls_sock
        except VlanError:
            raise
        except (socket.timeout, TimeoutError):
            for s in (tls_sock, raw_sock):
                if s is not None:
                    _safe_shutdown_close(s)
            raise VlanError(DIAGNOSTIC_MESSAGES["timeout"], code="timeout") from None
        except OSError:
            for s in (tls_sock, raw_sock):
                if s is not None:
                    _safe_shutdown_close(s)
            raise VlanError(DIAGNOSTIC_MESSAGES["refused"], code="refused") from None

    def _request_raw(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        file_path: Path | None = None,
        file_size: int | None = None,
        stream: bool = False,
        timeout: float | None = None,
    ):
        with self._lock:
            token, closed = self._token, self._closed_event.is_set()
        if closed or not token:
            raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
        sock = self._open_pinned_socket(timeout=timeout)
        self._track_socket(sock)
        close_after = True
        try:
            req_headers = {"Host": f"{self.ip}:{self.port}", "Authorization": f"Bearer {token}", "Connection": "close"}
            if headers:
                req_headers.update(headers)
            if file_path is not None:
                req_headers["Content-Length"] = str(int(file_size or 0))
            elif body is not None:
                req_headers["Content-Length"] = str(len(body))
            head = f"{method} {path} HTTP/1.1\r\n" + "".join(
                f"{k}: {v}\r\n" for k, v in req_headers.items()
            ) + "\r\n"
            sock.sendall(head.encode("latin-1"))
            if file_path is not None:
                with open(file_path, "rb") as src:
                    while True:
                        if self._closed_event.is_set():
                            raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
                        chunk = src.read(STREAM_CHUNK_SIZE)
                        if not chunk:
                            break
                        sock.sendall(chunk)
            elif body:
                sock.sendall(body)
            status, resp_headers, leftover = _read_http_response_head(sock)
            cl_raw = resp_headers.get("content-length")
            if not stream:
                chunks, total = ([leftover] if leftover else []), len(leftover)
                if method == "HEAD":
                    data = b""
                elif cl_raw is not None and cl_raw.isdigit():
                    target = int(cl_raw)
                    while total < target:
                        chunk = sock.recv(min(STREAM_CHUNK_SIZE, target - total))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                    data = b"".join(chunks)
                else:
                    while True:
                        chunk = sock.recv(STREAM_CHUNK_SIZE)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    data = b"".join(chunks)
                return status, resp_headers, data

            expected = 0 if method == "HEAD" else (int(cl_raw) if (cl_raw is not None and cl_raw.isdigit()) else None)
            closed_flag, close_lock = {"done": False}, threading.Lock()

            def _close_stream():
                with close_lock:
                    if closed_flag["done"]:
                        return
                    closed_flag["done"] = True
                self._untrack_socket(sock)
                _safe_shutdown_close(sock)

            def _iter_chunks():
                try:
                    sent = 0
                    if expected == 0:
                        return
                    if leftover:
                        piece = leftover if expected is None else leftover[:expected]
                        if piece:
                            sent += len(piece)
                            yield piece
                    while expected is None or sent < expected:
                        if self._closed_event.is_set():
                            break
                        want = STREAM_CHUNK_SIZE if expected is None else min(STREAM_CHUNK_SIZE, expected - sent)
                        chunk = sock.recv(want)
                        if not chunk:
                            break
                        sent += len(chunk)
                        yield chunk
                except OSError:
                    return
                finally:
                    _close_stream()

            close_after = False
            return status, resp_headers, _iter_chunks(), _close_stream
        except VlanError:
            raise
        except (socket.timeout, TimeoutError):
            raise VlanError(DIAGNOSTIC_MESSAGES["timeout"], code="timeout") from None
        except OSError:
            raise VlanError(DIAGNOSTIC_MESSAGES["refused"], code="refused") from None
        finally:
            if close_after:
                self._untrack_socket(sock)
                _safe_shutdown_close(sock)

    def _request_json(self, method: str, path: str, payload: dict | None = None, *, timeout: float | None = None) -> dict:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json; charset=utf-8"} if body is not None else None
        status, _resp_headers, data = self._request_raw(method, path, body=body, headers=headers, timeout=timeout)
        parsed = {}
        if data:
            try:
                parsed = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                parsed = {}
        if 200 <= status < 300:
            return parsed if isinstance(parsed, dict) else {"ok": True}
        code = str(parsed.get("code") or "") if isinstance(parsed, dict) else ""
        message = str(parsed.get("error") or "") if isinstance(parsed, dict) else ""
        if not code:
            code = "unauthorized" if status == 401 else ("denied" if status == 403 else "not_ready")
        raise VlanError(message or DIAGNOSTIC_MESSAGES.get(code), code=code)

    def _apply_state_snapshot(self, snap: dict) -> None:
        with self._lock:
            if self._state == "closed":
                return
            if isinstance(snap.get("state"), str):
                self._state = snap["state"]
            if "host_ready" in snap:
                self._host_ready = bool(snap["host_ready"])
            if "guest_ready" in snap:
                self._guest_ready = bool(snap["guest_ready"])
            if snap.get("host_meta") is not None:
                try:
                    self._host_meta = sanitize_vlan_meta(snap["host_meta"])
                except VlanError:
                    self._host_meta = None
            if snap.get("host_duration") is not None and _is_finite_number(snap["host_duration"]):
                self._host_duration = round(float(snap["host_duration"]), 3)
            if isinstance(snap.get("sync"), dict):
                self._sync = dict(snap["sync"])
            if snap.get("expires_at") is not None and _is_finite_number(snap["expires_at"]):
                self._expires_at = float(snap["expires_at"])
            if snap.get("close_reason"):
                self._close_reason = str(snap["close_reason"])

    def _heartbeat_loop(self) -> None:
        failures = 0
        while not self._closed_event.wait(self._heartbeat_interval):
            try:
                snap = self._request_json("GET", "/vlan/state", timeout=min(self._connect_timeout, 5.0))
                failures = 0
                self._apply_state_snapshot(snap)
                if snap.get("state") == "closed":
                    self.close(reason=str(snap.get("close_reason") or "closed"), notify_host=False)
                    break
            except VlanError as exc:
                if exc.code in ("unauthorized", "locked", "denied", "fingerprint_mismatch", "closed"):
                    self.close(reason=exc.code, notify_host=False)
                    break
                failures += 1
                if failures >= 3:
                    self.close(reason=exc.code or "timeout", notify_host=False)
                    break

    def connect(self) -> dict:
        """完成证书指纹校验并向房主提交加入请求，随后启动后台心跳。"""
        res = self._request_json("POST", "/vlan/join", {"name": self._guest_name})
        with self._lock:
            self._state = str(res.get("state") or "pending_approval")
            self._guest_id = str(res.get("guest_id") or "")
            if res.get("expires_at") is not None and _is_finite_number(res["expires_at"]):
                self._expires_at = float(res["expires_at"])
        self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, name="evo-duo-vlan-hb", daemon=True)
        self._heartbeat_thread.start()
        return self.status()

    def confirm_and_upload_clip(
        self, clip_path, duo_meta: dict, duration: float, *, cleanup: Callable[[], None] | None = None,
    ) -> dict:
        """向房主提交脱敏元数据并分块上传本端已确认的视频片段。"""
        stored = False
        try:
            clean_meta, path = sanitize_vlan_meta(duo_meta), Path(clip_path)
            if not path.is_file() or not _is_finite_number(duration) or float(duration) < recording_share_pack.MIN_CLIP_SECONDS:
                raise VlanError(DIAGNOSTIC_MESSAGES["invalid_clip"], code="invalid_clip")
            file_size = path.stat().st_size
            if file_size <= 0 or file_size > MAX_GUEST_UPLOAD_BYTES:
                raise VlanError(DIAGNOSTIC_MESSAGES["invalid_clip"], code="invalid_clip")
            with self._lock:
                state = self._state
            if state == "pending_approval":
                self._apply_state_snapshot(self._request_json("GET", "/vlan/state"))
                with self._lock:
                    state = self._state
            if state not in ("approved", "ready"):
                raise VlanError("房主尚未同意连接或会话已关闭。", code="not_ready")
            self._request_json("POST", "/vlan/guest-meta", {"meta": clean_meta, "duration": round(float(duration), 3)})
            status, _headers, data = self._request_raw(
                "PUT", "/vlan/media/guest", headers={"Content-Type": "video/mp4"},
                file_path=path, file_size=file_size, timeout=300.0,
            )
            if not (200 <= status < 300):
                parsed = {}
                if data:
                    try:
                        parsed = json.loads(data.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        parsed = {}
                code = str(parsed.get("code") or "invalid_clip")
                raise VlanError(str(parsed.get("error") or DIAGNOSTIC_MESSAGES.get(code)), code=code)
            with self._lock:
                if self._state == "closed":
                    raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
                old_cleanup = self._guest_clip_cleanup
                self._guest_clip_path, self._guest_clip_cleanup = path, cleanup
                self._guest_meta, self._guest_duration, self._guest_ready = clean_meta, round(float(duration), 3), True
                stored = True
            if old_cleanup is not None and old_cleanup is not cleanup:
                _run_cleanup_safely(old_cleanup)
            self._apply_state_snapshot(self._request_json("GET", "/vlan/state"))
            return self.status()
        finally:
            if not stored and cleanup is not None:
                _run_cleanup_safely(cleanup)

    def stream_host_media(self, range_header: str | None = None, *, method: str = "GET"):
        """通过指纹固定 TLS 代理房主视角视频流，不在访客磁盘写入任何字节。"""
        with self._lock:
            state = self._state
        if state != "ready":
            raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
        req_headers = {"Range": range_header} if range_header else {}
        return self._request_raw(method.upper(), "/vlan/media/host", headers=req_headers, stream=True, timeout=30.0)

    def send_sync(self, action: str, *, pos=None, rate=None, offset=None, start=None, length=None) -> dict:
        """向房主发送同步控制指令。"""
        act = str(action or "").strip()
        if act not in VALID_SYNC_ACTIONS:
            raise VlanError("不支持的同步操作。", code="invalid_clip")
        if act == "leave":
            self.close(reason="guest_left", notify_host=True)
            return self.status()["sync"]
        validate_sync_fields(pos=pos, rate=rate, offset=offset, start=start, length=length)
        payload: dict = {"action": act}
        for key, val in (("pos", pos), ("rate", rate), ("offset", offset), ("start", start), ("length", length)):
            if val is not None:
                payload[key] = float(val)
        res = self._request_json("POST", "/vlan/sync", payload)
        if isinstance(res.get("sync"), dict):
            with self._lock:
                self._sync = dict(res["sync"])
            return dict(res["sync"])
        return self.status()["sync"]

    def get_local_paths(self) -> tuple[Path | None, Path | None]:
        with self._lock:
            return None, self._guest_clip_path

    def status(self) -> dict:
        with self._lock:
            return {
                "active": self._state != "closed", "role": "guest", "state": self._state,
                "ip": self.ip, "port": self.port, "label": "", "expires_at": self._expires_at,
                "host_ready": self._host_ready, "guest_ready": self._guest_ready,
                "host_meta": dict(self._host_meta) if self._host_meta is not None else None,
                "guest_meta": dict(self._guest_meta) if self._guest_meta is not None else None,
                "host_duration": self._host_duration, "guest_duration": self._guest_duration,
                "has_host_meta": bool(self._host_meta and recording_duo_ext.has_valid_started(self._host_meta)),
                "has_guest_meta": bool(self._guest_meta and recording_duo_ext.has_valid_started(self._guest_meta)),
                "sync": dict(self._sync), "close_reason": self._close_reason,
                "error_code": self._close_reason if self._state == "closed" else None,
            }

    def close(self, reason: str = "closed", *, notify_host: bool = True) -> None:
        with self._lock:
            already_closed = self._state == "closed"
            should_notify = bool(
                notify_host and not already_closed and self._token
                and self._state in ("pending_approval", "approved", "ready")
            )
            token_snapshot = self._token
        if should_notify and token_snapshot:
            try:
                self._request_json("POST", "/vlan/sync", {"action": "leave"}, timeout=1.5)
            except VlanError:
                pass
        with self._lock:
            if not already_closed:
                self._state, self._close_reason = "closed", str(reason or "closed")
                self._closed_event.set()
            sockets = list(self._active_sockets)
            self._active_sockets.clear()
            guest_cleanup, self._guest_clip_cleanup = self._guest_clip_cleanup, None
            self._guest_clip_path = self._host_meta = self._guest_meta = None
            self._host_ready = self._guest_ready = False
            self._token = ""
            hb_thread, self._heartbeat_thread = self._heartbeat_thread, None
        # 此处有意为之 锁外关闭套接字 等待心跳退出并清理临时目录 避免持锁阻塞或死锁
        for sock in sockets:
            _safe_shutdown_close(sock)
        if hb_thread is not None and threading.current_thread() is not hb_thread:
            hb_thread.join(timeout=1.5)
        _run_cleanup_safely(guest_cleanup)


class VlanManager:
    """进程级单槽位直连会话管理器，绑定账号作用域并在退出时自动回收。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._session = None
        self._scope = None
        atexit.register(self.close, "shutdown")

    def set(self, session, scope) -> None:
        with self._lock:
            old, self._session, self._scope = self._session, session, scope
        # 此处有意为之 锁外关闭旧会话 避免持锁阻塞或死锁
        if old is not None and old is not session:
            old.close(reason="replaced")

    def get(self, scope=None):
        stale = None
        with self._lock:
            sess, saved_scope = self._session, self._scope
            if sess is None:
                return None
            if scope is not None and saved_scope != scope:
                stale, self._session, self._scope = sess, None, None
        # 此处有意为之 锁外立即关闭跨作用域旧会话 避免幽灵监听端口残留
        if stale is not None:
            stale.close(reason="account_changed")
            return None
        return sess

    def close(self, reason: str = "closed") -> None:
        with self._lock:
            sess, self._session, self._scope = self._session, None, None
        if sess is not None:
            sess.close(reason=reason)
