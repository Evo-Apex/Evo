"""赛后按需读取两份已授权的整局 MP4。只用短窗口，所有时间均为媒体秒。"""

import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from statistics import median
from threading import Event

import layout
import recorder
import recording_waveform
from recording_alignment import (FPS, MATCH, RULES, AlignmentError, Event as AlignEvent, EvidenceError,
                                 candidate_shifts, compare, energy, events, sound_offset)


@dataclass(frozen=True)
class Source:
    path: Path
    revision: tuple
    start: float | None
    duration: float
    game: int | None


def revision(path, *, has_sidecar=True):
    def stamp(p):
        st = p.stat(follow_symlinks=False)
        if p.is_symlink() or not p.is_file():
            raise AlignmentError("录像已变化，请重新选择。")
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns

    if not has_sidecar:
        return stamp(path), None
    return stamp(path), stamp(path.with_suffix(".json"))


def _matches_revision(src):
    # 此处有意为之 有旁注时保持单参调用兼容旧测试对 revision 的 mock
    has_sidecar = not (isinstance(src.revision, tuple) and len(src.revision) == 2 and src.revision[1] is None)
    current = revision(src.path) if has_sidecar else revision(src.path, has_sidecar=False)
    return current == src.revision


class CoverageError(AlignmentError):
    """候选无法覆盖至少 30 秒。"""


def source(path, meta, stamp):
    duration = recorder.mp4_duration(path)
    if duration and isfinite(duration) and duration < 30:
        raise CoverageError("录像不足 30 秒。")
    if not duration or not isfinite(duration):
        raise AlignmentError("无法读取完整的录像时长。")
    try:
        started = datetime.fromisoformat(meta["started"]).timestamp()
        first = float(meta.get("first_frame", 0))
        if not 0 <= first < 86400:
            raise ValueError
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        raise AlignmentError("缺少可靠的开录时间，请手动调整。") from None
    audio = meta.get("audio")
    tracks = audio.get("tracks") if isinstance(audio, dict) else None
    game = tracks.index("game") if tracks in (["game"], ["mix", "game", "mic"]) else None
    return Source(path, stamp, started + first, duration, game)


def source_external(path, stamp, meta=None, sidecar_stamp=None):
    """构造外部视频 Source 缺失有效开录时间时 start 置为 None 不伪造 0"""
    duration = recorder.mp4_duration(path)
    if duration and isfinite(duration) and duration < 30:
        raise CoverageError("录像不足 30 秒。")
    if not duration or not isfinite(duration):
        raise AlignmentError("无法读取完整的录像时长。")
    if sidecar_stamp is not None or not (isinstance(stamp, tuple) and len(stamp) == 2 and isinstance(stamp[0], tuple)):
        rev = (stamp, sidecar_stamp)
    else:
        rev = stamp
    if isinstance(meta, dict):
        try:
            started = datetime.fromisoformat(meta["started"]).timestamp()
            first = float(meta.get("first_frame", 0))
            if not isfinite(first) or not 0 <= first < 86400:
                raise ValueError
            audio = meta.get("audio")
            tracks = audio.get("tracks") if isinstance(audio, dict) else None
            game = tracks.index("game") if tracks in (["game"], ["mix", "game", "mic"]) else None
            return Source(path, rev, started + first, duration, game)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
    return Source(path, rev, None, duration, None)


