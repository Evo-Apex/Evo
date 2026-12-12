"""用经验值页标题和排位分明细的算术关系核对校准区域。"""

import re

import game_lang
from screens import ScreenDetector
from xp_page import RP_FIELDS, read_field, read_rp, read_xp

from .auto_calibrate import _engine, _image
from .page_calibrate import frame_geometry, no_frame, page_result, screen_candidates
from .resolver import official_xp_boxes


def auto_calibrate_xp(frame, *, language="zh-CN", aspect=None, engine=None, bars=None, require_template=False):
    """只有顶部排位分与三个实际读到的合计一致时才启用新区域。"""
    frame = _image(frame)
    if frame is None:
        return no_frame()
    language = language or game_lang.DEFAULT
    geometry = frame_geometry(frame, aspect, bars)
    size, _, detected_bars = geometry
    engine = _engine(engine)
    detector = ScreenDetector(engine, lang=language)
    cfg = game_lang.load("xp.json", language)
    best = None
    for ratio, _, boxes in screen_candidates(
            frame, detector, geometry, aspect, ("xp",),
            lambda ratio, bars, _: official_xp_boxes(size, language, ratio, bars, cfg),
            require_template=require_template):
        rois = {name: entry["pixel_roi"] for name, entry in boxes.items()}
        verified = {"xp_screen"}
        rp, known = read_rp(engine, frame, cfg, field_rois=rois)
        warnings = ["顶部排位分和三个合计未读全或不一致，可能仍在播放动画"]
        if rp is not None:
            verified.update(RP_FIELDS)
            progress = boxes["progress"]
            spots = (progress, *progress["alternates"])
            # 下一段位的文字决定旧版进度框；简体版也可用进度行自己的格式区分。
            for spot in spots:
                rois["progress"] = spot["pixel_roi"]
                reading, problems = read_xp(engine, frame, cfg, known=known, field_rois=rois)
                raw = reading["raw"]
                spec = cfg["fields"]["progress"]
                layout_pattern = spec.get("old_layout")
                if layout_pattern and raw["next_rank"]:
                    old = bool(re.search(layout_pattern, raw["next_rank"].replace(" ", "")))
                    if old != (spot is not progress):
                        continue
                elif spot is not progress and spec.get("also"):
                    pattern = spec["also"][0].get("pattern")
                    if pattern and raw["progress"] and not re.match(pattern, raw["progress"]):
                        continue
                fields = verified | {name for name in ("kills", "assists", "placement") if reading[name] is not None}
                if re.match(cfg["patterns"]["points"], raw["entry_fee"]):
                    fields.add("entry_fee")
                if reading["rank_tier"] is not None:
                    fields.add("next_rank")
                if reading["rank_progress"] is not None:
                    fields.add("progress")
                required = {"kills", "assists", "placement", "entry_fee"}
                progression = {"progress", "next_rank"}
                no_rank = not (raw["progress"] or raw["next_rank"])
                if no_rank and spec.get("layout_from_next_rank"):
                    no_rank = not any(read_field(engine, frame, "progress", spec, cfg, candidate["pixel_roi"])
                                      for candidate in spots)
                complete_rank = progression <= fields or no_rank
                selected = {**boxes, "progress": spot}
                if required <= fields and complete_rank and not problems:
                    return page_result("xp", language, geometry, ratio, selected, fields, ok=True)
                if best is None or len(fields) > len(best[2]):
                    detail = ["经验值页的战斗明细或段位进度未核实"]
                    best = ratio, selected, fields, detail
        if best is None:
            best = ratio, boxes, verified, warnings
    if best is None:
        ratio = aspect or size[0] / size[1]
        best = ratio, official_xp_boxes(size, language, ratio, detected_bars or (0, 0, 0, 0), cfg), set(), ["未核实经验值页标题"]
    ratio, boxes, verified, warnings = best
    return page_result("xp", language, geometry, ratio, boxes, verified, warnings=warnings)
