# -*- coding: utf-8 -*-
"""微信小程序那块的测试（第 34 轮）。

单独跑：python tests/test_qt_cloud.py
四组：view_checks / step_checks 纯逻辑 + card_checks / dialog_checks 控件。
`BOUND` 绑着（带 3 局 2 次大厅读数 + `old_count` 4 → 那个补问块）、`GUEST` 没绑、`DEMO` 演示数据、
`FAIL` 上次同步炸了。
"""

import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtcloud"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_cloud as K  # noqa: E402

app = QApplication.instance() or QApplication([])

GUEST = {"bound": False, "bound_at": None, "demo": False, "old_count": 0}
BOUND = {"bound": True, "bound_at": "2026-11-11 20:30",
         "last": {"ok": True, "matches": 3, "lobby": 2, "at": "2026-12-18 23:00"},
         "old": None, "old_count": 4, "demo": False}
DEMO = {"bound": False, "demo": True, "old_count": 0}
FAIL = {"bound": True, "bound_at": "2026-11-11 20:30",
        "last": {"ok": False, "error": "403", "at": "2026-12-18 23:00"}, "old": None, "old_count": 0}
ANSWERED = {**BOUND, "old": True}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① view ----------
def view_checks():
    out = {}
    out["when 三种"] = (K.when("2026-12-18 23:00"), K.when(""), K.when(None)) == ("2026-12-18 23:00", "", "")
    out["last_text 好"] = K.last_text(BOUND["last"]) == "上次同步：2026-12-18 23:00，传了 3 局、2 次大厅读数"
    out["last_text 只局"] = K.last_text({"ok": True, "matches": 5, "at": "12-18"}) == "上次同步：12-18，传了 5 局"
    out["last_text 只大厅"] = K.last_text({"ok": True, "lobby": 2, "at": "12-18"}) == "上次同步：12-18，传了 2 次大厅读数"
    out["last_text 没的"] = K.last_text({"ok": True, "at": "12-18"}) == "上次同步：12-18，没有新的数据"
    out["last_text 炸了"] = K.last_text(FAIL["last"]) == "上次同步：2026-12-18 23:00，没传上（403），会自动再试"
    out["last_text None"] = K.last_text(None) == "上次同步：，没传上（None），会自动再试"
    v = K.cloud_view(BOUND)
    out["view 那些键"] = (v["bound"], v["bound_text"], v["last_failed"], v["old_count"]) == \
                   (True, "2026-11-11 20:30", False, 4)
    out["view last_text"] = v["last_text"] == K.last_text(BOUND["last"])
    out["view mini"] = v["mini_name"] == K.MINI_NAME
    out["view 传 demo"] = K.cloud_view(GUEST, demo=True)["demo"] is True
    out["view status 里带"] = K.cloud_view({**GUEST, "demo": True})["demo"] is True
    out["view 空的"] = K.cloud_view()["bound"] is False and K.cloud_view()["mini_name"] == K.MINI_NAME
    out["view 传 last_text"] = K.cloud_view(BOUND, demo=False)["last_text"] != ""
    out["name_text"] = "派圈助手" in K.name_text(v) and "随时查看并且分享" in K.name_text(v)
    out["bound_name_text"] = K.bound_name_text(v).startswith("绑定于 2026-11-11 20:30")
    out["demo_note"] = K.demo_note() == "现在看的是演示数据，不能绑定"
    out["can_bind 三种"] = (K.can_bind(K.cloud_view(GUEST)), K.can_bind(K.cloud_view(DEMO)), K.can_bind(v)) == \
                    (True, False, True)
    out["can_bind None"] = K.can_bind(None) is True
    out["ask_old 要问"] = K.ask_old(v) is True
    out["ask_old 答过"] = K.ask_old(K.cloud_view(ANSWERED)) is False
    out["ask_old 没数"] = K.ask_old({**BOUND, "old_count": 0}) is False
    out["ask_old 空"] = K.ask_old({}) is False
    out["bound_text 传进去的"] = K.cloud_view(BOUND, bound_text="上个月")["bound_text"] == "上个月"
    out["POLL 2 秒"] = K.POLL_MS == 2000
    out["EXPIRE 5 分"] = K.EXPIRE_SECONDS == 300
    out["REUSE 60"] = K.REUSE_LEFT == 60
    out["mini_name"] = K.mini_name() == "派圈助手"
    out["live_view 不炸"] = isinstance(K.live_view(), dict)
    out["status_of 不炸"] = isinstance(K.status_of(), dict)
    out["sync_now 不炸"] = isinstance(K.sync_now(), bool)
    out["answer_old 不炸"] = isinstance(K.answer_old(True), bool)
    out["do_unbind 不炸"] = isinstance(K.do_unbind(), bool)
    out["check_bind 不炸"] = isinstance(K.check_bind(), dict)
    out["start_bind 不炸"] = isinstance(K.start_bind(), dict)
    return out


