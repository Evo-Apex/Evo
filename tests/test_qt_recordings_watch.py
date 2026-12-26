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
        "笔记本上录整个屏幕黑屏，多半是 OBS 跑在了没接屏幕的显卡上里把 OBS 设成「节能」再试。")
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
                                                          "BLACK_LAPTOP", "NO_EVENTS", "SHOW_FOLDER", "DEL_CLIP_ASK",
                                                          "delete_confirm", "delete_text", "black_note"))
    out["轨那两句在 qt_clips 里"] = all(one in qt_clips.__all__ for one in ("EDIT_LANE_ARIA", "EDIT_LANE_HINT"))
    return out


def tag_checks():
    """第 122 轮 ②③④：`:21-23` 那三颗 `.rec-tag` + `:33-38` 那颗 toggle + `:149` 那颗字。"""
    import qt_clips
    from test_qt_model import seed

    folder = pathlib.Path(os.environ["EVO_DATA_DIR"]) / "recordings"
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


groups = (("text_checks", text_checks), ("page_checks", page_checks), ("copy_checks", copy_checks),
          ("tag_checks", tag_checks))
good = total = 0
for name, func in groups:
    print(f"[{name}]")
    out = func()
    good += sum(1 for value in out.values() if value)
    total += len(out)
    report(out)
print(f"{good} / {total} 通过")
sys.exit(0 if good == total else 1)
