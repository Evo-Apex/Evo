"""游戏画面比例（16:9 / 16:10 / 4:3 / 5:4 / 21:9）和黑边：界面摆法的换算（layout.py）、自动检测（game_aspect.py）、
设置页的选项，以及用 16:10、4:3 实战截图把画面判断、读数、整局记录都走一遍。5:4（2026-11-29 加的）、21:9 和 4:3 带黑边
（2026-11-30）只有网友的几组截图，在 test_adapt_1126.py 里测；这里只测换算和找黑边的规矩（用画出来的截图）。
这里的几段 4:3 截图要在多比一种 5:4 时照样投对票。

2026-10-20 用户在 2560×1440（16:9）显示器上用 DX12 全屏 + 启动项 -w 2560 -h 1600 / -w 2560 -h 1920 各打了排位
（16:10 一局、4:3 两局），用 tools/frame_capture.py 每秒截一张整屏：截图都是 2560×1440，里面的界面按 16:10、4:3 摆好再压扁。
截图在 captures/aspect/（不在仓库里，见 fake_game.py；找不到就跳过这部分）。
- 换算和自动检测不用截图：16:9 时和以前逐像素一样；16:10、4:3 时按 anchor 往下移；压扁过的截图横竖各自拉伸
- 关键截图：告诉 Evo 游戏的比例后，每种画面都认得出、读得对；当作 16:9 时认不出（说明比例确实要紧）
- 整局重放：假游戏把截图按顺序喂给记录程序，视频设置文件（假的，放在临时文件夹）写着 2560×1600 / 2560×1920 全屏，
  记录程序自己检测出比例，存下的每一局（包括开局画面读到的地图）和经验值页、大厅对得上
- 开局横幅：这几局是跳伞制（白金），横幅只有"排位赛"、没有"- 空降地点"，也要认得出；选传奇时左上角的小字"排位赛"不算
- 视频设置文件里没有能用的全屏分辨率（2026-11-11）：记录程序看游戏画面认（game_aspect.AspectGuess）。认的规矩不用截图；
  再用 16:9 / 16:10 / 4:3 几段截图一张一张认，票都投对；4:3 两局在文件里没有分辨率时整局重放，存下的和知道比例时一样
- 第 31 赛季（2026-11-11 用户小号，captures/s31/，文件名写着是什么画面）：4:3 拉伸、原生 16:9 各一局，视频设置文件不存在，
  整局重放：认出比例，这一局的数、队友的传奇、大厅读数都对（数字对着当天 Evo 实际记下的）

运行：python tests/test_aspect.py
"""

import glob
import os
import random
import re
import time
from collections import Counter
from unittest import mock

import fake_game
from _bootstrap import evo_log_list
from fake_game import SHOTS, _TEMP, load, report, run_collect  # 要在项目代码之前导入

import cv2
import numpy as np

import app_settings
import game_aspect
import game_window
import layout
import panel_app
import panel_recordings
import storage
from eliminated import read_eliminated
from hud import KP_ROW, Hud
from legends import LegendDetector
from lobby import LobbyReader
from match_start import read_match_start
from ocr import SMALL_CROP_PARAMS, create_engine, load_config
from screens import GameScreens, ScreenDetector, load_template
from season_stats import SeasonPage
from summary_page import read_summary
from xp_page import read_xp

ASPECT_16_10 = SHOTS / "aspect" / "16x10_20261020"
ASPECT_4_3 = SHOTS / "aspect" / "4x3_20261020"
# 看游戏画面认比例用的几段截图：(文件夹, 正确的比例, 每几张取一张)。测试员的截图见 test_testers_1104.py、test_season_stats.py
GUESS_FOLDERS = [(SHOTS / "testers" / "20261104_16x9_a", "16:9", 1), (SHOTS / "testers" / "20261104_16x9_b", "16:9", 1),
                 (ASPECT_16_10, "16:10", 4), (ASPECT_4_3, "4:3", 4), (SHOTS / "testers" / "20261104_4x3", "4:3", 1),
                 (SHOTS / "testers" / "20261103_seasons_4x3", "4:3", 1),
                 *((SHOTS / "s31" / f"{name}_20261111", ratio, 1) for name, ratio in
                   (("4x3_match", "4:3"), ("16x9_match", "16:9"), ("16x9_seasons", "16:9"), ("4x3_seasons", "4:3")))]
# 第 31 赛季用户小号 2026-11-11 各打的一局排位（captures/s31/，从 captures/frames/20261111_225214、_230326 每段挑的关键截图，
# 文件名写着是什么画面；挑过的和全部截图重放出来的一样）：视频设置文件不存在，记录程序自己看画面认比例
S31_MATCHES = (
    ("4x3_match_20261111", "4:3",
     {"placement": 16, "squad_kills": 5, "kills": 0, "assists": 0, "knockdowns": 0, "damage": 44, "survival_time": 70,
      "rp_delta": -45, "rank_tier": "白金", "rank_division": "IV", "rank_progress": 142, "legend": "班加罗尔",
      "mode": "ranked", "map": "风暴点", "needs_review": 0},
     {"罗芭", "动力小子"}, [("白金", "IV", 187), ("白金", "IV", 142)]),  # 赛前大厅 187，打完 -45
    ("16x9_match_20261111", "16:9",
     {"placement": 17, "squad_kills": 1, "kills": 0, "assists": 0, "knockdowns": 0, "damage": 240, "survival_time": 205,
      "rp_delta": -45, "rank_tier": "白金", "rank_division": "IV", "rank_progress": 97, "legend": "班加罗尔",
      "mode": "ranked", "map": "风暴点", "needs_review": 0},
     {"密客", "动力小子"}, [("白金", "IV", 142), ("白金", "IV", 142)]),
)
VIDEO_CONFIG = _TEMP / "videoconfig.txt"  # fake_game 把 EVO_VIDEOCONFIG 指到这里

# 关键截图（文件名前 4 位）→ 应该认成的画面和读数
KEY_16_10 = {
    "screens": {"0008": "lobby", "0299": "eliminated", "0305": "summary", "0320": "xp", "0326": "lobby"},
    "summary": ("0305", {"placement": 16, "squad_kills": 1, "kda": (1, 0, 2), "damage": 770, "survival_time": "2:53",
                         "revives": 0, "respawns": 0}),
    "xp": ("0320", {"rp_delta": -42, "placement": 16, "kills": 1, "assists": 0, "rank_tier": "白金",
                    "rank_division": "III", "rank_progress": 120}),
    "lobby": {"0008": ("白金", "III", 162), "0326": ("白金", "III", 120)},
    "eliminated": {"0299": 16},
    "hud": ("0271", "loba", True, {"squads_left": 16, "kills": 1, "assists": 0, "participation": 0, "damage": 770,
                                   "rp_delta": -42}),
    "start": {"0061": "match_start", "0065": "match_start", "0069": None, "0098": None},  # 后两张：选传奇、小队介绍
}
KEY_4_3 = {
    "screens": {"0041": "lobby", "0283": "eliminated", "0291": "summary", "0361": "xp", "0681": "eliminated",
                "0688": "summary", "0700": "xp", "0703": "lobby"},
    "summary": ("0688", {"placement": 11, "squad_kills": 5, "kda": (2, 1, 3), "damage": 735, "survival_time": "4:38",
                         "revives": 1, "respawns": 0}),
    "xp": ("0700", {"rp_delta": -3, "placement": 11, "kills": 2, "assists": 1, "rank_tier": "白金",
                    "rank_division": "III", "rank_progress": 69}),
    "lobby": {"0041": ("白金", "III", 120), "0703": ("白金", "III", 69)},
    "eliminated": {"0283": 19, "0681": 11},
    "hud": ("0676", "loba", True, {"squads_left": 11, "kills": 2, "assists": 1, "participation": 2, "damage": 735,
                                   "rp_delta": -3}),
    "start": {"0133": "match_start", "0362": "match_start", "0141": None, "0370": None},  # 后两张：选传奇
}
# 整局重放后数据库里每一局应有的数（截图上看得到的；经验值页、大厅前后之差都对得上）
ROWS_16_10 = [{"placement": 16, "squad_kills": 1, "kills": 1, "assists": 0, "knockdowns": 2, "participation": 0,
               "damage": 770, "survival_time": 173, "revives": 0, "respawns": 0, "rp_delta": -42, "rank_tier": "白金",
               "rank_division": "III", "rank_progress": 120, "legend": "罗芭", "mode": "ranked", "map": "奥林匹斯",
               "needs_review": 0}]
