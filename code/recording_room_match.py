"""两端独立取样。对端只能描述选段和有限的数值特征，不能指定解码文件或扩展窗口。"""

from math import isfinite
from statistics import median

import numpy as np

import recording_matching as matching
from recording_alignment import BINS, MATCH, AlignmentError, Event, EvidenceError, compare, sound_offset


def require(ok):
    if not ok:
        raise AlignmentError("房间消息或授权范围无效，请重新加入。")


def number(value, lo, hi):
    return type(value) in (int, float) and lo <= value <= hi


def span(start, length, duration=86400):
    require(number(start, 0, duration) and number(length, 30, 300)
            and start + length <= duration and round(start, 6) == start and round(length, 6) == length)
    return start, length


def public_query(q):
    # 不传战绩、文件标记和选段外事件。只有这四项能进入查询消息。
    event = q.champion
    if event is None or not number(event, q.start, q.start + q.length):
        event = None
    return dict(origin=q.origin, start=q.start, length=q.length, champion=event)


def parse_query(data):
    require(set(data) == {"origin", "start", "length", "champion"} and number(data["origin"], 0, 1e11))
    start, length = span(data["start"], data["length"])
    event = data["champion"]
    require(event is None or number(event, start, start + length))
    return matching.Query(data["origin"], start, length, event, {})


def common(q, offer, offset):
    # 以微秒整数求交，避免 29.999999 秒被舍入成 30 秒。B 晚开录为正。
    a, b, x, y, d = (round(v * 1e6) for v in (q.start, offer["start"], q.length, offer["length"], offset))
    lo, hi = max(a, b+d), min(a+x, b+y+d)
    return dict(a=lo/1e6, b=(lo-d)/1e6, duration=(hi-lo)/1e6, offset=d/1e6)


def windows(q, offer):
    require(set(offer) == {"start", "length", "rough", "game"} and type(offer["game"]) is bool
            and number(offer["rough"], -86400, 86400))
    span(offer["start"], offer["length"])
    area = common(q, offer, offer["rough"])
    a, b, length = area["a"], area["b"], area["duration"]
    if length < 30 - MATCH["radius"]:
        raise AlignmentError("两段录像重叠过短，请重新选段。")
    if length <= 60:
        return [(a, b, length)]
    return [(a, b, 30), (round(a+length-30, 6), round(b+length-30, 6), 30)]


def extract(src, size, track, segments, host, *, worker):
    """只在双方授权后调用。长选段只取首尾，不发送像素或 PCM。"""
    result = []
    for a, b, seconds in segments:
        t = a if host else b
        worker.check()
        picture = worker._picture(src, size, t, seconds)
        sound = worker._sound(src, track, t, seconds) if track is not None else None
        result.append(dict(events=[[e.kind, float(e.time), e.bits] for e in picture],
                           energy="" if sound is None else sound[:round(seconds * BINS)].tobytes().hex()))
    worker.check()
    return result


def _decode(part, seconds, game):
    require(isinstance(part, dict) and set(part) == {"events", "energy"})
    rows, energy = part["events"], part["energy"]
    require(isinstance(rows, list) and len(rows) <= 1024 and isinstance(energy, str)
            and len(energy) <= (2 * round(seconds * BINS) if game else 0))
    events = []
    for row in rows:
        require(isinstance(row, list) and len(row) == 3)
        kind, time, bits = row
        require(kind in ("feed", "ring", "closing", "players", "squads")
                and number(time, events[-1].time if events else 0, seconds)
                and type(bits) is int and 0 <= bits < 2**96)
        events.append(Event(kind, time, bits))
    return events, np.frombuffer(bytes.fromhex(energy), dtype="u1")


def decode(parts, segments, game):
    require(isinstance(parts, list) and len(parts) == len(segments))
    return [_decode(part, seconds, game) for part, (_, _, seconds) in zip(parts, segments)]


def verify(q, offer, segments, left, right):
    offsets = []
    for (a, b, _), (u, s), (v, t) in zip(segments, left, right, strict=True):
        sound = sound_offset(s, t) if len(s) and len(t) else None
        delta, _ = compare(u, v, sound)
        require(isfinite(delta) and abs(delta) <= MATCH["radius"] + 1e-6)
        offsets.append(a - b + delta)
    if max(offsets) - min(offsets) > MATCH["drift"] + 1e-6:
        raise EvidenceError("选段首尾偏移冲突，请检查录像是否中断。")
    result = common(q, offer, median(offsets))
    if result["duration"] < 30:
        raise EvidenceError("对齐后共同录像不足 30 秒，请重新选段。")
    return result
