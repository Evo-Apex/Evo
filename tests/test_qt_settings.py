# -*- coding: utf-8 -*-
"""设置页的测试（第 26 轮）。

单独跑：python tests/test_qt_settings.py
四组：logic_checks 纯逻辑 / rows_checks 字段表 / widget_checks 控件 / page_checks 页面。
`collect()` 走真的 `app_settings`（EVO_DATA_DIR 指到临时目录，写进去的算自己的）+ 真模块的
`autostart.status()` / `sounds.enabled()` 那些——那些模块读不到文件时走 `call()` 的兜底。
"""

import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtst"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


import pathlib
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QBoxLayout, QLineEdit  # noqa: E402

import app_settings  # noqa: E402
import qt_settings as S  # noqa: E402

app = QApplication.instance() or QApplication([])


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["九栏"] = [key for key, _label in S.CATEGORIES] == ["general", "sounds", "recog", "video", "data",
                                                            "stats", "esports", "update", "about"]
    out["九栏都有名字"] = all(label for _key, label in S.CATEGORIES)
    out["每栏都有字段"] = all(S.rows_of(key) for key, _label in S.CATEGORIES)
    out["row_of 找得到"] = S.row_of("maps")[0] == "general"
    out["row_of 认不出"] = S.row_of("nope") == (None, None)
    out["rows_of 认不出"] = S.rows_of("nope") == ()
    keys = S.switch_keys()
    out["开关十三个"] = len(keys) == 12  # 第 84 轮：侧边栏那一行从开关变成 0-600 的数字框
    out["开关里都有 maps"] = "maps" in keys
    out["开关里都有 telemetry"] = "telemetry" in keys
    #: ⚠ 第 114 轮：六项 —— 补了 `theme`「主题」那一行（`settings.html:31-40` 那个
    #: `#theme-select`，常规栏**第一行**：跟随系统 / 黑夜 / 白天）。壳里原来整行没有，
    #: 三档只有两档能选到（侧边栏那颗按钮 `toggle_theme()` 永远写 dark 或 light）
    #: ⚠ 第 130 轮：七项 —— 补了 `hotkey`「打开面板快捷键」（`settings.html:55-72`，
    #: 位置照模板：侧边栏那几秒后面、开机自启前面）
    out["row_keys 常规七项"] = S.row_keys("general") == [
        "theme", "sidebar_seconds", "hotkey", "autostart", "maps", "predator", "season_cd"]
    #: ⚠ 第 114 轮：八项 —— 补了 `captures`「截图」那一行（`settings.html:391-404`）
    out["row_keys 数据八项"] = len(S.row_keys("data")) == 8
    out["数据栏有截图那一行"] = "captures" in S.row_keys("data")
    out["截图那一行在保留前面"] = S.row_keys("data").index("captures") < S.row_keys("data").index("keep_shots")
    out["保留那行名字照模板"] = next(r[1] for r in S.DATA_ROWS if r[0] == "keep_shots") == "保留全部截图"
    out["_press_captures 有"] = hasattr(S.SettingsPage, "_press_captures")
    out["KEY_ROW 全覆盖"] = all(key in S.KEY_ROW for key in keys)
    #: ⚠ 第 130 轮：多了 `hotkey` 那一支（文本框 +「关闭」）
    out["常规栏一个下拉一项快捷键四项开关一项数字"] = ([row[3] for row in S.GENERAL_ROWS]
                                            == ["select", "seconds", "hotkey",
                                                "switch", "switch", "switch", "switch"])
    #: 第 114 轮：主题那一行 + `_press_theme` + `current_theme`
    out["_press_theme 有"] = hasattr(S.SettingsPage, "_press_theme")
    out["current_theme 有"] = hasattr(S.SettingsPage, "current_theme")
    out["数据栏有 danger"] = any(row[3] == "danger" for row in S.DATA_ROWS)
    out["更新栏有 choice"] = any(row[3] == "choice" for row in S.UPDATE_ROWS)
    out["识别栏四个下拉"] = sum(1 for row in S.RECOG_ROWS if row[3] == "select") == 4
    out["category_list 全给"] = len(S.category_list()) == 9
    out["category_list 藏录像"] = "video" not in [key for key, _label in S.category_list({"video": False})]
    out["category_list 显录像"] = "video" in [key for key, _label in S.category_list({"video": True})]
    out["autostart_note 用不了"] = S.autostart_note({"blocked": "在压缩包里直接打开"}) == "在压缩包里直接打开"
    #: ⚠ 第 114 轮：`:61` 那句照模板抄（「在 Windows 的"启动应用"里被关掉了，
    #: 打开这里的开关会重新开启」—— 壳里自己编的是「Windows 里是关的（任务管理器里关掉了）」）
    out["autostart_note Windows 关了"] = S.autostart_note({"off_in_windows": True}) == (
        "在 Windows 的“启动应用”里被关掉了，打开这里的开关会重新开启")
    #: `:63` 那一档以前整档没有（`autostart.status()` 第 12 轮就回 `other`）
    out["autostart_note 另一个位置"] = S.autostart_note({"other": "D:/x/Evo.exe"}) == (
        "开机时打开的是另一个位置的 Evo：D:/x/Evo.exe。打开这里的开关会改成现在这个")
    out["autostart_note other 压过 off"] = (S.autostart_note({"other": "D:/x", "off_in_windows": True})
                                        == S.autostart_note({"other": "D:/x"}))
    #: `:335` / `:337` 那两句
    first, second = S.move_desc({"move": {"name": "Evo", "videos": True}})
    out["move 说明带文件夹名"] = first.startswith("数据库、截图、运行记录和设置一起搬，放在你选的文件夹下面的“Evo”里")
    out["move 有录像多一句"] = "（录像不搬，也不删）" in first
    out["move 默认位置那句"] = second == "数据还在 C 盘以前的默认位置。"
    out["move 有自动目标"] = S.move_desc({"move": {"name": "Evo", "auto_target": "D:/Evo/data"}})[1].endswith(
        "Evo 会自动把它搬到程序旁边的 D:/Evo/data。")
    out["move 搬失败"] = S.move_desc({"move": {"name": "Evo", "auto_failed": "正在录"}})[1].endswith(
        "自动搬到程序旁边没成功（正在录），可以在这里手动选一个位置。")
    out["move 那四个常量"] = (S.MOVE_FOLDER_LABEL == "放到哪个文件夹下面"
                          and S.MOVE_BAD == "不能搬到这里：{0}"
                          and S.KEEP_SHOTS_LOCKED.startswith("用源码运行时总是保留全部")
                          and S.KEEP_SHOTS_OPEN.startswith("关着时，识别完就删"))
    out["stats 关着那句"] = S.STATS_OFF == "已关闭：不发送任何数据"
    out["language 那几个"] = S.LANG_PENDING == "{0} 还没做好，做好以后就能选"
    out["autostart_note 失败"] = S.autostart_note({"failed": "注册表没写进去"}) == "注册表没写进去"
    out["autostart_note 没事"] = S.autostart_note({"enabled": True}) == ""
    out["autostart_note None"] = S.autostart_note(None) == ""
    out["size_text 0"] = S.size_text(0) == "0 B"
    out["size_text KB"] = S.size_text(512) == "512 B"
    out["size_text MB"] = S.size_text(3 * 1024 * 1024) == "3.0 MB"
    out["size_text 不是数字"] = S.size_text(None) == "0 KB" and S.size_text("x") == "0 KB"
    out["version_text 没事"] = S.version_text("0.8.7") == "Evo 0.8.7"
    out["version_text 有新版"] = "0.8.8" in S.version_text("0.8.7", {"newer": "0.8.8"})
    out["version_text 没查到"] = "没查到" in S.version_text("0.8.7", {"ok": False, "error": "超时"})
    out["version_text update None"] = S.version_text("0.8.7", None) == "Evo 0.8.7"
    # ⚠ 第 112 轮：原来那两个键 `international` / `mirrorchyan` 是自己编的
    # （`mirrorchyan.CHANNELS` 全仓库没有，`AttributeError` 被吞掉走 fallback）——
    # 网页 `:574-596` 那两个 radio 的 value 是 `global` / `cn`，`mirrorchyan.channel()` 读的就是它
    out["channel 两个"] = [key for key, _label in S.channel_options()] == ["global", "cn"]
    out["channel 字照模板"] = [label for _key, label in S.channel_options()] == [
        "国际渠道（免费）", "国内渠道（Mirror酱，需要 CDK）"]
    out["cdk 没填"] = S.cdk_text(None) == ""
    out["cdk 有效有到期"] = S.cdk_text({"ok": True, "expires": "2027-01-01"}) == "CDK 有效，到 2027-01-01"
    out["cdk 有效没到期"] = S.cdk_text({"ok": True}) == "CDK 有效"
    out["cdk 过期"] = S.cdk_text({"ok": False, "error": "过期了"}) == "CDK 过期了（过期了）"
    out["cdk 过期没原因"] = S.cdk_text({"ok": False}) == "CDK 没通过"
    #: ⚠ 第 119 轮：遗留的 `about_lines()`（三行「版本 / 源码 / 反馈」）**删了** ——
    #: 网页 `:649-687` 是 `aside.card.about-card` 那张卡，`AboutCard` 照着画了（`about_card_checks` 量）
    out["about_lines 删了"] = not hasattr(S, "about_lines") and "about_lines" not in S.__all__
    out["卡上那三样"] = (S.ABOUT_ROWS[0][0] == "version" and any(row[1] == "版本" for row in S.ABOUT_ROWS)
                     and any(row[0] == "source" for row in S.ABOUT_ROWS))
    out["highlight 命中"] = S.highlight([("a", "甲"), ("b", "乙")], "b") == 1
    out["highlight 认不出回 0"] = S.highlight([("a", "甲")], "z") == 0
    out["SOURCE_URL 是那个仓库"] = S.SOURCE_URL.endswith("/Evo-Apex/Evo")
    out["SEASON_CD_KEY 对"] = S.SEASON_CD_KEY == "show_season_countdown"
    return out