ROWS_4_3 = [{"placement": 19, "squad_kills": 0, "kills": 0, "assists": 0, "knockdowns": 1, "participation": 0,
             "damage": 200, "survival_time": 109, "revives": 0, "respawns": 0, "rp_delta": -48, "rank_tier": "白金",
             "rank_division": "III", "rank_progress": 72, "legend": "罗芭", "mode": "ranked", "map": "奥林匹斯",
             "needs_review": 0},
            {"placement": 11, "squad_kills": 5, "kills": 2, "assists": 1, "knockdowns": 3, "participation": 2,
             "damage": 735, "survival_time": 278, "revives": 1, "respawns": 0, "rp_delta": -3, "rank_tier": "白金",
             "rank_division": "III", "rank_progress": 69, "legend": "罗芭", "mode": "ranked", "map": "奥林匹斯",
             "needs_review": 0}]


def old_box(box, w, h, base=(1920, 1080)):
    """以前的换算：横竖各自按比例缩放。"""
    sx, sy = w / base[0], h / base[1]
    x, y, bw, bh = box
    return round(x * sx), round(y * sy), round((x + bw) * sx), round((y + bh) * sy)


def layout_checks():
    out = {}
    rng, base, same, total = random.Random(1), (1920, 1080), 0, 0
    for w, h in ((1920, 1080), (2560, 1440), (1280, 720), (1366, 768), (1360, 768), (3840, 2160)):
        for anchor in (None, "top", "center", "bottom", 0.87):
            m = layout.Mapping((h, w), base, anchor)
            for _ in range(500):
                box = [rng.randint(0, 1800), rng.randint(0, 1000), rng.randint(5, 400), rng.randint(5, 200)]
                total += 1
                same += m.box(box) == old_box(box, w, h)
    out[f"16:9 各种分辨率、各种 anchor：和以前逐像素一样（{same}/{total}）"] = same == total
    box = [100, 1000, 20, 10]
    ys = {a: layout.Mapping((1200, 1920), base, a).box(box)[1] for a in ("top", "center", "bottom", 0.87)}
    out[f"1920×1200（16:10）：贴上边 / 居中 / 贴下边 / 0.87 往下移 0 / 60 / 120 / 104（{ys}）"] = \
        ys == {"top": 1000, "center": 1060, "bottom": 1120, 0.87: 1104}
    ys43 = layout.Mapping((1080, 1440), base, "bottom").box(box)
    out[f"1440×1080（4:3）：按宽缩放 0.75 倍，贴下边往下移 360（{ys43}）"] = ys43 == (75, 1020, 90, 1028)
    squeezed = layout.Mapping((1440, 2560), base, "bottom", aspect=16 / 10).box(box)
    out[f"2560×1440 的截图、游戏是 16:10（DX12 拉伸）：先按 16:10 摆、再压扁（{squeezed}）"] = \
        squeezed == (133, 1344, 160, 1356)
    wide = {str(a): layout.Mapping((1440, 3440), base, a).box(box)
            for a in (["bottom", "left"], "bottom", ["top", "right"], ["top", 0.25])}
    out[f"3440×1440（21:9）：按高缩放 1.333 倍，左右多出 660（基准像素），贴左边 / 居中（只写竖着的）/ 贴右边 / 0.25（{wide}）"] = \
        list(wide.values()) == [(133, 1333, 160, 1347), (573, 1333, 600, 1347), (1013, 1333, 1040, 1347),
                                (353, 1333, 380, 1347)]
    out["2560×1080（21:9）：按高缩放，贴右边往右移 640"] = \
        layout.Mapping((1080, 2560), base, ["top", "right"]).box(box) == (740, 1000, 760, 1010)
    bars = (0, 120 / 1440, 0, 120 / 1440)
    boxed = {a: layout.Mapping((1440, 1920), base, a, bars=bars).box(box) for a in ("top", "center", "bottom")}
    out[f"1920×1440 上下各 120 黑边：里面 1920×1200 按 16:10 摆，再往下挪 120（{boxed}）"] = \
        boxed == {"top": (100, 1120, 120, 1130), "center": (100, 1180, 120, 1190), "bottom": (100, 1240, 120, 1250)}
    out["有黑边时游戏的比例照旧是视频设置里的 4:3（含黑边）：结果一样"] = \
        layout.Mapping((1440, 1920), base, "top", aspect=4 / 3, bars=bars).box(box) == boxed["top"]
    layout.set_bars(bars)
    out["set_bars 设了以后不另给黑边也只用黑边里面"] = layout.Mapping((1440, 1920), base, "top").box(box) == boxed["top"]
    layout.set_bars(None)
    return out


