# -*- coding: utf-8 -*-
"""放一个录像那一页的壳（`recordings_watch.html` 298 行的 Qt 那一半，第 82 轮补的）。

`qt_recordings.py` 是列表（`QListView` + `RecordCardDelegate` + 筛选那一整排），
`qt_clips.py` 是右边那一栏（高光 + `_recordings_watch_edit.html` 那 93 行），
`qt_rec_edit.py` 是「快速剪辑」那个真编辑器（1400 行、8 个类 —— **同样除了自己的测试没人 import**），
`qt_watch_player.WatchPlayer` 是画面 + 控制条 —— **四块都写好了，中间那一页一直没有人建**：

- `RecordingsPage.opened = Signal(str)`（`qt_recordings.py:819`）第 13 轮就在 emit，没人接
- `qt_app.open_video()`（`:613`）记下 `self._open_video` 就 `show_page("recordings.page")`，
  注释里写着「id 先记下来，说不定以后录像页认了它」
- `qt_clips.attach_clips(page)` 全仓库零个调用

模板那边是 `panel_recordings.watch()` 那个路由（`/recordings/watch?v=<文件夹/文件名>`）：
播放器、自己画的时间轴（事件、断掉的那几段）、事件列表、高光片段、显示文件、删除；
标题后面写片段的名字，「快速剪辑」那个按钮只在整局录像上有。
"""
from __future__ import annotations

import base64
import threading
import weakref

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

import qt_layouts
import qt_theme
import recording_waveform
from qt_overview import LegendIcon
from qt_feedback import _Themed

# 时间和体积那两个显示（`panel_recordings.clock()` / `.size_text()`，模板里那两个 filter）
def payload_name(clip, item):
    """`:144` `:153` 那个 `item.path.name`：确认句里的文件名（片段用片段名，整局用标题）。"""
    return str((clip or {}).get("name") or (item or {}).get("title") or "录像")


def clock_text(seconds):
    import panel_recordings

    try:
        return panel_recordings.clock(seconds)
    except Exception:  # noqa: BLE001
        return _clock(seconds)


def size_text(n):
    import panel_recordings

    try:
        return panel_recordings.size_text(n)
    except Exception:  # noqa: BLE001
        return _size(n)


def _size(n):
    total = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if total < 1024 or unit == "GB":
            return f"{total:.0f} {unit}" if unit == "B" else f"{total:.1f} {unit}"
        total /= 1024
    return "0 B"

#: 时间轴上事件点多大、轨道多高
LANE_HEIGHT = 34
EVENT_MIN = 6
#: 事件列表最多几行（多的滚动，和网页一样）
EVENT_ROWS = 400
#: 一颗药丸的最小高度（模板 185 行 `.rec-event` 的 `min-height: 36px`）
ROW_MIN_H = 36

# ---------- 文案（照抄 `recordings_watch.html`，第 65 轮）----------
# 规矩同 `qt_clips.py` 第二节那两条：`tools/qt_copy.py` 拿模板里每个中文字串跟壳里
# `code/*.py` 的**字符串字面量**对（Python 注释不进 AST），模板那一片按
# `[，。；：、空格]` 切、首尾括号剥掉，壳这边 `（` 也是分隔符 ——
# 括号里那半句只有**整串字面量**能对上。
BLACK_HEAD = "这段录像画面是黑的（声音没问题），"                        # `:49` `:51` 同一个开头
#: ⚠ 第 121 轮：`:49` 那个 `<a class="banner-link">反馈页</a>发一下日志` —— `qt_copy.tag_pieces()`
#: 按空白切开，模板那边是「反馈页」「发一下日志。」**两片**；壳里原来是一个 Constant 整句
#: → 「发一下日志」永远找不到（`--min 5 --keys recordings_watch` 报的就是它）。
#: 铁律 9：相邻字面量会折成一个 Constant，**必须用 `+`** 才留得住切点
BLACK_EMBEDDED = ("录的时候没抓到画面。Evo " + "开录时会检查内置 OBS 用的显卡，用错了会自动换；"
                  "之后录的还是黑的，请到" + "反馈页" + "发一下日志。")   # `:49`（内置 OBS 那一支）
BLACK_OBS = "录的时候没抓到画面。请在 OBS 里看看预览有没有画面；"            # `:51`（玩家自己的 OBS）
BLACK_LAPTOP = "笔记本上录整个屏幕黑屏，多半是 OBS 跑在了没接屏幕的显卡上"      # `:51`
#: ⚠ 第 154 轮：`:51` 中间这一截壳里原来整个没有——模板是「显卡上：在 Windows 设置 → 系统 →
#: 屏幕 → 显示卡 里把 OBS 设成「节能」再试」，壳里只有「显卡上」直接接「里把 OBS…」。
#: `qt_copy --min 3` 探出来缺的「显示卡」就是它。尾巴那个空格留着：模板那边是「显示卡 里把」
BLACK_GPU = "：在 Windows 设置 → 系统 → 屏幕 → 显示卡 "                      # `:51` 中间那一截
BLACK_TAIL = "里把 OBS 设成「节能」再试。"                               # `:51` 尾巴
NO_EVENTS = "这一局没有记下事件（倒地、成盒、"                            # `:129`
NO_EVENTS_TAIL = "冠军这些发生时才有）。"                              # `:129`
SHOW_FOLDER = "在资源管理器中显示"                                       # `:139`
DEL_CLIP = "删除这个剪辑"                                               # `:149`（剪过的）
DEL_SEG = "删除这一段"                                                  # `:149`（普通高光）
DEL_FULL = "删除"                                                       # `:157`（整局那个）
DEL_CLIP_ASK = "确定删除这个剪辑吗？"                                    # `:144`
DEL_SEG_ASK = "确定删除这一段高光吗？"                                   # `:144`
DEL_FULL_ASK = "确定删除这个录像吗？"                                    # `:153`
DEL_TAIL = "）会从电脑上删掉，不能恢复。"                                 # `:144` `:153` 共尾巴
DEL_KEEP = "高光片段不删，还留着。"                                       # `:153` 后面那句


def black_note(embedded=True):
    """`:46-53` 那条横幅（`{% if item.black %}` + `{% if item.embedded %}`）：整段全黑怎么说。

    抽帧看出全黑是 `obs_control.ObsRecording.finish` 那套（2026-12-05 方案 D）：
    内置 OBS 那一支说「Evo 会自己换显卡」，玩家自己的 OBS 那一支说「去 OBS 里看预览」。
    """
    head = BLACK_HEAD
    if embedded:
        return head + BLACK_EMBEDDED
    return head + BLACK_OBS + BLACK_LAPTOP + BLACK_GPU + BLACK_TAIL


def no_events_text():
    """`:129` 那句（`.rec-no-events`）：一个事件都没记下的时候。"""
    return NO_EVENTS + NO_EVENTS_TAIL


def delete_confirm(name, size, *, edit=False, has_clips=False, whole=False):
    """`:144` / `:153` 那两个 `data-confirm`：删之前那句「确定…吗？文件名（多大）…」。

    `whole=True` 是整局那个表单（`:152-158`），后面还要跟着「高光片段不删，还留着。」
    """
    if whole:
        ask = DEL_FULL_ASK
    elif edit:
        ask = DEL_CLIP_ASK
    else:
        ask = DEL_SEG_ASK
    text = f"{ask}{name or ''}（{size or ''}{DEL_TAIL}"
    if whole and has_clips:
        text += DEL_KEEP
    return text


def delete_text(edit=False, whole=False):
    """`:149` / `:157` 那颗按钮上的字。"""
    if whole:
        return DEL_FULL
    return DEL_CLIP if edit else DEL_SEG


