"""一键出片的后台任务（2026-12-08）。

为什么放后台：一局 4 段高光要切片 + 可能还要语音识别，几十秒到几分钟；
放请求里会把面板卡住。这里一次只跑一个任务（同机 CPU 有限，并行反而都慢）。

状态：排队 / 切片 / 识别 / 出片 / 完成 / 失败，页面轮询拿文字显示。
"""

import json
import threading
import time
from pathlib import Path

import asr
import publish_export
import recorder
import subtitles

WORKERS = 1                 # 同时只跑一个（转码 + 识别都吃 CPU）
CLIP_SECONDS = 9.0          # 每段高光多长
BEFORE, AFTER = 5.0, 4.0    # 击杀前后各留多久
MAX_CLIPS = 6               # 一局最多出几段（太多会上传不出去）

_LOCK = threading.Lock()
_JOBS = {}                  # group -> 任务
_QUEUE = []
_STARTED = False


def _job(group):
    with _LOCK:
        return dict(_JOBS.get(group) or {})


def status(group):
    """给页面轮询：这个录像现在的出片进度。"""
    job = _job(group)
    if not job:
        return {"state": "idle", "message": ""}
    return {"state": job["state"], "message": job["message"],
            "file": job.get("file"), "elapsed": round(time.time() - job["started"], 1)}


def running():
    """有没有任务在跑（设置页/录像页显示用）。"""
    with _LOCK:
        return any(job["state"] in ("排队", "切片", "识别", "出片") for job in _JOBS.values())


def start(group, platform, want_subtitles, log=print):
    """排一个出片任务。返回 (接受?, 说明)。同一个录像已经在跑就不重复排。"""
    global _STARTED
    if platform not in publish_export.PLATFORMS:
        return False, "不认识的平台"
    job = _job(group)
    if job and job["state"] in ("排队", "切片", "识别", "出片"):
        return False, "这个录像正在出片"
    with _LOCK:
        _JOBS[group] = {"group": group, "platform": platform, "subtitles": bool(want_subtitles),
                        "state": "排队", "message": "排队中", "file": None, "started": time.time()}
        _QUEUE.append(group)
    _ensure_worker(log)
    return True, "已排队"


def _ensure_worker(log):
    global _STARTED
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
    threading.Thread(target=_worker, args=(log,), daemon=True).start()


def _worker(log):
    global _STARTED
    while True:
        with _LOCK:
            group = _QUEUE.pop(0) if _QUEUE else None
        if group is None:
            with _LOCK:
                _STARTED = False
            return
        try:
            _run(group, log)
        except Exception as error:  # noqa: BLE001 - 任务失败不能让线程死掉
            _set(group, "失败", f"{type(error).__name__}: {error}")


def _set(group, state, message, file=None):
    with _LOCK:
        job = _JOBS.get(group)
        if job:
            job["state"] = state
            job["message"] = message
            if file:
                job["file"] = file


def plan_clips(sidecar):
    """从侧车的事件里挑击杀时刻 → [(开始秒, 时长)]。没击杀就返回 []。

    ``ended`` 是 ISO 时间字符串（不是秒数），所以这里不算"还剩多久"；
    直接给固定长度，ffmpeg 的 ``-t`` 超过文件尾不会报错。
    """
    events = [e for e in (sidecar.get("events") or []) if e.get("kind") == "kill"]
    windows = []
    for event in events[:MAX_CLIPS]:
        try:
            moment = float(event.get("t") or 0)
        except (TypeError, ValueError):
            continue
        windows.append((max(0.0, moment - BEFORE), CLIP_SECONDS))
    return windows


def _run(group, log):
    from pathlib import Path as _Path

    import panel_recordings

    folder = _Path(panel_recordings.folder())
    video = folder / f"{group}.mp4"
    side = video.with_suffix(".json")
    if not video.is_file():
        _set(group, "失败", "找不到这个录像文件")
        return
    if not side.is_file():
        _set(group, "失败", "这个录像没有事件记录（可能是很早的录像）")
        return
    meta = json.loads(side.read_text(encoding="utf-8"))
    windows = plan_clips(meta)
    if not windows:
        _set(group, "失败", "这局没有击杀事件，出不了高光")
        return

    ffmpeg = recorder.find_ffmpeg()
    platform = _job(group)["platform"]
    want_subs = bool(_job(group)["subtitles"])
    temp = folder / "exports" / ".work" / group
    temp.mkdir(parents=True, exist_ok=True)

    _set(group, "切片", f"切片 0/{len(windows)}")
    parts = []
    for index, (start, length) in enumerate(windows):
        part = temp / f"p{index}.mp4"
        code, err = recorder.run_ffmpeg(
            ffmpeg, ["-ss", f"{start:.2f}", "-i", str(video), "-t", f"{length:.2f}",
                     "-map", "0", "-c", "copy", "-y", str(part)], timeout=300)
        if code == 0 and part.is_file():
            parts.append(part)
        _set(group, "切片", f"切片 {index + 1}/{len(windows)}")
    if not parts:
        _set(group, "失败", "切片失败")
        return

    ass = None
    if want_subs:
        _set(group, "识别", "识别语音…")
        tracks = (meta.get("audio") or {}).get("tracks") or []
        cues = asr.transcribe_video_tracks(ffmpeg, parts[0], _data_dir(), tracks,
                                          work_dir=temp, use_words=True, log=log)
        if cues:
            ass = temp / "subs.ass"
            subtitles.write_ass(cues, ass)
            _set(group, "识别", f"识别出 {len(cues)} 条字幕")
        else:
            _set(group, "识别", "没识别到人声，只出画面")

    _set(group, "出片", "出片中…")
    exports = folder / "exports" / platform
    exports.mkdir(parents=True, exist_ok=True)
    # 名字按录像取名（不是临时片段 p0），否则玩家看到的文件名是 p0_douyin.mp4
    out = exports / publish_export.output_name(_Path(video), platform)
    ok, message = publish_export.render(ffmpeg, parts, out, platform, log=log, subtitles=ass)
    for part in parts:
        part.unlink(missing_ok=True)
    try:
        temp.rmdir()  # 临时片段删完就把目录也收掉（里面还有 ass 之类，兜底不管）
    except OSError:
        pass
    if not ok:
        _set(group, "失败", message)
        return
    _set(group, "完成", message, str(out))


def _data_dir():
    import panel_recordings

    return str(Path(panel_recordings.folder()).parent)
