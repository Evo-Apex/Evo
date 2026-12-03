"""从游戏截图识别开箱选择页、开箱数量与类型，以及奖励页。"""

import base64
import hashlib
import io
import json
import math
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import ocr
from paths import CONFIG_DIR, data_relative


@cache
def load_packs_config():
    """读取开箱的画面规则和参照模板。"""
    return json.loads((CONFIG_DIR / "packs.json").read_text(encoding="utf-8"))


UNKNOWN = load_packs_config()["unknown_type"]


@dataclass(frozen=True)
class Screen:
    page: str
    quantity: int | None = None
    pack_type: str = UNKNOWN
    holding: bool = False
    selection_changed: bool = False
    heirloom: bool = False


@dataclass(frozen=True)
class Button:
    left: int
    top: int
    right: int
    bottom: int
    orange: bool


def compact_text(text):
    # 去掉左上角 cl_showpos 等叠加点导致的拉丁字母变音附标（如 Ä -> A），不改动中文与全角标点。
    clean = "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch))
    return "".join(clean.split()).upper()


def matches_hold_label(label):
    cfg = load_packs_config()
    *chinese_labels, english_label = cfg["hold_labels"]
    rules = cfg["hold_fuzzy"]
    if label in cfg["hold_labels"]:
        return True
    if (any(word in label for word in rules["english_words"])
            and SequenceMatcher(None, label, english_label).ratio() >= rules["english_min"]):
        return True
    return any(
        label.endswith(target[-1])
        and (label.startswith(tuple(rules["chinese_prefixes"])) or label.endswith(target[1:]))
        and SequenceMatcher(None, label, target).ratio() >= rules["chinese_min"]
        for target in chinese_labels
    )


def crop_pixels(frame, left, top, right, bottom):
    """把坐标裁到画面内，避免负坐标从画面末尾开始取。"""
    height, width = frame.shape[:2]
    return frame[max(0, min(height, top)):max(0, min(height, bottom)),
                 max(0, min(width, left)):max(0, min(width, right))]


def _scaled_crop(frame, bounds, x, y, scale_x, scale_y):
    left, top, right, bottom = bounds
    return crop_pixels(frame, x + round(left * scale_x), y + round(top * scale_y),
                       x + round(right * scale_x), y + round(bottom * scale_y))


def _within(value, bounds, scale=1):
    return bounds[0] * scale <= value <= bounds[1] * scale


def fingerprint(frame, bounds):
    cfg = load_packs_config()
    height, width = frame.shape[:2]
    ref_width, ref_height = cfg["reference"]
    patch = _scaled_crop(frame, bounds, 0, 0, width / ref_width, height / ref_height)
    rules = cfg["fingerprint"]
    if not patch.size:
        return np.zeros(tuple(reversed(rules["size"])), dtype=np.uint8)
    patch = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    patch = cv2.resize(patch, tuple(rules["size"]), interpolation=cv2.INTER_AREA)
    edges = cv2.subtract(patch, cv2.GaussianBlur(patch, (0, 0), rules["blur_sigma"]))
    return np.minimum(edges.astype(np.int16) * rules["edge_gain"], 255).astype(np.uint8)


def white_pixels(image, level=None):
    if not image.size:
        return np.empty(image.shape[:2], dtype=np.uint8)
    if level is None:
        level = load_packs_config()["colors"]["white"]
    return cv2.inRange(image, (level, level, level), (255, 255, 255))


def _color_mask(image, bounds):
    if not image.size:
        return np.empty(image.shape[:2], dtype=np.uint8)
    return cv2.inRange(image, tuple(bounds[0]), tuple(bounds[1]))


def trim_line(image, mask):
    if not image.size:
        return image
    points = cv2.findNonZero(mask)
    if points is None:
        return image[:0]
    x, y, width, height = cv2.boundingRect(points)
    return image[y:y + height, x:x + width]


def _boxes(mask):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return map(cv2.boundingRect, contours)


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
    white = white_pixels(reduced, rules["white"])
    orange = _color_mask(reduced, colors["button_orange"])
    border = cv2.morphologyEx(white | orange, cv2.MORPH_CLOSE, np.ones((1, rules["close_width"]), np.uint8))
    unit = height * scale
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


