"""记录程序（live_collect）存总结页：截图存不下时这一局照样记着、不连累记录进程；补全过的局读队友用哪一帧。

- 第一次存一局时截图存不下（磁盘满，OSError 28，用 mock.patch("live_collect.save_png") 模拟）：
  这一局照样入库、各项读数照样存，evidence_path 换成空（不然战绩页按它去找一个不存在的文件，显示坏图标）
- 同一页又读到、补全数字时（只有没读全的局才会走到这里，见 SummaryWatcher._upgrade_if_same_page）
  补的那张截图也存不下：补上的名次照样写进库、编号不变、不多存一局，异常不再冲出主循环
- 截图没存下时把写了一半的文件删掉，磁盘上不留一个坏图标
- 补全过的局读队友、名字（catch_up）：先读补全时那一帧，先前存下的那一帧当 fallback 补没读准的项（2026-12-06）；
  没补全过的局只读存下的那一帧；补全前已经读过队友的局不再重读。用真截图读的那一半在 test_teammates.py

直接调 SummaryWatcher 存一局（假的引擎、假的 PostMatch），不读真截图：维护者电脑上没有 captures/ 也能跑。

运行：python tests/test_live_collect.py
"""

from datetime import datetime, timedelta
from unittest import mock

import numpy as np

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import live_collect
import storage
from paths import DATA_DIR, data_absolute

WHEN = datetime(2026, 12, 6, 21, 30, 0)
FRAME = np.zeros((40, 40, 3), np.uint8)
NO_SPACE = OSError(28, "No space left on device")


class FakePost:
    """假的 PostMatch：只记下存了哪一局（_same_round_recent 要看 post.match_id）。"""

    def __init__(self):
        self.info, self.match_id = {}, None
        self.saved, self.upgraded = [], []

    def on_summary_saved(self, match_id, values, when):
        self.saved.append(match_id)
        self.match_id = match_id

    def on_summary_upgraded(self, match_id, values, when):
        self.upgraded.append(match_id)

    def on_champion(self, *args, **kwargs):
        pass

    def on_summary_mode(self, *args, **kwargs):
        pass

    def on_summary_later(self, match_id, when, mates, name, champion):
        self.later = (match_id, mates, name)


def read(name, label, value):
    """一项读数（形状和 summary_page.read_field 返回的一样，识别引擎那一步跳过）。"""
    return {"name": name, "label": label, "value": value, "raw": "", "score": 0.9, "ms": 1.0,
            "status": "ok" if value is not None else "not_found"}


def results(placement=8, squad=3, kills=3, damage=688, survival="16:03", revives=0, respawns=0):
    """一张总结页上读到的各项：默认是读全了的一局（第 8 名、3 杀、688 伤害）。"""
    return {
        "placement": read("placement", "名次", placement),
        "squad_kills": read("squad_kills", "小队总击杀", squad),
        "kda": read("kda", "击杀/助攻/击倒", (kills, 1, 2) if kills is not None else None),
        "damage": read("damage", "伤害", damage),
        "survival_time": read("survival_time", "生存时间", survival),
        "revives": read("revives", "急救", revives),
        "respawns": read("respawns", "重生", respawns),
    }


def watcher(name, names=None):
    """一个往临时文件夹里记的 SummaryWatcher → (watcher, 数据库连接, 假 PostMatch, 日志列表)。"""
    folder = DATA_DIR / "live-collect-test" / name
    folder.mkdir(parents=True, exist_ok=True)
    conn = storage.connect(folder / "test.db")
    log = []
    post = FakePost()
    return live_collect.SummaryWatcher(None, {}, conn, post, folder, log.append, 10.0, names), conn, post, log


OLD, NEW = np.full((40, 40, 3), 1, np.uint8), np.full((40, 40, 3), 2, np.uint8)  # 先存下的那一帧、补全时那一帧


class FakeNames:
    """假的读名字（PlayerNameReader）：只在 known 那一帧上读得到（按像素认帧：存下时会复制一份）；记下在哪几帧上读过。"""

    def __init__(self, known):
        self.known, self.read_on = int(known[0, 0, 0]), []

    def read(self, frame, kind, *, pixel_roi=None):
        self.read_on.append(int(frame[0, 0, 0]))
        return ("自己", 1.0) if self.read_on[-1] == self.known else None


def mates_spy():
    """替换 live_collect.read_teammates：记下每次读的是哪一帧、fallback 是哪一帧（没有记 None）。"""
    calls = []

    def fake(engine, frame, cfg, mode=None, fallback=None, *, roi_overrides=None):
        calls.append((int(frame[0, 0, 0]), None if fallback is None else int(fallback[0, 0, 0])))
        return []
    return calls, fake