def bars_checks():
    """黑边（game_aspect.find_bars、BarWatch，记录程序里的 AspectWatcher）：用画出来的截图，不用实拍。"""
    out = {}
    boxed = np.zeros((1440, 1920, 3), np.uint8)
    boxed[120:1320] = 90
    black = np.zeros((1440, 1920, 3), np.uint8)
    covered = boxed.copy()
    covered[10:90, 1500:1900] = 200  # 黑边上弹出一个通知
    wide = np.full((1080, 1920, 3), 90, np.uint8)
    wide[:, :96] = 0  # 16:9 左右发黑
    wide[:, -96:] = 0
    found = {k: game_aspect.find_bars(f) for k, f in (("有黑边", boxed), ("全黑", black), ("通知盖住", covered),
                                                      ("16:9 左右发黑", wide))}
    out[f"找黑边：上下各 120 / 整张全黑看不出 / 通知盖住这张不算 / 16:9 不看左右（{found}）"] = found == {
        "有黑边": (0.0, 120 / 1440, 0.0, 120 / 1440), "全黑": "?", "通知盖住": None, "16:9 左右发黑": None}

    watch = game_aspect.BarWatch()
    steps = [watch.update(f) for f in (boxed, black, boxed)]
    first = watch.bars
    steps += [watch.update(f) for f in (covered, covered, black, covered)]
    gone = watch.bars
    steps += [watch.update(f) for f in (boxed, boxed, np.zeros((1080, 1920, 3), np.uint8))]
    out[f"连着 2 次看到黑边才用（全黑那张不算）；通知盖住连着 3 次才去掉；截图大小变了马上去掉（{steps}）"] = (
        steps == [False, False, True, False, False, False, True, False, True, True] and first is not None
        and gone is None and watch.bars is None)

    # 4:3 带黑边、显卡拉伸铺满 2560×1600 的屏幕（2026-12-01 反馈版 #7、#34）：黑边上下各 1/12（约 133 像素），截图是 16:10
    stretched = np.zeros((1600, 2560, 3), np.uint8)
    stretched[134:1466] = 90
    plain = np.full((1600, 2560, 3), 90, np.uint8)  # 4:3 拉伸、加了去黑边的启动项：没有黑边
    found = {"不知道游戏的比例": game_aspect.find_bars(stretched), "游戏是 4:3": game_aspect.find_bars(stretched, aspect=4 / 3),
             "去了黑边": game_aspect.find_bars(plain, aspect=4 / 3), "游戏是 16:9": game_aspect.find_bars(stretched, aspect=16 / 9)}
    boxed_43 = found["游戏是 4:3"]
    out[f"拉伸铺满 16:10 的屏幕：按游戏的比例 4:3 找到上下各 1/12 的黑边；按截图的比例、去了黑边的、游戏是 16:9 都不算（{found}）"] = (
        isinstance(boxed_43, tuple) and all(abs(a - b) < 1e-9 for a, b in zip(boxed_43, (0.0, 1 / 12, 0.0, 1 / 12)))
        and found["不知道游戏的比例"] is None and found["去了黑边"] is None and found["游戏是 16:9"] is None)
    watch = game_aspect.BarWatch()
    layout.set_game_aspect(4 / 3)  # 记录程序里由 AspectWatcher 设（视频设置里的分辨率）
    steps = [watch.update(stretched) for _ in range(2)]
    layout.set_game_aspect(16 / 9)  # 换了分辨率：游戏比例变了马上去掉
    steps.append(watch.update(stretched))
    layout.set_game_aspect(None)
    out[f"BarWatch 按 layout 里游戏的比例找，游戏的比例变了马上去掉（{steps}）"] = steps == [False, True, True] and watch.bars is None

    log, clock = evo_log_list(), [0.0]
    watcher = game_aspect.AspectWatcher(clock=lambda: clock[0])
    for _ in range(4):
        watcher.check(boxed)
        clock[0] += 0.3
    early = layout.bars()
    clock[0] += game_aspect.BARS_SECONDS
    watcher.check(boxed)
    out[f"记录程序每 {game_aspect.BARS_SECONDS:g} 秒看一眼，连着 2 次有黑边就设给 layout、写一行日志（{log[-1]}）"] = (
        early is None and layout.bars() == (0.0, 120 / 1440, 0.0, 120 / 1440)
        and log[-1] == "游戏画面：上下各 120 像素黑边，里面 1920×1200，只认里面那一块")
    watcher.reset()
    out["停止记录后没有黑边"] = layout.bars() is None and layout.game_aspect() is None
    return out


def write_video_config(fullscreen, w, h, encoding="utf-16"):
    VIDEO_CONFIG.write_text('"VideoConfig"\n{\n'
                            f'\t"setting.fullscreen"\t\t"{fullscreen}"\n\t"setting.nowindowborder"\t\t"1"\n'
                            f'\t"setting.defaultres"\t\t"{w}"\n\t"setting.defaultresheight"\t\t"{h}"\n}}\n',
                            encoding=encoding)


def detect_checks():
    out = {}
    write_video_config(1, 2560, 1600)
    out["视频设置文件（UTF-16）：全屏 2560×1600 → 16:10"] = game_aspect.from_video_config()[0] == 1.6
    write_video_config(1, 2560, 1920, encoding="utf-8")
    out["视频设置文件（UTF-8）：全屏 2560×1920 → 4:3"] = game_aspect.name(game_aspect.from_video_config()[0]) == "4:3"
    write_video_config(0, 2560, 1600)
    out["不是全屏（文件里的分辨率不一定在用）：文件里没有答案，记录时看游戏画面认"] = game_aspect.from_video_config()[0] is None
    VIDEO_CONFIG.write_text("乱写的内容", encoding="utf-8")
    out["文件里没有分辨率：记录时看游戏画面认"] = game_aspect.from_video_config()[0] is None
    VIDEO_CONFIG.unlink()
    out["没有这个文件：记录时看游戏画面认"] = game_aspect.from_video_config()[0] is None

    frame, log = np.zeros((1440, 2560, 3), np.uint8), evo_log_list()
    write_video_config(1, 2560, 1920)
    clock = [0.0]
    watcher = game_aspect.AspectWatcher(clock=lambda: clock[0])
    watcher.check(frame)
    auto = layout.game_aspect()
    app_settings.set_value(game_aspect.SETTING_KEY, "16:10")
    watcher.check(frame)
    too_soon = layout.game_aspect()
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(frame)
    manual = layout.game_aspect()
    app_settings.set_value(game_aspect.SETTING_KEY, "auto")
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(frame)
    back = layout.game_aspect()
    watcher.reset()
    out[f"记录程序：自动检测 4:3；设置页改成 16:10，下一次看（每 {game_aspect.CHECK_SECONDS} 秒）就换；改回自动又是 4:3；"
        f"每次变了写一行日志（{len(log)} 行）"] = (
        (auto, too_soon, manual, back) == (4 / 3, 4 / 3, 1.6, 4 / 3) and len(log) == 3 and "4:3" in log[0]
        and "设置页手动选的 16:10" in log[1])
    out["停止记录后换算回\"和截图一样\""] = layout.game_aspect() is None

    truncated = (
        '"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"1"\n'
        '\t"setting.defaultres"\t\t"2560"\n\t"setting.defaultresheight"\t\t"1600"\n\t"setting.tail'
    ).encode("utf-16")[:-1]
    VIDEO_CONFIG.write_bytes(truncated)
    truncated_aspect = game_aspect.from_video_config()[0]
    truncated_watcher = game_aspect.AspectWatcher(clock=lambda: 0.0)
    truncated_watcher.check(frame)
    truncated_live = layout.game_aspect()
    truncated_watcher.reset()
    out["视频设置文件（UTF-16 奇数长度半截）：不抛异常且保留已完整落盘的 16:10 分辨率"] = (
        truncated_aspect == 1.6 and truncated_live == 1.6)

    surrogate_after = (
        '"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"1"\n'
        '\t"setting.defaultres"\t\t"2560"\n\t"setting.defaultresheight"\t\t"1600"\n'
    ).encode("utf-16") + b"\x00\xd8" + '}\n'.encode("utf-16-le")
    VIDEO_CONFIG.write_bytes(surrogate_after)
    surrogate_valid = game_aspect.from_video_config()[0]
    surrogate_in_res = (
        '"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"1"\n\t"setting.defaultres"\t\t"25'
    ).encode("utf-16") + b"\x00\xd8" + '60"\n\t"setting.defaultresheight"\t\t"1600"\n}\n'.encode("utf-16-le")
    VIDEO_CONFIG.write_bytes(surrogate_in_res)
    surrogate_broken = game_aspect.from_video_config()
    out["视频设置文件（UTF-16 孤立高代理字节）：有效键值在前保留分辨率，落在分辨率数值中安全降级"] = (
        surrogate_valid == 1.6 and surrogate_broken == (None, "Apex 的视频设置文件里没有分辨率"))
    VIDEO_CONFIG.unlink()
    return out


class StubGuess:
    """代替 AspectGuess：按顺序给出每次投的票，记下认了几次。"""

    def __init__(self, votes):
        self.votes, self.calls = list(votes), 0

    def vote(self, frame):
        self.calls += 1
        return (self.votes.pop(0), "左下角的传奇") if self.votes else (None, "")


