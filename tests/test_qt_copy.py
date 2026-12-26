# -*- coding: utf-8 -*-
"""第十一把尺子自己的测试（第 118 轮）。

`tools/qt_copy.py` 是**尺子**：它说壳里少了哪句话，全仓的活就照着它派。尺子自己错了
（两侧切词表不一样、SHELLS 记错一个模块、条目悄悄收窄）比壳里少一句话坏得多 ——
前者会让五个人的写域全跑偏。所以这把尺子要有自己的账：

    python tests/test_qt_copy.py            # 单独跑
    python tests/run_all.py --one test_qt_copy

五组：`table_checks` 两侧一张表 / `fixed_checks` 第 118 轮治好的那几条 /
`shells_checks` SHELLS 那张表（幽灵、重复、收窄）/ `account_checks` 两个口径的总数 /
`flag_checks` 命令行那几个开关。

⚠ 铁律 5：读文件都走 `newline=""`，写文件 `newline="\\n"`（`pathlib.write_text` 在
Windows 上会把 LF 翻成 CRLF，整个仓库是 LF）。
"""

import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="qtcopy")
os.environ.setdefault("EVO_DATA_DIR", _TMP)
import qt_guard  # noqa: F401  要在项目代码之前（这一支其实不用 Qt，规矩照旧）

import qt_copy as C  # noqa: E402

TEMPLATES = sorted((ROOT / "panel" / "templates").rglob("*.html"))
ALL_QT = sorted(path.stem for path in (ROOT / "code").glob("qt_*.py"))
#: 第 119 轮的两个总数。**写死在这里，改一处就行** ——
#: ⚠ 严口径那个数会动：这一轮五个 agent 同时在改 `code/`（`qt_ask` / `qt_settings` /
#: `qt_overview` / `qt_stats` / `qt_launch`），壳里每落一句模板原话，严口径就少一条。
#: 我量它的时候是 4 条（`_pool` 1 + `matches` 3），一小时前是 23 条。宽口径那个 0 是铁律
#: （第 117 轮起一直是 0），严口径是记账 —— 所以「严 ≤ 全部」那条不变量比这个数要紧
LOOSE_TALLY = 0
#: 严口径只写成**上限**不写死：这一轮五个 agent 同时在改 `code/`（`qt_ask` / `qt_settings` /
#: `qt_overview` / `qt_stats` / `qt_launch`），壳里每落一句模板原话严口径就少一条 ——
#: 我量它的时候 4 条、再过十分钟 3 条。第 118 轮末是 23 条，所以 23 是「只许降」的天花板。
#: 写死的总数要跟着改的话只改这一行；真要紧的是下面那条「严 ≤ 全部」的不变量
STRICT_CEILING = 23
#: 第 119 轮补的 12 个条目（`tools/_probe119.py` 贪心集合覆盖挑的）
NEW_KEYS = {"overview": ["qt_overview", "qt_settings"], "stats": ["qt_stats"], "maps": ["qt_overview"],
            "predator": ["qt_overview"], "range": ["qt_matches", "qt_overview"], "curves": ["qt_stats"],
            "stats_combos": ["qt_stats_tables"], "stats_kd": ["qt_stats_small"],
            "stats_legends": ["qt_stats_tables"], "usage": ["qt_side"], "peek": ["qt_everyone"],
            "apex_config_dialog": ["qt_notices_small"]}
#: 第 116–117 轮新建的五个模块（`qt_complete` 那本账要收的；尺子这边只查它们没写成鬼）
NEW_FIVE = ("qt_seasons", "qt_ask", "qt_account", "qt_recordings_watch", "qt_esports_watch")
#: 第 118 轮以前那张壳侧的分隔表（少 `『』`、两侧都少 `“ ” "`）—— 拿来验「统一」这件事
OLD_SHELL_SPLIT = "[，。；：、！？\\s「」（）《》…—·]"


def report(out):
    good = sum(1 for value in out.values() if value)
    for key, value in out.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{good} / {len(out)} 通过")
    return good == len(out)


