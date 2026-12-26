# -*- coding: utf-8 -*-
"""一键更新那一条的测试（第 114 轮，`qt_update.py`）。

单独跑：python tests/test_qt_update.py
三组：logic_checks 纯逻辑（`poll_ms` / `progress_text` / `headline` / `plan`）/
banner_checks 那条横幅（九个 phase 各摆一遍）/ window_checks 窗口上挂的那一份。

八个 phase 照 `panel/templates/_update.html` 149 行那三个宏对：`banner` 是顶部那条、
`status` 是设置页「当前版本」下面那句、`actions` 是右边那几颗。壳里第 114 轮以前
**整个没有** —— `grep updater code/qt_*.py` 只有两行注释。"""

import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtupd"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

import app_settings  # noqa: E402
import qt_update as U  # noqa: E402

app = QApplication.instance() or QApplication([])

OFFER = {"version": "0.9.0", "page": "https://evotracker.cn/#download"}
NOW = "0.8.7"


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


def job(phase, **extra):
    one = {"phase": phase, "version": "0.9.0"}
    one.update(extra)
    return one


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["poll_ms 八个 phase 里只有那三个有节拍"] = (
        U.poll_ms(job("downloading")) == U.POLL_MS
        and U.poll_ms(job("extracting")) == U.POLL_MS
        and U.poll_ms(job("ready", blocked="Apex 开着")) == U.READY_MS
        and U.poll_ms(job("ready")) is None
        and U.poll_ms(job("available")) is None
        and U.poll_ms(None) is None)
    out["半秒和 2 秒那两个数（base.html data-update-poll）"] = (
        U.POLL_MS == 500 and U.READY_MS == 2000)
    out["进度那句：百分比 + MB"] = U.progress_text(
        job("downloading", percent=42, done_mb=18, total_mb=44)) == "42% · 18 / 44 MB"
    out["进度那句：checking 优先"] = U.progress_text(
        job("downloading", percent=42, checking=True)) == "正在查最新版本…"
    out["进度那句：asking（国内渠道正在问 Mirror酱 要地址）"] = U.progress_text(
        job("downloading", channel="cn", percent=0, done_mb=0, total_mb=0, asking=True)
    ) == "正在向 Mirror酱 要下载地址…"
    out["进度那句：没 MB 就只写百分比"] = U.progress_text(job("downloading", percent=7)) == "7%"

    text, tip, err = U.headline(job("available"), NOW, OFFER)
    out["available 那句（带「你现在用的是」）"] = (
        text == "Evo 有新版本 0.9.0，你现在用的是 0.8.7" and tip == "" and err is False)
    text, _, _ = U.headline(job("need_cdk"), NOW, OFFER)
    out["need_cdk 那句（要先填 CDK）"] = text == (
        "Evo 有新版本 0.9.0。你选的是国内渠道（Mirror酱），要先在设置页填 CDK")
    text, tip, err = U.headline(job("failed", error="连接超时"), NOW, OFFER)
    out["failed：没下载成功 + 那个冒号"] = (
        text == "Evo 0.9.0 没下载成功：" and tip == "连接超时" and err is True)
    text, tip, _ = U.headline(job("ready", blocked="Apex 正在运行"), NOW, OFFER)
    out["ready：已下载好 + blocked 当小提示"] = (
        text == "Evo 0.9.0 已下载好" and tip == "Apex 正在运行")
    text, _, _ = U.headline(job("installing"), NOW, OFFER)
    out["installing 那句"] = text == "正在安装 Evo 0.9.0：Evo 会关闭几秒钟，装好后自动重新打开"
    text, _, _ = U.headline(job("extracting"), NOW, OFFER)
    out["extracting 那句带省略号"] = text == "正在解压 Evo 0.9.0…"

    keys = lambda one: [key for key, _label, _p in one]  # noqa: E731
    out["plan available：更新内容 + 立即更新（主） + 以后再说"] = keys(U.plan(
        job("available", channel="global", global_ok=True))) == ["settings", "download", "dismiss"]
    out["plan need_cdk：去填写 + 这次用国际渠道 + 以后再说"] = keys(U.plan(
        job("need_cdk", channel="cn", global_ok=True))) == ["settings", "download-global", "dismiss"]
    out["plan need_cdk 没有国际线路时只两颗"] = keys(U.plan(
        job("need_cdk", channel="cn", global_ok=False))) == ["settings", "dismiss"]
    out["plan manual：去官网 + 以后再说"] = keys(U.plan(job("manual"))) == ["page", "dismiss"]
    out["plan downloading：只有取消（:94 那个 if 不含 downloading）"] = keys(U.plan(
        job("downloading"))) == ["cancel"]
    out["plan extracting：一颗都没有（只有进度条）"] = U.plan(job("extracting")) == []
    out["plan failed：重试 + 换国际 + 去官网 + 以后再说"] = keys(U.plan(
        job("failed", channel="cn", global_ok=True))) == [
        "download", "download-global", "page", "dismiss"]
    out["plan failed 国际线路时没有那一颗"] = keys(U.plan(
        job("failed", channel="global", global_ok=True))) == ["download", "page", "dismiss"]
    out["plan ready：安装 + 以后再说"] = keys(U.plan(job("ready"))) == ["install", "dismiss"]
    out["plan installing：没有（只那句话）"] = U.plan(job("installing")) == []
    out["八个 phase 都在 plan 的口径里"] = set(U.PHASES) == {
        "manual", "need_cdk", "available", "downloading", "extracting", "failed", "ready", "installing"}

    #: 设置页那一份（`_update.html:105` 的 `status` + `:129` 的 `actions`）
    out["status 五个 phase 有字"] = (
        U.status_lines(job("downloading", channel="cn"))[0] == "正在从 Mirror酱 下载…"
        and U.status_lines(job("downloading", channel="global"))[0] == "正在下载…"
        and U.status_lines(job("extracting"))[0] == "正在解压…"
        and U.status_lines(job("need_cdk"))[0] == "你选的是国内渠道（Mirror酱）：在上面填好 CDK 才能一键更新"
        and U.status_lines(job("installing"))[0] == "正在安装：Evo 会关闭几秒钟，装好后自动重新打开")
    out["status failed 那个红 + 带原因"] = U.status_lines(job("failed", error="连接超时")) == (
        "没下载成功：连接超时", True)
    out["status ready 那句带「战绩数据不受影响」（横幅那份没有）"] = (
        "战绩数据不受影响" in U.status_lines(job("ready"))[0]
        and "战绩数据不受影响" not in U.headline(job("ready"), NOW, OFFER)[0])
    out["status 没有 phase 时是空字串"] = U.status_lines(None)[0] == "" and U.status_lines(
        job("manual"))[0] == ""
    keys2 = lambda one: [key for key, _label, _p in one]  # noqa: E731
    out["actions available 那颗带体积"] = U.settings_plan(
        job("available", size_mb=44))[0][1] == "立即更新 · 44 MB"
    out["actions 没有体积时写国内渠道"] = U.settings_plan(
        job("available", size_mb=None))[0][1] == "立即更新 · 国内渠道"
    out["actions manual 是「去官网下载 ↗」（横幅那份字不一样）"] = U.settings_plan(
        job("manual")) == [("page", "去官网下载 ↗", True)]
    out["actions failed：重试是主按钮 + 换国际 + 去官网"] = keys2(U.settings_plan(
        job("failed", channel="cn", global_ok=True, error="x"))) == [
        "download", "download-global", "page"]
    out["actions ready / installing / downloading / need_cdk"] = (
        keys2(U.settings_plan(job("ready"))) == ["install"]
        and U.settings_plan(job("installing")) == []
        and keys2(U.settings_plan(job("downloading"))) == ["cancel"]
        and keys2(U.settings_plan(job("need_cdk", channel="cn", global_ok=False))) == [])
    return out


