"""虚拟局域网直连双视角复盘面板路由 会话状态与房主对齐任务协调"""

import logging
import math
import re
import secrets
import threading
from datetime import datetime

from flask import Response, abort, current_app, request, url_for
from werkzeug.exceptions import HTTPException

import panel_duo_pack
import recording_duo_ext
import recording_duo_vlan

log = logging.getLogger("evo")

_vlan_manager = recording_duo_vlan.VlanManager()
_vlan_align_lock = threading.Lock()
_vlan_align_job = None


def _rec():
    import panel_recordings as pr
    return pr


def _duo():
    import panel_duo as pd
    return pd


def _vlan_check_token(raw_token):
    return secrets.compare_digest(
        str(raw_token or "").encode("utf-8"),
        str(current_app.config["TOKEN"]).encode("utf-8"),
    )


def stop_duo_vlan(reason="closed"):
    """取消直连对齐任务并关闭虚拟局域网直连会话，清理操作均在锁外执行。"""
    global _vlan_align_job
    with _vlan_align_lock:
        job = _vlan_align_job
        _vlan_align_job = None
    if job is not None:
        job.cancel.set()
        job.thread.join(timeout=2)
    _vlan_manager.close(reason=str(reason or "closed"))


def _vlan_status_payload(sess):
    status = sess.status()
    media_urls = {}
    if status.get("active") and status.get("state") == "ready":
        tok = current_app.config["TOKEN"]
        host_url = url_for("recordings.duo_vlan_media", side="host", t=tok)
        guest_url = url_for("recordings.duo_vlan_media", side="guest", t=tok)
        media_urls = {"host": host_url, "guest": guest_url, "a": host_url, "b": guest_url}
    return {"ok": True, **status, "media_urls": media_urls}


def _vlan_meta_offset(host_meta, guest_meta):
    if not (
        recording_duo_ext.has_valid_started(host_meta)
        and recording_duo_ext.has_valid_started(guest_meta)
    ):
        return None
    try:
        host_start = datetime.fromisoformat(host_meta["started"]).timestamp() + float(host_meta.get("first_frame", 0.0))
        guest_start = datetime.fromisoformat(guest_meta["started"]).timestamp() + float(guest_meta.get("first_frame", 0.0))
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    offset = guest_start - host_start
    return round(offset, 3) if math.isfinite(offset) else None


class _VlanAlignJob:
    """房主端直连双视角音画对齐单槽位后台任务。"""

    def __init__(self, key, host_path, host_meta, guest_path, guest_meta, ffmpeg, start, length, anchor):
        self.key = key
        self.id = secrets.token_hex(16)
        self.cancel = threading.Event()
        self.result = None
        self.thread = threading.Thread(
            target=self._run,
            args=(host_path, host_meta, guest_path, guest_meta, ffmpeg, start, length, anchor),
            name="duo-vlan-align",
            daemon=True,
        )

    def _run(self, host_path, host_meta, guest_path, guest_meta, ffmpeg, start, length, anchor):
        import recording_alignment_media as media

        try:
            a = media.source_external(host_path, media.revision(host_path, has_sidecar=False), host_meta)
            b = media.source_external(guest_path, media.revision(guest_path, has_sidecar=False), guest_meta)
            self.result = media.Analysis(ffmpeg, self.cancel).run(a, b, start, length, anchor_offset=anchor)
        except media.AlignmentError as exc:
            self.result = {"error": str(exc)}
        except Exception:  # noqa: BLE001 不向前端泄露路径或命令详情
            self.result = {"error": "无法完成分析，请检查片段或手动调整。"}


def duo_vlan_interfaces():
    if not _vlan_check_token(request.args.get("t")):
        abort(403)
    return _duo()._duo_json({"ok": True, "interfaces": recording_duo_vlan.vlan_interfaces()})


