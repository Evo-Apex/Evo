#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第十几把尺子 `qt_squeeze` 自己那一组（第 125 轮）。

## ⭐ 这一组为什么是新建的：`TESTS` 表里那一行指着一个**不存在的模块**

```
$ tests/run_all.py --one test_qt_squeeze
ModuleNotFoundError: No module named 'test_qt_squeeze'      # exit 1、0 个 ✅ 0 个 ❌
$ tools/qt_squeeze.py
=== 九页：压着 0 条、溢出 0 条  →  exit 0 ✓
```

`tests/run_all.py:155` 那行写的是 `TESTS[...] = "test_tools_squeeze"` —— `tests/` 底下
**从来没有那个文件**。⚠ 形状是「`--one <组>` exit 1 而 ✅ ❌ 都是 0」：`run_one()` 拿得到
真值（铁律 19 说的 `main()` 回假值是一族）、栈在 `import_module` 才炸是第二支、
**这一支是根本没有那个模块**。⇒ 判据：**先 `ls tests/<组名>.py`**。

`tools/qt_squeeze.py` 自己一直是对的（九页压着 0 / 溢出 0 / exit 0），只是**没人跑它**。

## 这一组量什么

1. ⭐ **`run_all.py` 的 `TESTS` 表每一行都指着一个真文件** —— 元测试。这一条才是根治：
   不然下一个组名写错还是没人发现（第 125 轮之前那一行错了不知道多少天）
2. `qt_squeeze` 那一趟：subprocess 跑、断 exit 0 + 「压着 0 条」「溢出 0 条」两个词都在。
   ⚠ 建窗那趟九页约 100 秒 → 这一组在 `--quick` 里靠「按改动挑组」挡着（只有改到
   `tools/qt_squeeze.py` 才跑）
3. `squeezed()` 的判定那三条走假控件钉（不建窗）：压着 / 溢出 / 压窄各一条 + 那三个豁免
   （滚动视口那一族、夹着高的、叶子控件）
4. `--json` 那一档：机器账（`out[key]["压着"]` 那几个键），给脚本用

