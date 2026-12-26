# -*- coding: utf-8 -*-
"""启动项那页的测试（第 38 轮）。

单独跑：python tests/test_qt_launch.py
四组：logic_checks 纯逻辑 + field_checks 左边那些项 + cmd_checks 那个框 + dialog_checks 两个弹窗。
"""

import json
import os
import pathlib
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtlaunch"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QFrame, QLabel  # noqa: E402

import qt_launch as L  # noqa: E402

app = QApplication.instance() or QApplication([])

FIELDS = [{"key": "n", "label": "帧数", "min": 30, "max": 500, "default": 144}]
KNOWN = {"fps": {"id": "fps", "label": "锁帧", "args": "+cl_fpsmax_target", "fields": FIELDS}}
ITEM = {"id": "fps", "label": "锁帧", "args": "+cl_fpsmax_target", "note": "大厅也锁", "fields": FIELDS}
TIPS = [{"id": 3, "args": "-high", "effect": "进程优先级高", "up": 1, "down": 0, "vote": "1", "by": 9},
        {"id": 4, "args": "-nojoy", "effect": "手柄不启用", "by": 8}]
ME = {"id": 9}


def import_checks():
    """「导入已有启动项」那一格 + 右栏「贴到哪儿」（第 113 轮抓图抓出来的两块）。"""
    import qt_tools

    real = L.pick_path
    try:
        tmp = tempfile.mkdtemp()
        L.pick_path = lambda: pathlib.Path(tmp) / "launch_pick_test.json"
        page = qt_tools.ToolsLaunchPage()
        page.resize(1000, 900)
        page.show()
        for _ in range(200):
            QApplication.processEvents()
        lp = page.page
        out = {}
        out["19 项都建了"] = len(lp._entries) == 19
        card = lp.import_row()
        out["导入那格有"] = card is not None and card.width() > 0
        out["占位符那句"] = lp.import_edit.placeholderText() == L.IMPORT_PLACEHOLDER
        out["状态一开始是空"] = lp.import_status.text() == ""
        out["撤销一开始藏"] = not lp.import_undo.isVisible()
        out["空的那句"] = lp.import_line("") == L.ERR_IMPORT_EMPTY
        out["空报过了"] = lp.import_status.text() == L.ERR_IMPORT_EMPTY
        got = lp.import_line("+fps_max 144 +cl_showfps 1")
        out["导入一句"] = got == "已导入 1 项。"
        out["勾上了"] = lp.picked_ids() == ["showfps"]
        out["拼出来对"] = lp.command() == "+cl_showfps 1"
        out["撤销露出来"] = lp.import_undo.isVisible()
        out["撤销回到空"] = lp._undo_import() == 0 and lp.picked_ids() == []
        out["数字那项"] = lp.import_line("-w 2560 -h 1440 +fps_max 0")[0] == "已"
        out["分辨率拼对"] = lp.command() == "+fps_max 0 -w 2560 -h 1440"
        out["占位符都换了"] = "{" not in lp.command()
        out["认不出的整行"] = lp.import_line("别处看到的 -preload") == L.IMPORT_EXTRA
        out["整行进了自己加"] = lp.cmd.extra.text() == "别处看到的 -preload"
        out["拼出来就是那一行"] = lp.command() == "别处看到的 -preload"
        where = page.findChildren(QLabel)
        out["贴到哪儿有"] = any(label.text() == L.WHERE_TITLE for label in where)
        out["两行都在"] = sum(1 for label in where if label.text() in ("Steam", "EA App")) == 2
        out["清单那句"] = any("库 → 右键 Apex Legends" in label.text() for label in where)
        # ⚠ 第 113 轮抓图抓出来的：`.lo-layout` 是 `minmax(0, 1fr) 320px` 左右两栏，
        # 壳里以前一列摞下来（整页 1775 高、右边一整条全空）
        out["左右两栏"] = page.width() > 900 and any(
            w.width() == 320 for w in page.findChildren(QFrame) if w.objectName() == "evoLoBasket")
        out["右栏那块有"] = any(w.objectName() == "evoLoBasket" for w in page.findChildren(QFrame))
        # 这一组跑在前面那串导入之后（`lp` 里已经勾着一项）—— 数的是**当时的**
        _before = lp.basket_title.text()
        out["已选那句有数"] = _before.startswith("已选 ") and _before.endswith(" 项")
        _got = lp.import_line("+fps_uncap")
        out["导入后标题跟着变"] = lp.basket_title.text() == f"已选 {lp.cmd.count_number()} 项"
        out["撤销那颗露了"] = lp.import_undo.isVisible()
        out["撤销那颗有字"] = lp.import_undo.text() == L.IMPORT_UNDO
        out["撤销回去"] = (lp._undo_import(), lp.basket_title.text())[1] ==             f"已选 {lp.cmd.count_number()} 项"
    finally:
        L.pick_path = real
    return out


