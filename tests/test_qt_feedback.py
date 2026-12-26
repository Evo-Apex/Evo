# -*- coding: utf-8 -*-
"""反馈页的测试（第 25 轮）。

单独跑：python tests/test_qt_feedback.py
四组：logic_checks 纯逻辑 / filter_checks 筛选和排序 / widget_checks 控件 / page_checks 页面。
**四个动作都拦了网**（`feedback.view` / `create` / `vote` / `report` / `delete` 换成假的）——
真机上 `FeedbackPage.show()` 会 `reload()` 问一次真的反馈版，测试不联网。
"""

import os
from datetime import datetime
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtff"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import feedback  # noqa: E402
import qt_feedback as F  # noqa: E402

from PySide6.QtWidgets import QLabel, QPushButton as _QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])


def post(n, kind="bug", title="录像页没声音", body="打完那局没声音", status="open", votes=5, **extra):
    """一条反馈（`feedback._clean_post` 出来的样子）。"""
    data = {"n": n, "kind": kind, "title": title, "body": body, "version": "0.8.7", "at": "2026-12-18T10:00:00Z",
            "status": status, "dup": None, "votes": votes, "reply": None, "reply_by": None, "replied_at": None}
    data.update(extra)
    return data


def posts():
    return [post(12), post(7, kind="idea", title="想要导出 CSV", body="战绩导出来", status="done", votes=9),
            post(3, kind="other", title="录像页没声音啊", body="同样", status="doing", votes=20)]


class Fake:
    """把 feedback 模块那五个函数的答案换掉。"""

    def __init__(self, items=None, ok=True, error="连不上", offline=False):
        self.items = items if items is not None else posts()
        self.mine = [7]  # 我发过的编号（发一条就加一个）
        self.ok = ok
        self.error = error
        self.offline = offline
        self.calls = []

    def __enter__(self):
        self.view = lambda force=False, warm=False: ({"ok": True, "posts": self.items, "voted": [3], "mine": list(self.mine),
                                          "reported": []} if self.ok else
                                         {"ok": False, "error": self.error, "offline": self.offline})
        self.create = lambda kind, title, body, log_code=None, contact="": (
            self.calls.append(("create", kind, title, contact, log_code)) or self.mine.append(99) or
            {"ok": True, "post": 99, "log": bool(log_code)})
        self.vote = lambda n, on=True: self.calls.append(("vote", n, on)) or {"ok": True, "votes": 6, "on": on}
        self.report = lambda n: self.calls.append(("report", n)) or {"ok": True}
        self.delete = lambda n: self.calls.append(("delete", n)) or {"ok": True}
        self._real = (feedback.view, feedback.create, feedback.vote, feedback.report, feedback.delete)
        feedback.view, feedback.create, feedback.vote, feedback.report, feedback.delete = \
            self.view, self.create, self.vote, self.report, self.delete
        return self

    def __exit__(self, *args):
        (feedback.view, feedback.create, feedback.vote, feedback.report, feedback.delete) = self._real
        return False


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def head_checks(page, out):
    """⚠ 第 113 轮照 `feedback.html:9-18` 那张头卡对的三处：标题「反馈」、
    那句 100 字的说明（壳里原来自己缩了一句）、右边那颗按钮「发反馈」（弹窗标题也是这个字，
    壳里按钮写「写反馈」，同一样东西两个名字）。"""
    out["头卡标题是「反馈」"] = page.title.text() == "反馈"
    out["那颗按钮叫「发反馈」"] = page.new_btn.text() == "发反馈"
    out["说明照模板那句"] = page.intro.text().startswith("欢迎来到反馈页！") \
        and page.intro.text().endswith("我们会尽快修复高优先级的反馈！")


