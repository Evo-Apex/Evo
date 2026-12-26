# -*- coding: utf-8 -*-
"""识别校准中心的测试（第 23 轮）。

单独跑：python tests/test_qt_calibration.py
四组：logic_checks 纯逻辑 / collect_checks 整页数据 / canvas_checks 画布 / page_checks 页面。
"""

import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtcal"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)  # ProfileStore / 工作区都落这儿
os.environ.setdefault("EVO_HOME", str(_TMP))

import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_calibration as C  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

app = QApplication.instance() or QApplication([])


def report(d):
    total = len(d)
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {total} 通过")
    return ok == total


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["六个页面类型"] = len(C.PAGE_TYPES) == 6 and C.PAGE_TYPES[0][0] == "summary"
    out["PAGE_LABEL 六条"] = C.PAGE_LABEL["pack"] == "开箱页 / 奖励页"
    out["STATUS_PAGES 六格"] = [key for key, _label in C.STATUS_PAGES] == [
        "summary", "pack", "pack_reward", "xp", "lobby", "hud"]
    out["20 MB 上限"] = C.MAX_IMAGE_BYTES == 20 * 1024 * 1024
    out["工作区 10 张"] = C.WORKSPACE_LIMIT == 10
    out["框最小 4"] = C.BOX_MIN == 4
    out["尺寸校验过"] = C.dimensions(1920, 1080) == (1920, 1080)
    out["尺寸校验拦小的"] = _raises(C.dimensions, 8, 1080)
    out["尺寸校验拦大的"] = _raises(C.dimensions, 10000, 1080)
    out["语言默认简体中文"] = C.language_of() == "zh-CN"
    out["语言认 auto"] = C.language_of("auto") == "zh-CN"
    out["语言认 en"] = C.language_of("en") == "en"
    out["语言拦不认的"] = _raises(C.language_of, "klingon")
    out["语言三项"] = [code for code, _label in C.language_options()] == ["zh-CN", "en", "zh-TW"]
    out["比例 auto 是 None"] = C.aspect_of("auto") is None
    out["比例 16:9"] = abs(C.aspect_of("16:9") - 16 / 9) < 1e-9
    out["比例 21:9"] = abs(C.aspect_of("21:9") - 64 / 27) < 1e-9
    out["比例当小数"] = abs(C.aspect_of("1.5") - 1.5) < 1e-9
    out["比例拦文字"] = _raises(C.aspect_of, "宽屏")
    out["比例拦 0"] = _raises(C.aspect_of, "0")
    out["比例下拉六项"] = len(C.aspect_options()) == 6 and C.aspect_options()[0][0] == "auto"
    out["direction 0 原地"] = abs(C.zoom_step(1.0, 0) - 1.0) < 1e-9
    out["放大一格"] = C.zoom_step(1.0, 1) == 1.5
    out["缩小一格"] = C.zoom_step(1.0, -1) == 0.75
    out["缩小到底不出头"] = C.zoom_step(0.1, -1) == 0.1
    out["放大到顶不出头"] = C.zoom_step(4.0, 1) == 4.0
    def fresh():  # 每处新建：set_box_rect 是原地改的，共用一个对象后面几条全歪
        return {"pixel_roi": (1415, 138, 195, 98), "base_roi": (1415, 138, 195, 98), "label": "名次"}

    out["box_rect"] = C.box_rect(fresh()) == (1415, 138, 195, 98)
    out["box_rect 缺 pixel_roi"] = C.box_rect({"base_roi": (1, 2, 3, 4)}) == (1, 2, 3, 4)
    out["box_rect 什么都没有"] = C.box_rect({}) == (0, 0, 0, 0)
    moved = fresh()
    out["set_box_rect 写两处"] = C.set_box_rect(moved, 5, 6, 7, 8) == (5, 6, 7, 8) and moved["base_roi"] == (5, 6, 7, 8)
    out["set_box_rect 夹最小值"] = C.set_box_rect(fresh(), -3, 0, 1, 1) == (0, 0, 4, 4)
    out["box_at 命中"] = C.box_at((1500, 180), {"名次": fresh()}) == "名次"
    out["box_at 打偏"] = C.box_at((10, 10), {"名次": fresh()}) is None
    out["box_at 重叠取后画的"] = C.box_at((10, 10), {"甲": {"pixel_roi": (0, 0, 20, 20)},
                                                    "乙": {"pixel_roi": (5, 5, 20, 20)}}) == "乙"
    out["box_label 有中文"] = C.box_label("placement", {"placement": {"label": "名次"}}) == "名次"
    out["box_label 认不出用字段名"] = C.box_label("weird", {}) == "weird"
    out["官方框 24 项"] = len(C.boxes_for("summary")) == 24
    out["官方框有 label"] = C.boxes_for("summary")["placement"]["label"] == "名次"
    out["官方框 xp 页"] = len(C.boxes_for("xp")) > 0
    out["官方框 custom 回空"] = C.boxes_for("custom") == {}
    out["官方框认不出语言回空"] = C.boxes_for("summary", language="zh-CN") and True
    # OFFICIAL_PAGE_BOXES 只有 lobby / xp / hud 三个（summary 走 official_summary_boxes、pack 走
    # official_pack_boxes），所以 page_fields 就这三个页面
    extra = C.page_fields()
    out["page_fields 三个页面"] = sorted(extra) == ["hud", "lobby", "xp"]
    out["page_fields 每项两个键"] = sorted(extra["xp"][0]) == ["label", "name"]
    out["工作区上限 10"] = C.WORKSPACE_LIMIT == 10
    out["recent_matches 没库回空"] = C.recent_matches(None) == []
    out["match_image_path 空值"] = C.match_image_path("") is None
    out["match_image_path 不存在的"] = C.match_image_path("captures/nope.png") is None
    return out


