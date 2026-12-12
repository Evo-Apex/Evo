"""迁移总结页校准区域，并在目标截图上重新验证后另存。"""

from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import uuid4

from .geometry import (bars_to_content_rect, clamp_pixel_roi, content_rect_to_bars, image_to_normalized,
                       normalized_to_image, roi_edge_error)
from .models import SUMMARY_FIELDS, CalibrationProfile, CalibrationValidationError, validate_profile_id
from .profile_store import ProfileStore
from .resolver import (FAILURE_THRESHOLD, layout, official_summary_boxes, official_summary_fingerprint,
                       with_derived_teammates)

_NO_BARS = (0, 0, 0, 0)
_BAR_TOLERANCE = 0.005


@dataclass
class MigrationCheck:
    """配置对目标环境的检查结果及可重新校准的状态。"""

    valid: bool
    reasons: list[str]
    messages: list[str]
    can_migrate: bool


@dataclass
class MigrationOutcome:
    """候选配置的重验证、落盘和待复查信息。"""

    ok: bool
    saved: bool
    profile: CalibrationProfile | None
    candidate: CalibrationProfile
    validation: dict
    reasons: list[str]
    warnings: list[str]
    preserved_profile_id: str


def check_profile_validity(profile: CalibrationProfile, resolution: tuple[int, int], language: str,
                           game_aspect: float | None = None, bars: tuple[float, float, float, float] | None = None,
                           official_fingerprint: str | None = None, consecutive_failures: int = 0,
                           failure_threshold: int = FAILURE_THRESHOLD) -> MigrationCheck:
    """检查分辨率、比例、黑边、语言、官方规则和连续失败次数。"""
    old_width, old_height = profile.resolution
    width, height = resolution
    old_aspect = profile.game_aspect if profile.game_aspect is not None else old_width / old_height
    new_aspect = game_aspect if game_aspect is not None else width / height
    old_bars = content_rect_to_bars(profile.resolution, profile.content_rect) or _NO_BARS
    checks = (
        (profile.resolution != tuple(resolution), "resolution_changed", "截图分辨率已变化"),
        (abs(old_aspect - new_aspect) >= layout.SAME_ASPECT, "aspect_changed", "游戏宽高比已变化"),
        (any(abs(a - b) > _BAR_TOLERANCE for a, b in zip(old_bars, bars or _NO_BARS)),
         "bars_changed", "截图黑边已变化"),
        (profile.language != language, "language_changed", "游戏语言已变化"),
        (official_fingerprint and profile.official_fingerprint.lower() != official_fingerprint.lower(),
         "official_config_updated", "官方总结页识别规则已更新"),
        (consecutive_failures >= failure_threshold, "consecutive_failures", "总结页关键字段连续识别失败"),
    )
    reasons, messages = [], []
    for changed, reason, message in checks:
        if changed:
            reasons.append(reason)
            messages.append(message)
    return MigrationCheck(not reasons, reasons, messages, bool(
        reasons and profile.page_type == "summary" and profile.fields.keys() & set(SUMMARY_FIELDS)))


def _project_field(field, old_entry, new_entry, resolution, bounds):
    # 把旧框按旧官方框归一化，再换算成新语言官方框内的相对位置和尺寸。
    x, y, w, h = field.base_roi
    bx, by, bw, bh = old_entry["base_roi"]
    nx, ny, nw, nh = new_entry["base_roi"]
    x0, y0, sx, sy = new_entry["base_transform"]
    ax, ay = nw / bw, nh / bh
    px, py = x0 + (nx + (x - bx) * ax) * sx, y0 + (ny + (y - by) * ay) * sy
    left, top, cw, ch = bounds
    x, y, w, h = clamp_pixel_roi((px - left, py - top, w * ax * sx, h * ay * sy), (cw, ch))
    roi = x + left, y + top, w, h
    base = (roi[0] - x0) / sx, (roi[1] - y0) / sy, w / sx, h / sy
    offset = field.anchor_offset
    if offset is not None:
        _, _, old_sx, old_sy = old_entry["base_transform"]
        scales = (ax * sx / old_sx, ay * sy / old_sy)
        # 像素偏移跟随轴向缩放，裁剪后仍相对于投影前推算的锚点。
        offset = tuple(value * scales[i % 2] for i, value in enumerate(offset))
        offset = (offset[0] + roi[0] - px, offset[1] + roi[1] - py, *offset[2:])
    return replace(field, normalized_roi=image_to_normalized(roi, resolution), base_roi=base,
                   anchor_offset=offset, source="assisted", verified=False, user_confirmed=False, confidence=None)


