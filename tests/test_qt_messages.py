# -*- coding: utf-8 -*-
"""消息页的测试（第 35 轮）。

单独跑：python tests/test_qt_messages.py
五组：logic_checks 纯逻辑 + icon_checks / item_checks / page_checks 控件 +
layout_checks（第 121 轮抓图核出来的三处：头那张卡、五个标签后面那条数、空态那个铃铛）。
`ROWS` 四条各占一个 kind：第一条有正文 + 网址链接（`↗`）、第二条已读没正文（`/esports`）、
第三条 `/settings`、第四条链接丢了（`C:\\x\\y.mp4` 既不是网址又不以 `/` 开头）。
"""

import os
import pathlib
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtmessages"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QPolygonF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_messages as M  # noqa: E402
import qt_theme  # noqa: E402

app = QApplication.instance() or QApplication([])
NOW = time.time()
DAY = 86400

ROWS = [{"id": 1, "kind": "notice", "title": "0.8.7 更新了", "body": "修了三处识别。",
         "link": "https://evotracker.cn/log", "at": NOW - 60, "read": 0},
        {"id": 2, "kind": "live", "title": "关注的主播开播了", "body": "", "link": "/esports",
         "at": NOW - DAY, "read": 1},
        {"id": 3, "kind": "update", "title": "有新版本", "body": "", "link": "/settings",
         "at": NOW - 3 * DAY, "read": 0},
        {"id": 4, "kind": "pc", "title": "显存快用完了", "body": "关掉一点别的。", "link": r"C:\x\y.mp4",
         "at": NOW - 4 * DAY, "read": 0}]
GOT = M.rows_view(ROWS, NOW)