def newer_frame_checks():
    """补全过的局：读队友、名字时先读补全时那一帧，先前那一帧补没读准的。"""
    out = {}
    # 补全过：第一次名次没滑进来就切走，4 秒后切回来补全；补全时那一帧上自己的名字没读到（只在先前那一帧上读得到）
    names = FakeNames(known=OLD)
    shot, conn, post, log = watcher("newer-frame", names)
    calls, fake = mates_spy()
    with mock.patch("live_collect.read_teammates", fake):
        shot._record(results(placement=None), ["名次：没读到（OCR 原文：无）"], OLD, WHEN)
        shot._record(results(), [], NEW, WHEN + timedelta(seconds=4))
        shot.catch_up()
    out["补全过的局：读队友用补全时那一帧，先前那一帧当 fallback 补没读准的项"] = calls == [(2, 1)]
    out[f"补全过的局：名字先读补全时那一帧，没读到再读先前那一帧（读过 {names.read_on}）"] = (
        names.read_on == [2, 1] and post.later[2] == "自己" and shot.name_reads == 2)
    conn.close()

    # 没补全过：只读存下的那一帧，名字读到了就不再读别的
    names = FakeNames(known=OLD)
    shot, conn, post, log = watcher("no-upgrade", names)
    calls, fake = mates_spy()
    with mock.patch("live_collect.read_teammates", fake):
        shot._record(results(), [], OLD, WHEN)
        shot.catch_up()
    out["没补全过的局：只读存下的那一帧，没有 fallback"] = calls == [(1, None)]
    out["没补全过的局：名字只读一次"] = names.read_on == [1] and shot.name_reads == 1
    conn.close()

    # 补全前已经读过队友（比如回过大厅又在大厅里打开这一局）：补全不会让它再读一次
    shot, conn, post, log = watcher("already-read")
    calls, fake = mates_spy()
    with mock.patch("live_collect.read_teammates", fake):
        shot._record(results(placement=None), ["名次：没读到（OCR 原文：无）"], OLD, WHEN)
        shot.catch_up()
        shot._record(results(), [], NEW, WHEN + timedelta(seconds=4))
        shot.catch_up()
    out["补全前已经读过队友的局：补全以后不再重读"] = calls == [(1, None)] and post.upgraded == post.saved
    conn.close()
    return out


def disk_full_checks():
    """第一次存一局时截图存不下：这一局照样入库。"""
    shot, conn, post, log = watcher("disk-full")
    crashed = None
    with mock.patch("live_collect.save_png", side_effect=NO_SPACE):
        try:
            shot._record(results(), [], FRAME, WHEN)
        except OSError as e:  # 改坏了的话这里会接住，报 ❌ 而不是让整组测试崩掉
            crashed = e
    row = storage.get_match(conn, post.saved[0]) if post.saved else None
    readings = conn.execute("SELECT COUNT(*) FROM readings WHERE match_id = ?",
                            (post.saved[0],)).fetchone()[0] if post.saved else 0
    out = {
        f"截图存不下（磁盘满）：这一局照样入库，数字都在（{crashed or '没抛异常'}）":
            crashed is None and row is not None and (row["placement"], row["damage"]) == (8, 688),
        "截图存不下：各项读数照样存进 readings": readings > 0,
        "截图存不下：evidence_path 为空（战绩页不显示坏图标）": row is not None and row["evidence_path"] is None,
        "截图存不下：日志写清这次没存下，不再承诺同一页再读到时还会试一次":
            any("截图没存下" in line for line in log) and not any("还会再试一次" in line for line in log),
    }
    conn.close()
    return out


def catch_up_checks():
    """同一页又读到、补全数字时截图存不下：补上的项照样写进库。"""
    shot, conn, post, log = watcher("retry-disk-full")
    shot._record(results(placement=None), ["名次：没读到（OCR 原文：无）"], FRAME, WHEN)  # 第一次：名次没滑进来，待确认
    match_id = post.saved[0]
    first = storage.get_match(conn, match_id)
    image = data_absolute(first["evidence_path"]) if first["evidence_path"] else None
    crashed = None
    with mock.patch("live_collect.save_png", side_effect=NO_SPACE):  # 名次滑进来了，补全时磁盘满
        try:
            shot._record(results(), [], FRAME, WHEN + timedelta(seconds=3))
        except OSError as e:
            crashed = e
    row = storage.get_match(conn, match_id)
    out = {
        f"补全时截图存不下：补上的名次照样写进库，编号不变、不多存一局（{crashed or '没抛异常'}）":
            crashed is None and len(post.saved) == 1 and post.upgraded == [match_id]
            and (row["placement"], row["needs_review"]) == (8, 0),
        "补全时截图存不下：没存下的截图位置清空（第一次存下的位置不为空）":
            first["evidence_path"] is not None and row["evidence_path"] is None,
        "补全时截图存不下：写了一半的文件删掉，磁盘上不留坏图标": image is not None and not image.is_file(),
        "补全时截图存不下：日志记了一行": any("补全时" in line and "截图没存下" in line for line in log),
    }
    conn.close()
    return out


