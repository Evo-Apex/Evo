"""双端房间的消息白名单、撤销、账号隔离和逐片授权。"""

import json
import multiprocessing
import queue
import shutil
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fake_game import _TEMP

import app_settings
import game_accounts
import panel_app
import panel_recording_room as api
import panel_recordings as panel
import recorder
import recording_accounts
import recording_alignment_media as media
import recording_room_match as match
import storage
from duo_lab import Loopback, setup
from recording_alignment import AlignmentError
from recording_matching import Query
from recording_room import Room
from test_recording_accounts import _ident, _make_video
from test_recording_alignment import feed
from test_recording_matching import rid, update
from test_recordings_page import NOW, make_recording


class Wire(Loopback):
    def __init__(self, incoming, outgoing):
        super().__init__(incoming, outgoing)
        self.history = []

    def send(self, message):
        super().send(message)
        self.history.append(json.loads(json.dumps(message)))

    def ops(self):
        return [m["op"] for m in self.history]


def pair():
    a, b = queue.Queue(), queue.Queue()
    return Wire(a, b), Wire(b, a)


def evidence(shift=0, count=1):
    return [dict(events=[list(e) for e in feed(shift)], energy="") for _ in range(count)]


def _endpoint(link, host, control):
    app = setup(link, host)
    client = app.test_client()
    local, = panel.folder().glob("*/*.mp4")
    state = {}
    while True:
        op, params = control.recv()
        if op == "stop":
            panel.stop_duo_alignment()
            return
        if op == "inspect":
            params["id"] = rid(local)
        if op in ("create", "offer", "share"):
            params["version"] = state["version"]
        if op == "share":
            result = state["result"]
            params.update(start=result["a" if host else "b"], length=result["duration"])
        response = client.post("/recordings/duo/room", data=dict(
            op=op, key=state.get("key", ""), token=app.config["TOKEN"], **params))
        state = response.json
        control.send({k: state[k] for k in ("state", "code", "result", "error", "total") if k in state})


class Integration(unittest.TestCase):
    def test_two_processes(self):
        exe = recorder.find_ffmpeg()
        if not exe or b"libx264" not in subprocess.check_output([exe, "-hide_banner", "-encoders"], timeout=10):
            self.skipTest("生成合成 MP4 需要带 libx264 的 FFmpeg")
        ctx = multiprocessing.get_context("spawn")
        q, r = ctx.Queue(32), ctx.Queue(32)

        def launch(link, host):
            pipe, child = ctx.Pipe()
            proc = ctx.Process(target=_endpoint, args=(link, host, child), daemon=True)
            proc.start()
            child.close()

            def stop():
                if proc.is_alive():
                    pipe.send(("stop", {}))
                proc.join(5)
                pipe.close()
                self.assertEqual(proc.exitcode, 0)

            self.addCleanup(stop)
            return pipe

        def send(pipe, op="poll", **values):
            pipe.send((op, values))
            self.assertTrue(pipe.poll(75))
            data = pipe.recv()
            if "error" in data:
                self.fail(data["error"])
            return data

        def wait(pipe, state):
            deadline = time.monotonic()+65
            while time.monotonic() < deadline:
                data = send(pipe)
                if data["state"] == state:
                    return data
                time.sleep(.03)
            self.fail(state)

        a, b = launch(Loopback(q, r), True), launch(Loopback(r, q), False)
        send(a, "inspect")
        wait(a, "select")
        invite = send(a, "create", start=1.2, length=35)
        send(b, "join", code=invite["code"])
        wait(a, "request")
        send(a, "approve")
        send(a, "publish")
        wait(b, "search")
        send(b, "find")
        self.assertEqual(wait(b, "choose")["total"], 1)
        send(b, "inspect")
        wait(b, "candidate")
        send(b, "offer", start=8.2, length=35)
        wait(a, "consent")
        send(a, "accept")
        deadline = time.monotonic()+65
        while time.monotonic() < deadline:
            x, y = send(a), send(b)
            if x["state"] == y["state"] == "confirm":
                break
            time.sleep(.03)
        else:
            self.fail("双方未完成核对")
        self.assertEqual(x["result"], y["result"])
        self.assertAlmostEqual(x["result"]["offset"], -7.4, delta=.05)
        self.assertAlmostEqual(x["result"]["duration"], 34.6, delta=.05)
        send(a, "share")
        send(b, "share")
        wait(a, "ready")
        wait(b, "ready")