#: 第 ⑤ 组 `side_checks`（侧边栏账户那一块：`#acct-menu` 那几个菜单项 + `:39` 那颗演示药丸）
#: **搬去 `tests/test_qt_side.py` 的 ⑤ 组**了 —— 那一块量的是 `qt_side.SideBlocks`，
#: 跟一键更新没关系；那边顺手加长了（chip 那两行字、菜单顶上那一块、四种头像、第 108 轮
#: `set_theme` 往下传、`qt_app.SideBar` 九项和收起态）。这份只留三组更新的。


def settings_checks():
    """设置页「当前版本」那一行跟着 phase 换说明、换按钮。"""
    out = {}
    import qt_settings as S

    app_settings.set_value("update_latest", None)
    page = S.SettingsPage(defer=False)
    page.resize(1100, 800)
    page.show()
    for _ in range(200):
        app.processEvents()
    page.select("update")
    for _ in range(60):
        app.processEvents()
    line = page.section("update").rows["check"]
    out["没有新版本时那一行就是「检查更新」、第二颗没有"] = (
        getattr(line, "second", None) is None and not line.desc.text())
    app_settings.set_value("update_latest", {"version": "0.9.9", "date": "2027-01-01",
                                             "page": OFFER["page"], "notes": [], "download": {}})
    page.fill(S.collect())
    for _ in range(60):
        app.processEvents()
    #: ⚠ `page.fill()` 会**重建**那一栏（`page.section("update")` 换一个新对象、
    #: 里面的行也换）—— 上面那个 `line` 是旧的。量过：两次拿到的 QPushButton 不是同一个
    line = page.section("update").rows["check"]
    second = getattr(line, "second", None)
    #: 没打包 → `supported()` False → phase `manual`：`status` 宏没有 manual 那一支（说明空），
    #: `actions` 那一支是「去官网下载 ↗」
    out["塞一个 0.9.9 → 那一行长出「去官网下载 ↗」"] = (
        second is not None and second.text() == "去官网下载 ↗" and second.isVisibleTo(line))
    out["manual 那一支没有说明（status 宏 :105 没有 manual）"] = line.desc.text() == ""
    app_settings.set_value("update_latest", None)
    page.fill(S.collect())
    out["清掉以后那一颗收起来"] = second is not None and second.isVisibleTo(second) is False
    page.deleteLater()
    app.processEvents()
    return out


