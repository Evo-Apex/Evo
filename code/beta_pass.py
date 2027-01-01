"""内测通行证离线验签与启动门禁引擎"""

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import account
import beta_gate_config
import secret_store
from evo_log import EVO_LOGW
from paths import APP_DIR, DB_PATH

DENIED_MESSAGE = "当前为 0.9.0b3 授信内测版，你的 Evo 账户暂未在测试白名单内，请退回正式版 0.8.9"
EXPIRED_MESSAGE = "当前 0.9.0b3 授信内测通行证已过期，请更新内测清单或退回正式版 0.8.9"
INVALID_MESSAGE = "当前 0.9.0b3 授信内测通行证校验失败，请重新获取受信任安装包或退回正式版 0.8.9"
REMOTE_TIMEOUT = 4
MAX_MANIFEST_BYTES = 256 * 1024
CLOCK_SKEW_SECONDS = 300
BUNDLED_MANIFEST_PATH = APP_DIR / "config" / "beta_pass.json"
REMOTE_CACHE_PATH = DB_PATH.parent / "beta_pass_remote.json"
GRACE_STORE_PATH = DB_PATH.parent / "beta_pass_grace.bin"

_ERROR_PRIORITY = {
    "expired": 4,
    "version_mismatch": 3,
    "invalid_signature": 2,
    "invalid_manifest": 1,
    "missing_manifest": 0,
}

_active_decision = None


@dataclass(frozen=True)
class VerifiedManifest:
    """验签通过的内测通行证清单"""

    version: str
    issuer: str
    issued_at: str
    expires_at: str
    grace_days: int
    salt: str
    download_url: str
    hashes: frozenset[str]
    source: str
    raw: dict
    issued_ts: float
    expires_ts: float

    @property
    def expires_date(self) -> str:
        """返回年月日过期日期"""
        return self.expires_at[:10]


@dataclass(frozen=True)
class GateDecision:
    """启动门禁裁决结果"""

    allowed: bool
    status: str
    message: str
    download_url: str
    issuer: str = ""
    version: str = ""
    expires_at: str = ""
    offline_grace: bool = False
    manifest: VerifiedManifest | None = None
    email_masked: str = ""


def is_gate_enabled() -> bool:
    """返回当前构建是否启用内测门禁"""
    return bool(beta_gate_config.BETA_GATE_ENABLED)


def normalize_email(email: str) -> str:
    """归一化邮箱为去首尾空格的小写文本"""
    return str(email or "").strip().lower()


def hash_email(salt: str, email: str) -> str:
    """计算加盐邮箱的 SHA256 十六进制摘要"""
    return hashlib.sha256(f"{salt}:{normalize_email(email)}".encode("utf-8")).hexdigest()