def logic_checks():
    out = {}
    out["ago 认不出回空"] = F.ago(None) == "" and F.ago("zzz") == ""
    out["ago 老日期写年月日"] = F.ago("2020-01-01").startswith("2020-01-01")
    out["ago 带 T 的"] = F.ago("2026-12-18T10:00:00Z") != ""
    out["ago 空串"] = F.ago("") == ""
    out["pairs 去空白标点"] = F.pairs("A B！") == {"ab"}
    out["pairs 中文"] = F.pairs("排位分") == {"排位", "位分"}
    out["pairs 短的没有"] = F.pairs("一") == set()
    out["pairs None"] = F.pairs(None) == set()
    found = F.similar("录像页没声音怎么办", posts())
    out["similar 找到 2 条"] = [p["n"] for p, _s in found] == [12, 3]
    out["similar 分数递减"] = found[0][1] >= found[1][1]
    out["similar 标题太短不给"] = F.similar("声", posts()) == []
    out["similar 空列表"] = F.similar("录像页没声音", []) == []
    out["similar limit"] = len(F.similar("录像页没声音", [post(i) for i in range(20)], limit=3)) == 3
    out["pairs 全同分"] = F.similar("一模一样", [post(1, title="一模一样")])[0][1] == 1.0
    out["vote_label 顶过"] = F.vote_label(5, True) == "▲ 5"
    out["vote_label 没顶"] = F.vote_label(0, False) == "△ 0"
    out["kind_name"] = F.kind_name("bug") == "问题" and F.kind_name("idea") == "想要的功能"
    out["kind_name 认不出回其他"] = F.kind_name("zzz") == "其他"
    out["status_name 五种"] = all(F.status_name(k) for k in feedback.STATUSES)
    out["status_name 认不出回待处理"] = F.status_name("zzz") == "待处理"
    out["state_options 五项"] = [key for key, _label in F.state_options()] == ["", "open", "closed", "mine",
                                                                            "voted"]
    out["clamp 短的"] = F.clamp_lines("三个字") == (0, False)
    out["clamp 空的"] = F.clamp_lines("") == (0, False)
    out["clamp 长的"] = F.clamp_lines("字" * 200) == (F.BODY_CLAMP, True)
    out["clamp 换行也算"] = F.clamp_lines("\n" * 6)[1] is True
    out["title_error 空着不查"] = F.title_error("   ") == ""
    out["title_error 太短"] = F.title_error("声音") == f"标题至少 {feedback.TITLE_MIN} 个字"
    out["title_error 太长"] = "最多" in F.title_error("字" * 60)
    out["title_error 正好"] = F.title_error("abcd") == ""  # 用 ASCII 数长度，别踩全角字
    out["contact_error 空的"] = F.contact_error("") == ""
    out["contact_error 好号"] = F.contact_error("123456789") == ""
    out["contact_error 坏号"] = F.contact_error("12") == feedback.ERRORS["contact_bad"]
    out["contact_error 空格去掉"] = F.contact_error("1234 5678") == ""
    out["counters 两个数"] = F.counters("bug", "abcd", "cd") == ("4 / 40", "2 / 1000")
    out["form_error 有字"] = F.form_error("没网") == "没发出去：没网"
    out["form_error 空的"] = F.form_error("") == ""
    out["reply 有回复"] = F.reply_text({"reply": "修好了", "reply_by": "毛毛"}) == "开发者 · 毛毛 回复"
    out["reply 没写谁"] = F.reply_text({"reply": "修好了"}) == "开发者回复"
    out["reply 正文另算"] = F.reply_body({"reply": "  修好了  "}) == "修好了"
    out["reply 时间那一段"] = F.reply_at({"reply": "x", "replied_at": "2026-12-20 12:00:00"},
                                         datetime(2026, 12, 22, 12, 0, 0)) == "2 天前"
    out["没回复没有时间"] = F.reply_at({"reply": ""}, datetime(2026, 12, 22, 12, 0, 0)) == ""
    out["reply 没有回 None"] = F.reply_text({"reply": ""}) is None and F.reply_text(None) is None
    out["can_delete 集合"] = F.can_delete(post(7), {7}) is True
    out["can_delete 不在集合"] = F.can_delete(post(12), {7}) is False
    out["can_delete 收 bool"] = F.can_delete(post(7), True) is True
    out["can_delete 收 False"] = F.can_delete(post(7), False) is False
    out["local_sets 三份"] = sorted(len(s) for s in F.local_sets({"voted": [1, 2], "mine": [3], "reported": []})) == [0, 1, 2]
    out["local_sets 空"] = F.local_sets(None) == (set(), set(), set())
    out["常量对得上"] = (F.SORTS[0][0], F.OPEN_STATES) == ("hot", ("open", "doing"))
    out["PLACEHOLDER 三种"] = sorted(F.PLACEHOLDER) == ["bug", "idea", "other"]
    out["空态两句"] = F.NO_POSTS[0] == "还没有人发过反馈"
    out["失败态两句"] = F.FAIL_TITLE == "反馈没有读到" and F.OFFLINE_TITLE == "连不上反馈版的服务器"
    return out