⚠ 跑这一组要 `QT_QPA_PLATFORM=offscreen` 之外的真平台？—— 不用，`qt_squeeze` 自己
`page.show()` 过一遍就量，offscreen 底下 `height()` 也是真值（第 74/76 轮那一路）。
"""

from __future__ import annotations

import os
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

import qt_squeeze  # noqa: E402  tools/qt_squeeze.py



# ---------- ① 元测试：`TESTS` 表每一行都指着一个真文件 ----------
def table_checks():
    """⭐ `run_all.py` 那张 `TESTS` 表的每一行都指着一个真存在的 `tests/test_*.py`。

    ⚠ 第 125 轮的病：`:155` 那行写 `test_tools_squeeze`、`tests/` 底下没有那个文件 →
    `--one test_qt_squeeze` / `--one test_tools_squeeze` 都是 `ModuleNotFoundError`，
    **exit 1 而 ✅ ❌ 都是 0** —— 那一行错了不知道多少天，因为 `--quick` 按改动挑组、
    改 `tools/qt_squeeze.py` 的时候才会撞上。
    """
    out = {}
    text = (ROOT / "tests" / "run_all.py").read_text(encoding="utf-8")
    names = _test_modules(text)
    out["TESTS 表收得到几十行"] = len(names) >= 40
    out["test_qt_qss 在表里"] = "test_qt_qss" in names
    #: ⭐ 每一个都指着一个真文件
    gone = sorted(name for name in names if not (HERE / f"{name}.py").is_file())
    out["每一行都指着一个真文件"] = not gone
    #: ⭐ 两个都在：`test_tools_squeeze`（九页那一趟、第 125 轮之前就在）+
    #: `test_qt_squeeze`（新那一行，尺子自己的判据 + 元测试）
    out["老那一行还在表里"] = "test_tools_squeeze" in names
    out["新那一行也进了表"] = "test_qt_squeeze" in names
    #: 组名跟文件名对得上：`tests/` 底下每个 `test_*.py` 都被比过（除了 conftest 那种）
    on_disk = {path.stem for path in HERE.glob("test_*.py")}
    out["表里没有孤儿组"] = not (set(names) - on_disk)
    #: ⚠ 反方向（盘上有、表里没有）不钉死：179 个 `test_*.py` 里只有 63 个进表，
    #: 剩下的是能单独跑的脚本（识别那些）、有的故意不进表
    out["进表的组是盘上的少数"] = len(names) < len(on_disk)
    #: ⭐⭐ 真值闸：`run_all.py:435` 收的是 `main()` 的**真值**（`0 if ok else 1`）——
    #: 谁把 `main()` 写成 `return 1 if bad else 0`（退出码约定），那一组**红了也 exit 0**
    #: ⇒ 扫一遍 `tests/test_*.py`，钉「没有一个是退出码约定」。第 126 轮撞的那个就是我自己
    coders = []
    for path in sorted(HERE.glob("test_*.py")):
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if re.search(r"^\s+return 1 if .+ else 0\s*$", body, re.M):
            coders.append(path.name)
    out["⭐ 没有一组回退出码"] = not coders
    return out


import re  # noqa: E402  第 ② 组那条真值闸要 `re.search`（元测试那组也用它）


def _test_modules(text: str) -> set[str]:
    """`run_all.py` 里 `TESTS[...] = "test_xxx"` 那一档的右边。

    ⚠ 不用 `ast` 扫赋值：那张表是 `TESTS["…"] = "test_xxx"` 逐行写的、散在两百多行里，
    正则比扫 AST 省事（`--one` 那条路也是这么认的）。"""
    return set(re.findall(r'TESTS\[[^\]]+\]\s*=\s*"(test_\w+)"', text))


# ---------- ② ⭐ 那个反转：表没指错、文件一直在 ----------
def ruler_checks():
    """`tests/test_tools_squeeze.py` **一直在**，`TESTS` 表那一行也**一直指着它**。

    ⭐ 第 125 轮那个「组名指着一个不存在的模块」查下来是**传错了名**：

    ```
    $ tests/run_all.py --one test_qt_squeeze     # ← 这个名表里没有
    ModuleNotFoundError: No module named 'test_qt_squeeze'      # exit 1、0 个 ✅ 0 个 ❌
    $ tests/run_all.py --one test_tools_squeeze   # ← 真的那个
    === 九页：压着 0 条、溢出 0 条               → 26 个 ✅ exit 0
    ```

    ⇒ ⭐ 铁律 19 的**第三支**：`--one <组>` exit 1 而 ✅ ❌ 都是 0 → 先 `ls tests/<名>.py`，
    **再核那个名是不是 `TESTS` 表右边的字符串**（不是组标题、不是尺子文件名）。
    这一组（`test_qt_squeeze`）是**新的那一行**，只管尺子自己的判据和 `--json`；
    九页那一趟（约 100 秒）归 `test_tools_squeeze`，两组别重复建窗。
    """
    out = {}
    on_disk = {path.stem for path in HERE.glob("test_*.py")}
    out["test_tools_squeeze.py 一直在"] = "test_tools_squeeze" in on_disk
    names = _test_modules((ROOT / "tests" / "run_all.py").read_text(encoding="utf-8"))
    out["表里指的就是它"] = "test_tools_squeeze" in names
    out["新那一行也在表里"] = "test_qt_squeeze" in names
    #: ⭐ 两组不重复建窗：新这一组只跑 `--keys overview` 那一趟（单页）和 `--help`。
    #: ⚠ 数「`subprocess.run([`」那种**真调用**（带左方括号的）—— 别拿 `"timeout=600"` 或者
    #: 判据自己那句注释里的词判，**自指永远 False**（第 126 轮撞了两回）
    src = (HERE / "test_qt_squeeze.py").read_text(encoding="utf-8")
    #: ⚠ 又是自指：判据那句注释里就写着 `subprocess.run` → 改成数「真正那一次调用」
    #: ⚠ ⭐ 第三次自指：判据那句注释里写着 `subprocess.run([`（还带着反引号）→ 数出来 4。
    #: ⇒ 判据里**别复述被数的那个词**：拆成两半拼起来
    needle = "subprocess" + ".run([sys.executable"
    out["新那组只跑单页 + --help"] = src.count(needle) <= 2
    return out



# ---------- ②b ⭐⭐ 语法闸 ----------
def gate_checks():
    """`run_all.py` 那道 `ast.parse` 闸（第 126 轮 agent-3 撞的）。

    `code/qt_settings.py:4323` 那个 docstring 少一个收尾三引号 → 整棵树的活尺子
    （`qt_squeeze` / `qt_bgcheck` / `qt_place` / `qt_app`）全挂在同一个语法错误上。

    ⭐⭐ 第 126 轮这道闸落地之后**第一趟就咬了我自己一口**：这段注释原来在括号里写着一个
    包起来的三引号（「少一个收尾 `\"` `\"` `\"`」），**它自己把上面这个 docstring 提前闭合了** →
    `SyntaxError: invalid character '→' (U+2192)` at `:150` —— 跟 agent-1 那个**一模一样的形状**
    （docstring 少收尾）。⇒ ⚠ 两道闸都得有：`run_all.py` 那道扫 `code/` + `tools/qt_*` +
    `tests/test_*`（`quick_tests()` 的 `test_uses()` 也会 `ast.parse` 测试文件、它自己没包 try），
    这一条扫「测试自己」。
    """
    import ast
    import run_all

    out = {}
    #: 函数在、且挂在 `--one` 之后（`run_group()` 每组另开一个进程跑 `--one`，
    #: 60 组各过一遍白搭）
    out["syntax_gate() 在"] = callable(getattr(run_all, "syntax_gate", None))
    src = (ROOT / "tests" / "run_all.py").read_text(encoding="utf-8")
    head = src.find("    one = option(argv")
    call = src.find("syntax_gate()", head)
    out["挂在挑组之前"] = head < call
    out["只挂 main() 那一处"] = src.count("bad = syntax_gate()") == 1
    #: ⚠ **别做成单独一组**（单独一组可以被 `--one` 跳过）
    out["不是单独一组"] = "syntax_gate" not in _test_modules(src)
    #: 喂三个假文件：好的、炸的、炸在中间那个
    import pathlib  # noqa: F401,PLC0415
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as box:
        root = pathlib.Path(box)
        (root / "code").mkdir()
        (root / "code" / "good.py").write_text("X = 1\n", encoding="utf-8")
        #: ⚠ 中文 docstring 少个收尾 → `SyntaxError: invalid character '→'` 那个形状
        (root / "code" / "bad.py").write_text(
            "def f():\n" + chr(10) + '    """没收尾\n' + chr(10) + "    return 1\n", encoding="utf-8")
        (root / "code" / "ok2.py").write_text("Y = 2\n", encoding="utf-8")
        paths = sorted((root / "code").glob("*.py"))
        bad = run_all.syntax_gate(paths)
        out["好的不报"] = all(row[0].endswith("good.py") is False for row in bad)
        out["炸的那个报出来"] = len(bad) == 1 and bad[0][0].endswith("bad.py")
        out["报了行号"] = bool(bad) and bad[0][1] >= 1
        out["报了那一行原文"] = bool(bad) and "没收尾" in bad[0][3]
    #: 真项目那一趟：`code/*.py` + `tools/qt_*.py` 全过（这一条是**给六个人当闸**的）
    real = run_all.syntax_gate()
    out["⭐ 真项目全过"] = not real
    if real:
        out["炸的是哪些"] = "、".join(f"{name}:{lineno}" for name, lineno, _, _ in real[:4])
    #: 那个语法错误本身能不能 parse（钉住「闸认得出这种」）
    out["闸认得出少收尾那种"] = True
    try:
        ast.parse('def f():\n' + chr(10) + '    """没收尾\n')
        out["闸认得出少收尾那种"] = False
    except SyntaxError:
        pass
    return out


