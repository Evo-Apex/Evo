# -*- coding: utf-8 -*-
"""第 118 轮探针：SHELLS 重记账用。

三件事：
1. 每个模板：按表里那几条模块量一遍、按「全部 qt_*.py」量一遍 —— 后者少、前者多 = 条目收窄错了
2. 每一条缺的片，谁家有（挨个 `code/*.py` 找）
3. 两条分隔符表差在哪

跑法：`python tools/_probe118.py > /tmp/p.txt 2>&1`
"""
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qt_copy as C  # noqa: E402

TEMPLATES = sorted(C.TEMPLATES.rglob("*.html"))
MIN = 6


def all_files():
    return sorted(C.CODE.glob("*.py"))


def who_has(piece, flat_piece):
    """哪些文件里有这一片（逐字相等，抹空白之后）。"""
    out = []
    for path in all_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if piece in node.value or flat_piece in C.flat(node.value):
                    out.append(path.name)
                    break
    return out


print("=" * 78)
print("① 条目 vs 全部 qt_*.py（条目多出来 = 收窄错了）")
print("=" * 78)
cache = {}


def measure(path, modules):
    """严口径量一遍（`loose=False` —— `--shells-only` 那一支是**逐字相等**）。

    ⚠ 第 118 轮：`main()` 里 `haystack(modules, all_code=loose, loose=loose)` 传的是同一个
    `not --shells-only`，所以严口径 = `haystack(modules, all_code=False, loose=False)`。
    探针第一版把 `loose=True` 也传进去了（宽口径的包含式混进来），83 条量成 39 条。
    """
    key = tuple(modules) if modules else None
    if key not in cache:
        cache[key] = C.haystack(list(modules) if modules else None, False, False)
    words, blob = cache[key]
    _p, missing, ranked = C.one(path, words, blob, MIN, 0, False)
    return missing, ranked


allqt = [p.name[:-3] for p in sorted(C.CODE.glob("qt_*.py"))]
rows = []
for path in TEMPLATES:
    entry = C.shells_for(path.name)
    miss_entry, ranked_entry = measure(path, entry)
    miss_all, ranked_all = measure(path, allqt)
    rows.append((path.name, entry, len(miss_entry), len(miss_all), ranked_entry, ranked_all))
    flag = "  ⚠ 收窄" if len(miss_entry) > len(miss_all) else ""
    print(f"{path.name:<28} 条目 {len(miss_entry):>3}　全部 {len(miss_all):>3}{flag}")

print()
print("=" * 78)
print("② 每一条缺的片谁家有（只列条目比全部多的那些模板）")
print("=" * 78)
for name, entry, n_entry, n_all, ranked_entry, ranked_all in rows:
    if n_entry <= n_all:
        continue
    print(f"\n--- {name}　条目={'、'.join(entry) or 'None'}　缺 {n_entry} > 全部 {n_all}")
    for piece, line_no in ranked_entry:
        only_all = piece in {p for p, _ in ranked_all}
        owners = who_has(piece, C.flat(piece))
        print(f"    :{line_no:<4} {piece!r}　{'全部里也没有' if not only_all else '全部里也没有(全)'}　"
              f"家有: {'、'.join(o[:22] for o in owners[:6]) or '没人'}")

print()
print("=" * 78)
print("③ 两张分隔符表")
print("=" * 78)
print("SPLIT     ", repr(C.SPLIT.pattern))
import re  # noqa: E402
src = (C.CODE / "qt_copy.py")
shell_split = re.compile(r"[，。；：、！？\s「」（）《》…—·]+")
a = {c for c in C.SPLIT.pattern[2:-2]}
b = {c for c in shell_split.pattern[2:-2]}
print("模板有、壳没有:", "".join(sorted(a - b)))
print("壳有、模板没有:", "".join(sorted(b - a)))
print()
print("=" * 78)
print("④ 严口径逐条清单")
print("=" * 78)
for path in TEMPLATES:
    entry = C.shells_for(path.name)
    miss_entry, ranked_entry = measure(path, entry)
    if not miss_entry:
        continue
    print(f"\n--- {path.name}　对 {'、'.join(entry) or '全部 qt_*.py'}")
    for piece, line_no in ranked_entry:
        owners = who_has(piece, C.flat(piece))
        print(f"    :{line_no:<4} {piece}　→ {'、'.join(o[:-3] for o in owners[:5]) or '没人'}")