def snapshot_checks():
    """同一块采集缓冲反复写入，留给退出、补读的像素仍来自取样时。"""
    out = {}
    frame = OLD.copy()
    cfg = {"screens": {s: {"label": s} for s in ("lobby", "champion", "xp", "eliminated")}}
    post = mock.Mock()
    screen = live_collect.ScreenWatcher(None, cfg, {}, {}, {}, post, DATA_DIR, lambda _: None, keep_all=False)
    screen.update("lobby", frame, WHEN)
    screen.update("lobby", frame, WHEN)
    out["不留全部截图时大厅照常轮询，不留整图"] = (
        screen.frames == 2 and screen.last is None and post.finish.call_count == 1)
    tries = [{"placement": None, "raw": ""}, {"placement": 5, "score": 0.9}]
    with mock.patch("live_collect.read_eliminated", side_effect=tries):
        screen.update("eliminated", frame, WHEN)
        screen.update("eliminated", frame, WHEN)
    out["淘汰页像素相同也继续尝试读名次"] = post.on_eliminated.call_count == 1 and screen.placement == 5
    screen.update("champion", frame, WHEN)
    screen.update(None, None, WHEN)
    out["没有末帧副本也正常记录冠军、离开页面"] = post.on_champion.call_count == 1 and screen.last is None

    with mock.patch("live_collect._shot", return_value=True) as save:
        screen.keep_all = True
        screen.update("lobby", frame, WHEN)
        screen.update("lobby", frame, WHEN)
        frame.fill(2)
        screen.update(None, None, WHEN)
        out["保留全部时进入、离开各存一次，离开后释放末帧"] = (
            save.call_count == 2 and np.array_equal(save.call_args.args[1], OLD) and screen.last is None)

        screen.keep_all = False
        screen.busy = lambda: True
        with mock.patch.object(screen, "_watch_xp"):
            screen.update("xp", frame, WHEN)
        frame.fill(3)
        screen.update(None, None, WHEN)
        screen.busy = lambda: False
        with mock.patch("live_collect.read_xp", return_value=({}, [])) as read_xp:
            screen.update(None, None, WHEN)
        out["经验页只见一帧，仍可在无图时补读原图"] = (
            read_xp.call_count == 1 and np.array_equal(read_xp.call_args.args[1], NEW) and screen.held is None)

    summary, conn, post, _ = watcher("deferred-copy")
    readings = [(results(placement=None), ["名次未读全"]), (results(), []), (results(), [])]
    with mock.patch("live_collect.read_summary", side_effect=readings):
        frame.fill(1)
        summary.update(True, frame, WHEN)
        first = summary.visit["best"][3]
        frame.fill(2)
        summary.update(False, None, WHEN)
        summary.update(True, frame, WHEN + timedelta(seconds=1))
        summary.update(True, frame, WHEN + timedelta(seconds=2))
        frame.fill(3)
        job = summary.later[0]
        out["总结页补读复用已独立保存的两张整图，补全帧和原帧互不覆盖"] = (
            job["frame"] is summary.visit["best"][3] and job["fallback"] is first
            and np.array_equal(job["frame"], NEW) and np.array_equal(first, OLD)
            and post.saved == post.upgraded and len(post.saved) == 1)
    conn.close()
    # 第一张读到更多非关键项，但实际存的是后面连续两张稳定时的末帧。
    summary, conn, _, _ = watcher("deferred-stable")
    readings = [(results(), []), (results(revives=None), []), (results(revives=None), [])]
    with mock.patch("live_collect.read_summary", side_effect=readings):
        for pixel in (1, 2, 3):
            frame.fill(pixel)
            summary.update(True, frame, WHEN)
        frame.fill(4)
        out["稳定帧和已存最佳帧不同时，补读仍使用稳定帧的独立副本"] = (
            np.array_equal(summary.visit["best"][3], OLD) and np.all(summary.later[0]["frame"] == 3))
    conn.close()
    return out


