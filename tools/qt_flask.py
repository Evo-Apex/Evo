# -*- coding: utf-8 -*-
"""壳里哪几处**偷偷踩着 Flask**（2026-12-22 第 110 轮）。

第 110 类那一颗是这么找出来的：设置页识别栏「开始录入」按下去什么都没发生 →
`reload_season()` → `season_mode()` → `panel_seasons.mode_view()` →
`storage.season_rows(_db(), "pending")` → `_db()` 两条路都要 Flask →
`RuntimeError: Working outside of application context` → `season_mode()` 外面那个
`except Exception` 一口吞掉 → **永远返回「没在录」**。

```python
def _db():
    if panel_common.app is not None:      # 壳里这一支是 True（_make_page import 过 panel_app）
        return panel_common.db()          # → g.db → RuntimeError
    g.db = storage.connect(account_store.active_db(current_app.config["DB"]))   # 这一支也一样
```

**`panel_common.app is not None` 只说明 `panel_app` 被 import 过，不说明有 app context。**
这一族已经踩过四次：第 9 类 `panel_account.me_view()` / `panel_share.share_url()`
（靠 `has_app_context()` 缝过）、第 109 轮 `qt_cloud.live_view()` 走 `panel_cloud.view()`、
第 110 轮 `season_mode()` 走 `mode_view()`。每次都是「按下去没反应」或者
「数据是兜底那一支」，没有一处报错 —— 所以靠肉眼看九页看不出来。

**怎么量的**：`current_app` 和 `g` 都是 `werkzeug.local.LocalProxy`，
没有 app context 时任何属性访问都走 `_get_current_object()` 然后抛 `RuntimeError`。
把它包一层、抛之前把调用栈记下来，再把整棵壳走一遍（九页 + 设置九栏 + 工具五层 +
电竞三栏），报出每一条**栈里全是 `code/` 里的文件、没有一帧 flask**的链 ——
那就是一处「壳在 Flask 外面调了 Flask」。

⚠ 只记账不拦：`_get_current_object` 该抛还抛（那些 `except` 照旧吞），
这里只往列表里塞一条栈。所以产品代码一行都不用改。

用法：

    python tools/qt_flask.py --db %TEMP%/evo-audit/evo.db
    python tools/qt_flask.py --keys settings.page --verbose
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

#: ⚠ **`code/` 排前面**：`tools/` 里也有一个 `qt_shots.py`（截图那把尺子），
#: 排后面的话 `qt_settings.attach_shots()` 里那句 `import qt_shots` 会拿到**尺子**那个
#: 半吊子模块（没有 `attach_block`）—— 设置页建到一半 `AttributeError`，
#: `qt_flask --click` 走到设置页那一栏当场炸。`code_path` 在 `tools/` 里，两个都得在
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "code"), str(Path(__file__).resolve().parent)]

import code_path  # noqa: F401  EVO

KEYS = ["overview", "matches", "recordings.page", "stats", "packs.page", "esports.page",
        "tools.page", "feedback.page", "settings.page"]

# 踩到 Flask 的地方记在这儿：`[(链, 处数)]`，链是 `[("qt_settings.py", 1942, "_conn"), …]`
HITS: list[list[tuple[str, int, str]]] = []


#: `LocalProxy` 上会真的去取「当前对象」的那些口子：`current_app.config` 走 `__getattr__`，
#: `"db" in g` 走 `__contains__`（代理上没定义 → Python 退到 `__iter__`），
#: `if g:` 走 `__bool__`，`list(g)` 走 `__iter__`。**只包 `__getattr__` 的话
#: 「0 处」是假的** —— 自测那一条就是这么露馅的（记到 0 条）。
_WRAPPED = ("__getattr__", "__iter__", "__contains__", "__len__", "__bool__", "__repr__",
            "__eq__", "__ne__", "__lt__", "__call__", "__getitem__", "__reversed__",
            "__enter__", "__exit__", "__next__", "__length_hint__")


def _record():
    chain = []
    frame = sys._getframe(2)
    while frame is not None and len(chain) < 8:
        fname = frame.f_code.co_filename.replace("\\", "/")
        if fname.endswith(".py"):
            chain.append((fname.rsplit("/", 1)[-1], frame.f_lineno, frame.f_code.co_name))
        frame = frame.f_back
    HITS.append(chain)


def _install() -> None:
    """把 `LocalProxy` 那几个取「当前对象」的口子包一层（抛之前记一条栈，该抛还抛）。

    ⚠ 包类上的方法，**不是 `_get_current_object`**：后者是 `LocalProxy.__init__` 里
    `object.__setattr__(self, "_get_current_object", …)` 现塞的实例属性，类上先有了同名的就
    `AttributeError: 'LocalProxy' object attribute '_get_current_object' is read-only`
    —— flask 还没 import 就先装的话，第一个 `LocalProxy(...)` 当场炸。
    """
    import werkzeug.local

    for name in _WRAPPED:
        real = getattr(werkzeug.local.LocalProxy, name, None)
        if real is None or not callable(real):
            continue

        def traced(*args, _real=real, _name=name, **kwargs):
            try:
                return _real(*args, **kwargs)
            except RuntimeError:
                _record()
                raise

        traced.__name__ = f"traced{name}"
        setattr(werkzeug.local.LocalProxy, name, traced)


def _own(chain):
    """这条链算不算「壳踩 Flask」：`code/` 里那一帧得在，且 flask/werkzeug 那几帧都在最外面。

    栈从里往外是 `local.py → …(flask) → code/panel_seasons.py → code/qt_settings.py → …`。
    `code/` 那一帧必须在 `flask` 那一帧**外面**（调用方），否则就是 Flask 自己在处理请求
    （壳里没有这种情况 —— 这里根本不跑 Flask，所以只要出现就是壳调的）。
    """
    where = [i for i, one in enumerate(chain) if one[0].startswith(("panel_", "qt_", "storage", "account_store",
                                                                    "season_import", "recorder", "app_settings"))]
    if not where:
        return None
    inner = where[0]
    for i, one in enumerate(chain[:inner]):
        if one[0] in ("local.py", "globals.py", "app.py", "testing.py", "ctx.py", "helpers.py", "templating.py"):
            return chain
    return chain


def pump(app, rounds=6):
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.002)


def walk(app, win, keys, verbose, click=False):
    """九页走一遍（设置九栏、工具五层、电竞三栏各点进去）。

    `--click`：每栏里那些按下件**再逐颗按一遍**（复用 `qt_dead.sweep`，按下去变没变
    不看，只看按完有没有新增踩 Flask 的链）。页面只是建出来那一半 ——
    `panel_*.view()` 藏得最多的是**处理函数**里面：点开一个弹窗、点一颗导出、
    点一下「检查更新」才会走到的那些。
    """
    import qt_dead

    for key in keys:
        win.show_page(key)
        page = qt_dead_wait(app, win, key)
        if page is None:
            continue
        subs = _subs(page)
        if not subs:
            subs = [("", lambda p=page: None)]
        for name, activate in subs:
            try:
                activate()
            except Exception:  # noqa: BLE001  点不动的那一栏跳过
                continue
            pump(app, 60)
            if not click:
                continue
            leaf = qt_dead.sub_leaf(page, name) if name else page
            if leaf is None:
                continue
            before = len(HITS)
            opened: list = []
            _real_open = _qt_overview().open_browser
            _qt_overview().open_browser = lambda url, _o=opened: _o.append(str(url))
            try:
                n, _dead = qt_dead.sweep(app, win, leaf, f"{key}/{name}", opened, False, page, key)
            except Exception as exc:  # noqa: BLE001  某一栏炸了不影响别的
                n = -1
                print(f"  · {key}/{name} 按到一半炸了：{exc}")
            finally:
                _qt_overview().open_browser = _real_open
            close_all(app, win)
            pump(app, 60)
            if verbose:
                print(f"  · {key}/{name} 按了 {n} 颗、新增踩 Flask {len(HITS) - before} 条")
        pump(app, 120)
        if verbose and not click:
            print(f"  · {key} 走过（{page.__class__.__name__}）")
    return None


def close_all(app, win):
    """弹出来的那一层关掉（模态那些是 `qt_dead.peek` 关的，这里是兜底）。"""
    from PySide6.QtWidgets import QApplication, QWidget

    for one in QApplication.topLevelWidgets():
        if one is win or not isinstance(one, QWidget) or not one.isVisible():
            continue
        try:
            one.close()
        except RuntimeError:
            continue


def _qt_overview():
    import qt_overview

    return qt_overview


def _subs(page):
    """设置九栏 / 工具五层 / 电竞三栏：`[(名字, 怎么切过去)]`（同 `qt_dead.sub_pages`）。"""
    out = []
    nav = getattr(page, "nav_items", None)
    sections = getattr(page, "pages", None)
    if isinstance(nav, dict) and isinstance(sections, dict) and nav and set(nav) == set(sections):
        for name, button in nav.items():
            out.append((name, (lambda b=button: b.click())))
        return out
    inner = getattr(page, "_pages", None)
    if isinstance(inner, dict) and inner:
        for name, widget in inner.items():
            out.append((name, (lambda w=widget: page.setCurrentWidget(w))))
        return out
    return out


def qt_dead_wait(app, win, key, tries=800):
    """切到那一页、等它建好（`ComingPage` 那两层 `singleShot` 之后才换真的）。"""
    for _ in range(tries):
        pump(app, 4)
        page = win.page(key)
        if page is not None and page.__class__.__name__ != "ComingPage":
            return page
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(Path(os.environ.get("TEMP", ".")) / "evo-audit" / "evo.db"))
    ap.add_argument("--data-dir", default="")
    ap.add_argument("--keys", nargs="*", default=KEYS)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="先验一遍探针自己（假装 app 设上了）")
    ap.add_argument("--click", action="store_true", help="每栏里的按下件再逐颗按一遍（处理函数里那些）")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    from PySide6.QtWidgets import QApplication

    data_dir = args.data_dir or str(Path(args.db).resolve().parent)
    os.environ.setdefault("EVO_DATA_DIR", data_dir)

    _install()
    import qt_audit

    qt_audit.set_data_dir(data_dir)
    app = QApplication(sys.argv[:1])
    from qt_app import build

    _, win = build(["--db", str(Path(args.db).resolve()), "--theme", "light"])
    win.resize(1440, 900)
    win.show()
    if args.selftest:
        # ⚠ 尺子自己先验一遍：`panel_common.app` 假装设上、`season_mode()` 走 Flask 那一支
        # → 这里必须记到一条。记不到就说明 `_install()` 没生效，下面那个「0 处」是假的
        import panel_common

        try:
            panel_common.db()   # `if "db" not in g` → 该记一条
        except RuntimeError:
            pass
        print(f"  自测：记到 {len(HITS)} 条（该是 1 条）")
        HITS.clear()
    walk(app, win, args.keys, args.verbose, args.click)

    counted = Counter()
    samples = {}
    for chain in HITS:
        keep = _own(chain)
        if keep is None:
            continue
        # 记账的键：栈里**最里面那一帧 code/**（真正踩下去的地方）
        key = next((one for one in keep if one[0].startswith(("panel_", "season_import", "recorder"))), keep[0])
        counted[key] += 1
        samples.setdefault(key, keep)

    print(f"\n{'=' * 72}\n壳里踩着 Flask 的地方：{sum(counted.values())} 次、{len(counted)} 处\n{'=' * 72}")
    for (fname, line, func), n in counted.most_common(40):
        chain = samples[(fname, line, func)]
        print(f"\n  ❌ {fname}:{line} {func}()  ×{n}")
        for one in chain[:6]:
            print(f"        {one[0]}:{one[1]} {one[2]}()")
    if not counted:
        print("\n  ✅ 没有一处（九页走下来 `current_app` / `g` 一次都没被碰）")
    return 0 if not counted else 1


if __name__ == "__main__":
    raise SystemExit(main())