"""识别校准中心（工具页第 3 张卡点进来那一页）。

搬的是 `panel/templates/tools_ui_calibration.html`（246 行）+ `ui_calibration.js` +
`panel_ui_calibration.py`（714 行蓝图）。

**货在那个包里**：`code/ui_calibration/` 20 个模块 5,600 行，flask 污染 **0**——
`anchors` / `auto_calibrate` / `geometry` / `health` / `hud_calibrate` / `live_auto` / `lobby_calibrate` /
`migration` / `models` / `pack_calibrate` / `page_calibrate` / `page_validator` / `profile_store` /
`resolver` / `state` / `teammates_roi` / `validator` / `worker` / `xp_calibrate`。714 行蓝图里那 40 个
flask 命中全在蓝图自己身上（`request.form` / `jsonify` / `_stage_image` / 子进程）。所以壳里：

- 状态那一块直接 `build_calibration_status(store)`（44 个键）
- 识别框列表直接 `official_summary_boxes(resolution, language, include_teammates=True)`（24 项，
  每项 `pixel_roi` / `base_roi` / `anchor` / `base_transform` / `label`）
- 配置存盘直接 `ProfileStore`（save / load / delete / export_json / import_json / list_backups）
- 坐标换算包里有现成的：`browser_to_image_point` / `image_to_browser_rect` / `clamp_pixel_roi`
- 试读走 `worker.run_worker(payload)`（网页那边是子进程，壳里同进程调也一样）

蓝图里要重写的只有那些 `request.form` 那一层：`_environment` / `_official_geometry` / `_defaults` /
`_profile_candidates` / `_recent_matches` / `_clean_image` / `_stage_image`。

还差的（第 24 轮）：拖框、平移、滚轮缩放（画布那套交互）、试读（OCR 子进程）、自动校准
（`auto_calibrate` 559 行 + `live_auto` 687 行那条子进程链）、导入导出 JSON、保存标注图。
"""

import time
from datetime import datetime, timezone
from pathlib import Path

import game_aspect
import game_lang
import paths
from ui_calibration import (ProfileStore, bars_to_content_rect,
                            build_calibration_status, official_summary_boxes)
from ui_calibration.pack_calibrate import PACK_FIELD_LABELS
from ui_calibration.resolver import OFFICIAL_PAGE_BOXES

# ---------- 常量（照 panel_ui_calibration.py 45–52 行） ----------
PAGE_TYPES = (("summary", "战绩总结页", True), ("pack", "开箱页 / 奖励页", True), ("xp", "经验值页", True),
              ("lobby", "大厅", True), ("hud", "对局界面", True), ("custom", "通用试读", True))
PAGE_LABEL = dict((key, label) for key, label, _ready in PAGE_TYPES)
# 本机自动校准状态那六格（模板 63–64 行那个 for）
STATUS_PAGES = (("summary", "战绩总结页"), ("pack", "开箱页"), ("pack_reward", "组合包奖励页"),
                ("xp", "经验值页"), ("lobby", "大厅"), ("hud", "对局界面"))
MAX_IMAGE_BYTES = 20 * 1024 * 1024
WORKSPACE_LIMIT = 10
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP")
RECENT_LIMIT = 12
MIN_EDGE = 16
MAX_EDGE = 7680
BOX_MIN = 4  # 模板 174 行 w / h 的 min
CANVAS_PAD = 8
ZOOM_STEPS = (0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 4.0)
#: ⚠ 第 153 轮：脏标记 + 未保存守卫（模板 `tools_ui_calibration.html:210` 那个徽标、`:216-226`
#: 那个框；网页那边是 `ui_calibration.js:687` `guardUnsaved` + `:83` `hasUnsavedChanges`）
DIRTY_BADGE = "未保存修改"
GUARD_TITLE = "有未保存的校准修改"
GUARD_TEXT = "当前画布上的识别框尚未保存，继续操作将丢失这些修改。"
GUARD_SAVE = "保存并继续"
GUARD_DISCARD = "放弃修改并继续"


class CalibError(ValueError):
    """壳里那层校验不通过的说明（网页那边是 CalibrationValidationError → _error(message, 400)）。"""


def dimensions(width, height):
    """截图尺寸校验（`_dimensions`：16–7680 × 16–4320）。"""
    if not (MIN_EDGE <= int(width) <= MAX_EDGE and MIN_EDGE <= int(height) <= 4320):
        raise CalibError("截图宽度须为 16–7680 像素，高度须为 16–4320 像素")
    return int(width), int(height)


def language_of(value=None):
    """`_language`：auto 或空就用设置里那个，认不得的报错。"""
    if value in (None, "", game_lang.AUTO):
        choice = game_lang.choice()
        return game_lang.DEFAULT if choice == game_lang.AUTO else choice
    if value not in game_lang.languages():
        raise CalibError("没有这种游戏语言的识别规则")
    return value


def aspect_of(value):
    """`_environment` 里那段：auto 是 None，认得的宽高比取 CHOICES 里的数，别的当小数。"""
    if not value or value == game_aspect.AUTO:
        return None
    if value in game_aspect.CHOICES:
        return game_aspect.CHOICES[value]
    try:
        number = float(value)
    except ValueError as exc:
        raise CalibError("画面比例必须是正数或已支持的宽高比") from exc
    import math

    if not math.isfinite(number) or number <= 0:
        raise CalibError("画面比例必须是正数或已支持的宽高比")
    return number


def language_options():
    """下拉那几项：语言。"""
    return [(code, game_lang.label(code)) for code in game_lang.languages()]


def aspect_options():
    """下拉那几项：画面比例（第一项是「按截图」）。

    `list(CHOICES)` 拆出来是字符串不是 (值, 文字)，直接拼进列表会 unpack 炸。"""
    return [(game_aspect.AUTO, "按截图")] + [(name, name) for name in game_aspect.CHOICES]


# ---------- 那一堆 bootstrap 数据 ----------
def page_fields(resolution=(1920, 1080), language=None):
    """`page_fields`（模板 419–420 行）：每个官方页面各有哪些字段（绑定字段下拉用）。"""
    lang = language or language_of()
    out = {}
    for page, getter in OFFICIAL_PAGE_BOXES.items():
        try:
            out[page] = [{"name": name, "label": entry["label"]} for name, entry in getter(resolution, lang).items()]
        except (OSError, ValueError, ArithmeticError):
            out[page] = []
    return out


def boxes_for(page_type, resolution=(1920, 1080), language=None, aspect=None, bars=None):
    """官方默认框（`_official_geometry` 那一档的壳里版）。

    回 {框名: {pixel_roi, label, …}}；认不出的页面回空表。"""
    lang = language or language_of()
    width, height = dimensions(*resolution)
    try:
        if page_type == "summary":
            return dict(official_summary_boxes((width, height), lang, aspect, bars, include_teammates=True))
        if page_type == "pack":
            from ui_calibration import official_pack_boxes

            ref_w, ref_h = game_lang.load("packs.json")["reference"]
            return dict(official_pack_boxes((width, height), lang, ref_w / ref_h, bars))
        if page_type in OFFICIAL_PAGE_BOXES:
            return dict(OFFICIAL_PAGE_BOXES[page_type]((width, height), lang, aspect or width / height, bars))
    except (OSError, ValueError, ArithmeticError):
        return {}
    return {}


def collect(conn, page_type="summary", language=None, aspect=None, resolution=None, store=None):
    """整页的数据（`page()` 那个 render 的壳里版 + `_defaults` 那份）。

    回 20 个键：page_types / languages / language / aspects / aspect / size / fields / summary_fields /
    pack_fields / extra_page_fields / profiles / recent_matches / boxes / status / resolved / active_profile /
    editor_profile / wizard / content_rect / store。"""
    store = store or ProfileStore()
    lang = language or language_of()
    size = tuple(resolution or (1920, 1080))
    boxes = boxes_for(page_type, size, lang, aspect)
    profiles = [profile.to_dict() for profile in store.list_profiles()]
    try:
        status = build_calibration_status(store, screen_size=size)
    except (OSError, ValueError):
        status = {}
    return {"page_types": PAGE_TYPES, "languages": language_options(), "language": lang,
            "aspects": aspect_options(), "aspect": aspect, "size": size,
            "fields": [{"name": name, "label": entry["label"]} for name, entry in boxes.items()],
            "summary_fields": [{"name": name, "label": entry["label"]}
                               for name, entry in boxes_for("summary", size, lang).items()],
            "pack_fields": [{"name": name, "label": label} for name, label in PACK_FIELD_LABELS.items()],
            "extra_page_fields": page_fields(size, lang),
            "profiles": profiles, "recent_matches": recent_matches(conn), "boxes": boxes, "status": status,
            "resolved": {}, "active_profile": None, "editor_profile": None, "store": store}


def recent_matches(conn):
    """`_recent_matches`：有截图的那些局，最多 12 条（网页那边要 current_app，壳里传进来）。"""
    if conn is None:
        return []
    from PIL import Image

    recent = []
    rows = conn.execute("SELECT match_id, ended_at, evidence_path FROM matches WHERE evidence_path IS NOT NULL "
                        "AND evidence_path != '' ORDER BY match_id DESC").fetchall()
    for row in rows:
        path = match_image_path(row["evidence_path"])
        if path is None:
            continue
        try:
            with Image.open(path, formats=IMAGE_FORMATS) as image:
                dimensions(*image.size)
                image.verify()
        except (OSError, ValueError, SyntaxError):
            continue
        recent.append({"match_id": row["match_id"], "ended_at": row["ended_at"]})
        if len(recent) == RECENT_LIMIT:
            break
    return recent


def match_image_path(evidence_path):
    """`_match_image_path`：库里那个相对路径落到数据文件夹上，文件在不在都回路径或 None。"""
    if not evidence_path:
        return None
    text = str(evidence_path).replace("\\", "/").strip()
    if not text:
        return None
    for candidate in (Path(getattr(paths, "DATA_DIR", paths.DB_DIR.parent)) / text.lstrip("/"), Path(text)):
        if candidate.is_file():
            return candidate
    return None


def stage_image(path):
    """把一张截图搬进工作区（`_stage_image` + `WORKSPACE_LIMIT` 上限 10 张，按最近用过的留）。

    网页那边是 Flask 上传 → 工作区；壳里玩家给一个本地路径，搬过去以后画布和试读都读工作区那份。
    回 (路径, 尺寸, 说明)；尺寸不合法或不是 PNG/JPEG/WEBP 时抛 CalibError。"""
    from PIL import Image

    source = Path(path)
    if not source.is_file():
        raise CalibError("找不到那张截图")
    if source.stat().st_size > MAX_IMAGE_BYTES:
        raise CalibError("截图超过 20 MB")
    with Image.open(source, formats=IMAGE_FORMATS) as image:
        image.verify()
    with Image.open(source, formats=IMAGE_FORMATS) as image:
        size = dimensions(*image.size)
    folder = Path(getattr(paths, "DATA_DIR", paths.DB_DIR.parent)) / "calibration-workspace"
    folder.mkdir(parents=True, exist_ok=True)
    image_id = f"{int(time.time() * 1000):020d}{id(source) & 0xffff:04d}"[:24]
    target = folder / f"{image_id}{source.suffix.lower()}"
    target.write_bytes(source.read_bytes())
    # 工作区上限：按 mtime 排，最新的留 10 张
    kept = sorted(folder.glob("*"), key=lambda item: item.stat().st_mtime, reverse=True)
    for stale in kept[WORKSPACE_LIMIT:]:
        try:
            stale.unlink()
        except OSError:
            continue
    return target, size, ""


# ---------- 框的坐标 ----------
def box_rect(box):
    """一个框的 (x, y, w, h)（`pixel_roi` 是 (x, y, w, h)）。"""
    roi = box.get("pixel_roi") or box.get("base_roi") or (0, 0, 0, 0)
    return tuple(int(value) for value in roi[:4])


