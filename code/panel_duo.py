"""工具页双视角复盘路由 外部本地 MP4 句柄与音画对齐任务协调"""

import atexit
import hmac
import logging
import math
import re
import secrets
import threading
from pathlib import Path

from flask import (abort, copy_current_request_context, current_app, jsonify, redirect,
                   render_template, request, url_for)
from werkzeug.exceptions import HTTPException

import app_shell
import highlights
import panel_duo_pack
import panel_duo_vlan
import paths
import recorder
import recording_duo_ext
import recording_share_pack

log = logging.getLogger("evo")

DUO_PICK_FILTERS = (
    ("MP4 视频与复盘包 (*.mp4;*.zip)", "*.mp4;*.zip"),
    ("MP4 视频 (*.mp4)", "*.mp4"),
    ("Evo 复盘包 (*.zip)", "*.zip"),
)

_duo_secret = secrets.token_bytes()
_snapshot_lock = threading.Lock()
_duo_lock = threading.Lock()
_duo_job = None


def _rec():
    import panel_recordings as pr
    return pr


def _duo_full(video, meta):
    """只接收有 Evo 旁注的整局 旧版没有记录录制模式 不用今天的设置推断过去"""
    match = meta.get("match") if meta else None
    obs = meta.get("obs") if meta else None
    return (isinstance(match, dict) and meta.get("video") == video.name
            and not (isinstance(obs, dict) and obs.get("stopped_early"))
            and recorder.MONTH_DIR.fullmatch(video.parent.name) is not None
            and "_未完成" not in video.stem and not recorder.CLIP_SUFFIX.search(video.stem)
            and "highlight" not in meta and not meta.get("black") and not meta.get("outages")
            and meta.get(highlights.MODE_KEY, "full") == "full" and match.get(highlights.MODE_KEY, "full") == "full")


def _duo_clips(card):
    return card["only_clips"] or card["clips"] or card["duo_highlights"]


def _duo_scope():
    pr = _rec()
    return pr.db_path(), pr.account_view()["account_id"]


def _duo_json(payload, status=200):
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp, status


def _clean_duo_events(raw_events):
    """提取纯相对时间与白名单战况事件 供双视角时间轴标记复用"""
    out = []
    if not isinstance(raw_events, list):
        return out
    for item in raw_events:
        if len(out) >= recording_share_pack.MAX_EVENTS:
            break
        if (
            isinstance(item, dict)
            and item.get("kind") in recording_share_pack.ALLOWED_EVENT_KINDS
            and not isinstance(item.get("t"), bool)
            and isinstance(item.get("t"), (int, float))
            and math.isfinite(item["t"])
            and float(item["t"]) >= 0.0
        ):
            out.append({"t": round(float(item["t"]), 3), "kind": str(item["kind"])})
    return out


def duo():
    """工具页独立双视角复盘页 按当前账号取整局候选 支持 ?a=<rid>&from=watch 预选"""
    if request.args.get("unowned") == "1":
        abort(404)
    pr = _rec()
    cards, _, _ = pr._account_scope_cards(pr.groups(pr.attach_matches(pr.entries())))
    candidates = []
    for c in cards:
        if c["duo_full"] and not c["only_clips"]:
            item = pr._decorate(c)
            item["duo_events"] = _clean_duo_events(item.get("events"))
            candidates.append(item)
    raw_a = (request.args.get("a") or "").strip()
    preselect_a = raw_a if raw_a in {c["id"] for c in candidates} else ""
    source_from = request.args.get("from") or ""
    saved_args = {
        k: v for k, v in pr.list_args().items()
        if not (k == "from" and v in ("watch", "recordings")) and not (k == "mode" and v == "vlan")
    }
    if source_from == "watch" and preselect_a:
        back_url = url_for("recordings.watch", v=preselect_a, **saved_args)
        back_label = "返回录像"
    elif source_from == "recordings" or saved_args:
        back_url = url_for("recordings.page", **saved_args)
        back_label = "返回录像"
    else:
        back_url = url_for("tools.page")
        back_label = "返回工具"
    return render_template("recordings_duo.html", duo_items=candidates, list_args=saved_args,
                           has_clips=any(map(_duo_clips, cards)), preselect_a=preselect_a,
                           back_url=back_url, back_label=back_label)


def duo_legacy():
    return redirect(url_for("recordings.duo", **request.args.to_dict(flat=True)))