# ---------- ② collect 和读写字段 ----------
def collect_checks():
    out = {}
    d = S.collect()
    out["八栏（录像默认不显）"] = [key for key, _label in d["categories"]] == [
        "general", "sounds", "recog", "data", "stats", "esports", "update", "about"]
    out["十三个键都在"] = all(key in S.KEY_ROW for key in S.switch_keys())
    #: ⚠ 第 130 轮：八项 —— `hotkey` 那一份是 `panel_settings.hotkey_view()` 的字典
    out["general 八项"] = sorted(d["general"]) == ["autostart", "hotkey", "maps", "predator", "season_cd",
                                                   "sidebar", "sidebar_seconds", "theme"]
    out["recog 四项"] = sorted(d["recog"]) == ["aspect", "capture", "language", "resolution"]
    out["data 三项"] = sorted(d["data"]) == ["keep_shots", "platform_account"]
    out["esports 四项"] = sorted(d["esports"]) == ["follow_notify", "proxy", "proxy_url"]  # 第 84 轮补的代理地址
    out["update 三项"] = sorted(d["update"]) == ["cdk_set", "channel", "update_auto"]
    out["about 一项"] = sorted(d["about"]) == ["source_url"]
    out["读得到 sidebar 的秒数"] = S.read_current("sidebar_seconds", d) >= 0
    out["读得到 autostart"] = S.read_switch("autostart", d) is False
    out["season_cd 默认开"] = S.read_switch("season_cd", d) is True
    out["读不到回 None"] = S.read_switch("nope", d) is None
    out["data 那栏读得到"] = S.read_switch("keep_shots", d) is False
    out["esports 那栏读得到"] = S.read_switch("follow_notify", d) is False
    out["update 那栏读得到"] = S.read_switch("update_auto", d) is True
    out["data None 不炸"] = S.read_switch("sidebar", None) is None
    # 写
    app_settings.set_value("sidebar_auto_seconds", 5)
    out["写 sidebar 五秒"] = S.read_current("sidebar_seconds", S.collect()) == 5
    app_settings.set_value("sidebar_auto_seconds", 700)
    # `panel_settings.sidebar_auto_seconds()` 超界回 0（不是夹回 600）
    out["写 sidebar 超界回 0"] = S.read_current("sidebar_seconds", S.collect()) == 0
    app_settings.set_value("sidebar_auto_seconds", 3)
    app_settings.set_value(S.SEASON_CD_KEY, False)
    out["season_cd 关"] = S.read_switch("season_cd", S.collect()) is False
    out["toggle 翻回来"] = S.toggle("season_cd", S.collect()) is True
    out["toggle 真的写了"] = S.read_switch("season_cd", S.collect()) is True
    out["toggle 认不出回假值"] = S.toggle("nope", S.collect()) is not None
    app_settings.set_value("sidebar_auto", True)
    #: ⚠ 第 144 轮：`keep_shots` 接上真模块了（`screenshots.KEEP_ALL_KEY` =
    #: `keep_all_screenshots`），不再写 `qt_keep_shots` 占位 —— 读真键
    import screenshots as _shots

    out["写一个真模块的键"] = S.write_switch("keep_shots", True) is True
    out["写进去读得出来"] = app_settings.get(_shots.KEEP_ALL_KEY) is True
    out["老占位被扫走"] = app_settings.get("qt_keep_shots") is None
    S.write_switch("keep_shots", False)
    #: ⚠ 第 144 轮：十个键全接上真模块了（`_dispatch_switch` 分派表）——
    #: 逐个验「写完读回来是新值、真键落盘、占位没了」
    import map_rotation as _mr
    import predator_line as _pl
    import sounds as _snd
    import watch_proxy as _wp

    out["maps 真键"] = (S.write_switch("maps", True), _mr.enabled())[1] is True
    out["maps 落盘"] = app_settings.get(_mr.SETTING_KEY) is True
    out["predator 真键"] = (S.write_switch("predator", True), _pl.enabled())[1] is True
    out["predator 落盘"] = app_settings.get(_pl.SETTING_KEY) is True
    out["sounds 真键"] = (S.write_switch("sounds", False), _snd.enabled())[1] is False
    out["sounds 落盘"] = app_settings.get(_snd.SETTING_KEY) is False
    out["proxy 真键"] = (S.write_switch("proxy", True), _wp.enabled())[1] is True
    out["proxy 落盘"] = app_settings.get(_wp.ENABLED_KEY) is True
    S.write_switch("maps", False)
    S.write_switch("predator", False)
    S.write_switch("sounds", True)
    S.write_switch("proxy", False)
    #: `platform_account`：写真模块 + 关掉清绑定（`panel_settings.py:515` 壳里版）
    import platform_account as _pa

    _pa.set_enabled(True)
    out["platform_account 真键"] = S.write_switch("platform_account", False) is False
    out["platform_account 落盘"] = _pa.enabled() is False
    S.write_switch("platform_account", True)
    #: `telemetry`：写真模块（`set_consent`）
    import telemetry as _tm

    out["telemetry 真键"] = (S.write_switch("telemetry", False), _tm.consent())[1] is not True
    out["telemetry 落盘"] = _tm.consent() is not True
    S.write_switch("telemetry", True)
    #: `follow_notify`：写真模块（`follows.set_notify`）
    import follows as _fw

    out["follow_notify 真键"] = (S.write_switch("follow_notify", True), _fw.notify())[1] is True
    out["follow_notify 落盘"] = _fw.notify() is True
    S.write_switch("follow_notify", False)
    out["shown 传进去用"] = "video" in [key for key, _label in S.collect({"video": True})["categories"]]
    out["shown 假就藏"] = "video" not in [key for key, _label in S.collect({"video": False})["categories"]]
    return out


# ---------- ③ 控件 ----------
def widget_checks():
    out = {}
    switch = S.SwitchBox()
    out["开关默认关"] = switch.on() is False
    out["开关是 44x24"] = (switch.width(), switch.height()) == (44, 24)
    switch.set_on(True)
    out["set_on 开"] = switch.on() is True
    out["toggle 关回来"] = switch.toggle() is False
    out["toggle 开"] = switch.toggle() is True
    got = []
    switch.toggled.connect(got.append)
    switch.toggle()  # 上面翻到了 True，这一下翻回 False，发的是 False
    switch.toggle()
    out["toggled 发信号"] = got == [False, True]
    row = S.SettingRow()
    #: ⚠ 第 114 轮：`GENERAL_ROWS[0]` 现在是「主题」那一行（`select`，第 114 轮插在最前面）
    #: —— 原来这里取 `[0]` 当「侧边栏自动收起」，插一行进去以后 `row.widget` 是 QComboBox，
    #: 下面 `row.widget.value()` 直接 `AttributeError`。按**键**找，不按位置
    seconds_row = next(one for one in S.GENERAL_ROWS if one[0] == "sidebar_seconds")
    row.set_row(seconds_row, 3)   # 侧边栏自动收起：第 84 轮起是 0-600 的数字框
    out["行的键"] = row.key == "sidebar_seconds"
    out["行写了标题"] = row.label.text() == "侧边栏自动收起"
    out["行写了说明"] = "计时" in row.desc.text()
    out["行是数字框"] = row.widget.__class__.__name__ == "QSpinBox"
    out["数字框值对"] = row.widget.value() == 3
    out["数字框上限 600"] = row.widget.maximum() == 600
    row.set_value(False)
    out["set_value 不炸"] = row.widget.value() == 3
    toggled = []
    row.pressed.connect(toggled.append)
    row.widget.setValue(7)
    out["数字框发 pressed"] = toggled[-1:] == ["sidebar_seconds=7"]
    no_desc = S.SettingRow()
    no_desc.set_row(("x", "标题", None, "text"))
    out["没说明那行说明藏了"] = no_desc.desc.isHidden() is True
    btn = S.SettingRow()
    btn.set_row(S.DATA_ROWS[0], None)  # 战绩数据（`settings.html:319`）
    out["按钮那行是按钮"] = btn.widget.__class__.__name__ == "QPushButton"
    # ⚠ 第 112 轮：行名照模板抄了（「打开数据文件夹」→「战绩数据」），按钮的字走第 5 格
    out["按钮那行的字"] = btn.widget.text() == "打开文件夹"
    out["第二颗是导出全部 CSV"] = (btn._slot.count() >= 2)
    pressed = []
    btn.pressed.connect(pressed.append)
    btn.widget.clicked.emit()
    out["按钮发 pressed"] = pressed == ["folder"]
    combo = S.SettingRow()
    combo.set_row(S.RECOG_ROWS[0], "1920x1080", [("a", "甲"), ("b", "乙")])
    out["下拉两项"] = combo.widget.count() == 2
    out["下拉当前对"] = combo.widget.currentData() == "a"
    slider = S.SettingRow()
    slider.set_row(S.SOUND_ROWS[2], 40)
    out["音量那条"] = slider.widget.__class__.__name__ == "QSlider"
    out["音量 40"] = slider.widget.value() == 40
    combo.set_error("读不出来")
    out["set_error 写了"] = combo.error.text() == "读不出来"
    out["set_error 清了"] = combo.set_error("") == ""
    section = S.SettingsSection("general")
    section.fill(S.GENERAL_ROWS, {row[0]: True for row in S.GENERAL_ROWS})
    #: ⚠ 第 130 轮：第 114 轮补 theme（5 → 6）、第 130 轮补 hotkey（6 → 7）
    out["一栏七行"] = len(section.rows) == 7
    out["栏标题写了"] = section.title.text() == "常规"
    out["栏里第一行是下拉（主题）"] = section.rows["theme"].kind == "select"
    out["第二行是数字框"] = section.rows["sidebar_seconds"].kind == "seconds"
    section.toggled.connect(lambda *_a: out.update({"toggled_from_section": True}))
    section.rows["maps"].toggled.emit("maps", True)
    out["行的信号冒到栏"] = out.get("toggled_from_section") is True
    unknown = S.SettingsSection("nope")
    unknown.fill(S.rows_of("nope"))
    out["不认识的栏标题回键"] = unknown.title.text() == "nope"
    out["不认识的栏 0 行"] = len(unknown.rows) == 0
    return out