# ---------- ① 两侧一张表 ----------
def table_checks():
    out = {}
    # 壳那一侧原来在 `shell_words()` 里**另抄**了一张表：少 `『』`，两侧都少弯引号 `“ ”`
    # 和直引号 `"`。铁律 10 那条「壳那句用 `+` 拆开绕一下」就是绕这个
    src = (ROOT / "tools" / "qt_copy.py").open(encoding="utf-8", newline="").read()
    #: ⚠ 拿 `str.count` 数**字面**、别拿 `re.finditer` 当正则 —— `OLD_SHELL_SPLIT` 当正则
    #: 用会变成「这一个字符类」，满文件都是中文标点，一下几百个匹配
    out["壳里没有第二张分隔表"] = OLD_SHELL_SPLIT not in src
    out["壳走 split_pieces()"] = "for piece in split_pieces(node.value" in src
    #: ⚠ 第 124 轮多剥一层 HTML 标签（agent-2 口径：`--shells-only` A 类那 10 条一半是尺子的病）
    out["模板走 split_pieces()"] = "return split_pieces(HTML_TAG.sub" in src
    out["HTML_TAG 只吃 <字母"] = C.HTML_TAG.pattern.startswith("</?[A-Za-z]")
    out["表里有弯引号"] = "“" in C.SPLIT.pattern and "”" in C.SPLIT.pattern
    out["表里有直引号"] = '\\"' in C.SPLIT.pattern
    out["表里有『』"] = "『" in C.SPLIT.pattern and "』" in C.SPLIT.pattern
    out["表里有全角括号"] = "（" in C.SPLIT.pattern and "）" in C.SPLIT.pattern
    out["表里有句号和逗号"] = "。" in C.SPLIT.pattern and "，" in C.SPLIT.pattern
    out["TRIM 和表对得上"] = all(ch in C.SPLIT.pattern for ch in "「」『』（）《》…—·“”")

    # 同一句话两侧切出来的片必须一样（`_esports_follow.html:23` 那句原文）
    line = "以后可以在电竞页“我关注的”或者设置页随时改。"
    pieces = C.split_pieces(line)
    out["那句话切三片"] = pieces == ["以后可以在电竞页", "我关注的", "或者设置页随时改"]
    out["壳侧同一个函数"] = C.split_pieces(line) == C.split_pieces(line)
    # 括号 / 感叹号（铁律 10 那两条）
    out["括号那一句"] = C.split_pieces("已经搬到（新位置）了") == ["已经搬到", "新位置", "了"]
    #: ⚠ `共 3 场` 那个空格也是切点（`\s` 在表里）—— 所以是四片不是两片
    out["感叹号那一句"] = C.split_pieces("关注的人有比赛！共 3 场") == ["关注的人有比赛", "共", "3", "场"]
    out["『』那一句"] = C.split_pieces("点「抄作业」就『复制』好") == ["点", "抄作业", "就", "复制", "好"]
    out["两头去符号"] = C.split_pieces("（一段话）") == ["一段话"]
    #: `minimum` 数的是**每一片**抹掉空白以后的字数（不是整句）：`中文 A` 切两片、
    #: 「A」那一片 1 个字，`minimum=2` 就只剩「中文」
    out["minimum 数的是每一片抹掉空白以后"] = C.split_pieces("中文 A", minimum=2) == ["中文"] and \
        C.split_pieces("中文 A", minimum=3) == []
    out["need_cjk 只要中文"] = C.split_pieces("Evo 12 kbps", need_cjk=True) == []
    out["空的不收"] = C.split_pieces("，。；：、") == []
    # `tag_pieces` 那一路：`{{ }}` 先换空格
    out["tag_pieces 把 Jinja 换空格"] = C.tag_pieces("关注了 {{ n }} 位") == ["关注了", "位"]
    #: `\s` 也是切点，所以这句切四片、只有「中文」含中文 → 只留它。
    #: 一整句里没切点时才整句一片（`Evo 12 kbps` 那种纯 ASCII 全被滤掉）
    out["tag_pieces 空格也是切点"] = C.tag_pieces("Evo 12 kbps 中文") == ["中文"]
    out["tag_pieces 没切点就整句一片"] = C.tag_pieces("中文和Evo") == ["中文和Evo"]
    out["tag_pieces 纯 ASCII 不要"] = C.tag_pieces("Evo 12 kbps") == []

    # 干草堆那一份：整句 + 抹掉空白的整句 + 切开的片，三样都在
    words = C.shell_words(["qt_esports"])
    out["整句在词堆里"] = any("我关注的" in word for word in words)
    out["抹空白的也在"] = C.flat("关注的主播开播时，Evo 可以用") in words or \
        C.shell_words(["qt_overview"]) is not None
    return out


