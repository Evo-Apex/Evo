"""按需加载组合包按钮特征，在文字无法归类时提供轻量图标兜底。"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import cv2
import numpy as np

import pack_storage
from paths import CONFIG_DIR

FEATURE_VERSION = 2
FEATURE_KIND = "hybrid_hog_fourier"
VECTOR_DIM = 256
_ENTRY_KEYS = {"visual_id", "pixel_sha256", "row_sha256", "pack_ids", "counts_toward_pity", "pack_group", "ambiguous"}
_SHIFTS = [(0, 0)] + [(y, x) for y in (-1, 0, 1) for x in (-1, 0, 1) if y or x]
DEFAULT_ICON_RULES = {
    "enabled": True, "chooser_enabled": False,
    "min_score": 0.88, "min_margin": 0.025, "min_pity_margin": 0.04,
    "strong_intensity": 80.0, "min_strong_fraction": 0.01, "max_mask_fraction": 0.75,
    "stretch_retry_divisor": 1.34,
    "single_button_left": -0.154, "single_left_area": [-0.003, -0.040, 0.092, 0.040],
    "single_chamfer": 0.38, "border_fraction": 0.04, "border_coverage": 0.8,
    "chooser_card_area": [0.048, 0.168, 0.084, 0.222],
}


def _number(value, low, high):
    # 双侧闭区间同时排除 NaN、无穷大和超大整数，布尔值不当作数字。
    return type(value) in (int, float) and low <= value <= high


def _resolve_rules(rules, *, min_score=None, min_margin=None, min_pity_margin=None):
    """精简规则沿用当前默认值。旧版阈值和畸形配置只关闭本次图标兜底。"""
    if rules is None:
        from pack_ocr import load_packs_config

        rules = load_packs_config().get("icon_fallback")
    if not isinstance(rules, dict):
        return None
    values = {key: rules.get(key, default) for key, default in DEFAULT_ICON_RULES.items()}
    if values["enabled"] is not True or type(values["chooser_enabled"]) is not bool:
        return None
    if "strong_intensity" not in rules and not _number(values["min_score"], .7, 1):
        return None
    for key in ("min_score", "min_margin", "min_pity_margin", "min_strong_fraction",
                "max_mask_fraction", "border_fraction", "border_coverage", "single_chamfer"):
        if not _number(values[key], 0, 1) or values[key] == 0:
            return None
    for name, value in (("min_score", min_score), ("min_margin", min_margin), ("min_pity_margin", min_pity_margin)):
        if value is not None:
            if not _number(value, 0, 1) or value == 0:
                return None
            values[name] = value
    if (not _number(values["single_button_left"], -.5, .5)
            or not _number(values["stretch_retry_divisor"], 1, 2)
            or not _number(values["strong_intensity"], 0, 255) or values["strong_intensity"] == 0
            or values["border_fraction"] >= .5
            or values["min_strong_fraction"] > values["max_mask_fraction"]):
        return None
    for key, low in (("single_left_area", -1), ("chooser_card_area", 0)):
        box = values[key]
        if (not isinstance(box, (tuple, list)) or len(box) != 4 or not all(_number(v, low, 1) for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            return None
        values[key] = tuple(box)
    return values


@dataclass(frozen=True)
class IconMatch:
    visual_id: str
    pack_ids: tuple[str, ...]
    counts_toward_pity: bool | None
    pack_group: str | None
    score: float
    margin: float
    ambiguous: bool
    pity_margin: float


def row_sha256(vector, aspect, i):
    return hashlib.sha256(vector[i].tobytes() + aspect[i:i + 1].tobytes()).hexdigest()[:16]


def icon_summary(entries):
    return {
        "total": len(entries),
        "counts_toward_pity": sum(e["counts_toward_pity"] is True and not e["ambiguous"] for e in entries),
        "not_counts_toward_pity": sum(e["counts_toward_pity"] is False for e in entries),
        "ambiguous": sum(e["ambiguous"] for e in entries),
        "cross_pity_ambiguous": sum(e["counts_toward_pity"] is None for e in entries),
    }


def _validate_group(entry, catalog):
    ids = entry["pack_ids"]
    if (not isinstance(ids, list) or not ids
            or not all(isinstance(pid, str) and pid.strip() and pid in catalog for pid in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("图标包 ID 不合法")
    if any(not isinstance(catalog[pid], list) or not catalog[pid]
           or (catalog[pid][0] is not None and not isinstance(catalog[pid][0], str)) for pid in ids):
        raise ValueError("文字目录分类不合法")
    groups = {catalog[pid][0] for pid in ids}
    group = entry["pack_group"]
    if group is not None and (not isinstance(group, str) or not group.strip()):
        raise ValueError("图标分类名称不合法")
    ambiguous = len(groups) > 1
    if None in groups:
        pity = None if ambiguous else False
    else:
        pity = True
    if entry["ambiguous"] is not ambiguous or entry["counts_toward_pity"] is not pity:
        raise ValueError("图标歧义标记或保底值与文字目录不一致")
    if ambiguous:
        if group is not None:
            raise ValueError("歧义图标不能指定分类")
    elif pity:
        if group != next(iter(groups)) or not pack_storage.is_spark_pack(group):
            raise ValueError("图标保底分类与文字目录不一致")
    elif group is not None and pack_storage.is_spark_pack(group):
        raise ValueError("非保底图标不能使用保底箱名")


def _read_bytes(source: Path | bytes):
    return source if isinstance(source, bytes) else source.read_bytes()


def load_icon_index(manifest_path: Path | bytes, catalog_path: Path | bytes, index_path: Path | bytes):
    """运行时读文件，同步写盘前直接校验内存中的三份产物。"""
    manifest = json.loads(_read_bytes(manifest_path))
    versions = {"schema_version": 1, "feature_version": FEATURE_VERSION, "vector_dim": VECTOR_DIM}
    if (not isinstance(manifest, dict) or manifest.get("feature_kind") != FEATURE_KIND
            or any(type(manifest.get(k)) is not int or manifest[k] != v for k, v in versions.items())):
        raise ValueError("图标特征版本、类型或维数不匹配")
    catalog_bytes, index_bytes = _read_bytes(catalog_path), _read_bytes(index_path)
    if hashlib.sha256(catalog_bytes).hexdigest() != manifest.get("catalog_sha256"):
        raise ValueError("pack_catalog.json 哈希与 manifest 不一致")
    if hashlib.sha256(index_bytes).hexdigest() != manifest.get("index_sha256"):
        raise ValueError("pack_icon_index.npz 哈希与 manifest 不一致")
    catalog = json.loads(catalog_bytes)
    entries = manifest.get("entries")
    if not isinstance(catalog, dict) or not isinstance(entries, list) or not entries:
        raise ValueError("文字目录或图标清单结构不合法")
    count = len(entries)
    with np.load(io.BytesIO(index_bytes), allow_pickle=False) as index:
        if sorted(index.zip.namelist()) != ["aspect_ratio.npy", "vector.npy"]:
            raise ValueError("图标索引只能包含 vector.npy 和 aspect_ratio.npy")
        vector, aspect = index["vector"], index["aspect_ratio"]
    # 32×32 的特征画布至少要给短边留一个像素。
    if (vector.shape != (count, VECTOR_DIM) or vector.dtype != np.uint8
            or aspect.shape != (count,) or aspect.dtype != np.float32
            or (vector.max(axis=1) == 0).any()
            or not np.isfinite(aspect).all() or (aspect < 1 / 32).any() or (aspect > 32).any()):
        raise ValueError("图标向量或宽高比不合法")
    previous = ""
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict) or entry.keys() != _ENTRY_KEYS:
            raise ValueError("图标字段不合法")
        pixel = entry["pixel_sha256"]
        if (not isinstance(pixel, str) or not re.fullmatch("[0-9a-f]{64}", pixel)
                or entry["visual_id"] != pixel[:16] or entry["visual_id"] <= previous):
            raise ValueError("图标摘要或顺序不合法")
        previous = entry["visual_id"]
        if entry["row_sha256"] != row_sha256(vector, aspect, i):
            raise ValueError("图标行摘要与索引不一致")
        _validate_group(entry, catalog)
    summary = manifest.get("summary")
    if (not isinstance(summary, dict) or any(type(v) is not int for v in summary.values())
            or summary != icon_summary(entries)):
        raise ValueError("图标清单统计不正确")
    return manifest, vector, aspect


def _unit(values):
    return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), 1e-8)


@cache
def _cell_weights(cells, views):
    """给 HOG 格子做双线性投票。查询时只平移投票坐标，模板仅存中心视图。"""
    def weights(delta):
        coord = (np.arange(32) + .5 + delta) * cells / 32 - .5
        w = np.maximum(0, 1 - np.abs(np.arange(cells)[:, None] - coord))
        w[:, (coord < -.5) | (coord >= cells - .5)] = 0
        return w

    return np.vstack([np.kron(weights(y), weights(x)) for y, x in _SHIFTS[:views]]).astype(np.float32)


def _gradients(magnitude, angle, bins):
    position = (angle.ravel() * (bins / np.pi)) % bins
    lower = np.floor(position).astype(int)
    fraction = position - lower
    votes = np.zeros((angle.size, bins), np.float32)
    rows = np.arange(angle.size)
    votes[rows, lower % bins] = magnitude.ravel() * (1 - fraction)
    votes[rows, (lower + 1) % bins] = magnitude.ravel() * fraction
    return votes


def _polar_histogram(image, gradients):
    y, x = np.indices(image.shape, dtype=np.float32).reshape(2, -1)
    intensity = image.ravel()
    total = max(float(intensity.sum()), 1e-8)
    u, v = x - (x @ intensity) / total, y - (y @ intensity) / total
    radius = np.clip(np.hypot(u, v) * (3 / 15) - .5, 0, 2)
    sector = np.arctan2(v, u) * (4 / np.pi) % 8
    rings = np.maximum(0, 1 - np.abs(np.arange(3, dtype=np.float32)[:, None] - radius))
    diff = np.abs(np.arange(8, dtype=np.float32)[:, None] - sector)
    sectors = np.maximum(0, 1 - np.minimum(diff, 8 - diff))
    votes = (rings[:, None, :] * sectors).reshape(24, -1)
    return _unit((votes @ gradients).ravel())


def _contour_spectrum(image):
    """沿最大外轮廓等弧长采样，只取正负各 6 阶幅值。"""
    contours, _ = cv2.findContours(np.uint8(image > .24), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return np.zeros(12, np.float32)
    points = max(contours, key=cv2.contourArea).reshape(-1, 2)
    z = points[:, 0] + 1j * points[:, 1]
    z = np.append(z, z[0])
    arc = np.r_[0., np.abs(np.diff(z)).cumsum()]
    if arc[-1] < 1e-6:
        return np.zeros(12, np.float32)
    samples = np.interp(np.arange(128) * (arc[-1] / 128), arc, z)
    amp = np.abs(np.fft.fft(samples))
    return _unit(np.r_[amp[1:7], amp[-1:-7:-1]].astype(np.float32))


def hybrid_hog_fourier(foreground: np.ndarray, mask: np.ndarray, *, query=False) -> tuple[np.ndarray, float]:
    """返回 256 维 uint8 模板和宽高比。查询保留九个 HOG 偏移的浮点向量，避免二次量化。"""
    if (not isinstance(foreground, np.ndarray) or not isinstance(mask, np.ndarray)
            or foreground.ndim != 2 or foreground.shape != mask.shape
            or foreground.dtype.kind not in "uif" or not np.isfinite(foreground).all()):
        raise ValueError("图标前景必须是与掩码同形的有限数值")
    ys, xs = np.nonzero(mask)
    if not len(xs):
        raise ValueError("图标前景为空")
    left, right, top, bottom = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    width, height = right - left, bottom - top
    side = math.ceil(max(width, height) * 1.2)
    canvas = np.zeros((side, side), dtype=np.float32)
    x0, y0 = (side - width) // 2, (side - height) // 2
    canvas[y0:y0 + height, x0:x0 + width] = foreground[top:bottom, left:right]
    image = cv2.resize(canvas, (32, 32), interpolation=cv2.INTER_AREA)
    image /= max(float(image.max()), 1e-8)
    gx = cv2.Sobel(image, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(image, cv2.CV_32F, 0, 1)
    magnitude, angle = cv2.cartToPolar(gx, gy)
    views = len(_SHIFTS) if query else 1
    hog = _gradients(magnitude, angle, 4)

    def layer(cells, weight):
        hist = (_cell_weights(cells, views) @ hog).reshape(views, -1)
        return _unit(hist) * np.float32(weight ** .5)

    polar = _polar_histogram(image, _gradients(magnitude, angle, 8)) * np.float32(.75 ** .5)
    spectrum = _unit(np.sqrt(_contour_spectrum(image))) * np.float32(.05 ** .5)
    extra = np.broadcast_to(np.r_[polar, spectrum], (views, 204))
    vectors = np.hstack((layer(2, .05), layer(3, .15), extra))
    if query:
        return _unit(vectors), width / height
    scale = np.maximum(vectors.max(axis=1, keepdims=True), 1e-8)
    return np.clip(np.rint(vectors[0] * (255. / scale[0])), 0, 255).astype(np.uint8), width / height


class PackIconMatcher:
    """首次需要匹配时加载特征；任何文件异常都关闭兜底，不影响 OCR。"""

    def __init__(self, *, extra_dir=None):
        folder = Path(extra_dir) if extra_dir is not None else CONFIG_DIR
        self.manifest_path = folder / "pack_icon_manifest.json"
        self.index_path = folder / "pack_icon_index.npz"
        self.catalog_path = folder / "pack_catalog.json"
        self._loaded = False
        self._available = False
        self._last_key = None
        self._last_result = None

    def _load(self) -> bool:
        if self._loaded:
            return self._available
        self._loaded = True
        try:
            manifest, vector, self.aspect = load_icon_index(self.manifest_path, self.catalog_path, self.index_path)
            self.entries = manifest["entries"]
            self.vectors = _unit(vector.astype(np.float32))
            self._available = True
        except Exception:  # 特征文件损坏或 NumPy/ZIP 拒绝读取时，图标兜底整体关闭，OCR 照常工作。
            self._available = False
        return self._available

    def match_crop(self, bgr_crop, *, min_score=None, min_margin=None, min_pity_margin=None,
                   mask_border=True, mask_chamfer=False, rules=None) -> IconMatch | None:
        if (not isinstance(bgr_crop, np.ndarray) or bgr_crop.dtype != np.uint8
                or bgr_crop.ndim != 3 or bgr_crop.shape[2] != 3
                or min(bgr_crop.shape[:2]) < 2):
            return None
        rules = _resolve_rules(rules, min_score=min_score, min_margin=min_margin, min_pity_margin=min_pity_margin)
        if rules is None:
            return None
        # 灰度缩略图相同也可能有不同的彩色前景，只有完全相同的裁框才能复用质量判定。
        key = (bgr_crop.shape, bgr_crop.tobytes(), rules, mask_border, mask_chamfer)
        if key != self._last_key:
            self._last_result = self._match(bgr_crop, rules, mask_border, mask_chamfer)
            self._last_key = key
        return self._last_result

    def _match(self, crop, rules, mask_border, mask_chamfer):
        if not self._load():
            return None
        scores = self._scores(crop, rules, mask_border, mask_chamfer)
        if scores is None:
            return None
        first = self._rank(scores)
        if self._passes(first, rules):
            return first
        divisor = rules["stretch_retry_divisor"]
        if first.ambiguous or divisor <= 1:
            return None
        height, width = crop.shape[:2]
        alt = cv2.resize(crop, (round(width / divisor), height), interpolation=cv2.INTER_AREA)
        other = self._scores(alt, rules, mask_border, mask_chamfer)
        if other is None:
            return None
        # 保留两次的全部竞争者，不能只用去拉伸后的分差放行。
        merged = self._rank(np.maximum(scores, other))
        return merged if self._passes(merged, rules) else None

    @staticmethod
    def _passes(match, rules):
        return (match.score >= rules["min_score"] and match.margin >= rules["min_margin"]
                and (match.ambiguous or match.pity_margin >= rules["min_pity_margin"]))

    def _scores(self, crop, rules, mask_border, mask_chamfer):
        ch, cw = crop.shape[:2]
        border = max(1, round(min(ch, cw) * rules["border_fraction"]))
        if mask_chamfer:
            strip = crop[:, -max(2, cw // 10):].reshape(-1, 3)
            bg_bgr = np.median(strip, axis=0).astype(np.float32)
            foreground = np.linalg.norm(crop.astype(np.float32) - bg_bgr, axis=2)
            yy, xx = np.ogrid[:ch, :cw]
            foreground[xx + yy < round(rules["single_chamfer"] * min(ch, cw))] = 0
            # 斜切之外还可能带入按钮的细白边，不能让它撑大前景包围框。
            if mask_border:
                foreground[:border] = foreground[-border:] = 0
                foreground[:, :border] = 0
            peak = float(foreground.max(initial=0.0))
            mask = foreground > max(22.0, peak * 0.25)
        else:
            mx = crop.max(axis=2).astype(np.float32)
            bg = float(np.percentile(mx, 20))
            foreground = np.clip(mx - bg - 8.0, 0, None)
            if mask_border:
                # 紧贴裁框的图案也有有效笔画，只去掉横贯或纵贯边缘的亮线。
                for pixels in (foreground, foreground.T):
                    for band in (pixels[:border], pixels[-border:]):
                        band[(band > 12.0).mean(axis=1) >= rules["border_coverage"]] = 0
            peak = float(foreground.max(initial=0.0))
            mask = foreground > max(12.0, peak * 0.20)
        if (np.count_nonzero(mask) < max(8, round(mask.size * 0.003))
                or (foreground > rules["strong_intensity"]).mean() < rules["min_strong_fraction"]
                or mask.mean() > rules["max_mask_fraction"]):
            return None
        vectors, q_ar = hybrid_hog_fourier(foreground, mask, query=True)
        scores = (self.vectors @ vectors.T).max(axis=1)
        ratio = np.minimum(self.aspect / q_ar, q_ar / self.aspect)
        return scores * (0.75 + 0.25 * np.clip(ratio, 0.0, 1.0))

    def _rank(self, scores):
        top = int(np.argmax(scores))
        top_score = float(scores[top])
        entry = self.entries[top]
        outcome = (entry["counts_toward_pity"], entry["pack_group"], entry["ambiguous"])
        competitors = [float(scores[i]) for i, candidate in enumerate(self.entries)
                       if (candidate["counts_toward_pity"], candidate["pack_group"], candidate["ambiguous"]) != outcome]
        margin = top_score - max(competitors, default=0.0)
        pity_competitors = [
            float(scores[i]) for i, candidate in enumerate(self.entries)
            if candidate["counts_toward_pity"] != entry["counts_toward_pity"]
        ]
        pity_margin = top_score - max(pity_competitors, default=0.0)
        ambiguous = bool(entry["ambiguous"])
        return IconMatch(
            visual_id=entry["visual_id"],
            pack_ids=tuple(entry["pack_ids"]),
            counts_toward_pity=None if ambiguous else entry["counts_toward_pity"],
            pack_group=None if ambiguous else entry["pack_group"],
            score=top_score,
            margin=margin,
            pity_margin=pity_margin,
            ambiguous=ambiguous,
        )