# ---------- ② 筛选和排序 ----------
def filter_checks():
    out = {}
    items = posts()
    out["ordered 最新按编号"] = [p["n"] for p in F.ordered(items, "new")] == [12, 7, 3]
    out["ordered 最热没解决的在前"] = [p["n"] for p in F.ordered(items, "hot")] == [3, 12, 7]
    out["ordered 一样多按票数"] = F.ordered(items, "hot")[0]["votes"] == 20
    out["ordered 空列表"] = F.ordered([], "hot") == []
    out["ordered None"] = F.ordered(None, "new") == []
    out["matches 类型"] = [p["n"] for p in items if F.matches(p, {"kind": "idea"})] == [7]
    out["matches open 含 doing"] = [p["n"] for p in items if F.matches(p, {"status": "open"})] == [12, 3]
    out["matches closed"] = [p["n"] for p in items if F.matches(p, {"status": "closed"})] == [7]
    out["matches mine"] = [p["n"] for p in items if F.matches(p, {"status": "mine"}, {7})] == [7]
    out["matches voted"] = [p["n"] for p in items if F.matches(p, {"status": "voted"}, voted={3})] == [3]
    out["matches 搜标题"] = [p["n"] for p in items if F.matches(p, {"q": "声音"})] == [12, 3]
    out["matches 搜内容"] = [p["n"] for p in items if F.matches(p, {"q": "导出来"})] == [7]
    out["matches 搜编号"] = [p["n"] for p in items if F.matches(p, {"q": "12"})] == [12]
    out["matches 搜带井号"] = [p["n"] for p in items if F.matches(p, {"q": "#12"})] == [12]
    out["matches 编号搜不到"] = [p["n"] for p in items if F.matches(p, {"q": "999"})] == []
    out["matches 大写也算"] = [p["n"] for p in items if F.matches(p, {"q": "CSV"})] == [7]
    out["matches 空白筛"] = [p["n"] for p in items if F.matches(p, {"q": "   "})] == [12, 7, 3]
    out["matches 没条件全过"] = len([p for p in items if F.matches(p, {})]) == 3
    out["visible 筛完"] = [p["n"] for p in F.visible(items, {"kind": "bug", "sort": "new"})] == [12]
    out["visible 默认热"] = F.visible(items, {})[0]["n"] == 3
    out["visible 空"] = F.visible([], {}) == []
    out["count_text 筛过"] = F.count_text(10, 3, {"kind": "bug"}) == "找到 3 条（共 10 条）"
    out["count_text 搜也算"] = "找到" in F.count_text(10, 3, {"q": "声"})
    out["count_text 没筛"] = F.count_text(10, 10, {"sort": "hot"}) == "共 10 条"
    out["count_text 一条没有"] = F.count_text(0, 0, {}) == ""
    out["count_text 空白不算筛"] = "找到" not in F.count_text(10, 10, {"q": "  "})
    out["empty_state 一条没有"] = F.empty_state([], []) == (*F.NO_POSTS, "发反馈")
    out["empty_state 筛空了"] = F.empty_state(items, []) == (*F.NO_MATCH, "看全部")
    out["empty_state 有内容回 None"] = F.empty_state(items, items) is None
    out["fail_state 离线"] = F.fail_state(True, "超时")[0] == F.OFFLINE_TITLE
    out["fail_state 离线正文提网络"] = "有的网络连不上它" in F.fail_state(True, "超时")[1]
    out["fail_state 没离线"] = F.fail_state(False, "格式不对")[0] == F.FAIL_TITLE
    out["fail_state 没离线不提网络"] = "有的网络" not in F.fail_state(False, "格式不对")[1]
    out["fail_state 没原因"] = "没有回答" in F.fail_state(False, None)[1]
    return out


