# -*- coding: utf-8 -*-
"""录像播放页的快速剪辑 + 全页「改了就存」（beta，第 41 轮，阶段 4 收尾）。

四片 JS 片 586 行搬过来（`_recordings_watch_edit_render` 254 + `_preview` 144 + `_keys` 109 +
`_autosave_js` 79，`{% include %}` 在 `recordings_watch.html` 270/271/274 和 `settings.html` 948、
`account.html` 421）——全是纯 JS，Jinja 行 0。搬的是**行为逻辑**：

- 快速剪辑（2026-11-26）：整局录像上拖拉选段、选中那段在放大微调条里拖两个把手精修（画面实时跟着动）、
  起点吸附到最近的关键帧（所见即导出，`highlights.snap` 同一套二分）、按关键帧向前向后跳一格、
  视野自动跟着选中的段、直接切不重新压缩（`panel_recordings.save_edit` 收 `pieces` 那个 JSON）。
- 改了就存（2026-11-28 用户要的，2026-12-01 账户页也要用）：带 `data-autosave` 的表单不用保存按钮 ——
  下拉框/单选改了 0.3 秒后存，要打字的框粘贴了、按回车、点到别处时存（打字的时候不存），用脚本提交
  （`X-Evo-Fetch: 1`），结果写在那一行下面：存好了绿字 2.6 秒后消失、没存上红字留着、框里还是填的。

后端（`panel_recordings.edit_view` / `save_edit`、`highlights.EDIT_MAX_PIECES` / `EDIT_MIN_SECONDS` /
`highlights.snap`）本来就在仓库里，这一轮不重写。
"""
from __future__ import annotations

import json
import math

# ---------- 常量（模板 39–41、76、141–142、147 行）----------
EDIT_MAX_PIECES = 30  # 一个剪辑最多几段（highlights.EDIT_MAX_PIECES）
EDIT_MIN_SECONDS = 0.5  # 每段至少多长（highlights.EDIT_MIN_SECONDS，页面上也按这个挡）
VIEW_SPAN = 60.0  # 一上来那个视野的宽度（模板 40 行 { lo: 0, hi: 60 }）
VIEW_MIN = 12.0  # 视野最窄 12 秒（模板 88 行）
PAD_MIN = 15.0  # 选中段两边的留白下限（模板 86 行）
PAD_MAX = 60.0  # 留白上限
PAD_FACTOR = 0.8  # 留白 = 段长 × 0.8
PAD_EDGE = 0.1  # 拖到视野两边 10% 以内就算「贴边」→ 重新适应（模板 99–100 行）
KEYS_MAX = 180  # 关键帧刻度：窗口里不超过 180 个才画（模板 147 行）
ZOOM_STEP = 0.8  # 视野 ±（模板 152 行往后那一族）
SCRUB_KEYS = 2.0  # 没有关键帧时按方向键跳 2 秒（模板 67 行）
LANE_EDGE = 4  # 剪辑轨上离边缘几像素算拖把手
LANE_CLICK = 4  # 移动不超过这么多像素算点击（不是拖）
STEP_PX = 6  # 键盘挪把手一次几像素（⑫ 假按钮那一族：方向键那一档）

PIECES_STORE = "evo-rec-pieces"  # sessionStorage：几段怎么存（模板 77 行那个 store）
AUTOSAVE_NOTE = "evo-autosave-note"  # sessionStorage：存完跳页之后把结果带给下一页（模板 10、22 行）
AUTOSAVE_DEBOUNCE = 300  # 0.3 秒
AUTOSAVE_FADE = 2600  # 绿字 2.6 秒后消失（模板那句 `setTimeout(…, 2600)`）
AUTOSAVE_BUSY = "正在保存…"  # 模板 `form.dataset.autosaveBusy || "正在保存…"`
SAVE_HEADER = {"X-Evo-Fetch": "1"}  # 脚本提交的那个头（panel_common.setting_saved 认它）

KEY_TAGS = ("input", "textarea", "select")  # 焦点在这些里面时 I / O 不算（模板 5 行）
ICON_PATHS = {
    "play": "M6 4 L20 12 L6 20 Z",
    "up": "M12 19 V5 M5 12 L12 5 L19 12",
    "down": "M12 5 V19 M19 12 L12 19 L5 12",
    "del": "M18 6 L6 18 M6 6 L18 18",
}

# 「改了就存」：哪类控件走 change（改了立刻算一次）而不是打字那一套
CHANGE_KINDS = ("select-one", "radio", "checkbox", "file")
TEXT_KINDS = ("text", "search", "url", "email", "tel", "number", "password")

DASH = "—"


# ---------- 时间怎么念（模板 43–48）----------
def round3(value):
    """模板 43 行 `Math.round(x * 1000) / 1000`：保留三位。

    用 `floor(x + 0.5)` 不用 Python 的 `round`：JS 的 `Math.round` 是**四舍五入**（0.5 向上），
    Python 的 `round` 是银行家舍入（0.5 向偶）—— `1.2345` 会差 0.001。起点吸附要对得上
    `highlights.snap` 和后端导出的那个数，差一点就是「所见非所得」。
    """
    try:
        return math.floor(float(value) * 1000 + 0.5) / 1000
    except (TypeError, ValueError):
        return 0.0


