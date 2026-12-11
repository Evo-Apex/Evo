"""开箱视觉、单行 OCR 和传家宝识别"""

import os
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

import fake_game  # 先设临时数据目录
from fake_game import BLACK, load, report

import ocr
import paths
import storage
from pack_heirloom import has_heirloom
from pack_ocr import LineReader, Screen, compact_text, load_packs_config
from pack_vision import PackScreenDetector, find_button
from pack_watcher import PackWatcher


SAMPLE = fake_game.SHOTS / "packs" / "chooser-4x3.webp"
# 素材池 12-10 的选择页原图（简体、16:9、1920×1080）：设了心愿单，按钮下面有一栏浅色底和黄字提示，102 个稀有包
WISHLIST_SAMPLE = fake_game.SHOTS / "packs" / "chooser-wishlist-16x9.png"
# 素材池 12-10 的选择页（简体、16:11 拉伸、1920×1080、手柄）：按钮上的 Ⓐ 图标和字一起读成了"A开启2个"
GAMEPAD_SAMPLE = fake_game.SHOTS / "packs" / "chooser-gamepad-16x11.jpg"
REWARD_SAMPLES = Path(os.environ.get("EVO_PACK_REWARD_SAMPLES", SAMPLE.parent))


def vision_checks(out):
    boxes = [[[x, 0], [x + 5, 0], [x + 5, 5], [x, 5]] for x in (20, 5, 30)]
    result = SimpleNamespace(txts=("5 PACKS", " OPEN ", " "), scores=(0.94, 0.99, 0.1), boxes=boxes)
    engine = Mock(return_value=result)
    reader = LineReader(engine)
    line = BLACK[:22, :110]
    spaced = reader.read("button", line, keep_spaces=True)
    compact = reader.read("button", line)
    strict = reader.read("button", line, minimum=0.95)
    out["单行多个检测框按横坐标排序，保留空格或紧凑输出，置信度取最低有效值"] = (
        (spaced, compact, strict) == ("OPEN 5 PACKS", "OPEN5PACKS", "")
        and engine.call_count == 1 and not engine.call_args.kwargs
        and engine.call_args.args[0].shape[0] == reader.rules["height"] + 2 * reader.rules["vertical_padding"])
    result = SimpleNamespace(txts=("《Apex Legends》", "| 哥斯拉"), scores=(None, 0.95))
    engine.return_value = result
    out["缺少检测框位置或个别置信度时仍能保留活动箱完整名称"] = (
        reader.read("activity", line, keep_spaces=True) == "《Apex Legends》 | 哥斯拉")
    engine.return_value = SimpleNamespace(txts=("SS", "PACK REWARDS"), scores=(0.51, 0.96))
    out["标题左侧黏入低置信 cl_showpos 杂字时仍能提取高置信标题后缀"] = (
        reader.read_suffixes("cl-title", line, minimum=0.82) == ["PACKREWARDS"])
    out["标题字母受 cl_showpos 叠加产生变音符时折叠回基础字母且保留中文全角标点"] = (
        compact_text("PÄCK REWÄRDS") == "PACKREWARDS"
        and compact_text("普通（蓝色）") == "普通（蓝色）")
    lazy = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
    out["空白画面通过外观排除，不加载识别引擎"] = (
        PackScreenDetector(lazy).read(BLACK).page == "other" and lazy.loads == 0 and lazy.calls == 0)

    button_frame = cv2.copyMakeBorder(BLACK, 0, 0, 440, 440, cv2.BORDER_CONSTANT)
    button_frame[1200:1204, 1712:2180] = (225, 225, 225)
    button_frame[1316:1320, 1740:2152] = (138, 136, 152)
    button = find_button(button_frame)
    out["3440×1440 白边按钮能配对 BGR 138、136、152 的暗底边"] = (
        button is not None and not button.orange and abs(button.top - 1200) <= 2 and abs(button.bottom - 1316) <= 2)
    banded = button_frame.copy()
    banded[1316:1320, 1740:2152] = (236, 236, 236)
    banded[1320:1390, 1500:2400] = (130, 120, 115)  # 设了心愿单时按钮下面那一栏的浅色底（素材池 12-10 那张的颜色）
    found = find_button(banded)
    out["按钮下面紧贴一整片浅色底时，仍按白色底边找到按钮"] = (
        found is not None and not found.orange and abs(found.top - 1200) <= 2 and abs(found.bottom - 1316) <= 2)
    button_frame[1200:1204, 1712:2180] = (65, 120, 215)
    hovered = find_button(button_frame)
    out["悬停橙边也能配对同样的暗底边"] = hovered is not None and hovered.orange
    detector = PackScreenDetector(Mock())
    # 在按钮上方的箱型文字带放一条彩色文字，模拟 OCR 返回完整游戏标题。
    button_frame[1090:1110, 1860:1980] = (200, 80, 70)
    labels = ("《Apex Legends》 | 哥斯拉", "Apex 英雄 | 哥斯拉")
    with patch.object(detector.reader, "read", side_effect=labels) as read:
        out["中英文活动标题只返回活动名，不带游戏品牌前缀"] = (
            [detector._pack_type(button_frame, button) for _ in labels] == ["哥斯拉", "哥斯拉"]
            and read.call_count == 2)
    with patch.object(detector.reader, "read", return_value=""):
        out["白边按钮仍在但少读一帧文字时保留选择"] = detector._chooser(button_frame, button) == Screen("chooser")
    with patch.object(detector.reader, "read", return_value="RESET"):
        out["白边按钮读到另一种操作时标记选择已变"] = detector._chooser(
            button_frame, button).selection_changed
    # 用手柄时按钮文字前面有按键图标，OCR 有时把它读成一个字符；多出两个字符、0 包照旧不认
    for label, quantity in (("开启2个", 2), ("A开启2个", 2), ("X開啟12", 12), ("AOPEN3PACKS", 3),
                            ("A开启0个", None), ("12开启3个", None)):
        texts = {"open-button": label}
        with patch.object(detector.reader, "read", side_effect=lambda name, *_a, **_kw: texts.get(name, "")):
            chosen = detector._chooser(button_frame, button)
        out[f"白边按钮读到 {label}：{'不认' if quantity is None else f'{quantity} 包'}"] = (
            chosen.quantity == quantity and chosen.selection_changed == (quantity is None))

    stacked = BLACK.copy()
    for start, y, count, color in ((1270, 1240, 9, (240, 240, 240)), (1270, 1265, 7, (40, 100, 220))):
        for x in range(start, start + count * 18, 18):
            stacked[y:y + 15, x:x + 11] = color
    for remaining, caption, expected in (
        ("刺余数", "APEX组合包", True), ("刺餘數", "APEX組合包", True), ("剩餘", "APEX組合包", True),
        ("REMAINING", "APEX PACK", True), ("刺余数", "商店", False), ("刺余数", "组合包", False),
        ("刺余数", "APEX", False), ("刺余数", "GET APEX PACKS", False), ("购买", "APEX组合包", False),
    ):
        labels = {"remaining": remaining, "apex": caption}
        with patch.object(detector.reader, "read", side_effect=lambda name, *_a, **_kw: labels[name]) as read:
            passed = detector._single(stacked) == expected
            out[f"单包库存行 {remaining}、标题 {caption}：{expected}"] = (
                passed and not detector._single(BLACK) and read.call_count == (1 if remaining == "购买" else 2))

    single = BLACK.copy()
    h, w = single.shape[:2]
    single[round(h * .53):round(h * .74), round(w * .40):round(w * .60)] = (50, 35, 185)
    for text, y in (("MYTHIC", .58), ("HEIRLOOM SHARDS", .65)):
        cv2.putText(single, text, (round(w * .41), round(h * y)), cv2.FONT_HERSHEY_SIMPLEX,
                    h / 1000, (255, 255, 255), max(1, round(h / 500)))
    engine = Mock(return_value=SimpleNamespace(txts=("HEIRLOOM", "SHARDS"), scores=(.94, .98)))
    detector = PackScreenDetector(engine)
    with patch.object(detector, "scores", return_value={"single": 1}):
        heirloom = detector.read(single)
        repeated = detector.read(single)
    out["单包神话横幅调用 Det + Rec，分框英语可合并，相同帧命中缓存"] = (
        heirloom == repeated == Screen("single", heirloom=True)
        and engine.call_count == 1 and not engine.call_args.kwargs)
    for label, score, expected in (("傳家寶碎片", .78, True), ("HEIRLOOM · SHARDS", .94, True),
                                   ("MYTHIC", .99, False), ("HEIRLOOM SHARDS", .77, False)):
        engine = Mock(return_value=SimpleNamespace(txts=(label,), scores=(score,)))
        detector = PackScreenDetector(engine)
        out[f"神话红色叠加文字核对 {label}（{score}）"] = (
            has_heirloom(single, "single", detector.reader, detector.cfg) == expected)

    batch = cv2.copyMakeBorder(BLACK, 0, 0, 440, 440, cv2.BORDER_CONSTANT)
    batch[1253:1382, 2730:3364] = (50, 35, 185)
    cv2.putText(batch, "HEIRLOOM SHARDS", (2970, 1325), cv2.FONT_HERSHEY_SIMPLEX,
                1.5, (255, 255, 255), 3)
    reader = Mock()
    reader.read.return_value = "传家宝碎片"
    cfg = load_packs_config()
    out["超宽批量奖励优先排除安全区，在右侧标题读碎片，空白跳过 OCR"] = (
        not has_heirloom(BLACK, "batch", reader, cfg)
        and has_heirloom(batch, "batch", reader, cfg)
        and reader.read.call_count == 1 and reader.read.call_args.args[0][:3] == ("heirloom", "batch", "edge"))


