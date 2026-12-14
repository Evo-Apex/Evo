"""Claude 自动审查脚本的密钥脱敏出口契约测试（不依赖 claude_agent_sdk 与 captures/）。"""

from __future__ import annotations

import base64
from pathlib import Path
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / ".github" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import claude_review  # noqa: E402


def report(checks: dict[str, bool]) -> bool:
    for label, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {label}")
    return all(checks.values())


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    fake_api_key = "sk-ant-api03-TESTSECRET9876543210abcdef"
    fake_gh_token = "ghs_ExampleRunnerToken1234567890ABCD"
    fake_custom = "MyCustomSecret+Value/999"
    fake_env = {
        "ANTHROPIC_API_KEY": fake_api_key,
        "GH_TOKEN": fake_gh_token,
        "CUSTOM_SECRET": fake_custom,
        "HAS_ANTHROPIC_KEY": "true",
        "SECRET_PATH": "/tmp/not-a-secret",
    }

    checks: dict[str, bool] = {}

    raw_sample = f"key={fake_api_key} token={fake_gh_token} normal=正常中文审查结论"
    redacted_raw = claude_review.redact_secrets(raw_sample, env=fake_env)
    assert fake_api_key not in redacted_raw and fake_gh_token not in redacted_raw, ("raw", redacted_raw)
    assert "正常中文审查结论" in redacted_raw, ("preserve_text", redacted_raw)
    checks["脱敏原始 ANTHROPIC_API_KEY 与 GH_TOKEN 且保留正常中文内容"] = True

    b64_secret = base64.b64encode(fake_custom.encode("utf-8")).decode("ascii")
    url_secret = quote(fake_custom, safe="")
    rev_secret = fake_custom[::-1]
    obf_sample = f"b64={b64_secret} stripped={b64_secret.rstrip('=')} url={url_secret} rev={rev_secret}"
    redacted_obf = claude_review.redact_secrets(obf_sample, env=fake_env)
    for leaked in (fake_custom, b64_secret, b64_secret.rstrip("="), url_secret, rev_secret):
        assert leaked not in redacted_obf, (leaked, redacted_obf)
    checks["脱敏 base64 / URL 编码 / 反转变形密钥"] = True

    pat_sample = (
        "leak1=sk-ant-api03-OtherLeakedKey1234567890 "
        "leak2=ghp_1234567890abcdefghij1234567890 "
        "leak3=github_pat_11ABCDEF0123456789_xyz "
        "leak4=Authorization: basic dXNlcjpzZWNyZXR0b2tlbjEyMzQ="
    )
    redacted_pat = claude_review.redact_secrets(pat_sample, env={})
    for marker in ("OtherLeakedKey", "ghp_123456", "github_pat_11", "dXNlcjpz"):
        assert marker not in redacted_pat, (marker, redacted_pat)
    checks["兜底正则脱敏未知 sk-ant / gh* / github_pat / Authorization 凭据"] = True

    benign = "状态=true 路径=/tmp/not-a-secret"
    assert claude_review.redact_secrets(benign, env=fake_env) == benign, ("benign", benign)
    checks["不误伤 HAS_* 与 *_PATH 等非密钥环境变量"] = True

    long_stderr = ("x" * 290) + fake_api_key + " tail"
    truncated = claude_review.redact_secrets(long_stderr, env=fake_env).strip()[:300]
    assert "TESTSECRET" not in truncated and fake_api_key[:16] not in truncated, ("boundary", truncated)
    checks["长日志先整段脱敏再截断，密钥跨第 300 字符边界不漏前缀"] = True

    print("Claude 自动审查脱敏出口测试")
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
