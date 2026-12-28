"""双视角复盘分享包的脱敏打包、安全解包、版本升级引导、播放页弹窗与接口测试。"""

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fake_game import _TEMP  # noqa: F401 要在项目代码之前导入以设置临时数据文件夹

import app_shell
import panel_app
import panel_recordings
import recorder
import recording_alignment_media as media
import recording_duo_ext as duo_ext
import recording_share_pack as rsp
import storage
from test_recording_alignment import fixture
from test_recordings_page import make_clip, make_recording

TZ_CN = timezone(timedelta(hours=8))
NOW_LOCAL = datetime.now().replace(microsecond=0)


def _has_libx264():
    exe = recorder.find_ffmpeg()
    if not exe:
        return None
    try:
        out = subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return exe if b"libx264" in out else None


def _pack_temp_dirs():
    return set(Path(tempfile.gettempdir()).glob("evo-duo-pack-*"))


def _eligible_meta(video_name, started, duration=90.0, *, mode="full", extra=None):
    data = {
        "version": 1,
        "video": video_name,
        "started": started.isoformat(timespec="seconds"),
        "first_frame": 0.4,
        "duration": duration,
        "recording_mode": mode,
        "audio": {"tracks": ["mix", "game", "mic"]},
        "size": [1920, 1080],
        "match": {"legend": "恶灵", "map": "世界尽头", "mode": "ranked", "recording_mode": mode},
        "events": [
            {"t": 18.0, "kind": "knock"},
            {"t": 42.5, "kind": "kill", "kills": 1, "count": 1},
            {"t": 75.0, "kind": "champion"},
        ],
        "outages": [],
        "hud_changes": [],
    }
    if extra:
        data.update(extra)
    return data


