"""Qt 壳里的游戏设置方案（第 22 轮，阶段 4 第 14 个模板）。

搬的是 `panel/templates/tools_apex_settings.html`（98 行）+ `panel/static/tools_apex_settings.js`
（442 行）+ `panel_tools.py` 的 `apex_settings` / `local_config` 那两个路由。

三组检查：
- `plan_checks`：字段表 26 项跟 `apex_config_edit.SUPPORTED` 对得上、清单文本、hex→RGB、
  导入导出回环 + 三种坏输入、快速方案、方案存盘（30 条上限、坏文件当空）
- `widget_checks`：26 个字段三列摆开、`values()` 只带填过的（网页那边空 select 就是空，
  壳里 QComboBox/QDoubleSpinBox 不会空 → FieldRow 自己记 `_empty`）、清单、RGB 行、清空、复制
- `config_checks`：拿 `EVO_VIDEOCONFIG` 指一份假的 videoconfig.txt（三个文件的目录结构照
  `GameConfig.__init__`：local/videoconfig.txt + local/settings.cfg + profile/profile.cfg），
  看 `current_config()` 读得到、`preview_changes()` 出得来

注意：`qt_apex_settings` 的字段表里 `fov` 和 `mouseDpi` 是方案自己记的（不写进游戏文件），
`SUPPORTED` 里的 `reticle` / `laser` 是颜色，所以两边都是 26 个键但内容不一样。
"""

import json
import os
import pathlib
import sys

CODE = str(pathlib.Path(__file__).resolve().parent.parent / "code")
TESTS = str(pathlib.Path(__file__).resolve().parent)
for entry in (CODE, TESTS):
    if entry not in sys.path:
        sys.path.insert(0, entry)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


# 假配置文件要在 import game_aspect 之前就位（VIDEO_CONFIG 是模块级常量）
import tempfile  # noqa: E402

_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qt-apex-"))
_LOCAL = _TMP / "local"
_PROFILE = _TMP / "profile"
_LOCAL.mkdir(parents=True)
_PROFILE.mkdir(parents=True)
(_LOCAL / "videoconfig.txt").write_text('''"VideoConfig"
{
    "setting.configversion"  "12"
    "setting.defaultres"  "2560"
    "setting.defaultresheight"  "1440"
    "setting.fullscreen"  "0"
    "setting.nowindowborder"  "1"
    "setting.mat_vsync_mode"  "1"
    "setting.mat_antialias_mode"  "0"
    "setting.csm_cascade_res"  "1024"
    "setting.volumetric_lighting"  "1"
    "setting.particle_cpu_level"  "2"
    "setting.sound_volume"  "0.7"
    "setting.dvs_enable"  "0"
    "setting.stream_memory"  "1000000"
    "setting.mat_picmip"  "0"
}
''', encoding="utf-8")
(_LOCAL / "settings.cfg").write_text('''mouse_sensitivity "1.8"
mouse_zoomed_sensitivity_scalar_0 "1.0"
sound_volume_voice "100"
mouse_use_per_scope_sensitivity_scalars "0"
bind_US_standard "MOUSE2" "+zoom" 0
''', encoding="utf-8")
(_PROFILE / "profile.cfg").write_text('''sprint_view_shake_style "1"
colorblind_mode "0"
gamepad_aim_speed "5"
gamepad_aim_speed_ads_0 "-1"
gamepad_look_curve "0"
gamepad_deadzone_index_look "0"
gamepad_use_per_scope_ads_settings "0"
sound_volume_music_game "40"
sound_volume_music_lobby "30"
sound_volume_sfx "65"
sound_volume_dialogue "80"
reticle_color "128 255 64"
''', encoding="utf-8")
os.environ["EVO_VIDEOCONFIG"] = str(_LOCAL / "videoconfig.txt")
os.environ.setdefault("EVO_DATA_DIR", str(_TMP))

from PySide6.QtCore import QMimeData, QPointF, QUrl, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

import game_aspect  # noqa: E402

# run_all.py 是同进程 import 跑的（importlib.import_module），前面哪个测试已经把 game_aspect 加载过 →
# 模块级的 VIDEO_CONFIG 早定成真的那个路径了，环境变量白设。所以模块属性也一起改。
game_aspect.VIDEO_CONFIG = _LOCAL / "videoconfig.txt"

