"""内测通行证与启动门禁单元测试"""

import atexit
import base64
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from _bootstrap import CODE, add_tools_path, ensure_path

ensure_path(CODE)
add_tools_path()

os.environ["no_proxy"] = "127.0.0.1,localhost"
_BOOT_DIR = None
if "EVO_DATA_DIR" not in os.environ:
    _BOOT_DIR = tempfile.mkdtemp(prefix="evo-beta-pass-boot-")
    os.environ["EVO_DATA_DIR"] = _BOOT_DIR
    atexit.register(lambda: shutil.rmtree(_BOOT_DIR, ignore_errors=True))

import account
import account_store
import app_settings
import beta_gate_config
import beta_gate_ui
import beta_pass
import build as build_tool
import paths
import secret_store
import sign_beta_pass

EXPECTED_DENIED_MSG = "当前为 0.9.0b3 授信内测版，你的 Evo 账户暂未在测试白名单内，请退回正式版 0.8.9"
HEAVY_IMPORTS = (
    "cv2",
    "numpy",
    "rapidocr",
    "onnxruntime",
    "dxcam",
    "cryptography",
    "webview",
    "tkinter",
)


def _report(checks):
    """打印检查结果并汇总是否全部通过"""
    ok = True
    for name, passed in checks.items():
        mark = "✅" if passed else "❌"
        print(f"  {mark} {name}")
        if not passed:
            ok = False
    return ok


def _reset_caches():
    """清空账户与设置模块内存缓存"""
    account._cache.update(mtime=None, data=None)
    with app_settings._cache_lock:
        app_settings._cache = None
    beta_pass._active_decision = None


def _make_manifest(tmp, emails, *, issuer="Evo 官方测试", days=14, version="0.9.0b3", issued_at=None, key_name="beta.pem", salt="evo-beta-test-salt", download_url="https://evotracker.cn/#download"):
    """在临时目录生成密钥对并签发清单"""
    key_path = tmp / key_name
    if key_path.exists():
        raw_priv = key_path.read_bytes()
        from cryptography.hazmat.primitives import serialization

        priv = serialization.load_pem_private_key(raw_priv, password=None)
        pub_raw = priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        pub_b64 = base64.b64encode(pub_raw).decode("ascii")
    else:
        info = sign_beta_pass.generate_keypair_files(key_path, force=True, allow_repo_path=False)
        pub_b64 = info["public_key_b64"]
    manifest = sign_beta_pass.build_signed_manifest(
        key_path,
        emails,
        version=version,
        issuer=issuer,
        days=days,
        salt=salt,
        download_url=download_url,
        issued_at=issued_at,
    )
    return key_path, pub_b64, manifest


def _http_json(url, *, method="GET", body=None, headers=None):
    """向本机测试服务发送 JSON 请求并返回状态码和响应体"""
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return exc.code, raw