# ---------- ② 四个 step ----------
def step_checks():
    out = {}
    out["四步"] = K.step_names() == ["qr", "expired", "old", "done"]
    out["按钮那张表"] = {name: K.step_actions(name) for name in K.STEPS} == {
        "qr": [], "expired": ["retry"], "old": ["old-no", "old-yes"], "done": ["done"]}
    out["不认的那步"] = K.step_actions("zz") == []
    out["四个 action"] = [K.action_text(key) for key in K.action_keys()] == ["重新获取", "只传以后的", "也传上去", "好的"]
    out["action_text 原样"] = K.action_text("zz") == "zz"
    out["step_ok 两个"] = (K.step_ok("old"), K.step_ok("done"), K.step_ok("qr")) == (True, True, False)
    out["倒计时 三种"] = (K.countdown_text(300), K.countdown_text(271), K.countdown_text(0)) == ("5:00", "4:31", "0:00")
    out["倒计时负的"] = K.countdown_text(-5) == "0:00"
    out["countdown_label"] = K.countdown_label().format(clock="5:00") == "等待扫码 · 5:00 内有效"
    out["expired 那句"] = "5 分钟" in K.expired_text() and "重新获取" in K.expired_text()
    out["done 那句"] = K.done_text() == "之后每局结束后会自动同步，在小程序「派圈助手」里就能看到。"
    out["done 那句带名"] = "别的" in K.done_text({"mini_name": "别的"})
    #: ⚠ 第 118 轮照 `_cloud.html:86` 对：尾巴是「以后也可以在账户页的**这一块**回答」
    #: （壳里以前自己编了「这一栏」，第 56 类）
    out["old 那句"] = K.old_text(4) == "绑定前记录的 4 局要不要也传上去？回答之前只传绑定以后的对局，以后也可以在账户页的这一块回答。"
    out["old 那句 0"] = K.old_text(0).startswith("绑定前记录的 0 局")
    out["取消那个字"] = K.CANCEL_TEXT == "取消"
    out["绑定成功那句"] = K.STEP_OK_TEXT == "绑定成功"
    out["两套 kind"] = (K.howto_kind(True), K.howto_kind(False)) == ("wxcode", "qr")
    out["wxcode 两句"] = K.howto_lines("wxcode") == ["打开微信，点右上角的“+”→“扫一扫”",
                                                   "扫上面的小程序码，在打开的页面里点“绑定”"]
    out["qr 两句带名"] = K.howto_lines("qr") == ["在微信里打开小程序「派圈助手」", "在“我的”里点“扫码绑定”，扫上面的二维码"]
    out["qr 那句换名"] = K.howto_lines("qr", {"mini_name": "别的"})[0].endswith("「别的」")
    out["警告只有 qr 有"] = (K.howto_warn("qr"), K.howto_warn("wxcode")) == (K.HOWTO_WARN, "")
    got = K.howto_of()
    out["howto_of 两套"] = (list(got), len(got["wxcode"]["lines"]), len(got["qr"]["lines"])) == (["wxcode", "qr"], 2, 2)
    out["标题跟着码换"] = (K.qr_title("wxcode"), K.qr_title("qr")) == ("绑定微信", "在「派圈助手」里扫码绑定")
    out["标题 qr 带名"] = K.qr_title("qr", {"mini_name": "派圈"}) == "在「派圈」里扫码绑定"
    out["check 没绑"] = K.check_result({"bound": False, "old_count": 3})["step"] is None
    out["check 有旧局"] = K.check_result({"bound": True, "old_count": 4})["step"] == "old"
    out["check 没旧局"] = K.check_result({"bound": True, "old_count": 0})["step"] == "done"
    out["check 空"] = K.check_result({})["step"] is None
    got = K.bind_result({"ok": True, "image": "abc", "expires_in": 299})
    out["bind 有 image"] = (got["kind"], got["expires_in"], got["error"]) == ("wxcode", 299, "")
    got = K.bind_result({"ok": True, "svg": "<svg/>"})
    out["bind 只有 svg"] = got["kind"] == "qr"
    got = K.bind_result({"ok": False, "error": "现在看的是演示数据，不能绑定"})
    out["bind 炸了"] = (got["error"], got["expires_in"]) == ("现在看的是演示数据，不能绑定", 0)
    out["bind 空"] = K.bind_result({})["kind"] == ""
    out["reusable 够"] = K.reusable(120, True, {"code": "x"}) is True
    out["reusable 剩太少"] = K.reusable(30, True, {"code": "x"}) is False
    out["reusable 换库"] = K.reusable(120, False, {"code": "x"}) is False
    out["reusable 没码"] = K.reusable(120, True, None) is False
    out["bind_error 演示"] = K.bind_error_text(demo=True) == K.demo_note()
    out["bind_error 那句"] = K.bind_error_text(False, "码池空了") == "码池空了"
    out["unbind 三句"] = K.unbind_texts() == {"title": "解绑微信？", "button": "解绑",
                                             "desc": K.UNBIND_DESC}
    out["unbind desc 说云端"] = "云端" in K.UNBIND_DESC and "不能恢复" in K.UNBIND_DESC
    out["SYNC 那个字"] = K.SYNC_TEXT == "立即同步"
    return out