def guess_watcher_checks():
    """视频设置文件里没有能用的全屏分辨率：记录程序看游戏画面认（AspectWatcher + AspectGuess，不用截图）。"""
    out = {}
    frame, small, log = np.zeros((1080, 1920, 3), np.uint8), np.zeros((720, 1280, 3), np.uint8), evo_log_list()
    clock = [0.0]
    VIDEO_CONFIG.write_text('"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"1"\n}\n', encoding="utf-16")  # 1diot 那种：没有分辨率
    stub = StubGuess([4 / 3, None, 16 / 9, 4 / 3, 4 / 3])
    watcher = game_aspect.AspectWatcher(clock=lambda: clock[0], guess=stub)
    seen = []
    for _ in range(6):
        watcher.check(frame)
        seen.append(layout.game_aspect())
        clock[0] += 0.3  # 对局中每 0.3 秒一张，每秒才认一次
    early = stub.calls
    while stub.votes:
        clock[0] += game_aspect.GUESS_SECONDS
        watcher.check(frame)
        seen.append(layout.game_aspect())
    out[f"认出来之前按截图的比例，日志说正在看游戏画面认（{log[0]}）"] = (
        seen[0] is None and log[0].startswith("游戏画面比例：先按截图的 16:9，看游戏画面认") and "没有分辨率" in log[0])
    out[f"每隔 {game_aspect.GUESS_SECONDS:g} 秒才认一次（每 0.3 秒一张的 6 张里认了 {early} 次）"] = early == 2
    out[f"同一种比例认出 {game_aspect.GUESS_VOTES} 次才用（中间投了一次 16:9、一次没投出）：最后是 4:3，日志写从哪认出"] = (
        seen[-2] is None and seen[-1] == 4 / 3 and log[-1].startswith("游戏画面比例：4:3（")
        and "看游戏画面认出：左下角的传奇" in log[-1])
    calls = stub.calls
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(frame)
    out["认出来以后不再认"] = stub.calls == calls and layout.game_aspect() == 4 / 3
    VIDEO_CONFIG.write_text('"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"0"\n}\n', encoding="utf-16")
    os.utime(VIDEO_CONFIG, (time.time() + 10, time.time() + 10))
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(frame)
    out["视频设置文件改了、还是没有分辨率：同样大小的截图照用认出来的 4:3，不重新认"] = (
        stub.calls == calls and layout.game_aspect() == 4 / 3)
    stub.votes = [16 / 9] * game_aspect.GUESS_VOTES
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(small)
    out["截图大小变了：重新认"] = layout.game_aspect() is None and stub.calls == calls + 1
    write_video_config(1, 2560, 1920)
    clock[0] += game_aspect.CHECK_SECONDS
    watcher.check(small)
    calls = stub.calls
    clock[0] += game_aspect.GUESS_SECONDS
    watcher.check(small)
    out["文件里有了全屏分辨率：用文件里的，不再认"] = layout.game_aspect() == 4 / 3 and stub.calls == calls
    watcher.reset()
    plain = game_aspect.AspectWatcher(clock=lambda: clock[0])
    VIDEO_CONFIG.unlink()
    plain.check(frame)
    out["没给 AspectGuess（测试、工具）：和以前一样按截图的比例"] = layout.game_aspect() is None
    plain.reset()
    return out


