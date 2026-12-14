"""使用 Evo 的识别规则试读校准区域和通用截图区域。"""

from time import perf_counter

import game_lang

from .geometry import clamp_pixel_roi
from .teammates_roi import TEAMMATE_FIELD_NAMES, teammate_field_label

_MAX_CROP_EDGE = 1600
_ELIMINATED = {"zh-CN": "全军覆没", "zh-TW": "小隊全滅", "en": "SQUAD ELIMINATED"}
_MATCH_SUMMARY = {"zh-CN": "比赛总结", "zh-TW": "比賽總結", "en": "MATCH SUMMARY"}
_ELIMINATED_SCORE = 0.80
CHAMPION_SCORE = 0.88


def crop_pixel_roi(img, pixel_roi, target_size=None, upscale=2, grayscale=True):
    """裁取截图像素区域，按指定尺寸或试读倍率缩放后返回。"""
    import cv2

    if img is None or not img.size:
        raise ValueError("截图为空，无法裁剪识别区域")
    height, width = img.shape[:2]
    x, y, w, h = pixel_roi
    left, top, right, bottom = map(round, (x, y, x + w, y + h))
    left, top, w, h = map(int, clamp_pixel_roi((left, top, right - left, bottom - top), (width, height)))
    if target_size is None:
        target_w, target_h = max(1, round(w * upscale)), max(1, round(h * upscale))
        scale = min(1, _MAX_CROP_EDGE / max(target_w, target_h))
        target_size = max(1, round(target_w * scale)), max(1, round(target_h * scale))
    piece = cv2.resize(img[top:top + h, left:left + w], target_size, interpolation=cv2.INTER_CUBIC)
    if grayscale:
        gray = piece if piece.ndim == 2 else cv2.cvtColor(piece, cv2.COLOR_BGR2GRAY)
        piece = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return piece


def _lines(result):
    return [(text, float(score)) for text, score in zip(result.txts or (), result.scores or ())]


def _read(engine, piece):
    start = perf_counter()
    result = engine(piece)
    return result, (perf_counter() - start) * 1000


def _output(name, label, pixel_roi, lines, ms):
    return {"name": name, "label": label, "pixel_roi": tuple(pixel_roi), "lines": lines, "ms": ms,
            "raw": " ".join(text for text, _ in lines), "score": max((score for _, score in lines), default=None)}


def _with_status(output, value, display_value, status):
    from summary_page import STATUS_TEXT

    output.update(value=value, display_value=display_value, status=status, status_text=STATUS_TEXT[status])
    return output


def _summary_piece(engine, img, name, pixel_roi, spec, cfg, *, strict=False):
    from ocr import crop
    from summary_page import _read_piece, show

    lines = []

    def record_lines(piece):
        result = engine(piece)
        lines.extend(_lines(result))
        return result

    piece = crop(img, spec["roi"], cfg, spec.get("anchor"), pixel_roi=pixel_roi)
    output = _read_piece(record_lines, piece, name, spec, cfg, strict=strict)
    output.update(pixel_roi=tuple(pixel_roi), lines=lines)
    if output["score"] is not None:
        output["score"] = float(output["score"])
    return _with_status(output, output["value"], show(output["value"]), output["status"])


def _champion_keywords(spec):
    names = spec["champion"]
    return (names,) if isinstance(names, str) else names


def _non_champion_keywords(lang):
    return ((_ELIMINATED.get(lang, _ELIMINATED["zh-CN"]), "小队淘汰"),
            (_MATCH_SUMMARY.get(lang, _MATCH_SUMMARY["zh-CN"]), "比赛总结"))


def banner_keywords(cfg, lang):
    """供横幅定位使用的冠军、淘汰和比赛总结关键字。"""
    return "|".join((*_champion_keywords(cfg["banner"]), *(word for word, _ in _non_champion_keywords(lang))))


def _banner_reading(output, spec, lang):
    from screens import compact

    lines = [(compact(text), score) for text, score in output["lines"]]
    champions = tuple(map(compact, _champion_keywords(spec)))
    champion_score = max((score for text, score in lines if any(word in text for word in champions)), default=None)
    if champion_score is not None:
        output["score"] = champion_score
        return _with_status(output, True, "匹配", "ok")
    for keyword, label in _non_champion_keywords(lang):
        key = compact(keyword)
        score = max((score for text, score in lines if key in text), default=0)
        if score >= _ELIMINATED_SCORE:
            output["score"] = score
            return _with_status(output, False, label, "ok")
    return _with_status(output, None, "未匹配", "parse_fail")


def _teammate_reading(engine, img, name, pixel_roi, cfg, lang):
    from teammates import read_name, read_player_id

    field = name.split("_", 2)[2]
    label = teammate_field_label(name, cfg)
    if field in cfg["fields"]:
        result = _summary_piece(engine, img, field, pixel_roi, cfg["fields"][field], cfg, strict=True)
        return {**result, "name": name, "label": label}

    lines = []

    def record_lines(piece):
        result = engine(piece)
        lines.extend(_lines(result))
        return result

    start = perf_counter()
    team = cfg["teammates"]
    if field == "name":
        value = read_name(record_lines, img, team["name"]["roi"], cfg, game_lang.load("player_name.json", lang),
                          pixel_roi=pixel_roi)
    else:
        spec = team["player_id"]
        value = read_player_id(record_lines, img, spec["roi"], cfg, spec["length"], pixel_roi=pixel_roi)
    status = "ok" if value else "parse_fail" if lines else "not_found"
    return _with_status(_output(name, label, pixel_roi, lines, (perf_counter() - start) * 1000),
                        value, value or "-", status)