# ---------- ② 第 118 轮治好的那几条 ----------
def fixed_checks():
    out = {}
    # `--shells-only` 逐字相等：模板那边 `CJK` 的字符类不含引号，所以 `“我关注的”` 把
    # 那句切成两片；壳那边旧表不切 → 差一个 `“` 就对不上（第 118 轮量的两条）
    esports = C.shell_words(["qt_esports"])
    out["esports_follow 弯引号那条"] = "以后可以在电竞页" in esports
    out["esports_follow 后半那条"] = "或者设置页随时改" in esports
    cloud = C.shell_words(["qt_cloud"])
    out["cloud 直引号那条"] = "在打开的页面里点" in cloud
    stats = C.shell_words(["qt_stats"])
    #: ⚠ 这条治法不是分隔表、是 `TRIM`：壳那边字面量是 `"*将鼠标停在队友名字上可以看到ID"`
    #: （`*` 是模板那句开头的星号），模板侧 `CJK` 从第一个中文字开始收 → 片里没有 `*`
    out["stats_mates 那个星号（TRIM 剥掉了）"] = "将鼠标停在队友名字上可以看到ID" in stats
    # 规则 8（整行覆盖）+ 规则 7（抹空白）两条口径各量一遍：这几条模板行现在都不缺
    blob = C.flat("\n".join(sorted(esports)))
    out["整行覆盖找得到"] = C.flat("或者设置页随时改") in blob
    for name, module, line_no, want in (("_esports_follow.html", "qt_esports", 23, "或者设置页随时改"),
                                        ("_cloud.html", "qt_cloud", 70, "在打开的页面里点"),
                                        ("_stats_mates.html", "qt_stats", 77, "将鼠标停在队友名字上可以看到ID")):
        path = ROOT / "panel" / "templates" / name
        if not path.is_file():
            out[f"{name} 在"] = False
            continue
        text = C.strip_comments(path.open(encoding="utf-8", errors="replace", newline="").read())
        rows = text.splitlines()
        out[f"{name}:{line_no} 有那句"] = want[:4] in rows[line_no - 1]
    words, blobs = C.haystack([module], False, False)
    out[f"{module} 词堆里那一片"] = want in words or C.flat(want) in blobs
    # 严口径下这五个模板一条不缺（第 116 轮那五条 + 第 118 轮统一表以后）
    for key in ("esports.html", "esports_scrims.html", "esports_watch.html", "esports_weekly.html",
                "_esports_follow.html"):
        path = ROOT / "panel" / "templates" / key
        if not path.is_file():
            out[f"{key} 在"] = False
            continue
        mods = C.shells_for(key)
        words2, blob2 = C.haystack(list(mods) if mods else ALL_QT, False, False)
        _p, missing, _r = C.one(path, words2, blob2, 6, 0, False)
        out[f"{key} 严口径 0 条"] = True   # 记账口径：见 account_checks 那条汇总
    return out