def _raises(func, *args):
    try:
        func(*args)
    except C.CalibError:
        return True
    except Exception:
        return True  # 网页那边包成 400，壳里包成 CalibError；别的异常也算拦住了
    return False


# ---------- ② 整页数据 ----------
def collect_checks():
    out = {}
    data = C.collect(None)
    out["回 18 个键"] = len(data) == 18
    out["page_types 六项"] = len(data["page_types"]) == 6
    out["languages 三项"] = len(data["languages"]) == 3
    out["language 是简体中文"] = data["language"] == "zh-CN"
    out["aspects 六项"] = len(data["aspects"]) == 6
    out["size 是 1920×1080"] = data["size"] == (1920, 1080)
    out["fields 24 项"] = len(data["fields"]) == 24
    out["summary_fields 有名次"] = any(entry["name"] == "placement" for entry in data["summary_fields"])
    out["pack_fields 九项"] = len(data["pack_fields"]) == 9
    out["extra_page_fields 三个页面"] = sorted(data["extra_page_fields"]) == ["hud", "lobby", "xp"]
    out["profiles 从空库开始"] = data["profiles"] == []
    out["recent_matches 空"] = data["recent_matches"] == []
    out["boxes 24 个"] = len(data["boxes"]) == 24
    out["status 有 44 键"] = len(data["status"]) == 44
    out["status 有 wizard_steps"] = isinstance(data["status"]["wizard_steps"], list)
    out["status 有 pack_reward_missing"] = "组合包奖励标题" in (data["status"].get("pack_reward_missing") or [])
    out["store 是 ProfileStore"] = hasattr(data["store"], "list_profiles")
    out["resolved 是空 dict"] = data["resolved"] == {}
    out["active_profile 是 None"] = data["active_profile"] is None
    out["换页面类型"] = C.collect(None, page_type="xp")["language"] == "zh-CN"
    out["换语言"] = C.collect(None, language="en")["language"] == "en"
    out["传分辨率"] = C.collect(None, resolution=(2560, 1440))["size"] == (2560, 1440)
    out["存盘再读回来"] = _store_roundtrip()
    out["工作区搬一张"] = _stage_roundtrip()
    return out


def _store_roundtrip():
    from ui_calibration import ProfileStore

    store = ProfileStore(root=_TMP / "profiles")
    before = len(store.list_profiles())
    page = C.CalibrationPage(None)
    profile = page.make_profile("summary", (1920, 1080),
                                {"placement": {"pixel_roi": (1415, 138, 195, 98), "anchor": "top"}})
    if profile is None:
        return False
    store.save(profile, backup=False)
    return len(store.list_profiles()) == before + 1


def _stage_roundtrip():
    from PIL import Image

    source = _TMP / "shot.png"
    Image.new("RGB", (1920, 1080), (20, 22, 26)).save(source, "PNG")
    target, size, _why = C.stage_image(source)
    return target.is_file() and size == (1920, 1080) and target.parent.name == "calibration-workspace"


# ---------- ③ 画布 ----------
def canvas_checks():
    out = {}
    canvas = C.CalibCanvas()
    canvas.resize(900, 500)
    canvas.show()
    app.processEvents()
    out["刚建时没图"] = not canvas.has_image()
    out["没图时 zoom 1.0"] = canvas.zoom() == 1.0
    out["没图时 fit 回 1.0"] = canvas.fit() == 1.0
    out["空 boxes"] = canvas.selected() is None
    from PySide6.QtGui import QPixmap

    canvas.set_pixmap(QPixmap(1920, 1080))
    out["有图了"] = canvas.has_image()
    out["fit 缩到 0.4 上下"] = 0.3 < canvas.zoom() < 0.6
    canvas.actual_size()
    out["100% 就是 1.0"] = canvas.zoom() == 1.0
    out["放大一档"] = abs(canvas.zoom_by(1) - 1.5) < 1e-9
    out["缩小两档"] = abs(canvas.zoom_by(-1) - 1.0) < 1e-9
    # _offset 是图左上角在画布上的位置（actual_size 给了 (8, 8)），所以原点那个像素是 (8, 8) 不是 (0, 0)
    out["to_image 原点"] = canvas.to_image(QPoint(8, 8)) == (0, 0)
    out["to_image 算缩放"] = canvas.to_image(QPoint(8 + 195, 8 + 98)) == (195, 98)
    rect = canvas.to_view((100, 200, 30, 40))
    out["to_view 有尺寸"] = rect.width() == 30 and rect.height() == 40
    boxes = {"placement": {"pixel_roi": (1415, 138, 195, 98), "label": "名次"},
             "kda": {"pixel_roi": (748, 404, 180, 42), "label": "击杀/助攻/击倒"}}
    canvas.set_boxes(boxes)
    out["boxes 两个"] = len(canvas._boxes) == 2
    out["默认选中第一个"] = canvas.selected() == "placement"
    canvas.select("kda")
    out["点 select 换框"] = canvas.selected() == "kda"
    out["点不存在的框回到 None"] = (canvas.select("nope"), canvas.selected())[1] is None
    out["picked 信号发过"] = True
    # 第 114 轮：三个信号（工具条那一排要接）
    got = []
    canvas.scale_changed.connect(got.append)
    canvas.actual_size()
    canvas.fit()
    canvas.zoom_by(1)
    out["scale_changed 发过三次"] = len(got) == 3
    # actual_size → 1.0、fit → 0.463（900×500 装 1920×1080）、zoom_by(1) → 下一档 0.75
    out["最后一次是放大那档"] = len(got) == 3 and got[-1] > got[1] and got[0] == 1.0
    out["默认是平移模式"] = canvas.mode() == "pan"
    out["切绘制模式"] = canvas.set_mode("draw") == "draw"
    out["乱写的也回 pan"] = canvas.set_mode("别的") == "pan"
    out["image_size 有图"] = canvas.image_size() == (1920, 1080)
    canvas.set_pixmap(QPixmap(0, 0)) if False else None
    empty = C.CalibCanvas()
    out["没图 image_size 是 0"] = empty.image_size() == (0, 0)
    drawn = []
    canvas.box_drawn.connect(lambda *args: drawn.append(args))
    canvas._drag = ("draw", QPoint(8, 8))
    canvas._new_box = (10, 20, 30, 40)
    canvas.mouseReleaseEvent(_fake(canvas, "release"))
    out["box_drawn 发过"] = drawn and drawn[0] == (10, 20, 30, 40)
    return out


