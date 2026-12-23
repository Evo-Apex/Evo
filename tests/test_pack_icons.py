"""组合包图标特征库、同步安全、文字优先与状态机兜底。"""

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

import fake_game  # noqa: F401  # 先把测试临时文件收进本组目录
from fake_game import report

import paths
from pack_counter import PackCounter
from pack_icons import DEFAULT_ICON_RULES, PackIconMatcher, _resolve_rules, hybrid_hog_fourier, load_icon_index
from pack_ocr import Screen, load_packs_config
from pack_vision import PackScreenDetector


ROOT = Path(__file__).resolve().parents[1]
SYNC_PATH = ROOT / "tools" / "sync_pack_catalog.py"


def _load_sync():
    spec = importlib.util.spec_from_file_location("sync_pack_catalog_test", SYNC_PATH)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", [str(SYNC_PATH.parent), *sys.path]):
        spec.loader.exec_module(module)
    return module


def _sample_pack(pack_id="event_one", *, pity=False, category="里程碑活动组合包", png="icon.png"):
    return {
        "pack_id": pack_id,
        "asset_path": f"settings/itemflav/pack/{pack_id}.rpak",
        "name_zh_cn": "《Apex Legends》| 测试活动组合包",
        "name_zh_tw": "測試活動組合包",
        "name_en": "Test Event Pack",
        "short_name_zh_cn": "《Apex Legends》| 测试活动",
        "pack_type": "EVENT_PACK",
        "quality": "EPIC",
        "pack_disclosure_type": "MILESTONE_EVENT",
        "counts_toward_pity": pity,
        "pity_category": category,
        "icons": [{
            "field": "openButtonIcon", "rui_path": "rui/menu/test", "guid": "0x1",
            "has_extracted_png": True, "local_png_path": png,
        }],
        "local_png_paths": [png],
    }


def _write_source(folder, pack):
    folder.mkdir(parents=True, exist_ok=True)
    rgba = np.zeros((19, 13, 4), dtype=np.uint8)
    rgba[2:17, 3:10] = (255, 255, 255, 255)
    Image.fromarray(rgba, "RGBA").save(folder / "icon.png")
    rules = {"schema_version": 1, "notes": [], "summary": {}, "packs": [pack]}
    (folder / "pack_pity_rules.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")


def _raises(error, call, *args):
    try:
        call(*args)
    except error:
        return True
    return False