# ---------- ③ 卡片 ----------
def card_checks():
    out = {}
    card = K.CloudCard(view=K.cloud_view(BOUND))
    card.resize(440, 210)
    card.show()
    app.processEvents()
    out["已绑那态显"] = not card.host.isHidden()
    out["guest 藏"] = card.guest.isHidden()
    out["bound()"] = card.bound() is True
    out["名字"] = card.host_name.text() == "已绑定微信"
    out["那句"] = card.host_desc.text().startswith("绑定于 2026-11-11 20:30")
    out["last 那句"] = card.last_text() == K.last_text(BOUND["last"])
    out["last 显"] = not card.last.isHidden()
    out["补问块显"] = not card.old_box.isHidden()
    out["补问那句"] = card.old_name.text() == "绑定前记录的 4 局要不要也传上去？"
    out["两个按钮"] = (card.old_no.text(), card.old_yes.text()) == ("只传以后的", "也传上去")
    out["立即同步"] = card.sync_button.text() == "立即同步"
    out["解绑那个"] = card.unbind_button.text() == "解绑…"
    out["view() 那些"] = card.view()["bound"] is True
    answered = []
    card.answered.connect(lambda upload: answered.append(upload))
    card.old_yes.click()
    out["点也传上去"] = answered == [True]
    card.old_no.click()
    out["点只传以后的"] = answered == [True, False]
    sync = []
    card.asked_sync.connect(lambda: sync.append("sync"))
    card.asked_bind.emit()
    card.sync_button.click()
    out["sync 发了"] = sync == ["sync"]
    unbind = []
    card.asked_unbind.connect(lambda: unbind.append("unbind"))
    card.unbind_button.click()
    out["unbind 发了"] = unbind == ["unbind"]
    card.ask(upload=False)
    out["ask() 发了"] = answered == [True, False, False]
    card.set_view(K.cloud_view(ANSWERED))
    out["答过了 → 补问藏"] = card.old_box.isHidden()
    card.set_view(K.cloud_view(FAIL))
    out["炸了那次 last"] = card.last.text() == K.last_text(FAIL["last"])
    guest = K.CloudCard(view=K.cloud_view(GUEST))
    guest.resize(440, 170)
    guest.show()
    app.processEvents()
    out["没绑 → guest 显"] = not guest.guest.isHidden() and guest.host.isHidden()
    out["那句"] = guest.guest_desc.text() == K.name_text(K.cloud_view(GUEST))
    out["演示那句藏"] = guest.guest_demo.isHidden()
    out["绑定键可点"] = guest.bind_button.isEnabled()
    demo = K.CloudCard(view=K.cloud_view(DEMO))
    demo.resize(440, 170)
    demo.show()
    app.processEvents()
    out["演示 → 那句显"] = not demo.guest_demo.isHidden()
    out["绑定键 disabled"] = not demo.bind_button.isEnabled()
    out["set_view None 不炸"] = card.set_view() is not None
    out["apply_theme 不炸"] = card.apply_theme() is card
    out["cloud_card 给一份"] = K.cloud_card() is not None
    out["attach 塞得进"] = K.attach_cloud(card) is not None
    out["_cloud 存了"] = card._cloud is not None
    out["attach 非 QWidget 不炸"] = K.attach_cloud(None) is not None
    return out


