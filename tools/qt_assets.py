#!/usr/bin/env python
"""素材对不上账的那七条：引用了没有、有图没引用、别名指向不存在的键。

第 81 轮维护者那句「还有关于一些页面，布局错误，**引用素材错误，没有调用正确的素材**」，
布局那一半是 `tools/qt_squeeze.py`（压着/溢出/压窄），素材这一半以前是**手量的**
（第 100 轮那一轮量过：传奇 28/28、段位 7 webp、导航 9、静态字面量 10 条）。
这个工具就是把手量的那七条写成脚本，一条一个函数，跑一遍全报出来。

    python tools/qt_assets.py            # 人看的
    python tools/qt_assets.py --json     # 给 CI / 别的脚本

七条：

1. `code/*.py` 里 `url_for("static", filename="…")` 那些字面量 → `panel/static/<名>` 在不在
2. `panel/templates/*.html` 里 `url_for('static', filename=…)` → 同上（模板那一头）
3. `config/legends.json` 的 28 个名字 ↔ `LEGEND_ICONS` ↔ `panel/static/legends/*.svg`
   ↔ `assets/legends/*.svg` ↔ `LICENSE.txt`（第 81 轮那张表）
4. `LEGEND_ALIASES` 每个别名指的目标在不在 `LEGEND_ICONS` 里 —— **「没有调用正确的素材」
   核心那一条**：别名表写了 `血猎犬 → bloodhound`，而 SVG 叫 `bloodHound.svg` 的话，
   图是有的、键对不上，那一格就画成默认的字母块
5. `nav.NAV` 九项 ↔ `nav.ICONS` 九个键（第 95 轮 `legend_pixmap` 那个形状）
6. `qt_watch.ICON_GLYPHS` ↔ 代码里 `IconBtn("名字", …)` 用到的那些（第 99 轮：
   表里少一项 `text` → 弹幕开关是一个 31×23 的**空按钮**，`qt_complete` 四条都看不见）
7. `icons.RANK_FILES` ↔ `panel/static/ranks/<段>.webp`（菜鸟按设计没有图，用 `rookie` 字母块）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import code_path  # noqa: F401  把 code/ 和 tools/ 塞进 sys.path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.stdout.reconfigure(encoding="utf-8")

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "panel" / "static"


def _static_refs(text):
    """`url_for("static", filename="…")` 里的文件名。两种引号、两种写法都认。

    ⚠ 两类不算文件、跳过：带 `{` 的是运行时拼的（`filename="{name}"`、
    `f"legends/{key}.svg"`），以 `/` 结尾的是**目录**（模板里 `url_for('static',
    filename='legends/')` 那种 `urljoin` 用法）。第一版没跳，报了 4 条假的。
    """
    got = set()
    for m in re.finditer(r"""filename\s*=\s*["']([^"']+)["']""", text):
        got.add(m.group(1))
    for m in re.finditer(r"""url_for\(\s*["']static["']\s*,\s*["']([^"']+)["']\s*\)""", text):
        got.add(m.group(1))
    return {n for n in got if "{" not in n and not n.endswith("/")}


def ref_checks():
    """① 代码里 ② 模板里：`filename=` 那些字面量，`panel/static/` 下在不在。"""
    out = {}
    for label, files in (("code", sorted((REPO / "code").glob("*.py"))),
                         ("templates", sorted((REPO / "panel" / "templates").rglob("*.html")))):
        names = set()
        for path in files:
            names |= _static_refs(path.read_text(encoding="utf-8", errors="replace"))
        missing = sorted(n for n in names if not (STATIC / n).is_file())
        out[label] = {"引用": sorted(names), "缺": missing}
        print(f"{'①' if label == 'code' else '②'} {label}：{len(names)} 个 filename 字面量、"
              f"缺 {len(missing)} 个" + (f"：{missing}" if missing else ""))
    return out


def legend_checks():
    """③ 传奇 28 份素材对账 + ④ 别名表指向。

    ⚠ 名单以 `panel/static/legends/LICENSE.txt` 那张表为准（`Alter_Icon.svg  变幻  …`），
    不是 `config/legends.json` —— 那个是**识别配置**（`_说明`、`face_box`、`min_similarity`），
    里面根本没有传奇名单（第一版按 `cfg["legends"]` 读，`.get` 打在 str 上炸了）。
    """
    import panel_common as PC

    license_text = (STATIC / "legends" / "LICENSE.txt").read_text(encoding="utf-8", errors="replace")
    rows = re.findall(r"^([A-Za-z_]+_Icon\.svg)\s+(\S+)\s+(\S+)\s+(\S.*)$", license_text, re.M)
    icons = PC.LEGEND_ICONS
    folder = STATIC / "legends"
    assets = REPO / "assets" / "legends"
    stems = {p.stem for p in folder.glob("*.svg")}
    # ⚠ **两个目录两套名字**：`panel/static/legends/` 是发布用的短名（`gibraltar.svg`），
    # `assets/legends/` 是 wiki 原名（`Gibraltar_Mobile_Icon.svg`，和 LICENSE 表逐字一致）。
    # 第一版拿短名去 assets 里找，28 个报「缺 25」——全是它自己的
    no_path, wrong_path, no_svg, no_asset = [], [], [], []
    for wiki, zh, who, lic in rows:
        # ⚠ 先剥 `_Mobile_Icon.svg` 再剥 `_Icon.svg`：反过来 `Gibraltar_Mobile_Icon.svg`
        # 剥完是 `Gibraltar_Mobile`，第二个 replace 找不到东西 → 三个「指错文件」全是假的
        stem = wiki.replace("_Mobile_Icon.svg", "").replace("_Icon.svg", "").lower()
        want = f"legends/{stem}.svg"
        got = icons.get(zh)
        if not got:
            no_path.append(zh)
            continue
        if str(got) != want:
            wrong_path.append((zh, got, want))
        elif not (folder / Path(got).name).is_file():
            no_svg.append(zh)
        elif not (assets / wiki).is_file():
            no_asset.append((zh, wiki))
    extra = sorted(set(icons) - {zh for _, zh, _, _ in rows})
    # ⚠ `stems` 是**不带后缀**的（`p.stem`），拿它减 `alter.svg` 一个都减不掉
    only_folder = sorted(stems - {Path(str(v)).stem for v in icons.values()})
    print(f"③ 传奇：LICENSE 表 {len(rows)} 个、LEGEND_ICONS {len(icons)} 个、"
          f"static {len(stems)} 个 svg、assets {len(list(assets.glob('*.svg')))} 个；"
          f"表里没图 {len(no_path)}、指错文件 {len(wrong_path)}、static 缺 {len(no_svg)}、"
          f"assets 缺 {len(no_asset)}、表里多出来的 {len(extra)}、"
          f"目录里没被表引用的 {only_folder}")
    for title, got in (("表里没图", no_path), ("指错文件", wrong_path), ("static 缺", no_svg),
                       ("assets 缺", no_asset), ("表里多出来的", extra)):
        if got:
            print(f"     {title}：{got}")

    # ④ 别名表：`血猎犬 → bloodhound` 那个 bloodhound 得真有一份 svg
    bad = []
    for alias, key in (PC.LEGEND_ALIASES or {}).items():
        target = str(key).split("/")[-1].replace(".svg", "").lower()
        if target not in stems:
            bad.append((alias, key))
    print(f"④ 别名表 {len(PC.LEGEND_ALIASES or {})} 条、指不到的 {len(bad)}"
          + (f"：{bad}" if bad else ""))
    return {"表": len(rows), "缺路径": no_path, "指错": wrong_path, "static 缺": no_svg,
            "assets 缺": no_asset, "多出来": extra, "目录多出来": only_folder, "别名指不到": bad}


def nav_checks():
    """⑤ 导航九项 ↔ 九个图标键。"""
    import nav

    keys = [one[0] for one in nav.NAV]
    glyphs = getattr(nav, "ICONS", {})
    missing = [k for k in keys if k not in glyphs]
    extra = sorted(set(glyphs) - set(keys))
    print(f"⑤ 导航：NAV {len(keys)} 项、ICONS {len(glyphs)} 个、"
          f"没图标的 {missing}、多出来的 {extra}")
    return {"NAV": keys, "没图标": missing, "多出来": extra}


def glyph_checks():
    """⑥ `IconBtn("名字", …)` 用到的 ↔ `ICON_GLYPHS` 表里有。"""
    import qt_watch as W

    used = set()
    for path in sorted((REPO / "code").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"""Icon(?:Btn|Icon)?\(\s*["']([a-z_]+)["']""", text):
            used.add(m.group(1))
        for m in re.finditer(r"""\.set_icon\(\s*["']([a-z_]+)["']""", text):
            used.add(m.group(1))
    table = W.ICON_GLYPHS
    missing = sorted(n for n in used if n not in table)
    empty = sorted(k for k, v in table.items() if not str(v))
    print(f"⑥ 图标字表 {len(table)} 个、代码里用到 {len(used)} 个、"
          f"表里没有的 {missing}、值是空串的 {empty}")
    return {"表": sorted(table), "用到": sorted(used), "表里没有": missing, "空串": empty}


def rank_checks():
    """⑦ 段位图。"""
    import icons as IC

    # ⚠ 又是两套名字：`icons.RANK_FILES` 是 **wiki 原名**（`Ranked_Tier1_Bronze.png`，
    # 从 `assets/ranks/` 读），目录里躺着的是 `icons.make_rank_badges()` 生成的
    # **短名 .webp**（`bronze.webp`）。第一版拿原名去 static/ranks 找，七个全报缺

    rows = {}
    for tier, name in (IC.RANK_FILES or {}).items():
        rows[str(tier)] = str(name)
    folder = STATIC / "ranks"
    src = REPO / "assets" / "ranks"
    missing = sorted(t for t in rows if not (folder / f"{t}.webp").is_file())
    no_src = sorted(t for t, n in rows.items() if not (src / n).is_file())
    plates = (folder / "ranks.json").is_file()
    print(f"⑦ 段位：{len(rows)} 档（{', '.join(sorted(rows))}）、"
          f"static 缺 webp {len(missing)}{missing}、assets 缺原图 {len(no_src)}{no_src}、"
          f"ranks.json {'有' if plates else '没有'}")
    return {"档": rows, "缺": missing, "assets 缺": no_src, "ranks_json": plates}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    out = {}
    out["静态字面量"] = ref_checks()
    out["传奇"] = legend_checks()
    out["导航"] = nav_checks()
    out["图标字表"] = glyph_checks()
    out["段位"] = rank_checks()
    bad = (len(out["静态字面量"]["code"]["缺"]) + len(out["静态字面量"]["templates"]["缺"])
           + len(out["传奇"]["缺路径"]) + len(out["传奇"]["指错"]) + len(out["传奇"]["static 缺"])
           + len(out["传奇"]["assets 缺"]) + len(out["传奇"]["多出来"]) + len(out["传奇"]["目录多出来"])
           + len(out["传奇"]["别名指不到"]) + len(out["导航"]["没图标"])
           + len(out["图标字表"]["表里没有"]) + len(out["图标字表"]["空串"])
           + len(out["段位"]["缺"]) + len(out["段位"]["assets 缺"])
           + (0 if out["段位"]["ranks_json"] else 1))
    print(f"\n===== 七条加起来对不上账的 {bad} 条")
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())