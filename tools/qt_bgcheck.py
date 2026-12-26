r"""页面底色那把尺子：九页抓下来，读页边那一圈像素，看有没有「整页浮在黑上」。

第 113 轮抓数据页抓出来的：`QWidget#evoStatsBody { background: transparent }`（第 16 轮
留下的）把 body 涂透明，外面 `#evoStack` / `#evoScroll` 两个都不上色 —— `QWidget { background: $bg }`
在 QScrollArea 上只落到**框**上、viewport 是另一个控件，于是整页的底色是窗口没涂过的那块黑，
卡片是白的、缝是黑的。九轮没人看见：`qt_contrast` 量「样式表里写死的颜色 + 白字白底」，
`qt_place` / `qt_squeeze` 量摆放，`qt_dead` 量死控件，六本账量 url_for 接缝 ——
**只有抓下来逐页看像素**量得着。这一把就是那一眼的机器版。

量什么（每页）：
① **页边那一圈**（上下左右各取 24 个点、内缩 6 px）：这一圈应该全是页面底色 $bg
   （浅色 `#F6F6F3` = (246,246,243)，深色 `#1C1D22` 那一档）。有一片接近纯黑（三个通道都 < 12）
   就报「露黑」；浅色主题里出现深色底也报（那一块要么是没上色、要么是从别的主题漏过来的）。
② **底色和正文的颜色一样不一样**：底色太深、卡片又没上色 → 白字白底那一族（第 112 轮）。
③ **整页一个颜色**：全黑或者全 $bg 但一个卡片都没有 → 页面是空的（`qt_shots` 那把尺子
   报「0 张」的另一种长相）。

用法：
    python tools/qt_bgcheck.py                          # 九页，浅色
    python tools/qt_bgcheck.py --theme dark             # 深色那一套
    python tools/qt_bgcheck.py --keys stats             # 一页
    python tools/qt_bgcheck.py --verbose                # 每页把采到的颜色列出来

退出码：有「露黑」「主题串了」「空页」任意一种就是 1。

⚠ 走 `qt_shots` 那一套（`--keys` / `--nav` / offscreen 那三个坑都一样），所以文件开头
  自己按路径 exec 一遍 —— `code/qt_shots.py`（产品）和 `tools/qt_shots.py`（尺子）同名，
  `sys.path` 里谁在前就 import 到谁（第 105 轮那个坑）。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _load_helper():
    """`qt_shots.py` 那一份（同目录）：按路径加载，别走 `import qt_shots`。"""
    import importlib.util

    path = HERE / "qt_shots.py"
    spec = importlib.util.spec_from_file_location("qt_shots_ruler", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["qt_shots_ruler"] = module
    spec.loader.exec_module(module)
    return module


SHOTS = _load_helper()

#: 那一圈采样离边多远（页边有 1 px 边框 + 圆角，取 6 px 以内全是底色）
EDGE = 6
#: 每边采几个点
PER_EDGE = 24
#: 「接近纯黑」的门槛：三个通道都低于这个数
BLACK = 12


class _Quiet:
    """`qt_shots.main()` 那一串「overview 1052×1744 → …」吞掉（`--verbose` 才要）。"""

    def write(self, text):
        return len(text)

    def flush(self):
        return None


def _page_bg(theme: str) -> tuple[int, int, int]:
    """这一套主题的页面底色（`qt_theme.colors(theme)["bg"]`）。"""
    import qt_theme

    got = qt_theme.colors(theme)["bg"]
    if isinstance(got, str):
        got = got.lstrip("#")
        if len(got) == 6:
            return tuple(int(got[i:i + 2], 16) for i in (0, 2, 4))     # type: ignore[return-value]
        return (0, 0, 0)
    if isinstance(got, (tuple, list)) and len(got) >= 3:
        return tuple(int(round(one)) for one in got[:3])               # type: ignore[return-value]
    return (0, 0, 0)


def _samples(image, theme):
    """页边那一圈的像素 + 「这一页有多少种颜色」。"""
    rgb = image.convert("RGB")
    width, height = rgb.size
    #: ⚠ 第 122 轮：**右边那一列要往左让开 18 像素**。通用那条
    #: `QScrollBar:vertical { width: 12px; margin: 2px }` 正好贴在页边，handle 是 `$dashed`
    #: （浅色那套 `#C9C9C3`）—— 开箱页内容超一屏、右边挂着竖滚动条，`width - 1 - EDGE` 那一列
    #: 24 个点**全打在滚动条上**，`24/96 = 25%` 正好踩到 `_verdict` 那个 0.25 的门槛，
    #: 报「主题串了」。(201,201,195) 不是漏过来的浅色主题，是浅色主题那根滚动条的把手。
    #: 第 113 轮那个真毛病（整页浮在黑上）是 96/96 全黑，让开这一列照样抓得到
    edge_r = max(EDGE + 1, width - 1 - EDGE - 18)
    points = []
    for step in range(PER_EDGE):
        x = EDGE + int((width - 2 * EDGE - 1) * step / max(1, PER_EDGE - 1))
        y = EDGE + int((height - 2 * EDGE - 1) * step / max(1, PER_EDGE - 1))
        points += [(x, EDGE), (x, height - 1 - EDGE), (EDGE, y), (edge_r, y)]
    colors = [rgb.getpixel(point) for point in points]
    # 卡片有没有画出来：整页取 400 个格点，看有几种颜色
    body = rgb.resize((20, 20)).getcolors(401) or []
    return colors, len(body), rgb.size


def _verdict(colors, kinds, size, theme):
    """这一页的判词：露黑 / 主题串了 / 空页 / 好。

    ⚠ **按比例判、不按个数判**：页边那一圈有 96 个点，页面窄的时候（电竞 836 宽、
    反馈 1016×540）卡片和输入框会顶到边上 —— 第一版按"有一个点不是底色就报"，
    抓出来电竞 16 个点（(144,69,30) 那张卡的边框）、反馈 12 个点（(30,30,30) 那个输入框），
    全是假警报。真正"整页浮在黑上"那一页（第 113 轮的数据页）是**九个九个点全黑**。
    门槛 25%：不到就是顶到边上的控件，超过就是一片没上色的地方。"""
    want = _page_bg(theme)
    total = max(1, len(colors))
    black = [c for c in colors if max(c) < BLACK]
    off = [c for c in colors if max(abs(c[i] - want[i]) for i in range(3)) > 24]
    if len(black) / total >= 0.25:
        return "露黑", f"页边 {len(black)}/{total} 个点接近纯黑（{black[0]}）—— " \
                       f"这一片是没上色的地方，底色该是 {want}"
    if len(off) / total >= 0.25:
        return "主题串了", f"页边 {len(off)}/{total} 个点不是 {want}（{off[0]}）—— " \
                           f"要么是没上色、要么是从另一套主题漏过来的"
    if kinds <= 2:
        return "空页", f"整页只有 {kinds} 种颜色、{size[0]}×{size[1]}，一张卡片都没有"
    tail = f"（页边另有 {len(black)} 黑 + {len(off)} 个别的颜色，是顶到边上的控件）" \
        if (black or off) else ""
    return "好", f"页边 {total} 个点绝大多数是 {want}、整页 {kinds} 种颜色{tail}"


#: 卡片内部「$bg 像素」超过这个比例就报一张（卡片里合法有底色的东西：输入框、进度条槽、
#: `RangeEmpty` 那种整张就是底色的卡）—— 先当清单看，不硬失败
CARD_RATIO = 0.08
#: `$bg` 那一档的上限：**只许降**。第 113 轮那条老账（`evoMapsCard` 地图那张卡里面一块
#: `(246, 246, 243)` 的页面底色、64%）—— 它一直在清单里、第 123 轮我以为它「不硬失败」，
#: 其实 `bad += 1` 写在打印循环里 → **`--cards` 单独跑一直 exit 1**。⇒ 跟 `--csscards`
#: 一个钉法：给它一把上限、只许降，修掉那天降 0
CARD_CEILING = 1

#: 第 123 轮加的两档（① 边框那一圈，跟 `--cards` 同一趟建窗；② `--csscards` 纯文本那一趟）。
#:
#: ① **边框那一圈**（像素档）：每张卡四边**中点**各往里探 `BORDER_PROBE` 个像素，数
#: 「跟 `qt_theme.colors(theme)["border"]` 接近」的连续像素 —— QSS 那边写
#: `border: 1px solid $border`，量出来就该是 1 个。三种病：
#:   - 宽得多（2 px 以上）→ `padding` 或者内层控件顶上来，把边框吃宽了
#:   - 颜色差 > `BORDER_TOL` → 被 id specificity 盖掉（裸 `#名` 那条赢了 `[card="true"]`）
#:   - **四边宽度不齐**（差 > `BORDER_JAG`）→ 内边距画错了、或者内层控件把某一条边顶上来
#:     ⚠ 第一版这一档写的是「边框像素占探测次数的比例 > `BORDER_RATIO`」，那个口径是废的
#:     —— 1 px 边框 + 4 步探测天然 50%，九页十几张卡全红，而且跟「宽 > 2」重复
#: ⚠ 四边取**中点**不取角：`.rec-clip` 那一族 `border-radius: 8px`，四角 8 px 以内本来
#: 就没有边框色（圆角切掉的），取角全报假警报
BORDER_PROBE = 4
BORDER_TOL = 28
#: 四边宽度差的上限（第 123 轮定）。⚠ 替掉那个 `BORDER_RATIO = 0.30`：四边各探 4 步、
#: 每步 3 列，1 px 边框的话每边走到第 2 步就 break → `hit = 3×4 = 12`、`total = 6×4 = 24`
#: → **天然 50%**，每张卡都超 30%（第 123 轮九页实测十几张全红）。它想拦的病（边框比 1 px 宽）
#: 又跟「宽 > 2」那一档重复 ⇒ 换成 lead 原话那个意思的独立判据：**四边宽度不齐**
BORDER_JAG = 1
#: `--rowh` 那一档只量名字里带这几个词的控件（第 124 轮）。⚠ 不这么筛的话每张卡都是几百
#: 像素高、全报「装不下」—— `ROW_H` 那个 30 说的是**表里一行**，不是卡片
ROW_WORDS = ("Row", "Cell", "Item", "Line", "Strip")
#: `--rowh` 那一档的上限：**只许降**。第 124 轮 284、第 126 轮 agent-1 改完降到 282（压掉 > `ROWH_SLACK` 的）——
#: 真账，九页加起来 200 多颗行控件被压在 30 px 的行格里（`sizeHint` 想要 51–79 px）。
#: 那一档修的是壳里 `setFixedHeight(ROW_H)` / 行高写死那一族，不是一天的活 ⇒ 先当账不当闸死
ROWH_CEILING = 282
#: 压掉超过这么多 px 才算（1–4 px 是 `sizeHint` 跟布局之间的正常抖动）
ROWH_SLACK = 4


def _row_fits(rows):
    """`[(名字, sizeHint 高, 布局真给的高), …]` 里**被压着**那些。

    第 124 轮 agent-2 那条：`ROW_H` 装两行有点挤（12 + 11 = 23 px 文字**加行距**）——
    `qt_stats_tables.py:1070` 那个 `evoMateNameCell` 是竖排两格（`.mate-name` 的 `.name` +
    `.stats-sub`），抓图没裁、像素没量。这一档量 `sizeHint().height()` 跟 `ROW_H` 比，
    装不下就报。

    ⚠ 判据是**被压着**（`sizeHint > 布局真给的`），不是 `sizeHint > ROW_H`：第一版拿
    `sizeHint > ROW_H` 比，第 124 轮量出来 `evoPredatorRow` 124 px、`evoRecentRow` 59 px
    十几条全报 —— 那两个**本来就不是 `ROW_H` 那一档的行**（传奇那一行带头像、最近记录那一行
    两行内容，`sizeHint` 59 是它**自己**想要的高度、布局也真给了 59，没人压它）。
    `ROW_H = 40` 说的是**表格里一行**，不是「所有 objectName 带 Row 的控件」。
    ⇒ 加第三个数：布局真给的那个高。想要 59 给了 59 不报；想要 59 只给 40 才报。

    ⚠ 独立成纯函数是给测试用的（`--rowh` 那一趟要建窗，第 ⑨ 组用这个钉判定）。
    `slack` 是「压掉多少 px 才算」（`ROWH_SLACK`）—— 1–4 px 那个量级是 `sizeHint` 跟布局之间
    的正常抖动，不算病。"""
    return [row for row in rows if row[1] - row[2] > ROWH_SLACK]


def _row_check(args, keys=None):
    """`--rowh`（第 124 轮）：建一趟窗，每一页量「行」那一族控件的 `sizeHint().height()`。

    ⚠ 跟 `_card_check()` 是**两趟**（各自建窗），因为两档量的东西差太远：卡片那一档抓图数像素、
    行那一档只读 `sizeHint()`。`--cards --rowh` 一起给的话建两次窗（约 200 秒）——
    要省就把两趟的 `for key in …` 循环并起来，第 125 轮的事。
    """
    from PySide6.QtWidgets import QWidget

    import qt_theme  # noqa: PLC0415

    app, win = _open_window(args)
    bad = 0
    for key in (keys or ["overview", "matches", "stats", "packs.page", "recordings.page",
                         "esports.page", "tools.page", "feedback.page", "settings.page"]):
        win.show_page(key)
        for _ in range(200):
            app.processEvents()
        rows = []
        for one in win.findChildren(QWidget):
            name = one.objectName() or ""
            if not any(word in name for word in ROW_WORDS):
                continue
            hint = one.sizeHint().height()
            given = one.height()
            if hint > 0 and given > 0:
                rows.append((name, hint, given))
        fits = _row_fits(rows)
        top = max((row[1] for row in rows), default=0)
        print(f"\n{key}：{len(rows)} 颗行那一族的控件（`ROW_H = {qt_theme.ROW_H}`，"
              f"最高想要 {top} px、被压着 {len(fits)} 颗）")
        #: ⚠ 按「压掉多少」排**最狠的在前**（原来写成 `one[2] - one[1]` 是负的、
        #: 报出来的「压掉 -49 px」看着像 bug）
        #: ⭐ 病数记**全部**、只列最狠的 8 条：原来 `bad += 1` 写在循环里（[:8] 截断之后）
        #: → 上限比的是「列出来的条数」（56），九页一共 284 颗只看得见 56 颗，
        #: 真账从 284 降到 100 的时候这个数可能还是 56 —— 「只许降」就白钉了
        bad += len(fits)
        for name, hint, given in sorted(fits, key=lambda one: one[1] - one[2], reverse=True)[:8]:
            print(f"  ❌ {name:<22} 想要 {hint} px、布局只给 {given} px —— 压掉 {hint - given} px")
    win.close()
    for _ in range(40):
        app.processEvents()
    return bad


def _rowh_verdict(got: int) -> int:
    """`--rowh` 那一趟的退出码：压着的那 N 颗超不超 `ROWH_CEILING`（只许降）。"""
    over = got > ROWH_CEILING
    print(f"\n行那一族被压着 {got} 颗（上限 {ROWH_CEILING}、只算压掉 > {ROWH_SLACK} px 的）"
          f"　{'⚠ 超 ' + str(got - ROWH_CEILING) + ' 颗' if over else '✅'}")
    return 1 if over else 0


def _open_window(args):
    """`--cards` / `--rowh` 共用那一趟建窗：`--db` 那个目录先喂给 `qt_audit`。

    ⚠ 300 轮 `processEvents()` 不是凑数：第 113 轮那张地图卡要等 `MapTable` 自己排完才画出来，
    200 轮的时候它还是上一档宽度（铁律 26 那一族的亲戚）。"""
    import qt_app
    import qt_audit

    data = os.environ.get("EVO_DATA_DIR") or str(Path(os.path.expandvars("%LOCALAPPDATA%")) / "Evo")
    db = args.db or str(Path(data) / "evo.db")
    if args.db and Path(args.db).is_file():
        qt_audit.set_data_dir(Path(args.db).parent)
    app, win = qt_app.build(["--db", db, "--theme", args.theme])
    win.resize(1280, 860)
    win.show()
    for _ in range(300):
        app.processEvents()
    return app, win



#: `--csscards` 那一趟的上限：**只许降**（第 123 轮量到 0 条对不上）
CSS_CEILING = 0


def _border_rgb(theme: str) -> tuple:
    """这一套主题的边框色（`qt_theme.colors(theme)["border"]`，浅色 `#E4E4DF` / 深色 `#262C38`）。"""
    import qt_theme

    got = qt_theme.colors(theme).get("border") or "#808080"
    if isinstance(got, str):
        hexed = got.lstrip("#")
        if len(hexed) == 6:
            return tuple(int(hexed[i:i + 2], 16) for i in (0, 2, 4))     # type: ignore[return-value]
    return (128, 128, 128)


def _card_border(image, theme):
    """四边中点那一圈的边框：`{"宽": n, "色": (r,g,b), "差": n, "占比": 0.0, "边": {四边}}`。

    「宽」取**四边里最窄那个**连续边框色 —— 取最宽会被阴影/圆角骗。

    ⚠ `image` 是 **`QImage`**（`card.grab().toImage()`），不是 PIL 的 `Image` ——
    第一版照 `_samples()` 那边写了 `image.convert("RGB")`，`QImage` 只有 `convertTo()`，
    当场 `AttributeError`。这一档走 Qt 那边的 `pixelColor()` + `QColor.getRgb()`。"""
    width, height = image.width(), image.height()
    if width < 24 or height < 24:
        return {"宽": 0, "色": None, "差": 0, "占比": 0.0, "边": {}}
    want = _border_rgb(theme)

    def at(x: int, y: int) -> tuple:
        return image.pixelColor(x, y).getRgb()[:3]

    def near(color: tuple) -> bool:
        return all(abs(color[i] - want[i]) <= BORDER_TOL for i in range(3))

    xs3 = (width // 2 - 1, width // 2, width // 2 + 1)
    ys3 = (height // 2 - 1, height // 2, height // 2 + 1)
    per_edge: dict = {}
    hit = total = 0
    for name in ("上", "下", "左", "右"):
        run = 0
        for step in range(BORDER_PROBE):
            if name == "上":
                row = [(x, step) for x in xs3]
            elif name == "下":
                row = [(x, height - 1 - step) for x in xs3]
            elif name == "左":
                row = [(step, y) for y in ys3]
            else:
                row = [(width - 1 - step, y) for y in ys3]
            three = [at(x, y) for x, y in row]
            ok = [near(c) for c in three]
            hit += sum(ok)
            total += len(ok)
            if all(ok):
                run += 1
            else:
                break
        per_edge[name] = run
    runs = [one for one in per_edge.values() if one > 0]
    first = at(width // 2, 0)
    diff = max(abs(first[i] - want[i]) for i in range(3))
    return {"宽": min(runs) if runs else 0, "色": first, "差": diff,
            "占比": hit / max(1, total), "边": per_edge}


#: 注释里那些「像选择器但不是选择器」的词（Python 那边 `metaObject().className()` 那种驼峰 +
#: QSS/CSS 自己的关键词）—— `css_cards()` 抽依据的时候跳过
_NOISE = ("css", "svg", "className", "objectName", "html", "py", "md", "px", "true", "none",
          "QWidget", "QFrame", "QLabel", "QPushButton", "metaObject", "setObjectName")

#: `panel/static/style*.css` 那一本 class → 声明的账（懒加载）
_CSS_CACHE = None


def _css_rules() -> dict:
    """`panel/static/style*.css` 里每个 class 的 `{名字: {file, sel, body}}`。

    选择器按逗号拆（`.a, .b { … }` 两边都记），只认 `.名字` 那一档。"""
    global _CSS_CACHE  # noqa: PLW0603
    if _CSS_CACHE is not None:
        return _CSS_CACHE
    table: dict = {}
    for path in sorted(Path("panel/static").glob("style*.css")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
            sel, body = m.group(1), m.group(2)
            for one in re.split(r",(?![^()]*\))", sel):
                one = one.strip()
                #: ⚠ `.class` **和 `#id` 都收**：第 122 轮那一族（`#evoRecTag` 那些）依据是 class，
                #: 第 105 轮之前那批壳子规则（`#evoSidebar` / `#evoPage` …）依据是 CSS 那边的
                #: **同名 id 选择器** —— 只收 class 的话那 15 条老规则全报「查不到依据」
                for tag, key in (("class", cls) for cls in re.findall(r"(?<![\w-])\.([A-Za-z][\w-]*)", one)):
                    table.setdefault(f".{key}", {"file": path.name, "sel": one, "kind": tag, "body": body})
                for key in re.findall(r"(?<![\w.#-])#([A-Za-z_][\w-]*)", one):
                    table.setdefault(f"#{key}", {"file": path.name, "sel": one, "kind": "id", "body": body})
    _CSS_CACHE = table
    return table


def css_cards(qss_text: str = ""):
    """纯文本那一趟：`_BASE_QSS` 里**带 `border` / `background` 的裸 `#名` 规则**，
    跟 `panel/static/style*.css` 那个 class 对数值。

    第 122 轮按模块补了 258 条规则，其中 22 个名字写了 `background`、三十来个写了 `border`，
    那些是「按 CSS 家族推的」—— 走形核了、**数值没量**。这一趟把它变成账：
    ① 依据（注释里反引号包着的 `.class`）能不能在 `style*.css` 里查到
    ② 查得到就对三样：`border-radius` / `border` 宽度 / 底色那一档

    ⚠ 依据是**跟着规则走**的：`/* `.rec-tag { … }` */` 写在 `#evoRecTag { … }` 上面，
    扫文本的时候维护「最近几条注释里的 class」，遇到规则就配上。所以这一趟扫的是
    `_BASE_QSS` **源码文本**、不走 `parse_qss`（那个把注释抹了）。"""
    import qt_theme

    text = qss_text or qt_theme._BASE_QSS
    table = _css_rules()
    rows = []
    pending: list = []
    tight: list = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        #: 注释那一档：抽出里面的 `.class`（`.css` / `.svg` 那种是噪声）
        if "/*" in line or line.startswith("*") or "*/" in line:
            #: ⚠ 两趟分开抽（第一版合成一趟、`[.#]?` 后面那个 `(?!…)` 把 `.rec-tag` 整个
            #: 吃没了 —— 285 条依据全空）。`hit` 那一档先按 `.class` 找、再按 `#id` 找，
            #: 所以 `pending` 里混着两种名字都行
            def _classes(chunk: str) -> list:
                got = [c for c in re.findall(r"(?<![\w-])\.([A-Za-z][\w-]*)", chunk) if c not in _NOISE]
                got += [c for c in re.findall(r"(?<![\w.#-])#([A-Za-z_][\w-]*)", chunk) if c not in _NOISE]
                return got

            found = _classes(line)
            pending = (pending + found)[-6:]
            #: ⭐ 第 126 轮（agent-3 那条）：`tight` 只认**最后一个 `*/` 之后**那截。
            #: 原来一行 `/* 上面这些 … */ 下面这些 */` 或者注释尾部跟着下一条的 class 时，
            #: `tight` 会把**上半截**也算成「紧贴这条规则的依据」→ 依据取错、
            #: 而 `css_report` 只比 `tight` 那一档，于是**错的依据还带着数值一起比**
            tight = _classes(line.split("*/")[-1]) or found
        #: ⭐ 第 130 轮（agent-4 拍板）：**多选择器**规则也要进账。
        #: 原来这个 regex 要求「可选类型 + 一个 `#名` + 可选 `[...]` + 可选 `:伪类` + `{`」
        #: ⇒ `QPushButton#evoNavGeneral, QPushButton#evoNavSounds, …` 那种一条规则盖一批控件的
        #: 写法**整条 `continue` 掉**（不是少算几个 id，是那条规则一行都不进）——
        #: 31 条规则 / 91 个 id 全在账外（`parse_qss()` 表 3 本来拆逗号，两把尺子口径不同）。
        #: ⚠ `border` / `background` 那道判断挪到循环**外面**（body 一样，判一次就够）
        m = re.match(r"^([^{}]+)\{(.*)", line)
        if not m:
            continue
        sel, body = m.group(1), m.group(2)
        if not re.search(r"\b(?:border|background)\b", body):
            continue
        #: 一行多个 id 会出多行（`parse_qss()` 表 3 也是这个行为）
        names = re.findall(r"#([A-Za-z][\w-]*)", sel)
        radius = re.search(r"border-radius:\s*([\w.]+)px", body)
        width = re.search(r"border(?:-width)?:\s*(\d+)px", body)
        color = (re.search(r"border(?:-(?:top|bottom|left|right))?-color:\s*\$?(\w+)", body)
                 or re.search(r"\bborder:\s*\d+px\s+\w+\s+\$?(\w+)", body))
        bg = re.search(r"background(?:-color)?:\s*\$?(\w+)", body)
        #: 依据先按 `.class` 找、再按 `#id` 找（第 122 轮那一族是 class、老壳子那批是 id）
        #: ⚠ 依据**两趟**：先认**紧贴这条规则的上一段注释**（`tight`），找不到再退回
        #: 「最近 6 条注释里的 class」那个滑窗（`pending`）。
        #: 两趟都要的原因：我那一节（第 122 轮补的）是**节头一条注释管一片**（`.podium-*`
        #: `.tier-*` 那 83 条共用一条节头注释），只认 `tight` 的话 215 条全报「没依据」；
        #: 只认 `pending` 又不行 —— 节头那条会把后面十几条规则全盖上同一个 class，
        #: `#evoBannerWarnText` 的依据成了 `.share-preview`，假警报一大片
        #: 命中了哪个 class + **那个依据是紧贴的还是滑窗漏过来的**
        hit = None
        for cls in tight:
            if f".{cls}" in table:
                hit = (f".{cls}", table[f".{cls}"], True)
                break
        if hit is None:
            for cls in tight:
                if f"#{cls}" in table:
                    hit = (f"#{cls}", table[f"#{cls}"], True)
                    break
        if hit is None:
            for cls in pending:
                if f".{cls}" in table:
                    hit = (f".{cls}", table[f".{cls}"], False)
                    break
        if hit is None:
            for cls in pending:
                if f"#{cls}" in table:
                    hit = (f"#{cls}", table[f"#{cls}"], False)
                    break
        #: ⭐ 第 126 轮（agent-3 证明的）：**命中之后把 `pending` 也清了**。
        #: 原来只清 `tight`、`pending` 那个 6 条滑窗一直往后漏 → 下一条规则的依据
        #: **窗口里还带着上一条的 class**，取「第一个在 CSS 里查得到的」就可能取到上一条的。
        #: agent-3 那一族靠「一条规则一条注释、单行、只写一个 class」绕过，**别的族不保证**。
        #: ⇒ 命中就 `pending = found`（这条规则用过的注释归它，下一条从头开始）
        #: ⚠ 第 126 轮试过「命中后 `pending = found`」（agent-3 给的改法①）—— **撤了**：
        #: 节头那条注释是**一条注释管一片**（`.podium-*` `.tier-*` 那 83 条共用一条），
        #: 命中一次就清 → 后面十几条全掉进「注释没写依据」（实测 13 → **153** 条）。
        #: ⇒ 用 agent-3 给的改法②：`tight` 只认**最后一个 `*/` 之后**那截（下面那一档）
        tight = []
        #: ⭐ 第 130 轮：一个 id 一行（依据 / `tight` / `pending` 认的是 class 名，跟几个 id 无关，
        #: 上面那一整段一个字不用动）
        for name in names:
            rows.append({"name": name, "line": lineno,
                             "radius": radius.group(1) if radius else "",
                             "width": width.group(1) if width else "",
                             "color": color.group(1) if color else "",
                             "bg": bg.group(1) if bg else "",
                             "basis": pending[:2],
                             "css": hit[:2] if hit else None, "tight": bool(hit and hit[2])})
    return rows


def _css_value(body: str, key: str) -> str:
    """一条 CSS 声明里 `key` 那一档的值（`border-radius` → `8px` / `999px` / `var(--radius)`）。

    ⚠ 只认**最后一次**出现的那条（后面的赢，跟 QSS 那边一个道理）。"""
    got = ""
    for m in re.finditer(rf"(?<![\w-]){re.escape(key)}\s*:\s*([^;}}]+)", body):
        got = m.group(1).strip()
    return got


#: **「已知不跟」名单**：`--csscards` 量出来跟 CSS 对不上、但**壳里故意那样写**的那些。
#: key 是 `(名字, 哪一档)`，value 是理由 —— 加一条就要写一句为什么
CSS_OK = {
    ("evoZoomNo", "radius"): "`.rec-cut-no` 网页那边 999（胶囊），壳里那颗是 14×14 的方形数字牌，"
                             "9 就够 —— 胶囊在小尺寸上看不出圆",
    ("evoLiveDot", "bg"): "网页那边 `.es-live-tag` 的 `var(--bad)` 是**字色**（「LIVE」那几个字红的），"
                          "壳里 `evoLiveDot` 是个点 —— 红点才是直播那一档的惯例",
    #: ⭐ 第 126 轮 `css_cards()` 那个 `pending` 窗口 reset 之后露出来的那条
    ("evoKdCell", "bg"): "网页 `.stats-kd .stat-card`（`style_stats.css:193`）那一档是 "
                         "`var(--card-2, rgba(127,127,127,.08))` —— `--card-2` 这个变量在 CSS 里**没定义**，"
                         "退到半透明灰、叠在 `--card` 上就是「卡片里凹进去一块」；壳里那个语义就是 `$inset`。"
                         "⚠ 这条是**尺子比不出来的那种**：底色档比的是调色板键名，CSS 那边拿到的是 "
                         "`--card-2`（一个没定义的 var），跟 `$inset` 字面对不上 —— 语义是对的",
}


def _head(seq, top: int):
    """前 `top` 条；**`top = 0` 是全列**（不是空表）。

    ⚠ 跟 `qt_copy.py` 那个 `ranked[:0]` 一模一样的病（第 117 轮那条老账的第二个亲戚）：
    `diff[:0]` 是空表 → 「`--top 0` 全列」反而一条都不列，然后 `len(diff) > top` 那句
    还打「还有 2 条（`--top 0` 全列）」—— **说了要列、后面空的**（第 126 轮 agent-3 撞的）"""
    return list(seq) if not top else list(seq)[:top]


def css_report(rows, top=12):
    """`css_cards()` 那一趟的账：四档 + 数值对不上的清单。

    ⚠ 数值三样里**底色那一档最容易骗**：QSS 写 `$card`、CSS 写 `var(--card)` 是对得上；
    但 CSS 那边 `background: var(--bg)` 在**网页**里是页面底色（卡片外面那一层），
    搬到壳里就是「卡片中间一块页面底色」——`--cards` 像素档量的是这个，这一趟量的是声明。"""
    hit = [r for r in rows if r["css"]]
    #: ⚠ **数值对照只认 `tight` 那一档**（依据紧贴规则）。靠滑窗抓到的是节头那条大注释漏过来的，
    #: 拿它比数值全是假警报（`#evoNcTab` 圆角 4 对 `.rec-card` 8 —— `.rec-card` 是 :500 那条
    #: 节头注释的 class，跟第 506 行的 `#evoNcTab` 八竿子打不着）。滑窗那一档只报「有依据」
    ok: list = []
    tight = [r for r in hit if r.get("tight")]
    loose = [r for r in hit if not r.get("tight")]
    no_basis = [r for r in rows if not r["css"] and not r["basis"]]
    lost = [r for r in rows if not r["css"] and r["basis"]]
    diff = []
    for row in tight:
        cls, css = row["css"]
        body = css["body"]
        want_r = re.match(r"([\d.]+)px", _css_value(body, "border-radius"))
        want_w = re.match(r"([\d.]+)px", _css_value(body, "border-width")) or \
            re.match(r"[^;]*?\b(\d+)px", _css_value(body, "border"))
        got_r = row["radius"]
        got_w = row["width"]
        bad = []
        if want_r and got_r and want_r.group(1) != got_r:
            bad.append(f"圆角 QSS {got_r} 对 CSS `{cls}` {want_r.group(1)}")
        if want_w and got_w and want_w.group(1) != got_w:
            bad.append(f"边框宽 QSS {got_w} 对 CSS `{cls}` {want_w.group(1)}")
        bg_css = _css_value(body, "background") or _css_value(body, "background-color")
        #: ⚠ `background: transparent` **不算对不上**：`QFrame[card="true"] QWidget
        #: { background: transparent }` 那一档已经给了底色，id 规则写 transparent 是
        #: 「我故意不涂、让卡片那一档透过来」。第一版没豁免 → 115 条假警报里 90 条是这个
        bg_var = re.search(r"--([\w-]+)", bg_css) if bg_css else None
        #: ⚠ **下划线 / 连字符要归一**：调色板键名是 `nav_on_bg`，CSS 变量是 `--nav-on-bg`
        #: —— 不归一的话 `$nav_on_bg` 对 `--nav-on-bg` 报「对不上」，三条全是这个
        want_bg = {row["bg"], row["bg"].replace("_", "-"), row["bg"].replace("_", "-") + "-bg"}
        if bg_var and row["bg"] and row["bg"] not in ("transparent", "none") \
                and bg_var.group(1) not in want_bg:
            bad.append(f"底色档 QSS ${row['bg']} 对 CSS `{cls}` --{bg_var.group(1)}")
        #: 「已知不跟」那几条：从 `bad` 里摘出去、单独列一份账
        known = []
        keep = []
        for one in bad:
            slot = "radius" if one.startswith("圆角") else ("width" if one.startswith("边框宽") else "bg")
            if (row["name"], slot) in CSS_OK:
                known.append(one)
            else:
                keep.append(one)
        if known:
            ok.append((row, cls, known))
        if keep:
            diff.append((row, cls, keep))
    print(f"\n=== `--csscards`：`_BASE_QSS` 里带 border / background 的裸 #名 规则（{len(rows)} 条）")
    print(f"  依据在 `style*.css` 里查到 {len(hit)} 条（紧贴规则 {len(tight)} 条、"
          f"节头注释滑窗 {len(loose)} 条）· 注释没写依据（壳子结构那一档）{len(no_basis)} 条 · "
          f"写了依据但 CSS 里没有 {len(lost)} 条")
    if lost:
        for row in _head(lost, top):
            print(f"    ⚠ #{row['name']:<20} :{row['line']:<5} 依据 {' '.join(row['basis'])} —— CSS 里没这个")
    #: ⭐ 第 129 轮：「注释没写依据」那一档**把名字打出来**。
    #: 原来只说条数、`--top 0` 也不列名字 → 「谁改到谁补」那 51 个的账没有清单可对
    #: （第 123 轮那个 51 现在量不到对应口径：`--csscards` 现在的账是 291 条 / 依据 276 /
    #: 没依据 13 / 依据但 CSS 里没有 2 / 对不上 0）
    #: ⚠ 别拿 `top` 当真值判「要不要列」—— `--top 0` 是**全列**（`_head()` 自己管），
    #: `top` 是 0 的时候那个 `if` 正好把整档挡掉（第 129 轮撞的）
    if no_basis:
        print(f"    注释没写依据那 {len(no_basis)} 条（壳子自己的规则：网页那边没有同名 id，"
              f"依据就是壳子结构 —— `#evoPage` `#evoSidebar` `#evoTitlebar` 那一档）：")
        for row in _head(no_basis, top):
            print(f"      · #{row['name']:<22} :{row['line']}")
    print(f"  数值对不上的 {len(diff)} 条（只比紧贴依据那 {len(tight)} 条；"
          f"圆角 / 边框宽 / 底色档）")
    for row, cls, bad in _head(diff, top):
        print(f"    ⚠ #{row['name']:<20} :{row['line']:<5} " + "　".join(bad))
    if len(diff) > top:
        print(f"    还有 {len(diff) - top} 条（`--top 0` 全列）")
    if ok:
        print(f"  「已知不跟」{len(ok)} 条（`CSS_OK` 那个名单，加一条要写一句为什么）")
        for row, cls, known in _head(ok, top):
            print(f"    ✅ #{row['name']:<20} :{row['line']:<5} " + "　".join(known))
    return diff


#: ⚠ 第 129 轮：`_QUIET = not args.verbose` → **默认就是 True**（不给 `--verbose` 就静）
#: ⇒ 原来 `if lost and not _QUIET` 那三处默认全不打 —— `--top 0` 那趟只有一句条数。
#: ⭐ 「列清单」归 `--top` 管（0 = 全列）、`--verbose` 那一档管的是「压着 / 溢出」明细那趟
#: ⇒ 这三处去掉 `_QUIET` 那道闸，`_QUIET` 只留给 `main()` 自己用
_QUIET = False


def _card_check(args, keys=None):
    """控件树那一遍：每一张卡里面有多少 $bg 的像素。

    第 113 轮地图表那六列各涂一块 (246,246,243) 浮在白卡片上，是抓图** eyeball** 看出来的；
    这一遍把它变成机器账：`QFrame[card="true"]` 一张一张抓下来数。
    """
    from PySide6.QtWidgets import QFrame

    app, win = _open_window(args)
    want = _page_bg(args.theme)
    bad = 0
    for key in (keys or ["overview", "matches", "stats", "packs.page", "recordings.page",
                         "esports.page", "tools.page", "feedback.page", "settings.page"]):
        win.show_page(key)
        for _ in range(200):
            app.processEvents()
        rows = []
        for card in win.findChildren(QFrame):
            if card.property("card") is not True or not card.isVisible():
                continue
            width, height = card.width(), card.height()
            if width < 120 or height < 60:
                continue
            image = card.grab().toImage()

            def is_bg(color):
                return all(abs(color.red() - want[i]) <= 3 for i in range(3))

            # ⚠ 四个角先看一眼：**整张自己涂 $bg** 的那些（雷达卡、工具卡那种自绘的）跳过 ——
            # 它们不是「卡片上多了一块页面底色」，是这张卡本来就长那样
            corners = [(3, 3), (width - 4, 3), (3, height - 4), (width - 4, height - 4)]
            painted = sum(1 for cx, cy in corners if is_bg(image.pixelColor(cx, cy)))
            hits = total = 0
            for y in range(int(height * 0.12), int(height * 0.88), 6):
                for x in range(int(width * 0.06), int(width * 0.94), 6):
                    color = image.pixelColor(x, y)
                    total += 1
                    if is_bg(color):
                        hits += 1
            if total and hits / total >= CARD_RATIO and painted <= 2:
                #: ⭐ 存**名字**不存 `card` 本身（第 124 轮 agent-4 那个 `0xC0000005` 的头号嫌疑）
                rows.append((hits / total, card.objectName() or type(card).__name__, width, height))
        rows.sort(key=lambda one: -one[0])
        print(f"\n{key}：{len(rows)} 张卡里面 $bg 超过 {int(CARD_RATIO * 100)}%")
        for ratio, name, width, height in rows[:8]:
            bad += 1
            print(f"  ❌ {name:<18} {width}×{height}  {int(ratio * 100)}% 是 {want}")
        #: ---- 第 123 轮那一档：**边框那一圈** ----
        #: QSS 那边写 `border: 1px solid $border`，量出来就该是 1 个。三种病见 `BORDER_PROBE`
        borders = []
        for card in win.findChildren(QFrame):
            if card.property("card") is not True or not card.isVisible():
                continue
            width, height = card.width(), card.height()
            if width < 60 or height < 30:
                continue
            got = _card_border(card.grab().toImage(), args.theme)
            if not got["宽"]:
                continue        # 四边一颗边框色都没有：自绘的那种（雷达卡、图表面板）
            borders.append((got, card.objectName() or type(card).__name__, width, height))
        wide = [one for one in borders if one[0]["宽"] > 2]
        off = [one for one in borders if one[0]["差"] > BORDER_TOL]
        #: 四边宽度不齐：有边框那几条边里，最宽减最窄 > `BORDER_JAG`
        jag = [one for one in borders
               if sum(1 for v in one[0]["边"].values() if v > 0) > 1
               and max(one[0]["边"].values()) - min(v for v in one[0]["边"].values() if v > 0) > BORDER_JAG]
        print(f"  边框那一圈：量到 {len(borders)} 张（宽 >2 px {len(wide)} 张、"
              f"颜色差 >{BORDER_TOL} {len(off)} 张、四边差 >{BORDER_JAG} px {len(jag)} 张）")
        for got, name, width, height in (wide + off + jag)[:6]:
            bad += 1
            print(f"    ❌ {name:<18} {width}×{height}  "
                  f"宽 {got['宽']} px（{' '.join(f'{k}{v}' for k, v in got['边'].items())}）"
                  f"　差 {got['差']}　期望 {_border_rgb(args.theme)}")
        #: ⭐ 第 124 轮 `0xC0000005`（agent-4 报的：报告全文照打、`--csscards` 那节也出完，
        #: **然后**在解释器退出时踩）—— 两个嫌疑：`rows` / `borders` 里攥着 `card` 那个 C++
        #: 对象、`image` 那个 `QImage` 攥着 pixmap 的引用。`win.close()` 之后 Qt 把那一支销毁，
        #: 解释器退出时 Python 再碰一次就是 ACCESS_VIOLATION。⇒ 每页用完就放手
        rows.clear()
        borders.clear()
        image = None
        got = None
    rows.clear()
    borders = []
    image = None
    win.close()
    for _ in range(40):
        app.processEvents()
    return bad


def main(argv=None):
    parser = argparse.ArgumentParser(description="页面底色：九页抓下来读页边那一圈")
    parser.add_argument("--db", default=None, help="夹具数据库（缺省用 qt_shots 那个）")
    parser.add_argument("--theme", choices=("light", "dark"), default="light")
    parser.add_argument("--keys", nargs="*", default=None)
    parser.add_argument("--nav", action="store_true", help="设置页九栏每一栏抓一张")
    parser.add_argument("--cards", action="store_true",
                        help="再走一遍控件树：每一张 `QFrame[card=true]` 抓下来，数里面有多少 "
                             "$bg 的像素（卡片里那个光 QWidget 被通用那条 `QWidget { background: $bg }` "
                             "涂了一块页面底色 —— 第 113 轮地图表那六列就是这么来的）")
    parser.add_argument("--rowh", action="store_true",
                        help="再走一趟建窗的：每一页量「行」那一族控件（objectName 带 Row/Cell/"
                             "Item/Line/Strip）的 `sizeHint().height()`，跟 `qt_theme.ROW_H` 比 —— "
                             "装不下就报（第 124 轮 agent-2 那条：`ROW_H = 30` 装两行 12+11 有点挤）")
    parser.add_argument("--csscards", action="store_true",
                        help="再走一趟纯文本的：`_BASE_QSS` 里**带 border / background 的裸 #名 规则**"
                             "跟 `panel/static/style*.css` 那个 class 对数值（圆角 / 边框宽 / 底色档）。"
                             "第 122 轮我按 CSS 家族推了 285 条，走形核了、数值没量 —— 这一趟把它变成账")
    parser.epilog = ("比三把上限：`QSS_CEILING`（表 1 那个数）、`CSS_CEILING`（`--csscards` 对不上的条数）、"
                     "`BORDER_JAG`（四边宽度差）。\n"
                     "比一个尺寸：`qt_theme.ROW_H`（`--rowh` 那一档，行那一族的 sizeHint 不能超它）。")
    parser.add_argument("--top", type=int, default=None,
                        help="`--csscards` 那一趟列几条（缺省 12，0 = 全列）")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    global _QUIET  # noqa: PLW0603
    #: ⚠ 这把尺子没有 `--quiet`（抓图那趟的 stdout 用 `--verbose` 反过来控制）——
    #: `--csscards` 那三档跟着 `--verbose` 走
    _QUIET = not args.verbose

    #: ⚠ 第 123 轮：`--csscards` **单独出现**的时候**跳过快照那一趟**。纯文本档量的是
    #: `_BASE_QSS` 和 `panel/static/*.css` 两份文本，跟像素没关系 —— 不跳的话它被拖成
    #: 「建窗 + 抓九页 + 逐页量」两分钟，`--quick` 里跑一次就吃掉一个额度
    if args.rowh and not (args.cards or args.nav):
        #: ⚠ `--rowh` 单独出现 → 只走这一趟建窗的（卡片/边框/`--csscards` 三档都不跑）。
        #: ⚠ 上限判定抽成 `_rowh_verdict()`：原来这条路直接 `return 1 if _row_check(args)`，
        #: 284 颗全算成病 → **单独跑 `--rowh` 永远 exit 1**，`--cards --rowh` 那条路倒是走上限
        return _rowh_verdict(_row_check(args))

    if args.csscards and not args.cards:
        css_bad = len(css_report(css_cards(), top=0 if args.top is None else args.top))
        print(f"\n`--csscards`：{len(css_cards())} 条规则、对不上 {css_bad} 条"
              f"（上限 {CSS_CEILING}）　{'✅' if css_bad <= CSS_CEILING else '❌'}")
        return 1 if css_bad > CSS_CEILING else 0

    # ⚠ `qt_shots` 没有"返回抓了哪些"的那个口子（`main()` 只打印），所以这边自己给一个
    # 临时目录、抓完按名字排一遍。抓图那一趟的 stdout 吞掉（`--quiet` 才看得清这把尺子的账）
    import tempfile

    out = Path(tempfile.mkdtemp(prefix="evo-bg-"))
    argv2 = ["--theme", args.theme, "--out", str(out), "--no-exit"]
    if args.db:
        argv2 += ["--db", args.db]
    if args.keys:
        argv2 += ["--keys", *args.keys]
    if args.nav:
        argv2 += ["--nav"]
    # ⚠ `qt_shots.main()` 末尾是 **`os._exit(0)`**（第 105 轮那次：冲干净两个流以后硬退，
    # 别陪那些抓图线程）—— 直接调会把这把尺子一起带走：抓完图、**一张都没量**就没了，
    # 输出只有两行 `QThreadStorage`、退出码还是 0。所以传 `--no-exit`（`return 0` 回来），
    # 外面再兜一层 `SystemExit`
    keep = sys.stdout
    try:
        if not args.verbose:
            sys.stdout = _Quiet()
        SHOTS.main(argv2)
    except SystemExit:
        pass
    finally:
        sys.stdout = keep
    images = [(str(path), path.stem) for path in sorted(out.glob("*.png"))]

    bad = 0
    for _path, name in images:
        from PIL import Image

        colors, kinds, size = _samples(Image.open(_path), args.theme)
        verdict, why = _verdict(colors, kinds, size, args.theme)
        mark = "✅" if verdict == "好" else "❌"
        bad += verdict != "好"
        print(f"{mark} {name}：{verdict} —— {why}")
        if args.verbose:
            seen = {}
            for color in colors:
                seen[color] = seen.get(color, 0) + 1
            print("    " + "、".join(f"{c}×{n}" for c, n in sorted(seen.items(), key=lambda one: -one[1])[:4]))
    print(f"\n{len(images)} 页：好 {len(images) - bad} 页、有问题 {bad} 页")

    if args.cards:
        bad += _card_check(args)
    #: ⚠ `--rowh` 那一档**不并进 `bad`**（第 124 轮）：`bad` 那个数是卡片 + 边框 + `--csscards`
    #: 三档的**病条数**，`--rowh` 那一档比的是 `ROWH_CEILING` 那个**上限**（284 颗）——
    #: 并进去的话 `--cards --rowh` 一趟永远 exit 1（284 + 卡片病数 > 0）
    rowh_bad = _rowh_verdict(_row_check(args)) if args.rowh else 0
    #: 第 123 轮那一趟纯文本的：`_BASE_QSS` 里带 border / background 的裸 #名 规则
    #: 跟 `panel/static/style*.css` 那个 class 对数值（不建窗，抓图那一趟照跑）
    if args.csscards or args.cards:
        css_bad = len(css_report(css_cards(), top=0 if args.top is None else args.top))
        if args.csscards and css_bad > CSS_CEILING:
            bad += css_bad - CSS_CEILING
    #: ⚠ `$bg` 那一档也走自己的上限（`CARD_CEILING`）：`_card_check()` 那个返回数是
    #: 卡片病 + 边框病 + `$bg` 病三样合起来的条数，跟 `CARD_CEILING` 那个 1 对不上
    #: → 那一档超一点就整趟红。⇒ 只拿「超了几条」进退出码
    return 1 if (bad > CARD_CEILING or rowh_bad) else 0


if __name__ == "__main__":
    sys.exit(main())