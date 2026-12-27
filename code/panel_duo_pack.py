"""双视角复盘分享包面板路由 打包任务与临时保存令牌管理"""

import logging
import math
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path

from flask import abort, current_app, request

import app_shell
import paths
import recorder
import recording_share_pack

log = logging.getLogger("evo")

_SHARE_SAVE_TTL = 1800.0
_SHARE_SAVE_MAX = 16
_SHARE_SAVE_LOCK = threading.Lock()
_SHARE_SAVES = OrderedDict()
_SHARE_JOB_LOCK = threading.Lock()
_share_job = None


def _rec():
    import panel_recordings as pr
    return pr


def _duo():
    import panel_duo as pd
    return pd


def _share_pack_default_name(item):
    pr = _rec()
    day = item["started"].strftime("%Y-%m-%d")
    match = item.get("match") if isinstance(item.get("match"), dict) else None
    parts = ["Evo复盘", day]
    if match:
        mode = match.get("mode")
        mode_text = pr.MODES.get(mode, mode) if isinstance(mode, str) else ""
        if mode_text:
            parts.append(str(mode_text))
        map_name = match.get("map")
        if isinstance(map_name, str) and map_name.strip():
            parts.append(map_name.strip())
    elif item.get("title"):
        parts.append(str(item["title"]))
    return f"{recorder.safe_name('_'.join(parts))}.zip"


def watch_duo_context(video, item):
    pr = _rec()
    duo_eligible = bool(
        item["duo_full"]
        and not item["unfinished"]
        and not item["black"]
        and not item["clip"]
        and item["duration"] >= recording_share_pack.MIN_CLIP_SECONDS
        and pr._video_visible_fast(video, allow_unowned=False)
    )
    share_pack_events = [
        {"t": round(float(e["t"]), 2), "label": e["label"], "clock": e["clock"], "css": e["css"]}
        for e in item["events"]
    ] if duo_eligible else []
    share_pack_default_name = _share_pack_default_name(item) if duo_eligible else ""
    return {
        "duo_eligible": duo_eligible,
        "share_pack_events": share_pack_events,
        "share_pack_default_name": share_pack_default_name,
    }


def _register_share_save(out_path, scope):
    save_id = secrets.token_urlsafe(16)
    now = time.monotonic()
    with _SHARE_SAVE_LOCK:
        expired = [k for k, (_, _, ts) in _SHARE_SAVES.items() if now - ts > _SHARE_SAVE_TTL]
        for key in expired:
            _SHARE_SAVES.pop(key, None)
        while len(_SHARE_SAVES) >= _SHARE_SAVE_MAX:
            _SHARE_SAVES.popitem(last=False)
        _SHARE_SAVES[save_id] = (Path(out_path), scope, now)
    return save_id


def _resolve_share_save(save_id, scope):
    if not save_id:
        return None
    now = time.monotonic()
    with _SHARE_SAVE_LOCK:
        entry = _SHARE_SAVES.get(save_id)
        if entry is None:
            return None
        out_path, saved_scope, created = entry
        if now - created > _SHARE_SAVE_TTL:
            _SHARE_SAVES.pop(save_id, None)
            return None
        if saved_scope != scope:
            return None
        _SHARE_SAVES.move_to_end(save_id)
        return out_path


def _parse_finite_float(raw, default):
    if raw is None or str(raw).strip() == "":
        return float(default)
    val = float(raw)
    if not math.isfinite(val):
        raise ValueError("non-finite")
    return val