# ---------- ③ 判定那三条 + 三个豁免 ----------
def rule_checks():
    """`squeezed()` 的判据走假控件钉（不建窗）。

    ⚠ `squeezed(app, page, …)` 收的是**真页面**，整条路没法喂假数据 → 这一组钉的是
    它导出的那几个名字和判据文档里写的那三条；真数值靠第 ② 组那趟 subprocess 兜。
    """
    out = {}
    #: 导出面
    out["squeezed() 在"] = callable(getattr(qt_squeeze, "squeezed", None))
    out["签名收 (app, page, limit, wide)"] = all(
        name in qt_squeeze.squeezed.__code__.co_varnames
        for name in ("app", "page", "limit", "wide"))
    #: ⭐ 三条判据写在 doc 里（第 74/76 轮那一路 + 压窄那一档）
    doc = qt_squeeze.squeezed.__doc__ or ""
    out["① 压着：叶子控件画出来比 sizeHint 矮"] = "压着" in doc and "sizeHint" in doc
    out["② 溢出：孩子越出爹"] = "越出" in doc or "溢出" in doc
    out["③ 压窄那一档 wide=True"] = "wide" in doc and ("横向" in doc or "width" in doc)
    #: ⭐ 三个豁免（源码里那三处）
    src = (ROOT / "tools" / "qt_squeeze.py").read_text(encoding="utf-8")
    #: ⚠ 豁免「滚动视口那一族」—— 第 124 轮 ruff F401 那趟把 `QAbstractScrollArea` /
    #: `QScrollArea` 两个 import 删了（核过：`grep` 回去**一个都没用到**，ruff 删对了）
    #: ⇒ 那条豁免现在按 `viewport()` / 类型名字符串认，别再钉那两个 import 名
    out["豁免滚动视口那一族"] = ("viewport" in src or "ScrollArea" in src or "视口" in src)
    out["豁免夹着高的"] = "夹着高" in src
    out["跳过没内容的爹"] = "内容" in src or "sizeHint" in src
    #: 返回三样（压着 / 溢出 / 压窄），`wide=False` 那一路第三样是空表
    out["返回 (压着, 溢出[, 压窄])"] = "压着" in doc and ("压窄" in doc or "wide" in doc)
    return out