def parse_checks():
    out = {}
    """`parse_launch()`（第 113 轮：`_tools_launch_pick_script.html:149` 那个 `parseLaunch` 的壳里版）。"""
    import launch_options

    entries = [(g, s, item) for g, s, item in launch_options.entries()]
    got = L.parse_launch("+fps_max 144 +cl_showfps 1", entries)
    out["认出来两项"] = got["on"] == ["fps_cap", "showfps"]
    out["数字按项收"] = got["fields"].get("fps_cap", {}).get("fps") == 144
    out["没有多余的"] = got["extra"] == ""
    got2 = L.parse_launch("+gfx_nvnUseLowLatency 1 +cl_is_softened_locale 1 +miles_language japanese", entries)
    out["三项都认"] = len(got2["on"]) == 3
    got3 = L.parse_launch("别处看到的 -preload", entries)
    out["认不出的整行留自己加"] = got3["on"] == [] and got3["extra"] == "别处看到的 -preload"
    got4 = L.parse_launch("+window -noborder", entries)
    out["同组重复整行留"] = got4["on"] == [] and got4["extra"] == "+window -noborder"
    out["引号没闭合算 None"] = L.parse_launch('+a "b c', entries) is None
    out["空的认零项"] = L.parse_launch("", entries)["on"] == []
    out["长参数优先"] = L.parse_launch("+cl_showpos 1", entries)["on"] == ["showpos"]
    return out


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    out["is_args 三个"] = L.is_args("+cl_xxx 1") and L.is_args("-width 1920") and L.is_args("+1")
    out["is_args 坏的三个"] = not L.is_args("bad") and not L.is_args("") and not L.is_args("+a-")
    out["args_error"] = L.args_error("bad") == L.ARGS_HINT
    out["args_error 好"] = L.args_error("+a 1") == ""
    out["args_chars_ok"] = L.args_chars_ok("+a 1") is True
    out["args_chars_ok 尖括号"] = L.args_chars_ok("<b>") is False
    out["args_chars_ok 空"] = L.args_chars_ok("") is True
    out["clean_words"] = L.clean_words("  +cl_x   1 ") == "+cl_x 1"
    out["clean_words 空"] = L.clean_words(None) == ""
    ok = json.dumps([{"id": "fps", "values": {"n": "144"}}])
    bad_id = json.dumps([{"id": "zz"}])
    bad_num = json.dumps([{"id": "fps", "values": {"n": "x"}}])
    out["items_payload 好"] = L.items_payload(ok, KNOWN) == [{"id": "fps", "values": {"n": 144}}]
    out["items_payload 坏 id"] = L.items_payload(bad_id, KNOWN) is None
    out["items_payload 坏数字"] = L.items_payload(bad_num, KNOWN) is None
    out["items_payload 空"] = L.items_payload("[]", KNOWN) is None
    out["items_payload 坏 JSON"] = L.items_payload("{", KNOWN) is None
    out["items_payload None"] = L.items_payload(None, KNOWN) is None
    out["labels_of"] = L.labels_of([KNOWN["fps"]]) == {"fps": {"label": "锁帧", "args": "+cl_fpsmax_target",
                                                              "keys": ["n"]}}
    out["field_value 好"] = L.field_value("144", FIELDS[0]) == (True, 144, "")
    out["field_value 空"] = L.field_value("", FIELDS[0]) == (False, None, "帧数要填")
    out["field_value 小"] = L.field_value("10", FIELDS[0]) == (False, 10, "至少 30")
    out["field_value 大"] = L.field_value("600", FIELDS[0]) == (False, 600, "最多 500")
    out["field_value 非数"] = L.field_value("x", FIELDS[0]) == (False, None, "要填整数")
    out["item_ready"] = L.item_ready({"values": {"n": "144"}, "fields": FIELDS}) is True
    out["item_ready 没填"] = L.item_ready({"values": {"n": "9"}, "fields": FIELDS}) is False
    out["cmd_line 全"] = L.cmd_line(["fps", "res"], {"fps": {"args": "+f 144"},
                                                     "res": {"args": "-w 1920"}}, [{"args": "+c 1"}], "Dx12") == \
                    "+f 144 -w 1920 +c 1 Dx12"
    out["cmd_line 空"] = L.cmd_line([], {}, [], "") == ""
    got = L.pick_group({"a": {"set": "win"}, "b": {"set": "win"}}, "c", "win")
    out["pick_group"] = (got[1], list(got[0])) == ("b", ["c"])
    out["pick_group 无 set"] = L.pick_group({"a": {"set": ""}}, "b", "win")[1] is None
    out["toggle_pick"] = L.toggle_pick({"a": 1}, "a", True) == ({}, True)
    out["count_text"] = L.count_text({"a": 1, "b": 2}, [{"args": "+x"}], "Dx12") == 4
    out["count_text 空"] = L.count_text({}, [], "") == 0
    out["launch_state 坏"] = L.launch_state("{") == {"picked": {}, "extra": "", "tips": []}
    out["launch_state 空"] = L.launch_state(None)["picked"] == {}
    got = L.launch_state('{"picked":{"a":1},"extra":"Dx12","tips":[{"id":3,"args":"+c 1"},"x"]}')
    out["launch_state 好"] = got["picked"] == {"a": 1} and got["extra"] == "Dx12"
    out["tips 补形"] = got["tips"][1] == {"args": "x"}
    out["dump_state 那些"] = sorted(L.dump_state(got)) == ["extra", "picked", "tips"]
    out["state_tips_args"] = L.state_tips_args({"tips": [{"args": "+a"}, {}]}) == ["+a"]
    out["share_part 三个"] = (L.share_part(False, False), L.share_part(True, False), L.share_part(True, True)) == \
                        ("signed-out", "empty", "ready")
    out["tip_part 两个"] = (L.tip_part(False), L.tip_part(True)) == ("signed-out", "ready")
    out["name_error 长"] = L.name_error("x" * 41, 40) == "方案名最多 40 个字"
    out["name_error 黑名单"] = L.name_error("开发者", 40, ["开发者", "策划"]) == "这个名字不能用了"
    out["name_error 好"] = L.name_error("好") == ""
    out["name_error 空"] = L.name_error("   ") == ""
    out["name_len_text"] = L.name_len_text("abc", 40) == "3/40"
    out["name_left"] = L.name_left("abc", 40) == 37
    out["name_left 超长"] = L.name_left("x" * 50, 40) == 0
    out["submit_error 空"] = L.submit_error("", "x") == L.ERR_EMPTY
    out["submit_error 坏 args"] = L.submit_error("bad", "xxxx") == L.ARGS_HINT
    out["submit_error 短"] = L.submit_error("+a 1", "xx") == "效果说明至少 4 个字"
    out["submit_error 好"] = L.submit_error("+a 1", "大厅里不锁帧") == ""
    out["submit_error 自定义"] = L.submit_error("+a 1", "短", 6) == "效果说明至少 6 个字"
    out["vote_value 三个"] = [L.vote_value(x) for x in ("1", "-1", "0")] == ["1", "-1", "0"]
    out["vote_value 坏"] = L.vote_value("7") is None
    out["next_vote"] = (L.next_vote("1", "1"), L.next_vote("1", "-1"), L.next_vote("0", "1")) == (0, -1, 1)
    out["can_vote"] = (L.can_vote(TIPS[0], ME), L.can_vote(TIPS[1], ME)) == (True, False)
    out["can_vote 没登录"] = L.can_vote(TIPS[0], None) is False
    out["can_delete"] = (L.can_delete(TIPS[0], ME), L.can_delete(TIPS[1], ME)) == (True, False)
    out["vote_text"] = L.vote_text(12, 3) == "👍 12  👎 3"
    out["preset_name 署名"] = L.preset_name({"id": 7, "signed": True}, "老王") == "老王 的方案"
    out["preset_name 匿名"] = L.preset_name({"id": 7}, "老王") == "方案 #7"
    out["preset_name 审过"] = L.preset_name({"id": 7, "name": "好方案"}) == "好方案"
    out["is_approved"] = (L.is_approved({"name": "x"}), L.is_approved({"name": ""})) == (True, False)
    got = L.tip_texts()
    out["tip_texts 那些"] = (got["title"], got["go"], got["args_hint"]) == (L.TIP_TITLE, "投稿", L.ARGS_HINT)
    out["tip_texts per"] = "3 条" in L.tip_texts(per=3)["desc"]
    got = L.share_texts([1, 2, 3], 40, "老王")
    out["share_texts chips"] = got["chips"] == "分享这些（共 3 项）"
    #: ⚠ 第 123 轮：模板 `_tools_launch_dialogs.html:38` 署名那句 `.choice-desc` 是
    #: 「显示你的 Evo 账户昵称「老王」」—— 以前壳里只塞了昵称本身（`--min 4` 那条 `账户昵称` 就是它）
    out["share_texts 签名 desc"] = got["signed_desc"] == ["不显示你是谁", "显示你的 Evo 账户昵称「老王」"]
    out["limits 六个"] = L.limits() == {"per": 10, "tips": 3, "name_max": 40, "args_max": 120, "effect_max": 120,
                                        "effect_min": 4}
    out["真取不炸"] = isinstance(L.live_presets(), list) and isinstance(L.live_tips(), list)
    out["真取 投稿"] = L.live_submit_tip("", "") is None
    out["真取 投票"] = L.live_vote_tip(999, 1) is None
    out["真取 删"] = L.live_delete_tip(999) in (False, True)
    out["真取 entries"] = L.live_presets_of() is not None
    return out


