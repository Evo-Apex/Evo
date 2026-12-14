"""定义界面校准配置的第一版数据结构和校验规则。"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from dataclasses import MISSING, dataclass, field, fields
from datetime import datetime
from functools import lru_cache

import paths

from .teammates_roi import TEAMMATE_FIELD_NAMES

SCHEMA_VERSION = 1
PAGE_TYPES = ("summary", "pack", "lobby", "xp", "hud", "custom")
SUPPORTED_PAGES = PAGE_TYPES
CALIBRATION_SOURCES = ("manual", "auto", "assisted", "official")
SUMMARY_FIELDS = ("placement", "squad_kills", "kda", "damage", "survival_time", "revives", "respawns",
                  "banner", "player_name", "screen_summary")
LOBBY_FIELDS = ("lobby_screen", "lobby_panel", "lobby_emblem", "lobby_name")
XP_FIELDS = ("xp_screen", "rp_shown", "progress", "next_rank", "combat_total", "bonus_total",
             "placement_total", "kills", "assists", "placement", "entry_fee")
HUD_FIELDS = ("hud_own_legend", "hud_own_name", "hud_knocked_border", "hud_knocked_name", "hud_spectate",
              "hud_mate1_face", "hud_mate1_name", "hud_mate2_face", "hud_mate2_name", "hud_top_right",
              "hud_squads_left", "hud_kp_row", "hud_damage", "hud_rp_delta")
PACK_FIELDS = ("pack_title", "pack_button", "pack_type", "pack_single_anchor", "pack_reward_title",
               "pack_reward_grid", "pack_reward_currency", "pack_reward_item", "pack_heirloom_label")
SUMMARY_EDITABLE_FIELDS = (*SUMMARY_FIELDS, *TEAMMATE_FIELD_NAMES)
PAGE_FIELDS = {"summary": SUMMARY_EDITABLE_FIELDS, "pack": PACK_FIELDS, "lobby": LOBBY_FIELDS,
               "xp": XP_FIELDS, "hud": HUD_FIELDS, "custom": SUMMARY_FIELDS}
KNOWN_FIELD_NAMES = frozenset((*SUMMARY_EDITABLE_FIELDS, *PACK_FIELDS, *LOBBY_FIELDS, *XP_FIELDS, *HUD_FIELDS))
METADATA_MAX_DEPTH = 8
METADATA_MAX_BYTES = 16 * 1024

_PROFILE_ID = re.compile(r"[A-Za-z0-9_.-]+")
_DEVICE_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]*")
_FINGERPRINT = re.compile(r"[a-fA-F0-9]{64}")


class CalibrationValidationError(ValueError):
    """校准配置不符合当前版本的格式。"""


def validate_profile_id(value: str) -> str:
    """校验可作为本地配置文件名的标识符。"""
    if (type(value) is not str or not _PROFILE_ID.fullmatch(value) or value in (".", "..")
            or _DEVICE_NAME.fullmatch(value.split(".", 1)[0])):
        raise CalibrationValidationError("profile_id 必须是安全的文件标识符")
    return value


def _members(data, cls):
    definitions = fields(cls)
    if type(data) is not dict or data.keys() - {member.name for member in definitions}:
        raise CalibrationValidationError(f"{cls.__name__} 必须是对象且只含已定义的键")
    for member in definitions:
        if member.default is MISSING and member.default_factory is MISSING and member.name not in data:
            raise CalibrationValidationError(f"缺少 {member.name}")
    return data


def _string(value, name, *, allow_empty=False):
    if type(value) is not str or (not allow_empty and not value.strip()):
        raise CalibrationValidationError(f"{name} 必须是有效字符串")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CalibrationValidationError(f"{name} 含有无效的 Unicode 字符") from exc
    return value


def _choice(value, name, choices):
    if type(value) is not str or value not in choices:
        raise CalibrationValidationError(f"{name} 必须是已支持的值")


def _boolean(value, name):
    if type(value) is not bool:
        raise CalibrationValidationError(f"{name} 必须是布尔值")


def _number(value, name):
    if type(value) in (int, float):
        try:
            number = float(value)
        except OverflowError:
            pass
        else:
            if math.isfinite(number):
                return number
    raise CalibrationValidationError(f"{name} 必须是有限数值")


def _sequence(value, size, name):
    if type(value) not in (list, tuple) or len(value) != size:
        raise CalibrationValidationError(f"{name} 必须包含 {size} 个值")
    return value


def _numbers(value, size, name):
    return tuple(_number(item, name) for item in _sequence(value, size, name))


def _integers(value, size, name):
    items = _sequence(value, size, name)
    if any(type(item) is not int for item in items):
        raise CalibrationValidationError(f"{name} 必须由整数构成")
    return tuple(items)


def _resolution(value):
    width, height = _integers(value, 2, "resolution")
    if width <= 0 or height <= 0:
        raise CalibrationValidationError("resolution 的宽高必须大于零")
    return width, height


def _content_rect(value, resolution):
    x, y, w, h = _integers(value, 4, "content_rect")
    width, height = resolution
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise CalibrationValidationError("content_rect 必须是截图内的正面积矩形")
    return x, y, w, h


def _timestamp(value, name):
    _string(value, name)
    try:
        if value[10:11] == "T":
            datetime.fromisoformat(value)
            return
    except ValueError:
        pass
    raise CalibrationValidationError(f"{name} 必须是 ISO-8601 日期时间")


def _metadata_values(value, depth):
    if depth > METADATA_MAX_DEPTH:
        raise CalibrationValidationError("metadata 的嵌套层数超出限制")
    if type(value) is dict:
        for key, item in value.items():
            _string(key, "metadata 的键", allow_empty=True)
            _metadata_values(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _metadata_values(item, depth + 1)
    elif type(value) is str:
        _string(value, "metadata 的值", allow_empty=True)
    elif type(value) is float:
        _number(value, "metadata 的值")
    elif value is not None and type(value) not in (int, bool):
        raise CalibrationValidationError("metadata 只允许 JSON 对象、数组和标量")


def _json_text(data, *, sort_keys=False):
    try:
        return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=sort_keys, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise CalibrationValidationError("数据无法编码为 JSON") from exc


def _metadata(value):
    if type(value) is not dict:
        raise CalibrationValidationError("metadata 必须是对象")
    _metadata_values(value, 0)
    if len(_json_text(value).encode("utf-8")) > METADATA_MAX_BYTES:
        raise CalibrationValidationError("metadata 超出体积限制")
    return deepcopy(value)


def compute_config_fingerprint(cfg: dict) -> str:
    """按键排序并用紧凑 UTF-8 JSON 计算官方配置的 SHA-256 指纹。"""
    if type(cfg) is not dict:
        raise CalibrationValidationError("官方配置必须是对象")
    try:
        encoded = _json_text(cfg, sort_keys=True).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CalibrationValidationError("官方配置含有无效的 Unicode 字符") from exc
    return hashlib.sha256(encoded).hexdigest()


@lru_cache(maxsize=1)
def _pack_file_digest(path, mtime_ns, size):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def packs_rule_fingerprint() -> str:
    """返回开箱规则文件的 SHA-256，文件更新时重新读取。"""
    path = paths.CONFIG_DIR / "packs.json"
    info = path.stat()
    return _pack_file_digest(path, info.st_mtime_ns, info.st_size)


@dataclass
class FieldCalibration:
    """一项识别区域的坐标和校准来源。"""

    field: str
    normalized_roi: tuple[float, float, float, float]
    base_roi: tuple[float, float, float, float]
    anchor: str | None = None
    anchor_offset: tuple[float, float] | tuple[float, float, float, float] | None = None
    source: str = "manual"
    verified: bool = False
    user_confirmed: bool = False
    confidence: float | None = None

    @classmethod
    def from_dict(cls, data: dict) -> FieldCalibration:
        """读取并校验一项识别区域。"""
        value = cls(**_members(data, cls))
        if type(value.field) is not str or not _FIELD_NAME.fullmatch(value.field):
            raise CalibrationValidationError("field 必须是有效的识别字段名")
        value.normalized_roi = _numbers(value.normalized_roi, 4, "normalized_roi")
        nx, ny, nw, nh = value.normalized_roi
        if not (0 <= nx < 1 and 0 <= ny < 1 and nw > 0 and nh > 0
                and nx + nw <= 1 + 1e-6 and ny + nh <= 1 + 1e-6):
            raise CalibrationValidationError("normalized_roi 必须是整张截图内的正面积矩形")
        value.base_roi = _numbers(value.base_roi, 4, "base_roi")
        if value.base_roi[2] <= 0 or value.base_roi[3] <= 0:
            raise CalibrationValidationError("base_roi 的宽高必须大于零")
        if value.anchor is not None:
            _string(value.anchor, "anchor")
        if value.anchor_offset is not None:
            offset = value.anchor_offset
            if type(offset) not in (list, tuple) or len(offset) not in (2, 4):
                raise CalibrationValidationError("anchor_offset 必须包含 2 或 4 个值")
            value.anchor_offset = _numbers(offset, len(offset), "anchor_offset")
        _choice(value.source, "source", CALIBRATION_SOURCES)
        _boolean(value.verified, "verified")
        _boolean(value.user_confirmed, "user_confirmed")
        if value.confidence is not None:
            value.confidence = _number(value.confidence, "confidence")
            if not 0 <= value.confidence <= 1:
                raise CalibrationValidationError("confidence 必须在 0 到 1 之间")
        return value

    def _json_data(self):
        data = {**vars(self), "normalized_roi": list(self.normalized_roi), "base_roi": list(self.base_roi)}
        if self.anchor_offset is not None:
            data["anchor_offset"] = list(self.anchor_offset)
        return data

    def to_dict(self) -> dict:
        """校验并导出可写入 JSON 的字段数据。"""
        return self.from_dict(vars(self))._json_data()


@dataclass
class CalibrationProfile:
    """一张游戏画面在指定语言、布局和分辨率下的校准配置。"""

    profile_id: str
    resolution: tuple[int, int]
    content_rect: tuple[int, int, int, int]
    fields: dict[str, FieldCalibration]
    created_at: str
    updated_at: str
    schema_version: int = SCHEMA_VERSION
    page_type: str = "summary"
    layout_type: str = "custom"
    language: str = "zh-CN"
    # 非官方比例的本机战绩区域需明确记录比例，旧配置的空值仍可用于官方比例。
    game_aspect: float | None = None
    official_fingerprint: str = ""
    source: str = "manual"
    verified: bool = False
    metadata: dict[str, object] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> CalibrationProfile:
        """读取并校验完整的校准配置。"""
        value = cls(**_members(data, cls))
        if type(value.schema_version) is not int or value.schema_version != SCHEMA_VERSION:
            raise CalibrationValidationError("不支持的校准配置版本")
        validate_profile_id(value.profile_id)
        _choice(value.page_type, "page_type", SUPPORTED_PAGES)
        _string(value.layout_type, "layout_type")
        _string(value.language, "language")
        value.resolution = _resolution(value.resolution)
        value.content_rect = _content_rect(value.content_rect, value.resolution)
        if value.game_aspect is not None:
            value.game_aspect = _number(value.game_aspect, "game_aspect")
            if value.game_aspect <= 0:
                raise CalibrationValidationError("game_aspect 必须大于零")
        fingerprint = _string(value.official_fingerprint, "official_fingerprint", allow_empty=True)
        if fingerprint and not _FINGERPRINT.fullmatch(fingerprint):
            raise CalibrationValidationError("official_fingerprint 必须是 SHA-256 十六进制指纹")
        _choice(value.source, "source", CALIBRATION_SOURCES)
        _boolean(value.verified, "verified")
        if type(value.fields) is not dict:
            raise CalibrationValidationError("fields 必须是对象")
        parsed = {}
        allowed = PAGE_FIELDS[value.page_type]
        for name, entry in value.fields.items():
            calibrated = FieldCalibration.from_dict(entry)
            if type(name) is not str or name != calibrated.field:
                raise CalibrationValidationError("fields 的键必须与 field 一致")
            if value.page_type in ("summary", "custom") and name not in allowed and not (
                    name == "custom" or name.startswith("custom_")):
                raise CalibrationValidationError("含有未定义的校准字段")
            if value.page_type == "pack" and name not in allowed:
                raise CalibrationValidationError("含有未定义的开箱校准字段")
            parsed[name] = calibrated
        value.fields = parsed
        _timestamp(value.created_at, "created_at")
        _timestamp(value.updated_at, "updated_at")
        value.metadata = _metadata(value.metadata)
        return value

    def to_dict(self) -> dict:
        """重新校验当前配置并导出独立的 JSON 数据。"""
        if type(self.fields) is not dict or any(not isinstance(item, FieldCalibration) for item in self.fields.values()):
            raise CalibrationValidationError("fields 必须是由 FieldCalibration 构成的字典")
        value = self.from_dict({**vars(self), "fields": {name: vars(item) for name, item in self.fields.items()}})
        return {**vars(value), "resolution": list(value.resolution), "content_rect": list(value.content_rect),
                "fields": {name: item._json_data() for name, item in value.fields.items()}}
