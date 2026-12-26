# -*- coding: utf-8 -*-
"""七个片的测试（第 39 轮）——真模板 82 个里搬完 75 个。

单独跑：python tests/test_qt_notices_small.py
四组：logic_checks 纯逻辑 + svg_checks SVG path 解析 + icon_checks 那 9 个图标 + block_checks 六个块。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtnotices"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_notices_small as N  # noqa: E402

app = QApplication.instance() or QApplication([])

LOG = [{"version": "0.8.7", "date": "2026-12-01",
        "groups": [{"name": "新增", "kind": "new", "items": ["启动项页"]}, {"name": "修复", "kind": "fix", "items": []}]},
       {"version": "0.8.6", "date": "2026-11-01", "groups": [{"name": "修复", "kind": "fix", "items": ["开箱流水"]}]}]
STATUS = {"current_screen_size": [2560, 1440], "pending_types": ["summary"], "pending_core_types": ["lobby", "xp"]}
BOARD = {"should_show_onboarding": 1, "lobby_ready": 1, "hud_ready": 1, "summary_ready": 1, "xp_ready": 1,
         "pack_ready": 0, "prompt_pack": 1}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑：七个片 ----------
def logic_checks():
    out = {}
    # 录入历史赛季数据
    out["mmss 五个"] = [N.mmss(x) for x in (0, 7, 65, 600, -3)] == ["0:00", "0:07", "1:05", "10:00", "0:00"]
    got = N.import_mode({"active": 1, "remaining": 305, "pending": 4, "latest_pending": 6, "minutes": 10, "demo": 1})
    out["import_mode"] = (got["active"], got["remaining"], got["minutes"], got["demo"]) == (True, 305, 10, True)
    out["import_mode 空"] = N.import_mode({}) == {"active": False, "remaining": 0, "pending": 0, "latest_pending": 0,
                                                  "minutes": 0, "demo": False}
    out["import_texts 没开"] = N.import_texts({"minutes": 10})["action"] == N.SEASON_START
    out["import_texts 没开 desc"] = "10 分钟" in N.import_texts({"minutes": 10})["desc"]
    #: 第 154 轮：`:19` desc 那个尾巴——设置页那一支有待核对就拼「（现在有 N 项待核对）」
    out["desc 尾巴 现在有"] = "（现在有 4 项待核对）" in N.import_texts({"pending": 4}, "/settings", True)["desc"]
    out["desc 尾巴 关着不拼"] = "现在有" not in N.import_texts({"pending": 4}, "/settings", False)["desc"]
    got = N.import_texts({"active": 1, "remaining": 305, "pending": 4, "minutes": 10})
    out["import_texts 开着"] = (got["live"], got["action"]) == ("正在录入 · 还剩 5:05", N.SEASON_STOP)
    out["import_texts live_sr"] = got["live_sr"] == "，10 分钟内有效"
    out["import_texts count"] = "4 项待核对" in got["count"]
    out["import_texts 演示"] = N.import_texts({"demo": 1, "minutes": 10})["start_disabled"] is True
    out["import_texts 演示开着不禁"] = N.import_texts({"demo": 1, "active": 1, "minutes": 10})["start_disabled"] is False
    out["go_review 两个"] = (N.import_texts({"pending": 4}, "/settings", True)["go_review"],
                            N.import_texts({"pending": 0}, "/settings", True)["go_review"]) == (True, False)
    out["go_review 关着"] = N.import_texts({"pending": 4}, "/settings", False)["go_review"] is False
    out["reload 变了"] = N.import_should_reload({"active": 1, "pending": 6, "latest_pending": 6}, 4, 6, False)[0]
    out["reload 没变"] = N.import_should_reload({"active": 1, "pending": 4, "latest_pending": 6}, 4, 6, False) == (False, "")
    out["reload dirty 那句"] = N.import_should_reload({"active": 1, "pending": 7, "latest_pending": 6}, 4, 6, True)[1] \
                              .startswith("当前有 7 项")
    out["reload dirty 不刷"] = N.import_should_reload({"active": 1, "pending": 4, "latest_pending": 6}, 4, 6, True) \
                              == (False, "")
    out["reload 到点"] = N.import_should_reload({"active": 0, "pending": 0}, 4, 6, False)[0] is True
    out["reload dirty 到点不刷"] = N.import_should_reload({"active": 0, "pending": 0}, 4, 6, True)[0] is False
    # 识别校准那三条提醒
    out["notices_part ranked"] = N.notices_part(STATUS, {"needs_ranked_calibration": 1,
                                                         "detected_aspect_label": "21:9"}) == ("unadapted", "21:9")
    out["notices_part onboarding"] = N.notices_part({}, BOARD)[0] == "onboarding"
    out["notices_part res"] = N.notices_part(STATUS, {"resolution_changed": 1}) == ("resolution", "2560×1440")
    out["notices_part 空"] = N.notices_part({}, {}) == ("", "")
    out["size_label"] = N.size_label([2560, 1440]) == "2560×1440"
    out["size_label 空"] = N.size_label(None) == ""
    out["aspect_label"] = N.aspect_label({"detected_aspect_label": "21:9"}) == "21:9"
    #: ⚠ 第 119 轮：标签照 `_calibration_notices.html:6` 抄成了整句「战绩总结页区域（下一局总结页）」
    #: （壳里原来只有「总结页」三个字）。`pending_areas()` 比的是 `data-cal-pending` 那个**键**，
    #: 标签只负责显示 —— 所以是这条断言跟着改，不是标签改回去
    out["pending_areas 一个"] = N.pending_areas({"pending_types": ["summary"]}) == ["战绩总结页区域（下一局总结页）"]
    out["pending_areas 空"] = N.pending_areas({}) == []
    out["pending_core 两个"] = N.pending_core({"pending_core_types": ["lobby", "xp"]}) == ["大厅", "经验值页"]
    out["steps 五步"] = [step["key"] for step in N.onboarding_steps(BOARD)] == ["lobby", "hud", "summary", "xp", "pack"]
    out["steps ready"] = [step["ready"] for step in N.onboarding_steps(BOARD)] == [True, True, True, True, False]
    out["steps 空"] = len(N.onboarding_steps({})) == 5
    out["pack_prompt"] = (N.pack_prompt({"prompt_pack": 1}), N.pack_prompt({})) == (True, False)
    # 传到手机
    got = N.phone_texts(True, "扫码导入")
    out["phone_texts"] = (got["ready"], got["status"], got["adapter_shown"]) == (True, "扫码导入", True)
    out["phone_texts 空"] = N.phone_texts() == {"ready": False, "status": "", "adapter_shown": False}
    # 更新日志
    got = N.log_versions(LOG, "0.8.7")
    out["log_versions 两段"] = [(one["version"], one["current"], len(one["groups"])) for one in got] == \
                          [("0.8.7", True, 1), ("0.8.6", False, 1)]
    out["log_empty 两个"] = (N.log_empty([]), N.log_empty([1])) == (True, False)
    # 应用到 Apex
    out["apex_diff 两行"] = N.apex_diff_lines([{"file": "videoconfig.txt", "key": "Width", "new": "2560"},
                                              "裸文本"]) == ["videoconfig.txt：Width → 2560", "裸文本"]
    out["apex_diff 空"] = N.apex_diff_lines([]) == []
    out["APEX_BACKUP_KEEP"] = N.APEX_BACKUP_KEEP == 20
    # 六维图
    got = N.radar_replace({"a": 1}, 220, "0–50 米")
    out["radar_replace"] = (got["url"], got["size"], got["range_label"], got["card"]) == \
                           ("/radar", 220, "0–50 米", {"a": 1})
    out["radar_replace 空"] = N.radar_replace(None, None, None) == {"url": "/radar", "size": 0, "range_label": "",
                                                                    "card": {}}
    return out


# ---------- ② SVG path 解析 ----------
def svg_checks():
    out = {}
    out["九个都在"] = sorted(N.EV_ICON_PATHS) == sorted(["ev-knock", "ev-assist-knock", "ev-kill", "ev-assist",
                                                        "ev-knocked", "ev-revived", "ev-dead", "ev-respawned",
                                                        "ev-champion"])
    out["兜底"] = N.ev_icon_svg("zz") == N.EV_ICON_FALLBACK
    out["兜底 命中"] = N.ev_icon_svg("ev-knock") == N.EV_ICON_PATHS["ev-knock"]
    pieces = N.svg_pieces(N.EV_ICON_PATHS["ev-kill"])
    out["kill 四块"] = len(pieces) == 4 and [one["kind"] for one in pieces] == \
                     ["path", "circle", "circle", "path"]
    out["circle 属性"] = (pieces[1]["cx"], pieces[1]["cy"], pieces[1]["r"], pieces[1]["fill"]) == \
                        (9.0, 11.5, 1.4, "currentColor")
    out["circle 无 fill"] = pieces[0]["fill"] == ""
    out["knock 两块"] = [one["kind"] for one in N.svg_pieces(N.EV_ICON_PATHS["ev-knock"])] == ["circle", "path"]
    out["assist 三块"] = len(N.svg_pieces(N.EV_ICON_PATHS["ev-assist"])) == 3
    out["空 SVG"] = N.svg_pieces("") == []
    out["dash 那个"] = N.ev_icon_dash("ev-assist-knock") == (3.0, 2.4)
    out["dash 没有"] = N.ev_icon_dash("ev-knock") is None
    out["颜色九个"] = all(N.ev_icon_color(css) for css in N.EV_ICON_PATHS)
    out["颜色 兜底"] = N.ev_icon_color("zz") == "#8a9099"
    out["颜色 覆盖"] = N.ev_icon_color("ev-kill", {"ev-kill": "#fff"}) == "#fff"
    # 手算
    got = N.svg_path("M12 2v4")
    out["M+v 两点"] = got.elementCount() == 2
    out["M 起点对"] = (round(got.elementAt(0).x, 2), round(got.elementAt(0).y, 2)) == (12.0, 2.0)
    out["v 终点对"] = (round(got.elementAt(1).x, 2), round(got.elementAt(1).y, 2)) == (12.0, 6.0)
    got = N.svg_path("M12 3l8 4.5")
    out["M+l 两点"] = got.elementCount() == 2 and round(got.elementAt(1).x, 2) == 20.0
    got = N.svg_path("M12 3L20 7.5")
    out["L 绝对"] = round(got.elementAt(1).x, 2) == 20.0 and round(got.elementAt(1).y, 2) == 7.5
    got = N.svg_path("M4 19h16")
    out["h 横绝对"] = got.boundingRect().width() == 16.0 and got.boundingRect().y() == 19.0
    got = N.svg_path("M4 19V5")
    out["V 纵绝对"] = got.boundingRect().height() == 14.0
    got = N.svg_path("M12 3c1 1 2 2 3 3")
    # QPainterPath 存的是控制点序列：起点 + 两个控制点 + 终点 = 4 个
    out["c 贝塞尔"] = got.elementCount() == 4 and round(got.elementAt(3).x, 2) == 15.0
    out["c 起点对"] = (round(got.elementAt(0).x, 2), round(got.elementAt(0).y, 2)) == (12.0, 3.0)
    out["A 退化当直线"] = N.svg_path("M0 0a0 3 0 0 1 5 5").elementCount() == 2
    out["A 重合当直线"] = N.svg_path("M5 5a3 3 0 0 1 0 0").elementCount() in (1, 2)  # 同点 lineTo Qt 可能丢
    out["空 d"] = N.svg_path("").elementCount() == 0
    out["只有 M"] = N.svg_path("M12 12").elementCount() == 1
    # 9 个图标的边界都得在 24 画布内
    bad = []
    for css in N.EV_ICON_PATHS:
        for piece in N.ev_icon_pieces(css):
            if piece["kind"] != "path":
                continue
            rect = N.svg_path(piece["d"]).boundingRect()
            if rect.width() > 26 or rect.height() > 26:
                bad.append((css, round(rect.width(), 1), round(rect.height(), 1)))
    out["九个都在 24 内"] = bad == []
    # respawned 那个 270° 大弧要真撑开
    big = N.svg_path("M19.5 12a7.5 7.5 0 1 1-2.2-5.3").boundingRect()
    out["respawned 大弧 15"] = 14.0 <= big.width() <= 16.0 and 14.0 <= big.height() <= 16.0
    # 9 个图标每一块都解得出东西
    empty = []
    for css in N.EV_ICON_PATHS:
        for piece in N.ev_icon_pieces(css):
            if piece["kind"] == "path" and N.svg_path(piece["d"]).elementCount() == 0:
                empty.append(css)
    out["每块都有元素"] = empty == []
    return out


# ---------- ③ 那 9 个图标 ----------
def icon_checks():
    out = {}
    for css in N.EV_ICON_PATHS:
        icon = N.EventIcon(css=css, size=44)
        icon.resize(44, 44)
        icon.show()
        app.processEvents()
        out[f"{css} 画了"] = icon.grab().width() == 44
        out[f"{css} 名对"] = icon.css_name() == css
    one = N.EventIcon(css="ev-knock", size=14)
    out["默认尺寸"] = one.icon_size() == 14
    out["sizeHint"] = one.sizeHint().width() == 14
    out["最小尺寸"] = one.minimumWidth() == 14
    out["认不出的画兜底"] = N.EventIcon(css="zz", size=14).grab().width() == 14
    one.set_css("ev-champion")
    out["换 css"] = one.css_name() == "ev-champion"
    out["换了 pieces"] = [piece["kind"] for piece in one._pieces] == ["path"]
    out["apply_theme 不炸"] = one.apply_theme() is one
    out["objectName"] = one.objectName() == "evoEventIcon"
    out["没 parent"] = N.EventIcon() is not None
    out["九个都建得出"] = len([N.EventIcon(css=css) for css in N.EV_ICON_PATHS]) == 9
    out["尺寸三档"] = [N.EventIcon(css="ev-kill", size=x).icon_size() for x in (10, 14, 24)] == [10, 14, 24]
    return out


# ---------- ④ 六个块 ----------
def block_checks():
    out = {}
    # 录入
    season = N.SeasonImport(mode={"active": 1, "remaining": 305, "pending": 4, "minutes": 10}, next_page="/seasons",
                            on_settings=True)
    season.resize(640, 170)
    season.show()
    app.processEvents()
    out["season active"] = season.active() is True
    out["season live"] = season.live_text() == "正在录入 · 还剩 5:05"
    out["season 键"] = season.button_text() == N.SEASON_STOP
    out["season 去核对"] = season.go_review_shown() is True
    out["season 点显"] = not season.dot.isHidden()
    out["season count 显"] = "4 项" in season.count_text()
    out["season dirty False"] = season.dirty() is False
    out["season tick"] = season._on_tick() == 304
    out["season tick 文案"] = season.live_text() == "正在录入 · 还剩 5:04"
    out["season set_dirty"] = season.set_dirty(True) is True
    out["season poll dirty"] = season.poll({"active": 1, "pending": 7, "latest_pending": 6}) is False
    out["season poll 那句"] = season.count_text().startswith("当前有 7 项")
    asked = []
    season.asked_stop.connect(lambda page: asked.append(page))
    season._on_click()
    out["season asked_stop"] = asked == ["/seasons"]
    out["season 到 0 停表"] = (season._mode.__setitem__("remaining", 1), season._on_tick(),
                              season._tick.isActive())[2] is False
    off = N.SeasonImport(mode={"minutes": 10})
    off.resize(640, 150)
    off.show()
    app.processEvents()
    out["没开 active"] = off.active() is False
    out["没开 键"] = off.button_text() == N.SEASON_START
    out["没开 live 藏"] = off.live.isHidden()
    out["没开 点显"] = off.dot.isHidden()
    out["没开 count 藏"] = off.count.isHidden()
    out["没开 不转表"] = off._tick.isActive() is False
    out["没开 poll 到点"] = off.poll({"active": 0, "pending": 0, "latest_pending": 0}) is True  # 到点了要刷
    started = []
    off.asked_start.connect(lambda page: started.append(page))
    off.set_mode({"active": 0, "minutes": 10, "demo": 1})
    out["演示 键不禁"] = off.go.isEnabled() is False
    off._on_click()
    out["没开 asked_start"] = started == [""]  # 那个 off 构造时没传 next_page
    off.grab()
    out["season 画了"] = off.grab().width() == 640
    out["apply_theme 不炸"] = off.apply_theme() is off
    out["objectName"] = off.objectName() == "evoSeasonImport"
    # ⚠ 第 109 轮：`attach_season` 挂上去那一块，三个信号**全仓库没人接** ——
    # 「开始录入」「结束录入」「去看数据页」按下去什么都不发生。接上以后走这三条
    import season_import as _si

    class _FakePage:
        """`attach_season` 只认 `pages["recog"]` + `reload_season()`；窗口只认 `show_page`。"""

        def __init__(self):
            self.jumped = []
            self.reloads = 0
            sec = N.SeasonImport(self)
            self.pages = {"recog": sec}
            sec.add_under = lambda box, _key: None
            self._sec = sec

        def window(self):
            outer = self

            class _Win:
                def show_page(self, key):
                    outer.jumped.append(key)

            return _Win()

        def reload_season(self):
            self.reloads += 1

    fake = _FakePage()
    box = N.attach_season(fake, mode={"active": 0, "minutes": 10, "demo": 0}, next_page="settings.page")
    out["attach 挂了"] = box is not None
    box.asked_start.emit("")
    out["**按开始录入**：真把倒计时开了"] = _si.active() is True
    box.asked_stop.emit("")
    out["**按结束录入**：关掉了"] = _si.active() is False
    out["两下都重取了一遍模式"] = fake.reloads == 2
    box.asked_review.emit()  # ⚠ 那个信号是 `Signal()`（不带参数），`_next` 是构造时记下的
    out["**去看数据页**：跳到设置页"] = fake.jumped == ["settings.page"]
    # 校准
    cal = N.CalNotices(status=STATUS, onboarding=BOARD)
    cal.resize(640, 320)
    cal.show()
    app.processEvents()
    out["cal part"] = cal.part() == "onboarding"
    out["cal 标题"] = cal.title_text() == N.ONBOARD_TITLE
    out["cal 五步"] = len(cal.steps) == 5
    out["cal ready 五个"] = [row.ready() for row in cal.steps] == [True, True, True, True, False]
    out["cal 引导显"] = not cal.guide_box.isHidden()
    out["cal 比例藏"] = cal.aspect_box.isHidden()
    out["cal 分辨率藏"] = cal.res_box.isHidden()
    out["cal pack 显"] = not cal.pack.isHidden()
    out["cal 标题文字"] = cal.aspect_title.text().startswith(N.ASPECT_TITLE)
    cal.set_status({"current_screen_size": [2560, 1440], "pending_types": ["summary"],
                    "pending_core_types": ["lobby"]}, {"resolution_changed": 1, "prompt_pack": 1})
    out["cal 切 resolution"] = cal.part() == "resolution"
    out["cal 尺寸"] = cal.res_size.text() == "2560×1440"
    out["cal 待校准"] = cal.res_list.text() == "战绩总结页区域（下一局总结页）"
    out["cal 引导藏"] = cal.guide_box.isHidden()
    cal.set_status({"pending_core_types": ["lobby", "xp"]}, {"needs_ranked_calibration": 1,
                                                             "detected_aspect_label": "21:9"})
    out["cal 切 unadapted"] = cal.part() == "unadapted"
    out["cal 比例标题"] = "21:9" in cal.aspect_title.text()
    #: ⚠ 第 119 轮：`:14` 那个 `<p>` 整句 = 标题 + 标签 + `ASPECT_BODY` 那半句（壳里以前只有前半截，
    #: `qt_copy` 严口径报的三条就是 `ASPECT_BODY` 里那三段）
    out["cal 比例整句"] = cal.aspect_title.text() == f"{N.ASPECT_TITLE} 21:9，{N.ASPECT_BODY}"
    out["cal 待适配"] = cal.aspect_list.text() == "大厅、经验值页"
    cal.set_status({}, {})
    out["cal 空"] = cal.part() == ""
    out["cal 全藏"] = cal.aspect_box.isHidden() and cal.guide_box.isHidden() and cal.res_box.isHidden()
    out["cal pack 藏"] = cal.pack.isHidden()
    step = cal.steps[0]
    out["step key"] = step.key() == "lobby"
    out["step ready 空 status"] = step.ready() is False  # 上面刚 set_status({}, {})，5 步全没 ready
    out["step 文案"] = step.state_text() == "待校准（进大厅自动完成）"
    out["step apply_theme"] = step.apply_theme() is step
    dismissed = []
    cal.asked_dismiss.connect(lambda: dismissed.append("dismiss"))
    cal.dismiss.buttons()[0].click()  # QDialogButtonBox 没有 accept()，那是 QDialog 的
    out["cal asked_dismiss"] = dismissed == ["dismiss"]
    centered = []
    cal.asked_center.connect(lambda: centered.append("center"))
    cal.center.rejected.emit()
    out["cal asked_center"] = centered == ["center"]
    out["cal 五步都建"] = len(N.CalNotices(onboarding=BOARD).steps) == 5
    out["apply_theme 不炸"] = cal.apply_theme() is cal
    out["cal objectName"] = cal.objectName() == "evoCalNotices"
    # 传到手机
    dialog = N.PhoneTransferDialog(adapters=["以太网", "WLAN"], url="http://192.168.1.2:8765/")
    dialog.resize(300, 440)
    dialog.show()
    app.processEvents()
    out["phone 两个网卡"] = dialog.adapter_count() == 2
    out["phone 当前"] = dialog.current_adapter() == "以太网"
    out["phone qr 藏"] = dialog.qr_ready() is False
    out["phone 重试藏"] = dialog.retry.isHidden()
    out["phone 状态藏"] = dialog.status.isHidden()
    dialog.set_ready(True, "已生成，4:31 内有效")
    out["phone ready"] = dialog.qr_ready() is True
    out["phone 状态"] = dialog.status_text() == "已生成，4:31 内有效"
    out["phone 状态显"] = not dialog.status.isHidden()
    out["phone 重试显"] = not dialog.retry.isHidden()
    out["phone 网卡显"] = not dialog.adapter_label.isHidden()
    asked = []
    dialog.asked_retry.connect(lambda: asked.append("retry"))
    dialog.retry.click()
    out["phone asked_retry"] = asked == ["retry"]
    out["phone apply_theme"] = dialog.apply_theme() is dialog
    out["phone objectName"] = dialog.objectName() == "evoPhoneDialog"
    out["phone 一个网卡不显"] = N.PhoneTransferDialog(adapters=["以太网"]).adapter_label.isHidden() is True
    # 更新日志
    log = N.NoticeLog(log=LOG, version="0.8.7")
    log.resize(480, 320)
    log.show()
    app.processEvents()
    out["log 两段"] = log.count() == 2
    out["log 当前标"] = [block.is_current() for block in log.blocks] == [True, False]
    out["log 版本号"] = log.blocks[0].version_text() == "0.8.7"
    out["log 空那句藏"] = log.empty.isHidden()
    out["log 一组"] = log.blocks[0].group_count() == 1
    out["log apply_theme"] = log.apply_theme() is log
    out["log objectName"] = log.objectName() == "evoNoticeLog"
    out["log 空 →"] = (log.set_log([], "0.8.7"), log.count(), not log.empty.isHidden()) == (0, 0, True)
    out["log 换回来"] = (log.set_log(LOG, "0.8.6"), log.count(), [b.is_current() for b in log.blocks])[2] == \
                        [False, True]
    out["log version 沿用"] = (log.set_log(LOG, None), log.count())[1] == 2
    out["log 沿用版本"] = [b.is_current() for b in log.blocks] == [False, True]  # 沿用上一次那个 0.8.6
    # 应用到 Apex
    apex = N.ApexConfigDialog(diff=[{"file": "videoconfig.txt", "key": "Width", "new": "2560"},
                                    {"file": "settings.cfg", "key": "videomode", "new": "0"}])
    apex.resize(440, 250)
    apex.show()
    app.processEvents()
    out["apex 两行"] = apex.count() == 2
    out["apex 第一句"] = apex.texts()[0] == "videoconfig.txt：Width → 2560"
    out["apex apply_theme"] = apex.apply_theme() is apex
    out["apex objectName"] = apex.objectName() == "evoApexDialog"
    got = []
    apex.allowed.connect(lambda ok: got.append(ok))
    apex.go.click()
    out["apex allowed True"] = got == [True]
    apex.cancel.click()
    out["apex allowed False"] = got == [True, False]
    out["apex 空 diff"] = (apex.set_diff([]), apex.count())[1] == 0
    out["apex 换回来"] = apex.set_diff([{"text": "一行"}]) == 1 and apex.texts() == ["一行"]
    out["apex apply_theme 再来"] = apex.apply_theme() is apex
    # 六维图
    radar = N.RadarFragment(size=180, range_label="0–50 米")
    radar.resize(240, 260)
    radar.show()
    app.processEvents()
    out["radar 尺寸"] = radar.size_value() == 180
    out["radar 范围"] = radar.range_text() == "0–50 米"
    got = radar.set_card({"axes": 6}, 220, "0–100 米")
    out["radar set_card"] = got["range_label"] == "0–100 米" and radar.size_value() == 220
    out["radar 画布跟着"] = radar.canvas.width() == 220
    out["radar apply_theme"] = radar.apply_theme() is radar
    out["radar objectName"] = radar.objectName() == "evoRadarFragment"
    got = N.attach_notices_small(None, mode={"minutes": 10}, next_page="/settings", on_settings=True, log=LOG,
                                 version="0.8.7")
    out["attach 三个键"] = sorted(got) == ["cal", "log", "season"]
    out["attach 有 season"] = got["season"].active() is False
    out["attach log 两段"] = got["log"].count() == 2
    return out


def px_checks():
    """第 170 轮：EventIcon 的像素验证——ev-knock 那个金色图标。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    icon = N.EventIcon(css="ev-knock")
    icon.setFixedSize(24, 24)
    pm = QPixmap(24, 24)
    pm.fill(Qt.GlobalColor.transparent)
    pp = QPainter(pm)
    icon.render(pp, QPoint(0, 0), icon.rect(), QWidget.RenderFlag(0))
    pp.end()
    img = pm.toImage()
    gold = sum(1 for y in range(24) for x in range(24) if img.pixelColor(x, y).rgb() == QColor("#E0B44C").rgb())
    out = {}
    out["事件图标 ev-knock 金色"] = gold > 50
    return out


groups = (("logic_checks", logic_checks), ("svg_checks", svg_checks), ("icon_checks", icon_checks),
          ("block_checks", block_checks), ("px_checks", px_checks))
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