# ---------- ② 左边那些项 ----------
def field_checks():
    out = {}
    field = L.FieldRow(field=FIELDS[0])
    field.resize(220, 28)
    field.show()
    app.processEvents()
    out["key"] = field.key() == "n"
    out["值"] = field.value() == "144"
    out["ok"] = field.ok() is True
    out["err 空"] = field.error() == ""
    out["标签"] = field.label.text() == "帧数"
    out["单位藏"] = field.unit.isHidden()
    field.set_value("10")
    out["10 → 不 ok"] = field.ok() is False and field.error() == "至少 30"
    out["err 显"] = not field.err.isHidden()
    field.set_value("400")
    out["400 → ok"] = field.ok() is True and field.error() == ""
    out["err 藏回来"] = field.err.isHidden()
    field.grab()
    out["画了"] = field.grab().width() == 220
    out["apply_theme 不炸"] = field.apply_theme() is field
    out["objectName"] = field.objectName() == "evoLoField"
    item = L.LaunchItem(one=ITEM, group="性能")
    item.resize(340, 110)
    item.show()
    app.processEvents()
    out["id"] = item.id() == "fps"
    out["args"] = item.args_text() == "+cl_fpsmax_target"
    out["有 fields"] = item.has_fields() is True
    out["ready"] = item.ready() is True
    # ⚠ 第 113 轮：`line()` 原来是 `args` 后面**再空格接**那几格。
    # `ITEM` 的 `args` 是 `+cl_fpsmax_target`（占位符在**别的项**里，真清单的
    # `+fps_max {fps}` 那种）—— 没占位符就照旧接在后面；有占位符就换掉（不重复）
    out["line 接在 args 后面"] = item.line() == "+cl_fpsmax_target 144"
    _tpl = L.LaunchItem(one={"id": "res", "label": "分辨率", "args": "-w {w} -h {h}",
                             "fields": FIELDS}, group="画面")
    _tpl.fields[list(FIELDS)[0]["key"]].set_value(2560)
    # `FIELDS` 的 key 是 `n`、`args` 写的是 `{w}` → 换不上，照「没写占位符的那些项」接在后面
    out["line 换占位符"] = "2560" in _tpl.line()
    out["line 不重复数字"] = _tpl.line().count("2560") == 1
    out["line 就 args"] = _tpl.line() == "-w {w} -h {h} 2560"
    out["note 显"] = not item.note.isHidden()
    out["没 picked"] = item.picked_on() is False
    asked = []
    item.picked.connect(lambda data: asked.append(data))
    item.pick.click()
    out["点 → on"] = item.picked_on() is True
    out["信号一个"] = len(asked) == 1 and asked[0]["id"] == "fps" and asked[0]["on"] is True
    out["信号带 set"] = asked[0]["set"] == "性能"
    out["塞回去"] = item.set_picked(False) is False
    out["塞回去没再发"] = len(asked) == 1
    item.set_picked(True)
    out["塞成 on"] = item.picked_on() is True
    item.fields["n"].set_value("5")
    out["数字坏了 → 不 ready"] = item.ready() is False
    plain = L.LaunchItem(one={"id": "x", "label": "无视频", "args": "+x"})
    plain.resize(340, 60)
    plain.show()
    app.processEvents()
    out["没 fields"] = plain.has_fields() is False and plain.ready() is True
    out["没 note"] = plain.note.isHidden()
    out["line 就 args"] = plain.line() == "+x"
    out["fields_box 里 1 个"] = len(item.fields) == 1
    out["apply_theme 不炸"] = item.apply_theme() is item
    out["objectName"] = item.objectName() == "evoLoItem"
    return out