def real_sample_checks(out):
    if WISHLIST_SAMPLE.is_file():
        result = PackScreenDetector(ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)).read(load(WISHLIST_SAMPLE))
        out["真实 16:9 截图：设了心愿单、按钮下面有浅色底和黄字时，读出选择页、1 包、稀有"] = (
            (result.page, result.quantity, result.pack_type) == ("chooser", 1, "稀有"))
    else:
        print(f"  ⏭ 跳过心愿单截图：找不到 {WISHLIST_SAMPLE}")
    if GAMEPAD_SAMPLE.is_file():
        result = PackScreenDetector(ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)).read(load(GAMEPAD_SAMPLE))
        out["真实 16:11 手柄截图：按钮上有 Ⓐ 图标时，读出选择页、2 包、稀有"] = (
            result == Screen("chooser", 2, "稀有"))
    else:
        print(f"  ⏭ 跳过手柄截图：找不到 {GAMEPAD_SAMPLE}")
    if not SAMPLE.is_file():
        print(f"  ⏭ 跳过真实截图：找不到 {SAMPLE}（其他检查照常运行）")
        return
    engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
    result = PackScreenDetector(engine).read(load(SAMPLE))
    out["真实 4:3 截图：Evo 的 Det 与 Rec 实际运行，读出选择页、26 包、稀有"] = (
        (result.page, result.quantity, result.pack_type) == ("chooser", 26, "稀有")
        and engine.calls >= 3 and engine._engine.use_det and engine._engine.text_det is not None
        and engine._engine.use_rec)