def duo_vlan_host_create():
    duo = _duo()
    if request.form.get("privacy_confirmed") != "1":
        return duo._duo_json({"ok": False, "code": "privacy_required", "error": "请先勾选并确认隐私提示后再开启直连房间。"}, 400)
    ifaces = recording_duo_vlan.vlan_interfaces()
    if not ifaces:
        return duo._duo_json({
            "ok": False, "code": "no_interface", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["no_interface"],
        }, 400)
    req_ip = (request.form.get("ip") or "").strip()
    if req_ip:
        chosen = next((item for item in ifaces if item["ip"] == req_ip), None)
        if chosen is None:
            return duo._duo_json({
                "ok": False, "code": "invalid_invite", "error": "所选网卡地址无效或已断开，请刷新网卡列表后重试。",
            }, 400)
    else:
        chosen = ifaces[0]
    stop_duo_vlan(reason="replaced")
    try:
        sess = recording_duo_vlan.HostSession(
            chosen["ip"], chosen["network"], label=chosen["label"], scope=duo._duo_scope(),
        )
    except recording_duo_vlan.VlanError as exc:
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, 400)
    except OSError:
        log.warning("创建直连房间监听失败", exc_info=True)
        return duo._duo_json({"ok": False, "code": "refused", "error": "无法在所选网卡上开启临时端口，请切换网卡或稍后重试。"}, 500)
    _vlan_manager.set(sess, duo._duo_scope())
    status = _vlan_status_payload(sess)
    return duo._duo_json({
        "ok": True, "role": "host", "invite": sess.invite, "ip": sess.ip, "port": sess.port,
        "label": sess.label, "expires_at": sess.expires_at, "state": status["state"], "status": status,
    })


def duo_vlan_host_approve():
    duo = _duo()
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or getattr(sess, "role", None) != "host":
        return duo._duo_json({"ok": False, "code": "closed", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["closed"]}, 409)
    sess.approve(request.form.get("approve") == "1")
    status = _vlan_status_payload(sess)
    return duo._duo_json({"ok": True, "state": status["state"], "status": status})


def duo_vlan_guest_join():
    duo = _duo()
    if request.form.get("privacy_confirmed") != "1":
        return duo._duo_json({"ok": False, "code": "privacy_required", "error": "请先勾选并确认隐私提示后再加入直连房间。"}, 400)
    invite = (request.form.get("invite") or "").strip()
    name = (request.form.get("name") or "队友").strip()
    try:
        sess = recording_duo_vlan.GuestSession(invite, name=name, scope=duo._duo_scope())
    except recording_duo_vlan.VlanError as exc:
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, 400)
    stop_duo_vlan(reason="replaced")
    try:
        sess.connect()
    except recording_duo_vlan.VlanError as exc:
        sess.close(reason=exc.code, notify_host=False)
        status_code = 403 if exc.code in ("fingerprint_mismatch", "unauthorized", "locked", "denied") else 400
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, status_code)
    _vlan_manager.set(sess, duo._duo_scope())
    status = _vlan_status_payload(sess)
    return duo._duo_json({"ok": True, "role": "guest", "state": status["state"], "status": status})


def duo_vlan_clip_confirm():
    pr, duo = _rec(), _duo()
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or not sess.status().get("active"):
        return duo._duo_json({"ok": False, "code": "closed", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["closed"]}, 409)
    if request.form.get("preview_confirmed") != "1":
        return duo._duo_json({
            "ok": False, "code": "preview_required", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["preview_required"],
        }, 400)
    raw_source = (request.form.get("source") or "").strip()
    if not raw_source:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "请先选择本端要共享的录像。"}, 400)
    quality = (request.form.get("quality") or "lossless").strip()
    parse_float = panel_duo_pack._parse_finite_float
    try:
        start = parse_float(request.form.get("start"), 0.0)
        length = parse_float(request.form.get("length"), 90.0)
    except ValueError:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "片段起点或时长无效。"}, 400)
    try:
        _kind, src_path, raw_meta, _stamp = duo._duo_source(raw_source)
    except HTTPException:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "找不到所选录像或已失效，请重新选择。"}, 404)
    try:
        clip = recording_duo_vlan.prepare_vlan_clip(
            src_path, raw_meta, ffmpeg=pr._ffmpeg(), start=start, length=length, quality=quality,
        )
    except recording_duo_vlan.VlanError as exc:
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, 400)
    handed_off = False
    try:
        handed_off = True
        if sess.role == "host":
            sess.set_host_clip(clip["path"], clip["meta"], clip["duration"], cleanup=clip["cleanup"])
        else:
            sess.confirm_and_upload_clip(clip["path"], clip["meta"], clip["duration"], cleanup=clip["cleanup"])
    except recording_duo_vlan.VlanError as exc:
        status_code = 409 if exc.code in ("closed", "not_ready") else (
            403 if exc.code in ("denied", "unauthorized", "locked") else 400
        )
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, status_code)
    finally:
        if not handed_off and clip.get("cleanup") is not None:
            clip["cleanup"]()
    status = _vlan_status_payload(sess)
    return duo._duo_json({
        "ok": True, "state": status["state"], "duration": clip["duration"],
        "has_meta": clip["has_meta"], "status": status,
    })


