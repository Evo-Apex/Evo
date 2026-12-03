"""开箱识别、计数、凭证落盘、数据库升级和面板操作。"""

import os
import re
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import quote

import cv2

import fake_game  # 先设临时数据目录
from fake_game import BLACK, FakeCamera, load, report, run_collect

import cloud_backup
import ocr
import pack_counter
import panel_app
import paths
import storage
from pack_counter import PackCounter, PackWatcher
from pack_vision import UNKNOWN, LineReader, PackScreenDetector, Screen, compact_text, find_button, save_receipt_webp

SAMPLE = fake_game.SHOTS / "packs" / "chooser-4x3.webp"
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
    button_frame[1200:1204, 1712:2180] = (65, 120, 215)
    hovered = find_button(button_frame)
    out["悬停橙边也能配对同样的暗底边"] = hovered is not None and hovered.orange
    detector = PackScreenDetector(Mock())
    with patch.object(detector.reader, "read", return_value=""):
        out["白边按钮仍在但少读一帧文字时保留选择"] = detector._chooser(button_frame, button) == Screen("chooser")
    with patch.object(detector.reader, "read", return_value="RESET"):
        out["白边按钮读到另一种操作时标记选择已变"] = detector._chooser(
            button_frame, button).selection_changed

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
        out[f"神话红色叠加文字核对 {label}（{score}）"] = (
            PackScreenDetector(engine)._has_heirloom(single, "single") == expected)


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
                passed = not result.heirloom and not detector._has_heirloom(frame, page)
        out[f"真实奖励截图 {name}：传家宝标记为 {heirloom}"] = passed


def real_sample_checks(out):
    if not SAMPLE.is_file():
        print(f"  ⏭ 跳过真实截图：找不到 {SAMPLE}（其他检查照常运行）")
        return
    engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
    result = PackScreenDetector(engine).read(load(SAMPLE))
    out["真实 4:3 截图：Evo 的 Det 与 Rec 实际运行，读出选择页、26 包、稀有"] = (
        (result.page, result.quantity, result.pack_type) == ("chooser", 26, "稀有")
        and engine.calls >= 3 and engine._engine.use_det and engine._engine.text_det is not None
        and engine._engine.use_rec)


def real_video_checks(out, folder):
    video = os.environ.get("EVO_PACK_REPLAY_VIDEO")
    if not video:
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


def counter_checks(out):
    def replay(*screens):
        counter = PackCounter()
        return [batch for i, screen in enumerate(screens)
                if (batch := counter.observe(screen, i / 10)) is not None]

    single, batch, animation, outside = (Screen(page) for page in ("single", "batch", "other", "outside"))
    start = Screen("chooser", 5, "史诗")
    hold = Screen("chooser", 5, "史诗", holding=True)
    result = replay(Screen("chooser", 1, "稀有"), animation, single, single, single)
    out["单包只记一次，沿用选择时的箱型"] = [(b.quantity, b.pack_type) for b in result] == [(1, "稀有")]
    result = replay(start, hold, animation, batch, batch, batch)
    out["多包长按、动画和两次奖励图对上才确认数量"] = (
        [(b.quantity, b.pack_type, b.status) for b in result] == [(5, "史诗", "confirmed")])
    event = "《Apex Legends》| 哥斯拉"
    result = replay(Screen("chooser", 2, event), Screen("chooser", None, UNKNOWN, holding=True),
                    animation, batch, batch)
    out["活动箱长按时数量暂时被遮挡，沿用近期选择和活动名"] = (
        [(b.quantity, b.pack_type) for b in result] == [(2, event)])
    hidden_hold = Screen("chooser", holding=True)
    quiet = Screen("chooser")
    counter = PackCounter()
    counter.observe(start, 0, "数量图")
    counter.observe(quiet, .30)
    counter.observe(quiet, .60)
    counter.observe(hidden_hold, .80)
    selected_at_hold = counter.locked
    counter.observe(quiet, 1.05)
    counter.observe(hidden_hold, 1.40)
    counter.observe(hidden_hold, 2.10)
    counter.observe(animation, 2.20)
    counter.observe(batch, 3.00)
    result = counter.observe(batch, 3.16)
    out["愿望清单无升级数量时，两次短暂漏读后仍锁住近期数量与凭证"] = (
        selected_at_hold is not None and selected_at_hold.frame == "数量图"
        and result is not None and (result.quantity, result.pack_type) == (5, "史诗")
        and counter.quantity_frame == "数量图")
    for label, interrupt, hold_at in (
        ("选择改变", Screen("chooser", selection_changed=True), .80),
        ("返回大厅或商店", outside, .80), ("离开选择页", animation, .80), ("数量过期", quiet, .90),
    ):
        counter = PackCounter()
        counter.observe(start, 0)
        counter.observe(interrupt, .40)
        counter.observe(hidden_hold, hold_at)
        out[f"愿望清单在{label}后不沿用数字"] = counter.locked is None
    out["Esc 返回大厅丢弃选择，只有动画时没有流水"] = not replay(start, hold, outside, animation)
    result = replay(start, hold, outside, animation, batch, batch)
    out["返回大厅后再看到奖励，不挪用已取消的数量"] = (
        [(b.quantity, b.pack_type, b.status) for b in result] == [(None, UNKNOWN, "pending")])
    result = replay(start, hold, batch, batch)
    out["跳过动画或只有奖励画面时留下待核对记录"] = (
        len(result) == 1 and result[0].status == "pending" and result[0].reason
        and replay(single, single)[0].status == "pending")
    shiny = Screen("single", heirloom=True)
    result = replay(Screen("chooser", 1, "稀有"), animation, shiny, single,
                    Screen("chooser", 1, "稀有"), animation, single, single)
    out["首帧识别到碎片就锁存标记，下一批独立判断"] = [b.heirloom for b in result] == [True, False]
    save = Mock()
    counter = PackCounter(save)
    for i, screen in enumerate((Screen("chooser", 1, "稀有"), animation, shiny, single)):
        counter.observe(screen, i / 10, f"frame-{i}")
    counter.observe(single, 1, "settled")
    out["奖励稳定后优先保留首帧的碎片凭证"] = (
        save.call_count == 1 and save.call_args.args[0].heirloom and save.call_args.args[1] == "frame-2"
        and not counter.reward_heirloom and counter.heirloom_frame is None)


