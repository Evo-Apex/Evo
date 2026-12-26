"""双视角复盘分享包导出与导入。

把一局录像的整局或片段打包为单个 `.zip`（`duo_meta.json` + `使用说明.txt` + `match.mp4`），
并严格按白名单脱敏元数据，便于直接发给队友在 Evo 中打开复盘。
"""

import json
import math
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import highlights
import paths
import process_info
import recorder

PACK_FORMAT = "evo-duo-pack"
SUPPORTED_SCHEMA_VERSION = 1
MIN_EVO_VERSION = "0.8.9"
MAX_META_BYTES = 64 * 1024
MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024
MIN_CLIP_SECONDS = 30.0
MAX_CLIP_SECONDS = 300.0
VALID_PADS = (0.0, 15.0, 30.0)
VALID_QUALITIES = ("lossless", "compact")
VALID_AUDIO_TRACKS = (["game"], ["mix", "game", "mic"])
WHITELIST_MATCH_KEYS = ("legend", "map", "mode")
ALLOWED_EVENT_KINDS = frozenset({
    "kill",
    "knock",
    "assist",
    "assist_knock",
    "knocked",
    "revived",
    "respawned",
    "dead",
    "champion",
})
MAX_EVENTS = 256
META_NAME = "duo_meta.json"
VIDEO_NAME = "match.mp4"
README_NAME = "使用说明.txt"
README_TEXT = (
    "这是一个 Evo 双视角复盘包，包含对局视频与脱敏后的同步信息。\n"
    "打开方式：无需解压，直接打开 Evo，进入「工具 → 双视角复盘」并选择这个 .zip 文件即可。\n"
    "如果当前 Evo 提示无法识别或版本过低，请前往「设置 → 更新」升级 Evo 后再试。\n"
)
FORBIDDEN_JSON_TOKENS = (
    "player_name",
    "evo_db",
    "identity_short",
    "platform",
    "account",
    "obs",
    "options",
    "encoder",
    ":\\",
)

_STREAM_CHUNK = 1024 * 1024
_ENCODER_CACHE_LOCK = threading.Lock()
_ENCODER_CACHE: dict[tuple, tuple[frozenset[str] | None, float | None]] = {}
_ENCODER_CACHE_MAX = 16
_ENCODER_FAIL_TTL = 60.0
_ENCODER_LINE_RE = re.compile(r"^\s*V[F.][S.][X.][B.][D.]\s+([A-Za-z0-9_]+)\b")
_VIDEO_SIZE_RE = re.compile(r"Stream #0:.*Video:.*\b(\d{2,5})x(\d{2,5})\b")
_ALLOWED_ROOT_KEYS = frozenset(
    {
        "format",
        "schema_version",
        "min_evo_version",
        "started",
        "first_frame",
        "audio",
        "size",
        "clip_range",
        "match",
        "events",
    }
)
_ALLOWED_AUDIO_KEYS = frozenset({"tracks"})
_ALLOWED_MATCH_KEYS = frozenset(WHITELIST_MATCH_KEYS)
_ALLOWED_EVENT_KEYS = frozenset({"t", "kind"})


class PackError(Exception):
    """复盘包导出或导入失败，消息可直接展示给用户。"""


class PackUpgradeError(PackError):
    """复盘包需要更新版本的 Evo 才能读取。"""

    def __init__(self, message, *, min_evo_version=MIN_EVO_VERSION):
        super().__init__(message)
        self.min_evo_version = str(min_evo_version or MIN_EVO_VERSION)


