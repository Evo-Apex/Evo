"""第十四把尺子 `tools/qt_aria.py` 自己的测试——第 204 轮。

四块：指纹（4）、合成树三档 + 幽灵（8）、真树回归（4）、边界（2）。
跟 `tests/test_qt_titles.py` 一个模子。"""

from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile

_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "tools"))
sys.path.insert(0, str(_ROOT / "tests"))

from fake_game import _TEMP  # noqa: E402  它设临时目录和平台
from qt_aria import KNOWN_OK, audit, fingerprint, scan_templates  # noqa: E402


# ---------- 指纹 ----------

def fingerprint_checks(out):
    out["jinja 替 X"] = fingerprint("{{ e.name }}：事件前录几秒") == "X：事件前录几秒"[:8]
    out["strip + 前 8 字"] = fingerprint("  关注了、不开直播的选手  ") == "关注了、不开直播"
    out["短于 8 字整串"] = fingerprint("录像视图") == "录像视图"
    out["多条 jinja"] = fingerprint("{{ a }}·{{ b }}·{{ c }}")[:8] == "X·X·X"[:8]


# ---------- 合成树 ----------

def _tree(tpl_files, code_files, known=None):
    """临时目录一棵树：templates/*.html + code/*.py + 改过的 KNOWN_OK。"""
    root = pathlib.Path(tempfile.mkdtemp(prefix="qt-aria-", dir=_TEMP))
    (root / "tpl").mkdir()
    (root / "code").mkdir()
    for name, text in tpl_files.items():
        (root / "tpl" / name).write_text(text, encoding="utf-8")
    for name, text in code_files.items():
        (root / "code" / name).write_text(text, encoding="utf-8")
    saved = dict(KNOWN_OK)
    if known is not None:
        KNOWN_OK.clear()
        KNOWN_OK.update(known)
    return root, saved


def synth_checks(out):
    tpl = {
        "a.html": '<div aria-label="主导航">x</div>\n',          # 命中（语料里有）
        "b.html": '<div aria-label="同时看几路直播">x</div>\n',   # 登记
        "c.html": '<div aria-label="这地方壳里没有">x</div>\n',   # 嫌疑
        "d.html": '<div aria-label="动态 {{ x }} 的串">x</div>\n',  # 登记（动态族）
    }
    code = {"z.py": 'NAV = "主导航"\n'}
    known = {
        "同时看几路直播": "watch 布局组",
        "动态 X 的串": "f-string 拼的",
        "幽灵指纹": "模板里没人引用了",
    }
    root, saved = _tree(tpl, code, known)
    try:
        hits, knowns, suspects, stale = audit(root / "tpl", root / "code")
        out["合成：命中"] = len(hits) == 1 and hits[0][0] == "a.html"
        out["合成：登记"] = len(knowns) == 2  # b + d
        out["合成：嫌疑"] = len(suspects) == 1 and suspects[0][0] == "c.html"
        out["合成：幽灵"] = stale == ["幽灵指纹"]
    finally:
        KNOWN_OK.clear()
        KNOWN_OK.update(saved)
        shutil.rmtree(root, ignore_errors=True)


# ---------- 真树 ----------

def real_checks(out):
    hits, knowns, suspects, stale = audit(_ROOT / "panel" / "templates", _ROOT / "code")
    out["真树：总量 ≥180"] = len(hits) + len(knowns) + len(suspects) >= 180
    out["真树：0 嫌疑"] = not suspects
    out["真树：0 幽灵"] = not stale
    #: ⚠ 第 506 轮：50 → **40**。壳把 12 条登记实现了（关注列表区/侧栏小程序卡/
    #: 准星预览/校准提示区 ×2/反馈搜索/搬数据进度/收支明细/校准画布/百分位/事件列表头/
    #: 训练赛列表——corpus 命中走 hits 不再进 knowns），KNOWN_OK 同步清账 38 条。
    #: 阈值跟着降到 40：还是「壳没全实现完时登记有一把」那个语义，钉住别无声缩水。
    out["真树：登记 ≥40"] = len(knowns) >= 40


# ---------- 边界 ----------

def edge_checks(out):
    tpl = {"e.html": '<div aria-label="x y">短</div><div aria-label="">空</div>\n'}
    code = {"z.py": "X = 1\n"}
    root, saved = _tree(tpl, code, {})
    try:
        rows = scan_templates(root / "tpl")
        out["边界：空串不进（正则 {2,100}）"] = len(rows) == 1 and rows[0][2] == "x y"
        out["边界：空指纹不进档"] = fingerprint("") == ""
    finally:
        KNOWN_OK.clear()
        KNOWN_OK.update(saved)
        shutil.rmtree(root, ignore_errors=True)


def main():
    checks = {}
    fingerprint_checks(checks)
    synth_checks(checks)
    real_checks(checks)
    edge_checks(checks)
    ok = True
    for name, passed in checks.items():
        print(("  ✅ " if passed else "  ❌ ") + name)
        ok = ok and bool(passed)
    print(f"{sum(checks.values())} / {len(checks)} 通过" + (" ✅" if ok else " ❌"))
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
