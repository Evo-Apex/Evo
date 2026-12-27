"""从本人卡片的像素框推算左右队友区域。"""

import math
import re
import statistics
from dataclasses import replace

import game_lang
import layout

TEAMMATE_SLOTS = ("left", "right")
CARD_FIELDS = {"name": "player_name", "kda": "kda", "damage": "damage", "survival_time": "survival_time",
               "revives": "revives", "respawns": "respawns"}
_CARD_STAT_FIELDS = ("kda", "damage", "survival_time", "revives", "respawns")
_SLOT_FIELDS = (*CARD_FIELDS, "id")
TEAMMATE_FIELD_NAMES = tuple(f"teammate_{slot}_{field}" for slot in TEAMMATE_SLOTS for field in _SLOT_FIELDS)


def teammate_field_label(name, cfg):
    _, slot, field = name.split("_", 2)
    label = {"name": "名字", "id": "ID"}.get(field) or cfg["fields"][field]["label"]
    return f"{'左' if slot == 'left' else '右'}队友 · {label}"


def _valid_box(roi):
    return (isinstance(roi, (tuple, list)) and len(roi) == 4
            and all(isinstance(value, (int, float)) and math.isfinite(value) for value in roi)
            and min(roi[2:]) > 0)


def _clip(roi, bounds):
    x, y, w, h = roi
    left, top, cw, ch = bounds
    x0, y0 = max(left, round(x)), max(top, round(y))
    x1, y1 = min(left + cw, round(x + w)), min(top + ch, round(y + h))
    if x1 > x0 and y1 > y0:
        return x0, y0, x1 - x0, y1 - y0


def _horizontal_scale(fields, official, base_size, content_size, base_transform=None):
    if (isinstance(base_transform, (tuple, list)) and len(base_transform) == 4
            and type(base_transform[2]) in (int, float)
            and math.isfinite(base_transform[2]) and base_transform[2] > 0):
        return base_transform[2]
    ratios = [fields[name][2] / official[name]["roi"][2]
              for name in _CARD_STAT_FIELDS
              if name in fields and name in official and official[name]["roi"][2] > 0]
    if len(ratios) >= 2:
        return statistics.median(ratios)
    base_w, base_h = base_size
    cw, ch = content_size
    if ch > 0 and cw / ch > base_w / base_h + layout.SAME_ASPECT:
        return ch / base_h
    return cw / base_w


def derive_teammate_rois(field_rois: dict, image_size, cfg: dict | None = None,
                         content_rect=None, base_transform=None) -> dict[str, tuple[int, int, int, int]]:
    """平移已校准的本人框，按卡片尺度定位 ID，优先使用队友的显式框。"""
    cfg = game_lang.load("summary.json") if cfg is None else cfg
    width, height = image_size
    bounds = content_rect or (0, 0, width, height)
    _, _, cw, ch = bounds
    fields = {name: roi for name, roi in field_rois.items() if _valid_box(roi)}
    official = cfg["fields"]
    base_w, base_h = cfg["base_resolution"]
    pid_x, pid_y, pid_w, pid_h = cfg["teammates"]["player_id"]["roi"]
    kda, respawns = fields.get("kda"), fields.get("respawns")
    sx = _horizontal_scale(fields, official, (base_w, base_h), (cw, ch), base_transform)
    resp_y = official["respawns"]["roi"][1]
    sy = ch / base_h
    if kda and respawns and respawns[1] > kda[1]:
        sy = (respawns[1] - kda[1]) / (resp_y - official["kda"]["roi"][1])
    # 部分校准配置只有几行数字，仍可用同列的任一行估算 ID 的位置。
    row = next((name for name in ("respawns", "kda", "damage", "survival_time", "revives") if name in fields), None)
    id_dx = pid_x - official["kda"]["roi"][0]
    result = {}
    for slot in TEAMMATE_SLOTS:
        dx = round(cfg["teammates"]["offsets"][slot] * sx)
        prefix = f"teammate_{slot}_"
        candidates = {}
        for name, own in CARD_FIELDS.items():
            if own in fields:
                x, y, w, h = fields[own]
                candidates[name] = (x + dx, y, w, h)
        if row:
            x = (kda or fields[row])[0] + dx + round(id_dx * sx)
            y = fields[row][1] + round((pid_y - official[row]["roi"][1]) * sy)
            candidates["id"] = (x, y, round(pid_w * sx), round(pid_h * sy))
        for name in _SLOT_FIELDS:
            key = prefix + name
            roi = _clip(fields[key], bounds) if key in fields else None
            if roi is None and name in candidates:
                roi = _clip(candidates[name], bounds)
            if roi is not None:
                result[key] = roi
    return result


