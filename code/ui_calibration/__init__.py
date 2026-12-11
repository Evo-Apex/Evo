"""提供界面校准的数据模型、坐标换算、本地配置仓库和区域解析。"""

from .geometry import (
    bars_to_content_rect, base_to_image, browser_to_image_point, browser_to_image_rect, clamp_pixel_roi,
    content_rect_to_bars, image_to_base, image_to_browser_rect, image_to_normalized, normalized_to_image,
    roi_center_error, roi_edge_error, roi_iou,
)
from .models import (
    CALIBRATION_SOURCES, HUD_FIELDS, LOBBY_FIELDS, PACK_FIELDS, PAGE_TYPES, SCHEMA_VERSION, SUMMARY_FIELDS,
    SUPPORTED_PAGES, XP_FIELDS, CalibrationProfile,
    CalibrationValidationError, FieldCalibration, compute_config_fingerprint, packs_rule_fingerprint,
    validate_profile_id,
)
from .profile_store import ProfileStore
from .resolver import (
    ResolvedCalibration, ResolvedPage, RoiResolver, official_hud_boxes, official_hud_fingerprint,
    official_lobby_boxes, official_lobby_fingerprint, official_pack_boxes, official_summary_boxes,
    official_summary_fingerprint, official_xp_boxes, official_xp_fingerprint,
)
from .state import build_calibration_status, set_onboarding_dismissed

__all__ = [
    "CALIBRATION_SOURCES", "HUD_FIELDS", "LOBBY_FIELDS", "PACK_FIELDS", "PAGE_TYPES", "SCHEMA_VERSION",
    "SUMMARY_FIELDS", "SUPPORTED_PAGES", "XP_FIELDS",
    "CalibrationProfile", "CalibrationValidationError", "FieldCalibration", "ProfileStore", "ResolvedCalibration",
    "ResolvedPage", "RoiResolver", "bars_to_content_rect", "base_to_image", "build_calibration_status",
    "browser_to_image_point", "browser_to_image_rect", "clamp_pixel_roi", "compute_config_fingerprint",
    "content_rect_to_bars", "image_to_base", "image_to_browser_rect", "image_to_normalized", "normalized_to_image",
    "official_hud_boxes", "official_hud_fingerprint", "official_lobby_boxes", "official_lobby_fingerprint",
    "official_pack_boxes", "official_summary_boxes", "official_summary_fingerprint", "official_xp_boxes",
    "official_xp_fingerprint", "packs_rule_fingerprint", "roi_center_error",
    "roi_edge_error", "roi_iou", "set_onboarding_dismissed", "validate_profile_id",
]