class _SharePackJob:
    """单槽位复盘包导出后台任务"""

    def __init__(self, *, scope, save_id, out_zip, mp4_path, meta, ffmpeg, mode, start, length, pad, quality):
        self.id = secrets.token_hex(16)
        self.scope = scope
        self.save_id = save_id
        self.out_zip = Path(out_zip)
        self.cancel = threading.Event()
        self._lock = threading.Lock()
        self.state = "running"
        self.progress = 0
        self.stage = "正在准备"
        self.error = None
        self.result = None
        self.thread = threading.Thread(
            target=self._run,
            args=(mp4_path, meta, ffmpeg, mode, start, length, pad, quality),
            name="share-pack",
            daemon=True,
        )
        self.thread.start()

    def _on_progress(self, pct, stage):
        with self._lock:
            if self.state == "running":
                self.progress = max(0, min(100, int(pct)))
                self.stage = str(stage)

    def _run(self, mp4_path, meta, ffmpeg, mode, start, length, pad, quality):
        try:
            res = recording_share_pack.pack_for_friend(
                mp4_path,
                meta,
                self.out_zip,
                ffmpeg=ffmpeg,
                mode=mode,
                start=start,
                length=length,
                pad=pad,
                quality=quality,
                progress=self._on_progress,
                cancel=self.cancel,
            )
        except recording_share_pack.PackError as exc:
            with self._lock:
                if self.cancel.is_set():
                    self.state = "cancelled"
                    self.stage = "已取消"
                    self.error = None
                else:
                    self.state = "error"
                    self.stage = "导出失败"
                    self.error = str(exc)
            return
        except Exception:  # noqa: BLE001 不向前端泄露路径或堆栈
            log.warning("导出复盘包失败", exc_info=True)
            with self._lock:
                if self.cancel.is_set():
                    self.state = "cancelled"
                    self.stage = "已取消"
                    self.error = None
                else:
                    self.state = "error"
                    self.stage = "导出失败"
                    self.error = "导出复盘包失败，请重试或改选原画无损。"
            return
        pr = _rec()
        result_payload = {
            "size": res["size"],
            "size_text": pr.size_text(res["size"]),
            "duration": res["duration"],
            "duration_text": pr.clock(res["duration"]),
            "name": self.out_zip.name,
            "save_id": self.save_id,
        }
        with self._lock:
            if self.cancel.is_set():
                self.state = "cancelled"
                self.stage = "已取消"
                self.error = None
                self.result = None
            else:
                self.state = "done"
                self.progress = 100
                self.stage = "已完成"
                self.error = None
                self.result = result_payload

    def request_cancel(self):
        self.cancel.set()
        with self._lock:
            if self.state == "running":
                self.state = "cancelled"
                self.stage = "已取消"

    def snapshot(self):
        with self._lock:
            data = {
                "ok": True,
                "job": self.id,
                "state": self.state,
                "progress": self.progress,
                "stage": self.stage,
                "error": self.error,
            }
            if self.result:
                data.update(self.result)
            return data


def stop_share_pack():
    global _share_job
    with _SHARE_JOB_LOCK:
        job = _share_job
        _share_job = None
    if job is not None:
        job.cancel.set()
        job.thread.join(timeout=2)
    with _SHARE_SAVE_LOCK:
        _SHARE_SAVES.clear()


def share_pack_save_path():
    """弹出原生保存对话框并登记不透明保存令牌"""
    pr = _rec()
    duo = _duo()
    path = duo._duo_file(request.form.get("v"), analyze=False)
    item = pr.attach_matches([pr.load(path)])[0]
    default_name = _share_pack_default_name(item)
    base = pr.folder()
    start_dir = str(base) if base.is_dir() else ""
    chosen = app_shell.save_file(
        start=start_dir,
        default_name=default_name,
        title="保存复盘包",
        filters=(("Evo 复盘包 (*.zip)", "*.zip"),),
    )
    if not chosen:
        return duo._duo_json({"ok": True, "cancelled": True})
    out_path = Path(chosen)
    if (
        not paths.local_drive_absolute(chosen)
        or out_path.suffix.lower() != ".zip"
        or out_path.is_symlink()
        or (out_path.exists() and out_path.is_dir())
    ):
        return duo._duo_json({"ok": False, "error": "只支持将复盘包保存为本机磁盘上的 .zip 文件。"}, 400)
    save_id = _register_share_save(out_path, duo._duo_scope())
    return duo._duo_json({"ok": True, "cancelled": False, "save_id": save_id, "name": out_path.name})


