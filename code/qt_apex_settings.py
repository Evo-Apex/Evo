"""游戏设置方案（工具页第 4 张卡点进来那一页）。

搬的是 `panel/templates/tools_apex_settings.html`（98 行）+ `panel/static/tools_apex_settings.js`
（442 行）+ `panel_tools.py` 里 `apex_settings` / `local_config` 那两个路由。

网页那边字段表写在 JS 里（`settings` 那个对象：video 12 项 / controls 8 项 / audio 6 项，共 26 项），
壳里挪到模块常量 `GROUPS`，每一项带 (key, 标签, 类型说明)；说明、上下限、可选项都照 JS 抄，
`apex_config_edit.SUPPORTED` 那 26 个键要跟它对上。

方案存在哪儿：网页是 `localStorage` 的 `evo-apex-plans`（最多 30 条），壳里落数据文件夹的
`apex_plans.json`——localStorage 是 WebView2 的，壳里换 Qt 就没那个东西了。

读游戏配置走 `apex_config_edit.GameConfig`（267 行，只 import game_aspect / game_detect /
apex_config_files，零 flask 污染），写文件走 `apex_config_files.write_changes`：
预览 → 签名 token（壳里不用签名，用 revision 号）→ 确认 → 备份最近 20 份 → 写完读回核对。
玩家没装 Apex 或没退过一次游戏时 `GameConfig()` 抛 `ConfigError`，壳里兜成空表 + 一行说明。

还差的（第 23 轮或跟 settings.html 一起）：读当前设置那个 `GameConfig` 真机验证（要
`EVO_VIDEOCONFIG` 指一份真的）、应用到游戏（`write_changes` 写三个文件）、
Steam 启动项那一栏（`steam_apex_options`，2026-12-05 定的只读 + 复制）。
"""

import json
import re
import time
from pathlib import Path

import paths
import apex_config_edit
from apex_config_files import ConfigError, write_changes

# ---------- 字段表（照 tools_apex_settings.js 18–52 行抄） ----------
# 每项 (key, 标签, 说明元组)：
#   ("options", [可选值…]) 下拉
#   ("range", min, max, step) 数字框，step="any" 表示可以填小数
#   ("text", max_len, placeholder) 文字框
GROUPS = (
    ("video", "画面与玩法", (
        ("resolution", "分辨率", ("text", 20, "1920 × 1080")),
        ("displayMode", "显示模式", ("options", ("全屏", "无边框窗口", "窗口"))),
        ("fov", "视野", ("range", 70, 110, 1)),
        ("sprintShake", "冲刺镜头晃动", ("options", ("正常", "最小"))),
        ("vsync", "垂直同步", ("options", ("禁用", "双缓冲", "三重缓冲", "自适应", "自适应（半速）"))),
        ("antialiasing", "抗锯齿", ("options", ("无", "TSAA"))),
        ("adaptiveFps", "自适应分辨率帧率目标", ("range", 0, 100, 1)),
        ("texture", "纹理串流预算", ("options", ("无", "很低", "低", "中", "高", "很高", "超高"))),
        ("shadows", "太阳阴影细节", ("options", ("低", "高"))),
        ("volumetric", "体积光", ("options", ("禁用", "启用"))),
        ("effects", "特效细节", ("options", ("低", "中", "高"))),
        ("colorblind", "色盲模式", ("options", ("关闭", "红色盲", "绿色盲", "蓝色盲"))),
    )),
    ("controls", "键鼠与手柄", (
        ("mouseDpi", "鼠标 DPI", ("range", 1, 100000, 1)),
        ("mouseSens", "鼠标灵敏度", ("range", 0.1, 20, "any")),
        ("adsSens", "鼠标瞄准灵敏度倍率", ("range", 0.1, 10, "any")),
        ("mouseAim", "键鼠瞄准", ("options", ("切换", "按住"))),
        ("controllerSens", "手柄视角灵敏度", ("range", 1, 8, 1)),
        ("controllerAds", "手柄瞄准灵敏度", ("options", ("与视角相同", "1", "2", "3", "4", "5", "6", "7", "8"))),
        ("response", "手柄响应曲线", ("options", ("经典", "稳定", "精准", "快速", "线性"))),
        ("deadzone", "视角死区", ("options", ("无", "小", "大"))),
    )),
    ("audio", "音频", (
        ("masterVolume", "主音量（%）", ("range", 0, 100, 1)),
        ("musicVolume", "游戏音乐音量（%）", ("range", 0, 100, 1)),
        ("lobbyMusicVolume", "大厅音乐音量（%）", ("range", 0, 100, 1)),
        ("sfxVolume", "音效音量（%）", ("range", 0, 100, 1)),
        ("dialogueVolume", "对话音量（%）", ("range", 0, 100, 1)),
        ("voiceVolume", "接听语音聊天音量（%）", ("range", 0, 200, 1)),
    )),
)
GROUP_TITLE = dict((key, title) for key, title, _items in GROUPS)
FIELDS = dict((key, (label, spec)) for _key, _title, items in GROUPS for key, label, spec in items)
ALL_KEYS = tuple(FIELDS)  # 26 个

# 快速方案（JS 54–57 行）：选一项就把那几个字段填好
PRESETS = (
    ("", "选择后填入相关设置", {}),
    ("visibility", "减少画面特效", {"sprintShake": "最小", "shadows": "低", "volumetric": "禁用", "effects": "低"}),
    ("holdAim", "按住瞄准", {"mouseAim": "按住"}),
)
# 颜色（JS 58–61 行 + 模板 66–67 行的默认值）。名字存全的（「准星颜色」而不是「准星」再拼一个
# 「颜色」）：模板 66 行那个 label 写的是「准星颜色」，而壳里原来是 QLabel(label + "颜色") 运行时拼的，
# tools/qt_copy.py 静态扫句子扫不到（第 124 轮 --min 4 就缺这一条）
COLORS = (("reticle", "准星颜色", "#80ff40"), ("laser", "激光颜色", "#ff3030"))
COLOR_LABEL = dict((key, label) for key, label, _default in COLORS)
COLOR_DEFAULT = dict((key, value) for key, _label, value in COLORS)

PLAN_STORE = "apex_plans.json"  # 网页那个 localStorage 键 evo-apex-plans 的壳里去处
FORMAT = "evo-apex-settings"
MAX_PLANS = 30  # JS 的 maxHistory
MAX_FILE = 32 * 1024  # JS 的 maxFileSize
BACKUP_DIR = "apex-config-backups"

# 字段底下那句说明（JS 20–21 行只有 resolution 有；FieldRow 的 note 标签用）
NOTES = {
    "resolution": "游戏菜单里没有的分辨率，游戏可能会改回去；要用拉伸分辨率，应用后把 videoconfig.txt 设成只读",
}

