"""双人复盘的本机候选筛选与核对。调用者负责提供授权卡片、按 ID 复查权限和版本。"""

from dataclasses import dataclass
from hashlib import blake2b
from time import monotonic

import recording_alignment_media as media
from recording_alignment import MATCH, RULES, AlignmentError, EvidenceError

SEARCH = RULES["search"]


@dataclass(frozen=True)
class Query:
    origin: float  # A 第一帧的时间戳
    start: float  # 以下选段和事件均为 A 原片秒
    length: float
    champion: float | None
    match: dict


def _champion(card):
    return next((e["t"] for e in card["events"] if e["kind"] == "champion"), None)


def query(a, card, start, length):
    media.windows(a, a, start, length)
    match = card["match"] or {}
    return Query(a.start, start, length, _champion(card), {k: match.get(k) for k in ("map", "mode", "placement")})


def candidates(q, cards):
    """先按时间排除无交集的录像。旁注时长有百分之一秒的舍入，边界留给实际媒体确认。"""
    ranked = []
    short = False
    end = q.start + q.length
    for card in cards:
        if not card["duo_full"] or card["only_clips"]:
            continue
        duration = card["duration"]
        rough = round(card["end"].timestamp() - duration - q.origin, 6)
        overlap = min(end, rough + duration) - max(q.start, rough)
        if overlap < 30 - MATCH["radius"] - .01:
            short |= overlap > 0
            continue
        # 同一队的冠军通知可以相互印证。战绩按结束时刻关联，可能串局，只用来打破平局。
        event = _champion(card)
        hit = (event is not None and q.champion is not None and q.start <= q.champion <= end
               and abs(q.champion - event - rough) <= MATCH["radius"])
        info = card["match"] or {}
        support = sum(v is not None and v == info.get(k) for k, v in q.match.items())
        ranked.append(((hit, support, overlap, -abs(rough)), card["id"]))
    return [rid for _, rid in sorted(ranked, reverse=True)], short


def _sample(src):
    """只对同大小的入围文件比较首、中、尾小块，保守排除疑似副本。"""
    size = src.revision[0][2]
    digest = blake2b(digest_size=16)
    with src.path.open("rb") as f:
        for pos in (0, max(0, size // 2 - 2048), max(0, size - 4096)):
            f.seek(pos)
            digest.update(f.read(4096))
    return digest.digest()


def _duplicate(src, seen):
    stamp = src.revision[0]
    for other in seen:
        old = other.revision[0]
        if stamp[1] and stamp[:2] == old[:2]:
            return True
        if stamp[2] == old[2] and _sample(src) == _sample(other):
            return True
    return False


def search(worker, a, q, ids, short, resolve, progress, previous):
    """同一个 Analysis 串行核对，共享截止时间。只复用上次同一查询中同版本的成功结果。"""
    seen = [a]
    worker.reference = a
    checked = failed = rejected = 0
    matches = []
    verified = {}
    progress(0, len(ids))
    for rid in ids[:SEARCH["limit"]]:
        try:
            worker.check()
            b = resolve(rid)
            if not _duplicate(b, seen):
                seen.append(b)
                windows = media.windows(a, b, q.start, q.length)
                result = previous.get(b) or worker.run(a, b, q.start, q.length)
                worker.check()
                offset = result["offset"]
                lo = max(q.start, offset)
                hi = min(q.start + q.length, b.duration + offset)
                if hi - lo < 30 - 1e-9:
                    short = True
                else:
                    verified[b] = result
                    matches.append(dict(result, id=rid, rough=round(b.start - a.start, 6), windows=windows,
                                        a=lo, b=lo - offset, duration=max(30, hi - lo)))
        except media.CoverageError:
            short = True
        except EvidenceError:
            rejected += 1
        except (OSError, AlignmentError):
            failed += 1
            if worker.cancel.is_set():
                raise
            if monotonic() >= worker.deadline:
                break
            continue
        checked += 1
        progress(checked, len(ids))
    if checked != len(ids):
        state = "partial"
    elif matches:
        state = "unique" if len(matches) == 1 else "multiple"
    elif rejected:
        state = "unconfirmed"
    else:
        state = "short" if short else "none"
    return dict(state=state, matches=matches, checked=checked, total=len(ids), failed=failed,
                timeout=state == "partial" and monotonic() >= worker.deadline), verified