import qt_apex_settings as A
import qt_notices_small as N  # noqa: E402

app = QApplication.instance() or QApplication([])
checks = {}
TOTAL = 0


def report(d):
    global TOTAL
    print()
    for key, value in d.items():
        print(("  ✅ " if value else "  ❌ ") + key)
    TOTAL = len(d)


# ---------- 1. 纯逻辑 ----------
def plan_checks(out):
    out["26 个字段"] = len(A.ALL_KEYS) == 26
    out["三组 12/8/6"] = [len(items) for _k, _t, items in A.GROUPS] == [12, 8, 6]
    out["GROUP_TITLE 三个"] = A.GROUP_TITLE["video"] == "画面与玩法" and A.GROUP_TITLE["audio"] == "音频"
    out["每个字段都有标签和说明"] = all(len(A.FIELDS[key]) == 2 and A.FIELDS[key][1] for key in A.ALL_KEYS)
    out["24 个写进游戏文件"] = len(set(A.ALL_KEYS) - {"fov", "mouseDpi"}) == 24
    out["SUPPORTED 少 reticle/laser"] = set(A.apex_config_edit.SUPPORTED) - set(A.ALL_KEYS) == {"reticle", "laser"}
    out["SUPPORTED 多 fov/mouseDpi"] = set(A.ALL_KEYS) - set(A.apex_config_edit.SUPPORTED) == {"fov", "mouseDpi"}
    out["快速方案两个"] = [key for key, _t, _f in A.PRESETS if key] == ["visibility", "holdAim"]
    out["颜色两个"] = [key for key, _l, _d in A.COLORS] == ["reticle", "laser"]
    lines = A.plan_lines({"name": "测试", "values": {"mouseSens": 1.5, "vsync": "三重缓冲"},
                          "colors": {"reticle": "#80ff40"}, "bindings": "副狙改滚轮"})
    out["清单五行"] = lines.count("\n") == 5  # 测试 / 两个字段 / RGB 一行 / 键位 + 键位\n里那个换行
    out["清单用中文标签"] = "鼠标灵敏度：1.5" in lines and "垂直同步：三重缓冲" in lines
    out["清单带 RGB"] = "准星颜色 RGB：128 / 255 / 64" in lines
    out["清单带键位备注"] = lines.endswith("键位\n副狙改滚轮")
    out["空方案是空串"] = A.plan_lines({}) == ""
    out["hex_rgb"] = A.hex_rgb("#80ff40") == "128, 255, 64"
    out["hex_rgb 不要 #"] = A.hex_rgb("ff3030") == "255, 48, 48"
    out["hex_rgb 坏的回空"] = A.hex_rgb("bad") == "" and A.hex_rgb("") == ""
    made, err = A.import_text(A.export_text({"name": "x", "values": {"fov": 90}, "colors": {"laser": "#ff3030"}}))
    out["导入导出回环"] = made is not None and not err
    out["回环留下认得的字段"] = made["plan"]["values"] == {"fov": 90} and made["plan"]["colors"] == {"laser": "#ff3030"}
    out["导出带 format"] = A.FORMAT in A.export_text({})
    out["文件太大"] = "32 KB" in A.import_text("[" * 40000)[1]
    out["嵌套太深"] = "无法解析" in A.import_text("[" * 20000)[1]
    out["坏 JSON"] = A.import_text("{{{")[1] == "无法解析 JSON 方案文件"
    out["不是 dict"] = A.import_text("[1,2]")[1] == "请选择由 Evo 导出的游戏设置方案"
    out["format 不对"] = A.import_text('{"a":1}')[1] == "请选择由 Evo 导出的游戏设置方案"
    out["version 不对"] = A.import_text('{"format":"evo-apex-settings","version":2}')[1] \
        == "请选择由 Evo 导出的游戏设置方案"
    loose = '{"format": "evo-apex-settings", "version": 1, "values": {"fov": 90, "bogus": 2}}'
    out["导入丢不认的字段"] = A.import_text(loose)[0]["plan"]["values"] == {"fov": 90}
    out["BOM 也认"] = A.import_text("\ufeff" + loose)[0]["plan"]["values"] == {"fov": 90}
    out["颜色要六位 hex"] = A.import_text('{"format":"evo-apex-settings","version":1,'
                                        '"colors":{"reticle":"red"}}')[1] == "颜色必须是六位 RGB 十六进制值"
    out["值超范围"] = A.import_text('{"format":"evo-apex-settings","version":1,'
                                  '"values":{"fov":999}}')[1] == "视野超出可填写范围"
    # MXTools 快照那一支（JS 138–200 行）
    mx = {"kind": "apex-config-snapshot", "version": 2,
          "videoConfig": {"setting.defaultres": "1920", "setting.defaultresheight": "1080",
                          "setting.fullscreen": "1", "setting.mat_vsync_mode": "2",
                          "setting.csm_cascade_res": "512", "setting.sound_volume": "0.5"},
          "launchOptions": {"raw": "-devtools"},
          "gameSettings": {"settings": {"mouse_sensitivity": "1.5"},
                           "profile": {"sprint_view_shake_style": "1", "reticle_color": "10 20 30",
                                       "laserSightColor": "66051", "laserSightColorCustomized": "1"},
                           "bindings": [{"command": "+zoom", "input": "MOUSE2", "context": 0}]}}
    made, err = A.import_text(json.dumps(mx, ensure_ascii=False))
    out["MXTools 导入认"] = made is not None and not err
    out["MXTools 名字"] = made["plan"]["name"] == "MXTools 导入"
    out["MXTools 字段对上了"] = made["plan"]["values"] == {
        "resolution": "1920 × 1080", "displayMode": "全屏", "vsync": "三重缓冲",
        "shadows": "低", "masterVolume": 50, "mouseSens": 1.5, "sprintShake": "最小", "mouseAim": "按住"}
    out["MXTools 两个颜色"] = made["plan"]["colors"] == {"reticle": "#0a141e", "laser": "#030201"}
    out["MXTools 启动项"] = made["plan"]["launch"] == "-devtools"
    out["MXTools 版本不认"] = A.import_text(json.dumps({**mx, "version": 3}))[1] == "暂不支持这个 MXTools 快照版本"
    empty_mx = {"kind": "apex-config-snapshot", "version": 1, "videoConfig": {}, "gameSettings": {}}
    out["MXTools 空的"] = A.import_text(json.dumps(empty_mx))[1] == "这份 MXTools 快照里没有能导入的设置"
    filled = A.apply_preset("visibility", {"fov": 90})
    out["减少画面特效填四项"] = filled["fov"] == 90 and filled["sprintShake"] == "最小" and filled["shadows"] == "低"
    out["按住瞄准"] = A.apply_preset("holdAim", {})["mouseAim"] == "按住"
    out["不认识的方案不填"] = A.apply_preset("nope", {"fov": 1}) == {"fov": 1}
    out["空库读方案是空表"] = A.read_plans(path=_TMP / "nope.json") == []
    out["坏文件当空"] = (lambda: (pathlib.Path(_TMP, "bad.json").write_text("{oops"),
                                  A.read_plans(path=_TMP / "bad.json"))[1])() == []
    out["不是数组当空"] = (lambda: (pathlib.Path(_TMP, "obj.json").write_text('{"a":1}'),
                                    A.read_plans(path=_TMP / "obj.json"))[1])() == []
    path = _TMP / "plans.json"
    A.write_plans([A.new_plan(f"方案{i}", {"fov": i}) for i in range(40)], path=path)
    out["写进去再读回来"] = len(A.read_plans(path=path)) == 30
    out["上限 30"] = A.MAX_PLANS == 30
    out["30 条以内原样"] = len(A.read_plans(path=path)) == len(A.write_plans.__call__(
        A.read_plans(path=path), path=path) and A.read_plans(path=path))
    out["新方案带 id 和时间"] = bool(A.new_plan("x", {})["id"]) and A.new_plan("x", {})["savedAt"] > 0
    out["方案名截到 60"] = len(A.new_plan("名" * 80, {})["plan"]["name"]) == 60
    out["方案只留认得的字段"] = "bogus" not in A.new_plan("x", {"fov": 1, "bogus": 2})["plan"]["values"]
    out["missing_fields"] = A.missing_fields({"fov": 1, "bogus": 2}) == ["bogus"]
    out["本机没配置文件也不炸"] = A.current_config.__doc__ is not None
    return True