def duo_pick():
    """弹出原生文件框并登记本地 MP4 或复盘包句柄 响应中不返回本地磁盘路径"""
    pr = _rec()
    base = pr.folder()
    start_dir = str(base) if base.is_dir() else ""
    chosen = app_shell.pick_file(
        start=start_dir,
        title="选择本地 MP4 或复盘包",
        filters=DUO_PICK_FILTERS,
    )
    if not chosen:
        return _duo_json({"ok": True, "cancelled": True})
    if Path(chosen).suffix.lower() == ".zip":
        try:
            mp4_path, pack_meta, cleanup = recording_share_pack.open_share_pack(chosen)
        except recording_share_pack.PackUpgradeError as exc:
            return _duo_json({
                "ok": False,
                "upgrade": True,
                "min_version": exc.min_evo_version,
                "error": str(exc),
                "update_url": url_for("settings.page") + "#h-update",
            }, 400)
        except recording_share_pack.PackError as exc:
            return _duo_json({"ok": False, "error": str(exc)}, 400)
        registered = False
        try:
            info = recording_duo_ext.register(
                mp4_path,
                scope=_duo_scope(),
                meta=pack_meta,
                cleanup=cleanup,
                display_name=Path(chosen).name,
                is_pack=True,
            )
            registered = True
        except recording_duo_ext.ExternalVideoError as exc:
            return _duo_json({"ok": False, "error": str(exc)}, 400)
        except OSError:
            return _duo_json({"ok": False, "error": "无法读取所选复盘包中的视频，请重试。"}, 400)
        finally:
            if not registered:
                try:
                    cleanup()
                except Exception as exc:  # noqa: BLE001 清理异常记日志不阻断错误响应
                    log.warning("清理复盘包临时目录失败：%s", exc)
    else:
        try:
            info = recording_duo_ext.register(chosen, scope=_duo_scope())
        except recording_duo_ext.ExternalVideoError as exc:
            return _duo_json({"ok": False, "error": str(exc)}, 400)
        except OSError:
            return _duo_json({"ok": False, "error": "无法读取所选视频文件，请检查权限或文件状态。"}, 400)
    picked_entry = recording_duo_ext.resolve(info["ext_id"], scope=_duo_scope())
    picked_events = _clean_duo_events(picked_entry.meta.get("events")) if (picked_entry and isinstance(picked_entry.meta, dict)) else []
    return _duo_json({
        "ok": True,
        "cancelled": False,
        **info,
        "events": picked_events,
        "url": url_for("recordings.video", duo=1, ext=info["ext_id"], t=current_app.config["TOKEN"]),
    })


def duo_release():
    """释放前端不再持有的本地 MP4 句柄"""
    ext_id = (request.form.get("ext_id") or "").strip() or None
    released = recording_duo_ext.release(ext_id)
    return _duo_json({"ok": True, "released": released})


def _duo_file(rid, *, analyze=False):
    """Range 与分析共用相同的整局 路径和当前账号检查"""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}/[^/\\:\x00]+", rid or ""):
        abort(404)
    pr = _rec()
    path = pr.resolve(rid)
    if (not path or path != pr.folder().resolve() / f"{rid}.mp4"
            or path.with_suffix(".json").is_symlink()):
        abort(404)
    if analyze:
        if not paths.local_drive_absolute(path):
            abort(404)
        import recording_alignment_media as media

        stamp = media.revision(path)
    meta = highlights.read_meta(path)
    if not _duo_full(path, meta) or not pr._video_visible_fast(path, allow_unowned=False):
        abort(404)
    if analyze:
        if media.revision(path) != stamp:
            abort(409)
        return path, meta, stamp
    return path


def _duo_version(path, stamp):
    # 与面板口令分开 即使任务已被替换 预览的后续 Range 也只能读原账号和原文件版本
    pr = _rec()
    key = pr.db_path(), pr.account_view()["account_id"], path, stamp
    return hmac.digest(_duo_secret, repr(key).encode(), "sha256").hex()


def _search_file(rid):
    import recording_alignment_media as media

    # 只在取快照时试锁 不能在解码期间阻止清理录像
    path, meta, stamp = _duo_file(rid, analyze=True)
    with _snapshot_lock, recorder.library_lock(path):
        if media.revision(path) != stamp:
            abort(409)
    return path, meta, stamp


def _duo_source(raw):
    """解析双视角输入源 区分库内录像与本地 MP4 句柄"""
    if isinstance(raw, str) and raw.startswith("ext:"):
        ext_id = raw[4:]
        entry = recording_duo_ext.resolve(ext_id, scope=_duo_scope())
        if entry is None:
            abort(404)
        return ("ext", entry.path, entry.meta, recording_duo_ext.entry_revision(entry))
    path, meta, stamp = _duo_file(raw, analyze=True)
    return ("lib", path, meta, stamp)