# ---------- ③ 右边那个框 ----------
def cmd_checks():
    out = {}
    box = L.CmdBox(order=["fps", "res"])
    box.resize(580, 170)
    box.show()
    app.processEvents()
    out["数 0"] = box.count_number() == 0
    out["命令空"] = box.command() == ""
    out["标题"] = box.title.text() == "启动项"
    out["warn 藏"] = box.warn.isHidden()
    box.set_chosen({"fps": {"args": "+f 144"}, "res": {"args": "-w 1920 -h 1080"}})
    out["选两个 → 数 2"] = box.count_number() == 2
    out["拼起来"] = box.command() == "+f 144 -w 1920 -h 1080"
    out["add_tip → 3"] = box.add_tip("+custom 1") == 1 and box.count_number() == 3  # 返回的是非官方那条数
    out["非官方接在后面"] = box.command().endswith("+f 144 -w 1920 -h 1080 +custom 1")
    out["同一个不重复"] = box.add_tip("+custom 1") == 1 and box.count_number() == 3
    box.extra.setText("Dx12")
    out["自己加 → 4"] = box.count_number() == 4
    out["最后一段"] = box.command().endswith("Dx12")
    got = []
    box.copied.connect(lambda text: got.append(text))
    box.copy.clicked.emit()
    out["copied 发了"] = got == [box.command()]
    out["set_command"] = box.set_command("-novid") == "-novid"
    out["复制那个小按钮"] = box.copy.text() == "复制"
    box.grab()
    out["画了"] = box.grab().width() == 580
    out["apply_theme 不炸"] = box.apply_theme() is box
    out["objectName"] = box.objectName() == "evoLoCmd"
    tips = L.TipsList(tips=TIPS, me=ME)
    tips.resize(600, 100)
    tips.show()
    app.processEvents()
    out["两行"] = tips.count() == 2
    out["args 两个"] = tips.args_list() == ["-high", "-nojoy"]
    row = tips.rows[0]
    out["row0 赞"] = row.up.label.text() == "👍 1"
    out["row0 踩"] = row.down.label.text() == "👎 0"
    out["row0 能投"] = L.can_vote(TIPS[0], ME) is True
    out["row0 有删键"] = row.kill is not None
    out["row1 没删键"] = tips.rows[1].kill is None
    out["row0 能点"] = L.can_vote(TIPS[0], ME) is True
    out["再点取消"] = row.vote("1") == 0
    out["换赞"] = row.vote("-1") == -1
    out["tip_id"] = row.tip_id() == 3
    out["args_text"] = row.args_text() == "-high"
    picked = []
    row.picked.connect(lambda text: picked.append(text))
    row.go.clicked.emit()
    out["装进框发了"] = picked == ["-high"]
    voted = []
    row.voted.connect(lambda value: voted.append(value))
    row.up.clicked.emit()
    out["voted 发了"] = len(voted) == 1
    removed = []
    row.deleted.connect(lambda tid: removed.append(tid))
    row.kill.clicked.emit()
    out["deleted 发了"] = removed == [3]
    tips.set_tips(TIPS[:1], ME)
    out["换一行"] = tips.count() == 1
    tips.grab()
    out["画了"] = tips.grab().width() == 600
    out["apply_theme 不炸"] = tips.apply_theme() is tips
    out["objectName"] = tips.objectName() == "evoLoTips"
    out["空"] = L.TipsList(tips=[], me=ME).count() == 0
    #: ⚠ 第 124 轮：`:56` 那个 `#lo-tips-mine` 的 `<h3>`「我投稿的 N」
    out["④ 我投稿的标题在"] = tips.mine.text() == "我投稿的"
    out["④ 那个标题有 objectName"] = tips.mine.objectName() == "evoLoTipsMine"
    return out


