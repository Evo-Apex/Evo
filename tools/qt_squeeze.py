#!/usr/bin/env python
"""每一页扫一遍「被压着」的控件：`height() < sizeHint().height()` 的那些。

第 58 轮记过一句「控件数对不上的审计看不见画出来的毛病」，第 94/100 轮各踩一次：
`QGridLayout` 行高按 `sizeHint()` 算、`QPushButton::sizeHint()` 不看自己的版面、
`setFixedSize()` 夹住居中的字、`QLabel` 带 `setWordWrap` 又画过列宽 ——
**几何上都建出来了、信号都接上了、accessibleName 也有**，就是画出来互相压着。
`tools/qt_audit.py` 数控件、`tools/qt_complete.py` 数按钮、`tools/qt_shots.py` 出图，
没有一个是「拿每一个控件的实际高度和它自己要的高度比」。

这里就是那一个。九页 + 两个播放器页各 show 一遍，逐控件比：

    压着   height() < sizeHint().height() - 2      （画出来比自己要的矮）
    溢出   子控件的 rect 越出父控件            （第 61 轮那个「没版面的孩子盖在爹身上」）

两条都是**量的**，不是猜的：`QT_QPA_PLATFORM=offscreen` 下几何是真的（第 96 轮），
只是 CJK 画成豆腐块 —— 所以这个工具只看数字，不看图。

    python tools/qt_squeeze.py --db <db> [--keys matches stats] [--limit 40] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import code_path  # noqa: F401  把 code/ 和 tools/ 塞进 sys.path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.stdout.reconfigure(encoding="utf-8")

TOL = 2  # sizeHint 差 2 px 以内算「一样」，不算压着
SKIP_NAMES = ("qt_scrollarea_viewport", "qt_scrollarea_hcontainer", "qt_scrollarea_vcontainer")


def squeezed(app, page, limit=40, wide=False):
    """这一页里被压着的和溢出的一律列出来。返回 (压着, 溢出[, 压窄])。

    `wide=True` 多量一条**横向**的（第 74/76 类那一路）：`width() < sizeHint().width()`
    而它自己又不折行 —— 那就是字画到隔壁列底下去。
    """
    from PySide6.QtWidgets import QLabel, QWidget

    page.resize(1440, 900)
    page.show()
    for _ in range(120):
        app.processEvents()
    kids = [w for w in page.findChildren(QWidget) if w.isWindow() is False]
    bad, over, narrow = [], [], []
    for w in kids:
        name = w.objectName() or ""
        if name in SKIP_NAMES or not w.isVisible():
            continue
        # ⚠ 会换行的标签得按 `heightForWidth(现在的宽)` 比，不能按 `sizeHint()`：
        # `QLabel::sizeHint()` 走的是 `QLabelLayout::sizeHint()`，它按**当前宽度**折行，
        # 而那个宽度是上一轮版面的（窄的时候 414、宽起来只要 90）—— 拿它比，
        # 反馈页 10 条全是「压着 324 px」，其实一条都不压。
        if w.hasHeightForWidth():
            hint = w.heightForWidth(max(1, w.width()))
        else:
            hint = w.sizeHint().height()
        got = w.height()
        # ① 压着：叶子控件（没版面的）画出来比 sizeHint 矮
        # ⚠ 自己夹着高的不算毛病：反馈页 `.fb-clamp { -webkit-line-clamp: 5 }` 那一档
        # 就是「拿 maximumHeight 切掉五行以外」，模板也是这么切的
        clamped = 0 < w.maximumHeight() < w.sizeHint().height()
        if not clamped and w.layout() is None and hint > TOL and 0 < got < hint - TOL:
            bad.append((hint - got, name or type(w).__name__, got, hint, w.text()[:18]
                        if isinstance(w, QLabel) else ""))
        # ② 溢出：孩子越出爹（爹得有内容、孩子不能是滚动视口那一族）
        box = w.rect()
        for kid in w.findChildren(QWidget):
            if kid.parent() is not w or not kid.isVisible() or kid.isWindow():
                continue
            if (kid.objectName() or "").startswith("qt_scrollarea"):
                continue
            r = kid.geometry()
            if r.width() <= 0 or r.height() <= 0:
                continue
            out = max(0, r.right() - (box.width() - 1)) + max(0, r.bottom() - (box.height() - 1))
            if out > 8:
                over.append((out, f"{name or type(w).__name__} ⊃ {kid.objectName() or type(kid).__name__}",
                             (r.width(), r.height()), (box.width(), box.height()), kid.text()[:18]
                             if isinstance(kid, QLabel) else ""))
                break
        # ③ 压窄（只有 wide=True 量）：**有字的 QLabel**、折不行、又比 sizeHint 窄
        #    → 字画到隔壁列底下去。
        # ⚠ 只量 QLabel：第一版连标准控件一起量，九页扫出来 21 条假阳性 ——
        #   `qt_spinbox_lineedit 50/123`（QSpinBox 里那个 lineedit，本来就按内容宽）、
        #   `evoRefresh 34/54`、`evoSearch 132/145`（按钮和输入框自己按 sizeHint 摆）、
        #   两条没字的 QLabel（18/30、24/34，空的当然比 sizeHint 窄）。
        # ⚠ 队名那一档要**先画省略号**再扫：`.es-ell { text-overflow: ellipsis }` 是 CSS 的，
        #   QLabel 没有那个属性、只 clip → 电竞页 8 条「压窄 29..55 px」全是
        #   `StreamerCard` 的队名（第 100 轮给 `_elide()` 补上了）。
        if wide and isinstance(w, QLabel) and w.text() and not w.hasHeightForWidth():
            want_w = w.sizeHint().width()
            got_w = w.width()
            if 0 < got_w < want_w - 2 and want_w > 24:
                narrow.append((want_w - got_w, name or type(w).__name__, got_w, want_w,
                               w.text()[:18] if isinstance(w, QLabel) else ""))
    bad.sort(reverse=True)
    over.sort(reverse=True)
    narrow.sort(reverse=True)
    if wide:
        return bad[:limit], over[:limit], narrow[:limit]
    return bad[:limit], over[:limit]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="")
    ap.add_argument("--keys", nargs="*", default=None)
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--watch", action="store_true", help="连两个播放器页一起扫")
    ap.add_argument("--width", action="store_true", help="多量一条横向的（压窄）")
    args = ap.parse_args(argv)

    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    import nav
    import qt_app

    app, win = qt_app.build(["--db", args.db] if args.db else [])
    # ⚠ 窗口得 show：`isVisible()` 在没 show 的窗口里**全是 False**，
    # 不 show 就「564 个控件、0 个看得见」，一条都量不出来
    win.resize(1440, 900)
    win.show()
    for _ in range(80):
        app.processEvents()
    keys = args.keys or [one[0] for one in nav.NAV]
    if args.watch:
        keys = list(keys) + ["recordings_watch.page", "esports_watch.page"]
    out = {}
    for key in keys:
        try:
            win.show_page(key)
        except Exception as exc:  # noqa: BLE001
            out[key] = {"错": str(exc)[:80]}
            continue
        for _ in range(60):
            app.processEvents()
        page = win._pages.get(key) if hasattr(win, "_pages") else None
        if page is None:
            for w in win.findChildren(QWidget):
                if getattr(w, "_page_key", "") == key:
                    page = w
                    break
        if page is None:
            out[key] = {"错": "找不到那一页"}
            continue
        got = squeezed(app, page, args.limit, args.width)
        bad, over, narrow = (got + ([], []))[:3] if len(got) == 3 else (got[0], got[1], [])
        n_all = len(page.findChildren(QWidget))
        n_seen = len([w for w in page.findChildren(QWidget) if w.isVisible()])
        print(f"    （{n_all} 个控件、{n_seen} 个看得见）")
        out[key] = {"压着": bad, "溢出": over, "压窄": narrow}
        print(f"\n=== {key}：压着 {len(bad)} 条、溢出 {len(over)} 条"
              + (f"、压窄 {len(narrow)} 条" if args.width else ""))
        for row in bad[: args.limit]:
            print(f"  ⬇ {row[0]:>3} px  {row[1]:<26} {row[2]} / {row[3]}  {row[4]}")
        for row in over[: min(12, args.limit)]:
            print(f"  ⊃ {row[0]:>5} px²  {row[1]}  {row[2]} in {row[3]}  {row[4]}")
        for row in narrow[: min(12, args.limit)]:
            print(f"  ⬅ {row[0]:>3} px  {row[1]:<26} {row[2]} / {row[3]}  {row[4]}")
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
