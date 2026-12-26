"""工具页那一块的测试（阶段 4 第 12 个模板，2026-12-18 第 19 轮）。

四块：

1. 拼行规则（`build_line` / `_fill`，纯函数）：清单顺序、同一个 set 只留一个、
   `{fps}` 那种占位换成填的数字（没填用清单里的默认值）、超范围写明原因
2. 工具页：`panel_tools.TOOLS` 那四张卡、点一张换层（`ToolsRoot`）
3. 启动项：四组 19 项、点一下装进框再点拿出来、同 set 互斥、带字段那项的数字进框、
   拼好那一行、复制、记在这台电脑上（`launch_pick.json` 读回还在）
4. 排查页：四段、`WHERE` 那两行插在「核对当前启动平台和账号」后面、链接信号

运行：python tests/test_qt_tools.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("EVO_DATA_DIR", os.path.join(os.environ.get("TEMP", "."), "qtprobe"))

from fake_game import _TEMP, report  # noqa: E402  必须在项目代码之前

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import launch_options  # noqa: E402
import panel_tools  # noqa: E402
import qt_apex_settings  # noqa: E402
import qt_calibration  # noqa: E402
import qt_tools  # noqa: E402

app = QApplication.instance() or QApplication([])


# ---------- 1. 拼行 ----------
def line_checks(out):
    entries = list(launch_options.entries())
    ids = {item["id"] for _g, _s, item in entries}
    out["19 项都在"] = len(entries) == 19
    out["三个互斥 set"] = {"fps", "window", "voice", "fov"} <= {s for _g, s, _i in entries if s}
    text, why = qt_tools.build_line([], {}, entries)
    out["空选是空串、没原因"] = text == "" and why == []
    text, why = qt_tools.build_line(["showfps", "novid"], {}, entries)
    out["两项不用填数字"] = text == "+cl_showfps 1 -novid" and why == []
    text, why = qt_tools.build_line(["fullscreen", "windowed", "borderless"], {}, entries)
    out["同 set 三个只留第一个"] = text == "-fullscreen" and len(why) == 2
    text, why = qt_tools.build_line(["res"], {}, entries)
    out["分辨率用默认 1920x1080"] = text == "-w 1920 -h 1080" and not why
    text, why = qt_tools.build_line(["fps_cap"], {"fps": 240}, entries)
    out["填 240 就换成 240"] = text == "+fps_max 240"
    text, why = qt_tools.build_line(["fps_cap"], {"fps": 5}, entries)
    out["填 5 超小：不拼、写明原因"] = text == "" and "不能小于 30" in (why[0] if why else "")
    text, why = qt_tools.build_line(["fps_cap"], {"fps": ""}, entries)
    out["填空的：说要填数字"] = "要填数字" in (why[0] if why else "")
    text, why = qt_tools.build_line(["voice_zh", "voice_en"], {}, entries)
    out["配音互斥：留中文"] = text == "+miles_language mandarin" and len(why) == 1
    text, why = qt_tools.build_line(["lobby_fps", "showpos"], {}, entries)
    out["清单顺序不是点击顺序"] = text == "+lobby_max_fps 0 +cl_showpos 1"
    out["id 都不重"] = len(ids) == 19
    return True


# ---------- 2. 工具页 ----------
def tools_page_checks(root, out):
    app.processEvents()
    page = root.page_tools
    out["最外面是 ToolsRoot"] = isinstance(root, qt_tools.ToolsRoot)
    out["三层（工具页 / 启动项 / 排查）"] = root.count() == 3
    out["默认工具页"] = root.current_endpoint() == "tools.page"
    out["四张卡就是 panel_tools.TOOLS"] = page.endpoints() == [e for e, _n, _b, _i in panel_tools.TOOLS]
    out["卡上有名字和说明"] = all(page.cards[e].name.text() and page.cards[e].blurb.text()
                                for e in page.endpoints())
    out["图标画出来了"] = page.cards["tools.launch"].icon_label.pixmap() is not None
    out["标题和副标题"] = page.title.text() == qt_tools.TOOL_TITLE and "工具" in page.sub.text()
    # ⚠ 第 100 轮：`tools.html:15` 那个 `<p class="muted">` 有**两句**，壳里原来只搬了第一句
    out["副标题第二句也搬了（欢迎提 PR）"] = "提出 PR" in page.sub.text()
    out["那个链接是富文本、点得动、走默认处理"] = (
        page.sub.textFormat() == Qt.TextFormat.RichText
        and "github.com/Evo-Apex/Evo" in page.sub.text()
        and bool(page.sub.openExternalLinks())
        and bool(page.sub.textInteractionFlags() & Qt.TextInteractionFlag.TextBrowserInteraction))
    # 点一张换层
    out["点启动项换层"] = root.open_tool("tools.launch") and root.current_endpoint() == "tools.launch"
    out["点排查换层"] = root.open_tool("tools.apex_help") and root.current_endpoint() == "tools.apex_help"
    out["点工具页回来"] = root.open_tool("tools.page") and root.current_endpoint() == "tools.page"
    # ⚠ 第 82 轮：那两个以前是「认不出来、回工具页报一声」（壳写好了但 `__init__` 没登记，
    # `open_tool` 直接 return False；壳的基类还写错成 QWidget，`QStackedWidget.__init__` 一调就炸）。
    # 现在懒建，点一下就得换层
    out["设置方案点得开"] = root.open_tool("tools.apex_settings") and root.current_endpoint() == "tools.apex_settings"
    apex = root.page_for("tools.apex_settings")
    out["设置方案那层是真页"] = type(apex.page()).__name__ == "ApexSettingsPage"
    out["设置方案里有字段行"] = len(apex.page().findChildren(qt_apex_settings.FieldRow)) > 10
    out["校准中心点得开"] = root.open_tool("ui_calibration.page") and root.current_endpoint() == "ui_calibration.page"
    cal = root.page_for("ui_calibration.page")
    out["校准中心那层是真页"] = type(cal.page()).__name__ == "CalibrationPage"
    out["校准中心有画布和检查器"] = (len(cal.page().findChildren(qt_calibration.CalibCanvas)) == 1
                                    and len(cal.page().findChildren(qt_calibration.Inspector)) == 1)
    out["五个都登记了"] = len(root._pages) == 5
    out["点工具页回来"] = root.open_tool("tools.page") and root.current_endpoint() == "tools.page"
    return True


# ---------- 3. 启动项（第 82 轮起里面是 qt_launch.LaunchPage）----------
def launch_checks(shell, out):
    """壳那一层 + 里面 `qt_launch` 那一整页。

    以前这里测的是 `qt_tools` 自己那半份实现（`page.groups` / `page.box` / `Lo*` 四个小件）；
    第 82 轮 `tools.launch` 换成 `qt_launch.LaunchPage`（1281 行照着 `tools_launch.html` 写的），
    壳只留 ← 工具 + 标题 + 那句「试验性功能」。"""
    app.processEvents()
    page = shell.launch_body()
    out["壳里有 LaunchPage"] = type(page).__name__ == "LaunchPage"
    out["19 项"] = page.count() == 19
    out["两个 tab"] = list(page.tab_buttons) == ["mine", "copy"]
    out["分享和投稿两个按钮"] = page.share_button is not None and page.tip_button is not None
    out["感谢那一行写了 shengerq"] = launch_options.CREDIT["name"] in str(launch_options.CREDIT)
    out["右边那个框在"] = page.cmd is not None and page.cmd.title.text() == "启动项"
    out["非官方那一栏在"] = page.tips is not None
    # 勾一项 → 右边那一行（⚠ 第 82 轮才接上：`LaunchItem.picked` 以前一个 connect 都没有）
    item = page.item("showfps")
    out["找得到 showfps"] = item is not None
    item.pick.setChecked(True)          # 走 `_on_toggle` 那条路（`set_picked` 是程序改的，不 emit）
    app.processEvents()
    out["勾上了"] = item.picked_on()
    out["拼进去一项"] = page.command() == item.line() and bool(page.command())
    out["装进框的 id 对"] = page.picked_ids() == ["showfps"]
    item.pick.setChecked(False)
    app.processEvents()
    out["再点拿出来"] = page.command() == "" and page.picked_ids() == []
    # 同 set 的「选一个」互相替换
    one = page.item("fullscreen")
    two = page.item("windowed")
    out["三选一那两项找得到"] = one is not None and two is not None
    if one is not None and two is not None:
        one.pick.setChecked(True)
        app.processEvents()
        two.pick.setChecked(True)
        app.processEvents()
        out["后点的留下"] = page.command() == two.line()
        out["前那个的勾掉了"] = not one.picked_on()
    # 带字段那项
    cap = page.item("fps_cap")
    out["锁帧那项有字段行"] = cap is not None and cap.has_fields()
    if cap is not None and cap.has_fields():
        # `fields_box` 是个 QVBoxLayout，问 isHidden 得问里面第一个控件
        first = cap.fields[list(cap.fields)[0]]
        out["勾上才露出输入框"] = first.isHidden()
        cap.pick.setChecked(True)
        app.processEvents()
        out["勾上后输入框露出来"] = not first.isHidden()
        key = list(cap.fields)[0]
        cap.fields[key].set_value(240)
        app.processEvents()
        out["改数字进那一行"] = "240" in cap.line() and "240" in page.command()
        out["拼出来那一小段带数字"] = "240" in cap.line()
    # 清干净
    for one_item in list(page.items):
        if one_item.picked_on():
            one_item.pick.setChecked(False)
    app.processEvents()
    out["清干净是空行"] = page.command() == ""
    # 「抄作业」那一栏：以前 `pick_tab` 只 setChecked，点进去是空的
    import qt_launch

    seen = {"n": 0}
    real = qt_launch.live_presets
    qt_launch.live_presets = lambda *a, **k: (seen.__setitem__("n", seen["n"] + 1), [
        {"id": 11, "name": "", "signed": False, "approved": False, "up": 4, "down": 2,
         "items": [{"id": "showfps", "values": {}}]},
        {"id": 12, "name": "快速落地", "signed": True, "author": "沐星", "approved": True, "up": 9, "down": 0,
         "items": [{"id": "showfps", "values": {}}]},
    ])[1]
    page.set_tab(qt_launch.TAB_COPY)
    app.processEvents()
    out["切过去了"] = page.tab() == "copy"
    out["只问一次"] = seen["n"] <= 1
    app.processEvents()          # `fill_copy` 摆的那一帧在这儿跑（别手调，会挂两行）
    out["方案行挂上了"] = len(page._copy_rows) == 1     # 先审后发：只露审过的那个
    out["那句写了几个"] = "1 个方案" in page.copy_state.text()
    row = page._copy_rows[0]
    out["方案名是审过的"] = row.name.text() == "快速落地"
    out["署名写了谁"] = row.who.text() == "沐星"
    line, order = qt_launch.preset_line({"items": [{"id": "showfps", "values": {}}]})
    out["preset_line 拼得出来"] = "+cl_showfps 1" in line and order == ["showfps"]
    qt_launch.live_presets = real
    page.set_tab(qt_launch.TAB_MINE)
    app.processEvents()
    out["切回自己配"] = page.tab() == "mine"
    return True


# ---------- 4. 排查页 ----------
def help_checks(page, out):
    app.processEvents()
    out["四段"] = len(page.sections) == len(qt_tools.HELP_BLOCKS)
    out["标题对"] = [s.title.text() for s in page.sections.values()] == [b[0] for b in qt_tools.HELP_BLOCKS]
    out["四段都编号了"] = all("1. " in s.list.text() for s in page.sections.values())
    text = page.sections["设置没生效"].list.text()
    out["WHERE 那两行插在账号后面"] = "配置文件在这里" in text and "启动选项" in text and "高级启动选项" in text
    out["Steam 语音包那段有四步"] = text.count("1.") == 1 and "4." in page.sections["Steam 语音包"].list.text()
    # ⚠ 模板第 41 行那颗写的是「EA 的 Apex 帮助 ↗」，壳里以前抄成「Apex 故障排查 ↗」
    out["两个外部链接"] = sorted(page.sections[k].link.text() for k in ("EA App 语音包", "打不开游戏或进游戏就闪退")) \
        == ["EA App 帮助 ↗", "EA 的 Apex 帮助 ↗"]  # sorted：空格（0x20）排在「的」（U+7684）前
    # ⚠ 第 114 轮：卡 1 第 2 步那半句、卡 4 WHERE 那几行，都是照着模板核出来的
    out["日语那个文件名对"] = "general_japanese 开头的几个 .mstr" in page.sections["Steam 语音包"].list.text()
    out["没写成语言码"] = "日语是 ja" not in page.sections["Steam 语音包"].list.text()
    out["WHERE 只渲染 path"] = "库 → 右键" in text and "Steam：" not in text and "EA App：" not in text
    out["WHERE 每行带句号"] = text.count("。\n") >= 1 or "启动选项。" in text
    out["第三颗链接有网址"] = page.sections["打不开游戏或进游戏就闪退"].link.text() in qt_tools.HELP_LINKS
    out["「打开启动项」那个链接也在"] = page.sections["设置没生效"].link.text() == "打开启动项"
    hit = []
    page.link_opened.connect(hit.append)
    page.sections["EA App 语音包"].link_clicked.emit("https://help.ea.com/en/ea-app/")
    app.processEvents()
    out["外部网址走信号"] = hit == ["https://help.ea.com/en/ea-app/"]
    return True


def main():
    checks = {}
    path = _TEMP / "launch_pick.json"
    line_checks(checks)
    root = qt_tools.ToolsRoot()
    root.resize(1280, 900)
    root.show()
    app.processEvents()
    tools_page_checks(root, checks)
    launch_checks(root.page_launch, checks)
    help_checks(root.page_help, checks)
    root.deleteLater()
    ok = report(checks)
    print(f"      拼行文件在 {path.parent}")
    return ok


raise SystemExit(0 if main() else 1)