# ---------- ④ 两个弹窗 ----------
def dialog_checks():
    out = {}
    dialog = L.ShareDialog(items=[{"id": "fps", "values": {"n": 144}}], nickname="老王", name_max=40,
                           blocked=["开发者"])
    dialog.resize(440, 400)
    dialog.show()
    app.processEvents()
    out["标题"] = dialog.title.text() == "分享我的方案"
    out["part ready"] = dialog.part() == "ready"
    out["数 1"] = dialog.count() == 1
    out["chips"] = dialog.chips_label.text() == "分享这些（共 1 项）"
    out["chips 内容"] = dialog.chips.text() == "fps"
    out["name_max"] = dialog.name.maxLength() == 40
    out["len 那句"] = dialog.name_len.text() == "0/40"
    out["hint 显"] = not dialog.hint.isHidden()
    out["默认匿名"] = dialog.signed() == "0"
    dialog.set_signed_in(False)
    out["没登录"] = dialog.part() == "signed-out"
    dialog.set_signed_in(True)
    out["登录回来"] = dialog.part() == "ready"
    dialog.yes.setChecked(True)
    out["署名"] = dialog.signed() == "1"
    dialog.anon.setChecked(True)
    out["切回匿名"] = dialog.signed() == "0" and not dialog.yes.isChecked()
    dialog.name.setText("abc")
    out["len 跟着"] = dialog.name_len.text() == "3/40"
    got = dialog.submit()
    out["提交那些"] = (got["name"], got["signed"], len(got["items"])) == ("abc", False, 1)
    sent = []
    dialog.submitted.connect(lambda payload: sent.append(payload["name"]))
    dialog.submit()
    out["submitted 发了"] = sent == ["abc"]
    dialog.name.setText("开发者")
    out["黑名单名"] = dialog.submit() == "这个名字不能用了"
    out["err 显"] = not dialog.err.isHidden()
    dialog.name.setText("好方案")
    dialog.submit()
    out["err 藏回来"] = dialog.err.isHidden()
    dialog.set_items([])
    out["空 items → empty"] = dialog.part() == "empty"
    out["空 → 数 0"] = dialog.count() == 0
    dialog.set_items([{"id": "fps"}], "老李", 30)
    out["换 items"] = dialog.count() == 1 and dialog.name.maxLength() == 30
    out["label 跟着"] = "30 个字" in dialog.name_label.text()
    dialog.grab()
    # ⚠ 第 109 轮：`DIALOG_WIDTH` 那一档（网页 `.lo-share-dialog` 560），原来写死 440
    out["画了"] = dialog.grab().width() == 560
    out["apply_theme 不炸"] = dialog.apply_theme() is dialog
    out["objectName"] = dialog.objectName() == "evoLoShareDialog"
    tip = L.TipDialog(signed_in=True, effect_min=4, per=3)
    tip.resize(440, 380)
    tip.show()
    app.processEvents()
    out["标题"] = tip.title.text() == "投稿启动项"
    out["part ready"] = tip.part() == "ready"
    out["desc 带条数"] = "3 条" in tip.desc.text()
    out["args_max"] = tip.args.maxLength() == 120
    out["args_len"] = tip.args_len.text() == "0/120"
    out["args_hint 显"] = not tip.args_hint.isHidden()
    out["提交空"] = tip.submit() == "启动项和效果说明都要写"
    tip.args.setText("+cl_x 1")
    tip.effect.setText("大厅里不锁帧")
    out["len 跟着"] = tip.args_len.text() == "7/120"
    out["填好 → 提交"] = tip.submit() == {"args": "+cl_x 1", "effect": "大厅里不锁帧"}
    tip.args.setText("bad")
    out["坏 args"] = tip.submit() == L.ARGS_HINT
    tip.args.setText("+cl_x 1")
    tip.effect.setText("短")
    out["短 effect"] = tip.submit() == "效果说明至少 4 个字"
    tip.effect.setText("压掉   多余的   空白")
    out["压空白"] = tip.submit()["effect"] == "压掉 多余的 空白"
    sent = []
    tip.submitted.connect(lambda payload: sent.append(payload["args"]))
    tip.submit()
    out["submitted 发了"] = sent == ["+cl_x 1"]
    tip.set_signed_in(False)
    out["没登录"] = tip.part() == "signed-out"
    tip.set_signed_in(True)
    out["登录回来"] = tip.part() == "ready"
    tip.set_sizes(60, 40, 5)
    out["换上限"] = tip.args.maxLength() == 60 and tip.effect.maxLength() == 40
    out["desc 跟着"] = "5 条" in tip.desc.text()
    tip.grab()
    out["画了"] = tip.grab().width() == 520  # 同上（`.dialog` 那一档 520）
    out["apply_theme 不炸"] = tip.apply_theme() is tip
    out["objectName"] = tip.objectName() == "evoLoTipDialog"
    page = L.LaunchPage(groups=[("性能", "性能", [("g", "性能", ITEM)])], order=["fps"], tips=TIPS, me=ME)
    page.resize(780, 660)
    page.show()
    app.processEvents()
    out["tab mine"] = page.tab() == "mine"
    out["一项"] = page.count() == 1
    out["问过 False"] = page.asked_once() is False
    out["非官方两行"] = page.tips.count() == 2
    asked = []
    page.asked_copy.connect(lambda key: asked.append(key))
    page.set_tab("copy")
    out["切 copy"] = page.tab() == "copy"
    out["问一次"] = asked == ["copy"]
    page.set_tab("mine")
    page.set_tab("copy")
    out["再切不问"] = len(asked) == 1
    out["坏 tab 回 mine"] = (page.set_tab("zz"), page.tab())[1] == "mine"
    page.set_tab("mine")
    #: 第 139 轮键盘对账：`_tools_launch_copy_script.html:55-57` 页签上 ←/→ 换
    from PySide6.QtCore import QEvent as _QE, Qt as _Qt
    from PySide6.QtGui import QKeyEvent as _KE

    def arrow(key, btn):
        QApplication.sendEvent(page.tab_buttons[btn], _KE(_QE.KeyPress, key, _Qt.KeyboardModifier.NoModifier, ""))
        app.processEvents()

    arrow(_Qt.Key.Key_Right, "mine")
    out["→ 换到 copy"] = page.tab() == "copy"
    arrow(_Qt.Key.Key_Left, "copy")
    out["← 回 mine"] = page.tab() == "mine"
    arrow(_Qt.Key.Key_Right, "mine")
    page.set_tab("mine")
    out["item(id)"] = page.item("fps") is not None and page.item("zz") is None
    out["命令"] = page.command() == ""
    shared = []
    page.asked_share.connect(lambda: shared.append("share"))
    page.share_button.clicked.emit()
    out["asked_share"] = shared == ["share"]
    tipped = []
    page.asked_tip.connect(lambda: tipped.append("tip"))
    page.tip_button.clicked.emit()
    out["asked_tip"] = tipped == ["tip"]
    out["给一份"] = L.launch_page(groups=[], order=[], tips=[], me=ME) is not None
    out["attach 不炸"] = L.attach_launch(page, groups=[], order=[], tips=[], me=ME) is not None
    out["_launch 存了"] = page._launch is not None
    out["attach 非 QWidget"] = L.attach_launch(None) is not None
    out["apply_theme 不炸"] = page.apply_theme() is page
    out["objectName"] = page.objectName() == "evoLoPage"
    return out