def sync_checks(out):
    command = [sys.executable, str(SYNC_PATH), "--verify-repo"]
    verified = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    out["仓库内目录、清单和 NPZ 哈希与形状互相一致"] = verified.returncode == 0

    sync = _load_sync()
    fixed = os.environ.get("EVO_PACK_ICON_TEST_DIR")
    folder = Path(fixed) if fixed else Path(tempfile.mkdtemp(prefix="pack-icon-build-")) / "source"
    _write_source(folder, _sample_pack())
    first, second = sync.build(folder), sync.build(folder)
    out["同一小样例重复编译得到逐字节相同的确定性 NPZ"] = (
        all(first[path] == second[path] for path in first)
        and first[sync.INDEX_PATH][:2] == b"PK"
    )

    outside = folder.parent / "outside.png"
    outside.write_bytes((folder / "icon.png").read_bytes())
    _write_source(folder, _sample_pack(png="../outside.png"))
    try:
        sync.build(folder)
    except sync.SyncError as exc:
        blocked_path = "路径越界" in str(exc)
    else:
        blocked_path = False
    out["解包清单的 PNG 路径无法越出 source"] = blocked_path

    _write_source(folder, _sample_pack(pity=True, category="未来新增保底分类"))
    try:
        sync.build(folder)
    except sync.SyncError as exc:
        blocked_category = "未映射" in str(exc)
    else:
        blocked_category = False
    out["未映射的新计保底分类阻断构建"] = blocked_category

    def build_packs(packs):
        (folder / "pack_pity_rules.json").write_text(json.dumps({"packs": packs}), encoding="utf-8")
        return sync.build(folder)

    invalid_icon = _sample_pack()
    invalid_icon["icons"][0]["has_extracted_png"] = "false"
    out["空清单、重复或空 ID、非对象、伪布尔值和空视觉组均抛 SyncError"] = all(
        _raises(sync.SyncError, build_packs, packs) for packs in (
            [], {}, [1], [_sample_pack(" ")], [_sample_pack(1)], [_sample_pack(), _sample_pack()],
            [_sample_pack(pity="false")], [_sample_pack(pity=1)], [invalid_icon],
            [dict(_sample_pack(), icons=[])], [dict(_sample_pack(), icons=[{}])]))
    out["活动简称清理竖线、嵌套书名号与联名标记"] = all(
        sync._clean_catalog_short(raw) == sync._clean_activity_name(raw + "组合包") == expected
        for raw, expected in (
            ("Apex Legends|测试", "测试"), ("《Apex 英雄 | 哥吉拉》", "哥吉拉"),
            ("Apex Legends x 赛博朋克", "赛博朋克"),
            ("《Apex Legends》vs《 Street Fighter 6》", "Street Fighter 6")))

    epic = _sample_pack("epic", pity=True, category="标准常驻组合包")
    legendary = dict(epic, pack_id="legendary", quality="LEGENDARY")
    built = build_packs([epic, legendary])
    manifest = load_icon_index(built[sync.MANIFEST_PATH], built[sync.CATALOG_PATH], built[sync.INDEX_PATH])[0]
    shared = manifest["entries"][0]
    out["同图不同保底分类保留计保底属性，禁止猜分类"] = (
        shared["ambiguous"] and shared["counts_toward_pity"] is True and shared["pack_group"] is None
        and manifest["summary"]["cross_pity_ambiguous"] == 0)
    shared["pack_group"] = "史诗"
    broken = {**built, sync.MANIFEST_PATH: sync._json_bytes(manifest)}
    with patch.object(sync, "build", return_value=broken), patch.object(sync, "_atomic_write") as write:
        out["写盘前校验内存产物，拒绝歧义组绑定分类且不写任何文件"] = (
            _raises(sync.SyncError, sync.apply, folder) and not write.called)
    with patch.object(sync, "load_icon_index", side_effect=EOFError):
        out["校验读取截断统一报 SyncError"] = _raises(sync.SyncError, sync.verify_repo)
    with zipfile.ZipFile(io.BytesIO(built[sync.INDEX_PATH])) as archive:
        out["ZIP 平台固定，清单最后替换"] = (
            all(info.create_system == 0 for info in archive.infolist()) and list(built)[-1] == sync.MANIFEST_PATH)
    pixels = sync._rgba(folder / "icon.png")
    with patch.object(sync, "_rgba", side_effect=[pixels, pixels.reshape(13, 19, 4)]):
        out["相同像素字节但尺寸不同的图标不能合并"] = _raises(sync.SyncError, build_packs, [epic, legendary])


def manifest_checks(out):
    manifest = json.loads((paths.CONFIG_DIR / "pack_icon_manifest.json").read_text(encoding="utf-8"))
    catalog = json.loads((paths.CONFIG_DIR / "pack_catalog.json").read_text(encoding="utf-8"))
    out["清单只用第二版融合向量，不含解包 GUID"] = (
        manifest["feature_version"] == 2 and manifest["feature_kind"] == "hybrid_hog_fourier"
        and manifest["vector_dim"] == 256 and all("guids" not in entry for entry in manifest["entries"]))
    with np.load(paths.CONFIG_DIR / "pack_icon_index.npz", allow_pickle=False) as index:
        count = len(manifest["entries"])
        out["索引只含每组一条 256 维字节向量和一个单精度宽高比"] = (
            sorted(index.zip.namelist()) == ["aspect_ratio.npy", "vector.npy"]
            and index["vector"].shape == (count, 256) and index["vector"].dtype == np.uint8
            and index["aspect_ratio"].shape == (count,) and index["aspect_ratio"].dtype == np.float32)
    conflicts = []
    for entry in manifest["entries"]:
        pity = {catalog[pack_id][0] is not None for pack_id in entry["pack_ids"]}
        if pity == {False, True}:
            conflicts.append(entry)
    out["全库 19 个跨保底像素视觉组全部永久隔离"] = (
        len(conflicts) == manifest["summary"]["cross_pity_ambiguous"] == 19
        and all(entry["ambiguous"] is True
                and entry["counts_toward_pity"] is None
                and entry["pack_group"] is None for entry in conflicts)
    )


