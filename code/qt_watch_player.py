# -*- coding: utf-8 -*-
"""看直播那一页的 Qt 那一半（阶段 5 第 44 轮，接在 qt_watch_player.py 的纯逻辑后面）。

模板 503–735 那 233 行多屏格子 + 1137–1455 那 319 行播放器 → 七个类。

mpegts.js 换掉了：`QtMultimedia` 的 `QVideoWidget` 自带 FFmpeg，FLV（斗鱼）和 MPEG-TS（抖音、登录了的 B站、
Twitch 经本机中转）都能直接喂进去，不需要那 270 KB 的 JS 解封装。
"""
from __future__ import annotations

import qt_watch as W
from qt_watch import (BAR_AGAIN_MS, BAR_HIDE_MS, DM_MAX_LEN, VOLUME_DEFAULT,
                      cell_muted, danmaku_duration, danmaku_rows, icon_glyph, muted_text, play_text,
                      settle_cells, volume_of)

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QSlider, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from qt_overview import _Themed  # 主题那一套（colors() / set_theme）

BAR_HEIGHT = 40  # 控制条那一行多高
CELL_MIN = 160  # 一格的宽和高至少这么多
CELL_GAP = 6  # 格子和格子之间
DANMAKU_ITEMS = 40  # 一层最多同时飘几条（多的丢掉）


class _T2(_Themed, QFrame):
    """带主题的 QFrame（模板那些 div 那一档）。"""


def _parent(parent):
    return parent if isinstance(parent, QWidget) else None


class IconBtn(QToolButton):
    """控制条上那种只有图标的按钮（模板 1163 那个 control(label, name)）。

    ⚠ 第 377 轮复查：`esports_watch.html:28-70` 30 处 aria-hidden="true"——svg 图标 16
    + watch-sep + es-live-dot 那些装饰件。壳里 IconBtn 是 QToolButton setText(glyph)
    手搓字形（不是 svg），glyph 字符读屏会念但 setAccessibleName(label) 已报按钮名
    （glyph 是装饰、label 是语义，aria-hidden 等价，这条是复查）。
    """

    def __init__(self, name, label="", parent=None):
        super().__init__(_parent(parent))
        self.icon_name = name
        self._label = label
        self.setObjectName("evoWatchCtl")
        self.setCursor(Qt.PointingHandCursor)
        self.setText(self.glyph())
        self.setToolTip(label)
        self.setAccessibleName(label)

    def glyph(self):
        return icon_glyph(self.icon_name)

    def set_icon(self, name):
        self.icon_name = name
        self.setText(self.glyph())

    def set_label(self, label):
        self._label = label
        self.setToolTip(label)
        self.setAccessibleName(label)

    def apply_theme(self):
        pass


#: 「你选的清晰度和音量」记在这两个键里（网页那边是窗口缓存 `webview\`，PRIVACY.md 第二节）
VOLUME_KEY = "watch_volume"
QUALITY_KEY = "watch_quality"


def saved_volume(default=VOLUME_DEFAULT):
    """上次那个音量，0–1（`volume_of()` 那一档）。没记过用缺省（`VOLUME_DEFAULT` 是 0–100 那个整数）。

    ⚠ 存进去的是 0–1（`save_volume` 那侧 `self._volume` 已经归一过），读出来**别再
    `volume_of()` 一次** —— 那会把 0.7 当成「0.7 / 100」夹成 0.007，音量条直接到底"""
    import app_settings

    got = app_settings.get(VOLUME_KEY, None)
    if got is None:
        return volume_of(default)
    try:
        value = float(got)
    except (TypeError, ValueError):
        return volume_of(default)
    return value if 0.0 <= value <= 1.0 else volume_of(value)


def save_volume(value):
    """记一下（0–1 那个小数）。存不进去也不影响用。"""
    try:
        import app_settings

        app_settings.set_value(VOLUME_KEY, round(float(value), 3))
        return True
    except Exception:  # noqa: BLE001
        return False


def saved_quality():
    """上次那个清晰度（那一档的 id）。没记过是空串。"""
    try:
        import app_settings

        return str(app_settings.get(QUALITY_KEY, "") or "")
    except Exception:  # noqa: BLE001
        return ""


def save_quality(qid):
    """记一下（那一档的 id）。空串等于清掉。"""
    try:
        import app_settings

        app_settings.set_value(QUALITY_KEY, str(qid or ""))
        return True
    except Exception:  # noqa: BLE001
        return False


