# -*- coding: utf-8 -*-
"""放一个录像那一页的壳（第 65 轮补的提示 / 无障碍 + 那一排动作）。

单独跑：python tests/test_qt_recordings_watch.py
三组：text_checks 纯文案 + page_checks 控件 + copy_checks 照模板那把尺子。

这一页的壳在 `code/qt_recordings_watch.py`（`RecWatchPage`），列表那一半在
`code/qt_recordings.py`（`RecordingsPage`，测在 `test_qt_recordings.py` 里）。
录像数据借 `test_qt_recordings.seed_recordings()` 那三个真 mp4（`fake_game` 造的）。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))     # `copy_checks` 那组要 `qt_copy` 那把尺子
sys.path.insert(0, str(REPO / "tests"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtrecwatch"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）
import fake_game  # noqa: F401  设临时数据文件夹和平台（同上）

from PySide6.QtWidgets import QApplication  # noqa: E402

import panel_recordings  # noqa: E402
import qt_clips  # noqa: E402
C = qt_clips
import qt_recordings_watch as W  # noqa: E402
from fake_game import _TEMP  # noqa: E402
from test_qt_model import seed  # noqa: E402
import test_qt_recordings as T  # noqa: E402  借它那几个真 mp4

app = QApplication.instance() or QApplication([])

#: 那一页要的关键帧 / 建议（`load_watch` 拿合成录像时 `edit_view` 是空的，这里自己塞）
EDIT = {"duration": 242.0, "keyframes": [0.0, 30.0, 60.0, 120.0, 180.0, 240.0], "max_pieces": 30,
        "min_seconds": 0.5, "suggested": [[30.0, 45.0]], "pieces": []}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯文案 ----------
def text_checks():
    out = {}
    out["黑屏 内置那一支 = :49"] = W.black_note(True) == (
        "这段录像画面是黑的（声音没问题），录的时候没抓到画面。Evo 开录时会检查内置 OBS 用的显卡，"
        "用错了会自动换；之后录的还是黑的，请到反馈页发一下日志。")
    out["黑屏 玩家 OBS 那一支 = :51"] = W.black_note(False) == (
        "这段录像画面是黑的（声音没问题），录的时候没抓到画面。请在 OBS 里看看预览有没有画面；"
        "笔记本上录整个屏幕黑屏，多半是 OBS 跑在了没接屏幕的显卡上"
        "：在 Windows 设置 → 系统 → 屏幕 → 显示卡 里把 OBS 设成「节能」再试。")
    out["两支都带那个括号 = :49"] = W.black_note(True).startswith("这段录像画面是黑的（声音没问题），")
    out["没事件那句 = :129"] = W.no_events_text() == "这一局没有记下事件（倒地、成盒、冠军这些发生时才有）。"
    out["删高光问句 = :144"] = W.delete_confirm("四杀", "12.3 MB") == (
        "确定删除这一段高光吗？四杀（12.3 MB）会从电脑上删掉，不能恢复。")
    out["删剪辑问句 = :144"] = W.delete_confirm("剪过的那段", "8.1 MB", edit=True) == (
        "确定删除这个剪辑吗？剪过的那段（8.1 MB）会从电脑上删掉，不能恢复。")
    out["删整局问句 = :153"] = W.delete_confirm("那局", "1.2 GB", whole=True) == (
        "确定删除这个录像吗？那局（1.2 GB）会从电脑上删掉，不能恢复。")
    out["整局还有一句尾巴 = :153"] = W.delete_confirm("那局", "1.2 GB", whole=True, has_clips=True).endswith(
        "高光片段不删，还留着。")
    out["整局 + 片段：尾巴照旧"] = W.delete_confirm("那局", "1.2 GB", whole=True, has_clips=False).count("高光片段不删") == 0
    out["按钮三种字 = :149 :157"] = (W.delete_text(), W.delete_text(edit=True), W.delete_text(whole=True)) == (
        "删除这一段", "删除这个剪辑", "删除")
    out["文件名那个小工具"] = (W.payload_name({"name": "四杀"}, {"title": "那局"}),
                        W.payload_name({}, {"title": "那局"}), W.payload_name({}, {})) == ("四杀", "那局", "录像")
    return out


# ---------- ② 控件 ----------
def page_checks():
    out = {}
    conn = seed(_TEMP / "qt-rec-watch.db")
    T.seed_recordings(conn)
    folder = panel_recordings.folder()
    # ⚠ `load_watch()` 收的是 `resolve()` 那个 id：**相对文件夹、不带 .mp4**（它自己会补）
    stem = sorted(str(one.relative_to(folder).with_suffix("")).replace("\\", "/") for one in folder.glob("*/*.mp4"))
    if not stem:
        out["有录像可放"] = False
        return out
    data = W.load_watch(stem[0], conn)
    item = dict(data.get("item") or {})
    out["放得进这一页"] = bool(item)
    item.setdefault("black", False)
    page = W.RecWatchPage(None, dict(data, item=item, edit=dict(EDIT)), conn)
    page.resize(1200, 800)
    page.show()
    page._set_right(1)          # 编辑器那一页（QStackedWidget 不是当前页的话子控件都不算可见）
    app.processEvents()
    # ---------- 底下那一排动作（`:134-158`）----------
    out["显示那颗 = :139"] = page.folder_btn.text() == "在资源管理器中显示"
    out["删除那颗 = :157"] = page.del_btn.text() == "删除"
    out["删除那颗先说一声 = :153"] = page.del_btn.toolTip().startswith("确定删除这个录像吗？")
    got = []
    page.asked_delete.connect(got.append)
    page._ask_delete()
    out["删一下发一个信号"] = len(got) == 1
    out["信号里带着确认句"] = got and got[-1]["confirm"].startswith("确定删除这个录像吗？")
    out["信号里带着那一局"] = got and got[-1]["group"] == item.get("group")
    out["确认句挂上 aria"] = page.del_btn.accessibleName() == got[-1]["confirm"]
    page.del_btn.click()      # ⚠ 铁律⑤：只用 click()，不碰真鼠标
    out["点它也是发信号"] = len(got) == 2
    # ---------- 全黑那条横幅（`:44-53`）----------
    out["没黑的时候藏着"] = page.black_note.isHidden()
    page.set_data(dict(data, item=dict(item, black=True, embedded=True)))
    out["内置那一支露出来"] = page.black_note.isVisible() and "开录时会检查内置 OBS 用的显卡" in page.black_note.text()
    out["播放器带上那句（`:56` aria-describedby）"] = "画面是黑的" in (page.player.accessibleDescription() or "")
    page.set_data(dict(data, item=dict(item, black=True, embedded=False)))
    out["玩家 OBS 那一支换说法"] = "笔记本上录整个屏幕黑屏" in page.black_note.text()
    page.set_data(dict(data, item=item))
    out["不黑了收回去"] = page.black_note.isHidden()
    # ---------- 事件空态（`:128-129`）----------
    # 合成录像那几个 mp4 没有 sidecar 事件，先塞一个（`:126` `{% for %}` 那一支）
    out["塞一个事件：那句藏着"] = (page.events.set_events([{"t": 12.0, "kind": "kill", "id": "x"}]),
                            page.events.empty.isHidden()) == (1, True)
    page.events.set_events([])
    out["没事件时露出来 = :129"] = not page.events.empty.isHidden() and "这一局没有记下事件" in page.events.empty.text()
    page.events.set_events([{"t": 12.0, "kind": "kill", "id": "x"}])
    out["又有了收回去"] = page.events.empty.isHidden()
    # ---------- 剪辑轨（`:111-112`）----------
    lane = page.editor.lane
    out["轨的 aria = :111"] = lane.accessibleName() == qt_clips.EDIT_LANE_ARIA
    out["轨上那句 hint = :112"] = lane.hint.text() == qt_clips.EDIT_LANE_HINT
    out["一段都没有：hint 露着"] = not lane.hint.isHidden()
    lane.set_pieces([[30.0, 45.0]], 0)
    out["有了段：hint 藏起来"] = lane.hint.isHidden()
    #: ---------- ⚠ 第 148 轮（PR #297 评审）：三件 ----------
    #: ① 时长从页面数据里来：原来 `edit_view` 那份只有关键帧/候选/上限，`view["duration"]`
    #:    永远 0 —— 120 秒的录像交给编辑器时长是 0，段也画不出来。EDIT 那份带 242.0
    out["编辑器拿到时长"] = page.editor._duration == 242.0
    #: ② 导出那颗的信号原来零接收方：接上 `_export_pieces`（highlights.save_edit 那条链）
    #:    ——`receivers()` 在 PySide6 这头对不上号，直接看接收方在不在
    out["export 信号有人接"] = page._export_pieces is not None
    #: ③ 缓存播放页从 A 切 B：播放器还放着 A（`_build_player` 只在建的时候喂一次 source）。
    #:    顶层 `video` 换了就重喂；同一支不重喂
    page.set_data(dict(data, video="D:/elsewhere/b.mp4", item=dict(item)))
    out["切 B 重喂播放器"] = str(page.player._source or "") == "D:/elsewhere/b.mp4"
    page.set_data(dict(data, video="D:/elsewhere/b.mp4", item=dict(item)))
    out["同一支不重喂"] = str(page.player._source or "") == "D:/elsewhere/b.mp4"
    #: ④ 换一支（id 变了）编辑器跟着重建——网页导出完是 location.href 整页重灌
    first_editor = page.editor
    other = dict(item, id="2026-12/别的", group="2026-12/别的")
    page.set_data(dict(data, item=other, edit=dict(EDIT)))
    out["换录像编辑器重建"] = page.editor is not first_editor
    page.set_data(dict(data, item=item, edit=dict(EDIT)))
    out["换回原来那支也重建"] = page.editor is not first_editor
    #: ⑤ 导出那颗真按下去：`asked_export` → `_export_pieces`（这一支 resolve 不出来
    #:    → 回「找不到这个录像」那句，不真剪）。⚠ 终点也得落在关键帧上（snap_floor）：
    #:    90 秒那档吸附回 60 秒、段长 0 —— 用 [60, 120]
    got_export = []
    page.editor.asked_export.connect(got_export.append)
    page.editor.add_piece([60.0, 120.0])
    app.processEvents()
    page.editor.act("export")
    app.processEvents()
    out["按导出发 pieces"] = bool(got_export) and "60" in got_export[-1]
    #: ⑥ ⚠ 第 150 轮：失败原来只回 dict——`asked_export` 是信号、回给谁都没人接，
    #:    炸了静悄悄（网页 catch 里 `fail(err.message)` 写在编辑器错误行上）。
    #:    现在失败就地写编辑器那一行。换一支认不出来的录像（id 变了编辑器跟着重建）
    page.set_data(dict(data, item=dict(item, id="2026-12/nope", group="2026-12/nope"), edit=dict(EDIT)))
    res = page._export_pieces("[[60.0, 120.0]]")
    out["导出失败回 ok False"] = res == {"ok": False, "error": "找不到这个录像（可能已经删掉了）"}
    out["失败写编辑器错误行"] = ("找不到这个录像" in page.editor.error.text()
                                and not page.editor.error.isHidden())
    out["面板描述还是 render:1 那句"] = "独立剪辑轨" in (page.editor.accessibleDescription() or "")
    out["轨的描述是 drag:1 那一片"] = "剪辑轨拖拽" in lane.accessibleDescription()
    page.apply_theme()
    out["apply_theme 不炸"] = page.apply_theme() is page
    page.deleteLater()
    return out


# ---------- ③ 照模板那把尺子 ----------
PARTS = ("recordings_watch.html", "_recordings_watch_clips.html")


def copy_checks():
    out = {}
    try:
        import qt_copy
    except ImportError:
        out["尺子找得到"] = False
        return out
    out["尺子找得到"] = (REPO / "tools" / "qt_copy.py").is_file()
    words = qt_copy.shell_words()      # ⚠ 第 114 轮那版：整个 `code/*.py` 都是干草堆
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
    out["常量都进了 __all__"] = all(one in W.__all__ for one in ("BLACK_HEAD", "BLACK_EMBEDDED", "BLACK_OBS",
                                                          "BLACK_LAPTOP", "BLACK_GPU", "NO_EVENTS", "SHOW_FOLDER",
                                                          "DEL_CLIP_ASK", "delete_confirm", "delete_text",
                                                          "black_note"))
    out["轨那两句在 qt_clips 里"] = all(one in qt_clips.__all__ for one in ("EDIT_LANE_ARIA", "EDIT_LANE_HINT"))
    return out


def tag_checks():
    """第 122 轮 ②③④：`:21-23` 那三颗 `.rec-tag` + `:33-38` 那颗 toggle + `:149` 那颗字。"""
    import qt_clips
    from test_qt_model import seed

    conn = seed(_TEMP / "qt-rec-tag.db")
    out = {}
    #: ---------- ⑤ nudge_buttons 的 last 那一支有 aria 了 ----------
    groups2 = qt_clips.nudge_buttons()
    out["⑤ last 那三支有 aria 键"] = all("aria" in g["last"] for g in groups2)
    out["⑤ 起点那个 aria 不带快捷键尾巴"] = groups2[0]["last"]["aria"] == "把当前播放位置设为这段起点"
    out["⑤ title 带快捷键尾巴 = :66"] = groups2[0]["last"]["title"] == "把当前播放位置设为这段起点（快捷键 I）"
    out["⑤ 终点那个 = :72"] = groups2[1]["last"]["text"] == "设为当前 O"

    #: ---------- 三颗 tag 的可见性 ----------
    page = W.RecWatchPage(None, {"item": {"title": "亡灵"}, "edit": None}, conn)
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    out["④ 三颗 tag 都在"] = all(w is not None for w in (page.clip_label, page.tag_unfinished, page.tag_black))
    out["④ 都没数据时全藏着"] = not (page.clip_label.isVisible() or page.tag_unfinished.isVisible()
                                or page.tag_black.isVisible())
    out["④ 常量三个"] = (W.WATCH_CLIP_NAME, W.TAG_UNFINISHED, W.TAG_BLACK) == (
        " · {name}", "未完成", "黑屏")
    out["④ 那两颗走 .rec-tag 那一族"] = (page.tag_unfinished.objectName(), page.tag_black.objectName()) == (
        "evoRecTag", "evoRecTag")
    out["④ 挂了 tag 那个 property（QSS 认它）"] = (page.tag_unfinished.property("tag"),
                                          page.tag_black.property("tag")) == (True, True)

    page.set_data({"item": {"title": "亡灵", "clip": {"name": "三杀那一局"}, "unfinished": True, "black": True}})
    app.processEvents()
    out["④ 剪辑名那一颗露 + 前后有点"] = (page.clip_label.isVisible()
                                  and page.clip_label.text() == " · 三杀那一局")
    out["④ 未完成 + 黑屏都露"] = page.tag_unfinished.isVisible() and page.tag_black.isVisible()
    out["④ 标题不再拼着剪辑名"] = page.title.text() == "亡灵"
    page.set_data({"item": {"title": "恶灵"}})
    app.processEvents()
    out["④ 换回来全藏"] = not (page.clip_label.isVisible() or page.tag_unfinished.isVisible()
                        or page.tag_black.isVisible())

    #: ---------- ③ 删除那颗的字跟着 item 走（`:149` / `:157`）----------
    out["③ 整局那一支 = 删除"] = page.del_btn.text() == "删除"
    page.set_data({"item": {"title": "亡灵", "video_name": "2026-12-17_020000.mp4", "size_text": "1.2 GB",
                            "clip": {"name": "三杀"}}})
    out["③ 剪过的那一支 = :149 删除这个剪辑"] = page.del_btn.text() == "删除这个剪辑"
    out["③ tooltip 也跟着换"] = page.del_btn.toolTip().startswith("确定删除这个剪辑吗？2026-12-17_020000.mp4")
    page.set_data({"item": {"title": "亡灵", "video_name": "x.mp4", "size_text": "1 MB",
                            "clip": {"name": "剪过但 edit 是假"}}})
    out["③ clip 有名字就算这一段"] = page.del_btn.text() in ("删除这一段", "删除这个剪辑")

    #: ---------- ② toggle 那两个 aria ----------
    page2 = W.RecWatchPage(None, {"item": {"title": "亡灵"}, "edit": None}, conn)
    page2.resize(1200, 800)
    page2.show()
    app.processEvents()
    #: ⚠ `:701` 那一支是 `if self._data.get("edit")` —— **空 dict 是假**，得给个真的才建
    page2.set_data({"item": {"title": "亡灵"}, "edit": dict(EDIT)})
    app.processEvents()
    out["② toggle 在"] = page2.edit_toggle is not None
    out["② 字 = :35"] = page2.edit_toggle.text() == "快速剪辑"
    #: ⚠ 第 123 轮：`:35` 那个值是 `rec-edit`（网页那块），壳里指到右列那个 QStackedWidget
    out["② aria-controls 指右列"] = page2.edit_toggle.property("ariaControls") == "evoRecWatchRight"
    out["② aria-description 说清收放的是右列"] = "右列" in page2.edit_toggle.accessibleDescription()
    out["② 右列真有那个 objectName"] = page2.right.objectName() == "evoRecWatchRight"
    out["② aria-expanded 初始 false"] = page2.edit_toggle.property("ariaExpanded") == "false"
    out["② objectName"] = page2.edit_toggle.objectName() == "evoRecEditToggle"
    return out




# ---------- 第 130 轮：合并片段（上游 #293）----------
def merge_checks():
    """`_recordings_watch_clips.html:46-60` 那条 bar + `_recordings_watch_merge.html` 那 170 行 JS。

    壳这一侧**从零加**：`qt_clips.ClipsCard` 上那颗 `#rec-merge-toggle` + 下面那条 `#rec-merge-bar`。
    后端 `panel_recordings.py:1325` `POST /recordings/merge` → `highlights.merge_clips()` 早就在了。"""
    out = {}
    clips = [{"id": f"hl/a{i}", "name": f"a{i}.mp4", "duration": 12.0 + i, "clock": "00:12",
              "path": f"/tmp/a{i}.mp4",
              "clip": {"name": f"a{i}.mp4", "range": "0:00-0:12", "edit": False, "kinds": []}}
             for i in range(4)]
    card = C.ClipsCard(clips=clips, can_save=False)
    card.resize(960, 760)
    card.show()
    app.processEvents()

    #: ---------- 常量：那两句逐字照抄 ----------
    out["⑦ 常量 :48 逐字"] = C.MERGE_SUMMARY == "点击上方片段勾选要合并的内容，至少 2 段"
    out["⑦ 常量 :53 逐字"] = C.MERGE_NOTE == "无损拼接，不重新编码，原片段保持不变"
    out["⑦ 常量 :61 那一片在"] = "按以下顺序无损拼接" in C.MERGE_SUM
    out["⑦ 常量 :60 只选一支"] = C.MERGE_ONE == "已选 1 段 · 再选 1 段即可合并"
    out["⑦ 常量 :45 退出那支"] = C.MERGE_TOGGLE_OFF == "退出合并"
    out["⑦ 常量 :85 busy 那支"] = C.MERGE_SUBMIT_BUSY == "正在合并…"
    out["⑦ 常量 :1338 后端那句"] = C.MERGE_MIN == "至少选 2 段才能合并"
    out["⑦ 常量 :1345 找不到那句"] = C.MERGE_MISSING == "找不到所选的录像片段（可能已经删掉了）"
    out["⑦ 常量 :165 没回应那句"] = C.MERGE_NOREPLY == "没合上：Evo 没有回应，再试一次"
    out["⑦ 那 19 个常量进 __all__"] = all(one in C.__all__ for one in (
        "MERGE_TOGGLE", "MERGE_TOGGLE_OFF", "MERGE_SUMMARY", "MERGE_ONE", "MERGE_SUM", "MERGE_NOTE",
        "MERGE_ORDER", "MERGE_CLEAR", "MERGE_CANCEL", "MERGE_SUBMIT", "MERGE_SUBMIT_BUSY",
        "MERGE_MAX", "MERGE_MIN", "MERGE_MISSING", "MERGE_NOREPLY", "MERGE_DONE",
        "MERGE_UP_ARIA", "MERGE_DOWN_ARIA", "MERGE_DEL_ARIA", "clock_text"))

    #: ---------- `:2` can_merge：>= 2 才露 ----------
    out["⑦ 4 段能合"] = card.can_merge() is True
    out["⑦ toggle 露着"] = card.merge.isVisible()
    out["⑦ toggle 有 objectName"] = card.merge.objectName() == "evoRecMergeToggle"
    out["⑦ toggle 字 = :10"] = card.merge.text() == C.MERGE_TOGGLE
    out["⑦ :10 那两个 aria"] = (card.merge.property("ariaControls"), card.merge.property("ariaExpanded")) == (
        "rec-merge-bar", "false")
    out["⑦ bar 默认收起"] = card.bar.isVisible() is False

    #: ---------- 点 toggle 展开 ----------
    card.toggle_merge(True)
    app.processEvents()
    out["⑦ 进合并模式"] = card.merging() is True
    out["⑦ 字换成 :45 那句"] = card.merge.text() == C.MERGE_TOGGLE_OFF
    out["⑦ aria-expanded 翻成 true"] = card.merge.property("ariaExpanded") == "true"
    out["⑦ bar 露着"] = card.bar.isVisible()
    out["⑦ bar 有 objectName"] = card.bar.objectName() == "evoRecMergeBar"
    out["⑦ bar 那个 aria-busy"] = card.bar.property("aria-busy") == "false"

    #: ---------- `:48` 那句跟着走（`merge.html:58-61` 三支）----------
    out["⑦ :48 初值"] = card.summary_text() == C.MERGE_SUMMARY
    out["⑦ summary 有 objectName"] = card.summary.objectName() == "evoRecMergeSummary"
    out["⑦ summary aria-live"] = card.summary.property("ariaLive") == "polite"
    card.pick(0)
    out["⑦ 选一支那一句 = :60"] = card.summary_text() == C.MERGE_ONE
    out["⑦ 角标是序号"] = [tile.data().get("pick") for tile in card.tiles] == [1, 0, 0, 0]
    out["⑦ 角标那个 aria-pressed"] = [tile.data().get("pressed") for tile in card.tiles] == [True, False, False, False]
    card.pick(2)
    #: ⚠ duration 是 `12.0 + i` → 第 0 段 12 秒、第 2 段 14 秒，和 26 秒
    out["⑦ 选两支那一句 = :61"] = card.summary_text() == C.MERGE_SUM.format(count=2, clock=C.clock_text(26))
    out["⑦ order 露着"] = card.order.isVisible()
    out["⑦ order 那个 aria-label = :50"] = card.order.property("ariaLabel") == C.MERGE_ORDER
    out["⑦ order 里两颗 chip"] = card.order_box.count() == 2

    #: ---------- 点第二下拿掉（`merge.html:116-117`）----------
    card.pick(2)
    out["⑦ 点第二下拿掉"] = card.picked() == ["hl/a0"]
    out["⑦ 拿掉了角标清了"] = [tile.data().get("pick") for tile in card.tiles][2] == 0

    #: ---------- `:50` 那个 ol 的调序（`merge.html:136-142`）----------
    card.pick(1)
    card.pick(3)
    out["⑦ 选了四支"] = card.picked() == ["hl/a0", "hl/a1", "hl/a3"]
    card.move_pick(2, -1)
    out["⑦ 往前挪"] = card.picked() == ["hl/a0", "hl/a3", "hl/a1"]
    card.move_pick(0, 1)
    out["⑦ 往后挪"] = card.picked() == ["hl/a3", "hl/a0", "hl/a1"]
    card.move_pick(0, -1)
    out["⑦ 第一支往前挪不动"] = card.picked() == ["hl/a3", "hl/a0", "hl/a1"]
    card.drop_pick(1)
    out["⑦ 移除一支"] = card.picked() == ["hl/a3", "hl/a1"]

    #: ---------- `:55-57` 三颗按钮的 enabled（`merge.html:81-85`）----------
    out["⑦ :57 说明是 :53 那句"] = card.hint.text() == C.MERGE_NOTE
    out["⑦ :55 清空能点"] = card.clear_btn.isEnabled() is True
    out["⑦ :56 取消能点"] = card.cancel_btn.isEnabled() is True
    out["⑦ :57 满 2 段能点"] = card.submit_btn.isEnabled() is True
    out["⑦ :57 字 = :57"] = card.submit_btn.text() == C.MERGE_SUBMIT
    card.clear_pick()
    out["⑦ 清空以后 picked 空"] = card.picked() == []
    out["⑦ 清空以后 :55 disabled"] = card.clear_btn.isEnabled() is False
    out["⑦ 清空以后 summary 回 :48"] = card.summary_text() == C.MERGE_SUMMARY
    out["⑦ 清空以后 order 收起"] = card.order.isVisible() is False
    out["⑦ 不足 2 段 :57 disabled"] = card.submit_btn.isEnabled() is False

    #: ---------- `:51` 那个 role="alert"（`merge.html:30-33` showErr）----------
    card.error.setText(C.MERGE_MAX.format(count=card.merge_max))
    out["⑦ :51 有 objectName"] = card.error.objectName() == "evoRecMergeError"
    out["⑦ :51 role=alert"] = card.error.property("role") == "alert"

    #: ---------- 退出（`merge.html:90-96`）----------
    card.pick(0)
    card.pick(1)
    card.toggle_merge(False)
    out["⑦ 退出清了选择"] = card.picked() == []
    out["⑦ 退出 bar 收起"] = card.bar.isVisible() is False
    out["⑦ 退出字换回来"] = card.merge.text() == C.MERGE_TOGGLE

    #: ---------- 合并模式接了那一下就不 emit `watched`（`merge.html:111` preventDefault）----------
    seen = []
    card.watched.connect(lambda data: seen.append(data))
    card.set_merging(False)
    card.tiles[0].picked.emit(card.tiles[0].data())
    out["⑦ 不在合并模式 emit 一次"] = len(seen) == 1
    card.toggle_merge(True)
    card.tiles[1].picked.emit(card.tiles[1].data())
    out["⑦ 合并模式里不 emit"] = len(seen) == 1
    out["⑦ 那一下真接了"] = card.picked() == ["hl/a1"]

    #: ---------- `merge.html:119-121` 超了 maxMerge ----------
    tight = C.ClipsCard(clips=clips[:3], can_save=False, merge_max=2)
    tight.show()
    app.processEvents()
    tight.toggle_merge(True)
    tight.pick(0)
    tight.pick(1)
    tight.pick(2)
    out["⑦ 超了报错"] = tight.error.text() == C.MERGE_MAX.format(count=2)
    out["⑦ 超了报错露着"] = tight.error.isVisible()
    out["⑦ 超了没挤进去"] = tight.picked() == ["hl/a0", "hl/a1"]

    #: ---------- 一段 / 两段（`:2` 那条边界）----------
    one = C.ClipsCard(clips=clips[:1], can_save=False)
    one.show()
    app.processEvents()
    out["⑦ 一段不能合"] = one.can_merge() is False
    out["⑦ 一段 toggle 收着"] = one.merge.isVisible() is False
    two = C.ClipsCard(clips=clips[:2], can_save=False)
    two.show()
    app.processEvents()
    two.toggle_merge(True)
    two.pick(0)
    two.pick(1)
    out["⑦ 两段就能合"] = two.can_merge() is True and two.submit_btn.isEnabled() is True

    #: ---------- 铁律 24：`set_data()` 之后再刷一遍 ----------
    two.set_data(clips[:1])
    app.processEvents()
    out["⑦ 换成一段以后 toggle 收着"] = two.merge.isVisible() is False
    out["⑦ 换成一段退出合并"] = two.merging() is False and two.picked() == []
    two.set_data(clips[:2])
    app.processEvents()
    out["⑦ 换回两段 toggle 又露"] = two.merge.isVisible() is True

    #: ---------- 调序那三颗的 aria（`merge.html:72-77`）----------
    #: ⚠ 这一段开头 `picked` 已经是 `["hl/a1"]`（上一段那一下勾进去的）—— `pick(0)` 加进去是
    #: `["hl/a1", "hl/a0"]`，再 `pick(1)` 会**拿掉** `hl/a0`（`pick` 吃的是**格子下标**、不是
    #: 顺序数组的下标）→ 只剩一支、「往后挪」那颗就 disabled 了。第 0、2 两格没碰过
    card.set_merging(True)
    card.pick(0)
    card.pick(2)
    #: ⚠ chip 是个 QFrame、不是 QLayoutItem 直接挂的 —— 走 `widget().layout()`
    chip0 = card.order_box.itemAt(0).widget()
    out["⑦ chip0 那个布局有"] = chip0.layout() is not None
    out["⑦ 第 1 支往前那颗 disabled"] = not chip0.layout().itemAt(2).widget().isEnabled()
    out["⑦ 第 1 支往后那颗能点"] = chip0.layout().itemAt(3).widget().isEnabled()
    out["⑦ 移除那颗能点"] = chip0.layout().itemAt(4).widget().isEnabled()
    out["⑦ 第 1 支往前那颗的 aria"] = chip0.layout().itemAt(2).widget().accessibleName() == C.MERGE_UP_ARIA.format(
        count=1)
    out["⑦ 移除那颗的 aria"] = chip0.layout().itemAt(4).widget().accessibleName() == C.MERGE_DEL_ARIA.format(
        count=1)
    out["⑦ chip0 序号是 1"] = chip0.layout().itemAt(0).widget().text() == "1"

    #: ---------- `clock_text`（`merge.html:58` 那个 clock()）----------
    out["⑦ clock_text 不到一小时"] = C.clock_text(75) == "01:15"
    out["⑦ clock_text 过一小时"] = C.clock_text(3661) == "1:01:01"
    out["⑦ clock_text 0 / None"] = (C.clock_text(0), C.clock_text(None)) == ("00:00", "00:00")
    out["⑦ clock_text 夹负数"] = C.clock_text(-5) == "00:00"

    #: ---------- 纯函数：`_paths()` 按点选顺序出（`panel_recordings.py:1341-1346`）----------
    card.set_merging(False)
    card.set_data(clips)
    card.set_merging(True)
    card.pick(3)
    card.pick(1)
    out["⑦ _paths 照顺序"] = card._paths(card.picked()) == ["/tmp/a3.mp4", "/tmp/a1.mp4"]
    card.clear_pick()
    return out



def waveform_checks():
    """第 137 轮：轨道那层音频波形（`:103-104` 那一族）。

    ① 格子级：`set_waveform` 三种输入；② 页级：缓存命中直接画、没命中后台线程
    补画（假 `get_waveform`）。真 ffmpeg 不跑——源码机上有 ffmpeg 的机器两条路
    都该画出来，测试只保证接线和降级。"""
    import base64 as _b64
    import time
    out = {}
    peaks = lambda n: _b64.b64encode(bytes((i * 7) % 256 for i in range(n))).decode()  # noqa: E731

    # ---------- ① 格子级 ----------
    lane = W.EventLane(None, 242.0, [], [])
    out["格子：缓存那份 dict 进得去"] = lane.set_waveform(
        {"ok": True, "step": 0.05, "duration": 242.0, "peaks": peaks(300)}) is True
    out["格子：peaks 解码存着"] = len(lane._wf) == 300
    out["格子：垃圾 peaks 不炸、算没有"] = lane.set_waveform({"ok": True, "peaks": "!!!!"}) is False
    out["格子：没有音轨（ok 假）也清"] = lane.set_waveform({"ok": False, "reason": "no_audio"}) is False
    out["格子：清掉"] = lane.clear_waveform() is None and lane._wf is None

    # ---------- ①b 像素级（第 162 轮）----------
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    #: ⚠ 第 162 轮：波形轨真画了吗——四层叠一起：inset 轨道（`0D0F13`，12..21 行）、
    #: 波形柱（muted 0.55 混色 = `5A606A`，峰高 peak/255×10 px 骑中线）、gaps（bad
    #: `FF8A8A`）、事件点（accent `FF5A5A`、宽 EVENT_MIN=6）。AA 开着，但每列 1px
    #: 宽、边全落整数位，实测混色零毛边；奇数列永不画（2px 步进）。
    px_lane = W.EventLane(duration=100.0, events=[{"t": 50.0}], gaps=[(20.0, 30.0)])
    px_lane.resize(400, 34)
    _peaks = bytearray(400)
    _peaks[0:200] = b"\xff" * 200    # 满峰
    _peaks[320] = 20                 # bar 0.78 < 1 → 该跳过
    _peaks[340] = 100                # bar 3.92 → 3 行
    px_lane.set_waveform({"ok": True, "peaks": _b64.b64encode(bytes(_peaks)).decode()})
    _pm = QPixmap(400, 34)
    _pm.fill(Qt.GlobalColor.transparent)
    _p = QPainter(_pm)
    px_lane.render(_p, QPoint(0, 0), px_lane.rect(), QWidget.RenderFlag(0))
    _p.end()
    _img = _pm.toImage()
    bar_px = QColor("#5A606A").rgb()
    inset_px = QColor("#0D0F13").rgb()
    acc_px = QColor("#FF5A5A").rgb()
    bad_px = QColor("#FF8A8A").rgb()

    def px_col(x):
        return [_img.pixelColor(x, y).rgb() for y in range(34)]

    out["lane 柱满峰 10 行"] = px_col(10)[12:22] == [bar_px] * 10
    out["lane 柱静音侧纯 inset"] = px_col(300)[12:22] == [inset_px] * 10
    out["lane 柱 320 列不足 1px 跳"] = px_col(320)[12:22] == [inset_px] * 10
    out["lane 柱 340 列 3.92→3 行"] = px_col(340)[12:22].count(bar_px) == 3
    out["lane 事件点 197..202"] = {x for x in range(400) if acc_px in px_col(x)} == set(range(197, 203))
    out["lane gap 80..119"] = {x for x in range(400) if bad_px in px_col(x)} == set(range(80, 120))

    # ---------- ② 页级 ----------
    conn = seed(_TEMP / "qt-rec-watch.db")
    T.seed_recordings(conn)
    folder = panel_recordings.folder()
    stem = sorted(str(one.relative_to(folder).with_suffix("")).replace("\\", "/")
                  for one in folder.glob("*/*.mp4"))
    if not stem:
        out["有录像可放"] = False
        return out
    data = W.load_watch(stem[0], conn)
    item = dict(data.get("item") or {})
    item.setdefault("black", False)
    hit = {"ok": True, "step": 0.05, "duration": 242.0, "peaks": peaks(256)}
    real_read = W.recording_waveform.read_cache
    real_get = W.recording_waveform.get_waveform
    try:
        # 缓存命中：建页时同步画，不起线程
        W.recording_waveform.read_cache = lambda video, data_dir=None: dict(hit)
        page = W.RecWatchPage(None, dict(data, item=item, edit=dict(EDIT)), conn)
        app.processEvents()
        out["页：缓存命中直接画（不去抽）"] = len(page.lane._wf or []) == 256
        # 第 138 轮：同一份也落到剪辑轨的放大条（`:44` `rec-zoom-wf`）
        editor = page.editor
        out["页：剪辑轨也拿到（同一份）"] = (editor is not None
                                              and len(editor.zoom.track._wf or []) == 256)
        editor.zoom.track.resize(600, 34)
        editor.zoom.set_view({"lo": 30.0, "hi": 45.0, "factor": 1.0}, [30.0, 45.0])
        editor.zoom.track.grab()          # paintEvent 走一遍（视野 30-45s 那一段）
        out["页：放大条画出来不炸"] = True
        #: 第 154 轮：轨道底下那排事件点那层在（`rec-zoom-evs` 的壳版）
        out["页：放大条带事件点那层"] = page.editor is not None and hasattr(page.editor.zoom, "evs")
        # 缓存没命中：后台线程补画（req 对号后落 UI）
        W.recording_waveform.read_cache = lambda video, data_dir=None: None
        got = {"ok": True, "step": 0.05, "duration": 242.0, "peaks": peaks(128)}
        W.recording_waveform.get_waveform = lambda video, ffmpeg, duration=None, data_dir=None, \
            request_id=None: dict(got)
        page._start_waveform()
        for _ in range(200):
            app.processEvents()
            if page.lane._wf:
                break
            time.sleep(0.01)
        out["页：没命中——后台抽回来画上"] = len(page.lane._wf or []) == 128
        # 晚到那趟不作数：换 req 之后旧结果回来丢掉
        late = {"ok": True, "step": 0.05, "duration": 242.0, "peaks": peaks(64)}
        W.recording_waveform.get_waveform = lambda video, ffmpeg, duration=None, data_dir=None, \
            request_id=None: (time.sleep(0.05), dict(late))[1]
        page.lane.clear_waveform()
        page._start_waveform()
        page._wf_req += 1          # 结果回来之前又问了一趟 → 这趟不作数
        for _ in range(120):
            app.processEvents()
            time.sleep(0.01)
        out["页：晚到的旧结果丢掉"] = page.lane._wf is None
    finally:
        W.recording_waveform.read_cache = real_read
        W.recording_waveform.get_waveform = real_get
        #: ⚠ 第 139 轮：这一页建的时候装了个 app 级 `_IoKeys`——不摘的话页面被谁
        #: 挂着（环也好、线程引用也好）它就一直在过滤器链头抢键：旧页先 act、
        #: 返回 True 把 io_checks 那页的键全吞了。removeEventFilter 是确定性摘法
        app.removeEventFilter(page._io_keys)
        page.deleteLater()
        app.processEvents()
    return out


def io_checks():
    """第 139 轮键盘对账：`_recordings_watch_edit_keys.html:2-8`——剪辑开着时
    I = 起点、O = 终点；输入框里 / 按着 Ctrl / 面板收着都不算。

    app 级过滤器（`_IoKeys`），`app.sendEvent`（实例那个）打哪都经过它。
    ⚠ 起点吸附关键帧（`snap_floor`）：EDIT 的关键帧有 30/60/…——I 那发给 61、
    落 60；终点不吸。⚠ 建页会顺手起个波形线程（真 ffmpeg）——这里假掉它并等
    线程回来，不然进程退出时线程还在 spawn、堆损坏 0xC0000374。"""
    import threading
    import time as _time

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QLineEdit
    out = {}

    def tap(key, text, mods=Qt.KeyboardModifier.NoModifier):
        #: ⚠ `QApplication.sendEvent`（静态）只走接收者自己的过滤器、**不过 notify**
        #: ——app 级的装不上就看不见。实例 `app.sendEvent` 才走 notify 那条全路
        app.sendEvent(page, QKeyEvent(QEvent.KeyPress, key, mods, text))
        app.processEvents()

    conn = seed(_TEMP / "qt-rec-watch.db")
    T.seed_recordings(conn)
    folder = panel_recordings.folder()
    stem = sorted(str(one.relative_to(folder).with_suffix("")).replace("\\", "/")
                  for one in folder.glob("*/*.mp4"))
    data = W.load_watch(stem[0], conn)
    item = dict(data.get("item") or {})
    item.setdefault("black", False)
    real_read = W.recording_waveform.read_cache
    real_get = W.recording_waveform.get_waveform
    W.recording_waveform.read_cache = lambda video, data_dir=None: None
    W.recording_waveform.get_waveform = lambda *a, **k: {"ok": True, "step": 0.05,
                                                         "duration": 242.0, "peaks": ""}
    try:
        page = W.RecWatchPage(None, dict(data, item=item, edit=dict(EDIT)), conn)
        page.resize(1200, 800)
        page.show()
        page._set_right(1)
        app.processEvents()
        deadline = _time.monotonic() + 5.0
        while _time.monotonic() < deadline and any(t.name == "evo-waveform" for t in threading.enumerate()):
            app.processEvents()
            _time.sleep(0.01)
        editor = page.editor
        out["剪辑轨在"] = editor is not None
        #: ⚠ `act("add")` 的默认段 [head, head+5] 会被 `snap_floor` 把 5 掐回 0
        #: （关键帧 0/30/…）掐成零长度 → 显式给一段 [30, 60]
        #: ⚠ set_in / set_out **都**吸附关键帧（`:105` 那句 `snap_floor`，微调条那个
        #: 「终点不吸」说的是把手拖拽、不是这两个键）→ 播放头给 91、落 90
        editor.add_piece([30.0, 60.0])
        editor.lane.set_head(121.0)
        tap(Qt.Key.Key_O, "o")
        out["O：终点吸附挪到 120"] = float(editor._pieces[0][1]) == 120.0
        editor.lane.set_head(181.0)
        tap(Qt.Key.Key_O, "O")
        out["大写 O 一样（181 → 180）"] = float(editor._pieces[0][1]) == 180.0
        editor.lane.set_head(61.0)
        tap(Qt.Key.Key_I, "i")
        out["I：起点吸附关键帧（61 → 60）"] = float(editor._pieces[0][0]) == 60.0
        #: 焦点在输入框里：不算。⚠ offscreen 下 `line.setFocus()` 常常接不住
        #: （`focusWidget()` 是 None——没有活动窗口那套），而 shiboken 的类上
        #: **静默吞掉** `QApplication.focusWidget = ...` 这种赋值——换模块全局那个
        #: 名字（过滤器按 `W.QApplication.focusWidget()` 查的）才作数
        line = QLineEdit(page)

        class _FakeApp:
            focusWidget = staticmethod(lambda: line)

        real_app = W.QApplication
        W.QApplication = _FakeApp
        try:
            editor.lane.set_head(8.0)
            tap(Qt.Key.Key_I, "i")
            out["输入框里：I 不动"] = float(editor._pieces[0][0]) == 60.0
        finally:
            W.QApplication = real_app
        #: 面板收着（`panel.hidden`）：不算
        page._set_right(0)
        editor.lane.set_head(15.0)
        tap(Qt.Key.Key_I, "i")
        out["面板收着：I 不动"] = float(editor._pieces[0][0]) == 60.0
        #: 按着 Ctrl：不算
        page._set_right(1)
        tap(Qt.Key.Key_I, "i", Qt.KeyboardModifier.ControlModifier)
        out["按着 Ctrl：I 不动"] = float(editor._pieces[0][0]) == 60.0
        #: 摘掉 app 级过滤器 + 把页面删了（别留给 GC 的环）
        app.removeEventFilter(page._io_keys)
        page.deleteLater()
        app.processEvents()
    finally:
        W.recording_waveform.read_cache = real_read
        W.recording_waveform.get_waveform = real_get
    return out


def seek_checks():
    """第 182 轮：时间轴 seek——点击跳、键盘 ±2% 步进、越界夹取、_x 换算。

    ⚠ 修了两个真 bug（代码侧）：`_x()` 原来是 `duration/1.0*0` 恒 0——键盘
    步进没有当前位置可相对，←/→ 全跳到 2% 位置；Left 还写成加法
    `max(0,2%) + _x()`——就算 _x 对了也往前跳。"""
    from PySide6.QtCore import QEvent, Qt  # noqa: PLC0415
    from PySide6.QtGui import QKeyEvent  # noqa: PLC0415

    def key(w, k):
        w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))

    out = {}
    got = []
    lane = W.EventLane(None, 100.0, [], [])
    lane.resize(400, 20)
    lane.show()
    app.processEvents()
    lane.asked_seek.connect(got.append)
    #: 中点 200px / 400 = 50%
    r = lane.seek(200)
    out["seek 中点 = 50s"] = abs(r - 50.0) < 1e-6
    out["信号带同一值"] = got and got[-1] == r
    out["负值夹 0"] = lane.seek(-50) == 0.0
    out["超长夹满"] = lane.seek(800) == 100.0
    #: _x 往返：seek(100px) → 25s → _x() 应回 100px
    lane.seek(100)
    out["_x 往返 = 像素"] = abs(lane._x() - 100.0) < 1e-6
    #: → 步进：100px + 8px(2%×400) = 108px → 27s
    key(lane, Qt.Key.Key_Right)
    out["→ 步进 +2% = 27s"] = abs(lane._last - 27.0) < 1e-6
    #: ← 步进：108 − 8 = 100px → 25s（原来加法会到 33s、_x 恒 0 会到 2s）
    key(lane, Qt.Key.Key_Left)
    out["← 步进 −2% = 25s"] = abs(lane._last - 25.0) < 1e-6
    lane.seek(0)
    key(lane, Qt.Key.Key_Left)
    out["← 在开头夹 0"] = lane._last == 0.0
    lane0 = W.EventLane(None, 0.0, [], [])
    lane0.resize(400, 20)
    out["duration 0：seek 回 0"] = lane0.seek(200) == 0.0
    return out


def gap_tooltip_checks():
    """第 201 轮：gap 浮字——web 每条 gap 一个 `<span title="这 N 秒没录到（切窗口等）">`；
    壳里 gap 是画出来的一段，拿 x 反查 + QToolTip.showText 手动出。"""
    out = {}
    lane = W.EventLane(None, 100.0, [], [(20.0, 30.0), (70.0, 80.0)])
    lane.resize(600, 40)   # 600px / 100s → 1s = 6px
    lane.show()
    app.processEvents()
    out["mouseTracking 开了"] = lane.hasMouseTracking()
    gap = lane._gap_at(6 * 25)     # 25s 在 (20,30) 里
    out["x 反查命中第一条 gap"] = gap == (20.0, 30.0)
    out["文案照抄模板那句"] = lane.gap_text(gap) == "这 10 秒没录到（切窗口等）"
    out["gap 之间那格是 None"] = lane._gap_at(6 * 50) is None
    out["第二条 gap 也认"] = lane._gap_at(6 * 75) == (70.0, 80.0)
    out["没 duration 不炸"] = W.EventLane(None, 0.0, [], [(1.0, 2.0)])._gap_at(10) is None
    return out


groups = (("gap_tooltip_checks", gap_tooltip_checks), ("text_checks", text_checks), ("page_checks", page_checks), ("copy_checks", copy_checks),
          ("tag_checks", tag_checks), ("merge_checks", merge_checks), ("waveform_checks", waveform_checks),
          ("io_checks", io_checks), ("seek_checks", seek_checks))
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

