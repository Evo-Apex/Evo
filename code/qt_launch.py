# -*- coding: utf-8 -*-
"""启动项那一页的四个片（第 38 轮，阶段 4 收尾）。

| 片 | 行 | 是什么 |
|---|---|---|
| `_tools_launch_dialogs.html` | 91 | **真模板**：两个 `<dialog>`（分享我的方案 3 个 part、投稿启动项 2 个 part） |
| `_tools_launch_pick_script.html` | 270 | **JS**（Jinja 只 1 行）：点一下装进框、同组「选一个」互相替换、记在 `localStorage` 的 `evo-launch` |
| `_tools_launch_copy_script.html` | 312 | **JS**（Jinja 5 行）：「自己配」「抄作业」两栏，抄作业那栏第一次打开才联网问 |
| `_tools_launch_tips_script.html` | 243 | **JS**（Jinja 4 行）：「非官方」投稿、点赞点踩、删自己投的 |

三个 `_script` 跟第 33 轮的 `_recordings_watch_edit_*` 一样是**脚本片段**——它们做的那三件事在 Qt 这边变成
信号和槽，模板本身阶段 7 就死。这一轮把它们的**行为逻辑**（不是照搬 JS）搬成纯函数。

2026-12-02 用户定的那句原话：「像买菜一样，想要什么点什么，最后装在一个框里」。规矩：

- **拼命令**：按页面上的顺序拼好的一整行，再接选上的「非官方」（按选的先后），最后接「自己加」
- **同组「选一个」**（窗口模式、配音……）互相替换，靠 `data-set`
- **要填数字的**（锁帧、分辨率……）选上以后下面出现输入框，数字不对时**不装进框**、写明原因
- **选了什么记在这台电脑上**（`localStorage` 的 `evo-launch`），下次打开还在；读不到就从空的开始。非官方的连
  启动项一起记（`tips: [{id, args}]`），列表读不到时照样拼得出来
- **方案名先审后发**：审过之前大家看到的是「昵称 的方案」，匿名的是「方案 #编号」
- **玩家写的字一律当纯文字**（模板那边是 `textContent`）

启动项那 6 个字符集校验：`ARGS = /^[+-][A-Za-z0-9_.=+\\- ]*[A-Za-z0-9_]$/`（跟 `community.js` 的
`ARGS_CHARS` 同一套）——以 `+` 或 `-` 开头、中间只能有英文字母数字和 `+ - _ . =` 和空格、**最后一个是字母或
数字**。
"""

import re

from launch_options import WHERE  # noqa: E402  右栏「贴到哪儿」两行（`launch_options.py:18`）

# ---------- 一、那几个上限和字 ----------
STORAGE_KEY = "evo-launch"
ARGS_MAX_DEFAULT = 120
EFFECT_MAX_DEFAULT = 120
EFFECT_MIN_DEFAULT = 4
NAME_MAX_DEFAULT = 40
PER_ACCOUNT_DEFAULT = 10
TIPS_PER_ACCOUNT_DEFAULT = 3
ARGS_HINT = "以 + 或 - 开头，只能有英文字母、数字和 + - _ . ="
IMPORT_TITLE = "导入已有启动项"
BASKET_TITLE = "已选 {n} 项"
WHERE_TITLE = "贴到哪儿"
IMPORT_PLACEHOLDER = "从 Steam 或 EA App 复制的启动项"
IMPORT_BTN = "导入并替换当前选择"
IMPORT_UNDO = "撤销导入"
ERR_IMPORT_EMPTY = "请粘贴要导入的启动项"
ERR_IMPORT_ONE_LINE = "启动项须为一行文字，最多 2000 字符"
ERR_IMPORT_QUOTE = "请检查启动项的引号有没有闭合"
IMPORT_OK = "已导入 {n} 项。"
IMPORT_EXTRA = "含自定义或冲突参数，整行已放到「自己加」。"
ARGS_PATTERN = r"^[+-][A-Za-z0-9_.=+\- ]*[A-Za-z0-9]$"
ARGS_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-_=. "  # community.js 的 ARGS_CHARS
# （那边写的是 `A-Za-z0-9`，那是给正则引擎读的字符类；这里要的是真集合，所以逐个列出来）
VOTE_VALUES = ("1", "-1", "0")
TAB_MINE = "mine"
TAB_COPY = "copy"
TABS = (TAB_MINE, TAB_COPY)
PART_SIGNED_OUT = "signed-out"
PART_EMPTY = "empty"
PART_READY = "ready"
SHARE_PARTS = (PART_SIGNED_OUT, PART_EMPTY, PART_READY)
TIP_PARTS = (PART_SIGNED_OUT, PART_READY)
SHARE_TITLE = "分享我的方案"
TIP_TITLE = "投稿启动项"
#: `_tools_launch_copy.html:7` 那条 `.lo-copy-note`（抄作业一栏顶上的说明）
COPY_NOTE = "别的玩家分享的方案：点「抄作业」就复制好，也换进「自己配」里，还能再改。"
SIGNED_ANON = "匿名"
SIGNED_YES = "署名"
SIGNED_ANON_DESC = "不显示你是谁"
#: ⚠ 第 123 轮 `--min 4` 那条（`_tools_launch_dialogs.html:38`）：两个 `.choice` 各带一句
#: `.choice-desc` —— 匿名那句壳里有（`SIGNED_ANON_DESC`），**署名那句整个没有**：
#: 「显示你的 Evo 账户昵称」+ 有昵称时后面挂「「沐星」」
SIGNED_YES_DESC = "显示你的 Evo 账户昵称"
#: 有昵称的时候后面挂那一句（`_tools_launch_dialogs.html:38` 那个 `{% if nickname %}`）
SIGNED_YES_TAIL = "「{nick}」"
SHARE_HINT = "方案名要等开发者审核过才公开；在那之前大家看到的是「昵称 的方案」，匿名的是「方案 #编号」。"
TIP_DESC = ("正式清单里没有的启动项，写清楚它有什么效果。开发者审核过才会出现在「非官方」里，由大家点赞点踩；"
            "投稿不署名。每人最多 {per} 条。")
EMPTY_DESC = ("先在「自己配」里选好正式清单里的启动项（要填的数字填对），再来分享。"
              "「非官方」的不能分享。")
SIGNED_OUT_DESC = "登录 Evo 账户以后才能分享方案、点赞、点踩。看和抄别人的方案不用登录。"
TIP_SIGNED_OUT_DESC = ("登录 Evo 账户以后才能投稿、点赞、点踩。看「非官方」里的启动项、把它们装进框里不用登录。")
ERR_EMPTY = "启动项和效果说明都要写"
ERR_SHARE_EMPTY = "先在「自己配」里选好启动项（数字要填对）再分享"
ERR_VOTE = "格式不对"
SHARE_CHIPS = "分享这些（共 {n} 项）"
ANON_PRESET = "方案 #{id}"
SIGNED_PRESET = "{nick} 的方案"
PRESET_FALLBACK = "（没读到名字）"


# ---------- 二、启动项那串字符 ----------
def is_args(text):
    """模板 8 行那个 `ARGS` 正则：以 `+` / `-` 开头，中间只能有那些字符，最后一个是字母或数字。"""
    got = str(text or "").strip()
    if not got:
        return False
    return re.match(ARGS_PATTERN, got) is not None


def args_error(text):
    return "" if is_args(text) else ARGS_HINT


def args_chars_ok(text):
    """`community.js` 的 `ARGS_CHARS` 那套（逐字符判，跟 `is_args` 一起用）。"""
    return not (set(str(text or "")) - set(ARGS_CHARS))  # 集合判；`in` 那个是子串判，会放过 


def clean_words(text):
    """`submit_tip` 那两处 `" ".join(request.form.get(x, "").split())`：压掉多余的空白。"""
    return " ".join(str(text or "").split())


# ---------- 三、方案里那几项（_items 那个）----------
def items_payload(raw, known=None):
    """页面传来的方案：只留清单里的项，数字转成整数（服务器还会再按白名单查一遍）。

    `known` 是 `{id: {"fields": (...)}}`。**任何一项不认识、或数字转不动 → 整份返回 `None`**（不是跳过那项）。
    """
    import json

    try:
        got = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return None
    index = known if known is not None else {}
    out = []
    for one in got if isinstance(got, list) else []:
        item = index.get(one.get("id")) if isinstance(one, dict) else None
        if item is None:
            return None
        values = {}
        for field in item.get("fields", ()):
            try:
                values[field["key"]] = int(str((one.get("values") or {}).get(field["key"])).strip())
            except (TypeError, ValueError):
                return None
        out.append({"id": item.get("id") or one.get("id"), "values": values})
    return out or None


def labels_of(entries):
    """`_labels()`：`{id: {"label", "args", "keys"}}`，脚本把方案里的项写成名字用。"""
    out = {}
    for entry in entries or []:
        item = entry[2] if isinstance(entry, tuple) and len(entry) > 2 else entry
        out[item["id"]] = {"label": item.get("label") or "", "args": item.get("args") or "",
                           "keys": [field["key"] for field in item.get("fields", ())]}
    return out


def field_value(value, field):
    """要填数字的那格：转整数 + 卡 min / max。返回 `(ok, 值, 那句原因)`。"""
    raw = str(value if value is not None else "").strip()
    if not raw:
        return False, None, f"{field.get('label') or ''}要填"
    try:
        got = int(raw)
    except ValueError:
        return False, None, "要填整数"
    low, high = field.get("min"), field.get("max")
    if low is not None and got < low:
        return False, got, f"至少 {low}"
    if high is not None and got > high:
        return False, got, f"最多 {high}"
    return True, got, ""


def item_ready(item):
    """一项齐不齐（有 fields 就都要能填对）。"""
    values = item.get("values") or {}
    for field in item.get("fields", ()):
        ok, _, _ = field_value(values.get(field["key"]), field)
        if not ok:
            return False
    return True


# ---------- 四、拼那一整行 ----------
def cmd_line(order, chosen, tips=None, extra=""):
    """按页面上的顺序拼（`order` 是 id 顺序），再接选上的「非官方」（按选的先后），最后接「自己加」。

    `chosen` 是 `{id: values}`；`tips` 是 `[{args}, …]`。"""
    parts = []
    for id_ in order or []:
        one = (chosen or {}).get(id_)
        if one is None:
            continue
        text = one.get("args") if isinstance(one, dict) and one.get("args") else str(one)
        for chunk in str(text or "").split():
            parts.append(chunk)
    for tip in tips or []:
        text = tip.get("args") if isinstance(tip, dict) else str(tip)
        for chunk in str(text or "").split():
            parts.append(chunk)
    for chunk in str(extra or "").split():
        parts.append(chunk)
    return " ".join(parts)


_FIELD_RE = re.compile(r"\{(\w+)\}")  # `+fps_max {fps}` 那种占位符（`launch_options.py` 的 FIELD）


# 引号内保留空格（JS 那句 `(?:[^\s"]|"(?:\\.|[^"\\])*"|\\")+/g`）
_WORD_RE = re.compile(r'(?:[^\s"]|"(?:\\.|[^"\\])*"|\\")+')


def parse_launch(line, entries=()):
    """一整行启动项 → `{on: [id, …], fields: {id: {key: 值}}, extra: 剩下的词}`（第 113 轮）。

    `_tools_launch_pick_script.html:149` 那个 `parseLaunch()` 的壳里版：「导入已有启动项」
    那一格粘贴一行文字、反着认出是哪几项（`:204` 那个 `importForm` submit → `launch.import`）。
    归一化后对不上 → `None`（网页那句「请检查启动项的引号有没有闭合」）；放不进清单的词
    **按原顺序**留在 `extra`（网页 `:200` 整行塞进「自己加」那一格）。
    `entries` 是 `launch_options.entries()` 那批 `(组 id, 选一个的组 id, 项 dict)`。
    ⚠ 长参数优先匹配（JS `:157` 那句 `.sort((a, b) => b.words.length - a.words.length)`）：
    `+mat_letterbox_aspect_min 1.0` 不能先被 `+mat_minimize_on_alt_tab` 吃掉。

    ⚠ 第 113 轮抓图抓出来的：壳里「自己配」那一栏只有 `LaunchItem` 那些勾 + `CmdBox` +
    `TipsList`，模板 `_tools_launch_mine.html:15-28` 那个「导入已有启动项」`<details>` 整个没有，
    右栏也缺「已选 N 项」「撤销导入」「贴到哪儿」三块（`:72-105` 那个 `<aside class="card lo-basket">`）。"""
    text = str(line or "")
    words = _WORD_RE.findall(text)
    if " ".join(" ".join(words).split()) != " ".join(text.split()):
        return None
    rest = list(words)
    counts = {}
    parts = []
    table = []
    for group_id, set_id, item in entries or ():
        got = item if isinstance(item, dict) else {}
        id_ = str(got.get("id") or "")
        args = str(got.get("args") or "")
        if not id_ or not args:
            continue
        table.append({"id": id_, "set": set_id or "", "words": args.split(),
                      "fields": {str(f.get("key")): f for f in (got.get("fields") or ())}})
    table.sort(key=lambda row: -len(row["words"]))
    pos = 0
    while pos < len(rest):
        values, hit = {}, None
        for row in table:
            got = {}
            if all(_match_word(rest, pos + i, word, row["fields"], got)
                   for i, word in enumerate(row["words"])):
                hit = row
                values = got
                break
        key = hit["set"] if (hit and hit["set"]) else (hit["id"] if hit else None)
        counts[key] = counts.get(key, 0) + 1 if key else counts.get(key, 0) + 1
        parts.append((hit, key, values))
        pos += len(hit["words"]) if hit else 1
    if any(part[0] is None or counts[part[1]] > 1 for part in parts):
        # 「遇到未识别的写法时保留整行，避免把某个已识别的参数移到原有冲突项前面」（JS `:183`）
        return {"on": [], "fields": {}, "extra": text}
    on, fields = [], {}
    for hit, _key, values in parts:
        on.append(hit["id"])
        fields[hit["id"]] = dict(values)
    return {"on": on, "fields": fields, "extra": ""}


