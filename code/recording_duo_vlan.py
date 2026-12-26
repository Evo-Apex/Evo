"""虚拟局域网单端口 HTTPS/TLS 指纹固定双视角直连复盘门面

只在用户主动点击并勾选隐私提示后启动单个临时端口 使用 EC P-256 自签名证书与
TLSv1.2+ 加密 访客在发送任何 HTTP 请求或口令前必须完成 SHA-256 证书指纹比对
访客端播放房主视角全程走受控流式代理 不向访客磁盘写入房主视频字节
"""

from __future__ import annotations

from recording_duo_vlan_guest import GuestSession, VlanManager
from recording_duo_vlan_host import HostSession, prepare_vlan_clip
from recording_duo_vlan_net import (
    DIAGNOSTIC_MESSAGES,
    HEARTBEAT_INTERVAL,
    INVITE_PREFIX,
    INVITE_VERSION,
    LEASE_SECONDS,
    MAX_AUTH_FAILURES,
    MAX_CONCURRENT_REQUESTS,
    MAX_GUEST_UPLOAD_BYTES,
    MAX_HTTP_HEADER_BYTES,
    MAX_JSON_BYTES,
    STREAM_CHUNK_SIZE,
    TTL,
    VALID_RATES,
    VALID_SYNC_ACTIONS,
    VlanError,
    _parse_byte_range,
    _read_http_response_head,
    format_invite,
    parse_invite,
    sanitize_vlan_meta,
    validate_sync_fields,
    vlan_interfaces,
)

__all__ = [
    "DIAGNOSTIC_MESSAGES",
    "GuestSession",
    "HEARTBEAT_INTERVAL",
    "HostSession",
    "INVITE_PREFIX",
    "INVITE_VERSION",
    "LEASE_SECONDS",
    "MAX_AUTH_FAILURES",
    "MAX_CONCURRENT_REQUESTS",
    "MAX_GUEST_UPLOAD_BYTES",
    "MAX_HTTP_HEADER_BYTES",
    "MAX_JSON_BYTES",
    "STREAM_CHUNK_SIZE",
    "TTL",
    "VALID_RATES",
    "VALID_SYNC_ACTIONS",
    "VlanError",
    "VlanManager",
    "_parse_byte_range",
    "_read_http_response_head",
    "format_invite",
    "parse_invite",
    "prepare_vlan_clip",
    "sanitize_vlan_meta",
    "validate_sync_fields",
    "vlan_interfaces",
]
