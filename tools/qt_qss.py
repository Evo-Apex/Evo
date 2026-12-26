"""第十二把尺子：`objectName` ↔ QSS 覆盖表（第 121 轮）。

十一把尺子量的是**字串**（`qt_copy`）、**声明**（`qt_complete`）、**按钮**（`qt_dead`）、
**摆位**（`qt_place`）、**对齐**（`qt_align`）、**底色**（`qt_bgcheck`）、**对比度**
（`qt_contrast`）、**挤不挤**（`qt_squeeze`）、**素材**（`qt_assets`）、**Flask 栈**
（`qt_flask`）、**包体积**（`qt_bench`）—— 没有一本量「**这个 `objectName` 在 QSS 里有没有
规则**」。第 120 轮抓图核出来右列三处（双竖滚动条 / 横滚动条 / 四块没卡框）全是这一类：
壳里挂了名字、QSS 一个字没提，于是它吃通用 `QWidget { background: $bg }` 那条，
白卡片上多一块页面底色的方块。

三张表：

1. **有名没按名字的规则** —— `setObjectName("evoX")` 在 `code/` 里挂着，`qt_theme` 那张 QSS
   里 `#evoX` 一条都没写。每一行带上「靠什么兜底」：
   - `属性 [card="true"]` / `[muted="true"]` / `[page="true"]` —— 动态属性选择器压得住
   - `通用 QWidget` —— 只有那条 `QWidget { background: $bg }`，卡片里就是**一块底色方块**
   - `真裸` —— 两样都没有（这种只有靠 `QPalette` 和继承画出来）
2. **只有伪状态** —— 有 `#evoX:hover` / `#evoX:focus` 那几条，静态那一档没有
3. **死规则** —— QSS 里有 `#evoX`，`code/` 里没人 `setObjectName`（⚠ 名字拼出来的那 11 处
   动态名不在扫描范围，见下面 `dynamic`）

    python tools/qt_qss.py                       # 三张表（源码扫描，不建窗口，一秒多）
    python tools/qt_qss.py --page settings       # 只看设置页那一支的模块
    python tools/qt_qss.py --ceiling 40          # 第一张表 ≤ 40 就算过（exit 0）
    python tools/qt_qss.py --top 30              # 第一张表列前 30 行
    python tools/qt_qss.py --json                # 机器账
    python tools/qt_qss.py --live                # 建窗，逐页真树（名字 + 属性 + 滚动条策略都真）
    python tools/qt_qss.py --policy              # = --live 那张小表：每个 QScrollArea 两个策略

⚠ 源码扫描那一趟**不建窗口**：`ast` 扫 `code/*.py` 的 `setObjectName` / `setProperty`，
QSS 那一头直接 `qt_theme.stylesheet()`（`string.Template.safe_substitute` 是纯字符串，
不需要 `QApplication`）。所以缺省那一趟快，代价是**猜**两处：
- 名字是 f-string 拼的（`setObjectName(f"evoRow{i}")`）扫不出来 → 单列一张 `dynamic` 清单
- `--page` 那一档按 `PAGE_MODULES` 那张表**猜**模块 → `--live` 是 `win._pages[key]` 真子树

⚠ 属性选择器那一档：Python 子类在 QSS 里认不了类名（没有 `Q_OBJECT`，
`metaObject().className()` 还是 `QFrame`），所以 `code/qt_theme.py:113` 那张表里
自定义控件一律走 `[card="true"]` 这种动态属性 —— 这把尺子把三种属性选择器都当兜底算。

⚠ 铁律 11（`tools/qt_shots.py` 和 `code/qt_shots.py` 同名）：这里要 `qt_shots._pick_db()`，
照 `tools/qt_bgcheck.py:47` 那个办法**按路径加载**（`importlib.util.spec_from_file_location`），
不走 `import qt_shots`。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent / "code"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
#: `qt_theme`（那张 QSS 的正本）在 `code/` 里。⚠ 只插 `code/`，`tools/` 已经在前面 ——
#: 铁律 11 那条同名坑（`tools/qt_shots.py` vs `code/qt_shots.py`）靠 `_load_shots()`
#: 按路径加载绕开，不走 `import qt_shots`
if str(CODE) not in sys.path:
    sys.path.insert(1, str(CODE))


def _load_shots():
    """`qt_shots.py` 那一份（同目录），按路径加载 —— 铁律 11，照 `qt_bgcheck.py:47`。"""
    import importlib.util

    path = HERE / "qt_shots.py"
    spec = importlib.util.spec_from_file_location("qt_shots_ruler", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["qt_shots_ruler"] = module
    spec.loader.exec_module(module)
    return module


#: 页名 → 哪些 `code/qt_*.py` 里挂着这一页的控件。
#: ⚠ 这是**猜**的那一份（源码扫描那一趟用）；`--live` 走 `win._pages[key]` 真子树，不用这张表。
#: 抄的是 `qt_app.py:1394 _make_page()` 那一支（`key == "overview"` 那一串 if）
PAGE_MODULES = {
    "overview": ("qt_overview",),
    "matches": ("qt_matches", "qt_detail", "qt_filters", "qt_model", "qt_scrims"),
    "recordings": ("qt_recordings", "qt_recordings_watch", "qt_rec_edit", "qt_rec_settings", "qt_clips"),
    "stats": ("qt_stats", "qt_stats_tables", "qt_stats_small", "qt_notices_small"),
    "packs": ("qt_packs",),
    "esports": ("qt_esports", "qt_esports_watch", "qt_scrims", "qt_recommend", "qt_watch"),
    "tools": ("qt_tools", "qt_launch", "qt_apex_settings", "qt_calibration", "apex_config_edit",
              "qt_shots"),
    "feedback": ("qt_feedback",),
    "settings": ("qt_settings", "qt_theme", "qt_rec_settings", "qt_notices_small",
                 "qt_apex_settings", "qt_calibration", "qt_ask", "qt_calibration"),
    "account": ("qt_account", "qt_cloud"),
}

#: QSS 里那三种动态属性选择器（`code/qt_theme.py:113` 那张表的规矩）
PROPS = ("card", "muted", "page")

#: 第一张表的上限（第 121 轮量到 350、第 122 轮补成族降到 100、**第 123 轮降 0**）。
#: 和 `qt_copy` 那个 `STRICT_CEILING` 一路：**只许降** —— 谁新加一个 `setObjectName`
#: 没写 QSS，这一趟就红。要降就改这个数，别改调用。
#: ⚠ 第 122 轮留 100 是给六个 concurrently 改壳的人兜底（谁加一个名没写 QSS 就红一次）——
#: 第 123 轮六个人都交完账了，兜底收掉：**以后新增 objectName 必须同时加规则**，
#: `--page` 那一支能立刻指出是谁（`tools/qt_qss.py --page settings` 只量那一支）
QSS_CEILING = 0

#: 算「状态伪类」的那些（`:` 一个冒号）—— `::handle` `::item` 那种双冒号是**子控件**，不算
STATES = re.compile(r"(?<!:):(hover|focus|pressed|checked|disabled|selected|active|on|off|menuitem)\b")
COMMENT = re.compile(r"/\*.*?\*/", re.S)
#: ⚠ QSS 里除了 `/* */`，还有一批**`# ` 开头的散文行**（第 121 轮量到 3 处，
#: 例如 `qt_theme.py:423` 那一块：``# 通用那条 `QWidget { background: $bg }` 在 QScrollArea 上…``）。
#: QSS 不认 `#` 注释，那些行是写给读代码的人的 —— 但**里面带着 `{ }`**，
#: 于是我的规则正则 `([^{}]+)\{([^{}]*)\}` 把注释里那对花括号当成一条规则，
#: 选择器变成「前面一整片散文 + `QWidget#evoKdCurve`」，`evoKdCurve` 就假装有了规则。
#: 所以先按行抹掉两种噪声：`/* */` 块、`# ` 开头的散文行（选择器是 `#evoX`，中间没空格）
PROSE = re.compile(r"^[ \t]*(?:(?<!---)#[ \t]|`).*", re.M)
#: ⚠ **井号散文闸**（第 122 轮 lead 转 agent-1 那条）：上面那个 `PROSE` 是「抹掉它好解析」，
#: 这一个函数是「报出来」—— `# ` 后面跟空格或中文的那些行。
#: 为什么单独记一把尺子：QSS **不认 `#` 注释**，Qt 只在 stderr 说一句
#: `Could not parse application stylesheet`，然后**整张表从断点往后全丢**
#: （agent-1 量到 56572 字符那张表里 21000 往后那 63% 一条都没生效）。
#: 判据跟 `test_qt_shell.qss_checks()` 那六条一样：`#evoSidebar { … }` 是**正经 ID 选择器**，
#: 要挑的是 `#` 后面紧跟空格、tab 或者中文的。第一版写 `startswith("#")` → 300 多条假警报。
PROSE_HASH = re.compile(r"^[ \t]*#(?=[ \t]|[\u4e00-\u9fff])")
#: 井号散文行的上限：**只许降**（第 122 轮量到 0 行 —— agent-1 把 `qt_theme.py:530-547`
#: 那七行井号注释改成 `/* */` 了，正是这一档拦着的那种）
PROSE_CEILING = 0
CLASS_SEL = re.compile(r"(?<![\w-])\.([A-Za-z][\w-]*)")
ID_IN_SEL = re.compile(r"#([A-Za-z_][A-Za-z0-9_-]*)")
PROP_SEL = re.compile(r"\[\s*([A-Za-z_][\w-]*)\s*=\s*\"?([^\]\"]*)\"?\s*\]")
TYPE_SEL = re.compile(r"(?<![#.\[])(?<!:)\b([A-Z][A-Za-z0-9_]*)\b")


def _decomment(text: str) -> str:
    """QSS 噪声抹成等长空白 —— 保行号（`--json` 里每一行带 QSS 行号）。

    两样：`/* */` 块、`# ` 开头（或者反引号开头）的散文行。都抹成空格不删行，
    这样 `--json` 里报的行号还是 `qt_theme.py` 里真正的行号。
    """
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))

    text = COMMENT.sub(blank, text)
    return PROSE.sub(blank, text)


#: 「两套都挂」的上限：**只许降**。第 123 轮量到 13 处，第 124 轮 agent-2/3/4 三家把壳里那
#: 13 处 `setStyleSheet` 全拆了（`qt_side.py` 8 / `qt_ask.py` 3 / `qt_recordings_watch.py` 1 /
#: `qt_scrims.py` 1）→ **13 → 0**。以后谁再在壳里写 `setStyleSheet("QFrame#名字 {…}")` 就红
#: ⚠ 这一档是 agent-4 那条口径的机器版（第 108/112 类的新子型）：`qt_contrast` 那 1 处的真身是
#: `admin_style(theme="dark")` 签名默认 `"dark"` + 建的时候调一次、`apply_theme()` 里没有第二次
#: → light 底下永远看不到浅色；最值钱的是**控件级 `setStyleSheet` 又盖过 `qt_theme.py` 那条
#: `#evoEsAdmin`** —— 两套都跟着走。⇒ 要 QSS 的地方，要么走 QSS 那一套、要么走
#: `apply_theme` 那一套，别两套都挂
DOUBLE_CEILING = 0


def double_styles():
    """壳里 `setStyleSheet(...)` 里出现 `#名字`、而 `qt_theme.py` 那个名字**也有规则**的那些。

    两套都挂的账。控件级 `setStyleSheet` 的 specificity 永远赢（它直接挂在控件上），
    于是 `qt_theme.py` 里那条规则**白写** —— 而换主题的时候只有 QSS 那一套会重刷，
    控件级那套要等下一次 `setStyleSheet`。第 123 轮量到 13 处（`qt_side.py` 一家 6 处）。

    ⚠ 只认**字面量里**的 `#名字`：f-string 拼出来的那部分（`f"QLabel#evoX{{color:{c}}}"`）
    名字还在字面量里，所以 `ast.get_source_segment()` 拿原文比 `re.findall` 就够。
    """
    rules = qss_rules()
    qss_ids = set()
    for rule in rules:
        qss_ids |= set(rule["ids"])
    if not qss_ids:
        return []
    out = []
    for path in sorted(CODE.glob("qt_*.py")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for row in _both_hits(text, qss_ids):
            row["file"] = path.name
            out.append(row)
    return out


def _both_hits(text: str, qss_ids):
    """一段 Python 源码里「`setStyleSheet(...)` 字面量里出现 `#名字`、`#名字` 在 `qss_ids` 里」。

    ⚠ 独立成纯函数是给测试用的：真壳里那 13 处第 124 轮全拆了（`DOUBLE_CEILING` 降到 0），
    `both` 那一组要靠这一档喂合成源码验判定。
    ⚠ 只认**字面量里**的 `#名字`：f-string 拼出来的那部分名字还在字面量里
    （`f"QLabel#evoX{{color:{c}}}"` 那个 `#evoX` 照样认得）。"""
    out = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name != "setStyleSheet":
            continue
        seg = ast.get_source_segment(text, node) or ""
        for one in re.findall(r"#([A-Za-z][A-Za-z0-9_-]*)", seg):
            if one in qss_ids:
                out.append({"line": node.lineno, "name": one,
                            "code": seg.splitlines()[0].strip()[:64]})
    return out


def prose_lines(theme: str = "dark"):
    """`qt_theme._BASE_QSS` 里那几行**井号散文** —— `[{line, text}]`，`line` 是 `qt_theme.py` 里的真行号。

    量的是 `qt_theme._BASE_QSS` 这个**源码常量**（不是 `stylesheet()` 展开后的文本），
    两个理由：一是不用 `$` 展开也看得清原文，二是行号能直接对回 `qt_theme.py`
    （`_BASE_QSS` 起始行的 `lineno` 用 `ast` 找，减 1 加上常量自己的行偏移）。
    ⚠ 第 122 轮起 `PROSE_CEILING = 0`：有一行就红。"""
    import ast
    import qt_theme  # noqa: PLC0415

    text = qt_theme._BASE_QSS
    #: 常量在 `qt_theme.py` 里占几行 → 起始行号
    offset = 0
    try:
        tree = ast.parse(Path(qt_theme.__file__).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "_BASE_QSS" for t in node.targets):
                #: 常量第一行 = 赋值语句那一行的下一行（`_BASE_QSS = """…`）
                offset = node.lineno
                break
    except (OSError, SyntaxError):
        offset = 0
    out = []
    for i, line in enumerate(text.splitlines()):
        if PROSE_HASH.match(line):
            #: `_BASE_QSS = """` 那一行是 `offset`，内容第一行就是 `offset + 1`
            out.append({"line": i + 1 + offset, "text": line.strip()[:96]})
    return out


def parse_qss(text: str):
    """那一整张 QSS → 规则表。

    返回 `[{sel, line, body, ids, props, states, types}]`：
    - `ids`：`#evoSidebar` 那种名字选择器（一条选择器里可以有好几个）
    - `props`：`[card="true"]` 那种动态属性选择器 → `{名字: 值}`
    - `states`：`:hover` `:focus` 这些**状态**（双冒号的子控件不算，`::handle` 是子控件）
    - `types`：`QWidget` `QFrame` 这些类型选择器（自定义子类认不了，只能靠属性和名字）
    """
    body = _decomment(text)
    rules = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", body):
        raw, decl = m.group(1), m.group(2)
        line = body.count("\n", 0, m.start()) + 1
        for sel in raw.split(","):
            sel = " ".join(sel.split())
            if not sel:
                continue
            states = set(STATES.findall(sel))
            rules.append({"sel": sel, "line": line, "body": decl,
                          "ids": ID_IN_SEL.findall(sel),
                          "props": dict(PROP_SEL.findall(sel)),
                          "states": states,
                          "types": TYPE_SEL.findall(sel)})
    return rules


def qss_rules(theme: str = "dark"):
    import qt_theme  # noqa: PLC0415

    return parse_qss(qt_theme.stylesheet(theme))


def scan_source(root: Path = CODE):
    """`code/*.py` 里每一个 `setObjectName` / `setProperty` / 滚动条策略。

    返回 `(names, props, dynamic, policies)`：
    - `names`：`{名字: [(文件, 行号)]}`
    - `props`：`{属性名: {名字: [(文件, 行号)]}}`（`setProperty("card", True)` 那一族；
      名字取同一个类里最近的那个 `setObjectName`，取不到就算 `?`）
    - `dynamic`：名字是拼出来的那些（f-string / 变量），扫不出字面量
    - `policies`：`setHorizontalScrollBarPolicy(...)` / `setVertical…` 那些调用
    """
    names = defaultdict(list)
    props = defaultdict(lambda: defaultdict(list))
    dynamic = []
    policies = []
    for path in sorted(root.glob("*.py")):
        text = path.open(encoding="utf-8", newline="").read().replace("\r\n", "\n")
        try:
            tree = ast.parse(text)
        except SyntaxError:  # noqa: PERF203
            continue
        #: 同一个类里最近的那个名字 —— `setProperty` 那一行本身不带名字，
        #: 靠「往上找同类的 `setObjectName`」把它挂到名字上（挂不上算 `?`）
        owner = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                last = None
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
                            and sub.func.attr == "setObjectName" and sub.args
                            and isinstance(sub.args[0], ast.Constant)):
                        last = sub.args[0].value
                if last:
                    owner[node.name] = last
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            attr = node.func.attr
            if attr == "setObjectName" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    names[arg.value].append((path.name, node.lineno))
                else:
                    snippet = text.splitlines()[node.lineno - 1].strip()[:70]
                    dynamic.append({"file": path.name, "line": node.lineno, "code": snippet})
            elif attr == "setProperty" and len(node.args) >= 2:
                key = node.args[0]
                if not isinstance(key, ast.Constant):
                    continue
                who = owner.get(_class_of(node), None)
                if who is None:
                    #: 不在类里那一档：往前找最近一行 `setObjectName`
                    who = _nearest_name(text, node.lineno)
                props[key.value][who or "?"].append((path.name, node.lineno))
            elif attr in ("setHorizontalScrollBarPolicy", "setVerticalScrollBarPolicy"):
                arg = node.args[0] if node.args else None
                value = arg.value if isinstance(arg, ast.Constant) else (
                    ast.unparse(arg)[:40] if arg is not None else None)
                policies.append({"file": path.name, "line": node.lineno,
                                 "axis": "横" if attr.startswith("setH") else "竖",
                                 "policy": value})
    return dict(names), {k: dict(v) for k, v in props.items()}, dynamic, policies


def string_literals(root: Path = CODE) -> dict:
    """`code/*.py` 里出现过的每一个字符串字面量 → `{字串: 文件:行}`。

    治表 3 那批**假死规则**：`qt_matches.py:185` 是
    `button.setObjectName("evoUnfavPrimary" if primary else "evoUnfavButton")` —— 名字在
    `ast` 里是三元表达式的两个分支，不是 `setObjectName` 的直接参数，源码那一趟扫不出来；
    `qt_chrome.py:132` 那种 `setObjectName(object_name)` 同理（`evoWinBtn` / `evoWinClose`
    都是这么挂的，`--live` 一走就有）。所以死规则那一趟再拿这张表兜一遍：
    名字在 `code/` 里当过字面量的，标「拼出来的」，不算死。
    """
    seen = {}
    for path in sorted(root.glob("*.py")):
        try:
            tree = ast.parse(path.open(encoding="utf-8", newline="").read().replace("\r\n", "\n"))
        except SyntaxError:  # noqa: PERF203
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
                seen.setdefault(node.value, f"{path.name}:{node.lineno}")
    return seen


def _class_of(node) -> str | None:
    """从任意节点往上找最近的 `ClassDef` 名字（`ast.walk` 没有父指针，靠调用方传的那棵树一层层找）。"""
    parent = getattr(node, "_parent", None)
    return parent.name if isinstance(parent, ast.ClassDef) else None


def _nearest_name(text: str, line: int) -> str | None:
    """往上（最多 40 行）找最近一句 `setObjectName("…")` —— 模块级建控件那种写法。"""
    lines = text.splitlines()
    for idx in range(min(line, len(lines)) - 1, max(line - 41, -1), -1):
        hit = re.search(r'setObjectName\(\s*"([^"]+)"', lines[idx])
        if hit:
            return hit.group(1)
    return None


def coverage(props: str, rules) -> str:
    """这个名字没有按名字的规则时，靠什么画出来（三档）。

    - `属性 [card="true"]` 那一档 —— 动态属性选择器**真的压得住**，卡框圆角底色都有
    - `只吃通用` —— 只有 `QWidget { background: $bg }` 那条：卡片里就是一块页面底色的方块
      （第 113 轮 `qt_bgcheck` 量出来的那种）。这一档就是「真裸」的实际样子，
      因为 `*` 和 `QWidget` 两条通用规则永远都在，没有它们反而见不到
    - `真裸` —— 连通用那条都匹配不上（自定义类型 + 没属性 + 没名字）
    """
    if props and props in PROPS:
        for rule in rules:
            if props in rule["props"] and not rule["states"]:
                return f'属性 [{props}="{rule["props"][props]}"]'
    for rule in rules:
        if not rule["ids"] and not rule["states"] and set(rule["types"]) & {
                "QWidget", "QFrame", "QLabel", "QPushButton", "QScrollArea"}:
            return "只吃通用"
    return "真裸"


def tables(rules, names, props):
    """三张表 + 兜底那一列。"""
    by_id = defaultdict(list)
    for rule in rules:
        for ident in rule["ids"]:
            by_id[ident].append(rule)
    #: 名字 → 它身上挂了哪几个属性（`card` / `muted` / `page`）
    prop_of = {}
    for prop, who in props.items():
        for name, sites in who.items():
            if name and name != "?":
                prop_of.setdefault(name, []).append(prop)

    no_rule, pseudo_only, covered = [], [], 0
    pseudo_names = []
    for name, sites in sorted(names.items()):
        mine = by_id.get(name, [])
        if not mine:
            no_rule.append({"name": name, "sites": len(sites), "where": f"{sites[0][0]}:{sites[0][1]}",
                            "props": prop_of.get(name, []),
                            "covers": coverage((prop_of.get(name) or [None])[0], rules)})
            continue
        states = {s for rule in mine for s in rule["states"]}
        if states:
            pseudo_names.append({"name": name, "states": sorted(states), "sites": len(sites)})
        statics = [rule for rule in mine if not rule["states"]]
        if not statics:
            pseudo_only.append({"name": name, "sites": len(sites), "where": f"{sites[0][0]}:{sites[0][1]}",
                                "states": sorted({s for rule in mine for s in rule["states"]})})
        else:
            covered += 1
    #: 表 1 排序：真裸 → 只吃通用 → 属性兜底，同一档里处数多的在前（搬进这里是为了
    #: `tests/test_qt_qss.py` 和命令行看到同一份顺序）
    order = {"真裸": 0, "只吃通用": 1}
    no_rule.sort(key=lambda r: (order.get("属性" if r["covers"].startswith("属性") else r["covers"], 2),
                                -r["sites"], r["name"]))

    dead = []
    live_names = set(names)
    for ident, mine in sorted(by_id.items()):
        if ident in live_names:
            continue
        #: ⚠ `.nav-label` 那种**类选择器**：QSS 认不了 Python 子类的类名
        #: （没有 `Q_OBJECT`，`metaObject().className()` 还是 `QFrame`），所以这一条
        #: 永远选不中任何东西 —— `#evoCollapsed .nav-label` 就是这一类（第 121 轮量到）
        classes = {c for rule in mine for c in CLASS_SEL.findall(rule["sel"])}
        dead.append({"name": ident, "rules": len(mine), "qss": f"qt_theme.py:{mine[0]['line']}",
                     "classes": sorted(classes), "sels": [rule["sel"] for rule in mine[:3]]})
    return {"no_rule": no_rule, "pseudo_only": pseudo_only, "dead": dead, "covered": covered,
            "prop_of": prop_of, "pseudo_names": pseudo_names}


def live_scan(page: str | None, db: str, theme: str):
    """建一个真窗口（离屏），逐页走真树。

    返回 `{页名: [{name, cls, props, h, v, visible, size}]}` + `__all__` 那一份全树。
    ⚠ 离屏那一路 `grab()` 出来是豆腐（铁律：`qt_shots` 那份文档开头），但这把尺子
    **不抓图**，只问 `objectName()` / `property()` / 两个滚动条策略 —— 离屏够用
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import qt_app  # noqa: PLC0415
    import qt_audit  # noqa: PLC0415

    if db and Path(db).is_file():
        qt_audit.set_data_dir(Path(db).parent)
    from PySide6.QtWidgets import QScrollArea, QWidget  # noqa: PLC0415

    app, win = qt_app.build(["--db", db, "--theme", theme])
    win.resize(1280, 860)
    win.show()
    for _ in range(300):
        app.processEvents()
    out = {}
    #: ⚠ `win._pages` 是**懒**的（`show_page` 第一次来那一页先摆骨架、下一帧建真页），
    #: 建窗完的那一刻里面只有总览页一页 —— 拿它当名单就只走了一页（第 121 轮撞上：
    #: 十页只量出 2 个滚动区）。名单永远走 `nav.NAV` 那九项 + 账户页
    keys = [page] if page else _page_keys(win)
    for key in keys:
        try:
            win.show_page(key)
        except Exception:  # noqa: BLE001  某一页建不起来不该带走整趟
            continue
        for _ in range(220):
            app.processEvents()
        page_widget = getattr(win, "_pages", {}).get(key)
        roots = [page_widget] if page_widget is not None else [win]
        rows = []
        for root in roots:
            for widget in [root] + root.findChildren(QWidget) if hasattr(root, "findChildren") else [root]:
                if not isinstance(widget, QWidget):
                    continue
                rows.append(_row(widget, QScrollArea))
        out[key] = rows
    win.close()
    for _ in range(30):
        app.processEvents()
    out["__win__"] = [_row(win, QScrollArea)] + [
        _row(w, QScrollArea) for w in win.findChildren(QWidget)]
    return out


