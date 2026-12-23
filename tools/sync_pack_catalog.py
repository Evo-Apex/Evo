"""把组合包解包清单编译为可审文字目录和不含原图的轻量图标特征库。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

import code_path  # noqa: F401
from pack_icons import (
    FEATURE_KIND, FEATURE_VERSION, VECTOR_DIM, hybrid_hog_fourier, icon_summary, load_icon_index, row_sha256,
)


ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
CATALOG_PATH = CONFIG_DIR / "pack_catalog.json"
MANIFEST_PATH = CONFIG_DIR / "pack_icon_manifest.json"
INDEX_PATH = CONFIG_DIR / "pack_icon_index.npz"
DOC_CSV_PATH = ROOT / "docs" / "pack_pity_rules.csv"
SCHEMA_VERSION = 1

TRUE_CATEGORY_GROUPS = {
    "传奇/武器主题组合包(常驻池)": "传奇/武器主题组合包",
    "武器精通组合包(常驻池)": "武器精通组合包",
}
STANDARD_CATEGORIES = {"标准常驻组合包", "愿望单定向组合包"}
QUALITY_GROUPS = {"RARE": "稀有", "EPIC": "史诗", "LEGENDARY": "传说"}
EXCLUDED_CATEGORY = "传家宝/威望成品结算包"
TRADEMARK_PREFIX = re.compile(
    r"^《?\s*Apex\s*(?:Legends|英雄)\s*》?\s*(?:[|｜×]|vs|x)\s*", re.I,
)


class SyncError(ValueError):
    """源清单不安全或无法按已知规则编译。"""


def _json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=False) + "\n").encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean_catalog_short(name: str | None) -> str:
    text = (name or "").strip()
    while match := TRADEMARK_PREFIX.match(text):
        text = text[match.end():].strip(" |｜《》")
        text = re.sub(r"》(?=\s*(?:组合包|組合包|Packs?)$)", "", text, flags=re.I)
    return text


def _clean_activity_name(name: str | None) -> str:
    text = _clean_catalog_short(name)
    for suffix in ("组合包", "組合包", " Pack", " Packs"):
        if text.lower().endswith(suffix.lower()):
            text = text[:-len(suffix)].strip()
            break
    return text


def _pack_group(pack: dict) -> str | None:
    if not pack.get("counts_toward_pity"):
        return None
    category = pack.get("pity_category")
    if category in TRUE_CATEGORY_GROUPS:
        return TRUE_CATEGORY_GROUPS[category]
    if category in STANDARD_CATEGORIES:
        group = QUALITY_GROUPS.get(pack.get("quality"))
        if group:
            return group
    raise SyncError(f"未映射的新 counts_toward_pity=true 分类：{category!r}（{pack.get('pack_id')}）")


def _validate_packs(packs):
    if not isinstance(packs, list) or not packs:
        raise SyncError("packs 必须是非空列表")
    seen = set()
    for pack in packs:
        if not isinstance(pack, dict):
            raise SyncError("组合包条目必须是对象")
        pid = pack.get("pack_id")
        if not isinstance(pid, str) or not pid.strip() or pid in seen:
            raise SyncError(f"pack_id 为空、类型错误或重复：{pid!r}")
        seen.add(pid)
        if type(pack.get("counts_toward_pity")) is not bool:
            raise SyncError(f"{pid} 的 counts_toward_pity 必须是布尔值")
        icons = pack.get("icons", [])
        if not isinstance(icons, list) or any(
                not isinstance(icon, dict) or type(icon.get("has_extracted_png")) is not bool for icon in icons):
            raise SyncError(f"{pid} 的 icons 必须是列表，每项的 has_extracted_png 必须是布尔值")


def _catalog(packs: list[dict]) -> dict[str, list]:
    _validate_packs(packs)
    catalog = {}
    for pack in sorted(packs, key=lambda item: item["pack_id"]):
        group = _pack_group(pack)
        short = (pack.get("short_name_zh_cn") or "").strip()
        if not pack.get("counts_toward_pity"):
            cleaned = _clean_catalog_short(short) or _clean_catalog_short(pack.get("name_zh_cn"))
            short = cleaned
        names = []
        for name in (pack.get("name_zh_cn"), short, pack.get("name_zh_tw"), pack.get("name_en")):
            if name and name not in names:
                names.append(name)
        catalog[pack["pack_id"]] = [group, *names]
    return catalog


def _source_file(source: Path, relative: str, *, optional=False) -> Path | None:
    source = source.resolve()
    candidate = (source / relative).resolve()
    try:
        candidate.relative_to(source)
    except ValueError as exc:
        raise SyncError(f"源文件路径越界：{relative}") from exc
    if optional and not candidate.exists():
        return None
    if not candidate.is_file():
        raise SyncError(f"源文件不存在：{relative}")
    return candidate


def _rgba(path: Path) -> np.ndarray:
    try:
        with Image.open(path) as image:
            return np.asarray(image.convert("RGBA"), dtype=np.uint8)
    except (OSError, ValueError) as exc:
        raise SyncError(f"PNG 无法解码：{path}") from exc


def _features(rgba: np.ndarray) -> tuple[np.ndarray, float]:
    alpha = rgba[:, :, 3].astype(np.float32) / 255.0
    lum = (0.299 * rgba[:, :, 0] + 0.587 * rgba[:, :, 1] + 0.114 * rgba[:, :, 2]) / 255.0
    sig = alpha * (0.4 + 0.6 * lum)
    mask = alpha > 0.12
    if not mask.any():
        raise SyncError("openButtonIcon 是全透明图片")
    return hybrid_hog_fourier(sig, mask)


def _icon_groups(source: Path, packs: list[dict], catalog: dict[str, list]):
    by_pixels: dict[str, dict] = {}
    packs_by_id = {pack["pack_id"]: pack for pack in packs}
    for pack in packs:
        if pack.get("pity_category") == EXCLUDED_CATEGORY:
            continue
        for icon in pack.get("icons", ()):
            if icon.get("field") != "openButtonIcon" or not icon["has_extracted_png"]:
                continue
            path = _source_file(source, icon.get("local_png_path") or "")
            rgba = _rgba(path)
            pixel_sha = _sha256(rgba.tobytes())
            group = by_pixels.setdefault(pixel_sha, {"rgba": rgba, "pack_ids": set()})
            if group["rgba"].shape != rgba.shape:
                raise SyncError(f"相同像素摘要的图标尺寸不同：{path}")
            group["pack_ids"].add(pack["pack_id"])

    compiled = []
    for pixel_sha, visual in by_pixels.items():
        pack_ids = sorted(visual["pack_ids"])
        groups = {catalog[pid][0] for pid in pack_ids}
        ambiguous = len(groups) > 1
        counts = None not in groups
        if ambiguous and not counts:
            counts = None
        pack_group = None
        if counts is True and not ambiguous:
            pack_group = next(iter(groups))
        elif counts is False:
            names = {
                _clean_activity_name(packs_by_id[pack_id].get("short_name_zh_cn"))
                or _clean_activity_name(packs_by_id[pack_id].get("name_zh_cn"))
                for pack_id in pack_ids
            }
            names.discard("")
            if len(names) == 1:
                pack_group = next(iter(names))
        vector, aspect_ratio = _features(visual["rgba"])
        compiled.append(({
            "visual_id": pixel_sha[:16],
            "pixel_sha256": pixel_sha,
            "pack_ids": pack_ids,
            "counts_toward_pity": counts,
            "pack_group": pack_group,
            "ambiguous": ambiguous,
        }, vector, aspect_ratio))
    return sorted(compiled, key=lambda item: item[0]["visual_id"])


def _npy_bytes(array: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    np.lib.format.write_array(buffer, array, allow_pickle=False)
    return buffer.getvalue()


def _npz_bytes(vector: np.ndarray, aspect_ratio: np.ndarray) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, array in (("vector", vector), ("aspect_ratio", aspect_ratio)):
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, _npy_bytes(array), compresslevel=9)
    return output.getvalue()


def build(source: Path) -> dict[Path, bytes]:
    try:
        return _build(source)
    except SyncError:
        raise
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, OverflowError,
            Image.DecompressionBombError) as exc:
        raise SyncError(f"无法编译源清单：{exc}") from exc


def _build(source: Path) -> dict[Path, bytes]:
    rules_path = _source_file(source, "pack_pity_rules.json")
    packs = json.loads(rules_path.read_text(encoding="utf-8"))["packs"]
    catalog = _catalog(packs)
    catalog_bytes = _json_bytes(catalog)
    groups = _icon_groups(source, packs, catalog)
    if not groups:
        raise SyncError("源清单没有可用的 openButtonIcon")
    vectors = np.stack([item[1] for item in groups])
    aspects = np.asarray([item[2] for item in groups], dtype=np.float32)
    index_bytes = _npz_bytes(vectors, aspects)
    entries = [item[0] for item in groups]
    for i, entry in enumerate(entries):
        entry["row_sha256"] = row_sha256(vectors, aspects, i)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "feature_kind": FEATURE_KIND,
        "vector_dim": VECTOR_DIM,
        "catalog_sha256": _sha256(catalog_bytes),
        "index_sha256": _sha256(index_bytes),
        "summary": icon_summary(entries),
        "entries": entries,
    }
    outputs = {
        CATALOG_PATH: catalog_bytes,
        INDEX_PATH: index_bytes,
    }
    source_csv = _source_file(source, "pack_pity_rules.csv", optional=True)
    if source_csv is not None:
        outputs[DOC_CSV_PATH] = source_csv.read_bytes().replace(b"\r\n", b"\n")
    # 清单绑定目录和索引的哈希，最后替换。
    outputs[MANIFEST_PATH] = _json_bytes(manifest)
    return outputs


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        Path(name).replace(path)
    finally:
        Path(name).unlink(missing_ok=True)


def apply(source: Path) -> bool:
    outputs = build(source)
    _validated_manifest(outputs[MANIFEST_PATH], outputs[CATALOG_PATH], outputs[INDEX_PATH])
    changed = False
    for path, data in outputs.items():
        if not path.is_file() or path.read_bytes() != data:
            _atomic_write(path, data)
            changed = True
            print(f"更新：{path.relative_to(ROOT)}")
    if not changed:
        print("仓库文件已是最新。")
    verify_repo()
    return changed


def check(source: Path) -> None:
    outputs = build(source)
    drift = []
    for path, expected in outputs.items():
        actual = path.read_bytes() if path.is_file() else None
        if actual != expected:
            drift.append(f"{path.relative_to(ROOT)}：{'缺失' if actual is None else '内容不一致'}")
    if drift:
        raise SyncError("仓库与解包源不一致：\n- " + "\n- ".join(drift))
    verify_repo()
    print("仓库与解包源完全一致。")


def _validated_manifest(manifest, catalog, index):
    try:
        return load_icon_index(manifest, catalog, index)[0]
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, IndexError,
            OverflowError, zipfile.BadZipFile, zlib.error) as exc:
        raise SyncError(f"图标仓库校验失败：{exc}") from exc


def verify_repo() -> dict:
    manifest = _validated_manifest(MANIFEST_PATH, CATALOG_PATH, INDEX_PATH)
    summary = manifest["summary"]
    count = len(manifest["entries"])
    print(f"仓库校验通过：{count} 个视觉组，{summary.get('ambiguous', 0)} 个歧义组。")
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="包含 pack_pity_rules.json 的解包目录")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true", help="校验产物并逐文件原子替换")
    mode.add_argument("--check", action="store_true", help="检查仓库是否与解包源一致")
    mode.add_argument("--verify-repo", action="store_true", help="仅检查仓库内三份产物")
    args = parser.parse_args(argv)
    try:
        if args.verify_repo:
            if args.source is not None:
                parser.error("--verify-repo 不接受 --source")
            verify_repo()
        else:
            if args.source is None:
                parser.error("--apply/--check 必须提供 --source")
            apply(args.source.resolve()) if args.apply else check(args.source.resolve())
    except SyncError as exc:
        print(f"错误：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