def custom_aspect_verify_checks():
    """非标准全屏比例 16:11 核对不误切到 16:10，真切 16:9 照常纠偏，恢复 16:11 后可自愈清缓存，且过滤非法比例值。"""
    out = {}
    frame = np.zeros((1440, 2560, 3), np.uint8)
    mem_a = _TEMP / "verify_mem_a.json"
    mem_b = _TEMP / "verify_mem_b.json"
    mem_bad = _TEMP / "verify_mem_bad.json"

    class _FakeLegends:
        cfg = {"aspect_margin": 0.15}

        def scores(self, _frame):
            return []

        def decide(self, _ranked):
            return None

    class _FakeScreen:
        cfg = {"aspect_margin": 0.08, "min_similarity": 0.5, "screens": {"xp": {"label": "经验值页"}}}
        templates = {"xp": object()}

        def __init__(self, table):
            self.table = table

        def similarity(self, _frame, _name):
            aspect = layout.game_aspect()
            for key, score in self.table.items():
                if aspect is not None and abs(aspect - key) < layout.SAME_ASPECT:
                    return score
            return 0.0

    watcher = None
    try:
        write_video_config(1, 2304, 1584)
        mem_a.unlink(missing_ok=True)
        mem_b.unlink(missing_ok=True)
        mem_bad.unlink(missing_ok=True)

        from ui_calibration.resolver import is_official_aspect

        table_a = {16 / 11: 0.92, 16 / 10: 0.78, 4 / 3: 0.68, 16 / 9: 0.45, 5 / 4: 0.40}
        guess_a = game_aspect.AspectGuess(_FakeLegends(), lambda: [_FakeScreen(table_a)])
        cands_default = guess_a.candidates(frame)
        cands_current = guess_a.candidates(frame, current=16 / 11)
        clock = [0.0]
        watcher = game_aspect.AspectWatcher(clock=lambda: clock[0], guess=guess_a, bars=None, memory=mem_a)
        watcher.check(frame)
        seen_a = []
        for screen in ("xp", "summary", "xp", "lobby"):
            clock[0] += game_aspect.GUESS_SECONDS
            watcher.verify(frame, screen)
            seen_a.append(layout.game_aspect())
        loaded_a = game_aspect.load_memory(mem_a)
        state_a = (
            any(abs(x - 16 / 11) < layout.SAME_ASPECT for x in cands_default),
            any(abs(x - 16 / 11) < layout.SAME_ASPECT for x in cands_current),
            is_official_aspect(16 / 11),
            game_aspect.name(16 / 11),
            seen_a,
            loaded_a,
        )
        out[f"16:11 默认进投票候选且保持非官方比例 核对不误切且不写缓存：{state_a}"] = (
            state_a[0] and state_a[1] and not state_a[2] and state_a[3] == "16:11"
            and all(x is not None and abs(x - 16 / 11) < layout.SAME_ASPECT for x in seen_a)
            and loaded_a == {}
        )
        watcher.reset()

        # 无视频设置文件时仅凭画面投票即可认出 16:11 并写入缓存 仍保持非官方比例语义
        VIDEO_CONFIG.unlink(missing_ok=True)
        mem_guess = _TEMP / "verify_mem_16x11_guess.json"
        mem_guess.unlink(missing_ok=True)
        clock = [0.0]
        watcher = game_aspect.AspectWatcher(clock=lambda: clock[0], guess=guess_a, bars=None, memory=mem_guess)
        for _ in range(game_aspect.GUESS_VOTES):
            watcher.check(frame)
            clock[0] += game_aspect.GUESS_SECONDS
        guessed_1611 = layout.game_aspect()
        loaded_guess = game_aspect.load_memory(mem_guess)
        guess_aspects = [v["aspect"] for v in loaded_guess.values()]
        out[f"无视频设置文件时投票认出 16:11 并写入缓存：{(guessed_1611, guess_aspects)}"] = (
            guessed_1611 is not None and abs(guessed_1611 - 16 / 11) < layout.SAME_ASPECT
            and len(guess_aspects) == 1 and abs(guess_aspects[0] - 16 / 11) < layout.SAME_ASPECT
        )
        watcher.reset()
        mem_guess.unlink(missing_ok=True)
        write_video_config(1, 2304, 1584)

        table_b = {16 / 9: 0.95, 16 / 10: 0.70, 16 / 11: 0.55, 4 / 3: 0.45, 5 / 4: 0.40}
        guess_b = game_aspect.AspectGuess(_FakeLegends(), lambda: [_FakeScreen(table_b)])
        clock = [0.0]
        watcher = game_aspect.AspectWatcher(clock=lambda: clock[0], guess=guess_b, bars=None, memory=mem_b)
        watcher.check(frame)
        seen_b = []
        for screen in ("xp", "summary", "xp"):
            clock[0] += game_aspect.GUESS_SECONDS
            watcher.verify(frame, screen)
            seen_b.append(layout.game_aspect())
        loaded_b = game_aspect.load_memory(mem_b)
        mem_aspects = [v["aspect"] for v in loaded_b.values()]
        state_b = (seen_b, mem_aspects)
        out[f"16:11 配置下实际 16:9 画面经 3 票自动纠偏并写缓存：{state_b}"] = (
            abs(seen_b[-1] - 16 / 9) < layout.SAME_ASPECT
            and len(mem_aspects) == 1 and abs(mem_aspects[0] - 16 / 9) < layout.SAME_ASPECT
        )
        watcher.reset()

        clock = [0.0]
        watcher = game_aspect.AspectWatcher(clock=lambda: clock[0], guess=guess_a, bars=None, memory=mem_b)
        watcher.check(frame)
        init_c = layout.game_aspect()
        seen_c = []
        for screen in ("xp", "summary", "xp"):
            clock[0] += game_aspect.GUESS_SECONDS
            watcher.verify(frame, screen)
            seen_c.append(layout.game_aspect())
        loaded_c = game_aspect.load_memory(mem_b)
        state_c = (init_c, seen_c, loaded_c)
        out[f"命中旧缓存后画面恢复 16:11 时纳入文件比例自愈并删缓存：{state_c}"] = (
            init_c is not None and abs(init_c - 16 / 9) < layout.SAME_ASPECT
            and seen_c[-1] is not None and abs(seen_c[-1] - 16 / 11) < layout.SAME_ASPECT
            and loaded_c == {}
        )

        bad_vals = (float("inf"), float("nan"), True, "16:10", -1.0, 0.0, 10 ** 400)
        extra_custom = 17 / 12
        cands_custom = guess_a.candidates(frame, current=extra_custom)
        bad_cands_ok = (
            all(guess_a.candidates(frame, current=v) == cands_default for v in bad_vals)
            and all(guess_a.candidates(frame, extra=v) == cands_default
                    for v in (*bad_vals, b"16:10", bytearray(b"16:10"), np.array(1.5)))
            and guess_a.candidates(frame, extra=16 / 11) == cands_default
            and guess_a.candidates(frame, extra=extra_custom) == cands_custom
            and guess_a.candidates(frame, extra=np.array([extra_custom, 4 / 3])) == cands_custom
        )
        corrupt_shapes = []
        for raw in ('{"remembered": null}', '{"remembered": []}', '{"remembered": "bad"}'):
            mem_bad.write_text(raw, encoding="utf-8")
            corrupt_shapes.append(game_aspect.load_memory(mem_bad))
        huge = "1" + "0" * 400
        mem_bad.write_text(
            '{"remembered": {'
            '"bool": {"aspect": true, "seen": "大厅", "at": "2026-12-17 00:00:00"}, '
            '"inf": {"aspect": Infinity, "seen": "大厅", "at": "2026-12-17 00:00:00"}, '
            f'"huge": {{"aspect": {huge}, "seen": "大厅", "at": "2026-12-17 00:00:00"}}, '
            '"no_seen": {"aspect": 1.5, "at": "2026-12-17 00:00:00"}, '
            '"bad_at": {"aspect": 1.5, "seen": "大厅", "at": null}, '
            '"ok": {"aspect": 1.5, "seen": "大厅", "at": "2026-12-17 00:00:00"}'
            '}}',
            encoding="utf-8",
        )
        loaded_bad = game_aspect.load_memory(mem_bad)
        want_ok = {"ok": {"aspect": 1.5, "seen": "大厅", "at": "2026-12-17 00:00:00"}}
        out[f"非法比例值及损坏缓存结构均安全过滤：{(bad_cands_ok, corrupt_shapes, loaded_bad)}"] = (
            bad_cands_ok and corrupt_shapes == [{}, {}, {}] and loaded_bad == want_ok
        )
    finally:
        if watcher is not None:
            watcher.reset()
        VIDEO_CONFIG.unlink(missing_ok=True)
        mem_a.unlink(missing_ok=True)
        mem_b.unlink(missing_ok=True)
        mem_bad.unlink(missing_ok=True)
    return out


def roi_override_aspect_vote_checks():
    """启用校准 ROI 覆写时，默认 similarity 沿用校准框，official=True 与比例投票仍按官方布局区分候选比例，且兼容双参替身。"""
    out = {}
    det = ScreenDetector(None)
    cfg = det.cfg
    spec = cfg["screens"]["summary"]
    tmpl = load_template("summary")
    frame = np.full((1440, 2560, 3), 25, dtype=np.uint8)
    tx0, ty0, tx1, ty1 = layout.Mapping(frame.shape, cfg["base_resolution"], spec.get("anchor"), aspect=16 / 10).box(
        spec["template_box"]
    )
    piece = cv2.cvtColor(
        cv2.resize(tmpl, (max(1, tx1 - tx0), max(1, ty1 - ty0)), interpolation=cv2.INTER_AREA),
        cv2.COLOR_GRAY2BGR,
    )
    frame[ty0:ty0 + piece.shape[0], tx0:tx0 + piece.shape[1]] = piece

    rx0, ry0, rx1, ry1 = layout.Mapping(frame.shape, cfg["base_resolution"], spec.get("anchor"), aspect=16 / 10).box(
        spec["roi"]
    )
    det.set_roi_overrides({"summary_screen": (rx0, ry0, rx1 - rx0, ry1 - ry0)})

    class _EmptyLegends:
        cfg = {"aspect_margin": 0.15}

        def scores(self, _frame):
            return []

        def decide(self, _ranked):
            return None

    class _TwoArgScreen:
        cfg = {"aspect_margin": 0.08, "min_similarity": 0.5, "screens": {"summary": {"label": "总结页"}}}
        templates = {"summary": object()}

        def similarity(self, _frame, _name):
            aspect = layout.game_aspect()
            return 0.92 if aspect is not None and abs(aspect - 16 / 10) < layout.SAME_ASPECT else 0.30

    class _BrokenScreen:
        cfg = {"aspect_margin": 0.08, "min_similarity": 0.5, "screens": {"summary": {"label": "总结页"}}}
        templates = {"summary": object()}

        def similarity(self, _frame, _name, *, official=False):
            raise TypeError("broken internal similarity")

    try:
        default_scores = {}
        official_scores = {}
        for label, ratio in (("16:9", 16 / 9), ("16:10", 16 / 10), ("4:3", 4 / 3)):
            layout.set_game_aspect(ratio)
            default_scores[label] = det.similarity(frame, "summary")
            try:
                official_scores[label] = det.similarity(frame, "summary", official=True)
            except TypeError:
                official_scores[label] = None
        layout.set_game_aspect(None)
        margin = cfg["aspect_margin"]
        min_sim = spec.get("min_similarity", cfg["min_similarity"])
        default_locked = (
            default_scores["16:10"] is not None
            and default_scores["16:10"] >= min_sim
            and abs(default_scores["16:9"] - default_scores["16:10"]) < 1e-6
            and abs(default_scores["4:3"] - default_scores["16:10"]) < 1e-6
        )
        official_distinguishes = (
            all(score is not None for score in official_scores.values())
            and official_scores["16:10"] >= min_sim
            and official_scores["16:10"] - max(official_scores["16:9"], official_scores["4:3"]) >= margin
        )
        voted_ratio, voted_where = game_aspect.AspectGuess(_EmptyLegends(), lambda: [det]).vote(frame)
        voted_ok = (
            voted_ratio is not None
            and abs(voted_ratio - 16 / 10) < layout.SAME_ASPECT
            and voted_where == spec["label"]
        )
        out[f"启用 summary_screen 校准覆写：默认 similarity 沿用校准框，official=True 与投票区分 16:10（"
            f"default={default_scores}, official={official_scores}, vote={(voted_ratio, voted_where)}）"] = (
            default_locked and official_distinguishes and voted_ok
        )

        two_arg_ratio, two_arg_where = game_aspect.AspectGuess(_EmptyLegends(), lambda: [_TwoArgScreen()]).vote(frame)
        propagated = False
        try:
            game_aspect.AspectGuess(_EmptyLegends(), lambda: [_BrokenScreen()]).vote(frame)
        except TypeError as exc:
            propagated = "broken internal similarity" in str(exc)
        out[f"比例投票兼容双参替身且不吞内部 TypeError（vote={(two_arg_ratio, two_arg_where)}, propagated={propagated}）"] = (
            two_arg_ratio is not None
            and abs(two_arg_ratio - 16 / 10) < layout.SAME_ASPECT
            and two_arg_where == "总结页"
            and propagated
        )
    finally:
        layout.set_game_aspect(None)
    return out