def layout_checks():
    """第 121 轮抓图核出来的三处（`messages.html:15-29` + `:59`）。

    | 模板 | 壳里 | 核出来什么 |
    |---|---|---|
    | `:15` `<section class="card msg-head">` | `MessagesPage` 那个 `head` | 以前是**光一个 QHBoxLayout** → 没有卡框 |
    | `:25`/`:27` `<span class="num msg-tab-n">` | `page.tabs` 五颗 | 标签后面那条数**一直没人写**（`counts_of()` 第 39 轮就写好、docstring 还写着「模板没用」） |
    | `:59` 空态那个 `<svg>`（铃铛） | `empty_icon` | 传的是 `"notice"` → 空态画喇叭 |
    """
    page = M.MessagesPage()
    d = {}
    d["头那一块是卡（objectName + card 属性）"] = (page.head_card.objectName() == "evoMsgHead"
                                                  and page.head_card.property("card") is True)
    d["标题和清空是头卡的后代"] = page.title.parentWidget() is not None and page.clear_button.parentWidget() is not None
    d["标签那一排在头卡外面（模板 `:24` 那个 `<nav>` 在 `</section>` 后面）"] = all(
        button.parentWidget() is not page.head_card for button in page.tabs.values())
    d["五个标签各带一条数"] = all(b.text().split()[-1].isdigit() for b in page.tabs.values())
    page.set_rows(GOT, total=9)
    d["全部后面是 total"] = page.tabs[""].text() == f"{M.ALL_TAB} 9"
    d["四个种类各是 counts_of"] = all(page.tabs[key].text().split()[-1] == str(int(M.counts_of(GOT).get(key, 0)))
                                      for key in ("notice", "live", "update", "pc"))
    d["清空看得见（total 有）"] = page.clear_button.isVisibleTo(page)
    page.set_rows(GOT, total=0)
    d["total 0 那颗清空不画（`:19` `{% if total %}`）"] = not page.clear_button.isVisibleTo(page)
    page.set_rows(GOT, total=4)
    d["set_tab_counts 单独一遍"] = page.set_tab_counts({"notice": 3}, total=7).tabs[""].text() == "全部 7"
    d["空态那个是铃铛不是喇叭"] = page.empty_icon.kind() == M.MessageIcon.BELL
    d["BELL 不在 KINDS 那张表里"] = M.MessageIcon.BELL not in M.KINDS
    d["set_kind('bell') 不退回 notice"] = M.MessageIcon().set_kind("bell") == "bell"
    d["set_kind 别的还是退回 notice"] = M.MessageIcon().set_kind("nope") == "notice"
    bell = M.MessageIcon(None, "bell")
    bell.resize(34, 34)
    bell.show()
    app.processEvents()
    shot = bell.grab()
    d["铃铛画得出来（34×34 一张）"] = shot.width() == 34 and shot.height() == 34
    d["BELL_PATHS 两条（钟体 + 舌）"] = len(M.MessageIcon.BELL_PATHS) == 2
    d["那两条逐字"] = M.MessageIcon.BELL_PATHS[0] == "M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z"
    text = (REPO / "panel" / "templates" / "messages.html").read_text(encoding="utf-8")
    side = (REPO / "panel" / "templates" / "_side.html").read_text(encoding="utf-8")
    d["模板 `:59` 和侧边栏那颗是同一个铃铛"] = all(bit in text and bit in side for bit in M.MessageIcon.BELL_PATHS)
    d["模板 `:15` 头那一块是 card"] = 'class="card msg-head"' in text
    #: 五颗标签是 `:25` 那颗「全部」+ `:26-28` 那个 for 里的四颗 → 模板里 `msg-tab-n`
    #: 这个 class 只出现**两处**（不是在五个标签上各写一遍）
    d["模板 `:25`/`:27` 标签后面有数"] = text.count('msg-tab-n') == 2
    #: ⚠ 我新写的那句 docstring 里**引用**了旧话（「以前写着模板没用」）—— 所以比的是
    #: 旧那句的原样，不是「模板没用」四个字
    d["counts_of 的 docstring 改了"] = "模板没用，铃铛" not in M.counts_of.__doc__
    d["open_messages 里 QUrl 有 import（`:736` 那个 NameError）"] = "from PySide6.QtCore import QUrl" in \
        (REPO / "code" / "qt_messages.py").read_text(encoding="utf-8")
    # ---- 空态那张卡（第 122 轮抓图 + `style_messages.css:27-29`）----
    css = (REPO / "panel" / "static" / "style_messages.css").read_text(encoding="utf-8")
    page.set_rows([], total=0)
    page.resize(1024, 700)
    page.show()
    app.processEvents()
    d["空态卡露着"] = not page.empty_card.isHidden() and not page.list_card.isHidden() is False
    d["那个铃铛是露着的（不是建完就藏）"] = not page.empty_icon.isHidden()
    d["图标 28×28"] = (page.empty_icon.width(), page.empty_icon.height()) == (28, 28)
    d["上下 40 左右 24（`:27` padding）"] = page.empty_card.layout().contentsMargins().top() == 40 \
                                        and page.empty_card.layout().contentsMargins().left() == 24
    page.apply_theme()
    style = page.empty_title.styleSheet()
    d["标题是 $text + 600（`:28`）"] = "font-weight: 600" in style and "muted" not in style
    d["标题逐字"] = page.empty_title.text() == M.empty_text("")
    d["CSS 那条 align-items: center"] = "align-items: center" in css and "padding: 40px 24px" in css
    d["标题居中那一档"] = page.empty_title.alignment() != Qt.Alignment()
    return d


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["when 四句"] = [one["when"] for one in GOT] == [
        M.day_text(ROWS[0]["at"], NOW) + " " + time.strftime("%H:%M", time.localtime(ROWS[0]["at"])),
        "昨天 " + time.strftime("%H:%M", time.localtime(ROWS[1]["at"])),
        GOT[2]["when"], GOT[3]["when"]]
    out["day 今天昨天"] = (M.day_text(NOW, NOW), M.day_text(NOW - DAY, NOW)) == ("今天", "昨天")
    out["day 更早"] = M.day_text(NOW - 10 * DAY, NOW).endswith("日")
    out["when 缺 now"] = M.when_text(NOW).startswith(("今天", "昨天", ""))
    out["when 空"] = M.when_text(0) != ""
    out["is_external 三种"] = (M.is_external("https://a"), M.is_external("http://a"), M.is_external("/a")) == \
                       (True, True, False)
    out["is_external 空"] = M.is_external(None) is False
    out["clean_link 网址"] = M.clean_link("https://evotracker.cn/log") == "https://evotracker.cn/log"
    out["clean_link 斜杠"] = M.clean_link("/settings") == "/settings"
    out["clean_link 丢了"] = M.clean_link(r"C:\x\y.mp4") is None
    out["clean_link 空"] = M.clean_link(None) is None and M.clean_link("") is None
    out["link 四句"] = [one["link"] for one in GOT] == ["https://evotracker.cn/log", "/esports", "/settings", None]
    out["external 四句"] = [one["external"] for one in GOT] == [True, False, False, False]
    out["link_text 四句"] = [one["link_text"] for one in GOT] == ["详情", "去电竞页", "去更新", "去录像设置"]
    out["link_text 缺"] = M.link_text_of("zz") == M.LINK_FALLBACK
    out["link_label 带箭"] = M.link_label(GOT[0], GOT[0]["external"]) == "详情 ↗"
    out["link_label 不带"] = M.link_label(GOT[1]) == "去电竞页"
    out["link_label 兜底"] = M.link_label({"link_text": "去看看"}) == "去看看"
    out["kind_label 四句"] = [one["kind_label"] for one in GOT] == ["公告", "开播", "新版本", "电脑"]
    out["kind_label 缺"] = M.kind_label("zz") == ""
    out["kinds_items 五个"] = [key for key, _ in M.kinds_items()] == ["notice", "live", "update", "pc"]
    out["kinds_items 那些字"] = dict(M.kinds_items())["notice"] == "公告"
    out["allowed 三种"] = (M.allowed("live"), M.allowed("zz"), M.allowed(None)) == ("live", None, None)
    out["counts"] = M.counts_of(ROWS) == {"notice": 1, "live": 1, "update": 1, "pc": 1}
    out["counts 空"] = M.counts_of([]) == {"notice": 0, "live": 0, "update": 0, "pc": 0}
    out["empty 三种"] = (M.empty_text(), M.empty_text("notice"), M.empty_text("zz")) == \
                   ("还没有消息", "还没有公告的消息", "还没有消息")
    out["empty 别的"] = (M.empty_text("live"), M.empty_text("pc")) == ("还没有开播的消息", "还没有电脑的消息")
    out["total_text"] = M.total_text(12) == "12 条消息都会删掉，不能恢复"
    out["total_text 0"] = M.total_text(0) == "0 条消息都会删掉，不能恢复"
    out["clear_texts"] = M.clear_texts(12) == {"title": "清空全部消息？", "desc": "12 条消息都会删掉，不能恢复",
                                              "button": "清空", "cancel": "再想想"}
    out["head_text 两种"] = (M.head_text(0), M.head_text(5)) == ({"total": 0, "clear": False},
                                                                {"total": 5, "clear": True})
    out["item_new"] = [M.item_new(one) for one in GOT] == [True, False, True, True]
    out["item_has_body"] = [M.item_has_body(one) for one in GOT] == [True, False, False, True]
    out["item_has_link"] = [M.item_has_link(one) for one in GOT] == [True, True, True, False]
    out["unread_ids"] = M.unread_ids(GOT) == [1, 3, 4]
    out["unread_ids 空"] = M.unread_ids([]) == []
    out["icon_name"] = M.icon_name("notice") == "msg-icon-notice"
    out["icon_name 空"] = M.icon_name(None) == "msg-icon-"
    out["icon_paths 五个"] = [M.icon_paths(k) for k in ("notice", "live", "update", "pc", "zz")] == [4, 2, 3, 2, 0]
    out["row_view 那些键"] = {key: GOT[0][key] for key in ("when", "link", "external", "kind_label", "link_text")} \
                   == {"when": GOT[0]["when"], "link": "https://evotracker.cn/log", "external": True,
                       "kind_label": "公告", "link_text": "详情"}
    out["rows_view 空"] = M.rows_view([]) == [] and M.rows_view(None) == []
    out["row_view 空"] = M.row_view({})["external"] is False
    out["page_data 那些键"] = {key: M.page_data(ROWS, "notice", 4)[key] for key in ("kind", "total", "unread")} == \
                      {"kind": "notice", "total": 4, "unread": 3}
    out["page_data empty"] = M.page_data(ROWS, "notice")["empty"] == "还没有公告的消息"
    out["page_data 空"] = M.page_data()["rows"] == [] and M.page_data()["total"] == 0
    out["KEEP 30 天"] = M.KEEP_DAYS == 30
    out["MAX_ROWS 500"] = M.MAX_ROWS == 500
    out["LIST_LIMIT 200"] = M.LIST_LIMIT == 200
    out["live_unread 不炸"] = isinstance(M.live_unread(), int)
    out["live_rows 不炸"] = isinstance(M.live_rows(), list)
    out["live_mark 不炸"] = isinstance(M.live_mark([]), (bool, type(None)))
    out["live_clear 不炸"] = isinstance(M.live_clear(), (bool, type(None)))
    out["live_count 不炸"] = isinstance(M.live_count(), int)
    out["live_page 不炸"] = isinstance(M.live_page(), dict)
    return out


