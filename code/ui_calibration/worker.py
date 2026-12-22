"""在独立进程中校准截图区域并试读文字。"""

import json
import sys
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

MAX_REQUEST_BYTES = 256 * 1024


def _pack_readings(detector, img, rois, detected):
    from ui_calibration import validator
    from ui_calibration.pack_calibrate import PACK_FIELD_LABELS, PACK_FIELD_PAGES

    fields = {}
    for name, roi in rois.items():
        start = perf_counter()
        value = detector.read_calibration_roi(img, name, roi)
        if name == "pack_heirloom_label" and detected.page == "single":
            value = True if detector.verify_calibration_roi(img, name, roi, detected) else None
        display = "匹配" if value is True else {"chooser": "选择组合包", "batch": "组合包奖励"}.get(value, value)
        output = validator._output(name, PACK_FIELD_LABELS[name], roi, [], (perf_counter() - start) * 1000)
        output["page"] = detected.page
        output["applicable"] = detected.page not in ("chooser", "batch", "single") or (
            detected.page in PACK_FIELD_PAGES[name]
            and not (name == "pack_heirloom_label" and detected.page == "single" and not detected.heirloom)
            and not (name == "pack_title" and detected.page == "batch" and "pack_reward_title" in rois))
        fields[name] = validator._with_status(output, value, display if value is not None else "—",
                                              "ok" if value is not None else "not_found")
    missing = [name for name, item in fields.items() if not item["applicable"] and item["status"] != "ok"]
    passed = sum(item["status"] == "ok" for item in fields.values())
    return {"fields": fields, "problems": [], "allowed_missing": missing, "total_count": len(fields),
            "ok": passed > 0 and passed + len(missing) == len(fields)}


def _execute_pack(payload, img, engine):
    from pack_vision import PackScreenDetector

    from ui_calibration.anchors import detect_content_rect
    from ui_calibration.auto_calibrate import AutoCalibrationResult
    from ui_calibration.geometry import bars_to_content_rect, content_rect_to_bars, image_to_normalized, normalized_to_image
    from ui_calibration.models import CalibrationProfile, FieldCalibration
    from ui_calibration.pack_calibrate import calibrate_pack_frame
    from ui_calibration.resolver import matches_environment, unmap_box

    action = payload["action"]
    detector = PackScreenDetector(engine)
    size = img.shape[1::-1]
    if min(size) < detector.cfg["frame"]["min_side"]:
        detected = None
    else:
        detected = detector._read_standard(img, missing_title=True, missing_single=True)
    if action in ("test_field", "test_all"):
        rois = {payload["field_name"]: payload["pixel_roi"]} if action == "test_field" else payload["field_rois"]
        if detected is None:
            raise ValueError("截图尺寸过小")
        result = _pack_readings(detector, img, {name: tuple(map(round, roi)) for name, roi in rois.items()}, detected)
        return result["fields"][payload["field_name"]] if action == "test_field" else result

    aspect, bars = payload.get("aspect"), payload.get("bars")
    bounds, bars = detect_content_rect(img, aspect) if bars is None else (bars_to_content_rect(size, bars), bars)
    candidates = (payload.get("existing_profile"), *payload.get("alternate_profiles", ()))
    profiles = (CalibrationProfile.from_dict(data) for data in candidates if data is not None)
    existing = next((item for item in profiles if matches_environment(item, "pack", size, bars=bars)), None)
    profile = calibrate_pack_frame(img, detector, detected=detected, bars=bars, aspect=aspect,
                                   existing_profile=existing, refresh_fields=True) if detected else None
    if profile is None:
        return AutoCalibrationResult("failed", None, bounds, bars,
                                     warnings=["未找到可验证的开箱区域"]).to_dict()

    bounds = profile.content_rect
    fields = profile.fields
    preserved = {}
    unlocked = payload.get("unconfirmed_fields", ())
    if existing and existing.official_fingerprint == profile.official_fingerprint:
        preserved.update({name: item for name, item in existing.fields.items()
                          if item.user_confirmed and name not in unlocked})
    cx, cy, cw, ch = bounds
    rw, rh = detector.cfg["reference"]
    for name, roi in payload.get("confirmed_fields", {}).items():
        normalized = image_to_normalized(roi, size)
        if name not in preserved or any(abs(a - b) > 1e-9 for a, b in zip(preserved[name].normalized_roi, normalized)):
            preserved[name] = FieldCalibration(name, normalized, unmap_box(roi, (cx, cy, cw / rw, ch / rh)),
                                               source="manual", user_confirmed=True)
    fields.update(preserved)
    for name in unlocked:
        if name in fields and fields[name].user_confirmed:
            fields[name] = replace(fields[name], user_confirmed=False)
    rois = {name: tuple(map(round, normalized_to_image(item.normalized_roi, size))) for name, item in fields.items()}
    validation = _pack_readings(detector, img, rois, detected)
    uncertain = []
    for name, reading in validation["fields"].items():
        if reading["applicable"]:
            fields[name].verified = reading["status"] == "ok"
            if not fields[name].verified:
                uncertain.append(name)
    if detected.page in ("batch", "single") and "pack_heirloom_label" in preserved:
        label = fields["pack_heirloom_label"]
        reading = validation["fields"]["pack_heirloom_label"]
        if reading["applicable"] and label.verified:
            variants = profile.metadata.get("heirloom_labels")
            profile.metadata["heirloom_labels"] = {**(variants if isinstance(variants, dict) else {}),
                                                   detected.page: list(label.normalized_roi)}
    mode = "assisted" if uncertain else "auto"
    verified = any(item.verified for item in fields.values())
    profile_id = existing.profile_id if existing else payload.get("profile_id") or f"pack-{uuid4().hex}"
    profile = replace(profile, profile_id=profile_id,
                      source="assisted" if preserved else mode, verified=verified)
    return AutoCalibrationResult(mode, profile, bounds, content_rect_to_bars(size, bounds), validation=validation,
                                 uncertain_fields=uncertain, preserved_fields=list(preserved)).to_dict()