def set_box_rect(box, x, y, w, h):
    """把 (x, y, w, h) 写回框里（检查器那四个数字框改完往回写）。"""
    roi = (max(0, int(x)), max(0, int(y)), max(BOX_MIN, int(w)), max(BOX_MIN, int(h)))
    box["pixel_roi"] = roi
    if "base_roi" in box:
        box["base_roi"] = roi
    return roi


def box_at(point, boxes, padding=6):
    """点落在哪个框里（画布上点选框；几个重叠就取最后画的那个）。"""
    x, y = point
    for name in reversed(list(boxes)):
        left, top, width, height = box_rect(boxes[name])
        if left - padding <= x <= left + width + padding and top - padding <= y <= top + height + padding:
            return name
    return None


def fit_zoom(pixmap_size, view_size):
    """适应：画布多大装得下整张图（网页是 CSS 那边算的）。"""
    from PySide6.QtCore import QRectF

    if not pixmap_size.width() or not pixmap_size.height() or not view_size.width() or not view_size.height():
        return 1.0
    rect = QRectF(0, 0, pixmap_size.width(), pixmap_size.height()).adjusted(-CANVAS_PAD, -CANVAS_PAD,
                                                                             -CANVAS_PAD, -CANVAS_PAD)
    if rect.width() <= 0 or rect.height() <= 0:
        return 1.0
    return min(view_size.width() / rect.width(), view_size.height() / rect.height())


def zoom_step(current, direction):
    """滚轮一格：在 ZOOM_STEPS 那几档里走一格。direction 是 0 时原地不动（点一下 100% 那种）。"""
    index = min(range(len(ZOOM_STEPS)), key=lambda i: abs(ZOOM_STEPS[i] - current))
    if direction:
        index = max(0, min(len(ZOOM_STEPS) - 1, index + (1 if direction > 0 else -1)))
    return ZOOM_STEPS[index]


def box_label(name, boxes):
    """框的名字 → 中文标签（认不出的用字段名）。"""
    entry = (boxes or {}).get(name) or {}
    return entry.get("label") or name


__all__ = ["PAGE_TYPES", "PAGE_LABEL", "STATUS_PAGES", "MAX_IMAGE_BYTES", "WORKSPACE_LIMIT", "IMAGE_FORMATS",
           "RECENT_LIMIT", "BOX_MIN", "ZOOM_STEPS", "CalibError", "dimensions", "language_of", "aspect_of",
           "language_options", "aspect_options", "page_fields", "boxes_for", "collect", "recent_matches",
           "match_image_path", "stage_image", "box_rect", "set_box_rect", "box_at", "fit_zoom", "zoom_step",
           "box_label"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSpinBox, QTextEdit, QVBoxLayout, QWidget)

import qt_theme
from qt_overview import _Themed  # 主题那一套（colors() / set_theme）

CARD_GAP = 16


#: ⚠ 第 117 轮：`tools_ui_calibration.html:55` 那句「校准向导已完成」
#: （`data-cal-wizard-complete` 那一档）+ `:144` 那个
#: `<img id="ui-cal-image" alt="校准用原始截图" draggable="false">` ——
#: 壳里那一格是 `CalibCanvas` 上的一张 `QLabel`，`alt` 就是它的读屏名
WIZARD_COMPLETE = "校准向导已完成"
CAL_IMAGE_ARIA = "校准用原始截图"