def _write_eligible_recording(base, started, name, duration=90.0, *, mode="full", extra=None, payload=None):
    month = base / started.strftime("%Y-%m")
    month.mkdir(parents=True, exist_ok=True)
    video = month / f"{started:%Y-%m-%d_%H%M%S}_{name}.mp4"
    video.write_bytes(payload if payload is not None else bytes(range(256)) * 16)
    video.with_suffix(".jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    meta = _eligible_meta(video.name, started, duration=duration, mode=mode, extra=extra)
    video.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return video, meta


def _write_zip_entries(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(path, "w") as zf:
            for item in entries:
                if len(item) == 2:
                    info = zipfile.ZipInfo(item[0])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    data = item[1]
                else:
                    name, data, attr, compress = item
                    info = zipfile.ZipInfo(name)
                    info.compress_type = compress
                    if attr is not None:
                        info.external_attr = attr
                if isinstance(data, str):
                    data = data.encode("utf-8")
                zf.writestr(info, data)
    return path


def _valid_meta_bytes(schema_version=1, min_evo_version="0.8.9", started=None):
    ts = started or NOW_LOCAL.isoformat(timespec="seconds")
    return json.dumps({
        "format": rsp.PACK_FORMAT,
        "schema_version": schema_version,
        "min_evo_version": min_evo_version,
        "started": ts,
        "first_frame": 0.4,
        "audio": {"tracks": ["game"]},
        "size": [1280, 720],
        "clip_range": [10.0, 50.0],
        "match": {"legend": "恶灵", "map": "世界尽头", "mode": "ranked"},
        "events": [{"t": 20.0, "kind": "champion"}],
    }, ensure_ascii=False).encode("utf-8")


class SharePackUnitTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-rsp-unit-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def test_build_duo_meta_strict_whitelist_and_privacy(self):
        orig_dt = datetime(2026, 12, 26, 20, 15, 30, 250000, tzinfo=TZ_CN)
        raw_meta = {
            "started": orig_dt.isoformat(),
            "first_frame": 0.375,
            "audio": {"tracks": ["mix", "game", "mic"], "device": "HyperX Secret", "path": r"C:\Users\secret\a.mp4"},
            "size": [1920, 1080],
            "obs": {"path": r"C:\Users\secret\obs", "file": "raw.mkv", "embedded": True},
            "options": {"fps": 60, "source": "obs"},
            "encoder": "obs_nvenc_h264_tex",
            "local_file": r"C:\Users\secret\a.mp4",
            "match": {
                "legend": "恶灵",
                "map": "世界尽头",
                "mode": "ranked",
                "extra_secret": "should-drop",
                "account": {
                    "player_name": "SecretPilot99",
                    "evo_db": "evo_main.db",
                    "id": 42,
                    "platform": "steam",
                    "identity_short": "abcd1234",
                },
            },
            "events": [
                {"t": 5.0, "kind": "champion"},
                {"t": 20.0, "kind": "kill", "kills": 1},
                {"t": 25.0, "kind": "knock"},
                {"t": 30.0, "kind": "dead"},
                {"t": 45.25, "kind": "champion", "extra": "strip"},
                {"t": 95.0, "kind": "champion"},
            ],
        }
        cut_start = 12.5
        out = rsp.build_duo_meta(
            raw_meta,
            cut_start=cut_start,
            clip_range=[20.0, 50.0],
            clip_duration=60.0,
            keep_audio_tracks=True,
        )
        allowed = {
            "format", "schema_version", "min_evo_version", "started", "first_frame",
            "audio", "size", "clip_range", "match", "events",
        }
        self.assertEqual(set(out.keys()), allowed)
        self.assertEqual(out["format"], rsp.PACK_FORMAT)
        self.assertEqual(out["schema_version"], rsp.SUPPORTED_SCHEMA_VERSION)
        self.assertEqual(out["min_evo_version"], rsp.MIN_EVO_VERSION)
        self.assertEqual(out["audio"], {"tracks": ["mix", "game", "mic"]})
        self.assertEqual(out["size"], [1920, 1080])
        self.assertEqual(out["clip_range"], [20.0, 50.0])
        self.assertEqual(out["match"], {"legend": "恶灵", "map": "世界尽头", "mode": "ranked"})
        self.assertEqual(
            out["events"],
            [
                {"t": 7.5, "kind": "kill"},
                {"t": 12.5, "kind": "knock"},
                {"t": 17.5, "kind": "dead"},
                {"t": 32.75, "kind": "champion"},
            ],
        )

        # 校验带时区时间戳平移与首帧精度一致
        shifted_dt = datetime.fromisoformat(out["started"])
        self.assertEqual(shifted_dt.utcoffset(), timedelta(hours=8))
        self.assertAlmostEqual(
            shifted_dt.timestamp() + out["first_frame"],
            orig_dt.timestamp() + 0.375 + cut_start,
            places=5,
        )

        # 序列化结果不能出现任何敏感字段名与本机路径
        blob = json.dumps(out, ensure_ascii=False).lower()
        for token in (
            "player_name", "evo_db", "identity_short", "platform",
            "account", "obs", "options", "encoder", ":\\",
            "secretpilot99", "users", "secret", "raw.mkv", "should-drop",
        ):
            self.assertNotIn(token, blob)

        # 含盘符的 match 字段会被丢弃
        dirty_match = {
            "started": orig_dt.isoformat(),
            "match": {"legend": r"C:\Users\secret\wraith", "map": "D:/maps/we", "mode": "ranked"},
            "audio": {"tracks": ["system"]},
        }
        cleaned = rsp.build_duo_meta(dirty_match, keep_audio_tracks=True)
        self.assertEqual(cleaned["match"], {"mode": "ranked"})
        self.assertNotIn("audio", cleaned)

        no_audio = rsp.build_duo_meta(raw_meta, keep_audio_tracks=False)
        self.assertNotIn("audio", no_audio)

    def test_compute_clip_window_math_and_validation(self):
        for pad in (0.0, 15.0, 30.0):
            win = rsp.compute_clip_window(120.0, start=40.0, length=50.0, mode="clip", pad=pad)
            self.assertEqual(win["cut_start"], max(0.0, 40.0 - pad))
            self.assertEqual(win["cut_end"], min(120.0, 90.0 + pad))
            self.assertEqual(win["pad"], pad)

        # 选段边界钳制到 0 至 duration 且时长限制在 30 至 300 秒
        clamped_short = rsp.compute_clip_window(100.0, start=95.0, length=10.0, mode="clip", pad=15.0)
        self.assertEqual(clamped_short["selected_end"] - clamped_short["selected_start"], 30.0)
        self.assertEqual(clamped_short["selected_end"], 100.0)
        self.assertEqual(clamped_short["cut_start"], 55.0)
        self.assertEqual(clamped_short["cut_end"], 100.0)

        clamped_long = rsp.compute_clip_window(600.0, start=0.0, length=450.0, mode="clip", pad=0.0)
        self.assertEqual(clamped_long["selected_end"] - clamped_long["selected_start"], 300.0)
        self.assertEqual(clamped_long["cut_end"], 300.0)

        # 向后兼容关键帧只向前吸附 不截断开头
        kfs = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0]
        snapped = rsp.compute_clip_window(60.0, start=20.0, length=30.0, mode="clip", pad=15.0, keyframes=kfs)
        self.assertLessEqual(snapped["cut_start"], 5.0)
        self.assertEqual(snapped["cut_start"], 4.0)

        full = rsp.compute_clip_window(180.5, mode="full")
        self.assertEqual((full["cut_start"], full["cut_end"], full["duration"]), (0.0, 180.5, 180.5))

        for kwargs in (
            {"duration": 100.0, "pad": 10.0},
            {"duration": 29.9, "mode": "clip"},
            {"duration": 29.9, "mode": "full"},
            {"duration": 100.0, "mode": "unknown"},
        ):
            with self.assertRaises(rsp.PackError):
                rsp.compute_clip_window(**kwargs)

    def test_app_shell_save_file_contract(self):
        zip_filter = (("Evo 复盘包 (*.zip)", "*.zip"),)
        self.assertEqual(app_shell._default_ext(zip_filter), "zip")
        self.assertIsNone(app_shell._default_ext((("混合 (*.*)", "*.mp4;*.zip"),)))
        self.assertIsNone(app_shell._default_ext(()))

        self.assertEqual(app_shell._ensure_default_ext(r"C:\tmp\demo", zip_filter), r"C:\tmp\demo.zip")
        self.assertEqual(app_shell._ensure_default_ext(r"C:\tmp\demo.zip", zip_filter), r"C:\tmp\demo.zip")
        self.assertEqual(app_shell._ensure_default_ext(r"C:\tmp\demo.ZIP", zip_filter), r"C:\tmp\demo.ZIP")
        self.assertEqual(
            app_shell._ensure_default_ext(r"C:\tmp\2026.12.26_match", zip_filter),
            r"C:\tmp\2026.12.26_match.zip",
        )

        app_shell._PICK_LOCK.acquire()
        try:
            self.assertIsNone(app_shell.save_file(filters=zip_filter))
        finally:
            app_shell._PICK_LOCK.release()

        with patch.object(app_shell, "_save_file_dialog", return_value=r"C:\tmp\demo") as mocked:
            chosen = app_shell.save_file(start=str(self.work), default_name="demo.zip", filters=zip_filter)
            self.assertEqual(chosen, r"C:\tmp\demo.zip")
            mocked.assert_called_once()

    def test_full_lossless_pack_and_compact_args(self):
        src_mp4 = self.work / "full.mp4"
        src_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 8)
        out_zip = self.work / "full_pack.zip"
        meta = _eligible_meta(src_mp4.name, NOW_LOCAL, duration=120.0)
        with (
            patch.object(recorder, "mp4_duration", return_value=120.0),
            patch.object(rsp.subprocess, "Popen") as popen_mock,
        ):
            res = rsp.pack_for_friend(src_mp4, meta, out_zip, ffmpeg=None, mode="full", quality="lossless")
            popen_mock.assert_not_called()
        self.assertTrue(out_zip.is_file())
        self.assertEqual(res["mode"], "full")
        self.assertEqual(res["quality"], "lossless")
        with zipfile.ZipFile(out_zip, "r") as zf:
            infos = {info.filename: info for info in zf.infolist()}
            self.assertEqual(set(infos.keys()), {rsp.META_NAME, rsp.README_NAME, rsp.VIDEO_NAME})
            self.assertEqual(infos[rsp.VIDEO_NAME].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.read(rsp.VIDEO_NAME), src_mp4.read_bytes())

        for enc in ("h264_nvenc", "h264_amf", "h264_qsv"):
            args = rsp.build_compact_args(
                enc,
                src_mp4,
                self.work / "out.mp4",
                cut_start=5.0,
                cut_end=45.0,
                audio_tracks=["mix", "game", "mic"],
            )
            joined = " ".join(args)
            self.assertIn(enc, args)
            self.assertIn("force_original_aspect_ratio=decrease", joined)
            self.assertIn("force_divisible_by=2", joined)
            self.assertIn("fps=30", joined)
            self.assertIn("-c:a aac", joined)
            self.assertIn("-protocol_whitelist file", joined)
            self.assertIn("-map_metadata -1", joined)
            self.assertIn("handler_name=混音", joined)
            self.assertIn("handler_name=游戏", joined)
            self.assertIn("handler_name=麦克风", joined)

        with (
            patch.object(recorder, "mp4_duration", return_value=120.0),
            patch.object(rsp, "compact_encoder_candidates", return_value=[]),
        ):
            with self.assertRaisesRegex(rsp.PackError, "硬件 H.264"):
                rsp.pack_for_friend(
                    src_mp4, meta, self.work / "compact.zip",
                    ffmpeg="ffmpeg.exe", mode="full", quality="compact",
                )

    def test_open_share_pack_security_and_no_temp_leaks(self):
        good_meta = _valid_meta_bytes()
        fake_video = b"0" * 2048

        rejected_cases = [
            ("zipslip", _write_zip_entries(self.work / "slip.zip", [
                (rsp.META_NAME, good_meta), ("../evil.mp4", fake_video),
            ])),
            ("subdir", _write_zip_entries(self.work / "sub.zip", [
                (rsp.META_NAME, good_meta), ("sub/match.mp4", fake_video),
            ])),
            ("backslash", _write_zip_entries(self.work / "bs.zip", [
                (rsp.META_NAME, good_meta), (r"..\evil.mp4", fake_video),
            ])),
            ("symlink", _write_zip_entries(self.work / "sym.zip", [
                (rsp.META_NAME, good_meta),
                (rsp.VIDEO_NAME, fake_video, 0o120777 << 16, zipfile.ZIP_STORED),
            ])),
            ("directory", _write_zip_entries(self.work / "dir.zip", [
                (rsp.META_NAME, good_meta), (rsp.VIDEO_NAME, fake_video), ("extra/", b""),
            ])),
            ("duplicate_meta", _write_zip_entries(self.work / "dup.zip", [
                (rsp.META_NAME, good_meta), (rsp.META_NAME, good_meta), (rsp.VIDEO_NAME, fake_video),
            ])),
            ("oversized_meta", _write_zip_entries(self.work / "bigmeta.zip", [
                (rsp.META_NAME, b"{" + b" " * (rsp.MAX_META_BYTES + 10) + b"}"), (rsp.VIDEO_NAME, fake_video),
            ])),
            ("missing_video", _write_zip_entries(self.work / "novid.zip", [
                (rsp.META_NAME, good_meta), (rsp.README_NAME, b"hi"),
            ])),
            ("bad_format", _write_zip_entries(self.work / "badfmt.zip", [
                (rsp.META_NAME, json.dumps({"format": "other", "schema_version": 1}).encode("utf-8")),
                (rsp.VIDEO_NAME, fake_video),
            ])),
            ("bad_schema_str", _write_zip_entries(self.work / "ver_str.zip", [
                (rsp.META_NAME, _valid_meta_bytes(schema_version="1")), (rsp.VIDEO_NAME, fake_video),
            ])),
            ("bad_schema_zero", _write_zip_entries(self.work / "ver_0.zip", [
                (rsp.META_NAME, _valid_meta_bytes(schema_version=0)), (rsp.VIDEO_NAME, fake_video),
            ])),
            ("bad_schema_bool", _write_zip_entries(self.work / "ver_bool.zip", [
                (rsp.META_NAME, _valid_meta_bytes(schema_version=True)), (rsp.VIDEO_NAME, fake_video),
            ])),
        ]
        before = _pack_temp_dirs()
        for label, zip_path in rejected_cases:
            with self.subTest(case=label):
                with self.assertRaises(rsp.PackError):
                    rsp.open_share_pack(zip_path)
        self.assertEqual(_pack_temp_dirs() - before, set())

        # 超大视频限制触发拒绝并清理临时目录
        oversized = _write_zip_entries(self.work / "bigvid.zip", [
            (rsp.META_NAME, good_meta), (rsp.VIDEO_NAME, fake_video),
        ])
        with self.assertRaisesRegex(rsp.PackError, "大小限制"):
            rsp.open_share_pack(oversized, max_video_bytes=1024)
        self.assertEqual(_pack_temp_dirs() - before, set())

        # 高版本 schema_version 抛出 PackUpgradeError
        upgrade_zip = _write_zip_entries(self.work / "v99.zip", [
            (rsp.META_NAME, _valid_meta_bytes(schema_version=99, min_evo_version="0.9.5")),
            (rsp.VIDEO_NAME, fake_video),
        ])
        with self.assertRaises(rsp.PackUpgradeError) as ctx:
            rsp.open_share_pack(upgrade_zip)
        self.assertEqual(ctx.exception.min_evo_version, "0.9.5")
        self.assertEqual(_pack_temp_dirs() - before, set())

    def test_duo_ext_cleanup_called_on_failed_register(self):
        duo_ext.clear()
        self.addCleanup(duo_ext.clear)
        bad_video = self.work / "short.mp4"
        bad_video.write_bytes(b"short")
        cleaned = []
        with patch.object(recorder, "mp4_duration", return_value=12.0):
            with self.assertRaises(duo_ext.ExternalCoverageError):
                duo_ext.register(bad_video, cleanup=lambda: cleaned.append(True))
        self.assertEqual(cleaned, [True])

    def test_e2e_synthetic_clip_pack_auto_align(self):
        exe = _has_libx264()
        if not exe:
            self.skipTest("生成合成 MP4 需要带 libx264 的 FFmpeg")
        base = self.work / "synth"
        times = (25, 35, 50, 60)
        a_started = NOW_LOCAL
        b_started = NOW_LOCAL - timedelta(seconds=7)
        a_mp4 = make_recording(base, a_started, "SynthA", 75)
        b_mp4 = make_recording(base, b_started, "SynthB", 80)
        fixture(a_mp4, 0, "1920:1080", 30, 75, "navy", times=times)
        fixture(b_mp4, -7.4, "1280:720", 24, 80, "maroon", times=times)
        b_meta = json.loads(b_mp4.with_suffix(".json").read_text(encoding="utf-8"))
        b_meta["match"] = {
            "legend": "恶灵",
            "map": "世界尽头",
            "mode": "ranked",
            "account": {"player_name": "HiddenPlayer", "evo_db": "secret.db"},
        }
        b_meta["events"] = [{"t": 30.0, "kind": "kill"}, {"t": 55.0, "kind": "champion"}]
        b_meta["obs"] = {"path": r"C:\Users\secret\obs"}

        out_zip = self.work / "friend_clip.zip"
        pack_res = rsp.pack_for_friend(
            b_mp4, b_meta, out_zip,
            ffmpeg=exe, mode="clip", start=20.0, length=35.0, pad=15.0, quality="lossless",
        )
        cut_start = pack_res["cut_start"]
        self.assertLessEqual(cut_start, 5.0)
        with zipfile.ZipFile(out_zip, "r") as zf:
            infos = {info.filename: info for info in zf.infolist()}
            self.assertEqual(set(infos.keys()), {rsp.META_NAME, rsp.README_NAME, rsp.VIDEO_NAME})
            self.assertEqual(infos[rsp.VIDEO_NAME].compress_type, zipfile.ZIP_STORED)
            meta_text = zf.read(rsp.META_NAME).decode("utf-8")
            parsed_meta = json.loads(meta_text)
        self.assertNotIn("HiddenPlayer", meta_text)
        self.assertNotIn("secret.db", meta_text)
        self.assertNotIn("account", meta_text.lower())
        self.assertNotIn("obs", meta_text.lower())
        self.assertAlmostEqual(
            datetime.fromisoformat(parsed_meta["started"]).timestamp(),
            b_started.timestamp() + cut_start,
            places=2,
        )

        before = _pack_temp_dirs()
        mp4_path, pack_meta, cleanup = rsp.open_share_pack(out_zip)
        tmp_dir = mp4_path.parent
        self.assertTrue(tmp_dir.is_dir())
        try:
            a_meta = json.loads(a_mp4.with_suffix(".json").read_text(encoding="utf-8"))
            a_src = media.source(a_mp4, a_meta, media.revision(a_mp4))
            b_pack_src = media.source_external(mp4_path, media.revision(mp4_path, has_sidecar=False), pack_meta)
            result = media.Analysis(exe, threading.Event()).run(a_src, b_pack_src, 15.0, 35.0)
            expected_offset = cut_start - 7.4
            self.assertAlmostEqual(result["offset"], expected_offset, delta=0.08)
            self.assertEqual(result["method"], "画面")
        finally:
            cleanup()
        self.assertFalse(tmp_dir.exists())
        self.assertEqual(_pack_temp_dirs() - before, set())


class SharePackPanelTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-rsp-panel-"))
        self.db = self.work / "evo.db"
        self.conn = storage.connect(self.db)
        self.old_db = panel_app.app.config.get("DB")
        panel_app.app.config["DB"] = str(self.db)
        self.client = panel_app.app.test_client()
        self.token = panel_app.app.config["TOKEN"]
        self.base = panel_recordings.folder()
        self.created_roots = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        panel_recordings.stop_duo_alignment()
        duo_ext.clear()
        for root in self.created_roots:
            for item in (root, root.with_suffix(".json"), root.with_suffix(".jpg"), root.with_suffix(".favorite")):
                item.unlink(missing_ok=True)
        panel_recordings._invalidate_entries_cache()
        self.conn.close()
        if self.old_db is None:
            panel_app.app.config.pop("DB", None)
        else:
            panel_app.app.config["DB"] = self.old_db
        shutil.rmtree(self.work, ignore_errors=True)

    def _make_full(self, offset_hours=1, name="排位_恶灵", duration=120.0, **kwargs):
        started = NOW_LOCAL - timedelta(hours=offset_hours)
        video, meta = _write_eligible_recording(self.base, started, name, duration=duration, **kwargs)
        self.created_roots.append(video)
        panel_recordings._invalidate_entries_cache()
        return video, meta, f"{video.parent.name}/{video.stem}"

    def test_duo_pick_upgrade_and_valid_pack_lifecycle(self):
        upgrade_zip = _write_zip_entries(self.work / "future.zip", [
            (rsp.META_NAME, _valid_meta_bytes(schema_version=99, min_evo_version="0.9.5")),
            (rsp.VIDEO_NAME, bytes(range(256)) * 16),
        ])
        with patch.object(app_shell, "pick_file", return_value=str(upgrade_zip)):
            resp = self.client.post("/tools/duo-review/pick", data={"token": self.token})
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertIs(data["ok"], False)
        self.assertIs(data["upgrade"], True)
        self.assertEqual(data["min_version"], "0.9.5")
        self.assertEqual(data["update_url"], "/settings#h-update")
        self.assertIn("0.9.5", data["error"])

        valid_zip = _write_zip_entries(self.work / "teammate_pack.zip", [
            (rsp.META_NAME, _valid_meta_bytes(schema_version=1)),
            (rsp.README_NAME, rsp.README_TEXT),
            (rsp.VIDEO_NAME, bytes(range(256)) * 16, None, zipfile.ZIP_STORED),
        ])
        before = _pack_temp_dirs()
        with (
            patch.object(app_shell, "pick_file", return_value=str(valid_zip)),
            patch.object(recorder, "mp4_duration", return_value=60.0),
        ):
            resp = self.client.post("/tools/duo-review/pick", data={"token": self.token})
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        info = resp.get_json()
        self.assertIs(info["ok"], True)
        self.assertIs(info["is_pack"], True)
        self.assertIs(info["has_meta"], True)
        self.assertEqual(info["name"], "teammate_pack.zip")
        self.assertNotIn(str(self.work), body)
        self.assertNotIn("evo-duo-pack-", body)
        created_dirs = _pack_temp_dirs() - before
        self.assertEqual(len(created_dirs), 1)

        ext_id = info["ext_id"]
        stream = self.client.get(
            "/recordings/video",
            query_string={"duo": "1", "ext": ext_id, "t": self.token},
            headers={"Range": "bytes=0-15"},
        )
        self.assertEqual(stream.status_code, 206)
        self.assertEqual(stream.headers.get("Cache-Control"), "private, no-store")
        self.assertEqual(stream.data, bytes(range(16)))
        stream.close()

        panel_recordings.stop_duo_alignment()
        self.assertEqual(_pack_temp_dirs() - before, set())
        gone = self.client.get("/recordings/video", query_string={"duo": "1", "ext": ext_id, "t": self.token})
        self.assertEqual(gone.status_code, 404)

        with (
            patch.object(app_shell, "pick_file", return_value=str(valid_zip)),
            patch.object(recorder, "mp4_duration", return_value=60.0),
            patch.object(duo_ext, "register", side_effect=duo_ext.ExternalVideoError("bad video")),
        ):
            bad_resp = self.client.post("/tools/duo-review/pick", data={"token": self.token})
        self.assertEqual(bad_resp.status_code, 400)
        self.assertEqual(bad_resp.get_json()["error"], "bad video")
        self.assertEqual(_pack_temp_dirs() - before, set())

    def test_watch_page_eligibility_and_dialog(self):
        full_video, _meta, full_id = self._make_full(offset_hours=2, name="合格整局", duration=120.0)
        html_ok = self.client.get("/recordings/watch", query_string={"v": full_id}).get_data(as_text=True)
        self.assertIn('id="rec-duo-jump"', html_ok)
        self.assertIn('id="rec-share-friend-btn"', html_ok)
        self.assertIn('id="rec-share-friend-dialog"', html_ok)
        self.assertIn("已自动移除", html_ok)
        self.assertNotIn("静音", re.search(
            r'<dialog id="rec-share-friend-dialog".*?</dialog>', html_ok, re.S
        ).group(0))

        # 片段 黑屏 未完成 不足 30 秒均不显示双视角与发给朋友入口
        clip = make_clip(full_video, "击杀1", 1, 1, 10.0, 50.0, started=NOW_LOCAL - timedelta(hours=2))
        self.created_roots.append(clip)
        black_video, _, black_id = self._make_full(offset_hours=3, name="黑屏整局", duration=120.0, extra={"black": True})
        unfinished = make_recording(self.base, NOW_LOCAL - timedelta(hours=4), "未完成局_未完成", 120.0, sidecar=False)
        self.created_roots.append(unfinished)
        short_video, _, short_id = self._make_full(offset_hours=5, name="短局", duration=25.0)
        panel_recordings._invalidate_entries_cache()
        for rid in (f"{clip.parent.name}/{clip.stem}", black_id, f"{unfinished.parent.name}/{unfinished.stem}", short_id):
            with self.subTest(rid=rid):
                page = self.client.get("/recordings/watch", query_string={"v": rid}).get_data(as_text=True)
                self.assertNotIn('id="rec-duo-jump"', page)
                self.assertNotIn('id="rec-share-friend-btn"', page)
                self.assertNotIn('id="rec-share-friend-dialog"', page)
        self.assertTrue(black_video.exists() and short_video.exists())

    def test_share_pack_api_csrf_opaque_save_id_and_flow(self):
        video, _meta, rid = self._make_full(offset_hours=6, name="导出整局", duration=90.0)

        # 未带 CSRF 口令一律返回 403
        for endpoint in (
            "/recordings/share-pack/save-path",
            "/recordings/share-pack/start",
            "/recordings/share-pack/cancel",
            "/recordings/share-pack/reveal",
        ):
            self.assertEqual(self.client.post(endpoint, data={"v": rid}).status_code, 403)
        self.assertEqual(self.client.get("/recordings/share-pack/status", query_string={"job": "abc"}).status_code, 403)
        self.assertEqual(
            self.client.get("/recordings/share-pack/status", query_string={"job": "abc", "t": "wrong"}).status_code,
            403,
        )

        # 伪造 save_id 或直接传入本机路径一律拒绝
        out_zip = self.work / "exported.zip"
        for bad_id in ("forged-id", str(out_zip)):
            r_start = self.client.post("/recordings/share-pack/start", data={
                "token": self.token, "v": rid, "save_id": bad_id, "mode": "full", "quality": "lossless",
            })
            self.assertEqual(r_start.status_code, 400)
            r_reveal = self.client.post("/recordings/share-pack/reveal", data={
                "token": self.token, "save_id": bad_id,
            })
            self.assertEqual(r_reveal.status_code, 404)

        # 完整流程 save-path -> start -> status -> reveal
        with (
            patch.object(app_shell, "save_file", return_value=str(out_zip)),
            patch.object(recorder, "mp4_duration", return_value=90.0),
            patch.object(panel_recordings, "_open_file_location") as reveal_mock,
        ):
            r_save = self.client.post("/recordings/share-pack/save-path", data={"token": self.token, "v": rid})
            self.assertEqual(r_save.status_code, 200)
            raw_save = r_save.get_data(as_text=True)
            save_data = r_save.get_json()
            self.assertIs(save_data["ok"], True)
            self.assertEqual(save_data["name"], "exported.zip")
            self.assertNotIn(str(self.work), raw_save)
            save_id = save_data["save_id"]

            r_start = self.client.post("/recordings/share-pack/start", data={
                "token": self.token, "v": rid, "save_id": save_id, "mode": "full", "quality": "lossless",
            })
            self.assertEqual(r_start.status_code, 200)
            job_id = r_start.get_json()["job"]

            final = None
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                r_st = self.client.get(
                    "/recordings/share-pack/status",
                    query_string={"job": job_id, "t": self.token},
                )
                self.assertEqual(r_st.status_code, 200)
                snap = r_st.get_json()
                if snap["state"] in ("done", "error", "cancelled"):
                    final = snap
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final)
            self.assertEqual(final["state"], "done")
            self.assertEqual(final["name"], "exported.zip")
            self.assertEqual(final["save_id"], save_id)

            r_rev = self.client.post("/recordings/share-pack/reveal", data={"token": self.token, "save_id": save_id})
            self.assertEqual(r_rev.status_code, 200)
            reveal_mock.assert_called_once_with(out_zip)

            mp4_path, _meta, cleanup = rsp.open_share_pack(out_zip)
            try:
                self.assertEqual(mp4_path.read_bytes(), video.read_bytes())
            finally:
                cleanup()

            # 切换账号后原作用域 save_id 不可复用
            with patch.object(panel_recordings, "account_view", return_value={"account_id": 999}):
                r_cross = self.client.post("/recordings/share-pack/reveal", data={
                    "token": self.token, "save_id": save_id,
                })
                self.assertEqual(r_cross.status_code, 404)

            # 停止双视角对齐会清空已登记的 save_id
            panel_recordings.stop_duo_alignment()
            r_after = self.client.post("/recordings/share-pack/reveal", data={"token": self.token, "save_id": save_id})
            self.assertEqual(r_after.status_code, 404)


def main():
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite([
        loader.loadTestsFromTestCase(SharePackUnitTests),
        loader.loadTestsFromTestCase(SharePackPanelTests),
    ])
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