def duo_vlan_status():
    duo = _duo()
    if not _vlan_check_token(request.args.get("t")):
        abort(403)
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None:
        return duo._duo_json({"ok": True, "active": False, "role": None, "state": "idle", "media_urls": {}})
    return duo._duo_json(_vlan_status_payload(sess))


def duo_vlan_sync():
    duo = _duo()
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or not sess.status().get("active"):
        return duo._duo_json({"ok": False, "code": "closed", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["closed"]}, 409)
    action = (request.form.get("action") or "").strip()
    parse_float = panel_duo_pack._parse_finite_float
    try:
        pos = parse_float(request.form.get("pos"), 0.0) if request.form.get("pos", "").strip() != "" else None
        rate = parse_float(request.form.get("rate"), 1.0) if request.form.get("rate", "").strip() != "" else None
        offset = parse_float(request.form.get("offset"), 0.0) if request.form.get("offset", "").strip() != "" else None
        start = parse_float(request.form.get("start"), 0.0) if request.form.get("start", "").strip() != "" else None
        length = parse_float(request.form.get("length"), 0.0) if request.form.get("length", "").strip() != "" else None
    except ValueError:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "同步参数无效。"}, 400)
    try:
        if sess.role == "host":
            sync = sess.update_sync(action, pos=pos, rate=rate, offset=offset, start=start, length=length, by="host")
        else:
            sync = sess.send_sync(action, pos=pos, rate=rate, offset=offset, start=start, length=length)
    except recording_duo_vlan.VlanError as exc:
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, 409 if exc.code in ("closed", "not_ready") else 400)
    return duo._duo_json({"ok": True, "sync": sync, "status": _vlan_status_payload(sess)})


def duo_vlan_align():
    global _vlan_align_job
    pr, duo = _rec(), _duo()
    scope = duo._duo_scope()
    sess = _vlan_manager.get(scope=scope)
    if sess is None or not sess.status().get("active"):
        return duo._duo_json({"ok": False, "code": "closed", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["closed"]}, 409)
    form = request.form
    job_id = (form.get("job") or "").strip()
    if form.get("cancel") == "1":
        with _vlan_align_lock:
            if _vlan_align_job is not None and (not job_id or _vlan_align_job.id == job_id):
                _vlan_align_job.cancel.set()
        return duo._duo_json({"ok": True, "cancelled": True})
    status = sess.status()
    if status.get("state") != "ready":
        return duo._duo_json({"ok": False, "code": "not_ready", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["not_ready"]}, 409)
    if sess.role == "guest":
        offset = _vlan_meta_offset(status.get("host_meta"), status.get("guest_meta"))
        if offset is None:
            return duo._duo_json({
                "ok": False,
                "error": "访客端保持零落盘，无法在本地做音画特征分析；当前片段缺少开录时间，请由房主发起对齐或手动微调。",
            }, 400)
        return duo._duo_json({
            "ok": True, "offset": offset, "method": "metadata", "confidence": "rough",
            "note": "访客端保持零落盘，已按双方脱敏开录时间完成粗对齐，可按需手动微调。",
        })
    parse_float = panel_duo_pack._parse_finite_float
    try:
        start = parse_float(form.get("start"), 0.0)
        length = parse_float(form.get("length"), 90.0)
        anchor = parse_float(form.get("anchor"), 0.0) if form.get("anchor", "").strip() != "" else None
    except ValueError:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "对齐时间范围参数无效。"}, 400)
    if start < 0.0 or not (30.0 <= length <= 300.0):
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "对齐窗口需在 30 秒至 5 分钟之间。"}, 400)
    host_path, guest_path = sess.get_local_paths()
    if host_path is None or guest_path is None:
        return duo._duo_json({"ok": False, "code": "not_ready", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["not_ready"]}, 409)
    ffmpeg = pr._ffmpeg()
    if not ffmpeg:
        return duo._duo_json({"ok": False, "error": "找不到 FFmpeg，请手动调整。"})
    key = (scope, str(host_path), str(guest_path), start, length, anchor)
    with _vlan_align_lock:
        job = _vlan_align_job
        if not job_id:
            if job is not None and job.thread.is_alive():
                return duo._duo_json({"ok": False, "error": "上一项对齐分析还未结束，请稍后重试。"}, 409)
            if job is not None and job.key == key and not job.cancel.is_set() and job.result is not None:
                return duo._duo_json({"ok": "error" not in job.result, **job.result})
            job = _VlanAlignJob(
                key, host_path, status.get("host_meta"), guest_path, status.get("guest_meta"),
                ffmpeg, start, length, anchor,
            )
            _vlan_align_job = job
            job.thread.start()
            return duo._duo_json({"ok": True, "job": job.id})
        if job is None or job.id != job_id or job.cancel.is_set() or job.key != key:
            return duo._duo_json({"ok": False, "error": "对齐任务已失效。"}, 409)
        result = job.result
    if result is None:
        return duo._duo_json({"ok": True, "job": job.id})
    return duo._duo_json({"ok": "error" not in result, **result})


