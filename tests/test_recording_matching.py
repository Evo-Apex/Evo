"""双人复盘按账号查找整局、音画确认、任务与过期预览。"""

import json
import subprocess
import threading
import time
import unittest
from contextlib import closing
from datetime import timedelta, timezone
from unittest.mock import patch

from fake_game import _TEMP
from test_recording_accounts import _ident, _make_video
from test_recording_alignment import fixture
from test_recordings_page import NOW, make_clip, make_recording

import app_settings
import game_accounts
import panel_app
import panel_recordings as panel
import recorder
import recording_accounts
import recording_alignment_media as media
import recording_matching as matching
import storage
from recording_alignment import EvidenceError


def rid(video):
    return f"{video.parent.name}/{video.stem}"


def update(video, **changes):
    path = video.with_suffix(".json")
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta.update(changes)
    recorder.write_sidecar(video, meta)


class Matching(unittest.TestCase):
    def setUp(self):
        self.base = _TEMP.resolve() / self._testMethodName
        app_settings.set_value("recording_dir", str(self.base))
        app_settings.set_value("recording_duo", True)
        db = self.base.parent / "matching.db"
        storage.connect(db).close()
        panel_app.app.config["DB"] = str(db)
        self.client = panel_app.app.test_client()
        self.token = panel_app.app.config["TOKEN"]
        self.a = self.video("A")
        self.addCleanup(panel.stop_duo_alignment)
        if self._testMethodName != "test_mp4":
            self.enterContext(patch.object(panel, "_ffmpeg", return_value="ffmpeg"))
            self.enterContext(patch.object(recorder, "mp4_duration", return_value=365))

    def video(self, name, shift=0):
        p = make_recording(self.base, NOW + timedelta(seconds=shift), name, 365)
        p.write_bytes(name.encode() * 4096)
        return p

    def post(self, **kwargs):
        return self.client.post("/recordings/duo/match", data={
            "token": self.token, "a": rid(self.a), "start": 10, "length": 30, **kwargs})

    def search(self, **kwargs):
        response = self.post(**kwargs)
        self.assertIn("job", response.json)
        self.job = response.json["job"]
        panel._duo_job.thread.join(20)
        self.assertFalse(panel._duo_job.thread.is_alive())
        data = self.post(job=self.job, **kwargs).json
        self.assertIn("state", data)
        return data

    def test_page(self):
        # recordings_duo.html 只有一份整局也能选择 A，只剩高光时解释限制。
        page = self.client.get("/recordings/duo").text
        self.assertIn('id="duo-match" data-url="/recordings/duo/match"', page)
        self.assertNotIn('id="duo-a" disabled', page)
        self.assertIn(rid(self.a), page)
        make_clip(self.a, "击杀1", 1, 1, 1, 80, folder=self.base / "highlights")
        self.a.unlink()
        page = self.client.get("/recordings/duo").text
        self.assertIn('id="duo-a" disabled', page)
        self.assertIn("仅支持整局录像", page)

    def test_scope(self):
        self.assertEqual(self.post(token="").status_code, 403)
        self.assertEqual(self.post(b="任意路径").status_code, 400)
        for key in ("../A", "C:/a", "2026-01/../../a"):
            self.assertEqual(self.post(a=key).status_code, 404)
        for n in (29.999, 301, "inf", "nan"):
            self.assertEqual(self.post(length=n).status_code, 400)
        self.assertEqual(self.search()["state"], "none")
        self.video("远", 3600)
        self.assertEqual(self.search()["state"], "none")
        make_clip(self.a, "击杀1", 1, 1, 1, 80, folder=self.base / "highlights")
        make_clip(self.a, "剪辑1", 1, 1, 2, 90)
        update(self.video("导出"), highlight={"kind": "edit", "pieces": []})
        update(self.video("仅高光"), match={"recording_mode": "highlights"})
        update(self.video("中断"), obs={"stopped_early": True})
        update(self.video("黑屏"), black=True)
        update(self.video("掉帧"), outages=[[1, 3]])
        self.video("未完成")
        with patch.object(media.Analysis, "run") as run:
            self.assertEqual(self.search()["state"], "clips")
            run.assert_not_called()
        with recorder.library_lock(self.a):
            self.assertNotEqual(self.post().status_code, 200)

    def test_duplicates_cache_and_versions(self):
        copy = self.video("副本")
        copy.write_bytes(self.a.read_bytes())
        link = self.video("硬链接")
        link.unlink()
        link.hardlink_to(self.a)
        b = self.video("B", 4)
        update(b, started=(NOW + timedelta(seconds=4)).astimezone(timezone.utc).isoformat())
        twin = self.video("重复B", 4)
        twin.write_bytes(b.read_bytes())
        with patch.object(media.Analysis, "run", return_value={"offset": 4.375123, "method": "画面"}) as run:
            data = self.search()
            self.assertEqual(data["state"], "unique")
            self.assertEqual(len(data["matches"]), 1)
            self.assertEqual(self.search()["matches"], data["matches"])
            self.assertEqual(run.call_count, 1)
            item = data["matches"][0]
            self.assertEqual(item["rough"], 4)
            self.assertAlmostEqual(item["b"], 5.624877)
            self.assertEqual(item["duration"], 30)
            key = item["id"]
            args = dict(v=key, version=item["version"], duo=1, t=self.token)
            with self.client.get("/recordings/video", query_string=args, headers={"Range": "bytes=0-15"}) as r:
                self.assertEqual(r.status_code, 206)
            self.assertEqual(self.post(job=self.job, start=11).status_code, 409)
            chosen = b if rid(b) == key else twin
            update(chosen, first_frame=.7)
            self.assertEqual(self.post(job=self.job).status_code, 409)
            self.assertEqual(self.client.get("/recordings/video", query_string=args).status_code, 409)
            self.search()
            self.assertEqual(run.call_count, 2)
            chosen = b if rid(b) == panel._duo_job.result["matches"][0]["id"] else twin
            chosen.unlink()
            self.assertEqual(self.post(job=self.job).status_code, 404)

    def test_multiple_partial_and_short(self):
        self.video("B", -1)
        self.video("C", 1)
        result = {"offset": 0, "method": "画面"}
        with patch.object(media.Analysis, "run", return_value=result) as run:
            for n in (90, 180, 300):
                data = self.search(length=n)
                self.assertEqual(data["state"], "multiple")
                self.assertEqual(len(data["matches"]), 2)
                self.assertEqual(len(data["matches"][0]["windows"]), 2)
            run.side_effect = [result, media.AlignmentError("解码失败")]
            data = self.search()
            self.assertEqual((data["state"], data["checked"], data["total"]), ("partial", 1, 2))
            with patch.dict(matching.SEARCH, limit=1):
                run.side_effect = None
                self.assertEqual(self.search(start=12)["state"], "partial")
            run.side_effect = EvidenceError("证据不足")
            self.assertEqual(self.search(start=13)["state"], "unconfirmed")
            run.side_effect = None
            run.return_value = dict(result, offset=10.000001)
            self.assertEqual(self.search()["state"], "short")
            run.return_value = dict(result, offset=10)
            self.assertEqual(self.search(start=335)["state"], "multiple")

    def test_changed_before_analysis(self):
        self.video("B")
        c = self.video("C")
        rank = matching.candidates

        def replace_after_listing(*args):
            ids, short = rank(*args)
            c.write_bytes(b"changed")
            return ids, short

        with (patch.object(matching, "candidates", replace_after_listing),
              patch.object(media.Analysis, "run", return_value={"offset": 0, "method": "画面"}) as run):
            data = self.search()
            self.assertEqual((data["state"], data["failed"], run.call_count), ("partial", 1, 1))
            self.a.unlink()
            self.assertEqual(self.post(job=self.job).status_code, 404)

    def test_cancel_and_timeout(self):
        self.video("B")
        self.video("C")
        entered = threading.Event()

        def wait(worker, *args):
            entered.set()
            worker.cancel.wait(3)
            worker.check()

        with patch.object(media.Analysis, "run", wait):
            job = self.post().json["job"]
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.post(job=job).json["total"], 2)
            self.assertIn("error", self.post().json)
            self.assertTrue(self.post(job=job, cancel=1).json["cancelled"])
            panel._duo_job.thread.join(2)
            self.assertEqual(self.post(job=job).status_code, 409)

        def expire(worker, *args):
            worker.deadline = 0
            worker.check()

        with patch.object(media.Analysis, "run", expire):
            data = self.search()
            self.assertEqual((data["checked"], data["state"]), (0, "partial"))
            self.assertTrue(data["timeout"])

    def test_accounts(self):
        db = self.base.parent / "evo_person_scope.db"
        panel_app.app.config["DB"] = str(db)
        owners = []
        with closing(storage.connect(db)) as conn:
            for i in range(2):
                identity = _ident("steam", str(76561198000010001 + i), "Twin")
                account = game_accounts.resolve_platform_account(conn, identity, player_name="Twin")
                meta = recording_accounts.build_account_meta(account, identity=identity, player_name="Twin", db_name=db.name)
                owners.append((account, meta))
                storage.insert_match(conn, {"started_at": f"2026-01-0{i+1} 12:00:00", "ended_at": f"2026-01-0{i+1} 12:03:00",
                                            "player_name": "Twin", "account_id": account, "mode": "ranked"})
        self.a = _make_video(self.base, NOW, "A1", account=owners[0][1])
        b = _make_video(self.base, NOW, "B1", account=owners[0][1], size=2000)
        other = _make_video(self.base, NOW, "C2", account=owners[1][1], size=2200)
        with self.client.session_transaction() as sess:
            sess["account"] = owners[0][0]
        with patch.object(media.Analysis, "run", return_value={"offset": 0, "method": "画面"}) as run:
            data = self.search()
            self.assertEqual([m["id"] for m in data["matches"]], [rid(b)])
            self.assertEqual(run.call_count, 1)
            self.assertEqual(self.post(a=rid(other)).status_code, 404)
            with self.client.session_transaction() as sess:
                sess["account"] = owners[1][0]
            self.assertEqual(self.post(job=self.job).status_code, 404)
            self.assertEqual(self.post().status_code, 404)
            self.assertTrue(panel._duo_job.cancel.is_set())
            with self.client.session_transaction() as sess:
                sess["account"] = owners[0][0]
            self.search()
            self.assertEqual(run.call_count, 2)
            update(b, match={"account": owners[1][1]})
            self.assertEqual(self.post(job=self.job).status_code, 404)
            self.assertEqual(self.search()["state"], "none")
            with self.client.session_transaction() as sess:
                sess["account"] = "all"
            self.assertIn("error", self.post().json)

    def test_rank(self):
        q = matching.Query(NOW.timestamp(), 10, 30, 20, {"map": "A"})
        good = dict(id="B", end=NOW + timedelta(seconds=125), duration=120, duo_full=True, only_clips=False,
                    match={"id": 9, "kills": 5}, events=[dict(kind="champion", t=15)])
        wrong = dict(good, id="C", events=[], match={"id": 1, "map": "A"})
        for count in (100, 500, 1000):
            cards = [dict(wrong, end=NOW - timedelta(minutes=i)) for i in range(count - 2)]
            t = time.perf_counter()
            ids, short = matching.candidates(q, [*cards, wrong, good])
            print(count, "份模拟卡片筛选", round((time.perf_counter() - t) * 1000, 2), "ms")
            self.assertEqual(ids, ["B", "C"])
            self.assertFalse(short)
        self.assertEqual(matching.candidates(q, [dict(good, end=NOW + timedelta(seconds=135))]), ([], True))

    def test_mp4(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("生成合成 MP4 需要带 libx264 的 FFmpeg")
        b = self.video("B", -7)
        wrong = self.video("C")
        for path, shift, size, fps, color, times in (
            (self.a, 0, "1920:1080", 30, "navy", (12, 26)),
            (b, -7.4, "1280:720", 24, "maroon", (12, 26)),
            (wrong, 0, "1280:720", 24, "black", (17, 34)),
        ):
            fixture(path, shift, size, fps, 55, color, times)
            update(path, duration=55)
        def local_matches(items):
            # 错局和 A 共用同一个本地编号，正确视角的编号、个人统计都不同。
            for item in items:
                other = item["id"] == rid(b)
                item["match"] = {"id": 7 if other else 3, "kills": 8 if other else 0}
            return items

        with patch.object(panel, "attach_matches", local_matches):
            data = self.search()
        self.assertEqual((data["state"], data["checked"]), ("unique", 2))
        hit, = data["matches"]
        self.assertEqual(hit["id"], rid(b))
        self.assertAlmostEqual(hit["offset"], -7.4, delta=.05)
        self.assertAlmostEqual(self.search(a=rid(b), start=17.4)["matches"][0]["offset"], 7.4, delta=.05)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Matching)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
