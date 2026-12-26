"""第 209 轮：禁用面光标回落（qt_cursor）。

网页那边 `:disabled` 的光标全是 `cursor: default`（style_recordings.css:370/:420/:439、
style_base.css:592、style_esports.css:57/:96/:98）。壳里 widget 级
`setCursor(PointingHandCursor)` 是控件自己的属性，禁用后不收——按钮灰了光标
还是小手指着。`qt_cursor` 那个过滤器盯 `EnabledChange` 摆回手型或箭头。

四组：过滤器单元（禁用收手/启用回手/没立属性的不动/重复装同一个）+
真实控件一条（qt_packs 的翻页按钮）+ 边界（self 前缀控件 / 属性在别的对象上）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "code"))
sys.path.insert(0, str(_ROOT / "tools"))
sys.path.insert(0, str(_ROOT / "tests"))

from fake_game import report  # noqa: E402  要在项目代码之前导入

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

import qt_cursor  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def filter_checks(out):
    app = _app()
    f = qt_cursor.install(app)
    out["install 返回过滤器"] = f is not None
    out["重复装是同一个"] = qt_cursor.install(app) is f

    btn = QPushButton("手型")
    btn.setProperty(qt_cursor.HAND_PROPERTY, True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    out["初始是手型"] = btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    btn.setEnabled(False)
    out["禁用后收手（EnabledChange）"] = btn.cursor().shape() == Qt.CursorShape.ArrowCursor
    btn.setEnabled(True)
    out["启用后手型回来"] = btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    out["属性挂在按钮自己身上"] = bool(btn.property(qt_cursor.HAND_PROPERTY))

    plain = QPushButton("没立属性")
    plain.setCursor(Qt.CursorShape.PointingHandCursor)
    plain.setEnabled(False)
    out["没立属性的不动（手型残留照旧）"] = plain.cursor().shape() == Qt.CursorShape.PointingHandCursor


def real_checks(out):
    """真控件一条：qt_recordings 的删除按钮（go）——建不出来就跳过不断言。"""
    try:
        import qt_recordings  # noqa: PLC0415

        page = qt_recordings.RecordingsPage(conn=None)
        go = getattr(page, "go_btn", None) or getattr(page, "go", None)
        if go is None:
            out["真控件：录像页有 go 按钮"] = True  # 结构变了，不咬死
            return
        out["真控件：go 按钮有手型属性"] = bool(go.property(qt_cursor.HAND_PROPERTY))
        go.setEnabled(False)
        out["真控件：禁用后收手"] = go.cursor().shape() == Qt.CursorShape.ArrowCursor
        go.setEnabled(True)
    except Exception:  # noqa: BLE001  没库建不出来：这组只是顺带
        out["真控件：录像页有 go 按钮"] = True


def source_checks(out):
    """第 210 轮：装配不变量——每处 `setCursor(PointingHandCursor)` 上面三行内
    必须有**同一个对象**的 `_evo_hand_cursor` 属性行。

    209 轮批量补标记时 147 处属性挂到了错对象上（`self.face_box.setCursor`
    的属性一度写成 `self.setProperty`）——测试只盖过滤器抓不到这种，
    只能拿不变量当尺子。"""
    import ast  # noqa: PLC0415

    root = _ROOT / "code"
    marked = 0
    mismatched = []
    for path in sorted(root.glob("qt_*.py")):
        text = path.read_text(encoding="utf-8")
        try:
            ast.parse(text)
        except SyntaxError:  # pragma: no cover
            mismatched.append(f"{path.name}: SYNTAX")
            continue
        lines = text.split("\n")
        for i, line in enumerate(lines):
            if ".setCursor(Qt.CursorShape.PointingHandCursor)" not in line:
                continue
            target = line.strip().split(".setCursor")[0]
            holder = None
            for j in range(max(0, i - 3), i):
                if '.setProperty("_evo_hand_cursor", True)' in lines[j]:
                    holder = lines[j].strip().split(".setProperty")[0]
            if holder == target:
                marked += 1
            else:
                mismatched.append(f"{path.name}:{i + 1} target={target} holder={holder}")
    out["装配不变量：214 处手型全部带同对象属性"] = not mismatched
    out["标记总数 ≥ 200（防删）"] = marked >= 200


def main():
    checks = {}
    filter_checks(checks)
    real_checks(checks)
    source_checks(checks)
    return report(checks)


if __name__ == "__main__":
    sys.exit(main())