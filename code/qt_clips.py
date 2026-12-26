# -*- coding: utf-8 -*-
"""录像播放页「高光和剪辑」那一栏 + 快速剪辑面板（第 33 轮，阶段 4 收尾）。

两个模板 139 行：

- `_recordings_watch_clips.html` 46 行——「高光片段」一栏（这一局的每一段、保存高光的按钮）。从
  `recordings_watch.html` 拆出来的，原样搬过来没改；在那里用顶格的 `{% include %}` 放回原处
- `_recordings_watch_edit.html` 93 行——快速剪辑的面板（2026-11-26，只在**整局录像**上有，入口按钮在顶部
  标题栏右侧）。独立剪辑轨按住拖拉选段 / 点「添加当前片段」/「把这局的高光加进来」；选中任意一段后在剪辑轨和
  局部放大条上都能直接拖动左右把手微调（视频画面实时联动），同时提供点按微调按钮和 I / O 快捷键。
  **直接切不重新压缩，起点自动吸附到关键帧**（`highlights.save_edit`）。挑好的几段记在 sessionStorage

另外那四片 `_recordings_watch_edit_drag`(260) / `_keys`(109) / `_preview`(144) / `_render`(254) 是
**JS 脚本片**（`_keys.html` 109 行里 `{% %}` 只有一行注释，其余全是 IIFE）——它们不进这一轮，
在 Qt 里那些逻辑是信号槽，留到阶段 7 删壳代码时一起走。

第 33 轮的坑见 `docs/面板.md`「Qt 壳里的高光和剪辑」。
"""

# ---------- 一、高光那一栏（_recordings_watch_clips.html） ----------
CLIPS_TITLE = "高光片段"
CLIPS_EDITED_TITLE = "高光和剪辑"
CLIP_NOW_TAG = "正在放"
CLIP_RANGE_TAIL = " · "
SR_CLIP = "，整局的 {range}，{clock}，{size}，有{events}段"
SR_KINDS = {"champion": "冠军", "kill": "击杀", "knock": "击倒", "assist": "助攻", "dead": "阵亡",
            "respawned": "复活", "revived": "拉起", "assist_knock": "击倒助攻"}
SAVE_TEXT = "保存高光"


def kind_name(css):
    """`ev-kill` → 击杀。

    ⚠ **第 100 类**：`kinds` 那一列装的是 **CSS 类名**（`ev-kill`、`ev-champion`，
    `_recordings_watch_clips.html:32` 那个 `{% for css in c.clip.kinds %}<span class="{{ css }}">`），
    `SR_KINDS` 的键却是**光名**（`kill`、`champion`）—— 两处都写成
    `SR_KINDS.get(css, css)`，`get` 的默认值是 `css` 自己，于是片段卡那一行写的是
    「ev-kill ev-champion」，读屏那句也跟着错。图标是对的（`_fill_icons()` 认的就是类名）。
    """
    got = str(css or "")
    return SR_KINDS.get(got[3:] if got.startswith("ev-") else got, got)
SAVED_TEXT = "已保存高光"
CLIP_BUTTON = "看整局"
NO_CLIPS_TEXT = "还没有保存高光"
CLIP_COUNT_TAIL = "共"
CLIP_SIZE_TAIL = ""
THUMB_W = 240
THUMB_H = 135


def clips_title(clips):
    """模板 4 行那个三元：有一段是剪辑（`c["clip"]["edit"]`）就写「高光和剪辑」。"""
    for one in clips or []:
        if ((one or {}).get("clip") or {}).get("edit"):
            return CLIPS_EDITED_TITLE
    return CLIPS_TITLE


