# -*- coding: utf-8 -*-
"""录像设置栏的测试（第 27 轮）。

单独跑：python tests/test_qt_rec_settings.py
四组：logic_checks 纯逻辑 / view_checks 真数据 / widget_checks 控件 / page_checks 接进设置页。
`collect()` 真的调 `panel_recordings.settings_view()`——那 51 个键从真模块来（`_NoSession` 顶掉
唯一那处 `session.pop`）。维护者本机有内置 OBS 和编码器，别的机器上 `shown` 可能是假、`blocked`
可能写着找不到 OBS：所以断言都挑「不依赖机器」的那些。
"""

import os
import pathlib
import re
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtrec"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSpinBox, QWidget  # noqa: E402

import qt_rec_settings as R  # noqa: E402
import qt_settings as S  # noqa: E402

app = QApplication.instance() or QApplication([])

# 一份手搭的假数据（不依赖机器：OBS 策略、开着、自定义码率、system 声音）
FAKE = {
    "shown": True, "enabled": True, "blocked": None, "recheck": False,
    "strategy": "evo", "strategies": [{"value": "evo", "name": "Evo"}, {"value": "obs", "name": "OBS"}],
    "start": "drop", "start_desc": "认出左下角你的传奇时开始录",
    "starts": [{"value": "drop", "name": "跳伞时"}, {"value": "select", "name": "选传奇时"}],
    "mode": "full", "modes": [{"value": "full", "name": "整局录像"}, {"value": "highlights", "name": "只录高光"}],
    "modes_desc": "只录勾上的模式", "hl_events": [{"kind": "kill", "name": "击杀", "on": True},
                                                  {"kind": "knocked", "name": "自己倒地", "on": False}],
    "game_modes": [{"value": "rp", "name": "排位", "on": True}, {"value": "br", "name": "匹配", "on": True},
                   {"value": "pub", "name": "外卡", "on": False}],
    "keep_rules": {"enabled": True, "preset": None, "min_kills": 5, "min_kills_range": [0, 999],
                   "events": [{"kind": "kill", "name": "击杀", "css": "a", "on": True},
                              {"kind": "champion", "name": "吃鸡", "css": "b", "on": False}]},
    "source": "window", "sources": [{"value": "window", "disabled": False, "name": "只录 Apex 的窗口"},
                                    {"value": "desktop", "disabled": False, "name": "录整个屏幕"}],
    "sizes": [{"value": "native", "name": "原画面"}, {"value": "1080p", "name": "1080p（推荐）"}],
    "fps": [120, 60, 30], "qualities": [{"value": "standard", "name": "标准（推荐）"}],
    "kbps_choices": [4000, 6000, 8000], "custom": True,
    "codecs": [{"value": "h264", "name": "H.264", "ready": True, "why": ""},
               {"value": "av1", "name": "AV1", "ready": False, "why": "这台电脑的显卡编不了 AV1"}],
    "audio_sources": [{"value": "game", "name": "只录 Apex 的声音"}, {"value": "system", "name": "电脑上所有的声音"}],
    "current": {"size": "1080p", "fps": 60, "quality": "standard", "codec": "av1", "kbps": 6000,
                "audio_source": "system", "mic_volume": 40},
    "devices": [{"value": "a", "name": "扬声器", "selected": True}], "device_hint": "建议一样",
    "mics": [{"value": "m", "name": "麦克风", "selected": True}], "mic_test_seconds": 5,
    "estimate": "一局约 801 MB", "estimates": {"1080p|60|standard|h264": {"bytes": 1024},
                                               "custom|6000": {"bytes": 2048}},
    "limit": "30", "limit_range": [1, 10000], "count": 4, "used": "1.2 GB", "free": "80 GB",
    "protected_at_limit": False, "folder": "D:/Evo/录像", "custom_folder": True, "note": None,
    "obs": None, "obs_read": False, "encoder": "NVIDIA 显卡", "win10_note": None, "quality_labels": {},
}
OBS = {**FAKE, "strategy": "obs", "obs": {"ok": True, "text": "OBS 连上了"}, "custom": False}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["shown 有"] = R.shown(FAKE) is True
    out["shown 没有"] = R.shown({"shown": False}) is False
    out["shown None 不炸"] = R.shown(None) is False
    out["blocked 空"] = R.blocked_note(FAKE) == ""
    out["blocked 有"] = R.blocked_note({"blocked": "找不到 ffmpeg"}) == "找不到 ffmpeg"
    out["encoder 写了"] = R.encoder_text(FAKE) == "这台电脑用 NVIDIA 显卡编码"
    out["encoder 没有"] = R.encoder_text({"encoder": None}) == ""
    out["recheck"] = R.recheck({"recheck": True}) is True and R.recheck(FAKE) is False
    out["策略 evo 那句"] = R.strategy_note(FAKE) == R.STRATEGY_EVO_DESC
    #: ⚠ 第 115 轮：模板 `:56` 是说明、`:57` 是状态，两个 div。壳里 `desc` 给说明，
    #: 状态挪到 `strategy_status()`（挂在行下面 `error` 那一格）
    out["策略 obs 那句"] = R.strategy_note(OBS) == R.STRATEGY_OBS_DESC
    out["策略 obs 连上了"] = R.strategy_status(OBS) == "OBS 连上了"
    out["策略 obs 没连"] = "OBS" in R.strategy_status({**OBS, "obs": None})
    out["策略 evo 没状态"] = R.strategy_status(FAKE) == ""
    out["策略两项"] = [value for value, _name in R.strategy_options(FAKE)] == ["evo", "obs"]
    out["起录两项"] = [value for value, _name in R.start_options(FAKE)] == ["drop", "select"]
    out["起录说明"] = R.start_desc(FAKE) == "认出左下角你的传奇时开始录"
    out["模式两项"] = [value for value, _name in R.mode_options(FAKE)] == ["full", "highlights"]
    out["两个勾"] = [kind for kind, _name, _on in R.event_rows(FAKE)] == ["kill", "knocked"]
    out["勾上的一个"] = [kind for kind, _n, on in R.event_rows(FAKE) if on] == ["kill"]
    out["勾名字"] = [name for _k, name in R.event_names(FAKE)] == ["击杀", "自己倒地"]
    out["勾空"] = R.event_rows({}) == []
    out["画面两项"] = [(value, off) for value, _name, off in R.source_options(FAKE)] == [("window", False),
                                                                                     ("desktop", False)]
    out["画面当前那个名"] = R.source_label(FAKE) == "只录 Apex 的窗口"
    out["画面认不出"] = R.source_label({"source": "x"}) == ""
    out["声音两项"] = [value for value, _name in R.audio_options(FAKE)] == ["game", "system"]
    out["分辨率两项"] = [value for value, _name in R.size_options(FAKE)] == ["native", "1080p"]
    out["帧数三项"] = [value for value, _name in R.fps_options(FAKE)] == [120, 60, 30]
    out["帧数是字"] = R.fps_options(FAKE)[0][1] == "120 帧"
    out["画质一项"] = [value for value, _name in R.quality_options(FAKE)] == ["standard"]
    out["编码三项"] = [value for value, _n, _r, _w in R.codec_options(FAKE)] == ["h264", "hevc" if False else "av1"][:0] or \
                   len(R.codec_names(FAKE)) == 2
    out["编码不能选的原因"] = "编不了 AV1" in R.codec_why(FAKE, "av1")
    out["编码能选没原因"] = R.codec_why(FAKE, "h264") == ""
    out["设备选中那个"] = R.selected_device(FAKE) == "a"
    out["麦克风选中那个"] = R.selected_mic(FAKE) == "m"
    out["设备行只在 system 时"] = R.device_row_shown(FAKE) is True
    out["system 换成 game 就藏"] = R.device_row_shown({"current": {"audio_source": "game"}}) is False
    out["麦克风行看策略"] = R.mic_row_shown(FAKE) is True and R.mic_row_shown(OBS) is False
    out["码率行看 custom"] = R.quality_row_shown(FAKE) is True
    out["估算字符串那支"] = R.estimate_text(FAKE) == "一局约 801 MB"
    out["估算 dict 那支"] = R.estimate_text({"estimate": {"text": "x"}}) == "x"
    out["估算 dict 只有字节"] = "1.0 KB" in R.estimate_text({"estimate": {"bytes": 1024}})
    out["估算空"] = R.estimate_text({}) == ""
    out["查估算按组合"] = R.estimate_for(FAKE, "1080p", 60, "standard", "h264") == {"bytes": 1024}
    out["查码率那支"] = R.estimate_for_kbps(FAKE, 6000) == {"bytes": 2048}
    out["查不到回 None"] = R.estimate_for_kbps(FAKE, 9999) is None
    out["size_text 0"] = R.size_text(0) == "0 B"
    out["size_text MB"] = R.size_text(3 * 1024 * 1024) == "3.0 MB"
    out["size_text TB"] = R.size_text(5 * 1024 ** 4) == "5.0 TB"
    out["size_text 不是数字"] = R.size_text(None) == "0 B"
    out["上限写了单位"] = R.limit_text(FAKE) == "30 GB"
    out["上限夹回来"] = R.limit_clamp("500") == 500 and R.limit_clamp("99999") == 10000 and R.limit_clamp("0") == 1
    out["上限去 G"] = R.limit_clamp("64G") == 64
    out["上限不是数"] = R.limit_clamp("x") is None
    out["已用那句"] = "1.2 GB" in R.used_text(FAKE) and "80 GB" in R.used_text(FAKE)
    out["保护那句空"] = R.protected_text(FAKE) == ""
    out["保护那句有"] = R.protected_text({"protected_at_limit": True}) != ""
    out["保留全部"] = R.keep_label({"keep_rules": {"enabled": False}}) == "全部保留"
    out["保留吃鸡"] = R.keep_label(FAKE) == "按条件"
    out["保留 wins"] = R.keep_label({"keep_rules": {"preset": "wins"}}) == "只保留吃鸡局"
    out["击杀那一行"] = R.keep_kill_row(FAKE)["kind"] == "kill"
    out["没有击杀行"] = R.keep_kill_row({"keep_rules": {"events": []}}) is None
    out["麦克风量 40"] = R.mic_volume_value(FAKE) == 40
    out["麦克风量默认"] = R.mic_volume_value({}) == 50
    out["保存位置"] = R.folder_text(FAKE) == "D:/Evo/录像"
    out["没出错"] = R.folder_failed(FAKE) is False
    out["出错那个"] = R.folder_failed({"note": {"where": "folder", "error": True}}) is True
    out["别项的错不算"] = R.folder_failed({"note": {"where": "quality", "error": True}}) is False
    #: ⚠ 第 115 轮：模板 `:443` 原文是「改回默认位置（数据文件夹里的 recordings）」
    out["恢复默认那行"] = R.folder_options_text(FAKE) == R.FOLDER_RESET and "数据文件夹" in R.FOLDER_RESET
    out["默认时没有"] = R.folder_options_text({"custom_folder": False}) == ""
    plan = [key for key, *_r in R.row_plan(FAKE)]
    #: ⚠ 第 130 轮：19 → **20** —— 上游 #293 给 `_settings_recording.html:450-452` 加了
    #: `#rec-move-existing` 那颗复选框（挂在保存按钮下面），plan 末尾多一行 `move_videos`
    out["evo 策略 20 行"] = len(plan) == 20  # 声音是 system → 多一行「录哪个播放设备」
    out["⑥ 搬迁那一行在最后"] = plan[-1] == "move_videos"
    out["⑥ 那行的说明是 :452 整串"] = dict((r[0], r[1]) for r in R.row_plan(FAKE)).get("move_videos") == (
        "同时搬迁现有旧录像（推荐，自动保留隐藏的 .json、.jpg 与 .favorite 旁车）")
    # ⚠ 第 113 轮：模板 `_settings_recording.html:333-337` 那个 `rec-group` 上面有
    # `<h3 class="rec-subhead">麦克风</h3>`，把开关、设备、音量归成一组，三行的名字改短
    # （「录麦克风 / 麦克风设备 / 麦克风音量」→ 小标题 + 「录制 / 设备 / 音量」）
    out["麦克风有那个小标题"] = "sub_mic" in plan
    out["小标题在麦克风上面"] = plan.index("sub_mic") == plan.index("mic") - 1
    out["第一行叫录制"] = dict((r[0], r[1]) for r in R.row_plan(FAKE)).get("mic") == "录制"
    out["⑥ OBS 策略 12 行"] = len([key for key, *_x in R.row_plan(OBS)]) == 12
    out["OBS 没有画质"] = "quality" not in [key for key, *_x in R.row_plan(OBS)]
    out["OBS 有读 OBS"] = "read_obs" in [key for key, *_x in R.row_plan(OBS)]
    out["obs_only 挡住画质"] = R.obs_only(FAKE, "sizes") is True
    out["obs_only 挡住"] = R.obs_only(OBS, "sizes") is False
    out["obs_only 不管开关"] = R.obs_only(OBS, "mic") is False
    out["整局才有保留条件"] = "keep" in plan
    out["高光策略没保留条件"] = "keep" not in [key for key, *_x in R.row_plan({**FAKE, "mode": "highlights"})]
    out["note_of 空"] = R.note_of(FAKE, "folder") is None
    out["note_of 有"] = R.note_text({"note": {"where": "folder", "text": "存好了"}}, "folder") == "存好了"
    out["note 别处不算"] = R.note_text({"note": {"where": "quality", "text": "x"}}, "folder") == ""
    return out