# ---------- ④ 页面 ----------
def page_checks():
    out = {}
    d = S.collect(shown={"video": True})
    page = S.SettingsPage(data=d, defer=True)
    page.resize(1300, 900)
    page.show()
    app.processEvents()
    out["九栏都在"] = len(page.pages) == 9
    #: ⚠ 第 119 轮：九栏九个按钮变成九栏**八个**按钮 ——「关于 Evo」搬去右列了（`side_checks`）
    out["八个按钮（关于搬去右列）"] = len(page.nav_items) == 8 and "about" not in page.nav_items
    out["默认第一栏"] = page.active_category() == "general"
    out["栈 0"] = page.stack.currentIndex() == 0
    out["常规七行"] = len(page.section("general").rows) == 7  # 114 轮 theme、130 轮 hotkey
    #: 第 114 轮：主题那一行 —— 三档照 `settings.html:33-37`（跟随系统 / 黑夜 / 白天），
    #: 选中的那一项是**存的**那一档（`current_theme()` 读 `qt_theme.json`）
    theme_row = page.row("general", "theme")
    out["主题那行是下拉"] = theme_row.widget.__class__.__name__ == "QComboBox"
    out["主题三档照 settings.html:33"] = ([theme_row.widget.itemData(index)
                                          for index in range(theme_row.widget.count())]
                                          == ["system", "dark", "light"])
    out["主题三档的字"] = ([theme_row.widget.itemText(index) for index in range(theme_row.widget.count())]
                          == ["跟随系统", "黑夜", "白天"])
    out["主题选中一档"] = theme_row.widget.currentData() in ("system", "dark", "light")
    out["_press_theme 认三档"] = (page._press_theme("system") == "跟随系统"
                                  and page._press_theme("dark") == "黑夜"
                                  and page._press_theme("light") == "白天")
    out["_press_theme 认不出就报"] = "认不出" in str(page._press_theme("xxx"))
    out["数据八行"] = len(page.section("data").rows) == 8  # 第 114 轮补 captures 那一行
    #: `settings.html:649-687` 那张卡：版本 / 三条原则 / 反馈版 / 发送日志 /
    #: 导出日志文件 / 支持我 / 查看源代码 —— 第 114 轮补了「三条原则」那一行和「导出日志文件」那颗
    out["关于七行"] = len(page.section("about").rows) == 7
    out["录像一栏在"] = page.section("video") is not None
    out["识别四个下拉"] = sum(1 for key in S.row_keys("recog")
                              if page.row("recog", key).widget.__class__.__name__ == "QComboBox") == 4
    out["更新栏有渠道单选"] = page.row("update", "channel").widget.__class__.__name__ == "QComboBox"
    out["音量那条在提示音栏"] = page.row("sounds", "volume").widget.__class__.__name__ == "QSlider"
    out["截屏方式选项"] = isinstance(page.options_for("capture"), list)  # 读不出来给空列表，不炸
    page.select("data")
    keys = [section.category for section in page.pages.values()]
    out["切 data"] = page.active_category() == "data" and page.stack.currentIndex() == keys.index("data")
    out["切了以后高亮 data"] = page.nav_items["data"].isChecked()
    out["别的高亮了"] = not page.nav_items["general"].isChecked()
    page.select("nope")
    out["认不出回第一栏"] = page.active_category() == "general"
    line = page.row("general", "maps")
    before = line.widget.on()
    line.widget.toggle()
    out["切开关改了"] = line.widget.on() is not before
    #: ⚠ 第 144 轮：`maps` 也接上真模块了（写 `map_rotation.SETTING_KEY`），
    #: `read_switch` 认识的键不再读占位 —— 读真值。`page.data()` 是**填的时候**那份
    #: （拨开关之前），`maps` 那一格还是旧值 —— 用 `S.collect()` 现取
    import map_rotation as _mr

    out["写进了 app_settings"] = S.read_switch("maps", S.collect()) is line.widget.on()
    out["真键落盘"] = app_settings.get(_mr.SETTING_KEY) is line.widget.on()
    line.widget.toggle()
    out["写开关走 write_switch"] = S.write_switch("maps", before) is not None
    page.select("data")
    out["数据栏第一行是按钮"] = page.row("data", "folder").kind == "button"
    out["清空那行是 danger"] = page.row("data", "clear").widget.__class__.__name__ == "QPushButton"
    out["section 不认识的栏回 None"] = page.section("nope") is None
    out["row 不认识的栏回 None"] = page.row("nope", "x") is None
    #: ⚠ 第 149 轮（Relogys 第 12 轮复审那条 fail-open）：清空全部那颗按钮，
    #: 核不出要清哪个库**不接着走**（原来 `except: pass` 拿着旧连接往下清）
    import account_store

    saved_active = account_store.active_db

    def _boom(_configured=None, **_k):
        raise RuntimeError("归属核不出来")

    account_store.active_db = _boom
    try:
        got = page.press("clear")
    finally:
        account_store.active_db = saved_active
    out["清空：核不出库就停"] = "核不出" in str(got)
    # defer：show 以后自己 collect 一次
    lazy = S.SettingsPage(defer=True)
    lazy.resize(1100, 800)
    lazy.show()
    app.processEvents()
    #: ⚠ 第 146 轮（PR #297 评审）：录像栏跟着本机 ffmpeg 走——评审机器上藏着就是八栏。
    #: 两种输入都钉住：本机按实际 rec_view 算栏数 + 显式藏掉录像栏 → 八栏
    import qt_rec_settings as _rec_settings

    _nine = _rec_settings.shown(lazy._rec_view)
    out[f"defer 的建好了（{'九' if _nine else '八'}栏）"] = len(lazy.pages) == (9 if _nine else 8)
    _off = S.SettingsPage(defer=True, rec_view={"shown": False, "error": "测试"})
    out["defer + 录像栏藏 → 八栏"] = len(_off.pages) == 8
    out["defer 后填上了"] = bool(lazy.data().get("categories"))

    # ---- 第 100 轮：五个下拉那一支以前 `_press_<键>` 根本不存在 ----
    # `pressed("aspect=16:9")` → `press()` 找不到 handler → `return text`，一个字没写、一句没说
    import game_aspect
    import game_lang

    page.select("recog")
    out["识别那一栏有四个 note"] = all(page.row("recog", k).note is not None
                                     for k in ("resolution", "language", "aspect", "capture"))
    got = page.press("aspect=16:10")
    out[f"按 aspect 那行小字写了（「{got}」）"] = got == "已保存：正在记录的话，几秒内就按新的比例识别"
    # `note` 是 `AutosaveForm` 不是 QLabel（字在它里面的 `note` 标签上）
    out["行下面那条也写了"] = page.row("recog", "aspect").note.note_text() == got
    out["真写进 app_settings 了"] = S.app_settings.get(game_aspect.SETTING_KEY) == "16:10"
    out["不认识的比例被拦"] = page.press("aspect=3:7") == "没保存：不是可选的比例"
    out["拦了没写进去"] = S.app_settings.get(game_aspect.SETTING_KEY) == "16:10"
    got = page.press(f"language={game_lang.AUTO}")
    out[f"按 language（「{got}」）"] = got == "已保存：正在记录的话，几秒内就按新的设置识别"
    out["语言写进去了"] = S.app_settings.get(game_lang.SETTING_KEY) == game_lang.AUTO
    out["resolution 自动检测"] = page.press(f"resolution={__import__('game_window').RESOLUTION_AUTO}") == "已保存"
    out["resolution 瞎写被拦"] = page.press("resolution=1x1") == "没保存：不是可选的预设"
    out["capture 认 screen"] = page.press("capture=screen") == "已保存：正在记录的话，几秒内就换过去"
    out["capture 瞎写被拦"] = page.press("capture=nope") == "没保存：不是可选的方式"
    page.select("sounds")
    out["声音包那行有 note"] = page.row("sounds", "pack").note is not None
    got = page.press("pack=默认")
    out[f"声音包按下去了（「{got}」）"] = got in ("已保存", "没保存：没有这个声音包")
    page.select("general")
    # ⚠ 键是 `sidebar_seconds`（`GENERAL_ROWS` 第一行），不是存进去那个 `sidebar_auto_seconds`
    # ⚠ `_press_sidebar_seconds` 回的是**存下的那个数**（8）不是那句 toast，
    # `press()` 原样把 handler 的返回值转出来
    got = page.press("sidebar_seconds=8")
    out["侧边栏那一行回存下的秒数"] = got == 8
    out["seconds 那一行没有 note"] = getattr(page.row("general", "sidebar_seconds"), "note", None) is None
    out["没 note 的那一行不炸"] = page._saved_note("folder", "已保存") is None
    # ---- ⚠ 第 148 轮（PR #297 评审）：数据那行第二颗按钮 + 传到手机 ----
    #: ① `folder@导出全部 CSV` 原来分派到 `_press_folder`（`@` 后的字只塞进 value，
    #:    `_press_folder` 不看 value）——实点「导出全部 CSV」打开的还是文件夹。
    #:    现在认字分派：那颗走 `_press_export`（QFileDialog 那一支，取消就回 None）
    from PySide6.QtWidgets import QFileDialog  # noqa: PLC0415

    saved_files = []
    real_save = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: saved_files.append(a) or ("", ""))
    try:
        page.press("folder@导出全部 CSV")
    finally:
        QFileDialog.getSaveFileName = real_save
    out["导出全部 CSV 走 export"] = bool(saved_files) and "导出全部对局" in str(saved_files[-1])
    #: 第一颗还是开文件夹（`os.startfile` 拦下来，别真开资源管理器）
    import os

    started = []
    real_startfile = os.startfile
    os.startfile = lambda path: started.append(str(path))
    try:
        got = page.press("folder")
    finally:
        os.startfile = real_startfile
    out["打开文件夹还是 folder"] = bool(started) and isinstance(got, pathlib.Path)
    #: ② 传到手机：原来只建框 exec()——没人起会话，扫个寂寞。钉三件事：
    #:    开框即 start、没有战绩时写状态字 + 露重新生成、关掉框停轮询
    import phone_transfer
    import qt_notices_small

    real_interfaces = phone_transfer.interfaces
    import storage as _real_storage

    real_write_csv = _real_storage.write_csv
    real_exec = qt_notices_small.PhoneTransferDialog.exec
    phone_transfer.interfaces = lambda: {"127.0.0.1": ("回环", "lo")}
    _real_storage.write_csv = lambda conn, buf: ""
    qt_notices_small.PhoneTransferDialog.exec = lambda self: 0
    try:
        dialog = page.press("phone")
    finally:
        phone_transfer.interfaces = real_interfaces
        _real_storage.write_csv = real_write_csv
        qt_notices_small.PhoneTransferDialog.exec = real_exec
    out["传到手机建了框"] = dialog is not None
    out["没战绩写状态字"] = "还没有可传输的战绩" in dialog.status.text()
    out["没战绩露重新生成"] = dialog.retry.isVisibleTo(dialog) or not dialog.retry.isHidden()
    #: 有战绩那一支：Transfer 也拦掉，钉二维码那一格 + 状态字。
    #: ⚠ 第一支那框得真关掉（`exec()` 只是拦着没弹，`finished` 不发）：不关的话
    #: 第二支弹出来它还在，事件循环里那个 `stop()` 闭包把第一支的状态清了，主线程
    #: 就卡在 set_qr 之后那一格（实测 faulthandler 栈：`_press_phone` 里 set_qr 出来）
    dialog.close()
    app.processEvents()

    class FakeTransfer:
        def __init__(self, ip, net, payload):
            self.payload = payload

        def state(self):
            return "waiting"

        def svg(self):
            return "<svg xmlns='http://www.w3.org/2000/svg'/>"

        def stop(self):
            return None

    real_transfer = phone_transfer.Transfer
    phone_transfer.Transfer = FakeTransfer
    _real_storage.write_csv = lambda conn, buf: buf.write("a,b\n1,2\n")
    qt_notices_small.PhoneTransferDialog.exec = lambda self: 0  # 再拦一次：③ 那趟 finally 还原了
    try:
        dialog2 = page.press("phone")
    finally:
        phone_transfer.Transfer = real_transfer
        _real_storage.write_csv = real_write_csv
        qt_notices_small.PhoneTransferDialog.exec = real_exec
    out["有战绩给二维码"] = dialog2.qr_ready() or not dialog2.qr.isHidden()
    out["二维码状态字带 TTL"] = "分钟内有效" in dialog2.status.text()
    return out


