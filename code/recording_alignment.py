"""双人复盘的离线特征和比较。事件时间相对各自窗口，单位秒，偏移始终是 A − B。"""

import json
from collections import Counter
from functools import lru_cache
from statistics import median
from typing import NamedTuple

import numpy as np

from paths import CONFIG_DIR

RULES = json.loads((CONFIG_DIR / "recording_alignment.json").read_text(encoding="utf-8"))
FPS = RULES["fps"]
MATCH = RULES["match"]
AUDIO = RULES["audio"]
CLOCK = {"ring", "closing"}
BINS = 250  # 8 kHz，每 32 个样本一格


class AlignmentError(Exception):
    """只携带可直接显示的失败原因，不带路径或解码日志。"""


class EvidenceError(AlignmentError):
    """已完成核对，但证据不足或冲突。"""


class Event(NamedTuple):
    kind: str
    time: float
    bits: int


class Sound(NamedTuple):
    offset: float
    strong: bool


@lru_cache(maxsize=8)
def _projection(size):
    # 固定随机投影，缓存的是矩阵，不含任何录像数据。
    return np.random.default_rng(43).standard_normal((96, size), dtype=np.float32)


def _signature(tile):
    flat = tile.astype(np.float32).ravel()
    bits = (_projection(flat.size) * (flat - flat.mean())).sum(axis=1) > 0
    return int.from_bytes(np.packbits(bits).tobytes(), "big")


def _digits(tile, kind, visible=True):
    rule = RULES["digits"]
    low, high = np.percentile(tile, [10, 90], axis=(1, 2))
    mask = tile > ((low + high) / 2)[:, None, None]
    ink = mask.mean((1, 2))
    valid = ((high - low > rule["contrast"]) & (high > rule["bright"]) & visible
             & (ink > rule["min_ink"]) & (ink < rule["max_ink"]))
    diff = (mask[1:] != mask[:-1]).mean((1, 2))
    times = []
    for i in np.flatnonzero(diff > rule["change"]) + 1:
        if i < 3 or i + 3 > len(tile) or not valid[i-3:i+3].all():
            continue
        if max(diff[i-3:i-1].max(), diff[i:i+2].max()) > rule["stable"]:
            continue
        before = mask[i-3:i].sum(0) >= 2
        after = mask[i:i+3].sum(0) >= 2
        if (before != after).mean() >= rule["difference"]:
            times.append(Event(kind, i / FPS, _signature(np.stack((before, after)))))
    for event in times:
        if kind not in CLOCK or any(abs(abs(event.time - e.time) - 1) < rule["tick_error"] for e in times):
            yield event


def _players(tile, visible):
    # 低分辨率下细数字变化很小，比较去背景后的笔画。
    rule = RULES["players"]
    x = tile.astype(np.float32)
    ink = -(x[:, 1:, 1:] + x[:, 1:, :-1] + x[:, :-1, 1:] + x[:, :-1, :-1])
    ink = (ink - ink.mean((1, 2), keepdims=True)) / ink.std((1, 2), keepdims=True).clip(rule["floor"])
    last = -1
    for i in np.flatnonzero(np.abs(np.diff(ink, axis=0)).mean((1, 2)) > rule["change"]) + 1:
        if i < 5 or i + 5 > len(x) or not visible[i-5:i+5].all() or i / FPS - last < rule["gap"]:
            continue
        pre, post = ink[i-5:i-1], ink[i+1:i+5]
        a, b = pre.mean(0), post.mean(0)
        if min(a.std(), b.std()) < rule["min_std"] or max(abs(pre-a).mean(), abs(post-b).mean()) > rule["noise"]:
            continue
        if abs(a-b).mean() >= rule["difference"] and abs(a-b).max() >= rule["peak"]:
            last = i / FPS
            yield Event("players", last, _signature(np.stack((a, b))))


def _feed(tile):
    # 最新通知的局部对比度。只比较轮廓变化，不做文字识别。
    rule = RULES["feed"]
    x = tile.astype(np.float32)
    mid = x[:, 2:-2]
    strokes = np.minimum(mid - rule["bright"], mid - (x[:, :-4] + x[:, 4:]) / 2)
    cells = strokes.clip(0, rule["clip"]).reshape(len(x), 4, 4, -1, 4).mean((2, 4))
    flat = cells.reshape(len(x), -1)
    contrast = flat.std(1)
    norm = (flat - flat.mean(1, keepdims=True)) / contrast[:, None].clip(1)
    jump = 1 - (norm[1:] * norm[:-1]).mean(1)
    last = -1
    for i in np.flatnonzero(jump > rule["change"]) + 1:
        if i < 3 or i + 6 > len(x) or i / FPS - last < rule["gap"]:
            continue
        if contrast[i:i+6].min() < rule["contrast"] or jump[i:i+5].max() > rule["stable"]:
            continue
        pattern = norm[i:i+6].mean(0)
        if np.mean(pattern * norm[i-3:i]) <= rule["similarity"]:
            last = i / FPS
            yield Event("feed", last, _signature(pattern))


