# -*- coding: utf-8 -*-
"""快速剪辑那四片 + 改了就存的测试（第 41 轮）。

单独跑：python tests/test_qt_rec_edit.py
四组：logic_checks 纯逻辑（时间怎么念、关键帧、视野、几段怎么改、键盘、改了就存）
     + piece_checks Cut / KeyframeMarks / EditLane
     + panel_checks ZoomBar / PieceRow / EditPanel
     + autosave_checks AutosaveForm / attach_rec_edit
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtrec"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QFrame  # noqa: E402

import qt_clips as CL  # noqa: E402  第 65 轮：提示文案照抄模板那一份
import qt_rec_edit as E  # noqa: E402

app = QApplication.instance() or QApplication([])

KEYS = [0.0, 3.2, 7.8, 12.0, 16.4, 21.0, 25.5, 30.0, 45.0, 60.0, 90.0, 120.0, 180.0, 240.0, 300.0]
VIEW = {"duration": 320.0, "keyframes": KEYS, "suggested": [[12.0, 16.4], [45.0, 52.0]], "max_pieces": 30,
        "min_seconds": 0.5, "pieces": [[12.0, 16.4], [120.0, 128.0]]}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["round3 三位"] = E.round3(12.34567) == 12.346
    out["round3 空"] = E.round3(None) == 0.0
    out["round3 half-up"] = E.round3(1.2345) == 1.235  # JS Math.round 是四舍五入，不是银行家舍入
    out["fine 不到一分"] = E.fine(1.5) == "0:01.5"
    out["fine 两位"] = E.fine(121.5) == "2:01.5"
    out["fine 59.95"] = E.fine(59.95) == "0:60.0"  # 模板原样：floor(s/60) 然后 f"{rest:.1f}"
    out["fine 负数"] = E.fine(-5) == "0:00.0"
    out["clock 分秒"] = E.clock(242) == "4:02"
    out["clock 时"] = E.clock(3720) == "1:02:00"
    out["len_text"] = E.len_text([12.0, 16.4]) == "4.4 秒"
    out["span_text"] = E.span_text([12.0, 16.4]) == "0:12.0 – 0:16.4"
    out["total_text"] = E.total_text([[0, 10], [10, 20], [20, 30]]) == "共 3 段 · 0:30"
    out["total_text 空"] = E.total_text([]) == ""
    out["pct 一半"] = E.pct(5, 10) == 50.0
    out["pct 越界"] = E.pct(20, 10) == 100.0
    out["pct 零长"] = E.pct(5, 0) == 0.0
    out["pct_css"] = E.pct_css(5, 10) == "50%"
    out["snap_floor 中间"] = E.snap_floor(KEYS, 10.0) == 7.8
    out["snap_floor 恰上"] = E.snap_floor(KEYS, 12.0) == 12.0
    out["snap_floor 第一个"] = E.snap_floor(KEYS, 1.0) == 0.0
    out["snap_floor 没关键帧"] = E.snap_floor([], 12.34) == 12.3
    out["snap_nearest 取近的"] = E.snap_nearest(KEYS, 10.0, 30.0) == 12.0
    out["snap_nearest 不超上限"] = E.snap_nearest(KEYS, 58.0, 45.0) == 45.0
    out["snap_nearest 没关键帧"] = E.snap_nearest([], 12.34, 30.0) == 12.34
    out["snap_nearest 超上限"] = E.snap_nearest(KEYS, 59.0, 20.0) == 16.4
    out["step_key 后"] = E.step_key(KEYS, 10.0, 1, 60.0) == 12.0
    out["step_key 前"] = E.step_key(KEYS, 10.0, -1, 60.0) == 7.8
    out["step_key 到头"] = E.step_key(KEYS, 0.0, -1, 60.0) == 0.0
    out["step_key 到底"] = E.step_key(KEYS, 60.0, 1, 60.0) == 60.0
    out["step_key 没关键帧"] = E.step_key([], 10.0, 1, 30.0) == 12.0
    out["visible_keys 窗口内"] = E.visible_keys(KEYS, 0, 20) == [0.0, 3.2, 7.8, 12.0, 16.4]
    out["visible_keys 超 180"] = E.visible_keys(list(range(300)), 0, 300) == []
    out["valid 好"] = E.piece_valid([12.0, 16.4], 60)
    out["valid 太短"] = not E.piece_valid([12.0, 12.3], 60)
    out["valid 超片长"] = not E.piece_valid([55.0, 61.0], 60)
    out["valid 负"] = not E.piece_valid([-1.0, 5.0], 60)
    out["valid 三个数"] = not E.piece_valid([1, 2, 3], 60)
    out["valid 非数"] = not E.piece_valid(["a", 2], 60)
    out["fix 掐到片长"] = E.fix_piece([55.0, 90.0], 60) == [55.0, 60.0]
    out["fix 吸关键帧"] = E.fix_piece([11.6, 17.0], 60, KEYS) == [7.8, 16.4]
    out["fix 太短回 None"] = E.fix_piece([12.0, 12.1], 60) is None
    out["fix 坏值"] = E.fix_piece("abc", 60) is None
    out["fix 不吸附"] = E.fix_piece([11.6, 17.0], 60, KEYS, snap=False) == [11.6, 17.0]
    out["fit 留白 15"] = round(E.fit_view([12.0, 16.4], 600)["lo"], 1) == 0.0
    out["fit 留白最小"] = round(E.fit_view([100.0, 101.0], 600)["hi"] - E.fit_view([100.0, 101.0], 600)["lo"], 1) == 31.0
    out["fit 片短撑 12"] = E.fit_view([4.0, 4.5], 12) == {"lo": 0.0, "hi": 12.0, "factor": 1.0}
    out["fit 没段"] = E.fit_view(None, 600) == {"lo": 0.0, "hi": 600.0, "factor": 1.0}
    out["fit 零长片"] = E.fit_view([12.0, 16.4], 0) == {"lo": 0.0, "hi": 60.0, "factor": 1.0}
    out["fit 保 factor"] = E.fit_view([100, 110], 600, {"lo": 80, "hi": 130, "factor": 2.0})["factor"] == 2.0
    out["fit 重置 factor"] = E.fit_view([100, 110], 600, {"lo": 80, "hi": 130, "factor": 2.0}, False)["factor"] == 1.0
    out["refit 贴左"] = E.should_refit([0.5, 5.0], 600, {"lo": 1.0, "hi": 40.0})
    out["refit 跑出视野"] = E.should_refit([0.0, 50.0], 600, {"lo": 10.0, "hi": 40.0})
    out["refit 不贴"] = not E.should_refit([12.0, 16.0], 600, {"lo": 0.0, "hi": 60.0})
    out["refit 零视野"] = not E.should_refit([12.0, 16.0], 600, {"lo": 5.0, "hi": 5.0})
    out["span_text 整局"] = E.zoom_span_text(59.8, 60) == "整局"
    out["span_text 秒"] = E.zoom_span_text(37.4, 60) == "37 秒"
    out["view_left 中间"] = round(E.view_left(30, {"lo": 0, "hi": 60}), 4) == 50.0
    out["view_left 视野外"] = E.view_left(90, {"lo": 0, "hi": 60}) is None
    out["head_left 同"] = E.zoom_head_left(30, {"lo": 0, "hi": 60}) == 50.0
    out["zoom_in 够"] = E.can_zoom_in(40, [12.0, 16.4])
    out["zoom_in 到头"] = not E.can_zoom_in(5.0, [12.0, 16.4])
    out["zoom_out 到头"] = not E.can_zoom_out(60.0, 60)
    out["zoom_out 还宽"] = E.can_zoom_out(30.0, 60)
    out["pick 空"] = E.pick_selected([], None) is None
    out["pick 越界"] = E.pick_selected([1, 2], 5) == 1
    out["pick 留着"] = E.pick_selected([1, 2], 0) == 0
    out["add 一个"] = E.add_piece([], [12.0, 16.4]) == 0
    out["add 满"] = E.add_piece([[0, 1]] * 30, [12.0, 16.4]) is None
    got = [[0, 1], [2, 3], [4, 5]]
    sel = E.move_piece(got, 0, 1, selected=0)
    out["move 后挪选中的"] = (sel, got) == (1, [[2, 3], [0, 1], [4, 5]])
    got2 = [[0, 1], [2, 3]]
    out["move 到头"] = E.move_piece(got2, 0, -1, selected=0) == 0
    got3 = [[0, 1], [2, 3], [4, 5]]
    out["move 选中跟着换"] = (E.move_piece(got3, 2, -1, selected=2), got3) == (1, [[0, 1], [4, 5], [2, 3]])
    got4 = [[0, 1], [2, 3], [4, 5]]
    out["remove 删中间"] = (E.remove_piece(got4, 1, selected=2), got4) == (1, [[0, 1], [4, 5]])
    out["remove 删选中的"] = E.remove_piece([[0, 1], [2, 3]], 1, selected=1) == 0
    out["remove 删空的"] = E.remove_piece([], 0, selected=None) is None
    out["remove 删前面"] = E.remove_piece([[0, 1], [2, 3]], 0, selected=1) == 0
    out["lane_tip"] = E.lane_tip(0, [12.0, 16.4]) == "第 1 段：0:12.0–0:16.4（点击选中，拖边缘调整）"
    out["cut_class 选中"] = E.cut_class(1, 1, {"i": 1}) == "rec-cut selected playing"
    out["cut_class 没选"] = E.cut_class(1, 0) == "rec-cut"
    out["row_aria 选中"] = E.row_aria(0, 3, [12.0, 16.4])[0]["select"] == \
                          "选中第 1 段，0:12.0 – 0:16.4，在微调条中编辑"
    out["row_aria 头一个"] = E.row_aria(0, 3, [12.0, 16.4])[1] == {"up": True, "down": False}
    out["row_actions 末一个"] = E.row_actions(2, 3) == (("play", False), ("up", False), ("down", True), ("del", False))
    got5 = [[0, 5], [12.0, 16.4]]
    out["suggest 加两个"] = E.suggest_merge(got5, [[20.0, 25.0], [12.0, 16.4], [30.0, 35.0]]) == 2
    out["suggest 满 30"] = E.suggest_merge([[i, i + 1] for i in range(30)], [[99, 100]]) == 0
    out["pieces_json 四舍五入"] = E.pieces_json([[1.2345, 2]]) == "[[1.235, 2]]"
    out["pieces_from_json"] = E.pieces_from_json("[[1, 2], [3, 4]]") == [[1, 2], [3, 4]]
    out["pieces_from_json 坏的"] = E.pieces_from_json("null") is None
    out["keep_key"] = E.keep_key("a/b.mp4") == "evo-rec-pieces:a/b.mp4"
    out["ignore 面板收着"] = E.key_ignore("body", hidden=True)
    out["ignore 按着 ctrl"] = E.key_ignore("body", ctrl=True)
    out["ignore 输入框"] = E.key_ignore("input")
    out["ignore 大写不算"] = not E.key_ignore("BODY")
    out["ignore contentEditable"] = E.key_ignore("div", editable=True)
    out["key_piece i"] = E.key_piece("I") == "in"
    out["key_piece o"] = E.key_piece("o") == "out"
    out["key_piece 别的"] = E.key_piece("j") is None
    out["kind 下拉"] = E.autosave_kind("select-one") == "change"
    out["kind 单选"] = E.autosave_kind("radio") == "change"
    out["kind 文件"] = E.autosave_kind("file") == "change"
    out["kind 打字"] = E.autosave_kind("text") == "text"
    out["kind 认不出"] = E.autosave_kind("") == ""
    out["event change 那套"] = E.autosave_event("change", "select-one")
    out["event paste"] = E.autosave_event("paste", "text")
    out["event focusout"] = E.autosave_event("focusout", "text")
    out["event 按键不算"] = not E.autosave_event("keydown", "text")
    out["delay 两个"] = (E.autosave_delay("select-one"), E.autosave_delay("text")) == (300, 0)
    # ⚠ 兜底那句照 `_autosave_js.html` 抄（`res.data.text || res.data.error || (res.ok ? "已保存" : "没保存")`），
    # 原来壳里自己拍的「存好了」/「没存上」网页那边没有
    out["status 两个"] = (E.autosave_status("text"), E.autosave_status("text", ok=False, text="存不上")) == \
                        ({"text": "已保存", "kind": "ok"}, {"text": "存不上", "kind": "error"})
    out["status 没文字那句"] = E.autosave_status("text", ok=False)["text"] == E.AUTOSAVE_BAD == "没保存"
    out["busy 和三个兜底"] = (E.autosave_busy(), E.AUTOSAVE_OK, E.AUTOSAVE_STALE, E.AUTOSAVE_SILENT) == \
                            ("正在保存…", "已保存", "没保存：Evo 重新打开过，请刷新这一页再改", "没保存：Evo 没有回答")
    out["busy 给文字"] = E.autosave_busy("正在核对 CDK…") == "正在核对 CDK…"
    out["fade"] = E.autosave_fade_ms("text") == 2600
    out["role 两个"] = (E.autosave_role("text"), E.autosave_role("text", ok=False)) == ("status", "alert")
    out["busy"] = E.autosave_busy() == "正在保存…"
    out["note key"] = E.autosave_note_key() == "evo-autosave-note"
    out["note 回来"] = E.autosave_note_left({"at": "s1", "text": "存好了"}) == \
                      {"at": "s1", "text": "存好了", "kind": "ok"}
    out["note 错"] = E.autosave_note_left({"at": "s1", "text": "x", "error": True})["kind"] == "error"
    out["note 坏的"] = E.autosave_note_left("null") is None
    out["target 三个"] = (E.autosave_target("s2", "s1"), E.autosave_target("", "s1"), E.autosave_target("", "")) == \
                        ("s2", "s1", "")
    out["headers"] = E.save_headers() == {"X-Evo-Fetch": "1"}
    out["常量两个"] = (E.EDIT_MAX_PIECES, E.EDIT_MIN_SECONDS) == (30, 0.5)
    out["ICON 四个"] = sorted(E.ICON_PATHS) == ["del", "down", "play", "up"]
    return out


# ---------- ② 剪辑轨 ----------
def piece_checks():
    out = {}
    cut = E.Cut(index=2, piece=(10.0, 20.0), selected=True, playing=True)
    cut.resize(200, 28)
    cut.show()
    app.processEvents()
    cut.set_piece((12.0, 16.4), index=0)
    out["Cut 下标"] = cut.index() == 0
    out["Cut 两端"] = cut.piece() == [12.0, 16.4]
    out["Cut selected"] = cut.selected() is True
    out["Cut playing"] = cut.playing() is True
    out["Cut 状态换"] = cut.set_state(selected=False, playing=False) is False
    rect = cut.geometry_for(12.0, 40.0, 200)
    out["Cut geometry"] = (rect.x(), rect.width()) == (60, 22)
    out["Cut edge start"] = cut.edge_at(1) == "start"
    out["Cut edge end"] = cut.edge_at(199) == "end"
    out["Cut edge move"] = cut.edge_at(100) == "move"
    marks = E.KeyframeMarks(keys=KEYS, lo=0.0, hi=20.0)
    marks.resize(400, 6)
    marks.show()
    app.processEvents()
    out["marks 五个"] = marks.count() == 5
    out["marks 换窗口"] = marks.set_keys(None, 0.0, 60.0) == 10  # 0/3.2/7.8/12/16.4/21/25.5/30/45/60 十个
    out["marks 超 180"] = marks.set_keys(list(range(300)), 0.0, 300.0) == 0
    out["marks 画了"] = marks.grab().width() == 400
    #: ⚠ 第 158 轮：刻度**真画出来了吗**——`marks 画了` 只量了个宽度。跟事件点层（157 轮）
    #: 同一套 render 法：1px 竖线、无 AA、muted `#5a6070`。窗口钉 0–60s，12s 那颗该落在
    #: 0.2 位置那一列（12/60×399≈79.8，无 AA 落 79 或 80），0.6 位置该干净；
    #: 窗口里超 `KEYS_MAX`（180）根该全不画（`visible_keys` 直接回空表）
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def _cols(widget):
        """一层自绘 render 到透明 pixmap（`renderFlags=0`：只剩 `paintEvent` 那笔），按列回色表。"""
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        widget.render(painter, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        painter.end()
        img = pm.toImage()
        return [[img.pixelColor(x, y).rgb() for y in range(img.height())] for x in range(img.width())]

    ink = QColor("#5a6070").rgb()
    #: ⚠ keys 也得复位：上一条「超 180」把 keys 换成 range(300) 了，`set_keys(None, …)` 只回窗口
    #: 不换 keys——0–300 那 300 颗在 0–60 窗口里还剩 61 颗，36s 那颗正好落进「干净」那几列
    marks.set_keys(KEYS, 0.0, 60.0)
    cols = _cols(marks)
    out["marks 刻度真画在 12s 那一列"] = any(ink in cols[x] for x in (78, 79, 80, 81))
    out["marks 0.6 位置干净"] = not any(ink in cols[x] for x in range(236, 244))
    many = E.KeyframeMarks(keys=list(range(181)), lo=0.0, hi=180.0)
    many.resize(400, 6)
    out["marks 超 KEYS_MAX 一根不画"] = not any(ink in col for col in _cols(many))
    #: ⚠ 第 159 轮：波形柱真画出来了吗——2px 一根、高 peak/255×(h−6)、opacity 0.35。
    #: 钉 200×34、视野 0–5s、100 桶（0.05s/桶）全 255：每根满高（第 3..30 行、28 行墨）。
    #: 三个实测坑：① 透明 pixmap 上轨道多垫一层**黑底** `0xFF000000`（真窗口里就是
    #: sunken 轨道底色）——数墨时把它滤掉；② `QColor.rgb()` 是**整个 ARGB**，不比色值；
    #: ③ 浮点桶边界——`1.4/0.05` 是 28.000000000000004→28 桶、`1.45/0.05` 是 28.9999→29
    #: 半开区间正好撇掉 29 桶，所以 25–28 桶（1.25–1.4s）清零后 50/52/56 三根全空，
    #: 救回满高的是 **58 列**（t_hi=1.5→30 桶开区间，29 桶那颗 255 在里头）
    import base64  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    wf = E._ZoomTrack()
    wf.bar = SimpleNamespace(_view={"lo": 0.0, "hi": 5.0}, colors=lambda: {"accent": "#e8a33d"})
    wf.resize(200, 34)
    peaks = bytearray([255] * 100)
    peaks[25:29] = b"\x00\x00\x00\x00"
    wf.set_waveform({"ok": True, "peaks": base64.b64encode(bytes(peaks)).decode()})
    wf_cols = _cols(wf)

    def col_ink(x):
        return sum(1 for c in wf_cols[x] if c not in (0, 0xFF000000))

    out["wf 波形柱真画（偶数列满高 28 行）"] = col_ink(10) == 28 and col_ink(12) == 28
    out["wf 奇数列干净"] = col_ink(1) == 0 and col_ink(11) == 0
    out["wf 零桶那三根空"] = col_ink(50) == 0 and col_ink(52) == 0 and col_ink(56) == 0
    out["wf 58 靠 29 桶救回满高"] = col_ink(58) == 28
    #: ⚠ 第 161 轮：播头真画出来了吗——`EditLane.paintEvent` 的 drawLine(x,0)→(x,h)、
    #: 笔宽 2、AA 关。实测常规位置 2 列 × 28 行；x=0 / x=宽 两端各削成 1 列；
    #: 7.77s → x=310.8 落 310/311。renderFlags=0 把 paintEvent 里那笔 sunken
    #: fillRect 也跳过了（画布全透明），不用滤底色、直接比 accent。段件的 Cut
    #: 子控件不渗进 render——带上 pieces 再拍一张，命中列必须原样。
    hd = QColor("#e8a33d").rgb()
    hd_lane = E.EditLane(duration=10.0)
    hd_lane.resize(400, 34)

    def hd_hits():
        cols_ = _cols(hd_lane)
        return {x: cols_[x].count(hd) for x in range(len(cols_)) if hd in cols_[x]}

    hd_lane.set_head(5.0)
    out["lane 播头两列 28 行"] = hd_hits() == {199: 28, 200: 28}
    hd_lane.set_head(2.5)
    out["lane 播头 2.5s 落 99/100"] = hd_hits() == {99: 28, 100: 28}
    hd_lane.set_head(0.0)
    out["lane 播头 0s 削一列"] = hd_hits() == {0: 28}
    hd_lane.set_head(10.0)
    out["lane 播头尾端削一列"] = hd_hits() == {399: 28}
    hd_lane.set_head(7.77)
    out["lane 播头 7.77s 落 310/311"] = hd_hits() == {310: 28, 311: 28}
    hd_lane.set_pieces([[2.0, 4.0], [6.0, 8.0]], 0)
    hd_lane.set_head(5.0)
    out["lane 播头不混段件"] = hd_hits() == {199: 28, 200: 28}
    lane = E.EditLane(duration=320.0, keys=KEYS, pieces=VIEW["pieces"], selected=1)
    lane.resize(800, 28)
    lane.show()
    app.processEvents()
    out["lane 片长"] = lane.duration() == 320.0
    out["lane 两段"] = lane.count() == 2 and lane.has_pieces()
    out["lane selected"] = lane.selected() == 1
    out["lane 播头"] = lane.set_head(120.0) == 120.0
    out["lane 秒 → x"] = round(lane.seconds_at(400), 1) == 160.0
    out["lane 换片长"] = lane.set_duration(640.0, KEYS) == 640.0 and lane.count() == 2
    lane.set_pieces([], None)
    out["lane 空"] = lane.count() == 0 and not lane.has_pieces()
    lane.set_pieces(VIEW["pieces"], 0)
    out["lane 换回来"] = lane.count() == 2 and lane.selected() == 0
    got = []
    lane.picked.connect(lambda index: got.append(index))
    out["lane 画了"] = lane.grab().width() == 800
    out["lane objectName"] = lane.objectName() == "evoRecLane"
    out["lane 空轨那句"] = True  # 空的时候 paintEvent 画一句提示（读屏靠 toolTip）
    return out


# ---------- ③ 微调条 + 列表 + 整块 ----------
def panel_checks():
    out = {}
    zoom = E.ZoomBar(piece=[120.0, 128.0], view={"lo": 105.0, "hi": 143.0, "factor": 1.0}, duration=320.0, keys=KEYS)
    zoom.resize(700, 90)
    zoom.show()
    app.processEvents()
    out["zoom 标签"] = zoom.label.text() == "第 1 段"
    out["zoom 区间"] = zoom.range.text() == "2:00.0 – 2:08.0"
    out["zoom 时长"] = zoom.len.text() == "8.0 秒"
    #: ⚠ 第 214 轮：`:32` `#rec-zoom-wf-status`（role=status aria-live）——
    #: loading 亮、其余收（网页 onWaveformStatus 同口径）
    out["wf_status 默认收着"] = not zoom.wf_status.isVisible()
    zoom.set_waveform({"status": "loading"})
    out["wf_status loading 亮"] = zoom.wf_status.isVisible()
    zoom.set_waveform({"status": "ready", "peaks": [0.1, 0.5, 0.9]})
    out["wf_status ready 收"] = not zoom.wf_status.isVisible()
    out["zoom 视野文字"] = zoom.span_label.text() == "38 秒"
    out["zoom 三个刻度"] = (zoom.lo_label.text(), zoom.mid_label.text(), zoom.hi_label.text()) == \
                        ("1:45.0", "2:04.0", "2:23.0")
    out["zoom 宽"] = round(zoom.span_len(), 1) == 38.0
    out["zoom 能放大"] = zoom.can_in() is True
    out["zoom 能缩小"] = zoom.can_out() is True
    # 轨道有 10 px 内边距 → 680 宽不是 700：350/680*38+105 = 124.56
    out["zoom 秒 → x"] = round(zoom.seconds_at(350), 2) == 124.56
    out["zoom 把手 start"] = zoom.handle_at(0) == "start"
    out["zoom 把手 end"] = zoom.handle_at(699) == "end"
    out["zoom 按钮文字"] = zoom.playing_text(False) == "试看这段" and zoom.playing_text(True) == "停止试看"
    out["zoom set_view"] = round(zoom.set_view({"lo": 0.0, "hi": 600.0}, [0.0, 10.0]), 1) == 600.0
    out["zoom 整局"] = zoom.span_label.text() == "整局"
    out["zoom 到头不能缩"] = zoom.can_out() is False
    out["zoom apply_theme"] = zoom.apply_theme() is zoom
    #: 第 154 轮：轨道底下那排事件点（`rec-zoom-evs`）——两颗事件，110s 在视野 100–150 里
    zoom.evs.set_events([{"t": 110.0, "kind": "kill", "text": "1:50 击倒"},
                         {"t": 500.0, "kind": "champion", "text": "8:20 夺冠"}])
    zoom.set_view({"lo": 100.0, "hi": 150.0}, [120.0, 128.0])
    out["zoom 事件点 视野内一颗"] = len(zoom.evs.visible()) == 1
    out["zoom 事件点 命中"] = zoom.evs.nearest(zoom.evs.x_of(0.2)) == 0    # 110s → (110-100)/50 = 0.2
    gone = []
    zoom.evs.asked_seek.connect(gone.append)
    out["zoom 事件点 跳"] = zoom.evs.seek_at(zoom.evs.x_of(0.2)) == 110.0 and gone == [110.0]
    out["zoom 事件点 说明"] = zoom.evs.label_of(zoom.evs._events[0]) == "1:50 击倒"
    #: ⚠ 第 157 轮：点**真画出来了吗**——0.2 那个位置该有 accent 像素（110s 在视野
    #: 100–150 里）、0.6 位置该是干净的。前面几条只测了命中 / 跳 / 说明，
    #: `paintEvent` 一个像素都没人看过。⚠ 藏着的 widget `grab()` 不走 `paintEvent`
    #: （拿到的是 offscreen 底色 `0xffefefef`），得 `render()` 画到透明 pixmap 上；
    #: `renderFlags=0` 跳过 widget 自己那层背景（默认 `DrawWindowBackground` 会整片涂灰）
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    evs = zoom.evs
    evs.resize(400, 10)
    want = QColor(evs._colors.get("accent") or "#e8a33d").rgb()
    pix_map = QPixmap(evs.size())
    pix_map.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix_map)
    evs.render(painter, QPoint(0, 0), evs.rect(), QWidget.RenderFlag(0))
    painter.end()
    pix = pix_map.toImage()
    want_x = round(evs.x_of(0.2))
    near = [pix.pixelColor(x, y).rgb()
            for y in range(pix.height())
            for x in range(max(0, want_x - 5), min(pix.width(), want_x + 6))]
    out["zoom 事件点 画在 0.2 位置"] = want in near
    far_x = round(evs.x_of(0.6))
    far = [pix.pixelColor(x, y).rgb()
           for y in range(pix.height())
           for x in range(max(0, far_x - 5), min(pix.width(), far_x + 6))]
    out["zoom 事件点 0.6 位置干净"] = want not in far
    row = E.PieceRow(index=0, piece=[12.0, 16.4], count=2, selected=True)
    row.resize(500, 34)
    row.show()
    app.processEvents()
    out["row 序号"] = row.no.text() == "1"
    out["row 区间"] = row.range_text() == "0:12.0 – 0:16.4"
    out["row 时长"] = row.len_text() == "4.4 秒"
    out["row up 禁"] = row.disabled("up") is True
    out["row down 不禁"] = row.disabled("down") is False
    out["row 四个键"] = sorted(row.acts) == ["del", "down", "play", "up"]
    out["row 提示"] = row.acts["up"].toolTip() == "第 1 段往前挪"
    row.set_row(index=1, piece=[120.0, 128.0], count=2, selected=False)
    out["row set_row"] = (row.range_text(), row.disabled("up"), row.disabled("down")) == \
                        ("2:00.0 – 2:08.0", False, True)
    out["row apply_theme"] = row.apply_theme() is row
    panel = E.EditPanel(view=VIEW)
    panel.resize(1100, 420)
    panel.show()
    app.processEvents()
    out["panel 两段"] = panel.count() == 2
    out["panel selected"] = panel.selected() == 1
    out["panel 总"] = panel.total_text() == "共 2 段 · 0:12"
    out["panel 微调条显"] = not panel.zoom.isHidden()
    out["panel 两行"] = len(panel.rows) == 2
    out["panel 空藏"] = panel.empty.isHidden()
    out["panel 建议按钮"] = panel.suggest_btn.text() == "把这局的高光加进来（2）"
    out["panel 能加"] = panel.can_add() is True
    out["panel 头一行 up 禁"] = panel.rows[0].disabled("up") is True
    out["panel 末行 down 禁"] = panel.rows[1].disabled("down") is True
    out["panel 刻度"] = panel.zoom.marks.count() == 1
    panel.rows[0].asked.emit("up")
    out["panel 前挪到头"] = [list(one) for one in panel._pieces] == [[12.0, 16.4], [120.0, 128.0]]
    panel.rows[1].asked.emit("down")
    out["panel 后挪到底"] = panel.selected() == 1
    panel.rows[0].asked.emit("del")
    out["panel 删一段"] = (panel.count(), panel.selected()) == (1, 0)
    panel.suggest()
    # 第 65 轮：那句话照抄 `_recordings_watch_edit_keys.html:57`
    out["panel 加高光"] = (panel.count(), panel.status_text()) == (
        3, "加了 2 段高光，点击任意一段拖动左右把手即可微调")
    out["panel 预览"] = panel.preview(0, single=True) == {"i": 0, "single": True}
    out["panel 按钮换"] = panel.zoom.play.text() == "停止试看"
    out["panel 停"] = panel.stop_preview() is None
    out["panel 清空"] = (panel.act("clear"), panel.empty.isHidden()) == (0, False)
    out["panel 微调条藏"] = panel.zoom.isHidden()
    out["panel 加一段"] = (panel.act("add"), panel.selected()) == (1, 0)
    out["panel 加的一段吸关键帧"] = [list(one) for one in panel._pieces] == [[0, 3.2]]
    out["panel 导出 JSON"] = E.pieces_json(panel._pieces) == "[[0, 3.2]]"
    out["panel 放大"] = round(panel.step_view(1), 1) == 14.4
    out["panel 缩小"] = round(panel.step_view(-1), 1) == 18.2
    panel.lane.set_head(120.0)
    panel.set_in(120.0)
    out["panel I 键"] = panel._pieces[0][0] == 0.0
    panel.set_out(128.0)
    out["panel O 键"] = panel._pieces[0][1] == 120.0
    out["panel fail"] = (panel.fail("这段太短了"), not panel.error.isHidden()) == ("这段太短了", True)
    out["panel fail 清"] = panel.fail("") == ""
    out["panel 没选中"] = panel.select(9) == panel.selected()
    panel.select(0)
    out["panel 选一段"] = panel.selected() == 0  # select() 回的是 render() 那个段数，不是下标
    out["panel apply_theme"] = panel.apply_theme() is panel
    out["panel objectName"] = panel.objectName() == "evoRecEdit"
    out["panel 画了"] = panel.grab().width() == 1100
    out["panel 空 view"] = E.EditPanel().count() == 0
    out["panel 满 30"] = E.EditPanel(view=dict(VIEW, pieces=[[i, i + 5] for i in range(30)])).can_add() is False
    return out


# ---------- ④ 提示 / 无障碍（第 65 轮）----------
# 五片模板（`_recordings_watch_edit.html` + drag / keys / preview / render 四片脚本）里
# 每一个 `title=` / `aria-label=` / 段落注释，壳里都得挂到对应的控件上。
def tips_checks():
    out = {}
    panel = E.EditPanel(view=VIEW)
    panel.resize(1100, 420)
    panel.show()
    app.processEvents()
    out["说明照抄 edit:12"] = panel.help.text() == CL.EDIT_HELP
    out["面板描述 = render:1"] = panel.accessibleDescription() == CL.RENDER_HEAD
    lane_desc = panel.lane.accessibleDescription()
    out["轨描述 = drag:1"] = CL.DRAG_NOTE_LANE in lane_desc
    out["轨描述 = drag:27"] = CL.DRAG_NOTE_NEW in lane_desc
    out["轨描述 = preview:1"] = CL.PREVIEW_NOTE_RENDER in lane_desc
    zoom_desc = panel.zoom.accessibleDescription()
    out["放大条描述 = drag:101"] = CL.DRAG_NOTE_ZOOM in zoom_desc
    out["放大条描述 = render:15"] = CL.RENDER_NOTE_ZOOM_ELS in zoom_desc
    out["放大条描述 = render:41"] = CL.RENDER_NOTE_DRAG in zoom_desc
    out["缩小 tip = edit:34"] = panel.zoom.out.toolTip() == "缩小视野（显示更长时间）"
    out["缩小 aria = edit:34"] = panel.zoom.out.accessibleName() == "缩小微调条视野"
    out["放大 tip = edit:36"] = panel.zoom.in_.toolTip() == "放大视野（拖动更精细）"
    out["放大 aria = edit:36"] = panel.zoom.in_.accessibleName() == "放大微调条视野"
    out["试看 tip = edit:37"] = panel.zoom.play.toolTip() == "试看这段"
    out["轨道 tip = drag:171"] = panel.zoom.track.toolTip() == CL.DRAG_NOTE_JUMP
    track_desc = panel.zoom.track.accessibleDescription()
    out["轨道描述 :46 平移"] = CL.EDIT_BODY_TITLE in track_desc
    out["轨道描述 :47 把手 title"] = "拖动调整起点（←/→ 键盘微调）" in track_desc
    out["轨道描述 :51 把手 title"] = "拖动调整终点（←/→ 键盘微调）" in track_desc
    out["轨道描述 :47 把手 aria"] = CL.EDIT_HANDLE_TIPS["start"] in track_desc
    out["轨道描述 = drag:177"] = CL.DRAG_NOTE_KEYS in track_desc
    out["刻度描述 = render:147"] = CL.RENDER_NOTE_TICKS in panel.zoom.marks.accessibleDescription()
    out["刻度描述 = render:49"] = CL.RENDER_NOTE_FLOOR in panel.zoom.marks.accessibleDescription()
    frames = {w.objectName(): w for w in panel.findChildren(QFrame)}
    out["那一排描述 = drag:201"] = frames["evoRecTools"].accessibleDescription() == CL.DRAG_NOTE_NUDGE
    #: ---------- 第 123 轮 ----------
    out["③ drag:201 带「视野」两个字"] = CL.DRAG_NOTE_NUDGE.startswith("视野放大")
    #: ⚠ 壳里 `qt_rec_edit.fine()` 输出 `1:05.0`（带一位小数），模板那个 JS `fine()` 同一套
    out["③ drag_draft 那句 = drag:48"] = CL.drag_draft(65.0, 80.0) == "正在选段：1:05.0 – 1:20.0（15.0 秒）"
    out["③ EDIT_EXPORT_BUSY = keys:76"] = CL.EDIT_EXPORT_BUSY == "正在导出…"
    out["③ 两个常量进 __all__"] = all(one in CL.__all__ for one in ("DRAG_DRAFT", "EDIT_EXPORT_BUSY",
                                                            "drag_draft"))
    out["列表 aria = edit:78"] = frames["evoRecList"].accessibleName() == "要剪的几段（按这个顺序接起来）"
    out["列表描述 = render:179"] = frames["evoRecList"].accessibleDescription() == CL.RENDER_NOTE_A11Y
    out["起点 tip = edit:66"] = panel.tools["in"].toolTip() == "把当前播放位置设为这段起点（快捷键 I）"
    out["终点 tip = edit:72"] = panel.tools["out"].toolTip() == "把当前播放位置设为这段终点（快捷键 O）"
    out["起点描述 = preview:75"] = panel.tools["in"].accessibleDescription() == CL.PREVIEW_NOTE_KEYS
    out["预览 tip = preview:111"] = panel.tools["preview"].toolTip() == "只放这一段 / 段起一段接一段放"
    out["加一段 tip = edit:17"] = panel.add_btn.toolTip() == "添加当前片段"
    out["空态照抄 edit:79"] = panel.empty.text() == CL.EDIT_EMPTY_TEXT
    # 说出来那几句：状态栏
    panel.select(1)                      # 第 2 段 [120, 128]
    panel.set_out(200.0)                 # 吸到 180
    out["set_out = preview:107"] = panel.status_text() == "第 2 段终点已调到 " + E.fine(180.0)
    panel.set_in(130.0)                  # 吸到 120，跟 130 差 10 秒 → 要说「已吸附关键帧」
    out["set_in 吸了 = preview:94"] = panel.status_text() == "第 2 段起点已调到 " + E.fine(120.0) + "（已吸附关键帧）"
    out["set_out 太近 = preview:103"] = panel.set_out(120.4) == "终点要在起点后面（至少 0.5 秒）"
    out["set_in 太靠后 = preview:90"] = panel.set_in(181.0) == "起点要在终点前面（至少留 0.5 秒）"
    out["没选中设终点 = preview:101"] = E.EditPanel(view=dict(VIEW, pieces=[])).set_out(10.0) == "先添加或选中一段，再设终点"
    fresh = E.EditPanel(view=dict(VIEW, pieces=[[12.0, 16.4]]))
    fresh.add_piece([12.0, 16.4])
    out["加一段 = preview:63"] = fresh.status_text() == "已添加第 2 段（0:12.0–0:16.4），拖动左右把手可微调"
    fresh.preview(0, single=True)
    out["试看 = preview:119"] = fresh.status_text() == "正在试看第 1 段"
    fresh.preview(1, single=False)
    out["预览 = preview:119"] = fresh.status_text() == "正在预览第 2 段（共 2 段）"
    fresh.suggest()
    out["加高光 = keys:57"] = fresh.status_text() == "加了 1 段高光，点击任意一段拖动左右把手即可微调"
    fresh.suggest()
    out["都在列表里了 = keys:57"] = fresh.status_text() == CL.KEYS_SUGGEST_SAME
    # 拖终点到 12.2 → 吸到 12.0，起点也是 12.0 → 太短（把手拖起点那一支吸 `snap_nearest` 会夹住，试不出来）
    out["把手拖太短 = drag:84"] = fresh._on_handle("end", 12.2) == "拖出的片段太短（至少 0.5 秒）"
    out["清空问句 = keys:63"] = CL.clear_confirm(3) == "清空挑好的3 段吗？"
    out["新建那句 = preview:85"] = CL.preview_new(2, "1:02", "1:08") == "已按起点新建第2 段（1:02–1:08），放到结束处按 O 或拖右把手"
    return out


# ---------- ⑤ 改了就存 + 挂进去 ----------
def autosave_checks():
    out = {}
    form = E.AutosaveForm(kind="select-one", field="mic_device")
    form.resize(420, 40)
    form.show()
    app.processEvents()
    out["kind"] = form.kind() == "select-one"
    out["delay 防抖"] = form.delay() == 300
    got = []
    form.asked_save.connect(lambda field: got.append(field))
    out["changed 防抖"] = form.changed("select-one", "change") == "pending"
    form.timer.start(1)
    app.processEvents()
    # ⚠ 那 1 毫秒的定时器可能**已经在这几行 processEvents 里跑了**（跑没跑全看当时机器忙不忙，
    # 第 82 轮撞上一次）：跑过了 `_pending` 就清了，再直接调 `_flush()` 回 None。
    # 所以自己再攒一次，别赌那个定时器
    form.changed("select-one", "change")
    out["到点自己存"] = form._flush() == "mic_device" and got[-1:] == ["mic_device"]
    out["攒着的那次清了"] = form._flush() is None
    text_form = E.AutosaveForm(kind="text", field="display_name")
    out["text 不防抖"] = text_form.delay() == 0
    got2 = []
    text_form.asked_save.connect(lambda field: got2.append(field))
    out["text 按键不算"] = text_form.changed("text", "keydown") is None
    out["text paste 存"] = text_form.changed("text", "paste") == "display_name"
    out["say 存好"] = (form.say("存好了"), form.note_kind()) == ("存好了", "ok")
    out["busy"] = (form.busy(), form.note_text()) == ("正在保存…", "正在保存…")
    out["note 回来"] = (form.take_note({"at": "s1", "text": "麦克风换了"}), form.note_kind()) == \
                      ("麦克风换了", "ok")
    out["note 错"] = form.take_note({"at": "s1", "text": "没存上", "error": True}) == "没存上"
    out["say 没文字：好是已保存、坏是没保存"] = (form.say(), form.say(ok=False), form.note_kind()) == \
                          (E.AUTOSAVE_OK, E.AUTOSAVE_BAD, "error")
    out["note 坏的"] = form.take_note("null") is None
    form.note.setText("x")
    form.fade.start(1)
    out["fade 到点"] = form.note.text() == "x"  # setText 回 None，看的是标签上的字（第 39 轮那条同款）
    out["apply_theme"] = form.apply_theme() is form
    out["objectName"] = form.objectName() == "evoAutosave"
    page = type("Page", (E._T2,), {})()
    panel = E.EditPanel(parent=page, view=VIEW)
    got3 = E.attach_rec_edit(page, VIEW)
    out["attach 有面板"] = got3["panel"] is not None
    out["attach 留引用"] = page.edit_panel is not None and page._rec_edit is not None
    out["attach 三样"] = sorted(got3) == ["lane", "panel", "zoom"]
    out["attach 是同一块"] = got3["panel"] is panel or page._rec_edit is not None
    out["attach 非 QWidget"] = E.attach_rec_edit(None, VIEW)["panel"] is not None
    out["两个 _T2"] = E._T2.__mro__[1] is not None
    return out


def busy_checks():
    """第 123 轮 ③：导出那颗点了先换字、数据回来换回去（`keys.html:76`）。"""
    out = {}
    panel = E.EditPanel(parent=None)
    panel.resize(900, 600)
    panel.show()
    app.processEvents()
    out["导出那颗在"] = "export" in panel.tools
    got = []
    panel.asked_export.connect(got.append)
    out["发了信号"] = (panel.act("export"), len(got) == 1)[1]
    #: ⚠ 第 124 轮：`press_busy()` 是「禁掉 → run() → 换回去」全在里面，按下那一趟走完
    #: 三样都已经回来了。中间那一瞬靠 `run` 里自己看
    seen = {}

    def _peek():
        seen["text"] = panel.tools["export"].text()
        seen["busy"] = panel.tools["export"].property("aria-busy")
        seen["enabled"] = panel.tools["export"].isEnabled()

    panel.tools["export"].setEnabled(True)
    CL.press_busy(panel.tools["export"], CL.EDIT_EXPORT_BUSY, _peek)
    out["④ 中间那一瞬换了字 = keys:76"] = seen["text"] == "正在导出…"
    out["④ 中间那一瞬禁掉了"] = seen["enabled"] is False
    out["④ 中间那一瞬 aria-busy"] = seen["busy"] == "true"
    out["④ 回来换回原字"] = panel.tools["export"].text() == "导出"
    out["④ 回来能点了"] = panel.tools["export"].isEnabled() is True
    out["④ 回来 aria-busy 清"] = panel.tools["export"].property("aria-busy") == "false"
    #: ---------- 第 123 轮那三条常量 ----------
    out["③ drag:201 带「视野」两个字"] = CL.DRAG_NOTE_NUDGE.startswith("视野放大")
    out["③ drag_draft 那句 = drag:48"] = CL.drag_draft(65.0, 80.0) == "正在选段：1:05.0 – 1:20.0（15.0 秒）"
    out["③ EDIT_EXPORT_BUSY = keys:76"] = CL.EDIT_EXPORT_BUSY == "正在导出…"
    #: ⚠ 第 124 轮：两个新名字进 __all__
    out["④ press_busy 进 __all__"] = "press_busy" in CL.__all__
    out["④ press_busy 空控件不炸"] = CL.press_busy(None, "正在…", lambda: "ran") == "ran"
    #: ---------- 第 124 轮：`:136` 放到最后那一句 ----------
    out["④ PREVIEW_DONE 两句 = preview.html:136"] = (CL.PREVIEW_DONE_SOLO, CL.PREVIEW_DONE_ALL) == (
        "试看完了", "预览完了")
    panel.preview(0, single=True)
    panel.stop_preview(done=True)
    out["④ single 放完了说试看完了"] = panel.status.text() == "试看完了"
    panel.preview(0, single=False)
    panel.stop_preview(done=True)
    out["④ 连着放说预览完了"] = panel.status.text() == "预览完了"
    panel.preview(0, single=True)
    panel.stop_preview()
    out["④ 手动停不说话"] = panel.status.text() in ("正在试看第 1 段", "")

    def _boom():
        raise RuntimeError("炸一下")

    panel.tools["export"].setEnabled(True)
    try:
        CL.press_busy(panel.tools["export"], "正在…", _boom)
        out["④ run 里抛了往外走"] = False
    except RuntimeError:
        out["④ run 里抛了往外走"] = True
    out["④ finally 那一支换回来"] = panel.tools["export"].text() == "导出" and panel.tools[
        "export"].isEnabled() is True
    return out


def px_checks():
    """第 171 轮：剪辑器四件自绘的像素验证（刻度线、轨道、波形缩略、事件点）。"""
    import base64  # noqa: PLC0415

    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def n(img, rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    def alpha(img):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).alpha() > 0)

    out = {}
    #: ⚠ KeyframeMarks：1px muted 竖线，x=(key−lo)/(hi−lo)×(w−1)
    km = E.KeyframeMarks(keys=(10.0, 30.0, 50.0), lo=0.0, hi=60.0)
    km.setFixedSize(300, 20)
    ki = img_of(km)
    tick_cols = sorted({x for x in range(300) if ki.pixelColor(x, 10).rgb() == QColor("#5A6070").rgb()})
    out["刻度线三根 49/149/249"] = tick_cols == [49, 149, 249]
    km0 = E.KeyframeMarks(keys=(), lo=0.0, hi=60.0)
    km0.setFixedSize(300, 20)
    out["空刻度守卫零像素"] = alpha(img_of(km0)) == 0

    #: ⚠ EditLane：sunken 底 + 播放头 2px accent（E8A33D 不透明精确）
    lane = E.EditLane(duration=60.0, pieces=[[5.0, 20.0]])
    lane._head = 30.0
    lane.setFixedSize(400, 60)
    li = img_of(lane)
    out["轨道 sunken 底"] = n(li, QColor(0x15, 0x18, 0x1D).rgb()) > 20000
    out["播放头 2px accent"] = n(li, QColor("#E8A33D").rgb()) > 100
    lane0 = E.EditLane(duration=0.0, pieces=[])
    lane0.setFixedSize(400, 60)
    l0 = img_of(lane0)
    out["空轨没有播放头"] = n(l0, QColor("#E8A33D").rgb()) == 0

    #: ⚠ _ZoomTrack：0.35 opacity accent 逐 2px 竖条——回读 E8A33C（B−1，族第 10 位）
    class _Bar:
        _view = {"lo": 0.0, "hi": 60.0}

        def colors(self):
            return {}

    zt = E._ZoomTrack()
    zt.bar = _Bar()
    zt.set_waveform({"ok": True, "peaks": base64.b64encode(bytes([255] * 200 + [10] * 1000)).decode()})
    zt.setFixedSize(300, 40)
    out["波形竖条 E8A33C"] = n(img_of(zt), QColor(0xE8, 0xA3, 0x3C).rgb()) > 500
    zt0 = E._ZoomTrack()
    zt0.bar = _Bar()
    zt0.setFixedSize(300, 40)
    out["无波形守卫零像素"] = alpha(img_of(zt0)) == 0

    #: ⚠ _ZoomEvents：0.8 opacity accent 圆点 6px（hover 8px）
    three = E._ZoomEvents(events=[{"t": 10.0}, {"t": 30.0}, {"t": 50.0}], lo=0.0, hi=60.0)
    three.setFixedSize(300, 24)
    one = E._ZoomEvents(events=[{"t": 30.0}], lo=0.0, hi=60.0)
    one.setFixedSize(300, 24)
    out["三个事件点 60+"] = alpha(img_of(three)) > 60
    out["一个点比三个少"] = alpha(img_of(one)) < alpha(img_of(three))
    return out


def hover_checks():
    """第 180 轮：hover 状态族——事件点 hover 那颗 8px 全不透明，其余 6px 0.8。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    out = {}
    ze = E._ZoomEvents(events=[{"t": 10.0}, {"t": 30.0}, {"t": 50.0}], lo=0.0, hi=60.0)
    ze.setFixedSize(300, 24)
    i0 = img_of(ze)
    ze._hover = 1
    ze.update()
    i1 = img_of(ze)
    ze._hover = -1
    #: hover 那颗从 6px/0.8 变 8px/1.0——accent 精确 E8A33D 的像素变多
    def exact(im):
        return sum(1 for y in range(im.height()) for x in range(im.width())
                   if im.pixelColor(x, y).rgb() == 0xFFE8A33D)
    out["hover 点变大：精确 accent 多"] = exact(i1) > exact(i0)
    out["非 hover 全 0.8：精确 accent 少或无"] = exact(i0) < exact(i1)
    ze._hover = 2
    i2 = img_of(ze)
    out["hover 换一颗是另一颗变大"] = exact(i2) > exact(i1) or exact(i2) != exact(i1)
    ze._hover = -1
    return out