def real_reward_checks(out):
    samples = {
        "batch12_2k_reward.png": ("batch", True),
        "single_epic_reward.png": ("single", False),
        "batch5_4x3_reward.png": ("batch", False),
        "batch50_21x9_reward.png": ("batch", False),
        "godzilla_2_reward.png": ("batch", False),
    }
    for name, (page, heirloom) in samples.items():
        path = REWARD_SAMPLES / name
        if not path.is_file():
            print(f"  ⏭ 跳过真实奖励截图：找不到 {path}")
            continue
        frame = load(path)
        engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
        detector = PackScreenDetector(engine)
        result = detector.read(frame)
        if heirloom:
            passed = (result == Screen(page, heirloom=True) and engine.calls > 0
                      and engine._engine.use_det and engine._engine.text_det is not None and engine._engine.use_rec)
        else:
            # 缩小的凭证可能没达到页面分类的最低尺寸，也直接检查奖励区域的颜色门槛。
            with patch.object(detector.reader, "read", side_effect=AssertionError("非传家宝调用了额外 OCR")):
                passed = not result.heirloom and not has_heirloom(frame, page, detector.reader, detector.cfg)
        out[f"真实奖励截图 {name}：传家宝标记为 {heirloom}"] = passed


def real_video_checks(out, folder):
    video = os.environ.get("EVO_PACK_REPLAY_VIDEO")
    if not video:
        print("  ⏭ 跳过真实录像：未指定 EVO_PACK_REPLAY_VIDEO")
        return
    origin = datetime(2026, 12, 3, 12)
    for name, mode in (("INTER_LINEAR", cv2.INTER_LINEAR), ("INTER_AREA", cv2.INTER_AREA)):
        cap = cv2.VideoCapture(video)
        try:
            if not cap.isOpened():
                raise ValueError(f"打不开开箱录像：{video}")
            fps = cap.get(cv2.CAP_PROP_FPS)
            root = folder / name
            engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
            logs = []
            with closing(storage.connect(root / "evo.db")) as conn:
                watcher = PackWatcher(engine, conn, logs.append, folder=root / "receipts",
                                      log_path=root / "packs.log")
                frame_number, due = 0, 0.0
                while cap.grab():
                    at = frame_number / fps
                    frame_number += 1
                    if at + 1e-9 < due:
                        continue
                    ok, frame = cap.retrieve()
                    if not ok:
                        raise ValueError(f"开箱录像第 {frame_number} 帧解码失败")
                    frame = cv2.resize(frame, (3142, 2160), interpolation=mode)
                    watcher.update(frame, origin + timedelta(seconds=at), tick=at)
                    due = at + watcher.wait
                watcher.finish(origin + timedelta(seconds=frame_number / fps))
                rows = [tuple(row) for row in conn.execute(
                    "SELECT quantity, pack_type, status, heirloom FROM pack_batches ORDER BY batch_id")]
            log = watcher.log_path.read_text(encoding="utf-8")
            det_rec = bool(engine.calls and engine._engine.use_det and engine._engine.text_det is not None
                           and engine._engine.use_rec)
            print(f"  {name} 3142×2160：{rows}，Det + Rec={det_rec}（{engine.calls} 次），evo.log {len(logs)} 行")
            out[f"真实 16:11 录像 {name} 写入一批 +1 稀有"] = (
                rows == [(1, "稀有", "confirmed", 0)] and log.count("已记账：+1 稀有") == 1 and det_rec and not logs)
        finally:
            cap.release()