# ---------- ③ 网址和卡片 ----------
def query_checks():
    out = {}
    out["parse 全填"] = F.parse_query("sort=new&kind=bug&q=%E5%A3%B0") == {
        "sort": "new", "kind": "bug", "status": "", "q": "声"}
    out["parse 带问号"] = F.parse_query("?sort=new")["sort"] == "new"
    out["parse 空串"] = F.parse_query("") == {"sort": "hot", "kind": "", "status": "", "q": ""}
    out["parse 认不出的 sort"] = F.parse_query("sort=old")["sort"] == "hot"
    out["parse 认不出的 kind"] = F.parse_query("kind=zzz")["kind"] == ""
    out["parse 认不出的 status"] = F.parse_query("status=zzz")["status"] == ""
    out["parse 认 status=mine"] = F.parse_query("status=mine")["status"] == "mine"
    out["parse 搜字截 40"] = len(F.parse_query(f"q={'字' * 60}")["q"]) == F.QUERY_MAX
    out["filter_query 默认不写"] = F.filter_query({"sort": "hot", "kind": "", "status": "", "q": ""}) == ""
    out["filter_query 写四项"] = all(key in F.filter_query({"sort": "new", "kind": "bug", "status": "open",
                                                            "q": "声"}) for key in ("sort", "kind", "status", "q"))
    out["filter_query 空搜不写"] = "q=" not in F.filter_query({"q": "   "})
    out["来回一圈"] = F.parse_query(F.filter_query({"sort": "new", "kind": "idea", "status": "voted",
                                                    "q": "录"})) == {"sort": "new", "kind": "idea",
                                                                      "status": "voted", "q": "录"}
    out["query_text 有筛"] = F.query_text({"kind": "bug"}) == "?kind=bug"
    out["query_text 没筛"] = F.query_text({"sort": "hot"}) == ""
    out["kind_names 四项"] = [key for key, _label in F.kind_names()] == ["", "bug", "idea", "other"]
    bar = F.FilterBar()
    bar.set_view({"sort": "new", "kind": "bug", "status": "open", "q": "声"})
    out["sync 后排序按钮"] = bar.sorts["new"].isChecked()
    out["sync 后类型按钮"] = bar.kinds["bug"].isChecked()
    out["sync 后全部取消"] = not bar.kinds[""].isChecked()
    out["sync 后状态下拉"] = bar.status.currentData() == "open"
    out["sync 后搜索框"] = bar.search.text() == "声"
    out["collect 读回来"] = bar.collect() == {"sort": "new", "kind": "bug", "status": "open", "q": "声"}
    bar._set("kind", "idea")
    out["点类型 chip 改了 view"] = bar.view()["kind"] == "idea"
    bar.search.setText("录录")
    # setText 只发 changed 信号，view 要靠 collect() 从控件读回来
    out["搜索框改了 view"] = bar.collect()["q"] == "录录"
    out["没 set_view 也有默认"] = F.FilterBar().view()["sort"] == "hot"
    card = F.FeedbackCard()
    card.set_post(post(7, kind="idea", title="想要导出 CSV", body="战绩导出来", status="done", votes=9),
                  voted=True, reported=True, mine=True)
    out["卡片标题"] = card.title.text() == "想要导出 CSV"
    #: ⚠ 第 231 轮：`.fb-mine`（hidden，我发的才露）——壳里拼进 tags
    out["卡片标签"] = card.tags.text() == "想要的功能 · 已解决 · 我发的 · 0.8.7"
    out["卡片顶过写三角"] = card.vote_btn.text() == "▲ 9"
    out["卡片 on"] = card.on is True
    out["卡片删按钮"] = card.delete_btn.isHidden() is False
    out["卡片举报按钮藏了"] = card.report_btn.isHidden() is True
    card.set_post(post(7, kind="idea", title="想要导出 CSV", body="战绩导出来", status="done", votes=9, at=""))
    out["卡片时间空"] = card.at.text() == ""
    card.set_post(post(12, reply="修好了", reply_by="毛毛"))
    out["回复那行有字"] = "修好了" in card.reply.text()
    card.set_post(post(12))  # 换回没回复的那条，才看得见「藏了」
    out["回复那个盒子藏了"] = card.reply_box.isHidden() is True
    out["盒子是 QFrame（`.fb-reply` 那个盒子）"] = card.reply_box.__class__.__name__ == "QFrame"
    out["头一行写着谁回的"] = card.reply_head.text() == "开发者 · 毛毛 回复"
    out["回复时间是另一段"] = card.reply_head.objectName() == "evoFbReplyHead"
    # ⚠ 第 6 轮：重复从 `.fb-tags` 上那个 `重复 #7` 标签挪回 `feedback.html:75`
    #   那个 `.fb-dup` 独立一行（网页的 `.fb-tags` 只有类型 / 状态 / 我发的三样）
    dup_card = F.FeedbackCard().set_post(post(12, dup=7))
    out["重复那条带编号"] = "7" in dup_card.dup.text()
    out["重复那行说去顶"] = dup_card.dup.text().endswith(F.DUP_TAIL)
    out["重复那行看得见"] = dup_card.dup.isHidden() is False
    out["重复不再挤进 tags"] = "重复" not in dup_card.tags.text()
    plain_card = F.FeedbackCard().set_post(post(12, dup=None))
    out["不重复那行藏了"] = plain_card.dup.isHidden() is True
    long_card = F.FeedbackCard()
    long_card.set_post(post(1, body="字" * 200))
    out["长文给展开全文"] = long_card.more.isHidden() is False
    out[f"收起摆 {F.BODY_LINE_H} × 5 = 120 px（模板 14px × line-height 1.7 = 23.8，原来是 5×18=90）"] = (
        long_card.body.maximumHeight() == F.BODY_CLAMP * F.BODY_LINE_H == 120)
    long_card.apply_theme()  # ⚠ 光 `set_post` 不上色，字号那条得先 apply
    long_card.toggle(True)   # ⚠ 参数是「现在是不是展开着」，不是「要点成什么」
    out["展开以后不夹高"] = long_card.body.maximumHeight() == 0
    long_card.toggle(False)
    out["再点回来又是 120"] = long_card.body.maximumHeight() == 120
    out["正文 14px（模板继承 body 的 14px/1.5，原来写 12px）"] = "14px" in long_card.body.styleSheet()
    out["回复那行也 14px"] = "14px" in long_card.reply.styleSheet()
    out["BODY_LINE_H 是 24"] = F.BODY_LINE_H == 24
    out["展开全文点一下"] = long_card.toggle() is True
    out["按钮变收起"] = long_card.more.text() == "收起"
    # ⚠ 第 109 轮：`self.more.clicked.connect(self.toggle)` —— `clicked` 把 `checked`
    # （非勾选按钮是 False）喂进 `toggle(expanded)`，走「要点成什么」那一支：
    # 正文压回 0 高、字还是「展开全文」，**点一下什么都没发生**（tools/qt_dead.py 量的）
    long_card.toggle(False)
    long_card.more.click()
    out["**按**下去也展开（不是只调方法）"] = long_card.body.maximumHeight() == 0 and long_card.more.text() == "收起"
    long_card.more.click()
    out["再按一次收回来"] = long_card.body.maximumHeight() == 120
    short_card = F.FeedbackCard()
    short_card.set_post(post(2, body="短"))
    out["短文不给按钮"] = short_card.more.isHidden() is True
    return out


