"""验证校准坐标在多种宽高比、黑边和浏览器缩放下的换算精度。"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))

import layout
from ui_calibration import (
    CalibrationValidationError, bars_to_content_rect, base_to_image, browser_to_image_point, browser_to_image_rect,
    clamp_pixel_roi, content_rect_to_bars, image_to_base, image_to_browser_rect, image_to_normalized,
    normalized_to_image, roi_center_error, roi_edge_error, roi_iou,
)

BARS_4_3 = (0, 120 / 1440, 0, 120 / 1440)
CASES = (
    ("16:9", (1920, 1080), "top", None, None),
    ("16:9 高分辨率", (2560, 1440), "bottom", None, None),
    ("16:10", (2560, 1600), 0.87, None, None),
    ("4:3 带上下黑边", (1920, 1440), "center", 4 / 3, BARS_4_3),
    ("21:9", (3440, 1440), ("center", "right"), None, None),
    ("4:3 拉伸", (2560, 1440), "bottom", 4 / 3, None),
    ("低分辨率", (960, 540), "top", None, None),
)


class GeometryTests(unittest.TestCase):
    def test_base_and_image(self):
        """与现有截图取整坐标一致，保留精确的双向换算。"""
        box = (100.25, 925.5, 119.75, 13.5)
        for name, (width, height), anchor, aspect, bars in CASES:
            with self.subTest(layout=name):
                options = {"anchor": anchor, "aspect": aspect, "bars": bars}
                resolution = width, height
                image = base_to_image(box, resolution, **options)
                mapping = layout.Mapping((height, width), (1920, 1080), **options)
                left, top, right, bottom = mapping.box(box)
                self.assertLessEqual(roi_edge_error(image, (left, top, right - left, bottom - top)), 0.5 + 1e-9)
                self.assertLess(roi_edge_error(image_to_base(image, resolution, **options), box), 1e-9)
                input_image = (299.75, 140.25, 55, 63)
                base = image_to_base(input_image, resolution, **options)
                self.assertLess(roi_edge_error(base_to_image(base, resolution, **options), input_image), 1e-9)

    def test_independent_scales_and_offsets(self):
        """拉伸分别缩放横纵坐标，黑边和锚点偏移都参与换算。"""
        box = (96, 1000, 24, 10)
        self.assertEqual(base_to_image(box, (2560, 1440), anchor="bottom", aspect=4 / 3), (128, 1360, 32, 10))
        self.assertEqual(base_to_image(box, (1920, 1440), anchor="center", bars=BARS_4_3), (96, 1180, 24, 10))
        bars = (0.05, 0.1, 0.02, 0.05)
        options = {"aspect": 4 / 3, "bars": bars, "anchor": ("center", "right")}
        image = base_to_image(box, (2560, 1440), **options)
        self.assertLess(roi_edge_error(image_to_base(image, (2560, 1440), **options), box), 1e-9)
        with patch.object(layout, "_bars", BARS_4_3):
            self.assertEqual(base_to_image(box, (1920, 1440), anchor="center"), (96, 1180, 24, 10))
            self.assertEqual(base_to_image(box, (1920, 1440), bars=(0, 0, 0, 0)), box)

    def test_normalized_round_trip(self):
        """归一化始终以整图为准，带黑边的截图也一样。"""
        for name, resolution, _, _, _ in CASES:
            with self.subTest(layout=name):
                box = (27.5, 125.25, 211.5, 98.75)
                normalized = image_to_normalized(box, resolution)
                self.assertLess(roi_edge_error(normalized_to_image(normalized, resolution), box), 1e-9)
        self.assertEqual(image_to_normalized((0, 0, 1920, 1440), (1920, 1440)), (0, 0, 1, 1))
        self.assertEqual(image_to_normalized((0, 120, 1920, 1200), (1920, 1440)), (0, 120 / 1440, 1, 1200 / 1440))

    def test_browser_round_trip(self):
        """浏览器在多档缩放、平移和横纵比例不同的情况下可双向换算。"""
        sample = (473.25, 233.25, 121.75, 30.125)
        left, top, width, height = stage = (23.5, -12.75, 1117.25, 691.375)
        for name, resolution, _, _, _ in CASES:
            for zoom in (0.5, 1, 1.5, 2.25):
                for pan in ((0, 0), (-80.5, 127.25), (11.75, -21.25)):
                    with self.subTest(layout=name, zoom=zoom, pan=pan):
                        display = image_to_browser_rect(sample, stage, resolution, zoom, pan)
                        image = browser_to_image_rect(display, stage, resolution, zoom, pan)
                        self.assertLess(roi_edge_error(image, sample), 1e-9)
                        rendered = left + pan[0], top + pan[1], width * zoom, height * zoom
                        self.assertEqual(image_to_browser_rect(sample, rendered, resolution), display)
                        self.assertEqual(browser_to_image_rect(display, rendered, resolution), image)
                        point = browser_to_image_point(*display[:2], rendered, resolution)
                        self.assertEqual(point, image[:2])
        self.assertEqual(browser_to_image_point(75, 60, (10, 15, 400, 225), (1600, 900), 0.5, (15, -5)), (400, 400))

    def test_black_bars(self):
        """四侧及无黑边的内容矩形都可还原。"""
        resolution = (1920, 1440)
        self.assertEqual(bars_to_content_rect(resolution, None), (0, 0, *resolution))
        self.assertIsNone(content_rect_to_bars(resolution, (0, 0, *resolution)))
        self.assertEqual(bars_to_content_rect(resolution, BARS_4_3), (0, 120, 1920, 1200))
        self.assertEqual(content_rect_to_bars(resolution, (0, 120, 1920, 1200)), BARS_4_3)
        rect = (111, 12, 1700, 1311)
        self.assertEqual(bars_to_content_rect(resolution, content_rect_to_bars(resolution, rect)), rect)
        with self.assertRaises(CalibrationValidationError):
            bars_to_content_rect(resolution, (0.5, 0, 0.5, 0))

    def test_clip_and_metrics(self):
        """边缘、整图外和过窄的区域都能裁剪，几何误差符合定义。"""
        self.assertEqual(clamp_pixel_roi((-2, 10, 5, 120), (100, 100)), (0, 10, 3, 90))
        self.assertEqual(clamp_pixel_roi((110, -5, 10, 1), (100, 100), 4), (96, 0, 4, 4))
        self.assertEqual(clamp_pixel_roi((1.5, 3.5, 0, 0.25), (100, 100)), (1.5, 3.5, 1, 1))
        self.assertEqual(clamp_pixel_roi((0, 0, 1, 1), (1, 1)), (0, 0, 1, 1))
        with self.assertRaises(CalibrationValidationError):
            clamp_pixel_roi((0, 0, 1, 1), (100, 100), 101)
        a, b = (0, 0, 10, 10), (5, 0, 10, 10)
        self.assertAlmostEqual(roi_iou(a, b), 1 / 3)
        self.assertEqual(roi_iou(a, a), 1)
        self.assertEqual(roi_iou(a, (10, 0, 10, 10)), 0)
        self.assertEqual(roi_iou(a, (0, 0, 0, 10)), 0)
        self.assertEqual(roi_center_error(a, (3, 4, 10, 10)), 5)
        self.assertEqual(roi_edge_error(a, (2, 3, 13, 4)), 5)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(GeometryTests)
    return unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