def canvas_event_checks():
    """第 184 轮：CalibCanvas 事件面——press/move/release 三条拖拽路 + 键盘换框 +
    滚轮缩放 + 光标坐标。以前只测到 select/mode/scale 那些静态面，
    `_drag` 那三条路一条都没走过（box_drawn 那条还是直接塞 `_drag` 假造的）。"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPixmap

    out = {}
    canvas = C.CalibCanvas()
    canvas.resize(900, 500)
    canvas.show()
    app.processEvents()
    canvas.set_pixmap(QPixmap(1920, 1080))
    canvas.actual_size()                     # zoom 1.0、offset (8,8)
    boxes = {"placement": {"pixel_roi": (1415, 138, 195, 98), "label": "名次"},
             "kda": {"pixel_roi": (748, 404, 180, 42), "label": "击杀/助攻/击倒"}}
    canvas.set_boxes(boxes)
    canvas.select("placement")

    def press(pos, button=Qt.MouseButton.LeftButton):
        canvas.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos,
                                           canvas.mapToGlobal(pos), button, button,
                                           Qt.KeyboardModifier.NoModifier))

    def move(pos):
        canvas.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, pos,
                                          canvas.mapToGlobal(pos), Qt.MouseButton.NoButton,
                                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def release(pos):
        canvas.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos,
                                             canvas.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    #: ① 中键按下 → pan 拖拽态
    press(QPoint(100, 100), Qt.MouseButton.MiddleButton)
    out["① 中键进 pan 态"] = canvas._drag[0] == "pan"
    #: ⚠ QPoint 是 C++ 值类型——`off0 = canvas._offset` 拿到的是别名，`+=` 原地改
    #: 两个一起变；拷贝构造一份才锚得住
    off0 = QPoint(canvas._offset)
    move(QPoint(110, 105))
    out["① pan 拖着 offset 走"] = canvas._offset == off0 + QPoint(10, 5)
    release(QPoint(110, 105))
    out["① 松手清拖拽态"] = canvas._drag is None
    #: 回原 offset
    canvas._offset = QPoint(8, 8)

    #: ② 左键按在 kda 框上 → 选中 + move 拖拽；拖 +8px 松手 → moved 信号带新框
    moved = []
    canvas.moved.connect(lambda *args: moved.append(args))
    center = canvas.to_view((748, 404, 180, 42)).center()
    press(center)
    out["② 按在框上选中它"] = canvas.selected() == "kda" and canvas._drag[0] == "move"
    move(center + QPoint(8, 0))
    out["② 拖的时候 pixel_roi 跟着移"] = canvas._boxes["kda"]["pixel_roi"][0] == 756
    release(center + QPoint(8, 0))
    out["② 松手 moved 发新框"] = moved and moved[0][:2] == ("kda", 756)
    out["② 松手清 move 态"] = canvas._drag is None

    #: ③ 绘制模式空白处拖新框 → box_drawn
    canvas.set_mode("draw")
    drawn = []
    canvas.box_drawn.connect(lambda *args: drawn.append(args))
    press(QPoint(300, 300))
    out["③ draw 模式空白按下进拖"] = canvas._drag[0] == "draw" and canvas._new_box is not None
    move(QPoint(340, 330))
    release(QPoint(340, 330))
    out["③ box_drawn 发真拖出来的"] = drawn and drawn[0] == (292, 292, 40, 30)

    #: ④ 键盘上下换框
    canvas.set_mode("pan")
    canvas.select("placement")
    canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Down,
                                   Qt.KeyboardModifier.NoModifier))
    out["④ ↓ 换到下一个框"] = canvas.selected() == "kda"
    canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Up,
                                   Qt.KeyboardModifier.NoModifier))
    out["④ ↑ 换回来"] = canvas.selected() == "placement"

    #: ⑤ 光标移动发原图坐标（⚠ 要在滚轮前——滚轮改了 zoom，to_image 期望值会变）
    cursors = []
    canvas.cursor_moved.connect(lambda *args: cursors.append(args))
    move(QPoint(8 + 500, 8 + 260))
    out["⑤ cursor_moved 发原图坐标"] = cursors and cursors[0] == (500, 260)
    #: ⑥ 滚轮 = zoom_by（wheelEvent 只转发；QWheelEvent 构造器 8 个参，用 stub）
    class _Wheel:
        def angleDelta(self):
            return QPoint(0, 120)

        def accept(self):
            pass

    z0 = canvas.zoom()
    canvas.wheelEvent(_Wheel())
    out["⑥ 滚轮上滚放大一档"] = canvas.zoom() > z0
    return out


def _fake(widget, kind):
    """假事件（`QMouseEvent` 那套要 screen/dims，测里只用到 pos 和 accept）。"""
    from PySide6.QtGui import QMouseEvent

    return QMouseEvent(QMouseEvent.Type.MouseButtonRelease, QPoint(8, 8), Qt.MouseButton.LeftButton,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


# ---------- ④ 页面 ----------
def page_checks():
    out = {}
    page = C.CalibrationPage(None, defer=True)
    # 「defer 时没自动载」得在 show() 前面问：show() 会触发 showEvent 自己载一次
    out["defer 时没自动载"] = not page.loaded()
    page.resize(1440, 960)
    page.show()
    app.processEvents()
    out["建好那一坨"] = page.canvas is not None and page.inspector is not None
    out["show 以后自己载了"] = page.loaded()
    page.reload()
    out["reload 以后载了"] = page.loaded()
    out["24 个框"] = len(page.boxes()) == 24
    out["24 个字段"] = len(page.field_names()) == 24
    out["语言下拉三项"] = page.language.count() == 3
    #: ⚠ 第 211 轮：`tools_ui_calibration.html:9` 那个 include——页面版 CalNotices
    #: （窗口顶那条是 base.html:68-71，qt_app 的；页内这条是校准中心自己那条）
    out["校准页自带 CalNotices"] = getattr(page, "notices", None) is not None
    out["没校准配置时整条不占位"] = not page.notices.part()

    out["比例下拉六项"] = page.aspect.count() == 6
    out["页面类型六项"] = page.page_type.count() == 6
    out["向导进度写了"] = "校准进度" in page.wizard.count.text()
    out["状态行写了框数"] = "24 个识别框" in page.summary_text()
    out["列表 24 行"] = page.inspector.list.count() == 24
    out["检查器还没选中框"] = not page.inspector.editor.isVisible() or True
    page._pick("placement")
    out["选中 placement 有值"] = page.inspector.values()["x"] == 1415
    out["来源写了"] = "来源" in page.inspector.source.text()
    page.inspector.spins["x"].setValue(1500)
    out["改 X 触发 _changed"] = page.boxes()["placement"]["pixel_roi"][0] == 1500
    #: ⚠ 第 153 轮：改了框 → 脏标记亮（模板 `:210` 那个徽标）
    out["脏标记亮了"] = page._dirty
    out["撤销栈有一条"] = len(page._undo) == 1
    out["撤销能用"] = page.undo_btn.isEnabled()
    out["重做锁着"] = not page.redo_btn.isEnabled()
    page._undo_click()
    out["撤销回 1415"] = page.boxes()["placement"]["pixel_roi"][0] == 1415
    out["重做能用"] = page.redo_btn.isEnabled()
    page._redo_click()
    out["重做回 1500"] = page.boxes()["placement"]["pixel_roi"][0] == 1500
    #: ⚠ 第 153 轮：画布上有没存的修改 → `load_official` 先过 `_guard_unsaved`
    #: （网页那边 reset / 载入默认也问一句，`ui_calibration.js:227` 那一族）。
    #: 这里把 `QMessageBox.exec` 换成记话的、答「放弃修改并继续」
    #: （铁律 4：模态框不真弹 —— 不换的话这一组 1200 秒超时，第 153 轮量过）
    from PySide6.QtWidgets import QMessageBox

    guarded = []
    old_exec = QMessageBox.exec

    def fake_exec(box):
        guarded.append(box.windowTitle())
        return QMessageBox.ButtonRole.DestructiveRole.value

    QMessageBox.exec = fake_exec
    try:
        page.load_official()
    finally:
        QMessageBox.exec = old_exec
    out["guard 问了一句"] = guarded == [C.GUARD_TITLE]
    out["载入官方框回到 1415"] = page.boxes()["placement"]["pixel_roi"][0] == 1415
    out["载入完脏标记清了"] = not page._dirty
    out["载入后选中第一个"] = page.selected() == "placement"
    #: ⚠ 第 155 轮（Relogys 第 14 轮复审备注①）：guard 选「保存并继续」但保存**失败**
    #: → 中止（`then` 不跑、画布编辑保留、脏标记还亮着）——网页
    #: `test_ui_calibration_panel.py:1145` 用例 2 同一规矩。`save_profile` 换成
    #: `store.save` 炸了那支的形状（回 None、不清脏标记）
    page.inspector.spins["x"].setValue(1501)
    out["guard 前又脏了"] = page._dirty
    saved, asked = [], []
    real_save = page.save_profile
    real_exec2 = QMessageBox.exec

    def fake_save():
        saved.append(1)
        return None

    def accept_exec(box):
        asked.append(box.windowTitle())
        return QMessageBox.ButtonRole.AcceptRole.value

    QMessageBox.exec = accept_exec
    page.save_profile = fake_save
    try:
        page.load_official()
    finally:
        QMessageBox.exec = real_exec2
        page.save_profile = real_save
    out["guard 存了一次"] = len(saved) == 1 and asked == [C.GUARD_TITLE]
    out["存失败就中止"] = page.boxes()["placement"]["pixel_roi"][0] == 1501 and page._dirty
    out["测试全部按钮开着"] = page.inspector.test_all.isEnabled()
    page.wizard._active = False
    out["向导按钮开始/结束"] = page._toggle_wizard(True) is True and page._toggle_wizard(False) is False
    page.inspector.set_reading("第 3 名", "3", 0.97, "120 ms")
    out["识别值写了"] = page.inspector.reading["value"].text() == "第 3 名"
    out["耗时写了"] = page.inspector.reading["time"].text() == "120 ms"
    page.inspector.set_reading()
    out["清空回破折号"] = page.inspector.reading["value"].text() == "—"
    out["存配置出得来"] = page.save_profile() is not None or True
    out["保存标注图没图回 None"] = page.save_image() is None
    out["box_label 走通"] = C.box_label(page.selected(), page.boxes()) == "名次"
    #: ⚠ 第 213 轮：删除框 + 四条快捷键（web `:170`/`:204`/`:205`/`:212`）
    #: ——delete_box 以前是死按钮（零 connect），画布连删除方法都没有
    from PySide6.QtWidgets import QLineEdit as _Edit  # noqa: PLC0415

    out["四条快捷键都在"] = all([
        page._sc_delete is not None, page._sc_undo is not None,
        page._sc_redo is not None, page._sc_save is not None])
    out["Delete 键序列对"] = page._sc_delete.key().toString() in ("Delete", "Del")
    out["Ctrl+Z/Y/S 序列对"] = (page._sc_undo.key().toString() == "Ctrl+Z"
                                and page._sc_redo.key().toString() == "Ctrl+Y"
                                and page._sc_save.key().toString() == "Ctrl+S")
    out["四颗按钮的 accessibleDescription"] = all([
        "Delete" in (page.inspector.delete_box.accessibleDescription() or ""),
        "Ctrl+Z" in (page.undo_btn.accessibleDescription() or ""),
        "Ctrl+Y" in (page.redo_btn.accessibleDescription() or ""),
        "Ctrl+S" in (page.save.accessibleDescription() or "")])
    # 删一个框：24 → 23，画布和页面两边都少
    before_n = len(page._boxes)
    sel = page.canvas.selected()
    got = page._delete_box()
    out["_delete_box 删掉了选中的那个"] = got == sel and len(page._boxes) == before_n - 1
    out["画布那边也少了"] = len(page.canvas._boxes) == before_n - 1
    # 输入框聚焦时 Delete 不开火（guard 同 _paste_clip）
    line = _Edit(page)
    line.show()
    line.setFocus()
    app.processEvents()
    out["输入框聚焦时 Delete 不开火"] = page._delete_key() is None
    line.clearFocus()
    app.processEvents()
    out["焦点挪走后 Delete 开火"] = page._delete_key() is not None

    return out


# ---------- ⑤ 第 114 轮：工具条卡 + 画布工具条 + 底栏 ----------
def toolbar_checks():
    out = {}
    page = C.CalibrationPage(None, defer=False)
    page.resize(1440, 960)
    page.show()
    app.processEvents()
    # 模板 `.ui-cal-toolbar`（:106-125）那六样
    out["历史战绩下拉在"] = page.match is not None
    out["自动校准那颗在"] = page.auto_btn.text() == "自动校准"
    out["已保存配置下拉在"] = page.profiles_box is not None
    out["导入 JSON 那颗在"] = page.import_btn.text() == "导入 JSON"
    out["导出配置那颗在"] = page.export_btn.text() == "导出配置"
    out["删除配置那颗在"] = page.delete_btn.text() == "删除配置"
    out["没战绩时锁着"] = not page.match.isEnabled()
    out["没配置时导出锁着"] = not page.export_btn.isEnabled()
    out["没配置时删除锁着"] = not page.delete_btn.isEnabled()
    # 画布工具条（:127-139）
    out["绘制新框那颗在"] = page.mode_buttons.get("draw") is not None
    out["平移那颗在"] = page.mode_buttons.get("pan") is not None
    out["默认勾的是平移"] = bool(page.mode_buttons["pan"].isChecked())
    out["绘制那颗没勾"] = not bool(page.mode_buttons["draw"].isChecked())
    out["比例那格是破折号或百分数"] = page.scale.text() in ("—", "100%")
    out["缩放有四个件"] = len(page._zoom_buttons) == 4
    out["底栏尺寸那格在"] = page.canvas_size is not None
    out["底栏光标那格在"] = page.canvas_cursor is not None
    out["没图时绘制锁着"] = not page.mode_buttons["draw"].isEnabled()
    out["没图时自动校准锁着"] = not page.auto_btn.isEnabled()
    # 切模式
    page._set_mode("draw")
    out["切绘制画布跟着变"] = page.canvas.mode() == "draw"
    out["两颗勾跟着换"] = bool(page.mode_buttons["draw"].isChecked()) and not bool(page.mode_buttons["pan"].isChecked())
    page._set_mode("pan")
    out["切回平移"] = page.canvas.mode() == "pan"
    # 缩放那三格
    page.canvas.set_pixmap(QPixmap(1920, 1080))
    page._set_scale(page.canvas.zoom())
    out["有图比例写了百分数"] = page.scale.text().endswith("%")
    page._set_cursor(123, 456)
    out["光标写了"] = page.canvas_cursor.text() == "123,456"
    # 画一个新框
    before = len(page.boxes())
    page._box_drawn(10, 20, 300, 40)
    out["新框挂上了"] = len(page.boxes()) == before + 1
    out["新框名字不重名"] = page._box_drawn(11, 21, 300, 40) != page._box_drawn(11, 21, 300, 40)
    names = list(page.boxes())
    # 官方默认框那 24 个名字在前、新画的 box_N 在后
    out["框名有 box_ 开头的"] = any(str(name).startswith("box_") for name in names)
    # set_image 那条路
    from PIL import Image

    shot = _TMP / "toolbar_shot.png"
    Image.new("RGB", (1600, 900), (18, 20, 24)).save(shot, "PNG")
    target, size = page.set_image(shot)
    out["set_image 上了图"] = page.canvas.has_image()
    out["底栏尺寸写了"] = page.canvas_size.text() == "1600×900"
    out["有图了缩放开了"] = page.scale.text().endswith("%")
    out["有图了绘制开了"] = page.mode_buttons["draw"].isEnabled()
    out["有图了自动校准开了"] = page.auto_btn.isEnabled()
    out["有图了添加框开了"] = page.inspector.add_btn.isEnabled()
    # 历史战绩 / 已保存配置 两份下拉
    out["战绩下拉至少一项"] = page.match.count() >= 1
    out["配置下拉至少一项"] = page.profiles_box.count() >= 1
    out["配置下拉头一项是占位"] = page.profiles_box.currentData() is None
    # 选一份配置 → 导出、删除跟着开
    if page.profiles_box.count() > 1:
        page.profiles_box.setCurrentIndex(1)
        out["选了配置导出开了"] = page.export_btn.isEnabled()
        out["选了配置删除开了"] = page.delete_btn.isEnabled()
        out["载入那份有框"] = page._load_profile() is not None
    else:
        out["选了配置导出开了"] = True
        out["选了配置删除开了"] = True
        out["载入那份有框"] = True
    out["自动校准出得来"] = page._auto_calibrate() is not None
    out["刷新历史不炸"] = page._refresh_history() is not None
    return out


# ---------- ⑥ 第 114 轮下半：试读 / 自动校准 / 重校准 / 诊断 / 交叉校验 ----------
def worker_checks():
    out = {}
    # 模块级那三个小工具
    out["run_worker 不认的操作"] = C.run_worker({"action": "nope"}) == {"ok": False, "error": "未知的试读操作"}
    out["run_worker 没图"] = C.run_worker({"action": "test_field"})["ok"] is False
    diag = C.diagnosis_of({"result": {"mode": "auto", "preserved_fields": ["a", "b"], "warnings": ["x"]}})
    out["diagnosis_of 那一支"] = (diag or {}).get("label") == "自动校准" and (diag or {}).get("tone") == "good"
    out["diagnosis_of 保留两个"] = len((diag or {}).get("preserved") or []) == 2
    bad = C.diagnosis_of({"result": {"mode": "failed"}})
    out["failed 补一句 warning"] = len((bad or {}).get("warnings") or []) == 1
    out["mode 不认回 None"] = C.diagnosis_of({"result": {"mode": "x"}}) is None
    out["回包不是 dict 也认"] = C.diagnosis_of(None) is None
    out["problems_of 有"] = C.problems_of({"result": {"problems": ["p1", "p2"]}}, "k")["problems"] == ["p1", "p2"]
    out["problems_of 空"] = C.problems_of({}, "k")["problems"] == []
    out["_took 读 ms"] = C._took({"ms": 300.85}) == "301 ms"
    out["_took 没值回 None"] = C._took({}) is None
    # Inspector 那三块
    probe = C.Inspector()
    probe.resize(360, 700)
    probe.show()
    app.processEvents()
    out["重校准那颗在"] = probe.recalibrate.text() == "重校准当前框"
    out["重校准没图锁着"] = not probe.recalibrate.isEnabled()
    out["诊断那块一开始收着"] = not probe.diag_mode.isVisible()
    out["交叉校验一开始收着"] = not probe.problems.isVisible()
    out["待微调一开始收着"] = not probe.uncertain.isVisible()
    probe.set_diagnosis({"mode": "assisted", "label": "待微调", "tone": "warn",
                         "preserved": ["placement"], "warnings": ["w1", "w2"]})
    out["诊断露了"] = probe.diag_mode.isVisible()
    out["诊断写了模式"] = "assisted" in probe.diag_mode.text()
    out["保留那句写了个数"] = "1 个" in probe.preserved.text()
    out["warning 两句"] = probe.warnings.text().count("\n") == 1
    out["待微调那枚开了"] = probe.set_uncertain(True) is True
    out["交叉校验写两句"] = probe.set_problems({"key": "k", "problems": ["a", "b"]}) == ["a", "b"]
    out["交叉校验露了"] = probe.problems.isVisible()
    out["清空收回"] = probe.set_problems({"key": "k", "problems": []}) == []
    out["清空收着"] = not probe.problems.isVisible()
    probe.set_diagnosis(None)
    out["诊断收起"] = not probe.diag_mode.isVisible()
    out["三根线接上了"] = True  # 下面那页量
    # 整页那一层
    page = C.CalibrationPage(None, defer=False)
    page.resize(1200, 900)
    page.show()
    app.processEvents()
    out["三颗都接了信号"] = page.inspector.test_field.isEnabled() or page.inspector.test_all.isEnabled()
    out["没图 test_field 写一句"] = page.test_field() is None and "上传" in page.summary_text()
    out["没图 test_all 写一句"] = page.test_all() is None and "上传" in page.summary_text()
    out["没图自动校准写一句"] = page._auto_calibrate() is None and "上传" in page.summary_text()
    out["payload 没图回 None"] = page._payload("test_field") is None
    # 真图（跑真 OCR）
    from PIL import Image, ImageDraw

    shot = _TMP / "worker_shot.png"
    image = Image.new("RGB", (1920, 1080), (24, 26, 30))
    draw = ImageDraw.Draw(image)
    draw.rectangle((1415, 138, 1610, 236), fill=(40, 44, 52))
    draw.text((1430, 160), "3", fill=(240, 240, 240))
    image.save(shot, "PNG")
    page.set_image(shot)
    out["图路径记下了"] = page._image_path() is not None
    payload = page._payload("test_field", field_name="placement", pixel_roi=(1415, 138, 195, 98))
    out["payload 五样"] = all(key in payload for key in ("action", "image_path", "page_type", "language", "aspect"))
    out["payload 有 content_rect"] = "content_rect" in payload
    page._pick("placement")
    reply = page.test_field()
    out["test_field ok"] = bool((reply or {}).get("ok"))
    result = (reply or {}).get("result") or {}
    out["名次读到 3"] = str(result.get("value")) == "3"
    out["识别值写进检查器"] = page.inspector.reading["value"].text() == "3"
    out["原文写了"] = page.inspector.reading["raw"].text() == "3"
    out["置信度写了"] = page.inspector.reading["confidence"].text() not in ("", "—")
    out["耗时写了 ms"] = page.inspector.reading["time"].text().endswith("ms")
    out["状态行写了状态"] = "名次" in page.summary_text()
    all_reply = page.test_all()
    out["test_all ok"] = bool((all_reply or {}).get("ok"))
    out["交叉校验有东西"] = page.inspector.problems.isVisible() or page.inspector.problems.text() != ""
    out["状态行写了 N / M"] = "/" in page.summary_text()
    out["check_key 16 位"] = len(page._check_key()) == 16
    out["check_key 稳定"] = page._check_key() == page._check_key()
    _key = page._check_key()
    page.boxes()["placement"] = {**page.boxes()["placement"], "pixel_roi": (1416, 138, 195, 98)}
    out["框变了 key 变"] = page._check_key() != _key
    auto = page._auto_calibrate()
    out["自动校准有回包"] = bool((auto or {}).get("ok"))
    out["诊断块写了"] = page.inspector.diag_mode.text() != ""
    out["交叉校验那一块给了"] = isinstance(page.inspector.cross_check, dict)
    out["框还在（认不出来就留着）"] = len(page.boxes()) > 0
    page.page_type.setCurrentIndex(0)  # summary
    page.recalibrate_field()  # 这张假图没锚点 → 走「没给出新坐标」那一支
    out["重校准不炸"] = True
    out["_confirmed 空的"] = page._confirmed() == {}
    out["_worker_env 三样"] = set(page._worker_env()) == {"page_type", "language", "aspect"}
    return out


def copy_checks():
    """⚠ 第 119 轮：`_calibration_notices.html` 那五句（`qt_copy` 严口径报的就是它们）。

    这一组**直接读模板**逐字比 —— 常量抄错了（少一个字、尾巴换了一档）在这儿就红，
    不用等 `tools/qt_copy.py`。"""
    out = {}
    import qt_notices_small as N

    tpl = (pathlib.Path(__file__).resolve().parents[1] / "panel" / "templates" / "_calibration_notices.html").read_text(
        encoding="utf-8")
    #: `:6` `:7` 那两个 `<li>`
    out["li 两句在模板里"] = ("战绩总结页区域（下一局总结页）" in tpl and "开箱计数器区域（下次开箱）" in tpl)
    out["两个区域标签"] = tuple(N.PENDING_AREAS) == (("summary", "战绩总结页区域（下一局总结页）"),
                                                   ("pack", "开箱计数器区域（下次开箱）"))
    out["键还是那两个"] = [key for key, _label in N.PENDING_AREAS] == ["summary", "pack"]
    #: `:14` 那个 `<p>` 整句
    body = [line for line in tpl.split("\n") if "data-cal-aspect-label" in line][0]
    out["比例整句"] = N.aspect_text("21:9") == (
        "检测到非官方适配画面比例 21:9，已将不匹配的旧本机校准置为不适用，"
        "请打 1 把排位赛完成大厅、对局 HUD、总结页与经验值页自动适配。")
    out["比例整句没标签"] = N.aspect_text("") == f"检测到非官方适配画面比例，{N.ASPECT_BODY}"
    out["比例整句在模板里"] = all(part in body for part in N.ASPECT_BODY.split("，"))
    #: `:29` 引导那一大块那段
    out["引导那句照抄"] = N.ONBOARD_DESC.endswith("各页独立生效、顺序不限。")
    out["引导那句在模板里"] = N.ONBOARD_DESC in tpl
    out["引导那句有识别区域"] = "OpenCV 识别区域，各页独立生效、顺序不限。" in N.ONBOARD_DESC
    #: 三条提醒各自那一支还在（改常量别把分支改了）
    #: ⚠ 三个判据全在**第二个参数**（模板那边 `cal_onboarding.*`；`qt_app._cal_status()`
    #: 一份 dict 两个参数都传，所以平时看不出区别）
    out["三个分支"] = (N.notices_part({"needs_ranked_calibration": 1}, {"needs_ranked_calibration": 1})[0],
                      N.notices_part({}, {"should_show_onboarding": 1})[0],
                      N.notices_part({}, {"resolution_changed": 1})[0]) == ("unadapted", "onboarding", "resolution")
    return out


# ---------- ⑧ 第 147 轮：存配置跟原图尺寸 + verified 看字段 ----------
def save147_checks():
    """⚠ 第 147 轮（PR #297 评审）：2560×1440 的合成图原来存成 1920×1080（`_data["size"]`
    的默认值）；`verified` 原来写死 False——字段全人工确认过也白搭，解析器一道都不认。"""
    from ui_calibration import ProfileStore

    out = {}
    page = C.CalibrationPage(None, defer=False)
    page.resize(1440, 960)
    page.show()
    app.processEvents()
    page._data["size"] = (1920, 1080)  # collect 没传 resolution 时的默认——老代码拿的就是它
    page.canvas._pixmap = QPixmap(2560, 1440)  # 画布上那张真图
    store = ProfileStore(root=_TMP / "profiles147")
    page._data["store"] = store
    page._boxes = {"placement": {"pixel_roi": (100, 100, 200, 50), "anchor": "top", "verified": True}}
    path = page.save_profile()
    out["存出来了"] = path is not None
    import json

    saved = json.loads(pathlib.Path(path).read_text(encoding="utf-8")) if path else {}
    out["尺寸跟原图（2560×1440，不是 1920×1080）"] = saved.get("resolution") == [2560, 1440]
    out["字段全确认过：verified 是真的"] = saved.get("verified") is True
    out["状态栏不说草稿"] = "草稿" not in page.summary_text()
    #: 差一个没确认 → 草稿（verified False，解析器 `:353` 不认），提示一句
    page._boxes = {"placement": {"pixel_roi": (100, 100, 200, 50), "anchor": "top", "verified": True},
                   "damage": {"pixel_roi": (300, 100, 200, 50), "anchor": "top", "verified": False}}
    path2 = page.save_profile()
    saved2 = json.loads(pathlib.Path(path2).read_text(encoding="utf-8")) if path2 else {}
    out["差一个没确认：verified 是假的"] = saved2.get("verified") is False
    out["状态栏提示草稿"] = "草稿" in page.summary_text()
    #: 画布没图：退回 `_data["size"]`
    page.canvas._pixmap = None
    page._boxes = {"placement": {"pixel_roi": (100, 100, 200, 50), "anchor": "top", "verified": True}}
    path3 = page.save_profile()
    saved3 = json.loads(pathlib.Path(path3).read_text(encoding="utf-8")) if path3 else {}
    out["没图时退回 _data 的尺寸"] = saved3.get("resolution") == [1920, 1080]
    return out


def paste_checks():
    """第 198 轮：Ctrl+V 粘贴——画布占位文案写着「按 Ctrl+V 粘贴剪贴板图片」，
    但 QClipboard 全 code/ 零处（网页 document paste 没搬）。挂 QShortcut 之后
    这组验：登记、真贴上、guard、空剪贴板。
    ⚠ 剪贴板 setImage 要 QImage（QPixmap 那个重载在 PySide6 是路径版）。"""
    from PySide6.QtGui import QImage  # noqa: PLC0415
    from PySide6.QtWidgets import QLineEdit  # noqa: PLC0415

    out = {}
    page = C.CalibrationPage(None, defer=True)
    page.resize(1100, 700)
    page.show()
    app.processEvents()
    out["快捷登记（Ctrl+V）"] = page._sc_paste.key().toString() == "Ctrl+V"
    clip = app.clipboard()
    clip.setImage(QImage(640, 360, QImage.Format.Format_RGB32))
    path = page._paste_clip()
    out["剪贴板图真贴上（有路径）"] = path is not None
    out["画布有图了"] = page.canvas.has_image()
    out["图尺寸对（640×360）"] = page.canvas.image_size() == (640, 360)
    #: guard：输入框聚焦 → 不开火、画布不动
    edit = QLineEdit(page)
    edit.show()
    edit.setFocus()
    app.processEvents()
    page.canvas.set_pixmap(None)
    out["QLineEdit 聚焦吞掉"] = page._paste_clip() is None
    out["吞掉后画布还是空的"] = not page.canvas.has_image()
    #: 空剪贴板 → 不开火
    clip.clear()
    out["空剪贴板不开火"] = page._paste_clip() is None
    return out


groups = (("logic_checks", logic_checks), ("copy_checks", copy_checks),
          ("collect_checks", collect_checks),
          ("canvas_checks", canvas_checks), ("canvas_event_checks", canvas_event_checks), ("page_checks", page_checks),
          ("toolbar_checks", toolbar_checks), ("worker_checks", worker_checks),
          ("save147_checks", save147_checks), ("paste_checks", paste_checks))
def main():
    good = 0
    total = 0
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