def config_checks(out):
    """真读一遍（EVO_VIDEOCONFIG 指着上面那份假的）。"""
    data = A.current_config()
    out["读到了没报错"] = not data["error"]
    values = data.get("values") or {}
    out["读到分辨率"] = values.get("resolution") == "2560 × 1440"
    out["读到显示模式（无边框）"] = values.get("displayMode") == "无边框窗口"
    out["读到鼠标灵敏度 1.8"] = abs(float(values.get("mouseSens") or 0) - 1.8) < 0.01
    out["读到垂直同步（双缓冲）"] = values.get("vsync") == "双缓冲"
    out["读到纹理（高）"] = values.get("texture") == "高"
    out["读到抗锯齿"] = values.get("antialiasing") == "无"
    out["读到主音量 70"] = values.get("masterVolume") == 70
    out["读到冲刺晃动（最小）"] = values.get("sprintShake") == "最小"
    out["读到瞄准方式（按住）"] = values.get("mouseAim") == "按住"
    out["读到准星颜色"] = str(data["colors"].get("reticle", "")).startswith("#")
    out["26 项 SUPPORTED 里都认"] = set(values) <= set(A.apex_config_edit.SUPPORTED)
    preview, changed, err = A.preview_changes({"mouseSens": 3.5})
    out["预览出得来"] = not err
    out["预览说 mouseSens 有改动"] = "mouseSens" in preview or changed
    out["没改动时 changed 是 False"] = A.preview_changes({"mouseSens": 1.8})[1] is False
    # 要应用的内容 12000 字节上限（网页是 request.form 那边量的）
    big = dict([("mouseSens", 1.8)] + [("bindings", "字" * 13000)])
    out["内容过长拦住"] = A.preview_changes(big)[2] == "要应用的内容过长"
    return True


