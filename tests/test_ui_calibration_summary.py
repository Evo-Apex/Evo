"""验证总结页校准的解析、热加载和 OCR，测试图均为程序生成的合成测试图。"""

import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from fake_game import CODE, run_collect

import cv2
import numpy as np

import game_lang
import layout
import live_collect
import ocr
import screens
import summary_page
from player_name import PlayerNameReader
from ui_calibration import (
    SUMMARY_FIELDS, CalibrationProfile, FieldCalibration, ProfileStore, RoiResolver,
    image_to_normalized, official_summary_boxes, official_summary_fingerprint,
)
from ui_calibration import validator
from ui_calibration.resolver import (count_inapplicable_profiles, detect_target_aspect, is_official_aspect,
                                     matches_environment)

SIZE = (1920, 1080)
STAMP = "2026-12-06T00:00:00Z"
VALUES = {"placement": 4, "squad_kills": 8, "kda": (3, 2, 5), "damage": 1250,
          "survival_time": "12:34", "revives": 1, "respawns": 2}


def profile(profile_id, rois, **changes):
    resolution = changes.get("resolution", SIZE)
    fields = {name: FieldCalibration(name, image_to_normalized(roi, resolution), roi, verified=True)
              for name, roi in rois.items()}
    default = CalibrationProfile(profile_id, resolution, (0, 0, *resolution), fields, STAMP, STAMP, verified=True)
    return replace(default, **changes)


