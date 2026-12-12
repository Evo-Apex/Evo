"""从一张总结页截图拟合并校验可供玩家采用的识别区域。"""

import re
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from uuid import uuid4

import game_lang

from . import validator
from .anchors import (SUMMARY_ANCHOR_GROUPS, AnchorMatch, detect_content_rect, enclosing_box, fitted_anchor,
                      keyword_targets, locate_text_anchor, read_text_lines, search_template_anchor,
                      verify_anchor_with_ocr, window)
from .geometry import bars_to_content_rect, clamp_pixel_roi, image_to_normalized, normalized_to_image
from .models import CalibrationProfile, FieldCalibration, validate_profile_id
from .resolver import (matches_environment, official_summary_boxes, official_summary_fingerprint, unmap_box,
                       with_derived_teammates)
from .teammates_roi import TEAMMATE_FIELD_NAMES, align_teammate_id_boxes

_FIELD_GROUP = {name: group for group, fields in SUMMARY_ANCHOR_GROUPS.items() for name in fields}
_PLACEMENT_LABEL = "小队排名|小隊排名|排名|排位|名次|SQUAD PLACED|SQUAD PLACEMENT|PLACEMENT|PLACED|RANK"
_SQUAD_LABEL = "小队总击杀|小隊總擊殺|小队击杀|小隊擊殺|TOTAL SQUAD KILLS|SQUAD KILLS"
_ANCHOR_OCR_SCORE = 0.80
_AUTO_TEMPLATE_SCORE = 0.62
_AUTO_TEXT_SCORE = 0.88
_SQUAD_RECHECK_SCORE = 0.90


@dataclass
class AutoCalibrationResult:
    """一次校准的候选配置、逐项验证和定位诊断。"""

    mode: str
    profile: CalibrationProfile | None
    content_rect: tuple[int, int, int, int]
    bars: tuple[float, float, float, float] | None = None
    anchors: dict[str, dict] = field(default_factory=dict)
    validation: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    uncertain_fields: list[str] = field(default_factory=list)
    preserved_fields: list[str] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """导出可写入 JSON 的诊断和配置。"""
        return {**deepcopy(vars(self)), "profile": self.profile.to_dict() if self.profile else None}


def _image(img):
    if img is None or not getattr(img, "size", 0) or img.ndim not in (2, 3):
        return None
    if img.ndim == 2:
        import cv2

        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img[..., :3] if img.shape[2] in (3, 4) else None


def _engine(engine):
    if engine is not None:
        return engine
    from ocr import SMALL_CROP_PARAMS, LazyEngine

    return LazyEngine(SMALL_CROP_PARAMS)


def _pixel_box(box, bounds):
    left, top, w, h = bounds
    x, y, width, height = box
    x0, y0, x1, y1 = map(round, (x, y, x + width, y + height))
    x, y, width, height = clamp_pixel_roi((x0 - left, y0 - top, x1 - x0, y1 - y0), (w, h))
    return int(x + left), int(y + top), int(width), int(height)


def _mapped_roi(roi, match, bounds):
    if not match.ocr_verified:
        return _pixel_box(roi, bounds)
    px, py, _, _ = match.predicted_box
    sx, sy = match.scale_x, match.scale_y
    x, y, w, h = roi
    return _pixel_box((px + match.dx + (x - px) * sx, py + match.dy + (y - py) * sy, w * sx, h * sy), bounds)


def _summary_template_box(spec, entry):
    x, y, w, h = spec["template_box"]
    x0, y0, sx, sy = entry["base_transform"]
    left, top, right, bottom = map(round, (x0 + x * sx, y0 + y * sy, x0 + (x + w) * sx, y0 + (y + h) * sy))
    return left, top, max(1, right - left), max(1, bottom - top)