def duo_vlan_media(side):
    pr, duo = _rec(), _duo()
    if not _vlan_check_token(request.args.get("t")):
        abort(404)
    norm = {"host": "host", "a": "host", "guest": "guest", "b": "guest"}.get(str(side or "").lower())
    if norm is None:
        abort(404)
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or sess.status().get("state") != "ready":
        abort(404)
    host_path, guest_path = sess.get_local_paths()
    if sess.role == "host":
        target = host_path if norm == "host" else guest_path
        if target is None or not target.is_file():
            abort(404)
        return pr._stream_video_file(target, cache_control="private, no-store")
    if norm == "guest":
        if guest_path is None or not guest_path.is_file():
            abort(404)
        return pr._stream_video_file(guest_path, cache_control="private, no-store")
    try:
        status, headers, gen, close_fn = sess.stream_host_media(request.headers.get("Range"), method=request.method)
    except recording_duo_vlan.VlanError:
        abort(404)
    if status not in (200, 206, 416):
        close_fn()
        abort(404)
    if request.method == "HEAD":
        close_fn()
        resp = Response(b"", status=status, mimetype="video/mp4")
    else:
        resp = Response(gen, status=status, mimetype="video/mp4", direct_passthrough=True)
        resp.call_on_close(close_fn)
    for key, out_name in (
        ("content-length", "Content-Length"),
        ("content-range", "Content-Range"),
        ("accept-ranges", "Accept-Ranges"),
    ):
        if key in headers:
            resp.headers[out_name] = headers[key]
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def duo_vlan_close():
    raw_reason = (request.form.get("reason") or "closed").strip()
    reason = re.sub(r"[^A-Za-z0-9_-]", "", raw_reason)[:32] or "closed"
    stop_duo_vlan(reason=reason)
    return _duo()._duo_json({"ok": True, "closed": True})


def register(bp):
    bp.add_url_rule("/tools/duo-review/vlan/interfaces", endpoint="duo_vlan_interfaces", view_func=duo_vlan_interfaces, methods=["GET"])
    bp.add_url_rule("/tools/duo-review/vlan/host/create", endpoint="duo_vlan_host_create", view_func=duo_vlan_host_create, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/host/approve", endpoint="duo_vlan_host_approve", view_func=duo_vlan_host_approve, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/guest/join", endpoint="duo_vlan_guest_join", view_func=duo_vlan_guest_join, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/clip/confirm", endpoint="duo_vlan_clip_confirm", view_func=duo_vlan_clip_confirm, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/status", endpoint="duo_vlan_status", view_func=duo_vlan_status, methods=["GET"])
    bp.add_url_rule("/tools/duo-review/vlan/sync", endpoint="duo_vlan_sync", view_func=duo_vlan_sync, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/align", endpoint="duo_vlan_align", view_func=duo_vlan_align, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/media/<side>", endpoint="duo_vlan_media", view_func=duo_vlan_media, methods=["GET"])
    bp.add_url_rule("/tools/duo-review/vlan/close", endpoint="duo_vlan_close", view_func=duo_vlan_close, methods=["POST"])
