"""从单包神话横幅和批量奖励标题中识别传家宝碎片。"""

import cv2
import numpy as np

from pack_ocr import _color_mask, _scaled_crop, _within, compact_text, trim_line, white_pixels


def has_heirloom(frame, page, reader, cfg):
    """先查神话红底，再核对亮色文字中的碎片名称。"""
    rules = cfg["heirloom"]
    height, width = frame.shape[:2]
    ref_width, ref_height = cfg["reference"]
    safe_width = min(width, round(height * ref_width / ref_height))
    safe_left = (width - safe_width) // 2
    # 超宽画面的标题可能跟着 16:9 安全区，也可能靠画面右边。
    regions = [("safe", safe_left, safe_width)]
    if page == "batch" and safe_left:
        regions.append(("edge", 0, width))
    bounds = rules["batch_label_roi" if page == "batch" else "single_banner_roi"]
    for anchor, left, span in regions:
        area = _scaled_crop(frame, bounds, left, 0, span, height)
        if not area.size:
            continue
        probe = cv2.resize(area, tuple(rules["probe_size"]), interpolation=cv2.INTER_NEAREST)
        hsv = cv2.cvtColor(probe, cv2.COLOR_BGR2HSV)
        red, crimson = (_color_mask(hsv, band) for band in rules["crimson_hsv"])
        if cv2.countNonZero(red | crimson) < red.size * rules["min_crimson_ratio"]:
            continue

        white = white_pixels(area, rules["white"])
        rows = np.count_nonzero(white, axis=1) >= span * rules["min_row_ink"]
        edges = np.flatnonzero(np.diff(np.pad(rows, (1, 1))))
        bands = sorted(zip(edges[::2], edges[1::2]), key=lambda band: band[0] - band[1])
        labels = []
        for i, (top, bottom) in enumerate(bands):
            if not _within(bottom - top, rules["line_height"], height):
                continue
            line = trim_line(area[top:bottom], white[top:bottom])
            if line.shape[1] < rules["min_line_width"] * span:
                continue
            label = compact_text(reader.read(("heirloom", page, anchor, i), line, minimum=rules["min_ocr"]))
            if any(word in label for word in rules["keywords"]):
                return True
            if label and label not in rules["mythic_words"]:
                labels.append(label)
        # 币种与碎片有时会落在不同的识别框或文字行里。
        if (any(word in label for word in rules["currency_words"] for label in labels)
                and any(word in label for word in rules["shard_words"] for label in labels)):
            return True
    return False