def classify_checks():
    """画面没变（截屏沿用上一张）且上下文未变时复用上次结论，直接返回 (结论, 已有结论, 是否复用)。"""
    out = {}

    class Feed:
        def __init__(self, fresh):
            self.fresh = fresh

    calls = []

    def detect(frame):
        calls.append(frame)
        return "lobby"

    first = live_collect.classify(Feed(False), False, None, detect, "第一帧", context=("zh", 0), last_context=None)
    out[f"还没有结论时：即使不是新画面也认一次（{first}）"] = first == ("lobby", True, False) and len(calls) == 1
    again = live_collect.classify(Feed(False), True, "lobby", detect, "同一帧", context=("zh", 0), last_context=("zh", 0))
    out[f"画面和上下文都没变：复用上次结论（{again}）"] = again == ("lobby", True, True) and len(calls) == 1
    fresh = live_collect.classify(Feed(True), True, "lobby", detect, "新帧", context=("zh", 0), last_context=("zh", 0))
    out[f"有新画面：重新认（{fresh}）"] = fresh == ("lobby", True, False) and len(calls) == 2
    changed = live_collect.classify(Feed(False), True, "lobby", detect, "校准后帧",
                                    context=("zh", 1), last_context=("zh", 0))
    out[f"静态帧上下文变更：缓存失效并重跑（{changed}）"] = changed == ("lobby", True, False) and len(calls) == 3
    return out


def collect_hotpath_checks():
    """真实 collect() 契约：存活吃鸡奇数首帧不跳过冠军横幅，退出 gc 时 detector 无强引用残留。"""
    import gc
    import inspect
    import threading
    import weakref

    import screens

    out = {}
    blank = np.full((1440, 2560, 3), 24, np.uint8)
    sequence = ["开局", "存活", "冠军", "大厅", None, None, "大厅", "大厅"]
    stop = threading.Event()
    state = {"showing": None, "detector_alive_at_gc": None}
    detect_calls = []
    detector_ref = None
    real_game_screens = screens.GameScreens
    real_gc_collect = gc.collect

    class FakeCam:
        width, height, method, label = 2560, 1440, "dxcam", "dxcam"
        dark = None

        def __init__(self, _log):
            self.i = 0

        def grab(self, new_frame_only=True):
            state["showing"] = sequence[self.i]
            self.i += 1
            state["frame"] = self.i
            if self.i == len(sequence):
                stop.set()
            return blank if state["showing"] is not None else None

        def summary(self):
            return "dxcam"

        def release(self):
            pass

    class FakeClock:
        now = 1000.0

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    class FakeEngine:
        calls = loads = 0
        busy = 0.0

        def __init__(self, *args, **kwargs):
            pass

        def release_if_idle(self):
            pass

    def make_detector(*args, **kwargs):
        nonlocal detector_ref
        det = real_game_screens(*args, **kwargs)
        detector_ref = weakref.ref(det)
        return det

    def fake_detect(self, frame):
        detect_calls.append(state["showing"])
        return {"开局": "match_start", "冠军": "champion", "大厅": "lobby"}.get(state["showing"])

    def spy_gc_collect():
        res = real_gc_collect()
        if detector_ref is not None:
            state["detector_alive_at_gc"] = detector_ref() is not None
        return res

    db = DATA_DIR / "live-collect-test" / "hotpath.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    checkpoints = []
    match_tags = []

    def record_checkpoint(line):
        if "[INFO] 在" in line:
            message, _, detail = line.split("[INFO] ", 1)[1].partition("｜局 ")
            checkpoints.append((state["frame"], message))
            if detail:
                match_tags.append(detail.split("｜", 1)[0])

    with mock.patch.object(live_collect.wgc_capture, "GameCamera", FakeCam), \
            mock.patch.object(live_collect, "time", FakeClock()), \
            mock.patch.object(live_collect, "LazyEngine", FakeEngine), \
            mock.patch.object(live_collect.game_window.ScreenForegroundGate, "check", return_value=True), \
            mock.patch.object(live_collect, "GameScreens", side_effect=make_detector), \
            mock.patch.object(screens.GameScreens, "detect", fake_detect), \
            mock.patch.object(live_collect.gc, "collect", side_effect=spy_gc_collect), \
            mock.patch.object(live_collect.LobbyWatcher, "update"), \
            mock.patch.object(live_collect, "read_match_start",
                              return_value={"mode": "ranked", "map": None, "raw_map": ""}), \
            mock.patch.object(live_collect.Hud, "player_view",
                              lambda hud, frame: ("wraith" if state["showing"] == "存活" else None, False)), \
            mock.patch.object(live_collect.Hud, "mate_legend", return_value=None), \
            mock.patch.object(live_collect.Hud, "knocked", return_value=False), \
            mock.patch.object(live_collect.Hud, "spectating", return_value=False), \
            mock.patch.object(live_collect.Hud, "mode_badge", return_value=None), \
            mock.patch.object(live_collect.Hud, "top_snip", return_value="top"), \
            mock.patch.object(live_collect.Hud, "changed", return_value=False), \
            mock.patch.object(live_collect.Hud, "own_name_snip", return_value="Me"), \
            mock.patch.object(live_collect.Hud, "read_name", return_value="Me"):
        # 帧序 1=开局 2=存活 3=冠军 奇数帧存活转冠军横幅必须当帧命中
        live_collect.collect(db_path=db, stop=stop, log=record_checkpoint, match_interval=0.3, game_aspect="16:9")

    conn = storage.connect(db)
    placements = [r["placement"] for r in conn.execute("SELECT placement FROM matches ORDER BY match_id")]
    conn.close()
    co = inspect.unwrap(live_collect.collect).__code__
    code_vars = co.co_varnames + co.co_cellvars
    out[f"局内存活转吃鸡奇数首帧即认出冠军横幅（placements={placements}, detect={detect_calls}）"] = (
        placements == [1] and "冠军" in detect_calls and "存活" not in detect_calls)
    out[f"跳过总结页时立即报入库，第三张大厅新帧才切页（{checkpoints}）"] = (
        len(match_tags) == 4 and len(set(match_tags)) == 1
        and checkpoints == [(1, "在 #1(预计) 编号局内（开局画面｜排位）｜进局"),
                        (2, "在 #1(预计) 编号局内（存活｜排位）"),
                        (3, "在局外（识别到：冠军横幅）｜离开 #1(预计)"),
                        (4, "在局外（识别到：冠军横幅）｜入库 #1"),
                        (8, "在局外（识别到：大厅）")])
    out[f"collect() 无 champion_skip 且退出 gc 时 detector 已释放（alive={state['detector_alive_at_gc']}）"] = (
        not hasattr(live_collect, "champion_skip")
        and "detect_screen" not in code_vars
        and state["detector_alive_at_gc"] is False)
    return out