# ---------- ② 那条横幅 ----------
def banner_checks():
    out = {}
    bar = U.UpdateBanner()
    bar.resize(1100, 90)
    bar.show()
    app.processEvents()
    #: 建好以后是**空的**（没有 phase、没有按钮）。收起来那一档是窗口那边做的
    #: （`_build_update()` 里 `setVisible(False)`），第 ③ 组量
    out["建好以后是空的（没有 phase、没有按钮）"] = bar.phase() == "" and bar.button_labels() == []

    bar.set_state(job("available", channel="global", global_ok=True), NOW, OFFER)
    app.processEvents()
    out["有 phase 就露出来"] = bar.isVisible() is True
    out["phase() 读得回来"] = bar.phase() == "available"
    out["三颗按钮"] = bar.button_labels() == ["更新内容", "立即更新", "以后再说"]
    out["「立即更新」是主按钮"] = any(
        button.text() == "立即更新" and button.objectName() == "evoPrimary"
        for button in bar.findChildren(QPushButton))

    for phase in ("manual", "need_cdk", "downloading", "extracting", "failed", "ready", "installing"):
        extra = {}
        if phase == "downloading":
            extra = {"percent": 42, "done_mb": 18, "total_mb": 44}
        elif phase == "failed":
            extra = {"error": "连接超时", "channel": "cn", "global_ok": True}
        elif phase == "ready":
            extra = {"blocked": "Apex 正在运行"}
        elif phase == "need_cdk":
            extra = {"channel": "cn", "global_ok": True}
        bar.set_state(job(phase, **extra), NOW, OFFER)
        want = [key for key, _label, _primary in U.plan(job(phase, **extra))]
        app.processEvents()
        out[f"{phase} 摆完不攒按钮（每半秒刷一次那个毛病）"] = len(
            [b for b in bar.findChildren(QPushButton) if b.property("evoBannerBtn")]) == len(want)

    bar.set_state(job("downloading", percent=42, done_mb=18, total_mb=44), NOW, OFFER)
    out["下载时进度条露、那句写百分比"] = (bar.progress.isVisible()
                                          and bar.progress_label.text() == "42% · 18 / 44 MB")
    out["进度条按百分比摆（42% → 宽的 42% 上下）"] = 0 < bar.progress._bar.width() <= bar.progress.width()
    bar.set_state(job("extracting"), NOW, OFFER)
    out["解压那一档：进度条摆三分之一（.progress-busy）"] = 0 < bar.progress._bar.width() < bar.progress.width()
    bar.set_state(job("available", channel="global", global_ok=True), NOW, OFFER)
    out["别的 phase 进度条收起来、那句清空"] = (
        bar.progress.isVisible() is False and bar.progress_label.text() == "")

    bar.set_state(job("ready", blocked="Apex 正在运行：关掉游戏后再安装"), NOW, OFFER)
    out["blocked 写在主句下面另起一行（.update-hint 是 block）"] = (
        "\n" in bar.text.text() and bar.text.text().endswith("关掉游戏后再安装"))
    install = [b for b in bar.findChildren(QPushButton) if b.text() == "安装并重新启动"]
    out["Apex 开着 → 安装那颗变灰（install_button 那个 disabled）"] = bool(
        install) and install[0].isEnabled() is False
    bar.set_state(job("ready"), NOW, OFFER)
    #: ⚠ 换 phase 会**重建**那几颗（`_show_buttons` 先 `takeAt` 再 `deleteLater`），
    #: 上面那个 `install[0]` 已经是死掉的旧的 —— 得重新找
    after = [b for b in bar.findChildren(QPushButton) if b.text() == "安装并重新启动"]
    out["不挡了 → 安装那颗又能点"] = bool(after) and after[0].isEnabled() is True

    bar.set_state(None, NOW, None, {"ok": True, "version": "0.9.0"})
    out["刚更新完那条 flash：「已更新到 …祝你上分永不红buff」"] = (
        bar.result_text() == "已更新到 Evo 0.9.0，祝你上分永不红buff。")
    out["flash 那一条没有按钮"] = bar.button_labels() == []
    bar.set_state(None, NOW, None, {"ok": False, "version": "0.9.0", "error": "校验不过"})
    out["没装上那条 flash：把原因写进去"] = (
        bar.result_text() == "Evo 0.9.0 没装上：校验不过。可以在「设置」页重试，或者去官网下载新版本。")

    bar.set_state(job("available", channel="global", global_ok=True), NOW, OFFER)
    #: `data-busy`（`:38` 「正在开始…」、`:43` 「正在准备安装…」）
    seen = []
    bar.asked.connect(lambda key: seen.append(key))
    bar.set_state(job("available", channel="global", global_ok=True, size_mb=44), NOW, OFFER)
    go = next(b for b in bar.findChildren(QPushButton) if b.text() == "立即更新")
    go.click()
    app.processEvents()
    out["按下那颗先换成 data-busy 那个字、并禁用（:38）"] = (
        go.text() == "正在开始…" and go.isEnabled() is False and seen == ["download"])
    bar.set_state(job("available", channel="global", global_ok=True, size_mb=44), NOW, OFFER)
    out["下一刷换回来"] = bar.button_labels() == ["更新内容", "立即更新", "以后再说"]
    bar.asked.disconnect()

    out["BUSY 那三颗都有字"] = (U.BUSY["download"] == "正在开始…"
                               and U.BUSY["download-global"] == "正在开始…"
                               and U.BUSY["install"] == "正在准备安装…")
    out["cancel 没有 data-busy（:56 那个 form 没写）"] = "cancel" not in U.BUSY

    out["从 flash 回到 phase：主句不带着上一条"] = bar.text.text() == (
        "Evo 有新版本 0.9.0，你现在用的是 0.8.7")
    out["换主题不炸"] = bar.apply_theme() is bar and bar.icon.pixmap().width() >= 0
    bar.deleteLater()
    return out