def _center_anchor(img, engine, entry, language, reference_roi=None):
    from screens import load_template

    spec = game_lang.load("screens.json", language)["screens"]["summary"]
    predicted = _summary_template_box(spec, entry)
    if reference_roi is not None:
        x, y, w, h = entry["pixel_roi"]
        rx, ry, rw, rh = reference_roi
        tx, ty, tw, th = predicted
        sx, sy = rw / w, rh / h
        predicted = (round(rx + (tx - x) * sx), round(ry + (ty - y) * sy),
                     max(1, round(tw * sx)), max(1, round(th * sy)))
    w, h = img.shape[1::-1]
    # 队友卡片也写着同一行字，窗口只覆盖中间卡片周围。
    padx, pady = min(0.16 * w, predicted[2] * 1.6), min(0.13 * h, predicted[3] * 5)
    template = load_template("summary", language)
    matched = search_template_anchor(img, template, predicted, (padx / w, pady / h))
    matched = verify_anchor_with_ocr(img, engine, matched, spec["keywords"], padding=0.20)
    if matched.ocr_verified and matched.score >= _AUTO_TEMPLATE_SCORE:
        return matched

    # 官方参照图从文字行截取。用它的 OCR 框校准字框与模板边界之间的留白。
    reference = None
    if template is not None and template.size:
        tw, th = template.shape[1::-1]
        targets = keyword_targets(read_text_lines(engine, template, (0, 0, tw, th)), spec["keywords"])
        if targets:
            rx, ry, rw, rh = max(targets, key=lambda line: line.score).box
            x, y, pw, ph = predicted
            reference = x + rx * pw / tw, y + ry * ph / th, rw * pw / tw, rh * ph / th
    region = window(predicted, (w, h), padx, pady)
    fallback = locate_text_anchor(img, engine, predicted, spec["keywords"], search_region=region,
                                  reference_box=reference or predicted)
    if not fallback.found or (matched.ocr_verified and not fallback.ocr_verified):
        return matched
    # 缺少可用的字框基线时，只把粗略位置交给辅助校准。
    return replace(fallback, score=fallback.score if reference else min(fallback.score, _ANCHOR_OCR_SCORE),
                   ambiguous=fallback.ambiguous or matched.ambiguous, second_score=matched.second_score)


def _center(box):
    x, y, w, h = box
    return x + w / 2, y + h / 2


def _label_pattern(labels):
    from screens import compact

    return "(?:" + "|".join(re.escape(compact(label)) for label in labels.split("|")) + ")"


def _right_value(name, text, cfg):
    from screens import compact
    from summary_page import in_range

    labels = _PLACEMENT_LABEL if name == "placement" else _SQUAD_LABEL
    label = _label_pattern(labels)
    prefix = r"[#＃第]?" if name == "placement" else ""
    parsed = re.fullmatch(rf"({label})?[:：]?{prefix}(\d{{1,2}})(?:名|位)?", compact(text))
    if parsed and in_range(int(parsed[2]), cfg["fields"][name].get("range")):
        return int(parsed[2]), bool(parsed[1] or (name == "placement" and re.search(r"[#＃第]", text)))
    return None, False