def invalid_index_checks(out):
    folder = paths.DATA_DIR / "invalid-icons"
    folder.mkdir()
    for name in ("pack_catalog.json", "pack_icon_index.npz"):
        (folder / name).write_bytes((paths.CONFIG_DIR / name).read_bytes())
    path = folder / "pack_icon_manifest.json"
    manifest = json.loads((paths.CONFIG_DIR / path.name).read_bytes())

    def rejected(data):
        path.write_text(json.dumps(data), encoding="utf-8")
        return not PackIconMatcher(extra_dir=folder)._load()

    out["拒绝旧版本、未知算法、错误维度、哈希和 GUID"] = all(
        rejected({**manifest, key: value}) for key, value in (
            ("schema_version", True), ("schema_version", 2), ("entries", {}), ("entries", []),
            ("feature_version", 1), ("feature_kind", "other"), ("vector_dim", 255),
            ("index_sha256", ""), ("catalog_sha256", ""),
            ("entries", [dict(entry, guids=[]) for entry in manifest["entries"]])))
    entries = [dict(entry) for entry in manifest["entries"]]
    next(e for e in entries if e["ambiguous"]).update(ambiguous=False, counts_toward_pity=True)
    out["清单改写跨保底共享图标时关闭兜底"] = rejected(dict(manifest, entries=entries))
    entries = manifest["entries"]

    def changed(entry, **values):
        return rejected(dict(manifest, entries=[dict(e, **values) if e is entry else e for e in entries]))

    event = next(e for e in entries if e["counts_toward_pity"] is False)
    standard = next(e for e in entries if e["counts_toward_pity"] is True)
    out["非保底不得冒用保底名称，单一保底分类不得篡改"] = (
        all(changed(event, pack_group=label) for label in ("稀有", "史诗", "传说", " ", 0))
        and changed(standard, pack_group=None) and changed(standard, ambiguous=True))
    out["拒绝无效 ID 列表、伪布尔值和不合法摘要"] = all(changed(event, **{key: bad}) for key, bad in (
        ("pack_ids", []), ("pack_ids", event["pack_ids"] * 2), ("pack_ids", [0]), ("pack_ids", "abc"),
        ("ambiguous", 0), ("counts_toward_pity", 0), ("visual_id", "x"), ("pixel_sha256", "F" * 64),
        ("row_sha256", None)))
    out["清单五项统计逐项核对"] = all(
        rejected(dict(manifest, summary={**manifest["summary"], key: value + 1}))
        for key, value in manifest["summary"].items())
    swapped = [entries[1], entries[0], *entries[2:]]
    out["交换清单两行或仅调换行摘要都会拒绝，视觉 ID 必须唯一"] = (
        rejected(dict(manifest, entries=swapped))
        and changed(entries[0], row_sha256=entries[1]["row_sha256"])
        and changed(entries[1], visual_id=entries[0]["visual_id"], pixel_sha256=entries[0]["pixel_sha256"]))

    index_path = folder / "pack_icon_index.npz"
    with np.load(index_path, allow_pickle=False) as index:
        arrays = dict(index)
    swapped_vectors = arrays["vector"].copy()
    swapped_vectors[[0, 1]] = swapped_vectors[[1, 0]]
    results = []
    for changes in ({"edge": np.zeros((1, 24, 24), np.uint8)}, {"vector": arrays["vector"][:, :-1]},
                    {"vector": swapped_vectors},
                    {"vector": arrays["vector"].astype(np.float32)}, {"aspect_ratio": arrays["aspect_ratio"][:, None]},
                    {"aspect_ratio": arrays["aspect_ratio"].astype(object)}):
        buf = io.BytesIO()
        np.savez(buf, **{**arrays, **changes})
        index_path.write_bytes(buf.getvalue())
        results.append(rejected(dict(manifest, index_sha256=hashlib.sha256(buf.getvalue()).hexdigest())))
    out["重算文件哈希仍拒绝换行、错误结构和 pickle 对象"] = all(results)

    def invalid_row(ratio):
        vector, aspect = arrays["vector"].copy(), arrays["aspect_ratio"].copy()
        if ratio is None:
            vector[0] = 0
        else:
            aspect[0] = ratio
        buf = io.BytesIO()
        np.savez(buf, vector=vector, aspect_ratio=aspect)
        index_path.write_bytes(buf.getvalue())
        digest = hashlib.sha256(vector[0].tobytes() + aspect[:1].tobytes()).hexdigest()[:16]
        return rejected(dict(manifest, index_sha256=hashlib.sha256(buf.getvalue()).hexdigest(),
                             entries=[dict(entries[0], row_sha256=digest), *entries[1:]]))

    out["行摘要和文件哈希都匹配时仍拒绝零向量及异常宽高比"] = all(
        invalid_row(ratio) for ratio in (None, np.nan, np.inf, 0, -1, 1e-20, 1e20))