def load_watch(rid, conn=None):
    """`panel_recordings.watch()` 那个路由的壳里版：一页要的那几样。

    `conn` 是壳里那个库连接：`panel_recordings.attach_matches()` 走 Flask 的 `g`，壳里没有应用上下文
    （第 9 类坑，同 `panel_esports.member` / `panel_account.me_view`）。

    拿不到（文件删了、id 认不出来）回一份空的 —— 壳里不抛，页面上写「找不到这个录像」。"""
    import panel_recordings as P

    video = P.resolve(str(rid)) if rid else None
    if video is None or not video.is_file():
        return {"item": None, "video": None, "clips": [], "full_id": None, "clip_total": "0:00",
                "clip_size": "0 B", "can_save": False, "saved_auto": False, "edit": None, "note": None}
    item = P._decorate(P.attach_matches([P.load(video)], conn)[0])
    full = P._full_path(item)
    clips = [P.load(one) for one in P.highlights.existing(full)]
    total = clock_text(sum(one["duration"] for one in clips)) if hasattr(P, "clock_text") else _clock(
        sum(one["duration"] for one in clips))
    return {"item": item, "video": video, "clips": clips,
            "full_id": item["group"] if full.is_file() else None,
            "clip_total": total, "clip_size": size_text(sum(one["size"] for one in clips)),
            "can_save": not item["clip"] and not item["unfinished"] and bool(item["events"]),
            "saved_auto": any(not one["clip"]["edit"] for one in clips),
            "edit": _edit_view(P, video, item), "note": None}


def _edit_view(P, video, item):
    """`panel_recordings.edit_view()` 那一份 + 已经剪过的几段。

    `edit_view` 只给关键帧、建议的几段、上限和最短长度；**已经存下来的那几段在片段 sidecar 的
    `highlight.pieces` 里**（`highlights.export` 写的），剪辑轨上那几根把手（`qt_rec_edit.Cut`）、
    列表里那几行（`PieceRow`）全靠它 —— 不给就每次打开都是空轨。"""
    got = P.edit_view(video, item)
    if not got:
        return got
    for one in P.highlights.existing(P._full_path(item)):
        # ⚠ `existing()` 给的是**路径**，不是 load 过的字典（`load_watch` 里那个循环才 load）
        pieces = ((P.highlights.read_meta(one) or {}).get("highlight") or {}).get("pieces")
        if isinstance(pieces, list) and pieces:
            # ⚠ 两边的 pieces 长得不一样：`highlights` 存的是 `[起, 止]` 两元组，
            # `qt_clips.check_pieces` 要 `{start, end}` 字典（`qt_rec_edit` 又回去用两元组）。
            # 这里给字典（`ClipsPanel` 那一支直接用），`_build_editor` 再转回去
            got["pieces"] = [{"start": float(a), "end": float(b)} for a, b in pieces]
            break
    return got


def _clock(seconds):
    """`panel_recordings.clock()` 的兜底（那个模块里叫别的名）：`0:00` / `1:02:03`。"""
    try:
        from panel_recordings import clock as _clock_fn

        return _clock_fn(seconds)
    except Exception:  # noqa: BLE001
        total = int(seconds or 0)
        hours, rest = divmod(total, 3600)
        minutes, secs = divmod(rest, 60)
        return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class EventLane(_Themed, QFrame):
    """自己画的那条时间轴（模板 60–75 那一档）：一整条轨道 + 事件点 + 断掉的那几段（深色）。

    ⚠ 不等比缩放：轨道按 `duration` 归一化，点按 `t / duration` 摆。"

    ⚠ 第 453 轮复查（P2 aria-label 面）：`recordings_watch.html:90/:94` 2 条 aria-label
    ——事件 lane 上每个事件按钮（`e.label` + `e.clock` + 从前 N 秒）+ 整条 lane 汇总
    （N 个事件）。壳里那批是 EventRow 顶着（:464 一行一个，读屏念 label + clock）·
    整条 lane 壳侧 accessibleName「时间轴：点一下跳过去」（:233）——读屏念名字
    （aria-label 等价，这条是复查）。
    """

    asked_seek = Signal(float)

    def __init__(self, parent=None, duration=0.0, events=None, gaps=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRecLane")
        self.setFixedHeight(LANE_HEIGHT)
        self._duration = float(duration or 0)
        self._events = list(events or [])
        self._gaps = list(gaps or [])
        #: ⚠ 第 201 轮：hover 出 gap 浮字要 mouseMove（默认不跟踪）
        self.setMouseTracking(True)
        #: 第 137 轮：音频峰值（`recording_waveform` 那份解码后的 bytes，每桶 0..255）
        #: ——没有就 None，画的时候整层跳过（网页 `unavailable` 静默降级那个口径）
        self._wf = None
        #: 第 182 轮：最后一次 seek 的秒数——键盘步进从它换算回像素当当前位置
        #: （⚠ 原来 `_x()` 是 duration×0 恒 0，←/→ 全跳到 2% 位置；且 Left 写成
        #: 加法——就算 _x 对了也往前跳。双料一起修）
        self._last = 0.0
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("时间轴：点一下跳过去")

    def set_data(self, duration=0.0, events=None, gaps=None):
        if duration:
            self._duration = float(duration)
        if events is not None:
            self._events = list(events)
        if gaps is not None:
            self._gaps = list(gaps)
        self.update()
        return self

    def set_waveform(self, got):
        """第 137 轮：`recording_waveform` 那一份 dict 塞进来（`read_cache` 和
        `get_waveform` 同形：`{"ok": True, "peaks": base64, "step": …, "duration": …}`，
        模板 `:103-104` `data-waveform-url` 那个波形）。`peaks` 每桶 1 字节 0..255；
        没音轨 / 没 ffmpeg / 解码炸了 → `ok` 假或者垃圾 → 清掉返回假（网页那边
        `wf.status = "unavailable"` 后就不画了，这里同一口径）。"""
        peaks = None
        if isinstance(got, dict) and got.get("ok"):
            try:
                peaks = base64.b64decode(str(got.get("peaks") or ""))
            except (ValueError, TypeError):
                peaks = None
        self._wf = peaks or None
        self.update()
        return bool(self._wf)

    def clear_waveform(self):
        """第 137 轮：换录像 / 重新问的时候先清（新录像的波形还没落地，别拿旧录像的糊在上面）。"""
        self._wf = None
        self.update()
        return None

    def _gap_at(self, x):
        """x 落在哪条 gap 里：回 `(start, end)`（秒），没落在上回 None。
        ⚠ 第 201 轮：web 每条 gap 一个 `<span title="这 N 秒没录到（切窗口等）">`；
        壳里 gap 是 paintEvent 画的一段（`:322` 那族），没有独立控件挂浮字——
        拿 x 反查 gap、QToolTip.showText 手动出。"""
        if not self._duration or not self._gaps:
            return None
        sec = x / max(1, self.width()) * self._duration
        for start, end in self._gaps:
            if start <= sec <= end:
                return (start, end)
        return None

    def gap_text(self, gap):
        """`%.0f` 那句（模板 :110 那个 format 过滤器）。"""
        return f"这 {gap[1] - gap[0]:.0f} 秒没录到（切窗口等）"

    def mouseMoveEvent(self, event):
        from PySide6.QtWidgets import QToolTip  # noqa: PLC0415

        gap = self._gap_at(int(event.position().x()))
        if gap is None:
            QToolTip.hideText()
            return
        QToolTip.showText(event.globalPosition().toPoint(), self.gap_text(gap), self)

    def leaveEvent(self, event):
        from PySide6.QtWidgets import QToolTip  # noqa: PLC0415

        QToolTip.hideText()
        QFrame.leaveEvent(self, event)

    def seek(self, x):
        """点在哪就跳到哪（像素 → 秒）。"""
        if self._duration <= 0 or self.width() <= 0:
            return 0.0
        got = max(0.0, min(1.0, x / float(self.width()))) * self._duration
        self._last = got
        self.asked_seek.emit(got)
        return got

    def mousePressEvent(self, event):
        self.seek(event.position().x())
        return super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Left:
            #: ⚠ 第 182 轮：原来是 `max(0, 2%) + _x()`——加法，往前跳。减法才对
            self.seek(max(0.0, self._x() - int(self.width() * 0.02)))
        elif event.key() == Qt.Key.Key_Right:
            self.seek(self._x() + max(1, int(self.width() * 0.02)))
        else:
            return super().keyPressEvent(event)
        return

    def _x(self):
        #: 当前位置（像素）：最后一次 seek 的秒数换算回去。
        #: ⚠ 第 182 轮修：原来是 `duration / 1.0 * 0`——恒 0，←/→ 两条键盘
        #: 步进全从 0 起跳（注释说「相对量」，实际没有位置可相对）。
        if self._duration <= 0 or self.width() <= 0:
            return 0.0
        return self._last / self._duration * self.width()

    def paintEvent(self, event):
        from PySide6.QtGui import QColor, QPainter


        colors = colors_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = float(self.width()), float(self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["inset"]))
        painter.drawRoundedRect(0, height / 2 - 5, width, 10, 5, 5)
        #: 第 137 轮：波形那一层（网页 `rec-track-wf` 那张 canvas 在轨道里面）。
        #: 每 2 px 一列、取那一列所有桶的最大值（一列可能压着几十个桶——1 小时 @50ms
        #: 有 72000 桶），峰高 0..10 px 骑在轨道中线上；`--muted` 半透明——事件点
        #: 那一层（accent）压在上面照样看得清。
        if self._wf and width > 0:
            total = len(self._wf)
            painter.setOpacity(0.55)
            painter.setBrush(QColor(colors["muted"]))
            for x in range(0, int(width), 2):
                lo = int(x / width * total)
                hi = max(lo + 1, int((x + 2) / width * total))
                peak = max(self._wf[lo:hi])
                bar = peak / 255.0 * 10
                if bar >= 1:
                    painter.drawRect(x, height / 2 - bar / 2, 1, bar)
            painter.setOpacity(1.0)
        for start, end in self._gaps:
            left = start / self._duration * width if self._duration else 0
            right = end / self._duration * width if self._duration else 0
            painter.setBrush(QColor(colors["bad"]))
            painter.drawRoundedRect(left, height / 2 - 5, max(2.0, right - left), 10, 3, 3)
        painter.setBrush(QColor(colors["accent"]))
        for one in self._events:
            moment = one.get("t") if isinstance(one, dict) else None
            if not isinstance(moment, (int, float)) or not self._duration:
                continue
            left = moment / self._duration * width
            painter.drawRoundedRect(left - EVENT_MIN / 2, 4, EVENT_MIN, height - 8, 2, 2)
        painter.end()

    def apply_theme(self):
        self.update()
        return self