def storage_checks(out, folder):
    db = folder / "upgrade.db"
    with closing(storage.connect(db)) as conn:
        storage.insert_match(conn, {"ended_at": "2026-11-01 20:00:00", "kills": 7})
        conn.executescript("DROP TABLE pack_batches; DROP TABLE pack_type_counts; PRAGMA user_version = 9;")
    with closing(storage.connect(db)) as conn:
        out["v9 升到 v10，保留原有对局并创建两张开箱表"] = (
            conn.execute("PRAGMA user_version").fetchone()[0] == 10
            and storage.get_match(conn, 1)["kills"] == 7 and storage.pack_summary(conn)["total"] == 0)
        out["简体、繁体、英语的稀有度归一，活动箱保留活动名"] = (
            [storage.normalize_pack_type(s) for s in ("稀有", " RARE ", "史詩", "epic", "傳說", "LEGENDARY", "测试活动箱")]
            == ["稀有", "稀有", "史诗", "史诗", "传说", "传说", "测试活动箱"])
        shared = "captures/packs/test.webp"
        rare = storage.insert_pack_batch(conn, 6, "rare", qty_shot=shared, reward_shot=shared)
        pending = storage.insert_pack_batch(conn, None, "史詩", status="pending", qty_shot=shared)
        storage.insert_pack_batch(conn, 8, "测试活动箱", source="manual")
        summary = storage.pack_summary(conn)
        out["已确认数量计入类型汇总，火花只累计三类，待核对数量留空"] = (
            (summary["total"], summary["spark_count"], summary["spark_remaining"], summary["pending_count"])
            == (14, 6, 494, 1)
            and storage.pack_type_options(conn) == ["稀有", "史诗", "传说", "测试活动箱"]
            and storage.query_pack_batches(conn, "epic", only_pending=True)[1] == 1)
        updated = storage.update_pack_batch(conn, pending, 4, "LEGENDARY")
        out["编辑时确认流水并刷新汇总，删除只返回无其他引用的凭证"] = (
            updated and storage.get_pack_batch(conn, pending)["edited"]
            and storage.pack_summary(conn)["spark_count"] == 10
            and storage.delete_pack_batch(conn, rare) == []
            and storage.delete_pack_batch(conn, pending) == [shared]
            and storage.pack_summary(conn)["total"] == 8)

    other = folder / "backup.db"
    stamp = "2026-11-02 12:00:00"
    with closing(storage.connect(db)) as conn:
        storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp)
    with closing(storage.connect(other)) as conn:
        storage.insert_pack_batch(conn, 2, "rare", recorded_at=stamp)
        storage.insert_pack_batch(conn, 3, "史詩", recorded_at=stamp)
    archive, _ = cloud_backup.make_archive(other)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", db)
        repeated = cloud_backup.merge("test-device", "2026-11-02", db)
    with closing(storage.connect(db)) as conn:
        summary = storage.pack_summary(conn)
        out["云备份合并去重，重复合并不重复计入火花汇总"] = (
            first["packs"] == 1 and repeated["packs"] == 0
            and summary["batch_count"] == 3 and summary["spark_count"] == 5 and summary["total"] == 13)
    with patch.object(cloud_backup, "merge", return_value=first):
        client = panel_app.app.test_client()
        reply = client.post("/account/merge", data={"token": panel_app.app.config["TOKEN"]},
                            headers={"X-Requested-With": "XMLHttpRequest"}).get_json()
        out["只合并开箱记录时，账户页也显示实际加进来的批数"] = (
            reply["ok"] and "1 批开箱记录" in reply["text"])

    same_second = folder / "same-second.db"
    with closing(storage.connect(same_second)) as conn:
        storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号一", qty_shot=shared)
        storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号二", heirloom=True)
    archive, _ = cloud_backup.make_archive(same_second)
    merged = folder / "merged.db"
    with closing(storage.connect(merged)):
        pass
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", merged)
        repeated = cloud_backup.merge("test-device", "2026-11-02", merged)
    with closing(storage.connect(merged)) as conn:
        rows = conn.execute("SELECT player_name, heirloom FROM pack_batches ORDER BY batch_id").fetchall()
        summary = storage.pack_summary(conn)
        out["同秒、同数量、同箱型的两批都写进空库，保留碎片，重复合并加零批"] = (
            (first["packs"], repeated["packs"]) == (2, 0)
            and [tuple(row) for row in rows] == [("同秒账号一", 0), ("同秒账号二", 1)]
            and (summary["total"], summary["spark_count"], summary["heirloom_count"]) == (4, 0, 1))

    with closing(storage.connect(same_second)) as conn:
        storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号一", qty_shot=shared)
    archive, _ = cloud_backup.make_archive(same_second)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", merged)
        repeated = cloud_backup.merge("test-device", "2026-11-02", merged)
    with closing(storage.connect(merged)) as conn:
        out["全字段相同的流水按出现次数补齐，已有一次、备份两次只增一批"] = (
            (first["packs"], repeated["packs"]) == (1, 0)
            and storage.pack_summary(conn)["batch_count"] == 3)