def shared_icon_checks(out):
    matcher = PackIconMatcher()
    assert matcher._load()
    rules = load_packs_config()["icon_fallback"]
    safe = []
    valkyrie = None
    # 从索引向量自匹配，不从统计量反推像素。裁图到向量的链路另用合成图和本机素材验证。
    for i, entry in enumerate(matcher.entries):
        if not entry["ambiguous"]:
            continue
        match = matcher._rank(matcher.vectors @ matcher.vectors[i])
        safe.append(matcher._passes(match, rules) and match.visual_id == entry["visual_id"]
                    and match.ambiguous and match.counts_toward_pity is None and match.pack_group is None)
        if "legend_pass_lgnd_valkyrie_skin" in entry["pack_ids"]:
            valkyrie = match
    out["跨保底共享向量自匹配全部只返回歧义"] = len(safe) == 19 and all(safe)
    out["瓦尔基里皮肤与主题包共用图标，默认阈值也明确返回歧义"] = (
        valkyrie is not None and valkyrie.visual_id == "8d228b612c284e7b"
        and set(valkyrie.pack_ids) == {"legend_pass_lgnd_valkyrie_skin", "thematic_valkyrie"}
        and valkyrie.ambiguous and valkyrie.counts_toward_pity is None and valkyrie.pack_group is None)
    if valkyrie is not None:
        counter = PackCounter(load_packs_config())
        screen = Screen("single", remaining=1, single_label="活动组合包", icon_ambiguous=valkyrie.ambiguous)
        counter.observe(screen, 0)
        ambiguous = counter.reward_icon_ambiguous
        counter.observe(screen, .2)
        latched = counter.latched_icon_ambiguous
        counter.observe(Screen("other"), .4)
        rare = Screen("single", remaining=5, single_label="APEX组合包")
        counter.observe(rare, 5)
        item = counter.observe(rare, 5.2)
        out["瓦尔基里歧义从首帧锁存到连开，下一包待核对"] = (
            ambiguous and latched and item is not None and item.pending and item.pack_type == counter.unknown_type)


def source_icon_checks(out):
    source = os.environ.get("EVO_PACK_ICON_SOURCE")
    if not source:
        print("  ⏭ 跳过共享图标原素材裁图：未指定 EVO_PACK_ICON_SOURCE")
        return
    sync = _load_sync()
    folder = Path(source)
    packs = json.loads((folder / "pack_pity_rules.json").read_bytes())["packs"]
    matcher = PackIconMatcher()
    assert matcher._load()
    expected = {e["pixel_sha256"] for e in matcher.entries if e["ambiguous"]}
    passed = set()
    for pack in packs:
        for icon in pack.get("icons", ()):
            if icon["field"] != "openButtonIcon" or not icon["has_extracted_png"]:
                continue
            rgba = sync._rgba(sync._source_file(folder, icon["local_png_path"]))
            digest = hashlib.sha256(rgba.tobytes()).hexdigest()
            if digest not in expected or digest in passed:
                continue
            # 把透明图按模板的亮度规则合成中性裁框，原图只在内存中使用。
            gray = cv2.cvtColor(rgba, cv2.COLOR_RGBA2GRAY)
            signal = np.rint(rgba[:, :, 3] * (.4 + .6 * gray / 255)).astype(np.uint8)
            crop = cv2.cvtColor(np.pad(signal, 8), cv2.COLOR_GRAY2BGR)
            # 单包裁框给按钮左上斜角留出背景，普通裁框保留原来的 8 像素边距。
            pad = max(8, round(max(signal.shape) / 4))
            button = cv2.cvtColor(np.pad(signal, pad), cv2.COLOR_GRAY2BGR)
            matches = [matcher.match_crop(crop), matcher.match_crop(button, mask_chamfer=True)]
            if all(found and found.visual_id == digest[:16] and found.ambiguous
                   and found.counts_toward_pity is None and found.pack_group is None for found in matches):
                passed.add(digest)
    out["19 组共享原素材在普通和单包斜角裁框下均命中歧义"] = passed == expected and len(passed) == 19