GROUP2 = [("性能", "性能", [("g", "性能", ITEM)])]
ORDER2 = ["fps"]


def store_checks():
    """第 108 轮：网页那份记在 `localStorage["evo-launch"]`，第 82 轮换页的时候整块没接上 ——
    `LaunchPage` 只把 `_chosen` 记在内存里，重启就没了。现在读写 `launch_pick.json`。"""
    import json
    import tempfile
    from pathlib import Path

    out = {}
    tmp = tempfile.mkdtemp()
    real = L.pick_path
    L.pick_path = lambda: Path(tmp) / L.LAUNCH_FILE
    try:
        page = L.LaunchPage(groups=GROUP2, order=ORDER2)
        out["空的读得动"] = L.load_launch() == {"picked": {}, "extra": "", "tips": []}
        page._item_picked({"id": "fps", "args": "+fps_max {fps}", "set": "性能", "on": True})
        out["勾了"] = page.picked_ids() == ["fps"]
        out["存进去了"] = L.save_launch({"picked": page._chosen, "extra": "abc", "tips": [{"args": "-noui"}]})
        path = L.pick_path()
        got = json.loads(path.read_text(encoding="utf-8"))
        out["文件是那个形状"] = got["picked"] == {"fps": {"args": "+fps_max {fps}", "set": "性能"}}
        out["extra 和 tips 也在"] = got["extra"] == "abc" and got["tips"] == [{"args": "-noui"}]
        # 「重启」：再建一页
        again = L.LaunchPage(groups=GROUP2, order=ORDER2)
        out["重开勾回来了"] = again.picked_ids() == ["fps"]
        out["_chosen 也摆回去了"] = again._chosen == page._chosen
        out["自己加那一格"] = again.cmd.extra.text() == "abc"
        out["非官方那几行"] = again.tips.args_list() == ["-noui"]
        # 老形状（第 82 轮之前 `qt_tools.save_pick` 写的）：`picked` 是列表不是 dict
        path.write_text('{"picked": ["fps"], "values": {"fps": 240}}', encoding="utf-8")
        old3 = L.LaunchPage(groups=GROUP2, order=ORDER2)
        out["老形状不炸"] = old3.picked_ids() == [] and old3.cmd.extra.text() == ""
        # 坏文件
        path.write_text("{[", encoding="utf-8")
        out["坏文件不炸"] = L.load_launch() == {"picked": {}, "extra": "", "tips": []}
        # 拿掉一项
        again._item_picked({"id": "fps", "set": "性能", "on": False})
        out["拿掉一项"] = again.picked_ids() == []
        path.write_text('{"picked": {"fps": {"args": "x", "set": "性能"}}}', encoding="utf-8")
        out["没 extra 那一格"] = L.LaunchPage(groups=GROUP2, order=ORDER2).cmd.extra.text() == ""
        out["LAUNCH_FILE"] = L.LAUNCH_FILE == "launch_pick.json"
        # ⚠ 第 119 轮：抄作业一栏顶上那条说明（`_tools_launch_copy.html:7`），之前壳里整个没有
        out["抄作业栏顶上的说明"] = page.copy_note.text() == L.COPY_NOTE \
            and page.copy_note.text().startswith("别的玩家分享的方案：")
        #: ---------- 第 124 轮：三个标题壳里整个没有 ----------
        out["④ 抄作业栏顶上「我分享的」= :19"] = page.copy_mine.text() == "我分享的"
        out["④ 那个标题有 objectName"] = page.copy_mine.objectName() == "evoLoMineTitle"
        out["④ 页脚那句 .lo-credit = tools_launch.html:62"] = page.credit.text() == "整理的版本，感谢"
        out["④ 三个常量进 __all__"] = all(one in L.__all__ for one in ("SHARE_MINE", "TIPS_MINE",
                                                                  "CREDIT_TAIL"))

        # ⚠ `ShareDialog._refresh()` 原来把 `{id: values}` 塞给 `cmd_line()`，
        # 预览那一格打的是 `{'fps': '144'}` 这种字典字面量（`cmd_line` 要的是 `{id: {"args"}}`）
        entries = [ITEM]
        line, order = L.share_chosen([{"id": "fps", "values": {"fps": 144}}], entries)
        out["share_chosen 拼对"] = line == "+cl_fpsmax_target +fps 144" and order == ["fps"]
        out["share_chosen 没值"] = L.share_chosen([{"id": "fps", "values": {}}], entries)[0] == "+cl_fpsmax_target"
        out["share_chosen 清单里没有"] = L.share_chosen([{"id": "zzz", "values": {}}])[0] == "zzz"
        out["share_chosen 空的"] = L.share_chosen([]) == ("", [])
        out["share_chosen 坏的一项"] = L.share_chosen([{}, None, {"id": ""}], entries)[0] == ""
        dlg = L.ShareDialog(None, items=[{"id": "fps", "values": {"fps": 144}}], signed_in=True, nickname="YM")
        # ⚠ 真清单里没有 id 是 `fps` 的项（真 id 是 `fps_cap`、args 是 `+fps_max {fps}`），
        # 所以这一条只卡「拼出来的是命令行、不是字典字面量」—— 别绑死清单
        out["弹窗那一格不是字典"] = "{" not in dlg.cmd.text() and "+fps 144" in dlg.cmd.text()
        #: ⚠ 第 123 轮：`_tools_launch_dialogs.html:32-38` 两个 `.choice` 各带一句 `.choice-desc`
        #: （「不显示你是谁」/「显示你的 Evo 账户昵称「YM」」）。以前壳里两句都没画
        out[":38 两句 choice-desc 都画了"] = (dlg.yes_desc.text() == "显示你的 Evo 账户昵称「YM」"
                                       and dlg.anon_desc.text() == "不显示你是谁")
        out["part ready"] = dlg.part() == "ready"
        out["chips 念 id"] = dlg.chips.text() == "fps"
        dlg2 = L.ShareDialog(None, items=[], signed_in=True, nickname="")
        #: ⚠ 第 123 轮：这一条原来插在 `dlg2` 建出来**上面三行** →
        #: `UnboundLocalError: cannot access local variable 'dlg2'`。
        #: 形状是 `run_all.py --one test_qt_launch` **exit 1 但一条 ❌ 都没有** ——
        #: 四组各报「71/71 通过」「53/53 通过」全绿，栈在 `import_module` 那一步才炸。
        #: ⇒ `--one` exit 1 而 ❌ 数为 0 的时候，先看栈尾（跟铁律 19「`main()` 要回真值」
        #: 是同一族：**组红了但一个 ❌ 都没打**）
        out[":33 昵称那一句跟着昵称走"] = dlg2.yes_desc.text() == "显示你的 Evo 账户昵称"
        out["没选那 part 是 empty"] = dlg2.part() == "empty"
        dlg3 = L.ShareDialog(None, items=[], signed_in=False, nickname="")
        out["没登录那 part 是 signed-out"] = dlg3.part() == "signed-out"
        tip = L.TipDialog(None, signed_in=True)
        out["投稿 ready"] = tip.part() == "ready"
        tip.args.setText("+cl_showpos 1")
        tip.effect.setText("进游戏看坐标，不用猜自己站哪")
        out["投稿交得出去"] = tip.submit().get("args") == "+cl_showpos 1"
    finally:
        L.pick_path = real
    return out
    return out