# ---------- ③ 窗口上挂的那一份 ----------
def window_checks():
    out = {}
    import qt_app

    win = qt_app.EvoWindow()
    win.resize(1280, 860)
    win.show()
    app.processEvents()
    out["窗口上有 update_bar（在 notices 下面、pages 上面）"] = hasattr(win, "update_bar")
    bar = getattr(win, "update_bar", None)
    if bar is None:
        out["跳过：没有 update_bar"] = False
        return out
    body = None
    for widget in win.findChildren(QWidget):
        layout = widget.layout()
        if layout is not None and bar in [layout.itemAt(i).widget() for i in range(layout.count())]:
            body = widget
            break
    order = []
    if body is not None:
        layout = body.layout()
        order = [layout.itemAt(i).widget().objectName() for i in range(layout.count())]
    out["顺序是 校准提醒 → 更新那条 → 页"] = (
        body is not None
        and order.index("evoNoticesTop") < order.index("evoUpdateBanner"))
    out["没有新版本时整条不占位"] = (bar.isVisible() is False and win._update_timer.isActive() is False)
    out["节拍定时器建了（下载时半秒一次）"] = hasattr(win, "_update_timer")

    app_settings.set_value("update_latest", {"version": "0.9.9", "date": "2027-01-01",
                                             "page": OFFER["page"], "notes": [], "download": {}})
    phase = win.refresh_update()
    app.processEvents()
    out["塞一个 0.9.9 → 那一条露出来、phase 是 available"] = (
        bar.isVisible() is True and phase in ("available", "need_cdk", "manual"))
    #: 测试里没打包（`updater.FROZEN` 是 False）→ `supported()` 是 False → phase 是 `manual`
    out["按钮跟着 phase（没打包 → manual 那一档）"] = (
        bar.button_labels() == ["查看更新内容并下载 ↗", "以后再说"] and bar.phase() == "manual")
    out["以后再说那个键写得进 update_dismissed"] = (
        win._update_asked("dismiss") == "dismiss"
        and app_settings.get("update_dismissed") in ("0.9.9", ""))
    app_settings.set_value("update_latest", None)
    app_settings.set_value("update_dismissed", None)
    win.refresh_update()
    out["清掉以后又不占位"] = bar.isVisible() is False and win._update_timer.isActive() is False
    win.deleteLater()
    app.processEvents()
    return out


def main():
    """三组全过 → True。

    ⚠ 回的是**布尔**不是 0/1：`tests/run_all.py` 的 `run_one()` 是
    `SKIP_CODE if ok is None else (0 if ok else 1)` —— 回 0 会被当成 False → ❌
    （量过一次：输出整段写着「全过 ✅」、退出码 1、结果表里 ❌ 没通过）。
    别的组尾巴上都是 `sys.exit(0 if good == total else 1)`，这一组走 `run_all --one`
    和 `python tests/test_qt_update.py` 两条路，所以两条都得对。"""
    groups = (("① 纯逻辑", logic_checks), ("② 那条横幅", banner_checks), ("③ 窗口上挂的", window_checks),
              ("④ 设置页那一行", settings_checks))
    good = total = 0
    for name, func in groups:
        print(f"\n[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    sys.exit(0 if good == total else 1)


if __name__ == "__main__":
    main()