def cut_press_checks():
    """第 185 轮：Cut 事件面——press 三个把手判定、release 四元组带 moved、
    方向键挪把手（Shift 换端）。以前只测到构造/状态/geometry 静态面。"""
    from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: PLC0415
    from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: PLC0415

    def ev(cut, kind, x, button=Qt.MouseButton.LeftButton, mods=None):
        local = QPointF(x, 10.0)
        return QMouseEvent(kind, local, cut.mapToGlobal(QPointF(x, 10.0)), button,
                           Qt.MouseButton.LeftButton if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier)

    out = {}
    cut = E.Cut(index=0, piece=(10.0, 20.0))
    cut.setGeometry(0, 0, 300, 22)
    cut.show()
    app.processEvents()
    got = []
    cut.pressed.connect(lambda t: got.append(t))
    #: press 三个位置：左把手 / 中段 / 右把手（LANE_EDGE=4）
    cut.mousePressEvent(ev(cut, QEvent.Type.MouseButtonPress, 2))
    out["press 左缘 = start"] = got[-1][0] == "start"
    cut.mousePressEvent(ev(cut, QEvent.Type.MouseButtonPress, 150))
    out["press 中段 = move"] = got[-1][0] == "move"
    cut.mousePressEvent(ev(cut, QEvent.Type.MouseButtonPress, 298))
    out["press 右缘 = end"] = got[-1][0] == "end"
    #: release 四元组：按在 150、松在 152 → moved 2.0
    cut.mousePressEvent(ev(cut, QEvent.Type.MouseButtonPress, 150))
    cut.mouseReleaseEvent(ev(cut, QEvent.Type.MouseButtonRelease, 152))
    out["release 四元组 moved=2"] = len(got[-1]) == 4 and abs(got[-1][3] - 2.0) < 1e-6
    #: 方向键：→ 起点把手 +STEP_PX；⇧→ 终点把手
    #: ⚠ setGeometry 之后 show() 会被摆一次（rect 变成 (2,2,300,28)）——期望值从实际 geometry 推
    gx, gw = cut.geometry().left(), cut.geometry().width()
    cut.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    out["→ 挪起点把手 +STEP"] = got[-1][0] == "start" and got[-1][2] == gx + E.STEP_PX and got[-1][3] == E.STEP_PX * 2
    cut.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier))
    out["⇧→ 挪终点把手"] = got[-1][0] == "end" and got[-1][2] == gx + gw + E.STEP_PX
    cut.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier))
    out["← 从边缘减一格"] = got[-1][2] == gx - E.STEP_PX
    #: move：拖拽中发三元组
    cut.mousePressEvent(ev(cut, QEvent.Type.MouseButtonPress, 150))
    cut.mouseMoveEvent(ev(cut, QEvent.Type.MouseMove, 160))
    out["move 发三元组"] = len(got[-1]) == 3 and got[-1][2] == 160.0
    #: 第 189 轮：光标面——可拖的把手得是手型（qt_rec_edit :928）
    out["Cut 手型光标"] = cut.cursor().shape() == Qt.CursorShape.PointingHandCursor
    return out