# ---------- ④ 两个对话框 ----------
def dialog_checks():
    out = {}
    dialog = K.BindDialog(view=K.cloud_view(BOUND))
    dialog.resize(340, 470)
    dialog.show()
    app.processEvents()
    out["初始 qr"] = dialog.step() == K.STEP_QR
    out["标题"] = dialog.title.text() == K.TITLE_WXCODE
    out["kind"] = dialog.kind() == "wxcode"
    out["qr 那步没 action"] = dialog.visible_actions() == []
    out["expired 藏"] = dialog.expired_text_label.isHidden()
    out["old 藏"] = dialog.old_text_label.isHidden()
    out["done 藏"] = dialog.done_text_label.isHidden()
    out["error 藏"] = dialog.error.isHidden()
    out["取消在"] = dialog.cancel_button.text() == "取消"
    out["四个 action 都建了"] = sorted(dialog.actions) == sorted(K.ACTION_ORDER)
    dialog.feed_check({"bound": True, "old_count": 4})
    out["绑好有旧局 → old"] = dialog.step() == K.STEP_OLD
    out["显那两个"] = dialog.visible_actions() == ["old-no", "old-yes"]
    out["qr 藏了"] = dialog.qr_box.isHidden()
    out["old 那句"] = dialog.old_text_label.text() == K.old_text(4)
    dialog.feed_check({"bound": True, "old_count": 0})
    out["没旧局 → done"] = dialog.step() == K.STEP_DONE
    out["显好的"] = dialog.visible_actions() == ["done"]
    dialog.feed_check({"bound": False})
    out["还没绑 → 步不变"] = dialog.step() == K.STEP_DONE
    dialog.set_step("qr")
    dialog.feed_bind({"ok": True, "image": "x", "code": "AB", "expires_in": 299})
    out["有 image → wxcode"] = dialog.kind() == "wxcode"
    out["标题回绑定微信"] = dialog.title.text() == K.TITLE_WXCODE
    out["警告不显"] = dialog.warn.isHidden()
    dialog.feed_bind({"ok": True, "svg": "<svg/>", "code": "AB", "expires_in": 271})
    out["只有 svg → qr"] = dialog.kind() == "qr"
    out["标题跟着换"] = dialog.title.text() == K.qr_title("qr")
    out["警告显"] = not dialog.warn.isHidden()
    dialog.feed_bind({"ok": False, "error": "码池空了"})
    out["炸了 → error"] = dialog.error.text() == "码池空了"
    out["retry 显了"] = "retry" in dialog.visible_actions()
    out["say 一句"] = dialog.say("正在生成") == "正在生成" and dialog.status.text() == "正在生成"
    out["old_count 记了"] = dialog.old_count() == 0  # 最后那次 feed_check 回 old_count 0
    dialog.set_step("qr")
    dialog.start()
    out["start → 300"] = dialog.left() == 300
    out["tick 没走字"] = dialog.wait.text() == ""
    dialog._on_tick()
    out["tick 一下"] = dialog.left() == 299 and dialog.wait.text() == "等待扫码 · 4:59 内有效"
    for _ in range(299):
        dialog._on_tick()
    out["拨到 0 → expired"] = dialog.step() == K.STEP_EXPIRED
    out["显 retry"] = dialog.visible_actions() == ["retry"]
    out["stop 了"] = dialog.left() == 0
    dialog.set_step("qr")
    out["answer True"] = dialog.answer(True) is True
    #: ⚠ 第 413 轮（Relogys review 5057307419）：`answer()` 原来 `return bool(upload)`——
    #: 点 `old-no`（upload=False）恒返回 False → `answer_with_error` 恒触发红字，
    #: `old-yes` 失败反而静默。改成直接用 `answer_old()` 的返回值（True=传成功/False=异常）。
    #: offscreen 里 `choose_old(False)` 也成功 → `answer(False)` 现在返回 True。
    out["answer False"] = dialog.answer(False) is True
    out["answer 记进 view"] = dialog._view["old"] is False
    dialog.act("old-yes")
    out["act old-yes"] = dialog._view["old"] is True
    dialog.act("zz")
    out["act 不认"] = dialog.act("zz") is None
    out["set_step 不认"] = dialog.set_step("zz") == K.STEP_QR
    out["apply_theme 不炸"] = dialog.apply_theme() is dialog
    out["open_bind 给一份"] = K.open_bind(None, K.cloud_view(BOUND)).step() == K.STEP_QR
    out["open_bind 带 image"] = K.open_bind(None, K.cloud_view(BOUND), image=1).step() == K.STEP_QR

    # ⚠ 第 108 轮那一组：`ok` 那一格、SVG 那一支、`_on_poll` 真去问、`answer()` 真写进去
    got = K.bind_result({"ok": True, "image": None, "svg": "<svg/>", "code": "ABC", "expires_in": 300})
    out["bind_result ok 那一支"] = got["kind"] == "qr" and got["svg"] == "<svg/>" and got["expires_in"] == 300
    out["bind_result 没 ok 就算失败"] = K.bind_result({"code": "ABC"})["kind"] == ""
    import cloud_sync
    real_bind = cloud_sync.start_bind
    cloud_sync.start_bind = lambda _p=None: (_ for _ in ()).throw(RuntimeError("没网"))
    try:
        live = K.start_bind(db_path="__nope__.db")
    finally:
        cloud_sync.start_bind = real_bind
    out["start_bind 炸了那一支"] = live["ok"] is False and live["error"] == "没网"
    out["炸了那四个格子也在"] = live["image"] == "" and live["svg"] == "" and live["code"] == "" \
        and live["expires_in"] == 0
    pix = K.svg_pixmap('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 37 37">'
                       '<rect width="37" height="37" fill="#fff"/><path d="M4,4h1v1h-1z" fill="#000"/></svg>')
    out["svg_pixmap 画得出来"] = pix is not None and pix.width() == 232 and pix.height() == 232
    out["svg_pixmap 空的"] = K.svg_pixmap("") is None and K.svg_pixmap("{[") is None
    d2 = K.BindDialog(None, K.cloud_view(BOUND), svg='<svg xmlns="http://www.w3.org/2000/svg" '
                                                      'viewBox="0 0 37 37"><rect width="37" height="37" '
                                                      'fill="#fff"/></svg>', db_path="__nope__.db")
    d2.feed_bind({"ok": True, "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 37 37">'
                                     '<rect width="37" height="37" fill="#fff"/></svg>'})
    out["feed_bind 画 svg"] = d2.qr.pixmap() is not None and not d2.qr.pixmap().isNull()
    out["_db 收下了"] = d2._db == "__nope__.db"
    # `_on_poll`：只在二维码那一屏问；没绑上不动，绑上了切 step
    calls = []
    d2._poll_real = K.check_bind
    d3 = K.BindDialog(None, K.cloud_view(BOUND))
    d3.start()
    calls.clear()
    K.check_bind = lambda _p=None: calls.append(_p) or {"bound": False}
    d3._on_poll()
    out["poll 问了"] = len(calls) == 1
    out["没绑上不动"] = d3.step() == K.STEP_QR
    K.check_bind = lambda _p=None: {"bound": True, "old_count": 3}
    d3._on_poll()
    out["绑上了问一次就停"] = d3.left() == 300 and calls == [None]
    K.check_bind = d2._poll_real
    n_calls = len(calls)
    d3.set_step(K.STEP_EXPIRED)
    d3._on_poll()
    out["poll 过期那屏不问"] = len(calls) == n_calls and d3.step() == K.STEP_EXPIRED
    out["feed_check 回 old_count"] = K.feed_check(d3, {"bound": True, "old_count": 3})["old_count"] == 3

    # ⚠ `live_view()` 原来走 `panel_cloud.view()`，那个第一句读 `current_app.config["DB"]`
    # —— 壳里没有 app context 就抛，外面那个 except 吞掉 → 永远「没绑定」那一份
    import cloud_sync as _cs
    real_status = _cs.status
    _cs.status = lambda _p=None: {"bound": True, "bound_at": "2026-12-20 09:30", "old": False, "old_count": 0,
                                  "last": {"ok": True, "matches": 3, "lobby": 5, "at": "2026-12-21 08:00"}}
    try:
        got = K.live_view(db_path=r"C:\x\evo.db")
    finally:
        _cs.status = real_status
    out["live_view 不靠 Flask"] = got["bound"] is True and got["bound_text"] == "2026-12-20 09:30"
    out["live_view 上次同步"] = got["last_text"] == "上次同步：2026-12-21 08:00，传了 3 局、5 次大厅读数"
    out["live_view 那把名字"] = got["mini_name"] == K.MINI_NAME
    unbind = K.UnbindDialog()
    unbind.resize(390, 230)
    unbind.show()
    app.processEvents()
    out["解绑标题"] = unbind.title.text() == "解绑微信？"
    out["解绑 desc"] = unbind.desc.text() == K.UNBIND_DESC
    out["解绑那个键"] = unbind.ok_button.text() == "解绑"
    out["取消在"] = unbind.cancel_button.text() == "取消"
    confirmed = []
    unbind.confirmed.connect(lambda: confirmed.append(True))
    unbind.ok_button.click()
    out["confirmed 发了"] = confirmed == [True]
    out["confirm() 回 True"] = unbind.confirm() is True
    out["texts()"] = unbind.texts()["title"] == "解绑微信？"
    out["apply_theme 不炸"] = unbind.apply_theme() is unbind
    return out


groups = (("view_checks", view_checks), ("step_checks", step_checks),
          ("card_checks", card_checks), ("dialog_checks", dialog_checks))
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