def migrate_profile(old_profile: CalibrationProfile, new_resolution: tuple[int, int], new_language: str,
                    new_aspect: float | None = None, new_bars: tuple[float, float, float, float] | None = None,
                    new_fingerprint: str | None = None, new_profile_id: str | None = None) -> CalibrationProfile:
    """将基准框和锚点偏移映射到目标画面，生成独立的待验证配置。"""
    if old_profile.page_type != "summary":
        raise CalibrationValidationError("当前只支持迁移总结页的校准配置")
    profile_id = validate_profile_id(new_profile_id if new_profile_id is not None else f"summary-{uuid4().hex}")
    if profile_id.casefold() == old_profile.profile_id.casefold():
        raise CalibrationValidationError("迁移必须使用新的配置 ID")
    bounds = bars_to_content_rect(new_resolution, new_bars)
    old_width, old_height = old_profile.resolution
    old_bars = content_rect_to_bars(old_profile.resolution, old_profile.content_rect)
    old_aspect = old_profile.game_aspect if old_profile.game_aspect is not None else old_width / old_height
    old_entries = official_summary_boxes(old_profile.resolution, old_profile.language, old_aspect, old_bars or _NO_BARS)
    width, height = new_resolution
    aspect = new_aspect if new_aspect is not None else width / height
    new_entries = official_summary_boxes(new_resolution, new_language, aspect, new_bars or _NO_BARS)
    fields = {name: _project_field(item, old_entries[name], new_entries[name], new_resolution, bounds)
              for name, item in old_profile.fields.items() if name in new_entries}
    if not fields:
        raise CalibrationValidationError("配置没有可迁移的总结页字段")
    now = datetime.now(timezone.utc).isoformat()
    return replace(old_profile, profile_id=profile_id, resolution=tuple(new_resolution), content_rect=bounds,
                   fields=fields, created_at=now, updated_at=now, language=new_language, game_aspect=aspect,
                   official_fingerprint=new_fingerprint or official_summary_fingerprint(new_language),
                   source="assisted", verified=False, metadata={**deepcopy(old_profile.metadata),
                                                              "migrated_from": old_profile.profile_id})


