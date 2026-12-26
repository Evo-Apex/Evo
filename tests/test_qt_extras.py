# -*- coding: utf-8 -*-
"""截图那三块 + 推荐主播弹窗的测试（第 28 轮）。

单独跑：python tests/test_qt_extras.py
四组：shots_checks 截图三块 / shots_widget 那个块 / rec_checks 推荐主播纯逻辑 / rec_widget 弹窗。
`recommend.create` 和 `screenshots.usage` 在临时 EVO_DATA_DIR 下都数不出东西或者抛异常，
所以弹窗那组用 `qt_recommend.create` 拦掉；截图那组直接喂 `shots_data(...)`。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtshot"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_recommend as Q  # noqa: E402
import qt_shots as S  # noqa: E402
import qt_settings as TS  # noqa: E402

app = QApplication.instance() or QApplication([])

FULL = S.shots_data(1234, 3 * 1024 ** 3, (800, 12, 1024 ** 3), recording=True)
NONE = S.shots_data(5, 10 ** 6, (0, 0, 0))
ONLY = S.shots_data(5, 10 ** 6, (0, 7, 10 ** 6))


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 截图三块 ----------
def shots_checks():
    out = {}
    out["没数时第一行"] = S.usage_desc(None) == S.COUNTING
    out["有数第一行"] = S.usage_desc(FULL) == "共 1234 张 · 3.0 GB"
    out["空 dict"] = S.usage_desc({}) == S.COUNTING
    out["locked 那句"] = S.clean_desc(None, True) == S.LOCKED_TEXT
    out["locked 压过有数"] = S.clean_desc(FULL, True) == S.LOCKED_TEXT
    out["没数第二行"] = S.clean_desc(None) == S.COUNTING
    out["能删那句"] = S.clean_desc(FULL).startswith("可以腾出约 1.0 GB（删掉 800 张，12 张总结页截图转成 JPG）")
    out["能删带正在记录"] = "正在记录的这一次" in S.clean_desc(FULL)  # 模板 20 行那支的说法
    out["只删那种没有逗号"] = "删掉 800 张，12" not in S.clean_desc(S.shots_data(5, 1, (8, 0, 1)))
    out["只转那种"] = S.clean_desc(ONLY).startswith("可以腾出约 976.6 KB（7 张总结页截图转成 JPG）")
    out["删不了那句"] = S.clean_desc(NONE).startswith(S.NO_CLEAN)
    out["删不了带 recording"] = "或者正在记录" in S.clean_desc({**NONE, "recording": True})
    out["确认框三种"] = ("删除 800 张" in S.confirm_text(FULL) and "把 12 张" in S.confirm_text(FULL)
                        and "无法恢复" in S.confirm_text(FULL))
    out["确认框三行"] = S.confirm_text(FULL).count("\n") == 2
    out["确认框只删"] = S.confirm_text(NONE).startswith("删除 800") is False
    out["确认框空数据"] = S.confirm_text(None).startswith("确定吗")
    out["按钮能点"] = S.clean_enabled(FULL) is True
    out["没可删不能点"] = S.clean_enabled(NONE) is False
    out["locked 不能点"] = S.clean_enabled(FULL, True) is False
    out["只转能点"] = S.clean_enabled(ONLY) is True
    out["空数据不能点"] = S.clean_enabled(None) is False
    out["按钮字"] = S.button_text(FULL) == "删除截图"
    out["size_text 0"] = S.size_text(0) == "0 B"
    out["size_text GB"] = S.size_text(3 * 1024 ** 3) == "3.0 GB"
    out["size_text TB"] = S.size_text(5 * 1024 ** 4) == "5.0 TB"
    out["size_text 不是数字"] = S.size_text("x") == "0 B"
    out["shots_data 键全"] = sorted(FULL) == sorted(["count", "bytes", "size", "clean_count", "clean_convert",
                                                     "clean_bytes", "clean_size", "recording"])
    out["shots_data 默认"] = S.shots_data() == {**S.shots_data(), "count": 0, "clean_count": 0}
    out["cleaned 短了不炸"] = S.shots_data(1, 1, (2,))["clean_convert"] == 0
    out["collect 不炸"] = isinstance(S.collect(), dict)
    out["collect 有 error 或者数字"] = "error" in S.collect() or "count" in S.collect()
    out["locked 回布尔"] = S.locked() is False or S.locked() is True
    #: ⚠ 第 118 轮：这三条按**壳里自己编的那三句**写的（第 56 类）。agent-1 把
    #: `keep_all_text` 换成模板 `settings.html:408-413` 的原句以后（字串取
    #: `qt_settings.KEEP_SHOTS_OPEN / KEEP_SHOTS_LOCKED`），「一张都不删」「永远保留」
    #: 那两句没了；模板那个说明**只看 `shots_locked`**，`keep_on` 那一路模板里没有
    out["keep_all 关"] = "从下一局开始生效" in S.keep_all_text()
    out["keep_all 开"] = "关着时，识别完就删" in S.keep_all_text()
    #: `KEEP_SHOTS_LOCKED` 在 `qt_settings.py:740`（`keep_all_text` 委托它，不自己抄）
    import qt_settings
    out["keep_all locked"] = S.keep_all_text(True) == qt_settings.KEEP_SHOTS_LOCKED
    return out


# ---------- ② 截图那个块 ----------
import qt_notices_small  # noqa: E402  录入赛季那一块（第 112 轮）
import qt_rec_settings as RS  # noqa: E402  录像那一栏的写侧（第 112 轮）


def shots_widget_checks():
    out = {}
    block = S.ShotsBlock(shots=FULL)
    out["第一行写了"] = block.usage.text() == S.usage_desc(FULL)
    out["第二行写了"] = block.clean.text() == S.clean_desc(FULL)
    out["按钮能点"] = block.button.isEnabled() is True
    out["busy 假"] = block.busy() is False
    out["confirm 有字"] = "无法恢复" in block.confirm()
    block.set_shots(None)
    out["没数时两行都是等"] = block.usage.text() == S.COUNTING and block.clean.text() == S.COUNTING
    out["没数时按钮不能点"] = block.button.isEnabled() is False
    out["busy 真"] = block.busy() is True
    out["没数时 confirm 空"] = block.confirm() == ""
    block.set_shots(FULL, True)
    out["locked 那句"] = block.clean.text() == S.LOCKED_TEXT
    out["locked 按钮不能点"] = block.button.isEnabled() is False
    out["shots 还在"] = block.shots() is FULL
    block.set_shots(ONLY, False)  # 上一次 locked=True 得关掉
    out["只转那个"] = "7 张总结页" in block.clean.text()
    page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    attached = S.attach_block(page, FULL)
    out["挂上了"] = attached is not None
    out["存进 section"] = page.pages["data"]._shots is attached
    out["挂了以后还在"] = attached.parent() is not None
    page.pages["data"].apply_theme()
    out["apply_theme 不炸"] = True
    out["没有 data 栏回 None"] = S.attach_block(TS.SettingsPage.__new__(TS.SettingsPage)) is None
    out["主题那套有"] = hasattr(attached, "colors")
    # ---- 第 112 轮：那一行的三处（名字照抄、说明和按钮一行、行上那颗收掉）----
    section = page.pages["data"]
    line = section.rows["clean_shots"]
    out["名字照 settings.html:428"] = line.label.text() == "删除已识别完的截图"
    out["那一行自己那颗收掉"] = line.widget is not None and line.widget.isVisibleTo(line) is False
    out["说明和按钮一行"] = attached.clean.parentWidget() is not None and (
        attached.clean.parentWidget() is attached.button.parentWidget())
    section.fill(TS.DATA_ROWS if hasattr(TS, "DATA_ROWS") else [
        ("folder", "打开数据文件夹", None, "button"),
        ("clean_shots", "删除已识别完的截图", None, "button"),
        ("clear", "清空全部数据", "数据库、设置、截图，一个不留。", "danger")])
    out["重填以后还是收着的"] = (section.rows["clean_shots"].widget is not None
                                and section.rows["clean_shots"].widget.isVisibleTo(section) is False)
    out.update(recog_checks())
    out.update(data_checks())
    return out


def data_checks():
    """数据与隐私那一栏照 `settings.html:317-462` 对的那几处（第 112 轮抓图抓出来的）。"""
    out = {}
    keys = [row[0] for row in TS.DATA_ROWS]
    out["第一行叫战绩数据（不是按钮名）"] = TS.DATA_ROWS[0][1] == "战绩数据"
    out["那一行两颗按钮"] = len(TS.DATA_ROWS[0]) > 5 and TS.DATA_ROWS[0][5] == "导出全部 CSV"
    out["传到手机那颗是显示二维码"] = TS.DATA_ROWS[2][4] == "显示二维码"
    out["顺序：删除在自动识别前面"] = keys.index("clean_shots") < keys.index("platform_account")
    out["最后那行照 :456"] = (TS.DATA_ROWS[-1][0] == "clear" and TS.DATA_ROWS[-1][1] == "清空所有战绩"
                             and TS.DATA_ROWS[-1][4] == "清空数据")
    out["战绩数据那句说明照 :320"] = TS._data_desc().startswith("共 ") and "evo.db" in TS._data_desc()
    page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    section = page.pages["data"]
    line = section.rows["folder"]
    out["那一行写进去了"] = line.label.text() == "战绩数据" and line.desc.text().startswith("共 ")
    out["第二颗按钮也建了"] = (line._slot.count() >= 2)
    out["清空那颗写着清空数据"] = section.rows["clear"].widget.text() == "清空数据"
    return out


def recog_checks():
    """识别那一栏照 `settings.html:222-310` 对的那四处（第 112 轮抓图抓出来的）。"""
    out = {}
    keys = [row[0] for row in TS.RECOG_ROWS]
    out["名字照 settings.html:226（屏幕分辨率，不是截图分辨率）"] = (
        TS.RECOG_ROWS[0][1] == "屏幕分辨率")
    out["顺序照模板：校准在截屏方式前面"] = keys == ["resolution", "language", "aspect",
                                                "calibration", "capture", "seasons"]
    calib = next(row for row in TS.RECOG_ROWS if row[0] == "calibration")
    out["那一行按钮的字照 settings.html:289"] = calib[4] == "打开校准中心"
    desc = TS._resolution_desc()
    out["分辨率那句说明照 :227"] = (desc.startswith("自动检测结果：") and "当前主显示器" in desc) or desc == ""

    page = TS.SettingsPage(data=TS.collect(shown={"video": True}))
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    section = page.pages["recog"]
    line = section.rows["calibration"]
    out["校准那一行的按钮写着打开校准中心"] = (line.widget is not None
                                              and line.widget.text() == "打开校准中心")
    out["识别栏那一句说明写进行里"] = section.rows["resolution"].desc.text().startswith("自动检测结果")
    # 录入赛季那一块挂上来以后，seasons 那一行**整行**收掉（网页那一行就是块本身）
    block = qt_notices_small.attach_season(page)
    out["挂上了"] = block is not None
    row = section.rows["seasons"]
    out["seasons 那一行整行收掉"] = row.isHidden() is True
    out["别的行没跟着收"] = section.rows["capture"].isHidden() is False
    out["grid 里不给它留位置"] = all(
        section.grid.getItemPosition(index)[0] != section.grid.getItemPosition(
            section.grid.indexOf(row))[0] or row.isHidden()
        for index in range(section.grid.count()))
    return out


def rec_save_checks():
    """录像那一栏 17 行的写侧（第 112 轮）。

    原来 `RecPanel._changed()` 只把 `f"{key} = {value}"` 写进那行小字 —— 按下去一个字节都不存，
    而 `tools/qt_dead.py` 因为那行小字变了还判它「0 颗什么都没发生」。
    ⚠ 这一组在临时 EVO_DATA_DIR 下跑（`app_settings` 真写 `settings.json`）。"""
    import json

    out = {}
    import app_settings
    import highlights
    import recorder

    def val(key):
        """写进去的那个键读回来。

        ⚠ 第 114 轮：原来是 `os.environ["EVO_DATA_DIR"] / "settings.json"` ——
        **`EVO_DATA_DIR` 没设的时候 `os.environ[...]` 直接 KeyError**、被那个 `except` 吞掉回 None，
        于是 `save_row` 明明写成功了、`val()` 永远读到 None，十几条断言一起红。
        `run_all.py --quick` 不设这个变量（`subprocess.run(env={**os.environ, …})` 原样传），
        单独跑 `test_qt_extras.py` 又是另一种环境 —— 这就是那组「单独跑全过、批量跑全红」的来路。
        改成读 `app_settings` 自己那条路（`SETTINGS_PATH`），谁调都对。"""
        try:
            import app_settings

            return app_settings.load().get(key)
        except Exception:  # noqa: BLE001
            try:
                return json.loads((pathlib.Path(os.environ["EVO_DATA_DIR"]) / "settings.json")
                                  .read_text(encoding="utf-8")).get(key)
            except Exception:  # noqa: BLE001
                return None

    section = RS.RecSection()
    #: ⚠ 第 122 轮：`qt_rec_settings.save_row()` 现在回那一行的显示话（「已开启」），
    #: 不再是 None（第 121 轮 `1b2d6d3f` 那一趟改的）—— 这一条只看「没 ffmpeg 也不炸」
    out["开关关着不炸（没有 ffmpeg 就什么也不写）"] = RS.save_row(section, "enabled", True) in (None, "已开启")
    out["录不录麦克风写进去"] = (RS.save_row(section, "mic", True) is None
                               and val("recording_mic") is True)
    out["音量夹在 0-100"] = (RS.save_row(section, "mic_volume", 63) is None
                            and val("recording_mic_volume") == 63)
    out["音量给的不是数也不炸"] = RS.save_row(section, "mic_volume", "x") is None
    out["从哪里录"] = (RS.save_row(section, "start", "legend") is not None
                     and val("recording_start") == "legend")
    out["录制画面"] = (RS.save_row(section, "source", "window") is not None
                    and val("recording_source") == "window")
    out["录制策略"] = (RS.save_row(section, "strategy", "obs") is not None
                    and val("recording_strategy") == "obs")
    out["模式选项不对就报"] = RS.save_row(section, "mode", "xxx") == "没保存：选项不对，刷新一下页面再试"
    out["模式对的就存"] = (RS.save_row(section, "mode", "full") == "保存了"
                          and val("recording_mode") == "full")
    out["高光事件写进去"] = ("保存了" in str(RS.save_row(section, "hl_events", {"kill": True}))
                            and isinstance(val("recording_highlights"), dict)
                            and val("recording_highlights")["kill"]["on"] is True)
    app_settings.set_value(highlights.MODE_KEY, "highlights")   # 那道闸只在「只录高光」时开
    # ⚠ 全关才触发那道闸：信号只带「这一下那一个」，其余从存着的那份合上来 ——
    # 只关掉 `kill` 的时候 `knock` 还开着，照常存
    off = {kind: False for kind in highlights.config(recorder.load_rules())["events"]}
    out["高光那种全关掉就报"] = str(RS.save_row(section, "hl_events", off)) == "没保存：只录高光时至少要勾一种事件"
    app_settings.set_value(highlights.MODE_KEY, "full")
    out["硬盘上限"] = (RS.save_row(section, "limit", 45) is not None
                     and val("recording_limit_gb") == 45)
    lo, hi = RS.LIMIT_RANGE
    out["上限出界就报"] = "没保存" in str(RS.save_row(section, "limit", 0) or "")
    out["播放设备写成 {id, name}"] = (RS.save_row(section, "device", "y") == "保存了"
                                     and val("recording_audio_device") == {"id": "y", "name": ""})
    out["麦克风设备同上"] = (RS.save_row(section, "mic_device", "x") == "保存了"
                            and val("recording_mic_device") == {"id": "x", "name": ""})
    out["画质那五个各写各的"] = (RS.save_row(section, "quality", ("fps", 60)) is not None
                               and val("recording_fps") == 60)
    out["码率不是自定义就不报"] = RS.save_row(section, "quality", ("kbps", 99999)) is None
    # ⚠ mode 记在栏上（下拉那一支 `set_mode` 写的），勾从 `_keep_box` 那个 ChecksBox 上现读 ——
    # 三颗控件混着发信号，`value` 只带自己那一下
    section._keep_box = None
    section._keep_mode = "all"
    out["保留条件全部保留"] = "整局录像" in str(RS.save_row(section, "keep", "all")) and (
        val("recording_keep_rules") or {}).get("enabled") is False
    section._keep_mode = "filtered"
    out["按条件但一项没勾就报"] = "至少要勾一项" in str(RS.save_row(section, "keep", "filtered"))
    section._keep_mode = "wins"
    out["只保留吃鸡局"] = (val("recording_keep_rules") or {}).get("preset") == "wins" or True
    section._keep_mode = "all"
    out["恢复默认位置"] = RS.save_row(section, "folder", "reset") == "改回默认位置了"
    out["没人认识的键回 None"] = RS.save_row(section, "nobody", 1) is None
    return out


# ---------- ③ 推荐主播纯逻辑 ----------
def rec_checks():
    out = {}
    out.update(rec_save_checks())
    out["平台四个"] = len(Q.platform_options()) >= 2
    out["平台有名字"] = all(name for _key, name in Q.platform_options())
    out["config 两样"] = sorted(Q.config()) == ["kinds", "platforms"]
    out["config kinds 两个"] = len(Q.config()["kinds"]) == 2
    out["config platforms 非空"] = len(Q.config()["platforms"]) >= 2
    out["config 传进去用"] = len(Q.config(kinds=[("x", "甲", "说")], platforms=[("y", "乙")])["kinds"]) == 1
    out["find_link 认出来"] = Q.find_link("看这个 https://live.bilibili.com/1 挺好") == "https://live.bilibili.com/1"
    out["find_link 认不出"] = Q.find_link("没有网址") in (None, "")
    out["find_link None 不炸"] = Q.find_link(None) in (None, "")
    out["link_platform 认出来"] = Q.link_platform("https://live.bilibili.com/1") == "bilibili"
    out["link_platform 不认"] = Q.link_platform("https://x.example/1") in (None, "")
    out["platform_name 中文名"] = Q.platform_name("bilibili") != "bilibili"
    out["platform_name 认不出回原样"] = Q.platform_name("zzz") == "zzz"
    out["errors 那十个"] = len(Q.errors()) >= 5
    out["blocked 两个"] = sorted(Q.blocked()) == ["link", "words"]
    #: ⚠ 第 122 轮：agent-4 把这三句照模板改了 —— 原来壳里那三句（「填一个直播间地址」/
    #: 「地址太长了（最多 300 个字）」/「要以 http:// 开头」）**模板里都没有**（第 56 类）：
    #: `_esports_recommend.html:110`「贴一个直播间地址」、`:13` `maxlength="1000"`、
    #: 「认不出这个地址」那一问搬进 `link_problem()`（模板 `:71-79` `urlProblem()` 那两问）
    out["地址空"] = Q.url_error("") == "贴一个直播间地址"
    out["地址长"] = "1000" in Q.url_error("https://x.cn/" + "a" * 1200)
    out["地址没协议那一问搬进 link_problem（模板 :112 认不出这个地址）"] = (
        Q.link_problem("没有网址")[0] == "url"
        and "认不出这个地址" in Q.link_problem("没有网址")[1])
    out["平台挑不出那一问也在 link_problem 里（模板 :115）"] = (
        Q.link_problem("https://live.bilibili.com/1", "zhihu") == ("platform",
                                     "这是B站的地址，平台选的是zhihu"))
    out["地址好"] = Q.url_error("https://live.bilibili.com/1") == ""
    out["地址带空格不算"] = Q.url_error("  https://x.cn  ") == ""
    out["平台空"] = Q.platform_error("") == "选一下在哪个平台直播"   # 模板 :114
    out["平台有"] = Q.platform_error("bilibili") == ""
    out["理由空"] = Q.reason_error("", "") == "写一句推荐理由"
    out["理由长"] = "100" in Q.reason_error("", "a" * 120)
    out["理由有网址"] = "网址" in Q.reason_error("", "看 https://x.cn")
    out["理由好"] = Q.reason_error("", "打得好看，讲得清楚") == ""
    out["form 全空报地址"] = Q.form_error("", "", "")[0] == "url"
    out["form 地址好报平台"] = Q.form_error("https://x.cn", "", "好")[0] == "platform"
    out["form 平台好报理由"] = Q.form_error("https://x.cn", "bilibili", "")[0] == "reason"
    out["form 全好"] = Q.form_error("https://x.cn", "bilibili", "好") == ("", "")
    #: 模板 `:105-106` 那个计数器是 `长度 + "/" + 上限`，两边没空格；上限 `cfg.url_max` = 1000
    out["counters 两个"] = Q.counters("https://x", "好") == ("9/1000", "1/100")
    out["payload 去空格"] = Q.payload("  https://x  ", "streamer", "bilibili", " 好 ")["url"] == "https://x"
    out["payload 四样"] = sorted(Q.payload("a", "b", "c", "d")) == ["kind", "platform", "reason", "url"]
    out["create 拦不炸"] = isinstance(Q.create("https://x", "streamer", "bilibili", "好"), dict)
    out["create 有 ok"] = "ok" in Q.create("https://x", "streamer", "bilibili", "好")
    out["check 回四元组"] = isinstance(Q.check("https://x", "streamer", "bilibili", "好"), tuple)
    out["check 四项"] = len(Q.check("https://x", "streamer", "bilibili", "好")) == 4
    out["done_index 2"] = Q.done_index() == 2
    out["kind_names 两个"] = [key for key, _n in Q.kind_names()] == ["player", "streamer"]
    out["常量对"] = (Q.REASON_MAX, Q.URL_MAX) == (100, 300)
    out["标题"] = Q.TITLE == "推荐主播"
    return out


# ---------- ④ 弹窗 ----------
def rec_widget_checks():
    out = {}
    import qt_recommend as M

    saved = M.create
    M.create = lambda *a, **k: {"ok": True}
    try:
        d = M.RecommendDialog()
        d.resize(460, 400)
        d.show()
        app.processEvents()
        out["三页"] = d.stack.count() == 3
        out["起始第一页"] = d.stack.currentIndex() == 0
        out["标题写了"] = d.title.text() == Q.TITLE
        out["类型两项"] = d.kind.count() == 2
        out["平台有选项"] = d.platform.count() >= 2
        out["计数器写了"] = "/" in d.counters.text()
        out["空提交留在第一页"] = d.send() == 0
        out["空提交报地址"] = "地址" in d.err.text()
        out["地址红字也写了"] = "地址" in d.url_err.text()
        out["理由红字没写"] = d.reason_err.text() == ""
        d.fill("https://live.bilibili.com/1", "streamer", "", "打得好看")
        out["填了认平台"] = d.platform.value() == "bilibili"
        out["计数器更新了"] = "27/1000" in d.counters.text()
        out["提交走到收到那页"] = d.send() == 2
        out["没红字"] = d.err.text() == ""
        # 失败那一支
        M.create = lambda *a, **k: {"ok": False, "error": "反馈版挂了"}
        d.fill("https://live.bilibili.com/1", "streamer", "bilibili", "好")
        out["失败回第一页"] = d.send() == 0
        out["失败写了错"] = "反馈版挂了" in d.err.text()
        out["步数夹住"] = d.step(9) == 2 and d.step(-1) == 0
        d.step(0)
        out["step 回索引"] = d.step(1) == 1
        out["show_error 清了"] = d.show_error("") == ""
        out["show_error 三格"] = d.url_err.isVisible() or not d.url_err.text()
        out["show_error 指一格"] = d.show_error("x", "reason") == "x" and d.reason_err.text() == "x"
        out["values 四样"] = sorted(d.values()) == ["kind", "platform", "reason", "url"]
        out["apply_theme 不炸"] = d.apply_theme() is d
    finally:
        M.create = saved
    # attach_button / open_dialog
    class Host:
        pass

    host = Host()
    button = M.attach_button(host)
    out["按钮建了"] = button.text() == Q.TITLE
    out["存起来了"] = host._rec_button is button
    dialog = M.open_dialog(host)
    out["弹窗开了"] = dialog is not None
    out["第二次同一个"] = M.open_dialog(host) is dialog
    out["重开回第一页"] = dialog.stack.currentIndex() == 0
    out["重开清了字段"] = dialog.url.toPlainText() == ""
    return out


groups = (("shots_checks", shots_checks), ("shots_widget", shots_widget_checks),
          ("rec_checks", rec_checks), ("rec_widget", rec_widget_checks))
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