def _play_foreground(*, back_to_lobby=True):
    """切回后看到冠军。可以直接停记录，验证没有大厅帧时的最后一次交局。"""
    import threading

    import screens

    blank = np.full((1440, 2560, 3), 24, np.uint8)
    ticks = [
        ("开局", True),
        ("存活", True),
        ("切出大厅", False),
        ("切出开局", False),
        ("冠军", True),
        ("大厅", True),
    ]
    if not back_to_lobby:
        ticks.pop()
    stop = threading.Event()
    state = {"showing": None, "idx": 0}
    grab_labels = []
    detect_calls = []
    logs = []

    class FakeCam:
        width, height, method, label = 2560, 1440, "dxcam", "dxcam"
        dark = None

        def __init__(self, _log):
            pass

        def grab(self, new_frame_only=True):
            grab_labels.append(state["showing"])
            return blank

        def summary(self):
            return "dxcam"

        def release(self):
            pass

    class FakeClock:
        now = 1000.0

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    class FakeEngine:
        calls = loads = 0
        busy = 0.0

        def __init__(self, *args, **kwargs):
            pass

        def release_if_idle(self):
            pass

    def fake_fg_check(_self):
        label, fg = ticks[state["idx"]]
        state["showing"] = label
        state["idx"] += 1
        if state["idx"] == len(ticks):
            stop.set()
        return fg

    def fake_detect(self, frame):
        detect_calls.append(state["showing"])
        return {"开局": "match_start", "切出大厅": "lobby", "切出开局": "match_start",
                "冠军": "champion", "大厅": "lobby"}.get(state["showing"])

    db = DATA_DIR / "live-collect-test" / "fg-pause.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.unlink(missing_ok=True)
    with mock.patch.object(live_collect.wgc_capture, "GameCamera", FakeCam), \
            mock.patch.object(live_collect, "time", FakeClock()), \
            mock.patch.object(live_collect, "LazyEngine", FakeEngine), \
            mock.patch.object(live_collect.game_window.ScreenForegroundGate, "check", fake_fg_check), \
            mock.patch.object(screens.GameScreens, "detect", fake_detect), \
            mock.patch.object(live_collect.LobbyWatcher, "update"), \
            mock.patch.object(live_collect, "read_match_start",
                              return_value={"mode": "ranked", "map": None, "raw_map": ""}), \
            mock.patch.object(live_collect.Hud, "player_view",
                              lambda hud, frame: ("wraith" if state["showing"] == "存活" else None, False)), \
            mock.patch.object(live_collect.Hud, "mate_legend", return_value=None), \
            mock.patch.object(live_collect.Hud, "knocked", return_value=False), \
            mock.patch.object(live_collect.Hud, "spectating", return_value=False), \
            mock.patch.object(live_collect.Hud, "mode_badge", return_value=None), \
            mock.patch.object(live_collect.Hud, "top_snip", return_value="top"), \
            mock.patch.object(live_collect.Hud, "changed", return_value=False), \
            mock.patch.object(live_collect.Hud, "own_name_snip", return_value="Me"), \
            mock.patch.object(live_collect.Hud, "read_name", return_value="Me"):
        live_collect.collect(db_path=db, stop=stop, log=logs.append, match_interval=0.3, game_aspect="16:9")

    conn = storage.connect(db)
    placements = [r["placement"] for r in conn.execute("SELECT placement FROM matches ORDER BY match_id")]
    conn.close()
    return placements, logs, grab_labels, detect_calls