def _execute_page(payload, img, engine):
    from ui_calibration.auto_calibrate import AutoCalibrationResult, _engine
    from ui_calibration.geometry import image_to_normalized, normalized_to_image
    from ui_calibration.hud_calibrate import auto_calibrate_hud
    from ui_calibration.lobby_calibrate import auto_calibrate_lobby
    from ui_calibration.models import CalibrationProfile, FieldCalibration
    from ui_calibration.page_calibrate import tag_auto_profile
    from ui_calibration.page_validator import field_result, read_page_fields
    from ui_calibration.resolver import OFFICIAL_PAGE_BOXES, matches_environment, unmap_box
    from ui_calibration.xp_calibrate import auto_calibrate_xp

    action, page = payload["action"], payload["page_type"]
    language = payload.get("language") or "zh-CN"
    aspect, bars = payload.get("aspect"), payload.get("bars")
    engine = _engine(engine)
    if action in ("test_field", "test_all"):
        rois = {payload["field_name"]: payload["pixel_roi"]} if action == "test_field" else payload["field_rois"]
        validation = read_page_fields(page, engine, img, language, aspect, bars, rois)
        return validation["fields"][payload["field_name"]] if action == "test_field" else validation

    calibrate = {"lobby": auto_calibrate_lobby, "xp": auto_calibrate_xp, "hud": auto_calibrate_hud}[page]
    result = calibrate(img, language=language, aspect=aspect, engine=engine, bars=bars)
    if result.profile is None:
        return AutoCalibrationResult("failed", None, result.content_rect, result.bars,
                                     warnings=result.warnings).to_dict()
    profile = result.profile
    size = profile.resolution
    target_aspect = aspect if aspect is not None else size[0] / size[1]
    candidates = (payload.get("existing_profile"), *payload.get("alternate_profiles", ()))
    profiles = (CalibrationProfile.from_dict(data) for data in candidates if data is not None)
    existing = next((item for item in profiles if matches_environment(
        item, page, size, language, target_aspect, result.bars, profile.official_fingerprint)), None)
    unlocked = set(payload.get("unconfirmed_fields", ()))
    preserved = {name: item for name, item in existing.fields.items()
                 if item.user_confirmed and name not in unlocked and name in profile.fields} if existing else {}
    ratio = profile.metadata["fitted_aspect"]
    boxes = OFFICIAL_PAGE_BOXES[page](size, language, ratio, result.bars or (0, 0, 0, 0))
    for name, roi in payload.get("confirmed_fields", {}).items():
        preserved[name] = FieldCalibration(name, image_to_normalized(roi, size),
                                           unmap_box(roi, boxes[name]["base_transform"]),
                                           source="manual", user_confirmed=True)
    profile.fields.update(preserved)
    rois = {name: tuple(map(round, normalized_to_image(item.normalized_roi, size)))
            for name, item in profile.fields.items()}
    derived = set(profile.metadata["derived_fields"]) - preserved.keys()
    optional = set(result.uncertain_fields) if profile.verified else set()
    readings = {name: field_result(name, boxes[name]["label"], roi, True if profile.fields[name].verified else None,
                                   applicable=name not in optional, derived=name in derived)
                for name, roi in rois.items()}
    problems = []
    if preserved:
        checked = read_page_fields(page, engine, img, language, ratio, result.bars, rois)
        problems = checked["problems"]
        for name, item in preserved.items():
            readings[name] = reading = checked["fields"][name]
            item.verified = reading["status"] == "ok"
            if item.verified or not reading["applicable"]:
                optional.add(name)
            else:
                optional.discard(name)
    if not profile.verified and not problems:
        problems = result.warnings
    uncertain = [name for name, field in readings.items() if field["status"] != "ok" and name not in optional]
    verified = profile.verified and not uncertain and not problems
    profile_id = existing.profile_id if existing else payload.get("profile_id") or f"{page}-{uuid4().hex}"
    # 沿用校准中心 profile_id 命名规则 仅复用 tag_auto_profile 回填非官方比例 game_aspect
    profile = replace(tag_auto_profile(profile, target_aspect), profile_id=profile_id,
                      created_at=existing.created_at if existing else datetime.now(timezone.utc).isoformat(),
                      source="assisted" if preserved or not verified else "auto", verified=verified,
                      metadata={**profile.metadata, "derived_fields": sorted(derived)})
    return replace(result, mode="auto" if verified else "assisted", profile=profile, uncertain_fields=uncertain,
                   validation={"ok": verified, "fields": readings, "problems": problems,
                               "allowed_missing": sorted(optional), "total_count": len(readings)},
                   preserved_fields=list(preserved)).to_dict()


