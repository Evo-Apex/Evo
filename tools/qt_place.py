# -*- coding: utf-8 -*-
"""九页扫「挂上去、没摆进去」的控件 + 空字的按下件（第 100 轮那三个缺陷的尺子）。

维护者三张截图里有两个是**几何全对、测试全绿、`qt_squeeze` 报 0**，坏在别的地方：

* 侧边栏「Evo 占用」永远是开窗口那一瞬的数 —— 两个 `QTimer` 建好、`timeout` 接上、
  **`.start()` 没调**（驱动那一层）
* 账户弹窗下面 440 像素全空 —— `qt_cloud.attach_cloud()` 只做
  `CloudCard(parent)` + `page._cloud = card`，**它不管摆**，调用点没 `addWidget`（树结构那一层）
* 数据页「排位 / 匹配分开看」只剩标题和两条空灰条 —— `StatsPage` 摆了**两块** KD（树结构那一层）

这一把量的是第二类里最常犯的那个：**控件挂在某个有布局的父控件上、整棵布局树里都没有它**。
它 `findChildren` 找得到、`size()` 是 Qt 默认的 640×480、抓图上要么看不见、
要么压在别人身上（`more_btn` 压在贡献者最后一名那一行上）。

**判据是「尺寸还是 Qt 给的那个默认值」**：
`640×480` = 建出来从没被摆过、也没有自己的 sizeHint 落上去（真缺陷那一族全是这个数）；
`100×30` = show 过以后 Qt 给未受管子控件的兜底尺寸（工具自己那组测试里就撞上了）。
再放掉一种：**代码自己定过高度的**（`setFixedHeight`，`minimumHeight() == maximumHeight()`）
—— 那是被管过的（`MateRow` 100×30 就是这么活下来的）。

四条放行（都是这一轮实测出来的假阳性）：

1. **子孙里有一个在布局树里** → 那是「工厂 / 容器」写法。
2. **`QDialog` 子类** → 懒建的对话框（`evoFbDialog`、`evoFbConfirm`）挂在页面上、`exec()` 的时候才弹窗。
3. **`WA_TransparentForMouseEvents`** → 覆盖层（`FinanceCard.water` 画在「查看明细」后面）。
4. **空字的按下件**那一栏同理：`evoPackChip` 是个 `QPushButton`，文字在里面的两个 `QLabel` 上
   （`QPushButton` 的富文本不渲染，第 85 轮那条），子控件里有布局就不算空。

⚠ `MateRow` 那一支**不靠放行 1**：第 81 轮起它只当四个控件的工厂，`cells()` 塞进共用的
`TableGrid`，那四个 `QLabel` 被布局**搬走了** —— 它自己没有子控件，`_has_placed_child` 是 False。
它活下来是因为 `setFixedHeight(ROW_H)` → 100×30，不是 640×480。

单独跑：`python tools/qt_place.py --db %LOCALAPPDATA%\\Temp\\evo-audit\\evo.db`
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import code_path  # noqa: F401,E402  code_path 把 code/ 挪到第 0 位（`qt_shots` 同名那一条）

ROOT = code_path.ROOT
CODE = code_path.CODE
TESTS = ROOT / "tests"          # `qt_guard` 在 tests/ 里（探针那三条老规矩之一）
for one in (str(TESTS), str(CODE)):
    while one in sys.path:
        sys.path.remove(one)
    sys.path.insert(0, one)     # 后插的在前 → code/ 赢过 tests/ 和 tools/

import qt_guard  # noqa: F401,E402  别弹浏览器（要赶在项目代码之前）

# Qt 给「没被摆过」的控件的两个兜底尺寸：640×480 是没 show 过的、100×30 是 show 过的
DEFAULT_SIZES = ((640, 480), (100, 30))

ALL_PAGES = ["overview", "matches", "recordings.page", "stats", "packs.page",
             "esports.page", "tools.page", "feedback.page", "settings.page"]


def placed_ids(root):
    """`root` 那棵布局树里出现过的所有 widget 的 id（递归 itemAt + 每个子控件自己的布局）。

    ⚠ **别碰 `winId()`**：它会给还没原生化的控件当场建一个 HWND，九页扫下来上万句柄，
    `CreateWindowEx failed（当前程序已使用了 Window 管理器对象的系统允许的所有句柄）`。"""
    from PySide6.QtWidgets import QWidget

    got = set()

    def walk(lay, depth=0):
        if lay is None or depth > 16:
            return
        for i in range(lay.count()):
            item = lay.itemAt(i)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                got.add(id(widget))
            walk(item.layout(), depth + 1)

    walk(root.layout())
    for widget in root.findChildren(QWidget):
        lay = widget.layout()
        if lay is not None:
            walk(lay)
    return got


def _has_placed_child(widget, placed):
    from PySide6.QtWidgets import QWidget

    for child in widget.findChildren(QWidget):
        if id(child) in placed:
            return True
    return False


def scan(page, placed=None):
    """一页的两本账：`orphans`（挂上去没摆进去）+ `empty`（空字的按下件）。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QDialog, QWidget

    placed = placed if placed is not None else placed_ids(page)
    orphans, empty = [], []
    for widget in page.findChildren(QWidget):
        if widget is page or id(widget) in placed:
            continue
        if (widget.width(), widget.height()) not in DEFAULT_SIZES:
            continue        # 摆过 / 自己算过大小
        if widget.minimumHeight() == widget.maximumHeight():
            continue        # 代码定过高（setFixedHeight）：被管过 —— MateRow 那一支
        parent = widget.parent()
        if parent is None or parent.layout() is None:
            continue        # 父自己没布局：自绘容器，归它自己管
        if isinstance(widget, QDialog):
            continue        # 懒建的对话框
        if widget.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
            continue        # 覆盖层（FinanceCard.water 画在「查看明细」后面）
            continue
        if _has_placed_child(widget, placed):
            continue        # 工厂 / 容器写法（MateRow 那一支）
        orphans.append({"parent": parent.objectName() or parent.__class__.__name__,
                        "widget": widget.objectName() or widget.__class__.__name__,
                        "cls": widget.__class__.__name__,
                        "size": [widget.width(), widget.height()]})
    for button in page.findChildren(QAbstractButton):
        if button.text().strip() or button.icon() or not button.isVisibleTo(page):
            continue
        if _has_placed_child(button, placed):
            continue        # 文字在里面的 QLabel 上（evoPackChip 那一支）
        empty.append({"widget": button.objectName() or button.__class__.__name__,
                      "cls": button.__class__.__name__,
                      "size": [button.width(), button.height()]})
    return {"orphans": orphans, "empty": empty}


