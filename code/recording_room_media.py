"""双视角直连分段 fMP4 硬件转码 零磁盘残留与并发槽位等待"""

from __future__ import annotations

import hashlib
import math
import re
import stat
import subprocess
import tempfile
import threading
from pathlib import Path
from time import monotonic

import recorder
import recording_waveform

ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv")
RATES = (420, 850, 1500, 2400)
PART_LIMIT = 4 * 1024 * 1024
FIRST_SECONDS = 1.6
PART_SECONDS = 6.4
TAIL_MERGE_SECONDS = 0.4
SLOT_WAIT_TIMEOUT = 15.0
IDLE_TIMEOUT = 5.0
MAX_SEGMENTS = 64
NO_HW_ENCODER_MSG = "当前设备无可用硬件 H.264 编码器，请改用『发给朋友』无损复盘包。"
RESOURCE_ERRORS = (b"out of memory", b"resource temporarily", b"too many sessions")


class SegmentError(Exception):
    """分段转码错误 可直接向玩家展示"""


def segment(index: int, duration: float) -> tuple[float, float]:
    """首段 1.6 秒 后续每段 6.4 秒 尾部不足 0.4 秒并入前段"""
    if type(index) is not int or not 0 <= index < MAX_SEGMENTS:
        raise SegmentError("无效的分段编号。")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise SegmentError("无效的片段时长。")
    dur = float(duration)
    start = 0.0 if index == 0 else (16 + 64 * (index - 1)) / 10.0
    end = (16 + 64 * index) / 10.0
    if index > 0 and start > dur - TAIL_MERGE_SECONDS:
        raise SegmentError("分段超出授权范围。")
    if end > dur - TAIL_MERGE_SECONDS:
        end = dur
    return round(start, 6), round(end, 6)


def segments(duration: float) -> list[tuple[float, float]]:
    """按精确网格切分整段区间 返回每段起止秒"""
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        return []
    out: list[tuple[float, float]] = []
    idx = 0
    while idx < MAX_SEGMENTS:
        lo, hi = segment(idx, duration)
        out.append((lo, hi))
        if hi >= float(duration) - 1e-6:
            break
        idx += 1
    return out


def file_stamp(path: Path) -> tuple:
    """读取普通文件指纹 用于检测转码期间源文件变更"""
    try:
        st = path.stat(follow_symlinks=False)
    except OSError:
        raise SegmentError("录像文件不可访问或已变化。") from None
    if path.is_symlink() or not stat.S_ISREG(st.st_mode):
        raise SegmentError("录像文件无效或已变化。")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _probe_game_track(info: str, game: int) -> int | None:
    streams = re.split(r"(?m)^\s*Stream #0:", info or "")[1:]
    audio = [s for s in streams if "Audio:" in s.splitlines()[0]]
    tags = [re.findall(r"(?m)^\s*(?:handler_name|title)\s*:\s*([^\r\n]+)", s) for s in audio]
    games = [i for i, names in enumerate(tags) if names and all(n.strip() == recorder.TRACK_TITLES["game"] for n in names)]
    expected = 3 if game == 1 else 1
    return game if games == [game] and len(audio) == expected else None


def detect_game_track(ffmpeg: str | None, path: Path, meta: dict | None) -> int | None:
    """仅当元数据与 MP4 音轨数及标题一致标明独立游戏轨时返回轨号 否则静音防泄音"""
    if not ffmpeg or not isinstance(meta, dict):
        return None
    audio = meta.get("audio")
    tracks = audio.get("tracks") if isinstance(audio, dict) else None
    if tracks not in (["game"], ["mix", "game", "mic"]):
        return None
    game = tracks.index("game")
    _, info = recorder.run_ffmpeg(str(ffmpeg), ["-nostdin", "-protocol_whitelist", "file", "-i", str(path)], timeout=10)
    return _probe_game_track(info, game)