def panel_checks():
    out = {}
    panel_app.app.config["DB"] = str(_TEMP / "panel.db")
    storage.connect(panel_app.app.config["DB"]).close()
    client, token = panel_app.app.test_client(), panel_app.app.config["TOKEN"]
    write_video_config(1, 2560, 1600)
    page = client.get("/settings").get_data(as_text=True)
    out["设置页：有\"游戏画面比例\"下拉框（默认自动检测），写出自动检测的结果"] = (
        'for="aspect-select"' in page and re.search(r'<option value="auto" selected>', page) is not None
        and "自动检测结果：" in page and "全屏 2560×1600" in page)
    saved = client.post("/settings/game-aspect", data={"token": token, "aspect": "4:3"}, follow_redirects=True)
    out["选 4:3 保存：记进设置，页面上选中 4:3，顶部提示"] = (
        app_settings.get(game_aspect.SETTING_KEY) == "4:3" and '<option value="4:3" selected>' in saved.get_data(as_text=True)
        and "游戏画面比例已改成" in saved.get_data(as_text=True))
    out["不认识的值（32:9）：拒绝"] = client.post("/settings/game-aspect", data={"token": token, "aspect": "32:9"}).status_code == 400
    wide = client.post("/settings/game-aspect", data={"token": token, "aspect": "21:9"}, follow_redirects=True)
    out["21:9（2026-11-30 加的）：下拉框里有、能选，按 64:27 换算"] = (
        app_settings.get(game_aspect.SETTING_KEY) == "21:9" and '<option value="21:9" selected>' in wide.get_data(as_text=True)
        and game_aspect.current()[0] == 64 / 27 and game_aspect.name(64 / 27) == "21:9")
    five = client.post("/settings/game-aspect", data={"token": token, "aspect": "5:4"}, follow_redirects=True)
    write_video_config(1, 1280, 1024)
    detected = client.get("/settings").get_data(as_text=True)
    out["5:4（2026-11-29 加的）：下拉框里有、能选；视频设置是全屏 1280×1024 时自动检测出 5:4"] = (
        app_settings.get(game_aspect.SETTING_KEY) == "5:4" and '<option value="5:4" selected>' in five.get_data(as_text=True)
        and '<span class="num">5:4</span>' in detected and "全屏 1280×1024" in detected)
    write_video_config(1, 2560, 1600)
    out["没带口令：拒绝"] = client.post("/settings/game-aspect", data={"aspect": "auto"}).status_code != 302
    quick = client.post("/settings/game-aspect", data={"token": token, "aspect": "16:9"}, headers={"X-Evo-Fetch": "1"})
    out["设置页改了就存（X-Evo-Fetch，2026-11-28）：回 JSON、不跳页面，结果写在这一行下面"] = (
        re.search(r'id="aspect-form" data-autosave', page) is not None and 'id="aspect-status"' in page
        and quick.status_code == 200 and quick.get_json() == {"ok": True, "text": "已保存：正在记录的话，几秒内就按新的比例识别", "reload": False}
        and app_settings.get(game_aspect.SETTING_KEY) == "16:9")
    app_settings.set_value(game_aspect.SETTING_KEY, "auto")
    VIDEO_CONFIG.unlink()
    page = client.get("/settings").get_data(as_text=True)
    out["没有视频设置文件：设置页说记录时看游戏画面认"] = "没找到 Apex 的视频设置文件，记录时看游戏画面认" in page
    return out


