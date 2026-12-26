"""虚拟局域网单端口 HTTPS/TLS 指纹固定双视角直连复盘测试。"""

import hashlib
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fake_game import _TEMP  # noqa: F401 要在项目代码之前导入以设置临时数据文件夹

import highlights
import panel_app
import panel_recordings
import recorder
import recording_duo_vlan as vlan
import recording_share_pack as rsp
import storage

_FakeAddr = namedtuple("_FakeAddr", ["family", "address", "netmask"])
_FakeStat = namedtuple("_FakeStat", ["isup"])

FORBIDDEN_PRIVACY_TOKENS = (
    "player_name",
    "evo_db",
    "identity_short",
    "platform",
    "account",
    "obs",
    "options",
    "encoder",
    ":\\",
)


def _make_synthetic_mp4(path: Path, size: int = 320 * 1024, seed: int = 17) -> bytes:
    pattern = bytes((i * 31 + seed) % 256 for i in range(256))
    full, rem = divmod(size, len(pattern))
    data = pattern * full + pattern[:rem]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def _port_open(ip: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _raw_pinned_request(ip: str, port: int, fingerprint: str, method: str, path: str, headers: dict, body: bytes = b""):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    raw = socket.create_connection((ip, port), timeout=3.0)
    tls = ctx.wrap_socket(raw, server_hostname=ip)
    try:
        peer_der = tls.getpeercert(binary_form=True) or b""
        actual = hashlib.sha256(peer_der).hexdigest()
        if not secrets.compare_digest(actual, fingerprint):
            raise AssertionError("unexpected cert fingerprint")
        req_headers = {"Host": f"{ip}:{port}", "Connection": "close", **headers}
        if body:
            req_headers["Content-Length"] = str(len(body))
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in req_headers.items()) + "\r\n"
        tls.sendall(head.encode("latin-1") + body)
        buf = bytearray()
        while True:
            chunk = tls.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
        sep = buf.find(b"\r\n\r\n")
        head_lines = buf[:sep].decode("latin-1").split("\r\n")
        status = int(head_lines[0].split(" ", 2)[1])
        resp_body = bytes(buf[sep + 4:])
        return status, resp_body
    finally:
        try:
            tls.close()
        except OSError:
            pass


def _vlan_temp_dirs(prefix: str = "evo-duo-vlan-host-") -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob(f"{prefix}*"))


def _clean_raw_meta(started: datetime | None = None) -> dict:
    ts = (started or datetime(2026, 12, 26, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))).isoformat()
    return {
        "started": ts,
        "first_frame": 0.25,
        "audio": {"tracks": ["game"], "device": "SecretMic"},
        "size": [1920, 1080],
        "obs": {"path": r"C:\Users\secret\obs"},
        "options": {"fps": 60},
        "encoder": "obs_nvenc_h264_tex",
        "match": {
            "legend": "恶灵",
            "map": "世界尽头",
            "mode": "ranked",
            "account": {
                "player_name": "SecretPilot",
                "evo_db": "evo.db",
                "identity_short": "deadbeef",
                "platform": "steam",
            },
        },
        "events": [
            {"t": 10.0, "kind": "kill", "kills": 1},
            {"t": 45.0, "kind": "champion"},
        ],
    }


class VlanUnitTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-vlan-unit-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def test_modular_split_and_light_imports(self):
        root = Path(__file__).resolve().parent.parent
        code_dir = root / "code"
        for name in (
            "recording_duo_vlan_net.py",
            "recording_duo_vlan_host.py",
            "recording_duo_vlan_guest.py",
            "recording_duo_vlan.py",
            "panel_duo_vlan.py",
        ):
            self.assertTrue((code_dir / name).is_file(), f"缺少模块文件 code/{name}")
        heavy = ("numpy", "cv2", "recording_alignment", "recording_alignment_media", "recording_matching")
        probe = (
            "import sys, recording_duo_vlan_net, recording_duo_vlan_host, "
            "recording_duo_vlan_guest, recording_duo_vlan, panel_duo_vlan; "
            f"print(','.join(m for m in {heavy!r} if m in sys.modules))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=code_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        loaded = [m for m in proc.stdout.strip().split(",") if m]
        self.assertEqual(loaded, [], f"直连模块不应在顶层加载重依赖：{loaded}")

    def test_vlan_interfaces_classification_and_filtering(self):
        stats = {
            "Tailscale": _FakeStat(True),
            "UU Accelerator TUN": _FakeStat(True),
            "EasyTier": _FakeStat(True),
            "ZeroTier One": _FakeStat(True),
            "OrayBoxVPN": _FakeStat(True),
            "Radmin VPN": _FakeStat(True),
            "Ethernet": _FakeStat(True),
            "WLAN": _FakeStat(True),
            "Tailscale Down": _FakeStat(False),
            "Loopback": _FakeStat(True),
            "LinkLocal": _FakeStat(True),
            "PublicNIC": _FakeStat(True),
        }
        addrs = {
            "Tailscale": [_FakeAddr(socket.AF_INET, "100.64.12.34", "255.255.255.255")],
            "UU Accelerator TUN": [_FakeAddr(socket.AF_INET, "10.144.0.5", "255.255.255.255")],
            "EasyTier": [_FakeAddr(socket.AF_INET, "192.168.191.2", "255.255.255.0")],
            "ZeroTier One": [_FakeAddr(socket.AF_INET, "10.147.17.4", "255.255.255.0")],
            "OrayBoxVPN": [_FakeAddr(socket.AF_INET, "172.16.10.3", "255.255.255.0")],
            "Radmin VPN": [_FakeAddr(socket.AF_INET, "26.1.2.3", "255.0.0.0")],
            "Ethernet": [_FakeAddr(socket.AF_INET, "26.9.9.9", "255.0.0.0")],
            "WLAN": [_FakeAddr(socket.AF_INET, "192.168.1.50", "255.255.255.0")],
            "Tailscale Down": [_FakeAddr(socket.AF_INET, "100.64.99.99", "255.255.255.255")],
            "Loopback": [_FakeAddr(socket.AF_INET, "127.0.0.1", "255.0.0.0")],
            "LinkLocal": [
                _FakeAddr(socket.AF_INET, "169.254.1.2", "255.255.0.0"),
                _FakeAddr(socket.AF_INET, "0.0.0.0", "255.255.255.0"),
            ],
            "PublicNIC": [
                _FakeAddr(socket.AF_INET, "8.8.8.8", "255.255.255.0"),
                _FakeAddr(socket.AF_INET, "1.2.3.4", "255.255.255.0"),
            ],
        }
        with (
            patch("psutil.net_if_stats", return_value=stats),
            patch("psutil.net_if_addrs", return_value=addrs),
        ):
            items = vlan.vlan_interfaces()

        by_ip = {item["ip"]: item for item in items}
        self.assertEqual(
            [item["ip"] for item in items],
            [
                "100.64.12.34",
                "192.168.191.2",
                "172.16.10.3",
                "10.144.0.5",
                "10.147.17.4",
                "26.1.2.3",
                "192.168.1.50",
            ],
        )

        # Tailscale /32 放宽为 100.64.0.0/10 优先级最高
        ts = by_ip["100.64.12.34"]
        self.assertEqual(ts["priority"], 0)
        self.assertEqual(ts["kind"], "cgnat")
        self.assertEqual(ts["network"], "100.64.0.0/10")
        self.assertIs(ts["risk_note"], False)

        # 虚拟局域网 RFC1918 /32 放宽为对应大网段 且排在普通局域网之前
        uu = by_ip["10.144.0.5"]
        self.assertEqual(uu["priority"], 1)
        self.assertEqual(uu["kind"], "virtual")
        self.assertEqual(uu["network"], "10.0.0.0/8")
        self.assertIs(uu["risk_note"], False)

        et = by_ip["192.168.191.2"]
        self.assertEqual(et["priority"], 1)
        self.assertEqual(et["kind"], "virtual")
        self.assertEqual(et["network"], "192.168.191.0/24")

        # Radmin VPN 标风险提示 非 Radmin 26.x.x.x 严格排除
        rad = by_ip["26.1.2.3"]
        self.assertEqual(rad["priority"], 2)
        self.assertEqual(rad["kind"], "radmin")
        self.assertIs(rad["risk_note"], True)
        self.assertEqual(rad["network"], "26.0.0.0/8")
        self.assertNotIn("26.9.9.9", by_ip)

        # 普通局域网排最后
        lan = by_ip["192.168.1.50"]
        self.assertEqual(lan["priority"], 3)
        self.assertEqual(lan["kind"], "lan")
        self.assertIs(lan["risk_note"], False)

        # 禁用网卡 回环 链路本地 公网严格排除
        for forbidden_ip in ("100.64.99.99", "127.0.0.1", "0.0.0.0", "169.254.1.2", "8.8.8.8", "1.2.3.4"):
            self.assertNotIn(forbidden_ip, by_ip)

    def test_invite_codec_roundtrip_and_rejections(self):
        fp = "a1" * 32
        tok = secrets.token_urlsafe(24)

        for ip in ("100.64.12.34", "10.144.0.5", "192.168.1.50"):
            invite = vlan.format_invite(ip, 54321, fp, tok)
            parsed = vlan.parse_invite(invite)
            self.assertEqual(parsed, {
                "version": "1",
                "ip": ip,
                "port": 54321,
                "fingerprint": fp,
                "token": tok,
            })

        loop_invite = vlan.format_invite("127.0.0.1", 51234, fp, tok)
        with self.assertRaises(vlan.VlanError) as ctx:
            vlan.parse_invite(loop_invite)
        self.assertEqual(ctx.exception.code, "invalid_invite")
        self.assertEqual(vlan.parse_invite(loop_invite, allow_loopback=True)["ip"], "127.0.0.1")

        bad_invites = [
            f"evo-duo-lan:1:0.0.0.0:51234:{fp}:{tok}",
            f"evo-duo-lan:1:169.254.1.1:51234:{fp}:{tok}",
            f"evo-duo-lan:1:8.8.8.8:51234:{fp}:{tok}",
            f"evo-duo-lan:1:192.168.1.5:0:{fp}:{tok}",
            f"evo-duo-lan:1:192.168.1.5:70000:{fp}:{tok}",
            f"evo-duo-lan:2:192.168.1.5:51234:{fp}:{tok}",
            f"other-prefix:1:192.168.1.5:51234:{fp}:{tok}",
            f"evo-duo-lan:1:192.168.1.5:51234:{'zz' * 32}:{tok}",
            f"evo-duo-lan:1:192.168.1.5:51234:{'ab' * 16}:{tok}",
            f"evo-duo-lan:1:192.168.1.5:51234:{fp}:",
            f"evo-duo-lan:1:192.168.1.5:51234:{fp}:short",
        ]
        for bad in bad_invites:
            with self.subTest(bad=bad):
                with self.assertRaises(vlan.VlanError) as err:
                    vlan.parse_invite(bad, allow_loopback=True)
                self.assertEqual(err.exception.code, "invalid_invite")

    def test_sanitize_vlan_meta_and_prepare_vlan_clip(self):
        built = rsp.build_duo_meta(_clean_raw_meta(), cut_start=0.0, clip_range=[0.0, 90.0], clip_duration=90.0)
        clean = vlan.sanitize_vlan_meta(built)
        blob = json.dumps(clean, ensure_ascii=False).lower()
        for token in FORBIDDEN_PRIVACY_TOKENS:
            self.assertNotIn(token, blob)

        bad_metas = [
            {**clean, "player_name": "Secret"},
            {**clean, "evo_db": "evo.db"},
            {**clean, "identity_short": "abcd"},
            {**clean, "platform": "steam"},
            {**clean, "match": {"legend": r"C:\Users\secret\file.mp4"}},
        ]
        for bad in bad_metas:
            with self.subTest(bad=bad):
                with self.assertRaises(vlan.VlanError) as err:
                    vlan.sanitize_vlan_meta(bad)
                self.assertEqual(err.exception.code, "invalid_clip")

        clip_path = self.work / "host_clip.mp4"
        _make_synthetic_mp4(clip_path, size=320 * 1024, seed=11)
        with (
            patch.object(recorder, "mp4_duration", return_value=90.0),
            patch.object(highlights, "keyframe_times", return_value=[]),
        ):
            prepared = vlan.prepare_vlan_clip(clip_path, _clean_raw_meta(), start=0.0, length=90.0, quality="lossless")
        self.assertEqual(prepared["path"], clip_path)
        self.assertIsNone(prepared["cleanup"])
        self.assertIs(prepared["has_meta"], True)
        self.assertEqual(prepared["duration"], 90.0)
        prep_blob = json.dumps(prepared["meta"], ensure_ascii=False).lower()
        for token in FORBIDDEN_PRIVACY_TOKENS:
            self.assertNotIn(token, prep_blob)


class VlanTlsEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-vlan-e2e-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self._sessions = []
        self.addCleanup(self._close_all)

    def _close_all(self):
        for sess in reversed(self._sessions):
            try:
                sess.close(reason="closed")
            except Exception:
                pass

    def _new_host(self, **kwargs) -> vlan.HostSession:
        host = vlan.HostSession("127.0.0.1", "127.0.0.0/8", allow_loopback=True, **kwargs)
        self._sessions.append(host)
        return host

    def _new_guest(self, invite: str, **kwargs) -> vlan.GuestSession:
        guest = vlan.GuestSession(invite, allow_loopback=True, **kwargs)
        self._sessions.append(guest)
        return guest

    def test_wrong_fingerprint_rejected_before_sending_token(self):
        host = self._new_host()
        parts = host.invite.split(":")
        flipped = "0" if parts[4][0] != "0" else "1"
        parts[4] = flipped + parts[4][1:]
        bad_invite = ":".join(parts)

        guest = self._new_guest(bad_invite)
        with self.assertRaises(vlan.VlanError) as ctx:
            guest.connect()
        self.assertEqual(ctx.exception.code, "fingerprint_mismatch")
        self.assertEqual(host._auth_failures, 0)
        self.assertEqual(host.status()["state"], "waiting")

    def test_origin_header_rejected_403(self):
        host = self._new_host()
        parsed = vlan.parse_invite(host.invite, allow_loopback=True)
        status, _body = _raw_pinned_request(
            parsed["ip"],
            parsed["port"],
            parsed["fingerprint"],
            "GET",
            "/vlan/state",
            {
                "Authorization": f"Bearer {parsed['token']}",
                "Origin": "http://evil.example",
            },
        )
        self.assertEqual(status, 403)
        self.assertEqual(host.status()["state"], "waiting")
        self.assertEqual(host._auth_failures, 0)

    def test_five_consecutive_wrong_tokens_lock_and_close_room(self):
        host = self._new_host()
        parsed = vlan.parse_invite(host.invite, allow_loopback=True)
        ip, port, fp = parsed["ip"], parsed["port"], parsed["fingerprint"]

        for attempt in range(4):
            status, body = _raw_pinned_request(
                ip,
                port,
                fp,
                "GET",
                "/vlan/state",
                {"Authorization": f"Bearer wrong_token_attempt_{attempt:02d}"},
            )
            self.assertEqual(status, 401)
            self.assertEqual(json.loads(body.decode("utf-8"))["code"], "unauthorized")
            self.assertEqual(host.status()["state"], "waiting")

        status, body = _raw_pinned_request(
            ip,
            port,
            fp,
            "GET",
            "/vlan/state",
            {"Authorization": "Bearer wrong_token_attempt_04"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body.decode("utf-8"))["code"], "locked")

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and host.status()["state"] != "closed":
            time.sleep(0.05)
        st = host.status()
        self.assertEqual(st["state"], "closed")
        self.assertEqual(st["close_reason"], "locked")
        self.assertFalse(_port_open(ip, port))

    def test_deny_flow_does_not_leak_host_meta(self):
        host = self._new_host()
        host_mp4 = self.work / "host_deny.mp4"
        _make_synthetic_mp4(host_mp4, size=64 * 1024, seed=5)
        with (
            patch.object(recorder, "mp4_duration", return_value=90.0),
            patch.object(highlights, "keyframe_times", return_value=[]),
        ):
            clip = vlan.prepare_vlan_clip(host_mp4, _clean_raw_meta(), start=0.0, length=90.0, quality="lossless")
        host.set_host_clip(clip["path"], clip["meta"], clip["duration"])

        guest = self._new_guest(host.invite, name="访客A", heartbeat_interval=0.5)
        st = guest.connect()
        self.assertEqual(st["state"], "pending_approval")
        self.assertIsNone(host._guest_state_view()["host_meta"])

        host.approve(False)
        hst = host.status()
        self.assertEqual(hst["state"], "closed")
        self.assertEqual(hst["close_reason"], "denied")
        self.assertFalse(_port_open(host.ip, host.port))

    def test_approve_clip_zero_disk_proxy_sync_and_cleanup(self):
        before_host_dirs = _vlan_temp_dirs("evo-duo-vlan-host-")
        host_mp4 = self.work / "host.mp4"
        guest_mp4 = self.work / "guest.mp4"
        host_bytes = _make_synthetic_mp4(host_mp4, size=340 * 1024, seed=13)
        guest_bytes = _make_synthetic_mp4(guest_mp4, size=330 * 1024, seed=73)

        host = self._new_host(lease=5.0)
        guest = self._new_guest(host.invite, name="小队队友", heartbeat_interval=0.3)

        with (
            patch.object(recorder, "mp4_duration", return_value=90.0),
            patch.object(highlights, "keyframe_times", return_value=[]),
        ):
            host_clip = vlan.prepare_vlan_clip(host_mp4, _clean_raw_meta(), start=0.0, length=90.0, quality="lossless")
            guest_clip = vlan.prepare_vlan_clip(
                guest_mp4,
                _clean_raw_meta(datetime(2026, 12, 26, 20, 0, 5, tzinfo=timezone(timedelta(hours=8)))),
                start=0.0,
                length=90.0,
                quality="lossless",
            )
            host.set_host_clip(host_clip["path"], host_clip["meta"], host_clip["duration"])
            self.assertEqual(guest.connect()["state"], "pending_approval")
            self.assertIsNone(host._guest_state_view()["host_meta"])

            host.approve(True)
            gst = guest.confirm_and_upload_clip(
                guest_clip["path"],
                guest_clip["meta"],
                guest_clip["duration"],
                cleanup=guest_clip["cleanup"],
            )

        self.assertEqual(gst["state"], "ready")
        self.assertEqual(host.status()["state"], "ready")

        # 双方交换的元数据严格不包含隐私敏感词
        for meta_obj in (host.status()["host_meta"], host.status()["guest_meta"], gst["host_meta"], gst["guest_meta"]):
            blob = json.dumps(meta_obj, ensure_ascii=False).lower()
            for token in FORBIDDEN_PRIVACY_TOKENS:
                self.assertNotIn(token, blob)

        # 房主暂存访客视频在系统 TEMP 下 不在 Evo 录像目录内 字节完全一致
        stored_host, stored_guest = host.get_local_paths()
        self.assertEqual(stored_host, host_mp4)
        self.assertIsNotNone(stored_guest)
        host_tmp_dir = stored_guest.parent
        self.assertTrue(host_tmp_dir.name.startswith("evo-duo-vlan-host-"))
        self.assertNotIn(os.path.normcase(str(panel_recordings.folder())), os.path.normcase(str(stored_guest)))
        self.assertEqual(stored_guest.read_bytes(), guest_bytes)
        self.assertIn(host_tmp_dir, _vlan_temp_dirs("evo-duo-vlan-host-") - before_host_dirs)

        # 访客端零落盘流式 Range 206 代理
        temp_root = Path(tempfile.gettempdir())
        before_entries = set(os.listdir(temp_root))
        status, headers, gen, close_fn = guest.stream_host_media("bytes=1000-265000")
        try:
            chunk_data = b"".join(gen)
        finally:
            close_fn()
        after_entries = set(os.listdir(temp_root))
        self.assertEqual(status, 206)
        self.assertEqual(headers.get("content-range"), f"bytes 1000-265000/{len(host_bytes)}")
        self.assertEqual(headers.get("cache-control"), "private, no-store")
        self.assertEqual(chunk_data, host_bytes[1000:265001])
        self.assertEqual(after_entries - before_entries, set())

        # 同步指令往返与单调递增 seq
        s1 = host.update_sync("play", pos=12.5, rate=1.5)
        self.assertEqual(s1["by"], "host")
        self.assertIs(s1["playing"], True)
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline and guest.status()["sync"]["seq"] < s1["seq"]:
            time.sleep(0.05)
        g_sync = guest.status()["sync"]
        self.assertEqual(g_sync["seq"], s1["seq"])
        self.assertEqual(g_sync["pos"], 12.5)
        self.assertEqual(g_sync["rate"], 1.5)

        s2 = guest.send_sync("seek", pos=33.0)
        self.assertGreater(s2["seq"], s1["seq"])
        self.assertEqual(s2["by"], "guest")
        self.assertEqual(s2["pos"], 33.0)
        h_sync = host.status()["sync"]
        self.assertEqual(h_sync["seq"], s2["seq"])
        self.assertEqual(h_sync["by"], "guest")
        self.assertEqual(h_sync["pos"], 33.0)

        # 关闭立即释放端口并删除房主临时目录
        host_ip, host_port = host.ip, host.port
        host.close(reason="closed")
        self.assertFalse(_port_open(host_ip, host_port))
        self.assertFalse(host_tmp_dir.exists())

    def test_lease_expiry_closes_room_and_cleans_temp(self):
        host = self._new_host(lease=1.2)
        parsed = vlan.parse_invite(host.invite, allow_loopback=True)
        body = json.dumps({"name": "静默访客"}).encode("utf-8")
        status, _resp = _raw_pinned_request(
            parsed["ip"],
            parsed["port"],
            parsed["fingerprint"],
            "POST",
            "/vlan/join",
            {
                "Authorization": f"Bearer {parsed['token']}",
                "Content-Type": "application/json; charset=utf-8",
            },
            body=body,
        )
        self.assertEqual(status, 200)
        self.assertEqual(host.status()["state"], "pending_approval")

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and host.status()["state"] != "closed":
            time.sleep(0.05)
        st = host.status()
        self.assertEqual(st["state"], "closed")
        self.assertEqual(st["close_reason"], "timeout")
        self.assertFalse(_port_open(parsed["ip"], parsed["port"]))

    def test_vlan_manager_scope_mismatch_closes_ghost_listener(self):
        mgr = vlan.VlanManager()
        host = self._new_host(scope=("db_a.db", 1))
        tmp_dir = Path(tempfile.mkdtemp(prefix="evo-duo-vlan-host-"))
        self.addCleanup(shutil.rmtree, tmp_dir, ignore_errors=True)
        clip_mp4 = tmp_dir / "clip.mp4"
        _make_synthetic_mp4(clip_mp4, size=64 * 1024, seed=19)
        clean_meta = vlan.sanitize_vlan_meta(
            rsp.build_duo_meta(_clean_raw_meta(), cut_start=0.0, clip_range=[0.0, 90.0], clip_duration=90.0)
        )
        host.set_host_clip(
            clip_mp4,
            clean_meta,
            90.0,
            cleanup=lambda: shutil.rmtree(tmp_dir, ignore_errors=True),
        )
        mgr.set(host, ("db_a.db", 1))
        host_ip, host_port = host.ip, host.port
        self.assertTrue(_port_open(host_ip, host_port))
        self.assertTrue(tmp_dir.exists())

        self.assertIsNone(mgr.get(scope=("db_b.db", 2)))
        self.assertIs(host.status()["active"], False)
        self.assertEqual(host.status()["close_reason"], "account_changed")
        self.assertFalse(_port_open(host_ip, host_port))
        self.assertFalse(tmp_dir.exists())
        self.assertIsNone(mgr.get())

    def test_sync_roundtrip_start_length_offset(self):
        host_mp4 = self.work / "sync_host.mp4"
        guest_mp4 = self.work / "sync_guest.mp4"
        _make_synthetic_mp4(host_mp4, size=64 * 1024, seed=23)
        _make_synthetic_mp4(guest_mp4, size=64 * 1024, seed=29)
        host = self._new_host(lease=5.0)
        guest = self._new_guest(host.invite, name="同步队友", heartbeat_interval=0.25)
        clean_meta = vlan.sanitize_vlan_meta(
            rsp.build_duo_meta(_clean_raw_meta(), cut_start=0.0, clip_range=[0.0, 90.0], clip_duration=90.0)
        )
        with patch.object(recorder, "mp4_duration", return_value=90.0):
            host.set_host_clip(host_mp4, clean_meta, 90.0)
            guest.connect()
            host.approve(True)
            guest.confirm_and_upload_clip(guest_mp4, clean_meta, 90.0)

        s1 = host.update_sync("seek", pos=15.0, start=10.0, length=120.0, offset=35.0)
        self.assertEqual(s1["pos"], 15.0)
        self.assertEqual(s1["start"], 10.0)
        self.assertEqual(s1["length"], 120.0)
        self.assertEqual(s1["offset"], 35.0)
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline and guest.status()["sync"]["seq"] < s1["seq"]:
            time.sleep(0.05)
        g_sync = guest.status()["sync"]
        self.assertEqual(g_sync["start"], 10.0)
        self.assertEqual(g_sync["length"], 120.0)
        self.assertEqual(g_sync["offset"], 35.0)
        self.assertEqual(g_sync["pos"], 15.0)

        s2 = guest.send_sync("seek", pos=20.0, start=5.0, length=150.0, offset=-12.5)
        self.assertEqual(s2["pos"], 20.0)
        self.assertEqual(s2["start"], 5.0)
        self.assertEqual(s2["length"], 150.0)
        self.assertEqual(s2["offset"], -12.5)
        h_sync = host.status()["sync"]
        self.assertEqual(h_sync["start"], 5.0)
        self.assertEqual(h_sync["length"], 150.0)
        self.assertEqual(h_sync["offset"], -12.5)
        self.assertEqual(h_sync["pos"], 20.0)

        for kwargs in (
            {"start": -1},
            {"start": 86401},
            {"start": float("nan")},
            {"length": 10},
            {"length": 400},
            {"length": True},
        ):
            with self.subTest(host_invalid=kwargs):
                with self.assertRaises(vlan.VlanError) as ctx:
                    host.update_sync("seek", pos=1.0, **kwargs)
                self.assertEqual(ctx.exception.code, "invalid_clip")

        for kwargs in ({"start": -1}, {"length": 10}, {"length": 400}):
            with self.subTest(guest_invalid=kwargs):
                with self.assertRaises(vlan.VlanError) as ctx:
                    guest.send_sync("seek", pos=1.0, **kwargs)
                self.assertEqual(ctx.exception.code, "invalid_clip")


class VlanPanelApiTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="evo-vlan-panel-"))
        self.db = self.work / "evo.db"
        self.conn = storage.connect(self.db)
        self.old_db = panel_app.app.config.get("DB")
        panel_app.app.config["DB"] = str(self.db)
        self.client = panel_app.app.test_client()
        self.token = panel_app.app.config["TOKEN"]
        self.created_sessions = []
        self.created_dirs = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        panel_recordings.stop_duo_vlan(reason="closed")
        for sess in self.created_sessions:
            try:
                sess.close(reason="closed")
            except Exception:
                pass
        for folder in self.created_dirs:
            shutil.rmtree(folder, ignore_errors=True)
        self.conn.close()
        if self.old_db is None:
            panel_app.app.config.pop("DB", None)
        else:
            panel_app.app.config["DB"] = self.old_db
        shutil.rmtree(self.work, ignore_errors=True)

    def _current_scope(self):
        with panel_app.app.test_request_context("/"):
            return panel_recordings._duo_scope()

    def _install_active_host(self) -> tuple[vlan.HostSession, Path]:
        host = vlan.HostSession("127.0.0.1", "127.0.0.0/8", allow_loopback=True, scope=self._current_scope())
        self.created_sessions.append(host)
        clip_tmp = Path(tempfile.mkdtemp(prefix="evo-duo-vlan-host-"))
        self.created_dirs.append(clip_tmp)
        clip_mp4 = clip_tmp / "clip.mp4"
        _make_synthetic_mp4(clip_mp4, size=64 * 1024, seed=21)
        clean_meta = vlan.sanitize_vlan_meta(
            rsp.build_duo_meta(_clean_raw_meta(), cut_start=0.0, clip_range=[0.0, 90.0], clip_duration=90.0)
        )
        host.set_host_clip(
            clip_mp4,
            clean_meta,
            90.0,
            cleanup=lambda: shutil.rmtree(clip_tmp, ignore_errors=True),
        )
        panel_recordings._vlan_manager.set(host, self._current_scope())
        return host, clip_tmp

    def test_vlan_interfaces_auth_and_headers(self):
        self.assertEqual(self.client.get("/tools/duo-review/vlan/interfaces").status_code, 403)
        self.assertEqual(
            self.client.get("/tools/duo-review/vlan/interfaces", query_string={"t": "bad-token"}).status_code,
            403,
        )
        resp = self.client.get("/tools/duo-review/vlan/interfaces", query_string={"t": self.token})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        data = resp.get_json()
        self.assertIs(data["ok"], True)
        self.assertIsInstance(data["interfaces"], list)

    def test_vlan_host_create_requires_privacy_confirmed(self):
        resp = self.client.post("/tools/duo-review/vlan/host/create", data={"token": self.token})
        self.assertEqual(resp.status_code, 400)
        data = resp.get_json()
        self.assertIs(data["ok"], False)
        self.assertEqual(data["code"], "privacy_required")

    def test_vlan_clip_confirm_requires_preview_confirmed(self):
        self._install_active_host()
        for form in (
            {"token": self.token, "source": "2026-12/dummy"},
            {"token": self.token, "source": "2026-12/dummy", "preview_confirmed": "0"},
        ):
            with self.subTest(form=form):
                resp = self.client.post("/tools/duo-review/vlan/clip/confirm", data=form)
                self.assertEqual(resp.status_code, 400)
                data = resp.get_json()
                self.assertIs(data["ok"], False)
                self.assertEqual(data["code"], "preview_required")

    def test_vlan_media_host_auth_and_range_proxy(self):
        self.assertEqual(self.client.get("/tools/duo-review/vlan/media/host").status_code, 404)
        self.assertEqual(
            self.client.get("/tools/duo-review/vlan/media/host", query_string={"t": "wrong"}).status_code,
            404,
        )

        # 房主视角 ready 直出 Range 206
        host_mp4 = self.work / "media_host.mp4"
        guest_mp4 = self.work / "media_guest.mp4"
        host_bytes = _make_synthetic_mp4(host_mp4, size=320 * 1024, seed=31)
        _make_synthetic_mp4(guest_mp4, size=300 * 1024, seed=41)
        host = vlan.HostSession("127.0.0.1", "127.0.0.0/8", allow_loopback=True, scope=self._current_scope())
        self.created_sessions.append(host)
        guest = vlan.GuestSession(host.invite, allow_loopback=True, heartbeat_interval=0.4, scope=self._current_scope())
        self.created_sessions.append(guest)

        clean_meta = vlan.sanitize_vlan_meta(
            rsp.build_duo_meta(_clean_raw_meta(), cut_start=0.0, clip_range=[0.0, 90.0], clip_duration=90.0)
        )
        with patch.object(recorder, "mp4_duration", return_value=90.0):
            host.set_host_clip(host_mp4, clean_meta, 90.0)
            guest.connect()
            host.approve(True)
            guest.confirm_and_upload_clip(guest_mp4, clean_meta, 90.0)

        # 房主本地文件 206
        panel_recordings._vlan_manager.set(host, self._current_scope())
        r_host = self.client.get(
            "/tools/duo-review/vlan/media/host",
            query_string={"t": self.token},
            headers={"Range": "bytes=1000-265000"},
        )
        self.assertEqual(r_host.status_code, 206)
        self.assertEqual(r_host.headers.get("Cache-Control"), "private, no-store")
        self.assertEqual(r_host.data, host_bytes[1000:265001])
        r_host.close()

        # 访客零落盘 TLS 代理 206 保持房主会话运行 避免单槽位管理器替换关闭房主
        temp_root = Path(tempfile.gettempdir())
        before_entries = set(os.listdir(temp_root))
        with patch.object(panel_recordings._vlan_manager, "get", return_value=guest):
            r_guest = self.client.get(
                "/tools/duo-review/vlan/media/host",
                query_string={"t": self.token},
                headers={"Range": "bytes=1000-265000"},
            )
            self.assertEqual(r_guest.status_code, 206)
            self.assertEqual(r_guest.headers.get("Cache-Control"), "private, no-store")
            self.assertEqual(r_guest.data, host_bytes[1000:265001])
            r_guest.close()
        self.assertEqual(set(os.listdir(temp_root)) - before_entries, set())

    def _seed_accounts_for_mutations(self):
        storage.insert_match(self.conn, {"player_name": "AlphaMain", "ended_at": "2026-12-20 20:00:00", "placement": 1})
        storage.insert_match(self.conn, {"player_name": "BetaAlt", "ended_at": "2026-12-21 20:00:00", "placement": 2})
        pending = storage.accounts(self.conn)
        beta = next(a for a in pending if a["name"] == "BetaAlt")
        storage.answer_account(self.conn, beta["id"])
        storage.insert_match(self.conn, {"player_name": "GammaNew", "ended_at": "2026-12-22 20:00:00", "placement": 3})
        accts = storage.accounts(self.conn)
        alpha = next(a for a in accts if a["name"] == "AlphaMain")
        beta = next(a for a in accts if a["name"] == "BetaAlt")
        gamma = next(a for a in accts if a["name"] == "GammaNew")
        return alpha, beta, gamma

    def test_all_five_account_mutation_routes_revoke_active_vlan_room(self):
        routes = (
            ("select_account", "/account", lambda a, b, g: {"token": self.token, "account": str(b["id"])}),
            ("delete_account", "/accounts/delete", lambda a, b, g: {"token": self.token, "account": str(b["id"])}),
            ("merge_accounts", "/accounts/merge", lambda a, b, g: {"token": self.token, "source": str(b["id"]), "target": str(a["id"])}),
            ("answer_name", "/accounts/answer", lambda a, b, g: {"token": self.token, "name": "GammaNew", "account": "new"}),
            ("move_name", "/accounts/move", lambda a, b, g: {"token": self.token, "name": "GammaNew", "account": "new"}),
        )
        for label, endpoint, build_data in routes:
            with self.subTest(route=label):
                # 每次子测试使用独立数据库 确保账号结构干净一致
                sub_db = self.work / f"acct_{label}.db"
                sub_conn = storage.connect(sub_db)
                old_conn = self.conn
                self.conn = sub_conn
                panel_app.app.config["DB"] = str(sub_db)
                try:
                    alpha, beta, gamma = self._seed_accounts_for_mutations()
                    host, clip_tmp = self._install_active_host()
                    host_ip, host_port = host.ip, host.port
                    self.assertTrue(_port_open(host_ip, host_port))
                    self.assertTrue(clip_tmp.exists())

                    resp = self.client.post(endpoint, data=build_data(alpha, beta, gamma))
                    self.assertIn(resp.status_code, (200, 302))
                    self.assertIs(host.status()["active"], False)
                    self.assertEqual(host.status()["close_reason"], "account_changed")
                    self.assertIsNone(panel_recordings._vlan_manager.get())
                    self.assertFalse(_port_open(host_ip, host_port))
                    self.assertFalse(clip_tmp.exists())
                finally:
                    sub_conn.close()
                    self.conn = old_conn
                    panel_app.app.config["DB"] = str(self.db)

    def test_panel_account_and_data_clear_revoke_vlan_with_reason(self):
        storage.insert_match(self.conn, {"player_name": "ClearPilot", "ended_at": "2026-12-20 20:00:00", "placement": 1})
        host_clear, tmp_clear = self._install_active_host()
        clear_ip, clear_port = host_clear.ip, host_clear.port
        self.assertTrue(_port_open(clear_ip, clear_port))
        resp_clear = self.client.post("/settings/clear", data={"token": self.token})
        self.assertIn(resp_clear.status_code, (200, 302))
        self.assertIs(host_clear.status()["active"], False)
        self.assertEqual(host_clear.status()["close_reason"], "data_cleared")
        self.assertIsNone(panel_recordings._vlan_manager.get())
        self.assertFalse(_port_open(clear_ip, clear_port))
        self.assertFalse(tmp_clear.exists())

        host_acct, tmp_acct = self._install_active_host()
        acct_ip, acct_port = host_acct.ip, host_acct.port
        self.assertTrue(_port_open(acct_ip, acct_port))
        resp_acct = self.client.post("/account/default-view", data={"token": self.token, "view": "recent"})
        self.assertIn(resp_acct.status_code, (200, 302))
        self.assertIs(host_acct.status()["active"], False)
        self.assertEqual(host_acct.status()["close_reason"], "account_changed")
        self.assertIsNone(panel_recordings._vlan_manager.get())
        self.assertFalse(_port_open(acct_ip, acct_port))
        self.assertFalse(tmp_acct.exists())

    def test_template_elements_and_static_js_security(self):
        resp = self.client.get("/tools/duo-review")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        for needle in (
            'id="duo-mode-seg"',
            'id="duo-mode-local"',
            'id="duo-mode-vlan"',
            'id="duo-vlan-panel"',
            'id="duo-vlan-privacy-ack"',
            'id="duo-vlan-preview-ack"',
            'id="duo-vlan-confirm-clip"',
            'id="duo-vlan-guide"',
            "recording_duo_vlan.js",
        ):
            self.assertIn(needle, html)

        root = Path(__file__).resolve().parent.parent
        forbidden_js = ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "new Function")
        for rel in ("panel/static/recording_duo_vlan.js", "panel/static/recording_duo.js"):
            content = (root / rel).read_text(encoding="utf-8")
            for pattern in forbidden_js:
                self.assertNotIn(pattern, content, f"{rel} 不应包含 {pattern}")


def main():
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite([
        loader.loadTestsFromTestCase(VlanUnitTests),
        loader.loadTestsFromTestCase(VlanTlsEndToEndTests),
        loader.loadTestsFromTestCase(VlanPanelApiTests),
    ])
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    unittest.main(verbosity=2)