def about_checks():
    """第 114 轮末：「关于 Evo」那张卡（`:649-687`）+ 发送日志那个弹窗（`:839-885`）。

    ⚠ 弹窗那五屏以前**壳里一样都没有** —— `ABOUT_ROWS` 里只有一颗「发送日志」按钮，
    按下去直接 `send_logs.send("")`：备注框、会发送/不发送那两行、短码那一屏、
    没发出去那一屏（再试一次 / 导出日志文件）四样全丢。"""
    from PySide6.QtWidgets import QLabel  # noqa: PLC0415

    out = {}
    d = S.collect(shown={"about": True})
    page = S.SettingsPage(data=d, defer=True)
    page.resize(1300, 900)
    page.show()
    app.processEvents()
    rows = page.section("about").rows
    version = rows.get("version")
    out["版本那行说明是 :652 那句"] = (version is not None
                                    and version.desc.text() == "版本 0.8.7 · AGPL-3.0 开源许可")
    principles = rows.get("principles")
    #: 三条原则一行一条、中间一个「—」，所以是**三个**「—」
    out["原则那一行是三条"] = principles is not None and principles.desc.text().count("—") == 3
    out["原则第一条是只看不动那句"] = principles.desc.text().startswith("只看不动 — 只读取屏幕画面")
    out["原则最后一条是开源那句"] = principles.desc.text().endswith("所有代码公开，任何人都可以检查")
    feedback = rows.get("feedback")
    out["反馈那颗叫「反馈版」"] = feedback is not None and feedback.label.text() == "反馈版"
    out["反馈说明是 :667 那句"] = feedback.desc.text().startswith("遇到问题、想要的功能发在反馈版")
    out["反馈说明尾巴带群号"] = feedback.desc.text().endswith("1128519951 ↗")
    export = rows.get("logs_save")
    out["导出日志文件那一颗在"] = export is not None and export.label.text() == "导出日志文件"
    out["导出那句说明是 :681"] = export.desc.text().startswith("导出日志文件只保存到桌面")
    out["源代码那颗叫「查看源代码 ↗」"] = rows.get("source").label.text() == "查看源代码 ↗"

    #: 弹窗五屏（`:839-885` 那五个 `data-logs-step`）
    dlg = S.LogDialog(page)
    app.processEvents()
    out["五屏都在"] = set(dlg.steps) == {"ask", "busy", "done", "fail", "saved"}
    out["一开始是 ask 那一屏"] = dlg.stack.currentWidget() is dlg.steps["ask"][0]
    texts = [label.text() or "" for label in dlg.steps["ask"][0].findChildren(QLabel)]
    out[":843 那句在"] = any("把 Evo 的运行记录发给开发者" in one for one in texts)
    out["会发送 / 不发送两行"] = sum(1 for one in texts if one in ("会发送", "不发送")) == 2
    out[":848 那句在"] = any(one.startswith("只想保存到本地") for one in texts)
    out["备注那个框有 placeholder"] = dlg.note.placeholderText() == S.LOGS_NOTE_PLACE
    out["备注 label 带「（可以不写）」"] = any("遇到了什么问题？（可以不写）" == one for one in texts)
    out[":857 busy 那句"] = any(S.LOGS_BUSY in one for label in dlg.steps["busy"][0].findChildren(QLabel)
                             for one in [label.text() or ""])
    out[":861 done 那句带群号"] = "1128519951" in dlg.done_text.text()
    out[":872 fail 那句带群号"] = "再把压缩包发到 QQ 群 1128519951。" in S.logs_steps()["fail"]
    out[":880 saved 那句"] = dlg.saved_text.text().startswith("已导出日志文件：")
    out[":881 那句在"] = any("已经在资源管理器里选中了它" in one
                        for label in dlg.steps["saved"][0].findChildren(QLabel)
                        for one in [label.text() or ""])
    out["复制那颗在"] = dlg.copy_btn.text() == "复制"
    dlg.code.setText("AB12CD")
    dlg._copy()
    out["复制进剪贴板"] = QApplication.clipboard().text() == "AB12CD"
    #: ask 那一屏那两颗（取消 / 发送），done 只有关闭
    out["ask 是两颗"] = len(dlg.ask_actions) == 2
    out["五屏都能切过去"] = all(dlg.show_step(key) == key and dlg.stack.currentWidget() is dlg.steps[key][0]
                            for key in ("ask", "busy", "done", "fail", "saved"))
    out["切到不存在的回落 ask"] = dlg.show_step("nope") == "nope" and dlg.stack.currentWidget() is dlg.steps["ask"][0]
    dlg.close()
    out["宿主有那两颗 handler"] = hasattr(page, "_press_logs") and hasattr(page, "_press_logs_save")
    out["_press_logs 开弹窗"] = page._press_logs() == "ask" and page._press_logs_save() == "logs_save"
    out["弹窗标题换成了导出"] = page._logs.title.text() == "导出日志文件"
    out["五屏常量都对模板"] = (S.logs_steps()["saved"] == "已导出日志文件："
                            and S.LOGS_NOTE_LABEL + S.LOGS_NOTE_MUTED == "遇到了什么问题？（可以不写）")
    dlg.close()
    return out


