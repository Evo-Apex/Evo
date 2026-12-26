"""虚拟局域网直连房主端片段准备 单端口 HTTPS 监听与会话状态管理"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import secrets
import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

import highlights
import recorder
import recording_duo_ext
import recording_duo_vlan_net as net
import recording_share_pack
from recording_duo_vlan_net import DIAGNOSTIC_MESSAGES, VlanError


def _encode_vlan_clip(ffmpeg, src_mp4: Path, part: Path, window: dict, quality: str, tracks, cancel) -> None:
    if quality == "lossless":
        args = [
            "-nostdin", "-y", "-loglevel", "error",
            "-ss", f"{window['cut_start']:.6f}", "-to", f"{window['cut_end']:.6f}",
            "-protocol_whitelist", "file", "-i", str(src_mp4),
            "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-copypriorss", "0", "-map_metadata", "-1",
            *recorder.track_title_args(tracks), "-movflags", "+faststart", "-f", "mp4", str(part),
        ]
        code, err = recording_share_pack._run_ffmpeg_cancellable(ffmpeg, args, cancel=cancel, timeout=600)
        if code != 0 or not part.is_file() or part.stat().st_size == 0:
            raise VlanError(f"无损截取片段失败（{recording_share_pack._last_err_line(err) or code}）", code="invalid_clip")
        return
    candidates = recording_share_pack.compact_encoder_candidates(ffmpeg)
    if not candidates:
        raise VlanError("当前设备未检测到可用的硬件 H.264 编码器，请改用「原画无损」。", code="invalid_clip")
    last_err = ""
    for enc in candidates:
        args = recording_share_pack.build_compact_args(
            enc, src_mp4, part, cut_start=window["cut_start"], cut_end=window["cut_end"], audio_tracks=tracks,
        )
        code, err = recording_share_pack._run_ffmpeg_cancellable(ffmpeg, args, cancel=cancel, timeout=600)
        if code == 0 and part.is_file() and part.stat().st_size > 0:
            return
        last_err = recording_share_pack._last_err_line(err) or str(code)
        part.unlink(missing_ok=True)
    raise VlanError(f"硬件压缩片段失败（{last_err or '无可用编码器'}），请改用「原画无损」。", code="invalid_clip")


def prepare_vlan_clip(
    mp4_path, raw_meta, *, ffmpeg=None, start: float = 0.0, length: float = 90.0, quality: str = "lossless", cancel=None,
) -> dict:
    """准备待共享或上传的直连视频片段及脱敏元数据，原画整片直接只读复用不复制。"""
    if quality not in recording_share_pack.VALID_QUALITIES:
        raise VlanError("不支持的画质选项。", code="invalid_clip")
    if not net._is_finite_number(start) or float(start) < 0.0:
        raise VlanError("片段起点无效。", code="invalid_clip")
    if not net._is_finite_number(length) or not (recording_share_pack.MIN_CLIP_SECONDS <= float(length) <= recording_share_pack.MAX_CLIP_SECONDS):
        raise VlanError("直连片段时长需在 30 秒至 5 分钟之间。", code="invalid_clip")
    tmp_dir: Path | None = None
    try:
        src_mp4 = recording_share_pack._validate_local_file(mp4_path, label="录像文件")
        duration = recorder.mp4_duration(src_mp4)
        if duration is None or not math.isfinite(duration) or duration < recording_share_pack.MIN_CLIP_SECONDS:
            raise VlanError("录像不足 30 秒或无法读取时长，无法用于直连复盘。", code="invalid_clip")
        keyframes = highlights.keyframe_times(src_mp4) if quality == "lossless" else None
        if quality == "lossless" and not keyframes and ffmpeg:
            keyframes = highlights.keyframes(ffmpeg, src_mp4)
        window = recording_share_pack.compute_clip_window(
            duration, start=float(start), length=float(length), mode="clip", pad=0.0, keyframes=keyframes,
        )
        need_ffmpeg = quality == "compact" or not (window["cut_start"] <= 1e-6 and window["cut_end"] >= duration - 1e-3)
        raw_audio = raw_meta.get("audio") if isinstance(raw_meta, dict) else None
        raw_tracks = raw_audio.get("tracks") if isinstance(raw_audio, dict) else None
        valid_tracks = list(raw_tracks) if raw_tracks in recording_share_pack.VALID_AUDIO_TRACKS else None
        clip_path = src_mp4
        if need_ffmpeg:
            if not ffmpeg:
                raise VlanError("找不到录像要用的组件（ffmpeg），无法截取或压缩片段。", code="invalid_clip")
            tmp_dir = Path(tempfile.mkdtemp(prefix="evo-duo-vlan-clip-"))
            clip_path = tmp_dir / "clip.mp4"
            _encode_vlan_clip(ffmpeg, src_mp4, clip_path, window, quality, valid_tracks, cancel)
        clip_size = clip_path.stat().st_size
        if clip_size <= 0 or clip_size > net.MAX_GUEST_UPLOAD_BYTES:
            msg = "生成的片段为空文件，请重新选择范围。" if clip_size <= 0 else "片段超过 256 MB 上限，请缩短片段或改用「省流量 720p30」。"
            raise VlanError(msg, code="invalid_clip")
        clip_duration = recorder.mp4_duration(clip_path)
        if clip_duration is None or not math.isfinite(clip_duration) or clip_duration < recording_share_pack.MIN_CLIP_SECONDS:
            raise VlanError("准备后的有效片段不足 30 秒，请放宽选段范围。", code="invalid_clip")
        video_size = recording_share_pack._probe_video_size(ffmpeg, clip_path) if (need_ffmpeg and quality == "compact" and ffmpeg) else None
        clip_range = [window["selected_start"], window["selected_end"]]
        has_meta = recording_duo_ext.has_valid_started(raw_meta)
        if has_meta:
            duo_meta = recording_share_pack.build_duo_meta(
                raw_meta, cut_start=window["cut_start"], clip_range=clip_range,
                clip_duration=clip_duration, video_size=video_size, keep_audio_tracks=bool(valid_tracks),
            )
        else:
            duo_meta = {
                "format": recording_share_pack.PACK_FORMAT, "schema_version": recording_share_pack.SUPPORTED_SCHEMA_VERSION,
                "min_evo_version": recording_share_pack.MIN_EVO_VERSION, "clip_range": clip_range, "match": {}, "events": [],
            }
            if valid_tracks:
                duo_meta["audio"] = {"tracks": valid_tracks}
            resolved_size = recording_share_pack._valid_size(video_size)
            if resolved_size is not None:
                duo_meta["size"] = resolved_size
        duo_meta = net.sanitize_vlan_meta(duo_meta)
    except BaseException as exc:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if isinstance(exc, recording_share_pack.PackError):
            raise VlanError(str(exc), code="invalid_clip") from None
        raise
    cleanup: Callable[[], None] | None = None
    if tmp_dir is not None:
        cleaned_dir, cleanup_lock, cleaned = tmp_dir, threading.Lock(), {"done": False}
        def _cleanup_dir():
            with cleanup_lock:
                if cleaned["done"]:
                    return
                cleaned["done"] = True
            shutil.rmtree(cleaned_dir, ignore_errors=True)
        cleanup = _cleanup_dir
    return {"path": clip_path, "meta": duo_meta, "duration": round(float(clip_duration), 3), "size": int(clip_size), "has_meta": has_meta, "cleanup": cleanup}


class _HostHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def _send_headers(self, status: int, headers: list[tuple[str, str]]) -> None:
        self.send_response(status)
        for key, value in (*headers, ("Cache-Control", "private, no-store"), ("Connection", "close")):
            self.send_header(key, value)
        self.end_headers()

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(status, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body)))])
        if self.command != "HEAD":
            self.wfile.write(body)
            self.wfile.flush()

    def _send_err(self, code: str, status: int, message: str | None = None) -> None:
        self._send_json({"ok": False, "code": code, "error": message or DIAGNOSTIC_MESSAGES.get(code, DIAGNOSTIC_MESSAGES["closed"])}, status)

    def _auth_and_origin_ok(self) -> bool:
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        if self.headers.get("Origin"):
            self._send_err("unauthorized", 403, "拒绝来自浏览器的跨站请求。")
            return False
        ok, locked = session._verify_authorization(self.headers.get("Authorization", ""))
        if ok:
            return True
        self._send_err("locked" if locked else "unauthorized", 403 if locked else 401)
        if locked:
            session.close(reason="locked")
        return False

    def _parse_content_length(self, missing_msg: str, invalid_msg: str) -> int | None:
        raw_cl = self.headers.get("Content-Length")
        if raw_cl is None:
            self._send_err("invalid_clip", 411, missing_msg)
            return None
        try:
            return int(raw_cl.strip())
        except ValueError:
            self._send_err("invalid_clip", 400, invalid_msg)
            return None

    def _read_json_body(self) -> dict | None:
        cl = self._parse_content_length("请求缺少内容长度。", "内容长度无效。")
        if cl is None:
            return None
        if cl < 0 or cl > net.MAX_JSON_BYTES:
            self._send_err("invalid_clip", 413, "请求体超出限制。")
            return None
        try:
            parsed = json.loads((self.rfile.read(cl) if cl > 0 else b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_err("invalid_clip", 400, "请求 JSON 格式无效。")
            return None
        if not isinstance(parsed, dict):
            self._send_err("invalid_clip", 400, "请求体必须为 JSON 对象。")
            return None
        return parsed

    def _dispatch(self, routes: dict[str, Callable[[], None]]) -> None:
        self.close_connection = True
        if not self._auth_and_origin_ok():
            return
        handler = routes.get(self.path.split("?", 1)[0])
        handler() if handler else self._send_err("closed", 404, "接口不存在。")

    def do_GET(self):
        s = self.server.vlan_session  # type: ignore[attr-defined]
        self._dispatch({"/vlan/state": lambda: self._send_json(s._guest_state_view(), 200), "/vlan/media/host": lambda: self._handle_host_media(head_only=False)})

    def do_HEAD(self):
        self._dispatch({"/vlan/media/host": lambda: self._handle_host_media(head_only=True)})

    def do_POST(self):
        self._dispatch({"/vlan/join": self._handle_join, "/vlan/guest-meta": self._handle_guest_meta, "/vlan/sync": self._handle_sync})

    def do_PUT(self):
        self._dispatch({"/vlan/media/guest": self._handle_guest_upload})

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
            lambda p: self.server.vlan_session._set_guest_meta(p.get("meta"), p.get("duration")),  # type: ignore[attr-defined]
            lambda e: 403 if e.code == "denied" else (409 if e.code == "not_ready" else 400),
        )

    def _handle_guest_upload(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        cl = self._parse_content_length("上传缺少文件长度。", "上传文件长度无效。")
        if cl is None:
            return
        if cl <= 0 or cl > net.MAX_GUEST_UPLOAD_BYTES:
            self._send_err("invalid_clip", 400 if cl <= 0 else 413, "上传文件不能为空。" if cl <= 0 else "访客片段超过 256 MB 上限。")
            return
        tmp_dir, part_path, final_path, err = session._begin_guest_upload()
        if err is not None:
            self._send_err(err.code, 403 if err.code == "denied" else 409, err.message)
            return
        discard_dir = False
        try:
            self.connection.settimeout(30.0)
            # 此处有意为之 锁外按 256 KB 分块流式落盘 避免持锁阻塞状态与心跳
            remaining = cl
            with open(part_path, "wb") as dst:
                while remaining > 0:
                    if session._closed_event.is_set():
                        discard_dir = True
                        raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
                    chunk = self.rfile.read(min(net.STREAM_CHUNK_SIZE, remaining))
                    if not chunk:
                        raise VlanError("上传流提前中断。", code="invalid_clip")
                    dst.write(chunk)
                    remaining -= len(chunk)
            duration = recorder.mp4_duration(part_path)
            if duration is None or not math.isfinite(duration) or duration < recording_share_pack.MIN_CLIP_SECONDS:
                raise VlanError("上传的视频不足 30 秒或已损坏。", code="invalid_clip")
            os.replace(part_path, final_path)
            res, stale = session._finish_guest_upload(final_path, cl, float(duration))
            if stale:
                discard_dir = True
                self._send_err("closed", 409)
            else:
                self._send_json(res, 200)
        except (VlanError, OSError) as exc:
            part_path.unlink(missing_ok=True)
            session._abort_guest_upload()
            if discard_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            self._send_err(
                exc.code if isinstance(exc, VlanError) else "invalid_clip",
                (409 if exc.code == "closed" else 400) if isinstance(exc, VlanError) else 500,
                exc.message if isinstance(exc, VlanError) else "写入临时视频失败。",
            )

    def _handle_host_media(self, *, head_only: bool):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        host_path = session._host_media_path()
        if host_path is None:
            self._send_err("not_ready", 409)
            return
        try:
            size = host_path.stat().st_size
        except OSError:
            self._send_err("not_ready", 404, "房主视频暂不可用。")
            return
        parsed = net._parse_byte_range(self.headers.get("Range"), size)
        if parsed is None:
            return self._send_headers(416, [("Accept-Ranges", "bytes"), ("Content-Range", f"bytes */{size}")])
        status, start, length = parsed
        headers = [("Content-Type", "video/mp4"), ("Accept-Ranges", "bytes"), ("Content-Length", str(length))]
        if status == 206:
            headers.append(("Content-Range", f"bytes {start}-{start + length - 1}/{size}"))
        self._send_headers(status, headers)
        if head_only or length == 0:
            return
        # 此处有意为之 锁外按 256 KB 分块流式读取房主视频 避免持锁阻塞
        try:
            self.connection.settimeout(30.0)
            with open(host_path, "rb") as src:
                src.seek(start)
                remaining = length
                while remaining > 0 and not session._closed_event.is_set():
                    chunk = src.read(min(net.STREAM_CHUNK_SIZE, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except OSError:
            return

    def _handle_sync(self):
        session: HostSession = self.server.vlan_session  # type: ignore[attr-defined]
        def _run(p: dict) -> dict:
            action = str(p.get("action") or "").strip()
            if action == "leave":
                session.close(reason="guest_left")
                return {"ok": True, "state": "closed", "close_reason": "guest_left"}
            return {"ok": True, "sync": session.update_sync(action, pos=p.get("pos"), rate=p.get("rate"), offset=p.get("offset"), start=p.get("start"), length=p.get("length"), by="guest")}
        self._call_json(_run, lambda e: 409 if e.code == "not_ready" else 400)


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
        # 此处有意为之 TLS 握手前校验来源网段 非允许网段立即断开
        if peer_ip not in self.vlan_session._allowed_network or self.vlan_session._closed_event.is_set():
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
        if not self._slots.acquire(blocking=False):
            self.vlan_session._untrack_socket(request)
            net._safe_shutdown_close(request)
            return
        threading.Thread(target=self._process_request_guarded, args=(request, client_address), daemon=True, name="evo-duo-vlan-req").start()

    def _process_request_guarded(self, request, client_address):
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
    """房主端单端口 HTTPS/TLS 指纹固定直连会话。"""

    role = "host"

    def __init__(self, ip: str, allowed_network, *, ttl: float = net.TTL, lease: float = net.LEASE_SECONDS, allow_loopback: bool = False, label: str = "", scope=None):
        self.ip = str(net._validate_bind_ip(ip, allow_loopback=allow_loopback))
        self._allowed_network = allowed_network if isinstance(allowed_network, ipaddress.IPv4Network) else ipaddress.IPv4Network(str(allowed_network), strict=False)
        self.label, self.scope = str(label or ""), scope
        self._ttl, self._lease = max(1.0, float(ttl)), max(1.0, float(lease))
        self._ssl_ctx, self.fingerprint = net._make_tls_context_and_fingerprint(self.ip)
        self._token = secrets.token_urlsafe(24)
        self._auth_bytes = f"Bearer {self._token}".encode("ascii")
        self._lock, self._closed_event, self._active_sockets = threading.Lock(), threading.Event(), set()
        self._state, self._close_reason, self._auth_failures = "waiting", None, 0
        self._guest_id, self._guest_name, self._last_heartbeat = None, "", None
        self._deadline, self.expires_at = time.monotonic() + self._ttl, time.time() + self._ttl
        self._host_clip_path = self._host_clip_cleanup = self._host_meta = self._host_duration = None
        self._host_ready = self._guest_uploading = self._guest_ready = False
        self._guest_tmp_dir = self._guest_clip_path = self._guest_meta = self._guest_duration = None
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
            return {
                "ok": True, "state": self._state, "host_ready": self._host_ready, "guest_ready": self._guest_ready,
                "host_meta": dict(self._host_meta) if (show_host and self._host_meta is not None) else None,
                "host_duration": self._host_duration if show_host else None,
                "sync": dict(self._sync), "expires_at": self.expires_at, "close_reason": self._close_reason,
            }

    def _guest_state_error(self, *, allow_ready: bool = True) -> VlanError | None:
        if self._state == "closed":
            return VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
        if self._state == "pending_approval":
            return VlanError("房主尚未同意连接。", code="denied")
        if self._state not in (("approved", "ready") if allow_ready else ("approved",)):
            return VlanError(DIAGNOSTIC_MESSAGES["not_ready"] if allow_ready else "当前状态不允许上传片段。", code="not_ready")
        return None

    def _set_guest_meta(self, meta, duration) -> dict:
        clean_meta = net.sanitize_vlan_meta(meta)
        if not net._is_finite_number(duration) or float(duration) < recording_share_pack.MIN_CLIP_SECONDS:
            raise VlanError("访客片段时长无效或不足 30 秒。", code="invalid_clip")
        with self._lock:
            err = self._guest_state_error(allow_ready=True)
            if err is not None:
                raise err
            self._guest_meta, self._guest_duration, self._last_heartbeat = clean_meta, round(float(duration), 3), time.monotonic()
            return {"ok": True, "state": self._state}

    def _begin_guest_upload(self) -> tuple[Path | None, Path | None, Path | None, VlanError | None]:
        with self._lock:
            err = self._guest_state_error(allow_ready=False)
            if err is not None:
                return None, None, None, err
            if self._guest_uploading or self._guest_ready:
                return None, None, None, VlanError("访客片段正在上传或已完成上传。", code="not_ready")
            self._guest_uploading, self._last_heartbeat = True, time.monotonic()
            existing_dir = self._guest_tmp_dir
        if existing_dir is None:
            created_dir, stale = Path(tempfile.mkdtemp(prefix="evo-duo-vlan-host-")), None
            with self._lock:
                self._guest_uploading, stale = (False, created_dir) if self._state == "closed" else (True, None)
                if stale is None:
                    self._guest_tmp_dir = existing_dir = created_dir
            # 此处有意为之 锁外清理刚创建的临时目录 避免持锁阻塞
            if stale is not None:
                shutil.rmtree(stale, ignore_errors=True)
                return None, None, None, VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
        return existing_dir, existing_dir / "guest.mp4.part", existing_dir / "guest.mp4", None

    def _abort_guest_upload(self) -> None:
        with self._lock:
            self._guest_uploading = False

    def _finish_guest_upload(self, final_path: Path, size: int, duration: float) -> tuple[dict, bool]:
        with self._lock:
            self._guest_uploading = False
            if self._state == "closed":
                return {}, True
            self._guest_clip_path, self._guest_duration = final_path, round(float(duration), 3)
            self._guest_ready, self._last_heartbeat = True, time.monotonic()
            if self._state == "approved" and self._host_ready:
                self._state = "ready"
            return {"ok": True, "state": self._state, "size": int(size), "duration": self._guest_duration}, False

    def _host_media_path(self) -> Path | None:
        with self._lock:
            if self._state != "ready" or self._host_clip_path is None:
                return None
            self._last_heartbeat = time.monotonic()
            return self._host_clip_path

    def approve(self, allow: bool) -> dict:
        """房主同意或拒绝访客加入请求。"""
        if not allow:
            self.close(reason="denied")
            return self.status()
        with self._lock:
            if self._state == "pending_approval":
                self._state, self._last_heartbeat = "approved", time.monotonic()
        return self.status()

    def set_host_clip(self, path, meta: dict, duration: float, *, cleanup: Callable[[], None] | None = None) -> dict:
        """设置房主已确认的本端片段与脱敏元数据。"""
        clean_meta, clip_path = net.sanitize_vlan_meta(meta), Path(path)
        if not clip_path.is_file() or not net._is_finite_number(duration) or float(duration) < recording_share_pack.MIN_CLIP_SECONDS:
            net._run_cleanup_safely(cleanup)
            raise VlanError(DIAGNOSTIC_MESSAGES["invalid_clip"], code="invalid_clip")
        old_cleanup, closed = None, False
        with self._lock:
            if self._state == "closed":
                closed = True
            else:
                old_cleanup, self._host_clip_path, self._host_clip_cleanup = self._host_clip_cleanup, clip_path, cleanup
                self._host_meta, self._host_duration, self._host_ready = clean_meta, round(float(duration), 3), True
                if self._state == "approved" and self._guest_ready:
                    self._state = "ready"
        # 此处有意为之 锁外清理旧片段或被拒片段临时目录 避免持锁阻塞
        if closed:
            net._run_cleanup_safely(cleanup)
            raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
        if old_cleanup is not None and old_cleanup is not cleanup:
            net._run_cleanup_safely(old_cleanup)
        return self.status()

    def update_sync(self, action: str, *, pos=None, rate=None, offset=None, start=None, length=None, by: str = "host") -> dict:
        """更新单调递增的同步播放状态。"""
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
            self._last_heartbeat = time.monotonic()
            next_sync = {**self._sync, "seq": self._sync["seq"] + 1, "action": act, "updated_at": time.time(), "by": "guest" if by == "guest" else "host"}
            if act in ("play", "pause"):
                next_sync["playing"] = act == "play"
            for key, val, digits in (("pos", pos, 3), ("rate", rate, None), ("offset", offset, 3), ("start", start, 3), ("length", length, 3)):
                if val is not None:
                    next_sync[key] = float(val) if digits is None else round(float(val), digits)
            self._sync = next_sync
            return dict(next_sync)

    def get_local_paths(self) -> tuple[Path | None, Path | None]:
        with self._lock:
            return self._host_clip_path, self._guest_clip_path

    def status(self) -> dict:
        with self._lock:
            return {
                "active": self._state != "closed", "role": "host", "state": self._state,
                "ip": self.ip, "port": self.port, "label": self.label, "expires_at": self.expires_at,
                "guest_name": self._guest_name, "host_ready": self._host_ready, "guest_ready": self._guest_ready,
                "host_meta": dict(self._host_meta) if self._host_meta is not None else None,
                "guest_meta": dict(self._guest_meta) if self._guest_meta is not None else None,
                "host_duration": self._host_duration, "guest_duration": self._guest_duration,
                "has_host_meta": bool(self._host_meta and recording_duo_ext.has_valid_started(self._host_meta)),
                "has_guest_meta": bool(self._guest_meta and recording_duo_ext.has_valid_started(self._guest_meta)),
                "sync": dict(self._sync), "close_reason": self._close_reason,
                "error_code": self._close_reason if self._state == "closed" else None,
            }

    def close(self, reason: str = "closed") -> None:
        with self._lock:
            already_closed = self._state == "closed"
            if not already_closed:
                self._state, self._close_reason = "closed", str(reason or "closed")
                self._closed_event.set()
            sockets, _ = list(self._active_sockets), self._active_sockets.clear()
            guest_dir, self._guest_tmp_dir = self._guest_tmp_dir, None
            host_cleanup, self._host_clip_cleanup = self._host_clip_cleanup, None
            self._host_clip_path = self._guest_clip_path = self._host_meta = self._guest_meta = None
            self._host_ready = self._guest_ready = False
            self._token, self._auth_bytes, self.invite = "", b"", ""
        if already_closed and not sockets and guest_dir is None and host_cleanup is None:
            return
        # 此处有意为之 锁外关闭套接字与清理临时目录 避免持锁阻塞或死锁
        for sock in sockets:
            net._safe_shutdown_close(sock)
        try:
            self._server.server_close()
        except OSError:
            pass
        for t in (self._serve_thread, self._watchdog_thread):
            if threading.current_thread() is not t:
                t.join(timeout=1.5)
        if guest_dir is not None:
            shutil.rmtree(guest_dir, ignore_errors=True)
        net._run_cleanup_safely(host_cleanup)