def steam_checks():
    """第 115 轮：`tools_launch.html:64-72` 那个读 Steam 的框 + `_tools_launch_mine.html:54-86` 那五处。"""
    out = {}
    import qt_tools

    real = L.pick_path
    tmp = tempfile.mkdtemp()
    L.pick_path = lambda: pathlib.Path(tmp) / "launch_pick_steam.json"
    #: ⚠ 不能 `show()` —— `ToolsLaunchPage` 建完会 `QTimer.singleShot(0)` 那一支
    #: 联网问「抄作业」，offscreen 下没网就是**冻在那儿**（`community._call` 是同步 HTTP）。
    #: `import_checks` 那一组也是 `show()`，它没炸是因为它后面 200 次 `processEvents`
    #: 刚好把那一发喂过去了；这一组只 `processEvents()` 20 次就撞上
    L.live_presets = lambda *a, **k: []
    L.live_tips = lambda *a, **k: []
    try:
        page = qt_tools.ToolsLaunchPage()
        page.resize(1000, 900)
        for _ in range(20):
            app.processEvents()
    finally:
        L.pick_path = real
    #: `ToolsLaunchPage.page` 才是 `qt_launch.LaunchPage`（`.tips` / `.cmd` 那一堆在它身上）
    page = page.page
    out["非官方那句 :54"] = page.tips.note.text() == L.TIPS_NOTE
    #: 建完那一帧 `ToolsLaunchPage._fill_tips_now` 已经问过一次（空的）→ 那句「这一栏现在是空的」
    out["状态行有话说"] = bool(page.tips.state.text())
    page.tips.set_loading(True)
    out["正在读那句"] = page.tips.state.text() == L.TIPS_LOADING and page.tips.state.isVisibleTo(page)
    page.tips.set_loading(False, "读到 2 条")
    out["读完那句"] = page.tips.state.text() == "读到 2 条"
    out["转正那颗默认藏"] = not page.tips.promoted_btn.isVisibleTo(page)
    page.tips.set_promoted([{"args": "+fps_max 0", "name": "沐"}])
    out["转正当一颗"] = page.tips.promoted_btn.isVisibleTo(page)
    out["转正那句带数"] = page.tips.promoted_btn.text() == L.TIPS_PROMOTED.format(1)
    #: ⚠ 走 `click()` 不是直接 `_toggle_promoted()`：checkable 那个勾选态是
    #: `QAbstractButton::click()` 里翻的、**直接发 `clicked` 信号不翻**（探针里量过）
    out["默认收起"] = not page.tips._promoted_open()
    page.tips.promoted_btn.click()
    out["点开"] = page.tips._promoted_open()
    page.tips.promoted_btn.click()
    out["收起"] = not page.tips._promoted_open()
    out["拼好那一格 :80 aria"] = page.cmd.accessibleName() == L.CMD_ARIA
    out[":80 空态那句"] = page.cmd.line.text() == L.CMD_EMPTY
    #: `cmd_line()` 吃的是 **id 列表**；`order=["fps"]` + 选中的那个 id 也得是 `fps`
    page.cmd.set_order(["fps"])
    page.cmd.set_chosen({"fps": {"args": "+fps_max 0"}})
    out["选了一项就没空态"] = page.cmd.line.text() != L.CMD_EMPTY
    out["command 是真值"] = page.command() != L.CMD_EMPTY and "+fps_max" in page.command()
    out["command 就是那一行"] = "+fps_max 0" in page.command()
    out["手打的那行不被盖"] = page.cmd.set_command("-novid") == "-novid" and page.command() == "-novid"
    page.cmd.set_chosen({"fps": {"args": "+fps_max 0"}})
    out["勾一个就回重算"] = page.command() != "-novid"
    out[":86 那颗投稿在"] = page.tip_btn.text() == "投稿"
    tipped = []
    #: ⚠ 页面那侧把 `asked_tip` 接在 `qt_tools._dialog()` 上、里面是**模态 exec()** ——
    #: offscreen 下直接冻死（faulthandler 指着 `qt_tools.py:670`）。先断开再自己接
    page.asked_tip.disconnect()
    page.asked_tip.connect(lambda: tipped.append("tip"))
    page.tip_btn.clicked.emit()
    out[":86 投稿发信号"] = tipped == ["tip"]
    page.asked_tip.disconnect()
    out["读 Steam 那颗在"] = page.steam_read.text() == L.STEAM_READ_BTN
    out["下拉读屏名"] = page.steam_pick.accessibleName() == L.STEAM_ACCOUNT_LABEL
    asked = []
    page.asked_steam.connect(lambda _p: asked.append("steam"))
    page._ask_steam()
    out[":64 那个框发信号"] = asked == ["steam"]
    #: ⚠ `steam_apex_options.accounts()` 会 `steam_nicknames.login_list()` 真去翻
    #: `C:\Program Files (x86)\Steam\userdata` 那一堆 vdf（实测 4 分钟没出来，
    #: `timeout 240` 直接 124）。这一组量的是壳，不是 Steam 目录 → 打桩
    import steam_apex_options

    def fake_accounts(_secret):
        found = {"76561198000000001": ("76561198000000001", "沐"),
                 "76561198000000002": ("76561198000000002", "江")}
        return pathlib.Path(tmp), found

    real_accounts = steam_apex_options.accounts
    real_launch = steam_apex_options.LaunchOptions
    try:
        steam_apex_options.accounts = fake_accounts
        out["accounts 列出来"] = bool(page.steam_accounts())
        out["下拉两项"] = page.steam_pick.count() == 2
        #: `steam_accounts()` 按昵称排（`sorted(found.items(), key=…one[1])`）；
        #: 中文按码位排（江 U+6C5F < 沐 U+6C90），所以第一项是「江」
        out["那两项是昵称"] = page.steam_pick.itemText(0) == "江" and page.steam_pick.itemText(1) == "沐"
        out["藏的那颗露了"] = page.steam_load.isVisibleTo(page)
        steam_apex_options.LaunchOptions = lambda _sel, _secret: type(
            "O", (), {"current": "-novid +fps_max 0", "name": "沐"})
        page.steam_pick.setCurrentIndex(0)
        out["读出来那一行"] = page._read_steam() == "-novid +fps_max 0"
    finally:
        steam_apex_options.accounts = real_accounts
        steam_apex_options.LaunchOptions = real_launch
    out["没账号写一句"] = bool(page.steam_status.text())
    out["那四个常量"] = (L.STEAM_DIALOG_TITLE == "允许 Evo 读取本机 Steam 账号列表吗？"
                     and L.STEAM_DIALOG_DESC.startswith("Evo 会列出这台电脑上登录过的 Steam 账号")
                     and "只读不改 Steam，读到的不保存、不上传。" in L.STEAM_DIALOG_DESC
                     and L.STEAM_DIALOG_ALLOW == "允许读取")
    return out


groups = (("logic_checks", logic_checks), ("field_checks", field_checks),
          ("cmd_checks", cmd_checks), ("dialog_checks", dialog_checks),
          ("store_checks", store_checks), ("parse_checks", parse_checks),
          ("import_checks", import_checks), ("steam_checks", steam_checks))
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