def build_segment_command(
    ffmpeg: str,
    src_path: Path,
    start: float,
    duration: float,
    encoder: str,
    output: Path,
    *,
    rate: int = 1500,
    game_track: int | None = None,
) -> list[str]:
    """构造零新滤镜硬件 fMP4 分段转码命令 仅使用现有 Evo FFmpeg 内置滤镜"""
    if rate not in RATES:
        raise SegmentError("无效的码率档位。")
    if encoder not in ENCODERS:
        raise SegmentError("不支持的硬件编码器。")
    if not (math.isfinite(start) and start >= 0 and math.isfinite(duration) and duration > 0):
        raise SegmentError("无效的分段起止时间。")
    peak = f"{rate * 5 // 4}k"
    video = (
        "fps=30:start_time=0:eof_action=pass,"
        r"scale=min(iw\,1280):min(ih\,720):force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "format=nv12"
    )
    args = [
        str(ffmpeg), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
        "-threads", "3", "-filter_threads", "2",
        "-ss", f"{float(start):.6f}",
        "-protocol_whitelist", "file", "-f", "mov", "-i", str(src_path),
        "-t", f"{float(duration):.6f}",
        "-map", "0:V:0", "-sn", "-dn",
        "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
        "-vf", video,
        "-c:v", encoder, "-b:v", f"{rate}k", "-maxrate", peak, "-bufsize", f"{rate}k", "-g", "192", "-bf", "0",
        "-movflags", "+delay_moov+default_base_moof+frag_keyframe", "-use_editlist", "1",
    ]
    if game_track is None:
        args += ["-an"]
    else:
        args += ["-map", f"0:a:{int(game_track)}", "-af", "aresample=48000:first_pts=0", "-ac", "2", "-c:a", "aac", "-b:a", "128k"]
    return [*args, "-fs", str(PART_LIMIT), "-f", "mp4", str(output)]


def validate_fmp4(data: bytes) -> bool:
    """校验内存分段包含完整 fMP4 结构且不超过 4 MB 上限"""
    return (
        0 < len(data) < PART_LIMIT
        and data[4:8] == b"ftyp"
        and b"moov" in data
        and b"moof" in data
        and b"mdat" in data
    )


def _failure_message(log: bytes) -> str:
    low = (log or b"").lower()
    if any(key in low for key in RESOURCE_ERRORS):
        return "显卡资源不足，请关闭其他录制任务后重试。"
    return NO_HW_ENCODER_MSG