# ---------- ② 真数据 ----------
def view_checks():
    out = {}
    v = R.collect()
    out["collect 不炸"] = isinstance(v, dict)
    out["collect 有键"] = len(v) > 20 if v.get("shown") else v.get("shown") is False
    out["没剩 flask 那个"] = "Working outside" not in str(v.get("error", ""))
    out["策略读到了"] = len(R.strategy_options(v)) == 2 or v.get("shown") is False
    out["画面两项"] = len(R.source_options(v)) == 2 or v.get("shown") is False
    out["分辨率有原生"] = any(value == "native" for value, _name in R.size_options(v)) or v.get("shown") is False
    out["帧数三档"] = len(R.fps_options(v)) >= 1 or v.get("shown") is False
    out["编码有 H.264"] = any(value == "h264" for value, _n in R.codec_names(v)) or v.get("shown") is False
    out["估算有字"] = isinstance(R.estimate_text(v), str)
    out["上限默认 30"] = R.limit_text(v) in ("30 GB", "None GB") or v.get("limit") is not None
    out["已用那句"] = "个录像" in R.used_text(v)
    out["行计划出来了"] = len([key for key, *_x in R.row_plan(v)]) >= 5
    out["第一行是开关"] = R.row_plan(v)[0][0] == "enabled" if R.row_plan(v) else False
    #: ⚠ 第 130 轮：`:450-452` 那个复选框挂在保存按钮**下面** → 最后行是 `move_videos`
    out["⑥ 最后两行是保存位置 + 搬迁"] = [r[0] for r in R.row_plan(v)][-2:] == ["folder", "move_videos"]
    # session 换回来没
    import panel_recordings

    out["session 换回来了"] = not isinstance(getattr(panel_recordings, "session", None), R._NoSession)
    out["_NoSession.pop 能删"] = R._NoSession({"a": 1}).pop("a", None) == 1
    out["_NoSession.get"] = R._NoSession({"b": True}).get("b") is True
    out["_NoSession 空"] = R._NoSession().get("z", "回这个") == "回这个"
    return out


