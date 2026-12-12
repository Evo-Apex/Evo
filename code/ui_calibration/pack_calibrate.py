"""核对开箱检测器找到的像素框，生成可以逐项补齐的本地配置。"""

from datetime import datetime, timezone

from .geometry import bars_to_content_rect, image_to_normalized
from .models import PACK_FIELDS, CalibrationProfile, FieldCalibration, packs_rule_fingerprint
from .resolver import matches_environment

PACK_FIELD_LABELS = {"pack_title": "开箱页标题", "pack_button": "开启按钮", "pack_type": "组合包类型",
                     "pack_single_anchor": "单包标题与剩余数", "pack_reward_title": "组合包奖励标题",
                     "pack_reward_grid": "奖励格子", "pack_reward_currency": "奖励货币",
                     "pack_reward_item": "选中物品", "pack_heirloom_label": "神话奖励文字"}
PACK_FIELD_PAGES = {"pack_title": ("chooser", "batch"), "pack_button": ("chooser",), "pack_type": ("chooser",),
                    "pack_single_anchor": ("single",), "pack_reward_title": ("batch",),
                    "pack_reward_grid": ("batch",), "pack_reward_currency": ("batch",),
                    "pack_reward_item": ("batch",), "pack_heirloom_label": ("batch", "single")}


def calibrate_pack_frame(frame, detector, *, detected=None, discovered_rois=None, bars=None, aspect=None,
                         existing_profile=None, refresh_fields=False) -> CalibrationProfile | None:
    """在有效画幅内回读实际像素框，保留同环境下已经验证过的开箱区域。"""
    from pack_vision import is_pack_calibration_frame

    from .anchors import detect_content_rect

    if frame is None or min(frame.shape[:2]) < detector.cfg["frame"]["min_side"]:
        return None
    if detected is None:
        detector.last_discovered_rois.clear()
        detected = detector._read_standard(frame, missing_title=True, missing_single=True)
    rois = dict(detector.last_discovered_rois if discovered_rois is None else discovered_rois)
    if not is_pack_calibration_frame(detected, rois):
        return None
    height, width = frame.shape[:2]
    size = width, height
    if bars is None:
        bounds, bars = detect_content_rect(frame, aspect)
    else:
        bounds = bars_to_content_rect(size, bars)
    if detected.page in ("batch", "single"):
        detector.discover_reward_rois(frame, detected, bounds, rois)
    fingerprint = packs_rule_fingerprint()
    existing = existing_profile
    if existing is not None and (not existing.verified or not matches_environment(
            existing, "pack", size, bars=bars, official_fingerprint=fingerprint)):
        existing = None
    fields = {name: field for name, field in existing.fields.items() if field.verified} if existing else {}
    metadata = dict(existing.metadata) if existing else {}
    variants = metadata.get("heirloom_labels")
    variants = dict(variants) if isinstance(variants, dict) else {}
    updated_variant = False
    additions = {}
    cx, cy, cw, ch = bounds
    ref_w, ref_h = detector.cfg["reference"]
    for name in PACK_FIELDS:
        new_variant = name == "pack_heirloom_label" and detected.page not in variants
        if name not in rois or (name in fields and not refresh_fields and not new_variant):
            continue
        roi = rois[name]
        x, y, w, h = roi
        if not (cx <= x < x + w <= cx + cw and cy <= y < y + h <= cy + ch):
            continue
        if detector.verify_calibration_roi(frame, name, roi, detected):
            normalized = image_to_normalized(roi, size)
            if name == "pack_heirloom_label":
                variants[detected.page] = list(normalized)
                metadata["heirloom_labels"] = variants
                updated_variant = True
                if name in fields and not refresh_fields:
                    continue
            base = ((x - cx) * ref_w / cw, (y - cy) * ref_h / ch, w * ref_w / cw, h * ref_h / ch)
            additions[name] = FieldCalibration(name, normalized, base, source="auto", verified=True)
    if not additions and not updated_variant:
        return None
    now = datetime.now(timezone.utc).isoformat()
    return CalibrationProfile(f"auto-pack-{width}x{height}", size, bounds, {**fields, **additions},
                              existing.created_at if existing else now, now, page_type="pack", language="auto",
                              game_aspect=None, official_fingerprint=fingerprint, source="auto", verified=True,
                              metadata=metadata)