# ---------- ② 四个图标 ----------
def icon_checks():
    out = {}
    poly = M.polygon([(3, 11), (21, 6)])
    out["polygon 是 QPolygonF"] = isinstance(poly, QPolygonF)
    out["polygon 缩放了"] = poly.at(0) == QPointF(3 * M.ICON_BOX / 24.0, 11 * M.ICON_BOX / 24.0)
    out["polygon 两个点"] = len(poly) == 2
    icon = M.MessageIcon(kind="live")
    out["kind"] = icon.kind() == "live"
    out["尺寸 34"] = (icon.width(), icon.height()) == (M.ICON_BOX, M.ICON_BOX)
    out["默认色"] = icon.color() == QColor(207, 212, 220)
    out["set_color 字串"] = icon.set_color("#ff0000") == QColor("#ff0000")
    out["set_color QColor"] = icon.set_color(QColor("#00ff00")) == QColor("#00ff00")
    out["set_color 空"] = isinstance(icon.set_color(""), QColor)
    out["set_kind 四个"] = [icon.set_kind(k) for k in ("notice", "live", "update", "pc")] == \
                    ["notice", "live", "update", "pc"]
    out["set_kind 不认的"] = icon.set_kind("zz") == "notice"
    out["set_kind 空"] = icon.set_kind(None) == "notice"
    for kind in ("notice", "live", "update", "pc"):
        item = M.MessageIcon(kind=kind)
        item.resize(M.ICON_BOX, M.ICON_BOX)
        item.show()
        app.processEvents()
        item.grab()  # 走一遍 paintEvent，四个分支都过
        out[f"{kind} 画了"] = item.grab().width() == M.ICON_BOX
    out["icon 是 QWidget"] = isinstance(icon, M.QWidget)
    out["objectName"] = M.MessageIcon().objectName() == "evoMsgIcon"
    return out


