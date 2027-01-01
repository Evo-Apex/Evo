"""离线生成并签发内测通行证 Ed25519 密钥与白名单清单"""

import argparse
import base64
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY_PATH = Path.home() / ".evo_beta_keys" / "evo_beta_ed25519.pem"
DEFAULT_VERSION = "0.9.0b3"
DEFAULT_DAYS = 14
DEFAULT_SALT = "evo-beta-0.9.0b3-v1"
DEFAULT_DOWNLOAD_URL = "https://evotracker.cn/#download"
EMAIL_HEADERS = {"email", "邮箱", "mail"}


def _is_inside_repo(path: Path) -> bool:
    """判断路径是否位于仓库目录内"""
    try:
        path.resolve().relative_to(REPO_ROOT.resolve())
        return True
    except ValueError:
        return False


def _utc_iso_z(dt: datetime) -> str:
    """格式化为 UTC ISO 时间串"""
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc_iso(value: str) -> datetime | None:
    """解析带时区的 UTC ISO 时间串"""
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


def _canonical_payload_bytes(payload: dict) -> bytes:
    """序列化待签名的规范 JSON 字节"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _validate_email(email: str) -> bool:
    """基础邮箱格式校验"""
    if not email or any(ch.isspace() for ch in email):
        return False
    if email.count("@") != 1:
        return False
    local, domain = email.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False
    return True


def _hash_email(salt: str, email: str) -> str:
    """计算加盐邮箱 SHA256 摘要"""
    return hashlib.sha256(f"{salt}:{email}".encode("utf-8")).hexdigest()


def _is_hex64(value: object) -> bool:
    """校验 64 位小写十六进制字符串"""
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def generate_keypair_files(out_path, *, force: bool = False, allow_repo_path: bool = False) -> dict:
    """生成 Ed25519 私钥文件并返回公钥 Base64 与指纹"""
    target = Path(out_path)
    if not allow_repo_path and _is_inside_repo(target):
        raise ValueError("拒绝把私钥写入仓库目录内 请使用仓库外路径或显式传入 allow repo path 参数")
    if target.exists() and not force:
        raise FileExistsError(f"私钥文件已存在 {target}")
    private_key = Ed25519PrivateKey.generate()
    pem_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pem_bytes)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    pub_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "private_key_path": str(target),
        "public_key_b64": base64.b64encode(pub_raw).decode("ascii"),
        "fingerprint": hashlib.sha256(pub_raw).hexdigest(),
    }


def load_emails(path) -> list[str]:
    """从 txt 或 csv 文件读取并校验归一化邮箱列表"""
    source = Path(path)
    text = source.read_text(encoding="utf-8-sig")
    emails: list[str] = []
    if source.suffix.lower() == ".csv":
        reader = csv.reader(text.splitlines())
        col_idx: int | None = None
        for line_no, row in enumerate(reader, start=1):
            if not row or all(not cell.strip() for cell in row):
                continue
            first = row[0].strip()
            if first.startswith("#"):
                continue
            if col_idx is None:
                detected = None
                for idx, cell in enumerate(row):
                    if cell.strip().lower() in EMAIL_HEADERS:
                        detected = idx
                        break
                if detected is not None:
                    col_idx = detected
                    continue
                col_idx = 0
                if first.lower() in {"email", "邮箱"}:
                    continue
            if col_idx >= len(row):
                raise ValueError(f"第 {line_no} 行缺少邮箱列")
            email = row[col_idx].strip().lower()
            if not _validate_email(email):
                raise ValueError(f"第 {line_no} 行邮箱格式无效 {email}")
            emails.append(email)
    else:
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            email = stripped.lower()
            if not _validate_email(email):
                raise ValueError(f"第 {line_no} 行邮箱格式无效 {email}")
            emails.append(email)
    result = sorted(set(emails))
    if not result:
        raise ValueError("白名单邮箱列表为空")
    return result


def build_signed_manifest(
    private_key_path,
    emails: list[str],
    *,
    version: str = DEFAULT_VERSION,
    issuer: str,
    days: int = DEFAULT_DAYS,
    salt: str = DEFAULT_SALT,
    download_url: str = DEFAULT_DOWNLOAD_URL,
    issued_at: datetime | None = None,
) -> dict:
    """使用私钥构建并自检已签名的内测清单"""
    if not version or not isinstance(version, str):
        raise ValueError("版本号不能为空")
    if not issuer or not isinstance(issuer, str) or not issuer.strip():
        raise ValueError("签发者不能为空")
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError("有效天数必须为大于等于 1 的整数")
    if not salt or not isinstance(salt, str):
        raise ValueError("盐值不能为空")
    if not isinstance(download_url, str) or not download_url.startswith("https://"):
        raise ValueError("下载地址必须以 https 开头")
    normalized = sorted({str(e or "").strip().lower() for e in emails})
    if not normalized or any(not _validate_email(e) for e in normalized):
        raise ValueError("邮箱列表为空或包含无效邮箱")

    pem_bytes = Path(private_key_path).read_bytes()
    private_key = serialization.load_pem_private_key(pem_bytes, password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("私钥不是 Ed25519 格式")

    issued_dt = (issued_at or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    expires_dt = issued_dt + timedelta(days=days)
    hashes = sorted({_hash_email(salt, e) for e in normalized})
    payload = {
        "schema": 1,
        "version": version,
        "issuer": issuer.strip(),
        "issued_at": _utc_iso_z(issued_dt),
        "expires_at": _utc_iso_z(expires_dt),
        "grace_days": min(days, 14),
        "salt": salt,
        "download_url": download_url,
        "hashes": hashes,
    }
    canonical = _canonical_payload_bytes(payload)
    sig_bytes = private_key.sign(canonical)
    signature = base64.b64encode(sig_bytes).decode("ascii")
    manifest = {"payload": payload, "signature": signature}

    serialized_lower = json.dumps(manifest, ensure_ascii=False, indent=2).lower()
    for email in normalized:
        if email in serialized_lower:
            raise ValueError("自检失败 序列化结果中包含明文邮箱")
    private_key.public_key().verify(base64.b64decode(signature, validate=True), canonical)
    return manifest


def verify_manifest_file(
    manifest_path,
    pubkey_b64: str,
    *,
    expected_version: str = DEFAULT_VERSION,
    check_email: str | None = None,
) -> tuple[bool, str]:
    """校验已签名的内测清单文件 并可选核对指定邮箱"""
    raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return False, "清单格式不是 JSON 对象"
    payload = raw.get("payload")
    signature = raw.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature, str):
        return False, "清单缺少 payload 或 signature 字段"
    try:
        pub_bytes = base64.b64decode(pubkey_b64, validate=True)
        sig_bytes = base64.b64decode(signature, validate=True)
    except ValueError:
        return False, "公钥或签名 Base64 解码失败"
    if len(pub_bytes) != 32 or len(sig_bytes) != 64:
        return False, "公钥或签名长度无效"
    try:
        Ed25519PublicKey.from_public_bytes(pub_bytes).verify(sig_bytes, _canonical_payload_bytes(payload))
    except (InvalidSignature, ValueError):
        return False, "Ed25519 签名校验失败"

    if payload.get("schema") != 1 or isinstance(payload.get("schema"), bool):
        return False, "清单 schema 不受支持"
    if payload.get("version") != expected_version:
        return False, f"清单版本不匹配 期望 {expected_version} 实际 {payload.get('version')}"
    salt = payload.get("salt")
    issuer = payload.get("issuer")
    hashes = payload.get("hashes")
    if not isinstance(salt, str) or not salt or not isinstance(issuer, str) or not issuer:
        return False, "清单 salt 或 issuer 无效"
    if not isinstance(hashes, list) or not hashes or not all(_is_hex64(h) for h in hashes):
        return False, "清单 hashes 无效"
    issued_dt = _parse_utc_iso(payload.get("issued_at"))
    expires_dt = _parse_utc_iso(payload.get("expires_at"))
    if issued_dt is None or expires_dt is None or expires_dt <= issued_dt:
        return False, "清单时间字段无效"
    if datetime.now(timezone.utc) > expires_dt:
        return False, f"清单已过期 过期时间 {payload.get('expires_at')}"

    summary = f"校验通过 版本 {payload['version']} 签发者 {issuer} 条数 {len(hashes)} 过期 {payload['expires_at']}"
    if check_email is not None:
        normalized = str(check_email).strip().lower()
        found = _hash_email(salt, normalized) in set(hashes)
        status = "在白名单内" if found else "不在白名单内"
        summary = f"{summary} 邮箱检查 {status}"
    return True, summary


def _build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器"""
    parser = argparse.ArgumentParser(description="离线签发与校验 Evo 内测通行证")
    sub = parser.add_subparsers(dest="command", required=True)

    p_key = sub.add_parser("keygen", help="生成 Ed25519 密钥对")
    p_key.add_argument("--out", default=str(DEFAULT_KEY_PATH))
    p_key.add_argument("--force", action="store_true")
    p_key.add_argument("--allow-repo-path", action="store_true")

    p_sign = sub.add_parser("sign", help="签发内测白名单清单")
    p_sign.add_argument("--key", required=True)
    p_sign.add_argument("--emails", required=True)
    p_sign.add_argument("--version", default=DEFAULT_VERSION)
    p_sign.add_argument("--issuer", required=True)
    p_sign.add_argument("--days", type=int, default=DEFAULT_DAYS)
    p_sign.add_argument("--salt", default=DEFAULT_SALT)
    p_sign.add_argument("--download-url", default=DEFAULT_DOWNLOAD_URL)
    p_sign.add_argument("--out", default="beta_pass.json")

    p_verify = sub.add_parser("verify", help="校验已签发清单")
    p_verify.add_argument("--manifest", required=True)
    p_verify.add_argument("--pubkey", required=True)
    p_verify.add_argument("--version", default=DEFAULT_VERSION)
    p_verify.add_argument("--check-email", default=None)
    return parser


def main(argv=None) -> int:
    """命令行入口"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "keygen":
            info = generate_keypair_files(args.out, force=args.force, allow_repo_path=args.allow_repo_path)
            print(f"私钥已保存 {info['private_key_path']}")
            print(f"BETA_PUBLIC_KEY_B64={info['public_key_b64']}")
            print(f"公钥 SHA256 指纹 {info['fingerprint']}")
            print("警告 请妥善离线保管私钥 切勿提交到仓库")
            return 0
        if args.command == "sign":
            emails = load_emails(args.emails)
            manifest = build_signed_manifest(
                args.key,
                emails,
                version=args.version,
                issuer=args.issuer,
                days=args.days,
                salt=args.salt,
                download_url=args.download_url,
            )
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"签发完成 输出 {out_path} 哈希条数 {len(manifest['payload']['hashes'])}")
            return 0
        if args.command == "verify":
            ok, message = verify_manifest_file(
                args.manifest,
                args.pubkey,
                expected_version=args.version,
                check_email=args.check_email,
            )
            print(message)
            return 0 if ok else 1
    except Exception as exc:
        print(f"执行失败 {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