def _right_anchor(img, engine, boxes, cfg):
    from screens import compact

    fields = SUMMARY_ANCHOR_GROUPS["top_right"]
    predicted = enclosing_box([boxes[name] for name in fields])
    _, _, width, height = predicted
    region = window(predicted, img.shape[1::-1], width * 0.32, height * 0.8)
    lines = [line for line in read_text_lines(engine, img, region) if line.score >= _ANCHOR_OCR_SCORE]
    left, right = (_center(boxes[name])[0] for name in fields)
    gap = right - left
    pairs, ambiguous = [], False
    for name, midpoint in zip(fields, (left, right)):
        roi = boxes[name]
        _, cy = _center(roi)
        label_pattern = _label_pattern(_PLACEMENT_LABEL if name == "placement" else _SQUAD_LABEL)
        labels = [line for line in lines if re.fullmatch(label_pattern + r"[:：]?", compact(line.text))]
        candidates = []
        for line in lines:
            value, labeled = _right_value(name, line.text, cfg)
            if value is None:
                continue
            x, y = _center(line.box)
            line_top, line_h = line.box[1], line.box[3]
            above, beside = [], False
            for label in labels:
                lx, ly = _center(label.box)
                label_h = label.box[3]
                if (abs(x - lx) < roi[2] * 0.5 and label.box[1] + label_h <= line_top + max(4, line_h * 0.15)
                        and max(label_h, line_h) * 0.45 <= y - ly < roi[3] * 0.8):
                    above.append(label)
                elif abs(y - ly) < min(label_h, line_h) * 0.5 and 0 < x - lx < roi[2] * 0.75:
                    beside = True
            labeled_nearby = labeled or bool(above) or beside
            if abs(y - cy) < height and abs(x - midpoint) < gap * (0.8 if labeled_nearby else 0.52):
                candidates.append((labeled_nearby, line.score, line, above, value))
        if not candidates:
            continue
        semantic, _, chosen, above, value = max(candidates, key=lambda item: item[:2])
        ambiguous |= sum(item[0] == semantic for item in candidates) > 1 or len(above) > 1
        pairs.append((roi, chosen, above[0] if above else None, name, value))

    if not pairs:
        return AnchorMatch("top_right", False, predicted, predicted), {}
    if len(pairs) == 2 and pairs[0][1] == pairs[1][1]:
        # 两个预测区交界处的同一个数字只能归给一项。
        pairs = [min(pairs, key=lambda pair: abs(_center(pair[0])[0] - _center(pair[1].box)[0]))]
        ambiguous = True
    sx = (_center(pairs[1][1].box)[0] - _center(pairs[0][1].box)[0]) / gap if len(pairs) == 2 else 1.0
    scales_y = [(_center(line.box)[1] - _center(label.box)[1]) / (roi[3] * 0.5)
                for roi, line, label, _, _ in pairs if label is not None]
    sy = sum(scales_y) / len(scales_y) if scales_y else 1.0
    fit_issue = None
    if (not (0.72 <= sx <= 1.35 and 0.72 <= sy <= 1.35)
            or (len(scales_y) == 2 and abs(scales_y[0] - scales_y[1]) > 0.16)):
        fit_issue = "缩放比例异常，请复核"
    sx, sy = (min(1.35, max(0.72, scale)) for scale in (sx, sy))
    px, py, _, _ = predicted
    x_starts, y_starts = [], []
    for roi, line, label, _, _ in pairs:
        cx, cy = _center(roi)
        x, y = _center(line.box)
        if label is not None:
            y = (y + _center(label.box)[1]) / 2
        x_starts.append(x - (cx - px) * sx)
        y_starts.append(y - (cy - py) * sy)
    if fit_issue is None and max(y_starts) - min(y_starts) > height * 0.22:
        fit_issue = "右上角文字对齐异常，请复核"
    score = min(line.score for _, line, _, _, _ in pairs)
    anchor = fitted_anchor("top_right", predicted, sum(x_starts) / len(pairs), sum(y_starts) / len(pairs), sx, sy,
                           score=score, ambiguous=ambiguous, ocr_verified=True, ocr_score=score,
                           ocr_text=" / ".join(line.text for _, line, _, _, _ in pairs), method="ocr_fallback",
                           fit_issue=fit_issue)
    return anchor, {name: value for _, _, _, name, value in pairs}


def merge_auto_with_confirmed(existing_profile, auto_result, *,
                              force_overwrite=False) -> tuple[CalibrationProfile | None, list[str]]:
    """复制候选配置，并保留玩家确认的坐标、来源和确认状态。"""
    profile = deepcopy(auto_result.profile)
    if profile is None or existing_profile is None or force_overwrite:
        return profile, []
    protected = {name: deepcopy(item) for name, item in existing_profile.fields.items() if item.user_confirmed}
    if protected:
        profile.fields.update(protected)
        profile.source = "manual" if all(item.user_confirmed or item.source == "manual"
                                         for item in profile.fields.values()) else "assisted"
    return profile, sorted(protected)


def _base_roi(roi, entry):
    return unmap_box(roi, entry["base_transform"])


def _anchor_offset(roi, match):
    return roi[0] - match.box[0], roi[1] - match.box[1]