def pity_checks(out, folder):
    db = folder / "pity.db"
    stamp = "2026-12-02 20:00:00"
    with closing(storage.connect(db)) as conn:
        rare = storage.insert_pack_batch(conn, 100, "稀有", recorded_at=stamp)
        conn.execute("ALTER TABLE pack_batches DROP COLUMN heirloom")
    with closing(storage.connect(db)) as conn:
        before = storage.pack_summary(conn)
        out["已有 v10 数据库幂等补列，保留原记录与保底累计"] = (
            conn.execute("PRAGMA user_version").fetchone()[0] == 10
            and storage.get_pack_batch(conn, rare)["heirloom"] == 0
            and before["spark_count"] == before["spark_total"] == before["total"] == 100
            and before["heirloom_count"] == 0 and before["last_heirloom_at"] is None)
        drop = storage.insert_pack_batch(conn, 12, "稀有", recorded_at=stamp, heirloom=True)
        after = storage.pack_summary(conn)
        by_type = {row["pack_type"]: row["total"] for row in after["type_counts"]}
        out["确认碎片批次重置保底，出货批次 12 包仍计入历史累计和箱型汇总"] = (
            after["spark_count"] == after["spark_percent"] == 0 and after["spark_remaining"] == 500
            and after["spark_total"] == after["total"] == by_type["稀有"] == 112
            and after["batch_count"] == 2 and after["heirloom_count"] == 1 and after["last_heirloom_at"] == stamp)
        storage.insert_pack_batch(conn, 5, "rare", recorded_at=stamp)
        storage.insert_pack_batch(conn, 2, "哥斯拉活动箱", recorded_at=stamp)
        summary = storage.pack_summary(conn)
        out["同秒按批次编号排序，活动箱不影响新一轮保底"] = (
            summary["spark_count"] == 5 and summary["spark_remaining"] == 495 and summary["spark_percent"] == 1.0
            and summary["spark_total"] == 117 and summary["total"] == 119 and summary["heirloom_count"] == 1)
        pending = storage.insert_pack_batch(conn, None, "稀有", status="pending", heirloom=True)
        rows, count = storage.query_pack_batches(conn, only_heirloom=True)
        summary = storage.pack_summary(conn)
        out["待核对碎片可筛出，确认之前不参与保底重置"] = (
            count == 2 and {row["batch_id"] for row in rows} == {pending, drop}
            and summary["spark_count"] == 5 and summary["heirloom_count"] == 1 and summary["pending_count"] == 1)
        storage.update_pack_batch(conn, drop, 12, "稀有", heirloom=False)
        out["取消原标记立即恢复保底累计"] = storage.pack_summary(conn)["spark_count"] == 117
        storage.update_pack_batch(conn, drop, 12, "稀有", heirloom=True)
        earlier = storage.insert_pack_batch(conn, 3, "史诗", recorded_at="2026-12-01 20:00:00", heirloom=True)
        newer = storage.insert_pack_batch(conn, 8, "传说", recorded_at="2026-12-03 20:00:00", heirloom=True)
        storage.update_pack_batch(conn, newer, 8, "传说")
        out["编辑时省略标记则保留，较晚日期优先于批次编号"] = (
            earlier > drop and storage.get_pack_batch(conn, newer)["heirloom"] == 1
            and storage.pack_summary(conn)["last_heirloom_at"] == "2026-12-03 20:00:00")
        storage.delete_pack_batch(conn, newer)
        summary = storage.pack_summary(conn)
        out["删除最新碎片批次后按上一次碎片计算保底"] = (
            summary["last_heirloom_at"] == stamp and summary["heirloom_count"] == 2 and summary["spark_count"] == 5
            and summary["spark_total"] == 120 and summary["total"] == 122)