def foreground_pause_checks():
    """真实 collect 契约：dxcam 切出主屏前台跳过抓屏并保留缓冲，尾录倒计时按时收尾，切回后正常落库。"""
    with mock.patch.object(live_collect.match_recording.MatchRecorder, "tick_tail") as tail:
        placements, logs, grab_labels, detect_calls = _play_foreground()
    pause_logs = [line for line in logs if "整屏截屏暂停识别" in line]
    resume_logs = [line for line in logs if "游戏回到前台，恢复识别" in line]
    return {
        f"dxcam 切出跳过抓屏推进尾录并保留缓冲切回正常落库（placements={placements}, grab={grab_labels}, detect={detect_calls}, tail={tail.call_count}, pause={len(pause_logs)}, resume={len(resume_logs)}）":
            placements == [1] and "切出大厅" not in grab_labels and "切出开局" not in grab_labels
            and "切出大厅" not in detect_calls and "切出开局" not in detect_calls
            and tail.call_count == 2 and "冠军" in detect_calls and len(pause_logs) == 1 and len(resume_logs) == 1,
    }


def recording_failure_checks():
    """模拟录像故障，仍由真实 collect 识别冠军并交局。"""
    checks = {}
    for fault in ("init", "update", "tick_tail", "note_place", "close"):
        with mock.patch.object(live_collect.match_recording, "MatchRecorder") as make:
            recording = make.return_value
            failing = make if fault == "init" else getattr(recording, fault)
            failing.side_effect = RuntimeError(fault)
            placements, logs, _, _ = _play_foreground(back_to_lobby=False)
            errors = [line for line in logs if "本次采集停用录像" in line]
            checks[f"录像 {fault} 失败只报一次，仍记下冠军并关闭录像"] = (
                placements == [1] and len(errors) == 1 and "Traceback" in errors[0]
                and failing.call_count == 1 and recording.close.call_count == int(fault != "init")
                and recording.stop_after_error.call_count == int(fault != "init")
            )
    with mock.patch.object(live_collect.ScreenWatcher, "update", side_effect=RuntimeError("model")):
        try:
            _play_foreground()
        except RuntimeError as exc:
            checks["识别异常仍向上传递"] = str(exc) == "model"
        else:
            checks["识别异常仍向上传递"] = False
    return checks


def recording_handoff_checks():
    """用真实 MatchRecorder 和假的录制后端验证故障时只有一方负责停录。"""
    import threading

    checks = {}
    for fault in ("update", "note_place", "_snapshot_account", "_background", "_save_pending"):
        owner = live_collect.match_recording.MatchRecorder(lambda _: None, settings=dict, data_dir=DATA_DIR)
        backend = owner.rec = mock.Mock(out_dir=DATA_DIR)
        owner.genuine, owner.limit = True, 0
        owner.update = mock.Mock()
        owner.tick_tail = mock.Mock()
        threads = []
        backend.finish.side_effect = lambda _: threads.append(threading.current_thread())
        # 第三次更新正好是冠军帧，录像在 ScreenWatcher 保存冠军之前抛错。
        failure = [None, None, RuntimeError(fault)] if fault == "update" else RuntimeError(fault)
        with mock.patch.object(live_collect.match_recording, "MatchRecorder", return_value=owner), \
                mock.patch.object(owner, fault, side_effect=failure) as fail:
            placements, _, _, _ = _play_foreground(back_to_lobby=False)
        checks[f"录像 {fault} 故障，交接前后只停一次，交战绩前不阻塞"] = (
            placements == [1] and fail.call_count == (3 if fault == "update" else 1) and owner.rec is None
            and not backend.abort.called and len(threads) == 1
            and (threads[0] is threading.current_thread()) == (fault in ("_snapshot_account", "_background"))
        )

    owner = live_collect.match_recording.MatchRecorder(lambda _: None, settings=dict, data_dir=DATA_DIR)
    backend = owner.rec = mock.Mock()
    cancel = threading.Event()
    owner._starting = {"rec": backend, "done": threading.Event(), "cancel": cancel}
    owner.stop_after_error()
    owner.close()
    checks["在途开录交给原开录线程取消，采集线程不重复停录"] = (
        cancel.is_set() and owner._starting is None and owner.rec is None
        and not backend.finish.called and not backend.abort.called
    )
    module = live_collect.match_recording
    owner = module.MatchRecorder(lambda _: None, settings=dict, data_dir=DATA_DIR)
    backend = owner.rec = mock.Mock(out_dir=DATA_DIR)
    owner.keep_only, owner.limit = {"kill": {"on": True}}, 12345
    owner.update, owner.tick_tail = mock.Mock(side_effect=RuntimeError("update")), mock.Mock()
    with mock.patch.object(module, "MatchRecorder", return_value=owner), \
            mock.patch.object(owner, "_background", side_effect=RuntimeError("thread unavailable")), \
            mock.patch.object(module.highlights, "keep_only") as cut, \
            mock.patch.object(module.recorder, "enforce_limit") as enforce:
        placements, _, _, _ = _play_foreground(back_to_lobby=False)
    checks["故障停录的线程也启动失败时，交完战绩再保留原片，仍按容量上限清理"] = (
        placements == [1] and owner.rec is None and not backend.abort.called and not cut.called
        and backend.finish.call_count == 1
        and backend.finish.call_args.args[0].get(module.highlights.MODE_KEY) == "highlights"
        and enforce.call_count == 1 and enforce.call_args.args == (DATA_DIR, owner.limit)
    )
    return checks