class PlayerBar(_T2, QFrame):
    """控制条那一行（模板 1196–1243 那个 bar）：播放 / 刷新 / 静音 / 音量 / 弹幕 / 设置 / 清晰度 / 全屏。

    平时藏着，鼠标在画面上一动才出来（模板 1287 那套）。
    """

    asked_play = Signal()
    asked_reload = Signal()
    asked_mute = Signal()
    asked_full = Signal()
    asked_danmaku = Signal()
    asked_look = Signal()
    asked_volume = Signal(int)
    asked_quality = Signal(str)

    def __init__(self, parent=None, danmaku=True):
        super().__init__(_parent(parent))
        self.setObjectName("evoWatchBar")
        self.setFixedHeight(BAR_HEIGHT)
        self._muted = False
        self._volume = VOLUME_DEFAULT
        self._paused = False
        self._hover = False
        self._quality = ""
        self._qualities = []
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(4)
        self.play = IconBtn("pause", play_text(False))
        self.reload = IconBtn("refresh", "刷新（重新连接这一路直播）")
        self.mute = IconBtn("sound", muted_text(False))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setObjectName("evoWatchVolume")
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(80)
        self.volume.setAccessibleName("音量")
        # ⚠ 网页那边「你选的清晰度和音量」记在窗口缓存（`webview\`）里（PRIVACY.md 第二节），
        # Qt 壳没有那个缓存 → 每次开窗都回 70。现在记在 `settings.json`（`app_settings`）
        self.volume.setValue(int(round(saved_volume() * 100)))
        self.grow = QLabel("")
        self.grow.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.danmaku = IconBtn("text", "弹幕") if danmaku else None
        self.look = IconBtn("sliders", "弹幕设置") if danmaku else None
        self.quality = QPushButton("清晰度")
        self.quality.setObjectName("evoWatchQuality")
        self.quality.setEnabled(False)
        # ⚠ 网页那边点它弹一个菜单（模板 1196–1243 那个 bar 里 `.watch-quality` 那一格），
        # 壳里以前是一个 `setEnabled(False)` 的**死按钮**：`asked_quality` 第 44 轮就声明了、
        # `set_quality(qid)` 也写了，全仓库没有一处喂、没有一处接。现在挂一个 QMenu，
        # 每一项是平台给的那一档（斗鱼 `multirates`、B站 `acceptqualities`、抖音 `qualities`）
        self.quality_menu = QMenu(self.quality)
        self.quality_menu.setObjectName("evoWatchQualityMenu")
        self.quality.setMenu(self.quality_menu)
        self.full = IconBtn("full", "全屏")
        self.play.clicked.connect(lambda: self.asked_play.emit())
        self.reload.clicked.connect(lambda: self.asked_reload.emit())
        self.mute.clicked.connect(lambda: self.asked_mute.emit())
        self.full.clicked.connect(lambda: self.asked_full.emit())
        self.volume.valueChanged.connect(lambda value: self.asked_volume.emit(int(value)))
        for widget in (self.play, self.reload, self.mute, self.volume):
            row.addWidget(widget)
        row.addWidget(self.grow, 1)
        if self.danmaku is not None:
            self.danmaku.clicked.connect(lambda: self.asked_danmaku.emit())
            self.look.clicked.connect(lambda: self.asked_look.emit())
            row.addWidget(self.danmaku)
            row.addWidget(self.look)
        row.addWidget(self.quality)
        row.addWidget(self.full)

    # ---------- 状态 ----------
    def show_play(self, paused):
        self._paused = bool(paused)
        self.play.set_icon("play" if paused else "pause")
        self.play.set_label(play_text(paused))
        return self

    def show_sound(self, muted, volume):
        """静音那个图 + 音量条那个位置。

        `setValue` 会再发一次 valueChanged → asked_volume → WatchPlayer.set_volume → 把 _muted 冲掉
        （音量条那一格的位置变回来、静音白按了），所以挡一下信号。
        """
        off = bool(muted) or float(volume) == 0
        self.mute.set_icon("muted" if off else "sound")
        self.mute.set_label(muted_text(off))
        self.volume.blockSignals(True)
        self.volume.setValue(int(round(float(volume) * 100)))
        self.volume.blockSignals(False)
        return self

    def set_hover(self, on):
        self._hover = bool(on)

    def hover(self):
        return self._hover

    def quality_enabled(self, on):
        self.quality.setEnabled(bool(on))
        return self

    def set_quality(self, qid):
        self._quality = qid or ""
        self.quality.setText(f"清晰度 {self.quality_name(qid)}" if qid else "清晰度")
        return self

    def quality_name(self, qid):
        """那一档叫什么（菜单里写的名字，按钮上跟着）。"""
        for one in self._qualities:
            if str(one.get("id")) == str(qid):
                return str(one.get("name") or qid)
        return str(qid or "")

    def set_quality_items(self, items=None):
        """平台给的这一路有哪些清晰度（`[{"id", "name"}]`）。空的就是没得选，按钮灰掉。"""
        self._qualities = [dict(one) for one in (items or []) if isinstance(one, dict) and one.get("id") is not None]
        self.quality_menu.clear()
        for one in self._qualities:
            action = self.quality_menu.addAction(str(one.get("name") or one.get("id")),
                                                 lambda _=False, which=one: self._pick_quality(which))
            action.setData(str(one.get("id")))
        self.quality.setEnabled(bool(self._qualities))
        return len(self._qualities)

    def _pick_quality(self, one):
        """菜单里点的那一档。`QAction` 和 `{"id", "name"}` 那个 dict 都认
        （闭包给的是 dict，`triggered` 直接接的话给的是 QAction）。"""
        data = getattr(one, "data", None)
        if callable(data):
            one = {"id": str(data()), "name": ""}
        qid = str(one.get("id") or "")
        self.set_quality(qid)
        self.asked_quality.emit(qid)
        return qid
        return self

    def holding(self, waiting=False, menu=False, look=False):
        """该藏的时候有没有情况（模板 1292 那个 holdBar 里控制条这一半）。"""
        return bool(self._paused or self._hover or menu or look or waiting)

    def apply_theme(self):
        colors = self.colors()
        accent = colors.get("accent", "#F0B4C8")
        # ⚠ 第 108 轮：`self.look` 在 `danmaku=False` 那一档是 **None**（`:105` 那个三元），
        # 这个循环直接 `setStyleSheet` 就 `AttributeError`。以前没人喊 `WatchBar.apply_theme()`
        # 所以一直藏着 —— `_Themed.set_theme()` 往下每一个都喊一遍以后当场炸，
        # `_wire()` 半路断掉：录像页那条 `_media` 没喂上，
        # 「媒体真的解出来了」「时长对得上」两条跟着红（`run_all --quick` 抓出来的）
        for btn in (self.play, self.reload, self.mute, self.look, self.full):
            if btn is not None:
                btn.setStyleSheet(f"color: {accent};")
        return self