class LineReader:
    """复用 Evo 的 OCR，只识别已经裁好的一行文字。"""

    def __init__(self, engine=None, min_ocr=None):
        cfg = load_packs_config()
        self.engine = engine
        self.min_ocr = cfg["min_ocr"] if min_ocr is None else min_ocr
        self.rules = cfg["line_reader"]
        self.cache = {}

    def warm_up(self):
        self.read("warmup", np.zeros((32, 160, 3), dtype=np.uint8))
        self.cache.pop("warmup", None)

    def _recognize(self, name, image):
        if not image.size:
            return []
        height, width = image.shape[:2]
        target = self.rules["height"]
        scale = target / height
        prepared = cv2.resize(image, (max(1, round(width * scale)), target),
                              interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        vertical, horizontal = self.rules["vertical_padding"], self.rules["horizontal_padding"]
        prepared = cv2.copyMakeBorder(prepared, vertical, vertical, horizontal, horizontal, cv2.BORDER_CONSTANT)
        gray = cv2.cvtColor(prepared, cv2.COLOR_BGR2GRAY)
        previous = self.cache.get(name)
        if (previous is not None and gray.shape == previous[0].shape
                and cv2.mean(cv2.absdiff(gray, previous[0]))[0] < self.rules["cache_diff"]):
            return previous[1]
        if self.engine is None:
            self.engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
        parts = self._parts(self.engine(prepared))
        self.cache[name] = (gray, parts)
        return parts

    def read(self, name, image, *, minimum=None, keep_spaces=False):
        parts = self._recognize(name, image)
        if not parts:
            return ""
        minimum = self.min_ocr if minimum is None else minimum
        scores = [score for _, score in parts if score is not None]
        if min(scores, default=0.0) >= minimum:
            label = " ".join(text for text, _ in parts)
            return label if keep_spaces else "".join(label.split())
        return ""

    def read_suffixes(self, name, image, *, minimum=None):
        """返回整行及去掉左侧低置信杂字（如 cl_showpos）后达到置信度门槛的紧凑文本。"""
        parts = self._recognize(name, image)
        if not parts:
            return []
        minimum = self.min_ocr if minimum is None else minimum
        found = []
        for start in range(len(parts)):
            tail = parts[start:]
            scores = [score for _, score in tail if score is not None]
            if min(scores, default=0.0) >= minimum:
                found.append("".join("".join(text.split()) for text, _ in tail))
        return found

    @staticmethod
    def _parts(recognized):
        """提取按横坐标排序的 Det 框文本和有效置信度。"""
        if recognized is None or recognized.txts is None:
            return []
        texts, scores = recognized.txts, recognized.scores
        boxes = getattr(recognized, "boxes", None)
        order = range(len(texts))
        if boxes is not None and len(boxes) == len(texts):
            order = sorted(order, key=lambda i: float(np.min(np.asarray(boxes[i])[:, 0])))
        parts = []
        for i in order:
            label = (texts[i] or "").strip()
            if not label:
                continue
            score = scores[i] if scores is not None and i < len(scores) else None
            valid = float(score) if score is not None and math.isfinite(score) and 0 <= score <= 1 else None
            parts.append((label, valid))
        return parts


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
                line = cv2.cvtColor(line_mask, cv2.COLOR_GRAY2BGR)
                for raw in self.reader.read_suffixes(("title", offset, spacing), trim_line(line, line_mask),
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
                title = rules["activity_prefixes"][activity["game"].upper()]
                return f"《{title}》| {name}" if activity["bracket"] else f"{title} | {name}"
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

    def _has_heirloom(self, frame, page):
        rules = self.cfg["heirloom"]
        height, width = frame.shape[:2]
        ref_width, ref_height = self.cfg["reference"]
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
                label = compact_text(self.reader.read(("heirloom", page, anchor, i), line, minimum=rules["min_ocr"]))
                if any(word in label for word in rules["keywords"]):
                    return True
                if label and label not in rules["mythic_words"]:
                    labels.append(label)
            # 币种与碎片有时会落在不同的识别框或文字行里。
            if (any(word in label for word in rules["currency_words"] for label in labels)
                    and any(word in label for word in rules["shard_words"] for label in labels)):
                return True
        return False

    def read(self, frame):
        engine = self.reader.engine
        if isinstance(engine, ocr.LazyEngine):
            engine.release_if_idle()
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
                return Screen(nearest, heirloom=self._has_heirloom(frame, nearest))
        if self._menu(frame):
            return Screen("outside")
        safe_left = max(0, (width - round(height * ref_aspect)) // 2)
        left_page = self._title(frame, 0)
        if left_page == "chooser":
            return self._chooser(frame, find_button(frame))
        safe_page = self._title(frame, safe_left) if safe_left else left_page
        if "batch" in (safe_page, left_page):
            return Screen("batch", heirloom=self._has_heirloom(frame, "batch"))
        if safe_page == "chooser":
            return self._chooser(frame, find_button(frame))
        if self._single(frame):
            return Screen("single", heirloom=self._has_heirloom(frame, "single"))
        return Screen("other")


def save_receipt_webp(frame, folder, max_width=960, quality=72) -> str | None:
    """原子保存开箱凭证，内容相同的 WebP 共用同一个文件。"""
    if frame is None or not frame.size:
        return None
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=quality)
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{digest[:32]}.webp"
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as file:
            tmp = Path(file.name)
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return data_relative(path)