class Protocol(unittest.TestCase):
    def setUp(self):
        left, right = pair()
        self.a, self.b = Room(left, True), Room(right, False)
        self.a.create(Query(100, 10, 90, 1, {"map": "private"}), True)

    def connect(self):
        a, b = self.a, self.b
        b.join(a.code)
        a.pump()
        a.approve()
        b.pump()
        self.assertIsNone(b.query)
        self.assertEqual(a.link.ops(), ["pending", "approve"])
        a.publish()
        b.pump()
        self.assertEqual(a.link.history[-1]["data"], dict(origin=100, start=10, length=90, champion=None))

    def test_consent_wire_and_final(self):
        self.connect()
        a, b = self.a, self.b
        self.assertRaises(AlignmentError, a.features, [])
        self.assertRaises(AlignmentError, b.share, True)
        b.state = "candidate"
        b.propose(3, 90, 7, True)
        a.pump()
        self.assertEqual(a.link.ops(), ["pending", "approve", "query"])
        self.assertEqual(b.link.ops(), ["join", "offer"])
        self.assertRaises(AlignmentError, b.features, [])
        a.accept()
        b.pump()
        self.assertRaises(AlignmentError, a.features, [dict(evidence()[0], path="private")]*2)
        self.assertNotIn("features", a.link.ops())
        a.features(evidence(count=2))
        b.features(evidence(.4, 2))
        a.pump()
        b.pump()
        a.pump()
        self.assertEqual(a.result, dict(a=10.4, b=3, duration=89.6, offset=7.4))
        a.share(True)
        b.pump()
        self.assertRaises(AlignmentError, a.handoff)
        self.assertRaises(AlignmentError, b.handoff)
        b.share(False)
        a.pump()
        self.assertEqual(a.handoff(), b.handoff())
        self.assertEqual(a.handoff(), dict(a.result, game_a=True, game_b=False))
        for link in (a.link, b.link):
            self.assertNotIn("media", link.ops())
            for msg in link.history:
                self.assertEqual(set(msg), {"op", "room", "guest", "seq", "data"})
                if msg["op"] == "features":
                    self.assertTrue(all(set(row) == {"events", "energy"} for row in msg["data"]))
        b.close()
        self.assertRaises(AlignmentError, a.pump)
        self.assertRaises(AlignmentError, b.handoff)
        self.assertRaises(AlignmentError, a.handoff)

    def test_admission(self):
        a, b = self.a, self.b
        code = a.code
        self.assertRaises(AlignmentError, a.join, code)
        self.assertRaises(AlignmentError, a.create, a.query, False)
        b.join(code)
        self.assertRaises(AlignmentError, b.join, code)
        a.pump()
        third = Room(b.link, False)
        third.join(code)
        a.pump()
        self.assertEqual(a.link.ops(), ["pending", "denied"])
        self.assertTrue(a.guest == b.guest)
        a.close("reject")
        with self.assertRaisesRegex(AlignmentError, "拒绝"):
            b.pump()

    def test_wrong_expired_and_throttle(self):
        a, b = self.a, self.b
        bad = str((int(a.code) + 1) % 100000000).zfill(8)
        for _ in range(4):
            guest = Room(b.link, False)
            guest.join(bad)
            a.pump()
            self.assertRaises(AlignmentError, guest.pump)
        b.join(bad)
        with self.assertRaisesRegex(AlignmentError, "过多"):
            a.pump()
        a.expires = 0
        with self.assertRaisesRegex(AlignmentError, "过期"):
            a.pump()

    def test_order_and_replay(self):
        self.connect()
        a, b = self.a, self.b
        last = a.link.history[-1]
        a.link.send(last)
        a.link.send(dict(last, room="old", seq=10, op="share"))
        b.pump()
        self.assertEqual(b.state, "search")
        a.link.send(dict(last, seq=last["seq"]+2))
        self.assertRaises(AlignmentError, b.pump)
        fresh = Room(a.link, True)
        fresh.create(a.query, False)
        self.assertFalse(fresh.sid == a.sid)
        fresh.link.incoming.put(json.dumps(last))
        fresh.pump()
        self.assertEqual(fresh.state, "waiting")
        self.assertRaises(AlignmentError, fresh.handoff)

    def test_intersections_and_conflicts(self):
        def verify(q, offer, windows, left, right):
            return match.verify(q, offer, windows, match.decode(left, windows, False), match.decode(right, windows, False))

        for n in (30, 90, 180, 300):
            q = Query(100, 12, n, None, {})
            for d in (-7, 7):
                offer = dict(start=12-d, length=n, rough=d, game=False)
                windows = match.windows(q, offer)
                data = evidence(count=len(windows))
                self.assertEqual(verify(q, offer, windows, data, data),
                                 dict(a=12, b=12-d, duration=n, offset=d))
                for a, b, length in windows:
                    self.assertTrue(12 <= a < a+length <= 12+n and 12-d <= b < b+length <= 12-d+n)
        for n in (29.999999, 300.000001, float("nan")):
            self.assertRaises(AlignmentError, match.span, 0, n)
        q = Query(100, 12, 30, None, {})
        short = dict(offer, length=30)
        w = match.windows(q, short)
        for wrong in (evidence(.1), [dict(events=[], energy="")], [dict(evidence()[0], path="x")],
                      [dict(evidence()[0], energy="ff")]):
            self.assertRaises(AlignmentError, verify, q, short, w, evidence(), wrong)
        self.assertRaises(AlignmentError, verify, q, offer, windows, data, evidence()+evidence(.2))
        self.assertRaises(AlignmentError, match.parse_query, dict(match.public_query(q), token="x"))