def _is_finite_number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _is_positive_int(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def _valid_size(candidate) -> list[int] | None:
    if isinstance(candidate, (list, tuple)) and len(candidate) == 2:
        w, h = candidate
        if _is_positive_int(w) and _is_positive_int(h):
            return [int(w), int(h)]
    return None


def _assert_meta_clean(meta: dict) -> None:
    if not isinstance(meta, dict) or not set(meta.keys()).issubset(_ALLOWED_ROOT_KEYS):
        raise PackError("复盘包元数据校验失败，包含未授权字段。")
    if "audio" in meta:
        audio = meta["audio"]
        if (
            not isinstance(audio, dict)
            or not set(audio.keys()).issubset(_ALLOWED_AUDIO_KEYS)
            or audio.get("tracks") not in VALID_AUDIO_TRACKS
        ):
            raise PackError("复盘包音轨信息校验失败。")
    if "match" in meta:
        match = meta["match"]
        if not isinstance(match, dict) or not set(match.keys()).issubset(_ALLOWED_MATCH_KEYS):
            raise PackError("复盘包对局信息校验失败，包含未授权字段。")
    if "events" in meta:
        events = meta["events"]
        if not isinstance(events, list) or len(events) > MAX_EVENTS:
            raise PackError("复盘包事件列表校验失败。")
        for item in events:
            if (
                not isinstance(item, dict)
                or set(item.keys()) != _ALLOWED_EVENT_KEYS
                or item.get("kind") not in ALLOWED_EVENT_KINDS
                or not _is_finite_number(item.get("t"))
                or float(item["t"]) < 0
            ):
                raise PackError("复盘包事件校验失败，包含未授权字段。")
    serialized = json.dumps(meta, ensure_ascii=False).lower()
    for token in FORBIDDEN_JSON_TOKENS:
        if token in serialized:
            raise PackError("复盘包元数据包含敏感字段，已阻止导出。")


def build_duo_meta(
    raw_meta,
    *,
    cut_start=0.0,
    clip_range=None,
    clip_duration=None,
    video_size=None,
    keep_audio_tracks=True,
) -> dict:
    """按严格白名单构造脱敏后的复盘包元数据，供导出包与后续直连同步复用。"""
    if not isinstance(raw_meta, dict):
        raise PackError("录像缺少有效的开录时间，无法生成复盘包。")
    raw_started = raw_meta.get("started")
    if not isinstance(raw_started, str) or not raw_started.strip():
        raise PackError("录像缺少有效的开录时间，无法生成复盘包。")
    try:
        dt = datetime.fromisoformat(raw_started)
        if dt.tzinfo is None:
            # 无时区时间戳附带本机时区偏移 避免跨时区开录时间错位
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        dt.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        raise PackError("录像缺少有效的开录时间，无法生成复盘包。") from None
    if not _is_finite_number(cut_start) or float(cut_start) < 0:
        raise PackError("裁剪起点无效，无法生成复盘包。")
    cut_s = float(cut_start)
    raw_first = raw_meta.get("first_frame", 0.0)
    first_frame = 0.0
    if not isinstance(raw_first, bool):
        try:
            parsed_first = float(raw_first)
            if math.isfinite(parsed_first) and 0.0 <= parsed_first < 86400.0:
                first_frame = round(parsed_first, 6)
        except (TypeError, ValueError, OverflowError):
            first_frame = 0.0
    shifted_dt = dt + timedelta(seconds=cut_s) if cut_s > 0 else dt
    out = {
        "format": PACK_FORMAT,
        "schema_version": SUPPORTED_SCHEMA_VERSION,
        "min_evo_version": MIN_EVO_VERSION,
        "started": shifted_dt.isoformat(),
        "first_frame": first_frame,
    }
    if keep_audio_tracks:
        raw_audio = raw_meta.get("audio")
        tracks = raw_audio.get("tracks") if isinstance(raw_audio, dict) else None
        if tracks in VALID_AUDIO_TRACKS:
            out["audio"] = {"tracks": list(tracks)}
    resolved_size = _valid_size(video_size) or _valid_size(raw_meta.get("size"))
    if resolved_size is not None:
        out["size"] = resolved_size
    if (
        isinstance(clip_range, (list, tuple))
        and len(clip_range) == 2
        and _is_finite_number(clip_range[0])
        and _is_finite_number(clip_range[1])
        and float(clip_range[1]) > float(clip_range[0])
    ):
        out["clip_range"] = [round(float(clip_range[0]), 3), round(float(clip_range[1]), 3)]
    else:
        out["clip_range"] = None
    raw_match = raw_meta.get("match")
    match_out = {}
    if isinstance(raw_match, dict):
        for key in WHITELIST_MATCH_KEYS:
            value = raw_match.get(key)
            if not isinstance(value, str):
                continue
            text = value.strip()
            if not text or len(text) > 64 or ":\\" in text or ":/" in text:
                continue
            match_out[key] = text
    out["match"] = match_out
    clip_dur = float(clip_duration) if _is_finite_number(clip_duration) and float(clip_duration) >= 0 else None
    events_out = []
    raw_events = raw_meta.get("events")
    if isinstance(raw_events, list):
        for item in raw_events:
            if len(events_out) >= MAX_EVENTS:
                break
            if not isinstance(item, dict) or item.get("kind") not in ALLOWED_EVENT_KINDS:
                continue
            t = item.get("t")
            if not _is_finite_number(t):
                continue
            rel_t = float(t) - cut_s
            if rel_t < 0:
                continue
            if clip_dur is not None and rel_t > clip_dur + 1e-6:
                continue
            events_out.append({"t": round(rel_t, 3), "kind": str(item["kind"])})
    out["events"] = events_out
    _assert_meta_clean(out)
    return out


def compute_clip_window(
    duration,
    start=0.0,
    length=90.0,
    *,
    mode="clip",
    pad=15.0,
    keyframes=None,
) -> dict:
    """计算导出窗口，片段模式下支持前后缓冲并向前吸附至最近关键帧。"""
    if not _is_finite_number(duration) or float(duration) < MIN_CLIP_SECONDS:
        raise PackError("录像不足 30 秒，无法导出复盘包。")
    if mode not in ("clip", "full"):
        raise PackError("不支持的导出范围模式。")
    dur = float(duration)
    if mode == "full":
        return {
            "mode": "full",
            "cut_start": 0.0,
            "cut_end": round(dur, 6),
            "selected_start": 0.0,
            "selected_end": round(dur, 6),
            "pad": 0.0,
            "duration": round(dur, 6),
        }
    if not _is_finite_number(pad) or float(pad) not in VALID_PADS:
        raise PackError("缓冲时长仅支持 0、15 或 30 秒。")
    if not _is_finite_number(start) or not _is_finite_number(length):
        raise PackError("片段起点或时长无效。")
    pad_f = float(pad)
    sel_len = max(MIN_CLIP_SECONDS, min(MAX_CLIP_SECONDS, float(length), dur))
    sel_start = max(0.0, min(float(start), dur - sel_len))
    sel_end = min(dur, sel_start + sel_len)
    raw_start = max(0.0, sel_start - pad_f)
    raw_end = min(dur, sel_end + pad_f)
    cut_start = raw_start
    if keyframes:
        clean_kf = sorted(float(x) for x in keyframes if _is_finite_number(x))
        if clean_kf:
            cut_start = max(0.0, float(highlights.snap(clean_kf, raw_start)))
    cut_end = max(cut_start, raw_end)
    return {
        "mode": "clip",
        "cut_start": round(cut_start, 6),
        "cut_end": round(cut_end, 6),
        "selected_start": round(sel_start, 3),
        "selected_end": round(sel_end, 3),
        "pad": pad_f,
        "duration": round(cut_end - cut_start, 6),
    }


def _ffmpeg_encoders(ffmpeg) -> frozenset[str]:
    if not ffmpeg:
        return frozenset()
    # 此处有意为之 仅按磁盘真实文件做缓存键 避免假路径串读宿主 ffmpeg
    try:
        resolved = Path(ffmpeg).resolve()
        st = resolved.stat()
    except OSError:
        return frozenset()
    key = (str(resolved), st.st_mtime_ns, st.st_size)
    now = time.monotonic()
    with _ENCODER_CACHE_LOCK:
        entry = _ENCODER_CACHE.get(key)
        if entry is not None:
            encoders, expires = entry
            if expires is None or now < expires:
                return encoders or frozenset()
            _ENCODER_CACHE.pop(key, None)
    parsed = None
    try:
        proc = subprocess.run(
            [str(resolved), "-hide_banner", "-encoders"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            creationflags=recorder.CREATE_NO_WINDOW | process_info.BELOW_NORMAL_PRIORITY_CLASS,
        )
        if proc.returncode == 0:
            text = proc.stdout.decode("utf-8", "replace")
            found = frozenset(
                m.group(1).lower()
                for line in text.splitlines()
                if (m := _ENCODER_LINE_RE.match(line))
            )
            if found:
                parsed = found
    except (OSError, subprocess.TimeoutExpired):
        parsed = None
    expires = None if parsed is not None else (time.monotonic() + _ENCODER_FAIL_TTL)
    with _ENCODER_CACHE_LOCK:
        _ENCODER_CACHE.pop(key, None)
        if len(_ENCODER_CACHE) >= _ENCODER_CACHE_MAX:
            _ENCODER_CACHE.pop(next(iter(_ENCODER_CACHE)))
        _ENCODER_CACHE[key] = (parsed, expires)
    return parsed or frozenset()


def compact_encoder_candidates(ffmpeg) -> list[str]:
    """按配置优先级返回当前 ffmpeg 编译支持的硬件 H.264 编码器列表。"""
    rules = recorder.load_rules()
    configured = ((rules.get("encoders") or {}).get("h264")) or ["h264_nvenc", "h264_amf", "h264_qsv"]
    available = _ffmpeg_encoders(ffmpeg)
    return [str(enc) for enc in configured if str(enc).strip().lower() in available]


def _check_cancel(cancel) -> None:
    if cancel is not None and cancel.is_set():
        raise PackError("已取消导出复盘包。")


def _report(progress, pct, stage) -> None:
    if progress is None:
        return
    try:
        progress(max(0, min(100, int(pct))), str(stage))
    except Exception:  # noqa: BLE001 进度回调异常不中断导出主流程
        pass


def _run_ffmpeg_cancellable(ffmpeg, args, *, cancel=None, timeout=600) -> tuple[int | None, str]:
    deadline = time.monotonic() + float(timeout)
    _check_cancel(cancel)
    while not recorder._FFMPEG_SLOTS.acquire(timeout=0.1):
        _check_cancel(cancel)
        if time.monotonic() >= deadline:
            return None, "超时"
    try:
        _check_cancel(cancel)
        command = [str(ffmpeg), "-hide_banner", "-filter_threads", "1", *args]
        flags = recorder.CREATE_NO_WINDOW | process_info.BELOW_NORMAL_PRIORITY_CLASS
        proc = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=flags,
        )
        try:
            process_info.throttle(proc.pid, handle=getattr(proc, "_handle", None))
            while True:
                _check_cancel(cancel)
                if time.monotonic() >= deadline:
                    proc.kill()
                    proc.communicate()
                    return None, "超时"
                try:
                    _, stderr = proc.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        _check_cancel(cancel)
        return proc.returncode, stderr.decode("utf-8", "replace")
    finally:
        recorder._FFMPEG_SLOTS.release()


def _probe_video_size(ffmpeg, path) -> tuple[int, int] | None:
    if not ffmpeg:
        return None
    _, err = recorder.run_ffmpeg(
        str(ffmpeg),
        ["-nostdin", "-protocol_whitelist", "file", "-i", str(path)],
        timeout=15,
    )
    hit = _VIDEO_SIZE_RE.search(err or "")
    if not hit:
        return None
    w, h = int(hit.group(1)), int(hit.group(2))
    return (w, h) if w > 0 and h > 0 else None


def _hw_encoder_args(encoder: str) -> list[str]:
    name = str(encoder).strip().lower()
    if name == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-b:v", "2500k", "-maxrate", "3750k", "-bufsize", "5000k", "-g", "60"]
    if name == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "vbr_peak", "-b:v", "2500k", "-maxrate", "3750k", "-bufsize", "5000k", "-g", "60"]
    if name == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "medium", "-b:v", "2500k", "-maxrate", "3750k", "-bufsize", "5000k", "-g", "60"]
    raise PackError(f"不支持的硬件编码器：{encoder}")