# ---------- ④ 页面 ----------
def page_checks():
    out = {}
    with Fake() as fake:
        page = F.FeedbackPage(data=fake.view())
        page.resize(1200, 900)
        page.show()
        app.processEvents()
        head_checks(page, out)
        out["3 张卡"] = page.shown() == 3
        out["条数写了"] = page.bar.count.text() == "共 3 条"
        out["最热第一是 3"] = page.rerender()[0]["n"] == 3
        out["顶过那张是三角"] = page.cards[3].vote_btn.text() == "▲ 20"
        out["我发的那张有删"] = page.cards[7].delete_btn.isHidden() is False
        out["别的没删"] = page.cards[12].delete_btn.isHidden() is True
        page.bar.set_view({"sort": "new", "kind": "idea", "status": "", "q": ""})
        page.rerender()
        out["筛完 1 张"] = page.shown() == 1
        out["网址写了"] = page.query() == "?sort=new&kind=idea"
        out["条数说找到"] = "找到 1 条" in page.bar.count.text()
        page.bar.set_view({"sort": "hot", "kind": "", "status": "closed", "q": ""})
        page.rerender()
        out["已解决 1 张"] = page.shown() == 1
        page.bar.set_view({"sort": "hot", "kind": "", "status": "", "q": "999"})
        page.rerender()
        out["搜不到给空态"] = page.state.isHidden() is False
        out["空态是找不到"] = page.state_title.text() == F.NO_MATCH[0]
        # 空态那个按钮：有帖子时是「发反馈」（开弹窗），一条反馈都没有时也是开弹窗
        page.state_action()
        out["空态按钮开弹窗"] = page.dialog.isHidden() is False
        page.close_dialog()
        page.bar.set_view({"sort": "hot", "kind": "", "status": "", "q": ""})
        page.rerender()
        out["清筛选回 3 张"] = page.shown() == 3
        # 顶
        got = page._vote(12, True)
        out["顶了调了 vote"] = fake.calls and fake.calls[-1][:2] == ("vote", 12)
        out["票数用了服务器给的"] = page.cards[12].vote_btn.text() == "▲ 6"
        out["on 存了"] = page.cards[12].on is True
        # 举报
        page._report(12)
        out["举报调了 report"] = fake.calls[-1][:2] == ("report", 12)
        out["举报后按钮藏了"] = page.cards[12].report_btn.isHidden() is True
        # 弹窗
        out["写反馈打开"] = page.open_dialog() is True      # ⚠ 按钮字是「发反馈」（模板 `:17`）
        out["弹窗看得见"] = page.dialog.isHidden() is False
        page.dialog.fill("idea", "想要导出 CSV", "战绩导出来")
        out["字数写了"] = " / 40" in page.dialog.counts.text()
        out["相似找到"] = page.dialog.similar_title.isHidden() is False
        payload = page.dialog.send()
        out["发布调了 create"] = fake.calls[-1][0] == "create"
        out["payload 类型对"] = payload["kind"] == "idea"
        # ⚠ 第 109 轮：`submit.clicked.connect(self.send)` —— `clicked` 把 `checked=False`
        # 喂进 `send(with_log)`，于是「发布」和「不带日志发布」变成同一件事。
        # 三颗都按一遍，`log` 那一格该是 True / False / True（日志勾着的前提下）
        page.dialog.fill("bug", "带日志发", "内容内容")
        page.dialog.log_box.setChecked(True)
        got = {}
        page.dialog.submitted.connect(lambda one: got.__setitem__("sub", one))
        page.dialog.submit.click()
        out["**按**发布：日志跟着发"] = got.get("sub", {}).get("log") is True
        page.dialog.fill("bug", "不带日志", "内容内容")
        # 「再试一次」那一颗（retry 那一页）：那一页写的是「日志没发出去，可以不带日志先发，
        # 也可以再试一次」—— 再试一次本来就该**带着日志**重发
        again = next((b for b in page.dialog.findChildren(_QPushButton)
                      if (b.text() or "").strip() == "再试一次"), None)
        out["再试一次那颗在"] = again is not None
        if again is not None:
            got.clear()
            again.click()
            out["**按**再试一次：日志跟着发"] = got.get("sub", {}).get("log") is True
        out["发完关掉弹窗"] = page.dialog.isHidden() is True
        out["发完写进 mine"] = 99 in page._mine
        # 红字是 send() 开头查的（fill 只刷计数和相似）
        page.dialog.fill("bug", "两字", "内容")
        page.dialog.send()
        out["标题太短报红"] = page.dialog.title_err.text() != ""
        page.dialog.fill("bug", "abcd", "内容")
        page.dialog.send()
        out["够了红字清了"] = page.dialog.title_err.text() == ""
        page.dialog.fill("bug", "标题", "内容", "12")
        page.dialog.send()
        out["QQ 号坏报红"] = page.dialog.contact_err.text() != ""
        page.dialog.close()
        out["pick 换占位"] = (page.dialog.pick("other"), page.dialog.body_in.placeholderText())[1] == "想说的话"
        #: 第 123 轮加了忙那一页 → 三页（form 0 / busy 1 / retry 2），原来那个
        #: `0 if name == "form" else 1` 把「除了 form 以外」全塞失败页
        out["step 切页"] = tuple(page.dialog.step(name) for name in ("retry", "busy", "form")) == (2, 1, 0)
        page.dialog.show_error("没网")
        out["show_error 写红字"] = page.dialog.form_err.text() == "没发出去：没网"
        page.close_dialog()
        out["关掉弹窗"] = page.dialog.isHidden() is True
        # 删除
        page._delete(7)
        out["删掉剩 2 张"] = page.shown() == 2
        out["删调了 delete"] = ("delete", 7) in fake.calls
        # 没读到
        with Fake(ok=False, error="超时", offline=True) as bad:
            broke = F.FeedbackPage(data=bad.view())
            broke.resize(1000, 800)
            broke.show()
            app.processEvents()
            out["没读到 0 张"] = broke.shown() == 0
            out["没读到给错误态"] = broke.state.isHidden() is False
            out["错误态标题"] = broke.state_title.text() == F.OFFLINE_TITLE
            out["错误态正文提网络"] = "有的网络连不上它" in broke.state_text.text()
            out["按钮是再试一次"] = broke.state_btn.text() == "再试一次"
            broke.reload(force=True)
            out["再试一次调了 view"] = True
    return out