def test_summary_field(engine, img, field_name, pixel_roi, cfg=None, lang=None) -> dict:
    """按官方规则试读一项总结页校准区域，返回读数和诊断信息。"""
    from ocr import crop

    if cfg is None:
        cfg = game_lang.load("summary.json", lang)
    lang = lang or cfg.get("language")
    if field_name in TEAMMATE_FIELD_NAMES:
        return _teammate_reading(engine, img, field_name, pixel_roi, cfg, lang)
    if field_name in cfg["fields"]:
        return _summary_piece(engine, img, field_name, pixel_roi, cfg["fields"][field_name], cfg)
    if field_name == "banner":
        rules, spec, label = cfg, cfg["banner"], "冠军横幅"
    elif field_name == "player_name":
        rules = game_lang.load("player_name.json", lang)
        spec = rules["places"]["summary"]
        label = spec["label"]
    elif field_name == "screen_summary":
        rules = game_lang.load("screens.json", lang)
        spec = rules["screens"]["summary"]
        rules, label = {**rules, **spec}, spec["label"]
    else:
        raise ValueError(f"未知的总结页字段：{field_name}")

    piece = crop(img, spec["roi"], rules, spec.get("anchor"), pixel_roi=pixel_roi)
    result, ms = _read(engine, piece)
    lines = _lines(result)
    output = _output(field_name, label, pixel_roi, lines, ms)
    if not lines:
        return _with_status(output, None, "-", "not_found")

    if field_name == "player_name":
        from player_name import pick_name
        from storage import name_key

        found = pick_name(result.boxes, result.txts, result.scores, rules["min_score"])
        if found is None:
            return _with_status(output, None, "-", "low_score")
        name, score = found
        output["score"] = float(score)
        status = "ok" if rules["min_length"] <= len(name_key(name)) <= rules["max_length"] else "out_of_range"
        return _with_status(output, name, name, status)

    if field_name == "banner":
        return _banner_reading(output, spec, lang)

    from screens import compact

    text = compact("".join(text for text, _ in lines))
    matched = all(any(compact(k) in text for k in keyword.split("|")) for keyword in spec["keywords"])
    return _with_status(output, matched, "匹配" if matched else "未匹配", "ok" if matched else "parse_fail")


def validate_summary_readings(results) -> dict:
    """统一校验读数，并用可信冠军横幅佐证名次。"""
    from summary_page import KEY_FIELDS, summary_problems

    banner = results.get("banner", {})
    placement = results.get("placement", {})
    champion = (banner.get("status") == "ok" and banner["value"] is True
                and (banner["score"] or 0) >= CHAMPION_SCORE)
    if champion and placement.get("status") == "low_score" and placement["value"] == 1:
        placement = _with_status({**placement, "corroborated_by": "banner"}, 1, placement["display_value"], "ok")
        results = {**results, "placement": placement}
    inferred = champion and placement.get("status") == "not_found"
    allowed_missing = [name for name in results if name in TEAMMATE_FIELD_NAMES and results[name]["status"] != "ok"]
    for_check = results
    if inferred:
        for_check = {**results, "placement": {**placement, "status": "ok", "value": 1}}
        allowed_missing.append("placement")
        if results.get("squad_kills", {}).get("status") == "not_found":
            allowed_missing.append("squad_kills")

    required = {*KEY_FIELDS, "squad_kills"}
    problems, conflicts = [], []
    if required <= results.keys():
        problems = summary_problems(for_check)
        kda, squad = results["kda"], results["squad_kills"]
        if kda["status"] == squad["status"] == "ok" and kda["value"][0] > squad["value"]:
            conflicts.extend(("kda", "squad_kills"))
    if champion and placement.get("status") == "ok" and placement["value"] != 1:
        problems.append("冠军横幅与右上角名次不一致")
        conflicts.append("placement")
    validation = {
        "fields": results, "problems": problems, "allowed_missing": allowed_missing, "conflicting_fields": conflicts,
        "ok": bool(results) and not problems and all(
            item["status"] == "ok" or name in allowed_missing for name, item in results.items()),
        "key_ok_count": sum(results[name]["status"] == "ok" for name in KEY_FIELDS if name in results),
        "total_count": len(results),
    }
    if inferred:
        validation["champion_placement"] = 1
    return validation


def test_summary_fields(engine, img, field_rois, cfg=None, lang=None) -> dict:
    """试读传入的各字段，具备关键数据时做总结页的交叉校验。"""
    if cfg is None:
        cfg = game_lang.load("summary.json", lang)
    return validate_summary_readings(
        {name: test_summary_field(engine, img, name, roi, cfg, lang) for name, roi in field_rois.items()})


def test_raw_roi(engine, img, pixel_roi, upscale=2, grayscale=False, field_name="custom", label="自定义区域") -> dict:
    """试读任意识别区域，返回所有识别行和置信度。"""
    result, ms = _read(engine, crop_pixel_roi(img, pixel_roi, upscale=upscale, grayscale=grayscale))
    lines = _lines(result)
    output = _output(field_name, label, pixel_roi, lines, ms)
    output.update(max_score=output["score"], avg_score=sum(score for _, score in lines) / len(lines) if lines else None)
    value = output["raw"] if lines else None
    return _with_status(output, value, value or "-", "ok" if lines else "not_found")