def _strong(match):
    minimum = _AUTO_TEMPLATE_SCORE if match.method == "template+ocr" else _AUTO_TEXT_SCORE
    return (match.found and match.ocr_verified and not match.ambiguous and not match.fit_issue
            and match.ocr_score >= _AUTO_TEXT_SCORE and match.score >= minimum)


def _confirm_squad_kills(img, engine, readings, match, values, bounds, cfg):
    squad, placement, kda = (readings[name] for name in ("squad_kills", "placement", "kda"))
    if (values.get("squad_kills") is not None or not _strong(match)
            or placement["status"] != "ok" or values.get("placement") != placement["value"]
            or squad["status"] != "ok" or squad["score"] < _SQUAD_RECHECK_SCORE or squad["value"] > 9
            or kda["status"] != "ok" or kda["value"][0] > squad["value"]):
        return

    x, y, w, h = squad["pixel_roi"]
    region = _pixel_box((x - w * 0.15, y - h * 0.20, w * 1.30, h * 1.40), bounds)
    numbers = [line for line in read_text_lines(engine, img, region) if re.search(r"\d", line.text)]
    if len(numbers) != 1:
        return
    line = numbers[0]
    cx, cy = _center(line.box)
    if (line.score >= _SQUAD_RECHECK_SCORE and x <= cx < x + w and y <= cy < y + h
            and _right_value("squad_kills", line.text, cfg)[0] == squad["value"]):
        values["squad_kills"] = squad["value"]


def _strict_summary_value(name, text, cfg):
    from summary_page import field_value, in_range

    spec = cfg["fields"][name]
    value = field_value(name, text, spec, cfg, strict=True)
    return value if value is not None and in_range(value, spec.get("range")) else None


def _refine_card_readings(img, engine, profile, readings, rois, entries, match, cfg):
    if match.method != "template+ocr" or not _strong(match):
        return False

    numeric = [name for name in SUMMARY_ANCHOR_GROUPS["center_card"] if name in cfg["fields"]]
    numeric.sort(key=lambda name: rois[name][1])
    bounds, size = profile.content_rect, profile.resolution
    _, card_top, _, card_height = match.box
    changed = False
    for index, name in enumerate(numeric):
        item = profile.fields[name]
        if item.user_confirmed or readings[name]["status"] not in ("parse_fail", "low_score", "not_found"):
            continue

        x, y, w, h = rois[name]
        # 模板高度差一像素的影响随投影距离放大，只在这一行附近找完整数字。
        shift = min(round(h * 0.55), round(abs(y + h / 2 - card_top) / card_height))
        row_top, row_bottom = bounds[1], bounds[1] + bounds[3]
        if index:
            _, prev_y, _, prev_h = rois[numeric[index - 1]]
            row_top = max(row_top, prev_y + prev_h)
        if index + 1 < len(numeric):
            row_bottom = min(row_bottom, rois[numeric[index + 1]][1])

        for margin in dict.fromkeys((shift, round(h * 0.55))):
            if margin < 2:
                continue
            top, bottom = max(row_top, y - margin), min(row_bottom, y + h + margin)
            if bottom - top < h:
                continue
            candidates = []
            for line in read_text_lines(engine, img, (x, top, w, bottom - top)):
                _, ly, _, lh = line.box
                if line.score < _ANCHOR_OCR_SCORE or ly <= top or ly + lh >= bottom or lh > h:
                    continue
                value = _strict_summary_value(name, line.text, cfg)
                if value is not None:
                    candidates.append((line, value))
            if len(candidates) > 1:
                break
            if not candidates:
                continue
            line, value = candidates[0]
            moved_y = min(bottom - h, max(top, round(_center(line.box)[1] - h / 2)))
            if moved_y == y:
                continue
            roi = x, moved_y, w, h
            reading = validator.test_summary_field(engine, img, name, roi, cfg, lang=profile.language)
            if reading["status"] == "ok" and reading["value"] == value:
                rois[name], readings[name] = roi, reading
                item.normalized_roi = image_to_normalized(roi, size)
                item.base_roi = _base_roi(roi, entries[name])
                item.anchor_offset = _anchor_offset(roi, match)
                changed = True
                break
    return changed