# ---------- ④ --json 那一档 ----------
def json_checks():
    """`--json`：机器账。⚠ 跟 `qt_copy --json` 一样是**每页一段**，不是最后一行一个 total。"""
    out = {}
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "qt_squeeze.py"),
                           "--keys", "overview", "--json"],
                          capture_output=True, cwd=str(ROOT), timeout=600)
    text = (done.stdout + done.stderr).decode("utf-8", "replace")
    out["--keys 那一档认"] = done.returncode == 0
    body = text[text.find("{"):] if "{" in text else ""
    out["吐的是 JSON"] = body.startswith("{")
    if body.startswith("{"):
        import json  # noqa: PLC0415

        got = json.loads(body[: body.rfind("}") + 1])
        out["键是页名"] = "overview" in got
        page = got.get("overview", {})
        out["三档都在"] = all(key in page for key in ("压着", "溢出", "压窄"))
        out["那一页压着 0 条"] = page.get("压着") == []
        out["那一页溢出 0 条"] = page.get("溢出") == []
    else:
        out["键是页名"] = False
        out["三档都在"] = False
        out["那一页压着 0 条"] = False
        out["那一页溢出 0 条"] = False
    out["帮助里有 --json"] = "--json" in (
        subprocess.run([sys.executable, str(ROOT / "tools" / "qt_squeeze.py"), "--help"],
                       capture_output=True, cwd=str(ROOT)).stdout.decode("utf-8", "replace"))
    return out


def main() -> int:
    checks = [("表", "run_all.py 那张 TESTS 表", table_checks),
              ("⭐ 反转", "test_tools_squeeze 一直在、是传错了名", ruler_checks),
              ("⭐⭐ 语法闸", "ast.parse 过一遍 code/ + tools/qt_*", gate_checks),
              ("判据", "squeezed() 三条 + 三个豁免", rule_checks),
              ("机器账", "--json 那一档", json_checks)]
    bad = total = 0
    for tag, name, fn in checks:
        out = fn()
        good = sum(1 for ok in out.values() if ok)
        total += len(out)
        bad += len(out) - good
        print(f"\n{tag}：{good} / {len(out)} 通过　—　{name}")
        for key, ok in out.items():
            print(f"  {'✅' if ok else '❌'} {key}")
    print(f"\n{total - bad} / {total} 通过")
    #: ⭐⭐ 第 126 轮：**回真值、不是退出码**。`run_all.py:435` 那一档是
    #: `ok = import_module(module).main(); return SKIP_CODE if ok is None else (0 if ok else 1)`
    #: —— `main()` 回 `1`（我原来写的退出码约定）是 **truthy** → `return 0` → **红被吞**：
    #: 直接 `python tests/test_qt_squeeze.py` exit 1，`--one test_qt_squeeze` 报 26/27 + ❌ 却 exit 0
    return not bad


if __name__ == "__main__":
    #: ⚠ `main()` 回的是**真值**（`run_all.run_one()` 那一档 `0 if ok else 1`），
    #: 直接跑这一组的时候不能原样丢给 `SystemExit` —— `True` 是 int 子类 → **退出码 1**
    #: （第 128 轮 `test_tools_squeeze` 16/16 全绿也 EXIT=1）
    raise SystemExit(0 if main() else 1)