"""虚拟局域网直连公共网络工具 邀请码编解码 元数据白名单校验与 TLS 辅助"""

from __future__ import annotations

import ipaddress
import json
import logging
import math
import re
import socket
import ssl
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import recording_share_pack

log = logging.getLogger("evo")

INVITE_PREFIX = "evo-duo-lan"
INVITE_VERSION = "1"
TTL = 900.0
MAX_TTL = 3600.0
LEASE_SECONDS = 15.0
HEARTBEAT_INTERVAL = 4.0
MAX_AUTH_FAILURES = 5
MAX_PART_BYTES = 4 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_HTTP_HEADER_BYTES = 64 * 1024
MAX_CONCURRENT_REQUESTS = 8
SLOT_ACQUIRE_TIMEOUT = 5.0
KEEPALIVE_TIMEOUT = 15.0
VALID_SYNC_ACTIONS = ("play", "pause", "seek", "rate", "leave")
VALID_RATES = (0.5, 1.0, 1.5, 2.0)

DIAGNOSTIC_MESSAGES = {
    "no_interface": "没有找到可用的虚拟局域网或局域网 IPv4 地址，请先连接 Tailscale / EasyTier / ZeroTier / 蒲公英或同一 Wi-Fi 后重试。",
    "timeout": "连接超时，请检查双方是否在同一虚拟局域网，或让房主放行 Evo 的防火墙入站提示。",
    "refused": "对方端口未响应或已关闭，请确认房主仍在等待连接并重新复制邀请码。",
    "fingerprint_mismatch": "对方证书指纹与邀请码不一致，可能连接到了错误设备，已立即断开。请核对邀请码后重试。",
    "unauthorized": "口令校验失败，请确认邀请码完整未截断。",
    "locked": "连续多次口令错误，房间已自动锁定并关闭。如需继续请让房主重新创建房间。",
    "denied": "房主已拒绝本次连接请求。",
    "expired": "直连房间已到期并自动关闭，如需继续请重新创建。",
    "closed": "直连会话已关闭。",
    "busy": "连接请求繁忙，请稍候重试。",
    "paused": "当前已暂停传输，仅可播放已缓冲分段。",
    "invalid_invite": "邀请码格式无效或包含不允许的地址，请让房主重新复制完整邀请码。",
    "invalid_clip": "录像片段不符合直连复盘要求（需要 30 秒至 5 分钟的本机 MP4）。",
    "preview_required": "请先预览并确认本端准备发送的片段与隐私范围后再发送。",
    "not_ready": "双方片段尚未全部确认就绪，暂时无法同步或播放。",
}

_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")
_RADMIN_NET = ipaddress.IPv4Network("26.0.0.0/8")
_RFC1918_NETS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)
_PRIVATE_ALLOWED_NETS = (_CGNAT_NET, *_RFC1918_NETS)
_INVITE_ALLOWED_NETS = (*_PRIVATE_ALLOWED_NETS, _RADMIN_NET)

_PROXY_EXCLUDE_RE = re.compile(r"clash|mihomo|sing-box|v2ray|xray|nekobox", re.I)
_P2P_KEYWORDS = (
    (re.compile(r"easytier", re.I), "EasyTier / 虚拟网卡"),
    (re.compile(r"zerotier", re.I), "ZeroTier / 虚拟网卡"),
    (re.compile(r"oray|pgy|蒲公英", re.I), "蒲公英 / 虚拟网卡"),
)
_TAILSCALE_RE = re.compile(r"tailscale", re.I)
_UU_RE = re.compile(r"(?:^|[^a-z])uu", re.I)
_GENERIC_VPN_RE = re.compile(r"wireguard|wintun|tap|tun|vpn", re.I)

_FP_RE = re.compile(r"^[0-9a-f]{64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")

_ALLOWED_ROOT_KEYS = frozenset({
    "format", "schema_version", "min_evo_version", "started", "first_frame",
    "audio", "size", "clip_range", "match", "events",
})
_ALLOWED_AUDIO_KEYS = frozenset({"tracks"})
_ALLOWED_MATCH_KEYS = frozenset(recording_share_pack.WHITELIST_MATCH_KEYS)
_ALLOWED_EVENT_KEYS = frozenset({"t", "kind"})
_FORBIDDEN_META_TOKENS = tuple(dict.fromkeys((*recording_share_pack.FORBIDDEN_JSON_TOKENS, ":/")))
_META_REJECT_MSG = "元数据包含未授权字段，已拒绝。"