def watcher_checks(out, folder):
    now = datetime(2026, 12, 2, 20, 0)
    frame = BLACK[::4, ::4].copy()
    with closing(storage.connect(folder / "watch.db")) as conn:
        engine = ocr.LazyEngine(ocr.SMALL_CROP_PARAMS)
        logs = []
        watcher = PackWatcher(engine, conn, logs.append)
        with patch.object(watcher.detector, "read", wraps=watcher.detector.read) as read:
            for blocked in ({"in_match": True}, {"screen": "summary"}, {"screen": "xp"},
                            {"screen": "match_start"}, {"screen": "eliminated"}, {"seasons_showing": True},
                            {"screen": "lobby"}):
                watcher.update(frame, now, **blocked)
            out["对局、结算、赛季录入、已认出大厅时不进入开箱识别"] = read.call_count == 0 and not watcher.active
        watcher.update(BLACK, now)
        out["记录程序的开箱观察器不在空白画面加载 OCR"] = engine.loads == 0

        with patch.object(watcher.detector, "read", side_effect=(Screen("chooser", 1, "稀有"),
                          Screen("other"), Screen("single"), Screen("single"), Screen("single", heirloom=True),
                          Screen("single"))):
            for i in range(6):
                watcher.update(frame + i * 32, now + timedelta(seconds=i / 10),
                               player_name="测试账号" if i < 4 else "后来认出的账号")
                if i == 0:
                    out["选择页每 0.067 秒截一张"] = watcher.active and watcher.wait == 0.067
                elif i == 2:
                    out["开箱动画和奖励页每 0.16 秒截一张"] = watcher.active and watcher.wait == 0.16
        watcher.update(frame, now + timedelta(seconds=0.6), screen="summary")
        out["进入总结页后先交还截屏节奏，凭证等到有空时再写"] = not watcher.active and watcher.saved == 0
        watcher.finish(now + timedelta(seconds=1))
        watcher.finish(now + timedelta(seconds=2))
        row = storage.get_pack_batch(conn, 1)
        shots = [paths.data_absolute(row[key]) for key in ("qty_shot", "reward_shot")]
        out["结束采集时刷盘一次，写入识别时的账号和两张不同的 WebP 凭证"] = (
            row["quantity"] == 1 and row["player_name"] == "测试账号" and watcher.saved == 1
            and not watcher.active and shots[0] != shots[1]
            and all(p.parent == paths.CAPTURES_DIR / "packs" and p.read_bytes()[8:12] == b"WEBP" for p in shots))
        out["单包在奖励稳定期间识别到碎片，入库、保留可见帧并记录重置日志"] = (
            row["heirloom"] == 1 and storage.pack_summary(conn)["spark_count"] == 0
            and row["reward_shot"] == save_receipt_webp(frame + 128, watcher.folder))

        # 待核对场景：进入过开箱页但未稳读数字，仍应保留开箱前完整画面作为数量截图，并与奖励截图区分
        chooser_f = frame + 24
        reward_f = frame + 180
        with patch.object(watcher.detector, "read", side_effect=(Screen("chooser", None, "稀有"),
                          Screen("other"), Screen("batch"), Screen("batch"))):
            watcher.update(chooser_f, now + timedelta(seconds=10), player_name="测试账号")
            watcher.update(frame, now + timedelta(seconds=10.5), player_name="测试账号")
            watcher.update(reward_f, now + timedelta(seconds=11.0), player_name="测试账号")
            watcher.update(reward_f, now + timedelta(seconds=11.2), player_name="测试账号")
        watcher.finish(now + timedelta(seconds=12.0))
        pend = storage.get_pack_batch(conn, 2)
        p_shots = [paths.data_absolute(pend[key]) for key in ("qty_shot", "reward_shot")] if pend else []
        out["待核对批次同样保留开箱前数量截图与开箱后奖励截图，且两张不同"] = (
            pend is not None and pend["status"] == "pending" and pend["quantity"] is None
            and len(p_shots) == 2 and p_shots[0] != p_shots[1]
            and all(p.is_file() and p.read_bytes()[8:12] == b"WEBP" for p in p_shots))
        pack_log_text = watcher.log_path.read_text(encoding="utf-8") if watcher.log_path.is_file() else ""
        out["开箱日志单独写入 logs/packs.log，记录关键状态与入库且不污染主日志"] = (
            watcher.log_path == paths.LOG_DIR / "packs.log"
            and "开箱计数器已启动" in pack_log_text
            and "选择页 1 × 稀有" in pack_log_text
            and "识别到单包奖励页" in pack_log_text
            and "已记账：+1 稀有（单包，已确认，凭证：数量图+奖励图）" in pack_log_text
            and "待核对：" in pack_log_text
            and "开箱前的数量没有稳定读到" in pack_log_text
            and pack_log_text.count("开出传家宝碎片，保底进度已重置") == 1
            and not logs)

    screens = {"选择": Screen("chooser", 1, "稀有"), "动画": Screen("other"), "奖励": Screen("single")}
    for heirloom in (False, True):
        screens["奖励"] = Screen("single", heirloom=heirloom)
        log_path = paths.LOG_DIR / "packs.log"
        log_path.unlink(missing_ok=True)
        with patch.object(PackScreenDetector, "read", side_effect=lambda _: screens[FakeCamera.showing]):
            _, sleeps, log = run_collect(["选择", "动画", "奖励", "奖励"], lambda _: BLACK)
        with closing(storage.connect(fake_game.last_db)) as conn:
            row = storage.get_pack_batch(conn, 1)
        pack_log = log_path.read_text(encoding="utf-8")
        out[f"采集主循环回放（碎片={heirloom}）按画面切换间隔，开箱日志只写 packs.log"] = (
            sleeps == [("选择", 0.067), ("动画", 0.16), ("奖励", 0.16), ("奖励", 0.16)]
            and row is not None and (row["quantity"], row["heirloom"]) == (1, int(heirloom))
            and pack_log.count("已记账：+1 稀有") == 1
            and pack_log.count("开出传家宝碎片，保底进度已重置") == int(heirloom)
            and not any(word in line for line in log for word in ("开箱", "传家宝", "已记账", "奖励页")))

    with patch.object(PackScreenDetector, "read", side_effect=lambda _: screens[FakeCamera.showing]) as read:
        run_collect(["选择", "动画", "奖励", "缓存"], lambda name: None if name == "缓存" else BLACK)
    with closing(storage.connect(fake_game.last_db)) as conn:
        out["沿用一次缓存奖励图不会满足两张新帧的核对条件"] = (
            read.call_count == 3 and storage.get_pack_batch(conn, 1) is None)