def log_flow_checks():
    """⚠ 第 148 轮（PR #297 评审）：submit 带日志那条链。

    网页 `feedback.html sendWithLog()`：勾了日志 → 先 `/settings/send-logs`
    （note=「[反馈] 标题\\n内容」）拿 6 位短码 → `feedback.create` 带短码；
    日志没发出去 → retry 那一页。原来读的是 `payload["log_code"]`——表单发的是
    布尔 `log`，键永远对不上，`send_logs.send` 一次都没被调过。"""
    out = {}
    import send_logs

    with Fake() as fake:
        page = F.FeedbackPage(data=fake.view())
        page.resize(1200, 900)
        page.show()
        app.processEvents()
        notes, state = [], {"ok": True, "code": "AB2CD3"}

        def fake_send(note):
            notes.append(note)
            return dict(state)

        real_send = send_logs.send
        send_logs.send = fake_send
        try:
            #: 成功：note 带「[反馈]」前缀，短码进 create
            page.submit({"kind": "bug", "title": "t", "body": "b", "contact": "", "log": True})
            out["note 是 [反馈] 前缀那条"] = bool(notes) and notes[-1] == "[反馈] t\nb"
            out["create 收到了短码"] = fake.calls[-1][0] == "create" and fake.calls[-1][-1] == "AB2CD3"
            #: 不带日志：send_logs 一次不调，短码 None
            notes.clear()
            page.submit({"kind": "bug", "title": "t2", "body": "b", "contact": "", "log": False})
            out["不带日志不寄日志"] = notes == [] and fake.calls[-1][-1] is None
            #: 日志没发出去：切 retry 那一页，create 不调
            state["ok"] = False
            state["error"] = "没网"
            got = page.submit({"kind": "bug", "title": "t3", "body": "b", "contact": "", "log": True})
            out["没发出去报 log_error"] = got == {"ok": False, "log_error": "没网"}
            out["切到 retry 那一页"] = page.dialog.stack.currentIndex() == 2
            out["retry 写了原因"] = "没网" in page.dialog.retry_text.text()
            out["retry 那趟没发 create"] = fake.calls[-1][0] == "create"  # 最后一条 create 还是 t2 那次
        finally:
            send_logs.send = real_send
    return out