def execute_request(payload: dict, engine=None) -> dict:
    """执行一次校准或试读，返回可以经 JSON 传给面板的结果。"""
    if not isinstance(payload, dict) or payload.get("action") not in (
            "test_field", "test_all", "test_raw", "auto_calibrate", "recalibrate_field"):
        return {"ok": False, "error": "未知的试读操作"}
    action = payload["action"]
    image_path = payload.get("image_path")
    if not isinstance(image_path, str) or not image_path:
        return {"ok": False, "error": "缺少校准截图"}

    import cv2

    import ocr
    from ui_calibration import validator

    try:
        img = ocr.load_image(image_path)
    except (ValueError, OSError, cv2.error):
        return {"ok": False, "error": "无法读取暂存截图"}

    language = payload.get("language")
    try:
        page = payload.get("page_type")
        if page in ("pack", "lobby", "xp", "hud"):
            if action not in ("auto_calibrate", "test_field", "test_all"):
                return {"ok": False, "error": "此页面不支持该校准操作"}
            execute = _execute_pack if page == "pack" else _execute_page
            return {"ok": True, "result": execute(payload, img, engine)}
        if action in ("auto_calibrate", "recalibrate_field"):
            from ui_calibration import auto_calibrate, models

            options = {"language": language or "zh-CN", "aspect": payload.get("aspect"), "engine": engine}
            if action == "auto_calibrate":
                existing = payload.get("existing_profile")
                migration = payload.get("migration_profile")
                force = payload.get("force_overwrite", False)
                if type(force) is not bool:
                    raise ValueError("force_overwrite")
                result = auto_calibrate.auto_calibrate_summary(
                    img, **options, layout_type=payload.get("layout_type"), profile_id=payload.get("profile_id"),
                    existing_profile=models.CalibrationProfile.from_dict(existing) if existing is not None else None,
                    migration_profile=models.CalibrationProfile.from_dict(migration) if migration is not None else None,
                    alternate_profiles=[models.CalibrationProfile.from_dict(profile)
                                        for profile in payload.get("alternate_profiles", [])],
                    confirmed_fields=payload.get("confirmed_fields"), force_overwrite=force,
                    unconfirmed_fields=payload.get("unconfirmed_fields", ()),
                ).to_dict()
            else:
                result = auto_calibrate.recalibrate_summary_field(
                    img, payload["field_name"], payload.get("current_roi"), **options, bars=payload.get("bars"))
            return {"ok": True, "result": result}
        if engine is None:
            engine = ocr.create_engine(ocr.SMALL_CROP_PARAMS)
        if action == "test_raw" or (action == "test_field" and payload.get("field_name") == "custom"):
            result = validator.test_raw_roi(engine, img, payload["pixel_roi"], upscale=payload.get("upscale", 2),
                                            grayscale=payload.get("grayscale", False))
        elif action == "test_field":
            result = validator.test_summary_field(engine, img, payload["field_name"], payload["pixel_roi"],
                                                  lang=language)
        else:
            rois = payload["field_rois"]
            standard = {name: roi for name, roi in rois.items() if not name.startswith("custom")}
            result = validator.test_summary_fields(engine, img, standard, lang=language)
            fields = result["fields"]
            for name, roi in rois.items():
                if name.startswith("custom"):
                    fields[name] = validator.test_raw_roi(engine, img, roi, field_name=name)
            result.update(total_count=len(fields), ok=bool(fields) and not result["problems"]
                          and all(field["status"] == "ok" or name in result["allowed_missing"]
                                  for name, field in fields.items()))
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError, RuntimeError, cv2.error):
        return {"ok": False, "error": "无法完成识别，请检查截图和识别区域"}
    return {"ok": True, "result": result}