def resolution_panel_checks():
    out = {}
    panel_app.app.config["DB"] = str(_TEMP / "panel.db")
    storage.connect(panel_app.app.config["DB"]).close()
    client, token = panel_app.app.test_client(), panel_app.app.config["TOKEN"]
    prev = app_settings.get(game_window.RESOLUTION_KEY)
    prev_rec_enabled = app_settings.get("recording_enabled")
    prev_rec_size = app_settings.get("recording_size")
    try:
        app_settings.set_value(game_window.RESOLUTION_KEY, "auto")
        app_settings.set_value("recording_enabled", True)
        app_settings.set_value("recording_size", "native")
        with (mock.patch.object(game_window, "detected_screen_size", return_value=(2560, 1440)),
              mock.patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg.exe"),
              mock.patch.object(panel_recordings, "_obs_dir", return_value=None),
              mock.patch.object(panel_recordings, "PLAYBACK_DEVICES", return_value=[]),
              mock.patch.object(panel_recordings, "MICROPHONES", return_value=[])):
            page = client.get("/settings").get_data(as_text=True)
        out["设置页：屏幕分辨率改为右对齐表单行（无 info-grid），默认自动检测并显示实测物理分辨率"] = (
            'id="resolution-form"' in page and 'id="resolution-select"' in page and 'class="info-grid"' not in page
            and "自动检测结果：" in page and "2560 × 1440" in page and "当前主显示器" in page
            and "按 2560 × 1440 算" in page
            and re.search(r'<option value="auto" selected>', page) is not None
            and 'value="custom"' in page and 'id="resolution-custom" hidden' in page
            and re.search(r'id="resolution-width"[^>]*value=""', page) is not None
            and re.search(r'id="resolution-height"[^>]*value=""', page) is not None)

        with mock.patch.object(game_window, "detected_screen_size", return_value=None):
            no_det = client.get("/settings").get_data(as_text=True)
        out["设置页：未读到主显示器时给出提示文案"] = "暂未读到主显示器分辨率" in no_det

        out["屏幕分辨率接口没带口令：拒绝"] = (
            client.post("/settings/resolution", data={"resolution": "auto"}).status_code == 403)

        r_match = client.post("/settings/resolution", data={"token": token, "resolution": "2560x1440"},
                              headers={"X-Evo-Fetch": "1"})
        with mock.patch.object(game_window, "detected_screen_size", return_value=(2560, 1440)):
            match_page = client.get("/settings").get_data(as_text=True)
        out["选预设与实测相同时：无不一致提醒"] = (
            r_match.status_code == 200 and r_match.get_json() == {"ok": True, "text": "已保存", "reload": True}
            and '<option value="2560x1440" selected>' in match_page
            and "当前手动设置与检测结果不同" not in match_page
            and re.search(r'id="resolution-width"[^>]*value=""', match_page) is not None
            and re.search(r'id="resolution-height"[^>]*value=""', match_page) is not None)

        r_preset = client.post("/settings/resolution", data={"token": token, "resolution": "1920x1080"},
                               headers={"X-Evo-Fetch": "1"})
        with (mock.patch.object(game_window, "detected_screen_size", return_value=(2560, 1440)),
              mock.patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg.exe"),
              mock.patch.object(panel_recordings, "_obs_dir", return_value=None),
              mock.patch.object(panel_recordings, "PLAYBACK_DEVICES", return_value=[]),
              mock.patch.object(panel_recordings, "MICROPHONES", return_value=[])):
            mismatch_page = client.get("/settings").get_data(as_text=True)
        out["选预设 1920×1080：autosave 回 reload=True，与实测不同时出现提醒且录像估算按 1920×1080"] = (
            r_preset.status_code == 200 and r_preset.get_json() == {"ok": True, "text": "已保存", "reload": True}
            and app_settings.get(game_window.RESOLUTION_KEY) == "1920x1080"
            and "当前手动设置与检测结果不同，对局识别仍以游戏实际画面为准" in mismatch_page
            and "按 1920 × 1080 算" in mismatch_page)

        r_custom = client.post("/settings/resolution",
                               data={"token": token, "resolution": "custom", "width": "1920", "height": "1280"},
                               headers={"X-Evo-Fetch": "1"})
        with mock.patch.object(game_window, "detected_screen_size", return_value=(2560, 1440)):
            custom_page = client.get("/settings").get_data(as_text=True)
        out["自定义 1920×1280：保存成功，刷新后选中自定义并展开输入框回填宽高"] = (
            r_custom.status_code == 200 and r_custom.get_json() == {"ok": True, "text": "已保存", "reload": True}
            and app_settings.get(game_window.RESOLUTION_KEY) == "1920x1280"
            and '<option value="custom" selected>' in custom_page
            and re.search(r'id="resolution-custom"\s*>', custom_page) is not None
            and 'value="1920"' in custom_page and 'value="1280"' in custom_page)

        bad_custom = [
            {"resolution": "custom", "width": "639", "height": "1080"},
            {"resolution": "custom", "width": "15361", "height": "1080"},
            {"resolution": "custom", "width": "abc", "height": "1080"},
            {"resolution": "custom", "width": "", "height": "1080"},
        ]
        bad_presets = [
            {"resolution": "3200x1800"},
            {"resolution": "bogus"},
        ]
        bad_custom_fetch = [client.post("/settings/resolution", data={"token": token, **d}, headers={"X-Evo-Fetch": "1"})
                            for d in bad_custom]
        bad_preset_fetch = [client.post("/settings/resolution", data={"token": token, **d}, headers={"X-Evo-Fetch": "1"})
                            for d in bad_presets]
        bad_plain = client.post("/settings/resolution", data={"token": token, "resolution": "custom", "width": "100", "height": "100"})
        bad_plain_preset = client.post("/settings/resolution", data={"token": token, "resolution": "3200x1800"})
        out["非法自定义宽高或未知预设：返回 400 且不覆盖已保存设置"] = (
            all(r.status_code == 400 and r.get_json() == {"ok": False, "text": "没保存：宽和高都要填 640 到 15360 之间的整数", "reload": False}
                for r in bad_custom_fetch)
            and all(r.status_code == 400 and r.get_json() == {"ok": False, "text": "没保存：不是可选的预设", "reload": False}
                    for r in bad_preset_fetch)
            and bad_plain.status_code == 400 and bad_plain_preset.status_code == 400
            and app_settings.get(game_window.RESOLUTION_KEY) == "1920x1280")

        r_auto = client.post("/settings/resolution", data={"token": token, "resolution": "auto"},
                             headers={"X-Evo-Fetch": "1"})
        with mock.patch.object(game_window, "detected_screen_size", return_value=(2560, 1440)):
            auto_page = client.get("/settings").get_data(as_text=True)
        out["切回自动检测：保存 auto，隐藏自定义输入框且无不一致提醒"] = (
            r_auto.status_code == 200 and r_auto.get_json() == {"ok": True, "text": "已保存", "reload": True}
            and app_settings.get(game_window.RESOLUTION_KEY) == "auto"
            and 'id="resolution-custom" hidden' in auto_page
            and "当前手动设置与检测结果不同" not in auto_page)
    finally:
        app_settings.set_value(game_window.RESOLUTION_KEY, prev)
        app_settings.set_value("recording_enabled", prev_rec_enabled)
        app_settings.set_value("recording_size", prev_rec_size)
    return out


def frame_of(folder, prefix):
    return load(glob.glob(str(folder / f"{prefix}_*.jpg"))[0])


def screenshot_checks(engine, folder, aspect, key):
    out = {}
    detector, hud, lobby = ScreenDetector(engine), Hud(engine), LobbyReader(engine)
    images = {p: frame_of(folder, p) for p in {*key["screens"], *key["lobby"], *key["eliminated"], key["hud"][0]}}
    layout.set_game_aspect(None)
    as_16_9 = [p for p, want in key["screens"].items() if detector.detect(images[p]) == want]
    out[f"当作 16:9 时认不出（{len(as_16_9)}/{len(key['screens'])} 张认得出）"] = not as_16_9
    layout.set_game_aspect(aspect)
    got = {p: detector.detect(img) for p, img in images.items() if p in key["screens"]}
    out[f"画面判断：大厅、淘汰画面、总结页、经验值页都认得出（{got}）"] = got == key["screens"]
    prefix, want = key["summary"]
    results, _ = read_summary(engine, frame_of(folder, prefix), load_config("summary.json"))
    got = {k: results[k]["value"] for k in want}
    out[f"总结页 {prefix}：{got}"] = got == want
    prefix, want = key["xp"]
    xp, _ = read_xp(engine, frame_of(folder, prefix), load_config("xp.json"))
    got = {k: xp[k] for k in want}
    out[f"经验值页 {prefix}：{got}"] = got == want
    got = {p: (r["tier"], r["division"], r["progress"]) for p in key["lobby"] for r in [lobby.read(images[p])]}
    out[f"大厅段位和段内分数：{got}"] = got == key["lobby"]
    got = {p: read_eliminated(engine, images[p], load_config("eliminated.json"))["placement"] for p in key["eliminated"]}
    out[f"淘汰画面名次：{got}"] = got == key["eliminated"]
    prefix, legend, knocked, want = key["hud"]
    img = images[prefix]
    values, _, _ = hud.read_top(hud.top_snip(img))
    got = (hud.own_legend(img), hud.knocked(img), {k: values[k] for k in want})
    out[f"对局中 {prefix}：自己的传奇、倒地、右上角 {got}"] = got == (legend, knocked, want)
    got = {p: detector.detect(frame_of(folder, p)) for p in key["start"]}
    start = read_match_start(engine, frame_of(folder, next(iter(key["start"]))), load_config("match_start.json"))
    text = f"开局横幅只有\"排位赛\"（跳伞制）：认得出、读出排位和地图，选传奇等画面不算（{got}，读到 {start['mode']}、{start['map']}）"
    out[text] = got == key["start"] and (start["mode"], start["map"]) == ("ranked", "奥林匹斯")
    layout.set_game_aspect(None)
    return out