def events(raw):
    """输入为按媒体时间均匀采样的灰度拼图，上排左时钟右人数，下排通知。"""
    tiles = RULES["tiles"]
    width, height = tiles["feed"][2:]
    frames = np.frombuffer(raw, "u1").reshape(-1, tiles["clock"][3] + height, width)

    def region(name):
        x, y, w, h = RULES["regions"][name]
        if name not in CLOCK:
            x += tiles["clock"][2]
        return frames[:, y:y+h, x:x+w]

    rule = RULES["players"]
    icon = region("icon").mean((1, 2))
    visible = (icon < rule["dark"]) & (region("panel").mean((1, 2)) - icon > rule["contrast"])
    found = [*_digits(region("ring"), "ring"), *_digits(region("closing"), "closing"),
             *_digits(region("squads"), "squads", visible), *_players(region("players"), visible),
             *_feed(frames[:, -height:])]
    return sorted(found, key=lambda e: e.time)


def energy(raw):
    samples = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    delta = np.diff(samples, prepend=samples[:1])
    power = (delta[:delta.size // 32 * 32].reshape(-1, 32) ** 2).mean(1)
    return (np.sqrt(power) * AUDIO["gain"]).clip(0, 255).astype("u1")


def _peak(a, b, radius):
    # 每个滞后只在真实交集内算归一化互相关。多看一点，排除范围边缘的假峰。
    size = min(len(a), len(b))
    if size - radius < 2 * BINS:
        return None
    a, b = a[:size].astype(float), b[:size].astype(float)
    lag = np.arange(-radius, radius + 1)
    begin, end = np.maximum(0, -lag), np.minimum(size, size - lag)
    n = end - begin

    def sums(values, shift):
        prefix = np.append(0, values.cumsum())
        return prefix[end+shift] - prefix[begin+shift]

    x, y = sums(a, lag), sums(b, 0)
    xx, yy = sums(a*a, lag), sums(b*b, 0)
    xy = np.correlate(np.pad(a, radius), b, "valid")
    scale = np.sqrt((n*xx - x*x) * (n*yy - y*y))
    scores = np.divide(n*xy - x*y, scale, out=np.full(len(n), -1.), where=scale > 0)
    i = scores.argmax()
    others = abs(lag - lag[i]) > AUDIO["separation"] * BINS
    if scores[i] < AUDIO["correlation"] or np.any(scores[others] > scores[i] - AUDIO["margin"]):
        return None
    return int(lag[i]), scores[i]


def sound_offset(a, b):
    """两份独立游戏声的 4 ms 能量序列。至少两个分段支持，静音、歧义和漂移都回退。"""
    peak = _peak(a, b, round((MATCH["radius"] + AUDIO["guard"]) * BINS))
    if not peak or abs(peak[0]) > MATCH["radius"] * BINS:
        return None
    lag, score = peak
    a, b = a[max(0, lag):], b[max(0, -lag):]
    size = min(len(a), len(b))
    gap = round(AUDIO["separation"] * BINS)
    support = 0
    strong = score >= AUDIO["early_peak"]
    for j in range(3):
        lo, hi = j * size // 3 + gap, (j + 1) * size // 3 - gap
        part = _peak(a[lo:hi], b[lo:hi], round(AUDIO["guard"] * BINS))
        if not part:
            continue
        if abs(part[0]) > AUDIO["drift"] * BINS:
            return None
        support += 1
        strong &= part[1] >= AUDIO["early_part"] and abs(part[0]) <= AUDIO["early_drift"] * BINS
    return Sound(lag / BINS, bool(strong and support == 3)) if support >= 2 else None


def candidate_shifts(left, right, min_shift, max_shift, *, max_peaks=4):
    """在给定偏移范围内聚合画面事件投票 返回最多 max_peaks 个粗偏移候选"""
    if not left or not right or max_peaks <= 0 or min_shift > max_shift + 1e-6:
        return []
    votes = []
    for idx, ea in enumerate(left):
        weight = 1 if ea.kind in CLOCK else 2
        for eb in right:
            if ea.kind != eb.kind:
                continue
            d = ea.time - eb.time
            if not (min_shift - 1e-6 <= d <= max_shift + 1e-6):
                continue
            if (ea.bits ^ eb.bits).bit_count() <= MATCH["bits"]:
                votes.append((d, idx, weight))
    if not votes:
        return []
    votes.sort(key=lambda item: item[0])
    # 此处有意为之 滑动窗内同一 left 事件只保留最近的一票避免重复计权
    clusters = []
    lo = 0
    for i, (center_d, _, _) in enumerate(votes):
        while lo < i and center_d - votes[lo][0] > 0.12 + 1e-9:
            lo += 1
        best = {}
        j = lo
        while j < len(votes) and votes[j][0] - center_d <= 0.12 + 1e-9:
            d, idx, weight = votes[j]
            prev = best.get(idx)
            if prev is None or abs(d - center_d) < abs(prev[0] - center_d):
                best[idx] = (d, weight)
            j += 1
        score = sum(w for _, w in best.values())
        center = float(median(d for d, _ in best.values()))
        clusters.append((-score, -len(best), center))
    clusters.sort()
    min_sep = MATCH["radius"] * 0.75
    selected = []
    for _, _, center in clusters:
        if all(abs(center - prev) >= min_sep for prev in selected):
            selected.append(center)
            if len(selected) >= max_peaks:
                break
    return selected


def _pairs(left, right, early):
    # 两个方向都唯一才算一票。短复核遇到重复候选，交回完整窗口判断。
    hits = [(a, b) for a in left for b in right
            if a.kind == b.kind and abs(a.time - b.time) <= MATCH["radius"] + 1e-6
            and (a.bits ^ b.bits).bit_count() <= MATCH["bits"]]
    first = Counter(a for a, _ in hits)
    second = Counter(b for _, b in hits)
    unique = [(a, a.time - b.time) for a, b in hits if first[a] == second[b] == 1]
    if early and len(unique) != len(hits):
        raise EvidenceError("局部画面事件重复。")
    return unique


def compare(left, right, sound=None, *, early=False):
    """返回窗口内偏移秒数和依据。拒绝只有声音、单个事件、重复时钟及多组冲突。"""
    pairs = _pairs(left, right, early)
    ticks = [e.time for e, _ in pairs if e.kind in CLOCK]
    anchors = [e for e, _ in pairs if e.kind not in CLOCK]
    clock = len(ticks) >= MATCH["ticks"] and max(ticks) - min(ticks) >= MATCH["span"] - 1e-6
    separate = any(b.time - a.time >= MATCH["span"] and
                   (a.kind != b.kind or (a.bits ^ b.bits).bit_count() > MATCH["bits"])
                   for a in anchors for b in anchors)
    if not (separate or clock):
        raise EvidenceError("共同画面事件不足，请换一段或手动调整。")
    shifts = [d for _, d in pairs]
    offset = float(median(shifts))
    errors = [abs(d - offset) for d in shifts]
    if max(shifts) - min(shifts) > MATCH["spread"]:
        core = [e for e, d in pairs if abs(d - offset) <= MATCH["core"]]
        if (len(core) < 3 or core[-1].time - core[0].time < MATCH["span"]
                or not any(e.kind not in CLOCK for e in core) or max(errors) > MATCH["limit"]
                or sum(err > MATCH["outlier"] for err in errors) > 1):
            raise EvidenceError("画面事件的时间偏移冲突，请检查是否同局或有断录。")
    gap = abs(offset - sound.offset) if sound else float("inf")
    if early and (not sound or not sound.strong or not anchors or len({e.kind for e, _ in pairs}) < 2
                  or gap > MATCH["early_gap"] or max(abs(d - sound.offset) for d in shifts) > MATCH["drift"]):
        raise EvidenceError("局部证据不足。")
    if not anchors:
        if not sound or not sound.strong:
            raise EvidenceError("只有重复倒计时，缺少独立事件或稳定的游戏声。")
        if gap > MATCH["audio_gap"]:
            raise EvidenceError("游戏声与倒计时冲突，请手动调整。")
    # 声音可以有延迟，不用声音修正可靠画面。
    return offset, "画面与游戏声" if gap <= MATCH["audio_gap"] else "画面"