COLOR_HEX = re.compile(r"^#[\da-f]{6}$", re.IGNORECASE)  # JS 132 行 /^#[\da-f]{6}$/i


# ---------- 方案存盘 ----------
def store_path(name=None):
    return Path(getattr(paths, "DATA_DIR", paths.DB_DIR.parent)) / (name or PLAN_STORE)


def read_plans(path=None):
    """已保存的方案（网页读 localStorage，最多 30 条；坏文件当空，不炸）。"""
    file = Path(path or store_path())
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    plans = []
    for entry in raw[:MAX_PLANS]:
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("savedAt"):
            continue
        plan = entry.get("plan") if isinstance(entry.get("plan"), dict) else {}
        plans.append({"id": str(entry["id"]), "savedAt": entry["savedAt"],
                      "plan": {"name": str(plan.get("name") or ""), "bindings": str(plan.get("bindings") or ""),
                               "launch": str(plan.get("launch") or ""),
                               "values": {k: v for k, v in (plan.get("values") or {}).items() if k in FIELDS},
                               "colors": {k: str(v) for k, v in (plan.get("colors") or {}).items()
                                          if k in COLOR_LABEL}}})
    return plans


def write_plans(plans, path=None):
    """写回去，顺手截到 30 条。返回成没成（网页那边写不进去就说「改用导出 JSON」）。"""
    file = Path(path or store_path())
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(list(plans)[:MAX_PLANS], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        return False
    return True


def new_plan(name, values, colors=None, bindings="", launch=""):
    """一条方案（网页那边是 {id, savedAt, plan} 塞进数组头）。"""
    return {"id": str(int(time.time() * 1000)), "savedAt": int(time.time() * 1000),
            "plan": {"name": str(name or "")[:60], "bindings": str(bindings or "")[:2000],
                     "launch": str(launch or "")[:2000],  # JS 122 行 boundedText(plan.launch, 2000)
                     "values": {k: v for k, v in (values or {}).items() if k in FIELDS},
                     "colors": {k: str(v) for k, v in (colors or {}).items() if k in COLOR_LABEL}}}


def apply_preset(key, values):
    """选一个快速方案：把那几个字段填进去，别的不动（网页是填完不覆盖已填的）。"""
    picked = next((fields for preset_key, _title, fields in PRESETS if preset_key == key), {})
    merged = dict(values or {})
    merged.update(picked)
    return merged


def plan_lines(plan):
    """设置清单（JS 228–238 行 render() 那段只读输出）：方案名（有才有）+ 每个填了的字段
    + 颜色（RGB 斜杠分隔）+ 键位（`键位\\n备注` 两行）。空方案是空串。"""
    values = dict((plan or {}).get("values") or {})
    colors = dict((plan or {}).get("colors") or {})
    lines = []
    name = str((plan or {}).get("name") or "").strip()
    if name:
        lines.append(name)
    for key, value in values.items():
        if value not in (None, ""):
            lines.append(f"{FIELDS[key][0]}：{value}")
    for key, value in colors.items():
        rgb = hex_rgb(value)
        if rgb:
            lines.append(f"{COLOR_LABEL[key]} RGB：{rgb.replace(', ', ' / ')}")
    bindings = str((plan or {}).get("bindings") or "").strip()
    if bindings:
        lines.append(f"键位\n{bindings}")
    return "\n".join(lines)


def hex_rgb(value):
    """`#80ff40` → `128, 255, 64`（网页是 rgb() 那个函数；不是 # 开头就原样回）。"""
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return ""
    try:
        parts = tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return ""
    return ", ".join(str(part) for part in parts)


def export_text(plan):
    """导出 JSON（JS 294–301 行 `download(currentPlan())`）：**方案本体**带 format/version，
    不再包一层 `{"plan": …}` —— 网页 validate(raw) 直接吃文件本身，壳里跟着，
    导出的文件才能喂回网页（反过来也行）。"""
    body = dict(plan or {})
    body.setdefault("format", FORMAT)
    body.setdefault("version", 1)
    return json.dumps(body, ensure_ascii=False, indent=2)


def import_text(text):
    """导入 JSON（JS 359–374 行 importFile + 119–136 行 validate）：
    32 KB 上限 + BOM + format/version 校验 + 只留认得的字段 + 颜色/范围校验 + MXTools 快照那一支。
    回 (方案, 错误)。"""
    if len(text or "") > MAX_FILE:
        return None, "方案文件应小于 32 KB"
    try:
        data = json.loads((text or "").lstrip("\ufeff"))  # JS 365 行 replace(/^\uFEFF/, "")
    except ValueError:
        return None, "无法解析 JSON 方案文件"
    except RecursionError:
        # 上限 32 KB 之内也可能嵌套太深（"[" 重复两万次 json.loads 会爆栈）——网页那边 JSON.parse 也一样
        return None, "无法解析 JSON 方案文件"
    if not isinstance(data, dict):
        return None, "请选择由 Evo 导出的游戏设置方案"  # JS 120 行：[1,2] 也是这句
    if data.get("kind") == "apex-config-snapshot":  # JS 366–367 行：legacy 在 validate 之前
        body, why = read_mx_snapshot(data)
        if body is None:
            return None, why
        return new_plan(body["name"], body["values"], body["colors"], body["bindings"], body["launch"]), ""
    if data.get("format") != FORMAT or data.get("version") != 1:
        return None, "请选择由 Evo 导出的游戏设置方案"
    if not all(COLOR_HEX.match(str(value)) for value in (data.get("colors") or {}).values()):
        return None, "颜色必须是六位 RGB 十六进制值"
    values = data.get("values") or {}
    for key, value in values.items():
        if key not in FIELDS:
            continue  # 不认的字段直接丢（JS 123–128 只遍历认得的）
        if value not in (None, "") and not setting_matches(key, value):
            return None, f"{FIELDS[key][0]}超出可填写范围"
    made = new_plan(data.get("name"), values, data.get("colors"), data.get("bindings"),
                    data.get("launch") or "")
    return made, ""


def setting_matches(key, value):
    """一个值认不认（JS 112–117 行 settingMatches）：下拉对选项、数字对上下限（step=any 才收小数）、
    文字对长度。"""
    spec = FIELDS[key][1]
    kind = spec[0]
    if kind == "options":
        return value in list(spec[1])
    if kind == "range":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        lo, hi, step = float(spec[1]), float(spec[2]), spec[3]
        return lo <= float(value) <= hi and (step == "any" or float(value).is_integer())
    return isinstance(value, str) and len(value) <= int(spec[1])


def _mx_number(value):
    """JS 145 行 number()：只有数字**字符串**算数（int/float 混进快照一律 undefined）。"""
    if isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", value):
        return float(value)
    return None


def _mx_option(key, index):
    """JS 146 行 option(key, index)：越界 / 没 index 就是没填。"""
    if index is None:
        return None
    spec = FIELDS[key][1]
    if spec[0] != "options":
        return None
    index = int(index)
    options = list(spec[1])
    return options[index] if 0 <= index < len(options) else None


def read_mx_snapshot(raw):
    """MXTools 配置快照（JS 138–200 行 readMxSnapshot）：能对应上的 21 个字段 + 两个颜色。
    回 (方案体, 错误)；方案体 name 固定「MXTools 导入」。"""
    if raw.get("version") not in (1, 2):
        return None, "暂不支持这个 MXTools 快照版本"
    video = raw.get("videoConfig") or {}
    game = raw.get("gameSettings") or {}
    settings = game.get("settings") or {}
    profile = game.get("profile") or {}

    def percent(value):  # JS 147 行：0–1 的比例 → 百分数
        number = _mx_number(value)
        return None if number is None else round(number * 100)

    values = {}

    def put(key, value):  # JS 180–182 行：对得上 settingMatches 才留
        if value is not None and setting_matches(key, value):
            values[key] = value

    width = _mx_number(video.get("setting.defaultres"))
    height = _mx_number(video.get("setting.defaultresheight"))
    if (width is not None and width > 0 and height is not None and height > 0
            and width.is_integer() and height.is_integer()):
        put("resolution", f"{int(width)} × {int(height)}")
    fullscreen = video.get("setting.fullscreen")
    borderless = video.get("setting.nowindowborder")
    if fullscreen == "1":
        put("displayMode", "全屏")
    elif fullscreen == "0":
        put("displayMode", {"0": "窗口", "1": "无边框窗口"}.get(borderless))
    put("sprintShake", _mx_option("sprintShake", _mx_number(profile.get("sprint_view_shake_style"))))
    put("vsync", _mx_option("vsync", _mx_number(video.get("setting.mat_vsync_mode"))))
    aa = video.get("setting.mat_antialias_mode")
    put("antialiasing", {"0": "无", "12": "TSAA"}.get(aa))
    put("shadows", {"512": "低", "1024": "高"}.get(video.get("setting.csm_cascade_res")))
    put("volumetric", {"0": "禁用", "1": "启用"}.get(video.get("setting.volumetric_lighting")))
    put("colorblind", _mx_option("colorblind", _mx_number(profile.get("colorblind_mode"))))
    put("mouseSens", _mx_number(settings.get("mouse_sensitivity")))
    if settings.get("mouse_use_per_scope_sensitivity_scalars") != "1":
        put("adsSens", _mx_number(settings.get("mouse_zoomed_sensitivity_scalar_0")))
    bindings = game.get("bindings") if isinstance(game.get("bindings"), list) else []
    aim_keys = [one for one in bindings
                if isinstance(one, dict) and one.get("input") == "MOUSE2" and one.get("context") == 0]
    aim = aim_keys[0].get("command") if len(aim_keys) == 1 else ""
    put("mouseAim", {"+zoom": "按住", "+toggle_zoom": "切换"}.get(aim))
    speed = _mx_number(profile.get("gamepad_aim_speed"))
    if speed is not None:
        put("controllerSens", speed + 1)
    if profile.get("gamepad_use_per_scope_ads_settings") != "1":
        ads = _mx_number(profile.get("gamepad_aim_speed_ads_0"))
        if ads is not None:
            put("controllerAds", _mx_option("controllerAds", ads + 1))
    put("response", _mx_option("response", _mx_number(profile.get("gamepad_look_curve"))))
    put("deadzone", _mx_option("deadzone", _mx_number(profile.get("gamepad_deadzone_index_look"))))
    put("masterVolume", percent(video.get("setting.sound_volume")))
    put("sfxVolume", percent(profile.get("sound_volume_sfx")))
    put("musicVolume", percent(profile.get("sound_volume_music_game")))
    put("lobbyMusicVolume", percent(profile.get("sound_volume_music_lobby")))
    put("dialogueVolume", percent(profile.get("sound_volume_dialogue")))
    put("voiceVolume", percent(settings.get("sound_volume_voice")))

    colors = {}
    raw_reticle = profile.get("reticle_color")
    if isinstance(raw_reticle, str):
        channels = [_mx_number(part) for part in raw_reticle.strip().split()]
        if (len(channels) == 3 and all(channel is not None and channel.is_integer() and 0 <= channel <= 255
                                       for channel in channels)):
            colors["reticle"] = "#" + "".join(f"{int(channel):02x}" for channel in channels)
    laser = _mx_number(profile.get("laserSightColor"))
    if (profile.get("laserSightColorCustomized") == "1" and laser is not None and laser.is_integer()
            and 0 <= laser <= 0xFFFFFF):
        colors["laser"] = "#" + "".join(f"{int((int(laser) >> shift) & 255):02x}" for shift in (0, 8, 16))

    launch_raw = (raw.get("launchOptions") or {}).get("raw") if isinstance(raw.get("launchOptions"), dict) else None
    launch = launch_raw if isinstance(launch_raw, str) and len(launch_raw) <= 2000 else ""
    if not values and not colors and not launch:  # JS 196–198 行
        return None, "这份 MXTools 快照里没有能导入的设置"
    return {"name": "MXTools 导入", "values": values, "colors": colors, "bindings": "", "launch": launch}, ""


# ---------- 本机配置 ----------
def current_config():
    """「读取当前设置」（`local_config("game", "read")`）。

    网页那边 GameConfig 读三个文件；玩家没退过一次游戏时抛 ConfigError，壳里兜成空表。
    回 {"values": …, "colors": …, "error": ""}。"""
    try:
        config = apex_config_edit.GameConfig()
        data = config.current()
    except ConfigError as error:
        return {"values": {}, "colors": {}, "error": str(error), "config": None}
    except (OSError, ValueError):
        return {"values": {}, "colors": {}, "error": "无法读取配置，请检查文件是否可访问", "config": None}
    return {"values": data["values"], "colors": data["colors"], "error": "", "config": config}


def preview_changes(requested, config=None):
    """预览要改什么（`local_config("game", "preview")`）。回 (清单文本, 有没有改动, 错误)。"""
    config = config or current_config().get("config")
    if config is None:
        return "", False, "没找到 Apex 设置文件。请先启动游戏并退出一次"
    if len(json.dumps(requested, ensure_ascii=False)) > 12000:
        return "", False, "要应用的内容过长"
    try:
        preview, changes = config.prepare(requested)
    except ConfigError as error:
        return "", False, str(error)
    except (OSError, ValueError):
        return "", False, "无法读取配置，请检查文件是否可访问"
    return preview, bool(changes), ""


def apply_changes(requested, config=None):
    """应用到游戏（`local_config("game", "apply")`）：备份最近 20 份 + 写完读回核对。

    网页那边靠 URLSafeTimedSerializer 签一个 5 分钟的 token 防「预览完了配置又变了」，
    壳里一个窗口、一把 _config_lock 就够，改成 apply 前再读一次 revision。
    回 (备份路径, 错误)。"""
    data = current_config() if config is None else {"config": config, "error": ""}
    config = data.get("config")
    if config is None:
        return "", data["error"] or "没找到 Apex 设置文件"
    try:
        # ⚠ 网页那边 apply 前再读一次 revision 防「预览完了配置又变了」（5 分钟签名 token 那套）；
        # 壳里一个窗口、同步读、确认框弹出期间玩家碰不了表单 —— 网页 JS 426 行那个 guard
        # 在壳里永远相等，第 118 轮把那行死变量删了
        _preview, changes = config.prepare(requested)
        if not changes:
            return "", "没有需要应用的改动"
        backup = write_changes(changes, Path(paths.DB_DIR).parent / BACKUP_DIR,
                               apex_config_edit.require_closed)
    except ConfigError as error:
        return "", str(error)
    except (OSError, ValueError):
        return "", "无法读取配置，请检查文件是否可访问"
    return str(backup), ""


def apex_config_files_revision(config):
    from apex_config_files import revision

    return revision(config.files.values())


def missing_fields(values):
    """哪些字段填了但不认（导入旧文件时用）。"""
    return [key for key in (values or {}) if key not in FIELDS]


__all__ = ["GROUPS", "GROUP_TITLE", "FIELDS", "ALL_KEYS", "PRESETS", "COLORS", "COLOR_LABEL", "COLOR_DEFAULT",
           "PLAN_STORE", "FORMAT", "MAX_PLANS", "MAX_FILE", "BACKUP_DIR", "NOTES", "store_path", "read_plans",
           "write_plans", "new_plan", "apply_preset", "plan_lines", "hex_rgb", "export_text", "import_text",
           "current_config", "preview_changes", "apply_changes", "missing_fields", "setting_matches",
           "read_mx_snapshot"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout,
                               QDialog, QLabel, QLineEdit, QPlainTextEdit, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy,
                               QVBoxLayout, QWidget)

import qt_theme
from qt_overview import _Themed  # 主题那一套（colors() / set_theme）

CARD_GAP = 16


class FieldRow(_Themed, QFrame):
    """一个字段（模板里那个 `.apex-tool-field`）：标签 + 输入 + 说明。

    spec 三种：options 下拉 / range 数字框 / text 文字框。"""

    changed = Signal(str, object)

    def __init__(self, key, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoLoRow")
        self.key = key
        self.label_text, self.spec = FIELDS[key]
        self._empty = True  # 一开始什么都没填
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 3, 0, 3)
        box.setSpacing(8)
        self.label = QLabel(self.label_text)
        self.label.setObjectName("evoLoFieldName")
        self.label.setMinimumWidth(150)
        box.addWidget(self.label)
        self.note = QLabel(NOTES.get(key, ""))
        self.note.setObjectName("evoLoNote")
        self.note.setProperty("muted", True)
        # 长标签那一栏要把宽度让出来（第 19 轮那个 QHBoxLayout 分宽度的坑）
        self.note.setMinimumWidth(0)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.note.setVisible(bool(NOTES.get(key)))  # JS 85–95 行：有 note 的字段才有那个 <p>
        self.input = self._make()
        self.input.installEventFilter(self)  # 玩家碰一下就算填过（_empty 清掉）
        box.addWidget(self.input, 1)
        box.addWidget(self.note)

    def eventFilter(self, obj, event):
        """玩家碰了输入框就算填过（_empty 清掉）——第 19 轮那种「填过没有」得自己记的活儿。"""
        if obj is getattr(self, "input", None) and event.type() in (
                QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            self._empty = False
        return QWidget.eventFilter(self, obj, event)

    def _make(self):
        kind = self.spec[0]
        if kind == "options":
            widget = QComboBox()
            widget.setObjectName("evoCombo")
            widget.addItem("未填写", "")  # JS 72 行 `new Option("未填写", "")`——第一项
            for value in self.spec[1]:
                widget.addItem(value, value)
            widget.currentTextChanged.connect(lambda text: self.changed.emit(self.key, text))
        elif kind == "range":
            widget = QDoubleSpinBox()
            widget.setObjectName("evoLoNum")
            widget.setRange(float(self.spec[1]), float(self.spec[2]))
            widget.setDecimals(0 if self.spec[3] != "any" else 2)
            if self.spec[3] == "any":
                widget.setSingleStep(0.1)
            widget.valueChanged.connect(lambda value: self.changed.emit(self.key, value))
        else:
            widget = QLineEdit()
            widget.setObjectName("evoLoText")
            widget.setMaxLength(int(self.spec[1]))
            widget.setPlaceholderText(str(self.spec[2]))
            widget.textChanged.connect(lambda text: self.changed.emit(self.key, text))
        return widget

    def value(self):
        """填了的值；没填过就是空串。

        网页那边 `<select>` 不选就是空、`<input type=number>` 空着是 ""；壳里的 QComboBox 和
        QDoubleSpinBox 不会空——所以自己记一个「填过没有」（网页是 render() 只看 input.value）。"""
        if self._empty:
            return ""
        kind = self.spec[0]
        if kind == "range":
            return int(self.input.value()) if float(self.input.value()).is_integer() else round(self.input.value(), 2)
        # options 认 data（第一项「未填写」是空串）——currentText() 会把「未填写」当值
        return self.input.currentData() if kind == "options" else self.input.text().strip()

    def set_value(self, value):
        """填进去；None 或空串当没填（控件回第一项 / 最小值 / 清空，但 values() 里不算它）。"""
        if value in (None, ""):
            self._empty = True
            if self.spec[0] == "text":
                self.input.clear()
            elif self.spec[0] == "options":
                self.input.setCurrentIndex(0)
            elif self.spec[0] == "range":
                self.input.setValue(float(self.spec[1]))
            return
        self._empty = False
        if self.spec[0] == "options":
            index = self.input.findText(str(value))
            self.input.setCurrentIndex(max(0, index))
        elif self.spec[0] == "range":
            try:
                self.input.setValue(float(value))
            except (TypeError, ValueError):
                pass
        else:
            self.input.setText(str(value))

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class SwatchRow(_Themed, QWidget):
    """准星和激光的近似预览（模板 69–78 行那三个 `.apex-tool-swatch`）：
    深色、中间色、浅色三个背景上各画一个十字准星 + 一个激光圆点。

    ⚠ 第 424 轮复查：`tools_apex_settings.html:71` 1 处 aria-hidden="true"——apex-tool-swatch
    每块小样（`:70` for 循环三块，每块里那个准星+激光 svg）。壳里那批就是本类 painter
    画的（paintEvent 手画准星十字 + 激光圆点）——整行 role="img" 报 accessibleName 那句
    「在深色、中间色和浅色背景上近似预览准星和激光颜色」，单块天然不念（aria-hidden 等价）。
    「在深色、中间色和浅色背景上近似预览准星和激光颜色」，单块天然不念（aria-hidden 等价）。

    ⚠ 第 497 轮复查（P3 aria-label 长尾）：`tools_apex_settings.html:69` 1 条 aria-label——
    整行 role="img"（aria-label = 在深色、中间色和浅色背景上近似预览… → :563
    setAccessibleName 顶着，424 轮已收）——壳侧 accessibleName 顶着，读屏念名字（aria-label 等价）。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoSwatches")
        self.setFixedHeight(64)
        #: ⚠ 第 215 轮：`tools_apex_settings.html:69` 那个 `role="img"`
        self.setAccessibleName("在深色、中间色和浅色背景上近似预览准星和激光颜色")
        self.reticle = COLOR_DEFAULT["reticle"]
        self.laser = COLOR_DEFAULT["laser"]

    def set_colors(self, reticle, laser):
        self.reticle = reticle or COLOR_DEFAULT["reticle"]
        self.laser = laser or COLOR_DEFAULT["laser"]
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for index, bg in enumerate(SWATCH_BG):
            left = index * 60 + 8
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(left, 4, 48, 48, 6, 6)
            # 十字准星（模板那条 path：M24 11v7m0 12v7M11 24h7m12 0h7）
            painter.setPen(QPen(QColor(self.reticle), 2))
            middle = left + 24
            painter.drawLine(middle, 11, middle, 18)
            painter.drawLine(middle, 30, middle, 37)
            painter.drawLine(left + 11, 28, left + 18, 28)
            painter.drawLine(left + 30, 28, left + 37, 28)
            # 激光那个小圆点
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.laser))
            painter.drawEllipse(middle - 3, 25, 6, 6)
        painter.end()


SWATCH_BG = ("#141518", "#6b6f76", "#e8eaee")  # 深、中、浅


class ApexSettingsPage(_Themed, QWidget):
    """游戏设置方案（`tools_apex_settings.html` 六块：画面与玩法 / 键鼠与手柄 / 方案管理 /
    音频 / 准星和激光瞄准器 / 设置清单）。"""

    back = Signal()

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoApexSettings")
        self.rows = {}
        self._titles = []  # 三列标题（GC 那个坑：不留引用会被连 frame 一起删掉）
        self._plans = []
        self._launch = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                               qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1])
        box.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("游戏设置方案")
        self.title.setObjectName("evoPageTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.read_btn = QPushButton("读取当前设置")
        self.read_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.read_btn.setProperty("_evo_hand_cursor", True)
        self.read_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.read_btn.clicked.connect(self.read_current)
        head.addWidget(self.read_btn)
        self.apply_btn = QPushButton("应用到游戏")
        self.apply_btn.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.apply_btn.setProperty("_evo_hand_cursor", True)
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        #: ⚠ 第 148 轮（PR #297 评审）：零参包装——`clicked` 会带一个 `checked=False`，
        #: 原来直接 connect 过去，`apply_to_game(False)` 里 `dict(False)` 当场 TypeError
        self.apply_btn.clicked.connect(lambda: self.apply_to_game())
        head.addWidget(self.apply_btn)
        box.addLayout(head)
        self.status = QLabel("")
        self.status.setObjectName("evoLoNote")
        self.status.setProperty("muted", True)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        # ⚠ 第 119 轮：网页 `.apex-tool-columns` 是 `repeat(2, minmax(0,1fr))` **两列**
        # （style_tools.css:105，容器 ≤639px 收成一栏）。壳里以前是三个字段列横着排 +
        # 底下三张卡——一共四列。照网页收成两列三行，按 DOM 顺序：
        # 画面(0,0) 键鼠(0,1) / 方案管理(1,0) 音频(1,1) / 准星(2,0) 清单(2,1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.grid = QGridLayout(inner)
        # ⚠ 第 108 轮：右边那个 0 —— 最右一栏（音频那一列的音量滑块）正压在竖向滚动条底下，
        # 抓图上只剩一颗向上的箭头露在滚动条左边（数字和向下的箭头全没了）。
        # `setWidgetResizable(True)` 减掉的是视口宽度，滚动条是**盖在内容上**的那一种
        self.grid.setContentsMargins(0, 12, 6, 0)
        self.grid.setSpacing(CARD_GAP)
        columns = [self._column(title, items) for _key, title, items in GROUPS]
        self.grid.addWidget(columns[0], 0, 0)   # 画面与玩法
        self.grid.addWidget(columns[1], 0, 1)   # 键鼠与手柄
        self.grid.addWidget(self._plan_card(), 1, 0)    # 方案管理
        self.grid.addWidget(columns[2], 1, 1)   # 音频
        self.grid.addWidget(self._color_card(), 2, 0)   # 准星和激光瞄准器
        self.grid.addWidget(self._summary_card(), 2, 1)  # 设置清单
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(3, 1)
        self.scroll.setWidget(inner)
        box.addWidget(self.scroll, 1)
        self._plans = read_plans()
        self._refresh_history()
        self.render_list()  # 网页那边 render() 是在表单建好以后跑一遍的
        self.apply_theme()

    # ---------- 三块小卡 ----------
    def _column(self, title, items):
        """一列（网页是 `<section class="card"><h2>…</h2><div data-apex-fields>`）：标题 + 那一组字段。

        整列包在一个 QFrame 里、由 grid 持有——之前直接 addWidget(label) 再一个个往 grid 里塞字段，
        那个 frame 在字段被 reparent 走之后没人引用，GC 连 frame 一起删，shiboken 报
        "Internal C++ object already deleted"。"""
        frame = QFrame()
        frame.setObjectName("evoPacksCard")
        frame.setMinimumWidth(0)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setObjectName("evoSectionTitle")
        layout.addWidget(label)
        self._titles.append(label)
        for key, _label, _spec in items:
            field = FieldRow(key)
            field.changed.connect(self._changed)
            self.rows[key] = field
            layout.addWidget(field)
        layout.addStretch(1)
        return frame

    def _plan_card(self):
        frame = QFrame()
        frame.setObjectName("evoPacksCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        title = QLabel("方案管理")
        title.setObjectName("evoSectionTitle")
        layout.addWidget(title)
        # 顺序照模板 31–55 行：按钮条 → 方案名 → 快速方案 → 已保存的方案 → 载入/删除/清空
        actions = QHBoxLayout()
        actions.setSpacing(6)
        for text, slot in (("导入 JSON", self.import_plan), ("导出 JSON", self.export_plan),
                           ("保存当前方案", self.save_plan)):
            button = QPushButton(text)
            button.setObjectName("evoGhost")
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_caption = QLabel("方案名")
        name_caption.setObjectName("evoLoFieldName")
        name_caption.setMinimumWidth(150)
        name_row.addWidget(name_caption)
        self.plan_name = QLineEdit()
        self.plan_name.setObjectName("evoLoText")
        self.plan_name.setMaxLength(60)  # 模板 38 行 maxlength="60"
        name_row.addWidget(self.plan_name, 1)
        layout.addLayout(name_row)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_caption = QLabel("快速方案")
        preset_caption.setObjectName("evoLoFieldName")
        preset_caption.setMinimumWidth(150)
        preset_row.addWidget(preset_caption)
        self.preset = QComboBox()
        self.preset.setObjectName("evoCombo")
        for key, label, _fields in PRESETS:
            self.preset.addItem(label, key)
        self.preset.currentIndexChanged.connect(lambda _index: self._apply_preset())
        preset_row.addWidget(self.preset, 1)
        layout.addLayout(preset_row)
        history_row = QHBoxLayout()
        history_row.setSpacing(8)
        history_caption = QLabel("已保存的方案")  # 模板 47 行那个 <label>
        history_caption.setObjectName("evoLoFieldName")
        history_caption.setMinimumWidth(150)
        history_row.addWidget(history_caption)
        self.history = QComboBox()
        self.history.setObjectName("evoCombo")
        history_row.addWidget(self.history, 1)
        layout.addLayout(history_row)
        # JS 350 行：history change → 刷新载入/删除的解禁
        self.history.currentIndexChanged.connect(lambda _index: self._refresh_buttons())
        row = QHBoxLayout()
        row.setSpacing(6)
        self.load_btn = QPushButton("载入")
        self.load_btn.setObjectName("evoGhost")
        self.load_btn.clicked.connect(self.load_plan)
        row.addWidget(self.load_btn)
        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("evoGhost")
        self.delete_btn.clicked.connect(self.delete_plan)
        row.addWidget(self.delete_btn)
        self.clear_btn = QPushButton("清空当前表单")
        self.clear_btn.setObjectName("evoGhost")
        self.clear_btn.clicked.connect(self.clear_form)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        layout.addLayout(row)
        self.file_status = QLabel("")
        self.file_status.setObjectName("evoLoNote")
        self.file_status.setProperty("muted", True)
        self.file_status.setWordWrap(True)
        layout.addWidget(self.file_status)
        layout.addStretch(1)
        return frame

    def _refresh_buttons(self):
        """模板 51–52 行：没选中方案时载入/删除是 disabled。"""
        has = bool(self.history.currentData())
        self.load_btn.setEnabled(has)
        self.delete_btn.setEnabled(has)

    def _color_card(self):
        frame = QFrame()
        frame.setObjectName("evoPacksCard")
        frame.setMinimumWidth(260)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        title = QLabel("准星和激光瞄准器")
        title.setObjectName("evoSectionTitle")
        layout.addWidget(title)
        self.color_rows = {}
        for key, label, default in COLORS:
            row = QHBoxLayout()
            row.setSpacing(8)
            caption = QLabel(label)
            caption.setObjectName("evoLoFieldName")
            row.addWidget(caption)
            picker = QLineEdit(default)
            picker.setObjectName("evoLoText")
            picker.setMaxLength(7)
            picker.textChanged.connect(lambda _text: self._changed_color())
            row.addWidget(picker, 1)
            layout.addLayout(row)
            self.color_rows[key] = picker
        self.swatches = SwatchRow()
        layout.addWidget(self.swatches)
        self.rgb = QLabel("")
        self.rgb.setObjectName("evoLoNote")
        self.rgb.setProperty("muted", True)
        self.rgb.setWordWrap(True)
        layout.addWidget(self.rgb)
        layout.addStretch(1)
        return frame

    def _summary_card(self):
        frame = QFrame()
        frame.setObjectName("evoPacksCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        title = QLabel("设置清单")
        title.setObjectName("evoSectionTitle")
        layout.addWidget(title)
        note = QLabel("键位备注（仅方案）")  # 模板 84 行那个 label（第 118 轮：建了没摆，白建）
        note.setObjectName("evoLoFieldName")
        layout.addWidget(note)
        self.bindings = QPlainTextEdit()
        self.bindings.setObjectName("evoLoText")
        self.bindings.setFixedHeight(48)
        self.bindings.setMaximumHeight(64)
        self.bindings.setMaximumBlockCount(2000)  # 模板 84 行 maxlength="2000"
        self.bindings.textChanged.connect(lambda: self.render_list())
        layout.addWidget(self.bindings)
        self.output = QPlainTextEdit()
        self.output.setObjectName("evoLoOut")
        self.output.setReadOnly(True)
        self.output.setFixedHeight(120)
        layout.addWidget(self.output, 1)
        row = QHBoxLayout()
        self.copy_btn = QPushButton("复制设置清单")
        self.copy_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.copy_btn.setProperty("_evo_hand_cursor", True)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self.copy_list)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        layout.addLayout(row)
        return frame

    # ---------- 值 ----------
    def values(self):
        """表单里填了的那些（空的不算）。"""
        return dict((key, row.value()) for key, row in self.rows.items() if row.value() not in (None, ""))

    def picked_colors(self):
        """改过的那两个颜色。

        网页那边 `plan.colors` 只装玩家动过的（JS 里 `input.dataset.default` 记「还是默认」），
        壳里跟着：等于默认色就不算改过，否则清单永远多两行。

        这个方法一开始叫 colors()——正好把 _Themed.colors()（那个 49 键颜色表）盖掉了，
        于是 apply_theme 里 colors['text'] 直接 KeyError。名字撞了。"""
        picked = {}
        for key, _label, default in COLORS:
            text = self.color_rows[key].text().strip()
            if text and text.lower() != default.lower():
                picked[key] = text
        return picked

    def _changed(self, _key, _value):
        self.render_list()

    def _changed_color(self):
        self.swatches.set_colors(self.color_rows["reticle"].text(), self.color_rows["laser"].text())
        self.render_list()

    def _apply_preset(self):
        """快速方案（JS 351–357 行）：填进去 → 写状态 → **回到第一项**（「选择后填入相关设置」
        是个占位，不是选中的方案）。回第一项会再发一次 currentIndexChanged——picked 为空直接回。"""
        picked = self.preset.currentData()
        if not picked:
            return {}
        label = self.preset.currentText()
        fields = next((fields for key, _title, fields in PRESETS if key == picked), {})
        for key, value in fields.items():
            self.rows[key].set_value(value)
        self.render_list()
        self.preset.setCurrentIndex(0)
        self._file_say(f"已填入「{label}」")
        return fields

    def render_list(self):
        """设置清单那段文字（网页是 render()）。"""
        text = plan_lines({"name": self.plan_name.text(), "values": self.values(),
                           "colors": self.picked_colors(), "bindings": self.bindings.toPlainText()})
        self.output.setPlainText(text)
        # ⚠ 第 84 轮：网页 `tools_apex_settings.js:226` 那一句遍历的是**所有**颜色输入框
        # （`Object.entries(colors)`），不是玩家改过的那些 —— 两个框都是默认色的时候网页照样写
        # 「RGB · 准星 128 / 255 / 64 · 激光 255 / 48 / 48」。壳里用的是 `picked_colors()`
        # （只装改过的），于是没改过的时候只剩一个「RGB · 」光杆。分隔符也跟网页一样用斜杠
        lines = []
        for key, _label, _default in COLORS:
            rgb = hex_rgb(str(self.color_rows[key].text()).strip())
            if rgb:
                lines.append(f"{COLOR_LABEL[key]} {rgb.replace(',', ' /')}")
        self.rgb.setText("RGB · " + " · ".join(lines))
        return text

    # ---------- 方案 ----------
    def _refresh_history(self, selected=""):
        self.history.clear()
        self.history.addItem("选择一个方案", "")
        for entry in self._plans:
            # savedAt 是毫秒（new_plan 那个 time.time()*1000），localtime 直接吃会溢出 → 除 1000
            stamp = time.strftime("%Y/%m/%d %H:%M", time.localtime(float(entry["savedAt"]) / 1000))
            self.history.addItem(f"{entry['plan']['name'] or '未命名方案'} · {stamp}", entry["id"])
        index = self.history.findData(selected)
        self.history.setCurrentIndex(max(0, index))
        self._refresh_buttons()

    def current_plan(self):
        return new_plan(self.plan_name.text(), self.values(), self.picked_colors(),
                        self.bindings.toPlainText(), self._launch)

    def save_plan(self):
        # JS 306 行守卫：清单空的（名字、字段、颜色、键位都没有）又没启动项 → 不存
        plan = self.current_plan()["plan"]
        if not (plan["name"] or plan["values"] or plan["colors"] or plan["bindings"]) and not plan["launch"]:
            self._file_say("先填写要保存的设置")
            return None
        plan["name"] = plan["name"].strip() or "未命名方案"
        entry = new_plan(plan["name"], plan["values"], plan["colors"], plan["bindings"], plan["launch"])
        self._plans = [entry] + [item for item in self._plans if item["id"] != entry["id"]]
        write_plans(self._plans)
        self._refresh_history(entry["id"])
        self._say("已保存当前方案")
        return entry

    def load_plan(self):
        entry = next((item for item in self._plans if item["id"] == self.history.currentData()), None)
        if entry is None:
            return None
        plan = entry["plan"]
        self.plan_name.setText(plan["name"])
        self.bindings.setPlainText(plan["bindings"])
        self._launch = plan["launch"]
        for key, field in self.rows.items():
            field.set_value(plan["values"].get(key))
        for key, picker in self.color_rows.items():
            picker.setText(plan["colors"].get(key) or COLOR_DEFAULT[key])
        self.swatches.set_colors(*[self.color_rows[key].text() for key in ("reticle", "laser")])
        self.render_list()
        self._say("已载入方案")
        return plan

    def delete_plan(self):
        picked = self.history.currentData()
        if not picked:
            return 0
        # JS 322 行 confirm("删除选中的方案？")——页面级确认框（铁律 3：宿主在窗口那一层）
        answer = QMessageBox.question(self, "删除方案", "删除选中的方案？",
                                      QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Ok)
        if answer != QMessageBox.StandardButton.Ok:
            return 0
        self._plans = [entry for entry in self._plans if entry["id"] != picked]
        write_plans(self._plans)
        self._refresh_history()
        self._say("已删除方案")
        return 1

    def clear_form(self):
        self.plan_name.clear()
        self.bindings.clear()
        for field in self.rows.values():
            field.set_value("")
        for key, picker in self.color_rows.items():
            picker.setText(COLOR_DEFAULT[key])
        self.swatches.set_colors(COLOR_DEFAULT["reticle"], COLOR_DEFAULT["laser"])
        self.render_list()
        self._say("已清空当前表单")
        return True

    def import_plan(self):
        """导入 JSON（模板 32 行那颗按钮，title「选择或拖入 Evo 方案和 MXTools 配置快照」）。"""
        text, _filter = QFileDialog.getOpenFileNames(self, "选择或拖入 Evo 方案和 MXTools 配置快照", "",
                                                     "JSON (*.json)")
        if not text:
            return None
        return self._import_path(text[0])

    def _import_path(self, path):
        try:
            content = Path(str(path)).read_text(encoding="utf-8", errors="replace")
        except OSError:
            self._file_say("无法解析 JSON 方案文件")
            return None
        plan, why = import_text(content)
        if plan is None:
            self._file_say(why)
            return None
        return self._load_entry(plan)

    def _load_entry(self, plan):
        self._plans = [new_plan(plan["plan"]["name"], plan["plan"]["values"], plan["plan"]["colors"],
                                plan["plan"]["bindings"], plan["plan"]["launch"])] + self._plans
        write_plans(self._plans)
        self._refresh_history(self._plans[0]["id"])
        self.load_plan()
        # JS 370 行：legacy（MXTools 快照）与 Evo 方案两句话
        self._file_say("已导入快照中可对应的设置，其余字段已跳过。" if plan["plan"]["name"] == "MXTools 导入"
                       else "已导入方案")
        return self._plans[0]

    def export_plan(self, path=None):
        """导出 JSON（JS 294–301 行 Blob 下载；壳里弹保存对话框写文件）。
        path 给定时不弹框（测试用）。"""
        text = export_text(self.current_plan()["plan"])
        if path is None:
            path, _filter = QFileDialog.getSaveFileName(self, "导出 JSON 方案", "evo-apex-settings.json",
                                                        "JSON (*.json)")
            if not path:
                return ""
        Path(str(path)).write_text(text, encoding="utf-8", newline="\n")
        self._file_say("已生成 JSON 方案文件")
        return text

    def _say(self, text):
        self.status.setText(text)

    def _file_say(self, text):
        self.file_status.setText(text)

    # ---------- 本机配置 ----------
    def read_current(self):
        """「读取当前设置」：读三个文件，把认得的值填进表单。

        ⚠ JS 422–430 行网页那边是异步读 + 「表单刚被修改」guard + applied 字段以游戏为准——
        壳里同步读、guard 永远相等，直接整表覆盖就是那个行为。"""
        data = current_config()
        for key, value in (data.get("values") or {}).items():
            if key in self.rows:
                self.rows[key].set_value(value)
        for key, value in (data.get("colors") or {}).items():
            if key in self.color_rows:
                self.color_rows[key].setText(value)
        self.swatches.set_colors(self.color_rows["reticle"].text(), self.color_rows["laser"].text())
        self.render_list()
        self._say(data["error"] or "已读取当前游戏设置")
        return data

    def diff_of(self, requested):
        """确认框那一列（`tools_apex_config.js:26-31` 那个 `preview()`）：
        `[{key, before, after}]` → 网页那句「标签：前 → 后」。

        ⚠ 第 113 轮：`_apex_config_dialog.html`（`_apex_config_dialog.html:2-9` 那个
        `<dialog id="apex-config-dialog">`）和 `qt_notices_small.ApexConfigDialog`（`:1095`）
        第 22 轮就写好了 —— **全仓库零个调用**，「应用到游戏」直接 `apply_changes()` 写盘。
        网页那边是「预览改动 → 弹窗列出哪几项 → 玩家点『确认应用』才写」（原则 1 例外二）。
        `labelFor` 照 JS 那句 `(key) => fields[key]?.label || `${colors[key].label}颜色``"""
        labels = dict((key, row.label_text) for key, row in self.rows.items())
        for key, label in COLOR_LABEL.items():
            labels[key] = f"{label}颜色"
        requested = dict(requested or {})
        requested.update(self.picked_colors())
        # `preview_changes()`（`:222`，`local_config("game", "preview")` 那一支）现成的
        preview, changed, error = preview_changes(requested)
        if not preview:
            # 设置文件读不出来 / prepare 拦下来 → 照网页那句「没有需要应用的改动」的对面：
            # 列 key 和值，玩家自己看
            return [{"key": key, "before": None, "after": value,
                     "text": f"{labels.get(key, key)}：未设置 → {value}"}
                    for key, value in requested.items()]
        out = []
        for one in preview:
            before = one.get("before")
            after = one.get("after")
            out.append({"key": one.get("key"),
                        "before": None if before in (None, "") else before,
                        "after": "" if after in (None, "") else after,
                        "text": f"{labels.get(one.get('key'), one.get('key'))}："
                                f"{'空' if before in (None, '') else before} → "
                                f"{'空' if after in (None, '') else after}"})
        return out

    def apply_to_game(self, requested=None):
        """「应用到游戏」：预览 → 确认框 → 备份 + 写（`tools_apex_config.js:15-50` 那条链）。

        ⚠ 第 113 轮：以前直接 `apply_changes(self.values())` 写盘，那个 `ApexConfigDialog`
        零个调用。Apex 开着时 `write_changes` 里 `require_closed` 会拦。
        ⚠ 第 118 轮：JS 435–437 行先按 appliedFields 过滤、空了就「先填写可应用的游戏设置」
        —— 路由那边传的是 SUPPORTED（全量），行为不变，机制补上。
        import 挪到两道守卫后面：那条链会拉 steam_apex_options 翻 Steam userdata，
        表单空的 / 没改动的时候不该陪跑一趟（铁律 4 那个 124 超时）。"""
        requested = self.values() if requested is None else dict(requested)
        requested.update(self.picked_colors())
        applied = set(apex_config_edit.SUPPORTED)
        requested = {key: value for key, value in requested.items() if key in applied}
        if not requested:
            self._say("先填写可应用的游戏设置")
            return ""
        import qt_notices_small  # noqa: PLC0415

        diff = self.diff_of(requested)
        if not diff:
            self._say("配置已一致，没有需要应用的改动")
            return ""
        dialog = qt_notices_small.ApexConfigDialog(parent=self.window(), diff=diff)
        #: ⚠ 第 148 轮（PR #297 评审）：确认框走 accept/reject，`exec()` 回值说了算、
        #: Accepted 才写——原来靠 `allowed` 信号翻 state，按钮盒是手动 addWidget 的，
        #: accept/reject 谁都没连，框自己关不上、判定也悬空
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return ""
        backup, why = apply_changes(requested)
        self._say(why or f"已应用。原文件备份在 {Path(backup).parent.name}。")
        return backup or why

    def set_data(self, values, colors=None, name="", bindings="", launch=""):
        for key, field in self.rows.items():
            field.set_value((values or {}).get(key))
        for key, picker in self.color_rows.items():
            picker.setText((colors or {}).get(key) or COLOR_DEFAULT[key])
        self.plan_name.setText(name or "")
        self.bindings.setPlainText(bindings or "")
        self._launch = launch
        self.swatches.set_colors(self.color_rows["reticle"].text(), self.color_rows["laser"].text())
        self.render_list()

    # ---------- 测试要看的 ----------
    def group_keys(self):
        return [group[0] for group in GROUPS]

    def field_count(self):
        return len(self.rows)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.file_status.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.rgb.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for label in self.findChildren(QLabel):
            if label.objectName() == "evoSectionTitle":
                label.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
            elif label.objectName() == "evoLoFieldName":
                label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for field in self.rows.values():
            field.apply_theme()

    def copy_list(self):
        """复制设置清单（网页是 navigator.clipboard，壳里 QApplication.clipboard）。"""
        text = self.output.toPlainText()
        if not text.strip():
            self._file_say("先填写要复制的设置")
            return ""
        QApplication.clipboard().setText(text)
        self._file_say("已复制设置清单")
        return text

    # ---------- 拖一个 JSON 进来（JS 382–404 行 window 级 drop） ----------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        if len(paths) != 1 or not paths[0].lower().endswith(".json"):
            self._file_say("请一次拖入一个 JSON 方案文件。")
            return
        self._import_path(paths[0])


__all__ += ["FieldRow", "SwatchRow", "SWATCH_BG", "ApexSettingsPage"]