def _page_keys(win):
    """九页 + 账户页（`code/nav.py:11 NAV` 那九项 + `account.page`，`--live` 缺省那一串）。"""
    import nav  # noqa: PLC0415

    return [key for key, _label in nav.NAV] + ["account.page"]


def _row(widget, scroll_cls) -> dict:
    from PySide6.QtWidgets import QScrollArea  # noqa: PLC0415

    row = {"name": widget.objectName() or "", "cls": type(widget).__name__,
           "props": {p: widget.property(p) for p in PROPS if widget.property(p) is not None},
           "visible": bool(widget.isVisible()), "size": f"{widget.width()}×{widget.height()}",
           "w": widget.width(), "h_px": widget.height(),
           "parent": (widget.parentWidget().objectName() if widget.parentWidget() else "")}
    if isinstance(widget, QScrollArea):
        row["h"] = _policy_name(widget.horizontalScrollBarPolicy())
        row["v"] = _policy_name(widget.verticalScrollBarPolicy())
        #: 横向**溢出多少像素**（第 121 轮）：`需要才开` 不等于「没有横滚动条」——
        #: 里面那块比 viewport 宽一像素，横条就出来了（lead 第 120 轮核设置页右列
        #: 那根灰条就是这一类）。所以量内容宽减视口宽，> 0 就是会出横条
        inner = widget.widget()
        if inner is not None:
            row["h_over"] = inner.sizeHint().width() - widget.viewport().width()
            row["v_over"] = inner.sizeHint().height() - widget.viewport().height()
        else:
            row["h_over"] = row["v_over"] = None
    return row


