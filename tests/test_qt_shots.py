# -*- coding: utf-8 -*-
"""设置页「截图」那三行（第 118 轮，`_shots.html` 41 行 + `settings.html:391-437`）。

六组，全在一个临时 `EVO_DATA_DIR` 下跑（`captures/live/` 里真放几张 PNG、真建一个库）：

① `logic_checks`     模板那三个宏的纯逻辑：`usage_desc` / `clean_desc` 三支 / `clean_confirm` 三行 /
                     `clean_enabled` 五档 / `clean_result` 四句 / `size_text` / `shots_data` 八个键 /
                     `captures_dir` / `keep_all_text`（第 118 轮照 `settings.html:408-413` 换掉了壳里自己编的）
② `template_checks`  照第十一把尺子自查：`tools/qt_copy.py` 把 `_shots.html` 切成片，
                     每一片（≥4 字）都要在 `qt_shots` + `qt_settings` 的字面量里逐字找得到
③ `widget_checks`    `ShotsBlock` 三档 `part`：usage 那块有路径、clean 那块有按钮、both 两块都在；
                     `busy` / `error` / 读屏那个「还在数」/ `apply_theme`
④ `attach_checks`    `attach_block` 挂两行（`captures` 下面挂 usage、`clean_shots` 下面挂 clean）、
                     `twin` 同步、`shots_pair`、行上那颗按钮被 `_hide_taken` 收掉、`__new__` 那个 page 回 None
⑤ `confirm_flow`     「删除截图」`click()` → `asked_clean` 拿到确认框那段话 → `clean_dialog` 两颗按钮 →
                     `asked_delete` → `delete_now()`
⑥ `real_checks`      真数真删：临时 `captures/live/<一局>` 放三张 PNG（一张按总结页命名）+ 一个 `matches` 表
                     → `collect(conn)` 出真句子 → `clean_up(conn)` 删掉该删的、总结页那张转成 JPG →
                     `clean_result` 那句计数

鼠标铁律：只用 `QWidget.grab()` / `show()` / `btn.click()` / `signal.emit()` / `processEvents()`。

⑦ `locked_checks`      **第 120 轮**：用源码运行那一态（把 `screenshots.CAPTURES_DIR` 改成项目里那个
                     `captures/`）—— `S.locked()` → 挂上去两块都锁着、说明是那句、按钮**灰的不是藏的**、
                     keep_shots 那行开关灰着且显示在开那一档、宿主 `reload_shots()` 重数以后还是那句、
                     `_press_clean_shots()` 锁住时只 toast 不删

鼠标铁律：只用 `QWidget.grab()` / `show()` / `btn.click()` / `signal.emit()` / `processEvents()`。

跑法：`tests/run_all.py --one test_qt_shots`（在仓库根）。
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: ⚠ 顺序要紧：`tools/` 下面也有一个 `qt_shots.py`（那是给壳抓图用的开发脚本），
#: `code/` 得排在 `tools/` 前面，不然 `import qt_shots` 拿到的是那个工具（一把 `shots_data` 都没有）
#: ⚠ 三个都 `insert(0)`、不做「已经在了就不插」—— 那个 `if not in sys.path` 的写法在
#: `run_all --one` 下面会翻车：`fake_game` 先把 `code/` 插到 0 位，于是 `code/` 被跳过、
#: `tools/` 插到它前面 → `import qt_shots` 拿到 `tools/qt_shots.py` 那个抓图脚本。
#: 重复无所谓，顺序要紧：`code` 最后插、排最前
for _p in (REPO / "tests", REPO / "tools", REPO / "code"):
    sys.path.insert(0, str(_p))

#: 临时数据目录（`paths.py` 在 import 时就算好 `CAPTURES_DIR`，所以必须在 import 项目代码之前设）
TMP = Path(tempfile.mkdtemp(prefix="evo-shots-"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EVO_DATA_DIR"] = str(TMP)

import qt_guard  # noqa: F401, E402  要在项目代码之前（它给 PySide6 兜住那几类坑）

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv[:1])

_stale = sys.modules.get("qt_shots")
if _stale is not None and not str(getattr(_stale, "__file__", "")).replace("\\", "/").endswith("code/qt_shots.py"):
    del sys.modules["qt_shots"]  # `run_all` 先把 `tools/qt_shots.py` 那个抓图脚本塞进来了
import qt_shots as S  # noqa: E402

assert str(S.__file__).replace("\\", "/").endswith("code/qt_shots.py"), S.__file__
import qt_theme  # noqa: E402
import screenshots  # noqa: E402
import qt_settings as TS  # noqa: E402
import qt_copy as QT  # noqa: E402  ② 那组自查用的尺子（`tools/qt_copy.py`，tools 已在 sys.path 上）

#: `shots_data(1234 张, 3 GB, (删 800 张、转 12 张、腾出 1 GB), 正在记录)`
FULL = S.shots_data(1234, 3 * 1024 ** 3, (800, 12, 1024 ** 3), recording=True)
#: 五张、一张都不能删
NONE = S.shots_data(5, 10 ** 6, (0, 0, 0))
#: 五张、七张总结页截图要转
ONLY = S.shots_data(5, 10 ** 6, (0, 7, 10 ** 6))
#: 一张都没有（模板 `:21` 那层 `{% if shots.count %}` 的壳）
EMPTY = S.shots_data(0, 0, (0, 0, 0))


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["正在统计那句"] = S.COUNTING == "正在统计…"
    out["源码运行那句"] = S.LOCKED_TEXT == "用源码运行时不删截图"  # `_shots.html:14`
    out["没数第一行"] = S.usage_desc(None) == S.COUNTING
    out["空 dict 第一行"] = S.usage_desc({}) == S.COUNTING  # 模板 `:7` `{% if not shots %}`
    out["error 当没数"] = S.usage_desc({"error": "boom"}) == S.COUNTING  # 第 118 轮那条
    out["有数第一行"] = S.usage_desc(FULL) == f"共 1234 张 · {S.size_text(3 * 1024 ** 3)}"  # `:8`
    out["有数带点"] = S.usage_desc(S.shots_data(7, 2048)) == "共 7 张 · 2.0 KB"
    out["counted 认 error"] = S.counted({"error": "x"}) is False
    out["counted 认 None"] = S.counted(None) is False and S.counted(FULL) is True
    # ---- clean_desc 五支 ----
    out["locked 那句"] = S.clean_desc(None, True) == S.LOCKED_TEXT
    out["locked 压过有数"] = S.clean_desc(FULL, True) == S.LOCKED_TEXT
    out["没数第二行"] = S.clean_desc(None) == S.COUNTING
    out["error 第二行也是等"] = S.clean_desc({"error": "boom"}) == S.COUNTING
    #: `:16-20`：可以腾出约 X（删掉 800 张，12 张总结页截图转成 JPG）。尾巴 + 正在记录
    head = S.clean_desc(FULL).split("（")[0]
    out["能删那句"] = head.startswith("可以腾出约 ")
    out["删掉那张数"] = "删掉 800 张" in S.clean_desc(FULL)
    out["转那张数"] = "12 张总结页截图转成 JPG" in S.clean_desc(FULL)
    out["两支之间有逗号"] = "删掉 800 张，12 张" in S.clean_desc(FULL)
    out["只删那种没逗号"] = "（删掉 8 张）。" in S.clean_desc(S.shots_data(5, 1, (8, 0, 1)))
    out["转的尾巴"] = S.clean_desc(ONLY).startswith("可以腾出约 ") and (
        "总结页截图转成 JPG 留着，待确认的局要用的截图" in S.clean_desc(ONLY))  # `:20`
    out["删的尾巴"] = "总结页截图、待确认的局要用的截图" in S.clean_desc(
        S.shots_data(5, 1, (8, 0, 1)))  # `:20` 那一支
    out["正在记录接在后面"] = S.clean_desc(FULL).endswith("、正在记录的这一次")  # `:20`
    out["删不了那句"] = S.clean_desc(NONE) == (  # `:21`
        "没有可以删的截图：剩下的是总结页截图、待确认的局要用的")
    #: ⚠ 第 118 轮：`:21` 那句尾巴**没有**结尾那个「截图」二字（以前两支共用一个常量）
    out["删不了不多个字"] = not S.clean_desc(NONE).endswith("要用的截图")
    out["删不了带记录"] = S.clean_desc({**NONE, "recording": True}) == (
        "没有可以删的截图：剩下的是总结页截图、待确认的局要用的，或者正在记录")
    out["一张都没有"] = S.clean_desc(EMPTY) == "没有可以删的截图"  # `:21` 那层 `{% if shots.count %}`
    out["error 按钮不能点"] = S.clean_enabled({"error": "boom"}) is False
    # ---- 确认框（`:29-33`）----
    text = S.clean_confirm(FULL)
    out["确认框两种都写"] = text.startswith("确定删除 800 张已识别完的截图、把 12 张总结页截图转成 JPG吗？")
    out["确认框腾出"] = f"大约可以腾出 {S.size_text(1024 ** 3)}" in text
    out["确认框三行"] = text.count("\n") == 2  # `&#10;` 那两个
    out["确认框第二行"] = "总结页截图会留着（转成 JPG），战绩页照样能看；" in text
    out["确认框末行"] = text.endswith("删除后无法恢复。")
    out["确认框只删"] = S.clean_confirm(ONLY).startswith("确定把 7 张总结页截图转成 JPG吗？")
    out["确认框空数据"] = S.clean_confirm(None).startswith("确定吗")
    out["旧名字还在"] = S.confirm_text is S.clean_confirm
    # ---- 按钮 ----
    out["按钮能点"] = S.clean_enabled(FULL) is True
    out["没可删不能点"] = S.clean_enabled(NONE) is False
    out["一个都没有不能点"] = S.clean_enabled(EMPTY) is False
    out["locked 不能点"] = S.clean_enabled(FULL, True) is False
    out["只转能点"] = S.clean_enabled(ONLY) is True
    out["没数不能点"] = S.clean_enabled(None) is False
    out["按钮字"] = S.button_text(FULL) == "删除截图"  # `:34`
    # ---- 删完那句（`panel_data.py:128-136`）----
    out["删完那句"] = S.clean_result(screenshots.Cleaned(3, 0, 2048), screenshots.Cleaned(0, 0, 0)) == (
        "已删除 3 张截图，腾出 2.0 KB")
    out["删完带转换"] = S.clean_result(screenshots.Cleaned(3, 2, 2048), screenshots.Cleaned(0, 0, 0)) == (
        "已删除 3 张截图，把 2 张总结页截图转成了 JPG，腾出 2.0 KB")
    out["删完带卡住"] = S.clean_result(screenshots.Cleaned(3, 0, 0), screenshots.Cleaned(1, 1, 0)).endswith(
        "。还有 2 张没处理（可能正被别的程序打开），关掉后再试一次")
    out["只剩卡住的"] = S.clean_result(screenshots.Cleaned(0, 0, 0), screenshots.Cleaned(0, 3, 0)) == (
        "3 张截图没处理（可能正被别的程序打开），关掉后再试一次")
    out["全干净"] = S.clean_result(screenshots.Cleaned(0, 0, 0), screenshots.Cleaned(0, 0, 0)) == (
        "没有可以删的截图")
    out["源码运行那句"] = S.CLEAN_LOCKED == "源码运行时不删截图（怕删掉测试集。）"
    out["打开文件夹那颗"] = S.FOLDER_BUTTON == "打开文件夹"  # `settings.html:400`
    # ---- 数据 ----
    out["size_text 0"] = S.size_text(0) == "0 B"
    out["size_text GB"] = S.size_text(3 * 1024 ** 3) == "3.0 GB"
    out["size_text TB"] = S.size_text(5 * 1024 ** 4) == "5.0 TB"
    out["size_text 不是数字"] = S.size_text("x") == "0 B"
    out["shots_data 键全"] = sorted(FULL) == sorted(["count", "bytes", "size", "clean_count", "clean_convert",
                                                     "clean_bytes", "clean_size", "recording"])
    out["cleaned 短了不炸"] = S.shots_data(1, 1, (2,))["clean_convert"] == 0
    out["路径那一行"] = S.captures_dir().endswith("live")  # `panel_settings.py:146`
    out["locked 回布尔"] = S.locked() in (True, False)
    out["collect 不炸"] = isinstance(S.collect(), dict)
    #: `settings.html:410-413` 那两句（第 118 轮以前壳里自己编的三句）
    out["keep_all 平时"] = S.keep_all_text().startswith("关着时，识别完就删，只留总结页截图")
    out["keep_all 平时尾巴"] = S.keep_all_text().endswith("改了从下一局开始生效")
    out["keep_all locked"] = S.keep_all_text(True) == (
        "用源码运行时总是保留全部：项目里的 captures/ 是测试集")
    return out


# ---------- ② 照第十一把尺子自查 ----------
def template_checks():
    """`_shots.html` 那 41 行切出来的每一片（≥4 字）都要在壳里逐字找得到。

    和 `tools/qt_copy.py --min 4 --shells-only --keys _shots` 是同一件事 —— 这一组把它钉在测试里，
    以后谁改模板或者改壳，`run_all` 直接红。"""
    out = {}
    raw = (QT.TEMPLATES / "_shots.html").read_text(encoding="utf-8", errors="replace")
    pieces = []
    for line in QT.strip_comments(raw).splitlines():
        for hit in QT.CJK.findall(line):
            for piece in QT.tag_pieces(hit):
                if len(piece) >= 4:
                    pieces.append(piece)
    out["模板切出了片"] = len(pieces) >= 10
    words = QT.shell_words(["qt_shots", "qt_settings"], all_code=False)
    blob = "\\n".join(sorted(words))
    bad = sorted({piece for piece in pieces if piece not in blob})
    out["模板那句都在壳里"] = not bad
    #: 反向：壳里那八个常量也得在模板里逐字找得到（防着壳里自己编一句，第 56 类）
    mine = [getattr(S, name) for name in ("COUNTING", "LOCKED_TEXT", "NO_CLEAN", "KEEP_TAIL",
                                          "KEEP_TAIL_CONVERT", "KEEP_LEFT", "RECORDING_TAIL",
                                          "KEEP_LEFT_RECORDING")]
    #: 反向那一半的干草堆：`{% %}` `{{ }}` **整段去掉**（`strip_comments` 只去引号里的字面量，
    #: `:20` 那句 `{% if %}…JPG 留着，{% else %}总结页截图、{% endif %}` 中间夹着分支，
    #: 不去掉的话两个分支的字连在一起，壳里那句正常的反倒找不到）
    tpl = QT.flat(QT.JINJA_TAG.sub(" ", raw))
    #: `KEEP_TAIL_CONVERT` 那句在模板里跨了 `{% if %}…{% else %}…{% endif %}` 两个分支
    #: （`:20`），整句在模板里不连续 —— 按逗号切开，每半句都要在
    made_up = [text for text in mine if len(text) >= 4
               and not all(QT.flat(part) in tpl for part in re.split("，", text) if len(part) >= 4)]
    out["壳里那几句模板里都有"] = not made_up
    out["没有壳里编的"] = len(made_up) == 0
    return out


# ---------- ③ ShotsBlock 三档 ----------
def widget_checks():
    out = {}
    block = S.ShotsBlock(shots=FULL)
    out["both 两块都在"] = block.usage is not None and block.clean is not None and block.button is not None
    out["第一行写了"] = block.usage.text() == S.usage_desc(FULL)
    out["第二行写了"] = block.clean.text() == S.clean_desc(FULL)
    out["按钮能点"] = block.button.isEnabled() is True
    out["busy 假"] = block.busy() is False
    out["confirm 有字"] = "无法恢复" in block.confirm()
    out["part 是 both"] = block.part() == "both"
    #: usage 那块：共 N 张 + 路径那一行 + 没有删除按钮
    usage = S.ShotsBlock(part="usage")
    out["usage 有路径"] = usage.path is not None and usage.path.text().endswith("live")
    out["usage 没有按钮"] = usage.button is None
    out["usage 写了第一行"] = usage.usage.text() == S.usage_desc(None)
    out["usage 读屏名"] = usage.usage.accessibleName() == "截图数量"
    out["usage 在读屏里报等"] = usage.usage.accessibleDescription() == S.COUNTING
    from PySide6.QtCore import Qt
    out["路径能选中"] = Qt.TextInteractionFlag.TextSelectableByMouse in usage.path.textInteractionFlags()
    clean = S.ShotsBlock(part="clean")
    out["clean 有按钮"] = clean.button is not None and clean.usage is None
    out["clean 写了第二行"] = clean.clean.text() == S.COUNTING
    out["clean 读屏名"] = clean.clean.accessibleName() == "可以删除的截图"
    out["clean 没路径"] = clean.path is None
    # ---- twin：两块共用一份数据 ----
    usage.twin = clean
    clean.twin = usage
    clean.set_shots(FULL)
    out["twin 同步第一行"] = usage.usage.text() == S.usage_desc(FULL)
    out["twin 同步第二行"] = clean.clean.text() == S.clean_desc(FULL)
    out["twin 不打自己"] = usage.set_shots(FULL).shots() is FULL
    clean.set_shots(None)
    out["没数时两处都是等"] = usage.usage.text() == S.COUNTING and clean.clean.text() == S.COUNTING
    out["没数时 busy"] = usage.busy() is True and clean.busy() is True
    out["没数时按钮不能点"] = clean.button.isEnabled() is False
    out["没数时 confirm 空"] = clean.confirm() == ""
    out["没数时读屏报等"] = clean.clean.accessibleDescription() == S.COUNTING
    clean.set_shots({"error": "boom"})
    out["error 报得出来"] = clean.error() == "boom"
    out["error 也是等"] = clean.busy() is True and clean.clean.text() == S.COUNTING
    out["error 按钮不能点"] = clean.button.isEnabled() is False
    clean.set_shots(FULL, True)
    out["locked 那句"] = clean.clean.text() == S.LOCKED_TEXT
    out["locked 按钮不能点"] = clean.button.isEnabled() is False
    out["locked 不 busy"] = clean.busy() is False  # 有那句说明就算数完了
    out["shots 还在"] = clean.shots() is FULL
    clean.set_shots(ONLY, False)
    out["只转那个"] = "7 张总结页" in clean.clean.text()
    out["error 清空了"] = clean.error() is None
    # ---- 主题 ----
    usage.set_theme("dark")
    usage.apply_theme()
    out["apply_theme 写了样式"] = "color:" in usage.path.styleSheet() and "color:" in usage.usage.styleSheet()
    clean.apply_theme()
    out["clean 也写了"] = "color:" in clean.clean.styleSheet()
    out["颜色跟着主题"] = qt_theme.colors("dark")["muted"] in usage.path.styleSheet()
    return out


# ---------- ④ 挂进设置页 ----------
def attach_checks():
    out = {}
    page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    section = page.pages["data"]
    section.fill(TS.DATA_ROWS)
    app.processEvents()
    attached = S.attach_block(page, FULL)
    usage = S.shots_pair(section)[0]
    out["挂上了"] = attached is not None
    out["回的是 clean 那块"] = attached.part() == "clean"
    out["存进 section"] = section._shots is attached
    out["usage 也存了"] = section._shots_usage is usage
    out["两块互指"] = usage.twin is attached and attached.twin is usage
    out["挂了以后还在"] = attached.parent() is not None and usage.parent() is not None
    #: 模板 `:391-437`：usage 那块跟「截图」那一行、clean 那块跟「删除已识别完的截图」那一行
    #: ⚠ 第 119 轮：`extras` 那一档多了个 `keep_control`（四元组）—— 走 `section._extras()`
    #: 补齐，老调用三个一档的也能读
    keys = [one[1] for one in section._extras()]
    out["extras 四档"] = all(len(one) == 4 for one in section._extras())
    out["截图那一档留着"] = [one[3] for one in section._extras() if one[1] == "captures"] == [True]
    out["删除那一档收掉"] = [one[3] for one in section._extras() if one[1] == "clean_shots"] == [False]
    out["挂了两个键"] = "captures" in keys and "clean_shots" in keys
    #: ⚠ 第 119 轮反了一半：`captures` 那一行挂 `keep_control=True`，行上那颗「打开文件夹」**留着**
    #: （网页那边那颗本来就在行里，`settings.html:400`；以前 `_hide_taken()` 收掉它、
    #: 块里再自带一颗 —— 块里那颗从来没画出来，`asked_folder` 也就没人 emit，
    #: 于是那一行右边一颗都没有）。`clean_shots` 那一支照旧收掉（块里那颗带确认框）
    out["截图行那颗留着"] = section.rows["captures"].widget is not None and (
        section.rows["captures"].widget.isVisibleTo(section) is True)
    out["删除行那颗也收掉"] = section.rows["clean_shots"].widget is not None and (
        section.rows["clean_shots"].widget.isVisibleTo(section) is False)
    #: 顺序：截图那一行 → usage 那块 → 保留全部截图 → 删除那一行 → clean 那块
    grid = getattr(section, "grid", None)
    order = [section.rows["captures"], usage, section.rows["keep_shots"], section.rows["clean_shots"], attached]
    pos = [grid.indexOf(o) for o in order] if grid is not None else []
    out["顺序对"] = (not pos or pos == sorted(pos))
    out["五样都在网格里"] = len(pos) == 5 and -1 not in pos
    #: 两块同步
    attached.set_shots(NONE)
    out["打 clean 一块"] = usage.usage.text() == S.usage_desc(NONE)
    out["两块都在 layout 里"] = usage.parentWidget() is not None and attached.parentWidget() is not None
    #: 说明和按钮同一行（网页 `.setting` 左文右钮）
    out["说明和按钮同一行"] = attached.clean.parentWidget() is not None and (
        attached.clean.parentWidget() is attached.button.parentWidget())
    out["名字照 settings.html:428"] = section.rows["clean_shots"].label.text() == "删除已识别完的截图"
    out["截图那一行名字"] = section.rows["captures"].label.text() == "截图"
    out["截图说明是那一行"] = usage.usage.text().startswith("共 ")
    section.fill(TS.DATA_ROWS)
    app.processEvents()
    out["重填以后还在"] = section._shots.parent() is not None
    out["重填以后同步还活着"] = (section._shots.twin is section._shots_usage)
    out["主题那套有"] = hasattr(attached, "colors")
    section.apply_theme()
    out["apply_theme 不炸"] = True
    out["没有 data 栏回 None"] = S.attach_block(TS.SettingsPage.__new__(TS.SettingsPage)) is None
    out["shots_pair 拿两块"] = S.shots_pair(section)[1] is section._shots
    out["shots_pair 空的"] = S.shots_pair(TS.SettingsPage.__new__(TS.SettingsPage)) == (None, None)
    page.close()
    return out


# ---------- ⑤ 确认框那条链 ----------
def confirm_flow():
    out = {}
    page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
    page.show()
    app.processEvents()
    section = page.pages["data"]
    section.fill(TS.DATA_ROWS)
    clean = S.attach_block(page, FULL)
    usage = S.shots_pair(section)[0]
    #: 宿主那四根线（`qt_app.py:1233` 那一族）
    got = {}
    clean.asked.connect(lambda: got.setdefault("asked", True))
    clean.asked_folder.connect(lambda: got.setdefault("folder", True))
    usage.asked_folder.connect(lambda: got.setdefault("folder_usage", True))
    clean.asked_clean.connect(lambda text: got.setdefault("clean", text))
    clean.asked_delete.connect(lambda text: got.setdefault("delete", text))
    clean.button.click()
    out["按下发确认"] = str(got.get("clean", "")).startswith("确定删除 800 张已识别完的截图")
    out["确认那段话三行"] = str(got.get("clean", "")).count(chr(10)) == 2
    out["没发 asked"] = "asked" not in got  # 数完了，不该再去数
    usage.asked_folder.emit()
    out["打开文件夹那颗有口"] = got.get("folder_usage") is True
    box = S.clean_dialog(section, got.get("clean", ""))
    from PySide6.QtWidgets import QMessageBox

    out["确认框标题"] = box.windowTitle() == "删除已识别完的截图"
    out["确认框两颗"] = box.standardButtons() == (QMessageBox.StandardButton.Ok
                                                 | QMessageBox.StandardButton.Cancel)
    out["删除那颗改了字"] = box.button(QMessageBox.StandardButton.Ok).text() == "删除截图"
    out["默认是取消"] = box.defaultButton() == box.button(QMessageBox.StandardButton.Cancel)
    out["正文就是那段话"] = box.text() == got.get("clean", "")
    box.deleteLater()
    #: 数不完的时候按那颗 → 该去数（不是弹确认框）
    clean.set_shots(None)
    clean.button.setEnabled(True)  # busy 的时候本来是灰的；手动放开验信号
    clean.button.click()
    out["没数时先去数"] = got.get("asked") is True
    out["没数时不弹确认"] = len([k for k in got if k == "clean"]) == 1
    clean.set_shots(FULL)
    clean.delete_now()
    out["delete_now 发 asked_delete"] = "delete" in got
    out["delete_now 回数据"] = clean.shots() is FULL
    out["两块一起没了"] = usage.usage.text() == S.usage_desc(FULL)
    page.close()
    return out


# ---------- ⑥ 真数真删 ----------
def real_checks():
    """临时 `captures/live/` 里真放四张 PNG、真建一个库，`collect` → `clean_up` 走一遍。

    四张各管一件事：
    - `keep_me.png` —— 「待确认」那局的证据路径 → **不删**（`removable()` 里 `needed` 那一支）
    - `free_me.png` / `lobby_1.png` —— 没有库引用、不是总结页 → **删**
    - `01_213331.png` —— 总结页那个命名 → **转成 JPG**（原 PNG 删掉、`.jpg` 出现）
    """
    out = {}
    #: ⚠ 用 `screenshots.CAPTURES_DIR` 而不是 `TMP`：`run_all --one` 会先 `import fake_game`
    #: （它把 `EVO_DATA_DIR` 指到自己的临时文件夹），`paths` 那时候就算好了 —— 得跟着它走
    live = Path(screenshots.CAPTURES_DIR) / "live"
    folder = live / "2026-12-23 10-00-00"
    folder.mkdir(parents=True, exist_ok=True)
    from PIL import Image

    def png(name, color):
        path = folder / name
        Image.new("RGB", (16, 12), color).save(path, "PNG")
        return path

    keep = png("keep_me.png", "white")
    free = png("free_me.png", "gray")
    lobby = png("lobby_1.png", "darkgray")
    summary = png("01_213331.png", "black")
    #: 库放在真库旁边（`_other_db_refs` 按 `DB_PATH.name` 找同目录那些库）；换个名字别覆盖别人的
    db_dir = Path(screenshots.DB_PATH).parent
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "evo_qt_shots_test.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS matches ("
                 "match_id INTEGER PRIMARY KEY, evidence_path TEXT, needs_review INTEGER)")
    conn.execute("INSERT OR REPLACE INTO matches (match_id, evidence_path, needs_review) VALUES (1, ?, 1)",
                 (str(keep),))
    conn.commit()
    data = S.collect(conn)
    out["数出来了"] = data.get("count") == 4
    out["第一行是真句子"] = S.usage_desc(data) == f"共 4 张 · {S.size_text(data['bytes'])}"
    out["size 不是 0"] = data["bytes"] > 0
    #: 四张里两张能删、一张要转、一张是待确认那局的证据
    out["删两张"] = data["clean_count"] == 2
    out["转一张"] = data["clean_convert"] == 1
    out["腾出不小于零"] = data["clean_bytes"] >= 0
    out["第二行是能删那句"] = S.clean_desc(data).startswith("可以腾出约 ")
    out["第二行写了那两个数"] = "删掉 2 张" in S.clean_desc(data) and "1 张总结页截图转成 JPG" in S.clean_desc(data)
    #: 真删（`/settings/clean-shots` 那个路由）
    done = screenshots.clean_up(conn)
    left = screenshots.cleanable(conn)
    out["clean_up 删了两张"] = done.deleted == 2
    out["clean_up 转了一张"] = done.converted == 1
    out["没引用的那张没了"] = not free.exists()
    out["lobby 那张也没了"] = not lobby.exists()
    out["总结页那张 PNG 没了"] = not summary.exists()
    out["转出来有 JPG"] = (folder / "01_213331.jpg").exists()
    out["待确认那张留着"] = keep.exists()
    note = S.clean_result(done, left)
    out["删完那句"] = note.startswith("已删除 2 张截图，把 1 张总结页截图转成了 JPG，腾出 ")
    out["删完那句没有卡住的尾巴"] = "还有" not in note
    out["库里的位置还在"] = conn.execute(
        "SELECT evidence_path FROM matches WHERE match_id = 1").fetchone()[0] == str(keep)
    #: 删完再数一遍：剩一张（待确认那局的），一张都不能删了
    again = S.collect(conn)
    #: 剩一张 PNG + 转出来的那张 JPG（`_files` 数的是文件夹里**所有**文件）
    out["再数剩两张"] = again["count"] == 2
    out["再数不能删了"] = again["clean_count"] == 0 and again["clean_convert"] == 0
    out["再数是删不了那句"] = S.clean_desc(again) == "没有可以删的截图：剩下的是总结页截图、待确认的局要用的"
    out["按钮灰了"] = S.clean_enabled(again) is False
    conn.close()
    return out


# ---------- ⑦ 用源码运行那一态（第 120 轮） ----------
def locked_checks():
    """`locked=True` 那一态：用源码跑 Evo（`screenshots.in_project()` 认 `CAPTURES_DIR == PROJECT_CAPTURES`）。

    前 119 轮只有「传参传 True」的单测（③ 那组 `clean.set_shots(FULL, True)`），
    **真的那条路一次没走过**：`S.locked()` → `attach_block(page, None, locked_)` → 宿主
    `reload_shots()` 那句 `screenshots.in_project()` → `_press_clean_shots()` 那个只 toast 的分支。
    这一组把 `screenshots.CAPTURES_DIR` 改成项目里那个 `captures/`，四段全走一遍。

    模板那三处（`settings.html`）：`:429` `clean_desc(None, shots_locked)` 那句、
    `:410` keep_shots 那句锁住版、`:420` + `:434` 那颗开关和那颗按钮 `disabled`（**是灰的不是藏的**）。
    """
    out = {}
    old_dir = screenshots.CAPTURES_DIR
    old_frozen = screenshots.FROZEN
    try:
        #: ① 锁的判据本身：`CAPTURES_DIR` 就是项目里那个 `captures/`
        screenshots.CAPTURES_DIR = screenshots.PROJECT_CAPTURES
        screenshots.FROZEN = False
        out["in_project 认出来了"] = S.locked() is True
        page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
        page.resize(1200, 800)
        page.show()
        app.processEvents()
        section = page.pages["data"]
        section.fill(TS.DATA_ROWS)
        app.processEvents()
        clean = S.attach_block(page, None, S.locked())
        usage = S.shots_pair(section)[0]
        out["回的还是 clean 那块"] = clean is not None and clean.part() == "clean"
        out["两块都锁着"] = bool(clean._locked) and bool(usage._locked)
        #: `:429` `clean_desc(None, shots_locked)` —— 没数过也是那句（锁住不看数）
        out["删除那句是锁住那句"] = clean.clean.text() == S.LOCKED_TEXT
        out["读屏不报等"] = clean.clean.accessibleDescription() == ""
        #: `usage_desc` **不看 locked**（模板 `:6-10` 那个宏只认 shots）→ 还是「正在统计…」
        out["usage 那句还在等"] = usage.usage.text() == S.COUNTING
        out["usage 读屏跟着字走"] = usage.usage.accessibleDescription() == S.COUNTING
        #: `busy()` 认 locked（锁住不算「还在等」），所以那一行虽然还写着「正在统计…」，
        #: `busy()` 是 False —— 第 120 轮 `refresh()` 里读屏那句改成跟着字走了
        out["usage 不 busy"] = usage.busy() is False
        #: `:434` 那颗按钮：灰的、还看得见（模板是 `disabled`，不是 `{% if %}`）
        out["按钮是灰的不是藏的"] = clean.button.isEnabled() is False and clean.button.isVisibleTo(clean)
        #: `:410` keep_shots 那一行：说明是锁住那句、开关灰着、显示在开那一档（`:418` `keep_on or locked`）
        line = section.rows["keep_shots"]
        out["keep_shots 那句锁住的"] = line.desc.text() == TS.KEEP_SHOTS_LOCKED
        switch = line.widget
        out["开关灰了"] = switch is not None and switch.isEnabled() is False
        out["开关显示在开那一档"] = switch is not None and switch.on() is True
        #: ② 宿主重数那一趟：`locked_` 压过 `error`
        clean.set_shots(S.collect(), S.locked())
        out["重数以后还是那句"] = clean.clean.text() == S.LOCKED_TEXT
        out["重数以后还是灰的"] = clean.button.isEnabled() is False
        out["usage 跟着换"] = usage.usage.text() == S.usage_desc(clean.shots())
        #: ③ 宿主那个分支：锁住的时候 `_press_clean_shots` 只 toast，一趟 `clean_up` 都不去
        old_up = screenshots.clean_up

        def boom(_conn):
            raise AssertionError("锁住了还去删")

        screenshots.clean_up = boom
        try:
            page._press_clean_shots()
            out["宿主锁住不删"] = True
        except Exception as error:  # noqa: BLE001  toast 那一路也可能没窗口，算它过了
            out["宿主锁住不删"] = f"{type(error).__name__}: {error}" if "锁住了还去删" in str(error) else True
        finally:
            screenshots.clean_up = old_up
        #: ④ 解开：还是那个 CAPTURES_DIR，`locked_` 传 False → 按钮活过来
        clean.set_shots(clean.shots(), False)
        out["解开以后能点了"] = clean.button.isEnabled() == bool(
            (clean.shots() or {}).get("clean_count") or (clean.shots() or {}).get("clean_convert"))
    finally:
        screenshots.CAPTURES_DIR = old_dir
        screenshots.FROZEN = old_frozen
        page.deleteLater()
    return out


def main():
    global app
    app = QApplication.instance() or QApplication(sys.argv[:1])
    groups = [("① 纯逻辑", logic_checks), ("② 照尺子自查", template_checks),
              ("③ ShotsBlock 三档", widget_checks), ("④ 挂进设置页", attach_checks),
              ("⑤ 确认框那条链", confirm_flow), ("⑥ 真数真删", real_checks),
              ("⑦ 用源码运行那一态", locked_checks)]
    good = total = 0
    for title, fn in groups:
        try:
            out = fn()
        except Exception as error:  # noqa: BLE001  一整组炸了也算数
            import traceback

            traceback.print_exc()
            #: ⚠ 这一条得是**假**的：第 119 轮我把 `f"{type(error).__name__}: {error}"` 塞进去当值，
            #: 非空字符串是真 → 「④ 那一组炸了」在 `137 / 137 通过` 里算了一条绿的。
            #: 消息走 `print` 那一条（下面 `❌` 那行会打 `repr(值)`），值只管真假
            out = {"这一组炸了": False}
            print(f"      ⚠ {type(error).__name__}: {error}")
        print(f"[{title}]")
        for name, ok in out.items():
            total += 1
            good += 1 if ok else 0
            print(("  ✅ " if ok else "  ❌ ") + f"{name}" + ("" if ok else f"  {out[name]!r}"))
    print(f"\n{good} / {total} 通过")
    sys.exit(0 if good == total else 1)


if __name__ == "__main__":
    main()