"""验证总结页自动定位和试读，所有测试图均为程序合成测试图。"""

import ctypes
import json
import subprocess
import sys
import unittest
from ctypes import wintypes
from time import perf_counter
from unittest.mock import patch

from fake_game import CODE  # 先设置项目代码路径

import cv2
import numpy as np

import game_lang
import ocr
from ui_calibration import image_to_normalized, normalized_to_image, official_summary_boxes, roi_iou
from ui_calibration import auto_calibrate
from ui_calibration.anchors import (TextLine, detect_content_rect, enclosing_box, fitted_anchor, locate_text_anchor,
                                   search_template_anchor, window)
from ui_calibration.auto_calibrate import auto_calibrate_summary, merge_auto_with_confirmed, recalibrate_summary_field

_VALUES = {"placement": 4, "squad_kills": 8, "kda": (3, 2, 5), "damage": 1250,
           "survival_time": "12:34", "revives": 1, "respawns": 2, "player_name": "EvoTest"}
_TEXT = {"placement": "#4", "squad_kills": "8", "kda": "3/2/5", "damage": "1250",
         "survival_time": "12:34", "revives": "1", "respawns": "2", "player_name": "EvoTest"}
_LANG_TEXT = {"en": ("Kills / Assists", "SQUAD ELIMINATED", "CHAMPION"),
              "zh-CN": ("击杀 / 助攻", "全军覆没", "捍卫者"),
              "zh-TW": ("擊殺 / 助攻", "小隊全滅", "冠軍")}


