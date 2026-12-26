"""浅色主题底下有没有控件还在照**深色**那套颜色画（第 108 / 112 类那一族的尺子）。

抓图抓出来的两件事是同一个毛病换了位置：

- 第 108 轮：`_Themed.__init__` 那次继承管不到「建的时候还没进窗口」的（工具页四张卡、
  侧边栏两张小卡、当前地图三格）—— 标题照 `#ECEEF2` 画在白底上，抓图上整块「空」了；
- 第 112 轮：`inherited()` 认了**第一个**记着主题的爹（中间那一层 `LaunchPage` 记的是
  类默认值 = 深色），于是启动项那一页 19 行名字全是 `#ECEEF2`，比说明那一行还浅。

两次都是**抓图**看出来的 —— 控件数、压着、溢出、素材、空按下、信号链六本账全量得着，
就是量不出来「画的是什么色」。这把尺子补那一格：浅色主题底下把整棵树走一遍，
样式表里写死的颜色**在浅色那套里没有、只在深色那套里有**的就报一条。

    python tools/qt_contrast.py [--db %TEMP%\\evo-audit\\evo.db] [--theme light] [--keys tools.page]

⚠ 只认写死在样式表里的（`color: #xxxxxx`）—— 走调色板的那些 Qt 自己按主题换，出不了这个毛病。
⚠ 鼠标规矩：不点任何东西，只 `show_page` + 走树。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "code"), str(REPO / "tools")]

HEX_RE = re.compile(r"#([0-9a-fA-F]{6})\b")


def _palette_values(palette: dict) -> set:
    """那一套主题里的所有颜色（大写、带 #）。"""
    got = set()
    for value in palette.values():
        for one in HEX_RE.findall(str(value)):
            got.add("#" + one.upper())
    return got


def _sheet_colors(widget) -> set:
    """这一个控件样式表里写死的颜色（大写、带 #）。走调色板的那些 Qt 自己按主题换。"""
    return {"#" + one.upper() for one in HEX_RE.findall(str(widget.styleSheet() or ""))}