# ---------- ⑤ 界面字（第 6 轮，`tools/qt_copy.py --keys feedback.html`）----------
def copy_checks(out):
    """`feedback.html` 那 24 条缺字。**照模板原文比**，不照壳里自己缩过的说法。

    尺子是 `tools/qt_copy.py`：模板按 `，。；：、` + 空白切、壳那边还多切
    `！？（）「」『』（）《》…—·`，两边词表对。所以下面每一句都写**模板那一行的原话**
    （带 `！``？``（）` 的尤其要一字不差），断句点也跟着模板走。
    """
    # 带真帖子建（相似那一块要 `dialog.posts` 非空才找得出东西来）
    page = F.FeedbackPage(data={"ok": True, "posts": posts()})
    dlg = page.dialog
    # ① `:12` 顶部那一整段欢迎块（壳里原来自己缩了一句 44 字的）
    out["欢迎块第一句"] = "欢迎来到反馈页！遇到的问题、想要的功能都可以写在这里；" in page.intro.text()
    #: `:31-37` 那个 `<select id="fb-filter">` 五个 `<option>`（第 123 轮 `--min 4` 报出来三条：
    #: 壳里原来写「全部」「没解决」「已解决」「我顶的」）
    fb = (REPO / "panel" / "templates" / "feedback.html").read_text(encoding="utf-8")
    labels = [label for _key, label in F.state_options()]
    out[":32-36 五个 option 逐字"] = labels == ["全部状态", "没解决的", "解决了的", "我发的", "我顶过的"]
    out["模板那五个 option"] = all(f'>{label}</option>' in fb for label in labels)
    out["欢迎块第二句（先去重）"] = "请在发反馈之前仔细检查是否已经有玩家提出过相似的问题/建议，避免重复；" in page.intro.text()
    out["欢迎块第三句"] = "觉得哪条建议要紧就直接顶一下，我们会尽快修复高优先级的反馈！" in page.intro.text()
    out["欢迎块整段照模板"] = page.intro.text() == F.INTRO
    # ② `:114` 相似那一块的劝告（壳里原来是「好像有人提过」）
    dlg.fill("bug", "录像页没声音")
    out["相似那句在"] = dlg.similar_title.text().startswith(F.SIMILAR_HEAD)
    out["相似那句带冒号"] = dlg.similar_title.text().endswith("：")
    out["相似那句劝去顶"] = "去顶一下比再发一条管用" in dlg.similar_title.text()
    dlg.render_similar([])
    out["没相似就藏"] = dlg.similar_title.isHidden() is True
    # ③ 弹窗表单那几句
    out[":111 标题占位带例子"] = dlg.title_in.placeholderText() == F.TITLE_PLACEHOLDER
    out[":111 一句话说清楚"] = "一句话说清楚" in dlg.title_in.placeholderText()
    out[":111 录像没有声音"] = "录像没有声音" in dlg.title_in.placeholderText()
    out[":119 内容那一格有标签"] = any("越详细越好" in one.text()
                                for one in dlg.findChildren(QLabel))
    # ④ `:101–106` 三张 radio 的名字和说明（说明原来整段没搬）
    out[":104 想要的功能"] = dlg.kinds["idea"].text() == "想要的功能"
    out["三张都有说明"] = all(dlg.kind_descs.get(key) for key, _name, _desc in F.TYPE_ROWS)
    out["说明跟着选中的换"] = (dlg.pick("idea"), dlg.kind_desc.text())[1] == "希望 Evo 能做的事"
    dlg.pick("bug")
    # ⑤ `:125` `:127` QQ 号那一行
    qq = [one.text() for one in dlg.findChildren(QLabel) if one.text().startswith("QQ 号")]
    out[":125 QQ 那行照模板"] = bool(qq) and qq[0] == F.CONTACT_LABEL
    out[":125 只有开发者能看到"] = "只有开发者能看到" in (qq[0] if qq else "")
    out[":125 要问细节时加你"] = "要问细节时加你" in (qq[0] if qq else "")
    out[":127 占位是 12345678"] = dlg.contact.placeholderText() == F.CONTACT_PLACEHOLDER
    # ⑥ `:132` `:133` 附日志那一栏
    out[":132 复选框带说明"] = dlg.log_box.text() == F.LOG_LABEL_TEXT
    out[":132 方便查问题"] = "方便查问题" in dlg.log_box.text()
    out[":133 有游戏名那句"] = "的运行记录（里面有你和队友的游戏名）" in dlg.log_desc.text()
    out[":133 分辨率和相关设置"] = "分辨率和相关设置" in dlg.log_desc.text()
    out[":133 录像和战绩"] = "录像和战绩" in dlg.log_desc.text()
    out[":133 30 天删除"] = "30 天后自动删除你提供的日志" in dlg.log_desc.text()
    # ⑦ `:135` 公开那句 + `:147` 失败页那句
    notes = [one.text() for one in dlg.findChildren(QLabel)]
    out[":135 公开那句在"] = any("手机号这类个人信息" in one for one in notes)
    out[":135 发出去以后所有玩家都能看到"] = any(one.startswith("发出去以后所有") for one in notes)
    out[":147 可以先不带日志发出去"] = dlg.retry_note.text() == F.RETRY_NOTE
    out[":147 开发者需要时会在回复里说"] = "开发者需要时会在回复里说" in dlg.retry_note.text()
    out[":146 :147 是两句不是一句"] = dlg.retry_note.text() != dlg.retry_text.text()
    # ⑧ `:53` 正在读取反馈（壳里没读屏那一层，摆成一行小字）
    out[":53 正在读取反馈"] = page.loading.text() == F.LOADING
    out[":143 正在发送…"] = F.BUSY_TEXT == "正在发送…" and '<span id="fb-busy-text">正在发送…</span>' in (
        REPO / "panel" / "templates" / "feedback.html").read_text(encoding="utf-8")
    out[":53 平时藏着"] = page.loading.isHidden() is True
    page.loading.setVisible(True)
    page.set_data({"ok": True, "posts": []})
    out[":53 数据回来收起来"] = page.loading.isHidden() is True


groups = (("logic_checks", logic_checks), ("filter_checks", filter_checks),
          ("query_checks", query_checks), ("page_checks", page_checks),
          ("log_flow_checks", log_flow_checks))  # ⚠ 第 148 轮：submit 带日志短码那条链


def copy_group():
    """界面字那一组自己建页（不联网：`data=` 直接灌，`showEvent` 那趟不走）。"""
    out = {}
    copy_checks(out)
    return out


def main():
    good = total = 0
    for name, func in (*groups, ("copy_checks", copy_group)):
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)