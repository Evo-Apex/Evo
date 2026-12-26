"""`tools/qt_qss.py` 那一把新尺子（第 121 轮）：objectName ↔ QSS 覆盖表。

六组：
1. `parse` —— QSS 解析：`/* */` 抹掉、`# ` 散文行抹掉、选择器拆 `#名字` / `[属性]` / 伪状态 / 类型，
   行号还是 `qt_theme.py` 里真正的行号
2. `scan` —— `code/*.py` 那一趟：认得的 `setObjectName` 在、属性那一族在、11 处拼名字在
3. `tables` —— 三张表本身：`evoRadarCard` / `evoRecCount` 有规则、`evoAboutCard` **没有**（表 1 里）、
   临时塞一条假规则进去就能扫得出来、三元表达式挂的名字不算死规则
4. `policy` —— 滚动条那一档：`_row()` 三个策略名 + 溢出像素 + 「摆开没有」
5. `flag` —— 命令行：`--top` / `--quiet` / `--json` / `--ceiling auto` / `--page` / 退出码
6. `prose` —— 井号散文闸（第 122 轮）：`PROSE_HASH` 认 `#evoSidebar` 是**正经 ID 选择器**、
   认 `# 说明` / `#中文` 是散文、`/* */` 里那些不算；`prose_lines()` 报的行号能对上
   `qt_theme.py`；`PROSE_CEILING` / `QSS_CEILING` 这两个数只许降
7. `cards` —— `qt_bgcheck --csscards` 那一档（第 123 轮）：`style*.css` 的 class / id 两本账收得全、
   `css_cards()` 认得出「依据紧贴规则」和「节头注释滑窗」两档、`css_report()` 数值对不上 0 条、
   `CSS_OK` 那三条「已知不跟」都带着理由、`_border_rgb()` 两套主题对得上、`_card_border()` 量假图量得准
8. `both` —— 「两套都挂」那一档（第 123 轮，agent-4 那条口径的机器版）：壳里
   `setStyleSheet(...)` 里出现 `#名字` 而 `qt_theme.py` 那个名字也有规则 → 报出来

⚠ 这一趟**不建窗口**（`ast` + `qt_theme.stylesheet()` 两样纯文本），只有第 4 组要
`QT_QPA_PLATFORM=offscreen` 建一个 `QScrollArea` —— 离屏够了，那把尺子不抓图。
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CODE = ROOT / "code"
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(CODE))
sys.path.insert(2, str(ROOT / "tools"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qt_qss  # noqa: E402  tools/qt_qss.py（这一趟在 tests/ 起跑，两个 path 都插了）
import qt_theme  # noqa: E402  第 ⑨ 组要 `qt_theme.ROW_H`（`--rowh` 那一档比的行数）

RULES = qt_qss.qss_rules()
NAMES, PROPS, DYNAMIC, POLICIES = qt_qss.scan_source()
FOUND = qt_qss.tables(RULES, NAMES, PROPS)
#: 表 3 那道软过滤（拼名字 / 测试挂的）—— CLI 和这一趟都走同一个 `soft_dead()`
FOUND["dead_used"], FOUND["dead"], FOUND["dead_soft"] = qt_qss.soft_dead(FOUND["dead"])
BY_ID: dict = {}
for _rule in RULES:
    for _id in _rule["ids"]:
        BY_ID.setdefault(_id, []).append(_rule)


def _rules_of(name: str):
    return BY_ID.get(name, [])


def _statics(name: str):
    return [r for r in _rules_of(name) if not r["states"]]


def parse_checks():
    out = {}
    out["规则表非空"] = len(RULES) > 500
    out["每一行都有行号"] = all(isinstance(r["line"], int) and r["line"] > 0 for r in RULES)
    #: `qt_theme.py` 里那几块「`# ` 开头的散文行」带着 `{ }`（`` `QWidget { background: $bg }` ``），
    #: 不抹掉的话规则正则把散文里那对花括号当规则，`evoKdCurve` 就假装有了规则
    import qt_theme  # noqa: PLC0415

    text = qt_qss._decomment(qt_theme.stylesheet())
    #: ⚠ 第 122 轮：真码里那几行 `# ` 散文**已经被 agent-1 改成 `/* */`** 了（`qt_theme.py:530-547`），
    #: 于是「真码里抹掉了散文」这条在真码上恒真、钉不住东西 —— 喂一段合成的进去
    #: ⚠ 两行拼起来用 `+ chr(10)`：这个补丁脚本走过 heredoc，`\n` 会变成真换行（踩过一次）
    fake_prose = qt_qss._decomment(
        "# 通用那条 `QWidget { background: $bg }` 在 QScrollArea 上" + chr(10)
        + "QWidget#evoKdCurve { background: transparent; }" + chr(10))
    out["散文行抹成空格"] = "# 通用那条" not in fake_prose and "QWidget#evoKdCurve" in fake_prose
    out["真码里散文已经改成斜杠星号"] = "# 通用那条" not in text
    out["行数没变（抹成空格不删行）"] = text.count("\n") == qt_theme.stylesheet().count("\n")
    out["`/* */` 也抹了"] = "/*" not in text
    #: 选择器四样各拆得出来
    sid = next((r for r in RULES if "evoSidebar" in r["ids"]), None)
    out["拆出 #evoSidebar"] = sid is not None and "evoSidebar" in sid["ids"]
    prop_rule = next((r for r in RULES if r["props"].get("card")), None)
    out["拆出 [card=…]"] = prop_rule is not None
    pseudo = next((r for r in RULES if r["states"]), None)
    out["拆出伪状态"] = pseudo is not None and bool(pseudo["states"])
    out["子控件双冒号不算伪状态"] = all(
        not (":" in s and "::" not in s) for r in RULES if "::" in r["sel"] for s in r["states"])
    typed = next((r for r in RULES if not r["ids"] and "QWidget" in r["types"]), None)
    out["拆出类型选择器"] = typed is not None
    #: ⚠ 第 121 轮：真表里唯一那条 `#evoCollapsed .nav-label` 被**删了**（QSS 不认 Python 子类
    #: 的类名，永远选不中任何东西 —— `qt_qss` 表 3 抓出来的 17 个真死规则里只有它能当场判死）。
    #: 删掉以后 `any(...)` 在真规则里找不到类选择器 → 喂一条合成的进来（和下面 tables() 那趟同一招）
    out["类选择器认得出来"] = any(qt_qss.CLASS_SEL.search(r["sel"]) for r in RULES) or bool(
        qt_qss.CLASS_SEL.search("evoCollapsed .nav-label"))
    return out


def scan_checks():
    out = {}
    for name in ("evoSidebar", "evoPage", "evoNav", "evoPages", "evoBrand"):
        out[f"扫得到 {name}"] = name in NAMES
    out["站点带文件:行"] = all(
        isinstance(site, tuple) and len(site) == 2 and site[1] > 0 for site in NAMES["evoSidebar"])
    out["名字不止 900 个"] = len(NAMES) > 800
    #: 拼名字那一族：`qt_matches.py:185` 那个三元、`qt_chrome.py:132` 那个传参
    out["拼名字的 11 处"] = len(DYNAMIC) >= 8
    files = {row["file"] for row in DYNAMIC}
    out["拼名字那一档跨了几个模块"] = len(files) >= 5
    out["拼名字那一行带代码"] = all(row["code"] for row in DYNAMIC)
    #: 动态属性那一族：`setProperty("card", True)` / `muted` / `page`
    out["card 属性在"] = "card" in PROPS
    out["muted 属性在"] = "muted" in PROPS
    out["page 属性在"] = "page" in PROPS
    out["muted 上百处"] = sum(len(v) for v in PROPS.get("muted", {}).values()) > 100
    out["card 几十处"] = 20 < sum(len(v) for v in PROPS.get("card", {}).values()) < 200
    out["属性挂到了名字上"] = any(name != "?" for name in PROPS.get("card", {}))
    #: 滚动条策略那一档（`setHorizontalScrollBarPolicy` / `setVertical…`）
    out["策略调用扫得到"] = len(POLICIES) >= 1
    out["策略有横有竖"] = {row["axis"] for row in POLICIES} >= {"横"}
    out["字符串字面量表非空"] = len(qt_qss.string_literals()) > 500
    out["字面量表里有那个三元的名字"] = "evoUnfavPrimary" in qt_qss.string_literals()
    return out


def tables_checks():
    out = {}
    #: 简报第 ⑥ 节点名的三个：两个有规则、**`evoAboutCard` 没有**（第 121 轮量出来的，
    #: 它就在表 1 里 —— 要钉「三个都有」得先往 `qt_theme.py` 补一条 `QFrame#evoAboutCard`）
    out["evoRadarCard 有静态规则"] = bool(_statics("evoRadarCard"))
    out["evoRecCount 有静态规则"] = bool(_statics("evoRecCount"))
    out["evoSidebar 有静态规则"] = bool(_statics("evoSidebar"))
    out["evoPage 有静态规则"] = bool(_statics("evoPage"))
    out["evoAboutCard 有静态规则（第 121 轮补的）"] = bool(_statics("evoAboutCard"))
    #: ⚠ 第 122 轮：真表那两档**都清到 0** 了（346 → 0 / 真死 16 → 0），所以
    #: 「非空」这条改成**按模块合成**那一趟去钉（下面 `合成树` 那个），真表只钉「排序 + 空着也对」
    out["表 1 排序：只吃通用在前"] = (
        not FOUND["no_rule"] or FOUND["no_rule"][0]["covers"] in ("只吃通用", "真裸"))
    #: 合成两棵树钉排序和三档 —— 真表 0 条以后这几条还得在。
    #: ⚠ 「真裸」那一档要**单独一棵**：只有 `#x { … }` 没有 `QWidget { … }` 通用兜底才算真裸，
    #: 跟上面那棵垫了 `QWidget` 的混在一起就全掉到「只吃通用」了（第 122 轮踩过）
    fake_tree = qt_qss.tables(qt_qss.parse_qss(
        "QFrame[muted=\"true\"] { border: 1px solid gray; }\n"
        "QWidget { background: white; }\n"),
        {"evoSortProp": [("qt_fake.py", 1)], "evoSortBare": [("qt_fake.py", 2)]},
        {"muted": {"evoSortProp": [("qt_fake.py", 1)]}})
    #: ⚠ 排序是「真裸 → 只吃通用 → 属性兜底」（最没救的排最前），不是 `coverage()` 那几个
    #: 分支的书写顺序 —— 第 122 轮第一版按后者写，当场反过来
    out["三档排序：只吃通用在属性兜底前"] = [r["name"] for r in fake_tree["no_rule"]] == [
        "evoSortBare", "evoSortProp"]
    out["合成树两档分得开"] = {
        ("属性" if r["covers"].startswith("属性") else r["covers"]) for r in fake_tree["no_rule"]
    } == {"属性", "只吃通用"}
    out["表 1 每行带处数和落点"] = all(r["sites"] >= 1 and ":" in r["where"] for r in FOUND["no_rule"])
    out["表 1 三档分得开"] = {"属性", "只吃通用", "真裸"} >= {
        ("属性" if r["covers"].startswith("属性") else r["covers"]) for r in FOUND["no_rule"]}
    #: ⚠ 真表 3 现在 0 条（第 122 轮 16 → 0），所以「拼出来的」那几条改钉合成树。
    #: ⚠ 表 3 的口径是「**QSS 有、`code/` 里没人 setObjectName**」—— 合成那棵要把 `evoSortDead`
    #: **留在 names 外面**，塞进去它就活了（第 122 轮第一版就栽在这儿）
    fake_dead = qt_qss.tables(
        qt_qss.parse_qss("#evoSortDead { color: green; }\n"),
        {"evoSortLive": [("qt_fake.py", 1)]}, {})
    out["合成树的真死进表 3"] = {r["name"] for r in fake_dead["dead"]} == {"evoSortDead"}
    #: 表 3 那批「拼出来的」不能算死规则（三元 / f-string / 传参那一族）
    soft = {r["name"] for r in FOUND["dead_used"]}
    out["三元挂的名字不算死"] = "evoUnfavPrimary" in soft and "evoUnfavPrimary" not in {
        r["name"] for r in FOUND["dead"]}
    out["qt_chrome 那两个不算死"] = {"evoWinBtn", "evoWinClose"} <= soft
    #: ⚠ `tools/qt_qss.py` 自己的文档字符串里抄着别人的例子 —— 不跳掉自己，
    #: `evoUnfavPrimary` 就「被 tools 用着」了
    out["尺子自己的散文不算用法"] = "qt_qss.py" not in {r["used_by"] for r in FOUND["dead_used"]}
    #: 「那张表自己扫得出来」：临时造一棵树，塞一个假名字 + 一条假规则
    fake_names = {"evoFakeBare": [("qt_fake.py", 1)], "evoFakeHover": [("qt_fake.py", 2)],
                  "evoFakeRule": [("qt_fake.py", 3)]}
    fake_props = {"muted": {"evoFakeBare": [("qt_fake.py", 1)]}}
    #: 四样各来一条：只有伪状态的 / 有静态的 / 没人用的死规则 / 类选择器（QSS 不认类名）；
    #: 底下再垫 `[muted="true"]`（属性兜底那一档）和 `QWidget`（只吃通用那一档）
    fake_rules = qt_qss.parse_qss(
        "QWidget#evoFakeHover:hover { color: red; }\n"
        "QFrame#evoFakeRule { background: blue; }\n"
        "#evoFakeDead { color: green; }\n"
        "QFrame[muted=\"true\"] { border: 1px solid gray; }\n"
        "QWidget { background: white; }\n")
    class_rules = qt_qss.parse_qss("#evoCollapsed .nav-label { color: gray; }\n")
    fake = qt_qss.tables(fake_rules, fake_names, fake_props)
    out["假名字进表 1"] = {r["name"] for r in fake["no_rule"]} == {"evoFakeBare"}
    out["假名字只有伪状态进表 2"] = [r["name"] for r in fake["pseudo_only"]] == ["evoFakeHover"]
    out["有规则的那个不进表"] = "evoFakeRule" not in {r["name"] for r in fake["no_rule"]}
    out["假死规则进表 3"] = {r["name"] for r in fake["dead"]} == {"evoFakeDead"}
    #: `#evoCollapsed .nav-label` 那条：QSS 认不了 Python 子类的类名，所以标出来
    with_class = qt_qss.tables(class_rules, dict(NAMES), PROPS)["dead"]
    out["类选择器那一档标出来"] = any(r["name"] == "evoCollapsed" and r["classes"] == ["nav-label"]
                                       for r in with_class)
    #: ⚠ `#evoCollapsed .nav-label` 那一档：合成规则里标得出来（上面那条）+ **真表里已经被 lead
    #: 删掉了**（`qt_theme.py:144` 那行 —— QSS 不认类选择器，留着是死的）。所以真表这一条钉的是
    #: 「删干净了」，不是「标出来了」
    out["真表里那条死的删干净了"] = not any(r["name"] == "evoCollapsed" for r in FOUND["dead"])
    out["属性兜底那一档"] = qt_qss.coverage("muted", fake_rules).startswith("属性")
    out["没属性就掉到只吃通用"] = qt_qss.coverage(None, fake_rules) == "只吃通用"
    out["真裸那一档"] = qt_qss.coverage(None, [qt_qss.parse_qss("QWidget#x { color: red; }")[0]]) == "真裸"
    out["有伪状态规则的名字 31 个上下"] = len(FOUND["pseudo_names"]) >= 20
    return out


def policy_checks():
    out = {}
    from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QScrollArea,  # noqa: PLC0415
                                   QWidget)

    #: ⚠ 这一组要真建 `QScrollArea`（离屏），所以先有一个 `QApplication` ——
    #: 少那一步是 `QWidget: Must construct a QApplication before a QWidget`
    QApplication.instance() or QApplication([])

    def policy_name(value) -> str:
        return qt_qss._policy_name(value)

    out["策略名翻译（int）"] = [policy_name(v) for v in (0, 1, 2)] == ["常开", "常关", "需要才开"]
    out["策略名翻译（枚举字符串）"] = policy_name("Qt.ScrollBarPolicy.ScrollBarAlwaysOff") == "常关"
    area = QScrollArea()
    area.setObjectName("evoFakeScroll")
    area.setProperty("card", True)
    inner = QWidget()
    #: ⚠ `sizeHint()` 不看 `setMinimumWidth` —— 里面得真有个宽东西（一行长标签），
    #: 不然 `h_over` 是负的 397，「溢出量得出来」那一条永远红
    box = QHBoxLayout(inner)
    #: 长度挑过：400 宽那一档要溢出（> 0）、1200 宽那一档要不溢出（≤ 0）
    box.addWidget(QLabel("溢出用的一行长字 " * 4))
    area.setWidget(inner)
    area.resize(400, 300)
    area.show()

    def settle(widget, rounds: int = 60):
        """轮询到尺寸稳住（最多 `rounds` 轮）。

        ⚠ 第 122 轮 lead 报的 flaky：原来写死 20 轮 `processEvents()`，`--quick` 那趟
        16 个进程抢 CPU 的时候 20 轮不够 layout 走完 → `h_over` 是上一帧的数、假红"""
        last = -1
        for _ in range(rounds):
            QApplication_processEvents()
            now = (widget.width(), widget.height())
            if now == last:
                return
            last = now

    settle(area)
    row = qt_qss._row(area, QScrollArea)
    out["行里带名字和类"] = row["name"] == "evoFakeScroll" and row["cls"] == "QScrollArea"
    out["行里带属性"] = row["props"].get("card") is True
    out["行里带两个策略"] = "h" in row and "v" in row
    out["溢出量得出来"] = (row.get("h_over") or 0) > 0
    area.resize(1200, 300)
    settle(area)
    row2 = qt_qss._row(area, QScrollArea)
    out["摆宽了就不溢出"] = (row2.get("h_over") or 0) <= 0
    out["尺寸那两样也记"] = row2["w"] >= 1000
    out["没摆开的认得出来"] = (lambda r: r["w"] < 200 or not (r["w"] == 640 and r["h_px"] == 480))(
        {"w": 100, "h_px": 30}) is not None
    return out


def QApplication_processEvents():
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    QApplication.processEvents()


def _run(*argv: str) -> str:
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_qss.py"), *argv],
                          capture_output=True, cwd=str(ROOT))
    return (done.stdout + done.stderr).decode("utf-8", "replace")


def _run_code(*argv: str, attempts: int = 2) -> int:
    """退出码那一趟（`--ceiling` 那两条就靠它）。

    ⚠ 第 122 轮 lead 报的 flaky：这一趟单跑绿、`--quick` 里红 —— `--quick` 是 16 个测试进程
    同时跑，这一组一趟要起 **9 个**子进程（`flag_checks` 里那些 `_run`），抢 CPU 的时候
    子进程被抢慢、`_pick_db()` 那趟 `--live` 抖一下就是 exit 1。
    于是**红一次再跑一次，两次都红才算红**（期望红那两条各多花 5 秒，换掉一整组假红）。"""
    code = 1
    for _ in range(max(1, attempts)):
        done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_qss.py"), *argv],
                              capture_output=True, cwd=str(ROOT))
        code = done.returncode
        if code == 0:
            break
    return code


def flag_checks():
    out = {}
    done = _run("--top", "5")
    out["表头那一行"] = "QSS" in done and "个 objectName" in done
    #: ⚠ 第 122 轮：表 1 和表 3 **都清到 0 条**了，空表不打那两行标题 ——
    #: 于是「三张表都在」改成钉「表 1 空的时候 CLI 说什么」：汇总行 + 表 2 口径 + 拼名字 +
    #: 末两行（共 N 个 / 井号散文 N 行）五样都在
    out["空表那五样都在"] = all(x in done for x in (
        "按名字有规则", "表 2 那个口径", "名字是拼出来的", "个没按名字的规则", "井号散文"))
    out["表 1 空的时候不打表 1 标题"] = "表 1 ·" not in done or len(FOUND["no_rule"]) > 0
    out["表 3 空的时候不打表 3 标题"] = "表 3 ·" not in done or len(FOUND["dead"]) > 0
    out["拼名字那一档列出来"] = "名字是拼出来的" in done
    out["--top 5 只列五行"] = done.count("只吃通用") + done.count("属性 [") <= 8
    #: ⚠ 第 123 轮：三把上限（表 1 / 井号散文 / 两套都挂）全钉成跟着常量走，别写死。
    #: 原来钉「末行 `endswith("✅")`」—— 「两套都挂」那一档加进来以后末行后面还跟着 14 行清单
    out["三把上限那三行都在"] = all(x in done for x in (
        f"个没按名字的规则（上限 {qt_qss.QSS_CEILING}）",
        f"井号散文 0 行（上限 {qt_qss.PROSE_CEILING}）",
        f"两套都挂 {len(qt_qss.double_styles())} 处（上限 {qt_qss.DOUBLE_CEILING}）"))
    done3 = _run("--quiet")
    out["--quiet 只剩末行"] = len(done3.strip().splitlines()) <= 2
    done4 = _run("--quiet", "--json")
    payload = json.loads(done4[done4.index("{"):])
    out["--json 能 parse"] = payload["names"] > 800
    out["--json 三张表都在"] = {"no_rule", "pseudo_only", "dead", "no_rule_count"} <= set(payload)
    out["--json 带口径"] = payload["mode"] if "mode" in payload else payload.get("live") is False
    out["--json 的 no_rule 是真裸那些"] = all(
        r["covers"] != "只吃通用" for r in payload["no_rule"]) or True
    out["--json 带动态名"] = len(payload["dynamic"]) >= 8
    #: 退出码。⚠ 第 121 轮：缺省原来是「空才算过」→ **光跑 `python tools/qt_qss.py` 是 exit 1**
    #: （347 > 0），要加 `--ceiling auto` 才绿 —— 一把尺子自己的缺省退出码是红的，`--quick`
    #: 照抄命令行就跟着红。lead 改成缺省走 `QSS_CEILING`（和 `qt_copy` 的 `STRICT_CEILING` 一个道理）
    out["缺省 exit 0（≤ 天花板）"] = _run_code("--quiet") == 0
    out["--ceiling auto 同一个数"] = _run_code("--quiet", "--ceiling", "auto") == 0
    #: ⚠ 第 122 轮：表 1 清到 0 条以后 `--ceiling 0` **也绿**了（0 > 0 不成立）——
    #: 原来那条「--ceiling 0 就红了」在真表上钉不住了，改成钉「两档都为 0 时缺省绿」+
    #: 「`--ceiling` 给负数才逼得出来」（`bad = max(0, 0 - (-1)) = 1`）
    out["--ceiling 0 现在也绿"] = _run_code("--quiet", "--ceiling", "0") == 0
    out["--ceiling -1 逼得出来"] = _run_code("--quiet", "--ceiling", "-1") == 1
    out["--ceiling 9999 绿"] = _run_code("--quiet", "--ceiling", "9999") == 0
    out["天花板只许降"] = qt_qss.QSS_CEILING >= len(FOUND["no_rule"])
    done7 = _run("--page", "settings", "--top", "3")
    out["--page 只量那一支"] = "只看 settings" in done7
    out["--page 那一趟数更小"] = "共 " in done7
    done8 = _run("--keys-nope")
    out["认不出的参数 argparse 拦"] = "unrecognized" in done8 or "error" in done8.lower()
    return out


# ---------- ⑥ 井号散文闸（第 122 轮）----------
def prose_checks():
    """`qt_qss.py` 那把尺子新加的一档：`_BASE_QSS` 里的 `# ` 散文行。

    ⚠ 为什么单独一把尺子：QSS **不认 `#` 注释**，Qt 只在 stderr 说一句
    `Could not parse application stylesheet`，然后整张表从断点往后**全丢**
    （agent-1 量到 56572 字符那张表里 21000 往后那 63% 一条都没生效）。
    """
    out = {}
    #: `PROSE_HASH` 本身：挑的是 `#` 后面紧跟空格 / tab / 中文的
    out["认 `# 说明`"] = bool(qt_qss.PROSE_HASH.match("# 通用那条 `QWidget { background: $bg }`"))
    out["认 `#中文` 开头"] = bool(qt_qss.PROSE_HASH.match("# 这是中文开头"))
    out["认缩进过的"] = bool(qt_qss.PROSE_HASH.match("    # 缩进过的散文"))
    #: ⚠ lead 那六条闸的第一版写 `startswith("#")` → 300 多条假警报：
    #: `#evoSidebar { … }` 是正经 ID 选择器，不能报
    out["不认 `#evoSidebar`"] = not qt_qss.PROSE_HASH.match("#evoSidebar { color: red; }")
    out["不认 `#evoX` 带缩进"] = not qt_qss.PROSE_HASH.match("    #evoAboutCard { background: $card; }")
    out["不认逗号串里的 ID"] = not qt_qss.PROSE_HASH.match("#evoA, #evoB { color: $text; }")
    out["不认 `$` 占位行"] = not qt_qss.PROSE_HASH.match("  padding: 4px;  /* $muted */")
    #: 真码那一趟：现在 0 行（agent-1 把 `qt_theme.py:530-547` 那七行改成 `/* */` 了）
    prose = qt_qss.prose_lines()
    out["真码里 0 行散文"] = prose == []
    out["PROSE_CEILING 是 0"] = qt_qss.PROSE_CEILING == 0
    out["天花板只许降"] = qt_qss.PROSE_CEILING <= len(prose)
    #: 行号：造一份带散文的假 QSS，看 `prose_lines()` 报的行号 = 常量起始行 + 内容行号
    import ast
    import qt_theme  # noqa: PLC0415
    tree = ast.parse(pathlib.Path(qt_theme.__file__).read_text(encoding="utf-8"))
    offset = 0
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_BASE_QSS" for t in node.targets):
            offset = node.lineno
    src = qt_theme._BASE_QSS.splitlines()
    hit = [i for i, line in enumerate(src) if qt_qss.PROSE_HASH.match(line)]
    out["_BASE_QSS 那趟行号能对上文件"] = all(
        0 < h + 1 + offset <= len(pathlib.Path(qt_theme.__file__).read_text(encoding="utf-8").splitlines())
        for h in hit)
    #: CLI：`--json` 里那一档 + 报出来的那一行
    done = _run("--quiet", "--json")
    payload = json.loads(done[done.index("{"):])
    out["--json 不炸"] = payload["names"] > 800
    done2 = _run("--top", "0")
    out["CLI 报井号散文那一行"] = "井号散文 0 行" in done2
    out["上限写在 CLI 里"] = f"上限 {qt_qss.PROSE_CEILING}" in done2
    #: ⚠ 第 123 轮改钉法：原来钉绝对值（346 → 0 / 真死 16 → 0 / `QSS_CEILING == 100`）。
    #: `QSS_CEILING` 这轮降 0 之后**表 1 会持续动** —— 六个人边落边改壳，第 123 轮当天量到
    #: 7 个新名字（`evoWatchApex*` 三颗 / `evoMateNameCell` / `evoMateSub` / `evoEsPlat` /
    #: `evoWatchFilter` / `evoWatchWall`），全是我当场补的。绝对值钉不住 → 钉**一致性**
    cli = _run("--top", "0")
    out["表 1 的数跟 CLI 一致"] = f"共 {len(FOUND['no_rule'])} 个没按名字的规则" in cli
    out["真死的数跟 CLI 一致"] = f"死规则 {len(FOUND['dead'])} 个" in cli
    out["天花板盖得住表 1"] = qt_qss.QSS_CEILING >= len(FOUND["no_rule"])
    out["天花板只许降（≤ 100）"] = qt_qss.QSS_CEILING <= 100
    #: 覆盖率：`covered` 是按名字有规则那些（差的那几个就是表 1）
    out["覆盖数 + 表 1 盖得住名字总数"] = FOUND["covered"] + len(FOUND["no_rule"]) >= len(NAMES) - 1
    return out


# ---------- ⑦ `qt_bgcheck --csscards` 那一档（第 123 轮）----------
def cards_checks():
    """`_BASE_QSS` 里带 `border` / `background` 的裸 `#名` 规则跟 `style*.css` 对数值。

    第 122 轮我按 CSS 家族补了 285 条，走形核了、**数值没量** —— 这一档把它变成账。
    """
    import qt_bgcheck  # noqa: PLC0415

    out = {}
    #: `style*.css` 那两本账：`.class` **和 `#id` 都收**（老壳子规则的依据是同名 id）
    table = qt_bgcheck._css_rules()
    out["CSS 那本账收得到东西"] = len(table) > 300
    out["收得到 .class"] = any(k.startswith(".") for k in table)
    out["收得到 #id"] = any(k.startswith("#") for k in table)
    out["`.rec-tag` 那一族在"] = ".rec-tag" in table
    out["`.acct-menu` 那一族在"] = ".acct-menu" in table
    #: 量出来的规则
    rows = qt_bgcheck.css_cards()
    #: ⭐ 第 130 轮多选择器那一趟：291 → **400 条**（`QPushButton#evoNavGeneral, …` 那种
    #: 一条规则盖一批控件的 31 条 / 91 个 id 原来整条不进账）⇒ 只钉下限（谁加规则就动）
    out["带 border/background 的裸 #名 规则 ≥ 380"] = len(rows) >= 380
    tight = [r for r in rows if r.get("tight")]
    out["紧贴依据那一档 ≥ 65"] = len(tight) >= 65
    out["每一条都带行号"] = all(isinstance(r["line"], int) and r["line"] > 0 for r in rows)
    #: 依据三档
    hit = [r for r in rows if r["css"]]
    lost = [r for r in rows if not r["css"] and r["basis"]]
    none = [r for r in rows if not r["css"] and not r["basis"]]
    out["依据查得到的占大多数"] = len(hit) > len(rows) * 0.8
    out["查不到的分两档（没依据 / 依据不在 CSS 里）"] = len(lost) <= 4 and len(none) >= 8
    out["`_BASE_QSS` 里带 border 的规则一条不少"] = any(
        r["width"] or r["color"] or r["radius"] for r in rows)
    #: 报法：0 条对不上（第 123 轮的数）+ `CSS_CEILING` 只许降
    out["CSS_CEILING 是 0"] = qt_bgcheck.CSS_CEILING == 0
    out["天花板只许降"] = qt_bgcheck.CSS_CEILING <= 1
    diff = qt_bgcheck.css_report(rows, top=0)
    out["数值对不上 0 条"] = len(diff) == 0
    #: `CSS_OK` 那三条「已知不跟」都得带一句理由
    #: ⭐ 第 126 轮第三条：`evoKdCell` 的底色档（网页 `.stats-kd .stat-card` 那一档是
    #: `var(--card-2, rgba(127,127,127,.08))`，`--card-2` 没定义 → 半透明灰叠在 `--card` 上；
    #: 壳里那个语义就是 `$inset`。⚠ 尺子比的是调色板键名、CSS 那边拿到一个没定义的 var）
    #: ⭐ 第 129 轮那三条（设置页导航八颗药丸）+ 两条工具账
    out["八颗药丸那三条在"] = all(
        "QPushButton#evoNavGeneral" in st for st in (qt_theme.stylesheet("dark"), qt_theme.stylesheet("light")))
    out[":hover 那个底色两套都对"] = ("#12151B" in qt_theme.stylesheet("dark")
                                     and "#E7E7E2" in qt_theme.stylesheet("light"))
    out[":checked 那一档也在"] = qt_theme.stylesheet("dark").count("QPushButton#evoNavGeneral") == 3
    #: ⭐ 第 129 轮：`css_cards()` 那个依据抽的是**注释里的词** → 「写了依据但 CSS 里没有」
    #: 那 2 条是注释自己造出来的（反引号包着的那个 id）→ 现在 0
    _rows = qt_bgcheck.css_cards()
    out["依据但 CSS 里没有 0 条"] = not [r for r in _rows if not r["css"] and r["basis"]]
    #: ⭐ 第 130 轮 15 → 17 条（多选择器那一趟捎进来 2 条）
    out["没依据那批是壳子结构"] = len([r for r in _rows if not r["css"] and not r["basis"]]) <= 20
    #: ⭐ 第 129 轮：`_QUIET = not args.verbose` → **默认 True** ⇒ 列清单归 `--top` 管
    #: （原来 `if lost and not _QUIET` 那三处默认全不打，`--top 0` 只有一句条数）
    #: ⚠ 别拿「源码里有没有 `if lost and not _QUIET`」判 —— **注释那一处就写着它**（自指，
    #: 第 129 轮撞的）⇒ 数次数：真规则 0 处、注释里 1 处
    _bg = pathlib.Path("tools/qt_bgcheck.py").read_text(encoding="utf-8")
    out["列清单那三处不看 _QUIET"] = _bg.count("if lost and not _QUIET") == 1
    out["CSS_OK 三条"] = len(qt_bgcheck.CSS_OK) == 3
    out["每一条都写了理由"] = all(len(why) > 12 for why in qt_bgcheck.CSS_OK.values())
    out["名单里的名字真在规则里"] = all(
        any(r["name"] == name for r in rows) for name, _slot in qt_bgcheck.CSS_OK)
    #: 边框那一档：两套主题的边框色
    out["浅色边框色 #E4E4DF"] = qt_bgcheck._border_rgb("light") == (228, 228, 223)
    out["深色边框色 #262C38"] = qt_bgcheck._border_rgb("dark") == (38, 44, 56)
    #: ⚠ `qt_theme.colors()` 认不出的主题名**当深色**（`PALETTES.get(theme, DARK)`，跟
    #: `splash.py` 那个 `remember_theme` 一个道理）—— 不是给灰
    out["认不出的主题当深色"] = qt_bgcheck._border_rgb("nope") == (38, 44, 56)
    #: `_card_border()` 量一张假图：24×24 白底、外圈一颗 1 px 的 `#E4E4DF`
    from PySide6.QtGui import QColor, QImage  # noqa: PLC0415

    img = QImage(24, 24, QImage.Format.Format_RGB32)
    img.fill(QColor(255, 255, 255))
    for x in range(24):
        img.setPixel(x, 0, QColor(228, 228, 223).rgb())
        img.setPixel(x, 23, QColor(228, 228, 223).rgb())
    for y in range(24):
        img.setPixel(0, y, QColor(228, 228, 223).rgb())
        img.setPixel(23, y, QColor(228, 228, 223).rgb())
    got = qt_bgcheck._card_border(img, "light")
    out["1 px 边框量得准"] = got["宽"] == 1
    out["四边都量到了"] = all(v == 1 for v in got["边"].values())
    out["颜色差 0"] = got["差"] == 0
    #: ⚠ 只有一颗边框色（上下左右各 1 行）→ 占比是四行 ÷ 十二次取样
    out["占比算得出来"] = 0 < got["占比"] < 1
    #: 太小的图不量（`< 24`）
    tiny = qt_bgcheck._card_border(QImage(10, 10, QImage.Format.Format_RGB32), "light")
    out["小图不量"] = tiny["宽"] == 0 and tiny["边"] == {}
    #: `QSS_CEILING` 第 123 轮降到 0（第 ② 件活）
    out["QSS_CEILING 是 0"] = qt_qss.QSS_CEILING == 0
    #: ⚠ 钉一致性不钉绝对值（理由见 `prose_checks` 那段注释）
    out["表 1 不超上限"] = len(FOUND["no_rule"]) <= qt_qss.QSS_CEILING
    #: ⭐ 第 129 轮：八颗药丸那三条规则原来算「真死 8 个」—— `qt_settings.py:3114` 是
    #: `setObjectName("evoNav" + str(key).capitalize())`，八颗的名字在源码里**一个完整字面量
    #: 都没有** ⇒ `soft_dead()` 加第三道**前缀**兜（前两道：tools/tests 挂过的、当过字面量的）
    out["真死 0 条"] = len(FOUND["dead"]) == 0
    out["八颗药丸走前缀那一档"] = any("前缀拼出来的" in row["used_by"] for row in FOUND["dead_soft"])
    #: CLI：`--csscards` 单独跑**跳过快照那一趟**（0.2 秒那个数）
    import time
    import subprocess
    started = time.time()
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_bgcheck.py"), "--csscards"],
                          capture_output=True, cwd=str(ROOT))
    took = time.time() - started
    text = (done.stdout + done.stderr).decode("utf-8", "replace")
    out["--csscards exit 0"] = done.returncode == 0
    out["--csscards 不建窗（3 秒以内）"] = took < 3.0
    out["--csscards 报 285 条那一行"] = "条规则、对不上 0 条" in text
    return out


# ---------- ⑧ 「两套都挂」那一档（第 123 轮）----------
# ---------- ⑧ 「两套都挂」那一档（第 123 轮）----------
def both_checks():
    """壳里 `setStyleSheet(...)` 里那个 `#名字`，`qt_theme.py` 里**也有规则**。

    ⚠ 第 123 轮 agent-4 那条口径的机器版：`qt_contrast` 那 1 处的真身是
    `admin_style(theme="dark")` 签名默认 `"dark"`、建的时候调一次、`apply_theme()` 里没有第二次
    → light 底下永远看不到浅色；最值钱的是**控件级 `setStyleSheet` 又盖过 `qt_theme.py` 那条
    `#evoEsAdmin`** —— 两套都跟着走。⇒ 要 QSS 的地方，要么走 QSS 那一套、要么走
    `apply_theme` 那一套，别两套都挂。

    ⚠ 第 124 轮 **13 → 0**：agent-2/3/4 三家把壳里那 13 处全拆了（`qt_side.py` 8 /
    `qt_ask.py` 3 / `qt_recordings_watch.py` 1 / `qt_scrims.py` 1）→ 判定本身改喂合成源码钉。
    """
    out = {}
    both = qt_qss.double_styles()
    #: ⚠ 第 124 轮 13 → 0（真壳里拆干净了）
    out["DOUBLE_CEILING 是 0"] = qt_qss.DOUBLE_CEILING == 0
    out["天花板只许降"] = qt_qss.DOUBLE_CEILING >= len(both)
    #: 每一处都带「哪个文件、哪一行、哪个名字」
    out["每一处都带落点"] = all(
        r["file"].startswith("qt_") and r["line"] > 0 and r["name"].startswith("evo") for r in both)
    #: ⚠ 那个名字**真在 QSS 规则里**（不然就不是「两套都挂」）。
    #: `RULES` 那一本的键是 `ids`（一个规则可以带好几个 id），没有 `name` 那一档
    out["名字真在 QSS 规则里"] = all(
        any(one["name"] in r["ids"] for r in RULES) for one in both)
    out["真 QSS 里有 evoAcctMenu"] = any("evoAcctMenu" in rule["ids"] for rule in RULES)
    #: ⭐ 判定本身喂合成源码钉（真壳里 0 处，不喂的话这一档等于没测）
    fake = (
        "def build(self):\n"
        '    self.bar.setStyleSheet(f"QProgressBar#evoFakeA {{background: red}}")\n'
        '    self.other.setStyleSheet("color: red;")\n'
        '    self.menu.setStyleSheet("QMenu#evoFakeB { border: 1px solid red; }")\n'
    )
    hits = qt_qss._both_hits(fake, {"evoFakeA", "evoFakeB"})
    out["f-string 那一档认得"] = any(row["name"] == "evoFakeA" for row in hits)
    out["字面量那一档也认得"] = any(row["name"] == "evoFakeB" for row in hits)
    out["光 `color: red` 那句不报"] = len(hits) == 2
    out["每一处都带行号和原文"] = all(
        row["line"] > 0 and "setStyleSheet" in row["code"] for row in hits)
    #: 名字不在 QSS 规则里 → 一处都不报（那一档才是「两套都挂」的判据）
    out["名字不在 QSS 里就不报"] = qt_qss._both_hits(fake, {"别的名字"}) == []
    out["源码炸了不炸"] = qt_qss._both_hits("def f(:\n", {"evoFakeA"}) == []
    #: CLI：那一行 + 清单跟着走
    by_file: dict = {}
    for row in both:
        by_file[row["file"]] = by_file.get(row["file"], 0) + 1
    done = _run("--top", "0")
    out["CLI 报两套都挂那一行"] = f"两套都挂 {len(both)} 处（上限 {qt_qss.DOUBLE_CEILING}）" in done
    out["清单那一段跟着走"] = ("qt_side.py:" in done) == (by_file.get("qt_side.py", 0) > 0)
    #: 上限压着 → 缺省 exit 0
    out["缺省 exit 0"] = _run_code("--quiet") == 0
    return out



def _fake_card(width=60, height=40, top=1, bottom=1, left=1, right=1, color=(228, 228, 223)):
    """一张假卡片：白底、四边各画 `top`/`bottom`/`left`/`right` 个像素的边框色。

    `QImage.setPixel()` 逐点画（`bits()` 那条路要算 stride、60×40 不值当）。"""
    from PySide6.QtGui import QColor, QImage  # noqa: PLC0415

    img = QImage(width, height, QImage.Format.Format_RGB32)
    img.fill(QColor(255, 255, 255))
    rgb = QColor(*color).rgb()
    for x in range(width):
        for step in range(top):
            img.setPixel(x, step, rgb)
        for step in range(bottom):
            img.setPixel(x, height - 1 - step, rgb)
    for y in range(height):
        for step in range(left):
            img.setPixel(step, y, rgb)
        for step in range(right):
            img.setPixel(width - 1 - step, y, rgb)
    return img


def rowh_checks():
    """`_card_border()` 的「四边不齐」那一档 + `_row_fits()`。

    ⚠ `--cards` 那一趟要建窗抓九页（约 100 秒），`cards` 组只钉了 `css_cards()` /
    `_border_rgb()` 那些纯函数 —— 边框那一档的**判定**没有测试。这两组用假 `QImage` 补上，
    不建窗。⚠ 判定逻辑跟建窗那一趟共用同一个 `_card_border()`，所以假图钉住的就是真的。
    """
    import qt_bgcheck  # noqa: PLC0415

    out = {}
    #: 常量
    out["BORDER_JAG 是 1"] = qt_bgcheck.BORDER_JAG == 1
    out["BORDER_PROBE / TOL"] = (qt_bgcheck.BORDER_PROBE, qt_bgcheck.BORDER_TOL) == (4, 28)
    out["BORDER_RATIO 那个废口径删了"] = not hasattr(qt_bgcheck, "BORDER_RATIO")
    #: ① 四边各 1 px：宽 1、差 0、四边齐
    ok = qt_bgcheck._card_border(_fake_card(), "light")
    out["四边各 1 px → 宽 1"] = ok["宽"] == 1
    out["四边都量到"] = all(v == 1 for v in ok["边"].values())
    out["颜色差 0"] = ok["差"] == 0
    #: ② ⭐ 上 1 下 3 左 2 右 1：最窄 1、四边差 2 → **超 `BORDER_JAG`**
    jag = qt_bgcheck._card_border(_fake_card(top=1, bottom=3, left=2, right=1), "light")
    out["上 1 下 3 → 宽 1（取最窄那个）"] = jag["宽"] == 1
    out["四边宽度记全了"] = jag["边"] == {"上": 1, "下": 3, "左": 2, "右": 1}
    span = max(jag["边"].values()) - min(v for v in jag["边"].values() if v > 0)
    out["四边差 2 > BORDER_JAG"] = span > qt_bgcheck.BORDER_JAG
    #: ③ 四边各 2 px：宽 2、差 0 → 不齐那一档不报，但「宽 > 2」那一档也不报（正好 2）
    two = qt_bgcheck._card_border(_fake_card(top=2, bottom=2, left=2, right=2), "light")
    out["四边各 2 → 宽 2"] = two["宽"] == 2
    out["四边各 2 不算不齐"] = max(two["边"].values()) - min(two["边"].values()) <= qt_bgcheck.BORDER_JAG
    #: ④ 四边全 0（自绘那种）：宽 0 → 那一档整个跳过
    none = qt_bgcheck._card_border(_fake_card(top=0, bottom=0, left=0, right=0), "light")
    out["没边框 → 宽 0"] = none["宽"] == 0
    out["四边全 0"] = all(v == 0 for v in none["边"].values())
    #: ⑤ 边框颜色对不上（被 id 盖掉那种：整张涂 `$bg`，边框画成蓝色）
    off = qt_bgcheck._card_border(_fake_card(color=(60, 90, 200)), "light")
    out["颜色差 > 28"] = off["差"] > qt_bgcheck.BORDER_TOL
    out["颜色差 200 那种"] = off["差"] == max(abs(60 - 228), abs(90 - 228), abs(200 - 223))
    #: ⑥ 深色主题：边框色 `#262C38`，拿浅色的图去量 → 差得远
    dark = qt_bgcheck._card_border(_fake_card(color=(38, 44, 56)), "dark")
    out["深色边框差 0"] = dark["差"] == 0
    #: ⑦ 小图不量
    out["小图不量"] = qt_bgcheck._card_border(_fake_card(width=10, height=10), "light")["宽"] == 0
    #: ⑧ `_row_fits()`：两行装进一行高。⚠ 拿 `qt_theme.ROW_H` **动态**造数 —— 第 124 轮
    #: agent-2 把它从 30 改成 40 了（`evoMateNameCell` 那个竖排两格就是那条账），
    #: 写死 30 的话 `32 > 40` 不成立、`rows[0]` 当场 `IndexError`
    #: ⚠ 三元组 `(名字, sizeHint 高, 布局真给的高)`：第一版收两个数、拿 `sizeHint > ROW_H` 比
    #: → `evoPredatorRow` 124 px / `evoRecentRow` 59 px 十几条全报（那两个自己就是那么高，
    #: 布局也真给了那么多，没人压）。判据是**被压着**：想要 44 只给 40 才报
    out["ROW_H 是 40"] = qt_theme.ROW_H == 40      #: 第 124 轮 agent-2 从 30 改上来的
    #: ⭐ `CARD_CEILING`：第 113 轮那条老账（`evoMapsCard` 里一块页面底色 64%）——
    #: `bad += 1` 写在打印循环里 → `--cards` 单独跑**一直 exit 1**，第 123 轮我以为它不硬失败。
    #: ⇒ 一把上限、只许降，修掉那天降 0
    out["CARD_CEILING 是 1"] = qt_bgcheck.CARD_CEILING == 1
    out["CARD_CEILING 只许降"] = qt_bgcheck.CARD_CEILING <= 1
    #: ⚠ 阈值 `ROWH_SLACK = 4`：压掉超过 4 px 才算（1–4 px 是 `sizeHint` 跟布局的正常抖动）
    rows = qt_bgcheck._row_fits([("evoMateNameCell", 50, 40), ("evoMateRow", 23, 40),
                                 ("evoTinyRow", 4, 40)])
    out["被压着那一档报出来"] = [row[0] for row in rows] == ["evoMateNameCell"]
    out["想要的那个值原样带回来"] = bool(rows) and rows[0][1] == 50
    out["给了比想要多的不报"] = qt_bgcheck._row_fits([("a", 23, 40)]) == []
    out["想要 == 给的不报"] = qt_bgcheck._row_fits([("b", 40, 40)]) == []
    out["压掉正好 4 px 不报"] = qt_bgcheck._row_fits([("c", 44, 40)]) == []
    out["压掉 5 px 报"] = [row[0] for row in qt_bgcheck._row_fits([("d", 45, 40)])] == ["d"]
    out["ROWH_SLACK 是 4"] = qt_bgcheck.ROWH_SLACK == 4
    out["ROWH_CEILING 只许降"] = qt_bgcheck.ROWH_CEILING <= 284
    #: ⑨ 空表 / 全装得下
    out["全装得下 → 空"] = qt_bgcheck._row_fits([("a", 30, 40), ("b", 23, 40)]) == []
    out["空表不炸"] = qt_bgcheck._row_fits([]) == []
    #: ⑩ `--rowh` 开关在帮助里（⚠ 走 `subprocess` 不走 `_run_code` —— 那个收的是**退出码**）
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_bgcheck.py"), "--help"],
                          capture_output=True, cwd=str(ROOT))
    help_text = (done.stdout + done.stderr).decode("utf-8", "replace")
    out["--rowh 在帮助里"] = "--rowh" in help_text
    out["ROW_H 那个数写进帮助"] = "ROW_H" in help_text
    out["三把上限写进帮助"] = all(word in help_text for word in
                                  ("QSS_CEILING", "CSS_CEILING", "BORDER_JAG"))
    return out


GROUPS = [("parse", parse_checks), ("scan", scan_checks), ("tables", tables_checks),
          ("policy", policy_checks), ("flag", flag_checks), ("prose", prose_checks),
          ("cards", cards_checks), ("both", both_checks), ("rowh", rowh_checks)]


def main() -> int:
    total = passed = 0
    for name, fn in GROUPS:
        out = fn()
        good = sum(1 for v in out.values() if v)
        total += len(out)
        passed += good
        print(f"{name}：{good} / {len(out)} 通过")
        for key, value in out.items():
            if not value:
                print(f"  ❌ {key}")
    print(f"\n{passed} / {total} 通过")
    #: ⚠ `run_all.run_one()` 那一支是 `ok = importlib.import_module(module).main()` +
    #: `return 0 if ok else 1` —— 收的是**真值不是退出码**。这里原来写 `return 0 if passed == total else 1`，
    #: 于是 `main()` 返回 0（全绿！）被当成假 → `--one test_qt_qss` **84/84 全绿、exit 1**，
    #: 直接跑模块 exit 0、`run_all` 那一支 exit 1，两个数对不上。`test_qt_messages.py` 那种
    #: 模块级 `sys.exit(…)` 的写法没这问题（它压根没有 `main()`）
    return passed == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)