class DanmakuLayer(QWidget):
    """弹幕那一层：盖在画面上、不挡点击，文字从右往左飘（模板 939–962 那个 shoot）。"""

    def __init__(self, parent=None):
        super().__init__(_parent(parent))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._lanes = []  # [(文字, 颜色, 起点, 飘出时刻, 宽), ...]
        self._rows = []  # 每行下一次能用是什么时候
        self._font = 16
        self._opacity = 1.0
        self._speed = 3

    def set_opacity(self, value):
        self._opacity = min(1.0, max(0.0, int(value) / 100.0))
        self.update()
        return self

    def set_font(self, size):
        self._font = int(size)
        self.update()
        return self

    def lanes(self):
        return len(self._lanes)

    def shoot(self, text, color, width, now, own):
        """一条飘过去（模板 939）。挑一行前一条已经飘出画面左边了就用它；都占着就不显示（太密了看不清）。

        `self._rows` 是每行下一次能用的时刻（模板 951 那个 `rows` 数组）—— 一开始全是 0，谁先空谁用。
        """
        rows = danmaku_rows(width, self.height() or 360, 2, 100)
        while len(self._rows) < rows:
            self._rows.append(float("-inf"))  # 一开始谁都能用（0.0 会让 now - 0 判定成「很久以前」还算占着）
        self._rows = self._rows[:rows]
        gone = float(danmaku_duration(self._speed))
        index = None
        for pos, since in enumerate(self._rows):
            if now - float(since) >= gone:
                index = pos
                break
        if index is None:
            return False
        span = (self.height() or 360) * 0.5
        self._lanes.append([str(text)[:DM_MAX_LEN], color, 0.0, now, own, span * index / max(1, rows)])
        self._rows[index] = now
        self._lanes = self._lanes[-DANMAKU_ITEMS:]
        self.update()
        return True

    def tick(self, now, dt=0.03):
        """每帧往前挪（模板 960 那个 animate）：飘出左边界的扔掉。"""
        span = float(self.width())
        alive = []
        for item in self._lanes:
            text, color, start, since, own, top = item
            gone = float(danmaku_duration(self._speed)) / 1000.0
            if now - float(since) >= gone:
                continue
            item[2] = float(start) + (span + float(own)) * min(1.0, (now - float(since)) / gone)
            alive.append(item)
        self._lanes = alive
        self.update()
        return self

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont()
        font.setPixelSize(self._font)
        painter.setFont(font)
        for _text, color, start, _since, _own, top in self._lanes:
            painter.setPen(QColor(color or "#FF5A5A"))
            painter.drawText(QRect(0, int(top), self.width(), self._font + 4),
                             Qt.AlignLeft | Qt.AlignVCenter, _text)
        painter.end()

    def apply_theme(self):
        return self


class DanmakuLook(_T2, QFrame):
    """「弹幕设置」那个面板（模板 896–933）：四个滑杆 + 恢复默认。"""

    changed = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(_parent(parent))
        self.setObjectName("evoWatchDmPanel")
        self.setVisible(False)
        from qt_watch import DM_FIELDS

        col = QVBoxLayout(self)
        col.setContentsMargins(8, 6, 8, 6)
        col.setSpacing(4)
        head = QLabel("弹幕设置")
        head.setObjectName("evoWatchDmHead")
        col.addWidget(head)
        self._rows = []
        for field in DM_FIELDS:
            row = QHBoxLayout()
            label = QLabel(field["label"])
            slider = QSlider(Qt.Horizontal)
            slider.setObjectName("evoWatchDmRange")
            slider.setRange(int(field["min"]), int(field["max"]))
            slider.setSingleStep(int(field["step"]))
            slider.setValue(int(field["initial"]))
            value = QLabel(str(field["initial"]))
            value.setObjectName("evoWatchDmValue")
            slider.valueChanged.connect(lambda one=field, key=field["key"], widget=slider, tag=value:
                                        self._on_slide(key, widget, tag))
            row.addWidget(label)
            row.addWidget(slider, 1)
            row.addWidget(value)
            col.addLayout(row)
            self._rows.append((field, slider, value))
        reset = QPushButton("恢复默认")
        reset.setObjectName("evoWatchDmReset")
        reset.clicked.connect(lambda: self.reset())
        col.addWidget(reset, alignment=Qt.AlignRight)

    def _on_slide(self, key, slider, tag):
        from qt_watch import dm_value

        tag.setText(dm_value(key, slider.value()))
        self.changed.emit(key, int(slider.value()))

    def reset(self):

        for field, slider, tag in self._rows:
            slider.setValue(int(field["initial"]))
        return self

    def sync(self):
        for field, slider, tag in self._rows:
            tag.setText(__import__("qt_watch").dm_value(field["key"], slider.value()))
        return self

    def apply_theme(self):
        return self