class _DuoJob:
    """面板只保留最近一项 不排队 不持久化音画特征"""

    def __init__(self, key, sources, ffmpeg, previous=None, anchor=None):
        self.key = key
        self.id = secrets.token_hex(16)
        self.cancel = threading.Event()
        self.result = None
        self.progress = {}
        self.verified = {}
        self.anchor = anchor
        search = len(sources) == 1
        run = copy_current_request_context(self._run) if search else self._run
        self.thread = threading.Thread(target=run, args=(sources, ffmpeg, previous), name="duo-align", daemon=True)

    def _progress(self, checked, total):
        self.progress = {"checked": checked, "total": total}

    def _search(self, sources, ffmpeg, previous):
        import recording_alignment_media as media
        import recording_matching as matching

        pr = _rec()
        worker = media.Analysis(ffmpeg, self.cancel, timeout=matching.SEARCH["seconds"])
        a = media.source(*sources[0])
        cards, _, _ = pr._account_scope_cards(pr.groups(pr.attach_matches(pr.entries())))
        worker.check()
        rid_a = request.form["a"]
        source = next((c for c in cards if c["id"] == rid_a and c["duo_full"]), None)
        if source is None or (pr.db_path(), pr.account_view()["account_id"]) != self.key[:2]:
            return {"error": "录像或账号已变化，请重新选择。", "stale": True}
        rest = {c["id"]: c for c in cards if c is not source and c["account_id"] == source["account_id"]}
        q = matching.query(a, source, *self.key[-2:])
        ids, short = matching.candidates(q, rest.values())

        def resolve_candidate(rid):
            try:
                path, meta, stamp = _search_file(rid)
                video, side = stamp
                if rest[rid]["duo_stamp"] != (video[2], video[3], (side[1], side[3], side[2])):
                    abort(409)
                return media.source(path, meta, stamp)
            except HTTPException:
                raise media.AlignmentError("候选录像不可用。") from None

        result, self.verified = matching.search(worker, a, q, ids, short, resolve_candidate, self._progress, previous)
        if result["state"] == "none" and (source["clips"] or any(map(_duo_clips, rest.values()))):
            result["state"] = "clips"
        result["version"] = _duo_version(a.path, a.revision)
        for item, b in zip(result["matches"], self.verified, strict=True):
            item["version"] = _duo_version(b.path, b.revision)
        return result

    def _run(self, sources, ffmpeg, previous):
        import recording_alignment_media as media

        try:
            if len(sources) == 1:
                self.result = self._search(sources, ffmpeg, previous)
                return
            a, b = (
                media.source_external(path, stamp, meta) if kind == "ext" else media.source(path, meta, stamp)
                for kind, path, meta, stamp in sources
            )
            self.result = media.Analysis(ffmpeg, self.cancel).run(
                a, b, self.key[3], self.key[4], anchor_offset=self.anchor
            )
        except media.AlignmentError as exc:
            self.result = {"error": str(exc)}
        except Exception:
            # 不把 FFmpeg 命令 路径或旁注带到日志或页面
            self.result = {"error": "无法完成分析，请检查文件或手动调整。"}


def stop_duo_alignment(reason="closed"):
    with _duo_lock:
        job = _duo_job
        if job:
            job.cancel.set()
    if job:
        job.thread.join(timeout=2)
    recording_duo_ext.clear()
    panel_duo_pack.stop_share_pack()
    panel_duo_vlan.stop_duo_vlan(reason=reason)


atexit.register(stop_duo_alignment)


def duo_match():
    return _duo_analyze(search=True)


def duo_align():
    return _duo_analyze(search=False)


