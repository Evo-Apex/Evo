"""完善度体检：壳里的东西是不是都挂上了、点得动、素材都有人用。

第 81 轮翻素材时定下来四类缺陷，一类一个检测器。它们互相不能替代：前两轮抓的
列对齐（`tools/qt_align.py`）和素材画得对不对，都在「已经挂上的东西」里面找问题；
这四个是问**该在的东西在不在**。

  A 孤儿类   —— `code/qt_*.py` 里写了、窗口里一个实例都没有。
                `qt_scrims.py` 那 17 个类第 40 轮就写好了、测试也绿（测试直接喂
                `view=` 绕过页面），电竞页上从来没挂过。教训是审计要看
                **挂载点覆盖率**，不是类覆盖率：类有测试不代表页面上有它。
                对话框单独列一栏 —— 那种要点开才建，没实例是正常的。

  B 假按钮   —— 有 `mousePressEvent` 的 QWidget/QFrame。鼠标能点，键盘和读屏不行，
                玩家也看不出来它是个能按的东西（`QFrame` 默认没有 hover、没有
                焦点、没有指针光标）。要有 `focusPolicy`、`accessibleName`，
                最好还有 `keyPressEvent`。

  C 空按下   —— `_press_*` 写出来了、身子是 `pass`。玩家按了半天什么都没发生。

  D 素材有盘无客 —— `panel/static/` 下躺着文件、代码和模板里没人提它。
                反过来（模板提了盘上没有）由 `panel_app` 那边 404，不归这儿管。
                第 81 轮抓到的 `avatars/` 那 14 张就是这么漏的。

**页面是懒建的。** 主栈 `win.pages` 建好时只有一页，`findChildren` 一次只能看到
415 个 widget / 35 种类型 —— 光这么扫，九页全报成孤儿。所以必须
`win.show_page(key)` 逐页切，切过去再点这一页自己的子导航（电竞三页、设置的分栏
都挂 `objectName("evoNav")`），每一趟就地扫。widget 跟着页走，切页可能连页一起
没了，所以只攒**类型名和个数**，实例只在当趟用（查焦点策略要活的）。

用法：
    python tools/qt_complete.py
    python tools/qt_complete.py --db 路径 --json

退出码 0 = 跑完了（有发现不算失败，这是把账摊开的工具，不是闸门）。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
STATIC = ROOT / "panel" / "static"

# 找验收库：跟 tools/qt_align.py 一样从 TEMP 走 —— run_all 会先设 EVO_DATA_DIR，
# 那时候 setdefault 已经不生效了（第 81 轮踩过）
ACCEPT = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "evo-audit"

WIDGET_BASES = {
    "QWidget", "QFrame", "QDialog", "QLabel", "QPushButton", "QToolButton",
    "QAbstractButton", "QScrollArea", "QStackedWidget", "QComboBox", "QCheckBox",
    "QRadioButton", "QSlider", "QSpinBox", "QTabWidget", "QListView", "QListWidget",
    "QPlainTextEdit", "QTextEdit", "QLineEdit", "QGroupBox", "QSplitter",
}


# ---------------------------------------------------------------- A 孤儿类

def declared_classes():
    """`code/qt_*.py` 里所有顶层类：基类名、有没有 mousePressEvent、有没有
    keyPressEvent、在哪个文件。只看顶层，嵌套的类多半是局部的。"""
    out = {}
    for path in sorted(CODE.glob("qt_*.py")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            bases = []
            for base in node.bases:
                if isinstance(base, ast.Name):
                    bases.append(base.id)
                elif isinstance(base, ast.Attribute):
                    bases.append(base.attr)
                else:
                    bases.append("?")
            out.setdefault(node.name, {
                "bases": bases,
                "mouse": _has_def(node, "mousePressEvent"),
                "key": _has_def(node, "keyPressEvent"),
                "file": path.name,
                "body": node.body,
            })
    return out


def resolve(name):
    """`code/qt_*.py` 里那个名字 → 真类（`declared_classes` 只存了 AST）。"""
    info = CACHE.get(name)
    if not info:
        return None
    import importlib

    try:
        module = importlib.import_module(info["file"][:-3])
    except Exception:  # noqa: BLE001  那个模块 import 不动（缺依赖之类）
        return None
    return getattr(module, name, None)


def _has_def(node, name):
    return any(isinstance(sub, ast.FunctionDef) and sub.name == name for sub in node.body)


CACHE = declared_classes()


def is_widget(name, seen=None):
    """继承链上是不是有个 Qt 控件基类（含继承本仓库里的控件类）。"""
    seen = seen or set()
    if name in CACHE and name not in seen:
        seen.add(name)
        for base in CACHE[name]["bases"]:
            if base in WIDGET_BASES:
                return True
            if is_widget(base, seen):
                return True
    return False


# ---------------------------------------------------------------- C 空按下

def empty_pressers():
    """身子只有 pass / docstring 的 `_press*` 方法。"""
    out = []
    for name, info in CACHE.items():
        for node in ast.walk(ast.Module(body=info["body"], type_ignores=())):
            if not isinstance(node, ast.ClassDef):
                continue
            for sub in node.body:
                if not isinstance(sub, ast.FunctionDef) or not sub.name.startswith("_press"):
                    continue
                body = [b for b in sub.body
                        if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant)
                                and isinstance(b.value.value, str))]
                if not body or all(isinstance(b, ast.Pass) for b in body):
                    out.append(f"{info['file']}:{sub.lineno} {node.name}.{sub.name}")
    return sorted(out)


# ---------------------------------------------------------------- D 素材

def orphan_assets():
    """`panel/static/` 下有文件、代码和模板里没人提它。"""
    haystacks = []
    for path in list(CODE.glob("*.py")) + list((ROOT / "panel").rglob("*.html")) \
            + list((ROOT / "panel").rglob("*.css")) + list((ROOT / "panel").rglob("*.js")):
        try:
            haystacks.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    out = []
    if not STATIC.is_dir():
        return out
    for path in sorted(STATIC.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".svg", ".webp",
                                       ".ttf", ".woff", ".woff2", ".gif", ".mp3", ".wav"):
            continue
        rel = path.relative_to(STATIC).as_posix()
        name = Path(rel).name
        stem = Path(rel).stem
        # 文件名是运行时拼出来的那些目录：`panel_settings.github_avatar()` 里
        # `f"avatars/{login}.png"`、`qt_theme.legend_pixmap()` 里中文名 → `legends/<名字>.svg`。
        # 这两种字面量永远搜不到（`legends/ash.svg`、`avatars/YtMour.png` 全文都没有），只能看
        # 目录名有没有当字符串常量出现（`AVATAR_DIR = PANEL_DIR / "static" / "avatars"`）。
        folder = Path(rel).parent.as_posix()
        folder_named = folder not in (".", "")
        hit = False
        for text in haystacks:
            if rel.replace("/", "\\") in text or rel in text or name in text:
                hit = True
                break
            # 代码里常写 `avatars` / `panel_name` 再自己拼扩展名
            if len(stem) >= 4 and stem in text:
                hit = True
                break
            if folder_named:
                for part in folder.split("/"):
                    if f'"{part}"' in text or f"'{part}'" in text:
                        hit = True
                        break
                if hit:
                    break
        if not hit:
            out.append(rel)
    return out


# ---------------------------------------------------------------- 走一遍

def dead_buttons():
    """**第 E 本账**：设置页里 `button` / `danger` / `link` 那些行，页上没有对应的
    `_press_<键>`。

    `SettingsPage.press(text)` 按名字找 `_press_<键>`，找不到就原样 return ——
    **Qt 的空信号不报错、不警告**，按下去什么都不发生。2026-12-21 第 83 轮抓出来 10 个键
    （试录、测试麦克风、检查更新、测试代理、更改数据位置、传到手机、删截图、清空数据、
    录入历史赛季、试听）；那一轮之前 C 本账只看「`_press_*` 存在但函数体是空的」，
    这一本看的是**根本没人接**。

    走源码而不是走窗口：`ROWS` 是模块级的，不用建窗口也数得清。"""
    import qt_settings

    have = {name[len("_press_"):] for name in dir(qt_settings.SettingsPage) if name.startswith("_press_")}
    rows = [row for rows in qt_settings.ROWS.values() for row in rows]
    out = []
    for row in rows:
        key, kind = str(row[0]), str(row[3] if len(row) > 3 else "")
        if kind in ("button", "danger", "link") and key not in have:
            out.append(f"{key}（{kind}，{row[1]}）")
    return sorted(set(out))


def pump(app, n):
    for _ in range(n):
        app.processEvents()


def sweep(app, win, fakes, live):
    """切九页、每页的子导航也各点一遍，每切一趟就地扫一遍控件树。
    返回扫过的 widget 总数（有重复，只当量级看）。"""
    import nav
    from PySide6.QtWidgets import QWidget, QPushButton

    total = 0
    for key, _ in nav.NAV:
        win.show_page(key)
        pump(app, 120)
        page = win.pages.currentWidget()

        # 主扫 + 子导航清单（清单先取好，点的时候会改树）
        total += _tally(app, win, page, fakes, live)
        btns = [b for b in page.findChildren(QPushButton)
                if b.objectName() == "evoNav" and b.isCheckable()] if page else []
        # 页里那一排 tab 也点一遍（`tab_buttons` / `tabs` 那种 dict）：「抄作业」那一栏、
        # 消息页五个 kind、数据页四张表都是这么切的，不点就只看得见第一栏
        seen_tabs = set()
        for holder in ([page] if page is not None else []) + list(page.findChildren(object)) if page else []:
            for attr in ("tab_buttons", "tabs"):
                got = getattr(holder, attr, None)
                if isinstance(got, dict) and id(got) not in seen_tabs:
                    seen_tabs.add(id(got))
                    for one in list(got.values())[:8]:
                        if one is None:
                            continue
                        try:
                            if callable(getattr(one, "click", None)):
                                one.click()
                            else:
                                one.clicked.emit()
                        except (RuntimeError, TypeError):
                            break
                    pump(app, 60)
                    total += _tally(app, win, page, fakes, live)

        # 工具页那四张卡也点一遍：`tools.apex_settings` 和 `ui_calibration.page` 是两个**懒建的壳**
        # （`ToolsRoot._build`），不点那两张卡就永远不存在，`qt_calibration` / `qt_apex_settings`
        # 那 7 个类报成全孤儿。卡不是 QPushButton（整张 QFrame 是按钮），所以单独找
        if key.split(".")[0] == "tools" and page is not None:
            import qt_tools

            btns = list(page.findChildren(qt_tools.ToolCard)) + btns
        for b in btns:
            try:
                if callable(getattr(b, "click", None)):
                    b.click()
                else:
                    # `ToolCard` 整张 QFrame 是按钮，没有 `click()` —— 直接发它那个信号
                    b.clicked.emit(b.endpoint())
            except RuntimeError:      # 页没了
                break
            pump(app, 90)
            total += _tally(app, win, page, fakes, live)
            win.show_page(key)
            pump(app, 40)

    total += _dialog_sweep(app, win, fakes, live)

    # 铃铛那一下：消息页**不在 `nav.NAV` 九项里**（网页那边铃铛是 header 上的 `<a>`，不是导航项），
    # 走上面那个循环永远切不过去 —— `MessagesPage` / `MessageItem` / `MessageIcon` 三个报成全孤儿
    bell = getattr(getattr(win, "sidebar", None), "bell", None)
    if bell is not None:
        try:
            bell.clicked.emit()
        except RuntimeError:
            pass
        else:
            pump(app, 150)
            total += _tally(app, win, win.pages.currentWidget(), fakes, live)

    # 看直播那一页也不在 `nav.NAV` 九项里（电竞页名单里点一位赛事进来，第 82 轮建的）。
    # 走主播那一版：主播名单是服务器现给的，不用挑一场赛事
    opener = getattr(win, "open_watch", None)
    if callable(opener):
        try:
            opener(None, solo=True)
        except Exception:  # noqa: BLE001  名单拿不到就当没有
            pass
        else:
            pump(app, 300)
            watch = win.pages.currentWidget()
            total += _tally(app, win, watch, fakes, live)
            # 再点一位在播的：`WatchPlayer` / `PlayerBar` / `DanmakuLook` 只有**点进一格**才建
            # （`StageCell.screen` 那块以前是个空 QWidget，第 82 轮才补 `set_player`）
            rows = watch.findChildren(QWidget)
            for one in rows:
                if type(one).__name__ == "SideRow" and not one.player().get("off"):
                    try:
                        watch.pick(one.player())
                    except Exception:  # noqa: BLE001
                        break
                    pump(app, 240)
                    total += _tally(app, win, watch, fakes, live)
                    break

    # 放一个录像那一页也不在 `nav.NAV` 九项里（录像页双击一张卡进来，第 82 轮建的）。
    # `qt_clips` 那五个类 + `qt_rec_edit` 那六个类全在这一页上
    if callable(getattr(win, "open_video", None)):
        rid = None
        try:
            import panel_recordings as PR

            cards = PR.entries()
            rid = cards[0].get("id") if cards else None
        except Exception:  # noqa: BLE001  没有录像就跳过
            pass
        if rid:
            try:
                win.open_video(rid)
            except Exception:  # noqa: BLE001
                pass
            else:
                pump(app, 300)
                total += _tally(app, win, win.pages.currentWidget(), fakes, live)

    # 四块「点开才有」的：
    #   战绩页双击一行 → 表下面那张 `MatchDetail`（队友两行 `MateLine`）
    #   开箱页点一行 → `PackDetail`
    #   电竞页那两个子页（`_load_sub`，训练赛积分榜那一行行的选手 `PlayerRow` / `PlayerCell`）
    #   战绩页「全体玩家」那一层（`RowsCard.set_view` 里的颁奖台 `Podium`）
    try:
        matches = win.page("matches")
    except Exception:  # noqa: BLE001
        matches = None
    if matches is not None:
        one_id = None
        for source in (getattr(matches, "_views", None), getattr(matches, "_rows", None)):
            for one in source or []:
                one_id = (one.get("id") or one.get("match_id") if isinstance(one, dict)
                          else getattr(one, "match_id", None))
                if one_id is not None:
                    break
            if one_id is not None:
                break
        if one_id is not None:
            try:
                matches.expand(str(one_id))
            except Exception:  # noqa: BLE001
                pass
            else:
                pump(app, 240)
                total += _tally(app, win, matches, fakes, live)
    try:
        packs = win.page("packs.page")
    except Exception:  # noqa: BLE001
        packs = None
    if packs is not None:
        if getattr(packs, "_loaded", True) is False and callable(getattr(packs, "reload", None)):
            try:
                packs.reload()
            except Exception:  # noqa: BLE001
                pass
            pump(app, 300)
        try:
            packs._row_clicked(0)
        except Exception:  # noqa: BLE001
            pass
        else:
            pump(app, 240)
            total += _tally(app, win, packs, fakes, live)
    try:
        esports = win.page("esports.page")
    except Exception:  # noqa: BLE001
        esports = None
    if esports is not None and callable(getattr(esports, "_load_sub", None)):
        for key in ("scrims", "weekly"):
            try:
                esports._load_sub(key)
            except Exception:  # noqa: BLE001
                continue
            pump(app, 300)
            total += _tally(app, win, esports, fakes, live)
    try:
        stats = win.page("stats")
    except Exception:  # noqa: BLE001
        stats = None
    if stats is not None and hasattr(stats, "pick_tab"):
        try:
            stats.pick_tab("all")
        except Exception:  # noqa: BLE001
            pass
        else:
            pump(app, 300)
            total += _tally(app, win, stats, fakes, live)

    # 侧边栏账户那一行 → 账户那一页（第 117 轮起是 `qt_account.AccountPage`，
    # 那个 460×520 的对话框只是没有页面那一层时的回落）。
    # ⚠ 原来这儿量的是 `win._account_dialog` —— 换成整页以后那个属性根本没有，
    # 回落成 `win` 自己，于是 `qt_account` 那 21 个类 + `AvatarDialog` 全算没挂
    opener = getattr(win, "open_account", None)
    if callable(opener):
        try:
            got = opener()
        except Exception:  # noqa: BLE001
            got = None
        else:
            pump(app, 240)
            target = got if isinstance(got, QWidget) else getattr(win, "_account_dialog", win)
            total += _tally(app, win, target, fakes, live)

    # 数据页第三个 tab（历史赛季，`qt_seasons` 那 21 个类）。
    # ⚠ 上面那趟只切了 `pick_tab("all")`；`sweep()` 里那个 tab 扫的是
    # `tab_buttons` / `tabs` 两个属性，`StatsRoot.tabs` 不在它自己那一层上 → 扫不到。
    # `ApproxTag` / `NumberCell` / `NumberForm` / `SeasonIssues` / `DetailToggle` / `SeasonDetail`
    # 六个只有这一层建得出来
    if stats is not None and hasattr(stats, "pick_tab"):
        seasons = getattr(stats, "seasons", None)
        #: ⚠ `season_stats` 那张表在验收库里是**空的** → `load_page()` 回空行 →
        #: 六个类（`ApproxTag` / `NumberCell` / `NumberForm` / `SeasonIssues` /
        #: `DetailToggle` / `SeasonDetail`）全建不出来。种一行进去（`tests/test_account.py:557`
        #: 那条 INSERT 的形状）—— 这本账量挂载点，不是量数据
        if seasons is not None and getattr(seasons, "_conn", None) is not None:
            try:
                #: ⚠ `approx` 那一列写 `top5,games`：`ApproxTag`（`:310` 15 格里那一枚「约」、
                #: `:609` 表里那一枚）只有这一列有值才建。`season` 那个值要**整数** ——
                #: `storage.season_rows()` 的排序键是 `-(r["season"] or 0)`，
                #: 塞「2026 赛季」那种字符串当场 `TypeError: bad operand type for unary -`
                conn = seasons._conn
                have = conn.execute("SELECT COUNT(*) FROM season_stats").fetchone()[0]
                if not have:
                    conn.execute("INSERT INTO season_stats (player_name, season, kind, games, read_at,"
                                 " status, approx) VALUES (?, ?, 'all', ?, ?, 'saved', 'top5,games')",
                                 ("Evo", 31, 20, "2026-12-01 12:00:00"))
                    conn.commit()
            except Exception:  # noqa: BLE001
                pass
        if seasons is not None and callable(getattr(seasons, "reload", None)):
            try:
                seasons.reload()
            except Exception:  # noqa: BLE001
                pass
        try:
            stats.pick_tab("seasons")
        except Exception:  # noqa: BLE001
            pass
        pump(app, 300)
        total += _tally(app, win, stats, fakes, live)
        #: 那一行「展开」的三角（`DetailToggle`）：`SeasonDetail` / `NumberForm` /
        #: `SeasonIssues` / `NumberCell` 四个只有展开那一行才建（`:861` 那个
        #: `card = SeasonDetail(detail, self.table)`），展开那一支走 `?open=<stat_id>`，
        #: 壳里是 `SeasonsPage._opened`。
        #: ⚠ 三条：① **先展开、再扫** —— 扫在展开前面就是类建出来了没人量；
        #: ② `DetailToggle` 是 `QLabel` 的子类、**没有 `click()`**，发它自己那个
        #: `clicked(int)`（和 `ToolCard` 一模一样）；
        #: ③ `table_row()` 把 `stat_id` 改名成 `id`（`panel_seasons.py:94`），
        #:    而且要读 `seasons._data`（`StatsRoot._data` 里没这一项）
        for one in stats.findChildren(QWidget):
            if type(one).__name__ != "DetailToggle":
                continue
            try:
                one.clicked.emit(int(getattr(one, "_stat_id", 0) or 0))
            except Exception:  # noqa: BLE001
                break
            pump(app, 200)
            try:
                rows = (getattr(seasons, "_data", None) or {}).get("shown") or [{}]
                stat_id = rows[0].get("id")
                if stat_id is not None:
                    seasons._opened = stat_id
                    seasons.reload()
            except Exception:  # noqa: BLE001
                pass
            pump(app, 240)
            total += _tally(app, win, stats, fakes, live)
            break

    # 第一运行那一族（`qt_ask`）：`win._ask_first_run()` 是挂在 `singleShot(0, …)` 上的，
    # 库里有战绩时七道门全过不了 → 一个 `AskCard` 都不建、`NameAskCard` 更不建
    # （它要 `question`）。所以直接拿一份**假的问题**建一遍 —— 这本账量的是挂载点，不是数据
    ask = getattr(win, "_ask_box", None)
    if ask is None and callable(getattr(win, "_ask_first_run", None)):
        try:
            win._ask_first_run()
        except Exception:  # noqa: BLE001
            pass
        pump(app, 200)
        ask = getattr(win, "_ask_box", None)
    #: ⚠ `question` 那一页（`NameAskCard`）要库里真有「该问名字」那个状态才建
    #: （`name_view()` 回 None），所以直接拿一份**假的问题**建 `AskDialog` ——
    #: 这本账量的是**挂载点**，不是数据（第 83 轮 `LIVE_ASK = False` 同一条理由）。
    #: `ask_dialog()` 那个工厂没有 `question=`（`:1168` 自己算），传进去是 TypeError
    try:
        import qt_ask  # noqa: PLC0415

        if ask is not None:
            total += _tally(app, win, ask, fakes, live)
        fake = qt_ask.AskDialog(win, conn=win._conn, rows=[],
                                question={"key": "name", "title": "叫什么名字？",
                                          "desc": "给别的玩家看的名字", "name": "", "ok": "就用这个"})
        pump(app, 200)
        total += _tally(app, win, fake, fakes, live)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ 提问那一趟没建出来：{e!r}")
    #: 回落那个 460×520 的对话框（`qt_cloud.CloudCard`）：侧边栏那颗现在走整页，
    #: 这一支只有探针进得来 —— 不单独调一次它永远算「有盘无客」
    if callable(getattr(win, "_account_dialog", None)):
        try:
            small = win._account_dialog()
        except Exception:  # noqa: BLE001
            small = None
        else:
            pump(app, 200)
            total += _tally(app, win, small, fakes, live)
    #: 换头像那个框（`AvatarDialog`）是懒建的（`page.avatar_dialog()`，`:1830`），
    #: 不点一次永远不存在
    acct = getattr(win, "_account_view", None)
    if acct is not None and callable(getattr(acct, "avatar_dialog", None)):
        try:
            acct.avatar_dialog()
        except Exception:  # noqa: BLE001
            pass
        else:
            pump(app, 200)
            total += _tally(app, win, acct, fakes, live)

    # 总览页那两个对话框：段位卡右上角「分享」（`ShareDialog` + `SharePreview`）、
    # 当前地图那张卡点开的「往后 48 小时的地图」（`ScheduleDialog` + `ScheduleGrid`）。
    # 都是点一下才建、`WA_DeleteOnClose` 自己删，遍历看不见
    try:
        overview = win.page("overview")
    except Exception:  # noqa: BLE001
        overview = None
    if overview is not None:
        for kind in ("share", "schedule"):
            try:
                if kind == "share":
                    overview.share_btn.click()
                else:
                    overview.maps_card.sched_open.emit()
            except Exception:  # noqa: BLE001  没数据时那个按钮是藏着的
                continue
            pump(app, 240)
            total += _tally(app, win, overview, fakes, live)
    return total


def _dialog_sweep(app, win, fakes, live):
    """对话框那一趟：`exec()` 堵掉，声明过的 `*Dialog` 挨个建一遍。

    前面九页那个循环看不见任何对话框 —— 它们要人点开才算挂。第 82 轮加这一趟：
    `NoticeCenter`（公告和更新日志，设置页那一行）里的 `NoticeTab` / `NoticeRow` /
    `NoticeLog` / `VersionBlock`、`qt_launch` 那两个弹窗、`qt_messages` 的 `ClearDialog`、
    `qt_notices_small` 的 `ApexConfigDialog` 这些都只有开了才数得着。

    要参数的那些（conn、parent、data）建不出就 `except` 掉 —— 本来就是「另算」那一档的补充。"""
    from PySide6.QtWidgets import QDialog, QWidget

    real_exec = QDialog.exec
    QDialog.exec = lambda self, *a, **k: 0
    opened = 0
    try:
        import qt_notice

        try:
            dialog = qt_notice.open_notice_center(win)
            pump(app, 120)
            opened += _tally(app, win, win, fakes, live)
            # 日志那一栏是懒的（`select("log")` 才去读 CHANGELOG.md）：`VersionBlock` 只有
            # 切过去才建出来
            dialog.select("log")
            pump(app, 120)
            opened += _tally(app, win, win, fakes, live)
            dialog.close()
            dialog.deleteLater()
        except Exception:  # noqa: BLE001  公告中心打不开不该带走整趟
            pass
        pump(app, 80)
        # **有主**的对话框：以前那一圈 `kind(win)` 建不出它们（要 conn / 要账号 / 要录像），
        # 于是「对话框」这一档一直挂着。第 83 轮挨个走真正的那个入口
        for label, call in (
            ("按日期清理（录像页）", lambda: win.page("recordings.page")._ask_range()),
            ("手动补记（开箱页）", lambda: win.page("packs.page").open_manual()),
            ("核对（开箱页）", lambda: win.page("packs.page").open_review()),
            ("任选日期（总览页）", lambda: _open_range_pick(win)),
            ("取消收藏（战绩页）", lambda: _open_unfav(win)),
            ("斗鱼登录（电竞页）", lambda: _open_login(win)),
            ("支持我（设置页）", lambda: _open_support(win)),
            ("段位徽章（总览页）", lambda: _grab_rank(win)),
            ("录像播放页和快速剪辑", lambda: _open_watch(app, win)),
        ):
            try:
                pump(app, 400)
                call()
            except Exception as exc:  # noqa: BLE001  哪一个打不开都报出来，别静默
                print(f"  ⚠ {label}：{type(exc).__name__}: {exc}")
                continue
            pump(app, 200)
            print(f"  ✓ {label}")
            opened += _tally(app, win, win, fakes, live)
            pump(app, 60)
        for name in sorted(CACHE):
            if not name.endswith("Dialog") or name in live:
                continue
            kind = resolve(name)
            if kind is None or not isinstance(kind, type) or not issubclass(kind, QDialog):
                continue
            try:
                widget = kind(win if issubclass(kind, QWidget) else None)
            except Exception:  # noqa: BLE001  要参数的那些建不出就算
                continue
            pump(app, 60)
            opened += _tally(app, win, widget, fakes, live)
            widget.deleteLater()
            pump(app, 20)
    finally:
        QDialog.exec = real_exec
    return opened


def _open_range_pick(win):
    """总览页范围选择：`RangePick` 那个小控件的 `_open()`。"""
    from PySide6.QtWidgets import QWidget

    page = win.page("overview")
    for widget in page.findChildren(QWidget):
        if type(widget).__name__ == "RangePick":
            widget._open()
            return True
    raise RuntimeError("总览页上没找到 RangePick")


def _open_unfav(win):
    """取消收藏那一档：`UnfavDialog` 要一个 `confirm` 里的录像 —— 直接建一个喂进去。"""
    import qt_matches
    from PySide6.QtWidgets import QWidget

    for widget in win.findChildren(QWidget):
        if type(widget).__name__ == qt_matches.UnfavDialog.__name__:
            return True
    page = win.page("matches")
    row = ((getattr(page, "_views", None) or [{}])[0])
    video = {"id": row.get("id"), "name": "2026-12-20_210000_排位_恶灵.mp4"}
    dialog = qt_matches.UnfavDialog(video, win)
    dialog.show()
    return True


def _open_watch(app, win):
    """**录像播放页 + 快速剪辑**（第 83 轮第九个入口）。

    以前这一整块审计从没打开过：`RecordingsPage.opened` 第 13 轮就在 emit、`qt_app.open_video()`
    第 60 轮就在调，可审计只走 `NAV` 那九页，`recordings_watch.page` 不在 `NAV` 里 ——
    于是 `qt_recordings_watch` 9 个类 + `qt_rec_edit` 的 `EditPanel` / `EditLane` / `Cut` /
    `PieceRow` / `ZoomBar` / `KeyframeMarks` 全部只被「声明」过。

    三步：找一部**整局**录像（`load_watch` 的 `edit` 非空 —— 片段 sidecar 带 `highlight` 的那种
    不算，`panel_recordings.edit_view` 只看 `item["clip"]` 为空的）→ `win.open_video(rid)` →
    点标题右边那个「快速剪辑」→ 塞两段进去，`Cut` 和 `PieceRow` 才真被建出来。

    ⚠ 塞那两段会走到 `EditLane.paintEvent`，那一行画字用 `QRectF`；这个模块的 `QtCore`
    import 里以前只有 `QRect` → `NameError` 抛穿 Qt 虚函数 → **整个进程段错误**
    （第 28 类坑，exit 3221226505，输出只剩一行）。已补 import。"""
    import panel_recordings as P
    import qt_recordings_watch

    root = P.folder()

    def whole():
        """整部录像的 rid（片段 sidecar 带 `highlight` 的那种不算）。"""
        for video in sorted(root.rglob("*.mp4")):
            rel = f"{video.parent.name}/{video.stem}"
            if (qt_recordings_watch.load_watch(rel, getattr(win, "_conn", None)) or {}).get("edit"):
                return rel
        return None

    rid = whole()
    if rid is None:
        # ⚠ 第 85 轮：`--quick` 一趟里前面那一组跑过 `qt_audit`，而 `make_recordings()`
        # 开头是 `shutil.rmtree(root / "recordings")` 再重造 —— 这一组接着跑的时候
        # 文件夹里可能正被重建、或者只剩高光片段，`edit_view` 全回 None、第九个入口
        # 直接 RuntimeError → `qt_rec_edit` 6 个类 + `qt_recordings_watch` 9 个类
        # 当场掉回「没挂的」那本账（`--quick` 里量到 19 个内联、单跑 0 个）。
        # 找不到就自己造一遍（`make_recordings` 是幂等的：先删后造）
        import qt_audit

        # ⚠ `make_recordings(root)` 的 `root` 是**数据目录**不是录像目录（它自己拼
        # `root / "recordings"`）—— 传 `P.folder()` 进去会造出 `recordings/recordings/`
        qt_audit.make_recordings(root.parent)
        rid = whole()
    if rid is None:
        raise RuntimeError("录像文件夹里没有整局录像（`edit_view` 全回 None，剪辑面板不建）")
    win.open_video(rid)
    pump(app, 400)
    page = getattr(win, "_rec_watch_page", None)
    if page is None or page.edit_toggle is None:
        raise RuntimeError(f"{rid}：播放页建出来了、快速剪辑那个按钮没有")
    page.edit_toggle.click()
    pump(app, 300)
    page.editor.set_view({"pieces": [[0.0, 12.5], [20.0, 35.0]]})
    pump(app, 200)
    return rid


def _open_support(win):
    """设置页「支持我」（`settings.html:808` 那三连）→ `SupportDialog`：三步，第三步才画
    `static/support/wechat-pay.jpg` 那张收款码。走 `_press_support` 那一路，`exec` 已经打桩。"""
    import qt_settings

    page = win.page("settings.page")
    if page is None:
        raise RuntimeError("设置页没建")
    dialog = qt_settings.SupportDialog(win)
    dialog.apply_theme()
    while dialog._step < 2:  # 0 → 1 → 2：第三步才 putPixmap
        dialog.advance()
    if dialog.face.pixmap() is None:
        raise RuntimeError("走到第三步了还是没图（static/support/wechat-pay.jpg 读不出来？）")
    return True


def _grab_rank(win):
    """总览页那张段位卡的**铭牌图**（`panel/static/ranks/<段>.webp`）有没有真画上去。
    `rank_division` 不在 `config/ranks.json` 的 `divisions` 里时 `ranks.score()` 返回 None
    → `rank_card` 是 None → `RankBadge.set_rank(None)` → 只剩字母徽章，webp 一张都没读。"""
    page = win.page("overview")
    if page is None:
        raise RuntimeError("总览页没建")
    badge = getattr(page, "rank_badge", None)
    if badge is None:
        raise RuntimeError("总览页上没那个 RankBadge")
    badge.repaint()
    if not badge._pixmaps:
        raise RuntimeError("铭牌图一张都没读（rank_card 是空的？）")
    sizes = {name: pix.width() for name, pix in badge._pixmaps.items()}
    if any(not width for width in sizes.values()):
        raise RuntimeError(f"读了但是空的：{sizes}")
    return sizes


def _open_login(win):
    """看直播页那颗「登录斗鱼看原画」→ `qt_login.open_login` + `douyu_login.save` 那道缝。"""
    page = win.page("esports_watch")
    if page is None or not getattr(page, "login", None):
        raise RuntimeError("看直播页上没那颗登录按钮")
    if not page._ask_login():
        raise RuntimeError(f"点了没开：提示 {page.hint.text()!r}")
    return True


def _tally(app, win, page, fakes, live):
    """一趟：数类型进 live，查这一趟里的假按钮。"""
    from PySide6.QtWidgets import QAbstractButton, QWidget
    from PySide6.QtCore import Qt

    n = 0
    for w in win.findChildren(QWidget):
        n += 1
        name = type(w).__name__
        live[name] = live.get(name, 0) + 1
        info = CACHE.get(name)
        if not info or not info["mouse"]:
            continue
        # ⚠ 两个不同的类可以同名：`qt_overview.ReviewBanner`（整条横幅自己接鼠标）和
        # `qt_stats_small.ReviewBanner`（框里那颗「去确认」是 `QPushButton`）——
        # 第 83 轮量到后者被当成假按钮报了，前者明明有 StrongFocus。所以：
        # ① 框里真有按钮的跳过（键盘走得到那颗）；② 账按 `模块.类名` 记，别互相盖
        if w.findChildren(QAbstractButton):
            continue
        if w.focusPolicy() == Qt.FocusPolicy.NoFocus and not w.accessibleName():
            fakes[f"{type(w).__module__}.{name}"] = f"{info['file']}:{name}（无焦点、无 accessibleName）"
        elif not info["key"]:
            fakes[f"{type(w).__module__}.{name}"] = f"{info['file']}:{name}（只有 mousePressEvent，没 keyPressEvent）"
    return n


def audit(db=None):
    """建窗口、走十一页，把四类账算成一个 dict。**只算不打印** —— `tests/test_qt_complete.py`
    直接调它，`main()` 负责打印。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path[:0] = [str(CODE), str(ROOT / "tools")]

    rep = {"classes": 0, "live": 0, "tallied": 0, "subtabs": 0, "dialogs": [],
           "inline": [], "fake": [], "empty": empty_pressers(), "assets": orphan_assets(),
           "buttons": dead_buttons()}

    import qt_app
    import qt_esports

    # 第 83 轮：电竞页画完名单会去问 218 个直播间谁在播（`set_statuses` 那条链）。
    # 真窗口要，这一本账不要 —— 它量的是**挂载点覆盖**，不是网络。不关的话那个后台线程
    # 会在扫页扫到一半时回来改格子（`deleteLater` 一堆卡），236 种 / 73 万个 widget
    # 当场掉到 228 / 55.7 万，七个类报成「没挂上」
    qt_esports.LIVE_ASK = False

    db = Path(db) if db else ACCEPT / "evo.db"
    # ⚠ ⚠ 第 88 轮：库指到验收库，**数据文件夹也得跟着指过去**。`run_all.py --one` 先
    # `import fake_game`、`EVO_DATA_DIR` 已经是这一组自己的空临时文件夹了 —— 不指过来就是
    # 「库是满的、`settings.json` 是空的」：六维图走 locked、消息 0 条、赛程没缓存，
    # `RadarLabel` / `ScheduleGrid` / `ScheduleDialog` / `Podium` / `NoticeRow` /
    # `MessageItem` 六个类报成孤儿。单跑过、`run_all` 挂，差的就这么一句（`qt_audit.set_data_dir`）
    import qt_audit  # noqa: PLC0415

    if db.is_file():
        qt_audit.set_data_dir(db.parent)
    app, win = qt_app.build(["--db", str(db)] if db.is_file() else [])
    pump(app, 180)

    # ⚠ 第 82 轮：offscreen 平台上整棵树 `isVisible()` 都是 False，`showEvent` 一个都不发。
    # `StatsPage` 那一页是 `defer=True`，取数挂在 `showEvent` 上（第 80 轮补的）——
    # 不 `show()` 一次，四张卡片全是空的，`AvatarIcon` / `StatLine` / `SpreadBar` /
    # `LegendCell` / `MateRow` 那二十来个类全报成「有盘无客」。
    # `win.show()` 在 offscreen 上不占屏幕、不动鼠标（鼠标那条规矩禁的是 SetForegroundWindow /
    # SetCursorPos / mouse_event）。`resize` 是为了让 sizeHint 是真的，不是 100×30
    win.resize(1440, 900)
    win.show()
    pump(app, 240)

    live, fakes = {}, {}
    rep["classes"] = len(CACHE)
    rep["tallied"] = sweep(app, win, fakes, live)
    rep["live"] = len(live)
    rep["fake"] = sorted(fakes.values())

    # 基类那一条：`qt_everyone.Card` 自己从不实例化 —— 四个卡片类（`RowsCard` / `YouCard` /
    # `TiersCard` / `TableCard`）全继承它。子类挂上了，基类就是挂上了（传递的，最多走 6 层）
    kids = {}
    for name, info in CACHE.items():
        for base in info["bases"]:
            kids.setdefault(base, []).append(name)

    def covered(name, depth=0):
        if depth > 6:
            return False
        return any(kid in live or covered(kid, depth + 1) for kid in kids.get(name, ()))

    def settled(name, info):
        """这一个类「算挂上了」吗：自己活着、被子类带上去了、`_` 开头的内部类、本来就不是控件。"""
        return name in live or name.startswith("_") or not is_widget(name) or covered(name)

    for name, info in sorted(CACHE.items()):
        if settled(name, info):
            continue
        is_dialog = name.endswith("Dialog") or "QDialog" in info["bases"]
        row = f"{info['file']}:{name}"
        (rep["dialogs"] if is_dialog else rep["inline"]).append(row)

    # ⚠ 第 118 轮加的一本**模块账**（F）。`declared_classes()` 是 `code/qt_*.py` 整目录扫的，
    # 所以新模块（第 116–117 轮那五个：`qt_seasons` / `qt_ask` / `qt_account` /
    # `qt_recordings_watch` / `qt_esports_watch`）自动就在账里 —— 但「在账里」不等于
    # 「扫到了」：一个模块的类整本一个都没挂上时，A 那两本只会报成一堆孤儿，看不出是
    # 「这一页整个没被走到」。这一本按文件把「声明几个 / 挂上几个」摆出来。
    per = {}
    for name, info in CACHE.items():
        row = per.setdefault(info["file"], {"declared": 0, "live": 0})
        row["declared"] += 1
        row["live"] += 1 if settled(name, info) else 0
    rep["modules"] = dict(sorted(per.items()))
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.db:
        os.environ["EVO_DATA_DIR"] = str(Path(args.db).parent)

    rep = audit()
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0

    print(f"\n  声明的类 {rep['classes']} 个；窗口里活着 {rep['live']} 种"
          f"（累计扫到 {rep['tallied']} 个 widget）\n")
    for label, key in (("A 内联组件没挂上", "inline"),
                       ("A 对话框（要人点开才算挂，另算）", "dialogs"),
                       ("B 假按钮", "fake"),
                       ("C 空的 _press_*", "empty"),
                       ("D 素材有盘无客", "assets"),
                       ("E 设置页按钮没人接", "buttons")):
        rows = rep[key]
        print(f"  ── {label}：{len(rows)}")
        for r in rows:
            print(f"       {r}")
        print()
    #: F：按文件摆（声明几个类、算挂上几个）。差着的那些单独列在最前面 ——
    #: 新模块（第 116–117 轮那五个）第一次进来就走这一条，整本没挂上的一眼看得见
    short = {name: row for name, row in rep["modules"].items() if row["declared"] != row["live"]}
    print(f"  ── F 模块覆盖：{len(rep['modules'])} 个 `code/qt_*.py`、"
          f"{sum(row['declared'] for row in rep['modules'].values())} 个类、"
          f"整本没挂上的 {len(short)} 个文件")
    for name, row in short.items():
        print(f"       ⚠ {name:<26} {row['live']} / {row['declared']}")
    for name, row in rep["modules"].items():
        print(f"       {name:<26} {row['live']} / {row['declared']}"
              f"{'' if name in short else '  ✓'}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())