def build_player(parent=None, danmaku=False, source=None):
    """一个 `WatchPlayer` + 它那块 `QVideoWidget` + 一个 `QMediaPlayer`。

    两处共用（第 96 轮）：`qt_recordings_watch._build_player()`（放一个录像那一页）和
    `qt_esports_watch._play_in()`（看直播那一格）。原来只有前者有，而且：

    - `except Exception: pass` 兜着 —— `player.setMedia(url)` 抛的
      `AttributeError`（PySide6 只导出 `setSource`）也被吃掉，
      `host.set_video(widget)` 一句都没执行（第 97 类）
    - `QVideoWidget(host)` 建了、`set_video()` 记了，**一句 `addWidget` 都没有**：
      画面不在版面上，量出来 100×30（`QLabel` 的默认尺寸）

    这里两样都办：`except` 收成 `ImportError`（只让「没装 QtMultimedia」这一支退化），
    画面 `insertWidget(0, …)` 铺在 `screen` 那个 layout 的最底下（控制条那一行
    `Qt.AlignBottom` 叠在上面，模板 1184 那个 `buildPlayer` 就是这个叠法）。

    没装 `PySide6-Addons` 就只剩控制条（`video()` 和 `player()` 都是 None）。
    """
    host = WatchPlayer(parent, danmaku=danmaku)
    widget = None
    try:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
    except ImportError:  # 只有「没装 QtMultimedia」这一支算退化，别的都该炸出来
        pass
    else:
        widget = QVideoWidget(host.screen)
        widget.setMinimumSize(0, 0)
        layout = host.screen.layout()
        if layout is not None:
            # ① 控制条从 layout 里摘出来（**还是 `screen` 的孩子**，位置走 `_place_bar`）——
            # 横向 layout 里两项是并排的，不摘出来画面和控制条抢宽度
            idx = layout.indexOf(host.bar)
            if idx >= 0:
                item = layout.takeAt(idx)
                moved = item.widget()
                if moved is not None:
                    moved.setParent(host.screen)
                layout.removeItem(item)
            # ② 画面铺满整个 screen，stretch 全给它
            layout.addWidget(widget)
            layout.setStretch(0, 1)
            host._place_bar()
        player = QMediaPlayer(host)
        player.setVideoOutput(widget)
        if hasattr(player, "setAudioOutput"):
            try:
                player.setAudioOutput(QAudioOutput())
            except Exception:  # noqa: BLE001  老一点的多媒体后端没有这个
                pass
        host._player = player
        host.set_video(widget)
        if source is not None:
            host.set_source(source)
    host._media = widget  # 探针和测试拿它核对（和 `video()` 一个东西，留着是为了不改老测试）
    return host