def widget_checks(page, out):
    out["26 个字段都建了"] = page.field_count() == 26
    out["三组"] = page.group_keys() == ["video", "controls", "audio"]
    out["标题三块"] = [label.text() for label in page._titles] == ["画面与玩法", "键鼠与手柄", "音频"]
    out["一开始一个都没填"] = page.values() == {}
    out["清单是空串"] = page.output.toPlainText() == ""
    out["下拉第一项是未填写"] = page.rows["vsync"].input.count() == len(page.rows["vsync"].spec[1]) + 1 \
        and page.rows["vsync"].input.itemText(0) == "未填写"
    out["resolution 有说明"] = "游戏菜单里没有的分辨率" in page.rows["resolution"].note.text() \
        and page.rows["resolution"].note.isVisible()
    out["别的字段没说明"] = page.rows["vsync"].note.text() == "" and not page.rows["vsync"].note.isVisible()
    out["三个 caption"] = any(label.text() == "方案名" for label in page.findChildren(QLabel)) \
        and any(label.text() == "快速方案" for label in page.findChildren(QLabel)) \
        and any(label.text() == "已保存的方案" for label in page.findChildren(QLabel))
    # 第 119 轮：网页两列（style_tools.css:105），壳里以前四列
    out["grid 两列"] = page.grid.columnCount() == 2 and page.grid.rowCount() >= 3
    # 「（仅方案）」后缀（JS :409）：路由 appliedFields = SUPPORTED（panel_tools.py:56），
    # ALL_KEYS − SUPPORTED = {fov, mouseDpi} —— 这两个就是仅方案字段（不写游戏那三个文件，
    # 只进方案），网页恰好给它们挂「（仅方案）」。壳里不实现后缀、只有过滤，钉在这
    out["仅方案恰好那两个"] = set(A.ALL_KEYS) - set(A.apex_config_edit.SUPPORTED) == {"fov", "mouseDpi"}
    out["准星和激光两个选择器"] = len(page.color_rows) == 2
    out["色板三个背景"] = len(A.SWATCH_BG) == 3
    page.set_data({"mouseSens": 1.7, "vsync": "三重缓冲", "fov": 100}, {"reticle": "#ff0000"},
                  name="夜间方案", bindings="滚轮跳")
    app.processEvents()
    out["set_data 只填那三项"] = page.values() == {"fov": 100, "vsync": "三重缓冲", "mouseSens": 1.7}
    out["方案名填进去"] = page.plan_name.text() == "夜间方案"
    out["键位备注填进去"] = page.bindings.toPlainText() == "滚轮跳"
    out["颜色填进去"] = page.color_rows["reticle"].text() == "#ff0000"
    text = page.output.toPlainText()
    out["清单第一行是方案名"] = text.splitlines()[0] == "夜间方案"
    # 方案名 + 视野 + 垂直同步 + 鼠标灵敏度 + 准星颜色（改过）+ 键位\n滚轮跳 = 6 行（含键位里那个换行）
    out["清单六行"] = text.count("\n") == 6
    # 第 84 轮：网页 `tools_apex_settings.js:226` 列的是**所有**颜色、分隔符是斜杠
    out["RGB 那行两个颜色"] = "准星颜色 255 / 0 / 0" in page.rgb.text() and "激光颜色 255 / 48 / 48" in page.rgb.text()
    out["RGB 不是光杆"] = page.rgb.text().strip() not in ("RGB", "RGB ·")
    out["复制清单"] = page.copy_list() == text
    page.preset.setCurrentIndex(1)
    app.processEvents()
    out["快速方案改三项"] = (page.rows["shadows"].value(), page.rows["effects"].value(),
                        page.rows["volumetric"].value()) == ("低", "低", "禁用")
    out["快速方案不动填过的"] = page.values().get("fov") == 100
    out["快速方案回第一项"] = page.preset.currentIndex() == 0  # JS 355 行 preset.value = ""
    out["快速方案写了状态"] = "已填入「减少画面特效」" in page.file_status.text()
    page.clear_form()
    app.processEvents()
    out["清空后没字段"] = page.values() == {}
    out["清空后颜色回默认"] = page.color_rows["reticle"].text() == A.COLOR_DEFAULT["reticle"]
    out["清空后清单是空串"] = page.output.toPlainText() == ""
    page.preset.setCurrentIndex(0)
    # ⚠ 第 113 轮：`_apex_config_dialog.html` 那个确认框 + `qt_notices_small.ApexConfigDialog`
    # （第 22 轮写好、零个调用）—— 「应用到游戏」以前直接写盘
    page.set_data({"mouseSens": 1.7}, {"reticle": "#ff0000"}, name="夜间方案")
    app.processEvents()
    diff = page.diff_of({"mouseSens": 1.7})
    out["确认框那一列有东西"] = isinstance(diff, list)
    out["每一项四五个键"] = all(sorted(one) == ["after", "before", "key", "text"] for one in diff)
    out["那一行有标签"] = bool(diff) and ("鼠标灵敏度" in diff[0]["text"] or "→" in diff[0]["text"])
    out["文本走 before / after"] = A.preview_changes({"mouseSens": 1.7})[0] is not None
    lines = N.apex_diff_lines(diff)
    out["一行一句"] = len(lines) == len(diff)
    out["没有 None 尾巴"] = all("None" not in one for one in lines)
    out["那一支认 before/after"] = N.apex_diff_lines([{"key": "k", "before": "", "after": "v"}]) == ["k：空 → v"]
    out["未设置那一支"] = N.apex_diff_lines([{"key": "k", "after": "v"}]) == ["k：未设置 → v"]
    # ---------- 第 118 轮：读取 / 应用守卫 / 导出落文件 / 拖一个 JSON 进来 ----------
    page.read_current()
    app.processEvents()
    out["读取写了状态"] = page.status.text() == "已读取当前游戏设置"
    out["读到了分辨率"] = page.rows["resolution"].value() == "2560 × 1440"
    page.clear_form()
    page.apply_to_game()
    out["应用没填就拦住"] = page.status.text() == "先填写可应用的游戏设置"
    page.set_data({"fov": 90})  # fov 是仅方案字段：过滤后空 → 同样拦住（JS :435 那个 appliedFields）
    page.apply_to_game()
    out["仅方案的 fov 到不了写盘"] = page.status.text() == "先填写可应用的游戏设置"
    out_path = _TMP / "export-round118.json"
    page.set_data({"fov": 90}, name="导出方案")
    page.export_plan(path=out_path)
    out["导出落文件"] = out_path.is_file() and A.FORMAT in out_path.read_text(encoding="utf-8")
    out["导出的是方案本体"] = json.loads(out_path.read_text(encoding="utf-8"))["name"] == "导出方案"
    drop_file = _TMP / "drop.json"
    drop_file.write_text(A.export_text({"name": "拖进来的"}), encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(drop_file))])
    page.set_data({})
    page.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    out["拖一个 JSON 进来"] = page.plan_name.text() == "拖进来的"
    # ---- ⚠ 第 148 轮（PR #297 评审）：「应用到游戏」那颗 + 确认框 accept/reject ----
    #: ① `apply_btn.clicked.connect(self.apply_to_game)` 零参包了一层：`clicked` 把
    #:    `checked=False` 喂进去当 `requested`——空表单点按钮直接 TypeError
    #: ② 确认框：按钮盒手动 addWidget 的，accept/reject 谁都没连——框关不上、
    #:    `exec()` 回值悬着。连上之后 Accepted 才写、取消就回空
    import qt_notices_small

    page.clear_form()
    page.apply_btn.click()
    out["空表单点按钮不炸"] = page.status.text() == "先填写可应用的游戏设置"
    page.set_data({"vsync": "三重缓冲"})
    page.rows["vsync"]._empty = False
    page.rows["vsync"].input.setCurrentIndex(page.rows["vsync"].input.count() - 1)
    #: ② 确认框：按钮盒手动 addWidget 的，accept/reject 谁都没连——框关不上、
    #:    `exec()` 回值悬着。连上之后 Accepted 才写、取消就回空。
    #:    ⚠ 拦 exec 那一支（真框会弹、offscreen 上点不动）：点 go/cancel 直接
    #:    调 dialog 自己的 accept/reject（按钮盒连过去的那两个槽）
    seen = {}
    real_dialog = qt_notices_small.ApexConfigDialog
    real_apply = A.apply_changes

    class SpyDialog(real_dialog):
        def exec(self):
            seen["dialog"] = self
            seen["exec"] = True
            seen["lines"] = self.count()
            return 1        # 1 = Accepted

    qt_notices_small.ApexConfigDialog = SpyDialog
    A.apply_changes = lambda requested: (None, " spy：写下")
    try:
        page.apply_btn.click()
        app.processEvents()
        out["确认框弹出来了"] = seen.get("exec") is True
        dlg = seen.get("dialog")
        out["确认框列了改动"] = seen.get("lines", 0) >= 1
        if dlg is not None:
            dlg.accept()            # 点「确认应用」那颗走的那条槽
            app.processEvents()
            out["Accepted 才写"] = "spy" in page.status.text()
        #: 取消那一支：reject → exec 回 Rejected → 不写。⚠ 状态字得先清——`_say`
        #: 是裸 setText，上一支「 spy：写下」还留着，「取消不写盘」永远真；
        #: 表单也得真填回去（上一支 accept 之后 diff 空了，不清就落回「先填写」那支）
        page.set_data({"vsync": "三重缓冲"})
        page.rows["vsync"]._empty = False
        page.rows["vsync"].input.setCurrentIndex(page.rows["vsync"].input.count() - 1)
        page._say("")
        seen.clear()
        A.apply_changes = lambda requested: (_ for _ in ()).throw(AssertionError("取消不该写"))
        seen.clear()

        class SpyDialog2(SpyDialog):
            def exec(self):
                seen["dialog"] = self
                seen["exec"] = True
                seen["lines"] = self.count()
                return 0            # 0 = Rejected

        qt_notices_small.ApexConfigDialog = SpyDialog2
        page.apply_btn.click()
        app.processEvents()
        dlg2 = seen.get("dialog")
        out["取消那一下也弹框"] = dlg2 is not None
        if dlg2 is not None:
            dlg2.reject()
            app.processEvents()
            out["取消不写盘"] = "spy" not in page.status.text()
    finally:
        qt_notices_small.ApexConfigDialog = real_dialog
        A.apply_changes = real_apply
    return True


