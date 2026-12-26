"""第十三把尺子自己的测试：`tools/qt_titles.py`（第 202 轮）。

四组：
1. fingerprint —— jinja 占位换 X、头 8 字、短串原样
2. 合成目录 —— 命中 / 登记 / 嫌疑 / 过期四档分类各走一遍（tempfile 迷你树）
3. 真树回归 —— 90+ 条 title 全分类、零嫌疑、KNOWN_OK 无过期条目
4. 边界 —— 空模板目录、没 code 目录（全嫌疑不炸）
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import qt_titles as T  # noqa: E402

from fake_game import _TEMP  # noqa: E402  要在项目代码之前导入

FAILS = []


def check(name, ok, extra=""):
    if not ok:
        FAILS.append(name + (f"：{extra}" if extra else ""))
    return ok


def _tree(tpl_files, code_files):
    import shutil  # noqa: PLC0415

    root = _TEMP / "qt-titles-case"
    shutil.rmtree(root, ignore_errors=True)   # ⚠ 上一次用例的残留会混进来
    (root / "panel" / "templates").mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    for name, text in tpl_files.items():
        (root / "panel" / "templates" / name).write_text(text, encoding="utf-8")
    for name, text in code_files.items():
        (root / "code").mkdir(exist_ok=True)
        (root / "code" / name).write_text(text, encoding="utf-8")
    return root


# ---- 1. fingerprint ----
def fingerprint_checks():
    check("jinja 换 X 再切头 8 字",
          T.fingerprint("{{ a.full_label }}：你 {{ a.you }} · 平均") == "X：你 X · ",
          T.fingerprint("{{ a.full_label }}：你 {{ a.you }} · 平均"))
    check("短串原样（<8 字）", T.fingerprint("删除对局") == "删除对局")
    check("占位里的空格保留（X X 那种怪串）",
          T.fingerprint("{{ b.map }} {{ b.text }}") == "X X")
    check("首尾空格先剥", T.fingerprint("  删除对局  ") == "删除对局")


# ---- 2. 合成目录四档 ----
def classify_checks():
    tpl = {
        "a.html": '<span title="点击查看大图">图</span>',          # 命中：code 里有同款
        "b.html": '<span title="删除历史赛季">删</span>',           # 登记：KNOWN_OK 有
        "c.html": '<span title="谁都没接过的浮字">缺</span>',        # 嫌疑
        "d.html": '<span title="登记了但模板里没了">旧</span>',
    }
    code = {"x.py": 'TIP = "点击查看大图"\n'}
    root = _tree(tpl, code)
    known_backup = dict(T.KNOWN_OK)
    T.KNOWN_OK.clear()
    #: ⚠ 键是**指纹**（头 8 字）不是全文——「登记了但模板里没了」10 个字，
    #: 指纹只取「登记了但模板里没」
    T.KNOWN_OK.update({"删除历史赛季": "测试登记", "登记了但模板里没": "测试登记",
                       "幽灵指纹": "模板里根本没有这条——专门测过期"})
    try:
        hits, known, suspects, stale = T.audit(root / "panel" / "templates", root / "code")
        check("命中一条", len(hits) == 1 and hits[0][2] == "点击查看大图")
        #: ⚠ b.html 和 d.html 都登记着——是**两条**
        check("登记两条（b + d）", len(known) == 2
              #: ⚠ k[2] 是**全文**不是指纹——d 那条全文 10 个字（指纹才是 8 个）
              and {k[2] for k in known} == {"删除历史赛季", "登记了但模板里没了"})
        check("嫌疑一条", len(suspects) == 1 and suspects[0][0] == "c.html")
        #: ⚠ stale 要**模板里没人消费**的键才算过期——d.html 那个键被
        #: d.html 自己用掉，所以另摆一个幽灵键
        check("过期条目报出来", stale == ["幽灵指纹"], str(stale))
    finally:
        T.KNOWN_OK.clear()
        T.KNOWN_OK.update(known_backup)


# ---- 3. 真树回归 ----
def real_tree_checks():
    hits, known, suspects, stale = T.audit(
        ROOT / "panel" / "templates", ROOT / "code")
    total = len(hits) + len(known) + len(suspects)
    check("真树 85 条往上（模板还在长）", total >= 85, str(total))
    check("零嫌疑", not suspects, "、".join(s[0] + ":" + str(s[1]) for s in suspects))
    check("KNOWN_OK 没有过期条目", not stale, "、".join(stale))
    check("命中+登记 ≥ 85", len(hits) + len(known) >= 85)


# ---- 4. 边界 ----
def edge_checks():
    root = _tree({}, {})
    hits, known, suspects, stale = T.audit(root / "panel" / "templates", root / "code")
    check("空目录零嫌疑", not suspects and not hits)
    root2 = _tree({"e.html": '<span title="谁都没接过的浮字">缺</span>'}, {})
    hits2, _known2, suspects2, _stale2 = T.audit(
        root2 / "panel" / "templates", root2 / "code")
    check("没 code 目录：全嫌疑不炸", len(suspects2) == 1)


# ---- main ----
def main():
    fingerprint_checks()
    classify_checks()
    real_tree_checks()
    edge_checks()
    total = 4 + 4 + 4 + 2
    if FAILS:
        for line in FAILS:
            print(f"  ❌ {line}")
        print(f"{total - len(FAILS)} / {total} 通过")
        raise SystemExit(1)
    print(f"{total} / {total} 通过 ✅")
    raise SystemExit(0)


if __name__ == "__main__":
    main()