class SegmentEncoder:
    """单槽位分段硬件转码器 支持新拖动立即打断旧进程与零磁盘残留"""

    def __init__(
        self,
        ffmpeg: str | None,
        src_path: Path | str,
        *,
        clip_start: float = 0.0,
        clip_duration: float,
        game_track: int | None = None,
        cancel: threading.Event | None = None,
        preferred: str | None = None,
    ):
        self.ffmpeg = str(ffmpeg) if ffmpeg else ""
        self.path = Path(src_path).resolve(strict=True)
        self.stamp = file_stamp(self.path)
        self.clip_start = max(0.0, float(clip_start))
        self.clip_duration = float(clip_duration)
        self.game_track = game_track
        self.cancel = cancel or threading.Event()
        self.preferred = preferred if preferred in ENCODERS else None
        self._lock = threading.Lock()
        self._encode_lock = threading.Lock()
        self._serial = 0
        self._active_cancel: threading.Event | None = None
        self._active_proc = None
        self._last_touch = monotonic()

    def touch(self) -> None:
        with self._lock:
            self._last_touch = monotonic()

    def cancel_current(self) -> None:
        with self._lock:
            ev = self._active_cancel
            proc = self._active_proc
        if ev is not None:
            ev.set()
        if proc is not None:
            recording_waveform._kill_proc(proc)

    def _check_alive(self, local_cancel: threading.Event) -> None:
        if self.cancel.is_set() or local_cancel.is_set():
            raise SegmentError("转码已取消。")
        with self._lock:
            idle = monotonic() - self._last_touch
        if idle > IDLE_TIMEOUT:
            raise SegmentError("转码超时，已停止当前分段。")
        if self.path.resolve() != self.path or file_stamp(self.path) != self.stamp:
            raise SegmentError("录像已变化，已停止当前分段。")

    def _acquire_slot(self, local_cancel: threading.Event) -> None:
        deadline = monotonic() + SLOT_WAIT_TIMEOUT
        while not recorder._FFMPEG_SLOTS.acquire(timeout=0.1):
            if self.cancel.is_set() or local_cancel.is_set():
                raise SegmentError("转码已取消。")
            if monotonic() >= deadline:
                raise SegmentError("录像转码队列繁忙，请稍后再试。")

    def _run_encoder(self, args: list[str], local_cancel: threading.Event) -> tuple[bool, bytes]:
        self._acquire_slot(local_cancel)
        try:
            self._check_alive(local_cancel)
            proc = recording_waveform._spawn_ffmpeg(args)
            with self._lock:
                self._active_proc = proc
            try:
                while True:
                    self._check_alive(local_cancel)
                    try:
                        _, err = proc.communicate(timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        self.touch()
            finally:
                with self._lock:
                    if self._active_proc is proc:
                        self._active_proc = None
                if proc.poll() is None:
                    recording_waveform._kill_proc(proc)
                    try:
                        proc.communicate(timeout=1.0)
                    except (OSError, subprocess.SubprocessError):
                        pass
            return proc.returncode == 0, err or b""
        finally:
            recorder._FFMPEG_SLOTS.release()

    def encode_part(
        self,
        index: int,
        *,
        rate: int = 1500,
        serial: int | None = None,
        cancel: threading.Event | None = None,
    ) -> dict:
        if not self.ffmpeg:
            raise SegmentError(NO_HW_ENCODER_MSG)
        lo, hi = segment(index, self.clip_duration)
        if rate not in RATES:
            raise SegmentError("无效的码率档位。")
        local_cancel = cancel or threading.Event()
        with self._lock:
            if serial is not None:
                if serial < self._serial:
                    raise SegmentError("分段请求已过时。")
                if serial > self._serial:
                    prev_ev, prev_proc = self._active_cancel, self._active_proc
                    self._serial = serial
                else:
                    prev_ev = prev_proc = None
            else:
                prev_ev, prev_proc = self._active_cancel, self._active_proc
                self._serial += 1
                serial = self._serial
            self._active_cancel = local_cancel
            self._last_touch = monotonic()
        # 锁外取消旧任务 拖动后立即终止过时转码
        if prev_ev is not None and prev_ev is not local_cancel:
            prev_ev.set()
        if prev_proc is not None:
            recording_waveform._kill_proc(prev_proc)

        candidates = sorted(ENCODERS, key=lambda name: name != self.preferred)
        reason = None
        with self._encode_lock:
            self._check_alive(local_cancel)
            with tempfile.TemporaryDirectory(prefix="evo-duo-seg-") as folder:
                out_path = Path(folder) / "part.mp4"
                for enc in candidates:
                    out_path.unlink(missing_ok=True)
                    args = build_segment_command(
                        self.ffmpeg, self.path, self.clip_start + lo, hi - lo,
                        enc, out_path, rate=rate, game_track=self.game_track,
                    )
                    ok, log = self._run_encoder(args, local_cancel)
                    if not ok:
                        if reason is None or any(key in log.lower() for key in RESOURCE_ERRORS):
                            reason = _failure_message(log)
                        continue
                    self._check_alive(local_cancel)
                    try:
                        data = out_path.read_bytes()
                    except OSError:
                        raise SegmentError("读取分段输出失败。") from None
                    if not validate_fmp4(data):
                        raise SegmentError("分段超过 4 MB 上限或格式异常。")
                    self.preferred = enc
                    return {
                        "index": index,
                        "lo": lo,
                        "hi": hi,
                        "rate": rate,
                        "serial": serial,
                        "size": len(data),
                        "hash": hashlib.sha256(data).hexdigest(),
                        "bytes": data,
                        "audio": self.game_track is not None,
                        "encoder": enc,
                    }
        raise SegmentError(reason or NO_HW_ENCODER_MSG)