def _walk(widget, depth=0, limit=200000):
    """整棵树（含看不见的：懒建的那些也要量）。"""
    yield widget, depth
    for child in widget.children():
        try:
            is_widget = child.isWidgetType()
        except (AttributeError, RuntimeError):
            is_widget = False
        if is_widget:
            yield from _walk(child, depth + 1, limit)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="浅色主题底下还在照深色画的地方")
    parser.add_argument("--db", default="")
    parser.add_argument("--theme", default="light", choices=("light", "dark"))
    parser.add_argument("--keys", nargs="*", default=[], help="只走这几页（缺省九页）")
    parser.add_argument("--max", type=int, default=30)
    parser.add_argument("--nav", action="store_true",
                        help="每页自己的子导航也挨个点进去量一遍（跳过 ↗ 那两条外链）")
    parser.add_argument("--clicks", type=int, default=8,
                        help="--nav 时一页最多点几颗（九页 × 40 颗要二十多分钟；"
                             "验收照旧挑页跑 `--keys tools.page --clicks 40`）")
    parser.add_argument("--verbose", action="store_true", help="每页收到几颗子导航打一行")
    args = parser.parse_args(argv)

    import os

    data = os.environ.get("EVO_DATA_DIR") or str(Path(os.path.expandvars("%LOCALAPPDATA%")) / "Evo")
    db = args.db or str(Path(data) / "evo.db")
    import qt_audit  # noqa: PLC0415

    if args.db and Path(args.db).is_file():
        qt_audit.set_data_dir(Path(args.db).parent)

    import qt_theme  # noqa: PLC0415
    from qt_app import build  # noqa: PLC0415

    os.environ.pop("QT_QPA_PLATFORM", None)
    app, win = build(["--db", db, "--theme", args.theme])
    win.resize(1280, 860)
    win.show()
    for _ in range(150):
        app.processEvents()
        import time

        time.sleep(0.004)

    keys = args.keys or ["overview", "matches", "recordings.page", "stats", "packs.page",
                         "esports.page", "tools.page", "feedback.page", "settings.page"]
    import nav as nav_mod  # noqa: PLC0415

    all_keys = [one for one in nav_mod.NAV if isinstance(one, dict) and one.get("key")]
    keys = keys or [one["key"] for one in all_keys][:9]

    own = _palette_values(qt_theme.colors(args.theme))
    other_name = "dark" if args.theme == "light" else "light"
    other = _palette_values(qt_theme.colors(other_name))
    only_other = sorted(other - own)          # 「只有那一套有」的颜色
    print(f"主题 {args.theme}：它自己的色 {len(own)} 个；{other_name} 独有的 {len(only_other)} 个")


    def scan(key):
        """这一页现在画得不对的地方（样式表里写死颜色、只在另一套里有的）。"""
        for widget, _depth in _walk(win):
            try:
                colors = _sheet_colors(widget)
                if not widget.isVisibleTo(win):
                    continue
            except (RuntimeError, AttributeError):
                continue
            hit = colors & set(only_other)
            if hit:
                bad.setdefault(_path(widget), (widget.__class__.__name__, sorted(hit), key))

    import qt_dead  # noqa: PLC0415

    from PySide6.QtWidgets import QAbstractButton, QLabel  # noqa: PLC0415

    def _txt(widget) -> str:
        """这颗的字。⚠ **`ToolCard` 没有 `text()`**（整张卡是按钮那一族，字在里面的 QLabel 上）——
        直接 `.text()` 抛 AttributeError，外面那个 `except Exception` 一吞，
        `--nav` 一颗都没点到、量了个空（第 112 轮量了三次 0 处都是这个原因）。"""
        for name in ("text", "title", "key", "endpoint"):
            try:
                got = getattr(widget, name)
                if callable(got):
                    got = got()
                if isinstance(got, str) and got.strip():
                    return got
            except (AttributeError, RuntimeError, TypeError):
                continue
        for lab in widget.findChildren(QLabel):
            if (lab.text() or "").strip():
                return lab.text()
        return ""

    def _is_link(widget) -> bool:
        """`↗` 那一族是 `os.startfile` —— 在维护者的机器上**真开一个浏览器**（同 `qt_shots._is_link`）。"""
        from PySide6.QtWidgets import QLabel  # noqa: PLC0415

        if "↗" in _txt(widget):
            return True
        from PySide6.QtWidgets import QAbstractButton  # noqa: PLC0415

        seen = widget
        for _ in range(3):
            seen = seen.parentWidget()
            if seen is None:
                return False
            # ⚠ 这一格里按下件超过四颗 = 一整栏或者整页（设置页左边那九栏）：
            # 里面那些 ↗ 跟这颗没关系（同 `tools/qt_shots.py:_is_link` 第 112 轮那一改）
            if len(seen.findChildren(QAbstractButton)) > 4:
                return False
            for lab in seen.findChildren(QLabel):
                if "↗" in (lab.text() or ""):
                    return True
        return False

    bad = {}
    for key in keys:
        if args.verbose:
            print(f"  · {key} …", flush=True)
        win.show_page(key)
        for _ in range(400):
            app.processEvents()
            import time

            time.sleep(0.004)
            page = win.page(key)
            if page is not None and page.__class__.__name__ != "ComingPage":
                break
        scan(key)
        if args.nav:
            # ⚠ 第 112 类那一支就藏在子导航里：启动项那一页是点进「启动项」才建的，
            # 九页那一趟看不见（`isVisibleTo` 量的是「还没轮到它」）。
            # 子导航挨个点进去再量一遍（`↗` 那两条是 `os.startfile`，跳过 —— 同 `qt_shots._is_link`）
            page = win.page(key)
            if page is not None:
                # ⚠ 收按钮要跟 `tools/qt_shots.py:_nav_buttons` 一样（`evoNav` 那一栏 +
                # 整张卡是按钮那一族 + 数据页那三个 tab）—— 只走 `scan_clickable`
                # 那一档收不到工具页那四张卡，「启动项」那一页永远打不开、量了个空
                try:
                    import importlib.util  # noqa: PLC0415

                    spec = importlib.util.spec_from_file_location(
                        "qt_shots_ruler_mod", str(REPO / "tools" / "qt_shots.py"))
                    ruler = importlib.util.module_from_spec(spec)
                    sys.modules.setdefault("qt_shots_ruler_mod", ruler)
                    spec.loader.exec_module(ruler)
                    buttons = [b for b in ruler._nav_buttons(page) if not _is_link(b)]
                except Exception as exc:  # noqa: BLE001
                    if args.verbose:
                        print(f"      _nav_buttons 那一档抛了：{exc!r}")
                    try:
                        buttons = [b for b in qt_dead.scan_clickable(page) if not _is_link(b)]
                    except Exception:  # noqa: BLE001
                        buttons = []
                if args.verbose:
                    print(f"  [{key}] 子导航 {len(buttons)} 颗")
                for btn in buttons[: args.clicks]:
                    try:
                        # ⚠ 整张卡是按钮那一族（`ToolCard`）没有 `click()` —— 按它里面的按钮、
                        # 再退到发一个 `clicked` 信号
                        if hasattr(btn, "click"):
                            btn.click()
                        else:
                            inner = btn.findChildren(QAbstractButton)
                            if inner:
                                inner[0].click()
                            else:
                                # ⚠ `ToolCard.clicked` 是**无参**信号（`clicked()`），
                                # 递一个 True 进去当场 TypeError
                                try:
                                    btn.clicked.emit()
                                except TypeError:
                                    btn.clicked.emit(True)
                    except (RuntimeError, AttributeError):
                        break
                    for _ in range(40):
                        app.processEvents()
                        import time

                        time.sleep(0.004)
                    scan(key)
                    win.show_page(key)
                    for _ in range(30):
                        app.processEvents()
                        import time

                        time.sleep(0.004)
                    page = win.page(key)

    print(f"\n走 {len(keys)} 页：样式表里写死颜色、只在 {other_name} 那套里有的 —— {len(bad)} 处")
    for path, (klass, colors, key) in list(bad.items())[: args.max]:
        print(f"  · {klass:<22} {','.join(colors):<26} [{key}] {path}")
    if len(bad) > args.max:
        print(f"  …还有 {len(bad) - args.max} 处")
    print("\n  " + ("✅ 没有一处" if not bad else f"❌ {len(bad)} 处（第 108 / 112 类：建的时候没认下来主题）"))
    return 0 if not bad else 1


def _path(widget) -> str:
    names = []
    seen = widget
    for _ in range(8):
        if seen is None:
            break
        names.append(seen.__class__.__name__)
        seen = seen.parentWidget()
    return " ← ".join(reversed(names))


if __name__ == "__main__":
    sys.exit(main())