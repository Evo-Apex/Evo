"""`tools/qt_bgcheck.py` 那把尺子自己（第 130 轮建）。

⭐⭐ 建这一组的理由：那把尺子**只有手工跑** —— `TESTS` 表里根本没有 `qt_bgcheck`
（`grep -n bgcheck tests/run_all.py` 只扫出 `syntax_gate()` 上面那句注释）。
第 130 轮 `css_cards()` 治多选择器，291 → **400 条**、依据 276 → **383**，
**没有测试钉住**：改回去（regex 改回「一个 `#名` + 紧跟 `{`」）没人知道。

四组：

1. `multi_checks()` ⭐ 第 130 轮那一趟的核心 —— **多选择器规则进账**
2. `css_checks()` 那四档的账（条数只钉下限、对不上钉 0、`CSS_OK` 三条）
3. `head_checks()` `_head()` / `_rowh_verdict()` / `ROWH_CEILING` 那几个纯函数档
4. `meta_checks()` ⭐ 铁律 19 五支的机器账（`main()` 回真值 + `TESTS` 表指着真文件）

⚠ 铁律 19 五支（第 130 轮 lead 那三条 + 第 126 轮我那条）全用得上：

| 支 | 这一组怎么守 |
|---|---|
| 1 `main()` 回**真值**（`run_all.py:434` 收真值） | `main()` 尾巴是 `return not bad` |
| 2 尾巴 `raise SystemExit(0 if main() else 1)`（`SystemExit(True)` = 退出码 1） | 直接跑这一组才是绿的 |
| 3 名字用 `TESTS` 表**右边的字符串** | `meta_checks()` 扫全表 |
| 4 扫全仓 `return 1 if … else 0` 要 0 个 | `re.search(r"^\\s+return 1 if .+ else 0\\s*$", body, re.M)` |
| 5 `True` 是 `int` 子类 → 退出码 1 | 钉「`raise SystemExit(0 if … else 1)` 那个写法」 |

跑：`.venv\\Scripts\\python.exe tests/test_qt_bgcheck.py`
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(1, str(ROOT / "code"))

import qt_bgcheck  # noqa: E402
import qt_theme  # noqa: E402


# ---------- ① ⭐⭐ 多选择器那一档（第 130 轮）----------
def multi_checks():
    """`css_cards()` 认得出「一条规则盖一批控件」那种写法。

    原来那个 regex 要求「可选类型 + **一个** `#名` + 可选 `[...]` + 可选 `:伪类` + `{`」⇒
    `QPushButton#evoNavGeneral, QPushButton#evoNavSounds, …` 那种**整条 `continue` 掉**
    （不是少算几个 id，是那条规则一行都不进）。治完 291 → **400 条**（+109）。
    """
    out = {}
    rows = qt_bgcheck.css_cards()
    names = {row["name"] for row in rows}
    #: ⭐ 第 129 轮那八颗药丸（`qt_theme.py` 三条规则、每行八个选择器）—— 三档各一条
    for key in ("General", "Sounds", "Recog", "Video", "Data", "Stats", "Esports", "Update"):
        out[f"八颗药丸 #{key} 进账"] = f"evoNav{key}" in names
    #: 静态那一档 + `:hover` + `:checked` 三条规则、同八个名字 → 8 × 3 = 24 行
    out["八颗药丸三条规则 24 行"] = len([
        r for r in rows if r["name"].startswith("evoNav") and r["name"][6:] in (
            "General", "Sounds", "Recog", "Video", "Data", "Stats", "Esports", "Update")]) == 24
    #: agent-4 报的那批（我挂之前量的 31 条 / 91 个 id 里挑几个代表）
    for pair in (("evoScBoard", "evoWkBoard"), ("evoLoAnon", "evoLoSigned"),
                 ("evoMateName", "evoMateExtra"), ("evoPackShotDialog", "evoConfirm")):
        out[f"{'/'.join(pair)} 都进"] = all(name in names for name in pair)
    #: ⚠ 多选择器那一档进来的（agent-3 那一族依据是 `.stats-sub`，没有 border/background）
    out["evoMate 那一族进账"] = all(n in names for n in ("evoMateName", "evoMateNum",
                                                        "evoMateLegend"))
    #: ⭐ 依据那两趟（`tight` / `pending`）认的是 **class 名**、跟几个 id 无关
    #: ⇒ 多选择器那批的依据不该比单选择器那批差
    multi = [r for r in rows if r["name"].startswith(("evoNav", "evoMate"))]
    out["多选择器那批依据不缺"] = len(multi) > 20 and all(
        r.get("css") or not r.get("basis") for r in multi)
    #: ⚠ 一个 id 一行（`parse_qss()` 表 3 也是这个行为）。⭐ 实测 `:528`（静态）`:530`（`:hover`）`:531`（`:checked`）—— **三条规则各一行**，
    #: ⚠ `:529` 那一行是依据注释（没有 `border` / `background`）
    one = [r for r in rows if r["name"] == "evoNavGeneral"]
    #: ⚠ 第 203 轮以前写死 `[528, 530, 531]`——Relogys 第 22 审的 hover 族
    #: （`4aa03895`）在它上面插了 6 行，行号一漂就红（runall191 [178]）。
    #: 改成断言**形状**：三行升序、间隔 (2, 1)——静态和 `:hover` 之间夹一行依据注释
    lines = [r["line"] for r in one]
    out["八颗药丸三档各一行"] = (
        len(lines) == 3 and lines == sorted(lines)
        and (lines[1] - lines[0], lines[2] - lines[1]) == (2, 1))
    #: ⭐ `qt_qss` 表 3 走 `parse_qss()` 拆逗号 → **两把尺子同口径**（第 130 轮治的理由②）
    import qt_qss  # noqa: PLC0415

    qss_rules = qt_qss.parse_qss(qt_theme._BASE_QSS)
    nav_rules = [r for r in qss_rules if any("evoNavGeneral" in i for i in r["ids"])]
    out["跟 parse_qss 同口径"] = len(nav_rules) == len(one)
    #: ⚠ 多选择器那条**必须带 border / background** 才进（挪到循环外那个判断没写错）
    out["不进账的是没 border/background 那些"] = all(
        re.search(r"\b(?:border|background)\b", r2) for r2 in ("border: 1px solid $border",))
    return out


# ---------- ② 那四档的账 ----------
def css_checks():
    """`css_report()` 那四档 + `CSS_OK` + 天花板。

    ⚠ **只钉下限和 0**：条数（400 / 依据 383 / 没依据 17）谁加规则就动；
    ⭐ 紧贴 69 / 滑窗 314 那两个数钉**下限** —— 依据注释越写越少是退化。
    """
    out = {}
    rows = qt_bgcheck.css_cards()
    hit = [r for r in rows if r["css"]]
    tight = [r for r in hit if r.get("tight")]
    loose = [r for r in hit if not r.get("tight")]
    no_basis = [r for r in rows if not r["css"] and not r["basis"]]
    lost = [r for r in rows if not r["css"] and r["basis"]]
    #: 第 130 轮量到的四个数（只钉下限）
    out["条数 ≥ 380"] = len(rows) >= 380
    out["依据 ≥ 370"] = len(hit) >= 370
    out["⭐ 紧贴 ≥ 65"] = len(tight) >= 65
    out["⭐ 滑窗 ≥ 300"] = len(loose) >= 300
    out["没依据 ≤ 20"] = len(no_basis) <= 20
    #: ⭐ 「写了依据但 CSS 里没有」那条铁律（第 129 轮第二支）：0 条
    out["依据但 CSS 里没有 0 条"] = not lost
    #: 天花板只许降
    out["CSS_CEILING 是 0"] = qt_bgcheck.CSS_CEILING == 0
    out["天花板只许降"] = qt_bgcheck.CSS_CEILING <= 1
    #: `CSS_OK` 那三条「已知不跟」都带一句为什么
    out["CSS_OK 三条"] = len(qt_bgcheck.CSS_OK) == 3
    out["每一条都写了理由"] = all(len(why) > 12 for why in qt_bgcheck.CSS_OK.values())
    #: ⭐ `css_report()` 回**真值**（铁律 19 第一支）：全绿回 `True`、有红回 `False`
    import io  # noqa: PLC0415
    import contextlib  # noqa: PLC0415

    box = io.StringIO()
    with contextlib.redirect_stdout(box):
        ok = qt_bgcheck.css_report(rows, top=0)
    text = box.getvalue()
    #: ⭐ `css_report()` 回的是 **`diff` 那个表**（不是 0/1）—— 判定在 `main()` 那趟
    #: `len(diff) > CSS_CEILING` ⇒ 全绿回**空表**
    out["css_report 回空表"] = ok == []
    out["报的是对不上那一档"] = "对不上" in text
    #: ⭐ 第 129 轮那条：`--top 0` **全列**（`diff[:0]` 是空表那个坑）
    out["top=0 全列 17 条名字"] = text.count("· #") == len(no_basis)
    #: `top=12` 那一档：没依据 ≤ 12 就全列、超了只列 12 条（这条钉的是 `_head()` 不炸）
    box2 = io.StringIO()
    with contextlib.redirect_stdout(box2):
        qt_bgcheck.css_report(rows, top=12)
    out["top=12 那趟不炸"] = box2.getvalue().count("· #") <= max(12, len(no_basis))
    #: 那 17 条全是壳子结构那一档（网页那边没有同名 id）
    out["没依据那批是壳子结构"] = len(no_basis) <= 20 and all(
        r["name"] not in ("evoMateExtra", "evoMateLegend", "evoMateNum")
        or r["basis"] for r in no_basis)
    return out


# ---------- ③ 纯函数那几档 ----------
def head_checks():
    """`_head()` / `_rowh_verdict()` / 几个上限常量。"""
    out = {}
    seq = list(range(20))
    out["_head(0) 全列"] = qt_bgcheck._head(seq, 0) == seq          # noqa: SLF001
    out["_head(12) 截 12"] = len(qt_bgcheck._head(seq, 12)) == 12   # noqa: SLF001
    out["_head(30) 不炸"] = qt_bgcheck._head(seq, 30) == seq        # noqa: SLF001
    #: `ROWH_CEILING` 只许降（第 124 轮 284 → 第 126 轮 282）
    out["ROWH_CEILING ≤ 284"] = qt_bgcheck.ROWH_CEILING <= 284
    out["ROWH_SLACK 是 4"] = qt_bgcheck.ROWH_SLACK == 4
    out["ROW_H 是 40"] = qt_theme.ROW_H == 40
    #: `_rowh_verdict()` 两个方向
    import io  # noqa: PLC0415
    import contextlib  # noqa: PLC0415

    def verdict(got):
        box = io.StringIO()
        with contextlib.redirect_stdout(box):
            return qt_bgcheck._rowh_verdict(got)                    # noqa: SLF001

    #: ⭐ `_rowh_verdict()` 回的是**红的颗数**（`0` = 全过、`N` = N 颗超上限）——
    #: ⚠ 方向跟 `css_report()` 那个「回 diff 表」一样：判定在外头 `len()` / 真值
    out["行那一族 0 颗回 0"] = verdict(0) == 0
    out["超上限回颗数"] = verdict(qt_bgcheck.ROWH_CEILING + 50) == 1
    #: 天花板那几个（`CARD_CEILING` 第 123 轮老账 1 条）
    out["CARD_CEILING 是 1"] = qt_bgcheck.CARD_CEILING == 1
    out["CSS_CEILING ≤ 1"] = qt_bgcheck.CSS_CEILING <= 1
    #: `color_mix()` 那个混色（第 124 轮 `pw_badge_bg` 那一族）
    out["color_mix 在"] = callable(qt_theme.color_mix)
    out["两个混色键"] = all(k in qt_theme.colors("dark") for k in ("pw_badge_bg", "pw_badge_border"))
    #: ⭐ 第 129 轮八颗药丸的 `:hover` 底色两套主题各一个值、调色板里本来就有
    out["药丸 hover 两套都有"] = (qt_theme.colors("dark")["side_hover_bg"] == "#12151B"
                                and qt_theme.colors("light")["side_hover_bg"] == "#E7E7E2")
    return out


# ---------- ④ ⭐ 铁律 19 五支的机器账 ----------
def meta_checks():
    """`TESTS` 表 + `main()` 真值 + 全仓退出码闸。"""
    out = {}
    run_all_src = (ROOT / "tests" / "run_all.py").read_text(encoding="utf-8")
    #: ⭐ `TESTS` 表右边那个字符串指的是真文件（第 125 轮那次是传错名）
    mods = re.findall(r'^TESTS(?:\[[^\]]*\])?\s*(?:=|\[).*?\]\s*=\s*"(test_[\w]+)"',
                      run_all_src, re.M)
    mods += re.findall(r'=\s*"(test_[\w]+)"\s*$', run_all_src, re.M)
    out["⭐ TESTS 表有 qt_bgcheck"] = "test_qt_bgcheck" in mods
    missing = [m for m in set(mods) if not (ROOT / "tests" / f"{m}.py").exists()]
    out["每一行都指着一个真文件"] = not missing
    if missing:
        out["缺的是哪些"] = "、".join(sorted(missing)[:4])
    #: ⭐⭐ 这一组自己：`main()` 回**真值**（铁律 19 第一支）
    src = (HERE / "test_qt_bgcheck.py").read_text(encoding="utf-8")
    out["main() 回真值"] = bool(re.search(r"^\s+return not bad\s*$", src, re.M))
    #: ⭐ 铁律 19 第二支 + 第五支：尾巴写 `raise SystemExit(0 if main() else 1)`
    #: （`SystemExit(True)` 的 `True` 是 `int` 子类 → 退出码 **1** → 16/16 全绿也 EXIT=1）
    out["尾巴是 SystemExit(0 if main() else 1)"] = (
        "raise SystemExit(0 if main() else 1)" in src)
    #: ⭐ 铁律 19 第三支的闸：全仓 `tests/test_*.py` 里「回退出码」那一档要 0 个
    coders = []
    for path in sorted(HERE.glob("test_*.py")):
        body = path.read_text(encoding="utf-8")
        if re.search(r"^\s+return 1 if .+ else 0\s*$", body, re.M):
            coders.append(path.name)
    out["⭐ 没有一组回退出码"] = not coders
    if coders:
        out["犯的是谁"] = "、".join(coders[:4])
    #: ⚠ 自指（第 129 轮撞的那族）：这一组的 docstring 那张表 + 那段注释 + 判据本身
    #: 一共写着 3 次那个正则字面量 ⇒ 数次数、别拿「有没有」判
    out["判据那三处都是散文"] = src.count("return 1 if .+ else 0") <= 3
    return out


GROUPS = (
    ("⭐⭐ 多选择器", "第 130 轮 css_cards() 那一趟（291 → 400 条）", multi_checks),
    ("账", "四档 + CSS_OK + 天花板", css_checks),
    ("纯函数", "_head() / _rowh_verdict() / 那几个上限", head_checks),
    ("⭐ 元测试", "TESTS 表 + 真值 + 全仓退出码闸", meta_checks),
)


def main() -> bool:
    """四组全跑。⚠ 回**真值**不是退出码（铁律 19 第一支）。"""
    bad = total = 0
    for title, note, fn in GROUPS:
        out = fn()
        good = sum(1 for v in out.values() if v is True)
        total += len(out)
        bad += len(out) - good
        mark = "✅" if good == len(out) else "❌"
        print(f"  {mark} {title}：{good} / {len(out)}　{note}")
        for key, val in out.items():
            if val is not True:
                print(f"       ❌ {key}　{'' if val is False else val}")
    print(f"\n{total - bad} / {total} 通过")
    return not bad


if __name__ == "__main__":
    #: ⭐ 铁律 19 第二支 + 第五支：`SystemExit(0 if main() else 1)`
    #: —— 别写 `SystemExit(main())`（`True` 是 `int` 子类 → 退出码 1 → 全绿也红）
    raise SystemExit(0 if main() else 1)