def render_text(frame, roi, text, scale=0.85):
    x, y, w, h = roi
    font = cv2.FONT_HERSHEY_SIMPLEX
    (tw, th), _ = cv2.getTextSize(text, font, scale, 2)
    cv2.putText(frame, text, (x + (w - tw) // 2, y + (h + th) // 2), font, scale, (255, 255, 255), 2, cv2.LINE_AA)


def summary_image(shifted=False, extra=False, values=VALUES):
    frame = np.zeros((SIZE[1], SIZE[0], 3), dtype=np.uint8)
    boxes = official_summary_boxes(SIZE, "en", bars=(0, 0, 0, 0))
    rois = {name: entry["pixel_roi"] for name, entry in boxes.items() if extra or name in values}
    if shifted:
        # 所有字段先做统一的非等比缩放，再平移离开原来的读取位置。
        rois = {n: (round(0.68 * x + 525), round(0.93 * y + 115), round(0.68 * w), round(0.93 * h))
                for n, (x, y, w, h) in rois.items()}
    texts = {name: summary_page.show(value) for name, value in values.items()}
    if extra:
        texts.update(banner="CHAMPION", player_name="EvoTest", screen_summary="Kills Assists")
    for name, text in texts.items():
        render_text(frame, rois[name], text, 0.5 if name == "screen_summary" else 0.85)
    return frame, rois


def legacy_crop(img, roi, cfg, anchor=None, pixel_roi=None):
    """复现加入可选覆盖参数前的三步裁图，作为像素基线。"""
    assert pixel_roi is None
    anchor = cfg.get("anchor") if anchor is None else anchor
    piece = layout.cut(img, roi, cfg["base_resolution"], anchor)
    _, _, w, h = roi
    piece = cv2.resize(piece, (w * cfg["upscale"], h * cfg["upscale"]), interpolation=cv2.INTER_CUBIC)
    if cfg.get("grayscale"):
        piece = cv2.cvtColor(cv2.cvtColor(piece, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    return piece


class ResolverTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix="evo-calibration-"))
        self.store = ProfileStore(Path(folder))
        self.resolver = RoiResolver(self.store)

    def test_priority_and_partial_fallback(self):
        """按来源和真实更新时间逐项覆盖，未验证项由低优先级项补齐。"""
        auto_box, assisted_box, manual_box = (15, 20, 30, 40), (115, 20, 30, 40), (215, 20, 30, 40)
        manual = profile("manual", {"damage": manual_box, "revives": manual_box}, updated_at="2026-12-06T10:00:00+09:00")
        manual.fields["revives"].verified = False
        profiles = (
            profile("auto", {"damage": auto_box, "revives": auto_box, "respawns": auto_box}, source="auto"),
            profile("assisted", {"damage": assisted_box, "revives": assisted_box}, source="assisted"),
            profile("older-manual", {"damage": assisted_box}, updated_at="2026-12-06T09:59:59+09:00"),
            manual,
            profile("unverified", {"placement": manual_box}, verified=False),
            profile("default", {"kda": auto_box}, source="official"),
        )
        for item in profiles:
            self.store.save(item)
        resolved = self.resolver.resolve_summary(SIZE)
        self.assertTrue(resolved.active)
        self.assertEqual(resolved.profile_ids, ("manual", "assisted", "auto"))
        self.assertEqual(resolved.field_rois, {"damage": manual_box, "revives": assisted_box, "respawns": auto_box})
        self.assertEqual(resolved.sources, {"damage": "manual", "revives": "assisted", "respawns": "auto"})
        self.assertEqual(self.resolver.resolve_field("summary", "damage", SIZE), manual_box)
        self.assertIsNone(self.resolver.resolve_field("summary", "placement", SIZE))

    def test_environment_and_fingerprint(self):
        """黑边按四条边比较，比例和规则版本与校准时相符才启用。"""
        cfg = game_lang.load("summary.json", "en")
        fingerprint = official_summary_fingerprint(cfg=cfg)
        self.assertEqual(fingerprint, official_summary_fingerprint("en"))
        self.store.save(profile("env", {"damage": (15, 20, 30, 40)}, content_rect=(0, 60, 1920, 960),
                                language="en", game_aspect=1.6, official_fingerprint=fingerprint))
        env = {"resolution": SIZE, "language": "en", "aspect": 1.6, "bars": (0, 62 / 1080, 0, 62 / 1080)}
        self.assertTrue(self.resolver.resolve_summary(**env).active)
        self.assertTrue(self.resolver.resolve_summary(**{**env, "aspect": None}).active)
        self.assertTrue(self.resolver.resolve_summary(**{**env, "aspect": 1.605}).active)
        for changes in ({"resolution": (1280, 720)}, {"language": "zh-CN"}, {"aspect": 1.611}, {"bars": None},
                        {"bars": (0, 63 / 1080, 0, 60 / 1080)}, {"cfg": {**cfg, "upscale": 3}}):
            with self.subTest(changes=changes.keys()):
                result = self.resolver.resolve_summary(**{**env, **changes})
                self.assertFalse(result.active)
                self.assertEqual((result.field_rois, result.profile_ids, result.sources), ({}, (), {}))
        self.assertFalse(self.resolver.resolve_page("xp", **env).active)

    def test_revision_refresh(self):
        """同一个解析器跟踪新增、覆盖和删除，版本未变时沿用内存数据。"""
        with patch.object(self.store, "list_profiles", wraps=self.store.list_profiles) as read_profiles:
            self.assertFalse(self.resolver.resolve_summary(SIZE).active)
            self.assertFalse(self.resolver.resolve_summary(SIZE).active)
            read_profiles.assert_called_once()
            for box in ((15, 20, 30, 40), (125, 20, 30, 40)):
                self.store.save(profile("reloaded", {"damage": box}))
                self.assertEqual(self.resolver.resolve_summary(SIZE).field_rois["damage"], box)
            self.store.delete("reloaded")
            self.assertFalse(self.resolver.resolve_summary(SIZE).active)
            self.assertEqual(read_profiles.call_count, 4)

    def test_official_aspects_and_detection_order(self):
        for ratio in (None, 16 / 9, 16 / 10, 4 / 3, 5 / 4, 21 / 9, 3440 / 1440, 2560 / 1080):
            self.assertTrue(is_official_aspect(ratio), ratio)
        for ratio in (16 / 11, 3 / 2):
            self.assertFalse(is_official_aspect(ratio), ratio)
        self.assertEqual(detect_target_aspect(SIZE, runtime_aspect=4 / 3, video_config_size=(1920, 1320)),
                         (16 / 11, "16:11", False))
        self.assertEqual(detect_target_aspect(SIZE, runtime_aspect=4 / 3), (4 / 3, "4:3", True))
        self.assertEqual(detect_target_aspect(SIZE), (16 / 9, "16:9", True))
        with (patch("game_aspect.choice", return_value="4:3"), patch("game_aspect.read_video_config") as read):
            self.assertEqual(detect_target_aspect(SIZE, runtime_aspect=4 / 3, inspect_video_config=True),
                             (4 / 3, "4:3", True))
            read.assert_not_called()

    def test_unadapted_aspect_requires_a_matching_tag(self):
        size, ratio = (2560, 1440), 16 / 11
        for profile_id, aspect, x in (("legacy", None, 10), ("official-ratio", 4 / 3, 20), ("unadapted", ratio, 30)):
            item = profile(profile_id, {"damage": (x, 20, 30, 40)}, resolution=size, game_aspect=aspect)
            self.store.save(item)
            self.assertEqual(matches_environment(item, "summary", size, aspect=ratio), aspect == ratio)
        self.assertEqual(count_inapplicable_profiles(self.store, size, ratio), 2)
        self.assertEqual(self.resolver.resolve_summary(size, aspect=ratio).field_rois["damage"], (30, 20, 30, 40))
        self.assertNotIn("unadapted", self.resolver.resolve_summary(size, aspect=4 / 3).profile_ids)
        self.assertCountEqual([item.profile_id for item in self.store.list_profiles()],
                              ["legacy", "official-ratio", "unadapted"])

    def test_official_boxes(self):
        """所有字段的官方框与各自的配置和原版像素换算相符。"""
        size, bars, aspect = (2560, 1440), (0, 0.05, 0, 0.04), 1.6
        boxes = official_summary_boxes(size, "en", aspect, bars)
        self.assertEqual(tuple(boxes), SUMMARY_FIELDS)
        for name, entry in boxes.items():
            x, y, right, bottom = layout.Mapping((1440, 2560), SIZE, entry["anchor"], aspect, bars).box(entry["base_roi"])
            self.assertEqual(entry["pixel_roi"], (x, y, right - x, bottom - y), name)
            self.assertTrue(entry["label"])

    def test_light_imports(self):
        """导入解析器和校验器时均不加载图像、识别或截图库。"""
        script = ("import sys, ui_calibration, ui_calibration.resolver, ui_calibration.validator; "
                  "assert not set(sys.modules) & {'cv2','numpy','rapidocr','onnxruntime','dxcam',"
                  "'ocr','summary_page','player_name','screens'}")
        subprocess.run([sys.executable, "-c", script], cwd=CODE, check=True)


class SummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = staticmethod(ocr.create_engine(ocr.SMALL_CROP_PARAMS))
        cls.cfg = game_lang.load("summary.json", "en")

    def assert_readings(self, readings):
        self.assertEqual({name: (r["value"], r["status"]) for name, r in readings.items()},
                         {name: (value, "ok") for name, value in VALUES.items()})

    def test_unmodified_ocr(self):
        """无配置时裁图像素、总结页读数、画面判定和 OCR 调用次数与原版一致。"""
        frame, _ = summary_image(extra=True)
        for spec in self.cfg["fields"].values():
            args = (frame, spec["roi"], self.cfg, spec.get("anchor"))
            np.testing.assert_array_equal(ocr.crop(*args, pixel_roi=None), legacy_crop(*args))

        engine = Mock(wraps=self.engine)
        actual, problems = summary_page.read_summary(engine, frame, self.cfg, roi_overrides=None)
        with patch.object(summary_page, "crop", legacy_crop):
            baseline, baseline_problems = summary_page.read_summary(self.engine, frame, self.cfg)
        for name, read in actual.items():
            self.assertEqual({k: v for k, v in read.items() if k != "ms"},
                             {k: v for k, v in baseline[name].items() if k != "ms"})
        self.assert_readings(actual)
        self.assertEqual(problems, baseline_problems)
        self.assertEqual(engine.call_count, len(VALUES))

        screen_cfg = game_lang.load("screens.json", "en")
        spec = screen_cfg["screens"]["summary"]
        screen_cfg["screens"] = {"summary": spec}
        template = screens.gray_crop(frame, spec["roi"], screen_cfg["base_resolution"], spec.get("anchor"))
        with patch.object(screens, "load_template", return_value=template):
            detector = screens.ScreenDetector(engine, screen_cfg, "en", roi_overrides=None)
        before = engine.call_count
        self.assertEqual(detector.detect(frame), "summary")
        self.assertEqual(detector.detect(frame), "summary")
        self.assertEqual(engine.call_count - before, 1)
        legacy_region = legacy_crop(frame, spec["roi"], {"base_resolution": SIZE, "upscale": 1}, spec["anchor"])
        np.testing.assert_array_equal(detector._region(frame, "summary"),
                                      screens.outline(cv2.cvtColor(legacy_region, cv2.COLOR_BGR2GRAY)))

    def test_stale_summary_screen_roi_falls_back_to_official(self):
        frame, _ = summary_image(extra=True)
        cfg = game_lang.load("screens.json", "en")
        spec = cfg["screens"]["summary"]
        cfg["screens"] = {"summary": spec}
        template = screens.gray_crop(frame, spec["roi"], cfg["base_resolution"], spec.get("anchor"))
        x, y, w, h = spec["roi"]
        with patch.object(screens, "load_template", return_value=template):
            detector = screens.ScreenDetector(Mock(wraps=self.engine), cfg, "en",
                                              roi_overrides={"screen_summary": (x, y + 20, w, h)})
        self.assertFalse(detector._check(frame, "summary"))
        self.assertEqual(detector.detect(frame), "summary")
        self.assertEqual(detector.detect(frame), "summary")
        self.assertEqual(detector.engine.call_count, 1)

    def test_shifted_summary_ocr(self):
        """平移拉伸后的合成测试图用本地校准覆盖恢复全部七项战绩。"""
        frame, rois = summary_image(shifted=True)
        fallback, _ = summary_page.read_summary(self.engine, frame, self.cfg)
        self.assertTrue(all(r["value"] is None for r in fallback.values()), fallback)
        with tempfile.TemporaryDirectory(prefix="evo-calibration-") as folder:
            store = ProfileStore(Path(folder))
            store.save(profile("shifted", rois, language="en", official_fingerprint=official_summary_fingerprint("en")))
            resolved = RoiResolver(store).resolve_summary(SIZE, "en")
        readings, problems = summary_page.read_summary(self.engine, frame, self.cfg, roi_overrides=resolved.field_rois)
        self.assert_readings(readings)
        self.assertEqual(problems, [])
        validated = validator.test_summary_fields(self.engine, frame, resolved.field_rois, self.cfg)
        self.assert_readings(validated["fields"])
        self.assertEqual((validated["problems"], validated["ok"], validated["key_ok_count"], validated["total_count"]),
                         ([], True, 3, 7))
        normal, normal_rois = summary_image()
        self.assert_readings(validator.test_summary_fields(self.engine, normal, normal_rois, lang="en")["fields"])
        partial = {name: resolved.field_rois[name] for name in ("placement", "kda")}
        for name, box in partial.items():
            x, y, w, h = normal_rois[name]
            normal[y:y + h, x:x + w] = 0
            render_text(normal, box, summary_page.show(VALUES[name]))
        mixed, problems = summary_page.read_summary(self.engine, normal, self.cfg, roi_overrides=partial)
        self.assert_readings(mixed)
        self.assertEqual(problems, [])

    def test_diagnostics(self):
        """交叉校验复用战绩规则，横幅、玩家名和标题关键字复用各自的识别规则。"""
        frame, rois = summary_image(shifted=True, extra=True, values={**VALUES, "squad_kills": 2})
        subset = {name: rois[name] for name in (*summary_page.KEY_FIELDS, "squad_kills")}
        result = validator.test_summary_fields(self.engine, frame, subset, self.cfg)
        self.assertFalse(result["ok"])
        self.assertEqual(result["problems"], ["击杀数 3 大于小队总击杀 2"])
        for name, value in {"banner": True, "player_name": "EvoTest", "screen_summary": True}.items():
            with self.subTest(field=name):
                data = validator.test_summary_field(self.engine, frame, name, rois[name], self.cfg)
                self.assertEqual((data["value"], data["status"]), (value, "ok"))
                self.assertTrue(data["lines"])
        self.assertFalse(summary_page.is_champion(self.engine, frame, self.cfg))
        self.assertTrue(summary_page.is_champion(self.engine, frame, self.cfg, roi_overrides=rois))

    def test_raw_ocr_and_crop(self):
        """模拟开箱计数的合成测试图返回原文、识别行和置信度。"""
        frame = np.zeros((120, 340, 3), dtype=np.uint8)
        render_text(frame, (30, 12, 200, 45), "PACKS 125", 1.1)
        render_text(frame, (30, 65, 200, 45), "RARE 42", 1.1)
        result = validator.test_raw_roi(self.engine, frame, (-15, 0, 280, 130))
        lines = result["lines"]
        self.assertEqual({s for s, _ in lines}, {"PACKS 125", "RARE 42"})
        self.assertEqual(result["raw"], " ".join(s for s, _ in lines))
        self.assertGreater(result["avg_score"], 0.9)
        self.assertEqual(result["max_score"], max(score for _, score in lines))
        self.assertGreaterEqual(result["ms"], 0)
        self.assertEqual(validator.crop_pixel_roi(frame, (0, 0, 340, 120), upscale=10).shape, (565, 1600, 3))
        gray = validator.crop_pixel_roi(frame, (335, -4, 30, 20), target_size=(12, 8))
        self.assertEqual(gray.shape, (8, 12, 3))
        np.testing.assert_array_equal(gray[:, :, 0], gray[:, :, 2])
        with self.assertRaises(ValueError):
            validator.crop_pixel_roi(frame[:0], (0, 0, 1, 1))

    def test_champion_default_and_conflict_in_batch(self):
        values = {name: value for name, value in VALUES.items() if name not in ("placement", "squad_kills")}
        frame, rois = summary_image(extra=True, values=values)
        result = validator.test_summary_fields(self.engine, frame, rois, self.cfg)
        self.assertEqual((result["ok"], result["problems"], result["champion_placement"]), (True, [], 1))
        for name in ("placement", "squad_kills"):
            read = result["fields"][name]
            self.assertEqual((read["status"], read["value"]), ("not_found", None))

        partial = {name: roi for name, roi in rois.items() if name != "banner"}
        self.assertFalse(validator.test_summary_fields(self.engine, frame, partial, self.cfg)["ok"])
        render_text(frame, rois["placement"], "#4")
        conflict = validator.test_summary_fields(self.engine, frame, rois, self.cfg)
        self.assertEqual(conflict["problems"], ["冠军横幅与右上角名次不一致"])
        self.assertNotIn("champion_placement", conflict)

    def test_banner_confidence_comes_from_matching_line(self):
        frame = np.zeros((90, 350, 3), dtype=np.uint8)
        roi = (0, 0, 350, 90)
        for lang, eliminated, champion in (("en", "Squad Eliminated", "CHAMPION"),
                                            ("zh-CN", "全军覆没", "捍卫者"), ("zh-TW", "小隊全滅", "冠軍")):
            for score in (0.79, 0.80):
                with self.subTest(lang=lang, score=score):
                    engine = Mock(return_value=Mock(txts=[eliminated, "Other"], scores=[score, 0.99]))
                    read = validator.test_summary_field(engine, frame, "banner", roi, lang=lang)
                    if score == 0.80:
                        self.assertEqual((read["value"], read["display_value"], read["status"], read["score"]),
                                         (False, "小队淘汰", "ok", 0.80))
                    else:
                        self.assertEqual(read["status"], "parse_fail")
            for score in (0.87, 0.88):
                with self.subTest(lang=lang, champion_score=score):
                    engine = Mock(return_value=Mock(txts=[champion, "Other"], scores=[score, 0.99]))
                    read = validator.test_summary_field(engine, frame, "banner", roi, lang=lang)
                    self.assertEqual((read["value"], read["display_value"], read["status"], read["score"]),
                                     (True, "匹配", "ok", score))
                    validation = validator.validate_summary_readings(
                        {"banner": read, "placement": {"status": "not_found", "value": None}})
                    self.assertEqual(validation.get("champion_placement"), 1 if score == 0.88 else None)

    def test_match_summary_is_a_non_champion_banner(self):
        frame = np.zeros((90, 350, 3), dtype=np.uint8)
        roi = (0, 0, 350, 90)
        for lang, label in (("zh-TW", "比賽總結"), ("zh-CN", "比赛总结"), ("en", "MATCH SUMMARY")):
            cfg = game_lang.load("summary.json", lang)
            self.assertIn(label, validator.banner_keywords(cfg, lang).split("|"))
            for score, status in ((0.79, "parse_fail"), (0.80, "ok")):
                with self.subTest(lang=lang, score=score):
                    engine = Mock(return_value=Mock(txts=[label, "Other"], scores=[score, 0.99]))
                    read = validator.test_summary_field(engine, frame, "banner", roi, cfg, lang)
                    self.assertEqual(read["status"], status)
                    if status == "ok":
                        self.assertEqual((read["value"], read["display_value"], read["score"]),
                                         (False, "比赛总结", score))

    def test_champion_corroborates_only_low_score_first_place(self):
        frame, rois = summary_image(extra=True, values={**VALUES, "placement": 1})
        fields = validator.test_summary_fields(self.engine, frame, rois, self.cfg)["fields"]
        for value, champion, banner_score, expected in ((1, True, 0.88, True), (4, True, 0.99, False),
                                                       (1, False, 0.99, False), (1, True, 0.87, False)):
            with self.subTest(value=value, champion=champion, banner_score=banner_score):
                placement = {**fields["placement"], "value": value, "status": "low_score", "score": 0.8835}
                banner = {**fields["banner"], "value": champion, "score": banner_score}
                result = validator.validate_summary_readings({**fields, "placement": placement, "banner": banner})
                self.assertEqual(result["ok"], expected)
                self.assertEqual(result["fields"]["placement"]["score"], 0.8835)
                self.assertEqual(placement["status"], "low_score")
                if expected:
                    self.assertEqual((result["fields"]["placement"]["status"],
                                      result["fields"]["placement"]["corroborated_by"]), ("ok", "banner"))
                    self.assertFalse(result["problems"] or result["conflicting_fields"] or result["allowed_missing"])

    def test_screen_override_and_cache(self):
        """只有相应语言换区域，旧轮廓失效，后续同一帧仍能复用关键字缓存。"""
        frame, rois = summary_image(shifted=True, extra=True)
        cfg = game_lang.load("screens.json", "en")
        spec = cfg["screens"]["summary"]
        cfg["screens"] = {"summary": spec}
        template = screens.gray_crop(frame, spec["roi"], SIZE, pixel_roi=rois["screen_summary"])
        engine = Mock(wraps=self.engine)
        with patch.object(screens, "load_template", return_value=template):
            game = screens.GameScreens(engine, langs=["zh-CN", "en"], configs={"en": cfg})
        detector = game.detectors["en"]
        self.assertFalse(detector.looks_like(frame, "summary"))
        detector.confirmed["summary"] = detector._region(frame, "summary")
        game.set_roi_overrides(rois, "en")
        self.assertEqual(detector.confirmed, {})
        self.assertEqual(game.detectors["zh-CN"].roi_overrides, {})
        self.assertEqual(detector.detect(frame), "summary")
        game.set_roi_overrides(rois, "en")
        self.assertEqual(detector.detect(frame), "summary")
        self.assertEqual(engine.call_count, 1)
        game.set_roi_overrides(None, "en")
        self.assertEqual(detector.confirmed, {})
        self.assertFalse(detector.looks_like(frame, "summary"))

    def test_summary_watcher_hot_reload(self):
        """停在同一张合成总结页时，保存配置后立刻清缓存并重读。"""
        frame, rois = summary_image(shifted=True)
        with tempfile.TemporaryDirectory(prefix="evo-calibration-") as folder:
            store = ProfileStore(Path(folder))
            watcher = live_collect.SummaryWatcher(self.engine, self.cfg, None, None, Path(folder), lambda _: None, 60,
                                                  roi_resolver=RoiResolver(store))
            with patch.object(watcher, "_record") as record:
                now = datetime.now()
                watcher.update(True, frame, now)
                memo = watcher.visit["memo"]
                self.assertIsNone(watcher.visit["last"]["damage"])
                store.save(profile("live", rois, language="en"))
                watcher.update(True, frame, now)
                self.assertIsNot(watcher.visit["memo"], memo)
                self.assertEqual(watcher.visit["last"], VALUES)
                record.assert_not_called()
                watcher.update(True, frame, now)
                self.assertEqual(watcher.fields_reused, 7)
                self.assert_readings(record.call_args.args[0])

    def test_catch_up_reads_player_name_from_resolved_summary_roi(self):
        frame, rois = summary_image(shifted=True, extra=True)
        with tempfile.TemporaryDirectory(prefix="evo-calibration-") as folder:
            store = ProfileStore(Path(folder))
            store.save(profile("live-name", rois, language="en"))
            reader = PlayerNameReader(self.engine, game_lang.load("player_name.json", "en"))
            self.assertIsNone(reader.read(frame, "summary"))
            self.assertEqual(reader.read(frame, "summary", pixel_roi=rois["player_name"])[0], "EvoTest")
            post = Mock(info={})
            watcher = live_collect.SummaryWatcher(self.engine, self.cfg, None, post, Path(folder), lambda _: None,
                                                  60, names=reader, roi_resolver=RoiResolver(store))
            now = datetime.now()
            with (patch.object(live_collect, "save_png"),
                  patch.multiple(live_collect.storage, insert_match=Mock(return_value=1), save_readings=Mock(),
                                 get_match=Mock(return_value={"mode": None})),
                  patch.object(live_collect, "read_teammates", return_value=[]),
                  patch.object(reader, "read", wraps=reader.read) as read):
                watcher.update(True, frame, now)
                watcher.update(True, frame, now)
                self.assertEqual(len(watcher.later), 1)
                job_frame = watcher.later[0]["frame"]
                watcher.catch_up()
                read.assert_called_once_with(job_frame, "summary", pixel_roi=rois["player_name"])
            post.on_summary_later.assert_called_once_with(1, now, [], "EvoTest", True)

    def test_collect_uses_calibrated_screen(self):
        """主循环定期为指定语言刷新画面检测区域，并读取总结页。"""
        frame, rois = summary_image(shifted=True, extra=True)
        x, y, w, h = rois["banner"]
        frame[y:y + h, x:x + w] = 0
        cfg = game_lang.load("screens.json", "en")
        spec = cfg["screens"]["summary"]
        template = screens.gray_crop(frame, spec["roi"], SIZE, pixel_roi=rois["screen_summary"])
        load_template = screens.load_template

        def test_template(name, lang):
            return template if (name, lang) == ("summary", "en") else load_template(name, lang)

        with tempfile.TemporaryDirectory(prefix="evo-calibration-") as folder:
            store = ProfileStore(Path(folder))

            def capture_frame(index):
                if index == 1:
                    store.save(profile("collect", rois, language="en"))
                return frame

            with (patch.object(live_collect, "RoiResolver", return_value=RoiResolver(store)),
                  patch.object(game_lang, "choice", return_value="en"),
                  patch.object(screens, "load_template", test_template)):
                rows, _, _ = run_collect(list(range(8)), capture_frame, game_aspect="16:9")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["placement"], rows[0]["kills"], rows[0]["damage"]), (4, 3, 1250))

    def test_align_teammate_id_boxes_snaps_vertical_drift_and_respects_preserved(self):
        """中卡纵轴推算上下漂移时，自动校准将配置高度的队友 ID 框贴齐实图文字行并保留人工确认框。"""
        from ui_calibration.geometry import normalized_to_image
        from ui_calibration.resolver import with_derived_teammates
        from ui_calibration.teammates_roi import align_teammate_id_boxes

        _, rois = summary_image(extra=True)
        transform = official_summary_boxes(SIZE, "en")["kda"]["base_transform"]
        base_profile = with_derived_teammates(profile("id-align", rois, language="en"), self.cfg, transform)
        left_x, left_y, left_w, left_h = (round(v) for v in normalized_to_image(
            base_profile.fields["teammate_left_id"].normalized_roi, SIZE))
        right_x, _, _, _ = (round(v) for v in normalized_to_image(
            base_profile.fields["teammate_right_id"].normalized_roi, SIZE))
        self.assertEqual((left_w, left_h), (300, 38))
        for shift in (-24, 24):
            with self.subTest(shift=shift):
                frame = np.zeros((SIZE[1], SIZE[0], 3), dtype=np.uint8)
                target_y = left_y + shift
                cv2.putText(frame, "ID: 016045689912345678901", (left_x + 6, target_y + 28),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
                aligned = align_teammate_id_boxes(frame, self.engine, base_profile, self.cfg, transform, ())
                snapped_left = tuple(round(v) for v in normalized_to_image(
                    aligned.fields["teammate_left_id"].normalized_roi, SIZE))
                snapped_right = tuple(round(v) for v in normalized_to_image(
                    aligned.fields["teammate_right_id"].normalized_roi, SIZE))
                self.assertEqual(snapped_left[2:], (300, 38))
                self.assertLessEqual(abs(snapped_left[1] - target_y), 6)
                self.assertEqual(snapped_right, (right_x, snapped_left[1], 300, 38))
                kept = align_teammate_id_boxes(
                    frame, self.engine, base_profile, self.cfg, transform, ("teammate_left_id",))
                self.assertEqual(kept.fields["teammate_left_id"].normalized_roi,
                                 base_profile.fields["teammate_left_id"].normalized_roi)


def main():
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