def _match_word(words, pos, word, fields, got):
    """一个词对上了没有：`{fps}` 那种要填数字的看 `fields`（JS `:164-169`）。回 `got` 就地记值。"""
    if pos >= len(words):
        return False
    value = words[pos]
    if word[0] != "{":
        return value == word
    key = word[1:-1]
    field = fields.get(key) or {}
    if not re.fullmatch(r"\d+", value):
        return False
    low, high = field.get("min"), field.get("max")
    if low is not None and int(value) < int(low):
        return False
    if high is not None and int(value) > int(high):
        return False
    got[key] = int(value)
    return True


def pick_group(chosen, id_, set_id):
    """同一组「选一个」互相替换（`data-set`）：返回 `(chosen, 被换掉的那个 id 或 None)`。"""
    got = dict(chosen or {})
    dropped = None
    for key, value in list(got.items()):
        if isinstance(value, dict) and set_id and value.get("set") == set_id and key != id_:
            dropped = key
            del got[key]
    # 选的那个自己也要在（同组里被换掉的才是 dropped）
    if id_ and set_id and id_ not in got:
        got[id_] = {"set": set_id}
    return got, dropped


def toggle_pick(chosen, id_, on):
    """点一下装进框、再点一下拿出来（`aria-pressed` 那个）。"""
    got = dict(chosen or {})
    if on:
        got.pop(id_, None)
    return got, on


def count_text(chosen, tips=None, extra=""):
    """`lo-count` 那个数：正式的 + 非官方的 +「自己加」。"""
    return len(chosen or {}) + len(tips or []) + (1 if str(extra or "").strip() else 0)


# ---------- 五、EvoLaunch 那个 localStorage 的等价物 ----------
def launch_state(raw):
    """`localStorage` 里那坨 JSON → `{picked: {…}, extra: "", tips: [{id, args}]}`。读不了就回空的。"""
    import json

    if isinstance(raw, dict):
        got = raw
    else:
        try:
            got = json.loads(str(raw or ""))
        except (TypeError, ValueError):
            return {"picked": {}, "extra": "", "tips": []}
    if not isinstance(got, dict):
        return {"picked": {}, "extra": "", "tips": []}
    picked = got.get("picked") if isinstance(got.get("picked"), dict) else {}
    tips = got.get("tips") if isinstance(got.get("tips"), list) else []
    return {"picked": picked, "extra": str(got.get("extra") or ""),
            "tips": [one if isinstance(one, dict) else {"args": str(one)} for one in tips]}


def dump_state(state):
    got = launch_state(state)
    return {"picked": got["picked"], "extra": got["extra"], "tips": got["tips"]}


def state_tips_args(state):
    return [one.get("args") for one in launch_state(state)["tips"] if one.get("args")]


#: 记在这台电脑上那个文件（网页是 `localStorage` 的 `evo-launch`）。
#: 名字沿用 `qt_tools.PICK_FILE`：第 82 轮换页之前那一半自己存过它，
#: 老文件是 `{"picked": [id, …], "values": {…}}` 那个形状，`launch_state()`
#: 看到 `picked` 不是 dict 就当空的 —— 读得动、不会炸，只是从空的开始
LAUNCH_FILE = "launch_pick.json"


def pick_path():
    try:
        import paths

        return paths.DATA_DIR / LAUNCH_FILE
    except Exception:  # noqa: BLE001  连 `paths` 都没有（测试里裸建）就不记
        return None