def windows(a, b, start, length, *, anchor_offset=None):
    """开录差只是粗估。片头或片尾最多差一个搜索半径时，留到实测偏移后再判交集。"""
    if not (0 <= start and 30 <= length <= 300 and start + length <= a.duration + 1e-9):
        raise AlignmentError("请在 A 的录像范围内选择 30 秒至 5 分钟。")
    if anchor_offset is None and a.start is not None and b.start is not None:
        rough = round(b.start - a.start, 6)
        lo, hi = max(start, rough), min(start + length, rough + b.duration)
        if hi - lo < 30 - MATCH["radius"] - 1e-9:
            raise CoverageError("根据开录时间，共同录像不足 30 秒，请检查选段或手动调整。")
        if hi - lo <= 60:
            return [(lo, max(0, lo - rough), hi - lo)]
        return [(t, max(0, t - rough), 30) for t in (lo, hi - 30)]
    if anchor_offset is None or not isfinite(anchor_offset):
        raise AlignmentError("外部录像缺少开录时间，请先将两路画面拖到相近瞬间再对齐。")
    radius = MATCH.get("anchor_radius", 15)
    rough = round(float(anchor_offset), 6)
    lo, hi = max(start, rough), min(start + length, rough + b.duration)
    if hi - lo < 30 - radius - 1e-9:
        raise CoverageError("根据当前对齐位置，共同录像不足 30 秒，请拖动两路画面到相近瞬间或重新选段。")
    if hi - lo >= 30:
        if hi - lo <= 60:
            return [(lo, max(0.0, lo - rough), hi - lo)]
        return [(lo, max(0.0, lo - rough), 30), (hi - 30, max(0.0, hi - 30 - rough), 30)]
    a_lo = max(start, min(lo, start + length - 30))
    return [(a_lo, max(0.0, a_lo - rough), 30)]


def _probe(info, game):
    # 只认 MP4 的游戏轨标签，且轨号必须和 Evo 旁注一致。单轨、系统声也不能猜。
    streams = re.split(r"(?m)^\s*Stream #0:", info)[1:]
    video = next((s.splitlines()[0] for s in streams if "Video:" in s.splitlines()[0]), "")
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video)
    if not size:
        raise AlignmentError("无法读取录像画面信息，请检查文件或手动调整。")
    audio = [s for s in streams if "Audio:" in s.splitlines()[0]]
    tags = [re.findall(r"(?m)^\s*(?:handler_name|title)\s*:\s*([^\r\n]+)", s) for s in audio]
    games = [i for i, names in enumerate(tags) if names and all(n.strip() == recorder.TRACK_TITLES["game"] for n in names)]
    expected = 3 if game == 1 else 1
    return tuple(map(int, size.groups())), game if games == [game] and len(audio) == expected else None


def _filters(size):
    # 不借用当前游戏窗口的黑边或拉伸比例，也不改全局校准。
    width, height = size
    graph = [f"[0:v:0]fps={FPS}:start_time=0,split=3[c][p][f]"]
    for key, label in (("clock", "c"), ("counts", "p"), ("feed", "f")):
        anchor = ["top", "left" if key == "clock" else "right"]
        mapping = layout.Mapping((height, width), RULES["base"], anchor, width / height, (0, 0, 0, 0))
        box = RULES["tiles"][key]
        x, y, r, b = mapping.box(box)
        graph.append(f"[{label}]crop={r-x}:{b-y}:{x}:{y}:exact=1,"
                     f"scale={box[2]}:{box[3]}:flags=bilinear,format=gray[{key}]")
    return ";".join([*graph, "[clock][counts]hstack[top]", "[top][feed]vstack[out]"])