def auto_calibrate_summary(img, engine=None, language="zh-CN", aspect=None, layout_type=None, profile_id=None,
                           official_cfg=None, existing_profile=None, *,
                           confirmed_fields: dict[str, tuple[int, int, int, int]] | None = None,
                           force_overwrite: bool = False, alternate_profiles=(),
                           unconfirmed_fields=(),
                           reference_rois: dict[str, tuple[int, int, int, int]] | None = None,
                           migration_profile: CalibrationProfile | None = None) -> AutoCalibrationResult:
    """分别校准中间卡片、顶部横幅和右上角，验证后生成候选配置。"""
    img = _image(img)
    if img is None:
        return AutoCalibrationResult("failed", None, (0, 0, 0, 0), warnings=["截图为空或格式无效"])
    size = img.shape[1::-1]
    if img.max() <= 16:
        return AutoCalibrationResult("failed", None, (0, 0, *size), warnings=["截图全黑"])
    from summary_page import KEY_FIELDS

    if profile_id is not None:
        validate_profile_id(profile_id)
    aspect = aspect or size[0] / size[1]
    bounds, bars = detect_content_rect(img, aspect)
    candidates = [profile for profile in (existing_profile, *alternate_profiles) if profile is not None]
    existing_profile = next((profile for profile in candidates
                             if matches_environment(profile, "summary", size, language, aspect, bars)), None)
    cfg = game_lang.load("summary.json", language) if official_cfg is None else official_cfg
    fingerprint = official_summary_fingerprint(language, cfg)
    engine = _engine(engine)
    if migration_profile is not None and not force_overwrite:
        from .migration import check_profile_validity, migrate_profile, revalidate_migrated_profile

        seed = existing_profile or migration_profile
        check = check_profile_validity(seed, size, language, aspect, bars, fingerprint)
        if check.can_migrate and seed.verified:
            if existing_profile is not None:
                profile_id = f"summary-{uuid4().hex}"
            if not confirmed_fields:
                candidate = migrate_profile(seed, size, language, aspect, bars, fingerprint)
                outcome = revalidate_migrated_profile(candidate, img, engine, official_cfg=cfg)
                if outcome.ok:
                    return AutoCalibrationResult("auto", outcome.profile, bounds, bars,
                                                 validation=outcome.validation,
                                                 warnings=["历史校准已迁移并通过重验证，可保存为新配置"])
    entries = official_summary_boxes(size, language, aspect, bars or (0, 0, 0, 0), cfg)
    predicted = {name: entry["pixel_roi"] for name, entry in entries.items()}
    predicted.update(reference_rois or {})
    banner_box = predicted["banner"]
    _, _, bw, bh = banner_box
    right_match, right_values = _right_anchor(img, engine, predicted, cfg)
    matches = {
        "center_card": _center_anchor(img, engine, entries["screen_summary"], language,
                                      (reference_rois or {}).get("screen_summary")),
        "top_banner": locate_text_anchor(img, engine, banner_box, (validator.banner_keywords(cfg, language),),
                                         search_region=window(banner_box, size, bw * 0.48, bh * 0.8),
                                         anchor_id="top_banner"),
        "top_right": right_match,
    }
    result = AutoCalibrationResult("failed", None, bounds, bars, {name: asdict(item) for name, item in matches.items()})
    if candidates and existing_profile is None and not force_overwrite:
        result.warnings.append("已有配置与这张截图的环境不一致，未合并确认字段")
    fields = {}
    for name, box in predicted.items():
        group = _FIELD_GROUP[name]
        match = matches[group]
        roi = _mapped_roi(box, match, bounds)
        fields[name] = FieldCalibration(name, image_to_normalized(roi, size), _base_roi(roi, entries[name]), group,
                                        _anchor_offset(roi, match), "auto", confidence=match.ocr_score)
    now = datetime.now(timezone.utc).isoformat()
    result.profile = CalibrationProfile(
        profile_id or (existing_profile.profile_id if existing_profile else f"summary-{uuid4().hex}"),
        size, bounds, fields, existing_profile.created_at if existing_profile else now, now,
        layout_type=layout_type or (existing_profile.layout_type if existing_profile else "custom"), language=language,
        game_aspect=aspect, official_fingerprint=fingerprint, source="auto",
        metadata=deepcopy(existing_profile.metadata) if existing_profile else {},
    )
    if not force_overwrite:
        protected = {name: item for name, item in existing_profile.fields.items()
                     if item.user_confirmed and name not in unconfirmed_fields} if existing_profile else {}
        for name, roi in (confirmed_fields or {}).items():
            if name not in predicted and name not in TEAMMATE_FIELD_NAMES:
                continue
            normalized = image_to_normalized(roi, size)
            if name in protected and _pixel_box(normalized_to_image(protected[name].normalized_roi, size),
                                                (0, 0, *size)) == tuple(roi):
                continue
            group = _FIELD_GROUP.get(name, "center_card")
            protected[name] = FieldCalibration(name, normalized, _base_roi(roi, entries.get(name, entries["kda"])), group,
                                               _anchor_offset(roi, matches[group]), "manual", user_confirmed=True)
        if protected:
            result.profile, result.preserved_fields = merge_auto_with_confirmed(
                replace(result.profile, fields=protected), result)
    rois = {name: _pixel_box(normalized_to_image(result.profile.fields[name].normalized_roi, size), (0, 0, *size))
            for name in predicted}
    validation = validator.test_summary_fields(engine, img, rois, cfg, lang=language)
    if _refine_card_readings(img, engine, result.profile, validation["fields"], rois, entries,
                             matches["center_card"], cfg):
        validation = validator.validate_summary_readings(validation["fields"])
    readings = validation["fields"]
    result.validation = validation
    allowed_missing, conflicts = validation["allowed_missing"], validation["conflicting_fields"]
    if not ((matches["center_card"].ocr_verified or matches["top_banner"].ocr_verified)
            and (result.validation["key_ok_count"] or (matches["center_card"].ocr_verified
                                                       and matches["top_banner"].ocr_verified))):
        result.warnings.append("未找到足够的总结页锚点和战绩读数")
        result.uncertain_fields = list(KEY_FIELDS)
        result.profile = None
        return result

    _confirm_squad_kills(img, engine, readings, right_match, right_values, bounds, cfg)
    for group, match in matches.items():
        if not _strong(match) and not (not match.found and set(SUMMARY_ANCHOR_GROUPS[group]).issubset(allowed_missing)):
            reason = "存在多个候选" if match.ambiguous else (match.fit_issue or "定位或文字置信度不足")
            labels = "、".join(entries[n]["label"] for n in SUMMARY_ANCHOR_GROUPS[group])
            result.warnings.append(f"{labels}：{reason}")
    result.warnings.extend(result.validation["problems"])
    for name, reading in readings.items():
        item = result.profile.fields[name]
        if item.user_confirmed:
            item.verified = reading["status"] == "ok" and name not in conflicts
            if not item.verified:
                result.uncertain_fields.append(name)
                reason = reading["status_text"] if reading["status"] != "ok" else "交叉校验未通过"
                result.warnings.append(f"{reading['label']}：已保留人工确认框，{reason}")
            continue
        match = matches[_FIELD_GROUP[name]]
        if name in allowed_missing and not (match.ambiguous or match.fit_issue):
            continue
        right_unconfirmed = (_FIELD_GROUP[name] == "top_right" and reading["status"] == "ok"
                             and right_values.get(name) != reading["value"])
        if right_unconfirmed:
            result.warnings.append(f"{reading['label']}：局部文字定位与试读结果不一致")
        if not _strong(match) or reading["status"] != "ok" or name in conflicts or right_unconfirmed:
            result.uncertain_fields.append(name)
            item.source = "assisted"
            if reading["status"] != "ok" and name not in KEY_FIELDS:
                result.warnings.append(f"{reading['label']}：{reading['status_text']}")
        else:
            item.verified = True
    result.mode = "assisted" if result.uncertain_fields or result.validation["problems"] else "auto"
    if not result.preserved_fields:
        result.profile.source = result.mode
    result.profile.verified = result.mode == "auto"
    result.profile = with_derived_teammates(result.profile, cfg, entries["kda"]["base_transform"])
    result.profile = align_teammate_id_boxes(
        img, engine, result.profile, cfg, entries["kda"]["base_transform"], result.preserved_fields)
    # 只额外试读人工确认过的队友框。队友缺席不影响本人校准结果。
    for name in result.preserved_fields:
        if name in TEAMMATE_FIELD_NAMES:
            item = result.profile.fields[name]
            roi = normalized_to_image(item.normalized_roi, size)
            reading = validator.test_summary_field(engine, img, name, roi, cfg, lang=language)
            readings[name] = reading
            item.verified = item.verified or reading["status"] == "ok"
    return result


