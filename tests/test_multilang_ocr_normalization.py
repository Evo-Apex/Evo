"""多语言淘汰名次、经验页进度与冠军横幅字符规范化及大小写容错的离线契约测试（不依赖本地截图）。"""

from contextlib import ExitStack
import ctypes
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _bootstrap import CODE, ensure_path

ensure_path(CODE)

import numpy as np


def _import_modules():
    with ExitStack() as stack:
        if sys.platform != "win32" and not hasattr(ctypes, "WinDLL"):
            # 非 Windows 环境仅在导入期间临时打桩 退出后恢复避免污染同进程其他测试
            stack.enter_context(
                mock.patch.object(ctypes, "WinDLL", mock.MagicMock(return_value=mock.MagicMock()), create=True)
            )
        import eliminated
        import ocr
        import ranks
        import summary_page
        import xp_page

    return eliminated, ocr, ranks, summary_page, xp_page


eliminated, ocr, ranks, summary_page, xp_page = _import_modules()


def _ocr_result(txts, scores=None, boxes=None):
    scores = [0.99] * len(txts) if scores is None else scores
    boxes = [np.array([[0, 0], [80, 0], [80, 20], [0, 20]])] * len(txts) if boxes is None else boxes
    return SimpleNamespace(txts=txts, scores=scores, boxes=boxes)


def _engine_returning(txts, scores=None):
    def engine(_piece):
        return _ocr_result(txts, scores)

    return engine


class MultilangOcrNormalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        cls.elim_en = ocr.load_config(eliminated.CONFIG_NAME, "en")
        cls.elim_cn = ocr.load_config(eliminated.CONFIG_NAME, "zh-CN")
        cls.elim_tw = ocr.load_config(eliminated.CONFIG_NAME, "zh-TW")
        cls.xp_en = ocr.load_config(xp_page.CONFIG_NAME, "en")
        cls.xp_tw = ocr.load_config(xp_page.CONFIG_NAME, "zh-TW")
        cls.summary_en = ocr.load_config(summary_page.CONFIG_NAME, "en")
        cls.summary_cn = ocr.load_config(summary_page.CONFIG_NAME, "zh-CN")
        cls.summary_tw = ocr.load_config(summary_page.CONFIG_NAME, "zh-TW")
        cls.names_en = ranks.tier_names("en")
        cls.names_tw = ranks.tier_names("zh-TW")

    def test_multilang_ocr_drift_normalization(self):
        """4 类多语言 OCR 漂移样本在真实入口函数上全部识别通过。"""
        elim_cases = [
            (self.elim_en, "Placed #3", 3),
            (self.elim_en, "placed #12", 12),
            (self.elim_en, "Placed #1O", 10),
            (self.elim_en, "Placed #l7", 17),
            (self.elim_en, "PLACED #I2", 12),
            (self.elim_en, "PLACED #2o", 20),
            (self.elim_cn, "排名第17", 17),
            (self.elim_cn, "排名第l7", 17),
            (self.elim_tw, "排名 #17", 17),
            (self.elim_tw, "排名 #1O", 10),
        ]
        for cfg, text, expected in elim_cases:
            with self.subTest(entry="read_eliminated", text=text):
                got = eliminated.read_eliminated(_engine_returning([text], [0.98]), self.frame, cfg)
                self.assertEqual(got["placement"], expected)

        layout_cases = [
            (self.xp_en, "5O RP ▶ PLATINUM I", "950 RP"),
            (self.xp_en, "1,000 RP ▶ DIAMOND III", "0 RP"),
            (self.xp_tw, "5o RP ▶ 白金 I", "950 RP"),
            (self.xp_tw, "1，000 RP ▶ 鑽石 III", "0 RP"),
        ]
        for cfg, next_text, progress_text in layout_cases:
            spec = cfg["fields"]["progress"]
            with self.subTest(entry="_read_progress_by_layout", next_text=next_text):
                with mock.patch("xp_page.read_text", return_value=(progress_text, 0.99)) as reader:
                    got = xp_page._read_progress_by_layout(None, None, spec, cfg, next_text)
                self.assertEqual(got, progress_text)
                self.assertEqual([call.args[2]["roi"] for call in reader.call_args_list], [spec["roi"]])

        rank_cases = [
            ("50 RP ▶ Platinum ii", self.names_en, ("白金", "III")),
            ("50 RP ▶ Platinum iv", self.names_en, ("黄金", "I")),
            ("50 RP ▶ Platinum IⅤ", self.names_en, ("黄金", "I")),
            ("50 RP ▶ 白金 iⅤ", self.names_tw, ("黄金", "I")),
            ("50 RP ▶ Platinum v", self.names_en, ("黄金", "I")),
            ("50 RP ▶ 白金 v", self.names_tw, ("黄金", "I")),
            ("50 RP ▶ Platinum l", self.names_en, ("白金", "II")),
        ]
        for next_text, names, expected in rank_cases:
            with self.subTest(entry="current_rank", next_text=next_text):
                self.assertEqual(xp_page.current_rank(next_text, names), expected)

        for banner_text in ("Champion", "You Are The Champion", "CHAMPION"):
            with self.subTest(entry="is_champion", text=banner_text):
                memo = {}
                calls = [0]

                def counting_engine(_piece, txt=banner_text):
                    calls[0] += 1
                    return _ocr_result([txt], [0.99])

                self.assertTrue(summary_page.is_champion(counting_engine, self.frame, self.summary_en, memo=memo))
                self.assertTrue(summary_page.is_champion(counting_engine, self.frame, self.summary_en, memo=memo))
                self.assertEqual(calls[0], 1)

    def test_boundaries_and_regressions_preserved(self):
        """置信度门槛、区间边界、旧布局回退、升段过渡帧与非冠军拦截保持严格。"""
        elim_rejected = [
            (self.elim_en, "Placed #3", 0.50),
            (self.elim_en, "Placed #0", 0.99),
            (self.elim_en, "Placed #31", 0.99),
            (self.elim_en, "Placed #123", 0.99),
            (self.elim_en, "Placed #i3", 0.99),
            (self.elim_en, "SQUAD ELIMINATED", 0.99),
        ]
        for cfg, text, score in elim_rejected:
            with self.subTest(entry="read_eliminated_reject", text=text, score=score):
                got = eliminated.read_eliminated(_engine_returning([text], [score]), self.frame, cfg)
                self.assertIsNone(got["placement"])

        meta_replace_cfg = {**self.elim_en, "replace": {"-": "1", "^": "2", "]": "3"}}
        for text, expected in (("Placed #-7", 17), ("Placed #^0", 20), ("Placed #]0", 30), ("Placed #a7", None)):
            with self.subTest(entry="read_eliminated_meta_replace", text=text):
                got = eliminated.read_eliminated(_engine_returning([text], [0.98]), self.frame, meta_replace_cfg)
                self.assertEqual(got["placement"], expected)

        for cfg, old_next, ambiguous_next in (
            (self.xp_en, "NEXT RANK: PLATINUM I", "PLATINUM I"),
            (self.xp_tw, "下個排名:白金1", "白銀Ⅱ"),
        ):
            spec = cfg["fields"]["progress"]
            with self.subTest(entry="_read_progress_by_layout_old", next_text=old_next):
                with mock.patch("xp_page.read_text", return_value=("258 RP", 0.99)) as reader:
                    got = xp_page._read_progress_by_layout(None, None, spec, cfg, old_next)
                self.assertEqual(got, "258 RP")
                self.assertEqual([call.args[2]["roi"] for call in reader.call_args_list], [spec["also"][0]["roi"]])
            with self.subTest(entry="_read_progress_by_layout_ambiguous", next_text=ambiguous_next):
                with mock.patch("xp_page.read_text") as reader:
                    got = xp_page._read_progress_by_layout(None, None, spec, cfg, ambiguous_next)
                self.assertEqual(got, "")
                self.assertFalse(reader.called)

        for transition_text, names in (
            ("0 RP ▶ Platinum I", self.names_en),
            ("O RP ▶ Platinum I", self.names_en),
            ("o RP ▶ 白金 II", self.names_tw),
        ):
            with self.subTest(entry="current_rank_transition", next_text=transition_text):
                self.assertIsNone(xp_page.current_rank(transition_text, names))

        for bad_suffix, names in (
            ("50 RP ▶ Platinum vi", self.names_en),
            ("50 RP ▶ Platinum ix", self.names_en),
            ("50 RP ▶ Platinum ivx", self.names_en),
            ("50 RP ▶ Platinum abc", self.names_en),
            ("50 RP ▶ Platinum \u0131", self.names_en),
            ("50 RP ▶ 白金 vi", self.names_tw),
        ):
            with self.subTest(entry="current_rank_invalid_suffix", next_text=bad_suffix):
                self.assertIsNone(xp_page.current_rank(bad_suffix, names))

        self.assertFalse(summary_page.is_champion(_engine_returning(["SQUAD ELIMINATED"]), self.frame, self.summary_en))
        self.assertFalse(summary_page.is_champion(_engine_returning([]), self.frame, self.summary_en))
        self.assertTrue(summary_page.is_champion(_engine_returning(["捍卫者"]), self.frame, self.summary_cn))
        self.assertTrue(summary_page.is_champion(_engine_returning(["冠軍"]), self.frame, self.summary_tw))


def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
