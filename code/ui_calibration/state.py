"""保存当前截图尺寸和首次校准引导的状态。"""

import json
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from threading import RLock

import paths

from .health import CalibrationHealth
from .models import HUD_FIELDS, LOBBY_FIELDS, SUMMARY_FIELDS, XP_FIELDS, CalibrationValidationError, packs_rule_fingerprint
from .pack_calibrate import PACK_FIELD_LABELS
from .profile_store import ProfileStore, _atomic_write
from .resolver import (PAGE_FINGERPRINTS, count_inapplicable_profiles, detect_target_aspect, is_official_aspect,
                       matches_profile_aspect, official_regions_fail)

_LOCK = RLock()
_PAGES = {"summary": "战绩总结页", "pack": "开箱页", "lobby": "大厅", "xp": "经验值页", "hud": "对局界面",
          "pack_reward": "组合包奖励页"}
PACK_REQUIRED_FIELDS = ("pack_button",)
PACK_REWARD_REQUIRED_FIELDS = ("pack_reward_title", "pack_reward_grid", "pack_reward_currency", "pack_reward_item",
                               "pack_heirloom_label")
PACK_ANY_REWARD_FIELDS = {"pack_single_anchor", "pack_reward_grid", "pack_reward_title"}
_PAGE_EVIDENCE = {"summary": SUMMARY_FIELDS, "lobby": LOBBY_FIELDS, "xp": XP_FIELDS, "hud": HUD_FIELDS}


def pack_is_ready(pack) -> bool:
    """开箱区域启用后，仍须有已验证的选择页按钮才算就绪。"""
    return pack.active and all(name in pack.field_rois for name in PACK_REQUIRED_FIELDS)


def missing_pack_reward_labels(fields, *, has_batch_label):
    """列出未验证的批量奖励字段，单包神话文字框不能代用。"""
    return [PACK_FIELD_LABELS[name] for name in PACK_REWARD_REQUIRED_FIELDS
            if name not in fields or (name == "pack_heirloom_label" and not has_batch_label)]


def _path(state_path):
    return paths.DATA_DIR / "ui_calibration" / "state.json" if state_path is None else Path(state_path)


def _size(value):
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(type(part) is int and part > 0 for part in value)):
        return list(value)
    return None


def _clean(value):
    value = value if isinstance(value, dict) else {}
    state = {name: value.get(name) is True for name in ("onboarding_dismissed", "resolution_changed")}
    state.update({name: _size(value.get(name)) for name in ("last_screen_size", "previous_screen_size")})
    for name in ("last_event", "updated_at", "detected_aspect_label"):
        item = value.get(name)
        state[name] = item if isinstance(item, str) and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in item) else None
    ratio = value.get("detected_aspect")
    try:
        state["detected_aspect"] = float(ratio) if type(ratio) in (int, float) and isfinite(ratio) and ratio > 0 else None
    except OverflowError:
        state["detected_aspect"] = None
    supported = value.get("official_aspect_supported")
    state["official_aspect_supported"] = supported if type(supported) is bool else None
    ignored = value.get("ignored_profile_count")
    state["ignored_profile_count"] = ignored if type(ignored) is int and ignored >= 0 else 0
    return state