def build_compact_args(
    encoder: str,
    src_path,
    out_path,
    *,
    cut_start=0.0,
    cut_end=None,
    audio_tracks=None,
) -> list[str]:
    """构造 720p30 硬件 H.264 压缩导出的 ffmpeg 参数。"""
    args = ["-nostdin", "-y", "-loglevel", "error"]
    if cut_end is not None and _is_finite_number(cut_end) and float(cut_end) > float(cut_start):
        args += ["-ss", f"{float(cut_start):.6f}", "-to", f"{float(cut_end):.6f}"]
    args += [
        "-protocol_whitelist", "file",
        "-i", str(src_path),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-map_metadata", "-1",
        "-vf", "scale=w=min(1280\\,iw):h=min(720\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2,fps=30",
        "-pix_fmt", "yuv420p",
        *_hw_encoder_args(encoder),
        "-c:a", "aac",
        "-b:a", "128k",
        *recorder.track_title_args(audio_tracks),
        "-movflags", "+faststart",
        "-f", "mp4",
        str(out_path),
    ]
    return args


def _last_err_line(err: str) -> str:
    lines = [line.strip() for line in (err or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _validate_local_file(path, *, label="文件") -> Path:
    raw = str(path or "").strip()
    if not paths.local_drive_absolute(raw):
        raise PackError(f"只支持操作本机磁盘上的{label}。")
    p = Path(raw)
    if p.is_symlink():
        raise PackError(f"不支持符号链接{label}。")
    try:
        resolved = p.resolve(strict=True)
        st = resolved.stat(follow_symlinks=False)
    except OSError:
        raise PackError(f"找不到指定的{label}。") from None
    if not paths.local_drive_absolute(resolved) or resolved.is_symlink() or not stat.S_ISREG(st.st_mode):
        raise PackError(f"指定的{label}无效或已变化。")
    return resolved


def _write_pack_zip(tmp_zip: Path, meta_bytes: bytes, video_path: Path, *, progress=None, cancel=None) -> None:
    total_bytes = video_path.stat().st_size
    written = 0
    with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as zf:
        meta_info = zipfile.ZipInfo(META_NAME)
        meta_info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(meta_info, meta_bytes)
        readme_info = zipfile.ZipInfo(README_NAME)
        readme_info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(readme_info, README_TEXT.encode("utf-8"))
        video_info = zipfile.ZipInfo(VIDEO_NAME)
        video_info.compress_type = zipfile.ZIP_STORED
        force_zip64 = total_bytes >= zipfile.ZIP64_LIMIT
        with open(video_path, "rb") as src, zf.open(video_info, "w", force_zip64=force_zip64) as dst:
            while True:
                _check_cancel(cancel)
                chunk = src.read(_STREAM_CHUNK)
                if not chunk:
                    break
                dst.write(chunk)
                written += len(chunk)
                if total_bytes > 0:
                    _report(progress, 60 + int(written * 39 / total_bytes), "正在打包")


def pack_for_friend(
    mp4_path,
    meta,
    out_zip,
    *,
    ffmpeg=None,
    mode="clip",
    start=0.0,
    length=90.0,
    pad=15.0,
    quality="lossless",
    progress=None,
    cancel=None,
) -> dict:
    """把指定录像的整局或片段导出为脱敏的 `.zip` 双视角复盘包。"""
    src_mp4 = _validate_local_file(mp4_path, label="录像文件")
    raw_out = str(out_zip or "").strip()
    if not paths.local_drive_absolute(raw_out):
        raise PackError("只支持将复盘包保存到本机磁盘。")
    dest_zip = Path(raw_out)
    if dest_zip.suffix.lower() != ".zip" or dest_zip.is_symlink():
        raise PackError("导出目标必须是本机 .zip 文件路径。")
    if quality not in VALID_QUALITIES:
        raise PackError("不支持的导出画质选项。")
    if mode not in ("clip", "full"):
        raise PackError("不支持的导出范围模式。")
    _check_cancel(cancel)
    duration = recorder.mp4_duration(src_mp4)
    if duration is None or not math.isfinite(duration) or duration < MIN_CLIP_SECONDS:
        raise PackError("录像不足 30 秒或无法读取时长，无法导出复盘包。")
    keyframes = None
    if mode == "clip" and quality == "lossless":
        keyframes = highlights.keyframe_times(src_mp4)
        if not keyframes and ffmpeg:
            keyframes = highlights.keyframes(ffmpeg, src_mp4)
    window = compute_clip_window(duration, start=start, length=length, mode=mode, pad=pad, keyframes=keyframes)
    # 此处有意为之 无损整局或选段覆盖整片时直接流式打包 避免双倍磁盘拷贝与临时空间占用
    full_span = window["cut_start"] <= 1e-6 and window["cut_end"] >= duration - 1e-3
    need_ffmpeg = quality == "compact" or (mode == "clip" and not full_span)
    if need_ffmpeg and not ffmpeg:
        raise PackError("找不到录像要用的组件（ffmpeg），无法导出复盘包。")
    raw_audio = meta.get("audio") if isinstance(meta, dict) else None
    raw_tracks = raw_audio.get("tracks") if isinstance(raw_audio, dict) else None
    valid_tracks = list(raw_tracks) if raw_tracks in VALID_AUDIO_TRACKS else None
    tmp_dir = None
    tmp_zip = dest_zip.with_name(dest_zip.name + ".tmp")
    if tmp_zip.is_symlink():
        raise PackError("导出临时路径无效。")
    _report(progress, 5, "正在准备")
    try:
        video_file = src_mp4
        if need_ffmpeg:
            tmp_dir = Path(tempfile.mkdtemp(prefix="evo-duo-export-"))
            part = tmp_dir / VIDEO_NAME
            if quality == "lossless":
                _report(progress, 15, "正在无损截取片段")
                args = [
                    "-nostdin", "-y", "-loglevel", "error",
                    "-ss", f"{window['cut_start']:.6f}", "-to", f"{window['cut_end']:.6f}",
                    "-protocol_whitelist", "file", "-i", str(src_mp4),
                    "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-copypriorss", "0",
                    "-map_metadata", "-1",
                    *recorder.track_title_args(valid_tracks),
                    "-movflags", "+faststart",
                    "-f", "mp4",
                    str(part),
                ]
                code, err = _run_ffmpeg_cancellable(ffmpeg, args, cancel=cancel, timeout=600)
                if code != 0 or not part.is_file() or part.stat().st_size == 0:
                    raise PackError(f"无损截取视频失败（{_last_err_line(err) or code}）")
                video_file = part
            else:
                candidates = compact_encoder_candidates(ffmpeg)
                if not candidates:
                    raise PackError("当前设备未检测到可用的硬件 H.264 编码器，请改用「原画无损」。")
                _report(progress, 15, "正在压缩视频")
                succeeded = False
                last_err = ""
                for enc in candidates:
                    _check_cancel(cancel)
                    args = build_compact_args(
                        enc,
                        src_mp4,
                        part,
                        cut_start=window["cut_start"],
                        cut_end=window["cut_end"] if mode == "clip" else None,
                        audio_tracks=valid_tracks,
                    )
                    code, err = _run_ffmpeg_cancellable(ffmpeg, args, cancel=cancel, timeout=600)
                    if code == 0 and part.is_file() and part.stat().st_size > 0:
                        succeeded = True
                        break
                    last_err = _last_err_line(err) or str(code)
                    part.unlink(missing_ok=True)
                if not succeeded:
                    raise PackError(f"硬件压缩导出失败（{last_err or '无可用编码器'}），请改用「原画无损」。")
                video_file = part
        _check_cancel(cancel)
        if video_file.stat().st_size > MAX_VIDEO_BYTES:
            raise PackError("导出视频超过 2 GB 上限，请缩短片段或改用「省流量 720p30」。")
        _report(progress, 55, "正在生成元数据")
        video_size = _probe_video_size(ffmpeg, video_file) if (need_ffmpeg and quality == "compact" and ffmpeg) else None
        clip_duration = recorder.mp4_duration(video_file)
        if clip_duration is None or not math.isfinite(clip_duration) or clip_duration < MIN_CLIP_SECONDS:
            raise PackError("导出后的有效片段不足 30 秒，请放宽选段范围或缓冲余量。")
        clip_range = [window["selected_start"], window["selected_end"]] if mode == "clip" else None
        duo_meta = build_duo_meta(
            meta,
            cut_start=window["cut_start"],
            clip_range=clip_range,
            clip_duration=clip_duration,
            video_size=video_size,
            keep_audio_tracks=bool(valid_tracks),
        )
        meta_bytes = json.dumps(duo_meta, ensure_ascii=False, indent=2).encode("utf-8")
        if len(meta_bytes) > MAX_META_BYTES:
            raise PackError("复盘包元数据超出大小限制，无法导出。")
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        _report(progress, 60, "正在打包")
        _write_pack_zip(tmp_zip, meta_bytes, video_file, progress=progress, cancel=cancel)
        _check_cancel(cancel)
        recorder._replace(tmp_zip, dest_zip)
        _report(progress, 100, "已完成")
        return {
            "path": dest_zip,
            "size": dest_zip.stat().st_size,
            "duration": round(float(clip_duration), 3),
            "mode": mode,
            "quality": quality,
            "cut_start": window["cut_start"],
            "cut_end": window["cut_end"],
            "meta": duo_meta,
        }
    except BaseException:
        tmp_zip.unlink(missing_ok=True)
        raise
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _validate_zip_entries(infos: list[zipfile.ZipInfo]) -> tuple[zipfile.ZipInfo, zipfile.ZipInfo]:
    meta_infos = []
    video_infos = []
    for info in infos:
        if info.is_dir():
            raise PackError("复盘包结构异常，不能包含文件夹。")
        name = info.filename
        if not name or "/" in name or "\\" in name or ".." in name or ":" in name or name.startswith("/"):
            raise PackError("复盘包结构异常，包含非法路径条目。")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise PackError("复盘包包含不安全链接条目，已拒绝打开。")
        if name == META_NAME:
            meta_infos.append(info)
        elif name == VIDEO_NAME:
            video_infos.append(info)
    if len(meta_infos) > 1 or len(video_infos) > 1:
        raise PackError("复盘包包含重复的核心文件，请让队友重新导出。")
    if len(meta_infos) != 1 or len(video_infos) != 1:
        raise PackError("这不是有效的 Evo 复盘包，请选择 MP4 视频或由 Evo 导出的复盘包。")
    return meta_infos[0], video_infos[0]


def _sanitize_loaded_meta(meta: dict) -> dict:
    """只保留白名单内的已校验复盘包字段，避免透传外部压缩包里的未知键。"""
    out = {
        "format": PACK_FORMAT,
        "schema_version": int(meta["schema_version"]),
        "min_evo_version": str(meta.get("min_evo_version") or MIN_EVO_VERSION).strip() or MIN_EVO_VERSION,
    }
    raw_started = meta.get("started")
    if isinstance(raw_started, str) and raw_started.strip():
        try:
            datetime.fromisoformat(raw_started).timestamp()
            out["started"] = raw_started
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    raw_first = meta.get("first_frame", 0.0)
    if not isinstance(raw_first, bool):
        try:
            first_f = float(raw_first)
            if math.isfinite(first_f) and 0.0 <= first_f < 86400.0:
                out["first_frame"] = round(first_f, 6)
        except (TypeError, ValueError, OverflowError):
            pass
    raw_audio = meta.get("audio")
    tracks = raw_audio.get("tracks") if isinstance(raw_audio, dict) else None
    if tracks in VALID_AUDIO_TRACKS:
        out["audio"] = {"tracks": list(tracks)}
    size = _valid_size(meta.get("size"))
    if size is not None:
        out["size"] = size
    clip_range = meta.get("clip_range")
    if (
        isinstance(clip_range, list)
        and len(clip_range) == 2
        and _is_finite_number(clip_range[0])
        and _is_finite_number(clip_range[1])
        and float(clip_range[1]) > float(clip_range[0])
    ):
        out["clip_range"] = [round(float(clip_range[0]), 3), round(float(clip_range[1]), 3)]
    else:
        out["clip_range"] = None
    raw_match = meta.get("match")
    match_out = {}
    if isinstance(raw_match, dict):
        for key in WHITELIST_MATCH_KEYS:
            value = raw_match.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and len(text) <= 64 and ":\\" not in text and ":/" not in text:
                    match_out[key] = text
    out["match"] = match_out
    events_out = []
    if isinstance(meta.get("events"), list):
        for item in meta["events"]:
            if len(events_out) >= MAX_EVENTS:
                break
            if isinstance(item, dict) and item.get("kind") in ALLOWED_EVENT_KINDS and _is_finite_number(item.get("t")):
                t = float(item["t"])
                if t >= 0:
                    events_out.append({"t": round(t, 3), "kind": str(item["kind"])})
    out["events"] = events_out
    return out


def open_share_pack(zip_path, *, max_video_bytes=MAX_VIDEO_BYTES) -> tuple[Path, dict, Callable[[], None]]:
    """校验并安全解压复盘包到临时目录，返回 `(视频路径, 元数据, 清理函数)`。"""
    resolved = _validate_local_file(zip_path, label="复盘包")
    if resolved.suffix.lower() != ".zip":
        raise PackError("这不是有效的 Evo 复盘包，请选择 MP4 视频或由 Evo 导出的复盘包。")
    tmp_dir = None
    try:
        with zipfile.ZipFile(resolved, "r") as zf:
            meta_info, video_info = _validate_zip_entries(zf.infolist())
            with zf.open(meta_info, "r") as fp:
                raw_meta_bytes = fp.read(MAX_META_BYTES + 1)
            if len(raw_meta_bytes) > MAX_META_BYTES:
                raise PackError("复盘包元数据超出大小限制，已拒绝打开。")
            try:
                meta = json.loads(raw_meta_bytes.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise PackError("这不是有效的 Evo 复盘包，请选择 MP4 视频或由 Evo 导出的复盘包。") from None
            if not isinstance(meta, dict) or meta.get("format") != PACK_FORMAT:
                raise PackError("这不是有效的 Evo 复盘包，请选择 MP4 视频或由 Evo 导出的复盘包。")
            version = meta.get("schema_version")
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise PackError("复盘包版本信息无效，请让队友重新导出。")
            if version > SUPPORTED_SCHEMA_VERSION:
                raw_min = meta.get("min_evo_version")
                min_ver = raw_min.strip() if isinstance(raw_min, str) and raw_min.strip() else MIN_EVO_VERSION
                raise PackUpgradeError(
                    f"这个复盘包由更新版本的 Evo（需要 {min_ver}+）导出，当前版本暂不支持，请先前往「设置 → 更新」升级 Evo。",
                    min_evo_version=min_ver,
                )
            sanitized_meta = _sanitize_loaded_meta(meta)
            tmp_dir = Path(tempfile.mkdtemp(prefix="evo-duo-pack-"))
            out_mp4 = tmp_dir / VIDEO_NAME
            total = 0
            with zf.open(video_info, "r") as src, open(out_mp4, "wb") as dst:
                while True:
                    chunk = src.read(_STREAM_CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_video_bytes:
                        raise PackError("复盘包视频超出大小限制，已拒绝解压。")
                    dst.write(chunk)
        duration = recorder.mp4_duration(out_mp4)
        if duration is None or not math.isfinite(duration) or duration < MIN_CLIP_SECONDS:
            raise PackError("复盘包视频不足 30 秒或已损坏，无法用于双视角复盘。")
    except PackError:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError):
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise PackError("无法读取复盘包，文件可能已损坏或格式不受支持。") from None

    def cleanup():
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return out_mp4, sanitized_meta, cleanup