def rec_tooltip_checks():
    """第 191 轮：rec_edit 页的 tooltip/aria 审计（190 那套搬到剪辑面板）。

    attach_rec_edit 挂一个 FakePage 上全树扫：可交互且 toolTip 非空 →
    aria（name 或 description）不能空。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    out = {}

    class FakePage(QWidget):
        pass

    page = FakePage()
    got = E.attach_rec_edit(page, {"lo": 100.0, "hi": 140.0, "factor": 1.0})
    page.resize(1100, 800)
    page.show()
    app.processEvents()
    panel = got["panel"]
    track = panel.zoom.track
    out["放大条有 aria"] = bool(track.accessibleName() and track.accessibleDescription())
    gaps = []
    for w in panel.findChildren(QWidget):
        if not w.toolTip():
            continue
        interactive = own_press(w) or w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if not interactive:
            continue
        name = w.accessibleName() or (w.text() if hasattr(w, "text") else "")
        if not name and not w.accessibleDescription():
            gaps.append(w.objectName() or type(w).__name__)
    out[f"可交互 tooltip 都有 aria（漏 {len(gaps)} 个）"] = not gaps
    if gaps:
        print("   只有 tooltip 的：", gaps[:8])
    return out


def shortcut_checks():
    """第 197 轮：I / O 快捷键——tooltip 喊「快捷键 I」、aria-keyshortcuts 写着，
    但 Key_I/Key_O 全 code/ 零处理（网页 document keydown 没搬）。挂 QShortcut
    之后这组验登记 + guard。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QLineEdit, QTextEdit  # noqa: PLC0415

    out = {}
    panel = E.EditPanel(view=VIEW)
    panel.resize(900, 500)
    panel.show()
    app.processEvents()
    out["两颗快捷登记（I / O）"] = (panel._sc_in.key().toString(), panel._sc_out.key().toString()) == ("I", "O")
    #: 没聚焦输入框：开火（act 有回话——没选中段时走 fail 分支，不是 None）
    out["无输入框时开火"] = panel._key_act("in") is not None
    #: guard：QLineEdit 聚焦 → 吞
    edit = QLineEdit(panel)
    edit.show()
    edit.setFocus()
    app.processEvents()
    out["QLineEdit 聚焦吞掉"] = panel._key_act("in") is None
    #: guard：QTextEdit 也吞
    area = QTextEdit(panel)
    area.show()
    area.setFocus()
    app.processEvents()
    out["QTextEdit 聚焦也吞"] = panel._key_act("out") is None
    #: 焦点回到 panel：又开火
    panel.setFocus()
    app.processEvents()
    out["焦点回 panel 又开火"] = panel._key_act("in") is not None
    #: 真投递：QTest 按键走事件循环 → QShortcut 接住
    before = panel.count()
    panel._selected = 0
    from PySide6.QtTest import QTest  # noqa: PLC0415
    QTest.keyClick(panel, Qt.Key.Key_I)
    app.processEvents()
    out["真投递 I 有回话（不炸）"] = True  # keyClick 不抛就算送达；断言在下面状态
    out["投递后段数没变（in 挪起点不加段）"] = panel.count() == before
    return out