def squad_out_debounce_and_recover_checks():
    """真实 collect 契约：单帧 squad_out 防抖、连续 2 帧 squad_out 正常结算、伪 eliminated 连看 3 帧存活自愈。"""
    import threading

    import screens

    recording_frames = []

    def run_seq(name, sequence):
        stop = threading.Event()
        state = {"showing": None}
        blank = np.full((1440, 2560, 3), 24, np.uint8)
        played = []
        logs = []
        pack_in_match = []
        probe_calls = []

        class FakeCam:
            width, height, method, label = 2560, 1440, "dxcam", "dxcam"
            dark = None

            def __init__(self, _log):
                self.i = 0

            def grab(self, new_frame_only=True):
                item = sequence[self.i]
                self.i += 1
                if self.i == len(sequence):
                    stop.set()
                if item == "旧帧":
                    return None
                self.dark = item == "黑帧"
                state["showing"] = item
                return blank

            def summary(self):
                return "dxcam"

            def release(self):
                pass

        class FakeClock:
            now = 1000.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds

        class FakeEngine:
            calls = loads = 0
            busy = 0.0

            def __init__(self, *args, **kwargs):
                pass

            def release_if_idle(self):
                pass

        def fake_detect(self, frame):
            return {"开局": "match_start", "伪小队": "squad_out", "观战和返回大厅": "squad_out", "伪淘汰": "eliminated",
                    "冠军": "champion", "大厅": "lobby"}.get(state["showing"])

        def spy_packs(self, frame, now, **kwargs):
            pack_in_match.append((state["showing"], kwargs.get("in_match")))

        def spy_probe(self, frame, **kwargs):
            probe_calls.append(state["showing"])
            return None

        def spy_recording(self, screen, watcher, frame):
            recording_frames.append((state["showing"], not watcher.skip_highlight_frame, watcher.spectator_view))

        db = DATA_DIR / "live-collect-test" / f"{name}.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.unlink(missing_ok=True)
        import contextlib
        with contextlib.ExitStack() as stack:
            for ctx in (
                mock.patch.object(live_collect.wgc_capture, "GameCamera", FakeCam),
                mock.patch.object(live_collect.match_recording.MatchRecorder, "update", spy_recording),
                mock.patch.object(live_collect, "time", FakeClock()),
                mock.patch.object(live_collect, "LazyEngine", FakeEngine),
                mock.patch.object(live_collect.game_window, "game_pid", return_value=None),
                mock.patch.object(live_collect.game_window, "screen_shows_game", return_value=None),
                mock.patch.object(screens.GameScreens, "detect", fake_detect),
                mock.patch.object(live_collect.LobbyWatcher, "update"),
                mock.patch.object(live_collect.PackWatcher, "update", spy_packs),
                mock.patch.object(live_collect.LiveCalibrationManager, "maybe_calibrate_lobby", spy_probe),
                mock.patch.object(live_collect.LiveCalibrationManager, "maybe_calibrate_xp", spy_probe),
                mock.patch.object(live_collect.sounds, "play", side_effect=lambda ev: played.append(ev) or True),
                mock.patch.object(live_collect, "read_match_start",
                                  return_value={"mode": "ranked", "map": None, "raw_map": ""}),
                mock.patch.object(live_collect, "read_eliminated",
                                  return_value={"placement": 12, "score": 0.9, "raw": "12"}),
                mock.patch.object(live_collect.Hud, "player_view",
                                  lambda hud, frame: ("wraith" if state["showing"] == "存活" else None,
                                                      state["showing"] == "观战和返回大厅")),
                mock.patch.object(live_collect.Hud, "mate_legend", return_value=None),
                mock.patch.object(live_collect.Hud, "knocked", return_value=False),
                mock.patch.object(live_collect.Hud, "spectated_legend", return_value=None),
                mock.patch.object(live_collect.Hud, "mode_badge", return_value=None),
                mock.patch.object(live_collect.Hud, "top_snip", return_value="top"),
                mock.patch.object(live_collect.Hud, "changed", return_value=False),
                mock.patch.object(live_collect.Hud, "own_name_snip", return_value="Me"),
                mock.patch.object(live_collect.Hud, "read_name", return_value="Me"),
            ):
                stack.enter_context(ctx)
            live_collect.collect(db_path=db, stop=stop, log=logs.append, match_interval=0.3, game_aspect="16:9")
        conn = storage.connect(db)
        rows = conn.execute("SELECT placement FROM matches ORDER BY match_id").fetchall()
        conn.close()
        return [r["placement"] for r in rows], played, logs, pack_in_match, probe_calls

    # 单帧 squad_out 后紧跟静止旧帧不得击穿 2 帧防抖 也不得落黑洞
    seq_single = ["开局", "存活", "伪小队", "旧帧", "存活", "黑帧", "存活"]
    p1, played1, logs1, packs1, probes1 = run_seq("sq-single", seq_single)
    alive_packs1 = [im for lbl, im in packs1 if lbl == "存活"]

    # 连续 2 帧新鲜 squad_out 正常结算并响 match_end
    seq_double = ["开局", "存活", "伪小队", "伪小队", "大厅"]
    _, played2, logs2, _, _ = run_seq("sq-double", seq_double)

    # 英文排位 651–652 帧：全队淘汰后先出现观战标签和返回大厅按钮，下一张才显示名次。
    seq_spectate = ["开局", "存活", "观战和返回大厅", "旧帧", "伪淘汰", "大厅"]
    _, played4, logs4, _, _ = run_seq("sq-spectate", seq_spectate)

    # 伪 eliminated 后连看 3 帧存活自愈 恢复 active 并压制未知页探测 最终按冠军收尾
    seq_recover = ["开局", "存活", "伪淘汰", "存活", "存活", "存活", "存活", "冠军", "大厅"]
    p3, _, logs3, packs3, probes3 = run_seq("elim-recover", seq_recover)
    alive_packs3 = [im for lbl, im in packs3 if lbl == "存活"]
    recovered_logs = [line for line in logs3 if "撤销误判的对局结束" in line]

    return {
        f"单帧 squad_out 防抖不响提示音且不进探测黑洞（played={played1}, alive_packs={alive_packs1}, probes={probes1}）":
            "match_end" not in played1 and alive_packs1 and all(alive_packs1) and probes1 == [],
        f"连续 2 帧 squad_out 正常触发 match_end（played={played2}）":
            "match_end" in played2,
        "待确认的返回大厅按钮和观战标签同帧出现，不把自己记成先成盒":
            played4.count("match_end") == 1 and not any("→ 成盒" in line for line in logs4)
            and any("自己最后是存活" in line for line in logs4),
        "全队淘汰待确认时，首帧和缓存帧都只跟踪观战残字":
            [r[1:] for r in recording_frames if r[0] == "观战和返回大厅"] == [(False, True), (False, True)],
        "黑帧和没有观战证据的全队淘汰待确认帧不采高光，恢复本人当帧可采":
            [r[1:] for r in recording_frames[:7]] == [(True, False), (True, False), (False, False), (False, False),
                                                      (True, False), (False, False), (True, False)],
        f"伪 eliminated 后连看 3 帧存活自愈并压制后台探测（placements={p3}, recovered={len(recovered_logs)}, alive_packs={alive_packs3}, probes={probes3}）":
            p3 == [1] and len(recovered_logs) == 1 and alive_packs3 and all(alive_packs3) and "存活" not in probes3,
    }


def main():
    print("记录程序存截图存不下（总结页先入库）；补全过的局读队友用哪一帧")
    return report({**disk_full_checks(), **catch_up_checks(), **newer_frame_checks(), **snapshot_checks(),
                   **classify_checks(), **collect_hotpath_checks(),
                   **foreground_pause_checks(), **recording_failure_checks(), **recording_handoff_checks(),
                   **squad_out_debounce_and_recover_checks()})


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