def canonical_payload_bytes(payload: dict) -> bytes:
    """序列化规范 JSON 字节用于 Ed25519 验签"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _now_utc(now=None) -> datetime:
    """获取当前 UTC 时间对象"""
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    return datetime.fromtimestamp(float(now), tz=timezone.utc)


def _parse_utc_iso(value) -> datetime | None:
    """解析带时区的 ISO 时间字符串"""
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _is_hex64(value) -> bool:
    """判断是否 64 位小写十六进制字符串"""
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _verify_ed25519(pub_bytes: bytes, sig_bytes: bytes, message: bytes) -> bool:
    """延迟导入 cryptography 执行 Ed25519 验签"""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(pub_bytes).verify(sig_bytes, message)
        return True
    except (InvalidSignature, ValueError):
        return False


def verify_manifest(
    raw: dict,
    public_key_b64: str,
    expected_version: str,
    *,
    source: str = "bundled",
    now=None,
) -> tuple[VerifiedManifest | None, str]:
    """校验清单签名 结构 版本与有效期"""
    if not isinstance(raw, dict):
        return None, "invalid_signature"
    payload = raw.get("payload")
    signature = raw.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature, str):
        return None, "invalid_signature"
    if not isinstance(public_key_b64, str) or not public_key_b64:
        return None, "invalid_signature"
    try:
        pub_bytes = base64.b64decode(public_key_b64, validate=True)
        sig_bytes = base64.b64decode(signature, validate=True)
    except ValueError:
        return None, "invalid_signature"
    if len(pub_bytes) != 32 or len(sig_bytes) != 64:
        return None, "invalid_signature"
    if not _verify_ed25519(pub_bytes, sig_bytes, canonical_payload_bytes(payload)):
        return None, "invalid_signature"

    schema = payload.get("schema")
    salt = payload.get("salt")
    issuer = payload.get("issuer")
    hashes = payload.get("hashes")
    if schema != 1 or isinstance(schema, bool):
        return None, "invalid_manifest"
    if not isinstance(salt, str) or not salt or not isinstance(issuer, str) or not issuer:
        return None, "invalid_manifest"
    if not isinstance(hashes, list) or not hashes or not all(_is_hex64(h) for h in hashes):
        return None, "invalid_manifest"

    issued_dt = _parse_utc_iso(payload.get("issued_at"))
    expires_dt = _parse_utc_iso(payload.get("expires_at"))
    if issued_dt is None or expires_dt is None or expires_dt <= issued_dt:
        return None, "invalid_manifest"

    grace_days = payload.get("grace_days", beta_gate_config.BETA_GRACE_DAYS)
    if isinstance(grace_days, bool) or not isinstance(grace_days, int) or grace_days < 0:
        return None, "invalid_manifest"

    download_url = payload.get("download_url")
    if not isinstance(download_url, str) or not download_url.startswith("https://"):
        download_url = beta_gate_config.BETA_DOWNLOAD_URL

    version = payload.get("version")
    if version != expected_version:
        return None, "version_mismatch"

    if _now_utc(now) > expires_dt:
        return None, "expired"

    manifest = VerifiedManifest(
        version=version,
        issuer=issuer,
        issued_at=payload["issued_at"],
        expires_at=payload["expires_at"],
        grace_days=grace_days,
        salt=salt,
        download_url=download_url,
        hashes=frozenset(hashes),
        source=source,
        raw=raw,
        issued_ts=issued_dt.timestamp(),
        expires_ts=expires_dt.timestamp(),
    )
    return manifest, "ok"


def _read_json_file(path: Path) -> dict | None:
    """安全读取本地 JSON 文件"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _save_json_atomic(path: Path, data: dict) -> None:
    """原子写入 JSON 缓存文件"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def fetch_remote_manifest(url: str, *, timeout: int = REMOTE_TIMEOUT) -> dict | None:
    """通过 HTTPS 拉取远程静态内测清单"""
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    headers = {
        "User-Agent": f"Evo/{beta_gate_config.BETA_TARGET_VERSION}",
        "Accept": "application/json",
        "Cache-Control": "no-cache",
    }
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(MAX_MANIFEST_BYTES + 1)
    except (urllib.error.URLError, OSError):
        return None
    if len(body) > MAX_MANIFEST_BYTES:
        return None
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def load_active_manifest(
    *,
    bundled_path=None,
    cache_path=None,
    manifest_url=None,
    public_key_b64=None,
    expected_version=None,
    fetch_remote: bool = True,
    remote_fetcher=None,
    now=None,
) -> tuple[VerifiedManifest | None, str]:
    """综合内置 缓存和远程清单并选取最新有效签发版本"""
    bundled = Path(bundled_path) if bundled_path is not None else BUNDLED_MANIFEST_PATH
    cache = Path(cache_path) if cache_path is not None else REMOTE_CACHE_PATH
    url = beta_gate_config.BETA_MANIFEST_URL if manifest_url is None else manifest_url
    pubkey = beta_gate_config.BETA_PUBLIC_KEY_B64 if public_key_b64 is None else public_key_b64
    version = beta_gate_config.BETA_TARGET_VERSION if expected_version is None else expected_version

    candidates: list[tuple[str, dict]] = []
    for source, path in (("bundled", bundled), ("cache", cache)):
        raw = _read_json_file(path)
        if raw is not None:
            candidates.append((source, raw))

    if fetch_remote and url:
        fetcher = remote_fetcher or fetch_remote_manifest
        remote_raw = fetcher(url)
        if isinstance(remote_raw, dict):
            candidates.append(("remote", remote_raw))

    if not candidates:
        return None, "missing_manifest"

    best_manifest: VerifiedManifest | None = None
    best_local_ts: float | None = None
    best_error = "missing_manifest"
    for source, raw in candidates:
        manifest, err = verify_manifest(raw, pubkey, version, source=source, now=now)
        if manifest is None:
            if _ERROR_PRIORITY.get(err, 0) > _ERROR_PRIORITY.get(best_error, -1):
                best_error = err
            continue
        if source in ("bundled", "cache"):
            if best_local_ts is None or manifest.issued_ts > best_local_ts:
                best_local_ts = manifest.issued_ts
        if best_manifest is None or manifest.issued_ts > best_manifest.issued_ts:
            best_manifest = manifest
        elif source == "remote" and manifest.issued_ts == best_manifest.issued_ts:
            best_manifest = manifest

    if best_manifest is None:
        return None, best_error

    if best_manifest.source == "remote" and (best_local_ts is None or best_manifest.issued_ts >= best_local_ts):
        try:
            _save_json_atomic(cache, best_manifest.raw)
        except OSError as exc:
            EVO_LOGW("beta_pass", f"写入远程内测清单缓存失败 {exc}")

    return best_manifest, "ok"


def save_grace_record(account_id: str, email_hash: str, manifest: VerifiedManifest, *, grace_path=None, now=None) -> None:
    """加密保存离线宽限核验记录"""
    target = Path(grace_path) if grace_path is not None else GRACE_STORE_PATH
    now_ts = _now_utc(now).timestamp()
    raw_days = beta_gate_config.BETA_GRACE_DAYS if manifest.grace_days is None else int(manifest.grace_days)
    grace_days = min(max(0, raw_days), beta_gate_config.BETA_GRACE_DAYS)
    grace_until = min(now_ts + grace_days * 86400, manifest.expires_ts)
    record = {
        "account_id": str(account_id),
        "email_hash": str(email_hash),
        "version": manifest.version,
        "verified_at": now_ts,
        "grace_until": grace_until,
        "issuer": manifest.issuer,
    }
    secret_store.save(target, record)


def check_grace_record(account_id: str, email: str, manifest: VerifiedManifest, *, grace_path=None, now=None) -> bool:
    """校验本机加密宽限记录是否仍在有效期内"""
    target = Path(grace_path) if grace_path is not None else GRACE_STORE_PATH
    rec = secret_store.load(target)
    if not isinstance(rec, dict):
        return False
    if rec.get("account_id") != account_id or rec.get("version") != manifest.version:
        return False
    eh = hash_email(manifest.salt, email)
    if rec.get("email_hash") != eh or eh not in manifest.hashes:
        return False
    verified_at = rec.get("verified_at")
    grace_until = rec.get("grace_until")
    if isinstance(verified_at, bool) or not isinstance(verified_at, (int, float)):
        return False
    if isinstance(grace_until, bool) or not isinstance(grace_until, (int, float)):
        return False
    now_ts = _now_utc(now).timestamp()
    return float(verified_at) - CLOCK_SKEW_SECONDS <= now_ts <= min(float(grace_until), manifest.expires_ts)


def _decision_from_manifest(
    manifest: VerifiedManifest,
    *,
    allowed: bool,
    status: str,
    message: str,
    offline_grace: bool = False,
    email_masked: str = "",
) -> GateDecision:
    """根据已验签清单构造门禁裁决对象"""
    return GateDecision(
        allowed=allowed,
        status=status,
        message=message,
        download_url=manifest.download_url,
        issuer=manifest.issuer,
        version=manifest.version,
        expires_at=manifest.expires_at,
        offline_grace=offline_grace,
        manifest=manifest,
        email_masked=email_masked,
    )


def check_existing_account(
    manifest: VerifiedManifest,
    *,
    grace_path=None,
    now=None,
    me_caller=None,
) -> GateDecision:
    """核验本机已登录账户是否具备内测白名单资格"""
    local = account.state()
    tok = account.token()
    if local is None or not tok:
        return _decision_from_manifest(manifest, allowed=False, status="need_login", message="")

    caller = me_caller or (lambda: account.call("GET", "/v1/me", timeout=8))
    try:
        reply = caller()
    except account.AccountError as exc:
        if exc.code == "signed_out":
            return _decision_from_manifest(manifest, allowed=False, status="need_login", message="")
        local_email = local.get("email", "")
        masked = account.mask(local_email)
        if check_grace_record(local["id"], local_email, manifest, grace_path=grace_path, now=now):
            return _decision_from_manifest(
                manifest,
                allowed=True,
                status="allowed_grace",
                message="",
                offline_grace=True,
                email_masked=masked,
            )
        return _decision_from_manifest(
            manifest,
            allowed=False,
            status="need_login",
            message=f"无法连接账户服务器核验内测资格（{exc}），请联网后重新登录验证",
            email_masked=masked,
        )

    server_acct = reply["account"]
    email = server_acct.get("email", "")
    masked = account.mask(email)
    eh = hash_email(manifest.salt, email)
    if eh in manifest.hashes:
        try:
            save_grace_record(server_acct["id"], eh, manifest, grace_path=grace_path, now=now)
        except OSError as exc:
            EVO_LOGW("beta_pass", f"写入离线宽限记录失败 {exc}")
        return _decision_from_manifest(manifest, allowed=True, status="allowed", message="", email_masked=masked)
    return _decision_from_manifest(manifest, allowed=False, status="not_whitelisted", message=DENIED_MESSAGE, email_masked=masked)


def send_gate_code(email: str, manifest: VerifiedManifest) -> tuple[bool, dict]:
    """前置核验白名单后再向邮箱发送登录验证码"""
    normalized = normalize_email(email)
    if not normalized or "@" not in normalized:
        return False, {"status": "error", "message": "请输入有效的 Evo 账户邮箱"}
    if hash_email(manifest.salt, normalized) not in manifest.hashes:
        return False, {"status": "not_whitelisted", "message": DENIED_MESSAGE, "download_url": manifest.download_url}
    try:
        wait = account.send_code(normalized)
    except account.AccountError as exc:
        return False, {"status": "error", "message": str(exc), "code": exc.code}
    return True, {"wait": wait}


def verify_gate_login(
    email: str,
    code: str,
    manifest: VerifiedManifest,
    *,
    grace_path=None,
    now=None,
) -> GateDecision:
    """无污染校验验证码登录 仅白名单账户提交本机登录态"""
    acct, tok, dev = account.verify_login_only(email, code)
    server_email = acct.get("email", "")
    masked = account.mask(server_email)
    eh = hash_email(manifest.salt, server_email)
    if eh not in manifest.hashes:
        account.revoke_token(tok)
        return _decision_from_manifest(
            manifest,
            allowed=False,
            status="not_whitelisted",
            message=DENIED_MESSAGE,
            email_masked=masked,
        )
    account.commit_login(acct, tok, dev)
    try:
        save_grace_record(acct["id"], eh, manifest, grace_path=grace_path, now=now)
    except OSError as exc:
        EVO_LOGW("beta_pass", f"写入离线宽限记录失败 {exc}")
    return _decision_from_manifest(manifest, allowed=True, status="allowed", message="", email_masked=masked)


def _default_ui_runner():
    """延迟导入门禁弹窗入口"""
    import beta_gate_ui

    return beta_gate_ui.run_gate_ui


def enforce_startup_gate(*, ui_runner=None, fetch_remote: bool = True, now=None) -> GateDecision:
    """执行启动期授信内测门禁检查"""
    global _active_decision
    if not is_gate_enabled():
        return GateDecision(allowed=True, status="disabled", message="", download_url=beta_gate_config.BETA_DOWNLOAD_URL)

    manifest, err = load_active_manifest(fetch_remote=fetch_remote, now=now)
    runner = ui_runner or _default_ui_runner()
    if manifest is None:
        message = EXPIRED_MESSAGE if err == "expired" else INVALID_MESSAGE
        denied = GateDecision(
            allowed=False,
            status=err,
            message=message,
            download_url=beta_gate_config.BETA_DOWNLOAD_URL,
            version=beta_gate_config.BETA_TARGET_VERSION,
        )
        return runner(denied, None, send_code_fn=None, verify_login_fn=None)

    decision = check_existing_account(manifest, now=now)
    if decision.allowed:
        _active_decision = decision
        return decision

    final = runner(
        decision,
        manifest,
        send_code_fn=lambda em: send_gate_code(em, manifest),
        verify_login_fn=lambda em, cd: verify_gate_login(em, cd, manifest, now=now),
    )
    if final.allowed:
        _active_decision = final
    return final


def ui_badge_info() -> dict | None:
    """返回面板展示所需的内测徽章信息"""
    if not is_gate_enabled():
        return None
    if _active_decision is not None and (_active_decision.version or _active_decision.issuer):
        return {
            "version": _active_decision.version,
            "issuer": _active_decision.issuer,
            "expires_date": _active_decision.expires_at[:10],
            "offline_grace": _active_decision.offline_grace,
        }
    manifest, _ = load_active_manifest(fetch_remote=False)
    if manifest is not None:
        return {
            "version": manifest.version,
            "issuer": manifest.issuer,
            "expires_date": manifest.expires_date,
            "offline_grace": False,
        }
    return {
        "version": beta_gate_config.BETA_TARGET_VERSION,
        "issuer": "",
        "expires_date": "",
        "offline_grace": False,
    }