def _duo_analyze(*, search):
    """POST 由面板统一验口令 搜索与手动指定的两路分析共享一个槽位"""
    global _duo_job
    pr = _rec()
    form = request.form
    job_id = form.get("job")
    if form.get("cancel") == "1":
        with _duo_lock:
            if _duo_job and job_id == _duo_job.id:
                _duo_job.cancel.set()
        return jsonify(cancelled=True)
    start, length = form.get("start", type=float), form.get("length", type=float)
    if (start is None or length is None or not 0 <= start < float("inf") or not 30 <= length <= 300
            or form.get("a") == form.get("b") or (search and "b" in form)):
        abort(400)
    anchor = None
    if "anchor" in form and form.get("anchor", "").strip() != "":
        anchor = form.get("anchor", type=float)
        if anchor is None or not math.isfinite(anchor):
            abort(400)
    raw_a = form.get("a") or ""
    if search and raw_a.startswith("ext:"):
        return _duo_json({"error": "自动查找同局仅支持从本机录像库选择的视角 A。"}, 400)
    import recording_alignment_media as media

    def cancel_stale():
        with _duo_lock:
            if search and _duo_job and _duo_job.id == job_id:
                _duo_job.cancel.set()

    try:
        if search:
            if pr.account_view()["all"]:
                cancel_stale()
                return jsonify(error="请先切换到一个具体的游戏账号再查找。", stale=bool(job_id))
            sources = [_search_file(raw_a)]
            key = (pr.db_path(), pr.account_view()["account_id"], tuple((p, stamp) for p, _, stamp in sources), start, length)
        else:
            sources = [_duo_source(form.get(side)) for side in ("a", "b")]
            if sources[0][1].samefile(sources[1][1]):
                abort(400)
            key = (pr.db_path(), pr.account_view()["account_id"], tuple((p, stamp) for _, p, _, stamp in sources),
                   start, length, anchor)
    except HTTPException:
        cancel_stale()
        raise
    except (OSError, media.AlignmentError):
        cancel_stale()
        abort(404)
    ffmpeg = pr._ffmpeg()
    if not ffmpeg:
        return jsonify(error="找不到 FFmpeg，请手动调整。")
    with _duo_lock:
        job = _duo_job
        if not job_id:
            if job and job.thread.is_alive():
                return jsonify(error="上一项分析还未结束，请稍后重试。")
            previous = {}
            if job and job.key == key and not job.cancel.is_set() and job.result:
                if "offset" in job.result:
                    return jsonify(job.result)
                previous = job.verified
            _duo_job = _DuoJob(key, sources, ffmpeg, previous, anchor=anchor)
            _duo_job.thread.start()
            return jsonify(job=_duo_job.id)
        if not job or job.id != job_id or job.cancel.is_set():
            abort(409)
        if job.key != key:
            if search and job.key[:3] != key[:3]:
                job.cancel.set()
            abort(409)
        result = job.result
        if result is None:
            return jsonify(job=job.id, **job.progress)
    try:
        for item in result.get("matches", []):
            path, _, stamp = _search_file(item["id"])
            if _duo_version(path, stamp) != item["version"]:
                abort(409)
    except (OSError, media.AlignmentError):
        abort(409)
    with _duo_lock:
        if job is not _duo_job or job.cancel.is_set():
            abort(409)
        return jsonify(result)


def serve_duo_video(rid):
    """响应双视角视频 Range 请求 校验口令 版本号和外部句柄"""
    if not secrets.compare_digest(request.args.get("t", "").encode(), current_app.config["TOKEN"].encode()):
        abort(404)
    pr = _rec()
    if "ext" in request.args:
        ext_id = request.args.get("ext") or ""
        entry = recording_duo_ext.resolve(ext_id, scope=_duo_scope())
        if entry is None:
            abort(404)
        version = request.args.get("version")
        if version is not None and version != _duo_version(entry.path, recording_duo_ext.entry_revision(entry)):
            abort(409)
        return pr._stream_video_file(entry.path, cache_control="private, no-store")
    version = request.args.get("version")
    if version is None:
        path = _duo_file(rid)
    else:
        import recording_alignment_media as media

        try:
            path, _, stamp = _duo_file(rid, analyze=True)
            if version != _duo_version(path, stamp):
                abort(409)
        except (OSError, media.AlignmentError):
            abort(404)
    return pr._stream_video_file(path, cache_control="private, no-store")


def register(bp):
    bp.add_url_rule("/tools/duo-review", endpoint="duo", view_func=duo, methods=["GET"])
    bp.add_url_rule("/recordings/duo", endpoint="duo_legacy", view_func=duo_legacy, methods=["GET"])
    bp.add_url_rule("/tools/duo-review/pick", endpoint="duo_pick", view_func=duo_pick, methods=["POST"])
    bp.add_url_rule("/tools/duo-review/release", endpoint="duo_release", view_func=duo_release, methods=["POST"])
    bp.add_url_rule("/recordings/duo/match", endpoint="duo_match", view_func=duo_match, methods=["POST"])
    bp.add_url_rule("/recordings/duo/align", endpoint="duo_align", view_func=duo_align, methods=["POST"])