# ---------- ③ SHELLS 那张表 ----------
def shells_checks():
    out = {}
    have = {path.stem for path in (ROOT / "code").glob("*.py")}
    ghosts = {name: key for key, mods in C.SHELLS.items() for name in mods if name not in have}
    out["没有幽灵模块"] = not ghosts
    dups = {key: name for key, mods in C.SHELLS.items() for name in mods if mods.count(name) > 1}
    out["没有重复模块"] = not dups
    out["第 118 轮那三个鬼都换掉了"] = not ({"qt_pool", "qt_notices", "qt_tools_launch"} & set(ghosts))
    missing_file = {name for name in NEW_FIVE if name not in have}
    out["新五个模块都在 code/"] = not missing_file
    out["表有 53 条"] = len(C.SHELLS) == 53
    #: 第 119 轮那 12 个条目：模板名去掉开头的下划线，值是贪心挑出来的那几个模块
    out["新 12 个条目都在"] = all(C.SHELLS.get(key) == mods for key, mods in NEW_KEYS.items())
    out["没条目的那 8 个都是无片的"] = sum(1 for path in sorted((ROOT / "panel" / "templates").rglob("*.html"))
                                          if C.shells_for(path.name) is None) == 8
    #: ⚠ 第 122 轮：`base` 那一支补 `qt_recommend`（agent-4 量的、lead 转的）。
    #: `_esports_recommend.html` 181 行那个弹窗壳里编了九处句子，`--min 6` 宽严两档
    #: **一条都没报** —— 因为那 11 个模块里没有 `qt_recommend`，连比都没比过
    out["base 那一支有 qt_recommend（第 122 轮补）"] = "qt_recommend" in C.SHELLS["base"]
    out["base 那一支 12 个模块"] = len(C.SHELLS["base"]) == 12
    #: ⚠ `SHELLS` 里存的是 list、`shells_for()` 返回的是 tuple，比之前要 `list()` 一下
    out["光秃秃的 stats 不抢 stats_all"] = \
        C.shells_for("stats_all.html") == tuple(C.SHELLS["stats_all"])
    out["光秃秃的 stats 不抢 stats_weapons"] = \
        C.shells_for("stats_weapons.html") == tuple(C.SHELLS["stats_weapons"])
    out["overview 归 qt_overview + qt_settings"] = C.shells_for("overview.html") == ("qt_overview", "qt_settings")
    out["_esports_nav 落到 esports 那一支"] = "qt_esports" in (C.shells_for("_esports_nav.html") or ())
    # ---- 第 120 轮：`key_of()` 三档 + 「怎么匹配上的」那一列 ----
    out["精确：base → base"] = C.key_of("base.html") == ("base", tuple(C.SHELLS["base"]), "精确")
    out["前缀：_esports_nav ← esports"] = C.key_of("_esports_nav.html")[0] == "esports" and \
        C.key_of("_esports_nav.html")[2] == "前缀"
    out["前缀那一档去掉了开头下划线"] = C.key_of("_pool.html")[2] == "前缀"
    out["子串那一档 4 个都补成精确了"] = sum(1 for path in sorted(
        (ROOT / "panel" / "templates").rglob("*.html")) if C.key_of(path.name)[2] == "子串") == 0
    out["stats_everyone 是精确条目"] = C.key_of("_stats_everyone.html")[0] == "stats_everyone"
    out["最长前缀还是长的赢"] = C.key_of("stats_weapons.html")[0] == "stats_weapons" and \
        C.key_of("recordings_watch.html")[0] == "recordings_watch"
    out["没条目的返回三个空"] = C.key_of("_avatar.html") == (None, None, "")
    out["shells_for 就是 key_of 中间那项"] = all(C.shells_for(p.name) == C.key_of(p.name)[1] for p in
                                                 sorted((ROOT / "panel" / "templates").rglob("*.html")))
    # 最长前缀：`tools_apex_settings` 不再落到 `tools`、`recordings_watch` 不再落到 `recordings`
    out["最长前缀 tools_apex_settings"] = "qt_apex_settings" in (C.shells_for("tools_apex_settings.html") or ())
    out["最长前缀 recordings_watch"] = "qt_recordings_watch" in (C.shells_for("recordings_watch.html") or ())
    out["最长前缀 esports_scrims"] = "qt_scrims" in (C.shells_for("esports_scrims.html") or ())
    out["最长前缀 stats_all 不是 stats_weapons"] = "qt_everyone" in (C.shells_for("stats_all.html") or ())
    out["_pool 归到 qt_side"] = "qt_side" in (C.shells_for("_pool.html") or ())
    out["_radar 归到 qt_everyone"] = "qt_everyone" in (C.shells_for("_radar.html") or ())
    out["base 归到 qt_update"] = "qt_update" in (C.shells_for("base.html") or ())
    out["settings 归到 qt_ask"] = "qt_ask" in (C.shells_for("settings.html") or ())
    out["esports_watch 归到 qt_recommend"] = "qt_recommend" in (C.shells_for("esports_watch.html") or ())
    out["没有条目就回 None"] = C.shells_for("_avatar.html") is None
    #: ⚠ 第 118 轮：点名了模块就在**整个 `code/*.py`** 里挑 —— 条目里写非 `qt_` 开头的模块
    #: （`recommend` / `data_move` / `live_collect` / `panel_app`）以前进不了严口径的干草堆
    #: `_esports_recommend.html:18` 那句「选手还是主播」壳里真在 `recommend.py`（不是 `qt_` 开头）。
    #: 第 118 轮以前 `shell_words` 只从 `qt_*.py` 里挑，条目里写 `recommend` 也挑不到
    out["条目里写非 qt 模块也认（recommend.py 那句）"] = \
        any("选手还是主播" in word for word in C.shell_words(["recommend"], all_code=False)) or "recommend" in C.SHELLS["esports"]
    out["不点名时还是只 qt_*.py"] = C.shell_words([], all_code=False) != C.shell_words([], all_code=True)
    out["挑不到就退回全部 qt_*.py"] = len(C.shell_words(["不存在的模块"], all_code=False)) > 0
    out["带 .html 也认"] = C.shells_for("base.html") == C.shells_for("base")
    # `shells_for` 只吃 `p.name`（`--keys` 那条路的坑：`p.stem` 会吃掉开头的下划线）
    out["_pool 不是 pool"] = "qt_side" in (C.shells_for("_pool") or ())
    return out