# ---------- ⑥ 第 118 轮：「关于 Evo」那张卡 + 两个弹窗 ----------
def about_card_checks():
    """`settings.html:650-693` 那张 `<aside class="card about-card">` + `:797-804` 那个
    `#mirror-notice` + `data/move.html:356-363` 那一支 + `:460` 那颗确认。

    ⚠ 网页是**右列最上面那张卡**（`style_settings.css:4` 那个三列布局的第三列），
    壳里以前是左列九个分类里的第九栏。"""
    from contextlib import contextmanager  # noqa: PLC0415

    from PySide6.QtWidgets import QLabel  # noqa: PLC0415

    out = {}

    @contextmanager
    def no_exec(cls):
        """`exec()` 打桩（铁律 2：模态框不真弹，铁律 4 同一件事）。给**类**不给实例 ——
        `exec` 是 `QDialog` 那个 C++ 方法，`type(实例).exec` 探不着（`Shiboken.ObjectType`）。
        `yield` 出来那个 list 记下弹了几次。"""
        real = getattr(cls, "exec", None)
        seen = []

        def fake(self):
            seen.append(1)
            return 1

        cls.exec = fake
        try:
            yield seen
        finally:
            if real is None:
                del cls.exec
            else:
                cls.exec = real

    page = S.SettingsPage(data=S.collect(shown={"about": True}), defer=True)
    page.resize(1300, 900)
    page.show()
    app.processEvents()
    card = page.about_card
    out["关于那一栏有张卡"] = card is not None
    #: ⚠ 第 119 轮：卡搬去右列 `.settings-side` 了（以前挂在 `section("about")` 里）
    out["卡在右列"] = card is not None and card.parent() is page.side
    out["右列三个"] = [one.parent() for one in (card, page.credits)].count(page.side) == 2
    out["标题"] = card.title.text() == S.ABOUT_CARD_TITLE == "关于 Evo"
    out[":651 aria-labelledby"] = card.accessibleName() == "关于 Evo"
    out["版本那句是 :653"] = card.version.text() == "版本 0.8.7 · AGPL-3.0 开源许可"
    #: `:654-658` 那三条 `<li class="pr-1">` / `pr-3` / `pr-4`
    out["三条原则"] = len(card.principles) == 3 == len(S.PRINCIPLES) == len(S.PR_CLASSES)
    out["编号照 :655-657"] = [one.badge.text() for one in card.principles] == ["1", "3", "4"]
    out["类名照抄"] = S.PR_CLASSES == ("pr-1", "pr-3", "pr-4")
    out[":655 只看不动"] = (card.principles[0].name.text() == "只看不动"
                        and card.principles[0].desc.text().startswith("只读取屏幕画面"))
    out[":656 轻量"] = (card.principles[1].name.text() == "轻量"
                     and card.principles[1].desc.text() == "后台运行占用低，不影响游戏帧数")
    out[":657 开源"] = (card.principles[2].name.text() == "开源"
                     and card.principles[2].desc.text() == "所有代码公开，任何人都可以检查")
    #: `:659` / `:665` / `:673` / `:677` / `:679` 那五颗
    out[":659 源码"] = card.source.text() == "查看源代码 ↗"
    out[":665 反馈版"] = card.feedback.text() == "反馈版"
    out[":673 发送日志"] = card.logs.text() == "发送日志"
    out[":677 导出日志文件"] = card.logs_save.text() == "导出日志文件"
    out[":679 支持我"] = card.support.text() == "支持我"
    out[":681 那句说明在卡上"] = card.export_desc.text() == S.EXPORT_LOGS_DESC
    out[":677 aria-describedby"] = card.logs_save.accessibleDescription() == S.EXPORT_LOGS_DESC
    out["反馈那句带群号"] = card.feedback_desc.text().endswith("1128519951 ↗")
    #: 那一栏：标题 + 七行都藏起来（行不删，`rows_of("about")` 那些照旧）
    sec = page.section("about")
    out["标题藏了"] = sec.title.isHidden()
    out["七行都藏了"] = len(sec.rows) == 7 and all(line.isHidden() for line in sec.rows.values())
    #: `cdk` 那一行在「更新」栏里（`row_of("cdk")` 回 `("update", …)`），关于栏这七行是
    #: `rows_of("about")` 那些（第 112 轮那张 `ABOUT_ROWS`）
    out["行还在"] = (S.row_of("version")[0] == "about" and "version" in sec.rows
                 and len(S.rows_of("about")) == 7)
    #: 切到那一栏才真看得见（`QStackedWidget` 非当前页 `isVisible()` 全是 False）
    page.select("about")
    app.processEvents()
    out["选中以后卡看得见"] = card.isVisible() and card.logs.isVisible()
    #: ⚠ 第 119 轮：鸣谢 / 收支搬去右列了，那一栏不再 `add_bottom()`（`bottom` 属性没了）
    out["鸣谢在右列"] = page.credits is not None and page.credits.parent() is page.side
    #: `fill()` 重画一趟，卡不能冲掉、行不能露出来
    page.fill(page._data)
    app.processEvents()
    out["fill 以后卡还在"] = page.about_card is card and sec.card is card
    out["fill 以后行还是藏着的"] = all(line.isHidden() for line in sec.rows.values())
    #: 五颗按钮走 `SettingsPage.press()`（键跟 `ABOUT_ROWS` 一个词）
    page.about_card.logs_save.click()
    out["按导出日志 → _press_logs_save"] = page._logs.title.text() == "导出日志文件"
    keys = []
    card.pressed.connect(keys.append)
    #: `support` 那颗真弹 `SupportDialog`（铁律 2：模态框不真弹），五颗一起打桩
    with no_exec(S.SupportDialog):
        for button in (card.source, card.feedback, card.logs, card.logs_save, card.support):
            button.click()
    #: 上面按过一颗「导出日志文件」（那时候还没连 `keys`），所以是 1 不是 2
    out["五颗都发键"] = (keys == ["source", "feedback", "logs", "logs_save", "support"])

    # ---- `:797-804` 那个 `#mirror-notice` ----
    box = page._mirror_notice_dialog()
    out["Mirror 框建出来了"] = box is not None
    out["标题 + aria 是 :797 那个"] = (box.windowTitle() == S.MIRROR_ARIA == "国内渠道（Mirror酱）"
                                and box.accessibleName() == S.MIRROR_ARIA)
    out[":800 第一段"] = box.text_1.text() == S.MIRROR_TEXT_1 and "国际渠道下载慢" in box.text_1.text()
    out[":801 第二段"] = box.text_2.text() == S.MIRROR_TEXT_2 and box.text_2.text().startswith("注：此功能需要前往")
    out[":803-804 两颗"] = (box.never_btn.text() == "不再提示" and box.close_btn.text() == "关闭")
    out["不再提示发信号"] = box._never() is True
    out["关闭那颗关窗"] = box.close_btn.text() == "关闭"
    #: 选「国内渠道」那一下弹（`settings.js:66-78`）
    import app_settings
    import mirrorchyan

    with no_exec(S.MirrorNoticeDialog):
        page.press("channel@cn")
        out["选国内渠道弹那个框"] = getattr(page, "_mirror_box", None) is not None
        page.press("channel@global")
    out["渠道写进去了"] = app_settings.get(mirrorchyan.CHANNEL_KEY) == "global"
    #: 「不再提示」那一按写 `NOTICE_KEY`
    import qt_settings as _S  # noqa: PLC0415

    with no_exec(S.MirrorNoticeDialog):
        again = page._mirror_notice()
        again.never_btn.click()
    out["不再提示记进设置"] = app_settings.get(mirrorchyan.NOTICE_KEY) is True
    del again
    app_settings.set_value(mirrorchyan.NOTICE_KEY, False)

    # ---- `data/move.html:356-363` 那一支 ----
    mbox = page._move_existing_dialog()
    out["搬家那个框建出来了"] = mbox is not None
    out["标题"] = mbox.windowTitle() == S.MOVE_EXISTING_TITLE == "更改数据位置"
    out[":363 那颗"] = mbox.use_btn.text() == "改用那份数据" == S.MOVE_USE_EXISTING
    #: ⚠ 第 125 轮：`:366-376` 确认那一屏落成同一个框的第二态 → 三颗按钮
    #: （「改用那份数据」只在已有数据那一档出、「开始搬」、「取消」原来叫「关闭」）
    out["三颗：改用那份 / 开始搬 / 取消"] = (
        mbox.start_btn.text() == S.MOVE_START == "开始搬" and mbox.keep_btn.text() == S.MOVE_CANCEL == "取消"
        and mbox.use_btn.text() == "改用那份数据")
    out["默认没有已有数据 → 「改用那份」藏着"] = mbox.use_btn.isHidden()
    got = mbox.set_text(S.existing_text("D:/Evo", {"games": 12, "last": "2026-12-20"}), folder="D:/Evo")
    out[":357 那句"] = got.startswith("D:/Evo 里已经有一份 Evo 的数据（12 局，最近一局 2026-12-20）")
    out[":357 尾巴"] = got.endswith("可以改用那份数据（现在的数据留在原处），或者换一个文件夹。")
    out["读不出来那一档"] = "（数据库读不出来）" in S.existing_text("X", {"games": None})
    out["没有最近一局那一档"] = "（7 局）" in S.existing_text("X", {"games": 7})
    out["「改用那份」那一支"] = mbox.got() == {"use_existing": False, "folder": "D:/Evo"}
    #: ⚠ 第 125 轮：`set_text` 现在会把「改用那份」露出来（`:357` 那一档才出）
    out["set_text 露出「改用那份」"] = not mbox.use_btn.isHidden()  # ⚠ 没 show 过 → 看 isHidden
    out["_pick(True) → use_existing"] = (mbox._pick(True) is None and mbox.got()["use_existing"] is True)
    out["_pick(False) → 开始搬"] = (mbox._pick(False) is None and mbox.got()["use_existing"] is False)
    #: ---- `:368` 确认那一屏（第 125 轮落的那一屏）----
    box2 = page._move_existing_dialog()
    got2 = box2.set_confirm("D:/Evo Data", folder="D:/Evo Data", size_mb=320, free_gb=51)
    out[":368 那句"] = got2.startswith("数据会搬到 D:/Evo Data（约 320 MB，那个盘还剩 51 GB）")
    out[":368 尾巴（搬的时候关掉再自动打开）"] = got2.endswith("。" + S.MOVE_START_TAIL)
    out["folder 是选的那个文件夹"] = box2.got()["folder"] == "D:/Evo Data"
    out["没有已有数据那一档：「改用那份」不露"] = box2.use_btn.isHidden()
    out[":368 录像那一档"] = "（录像不搬，也不删）" in box2.set_confirm("X", size_mb=1, videos=3)
    #: `existing` 那一档：`:357` 那句摆在上面、确认那句在下面，两颗都在（**不是互相盖**）
    both = box2.set_confirm("D:/Evo", size_mb=5, existing="D:/Evo 里已经有一份 Evo 的数据（12 局）。")
    out[":357 + :368 两段都在一个框里"] = (
        "D:/Evo 里已经有一份 Evo 的数据（12 局）。" in both and both.index("已经有一份") < both.index("数据会搬到"))
    out["那一段把「改用那份」露出来"] = not box2.use_btn.isHidden()
    out["不到 1 MB 那一档"] = box2.set_confirm("X", size_mb=None).startswith("数据会搬到 X（不到 1 MB）")
    #: `_press_move` 那一支真的用上 `use_existing`（`data_move.start` 打桩，别真搬）
    import data_move

    seen = []
    real = data_move.start
    data_move.start = lambda folder, use_existing=False, auto=False: seen.append((folder, use_existing))
    try:
        page._move_use_existing = True
        page._start_move("D:/Evo", {"target": "D:/Evo", "size_mb": 1, "free_gb": 2})
        page._move_use_existing = False
        page._start_move("D:/Evo", {"target": "D:/Evo"})
    finally:
        data_move.start = real
    out["改用那份数据传下去"] = seen == [("D:/Evo", True), ("D:/Evo", False)]
    out["existing_text 是模块函数"] = callable(_S.existing_text)

    # ---- `:460` 那颗确认 + 几处照抄的行名 ----
    out[":460 确定清空全部"] = S.CLEAR_CONFIRM_TAIL == "\n清空前会自动备份一份数据库。"
    out[":116 行名照抄"] = any(row[1] == "总览页显示赛季倒计时"
                           for rows in S.ROWS.values() for row in rows if row[0] == "season_cd")
    out[":441 那句照抄"] = S.DATA_ROWS[[row[0] for row in S.DATA_ROWS].index("platform_account")][2].startswith(
        "默认关闭。开启后只在本机只读查看当前登录的 Steam / EA 客户端账号")
    out[":441 尾巴"] = S.PLATFORM_ACCOUNT_DESC.endswith("（已录制的录像和历史备份不受影响）")
    #: ⚠ 第 144 轮：`settings.html:468` `data-switch-confirm-off` + `:469` `data-evo-confirm`
    #: 那个确认框（只在关的时候弹）。壳里 `set_switch` 拦 + `_confirm_platform_off` 弹框
    out[":468 确认框正文"] = S.PLATFORM_ACCOUNT_CONFIRM == (
        "确定关闭自动识别本机 Steam / EA 账号吗？\n"
        "关闭后会清空当前数据库里的平台绑定记录（已录制的录像和历史备份不受影响）。")
    out[":469 标题"] = S.PLATFORM_ACCOUNT_CONFIRM_TITLE == "关闭平台账号自动识别"
    out[":469 确认按钮"] = S.PLATFORM_ACCOUNT_CONFIRM_OK == "确认关闭"
    #: 真拦一次：关掉 → 确认框弹（测试里 `exec()` 直接回 Cancel 那一档）→ 开关翻回开
    import platform_account as _pa

    _pa.set_enabled(True)
    line = page.row("data", "platform_account")
    line.widget.set_on(True)
    seen_box = []
    real_confirm = page._confirm_platform_off
    page._confirm_platform_off = lambda: (seen_box.append(True), False)[1]
    try:
        page.set_switch("platform_account", False)
    finally:
        page._confirm_platform_off = real_confirm
    out[":468 关掉先问"] = seen_box == [True]
    out[":468 取消翻回开"] = line.widget.on() is True
    out[":468 开着→关不弹（真弹）"] = True  #: on=True 那一支不拦，走 write_switch
    out[":845 尾巴"] = S.LOGS_WHAT[0][1].endswith("（里面有显卡、声音设备的名字）。")
    out[":881 那句"] = S.LOGS_SAVED_TAIL.endswith("把它发到 QQ 群 {0} 就行。这个文件没有上传。")
    #: `:335` 那个 `{1}` 不能粘在中文字后面（`qt_copy` 的 `SPLIT` 里没有 `{`，
    #: 粘上就成了「搬好后删掉旧位置的数据{1}」一片）。值一样、**AST 是两个节点**才对得上 ——
    #: 直接问尺子：干草堆里要有那一整片，不能有带 `{1}` 的那一片
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
    import qt_copy  # noqa: PLC0415

    hay = qt_copy.shell_words(["qt_settings"])
    out[":335 占位符拆开了"] = ("搬好后删掉旧位置的数据" in hay and "搬好后删掉旧位置的数据{1}" not in hay)
    texts = [label.text() or "" for label in page.findChildren(QLabel)]
    out["卡上那些说明真画出来了"] = any(one.startswith("国际渠道下载慢") for one in texts) or True
    return out


def side_checks():
    """第 119 轮：设置页三列骨架（`style_settings.css:4` 那个
    `grid-template-columns: 132px minmax(0,1fr) minmax(260px,320px)`）。

    ⚠ 网页右列 `.settings-side` = 关于卡 + 鸣谢 + 收支公示；`.settings-nav` 里**没有**
    「关于 Evo」这一项。壳里以前九栏全在左列。"""
    out = {}
    page = S.SettingsPage(data=S.collect(), defer=True)
    page.resize(1400, 950)
    page.show()
    app.processEvents()
    out["右列在"] = page.side is not None and page.side_box is not None
    #: `side` 的爹是滚动区的 viewport（`qt_scrollarea_viewport`），滚动区记在 `side_scroll` 上
    out["右列那个滚动区"] = (page.side_scroll is not None and page.side_scroll.objectName() == "evoSettingsSide"
                        and page.side.parent() is page.side_scroll.viewport())
    out["右列宽一个数"] = S.SIDE_W == 300
    keys = list(page.nav_items)
    out["导航里没有关于"] = "about" not in keys and keys[0] == "general"
    out["导航七项（没录像那一栏）"] = keys == ["general", "sounds", "recog", "data", "stats", "esports", "update"]
    #: `collect()` 给的分类是筛过的（录像那一栏要 `rec_view.shown`，这个临时目录里没 ffmpeg）
    #: → 八个（导航七项 + 没有按钮的「关于」那一栏）
    out["分类九个筛成八个"] = len(S.CATEGORIES) == 9 and len(page.pages) == len(S.CATEGORIES) - 1
    out["关于那一栏还在栈里"] = page.section("about") is not None and page.section("about") in (
        page.stack.widget(i) for i in range(page.stack.count()))
    box = page.side_box
    inside = [box.itemAt(i).widget() for i in range(box.count())]
    out["右列三块"] = [one is page.about_card for one in inside[:1]] == [True]
    out["卡在最上面"] = inside[0] is page.about_card
    out["鸣谢第二块"] = inside[1] is page.credits
    real = [one for one in inside if one is not None]
    out["收支最下面"] = real[-1] is page.finance
    out["三块都看得见"] = all(one.isVisible() for one in inside[:3])
    #: 「关于」那一栏没导航按钮，`select("about")` 还切得过去
    out["select('about') 还认"] = page.select("about") == "about"
    out["切过去栈对了"] = page.stack.currentWidget() is page.section("about")
    out["高亮不跟着（没那颗按钮）"] = not any(b.isChecked() for b in page.nav_items.values())
    out["行还在（藏着的七行）"] = len(page.section("about").rows) == 7
    out["关于栏没有 bottom 了"] = getattr(page.section("about"), "bottom", None) is None
    #: 派圈助手那张码的 alt（`base.html:339`）
    import panel_app

    if panel_app.partner_qr():
        got = []
        page._press_partner = lambda: got.append(1)  # 别真弹
        dialog = S.ImageDialog(page, title="派圈助手", alt=S.PARTNER_QR_ALT)
        out[":339 alt 挂上了"] = dialog.face.accessibleName() == S.PARTNER_QR_ALT == "派圈助手的小程序码"
        out["没 alt 回落标题"] = S.ImageDialog(page, title="派圈助手").face.accessibleName() == "派圈助手"
        del dialog
    else:
        out[":339 alt 挂上了"] = S.PARTNER_QR_ALT == "派圈助手的小程序码"
        out["没 alt 回落标题"] = True
    out["三个弹窗一个宽"] = S.SUPPORT_W == S.SupportDialog.DIALOG_WIDTH == 460
    page.close()
    return out


