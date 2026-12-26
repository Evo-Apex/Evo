# -*- coding: utf-8 -*-
"""高光和剪辑的测试（第 33 轮）。

单独跑：python tests/test_qt_clips.py
五组：clips_checks / edit_checks 纯逻辑 + card_checks / panel_checks 控件 +
copy_checks 照模板那把尺子（第 65 轮加）。
`CLIPS` 两段（一段普通高光、一段剪辑，`current_id` 指第一段）+ `EDIT` 三段（含一段 1 秒的，
`check_pieces` 不该报太短）+ 四个关键帧。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))     # `copy_checks` 那组要 `qt_copy` 那把尺子（第 65 轮）
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtclips"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_clips as C  # noqa: E402

app = QApplication.instance() or QApplication([])

CLIPS = [{"id": "a", "clock": "00:12", "size_text": "12.3 MB",
          "clip": {"name": "吃鸡那一段", "range": "00:12–01:30", "kinds": ["champion", "kill"], "edit": False}},
         {"id": "b", "clock": "03:40", "size_text": "8.1 MB",
          "clip": {"name": "四杀", "range": "03:40–04:10", "kinds": ["kill", "knock"], "edit": True}}]
EDIT = {"pieces": [{"start": 12.0, "end": 40.5}, {"start": 90.0, "end": 91.0}, {"start": 200.0, "end": 260.0}],
        "suggested_count": 4, "keyframes": [0.0, 30.0, 60.0, 120.0, 180.0, 240.0], "max_pieces": 30,
        "min_seconds": 0.5}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 高光那一栏 ----------
def clips_checks():
    out = {}
    out["标题 剪辑那段在"] = C.clips_title(CLIPS) == C.CLIPS_EDITED_TITLE
    out["标题 全是高光"] = C.clips_title([CLIPS[0]]) == C.CLIPS_TITLE
    out["标题 空"] = C.clips_title([]) == C.CLIPS_TITLE
    out["标题 None"] = C.clips_title(None) == C.CLIPS_TITLE
    out["count 有 size"] = C.count_text(2, "20.4 MB") == "共 2 · 20.4 MB"
    out["count 没 size"] = C.count_text(7) == "共 7"
    out["count 千分位"] = C.count_text(1234) == "共 1,234"
    got = C.clip_view(CLIPS[0], "a")
    out["clip_view 那些键"] = (got["name"], got["range"], got["clock"], got["size_text"]) == \
                   ("吃鸡那一段", "00:12–01:30", "00:12", "12.3 MB")
    out["clip_view kinds"] = got["kinds"] == ["champion", "kill"]
    out["clip_view now"] = got["now"] is True
    out["clip_view 另一格"] = C.clip_view(CLIPS[1], "a")["now"] is False
    out["clip_view 没 current"] = C.clip_view(CLIPS[0], None)["now"] is False
    out["clip_view edit"] = C.clip_view(CLIPS[1], None)["edit"] is True
    out["clip_line"] = C.clip_line(CLIPS[0]) == "00:12–01:30 · 12.3 MB"
    out["clip_sr"] = C.clip_sr(CLIPS[0]) == "，整局的 00:12–01:30，00:12，12.3 MB，有2段，有冠军、击杀"
    out["clip_sr 没 kinds"] = C.clip_sr({"id": "x", "clock": "01:00", "size_text": "1 MB",
                                        "clip": {"range": "01:00–02:00", "kinds": []}}).endswith("，有0段")
    out["clip_sr 空"] = C.clip_sr({}) == "，整局的 ，，，有0段"
    out["clip_view_for 两格"] = [one["now"] for one in C.clip_view_for(CLIPS, "a")] == [True, False]
    out["clip_view_for line"] = C.clip_view_for(CLIPS, "a")[1]["line"] == "03:40–04:10 · 8.1 MB"
    out["clip_view_for 空"] = C.clip_view_for([]) == []
    out["save 普通"] = C.save_view(True, False) == {"can_save": True, "saved": False, "text": "保存高光",
                                                    "disabled": False}
    out["save 已存"] = C.save_view(True, True)["text"] == "已保存高光" and C.save_view(True, True)["disabled"]
    out["save 不能"] = C.save_view(False, False)["can_save"] is False
    out["note 好的"] = C.note_view({"text": "存好了 2 段"}) == {"text": "存好了 2 段", "error": False,
                                                                "role": "status", "css": "rec-saved"}
    out["note 炸了"] = (C.note_view({"text": "x", "error": 1})["role"], C.note_view({"text": "x", "error": 1})["css"]) == \
                    ("alert", "update-error")
    out["note 空"] = C.note_view() == {"text": "", "error": False, "role": "status", "css": "rec-saved"}
    out["show_clips 三种"] = (C.show_clips(CLIPS, False), C.show_clips([], True), C.show_clips([], False)) == \
                      (True, True, False)
    out["no_clips"] = C.no_clips_text() == "还没有保存高光" and C.no_clips_text(True) == ""
    out["SR_KINDS 那些"] = len(C.SR_KINDS) == 8 and C.SR_KINDS["champion"] == "冠军"
    out["THUMB 那个尺寸"] = (C.THUMB_W, C.THUMB_H) == (240, 135)
    out["edit_view 那些"] = {key: value for key, value in C.edit_view({"full_id": "x"}, EDIT, CLIPS, True).items()
                            if key in ("title", "edit", "can_edit", "suggested", "full_id")} == \
                   {"title": "高光和剪辑", "edit": True, "can_edit": True, "suggested": 4, "full_id": "x"}
    out["edit_view 三行"] = len(C.edit_view({"full_id": "x"}, EDIT, CLIPS)["pieces"]) == 3
    out["edit_view 空"] = C.edit_view()["edit"] is False and C.edit_view()["pieces"] == []
    out["clips_view 透传"] = len(C.clips_view(CLIPS, "a")) == 2
    return out


# ---------- ② 快速剪辑面板 ----------
def edit_checks():
    out = {}
    got = C.edit_texts()
    out["四句都在"] = got["title"] == "快速剪辑" and "关键帧" in got["help"]
    out["按钮那些字"] = (got["add"], got["clear"], got["preview"], got["export"]) == \
                    ("添加当前片段", "清空", "全部预览", "导出")
    out["空那句"] = "添加当前片段" in got["empty"]
    out["suggest 那句"] = C.suggest_text(4) == "把这局的高光加进来（4 段）"
    out["suggest 0"] = C.show_suggest(0) is False and C.show_suggest(4) is True
    out["can_edit 整局"] = C.can_edit({"full_id": "x"}) is True
    out["can_edit 剪辑"] = C.can_edit({"clip": 1}) is False
    out["can_edit 空"] = C.can_edit({}) is True
    out["can_edit None"] = C.can_edit(None) is True
    out["piece_label"] = C.piece_label(3) == "第 3 段"
    groups = C.nudge_buttons()
    out["两组"] = [g["group"] for g in groups] == ["起点", "终点"]
    #: ⚠ 第 121 轮：`:66` `:72` 模板那两个按钮的文字是「设为当前」（`<kbd>` 里的 I / O
    #: 只是快捷键提示），壳里原来只留了那个字母
    out["起点三步"] = ([s["text"] for s in groups[0]["steps"]] + [groups[0]["last"]["text"]]
                  == ["−2s", "+2s", "设为当前 I"])
    out["终点三步"] = ([s["text"] for s in groups[1]["steps"]] + [groups[1]["last"]["text"]]
                   == ["−1s", "+1s", "设为当前 O"])
    #: ⚠ `:288` `nudge_buttons()` 的 `last` 那一支只给 `key` / `text` / `title` 三个键
    out["设为当前那个 title 带快捷键"] = groups[0]["last"]["title"] == "把当前播放位置设为这段起点（快捷键 I）"
    out["终点那个 title 带快捷键"] = groups[1]["last"]["title"] == "把当前播放位置设为这段终点（快捷键 O）"
    out["那些 title"] = groups[0]["steps"][0]["title"] == "起点提前一个关键帧"
    out["I 那个快捷键"] = "I" in groups[0]["last"]["title"]
    out["终点是 1 秒"] = groups[1]["steps"][0]["title"] == "终点提前 1 秒"
    steps = C.zoom_steps()
    out["视野三个"] = [step["text"] for step in steps] == ["−", "+", "试看这段"]
    out["视野那些 title"] = steps[0]["title"] == "缩小视野（显示更长时间）"
    out["limits"] = C.limits() == {"max_pieces": 30, "min_seconds": 0.5}
    out["limits 改过"] = C.limits(5, 1.0)["max_pieces"] == 5
    got = C.check_pieces(EDIT["pieces"], 300)
    out["check 三段"] = (got["count"], got["total"], got["ok"]) == (3, 89.5, True)
    out["check 不报太短"] = got["too_short"] is None
    out["check 太短"] = C.check_pieces([{"start": 10.0, "end": 10.1}], 300)["too_short"] == 0
    out["check 超 30"] = C.check_pieces([{"start": float(i), "end": float(i) + 2} for i in range(31)], 900)["too_long"]
    out["check 超 30 不 ok"] = C.check_pieces([{"start": float(i), "end": float(i) + 2} for i in range(31)],
                                              900)["ok"] is False
    out["check 空"] = C.check_pieces([], 300)["ok"] is True and C.check_pieces([], 300)["total"] == 0.0
    out["check 比录像长"] = C.check_pieces(EDIT["pieces"], 50)["ok"] is False
    out["total_text"] = C.total_text(EDIT["pieces"]) == "3 段 · 共 1 分 29 秒"
    out["total_text 空"] = C.total_text([]) == ""
    out["total_text clock"] = C.total_text(EDIT["pieces"], "1 分 29 秒") == "3 段 · 共 1 分 29 秒"
    out["foot 有段"] = C.foot_state(EDIT["pieces"])["export"] is True
    out["foot 空全 disabled"] = [C.foot_state([])["clear"], C.foot_state([])["preview"],
                                C.foot_state([])["export"]] == [False, False, False]
    out["foot total"] = C.foot_state(EDIT["pieces"])["total"] == "3 段 · 共 1 分 29 秒"
    rows = C.pieces_view(EDIT["pieces"])
    out["三行标签"] = [one["label"] for one in rows] == ["第 1 段", "第 2 段", "第 3 段"]
    out["第一行 range"] = rows[0]["range"] == "00:12–00:40"
    out["第一行长度"] = rows[0]["seconds"] == 28.5
    out["第三行 range"] = rows[2]["range"] == "03:20–04:20"
    out["seconds_text"] = (C.seconds_text(0), C.seconds_text(90), C.seconds_text(-5)) == ("00:00", "01:30", "00:00")
    out["snap 最近"] = C.snap_text(EDIT["keyframes"], 29) == 30.0
    out["snap 正好"] = C.snap_text(EDIT["keyframes"], 120) == 120.0
    out["snap 越界"] = C.snap_text(EDIT["keyframes"], 999) == 240.0
    out["snap 没关键帧"] = C.snap_text([], 29) == 29.0
    out["snap None"] = C.snap_text(None, None) == 0.0  # float(None or 0)
    out["check_error 三种"] = (C.check_error("不在关键帧上"), C.check_error("每段至少 0.5 秒"),
                        C.check_error("最多 30 段")) == ("起点不在关键帧上", "每段至少 0.5 秒", "最多 30 段")
    out["check_error 原样"] = C.check_error("别的错") == "别的错"
    out["error_text 透传"] = C.error_text("至少 0.5 秒") == "每段至少 0.5 秒"
    out["status 空"] = C.status_text(0) == ""
    out["status 有"] = C.status_text(3, "1 分 30 秒") == "挑了 3 段，共 1 分 30 秒"
    out["status 没 total"] = C.status_text(3) == "挑了 3 段"
    out["constants 对得上"] = (C.constants()["max_pieces"], C.constants()["min_seconds"]) == (30, 0.5)
    out["constants modes"] = C.constants()["modes"] == ("full", "highlights")
    out["keep_labels 四个"] = len(C.keep_labels()) == 4 and C.keep_labels()["knock"] == "有击倒"
    out["snap_real 不炸"] = isinstance(C.snap_real(EDIT["keyframes"], 29), (int, float))
    out["check_pieces_real 不炸"] = C.check_pieces_real is not None
    out["is_clip 不炸"] = isinstance(C.is_clip({}), bool)
    out["is_edit 不炸"] = isinstance(C.is_edit({}), bool)
    return out


# ---------- ③ 高光那一栏的控件 ----------
def card_checks():
    out = {}
    card = C.ClipsCard(clips=CLIPS, current_id="a")
    card.resize(440, 240)
    card.show()
    app.processEvents()
    out["标题"] = card.title.text() == "高光和剪辑"
    out["count"] = card.count.text() == "共 2"
    out["两格"] = len(card.tiles) == 2
    out["第一格名字"] = card.tiles[0].name.text() == "吃鸡那一段"
    out["第一格 line"] = card.tiles[0].line.text() == "00:12–01:30 · 12.3 MB"
    out["第一格时长"] = card.tiles[0].duration.text() == "00:12"
    out["第一格 kinds"] = card.tiles[0].kinds.text() == "冠军 击杀"
    out["正在放那格显"] = card.tiles[0].now.isHidden() is False
    out["另一格藏"] = card.tiles[1].now.isHidden() is True
    out["空那句藏"] = card.empty.isHidden()
    out["note 藏"] = card.note.isHidden()
    out["保存按钮"] = card.button.text() == "保存高光" and card.button.isEnabled()
    out["tile data"] = card.tiles[1].data()["id"] == "b"
    out["tile pick 发信号"] = card.tiles[0].pick()["id"] == "a"
    picked = []
    card.tiles[0].picked.connect(lambda data: picked.append(data["id"]))
    card.tiles[0].pick()
    out["picked 到了"] = picked == ["a"]
    saved = []
    card.saved.connect(lambda v: saved.append(v))
    card.do_save()
    out["saved 发了"] = saved == [""]
    out["set_now 换一格"] = (card.tiles[0].set_now(False), card.tiles[1].set_now(True)) == (False, True)
    card.set_data(CLIPS, current_id="b")
    out["换 current → 那格显"] = card.tiles[0].now.isHidden() is True and card.tiles[1].now.isHidden() is False
    card.set_data([], can_save=True)
    out["空 → 空那句显"] = not card.empty.isHidden()
    out["空 → count 藏"] = card.count.isHidden()
    out["空 → 保存还在"] = card.button.isEnabled()
    card.set_data(CLIPS, saved_auto=True)
    out["已保存高光"] = card.button.text() == "已保存高光" and not card.button.isEnabled()
    card.set_data(CLIPS, saved_auto=False)
    out["换回来"] = card.button.text() == "保存高光" and card.button.isEnabled()
    card.set_data(CLIPS, can_save=False)
    out["can_save False → 按钮藏"] = card.button.isHidden()
    card.set_data(CLIPS, can_save=True)
    card.set_note({"text": "存好了 2 段"})
    out["note 显了"] = card.note.text() == "存好了 2 段" and not card.note.isHidden()
    card.set_note({"text": "炸了", "error": True})
    out["note 换了"] = card.note.text() == "炸了" and card.note_text() == "炸了"
    out["clips() 两"] = len(card.clips()) == 2
    out["tile_at 越界"] = card.tile_at(99) is None
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["clips_card 给一份"] = C.clips_card(CLIPS) is not None
    out["attach 塞得进"] = C.attach_clips(card) is not None
    out["_clips 存了"] = card._clips is not None
    out["attach 非 QWidget 不炸"] = C.attach_clips(None) is not None
    return out


# ---------- ④ 面板 ----------
def panel_checks():
    out = {}
    panel = C.EditPanel(edit=EDIT, item={"full_id": "x"})
    panel.resize(600, 460)
    panel.show()
    app.processEvents()
    out["三行"] = len(panel.rows) == 3
    out["第一行 range"] = panel.rows[0]["name"].text() == "00:12–00:40"
    out["第一行长度"] = panel.rows[0]["length"].text() == "28.5 秒"
    out["空那句藏"] = panel.empty.isHidden()
    out["error 藏"] = panel.error.isHidden()
    out["三个按钮都能点"] = (panel.clear_button.isEnabled(), panel.preview_button.isEnabled(),
                            panel.export_button.isEnabled()) == (True, True, True)
    out["total"] = panel.total.text() == "3 段 · 共 1 分 29 秒"
    out["status"] = panel.status.text() == "挑了 3 段，共 01:29"
    out["suggest 那句"] = panel.suggest_button.text() == "把这局的高光加进来（4 段）"
    out["suggest 显"] = not panel.suggest_button.isHidden()
    out["放大条藏"] = panel.zoom.isHidden()
    out["两组微调"] = [group.label.text() for group in panel.groups] == ["起点", "终点"]
    out["起点那组三个键"] = panel.groups[0].keys() == ["prev", "next", "in"]
    out["终点那组三个键"] = panel.groups[1].keys() == ["prev", "next", "out"]
    out["pieces() 三"] = len(panel.pieces()) == 3
    got = panel.select(1)
    out["选第 2 段"] = got is not None and got["end"] == 91.0  # select 回的是原始那段（start/end）
    out["放大条显了"] = not panel.zoom.isHidden()
    out["序号"] = panel.no.text() == "2"
    out["标签"] = panel.zoom_label.text() == "第 2 段"
    out["range"] = panel.zoom_range.text() == "01:30–01:31"
    out["span"] = panel.zoom_span.text() == "1.0 秒"
    out["选中那段"] = panel.selected() is True
    panel.deselect()
    out["deselect"] = panel.zoom.isHidden()
    panel.select(99)
    out["越界 → 不显"] = panel.zoom.isHidden()
    panel.select(0)
    panel.set_pieces([])
    out["空 → 空那句显"] = not panel.empty.isHidden()
    out["空 → 三个 disabled"] = not panel.clear_button.isEnabled()
    out["空 → total 空"] = panel.total.text() == ""
    out["空 → status 空"] = panel.status.text() == ""
    out["空 → 行清"] = len(panel.rows) == 0
    panel.set_pieces(EDIT["pieces"])
    out["换回来三行"] = len(panel.rows) == 3
    panel.set_error("每段至少 0.5 秒")
    out["error 显"] = panel.error.text() == "每段至少 0.5 秒" and not panel.error.isHidden()
    panel.set_error("")
    out["error 清"] = panel.error.isHidden()
    added = []
    panel.added.connect(lambda: added.append("add"))
    suggested = []
    panel.suggested.connect(lambda: suggested.append("suggest"))
    panel.add()
    panel.suggest()
    out["两个信号"] = (added, suggested) == (["add"], ["suggest"])
    nudged = []
    panel.groups[0].nudged.connect(lambda which, key: nudged.append((which, key)))
    panel.groups[0].buttons["in"].click()
    out["微调发了"] = nudged == [("start", "in")]
    end_nudged = []
    panel.groups[1].nudged.connect(lambda which, key: end_nudged.append((which, key)))
    panel.groups[1].buttons["out"].click()
    out["终点那个"] = end_nudged == [("end", "out")]
    panel.edit_zoom_keys = [b for b in panel.zoom.findChildren(C.QPushButton) if "视野" in (b.toolTip() or "")]
    out["两个视野按钮"] = len(panel.edit_zoom_keys) == 2
    out["试看那个也在"] = any(b.text() == C.EDIT_ZOOM_PLAY for b in panel.zoom.findChildren(C.QPushButton))
    out["which_of"] = (C.which_of("in"), C.which_of("out")) == ("start", "end")
    out["labels"] = panel.labels() == ["第 1 段", "第 2 段", "第 3 段"]
    out["apply_theme 不炸"] = panel.apply_theme() is panel
    out["edit_panel 给一份"] = C.edit_panel(EDIT, {"full_id": "x"}) is not None
    # 整块那一栏
    area = C.ClipsPanel(clips=CLIPS, edit=EDIT, item={"full_id": "x"})
    area.resize(520, 800)
    area.show()
    app.processEvents()
    out["栏里有卡"] = area.clips_card is not None
    out["面板显（整局）"] = not area.edit.isHidden()
    out["apply_theme 不炸"] = area.apply_theme() is area
    area.set_data(CLIPS[:1], EDIT)
    out["set_data 换了"] = len(area.clips_card.tiles) == 1
    out["面板还在"] = not area.edit.isHidden()
    out["attach_clips 塞得进"] = C.attach_clips(area, CLIPS, EDIT, {"full_id": "x"}) is not None
    out["_clips 存了"] = area._clips is not None
    return out


# ---------- ⑤ 照模板那把尺子（第 65 轮）----------
# `tools/qt_copy.py` 那五条规则：模板里每个 ≥5 字的中文字串，壳的四个模块（`qt_copy.SHELLS`）
# 里都得有一个**同样的字面量**。壳这边只认字符串字面量（注释不进 AST），而且
# `（` 和 `？！` 在壳那边也是分隔符 —— 所以模板里断在括号里、断在问号前的那几片
# 只有整串字面量能对上。这一组把那把尺子请进来自己量一遍，五片 + `recordings.html`。
PARTS = ("_recordings_watch_edit.html", "_recordings_watch_edit_drag.html", "_recordings_watch_edit_keys.html",
         "_recordings_watch_edit_preview.html", "_recordings_watch_edit_render.html", "recordings.html")
# ⚠ 第 114 轮那版尺子的两个变化：`--min` 默认 6、干草堆是**整个 `code/*.py`**（不再只看 `qt_*.py`）


def copy_checks():
    out = {}
    try:
        import qt_copy
    except ImportError:
        out["尺子找得到"] = False
        return out
    out["尺子找得到"] = (REPO / "tools" / "qt_copy.py").is_file()
    words = qt_copy.shell_words()      # 整个 `code/*.py`
    out["壳里有那几个模块"] = sorted(qt_copy.SHELLS["recordings"]) == ["qt_clips", "qt_rec_edit", "qt_recordings",
                                                               "qt_watch"]
    for name in PARTS:
        path = REPO / "panel" / "templates" / name
        out[f"{name} 在"] = path.is_file()
        if not path.is_file():
            continue
        pieces = qt_copy.pieces_of(qt_copy.strip_comments(path.read_text(encoding="utf-8")), 6)
        missing = [piece for piece, _no in pieces if piece not in words]
        out[f"{name} 一条不缺（{len(pieces)} 片）"] = not missing
        if missing:
            print("      缺：", missing[:6])
    # 断点那几条：模板里带「（」的片，壳里必须是整串字面量（拆开就对不上）
    #: ⚠ 第 130 轮：原来是「帮助那句断在括号里」（老文案带「（画面实时跟着动）」，
    #: `qt_copy` 那边「（」也是分隔符 ⇒ 中间那半片只有整串字面量能对上）。
    #: 上游 #293 把这句改短、不带括号了 ⇒ 改成核「三段拼起来 = 模板 `:12` 那句」
    out["帮助那句 = edit:12"] = C.EDIT_HELP == (
        "在上方时间轴拖动选段。拖两端微调。起点会吸附到关键帧，导出时不重新压缩。")
    out["列表 aria 带右括号"] = C.EDIT_LIST_LABEL == "要剪的几段（按这个顺序接起来）"
    out["放大缩小带右括号"] = (C.EDIT_ZOOM_STEP[0][2], C.EDIT_ZOOM_STEP[1][2]) == ("缩小视野（显示更长时间）",
                                                                           "放大视野（拖动更精细）")
    out["清空问句"] = C.clear_confirm(3) == "清空挑好的3 段吗？"
    out["新建那句"] = C.preview_new(2, "1:02", "1:08") == "已按起点新建第2 段（1:02–1:08），放到结束处按 O 或拖右把手"
    out["轨那两句 = watch:111 112"] = (C.EDIT_LANE_ARIA, C.EDIT_LANE_HINT) == (
        "剪辑轨：按住拖拉添加片段，点击片段选中微调", "在此按住拖拉选一段，或点下方“添加当前片段”")
    out["把手两句"] = C.EDIT_HANDLE_TITLE == {"start": "拖动调整起点（←/→ 键盘微调）",
                                        "end": "拖动调整终点（←/→ 键盘微调）"}
    out["__all__ 里带着这些"] = all(one in C.__all__ for one in ("EDIT_HELP", "EDIT_LIST_LABEL", "DRAG_NOTE_LANE",
                                                       "PREVIEW_NOTE_RENDER", "RENDER_HEAD", "clear_confirm",
                                                       "preview_new"))
    return out


groups = (("clips_checks", clips_checks), ("edit_checks", edit_checks),
          ("card_checks", card_checks), ("panel_checks", panel_checks), ("copy_checks", copy_checks))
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