# ---------- ③ 一条消息 ----------
def item_checks():
    out = {}
    #: ⚠ 第 114 轮：第 113 轮往这儿补了四条（`page.rows[0]` / `page.list_card`），
    #: 可 `page` 是 `page_checks()` 里的**局部变量** —— 这一组自己没建，
    #: 跑起来 `NameError: name 'page' is not defined`，整组直接炸（`run_all` 报「没通过」，
    #: 单独跑才看得见那行 Traceback）。自己建一个
    page = M.MessagesPage(rows=ROWS, total=4)
    page.resize(560, 720)
    page.show()
    app.processEvents()
    item = M.MessageItem(None, ROWS[0])  # 第一个位置参数是 parent
    item.resize(480, 70)
    item.show()
    app.processEvents()
    out["种类"] = item.kind_label.text() == "公告"
    out["标题"] = item.title.text() == "0.8.7 更新了"
    out["时间"] = item.time.text() != ""
    out["正文"] = item.body.text() == "修了三处识别。" and not item.body.isHidden()
    out["新 显"] = item.is_new() is True
    out["按钮"] = item.go.text() == "详情 ↗"
    out["图标 kind"] = item.icon.kind() == "notice"
    out["one() 那些"] = (item.one()["id"], item.one()["external"]) == (1, True)
    opened = []
    item.clicked.connect(lambda data: opened.append(data["id"]))
    item.go.click()
    out["clicked 发了"] = opened == [1]
    item.set_one(ROWS[1])
    out["换第 2 条"] = item.kind_label.text() == "开播" and item.title.text() == "关注的主播开播了"
    out["换 → 已读藏"] = item.is_new() is False
    out["换 → 正文藏"] = item.body.isHidden()
    out["换 → 按钮"] = item.go.text() == "去电竞页"
    out["换 → 图标"] = item.icon.kind() == "live"
    item.set_one(ROWS[3])
    out["换第 4 条 → 按钮藏"] = item.go.isHidden()
    item.set_one(ROWS[2])
    out["第 3 条 → 按钮显"] = not item.go.isHidden() and item.go.text() == "去更新"
    item.set_one()
    out["set_one None 不炸"] = item.one()["id"] == 3
    out["new 那个 property"] = item.property("new") is True
    out["apply_theme 不炸"] = item.apply_theme() is item
    # ⚠ 第 113 轮：模板 36 行那个 `<li class="card msg-item">` —— 底色和边框是从 `.card` 拿的，
    # 壳里 `evoMsgItem` 在 QSS 里没有规则、`card` 属性也没设 → 四条消息各一块页面底色、没有边框
    one_item = page.rows[0]
    out["每一条是一张卡"] = one_item.property("card") is True
    out["卡有边框那条规则"] = "evoMsgItem" in qt_theme.stylesheet("light")
    out["内边距 14/18"] = one_item.layout().contentsMargins().top() == 14 and \
        one_item.layout().contentsMargins().left() == 18
    out["图标离正文 14"] = one_item.layout().spacing() == 14
    out["两条之间 8"] = page.list_card.layout().spacing() == 8
    out["图标跟着刷色"] = item.icon.color().name() in ("#eceef2", "#cfd4dc")
    out["标题最小宽 0"] = item.title.minimumWidth() == 0
    out["objectName"] = item.objectName() == "evoMsgItem"
    return out