def fine(seconds):
    """`2:01.5`：剪的时候看到十分之一秒（模板 44–48）。和 `panel_recordings.clock()` 不是一个 —— 那个是整秒。"""
    value = max(0.0, float(seconds or 0))
    minute = int(value // 60)
    rest = value - minute * 60
    return f"{minute}:{'0' if rest < 10 else ''}{rest:.1f}"


def clock(seconds):
    """`4:02` / `1:02:03`（`panel_recordings.clock()`，模板 238 行那个「共 N 段 · …」用的）。"""
    value = max(0, int(seconds or 0))
    hour, rest = divmod(value, 3600)
    return f"{hour}:{rest // 60:02d}:{rest % 60:02d}" if hour else f"{rest // 60}:{rest % 60:02d}"


def len_text(piece):
    """`4.5 秒`（模板 139、231 行）。"""
    lo, hi = piece
    return f"{float(hi) - float(lo):.1f} 秒"


def span_text(piece):
    """`2:01.5 – 2:06.0`（模板 138、225 行）。"""
    lo, hi = piece
    return f"{fine(lo)} – {fine(hi)}"


def total_text(pieces):
    """`共 3 段 · 0:13:20`；一段没有就是空串（模板 237–238 行）。"""
    if not pieces:
        return ""
    total = sum(float(one[1]) - float(one[0]) for one in pieces)
    return f"共 {len(pieces)} 段 · {clock(total)}"


def pct(seconds, duration):
    """时间 → 0–100 那个数（模板 80 行 `pct()`，不带百分号方便算）。"""
    total = float(duration or 0)
    if not total:
        return 0.0
    return max(0.0, min(1.0, float(seconds or 0) / total)) * 100.0


def pct_css(seconds, duration):
    """模板 80 行那个带 `%` 的（几何位置用）。"""
    return f"{pct(seconds, duration):.4g}%"


# ---------- 关键帧（模板 49–75，和 highlights.snap 一样是二分）----------
def snap_floor(keys, seconds):
    """前面最近的关键帧（模板 49–53）。没关键帧就四舍五入到 0.1 秒。"""
    value = max(0.0, float(seconds or 0))
    if not keys:
        return math.floor(value * 10) / 10.0
    lo, hi, best = 0, len(keys) - 1, keys[0]
    while lo <= hi:
        mid = (lo + hi) >> 1
        if keys[mid] <= value + 1e-6:
            best = keys[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def snap_nearest(keys, seconds, max_val=None):
    """拖起点时吸附到**最近**的关键帧（模板 55–64）：前后各看一眼，取近的，且不超过 max_val。"""
    value = float(seconds or 0)
    limit = max(0.0, float(max_val if max_val is not None else value))
    if not keys:
        return max(0.0, min(limit, round3(value)))
    lo, hi, idx = 0, len(keys) - 1, 0
    while lo <= hi:
        mid = (lo + hi) >> 1
        if keys[mid] <= value:
            idx = mid
            lo = mid + 1
        else:
            hi = mid - 1
    cand = keys[idx]
    if idx + 1 < len(keys) and keys[idx + 1] <= limit + 1e-6 and abs(keys[idx + 1] - value) < abs(cand - value):
        cand = keys[idx + 1]
    if cand > limit + 1e-6:
        return snap_floor(keys, limit)
    return cand


def step_key(keys, current, direction, max_val=None):
    """按关键帧往前 / 往后跳一格（模板 65–75）。没关键帧就 ±2 秒。"""
    limit = max(0.0, float(max_val if max_val is not None else current))
    cur = float(current or 0)
    if not keys:
        return max(0.0, min(limit, round3(cur + direction * SCRUB_KEYS)))
    if direction < 0:
        for index in range(len(keys) - 1, -1, -1):
            if keys[index] < cur - 1e-4:
                return keys[index]
        return keys[0]
    for key in keys:
        if key > cur + 1e-4 and key <= limit + 1e-6:
            return key
    return cur


def visible_keys(keys, lo, hi):
    """窗口里那些关键帧（模板 149–152 行）：超过 KEYS_MAX 个就不画了。"""
    got = [key for key in keys if lo <= key <= hi]
    return got if len(got) <= KEYS_MAX else []


# ---------- 一段合不合格（模板 76 行）----------
def piece_valid(piece, duration, min_seconds=EDIT_MIN_SECONDS):
    """`[起, 止]`、两个都是数、止 − 起 ≥ 每段下限、起 ≥ 0、止 ≤ 片长 + 0.5。"""
    if not isinstance(piece, (list, tuple)) or len(piece) != 2:
        return False
    try:
        lo, hi = float(piece[0]), float(piece[1])
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return False
    return (hi - lo) >= float(min_seconds) and lo >= 0 and hi <= float(duration or 0) + 0.5


def fix_piece(piece, duration, keys=None, snap=True, min_seconds=EDIT_MIN_SECONDS):
    """把一段掐到合法：起 ≥ 0、起吸附关键帧、止 ≥ 起 + 下限、止 ≤ 片长。不合法就回 None（模板 76 行 valid 那一档）。"""
    if not isinstance(piece, (list, tuple)) or len(piece) != 2:
        return None
    try:
        lo, hi = float(piece[0]), float(piece[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None
    lo = max(0.0, lo)
    hi = min(float(duration or 0), hi)
    if snap:
        lo = snap_floor(keys or [], lo)
        hi = snap_floor(keys or [], hi) if snap else hi
    if hi - lo < min_seconds:
        return None
    if hi <= lo:
        return None
    return [round3(lo), round3(hi)]


# ---------- 视野（模板 81–102）----------
def view_left(seconds, view):
    """时间 → 视野里的百分比（模板 109 行那个 `(t - lo) / (hi - lo) * 100`）。视野外回 None。"""
    lo, hi = float(view.get("lo", 0)), float(view.get("hi", 0))
    if hi <= lo:
        return None
    value = float(seconds or 0)
    if value < lo or value > hi:
        return None
    return (value - lo) / (hi - lo) * 100.0


def fit_view(piece, duration, view=None, keep_factor=True):
    """选中段两边各留点白（段长 × 0.8，夹在 15–60 秒），窄于 12 秒就撑到 12 秒宽（模板 81–95）。"""
    dur = float(duration or 0)
    if not dur or not piece:
        return {"lo": 0.0, "hi": dur or VIEW_SPAN, "factor": 1.0}
    old = view or {"lo": 0.0, "hi": dur, "factor": 1.0}
    factor = old.get("factor", 1.0) if keep_factor else 1.0
    span = float(piece[1]) - float(piece[0])
    pad = max(PAD_MIN, min(PAD_MAX, span * PAD_FACTOR)) * factor
    lo = max(0.0, float(piece[0]) - pad)
    hi = min(dur, float(piece[1]) + pad)
    floor = min(dur, VIEW_MIN)
    if hi - lo < floor:
        mid = (float(piece[0]) + float(piece[1])) / 2
        half = floor / 2
        lo = max(0.0, mid - half)
        hi = min(dur, lo + half * 2)
        lo = max(0.0, hi - half * 2)
    return {"lo": lo, "hi": hi, "factor": factor}


def should_refit(piece, duration, view):
    """拖的时候要不要重新适应视野（模板 96–102）：贴到视野两边 10% 以内、或者整段跑出视野了。"""
    dur = float(duration or 0)
    span = float(view.get("hi", 0)) - float(view.get("lo", 0))
    if not dur or not piece or span <= 0:
        return False
    near_left = float(piece[0]) < view["lo"] + span * PAD_EDGE and view["lo"] > 0.1
    near_right = float(piece[1]) > view["hi"] - span * PAD_EDGE and view["hi"] < dur - 0.1
    return bool(near_left or near_right or float(piece[0]) < view["lo"] or float(piece[1]) > view["hi"])


def zoom_span_text(span, duration):
    """`整局` / `37 秒`（模板 140 行）。"""
    if float(span) >= float(duration or 0) - 0.5:
        return "整局"
    return f"{round(span)} 秒"


def zoom_head_left(seconds, view):
    """播放头在微调条上的位置（模板 103–113）：视野外回 None（那就不画）。"""
    lo, hi = float(view.get("lo", 0)), float(view.get("hi", 0))
    if hi <= lo:
        return None
    value = float(seconds or 0)
    if not (lo <= value <= hi):
        return None
    return (value - lo) / (hi - lo) * 100.0


def can_zoom_in(span, piece):
    """再放大就比这段还窄了（模板 141 行）。"""
    return float(span) > max(VIEW_MIN, (float(piece[1]) - float(piece[0])) * 1.15)


def can_zoom_out(span, duration):
    return float(span) < float(duration or 0) - 0.5


# ---------- 几段怎么存、怎么改（模板 223–250 + keys 9–109）----------
def pick_selected(pieces, selected):
    """选中的那个下标修正一下（模板 244–246 行）：一段没有 → None、越界 → 末一个。"""
    count = len(pieces)
    if not count:
        return None
    if selected is None or selected >= count:
        return count - 1
    return selected


def add_piece(pieces, piece, max_pieces=EDIT_MAX_PIECES):
    """加一段（满 30 段就不加了，模板 240–241 行那个 disabled）。"""
    if len(pieces) >= max_pieces:
        return None
    pieces.append(list(piece))
    return len(pieces) - 1


def move_piece(pieces, index, delta, selected=None):
    """往前 / 往后挪一段（keys 19–23 行）：选中跟着走（挪的那段被选中的话）。

    ⚠ 第 138 轮 ruff F841：原来量了个 `target = index + delta` 没人用（两个分支
    直接用 `index - 1` / `index + 1`）——删。"""
    count = len(pieces)
    if delta < 0 and index > 0 and index < count:
        pieces[index - 1], pieces[index] = pieces[index], pieces[index - 1]
        if selected == index:
            return index - 1
        if selected == index - 1:
            return index
    elif delta > 0 and index < count - 1:
        pieces[index], pieces[index + 1] = pieces[index + 1], pieces[index]
        if selected == index:
            return index + 1
        if selected == index + 1:
            return index
    return selected


def remove_piece(pieces, index, selected=None):
    """删一段（keys 那一族里 del 那一支）。"""
    if not (0 <= index < len(pieces)):
        return selected
    del pieces[index]
    if selected is None:
        return None
    if selected == index:
        return min(index, len(pieces) - 1) if pieces else None
    return selected - 1 if selected > index else selected


def lane_tip(index, piece):
    """剪辑轨上那一段的提示（模板 213 行）。"""
    lo, hi = piece
    return f"第 {index + 1} 段：{fine(lo)}–{fine(hi)}（点击选中，拖边缘调整）"


def cut_class(index, selected, playing=None):
    """`rec-cut` 那几个类（模板 209 行）。"""
    got = ["rec-cut"]
    if selected == index:
        got.append("selected")
    if playing and playing.get("i") == index:
        got.append("playing")
    return " ".join(got)


def row_aria(index, count, piece):
    """列表那一行的四个按钮各说什么（模板 230–234 行）：选中那个带区间。"""
    lo, hi = piece
    return {
        "select": f"选中第 {index + 1} 段，{fine(lo)} – {fine(hi)}，在微调条中编辑",
        "play": f"从第 {index + 1} 段开始预览",
        "up": f"第 {index + 1} 段往前挪",
        "down": f"第 {index + 1} 段往后挪",
        "del": f"删掉第 {index + 1} 段",
    }, {"up": index == 0, "down": index == count - 1}


def row_actions(index, count):
    """(act, disabled) 四元组（模板 232–234 行）。"""
    return (("play", False), ("up", index == 0), ("down", index == count - 1), ("del", False))


def suggest_merge(pieces, suggested, max_pieces=EDIT_MAX_PIECES):
    """「把这局的高光加进来」（模板 20 行那个按钮）：只加还没在里面的，满 30 段就停。"""
    have = {(round3(one[0]), round3(one[1])) for one in pieces}
    added = []
    for one in suggested or []:
        try:
            key = (round3(one[0]), round3(one[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if key in have:
            continue
        if len(pieces) + len(added) >= max_pieces:
            break
        have.add(key)
        added.append([key[0], key[1]])
    pieces.extend(added)
    return len(added)


def pieces_json(pieces):
    """交给 `save_edit` 那个 `pieces` 表单字段（模板 1091 行后端 `json.loads`）。

    整数值写成 `2` 不写 `2.0`（`JSON.stringify` 那样）—— 后端 `json.loads` 两种都吃，但存进
    `.json` 那份要好看，而且 `highlights.save_edit` 里 `round(…, 3)` 之后也是这个形状。
    """
    out = []
    for one in pieces:
        row = []
        for value in (round3(one[0]), round3(one[1])):
            row.append(int(value) if float(value).is_integer() else value)
        out.append(row)
    return json.dumps(out, ensure_ascii=False)


def pieces_from_json(text):
    """回来那份（后端 answers JSON 那条路也用得上）。坏 JSON → None。"""
    try:
        got = json.loads(text or "null")
    except ValueError:
        return None
    if not isinstance(got, list):
        return None
    return [list(one) for one in got if isinstance(one, (list, tuple)) and len(one) == 2]


def keep_key(rid):
    """sessionStorage 那个键（模板 77 行那个 store 变量）。"""
    return f"{PIECES_STORE}:{rid}"


# ---------- 键盘那五条守卫（模板 2–8）----------
def key_ignore(tag, editable=False, ctrl=False, meta=False, alt=False, repeat=False, hidden=False):
    """剪辑开着时 I = 起点、O = 终点；在输入框里、按着 Ctrl/Alt、长按重复、面板收着 —— 都不算（模板 3–5 行）。"""
    if hidden:
        return True
    if ctrl or meta or alt or repeat:
        return True
    if editable:
        return True
    return (tag or "").lower() in KEY_TAGS


def key_piece(key, at_start=False):
    """I / O 那一个键 → "in" / "out"（别的回 None）。"""
    text = (key or "").lower()
    if text == "i" or (text and text[0] == "i"):
        return "in"
    if text and text[0] == "o":
        return "out"
    return None


# ---------- 改了就存（_autosave_js 79 行）----------
def autosave_kind(kind):
    """`change`（下拉框、单选、勾、选文件：改了 0.3 秒后存）/ `text`（要打字的框：粘贴、回车、失焦才存）。"""
    got = (kind or "").lower()
    if got in CHANGE_KINDS:
        return "change"
    if got in TEXT_KINDS:
        return "text"
    return ""


def autosave_event(event, kind):
    """打字那一套里哪几个事件算「存」：粘贴、回车、失焦（模板 5 行「打字的时候不存」）。"""
    if autosave_kind(kind) != "text":
        return event in ("change", "input")
    got = (event or "").lower()
    return got in ("paste", "change", "enter", "blur", "focusout")


def autosave_delay(kind):
    """0.3 秒防抖（只有下拉框那一套要防抖，打字的框本来就不是每键都存）。"""
    return AUTOSAVE_DEBOUNCE if autosave_kind(kind) == "change" else 0


#: 那行小字的兜底文字，照 `_autosave_js.html` 抄：
#: - 「已保存」/「没保存」是那句 `res.data.text || res.data.error || (res.ok ? "已保存" : "没保存")`
#:   —— 壳里原来写「存好了」/「没存上」，是**壳自己拍的**，网页那边没有这两个词
#: - 「没保存：Evo 重新打开过，请刷新这一页再改」是 403 那支（口令对不上、这一页是旧的）
#: - 「没保存：Evo 没有回答」是 `catch` 那支
#: ⚠ 服务器回来的 `text` 优先（`panel_common.setting_saved`），这三句只在没文字的时候兜底
AUTOSAVE_OK = "已保存"
AUTOSAVE_BAD = "没保存"
AUTOSAVE_STALE = "没保存：Evo 重新打开过，请刷新这一页再改"
AUTOSAVE_SILENT = "没保存：Evo 没有回答"


def autosave_status(kind, ok=True, text=""):
    """那行小字说什么（`_autosave_js.html` 那个 `say`）：`ok` 绿字 2.6 秒后消失、`error` 红字留着。"""
    if ok:
        return {"text": text or AUTOSAVE_OK, "kind": "ok"}
    return {"text": text or AUTOSAVE_BAD, "kind": "error"}


def autosave_fade_ms(kind):
    return AUTOSAVE_FADE if autosave_status(kind)["kind"] == "ok" else 0


def autosave_role(kind, ok=True):
    """读屏那个 role：没存上算 alert，其余算 status（模板 18 行）。"""
    return "alert" if not ok else "status"


def autosave_busy(text=None):
    """等得久（核对 CDK 那种）写这句（模板 6 行 `data-autosave-busy` 换文字）。"""
    return text or AUTOSAVE_BUSY


def autosave_note_key():
    return AUTOSAVE_NOTE


def autosave_note_left(stored):
    """跳页回来带的那条结果（模板 22–24 行）：`{"at": 那个标签的 id, "text": …, "error": bool}` → (标签, 文字, kind)。"""
    if not isinstance(stored, dict):
        return None
    return {"at": stored.get("at") or "", "text": stored.get("text") or "",
            "kind": "error" if stored.get("error") else "ok"}


def autosave_target(target, form_id=""):
    """结果写在 `data-autosave-done` 指的那一行；没写就是这一行（模板 7 行）。"""
    return (target or form_id) or ""


def save_headers():
    """脚本提交那两个头（`X-Evo-Fetch: 1` → `panel_common.setting_saved` 认它，不刷整页）。"""
    return dict(SAVE_HEADER)


__all__ = [
    "EDIT_MAX_PIECES", "EDIT_MIN_SECONDS", "VIEW_SPAN", "VIEW_MIN", "PAD_MIN", "PAD_MAX", "PAD_FACTOR",
    "PAD_EDGE", "KEYS_MAX", "ZOOM_STEP", "SCRUB_KEYS", "LANE_EDGE", "LANE_CLICK", "PIECES_STORE",
    "AUTOSAVE_NOTE", "AUTOSAVE_DEBOUNCE", "AUTOSAVE_FADE", "AUTOSAVE_BUSY", "AUTOSAVE_OK",
    "AUTOSAVE_BAD", "AUTOSAVE_STALE", "AUTOSAVE_SILENT",
    "SAVE_HEADER", "KEY_TAGS", "ICON_PATHS",
    "CHANGE_KINDS", "TEXT_KINDS", "DASH",
    "round3", "fine", "clock", "len_text", "span_text", "total_text", "pct", "pct_css",
    "snap_floor", "snap_nearest", "step_key", "visible_keys", "piece_valid", "fix_piece",
    "fit_view", "view_left", "should_refit", "zoom_span_text", "zoom_head_left", "can_zoom_in", "can_zoom_out",
    "pick_selected", "add_piece", "move_piece", "remove_piece", "lane_tip", "cut_class", "row_aria",
    "row_actions", "suggest_merge", "pieces_json", "pieces_from_json", "keep_key",
    "key_ignore", "key_piece", "autosave_kind", "autosave_event", "autosave_delay", "autosave_status",
    "autosave_fade_ms", "autosave_role", "autosave_busy", "autosave_note_key", "autosave_note_left",
    "autosave_target", "save_headers",
]

# ---------- Qt 那一半 ----------
# ⚠ `QRectF` 第 83 轮补的：`EditLane.paintEvent`（`:787`）画「一共几段」那行字用的是
# `drawText(QRectF(…), AlignCenter, …)`，`QtCore` 那行只 import 了 `QRect`。
# 少这一名的后果特别难看：`QRectF` 在 paintEvent 里抛 `NameError` → **抛穿 Qt 虚函数**
# → 不是 traceback 而是 `0xC0000005` 段错误（第 28 类坑），整个进程 exit 3221226505，
# 输出只剩 `Error calling Python override of QFrame::paintEvent()` 那一行。
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QLabel, QLineEdit, QMessageBox, QTextEdit, QWidget)

import qt_clips as CL  # 提示 / 无障碍文案照抄模板那一份（第 65 轮，规矩写在 `qt_clips.py` 第二节）
from qt_overview import _Themed


class _T2(_Themed, QFrame):
    """带 `colors()` 的 QFrame（第 40 轮那四个坑：凡是 apply_theme 里调 colors() 的基类都得是它）。"""


def _parent(parent):
    return parent if isinstance(parent, QWidget) else None


# ---------- 剪辑轨上那一段（模板 201–221 行）----------
class Cut(QWidget):
    """剪辑轨上的一段（`.rec-cut`）：一个序号 + 两个把手（左拖改起点、右拖改终点）。

    中间那块拖 = 整段平移；点一下 = 选中。移动超过 `LANE_CLICK` 像素才算拖（不然点一下会抖）。
    中间那块拖 = 整段平移；点一下 = 选中。移动超过 `LANE_CLICK` 像素才算拖。

    ⚠ 第 463 轮复查（P2 aria-label 面）：`_recordings_watch_merge.html` 3 条 aria-label
    ——上移/下移/取消选择（:72/:74/:76 三个 rec-edit-icon 按钮）。壳里那批是 row_aria
    （:360 up/down/del）顶着——读屏念「第 N 段往前挪/往后挪/删掉第 N 段」（aria-label
    等价，这条是复查）。
    """

    pressed = Signal(object)  # ("start" | "end" | "move", index, x)

    def __init__(self, parent=None, index=0, piece=(0.0, 0.0), selected=False, playing=False):
        QWidget.__init__(self, _parent(parent))
        self.setObjectName("evoRecCut")
        self._index = int(index)
        self._piece = [float(piece[0]), float(piece[1])]
        self._selected = bool(selected)
        self._playing = bool(playing)
        self._drag = None  # ("start"|"end"|"move", 按下的 x, 段原来的两端)
        self._down = None
        self._edge = "start"  # 键盘那一档：方向键挪哪一头（Shift 换到终点）
        self.setFixedHeight(28)
        #: ⚠ 第 189 轮：光标面——能拖的把手得是手型（同 _ZoomEvents :928 那族）
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⑫ 假按钮那一族：一段两个把手都是拖的，键盘一点办法没有
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"第 {self._index + 1} 段 · 左右方向键挪把手")
        #: ⚠ 第 302 轮：`_recordings_watch_edit_render.html:237-240` handle.setAttribute
        #: aria-valuemin/valuemax/valuenow/valuetext——网页读屏念「第 N 段起点 02:13」。
        #: 壳里 Cut 是 QWidget 自绘把手（两个 handle），补 accessibleDescription 报值
        #: （label 是 handle 那颗——起点 handle；valuetext 等价）
        #: ⚠ 第 302 轮：起点 handle（`handleStart`）——补起点值
        #: ⚠ 第 303 轮：终点 handle（`handleEnd`）——网页 `_recordings_watch_edit_render.html:242-244`
        #: handleEnd.setAttribute aria-valuemax/valuenow/valuetext「第 N 段终点 …」。
        #: 壳里 Cut 是 QWidget 自绘把手（一段两个 handle 画在一起），
        #: 起点终点拼一起报（valuetext 等价）
        #: ⚠ 第 302 轮：起点 handle（`handleStart`）——补起点值
        #: ⚠ 第 303 轮：终点 handle（`handleEnd`）——网页 `_recordings_watch_edit_render.html:242-244`
        #: handleEnd.setAttribute aria-valuemax/valuenow/valuetext「第 N 段终点 …」。
        #: 壳里 Cut 是 QWidget 自绘把手（一段两个 handle 画在一起），
        #: 起点终点拼一起报（valuetext 等价）
        #: ⚠ 第 304 轮：补 valuemin/valuemax + label（网页 handle 各有 5 个 aria）
        #: ——壳里把 min/max 拼进 desc：起点 0.00s 起点上限 max，终点下限 min 终点 dur
        #: ⚠ 第 311 轮：`_recordings_watch_edit.html:49/:53` rec-handle `role="slider"`
        #: ——网页读屏念「滑块，第 N 段起点 …s，终点 …s」。补「滑块，」前缀
        self.setAccessibleDescription(f"滑块，第 {self._index + 1} 段起点 {self._piece[0]:.2f}s，"
                                      f"终点 {self._piece[1]:.2f}s")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def index(self):
        return self._index

    def piece(self):
        return list(self._piece)

    def selected(self):
        return self._selected

    def playing(self):
        return self._playing

    def set_piece(self, piece, index=None):
        self._piece = [float(piece[0]), float(piece[1])]
        if index is not None:
            self._index = int(index)
        return self._piece

    def set_state(self, selected=None, playing=None):
        if selected is not None:
            self._selected = bool(selected)
        if playing is not None:
            self._playing = bool(playing)
        self.setProperty("selected", self._selected)
        self.setProperty("playing", self._playing)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        return self._selected

    def geometry_for(self, lo, hi, width):
        """几何位置（第 40 轮 `_preview` 那一族的 Qt 版：只更新几何和数字，不重建整条轨）。"""
        left = pct(lo, hi) / 100.0 * width
        right = pct(self._piece[1], hi) / 100.0 * width
        return QRect(int(left), 0, int(max(2.0, right - left)), self.height())

    def edge_at(self, x):
        """按下的 x 落在哪：左右各 LANE_EDGE 像素算把手，其余算整段平移。"""
        rect = self.geometry()
        if x - rect.left() <= LANE_EDGE:
            return "start"
        if rect.right() - x <= LANE_EDGE:
            return "end"
        return "move"

    def keyPressEvent(self, event):
        """左右方向键挪把手：一格约 1 秒（`STEP_PX` 像素 ÷ 这一轨的比例），
        加 Shift 挪终点。⑫ 假按钮那一族抓的就是它 —— 一段两个把手全靠拖，键盘没辙。"""
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self._edge = "end" if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else "start"
            step = -STEP_PX if event.key() == Qt.Key.Key_Left else STEP_PX
            rect = self.geometry()
            x = rect.left() + (rect.width() if self._edge == "end" else 0) + step
            # 第四个数是 `moved`：`_on_cut` 拿它区分「点一下」和「拖」，这里必然是拖
            self.pressed.emit((self._edge, self._index, x, STEP_PX * 2))
            return
        QWidget.keyPressEvent(self, event)

    def mousePressEvent(self, event):
        self._down = event.position()
        self._drag = (self.edge_at(event.position().x()), event.position().x(), list(self._piece))
        self.pressed.emit((self._drag[0], self._index, event.position().x()))

    def mouseMoveEvent(self, event):
        self.pressed.emit((self._drag[0] if self._drag else "move", self._index, event.position().x()))

    def mouseReleaseEvent(self, event):
        moved = 0.0
        if self._down is not None:
            moved = abs(event.position().x() - self._down.x())
        self._down = None
        self.pressed.emit((self._drag[0] if self._drag else "move", self._index, event.position().x(), moved))
        self._drag = None


class KeyframeMarks(QWidget):
    """放大条上那些关键帧刻度（`.rec-zoom-kfs`，模板 147–152 行）：窗口里超过 180 个就不画。"""

    def __init__(self, parent=None, keys=(), lo=0.0, hi=60.0):
        QWidget.__init__(self, _parent(parent))
        self.setObjectName("evoRecKfs")
        self._keys = list(keys)
        self._lo, self._hi = float(lo), float(hi)
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def count(self):
        return len(visible_keys(self._keys, self._lo, self._hi))

    def set_theme(self, colors):
        """`_Themed` 那个 `colors()` 是 `QFrame` 才有的（第 55 条坑），刻度是纯自绘 QWidget → 自己收一份。"""
        self._colors = dict(colors or {})
        self.update()
        return self

    def set_keys(self, keys=None, lo=None, hi=None):
        if keys is not None:
            self._keys = list(keys)
        if lo is not None:
            self._lo = float(lo)
        if hi is not None:
            self._hi = float(hi)
        self.update()
        return self.count()

    def paintEvent(self, event):
        got = visible_keys(self._keys, self._lo, self._hi)
        if not got or self._hi <= self._lo:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        pen = QPen(QColor(getattr(self, "_colors", {}).get("muted") or "#5a6070"))
        pen.setWidth(1)
        painter.setPen(pen)
        width = self.width()
        for key in got:
            x = (key - self._lo) / (self._hi - self._lo) * (width - 1)
            painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        painter.end()


class EditLane(_Themed, QFrame):
    """剪辑轨（`.rec-lane`）：整条是整局的长度，上面摆 N 段，还有一根跟着画面走的播放头。

    ⚠ 第 381 轮复查：`_recordings_watch_edit.html:16-55` 12 处 aria-hidden="true"——svg +
    rec-edit-no 缩放数字 + rec-wf-canvas 波形 + rec-handle-grip/tip 手柄握把。壳里 EditLane
    是 QFrame 手绘 paintEvent（波形/手柄/播放头全是画的），没有子控件读屏天然不念——
    aria-hidden 等价，这条是复查。

    ⚠ 第 396 轮复查：`_recordings_watch_edit_render.html:173-283` 4 处——svg :173（按钮图标）+
    rec-cut-edge start/end（:268/:269 切割线两端）+ rec-edit-no（:283 缩放数字）。壳里
    Cut 是 QWidget 自绘把手（两个 handle :302/:303 已收 valuetext）+ 缩放数字是 QLabel
    装饰字——aria-hidden 等价，这条是复查。
    Cut 是 QWidget 自绘把手（两个 handle :302/:303 已收 valuetext）+ 缩放
    装饰字——aria-hidden 等价，这条是复查。

    ⚠ 第 448 轮复查（P2 aria-label 面）：`_recordings_watch_edit.html` 9 条 aria-label
    壳侧对账——缩小/放大视野（:35/:37 → ZoomBar :1156/:1158）· 起点/终点 handle
    （:49/:53 → Cut 两个 handle 已收 valuetext/aria-valuenow）· 起点提前/推后、
    终点提前/推后（:66-73 → QToolButton 文字顶着）· 要剪的几段（:80 → :771 EDIT_LANE_ARIA）
    ——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    aria-hidden 等价，这条是复查。

    ⚠ 第 470 轮复查（P2 aria-label 面）：`_recordings_watch_edit_render.html` 2 条 aria-label
    壳侧对账——行按钮（:171 up/down/del → row_aria :360 顶着，463 轮已收）· 选中（:284
    rec-edit-range → :364 select 顶着）——壳侧 accessibleName/文字全顶着，读屏念名字
    （aria-label 等价）。
    """

    picked = Signal(int)  # 点了哪一段
    scrubbed = Signal(float)  # 播放头被拖到哪儿了（秒）
    asked_drag = Signal(str, int, float)  # ("start"|"end"|"move", 下标, 现在的秒)

    def __init__(self, parent=None, duration=0.0, keys=(), pieces=None, selected=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoRecLane")
        self._duration = float(duration or 0)
        self._keys = list(keys)
        self._pieces = [list(one) for one in (pieces or [])]
        self._selected = selected
        self._head = 0.0
        self._drag = None
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # ⚠ 第 65 轮：这一轨在网页那边是 `_recordings_watch_edit_drag.html` 一整个 JS 文件
        # （`:1` 那一段标题、`:27` 空白处拖拉），`qt_copy` 剥不掉 JS 注释、把它们当界面文字。
        # 壳里对的做法是挂到 `accessibleDescription`：读屏正好听到「这一轨能怎么拖」。
        self.setAccessibleDescription(CL.DRAG_NOTE_LANE + "；" + CL.DRAG_NOTE_NEW + "；" + CL.PREVIEW_NOTE_RENDER)
        # `recordings_watch.html:111` 那条 `<div class="rec-lane" role="region" aria-label="…">`：
        # 壳里原来只有 drag 那一片的说明，网页还有一句「剪辑轨：按住拖拉添加片段，点击片段选中微调」
        self.setAccessibleName(CL.EDIT_LANE_ARIA)
        # `:112` `.rec-lane-hint`（`aria-hidden`，读屏听上面那条）：一段都没有时在那儿说一句
        self.hint = QLabel(CL.EDIT_LANE_HINT, self)
        self.hint.setObjectName("evoRecLaneHint")
        # ⚠ PySide6 6.12：这个属性在 `Qt.WidgetAttribute` 上（`Qt.AttributeId` 那个名字没有）
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)   # 别拦着拖拉
        self.hint.setGeometry(10, 6, 400, 16)
        self.hint.hide()
        self.hint.setProperty("muted", True)

    def set_hint(self, on):
        """那段都没有的时候把 hint 露出来（`:112` 那个 `hidden`）。"""
        self.hint.setVisible(bool(on))
        return self.hint.isVisible()

    def duration(self):
        return self._duration

    def count(self):
        return len(self._pieces)

    def has_pieces(self):
        return bool(self._pieces)

    def head(self):
        return self._head

    def selected(self):
        return self._selected

    def set_duration(self, seconds, keys=None):
        self._duration = float(seconds or 0)
        if keys is not None:
            self._keys = list(keys)
        self.set_pieces(self._pieces, self._selected)
        return self._duration

    def set_pieces(self, pieces=None, selected=None):
        if pieces is not None:
            self._pieces = [list(one) for one in (pieces or [])]
        if selected is not None:
            self._selected = selected
        self._caches = []
        for index, piece in enumerate(self._pieces):
            cut = Cut(self, index, piece, selected == index, False)
            cut.pressed.connect(lambda pack: self._on_cut(*pack))
            cut.setGeometry(0, 0, 2, 28)
            cut.setToolTip(lane_tip(index, piece))
            cut.setProperty("selected", selected == index)
            cut.show()
            self._caches.append(cut)
        self.setProperty("has-pieces", bool(self._pieces))
        self.set_hint(not self._pieces)      # `recordings_watch.html:110` 那个 `hidden`
        self.layout_pieces()
        self.update()
        return len(self._pieces)

    def layout_pieces(self):
        width = self.width() or 1
        for index, cut in enumerate(self._caches):
            piece = self._pieces[index]
            left = pct(piece[0], self._duration) / 100.0 * width
            right = pct(piece[1], self._duration) / 100.0 * width
            cut.setGeometry(QRect(int(left), 0, int(max(2.0, right - left)), 28))

    def set_head(self, seconds):
        """播放头（模板 103–114 行那条线的等价物）。"""
        self._head = float(seconds or 0)
        self.update()
        return self._head

    def seconds_at(self, x):
        """轨道上某个 x → 第几秒（吸附不吸附由调用方决定）。"""
        if not self._duration:
            return 0.0
        width = self.width() or 1
        return max(0.0, min(self._duration, float(x) / width * self._duration))

    def _on_cut(self, edge, index, x, moved=None):
        self.picked.emit(index)
        if moved is not None and moved <= LANE_CLICK:
            return  # 点一下，不是拖
        self.asked_drag.emit(edge, index, self.seconds_at(x))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        colors = getattr(self, "_colors", {})
        painter.fillRect(self.rect(), QColor(colors.get("sunken") or "#15181d"))
        if not self._pieces:
            pen = QPen(QColor(colors.get("line") or "#2c313a"))
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawText(QRectF(6, 0, self.width() - 12, self.height()), Qt.AlignmentFlag.AlignCenter,
                             "在轨上拖拉选段（I 起点 · O 终点）")
        if self._duration:
            x = pct(self._head, self._duration) / 100.0 * self.width()
            pen = QPen(QColor(colors.get("accent") or "#e8a33d"))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        painter.end()


# ---------- 局部放大微调条（模板 129–200 行）----------
class _ZoomTrack(QWidget):
    """放大条那条轨道（`_recordings_watch_edit.html:44` `rec-zoom-wf` 那张 canvas）。

    ⚠ 第 384 轮复查：`recordings_watch.html:96-112` 14 处 aria-hidden="true"——svg 图标 +
    rec-mark-count 事件数 + rec-wf-canvas 波形 + rec-played 播放进度 + rec-gap 间隙 +
    rec-head-line 播放头。壳里那条轨道是 _ZoomTrack QWidget 手绘 paintEvent（波形/播放头/
    间隙全是画的），没有子控件读屏天然不念——aria-hidden 等价，这条是复查。

    第 138 轮：轨道底下垫一层音频峰值——网页 `paintTimelineTrack` 画的是选中那段
    `[lo..hi]` 的波形（`wf.data` 跟播放页那条轨道**同一份**，不另抽）。`segments`
    的内外分色和 `candidates` 热区两层不搬：壳里整段一种色（选中的就是当前段，
    没有「段内段外」可言），candidates 是识别模型跑过的产物、播放页那条路也没接。
    `bar` 是挂回来的 `ZoomBar`——视野 `[lo..hi]` 和总时长从它身上读。"""

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoRecZoomTrack")
        self.bar = None
        self._wf = None
        self.evs = None       # 底下那层事件点（第 154 轮；`ZoomBar` 挂上来，`resizeEvent` 跟着resize）

    def set_waveform(self, got):
        """`recording_waveform` 那份 dict（同 `EventLane.set_waveform` 的口径）。"""
        import base64

        peaks = None
        if isinstance(got, dict) and got.get("ok"):
            try:
                peaks = base64.b64decode(str(got.get("peaks") or ""))
            except (ValueError, TypeError):
                peaks = None
        self._wf = peaks or None
        self.update()
        return bool(self._wf)

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        #: 第 154 轮：事件点那层是挂在这条轨道上的自绘子控件——轨道一变尺寸它跟着变
        #: （轨道高锁 34、点占底下 10 像素；网页那边 `rec-zoom-evs` 就是绝对定位在底下）
        if self.evs is not None:
            self.evs.setGeometry(0, max(0, self.height() - 10), self.width(), 10)

    def paintEvent(self, event):
        peaks = self._wf
        bar = self.bar
        if not peaks or bar is None:
            return
        lo = float(bar._view.get("lo", 0.0))
        hi = float(bar._view.get("hi", 0.0))
        if hi <= lo:
            return
        from PySide6.QtGui import QColor, QPainter

        width, height = float(self.width()), float(self.height())
        painter = QPainter(self)
        painter.setOpacity(0.35)
        painter.setBrush(QColor(bar.colors().get("accent") or "#e8a33d"))
        painter.setPen(Qt.PenStyle.NoPen)
        total = len(peaks)
        step = 0.05            # 50ms 一桶——超长的桶步长翻倍过，这里按峰值列取最大，糙一点不影响看
        for x in range(0, int(width), 2):
            t_lo = lo + x / width * (hi - lo)
            t_hi = lo + (x + 2) / width * (hi - lo)
            b_lo = max(0, min(total - 1, int(t_lo / step)))
            b_hi = max(b_lo + 1, min(total, int(t_hi / step) + 1))
            peak = max(peaks[b_lo:b_hi])
            bar_h = peak / 255.0 * (height - 6)
            if bar_h >= 1:
                painter.drawRect(x, (height - bar_h) / 2, 1, bar_h)
        painter.end()


class _ZoomEvents(QWidget):
    """放大条轨道底下那排事件点（`_recordings_watch_edit.html:46` 那个 `rec-zoom-evs`）。

    第 154 轮：网页 `render.html:213-229` 给视野内每个事件摆一颗绝对定位的小按钮
    （`left: pos%`、`aria-label` 是「定位到 02:13 击倒」那句），点一下跳到那一秒
    （`drag.html:189-197` 那个 `jump(t, false)`）。壳里是一层自绘 overlay：点由
    `paintEvent` 画，点击命中最近那颗（8 像素以内），悬停时浮字跟着鼠标换「定位到 …」。
    贴在 34 像素高的轨道底下、占 10 像素。"""

    asked_seek = Signal(float)

    def __init__(self, parent=None, events=(), lo=0.0, hi=0.0):
        QWidget.__init__(self, _parent(parent))
        self.setObjectName("evoRecZoomEvs")
        self._events = [one for one in events if isinstance(one, dict)]
        self._lo, self._hi = float(lo), float(hi)
        self._colors = {}
        self._hover = -1
        self.setFixedHeight(10)
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAccessibleName(CL.EDIT_ZOOM_EV_ARIA + "（视野里的每个事件一颗点，点一下跳过去）")

    def label_of(self, one):
        """那颗点的说明——网页 `ev.label` 是事件行的 `textContent`；壳里用 text/detail，没有就拿种类名兜底。"""
        return str(one.get("text") or one.get("detail") or one.get("kind") or "")

    def visible(self):
        """视野里那些事件 [(下标, 0–1 比例)]（网页 `render.html:213` 那个 in-view 过滤）。"""
        out = []
        lo, hi = self._lo, self._hi
        if hi <= lo:
            return out
        for index, one in enumerate(self._events):
            moment = one.get("t")
            if not isinstance(moment, (int, float)) or moment < lo or moment > hi:
                continue
            out.append((index, (moment - lo) / (hi - lo)))
        return out

    def set_events(self, events=None, lo=None, hi=None):
        if events is not None:
            self._events = [one for one in events if isinstance(one, dict)]
        if lo is not None:
            self._lo = float(lo)
        if hi is not None:
            self._hi = float(hi)
        self._hover = -1
        self.setToolTip("")
        self.update()
        return len(self._events)

    def set_view(self, lo, hi):
        """`ZoomBar.set_view` 那一路：只换视野，点跟着挪位置。"""
        return self.set_events(None, lo, hi)

    def set_theme(self, colors):
        self._colors = dict(colors or {})
        self.update()
        return self

    def x_of(self, ratio):
        return float(ratio) * max(0, self.width() - 1)

    def nearest(self, x):
        """离这个 x 最近的那颗点（8 像素以内才算）：回下标，没有回 -1。"""
        best, best_dx = -1, 8.0
        for index, ratio in self.visible():
            delta = abs(self.x_of(ratio) - float(x))
            if delta < best_dx:
                best, best_dx = index, delta
        return best

    def seek_at(self, x):
        """点了这个 x：命中就跳到那一秒、回那个 t；没命中回 None（轨道底下还是把手拖拉的事）。"""
        index = self.nearest(x)
        if index < 0:
            return None
        moment = self._events[index].get("t")
        if not isinstance(moment, (int, float)):
            return None
        self.asked_seek.emit(float(moment))
        return float(moment)

    def mousePressEvent(self, event):
        if self.seek_at(event.position().x()) is None:
            event.ignore()          # 没命中：让给轨道底下那条，那是把手拖拉的事

    def mouseMoveEvent(self, event):
        index = self.nearest(event.position().x())
        if index != self._hover:
            self._hover = index
            self.update()
        if index >= 0:
            self.setToolTip(CL.EDIT_ZOOM_EV_ARIA + " " + self.label_of(self._events[index]))
            #: ⚠ 第 300 轮：`_recordings_watch_edit_render.html:225` dot.setAttribute("aria-label")
            #: ——网页读屏念「定位到 02:13 击倒」。壳里 setToolTip 已同步，
            #: 再补 accessibleDescription（aria-label 等价）
            self.setAccessibleDescription(CL.EDIT_ZOOM_EV_ARIA + " " + self.label_of(self._events[index]))
        else:
            self.setToolTip("")

    def leaveEvent(self, event):
        self._hover = -1
        self.setToolTip("")
        self.update()
        QWidget.leaveEvent(self, event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        height = float(self.height())
        for index, ratio in self.visible():
            size = 8.0 if index == self._hover else 6.0
            left = self.x_of(ratio)
            painter.setOpacity(1.0 if index == self._hover else 0.8)
            painter.setBrush(QColor(self._colors.get("accent") or "#e8a33d"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(left - size / 2, (height - size) / 2, size, size), size / 2, size / 2)
        painter.end()


class ZoomBar(_Themed, QFrame):
    """选中那段的局部放大条：序号 + 第几段 + 区间 + 时长 + 视野 −/+ + 试看这段 + 轨道两个把手 + 三个刻度。"""

    asked_zoom = Signal(int)  # −1 缩小、1 放大
    asked_play = Signal()
    asked_handle = Signal(str, float)  # ("start"|"end", 现在的秒)
    asked_seek = Signal(float)  # 点了轨道底下那个事件点（第 154 轮）：跳到那一秒

    def __init__(self, parent=None, piece=None, view=None, duration=0.0, keys=()):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoRecZoom")
        self._piece = list(piece) if piece else None
        self._view = dict(view or {"lo": 0.0, "hi": VIEW_SPAN, "factor": 1.0})
        self._duration = float(duration or 0)
        self._keys = list(keys)
        self._drag = None
        #: ⚠ 第 199 轮：方向键微调上一个碰过的把手（默认 start）。
        #: web 的 handleKeyNudge（`_recordings_watch_edit_drag.html:205`）是
        #: handleStart/handleEnd 两个 DOM 各自收 keydown；壳里一根条画两个把手，
        #: 用「最后碰过的那个」当键盘目标 ≒ 焦点在哪把手上
        self._last_edge = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.no = QLabel("1")
        self.no.setObjectName("evoRecZoomNo")
        head.addWidget(self.no, 0)
        self.label = QLabel("第 1 段")
        self.label.setObjectName("evoRecZoomLabel")
        head.addWidget(self.label, 0)
        self.range = QLabel("")
        self.range.setObjectName("evoRecZoomRange")
        head.addWidget(self.range, 0)
        self.len = QLabel("")
        self.len.setObjectName("evoRecZoomLen")
        head.addWidget(self.len, 0)
        #: ⚠ 第 214 轮：`:32` 那个 `#rec-zoom-wf-status`（role=status +
        #: aria-live="polite"）——波形还在生成时显示「波形生成中…」，平时收着。
        #: 网页 `render.html:81` `onWaveformStatus`：`st !== "loading"` 就 hidden。
        self.wf_status = QLabel("波形生成中…")
        self.wf_status.setObjectName("evoRecZoomWfStatus")
        self.wf_status.setAccessibleName("波形状态")
        self.wf_status.setVisible(False)
        head.addWidget(self.wf_status, 0)
        head.addStretch(1)
        self.out = QLabel("−")
        self.out.setObjectName("evoRecZoomStep")
        head.addWidget(self.out, 0)
        self.span_label = QLabel("整局")
        self.span_label.setObjectName("evoRecZoomSpan")
        head.addWidget(self.span_label, 0)
        self.in_ = QLabel("+")
        self.in_.setObjectName("evoRecZoomStep")
        head.addWidget(self.in_, 0)
        self.play = QLabel("试看这段")
        self.play.setObjectName("evoRecZoomPlay")
        head.addWidget(self.play, 0)
        box.addLayout(head)
        # 轨道
        self.track = _ZoomTrack(self)     # 第 138 轮：轨道自带波形层（`rec-zoom-wf` 那张 canvas）
        self.track.setObjectName("evoRecZoomTrack")
        self.track.bar = self             # 视野从 ZoomBar 身上读（`_ZoomTrack.paintEvent`）
        self.track.setFixedHeight(34)
        self.track.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.marks = KeyframeMarks(self.track, self._keys, self._view["lo"], self._view["hi"])
        self.marks.setGeometry(0, 0, 1, 6)
        self.marks.setAccessibleDescription(CL.RENDER_NOTE_TICKS + "；" + CL.RENDER_NOTE_FLOOR
                                            + CL.RENDER_NOTE_FLOOR_TAIL)      # render `:147` `:49`
        #: 第 154 轮：轨道底下那排事件点（`render.html:213-229`）——网页是一排绝对定位的
        #: 小按钮，壳里是挂在轨道上的自绘 overlay（`_ZoomEvents`，点一下跳到那一秒）
        self.evs = _ZoomEvents(self.track, (), self._view["lo"], self._view["hi"])
        self.evs.setGeometry(0, 24, 1, 10)
        self.evs.asked_seek.connect(self.asked_seek.emit)
        self.track.evs = self.evs          # `_ZoomTrack.resizeEvent` 跟着它 resize
        box.addWidget(self.track)
        # ⚠ 第 65 轮：放大条这一整块把模板四片脚本里说它的注释挂满 ——
        # `drag.html:101` 怎么拖、`:171` 点空白跳到哪儿、`:177` 把手键盘微调、
        # `:34` `:36` 那两个 title + aria-label、`:46` 那两个把手的 title、`render.html:15` 它是什么。
        self.setAccessibleDescription("放大条：拖动把手改起点终点；左/右方向键微调上一个碰过的把手，加 Shift 一次 5 秒；" + CL.DRAG_NOTE_ZOOM + "；" + CL.RENDER_NOTE_ZOOM_ELS
                                      + "；" + CL.RENDER_NOTE_DRAG)
        self.out.setToolTip(CL.EDIT_ZOOM_STEP[0][2])          # `:34` title="缩小视野（显示更长时间）"
        self.out.setAccessibleName(CL.EDIT_ZOOM_STEP[0][3])   # `:34` aria-label="缩小微调条视野"
        self.in_.setToolTip(CL.EDIT_ZOOM_STEP[1][2])          # `:36`
        self.in_.setAccessibleName(CL.EDIT_ZOOM_STEP[1][3])
        self.play.setToolTip(CL.EDIT_ZOOM_PLAY)               # `:37` 试看这段
        self.play.setAccessibleName(CL.EDIT_ZOOM_PLAY)
        self.track.setToolTip(CL.DRAG_NOTE_JUMP)              # `:171`
        #: ⚠ 第 191 轮：tooltip 是鼠标专属——读屏不念。同一句话进 aria
        self.track.setAccessibleName("放大条")
        # `:46` 按住拖动可平移整段 + `:47` `:51` 两个把手的 title/aria-label + `:177` 键盘微调
        self.track.setAccessibleDescription(
            CL.EDIT_BODY_TITLE + "；" + CL.EDIT_HANDLE_TITLE["start"] + "；" + CL.EDIT_HANDLE_TITLE["end"]
            + "；" + CL.EDIT_HANDLE_TIPS["start"] + "；" + CL.EDIT_HANDLE_TIPS["end"] + "；" + CL.DRAG_NOTE_KEYS
            + "；" + CL.DRAG_NOTE_JUMP)  # ⚠ 第 500 轮：原来 :1183 那句被这次调用覆盖，合并进来
        self.lo_label = QLabel("")
        self.lo_label.setObjectName("evoRecZoomLo")
        self.mid_label = QLabel("")
        self.mid_label.setObjectName("evoRecZoomMid")
        self.hi_label = QLabel("")
        self.hi_label.setObjectName("evoRecZoomHi")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self.lo_label, 0)
        row.addStretch(1)
        row.addWidget(self.mid_label, 0)
        row.addStretch(1)
        row.addWidget(self.hi_label, 0)
        box.addLayout(row)
        self.out.mousePressEvent = lambda event: self.asked_zoom.emit(-1)
        self.in_.mousePressEvent = lambda event: self.asked_zoom.emit(1)
        self.play.mousePressEvent = lambda event: self.asked_play.emit()
        self.track.mousePressEvent = lambda event: self._on_track(event)
        self.track.mouseMoveEvent = lambda event: self._on_track(event)
        self.set_view(self._view, self._piece)

    def span_len(self):
        """视野宽度。不叫 span() —— 实例属性 `self.span` 是个 QLabel，方法同名会被它盖掉（第 34 条坑第五次）。"""
        return self._view["hi"] - self._view["lo"]

    def set_waveform(self, got):
        """第 138 轮：轨道那层波形——跟播放页那条轨道**同一份**（网页 `wf.data`
        两边共用，`_recordings_watch_edit_render.html:63-75` 也是喂这一份）。"""
        #: ⚠ 第 214 轮：`:32` 那条 status——loading 就亮，其余收（网页
        #: `onWaveformStatus` 同一个口径）。
        self.wf_status.setVisible((got or {}).get("status") == "loading")
        return self.track.set_waveform(got)

    def set_events(self, events=None):
        """第 154 轮：事件点那一批（`view["events"]` 那份 `[{t, kind, text…}]`）。"""
        return self.evs.set_events(events)

    def view(self):
        return dict(self._view)

    def can_in(self):
        return bool(self._piece) and can_zoom_in(self.span_len(), self._piece)

    def can_out(self):
        return can_zoom_out(self.span_len(), self._duration)

    def playing_text(self, on=False):
        return "停止试看" if on else "试看这段"

    def set_view(self, view=None, piece=None):
        if piece is not None:
            self._piece = list(piece)
        if view is not None:
            self._view = dict(view)
        lo, hi = self._view["lo"], self._view["hi"]
        span = max(0.1, hi - lo)
        piece = self._piece or [lo, hi]
        self.no.setText(str(self._view.get("n", 1)))
        self.label.setText(f"第 {self._view.get('n', 1)} 段")
        self.range.setText(span_text(piece))
        self.len.setText(len_text(piece))
        self.span_label.setText(zoom_span_text(span, self._duration))
        self.lo_label.setText(fine(lo))
        self.mid_label.setText(fine((lo + hi) / 2))
        self.hi_label.setText(fine(hi))
        self.out.setProperty("disabled", not self.can_out())
        self.in_.setProperty("disabled", not self.can_in())
        self.marks.set_keys(None, lo, hi)
        self.evs.set_view(lo, hi)          # 第 154 轮：事件点跟着视野挪
        return span

    def seconds_at(self, x):
        if not (self._view["hi"] > self._view["lo"]):
            return 0.0
        return self._view["lo"] + max(0.0, min(1.0, float(x) / (self.track.width() or 1))) * self.span_len()

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.no, self.label, self.range, self.len, self.span_label):
            widget.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        for widget in (self.out, self.in_):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.play.setStyleSheet(f"color: {colors['accent'] or '#e8a33d'}; font-size: 11px;")
        for widget in (self.lo_label, self.mid_label, self.hi_label):
            widget.setStyleSheet(f"color: {colors['muted']}; font-size: 9px;")
        self.marks.set_theme(colors)
        self.evs.set_theme(colors)         # 第 154 轮：事件点跟轨道同一颗 accent
        return self

    def keyPressEvent(self, event):
        """方向键微调把手：左/右挪上一个碰过的（默认 start），Shift 一次 5 秒。
        起点吸关键帧、终点不吸——钳制在 `EditPanel._on_handle` 那条路里做，
        语义照搬网页 `handleKeyNudge`（`drag.html:205`）。"""
        if event.key() not in (Qt.Key.Key_Left, Qt.Key.Key_Right) or not self._piece:
            QWidget.keyPressEvent(self, event)
            return
        piece = list(self._piece)
        edge = self._last_edge if self._last_edge in ("start", "end") else "start"
        big = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        step = -1 if event.key() == Qt.Key.Key_Left else 1
        if edge == "start":
            #: 网页小步 = stepKey（下一个关键帧），大步 = snapNearest(±5s)；
            #: max_val 给松的（piece[1]），真钳制 _on_handle 用 self._min 再做一遍
            if big:
                target = snap_nearest(self._keys, piece[0] + step * 5.0, piece[1])
            else:
                target = step_key(self._keys, piece[0], step, piece[1])
        else:
            target = piece[1] + step * (5.0 if big else 0.5)
        self.asked_handle.emit(edge, round3(target))
        event.accept()

    def handle_at(self, x):
        """按下的 x 离哪个把手近：start / end（模板 152 行往后那两个把手那一套）。"""
        if not self._piece:
            return "start"
        pos = self.seconds_at(x)
        return "start" if abs(pos - self._piece[0]) <= abs(pos - self._piece[1]) else "end"

    def _on_track(self, event):
        pos = self.seconds_at(event.position().x())
        if self._drag is None:
            self._drag = self.handle_at(event.position().x())
            self._last_edge = self._drag
            self.asked_handle.emit(self._drag, pos)
        else:
            self.asked_handle.emit(self._drag, pos)


# ---------- 列表那一行（模板 223–235 行）----------
class PieceRow(_Themed, QFrame):
    """一段一行：序号 + 区间（点了选中）+ 时长 + 四个图标（试看 / 前挪 / 后挪 / 删）。"""

    asked = Signal(str)  # select / play / up / down / del

    def __init__(self, parent=None, index=0, piece=(0.0, 0.0), count=1, selected=False, playing=False):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoRecPiece")
        self._index = int(index)
        self._piece = list(piece)
        self._count = int(count)
        self._selected = bool(selected)
        self._playing = bool(playing)
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 4, 8, 4)
        box.setSpacing(8)
        self.no = QLabel(str(index + 1))
        self.no.setObjectName("evoRecPieceNo")
        box.addWidget(self.no, 0)
        self.range = QLabel(span_text(piece))
        self.range.setObjectName("evoRecPieceRange")
        #: ⚠ 第 206 轮：web `:284` 那颗 select 按钮的 aria-label（选中第 N 段，…，在微调条中编辑）
        self.range.setAccessibleName(row_aria(index, count, piece)[0]["select"])
        box.addWidget(self.range, 0)
        self.len = QLabel(len_text(piece))
        self.len.setObjectName("evoRecPieceLen")
        box.addWidget(self.len, 0)
        box.addStretch(1)
        self.acts = {}
        for act, _disabled in row_actions(index, count):
            label, disabled = row_aria(index, count, piece)[0][act], row_actions(index, count)
            widget = QLabel(dict(label[2:]) if isinstance(label, tuple) else "")
            del widget, label, disabled
            self.acts[act] = None
        self.acts = {}
        for act, disabled in ((a, d) for a, d in row_actions(index, count)):
            text = {"play": "▶", "up": "↑", "down": "↓", "del": "✕"}[act]
            widget = QLabel(text)
            widget.setObjectName("evoRecPieceAct")
            widget.setToolTip(row_aria(index, count, piece)[0][act])
            #: ⚠ 第 206 轮：web `:287` iconButton 的 aria-label——QLabel 没有
            #: 读屏名，显式挂上（跟 tooltip 同一句）
            widget.setAccessibleName(row_aria(index, count, piece)[0][act])
            widget.setProperty("disabled", bool(disabled))
            widget.mousePressEvent = lambda event, which=act: self.asked.emit(which)
            box.addWidget(widget, 0)
            self.acts[act] = widget
        self.setProperty("selected", selected)
        self.setProperty("playing", playing)

    def index(self):
        return self._index

    def range_text(self):
        return self.range.text()

    def len_text(self):
        return self.len.text()

    def disabled(self, act):
        widget = self.acts.get(act)
        return bool(widget and widget.property("disabled"))

    def set_row(self, index=None, piece=None, count=None, selected=None, playing=None):
        if index is not None:
            self._index = int(index)
        if piece is not None:
            self._piece = list(piece)
        if count is not None:
            self._count = int(count)
        self.no.setText(str(self._index + 1))
        self.range.setText(span_text(self._piece))
        self.len.setText(len_text(self._piece))
        for act, disabled in row_actions(self._index, self._count):
            widget = self.acts.get(act)
            if widget is not None:
                widget.setProperty("disabled", bool(disabled))
                tip = row_aria(self._index, self._count, self._piece)[0][act]
                widget.setToolTip(tip)
                widget.setAccessibleName(tip)   # ⚠ 第 206 轮：同上
        return self.range_text()

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.no, self.range, self.len):
            widget.setStyleSheet(f"color: {colors['text']}; font-size: 11px;")
        for widget in self.acts.values():
            if widget is not None:
                widget.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class EditPanel(_Themed, QFrame):
    """整个「快速剪辑」面板（`_recordings_watch_edit.html` 93 行 + 那四片脚本的行为）。

    ⚠ 第 395 轮复查：`_recordings_watch_merge.html:69-77` 4 处 aria-hidden="true"——
    rec-edit-no 缩放数字（:69）+ svg 14 ×3（:73/:75/:77 合并那几颗按钮上的图标）。
    壳里那几颗是 IconBtn QToolButton setText(glyph) 手搓字形 + accessibleName（报语义），
    缩放数字是 QLabel 装饰字（381 收 EditLane 同款）——aria-hidden 等价，这条是复查。
    """

    asked_export = Signal(str)  # pieces 那个 JSON
    asked_seek = Signal(float)  # 放大条上点了事件点（第 154 轮）：跳到那一秒

    def __init__(self, parent=None, view=None):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoRecEdit")
        view = dict(view or {})
        self._duration = float(view.get("duration") or 0)
        self._keys = list(view.get("keyframes") or [])
        self._suggested = [list(one) for one in (view.get("suggested") or [])]
        self._max = int(view.get("max_pieces") or EDIT_MAX_PIECES)
        self._min = float(view.get("min_seconds") or EDIT_MIN_SECONDS)
        self._pieces = [list(one) for one in (view.get("pieces") or [])]
        self._selected = view.get("selected")
        #: 第 154 轮：事件点（`qt_recordings_watch._build_editor` 把 `item.events` 塞进 view）
        self._events = [one for one in (view.get("events") or []) if isinstance(one, dict)]
        self._preview = None
        self._error = ""
        self._status = ""
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(8)
        # 标题那一排
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        self.title = QLabel(CL.EDIT_TITLE)
        self.title.setObjectName("evoRecTitle")
        head.addWidget(self.title, 0)
        # `:12` 那一行说明（`.rec-edit-help`）：文案在 `qt_clips.EDIT_HELP`，第 65 轮拆过
        self.help = QLabel(CL.EDIT_HELP)
        self.help.setObjectName("evoRecHelp")
        self.help.setWordWrap(True)
        head.addWidget(self.help, 1)
        self.add_btn = QLabel("+ 加一段")
        self.add_btn.setObjectName("evoRecBtn")
        self.add_btn.setToolTip(CL.EDIT_ADD_TEXT)            # `:17` 那个按钮写的是「添加当前片段」
        self.add_btn.setAccessibleName(CL.EDIT_ADD_TEXT)
        head.addWidget(self.add_btn, 0)
        self.suggest_btn = QLabel("")
        self.suggest_btn.setObjectName("evoRecSuggest")
        head.addWidget(self.suggest_btn, 0)
        self.total = QLabel("")
        self.total.setObjectName("evoRecTotal")
        head.addWidget(self.total, 0)
        box.addLayout(head)
        # 微调条
        self.zoom = ZoomBar(self, None, {"lo": 0.0, "hi": self._duration or VIEW_SPAN, "factor": 1.0},
                            self._duration, self._keys)
        self.zoom.set_events(self._events)      # 第 154 轮：轨道底下那排点
        self.zoom.hide()
        box.addWidget(self.zoom)
        # 剪辑轨
        self.lane = EditLane(self, self._duration, self._keys, self._pieces, self._selected)
        box.addWidget(self.lane)
        # 起 / 止 / 试看 / 清 / 导出（模板 `:60-86` 那两排按钮，`title=` 全照抄进 tooltip）
        # ⚠ 套一层 QFrame：这一排是个 `QHBoxLayout`，布局本身没有 accessibleName，
        #   `drag.html:201`「放大 / 缩小 & 试看 & 单点微调按钮」得有个控件挂。
        tools_frame = QFrame(self)
        tools_frame.setObjectName("evoRecTools")
        tools_frame.setAccessibleDescription(CL.DRAG_NOTE_NUDGE)
        tools = QHBoxLayout(tools_frame)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(8)
        self.tools = {}
        # `:66` `:72` 那两个 `title=` 在 `qt_clips.EDIT_NUDGE_BUTTONS` 里（连 `aria-keyshortcuts`）
        #: ⚠ 第 130 轮：`clear` 那颗的浮字从「清空」换成「**清空已选片段**」——
        #: 上游 #293 那批把 `confirm()` 换成 `window.evoConfirm({title: "清空已选片段", …})`
        #: （`_recordings_watch_edit_keys.html:64`），浮字和确认框标题同一句 ⇒ 照抄
        tips = {"in": CL.EDIT_NUDGE_BUTTONS["start"][1][2], "out": CL.EDIT_NUDGE_BUTTONS["end"][1][2],
                "preview": CL.PREVIEW_SOLO + " / " + CL.PREVIEW_ALL,     # `:111` single 那一句
                "clear": CL.EDIT_CLEAR_TITLE, "export": CL.EDIT_EXPORT_TEXT}
        for act, text in (("in", "起点 I"), ("out", "终点 O"), ("preview", "预览"), ("clear", "清空"), ("export", "导出")):
            widget = QLabel(text)
            widget.setObjectName("evoRecTool")
            widget.setToolTip(tips[act])
            widget.setAccessibleDescription(CL.PREVIEW_NOTE_KEYS)        # `:75` 快捷键 I / O 那一段
            widget.mousePressEvent = lambda event, which=act: self.act(which)
            tools.addWidget(widget, 0)
            self.tools[act] = widget
        #: ⚠ 第 197 轮：tooltip 喊「快捷键 I」/「快捷键 O」、aria-keyshortcuts 也写着——
        #: 但 `Key_I`/`Key_O` 全 code/ 零处理！网页那边 preview.html 是 document 级
        #: keydown（全局），壳里只接了按钮那条路。QShortcut 缺省 WindowShortcut：
        #: 窗口有焦点就活 ≒ document 级；guard 挡住输入框里打字（网页查 e.target）
        self._sc_in = QShortcut(QKeySequence(Qt.Key.Key_I), self)
        self._sc_in.activated.connect(lambda: self._key_act("in"))
        self._sc_out = QShortcut(QKeySequence(Qt.Key.Key_O), self)
        self._sc_out.activated.connect(lambda: self._key_act("out"))
        # `:63` 那个 `confirm("清空挑好的 N 段吗？")`：只在点的时候问（`act()` 是键盘和测试那条路）
        self.tools["clear"].mousePressEvent = lambda event: self.clear(ask=len(self._pieces) > 1)
        tools.addStretch(1)
        box.addWidget(tools_frame)
        # 列表（`:78` 那个 `<ol aria-label="要剪的几段（按这个顺序接起来）">`）
        # ⚠ 同样套一层 QFrame：`self.list_box` 是个布局，`aria-label` 那句得挂到控件上。
        list_frame = QFrame(self)
        list_frame.setObjectName("evoRecList")
        list_frame.setAccessibleName(CL.EDIT_LIST_LABEL)
        list_frame.setAccessibleDescription(CL.RENDER_NOTE_A11Y)          # render `:179`
        self.list_box = QVBoxLayout(list_frame)
        self.list_box.setContentsMargins(0, 0, 0, 0)
        self.list_box.setSpacing(2)
        box.addWidget(list_frame)
        self.empty = QLabel(CL.EDIT_EMPTY_TEXT)                           # `:79`
        self.empty.setObjectName("evoRecEmpty")
        box.addWidget(self.empty)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(8)
        self.status = QLabel("")
        self.status.setObjectName("evoRecStatus")
        foot.addWidget(self.status, 1)
        self.error = QLabel("")
        self.error.setObjectName("evoRecError")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.error.setAccessibleName("剪辑错误")
        foot.addWidget(self.error, 0)
        box.addLayout(foot)
        self.rows = []
        self.zoom.asked_zoom.connect(self.step_view)
        self.zoom.asked_handle.connect(self._on_handle)
        self.zoom.asked_seek.connect(self.asked_seek.emit)      # 第 154 轮：事件点 → 跳
        self.lane.picked.connect(self.select)
        self.lane.asked_drag.connect(self._on_lane_drag)
        self.suggest_btn.mousePressEvent = lambda event: self.suggest()
        self.add_btn.mousePressEvent = lambda event: self.act("add")
        # ⚠ 第 65 轮：整块面板 = `_recordings_watch_edit_render.html:1` 那句标题注释
        self.setAccessibleDescription(CL.RENDER_HEAD)
        self.set_view(view)

    # ---- 状态 ----
    def count(self):
        return len(self._pieces)

    def selected(self):
        return self._selected

    def status_text(self):
        return self._status

    def error_text(self):
        return self._error

    def total_text(self):
        return self.total.text()

    def can_add(self):
        return len(self._pieces) < self._max

    def say(self, text):
        self._status = str(text or "")
        self.status.setText(self._status)
        return self._status

    def fail(self, text=""):
        self._error = str(text or "")
        self.error.setText(self._error)
        self.error.setVisible(bool(self._error))
        return self._error

    def set_events(self, events=None):
        """第 154 轮：事件点——`view["events"]` 那一批（`[{t, kind, text…}]`）。"""
        if events is not None:
            self._events = [one for one in events if isinstance(one, dict)]
        self.zoom.set_events(self._events)
        return len(self._events)

    def set_view(self, view=None):
        got = dict(view or {})
        if got.get("keyframes") is not None:
            self._keys = list(got["keyframes"])
        if got.get("suggested") is not None:
            self._suggested = [list(one) for one in got["suggested"]]
        if got.get("pieces") is not None:
            self._pieces = [list(one) for one in got["pieces"]]
        if got.get("events") is not None:
            self.set_events(got["events"])
        self.suggest_btn.setText(f"把这局的高光加进来（{len(self._suggested)}）" if self._suggested else "")
        self.suggest_btn.setVisible(bool(self._suggested))
        self.lane.set_duration(self._duration, self._keys)
        return self.render()

    def render(self):
        """模板 244–250 行那个 render()：先修 selected，再画轨、微调条、列表。"""
        self._selected = pick_selected(self._pieces, self._selected)
        self.lane.set_pieces(self._pieces, self._selected)
        # 微调条
        piece = self._pieces[self._selected] if self._selected is not None else None
        if piece and self._duration:
            self._view = fit_view(piece, self._duration, self.zoom.view(), keep_factor=self.zoom is not None)
            self.zoom._view["n"] = self._selected + 1
            self.zoom.set_view(self._view, piece)
            self.zoom.setVisible(True)
        else:
            self.zoom.setVisible(False)
        # 列表
        for row in self.rows:
            row.setParent(None)
        self.rows = []
        for index, one in enumerate(self._pieces):
            row = PieceRow(self, index, one, len(self._pieces), self._selected == index, False)
            row.asked.connect(lambda act, at=index: self._on_row(act, at))
            self.list_box.addWidget(row)
            self.rows.append(row)
        self.empty.setVisible(not self._pieces)
        self.total.setText(total_text(self._pieces))
        for act in ("preview", "clear", "export"):
            self.tools[act].setProperty("disabled", not self._pieces)
        self.add_btn.setProperty("disabled", not self.can_add())
        self.suggest_btn.setProperty("disabled", not self.can_add())
        return len(self._pieces)

    def _key_act(self, what):
        """I / O 快捷键那条路（第 197 轮）：输入框聚焦时不开火——网页那边查
        `e.target.tagName`，壳里等价物是 focusWidget 是不是 QLineEdit/QTextEdit。
        """
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            return None
        return self.act(what)

    # ---- 动作 ----
    def act(self, what):
        if what == "add":
            return self.add_piece()
        if what == "in":
            return self.set_in()
        if what == "out":
            return self.set_out()
        if what == "clear":
            return self.clear()
        if what == "export":
            #: ⚠ 第 124 轮：走 `CL.press_busy()`（模板 `base.html:603-611` 那段 `[data-busy]`
            #: 的壳里版：禁掉 + `aria-busy` + 换字，回来换回去）
            def _export():
                self.asked_export.emit(pieces_json(self._pieces))
                return self._pieces

            return CL.press_busy(self.tools.get("export"), CL.EDIT_EXPORT_BUSY, _export)
        return self.preview()

    def add_piece(self, piece=None):
        piece = list(piece or (self.lane.head(), self.lane.head() + max(self._min, 5.0)))
        fixed = fix_piece(piece, self._duration, self._keys, min_seconds=self._min)
        if fixed is None:
            return self.fail("这段太短了（每段至少 " + f"{self._min:g}" + " 秒）")
        index = add_piece(self._pieces, fixed, self._max)
        if index is None:
            return self.fail(f"最多 {self._max} 段")
        self._selected = index
        self.say(CL.PREVIEW_ADDED.format(len(self._pieces), fine(fixed[0]), fine(fixed[1])))   # `:63`
        self.fail("")
        return self.render()

    def set_in(self, seconds=None):
        """I 键：把选中那段的起点挪到播放头（吸附关键帧）。

        ⚠ 第 65 轮说法改成模板 `preview.html:90` `:94` 那两句原文（壳里原来自己写的
        「起点太靠后了」在网页那边没有）。
        """
        if self._selected is None:
            return None
        raw = self.lane.head() if seconds is None else seconds
        value = snap_floor(self._keys, raw)
        piece = self._pieces[self._selected]
        if float(piece[1]) - value < self._min:
            return self.fail(f"{CL.PREVIEW_IN_BAD} {self._min:g} 秒）")     # `:90`
        piece[0] = round3(value)
        # `:94` 吸附过就在后面补一句「（已吸附关键帧）」
        self.say(CL.PREVIEW_IN_DONE.format(self._selected + 1, fine(value))
                 + (CL.PREVIEW_SNAPPED if raw - value > 0.05 else ""))
        self.fail("")
        return self.render()

    def set_out(self, seconds=None):
        """O 键：把选中那段的终点挪到播放头。"""
        if self._selected is None:
            return self.fail(CL.PREVIEW_NO_PIECE)                          # `:101`
        value = snap_floor(self._keys, self.lane.head() if seconds is None else seconds)
        piece = self._pieces[self._selected]
        if value - float(piece[0]) < self._min:
            return self.fail(f"{CL.PREVIEW_OUT_BAD} {self._min:g} 秒）")     # `:103`
        piece[1] = round3(value)
        self.say(CL.PREVIEW_OUT_DONE.format(self._selected + 1, fine(value)))   # `:107`
        self.fail("")
        return self.render()

    def clear(self, ask=False):
        """清空。`ask=True` 是点那颗按钮那条路：多于一段先问一句（模板 `:63`）。

        ⚠ 问句不放 `act("clear")` 里 —— offscreen 下 `QMessageBox` 是模态的，
        测试和键盘走 `act()` 那条不会被拦住，只有真点才问。
        """
        if ask and len(self._pieces) > 1:
            answer = QMessageBox.question(self, CL.EDIT_CLEAR_TEXT, CL.clear_confirm(len(self._pieces)),
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.Yes)
            if answer != QMessageBox.StandardButton.Yes:
                return self._pieces
        self._pieces = []
        self._selected = None
        return self.render()

    def suggest(self):
        added = suggest_merge(self._pieces, self._suggested, self._max)
        self._selected = pick_selected(self._pieces, len(self._pieces) - 1 if added else self._selected)
        self.say(CL.KEYS_SUGGEST_DONE.format(added) if added else CL.KEYS_SUGGEST_SAME)   # `keys.html:57`
        return self.render()

    def select(self, index):
        if not (0 <= int(index) < len(self._pieces)):
            return self._selected
        self._selected = int(index)
        return self.render()

    def step_view(self, direction):
        """视野 ±（模板 152 行往后那一族）。"""
        span = self.zoom.span_len()
        piece = self._pieces[self._selected] if self._selected is not None else None
        if direction > 0 and not self.zoom.can_in():
            return span
        if direction < 0 and not self.zoom.can_out():
            return span
        factor = max(0.25, min(4.0, (0.75 if direction > 0 else 1.333) * (self.zoom.view().get("factor") or 1.0)))
        view = fit_view(piece, self._duration, dict(self.zoom.view(), factor=factor), True) if piece else self.zoom.view()
        view["n"] = (self._selected or 0) + 1
        self.zoom.set_view(view, piece)
        return self.zoom.span_len()

    def preview(self, index=None, single=False):
        """试看这一段（模板 143 行那个按钮换文字）。"""
        if index is None:
            index = self._selected
        if self._preview and self._preview.get("i") == index:
            self._preview = None
        else:
            self._preview = {"i": index, "single": single}
            # `preview.html:119`：single=true 只放这一段，false 从第 i 段起一段接一段放
            self.say(CL.PREVIEW_SOLO_PLAY.format(int(index) + 1) if single
                     else CL.PREVIEW_ALL_PLAY.format(int(index) + 1, len(self._pieces)))
        self.zoom.play.setText(self.zoom.playing_text(bool(self._preview and self._preview.get("single"))))
        return self._preview

    def stop_preview(self, done=False):
        """停下来。

        `done=True` 是**放完了**那一路（模板 `preview.html:136`
        `say(wasSingle ? "试看完了" : "预览完了")`）—— 第 124 轮补的那一句。"""
        was_single = bool(self._preview and self._preview.get("single"))
        self._preview = None
        self.zoom.play.setText("试看这段")
        if done:
            self.say(CL.PREVIEW_DONE_SOLO if was_single else CL.PREVIEW_DONE_ALL)
        return self._preview

    def _on_row(self, act, index):
        if act == "select":
            return self.select(index)
        if act == "play":
            return self.preview(index, single=True)
        if act == "up":
            self._selected = move_piece(self._pieces, index, -1, self._selected)
            return self.render()
        if act == "down":
            self._selected = move_piece(self._pieces, index, 1, self._selected)
            return self.render()
        self._selected = remove_piece(self._pieces, index, self._selected)
        return self.render()

    def _on_lane_drag(self, edge, index, seconds):
        if edge == "move":
            return self.select(index)
        self._on_handle(edge, seconds)

    def _on_handle(self, edge, seconds):
        """拖微调条那两个把手（模板 `activeDrag` 那一族）：起点吸附关键帧、终点不吸。"""
        if self._selected is None:
            return None
        piece = self._pieces[self._selected]
        if edge == "start":
            value = snap_nearest(self._keys, seconds, float(piece[1]) - self._min)
            if float(piece[1]) - value < self._min:
                return self.fail(f"{CL.DRAG_TOO_SHORT} {self._min:g} 秒）")   # `drag.html:84`
            piece[0] = round3(value)
        else:
            value = snap_floor(self._keys, seconds)
            if value - float(piece[0]) < self._min:
                return self.fail(f"{CL.DRAG_TOO_SHORT} {self._min:g} 秒）")   # `drag.html:84`
            piece[1] = round3(value)
        self.fail("")
        self.lane.set_pieces(self._pieces, self._selected)
        view = self.zoom.view()
        if should_refit(piece, self._duration, view):
            view = fit_view(piece, self._duration, view, True)
            view["n"] = (self._selected or 0) + 1
        self.zoom.set_view(view, piece)
        return self.zoom.view()

    def apply_theme(self):
        colors = self.colors()
        for widget in (self.title, self.total):
            widget.setStyleSheet(f"color: {colors['text']}; font-size: 12px; font-weight: 600;")
        self.help.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.status.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.lane.hint.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.error.setStyleSheet(f"color: {colors.get('bad') or '#e05c5c'}; font-size: 10px;")
        self.empty.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for row in self.rows:
            row.apply_theme()
        return self


# ---------- 改了就存（_autosave_js 79 行）----------
class AutosaveForm(_Themed, QFrame):
    """带 `data-autosave` 的表单（设置页、账户页共用）：下拉框改了 0.3 秒后存、打字的框粘贴/回车/失焦存，
    结果写在那一行下面 —— 存好了绿字 2.6 秒后消失、没存上红字留着、框里还是填的。"""

    asked_save = Signal(str)  # 那个字段的 id（真接的时候 POST 过去）
    asked_note = Signal(dict)  # sessionStorage 那条要带给下一页的

    def __init__(self, parent=None, kind="select-one", field="setting", busy_ms=0):
        QFrame.__init__(self, _parent(parent))
        self.setObjectName("evoAutosave")
        self._kind = kind or "select-one"
        self._field = field or ""
        self._pending = None
        self._fade = None
        self._delay = autosave_delay(self._kind)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 2)
        box.setSpacing(6)
        self.note = QLabel("")
        self.note.setObjectName("evoAutosaveNote")
        self.note.setWordWrap(True)
        # ⚠ 第 108 轮：`_note_kind` 原来只在 `busy()` / 那句 `say()` 里写，`__init__` 里没有。
        # `note_kind()` 一上来就读它 → `_Themed.set_theme()` 往下每一个都 `apply_theme()`
        # （新加的那条路）撞上刚建好还没填过的这一支 → `AttributeError`（`nine.py` 抓图抓出来的）
        self._note_kind = ""
        box.addWidget(self.note, 1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(max(1, self._delay))
        self.timer.timeout.connect(self._flush)
        self.fade = QTimer(self)
        self.fade.setSingleShot(True)
        self.fade.timeout.connect(lambda: self.note.setText(""))

    def kind(self):
        return self._kind

    def delay(self):
        return self._delay

    def note_text(self):
        return self.note.text()

    def note_kind(self):
        return self._note_kind

    def busy(self):
        """等得久（核对 CDK 那种）先写这句。"""
        self.note.setText(autosave_busy())
        self._note_kind = "busy"
        return self.note_text()

    def say(self, text="", ok=True):
        got = autosave_status(self._kind, ok, text)
        self._note_kind = got["kind"]
        self.note.setText(got["text"])
        self.note.setProperty("kind", got["kind"])
        self.fade.start(autosave_fade_ms(got["kind"]) or AUTOSAVE_FADE)
        return self.note_text()

    def changed(self, kind=None, event="change", fire=True):
        """控件那边改了（`editChanged` / `itemChanged` / `toggled` 那几个信号都往这儿转）。

        ⚠ `fire=False` 是**填进去的那一下**（`SettingRow.set_row` 建好下拉以后那一句）。
        第 100 轮以前那里也是光一句 `note.changed()`，注释写着「刚填进去不算改」，
        可它把 `_pending` 置上了、300 ms 那个表也起了 —— 300 ms 后
        `_flush()` → `save()` → `asked_save` → `pressed.emit` → `press()` →
        `_press_resolution` → `fill(collect())` → 那一行重建一遍 → 又 arm 一遍
        → **300 ms 一圈转到底**，每圈把九栏的行全 `deleteLater` 重建一次，
        `tests/test_qt_complete.py` 跑到用户对象句柄耗尽
        （`QEventDispatcherWin32::registerTimer: Failed to create a timer` 刷屏、20 分钟不完）。
        `faulthandler` 那一次的栈就是这一圈：
        `pump → _flush → save → <lambda> → press → _press_resolution → fill → _fill → fill`。
        """
        got = kind or self._kind
        if not autosave_event(event, got):
            return None
        if not fire:
            self._pending = None
            self.timer.stop()
            return None
        if autosave_delay(got):
            self._pending = True
            self.timer.start(autosave_delay(got))
            return "pending"
        return self.save()

    def save(self):
        self.timer.stop()
        self.asked_save.emit(self._field)
        return self._field

    def _flush(self):
        """防抖到点了：把攒着那一次存出去（模板那句「下拉框改了 0.3 秒后存」）。"""
        if not self._pending:
            return None
        self._pending = None
        return self.save()

    def take_note(self, stored):
        """跳页回来：把 sessionStorage 那条结果写回那一行（模板 22–24 行）。"""
        got = autosave_note_left(stored)
        if not got:
            return None
        return self.say(got["text"], ok=got["kind"] != "error")

    def apply_theme(self):
        colors = self.colors()
        error = self.note_kind() == "error"
        self.note.setStyleSheet(f"color: {'#e05c5c' if error else (colors.get('good') or '#5cb87a')}; font-size: 10px;")
        return self


def attach_rec_edit(page, view=None):
    """把快速剪辑那块挂到一个已经建好的播放页上（谁挂谁留引用）。"""
    panel = EditPanel(_parent(page), view)
    if isinstance(page, QWidget):
        page.edit_panel = panel
        page._rec_edit = panel
    return {"panel": panel, "lane": panel.lane, "zoom": panel.zoom}


__all__ += ["_T2", "Cut", "KeyframeMarks", "EditLane", "ZoomBar", "PieceRow", "EditPanel", "AutosaveForm",
            "attach_rec_edit"]