class VlanError(Exception):
    """虚拟局域网直连错误 附带稳定错误码与可直接展示的中文提示"""

    def __init__(self, message: str | None = None, *, code: str = "closed"):
        text = message or DIAGNOSTIC_MESSAGES.get(code) or DIAGNOSTIC_MESSAGES["closed"]
        super().__init__(text)
        self.code = str(code)
        self.message = str(text)


def _is_finite_number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _rfc1918_container(ip: ipaddress.IPv4Address) -> ipaddress.IPv4Network | None:
    for net in _RFC1918_NETS:
        if ip in net:
            return net
    return None


def _default_route_ip() -> str:
    """复用零发包 UDP 选路探测获取系统默认出口 IPv4 地址"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return ""


def _safe_name(raw, default="队友") -> str:
    text = _CTRL_RE.sub("", str(raw or "")).strip()
    return text[:24] if text else default


def _default_sync() -> dict:
    import time

    return {
        "seq": 0, "action": "pause", "playing": False, "pos": 0.0, "rate": 1.0,
        "offset": 0.0, "start": None, "length": None, "updated_at": time.time(), "by": "host",
    }


def validate_sync_fields(*, pos=None, rate=None, offset=None, start=None, length=None) -> None:
    """校验同步播放参数 供房主与访客两端复用"""
    if pos is not None and (not _is_finite_number(pos) or float(pos) < 0.0):
        raise VlanError("播放位置无效。", code="invalid_clip")
    if rate is not None and (not _is_finite_number(rate) or float(rate) not in VALID_RATES):
        raise VlanError("播放倍速无效。", code="invalid_clip")
    if offset is not None and not _is_finite_number(offset):
        raise VlanError("同步偏移无效。", code="invalid_clip")
    if start is not None and (not _is_finite_number(start) or not (0.0 <= float(start) <= 86400.0)):
        raise VlanError("同步起点无效。", code="invalid_clip")
    if length is not None and (
        not _is_finite_number(length)
        or not (recording_share_pack.MIN_CLIP_SECONDS <= float(length) <= recording_share_pack.MAX_CLIP_SECONDS)
    ):
        raise VlanError("同步时长需在 30 秒至 5 分钟之间。", code="invalid_clip")


def _validate_bind_ip(raw_ip: str, *, allow_loopback: bool = False) -> ipaddress.IPv4Address:
    try:
        ip = ipaddress.IPv4Address(str(raw_ip).strip())
    except ipaddress.AddressValueError:
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite") from None
    if ip.is_unspecified or ip.is_link_local or ip.is_multicast or ip.is_reserved:
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    if ip.is_loopback:
        if allow_loopback:
            return ip
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    if not any(ip in net for net in _INVITE_ALLOWED_NETS):
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    return ip


def allowed_networks_for_ip(raw_ip: str, *, allow_loopback: bool = False) -> tuple[ipaddress.IPv4Network, ...]:
    """根据监听地址返回允许的来源网段 非 Radmin 私网允许跨子网路由并隔离 Radmin 与公网"""
    ip = _validate_bind_ip(raw_ip, allow_loopback=allow_loopback)
    if ip.is_loopback:
        return (ipaddress.IPv4Network("127.0.0.0/8"),)
    if ip in _RADMIN_NET:
        return (_RADMIN_NET,)
    return _PRIVATE_ALLOWED_NETS


def normalize_allowed_networks(allowed, ip: str, *, allow_loopback: bool = False) -> tuple[ipaddress.IPv4Network, ...]:
    """将单网段或网段列表规范为不可变网段元组"""
    if allowed is None:
        return allowed_networks_for_ip(ip, allow_loopback=allow_loopback)
    if isinstance(allowed, (str, ipaddress.IPv4Network)):
        net_obj = allowed if isinstance(allowed, ipaddress.IPv4Network) else ipaddress.IPv4Network(str(allowed), strict=False)
        return (net_obj,)
    out = tuple(
        item if isinstance(item, ipaddress.IPv4Network) else ipaddress.IPv4Network(str(item), strict=False)
        for item in allowed
    )
    return out or allowed_networks_for_ip(ip, allow_loopback=allow_loopback)


def vlan_interfaces() -> list[dict]:
    """按五级优先级枚举可用虚拟局域网与局域网 IPv4 网卡 过滤代理存根与公网"""
    import psutil

    active = psutil.net_if_stats()
    default_ip = _default_route_ip()
    by_ip: dict[str, dict] = {}
    private_nets_str = [str(n) for n in _PRIVATE_ALLOWED_NETS]

    for ifname, entries in psutil.net_if_addrs().items():
        stats = active.get(ifname)
        if stats is None or not stats.isup:
            continue
        if _PROXY_EXCLUDE_RE.search(ifname or ""):
            continue
        low_name = (ifname or "").lower()
        for entry in entries:
            if entry.family != socket.AF_INET or not entry.netmask or not entry.address:
                continue
            try:
                iface = ipaddress.IPv4Interface((entry.address, entry.netmask))
            except (ipaddress.AddressValueError, ipaddress.NetmaskValueError):
                continue
            ip = iface.ip
            if ip.is_loopback or ip.is_unspecified or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                continue
            in_cgnat = ip in _CGNAT_NET
            rfc_net = _rfc1918_container(ip)
            is_stub = iface.network.prefixlen in (30, 31)
            item = None

            if ip in _RADMIN_NET and "radmin" in low_name:
                item = {
                    "ip": str(ip), "ifname": ifname, "label": "Radmin VPN（公共房请防同网设备）",
                    "kind": "radmin", "risk_note": True, "network": str(_RADMIN_NET),
                    "allowed_networks": [str(_RADMIN_NET)], "priority": 4,
                }
            elif in_cgnat or rfc_net is not None:
                p2p_label = None
                if in_cgnat and _TAILSCALE_RE.search(ifname or ""):
                    p2p_label = "Tailscale / 虚拟局域网"
                else:
                    for pat, lbl in _P2P_KEYWORDS:
                        if pat.search(ifname or ""):
                            p2p_label = lbl
                            break
                if p2p_label is not None:
                    item = {
                        "ip": str(ip), "ifname": ifname, "label": p2p_label,
                        "kind": "cgnat" if in_cgnat else "virtual", "risk_note": False,
                        "network": str(_CGNAT_NET if in_cgnat else iface.network),
                        "allowed_networks": list(private_nets_str), "priority": 0,
                    }
                elif _UU_RE.search(ifname or ""):
                    if is_stub:
                        continue
                    item = {
                        "ip": str(ip), "ifname": ifname,
                        "label": "UU 加速器（需开启 UU 通用局域网组网，普通游戏加速不互通）",
                        "kind": "virtual", "risk_note": False,
                        "network": str(_CGNAT_NET if in_cgnat else (rfc_net if iface.network.prefixlen == 32 else iface.network)),
                        "allowed_networks": list(private_nets_str), "priority": 3,
                    }
                elif _GENERIC_VPN_RE.search(ifname or ""):
                    if is_stub:
                        continue
                    item = {
                        "ip": str(ip), "ifname": ifname, "label": "虚拟网卡 / 隧道",
                        "kind": "virtual", "risk_note": False,
                        "network": str(_CGNAT_NET if in_cgnat else (rfc_net if iface.network.prefixlen == 32 else iface.network)),
                        "allowed_networks": list(private_nets_str), "priority": 3,
                    }
                elif in_cgnat:
                    if is_stub:
                        continue
                    item = {
                        "ip": str(ip), "ifname": ifname, "label": "虚拟局域网 (100.64/10)",
                        "kind": "cgnat", "risk_note": False, "network": str(_CGNAT_NET),
                        "allowed_networks": list(private_nets_str), "priority": 2,
                    }
                else:
                    is_default = bool(default_ip and str(ip) == default_ip)
                    item = {
                        "ip": str(ip), "ifname": ifname,
                        "label": "局域网（默认出口）" if is_default else "局域网",
                        "kind": "lan", "risk_note": False, "network": str(iface.network),
                        "allowed_networks": list(private_nets_str), "priority": 1 if is_default else 2,
                    }

            if item is None:
                continue
            existing = by_ip.get(item["ip"])
            if existing is None or (item["priority"], item["ifname"].lower()) < (
                existing["priority"], existing["ifname"].lower()
            ):
                by_ip[item["ip"]] = item
    return sorted(by_ip.values(), key=lambda x: (x["priority"], x["ifname"].lower(), x["ip"]))


def format_invite(ip: str, port: int, fingerprint: str, token: str) -> str:
    """生成带版本号 端口 证书 SHA-256 指纹与随机会话口令的邀请码"""
    ip_obj = ipaddress.IPv4Address(str(ip).strip())
    port_i = int(port)
    fp = str(fingerprint or "").strip().lower()
    tok = str(token or "").strip()
    if not (1 <= port_i <= 65535) or not _FP_RE.fullmatch(fp) or not _TOKEN_RE.fullmatch(tok):
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    return f"{INVITE_PREFIX}:{INVITE_VERSION}:{ip_obj}:{port_i}:{fp}:{tok}"


def parse_invite(code: str, *, allow_loopback: bool = False) -> dict:
    """严格解析并校验直连邀请码"""
    parts = str(code or "").strip().split(":")
    if len(parts) != 6 or parts[0] != INVITE_PREFIX or parts[1] != INVITE_VERSION:
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    ip_obj = _validate_bind_ip(parts[2], allow_loopback=allow_loopback)
    port_raw = parts[3]
    if not (port_raw.isascii() and port_raw.isdigit()):
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    port = int(port_raw)
    if not (1 <= port <= 65535) or not _FP_RE.fullmatch(parts[4]) or not _TOKEN_RE.fullmatch(parts[5]):
        raise VlanError(DIAGNOSTIC_MESSAGES["invalid_invite"], code="invalid_invite")
    return {"version": INVITE_VERSION, "ip": str(ip_obj), "port": port, "fingerprint": parts[4], "token": parts[5]}


def _reject_meta() -> VlanError:
    return VlanError(_META_REJECT_MSG, code="invalid_clip")


def sanitize_vlan_meta(meta) -> dict:
    """按严格白名单校验并重建直连元数据 拒绝任何未知键或敏感词"""
    if not isinstance(meta, dict) or not set(meta.keys()).issubset(_ALLOWED_ROOT_KEYS):
        raise _reject_meta()
    try:
        serialized = json.dumps(meta, ensure_ascii=False).lower()
    except (TypeError, ValueError):
        raise _reject_meta() from None
    if any(token in serialized for token in _FORBIDDEN_META_TOKENS):
        raise _reject_meta()

    out: dict = {}
    if "format" in meta:
        if meta["format"] != recording_share_pack.PACK_FORMAT:
            raise _reject_meta()
        out["format"] = recording_share_pack.PACK_FORMAT
    if "schema_version" in meta:
        ver = meta["schema_version"]
        if isinstance(ver, bool) or not isinstance(ver, int) or not (1 <= ver <= recording_share_pack.SUPPORTED_SCHEMA_VERSION):
            raise _reject_meta()
        out["schema_version"] = ver
    if "min_evo_version" in meta:
        min_ver = meta["min_evo_version"]
        if not isinstance(min_ver, str) or not min_ver.strip() or len(min_ver.strip()) > 32:
            raise _reject_meta()
        out["min_evo_version"] = min_ver.strip()
    if "started" in meta and meta["started"] is not None:
        raw_started = meta["started"]
        if not isinstance(raw_started, str) or not raw_started.strip():
            raise _reject_meta()
        try:
            dt = datetime.fromisoformat(raw_started)
            if dt.tzinfo is None:
                # 补齐无时区开录时间的本机时区偏移 保障跨时区直连初始对齐准确
                dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
                raw_started = dt.isoformat()
            dt.timestamp()
        except (TypeError, ValueError, OverflowError, OSError):
            raise _reject_meta() from None
        out["started"] = raw_started
    if "first_frame" in meta:
        raw_first = meta["first_frame"]
        if not _is_finite_number(raw_first) or not (0.0 <= float(raw_first) < 86400.0):
            raise _reject_meta()
        out["first_frame"] = round(float(raw_first), 6)
    if "audio" in meta:
        audio = meta["audio"]
        if (
            not isinstance(audio, dict)
            or not set(audio.keys()).issubset(_ALLOWED_AUDIO_KEYS)
            or audio.get("tracks") not in recording_share_pack.VALID_AUDIO_TRACKS
        ):
            raise _reject_meta()
        out["audio"] = {"tracks": list(audio["tracks"])}
    if "size" in meta:
        size = meta["size"]
        if (
            not isinstance(size, (list, tuple)) or len(size) != 2
            or isinstance(size[0], bool) or isinstance(size[1], bool)
            or not isinstance(size[0], int) or not isinstance(size[1], int)
            or size[0] <= 0 or size[1] <= 0
        ):
            raise _reject_meta()
        out["size"] = [int(size[0]), int(size[1])]
    if "clip_range" in meta:
        cr = meta["clip_range"]
        if cr is None:
            out["clip_range"] = None
        elif (
            isinstance(cr, (list, tuple)) and len(cr) == 2
            and _is_finite_number(cr[0]) and _is_finite_number(cr[1])
            and float(cr[1]) > float(cr[0]) >= 0.0
        ):
            out["clip_range"] = [round(float(cr[0]), 3), round(float(cr[1]), 3)]
        else:
            raise _reject_meta()
    if "match" in meta:
        match = meta["match"]
        if not isinstance(match, dict) or not set(match.keys()).issubset(_ALLOWED_MATCH_KEYS):
            raise _reject_meta()
        clean_match = {}
        for key in recording_share_pack.WHITELIST_MATCH_KEYS:
            if key not in match:
                continue
            val = match[key]
            if not isinstance(val, str):
                raise _reject_meta()
            text = val.strip()
            if not text or len(text) > 64 or ":\\" in text or ":/" in text:
                raise _reject_meta()
            clean_match[key] = text
        out["match"] = clean_match
    if "events" in meta:
        events = meta["events"]
        if not isinstance(events, list) or len(events) > recording_share_pack.MAX_EVENTS:
            raise _reject_meta()
        clean_events = []
        for item in events:
            if (
                not isinstance(item, dict) or set(item.keys()) != _ALLOWED_EVENT_KEYS
                or item.get("kind") not in recording_share_pack.ALLOWED_EVENT_KINDS
                or not _is_finite_number(item.get("t")) or float(item["t"]) < 0.0
            ):
                raise _reject_meta()
            clean_events.append({"t": round(float(item["t"]), 3), "kind": str(item["kind"])})
        out["events"] = clean_events
    return out


def _make_tls_context_and_fingerprint(ip: str) -> tuple[ssl.SSLContext, str]:
    """生成 EC P-256 TLSv1.2+ 自签名证书 有效期覆盖 60 分钟硬上限"""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Evo Duo VLAN")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=70))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address(ip))]), False)
        .sign(key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(prefix="evo-duo-vlan-cert-") as folder:
        cert_path, key_path = Path(folder) / "cert.pem", Path(folder) / "key.pem"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
        context.load_cert_chain(cert_path, key_path)
    return context, cert.fingerprint(hashes.SHA256()).hex()


def _read_http_response_head(sock) -> tuple[int, dict[str, str], bytes]:
    """从原始 TLS 套接字读取 HTTP 响应状态行和响应头 返回 status headers leftover"""
    buf = bytearray()
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_HTTP_HEADER_BYTES:
            raise VlanError("对方响应头过大，已断开连接。", code="refused")
    sep = buf.find(b"\r\n\r\n")
    if sep == -1:
        raise VlanError(DIAGNOSTIC_MESSAGES["refused"], code="refused")
    lines = bytes(buf[:sep]).decode("latin-1").split("\r\n")
    if not lines:
        raise VlanError(DIAGNOSTIC_MESSAGES["refused"], code="refused")
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise VlanError(DIAGNOSTIC_MESSAGES["refused"], code="refused")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return int(parts[1]), headers, bytes(buf[sep + 4:])


def _safe_shutdown_close(sock) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def _run_cleanup_safely(cb: Callable[[], None] | None) -> None:
    if cb is None:
        return
    try:
        cb()
    except Exception as exc:  # noqa: BLE001 清理异常记日志不阻断关闭流程
        log.warning("清理直连资源失败：%s", exc)