def late_heirloom_checks(out, folder):
    now = datetime(2026, 12, 2, 20, 0)
    frame = BLACK[::16, ::16].copy()
    chooser = Screen("chooser", 1, "稀有")
    animation = Screen("other")
    reward = Screen("single")
    shiny = Screen("single", heirloom=True)
    reset = "开出传家宝碎片，保底进度已重置"
    logs = []

    def observe(watcher, at, page, level=0):
        with patch.object(watcher.detector, "read", return_value=page):
            watcher.update(frame + level, now + timedelta(seconds=at), tick=at)

    def save_normal_reward(watcher, start=0):
        for at, page in ((0, chooser), (.16, animation), (1.00, reward), (1.20, reward), (1.80, reward)):
            observe(watcher, start + at, page, 32)

    log_path = folder / "late-packs.log"
    with closing(storage.connect(folder / "late-heirloom.db")) as conn:
        watcher = PackWatcher(None, conn, logs.append, log_path=log_path)
        earlier = storage.insert_pack_batch(conn, 7, "稀有", recorded_at=now)
        save_normal_reward(watcher)
        batch_id = earlier + 1
        before = storage.get_pack_batch(conn, batch_id)
        previous_pity = storage.pack_summary(conn)["spark_count"]
        observe(watcher, 2.00, shiny, 96)
        observe(watcher, 2.20, shiny, 192)
        after = storage.get_pack_batch(conn, batch_id)
        shot = paths.data_absolute(after["reward_shot"])
        summary = storage.pack_summary(conn)
        out["1.80 秒已入库，2.00 秒只补记这一批并换成首张碎片 WebP，2.20 秒不重复写"] = (
            before["heirloom"] == 0 and previous_pity == 8
            and after["heirloom"] == 1 and after["reward_shot"] != before["reward_shot"]
            and after["reward_shot"] == save_receipt_webp(frame + 96, watcher.folder)
            and shot.read_bytes()[8:12] == b"WEBP" and storage.get_pack_batch(conn, earlier)["heirloom"] == 0
            and (summary["batch_count"], summary["spark_count"], summary["total"], summary["heirloom_count"])
            == (2, 0, 8, 1) and log_path.read_text(encoding="utf-8").count(reset) == 1 and not logs)

        save_normal_reward(watcher, start=10)
        stale_batch_id = batch_id + 1
        observe(watcher, 12.00, chooser)
        observe(watcher, 12.16, animation)
        observe(watcher, 13.00, shiny, 128)
        observe(watcher, 13.20, shiny, 128)
        observe(watcher, 13.80, shiny, 128)
        out["下一批的碎片只写到下一批"] = (
            storage.get_pack_batch(conn, stale_batch_id)["heirloom"] == 0
            and storage.get_pack_batch(conn, stale_batch_id + 1)["heirloom"] == 1)

    for label, leave in (
        ("进入选择页", lambda watcher: observe(watcher, 1.90, chooser)),
        ("进入其他画面", lambda watcher: observe(watcher, 1.90, animation)),
        ("返回大厅或商店", lambda watcher: observe(watcher, 1.90, Screen("outside"))),
        ("取消新选择", lambda watcher: (
            observe(watcher, 1.85, chooser), observe(watcher, 1.90, Screen("outside")))),
        ("中断采集", lambda watcher: watcher.update(frame, now, in_match=True)),
        ("结束采集", lambda watcher: watcher.finish(now)),
    ):
        with closing(storage.connect(":memory:")) as conn:
            watcher = PackWatcher(None, conn, logs.append, log_path=log_path)
            save_normal_reward(watcher)
            before = storage.get_pack_batch(conn, 1)
            leave(watcher)
            observe(watcher, 2.00, shiny, 224)
            observe(watcher, 2.20, shiny, 224)
            out[f"{label}后再见碎片，不修改上一批"] = (
                before is not None and storage.get_pack_batch(conn, 1) == before and not logs)


