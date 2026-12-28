"""虚拟局域网直连双向零落盘分段流控制 令牌桶限速与 32 MB 内存 LRU 缓存"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from typing import Callable

import recorder
import recording_duo_ext
import recording_duo_vlan_net as net
import recording_room_media as media
import recording_share_pack
from recording_duo_vlan_net import DIAGNOSTIC_MESSAGES, VlanError

MAX_CACHE_BYTES = 32 * 1024 * 1024
MAX_CACHE_PARTS = 20
MAX_CAP_MBPS = 64.0
DEFAULT_WAIT_SECONDS = 4.0
PART_WAIT_TIMEOUT = 25.0


def block_size(cap_mbps: float | None = None) -> int:
    """按带宽上限动态计算 4 KB 到 32 KB 的写出块大小"""
    if not cap_mbps or not math.isfinite(cap_mbps) or cap_mbps <= 0:
        return 32768
    return max(4096, min(32768, int(float(cap_mbps) * 2000)))


class TokenPacer:
    """虚拟发送时刻令牌桶 空闲与恢复不攒令牌 避免突发抖动"""

    def __init__(self, cap_mbps: float = 0.0, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._cap = 0.0
        self._due = self._clock()
        self.set_cap(cap_mbps)

    @property
    def cap_mbps(self) -> float:
        with self._lock:
            return self._cap

    def set_cap(self, mbps: float) -> float:
        if isinstance(mbps, bool) or not isinstance(mbps, (int, float)) or not math.isfinite(mbps):
            raise VlanError("限速档位无效。", code="invalid_clip")
        val = float(mbps)
        if val < 0.0 or val > MAX_CAP_MBPS:
            raise VlanError("限速档位超出允许范围。", code="invalid_clip")
        with self._lock:
            if val != self._cap:
                self._cap = val
                self._due = self._clock()
                self._wake.set()
            return self._cap

    def block_size(self, cap: float | None = None) -> int:
        return block_size(self.cap_mbps if cap is None else cap)

    def charge(self, size: int) -> None:
        if size <= 0:
            return
        with self._lock:
            cap = self._cap
            if cap <= 0.0:
                return
            now = self._clock()
            cost = (float(size) * 8.0) / (cap * 1_000_000.0)
            # 最多追赶半块计时误差 空闲和恢复不攒令牌
            self._due = max(self._due, now - min(0.012, cost / 2.0)) + cost

    def wait(self, cancel_event: threading.Event | None = None) -> None:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            with self._lock:
                delay = self._due - self._clock()
                self._wake.clear()
            if delay <= 0.0005:
                return
            step = min(delay, 0.1)
            if self._wake.wait(step):
                continue

    def write_paced(self, write_fn: Callable[[bytes], None], data: bytes, cancel_event: threading.Event | None = None) -> None:
        mv = memoryview(data)
        pos, total = 0, len(mv)
        while pos < total:
            self.wait(cancel_event)
            if cancel_event is not None and cancel_event.is_set():
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            step = self.block_size()
            chunk = bytes(mv[pos:pos + step])
            write_fn(chunk)
            self.charge(len(chunk))
            pos += len(chunk)


class SegmentCache:
    """严格受限的纯内存 LRU 分段缓存 上限 32 MB 且最多 20 段"""

    def __init__(self, *, max_bytes: int = MAX_CACHE_BYTES, max_parts: int = MAX_CACHE_PARTS):
        self._max_bytes = int(max_bytes)
        self._max_parts = int(max_parts)
        self._lock = threading.Lock()
        self._items: OrderedDict[tuple[int, int], dict] = OrderedDict()
        self._bytes = 0

    def get(self, clip_gen: int, index: int) -> dict | None:
        key = (int(clip_gen), int(index))
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            self._items.move_to_end(key)
            return dict(item)

    def put(self, clip_gen: int, index: int, part: dict) -> bool:
        data = part.get("bytes")
        if not isinstance(data, (bytes, bytearray)):
            return False
        size = len(data)
        if size <= 0 or size > self._max_bytes:
            return False
        key = (int(clip_gen), int(index))
        stored = {**part, "bytes": bytes(data), "size": size}
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old["size"]
            while self._items and (self._bytes + size > self._max_bytes or len(self._items) >= self._max_parts):
                _, evicted = self._items.popitem(last=False)
                self._bytes -= evicted["size"]
            self._items[key] = stored
            self._bytes += size
        return True

    def evict_gen(self, clip_gen: int) -> int:
        target = int(clip_gen)
        removed = 0
        with self._lock:
            for key in [k for k in self._items if k[0] == target]:
                old = self._items.pop(key)
                self._bytes -= old["size"]
                removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "parts": len(self._items),
                "bytes": self._bytes,
                "max_bytes": self._max_bytes,
                "max_parts": self._max_parts,
            }


def prepare_stream_clip(
    mp4_path,
    raw_meta,
    *,
    ffmpeg: str | None = None,
    start: float = 0.0,
    length: float = 90.0,
    cancel: threading.Event | None = None,
) -> dict:
    """校验本机录像与选段范围 生成脱敏元数据与零落盘分段转码器"""
    if not net._is_finite_number(start) or float(start) < 0.0:
        raise VlanError("片段起点无效。", code="invalid_clip")
    if not net._is_finite_number(length) or not (
        recording_share_pack.MIN_CLIP_SECONDS <= float(length) <= recording_share_pack.MAX_CLIP_SECONDS
    ):
        raise VlanError("直连片段时长需在 30 秒至 5 分钟之间。", code="invalid_clip")
    try:
        src_mp4 = recording_share_pack._validate_local_file(mp4_path, label="录像文件")
    except recording_share_pack.PackError as exc:
        raise VlanError(str(exc), code="invalid_clip") from None
    duration = recorder.mp4_duration(src_mp4)
    if duration is None or not math.isfinite(duration) or duration < recording_share_pack.MIN_CLIP_SECONDS:
        raise VlanError("录像不足 30 秒或无法读取时长，无法用于直连复盘。", code="invalid_clip")
    sel_start = round(float(start), 3)
    sel_len = round(float(length), 3)
    if sel_start + sel_len > float(duration) + 1e-6:
        raise VlanError("选段超出录像时长，请调整起点或时长。", code="invalid_clip")
    game_track = media.detect_game_track(ffmpeg, src_mp4, raw_meta)
    clip_range = [sel_start, round(sel_start + sel_len, 3)]
    has_meta = recording_duo_ext.has_valid_started(raw_meta)
    if has_meta:
        duo_meta = recording_share_pack.build_duo_meta(
            raw_meta,
            cut_start=sel_start,
            clip_range=clip_range,
            clip_duration=sel_len,
            keep_audio_tracks=(game_track is not None),
        )
    else:
        events = []
        raw_events = raw_meta.get("events") if isinstance(raw_meta, dict) else None
        if isinstance(raw_events, list):
            for item in raw_events:
                if len(events) >= recording_share_pack.MAX_EVENTS:
                    break
                if (
                    isinstance(item, dict)
                    and item.get("kind") in recording_share_pack.ALLOWED_EVENT_KINDS
                    and net._is_finite_number(item.get("t"))
                ):
                    rel_t = float(item["t"]) - sel_start
                    if 0.0 <= rel_t <= sel_len + 1e-6:
                        events.append({"t": round(rel_t, 3), "kind": str(item["kind"])})
        duo_meta = {
            "format": recording_share_pack.PACK_FORMAT,
            "schema_version": recording_share_pack.SUPPORTED_SCHEMA_VERSION,
            "min_evo_version": recording_share_pack.MIN_EVO_VERSION,
            "clip_range": clip_range,
            "match": {},
            "events": events,
        }
        if game_track is not None:
            duo_meta["audio"] = {"tracks": ["game"]}
    duo_meta = net.sanitize_vlan_meta(duo_meta)
    try:
        encoder = media.SegmentEncoder(
            ffmpeg, src_mp4, clip_start=sel_start, clip_duration=sel_len,
            game_track=game_track, cancel=cancel,
        )
    except media.SegmentError as exc:
        raise VlanError(str(exc), code="invalid_clip") from None
    has_audio = game_track is not None
    audio_note = "仅传纯净游戏声" if has_audio else "无独立游戏轨，已默认静音防泄语音/音乐"
    return {
        "path": src_mp4,
        "meta": duo_meta,
        "start": sel_start,
        "duration": sel_len,
        "has_meta": has_meta,
        "has_audio": has_audio,
        "audio_note": audio_note,
        "encoder": encoder,
    }


class StreamController:
    """直连双视角分段流状态协调器 管理缓存 点单队列 暂停与限速"""

    def __init__(self, *, cancel_event: threading.Event | None = None, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._want_cond = threading.Condition(self._lock)
        self._part_cond = threading.Condition(self._lock)
        self._cancel = cancel_event or threading.Event()
        self.pacer = TokenPacer(0.0, clock=clock)
        self.local_cache = SegmentCache()
        self.peer_cache = SegmentCache()
        self._encoder: media.SegmentEncoder | None = None
        self._local_gen = 0
        self._peer_gen = 0
        self._pause_transfer = False
        self._pause_by = ""
        self._want_seq = 0
        self._host_want: dict | None = None
        self._peer_error: str | None = None

    def set_local_encoder(self, gen: int, encoder: media.SegmentEncoder | None) -> None:
        with self._lock:
            old = self._encoder
            self._encoder = encoder
            self._local_gen = int(gen)
        # 锁外打断旧转码并清空旧代分段缓存
        if old is not None and old is not encoder:
            old.cancel_current()
        self.local_cache.clear()

    def set_peer_gen(self, gen: int) -> None:
        with self._lock:
            self._peer_gen = int(gen)
            self._host_want = None
            self._peer_error = None
            self._want_seq += 1
            self._want_cond.notify_all()
            self._part_cond.notify_all()
        self.peer_cache.clear()

    def set_pause(self, paused: bool, *, by: str = "host") -> dict:
        flag = bool(paused)
        with self._lock:
            self._pause_transfer = flag
            self._pause_by = (by if flag else "")
            enc = self._encoder
            self._want_seq += 1
            self._want_cond.notify_all()
            self._part_cond.notify_all()
        if flag and enc is not None:
            enc.cancel_current()
        return self.snapshot()

    def set_cap(self, mbps: float) -> dict:
        self.pacer.set_cap(mbps)
        with self._lock:
            self._want_seq += 1
            self._want_cond.notify_all()
        return self.snapshot()

    def is_paused(self) -> bool:
        with self._lock:
            return self._pause_transfer

    def get_local_part(self, gen: int, index: int, *, rate: int = 1500, serial: int | None = None, allow_cached: bool = True) -> dict:
        with self._lock:
            if self._cancel.is_set():
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            if int(gen) != self._local_gen or self._encoder is None:
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
            paused = self._pause_transfer
            enc = self._encoder
        cached = self.local_cache.get(gen, index) if allow_cached else None
        if cached is not None:
            return cached
        if paused:
            raise VlanError("传输已暂停，仅可播放已缓存分段。", code="paused")
        try:
            part = enc.encode_part(int(index), rate=int(rate), serial=serial)
        except media.SegmentError as exc:
            raise VlanError(str(exc), code="encode_failed") from None
        with self._lock:
            if int(gen) != self._local_gen or self._cancel.is_set():
                raise VlanError(DIAGNOSTIC_MESSAGES["not_ready"], code="not_ready")
        self.local_cache.put(gen, index, part)
        return part

    def store_peer_part(self, gen: int, index: int, data: bytes, *, rate: int = 1500, serial: int = 0, expected_hash: str = "") -> dict:
        if not media.validate_fmp4(data):
            raise VlanError("收到无效的分段媒体数据。", code="invalid_clip")
        import hashlib

        digest = hashlib.sha256(data).hexdigest()
        if expected_hash and digest != expected_hash.lower():
            raise VlanError("分段校验和不匹配。", code="invalid_clip")
        part = {
            "gen": int(gen),
            "index": int(index),
            "rate": int(rate),
            "serial": int(serial),
            "size": len(data),
            "hash": digest,
            "bytes": bytes(data),
        }
        with self._lock:
            if int(gen) != self._peer_gen:
                raise VlanError("分段已过时，请同步最新片段。", code="stale_gen")
            self.peer_cache.put(gen, index, part)
            if self._host_want and self._host_want.get("gen") == int(gen) and self._host_want.get("index") == int(index):
                self._host_want = None
            self._peer_error = None
            self._part_cond.notify_all()
        return {"ok": True, "gen": int(gen), "index": int(index), "size": len(data), "hash": digest}

    def fail_peer_want(self, message: str) -> None:
        with self._lock:
            self._peer_error = str(message or "对方分段准备失败。")
            self._host_want = None
            self._part_cond.notify_all()

    def request_peer_part(self, gen: int, index: int, *, rate: int = 1500, serial: int = 0, timeout: float = PART_WAIT_TIMEOUT) -> dict:
        cached = self.peer_cache.get(gen, index)
        if cached is not None:
            return cached
        deadline = time.monotonic() + max(0.2, float(timeout))
        with self._lock:
            if self._cancel.is_set():
                raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
            if int(gen) != self._peer_gen:
                raise VlanError("片段已切换，请刷新分段。", code="stale_gen")
            if self._pause_transfer:
                raise VlanError("传输已暂停，仅可播放已缓存分段。", code="paused")
            self._peer_error = None
            self._want_seq += 1
            self._host_want = {
                "seq": self._want_seq,
                "gen": int(gen),
                "index": int(index),
                "rate": int(rate),
                "serial": int(serial or 0) or self._want_seq,
            }
            self._want_cond.notify_all()
            while True:
                hit = self.peer_cache.get(gen, index)
                if hit is not None:
                    return hit
                if self._cancel.is_set():
                    raise VlanError(DIAGNOSTIC_MESSAGES["closed"], code="closed")
                if int(gen) != self._peer_gen:
                    raise VlanError("片段已切换，请刷新分段。", code="stale_gen")
                if self._pause_transfer:
                    raise VlanError("传输已暂停，仅可播放已缓存分段。", code="paused")
                if self._peer_error:
                    err = self._peer_error
                    self._peer_error = None
                    raise VlanError(err, code="encode_failed")
                remain = deadline - time.monotonic()
                if remain <= 0:
                    raise VlanError("等待队友分段超时，请检查连接或重试。", code="timeout")
                self._part_cond.wait(min(remain, 0.25))

    def poll_want(self, *, after_seq: int = 0, wait: float = DEFAULT_WAIT_SECONDS) -> dict:
        deadline = time.monotonic() + max(0.0, min(float(wait), 10.0))
        with self._lock:
            while True:
                if self._cancel.is_set():
                    return {"ok": False, "code": "closed", "want": None, "seq": self._want_seq, "pause_transfer": True, "cap_mbps": self.pacer.cap_mbps}
                want = None if self._pause_transfer else (dict(self._host_want) if self._host_want else None)
                if want is not None and want["seq"] > int(after_seq):
                    return {
                        "ok": True,
                        "want": want,
                        "seq": self._want_seq,
                        "pause_transfer": self._pause_transfer,
                        "cap_mbps": self.pacer.cap_mbps,
                    }
                if self._want_seq > int(after_seq) and self._pause_transfer:
                    return {
                        "ok": True,
                        "want": None,
                        "seq": self._want_seq,
                        "pause_transfer": True,
                        "cap_mbps": self.pacer.cap_mbps,
                    }
                remain = deadline - time.monotonic()
                if remain <= 0:
                    return {
                        "ok": True,
                        "want": want,
                        "seq": self._want_seq,
                        "pause_transfer": self._pause_transfer,
                        "cap_mbps": self.pacer.cap_mbps,
                    }
                self._want_cond.wait(min(remain, 0.25))

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "pause_transfer": self._pause_transfer,
                "pause_by": self._pause_by,
                "cap_mbps": self.pacer.cap_mbps,
                "local_gen": self._local_gen,
                "peer_gen": self._peer_gen,
                "local_cache": self.local_cache.stats(),
                "peer_cache": self.peer_cache.stats(),
            }

    def close(self) -> None:
        with self._lock:
            enc = self._encoder
            self._encoder = None
            self._host_want = None
            self._want_cond.notify_all()
            self._part_cond.notify_all()
        if enc is not None:
            enc.cancel_current()
        self.local_cache.clear()
        self.peer_cache.clear()