def revalidate_migrated_profile(candidate: CalibrationProfile, img, engine=None, *,
                                store: ProfileStore | None = None, save_if_valid: bool = True,
                                refine: bool = True, official_cfg: dict | None = None) -> MigrationOutcome:
    """在目标截图试读投影框，必要时按迁移位置找锚点精修，通过后可另存。"""
    import game_lang

    from . import auto_calibrate, validator
    from .anchors import detect_content_rect

    preserved = candidate.metadata.get("migrated_from", "")
    outcome = MigrationOutcome(False, False, None, candidate,
                               {"ok": False, "uncertain_fields": sorted(candidate.fields)}, [], [], preserved)
    if (candidate.page_type != "summary" or not candidate.fields or set(candidate.fields) - set(SUMMARY_FIELDS)
            or candidate.verified or
            candidate.source != "assisted" or not isinstance(preserved, str) or not preserved or
            preserved.casefold() == candidate.profile_id.casefold()):
        outcome.reasons.append("invalid_candidate")
        outcome.warnings.append("请选择使用新 ID 生成的待验证总结页迁移配置")
        return outcome
    img = auto_calibrate._image(img)
    if img is None or img.max() <= 16:
        outcome.reasons.append("invalid_image")
        outcome.warnings.append("截图为空、格式无效或全黑")
        return outcome
    size = candidate.resolution
    if img.shape[1::-1] != size:
        outcome.reasons.append("resolution_changed")
        outcome.warnings.append("截图尺寸与候选配置不一致")
        return outcome
    language = candidate.language
    cfg = official_cfg if official_cfg is not None else game_lang.load("summary.json", language)
    if candidate.official_fingerprint.lower() != official_summary_fingerprint(language, cfg):
        outcome.reasons.append("official_config_updated")
        outcome.warnings.append("候选配置的官方规则指纹已过期，请按当前规则重新迁移")
        return outcome
    aspect = candidate.game_aspect or size[0] / size[1]
    detected_bounds, _ = detect_content_rect(img, aspect)
    if roi_edge_error(detected_bounds, candidate.content_rect) > 2:
        outcome.reasons.append("bars_changed")
        outcome.warnings.append("截图黑边与候选配置不一致")
        return outcome

    bars = content_rect_to_bars(size, candidate.content_rect)
    entries = official_summary_boxes(size, language, aspect, bars or _NO_BARS, cfg)
    reference = {name: auto_calibrate._pixel_box(normalized_to_image(item.normalized_roi, size), candidate.content_rect)
                 for name, item in candidate.fields.items() if name in entries}
    rois = {**{name: entry["pixel_roi"] for name, entry in entries.items()}, **reference}
    engine = auto_calibrate._engine(engine)
    validation = validator.test_summary_fields(engine, img, rois, cfg, lang=language)
    readings = validation["fields"]
    strong_score = auto_calibrate._AUTO_TEXT_SCORE
    allowed_missing, conflicts = validation["allowed_missing"], validation["conflicting_fields"]
    uncertain = {name for name, read in readings.items() if read["status"] != "ok" and name not in allowed_missing}
    uncertain.update(conflicts)
    if (readings["screen_summary"]["score"] or 0) < strong_score:
        uncertain.add("screen_summary")
    if readings["banner"]["value"] is True and (readings["banner"]["score"] or 0) < validator.CHAMPION_SCORE:
        uncertain.add("banner")
    for name in ("placement", "squad_kills"):
        read = readings[name]
        if read["status"] == "ok" and not any(
                score >= auto_calibrate._ANCHOR_OCR_SCORE and
                auto_calibrate._right_value(name, text, cfg)[0] == read["value"] for text, score in read["lines"]):
            uncertain.add(name)
    projected = candidate.fields
    if (uncertain or validation["problems"]) and refine:
        refined = auto_calibrate.auto_calibrate_summary(
            img, engine, language, aspect, official_cfg=cfg, reference_rois=reference)
        if refined.profile is not None:
            validation = refined.validation
            uncertain = set(refined.uncertain_fields)
        outcome.warnings.extend(refined.warnings)
        if refined.mode == "auto" and roi_edge_error(refined.content_rect, candidate.content_rect) <= 2:
            projected = refined.profile.fields
            allowed_missing = {name for name, item in projected.items() if not item.verified}
        elif not uncertain:
            uncertain = set(reference)
            outcome.warnings.append("精修后的截图范围或识别结果无法确认")

    outcome.validation = {**validation, "ok": not uncertain and not validation["problems"],
                          "uncertain_fields": sorted(uncertain)}
    if not outcome.validation["ok"]:
        outcome.reasons.append("validation_failed")
        outcome.warnings.extend(validation["problems"])
        outcome.warnings.extend(f"{entries[name]['label']}需复查" for name in sorted(uncertain))
        outcome.warnings = list(dict.fromkeys(outcome.warnings))
        return outcome

    fields = {name: replace(item, source="assisted", verified=name not in allowed_missing,
                            confidence=validation["fields"][name]["score"])
              for name, item in projected.items() if name in SUMMARY_FIELDS}
    profile = replace(candidate, fields=fields, verified=True, metadata=deepcopy(candidate.metadata))
    profile = with_derived_teammates(profile, cfg, entries["kda"]["base_transform"])
    if store is not None and save_if_valid:
        try:
            store.save(profile, overwrite=False)
        except FileExistsError:
            outcome.reasons.append("profile_id_conflict")
            outcome.warnings.append("新配置 ID 已存在，请重新生成候选配置")
            return outcome
        except (OSError, CalibrationValidationError):
            outcome.reasons.append("save_failed")
            outcome.warnings.append("无法保存迁移配置，请检查校准目录")
            return outcome
        outcome.saved = True
    outcome.ok, outcome.profile = True, profile
    return outcome
