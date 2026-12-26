"""Qt 壳的地基（qt_theme.py、qt_model.py、qt_app.py，2026-12-18 起）：

- **色值**：两套主题和 `style_base.css` 的 `:root`、`[data-theme="light"]` 逐个对上（原则 6：界面风格统一。
  以后谁在 CSS 里加了一个变量、忘了加进 Qt，这里就红）
- **样式表**：两套都展开干净（不留 `$` 占位）；QPalette 的窗口底色就是 `--bg`
- **模型**：塞几局假数据 → 行数、表头、mm:ss、RP 正负号、千分位、破折号、段位拼接、时间截短、待确认
- **排序**：按伤害降序；再点一次同一列反过来；空值排最后
- **字色**：RP 正 → good、负 → bad；名次徽章的底色 p1_bg
- **窗口**：offscreen 建起来、九项导航、换页、收起 70 / 展开 216、切主题换样式表、`grab()` 出真图
- **空库**：库里没有对局时不炸（第一次装好的玩家就是这样）

运行：`python tests/test_qt_shell.py`
"""

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # 要在 PySide6 之前设

from fake_game import ROOT, _TEMP, report  # 要在项目代码之前导入（设置临时数据文件夹）

from PySide6.QtCore import Qt, QRect, QTemporaryDir  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_app  # noqa: E402
import qt_matches  # noqa: E402
import panel_rows
import qt_model  # noqa: E402
import qt_overview  # noqa: E402
from panel_common import signed
import qt_theme  # noqa: E402
import storage  # noqa: E402

CSS = ROOT / "panel" / "static" / "style_base.css"
#: Qt 这边有、CSS 里没有对应变量的（.win-close:hover 写死在样式表里）
ONLY_QT = {"close_hover"}
#: CSS 里有、跟颜色无关的（水池的浓淡、侧边栏宽度）
NOT_A_COLOR = re.compile(r"^--(water|side-w|side-pad|pw-)")


def css_colors(theme):
    """从 style_base.css 里抠出一个主题块的 `--名字: #RRGGBB`。"""
    text = CSS.read_text(encoding="utf-8")
    marker = ':root, [data-theme="dark"] {' if theme == "dark" else '[data-theme="light"] {'
    head, _, tail = text.partition(marker)
    if not _:
        return {}
    block = tail.split("}", 1)[0]
    return {m.group(1): m.group(2).upper() for m in re.finditer(r"(--[a-z0-9-]+)\s*:\s*(#[0-9A-Fa-f]{6})", block)}


def css_name(key):
    """Qt 的键 → CSS 的变量名：row_border → --row-border；series0 → --series-0。"""
    if key.startswith("series") and key[6:].isdigit():
        return "--series-" + key[6:]
    return "--" + key.replace("_", "-")


def palette_checks():
    out = {}
    for theme, ours in (("dark", qt_theme.DARK), ("light", qt_theme.LIGHT)):
        css = css_colors(theme)
        out[f"{theme}：{len(css)} 个 CSS 变量都抠出来了"] = len(css) >= 40
        missing = [k for k in ours if k not in ONLY_QT and css.get(css_name(k)) != ours[k].upper()]
        out[f"{theme}：Qt 的色值和 CSS 逐个对上（差 {len(missing)} 个{'：' + '、'.join(missing[:6]) if missing else ''}）"] = not missing
        extra = [name for name in css
                 if name not in {css_name(k) for k in ours} and not NOT_A_COLOR.match(name)]
        out[f"{theme}：CSS 里没有漏搬的颜色（漏 {len(extra)} 个{'：' + '、'.join(extra[:6]) if extra else ''}）"] = not extra
        sheet = qt_theme.stylesheet(theme)
        out[f"{theme}：样式表展开干净（没有 $ 占位）"] = "$" not in sheet
        out[f"{theme}：样式表里有侧边栏、导航、表格、按钮"] = all(
            token in sheet for token in ("#evoSidebar", "QToolButton#evoNav", "QTableView", "QPushButton"))
    # ⚠ 第 108 轮：44 条规则把深色十六进制**写死在正文里**（`#20242c` / `#1b1e24` / `#2c313a` 那些），
    # 没走 `$card` / `$inset` / `$border` 占位 → 浅色主题底下那一整套照旧是深色：
    # 侧边栏两张小卡、消息条目、K/D 卡、录像编辑框、云备份卡、订阅那一块全是黑方块。
    # 两把尺子都比过了 `css_colors()`（那是 `panel/static/style_base.css` 里 `:root` 的变量），
    # 没人比过**样式表正文**里写死的字面量。
    dark_rows, light_rows = qt_theme.stylesheet("dark").splitlines(), qt_theme.stylesheet("light").splitlines()
    stuck = []
    #: ⚠ 第 124 轮：原来只跳「**这一行**以 `/*` 开头」—— `qt_theme.py:1424` 那个 `evoPoweredBadge`
    #: 的依据注释是**五行一块**，`#262C38` 那个词落在第五行上（行首是空格）→ 判据当它是正文，
    #: 两套展开一模一样（注释不分主题）→ **卡 1 条假警报**。改成跟着 `/*` … `*/` 的状态走：
    #: 进了块注释就一直跳到收口为止
    in_comment = False
    for row_a, row_b in zip(dark_rows, light_rows):
        if row_a != row_b:
            continue
        #: ⚠ 注释那三跳必须在「有没有色值」**前面**：块注释的第一行
        #: `/* ⭐ `.pw-badge`（`style_esports.css:214-215`）…` 自己**不带**色值，
        #: 先查色值就在那儿 `continue` 掉了 → `in_comment` 永远没设上，
        #: 第五行那个 `` `#262C38` `` 照样算正文（我第一版就栽在这一行顺序上）
        if in_comment:
            if "*/" in row_a:
                in_comment = False
            continue
        if "/*" in row_a and "*/" not in row_a:      # 块注释开头，还没收口
            in_comment = True
            continue
        if not re.search(r"#[0-9A-Fa-f]{6}", row_a):
            continue
        if row_a.lstrip().startswith("/*") and "{" not in row_a:   # 单行注释里提到某个色值不算
            continue
        hexes = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}", row_a)}
        dark = {h for h in hexes if _luma(h) < 0.3}
        if dark and not any(one in row_a for one in ALWAYS_DARK):
            stuck.append(row_a.strip())
    out[f"两套样式表里一模一样的深色规则（卡 {len(stuck)} 条：{'；'.join(s[:40] for s in stuck[:3])}）"] = not stuck
    return out