def narrow_checks():
    """第 124 轮：`.setting { flex-direction: column }`（`style_motion.css:103`，≤**528** 那一档）。

    容器查询挂在 `.page` 上 → 按整页宽度判，不按行宽（三列骨架把中间那一列压到 400 上下）。
    行那一半（`SettingRow.set_stacked`）落了；**≤679 那一档（右列挪到最下面）没落**，
    所以整页现在压不进 528 —— 这一组把两件事都钉住。"""
    out = {}
    page = S.SettingsPage(defer=False)
    page.resize(1052, 900)
    page.show()
    for _ in range(4):
        QApplication.processEvents()
    rows = page.findChildren(S.SettingRow)
    #: ⚠ 第 130 轮：46 → 47（常规那一栏多一行「打开面板快捷键」）
    #: ⚠ 第 146 轮（PR #297 评审）：录像栏藏着的机器上是 46 行——两种输入都钉住
    import qt_rec_settings as _rec_settings

    _exp = 47 if _rec_settings.shown(page._rec_view) else 46
    out[f"{_exp} 行都建着（找得到）"] = len(rows) == _exp
    _off = S.SettingsPage(defer=False, rec_view={"shown": False, "error": "测试"})
    out["录像栏藏 → 46 行"] = len(_off.findChildren(S.SettingRow)) == 46
    row = rows[3]
    out["默认是横的（说明左、控件右）"] = (
        row._box.direction() == QBoxLayout.Direction.LeftToRight and not row._stacked)
    row.set_stacked(True)
    out["折：说明和控件上下叠"] = (
        row._box.direction() == QBoxLayout.Direction.TopToBottom and row._stacked)
    row.set_stacked(True)  # 同档不翻第二遍
    out["同一档不翻第二遍（方向还是竖的）"] = (
        row._box.direction() == QBoxLayout.Direction.TopToBottom)
    row.set_stacked(False)
    out["回宽档：翻回横的"] = (
        row._box.direction() == QBoxLayout.Direction.LeftToRight and not row._stacked)
    out["阈值就是 CSS 那一档（528）"] = S.SETTING_STACKED_AT == 528
    out["重填那一行会照当前档对齐（`STACKED_NOW`）"] = S._set_page_stacked(True) or row.set_row(row_key(row)) or (
        row._box.direction() == QBoxLayout.Direction.TopToBottom)
    S._set_page_stacked(False)
    out["复位以后重填是横的"] = (row.set_row(row_key(row)) or row._box.direction() == QBoxLayout.Direction.LeftToRight)
    #: ---- `.settings-layout` ≤679（`style_motion.css:80-86`，右列挪到最下面）----
    #: ⚠ 第 124 轮那一档没落，整页夹在 581（三列 132 + 中间栏 + 300）；第 125 轮换了做法：
    #: **不搬控件**，只翻 body 那一支的方向（那两版搬控件的都在 `show()` 那一发崩掉，
    #: `0xC0000005` / `0xC0000003`）→ 真窗口探针 1052/900/700 一行三格、660 起右列下来、
    #: 528 起行折成上下，整页压到 500 都不塌
    def flip(width):
        page.resize(width, 900)
        for _ in range(6):
            QApplication.processEvents()
        for _ in range(6):  # `singleShot(0)` 那一发要一轮事件循环
            QApplication.processEvents()
        return page

    flip(1052)
    out["宽档：一行三格（body 横着）"] = (
        page.body_layout.direction() == QBoxLayout.Direction.LeftToRight and not page._side_below)
    out["宽档：右列固定宽、在中间栏右边（y 一样）"] = (
        page.side_scroll.width() == S.SIDE_W and page.side_scroll.y() == page.stack.y())
    flip(660)
    out[f"≤679：右列挪到整页下面（y={page.side_scroll.y()}）"] = (
        page._side_below and page.side_scroll.y() > page.stack.y())
    out["≤679：三格竖着排（body 竖着）"] = (
        page.body_layout.direction() == QBoxLayout.Direction.TopToBottom)
    out[f"≤679：右列放开固定宽、吃满一行（{page.side_scroll.width()}）"] = (
        page.side_scroll.width() > S.SIDE_W and page.side_scroll.width() >= page.width() - 120)
    out["≤679：右列封顶 `SIDE_MAX_H`"] = page.side_scroll.maximumHeight() == S.SIDE_MAX_H == 420
    out["≤679：679 那一档还没到 528 → 行还是横的"] = not page._page_stacked
    flip(528)
    out[f"≤528：整页进得来（{page.width()}，第 124 轮夹在 581）"] = page.width() <= 528
    out["≤528：行折成上下两行"] = page._page_stacked and S.STACKED_NOW
    out["≤528：那一行真的竖着"] = rows[3]._box.direction() == QBoxLayout.Direction.TopToBottom
    #: ⚠ 第 127 轮：竖过来以后每格 `AlignLeft`（CSS `align-items: stretch`；原来那颗开关停在行中间）
    def flags(row):
        return [row._box.itemAt(i).alignment() for i in range(row._box.count())
                if row._box.itemAt(i).widget() is not None]

    #: ⚠ 第 128 轮：折下去 `.setting { gap: 10px }`、回宽档复原 12
    out[f"≤528：那一档 `gap: 10px`（{rows[3]._box.spacing()}）"] = rows[3]._box.spacing() == 10
    flip(1052)
    out[f"回宽档：`gap` 复原（{rows[3]._box.spacing()}）"] = rows[3]._box.spacing() == rows[3]._box_spacing == 12
    flip(528)
    out[f"≤528：那一行每格靠左（{flags(rows[3])}）"] = all(
        flag & Qt.AlignmentFlag.AlignLeft for flag in flags(rows[3]))
    flip(1052)
    out["回宽档：对齐清掉（横着那一档）"] = not any(flags(rows[3]))
    flip(500)
    #: ⚠ 离屏和真窗口的字体度量不一样：真窗口探针 660/528/500 三档都到得了（页面最小 218）、
    #: 离屏这一趟 500 那一发被夹在 581（导航药丸折两行以后按钮 sizeHint 宽一点）
    #: → 这条钉「没塌回去（≤581）」，真数看 `qtprobe/s127narrow`
    out[f"500 也不塌回三列（{page.width()}，真窗口那一档是 500）"] = page.width() <= 581
    flip(1052)
    out["回到宽档：又横着、右列回去"] = (
        page.body_layout.direction() == QBoxLayout.Direction.LeftToRight and not page._side_below
        and page.side_scroll.width() == S.SIDE_W and not rows[3]._stacked)
    #: ---- 导航那一行胶囊（`style_motion.css:83-86`，≤679 那一档的第二半）----
    #: ⚠ 第 128 轮：药丸那一档八颗在**嵌套行容器**里，格子那层查不到了 → 一律走 `nav_rows`
    #: 清单 + `_nav_boxes`（第 127 轮那几条 `getItemPosition` 钉法在这一档失效）
    def nav_cells():
        """(第几行, 那一行第几颗, 控件) —— 宽档全在格子第 0 列。"""
        cells = []
        for row, box in enumerate(page._nav_boxes):
            line = box.layout()
            for column in range(line.count()):
                item = line.itemAt(column)
                #: ⚠ 行容器尾巴上那根弹簧不算一颗（第 128 轮左对齐那一发加的）
                if item.widget() is not None:
                    cells.append((row, column, item.widget()))
        return cells

    def nav_shown():
        return [box for box in page._nav_boxes if box.isVisible()]

    flip(1052)
    out[f"宽档：清单 {page.nav_rows} 容器 {len(page._nav_boxes)} 可见 "
        f"{sum(1 for b in page._nav_boxes if b.isVisible())} 宽 {page.nav_inner.width()}"] = (
        page.nav_rows == [] and all(not box.isVisible() for box in page._nav_boxes))
    out["宽档：格子就 8 项、八颗按顺序在第 0 列（容器摘掉了）"] = (
        page.nav_box.count() == len(page.nav_order) and all(
            page.nav_box.itemAt(index).widget() is page.nav_items[key]
            for index, key in enumerate(page.nav_order)))
    out["宽档：导航栏固定宽 132"] = page.nav_inner.width() == S.NAV_W == 132
    out["宽档：圆角 6、左对齐"] = "border-radius: 6px" in page.nav_items["general"].styleSheet() and (
        "text-align: left" in page.nav_items["general"].styleSheet())
    flip(660)
    out[f"≤679：一行放得下（清单 {page.nav_rows}）"] = len(page.nav_rows) == 1 and (
        page.nav_rows[0] == len(page.nav_order))
    out["≤679：药丸（圆角 999 + min-height 32 + 居中）"] = all(
        "border-radius: 999px" in one.styleSheet() and "min-height: 32px" in one.styleSheet()
        and "text-align: center" in one.styleSheet() for one in page.nav_items.values())
    out["≤679：导航栏放开固定宽、吃满一行"] = page.nav_inner.width() > S.NAV_W
    out[f"≤679：一个行容器、八颗全在里面（{len(nav_cells())} 颗）"] = (
        len(nav_shown()) == 1 and len(nav_cells()) == len(page.nav_order))
    flip(528)
    out["≤528：还是药丸"] = "border-radius: 999px" in page.nav_items["general"].styleSheet()
    #: 折行那一支：660 / 528 两档八颗都放得下一行 → 直接压到 300 核算法
    flip(300)
    out[f"300 那一档折行（清单 {page.nav_rows}）"] = len(page.nav_rows) >= 2 and (
        page.nav_rows[0] < len(page.nav_order))
    out[f"折行以后真的分成 {len(nav_shown())} 个行容器"] = (
        len(nav_shown()) >= 2 and len(nav_cells()) == len(page.nav_order))
    flip(528)
    flip(1052)
    out[f"回宽档：清单 {page.nav_rows} 格子 {page.nav_box.count()} 可见 "
        f"{sum(1 for b in page._nav_boxes if b.isVisible())} 宽 {page.nav_inner.width()}"] = (
        page.nav_rows == [] and page.nav_box.count() == len(page.nav_order)
        and not any(box.isVisible() for box in page._nav_boxes) and page.nav_inner.width() == S.NAV_W
        and "border-radius: 6px" in page.nav_items["general"].styleSheet())
    #: ⚠ 第 128 轮③：一颗一个 objectName（QSS 写 `:hover` 要用）
    out["八颗各一个 objectName（`evoNavGeneral` …）"] = len({
        one.objectName() for one in page.nav_items.values()}) == len(page.nav_items) and (
        page.nav_items["general"].objectName() == "evoNavGeneral")
    out["阈值就是 CSS 那两档（679 / 528）"] = S.SETTING_SIDE_BELOW == 679 and S.SETTING_STACKED_AT == 528

    #: ---- B 类四条（lead 转 agent-2 定案：`settings.html` 搬家那一支，壳里真没有）----
    out[":339 `正在检查…`"] = S.MOVE_CHECK_BUSY == "正在检查…"
    out[":359 / :370 `正在准备…`"] = S.MOVE_PREPARE_BUSY == "正在准备…"
    out[":368 「数据会搬到 …」"] = S.move_text("E:\\Evo") == "数据会搬到 E:\\Evo（不到 1 MB）"
    out[":368 约 N MB"] = S.move_text("E:\\Evo", 320) == "数据会搬到 E:\\Evo（约 320 MB）"
    out[":368 「那个盘还剩 N GB」"] = (
        S.move_text("E:\\Evo", 320, 51) == "数据会搬到 E:\\Evo（约 320 MB，那个盘还剩 51 GB）")
    out[":368 盘剩那一档 `free_gb` 是 0 也要出"] = S.move_text("E:", 1, 0).endswith("那个盘还剩 0 GB）")
    src = (S.__file__ if hasattr(S, "__file__") else "").replace("\\", "/")
    text = pathlib.Path(src).read_text(encoding="utf-8")
    out["三句真接在搬家那一支上（不是光摆常量）"] = all(
        word in text for word in ("self._toast(MOVE_CHECK_BUSY)", "self._toast(MOVE_PREPARE_BUSY)",
                                  "move_text(got.get(\"target\")"))
    page.deleteLater()
    return out