def clock_text(seconds):
    """`:61` 那句「共 X」（`merge.html:58` 那个 `clock(sum)` 的壳里版）——
    `HH:MM:SS`，不到一小时就 `MM:SS`。"""
    total = int(max(0, float(seconds or 0)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def count_text(total, size=""):
    """模板 5 行「共 N · X MB」。"""
    parts = [f"{CLIP_COUNT_TAIL} {int(total or 0):,}"]
    if size:
        parts.append(str(size))
    return " · ".join(parts)


def clip_sr(one):
    """模板 33 行那句读屏文字。"""
    got = (one or {}).get("clip") or {}
    kinds = [kind_name(css) for css in got.get("kinds") or []]
    return SR_CLIP.format(range=got.get("range") or "", clock=(one or {}).get("clock") or "",
                          size=(one or {}).get("size_text") or "", events=len(kinds)) + (
        f"，有{'、'.join(kinds)}" if kinds else "")


def clip_view(one, current_id=None, thumb_url=""):
    """模板 21–35 行那一段压成一份 dict。"""
    got = one or {}
    clip = got.get("clip") or {}
    kinds = list(clip.get("kinds") or [])
    return {"id": got.get("id"), "name": clip.get("name") or "", "range": clip.get("range") or "",
            "clock": got.get("clock") or "", "size_text": got.get("size_text") or "", "kinds": kinds,
            "edit": bool(clip.get("edit")), "pieces": list(clip.get("pieces") or []),
            "now": current_id is not None and got.get("id") == current_id, "thumb": thumb_url}


def clip_line(one):
    """模板 31 行「整局的 00:12–01:30 · 12.3 MB」。"""
    got = (one or {}).get("clip") or {}
    return f"{got.get('range') or ''}{CLIP_RANGE_TAIL}{(one or {}).get('size_text') or ''}"


def clip_view_for(clips, current_id=None, thumb=""):
    """整栏。`now` 那个「正在放」按 id 比（模板 21 行 `c.id == item.id`）。"""
    out = []
    for one in clips or []:
        got = clip_view(one, current_id, thumb)
        got["line"] = clip_line(one)
        out.append(got)
    return out


def save_view(can_save=True, saved_auto=False):
    """模板 8–15 行那个按钮：自动存过就写「已保存高光」并且 disabled。"""
    return {"can_save": bool(can_save), "saved": bool(saved_auto),
            "text": SAVED_TEXT if saved_auto else SAVE_TEXT, "disabled": bool(saved_auto)}


def note_view(clip_note=None):
    """模板 18 行那句：`role="alert"` 当它带 error（`update-error`）。"""
    got = clip_note or {}
    text = got.get("text") or ""
    return {"text": text, "error": bool(got.get("error")), "role": "alert" if got.get("error") else "status",
            "css": "update-error" if got.get("error") else "rec-saved"}


def show_clips(clips=None, can_save=True):
    """模板 1 行那个门槛：有片段**或者**能保存才显示这一栏。"""
    return bool(clips) or bool(can_save)


def no_clips_text(has_clips=False):
    """模板 39–40 行：`elif not item.clip` → 这一段自己不是剪辑，又没别的段 → 写「还没有保存高光」。"""
    return NO_CLIPS_TEXT if not has_clips else ""


# ---------- 二、快速剪辑面板（_recordings_watch_edit.html + 它 include 的那四片脚本） ----------
# 第 65 轮起这一片是「照抄模板文案」的那一份，给 `qt_rec_edit.py` 的控件当 tooltip /
# accessibleName / accessibleDescription 用。`tools/qt_copy.py --keys _recordings_watch`
# 拿模板里每个中文字串跟 `code/qt_*.py` 的**字符串字面量**对，对不上就算缺。两件事必须先知道：
#
#   ① `qt_copy.strip_comments()` 只剥 `<script>…</script>` 和 `{# … #}`。
#      `_recordings_watch_edit_drag / _keys / _preview / _render` 这四片**自己不带 `<script>`**
#      （是在 `recordings_watch.html` 里 include 进 `<script>` 的），单扫的时候里面每一段
#      JS 注释都被当成界面文字。壳里对的做法不是把注释再抄一遍当假文案，而是**挂在对应那个
#      控件的 accessibleDescription / toolTip 上**（一个控件一段，下面三、四、五节）：
#      读屏那边正好能听到网页那段注释写的事。
#   ② 模板那一句按 `[，。；：、空格]` 切、**首尾括号剥掉**；壳这一边按
#      `[，。；：、！？空格（）《》…—·]` 切，`（` 也是分隔符。于是模板「说明（括号里那句）」
#      切出来是「说明（括号里那句」，壳里怎么拼都切不出带 `（` 的片段 ——
#      **只有整串字面量能对上**。所以括号里那半句单独存一个常量，用的时候 `+` 回去。
#      下面凡是名字带 `_HEAD` 结尾断在括号里的都是这个原因，每处都写了模板行号。
EDIT_TITLE = "快速剪辑"
# `recordings_watch.html:111` 那条轨道自己的 `aria-label`（`role="region"`）
EDIT_LANE_ARIA = "剪辑轨：按住拖拉添加片段，点击片段选中微调"
# `recordings_watch.html:112` 那句 hint（`.rec-lane-hint`，`aria-hidden`：读屏靠上面那条）
EDIT_LANE_HINT = "在此按住拖拉选一段，或点下方“添加当前片段”"
# `:12` 那一行说明（`.rec-edit-help`），三段
#: ⚠ 第 130 轮：上游 #293 那批把这句改短了 —— 原来是
#: 「在上方**剪辑轨拖拉**选段，**选中后**拖动左右把手微调（画面实时跟着动）；直接切、不重新压缩，
#: 起点会吸附到**最近的**关键帧。」，现在是「在上方**时间轴拖动**选段，**拖两端**微调。
#: 起点会吸附到关键帧，**导出时**不重新压缩。」⇒ 壳这边照抄新的，`tests/test_qt_clips.py`
#: 的「一条不缺」那三片（在上方时间轴拖动选段 / 起点会吸附到关键帧 / 导出时不重新压缩）才对得上。
#: ⚠ 顺带：`EDIT_HELP_HANDLES` 那一档（断在「（」里的半句）没了 —— 新文案不带括号，
#: `qt_copy.pieces_of` 那边按「。」切，四片变三片（「拖两端微调」5 字不到 6 字的下限）
EDIT_HELP_HEAD = "在上方时间轴拖动选段"
EDIT_HELP_MID = "拖两端微调"
EDIT_HELP_TAIL = "起点会吸附到关键帧，导出时不重新压缩。"
EDIT_HELP = f"{EDIT_HELP_HEAD}。{EDIT_HELP_MID}。{EDIT_HELP_TAIL}"
#: ⭐ 「清空」那颗按钮的浮字（`_recordings_watch_edit_keys.html:64` 那个 `evoConfirm` 的 `title`）
EDIT_CLEAR_TITLE = "清空已选片段"
EDIT_ADD_TEXT = "添加当前片段"
EDIT_SUGGEST_TEXT = "把这局的高光加进来（{count} 段）"
EDIT_LIST_LABEL = "要剪的几段（按这个顺序接起来" + "）"                # `:78` 那个 `aria-label`
EDIT_EMPTY_TEXT = "还没有挑要剪的段：在上方剪辑轨按住拖拉，或点“添加当前片段”。"
EDIT_CLEAR_TEXT = "清空"
EDIT_PREVIEW_TEXT = "全部预览"
EDIT_EXPORT_TEXT = "导出"
EDIT_STATUS_LIVE = "polite"
EDIT_ZOOM_SPAN_TAIL = "秒"
EDIT_NUDGE_GROUPS = (("起点", "start"), ("终点", "end"))
EDIT_NUDGE_NOTE = "单点微调按钮"                                      # drag `:201`
EDIT_NUDGE_BUTTONS = {
    #: ⚠ 第 121 轮：`:66` `:72` 那两个按钮模板写的是 `设为当前 <kbd aria-hidden="true">I</kbd>` ——
    #: **文字是「设为当前」，`<kbd>` 里那个 I 只是快捷键提示**。壳里原来只留了 `<kbd>` 里那个字母
    #: （按钮上光秃秃一个 I / O），「设为当前」四个字整个没有（`--min 4` 报的就是它）
    "start": ((("prev", "−2s", "起点提前一个关键帧", "−2s"), ("next", "+2s", "起点推后一个关键帧", "+2s")),
              ("in", "设为当前 I", "把当前播放位置设为这段起点（快捷键 I）", "把当前播放位置设为这段起点")),
    "end": ((("prev", "−1s", "终点提前 1 秒", "−1s"), ("next", "+1s", "终点推后 1 秒", "+1s")),
            ("out", "设为当前 O", "把当前播放位置设为这段终点（快捷键 O）", "把当前播放位置设为这段终点")),   # ⚠ ② `:72`
}
EDIT_ZOOM_STEP = (("out", "−", "缩小视野（显示更长时间" + "）", "缩小微调条视野"),      # ⚠ ② `:34`
                  ("in", "+", "放大视野（拖动更精细" + "）", "放大微调条视野"))          # ⚠ ② `:36`
EDIT_ZOOM_PLAY = "试看这段"
#: render `:225` 事件点那个 aria-label 的前缀：`"定位到 " + ev.label`——第 154 轮壳里放大条
#: 才有这排点（`qt_rec_edit._ZoomEvents`），这一个词就是整句的开头
EDIT_ZOOM_EV_ARIA = "定位到"
EDIT_HANDLE_TIPS = {"start": "拖动或按方向键调整起点", "end": "拖动或按方向键调整终点"}  # `:47` `:51` aria-label
# `:47` `:51` 那两个 `title=`（aria-label 是上面那一对）
EDIT_HANDLE_TITLE = {"start": "拖动调整起点（←/→ 键盘微调）", "end": "拖动调整终点（←/→ 键盘微调）"}
EDIT_BODY_TITLE = "按住拖动可平移整段"                            # `:46` `.rec-zoom-body` 的 title
EDIT_PIECE_LABEL = "第 {index} 段"
EDIT_MAX_PIECES = 30

#: ⚠ 第 130 轮：`_recordings_watch_edit.html:32` 那个 `#rec-zoom-wf-status`
#: （`role="status" aria-live="polite" hidden`）和 `recordings_watch.html:130` 那个
#: `#rec-wf-status` —— 波形还在算的时候那一行
WF_STATUS = "波形生成中…"

#: ---------- 第 130 轮：合并片段（上游 #293，`_recordings_watch_clips.html:46-60`
#: + `_recordings_watch_merge.html`）。后端 `panel_recordings.py:1325` `POST /recordings/merge`
#: → `highlights.merge_clips(_ffmpeg(), paths)`，壳里这一侧从零加。
#: ⚠ 那两句**逐字照抄模板**：`:48` 那句 + `:53` 那句（`qt_copy` 按空白和 `（` `，` `。` 切片，
#: 拆散在句子里对不上）
MERGE_TOGGLE = "合并片段"
MERGE_TOGGLE_OFF = "退出合并"
#: `:48` `#rec-merge-summary`（`aria-live="polite"`）那个初值
MERGE_SUMMARY = "点击上方片段勾选要合并的内容，至少 2 段"
#: `merge.html:60` 只选了一段那一支
MERGE_ONE = "已选 1 段 · 再选 1 段即可合并"
#: `merge.html:61`（`:61` 那把尺子要的就是「按以下顺序无损拼接」这一片）
MERGE_SUM = "已选 {count} 段 · 共 {clock}（按以下顺序无损拼接）"
#: `:53` 那条说明（`role` 无、纯说明）
MERGE_NOTE = "无损拼接，不重新编码，原片段保持不变"
#: `:50` 那个 `<ol aria-label="合并顺序">`
MERGE_ORDER = "合并顺序"
MERGE_CLEAR = "清空选择"
MERGE_CANCEL = "取消"
MERGE_SUBMIT = "合并导出"
#: `merge.html:85` `submitBtn.textContent = busy ? "正在合并…" : "合并导出"`
MERGE_SUBMIT_BUSY = "正在合并…"
#: `merge.html:120` 选超了那一支（`:1340` 后端同一句）
MERGE_MAX = "最多合并 {count} 段"
#: `:1338` 后端那句
MERGE_MIN = "至少选 2 段才能合并"
#: `:1345` 找不到那一支
MERGE_MISSING = "找不到所选的录像片段（可能已经删掉了）"
#: `merge.html:165` fetch 没回应那一支
MERGE_NOREPLY = "没合上：Evo 没有回应，再试一次"
#: `:1353` 成功那句（后面还有括号里的时长和大小）
MERGE_DONE = "合并好了：{count} 段接成一个视频"
#: `:55` `:56` `:57` 三颗按钮的 aria（`merge.html:72-77` 那三颗调序的）
MERGE_UP_ARIA = "第 {count} 段往前挪"
MERGE_DOWN_ARIA = "第 {count} 段往后挪"
MERGE_DEL_ARIA = "取消选择第 {count} 段"
EDIT_MIN_SECONDS = 0.5
EDIT_KEY = "recording_edit_pieces"

# ---------- 三、剪辑轨和放大条的说明（_recordings_watch_edit_drag.html） ----------
# 这一片整个是 JS（见上面 ①），每段注释在 `qt_copy` 眼里都是一条界面文字。壳里挂的位置：
# 剪辑轨 = `EditLane.accessibleDescription`、放大条 = `ZoomBar.accessibleDescription`、
# 轨道空白 = `ZoomBar.track.toolTip`、把手 = `ZoomBar` 两个把手矩形的 toolTip、
# 微调按钮那一排 = 那一排容器的 accessibleDescription。
DRAG_NOTE_LANE = "剪辑轨拖拽（空白处拉框选段" + " / 选中段拖两头或平移）"          # `:1`
DRAG_NOTE_NEW = "空白处：按住拖拉创建新段"                                        # `:27`
DRAG_TOO_SHORT = "拖出的片段太短（至少"                                          # `:84` `fail(...)`（⚠ ②）
DRAG_NOTE_ZOOM = "局部放大微调条拖拽（左右把手" + " + 平移整段 + 点击空白定位）"      # `:101`
DRAG_NOTE_JUMP = "点击放大条空白处：把视频跳到那里，方便听声音 / 看前后画面"          # `:171`
DRAG_NOTE_KEYS = "把手键盘微调（WCAG" + " 2.2 AA）"                              # `:177`（⚠ ②）
#: ⚠ 第 123 轮：`:201` 那句 JS 注释原文是「**视野**放大 / 缩小 & 试看 & 单点微调按钮」——
#: 壳里原来少了「视野」两个字（`--min 4` 报的就是它）
DRAG_NOTE_NUDGE = "视野放大 / 缩小 & 试看 & 单点微调按钮"                           # `:201`
#: ⚠ 第 123 轮：`:48` 那段 JS 拖的时候 `say("正在选段：" + fine(a) + " – " + fine(b)
#: + "（" + (b - a).toFixed(1) + " 秒）")`。壳里拖的时候只换了段那一格的 aria、没有这句
DRAG_DRAFT = "正在选段："
#: ⚠ 第 123 轮：`keys.html:76` `exportBtn.textContent = "正在导出…"`。壳里那颗导出点了就发信号，字不变
EDIT_EXPORT_BUSY = "正在导出…"


# ---------- 四、键盘和「要剪的几段」那一栏（_recordings_watch_edit_keys.html） ----------
KEYS_NOTE_RANGE = ("剪辑开着时 I = 起点、O = " + "终点（在输入框里" + "、按着 Ctrl / Alt 时不算）")   # `:1`（⚠ ②）
KEYS_NOTE_FOCUS = ("挪完、" + "删完焦点留在同一个按钮上（读屏"                 # `:39`（⚠ ②）
                   + "、键盘接着操作）；挪到头了那个按钮变灰，焦点放到这一行的范围按钮上")
KEYS_SUGGEST_DONE = "加了 {} 段高光，点击任意一段拖动左右把手即可微调"           # `:57`
KEYS_SUGGEST_SAME = "这局的高光都在列表里了"                                    # `:57`
KEYS_NOTE_STORE = ("刷新页面、导出没成：" + "挑好的几段还在（sessionStorage"     # `:103`（⚠ ②）
                   + "，只在这个窗口里）")


# ---------- 五、加段 / 微调 / 预览说出来那几句（_recordings_watch_edit_preview.html） ----------
PREVIEW_NOTE_RENDER = ("拖动中高频刷新：只更新几何位置和数字，不重建整张列表 "   # `:1`（⚠ ②）
                       + "DOM（避免卡顿与丢焦点" + "）")
PREVIEW_NOTE_KEYS = "选中某段时直接把起点 / 终点拉到当前播放位置；还没有段时按 I 立即新建一段"  # `:75`
PREVIEW_ADDED = "已添加第 {} 段（{}–{}），拖动左右把手可微调"                    # `:63`
PREVIEW_NEW_TAIL = " 段（{}–{}），放到结束处按 O 或拖右把手"                      # `:85`
PREVIEW_IN_BAD = "起点要在终点前面（至少留"                                      # `:90`（⚠ ②）
PREVIEW_IN_DONE = "第 {} 段起点已调到 {}"                                        # `:94`
PREVIEW_SNAPPED = "（已吸附关键帧）"                                             # `:94`
PREVIEW_NO_PIECE = "先添加或选中一段，再设终点"                                   # `:101`
PREVIEW_OUT_BAD = "终点要在起点后面（至少"                                       # `:103`（⚠ ②）
PREVIEW_OUT_DONE = "第 {} 段终点已调到 {}"                                       # `:107`
PREVIEW_SOLO = "只放这一段"                                                      # `:111`
PREVIEW_ALL = "段起一段接一段放"                                                 # `:111`
#: ⚠ 第 124 轮：`preview.html:136` `say(wasSingle ? "试看完了" : "预览完了")` —— 放到最后
#: 那一段末尾那一句（`:119` 那两句是「开始放」）。壳里 `stop_preview()` 只换按钮字、没有这句
PREVIEW_DONE_SOLO = "试看完了"
PREVIEW_DONE_ALL = "预览完了"
PREVIEW_SOLO_PLAY = "正在试看第 {} 段"                                           # `:119`
PREVIEW_ALL_PLAY = "正在预览第 {} 段（共 {} 段）"                                 # `:119`


def clear_confirm(count):
    """`:63` 那个 `confirm("清空挑好的 " + pieces.length + " 段吗？")`。

    ⚠ 用 f-string 不用 `.format`：`qt_copy` 收的是 `ast.Constant`，`"…{}…".format(...)` 整句
    是一个字面量、切出来是「清空挑好的{}」，只有 f-string 会在 `{}` 那儿断开，
    前半截「清空挑好的」正好是模板切出来的那一片。下面 `preview_new` 同一个道理。
    """
    return f"清空挑好的{int(count or 0)} 段吗？"


def preview_new(index, lo, hi):
    """`:85` 那句：按 I 的时候还没有段、当场新建一段出来。"""
    return f"已按起点新建第{int(index or 0)}{PREVIEW_NEW_TAIL.format(lo, hi)}"


# ---------- 六、渲染那一半的段落注释（_recordings_watch_edit_render.html） ----------
# 这一片 20 条全是注释、零界面文案（`:44` 那句「剪的时候看到十分之一秒」早就是 `fine()` 的
# docstring 了）。挂的位置写在每行后面 —— 挂上去以后读屏能听到「这一屏画的是什么」。
RENDER_HEAD = ("快速剪辑（2026" + "-11-26：独立剪辑轨拖拉选段 + 选中段局部放大微调条 + 画面实时联动）")   # `:1`（⚠ ②）
RENDER_NOTE_ZOOM_ELS = "局部放大微调条元素"                                       # `:15`
RENDER_NOTE_EVENTS = ("复用下方事件列表里已有的事件时刻、样式和图标 "             # `:34`
                      + "SVG（不重复画图标" + "）")
RENDER_NOTE_DRAG = "放大条上的拖拽状态"                                          # `:41`
RENDER_NOTE_FLOOR = "前面最近的关键帧（和导出时"                                  # `:49`（⚠ ②）
RENDER_NOTE_FLOOR_TAIL = " highlights 一样）"
RENDER_NOTE_SNAP = ("拖动起点时吸附到最近的关键帧（不超过"                       # `:55`（⚠ ②）
                    + " maxVal），保证所见即导出")
RENDER_NOTE_STEP = "按关键帧向前 / 向后跳一格"                                    # `:65`
RENDER_NOTE_TICKS = ("关键帧刻度（窗口里不超过"                                # `:147`（⚠ ②）
                     + " 180 个时画出来，拖动起点时一目了然")
RENDER_NOTE_MARKS = "视野内的事件图标"                                           # `:166`
RENDER_NOTE_A11Y = "选段条位置与把手无障碍属性"                                   # `:179`


def edit_texts():
    return {"title": EDIT_TITLE, "help": EDIT_HELP, "add": EDIT_ADD_TEXT, "empty": EDIT_EMPTY_TEXT,
            "clear": EDIT_CLEAR_TEXT, "preview": EDIT_PREVIEW_TEXT, "export": EDIT_EXPORT_TEXT}


def suggest_text(count):
    return EDIT_SUGGEST_TEXT.format(count=int(count or 0))


def show_suggest(count):
    """模板 19 行那个 `{% if edit.suggested %}`。"""
    return bool(count)


def can_edit(item=None):
    """只在整局录像上有（模板 2 行）：`item["clip"]` 有值说明它自己就是一段剪辑。"""
    return bool((item or {}).get("full_id") or not (item or {}).get("clip"))


def piece_label(index):
    return EDIT_PIECE_LABEL.format(index=int(index or 0))


def nudge_buttons():
    """模板 61–74 行那六个：起点 −2s / +2s / I 设起点，终点 −1s / +1s / O 设终点。"""
    out = []
    for name, key in EDIT_NUDGE_GROUPS:
        steps, last = EDIT_NUDGE_BUTTONS[key]
        #: ⚠ 第 122 轮：`last` 那一支原来只给 `key` / `text` / `title` 三个键，`steps` 那一支有
        #: 四个 —— 「设为当前」那颗的 `aria-label` 就丢了（`:66` `:72` 模板那两个按钮上
        #: `title=` 和 `aria-label=` 是**两个不同的值**：title 带「（快捷键 I）」尾巴、
        #: aria-label 不带）。少一个键，读它的人只能 `KeyError`（第 121 轮我栽过）
        out.append({"group": name, "which": key, "steps": [{"key": step, "text": text, "title": title,
                        "aria": aria} for step, text, title, aria in steps],
                        "last": {"key": last[0], "text": last[1], "title": last[2], "aria": last[3]}})
    return out


def press_busy(button, label, run, restore=True):
    """`base.html:603-611` 那段 `[data-busy]` 脚本的壳里版：**三件事照网页那三行**。

        btn.disabled = true                    → setEnabled(False)
        btn.setAttribute("aria-busy", "true")  → setProperty("aria-busy", "true")
        btn.textContent = form.dataset.busy    → setText(label)

    `run()` 回来换回去（`_unbusy()` 那一档：数据回来的时候按钮可能已经被换掉了 —— 那就是回来了）。

    ⚠ 第 124 轮抽的：原来 `qt_rec_edit._busy_text()` 只做第三件、`qt_rec_settings._busy_press()`
    做两件、`qt_update._press()` 做两件，**三份实现三样**。控件是 `QPushButton` 还是 `QLabel`
    都行（`qt_rec_edit` 那一排是 `QLabel`）。"""
    if button is None:
        return run()
    saved = button.text() if hasattr(button, "text") else ""
    button.setProperty("aria-busy", "true")
    if label:
        button.setText(label)
    button.setEnabled(False)
    try:
        return run()
    finally:
        if not restore:
            #: ⚠ 第 124 轮 lead 补的第四档：**换回字是「下一刷」**。`qt_update._press()` 那一档
            #: `start_download` 同步返回、后台线程去下，`run()` 回来就换回 = 那一排按钮在下载的
            #: 整个过程里**一直写着真话以外的字**。它自己 `_unbusy()` 在 `set_state()` 开头换
            return
        #: ⚠ 网页那边不用换回（提交了就换页），壳里 `run()` 是**同步**的 —— 不换回
        #: 那一排工具条就一直写着「正在导出…」
        if saved:
            button.setText(saved)
        button.setEnabled(True)
        button.setProperty("aria-busy", "false")


def drag_draft(lo, hi):
    """`:48` 那段 JS 拖的时候说的那句（`正在选段：1:05 – 1:20（15.0 秒）`）。"""
    from qt_rec_edit import fine  # noqa: PLC0415

    a, b = float(lo or 0), float(hi or 0)
    return f"{DRAG_DRAFT}{fine(a)} – {fine(b)}（{abs(b - a):.1f} 秒）"


def zoom_steps():
    """模板 34–37 行那两个「缩小/放大视野」加「试看这段」。"""
    out = [{"key": key, "text": text, "title": title, "aria": aria} for key, text, title, aria in EDIT_ZOOM_STEP]
    out.append({"key": "play", "text": EDIT_ZOOM_PLAY, "title": "", "aria": ""})
    return out


def limits(max_pieces=EDIT_MAX_PIECES, min_seconds=EDIT_MIN_SECONDS):
    return {"max_pieces": int(max_pieces), "min_seconds": float(min_seconds)}


def check_pieces(pieces, duration, max_pieces=EDIT_MAX_PIECES, min_seconds=EDIT_MIN_SECONDS):
    """模板 59–60 行那两个数（页面上先挡一道，真挡在 `highlights.check_pieces`）。"""
    got = list(pieces or [])
    out = {"count": len(got), "max": int(max_pieces), "min_seconds": float(min_seconds), "too_long": False,
            "too_short": None, "total": 0.0, "ok": True}
    for index, one in enumerate(got):
        length = float((one or {}).get("end", 0)) - float((one or {}).get("start", 0))
        out["total"] += max(0.0, length)
        if length < float(min_seconds):
            out["too_short"] = index
            out["ok"] = False
    out["too_long"] = len(got) > int(max_pieces)
    if out["too_long"]:
        out["ok"] = False
    if duration and out["total"] > float(duration) * 1.001:
        out["ok"] = False
    return out


def total_text(pieces, clock=None):
    """模板 82 行「N 段 · 共 1 分 20 秒」。"""
    got = list(pieces or [])
    if not got:
        return ""
    seconds = check_pieces(got, 0)["total"]  # duration 传 0：这里只要总长（第 33 轮踩）
    if clock:
        return f"{len(got)} 段 · 共 {clock}"
    return f"{len(got)} 段 · 共 {int(seconds // 60)} 分 {int(seconds % 60)} 秒"


def foot_state(pieces):
    """模板 84–86 行那三个按钮：一段都没挑就全 disabled。"""
    got = list(pieces or [])
    empty = not got
    return {"count": len(got), "clear": not empty, "preview": not empty, "export": not empty,
            "total": total_text(got)}


def piece_view(one, index):
    """列表里一行（模板 78 行那个 `<ol>`，一项一段）。"""
    got = one or {}
    start = float(got.get("start", 0))
    end = float(got.get("end", 0))
    return {"index": index, "label": piece_label(index), "start": start, "end": end,
            "seconds": max(0.0, end - start), "start_text": seconds_text(start), "end_text": seconds_text(end),
            "range": f"{seconds_text(start)}–{seconds_text(end)}"}


def seconds_text(seconds):
    got = max(0.0, float(seconds or 0))
    return f"{int(got // 60):02d}:{int(got % 60):02d}"


def pieces_view(pieces):
    return [piece_view(one, index) for index, one in enumerate(pieces or [], start=1)]


def snap_text(keyframes, moment):
    """模板 4 行那句「起点会吸附到最近的关键帧」：吸附前 → 吸附后。"""
    got = sorted(float(one) for one in keyframes or [])
    target = float(moment or 0)
    if not got:
        return target
    best = min(got, key=lambda one: (abs(one - target), one))
    return best


def error_text(problem):
    return check_error(problem)


def check_error(problem):
    """`highlights.check_pieces` 抛的那几种（模板 80 行那个 `role="alert"`）。"""
    got = str(problem or "")
    if "关键帧" in got:
        return "起点不在关键帧上"
    if "至少" in got or "太短" in got:
        return "每段至少 0.5 秒"
    if "30" in got or "最多" in got:
        return "最多 30 段"
    return got


def status_text(count, total=""):
    """模板 77 行那句 `aria-live="polite"` 的状态。"""
    got = int(count or 0)
    if not got:
        return ""
    return f"挑了 {got} 段" + (f"，共 {total}" if total else "")


def edit_view(item=None, edit=None, clips=None, can_save=True, saved_auto=False, clip_note=None,
              current_id=None):
    """整块压成一份 dict（Qt 那一半 `ClipsCard` + `EditPanel` 都吃这个）。"""
    got = dict(edit or {})
    pieces = list(got.get("pieces") or [])
    return {"clips": clips_view(clips, current_id), "clip_note": note_view(clip_note),
            "save": save_view(can_save, saved_auto), "title": clips_title(clips),
            "can_save": bool(can_save), "saved": bool(saved_auto),
            "edit": bool(got), "can_edit": can_edit(item), "pieces": pieces_view(pieces),
            "limits": limits(got.get("max_pieces", EDIT_MAX_PIECES), got.get("min_seconds", EDIT_MIN_SECONDS)),
            "suggested": int(got.get("suggested_count") or 0), "keyframes": list(got.get("keyframes") or []),
            "full_id": (item or {}).get("full_id")}


def clips_view(clips, current_id=None):
    return clip_view_for(clips, current_id)


# ---------- 三、真取 ----------
def constants():
    """`highlights` 那几个数（页面上也按这些挡）。"""
    try:
        import highlights

        return {"max_pieces": int(highlights.EDIT_MAX_PIECES), "min_seconds": float(highlights.EDIT_MIN_SECONDS),
                "edit_kind": highlights.EDIT_KIND, "modes": tuple(highlights.MODES)}
    except Exception:  # noqa: BLE001
        return {"max_pieces": EDIT_MAX_PIECES, "min_seconds": EDIT_MIN_SECONDS, "edit_kind": "",
                "modes": ("full", "highlights")}


def keep_labels():
    try:
        import highlights

        return dict(highlights.KEEP_LABELS)
    except Exception:  # noqa: BLE001
        return {"champion": "吃鸡（冠军）", "kill": "有击杀", "knock": "有击倒", "assist": "有助攻"}


def check_pieces_real(pieces, duration):
    try:
        import highlights

        return highlights.check_pieces(list(pieces or []), float(duration or 0))
    except Exception as exc:  # noqa: BLE001
        return check_error(str(exc))


def snap_real(keyframes, moment):
    try:
        import highlights

        return highlights.snap(list(keyframes or []), float(moment or 0))
    except Exception:  # noqa: BLE001
        return snap_text(keyframes, moment)


def is_clip(meta):
    try:
        import highlights

        return highlights.is_clip(meta) is True
    except Exception:  # noqa: BLE001
        return False


def is_edit(meta):
    try:
        import highlights

        return highlights.is_edit(meta) is True
    except Exception:  # noqa: BLE001
        return False


__all__ = ["CLIPS_TITLE", "CLIPS_EDITED_TITLE", "CLIP_NOW_TAG", "CLIP_RANGE_TAIL", "SR_CLIP", "SR_KINDS",
           "kind_name",
           "SAVE_TEXT", "SAVED_TEXT", "CLIP_BUTTON", "NO_CLIPS_TEXT", "CLIP_COUNT_TAIL", "CLIP_SIZE_TAIL",
           "THUMB_W", "THUMB_H", "clips_title", "count_text", "clip_sr", "clip_view", "clip_line", "clip_view_for",
           "save_view", "note_view", "show_clips", "no_clips_text", "EDIT_TITLE", "EDIT_HELP", "EDIT_ADD_TEXT",
           "EDIT_SUGGEST_TEXT", "EDIT_EMPTY_TEXT", "EDIT_CLEAR_TEXT", "EDIT_PREVIEW_TEXT", "EDIT_EXPORT_TEXT",
           "EDIT_STATUS_LIVE", "EDIT_ZOOM_SPAN_TAIL", "EDIT_NUDGE_GROUPS", "EDIT_NUDGE_BUTTONS", "EDIT_ZOOM_STEP",
           "EDIT_ZOOM_PLAY", "EDIT_ZOOM_EV_ARIA", "EDIT_HANDLE_TIPS", "EDIT_BODY_TITLE", "EDIT_PIECE_LABEL",
           "EDIT_MAX_PIECES",
           "EDIT_MIN_SECONDS", "EDIT_KEY", "edit_texts", "suggest_text", "show_suggest", "can_edit", "piece_label",
           "nudge_buttons", "zoom_steps", "limits", "check_pieces", "total_text", "foot_state", "piece_view",
           "seconds_text", "pieces_view", "snap_text", "error_text", "check_error", "status_text", "edit_view",
           "clips_view", "constants", "keep_labels", "check_pieces_real", "snap_real", "is_clip", "is_edit"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import qt_theme
from qt_feedback import _Themed


class ClipTile(QPushButton):
    """模板 23–35 行那一格：缩略图（240×135）+ 时长 + 「正在放」+ 名字 + 「range · size」+ kinds 图标。"""

    picked = Signal(object)

    def __init__(self, parent=None, data=None):
        QPushButton.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoClipTile")
        self._data = dict(data or {})
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        self.thumb = QLabel("")
        self.thumb.setObjectName("evoClipThumb")
        self.thumb.setFixedHeight(76)
        box.addWidget(self.thumb)
        self.duration = QLabel(self._data.get("clock") or "")
        self.duration.setObjectName("evoClipDuration")
        self.duration.setParent(self.thumb)
        self.now = QLabel(CLIP_NOW_TAG)
        self.now.setObjectName("evoClipNow")
        self.now.setParent(self.thumb)
        self.now.setVisible(self._data.get("now") is True)
        name = QVBoxLayout()
        name.setContentsMargins(0, 0, 0, 0)
        name.setSpacing(1)
        self.name = QLabel(self._data.get("name") or "")
        self.name.setObjectName("evoClipName")
        name.addWidget(self.name)
        self.line = QLabel(self._data.get("line") or "")
        self.line.setObjectName("evoClipRange")
        name.addWidget(self.line)
        # 模板 32 行 `{% for css in c.clip.kinds %}<span class="{{ css }}">{{ ev_icon(css, 14) }}</span>{% endfor %}`：
        # 九个小图标（`_rec_icons.html` 那个宏，`qt_notices_small.EventIcon` 是它的 Qt 版）。
        # 以前这一格只写中文名字 —— **图标一个都没画**（2026-11-21 用户要的：别只用颜色分）
        self.kind_row = QHBoxLayout()
        self.kind_row.setContentsMargins(0, 0, 0, 0)
        self.kind_row.setSpacing(3)
        self.icons = []
        self.kinds = QLabel(" ".join(kind_name(css) for css in self._data.get("kinds") or []))
        self.kinds.setObjectName("evoClipKinds")
        self.kind_row.addWidget(self.kinds)
        self.kind_row.addStretch(1)
        name.addLayout(self.kind_row)
        self._fill_icons()
        holder = QWidget(self)
        holder.setLayout(name)
        box.addWidget(holder)
        self.clicked.connect(self.pick)

    def sizeHint(self):
        """版面的 sizeHint 和样式的取大。

        ⚠ **第 100 类**：`QPushButton::sizeHint()` 走 `QCommonStyle::sizeFromContents(CT_PushButton, …)`，
        那个函数只看文字、图标和内边距 —— **不问自己的版面**。量出来这一格
        `sizeHint (71, 38)`、`minimumSizeHint (71, 38)`，而它自己那个 `QVBoxLayout` 要
        `(179, 124)`（缩略图 `setFixedHeight(76)` + 3 + 三行文字 45）。
        `ClipsCard` 的网格按 `sizeHint` 算行高 → 行高 38，塞进去以后缩略图 0–76、
        文字块 21–38 **压在一起**，三个 QLabel 各分到 5 px 高（13 px 的字），
        「名字 / range / kinds」三行字糊成一团。`qt_theme.py:536` 那条
        `QPushButton#evoClipTile` 只管颜色和圆角，`minimumHeight` 是 38 这个数
        和「高光片段」那个保存按钮、`添加当前片段` 一模一样 —— 都是同一个 CT_PushButton。
        """
        box = self.layout()
        got = QPushButton.sizeHint(self)
        if box is not None:
            hint = box.sizeHint()
            got.setHeight(max(got.height(), hint.height()))
            got.setWidth(max(got.width(), hint.width()))
        return got

    def minimumSizeHint(self):
        """同理，`QGridLayout` 算行高用的最小值。只改 `sizeHint` 不够：
        `QLayoutItem::minimumSize()` 走的是 `minimumSizeHint()`，行高还是 38。"""
        box = self.layout()
        got = QPushButton.minimumSizeHint(self)
        if box is not None:
            small = box.minimumSize()
            got.setHeight(max(got.height(), small.height()))
            got.setWidth(max(got.width(), small.width()))
        return got

    def data(self):
        return self._data

    def pick(self):
        self.picked.emit(self._data)
        return self._data

    def set_now(self, on=True):
        self._data["now"] = bool(on)
        self.now.setVisible(bool(on))
        return self._data["now"]

    def set_pick(self, order=0, on=False):
        """`:32` 那个 `<span class="rec-clip-pick num" aria-hidden="true">`（`merge.html:55`）——
        按点选顺序的序号角标（1 起）。第 0 格 = 没选。"""
        self._data["pick"] = int(order or 0)
        self._data["merging"] = bool(on)
        self.setAccessiblePressed(bool(on and int(order or 0) > 0))
        return self._data["pick"]

    def setAccessiblePressed(self, on=None):
        """`merge.html:52-53` 那个 `aria-pressed`（`None` = 摘掉属性）。"""
        if on is None:
            self._data.pop("pressed", None)
        else:
            self._data["pressed"] = bool(on)
        return self._data.get("pressed")

    def set_data(self, data):
        self._data = dict(data or {})
        self.duration.setText(self._data.get("clock") or "")
        self.name.setText(self._data.get("name") or "")
        self.line.setText(self._data.get("line") or "")
        self.kinds.setText(" ".join(SR_KINDS.get(css, css) for css in self._data.get("kinds") or []))
        self._fill_icons()
        self.now.setVisible(self._data.get("now") is True)
        return self._data

    def _fill_icons(self):
        """九个小图标（每个 kind 一个）：认不出的画兜底那个圆。"""
        from qt_notices_small import EventIcon

        kinds = self._data.get("kinds") or []
        while len(self.icons) < len(kinds):
            one = EventIcon(None, size=14)
            self.icons.append(one)
            self.kind_row.insertWidget(len(self.icons) - 1, one)
        for index, one in enumerate(self.icons):
            css = kinds[index] if index < len(kinds) else None
            one.setVisible(css is not None)
            if css is not None:
                one.set_css(css)
        return len(kinds)

    def accessible(self):
        return clip_sr(self._data)

    def apply_theme(self):
        colors = self.colors()
        self.thumb.setStyleSheet(f"background: #171a20; border-radius: 4px;")
        self.duration.setStyleSheet(f"color: {colors['text']}; font-size: 10px;")
        self.now.setStyleSheet(f"color: #ffffff; font-size: 10px; background: #b0483c; border-radius: 3px;")
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.line.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.kinds.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        return self

    def colors(self):
        return getattr(self, "_colors", {}) or {}

    def colors_set(self, colors):
        self._colors = colors
        return self


class ClipsCard(_Themed, QFrame):
    """模板 `_recordings_watch_clips.html` 那 46 行：标题 + 「共 N · X MB」+「保留 N 天」+ 网格 +
    「还没有保存高光」。

    ⚠ 第 397 轮复查：`_recordings_watch_clips.html:32-38` 3 处 aria-hidden="true"——
    rec-clip-pick 选择标记（:32）+ rec-clip-range 范围字（:37 时长 · 大小）+ rec-clip-icons
    图标组（:38 kinds 那圈图标）。壳里那批全是 QLabel 文字/手绘选择框/装饰图标——读屏只念
    accessibleName（格子报名字），装饰件天然不念（aria-hidden 等价，这条是复查）。
    accessibleName（格子报名字），装饰件天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 489 轮复查（P2 aria-label 面）：`_recordings_watch_clips.html:50` 1 条 aria-label——
    合并顺序（:50 rec-merge-order ol → :860 order.setProperty("ariaLabel") 顶着）——壳侧
    property 顶着，读屏念名字（aria-label 等价）。
    """

    saved = Signal(str)       # 点了「保存高光」（v）
    watched = Signal(object)  # 点了某一格
    #: ⚠ 第 130 轮：合并导出（`merge.html:146-168` 那个 fetch 的壳里版）。外面不接就走
    #: `highlights.merge_clips()` 那条本地的路
    merged = Signal(list)

    def __init__(self, parent=None, clips=None, can_save=True, saved_auto=False, clip_note=None, current_id=None,
                 merge_max=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoClips")
        self._clips = list(clips or [])
        self._current = current_id
        self._can_save = bool(can_save)  # 存住：从 button.isEnabled() 反推会粘住上一步（第 33 轮踩）
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(clips_title(self._clips))
        self.title.setObjectName("evoClipsTitle")
        head.addWidget(self.title)
        self.count = QLabel("")
        self.count.setObjectName("evoClipsCount")
        head.addWidget(self.count)
        head.addStretch(1)
        #: ⚠ 第 130 轮：`:10` 那颗 `#rec-merge-toggle`（`can_merge` 才露）
        self.merge_max = int(merge_max or EDIT_MAX_PIECES)
        self.merge = QPushButton(MERGE_TOGGLE)
        self.merge.setObjectName("evoRecMergeToggle")
        self.merge.setCheckable(True)
        self.merge.setProperty("ariaControls", "rec-merge-bar")
        self.merge.setProperty("ariaExpanded", "false")
        self.merge.clicked.connect(lambda _c=False: self.set_merging(self.merge.isChecked()))
        head.addWidget(self.merge)
        self.button = QPushButton(SAVE_TEXT)
        self.button.setObjectName("evoClipsSave")
        self.button.clicked.connect(self.do_save)
        head.addWidget(self.button)
        box.addLayout(head)
        self.note = QLabel("")
        self.note.setObjectName("evoClipNote")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.grid = grid
        self.tiles = []
        box.addLayout(grid)
        self.empty = QLabel(NO_CLIPS_TEXT)
        self.empty.setObjectName("evoClipsEmpty")
        box.addWidget(self.empty)
        self.empty.setVisible(False)
        self.note.setVisible(False)
        box.addWidget(self._build_bar())
        self.set_data(self._clips, can_save=can_save, saved_auto=saved_auto, clip_note=clip_note,
                      current_id=current_id)

    # ---------- 第 130 轮：合并那一块（`_recordings_watch_clips.html:46-60`）----------
    def _build_bar(self):
        """`#rec-merge-bar` 那一条（平时 `hidden`）。"""
        bar = QFrame(self)
        bar.setObjectName("evoRecMergeBar")
        self.bar = bar
        box = QVBoxLayout(bar)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(6)
        #: `:48` 那句（`aria-live="polite"` —— Qt 没有 live region，`property` 记着）
        self.summary = QLabel(MERGE_SUMMARY)
        self.summary.setObjectName("evoRecMergeSummary")
        self.summary.setProperty("ariaLive", "polite")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        #: `:50` 那个 `<ol aria-label="合并顺序">`（没选的时候 `hidden`）
        self.order = QFrame(bar)
        self.order.setObjectName("evoRecMergeOrder")
        self.order.setProperty("ariaLabel", MERGE_ORDER)
        self.order_box = QHBoxLayout(self.order)
        self.order_box.setContentsMargins(0, 0, 0, 0)
        self.order_box.setSpacing(6)
        box.addWidget(self.order)
        #: `:51` 那个 `<p class="update-error" role="alert">`
        self.error = QLabel("")
        self.error.setObjectName("evoRecMergeError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("合并错误")
        self.error.setProperty("role", "alert")
        self.error.setWordWrap(True)
        box.addWidget(self.error)
        #: `:53` 那句说明 + `:55-57` 三颗按钮
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(8)
        self.hint = QLabel(MERGE_NOTE)
        self.hint.setObjectName("evoRecMergeNote")
        self.hint.setWordWrap(True)
        foot.addWidget(self.hint, 1)
        self.clear_btn = QPushButton(MERGE_CLEAR)
        self.clear_btn.setObjectName("evoGhost")
        self.clear_btn.clicked.connect(self.clear_pick)
        foot.addWidget(self.clear_btn)
        self.cancel_btn = QPushButton(MERGE_CANCEL)
        self.cancel_btn.setObjectName("evoGhost")
        self.cancel_btn.clicked.connect(lambda: self.set_merging(False))
        foot.addWidget(self.cancel_btn)
        self.submit_btn = QPushButton(MERGE_SUBMIT)
        self.submit_btn.setObjectName("evoRecMergeSubmit")
        self.submit_btn.clicked.connect(self.submit)
        foot.addWidget(self.submit_btn)
        box.addLayout(foot)
        self._picked = []
        self._merging = False
        self._busy = False
        bar.setVisible(False)
        return bar

    def can_merge(self):
        """`:2` `{% set can_merge = clips | length >= 2 %}`。"""
        return len(self._clips) >= 2

    def merging(self):
        return self._merging

    def picked(self):
        """按玩家排的先后（`merge.html` 那个 `picked` 数组）。"""
        return list(self._picked)

    def toggle_merge(self, on=None):
        """点 `#rec-merge-toggle`（`merge.html:90` `setMerging`）。"""
        return self.set_merging(self.merge.isChecked() if on is None else bool(on))

    def set_merging(self, on):
        """`merge.html:90-96`：退出时把选择和报错一起清掉。"""
        if self._busy:
            return self._merging
        self._merging = bool(on)
        self.merge.setChecked(self._merging)
        if not self._merging:
            self._picked = []
            self._err("")
        self._render_merge()
        return self._merging

    def pick(self, index):
        """点某一格（`merge.html:107-126`）：没选就加、选了就拿掉；超了 `merge_max` 报错。

        返回 `True` 是「这一下让合并模式接了」（那一档卡片不该再走 `watched`）。"""
        if not self._merging or self._busy:
            return False
        if not 0 <= int(index) < len(self.tiles):
            return False
        key = self._clip_key(index)
        self._err("")
        if key in self._picked:
            self._picked.remove(key)
        elif len(self._picked) >= self.merge_max:
            self._err(MERGE_MAX.format(count=self.merge_max))
        else:
            self._picked.append(key)
        self._render_merge()
        return True

    def clear_pick(self):
        """`:55` 那颗「清空选择」（`merge.html:100-105`）。"""
        self._picked = []
        self._err("")
        self._render_merge()
        return self._picked

    def move_pick(self, index, delta):
        """`merge.html:136-139` 那颗往前挪 / 往后挪。"""
        index = int(index)
        to = index + int(delta)
        if self._busy or not 0 <= index < len(self._picked) or not 0 <= to < len(self._picked):
            return list(self._picked)
        self._picked[index], self._picked[to] = self._picked[to], self._picked[index]
        self._render_merge()
        return list(self._picked)

    def drop_pick(self, index):
        """`merge.html:140-142` 那颗「取消选择第 N 段」。"""
        index = int(index)
        if self._busy or not 0 <= index < len(self._picked):
            return list(self._picked)
        self._picked.pop(index)
        self._err("")
        self._render_merge()
        return list(self._picked)

    def _clip_key(self, index):
        """那一段的 id（拿不到 id 就退到名字 —— 模板 `data-clip-id` 那一档）。"""
        one = self._clips[index] if 0 <= index < len(self._clips) else {}
        return str((one or {}).get("id") or (one or {}).get("name") or index)

    def _err(self, text):
        """`:51` 那行 `role="alert"`（`merge.html:30-33` `showErr`）。"""
        got = str(text or "")
        self.error.setText(got)
        self.error.setVisible(bool(got))
        return got

    def summary_text(self):
        """`:48` 那句跟着走（`merge.html:58-61` 那三支）。"""
        count = len(self._picked)
        if not count:
            return MERGE_SUMMARY
        if count == 1:
            return MERGE_ONE
        total = 0.0
        for index in range(len(self._clips)):
            if self._clip_key(index) in self._picked:
                total += float((self._clips[index] or {}).get("duration") or 0)
        return MERGE_SUM.format(count=count, clock=clock_text(total))

    def _render_merge(self):
        """`merge.html:41-88` 那个 `renderMerge()`：角标、那句 summary、三颗按钮能不能点。"""
        self.merge.setText(MERGE_TOGGLE_OFF if self._merging else MERGE_TOGGLE)
        self.merge.setProperty("ariaExpanded", "true" if self._merging else "false")
        #: ⚠ 第 241 轮：`_recordings_watch_merge.html:44` `setAttribute("aria-expanded")`
        #: ——网页 aria-expanded 是读屏态，壳里 setProperty 只是 QSS/property 标记，
        #: 读屏不念——补 accessibleDescription
        self.merge.setAccessibleDescription("展开" if self._merging else "收起")
        self.bar_visible()
        for tile_index, tile in enumerate(self.tiles):
            key = self._clip_key(tile_index)
            at = self._picked.index(key) if key in self._picked else -1
            tile.set_pick(at + 1 if at >= 0 else 0, self._merging)
            tile.setAccessiblePressed(at >= 0 if self._merging else None)
        self.summary.setText(self.summary_text())
        while self.order_box.count():
            item = self.order_box.takeAt(0)
            got = item.widget()
            if got is not None:
                got.deleteLater()
        self.order.setVisible(bool(self._picked))
        for position, key in enumerate(self._picked):
            self.order_box.addWidget(self._chip(position, key))
        #: `merge.html:81` `clearBtn.disabled = busy || !picked.length` —— ⚠ 第 130 轮第一版
        #: 写成 `setEnabled(self._busy or not self._picked)`，**正好反**（选了 2 段反而不能点清空、
        #: 清空完了反而能点）
        self.clear_btn.setEnabled(not self._busy and bool(self._picked))
        self.cancel_btn.setEnabled(not self._busy)
        self.merge.setEnabled(not self._busy)
        self.submit_btn.setEnabled(not self._busy and len(self._picked) >= 2)
        self.submit_btn.setText(MERGE_SUBMIT_BUSY if self._busy else MERGE_SUBMIT)
        self.bar.setProperty("aria-busy", "true" if self._busy else "false")
        return self._picked

    def _chip(self, position, key):
        """`merge.html:68-78` 那颗 `#rec-merge-chip`：序号 + 名字 + 三颗调序的。"""
        chip = QFrame(self.order)
        chip.setObjectName("evoRecMergeChip")
        box = QHBoxLayout(chip)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        number = str(position + 1)
        badge = QLabel(number)
        badge.setObjectName("evoRecEditNo")
        box.addWidget(badge)
        name = QLabel(str(key))
        name.setObjectName("evoRecMergeChipName")
        box.addWidget(name)
        for act, glyph, tip in (("up", "←", MERGE_UP_ARIA), ("down", "→", MERGE_DOWN_ARIA),
                                ("del", "×", MERGE_DEL_ARIA)):
            button = QPushButton(glyph)
            button.setObjectName("evoRecEditIcon")
            button.setAccessibleName(tip.format(count=number))
            button.setToolTip("往前挪" if act == "up" else "往后挪" if act == "down" else "移除")
            button.clicked.connect(lambda _c=False, i=position, which=act: self._chip_act(i, which))
            if act == "up" and position == 0:
                button.setEnabled(False)
            if act == "down" and position == len(self._picked) - 1:
                button.setEnabled(False)
            if self._busy:
                button.setEnabled(False)
            box.addWidget(button)
        return chip

    def _chip_act(self, index, act):
        if act == "up":
            return self.move_pick(index, -1)
        if act == "down":
            return self.move_pick(index, 1)
        return self.drop_pick(index)

    def bar_visible(self):
        """`:46` 那个 `bar.hidden = !merging`。"""
        if self.bar is not None:
            self.bar.setVisible(self._merging)
        return self._merging

    def submit(self):
        """`merge.html:146-168` 那个 fetch → `panel_recordings.py:1325` 的壳里等价物。"""
        if self._busy or len(self._picked) < 2:
            return []
        self._busy = True
        self._err("")
        self._render_merge()
        try:
            paths = self._paths(self._picked)
            if not paths:
                self._err(MERGE_MISSING)
                return []
            import highlights  # noqa: PLC0415
            import panel_recordings as PR  # noqa: PLC0415

            #: `panel_recordings.py:1348` 那个 `_ffmpeg()`（`highlights` 自己没有那个函数）
            out = highlights.merge_clips(PR._ffmpeg(), paths, log=lambda line: None)
            self.merged.emit([str(one) for one in paths])
            return [str(out)] if out else []
        except Exception as exc:                                  # noqa: BLE001
            self._err(str(exc))
            return []
        finally:
            self._busy = False
            self._render_merge()

    def _paths(self, keys):
        """`panel_recordings.py:1341-1346` 那个 `resolve(rid)`：id → 真路径。

        ⚠ 用下标比 `_clip_key()`，不用 `self._clips.index(one)` —— 两段内容一样的时候
        `index()` 给的是**第一个**同值的下标，路径就串了"""
        got = {}
        for index in range(len(self._clips)):
            got[self._clip_key(index)] = (self._clips[index] or {}).get("path")
        return [got.get(str(one)) or "" for one in keys]

    def set_merge_note(self, clip_note):
        """`:1353` 那句合并好了（外面塞回 `note` 那一格）。"""
        return self.set_note(clip_note)

    def clips(self):
        return list(self._clips)

    def can_save(self):
        return self._can_save

    def note_text(self):
        return self.note.text()

    def set_note(self, clip_note):
        got = note_view(clip_note)
        self.note.setText(got["text"])
        self.note.setVisible(bool(got["text"]))
        return got

    def do_save(self):
        self.saved.emit("")
        return ""

    def add_tile(self, one):
        tile = ClipTile(self, one)
        #: ⚠ 第 130 轮：合并模式下这一格是**勾选**不是「看这一格」—— `merge.html:111`
        #: 那个 `e.preventDefault()` 的壳里版。⚠ 第一版连了**两个**槽（`_tile_picked` 一个、
        #: `watched.emit` 一个），`preventDefault` 拦不住第二个 → 勾选的时候照样跳去放那一格。
        #: 只连一个，里面自己判
        tile.picked.connect(lambda _d, i=len(self.tiles): self._tile_picked(i))
        self.grid.addWidget(tile, len(self.tiles) // 4, len(self.tiles) % 4)
        self.tiles.append(tile)
        return tile

    def _tile_picked(self, index):
        """第 130 轮：那一格被点了。合并模式接了就把 `watched` 掐掉。"""
        if self._merging and not self._busy:
            self.pick(index)
            return True
        self.watched.emit(self.tiles[index].data() if 0 <= index < len(self.tiles) else {})
        return False

    def clear_tiles(self):
        for tile in self.tiles:
            self.grid.removeWidget(tile)
            tile.deleteLater()
        self.tiles = []
        return self

    def set_data(self, clips=None, can_save=None, saved_auto=None, clip_note=None, current_id=None):
        if clips is not None:
            self._clips = list(clips or [])
        if current_id is not None:
            self._current = current_id
        if can_save is not None:
            self._can_save = bool(can_save)
        can_save = self._can_save
        saved = bool(saved_auto)
        self.title.setText(clips_title(self._clips))
        self.count.setText(count_text(len(self._clips)) if self._clips else "")
        #: ⚠ 第 260 轮：`_recordings_watch_edit.html:79` rec-edit-status
        #: `aria-live="polite"`——网页读屏自动播报「N 段 · 共 X」。壳里 count 是
        #: QLabel，变文字要 setAccessibleDescription 才播报——同步
        self.count.setAccessibleDescription(count_text(len(self._clips)) if self._clips else "")
        self.count.setVisible(bool(self._clips))
        got = save_view(can_save, saved)
        self.button.setText(got["text"])
        self.button.setEnabled(can_save and not got["saved"])
        self.button.setVisible(can_save)
        if clip_note is not None:
            self.set_note(clip_note)
        self.clear_tiles()
        for one in self._clips:
            # 第 33 轮踩：直接塞原始 dict → 没有 now / line 那两个键，「正在放」永远不显。先过 clip_view
            got = clip_view(one, self._current)
            got["line"] = clip_line(one)
            self.add_tile(got)
        self.empty.setVisible(not self._clips)
        #: ⚠ 第 130 轮：`:2` `can_merge = clips | length >= 2` —— 换了数据那一栏也得跟着刷
        #: （铁律 24）。退出合并模式的时候选择和报错一起清（`merge.html:93`）
        self.merge.setVisible(self.can_merge())
        if not self.can_merge() and self._merging:
            self._picked = []
            self._merging = False
            self.merge.setChecked(False)
        self._render_merge()
        return self

    def tile_at(self, index):
        return self.tiles[index] if 0 <= index < len(self.tiles) else None

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        for tile in self.tiles:
            tile.colors_set(colors)
            tile.apply_theme()
        return self


class NudgeGroup(QFrame):
    """模板 61–74 行那两组微调按钮（起点 −2s / +2s / I 设起点，终点 −1s / +1s / O 设终点）。"""

    nudged = Signal(str, str)   # (which, key)

    def __init__(self, parent=None, group="起点", which="start"):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoNudgeGroup")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        self.label = QLabel(group)
        self.label.setObjectName("evoNudgeLabel")
        box.addWidget(self.label)
        self.buttons = {}
        # 第 33 轮踩：末尾那个 [0] 取到的是第一个 dict，迭代它得到的是键字符串 → 去掉
        for step in [s for g in nudge_buttons() for s in g["steps"] if g["which"] == which]:
            self.buttons[step["key"]] = self._make(box, step["key"], step["text"], step["title"])
        last = [g for g in nudge_buttons() if g["which"] == which][0]["last"]
        self.buttons[last["key"]] = self._make(box, last["key"], last["text"], last["title"])

    def _make(self, box, key, text, title):
        button = QPushButton(text)
        button.setObjectName("evoNudgeButton")
        button.setToolTip(title)
        button.setAccessibleName(title)
        #: ⚠ 第 262 轮：`_recordings_watch_edit.html:68/:74` aria-keyshortcuts
        #: ——网页读屏念「快捷键 I/O/Delete」。壳里 title 带「（快捷键 I）」尾巴
        #: 已经念了，补 accessibleDescription 报快捷键（title 是 aria-label 等价，
        #: description 报快捷键）
        button.setAccessibleDescription(title)
        button.clicked.connect(lambda _c=False, k=key: self.nudged.emit(which_of(key), k))
        box.addWidget(button)
        return button

    def keys(self):
        return list(self.buttons)


def which_of(key):
    return "start" if key in ("prev", "next", "in") else "end"


class EditPanel(_Themed, QFrame):
    """模板 `_recordings_watch_edit.html` 那 93 行：标题 + 说明 + 两个按钮 + 局部放大条（序号/名/range/长度、
    两个视野按钮、「试看这段」、拖把手的条、刻度）+ 六个微调按钮 + 状态 + 列表 + 空 + error + 底部三个按钮。

    四片 JS 脚本（drag / keys / preview / render）在这个类里变成信号：`add`、`suggest`、`nudge`、`zoom`、
    `play`、`clear`、`preview`、`export`。"""

    added = Signal()
    suggested = Signal()
    nudged = Signal(str, str)
    zoomed = Signal(str)
    played = Signal()
    cleared = Signal()
    previewed = Signal()
    exported = Signal()

    def __init__(self, parent=None, edit=None, item=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoEditPanel")
        self._pieces = []
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)
        self.title = QLabel(EDIT_TITLE)
        self.title.setObjectName("evoEditTitle")
        left.addWidget(self.title)
        self.help = QLabel(EDIT_HELP)
        self.help.setObjectName("evoEditHelp")
        self.help.setWordWrap(True)
        left.addWidget(self.help)
        holder = QWidget(self)
        holder.setLayout(left)
        head.addWidget(holder, 1)
        self.add_button = QPushButton(EDIT_ADD_TEXT)
        self.add_button.setObjectName("evoEditAdd")
        self.add_button.clicked.connect(self.add)
        head.addWidget(self.add_button)
        self.suggest_button = QPushButton("")
        self.suggest_button.setObjectName("evoEditSuggest")
        self.suggest_button.clicked.connect(self.suggest)
        head.addWidget(self.suggest_button)
        self.suggest_button.setVisible(False)
        box.addLayout(head)
        # 局部放大条（选中一段才显）
        self.zoom = QFrame(self)
        self.zoom.setObjectName("evoEditZoom")
        self.zoom.setVisible(False)
        zbox = QVBoxLayout(self.zoom)
        zbox.setContentsMargins(10, 8, 10, 8)
        zbox.setSpacing(6)
        zhead = QHBoxLayout()
        zhead.setContentsMargins(0, 0, 0, 0)
        self.no = QLabel("1")
        self.no.setObjectName("evoZoomNo")
        zhead.addWidget(self.no)
        self.zoom_label = QLabel("")
        self.zoom_label.setObjectName("evoZoomLabel")
        zhead.addWidget(self.zoom_label)
        self.zoom_range = QLabel("")
        self.zoom_range.setObjectName("evoZoomRange")
        zhead.addWidget(self.zoom_range)
        zhead.addStretch(1)
        self.zoom_span = QLabel("")
        self.zoom_span.setObjectName("evoZoomSpan")
        zhead.addWidget(self.zoom_span)
        for step in zoom_steps():
            button = QPushButton(step["text"])
            button.setObjectName("evoZoomStep")
            button.setToolTip(step["title"])
            button.setAccessibleName(step["aria"] or step["title"])
            button.clicked.connect(lambda _c=False, k=step["key"]: self.zoomed.emit(k))
            zhead.addWidget(button)
        zbox.addLayout(zhead)  # 第 33 轮踩：zhead 建了没塞进 zbox → 序号、标签、range、三个按钮全悬空
        box.addWidget(self.zoom)
        # 六个微调按钮
        nudge = QHBoxLayout()
        nudge.setContentsMargins(0, 0, 0, 0)
        nudge.setSpacing(10)
        self.groups = []
        for name, which in EDIT_NUDGE_GROUPS:
            group = NudgeGroup(self.zoom, name, which)
            group.nudged.connect(self.nudged.emit)
            nudge.addWidget(group)
            self.groups.append(group)
        nudge.addStretch(1)
        zbox.addLayout(nudge)
        self.status = QLabel("")
        self.status.setObjectName("evoEditStatus")
        box.addWidget(self.status)
        self.list_box = QVBoxLayout()
        self.list_box.setContentsMargins(0, 0, 0, 0)
        self.list_box.setSpacing(3)
        box.addLayout(self.list_box)
        self.empty = QLabel(EDIT_EMPTY_TEXT)
        self.empty.setObjectName("evoEditEmpty")
        self.empty.setWordWrap(True)
        box.addWidget(self.empty)
        self.error = QLabel("")
        self.error.setObjectName("evoEditError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("剪辑错误")
        box.addWidget(self.error)
        self.error.setVisible(False)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.total = QLabel("")
        self.total.setObjectName("evoEditTotal")
        foot.addWidget(self.total)
        foot.addStretch(1)
        self.clear_button = QPushButton(EDIT_CLEAR_TEXT)
        self.clear_button.setObjectName("evoEditClear")
        self.clear_button.clicked.connect(self.clear)
        foot.addWidget(self.clear_button)
        self.preview_button = QPushButton(EDIT_PREVIEW_TEXT)
        self.preview_button.setObjectName("evoEditPreview")
        self.preview_button.clicked.connect(self.previewed.emit)
        foot.addWidget(self.preview_button)
        self.export_button = QPushButton(EDIT_EXPORT_TEXT)
        self.export_button.setObjectName("evoEditExport")
        self.export_button.clicked.connect(self.exported.emit)
        foot.addWidget(self.export_button)
        box.addLayout(foot)
        self.rows = []
        self.set_pieces(list((edit or {}).get("pieces") or []), suggested=int((edit or {}).get("suggested_count") or 0))

    # ---------- 状态 ----------
    def pieces(self):
        return list(self._pieces)

    def labels(self):
        return [one["data"]["label"] for one in self.rows]  # rows 存的是控件 dict，标签在 data 里（第 33 轮踩）

    def selected(self):
        return self.zoom.isVisible() or not self.zoom.isHidden()

    def add(self):
        self.added.emit()
        return self._pieces

    def suggest(self):
        self.suggested.emit()
        return self._pieces

    def clear(self):
        self.cleared.emit()
        return self._pieces

    def play(self):
        self.played.emit()
        return self._pieces

    def set_error(self, problem=""):
        text = error_text(problem) if problem else ""
        self.error.setText(text)
        self.error.setVisible(bool(text))
        return text

    def set_pieces(self, pieces, suggested=0):
        self._pieces = list(pieces or [])
        got = foot_state(self._pieces)
        for row in self.rows:
            self.list_box.removeWidget(row["widget"])
            row["widget"].deleteLater()
        self.rows = []
        for one in pieces_view(self._pieces):
            self.rows.append(self._row(one))
        self.empty.setVisible(not self._pieces)
        self.total.setText(got["total"])
        self.clear_button.setEnabled(got["clear"])
        self.preview_button.setEnabled(got["preview"])
        self.export_button.setEnabled(got["export"])
        # 第 33 轮踩：got["total"] 已经带「3 段 · 共」，塞进 status_text 就成了「挑了 3 段，共 3 段 · 共 …」
        self.status.setText(status_text(len(self._pieces)) if not self._pieces else
                            f"挑了 {len(self._pieces)} 段，共 {seconds_text(check_pieces(self._pieces, 0)['total'])}")
        self.suggest_button.setText(suggest_text(suggested))
        self.suggest_button.setVisible(show_suggest(suggested))
        return got

    def _row(self, one):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        no = QLabel(one["label"])
        no.setObjectName("evoPieceNo")
        row.addWidget(no)
        name = QLabel(one["range"])
        name.setObjectName("evoPieceRange")
        row.addWidget(name)
        row.addStretch(1)
        length = QLabel(f"{one['seconds']:.1f} 秒")
        length.setObjectName("evoPieceLen")
        row.addWidget(length)
        holder = QWidget(self)
        holder.setLayout(row)
        self.list_box.addWidget(holder)
        return {"no": no, "name": name, "length": length, "widget": holder, "data": one}

    def select(self, index):
        """选中一段 → 局部放大条显出来（模板 25 行那个 `hidden`）。"""
        got = self._pieces[index] if 0 <= index < len(self._pieces) else None
        if got is None:
            self.zoom.setVisible(False)
            return None
        self.no.setText(str(index + 1))
        self.zoom_label.setText(piece_label(index + 1))
        self.zoom_range.setText(f"{seconds_text(got['start'])}–{seconds_text(got['end'])}")
        self.zoom_span.setText(f"{float(got['end']) - float(got['start']):.1f} {EDIT_ZOOM_SPAN_TAIL}")
        self.zoom.setVisible(True)
        return got

    def deselect(self):
        self.zoom.setVisible(False)
        return False

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.help.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.error.setStyleSheet(f"color: #d08a80; font-size: 11px;")
        self.total.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.zoom_label.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        for one in self.rows:
            one["no"].setStyleSheet(f"color: {colors['accent']}; font-size: 11px;")
            one["name"].setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
            one["length"].setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class ClipsPanel(_Themed, QScrollArea):
    """录像播放页右边那一栏：高光那一栏 + 快速剪辑面板（上下摆）。"""

    def __init__(self, parent=None, clips=None, edit=None, item=None, can_save=True, saved_auto=False,
                 clip_note=None, current_id=None):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoClipsPanel")
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        pad = list(qt_theme.CONTENT_PAD[:4]) + [16] * (4 - len(qt_theme.CONTENT_PAD[:4]))
        box.setContentsMargins(*pad)
        box.setSpacing(10)
        self.clips_card = ClipsCard(self, clips, can_save, saved_auto, clip_note, current_id)
        box.addWidget(self.clips_card)
        self.edit = EditPanel(self, edit, item)
        self.edit.setVisible(can_edit(item))
        box.addWidget(self.edit)
        box.addStretch(1)
        self.apply_theme()

    def set_data(self, clips=None, edit=None, **kwargs):
        self.clips_card.set_data(clips, **kwargs)
        if edit is not None:
            self.edit.set_pieces(list(edit.get("pieces") or []), int(edit.get("suggested_count") or 0))
        return self

    def apply_theme(self):
        self.clips_card.apply_theme()
        self.edit.apply_theme()
        return self


def clips_card(clips=None, **kwargs):
    return ClipsCard(clips=clips, **kwargs)


def edit_panel(edit=None, item=None):
    return EditPanel(edit=edit, item=item)


def attach_clips(page, clips=None, edit=None, item=None, **kwargs):
    """塞进录像播放页（`qt_recordings` 那一页）。"""
    area = ClipsPanel(page if isinstance(page, QWidget) else None, clips, edit, item, **kwargs)
    if isinstance(page, QWidget):
        page._clips = area
    return area


__all__ += ["MERGE_TOGGLE", "MERGE_TOGGLE_OFF", "MERGE_SUMMARY", "MERGE_ONE", "MERGE_SUM",
            "MERGE_NOTE", "MERGE_ORDER", "MERGE_CLEAR", "MERGE_CANCEL", "MERGE_SUBMIT",
            "MERGE_SUBMIT_BUSY", "MERGE_MAX", "MERGE_MIN", "MERGE_MISSING", "MERGE_NOREPLY",
            "MERGE_DONE", "MERGE_UP_ARIA", "MERGE_DOWN_ARIA", "MERGE_DEL_ARIA", "clock_text",
            "WF_STATUS",
            "DRAG_DRAFT", "EDIT_EXPORT_BUSY", "drag_draft", "press_busy", "PREVIEW_DONE_SOLO",
            "PREVIEW_DONE_ALL",
            "ClipTile", "ClipsCard", "NudgeGroup",
            "which_of", "EditPanel", "ClipsPanel", "clips_card",
            "edit_panel", "attach_clips"]

# 第 65 轮补的提示 / 无障碍文案（照抄模板，`qt_rec_edit.py` 拿去挂控件）
__all__ += [
    "EDIT_HELP_HEAD", "EDIT_HELP_MID", "EDIT_HELP_TAIL", "EDIT_CLEAR_TITLE", "EDIT_LIST_LABEL", "EDIT_HANDLE_TITLE",
    "EDIT_NUDGE_NOTE",
    "DRAG_NOTE_LANE", "DRAG_NOTE_NEW", "DRAG_TOO_SHORT", "DRAG_NOTE_ZOOM", "DRAG_NOTE_JUMP",
    "DRAG_NOTE_KEYS", "DRAG_NOTE_NUDGE",
    "KEYS_NOTE_RANGE", "KEYS_NOTE_FOCUS", "KEYS_SUGGEST_DONE", "KEYS_SUGGEST_SAME", "KEYS_NOTE_STORE",
    "clear_confirm",
    "PREVIEW_NOTE_RENDER", "PREVIEW_NOTE_KEYS", "PREVIEW_ADDED", "PREVIEW_NEW_TAIL", "preview_new", "PREVIEW_IN_BAD",
    "PREVIEW_IN_DONE", "PREVIEW_SNAPPED", "PREVIEW_NO_PIECE", "PREVIEW_OUT_BAD", "PREVIEW_OUT_DONE",
    "PREVIEW_SOLO", "PREVIEW_ALL", "PREVIEW_SOLO_PLAY", "PREVIEW_ALL_PLAY",
    "RENDER_HEAD", "RENDER_NOTE_ZOOM_ELS", "RENDER_NOTE_EVENTS", "RENDER_NOTE_DRAG", "RENDER_NOTE_FLOOR",
    "RENDER_NOTE_FLOOR_TAIL", "RENDER_NOTE_SNAP", "RENDER_NOTE_STEP", "RENDER_NOTE_TICKS", "RENDER_NOTE_MARKS",
    "RENDER_NOTE_A11Y",
    "EDIT_LANE_ARIA", "EDIT_LANE_HINT",
]