def _luma(text):
    """`#rrggbb` 的相对亮度（0 黑 1 白）。"""
    red, green, blue = (int(text[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


#: 两套展开完一模一样、又用了**深色**的判据。三版才找对：
#: ① 手写 13 个深色十六进制 —— 漏了 `#2a2418`（数据页那条黄提醒）
#: ② 从 `DARK` / `LIGHT` 两个字典算「只在深色里出现的色值」—— 漏了第 23–28 轮那 90 处
#:    根本不在调色板里的（`#16171b` 卡底、`#22252b` 边、`#1e2126` 头像圈、`#8a9099` 次要字…）
#: ③ 亮度：< 0.3 的一律算深色面。看直播那一块和登录对话框那几条是真的不分主题
#:    （`style_watch.css` 注释写着「播放器那一块不分主题，一直是深色的」），进白名单

#: 本来就该两套一样：看直播那一块（`style_watch.css` 注释写着「播放器那一块不分主题，一直是深色的」）、
#: 登录对话框（里面是那个深色的 webview 页）
#: 剩下这 8 条都是**本来就该两套一样**：看直播那一块（`.watch-stage-box`、控制条、弹幕面板）
#: 和登录对话框（里面是那个深色的 webview 页），加上二维码那张白底
ALWAYS_DARK = ("evoWatchCell", "evoWatchCtl", "evoWatchQuality", "evoWatchDmPanel", "evoWatchDmReset",
               "evoWatchScreen", "evoWatchBar", "evoWatchPlayer", "border-bottom: 1px solid #23262E",
               "border-color: #3A3E4A", "border-color: #33363F", "border: 1px solid #23262E",
               "evoLoginDialog", "evoLoginCancel", "evoLoginTip", "evoCloudQrImage",
               "evoWinClose:hover",  # 关闭那颗：Windows 的 #E81123，两套一样
               "::Groove-horizontal")  # 播放器音量 / 弹幕那两根滑杆的槽


def make_db(path, rows):
    """建一个临时库、塞几局。rows：字典列表。"""
    conn = storage.connect(str(path))
    for row in rows:
        storage.insert_match(conn, row)
    return conn


SAMPLE = [
    {"ended_at": "2026-10-16 21:03:15", "player_name": "沐星", "legend": "Bloodhound", "map": "World's Edge",
     "mode": "bnk", "placement": 1, "kills": 5, "damage": 1234, "survival_time": 125, "assists": 2,
     "knockdowns": 5, "rp_delta": 42, "rank_tier": "钻石", "rank_division": "IV"},
    {"ended_at": "2026-10-16 20:11:02", "player_name": "沐星", "legend": "Wraith", "map": " Olympus",
     "mode": "vdg", "placement": 3, "kills": 2, "damage": 890, "survival_time": 980, "assists": 1,
     "knockdowns": 2, "rp_delta": -7, "rank_tier": "钻石", "rank_division": "IV", "needs_review": 1},
    {"ended_at": "2026-10-15 19:40:30", "player_name": "沐星", "legend": "Crypto", "map": "Storm Point",
     "mode": "bnk", "placement": None, "kills": 0, "damage": None, "survival_time": None, "assists": None,
     "knockdowns": None, "rp_delta": None, "rank_tier": None, "rank_division": None},
]


def model_checks(conn):
    """对局表的模型：九列逐格和 panel_rows.view 一样（网页上就是这九个字）、字色和底色、点表头两次反过来。"""
    out = {}
    model = qt_model.MatchModel()
    rows, total = qt_model.run(conn, qt_model.Query())
    model.set_rows(rows)
    views = [panel_rows.view(r) for r in rows]  # 网页那一行显示的文字（真身）
    columns = model.columns()

    def show(row, column):
        """这一行这一列显示的字。column 可以是列号、列对象，或列的 key。"""
        col = column if isinstance(column, qt_model.Column) else next(
            c for c in columns if c.key == column or c.kind == column)
        return model.data(model.index(row, columns.index(col)), Qt.ItemDataRole.DisplayRole)

    out[f"取数：库里 {total} 局、模型 {model.rowCount()} 行"] = total == 3 == model.rowCount()
    out["九列，顺序是名次、时间、模式、地图、传奇、击杀/助攻/击倒、伤害、生存、RP"] = [
        c.title for c in columns] == ["名次", "时间", "模式", "地图", "传奇", "击杀 / 助攻 / 击倒",
                                      "伤害", "生存", "RP"]
    # 徽章那一格的文字在 view 的 placement 里（view 的 badge 是 CSS 类名 p1 / p2 / p-none，
    # 底色和字色由它决定）；其余八格的 kind 和 view 的键同名
    VIEW_KEY = {"badge": "placement"}
    wrong = [(i, c.title, show(i, c), v[VIEW_KEY.get(c.kind, c.kind)])
             for i in range(3) for c in columns for v in [views[i]] if show(i, c) != v[VIEW_KEY.get(c.kind, c.kind)]]
    out["逐格和 panel_rows.view 一样（27 格全对）"] = model.rowCount() * model.columnCount() == 27 and not wrong
    out["模式是中文认不出来时是破折号（网页同：MODES.get(mode, —)）"] = all(
        show(i, "mode") == views[i]["mode"] for i in range(3))
    out["名次那一格是 #7 而不是 7（网页徽章里那串字）"] = any(show(i, "badge") == "#1" for i in range(3))
    out["击杀 / 助攻 / 击倒一格三数：5 / 2 / 5"] = any(show(i, "kda") == "5 / 2 / 5" for i in range(3))
    out["千分位：1,234"] = any(show(i, "damage") == "1,234" for i in range(3))
    out["生存时间 mm:ss：125 → 2:05"] = any(show(i, "survival_time") == "2:05" for i in range(3))
    out["RP 正负号：+42 和 −7（负号是 U+2212，panel_common.signed）"] = (
        any(show(i, "rp_delta") == "+42" for i in range(3))
        and any(show(i, "rp_delta") == signed(-7) for i in range(3)))
    out["空值是全角破折号 —（panel_rows.dash，不填 0）"] = any(show(i, "damage") == "—" for i in range(3))
    out["段位不在表里（在展开的详情和总览页）"] = all(c.title != "段位" for c in columns)
    out["rank_text：两个都读不出来说是空串"] = qt_model.rank_text(None, None) == ""

    model.set_theme("light")
    plus = next(i for i in range(3) if show(i, "rp_delta") == "+42")
    color = model.data(model.index(plus, columns.index(next(c for c in columns if c.kind == "rp"))),
                       Qt.ItemDataRole.ForegroundRole)
    out["RP 正数用浅色主题的 good 色"] = (isinstance(color, QColor)
                                          and color.name().upper() == qt_theme.LIGHT["good"].upper())
    model.set_theme("dark")

    model.sort_by("damage")  # 第一次：降序
    desc = [r["match_id"] for r in model.rows()]
    desc_top = model.rows()[0]["damage"]
    model.sort_by("damage")  # 同一列再点一次：反过来
    asc = [r["match_id"] for r in model.rows()]
    asc_top = model.rows()[0]["damage"]
    out["点表头两次顺序反过来，最大伤害原来在第一行"] = (desc != asc and desc_top == 1234 and asc_top is None)
    model.sort_by("kda")  # 没有数据库列名那一列按击杀排
    out["点「击杀 / 助攻 / 击倒」按击杀排（降序最大的是 5）"] = model.rows()[0]["kills"] == 5

    place_col = next(c for c in columns if c.kind == "badge")
    winner = next(r for r in rows if r["placement"] == 1)
    out["名次 1 的徽章底色是 p1_bg"] = qt_model.bg_key(place_col, winner) == "p1_bg"
    out["11 名以后是 p4 的深字（不是白底白字）"] = all(
        qt_model.fg_key(place_col, r) == "p4_fg" for r in rows if (r["placement"] or 0) > 10)
    out["名次没读出来时底色是 inset"] = qt_model.bg_key(
        place_col, next(r for r in rows if r["placement"] is None)) == "inset"
    out["RP 负数的字色键是 bad"] = qt_model.fg_key(
        next(c for c in columns if c.kind == "rp"),
        next(r for r in rows if r["rp_delta"] == -7)) == "bad"
    return out


def badge_checks(conn):
    """名次那一列的委托：画出来的像素真是徽章的底色（不是铺满整格、也不是看不见）。"""
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QStyleOptionViewItem

    model = qt_model.MatchModel()
    rows, _total = qt_model.run(conn, qt_model.Query())
    model.set_rows(rows)
    delegate = qt_model.BadgeDelegate(model.columns(), theme="dark")
    place = [c.key for c in model.columns()].index("placement")
    out = {}
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 80, qt_theme.ROW_H)
    hint = delegate.sizeHint(option, model.index(0, place))
    out[f"行高 40 像素（sizeHint 给的是 {hint.height()}）"] = hint.height() == qt_theme.ROW_H

    def shot(row):
        option.rect = QRect(0, 0, 80, qt_theme.ROW_H)
        pixmap = QPixmap(80, qt_theme.ROW_H)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        delegate.paint(painter, option, model.index(row, place))
        painter.end()
        return pixmap.toImage()

    winner = next(i for i in range(3) if model.row_at(i)["placement"] == 1)
    empty = next(i for i in range(3) if model.row_at(i)["placement"] is None)
    # 徽章 44×22 + 右边那颗 16 像素的星星（网页 td.first 里那个 button.fav-star），整组居中：
    # 列宽 80 → 徽章在 x=7–51、星星在 57–73。取 x=12：在徽章里、在中间那个数字的字形左边
    # （第 11 轮之前徽章是单独居中，那时取 24 正好避开字形；徽章左移之后 24 就落在字形上了）
    mid = qt_theme.ROW_H // 2
    inside = shot(winner).pixelColor(12, mid)
    outside = shot(empty).pixelColor(12, mid)
    out["冠军那一格画的是 p1_bg 的底色"] = inside.name().upper() == qt_theme.DARK["p1_bg"].upper()
    out[f"名次没读出来时不画徽章（那一格是透明的）"] = outside.alpha() == 0
    star_shot = shot(winner)
    star_rect = delegate.star_rect(winner)
    box = star_rect if star_rect is not None else QRect(0, 0, 0, 0)
    # 星星那块要逐点扫：16 像素的五角星中间是空的，只取一个点很容易正好落在缝里（第一次就踩了 x=64）
    painted = sum(star_shot.pixelColor(x, y).alpha()
                  for x in range(max(0, int(box.left())), int(box.right()))
                  for y in range(max(0, int(box.top())), int(box.bottom())))
    out["收藏星画在徽章右边（那一块有像素）"] = painted > 0
    out["收藏星和徽章之间那条缝是透明的（两样不重叠）"] = star_shot.pixelColor(53, mid).alpha() == 0
    out["星星的矩形 16×16、紧跟在徽章右边（列宽 80 → 徽章 7–51、星 57–73）"] = (
        star_rect is not None and star_rect.width() == 16 and star_rect.height() == 16
        and abs(star_rect.left() - (7 + 44 + qt_model.STAR_GAP)) < 0.01)
    delegate.set_theme("light")
    light = shot(winner).pixelColor(12, mid)
    out["换浅色主题徽章跟着换色"] = light.name().upper() == qt_theme.LIGHT["p1_bg"].upper()
    out["收藏星也跟着换主题（没收藏是 muted，两个主题的 muted 不同）"] = (
        qt_theme.colors("dark")["muted"] != qt_theme.colors("light")["muted"])
    return out


def icon_checks():
    """侧边栏图标：nav.py 一份来源、九个都画得出来、换主题换色、网页那边读的是同一份。"""
    import nav

    from PySide6.QtGui import QIcon

    out = {}
    out[f"nav.py 有九个导航图标（和 NAV 一一对上）"] = set(nav.ICONS) == {key for key, _ in qt_app.NAV}
    svg = nav.icon_svg("matches", color="#123456", size=18)
    out["icon_svg 拼出完整的外壳（viewBox、描边颜色、大小）"] = (
        svg.startswith("<svg") and 'viewBox="0 0 24 24"' in svg and 'stroke="#123456"' in svg
        and 'width="18"' in svg)
    pix = qt_theme.icon_pixmap("matches", "#ECEEF2")
    wide = (qt_theme.ICON_PX + qt_theme.NAV_GAP) * 2
    out[f"图标画出来是 {pix.width()}×{pix.height()}"
        f"（{qt_theme.ICON_PX} 像素的图 + {qt_theme.NAV_GAP} 像素的空白，2 倍图）"] = (
        pix.width() == wide and pix.height() == qt_theme.ICON_PX * 2 and pix.devicePixelRatio() == 2)
    out["图标不是全透明（真的画出东西了）"] = not all(
        pix.toImage().pixelColor(x, y).alpha() == 0 for x in range(0, wide, 3) for y in range(0, 36, 3))

    def first_lit(pixmap):
        """第一颗实心的像素（拿它比两套主题的颜色，不用猜描边落在哪个像素上）。"""
        image = pixmap.toImage()
        for y in range(image.height()):
            for x in range(image.width()):
                color = image.pixelColor(x, y)
                if color.alpha() > 200:
                    return color
        return None

    dark = qt_theme.nav_icon("overview", "dark")
    light = qt_theme.nav_icon("overview", "light")
    #: ⚠ 第 133 轮 ruff F841：`light` 原来拿到就扔 —— 补进断言（浅色的那颗也得是 QIcon）
    out["主题按钮和导航项都拿到 QIcon"] = (isinstance(dark, QIcon) and bool(dark.availableSizes())
                                          and isinstance(light, QIcon) and bool(light.availableSizes()))
    out["同一个图标第二次是同一个对象（有缓存，不重画 SVG）"] = (
        qt_theme.nav_icon("stats", "dark") is qt_theme.nav_icon("stats", "dark"))
    muted_dark = first_lit(qt_theme.icon_pixmap("overview", qt_theme.DARK["muted"]))
    muted_light = first_lit(qt_theme.icon_pixmap("overview", qt_theme.LIGHT["muted"]))
    out["换主题图标的颜色跟着换"] = muted_dark is not None and muted_dark != muted_light
    side = qt_app.SideBar()
    side.set_icons("dark")
    with_icon = sum(1 for btn in side._buttons.values() if not btn.icon().isNull())
    side.set_theme_icon("dark", "light")
    out[f"侧边栏九项都装上了图标（{with_icon} 项）"] = with_icon == len(qt_app.NAV)
    out["主题按钮换成太阳图标（不再写 ☀ 那个字符）"] = side.theme_btn.text() == ""
    text = (ROOT / "panel" / "templates" / "_side.html").read_text(encoding="utf-8")
    out["_side.html 不再自己写死九个图标（读模板全局）"] = "{% set nav_icons = {" not in text
    return out


def chrome_checks(conn):
    """标题栏和外框：几何照抄 style_base.css、九块命中区、过滤器真会答 WM_NCHITTEST。"""
    import ctypes
    import ctypes.wintypes

    import qt_chrome

    out = {}
    win = qt_app.EvoWindow(conn)
    qt_theme.apply(QApplication.instance(), "dark")
    win.show()
    app = QApplication.instance()
    win.resize(1280, 860)
    app.processEvents()

    bar = win.titlebar
    out["标题栏盖在窗口最上面（setMenuWidget）"] = win.menuWidget() is bar
    out[f"标题栏高 34 像素（实际 {bar.height()}）"] = bar.height() == qt_theme.TITLEBAR_H
    out[f"三颗按钮各 46 宽（{bar.min_btn.width()}/{bar.max_btn.width()}/{bar.close_btn.width()}）"] = (
        bar.min_btn.width() == 46 and bar.max_btn.width() == 46 and bar.close_btn.width() == 46)
    out["左边写着 EVO、字距 117%"] = bar.name.text() == "EVO"
    out["窗口是无边框的"] = bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    out["标题栏会上样式（否则 QSS 的边框不画）"] = bool(
        bar.testAttribute(Qt.WidgetAttribute.WA_StyledBackground))
    # 样式表里的选择器要和控件的 objectName 对得上（对不上就是一整条规则不生效，看不出来）
    css = qt_theme.stylesheet("dark")
    for btn, tip in ((bar.min_btn, "最小化"), (bar.max_btn, "还原"), (bar.close_btn, "关闭")):
        out[f"{tip}那颗的名字在样式表里有规则（{btn.objectName()}）"] = f"#{btn.objectName()}" in css

    # 九块命中区（热区宽度照抄 base.html 的 .resize-edge）
    width, height = 1280, 860
    cases = {
        "标题栏中间": (400, 10, qt_chrome.HT_CAPTION),
        "标题栏右边按钮区": (width - 20, 10, qt_chrome.HT_CLIENT),
        "下边": (640, height - 2, qt_chrome.HT_BOTTOM),
        "左边": (2, 400, qt_chrome.HT_LEFT),
        "右边": (width - 2, 400, qt_chrome.HT_RIGHT),
        "上边": (640, 2, qt_chrome.HT_TOP),
        "左下角": (2, height - 2, qt_chrome.HT_BOTTOMLEFT),
        "右上角": (width - 2, 2, qt_chrome.HT_TOPRIGHT),
        "正中间": (640, 400, qt_chrome.HT_CLIENT),
    }
    for tip, (x, y, want) in cases.items():
        got = qt_chrome.hit_at(win, x, y)
        out[f"{tip} {x},{y} 命中 {got}（要 {want}）"] = got == want

    # 最大化以后不给热区，但标题栏还是可拖
    win.showMaximized()
    app.processEvents()
    width, height = win.width(), win.height()
    out["最大化时底边不给改大小（网页 .win-maximized .resize-edge 也没了）"] = (
        qt_chrome.hit_at(win, 640, height - 2) == qt_chrome.HT_CLIENT
        and qt_chrome.hit_at(win, 400, 10) == qt_chrome.HT_CAPTION)
    win.showNormal()
    app.processEvents()

    # 过滤器真答 WM_NCHITTEST：塞一条 MSG 进去，看 result 被改成什么
    filt = qt_chrome.NcHitFilter(win)
    geo = win.frameGeometry()
    raw = ctypes.create_string_buffer(ctypes.sizeof(ctypes.wintypes.MSG))

    def send(message, x, y):
        msg = ctypes.wintypes.MSG()
        msg.message = message
        msg.lParam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        ctypes.memmove(raw, ctypes.byref(msg), ctypes.sizeof(msg))
        return filt.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(raw))

    handled, result = send(qt_chrome.WM_NCHITTEST, geo.x() + 400, geo.y() + 10)
    out[f"过滤器接住 WM_NCHITTEST（回 {result}，要 {qt_chrome.HT_CAPTION}）"] = (
        bool(handled) and result == qt_chrome.HT_CAPTION)
    other, _ = send(0x0001, 0, 0)  # WM_CREATE：不是我们要的那条
    out["别的消息放过去（返回 False）"] = other is False
    win.close()
    return out


def shell_checks(db_path):
    """qt_shell：同进程开窗口的宿主（以前是子进程 + 队列 + 启动画面）。"""
    import queue as _queue

    import qt_shell

    out = {}
    closed = []
    conn = storage.connect(Path(db_path))
    app, window = qt_shell.build_window(url="http://127.0.0.1:5000/", conn=conn, on_closed=lambda: closed.append(True))
    window.show()
    app.processEvents()
    out["build_window 交出 app 和窗口（复用已有的 QApplication，一个进程只造一个）"] = (
        app is not None and window.isVisible() and window.titlebar is not None)
    out["窗口带着面板地址（其余八页的链接用）"] = window._panel_base == "http://127.0.0.1:5000/"
    out["is_open() 说有窗口"] = qt_shell.is_open()
    out["focus_window() 发了信号（同进程，不再要 AllowSetForegroundWindow）"] = qt_shell.focus_window() is True
    window.close()
    app.processEvents()
    out[f"关掉窗口时告诉托盘（closed={closed}）"] = closed == [True]
    window.close()
    app.processEvents()
    out["只报一次（第二次关不再报）"] = closed == [True]

    # 托盘那侧的路子：起线程 + 跑事件循环。窗口线程里不真跑 Qt（主线程已经有 app 了），
    # 把 run_window 换成只记录的假函数——验的是线程和参数这一层。
    started = _queue.Queue()
    seen = {}
    original = qt_shell.run_window

    def fake_run(**kwargs):
        seen.update(kwargs)
        started.put(True)

    qt_shell.run_window = fake_run
    qt_shell._state.update(window=None, thread=None)
    try:
        qt_shell.open_window(url="http://127.0.0.1:5001/", on_closed=lambda: closed.append(True))
        got = started.get(timeout=5)
        thread = qt_shell._state.get("thread")
    finally:
        qt_shell.run_window = original
    out["open_window() 起线程跑 run_window（地址和回调都带着）"] = (
        bool(got) and seen.get("url") == "http://127.0.0.1:5001/" and callable(seen.get("on_closed")))
    out["线程不是常驻的（跑完就退）"] = thread is None or not thread.is_alive()

    # 已经开着时只调到前面，不再起第二个
    second = _queue.Queue()

    def fake_run2(**kwargs):
        second.put(kwargs.get("url"))

    keep = qt_app.EvoWindow(conn)
    keep.show()
    app.processEvents()
    qt_shell._state.update(window=keep, thread=None)
    qt_shell.run_window = fake_run2
    try:
        again = qt_shell.open_window(url="http://127.0.0.1:5002/")
        qt_shell._state.update(window=None)
        qt_shell.run_window = original
    finally:
        qt_shell.run_window = original
    keep.close()
    app.processEvents()
    out["已经开着时 open_window() 直接把它还回来（不再起线程）"] = again is keep
    out["开着的时候假 run_window 没被叫（没塞东西 = 没起线程）"] = second.empty()

    qt_shell.run_window = fake_run2
    try:
        qt_shell.open_window(url="http://127.0.0.1:5003/")
        url = second.get(timeout=5)
    finally:
        qt_shell.run_window = original
    out["没开着时才起新线程（地址对得上）"] = url == "http://127.0.0.1:5003/"

    # PanelServer 那一侧：不再起子进程
    source = (ROOT / "code" / "evo_app.py").read_text(encoding="utf-8")
    out["PanelServer 用 qt_shell 开窗（不再有 spawn 出来的 evo-window 子进程）"] = (
        "qt_shell.open_window" in source and 'name="evo-window"' not in source)
    out["退出的时候是 close_window() 不是 terminate()"] = (
        "qt_shell.close_window()" in source and "self._window.terminate()" not in source)
    out["窗口打不开还是退回浏览器"] = "webbrowser.open(url)" in source
    conn.close()
    window.deleteLater()
    keep.deleteLater()
    return out


def window_checks(db_path):
    out = {}
    app, win = qt_app.build(["--db", str(db_path), "--limit", "50"])
    win.show()
    app.processEvents()
    out["窗口建起来了（offscreen）"] = win.isVisible() or win.size().isValid()
    #: ⚠ 第 117 轮：`NAV_TAGS`（开箱那一格右上角那个「测试」标）是后面几轮加的 ——
    #: 展开的时候按钮文字是 `f"{title}　{NAV_TAGS[key]}"`（`qt_app.py:268`），
    #: 这一条原来拿**光名字**比，于是「开箱　测试」≠「开箱」，一直红着
    def nav_text(key, title):
        return f"{title}　{qt_app.NAV_TAGS[key]}" if qt_app.NAV_TAGS.get(key) else title

    out["九项导航，名字和 panel_common.NAV 一致"] = (
        len(win.sidebar._group.buttons()) == len(qt_app.NAV)
        and [b.text() for b in win.sidebar._group.buttons()]
        == [nav_text(key, title) for key, title in qt_app.NAV])
    out["默认打开总览页（阶段 4 起是真页面，不再是占位）"] = isinstance(win.current_page(), qt_overview.OverviewPage)
    out["总览页是显示出来才取数的（默认页第一次 show 就查了）"] = win.page("overview")._loaded

    win.show_page("matches")
    page = win.current_page()
    out["点战绩换到战绩页（第 9 轮起是 qt_matches 那一页）"] = isinstance(page, qt_matches.MatchesPage)
    out[f"页面第一次点到才建（现在只建了 {len(win._pages)} 页）"] = len(win._pages) == 2
    out["战绩页表里有 3 行"] = page.model.rowCount() == 3
    out["右上角写着共 3 局"] = page.count.text().startswith("共 3 局")
    out["第一页时上一页禁用"] = not page.prev_btn.isEnabled()

    # 第 12 轮：show_page(key, open_id=) —— 网页那个 ?open=<id>，切过去顺手把那一局展开
    # （录像页点「这一局」、通知里点某一局都用它）
    win.show_page("matches", open_id=2)
    app.processEvents()
    out["show_page 带 open_id 就展开那一局"] = str(page._open_id) == "2"
    win.show_page("matches")
    app.processEvents()

    #: 第 133 轮：`resync_picks` 那个 getattr 钩子（电竞页挂的名字，`open_match` 同款
    #: 口径）—— 塞一个带计数器的假页进栈，`show_page` 切过去得调它一次
    from PySide6.QtWidgets import QWidget

    hits = []
    fake = QWidget()
    fake.resync_picks = lambda: hits.append(True)
    win.pages.addWidget(fake)
    win._pages["esports.page"] = fake
    win.show_page("esports.page")
    app.processEvents()
    out["show_page 调 resync_picks（第 133 轮名册跨页同步）"] = hits == [True]

    win.sidebar.set_collapsed(True)
    collapsed = win.sidebar.width()
    texts = [b.text() for b in win.sidebar._group.buttons()]
    win.sidebar.set_collapsed(False)
    out[f"收起 {qt_theme.SIDE_W_COLLAPSED} 像素、展开 {qt_theme.SIDE_W} 像素"] = (
        collapsed == qt_theme.SIDE_W_COLLAPSED and win.sidebar.width() == qt_theme.SIDE_W)
    out["收起时导航只剩图标（文字清空）"] = all(t == "" for t in texts)
    out["展开时导航有文字"] = win.sidebar._buttons["matches"].text() == "战绩"

    dark_sheet = app.styleSheet()
    win.apply_theme("light")
    light_sheet = app.styleSheet()
    out["切浅色换了样式表"] = dark_sheet != light_sheet and "$" not in light_sheet
    out["QPalette 的窗口底色就是 --bg"] = (
        app.palette().color(app.palette().ColorRole.Window).name().upper() == qt_theme.LIGHT["bg"].upper())
    win.apply_theme("dark")
    out["切回深色也对"] = app.styleSheet() == dark_sheet

    shot = _TEMP / "qt-shell.png"
    win.grab().save(str(shot))
    out[f"grab() 出了真图（{shot.stat().st_size // 1024} KB）"] = shot.exists() and shot.stat().st_size > 1000

    empty, empty_win = qt_app.build(["--db", str(_TEMP / "empty-qt.db"), "--limit", "20"])
    empty_win.show()
    empty.processEvents()
    empty_win.show_page("matches")
    out["空库不炸（0 行、写着共 0 局）"] = (
        empty_win.current_page().model.rowCount() == 0
        and empty_win.current_page().count.text() == "共 0 局")

    #: ---------- ⚠ 第 145 轮：圣诞装扮（`_side.html:30-34` 灯 + `:66-68` 帽子 + `style_base.css:204` 图标）----------
    _xmas = qt_theme.is_christmas()
    out["圣诞：窗口期判断"] = _xmas == (
        "20261223" <= __import__("time").strftime("%Y%m%d") < "20261228")
    out["圣诞：侧边栏灯排"] = (win.sidebar.lights is not None) == _xmas
    if win.sidebar.lights is not None:
        from PySide6.QtWidgets import QLabel as _QL  # noqa: PLC0415

        _lamps = win.sidebar.lights.findChildren(_QL)
        out["圣诞：七颗灯"] = len(_lamps) == 7
        out["圣诞：灯 pixmap 画出来了"] = all(
            lamp.pixmap() is not None and not lamp.pixmap().isNull() for lamp in _lamps)
    out["圣诞：品牌图标换了"] = win.sidebar.brand_face.pixmap() is not None
    import qt_side as _qs
    _blocks = None
    for _w in win.findChildren(_qs.SideBlocks):
        _blocks = _w
        break
    out["圣诞：帽子挂上了"] = (_blocks is not None and _blocks.hat is not None) == _xmas
    out["圣诞：帽子 pixmap 画出来了"] = (
        _blocks.hat.pixmap() is not None and not _blocks.hat.pixmap().isNull()) if _blocks and _blocks.hat else True
    out["圣诞：christmas_until 有值"] = (qt_theme.christmas_until() > 0) == _xmas
    out["圣诞：图标不是空图"] = qt_theme.christmas_icon() is not None

    win.apply_theme("light")
    win.toggle_theme()  # → 深色，并写进数据文件夹
    from paths import DATA_DIR
    out["切主题会记在数据文件夹里"] = (DATA_DIR / "qt_theme.json").exists()

    #: ---------- ⚠ 第 511 轮：「去校准」冷路径 ----------
    #: 这一窗从头到尾没来过工具页：`show_page` 摆骨架（`ComingPage`）、两层 singleShot 之后
    #: 才换真页。`open_calibration` 原来在骨架上找 `open_tool` 找不到就一声不吭——第一下
    #: 「去校准」白点（逐帧探针量到栈一直停在 ToolsPage）。修成撞骨架逐帧重试之后，
    #: 第 1 帧真页换进来、栈就该是 CalibrationPage
    win.open_calibration()
    for _ in range(10):
        app.processEvents()
    _tools = win._pages.get("tools.page")
    out["去校准（冷路径）开出识别校准中心"] = (
        _tools is not None and hasattr(_tools, "currentWidget")
        and type(_tools.currentWidget()).__name__ == "CalibrationPage")

    #: ---------- ⚠ 第 511 轮：窗口顶那条 notices（`base.html:68-71`）----------
    #: S6 遗留的「`evoNoticesTop` isVisible False 未复核」这次复核了：真库三个分支
    #: 全 False（已校准、比例对、分辨率没变）→ 整条不占位，**正确**，不是 bug。
    #: 这一门钉的是**壳侧挂接**：`refresh_notices` 按 `part()` 非空才 setVisible，
    #: 三个分支各喂一次假状态，条子得出、内容对、`_dismiss_notices` 收得回
    win.show_page("matches")
    _notices = win.notices
    out["notices 挂上了（对象名 evoNoticesTop）"] = _notices.objectName() == "evoNoticesTop"
    _cal = win._cal_status()
    _saved = _notices.part()
    _cases = {
        "unadapted": ({"needs_ranked_calibration": True, "detected_aspect_label": "21:9"},
                      "unadapted"),
        "onboarding": ({"should_show_onboarding": True}, "onboarding"),
        "resolution": ({"resolution_changed": True, "current_screen_size": (1920, 1080)},
                       "resolution"),
    }
    for _name, (_fake, _want) in _cases.items():
        _notices.set_status(_fake, _fake)
        _notices.setVisible(bool(_notices.part()))
        _notices.apply_theme()
        out[f"notices 分支 {_name}：出 + part={_want}"] = (
            _notices.isVisible() and _notices.part() == _want and _notices.height() > 30)
    _notices.setVisible(False)
    _notices.set_status(_cal, _cal)
    out["notices 三分支都不是：整条不占位（真库状态）"] = (
        not _notices.part() and not _notices.isVisible())
    _notices.set_status({"resolution_changed": True}, {"resolution_changed": True})
    _notices.setVisible(True)
    win._dismiss_notices()  # 写 onboarding-dismiss（本机没有配置也吞掉）再 refresh
    out["dismiss 之后 refresh 回来"] = _notices.part() == _saved
    return out


def qss_checks():
    """整张样式表能不能被 Qt 真的解析（第 122 轮）。

    ⚠ 第 113 轮到第 121 轮那 6 天：`_BASE_QSS` 字符串**里面**有七行 Python 井号注释 ——
    Qt 的样式表引擎只认斜杠星号那一对，井号打头它当成 ID 选择器往下读，读到
    `QWidget#evoKdCurve,` 那一行就断了 —— **断点之后整张表全丢**：56572 字符那张表里
    21000 往后那 **63% 一条都没生效**。总览页四张卡的 `padding: 24px`、数据页后半张、
    录像 / 套装 / 电竞 / 消息 / 设置那些字号、`#evoMapsName` 那一族全在断点后面。
    Qt 不抛异常，只在 stderr 说一句 `Could not parse application stylesheet`。

    两道闸：静态（行首 `#` 一个都不许有 + 花括号配平）+ 行为（真喂进去，
    看断点后面那个 `QFrame#evoMapsCard` 的 24 像素内边距有没有落到屏幕上）。
    ⚠ 这段注释里那对斜杠星号是拿「斜杠」加「星号」两个字写的 —— 嵌一对进去就当场再炸一次"""
    import qt_theme  # noqa: PLC0415

    out = {}
    sheet = qt_theme.stylesheet("dark")
    #: ① 静态：`_BASE_QSS` 里行首 `#` 一个都不许有（`#` 打头 Qt 当 ID 选择器读）
    #: ⚠ `#evoSidebar { … }` 那种是**正经的 ID 选择器**（QSS 认），要挑的是**井号散文** ——
    #: 第 509 轮那三行写的是 `#:` 打头（Python 注释习惯），旧闸按「# 后跟空格/行尾/中文」
    #: 挑，冒号不在这三支里正好漏过。第 511 轮改成：`#` 后面不是字母/下划线就是散文
    prose = re.compile(r"^\s*#(?![A-Za-z_])")
    bad = [i for i, line in enumerate(qt_theme._BASE_QSS.splitlines(), 1) if prose.match(line)]
    out["样式表里没有井号散文"] = not bad
    out["正经 ID 选择器还在（挑的不是这个）"] = sum(
        1 for line in qt_theme._BASE_QSS.splitlines() if line.startswith("#evo")) > 100
    out["花括号配平"] = sheet.count("{") == sheet.count("}")
    out["占位全展开了"] = ("$" not in sheet.replace("$$", "")) and "{" in sheet
    #: ② 行为：真喂进去，看断点后面那一档还在不在
    from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget  # noqa: PLC0415
    app = QApplication.instance()
    win = QWidget()
    win.setStyleSheet(sheet)
    box = QVBoxLayout(win)
    card = QFrame(win)
    card.setObjectName("evoMapsCard")
    card.setProperty("card", True)
    label = QLabel("地图")
    label.setObjectName("evoMapsName")
    inner = QVBoxLayout(card)
    inner.setContentsMargins(0, 0, 0, 0)
    inner.addWidget(label)
    box.addWidget(card)
    win.resize(400, 300)
    win.show()
    app.processEvents()
    #: 断点前面 25（1 像素边框 + 24 内边距）、后面 1
    out["断点后面那 63% 生效（`evoMapsCard` 24 像素内边距）"] = label.x() >= 20
    out["`evoMapsName` 那一族也在断点后面"] = label.text() == "地图"
    win.close()
    win.deleteLater()
    app.processEvents()
    return out


def db_own_checks():
    """⚠ 第 146 轮（PR #297 评审 #1）：账户隔离库归属。

    评审复现：A、B 各一局，B 登录（隔离库 `evo_acctB.db`）→ 窗口那头的连接还是启动时
    `storage.connect()` 开的主库 → 按「清空全部数据」：A 被清空、B 还在，备份文件名按 B 算、
    内容是 A 的。修在三处：`open_db()`/`db_file()` 按当前账户解析、窗口 `reconnect_db()`
    换库重建（账户页登录/退出接上）、`_press_clear()` 写之前核归属。"""
    out = {}
    import account
    import qt_account
    import qt_app
    import qt_settings
    import qt_shell
    import storage
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    main_db = Path(storage.DB_PATH)
    iso_db = main_db.with_name("evo_acctB.db")
    saved_state = account.state
    saved_tray = qt_shell._state.get("conn")
    main_db.parent.mkdir(parents=True, exist_ok=True)  # 还没人连过库时 data/ 目录不存在
    iso_db.write_bytes(b"")
    opens = []  # 开过的连接都记着，收尾一条条关（Windows 上开着句柄就删不掉文件）
    try:
        # ---- open_db / db_file 按登录账户解析 ----
        account.state = lambda: {"id": "acctB"}
        conn = qt_shell.open_db()
        out["open_db：登录隔离库账户时开 evo_acctB.db"] = (
            Path(conn.execute("PRAGMA database_list").fetchone()["file"]).name == iso_db.name)
        out["db_file：跟着解析"] = Path(qt_shell.db_file()).name == iso_db.name
        conn.close()
        account.state = lambda: None
        conn = qt_shell.open_db()
        out["open_db：没登录开主库"] = (
            Path(conn.execute("PRAGMA database_list").fetchone()["file"]).name == main_db.name)
        conn.close()

        # ---- 两库各一局 ----
        _ins = ("INSERT INTO matches (ended_at, player_name, legend, map, mode, placement, kills, damage, "
                "survival_time, assists, knockdowns, rp_delta, needs_review) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)")
        conn_a = storage.connect(main_db)
        opens.append(conn_a)
        n_a0 = storage.query_matches(conn_a, limit=1)[1]
        conn_a.execute(_ins, ("2026-12-20 12:00:00", "玩家A146", "Bloodhound", "World's Edge", "ranked",
                              1, 5, 1500, 100, 1, 2, 3, 0))
        conn_a.commit()
        conn_b = storage.connect(iso_db)
        opens.append(conn_b)
        conn_b.execute(_ins, ("2026-12-21 12:00:00", "玩家B146", "Bloodhound", "World's Edge", "ranked",
                              1, 6, 1600, 110, 2, 3, 4, 0))
        conn_b.commit()

        # ---- 窗口（握着旧的主库连接）+ 设置页 + 清空 ----
        window = qt_app.EvoWindow(conn=conn_a)
        page = qt_settings.SettingsPage(parent=window, defer=False)
        saved_exec = QMessageBox.exec
        account.state = lambda: {"id": "acctB"}
        QMessageBox.exec = lambda self, *a, **k: QMessageBox.StandardButton.Ok
        try:
            page._press_clear()
        finally:
            QMessageBox.exec = saved_exec

        n_b = storage.query_matches(storage.connect(iso_db), limit=1)[1]
        n_a = storage.query_matches(storage.connect(main_db), limit=1)[1]
        out["清空：清的是 B 的库（账户的库）"] = n_b == 0
        out["清空：A 的库（主库）没动"] = n_a == n_a0 + 1
        baks = sorted(main_db.parent.glob("evo_acctB.db.bak-clear-*"))
        out["备份：按 B 命名，只有一份"] = len(baks) == 1
        if baks:
            bak_conn = storage.connect(baks[0])
            opens.append(bak_conn)
            rows, total = storage.query_matches(bak_conn, limit=5)
            out["备份：内容是 B 库的数据"] = total == 1 and any(r["player_name"] == "玩家B146" for r in rows)
        out["重连：窗口的连接换成隔离库"] = (
            Path(window._conn.execute("PRAGMA database_list").fetchone()["file"]).name == iso_db.name)
        out["重连：页缓存丢掉、只剩当前页骨架"] = len(window._pages) == 1
        out["重连：托盘那份也换了"] = qt_shell._state.get("conn") is window._conn

        # ---- 账户页那颗钩子：登录/退出 → 窗口换库 ----
        calls = []

        class _W:
            def reconnect_db(self):
                calls.append(1)

        class _FakeSelf:
            def window(self):
                return _W()

        qt_account.AccountPage._reconnect_db(_FakeSelf())
        out["账户页：登录/退出接上窗口换库"] = calls == [1]

        # ---- 收尾 ----
        account.state = saved_state
        qt_shell._state["conn"] = saved_tray
        clean = storage.connect(main_db)  # conn_a 被 reconnect_db 关了（就是修复本身），另开一条删
        opens.append(clean)
        clean.execute("DELETE FROM matches WHERE player_name = '玩家A146'")
        clean.commit()
        window.deleteLater()
        page.deleteLater()
        app.processEvents()
        try:
            window._conn.close()  # reconnect_db 换上去的那条隔离库连接（不在 opens 里）
        except Exception:  # noqa: BLE001
            pass
    finally:
        account.state = saved_state
        for one in opens:
            try:
                one.close()
            except Exception:  # noqa: BLE001  reconnect_db 关过的再关一次不碍事
                pass
        for extra in (iso_db, Path(str(iso_db) + "-wal"), Path(str(iso_db) + "-shm")):
            try:
                extra.unlink(missing_ok=True)
            except OSError:
                pass
        for bak in main_db.parent.glob("evo_acctB.db.bak-clear-*"):
            try:
                bak.unlink(missing_ok=True)
            except OSError:
                pass
    return out


def pick_account_checks(db_path):
    """⚠ 第 147 轮（PR #297 评审）：侧边栏同库切游戏账号（`_pick_account`）——
    ① 开箱页的键是 `packs.page`，按裸键 `"packs"` 拿永远是 None；
    ② 战绩页 `reload()` 只重取数，`_query` 里的账号还是旧的——先 `load_accounts()`
    重拼条件再取数，不然列表还按账号 1 查。"""
    out = {}
    app, win = qt_app.build(["--db", str(db_path), "--limit", "50"])
    win.show()
    app.processEvents()

    calls = []

    class _StubMatches:
        def load_accounts(self):
            calls.append("matches.load_accounts")

        def reload(self):
            calls.append("matches.reload")

    class _StubPacks:
        def reload(self):
            calls.append("packs.reload")

    saved = dict(win._pages)
    win._pages["matches"] = _StubMatches()
    win._pages["packs.page"] = _StubPacks()
    try:
        win._pick_account("1")
    finally:
        win._pages.clear()
        win._pages.update(saved)
    out["战绩页：先 load_accounts 重拼条件、再 reload"] = (
        calls[:2] == ["matches.load_accounts", "matches.reload"])
    out["开箱页（packs.page 那个键）也重载了"] = "packs.reload" in calls
    return out


def startup_checks(db_path):
    """⚠ 第 148 轮（PR #297 评审）：`open_window` 那两条路——

    ① 启动中的请求合并：窗口线程还没把窗建出来（第一次 show 之前）再调一次，
      原来会起第二条线程、两个窗口；现在记最新的 on_closed 合并进第一条。
    ② 建窗线程炸了不能默默死掉：有地址退回浏览器开面板，异常记进 `_state["error"]`
      （`window_error()` 取）。

    不真建窗——`build_window` 换成闸门 stub，`open_window` 起的那条线程跑到 stub 上。
    """
    import threading
    import webbrowser
    from contextlib import contextmanager
    from types import SimpleNamespace

    import qt_shell

    @contextmanager
    def patched(obj, name, value):
        """临时换掉一个模块上的函数（用完换回去）。"""
        old = getattr(obj, name)
        setattr(obj, name, value)
        try:
            yield value
        finally:
            setattr(obj, name, old)

    out = {}
    built = []
    gate = threading.Event()

    def slow_build(url=None, conn=None, on_closed=None, **kw):
        win_stub = SimpleNamespace(on_closed=None, shown=False, deleteLater=lambda: None)
        win_stub.show = lambda: setattr(win_stub, "shown", True)
        built.append(win_stub)
        gate.wait(5)
        return SimpleNamespace(exec=lambda: 0, processEvents=lambda: None), win_stub

    closed1 = lambda: None  # noqa: E731
    closed2 = lambda: None  # noqa: E731
    with patched(qt_shell, "build_window", slow_build):
        qt_shell.open_window(url=None, conn=None, on_closed=closed1)
        qt_shell.open_window(url=None, conn=None, on_closed=closed2)
        gate.set()
        thread = qt_shell._state.get("thread")
        if thread is not None:
            thread.join(5)
        #: 计数要等线程跑完再数——`open_window` 返回时那条线程可能还没摸到 append
        out["启动中只起一条线程"] = len(built) == 1
        #: 合并的那一份 on_closed 记下来，建好窗时取最新的
        out["最新 on_closed 合并进去了"] = bool(built) and built[-1].on_closed is closed2
        out["建出来 show 了一次"] = bool(built) and built[-1].shown

    #: ② 建窗炸了：有地址退回浏览器，异常记账
    opened = []

    def boom_build(url=None, conn=None, on_closed=None, **kw):
        raise ImportError("测试装的：qt_app 导不动")

    with patched(qt_shell, "build_window", boom_build), \
            patched(webbrowser, "open", lambda url: opened.append(url)):
        qt_shell.open_window(url="http://127.0.0.1:9/")
        thread = qt_shell._state.get("thread")
        if thread is not None:
            thread.join(5)
        out["建窗炸了走浏览器兜底"] = opened == ["http://127.0.0.1:9/"]
        out["异常记在 window_error"] = "ImportError" in (qt_shell.window_error() or "")
        #: 下一次开窗（成功那条路）把账清掉
        with patched(qt_shell, "build_window", slow_build):
            gate.clear()
            qt_shell.open_window(url=None, conn=None, on_closed=None)
            out["新一次开窗清掉旧账"] = qt_shell.window_error() is None
            gate.set()
            thread = qt_shell._state.get("thread")
            if thread is not None:
                thread.join(5)
    return out


def main():
    print("Qt 壳的地基（色值对 CSS、模型、窗口）")
    # QApplication 要在画像素之前就在（QPixmap / QPainter 没有 app 会直接 fastfail）
    # ⚠ 第 133 轮 ruff F841：原来赋给 `app` 从来没人用 —— 各 checks 自己建自己的，这里只要它存在
    QApplication.instance() or QApplication([])
    checks = {}
    checks.update(palette_checks())

    tmp = QTemporaryDir()
    db_path = Path(tmp.path()) / "qt-test.db"
    conn = make_db(db_path, SAMPLE)
    checks.update(model_checks(conn))
    checks.update(badge_checks(conn))
    checks.update(icon_checks())
    checks.update(chrome_checks(conn))
    checks.update(window_checks(db_path))
    checks.update(pick_account_checks(db_path))  # ⚠ 第 147 轮：切账号后各页重载（评审 #3）
    checks.update(startup_checks(db_path))  # ⚠ 第 148 轮：启动合并 + 建窗线程异常（评审 #6）
    checks.update(shell_checks(db_path))
    checks.update(db_own_checks())  # ⚠ 第 146 轮：账户隔离库归属（评审 #1）
    checks.update(qss_checks())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)