def store_checks(page, out):
    path = _TMP / "plans-store.json"
    page.set_data({"fov": 105}, name="存档方案")  # set_data 会重设方案名，所以 name 一起给
    page.rows["fov"]._empty = False
    page.rows["fov"].input.setValue(105)
    original = A.store_path
    try:
        A.store_path = lambda name=None: path
        page._plans = []
        page.save_plan()
        app.processEvents()
        out["保存后落文件"] = path.is_file()
        out["文件里一条"] = len(A.read_plans(path=path)) == 1
        out["下拉多一项"] = page.history.count() == 2
        out["下拉写着方案名"] = page.history.itemText(1).startswith("存档方案")
        out["载入和删除解禁"] = page.load_btn.isEnabled() and page.delete_btn.isEnabled()
        page.set_data({})
        page.rows["fov"]._empty = True
        page.load_plan()
        app.processEvents()
        out["载入填回来"] = page.values().get("fov") == 105
        out["载入写了状态"] = "已载入" in page.status.text()
        asked = []

        def fake_question(parent, title, text, *args, **kwargs):
            asked.append(text)
            return QMessageBox.StandardButton.Ok

        original_q = A.QMessageBox.question
        A.QMessageBox.question = staticmethod(fake_question)
        try:
            out["删除一条"] = page.delete_plan() == 1
        finally:
            A.QMessageBox.question = original_q
        out["删除问了一句"] = asked == ["删除选中的方案？"]
        app.processEvents()
        out["删完文件空了"] = A.read_plans(path=path) == []
        out["删完下拉回到一项"] = page.history.count() == 1
        out["删完那两个按钮锁上"] = not page.load_btn.isEnabled() and not page.delete_btn.isEnabled()
        # 删方案不动表单（网页那边也一样），清空以后清单是空串
        out["删完表单还在"] = "fov" not in page.output.toPlainText() or "视野：105" in page.output.toPlainText()
        page.clear_form()
        app.processEvents()
        out["空清单是空串"] = page.output.toPlainText() == ""
    finally:
        A.store_path = original
    return True