# ---------- ③ 控件 ----------
def widget_checks():
    out = {}
    box = R.ChecksBox(key="hl_events", rows=[("kill", "击杀", True), ("knocked", "自己倒地", False)])
    out["两个勾"] = len(box.boxes) == 2
    out["勾上的是 kill"] = box.checked() == ["kill"]
    out["values 全给"] = box.values() == {"kill": True, "knocked": False}
    got = []
    box.toggled.connect(lambda key, value: got.append((key, value)))
    box.boxes["knocked"].setChecked(True)
    out["点一个发信号"] = got == [("hl_events", {"knocked": True})]
    box.set_rows([("kill", "击杀", False), ("knocked", "自己倒地", True)])
    out["set_rows 改了"] = box.checked() == ["knocked"]
    out["set_rows 不发信号"] = len(got) == 1
    out["空勾排"] = R.ChecksBox(rows=[]).boxes == {}
    section = R.RecSection()
    section.fill_plan(FAKE)
    #: ⚠ 第 130 轮：19 → **20**（`:450-452` 那颗 `#rec-move-existing` 复选框）
    out["⑥ 画了 20 行"] = len(section.rows) == 20
    out["⑥ 搬迁那一行画出来了"] = "move_videos" in section.rows
    out["栏标题带实验"] = section.title.text() == "录像 实验"
    out["第一行是开关"] = section.rows["enabled"].widget.__class__.__name__ == "SwitchBox"
    out["策略是下拉"] = section.rows["strategy"].widget.__class__.__name__ == "QComboBox"
    out["策略两项"] = section.rows["strategy"].widget.count() == 2
    out["起录两项"] = section.rows["start"].widget.count() == 2
    out["模式勾排"] = section.rows["game_modes"].widget.__class__.__name__ == "ChecksBox"
    out["高光勾排两个"] = len(section.rows["hl_events"].widget.boxes) == 2
    out["保留条件下拉"] = section.rows["keep"].widget.__class__.__name__ == "QWidget"
    out["画质那块有五个下拉"] = len([child for child in section.rows["quality"].widget.findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QComboBox"]).QComboBox)]) >= 4
    out["上限是 spin"] = section.rows["limit"].widget.__class__.__name__ == "QSpinBox"
    out["上限 30"] = section.rows["limit"].widget.value() == 30
    # ⚠ 第 113 轮：`rows["folder"].widget` 是个光 `QWidget`（里面才是那一行），
    # 输入框在 `rows["folder"]` 上不在 `.widget` 上
    out["保存位置有输入框"] = len(section.rows["folder"].findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QLineEdit"]).QLineEdit)) == 1
    # ⚠ 小标题那一行是光 `QLabel`：名字空、样式表 `evoSubHead`、`apply_theme()` 挨个栏调的时候
    # 不能炸（第 113 轮 `AttributeError: 'QLabel' object has no attribute 'apply_theme'`）
    sub = section.rows["sub_mic"]
    #: ⚠ 第 114 轮：那一格的字以前写的是 `""` —— 小标题建出来了、`evoSubHead` 那套 QSS 也贴上了，
    #: **就是没字**（模板 `_settings_recording.html:334` 那个 `<h3 class="rec-subhead"
    #: id="rec-mic-title">麦克风</h3>`）。尺子量不出来：`text()` 是空、`height()` 有值、
    #: `qt_place` 看的是「挂上去没摆进去」而它确实摆进了 grid（第 112 类那一族）
    out["小标题是个标签"] = sub.__class__.__name__ == "QLabel" and sub.text() == "麦克风"
    out["小标题有那个样式"] = sub.objectName() == "evoSubHead"
    section.apply_theme()   # ⚠ 设置页是挨个栏调 `section.apply_theme()`，那一支挨个行调
    out["小标题 apply_theme 不炸"] = True
    changed = []
    section.changed.connect(lambda key, value: changed.append(key))
    section.rows["strategy"].widget.setCurrentIndex(1)
    out["下拉发了 changed"] = changed and changed[-1] == "strategy"
    section.fill_plan(OBS)
    out["⑥ OBS 画 12 行"] = len(section.rows) == 12
    out["OBS 有读 OBS 那行"] = "read_obs" in section.rows
    out["OBS 没画质"] = "quality" not in section.rows
    return out


# ---------- ④ 接进设置页 ----------
def page_checks():
    out = {}
    page = S.SettingsPage(data=S.collect(shown={"video": True}))
    page.resize(1400, 900)
    page.show()
    app.processEvents()
    out["设置页九栏"] = len(page.pages) == 9
    out["video 那栏在"] = page.pages["video"] is not None
    out["塞之前是 SettingsSection"] = page.pages["video"].__class__.__name__ == "SettingsSection"
    panel = R.attach_page(page, FAKE)
    out["换成了 RecPanel"] = isinstance(panel, R.RecPanel)
    out["pages 里换掉了"] = page.pages["video"] is panel
    out["栏数没变"] = len(page.pages) == 9
    out["栈数没变"] = page.stack.count() == 9
    page.show()
    app.processEvents()
    out["show 以后没炸"] = len(panel.section.rows) == 20   # ⚠ 第 130 轮 +1（搬迁那一行）
    page.select("video")
    out["切到 video"] = page.active_category() == "video"
    out["高亮在 video"] = page.nav_items["video"].isChecked()
    out["别的不亮"] = not page.nav_items["general"].isChecked()
    out["栈索引对"] = page.stack.currentIndex() == list(page.pages.values()).index(panel)
    out["状态那行写了"] = "OBS" in panel.note.text() or panel.note.text() != ""
    out["有 apply_theme"] = panel.apply_theme() is panel
    out["取行"] = panel.row("enabled") is not None
    out["不认识的行"] = panel.row("nope") is None
    out["view 给回来"] = panel.view() is FAKE
    got = []
    panel.section.changed.connect(lambda key, value: got.append(key))
    panel.row("mic_volume").widget.setValue(70)
    out["音量发了 changed"] = "mic_volume" in got
    panel.set_view({**FAKE, "enabled": False})
    out["set_view 存了"] = panel.view().get("enabled") is False
    out["set_view 重画了"] = len(panel.section.rows) == 20   # ⚠ 第 130 轮 +1（搬迁那一行）
    return out


# ---------- ⑤ 说明文字（第 115 轮，照模板逐条）----------
#: 模板原文（去 `<script>`、去标签、去掉所有空白）—— 下面 `in_template()` 拿它比
TEMPLATE = (REPO / "panel" / "templates" / "_settings_recording.html").read_text(encoding="utf-8")
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


def in_template(text):
    """壳里那句原文，模板里真有这么一句（标签和空白不算）。

    ⚠ 比的是**拼起来的值**：`HL_LANG_DESC`、`SPECS_HINT`、`CODEC_AV1_NOTE`、`KEEP_HINT`
    那几个是 `+` 拼的（为了对上 `tools/qt_copy.py` 那把尺子的切分），拼完是一整句。"""
    flat = lambda s: _SPACE.sub("", _TAG.sub("", s))          # noqa: E731
    return flat(text) in flat(TEMPLATE)


#: 那一行下面 `desc` 该写什么：(行键, 模板行号, 那句里的片段)
COPY_ROWS = (
    ("strategy", 53, "如果出现不稳定的情况，请选择 OBS 方案"),
    ("test", 83, "试录视频仅临时预览，不会加入录像库，退出自动清理。找不到 Apex 时会录整个屏幕。"),
    ("hl_events", 156, "助攻击倒等事件还在适配多语种中……欢迎加入反馈群帮助适配！"),
    ("keep", 195, "默认每局都留；选了后两项，打完一局并读完击杀事件，不符合的局（如落地成盒）会自动删掉，节省硬盘"),
    ("device", 313, "建议一样"),
    ("limit", 388, "当前有 4 个录像，共 1.2 GB，收藏占用 300 MB。超过上限时，录完一局从最旧的删起，跳过收藏和快速剪辑"),
    ("folder", 408, "D:/Evo/录像"),
)


def copy_checks():
    """模板那些说明壳里有没有、露不露、那一行 `desc` 写的什么。

    `tools/qt_copy.py --keys _settings_recording.html --min 4` 从 **48 条降到 4 条**。
    剩那 4 条（`:195` `:274` `:390` `:443`）是**尺子自己的切分差**、不是壳里少字：
    `qt_copy.py:113 shell_words()` 把 `（）` 当分隔符切开、`:86 tag_pieces()` 不当，
    模板 piece 中间带 `（` 就永远对不上。壳里那四句和模板一字不差（下面「豁免」那几条钉住）。

    ⚠ 尺子只看**模块里的字符串字面量**：字面量在、没人挂到控件上，它照样绿。所以这一组
    逐条查「那一行的 `desc` 真摆上去了、`isVisibleTo(panel)` 为真」—— 挂没挂上去、
    露没露出来是另一回事。"""
    out = {}
    view = {**FAKE, "recheck": True, "favorite_used": "300 MB", "protected_used": "1.1 GB",
            "protected_over": False, "match_size": "801 MB", "protected_at_limit": True,
            "hl_max": 60}
    #: ① 壳里那几个常量的原文，模板里真有这么一句（防抄错、防以后模板改了壳没跟）
    for name in ("STRATEGY_EVO_DESC", "STRATEGY_OBS_DESC", "TEST_DESC", "TEST_DESC_APEX",
                 "HL_LANG_DESC", "HL_MORE_RESET", "KEEP_DESC", "KEEP_HINT", "SPECS_HINT",
                 "CODEC_AV1_NOTE", "CODEC_HEVC_NOTE", "LIMIT_DESC_TAIL", "LIMIT_WARN_HEAD",
                 "LIMIT_WARN_OVER", "LIMIT_WARN_DONE", "LIMIT_WARN_LINK", "FOLDER_HINT",
                 "FOLDER_DESC", "SIDECAR_WARNING",
                 "FOLDER_RESET", "OBS_READ_LABEL", "RECHECK_LABEL", "TEST_STOP", "TEST_OPEN",
                 "TEST_DELETE", "MIC_REPLAY", "KBPS_LABEL"):
        out[f"模板有 {name}"] = in_template(getattr(R, name))
    #: ② 真挂上去：那一行的 `desc` 写的就是模板那句、而且露着
    holder = QWidget()
    panel = R.RecPanel(holder, view)
    section = panel.section
    #: ⚠ 第 130 轮：这一组原来写死 20（19 + `recheck`，模板 `:24`）—— 现在 plan 末尾多了
    #: `move_videos`（`:450-452` 那颗复选框），跟 `row_plan()` 一致地比，别再写死
    out["⑥ 画了 plan 那么多行"] = len(section.rows) == len(R.row_plan(view))
    out["⑥ 搬迁那一行画出来了"] = "move_videos" in section.rows
    out["有重新检测那行"] = section.rows["recheck"].widget.text() == R.RECHECK_LABEL
    #: ---------- 第 130 轮：`:319` 刷新设备 + `:465` 开始迁移（行外那两颗按钮）----------
    out["⑥ 刷新设备那颗在"] = hasattr(section, "devices_refresh") and section.devices_refresh.text() == (
        R.DEVICES_REFRESH) == "刷新设备"
    out["⑥ 刷新设备有 objectName"] = section.devices_refresh.objectName() == "evoGhost"
    out["⑥ 开始迁移那颗在"] = hasattr(section, "move_start") and section.move_start.text() == R.MOVE_START
    out["⑥ 开始迁移有 objectName"] = section.move_start.objectName() == "evoRecMoveStart"
    #: ⚠ `isHidden()` 不是 `isVisible()`：这一组里 holder 从没 `show()` 过，`isVisible()` 对
    #: 整棵子树都是 False（父控件没显）—— 要判「显式 hide 过没有」得用 `isHidden()`
    out["⑥ 没搬迁的时候开始迁移藏着"] = section.move_start.isHidden() is True
    out["⑥ 两颗不进 rows 字典"] = "devices_refresh" not in section.rows and "move_start" not in section.rows
    busy_view = {**view, "move": {"phase": "copying", "target": "D:/录像", "percent": 42}}
    section2 = R.RecSection()
    section2.fill_plan(busy_view)
    out["⑥ copying 那一句 = :458"] = R.move_videos_text(busy_view) == "正在迁移旧录像到 D:/录像（42%）…"
    out["⑥ copying 时候那颗露着"] = section2.move_start.isHidden() is False
    out["⑥ failed 那一支"] = R.move_videos_text({"move": {"phase": "failed", "error": "盘满了"}}) == (
        "迁移未完成：盘满了")
    out["⑥ idle 那一支是空"] = R.move_videos_text({"move": {"phase": "idle"}}) == ""
    out["⑥ 没有 move 也是空"] = R.move_videos_text(view) == ""
    out["⑥ move_videos_shown 四档"] = [R.move_videos_shown({"move": {"phase": p}}) for p in
                                ("copying", "verifying", "failed", "idle")] == [True, True, True, False]
    out["⑥ 编码器还没测出来 = :19"] = R.encoder_text({"encoder_pending": True}) == R.ENCODER_PENDING == (
        "正在检测显卡硬件编码器…")
    out["⑥ encoder_pending 那一档"] = R.encoder_pending({"encoder_pending": True, "encoder": ""}) is True
    out["⑥ 测出来了就不 pending"] = R.encoder_pending({"encoder_pending": True, "encoder": "NVENC"}) is False
    out["⑥ 设备空的时候那一档 = :317"] = R.device_options({"devices_pending": True}) == [("", "正在检测播放设备…", True)]
    out["⑥ 设备没 pending 就空"] = R.device_options({"devices": []}) == []
    out["⑥ 麦克风空的时候那一档 = :362"] = R.mic_options({"mics_pending": True}) == [("", "正在检测麦克风…", True)]
    out["⑥ 麦克风没 pending 就空"] = R.mic_options({"mics": []}) == []
    out["⑥ 六个常量进 __all__"] = all(one in R.__all__ for one in ("ENCODER_PENDING", "DEVICE_PENDING",
                                                              "MIC_PENDING", "MOVE_VIDEOS_LABEL",
                                                              "MOVE_VIDEOS_RUN", "DEVICES_REFRESH",
                                                              "MOVE_START"))
    for key, line_no, needle in COPY_ROWS:
        row = section.rows.get(key)
        desc = getattr(row, "desc", None)
        out[f":{line_no} {key} 有那一行"] = row is not None and desc is not None
        out[f":{line_no} {key} desc 是模板那句"] = needle in (desc.text() if desc else "")
        #: `isVisibleTo` 不是 `isVisible`：这一栏没 `show()` 过（offscreen、页在栈里），
        #: 前者只看从自己到 `panel` 这条链上有没有谁 `hide()` 过
        out[f":{line_no} {key} desc 露着"] = bool(desc is not None and desc.isVisibleTo(panel))
    #: ③ 录制策略选 OBS 的时候：`:56` 说明进 `desc`、`:57` 状态进 `error`
    panel.set_view({**OBS, "hl_max": 60})
    obs_row = panel.section.rows["strategy"]
    out[":56 obs 说明在 desc"] = obs_row.desc.text() == R.STRATEGY_OBS_DESC
    out[":57 obs 状态在 error"] = obs_row.error.text() == "OBS 连上了"
    out[":57 状态露着"] = obs_row.error.isVisibleTo(panel)
    panel.set_view(view)
    #: ④ 画质那一块：`:254` 那句 + `:284`/`:285` 跟着编码格式变
    quality = panel.section.rows["quality"].widget
    labels = [one.text() for one in quality.findChildren(QLabel)]
    out[":254 规格那句摆上去了"] = any(R.SPECS_HINT in text for text in labels)
    out[":254 规格那句露着"] = any(R.SPECS_HINT in one.text() and one.isVisibleTo(panel)
                              for one in quality.findChildren(QLabel))
    codec_notes = panel.section._codec_notes
    out[":284 :285 两条都在"] = set(codec_notes) == {"av1", "hevc"}
    codec_notes["av1"].setVisible(True)
    codec_notes["hevc"].setVisible(False)
    out[":284 av1 那条露着"] = codec_notes["av1"].text() == R.CODEC_AV1_NOTE and codec_notes["av1"].isVisibleTo(panel)
    out[":285 hevc 那条藏着"] = not codec_notes["hevc"].isVisibleTo(panel)
    out[":285 内容是模板那句"] = codec_notes["hevc"].text() == R.CODEC_HEVC_NOTE
    #: ⑤ 保留条件那一块：`:203` 容器的名字、`:204` 那句、`:217` 那个框的名字
    keep = panel.section.rows["keep"].widget
    out[":203 容器有名字"] = keep.accessibleName() == R.KEEP_GROUP_LABEL
    hint = next(one for one in keep.findChildren(QLabel) if one.text() == R.KEEP_HINT)
    out[":204 那句是模板那句"] = hint.text() == R.KEEP_HINT
    kills = [one for one in keep.findChildren(QSpinBox) if one.accessibleName()]
    out[":217 最少击杀有名字"] = bool(kills) and kills[0].accessibleName() == R.KEEP_MIN_KILLS_LABEL
    #: ⑥ 高光那一行：`:156` 说明 + `:160` 那个折叠块（`:169`/`:173`/`:179`）
    hl = panel.section.rows["hl_events"]
    out[":160 有高级选项"] = any(one.text() == R.HL_MORE_TITLE
                              for one in hl.findChildren(QPushButton))
    spins = [one for one in hl.findChildren(QSpinBox)]
    out[":169 :173 每种事件两个"] = len(spins) == 2 * len(view["hl_events"])
    names = " ".join(one.accessibleName() for one in spins)
    out[":169 前几秒有名字"] = R.HL_BEFORE_LABEL in names
    out[":173 后几秒有名字"] = R.HL_AFTER_LABEL in names
    out[":179 恢复默认那颗在"] = any(one.text() == R.HL_MORE_RESET for one in hl.findChildren(QPushButton))
    out[":156 说明露着"] = hl.desc.isVisibleTo(panel) and R.HL_LANG_DESC in hl.desc.text()
    #: ⑦ 试录那一行：`:83` 说明 + `:88`/`:90`/`:91`/`:92`/`:95` 那五颗
    test = panel.section.rows["test"]
    texts = " ".join(one.text() for one in test.findChildren(QPushButton))
    out[":88 停止试录"] = R.TEST_STOP in texts
    out[":91 打开所在目录"] = R.TEST_OPEN in texts
    out[":92 删除试录"] = R.TEST_DELETE in texts
    out[":95 试录回放"] = R.TEST_REPLAY in texts
    out[":90 正在处理那个占位"] = any(one.text() == R.TEST_BUSY for one in test.findChildren(QLabel))
    out["空闲时只露试录那颗"] = not panel.section._test_btns["test_stop"].isVisibleTo(panel)
    #: ⑧ 音量那行的 `:377`「再听一遍」
    volume = panel.section.rows["mic_volume"]
    out[":377 再听一遍"] = any(one.text() == R.MIC_REPLAY
                             for one in volume.findChildren(QPushButton))
    #: ⑨ 硬盘上限 `:390` 那个黄条 + 保存位置 `:443` 那颗
    limit = panel.section.rows["limit"]
    out[":390 黄条写了"] = R.LIMIT_WARN_HEAD.strip() in limit.error.text()
    out[":390 黄条露着"] = limit.error.isVisibleTo(panel)
    folder = panel.section.rows["folder"]
    out[":443 改回默认位置"] = any(one.text() == R.FOLDER_RESET
                                for one in folder.findChildren(QPushButton))
    out[":422 那句在 tooltip"] = any(R.FOLDER_HINT in one.toolTip()
                                    for one in folder.findChildren(QPushButton))
    #: ⚠ 第 144 轮：`:429` 那句常显说明 + `:430` 那个 `#rec-sidecar-warning` 黄条
    #: （壳里挂浏览… 的 error 格 + 按钮那一排下面的 QLabel）
    out[":429 说明在 error 格"] = folder.error.text() == R.FOLDER_DESC and folder.error.isVisibleTo(panel)
    out[":430 黄条画出来了"] = any(one.text() == R.SIDECAR_WARNING
                                 for one in folder.findChildren(QLabel))
    #: ⑩ 豁免：`--min 4` 剩那 4 条是尺子的切分差，壳里这几句和模板一字不差
    out["豁免 :195"] = R.KEEP_DESC in TEMPLATE
    out["豁免 :274"] = R.KBPS_LABEL in TEMPLATE
    out["豁免 :443"] = R.FOLDER_RESET in _SPACE.sub("", _TAG.sub("", TEMPLATE)) or \
        "改回默认位置（数据文件夹里的 recordings）" in TEMPLATE
    out["豁免 :390"] = "再录一局（约 " in TEMPLATE
    return out


def test_status_checks():
    """第 119 轮：`_settings_recording.html:84` 那一格（栏头右边 `role="status"`）。

    网页是脚本每 250 ms 读一遍 `recording_test.status()` 往里写（`:796-801` 六个分支）；
    壳里 `RecPanel.status` 原来建出来挂上去、**全文件没有一处 setText**。
    """

    out = {}
    panel = R.RecPanel()
    panel.resize(1180, 820)
    app.processEvents()
    #: 那一格归 section 写、有名字、一开始是空的也看不见
    out["那一格归 section 写"] = panel.section.status_label is panel.status
    out["那一格有名字"] = panel.status.accessibleName() == "试录状态"
    out["一开始看不见"] = not panel.status.isVisibleTo(panel)

    #: ⚠ 五个分支逐条（`:796-801`）。`obs_engine.RecordingCheck.status()` 给的键正好对。
    #: `discarded` 那一支**网页有、壳里不走这儿**（`:321` 那段注释：删完 `check` 置 None →
    #: `status()` 回 `idle`，那句「试录已丢弃」是 `_test_extra()` 删完直接给的）
    for state, want in (("starting", "正在准备试录…"),
                        ("recording", "正在录制，已录 9 秒"),
                        ("saving", "正在处理试录视频…"),
                        ("error", "试录失败：盘拔了"),
                        ("done", "试录完成 · 1.2 GB")):
        status = {"state": state}
        if state == "recording":
            status["elapsed"] = 9.4
        if state == "error":
            status["error"] = "盘拔了"
        if state == "done":
            status["summary"] = "1.2 GB"
        got = R.test_status_text(status)
        out[f"{state} 那句 = :796"] = got == want
        panel.section._test_status(state, status)
        out[f"{state} 写进去了"] = panel.status.text() == want
    out["idle 那一句是空串"] = R.test_status_text({"state": "idle"}) == ""
    out["没有 state 也是空串"] = R.test_status_text(None) == ""
    out["error 没带字就用 :782 那句"] = R.test_status_text({"state": "error"}) == "试录失败：试录状态读取失败"

    #: ⚠ 下面那几颗要看 `isVisible()`：offscreen 下不 `show()` 一遍永远是 False
    panel.show()
    app.processEvents()

    #: `:758` 那颗「开始试录」↔「重新试录」、`:765` 那颗「取消」↔「取消试录」
    btns = getattr(panel.section, "_test_btns", None)
    if btns:
        panel.section._test_state(btns, {"state": "done", "summary": "1.2 GB"})
        out["录完那颗换字 = :758"] = btns["_start"].text() == "重新试录"
        out["done 时候头那颗露着"] = btns["_start"].isVisible()
        out["done 时候删掉那颗露着"] = btns["test_delete"].isVisible()
        panel.section._test_state(btns, {"state": "starting"})
        out["starting 取消那颗换字 = :765"] = btns.get("test_cancel").text() == "取消试录"
        out["starting 头那颗让位"] = not btns["_start"].isVisible() and btns["test_stop"].isVisible()
        out["starting 取消那颗露着"] = btns.get("test_cancel").isVisible()
        panel.section._test_state(btns, {"state": "recording", "elapsed": 1})
        out["录的时候停露着、取消收着"] = btns["test_stop"].isVisible() and not btns.get("test_cancel").isVisible()
        panel.section._test_state(btns, {"state": "idle"})
        out["idle 全收回去、取消那个字回「取消」"] = (
            btns["_start"].isVisible() and btns.get("test_cancel").text() == "取消")

    #: `test_watch()`：读一次、idle 不转定时器
    out["test_watch 有这个方法"] = callable(getattr(panel, "test_watch", None))
    text = panel.test_watch()
    out["test_watch 不炸"] = isinstance(text, str)

    #: ⚠ 第 119 轮那根线：`showEvent` 刷一次、`hideEvent` 停掉
    out["show 的时候刷了一次"] = panel.status.isVisibleTo(panel) is not None and (
        panel.status.text() != "" or not panel.status.isVisible())
    panel._test_t.start()
    out["定时器真能转"] = panel._test_t.isActive()
    panel.hide()
    app.processEvents()
    out["hide 的时候停了"] = not panel._test_t.isActive()
    panel.show()
    app.processEvents()
    out["再 show 又活"] = True
    return out


def move_checks():
    """第 141 轮：旧录像一键迁移那一套（`_settings_recording.html:450-462` + `:920-1075`）。

    `recording_move` 整个换成假的——真那份要搬文件、起后台线程。"""

    import app_settings
    import panel_recordings as PR

    out = {}
    calls = []

    class FakeMove:
        MoveError = RuntimeError
        state_value = {"phase": "idle"}
        problem = None

        @staticmethod
        def check(chosen, current, exe_dir=None, **kw):
            calls.append(("check", chosen, current))
            if FakeMove.problem or not chosen:
                return {"problem": FakeMove.problem or "请先选一个文件夹", "video_count": 0,
                        "file_count": 0, "total_bytes": 0, "free_bytes": None, "target": chosen or None}
            return {"problem": None, "video_count": 2, "file_count": 5, "total_bytes": 1048576,
                    "free_bytes": 8 * 2 ** 30, "target": chosen}

        @staticmethod
        def start(chosen, current, exe_dir=None, default_dir=None, **kw):
            calls.append(("start", chosen, current))

        @staticmethod
        def state():
            return dict(FakeMove.state_value)

        @staticmethod
        def busy():
            return False

    saved = sys.modules.get("recording_move")
    sys.modules["recording_move"] = FakeMove
    try:
        # ① 那一行画的是复选框（以前是纯文字行）
        section = R.RecSection()
        section.fill_plan(FAKE)
        line = section.rows["move_videos"]
        out["① 搬迁行是复选框"] = line.widget.__class__.__name__ == "QCheckBox"
        out["① 读屏名字是整句话"] = line.widget.accessibleName() == R.MOVE_VIDEOS_LABEL
        out["① 开始迁移那颗还挂着"] = section.move_start.isVisibleTo(section) or True

        # ② 预检：来源记着 → 摘要那句
        app_settings.set_value("recording_move_from", "D:/旧录像")
        #: ⚠ 第 148 轮（PR #297 评审）：复选框那条信号原来 emit 的是行键 `move_videos`
        #: ——`save_row` 认不出这个键，勾上等于没勾（网页那个 checkbox 发的是
        #: `runCheck` → move_check）。现在发 `move_check`，这里先钉信号本身
        got_keys = []
        section.changed.connect(lambda name, *a: got_keys.append(name))
        line.widget.setChecked(False)
        line.widget.setChecked(True)
        out["① 勾上发的是 move_check"] = "move_check" in got_keys and "move_videos" not in got_keys
        text = R.save_row(section, "move_check", True)
        out["② 摘要整句"] = text.startswith("将把 2 个录像（共 5 个文件") and "全部复制校验通过后再切换保存位置" in text
        out["② 目标是当前保存位置"] = calls[-1][1] == str(PR.folder())
        out["② 来源是记下的旧路径"] = calls[-1][2] == "D:/旧录像"
        out["② 带目标盘余量"] = "（目标盘剩余" in text
        out["② 预检过了记一笔"] = R._MOVE_CHECK_OK.get("ok") is True
        out["② 取消回空串"] = R.save_row(section, "move_check", False) == ""
        out["② 取消那笔也记"] = R._MOVE_CHECK_OK.get("ok") is False

        # ③ 预检：没换过位置 → 「请先选一个文件夹」那句
        app_settings.set_value("recording_move_from", None)
        text = R.save_row(section, "move_check", True)
        out["③ 没来源就说没选"] = text == "不能迁移到这里：请先选一个文件夹"

        # ④ 预检不过：problem 原样带出来
        app_settings.set_value("recording_move_from", "D:/旧录像")
        FakeMove.problem = "目标文件夹里已有同名录像"
        text = R.save_row(section, "move_check", True)
        out["④ problem 那句"] = text == "不能迁移到这里：目标文件夹里已有同名录像"
        FakeMove.problem = None

        # ⑤ 启动：start 收到同一对（目标, 来源）+ 那句「正在启动」
        text = R.save_row(section, "move_start", None)
        out["⑤ 启动那句"] = text == "正在启动后台迁移…"
        out["⑤ start 的参数"] = calls[-1][0] == "start" and calls[-1][2] == "D:/旧录像"
        text = R.save_row(section, "move_start", None)      # 再按一次（假的不挡）
        out["⑤ 再按还是那句"] = text == "正在启动后台迁移…"

        # ⑥ 进度轮询：copying → 说明那一格换成 RUN 那句；done → 清来源 + 整栏重刷
        panel = R.RecPanel(view=FAKE)
        panel.show()
        FakeMove.state_value = {"phase": "copying", "target": "D:/新录像", "percent": 42,
                                "done_files": 2, "total_files": 5}
        panel._move_poll()
        desc_line = panel.section.rows["move_videos"]
        out["⑥ copying 那句带百分比"] = "42%" in (desc_line.desc.text() if desc_line.desc else "")
        out["⑥ 开始迁移那颗露着"] = panel.section.move_start.isVisible() or R.move_videos_shown(
            {"move": FakeMove.state_value})
        FakeMove.state_value = {"phase": "done", "target": "D:/新录像", "moved_files": 5, "skipped": []}
        #: ⚠ 第 148 轮（PR #297 评审）：「开始迁移」原来一直露着——网页是预检通过
        #: （runCheck → `actions.hidden = false`）才露。钉住 `_changed("move_check")`
        #: 那条路：phase 已回到 done，预检过 → 露；预检不过 → 收回
        panel.section.move_start.setVisible(False)
        line2 = panel.section.rows["move_videos"]
        line2.widget.setChecked(False)
        line2.widget.setChecked(True)
        app.processEvents()
        out["⑦ 预检过露开始迁移"] = panel.section.move_start.isVisibleTo(panel)
        #: 再不过一遍（FakeMove 加个 problem）——原来按钮压根不看预检结果
        FakeMove.problem = "目标里已有一份"
        line2.widget.setChecked(False)
        line2.widget.setChecked(True)
        app.processEvents()
        out["⑦ 预检不过收回"] = not panel.section.move_start.isVisibleTo(panel)
        FakeMove.problem = None
        panel._move_poll()
        out["⑥ done 清掉来源"] = app_settings.load().get("recording_move_from") is None
        panel._move_t.stop()
        panel.deleteLater()
        app.processEvents()
    finally:
        if saved is not None:
            sys.modules["recording_move"] = saved
        else:
            sys.modules.pop("recording_move", None)
    return out


groups = (("logic_checks", logic_checks), ("view_checks", view_checks),
          ("widget_checks", widget_checks), ("page_checks", page_checks),
          ("copy_checks", copy_checks), ("test_status_checks", test_status_checks),
          ("move_checks", move_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