def align_teammate_id_boxes(img, engine, profile, cfg, center_transform, preserved=()):
    """自动校准总结页时，把未人工确认的队友 ID 框垂直贴齐到实图文字行，消除纵轴缩放外推漂移。"""
    from screens import FLAT
    from summary_page import clean
    from teammates import read_player_id

    from .anchors import read_text_lines
    from .geometry import image_to_normalized, normalized_to_image
    from .resolver import unmap_box

    size = profile.resolution
    cx, cy_top, cw, ch = profile.content_rect
    spec = cfg["teammates"]["player_id"]
    lo, hi = spec["length"]
    min_score = cfg["min_score"]
    replace_map = cfg["replace"]
    kda_item = profile.fields.get("kda")
    kda_roi = normalized_to_image(kda_item.normalized_roi, size) if kda_item else None
    origin = (tuple(pos - off for pos, off in zip(kda_roi[:2], kda_item.anchor_offset))
              if kda_item and kda_item.anchor and kda_item.anchor_offset else None)
    snapped_y, boxes = {}, {}
    for name in ("teammate_left_id", "teammate_right_id"):
        if name in preserved or name not in profile.fields:
            continue
        x, y, w, h = (round(v) for v in normalized_to_image(profile.fields[name].normalized_roi, size))
        boxes[name] = (x, y, w, h)
        pad_y = max(h, round(h * 1.4))
        sy0, sy1 = max(cy_top, y - pad_y), min(cy_top + ch, y + h + pad_y)
        sx0, sx1 = max(cx, x), min(cx + cw, x + w)
        if sy1 <= sy0 or sx1 <= sx0 or img[sy0:sy1, sx0:sx1].var() < FLAT:
            continue
        best = None
        for line in read_text_lines(engine, img, (sx0, sy0, sx1 - sx0, sy1 - sy0)):
            if line.score < min_score:
                continue
            digits = max(re.findall(r"\d+", clean(line.text, replace_map)), key=len, default="")
            if lo <= len(digits) <= hi:
                _, ly, _, lh = line.box
                center_y = ly + lh / 2
                dist = abs(center_y - (y + h / 2))
                if best is None or dist < best[0]:
                    best = dist, center_y
        if best is not None:
            new_y = max(cy_top, min(cy_top + ch - h, round(best[1] - h / 2)))
            candidate = (x, new_y, w, h)
            if read_player_id(engine, img, spec["roi"], cfg, spec["length"], pixel_roi=candidate) is not None:
                snapped_y[name] = new_y
    if not snapped_y:
        return profile
    shared_y = round(sum(snapped_y.values()) / len(snapped_y))
    updated = dict(profile.fields)
    for name, (x, _, w, h) in boxes.items():
        new_y = snapped_y.get(name, max(cy_top, min(cy_top + ch - h, shared_y)))
        roi = (x, new_y, w, h)
        item = updated[name]
        offset = tuple(pos - start for pos, start in zip(roi[:2], origin)) if origin else item.anchor_offset
        updated[name] = replace(item, normalized_roi=image_to_normalized(roi, size),
                                base_roi=unmap_box(roi, center_transform), anchor_offset=offset)
    return replace(profile, fields=updated)