def synthetic_checks(out):
    sync = _load_sync()
    folder = paths.DATA_DIR / "synthetic-icons"
    folder.mkdir()
    shapes = np.zeros((4, 64, 64), dtype=np.uint8)
    cv2.rectangle(shapes[0], (14, 7), (46, 57), 255, 5)
    cv2.putText(shapes[1], "R", (7, 53), cv2.FONT_HERSHEY_SIMPLEX, 1.9, 255, 5)
    cv2.circle(shapes[2], (32, 32), 23, 255, 5)
    cv2.polylines(shapes[3], [np.int32([(12, 10), (46, 46), (52, 12), (12, 10), (15, 49)])], False, 255, 5)
    packs = []
    for i, shape in enumerate(shapes):
        name = f"shape{i}.png"
        image = Image.new("RGBA", shape.shape, "white")
        image.putalpha(Image.fromarray(shape))
        image.save(folder / name)
        pack = _sample_pack(f"shape{i}", png=name)
        pack["short_name_zh_cn"] = f"测试{i}"
        packs.append(pack)
    (folder / "pack_pity_rules.json").write_text(json.dumps({"packs": packs}), encoding="utf-8")
    for path, data in sync.build(folder).items():
        (folder / path.name).write_bytes(data)
    matcher = PackIconMatcher(extra_dir=folder)
    patches = []
    for shape, color in zip(shapes, ((215, 70, 235), (65, 145, 255), (225, 190, 80), (90, 205, 240))):
        crop = (18 + np.pad(shape, 8)[:, :, None] / 255 * (np.array(color) - 18)).astype(np.uint8)
        cv2.rectangle(crop, (0, 0), (79, 79), (145, 145, 145), 1)
        patches.append(crop)
    started = time.perf_counter()
    matches = [matcher.match_crop(crop) for crop in patches]
    load_and_four = time.perf_counter() - started
    out["四个着色图案从离线构建到暗底白边匹配均命中"] = all(
        m and m.pack_ids == (f"shape{i}",) for i, m in enumerate(matches))
    cached = matcher._last_key
    out["拒绝同字节的 int8、浮点和非三通道输入，原缓存不变"] = (
        all(matcher.match_crop(crop) is None for crop in (
            patches[-1].view(np.int8), patches[-1].astype(np.float32), patches[-1][:, :, 0]))
        and matcher._last_key is cached and matcher.match_crop(patches[-1]) is matches[-1])
    out["精简规则和可选阈值走同一校验"] = (
        matcher.match_crop(patches[0], rules={"min_score": .9}) == matches[0]
        and matcher.match_crop(patches[0], min_score="0.88") is None
        and matcher.match_crop(patches[0], min_margin=np.nan) is None)
    rules = load_packs_config()["icon_fallback"]
    stretched = cv2.resize(patches[0], (107, 80))
    native = matcher.match_crop(stretched, rules={**rules, "stretch_retry_divisor": 1})
    with patch.object(matcher, "_scores", wraps=matcher._scores) as scores:
        retried = matcher.match_crop(stretched)
        out["4:3 拉伸图首轮拒识，按需去拉伸后命中"] = (
            native is None and retried and retried.pack_ids == ("shape0",) and scores.call_count == 2)
        matcher.match_crop(patches[0])
        out["首轮通过不再重试"] = scores.call_count == 3

    detector = PackScreenDetector(icon_matcher=matcher)
    frame = np.full((1440, 2560, 3), 30, np.uint8)
    frame[1238:1256, 1230:1380] = 255
    frame[1216:1312, 890:986] = np.maximum(30, cv2.resize(shapes[1], (96, 96))[:, :, None])
    with patch.object(detector, "scores", return_value={"single": 1.0}), \
            patch.object(detector.reader, "read", return_value="活动组合包"):
        screen = detector.read(frame)
    out["2560×1440 标准锚点快速路径读到泛称后实际裁图匹配"] = (
        screen.page == "single" and screen.single_label == "活动组合包"
        and screen.icon_pack_type == "测试1" and screen.icon_pity is False
        and "pack_single_anchor" not in detector.last_discovered_rois)
    for width, left, icon_width in ((1152, 397, 48), (1720, 593, 64)):
        frame = np.full((720, width, 3), 30, dtype=np.uint8)
        patch_roi = frame[591:649, left:left + 68]
        icon = cv2.resize(shapes[1], (icon_width, 48))
        patch_roi[5:53, 2:2 + icon_width] = np.maximum(30, icon[:, :, None])
        patch_roi[:2] = patch_roi[:, :2] = 255
        cv2.line(patch_roi, (0, 15), (15, 0), (255, 255, 255), 2)
        matches = [detector._single_icon(frame, (width // 2 + dx, 607, 154, 26), "活动组合包") for dx in (-28, 12)]
        out[f"{width}×720 单包图标避开白边和斜角，不随文字左界移动"] = all(
            m and m.pack_group == "测试1" and m.counts_toward_pity is False for m in matches)

    matcher = PackIconMatcher()
    total_size = sum((paths.CONFIG_DIR / name).stat().st_size for name in (
        "pack_icon_manifest.json", "pack_icon_index.npz"
    ))
    timings = []
    for level in range(10):
        tick = time.perf_counter()
        matcher.match_crop(patches[0] + level)
        timings.append(time.perf_counter() - tick)
    out["特征库体积、首次加载和单次匹配保持轻量"] = (
        total_size < 512 * 1024 and load_and_four < 2.0 and max(timings) < 0.15)


def rule_checks(out):
    out["兜底默认规则与配置一致"] = DEFAULT_ICON_RULES == load_packs_config()["icon_fallback"]
    bad = [
        [], "enabled", {"min_score": .5, "min_margin": .01}, {"min_score": "0.88"},
        {"min_score": True}, {"min_pity_margin": np.nan}, {"min_margin": np.inf},
        {"border_fraction": 0}, {"border_fraction": -.01}, {"border_coverage": 2},
        {"single_chamfer": None}, {"single_button_left": 10 ** 500}, {"strong_intensity": -1},
        {"single_left_area": [0, 1, 2]}, {"single_left_area": [0, 0, np.nan, 1]},
        {"chooser_card_area": [0, 1, 0, 1]}, {"stretch_retry_divisor": .1},
    ]
    out["旧版、越界、非法类型或非有限阈值一律停用"] = all(_resolve_rules(r) is None for r in bad)
    detector = PackScreenDetector(icon_matcher=Mock())
    frame = np.zeros((720, 1280, 3), np.uint8)
    for rules in [None, {}, {"enabled": False}, *bad]:
        if isinstance(rules, dict) and rules and "enabled" not in rules:
            rules = dict(rules, enabled=True, chooser_enabled=True)
        with patch.dict(detector.cfg, icon_fallback=rules):
            detector._single_icon(frame, None, "活动组合包")
            detector._chooser_icon(frame, "活动组合包")
    with patch.dict(detector.cfg):
        detector.cfg.pop("icon_fallback")
        detector._single_icon(frame, None, None)
        out["缺失或畸形裁框配置不调用匹配器"] = (
            not detector.icon_matcher.match_crop.called and _resolve_rules(None) is None)
    with patch.dict(detector.cfg, icon_fallback={"enabled": True, "min_score": .9}):
        detector._single_icon(frame, None, None)
        out["精简配置使用默认单包裁框"] = detector.icon_matcher.match_crop.call_count == 1
    mask = np.ones((8, 8), bool)
    out["提取特征前拒绝非有限前景"] = all(
        _raises(ValueError, hybrid_hog_fourier, np.full(mask.shape, v), mask) for v in (np.nan, np.inf))


def gate_checks(out):
    matcher = PackIconMatcher()
    dots = np.full((58, 68, 3), 30, np.uint8)
    dots[::3, ::3] = 50
    noise = np.random.default_rng(20261219).integers(0, 256, dots.shape, dtype=np.uint8)
    with patch.object(matcher, "_rank", wraps=matcher._rank) as rank:
        out["单包低对比网点、纯黑、纯灰、高密噪点在打分前被拒绝"] = all(
            matcher.match_crop(crop, mask_chamfer=True) is None
            for crop in (dots, np.zeros_like(dots), np.full_like(dots, 128), noise)) and not rank.called
    out["普通裁框低对比网点和高密噪点也不自动归类"] = (
        matcher.match_crop(dots) is None and matcher.match_crop(noise) is None)

    def row(pity, score):
        scores = np.zeros(len(matcher.entries), np.float32)
        scores[next(i for i, e in enumerate(matcher.entries) if e["counts_toward_pity"] is pity)] = score
        return scores

    with patch.object(matcher, "_scores", return_value=row(None, .87)) as scores:
        out["首轮歧义分低也禁止重试"] = matcher.match_crop(dots) is None and scores.call_count == 1
    with patch.object(matcher, "_scores", side_effect=[row(False, .875), row(True, .91)]) as scores:
        out["两视图合并保留首轮跨保底竞争者，分差不足拒识"] = (
            matcher.match_crop(dots + 1) is None and scores.call_count == 2)


def priority_and_counter_checks(out):
    icon_matcher = Mock()
    detector = PackScreenDetector(icon_matcher=icon_matcher)
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    detector._single_icon(frame, (700, 600, 180, 50), "史诗级组合包")
    with patch.dict(detector.cfg["icon_fallback"], chooser_enabled=True):
        detector._chooser_icon(frame, "传说")
        out["明确 OCR 文字完全跳过图标匹配且不会被覆盖"] = icon_matcher.match_crop.call_count == 0
        detector._chooser_icon(frame, "活动组合包")
        out["启用选择页图标时泛称会真正调用匹配器"] = icon_matcher.match_crop.call_count == 1

    animation = Screen("other")
    godzilla = Screen(
        "single", remaining=1, single_label="里程碑组合包",
        icon_pack_type="哥斯拉", icon_pity=False,
    )
    rare_22 = Screen("single", remaining=22, single_label="APEX组合包")
    rare_21 = Screen("single", remaining=21, single_label="APEX组合包")
    counter = PackCounter(load_packs_config())
    sequence = (
        (0, Screen("chooser", 1, "传说")), (.1, animation),
        (.5, godzilla), (.7, godzilla), (1, animation), (4, animation),
        (4.5, rare_22), (4.7, rare_22), (5, animation), (8, animation),
        (8.5, rare_21), (8.7, rare_21),
    )
    batches = [batch for tick, screen in sequence if (batch := counter.observe(screen, tick))]
    out["三连开按选择文字、连续两帧图标、明确按钮文字依次确认"] = (
        [(batch.quantity, batch.pack_type, batch.status) for batch in batches]
        == [(1, "传说", "confirmed"), (1, "哥斯拉", "confirmed"), (1, "稀有", "confirmed")]
    )

    ambiguous = Screen(
        "single", remaining=1, single_label="里程碑组合包",
        icon_ambiguous=True,
    )
    counter = PackCounter(load_packs_config())
    sequence = ((0, ambiguous), (.2, ambiguous), (.5, animation), (3.5, animation),
                (4, rare_22), (4.2, rare_22))
    batches = [batch for tick, screen in sequence if (batch := counter.observe(screen, tick))]
    out["跨保底歧义图标不会自动确认或污染保底"] = (
        len(batches) == 2 and batches[-1].pack_type == load_packs_config()["unknown_type"]
        and batches[-1].pending is True)


def main():
    print("组合包图标同步、匹配和兜底")
    out = {}
    sync_checks(out)
    manifest_checks(out)
    invalid_index_checks(out)
    shared_icon_checks(out)
    source_icon_checks(out)
    synthetic_checks(out)
    rule_checks(out)
    gate_checks(out)
    priority_and_counter_checks(out)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