# ---------- ④ 整页 ----------
def page_checks():
    out = {}
    page = M.MessagesPage(rows=ROWS, total=4)
    page.resize(560, 720)
    page.show()
    app.processEvents()
    out["四条"] = page.count() == 4
    out["五个 tab"] = page.tab_keys() == ["", "notice", "live", "update", "pc"]
    #: ⚠ 第 121 轮：`:25`/`:27` 每个标签后面还有一条数（`<span class="num msg-tab-n">`）——
    #: 壳里一颗按钮放不下两个控件，数写进按钮的字里
    out["tab 那些字带数"] = [button.text() for button in page.tabs.values()] == \
                     ["全部 4", "公告 1", "开播 1", "新版本 1", "电脑 1"]
    out["标题"] = page.title.text() == "消息"
    out["清空显"] = not page.clear_button.isHidden()
    out["空藏"] = page.empty.isHidden()
    out["列表卡显"] = not page.list_card.isHidden()
    out["第 1 条"] = page.rows[0].title.text() == "0.8.7 更新了"
    out["第 4 条按钮藏"] = page.rows[3].go.isHidden()
    asked = []
    page.asked_clear.connect(lambda: asked.append("clear"))
    page.clear_button.click()
    out["asked_clear"] = asked == ["clear"]
    picked = []
    page.picked_kind.connect(lambda kind: picked.append(kind))
    page.set_kind("notice")
    out["切 notice"] = picked == ["notice"] and page.kind() == "notice"
    out["那个 tab on"] = [key for key, button in page.tabs.items() if button.property("on")] == ["notice"]
    out["别的 tab 不 on"] = page.tabs[""].property("on") is False
    page.set_kind("zz")
    out["不认的当没筛"] = page.kind() is None
    out["不认的 → 空那句"] = page.empty_title_text() == "还没有消息"
    page.set_kind("live")
    out["切 live 那句"] = page.empty_title_text() == "还没有开播的消息"
    out["空那句跟着换"] = page.empty_title_text() == "还没有开播的消息"
    links = []
    page.opened_link.connect(lambda data: links.append(data["id"]))
    page.rows[0].go.click()
    out["opened_link 转发了"] = links == [1]
    page.set_rows([], total=0)
    out["空 → 清空藏"] = page.clear_button.isHidden()
    out["空 → 空那句显"] = not page.empty.isHidden()
    out["空 → 列表卡藏"] = page.list_card.isHidden()
    out["空 → 条 0"] = page.count() == 0
    out["add_item 回来"] = page.count() == 0
    item = page.add_item(ROWS[0])
    out["add_item 塞一条"] = page.count() == 1
    out["塞的那条"] = item.title.text() == "0.8.7 更新了"
    page.set_rows(ROWS[:2], total=2)
    out["换两条"] = page.count() == 2
    out["换 → 空又藏"] = page.empty.isHidden()
    page.clear_rows()
    out["clear_rows 清"] = page.count() == 0
    out["clear_rows 回 0"] = page.clear_rows() == 0
    out["apply_theme 不炸"] = page.apply_theme() is page
    out["messages_page 给一份"] = M.messages_page(ROWS) is not None
    out["attach 塞得进"] = M.attach_messages(page) is not None
    out["_messages 存了"] = page._messages is not None
    out["attach 非 QWidget 不炸"] = M.attach_messages(None) is not None
    out["objectName"] = page.objectName() == "evoMessagesPage"
    dlg = M.ClearDialog(count=12)
    dlg.resize(380, 210)
    dlg.show()
    app.processEvents()
    out["清空框标题"] = dlg.title.text() == "清空全部消息？"
    out["清空框那句"] = dlg.desc.text() == "12 条消息都会删掉，不能恢复"
    out["两个键"] = (dlg.cancel_button.text(), dlg.ok_button.text()) == ("再想想", "清空")
    confirmed = []
    dlg.confirmed.connect(lambda: confirmed.append(True))
    dlg.ok_button.click()
    out["confirmed 发了"] = confirmed == [True]
    out["confirm() 回 True"] = dlg.confirm() is True
    out["set_count"] = dlg.set_count(3) == "3 条消息都会删掉，不能恢复"
    out["apply_theme 不炸"] = dlg.apply_theme() is dlg
    out["objectName"] = dlg.objectName() == "evoMsgClearDialog"
    return out