def _pipe_stream(stream, standard_handle, mode):
    if stream is not None:
        return stream

    # Windows 无控制台的 Evo.exe 没有 Python 标准流，但 subprocess 仍传入了管道句柄。
    import ctypes
    import msvcrt
    import os
    from ctypes import wintypes

    get_handle = ctypes.WinDLL("kernel32", use_last_error=True).GetStdHandle
    get_handle.argtypes = [wintypes.DWORD]
    get_handle.restype = wintypes.HANDLE
    handle = get_handle(standard_handle)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise OSError("没有可用的识别进程管道")
    access = os.O_RDONLY if mode == "r" else os.O_WRONLY
    return open(msvcrt.open_osfhandle(handle, access | os.O_BINARY), mode, encoding="utf-8")


def main() -> int:
    """从管道读取一条有大小限制的请求，写回 UTF-8 JSON 后退出。"""
    try:
        sys.stdin = _pipe_stream(sys.stdin, -10, "r")
        sys.stdout = _pipe_stream(sys.stdout, -11, "w")
        sys.stderr = _pipe_stream(sys.stderr, -12, "w")
    except OSError:
        return 1

    raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    try:
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError("请求过长")
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        result = {"ok": False, "error": "试读请求不是有效的 UTF-8 JSON，或超出大小限制"}
    else:
        with redirect_stdout(sys.stderr):
            import cv2

            cv2.setNumThreads(1)
            result = execute_request(payload)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