def kp_row_checks(engine):
    """击杀 / 助攻 / 老板分那一行（先找图标再读数字）：16:10 这局第一次击杀以后，每张自己的界面都应读出 1 / 0 / 0。
    以前按固定位置读，"1"比"0"窄、后面的数字往左挪，助攻一次都没读出来。"""
    hud = Hud(engine)
    layout.set_game_aspect(16 / 10)
    counts = {"对": 0, "留空": 0, "错": 0, "没显示": 0}
    for path in sorted(glob.glob(str(ASPECT_16_10 / "*.jpg")))[159:271]:  # 第一次击杀（0160）以后到成盒
        img = load(path)
        if hud.own_legend(img) is None:
            continue
        values, _, shown = hud.read_top(hud.top_snip(img))
        got = [values[k] for k in KP_ROW]
        if not set(KP_ROW) <= shown:
            counts["没显示"] += 1
        elif got == [1, 0, 0]:
            counts["对"] += 1
        elif all(v in (want, None) for v, want in zip(got, (1, 0, 0))):
            counts["留空"] += 1
        else:
            counts["错"] += 1
    layout.set_game_aspect(None)
    total = sum(counts.values())
    return {f"16:10 这局击杀那一行：{counts}（读错的为 0，读出全部三项的至少 90%）":
            counts["错"] == 0 and counts["没显示"] == 0 and counts["对"] >= 0.9 * total}


def guess_checks():
    """看游戏画面认比例（game_aspect.AspectGuess）：每段截图按时间顺序一张一张认（大的每几张取一张），
    投出来的票都要是正确的比例，而且够定下来。不用识别引擎。"""
    out = {}
    screens = GameScreens(None)
    season = SeasonPage(None).detector  # 录入模式里的数据页
    guess = game_aspect.AspectGuess(LegendDetector(), lambda: [*screens.detectors.values(), season])
    for folder, want, step in GUESS_FOLDERS:
        if not folder.is_dir():
            print(f"  ⏭ 跳过 {folder.name}：截图不在这台电脑上")
            continue
        files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".png"))[::step]
        votes = Counter()
        for path in files:
            img = load(str(path))
            if img.shape[0] < 500:  # 测试工具存的缩略图
                continue
            found, _ = guess.vote(img)
            if found is not None:
                votes[game_aspect.name(found)] += 1
        out[f"{folder.parent.name}/{folder.name}（{want}）：{len(files)} 张投出 {dict(votes)}"] = (
            set(votes) == {want} and votes[want] >= game_aspect.GUESS_VOTES)
    out["认完换算回原来的比例"] = layout.game_aspect() is None
    return out


def s31_checks():
    """第 31 赛季的两局（4:3 拉伸、原生 16:9）：视频设置文件不存在，整局重放：认出比例，这一局、队友的传奇、大厅读数都对。"""
    out = {}
    for name, ratio, want, mates, lobbies in S31_MATCHES:
        folder = SHOTS / "s31" / name
        if not folder.is_dir():
            print(f"  ⏭ 跳过 {name}：截图不在这台电脑上")
            continue
        VIDEO_CONFIG.unlink(missing_ok=True)
        rows, _, log = run_collect(sorted(glob.glob(str(folder / "*.jpg"))), load)
        conn = storage.connect(fake_game.last_db)
        got_mates = {r["legend"] for r in conn.execute("SELECT legend FROM teammates")}
        got_lobby = [tuple(r) for r in conn.execute("SELECT rank_tier, rank_division, rank_progress FROM lobby_readings")]
        conn.close()
        line = next((l for l in log if "看游戏画面认出" in l), "没有")
        out[f"{name}：看游戏画面认出 {ratio}（{line}）"] = line.startswith(f"游戏画面比例：{ratio}（")
        got = {k: rows[0][k] for k in want} if len(rows) == 1 else rows
        out[f"{name}：记下 1 局 {got}"] = got == want and bool(rows[0]["player_name"])
        out[f"{name}：两名队友的传奇 {got_mates}、大厅读数 {got_lobby}"] = got_mates == mates and got_lobby == lobbies
    return out


def replay_checks(folder, w, h, want_rows, ratio, guess=False):
    """guess：视频设置文件里没有分辨率（1diot 那种），要记录程序自己看游戏画面认出来。"""
    if guess:
        VIDEO_CONFIG.write_text('"VideoConfig"\n{\n\t"setting.fullscreen"\t\t"1"\n}\n', encoding="utf-16")
    else:
        write_video_config(1, w, h)
    rows, _, log = run_collect(sorted(glob.glob(str(folder / "*.jpg"))), load)
    VIDEO_CONFIG.unlink()
    if guess:
        line = next((l for l in log if "看游戏画面认出" in l), "没有")
        out = {f"看游戏画面认出 {ratio}（日志：{line}）": line.startswith(f"游戏画面比例：{ratio}（")}
    else:
        out = {f"自动检测出 {ratio}（日志：{next((l for l in log if '游戏画面比例' in l), '没有')}）":
               any(l.startswith(f"游戏画面比例：{ratio}（自动检测") for l in log)}
    out[f"记下 {len(want_rows)} 局（{len(rows)}）"] = len(rows) == len(want_rows)
    for i, (row, want) in enumerate(zip(rows, want_rows), 1):
        got = {k: row[k] for k in want}
        out[f"第 {i} 局：{got}"] = got == want
    out["每局都认出了玩家名"] = bool(rows) and all(r["player_name"] for r in rows)
    out["大厅校准：前后两次大厅总分之差和中间各局 RP 加起来对得上"] = any("对上了" in l for l in log)
    return out


def main():
    print("游戏画面比例（16:9 / 16:10 / 4:3 / 5:4 / 21:9）和黑边")
    checks = {**layout_checks(), **bars_checks(), **detect_checks(), **guess_watcher_checks(), **panel_checks(),
              **resolution_panel_checks(), **custom_aspect_verify_checks(), **roi_override_aspect_vote_checks()}
    checks.update({f"第 31 赛季：{k}": v for k, v in s31_checks().items()})
    if not (ASPECT_16_10.is_dir() and ASPECT_4_3.is_dir()):
        print(f"  ⏭ 跳过截图部分：找不到 {ASPECT_16_10} 或 {ASPECT_4_3}（截图不在仓库里）")
        return report(checks)
    checks.update({f"看游戏画面认比例：{k}": v for k, v in guess_checks().items()})
    engine = create_engine(SMALL_CROP_PARAMS)
    for name, folder, aspect, key in (("16:10", ASPECT_16_10, 16 / 10, KEY_16_10), ("4:3", ASPECT_4_3, 4 / 3, KEY_4_3)):
        checks.update({f"{name}：{k}": v for k, v in screenshot_checks(engine, folder, aspect, key).items()})
    checks.update(kp_row_checks(engine))
    checks.update({f"16:10 整局重放：{k}": v for k, v in replay_checks(ASPECT_16_10, 2560, 1600, ROWS_16_10, "16:10").items()})
    checks.update({f"4:3 两局重放：{k}": v for k, v in replay_checks(ASPECT_4_3, 2560, 1920, ROWS_4_3, "4:3").items()})
    checks.update({f"4:3 两局重放、视频设置文件里没有分辨率：{k}": v
                   for k, v in replay_checks(ASPECT_4_3, 2560, 1920, ROWS_4_3, "4:3", guess=True).items()})
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