def audit(keys=None):
    """九页各扫一遍。返回 `{页: {orphans, empty}}`。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import qt_app

    app, win = qt_app.build(["--db", os.environ.get("EVO_DB") or ""])
    win.resize(1440, 900)
    win.show()
    for _ in range(120):
        app.processEvents()
    out = {}
    for key in keys or ALL_PAGES:
        win.show_page(key)
        for _ in range(140):
            app.processEvents()
        page = win._pages.get(key)
        if page is None:
            out[key] = {"orphans": [], "empty": [], "missing": True}
            continue
        out[key] = scan(page)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db")
    ap.add_argument("--keys", nargs="*")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.db:
        os.environ["EVO_DATA_DIR"] = os.path.dirname(os.path.abspath(args.db))
        os.environ["EVO_DB"] = args.db
    rep = audit(args.keys)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0
    bad = 0
    for key, got in rep.items():
        orphans, empty = got["orphans"], got["empty"]
        bad += len(orphans)
        print(f"=== {key}：没摆进去 {len(orphans)} 个、空按下件 {len(empty)} 个")
        for one in orphans:
            print(f"    没摆 {one['parent']} / {one['widget']}（{one['cls']} {one['size']}）")
        for one in empty:
            print(f"    空按下件 {one['widget']}（{one['cls']} {one['size']}）")
    print(f"\n{'❌' if bad else '✅'} 没摆进去共 {bad} 个")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())