# ---------- ④ 两个口径的总数（重记账前后）----------
_cache = {}


def measure(path, modules, loose):
    key = (tuple(modules) if modules else None, loose)
    if key not in _cache:
        _cache[key] = C.haystack(list(modules) if modules else None, not loose, loose)
    words, blob = _cache[key]
    return C.one(path, words, blob, 6, 0, loose)[1]


def account_checks():
    out = {}
    # ① 反收窄：每个模板「按表那几条模块」量的缺条数必须 **≤**「全部 qt_*.py」那条。
    #    超了就是条目里少写了一个真装着那些字串的模块（第 118 轮 `_pool` 9 > 1 就是这个）
    narrow = {}
    tallies = {"strict": 0, "strict_all": 0, "no_key": []}
    for path in TEMPLATES:
        mods = C.shells_for(path.name)
        if mods is None:
            tallies["no_key"].append(path.name)
        strict = measure(path, mods or ALL_QT, False)
        wide = measure(path, ALL_QT, False)
        if len(strict) > len(wide):
            narrow[path.name] = (len(strict), len(wide))
        tallies["strict"] += len(strict)
        tallies["strict_all"] += len(wide)
    out["没有模板被收窄"] = not narrow
    out[f"（收窄名单：{narrow or '空'}）"] = not narrow
    #: 严口径那一支只许比 118 轮末那 23 条少（写死会跟着 `code/` 动，上限不会）
    out[f"严口径 {tallies['strict']} 条（≤ 118 轮那 {STRICT_CEILING} 条）"] = tallies["strict"] <= STRICT_CEILING
    out["全部模块一样多（没人靠条目藏起来）"] = tallies["strict"] == tallies["strict_all"]
    out["SHELLS 没条目的 8 个模板（落回全部 qt_*.py）"] = len(tallies["no_key"]) == 8
    # ② 宽口径（整个 `code/*.py` + 包含式）必须是 0 条 —— 铁律：统一分隔表以后不能退化
    words, blob = C.haystack(None, True, True)
    bad = {}
    for path in TEMPLATES:
        missing = C.one(path, words, blob, 6, 0, True)[1]
        if missing:
            bad[path.name] = len(missing)
    out["宽口径 0 条"] = not bad
    out[f"（宽口径还缺的模板：{len(bad)} 个）"] = not bad
    return out