def thin_crop_safety_checks(out, folder):
    """极扁白条（如 215×1、216×1、441×2）和 ResizeImgError 不应拖垮开箱观察器。"""
    class ResizeImgError(Exception):
        pass

    engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
    reader = LineReader(engine)
    no_crash = True
    for width, height in ((215, 1), (216, 1), (441, 2)):
        strip = np.full((height, width, 3), 255, dtype=np.uint8)
        if reader.read_suffixes(f"thin-{width}x{height}", strip) != []:
            no_crash = False
    out["极扁白条（215×1、216×1、441×2）经 LineReader 不触发 ResizeImgError"] = no_crash

    failing = LineReader(Mock(side_effect=ResizeImgError("resize_w or resize_h <= 0")))
    out["OCR 内部抛出 ResizeImgError 时局部降级为空读数"] = (
        failing.read_suffixes("fallback", np.full((12, 80, 3), 255, dtype=np.uint8)) == [])

    # 模拟坏帧之后，后续正常选择页与奖励页仍能入库确认。
    now = datetime(2026, 12, 11, 18, 16)
    frame = BLACK[::4, ::4].copy()
    logs = []
    with closing(storage.connect(folder / "thin-safety.db")) as conn:
        watcher = PackWatcher(engine, conn, logs.append, folder=folder / "thin-receipts",
                              log_path=folder / "thin-packs.log")
        watcher.detector.reader.read_suffixes("probe", np.full((1, 216, 3), 255, dtype=np.uint8))
        sequence = (
            (0.0, Screen("chooser", 1, "稀有")),
            (0.2, Screen("other")),
            (1.0, Screen("single")),
            (1.2, Screen("single")),
            (1.9, Screen("single")),
        )
        for at, screen in sequence:
            with patch.object(watcher.detector, "read", return_value=screen):
                watcher.update(frame, now + timedelta(seconds=at), tick=at)
        watcher.finish(now + timedelta(seconds=2.5))
        rows = [tuple(row) for row in conn.execute("SELECT quantity, pack_type, status FROM pack_batches")]
    out["极扁白条兜底后，后续正常开箱选择与奖励帧仍可核对记账"] = (
        rows == [(1, "稀有", "confirmed")] and not logs)


def main():
    print("开箱视觉、单行 OCR 和传家宝识别")
    out = {}
    folder = paths.DATA_DIR / "pack-vision-tests"
    folder.mkdir()
    vision_checks(out)
    thin_crop_safety_checks(out, folder)
    real_sample_checks(out)
    real_reward_checks(out)
    real_video_checks(out, folder)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