def share_pack_start():
    """校验参数并启动单槽位复盘包打包任务"""
    global _share_job
    pr = _rec()
    duo = _duo()
    form = request.form
    path, meta, _stamp = duo._duo_file(form.get("v"), analyze=True)
    scope = duo._duo_scope()
    save_id = (form.get("save_id") or "").strip()
    out_zip = _resolve_share_save(save_id, scope)
    if out_zip is None:
        return duo._duo_json({"ok": False, "error": "保存位置已失效，请重新选择保存位置。"}, 400)
    mode = (form.get("mode") or "clip").strip()
    quality = (form.get("quality") or "lossless").strip()
    if mode not in ("clip", "full") or quality not in recording_share_pack.VALID_QUALITIES:
        return duo._duo_json({"ok": False, "error": "导出选项无效，请重新选择。"}, 400)
    try:
        if mode == "clip":
            start = _parse_finite_float(form.get("start"), 0.0)
            length = _parse_finite_float(form.get("length"), 90.0)
            pad = _parse_finite_float(form.get("pad"), 15.0)
            if (
                start < 0
                or not (recording_share_pack.MIN_CLIP_SECONDS <= length <= recording_share_pack.MAX_CLIP_SECONDS)
                or pad not in recording_share_pack.VALID_PADS
            ):
                raise ValueError("out-of-range")
        else:
            start, length, pad = 0.0, 90.0, 0.0
    except ValueError:
        return duo._duo_json({"ok": False, "error": "片段参数无效，请重新调整。"}, 400)
    ffmpeg = pr._ffmpeg()
    with _SHARE_JOB_LOCK:
        if _share_job is not None and _share_job.thread.is_alive():
            return duo._duo_json({"ok": False, "error": "已有正在进行的打包任务，请稍候或先取消。"}, 409)
        job = _SharePackJob(
            scope=scope,
            save_id=save_id,
            out_zip=out_zip,
            mp4_path=path,
            meta=meta,
            ffmpeg=ffmpeg,
            mode=mode,
            start=start,
            length=length,
            pad=pad,
            quality=quality,
        )
        _share_job = job
    return duo._duo_json({"ok": True, "job": job.id})


def share_pack_status():
    """查询复盘包打包任务进度与结果"""
    duo = _duo()
    raw_token = request.args.get("t", "")
    if not secrets.compare_digest(raw_token.encode("utf-8"), str(current_app.config["TOKEN"]).encode("utf-8")):
        abort(403)
    job_id = (request.args.get("job") or "").strip()
    scope = duo._duo_scope()
    with _SHARE_JOB_LOCK:
        job = _share_job
    if job is None or not job_id or job.id != job_id or job.scope != scope:
        return duo._duo_json({"ok": False, "error": "打包任务不存在或已失效。"}, 404)
    return duo._duo_json(job.snapshot())


def share_pack_cancel():
    """取消当前作用域下的复盘包打包任务"""
    duo = _duo()
    job_id = (request.form.get("job") or "").strip()
    scope = duo._duo_scope()
    with _SHARE_JOB_LOCK:
        job = _share_job
        if job is not None and job.scope == scope and (not job_id or job.id == job_id):
            job.request_cancel()
    return duo._duo_json({"ok": True, "cancelled": True})


def share_pack_reveal():
    """在资源管理器中定位已导出的复盘包"""
    pr = _rec()
    duo = _duo()
    save_id = (request.form.get("save_id") or "").strip()
    out_zip = _resolve_share_save(save_id, duo._duo_scope())
    if out_zip is None or not out_zip.is_file():
        return duo._duo_json({"ok": False, "error": "找不到已导出的复盘包文件。"}, 404)
    try:
        pr._open_file_location(out_zip)
    except OSError:
        log.warning("复盘包导出后打开位置失败", exc_info=True)
        return duo._duo_json({"ok": False, "error": "无法打开文件位置，请检查目录是否可用。"}, 500)
    return duo._duo_json({"ok": True})


def register(bp):
    bp.add_url_rule("/recordings/share-pack/save-path", endpoint="share_pack_save_path", view_func=share_pack_save_path, methods=["POST"])
    bp.add_url_rule("/recordings/share-pack/start", endpoint="share_pack_start", view_func=share_pack_start, methods=["POST"])
    bp.add_url_rule("/recordings/share-pack/status", endpoint="share_pack_status", view_func=share_pack_status, methods=["GET"])
    bp.add_url_rule("/recordings/share-pack/cancel", endpoint="share_pack_cancel", view_func=share_pack_cancel, methods=["POST"])
    bp.add_url_rule("/recordings/share-pack/reveal", endpoint="share_pack_reveal", view_func=share_pack_reveal, methods=["POST"])