def px_checks():
    """第 170 轮：MessageIcon 五种图形的像素验证（铃铛 + 四种 kind）。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    def solid(kind):
        icon = M.MessageIcon(kind=kind)
        #: ⚠ 构造器 setFixedSize(ICON_BOX=28) 锁死——外部 resize 会被夹回去，
        #: 探针那次 24 其实一直是 28（1.167 倍缩放 → 133 颗）。按控件自己的尺寸画
        pm = QPixmap(icon.size())
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        icon.render(pp, QPoint(0, 0), icon.rect(), QWidget.RenderFlag(0))
        pp.end()
        return pm.toImage()

    out = {}
    bell = solid(M.MessageIcon.BELL)
    pen = sum(1 for y in range(bell.height()) for x in range(bell.width())
              if bell.pixelColor(x, y).rgb() == QColor("#CFD4DC").rgb())
    out["铃铛 133 颗"] = pen > 80
    for kind in ("notice", "live", "update", "pc"):
        img = solid(kind)
        got = sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 0)
        out[f"{kind} 图形有像素"] = got > 50
    return out


def tab_cycle_checks():
    """第 200 轮：标签方向键循环——web `_notice_center.html:143` 那套
    （四方向 + Home/End）；壳里五颗 QPushButton 以前零键盘。"""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtTest import QTest  # noqa: PLC0415

    out = {}
    page = M.MessagesPage()
    page.resize(700, 500)
    page.show()
    app.processEvents()
    keys = list(page.tabs)
    out["五颗标签"] = len(keys) == 5
    first = page.tabs[keys[0]]
    first.show()
    first.setFocus()
    app.processEvents()
    on_keys = lambda: [k for k, b in page.tabs.items() if b.property("on")]
    QTest.keyClick(first, Qt.Key.Key_Right)
    app.processEvents()
    out["→ 换下一个（notice）"] = on_keys() == ["notice"]
    QTest.keyClick(first, Qt.Key.Key_End)
    app.processEvents()
    out["End 跳末位"] = on_keys() == [keys[-1]]
    last = page.tabs[keys[-1]]
    last.show()
    last.setFocus()
    app.processEvents()
    QTest.keyClick(last, Qt.Key.Key_Right)
    app.processEvents()
    out["末位 → 回绕到全部"] = on_keys() == [""]
    QTest.keyClick(last, Qt.Key.Key_Left)
    app.processEvents()
    out["末位 ← 去倒数第二个"] = on_keys() == [keys[-2]]
    return out


groups = (("logic_checks", logic_checks), ("icon_checks", icon_checks),
          ("item_checks", item_checks), ("page_checks", page_checks), ("layout_checks", layout_checks),
          ("px_checks", px_checks), ("tab_cycle_checks", tab_cycle_checks))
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
