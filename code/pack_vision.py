"""用锚点、菜单、标题和按钮判定开箱画面。"""

import base64
import re

import cv2
import numpy as np

from pack_heirloom import has_heirloom
from pack_ocr import (
    UNKNOWN as UNKNOWN,
    Button as Button,
    LineReader as LineReader,
    Screen as Screen,
    _boxes,
    _color_mask,
    _scaled_crop,
    _within,
    compact_text as compact_text,
    crop_pixels,
    fingerprint,
    load_packs_config as load_packs_config,
    matches_hold_label,
    trim_line,
    white_pixels,
)
from pack_storage import save_receipt_webp as save_receipt_webp


def find_button(frame):
    """用白色或悬停时的橙色边框定位开启按钮。"""
    if not frame.size:
        return None
    cfg = load_packs_config()
    rules, colors = cfg["button"], cfg["colors"]
    height, width = frame.shape[:2]
    ref_width, ref_height = cfg["reference"]
    ui_scale = min(1, (width / height) / (ref_width / ref_height))
    left = max(0, width // 2 + round(rules["area"][0] * height))
    top = round(rules["area"][1] * height)
    area = _scaled_crop(frame, rules["area"], width // 2, 0, height, height)
    if not area.size:
        return None
    scale = min(1, cfg["frame"]["probe_height"] / height)
    reduced = cv2.resize(area, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    unit = height * scale
    white = white_pixels(reduced, rules["white"])
    orange = _color_mask(reduced, colors["button_orange"])
    # 暗底边的颜色范围很宽，按钮下面是一整片浅色底（比如设了心愿单时那一栏）也会落进去，和底边连成一块。
    # 比能接受的最粗的边还厚的一片不是边，去掉；白色的线不受影响。
    band = int(rules["top_max_height"] * unit) // 2 * 2 + 3  # 奇数：开运算上下对称，不会漏下一片的第一行
    orange &= ~cv2.morphologyEx(orange, cv2.MORPH_OPEN, np.ones((band, 1), np.uint8))
    border = cv2.morphologyEx(white | orange, cv2.MORPH_CLOSE, np.ones((1, rules["close_width"]), np.uint8))
    kernel_width = max(1, round(rules["line_width"] * unit * ui_scale))
    lines = cv2.morphologyEx(border, cv2.MORPH_OPEN, np.ones((1, kernel_width), np.uint8))
    edges = sorted(_boxes(lines), key=lambda box: box[1])
    min_width, max_width = rules["top_width"]
    for x, y, w, h in edges:
        if not min_width * unit * ui_scale <= w <= max_width * unit or h > rules["top_max_height"] * unit:
            continue
        for bx, by, bw, bh in edges:
            if not _within(by - y, rules["edge_gap"], unit) or bh > rules["bottom_max_height"] * unit:
                continue
            if (not _within(bw, rules["bottom_width_ratio"], w)
                    or abs(bx + bw / 2 - x - w / 2) > rules["center_tolerance"] * unit):
                continue
            x0, x1 = left + round(x / scale), left + round((x + w) / scale)
            y0, y1 = top + round(y / scale), top + round(by / scale)
            strip = crop_pixels(frame, x0, y0 - rules["orange_strip_top_px"],
                                x1, y0 + max(1, round(rules["orange_strip_bottom"] * height)))
            orange_border = cv2.countNonZero(_color_mask(strip, colors["orange"])) >= rules["orange_coverage"] * (x1 - x0)
            return Button(x0, y0, x1, y1, orange_border)
    return None


class PackScreenDetector:
    """先比画面锚点，再用 OCR 核对标题、按钮和包名。"""

    def __init__(self, engine=None):
        self.cfg = load_packs_config()
        width, height = self.cfg["fingerprint"]["size"]
        self.templates = {
            name: tuple(np.frombuffer(base64.b64decode(pattern), dtype=np.uint8).reshape(height, width)
                        for pattern in alternatives)
            for name, alternatives in self.cfg["templates"].items()
        }
        self.patterns = {
            name: re.compile(pattern, 0 if name.endswith("_char") else re.I)
            for name, pattern in self.cfg["patterns"].items()
        }
        self.reader = LineReader(engine, self.cfg["min_ocr"])

    def scores(self, frame):
        scores = {}
        for name, region in self.cfg["anchors"].items():
            value = fingerprint(frame, region)
            scores[name] = max(float(np.minimum(value, standard).sum()) / max(1, np.maximum(value, standard).sum())
                               for standard in self.templates[name])
        return scores

    def warm_up(self):
        self.reader.warm_up()

    def _menu(self, frame):
        height, width = frame.shape[:2]
        rules = self.cfg["menu"]
        if width < rules["min_aspect"] * height:
            return False
        labels = []
        for name, label in self.cfg["menu_labels"].items():
            x = width // 2 + round(label["offset"] * height)
            area = _scaled_crop(frame, rules["area"], x, 0, height, height)
            if not area.size:
                return False
            ink = white_pixels(area, rules["white"])
            left, top, w, h = cv2.boundingRect(ink)
            if not (_within(w, rules["text_width"], height) and _within(h, rules["text_height"], height)):
                return False
            line = cv2.cvtColor(crop_pixels(ink, left, top, left + w, top + h), cv2.COLOR_GRAY2BGR)
            labels.append((name, label["captions"], line))
        return all(compact_text(self.reader.read(("menu", name), line)) in captions
                   for name, captions, line in labels)

    def _title(self, frame, offset):
        height, width = frame.shape[:2]
        rules = self.cfg["title"]
        ref_width, ref_height = self.cfg["reference"]
        ui_scale = min(1, (width / height) / (ref_width / ref_height))
        area = _scaled_crop(frame, rules["area"], offset, 0, height, height)
        if not area.size:
            return "other"
        scale = min(1, self.cfg["frame"]["probe_height"] / height)
        small = cv2.resize(area, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        white = white_pixels(small, rules["white"])
        unit = height * scale
        checked = set()
        # 先用较窄的间距拼字，避免 cl_showpos 的数字黏到标题上。
        for spacing in rules["spacings"]:
            kernel_width = max(rules["min_dilate_width"], round(spacing * unit))
            joined = cv2.dilate(white, np.ones((rules["dilate_height"], kernel_width), np.uint8))
            for x, y, w, h in _boxes(joined):
                if not (x <= rules["max_left"] * unit and _within(h, rules["height"], unit)):
                    continue
                mask = crop_pixels(white, x, y, x + w, y + h)
                wx, wy, ink_width, ink_height = cv2.boundingRect(mask)
                min_width, max_width = rules["ink_width"]
                min_ratio, max_ratio = rules["ink_width_ratio"]
                if not (min_width * unit * ui_scale <= ink_width <= max_width * unit
                        and min_ratio * h * ui_scale <= ink_width <= max_ratio * h):
                    continue
                bounds = (x + wx, y + wy, ink_width, ink_height)
                if bounds in checked or not _within(cv2.countNonZero(mask) / (w * h), rules["density"]):
                    continue
                checked.add(bounds)
                # 去掉文字背后的动画，保持同一标题的缓存有效。
                line = _scaled_crop(area, (x, y, x + w, y + h), 0, 0, 1 / scale, 1 / scale)
                line_mask = white_pixels(line, rules["ocr_white"])
                ink = trim_line(line_mask, line_mask)
                ink_h, ink_w = ink.shape
                if ink_h < 4 or ink_w > 45 * ink_h:
                    continue
                for raw in self.reader.read_suffixes(("title", offset, spacing),
                                                     cv2.cvtColor(ink, cv2.COLOR_GRAY2BGR),
                                                     minimum=rules["min_ocr"]):
                    label = compact_text(raw).lstrip(rules["leading_noise"])
                    for page, captions in self.cfg["titles"].items():
                        if label in captions:
                            return page
        return "other"

    def _single(self, frame):
        height, width = frame.shape[:2]
        rules = self.cfg["single"]
        top = round(rules["area"][1] * height)
        area = _scaled_crop(frame, rules["area"], width // 2, 0, height, height)
        if not area.size:
            return False
        # 橙色的库存提示就在白色组合包标题下方。
        orange = _color_mask(area, self.cfg["colors"]["orange"])
        kernel_width = max(1, round(rules["spacing"] * height))
        joined = cv2.dilate(orange, np.ones((rules["dilate_height"], kernel_width), np.uint8))
        min_y, max_y = rules["y"]
        for x, y, w, h in _boxes(joined):
            if not (_within(w, rules["width"], height) and _within(h, rules["height"], height)
                    and _within(w, rules["width_ratio"], h)
                    and max(rules["min_y_in_area"] * height, min_y * height - top) <= y <= max_y * height - top):
                continue
            lower = crop_pixels(area, x, y, x + w, y + h)
            mask = crop_pixels(orange, x, y, x + w, y + h)
            if not _within(cv2.countNonZero(mask) / (w * h), rules["density"]):
                continue
            upper_right = x + max(rules["upper_width_factor"] * w, round(rules["upper_min_width"] * height))
            upper = crop_pixels(area, x, y - round(rules["upper_height"] * height), upper_right, y)
            if not upper.size:
                continue
            white = white_pixels(upper)
            wx, _, ww, wh = cv2.boundingRect(white)
            if not (wx <= rules["upper_max_left"] * height and _within(ww, rules["upper_width_ratio"], w)
                    and _within(wh, rules["upper_height_range"], height)):
                continue
            remaining = compact_text(self.reader.read("remaining", trim_line(lower, mask), minimum=rules["min_ocr"]))
            # 库存文字的首字偶尔读错。通过上下两行的布局后，仍须核对上方的完整包名。
            if (any(word in remaining for word in self.cfg["remaining_words"])
                    or remaining.endswith(tuple(self.cfg["remaining_suffixes"]))):
                caption = compact_text(self.reader.read("apex", trim_line(upper, white), minimum=rules["min_ocr"]))
                if caption.startswith(rules["caption_prefix"]) and any(word in caption for word in self.cfg["pack_words"]):
                    return True
        return False

    def _pack_type(self, frame, button):
        height = frame.shape[0]
        rules, colors = self.cfg["pack_type"], self.cfg["colors"]
        center = (button.left + button.right) // 2
        area = _scaled_crop(frame, rules["area"], center, button.top, height, height)
        if not area.size:
            return UNKNOWN
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        colored = _color_mask(hsv, colors["blue_purple"])
        shift = min(0, center + round(rules["area"][0] * height))
        x0, x1 = (round(value * height) + shift for value in rules["center_band"])
        warm_left, warm_right = (round(value * height) + shift for value in rules["warm_band"])
        # 金色和红色只在按钮上方的中央文字带里找。
        warm = crop_pixels(hsv, warm_left, 0, warm_right, hsv.shape[0])
        if warm.size:
            warm_mask = crop_pixels(colored, warm_left, 0, warm_right, hsv.shape[0])
            warm_mask |= _color_mask(warm, colors["gold"]) | _color_mask(warm, colors["red"])
            warm_mask |= _color_mask(warm, colors["crimson"])
        kernel_width = max(1, round(rules["spacing"] * height))
        joined = cv2.dilate(colored, np.ones((rules["dilate_height"], kernel_width), np.uint8))
        event = UNKNOWN
        for x, y, w, h in sorted(_boxes(joined), key=lambda box: -box[2]):
            if not (_within(w, rules["width"], height) and _within(h, rules["height"], height)
                    and x < x1 and x + w > x0):
                continue
            line = trim_line(crop_pixels(area, x, y, x + w, y + h),
                             crop_pixels(colored, x, y, x + w, y + h))
            noise = self.cfg["type_edge_noise"]
            label = self.reader.read("type", line, minimum=rules["min_ocr"], keep_spaces=True).strip(noise)
            compact = compact_text(label)
            if compact in self.cfg["type_aliases"]:
                return self.cfg["type_aliases"][compact]
            activity = self.patterns["activity_text"].fullmatch(label)
            name = activity["name"].strip(noise) if activity else label
            enough_letters = (len(self.patterns["chinese_char"].findall(name)) >= rules["min_chinese_chars"]
                              or len(self.patterns["english_char"].findall(name)) >= rules["min_english_chars"])
            if (not enough_letters or any(word in compact for word in self.cfg["type_exclusions"])
                    or self.patterns["english_controls"].search(label) or self.patterns["price_text"].search(compact)):
                continue
            if activity:
                return name
            if event == UNKNOWN:
                event = label
        return event

    def _chooser(self, frame, button):
        if button is None:
            return Screen("chooser")
        rules = self.cfg["button"]
        height = frame.shape[0]
        left, top, right, bottom = button.left, button.top, button.right, button.bottom
        width, depth = right - left, bottom - top
        y0, y1 = rules["text_y"]
        x0, x1 = rules["open_text_x"]
        area = _scaled_crop(frame, (x0, y0, x1, y1), left, top, width, depth)
        label = compact_text(self.reader.read("open-button", trim_line(area, white_pixels(area))))
        amount = self.patterns["open_text"].fullmatch(label)
        held = label in self.cfg["hold_labels"]
        if button.orange and not amount:
            # 长按时文字右移，让出鼠标和进度环的位置。
            x0, x1 = rules["hold_text_x"]
            area = _scaled_crop(frame, (x0, y0, x1, y1), left, top, width, depth)
            label = compact_text(self.reader.read("hold-button", trim_line(area, white_pixels(area)),
                                                  minimum=rules["hold_min_ocr"]))
            held = held or matches_hold_label(label)
            row = _scaled_crop(frame, rules["upgrade_area"], (left + right) // 2, top, height, depth)
            # 长按时只从带有「升级」字样的一行取数量。
            upgrade_label = compact_text(self.reader.read(
                "upgrade", trim_line(row, white_pixels(row, rules["upgrade_white"])), minimum=rules["upgrade_min_ocr"]
            ))
            upgrade = self.patterns["hold_text"].fullmatch(upgrade_label)
            if upgrade:
                amount, held = upgrade, True
        quantity = int(next(group for group in amount.groups() if group)) if amount else None
        # 白边仍在但一帧没有读到文字时，沿用尚未过期的数量。
        selection_changed = not button.orange and bool(label) and amount is None and not held
        return Screen("chooser", quantity, self._pack_type(frame, button), held,
                      selection_changed=selection_changed)

    def read(self, frame):
        self.reader.release_if_idle()
        if frame is None or min(frame.shape[:2]) < self.cfg["frame"]["min_side"]:
            return Screen("other")
        height, width = frame.shape[:2]
        ref_width, ref_height = self.cfg["reference"]
        ref_aspect = ref_width / ref_height
        if abs(width / height - ref_aspect) < self.cfg["frame"]["aspect_tolerance"]:
            scores = self.scores(frame)
            nearest = max(scores, key=scores.get)
            if scores[nearest] >= self.cfg["min_anchor"]:
                if nearest == "chooser":
                    return self._chooser(frame, find_button(frame))
                return Screen(nearest, heirloom=has_heirloom(frame, nearest, self.reader, self.cfg))
        if self._menu(frame):
            return Screen("outside")
        safe_left = max(0, (width - round(height * ref_aspect)) // 2)
        left_page = self._title(frame, 0)
        if left_page == "chooser":
            return self._chooser(frame, find_button(frame))
        safe_page = self._title(frame, safe_left) if safe_left else left_page
        if "batch" in (safe_page, left_page):
            return Screen("batch", heirloom=has_heirloom(frame, "batch", self.reader, self.cfg))
        if safe_page == "chooser":
            return self._chooser(frame, find_button(frame))
        if self._single(frame):
            return Screen("single", heirloom=has_heirloom(frame, "single", self.reader, self.cfg))
        return Screen("other")