class Panel(unittest.TestCase):
    def setUp(self):
        self.base = _TEMP.resolve() / self._testMethodName
        self.db = self.base.with_suffix(".db")
        storage.connect(self.db).close()
        app_settings.set_value("recording_dir", str(self.base))
        app_settings.set_value("recording_duo", True)
        self.link, remote = pair()
        self.peer = Room(remote, False)
        self.app = panel_app.app
        self.client = self.app.test_client()
        self.enterContext(patch.dict(self.app.config, DB=str(self.db), DUO_LINK=self.link))
        self.enterContext(patch.object(panel, "_ffmpeg", return_value="ffmpeg"))
        self.enterContext(patch.object(recorder, "mp4_duration", return_value=365))
        self.enterContext(patch.object(media.Analysis, "_run", return_value=((1280, 720), None)))
        self.enterContext(patch.object(media.Analysis, "_picture", return_value=feed()))
        self.video = make_recording(self.base, NOW, "local", 365)
        self.key = ""
        api._attempts.clear()
        self.addCleanup(panel.stop_duo_alignment)

    def post(self, op, **values):
        data = dict(token=self.app.config["TOKEN"], op=op, key=self.key)
        data.update(values)
        r = self.client.post("/recordings/duo/room", data=data)
        self.assertEqual(r.status_code, 200)
        if "key" in r.json:
            self.key = r.json["key"]
        return r.json

    def wait(self):
        for _ in range(100):
            result = self.post("poll")
            if not result.get("busy"):
                return result
            time.sleep(.01)
        self.fail("分析超时")

    def host(self):
        self.post("inspect", id=rid(self.video))
        self.version = self.wait()["version"]
        made = self.post("create", version=self.version, start=10, length=90)
        self.peer.join(made["code"])
        self.post("poll")
        self.post("approve")
        self.post("publish")
        self.peer.pump()
        self.peer.state = "candidate"
        self.peer.propose(10, 90, 0, False)
        self.post("poll")
        self.post("accept")
        self.peer.pump()

    def ready(self):
        self.host()
        self.peer.features(evidence(count=2))
        self.wait()
        self.peer.pump()
        self.peer.share(False)
        self.post("poll")
        self.assertEqual(self.post("share", version=self.version, start=10, length=90)["state"], "ready")
        self.peer.pump()

    def test_default_and_token(self):
        """_recording_room.html 和传输脚本都只随实验房间加载。"""
        with patch.dict(self.app.config, DUO_LINK=None):
            page = self.client.get("/recordings/duo?room=host").text
            self.assertNotIn("recording_room.js", page)
            self.assertNotIn("recording_peer.js", page)
            self.assertEqual(self.client.post("/recordings/duo/room", data={"token": self.app.config["TOKEN"]}).status_code, 404)
        self.assertEqual(self.client.post("/recordings/duo/room").status_code, 403)
        with patch.object(panel, "entries", side_effect=AssertionError):
            page = self.client.get("/recordings/duo?room=guest").text
            for script in ("recording_room.js", "recording_peer.js", "recording_stream.js", "recording_sync.js", "recording_duo.js"):
                self.assertIn(script, page)

    def test_expired_and_reopened(self):
        self.ready()
        old = self.key
        api._active.room.expires = 0
        with self.app.test_request_context():
            self.assertRaises(AlignmentError, api.authorize_chunk, old, 10, 11)
        self.key = ""
        self.post("inspect", id=rid(self.video))
        self.assertFalse(old == self.key)
        self.assertIn("error", self.post("leave", key=old))
        self.assertEqual(self.wait()["state"], "select")

    def test_bounds(self):
        self.ready()
        with self.app.test_request_context():
            self.assertRaises(AlignmentError, api.authorize_chunk, self.key, 9.999999, 11)
        self.assertIsNone(api._active)

    def test_reselect_after_consent(self):
        self.ready()
        self.assertIn("error", self.post("create", version=self.version, start=11, length=90))
        self.assertIsNone(api._active)
        self.assertRaises(AlignmentError, self.peer.handoff)

    def test_no_early_media(self):
        self.host()
        with self.app.test_request_context():
            self.assertRaises(AlignmentError, api.authorize_chunk, self.key, 10, 11)
        self.assertNotIn("features", self.link.ops())

    def test_unverified_track(self):
        self.post("inspect", id=rid(self.video))
        data = self.wait()
        self.assertFalse(data["hasGame"])
        self.assertIn("error", self.post("create", version=data["version"], start=10, length=30, game=1))
        self.assertFalse(self.link.ops())

    def signal(self):
        sdp = "v=0\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\na=fingerprint:sha-256 test\r\n"
        self.assertEqual(self.post("signal", sdp=sdp)["state"], "ready")
        self.peer.pump()
        self.assertEqual(self.peer.remote_sdp, sdp)
        self.peer.signal(sdp)
        self.assertEqual(self.post("poll")["sdp"], sdp)
        self.assertEqual(self.post("signal", sdp=sdp)["sdp"], sdp)
        self.assertEqual(self.link.ops().count("signal"), 1)
        self.assertRaises(AlignmentError, self.peer.signal, sdp + "m=audio 9 RTP/AVP 0\r\n")

    def test_block_authorization(self):
        self.assertIn("error", self.post("block", offset=0, length=1))
        self.ready()
        self.signal()
        with patch.object(api.Clip, "prepare", return_value=dict(preparing=True)) as prep:
            self.post("prepare", start=0, length=360, game=1)
            _, src, start, duration = prep.call_args.args
            self.assertEqual((src.game, start, duration), (None, 10, 90))
        clip = api._active.clip
        with patch.object(clip, "read", return_value=b"part"), patch.object(
                api, "authorize_chunk", wraps=api.authorize_chunk) as check:
            data = dict(token=self.app.config["TOKEN"], op="block", key=self.key, offset=0, length=4)
            response = self.client.post("/recordings/duo/room", data=data)
            self.assertEqual(response.data, b"part")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(check.call_count, 2)
            for args, kwargs in check.call_args_list:
                self.assertEqual((args, kwargs), ((self.key, 10, 100), {"game": False}))
        with patch.object(clip, "read", side_effect=lambda *_: self.peer.close() or b"part"):
            self.assertIn("error", self.post("block", offset=4, length=4))
        self.assertIsNone(api._active)
        self.assertTrue(clip.cancel.is_set())

    def test_segment_authorization_and_cancel(self):
        self.ready()
        self.signal()
        request = dict(index=2, serial=1, rate=850)
        with patch.object(api.Clip, "prepare", return_value=dict(preparing=True)) as prep:
            self.assertTrue(self.post("prepare", **request)["preparing"])
            _, src, start, duration = prep.call_args.args
            self.assertEqual((src.game, start, duration), (None, 14.8, 3.2))
        clip = api._active.clip
        clip.encoded, clip.encoder = b"part", "h264_amf"
        clip.info = dict(size=4, hash="a"*64)
        with patch.object(api, "authorize_chunk", wraps=api.authorize_chunk) as check:
            self.assertEqual(self.post("prepare", **request)["lo"], 4.8)
            self.assertEqual(check.call_count, 2)
            data = dict(token=self.app.config["TOKEN"], op="block", key=self.key, offset=0, length=4, **request)
            self.assertEqual(self.client.post("/recordings/duo/room", data=data).data, b"part")
            self.assertEqual(check.call_count, 4)
            for args, kwargs in check.call_args_list:
                self.assertEqual((args, kwargs), ((self.key, 14.8, 18), {"game": False}))
        self.assertTrue(self.post("cancelPart", **request)["cancelled"])
        self.assertTrue(clip.done.is_set())
        self.assertTrue(self.post("prepare", **request)["stale"])
        request["serial"] = 2
        with patch.object(api.Clip, "prepare", side_effect=AssertionError):
            self.assertEqual(self.post("prepare", **request)["size"], 4)
        session = api._active
        session.room.expires = 0
        self.assertIn("error", self.post("block", offset=0, length=4, **request))
        self.assertFalse(session.parts)
        self.assertTrue(session.cancel.is_set())

    def test_part_outside_consent(self):
        self.ready()
        self.signal()
        with patch.object(api.Clip, "prepare", side_effect=AssertionError) as prep:
            self.assertIn("error", self.post("prepare", index=29, serial=1, rate=420))
            prep.assert_not_called()

    def test_prepare_requires_connection_setup(self):
        self.ready()
        with patch.object(api.Clip, "prepare", side_effect=AssertionError) as prep:
            self.assertIn("error", self.post("prepare"))
            prep.assert_not_called()

    def test_changed_before_block(self):
        self.ready()
        self.signal()
        update(self.video, first_frame=2)
        self.assertIn("error", self.post("block", offset=0, length=1))
        self.assertIsNone(api._active)

    def test_gate(self):
        self.ready()
        self.assertFalse(any(rid(self.video) in json.dumps(m) or self.version in json.dumps(m)
                             or self.app.config["TOKEN"] in json.dumps(m) for m in self.link.history))
        with self.app.test_request_context():
            plan, src, track = api.authorize_chunk(self.key, 10, 100)
            self.assertIsNone(track)
            self.assertEqual(src.path, self.video)
            self.assertEqual(plan, self.peer.handoff())
            self.assertRaises(AlignmentError, api.authorize_chunk, "old", 10, 30)
            self.assertRaises(AlignmentError, api.authorize_chunk, self.key, 10, 11, game=True)
            self.assertRaises(AlignmentError, api.authorize_chunk, self.key, 10, 11)

    def test_revoke(self):
        self.ready()
        self.peer.close()
        with self.app.test_request_context():
            self.assertRaises(AlignmentError, api.authorize_chunk, self.key, 10, 20)
        self.assertIsNone(api._active)

    def test_change(self):
        self.ready()
        update(self.video, first_frame=1.2)
        self.assertIn("error", self.post("poll"))
        self.assertRaises(AlignmentError, self.peer.pump)

    def test_delete(self):
        self.host()
        self.video.unlink()
        self.assertIn("error", self.post("poll"))
        self.assertNotIn("features", self.link.ops())

    def test_cancel_analysis(self):
        self.host()
        started = threading.Event()

        def work(worker, *args):
            started.set()
            worker.cancel.wait(2)
            worker.check()

        with patch.object(media.Analysis, "_picture", work):
            self.post("poll")
            self.assertTrue(started.wait(2))
            self.peer.close()
            self.assertIn("error", self.post("poll"))
            panel._room_thread.join(2)
            self.assertFalse(panel._room_thread.is_alive())
            self.assertNotIn("features", self.link.ops())

    def guest(self):
        self.peer = Room(self.peer.link, True)
        self.peer.create(Query(NOW.timestamp()+.4, 10, 90, None, {}), False)
        self.post("join", code=self.peer.code)
        self.peer.pump()
        self.peer.approve()
        self.peer.publish()
        self.assertEqual(self.post("poll")["state"], "search")
        self.post("find")
        return self.wait()

    def test_local_candidates(self):
        other = make_recording(self.base, NOW, "other", 365)
        result = self.guest()
        self.assertCountEqual(result["choices"], [rid(self.video), rid(other)])
        self.post("inspect", id=rid(self.video))
        old = self.wait()["version"]
        self.post("inspect", id=rid(other))
        self.assertFalse(self.wait()["version"] == old)
        self.assertIn("error", self.post("offer", start=10, length=90, version=old))
        self.assertEqual(self.link.ops(), ["join", "leave"])

    def test_clips(self):
        update(self.video, match={"recording_mode": "highlights"})
        self.assertIn("高光", self.guest()["error"])

    def test_no_match(self):
        update(self.video, started="2020-01-01T00:00:00")
        self.assertIn("未找到", self.guest()["error"])

    def test_accounts(self):
        ids = []
        with closing(storage.connect(self.db)) as conn:
            for i in range(2):
                identity = _ident("steam", str(76561198000010001+i), "Twin")
                account = game_accounts.resolve_platform_account(conn, identity, player_name="Twin")
                storage.insert_match(conn, dict(started_at=f"2026-01-0{i+1} 12:00:00", ended_at=f"2026-01-0{i+1} 12:03:00",
                                                player_name="Twin", account_id=account, mode="ranked"))
                meta = recording_accounts.build_account_meta(account, identity=identity, player_name="Twin", db_name=self.db.name)
                ids.append((account, rid(_make_video(self.base, NOW, str(i), account=meta))))
        with self.client.session_transaction() as sess:
            sess["account"] = ids[0][0]
        self.assertEqual(self.guest()["choices"], [ids[0][1]])
        self.assertIn("error", self.post("inspect", id=ids[1][1]))
        self.key = ""
        self.post("inspect", id=ids[0][1])
        self.assertEqual(self.wait()["state"], "select")
        self.client.post("/account", data=dict(token=self.app.config["TOKEN"], account=ids[1][0]))
        self.assertIsNone(api._active)

    def test_js(self):
        if not shutil.which("node"):
            self.skipTest("未安装 Node.js")
        subprocess.run(["node", "--test", Path(__file__).with_name("test_recording_room.js")], check=True, timeout=30)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