#: `Qt.ScrollBarPolicy` 三个值（离屏那一趟 `horizontalScrollBarPolicy()` 给的就是 int）
_POLICY_INT = {0: "常开", 1: "常关", 2: "需要才开"}


def _policy_name(value) -> str:
    if isinstance(value, int):
        return _POLICY_INT.get(value, str(value))
    text = str(value).split(".")[-1]
    return {"AlwaysOn": "常开", "AlwaysOff": "常关", "AsNeeded": "需要才开",
            "ScrollBarAsNeeded": "需要才开", "ScrollBarAlwaysOn": "常开",
            "ScrollBarAlwaysOff": "常关"}.get(text, text)


def soft_dead(dead):
    """表 3 那一批先过两道，返回 `(软死, 真死, 软死)` 三份。

    1. `tools/` `tests/` 里 `setObjectName` 过的 —— 测试自己挂的名字不是死规则
    2. `code/` 里当过**字符串字面量**的 —— 三元 / f-string / 传参那一族
       （`qt_matches.py:185` 那个 `"evoUnfavPrimary" if primary else "evoUnfavButton"`、
       `qt_chrome.py:132` 那个 `setObjectName(object_name)`）

    ⚠ 第 2 条要跳掉 `qt_qss.py` 自己：这把尺子的文档字符串里抄着
    `setObjectName("evoX")` 和那个三元的原话，不跳的话 `evoUnfavPrimary` 就「被 tools 用着」了
    —— **尺子的散文不是用法**。
    """
    other = defaultdict(list)
    for path in list(CODE.parent.glob("tools/*.py")) + list(CODE.parent.glob("tests/*.py")):
        if path.name == "qt_qss.py":
            continue
        text = path.open(encoding="utf-8", newline="").read().replace("\r\n", "\n")
        for m in re.finditer(r'setObjectName\(\s*"([^"]+)"', text):
            other[m.group(1)].append(f"{path.parent.name}/{path.name}")
    literals = string_literals()
    soft = []
    for row in dead:
        hit = other.get(row["name"])
        if hit:
            soft.append({**row, "used_by": hit[0]})
        elif row["name"] in literals:
            soft.append({**row, "used_by": f"拼出来的（{literals[row['name']]}）"})
    #: ⭐ 第 129 轮第三道：**前缀**那一档。`qt_settings.py:3114` 是
    #: `setObjectName("evoNav" + str(key).capitalize())` → 八颗的名字（`evoNavGeneral` …）
    #: 在源码里一个完整字面量都没有，只有前缀 `evoNav` 那一截 ⇒ 拿前缀兜。
    #: ⚠ 放在 `string_literals()` 里不管用（那张表是「源码里出现过的字面量」，
    #: 那八颗的名字不是任何字面量）⇒ 这一道只能放在这儿
    heads = {val: where for val, where in literals.items() if val.startswith("evo") and len(val) >= 4}
    saved = {r["name"] for r in soft}
    keep = []
    for row in dead:
        if row["name"] in saved:
            continue
        head = next((h for h in heads if row["name"].startswith(h) and row["name"] != h), "")
        if head:
            soft.append({**row, "used_by": f"前缀拼出来的（{heads[head]}）"})
        else:
            keep.append(row)
    return soft, keep, soft