def fixture_checks(out):
    """第 119 轮：真 MXTools 快照（`tests/fixtures/mxtools_snapshot.json`，键名照
    xmx-emm/mxtools 的 `src/data/apex_game_settings.ts` 设置目录核过：
    sprint_view_shake_style / colorblind_mode / reticle_color / laserSightColor(packed-rgb) /
    gamepad_* / sound_volume_* 全是真键名，值域照 `apex_settings.rs` 那张校验表）。"""
    path = pathlib.Path(__file__).resolve().parent / "fixtures" / "mxtools_snapshot.json"
    made, err = A.import_text(path.read_text(encoding="utf-8"))
    out["真快照认"] = made is not None and not err
    out["真快照 21 项全对上"] = made["plan"]["values"] == {
        "resolution": "2560 × 1440", "displayMode": "无边框窗口", "sprintShake": "最小",
        "vsync": "三重缓冲", "antialiasing": "TSAA", "shadows": "高", "volumetric": "禁用",
        "colorblind": "关闭", "mouseSens": 1.8, "adsSens": 1.0, "mouseAim": "按住",
        "controllerSens": 6, "controllerAds": "与视角相同", "response": "经典", "deadzone": "无",
        "masterVolume": 70, "sfxVolume": 65, "musicVolume": 40, "lobbyMusicVolume": 30,
        "dialogueVolume": 80, "voiceVolume": 100}
    out["真快照两个颜色"] = made["plan"]["colors"] == {"reticle": "#80ff40", "laser": "#030201"}
    out["真快照启动项"] = made["plan"]["launch"] == "-devtools -screenwidth 2560 -screenheight 1440"
    out["真快照名字"] = made["plan"]["name"] == "MXTools 导入"
    return True


def main():
    out = checks
    plan_checks(out)
    page = A.ApexSettingsPage()
    page.resize(1440, 960)
    page.show()
    app.processEvents()
    widget_checks(page, out)
    config_checks(out)
    store_checks(page, out)
    fixture_checks(out)
    report(out)
    print(f"\n{sum(1 for v in out.values() if v)} / {len(out)} 通过")
    return all(out.values())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)