def draw_cjk(text, width, height, pixels):
    """用 Windows 字体生成测试字图，只绘制到测试进程自己的内存。"""
    gdi = ctypes.windll.gdi32
    signatures = {
        "CreateCompatibleDC": ([wintypes.HDC], wintypes.HDC),
        "CreateDIBSection": ([wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p,
                              wintypes.HANDLE, wintypes.DWORD], wintypes.HBITMAP),
        "SelectObject": ([wintypes.HDC, wintypes.HANDLE], wintypes.HANDLE),
        "DeleteObject": ([wintypes.HANDLE], wintypes.BOOL), "DeleteDC": ([wintypes.HDC], wintypes.BOOL),
        "CreateFontW": ([ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR], wintypes.HFONT),
        "SetTextColor": ([wintypes.HDC, wintypes.COLORREF], wintypes.COLORREF),
        "SetBkMode": ([wintypes.HDC, ctypes.c_int], ctypes.c_int),
    }
    for name, (args, result) in signatures.items():
        method = getattr(gdi, name)
        method.argtypes, method.restype = args, result
    draw = ctypes.windll.user32.DrawTextW
    draw.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
    draw.restype = ctypes.c_int
    dc = gdi.CreateCompatibleDC(None)
    # 32 位顶端朝上的 DIB，背景与测试图一致。
    info = (ctypes.c_int32 * 10)(40, width, -height, 32 << 16 | 1, 0, 0, 0, 0, 0, 0)
    address = ctypes.c_void_p()
    bitmap = gdi.CreateDIBSection(dc, info, 0, ctypes.byref(address), None, 0)
    font = gdi.CreateFontW(-pixels, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft YaHei")
    old_bitmap, old_font = gdi.SelectObject(dc, bitmap), gdi.SelectObject(dc, font)
    try:
        if not (address.value and old_bitmap and old_font):
            raise RuntimeError("无法创建测试用的内存字图")
        buffer = (ctypes.c_uint8 * (width * height * 4)).from_address(address.value)
        canvas = np.ctypeslib.as_array(buffer).reshape(height, width, 4)
        canvas[:] = 38
        gdi.SetBkMode(dc, 1)
        gdi.SetTextColor(dc, 0xF4F4F4)
        draw(dc, text, len(text), ctypes.byref(wintypes.RECT(0, 0, width, height)), 0x25)
        gdi.GdiFlush()
        return canvas[..., :3].copy()
    finally:
        gdi.SelectObject(dc, old_font)
        gdi.SelectObject(dc, old_bitmap)
        gdi.DeleteObject(font)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


def draw_text(img, roi, text, scale=0.9):
    x, y, w, h = roi
    if not text.isascii():
        img[y:y + h, x:x + w] = draw_cjk(text, w, h, round(25 * scale))
        return
    font = cv2.FONT_HERSHEY_SIMPLEX
    thickness = 1 if scale < 0.8 else 2
    (tw, th), _ = cv2.getTextSize(text, font, scale, thickness)
    cv2.putText(img, text, (x + (w - tw) // 2, y + (h + th) // 2), font, scale,
                (244, 244, 244), thickness, cv2.LINE_AA)


def summary_image(size=(1920, 1080), language="en", aspect=None, content=None, *,
                  center=(1, 1, 61, 43), right=(1, 1, -35, -19), banner=(22, 28),
                  missing=(), duplicate=False, champion=False, right_labels=False, squad_value=None,
                  alternate_title=False):
    """合成一张有三组独立几何真值的图，参照图也由程序绘制。"""
    width, height = size
    content = content or (0, 0, width, height)
    cx, cy, cw, ch = content
    bars = (cx / width, cy / height, (width - cx - cw) / width, (height - cy - ch) / height)
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[cy:cy + ch, cx:cx + cw] = 38
    entries = official_summary_boxes(size, language, aspect, bars)
    pred = {name: info["pixel_roi"] for name, info in entries.items()}
    title, eliminated, win = _LANG_TEXT[language]
    spec = game_lang.load("screens.json", language)["screens"]["summary"]
    tx, ty, tw, th = spec["template_box"]
    x0, y0, sx, sy = entries["screen_summary"]["base_transform"]
    left, top = round(x0 + tx * sx), round(y0 + ty * sy)
    template_prediction = left, top, round(x0 + (tx + tw) * sx) - left, round(y0 + (ty + th) * sy) - top
    reference = np.full((th, tw, 3), 38, dtype=np.uint8)
    draw_text(reference, (0, 0, tw, th), title, 0.72 if language == "en" else 0.82)
    rendered_title = reference
    if alternate_title:
        rendered_title = np.full_like(reference, 38)
        cv2.putText(rendered_title, title, (6, 17), cv2.FONT_HERSHEY_DUPLEX, 0.60, (244, 244, 244), 1, cv2.LINE_AA)

    def transform(box, origin, parameters):
        x, y, w, h = box
        px, py = origin
        sx, sy, dx, dy = parameters
        a, b = px + (x - px) * sx + dx, py + (y - py) * sy + dy
        return round(a), round(b), round(a + w * sx) - round(a), round(b + h * sy) - round(b)

    sx, sy, dx, dy = center
    center = round(template_prediction[2] * sx) / template_prediction[2], round(template_prediction[3] * sy) / template_prediction[3], dx, dy
    right_origin = pred["placement"][:2]
    truth = {name: transform(box, right_origin, right) if name in ("placement", "squad_kills") else
             transform(box, box[:2], (1, 1, *banner)) if name == "banner" else
             transform(box, (left, top), center) for name, box in pred.items()}

    x, y, w, h = transform(template_prediction, (left, top), center)
    resized = cv2.resize(rendered_title, (w, h), interpolation=cv2.INTER_LINEAR)
    image[y:y + h, x:x + w] = resized
    if duplicate:
        image[y:y + h, x - w - 10:x - 10] = resized

    for name, text in {**_TEXT, "banner": win if champion else eliminated}.items():
        if name in missing:
            continue
        roi = truth[name]
        if name == "squad_kills" and squad_value is not None:
            text = str(squad_value)
        if right_labels and name in ("placement", "squad_kills"):
            x, y, w, h = roi
            label = "PLACEMENT" if name == "placement" else "SQUAD KILLS"
            draw_text(image, (x, y, w, h // 2), label, 0.6)
            roi = x, y + h // 2, w, h - h // 2
        draw_text(image, roi, text, 1.15 if name == "banner" else 0.98)
    return image, cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY), truth, template_prediction, content


def metrics(label, result, truth, seconds):
    ious = {} if result.profile is None else {
        name: roi_iou(normalized_to_image(result.profile.fields[name].normalized_roi, result.profile.resolution), box)
        for name, box in truth.items()}
    readings = {name: (read["value"], read["status"]) for name, read in result.validation.get("fields", {}).items()
                if name in ("placement", "kda", "damage")}
    values = ", ".join(f"{name}={iou:.3f}" for name, iou in ious.items())
    print(f"{label} | {result.mode} | {seconds * 1000:.0f} ms | IoU {values or '—'} | {readings}", flush=True)
    return ious


class AnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cv2.setNumThreads(1)
        cls.engine = staticmethod(ocr.create_engine(ocr.SMALL_CROP_PARAMS))

    def calibrate(self, label, fixture, language="en", aspect=None, **kwargs):
        frame, template, truth, _, _ = fixture
        with patch("screens.load_template", return_value=template):
            start = perf_counter()
            result = auto_calibrate_summary(frame, self.engine, language, aspect, **kwargs)
        return result, metrics(label, result, truth, perf_counter() - start)

    def test_resolutions_and_independent_groups(self):
        cases = [
            ("1920×1080 16:9", (1920, 1080), None, None, (1, 1, 61, 43), (1, 1, -35, -19), False),
            ("2560×1440 16:9", (2560, 1440), None, None, (1.12, 1.12, 81, 46), (1, 1, -43, 24), False),
            ("2560×1600 16:10", (2560, 1600), None, None, (1, 1, -70, 54), (1, 1, -35, 16), False),
            ("3440×1440 21:9", (3440, 1440), None, None, (0.91, 0.91, 90, -57), (1, 1, 65, -27), False),
            ("3440×1440 左右黑边", (3440, 1440), None, (440, 0, 2560, 1440), (1, 1, -43, 52), (1, 1, -38, -26), False),
            ("1920×1440 官方黑边", (1920, 1440), None, (0, 120, 1920, 1200), (1, 1, 45, -53), (1, 1, -48, 17), False),
            ("1920×1440 非标准黑边", (1920, 1440), None, (0, 180, 1920, 1080), (1, 1, 53, 41), (1, 1, -38, 22), False),
            ("2560×1440 4:3 拉伸与独立偏移", (2560, 1440), 4 / 3, None, (1.16, 0.86, 65, -43),
             (0.89, 1.17, 28, 31), True),
        ]
        for name, size, aspect, content, center, right, labels in cases:
            with self.subTest(name=name):
                fixture = summary_image(size, aspect=aspect, content=content, center=center, right=right, right_labels=labels)
                result, ious = self.calibrate(name, fixture, aspect=aspect)
                self.assertEqual(result.content_rect, fixture[-1])
                self.assertEqual(result.bars is None, content is None)
                self.assertEqual(result.mode, "auto", (result.warnings, result.anchors))
                self.assertEqual((result.profile.verified, result.profile.source), (True, "auto"))
                self.assertEqual(result.validation["problems"], [])
                self.assertTrue(all(iou >= 0.85 for iou in ious.values()), ious)
                reads = result.validation["fields"]
                self.assertEqual({n: (reads[n]["value"], reads[n]["status"]) for n in _VALUES},
                                 {n: (value, "ok") for n, value in _VALUES.items()})
                card, right_match = (result.anchors[group] for group in ("center_card", "top_right"))
                self.assertAlmostEqual(card["dy"], center[3], delta=2)
                self.assertAlmostEqual(right_match["dy"], right[3], delta=6)
                if labels:
                    self.assertGreater(abs(card["scale_x"] - card["scale_y"]), 0.2)
                    self.assertGreater(abs(right_match["scale_x"] - right_match["scale_y"]), 0.15)
                for field in result.profile.fields.values():
                    self.assertEqual(len(field.anchor_offset), 2)
                json.dumps(result.to_dict(), ensure_ascii=False, allow_nan=False)

    def test_localized_keywords(self):
        for language in _LANG_TEXT:
            with self.subTest(language=language):
                result, ious = self.calibrate(language, summary_image(language=language), language)
                self.assertEqual(result.mode, "auto", (result.warnings, result.anchors))
                self.assertTrue(all(iou >= 0.85 for iou in ious.values()), ious)
                self.assertTrue(result.anchors["center_card"]["ocr_verified"])

    def test_template_ambiguity_and_flat(self):
        image, template, _, box, _ = summary_image(duplicate=True)
        started = perf_counter()
        match = search_template_anchor(image, template, box)
        print(f"双模板峰 | {match.score:.3f}/{match.second_score:.3f} | {(perf_counter() - started) * 1000:.0f} ms", flush=True)
        self.assertTrue(match.found and match.ambiguous)
        self.assertLess(match.score - match.second_score, 0.06)
        self.assertFalse(search_template_anchor(np.zeros_like(image), template, box).found)
        self.assertFalse(search_template_anchor(image, np.zeros_like(template), box).found)
        result, _ = self.calibrate("双模板候选", summary_image(duplicate=True))
        self.assertEqual((result.mode, result.profile.verified), ("assisted", False))
        self.assertTrue(result.anchors["center_card"]["ambiguous"])
        self.assertIn("screen_summary", result.uncertain_fields)

    def test_ocr_fallback_and_ambiguity(self):
        fixture = summary_image(alternate_title=True)
        frame, template, _, predicted, _ = fixture
        start = perf_counter()
        found = locate_text_anchor(frame, self.engine, predicted, ("Kills", "Assists"), search_region=(580, 330, 420, 145),
                                   reference_box=predicted)
        self.assertTrue(found.ocr_verified and not found.ambiguous, found)
        self.assertGreater(found.dx, 40)
        self.assertGreater(found.dy, 25)
        self.assertNotEqual(found.scale_x, 1)
        print(f"文字回退 | {found.ocr_text} | {(perf_counter() - start) * 1000:.0f} ms | {found.box}", flush=True)
        frame, _, _, predicted, _ = summary_image(duplicate=True)
        found = locate_text_anchor(frame, self.engine, predicted, ("Kills", "Assists"), search_region=(540, 320, 590, 150))
        self.assertTrue(found.ocr_verified and found.ambiguous, found)
        # 禁用模板，确认完整流程仍能用文字锚点给出候选框。
        with patch("screens.load_template", return_value=np.zeros_like(template)):
            result = auto_calibrate_summary(fixture[0], self.engine, "en")
        self.assertIn(result.mode, ("auto", "assisted"))
        self.assertEqual(result.anchors["center_card"]["method"], "ocr_fallback")

    def test_incomplete_crosscheck_and_champion(self):
        occluded = summary_image()
        x, y, w, h = occluded[2]["damage"]
        occluded[0][y:y + h, x:x + w] = 11
        for label, missing, fixture in (("遮挡伤害", "damage", occluded),
                                         ("名次未滑入", "placement", summary_image(missing=("placement",)))):
            with self.subTest(label=label):
                result, _ = self.calibrate(label, fixture)
                self.assertEqual((result.mode, result.profile.verified), ("assisted", False))
                self.assertIn(missing, result.uncertain_fields)
        result, _ = self.calibrate("小队击杀冲突", summary_image(squad_value=2))
        self.assertEqual(result.mode, "assisted")
        self.assertEqual(result.validation["problems"], ["击杀数 3 大于小队总击杀 2"])
        self.assertTrue({"kda", "squad_kills"} <= set(result.uncertain_fields))
        result, _ = self.calibrate("冠军无右上角", summary_image(champion=True, missing=("placement", "squad_kills")))
        self.assertEqual(result.mode, "auto", result.warnings)
        self.assertEqual(result.validation["champion_placement"], 1)
        self.assertEqual(result.validation["problems"], [])
        self.assertFalse(result.profile.fields["placement"].verified)
        result, _ = self.calibrate("冠军与名次冲突", summary_image(champion=True))
        self.assertEqual(result.mode, "assisted")
        self.assertIn("placement", result.uncertain_fields)

    def test_numeric_distractor_does_not_supply_placement(self):
        fixture = summary_image(missing=("placement",))
        draw_text(fixture[0], fixture[2]["placement"], "BATTLE PASS 4", 0.7)
        result, _ = self.calibrate("右上角干扰数字", fixture)
        self.assertEqual(result.validation["fields"]["placement"]["status"], "ok")
        self.assertEqual(result.mode, "assisted")
        self.assertIn("placement", result.uncertain_fields)

    def test_stretched_english_banner_is_read_in_full(self):
        fixture = summary_image(missing=("banner",))
        image, _, boxes, _, _ = fixture
        x, y, w, h = boxes["banner"]
        # OCR 搜索窗仍能看到整行，但原预测框会切掉左右两端。
        banner = np.full((h, w, 3), 38, dtype=np.uint8)
        text = "SQUAD ELIMINATED"
        (text_width, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1, 2)
        draw_text(banner, (0, 0, w, h), text, 0.85 * w / text_width)
        image[y:y + h, x - w // 4:x - w // 4 + w * 3 // 2] = cv2.resize(banner, (w * 3 // 2, h))
        result, _ = self.calibrate("横向拉伸的英文横幅", fixture)
        self.assertEqual(result.mode, "auto", result.warnings)
        read = result.validation["fields"]["banner"]
        self.assertGreater(read["pixel_roi"][2], w)
        self.assertEqual((read["raw"], read["value"], read["status"]), ("SQUAD ELIMINATED", False, "ok"))

    def test_second_place_match_summary_banner_auto(self):
        fixture = summary_image(language="zh-TW", missing=("banner", "placement"))
        draw_text(fixture[0], fixture[2]["banner"], "比賽總結", 1.2)
        draw_text(fixture[0], fixture[2]["placement"], "#2")
        result, _ = self.calibrate("第二名比赛总结", fixture, "zh-TW")
        self.assertEqual(result.mode, "auto", result.warnings)
        fields = result.validation["fields"]
        self.assertEqual(fields["placement"]["value"], 2)
        self.assertEqual((fields["banner"]["value"], fields["banner"]["display_value"]), (False, "比赛总结"))

    def test_squad_kills_recheck_requires_unique_matching_local_number(self):
        fixture = summary_image()
        image = fixture[0]
        boxes = official_summary_boxes(image.shape[1::-1], "en")
        big = enclosing_box([boxes[name]["pixel_roi"] for name in ("placement", "squad_kills")])
        wide = window(big, image.shape[1::-1], big[2] * 0.32, big[3] * 0.8)
        read_lines = auto_calibrate.read_text_lines

        for local, recovered in ((("8",), True), ((), False), (("7",), False), (("8", "7"), False),
                                 (("BATTLE PASS 8",), False)):
            regions = []

            def recheck(engine, image, region):
                if region == wide:
                    return [line for line in read_lines(engine, image, region) if line.text.strip() != "8"]
                x, y, w, h = region
                if x > wide[0]:
                    regions.append(region)
                    return [TextLine(word, 0.99, (x + w / 2 - 10, y + h / 2 - 8, 20, 16)) for word in local]
                return read_lines(engine, image, region)

            with self.subTest(local=local), patch.object(auto_calibrate, "read_text_lines", side_effect=recheck):
                result, _ = self.calibrate("宽窗漏读小队击杀", fixture)
                self.assertEqual(len(regions), 1)
                self.assertEqual(result.validation["fields"]["squad_kills"]["value"], 8)
                self.assertEqual(result.mode, "auto" if recovered else "assisted", result.warnings)
                self.assertEqual("squad_kills" in result.uncertain_fields, not recovered)

    def test_rejects_wrong_page(self):
        fixture = summary_image()
        blank = np.zeros_like(fixture[0])
        noise = np.random.default_rng(42).integers(0, 256, blank.shape, dtype=np.uint8)
        lobby = np.full_like(blank, 46)
        for box, txt in [((740, 370, 220, 45), "RANKED MATCH"), ((1420, 145, 190, 85), "BATTLE PASS 4"),
                         ((1710, 155, 170, 70), "8"), ((750, 470, 170, 42), "1250")]:
            draw_text(lobby, box, txt)
        for label, img in [("纯黑", blank), ("随机噪声", noise), ("干扰文本", lobby), ("空图", blank[:0])]:
            with self.subTest(label=label):
                result, _ = self.calibrate(label, (img, *fixture[1:]))
                self.assertEqual((result.mode, result.profile), ("failed", None), result.anchors)
        self.assertEqual(detect_content_rect(blank, 4 / 3), ((0, 0, 1920, 1080), None))

    def test_black_bars_need_content_and_symmetry(self):
        blank = np.zeros((300, 600, 3), dtype=np.uint8)
        blank[40:260] = 38
        blank[3, :80] = 50  # 少量像素干扰不改变黑带边界。
        self.assertEqual(detect_content_rect(blank)[0], (0, 40, 600, 220))
        blank[260:275] = 38  # 只有一对边且宽度相差明显，无法确认有黑边。
        self.assertEqual(detect_content_rect(blank), ((0, 0, 600, 300), None))
        blank[:] = 0
        blank[40:260, 270:290] = 38
        self.assertEqual(detect_content_rect(blank), ((0, 0, 600, 300), None))

    def test_black_bars_keep_independent_edges_and_dark_content(self):
        img = np.zeros((1438, 3438, 3), dtype=np.uint8)
        img[:, 235:3200] = 38
        img[:45, 190:230] = 120
        img[-44:, 3200:3430] = 120
        self.assertEqual(detect_content_rect(img)[0], (235, 0, 2965, 1438))

        img = np.zeros((1440, 1920, 3), dtype=np.uint8)
        img[180:1248] = 38
        img[1243:1248] = 0
        img[1243:1248, 600:820] = 38  # 暗内容在底部接着黑边，仅有较弱的信号。
        for aspect in (None, 4 / 3, 16 / 9):
            self.assertEqual(detect_content_rect(img, aspect)[0], (0, 180, 1920, 1080))

        img = np.zeros((1080, 1920, 3), dtype=np.uint8)
        img[50:1040, 74:1834] = 38
        self.assertEqual(detect_content_rect(img)[0], (74, 50, 1760, 990))
        img[1026:1040] = 0
        img[1026:1030, 600:820] = 38
        self.assertEqual(detect_content_rect(img)[0], (74, 50, 1760, 980))
        # 渐亮渐暗的过渡没有硬边。
        img[:] = np.minimum(38, np.minimum(np.arange(1080), np.arange(1079, -1, -1)) // 4)[:, None, None]
        self.assertEqual(detect_content_rect(img), ((0, 0, 1920, 1080), None))

    def test_right_labels_on_same_row_and_fit_diagnostics(self):
        frame, _, boxes, _, _ = summary_image(language="zh-CN")
        cfg = game_lang.load("summary.json", "zh-CN")
        px, py = auto_calibrate._center(boxes["placement"])
        sx, sy = auto_calibrate._center(boxes["squad_kills"])
        number_lines = [TextLine("第 4", 0.99, (px - 20, py - 11, 40, 22)),
                        TextLine("8", 0.99, (sx - 10, sy - 11, 20, 22))]
        labels = [TextLine("小队总击杀", 0.99, (sx - 144, sy - 12, 110, 22))]
        with patch.object(auto_calibrate, "read_text_lines", return_value=[*number_lines, *labels]):
            anchor, values = auto_calibrate._right_anchor(frame, self.engine, boxes, cfg)
        self.assertEqual(values, {"placement": 4, "squad_kills": 8})
        self.assertEqual((anchor.scale_y, anchor.ambiguous, anchor.fit_issue), (1.0, False, None))

        label_above = TextLine("小队总击杀", 0.99, (sx - 55, sy - 26, 110, 14))
        with patch.object(auto_calibrate, "read_text_lines", return_value=[*number_lines, label_above]):
            anchor, _ = auto_calibrate._right_anchor(frame, self.engine, boxes, cfg)
        self.assertFalse(anchor.ambiguous)
        self.assertEqual(anchor.fit_issue, "缩放比例异常，请复核")

        second_value = TextLine("7", 0.99, (sx + 34, sy - 11, 20, 22))
        with patch.object(auto_calibrate, "read_text_lines", return_value=[*number_lines, second_value]):
            anchor, _ = auto_calibrate._right_anchor(frame, self.engine, boxes, cfg)
        self.assertTrue(anchor.ambiguous)
        self.assertIsNone(anchor.fit_issue)

    def test_quantized_card_anchor_repairs_clipped_respawns(self):
        fixture = summary_image(language="zh-CN", center=(1, 0.75, 0, 39), missing=("respawns",))
        x, y, w, _ = fixture[2]["respawns"]
        draw_text(fixture[0], (x, y, w, 16), "0", 0.66)
        ax, ay, _, ah = fixture[3]
        quantized = fitted_anchor("center_card", fixture[3], ax, ay + 39, 1, (round(ah * 0.75) + 1) / ah, score=0.95)
        with patch.object(auto_calibrate, "search_template_anchor", return_value=quantized):
            with patch.object(auto_calibrate, "_refine_card_readings", return_value=False):
                uncorrected, _ = self.calibrate("中卡模板高一像素", fixture, "zh-CN")
            repaired, ious = self.calibrate("重生数字纠偏", fixture, "zh-CN")
        before = uncorrected.validation["fields"]["respawns"]
        after = repaired.validation["fields"]["respawns"]
        self.assertIn(before["status"], ("parse_fail", "low_score", "not_found"))
        self.assertEqual((after["value"], after["status"]), (0, "ok"))
        self.assertGreaterEqual(ious["respawns"], 0.85)
        self.assertEqual(after["pixel_roi"][0::2], before["pixel_roi"][0::2])
        for name in ("damage", "survival_time", "revives"):
            self.assertEqual(repaired.validation["fields"][name]["pixel_roi"],
                             uncorrected.validation["fields"][name]["pixel_roi"])

    def test_one_field_and_confirmed_merge(self):
        fixture = summary_image()
        image, _, truth, _, _ = fixture
        baseline, _ = self.calibrate("合并基线", fixture, profile_id="known")
        self.assertEqual(baseline.mode, "auto")
        old = baseline.profile
        before = old.fields["damage"].to_dict()
        x, y, w, h = truth["damage"]
        shifted = x + 34, y + 13, w, h
        image[y:y + h, x:x + w] = 38
        draw_text(image, shifted, "1250")
        timer = perf_counter()
        repaired = recalibrate_summary_field(image, "damage", (x, y, w, h), self.engine, "en")
        iou = roi_iou(repaired["pixel_roi"], shifted)
        print(f"单区域伤害 | IoU {iou:.3f} | {repaired['reading']['value']} | {(perf_counter()-timer)*1000:.0f} ms", flush=True)
        self.assertTrue(repaired["ok"] and repaired["verified"], repaired)
        self.assertEqual((repaired["reading"]["value"], repaired["anchor"]), (1250, "center_card"))
        self.assertGreaterEqual(iou, 0.85)
        self.assertEqual(old.fields["damage"].to_dict(), before)

        field = old.fields["damage"]
        field.user_confirmed = True
        field.source = "manual"
        field.normalized_roi = image_to_normalized(repaired["pixel_roi"], old.resolution)
        field.base_roi = repaired["base_roi"]
        saved = old.to_dict()
        shifted_fixture = image, fixture[1], {**truth, "damage": shifted}, fixture[3], fixture[4]
        result, _ = self.calibrate("合并确认框", shifted_fixture, existing_profile=old)
        self.assertEqual(result.profile.profile_id, "known")
        self.assertEqual(result.profile.fields["damage"].to_dict(), saved["fields"]["damage"])
        self.assertEqual(result.preserved_fields, ["damage"])
        self.assertEqual(result.profile.source, "assisted")
        self.assertEqual(result.validation["fields"]["damage"]["value"], 1250)
        self.assertEqual(old.to_dict(), saved)

    def test_saved_and_unsaved_confirmation_precedence(self):
        """合成测试图覆盖已保存确认、画布确认优先、解锁和强制覆盖。"""
        fixture = summary_image()
        baseline, _ = self.calibrate("合成测试图 · 自动基线", fixture)
        original = baseline.profile.fields["damage"]
        old, _ = merge_auto_with_confirmed(None, baseline)
        field = old.fields["damage"]
        field.user_confirmed = True
        field.source = "manual"
        field.verified = True
        field.normalized_roi = image_to_normalized((20, 20, 90, 30), old.resolution)
        old_data = old.to_dict()

        saved, _ = self.calibrate("合成测试图 · 保留已保存但读不到的框", fixture, existing_profile=old)
        self.assertEqual(saved.preserved_fields, ["damage"])
        kept = saved.profile.fields["damage"]
        self.assertEqual(kept.to_dict(), {**old_data["fields"]["damage"], "verified": False})
        self.assertEqual(saved.validation["fields"]["damage"]["pixel_roi"], (20, 20, 90, 30))
        self.assertIn("damage", saved.uncertain_fields)
        self.assertTrue(any("已保留人工确认框" in warning for warning in saved.warnings))

        x, y, w, h = fixture[2]["damage"]
        editor_roi = (x + 3, y + 1, w - 3, h - 1)
        for previous in (None, old):
            with self.subTest(saved_profile=previous is not None):
                editor, _ = self.calibrate("合成测试图 · 未保存画布优先", fixture, existing_profile=previous,
                                           confirmed_fields={"damage": editor_roi})
                field = editor.profile.fields["damage"]
                self.assertEqual((field.source, field.user_confirmed, field.verified), ("manual", True, True))
                self.assertEqual(field.normalized_roi, image_to_normalized(editor_roi, old.resolution))
                self.assertEqual(editor.validation["fields"]["damage"]["pixel_roi"], editor_roi)
                self.assertEqual(editor.validation["fields"]["damage"]["value"], 1250)
                self.assertEqual(editor.preserved_fields, ["damage"])

        for params in ({"force_overwrite": True, "confirmed_fields": {"damage": editor_roi}},
                       {"unconfirmed_fields": ["damage"]}):
            result, _ = self.calibrate("合成测试图 · 显式解除保护", fixture, existing_profile=old, **params)
            self.assertEqual(result.profile.fields["damage"], original)
            self.assertEqual(result.preserved_fields, [])
        self.assertEqual(old.to_dict(), old_data)

        for field in old.fields.values():
            field.user_confirmed = True
        merged, preserved = merge_auto_with_confirmed(old, baseline)
        self.assertEqual(merged.source, "manual")
        self.assertEqual(preserved, sorted(old.fields))
        self.assertIsNot(merged.fields["damage"], old.fields["damage"])
        copy, preserved = merge_auto_with_confirmed(old, baseline, force_overwrite=True)
        self.assertEqual((copy, preserved), (baseline.profile, []))
        self.assertIsNot(copy, baseline.profile)
        failed = auto_calibrate_summary(np.zeros_like(fixture[0]))
        self.assertEqual(merge_auto_with_confirmed(old, failed), (None, []))

    def test_imports_are_lazy(self):
        script = ("import sys, evo_app, panel_app, ui_calibration; "
                  "assert not {'ui_calibration.anchors', 'ui_calibration.auto_calibrate'} & sys.modules.keys(); "
                  "import ui_calibration.anchors, ui_calibration.auto_calibrate; "
                  "assert not {'cv2','numpy','rapidocr','onnxruntime','dxcam','ocr'} & sys.modules.keys()")
        subprocess.run([sys.executable, "-c", script], cwd=CODE, check=True)


def main():
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