class _MockAccountServer:
    """本机模拟账户服务器"""

    def __init__(self):
        self.calls = []
        self.revoked = []
        self.me_status = 200
        self.me_account = {"id": "acc_allow", "email": "alice@example.com", "nickname": "Alice"}
        self.login_account = {"id": "acc_allow", "email": "alice@example.com", "nickname": "Alice"}
        self.login_token = "tok_test_001"
        self.server = None
        self.thread = None
        self.url = ""

    def __enter__(self):
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                return

            def _send(self, code, payload):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                owner.calls.append(("GET", self.path))
                if self.path == "/v1/me":
                    if owner.me_status != 200:
                        self._send(owner.me_status, {"ok": False, "error": "signed_out"})
                        return
                    self._send(200, {"ok": True, "account": owner.me_account})
                    return
                self._send(404, {"ok": False, "error": "not_found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length) if length else b""
                owner.calls.append(("POST", self.path))
                if self.path == "/v1/code":
                    self._send(200, {"ok": True, "wait": 60})
                    return
                if self.path == "/v1/login":
                    self._send(200, {"ok": True, "account": owner.login_account, "token": owner.login_token})
                    return
                if self.path == "/v1/logout":
                    auth = self.headers.get("Authorization", "")
                    if auth.startswith("Bearer "):
                        owner.revoked.append(auth[7:])
                    self._send(200, {"ok": True})
                    return
                self._send(404, {"ok": False, "error": "not_found"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)


def test_offline_signer():
    """测试离线签名工具的密钥生成 邮箱读取 签发与校验"""
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-sign-test-") as tmpdir:
        tmp = Path(tmpdir)
        fake_repo = tmp / "fake_repo"
        fake_repo.mkdir()
        with mock.patch.object(sign_beta_pass, "REPO_ROOT", fake_repo):
            refused = False
            try:
                sign_beta_pass.generate_keypair_files(fake_repo / "inside.pem")
            except ValueError:
                refused = True
            checks["keygen 拒绝写入仓库目录内"] = refused

            allowed_info = sign_beta_pass.generate_keypair_files(
                fake_repo / "allowed.pem",
                allow_repo_path=True,
            )
            checks["keygen 显式允许时可写入仓库路径"] = (
                (fake_repo / "allowed.pem").exists()
                and len(base64.b64decode(allowed_info["public_key_b64"])) == 32
            )

            out_key = tmp / "outside" / "beta_ed25519.pem"
            info = sign_beta_pass.generate_keypair_files(out_key)
            pub_raw = base64.b64decode(info["public_key_b64"])
            checks["keygen 在仓库外写出 PEM 并返回 32 字节公钥"] = (
                out_key.exists()
                and out_key.read_bytes().startswith(b"-----BEGIN PRIVATE KEY-----")
                and len(pub_raw) == 32
            )

        txt_file = tmp / "emails.txt"
        txt_file.write_text(
            "\n# 注释行\n  Alice@Example.COM \n\nbob@example.com\nalice@example.com\n",
            encoding="utf-8",
        )
        checks["load_emails 解析 txt 去重归一化并忽略注释空行"] = (
            sign_beta_pass.load_emails(txt_file) == ["alice@example.com", "bob@example.com"]
        )

        csv_en = tmp / "emails_en.csv"
        csv_en.write_text("name,Email\nA,  CAROL@Example.com \nB,dave@example.com\n", encoding="utf-8")
        checks["load_emails 解析英文 email 列 csv"] = (
            sign_beta_pass.load_emails(csv_en) == ["carol@example.com", "dave@example.com"]
        )

        csv_zh = tmp / "emails_zh.csv"
        csv_zh.write_text("昵称,邮箱\n甲,Eve@Example.com\n乙,eve@example.com\n", encoding="utf-8")
        checks["load_emails 解析中文邮箱列 csv"] = (
            sign_beta_pass.load_emails(csv_zh) == ["eve@example.com"]
        )

        emails = ["alice@example.com", "bob@example.com"]
        issued = datetime.now(timezone.utc).replace(microsecond=0)
        manifest = sign_beta_pass.build_signed_manifest(
            out_key,
            emails,
            issuer="Evo 测试组",
            days=14,
            salt="salt-v1",
            issued_at=issued,
        )
        payload = manifest["payload"]
        serialized = json.dumps(manifest, ensure_ascii=False, indent=2).lower()
        expected_hashes = sorted(
            hashlib.sha256(f"salt-v1:{e}".encode("utf-8")).hexdigest() for e in emails
        )
        issued_dt = datetime.fromisoformat(payload["issued_at"].replace("Z", "+00:00"))
        expires_dt = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
        checks["build_signed_manifest 含 14 天有效期与排序摘要且无明文邮箱"] = (
            (expires_dt - issued_dt) == timedelta(days=14)
            and payload["hashes"] == expected_hashes
            and all(e not in serialized for e in emails)
            and len(base64.b64decode(manifest["signature"])) == 64
        )

        manifest_path = tmp / "beta_pass.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        ok_in, msg_in = sign_beta_pass.verify_manifest_file(
            manifest_path,
            info["public_key_b64"],
            check_email="ALICE@example.com",
        )
        ok_out, msg_out = sign_beta_pass.verify_manifest_file(
            manifest_path,
            info["public_key_b64"],
            check_email="stranger@example.com",
        )
        checks["verify_manifest_file 区分白名单与非白名单邮箱"] = (
            ok_in and "在白名单内" in msg_in and ok_out and "不在白名单内" in msg_out
        )

        tampered = json.loads(json.dumps(manifest))
        tampered["payload"]["hashes"][0] = "0" * 64
        tampered_path = tmp / "tampered.json"
        tampered_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        ok_bad, _ = sign_beta_pass.verify_manifest_file(tampered_path, info["public_key_b64"])
        checks["verify_manifest_file 拒绝被篡改清单"] = not ok_bad

    return _report(checks)


def test_core_verify_and_load():
    """测试清单验签和内置远程缓存合并策略"""
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-verify-test-") as tmpdir:
        tmp = Path(tmpdir)
        now = datetime(2027, 1, 10, 12, 0, 0, tzinfo=timezone.utc)
        _, pub_b64, valid_raw = _make_manifest(
            tmp,
            ["alice@example.com"],
            issued_at=now - timedelta(days=2),
            days=14,
            key_name="main.pem",
        )
        _, wrong_pub_b64, _ = _make_manifest(
            tmp,
            ["alice@example.com"],
            issued_at=now - timedelta(days=2),
            days=14,
            key_name="wrong.pem",
        )

        vm, err = beta_pass.verify_manifest(valid_raw, pub_b64, "0.9.0b3", now=now)
        checks["verify_manifest 接受合法签名清单"] = vm is not None and err == "ok"

        tampered = json.loads(json.dumps(valid_raw))
        tampered["payload"]["hashes"] = ["f" * 64]
        vm_t, err_t = beta_pass.verify_manifest(tampered, pub_b64, "0.9.0b3", now=now)
        checks["verify_manifest 拒绝摘要被篡改清单"] = vm_t is None and err_t == "invalid_signature"

        vm_k, err_k = beta_pass.verify_manifest(valid_raw, wrong_pub_b64, "0.9.0b3", now=now)
        checks["verify_manifest 拒绝错误公钥"] = vm_k is None and err_k == "invalid_signature"

        vm_v, err_v = beta_pass.verify_manifest(valid_raw, pub_b64, "0.8.9", now=now)
        checks["verify_manifest 拒绝版本不匹配清单"] = vm_v is None and err_v == "version_mismatch"

        _, _, exp_raw = _make_manifest(
            tmp,
            ["alice@example.com"],
            issued_at=now - timedelta(days=20),
            days=14,
            key_name="main.pem",
        )
        vm_e, err_e = beta_pass.verify_manifest(exp_raw, pub_b64, "0.9.0b3", now=now)
        checks["verify_manifest 拒绝已过期清单"] = vm_e is None and err_e == "expired"

        vm_nd, err_nd = beta_pass.verify_manifest(["not", "dict"], pub_b64, "0.9.0b3", now=now)
        vm_ms, err_ms = beta_pass.verify_manifest({"payload": valid_raw["payload"]}, pub_b64, "0.9.0b3", now=now)
        checks["verify_manifest 拒绝非字典与缺少签名"] = (
            vm_nd is None and err_nd == "invalid_signature" and vm_ms is None and err_ms == "invalid_signature"
        )

        bundled = tmp / "bundled.json"
        cache = tmp / "cache.json"
        bundled.write_text(json.dumps(valid_raw, ensure_ascii=False), encoding="utf-8")

        _, _, newer_raw = _make_manifest(
            tmp,
            ["alice@example.com", "bob@example.com"],
            issued_at=now - timedelta(days=1),
            days=14,
            key_name="main.pem",
        )
        _, _, older_raw = _make_manifest(
            tmp,
            ["old@example.com"],
            issued_at=now - timedelta(days=5),
            days=14,
            key_name="main.pem",
        )

        chosen, cerr = beta_pass.load_active_manifest(
            bundled_path=bundled,
            cache_path=cache,
            manifest_url="https://example.invalid/beta_pass.json",
            public_key_b64=pub_b64,
            expected_version="0.9.0b3",
            remote_fetcher=lambda _u: newer_raw,
            now=now,
        )
        checks["远程更新且合法的清单覆盖内置并写入缓存"] = (
            cerr == "ok" and chosen is not None and chosen.source == "remote" and cache.exists()
        )

        cache_after_remote = cache.read_text(encoding="utf-8")
        bad_remote = json.loads(json.dumps(newer_raw))
        bad_remote["payload"]["hashes"] = ["a" * 64]

        for label, fetcher in (
            ("远程拉取失败回退内置清单", lambda _u: None),
            ("远程签名无效回退内置清单", lambda _u: bad_remote),
            ("远程签发时间更旧时防回滚", lambda _u: older_raw),
        ):
            fresh_cache = tmp / f"cache_{abs(hash(label))}.json"
            got, gerr = beta_pass.load_active_manifest(
                bundled_path=bundled,
                cache_path=fresh_cache,
                manifest_url="https://example.invalid/beta_pass.json",
                public_key_b64=pub_b64,
                expected_version="0.9.0b3",
                remote_fetcher=fetcher,
                now=now,
            )
            checks[label] = (
                gerr == "ok"
                and got is not None
                and got.source == "bundled"
                and got.issued_at == valid_raw["payload"]["issued_at"]
                and not fresh_cache.exists()
            )

        offline_a, err_a = beta_pass.load_active_manifest(
            bundled_path=bundled,
            cache_path=cache,
            manifest_url="https://example.invalid/beta_pass.json",
            public_key_b64=pub_b64,
            expected_version="0.9.0b3",
            fetch_remote=False,
            now=now,
        )
        offline_b, err_b = beta_pass.load_active_manifest(
            bundled_path=bundled,
            cache_path=cache,
            manifest_url="https://example.invalid/beta_pass.json",
            public_key_b64=pub_b64,
            expected_version="0.9.0b3",
            fetch_remote=True,
            remote_fetcher=lambda _u: None,
            now=now,
        )
        checks["离线启动继续沿用有效远程缓存清单"] = (
            err_a == "ok"
            and offline_a is not None
            and offline_a.source == "cache"
            and offline_a.issued_at == newer_raw["payload"]["issued_at"]
            and err_b == "ok"
            and offline_b is not None
            and offline_b.source == "cache"
            and cache.read_text(encoding="utf-8") == cache_after_remote
        )

    return _report(checks)


def test_existing_account_and_grace():
    """测试已登录账户核验 拒绝保护数据库 与 14 天离线宽限"""
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-grace-test-") as tmpdir:
        tmp = Path(tmpdir)
        store_path = tmp / "account_login.bin"
        settings_path = tmp / "settings.json"
        db_path = tmp / "evo.db"
        grace_path = tmp / "beta_pass_grace.bin"
        now = datetime(2027, 1, 10, 12, 0, 0, tzinfo=timezone.utc)

        _, pub_b64, raw_v1 = _make_manifest(
            tmp,
            ["alice@example.com"],
            issued_at=now,
            days=20,
            key_name="g.pem",
        )
        manifest_v1, _ = beta_pass.verify_manifest(raw_v1, pub_b64, "0.9.0b3", now=now)
        eh_alice = beta_pass.hash_email(manifest_v1.salt, "alice@example.com")

        _, _, raw_short = _make_manifest(
            tmp,
            ["alice@example.com"],
            issued_at=now,
            days=5,
            key_name="g.pem",
        )
        manifest_short, _ = beta_pass.verify_manifest(raw_short, pub_b64, "0.9.0b3", now=now)

        _, _, raw_removed = _make_manifest(
            tmp,
            ["bob@example.com"],
            issued_at=now + timedelta(hours=1),
            days=20,
            key_name="g.pem",
        )
        manifest_removed, _ = beta_pass.verify_manifest(raw_removed, pub_b64, "0.9.0b3", now=now)

        with _MockAccountServer() as srv, \
                mock.patch.object(account, "ACCOUNT_URL", srv.url), \
                mock.patch.object(account, "STORE", store_path), \
                mock.patch.object(app_settings, "SETTINGS_PATH", settings_path), \
                mock.patch.object(paths, "DB_PATH", db_path), \
                mock.patch.object(account_store, "DB_PATH", db_path):
            _reset_caches()
            secret_store.save(store_path, {
                "token": "tok_alice",
                "id": "acc_allow",
                "email": "alice@example.com",
                "nickname": "Alice",
            })

            d_allow = beta_pass.check_existing_account(manifest_v1, grace_path=grace_path, now=now)
            raw_grace = grace_path.read_bytes() if grace_path.exists() else b""
            checks["已登录白名单账户调用 me 接口并写入 DPAPI 宽限缓存"] = (
                d_allow.allowed
                and d_allow.status == "allowed"
                and ("GET", "/v1/me") in srv.calls
                and grace_path.exists()
                and b"alice@example.com" not in raw_grace
                and eh_alice.encode("utf-8") not in raw_grace
            )

            d_grace_ok = beta_pass.check_existing_account(
                manifest_v1,
                grace_path=grace_path,
                now=now + timedelta(days=13),
                me_caller=mock.Mock(side_effect=account.AccountError("offline")),
            )
            checks["断网且在 14 天与清单有效期内命中离线宽限"] = (
                d_grace_ok.allowed and d_grace_ok.status == "allowed_grace" and d_grace_ok.offline_grace
            )

            d_grace_14 = beta_pass.check_existing_account(
                manifest_v1,
                grace_path=grace_path,
                now=now + timedelta(days=14, seconds=1),
                me_caller=mock.Mock(side_effect=account.AccountError("offline")),
            )
            checks["超过 14 天后拒绝离线宽限"] = not d_grace_14.allowed

            short_grace = tmp / "grace_short.bin"
            beta_pass.save_grace_record("acc_allow", eh_alice, manifest_short, grace_path=short_grace, now=now)
            d_grace_mexp = beta_pass.check_existing_account(
                manifest_short,
                grace_path=short_grace,
                now=now + timedelta(days=6),
                me_caller=mock.Mock(side_effect=account.AccountError("offline")),
            )
            checks["清单过期后拒绝离线宽限"] = not d_grace_mexp.allowed

            d_grace_removed = beta_pass.check_existing_account(
                manifest_removed,
                grace_path=grace_path,
                now=now + timedelta(days=1),
                me_caller=mock.Mock(side_effect=account.AccountError("offline")),
            )
            checks["从新清单移除后拒绝离线宽限"] = not d_grace_removed.allowed

            d_signed_out = beta_pass.check_existing_account(
                manifest_v1,
                grace_path=grace_path,
                now=now + timedelta(days=1),
                me_caller=mock.Mock(side_effect=account.AccountError("expired", code="signed_out")),
            )
            checks["服务器返回 401 signed_out 时不使用宽限缓存"] = (
                not d_signed_out.allowed and d_signed_out.status == "need_login"
            )

            srv.me_account = {"id": "acc_deny", "email": "stranger@example.com", "nickname": "Stranger"}
            d_deny_absent = beta_pass.check_existing_account(manifest_v1, grace_path=grace_path, now=now)
            checks["非白名单拒绝文案准确且缺失数据库保持不存在"] = (
                not d_deny_absent.allowed
                and d_deny_absent.status == "not_whitelisted"
                and d_deny_absent.message == EXPECTED_DENIED_MSG
                and not db_path.exists()
            )

            sample_bytes = b"sqlite-existing-content-do-not-touch"
            db_path.write_bytes(sample_bytes)
            before_stat = db_path.stat()
            d_deny_existing = beta_pass.check_existing_account(manifest_v1, grace_path=grace_path, now=now)
            after_stat = db_path.stat()
            checks["非白名单拒绝不改动既有 evo db 内容与修改时间"] = (
                not d_deny_existing.allowed
                and db_path.read_bytes() == sample_bytes
                and before_stat.st_mtime_ns == after_stat.st_mtime_ns
            )
            _reset_caches()

    return _report(checks)


def test_logged_out_otp_gate():
    """测试未登录验证码门禁与拒绝零副作用"""
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-otp-test-") as tmpdir:
        tmp = Path(tmpdir)
        store_path = tmp / "account_login.bin"
        settings_path = tmp / "settings.json"
        db_path = tmp / "evo.db"
        grace_path = tmp / "beta_pass_grace.bin"
        now = datetime(2027, 1, 10, 12, 0, 0, tzinfo=timezone.utc)

        _, pub_b64, raw = _make_manifest(tmp, ["alice@example.com"], issued_at=now, days=14, key_name="otp.pem")
        manifest, _ = beta_pass.verify_manifest(raw, pub_b64, "0.9.0b3", now=now)

        with _MockAccountServer() as srv, \
                mock.patch.object(account, "ACCOUNT_URL", srv.url), \
                mock.patch.object(account, "STORE", store_path), \
                mock.patch.object(app_settings, "SETTINGS_PATH", settings_path), \
                mock.patch.object(paths, "DB_PATH", db_path), \
                mock.patch.object(account_store, "DB_PATH", db_path), \
                mock.patch.object(account_store, "claim_primary_owner") as claim_spy:
            _reset_caches()

            ok_no, info_no = beta_pass.send_gate_code("stranger@example.com", manifest)
            checks["非白名单邮箱在调用 send_code 前被拦截"] = (
                not ok_no
                and info_no.get("status") == "not_whitelisted"
                and info_no.get("message") == EXPECTED_DENIED_MSG
                and ("POST", "/v1/code") not in srv.calls
            )

            ok_yes, info_yes = beta_pass.send_gate_code("ALICE@example.com", manifest)
            checks["白名单邮箱调用 send_code 并返回等待秒数"] = (
                ok_yes and info_yes.get("wait") == 60 and ("POST", "/v1/code") in srv.calls
            )

            srv.login_account = {"id": "acc_deny", "email": "evil@example.com", "nickname": "Evil"}
            srv.login_token = "tok_revoke_me"
            d_bad = beta_pass.verify_gate_login(
                "alice@example.com",
                "123456",
                manifest,
                grace_path=grace_path,
                now=now,
            )
            settings_data = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
            checks["登录返回非白名单邮箱时吊销令牌且零本机副作用"] = (
                not d_bad.allowed
                and d_bad.status == "not_whitelisted"
                and d_bad.message == EXPECTED_DENIED_MSG
                and "tok_revoke_me" in srv.revoked
                and not store_path.exists()
                and "account_device" not in settings_data
                and claim_spy.call_count == 0
                and not db_path.exists()
            )

            srv.login_account = {"id": "acc_ok", "email": "alice@example.com", "nickname": "Alice"}
            srv.login_token = "tok_keep_me"
            d_ok = beta_pass.verify_gate_login(
                "alice@example.com",
                "654321",
                manifest,
                grace_path=grace_path,
                now=now,
            )
            checks["登录返回白名单邮箱时提交登录认领主库并写宽限缓存"] = (
                d_ok.allowed
                and d_ok.status == "allowed"
                and store_path.exists()
                and claim_spy.call_count == 1
                and claim_spy.call_args.args[0] == "acc_ok"
                and grace_path.exists()
            )
            _reset_caches()

    return _report(checks)


def test_defaults_badge_ui_and_build_guard():
    """测试默认关闭配置 徽章信息 门禁界面 HTTP 接口与私钥拦截"""
    checks = {}
    checks["BETA_GATE_ENABLED 默认为 False"] = beta_gate_config.BETA_GATE_ENABLED is False
    _reset_caches()
    d_off = beta_pass.enforce_startup_gate(fetch_remote=False)
    checks["默认关闭时门禁放行且无徽章信息"] = (
        d_off.allowed and d_off.status == "disabled" and beta_pass.ui_badge_info() is None
    )

    with tempfile.TemporaryDirectory(prefix="evo-ui-test-") as tmpdir:
        tmp = Path(tmpdir)
        now = datetime(2027, 1, 10, 12, 0, 0, tzinfo=timezone.utc)
        _, pub_b64, raw = _make_manifest(
            tmp,
            ["alice@example.com"],
            issuer="Evo 官方签发",
            issued_at=now,
            days=14,
            key_name="ui.pem",
        )
        manifest, _ = beta_pass.verify_manifest(raw, pub_b64, "0.9.0b3", now=now)
        bundled = tmp / "bundled.json"
        cache = tmp / "cache.json"
        bundled.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

        with mock.patch.object(beta_gate_config, "BETA_GATE_ENABLED", True), \
                mock.patch.object(beta_gate_config, "BETA_PUBLIC_KEY_B64", pub_b64), \
                mock.patch.object(beta_pass, "BUNDLED_MANIFEST_PATH", bundled), \
                mock.patch.object(beta_pass, "REMOTE_CACHE_PATH", cache):
            beta_pass._active_decision = None
            badge = beta_pass.ui_badge_info()
            checks["开启门禁后 ui_badge_info 返回版本签发者和过期日期"] = (
                isinstance(badge, dict)
                and badge.get("version") == "0.9.0b3"
                and badge.get("issuer") == "Evo 官方签发"
                and badge.get("expires_date") == manifest.expires_date
            )

        decision = beta_pass.GateDecision(
            allowed=False,
            status="need_login",
            message="",
            download_url="https://evotracker.cn/#download",
            issuer=manifest.issuer,
            version=manifest.version,
            expires_at=manifest.expires_at,
            manifest=manifest,
        )
        done_event = threading.Event()
        opened_urls = []
        state = {
            "token": "csrf_test_token_123",
            "html": beta_gate_ui._render_gate_html(decision, manifest, "csrf_test_token_123"),
            "send_code_fn": lambda _em: (True, {"wait": 45}),
            "verify_login_fn": lambda _em, _cd: beta_pass.GateDecision(
                allowed=True,
                status="allowed",
                message="",
                download_url=manifest.download_url,
                issuer=manifest.issuer,
                version=manifest.version,
                expires_at=manifest.expires_at,
                manifest=manifest,
            ),
            "open_url": lambda u: opened_urls.append(u),
            "download_url": "https://evotracker.cn/#download",
            "final_decision": decision,
            "done_event": done_event,
            "lock": threading.Lock(),
        }
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), beta_gate_ui._make_handler(state))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            st_get, body_get = _http_json(f"{base}/")
            checks["门禁界面 GET 根路径返回 HTML"] = (
                st_get == 200 and "csrf_test_token_123" in body_get and "<!DOCTYPE html>" in body_get
            )

            st_csrf, _ = _http_json(f"{base}/api/send-code", method="POST", body={"email": "alice@example.com"})
            checks["门禁界面 POST 缺少 CSRF 返回 403"] = st_csrf == 403

            hdr = {beta_gate_ui.CSRF_HEADER: "csrf_test_token_123"}
            st_sc, body_sc = _http_json(
                f"{base}/api/send-code",
                method="POST",
                body={"email": "alice@example.com"},
                headers=hdr,
            )
            sc_json = json.loads(body_sc)
            checks["门禁界面 send-code 接口正常返回"] = st_sc == 200 and sc_json.get("ok") is True and sc_json.get("wait") == 45

            state["download_url"] = "http://insecure.example/download"
            st_bad_dl, _ = _http_json(f"{base}/api/open-download", method="POST", body={}, headers=hdr)
            state["download_url"] = "https://evotracker.cn/#download"
            st_ok_dl, body_ok_dl = _http_json(f"{base}/api/open-download", method="POST", body={}, headers=hdr)
            checks["门禁界面 open-download 拦截非 https 并放行 https"] = (
                st_bad_dl == 400
                and st_ok_dl == 200
                and json.loads(body_ok_dl).get("ok") is True
                and opened_urls == ["https://evotracker.cn/#download"]
            )

            st_login, body_login = _http_json(
                f"{base}/api/login",
                method="POST",
                body={"email": "alice@example.com", "code": "123456"},
                headers=hdr,
            )
            checks["门禁界面 login 接口置位完成事件并放行"] = (
                st_login == 200
                and json.loads(body_login).get("allowed") is True
                and done_event.is_set()
            )

            done_event.clear()
            st_close, body_close = _http_json(f"{base}/api/close", method="POST", body={}, headers=hdr)
            checks["门禁界面 close 接口置位退出事件"] = (
                st_close == 200 and json.loads(body_close).get("ok") is True and done_event.is_set()
            )

            st_rebind, _ = _http_json(f"{base}/", headers={"Host": "evil.example"})
            checks["门禁界面拒绝伪造 Host 请求"] = st_rebind == 403
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        zero_grace_manifest = beta_pass.VerifiedManifest(
            version=manifest.version,
            issuer=manifest.issuer,
            issued_at=manifest.issued_at,
            expires_at=manifest.expires_at,
            grace_days=0,
            salt=manifest.salt,
            download_url=manifest.download_url,
            hashes=manifest.hashes,
            source=manifest.source,
            raw=manifest.raw,
            issued_ts=manifest.issued_ts,
            expires_ts=manifest.expires_ts,
        )
        zg_path = tmp / "zero_grace.bin"
        eh_zero = beta_pass.hash_email(manifest.salt, "alice@example.com")
        beta_pass.save_grace_record("acc_z", eh_zero, zero_grace_manifest, grace_path=zg_path, now=now)
        checks["grace_days 为 0 时不授予 14 天离线宽限"] = not beta_pass.check_grace_record(
            "acc_z", "alice@example.com", zero_grace_manifest, grace_path=zg_path, now=now + timedelta(seconds=10)
        )

        class _CrashedProc:
            def __init__(self, target=None, args=()):
                self.exitcode = 1
                self.args = args

            def start(self):
                return None

            def is_alive(self):
                return False

            def terminate(self):
                return None

            def kill(self):
                return None

            def join(self, timeout=None):
                return None

        class _FakeShell:
            def __init__(self):
                self.closed = False
                self._polls = 0

            def is_alive(self):
                self._polls += 1
                return self._polls <= 2

            def close(self):
                self.closed = True

        fake_shell = _FakeShell()
        fallback_calls = []
        with mock.patch.object(beta_gate_ui, "_webview2_state", return_value=(True, "C:/portable/wv2")), \
                mock.patch.object(beta_gate_ui.multiprocessing, "Process", side_effect=lambda **kw: _CrashedProc(**kw)), \
                mock.patch.object(beta_gate_ui, "_try_launch_app_shell", return_value=fake_shell) as shell_mock:
            d_login_init = beta_pass.GateDecision(
                allowed=False,
                status="need_login",
                message="",
                download_url="https://evotracker.cn/#download",
                issuer="Tester",
                version="0.9.0b3",
                expires_at=manifest.expires_at,
                manifest=manifest,
            )
            beta_gate_ui.run_gate_ui(
                d_login_init,
                manifest,
                send_code_fn=lambda _e: (False, {}),
                verify_login_fn=lambda _e, _c: d_login_init,
                open_url=lambda _u: None,
                show_fallback_dialog=lambda m, u, **kw: fallback_calls.append((m, u)),
            )
            checks["WebView2 子进程异常退出时登录态回退独立窗口"] = shell_mock.called

            d_deny_init = beta_pass.GateDecision(
                allowed=False,
                status="not_whitelisted",
                message=EXPECTED_DENIED_MSG,
                download_url="https://evotracker.cn/#download",
                issuer="Tester",
                version="0.9.0b3",
                expires_at=manifest.expires_at,
                manifest=manifest,
            )
            beta_gate_ui.run_gate_ui(
                d_deny_init,
                manifest,
                send_code_fn=None,
                verify_login_fn=None,
                open_url=lambda _u: None,
                show_fallback_dialog=lambda m, u, **kw: fallback_calls.append((m, u)),
            )
            checks["WebView2 子进程异常退出时拒绝态回退原生弹窗"] = len(fallback_calls) == 1

        for folder, filename in (
            ("code", "leak.pem"),
            ("config", "secret.key"),
            ("code", "my_beta_private_backup.txt"),
        ):
            fake_root = tmp / f"pkg_{folder}_{filename}"
            (fake_root / "code").mkdir(parents=True)
            (fake_root / "config").mkdir(parents=True)
            (fake_root / folder / filename).write_text("dummy", encoding="utf-8")
            blocked = False
            with mock.patch.object(build_tool, "ROOT", fake_root):
                try:
                    build_tool.check_no_private_keys()
                except SystemExit:
                    blocked = True
            checks[f"check_no_private_keys 拦截 {folder} {filename}"] = blocked

        clean_root = tmp / "pkg_clean"
        (clean_root / "code").mkdir(parents=True)
        (clean_root / "config").mkdir(parents=True)
        (clean_root / "config" / "beta_pass.json").write_text("{}", encoding="utf-8")
        clean_ok = True
        with mock.patch.object(build_tool, "ROOT", clean_root):
            try:
                build_tool.check_no_private_keys()
            except SystemExit:
                clean_ok = False
        checks["check_no_private_keys 放行正常清单文件"] = clean_ok

        fake_dist = tmp / "fake_dist"
        (fake_dist / "_internal" / "certifi").mkdir(parents=True)
        (fake_dist / "_internal" / "certifi" / "cacert.pem").write_text("ca-bundle", encoding="utf-8")
        certifi_ok = True
        with mock.patch.object(build_tool, "DIST", fake_dist):
            try:
                build_tool.configure_beta_pass(None)
            except SystemExit:
                certifi_ok = False
        checks["configure_beta_pass 不误伤第三方 certifi 根证书"] = certifi_ok

    return _report(checks)


def test_cold_start_invariant():
    """测试冷启动不导入重型依赖库"""
    script = (
        f"import sys, evo_app, panel_app, beta_pass, beta_gate_ui; "
        f"print(','.join(m for m in {HEAVY_IMPORTS!r} if m in sys.modules))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=CODE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    loaded = [m for m in proc.stdout.strip().split(",") if m]
    label = f"冷启动不加载重型库 {' '.join(loaded) if loaded else '无'}"
    return _report({label: not loaded})


def main():
    """运行全部内测通行证测试"""
    groups = (
        ("离线签名工具", test_offline_signer),
        ("核心验签与清单加载", test_core_verify_and_load),
        ("已登录账户核验与离线宽限", test_existing_account_and_grace),
        ("未登录验证码门禁与零副作用", test_logged_out_otp_gate),
        ("默认关闭 徽章 门禁界面与打包检查", test_defaults_badge_ui_and_build_guard),
        ("冷启动依赖边界", test_cold_start_invariant),
    )
    all_ok = True
    for title, fn in groups:
        print(f"内测通行证 {title}")
        if not fn():
            all_ok = False
    return all_ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