class _quiet_stdout:
    """建窗那一趟里谁都可能往 stdout 打话（`_pick_db` 三行验收库清单、`qt_audit.set_data_dir`、
    `qt_app.build` 的插件噪声）—— 配 `--json` 全顶到 JSON 前面，`json.load` 就报
    `Expecting value: line 1 column 3`（第 121 轮撞上两回）。挪到 stderr 去。"""

    def __enter__(self):
        self._keep = sys.stdout
        sys.stdout = sys.stderr
        return self

    def __exit__(self, *_exc):
        sys.stdout = self._keep
        return False


def _ceiling(args, count: int):
    """`--ceiling` 那一档：**没给就走文件里那个 `QSS_CEILING`**、`auto` 同一个数、给数就照给的。

    ⚠ 第 121 轮：原来「没给」= 空才算过，于是**光跑 `python tools/qt_qss.py` 是 exit 1**
    （347 > 0），要加 `--ceiling auto` 才绿 —— 一把尺子自己的缺省退出码是红的，
    `--quick` 那一趟照抄命令行就会跟着红。缺省改成读常量，和 `qt_copy` 的
    `STRICT_CEILING` 一个道理：**那个数只许降**。"""
    if args.ceiling is None or str(args.ceiling).lower() == "auto":
        return QSS_CEILING
    return int(args.ceiling)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="objectName ↔ QSS 覆盖表")
    parser.add_argument("--page", default=None, help="只看这一页（源码那趟按 PAGE_MODULES 猜模块）")
    parser.add_argument("--live", action="store_true", help="建窗逐页走真树（离屏，不抓图）")
    parser.add_argument("--policy", action="store_true", help="滚动条策略那张小表（自动带上 --live）")
    parser.add_argument("--db", default="", help="库（缺省照 qt_shots._pick_db 挑有局的那个）")
    parser.add_argument("--theme", default="dark", choices=("dark", "light"))
    parser.add_argument("--ceiling", default=None,
                        help="第一张表超过这么多条就算没过（缺省 = `auto` = 文件里那个 "
                             "`QSS_CEILING`，只许降；给 0 = 空才算过）")
    parser.add_argument("--top", type=int, default=40, help="第一张表列前几行（默认 40，0 = 全列）")
    parser.add_argument("--all-shells", action="store_true",
                        help="第一张表里把「有属性/通用兜底」的也列出来（缺省只列真裸那些）")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    live = args.live or args.policy
    db = args.db
    if live and not db:
        shots = _load_shots()
        data = os.environ.get("EVO_DATA_DIR") or str(Path(os.path.expandvars("%LOCALAPPDATA%")) / "Evo")
        #: ⚠ `_pick_db()` 自己往 stdout 打三行「验收库缺 1 样…」—— 配 `--json` 就把
        #: 那三行顶到 JSON 前面去了（第 121 轮撞上：`json.load` 报 line 1 column 3）
        #: 所以它那一趟挪到 stderr，`--json` 那一路才干净
        with _quiet_stdout():
            db = shots._pick_db(data)

    rules = qss_rules(args.theme)
    names, props, dynamic, policies = scan_source()
    if args.page:
        want = {f"{mod}.py" for mod in PAGE_MODULES.get(args.page, (args.page,))}
        names = {n: s for n, s in names.items() if any(f == n2 for f, _ in s for n2 in want)}
        props = {p: {n: s for n, s in who.items() if any(f in want for f, _ in s)} for p, who in props.items()}
        props = {p: who for p, who in props.items() if who}
    found = tables(rules, names, props)

    #: 死规则那一趟要排除「名字拼出来的」和「只被 tools/tests 用着的」
    found["dead_used"], found["dead"], found["dead_soft"] = soft_dead(found["dead"])

    if args.policy and live:
        with _quiet_stdout():
            tree = live_scan(args.page, db, args.theme)
        scroll = []
        for key, rows in tree.items():
            if key == "__win__":
                continue
            for row in rows:
                if "h" in row:
                    scroll.append({"page": key, **row})
        win_rows = tree.get("__win__", [])
        scroll_all = [r for r in win_rows if "h" in r]
        found["scroll"] = scroll
        found["scroll_all"] = scroll_all
        found["live"] = tree

    if args.json:
        print(json.dumps({"theme": args.theme, "live": live, "page": args.page,
                          "qss_rules": len(rules), "names": len(names), "props": len(props),
                          "covered": found["covered"],
                          "no_rule": found["no_rule"] if args.all_shells else
                          [r for r in found["no_rule"] if r["covers"] == "真裸"],
                          "no_rule_count": len(found["no_rule"]),
                          "pseudo_only": found["pseudo_only"],
                          "dead": found["dead"], "dead_used_by_tools": found["dead_used"],
                          "dynamic": dynamic, "policies": policies,
                          "scroll": found.get("scroll"), "scroll_all": found.get("scroll_all")},
                         ensure_ascii=False, indent=1))
        top = _ceiling(args, len(found["no_rule"]))
        return 1 if (top is None and found["no_rule"]) or (top is not None and len(found["no_rule"]) > top) else 0

    #: 缺省只列「真裸」那些（既没按名字的规则、也没属性/通用兜底）；`--all-shells` 全列
    #: 三档：`属性` 那一档真压得住 / `只吃通用` 是一块底色方块 / `真裸` 什么都没有
    split = defaultdict(list)
    for row in found["no_rule"]:
        split["属性" if row["covers"].startswith("属性") else ("只吃通用" if row["covers"] == "只吃通用" else "真裸")].append(row)
    bare = split["只吃通用"] + split["真裸"]
    listed = found["no_rule"] if args.all_shells else bare
    #: 表 1 排序：真裸 → 只吃通用 → 属性兜底，同一档里处数多的在前
    #: 顺序在 `tables()` 里排好了（真裸 → 只吃通用 → 属性兜底）

    if not args.quiet:
        print(f"QSS {len(rules)} 条规则、壳里 {len(names)} 个 objectName、"
              f"{len(props)} 种属性　口径 {'真树（离屏）' if live else '源码扫描'}"
              + (f"　只看 {args.page}" if args.page else ""))
        print(f"  按名字有规则 {found['covered']} 个、没按名字的 {len(found['no_rule'])} 个"
              f"（只吃通用 {len(split['只吃通用'])} / 真裸 {len(split['真裸'])} / "
              f"属性兜底 {len(split['属性'])}）、"
              f"只有伪状态 {len(found['pseudo_only'])} 个、死规则 {len(found['dead'])} 个")

    if found["no_rule"] and not args.quiet:
        pick = listed[: args.top] if args.top else listed
        print(f"\n=== 表 1 · 有名没按名字的规则（共 {len(found['no_rule'])} 个："
              f"只吃通用 {len(split['只吃通用'])} / 真裸 {len(split['真裸'])} / "
              f"属性兜底 {len(split['属性'])}，列 {len(pick)} 个）")
        for row in pick:
            tag = "、".join(row["props"]) or "—"
            print(f"  {row['name']:<34} {row['sites']:>2} 处　{row['covers']:<18} 属性 {tag:<10} {row['where']}")
        if args.top and len(pick) < len(listed):
            print(f"  …还有 {len(listed) - len(pick)} 个（--top 0 全列，--all-shells 连兜底的列）")
    if found["pseudo_only"] and not args.quiet:
        print(f"\n=== 表 2 · 只有伪状态（{len(found['pseudo_only'])} 个）")
        for row in found["pseudo_only"][: args.top or len(found["pseudo_only"])]:
            print(f"  {row['name']:<34} {row['sites']:>2} 处　{','.join(':' + s for s in row['states']):<24} {row['where']}")
    if found["dead"] and not args.quiet:
        soft = [r for r in found["dead_soft"] if r["name"] not in {x["name"] for x in found["dead"]}]
        print(f"\n=== 表 3 · QSS 有、`code/` 里没人 setObjectName（真死 {len(found['dead'])} 个"
              f"，另 {len(soft)} 个名字是拼出来的）")
        for row in found["dead"][: args.top or len(found["dead"])]:
            why = "  ⚠ 类选择器（QSS 不认类名）" if row["classes"] else ""
            print(f"  {row['name']:<34} {row['rules']} 条规则　{row['qss']:<20}{why}")
            for sel in row["sels"]:
                print(f"      {sel[:76]}")
        for row in soft[: args.top or len(soft)]:
            print(f"  {row['name']:<34} {row['rules']} 条规则　{row['qss']:<20} {row['used_by']}")
    if not args.quiet:
        #: 表 2 那一档的数：有伪状态规则的名字一共多少个（静态那一档也在的算「有规则」）
        print(f"\n表 2 那个口径：有伪状态规则的名字 {len(found['pseudo_names'])} 个"
              f"（其中静态那档也有的算进「按名字有规则」，只有伪状态的 {len(found['pseudo_only'])} 个）")
    if dynamic and not args.quiet:
        print(f"\n=== 名字是拼出来的（{len(dynamic)} 处，扫不出字面量）")
        for row in dynamic[:12]:
            print(f"  {row['file']}:{row['line']:<6} {row['code']}")
    if args.policy and found.get("scroll") is not None:
        rows = found["scroll_all"]
        bad = [r for r in rows if r["h"] not in ("常关", "需要才开")]
        #: ⚠ 只有**摆开过**的那些溢出才算数：离屏那一趟 `show_page` 之后没 layout 的
        #: 滚动区还是 100×30 那种初始尺寸，里面 `sizeHint()` 一算「溢出 343 px」全是假的
        def shaped(row):
            """摆开过没有：`< 200` 宽的是初始尺寸，`640×480` 是 QWidget 的默认尺寸
            （离屏那一趟建了页但没 layout 就停在这两个数上，第 121 轮量到 7 个假溢出里 5 个是这样）"""
            return row["w"] >= 200 and not (row["w"] == 640 and row["h_px"] == 480)

        unshaped = [r for r in rows if not shaped(r)]
        wide = [r for r in rows if shaped(r) and (r.get("h_over") or 0) > 0]
        print(f"\n=== 滚动条策略（{len(rows)} 个 QScrollArea：横向常开 {len(bad)} 个、"
              f"内容比视口宽 {len(wide)} 个、没摆开的 {len(unshaped)} 个不量溢出）")
        for row in rows:
            over = row.get("h_over")
            flag = "  ⚠ 横向常开" if row["h"] not in ("常关", "需要才开") else (
                f"  ⚠ 横溢出 {over} px" if shaped(row) and (over or 0) > 0 else
                ("  （没摆开）" if not shaped(row) else ""))
            print(f"  {row['name'] or row['cls']:<28} 横 {row['h']:<8} 竖 {row['v']:<8} "
                  f"{row['size']:<12} {row['parent']}{flag}")
    #: 井号散文那一档（第 122 轮）：有一行就红 —— Qt 只在 stderr 说一句，整张表从断点往后全丢
    prose = prose_lines()
    #: 「两套都挂」那一档（第 123 轮，agent-4 那条口径的机器版）
    both = double_styles()
    ceiling = _ceiling(args, len(found["no_rule"])) or 0
    bad = max(0, len(found["no_rule"]) - ceiling)
    prose_bad = max(0, len(prose) - PROSE_CEILING)
    if not args.quiet:
        print(f"\n共 {len(found['no_rule'])} 个没按名字的规则（上限 {ceiling}）"
              f"　{'✅' if not bad else f'超 {bad} 个'}")
        print(f"井号散文 {len(prose)} 行（上限 {PROSE_CEILING}）"
              f"　{'✅' if not prose_bad else f'超 {prose_bad} 行'}")
        for row in prose[:12]:
            print(f"  qt_theme.py:{row['line']:<6} {row['text']}")
        #: 「两套都挂」那一档：只列不定生死（超 `DOUBLE_CEILING` 才红）
        both_bad = max(0, len(both) - DOUBLE_CEILING)
        print(f"两套都挂 {len(both)} 处（上限 {DOUBLE_CEILING}）"
              f"　{'✅' if not both_bad else f'超 {both_bad} 处'}")
        for row in both[:14]:
            print(f"  {row['file']}:{row['line']:<6} #{row['name']:<22} {row['code']}")
    return 1 if (bad or prose_bad or max(0, len(both) - DOUBLE_CEILING)) else 0


if __name__ == "__main__":
    sys.exit(main())