class StageCell(_T2, QFrame):
    """一格（模板 527–557 那个 makeCell）：画面 + 左上角平台房间号 + 右上角两个小按钮。"""

    asked_pick = Signal(int)
    asked_clear = Signal(int)
    asked_press = Signal(int)

    def __init__(self, index, parent=None):
        super().__init__(_parent(parent))
        self.index = int(index)
        self.slot = None
        self.id = None
        self.key = None
        self.setObjectName("evoWatchCell")
        self.setProperty("big", "false")
        self.setMinimumSize(CELL_MIN, CELL_MIN)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.screen = QWidget(self)
        self.screen.setObjectName("evoWatchScreen")
        self.chips = QLabel("")
        self.chips.setObjectName("evoWatchChips")
        self.pick = IconBtn("target", "选中这一格（声音跟着这一格）")
        self.clear = IconBtn("close", "清空这一格")
        self.pick.clicked.connect(lambda: self.asked_pick.emit(self.index))
        self.clear.clicked.connect(lambda: self.asked_clear.emit(self.index))
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 4, 4)
        tools.addStretch(1)
        tools.addWidget(self.pick)
        tools.addWidget(self.clear)
        row = QHBoxLayout(self.screen)
        row.setContentsMargins(0, 0, 0, 0)
        #: 这一格里那个播放器（`set_player` 塞）：`WatchPlayer` 第 44 轮就写好了，
        #: 但 `StageCell.screen` 一直是个空 `QWidget` —— 全仓库没有一处把播放器放进去
        self._row = row
        self._player = None
        col.addWidget(self.screen, 1)
        col.addWidget(self.chips)
        col.addLayout(tools)
        self._layer = DanmakuLayer(self.screen)

    def layer(self):
        return self._layer

    def set_big(self, on):
        self.setProperty("big", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        return self

    def player(self):
        return getattr(self, "_player", None)

    def set_player(self, player):
        """这一格里那个播放器（看直播那一页塞）：塞进去就占满 `screen`。"""
        old = getattr(self, "_player", None)
        if old is not None:
            self._row.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
        if player is None:
            self._player = None
            return None
        self._row.addWidget(player)
        self._player = player
        return player

    def set_chips(self, items):
        self.chips.setText(" ".join(one.get("text", "") for one in items or []))
        self.chips.setVisible(bool(items))
        return self

    def apply_theme(self):
        colors = self.colors()
        self.chips.setStyleSheet(f"color: {colors.get('text', '#eee')};")
        return self


class StageBox(_T2, QFrame):
    """多屏那一块（模板 635–671 那个 setLayout）：1 / 2 / 3 / 4 格，四宫格 2×2。"""

    asked_layout = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(_parent(parent))
        self.setObjectName("evoWatchStage")
        self._cells = [StageCell(0, self)]
        self._cells[0].asked_pick.connect(self.focus_cell)
        self._cells[0].asked_clear.connect(self.clear_cell)
        self._focus = 0
        self._grid = False
        self._recent = []
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(CELL_GAP)
        self._layout_cells()

    # ---------- 那一块的长宽比（style_watch.css:56 那个 `.watch-stage-box`）----------
    #: `aspect-ratio`：单屏 16/9、双屏 32/9、三屏 8/3、四屏一大三小 64/27、四宫格回到 16/9。
    #: 整块 `max-width: max(480px, calc((100vh - 300px) * 16 / 9))`（只有单屏那一档有；
    #: n2/n3/n4 三条规则里都写了 `max-width: none`）。
    #: ⚠ 第 100 轮抓图抓出来的：1440×900 的窗口里那一块量到 890×**730**（比例 1.22）。
    #: 网页那边 `flex: none` + `aspect-ratio: 16 / 9` 应该是 890×**500**，多出来的 230 是
    #: `stage_box.addWidget(self.stage, 1)` 那一档 stretch 把整栏高度都塞给了它。
    #: 原来只有**放录像那一页**用 `WatchPlayer.set_aspect()` 锁（`qt_watch_player.py:633`），
    #: 看直播这一页一个锁都没有 —— 那段注释里「量出来 942×793」量的其实是这个毛病本身。
    def ratio(self):
        """整块现在的长宽比（按格数和是不是四宫格）。"""
        count = len(self._cells)
        if count == 4:
            return 16 / 9 if self._grid else 64 / 27
        return {1: 16 / 9, 2: 32 / 9, 3: 8 / 3}.get(count, 16 / 9)

    def pin(self):
        """按现在的宽度和窗口高度把这一块的长宽钉死。"""
        ratio = self.ratio()
        height = self.window().height() or 900
        width = self.width()
        if len(self._cells) == 1:
            cap = max(480.0, (height - 300) * 16 / 9)
            width = min(width, cap)
        want = int(round(width / ratio)) if width > 0 else 0
        if want and (self.minimumHeight() != want or self.maximumHeight() != want):
            self.setMinimumHeight(want)
            self.setMaximumHeight(want)
        return self

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.pin()
        return None

    def showEvent(self, event):
        super().showEvent(event)
        self.pin()
        return None

    # ---------- 格子 ----------
    def cells(self):
        return list(self._cells)

    def count(self):
        return len(self._cells)

    def focus(self):
        return self._focus

    def focused(self):
        return self._cells[self._focus] if self._cells else None

    def _layout_cells(self):
        count = len(self._cells)
        for row in reversed(range(self.grid.count())):
            item = self.grid.takeAt(row)
            widget = item.widget() if item.widget() is not None else None
            if widget is not None:
                widget.setParent(None)
        if self._grid and count == 4:
            spots = ((0, 0), (0, 1), (1, 0), (1, 1))
        elif count == 1:
            spots = ((0, 0),)
        elif count == 2:
            spots = ((0, 0), (0, 1))
        elif count == 3:
            spots = ((0, 0), (0, 1), (1, 0))
        else:
            spots = ((0, 0), (0, 1), (1, 0), (1, 1))
        big = W.has_big(count, self._grid)
        for index, cell in enumerate(self._cells):
            row, col = spots[index % len(spots)]
            weight = 3 if (big and index == 0) else 1
            self.grid.addWidget(cell, row, col)
            self.grid.setRowStretch(row, weight)
            self.grid.setColumnStretch(col, weight)
            cell.set_big(big and index == 0)
        # ⚠ 换了格数就得**重新钉**：整块的 `aspect-ratio` 是跟着格数走的
        # （16/9 → 32/9 → 8/3 → 64/27），宽度没变的时候 `resizeEvent` 不会来，
        # 上一档钉的 min/max 高度就留在身上（探针：双屏量到 884×497，该是 884×248）
        self.pin()
        return self

    def set_layout(self, count, grid=None):
        """换成几格（模板 635）：多了造格子，少了留最近当过主屏的那几格。"""
        count = int(count)
        grid = bool(grid) if grid is not None else self._grid
        if count > len(self._cells):
            for index in range(len(self._cells), count):
                # ⚠ 第 111 轮：格子右下角那两颗（`◎` 选中这一格、`✕` 清空这一格）
                # 建的时候声明了 `asked_pick` / `asked_clear`，全仓库没有一处接
                # → 按下去什么都没发生（`tools/qt_dead.py` 按出来的）
                one = StageCell(index, self)
                one.asked_pick.connect(self.focus_cell)
                one.asked_clear.connect(self.clear_cell)
                self._cells.append(one)
        elif count < len(self._cells):
            self._recent = [cell for cell in self._recent if cell in self._cells]
            got = settle_cells(self._cells, count, self._recent)
            kept = [self._cells[i] for i in got["keep"]]
            self._focus = 0 if kept and self._cells[self._focus] in kept else 0
            self._cells = got["cells"]
            self._recent = got.get("recent", self._recent)
        self._grid = count == 4 and grid
        for index, cell in enumerate(self._cells):
            cell.index = index
        self._layout_cells()
        self.asked_layout.emit(len(self._cells), self._grid)
        return self

    def focus_cell(self, index):
        index = int(index)
        if 0 <= index < len(self._cells):
            self._focus = index
            self._recent = [self._cells[index]] + [one for one in self._recent if one is not self._cells[index]]
            self._recent = self._recent[:4]
            return True
        return False

    def clear_cell(self, index):
        cell = self._cells[int(index)] if 0 <= int(index) < len(self._cells) else None
        if cell is not None:
            cell.id = None
            cell.key = None
        return self

    def apply_theme(self):
        for cell in self._cells:
            cell.apply_theme()
        return self


class _Screen(QWidget):
    """`WatchPlayer.screen`：画面那一格。**高度一变就把控制条重新贴一遍底。**

    ⚠ 第 100 轮：控制条的位置原来只在 `WatchPlayer.resizeEvent` 里算，用的是
    `screen.height()`。锁了 16:9 以后顺序是「父版面对着 `sizeHint` 排 → 改 player 的
    min/max → `screen` 跟着变高」，`player.resizeEvent` 跑的时候 `screen.height()`
    还是上一轮的旧值（40）—— `top = max(0, 40 - 40) = 0`，控制条贴在画面**顶边**，
    后面再没有 resizeEvent 来纠。抓图抓出来的。

    ⚠ `StageCell.screen`（第 394 行那个）是**另一个** `QWidget`，不归这里管 ——
    `self.screen = QWidget(self)` 在 `qt_watch_player.py` 里有两处。
    """

    #: `WatchPlayer.__init__` 塞进来的（`_place_bar()` 挂在它身上）
    host = None

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        if self.host is not None:
            self.host._place_bar()
        return None


class WatchPlayer(_T2, QFrame):
    """一格里那个播放器（模板 1184–1455 那个 buildPlayer）：画面 + 控制条 + 弹幕层 + 藏露。"""

    asked_reload = Signal()
    asked_full = Signal()
    asked_quality = Signal(str)

    def __init__(self, parent=None, danmaku=True):
        super().__init__(_parent(parent))
        self.setObjectName("evoWatchPlayer")
        self._video = None
        # `build_player()` 建的那个 `QMediaPlayer`（没装 PySide6-Addons 就是 None）。
        # 原来这一格只有画面没有源：`_play_in()` 光 `WatchPlayer(...)`，
        # 文件头那句「QtMultimedia 的 QVideoWidget 自带 FFmpeg，FLV 和 TS 都能放」
        # 写在注释里，`code/qt_watch.py` 里 `QVideoWidget(` 一次都没出现（第 96 轮）
        self._player = None
        self._paused = True
        self._muted = False
        self._mute_all = False  # 玩家点的那个静音（模板 615 saved("evo-watch-muted")），和这一格现在的状态分开记
        self._mute_all = False  # 玩家点的那个静音（模板 615 saved("evo-watch-muted")），和这一格现在的状态分开记
        self._volume = volume_of(VOLUME_DEFAULT)
        self._ui_on = True
        self._menu = False
        self._look = False
        self.danmaku = bool(danmaku)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.screen = _Screen(self)
        self.screen.setObjectName("evoWatchScreen")
        self.bar = PlayerBar(self.screen, danmaku=danmaku)
        # ⚠ 第 111 轮：**建好就把播放/暂停那一颗摆对**。
        # `PlayerBar.__init__` 是 `IconBtn("pause", play_text(False))`（假设「正在放」），
        # 而 `WatchPlayer._paused = True`（还没放）—— 中间没人喊过 `bar.show_play()`：
        # 停着的时候图标是 ❚❚（该是 ▶），按一下翻成「在放」→ 图标还是 ❚❚，
        # **两下都长一个样**（`tools/qt_dead.py` 量出来就是「按下什么都没发生」）。
        # 音量/静音那颗同理：`_muted` / `_volume` 是这儿记的，条子自己不知道
        self.bar.show_play(self._paused)
        self.bar.show_sound(self._muted, self._volume)
        self.bar.hide()
        self.bar.asked_play.connect(self.toggle_play)
        # ⚠ 第 111 轮：这两句原来是 `lambda: self.asked_reload.emit()` /
        # `lambda: self.asked_full.emit()` —— 往上抛给页面，而 **`WatchPlayer.asked_reload`
        # 和 `asked_full` 全仓库没有一处接**（`tools/qt_dead.py` 按出来的：录像看播页
        # `↻` `⛶` 两颗、电竞看播页 `◎` 一颗，按下什么都没发生）。播放器自己就会干这两件事，
        # 不用再往上抛：`reload()` 从头再来、`toggle_full()` 这一格全屏
        self.bar.asked_reload.connect(self.reload)
        self.bar.asked_mute.connect(self.toggle_mute)
        self.bar.asked_full.connect(self.toggle_full)
        self.bar.asked_volume.connect(lambda value: self.set_volume(value, remember=True))
        self.bar.asked_quality.connect(self.replay)
        self._look_panel = DanmakuLook(self.screen) if danmaku else None
        if danmaku:
            self.bar.asked_danmaku.connect(self.toggle_danmaku)
            self.bar.asked_look.connect(self.toggle_look)
        self.screen.host = self
        row = QHBoxLayout(self.screen)
        row.setContentsMargins(0, 0, 0, 0)
        row.setStretch(0, 1)
        row.addWidget(self.bar, 0, Qt.AlignBottom)
        col.addWidget(self.screen, 1)
        self._aspect = 0.0  # 0 = 不锁比例（`set_aspect()`）
        self._timer = QTimer(self)
        self._timer.setInterval(BAR_HIDE_MS)
        self._timer.timeout.connect(self._on_tick)
        self.show_bar()

    # ---------- 尺寸 ----------
    def set_aspect(self, ratio):
        """锁住画面比例（模板 `style_recordings.css:141` 那个 `.rec-video { aspect-ratio: 16/9 }`）。

        ⚠ 只有**放录像那一页**锁：模板那一档 `.rec-video` 写死了 `aspect-ratio: 16 / 9`，
        894 宽就是 502 高。看直播那一页不锁 —— `.watch-screen` 是撑满那一格的
        （量出来 942×793），四宫格的时候每格更方。
        缺省 0 = 不锁，`heightForWidth` 走基类。
        """
        self._aspect = float(ratio or 0)
        self.updateGeometry()
        return self._aspect

    def aspect(self):
        return self._aspect

    def hasHeightForWidth(self):
        return bool(self._aspect)

    def heightForWidth(self, width):
        if not self._aspect:
            return QFrame.heightForWidth(self)
        return int(round(width / self._aspect))

    def sizeHint(self):
        """锁了比例的时候拿当前宽度算一个高度出来（**不能返回 0**：
        `QBoxLayout` 先按 sizeHint 算行高，0 高就是塌成一条线，宽度得等 `resizeEvent`）。"""
        got = QFrame.sizeHint(self)
        if self._aspect:
            width = max(self.width(), self.screen.width())
            if width > 0:
                got.setHeight(self.heightForWidth(width))
        return got

    # ---------- 播放器 ----------
    def set_video(self, widget):
        """换上 QVideoWidget（第 45 轮真接的时候用；测试里塞个假的）。

        ⚠ 这个口子只管**记着**，摆进 `screen` 那个 layout 是 `build_player()` 的事 ——
        `qt_recordings_watch._build_player()` 原来只 `QVideoWidget(host)` + `set_video()`，
        **一句 `addWidget` 都没有**，量出来那个控件 100×30（QLabel 的默认尺寸），
        画面根本不在版面上。
        """
        self._video = widget
        return self

    def video(self):
        return self._video

    def player(self):
        """`build_player()` 建的那个 `QMediaPlayer`；没装 QtMultimedia 是 None。"""
        return self._player

    def set_source(self, source):
        """喂一个播放源：`QUrl`（本地文件、网址）、`QIODevice`
        （`qt_watch_stream.StreamDevice`，看直播那一格本机中转的字节）、`None`（清掉）。

        画面那块 `QVideoWidget` 由 `build_player()` 一起建好、`setVideoOutput()` 接上，
        这里只管喂源。没装 QtMultimedia 的时候什么都不做（只剩控制条）。
        """
        from PySide6.QtCore import QIODevice, QUrl  # noqa: PLC0415

        player = self._player
        if player is None:
            self._source = source
            return self
        if source is None:
            player.stop()
            player.setSource(QUrl())
        elif isinstance(source, QIODevice):
            # ⚠ **`setSourceDevice()`** 不是 `setDevice()`：PySide6 6.12 的
            # `QMediaPlayer` 上只有 `setSource` / `setSourceDevice` / `source` / `sourceDevice`
            # （`setDevice` 是 Qt5 那个名字）。本机中转那个生成器走这一支
            player.setSourceDevice(source)
        elif isinstance(source, QUrl):
            player.setSource(source)
        else:
            player.setSource(QUrl.fromLocalFile(str(source)))
        self._source = source
        return self

    def paused(self):
        return self._paused

    def toggle_play(self):
        self._paused = not self._paused
        self.bar.show_play(self._paused)
        # ⚠ `playPause()` 在 **QMediaPlayer** 上，不在 QVideoWidget 上 ——
        # 原来问的是 `self._video`（`hasattr` 不成立，一声不响地什么都不干）
        player = self._player
        if player is not None:
            if self._paused:
                player.pause()
            else:
                player.play()
        elif self._video is not None and hasattr(self._video, "playPause"):
            self._video.playPause()
        return self

    def reload(self):
        """控制条那个 ↻：这一路从头再来（「刷新（重新连接这一路直播）」）。

        文件那一路（录像看播页）直接把播放头拉回 0 重放；中转那一路（电竞看播页）
        照着记着的「这一格是谁、第几格」重开一次 —— `qt_watch_stream.play()` 里
        「同一个 id 不重开」那个判断靠先清掉 `_watch_id` 绕开。
        """
        player = self._player
        # ⚠ `_watch_one` / `_watch_id` 是 `qt_watch_stream.play()` 塞上去的属性
        # （`host._watch_id = pid`），没放源的时候根本没有 → 用 `getattr`
        if player is not None and getattr(self, "_watch_one", None) is None:
            player.setPosition(0)
            self._paused = False
            player.play()
            self.bar.show_play(False)
            self.asked_reload.emit()
            return "restart"
        self.asked_reload.emit()
        one = getattr(self, "_watch_one", None)
        if not one:
            return None
        slot = str(getattr(self, "_watch_slot", "0") or "0")
        self._watch_id = None
        import qt_watch_stream  # noqa: PLC0415

        return qt_watch_stream.play(self, one, slot=slot)

    def toggle_full(self, on=None):
        """控制条那个 ⛶：这一格全屏。

        网页那一档是模板 1184 `buildPlayer` 里的 `requestFullscreen()`。壳里 `screen`
        是控制条底下那个子控件，`showFullScreen()` 会把它升成顶层全屏窗口、
        `Esc` 自己退回来（Qt 内置），再 `showNormal()` + `show()` 还回版面里那一格。
        """
        want = (not self.screen.isFullScreen()) if on is None else bool(on)
        if want:
            self.screen.showFullScreen()
        else:
            self.screen.showNormal()
            self.screen.show()
        self.show_bar()
        return want

    def toggle_mute(self):
        self._muted = not self._muted
        if not self._muted and self._volume == 0:
            self._volume = 0.5
        self.bar.show_sound(self._muted, self._volume)
        return self

    def set_volume(self, value, remember=False):
        """音量（0–1 那个小数）。`remember=True` 时记进 `settings.json`
        （控制条那一格是玩家拨的，`show_sound()` 那条路是程序自己摆的，不记）。"""
        self._volume = volume_of(value)
        self._muted = self._volume == 0
        self.bar.show_sound(self._muted, self._volume)
        if remember:
            save_volume(self._volume)
        return self

    def volume(self):
        return self._volume

    def muted(self):
        return self._muted

    def set_muted(self, muted):
        self._muted = bool(muted)
        self.bar.show_sound(self._muted, self._volume)
        return self

    def apply_mute(self, multi, index, focus):
        """多屏时只有选中那一格出声（模板 614–622）。

        模板 615 那个 `off` 是**玩家点的全局静音**（saved("evo-watch-muted")），不是这一格现在的状态 ——
        拿 `self._muted` 当它的话，某格被多屏静音一次之后 `True or ...` 就永远静音了（陷阱 76）。
        """
        self.set_muted(cell_muted(self._mute_all, multi, index, focus))
        return self

    def mute_all(self):
        """玩家点静音那个按钮（模板 1314–1319：写进 evo-watch-muted，全格子重算）。"""
        self._mute_all = not self._mute_all
        if not self._mute_all and self._volume == 0:
            self._volume = 0.5
        return self

    def set_quality(self, items, selected=None):
        """这一路有哪些清晰度、选中哪一档（平台那一侧给的那份）。"""
        count = self.bar.set_quality_items(items)
        if selected:
            self.bar.set_quality(str(selected))
        elif count:
            self.bar.set_quality("")
        return count

    def replay(self, qid):
        """换一档清晰度：记进 `settings.json`，这一路重开一次。

        ⚠ `qt_watch_stream.play()` 那一侧记着「这一格是谁、第几格」，`replay()` 照着再开一路
        （同一个 id 不重开的判断在 `play()` 里，所以这儿绕开它直接开）。"""
        import qt_watch_stream  # noqa: PLC0415

        save_quality(qid)
        one = getattr(self, "_watch_one", None)
        slot = str(getattr(self, "_watch_slot", "0") or "0")
        if not one:
            return None
        return qt_watch_stream.play(self, one, slot=slot, rate=str(qid))

    def toggle_danmaku(self):
        from qt_watch import danmaku_on, danmaku_text

        on_ = not danmaku_on("1")
        self.bar.danmaku.set_label(danmaku_text(on_))
        return self

    def toggle_look(self, on=None):
        """弹幕设置那个面板（模板 1267）：和清晰度菜单一次只开一个。"""
        if self._look_panel is None and on is None:
            return self  # 这个平台的弹幕没做：没有那个面板就不切（模板 1267 if (!look) return）
        want = (not self._look) if on is None else bool(on)
        self._look = want
        if self._look_panel is not None:
            self._look_panel.setVisible(want)
            self.bar.look.setAccessibleName("弹幕设置")
        if want:
            self.set_menu(False)
        return self

    def set_menu(self, on):
        self._menu = bool(on)
        if self._menu:
            self.toggle_look(False)
        return self

    def menu_open(self):
        return self._menu

    def look_open(self):
        return self._look

    # ---------- 控制条藏露（模板 1287–1310）----------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # ⚠ 顺序：先锁高再摆条。反过来的时候 `_place_bar()` 用的是**旧高度**
        # （`screen.height() - 40`），锁高那一改又把它顶上去 —— 抓图抓出来控制条
        # 贴在画面**顶边**（模板 1184 是 `bottom: 0`）
        self._place_aspect()
        self._place_bar()
        return None

    def _place_aspect(self):
        """宽度定了就把高度锁成 `宽 / 比例`（模板 `.rec-video { aspect-ratio: 16/9 }`）。

        ⚠ 光有 `hasHeightForWidth()` / `heightForWidth()` 不够：`QBoxLayout` 那一轮先按
        `sizeHint()` 算行高，而 `sizeHint()` 里拿不到「版面会给我多宽」——
        `screen.width()` 那一刻是 0，`0 / 1.7778 = 0`，量出来 `screen 894×0`，
        整格塌成一条线。`QLayout` 拿到宽以后再叫一次 `resizeEvent`，在这里把
        min/max 一起钉死；`!=` 那个判断防的是「改高度 → 又 resizeEvent → 又改高度」。
        """
        if not self._aspect or self.width() <= 0:
            return
        want = self.heightForWidth(self.width())
        if want > 0 and self.height() != want:
            self.setMinimumHeight(want)
            self.setMaximumHeight(want)
        return None

    def _place_bar(self):
        """控制条贴着画面底边、横跨整个宽度（模板 1184 那个 `buildPlayer` 里它是
        `position: absolute; bottom: 0`，**盖在画面上**，不占版面）。

        ⚠ 它原来是 `screen` 那个 `QHBoxLayout` 的一项：横向 layout 里两项是**并排**，
        量出来画面 647×793、控制条占掉右边 295 px（`screen` 是 942 宽）。
        `build_player()` 把它从 layout 里摘出来（还是 `screen` 的孩子），位置在这里给。
        """
        bar = self.bar
        if bar is None:
            return
        # ⚠ 用 bar **实际**的高度，不是 `sizeHint()`：`PlayerBar` 的 `minimumHeight` 是 40
        # 而 `sizeHint().height()` 是 29（那排图标 25 + 上下边距 7×2 才是 39/40）。
        # 拿 29 算 → `top = 381 - 29 = 352`、`bottom = 392`，控制条有 11 px 探到
        # `screen` 底边外面去（`tools/qt_squeeze.py` 的「溢出」那条量到的：
        # `evoWatchScreen ⊃ evoWatchBar (678, 40) in (678, 381)`）。
        # 高也按实际的那个给 —— `setGeometry` 第三参是高度，写 sizeHint 就把 40 夹成 29
        height = bar.height() if bar.height() > 0 else max(1, bar.sizeHint().height())
        bar.setGeometry(0, max(0, self.screen.height() - height), self.screen.width(), height)

    def show_bar(self):
        self._ui_on = True
        self._place_bar()
        self.bar.show()
        self._timer.start(BAR_HIDE_MS)
        return self

    def _on_tick(self):
        if self.bar.holding(waiting=self._video is None):
            self._timer.start(BAR_AGAIN_MS)
            return
        self._ui_on = False
        self.bar.hide()

    def hide_bar(self):
        self._timer.stop()
        self._ui_on = False
        self.bar.hide()
        return self

    def ui_on(self):
        return self._ui_on

    def say(self, text):
        """画面下面那句提示（模板 1257 那个 say）：「点这里打开声音」。"""
        self._hint = text
        return self

    def apply_theme(self):
        self.bar.apply_theme()
        return self


def attach_watch_stage(page, box=None):
    """把多屏那一块挂到某一页上（qt_app 或别的容器里调）。"""
    stage = box or StageBox(page if isinstance(page, QWidget) else None)
    page.stage = stage
    page._watch_stage = stage
    return {"stage": stage, "box": stage}