# -*- coding: utf-8 -*-
"""第 119 轮探针：给 23 个没条目的模板挑 SHELLS 条目（贪心集合覆盖）。

做法：
1. 每个 `code/qt_*.py` 的字串词集合各扫一遍、缓存起来（45 次 AST）
2. 每个没条目的模板，把它 `--min 6` 切出来的片全收好
3. 贪心：每一轮挑「能补上最多没覆盖片」的那个模块，直到一条不缺
   —— 这 23 个模板现在按「全部 `qt_*.py`」量都是 0 条，所以贪心收完必然是 0，
   **反收窄不变量自动成立**（条目 ≤ 全部）
4. 再逐模板量一遍最终条目，和「全部」那条对一遍

跑法：`python tools/_probe119.py > /tmp/q.txt 2>&1`
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tools"))
import qt_copy as C  # noqa: E402

MIN = 6
QT = sorted(p.stem for p in (ROOT / "code").glob("qt_*.py"))
TEMPLATES = sorted((ROOT / "panel" / "templates").rglob("*.html"))

_per = {}


def words_of(module):
    if module not in _per:
        _per[module] = C.shell_words([module], all_code=False)
    return _per[module]


def measure(path, modules):
    """`(缺的片, 片总数)`。`modules=None` = 全部 `qt_*.py`（现在这 23 个模板走的那条）。"""
    if modules is None:
        words = set().union(*(words_of(m) for m in QT))
    else:
        words = set().union(*(words_of(m) for m in modules)) if modules else set()
    blob = C.flat("\n".join(sorted(words)))
    #: ⚠ `one()` 返回 `(path, missing, ranked)` —— 第一个是路径不是片表
    _p, missing, _ranked = C.one(path, words, blob, MIN, 0, False)
    return missing


def all_pieces(path):
    """这一模板 `--min 6` 切出来的**所有**片（拿空词集合量，每一片都算缺）。"""
    return list(measure(path, []))


no_key = [p for p in TEMPLATES if C.shells_for(p.name) is None]
print(f"没条目的模板 {len(no_key)} 个、`code/qt_*.py` {len(QT)} 个\n")

picks = {}
for path in no_key:
    #: ⚠ `measure(path, [])` = 词集合是空的 → **每一片都算缺**，这就是「这一模板有哪些片」。
    #: 第一版拿 `measure(path, QT)` 当片表，那 23 个模板按全部量都是 0 条缺 → 空表 → 贪心一轮没跑
    universe = set().union(*(words_of(m) for m in QT))
    pieces = list(measure(path, []))
    total = len(pieces)
    chosen = []
    left = set(pieces)
    while left:
        best, best_gain = None, 0
        for m in QT:
            gain = len(left & words_of(m))
            if gain > best_gain:
                best, best_gain = m, gain
        if best is None or best_gain == 0:
            break
        chosen.append(best)
        left -= words_of(best)
    miss = measure(path, chosen or ["qt_overview"])
    # 覆盖不到的片 = 按全部量也缺的那些（这 23 个模板现在都是 0）
    dead = [piece for piece in pieces if piece not in universe]
    picks[path.name] = (chosen, len(miss), total, len(dead))
    print(f"{path.name:<28} 片 {total:>3}　挑 {len(chosen)} 个模块　还缺 {len(miss)}　"
          f"覆盖不到的片 {len(dead)}")
    print(f"    → {', '.join(chosen)}")
    for piece in sorted(dead)[:6]:
        print(f"      没人有：{piece}")

print("\n" + "=" * 78)
print("最终条目 vs 全部 qt_*.py（反收窄）")
print("=" * 78)
for path in no_key:
    chosen, miss, total, dead = picks[path.name]
    all_miss = len(measure(path, None))
    flag = "  ⚠ 收窄" if miss > all_miss else ""
    note = "（无片，不用记）" if total == 0 else ""
    print(f"{path.name:<28} 片 {total:>3}　条目 {miss:>3}　全部 {all_miss:>3}{flag} {note}")

print("\n" + "=" * 78)
print("SHELLS 里要写的样子")
print("=" * 78)
for name, (chosen, miss, total, dead) in sorted(picks.items()):
    stem = name[:-5] if name.endswith(".html") else name
    print(f'    "{stem}": [{", ".join(repr(m) for m in chosen)}],')