def recalibrate_summary_field(img, field_name, current_roi=None, engine=None, language="zh-CN", aspect=None,
                              bars=None) -> dict:
    """围绕一项现有区域定位文字并用原有战绩规则试读。"""
    from screens import compact

    group = _FIELD_GROUP.get(field_name)
    output = {"ok": False, "field_name": field_name, "pixel_roi": None, "base_roi": None, "normalized_roi": None,
              "anchor": group, "anchor_offset": None, "reading": None, "verified": False}
    img = _image(img)
    if img is None or group is None or img.max() <= 16:
        return output
    size = img.shape[1::-1]
    bounds, bars = detect_content_rect(img, aspect) if bars is None else (bars_to_content_rect(size, bars), bars)
    cfg = game_lang.load("summary.json", language)
    entries = official_summary_boxes(size, language, aspect or size[0] / size[1], bars or (0, 0, 0, 0), cfg)
    entry = entries[field_name]
    roi = _pixel_box(entry["pixel_roi"] if current_roi is None else current_roi, bounds)
    _, _, w, h = roi
    search = window(roi, size, w * 0.28, h * 0.35)
    engine = _engine(engine)
    summary_spec = game_lang.load("screens.json", language)["screens"]["summary"]
    if field_name in ("screen_summary", "banner"):
        keywords = (summary_spec["keywords"] if field_name == "screen_summary"
                    else (validator.banner_keywords(cfg, language),))
        match = locate_text_anchor(img, engine, roi, keywords, search_region=search, anchor_id=group)
        if match.ocr_verified and not match.ambiguous:
            roi = _pixel_box(match.box, bounds)
        located = match.ocr_verified and not match.ambiguous
    else:
        lines = [line for line in read_text_lines(engine, img, search) if line.score >= _ANCHOR_OCR_SCORE]
        candidates = []
        for line in lines:
            if field_name in SUMMARY_ANCHOR_GROUPS["top_right"]:
                value, _ = _right_value(field_name, line.text, cfg)
                valid = value is not None
            elif field_name == "player_name":
                valid = len(compact(line.text)) >= 3
            else:
                valid = _strict_summary_value(field_name, line.text, cfg) is not None
            if valid:
                candidates.append(line)
        located = len(candidates) == 1
        if located:
            x, y = _center(candidates[0].box)
            roi = _pixel_box((x - w / 2, y - h / 2, w, h), bounds)

    reading = validator.test_summary_field(engine, img, field_name, roi, cfg, lang=language)
    if field_name == "banner":
        group_box = roi
    elif group == "center_card":
        group_box = _summary_template_box(summary_spec, entries["screen_summary"])
        if field_name == "screen_summary":
            x, y, w, h = group_box
            px, py, _, _ = entry["pixel_roi"]
            group_box = x + roi[0] - px, y + roi[1] - py, w, h
    else:
        group_box = enclosing_box([entries[name]["pixel_roi"] for name in SUMMARY_ANCHOR_GROUPS[group]])
    ok = located and reading["status"] == "ok"
    return {**output, "ok": ok, "pixel_roi": roi, "base_roi": _base_roi(roi, entry),
            "normalized_roi": image_to_normalized(roi, size), "anchor_offset": (roi[0] - group_box[0], roi[1] - group_box[1]),
            "reading": reading, "verified": ok}