def load_state(state_path=None) -> dict:
    """读取状态，文件缺失、损坏或字段类型不符时使用默认值。"""
    try:
        return _clean(json.loads(_path(state_path).read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        return _clean(None)


def save_state(state, state_path=None) -> dict:
    """原子保存 UTF-8 状态并返回写入的内容。"""
    value = _clean(state)
    value["updated_at"] = datetime.now(timezone.utc).isoformat()
    with _LOCK:
        _atomic_write(_path(state_path), (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return value


def set_onboarding_dismissed(dismissed: bool, state_path=None) -> dict:
    with _LOCK:
        state = load_state(state_path)
        state["onboarding_dismissed"] = dismissed
        return save_state(state, state_path)


def _set_resolution(state, screen_size, has_summary, has_pack):
    size = _size(screen_size)
    if size is None:
        raise CalibrationValidationError("截图尺寸必须是两个正整数")
    old = state["last_screen_size"]
    changed = old is not None and size != old
    if changed:
        state["previous_screen_size"] = old
    state["last_screen_size"] = size
    both = has_summary and has_pack
    pending = state["resolution_changed"]
    state["resolution_changed"] = (changed or pending) and not both
    label = f"{size[0]}×{size[1]}"
    if changed:
        detail = "已切换到保存的校准区域" if both else "待重新校准"
        state["last_event"] = f"检测到分辨率变更为 {label}，{detail}"
    elif pending and both:
        state["last_event"] = f"{label} 的战绩总结页和开箱页校准已就绪"
    return label


def record_resolution_seen(screen_size, *, has_summary: bool, has_pack: bool, state_path=None,
                           aspect_detection=None) -> dict:
    with _LOCK:
        state = load_state(state_path)
        previous = state.copy()
        _set_resolution(state, screen_size, has_summary, has_pack)
        if aspect_detection is not None:
            ratio, label, supported, ignored = aspect_detection
            state.update(detected_aspect=ratio, detected_aspect_label=label, official_aspect_supported=supported,
                         ignored_profile_count=ignored)
        return save_state(state, state_path) if state != previous else state


def record_calibrated(page_type: str, screen_size, profile_id: str, *, has_summary: bool, has_pack: bool,
                      state_path=None, detail="") -> dict:
    with _LOCK:
        state = load_state(state_path)
        label = _set_resolution(state, screen_size, has_summary, has_pack)
        state["last_event"] = f"已保存 {label} {_PAGES[page_type]}校准（{profile_id}）{detail}"
        return save_state(state, state_path)


def calibration_needed(store, size, aspect) -> bool:
    """这种画面上官方区域读不出总结页（或者还没试过的非官方比例）：才需要校准，才提示玩家。"""
    return bool(size) and official_regions_fail(CalibrationHealth(store.root), "summary", tuple(size), aspect)


def build_calibration_status(store=None, state_path=None, *, screen_size=None, aspect=None) -> dict:
    """汇总可以启用的已验证区域，以及当前尺寸的引导状态。"""
    state = load_state(state_path)
    store = ProfileStore() if store is None else store
    current = tuple(screen_size or state["last_screen_size"] or ())
    effective_aspect = aspect if aspect is not None else state["detected_aspect"]
    unadapted = not is_official_aspect(effective_aspect)
    if effective_aspect is not None:
        _, label, supported = detect_target_aspect(current, runtime_aspect=effective_aspect)
        state.update(detected_aspect=effective_aspect, detected_aspect_label=label, official_aspect_supported=supported)
        if unadapted and (aspect is not None or current != tuple(state["last_screen_size"] or ())):
            state["ignored_profile_count"] = count_inapplicable_profiles(store, current, effective_aspect)
        elif not unadapted:
            state["ignored_profile_count"] = 0
    sizes = {name: set() for name in _PAGES}
    pack_any_reward_sizes = set()
    pack_single_ready = False
    pack_reward_missing = missing_pack_reward_labels((), has_batch_label=False)
    fingerprints = {}
    for profile in store.list_profiles():
        page = profile.page_type
        if not profile.verified or profile.source == "official" or page not in sizes:
            continue
        if page != "pack" and not matches_profile_aspect(profile, effective_aspect):
            continue
        verified = {name for name, item in profile.fields.items() if item.verified}
        if page in _PAGE_EVIDENCE and verified.isdisjoint(_PAGE_EVIDENCE[page]):
            continue
        key = (page, None if page == "pack" else profile.language)
        try:
            if key not in fingerprints:
                fingerprints[key] = (packs_rule_fingerprint() if page == "pack"
                                     else PAGE_FINGERPRINTS[page](profile.language))
        except (OSError, ValueError):
            continue
        if profile.official_fingerprint.lower() == fingerprints[key] or (page == "summary"
                                                                        and not profile.official_fingerprint):
            if page != "pack" or verified.issuperset(PACK_REQUIRED_FIELDS):
                sizes[page].add(profile.resolution)
            if page == "pack" and verified.intersection(PACK_ANY_REWARD_FIELDS):
                pack_any_reward_sizes.add(profile.resolution)
            if page == "pack":
                variants = profile.metadata.get("heirloom_labels")
                has_batch_label = not isinstance(variants, dict) or "batch" in variants
                missing = missing_pack_reward_labels(verified, has_batch_label=has_batch_label)
                if not missing:
                    sizes["pack_reward"].add(profile.resolution)
                if profile.resolution == current:
                    pack_single_ready |= "pack_single_anchor" in verified
                    if len(missing) < len(pack_reward_missing):
                        pack_reward_missing = missing
    ready = {f"{page}_ready": current in values for page, values in sizes.items()}
    # 官方区域读得出来（官方支持的比例平时都是）就不用校准，也不提示玩家
    needed = calibration_needed(store, current, effective_aspect)
    pending = [page for page in ("summary", "pack") if not ready[f"{page}_ready"]]
    core_ready = all(ready[f"{page}_ready"] for page in _PAGE_EVIDENCE)
    prompt_pack_after_match = needed and not ready["pack_ready"] and (ready["summary_ready"] or ready["hud_ready"] or core_ready)
    pending_core_types = [page for page in _PAGE_EVIDENCE if not ready[f"{page}_ready"]]
    needs_ranked_calibration = needed and unadapted and not core_ready
    pack_any_reward_ready = ready["pack_ready"] and current in pack_any_reward_sizes
    return {**state, **ready, "current_screen_size": list(current) or None,
            "both_ready": not pending, "all_ready": all(ready.values()), "pending_types": pending,
            "core_ready": core_ready, "pack_any_reward_ready": pack_any_reward_ready,
            "pack_single_ready": pack_single_ready, "pack_reward_missing": pack_reward_missing,
            "prompt_pack_after_match": prompt_pack_after_match,
            "needs_ranked_calibration": needs_ranked_calibration, "pending_core_types": pending_core_types,
            "full_ready": core_ready and pack_any_reward_ready,
            **{f"{page}_sizes": [list(size) for size in sorted(sizes[page])]
               for page in sizes},
            "calibration_needed": needed,
            "should_show_onboarding": needs_ranked_calibration or (
                needed and bool(pending) and not state["onboarding_dismissed"]),
            "resolution_changed": needed and state["resolution_changed"] and bool(pending)}
