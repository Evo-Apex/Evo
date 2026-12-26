"""逐页查表格列对不齐（壳里那些行有没有共享一套布局）。

网页那边一张表是一个 `<table class="stats-table">`，浏览器替所有行算同一套列宽 ——
一行文字长了，那一列变宽、别的行跟着变，数字永远在同一列上。

Qt 那边没有这个免费保障：每一行自己 `new` 一个 `QHBoxLayout`，就是 N+1 个布局
各算各的。第 81 轮 `LegendCard` 就是这么歪的 —— 探路者的「6」在 x=562、破坏者的
在 x=420，因为破坏者那一行的名次分布文字长，把那一格撑宽了，数字往左跑；
反过来某一格空着（`spread` 是空字符串）又塌成 0，数字往右飘。

修法是共享一个 `QGridLayout`（`qt_stats_tables.TableGrid`）：表头一行 + 数据行都
`add_row` 到同一个网格里，列宽由它一个人算。

这个脚本查的是「哪些行还没共享布局」：

    python tools/qt_align.py             # 九页全查
    python tools/qt_align.py --page stats --page settings.page
    python tools/qt_align.py --json

口径：把每一页递归扫一遍，找**兄弟组** —— 同一个父布局里、竖直排着、每个成员
内部又水平排着 ≥3 个控件的那些成员。一个组就是一张表。组里逐个位置比 x 坐标：
同一个位置在组内出现两个不同的值就是不齐。

⚠ 只看 x，不看 y —— 行高不齐（`setRowMinimumHeight` 没设）由 `--row-heights` 另查。
⚠ 只查 `QHBoxLayout`（水平的）当行；`QGridLayout` 当表格本身，它内部不再分行。

跑法同 `qt_audit.py`：`EVO_DATA_DIR` 指着验收库那份，`--live` 用真库。
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import code_path  # noqa: F401  先把 code/ 加进搜索路径

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# ⚠ `code/paths.py:218` 是 `DATA_DIR, DATA_SOURCE = resolve_data_dir()` —— **模块级常量**，
# `resolve_data_dir()` 只在 import 那一刻读一次 env。这里在 `import qt_app` 之前设好，
# 底下 `--db` 缺省时才找得到那份验收库（`tools/qt_audit.py` 的 `--no-seed` 走的同一个目录）
_ACCEPT = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "evo-audit"
os.environ.setdefault("EVO_DATA_DIR", str(_ACCEPT))

from PySide6.QtWidgets import (QApplication, QHBoxLayout, QScrollArea,
                               QStackedWidget, QWidget)  # noqa: E402

MIN_COLS = 3  # 一个成员内部至少横着排这么多控件才算一行
TOL = 1.5  # 两个 x 差这么多算同一个（子像素、布局取整）

PAGES = (("overview", "总览"), ("matches", "对局"), ("recordings.page", "录像"),
         ("stats", "数据"), ("packs.page", "素材包"), ("esports.page", "电竞"),
         ("tools.page", "工具"), ("feedback.page", "反馈"), ("settings.page", "设置"))


def build_window(argv):
    """整窗建起来（和 `qt_audit.py:817` 一样：`qt_app.build` 返回 `(app, win)`）。

    ⚠ `--db` 落在验收库时，**数据文件夹也得跟着指过去**（`qt_audit.set_data_dir`）：
    `run_all.py --one` 先 `import fake_game`，`EVO_DATA_DIR` 已经是这一组自己的空临时
    文件夹，库满、`settings.json` 空 —— 九页看着全绿其实查的是空态那一支。
    """
    import qt_app
    import qt_audit

    got = [str(argv[i + 1]) for i, one in enumerate(argv[:-1]) if one == "--db"]
    if not got:
        got = [one for one in argv if not str(one).startswith("-") and str(one).endswith("evo.db")]
    for one in got:
        if Path(one).is_file():
            qt_audit.set_data_dir(Path(one).parent)
            break
    return qt_app.build(list(argv))


def show(page, win):
    win.show_page(page)
    for _ in range(170):
        QApplication.processEvents()


def visible(widget):
    """只查真正看得见的那一支（`QStackedWidget` 没选中的那一栏也算不可见）。

    ⚠ 用 `isHidden()` 不用 `isVisible()`：后者要求**父链全可见 + 窗口真映射**，
    `QT_QPA_PLATFORM=offscreen` 下 `win.show()` 了窗口也不真映射，整棵树的 `isVisible()`
    全是 False，一个组都查不出来。`isHidden()` 只看自己那个显式 hide 的标志。
    """
    node = widget
    while node is not None:
        if node.isHidden():
            return False
        node = node.parentWidget()
    return True


def member_widgets(layout):
    """这个布局里排着的成员 widget。嵌套布局钻进去（`addLayout(row)` 那种行没有自己的
    widget，不钻的话整棵树只剩卡片外框那几层）。"""
    out = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            out.append(widget)
        else:
            inner = item.layout()
            if inner is not None:
                out += member_widgets(inner)
    return out


def rows_in(layout):
    """这个布局里的「行」—— 每个是一条水平布局。

    两种写法都算（`LegendCard` 修以前是第一种、修以后是 `TableGrid`）：

    * `box.addWidget(row)`，`row.layout()` 是 `QHBoxLayout` —— 行是个 widget；
    * `box.addLayout(row_layout)` —— 行是布局本身，没有自己的 widget。

    `QGridLayout` 当表格本身，不再往里分行（`TableGrid` 就是它）。
    """
    out = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        inner = item.layout()
        if isinstance(inner, QHBoxLayout):
            out.append(inner)
            continue
        widget = item.widget()
        if widget is not None and isinstance(widget.layout(), QHBoxLayout):
            out.append(widget.layout())
    return out


def groups_of(root):
    """扫出 root 底下所有「兄弟组」：[(容器 widget, [行布局, …]), …]。

    一个容器 = 一个竖直布局装着 ≥2 条水平行。

    ⚠ 走 `findChildren` 不走 layout 链：`member_widgets` 只钻 `item.layout()`，
    碰到 `QScrollArea` / `QStackedWidget` 那种父链和 layout 链不重合的地方就断了 ——
    实测整窗只走得到 22 个 widget（窗口有几百个），总览页一个组都报不出来。
    """
    found = []
    stack = [root] + list(root.findChildren(QWidget))
    seen = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        layout = node.layout()
        if layout is None:
            continue
        # 一个容器里的行不用「连续」：`check_group` 是按位置比 x，把不该算的行混进来
        # 表现就是报不齐 —— 那正是要查的东西。要求连续反而会漏（表格行和别的 HBox
        # 中间夹一个分隔条就断成两段）
        keep = [row for row in rows_in(layout) if len(member_widgets(row)) >= MIN_COLS]
        if len(keep) >= 2:
            found.append((node, keep))
    return found


def layout_x(row):
    """一行里每个控件的 x（减掉行自己所在 widget 的 x，统一到行的坐标系）。"""
    out = []
    host = row.parentWidget()
    base = host.x() if host is not None else 0
    for index in range(row.count()):
        item = row.itemAt(index)
        if item is None:
            continue
        widget = item.widget()
        if widget is None:
            inner = item.layout()
            widget = inner.parentWidget() if inner is not None else None
        if widget is not None:
            out.append(round(widget.x() - base, 1))
    return out


def bucket(values, tol=None):
    """一串 x 按容差归桶，返回 `[(代表值, 个数), …]`（代表值取那一桶的均值）。

    ⚠ 直接拿 `defaultdict` 当 key 不行：布局取整差个 1 px 就报成两桶，
    满屏「x 有 2 种：1×1, 0×1」全是这种。
    """
    tol = TOL if tol is None else tol
    out = []
    for value in sorted(values):
        for index, (rep, count) in enumerate(out):
            if abs(value - rep) <= tol:
                out[index] = ((rep * count + value) / (count + 1), count + 1)
                break
        else:
            out.append((value, 1))
    return out


def host_name(widget):
    """这一组挂在谁身上：往上找到第一个有名字的（`QWidget` 太没用了）。"""
    node = widget
    while node is not None:
        if type(node).__name__ not in ("QWidget", "QFrame", "QVBoxLayout", "QHBoxLayout"):
            return type(node).__name__
        node = node.parentWidget()
    return type(widget).__name__


def row_shape(row):
    """一行里成员类名的序列 —— 真表格每行的形状一样。

    ⚠ 只看第 0 个不够：总览页那三行 `ScreenAlert`、`ReviewBanner`、`PoolStrip`
    第 0 个全是 `QLabel`，一样会被归成一组。整个序列才分得开。
    """
    out = []
    for index in range(row.count()):
        item = row.itemAt(index)
        if item is None:
            continue
        widget = item.widget()
        if widget is None:
            inner = item.layout()
            widget = inner.parentWidget() if inner is not None else None
        out.append(type(widget).__name__ if widget is not None else "—")
    return tuple(out)


def check_group(container, rows):
    """一个组：逐位置比 x。返回 (列数, [不齐的位置])。

    ⚠ 只看 `x >= 0`：负数那几行是 `QScrollArea` 滚上去的、或者 `QStackedWidget`
    没选中那一页（整片是负偏移），不是真的列不齐。
    """
    xs = [[x for x in row if x >= -TOL] for row in (layout_x(row) for row in rows)]
    xs = [x for x in xs if x]
    if len(xs) < 2:
        return 0, []
    pairs = list(zip(xs, rows))
    # ① 成员数不一样就不是同一张表的行 —— 筛选栏那种上下两排、还有「整行一个容器、
    # 里面成员全从 0 开始」的，都在这儿排掉
    counts = defaultdict(int)
    for row, _layout in pairs:
        counts[len(row)] += 1
    same = max(counts, key=lambda k: counts[k])
    if counts[same] >= 2:
        pairs = [(row, layout) for row, layout in pairs if len(row) == same]
    # ② **成员类名的序列要一样**。壳里页面是「一坨卡片竖着排」，表格只是其中一部分：
    # 总览页那个 `QScrollArea` 里 8 行分别是 `ScreenAlert`×3、`ReviewBanner`、时间筛选条、
    # `PoolStrip`、6 个 `QFrame` 的等距条、2 个 `QWidget` —— 光看 x 全是假阳性。
    counts = defaultdict(int)
    for _row, layout in pairs:
        counts[row_shape(layout)] += 1
    if not counts:
        return 0, []
    same = max(counts, key=lambda k: counts[k])
    if counts[same] < 2:
        # 一行一种形状 —— 那不是表，是页面自己那几坨东西（录像页顶栏、筛选条、
        # 日期快捷按钮，三种形状各一行）
        return 0, []
    pairs = [(row, layout) for row, layout in pairs if row_shape(layout) == same]
    if len(pairs) < 2:
        return 0, []
    xs = [row for row, _layout in pairs]
    depth = max(len(x) for x in xs)
    bad = []
    for position in range(depth):
        values = [row[position] for row in xs if position < len(row)]
        if len(values) < 2:
            continue
        buckets = bucket(values)
        if len(buckets) < 2:
            continue
        # 得**多数压倒**才报：`79×1 122×1` 这种 1:1 多半是兄弟卡片 / 筛选栏上下两排，
        # 不是同一张表的行（每张卡片自己的第 0 个成员本来就在不同的位置）。
        # `0×4 23×1 203×1` 才是「4 行对齐、2 行跑偏」——真问题
        top = max(count for _rep, count in buckets)
        if top < 2 or top < len(buckets) - 1:
            continue
        bad.append({"col": position,
                    "spread": round(buckets[-1][0] - buckets[0][0], 1),
                    "x": [[round(rep, 1), count] for rep, count in buckets]})
    return depth, bad


def walk_scrolls(root):
    """页面里所有滚起来的内容区（`QScrollArea` 的 viewport、以及 `QStackedWidget` 选中的那一页）。"""
    out = []
    stack = [root]
    seen = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        out.append(node)
        for kid in node.findChildren(QWidget):
            stack.append(kid)
    return out


def page_scan(win, key):
    """一页：报 (组数, 不齐数, [明细])。"""
    show(key, win)
    roots = [win]
    for area in win.findChildren(QScrollArea):
        if visible(area):
            roots.append(area.viewport())
    for stack in win.findChildren(QStackedWidget):
        if visible(stack):
            roots.append(stack.currentWidget())
    seen = set()
    detail = []
    total = 0
    all_groups = []
    for root in roots:
        all_groups += groups_of(root)
    total = len(all_groups)
    for container, rows in all_groups:
            if id(container) in seen or not visible(container):
                continue
            seen.add(id(container))
            depth, bad = check_group(container, rows)
            total += 1
            if bad:
                detail.append({"host": host_name(container), "rows": len(rows), "cols": depth,
                               "bad": bad})
    return total, len(detail), detail


def selftest():
    """工具自己得证明报得出来 —— 造三种情形，前两种该报、第三种该不报。

    ⚠ 「九页全绿」有两种可能：真齐了，或者口径把真问题一起滤掉了。拿这个钉住。
    """
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget  # noqa: PLC0415

    def line(host, name_width):
        """一行「名字 + 局数 + 名次」，名字的宽度可指定 —— `LegendCard` 那个 bug 就是
        名字长短不一样把后面的列挤跑（探路者的「6」x=562、破坏者的 x=420）。"""
        row = QWidget(host)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        first = QLabel("寻血猎犬")
        first.setFixedWidth(name_width)
        lay.addWidget(first)
        lay.addWidget(QLabel("123"))
        lay.addWidget(QLabel("第 2 名"))
        return row

    # 四行：三行名字 100 宽、一行 130 宽。第 1 列就成 `100×3 130×1`，
    # 正好落在「多数压倒」那条上（3:1 该报）
    cases = (("四行都齐", [100, 100, 100, 100], False),
             ("一行宽 30", [100, 130, 100, 100], True),
             ("一行宽 1", [100, 101, 100, 100], False),
             ("四行都宽", [130, 130, 130, 130], False))
    worst = 0
    for name, widths, want_bad in cases:
        page = QWidget()
        box = QVBoxLayout(page)
        for width in widths:
            box.addWidget(line(page, width))
        page.resize(400, 200)
        page.show()
        for _ in range(30):
            QApplication.processEvents()
        groups = groups_of(page)
        bad = 0
        for container, run in groups:
            _depth, bads = check_group(container, run)
            bad += len(bads)
        got = bad > 0
        mark = "✅" if got == want_bad else "❌"
        if got != want_bad:
            worst += 1
        print(f"  {mark} {name:<10} {len(groups)} 个组  报 {bad} 处  期望{'报' if want_bad else '不报'}")
    print()
    print(f"自检 {'通过' if worst == 0 else f'{worst} 个不对'}")
    return 0 if worst == 0 else 1


def main():
    parser = argparse.ArgumentParser(description="逐页查表格列对不齐")
    parser.add_argument("--page", action="append", default=None,
                        help="只查这几页（可重复；缺省九页全查）")
    parser.add_argument("--db", default=None, help="数据库路径（缺省走 EVO_DATA_DIR）")
    parser.add_argument("--live", action="store_true", help="用维护者本机那份真库")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--selftest", action="store_true", help="造三种情形验证工具报得出来")
    args = parser.parse_args()
    if args.selftest:
        # 自检不建整窗（不用数据库），只要有个 QApplication
        hold = QApplication.instance() or QApplication([])
        del hold  # noqa: F841
        print("=== 自检 ===")
        return selftest()

    argv = []
    if args.live:
        argv += ["--db", str(Path(__file__).resolve().parents[1] / "data" / "evo.db")]
    elif args.db:
        argv += ["--db", args.db]
    elif (_ACCEPT / "evo.db").is_file():
        argv += ["--db", str(_ACCEPT / "evo.db")]

    app, win = build_window(argv)
    win.resize(1280, 900)
    win.show()
    for _ in range(160):
        QApplication.processEvents()

    keys = args.page or [key for key, _label in PAGES]
    report = {}
    for key in keys:
        try:
            total, bad, detail = page_scan(win, key)
        except Exception as error:  # noqa: BLE001 —— 一页坏了不连累别的
            total, bad, detail = 0, 0, [{"error": str(error)}]
        report[key] = {"groups": total, "misaligned": bad, "detail": detail}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    worst = 0
    for key in keys:
        got = report[key]
        if got["detail"] and "error" in got["detail"][0]:
            print(f"{key:<18} ⚠ {got['detail'][0]['error'][:60]}")
            continue
        flag = "✅" if not got["misaligned"] else f"⚠ {got['misaligned']} 处"
        worst = max(worst, got["misaligned"])
        print(f"{key:<18} {got['groups']:>3} 个组  {flag}")
        for one in got["detail"]:
            print(f"    {one['host']:<22} {one['rows']} 行 × {one['cols']} 列")
            for bad in one["bad"][:4]:
                where = " ".join(f"{rep:g}×{count}" for rep, count in bad["x"])
                print(f"        第 {bad['col']} 列  差 {bad['spread']:>6} px   {where}")
    print()
    print(f"最多 {worst} 处不齐")
    return 0 if worst == 0 else 1


if __name__ == "__main__":
    sys.exit(main())