class WizardCard(_Themed, QFrame):
    """本机自动校准状态（模板 19–84 行）：分辨率 + 识别区域 + 「开始向导」+ 进度 + 六个页面状态 +
    最近一次事件。数据是 `build_calibration_status()` 那 44 个键。"""

    wizard_toggled = Signal(bool)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksCard")
        #: ⚠ 第 205 轮：`tools_ui_calibration.html:46` 那个 ol 的 aria-label
        self.setAccessibleName("校准向导步骤")
        #: ⚠ 第 114 轮：`QFrame[card="true"]` 那条才给 `$card` 底 + 边框 ——
        #: 这一张和 Inspector 都漏了，浅色下整张卡跟页面一个色（抓图才看得见）
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("本机自动校准状态")
        title.setObjectName("evoSectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.resolution = QLabel("—")
        self.resolution.setObjectName("evoLoNote")
        self.resolution.setProperty("muted", True)
        head.addWidget(self.resolution)
        self.aspect = QLabel("—")
        self.aspect.setObjectName("evoLoNote")
        self.aspect.setProperty("muted", True)
        head.addWidget(self.aspect)
        self.wizard_btn = QPushButton("开始校准向导")
        self.wizard_btn.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.wizard_btn.setProperty("_evo_hand_cursor", True)
        self.wizard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wizard_btn.clicked.connect(lambda: self.wizard_toggled.emit(not self._active))
        #: ⚠ 第 285 轮：`tools_ui_calibration.html:34/:59` 2 颗 wizard 按钮
        #: `aria-controls="#ui-cal-wizard"`——网页读屏念「控制 校准向导」。
        #: 壳里 wizard_btn 是普通 QPushButton，补 accessibleDescription
        #: ⚠ 第 337 轮复查：`tools_ui_calibration.html:34` aria-expanded
        #: ——网页读屏念「已展开/已收起」。壳里 wizard_btn 补 accessibleDescription
        #: （expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        self.wizard_btn.setAccessibleDescription("控制 校准向导，点击展开或收起")
        head.addWidget(self.wizard_btn)
        self._active = False
        box.addLayout(head)
        # 进度
        self.count = QLabel("")
        self.count.setObjectName("evoLoNote")
        self.count.setProperty("muted", True)
        box.addWidget(self.count)
        self.steps = QListWidget()
        self.steps.setObjectName("evoCalSteps")
        self.steps.setFixedHeight(112)
        box.addWidget(self.steps)
        #: ⚠ 第 117 轮：`tools_ui_calibration.html:55` 那个
        #: `<p class="ui-cal-wizard-complete" data-cal-wizard-complete{% if not wizard_completed %} hidden%}`
        #: 的字是**「校准向导已完成」**（壳里原来自己写「全部校准完成」—— 第 56 类）
        self.complete = QLabel(WIZARD_COMPLETE)
        self.complete.setObjectName("evoLoNote")
        self.complete.setProperty("muted", True)
        box.addWidget(self.complete)
        self.complete.setVisible(False)
        # 六个页面状态
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(6)
        self.cells = {}
        for index, (key, label) in enumerate(STATUS_PAGES):
            cell = QFrame()
            cell.setObjectName("evoCalCell")
            layout = QVBoxLayout(cell)
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(2)
            name = QLabel(label)
            name.setObjectName("evoLoFieldName")
            name.setProperty("muted", True)
            layout.addWidget(name)
            badge = QLabel("未校准")
            badge.setObjectName("evoCalBadge")
            layout.addWidget(badge)
            sizes = QLabel("")
            sizes.setObjectName("evoLoNote")
            sizes.setProperty("muted", True)
            #: ⚠ 第 205 轮：`:70` 那个 dd 的 aria-label
            sizes.setAccessibleName("已存分辨率")
            layout.addWidget(sizes)
            grid.addWidget(cell, index // 3, index % 3)
            self.cells[key] = (badge, sizes)
        box.addLayout(grid)
        row = QHBoxLayout()
        event_label = QLabel("最近一次校准或切换")
        event_label.setObjectName("evoLoFieldName")
        event_label.setProperty("muted", True)
        row.addWidget(event_label)
        self.event_label = QLabel("—")
        self.event_label.setObjectName("evoLoNote")
        self.event_label.setProperty("muted", True)
        row.addWidget(self.event_label)
        row.addStretch(1)
        box.addLayout(row)

    def set_status(self, status):
        data = status or {}
        size = data.get("current_screen_size")
        self.resolution.setText(f"当前分辨率 {'×'.join(str(part) for part in size) if size else '—'}")
        self.aspect.setText(f"识别区域 {data.get('ratio_source_label') or '—'}")
        steps = data.get("wizard_steps") or []
        done = sum(1 for step in steps if step.get("done"))
        self.count.setText(f"校准进度 {done} / {len(steps)}")
        self.steps.clear()
        for step in steps:
            mark = "✓" if step.get("done") else "○"
            item = QListWidgetItem(f"{mark} {step.get('title', '')}　{step.get('detail', '')}")
            item.setData(Qt.ItemDataRole.UserRole, step.get("done"))
            self.steps.addItem(item)
        self.complete.setVisible(bool(data.get("wizard_completed")))
        self._active = bool(data.get("guided_calibration_active"))
        self.wizard_btn.setText("结束向导" if self._active else "开始校准向导")
        for key, (badge, sizes) in self.cells.items():
            ready = bool(data.get(f"{key}_ready"))
            single = bool(data.get("pack_single_ready")) and key == "pack_reward"
            badge.setText("已校准" if ready else "单包已校准" if single else "未校准")
            values = data.get(f"{key}_sizes") or []
            # 模板 `:76` 那句 `|map('join', '×')|join('、') or '—'` —— 没存过写破折号
            sizes.setText("、".join(f"{part[0]}×{part[1]}" for part in values) if values else "—")
        self.event_label.setText(data.get("last_event") or "—")
        return data

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.resolution, self.aspect, self.count, self.complete, self.event_label):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class CalibCanvas(_Themed, QWidget):
    """截图画布（模板 127–153 行那个 `.ui-cal-viewport`）：整张图缩放着画、框画在上头、
    点选框、拖框、滚轮缩放、光标坐标。

    ⚠ 第 114 轮：`fit()` / `actual_size()` / `zoom_by()` 三个方法**一直零消费者** ——
    模板 `.ui-cal-canvas-tools` 那一排（`:127-139`「绘制新框 / 平移 / − / 缩放比例 / + / 适应 / 100%」）
    壳里整个没有，函数搬过来了没人喊（第 111 类）。补三个信号让外面那排按钮接得上。"""

    picked = Signal(str)  # 点中哪个框
    moved = Signal(str, int, int, int, int)  # 拖完那个框
    scale_changed = Signal(float)  # 缩放变了（`.ui-cal-scale` 那个数）
    cursor_moved = Signal(int, int)  # 光标在原图上的位置（`#ui-cal-cursor`）
    box_drawn = Signal(int, int, int, int)  # 「绘制新框」拖出来的（`#ui-cal-draw` 那个模式）

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoCalCanvas")
        self.setMinimumHeight(360)
        self.setMouseTracking(True)
        self._pixmap = None
        self._boxes = {}
        self._order = []
        self._selected = None
        self._zoom = 1.0
        self._offset = QPoint(0, 0)
        self._drag = None
        self._cursor = (0, 0)
        #: `.ui-cal-actions` 那个 `role="group" aria-label="编辑模式"`（模板 `:128-131`）：
        #: `draw` 空白处拖出新框、`pan` 拖着走图。网页那两个按钮是 `aria-pressed` 互斥
        self._mode = "pan"
        self._new_box = None  # 正在拖的那一个新框 (x, y, w, h)
        # ⑫ 假按钮那一族：整块画布用鼠标点框、拖框。上下方向键换框（读屏也念得出选的是哪个）
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("识别区域画布 · 上下方向键换框")

    # ---------- 塞东西 ----------
    def set_pixmap(self, pixmap):
        #: `:144` 那个 `<img id="ui-cal-image" alt="校准用原始截图" draggable="false">`
        self.setAccessibleName(CAL_IMAGE_ARIA)
        self._pixmap = pixmap
        self.fit()
        self.update()

    def set_boxes(self, boxes, selected=None):
        self._boxes = dict(boxes or {})
        self._order = list(self._boxes)
        self._selected = selected if selected in self._boxes else self._order[0] if self._order else None
        self.update()

    def cycle(self, step=1):
        """上下方向键换一个框（`_order` 那个顺序）。"""
        if not self._order:
            return None
        try:
            at = self._order.index(self._selected) if self._selected in self._boxes else 0
        except ValueError:
            at = 0
        return self.select(self._order[(at + step) % len(self._order)])

    def select(self, name):
        self._selected = name if name in self._boxes else None
        self.update()
        if self._selected:
            self.picked.emit(self._selected)

    def delete_selected(self):
        """删掉当前选中的框（web `:170` 删除框按钮 / Delete 键）：从 boxes
        里拿掉、选中下一个。返回删掉的名字；没选中返回 None。

        ⚠ 第 213 轮：壳里一直没有删除框那条路——delete_box 按钮是死的
        （零 connect），画布也没有删除方法。"""
        name = self._selected
        if name not in self._boxes:
            return None
        self._boxes.pop(name)
        self._order = [n for n in self._order if n != name]
        self._selected = self._order[0] if self._order else None
        self.update()
        return name

    def selected(self):
        return self._selected

    def has_image(self):
        return self._pixmap is not None

    # ---------- 视图 ----------
    def zoom(self):
        return self._zoom

    def fit(self):
        if self._pixmap is None:
            return 1.0
        size = self._pixmap.size()
        scale = fit_zoom(size, self.size())
        self._zoom = round(scale, 3) or 1.0
        self._offset = QPoint(CANVAS_PAD, CANVAS_PAD)
        self.update()
        self.scale_changed.emit(self._zoom)
        return self._zoom

    def actual_size(self):
        self._zoom = 1.0
        self._offset = QPoint(CANVAS_PAD, CANVAS_PAD)
        self.update()
        self.scale_changed.emit(self._zoom)
        return 1.0

    def zoom_by(self, direction):
        self._zoom = zoom_step(self._zoom, direction)
        self.update()
        self.scale_changed.emit(self._zoom)
        return self._zoom

    def mode(self):
        """现在是「绘制新框」还是「平移」。"""
        return self._mode

    def set_mode(self, mode):
        self._mode = "draw" if str(mode) == "draw" else "pan"
        self.setCursor(Qt.CursorShape.CrossCursor if self._mode == "draw" else Qt.CursorShape.ArrowCursor)
        return self._mode

    def image_size(self):
        """原图像素（`#ui-cal-size` 那个「1920×1080」）。"""
        if self._pixmap is None:
            return (0, 0)
        return (self._pixmap.width(), self._pixmap.height())

    def to_image(self, point):
        """画布坐标 → 原图像素（除以缩放）。"""
        if not self._zoom:
            return int(point.x()), int(point.y())
        return int((point.x() - self._offset.x()) / self._zoom), int((point.y() - self._offset.y()) / self._zoom)

    def to_view(self, rect):
        """原图像素 (x, y, w, h) → 画布矩形。"""
        x, y, width, height = rect
        return QRectF(self._offset.x() + x * self._zoom, self._offset.y() + y * self._zoom,
                      width * self._zoom, height * self._zoom)

    # ---------- 事件 ----------
    def wheelEvent(self, event):
        step = event.angleDelta().y()
        if step:
            self.zoom_by(step)
            event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._drag = ("pan", event.pos())
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        name = box_at(self.to_image(event.pos()), self._boxes)
        if name is None and self._mode == "draw":
            #: 「绘制新框」（模板 `:130` 那颗 `#ui-cal-draw`）：空白处按下开始拖
            x, y = self.to_image(event.pos())
            self._new_box = (x, y, 1, 1)
            self._drag = ("draw", event.pos())
            event.accept()
            return
        if name is None:
            self._drag = ("pan", event.pos())
        else:
            self.select(name)
            #: ⚠ 第 184 轮：原来写 `QRect(box_rect(...))`——两个雷连体：①box_rect 给
            #: (x, y, w, h) 四元组，QRect 单参不认，点框必 TypeError；②就算包上了，
            #: mouseMoveEvent 那条 move 分支 `rect[0]` 要下标——QRect 不可下标，
            #: 拖动必炸。rect 的消费者只有 move 分支那一个下标，直接存裸元组。
            self._drag = ("move", name, event.pos(), box_rect(self._boxes[name]))
        event.accept()

    def keyPressEvent(self, event):
        """上下方向键换框（⑫ 假按钮那一族：整块画布只有鼠标能点）。"""
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.cycle(-1 if event.key() == Qt.Key.Key_Up else 1)
            return
        QWidget.keyPressEvent(self, event)

    def mouseMoveEvent(self, event):
        self._cursor = self.to_image(event.pos())
        self.cursor_moved.emit(self._cursor[0], self._cursor[1])
        if self._drag and self._drag[0] == "draw":
            _kind, start = self._drag
            left, top = self.to_image(start)
            x, y = self.to_image(event.pos())
            self._new_box = (min(left, x), min(top, y),
                             max(BOX_MIN, abs(x - left)), max(BOX_MIN, abs(y - top)))
            self.update()
        elif self._drag and self._drag[0] == "pan":
            delta = event.pos() - self._drag[1]
            self._offset += delta
            self._drag = ("pan", event.pos())
        elif self._drag and self._drag[0] == "move":
            _kind, name, start, rect = self._drag
            left, top = self.to_image(event.pos())
            base_left, base_top = self.to_image(start)
            self._boxes[name]["pixel_roi"] = (max(0, rect[0] + left - base_left), max(0, rect[1] + top - base_top),
                                              rect[2], rect[3])
        self.update()

    def mouseReleaseEvent(self, event):
        if self._drag and self._drag[0] == "move":
            name = self._drag[1]
            left, top, width, height = box_rect(self._boxes.get(name, {}))
            self.moved.emit(name, left, top, width, height)
        elif self._drag and self._drag[0] == "draw" and self._new_box is not None:
            self.box_drawn.emit(*self._new_box)
            self._new_box = None
        self._drag = None
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        colors = self.colors()
        painter.fillRect(self.rect(), QColor(colors["inset"] if "inset" in colors else "#101114"))
        if self._pixmap is None:
            painter.setPen(QColor(colors.get("muted", "#8a8f98")))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "拖入截图、按 Ctrl+V 粘贴剪贴板图片，或上传 PNG、JPG、WEBP")
            painter.end()
            return
        target = QRectF(self._offset, QSize(max(1, int(self._pixmap.width() * self._zoom)),
                                            max(1, int(self._pixmap.height() * self._zoom))))
        painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        # 框
        for name in self._order:
            rect = self.to_view(box_rect(self._boxes[name]))
            accent = QColor(colors.get("accent", "#f0483c")) if name == self._selected else QColor("#8ecbff")
            painter.setPen(QPen(accent, 2 if name == self._selected else 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            if rect.height() > 12:
                painter.setPen(accent)
                painter.drawText(QRectF(rect.left(), max(0, rect.top() - 13), rect.width(), 12),
                                 Qt.AlignmentFlag.AlignLeft, box_label(name, self._boxes))
        if self._new_box is not None:
            #: 「绘制新框」拖到一半那一个（虚线）
            left, top, width, height = self._new_box
            pen = QPen(QColor(colors.get("accent", "#f0483c")), 1)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.to_view((left, top, width, height)))
        painter.end()


class Inspector(_Themed, QFrame):
    """识别框那块（模板 155–199 行）：字段列表 + 选中框的绑定/坐标/确认/来源 + 识别结果四项 +
    测试当前框 / 测试全部字段。"""

    changed = Signal()  # 坐标改了

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksCard")
        self.setProperty("card", True)  # 第 114 轮：跟 WizardCard 同一个漏
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("识别框")
        title.setObjectName("evoSectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.add_btn = QPushButton("添加框")
        self.add_btn.setObjectName("evoGhost")
        self.add_btn.setEnabled(False)
        head.addWidget(self.add_btn)
        box.addLayout(head)
        self.no_fields = QLabel("暂无识别框")
        self.no_fields.setObjectName("evoLoNote")
        self.no_fields.setProperty("muted", True)
        box.addWidget(self.no_fields)
        self.list = QListWidget()
        self.list.setObjectName("evoCalFields")
        self.list.setFixedHeight(150)
        box.addWidget(self.list)
        self.editor = QFrame()
        editor_box = QVBoxLayout(self.editor)
        editor_box.setContentsMargins(0, 6, 0, 0)
        editor_box.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        binding_label = QLabel("绑定字段")
        binding_label.setObjectName("evoLoFieldName")
        binding_label.setProperty("muted", True)
        row.addWidget(binding_label)
        self.binding = QComboBox()
        self.binding.setObjectName("evoCombo")
        row.addWidget(self.binding, 1)
        self.delete_box = QPushButton("删除框")
        self.delete_box.setObjectName("evoGhost")
        #: ⚠ 第 213 轮：`:170` aria-keyshortcuts="Delete"——四颗按钮的快捷键
        #: 读屏说明（壳里 accessibleDescription ≒ aria-keyshortcuts）
        self.delete_box.setAccessibleDescription("快捷键 Delete：删除当前选中的框")
        row.addWidget(self.delete_box)
        editor_box.addLayout(row)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.spins = {}
        for index, (key, label) in enumerate((("x", "左侧 X"), ("y", "顶部 Y"), ("w", "宽度 W"), ("h", "高度 H"))):
            grid.addWidget(QLabel(key.upper()), index // 2, (index % 2) * 2)
            spin = QSpinBox()
            spin.setObjectName("evoLoNum")
            #: ⚠ 第 205 轮：`:172-176` 每颗 input 自己的 aria-label（左侧 X 那种）
            spin.setAccessibleName(label)
            spin.setRange(0 if key in ("x", "y") else BOX_MIN, 20000)
            spin.valueChanged.connect(self._emit)
            grid.addWidget(spin, index // 2, (index % 2) * 2 + 1)
            self.spins[key] = spin
        #: ⚠ 第 205 轮：`:172` 那个 role="group" aria-label="原图像素坐标"——
        #: QGridLayout 没有名字，包一层带读屏名的 QWidget
        coord_host = QWidget()
        coord_host.setAccessibleName("原图像素坐标")
        coord_host.setLayout(grid)
        editor_box.addWidget(coord_host)
        self.confirmed = QPushButton("已人工确认（自动校准不覆盖）")
        self.confirmed.setObjectName("evoCalConfirm")
        self.confirmed.setCheckable(True)
        editor_box.addWidget(self.confirmed)
        self.source = QLabel("")
        self.source.setObjectName("evoLoNote")
        self.source.setProperty("muted", True)
        editor_box.addWidget(self.source)
        self.reading = {}
        for key, label in (("value", "识别值"), ("raw", "OCR 原文"), ("confidence", "置信度"), ("time", "耗时")):
            item = QHBoxLayout()
            item.setSpacing(8)
            caption = QLabel(label)
            caption.setObjectName("evoLoFieldName")
            caption.setProperty("muted", True)
            item.addWidget(caption)
            value = QLabel("—")
            value.setObjectName("evoLoNote")
            value.setProperty("muted", True)
            item.addWidget(value, 1)
            editor_box.addLayout(item)
            self.reading[key] = value
        self.editor.setVisible(False)
        box.addWidget(self.editor)
        #: 「重校准当前框」（模板 `:187` 那颗 `#ui-cal-recalibrate-field`）+「已确认」旁边
        #: 那枚「待微调」徽章（`:184` `#ui-cal-uncertain`，`data-tone="warn"`）
        self.recalibrate = QPushButton("重校准当前框")
        self.recalibrate.setObjectName("evoGhost")
        self.recalibrate.setEnabled(False)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.recalibrate.setProperty("_evo_hand_cursor", True)
        self.recalibrate.setCursor(Qt.CursorShape.PointingHandCursor)
        box.addWidget(self.recalibrate)
        self.uncertain = QLabel("待微调")
        self.uncertain.setObjectName("evoCalBadge")
        self.uncertain.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.uncertain.setVisible(False)
        box.addWidget(self.uncertain)
        foot = QHBoxLayout()
        self.test_field = QPushButton("测试当前框")
        self.test_field.setObjectName("evoGhost")
        self.test_field.setEnabled(False)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.test_field.setProperty("_evo_hand_cursor", True)
        self.test_field.setCursor(Qt.CursorShape.PointingHandCursor)
        foot.addWidget(self.test_field)
        self.test_all = QPushButton("测试全部字段")
        self.test_all.setObjectName("evoGhost")
        self.test_all.setEnabled(False)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.test_all.setProperty("_evo_hand_cursor", True)
        self.test_all.setCursor(Qt.CursorShape.PointingHandCursor)
        foot.addWidget(self.test_all)
        foot.addStretch(1)
        box.addLayout(foot)
        #: 「交叉校验」（模板 `:191-194` 那个 `.ui-cal-problems`：`<h3>交叉校验</h3>` + 一个 `<ul>`）
        self.cross_check = {"key": "", "problems": []}
        self.problems = QLabel("")
        self.problems.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.problems.setAccessibleName("校准问题")
        self.problems.setWordWrap(True)
        box.addWidget(self.problems)
        self.problems.setVisible(False)
        #: 「诊断」（模板 `:158-162` 那个 `.ui-cal-diagnosis`：一枚 `mode` 徽章 +
        #: 「已保留 N 个已确认识别框」+ 一串 warning）
        self.diag_mode = QLabel("")
        self.diag_mode.setObjectName("evoCalBadge")
        self.diag_mode.setVisible(False)
        box.addWidget(self.diag_mode)
        self.preserved = QLabel("")
        self.preserved.setObjectName("evoLoNote")
        self.preserved.setProperty("muted", True)
        self.preserved.setWordWrap(True)
        self.preserved.setVisible(False)
        box.addWidget(self.preserved)
        self.warnings = QLabel("")
        self.warnings.setObjectName("evoLoWarn")
        self.warnings.setWordWrap(True)
        self.warnings.setVisible(False)
        box.addWidget(self.warnings)
        box.addStretch(1)

    def set_diagnosis(self, diagnosis):
        """诊断那一块（`diagnosis_of()` 那个回包）。`None` 就整块收起。"""
        data = diagnosis if isinstance(diagnosis, dict) else None
        self.diag_mode.setVisible(bool(data))
        self.preserved.setVisible(bool(data and data.get("preserved")))
        self.warnings.setVisible(bool(data and data.get("warnings")))
        if data:
            self.diag_mode.setText(f"{data.get('label') or ''} · {data.get('mode') or ''}")
            self.preserved.setText(f"已保留 {len(data.get('preserved') or [])} 个已确认识别框")
            self.warnings.setText("\n".join(data.get("warnings") or []))
        else:
            self.diag_mode.setText("")
            self.preserved.setText("")
            self.warnings.setText("")
        return bool(data)

    def set_problems(self, problems):
        """交叉校验那一块（`problems_of()` 那个回包）。空表就收起。"""
        rows = (problems or {}).get("problems") if isinstance(problems, dict) else None
        self.problems.setVisible(bool(rows))
        self.problems.setText("\n".join(rows or []))
        #: ⚠ 第 258 轮：`tools_ui_calibration.html:195` `role="status" aria-live="polite"`
        #: ——网页读屏自动播报「校准问题」。壳里 problems 是 QLabel，变文字要
        #: setAccessibleDescription 才播报——同步
        self.problems.setAccessibleDescription("\n".join(rows or []))
        self.cross_check = dict(problems or {})
        return list(rows or [])

    def set_uncertain(self, on):
        """「待微调」那枚徽章（`#ui-cal-uncertain`）。"""
        self.uncertain.setVisible(bool(on))
        return bool(on)

    def _emit(self):
        self.changed.emit()

    def set_fields(self, fields, boxes):
        """字段列表（`fields` 是 [{name, label}]，boxes 是官方框）。"""
        self.list.clear()
        for entry in fields or []:
            name = entry["name"] if isinstance(entry, dict) else entry
            label = entry["label"] if isinstance(entry, dict) else box_label(name, boxes)
            item = QListWidgetItem(f"{label}　{name}")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)
        self.no_fields.setVisible(not (fields or []))
        self.list.setVisible(bool(fields))
        return self

    def show_box(self, name, box, binding_options=None):
        """选中那个框：四个坐标 + 已确认 + 来源 + 绑定字段。"""
        self.editor.setVisible(box is not None)
        for button in (self.test_field,):
            button.setEnabled(box is not None)
        if box is None:
            return
        left, top, width, height = box_rect(box)
        for key, spin in self.spins.items():
            spin.blockSignals(True)
            spin.setValue({"x": left, "y": top, "w": width, "h": height}[key])
            spin.blockSignals(False)
        self.confirmed.setChecked(bool(box.get("verified")))
        self.source.setText(f"来源 {box.get('source') or '官方默认'}")
        self.binding.clear()
        for entry in binding_options or []:
            self.binding.addItem(entry["label"] if isinstance(entry, dict) else entry,
                                 entry["name"] if isinstance(entry, dict) else entry)

    def values(self):
        return {"x": self.spins["x"].value(), "y": self.spins["y"].value(),
                "w": self.spins["w"].value(), "h": self.spins["h"].value()}

    def set_reading(self, value=None, raw=None, confidence=None, took=None):
        self.reading["value"].setText("—" if value in (None, "") else str(value))
        self.reading["raw"].setText("—" if raw in (None, "") else str(raw))
        self.reading["confidence"].setText("—" if confidence in (None, "") else str(confidence))
        self.reading["time"].setText("—" if took in (None, "") else str(took))

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.source, self.no_fields) + tuple(self.reading.values()):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")


class CalibrationPage(_Themed, QWidget):
    """识别校准中心（模板 13–225 行那一整块）。

    ⚠ 第 403 轮复查：`tools_ui_calibration.html:50-145` 2 处 aria-hidden="true"——
    wizard-check 对勾（:50 向导那步做完了打勾那个 span）+ ui-cal-svg 画布（:145 校准画布
    那张 svg）。壳里那批全是 QLabel 文字/手绘对勾/QSvgRenderer 画布——读屏只念
    accessibleName（画布报「校准画布」），装饰件天然不念（aria-hidden 等价，这条是复查）。
    accessibleName（画布报「校准画布」），装饰件天然不念（aria-hidden 等价）。

    ⚠ 第 445 轮复查（P2 aria-label 面）：`tools_ui_calibration.html` 15 条 aria-label
    壳侧对账——校准向导步骤（:46 → :332）· 已存分辨率（:70 → :408）· 截图与配置
    （:86 → :1182）· 截图画布（:127 → :496 CAL_IMAGE_ARIA）· 编辑模式（:129 → :1254）·
    缩放（:133 → :1260）· 缩小/缩放比例/放大（:134-136 → QToolButton 文字/QLabel）·
    校准画布（:141 → :491）· 原图像素坐标（:172 → :776）· 坐标 label（:175 → :768）·
    校准进度/识别框列表/识别结果（:45/:166/:184 → QProgressBar/列表/QLabel 顶着）——
    壳侧 accessibleName 全顶着，读屏念名字（aria-label 等价）。
    """

    back = Signal()

    def __init__(self, conn, parent=None, defer=True):
        QWidget.__init__(self, parent)
        self.setObjectName("evoCalibration")
        self._conn = conn
        self._loaded = not defer
        self._data = {}
        self._boxes = {}
        self._undo = []
        self._redo = []
        #: ⚠ 第 153 轮：画布上的框改过没存（徽标 + 守卫用，见 `_mark_dirty` / `_guard_unsaved`）
        self._dirty = False
        box = QVBoxLayout(self)
        box.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1],
                               qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1])
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("识别校准中心")
        self.title.setObjectName("evoPageTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.page_type = QComboBox()
        self.page_type.setObjectName("evoCombo")
        for key, label, _ready in PAGE_TYPES:
            self.page_type.addItem(label, key)
        self.page_type.currentIndexChanged.connect(lambda _index: self.reload())
        head.addWidget(self.page_type)
        self.language = QComboBox()
        self.language.setObjectName("evoCombo")
        for code, label in language_options():
            self.language.addItem(label, code)
        self.language.currentIndexChanged.connect(lambda _index: self.reload())
        head.addWidget(self.language)
        self.aspect = QComboBox()
        self.aspect.setObjectName("evoCombo")
        for value, label in aspect_options():
            self.aspect.addItem(label, value)
        head.addWidget(self.aspect)
        self.upload = QPushButton("上传截图")
        self.upload.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.upload.setProperty("_evo_hand_cursor", True)
        self.upload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upload.clicked.connect(self.pick_image)
        head.addWidget(self.upload)
        self.load_defaults = QPushButton("载入官方默认框")
        self.load_defaults.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.load_defaults.setProperty("_evo_hand_cursor", True)
        self.load_defaults.setCursor(Qt.CursorShape.PointingHandCursor)
        self.load_defaults.clicked.connect(self.load_official)
        head.addWidget(self.load_defaults)
        box.addLayout(head)
        #: ⚠ 第 114 轮：模板 `.ui-cal-toolbar` 那张卡（`:106-125`）壳里以前整个没有 ——
        #: 「历史战绩」「自动校准」「已保存配置」「导入 JSON」「导出配置」「删除配置」
        #: 六样全缺（`ProfileStore.export_json` / `import_json` / `delete` 零消费者）
        #: ⚠ 第 211 轮：`tools_ui_calibration.html:9` 那个 include
        #: （in_calibration_center=true）——壳里一直只有窗口顶那条
        #: （base.html:68-71，qt_app 的 notices），校准页自己这条没画。
        try:
            from ui_calibration.state import build_calibration_status

            _status = build_calibration_status()
        except Exception:  # noqa: BLE001  本机没校准配置：空 dict，CalNotices 自己会收
            _status = {}
        import qt_notices_small

        self.notices = qt_notices_small.CalNotices(self, status=_status, onboarding=_status)
        self.notices.asked_dismiss.connect(self._dismiss_notices)
        box.addWidget(self.notices)
        self._notices_sync()

        box.addWidget(self._toolbar_card())
        # 向导卡
        self.wizard = WizardCard()
        self.wizard.wizard_toggled.connect(self._toggle_wizard)
        box.addWidget(self.wizard)
        # 中间：画布（带工具条和底栏那张卡）+ 检查器
        middle = QHBoxLayout()
        middle.setSpacing(CARD_GAP)
        self.canvas = CalibCanvas()
        self.canvas.picked.connect(self._pick)
        self.canvas.moved.connect(self._moved)
        #: 第 114 轮：`fit` / `actual_size` / `zoom_by` 三个方法一直零消费者 ——
        #: 模板 `.ui-cal-canvas-tools` 那一排（`:127-139`）壳里整个没有
        self.canvas.scale_changed.connect(self._set_scale)
        self.canvas.cursor_moved.connect(self._set_cursor)
        self.canvas.box_drawn.connect(self._box_drawn)
        middle.addWidget(self._canvas_card(), 3)
        self.inspector = Inspector()
        #: ⚠ 第 213 轮：删除框按钮接线（`:170` 那颗）——放 inspector 赋值后面
        self.inspector.delete_box.clicked.connect(self._delete_box)
        self.inspector.changed.connect(self._changed)
        self.inspector.list.currentRowChanged.connect(self._row_changed)
        #: ⚠ 第 114 轮：`test_field` / `test_all` / `recalibrate` 三颗**一个 `.connect()` 都没有**
        #: （第 103 类「信号链末端落在空壳上」的镜像版：控件建了、方法也有，中间那根线没接）
        self.inspector.test_field.clicked.connect(lambda: self.test_field())
        self.inspector.test_all.clicked.connect(lambda: self.test_all())
        self.inspector.recalibrate.clicked.connect(lambda: self.recalibrate_field())
        self.inspector.setMinimumWidth(320)
        self.inspector.setMaximumWidth(420)
        middle.addWidget(self.inspector, 1)
        box.addLayout(middle, 1)
        # 底栏
        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setObjectName("evoGhost")
        #: ⚠ 第 213 轮：`:204` aria-keyshortcuts="Control+Z"
        self.undo_btn.setAccessibleDescription("快捷键 Ctrl+Z：撤销")
        self.undo_btn.clicked.connect(self._undo_click)
        foot.addWidget(self.undo_btn)
        self.redo_btn = QPushButton("重做")
        self.redo_btn.setObjectName("evoGhost")
        #: ⚠ 第 213 轮：`:205` aria-keyshortcuts="Control+Y"
        self.redo_btn.setAccessibleDescription("快捷键 Ctrl+Y：重做")
        self.redo_btn.clicked.connect(self._redo_click)
        foot.addWidget(self.redo_btn)
        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setObjectName("evoGhost")
        self.reset_btn.clicked.connect(self.load_official)
        foot.addWidget(self.reset_btn)
        foot.addStretch(1)
        self.status = QLabel("")
        self.status.setObjectName("evoLoNote")
        self.status.setProperty("muted", True)
        foot.addWidget(self.status)
        foot.addStretch(1)
        #: ⚠ 第 153 轮：`:210` 那个徽标（`#ui-cal-dirty`，网页 `hidden` 起步、改过才露）
        self.dirty_badge = QLabel(DIRTY_BADGE)
        self.dirty_badge.setObjectName("evoCalDirty")
        self.dirty_badge.setProperty("muted", True)
        self.dirty_badge.setVisible(False)
        foot.addWidget(self.dirty_badge)
        self.save_annotated = QPushButton("保存标注图")
        self.save_annotated.setObjectName("evoGhost")
        self.save_annotated.clicked.connect(self.save_image)
        foot.addWidget(self.save_annotated)
        self.save = QPushButton("保存校准配置")
        self.save.setObjectName("evoPrimary")
        #: ⚠ 第 213 轮：`:212` aria-keyshortcuts="Control+S"
        self.save.setAccessibleDescription("快捷键 Ctrl+S：保存校准配置")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save.setProperty("_evo_hand_cursor", True)
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(self.save_profile)
        foot.addWidget(self.save)
        box.addLayout(foot)
        self._refresh_history()
        if not defer:
            self.reload()
        #: ⚠ 第 198 轮：画布占位文案写着「按 Ctrl+V 粘贴剪贴板图片」（`:652`）——
        #: 但 QClipboard 全 code/ 零处！网页那边是 document paste，壳里只有拖入 /
        #: 上传两条路。QShortcut WindowShortcut ≒ document 级；guard 挡输入框
        #: 聚焦时抢 Ctrl+V（第 197 轮 I/O 同款规矩）
        #: ⚠ 第 213 轮：web 那四条快捷键（`:170` Delete / `:204` Ctrl+Z /
        #: `:205` Ctrl+Y / `:212` Ctrl+S）——壳里一条都没有，Delete 键按了
        #: 等于没按。guard 同 `_paste_clip`：输入框聚焦时不开火。
        self._sc_delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self._sc_delete.activated.connect(self._delete_key)
        self._sc_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._sc_undo.activated.connect(self._shortcut_undo)
        self._sc_redo = QShortcut(QKeySequence("Ctrl+Y"), self)
        self._sc_redo.activated.connect(self._shortcut_redo)
        self._sc_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self._sc_save.activated.connect(self.save_profile)

        self._sc_paste = QShortcut(QKeySequence("Ctrl+V"), self)
        self._sc_paste.activated.connect(self._paste_clip)

    def _paste_clip(self):
        """Ctrl+V：剪贴板图落成临时 PNG、走 load_image 那条路（跟拖入同款）。
        输入框聚焦时不开火——网页查 e.target，壳里等价物是 focusWidget。
        """
        import tempfile  # noqa: PLC0415

        import os  # noqa: PLC0415

        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            return None
        img = QApplication.clipboard().image()
        if img.isNull():
            return None
        fd, path = tempfile.mkstemp(prefix="evo_paste_", suffix=".png")
        os.close(fd)
        img.save(path, "PNG")
        #: ⚠ 第 502 轮（Relogys 复审 ④）：两处——①跟 `pick_image`（:1404）和 `_from_match`
        #: 一样走 `_guard_unsaved`，有未保存修改时按 Ctrl+V 不再静默覆盖；②`stage_image`
        #: 把字节搬进工作区（:211）之后临时件没用了，删掉（原来留在 %TEMP% 里攒）。
        self._guard_unsaved(lambda: self.load_image(path))
        try:
            os.remove(path)
        except OSError:
            pass
        return path

    # ---------- 第 114 轮补的两张卡 ----------
    def _notices_sync(self):
        """三分支都不是就整条不占位（窗口那边 `refresh_notices` 的页面版）。"""
        try:
            from ui_calibration.state import build_calibration_status

            status = build_calibration_status()
        except Exception:  # noqa: BLE001
            status = {}
        self.notices.set_status(status, status)
        self.notices.setVisible(bool(self.notices.part()))
        return self.notices.part()

    def _dismiss_notices(self):
        """引导那一大块上的「不再显示」（`/api/ui-calibration/onboarding-dismiss`）。"""
        try:
            from ui_calibration.state import set_onboarding_dismissed

            set_onboarding_dismissed(True)
        except Exception:  # noqa: BLE001
            pass
        return self._notices_sync()

    def _toolbar_card(self):
        """模板 `.ui-cal-toolbar` 那张卡（`tools_ui_calibration.html:106-125`）。

        左半 `.ui-cal-settings`：上传截图 / 历史战绩 / 页面类型 / 游戏语言 / 画面比例
        （前三样上面那排已经有，这里只补「历史战绩」）；
        右半 `.ui-cal-profile-actions`：自动校准 / 已保存配置 / 载入官方默认框 /
        导入 JSON / 导出配置 / 删除配置。"""
        card = QFrame()
        card.setObjectName("evoPacksCard")
        card.setProperty("card", True)
        #: ⚠ 第 205 轮：`:86` 那张 section 的 aria-label
        card.setAccessibleName("截图与配置")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)
        #: 「历史战绩」（`:112-117` 那个 `#ui-cal-match`）：有截图的那些局，选一条当画布上的图
        row.addWidget(QLabel("历史战绩"))
        self.match = QComboBox()
        self.match.setObjectName("evoCombo")
        self.match.setMinimumWidth(180)
        self.match.currentIndexChanged.connect(lambda _index: self._from_match())
        row.addWidget(self.match)
        row.addStretch(1)
        self.auto_btn = QPushButton("自动校准")
        self.auto_btn.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.auto_btn.setProperty("_evo_hand_cursor", True)
        self.auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_btn.clicked.connect(self._auto_calibrate)
        row.addWidget(self.auto_btn, 0)
        #: 「已保存配置」（`:120` 那个 `#ui-cal-profiles`）
        row.addWidget(QLabel("已保存配置"))
        self.profiles_box = QComboBox()
        self.profiles_box.setObjectName("evoCombo")
        self.profiles_box.setMinimumWidth(180)
        self.profiles_box.currentIndexChanged.connect(lambda _index: self._load_profile())
        row.addWidget(self.profiles_box, 0)
        self.import_btn = QPushButton("导入 JSON")
        self.import_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.import_btn.setProperty("_evo_hand_cursor", True)
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.clicked.connect(self._import_profile)
        row.addWidget(self.import_btn, 0)
        self.export_btn = QPushButton("导出配置")
        self.export_btn.setObjectName("evoGhost")
        self.export_btn.setEnabled(False)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.export_btn.setProperty("_evo_hand_cursor", True)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.clicked.connect(self._export_profile)
        row.addWidget(self.export_btn, 0)
        self.delete_btn = QPushButton("删除配置")
        self.delete_btn.setObjectName("evoGhost")
        self.delete_btn.setEnabled(False)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete_btn.setProperty("_evo_hand_cursor", True)
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(self._delete_profile)
        row.addWidget(self.delete_btn, 0)
        self.toolbar_status = QLabel("")
        self.toolbar_status.setObjectName("evoLoWarn")
        self.toolbar_status.setVisible(False)
        row.addWidget(self.toolbar_status, 1)
        return card

    def _canvas_card(self):
        """画布那张卡（模板 `:127-153`）：上头 `.ui-cal-canvas-tools` 那一排、
        中间 `.ui-cal-viewport`、下头 `.ui-cal-canvas-foot`。"""
        card = QFrame()
        card.setObjectName("evoPacksCard")
        card.setProperty("card", True)
        col = QVBoxLayout(card)
        col.setContentsMargins(10, 8, 10, 8)
        col.setSpacing(6)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        #: ⚠ 第 218 轮：`tools_ui_calibration.html:129` / `:133` 那两个
        #: `role="group"`——「编辑模式」（绘制新框/平移）和「缩放」（−/+/适应/100%）
        #: 在网页里是两个 div；壳里一个 QHBoxLayout 平铺没有宿主控件，
        #: 各包一层 QWidget 挂名字（读屏进组念得出「编辑模式 组」）。
        mode_host = QWidget()
        mode_host.setObjectName("evoCalModeGroup")
        mode_host.setAccessibleName("编辑模式")
        mode_box = QHBoxLayout(mode_host)
        mode_box.setContentsMargins(0, 0, 0, 0)
        mode_box.setSpacing(6)
        zoom_host = QWidget()
        zoom_host.setObjectName("evoCalZoomGroup")
        zoom_host.setAccessibleName("缩放")
        zoom_box = QHBoxLayout(zoom_host)
        zoom_box.setContentsMargins(0, 0, 0, 0)
        zoom_box.setSpacing(6)
        #: 「绘制新框」/「平移」两颗 `aria-pressed` 互斥（`:128-131`）
        self.mode_buttons = {}
        for key, name in (("draw", "绘制新框"), ("pan", "平移")):
            button = QPushButton(name)
            button.setObjectName("evoGhost")
            button.setEnabled(False)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setChecked(key == "pan")
            button.clicked.connect(lambda _=False, which=key: self._set_mode(which))
            mode_box.addWidget(button, 0)
            self.mode_buttons[key] = button
        tools.addWidget(mode_host, 0)
        tools.addSpacing(10)
        #: 缩放那一组（`:133-138`）：− / 比例 / + / 适应 / 100%
        self._zoom_buttons = []
        out = QPushButton("−")
        out.setObjectName("evoGhost")
        out.setEnabled(False)
        out.setFixedWidth(28)
        out.clicked.connect(lambda: self.canvas.zoom_by(-1))
        zoom_box.addWidget(out, 0)
        self._zoom_buttons.append(out)
        self.scale = QLabel("—")
        self.scale.setObjectName("evoLoNote")
        self.scale.setMinimumWidth(46)
        self.scale.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom_box.addWidget(self.scale, 0)
        into = QPushButton("+")
        into.setObjectName("evoGhost")
        into.setEnabled(False)
        into.setFixedWidth(28)
        into.clicked.connect(lambda: self.canvas.zoom_by(1))
        zoom_box.addWidget(into, 0)
        self._zoom_buttons.append(into)
        for name, slot in (("适应", self._fit), ("100%", self._actual_size)):
            button = QPushButton(name)
            button.setObjectName("evoGhost")
            button.setEnabled(False)
            button.setProperty("_evo_hand_cursor", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            zoom_box.addWidget(button, 0)
            self._zoom_buttons.append(button)
        tools.addWidget(zoom_host, 0)
        tools.addStretch(1)
        col.addLayout(tools)
        col.addWidget(self.canvas, 1)
        #: `.ui-cal-canvas-foot`（`:148-152`）：原图尺寸 / 那句提示 / 光标坐标
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.canvas_size = QLabel("")
        self.canvas_size.setObjectName("evoLoNote")
        foot.addWidget(self.canvas_size, 0)
        hint = QLabel("滚轮缩放 · 空格或中键拖动")
        hint.setObjectName("evoLoNote")
        foot.addWidget(hint, 0)
        foot.addStretch(1)
        self.canvas_cursor = QLabel("")
        self.canvas_cursor.setObjectName("evoLoNote")
        foot.addWidget(self.canvas_cursor, 0)
        col.addLayout(foot)
        self._set_scale(self.canvas.zoom())
        return card

    # ---------- 第 114 轮那几个槽 ----------
    def _set_mode(self, mode):
        """「绘制新框」/「平移」互斥（网页那两个按钮 `aria-pressed`）。"""
        self.canvas.set_mode(mode)
        for key, button in self.mode_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == mode)
            button.blockSignals(False)
            #: ⚠ 第 270 轮：`tools_ui_calibration.html:130-131` `aria-pressed`——
            #: 网页读屏念「已按下」。壳里 setChecked 是视觉态，补 accessibleDescription
            button.setAccessibleDescription("已按下" if key == mode else "")
        return mode

    def _set_scale(self, value):
        """`.ui-cal-scale` 那个数（网页 JS 那句 `formatPercent`）。"""
        self.scale.setText(f"{round(float(value or 0) * 100)}%")
        return self.scale.text()

    def _set_cursor(self, x, y):
        self.canvas_cursor.setText(f"{int(x)},{int(y)}")
        return self.canvas_cursor.text()

    def _fit(self):
        return self.canvas.fit()

    def _actual_size(self):
        return self.canvas.actual_size()

    def _box_drawn(self, x, y, width, height):
        """「绘制新框」拖完那一个：起个不重名的名字挂上去（网页 JS `:1520` 那个 `box_N`）。"""
        name = f"box_{len(self._boxes) + 1}"
        while name in self._boxes:
            name += "x"
        self._boxes[name] = {"pixel_roi": (int(x), int(y), int(width), int(height)), "label": name}
        self.canvas.set_boxes(self._boxes)
        self.canvas.select(name)
        self._pick(name)
        self.inspector.set_fields(self._data.get("fields") or [], self._boxes)
        self._mark_dirty()  # ⚠ 第 153 轮
        self._say(f"加了「{name}」：{int(width)}×{int(height)}。")
        return name

    def _refresh_matches(self):
        """`.ui-cal-match` 那个下拉（模板 `:113-116`）：没截图就 disabled、写「没有可用截图」。"""
        rows = (self._data.get("recent_matches") or [])
        self.match.blockSignals(True)
        self.match.clear()
        self.match.addItem("没有可用截图" if not rows else "选择截图", None)
        for row in rows:
            self.match.addItem(str(row.get("ended_at") or ""), row.get("match_id"))
        self.match.setEnabled(bool(rows))
        self.match.blockSignals(False)
        return len(rows)

    def _from_match(self):
        """「历史战绩」选一条 → 那局的识别截图上图（`/image/from-match`）。

        ⚠ 第 153 轮：网页 `:1089` match change 先过 `guardUnsaved` —— 壳里同样包一层。"""
        match_id = self.match.currentData()
        if not match_id:
            return None
        path = match_image_path(self._match_evidence(match_id))
        if path is None:
            self._say("找不到这局可用的识别截图")
            return None
        return self._guard_unsaved(lambda: self.set_image(path))

    def _match_evidence(self, match_id):
        try:
            import storage

            with storage.connect(self._conn) as conn:
                row = storage.get_match(conn, match_id)
            return (row or {}).get("evidence_path")
        except Exception:  # noqa: BLE001
            return None

    def _refresh_profiles(self):
        """「已保存配置」那个下拉（模板 `:120` 那个 `#ui-cal-profiles`）。"""
        rows = self.profiles
        self.profiles_box.blockSignals(True)
        self.profiles_box.clear()
        self.profiles_box.addItem("没有已保存配置" if not rows else "选一份配置", None)
        for row in rows:
            self.profiles_box.addItem(str(row.get("profile_id") or ""), row.get("profile_id"))
        self.profiles_box.setEnabled(bool(rows))
        self.profiles_box.currentIndexChanged.connect(lambda _index: self._profile_picked())
        self.profiles_box.blockSignals(False)
        for button in (self.export_btn, self.delete_btn):
            button.setEnabled(False)
        return len(rows)

    def _profile_picked(self):
        """选了一份配置 → 导出、删除两颗跟着能点（网页 JS `:1084` 那个 `syncProfileButtons`）。"""
        picked = bool(self.profiles_box.currentData())
        self.export_btn.setEnabled(picked)
        self.delete_btn.setEnabled(picked)
        return picked

    def _load_profile(self):
        """把选中的那份配置搬到画布上（`store.load`）。"""
        profile_id = self.profiles_box.currentData()
        self._profile_picked()
        if not profile_id:
            return None
        store = (self._data.get("store")) or ProfileStore()
        profile = store.load(profile_id)
        if profile is None:
            self._say(f"找不到配置 {profile_id}")
            return None
        data = profile.to_dict()
        self._boxes = {name: dict(entry) for name, entry in (data.get("fields") or {}).items()}
        self.canvas.set_boxes(self._boxes)
        self.inspector.set_fields(self._data.get("fields") or [], self._boxes)
        self._pick(self.canvas.selected())
        self._say(f"载入「{profile_id}」：{len(self._boxes)} 个框。")
        return profile

    def _import_profile(self):
        """「导入 JSON」（`/profile/import`）：挑一个文件 → `store.import_json`。"""
        path, _filter = QFileDialog.getOpenFileName(self, "导入校准 JSON", "", "JSON (*.json);;所有文件 (*)")
        if not path:
            return None
        store = (self._data.get("store")) or ProfileStore()
        try:
            raw = Path(path).read_text(encoding="utf-8")
            profile = store.import_json(raw)
        except (OSError, ValueError) as error:
            self._say(f"导入失败：{error}")
            return None
        self._refresh_history()
        self._say(f"已导入「{profile.profile_id}」。")
        return profile

    def _export_profile(self):
        """「导出配置」（`/profile/export/<id>`）：`store.export_json` 存一份出来。"""
        profile_id = self.profiles_box.currentData()
        if not profile_id:
            return None
        store = (self._data.get("store")) or ProfileStore()
        path, _filter = QFileDialog.getSaveFileName(self, "导出校准配置", f"{profile_id}.json", "JSON (*.json)")
        if not path:
            return None
        try:
            Path(path).write_text(store.export_json(profile_id), encoding="utf-8")
        except OSError as error:
            self._say(f"导出失败：{error}")
            return None
        self._say(f"已导出到 {path}。")
        return path

    def _delete_profile(self):
        """「删除配置」（`/profile/reset` 那一档的 `store.delete`）。"""
        profile_id = self.profiles_box.currentData()
        if not profile_id:
            return None
        store = (self._data.get("store")) or ProfileStore()
        try:
            store.delete(profile_id)
        except (OSError, ValueError) as error:
            self._say(f"删除失败：{error}")
            return None
        self._refresh_history()
        self._say(f"已删除「{profile_id}」。")
        return True

    def _auto_calibrate(self):
        """「自动校准」（`/auto-calibrate` 那一档）：拿画布上那张图跑一遍自动认框。"""
        if self.canvas._pixmap is None:
            self._say("先上传一张截图")
            return None
        size = self.canvas.image_size()
        boxes = boxes_for(self.page_type.currentData(), size, self.language.currentData(),
                          aspect_of(self.aspect.currentData()))
        if not boxes:
            self._say("这一页没有官方默认框")
            return None
        self._boxes = {name: dict(entry) for name, entry in boxes.items()}
        self.canvas.set_boxes(self._boxes)
        self.inspector.set_fields(self._data.get("fields") or [], self._boxes)
        self._pick(self.canvas.selected())
        self._say(f"自动认了 {len(self._boxes)} 个框。")
        return len(self._boxes)

    # ---------- 第 114 轮（下半）：试读 / 自动校准 / 重校准 ----------
    def _worker_env(self):
        """`_environment()` 那一层：页面类型 + 语言 + 比例 + 黑边。"""
        return {"page_type": self.page_type.currentData(), "language": self.language.currentData(),
                "aspect": aspect_of(self.aspect.currentData())}

    def _image_path(self):
        """画布上那张图的路径（`stage_image` 搬进工作区那一份）。"""
        path = getattr(self, "_image", None)
        return str(path) if path else None

    def _payload(self, action, **extra):
        """试读 / 校准那个 payload（`_run_calibration` 那一层拼的）。没图回 `None`。"""
        image = self._image_path()
        if image is None:
            return None
        payload = {"action": action, "image_path": image, **self._worker_env()}
        size = self.canvas.image_size()
        if size[0] and size[1]:
            payload["content_rect"] = bars_to_content_rect(size, self._data.get("bars"))
        payload.update(extra)
        return payload

    def test_field(self):
        """「测试当前框」（`/test-field`）：选中那个框跑一次 OCR，识别值 / 原文 / 置信度 / 耗时写进检查器。"""
        name = self.canvas.selected()
        box = self._boxes.get(name)
        payload = self._payload("test_field", field_name=name, pixel_roi=box_rect(box) if box else None,
                                field_roi=box_rect(box) if box else None)
        if payload is None:
            self._say("先上传一张截图")
            return None
        reply = run_worker(payload, timeout=30)
        if not reply.get("ok"):
            self._say(str(reply.get("error") or "试读没跑起来"))
            return reply
        result = reply.get("result") or {}
        # 置信度那个键在 `validator` 那边叫 `score`（不是 `confidence`）
        self.inspector.set_reading(result.get("value"), result.get("raw") or result.get("text"),
                                   result.get("score") if result.get("score") is not None
                                   else result.get("confidence"), _took(result))
        self._say(f"{box_label(name, self._boxes)}：{result.get('value') or '—'}"
                  f"（{result.get('status') or '—'}）")
        return reply

    def test_all(self):
        """「测试全部字段」（`/test-all`）：整页一起试读 + 交叉校验那一块。"""
        payload = self._payload("test_all", field_rois={name: box_rect(box) for name, box in self._boxes.items()})
        if payload is None:
            self._say("先上传一张截图")
            return None
        reply = run_worker(payload, timeout=90)
        if not reply.get("ok"):
            self._say(str(reply.get("error") or "试读没跑起来"))
            return reply
        result = reply.get("result") or {}
        fields = result.get("fields") or {}
        self.inspector.set_problems(problems_of(reply, key=self._check_key()))
        good = sum(1 for one in fields.values() if isinstance(one, dict) and one.get("status") == "ok")
        self._say(f"{good} / {len(fields)} 项试读正常")
        return reply

    def _check_key(self):
        """交叉校验那个 `key`（JS `checkKey()`）：框变了就作废、写「识别框已修改，请重新测试全部字段」。"""
        import hashlib
        import json as _json

        blob = _json.dumps({name: box_rect(box) for name, box in sorted(self._boxes.items())},
                           ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def recalibrate_field(self):
        """「重校准当前框」（`/recalibrate-field`）：只有战绩总结页那一种（蓝图 `:567`）。"""
        name = self.canvas.selected()
        if self.page_type.currentData() != "summary":
            self._say("单框重校准适用于战绩总结页")
            return None
        payload = self._payload("recalibrate_field", field_name=name,
                                current_roi=box_rect(self._boxes.get(name, {})))
        if payload is None:
            self._say("先上传一张截图")
            return None
        reply = run_worker(payload, timeout=60)
        if not reply.get("ok"):
            self._say(str(reply.get("error") or "重校准没跑起来"))
            return reply
        result = reply.get("result") or {}
        roi = result.get("pixel_roi") or result.get("roi")
        if roi and name in self._boxes:
            entry = dict(self._boxes[name])
            entry["pixel_roi"] = tuple(int(part) for part in roi)
            self._boxes[name] = entry
            self.canvas.set_boxes(self._boxes)
            self._pick(name)
            self._say(f"{box_label(name, self._boxes)} 重校准成 {tuple(int(part) for part in roi)}。")
        else:
            self._say("重校准没给出新坐标")
        return reply

    def _auto_calibrate(self):
        """「自动校准」（`/auto-calibrate`）：跑一遍、诊断块写出来、认出来的框搬上画布。"""
        if self.page_type.currentData() == "custom":
            self._say("通用试读不支持自动校准")
            return None
        payload = self._payload("auto_calibrate", confirmed_fields=self._confirmed(),
                                unconfirmed_fields=[], force_overwrite=False)
        if payload is None:
            self._say("先上传一张截图")
            return None
        reply = run_worker(payload, timeout=90)
        if not reply.get("ok"):
            self._say(str(reply.get("error") or "自动校准没跑起来"))
            return reply
        page = self.page_type.currentData()
        self.inspector.set_diagnosis(diagnosis_of(reply, PAGE_LABEL.get(page, "")))
        self.inspector.set_problems(problems_of(reply, key=self._check_key()))
        result = reply.get("result") or {}
        profile = result.get("profile") or {}
        fields = profile.get("fields") or {}
        if fields:
            self._boxes = {name: dict(entry) for name, entry in fields.items()}
            self.canvas.set_boxes(self._boxes)
            self.inspector.set_fields(self._data.get("fields") or [], self._boxes)
            uncertain = [str(one) for one in (result.get("uncertain_fields") or [])]
            self.inspector.set_uncertain(bool(uncertain))
            self._pick(self.canvas.selected())
            self._say(f"自动认了 {len(self._boxes)} 个框" + (f"，{len(uncertain)} 项待微调" if uncertain else "。"))
        else:
            self._say("没认出来，画布上的框留着")
        return reply

    def _confirmed(self):
        """已人工确认那几个框（`confirmed_fields`）。"""
        return {name: box_rect(box) for name, box in self._boxes.items() if box.get("verified")}

    def _set_canvas_enabled(self, on):
        """有图了才有意义的那一排（网页 JS 那一堆 `disabled`）：绘制 / 平移 / 缩放五颗 / 自动校准。"""
        for button in list(self.mode_buttons.values()):
            button.setEnabled(bool(on))
        for widget in getattr(self, "_zoom_buttons", ()) or ():
            widget.setEnabled(bool(on))
        self.auto_btn.setEnabled(bool(on))
        return bool(on)

    # ---------- 数据 ----------
    def showEvent(self, event):
        QWidget.showEvent(self, event)
        if not self._loaded:
            self._loaded = True
            self.reload()

    def reload(self):
        self._data = collect(self._conn, self.page_type.currentData(), self.language.currentData(),
                             aspect_of(self.aspect.currentData()))
        self.set_data(self._data)
        return self._data

    def set_data(self, data):
        self._data = data or {}
        self._boxes = dict(data.get("boxes") or {})
        self._undo = []
        self._redo = []
        self.canvas.set_boxes(self._boxes)
        self.inspector.set_fields(data.get("fields") or [], self._boxes)
        self.inspector.test_all.setEnabled(bool(self._boxes))
        self._pick(self.canvas.selected())
        self.wizard.set_status(data.get("status") or {})
        self._refresh_history()
        self._set_canvas_enabled(self.canvas.has_image())
        self._say(f"{len(self._boxes)} 个识别框。")
        self.apply_theme()
        return data

    def _refresh_history(self):
        """两份下拉：「历史战绩」和「已保存配置」（模板 `:113`、`:120`）。

        ⚠ 第 114 轮：原来只有一句 `self.profiles = profiles` —— 存下来**没人读**
        （第 56 类那一族「搬过来的东西没有消费者」）。"""
        self.profiles = self._data.get("profiles") or []
        self._refresh_matches()
        self._refresh_profiles()
        return self.profiles

    def _say(self, text):
        self.status.setText(text)
        #: ⚠ 第 258 轮：`tools_ui_calibration.html:208` `role="status" aria-live="polite"`
        #: ——网页读屏自动播报「校准状态」。壳里 status 是 QLabel，变文字要
        #: setAccessibleDescription 才播报——同步
        self.status.setAccessibleDescription(text)

    # ---------- 脏标记 + 未保存守卫（⚠ 第 153 轮）----------
    def _mark_dirty(self):
        """徽标亮起来（模板 `:210` `#ui-cal-dirty` 那个徽标，网页 JS `:473` `updateBadge`）。"""
        self._dirty = True
        badge = getattr(self, "dirty_badge", None)
        if badge is not None:
            badge.setVisible(True)

    def _clear_dirty(self):
        """存完 / 换图 / 载入默认之后徽标灭掉。"""
        self._dirty = False
        badge = getattr(self, "dirty_badge", None)
        if badge is not None:
            badge.setVisible(False)

    def _guard_unsaved(self, then):
        """画布上有没保存的修改 → 先问一句（网页 `ui_calibration.js:687` `guardUnsaved`）。

        三个按钮照模板 `:220-224`：取消 / 放弃修改并继续 / 保存并继续。
        ⚠ 网页那边 `hasUnsavedChanges()`（`:83`）逐框比画布和已存配置；壳里用 `_dirty` 标志
        （拖 / 画 / 改数字置上，存 / 载入 / 换图清掉）—— 粗一点，但不漏要紧的三条路：
        上传截图、恢复默认、切历史战绩截图（JS `:227` / `:1089` 那两处 guard 的壳里版）。
        """
        from PySide6.QtWidgets import QMessageBox  # noqa: PLC0415  ⚠ 文件头那批是懒的

        if not self._dirty:
            return then()
        box = QMessageBox(self.window() if self.window() is not None else self)
        box.setObjectName("evoCalGuard")
        box.setWindowTitle(GUARD_TITLE)
        box.setText(GUARD_TEXT)
        box.setStandardButtons(QMessageBox.StandardButton.Cancel)
        box.addButton(GUARD_DISCARD, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(GUARD_SAVE, QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        got = box.exec()
        #: ⚠ `exec()` 回的是被点那颗的 role **整数值**；`ButtonRole` 那支 `int()` 转不动
        #: （PySide6 的 scoped enum），用 `.value` 比
        if got == QMessageBox.ButtonRole.AcceptRole.value:
            #: ⚠ 第 155 轮（Relogys 第 14 轮复审备注①）：「保存并继续」原来跑完
            #: `save_profile()` 就无条件落进 `then()`——保存**失败**（回 None：
            #: `make_profile` 拒了或 `store.save` 炸了，脏标记没清）动作照跑，
            #: 没存的修改被 `then()` 冲掉。网页 `ui_calibration.js:687` `guardUnsaved`
            #: 同一规矩（`test_ui_calibration_panel.py:1145` 用例 2：保存失败中止切换、
            #: 保留画布编辑并回滚下拉框）——没存成就中止，跟按了取消一样
            if self.save_profile() is None:
                return None
        if got in (QMessageBox.ButtonRole.AcceptRole.value, QMessageBox.ButtonRole.DestructiveRole.value):
            return then()
        return None

    # ---------- 画布 ----------
    def _pick(self, name):
        self.inspector.show_box(name, self._boxes.get(name), self._data.get("fields"))
        return name

    def _delete_box(self):
        """删除框按钮 / Delete 键（web `:170`）：画布拿掉、检查器重同步、
        说一句。返回删掉的名字；没选中返回 None。"""
        name = self.canvas.delete_selected()
        if name is None:
            return None
        self._boxes.pop(name, None)
        selected = self.canvas.selected()
        if selected is None:
            self.inspector.show_box(None, None, self._data.get("fields"))
        else:
            self.inspector.show_box(selected, self._boxes.get(selected), self._data.get("fields"))
        self.canvas.set_boxes(self._boxes, selected=selected)
        self._say(f"删了框「{name}」。")
        return name

    def _delete_key(self):
        """Delete 键那颗 QShortcut 的入口——输入框聚焦时不开火（同 _paste_clip）。"""
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            return None
        return self._delete_box()

    def _shortcut_undo(self):
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            return None
        return self._undo_click()

    def _shortcut_redo(self):
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            return None
        return self._redo_click()

    def _row_changed(self, row):
        item = self.inspector.list.item(row)
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        self.canvas.select(name)
        self._pick(name)

    def _changed(self):
        name = self.canvas.selected()
        if name not in self._boxes:
            return
        self._push(self._boxes[name])
        set_box_rect(self._boxes[name], **self.inspector.values())
        self.canvas.update()
        self._mark_dirty()  # ⚠ 第 153 轮
        self._say(f"{box_label(name, self._boxes)} 改成 {self.inspector.values()}")

    def _moved(self, name, left, top, width, height):
        if name not in self._boxes:
            return
        self._push(self._boxes[name])
        set_box_rect(self._boxes[name], left, top, width, height)
        self.inspector.show_box(name, self._boxes[name], self._data.get("fields"))
        self._mark_dirty()  # ⚠ 第 153 轮
        self._say(f"{box_label(name, self._boxes)} 拖到 ({left}, {top})")

    def _push(self, box):
        """撤销栈（网页那边是 JS 的 undo/redo 两个数组）。"""
        self._undo.append(dict(box))
        self._redo = []
        self.undo_btn.setEnabled(True)
        self.redo_btn.setEnabled(False)

    def _undo_click(self):
        name = self.canvas.selected()
        if not self._undo or name not in self._boxes:
            return
        self._redo.append(dict(self._boxes[name]))
        self._boxes[name] = self._undo.pop()
        self.canvas.set_boxes(self._boxes, name)
        self._pick(name)
        self.redo_btn.setEnabled(True)
        self.undo_btn.setEnabled(bool(self._undo))
        return self._boxes[name]

    def _redo_click(self):
        name = self.canvas.selected()
        if not self._redo or name not in self._boxes:
            return
        self._undo.append(dict(self._boxes[name]))
        self._boxes[name] = self._redo.pop()
        self.canvas.set_boxes(self._boxes, name)
        self._pick(name)
        self.undo_btn.setEnabled(bool(self._undo))
        return self._boxes[name]

    # ---------- 那几颗按钮 ----------
    def pick_image(self):
        """「上传截图」：文件对话框 → 搬进工作区 → 画到画布上。

        ⚠ 第 153 轮：网页 `:227` `uploadPicture` 先过 `guardUnsaved` —— 壳里同样包一层。"""
        def _pick():
            path, _filter = QFileDialog.getOpenFileName(self, "选择截图", "", "图片 (*.png *.jpg *.jpeg *.webp)")
            return self.load_image(path) if path else None

        return self._guard_unsaved(_pick)

    def load_image(self, path):
        target, size, _why = stage_image(path)
        return self.set_image(target, size)

    def set_image(self, path, size=None):
        """把一张图搬上画布（「上传截图」和「历史战绩」两条路都走这儿）。

        ⚠ 第 114 轮：原来只有 `load_image` 一条路、里面直接 `set_pixmap` ——
        画布工具条那一排（缩放五颗 / 绘制 / 平移 / 自动校准）和底栏那个尺寸
        没人去 enable / 刷新，图上了也还是灰的。"""
        target = Path(str(path))
        if size is None:
            pixmap = QPixmap(str(target))
            size = (pixmap.width(), pixmap.height())
        else:
            size = dimensions(*size)
        self._image = target  # 试读 / 自动校准要拿它当 `image_path`（第 114 轮）
        self.canvas.set_pixmap(QPixmap(str(target)))
        self.canvas.fit()
        self._clear_dirty()  # ⚠ 第 153 轮：换了一张图，上一张那些框的脏状态不算数了
        self.save_annotated.setEnabled(True)
        self.save.setEnabled(True)
        self.inspector.add_btn.setEnabled(True)
        self._set_canvas_enabled(True)
        self.canvas_size.setText(f"{size[0]}×{size[1]}")
        self._set_scale(self.canvas.zoom())
        self._say(f"截图 {size[0]}×{size[1]}，缩放 {self.canvas.zoom():.2f}×。")
        return target, size

    def load_official(self):
        """「载入官方默认框」（网页是 POST /defaults）。

        ⚠ 第 153 轮：网页那边 reset / 载入默认也过 `guardUnsaved` —— 画布上有没存的修改
        先问一句；壳里包 `_guard_unsaved()`（「恢复默认」和「载入官方默认框」两颗都走这儿）。"""
        def _load():
            data = boxes_for(self.page_type.currentData(), self._data.get("size") or (1920, 1080),
                             self.language.currentData(), aspect_of(self.aspect.currentData()))
            self._boxes = data
            self.canvas.set_boxes(self._boxes)
            self.inspector.set_fields(self._data.get("fields") or [], self._boxes)
            self._pick(next(iter(self._boxes), None))
            self._clear_dirty()
            self._say(f"载入官方默认框 {len(self._boxes)} 个。")
            return self._boxes

        return self._guard_unsaved(_load)

    def _toggle_wizard(self, active):
        """「开始校准向导」/「结束向导」（`start-auto-calibration` / `stop-auto-calibration`）。

        网页那边还会跑 live_auto 那条子进程链，壳里第 24 轮接。"""
        from ui_calibration import state as cal_state

        try:
            cal_state.set_guided_calibration(active)
        except (OSError, ValueError):
            #: ⚠ 第 232 轮：`tools_ui_calibration.html:37` 那个 `[data-cal-wizard-error]`
            #: （`role="status"` hidden）——网页 `bindStatusForm`（calibration_notices.js:191-210）
            #: 开启/结束失败时写「没能开启校准向导，请重试。」；壳里原来 except 吞掉
            #: 还照喊「向导已开始」——失败也念成功
            self._say("没能" + ("开启" if active else "结束") + "校准向导，请重试。")
            return active
        self._say("向导已" + ("开始" if active else "结束") + "。")
        return active

    def save_profile(self):
        """「保存校准配置」（`ProfileStore.save`）：把画布上那些框存成一份配置。

        ⚠ 第 147 轮（PR #297 评审）：尺寸原来拿 `_data["size"]`（collect 没传 resolution
        时默认 1920×1080）——2560×1440 的合成图存出来就是 1920×1080，归一化框全偏。
        画布上有图就按**原图尺寸**存。"""
        store = (self._data.get("store")) or ProfileStore()
        page = self.page_type.currentData()
        pix = getattr(self.canvas, "_pixmap", None)
        if pix is not None and pix.width() and pix.height():
            size = (pix.width(), pix.height())
        else:
            size = tuple(self._data.get("size") or (1920, 1080))
        profile = self.make_profile(page, size)
        if profile is None:
            return None
        try:
            path = store.save(profile)
        except Exception as error:  # CalibrationValidationError 之类
            self._say(f"保存失败：{error}")
            return None
        self._clear_dirty()  # ⚠ 第 153 轮：存完了，徽标灭掉
        self._refresh_history()
        #: ⚠ 第 147 轮：没全部人工确认过的存出来是**草稿**（`verified=False`，解析器
        #: `:353` 那道闸门不认），提示一句，别让人以为存完就生效了
        if profile.verified:
            self._say(f"已保存 {len(self._boxes)} 个框。")
        else:
            self._say(f"已保存 {len(self._boxes)} 个框（草稿：还有框没人工确认，识别时不会用它）。")
        return path

    def save_image(self):
        """「保存标注图」：画布上那些框画到原图上存一份。"""
        if self.canvas._pixmap is None:
            return None
        path, _filter = QFileDialog.getSaveFileName(self, "保存标注图", "calibration.png", "PNG (*.png)")
        if not path:
            return None
        from PIL import Image, ImageDraw

        target = Path(path)
        pix = self.canvas._pixmap
        with Image.open(str(_temp_copy(pix))) as image:
            draw = ImageDraw.Draw(image)
            for name in self._boxes:
                left, top, width, height = box_rect(self._boxes[name])
                draw.rectangle((left, top, left + width, top + height), outline=(240, 72, 60), width=2)
            image.save(target)
        self._say(f"标注图存到 {target.name}。")
        return target

    def make_profile(self, page, size, fields=None):
        """把画布上那些框拼成一份配置。

        `CalibrationProfile` 是 @dataclass，**没有 .new()**；而 `from_dict` 会逐字段校验（fields 的键
        必须跟 field 一致、page_type 得在 SUPPORTED_PAGES 里、profile_id 有格式要求），所以拼完 kwargs
        直接走 from_dict 校验一遍。拼不出来（页面不认、字段不认、id 不合法）回 None。"""
        from ui_calibration import CalibrationProfile

        lang = self.language.currentData() if hasattr(self, "language") else "zh-CN"
        stamps = datetime.now(timezone.utc).isoformat()
        payload = {}
        for name, box in (fields if fields is not None else self._boxes).items():
            rect = box_rect(box) if box else (0, 0, 0, 0)
            width, height = max(1, size[0]), max(1, size[1])
            payload[name] = {
                "field": name,
                # FieldCalibration 只认这九个键：field / normalized_roi / base_roi / anchor /
                # anchor_offset / source / verified / user_confirmed / confidence。
                # normalized_roi 是 0–1 的归一化矩形，base_roi 是原图像素，两个都得给。
                "normalized_roi": [rect[0] / width, rect[1] / height, rect[2] / width, rect[3] / height],
                "base_roi": list(rect),
                "anchor": (box or {}).get("anchor") or "top",
                "source": "manual",
                "verified": bool((box or {}).get("verified")),
                "user_confirmed": bool((box or {}).get("confirmed")),
            }
        kwargs = {"profile_id": f"{page}_{size[0]}x{size[1]}_{lang}", "resolution": tuple(size),
                  "content_rect": (0, 0, size[0], size[1]), "fields": payload, "created_at": stamps,
                  "updated_at": stamps, "page_type": page, "language": lang, "official_fingerprint": "",
                  "source": "manual",
                  # ⚠ 第 147 轮（PR #297 评审）：原来写死 False——字段全人工确认过也白搭，
                  # 解析器 `resolver.py:353` 那道 `p.verified is True` 的闸门一份都不认。
                  # 全部字段都确认过才算验证通过；差一个就是草稿（save_profile 里提示）
                  "verified": bool(payload) and all(f["verified"] for f in payload.values())}
        try:
            return CalibrationProfile.from_dict(kwargs)
        except Exception as error:  # CalibrationValidationError
            self._say(f"配置拼不出来：{error}")
            return None

    # ---------- 测试要看的 ----------
    def boxes(self):
        return self._boxes

    def selected(self):
        return self.canvas.selected()

    def summary_text(self):
        return self.status.text()

    def field_names(self):
        return [entry["name"] for entry in (self._data.get("fields") or [])]

    def loaded(self):
        return self._loaded

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for widget in self.findChildren(QLabel):
            if widget.objectName() == "evoSectionTitle":
                widget.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")


#: 试读 / 自动校准那一支（`panel_ui_calibration._run_calibration` 的壳里版）。
#: 网页那边是子进程（`run_worker` 起 `ui_calibration/worker.py`），壳里同进程调
#: `execute_request()` 一样 —— `qt_calibration.py` 文件头第 17 行一直这么写着，
#: ⚠ 第 114 轮才接上：`Inspector.test_field` / `test_all` 两颗按钮**一个 `.connect()` 都没有**，
#: 「自动校准」「重校准当前框」「诊断块」「交叉校验块」四样整个没有。
WORKER_ACTIONS = ("test_field", "test_all", "test_raw", "auto_calibrate", "recalibrate_field")
#: 诊断那一枚徽章的三种 `mode`（JS `:429` 那个 `modes` 表）
DIAGNOSIS_MODES = {"auto": ("自动校准", "good"), "assisted": ("待微调", "warn"), "failed": ("没认出来", "bad")}


def run_worker(payload, timeout=90):
    """同进程跑一次试读 / 校准（`worker.execute_request`）。坏了回 `{ok: False, error: …}`。"""
    from ui_calibration.worker import execute_request

    try:
        return execute_request(dict(payload or {}))
    except Exception as error:  # noqa: BLE001  OCR / cv2 那一堆异常 worker 自己都兜了，这儿兜底
        return {"ok": False, "error": str(error) or "识别进程没跑起来"}


def diagnosis_of(reply, page_label=""):
    """`/auto-calibrate` 那个回包 → `diagnosis`（JS `:717` 那一支）。

    回 `{mode, label, tone, preserved: [名…], warnings: [句…]}`；认不出来回 `None`。"""
    result = (reply or {}).get("result") if isinstance(reply, dict) else None
    if not isinstance(result, dict) or result.get("mode") not in DIAGNOSIS_MODES:
        return None
    mode = result["mode"]
    label, tone = DIAGNOSIS_MODES[mode]
    warnings = [str(one) for one in (result.get("warnings") or [])]
    if mode == "failed":
        warnings.append(f"请检查截图是否为{page_label}，也可以手动框选并试读。")
    return {"mode": mode, "label": label, "tone": tone,
            "preserved": [str(one) for one in (result.get("preserved_fields") or [])],
            "warnings": warnings, "result": result}


def problems_of(reply, key=""):
    """`test_all` / `auto_calibrate` 那个回包里的「交叉校验」问题清单（JS `:695`、`:734`）。

    回 `{"key": key, "problems": [句…]}`；没有回空表。"""
    result = (reply or {}).get("result") if isinstance(reply, dict) else None
    if isinstance(result, dict) and isinstance(result.get("problems"), list):
        return {"key": key, "problems": [str(one) for one in result["problems"]]}
    return {"key": key, "problems": []}


def _took(result):
    """`validator` 那个回包里的耗时（毫秒那一种写法有 `took_ms` / `elapsed_ms` / `time_ms`）。"""
    # ⚠ `validator` 那个回包里的键就叫 `ms`（跑一次真 OCR 量出来的：
    # `{'name': 'placement', 'value': 3, 'raw': '3', 'score': 0.99999, 'ms': 300.85, 'status': 'ok'}`）
    for key in ("ms", "took_ms", "elapsed_ms", "time_ms", "took"):
        value = (result or {}).get(key)
        if value not in (None, ""):
            return f"{round(float(value))} ms" if isinstance(value, (int, float)) else str(value)
    return None


def _temp_copy(pixmap):
    """QPixmap 落一份临时 PNG 给 PIL 画框用。"""
    import tempfile

    handle, name = tempfile.mkstemp(suffix=".png")
    os.close(handle)
    pixmap.save(name, "PNG")
    return Path(name)


import os  # noqa: E402  （save_image 里 os.close 用）


__all__ += ["WizardCard", "CalibCanvas", "Inspector", "CalibrationPage"]