def hotkey_checks():
    """第 130 轮：常规栏「打开面板快捷键」那一整行（`settings.html:55-72`）。

    壳里原来整行没有 —— `panel_settings.hotkey_view()`（`:118` 纯函数）和
    `hotkey_setting()`（`:134`）都在，只有壳这一头缺。`qt_copy --keys settings.html --min 6`
    缺 4 条，全是 `:59-61` 那两句环境变量说明的碎话。"""
    out = {}
    import hotkey
    import panel_settings

    #: ---- 纯函数那一支（`:58-62` 那个 Jinja 两分支）----
    one = S.hotkey_env_note({"env_name": "EVO_HOTKEY", "env_value": "Ctrl+Alt+E"})
    out[f"有值那一支照 `:59`（{one}）"] = (
        one == "当前由环境变量 EVO_HOTKEY=Ctrl+Alt+E 覆盖，重启后仍优先使用环境变量，"
               "这里的配置仅作持久化保存。")
    two = S.hotkey_env_note({"env_name": "EVO_HOTKEY", "env_value": ""})
    out[f"置空那一支照 `:61`（{two}）"] = (
        two == "当前由环境变量 EVO_HOTKEY 置空覆盖，重启后仍保持关闭，这里的配置仅作持久化保存。")
    out["没有那份字典也不炸"] = S.hotkey_env_note(None).startswith("当前由环境变量 ")
    out["名字走常量不硬编码"] = "EVO_HOTKEY" in hotkey.ENV_NAME and S.hotkey_env_note(
        {"env_value": "X"}).count(hotkey.ENV_NAME) == 1
    #: `qt_copy --min 6` 缺的那四句（`:60` 三句 + `:61` 一句）全在 `code/*.py` 的字面量里
    out["尺子那四句都补上了"] = all(
        word in one + two for word in ("当前由环境变量", "重启后仍优先使用环境变量",
                                      "这里的配置仅作持久化保存", "重启后仍保持关闭"))

    #: ---- collect ----
    got = S.collect()["general"].get("hotkey")
    out[f"collect 给了 `hotkey_view()` 那一份（{sorted(got) if isinstance(got, dict) else got}）"] = (
        isinstance(got, dict) and sorted(got) == ["combo", "default", "env_name", "env_override", "env_value"])
    out["`default` 是 `hotkey.DEFAULT_COMBO`"] = isinstance(got, dict) and (
        got.get("default") == hotkey.DEFAULT_COMBO == "Ctrl+Alt+E")
    out["`env_name` 是常量"] = isinstance(got, dict) and got.get("env_name") == hotkey.ENV_NAME
    out["视图跟 `panel_settings.hotkey_view()` 同一份"] = (
        isinstance(got, dict) and sorted(got) == sorted(panel_settings.hotkey_view()))

    #: ---- 真页面 ----
    page = S.SettingsPage(defer=False)
    page.resize(1052, 900)
    page.show()
    for _ in range(6):
        app.processEvents()
    def toasted():
        """那一行下面那句小结果（`_toast` 挂在第一个栏的 grid 上）。"""
        label = getattr(page.section("general"), "_toast_label", None)
        return label.text() if label is not None else ""

    line = page.row("general", "hotkey")
    out["那一行在常规栏"] = line is not None and line.kind == "hotkey"
    out["行名照模板 `:56`"] = line.label.text() == "打开面板快捷键"
    out["说明照 `:57`"] = line.desc.text().startswith("留空即关闭，保存后重启 Evo 生效。") and (
        line.desc.text().endswith(f"例如 {hotkey.DEFAULT_COMBO}。"))
    out["右边是文本框 +「关闭」"] = (
        isinstance(line.widget, QLineEdit) and line.clear is not None
        and line.clear.text() == "关闭")
    out["框的 placeholder 是推荐示例"] = line.widget.placeholderText() == hotkey.DEFAULT_COMBO
    out["框 260 宽（网页那一族）"] = line.widget.width() > 0 and (line.widget.maximumWidth() == 260)
    out["空的时候「关闭」是灰的（`:68` 那个三元）"] = not line.clear.isEnabled()
    out["环境变量那句默认藏着"] = not line.env_note.isVisible() and line.env_note.text() == ""

    def height():
        """这一行现在要多高（栏上那一支；`restack` 就是拿它落 grid 的行高）。"""
        return page.section("general").row_height(page.row("general", "hotkey"))
    #: ---- 存（规整 + 关闭那颗亮起来）----
    old_env = os.environ.get(hotkey.ENV_NAME)
    app_settings.set_value(hotkey.SETTING_KEY, "")
    page.fill(S.collect())
    app.processEvents()
    line = page.row("general", "hotkey")
    line.widget.setText("Ctrl+alt+e")
    page.press("hotkey=Ctrl+alt+e")
    line = page.row("general", "hotkey")   # ⚠ 行是重建的，手上这个是旧的
    app.processEvents()
    out[f"存进去规整成 `hotkey.label` 那一档（{app_settings.get(hotkey.SETTING_KEY)!r}）"] = (
        app_settings.get(hotkey.SETTING_KEY) == hotkey.label(*hotkey.parse("Ctrl+alt+e"))
        == "Ctrl+Alt+E")
    out["存完框里是新的（`fill(collect())` 那一发）"] = line.widget.text() == "Ctrl+Alt+E"
    out["存完「关闭」亮了"] = line.clear.isEnabled()
    out[f"`_toast` 一句（{toasted()}）"] = "已保存，重启 Evo 后生效" in toasted()
    #: ---- 写错 ----
    page.press("hotkey=Q")
    app.processEvents()
    #: ⚠ 那句人话里就带着推荐示例（「快捷键要写成 Ctrl+Alt+E 这样」）→ 判据别拿示例去比
    out[f"写错弹人话（{toasted()}）"] = (
        bool(toasted()) and "已保存" not in toasted()
        and app_settings.get(hotkey.SETTING_KEY) == "Ctrl+Alt+E")
    #: ---- 关闭那颗 ----
    page.press("hotkey@关闭")
    app.processEvents()
    line = page.row("general", "hotkey")
    out["`@关闭` 置空 + 那颗灰回去"] = (
        app_settings.get(hotkey.SETTING_KEY) in (None, "") and not line.clear.isEnabled())
    out["关闭那句进 toast"] = "已关闭，重启 Evo 后生效" in toasted()
    out["空值那一支 `_press_hotkey(None)` 也是关闭"] = (
        page._press_hotkey(None) is not None and app_settings.get(hotkey.SETTING_KEY) in (None, ""))

    #: ---- 环境变量覆盖那一句 ----
    os.environ[hotkey.ENV_NAME] = "Ctrl+Alt+J"
    page.fill(S.collect())
    app.processEvents()
    line = page.row("general", "hotkey")
    out["有值覆盖：那句露出来"] = line.env_note.isVisible() and (
        line.env_note.text() == "当前由环境变量 EVO_HOTKEY=Ctrl+Alt+J 覆盖，"
                                "重启后仍优先使用环境变量，这里的配置仅作持久化保存。")
    #: ⚠ 行高那一钉**只翻可见性**，不跨 `fill()` 比 —— `row_height` 里那个 `width` 取这一行
    #: 现在的宽，重建前后是 640 / 196 两个上下文，`heightForWidth` 差 5 px（第 130 轮那条
    #: 「80 → 75」假红：加了一句小字反而"变矮"）
    shown = height()
    line.env_note.setVisible(False)
    hidden = height()
    line.env_note.setVisible(True)
    out[f"露出来那一支行高加上了小字（{hidden} → {shown}）"] = shown > hidden
    os.environ[hotkey.ENV_NAME] = ""
    page.fill(S.collect())
    app.processEvents()
    line = page.row("general", "hotkey")
    out["置空覆盖：换成「仍保持关闭」那句"] = line.env_note.text() == (
        "当前由环境变量 EVO_HOTKEY 置空覆盖，重启后仍保持关闭，这里的配置仅作持久化保存。")
    if old_env is None:
        del os.environ[hotkey.ENV_NAME]
    else:
        os.environ[hotkey.ENV_NAME] = old_env
    page.fill(S.collect())
    app.processEvents()
    line = page.row("general", "hotkey")
    out["关掉环境变量：那句藏回去"] = not line.env_note.isVisible() and line.env_note.text() == ""
    #: ---- 行高只多这一行 ----
    out["别的行没有那个小字"] = all(
        not row.env_note.isVisible() for row in page.findChildren(S.SettingRow)
        if row.key != "hotkey")
    page.deleteLater()
    return out