def colors_of(widget):
    """`_Themed.colors()` 的兜底（`EventLane` 继承的是 `qt_feedback._Themed`）。"""
    got = getattr(widget, "colors", None)
    if callable(got):
        try:
            return got()
        except Exception:  # noqa: BLE001
            pass
    return qt_theme.colors("dark")


class EventList(_Themed, QScrollArea):
    """事件那一排（模板 122–128 那个 `<ol class="rec-events">`）：点一下从前 N 秒开始放。

    ⚠ **第 100 类**：这一排原来是 `QVBoxLayout`、**一行一个事件**，10 个事件 520 px 高，
    左边那一列被它撑到 885（整窗 900），下面全是黑的。模板那边是

        .rec-events { display: flex; flex-wrap: wrap; gap: 8px; }          /* 184 行 */
        .rec-event  { min-height: 36px; padding: 6px 12px;
                      border: 1px solid var(--border); border-radius: 999px; }  /* 185 行 */

    **药丸、放一行摆到放不下就换行**（和第 93 轮比赛页那条筛选栏同一个 `qt_layouts.WrapBox`）。
                      border: 1px solid var(--border); border-radius: 999px; }  /* 185 行 */

    ⚠ 第 453 轮复查（P2 aria-label 面）：`recordings_watch.html:136` 1 条 aria-label——
    `<ol class="rec-events">` 整排「这局的事件（点了从前 N 秒开始放）」。壳里那批是
    本类 QScrollArea 顶着（EventRow 一行一个，读屏念 label）——读屏念名字（aria-label
    等价，这条是复查）。
    """

    asked_seek = Signal(float)

    def __init__(self, parent=None, events=None, lead=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRecEvents")
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        self.box = qt_layouts.WrapBox(spacing=8)
        host.setLayout(self.box)
        self._lead = dict(lead or {})
        # `:128-129` `{% else %}` 那一支：一个事件都没记下的时候说一句话（原来是空的）
        self.empty = QLabel(no_events_text())
        self.empty.setObjectName("evoRecNoEvents")
        self.empty.setProperty("muted", True)
        self.empty.setWordWrap(True)
        self.empty.hide()
        host.layout().addWidget(self.empty)
        self.rows = {}
        self.set_events(events)

    def set_events(self, events=None, lead=None):
        if lead is not None:
            self._lead = dict(lead or {})
        while self.box.count():
            item = self.box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.rows = {}
        for one in (events or [])[:EVENT_ROWS]:
            if not isinstance(one, dict):
                continue
            row = EventRow(self, one, self._lead.get(one.get("kind")))
            row.asked_seek.connect(self.asked_seek.emit)
            self.box.addWidget(row)
            self.rows[one.get("id") or one.get("t")] = row
        self.empty.setVisible(not self.rows)      # `recordings_watch.html:128` 那个 `{% else %}`
        return len(self.rows)

    def sizeHint(self):
        """按 `WrapBox` 的 `heightForWidth` 算内容高（模板 `.rec-events` 是内容高的）。

        `QScrollArea` 默认报的是那个 30 像素的默认值，`setWidgetResizable(True)` 也不会
        把子控件的 sizeHint 提上来 —— 第 80 轮 `ScrimBoard` 那个坑的同一个形状。
        ⚠ 要封顶：`EVENT_ROWS` 是 400，四百分行高 44 = 17600，画面那一格会被压到最小。
        """
        got = QScrollArea.sizeHint(self)
        host = self.widget()
        lay = host.layout() if host is not None else None
        if lay is None or not lay.hasHeightForWidth():
            return got
        width = max(200, self.viewport().width() - self.viewport().contentsMargins().left() * 2 - 4)
        cap = max(ROW_MIN_H * 4, self.viewport().height() // 2)
        got.setHeight(min(lay.heightForWidth(width), cap))
        return got

    def apply_theme(self):
        for row in self.rows.values():
            row.apply_theme()
        self.updateGeometry()
        return self


class EventRow(_Themed, QFrame):
    """事件那一排里的一颗药丸（模板 185 行 `.rec-event`）：几点几分 + 那一类的名字 + 说明。

    `min-height: 36px; padding: 6px 12px; border-radius: 999px; background: var(--card)`。
    """

    asked_seek = Signal(float)

    def __init__(self, parent=None, one=None, kind=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRecEventRow")
        self._one = dict(one or {})
        self.setMinimumHeight(ROW_MIN_H)
        box = QHBoxLayout(self)
        box.setContentsMargins(12, 6, 12, 6)
        box.setSpacing(8)
        self.when = QLabel(_clock(self._one.get("t") or 0))
        self.when.setObjectName("evoRecEventWhen")
        box.addWidget(self.when, 0)
        self.what = QLabel(str(kind or self._one.get("kind") or ""))
        self.what.setObjectName("evoRecEventKind")
        box.addWidget(self.what, 0)
        self.note = QLabel(str(self._one.get("text") or self._one.get("detail") or ""))
        self.note.setObjectName("evoRecEventText")
        box.addWidget(self.note, 1)

    def seek(self):
        self.asked_seek.emit(float(self._one.get("t") or 0))
        return self._one.get("t")

    def apply_theme(self):
        colors = colors_of(self)
        #: ⚠ 第 124 轮：原来这里还有一句 `self.setStyleSheet("QFrame#evoRecEventRow { … }")` ——
        #: 控件给自己的 objectName 写规则（agent-6 `double_styles()` 13 处里归我的那 1 处）。
        #: 删掉，那条规则报 agent-6 补进 `qt_theme.py`：
        #:
        #:     QFrame#evoRecEventRow { background: <card>; border: 1px solid <border>;
        #:                             border-radius: 18px; }
        #:
        #: `.rec-event` 那个 1px 边框 + 999px 圆角 + `--card` 底色。圆角写 18 = 36/2，
        #: Qt 会把半径夹到高度的一半，药丸就是药丸
        self.when.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.what.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


#: `recordings_watch.html:28-31` 那三样（badge 那一个在链接块最前面）。
#: ⚠ 用 `+` 断开「伤害 …」和「在战绩里看」：`tag_pieces()` 按空白切，模板那边
#: `<span>伤害 <span class="num">N</span></span><span class="rec-match-go">在战绩里看</span>`
#: 是两片，一个 Constant 整句写就永远对不上（铁律 9，和第 118 轮筛选栏那个坑同一个）
WATCH_MATCH_SIDE = "击杀 {kills} · 伤害 {damage} · " + "在战绩里看"


#: ⚠ 第 122 轮 ④：`:21-23` 那三个跟着标题的小标签，壳里原来是**三种实现** ——
#: `· 剪辑名` 拼进标题字符串（`.rec-watch-clip`）、`未完成` 只在 `qt_recordings` 的卡片上
#: 有一个词、`黑屏` 只有 banner 没有 tag。现在统一成标题那一行的三颗 QLabel
#: （`style_recordings.css:32` `.rec-tag.inline { position: static; vertical-align: middle }`）
WATCH_CLIP_NAME = " · {name}"                                # `:21` `.rec-watch-clip`
TAG_UNFINISHED = "未完成"                                    # `:22` `.rec-tag.inline`
TAG_BLACK = "黑屏"                                            # `:23` `.rec-tag.inline`
#: ② `:35` 那颗按钮上的字 + 两个 aria（`aria-expanded` 跟着收放换）
EDIT_TOGGLE_TEXT = "快速剪辑"
EDIT_TOGGLE_ARIA = "快速剪辑"
#: ⚠ 第 332 轮复查：`:35` `aria-controls="rec-edit"` 指的是网页那块 `#rec-edit`；壳里点它走
#: ——`aria-controls` 指到壳里那个真控件（`evoRecWatchRight`），`aria-description` 把「收放的是右列」说清。
#: controls 等价 123 已收（285-289 复查），这条是复查——壳对偶已挂 `EDIT_CONTROLS` + `EDIT_TOGGLE_DESC`
#: **两个语义**。`aria-controls` 指到壳里那个真控件上，`aria-description` 把「收放的是右列」说清
#: `_set_right(1)`（右列那个 `QStackedWidget` 切页，objectName `evoRecWatchRight`，`:507`）——
#: **两个语义**。`aria-controls` 指到壳里那个真控件上，`aria-description` 把「收放的是右列」说清
EDIT_CONTROLS = "evoRecWatchRight"
EDIT_TOGGLE_DESC = "展开或收起右列那个快速剪辑面板（切到剪辑轨那一页）"


def match_side(item):
    """`recordings_watch.html:25-38` 那个 `.rec-watch-side` 里三个数（没有就 `None`）。

    模板那边读 `item.badge` / `item.match.placement` / `.kills` / `.damage`，
    `is not none` 才写数、否则 `—`（原则 4：读不出来留空不填 0）。"""
    got = item if isinstance(item, dict) else {}
    match = got.get("match") if isinstance(got.get("match"), dict) else {}

    def pick(key):
        value = got.get(key, match.get(key))
        return None if value is None or value == "" else value

    place = pick("placement")
    return {"badge": str(got.get("badge") or ("#" + str(place) if place else "")) or "—",
            "kills": pick("kills"), "damage": pick("damage")}


class _IoKeys(QObject):
    """`_recordings_watch_edit_keys.html:2-8` 那一根 `document.addEventListener("keydown")`
    的壳版：剪辑开着时 **I = 起点、O = 终点**。

    ⚠ 第 367 轮复查：`_recordings_watch_edit.html:68/:74` rec-edit-in/out
    aria-keyshortcuts="I"/"O"——网页读屏念快捷键。壳里 I/O 那根 app 级
    eventFilter 接键 + 那两颗 nudge 按钮（aria-label 已报「起点/终点」）——
    keyshortcuts 等价，这条是复查。

    网页挂在 document 上、焦点在谁身上都接——壳里对应的就是 **app 级**事件过滤器
    （装在页子上只接得到页面自己那一份）。挂在页面名下当子对象：页面 deleteLater
    时 Qt 自动摘掉注册。守卫全走 `qt_rec_edit` 那两个原函数（`key_ignore` /
    `key_piece`，模板 3-5 行：输入框里、按着 Ctrl/Alt/Meta、长按重复、面板收着
    都不算），壳里多一条「焦点是下拉/数字框也算输入框」。"""

    def __init__(self, page):
        QObject.__init__(self, page)
        #: ⚠ 弱引用：页面 ↔ 过滤器是父子双向的，强引用一挂就是个环——页面 GC 不掉、
        #: 过滤器一直挂在 app 上，下一张页面建起来之前旧页面还在抢键（第 139 轮
        #: io_checks 撞的就是这个：旧页面的过滤器先跑、act 完返回 True 把新页面吞了）
        self._ref = weakref.ref(page)

    def eventFilter(self, obj, event):
        import qt_rec_edit as E

        if event.type() != QEvent.Type.KeyPress:
            return False
        page = self._ref()
        if page is None:
            return False
        editor = getattr(page, "editor", None)
        right = getattr(page, "right", None)
        if editor is None or right is None or int(right.currentIndex()) != 1:
            return False                      # `panel.hidden`
        mods = event.modifiers()
        focused = QApplication.focusWidget()
        #: 输入框那族：网页是 tag 判（input/textarea/select/contentEditable）。
        #: ⚠ Qt 这边没有 `isEditable`——可编辑控件说的是 `not isReadOnly()`
        #: （QLineEdit / QTextEdit / QSpinBox 都有）；`<select>` 对的是 QComboBox
        #: （它没有 isReadOnly，单判类型）
        editable = focused is not None and (
            isinstance(focused, QComboBox)
            or (hasattr(focused, "isReadOnly") and not focused.isReadOnly()))
        if E.key_ignore("", editable=editable,
                        ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
                        meta=bool(mods & Qt.KeyboardModifier.MetaModifier),
                        alt=bool(mods & Qt.KeyboardModifier.AltModifier),
                        repeat=bool(event.isAutoRepeat())):
            return False
        act = E.key_piece(event.text())
        if not act:
            return False
        editor.act(act)
        return True


class RecWatchPage(_Themed, QWidget):
    """整页。`asked_back` → 录像页。

    第 65 轮补三样（模板 `recordings_watch.html` 那一页壳里原来整块没有）：
    - `:46-53` 全黑那条横幅（内置 OBS / 玩家自己的 OBS 两套说法）
    - `:134-158` 底下那一排动作：「在资源管理器中显示」+ 删除
    - 删除那颗**发信号**（`asked_delete`），确认句在 `delete_confirm()` 里 ——
      ⚠ 不在这里弹模态 `QMessageBox`：offscreen 下弹出来会卡住 `qt_dead` 那种逐颗按的测试，
      确认交给页面那侧接（`qt_recordings.RecordingsPage` 有 `delete_many`）
    """

    asked_back = Signal()
    #: 删除那一颗：`{"name": 文件名, "size": "12.3 MB", "edit": bool, "whole": bool,
    #: "confirm": 那一句, "group": 那一局}` —— 页面那侧接过去问一句再删
    asked_delete = Signal(dict)
    #: 第 137 轮：波形抽回来了（后台线程 emit、排队到 UI 线程画）。⚠ 原来那版用的
    #: `QTimer.singleShot(0, …)`——**从后台线程调它，定时器建在调用线程的事件循环上**，
    #: 而那个线程没有循环，永远不触发（测试红了才看见）。Signal 排队才是正路
    _wf_got = Signal(object)

    def __init__(self, parent=None, data=None, conn=None):
        QWidget.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoRecWatchPage")
        self._data = data or {}
        self._conn = conn
        item = self._data.get("item") or {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)
        root.addLayout(self._head(item))

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        left = QWidget()
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(8)
        self.player = _build_player(left, self._data)
        left_box.addWidget(self.player, 0)   # 锁了 16:9，高度自己算（原来是 1）
        self.lane = EventLane(left, item.get("duration") or 0, item.get("events") or [], item.get("gaps") or [])
        self.lane.asked_seek.connect(self._seek)
        left_box.addWidget(self.lane, 0)
        #: 第 137 轮：波形那一层——`_wf_req` 是「第几趟」，后台结果回来对不上号就丢
        #: （换录像、重新问的时候旧那趟不作数）
        self._wf_req = 0
        self._wf_cache = None        # 第 138 轮：抽回来的那份，剪辑轨的放大条也要（同一份）
        self._wf_got.connect(self._wf_deliver)
        self._start_waveform()
        #: 第 139 轮：I / O 那两个键（`_recordings_watch_edit_keys.html:2-8`）——app 级
        #: 过滤器，焦点在哪个控件上都接得到（守卫在 `_IoKeys` 里）
        self._io_keys = _IoKeys(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._io_keys)
        self.events = EventList(left, item.get("events") or [], self._data.get("lead") or {})
        self.events.asked_seek.connect(self._seek)
        # ⚠ 第 100 轮：原来是 `addWidget(self.events, 2)` —— 画面 1、事件 2，
        # 900 高的窗口里画面 261、事件那一排 520（10 个事件一行一个）。模板那边
        # `.rec-events` 是内容高的 flex-wrap，多出来的空给下面。改 0 + 尾部一条拉伸
        left_box.addWidget(self.events, 0)
        self.black_note = QLabel("")
        self.black_note.setObjectName("evoRecBlackNote")
        self.black_note.setWordWrap(True)
        self.black_note.setProperty("warn", True)
        self.black_note.hide()
        left_box.addWidget(self.black_note, 0)
        self.actions = self._actions(left, item)     # `:134-158` 底下那一排
        left_box.addLayout(self.actions, 0)          # ⚠ 那是一个 QHBoxLayout，不能 addWidget
        left_box.addStretch(1)
        body.addWidget(left, 1)

        self.right = QStackedWidget()
        self.right.setObjectName("evoRecWatchRight")
        import qt_clips

        self.clips = qt_clips.attach_clips(self.right, self._data.get("clips"), self._data.get("edit"), item,
                                          can_save=self._data.get("can_save", False),
                                          saved_auto=self._data.get("saved_auto", False),
                                          clip_note=self._data.get("note"),
                                          current_id=self._data.get("full_id"))
        self.right.addWidget(self.clips)
        #: 「快速剪辑」那个编辑器（`qt_rec_edit.EditPanel`）：只在整局录像上有，点标题右边那个按钮才切过去。
        #: **懒建**：`load_watch` 拿不到录像时 `edit` 是 None，`set_data` 塞进真数据时才建
        self.editor = None
        self.edit_toggle = None
        self._root = root
        if self._data.get("edit"):
            self._build_editor()
        body.addWidget(self.right, 0)
        root.addLayout(body, 1)
        self._set_right(0)

    # ---------- 底下那一排动作（`:134-158`）----------
    def _actions(self, parent, item):
        """「在资源管理器中显示」+ 删除。删除那颗只发信号（确认框在页面那侧）。

        模板那边是两个 `<form>`：`:135-140` 显示、`:141-150` 片段那一支、`:151-158` 整局那一支。
        """
        box = QHBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        self.folder_btn = QPushButton(SHOW_FOLDER)
        self.folder_btn.setObjectName("evoRecQuick")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.folder_btn.setProperty("_evo_hand_cursor", True)
        self.folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.folder_btn.clicked.connect(self._show_folder)
        box.addWidget(self.folder_btn)
        box.addStretch(1)
        self.del_btn = QPushButton(delete_text(edit=bool(item.get("clip")), whole=not item.get("clip")))
        self.del_btn.setObjectName("evoRecDanger")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.del_btn.setProperty("_evo_hand_cursor", True)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.del_btn.setToolTip(DEL_FULL_ASK)     # 问句随数据换，`_set_black` 那一路一起更新
        self.del_btn.clicked.connect(self._ask_delete)
        box.addWidget(self.del_btn)
        self.actions = box
        return self.actions

    def _show_folder(self):
        """`:134-139` 那颗：文件所在文件夹选中它（`qt_recordings._open_folder` 同一套）。"""
        import os

        path = self._data.get("video")
        if not path:
            return False
        try:
            if os.name == "nt":
                os.startfile(str(path))     # noqa: S606  Windows 上就是「打开所在位置」
                return True
            import subprocess

            subprocess.Popen(["xdg-open", str(path)])     # noqa: S603
            return True
        except OSError:
            return False

    def _ask_delete(self):
        """删除那颗：拼一句确认，发 `asked_delete`（页面那侧接）。"""
        item = (self._data.get("item") or {})
        clip = item.get("clip") or {}
        whole = not item.get("clip")
        name = str(clip.get("name") or item.get("title") or "录像")
        # `:144` `:153` 那个 `item.size_text`：`_decorate` 那一层给的是 `group_size_text`
        size = str(item.get("size_text") or item.get("group_size_text") or size_text(item.get("size") or 0))
        has_clips = bool(self._data.get("clips"))
        payload = {"name": name, "size": size, "edit": bool(clip.get("edit")), "whole": whole,
                   "has_clips": has_clips, "group": item.get("group"), "id": item.get("id"),
                   "confirm": delete_confirm(name, size, edit=bool(clip.get("edit")), has_clips=has_clips,
                                             whole=whole)}
        self.del_btn.setText(delete_text(edit=bool(clip.get("edit")), whole=whole))
        self.del_btn.setToolTip(payload["confirm"])
        self.del_btn.setAccessibleName(payload["confirm"])
        self.asked_delete.emit(payload)
        return payload

    # ---------- 顶上那一行 ----------
    def _head(self, item):
        out = QHBoxLayout()
        out.setContentsMargins(0, 0, 0, 0)
        out.setSpacing(10)
        self.back = QPushButton("‹ 录像")
        self.back.setObjectName("evoRecBack")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.back.setProperty("_evo_hand_cursor", True)
        self.back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.back.setAccessibleName("回录像列表")
        self.back.clicked.connect(self.asked_back.emit)
        out.addWidget(self.back, 0)
        mid = QVBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(1)
        clip = item.get("clip") or {}
        # `.rec-watch-title h2 .legend-label`（`recordings_watch.html:21`）：标题前面那个
        # 18 像素的小头像（第 93 轮接上）。`.rec-tag` 那几个内联标签拼在标题后面，所以标题
        # 这一格是「头像 + 文字」一个 HBox，不是光板 QLabel
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)  # .legend-label { gap: 6px }
        self.icon = LegendIcon()
        head.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        #: ⚠ 第 122 轮 ④：原来 `bits[-1]` 把 `· 剪辑名` 拼进标题字符串里了，
        #: `未完成` / `黑屏` 那两个 tag 一个都没有。拆成三颗独立的 QLabel
        self.title = QLabel(str(item.get("title") or "录像"))
        self.title.setObjectName("evoRecWatchTitle")
        head.addWidget(self.title, 0)
        self.clip_label = QLabel("")
        self.clip_label.setObjectName("evoRecWatchClip")
        self.clip_label.setVisible(False)
        head.addWidget(self.clip_label, 0)
        self.tag_unfinished = QLabel(TAG_UNFINISHED)
        self.tag_unfinished.setObjectName("evoRecTag")
        self.tag_unfinished.setProperty("tag", True)
        self.tag_unfinished.setVisible(False)
        head.addWidget(self.tag_unfinished, 0)
        self.tag_black = QLabel(TAG_BLACK)
        self.tag_black.setObjectName("evoRecTag")
        self.tag_black.setProperty("tag", True)
        self.tag_black.setVisible(False)
        head.addWidget(self.tag_black, 0)
        head.addStretch(1)
        mid.addLayout(head)
        self.note = QLabel(" · ".join(bit for bit in (
            str(item.get("subtitle") or ""), str(clip.get("range") or ""),
            str(item.get("clock") or clock_text(item.get("duration") or 0)),
            str(item.get("size_text") or size_text(item.get("size") or 0))) if bit))
        self.note.setObjectName("evoRecWatchNote")
        mid.addWidget(self.note)
        out.addLayout(mid, 1)
        #: ⚠ 第 121 轮：模板 `:25-38` 那个 `.rec-watch-side` 是 head 右边那一块 ——
        #: 整块是个链接（badge `#名次` + 击杀 + 伤害 + 「在战绩里看」），
        #: 有剪辑时右边还有 `#rec-edit-toggle`（`:35`，`hidden` 那一支）。
        #: 壳里 `evoRecWatchMeta` 这一格**位置有、objectName 有、`:711` 那行样式也有，
        #: 就是全文件没有一处 `setText`** —— 一直是空的。`--min 5` 报的「在战绩里看」
        #: （`:31`）就是它
        self.meta = QLabel("")
        self._fill_side(self.meta, item)
        self.meta.setObjectName("evoRecWatchMeta")
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        out.addWidget(self.meta, 0)
        self._fill_side(self.meta, item)
        return out

    @staticmethod
    def _fill_side(label, item):
        """`recordings_watch.html:25-38` `.rec-watch-side` 那三个数写进 `evoRecWatchMeta`。

        ⚠ 第 121 轮：`_head()` 建 meta 那一格的时候 `item` 还是空的（`set_data()` 才换进来），
        而 `set_data()` 原来不刷它 —— 所以单独抽一个方法，**两头都调**，
        和 `title` / `icon` / `lane` / `events` 那几处一样。"""
        side = match_side(item if isinstance(item, dict) else {})
        label.setText(WATCH_MATCH_SIDE.format(
            badge=side["badge"],
            kills="—" if side["kills"] is None else side["kills"],
            damage="—" if side["damage"] is None else f"{int(side['damage']):,}"))

    def _build_editor(self):
        """「快速剪辑」那个真编辑器（`qt_rec_edit.EditPanel`：剪辑轨、放大微调条、关键帧吸附、
        几段挪删、改了就存那五个 `AutosaveForm`）+ 标题右边那个按钮。"""
        import qt_rec_edit

        if self.editor is None:
            view = dict(self._data.get("edit") or {})
            view["pieces"] = [[one.get("start"), one.get("end")] for one in (view.get("pieces") or [])
                              if isinstance(one, dict)]
            #: ⚠ 第 148 轮（PR #297 评审）：时长从页面数据里来（网页 `#rec-timeline`
            #: 那个 `data-duration`），`edit_view` 那份只有关键帧/候选/上限——原来
            #: 不递，120 秒的录像交给编辑器时长永远是 0，段也画不出来
            if not view.get("duration"):
                view["duration"] = (self._data.get("item") or {}).get("duration") or 0
            #: 第 154 轮：放大条轨道底下那排事件点（网页 `_recordings_watch_edit.html:46`
            #: `rec-zoom-evs` 那个容器喂的就是 `item.events`——`edit_view` 那份没有它）
            view["events"] = (self._data.get("item") or {}).get("events") or []
            self.editor = qt_rec_edit.EditPanel(self.right, view)
            self.right.addWidget(self.editor)
            #: ⚠ 第 148 轮：导出那颗的信号原来零接收方——接上 `highlights.save_edit`
            #: 那条链（网页是 POST `/recordings/edit` 再整页跳到新剪辑）
            self.editor.asked_export.connect(self._export_pieces)
            #: 第 154 轮：事件点那颗 → 跳到那一秒（跟事件列表、播放页轨道同一条 `_seek`）
            self.editor.asked_seek.connect(self._seek)
            if self._wf_cache:
                self.editor.zoom.set_waveform(self._wf_cache)   # 波形先落地的话建完补一份
        if self.edit_toggle is None:
            self.edit_toggle = QPushButton(EDIT_TOGGLE_TEXT)
            self.edit_toggle.setObjectName("evoRecEditToggle")
            self.edit_toggle.setCheckable(True)
            # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
            self.edit_toggle.setProperty("_evo_hand_cursor", True)
            self.edit_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
            self.edit_toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.edit_toggle.setAccessibleName(EDIT_TOGGLE_ARIA)
            #: ⚠ 第 122 轮 ②：`:35` 那两个 aria（`aria-expanded="false"` + `aria-controls="rec-edit"`）
            self.edit_toggle.setProperty("ariaControls", EDIT_CONTROLS)
            self.edit_toggle.setAccessibleDescription(EDIT_TOGGLE_DESC)
            self.edit_toggle.setProperty("ariaExpanded", "false")
            self.edit_toggle.clicked.connect(lambda _c=False: self._set_right(1 if self.edit_toggle.isChecked() else 0))
            self._root.itemAt(0).layout().addWidget(self.edit_toggle)
        return self.editor

    def _fill_head(self, item):
        """`:21-23` 那三颗小标签 + `:149` 那颗删除按钮的字，跟着 `item` 刷。

        ⚠ 第 122 轮：和 `_fill_side()` 一模一样的病 —— `_head()` 建的时候 `item` 还是空的、
        `set_data()` 换了 `item` 不刷它们。**两头都调**。

        ⚠ 删除那颗按钮的字：`_actions():530` 建的时候**分过了**
        （`delete_text(edit=…, whole=…)`，三支「删除这个剪辑 / 删除这一段 / 删除」都在），
        可 `set_data()` 换了 `item` 不刷 —— 和 `:534` 那句「问句随数据换」的 tooltip 一样，
        **两句都得跟着换**。"""
        one = item if isinstance(item, dict) else {}
        clip = one.get("clip") if isinstance(one.get("clip"), dict) else {}
        name = str(clip.get("name") or "")
        self.clip_label.setText(WATCH_CLIP_NAME.format(name=name) if name else "")
        self.clip_label.setVisible(bool(name))
        self.tag_unfinished.setVisible(bool(one.get("unfinished")))
        self.tag_black.setVisible(bool(one.get("black")))
        if self.del_btn is not None:
            self.del_btn.setText(delete_text(edit=bool(clip), whole=not clip))
            self.del_btn.setToolTip(delete_confirm(
                str(one.get("video_name") or one.get("name") or ""), str(one.get("size_text") or ""),
                edit=bool(clip), whole=not clip))
        return self

    def _set_right(self, index):
        self.right.setCurrentIndex(int(index))
        #: ⚠ 第 122 轮 ②：`aria-expanded` 跟着走（`:35` 那个初始是 `"false"`）。
        #: `self.edit_toggle` 是**懒建**的（`:506` 那个 None，`_build_editor()` 才装），
        #: 而 `:525` 那句 `_set_right(0)` 在建之前就跑了 —— 所以要判 None
        if self.edit_toggle is not None:
            self.edit_toggle.setChecked(int(index) == 1)
            self.edit_toggle.setProperty("ariaExpanded", "true" if int(index) == 1 else "false")
            #: ⚠ 第 297 轮：`_recordings_watch_edit_preview.html:71`
            #: JS setAttribute("aria-expanded")——网页读屏念「已展开」。
            #: 壳里 ariaExpanded property 是视觉态，补 accessibleDescription
            self.edit_toggle.setAccessibleDescription("已展开" if int(index) == 1 else "")
        return int(index)

    # ---------- 数据 ----------
    def data(self):
        return self._data

    def set_data(self, data):
        prev_id = str(((self._data or {}).get("item") or {}).get("id") or "")
        self._data = data or self._data
        item = self._data.get("item") or {}
        self.title.setText(str(item.get("title") or "录像"))
        # `legend_icon`（`panel_recordings._decorate`）= `LEGEND_ICONS.get(r["legend"])`，
        # 是 static 里那条路径；`legend_pixmap` 认 `.svg` 结尾就直接当路径用
        self.icon.set_legend(item.get("legend_icon") or item.get("legend") or "")
        self._fill_side(self.meta, item)          # 第 121 轮：`:25-38` 那一格跟着 item 刷
        self._fill_head(item)                     # 第 122 轮：`:21-23` 那三个 tag + `:149` 那颗字
        self.lane.set_data(item.get("duration") or 0, item.get("events") or [], item.get("gaps") or [])
        self._start_waveform()
        self.events.set_events(item.get("events") or [])
        self._set_black(item)
        #: ⚠ 第 148 轮（PR #297 评审）：缓存播放页从 A 切 B——标题和删除对象切到 B 了，
        #: 播放器还放着 A（`_build_player` 只在建的时候喂一次 source）。路径换了就重喂
        video = self._data.get("video") or item.get("video")
        if video and self.player is not None:
            setter = getattr(self.player, "set_source", None)
            if callable(setter) and str(getattr(self.player, "_source", "") or "") != str(video):
                try:
                    setter(video)
                except Exception:  # noqa: BLE001  没装 QtMultimedia 的机器只剩控制条
                    pass
        if self.clips is not None:
            self.clips.set_data(self._data.get("clips"), self._data.get("edit"))
        #: ⚠ 第 148 轮：剪辑器也跟着换——网页导出完是 `location.href` 整页重灌，
        #: 壳里原来编辑器建一份用到老，上一支录像的段留在新一支的轨上
        cur_id = str(item.get("id") or "")
        if self._data.get("edit") and (self.editor is None or (cur_id and cur_id != prev_id)):
            if self.editor is not None:
                self.right.removeWidget(self.editor)
                self.editor.deleteLater()
                self.editor = None
            self._build_editor()
            self.apply_theme()
        return self

    def _export_pieces(self, pieces_json):
        """导出那颗（网页 `_recordings_watch_edit_keys.html:77`：POST `/recordings/edit`
        → `location.href` 跳新剪辑的播放页）。壳里没有 Flask：`highlights.save_edit`
        是纯函数直接调，剪好就地 `set_data` 到新剪辑那一支。

        ⚠ 第 150 轮：失败原来只回 `{"ok": False, "error": …}`——`asked_export` 是信号，
        回给谁都没人接，**炸了静悄悄**（网页那边 catch 里 `fail(err.message)` 写在编辑器
        错误行上）。现在失败就地写编辑器那一行。"""
        import json

        import highlights
        import panel_recordings as PR

        item = self._data.get("item") or {}
        rid = str(item.get("group") or item.get("id") or "")
        path = PR.resolve(rid) if rid else None
        if path is None:
            return self._export_fail("找不到这个录像（可能已经删掉了）")
        try:
            pieces = json.loads(str(pieces_json or "null"))
        except ValueError:
            pieces = None
        try:
            out = highlights.save_edit(PR._ffmpeg(), path, pieces, log=lambda line: None)
        except highlights.HighlightError as exc:
            return self._export_fail(f"没剪成：{exc}")
        PR._invalidate_entries_cache()
        self._set_right(0)  # 回画面那一栏（网页整页重灌，天然在画面上）
        import qt_recordings_watch as W

        self.set_data(W.load_watch(f"{out.parent.name}/{out.stem}", self._conn))
        return {"ok": True, "url": f"{out.parent.name}/{out.stem}"}

    def _export_fail(self, text):
        """网页导出 catch 里那句 `fail(err.message)`：写在编辑器错误行上
        （`EditPanel.fail`，`:1299`——「这段太短了」那一行）。回的那份 dict 给测试和
        以后真接信号的人留着。"""
        if self.editor is not None:
            self.editor.fail(text)
        return {"ok": False, "error": text}

    def reload(self):
        """重新问一次（`:134` 那一支）：删掉一个剪辑 / 整局以后、`qt_app._delete_recording` 调它。

        ⚠ id 用 `item["group"]`（`resolve()` 认的就是 `年-月/文件名` 那个，删剪辑那一支
        也一样 —— 剪辑文件在面板里就是一张卡）。删的是整局那一支时 id 认不出来 →
        `load_watch()` 回一份空的、页面上写「找不到这个录像」，宿主那边同时 `show_page`
        回列表，所以看不出来。"""
        item = self._data.get("item") or {}
        rid = str(item.get("group") or item.get("id") or "")
        if not rid:
            return self
        import qt_recordings_watch as W

        return self.set_data(W.load_watch(rid, self._conn))

    def _set_black(self, item):
        """`:44-53` 那条横幅：抽帧看出整段全黑（`item.black`）。

        内置 OBS 和玩家自己的 OBS 说法不同（`item.embedded`）。网页那边 `:56` 还给播放器挂了
        `aria-describedby="rec-black-note"`，壳里就把那句话挂到 `accessibleDescription` 上。
        """
        one = item or {}
        if not one.get("black"):
            self.black_note.hide()
            return False
        text = black_note(bool(one.get("embedded")))
        self.black_note.setText(text)
        self.black_note.setVisible(True)
        if self.player is not None:
            self.player.setAccessibleDescription(text)
        return True

    def _start_waveform(self):
        """第 137 轮：轨道下面那层音频波形（模板 `:103-104` `data-waveform-url` /
        `data-waveform-cancel-url` 那一族——网页是 canvas 异步 fetch，壳里直接调
        `recording_waveform` 模块）。

        先查磁盘缓存（同步、便宜——`read_cache` 就是读那个 `.wf.json` 对指纹）；
        没命中后台线程抽（ffmpeg 管道，单槽位抢占、切录像自动终止旧进程都是模块
        自带的，壳里不用 `cancel`）。晚到的结果拿 `_wf_req` 对号——换录像、重新问
        之后旧那趟不作数。没 ffmpeg（源码跑、玩家没装）走 `no_ffmpeg` 那条路
        静默降级，轨道空着，跟网页 `unavailable` 一个意思。"""
        video = self._data.get("video")
        self._wf_req += 1
        req = self._wf_req
        self.lane.clear_waveform()
        if video is None:
            return req
        try:
            got = recording_waveform.read_cache(video)
        except Exception:  # noqa: BLE001
            got = None
        if isinstance(got, dict) and got.get("ok"):
            self._wf_deliver(got)
            return req
        duration = (self._data.get("item") or {}).get("duration") or 0
        threading.Thread(target=self._wf_fetch, args=(video, duration, req),
                         daemon=True, name="evo-waveform").start()
        return req

    def _wf_deliver(self, got):
        """第 138 轮：波形落地——播放页那条轨道 + 剪辑轨的放大条**同一份**
        （网页 `wf.data` 两边共用；剪辑轨可能还没建，存 `_wf_cache`，
        `_build_editor` 那边建完补一份）。"""
        self._wf_cache = got
        self.lane.set_waveform(got)
        #: ⚠ `self.editor` 是 `:578` 才挂的（这一趟建页时还没走到）——getattr 兜
        editor = getattr(self, "editor", None)
        if editor is not None:
            editor.zoom.set_waveform(got)

    def _wf_fetch(self, video, duration, req):
        """后台那一趟：ffmpeg 路径照 `qt_recordings.ensure_thumbs` 那条路
        （`recorder.find_ffmpeg(panel_recordings.DATA_DIR)`，找不到回 None、
        模块自己回 `no_ffmpeg`）。回来对不上号就丢。"""
        try:
            import panel_recordings as P
            import recorder
            ffmpeg = recorder.find_ffmpeg(P.DATA_DIR)
            got = recording_waveform.get_waveform(video, ffmpeg, duration=duration or None,
                                                  data_dir=P.DATA_DIR, request_id=str(req))
        except Exception:  # noqa: BLE001
            got = None
        if isinstance(got, dict) and got.get("ok") and req == self._wf_req:
            self._wf_got.emit(got)

    def _seek(self, seconds):
        player = self.player
        for name in ("set_position", "seek", "set_time"):
            got = getattr(player, name, None)
            if callable(got):
                try:
                    return got(int(seconds * 1000) if name == "set_position" else seconds)
                except Exception:  # noqa: BLE001
                    continue
        return seconds

    def position(self):
        for name in ("position", "time", "position_ms"):
            got = getattr(self.player, name, None)
            if callable(got):
                try:
                    return got()
                except Exception:  # noqa: BLE001
                    continue
        return 0.0

    def apply_theme(self):
        colors = colors_of(self)
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 15px; font-weight: 600;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.meta.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        if self.black_note is not None and self.black_note.isVisible():
            self.black_note.setStyleSheet(f"color: {colors['warn_text']}; font-size: 11px;")
        self.lane.apply_theme()
        self.events.apply_theme()
        if self.clips is not None:
            self.clips.apply_theme()
        if self.editor is not None:
            self.editor.apply_theme()
        return self


def _build_player(parent, data):
    """画面那一块：`WatchPlayer` + `QVideoWidget`（`QtMultimedia` 自带 FFmpeg）。

    `WatchPlayer.set_video()` 第 44 轮就留了这个口子，一直没人喂东西进去。

    ⚠ ⚠ **第 96 轮**：这个函数从写下来那天起**一次都没真跑过**，两层掩盖套在一起 ——

    1. `PySide6-Addons` 在 `requirements.txt` 里是注释掉的（第 96 轮才装上）→
       那两句 `from PySide6.QtMultimedia …` 抛 `ImportError` → 走 `except` → 只剩控制条。
       测试量的是那一支，**看着是对的**
    2. 装上以后第一次真跑，`player.setMedia(url)` 抛的是
       **`AttributeError: 'QMediaPlayer' object has no attribute 'setMedia'`** ——
       PySide6 6.12 只导出 `setSource()`（Qt6 的正名；`setMedia` / `setMediaContent`
       是 Qt5 那套，PySide6 没给别名）。而 `except Exception: pass` 把这一句也吃了：
       `widget` 建好了、`player` 建好了、`setVideoOutput` 也过了，**`setMedia` 之后的
       `host.set_video(widget)` 一句都没执行**，探针一看「`_media` 有东西」就以为接线对了
    3. 于是「没有 QtMultimedia 就只剩控制条」这句注释还成立，`source` 是空的、
       `mediaStatus` 是 `NoMedia`、画面全黑，**和真没装一模一样**

    还有一样：那一版 `QVideoWidget(host)` 建了、`set_video()` 记了，**一句 `addWidget`
    都没有** —— 画面不在版面上（`screen` 492×196 的时候它是 100×30，`QLabel` 的默认尺寸），
    控制条还是和它**并排**抢宽度。`build_player()` 里 `addWidget` + 控制条摘出来贴底
    才把这两样都办了。

    第 96 轮搬进 `build_player()`（看直播那一格共用同一个），这里只留「喂哪个文件」。
    """
    from qt_watch_player import build_player

    host = build_player(parent, danmaku=False, source=data.get("video"))
    # 模板 `style_recordings.css:141`：`.rec-video { aspect-ratio: 16 / 9 }` ——
    # 这一页锁比例，看直播那一页不锁（`.watch-screen` 撑满那一格）
    host.set_aspect(16 / 9)
    return host


def watch_page(parent=None, data=None, conn=None):
    page = RecWatchPage(parent, data, conn)
    page.setAccessibleName("放一个录像")
    page.apply_theme()
    return page


__all__ = ["LANE_HEIGHT", "EVENT_ROWS", "ROW_MIN_H", "load_watch", "EventLane", "EventRow", "EventList", "RecWatchPage",
           "watch_page", "colors_of"]

# 第 65 轮补的提示 / 无障碍文案（照抄 `recordings_watch.html`，规矩写在文件上面那一节）
__all__ += ["WATCH_CLIP_NAME", "TAG_UNFINISHED", "TAG_BLACK", "EDIT_TOGGLE_TEXT", "EDIT_CONTROLS",
            "EDIT_TOGGLE_DESC",
            "BLACK_HEAD", "BLACK_EMBEDDED", "BLACK_OBS", "BLACK_LAPTOP", "BLACK_GPU", "BLACK_TAIL", "NO_EVENTS",
            "NO_EVENTS_TAIL", "SHOW_FOLDER", "DEL_CLIP", "DEL_SEG", "DEL_FULL", "DEL_CLIP_ASK", "DEL_SEG_ASK",
            "DEL_FULL_ASK", "DEL_TAIL", "DEL_KEEP", "black_note", "no_events_text", "delete_confirm", "delete_text"]