def load_launch():
    """`{picked: {id: {args, set}}, extra: "", tips: [{args}]}`；读不出来当空的。"""
    import json

    path = pick_path()
    if path is None or not path.is_file():
        return {"picked": {}, "extra": "", "tips": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {"picked": {}, "extra": "", "tips": []}
    return launch_state(raw)


def save_launch(state):
    """存不进去也不影响用（返回 False，页面照常用）。"""
    import json

    path = pick_path()
    if path is None:
        return False
    got = dump_state(state)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
        return True
    except OSError:
        return False


# ---------- 六、两个弹窗那几个 part ----------
def share_part(signed_in, ready):
    """分享那个弹窗：没登录 → `signed-out`；登录了没选好 → `empty`；其余 `ready`。"""
    if not signed_in:
        return PART_SIGNED_OUT
    return PART_READY if ready else PART_EMPTY


def tip_part(signed_in):
    return PART_SIGNED_OUT if not signed_in else PART_READY


def part_desc(part, per=0):
    return {PART_SIGNED_OUT: SIGNED_OUT_DESC, PART_EMPTY: EMPTY_DESC, PART_READY: ""}[part] if part != PART_READY \
        else ""


def share_texts(items, name_max=NAME_MAX_DEFAULT, nickname="", count=None):
    got = list(items or [])
    return {"title": SHARE_TITLE, "n": len(got) if count is None else int(count),
            "chips": SHARE_CHIPS.format(n=len(got) if count is None else int(count)),
            "name_max": int(name_max), "len": f"{0}/{int(name_max)}",
            "hint": SHARE_HINT, "signed": [SIGNED_ANON, SIGNED_YES],
            #: ⚠ 第 123 轮：模板两个 `.choice-desc` —— 匿名那句「不显示你是谁」、
            #: 署名那句「显示你的 Evo 账户昵称「沐星」」。以前第二个只塞了昵称本身
            "signed_desc": [SIGNED_ANON_DESC,
                            SIGNED_YES_DESC + (SIGNED_YES_TAIL.format(nick=nickname) if nickname else "")],
            "go": "分享", "cancel": "取消"}


def name_left(name, name_max=NAME_MAX_DEFAULT):
    return max(0, int(name_max) - len(str(name or "")))


def name_len_text(name, name_max=NAME_MAX_DEFAULT):
    return f"{len(str(name or ''))}/{int(name_max)}"


def name_error(name, name_max=NAME_MAX_DEFAULT, blocked=None):
    """方案名：最长 `name_max` 个字、不能撞黑名单。"""
    got = str(name or "").strip()
    if len(got) > int(name_max):
        return f"方案名最多 {int(name_max)} 个字"
    key = str(got).lower()
    for bad in blocked or []:
        if key == str(bad).lower():
            return "这个名字不能用了"
    return ""


def tip_texts(args_max=ARGS_MAX_DEFAULT, effect_max=EFFECT_MAX_DEFAULT, per=TIPS_PER_ACCOUNT_DEFAULT):
    return {"title": TIP_TITLE, "desc": TIP_DESC.format(per=int(per)),
            "args_max": int(args_max), "effect_max": int(effect_max),
            "args_len": f"0/{int(args_max)}", "effect_len": f"0/{int(effect_max)}",
            "args_hint": ARGS_HINT, "go": "投稿", "cancel": "取消"}


def submit_error(args, effect, effect_min=None):
    """`submit_tip` 那一句：两个都要写；启动项还得过那个正则；效果说明别太短。"""
    if not clean_words(args) or not clean_words(effect):
        return ERR_EMPTY
    if not is_args(args):
        return args_error(args)
    low = EFFECT_MIN_DEFAULT if effect_min is None else int(effect_min)
    if len(clean_words(effect)) < low:
        return f"效果说明至少 {low} 个字"
    return ""


# ---------- 七、投票和方案名 ----------
def vote_value(raw):
    """`tip_act` / `act` 那个 `value not in ("1", "-1", "0")`。"""
    return str(raw) if str(raw) in VOTE_VALUES else None


def next_vote(current, value):
    """点赞点踩：再点一下取消（自己那次和它一样 → 回 `0`）。"""
    return 0 if str(current) == str(value) else int(value)


def can_vote(one, me=None):
    """登录了、而且不是自己投的才能投。"""
    got = one or {}
    mine_id = (me or {}).get("id") or (me or {}).get("account_id")
    return bool(mine_id) and str(got.get("by")) == str(mine_id)


def can_delete(one, me=None):
    got = one or {}
    mine_id = (me or {}).get("id") or (me or {}).get("account_id")
    return bool(mine_id) and str(got.get("by")) == str(mine_id)


def vote_text(up, down):
    return f"👍 {int(up or 0)}  👎 {int(down or 0)}"


def preset_name(preset, nickname=""):
    """方案名先审后发：审过之前显示自动起的名字。"""
    got = preset or {}
    if got.get("name"):
        return str(got["name"])
    if got.get("signed") and nickname:
        return SIGNED_PRESET.format(nick=nickname)
    return ANON_PRESET.format(id=got.get("id") or 0)


def is_approved(preset):
    got = preset or {}
    return bool(got.get("approved") or got.get("name"))


def preset_line(preset, entries=None):
    """一个方案拼成命令行（`_tools_launch_copy.html` 那个「抄这一行」）。

    返回 `(命令行, order)`：`order` 是那份方案的 id 顺序，`cmd_line` 第一个参数就是它。
    `entries` 是 `launch_options.entries()` 那 19 个三元组 —— 方案里存的是 id，
    真正的 `+args` 得回清单里查。清单里没有的（对方改了、或清单换了）按 id 原样算。"""
    import launch_options

    labels = labels_of(entries if entries is not None else launch_options.entries())
    chosen, order = {}, []
    for one in (preset or {}).get("items") or []:
        id_ = str(one.get("id") or "")
        if not id_:
            continue
        info = labels.get(id_) or {}
        args = str(info.get("args") or id_).strip()
        values = one.get("values") or {}
        tail = " ".join(f"+{key} {int(value)}" for key, value in values.items() if str(value).strip() != "")
        chosen[id_] = {"args": f"{args} {tail}".strip(), "set": info.get("set") or ""}
        order.append(id_)
    return cmd_line(order, chosen), order


def share_chosen(items, entries=None):
    """分享弹窗那一坨 `[{"id", "values"}]` → `(命令行, order)`。

    ⚠ **第 108 轮**：`ShareDialog._refresh()` 原来直接把 `{id: values}` 塞给 `cmd_line()`，
    而 `cmd_line()` 要的 `chosen` 是 `{id: {"args": …, "set": …}}` —— 认不出来就
    `str(one)` 兜底，于是预览那一格打的是 `{'fps': '144'}` 这种字典字面量。
    和 `preset_line()` 同一套算法：回清单里查真正的 `+args`，数字拼在后面。"""
    import launch_options

    labels = labels_of(entries if entries is not None else launch_options.entries())
    chosen, order = {}, []
    for one in items or []:
        got = one if isinstance(one, dict) else {}
        id_ = str(got.get("id") or "")
        if not id_:
            continue
        info = labels.get(id_) or {}
        args = str(info.get("args") or id_).strip()
        values = got.get("values") or {}
        tail = " ".join(f"+{key} {value}" for key, value in values.items() if str(value).strip() != "")
        chosen[id_] = {"args": f"{args} {tail}".strip(), "set": info.get("set") or ""}
        order.append(id_)
    return cmd_line(order, chosen), order


def limits(per=PER_ACCOUNT_DEFAULT, tips=TIPS_PER_ACCOUNT_DEFAULT, name=NAME_MAX_DEFAULT,
           args=ARGS_MAX_DEFAULT, effect=ARGS_MAX_DEFAULT, effect_min=EFFECT_MIN_DEFAULT):
    return {"per": int(per), "tips": int(tips), "name_max": int(name), "args_max": int(args),
            "effect_max": int(effect), "effect_min": int(effect_min)}


# ---------- 八、真取 ----------
def live_presets(sort="hot", force=False):
    try:
        import community

        return community.presets(sort, force=force)
    except Exception:  # noqa: BLE001
        return []


def live_tips(force=False):
    try:
        import community

        return community.tips(force=force)
    except Exception:  # noqa: BLE001
        return []


def live_mine():
    try:
        import community

        return community.mine()
    except Exception:  # noqa: BLE001
        return None


def live_submit_tip(args, effect):
    try:
        import community

        return community.submit_tip(clean_words(args), clean_words(effect))
    except Exception:  # noqa: BLE001
        return None


def live_vote_tip(tip_id, value):
    try:
        import community

        return community.vote_tip(int(tip_id), int(value))
    except Exception:  # noqa: BLE001
        return None


def live_delete_tip(tip_id):
    try:
        import community

        community.delete_tip(int(tip_id))
        return True
    except Exception:  # noqa: BLE001
        return False


def live_share(name, items, signed):
    try:
        import community

        return community.share(name, signed, items)
    except Exception:  # noqa: BLE001
        return None


def live_presets_of():
    try:
        import launch_options

        return list(launch_options.entries())
    except Exception:  # noqa: BLE001
        return []


__all__ = ["STORAGE_KEY", "ARGS_MAX_DEFAULT", "EFFECT_MAX_DEFAULT", "EFFECT_MIN_DEFAULT", "NAME_MAX_DEFAULT",
           "PER_ACCOUNT_DEFAULT", "TIPS_PER_ACCOUNT_DEFAULT", "ARGS_HINT", "ARGS_PATTERN", "ARGS_CHARS", "VOTE_VALUES", "TABS",
           "TAB_MINE", "TAB_COPY", "PART_SIGNED_OUT", "PART_EMPTY", "PART_READY", "SHARE_PARTS", "TIP_PARTS",
           "SHARE_TITLE", "TIP_TITLE", "SIGNED_ANON", "SIGNED_YES", "SHARE_HINT", "TIP_DESC", "EMPTY_DESC",
           "SIGNED_OUT_DESC", "TIP_SIGNED_OUT_DESC", "ERR_EMPTY", "ERR_SHARE_EMPTY", "ERR_VOTE", "SHARE_CHIPS",
           "ANON_PRESET", "SIGNED_PRESET", "PRESET_FALLBACK", "is_args", "args_error", "args_chars_ok",
           "clean_words", "items_payload", "labels_of", "field_value", "item_ready", "cmd_line", "parse_launch", "pick_group",
           "toggle_pick", "count_text", "launch_state", "dump_state", "state_tips_args", "share_part", "tip_part",
    "LAUNCH_FILE", "pick_path", "load_launch", "save_launch", "share_chosen",
           "part_desc", "share_texts", "name_left", "name_len_text", "name_error", "tip_texts", "submit_error",
           "vote_value", "next_vote", "can_vote", "can_delete", "vote_text", "preset_name", "is_approved",
           "limits", "live_presets", "live_tips", "live_mine", "live_submit_tip", "live_vote_tip",
           "live_delete_tip", "live_share", "live_presets_of"]

# ---------- Qt 那一半 ----------
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (QPushButton, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame,
                               QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from qt_feedback import _Themed


class _TabKeys(QObject):
    """`_tools_launch_copy_script.html:55-57`：页签上按 ←/→ 换到另一个页签
    （网页那两个 tab 是 ARIA 那套，键盘归键盘；壳里是两颗普通按钮，得自己接）。
    第 139 轮键盘对账。"""

    def __init__(self, page):
        QObject.__init__(self, page)
        self._page = page

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.KeyPress:
            return False
        if event.key() not in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            return False
        page = self._page
        mine, copy = page.tab_buttons.get(TAB_MINE), page.tab_buttons.get(TAB_COPY)
        if obj is mine:
            other = copy
        elif obj is copy:
            other = mine
        else:
            return False
        if other is None:
            return False
        page.set_tab(TAB_MINE if other is mine else TAB_COPY)
        other.setFocus()
        return True


class _T2(_Themed, QFrame):
    """带 `colors()` 的 QFrame。"""


# ---------- 要填数字的那格 ----------
class FieldRow(_T2):
    """`lo-fields` 里那一格（`lo-field` + `lo-num` 那个输入框 + 单位 + `lo-e-<id>` 那句原因）。"""

    changed = Signal(object)

    def __init__(self, parent=None, field=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoField")
        got = dict(field or {})
        self._field = got
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.label = QLabel(got.get("label") or "")
        self.label.setObjectName("evoLoFieldLabel")
        box.addWidget(self.label, 0)
        self.edit = QLineEdit()
        self.edit.setObjectName("evoLoFieldInput")
        self.edit.setText(str(got.get("default") if got.get("default") is not None else ""))
        self.edit.setFixedWidth(72)
        box.addWidget(self.edit, 0)
        self.unit = QLabel(got.get("unit") or "")
        self.unit.setObjectName("evoLoFieldUnit")
        box.addWidget(self.unit, 0)
        self.unit.setVisible(bool(got.get("unit")))
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("字段错误")
        box.addWidget(self.err, 1)
        self.err.setVisible(False)
        self.edit.textChanged.connect(self._on_change)

    def key(self):
        return self._field.get("key") or ""

    def value(self):
        return self.edit.text()

    def error(self):
        return self.err.text()

    def ok(self):
        return field_value(self.value(), self._field)[0]

    def _on_change(self, text):
        got = field_value(text, self._field)
        self.err.setText(got[2])
        self.err.setVisible(bool(got[2]))
        self.changed.emit(got)
        return got

    def set_value(self, text):
        self.edit.setText(str(text if text is not None else ""))
        return self.value()

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.unit.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.err.setStyleSheet("color: #d08a80; font-size: 11px;")
        return self


# ---------- 左边一项 ----------
class LaunchItem(_T2):
    """`.lo-item`：点一下装进框、再点一下拿出来（`aria-pressed` 那个）；有 fields 就展开那几格。

    ⚠ 第 423 轮复查：`tools_launch.html:21` 1 处 aria-hidden="true"——lo-tick 选中勾
    （`:20` lo-pick 按钮里那个 14px 的勾 svg，勾上才可见）。壳里那批是 QPushButton
    文字里的 `✓` 字形顶着（checked 状态切文字）——读屏只念 labelledby 指向的 lo-label
    那行字，勾天然不念（aria-hidden 等价，这条是复查）。
    """

    picked = Signal(object)

    def __init__(self, parent=None, one=None, group=""):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoItem")
        self._one = dict(one or {})
        self._group = group or self._one.get("set") or ""
        self._on = False
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 6)
        box.setSpacing(3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.pick = QCheckBox()
        self.pick.setObjectName("evoLoPick")
        self.pick.setChecked(False)
        self.pick.toggled.connect(self._on_toggle)
        row.addWidget(self.pick, 0)
        self.label = QLabel(self._one.get("label") or "")
        self.label.setObjectName("evoLoLabel")
        row.addWidget(self.label, 1)
        self.args = QLabel(self._one.get("preview") or self._one.get("args") or "")
        self.args.setObjectName("evoLoArgs")
        row.addWidget(self.args, 0)
        box.addLayout(row)
        self.note = QLabel(self._one.get("note") or "")
        self.note.setObjectName("evoLoNote")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.note.setVisible(bool(self._one.get("note")))
        self.fields = {}
        self.fields_box = QVBoxLayout()
        self.fields_box.setContentsMargins(24, 0, 0, 0)
        self.fields_box.setSpacing(2)
        for field in self._one.get("fields", ()):
            widget = FieldRow(self, field)
            self.fields_box.addWidget(widget)
            self.fields[field.get("key")] = widget
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("启动项错误")
        self.fields_box.addWidget(self.err)
        self.err.setVisible(False)
        box.addLayout(self.fields_box)

    def id(self):
        return self._one.get("id") or ""

    def args_text(self):
        return self._one.get("args") or ""

    def picked_on(self):
        return self._on

    def has_fields(self):
        return bool(self.fields)

    def field_error(self):
        return self.err.text()

    def ready(self):
        return all(widget.ok() for widget in self.fields.values())

    def line(self):
        """装进框的那一小段：`args` 里 `{fps}` 那种占位符换成填好的值（按页面上的顺序）。

        ⚠ 第 113 轮抓图抓出来的：原来是 `args` 后面**再空格接**那几格 ——
        `+fps_max {fps} 144`（占位符没换、数字又接了一遍）。网页那边是 `item.dataset.args`
        模板 + `parseLaunch` 那个花括号替换（`launch_options.preview()` 同一个做法，
        `launch_options.py:88` 那句 `FIELD.sub`）。"""
        text = str(self.args_text())
        keys = [field["key"] for field in self._one.get("fields", ())]
        values = {key: str(self.fields[key].value()) for key in keys if key in self.fields}
        filled = _FIELD_RE.sub(lambda m: values.get(m.group(1), m.group(0)), text)
        # `args` 里没写占位符的那些项（测试里那个 `ITEM` 就是这种）照旧接在后面；
        # 真清单 19 项全带占位符（`launch_options.py:26` 起）
        rest = [value for key, value in values.items() if "{" + key + "}" not in text]
        if rest:
            return " ".join([filled] + rest) if filled else " ".join(rest)
        # ⚠ 没占位符也没填过值 → 就 `args` 本身。**别写 `" ".join(filled or " ".join(rest))`**：
        # `filled` 是 `str`，`sep.join(str)` 会把整串**逐字符**拆开再拿空格接起来
        # （`" ".join("ab c")` → `'a b   c'`）—— 2026-12-23 这台机器上三个解释器（venv 3.12.10 /
        # 系统 3.12 / 3.14）全这样，`-c` 和脚本文件里都一样。全仓库扫下来只有这一处踩了
        return filled

    def set_picked(self, on):
        self._on = bool(on)
        self.pick.blockSignals(True)
        self.pick.setChecked(self._on)
        self.pick.blockSignals(False)
        #: ⚠ 第 273 轮：`tools_launch.html:20` `.lo-pick` `aria-pressed`——网页读屏
        #: 念「已按下」。壳里 pick 是 QCheckBox，setChecked 是视觉态，
        #: 补 accessibleDescription
        self.pick.setAccessibleDescription("已按下" if self._on else "")
        # **勾上才露出那几格**（`qt_tools.LoItem` 那会儿是 `fields_box.setVisible`）。
        # 以前这个只改 `setChecked`，输入框一直露着 —— 19 项里带字段的那几项把列表撑得老长
        for widget in self.fields.values():
            widget.setVisible(self._on)
        self.err.setVisible(self._on and bool(self.err.text()))
        return self._on

    def _on_toggle(self, on):
        """玩家点那一下：露不露那几格 + 发出去（`set_picked` 那条是程序改的，不走这儿）。"""
        self._on = bool(on)
        for widget in self.fields.values():
            widget.setVisible(self._on)
        self.err.setVisible(self._on and bool(self.err.text()))
        self.picked.emit({"id": self.id(), "args": self.line(), "set": self._group, "on": self._on})
        return self._on

    def apply_theme(self):
        colors = self.colors()
        self.label.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.args.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.err.setStyleSheet("color: #d08a80; font-size: 11px;")
        for widget in self.fields.values():
            widget.apply_theme()
        return self


# ---------- 右边那个框 ----------
class CmdBox(_T2):
    """`lo-cmd` 那一整行 + `lo-count` 那个数 + `lo-warn` + `lo-extra`「自己加」+ 复制。"""

    copied = Signal(str)

    def __init__(self, parent=None, order=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoCmd")
        self._order = list(order or [])
        self._chosen = {}
        self._tips = []
        #: `set_command()` 手打的那一行（`None` = 没手打过，走 `cmd_line()` 重算）
        self._typed = None
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        #: `:80` 那个 `aria-label="拼好的启动项"`
        self.setAccessibleName(CMD_ARIA)
        self.title = QLabel("启动项")
        self.title.setObjectName("evoLoCmdTitle")
        top.addWidget(self.title, 1)
        self.count = QLabel("0")
        self.count.setObjectName("evoLoCount")
        top.addWidget(self.count, 0)
        self.copy = QPushButton2(self)
        top.addWidget(self.copy, 0)
        box.addLayout(top)
        self.line = QLineEdit()
        self.line.setObjectName("evoLoLine")
        self.line.setReadOnly(False)
        self.line.setClearButtonEnabled(True)
        box.addWidget(self.line)
        self.extra = QLineEdit()
        self.extra.setObjectName("evoLoExtra")
        self.extra.setPlaceholderText("自己加")
        self.extra.textChanged.connect(lambda _=None: self._refresh())
        box.addWidget(self.extra)
        self.warn = QLabel("")
        self.warn.setObjectName("evoLoWarn")
        self.warn.setWordWrap(True)
        box.addWidget(self.warn)
        self.warn.setVisible(False)
        self.copy.clicked.connect(self._on_copy)

    def command(self):
        """拼好的那一行（**真值**，不是 `:80` 那个空态占位）。

        ⚠ 第 115 轮：`_refresh()` 会在一项都没选的时候把 `CMD_EMPTY` 那句写进 `self.line`
        （网页 `data-empty="true"` 那一档），所以这里不能直接 `self.line.text()` ——
        复制、分享、`parse_launch()` 全走这个方法，占位那句会被当成启动项参数。
        自己按 `self._order` / `self._chosen` / `self._tips` / `extra_text()` 重算一遍。"""
        if self._typed is not None:
            return self._typed
        tips = [one.get("args") for one in self._tips if one.get("args")]
        return cmd_line(self._order, self._chosen, [{"args": one} for one in tips], self.extra_text())

    def extra_text(self):
        return self.extra.text()

    def count_number(self):
        return int(self.count.text() or 0)

    def warn_text(self):
        return self.warn.text()

    def set_command(self, text):
        """直接写进框（玩家自己改的）—— 不过 `_refresh`，否则会被 `cmd_line` 重算盖掉。

        ⚠ 第 115 轮：记在 `self._typed` 上、`command()` 优先回它 —— 不然自己按
        `_order`/`_chosen` 重算一遍就把玩家手打的那行盖掉了（第 82 轮那个坑）"""
        self._typed = str(text or "")
        self.line.setText(self._typed)
        return self.command()

    def add_tip(self, args):
        got = [one for one in self._tips if one.get("args") != args]
        got.append({"args": str(args or "")})
        self._tips = got
        self._refresh()
        return len(self._tips)

    def set_order(self, order):
        """按页面上的顺序（`_build_items` 建完以后塞一次）。"""
        self._order = [str(one) for one in (order or [])]
        self._refresh()
        return self._order

    def set_chosen(self, chosen):
        #: 勾了一个就回到重算那一档（`:80` 那个空态也就跟着消失）
        self._typed = None
        self._chosen = dict(chosen or {})
        self._refresh()
        return self.count_number()

    def _on_copy(self):
        self.copied.emit(self.command())
        return self.command()

    def _refresh(self):
        tips = [one.get("args") for one in self._tips if one.get("args")]
        self.count.setText(str(count_text(self._chosen, [{"args": one} for one in tips], self.extra_text())))
        #: ⚠ 第 115 轮：`:80` 那个 `data-empty="true"` 那一档 —— 一项都没选的时候
        #: `cmd_line()` 回**空串**，壳里那一格就是一片空白（网页那边是
        #: 「还是空的：点左边的启动项，会一项一项装进这里」）。
        #: `extra_text()` 有字的时候不算空（`:78` 那个 `#lo-extra` 也是这一行的一部分）
        built = cmd_line(self._order, self._chosen, [{"args": one} for one in tips], self.extra_text())
        if not built and not self.extra_text():
            self.line.setText(CMD_EMPTY)
            self.line.setProperty("muted", True)
        else:
            self.line.setText(built)
            self.line.setProperty("muted", False)
        self.line.style().unpolish(self.line)
        self.line.style().polish(self.line)
        #: 右栏那个「已选 N 项」（`.lo-basket-title` 里 `#lo-count` 那个 `<span class="num">`）。
        #: 那个 QLabel 挂在**外面**那个 aside 上，`self.basket_title` 只有 `LaunchPage` 有 ——
        #: `CmdBox` 这边 `hasattr` 一直是 False，所以第 113 轮头一版写在这儿时一次都没刷过
        page = getattr(self, "page", None)
        if page is not None and hasattr(page, "basket_title"):
            page.basket_title.setText(BASKET_TITLE.format(n=self.count_number()))
        return self.command()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.count.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.warn.setStyleSheet("color: #d8b060; font-size: 11px;")
        return self


class QPushButton2(QFrame):
    """复制那个小按钮（`lo-copy`）：一个 `QLabel` 装字，点一下发信号。用 QFrame 是因为 `_Themed` 那套要 QFrame。"""

    clicked = Signal()

    def __init__(self, parent=None, text="复制"):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoCopy")
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 3, 8, 3)
        box.setSpacing(0)
        self.label = QLabel(text)
        self.label.setObjectName("evoLoCopyText")
        box.addWidget(self.label)
        self.label.mousePressEvent = lambda event: self.clicked.emit() or True
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.label.setProperty("_evo_hand_cursor", True)
        self.label.setCursor(Qt.CursorShape.PointingHandCursor)

    def text(self):
        return self.label.text()


# ---------- 非官方那一栏 ----------
class TipsRow(_T2):
    """「非官方」一行：启动项 + 效果说明 + 赞 / 踩 + 删（自己投的才有）。

    ⚠ 第 429 轮复查：`_tools_launch_copy_script.html:106` 1 处 aria-hidden="true"——THUMB
    点赞缩略那个 16px 的 svg 常量（`voteButton` 里 `b.innerHTML = THUMB` 塞进赞/踩按钮——
    JS 常量模板里带着 aria-hidden，跟 tips_script 那份 :16 同一个模子）。壳里那批是
    QPushButton 文字顶着（👍/👎 字形或「赞 N」）——读屏念按钮名，缩略 svg 天然不念。
    """

    picked = Signal(object)
    voted = Signal(object)
    deleted = Signal(object)

    def __init__(self, parent=None, one=None, me=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoTipRow")
        self._one = dict(one or {})
        self._me = dict(me or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(8)
        self.args = QLabel(self._one.get("args") or "")
        self.args.setObjectName("evoLoTipArgs")
        #: ⚠ 第 222 轮：一行投稿的读屏名——args 就是那条启动项本身
        #: （网页那边 lo-set-title 是 s.title「我投稿的」，壳里一行一行平铺）
        self.args.setAccessibleName(self.args.text() or "投稿")
        box.addWidget(self.args, 0)
        self.effect = QLabel(self._one.get("effect") or "")
        self.effect.setObjectName("evoLoTipEffect")
        self.effect.setWordWrap(True)
        box.addWidget(self.effect, 1)
        self.up = QPushButton2(self, "👍 0")
        self.up.setObjectName("evoLoTipUp")
        self.up.clicked.connect(lambda: self.voted.emit(self.vote("1")))
        box.addWidget(self.up, 0)
        self.down = QPushButton2(self, "👎 0")
        self.down.setObjectName("evoLoTipDown")
        self.down.clicked.connect(lambda: self.voted.emit(self.vote("-1")))
        box.addWidget(self.down, 0)
        self.mine = can_delete(self._one, self._me)
        self.kill = QPushButton2(self, "删") if self.mine else None
        if self.kill is not None:
            self.kill.clicked.connect(lambda: self.deleted.emit(self.tip_id()))
            box.addWidget(self.kill, 0)
        self.go = QPushButton2(self, "装进框")
        self.go.clicked.connect(lambda: self.picked.emit(self.args.text()))
        box.addWidget(self.go, 0)
        self.set_tip(one)

    def tip_id(self):
        return self._one.get("id")

    def args_text(self):
        return self.args.text()

    def vote(self, value):
        got = next_vote(self._one.get("vote"), value)
        self._one["vote"] = got
        return got

    def set_tip(self, one=None):
        if one is not None:
            self._one = dict(one or {})
            self.args.setText(self._one.get("args") or "")
            self.effect.setText(self._one.get("effect") or "")
        self.up.label.setText(vote_text(self._one.get("up"), self._one.get("down")).split("👍")[1].strip()
                              and f"👍 {int(self._one.get('up') or 0)}")
        self.down.label.setText(f"👎 {int(self._one.get('down') or 0)}")
        return self._one

    def apply_theme(self):
        colors = self.colors()
        self.args.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.effect.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


class PresetRow(_T2):
    """「抄作业」一行（`_tools_launch_copy.html`）：方案名 + 谁给的 + 赞踩 + 「抄这一行」。

    方案先审后发：审过之前显示 `preset_name()` 自动起的那个（`方案 #编号` / `XX 的方案`）。
    `asked_use` 发的是整个方案 dict，外面拿 `preset_line()` 拼命令行。"""

    asked_use = Signal(object)
    voted = Signal(object)

    def __init__(self, parent=None, one=None, me=None, on_use=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoPresetRow")
        self._one = dict(one or {})
        self._me = dict(me or {})
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(8)
        self.name = QLabel(preset_name(self._one, self._me.get("nickname") or ""))
        self.name.setObjectName("evoLoPresetName")
        box.addWidget(self.name, 1)
        self.who = QLabel(self._one.get("author") or self._one.get("nickname") or ANON_PRESET.format(id=0))
        self.who.setObjectName("evoLoPresetWho")
        box.addWidget(self.who, 0)
        self.up = QPushButton2(self, "👍")
        self.up.setObjectName("evoLoPresetUp")
        self.up.clicked.connect(lambda: self.voted.emit(next_vote(self._one.get("vote"), "1")))
        box.addWidget(self.up, 0)
        self.down = QPushButton2(self, "👎")
        self.down.setObjectName("evoLoPresetDown")
        self.down.clicked.connect(lambda: self.voted.emit(next_vote(self._one.get("vote"), "-1")))
        box.addWidget(self.down, 0)
        self.go = QPushButton2(self, "抄这一行")
        self.go.setObjectName("evoLoPresetGo")
        self.go.clicked.connect(lambda: self.asked_use.emit(self._one))
        box.addWidget(self.go, 0)
        self.set_preset(one)
        if on_use is not None:
            self.go.clicked.connect(lambda _c=False, item=self._one: on_use(item))

    def preset_id(self):
        return self._one.get("id")

    def set_preset(self, one=None):
        if one is not None:
            self._one = dict(one or {})
            self.name.setText(preset_name(self._one, self._me.get("nickname") or ""))
            self.who.setText(self._one.get("author") or self._one.get("nickname")
                             or ANON_PRESET.format(id=self._one.get("id") or 0))
        self.up.label.setText(f"👍 {int(self._one.get('up') or 0)}")
        self.down.label.setText(f"👎 {int(self._one.get('down') or 0)}")
        return self._one

    def apply_theme(self):
        colors = self.colors()
        self.name.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.who.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        return self


#: ⚠ 第 115 轮照 `_tools_launch_mine.html:54-86` 补五处（壳里那一整块只有一句「非官方」）：
#: - `:54` 那三句小字「以下启动项为网友提供，不保证其有效性，获赞多的启动项将并入正式启动项。」
#:   —— 壳里 `TipsList` 顶上只有「非官方」三个字
#: - `:61` 那个 `#lo-tips-state-text`「正在读取网友提供的启动项…」（联网那一档的状态行）
#: - `:66` 那个 `<summary>`「转正了的 N 条（核实过，已经加进上面的正式清单）」
#: - `:80` 那个 `#lo-cmd` 的 `data-empty` 态「还是空的：点左边的启动项，会一项一项装进这里」
#:   + `aria-label="拼好的启动项"`
#: - `:86` 那句 `.lo-extra-hint`「有这里没有展示的启动项？欢迎在「非官方」里投稿」
TIPS_NOTE = "以下启动项为网友提供，不保证其有效性，获赞多的启动项将并入正式启动项。"
#: ⚠ 第 124 轮：那三个标题壳里**整个没有** ——
#: - `_tools_launch_copy.html:19` `<h2 class="lo-mine-title">我分享的 <span class="num" id="lo-mine-count">`
#: - `_tools_launch_mine.html:56` `<h3 class="lo-set-title">我投稿的 <span class="num" …>`
#: - `tools_launch.html:62` `<p class="lo-credit">启动项清单参考了 {{ credit.name }} ↗ 整理的版本，感谢</p>`
SHARE_MINE = "我分享的"
TIPS_MINE = "我投稿的"
CREDIT_TAIL = "整理的版本，感谢"
TIPS_LOADING = "正在读取网友提供的启动项…"
TIPS_PROMOTED = "转正了的 {0} 条（核实过，已经加进上面的正式清单）"
#: `:80` 那个 `<div class="lo-cmd" data-empty="true" aria-label="拼好的启动项">`
CMD_EMPTY = "还是空的：点左边的启动项，会一项一项装进这里"
CMD_ARIA = "拼好的启动项"
#: ⚠ 第 115 轮：`tools_launch.html:64-72` 那个 `<dialog id="apex-steam-dialog">` ——
#: 「读取 Steam 里的启动项」那一格（`_tools_launch_mine.html:3-13`）第一次按
#: 「读取 Steam 账号」之前问一句。壳里**整个没有**（`platform_account.py` 那些函数
#: `read_steam_registry()` / `detect_steam_account()` 都在，壳里零消费者）
STEAM_DIALOG_TITLE = "允许 Evo 读取本机 Steam 账号列表吗？"
STEAM_DIALOG_DESC = ("Evo 会列出这台电脑上登录过的 Steam 账号（只显示昵称）让你选，"
                     "再读出那个账号现在的 Apex 启动项。只读不改 Steam，读到的不保存、不上传。")
STEAM_DIALOG_ALLOW = "允许读取"
STEAM_DIALOG_CANCEL = "取消"
STEAM_READ_BTN = "读取 Steam 账号"
STEAM_LOAD_BTN = "读取启动项"
STEAM_ACCOUNT_LABEL = "Steam 账号"
#: `:86` 那个 `.lo-extra-hint`（中间那颗「投稿」是按钮）
EXTRA_HINT = "有这里没有展示的启动项？欢迎在「非官方」里投稿"
EXTRA_HINT_HEAD = "有这里没有展示的启动项？欢迎在「非官方」里"
EXTRA_HINT_TAIL = ""


class TipsList(_T2):
    """「非官方」那一整栏（`lo-tips-list`）：打开页面时读一次；转正了的收在下面。

    ⚠ 第 428 轮复查：`_tools_launch_tips_script.html:16` 1 处 aria-hidden="true"——THUMB
    点赞缩略那个 16px 的 svg 常量（`:62` `b.innerHTML = THUMB` 塞进每行点赞按钮——JS
    常量模板里带着 aria-hidden）。壳里那批是 QPushButton 文字顶着（👍/👎 字形或文字
    「赞 N」）——读屏念按钮名，缩略 svg 天然不念（aria-hidden 等价，这条是复查）。
    「赞 N」）——读屏念按钮名，缩略 svg 天然不念（aria-hidden 等价，这条是复查）。

    ⚠ 第 468 轮复查（P2 aria-label 面）：`_tools_launch_mine.html` 2 条 aria-label 壳侧
    对账——网友提供的启动项（:64 lo-tips-list → 本栏 TipsList 顶着）· 拼好的启动项
    （:80 lo-cmd → :905 CMD_ARIA）——壳侧 accessibleName/文字全顶着，读屏念名字
    （aria-label 等价）。
    """

    def __init__(self, parent=None, tips=None, me=None):
        QFrame.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoTips")
        #: ⚠ 第 222 轮：`_tools_launch_mine.html:33` 那些 `role="group"
        #: aria-labelledby="lo-s-{{ s.id }}"`（「我投稿的」那个 h3 就是组名）——
        #: 壳里 TipsList 整体就是那个 set 容器
        self.setAccessibleName("我投稿的")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.title = QLabel("非官方")
        self.title.setObjectName("evoLoTipsTitle")
        #: ⚠ 第 328 轮：`_tools_launch_mine.html:46` lo-g-tips `aria-labelledby`
        #: ——网页读屏念 lo-tips section 时带那个标题「非官方」。壳里 title 是 QLabel
        #: （evoLoTipsTitle），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("启动项栏标题")
        box.addWidget(self.title)
        #: `:54` `<p class="lo-tips-note">`「以下启动项为网友提供，不保证其有效性，
        #: 获赞多的启动项将并入正式启动项。」
        #: ⚠ 第 124 轮：`:56` 那个 `#lo-tips-mine` 的 `<h3>`「我投稿的 N」
        self.mine = QLabel(TIPS_MINE)
        self.mine.setObjectName("evoLoTipsMine")
        self.mine.setVisible(False)
        self.note = QLabel(TIPS_NOTE)
        self.note.setObjectName("evoLoTipsNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        #: `:61` `<p class="muted" id="lo-tips-state-text">`「正在读取网友提供的启动项…」
        #: （联网那一档；`qt_tools.ToolsLaunchPage.fill_copy` 那一路用的就是它）
        self.state = QLabel("")
        self.state.setObjectName("evoLoTipsState")
        self.state.setProperty("muted", True)
        self.state.setWordWrap(True)
        self.state.setVisible(False)
        box.addWidget(self.state)
        self.rows = []
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(2)
        box.addLayout(self.rows_box)
        #: `:66` 那个 `<summary>`「转正了的 N 条（核实过，已经加进上面的正式清单）」
        #: —— 网页那边 `<details>` 收着，壳里做成一颗勾上的小按钮 + 一行说明
        self.promoted_btn = QPushButton("")
        self.promoted_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.promoted_btn.setProperty("_evo_hand_cursor", True)
        self.promoted_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.promoted_btn.setCheckable(True)
        self.promoted_btn.clicked.connect(self._toggle_promoted)
        self.promoted_btn.setVisible(False)
        box.addWidget(self.promoted_btn)
        self.promoted_box = QVBoxLayout()
        self.promoted_box.setContentsMargins(12, 0, 0, 0)
        self.promoted_box.setSpacing(2)
        box.addLayout(self.promoted_box)
        self.set_tips(tips, me)

    def _promoted_open(self):
        return bool(self.promoted_btn.isChecked())

    def _toggle_promoted(self):
        """`:66` 那个 `<summary>`：点开 / 收起「转正了的」那一叠。

        ⚠ `setChecked` 要按钮先 `setCheckable(True)`（`__init__` 里设了）——
        `QPushButton` 默认不 checkable，`isChecked()` 一直 False，那一叠就永远展不开"""
        for index in range(self.promoted_box.count()):
            widget = self.promoted_box.itemAt(index).widget()
            if widget is not None:
                widget.setVisible(self._promoted_open())
        return self._promoted_open()

    def set_loading(self, on, text=None):
        """`:61` 那一行状态（正在读 / 读出来了 / 读失败了）。"""
        self.state.setText(TIPS_LOADING if on else (text or ""))
        #: ⚠ 第 263 轮：`_tools_launch_mine.html:60` lo-tips-state aria-busy="true"
        #: ——网页读屏念「正在读取网友提供的启动项…」。壳里 state 是 QLabel，变文字
        #: 要 setAccessibleDescription 才播报——同步
        self.state.setAccessibleDescription(TIPS_LOADING if on else (text or ""))
        self.state.setVisible(bool(on or (text or "")))
        return self.state.text()

    def set_promoted(self, promoted):
        """`:66` 那一叠（`community.tips()` 里 `verified` 那些）。空了整块不占位。"""
        got = list(promoted or [])
        while self.promoted_box.count():
            item = self.promoted_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.promoted_btn.setVisible(bool(got))
        self.promoted_btn.setText(TIPS_PROMOTED.format(len(got)))
        for one in got:
            row = TipsRow(self, one, None)
            row.setVisible(False)
            self.promoted_box.addWidget(row)
        return len(got)

    def count(self):
        return len(self.rows)

    def args_list(self):
        return [row.args_text() for row in self.rows]

    def set_tips(self, tips=None, me=None):
        #: ⚠ 第 236 轮：`_tools_launch_mine.html:55` 那个 `#lo-tips-mine` 是 `hidden`
        #: ——JS `:129` `mineBox.hidden = !mine.length`，我投稿的才露。壳里 mine
        #: 那个 h3 建完 setVisible(False) 一次、**没有露的路径**——壳里 tips
        #: 平铺（mine + 别人的混在 rows 里），重填完看 rows 里有没有「我投稿的」
        for row in self.rows:
            row.setParent(None)
        self.rows = []
        for one in tips or []:
            row = TipsRow(self, one, me)
            self.rows_box.addWidget(row)
            self.rows.append(row)
        self.mine.setVisible(any(row.mine for row in self.rows))
        return len(self.rows)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        for row in self.rows:
            row.apply_theme()
        return self


# ---------- 分享那个弹窗 ----------
class ShareDialog(_Themed, QDialog):
    """`lo-share-dialog`：三个 part（`signed-out` / `empty` / `ready`）。方案名先填好，
    备注空着也行——都是用户自己改。

    ⚠ 第 399 轮复查：`_tools_launch_dialogs.html:26-77` 3 处 aria-hidden="true"——
    lo-share-len/lo-tip-args-len/lo-tip-effect-len 字数计数器（「0/40」那种小字）。壳里
    那几颗是 QLabel 装饰字（无 accessibleName 天然不念，或者 accessibleName 报「N/M」
    报语义）——aria-hidden 等价，这条是复查。TipDialog 那两支同路。
    """
    DIALOG_WIDTH = 560  # 网页 `.dialog` 那一档的宽

    submitted = Signal(dict)

    def __init__(self, parent=None, items=None, signed_in=True, nickname="", name_max=40, blocked=None):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoShareDialog")
        self._items = list(items or [])
        self._me = signed_in
        self._nick = nickname or ""
        self._blocked = list(blocked or [])
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.title = QLabel(SHARE_TITLE)
        self.title.setObjectName("evoLoShareTitle")
        #: ⚠ 第 364 轮复查：`_tools_launch_dialogs.html:3` h-lo-share tabindex="-1" autofocus
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoLoShareStack")
        #: ⚠ 第 307 轮：`_tools_launch_mine.html` / `_tools_launch_copy.html`
        #: `role="tabpanel"`——网页读屏念「标签面板」。壳里 stack 是 QStackedWidget，
        #: 补 accessibleDescription（role=tabpanel 等价）
        self.stack.setAccessibleDescription("标签面板，启动项 / 网友投稿")
        box.addWidget(self.stack, 1)
        # part 1：没登录
        out = QWidget()
        out_box = QVBoxLayout(out)
        out_box.setContentsMargins(0, 0, 0, 0)
        out_box.setSpacing(6)
        self.out_desc = QLabel(SIGNED_OUT_DESC)
        self.out_desc.setObjectName("evoLoDesc")
        self.out_desc.setWordWrap(True)
        #: ⚠ 第 320 轮：`_tools_launch_dialogs.html:25` lo-share-name `aria-describedby`
        #: ——网页读屏念方案名输入框时带那句说明。壳里 out_desc 是 QLabel（说明），
        #: 补 accessibleDescription（describedby 等价，225-228 已收，这条是复查）
        self.out_desc.setAccessibleDescription("说明")
        out_box.addWidget(self.out_desc)
        out_box.addStretch(1)
        self.stack.addWidget(out)
        # part 2：登录了没选好
        empty = QWidget()
        empty_box = QVBoxLayout(empty)
        empty_box.setContentsMargins(0, 0, 0, 0)
        empty_box.setSpacing(6)
        self.empty_desc = QLabel(EMPTY_DESC)
        self.empty_desc.setObjectName("evoLoDesc")
        self.empty_desc.setWordWrap(True)
        empty_box.addWidget(self.empty_desc)
        empty_box.addStretch(1)
        self.stack.addWidget(empty)
        # part 3：ready
        ready = QWidget()
        ready_box = QVBoxLayout(ready)
        ready_box.setContentsMargins(0, 0, 0, 0)
        ready_box.setSpacing(6)
        self.chips_label = QLabel("")
        self.chips_label.setObjectName("evoLoLabel2")
        ready_box.addWidget(self.chips_label)
        self.chips = QLabel("")
        self.chips.setObjectName("evoLoChips")
        self.chips.setWordWrap(True)
        ready_box.addWidget(self.chips)
        self.cmd = QLabel("")
        self.cmd.setObjectName("evoLoShareCmd")
        self.cmd.setWordWrap(True)
        self.cmd.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ready_box.addWidget(self.cmd)
        self.name_label = QLabel(f"方案名（选填，最多 {int(name_max)} 个字）")
        self.name_label.setObjectName("evoLoLabel2")
        ready_box.addWidget(self.name_label)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.name = QLineEdit()
        self.name.setObjectName("evoLoShareName")
        self.name.setMaxLength(int(name_max))
        row.addWidget(self.name, 1)
        self.name_len = QLabel(name_len_text("", name_max))
        self.name_len.setObjectName("evoLoNameLen")
        row.addWidget(self.name_len, 0)
        ready_box.addLayout(row)
        self.hint = QLabel(SHARE_HINT)
        self.hint.setObjectName("evoLoDesc")
        self.hint.setWordWrap(True)
        ready_box.addWidget(self.hint)
        #: ⚠ 第 123 轮：模板 `_tools_launch_dialogs.html:32-38` 两个 `.choice` 是**上下两行** ——
        #: `.choice-title`（「匿名」/「署名」）+ `.choice-desc`（「不显示你是谁」/
        #: 「显示你的 Evo 账户昵称「沐星」」）。壳里只有两个 checkbox 并排、两句说明一句都没画
        #: （`share_texts()` 那个 `signed_desc` 算出来了没人用）→ 两列各一个竖排
        sign = QHBoxLayout()
        sign.setContentsMargins(0, 0, 0, 0)
        sign.setSpacing(10)
        self.anon = QCheckBox(SIGNED_ANON)
        self.anon.setObjectName("evoLoAnon")
        self.anon.setChecked(True)
        self.yes = QCheckBox(SIGNED_YES)
        self.yes.setObjectName("evoLoSigned")
        self.anon_desc = QLabel(SIGNED_ANON_DESC)
        self.anon_desc.setObjectName("evoLoDesc")
        self.anon_desc.setWordWrap(True)
        #: 昵称那一节（`{% if nickname %}「{{ nickname }}」{% endif %}`）跟着 `nickname` 走
        self.yes_desc = QLabel(SIGNED_YES_DESC + (SIGNED_YES_TAIL.format(nick=nickname) if nickname else ""))
        self.yes_desc.setObjectName("evoLoDesc")
        self.yes_desc.setWordWrap(True)
        self.anon_desc.setProperty("muted", True)
        self.yes_desc.setProperty("muted", True)
        for who, check, desc in (("anon", self.anon, self.anon_desc), ("signed", self.yes, self.yes_desc)):
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(check, 0)
            column.addWidget(desc, 0)
            sign.addLayout(column, 0)
        self._set_desc_nick = None
        sign.addStretch(1)
        ready_box.addLayout(sign)
        ready_box.addStretch(1)
        self.stack.addWidget(ready)
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("分享错误")
        box.addWidget(self.err)
        self.err.setVisible(False)
        self.buttons = QDialogButtonBox()
        self.cancel = self.buttons.addButton("取消", QDialogButtonBox.ButtonRole.ResetRole)
        self.go = self.buttons.addButton("分享", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.close)
        box.addWidget(self.buttons)
        self.name.textChanged.connect(lambda _=None: self._refresh())
        self.anon.toggled.connect(lambda on, who="anon": self._on_anon(who, on))
        self.yes.toggled.connect(lambda on, who="signed": self._on_anon(who, on))
        self.set_items(items, nickname, name_max)

    def part(self):
        return self.stack.pageText() if False else ("signed-out", "empty", "ready")[self.stack.currentIndex()]

    def count(self):
        return len(self._items)

    def signed(self):
        return "1" if self.yes.isChecked() else "0"

    def set_items(self, items=None, nickname=None, name_max=None):
        if items is not None:
            self._items = list(items or [])
        if nickname is not None:
            self._nick = nickname
        if name_max is not None:
            self.name.setMaxLength(int(name_max))
            self.name_label.setText(f"方案名（选填，最多 {int(name_max)} 个字）")
        self._refresh()
        return self.count()

    def set_signed_in(self, on):
        self._me = bool(on)
        self._refresh()
        return self.part()

    def _on_anon(self, who, on):
        """两个勾选当 radio 用。**要知道是谁按的**：`sender()` 在 lambda 连的槽里不可靠，所以用 `who` 认。
        按掉另一个时要 `blockSignals`，不然 `toggled(False)` 又进来把两个都按掉。"""
        if on:
            partner = self.yes if who == "anon" else self.anon
            partner.blockSignals(True)
            partner.setChecked(False)
            partner.blockSignals(False)
        self._refresh()
        return self.signed()

    def _refresh(self):
        self.stack.setCurrentIndex({"signed-out": 0, "empty": 1, "ready": 2}[share_part(self._me, bool(self._items))])
        self.chips_label.setText(SHARE_CHIPS.format(n=self.count()))
        self.chips.setText("、".join(str(one.get("id") if isinstance(one, dict) else one) for one in self._items))
        self.cmd.setText(share_chosen(self._items)[0])
        self.name_len.setText(name_len_text(self.name.text(), self.name.maxLength()))
        return self.part()

    def error(self):
        return self.err.text()

    def submit(self):
        got = name_error(self.name.text(), self.name.maxLength(), self._blocked)
        if got:
            self.err.setText(got)
            self.err.setVisible(True)
            return got
        self.err.setVisible(False)
        payload = {"items": self._items, "name": self.name.text(), "signed": self.signed() == "1"}
        self.submitted.emit(payload)
        return payload

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.chips_label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.chips.setStyleSheet(f"color: {colors['text']}; font-size: 12px;")
        self.cmd.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.name_label.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.name_len.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.err.setStyleSheet("color: #d08a80; font-size: 11px;")
        return self


# ---------- 投稿那个弹窗 ----------
class TipDialog(_Themed, QDialog):
    DIALOG_WIDTH = 520  # 网页 `.dialog` 那一档的宽
    """`lo-tip-dialog`：两个 part（`signed-out` / `ready`）。启动项 + 效果说明，投稿不署名。"""

    submitted = Signal(dict)

    def __init__(self, parent=None, signed_in=True, args_max=120, effect_max=120, effect_min=4, per=3):
        QDialog.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoTipDialog")
        self._me = signed_in
        self._min = int(effect_min)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        self.title = QLabel(TIP_TITLE)
        self.title.setObjectName("evoLoShareTitle")
        #: ⚠ 第 364 轮复查：`_tools_launch_dialogs.html:52` h-lo-tip tabindex="-1" autofocus
        #: ——网页 dialog 打开焦点落标题（tabindex=-1 可被 JS focus 但不进 Tab 序）。
        #: 壳里 title setFocusPolicy(StrongFocus) 可聚焦（tabindex 等价，252 已收，这条是复查）
        self.title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.title)
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("evoLoTipStack")
        box.addWidget(self.stack, 1)
        out = QWidget()
        out_box = QVBoxLayout(out)
        out_box.setContentsMargins(0, 0, 0, 0)
        out_box.setSpacing(6)
        self.out_desc = QLabel(TIP_SIGNED_OUT_DESC)
        self.out_desc.setObjectName("evoLoDesc")
        self.out_desc.setWordWrap(True)
        out_box.addWidget(self.out_desc)
        out_box.addStretch(1)
        self.stack.addWidget(out)
        ready = QWidget()
        ready_box = QVBoxLayout(ready)
        ready_box.setContentsMargins(0, 0, 0, 0)
        ready_box.setSpacing(8)
        self.desc = QLabel(TIP_DESC.format(per=int(per)))
        self.desc.setObjectName("evoLoDesc")
        self.desc.setWordWrap(True)
        ready_box.addWidget(self.desc)
        self.args = QLineEdit()
        self.args.setObjectName("evoLoTipArgsInput")
        self.args.setMaxLength(int(args_max))
        self.args.setPlaceholderText("比如 +cl_xxx 1")
        #: ⚠ 第 226 轮：`_tools_launch_dialogs.html:66` 那颗输入框的
        #: `aria-describedby="lo-tip-args-hint lo-tip-args-err"`——壳等价：
        #: hint 挂 accessibleDescription（err 出现时 226 轮同步进 desc）
        self.args.setAccessibleDescription(ARGS_HINT)
        ready_box.addWidget(self.args)
        self.args_hint = QLabel(ARGS_HINT)
        self.args_hint.setObjectName("evoLoHint")
        ready_box.addWidget(self.args_hint)
        self.args_len = QLabel(name_len_text("", args_max))
        self.args_len.setObjectName("evoLoNameLen")
        ready_box.addWidget(self.args_len)
        self.args_err = QLabel("")
        self.args_err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.args_err.setAccessibleName("参数错误")
        ready_box.addWidget(self.args_err)
        self.args_err.setVisible(False)
        self.effect = QLineEdit()
        self.effect.setObjectName("evoLoTipEffectInput")
        self.effect.setMaxLength(int(effect_max))
        self.effect.setPlaceholderText("它有什么用，比如：大厅里不再锁帧")
        #: ⚠ 第 226 轮：`:75` 那颗输入框的 `aria-describedby` 说明——
        #: placeholder 读屏不一定念，挂一份进 accessibleDescription
        #: ⚠ 第 321 轮：`_tools_launch_dialogs.html:75` lo-tip-effect `aria-describedby`
        #: ——网页读屏念效果输入框时带那句说明。壳里 effect 补 accessibleDescription
        #: （describedby 等价，225-228 已收，这条是复查）
        self.effect.setAccessibleDescription("它有什么用，比如：大厅里不再锁帧")
        ready_box.addWidget(self.effect)
        self.effect_len = QLabel(name_len_text("", effect_max))
        self.effect_len.setObjectName("evoLoNameLen")
        ready_box.addWidget(self.effect_len)
        self.effect_err = QLabel("")
        self.effect_err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.effect_err.setAccessibleName("效果错误")
        ready_box.addWidget(self.effect_err)
        self.effect_err.setVisible(False)
        ready_box.addStretch(1)
        self.stack.addWidget(ready)
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("提示错误")
        box.addWidget(self.err)
        self.err.setVisible(False)
        self.buttons = QDialogButtonBox()
        self.buttons.addButton("取消", QDialogButtonBox.ButtonRole.ResetRole)
        self.go = self.buttons.addButton("投稿", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.submit)
        self.buttons.rejected.connect(self.close)
        box.addWidget(self.buttons)
        self.args.textChanged.connect(lambda _=None: self._refresh())
        self.effect.textChanged.connect(lambda _=None: self._refresh())
        self.set_sizes(args_max, effect_max, per)

    def part(self):
        return ("signed-out", "ready")[self.stack.currentIndex()]

    def set_signed_in(self, on):
        self._me = bool(on)
        self._refresh()
        return self.part()

    def set_sizes(self, args_max=None, effect_max=None, per=None):
        if args_max is not None:
            self.args.setMaxLength(int(args_max))
        if effect_max is not None:
            self.effect.setMaxLength(int(effect_max))
        if per is not None:
            self.desc.setText(TIP_DESC.format(per=int(per)))
        self._refresh()
        return True

    def _refresh(self):
        self.stack.setCurrentIndex(0 if not self._me else 1)
        self.args_len.setText(name_len_text(self.args.text(), self.args.maxLength()))
        self.effect_len.setText(name_len_text(self.effect.text(), self.effect.maxLength()))
        return self.part()

    def error(self):
        return self.err.text()

    def submit(self):
        args, effect = self.args.text(), self.effect.text()
        got = submit_error(args, effect, self._min)
        if got:
            self.err.setText(got)
            self.err.setVisible(True)
            return got
        self.err.setVisible(False)
        payload = {"args": clean_words(args), "effect": clean_words(effect)}
        self.submitted.emit(payload)
        return payload

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']}; font-size: 14px; font-weight: 600;")
        self.args_hint.setStyleSheet(f"color: {colors['muted']}; font-size: 10px;")
        self.args_len.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.effect_len.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        self.err.setStyleSheet("color: #d08a80; font-size: 11px;")
        self.args_err.setStyleSheet("color: #d08a80; font-size: 11px;")
        self.effect_err.setStyleSheet("color: #d08a80; font-size: 11px;")
        return self


# ---------- 整页 ----------
class LaunchPage(_Themed, QScrollArea):
    """两栏「自己配」「抄作业」（2026-12-02 用户定的）：抄作业那栏**不用登录**。

    ⚠ 第 398 轮复查：`_tools_launch_mine.html:50-94` 3 处 aria-hidden="true"——svg 16 ×3
    （:50/:89/:94 那几颗按钮上的图标）。壳里那几颗是 QToolButton/QLabel 手搓字形/装饰图标
    ——读屏只念 accessibleName（按钮报名字），图标天然不念（aria-hidden 等价，这条是复查）。
    ⚠ 第 430 轮复查：`_tools_launch_copy.html:9` 1 处 aria-hidden="true"——「分享我的方案」
    按钮（lo-share-open）里那个 16px 的分享图标 svg。壳里那批是 share_button（QPushButton2）
    文字顶着——读屏只念按钮名「分享我的方案」，图标 svg 天然不念（aria-hidden 等价，这条是复查）。
    文字顶着——读屏只念按钮名「分享我的方案」，图标 svg 天然不念（aria-hidden 等价，
    这条是复查）。

    ⚠ 第 469 轮复查（P2 aria-label 面）：`_tools_launch_copy.html` 2 条 aria-label 壳侧
    对账——排序（:3 lo-sort seg → 壳侧 SortSeg 顶着）· 玩家分享的方案（:26 lo-cards →
    壳侧卡片列表顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。
    壳侧卡片列表顶着）——壳侧 accessibleName/文字全顶着，读屏念名字（aria-label 等价）。

    ⚠ 第 494 轮复查（P3 haspopup 面）：`_tools_launch_mine.html` 3 条 aria-haspopup——
    apex-steam-read（:7 → :2062 读 Steam 启动项前弹 dialog 问一句）· lo-tip-open（:49 →
    :1875 tip_btn.setAccessibleDescription「弹出投稿对话框」，283 轮已收）· lo-share-open（:93 →
    :1796 share_button.setAccessibleDescription「弹出分享方案对话框」，342 轮已收）——壳侧
    accessibleDescription 全顶着，读屏念弹出态（haspopup 等价）。
    accessibleDescription 全顶着，读屏念弹出态（haspopup 等价）。

    ⚠ 第 497 轮复查（P3 aria-label 长尾）：`tools_launch.html:51` 1 条 aria-label——启动项
    tablist（:51 lo-tabs → :1970 tab 按钮 setAccessibleDescription「控制 启动项，已选定」
    顶着，347 轮已收）——壳侧 accessibleDescription 顶着，读屏念名字（aria-label 等价）。
    """

    asked_copy = Signal(str)
    asked_share = Signal()
    asked_tip = Signal()
    #: `tools_launch.html:64-72` 那个 `<dialog id="apex-steam-dialog">`：
    #: 宿主那侧弹「允许 Evo 读取本机 Steam 账号列表吗？」，允许了调 `page.steam_accounts()`
    asked_steam = Signal(object)

    def __init__(self, parent=None, groups=None, order=None, tips=None, me=None, signed_in=True):
        QScrollArea.__init__(self, parent if isinstance(parent, QWidget) else None)
        self.setObjectName("evoLoPage")
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        box = QVBoxLayout(host)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(8)
        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(6)
        #: ⚠ 第 306 轮：`tools_launch.html` tablist `role="tablist"`——网页读屏念「标签页栏」。
        #: 壳里 tabs 是 QHBoxLayout 竖排按钮栏，补 host accessibleDescription（role=tablist 等价）
        host.setAccessibleDescription("标签页栏，启动项 / 网友投稿")
        self.tab_buttons = {}
        for key, name in ((TAB_MINE, "自己配"), (TAB_COPY, "抄作业")):
            button = QPushButton2(host, name)
            button.setObjectName(f"evoLoTab{key}")
            button.clicked.connect(lambda _=False, which=key: self.set_tab(which))
            #: ⚠ 第 286 轮：`tools_launch.html:52-53` lo-tab-mine/lo-tab-copy
            #: `aria-controls="lo-panel-mine/copy"`——网页读屏念「控制 启动项/网友投稿」。
            #: 壳里 button 是 QPushButton2，补 accessibleDescription
            button.setAccessibleDescription("控制 " + ("启动项" if key == TAB_MINE else "网友投稿"))
            tabs.addWidget(button, 0)
            self.tab_buttons[key] = button
        #: 第 139 轮：页签上 ←/→ 换（`_tools_launch_copy_script.html:55-57`）
        self._tab_keys = _TabKeys(self)
        for button in self.tab_buttons.values():
            button.installEventFilter(self._tab_keys)
        tabs.addStretch(1)
        self.share_button = QPushButton2(host, "分享我的方案")
        self.share_button.setObjectName("evoLoShareOpen")
        #: ⚠ 第 342 轮复查：`_tools_launch_mine.html:93` lo-share-open `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出对话框」。壳里 share_button 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.share_button.setAccessibleDescription("弹出分享方案对话框")
        self.share_button.clicked.connect(lambda: self.asked_share.emit())
        tabs.addWidget(self.share_button, 0)
        self.tip_button = QPushButton2(host, "投稿")
        self.tip_button.setObjectName("evoLoTipOpen")
        self.tip_button.clicked.connect(lambda: self.asked_tip.emit())
        tabs.addWidget(self.tip_button, 0)
        box.addLayout(tabs)
        self.stack = QStackedWidget(host)
        self.stack.setObjectName("evoLoStack")
        box.addWidget(self.stack, 1)
        mine = QWidget()
        mine_box = QVBoxLayout(mine)
        mine_box.setContentsMargins(0, 0, 0, 0)
        mine_box.setSpacing(8)
        #: ⚠ 第 113 轮抓图抓出来的：**左栏 / 右栏**（模板 `.lo-layout`
        #: `grid-template-columns: minmax(0, 1fr) 320px`，`style_tools.css:21`）。
        #: 壳里以前是**一列摞下来**：19 项 + 导入卡 + `CmdBox` + 非官方 + 贴到哪儿全竖着排，
        #: 整页 1775 高、右边一整条全空（抓图上 984 宽只用了左边 800）
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(20)
        left = QWidget()
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(8)
        #: 「导入已有启动项」那一格（`_tools_launch_mine.html:15-28` 那个
        #: `<details class="card apex-launch-import">`）—— 壳里以前整个没有
        left_box.addWidget(self._build_import_card())
        self.items_box = QVBoxLayout()
        self.items_box.setContentsMargins(0, 0, 0, 0)
        self.items_box.setSpacing(2)
        left_box.addLayout(self.items_box)
        columns.addWidget(left, 1)
        #: 右栏那个 `<aside class="card lo-basket">`（`:72-105`）：已选 N 项 + 撤销导入 +
        #: 拼好的那一行 + 自己加 + 复制 + 分享 + 贴到哪儿，`position: sticky`
        aside = QFrame()
        aside.setObjectName("evoLoBasket")
        aside.setFixedWidth(320)
        aside_box = QVBoxLayout(aside)
        aside_box.setContentsMargins(12, 10, 12, 10)
        aside_box.setSpacing(14)
        #: `.lo-basket-head` 那一行：「已选 N 项」+「撤销导入」+「清空」（模板 `:73-78`）
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        self.basket_title = QLabel(BASKET_TITLE.format(n=0))
        self.basket_title.setObjectName("evoLoBasketTitle")
        head.addWidget(self.basket_title, 1)
        aside_box.addLayout(head)
        self.cmd = CmdBox(aside, order)
        #: `CmdBox._refresh()` 要回头刷右栏那个「已选 N 项」—— 那个 QLabel 在这儿、
        #: 不在 `CmdBox` 里，所以把 `LaunchPage` 自己递过去
        self.cmd.page = self
        aside_box.addWidget(self.cmd)
        left_box.addStretch(1)
        #: 「非官方」那一栏（模板 `:52-70`）+「贴到哪儿」都在右栏那个 aside 里
        self.tips = TipsList(aside, tips, me)
        aside_box.addWidget(self.tips)
        #: `:85-87` 那句 `.lo-extra-hint`「有这里没有展示的启动项？欢迎在「非官方」里
        #: <button class="lo-link-btn" data-tip-open>投稿</button>」—— 壳里以前
        #: 「投稿」那颗只在**分享**那个弹窗里（`asked_tip`），这一行没有
        hint = QHBoxLayout()
        hint.setContentsMargins(0, 0, 0, 0)
        hint.setSpacing(4)
        hint_label = QLabel(EXTRA_HINT_HEAD)
        hint_label.setObjectName("evoLoDesc")
        hint_label.setProperty("muted", True)
        hint_label.setWordWrap(True)
        hint.addWidget(hint_label, 1)
        self.tip_btn = QPushButton("投稿")
        self.tip_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.tip_btn.setProperty("_evo_hand_cursor", True)
        self.tip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tip_btn.setAccessibleName("投稿")
        #: ⚠ 第 283 轮：`_tools_launch_mine.html:49` lo-tip-open `aria-haspopup="dialog"`
        #: ——网页读屏念「弹出菜单」。壳里 tip_btn 是普通 QPushButton，
        #: 补 accessibleDescription 报弹出态
        self.tip_btn.setAccessibleDescription("弹出投稿对话框")
        self.tip_btn.clicked.connect(lambda: self.asked_tip.emit())
        hint.addWidget(self.tip_btn)
        hint_row = QWidget()
        hint_row.setLayout(hint)
        aside_box.addWidget(hint_row)
        aside_box.addWidget(self.where_card())
        #: ⚠ 第 124 轮：`tools_launch.html:62` 那个 `.lo-credit`「启动项清单参考了 X ↗
        #: 整理的版本，感谢」—— 壳里整个没有（`credit.name` 是联网读的那个来源名）
        self.credit = QLabel(CREDIT_TAIL)
        self.credit.setObjectName("evoLoDesc")
        self.credit.setProperty("muted", True)
        self.credit.setWordWrap(True)
        aside_box.addWidget(self.credit)
        aside_box.addStretch(1)
        columns.addWidget(aside, 0)
        mine_box.addLayout(columns, 1)
        self.stack.addWidget(mine)
        copy = QWidget()
        copy_box = QVBoxLayout(copy)
        copy_box.setContentsMargins(0, 0, 0, 0)
        copy_box.setSpacing(8)
        #: `_tools_launch_copy.html:7` 那条说明（第 119 轮补：抄作业一栏顶上那句，之前整个没有）
        #: ⚠ 第 124 轮：`:19` 那个 `#lo-mine-title`「我分享的 N」—— 抄作业那一栏顶上
        #: 原来只有 `:7` 那句说明，没有这个标题
        self.copy_mine = QLabel(SHARE_MINE)
        self.copy_mine.setObjectName("evoLoMineTitle")
        copy_box.addWidget(self.copy_mine)
        self.copy_note = QLabel(COPY_NOTE)
        self.copy_note.setObjectName("evoLoDesc")
        self.copy_note.setWordWrap(True)
        copy_box.addWidget(self.copy_note)
        self.copy_state = QLabel("")
        self.copy_state.setObjectName("evoLoDesc")
        copy_box.addWidget(self.copy_state)
        #: 抄作业那一栏的方案行由外面挂进来（`ToolsLaunchPage.fill_copy`）。这一栏第 20 轮就写着
        #: 「要 community.py（方案先审后发、点赞点踩、投稿）」，可 `set_tab` 只 emit 一声
        #: `asked_copy`，`copy` 里除了那句 state 什么都没有 —— 点「抄作业」永远是空的
        self.copy_box = copy_box
        copy_box.addStretch(1)
        self.stack.addWidget(copy)
        self._tab = TAB_MINE
        self._asked = False
        self.items = []
        #: 现在装进框的 `{id: {"args", "set"}}`（`_item_picked` 维护）
        self._chosen = {}
        #: `(组 id, 选一个的组 id, 项 dict)` —— `parse_launch(line, entries)` 要的那套。
        #: `groups` 是 `_grouped()` 那种 `[组 id, 组名, [项 dict, …]]`；「选一个」那组靠
        #: `pick_group` 认 `LaunchItem._group`，这边留空串（`parse_launch` 只看 args 对不对得上）
        self._entries = [(str(group[0] if isinstance(group, tuple) else ""), "", entry)
                         for group in groups or []
                         for entry in (list(group[2]) if isinstance(group, tuple) and len(group) > 2 and isinstance(group[2], list)
                                       else [group] if isinstance(group, dict) else [])
                         if isinstance(entry, dict)]
        self._build_items(groups)
        self.set_tab(TAB_MINE)
        # ⚠ 第 108 轮：网页那份记在 `localStorage["evo-launch"]`，第 82 轮换页的时候
        # **整块没接上** —— `LaunchPage` 只把 `_chosen` 记在内存里，重启就没了
        # （`qt_tools.save_pick()` 那一半是退休那一层留下的）。读一次、每次改都存一次
        self._restore(load_launch())

    def tab(self):
        return self._tab

    def asked_once(self):
        return self._asked

    def count(self):
        return len(self.items)

    def set_tab(self, key):
        self._tab = key if key in TABS else TAB_MINE
        self.stack.setCurrentIndex(0 if self._tab == TAB_MINE else 1)
        #: ⚠ 第 238 轮：`_tools_launch.html:52-53` 那两颗 role="tab" 带
        #: `aria-selected`——网页选中那颗 QSS 高亮 + 读屏念「选定」。壳里
        #: tab_buttons 建完没换状态——补 setChecked + accessibleDescription
        for tab_key, button in self.tab_buttons.items():
            on = tab_key == self._tab
            #: ⚠ QPushButton2 是 QFrame 不是按钮——没有 setChecked；用 seg_on
            #: property（QSS 高亮）+ accessibleDescription（读屏念「选定」）
            button.setProperty("seg_on", on)
            button.style().unpolish(button)
            button.style().polish(button)
            #: ⚠ 第 347 轮复查：`tools_launch.html:52-53` aria-selected
            #: ——网页读屏念「已选中/未选中」。壳里 desc 报「控制 X，已选定/已取消选定」
            #: （selected 等价，297 已收 JS 动态 selected，这条是复查）
            button.setAccessibleDescription("选定" if on else "")
            button.setAccessibleDescription(
                ("控制 " + ("启动项" if tab_key == TAB_MINE else "网友投稿"))
                + ("，已选定" if on else ""))
        if self._tab == TAB_COPY and not self._asked:
            self._asked = True
            self.asked_copy.emit(self._tab)  # 第一次打开才联网问
        return self._tab

    def _build_items(self, groups):
        for one in self.items:
            one.setParent(None)
        self.items = []
        for group in groups or []:
            entries = group[2] if isinstance(group, tuple) and len(group) > 2 else group
            title = group[1] if isinstance(group, tuple) else ""
            for entry in entries or []:
                item = entry[2] if isinstance(entry, tuple) and len(entry) > 2 else entry
                widget = LaunchItem(self, item, title)
                #: ⚠ **第 82 轮才接上**：`LaunchItem.picked` 那个信号第 34 轮就声明了、
                #: `_on_toggle` 也 emit 了，`LaunchPage` 这里**一个 connect 都没有** ——
                #: 勾上任何一项，右边那一行都不动（网页是 `lo-item` 的 click → `render()`）
                widget.picked.connect(self._item_picked)
                # 那几格数字改了也重拼（`FieldRow.changed` 第 34 轮同样没人接）
                for row in widget.fields.values():
                    row.changed.connect(lambda _g=None, one=widget: self._item_picked(
                        {"id": one.id(), "args": one.line(), "set": one._group, "on": one.picked_on()}))
                self.items_box.addWidget(widget)
                self.items.append(widget)
        self.cmd.set_order([one.id() for one in self.items])
        return len(self.items)

    # ---------- 导入已有启动项（`_tools_launch_mine.html:15-28`）----------
    def _build_import_card(self):
        """「导入已有启动项」那一格：粘贴一行 → 反着认出哪几项、勾上（能撤销）。

        ⚠ 第 113 轮抓图抓出来的：这个 `<details>` 壳里**整个没有**。网页那边是
        `tools_launch_files.js:68-91`（那格 + 「读取方案 JSON」选文件）+
        `_tools_launch_pick_script.html:204-215`（submit → `importLaunch()`）。"""
        card = QFrame()
        card.setObjectName("evoLoGroup")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        title = QLabel(IMPORT_TITLE)
        title.setObjectName("evoLoGroupTitle")
        box.addWidget(title)
        self.import_edit = QLineEdit()
        self.import_edit.setObjectName("evoLoLine")
        self.import_edit.setPlaceholderText(IMPORT_PLACEHOLDER)
        self.import_edit.setMaxLength(2000)
        box.addWidget(self.import_edit, 0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.import_btn = QPushButton2(self, IMPORT_BTN)
        self.import_btn.clicked.connect(lambda: self.import_line(self.import_edit.text()))
        row.addWidget(self.import_btn, 0)
        self.import_status = QLabel("")
        self.import_status.setObjectName("evoLoWarn")
        self.import_status.setWordWrap(True)
        row.addWidget(self.import_status, 1)
        box.addLayout(row)
        self.import_undo = QPushButton2(self, IMPORT_UNDO)
        self.import_undo.clicked.connect(self._undo_import)
        row.addWidget(self.import_undo, 0)
        self.import_undo.setVisible(False)
        #: `_tools_launch_mine.html:3-13` 那个 `<details class="apex-launch-import">` 里的
        #: 「读取 Steam 账号」+ `#apex-steam-account` 那个下拉 + 「读取启动项」+ `#apex-steam-status`
        steam = QFrame()
        steam.setObjectName("evoLoSteam")
        steam_box = QVBoxLayout(steam)
        steam_box.setContentsMargins(0, 4, 0, 0)
        steam_box.setSpacing(6)
        steam_head = QHBoxLayout()
        steam_head.setContentsMargins(0, 0, 0, 0)
        steam_head.setSpacing(8)
        self.steam_read = QPushButton2(self, STEAM_READ_BTN)
        self.steam_read.clicked.connect(self._ask_steam)
        steam_head.addWidget(self.steam_read, 0)
        self.steam_pick = QComboBox()
        self.steam_pick.setObjectName("evoLoLine")
        self.steam_pick.setAccessibleName(STEAM_ACCOUNT_LABEL)
        self.steam_pick.setVisible(False)
        steam_head.addWidget(self.steam_pick, 1)
        self.steam_load = QPushButton2(self, STEAM_LOAD_BTN)
        self.steam_load.clicked.connect(self._read_steam)
        self.steam_load.setVisible(False)
        steam_head.addWidget(self.steam_load, 0)
        steam_box.addLayout(steam_head)
        self.steam_status = QLabel("")
        self.steam_status.setObjectName("evoLoWarn")
        self.steam_status.setWordWrap(True)
        steam_box.addWidget(self.steam_status)
        box.addWidget(steam)
        self._import_before = None
        self._import_card = card
        return card

    # ---- 读取 Steam 里的启动项（`tools_launch.html:64-72` 那个框）----
    def _ask_steam(self):
        """`#apex-steam-read`：先问一句（`:64-72` 那个 `<dialog>`），允许了才列账号。

        ⚠ 确认走 `asked_steam` 信号、**宿主那侧**弹（铁律：弹模态在子控件里
        `qt_dead` 逐颗按会被卡住）。没有宿主（探针里）直接列。"""
        self.asked_steam.emit(self)
        return "asked"

    def steam_accounts(self):
        """`:67` 那句「会列出这台电脑上登录过的 Steam 账号（只显示昵称）」那个列表。

        网页走 `/tools/local-config?scope=steam`（`panel_tools.py:72-77`）：
        `steam_apex_options.accounts(secret)` 回 `{加密编号: (账号编号, 昵称)}`，
        路由只回 `{key: 加密编号, name: 昵称}` —— **账号编号不出 Evo**（那一路要过 HTTP
        才带签名）。壳里不过 HTTP，`secret` 是 `current_app.config["TOKEN"]`，
        壳里这一支**直接用账号编号**（`LaunchOptions(selected, secret)` 传进去的那个就是
        `accounts()` 的键，而 `accounts()` 里 `found` 的键是**真账号编号**）。
        所以壳里 `selected` 传真编号、`secret` 只用来算 hmac（传什么都行）"""
        import steam_apex_options

        try:
            _folder, found = steam_apex_options.accounts("")
        except Exception:  # noqa: BLE001  Steam 没装 / 读不了
            found = {}
        self.steam_pick.clear()
        #: ⚠ `accounts()` 回 `{加密或真账号编号: (账号编号, 昵称)}` —— 排序键是
        #: **昵称**（`one[1][1]`）；原来写 `str(one[1])` 是拿整个元组比的，
        #: 等于按账号编号排（下拉里一列数字串，人看不出哪个是哪个）
        for _number, pair in sorted(found.items(), key=lambda one: str(one[1][1] if isinstance(one[1], tuple)
                                                                      else one[1])):
            name = pair[1] if isinstance(pair, tuple) else pair
            number = pair[0] if isinstance(pair, tuple) else _number
            self.steam_pick.addItem(str(name or "—"), str(number))
        count = len(found)
        self.steam_pick.setVisible(count > 0)
        self.steam_load.setVisible(count > 0)
        self.steam_status.setText(f"找到 {count} 个账号" if count else "这台电脑上没读到 Steam 账号")
        return found

    def _read_steam(self):
        """`#apex-steam-load`：读那一个账号现在的 Apex 启动项（**只读不改**，`:67` 那句）。"""
        import steam_apex_options

        number = str(self.steam_pick.currentData() or "")
        try:
            text = steam_apex_options.LaunchOptions(number, "").current
        except Exception as error:  # noqa: BLE001  ConfigError 那一族全是给人看的话
            text = ""
            self.steam_status.setText(str(error))
            return ""
        self.steam_status.setText(text or "那个账号没有自定义启动项")
        if text:
            self.import_line(text)
        return text

    def where_card(self):
        """右栏底下「贴到哪儿」那块（`_tools_launch_mine.html:99-105` 那个 `.lo-where`）。

        ⚠ 第 113 轮抓图抓出来的：壳里零个引用（`launch_options.WHERE` 只有
        `tools_apex_help.html` 那四张说明卡在用）。"""
        card = QFrame()
        card.setObjectName("evoLoBasket")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        title = QLabel(WHERE_TITLE)
        title.setObjectName("evoLoBasketTitle")
        box.addWidget(title)
        for name, path in WHERE:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            left = QLabel(name)
            left.setObjectName("evoLoWhereName")
            row.addWidget(left, 0)
            right = QLabel(path)
            right.setObjectName("evoLoNote")
            right.setWordWrap(True)
            row.addWidget(right, 1)
            box.addLayout(row)
        return card

    def import_row(self):
        """「导入已有启动项」那一格（`_build_items` 建完按位置插进 `items_box`）。"""
        return getattr(self, "_import_card", None)

    def import_line(self, text):
        """一整行 → 勾上对应那几项（`importLaunch()`，JS `:194-201`）。回一句话给状态那格。

        空 → 「请粘贴要导入的启动项」；超 2000 或带换行 → 「启动项须为一行文字，最多 2000 字符」；
        引号没闭合（`parse_launch` 回 `None`）→ 「请检查启动项的引号有没有闭合」；
        有认不出的词 → 整行进「自己加」（JS `:183` 那句注释的理由）；否则 → 「已导入 N 项。」"""
        line = str(text or "").strip()
        if not line:
            self._say_import(ERR_IMPORT_EMPTY, True)
            return ERR_IMPORT_EMPTY
        if len(line) > ARGS_MAX_DEFAULT * 100 or "\n" in line or "\r" in line:
            self._say_import(ERR_IMPORT_ONE_LINE, True)
            return ERR_IMPORT_ONE_LINE
        got = parse_launch(line, self._entries)
        if got is None:
            self._say_import(ERR_IMPORT_QUOTE, True)
            return ERR_IMPORT_QUOTE
        if not got["on"]:
            self._import_before = dump_state({"picked": self._chosen, "extra": self.cmd.extra_text(),
                                              "tips": [{"args": one} for one in self.tips.args_list()]})
            self._chosen = {}
            self.cmd.extra.setText(got["extra"])
            self._item_picked({"id": "", "args": "", "set": "", "on": False})
            self._say_import(f"含自定义或冲突参数，整行已放到「自己加」。")
            self.import_undo.setVisible(True)
            return "含自定义或冲突参数，整行已放到「自己加」。"
        self._import_before = dump_state({"picked": self._chosen, "extra": self.cmd.extra_text(),
                                          "tips": [{"args": one} for one in self.tips.args_list()]})
        for id_, values in (got["fields"] or {}).items():
            widget = self.item(id_)
            if widget is None:
                continue
            # `parse_launch` 认出来的数字先填进那几格，`widget.line()` 才拼得对
            # （`args` 是 `+fps_max {fps}` 那种带占位符的模板，见 `launch_options.py:26`）
            for key, value in (values or {}).items():
                row = widget.fields.get(key)
                if row is not None:
                    row.set_value(value)
        chosen = {}
        for id_ in got["on"]:
            widget = self.item(id_)
            if widget is None:
                continue
            chosen, _dropped = pick_group(chosen, id_, widget._group)
            chosen[id_] = {"args": widget.line(), "set": widget._group}
        self._chosen = chosen
        self.cmd.set_chosen(self._chosen)
        for one in self.items:
            one.set_picked(one.id() in self._chosen)
        self._persist()
        word = "含自定义或冲突参数，整行已放到「自己加」。" if got["extra"] else f"已导入 {len(chosen)} 项。"
        self._say_import(word)
        self.import_undo.setVisible(True)
        return word

    def _undo_import(self):
        """「撤销导入」（`lo-import-undo`，JS `:215-219`）。"""
        got = launch_state(self._import_before) if self._import_before else None
        self.import_undo.setVisible(False)
        self._import_before = None
        if not got:
            return 0
        self._restore(got)
        self._persist()
        return len(self._chosen)

    def _say_import(self, text, error=False):
        self.import_status.setText(text)
        self.import_status.setProperty("error", bool(error))

    def _item_picked(self, data):
        """勾一项 / 拿掉一项：重拼右边那一行。

        同一个 `set` 的「选一个」互相替换（`pick_group`），被换掉那个的勾也得掉。
        `data` 是 `LaunchItem.picked` 那个 `{id, args, set, on}`。"""
        got = dict(data or {})
        id_ = str(got.get("id") or "")
        set_id = str(got.get("set") or "")
        if got.get("on"):
            self._chosen, _dropped = pick_group(self._chosen, id_, set_id)
            self._chosen[id_] = {"args": got.get("args") or "", "set": set_id}
        else:
            self._chosen.pop(id_, None)
        self.cmd.set_chosen(self._chosen)
        for one in self.items:
            one.set_picked(one.id() in self._chosen)
        self._persist()
        return len(self._chosen)

    def _persist(self):
        """存盘（网页那边是 `localStorage.setItem`）。存不进去也不影响用。"""
        return save_launch({"picked": self._chosen, "extra": self.cmd.extra_text(),
                            "tips": [{"args": one} for one in self.tips.args_list()]})

    def _restore(self, state):
        """把上次那份摆回去：勾上、自己加那一格、「抄作业」挂进来的那几行。"""
        got = launch_state(state)
        # ⚠ `self._chosen` 是这一页的、`self.cmd._chosen` 是右边那一行的 ——
        # 两个都要摆（只 `cmd.set_chosen()` 的话勾不回来）
        self._chosen = dict(got["picked"])
        self.cmd.set_chosen(self._chosen)
        for one in self.items:
            one.set_picked(one.id() in self._chosen)
        if got["extra"]:
            self.cmd.extra.setText(got["extra"])
        if got["tips"]:
            self.tips.set_tips(got["tips"], None)
        self.cmd.set_chosen(self._chosen)
        return got

    def picked_ids(self):
        """现在装进框的那些 id（按页面上的顺序）。"""
        return [one.id() for one in self.items if one.id() in self._chosen]

    def item(self, id_):
        for one in self.items:
            if one.id() == id_:
                return one
        return None

    def command(self):
        return self.cmd.command()

    def clear_copy(self):
        """清掉挂进来的方案行（`fill_copy` 每次重挂前先清）。"""
        for widget in self._copy_rows:
            self.copy_box.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
        self._copy_rows = []
        return 0

    #: 挂进来的方案行（`clear_copy` / `fill_copy` 用）
    _copy_rows = ()

    def add_copy_row(self, widget):
        """往「抄作业」那一栏塞一行方案。"""
        self.copy_box.insertWidget(self.copy_box.count() - 1, widget)
        self._copy_rows = (*self._copy_rows, widget)
        return widget

    def apply_theme(self):
        colors = self.colors()
        self.copy_state.setStyleSheet(f"color: {colors['muted']}; font-size: 11px;")
        for key, button in self.tab_buttons.items():
            button.label.setStyleSheet(f"color: {colors['text'] if key == self._tab else colors['muted']}; "
                                       f"font-size: 13px; font-weight: 600;")
        self.cmd.apply_theme()
        self.tips.apply_theme()
        for one in self.items:
            one.apply_theme()
        return self


def launch_page(groups=None, order=None, tips=None, me=None, signed_in=True):
    return LaunchPage(groups=groups, order=order, tips=tips, me=me, signed_in=signed_in)


def attach_launch(page, groups=None, order=None, tips=None, me=None, signed_in=True):
    got = LaunchPage(groups=groups, order=order, tips=tips, me=me, signed_in=signed_in)
    if isinstance(page, QWidget):
        page._launch = got
    return got


__all__ += ["SHARE_MINE", "TIPS_MINE", "CREDIT_TAIL",
            "_T2", "FieldRow", "LaunchItem", "CmdBox", "QPushButton2", "TipsRow", "TipsList", "PresetRow",
            "ShareDialog", "TipDialog", "LaunchPage", "launch_page", "attach_launch", "preset_line"]
