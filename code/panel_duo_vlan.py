"""虚拟局域网直连双视角复盘面板路由 双向零落盘分段流与会话控制"""

import logging
import math
import re
import secrets
from datetime import datetime

from flask import Response, abort, current_app, request, url_for
from werkzeug.exceptions import HTTPException

import panel_duo_pack
import recording_duo_ext
import recording_duo_vlan
import recording_room_media

log = logging.getLogger("evo")

_vlan_manager = recording_duo_vlan.VlanManager()
_AUTO_OFFSET_MAX_SECONDS = 180.0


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
    """关闭虚拟局域网直连会话并回收端口与内存分段缓存"""
    _vlan_manager.close(reason=str(reason or "closed"))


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
    if not math.isfinite(offset) or abs(offset) > _AUTO_OFFSET_MAX_SECONDS:
        return None
    return round(offset, 3)


def _vlan_status_payload(sess):
    status = sess.status()
    initial_offset = None
    part_url = ""
    if status.get("active") and status.get("state") == "ready":
        initial_offset = _vlan_meta_offset(status.get("host_meta"), status.get("guest_meta"))
        part_url = url_for("recordings.duo_vlan_part")
    return {
        "ok": True,
        **status,
        "initial_offset": initial_offset,
        "part_url": part_url,
    }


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
            chosen["ip"],
            chosen.get("allowed_networks") or chosen["network"],
            label=chosen["label"],
            scope=duo._duo_scope(),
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
        clip = recording_duo_vlan.prepare_stream_clip(
            src_path, raw_meta, ffmpeg=pr._ffmpeg(), start=start, length=length, cancel=sess._closed_event,
        )
        if sess.role == "host":
            sess.set_host_clip(
                clip["path"], clip["meta"], clip["duration"],
                has_audio=clip["has_audio"], audio_note=clip["audio_note"], encoder=clip["encoder"],
            )
        else:
            sess.confirm_clip(
                clip["path"], clip["meta"], clip["duration"],
                has_audio=clip["has_audio"], audio_note=clip["audio_note"], encoder=clip["encoder"],
            )
    except recording_duo_vlan.VlanError as exc:
        status_code = 409 if exc.code in ("closed", "not_ready") else (
            403 if exc.code in ("denied", "unauthorized", "locked") else 400
        )
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, status_code)
    status = _vlan_status_payload(sess)
    return duo._duo_json({
        "ok": True, "state": status["state"], "duration": clip["duration"],
        "has_meta": clip["has_meta"], "has_audio": clip["has_audio"],
        "audio_note": clip["audio_note"], "clip_gen": status.get("clip_gen", 0),
        "status": status,
    })


def duo_vlan_status():
    duo = _duo()
    if not _vlan_check_token(request.args.get("t")):
        abort(403)
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None:
        return duo._duo_json({"ok": True, "active": False, "role": None, "state": "idle", "part_url": ""})
    return duo._duo_json(_vlan_status_payload(sess))


def duo_vlan_part():
    """按段拉取或准备房主或队友视角的 fMP4 分段 双方均纯内存缓冲不落盘"""
    duo = _duo()
    if not _vlan_check_token(request.args.get("t")):
        abort(403)
    side = {"host": "host", "a": "host", "guest": "guest", "b": "guest"}.get((request.args.get("side") or "").strip().lower())
    if side is None:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "无效的视角参数。"}, 400)
    try:
        gen = int((request.args.get("gen") or "").strip())
        index = int((request.args.get("index") or "").strip())
        rate = int((request.args.get("rate") or "1500").strip())
        serial = int((request.args.get("serial") or "0").strip())
    except ValueError:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "分段参数无效。"}, 400)
    if rate not in recording_room_media.RATES or index < 0:
        return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "码率或分段编号无效。"}, 400)
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or sess.status().get("state") != "ready":
        return duo._duo_json({"ok": False, "code": "not_ready", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["not_ready"]}, 409)
    try:
        part = sess.get_host_part(gen, index, rate=rate, serial=serial or None) if side == "host" else sess.get_guest_part(gen, index, rate=rate, serial=serial or None)
    except recording_duo_vlan.VlanError as exc:
        status_code = 409 if exc.code in ("paused", "stale_gen", "not_ready", "closed") else 400
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, status_code)
    resp = Response(part["bytes"], status=200, mimetype="video/mp4")
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Part-Hash"] = str(part.get("hash") or "")
    resp.headers["X-Part-Index"] = str(part.get("index", index))
    resp.headers["X-Part-Rate"] = str(part.get("rate", rate))
    resp.headers["X-Part-Gen"] = str(gen)
    resp.headers["X-Part-Audio"] = "1" if part.get("audio") else "0"
    return resp


def duo_vlan_control():
    """切换双方传输暂停状态或设置限速上限"""
    duo = _duo()
    sess = _vlan_manager.get(scope=duo._duo_scope())
    if sess is None or not sess.status().get("active"):
        return duo._duo_json({"ok": False, "code": "closed", "error": recording_duo_vlan.DIAGNOSTIC_MESSAGES["closed"]}, 409)
    pause_raw = request.form.get("pause_transfer")
    cap_raw = request.form.get("cap_mbps")
    pause_val = None if pause_raw is None or pause_raw == "" else (pause_raw == "1")
    cap_val = None
    if cap_raw is not None and cap_raw.strip() != "":
        try:
            cap_val = panel_duo_pack._parse_finite_float(cap_raw, 0.0)
        except ValueError:
            return duo._duo_json({"ok": False, "code": "invalid_clip", "error": "限速档位无效。"}, 400)
    try:
        ctrl = sess.update_control(pause_transfer=pause_val, cap_mbps=cap_val)
    except recording_duo_vlan.VlanError as exc:
        return duo._duo_json({"ok": False, "code": exc.code, "error": exc.message}, 409 if exc.code == "closed" else 400)
    return duo._duo_json({"ok": True, "control": ctrl, "status": _vlan_status_payload(sess)})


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
    bp.add_url_rule("/tools/duo-review/vlan/part", endpoint="duo_vlan_part", view_func=duo_vlan_part, methods=["GET"])
    bp.add_url_rule("/tools/duo-review/vlan/control", endpoint="duo_vlan_control", view_func=duo_vlan_control, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/sync", endpoint="duo_vlan_sync", view_func=duo_vlan_sync, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/vlan/close", endpoint="duo_vlan_close", view_func=duo_vlan_close, methods=["POST"])