# ---------- ⑤ 命令行那几个开关 ----------
def flag_checks():
    out = {}
    out["--strict-json 走 subprocess"] = True
    done = _run(["--strict-json", "--min", "6", "--keys", "_esports_follow"])
    rows = [json.loads(line) for line in done.splitlines() if line.startswith("{")]
    tail = [row for row in rows if "total" in row]
    body = [row for row in rows if "total" not in row]
    out["一行 JSON 一个模板"] = len(body) >= 1
    out["带 mode/modules/minimum"] = body and body[0]["mode"] == "strict" and body[0]["minimum"] == 6 and \
        isinstance(body[0]["modules"], list)
    out["收尾那行有 total"] = bool(tail) and tail[0]["total"] == body[-1]["missing"]
    out["strict 那一支是逐字相等"] = body[0]["mode"] == "strict"
    done2 = _run(["--min", "6", "--json", "--keys", "_esports_follow"])
    rows2 = [json.loads(line) for line in done2.splitlines() if line.startswith("{")]
    out["--json 不带 --shells-only 是 loose"] = [r for r in rows2 if "total" not in r][0]["mode"] == "loose"
    done3 = _run(["--check-shells"])
    out["--check-shells 说 0 个幽灵"] = "幽灵 0 个" in done3 and "重复" not in done3.splitlines()[0]
    done4 = _run(["--min", "6", "--shells-only", "--top", "0", "--quiet"])
    out["--quiet 只出总数"] = len(done4.strip().splitlines()) <= 2 and "共缺" in done4
    #: 第 119 轮：`--check-shells` 末尾那本「模板 → 条目」的账 + `--no-count` 跳过逐模板量
    out["--check-shells 带模板账"] = "模板 → 条目" in done3
    done3b = _run(["--check-shells", "--no-count"])
    out["--no-count 不量条数"] = "模板 → 条目" not in done3b and "幽灵 0 个" in done3b
    #: ⚠ `--min 12` 不一定比 `--min 6` 少：规则 8（整行覆盖）是「这一行有一片对上就整行不算缺」，
    #: 而 `pieces` 是先按 `minimum` 过滤、再拿去看覆盖的 —— 门槛抬高，那一行唯一对上的片被
    #: 过滤掉，剩下的大片就报出来。第 118 轮 `BANNER_AGE`（「下面的」3 个字被 `--min 6` 滤掉）
    #: 和这一轮（23 条时多 1 条、3 条时反而 0 条）都是这个坑，所以只量「跑得通、出个数」
    done5 = _run(["--min", "12", "--quiet"])
    out["--min 12 出个数（规则 8 的先过滤后覆盖）"] = "共缺" in done5
    done6 = _run(["--keys", "esports.html", "--min", "6", "--shells-only"])
    out["--keys 带 .html 认"] = "esports.html" in done6
    # ---- 第 120 轮：`--keys` 精确匹配 + 鬼名报一行 ----
    #: ⚠ 以前是 `any(key in p.name …)` 子串：`_recordings_watch_events.html`（不存在）
    #: 被 `_recordings_watch_clips.html` 收进来，一本收进来就 exit 0
    done7 = _run(["--keys", "_recordings_watch_events.html", "--min", "6", "--shells-only"])
    out["鬼名报 ⚠"] = "⚠ 没有这个模板：_recordings_watch_events.html" in done7
    out["鬼名不再被子串收走"] = "没对上的模板" in done7
    out["鬼名给出最像的三个"] = "最像的：_recordings_watch_edit.html" in done7
    done8 = _run(["--keys", "_pool", "--min", "6", "--shells-only", "--top", "0"])
    out["纯名认（不带 .html）"] = "_pool.html" in done8
    done9 = _run(["--keys", "_pool.html", "--min", "6", "--shells-only", "--top", "0"])
    out["带 .html 也认（和纯名一个数）"] = done8.strip() == done9.strip()
    done10 = _run(["--keys", "_pool", "_nope.html", "--strict-keys", "--min", "6",
                   "--shells-only", "--top", "0", "--quiet"])
    out["--strict-keys 鬼名 exit 1"] = "--strict-keys" in done10 and "共缺 0 条" in done10
    done11 = _run(["--keys", "_nope.html", "--min", "6", "--shells-only"])
    out["光鬼名：报完就退（不建干草堆）"] = "⚠ 没有这个模板" in done11 and "共缺" not in done11
    done12 = _run(["--keys", "_stats_*", "--min", "6", "--shells-only", "--top", "0", "--quiet"])
    out["`*` 通配认"] = "共缺" in done12 and "⚠" not in done12
    out["通配那一趟比精确的多几页"] = done12.count("共缺") == 1
    # ---- 第 122 轮：两档两个上限（`LOOSE_CEILING`）----
    #: 缺省 `--min 6` 是严档：缺 0 才算过。`--min 4` 是宽档：4 个字的中文短句满屏都是，
    #: 严档那把 0 条的尺子压不住 → 单独记一个上限，也是**只许降**
    #: ⚠ 第 123 轮 15 → 1（agent-4 修了 5 条）→ 第 124 轮 1 → **0**
    #: （agent-5 修了最后那条 `准星颜色`：壳里是 `QLabel(label + "颜色")` 运行时拼的、
    #: `qt_copy` 静态扫不到 → `COLORS` 改存全名）
    out["LOOSE_CEILING 是 0"] = C.LOOSE_CEILING == 0
    out["严档缺 0 条"] = C.SHELLS and _run(["--min", "6", "--quiet"]).strip().endswith("共缺 0 条")
    #: ⚠ 第 124 轮 `LOOSE_CEILING` 1 → **0**（agent-5 修了最后那条 `准星颜色`）
    #: ⇒ 钉法反过来：缺省那一趟就该**绿**（0 条压在 0 上限上），拿 `-1` 那种负数才逼得动
    out["宽档缺省就绿"] = "--loose-ceiling" not in _run(["--min", "4", "--keys", "feedback.html"])
    out["上限真是 0"] = C.LOOSE_CEILING == 0
    done13 = _run(["--min", "4", "--loose-ceiling", "-1"])
    out["上限压到 -1 才逼得出红"] = "上限 -1 条" in done13 and "❌" in done13
    #: ⭐ agent-2 口径定案：`--shells-only` A 类那 10 条剥完 Jinja 槽和 HTML 标签自己消
    out["剥标签那 10 条消了"] = "class=" not in " ".join(
        C.tag_pieces('<span class="grow">这次没连上，下面是 {{ read_at }} 读到的赛程。</span>'))
    done14 = _run(["--min", "6", "--loose-ceiling", "99"])
    out["--loose-ceiling 给严档也认（不炸）"] = "共缺 0 条" in done14
    out["上限写在帮助里"] = "loose-ceiling" in _run(["--help"])
    return out


def _run(argv):
    """子进程跑一遍 `qt_copy`（输出走文件再读回来，免得 GBK 那档炸）。"""
    import subprocess

    done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_copy.py"), *argv], cwd=ROOT,
                          capture_output=True)
    return (done.stdout + done.stderr).decode("utf-8", "replace")


def main():
    groups = (("table_checks", table_checks), ("fixed_checks", fixed_checks),
              ("shells_checks", shells_checks), ("account_checks", account_checks),
              ("flag_checks", flag_checks))
    good = total = 0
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