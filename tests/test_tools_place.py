#!/usr/bin/env python
"""`tools/qt_place.py`：九页扫「挂上去、没摆进去」的控件 + 空字的按下件（第 100 轮）。

维护者那三张截图里有两个是**几何全对、测试全绿、`qt_squeeze` 报 0**，坏在这两类：

* 账户弹窗下面 440 像素全空 —— `qt_cloud.attach_cloud()` 只做 `CloudCard(parent)` +
  `page._cloud = card`，**它不管摆**，调用点没 `addWidget`
* 数据页「排位 / 匹配分开看」只剩标题和两条空灰条 —— `StatsPage` 摆了**两块** KD

顺着这条线又翻出三处同族的（都是 `qt_complete`「内联组件」那一栏和 `qt_squeeze` 三栏都看不见的）：

* `CreditsCard.fill()` 那个 drain 循环 `takeAt(0)` 把 `more_btn` / `wall_host` **摘出来又没放回去**
  → 「查看全部贡献者（还有 8 位）」压在贡献者最后一名那一行上、「收起」永远打不开
* `FinanceCard.__init__` 那个搬家循环 `if widget is not None` 把收入 / 支出那两行（**QGridLayout**，
  `item.widget()` 是 `None`）整个跳过 → ready 那一态两行永远不显示
* `FinanceCard.water`（水池，画在「查看明细」后面）既没进布局、也没有 `resizeEvent` → 摆在卡左上角

这里分两段钉：

1. **尺子自己**（不用建窗口，一个小 host 就够）：真缺陷要报出来，四条放行不能误报
2. **九页真扫一遍**（`--db` 那个库）：现在全 0

    python tests/test_tools_place.py
"""
from __future__ import annotations

import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "code"))
sys.path.insert(0, os.path.join(_REPO, "tools"))   # qt_place 在 tools/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_game import _TEMP, report  # noqa: E402  它设临时目录和平台，要赶在项目代码之前

from test_qt_model import seed  # noqa: E402

PAGES = ("overview", "matches", "recordings.page", "stats", "packs.page",
         "esports.page", "tools.page", "feedback.page", "settings.page")


def ruler_checks(checks, app):
    """尺子自己：一个 host、六个子控件，该报的报、该放的放。"""
    import qt_place
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

    host = QWidget()
    box = QVBoxLayout(host)
    box.setContentsMargins(0, 0, 0, 0)
    good = QLabel("在布局里")
    box.addWidget(good)
    # ① 真缺陷：挂上去、没进布局、640×480（第 104 类②那一族）
    orphan = QFrame(host)
    orphan.setObjectName("evoOrphan")
    # ② 工厂 / 容器写法：定过高的行控件（MateRow 那一支，四个 QLabel 被布局搬走了）
    factory = QFrame(host)
    factory.setObjectName("evoFactory")
    factory.setFixedHeight(30)
    # ③ 懒建的对话框
    dialog = QDialog(host)
    dialog.setObjectName("evoLazyDialog")
    # ④ 覆盖层（水池那一支）
    overlay = QFrame(host)
    overlay.setObjectName("evoOverlay")
    overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    # ⑤ 空字的按下件，文字在里面的 QLabel 上（evoPackChip 那一支）
    chip_btn = QPushButton(host)
    chip_btn.setObjectName("evoChip")
    chip_lbl = QLabel("火花 24", chip_btn)
    chip_box = QHBoxLayout(chip_btn)
    chip_box.setContentsMargins(0, 0, 0, 0)
    chip_box.addWidget(chip_lbl)
    # ⑥ 真·空按下件（ReviewBanner.go 那一支）
    blank_btn = QPushButton("", host)
    blank_btn.setObjectName("evoBlank")
    host.resize(400, 300)
    host.show()
    for _ in range(20):
        app.processEvents()

    got = qt_place.scan(host)
    names = [one["widget"] for one in got["orphans"]]
    blanks = [one["widget"] for one in got["empty"]]
    checks[f"两个兜底尺寸都认（{qt_place.DEFAULT_SIZES}）"] = qt_place.DEFAULT_SIZES == ((640, 480), (100, 30))
    checks["工厂行靠「定过高」放行，不靠尺寸"] = (factory.minimumHeight() == factory.maximumHeight()
                                                 and factory.height() == 30)
    checks[f"挂上去没摆的报出来了（{names}）"] = names == ["evoOrphan"]
    checks["定过高的工厂行不报（MateRow 那一支）"] = "evoFactory" not in names
    checks["懒建的对话框不报"] = "evoLazyDialog" not in names
    checks["覆盖层不报（水池那一支）"] = "evoOverlay" not in names
    checks[f"空按下件只报没字的那个（{blanks}）"] = blanks == ["evoBlank"]
    checks["有子控件的按下件不算空（evoPackChip）"] = "evoChip" not in blanks
    host.deleteLater()
    return got


def main():
    import importlib
    import nav
    import qt_app

    qt_place = importlib.import_module("qt_place")
    checks = {}
    from PySide6.QtWidgets import QWidget

    # ⚠ `ruler_checks` 要在 QApplication 建好以后再跑（`Must construct a QApplication`），
    # 所以先 `qt_app.build()`、再量尺子、再扫九页
    db = _TEMP / "qt-place.db"
    seed(db)
    app, win = qt_app.build(["--db", str(db)])
    win.resize(1440, 900)
    win.show()
    for _ in range(120):
        app.processEvents()
    ruler_checks(checks, app)
    total = 0
    for key in PAGES:
        win.show_page(key)
        for _ in range(140):
            app.processEvents()
        page = win._pages.get(key)
        checks[f"{key}：这一页建出来了"] = page is not None
        if page is None:
            continue
        got = qt_place.scan(page)
        total += len(got["orphans"])
        checks[f"{key}：没摆进去 0 个（{[o['widget'] for o in got['orphans']][:3]}）"] = not got["orphans"]
        checks[f"{key}：空按下件 0 个（{[o['widget'] for o in got['empty']][:3]}）"] = not got["empty"]
        n = len([w for w in page.findChildren(QWidget) if w.isVisibleTo(page)])
        checks[f"{key}：这一页真的扫到了东西（{n} 个看得见的控件）"] = n > 15
    checks["九页都在 nav.NAV 里"] = all(k in [one[0] for one in nav.NAV] for k in PAGES)
    checks["默认路径也是那九页"] = tuple(qt_place.ALL_PAGES) == PAGES
    win.close()
    ok = report(checks)
    print(f"  {sum(1 for v in checks.values() if v)} / {len(checks)} 通过")
    # ⚠ 返回**真值**、不是退出码：`run_all.run_one()` 是
    # `SKIP_CODE if ok is None else (0 if ok else 1)` —— 返回 0 会被判成 ❌。
    # 直接跑这一组的时候 `raise SystemExit(True)` 的退出码是 1（非 int 的参数打到 stderr），
    # 全套那 167 组都这样，看的是 `run_all` 那本账、不是这一句
    return ok


if __name__ == "__main__":
    #: ⚠ `main()` 回的是**真值**（`run_all.run_one()` 那一档 `0 if ok else 1`），
    #: 直接跑这一组的时候不能原样丢给 `SystemExit` —— `True` 是 int 子类 → **退出码 1**
    #: （第 128 轮 `test_tools_squeeze` 16/16 全绿也 EXIT=1）
    raise SystemExit(0 if main() else 1)