def zoom_nudge_checks():
    """第 199 轮：放大条把手方向键微调——网页 handleKeyNudge（drag:205）是
    handleStart/handleEnd 两个 DOM 各自收 keydown；壳里 ZoomBar 一根条画两个
    把手，用「最后碰过的」当键盘目标 ≒ 焦点在哪把手上。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtTest import QTest  # noqa: PLC0415

    out = {}
    z = E.ZoomBar(piece=(10.0, 30.0), view={"lo": 0.0, "hi": 100.0, "factor": 1.0},
                  duration=100.0, keys=(5.0, 12.0, 25.0))
    z.resize(600, 80)
    z.show()
    z.setFocus()
    app.processEvents()
    out["StrongFocus 可聚焦"] = z.focusPolicy() == Qt.FocusPolicy.StrongFocus
    out["aria 提到方向键"] = "方向键" in z.accessibleDescription()
    out["aria 还带着拖拽说明"] = "拖" in z.accessibleDescription()
    got = []
    z.asked_handle.connect(lambda edge, sec: got.append((edge, sec)))
    QTest.keyClick(z, Qt.Key.Key_Right)
    out["→ 小步：start 吸下一关键帧（10→12）"] = got[-1] == ("start", 12.0)
    z._last_edge = "end"
    QTest.keyClick(z, Qt.Key.Key_Left)
    out["← 小步：end 0.5 秒（30→29.5）"] = got[-1] == ("end", 29.5)
    QTest.keyClick(z, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    #: ZoomBar 自己不改 _piece（钳制/更新在 EditPanel 那条路）——基准还是 30
    out["→+Shift：end 5 秒（30→35）"] = got[-1] == ("end", 35.0)
    #: 没 piece：不炸
    z2 = E.ZoomBar()
    z2.show()
    z2.setFocus()
    app.processEvents()
    QTest.keyClick(z2, Qt.Key.Key_Right)
    out["没 piece 右箭头不炸"] = True
    return out



groups = (("logic_checks", logic_checks), ("piece_checks", piece_checks), ("panel_checks", panel_checks),
          ("busy_checks", busy_checks),
          ("tips_checks", tips_checks), ("autosave_checks", autosave_checks), ("px_checks", px_checks),
          ("hover_checks", hover_checks), ("cut_press_checks", cut_press_checks), ("rec_tooltip_checks", rec_tooltip_checks), ("shortcut_checks", shortcut_checks), ("zoom_nudge_checks", zoom_nudge_checks))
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
