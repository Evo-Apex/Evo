"""共用页面候选比例、黑边换算和校准结果构造。"""

from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction

import layout

from .anchors import detect_content_rect
from .auto_calibrate import AutoCalibrationResult
from .geometry import bars_to_content_rect, image_to_normalized
from .models import CalibrationProfile, FieldCalibration
from .resolver import PAGE_FINGERPRINTS, _official_box, is_official_aspect


def candidate_aspects(resolution, aspect):
    width, height = resolution
    candidates = []
    for ratio in (aspect, width / height, 16 / 9, 16 / 10, 16 / 11, 4 / 3, 5 / 4, 21 / 9):
        if ratio is not None and all(abs(ratio - other) >= layout.SAME_ASPECT for other in candidates):
            candidates.append(ratio)
    return candidates


def tag_auto_profile(profile, target_aspect=None):
    """为非官方比例生成可复用的独立文件名，并保留实际比例。"""
    fitted = profile.metadata.get("fitted_aspect", profile.game_aspect)
    ratio = fitted if is_official_aspect(target_aspect) else target_aspect
    if is_official_aspect(ratio):
        return replace(profile, game_aspect=None)
    fraction = Fraction(ratio).limit_denominator(20)
    tag = (f"{fraction.numerator}x{fraction.denominator}" if abs(fraction - ratio) < 0.0000005
           else f"{ratio:.6f}")
    width, height = profile.resolution
    return replace(profile, game_aspect=round(ratio, 6),
                   profile_id=f"auto-{profile.page_type}-{width}x{height}-{tag}-{profile.language}")


def frame_geometry(frame, aspect, bars):
    size = frame.shape[1], frame.shape[0]
    if bars is None:
        bounds, bars = detect_content_rect(frame, aspect)
    else:
        bounds = bars_to_content_rect(size, bars)
    return size, bounds, bars


def template_screen_candidates(frame, detector, geometry, aspect, names, *, require_template=False):
    """按外观相似度排序各画幅的候选区域。"""
    size, _, bars = geometry
    seen = set()
    candidates = []
    for ratio in candidate_aspects(size, aspect):
        for name in names:
            spec = detector.cfg["screens"][name]
            roi = _official_box(size, detector.cfg, spec, ratio, bars or (0, 0, 0, 0), name)["pixel_roi"]
            if (name, roi) in seen:
                continue
            seen.add((name, roi))
            detector.set_roi_overrides({f"screen_{name}": roi})
            score = detector.similarity(frame, name)
            if ((score is None and not require_template)
                    or (score is not None and score >= spec.get("min_similarity", detector.cfg["min_similarity"]))):
                candidates.append((score or 0, ratio, name, roi))
    return sorted(candidates, key=lambda candidate: candidate[0], reverse=True)


def screen_candidates(frame, detector, geometry, aspect, names, boxes_for, *, require_template=False):
    """只对通过外观检查的候选区域核对文字。"""
    for _, ratio, name, roi in template_screen_candidates(
            frame, detector, geometry, aspect, names, require_template=require_template):
        detector.set_roi_overrides({f"screen_{name}": roi})
        if detector.has_keywords(frame, name):
            yield ratio, name, boxes_for(ratio, geometry[2] or (0, 0, 0, 0), name)


def page_result(page, language, geometry, ratio, boxes, verified, *, ok=False, derived=(), warnings=()):
    size, bounds, bars = geometry
    now = datetime.now(timezone.utc).isoformat()
    derived = set(derived) - verified
    usable = verified | derived
    fields = {name: FieldCalibration(name, image_to_normalized(entry["pixel_roi"], size), entry["base_roi"],
                                     source="auto" if ok else "assisted", verified=name in usable)
              for name, entry in boxes.items()}
    # 配置不记录 OCR 原文，尤其是玩家名。
    profile = CalibrationProfile(f"auto-{page}-{size[0]}x{size[1]}-{language}", size, bounds, fields, now, now,
                                 page_type=page, language=language, game_aspect=None,
                                 official_fingerprint=PAGE_FINGERPRINTS[page](language),
                                 source="auto" if ok else "assisted", verified=ok,
                                 metadata={"fitted_aspect": ratio, "derived_fields": sorted(derived)})
    validation = {name: {"label": entry["label"], "verified": name in verified, "derived": name in derived}
                  for name, entry in boxes.items()}
    return AutoCalibrationResult("auto" if ok else "assisted", profile, bounds, bars,
                                 validation={"ok": ok, "fields": validation}, warnings=list(warnings),
                                 uncertain_fields=[name for name in boxes if name not in usable],
                                 diagnostics={"拟合宽高比": ratio, "已推导字段": sorted(derived)})


def no_frame():
    return AutoCalibrationResult("assisted", None, (0, 0, 0, 0), warnings=["没有可校准的截图"])