def pack_log_rotation_checks(out, folder):
    now = datetime(2026, 12, 2, 20, 0)
    later = datetime(2026, 12, 2, 20, 0, 0, 345678)
    log_path = folder / "locked-packs.log"
    log_path.write_text("原日志\n", encoding="utf-8")
    for idx in (1, 2, 3):
        log_path.with_name(f"{log_path.name}.{idx}").write_text(f"旧归档{idx}\n", encoding="utf-8")
    real_replace = Path.replace

    def lock_active(self, target):
        if self == log_path:
            raise PermissionError("日志正在被跟读")
        return real_replace(self, target)

    with patch.object(pack_counter, "PACK_LOG_MAX_BYTES", 1), \
         patch.object(Path, "replace", lock_active):
        pack_counter._append_pack_log(log_path, now, "当前消息1")
        pack_counter._append_pack_log(log_path, later, "当前消息2")
    out["Windows 锁住活动日志轮转时仍追加当前消息且不误删旧归档（含毫秒时间戳）"] = (
        log_path.read_text(encoding="utf-8").splitlines() == [
            "原日志", "2026-12-02 20:00:00.000 当前消息1", "2026-12-02 20:00:00.345 当前消息2",
        ]
        and all(log_path.with_name(f"{log_path.name}.{idx}").read_text(encoding="utf-8") == f"旧归档{idx}\n"
                for idx in (1, 2, 3)))

    # 换箱型时不能沿用上一箱型的数量
    counter = PackCounter()
    seq = [
        (0.0, Screen("chooser", 5, "稀有")),
        (0.1, Screen("chooser", None, "史诗")),
        (0.2, Screen("chooser", None, "史诗", holding=True)),
        (0.3, Screen("other")),
        (0.4, Screen("batch")),
        (0.5, Screen("batch")),
    ]
    found = [b for t, s in seq if (b := counter.observe(s, t)) is not None]
    out["换箱型时按钮数字漏读会清掉旧数量，落为待核对史诗而非沿用 5 稀有"] = (
        len(found) == 1 and found[0].status == "pending"
        and found[0].quantity is None and found[0].pack_type == "史诗")

    # 云合并：补记碎片/确认后合入旧备份不重复；同秒部分重叠保底顺序不乱
    old_bak = folder / "old-pack-bak.db"
    cur_db = folder / "cur-pack.db"
    t_same = "2026-12-02 21:00:00"
    with closing(storage.connect(old_bak)) as src:
        storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q1.webp", reward_shot="r1.webp")
        storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q2.webp", reward_shot="r2.webp")
        storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q3.webp", reward_shot="r3.webp", heirloom=False)
        storage.insert_pack_batch(src, None, "稀有", status="pending", recorded_at="2026-12-02 21:01:00", player_name="A", qty_shot="q4.webp", reward_shot="r4.webp")
    with closing(storage.connect(cur_db)) as dst:
        # 本地已有同秒最后一批（且本地已补记碎片），以及已确认的 q4
        storage.insert_pack_batch(dst, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q3.webp", reward_shot="r3-heirloom.webp", heirloom=True)
        storage.insert_pack_batch(dst, 2, "稀有", status="confirmed", recorded_at="2026-12-02 21:01:00", player_name="A", qty_shot="q4.webp", reward_shot="r4.webp")
    archive, _ = cloud_backup.make_archive(old_bak)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        merged = cloud_backup.merge("test-device", "2026-12-02", cur_db)
        merged_again = cloud_backup.merge("test-device", "2026-12-02", cur_db)
    with closing(storage.connect(cur_db)) as dst:
        s = storage.pack_summary(dst)
    out["云合并跳过旧备份的已核对/已标碎片批次，同秒补入较早批次仍保持保底顺序"] = (
        merged["packs"] == 2 and merged_again["packs"] == 0
        and (s["batch_count"], s["total"], s["pending_count"], s["heirloom_count"], s["spark_count"]) == (4, 77, 0, 1, 2))

    # 保存异常时也只写 packs.log，不污染主日志
    err_log = folder / "err-packs.log"
    main_logs = []
    with closing(storage.connect(":memory:")) as conn:
        watcher = PackWatcher(None, conn, main_logs.append, log_path=err_log)
        with patch.object(watcher.counter, "finish", side_effect=OSError("磁盘只读")):
            watcher.finish(now)
    out["保存开箱记录异常也只写 packs.log，不向主日志发送开箱行"] = (
        "保存开箱记录失败：磁盘只读" in err_log.read_text(encoding="utf-8") and not main_logs)


def panel_checks(out, folder):
    db = folder / storage.DB_PATH.name
    frame = BLACK[:24, :48]
    shots_dir = paths.CAPTURES_DIR / "packs"
    qty = save_receipt_webp(frame, shots_dir)
    reward = save_receipt_webp(frame + 50, shots_dir)
    outside = paths.CAPTURES_DIR / "outside.webp"
    outside.write_bytes(paths.data_absolute(qty).read_bytes())
    with closing(storage.connect(db)) as conn:
        pending = storage.insert_pack_batch(conn, None, "史詩", status="pending", qty_shot=qty, reward_shot=reward)
        shared = storage.insert_pack_batch(conn, 1, "稀有", qty_shot=qty)
        unsafe = storage.insert_pack_batch(conn, 1, "稀有", qty_shot="captures/packs/../outside.webp")
        for _ in range(19):
            storage.insert_pack_batch(conn, 1, "史诗")
    with patch.dict(panel_app.app.config, DB=db, TESTING=True):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        response = client.get("/packs")
        html = response.get_data(as_text=True)
        out["开箱页渲染 Evo 卡片、火花进度、筛选和原生弹窗，每页 20 批"] = (
            response.status_code == 200 and len(re.findall(r'id="pack-\d+"', html)) == 20
            and all(label in html for label in ("开箱 · Evo", "火花保底进度", "开箱概览", "箱型分类统计",
                                                "开箱记录", 'id="pack-manual-dialog"', 'id="pack-shot-dialog"',
                                                'href="/packs?pending=1"', 'href="/packs?page=2"')))
        toggle_links = re.findall(r'class="detail-toggle" href="([^"]+)"', html)
        out["详情链接保留普通导航，脚本原地更新表体和地址"] = (
            len(toggle_links) == 20 and all(url.startswith("/packs?open=") and "#" not in url for url in toggle_links)
            and all(code in html for code in ('fetch(link.href, { credentials: "same-origin" })',
                                             'querySelector(".packs-table tbody")',
                                             "table.tBodies[0].replaceWith(tbody)",
                                             'history.replaceState(null, "", link.href)')))
        html = client.get(f"/packs?type=epic&pending=1&open={pending}").get_data(as_text=True)
        out["箱型与待核对筛选可叠加，展开待核对记录能看两张截图和确认表单"] = (
            len(re.findall(r'id="pack-\d+"', html)) == 1
            and 'class="detail-row"' in html and "确认保存" in html
            and f'/packs/shot/{pending}/qty' in html and f'/packs/shot/{pending}/reward' in html)
        filtered_url = f"/packs?type={quote('史诗')}&amp;pending=1"
        out["收起链接和核对表单返回地址都没有跳转锚点"] = (
            f'class="detail-toggle" href="{filtered_url}" aria-expanded="true"' in html
            and html.count(f'name="next" value="{filtered_url}&amp;open={pending}"') == 2
            and not re.search(r'#pack-\d+', html))
        out["过大页码回到最后一页"] = (
            len(re.findall(r'id="pack-\d+"', client.get("/packs?page=999999999999999999999").text)) == 2)
        fields = {"quantity": "3", "pack_type": "", "custom_type": "活动箱", "next": "/packs?pending=1"}
        denied = client.post("/packs/manual", data=fields)
        manual = client.post("/packs/manual", data={**fields, "token": token})
        invalid = client.post("/packs/manual", data={**fields, "token": token, "quantity": "10000",
                                                     "next": "//another.host/packs"})
        out["手动补记检查 CSRF、数量范围和返回地址"] = (
            denied.status_code == 403 and manual.status_code == 302 and manual.location == "/packs?pending=1"
            and invalid.status_code == 302 and invalid.location == "/packs")
        edit = client.post(f"/packs/{pending}/edit", data={"quantity": "4", "pack_type": "LEGENDARY", "token": token})
        with closing(storage.connect(db)) as conn:
            rows, total = storage.query_pack_batches(conn, "活动箱")
            row = storage.get_pack_batch(conn, pending)
            out["补记生成手动已确认批次，编辑能确认原待核对记录"] = (
                total == 1 and rows[0]["source"] == "manual" and rows[0]["status"] == "confirmed"
                and edit.status_code == 302 and (row["pack_type"], row["quantity"], row["status"]) == ("传说", 4, "confirmed"))
        with client.get(f"/packs/shot/{pending}/qty") as preview:
            out["凭证返回 WebP，越界路径和非法截图类型返回 404"] = (
                preview.status_code == 200 and preview.mimetype == "image/webp" and preview.data[8:12] == b"WEBP"
                and client.get(f"/packs/shot/{unsafe}/qty").status_code == 404
                and client.get(f"/packs/shot/{pending}/other").status_code == 404)
        deleted = client.post(f"/packs/{pending}/delete", data={"token": token})
        out["删除只清理无其他引用的截图，保留共用截图"] = (
            deleted.status_code == 302 and paths.data_absolute(qty).is_file()
            and not paths.data_absolute(reward).exists()
            and client.get(f"/packs/shot/{pending}/qty").status_code == 404)
        client.post(f"/packs/{shared}/delete", data={"token": token})
        client.post(f"/packs/{unsafe}/delete", data={"token": token})
        out["最后一条引用删除后清理 WebP，越界文件不被删除"] = (
            not paths.data_absolute(qty).exists() and outside.is_file())

        fields = {"quantity": "2", "pack_type": "稀有", "heirloom": "1", "token": token, "next": "/packs?heirloom=1"}
        manual = client.post("/packs/manual", data=fields)
        with closing(storage.connect(db)) as conn:
            rows, count = storage.query_pack_batches(conn, only_heirloom=True)
            drop = rows[0]["batch_id"]
        html = client.get("/packs?heirloom=1&pending=1").text
        out["手动标记生效，传家宝单独筛选并标出红色行、碎片徽标与重置说明"] = (
            manual.status_code == 302 and manual.location == "/packs?heirloom=1" and count == 1
            and re.findall(r'id="pack-(\d+)"', html) == [str(drop)]
            and all(label in html for label in ('class="pack-row heirloom"', '<span class="tag-heirloom">传家宝碎片</span>',
                                                '已出 1 次传家宝', '后已重置保底 · 历史累计常规箱',
                                                'href="/packs?heirloom=1" class="on"')))
        html = client.get(f"/packs?heirloom=1&open={drop}").text
        out["详情表单预勾选碎片，手动表单的同一选项默认不勾选"] = (
            html.count('name="heirloom" value="1"') == 2 and html.count('name="heirloom" value="1" checked') == 1)
        edit = client.post(f"/packs/{drop}/edit", data={key: value for key, value in fields.items() if key != "heirloom"})
        out["详情取消勾选后从传家宝筛选消失"] = (
            edit.status_code == 302 and "没有符合条件的开箱记录" in client.get(edit.location).text)
        edit = client.post(f"/packs/{drop}/edit", data=fields)
        out["详情重新勾选立即恢复传家宝标记"] = (
            edit.status_code == 302 and f'id="pack-{drop}"' in client.get(edit.location).text)


def main():
    print("开箱计数（识别、状态机、入库、面板）")
    out = {}
    folder = paths.DATA_DIR / "packs-tests"
    folder.mkdir()
    vision_checks(out)
    counter_checks(out)
    storage_checks(out, folder)
    pity_checks(out, folder)
    watcher_checks(out, folder)
    late_heirloom_checks(out, folder)
    pack_log_rotation_checks(out, folder)
    panel_checks(out, folder)
    real_sample_checks(out)
    real_reward_checks(out)
    real_video_checks(out, folder)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