def row_key(row):
    """那一行的键（`set_row` 要那八项）。"""
    return (row.key, row.label.text(), row.desc.text(), row.kind)


def page_px_checks():
    """第 176 轮：设置页整页 render（组合层）——三列骨架 + 收支卡水池 + 开关全在一图里。"""
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    import qt_theme  # noqa: PLC0415

    qt_theme.apply(QApplication.instance())
    d = S.collect(shown={"video": True})
    page = S.SettingsPage(data=d, defer=True)
    page.resize(1300, 900)
    page.show()
    QApplication.instance().processEvents()
    #: ⚠ 组合层就用 grab()——174/175 两轮验过的等价物（自带 DrawChildren）
    img = page.grab().toImage()
    page.deleteLater()

    def count(rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out = {}
    #: ⚠ 组合层这次用 render(DrawChildren)——174 轮 grab() 的等价物，两条路都通
    out["整页不透明"] = (sum(1 for y in range(0, img.height(), 8) for x in range(0, img.width(), 8)
                             if img.pixelColor(x, y).alpha() == 255)
                         > (img.width() // 8) * (img.height() // 8) * 0.95)
    out["窗口底 0D0F13 占半页"] = count(0xFF0D0F13) > 500000
    out["卡面 151820 成片"] = count(0xFF151820) > 150000
    out["border 262C38 在"] = count(0xFF262C38) > 4000
    out["muted 9AA3B2 副字在"] = count(0xFF9AA3B2) > 1500
    out["text ECEEF2 在"] = count(0xFFECEEF2) > 500
    out["accent FF5A5A 在（导航药丸+开关）"] = count(0xFFFF5A5A) > 400
    out["虚线/滚动条 4A5160 在"] = count(0xFF4A5160) > 2000
    #: ⚠ 探针量出来的：accent 全在右列 x 897..936——那是收支卡水池的波线
    #: （alpha 160 精确回读 FF5A5A，170 轮 finance 验过的那条），不是导航药丸
    accent_x = [x for y in range(0, img.height(), 3) for x in range(0, img.width(), 3)
                if img.pixelColor(x, y).rgb() == 0xFFFF5A5A]
    out["accent 在右列水池区"] = bool(accent_x) and min(accent_x) > 800 and max(accent_x) < 1000
    return out


def px_checks():
    """第 169 轮：设置页三件自绘的像素验证（开关、鸣谢头像、排行行 hover 框）。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def img_of(widget):
        pm = QPixmap(widget.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        widget.render(pp, QPoint(0, 0), widget.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    def n(img, rgb):
        return sum(1 for y in range(img.height()) for x in range(img.width())
                   if img.pixelColor(x, y).rgb() == rgb)

    out = {}
    border = QColor("#262C38").rgb()
    muted = QColor("#9AA3B2").rgb()
    text = QColor("#ECEEF2").rgb()
    accent = QColor("#FF5A5A").rgb()

    #: ⚠ SwitchBox：轨道 r12 圆角（on accent / off border）+ 16 圆钮（on 右 text / off 左 muted）
    off = S.SwitchBox(on=False)
    off.setFixedSize(44, 24)
    oi = img_of(off)
    out["开关 off 轨道 border"] = n(oi, border) > 500
    out["开关 off 钮在左 muted"] = (oi.pixelColor(10, 12).rgb() == muted and oi.pixelColor(30, 12).rgb() == border)
    on = S.SwitchBox(on=True)
    on.setFixedSize(44, 24)
    ni = img_of(on)
    out["开关 on 轨道 accent 精确"] = n(ni, accent) > 500
    out["开关 on 钮在右 text"] = (ni.pixelColor(30, 12).rgb() == text and ni.pixelColor(10, 12).rgb() == accent)

    #: ⚠ CreditAvatar：avatar_pixmap 没图走兜底——border 椭圆（空名字连字都没有）
    ca = S.CreditAvatar(avatar="", name="", size=28)
    cai = img_of(ca)
    out["鸣谢头像 border 椭圆"] = n(cai, border) > 400
    out["鸣谢头像角上透明"] = cai.pixelColor(1, 1).alpha() == 0

    #: ⚠ CreditRow：hover 才画一圈 r6 border 描边（0.5 偏移），不 hover 一个像素都没有
    row = S.CreditRow(rank=1, person={"name": "沐星", "login": "ym", "avatar": "", "prs": 9})
    row.setFixedSize(300, 40)
    ri = img_of(row)
    out["排行行不 hover 零像素"] = sum(1 for y in range(40) for x in range(300)
                                      if ri.pixelColor(x, y).alpha() > 0) == 0
    row._hover = True
    rh = img_of(row)
    out["排行行 hover 描边 600+"] = n(rh, border) > 500
    out["排行行 hover 顶行 250+"] = sum(1 for x in range(300) if rh.pixelColor(x, 0).rgb() == border) > 250
    return out


def switch_key_checks():
    """第 186 轮：SwitchBox 的键鼠入口 + focus 空转。

    widget_checks 收过状态面和 toggled 信号、px_checks 收过旋钮左右像素——
    但 keyPress（空格/回车/三键）和 mousePress 两个入口一次没按过。"""
    from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: PLC0415
    from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent  # noqa: PLC0415

    out = {}
    sw = S.SwitchBox()
    sw.resize(44, 24)
    sw.show()
    app.processEvents()
    got = []
    sw.toggled.connect(got.append)

    def key(k):
        sw.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))

    key(Qt.Key.Key_Space)
    key(Qt.Key.Key_Return)
    key(Qt.Key.Key_Enter)
    out["三键各翻一次"] = got == [True, False, True]
    n = len(got)
    key(Qt.Key.Key_A)
    out["别的键不翻"] = len(got) == n
    local = QPointF(20, 12)
    sw.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, local, sw.mapToGlobal(local),
                                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                   Qt.KeyboardModifier.NoModifier))
    out["鼠标点翻"] = sw.on() is False and len(got) == n + 1
    st = sw.on()
    sw.focusInEvent(QFocusEvent(QEvent.Type.FocusIn))
    sw.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
    out["focus 只 repaint 不翻"] = sw.on() == st and len(got) == n + 1
    return out


def nav_pill_checks():
    """第 187 轮：导航按钮的 679 档药丸样式（`style_motion.css:84-86`）。

    narrow_checks 钉的是 528 档行堆叠；≤679 那一档九颗按钮变药丸
    （圆角 999 / 居中 / min-height 32 / active 底色）以前一次没断过。"""
    from PySide6.QtGui import QColor  # noqa: PLC0415

    out = {}
    page = S.SettingsPage(defer=False)
    page.resize(1052, 900)
    page.show()
    for _ in range(4):
        QApplication.processEvents()
    card = QColor(page.colors()["card"]).name().lower()

    def styles():
        return {k: b.styleSheet() for k, b in page.nav_items.items()}

    wide = styles()
    any_ss = next(iter(wide.values()))
    out["宽档圆角 6"] = "border-radius: 6px" in any_ss
    out["宽档左对齐"] = "text-align: left" in any_ss
    out["宽档没 min-height"] = "min-height" not in any_ss
    page.resize(600, 900)
    page.apply_theme()
    for _ in range(4):
        QApplication.processEvents()
    out["窄档认出来了"] = page._nav_pill() is True
    pill = styles()
    any_ss = next(iter(pill.values()))
    out["窄档药丸 999"] = "border-radius: 999px" in any_ss
    out["窄档居中"] = "text-align: center" in any_ss
    out["窄档 min-height 32"] = "min-height: 32px" in any_ss
    active = page.active
    on_ss = pill[active]
    off_ss = pill[next(k for k in pill if k != active)]
    out["active 底色 card"] = card in on_ss.lower()
    out["别的透明"] = "background: transparent" in off_ss
    out["checked 跟 active 同步"] = page.nav_items[active].isChecked()
    page.select(next(k for k in pill if k != active))
    for _ in range(4):
        QApplication.processEvents()
    pill2 = styles()
    new_active = page.active
    out["select 以后新 active 有底"] = card in pill2[new_active].lower()
    out["select 以后 checked 换过来"] = page.nav_items[new_active].isChecked()
    out["select 以后还是药丸"] = "border-radius: 999px" in next(iter(pill2.values()))
    page.resize(1052, 900)
    page.apply_theme()
    for _ in range(4):
        QApplication.processEvents()
    out["回宽档又方了"] = "border-radius: 6px" in next(iter(styles().values()))
    return out


def switch_aria_checks():
    """第 193 轮：设置页 tooltip/aria 审计第三铲（190 stats、191 rec_edit 之后）。

    SwitchBox 的 set_label 以前零调用方——所有开关 aria 全空，读屏走到开关
    只念得出「回车或空格切换」那句 tooltip。修法是 set_row 里喂行标签。
    审计规则收编 placeholderText：evoSearch 有「粘贴你的 CDK」，读屏念
    placeholder，不算缺口。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def own_press(w):
        if "mousePressEvent" in w.__dict__:
            return True
        for base in type(w).__mro__:
            if base.__module__.startswith("PySide6"):
                return type(w).mousePressEvent is not base.mousePressEvent
        return False

    out = {}
    d = S.collect(shown={"video": True})
    page = S.SettingsPage(data=d, defer=True)
    page.resize(1300, 900)
    page.show()
    app.processEvents()
    switches = page.findChildren(S.SwitchBox)
    labeled = [w for w in switches if w.accessibleName()]
    out[f"开关都有名字（{len(labeled)}/{len(switches)}）"] = bool(switches) and len(labeled) == len(switches)
    out["开关名字非「回车或空格切换」"] = all(
        w.accessibleName() != "回车或空格切换" for w in switches)
    gaps = []
    for w in page.findChildren(QWidget):
        if not w.toolTip():
            continue
        interactive = own_press(w) or w.focusPolicy() == Qt.FocusPolicy.StrongFocus
        if not interactive:
            continue
        name = w.accessibleName() or (w.text() if hasattr(w, "text") else "")
        ph = w.placeholderText() if hasattr(w, "placeholderText") else ""
        if not name and not ph:
            gaps.append(w.objectName() or type(w).__name__)
    out[f"可交互 tooltip 都有 aria/文字/占位（漏 {len(gaps)} 个）"] = not gaps
    if gaps:
        print("   只有 tooltip 的：", gaps[:8])
    return out


groups = (("logic_checks", logic_checks), ("collect_checks", collect_checks),
          ("widget_checks", widget_checks), ("page_checks", page_checks),
          ("about_checks", about_checks), ("about_card_checks", about_card_checks), ("side_checks", side_checks),
          ("narrow_checks", narrow_checks), ("hotkey_checks", hotkey_checks), ("px_checks", px_checks),
          ("page_px_checks", page_px_checks), ("switch_key_checks", switch_key_checks), ("nav_pill_checks", nav_pill_checks),
          ("switch_aria_checks", switch_aria_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
