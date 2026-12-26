#!/usr/bin/env python
"""`tools/qt_squeeze.py`：每一页扫一遍「画出来比自己要的矮」的控件（第 100 轮）。

第 58 轮记过一句「控件数对不上的审计看不见画出来的毛病」，第 94 轮（`option.rect` 是整个格子）、
第 100 轮（`QPushButton::sizeHint()` 不看自己的版面 → 片段卡 38 px 高、三行字各 5 px 互相压）
各踩一次。`qt_audit` 数控件、`qt_complete` 数按钮、`qt_shots` 出图 ——
没有一个是「拿每个控件的 `height()` 和它自己要的高度比」。

这个工具自己先踩了三个坑，三条都是**它自己的假阳性**，所以这里连着一起钉住：

1. 窗口没 `show()` → `isVisible()` 全是 False → 「564 个控件、0 个看得见」，一条都量不出来
2. 会换行的标签按 `sizeHint()` 比 → `QLabel::sizeHint()` 走 `QLabelLayout::sizeHint()`，
   它按**当前宽度**折行，那个宽度是上一轮版面的（窄的时候 414、宽起来 90）→
   反馈页九条「压着 324 px」全是假的 → 得按 `heightForWidth(现在的宽)` 比
3. 自己夹着高的（`.fb-clamp { -webkit-line-clamp: 5 }` 那一档）不是毛病，跳过

    python tests/test_tools_squeeze.py
"""
from __future__ import annotations

import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "code"))
sys.path.insert(0, os.path.join(_REPO, "tools"))   # qt_squeeze 在 tools/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_game import _TEMP, report  # noqa: E402  它设临时目录和平台，要赶在项目代码之前

from test_qt_model import seed  # noqa: E402  第 100 轮那几组也是借它

PAGES = ("overview", "matches", "settings.page")


def main():
    import importlib
    import nav
    import qt_app

    squeeze = importlib.import_module("qt_squeeze")
    checks = {}
    from PySide6.QtWidgets import QApplication, QWidget

    db = _TEMP / "qt-squeeze.db"
    seed(db)
    app, win = qt_app.build(["--db", str(db)])
    win.resize(1440, 900)
    win.show()
    for _ in range(80):
        app.processEvents()
    for key in PAGES:
        win.show_page(key)
        for _ in range(60):
            app.processEvents()
        page = win._pages.get(key)
        bad, over, narrow = squeeze.squeezed(app, page, 20, True)
        n = len([w for w in page.findChildren(QWidget) if w.isVisible()])
        checks[f"{key}：{n} 个看得见、压着 0 条（{[row[1] for row in bad][:3]}）"] = not bad
        checks[f"{key}：溢出 0 条（{[row[1] for row in over][:2]}）"] = not over
        checks[f"{key}：有字的 QLabel 压窄 0 条（{[row[1] for row in narrow][:2]}）"] = not narrow
    # 工具自己那三条
    checks["扫的三页都在 nav.NAV 里"] = all(k in [one[0] for one in nav.NAV] for k in PAGES)
    checks["容差是 2 px"] = squeeze.TOL == 2
    checks["跳过滚动视口那一族"] = "qt_scrollarea_viewport" in squeeze.SKIP_NAMES
    # 主播那一格：队名要画省略号（模板 `.es-ell { text-overflow: ellipsis }`，QLabel 没这属性）
    from PySide6.QtWidgets import QVBoxLayout
    from qt_esports import StreamerCard

    host = QWidget()
    hbox = QVBoxLayout(host)
    hbox.setContentsMargins(0, 0, 0, 0)
    card = StreamerCard()
    hbox.addWidget(card)
    host.resize(200, 60)
    host.show()
    for _ in range(20):
        QApplication.instance().processEvents()
    card.set_member({"id": "x", "initial": "B", "name": "BJJS_012", "team": "Titan Esports Club Black"})
    for _ in range(20):
        QApplication.instance().processEvents()
    checks["整句记在 evoFull 里"] = card.team.property("evoFull") == "（Titan Esports Club Black）"
    # ⚠ 直接给宽再 re_elide，不靠版面的分配：`StreamerCard.MIN_W` 是 242，
    # 200 宽的爹里那一行减掉头像/星星/边距只剩 148，名字先吃 → 队名只拿到 7 px
    for width, want in ((80, True), (600, False)):
        card.team.resize(width, 16)
        card.team.re_elide()
        got = card.team.text()
        checks[f"{width} px 宽队名{'画省略号' if want else '画全'}（「{got}」）"] = (
            got.endswith("…") if want else got == "（Titan Esports Club Black）")
    card.team.resize(80, 16)
    card.team.re_elide()
    card.team.re_elide()
    checks["re_elide 两遍不变（幂等，不越 elide 越短）"] = card.team.text().endswith("…") and len(
        card.team.text()) < 24
    host.deleteLater()
    win.close()
    ok = report(checks)
    print(f"  {sum(1 for v in checks.values() if v)} / {len(checks)} 通过")
    return ok


if __name__ == "__main__":
    #: ⚠ 第 128 轮：`report()` 回的是 **bool** → `SystemExit(True)` 里 `True` 是 `int` 的子类，
    #: 退出码就是 **1** —— 16/16 全绿也 EXIT=1（`run_all` 那一档把它当红）。照 `tools/` 的写法回 0/1
    raise SystemExit(0 if main() else 1)