class Analysis:
    """单次请求最多同时解码两路，共用录像模块的并发额度。"""

    def __init__(self, ffmpeg, cancel: Event, timeout=60):
        self.ffmpeg = ffmpeg
        self.cancel = cancel
        self.deadline = time.monotonic() + timeout
        self.reference = None
        self.features = {}

    def _extract(self, fn, src, *args):
        # 只在同一次搜索复用 A 的同版本、同原片窗口。两路中只有 A 写入。
        if src != self.reference:
            return fn(src, *args)
        self.check()
        if not _matches_revision(src):
            raise AlignmentError("录像已变化，请重新选择。")
        key = (src, fn.__name__, *args)
        if key not in self.features:
            value = fn(src, *args)
            if value is not None and len(self.features) < 12:
                self.features[key] = value
            return value
        return self.features[key]

    def check(self):
        if self.cancel.is_set():
            raise AlignmentError("已取消自动对齐。")
        if time.monotonic() >= self.deadline:
            raise AlignmentError("分析超时，请缩短选段或手动调整。")

    def _run(self, src, start=0, length=0, *output):
        self.check()
        while not recorder._FFMPEG_SLOTS.acquire(timeout=0.1):
            self.check()
        try:
            self.check()
            if not _matches_revision(src) or src.path.resolve() != src.path:
                raise AlignmentError("录像已变化，请重新选择。")
            command = [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error" if output else "info",
                       "-threads", "3", "-filter_complex_threads", "1"]
            if output:
                command += ["-ss", f"{start:.6f}", "-t", f"{length:.6f}"]
            command += ["-protocol_whitelist", "file", "-f", "mov", "-i", str(src.path), *output]
            with recording_waveform._spawn_ffmpeg(command) as proc:
                try:
                    while True:
                        self.check()
                        try:
                            data, log = proc.communicate(timeout=0.1)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            self.check()
            if not output:
                return _probe(log.decode("utf-8", "replace"), src.game)
            if proc.returncode:
                raise AlignmentError("解码失败，请检查录像或更新支持自动对齐的 FFmpeg。")
            return data
        finally:
            recorder._FFMPEG_SLOTS.release()

    def _sound(self, src, track, t, length):
        try:
            pcm = self._run(src, t, length, "-map", f"0:a:{track}", "-vn", "-ac", "1",
                            "-af", "aresample=8000:first_pts=0", "-t", f"{length:.6f}", "-f", "s16le", "pipe:1")
        except AlignmentError:
            self.check()
            return None
        if len(pcm) < (length - 0.1) * 16000:
            return None
        return energy(pcm)

    def _picture(self, src, size, t, length):
        count = round(length * FPS)
        raw = self._run(src, t, length, "-an", "-filter_complex", _filters(size), "-map", "[out]",
                        "-frames:v", str(count), "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1")
        tiles = RULES["tiles"]
        frame = tiles["feed"][2] * (tiles["clock"][3] + tiles["feed"][3])
        if len(raw) < (count - 2) * frame or len(raw) % frame:
            raise AlignmentError("未读完整个画面窗口，请检查录像。")
        self.check()
        return events(raw)

    def _run_anchor(self, a, b, start, length, anchor_offset):
        self.check()
        segments = windows(a, b, start, length, anchor_offset=anchor_offset)
        radius = MATCH.get("anchor_radius", 15)
        x, _, seg_len = segments[0]
        b_lo = max(0.0, x - anchor_offset - radius)
        b_hi = min(b.duration, x - anchor_offset + seg_len + radius)
        b_len = b_hi - b_lo
        if b_len < 10:
            raise CoverageError("根据当前对齐位置，共同录像不足 30 秒，请拖动两路画面到相近瞬间或重新选段。")
        with ThreadPoolExecutor(max_workers=2) as pool:
            sizes, _tracks = zip(*pool.map(self._extract, (self._run, self._run), (a, b)))
            ev_a, ev_b = pool.map(self._extract, (self._picture, self._picture), (a, b), sizes, (x, b_lo), (seg_len, b_len))
            min_shift = anchor_offset - radius - (x - b_lo)
            max_shift = anchor_offset + radius - (x - b_lo)
            peaks = candidate_shifts(ev_a, ev_b, min_shift, max_shift)
            hits = []
            for coarse in peaks:
                shifted_b = [AlignEvent(e.kind, e.time + coarse, e.bits) for e in ev_b]
                try:
                    delta, method = compare(ev_a, shifted_b)
                except EvidenceError:
                    continue
                total_offset = (x - b_lo) + coarse + delta
                if abs(total_offset - anchor_offset) <= radius + 1e-6:
                    hits.append((total_offset, method))
            distinct = []
            for off, meth in hits:
                if all(abs(off - prev_off) > MATCH["drift"] + 1e-6 for prev_off, _ in distinct):
                    distinct.append((off, meth))
            if len(distinct) > 1:
                raise EvidenceError("局部画面存在多组冲突匹配，请先把两路画面拖到更接近同一瞬间再试。")
            if not distinct:
                raise EvidenceError("在当前画面前后 15 秒内未找到足够的共同画面事件，请先拖到更接近的画面或手动锁定。")
            offset1, method1 = distinct[0]
            offsets, methods = [offset1], [method1]
            if min(start + length, offset1 + b.duration) - max(start, offset1) > 60:
                x2 = min(start + length, offset1 + b.duration) - 30
                y2 = x2 - offset1
                if x2 > x + 15 and y2 >= -1e-6 and y2 + 30 <= b.duration + 1e-6:
                    y2 = max(0.0, min(y2, b.duration - 30))
                    ev_a2, ev_b2 = pool.map(self._extract, (self._picture, self._picture),
                                            (a, b), sizes, (x2, y2), (30, 30))
                    delta2, method2 = compare(ev_a2, ev_b2)
                    offsets.append(x2 - y2 + delta2)
                    methods.append(method2)
            self.check()
        if max(offsets) - min(offsets) > MATCH["drift"] + 1e-6:
            raise EvidenceError("选段首尾偏移冲突，请检查录像是否中断。")
        if any(not _matches_revision(src) for src in (a, b)):
            raise AlignmentError("录像已变化，请重新选择。")
        offset = round(median(offsets), 6)
        if min(start + length, offset + b.duration) - max(start, offset) < 30 - 1e-9:
            raise CoverageError("对齐后共同录像不足 30 秒，请重新选段。")
        return {"offset": offset, "method": "画面" if "画面" in methods else methods[0]}

    def run(self, a, b, start, length, *, anchor_offset=None):
        if anchor_offset is not None or a.start is None or b.start is None:
            return self._run_anchor(a, b, start, length, anchor_offset)
        self.check()
        segments = windows(a, b, start, length)
        with ThreadPoolExecutor(max_workers=2) as pool:
            def pair(fn, args, times, seconds):
                return tuple(pool.map(self._extract, (fn, fn), (a, b), args, times, (seconds, seconds)))

            sizes, tracks = zip(*pool.map(self._extract, (self._run, self._run), (a, b)))
            sounds = []
            for x, y, seconds in segments:
                sound = None
                if None not in tracks:
                    u, v = pair(self._sound, tracks, (x, y), seconds)
                    if u is not None and v is not None:
                        sound = sound_offset(u, v)
                sounds.append(sound)
            # 只有长选段的两个独立窗口都有一致的强声音时才尝试短复核。
            early = (len(segments) == 2 and all(s and s.strong for s in sounds)
                     and abs(sounds[0].offset - sounds[1].offset) <= RULES["audio"]["early_drift"])
            offsets, methods = [], []
            for (x, y, seconds), sound in zip(segments, sounds):
                for probe in ([10, seconds] if early else [seconds]):
                    try:
                        pictures = pair(self._picture, sizes, (x, y), probe)
                        delta, method = compare(*pictures, sound, early=probe < seconds)
                        break
                    except AlignmentError:
                        self.check()
                        if probe == seconds:
                            raise
                offsets.append(x - y + delta)
                methods.append(method)
            self.check()
        if max(offsets) - min(offsets) > MATCH["drift"] + 1e-6:
            raise EvidenceError("选段首尾偏移冲突，请检查录像是否中断。")
        if any(not _matches_revision(src) for src in (a, b)):
            raise AlignmentError("录像已变化，请重新选择。")
        offset = round(median(offsets), 6)
        if min(start + length, offset + b.duration) - max(start, offset) < 30 - 1e-9:
            raise CoverageError("对齐后共同录像不足 30 秒，请重新选段。")
        return {"offset": offset, "method": "画面" if "画面" in methods else methods[0]}
