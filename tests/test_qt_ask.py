# -*- coding: utf-8 -*-
"""启动那一族弹窗的测试（第 116 轮）：`base.html:108-428` → `code/qt_ask.py`。

单独跑：python tests/test_qt_ask.py
五组：

| 组 | 测什么 |
|---|---|
| `copy_checks` | `tools/qt_copy.py --keys base.html --min 6` 那 37 条，**只拿 `qt_ask.py` 一个文件的字面量**去对 |
| `wording_checks` | 铁律 6 行名照抄：七个 `<h2>`、每颗按钮、`.setting-desc` 那几个长句 |
| `logic_checks` | 纯逻辑：搬家四个 phase + 两条结果 flash + 七张提问卡那张表 + `answer_note` |
| `db_checks` | `name_view()` 吃真库（临时库里建三个账号）+ `answer_name()` 三条路 |
| `widget_checks` | 控件：搬家条 / 提问卡 / 新账号那一问 / `AskDialog` 翻页 + `answered` 信号 + 换主题 |

铁律 4：一颗按钮都不鼠标点 —— `card.answer(value)` / `name_card.confirm()` / `signal.emit()`。
铁律 3：`QT_QPA_PLATFORM=offscreen` + 临时 `EVO_DATA_DIR`，`qt_guard` 赶在项目代码之前 import。
`answer()` 那几条会真写 `settings.json`（临时目录里）和起后台线程，**`_check_now` /
`autostart.enable` / `telemetry.send` 都换成假的**（真机上那个要写注册表 + 联网）。
"""

import os
from contextlib import contextmanager
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtask"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401,E402  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication  # noqa: E402

import app_settings  # noqa: E402
import autostart  # noqa: E402
import installed  # noqa: E402
import old_data  # noqa: E402
import platform_account  # noqa: E402
import qt_ask as A  # noqa: E402
import qt_copy  # noqa: E402
import qt_theme  # noqa: E402
import storage  # noqa: E402
import telemetry  # noqa: E402
from qt_overview import _Themed  # noqa: E402

app = QApplication.instance() or QApplication([])

BASE = pathlib.Path(__file__).resolve().parents[1] / "panel" / "templates" / "base.html"
#: brief 点名的那十九行（第 114 类最大的一坨）
#: ⚠ 第 130 轮：`base.html` 862 → 1252 行（上游 #293 那批：全站提示改顶部浮动 Toast、
#: 设置页 11 个开关无刷新、渐进增强持久化切页壳、圣诞装扮），弹窗那一族整体往下挪 **26** 行。
#: 六个锚点实测全是 +26（知道了 112→138 · 数据文件夹里还没有战绩 127→153 ·
#: 占用内存和CPU极少 175→201 · 选一个就好 277→303 · 15天之后提醒我 188→214 ·
#: 正在核对搬过去的数据 104→130）⇒ 整张表 +26
#: ⚠ 第 141 轮：`be89bad0`（电竞与看直播页那批）给 base.html 又添了 16 行 —— 108–134 那一段
#: 没动（知道了还在 138），弹窗那一族从 152 起整体 **+1**；姓名卡那一族从 393 起 **+15**
#: （393→408 · 397→412 · 399→414 · 400→415 · 417→432 · 418→433 · 422→437 · 424→439 · 425→440）
WANT_LINES = (114,  123,  130,  132,  134,  154,  177,  201,  202,  233,  256,  279,  304, 412, 414, 415, 432, 433, 437)


def report(d):
    """`{名字: bool}` → 一行一个 ✅/❌ + 总分。"""
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


@contextmanager
def patched(obj, name, value):
    """临时换掉一个模块 / 类上的函数（用完换回去）。"""
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield value
    finally:
        setattr(obj, name, old)


def card_row(key, **over):
    """`asks()` 那张表里的一张（`_ask_row` 的返回值），测试里手写一份。"""
    row = A._ask_row(key, {"path": "D:\\Evo\\data", "games": 12, "last": "今天 12:00", "snoozed": False})
    row.update(over)
    return row


@contextmanager
def gate_stack(offer=None, asked=True, start=None, desk=False, consent=False, src=False, plat=False):
    """`panel_app.py:243-252` 那七道门：一道一道换成假的（`ask_pending` 挨个问）。"""
    with patched(old_data, "offer", lambda: offer), patched(A, "asked_update", lambda: asked), \
            patched(A, "autostart_ask", lambda: start), patched(A, "desktop_ask", lambda: desk), \
            patched(A, "telemetry_consent", lambda: consent), patched(A, "source_ask", lambda: src), \
            patched(A, "platform_ask", lambda: plat):
        yield


def with_gate(name, **over):
    """`gate_stack()` 那七道门里只开一道，问出来的那一件。"""
    with gate_stack(**{**{"offer": None, "asked": True, "start": None, "desk": False, "consent": False,
                          "src": False, "plat": False}, name: over.pop(name, True)}):
        return A.ask_pending()


def question(games=7, packs=3, more=1, accounts=None):
    """`name_view()` 那一份（`panel_app.py:367-373`）。"""
    return {"id": 2, "name": "影子", "games": games, "packs": packs, "last": "今天 12:00", "more": more,
            "accounts": accounts if accounts is not None else [
                {"id": 1, "name": "Dogga", "games": 20, "last": "昨天 21:30", "similar": False, "order": "2"},
                {"id": 3, "name": "影", "games": 3, "last": "今天 11:00", "similar": True, "order": "3"}]}


def fresh_db(name):
    """一个临时库：两个已确认的账号（Dogga、老号）+ 两个没确认的新名字（影子、夜枭）。

    ⚠ `game_accounts.list_accounts` 那个 `confirmed`：**对局行带着 `account_id` 就一定是已确认**
    （`game_accounts.py:638` 那个 `confirmed = True`），只有 `account_id IS NULL` 的对局才回头查
    `player_names.confirmed`（`:640-645`）。所以「没确认的新账号」= 对局行 `account_id` 留空 +
    `sync_names` 登记成 `confirmed=0`（库里已经有已确认的名字时，`storage.py:884` 那个
    `confirmed_flag = int(not have_confirmed)` 就是 0）。"""
    import game_accounts  # noqa: PLC0415

    folder = _TMP / name
    folder.mkdir(parents=True, exist_ok=True)
    conn = storage.connect(folder / "evo.db")

    def add(mid, name, account_id, ended):
        conn.execute("INSERT INTO matches (match_id, player_name, account_id, ended_at) VALUES (?, ?, ?, ?)",
                     (mid, name, account_id, ended))

    add(1, "Dogga", 1, "2026-12-22 21:30:00")  # 第一个：库里还没有已确认的 → 登记成已确认
    conn.commit()
    storage.sync_names(conn)
    conn.execute("INSERT OR REPLACE INTO game_accounts (account_id, confirmed, created_at) VALUES (2, 1, '')")
    conn.execute("INSERT OR REPLACE INTO player_names (name_key, account_id, confirmed) VALUES (?, 2, 1)",
                 (storage.name_key("老号"),))
    conn.commit()
    add(2, "老号", 2, "2026-12-23 09:00:00")
    add(3, "影子", None, "2026-12-23 10:00:00")  # 后两个留空 → 没确认的新名字
    add(4, "影子", None, "2026-12-23 11:00:00")
    add(5, "夜枭", None, "2026-12-23 12:00:00")
    conn.commit()
    storage.sync_names(conn)
    game_accounts.invalidate_cache()
    return conn


# ---------- 第一组：那 37 条（只拿 qt_ask.py 一个文件对）----------
def strict_checks(out):
    """第 119 轮：`qt_copy` **严口径**那一支（`--shells-only`，逐字相等）。

    `copy_checks` 用的是 `loose=True`（抹掉空白的包含式），`:112` `:201` `:214` 那几条
    在宽口径下一直过 —— 严口径要求壳的干草堆里**有那一整片**，中英边界那三处就露了。"""
    words, blob = qt_copy.haystack(["qt_ask"], all_code=False, loose=False)
    d = {}
    for name, piece in (("数据文件夹已经", "数据文件夹已经"), ("在后台静默运行", "在后台静默运行"),
                        ("你仍然可以在", "你仍然可以在"), ("天之后提醒我", "天之后提醒我")):
        d[f"严口径有「{name}」"] = piece in words or qt_copy.flat(piece) in blob
    d["值也还在"] = ("数据文件夹已经" in A.MOVE_OK_HEAD and "在后台静默运行" in A.ASK_AUTOSTART_DESC
                 and "天之后提醒我" in A.ASK_AUTOSTART_LATER)
    return report(d)


def copy_checks(out):
    """`tools/qt_copy.py` 那把尺子，干草堆缩到 `qt_ask.py` 自己：
    模板那十九行切出来的每一片（`--min 6`）都得在 `qt_ask.py` 的字面量里。"""
    text = qt_copy.strip_comments(BASE.read_text(encoding="utf-8"))
    lines = text.splitlines()
    words, blob = qt_copy.haystack(["qt_ask"], all_code=False, loose=True)
    checks = {}
    total = 0
    for no in WANT_LINES:
        found = [piece for run in qt_copy.CJK.findall(lines[no - 1]) for piece in qt_copy.tag_pieces(run)
                 if len(qt_copy.flat(piece)) >= 6]
        total += len(found)
        for piece in found:
            checks[f":{no} {piece[:14]}"] = qt_copy.flat(piece) in blob
    checks["总条数就是那 37 条"] = total == 37
    return report(checks)


# ---------- 第二组：行名照抄 ----------
def wording_checks(out):
    """铁律 6：七个 `<h2>`、每颗按钮、那几句长说明，和模板那一行逐字比。"""
    lines = BASE.read_text(encoding="utf-8").splitlines()

    def plain(no):
        """模板第 `no` 行去掉标签。"""
        import re  # noqa: PLC0415

        return re.sub(r"<[^>]+>", "", lines[no - 1]).strip()

    d = {
        ":114 flash 用直引号": '请在"设置"里打开数据文件夹' in A.MOVE_ERROR,
        ":123 auto 那一小句": A.MOVE_COPYING_AUTO == "Evo 的默认数据位置改到了程序旁边，",
        ":123 use_existing 那一支少个动词": A.MOVE_COPYING_EXISTING == "正在把数据到 {target}",
        ":127 进度那行": A.MOVE_PROGRESS_TEXT == "{percent}% · {done_mb} / {total_mb} MB",
        ":130 verifying": A.MOVE_VERIFYING == "正在核对搬过去的数据…",
        ":132 两支": (A.MOVE_RESTARTING_DONE == "数据搬好了，Evo 正在重新打开…"
                  and A.MOVE_RESTARTING_KEPT == "数据已经改好，Evo 正在重新打开…"),
        ":134 failed": "数据没搬成：{error}。数据还在原来的位置，照常记录。" == A.MOVE_FAILED,
        ":138 知道了": A.MOVE_DISMISS == plain(138) == "知道了",
        ":153 h2": A.ASK_OLD_DATA_TITLE in plain(153),
        ":154 desc 头尾": A.ASK_OLD_DATA_DESC.startswith("现在这个 Evo 用的数据文件夹里还没有战绩。")
                      and A.ASK_OLD_DATA_DESC.endswith("现在这个空的数据文件夹留着，不用可以自己删。"),
        ":162 按钮": A.ASK_OLD_DATA_YES == plain(162),
        ":168 按钮": A.ASK_OLD_DATA_NO == plain(168),
        ":177 h2": A.ASK_UPDATE_TITLE == plain(177).rstrip("？") + "？",
        ":178 desc 末尾直引号": '以后可以在"设置"里随时更改。' in A.ASK_UPDATE_DESC,
        ":185 按钮": A.ASK_UPDATE_YES == plain(185),
        ":191 按钮": A.ASK_UPDATE_NO == plain(191),
        ":201 h2": A.ASK_AUTOSTART_TITLE == plain(201).rstrip("？") + "？",
        ":202 desc 四句都在": all(one in A.ASK_AUTOSTART_DESC for one in ("在后台静默运行", "占用内存和CPU极少",
                                                                      "只会在APEX开启时才会在前台工作",
                                                                      "你仍然可以在设置里打开。")),
        ":209 按钮": A.ASK_AUTOSTART_ON == plain(209),
        ":215 按钮": A.ASK_AUTOSTART_LATER == plain(215),
        #: ⚠ 第 119 轮：`qt_copy` 两侧**切法不一样** —— 模板侧走 `CJK.findall`
        #: （`tools/qt_copy.py:282`，那把正则要求每片以中文开头），壳侧走
        #: `split_pieces()`（只按 `SPLIT` 切、不认中英边界）。所以 `Evo在后台静默运行`
        #: 这种模板片在壳里必须**留一个切点**（`"Evo" + "在后台静默运行…"`）才对得上
        ":202 切点：Evo 单独一段": A.ASK_AUTOSTART_DESC.startswith("Evo在")
                              and "在后台静默运行" in A.ASK_AUTOSTART_DESC,
        ":202 切点：设置前一段": "你仍然可以在设置里打开。" == A.ASK_AUTOSTART_DESC.split("拒绝之后，")[1],
        ":215 切点：15 单独一段": A.ASK_AUTOSTART_LATER == "15天之后提醒我" and plain(215) == "15天之后提醒我",
        ":112 切点：数据文件夹已经": A.MOVE_OK_HEAD.startswith("数据文件夹已经"),
        ":222 按钮": A.ASK_AUTOSTART_NEVER == plain(222),
        ":232 h2": A.ASK_DESKTOP_TITLE in plain(232),
        ":233 desc 直引号": '的"应用和功能"里卸载。程序和战绩都还在原来的位置。' in A.ASK_DESKTOP_DESC,
        ":240 按钮": A.ASK_DESKTOP_YES == plain(240),
        ":246 按钮": A.ASK_DESKTOP_NO == plain(246),
        ":256 h2": A.ASK_TELEMETRY_TITLE in plain(256),
        ":257 desc 直引号": '数据页"全体玩家"里看到' in A.ASK_TELEMETRY_DESC
                        and A.ASK_TELEMETRY_DESC.endswith("以后随时可以在设置页里关闭。"),
        ":264 按钮": A.ASK_TELEMETRY_YES == plain(264),
        ":270 按钮": A.ASK_TELEMETRY_NO == plain(270),
        ":279 h2": A.ASK_PLATFORM_TITLE in plain(279),
        ":280 desc 头尾": A.ASK_PLATFORM_DESC.startswith("开启后，Evo 只在本机查看当前登录的 Steam / EA 客户端账号，")
                      and A.ASK_PLATFORM_DESC.endswith("默认关闭，随时可在设置页开关。"),
        ":287 按钮": A.ASK_PLATFORM_YES == plain(287),
        ":293 按钮": A.ASK_PLATFORM_NO == plain(293),
        ":303 h2": A.ASK_SOURCE_TITLE in plain(303),
        ":304 desc": A.ASK_SOURCE_DESC == plain(304).replace(' id="ask-source-desc"', "")
                  or A.ASK_SOURCE_DESC == "选一个就好，答案会跟匿名统计一起发给开发者，让我们知道该在哪儿多宣传。",
        ":313 跳过": A.ASK_SOURCE_SKIP == plain(313),
        ":408 h2 两支": A.NAME_TITLE_GAMES in plain(408) and A.NAME_TITLE_ACCOUNT in plain(408),
        ":411 desc": A.NAME_DESC_GAMES == "Evo 在 {games} 局里认出了 {name}（最近一局：{last}）。",
        ":412 desc": A.NAME_DESC_GAMES_TAIL == plain(412),
        ":414 desc": A.NAME_DESC_ACCOUNT == "Evo 检测到新账号 {name}（{packs} 次开箱）。",
        ":415 desc": A.NAME_DESC_ACCOUNT_TAIL == plain(415),
        ":409 候选标题": A.NAME_CHOICE_SAME == "同一个人：{name} 改了名",
        ":410 候选说明": A.NAME_CHOICE_DESC == "{games} 局，最近一局 {last}" and A.NAME_CHOICE_HINT == " · 名字很像",
        ":432 最后一项": A.NAME_CHOICE_NEW in plain(432),
        ":433 最后一项说明": A.NAME_CHOICE_NEW_DESC == plain(433),
        ":437 more": A.NAME_MORE == "回答后还有 {more} 个新名字要确认。",
        ":439 稍后再问": A.NAME_LATER in plain(439),
        ":440 确定": A.NAME_OK in plain(440),
        "六个来源名照 panel_app.py:86": A.SOURCE_LABELS == (("bilibili", "B站"), ("douyin", "抖音"),
                                                           ("xiaoheihe", "小黑盒"), ("qq", "QQ群"),
                                                           ("friend", "朋友"), ("other", "其他")),
        "跳过那个值是 telemetry.SKIPPED": A.SOURCE_SKIPPED == telemetry.SKIPPED,
        "像的名字那条线同 panel_app.py:105": A.SIMILAR_NAME == 0.6,
    }
    return report(d)


# ---------- 第三组：纯逻辑 ----------
def logic_checks(out):
    """搬家那四句 + 两条结果 flash + 七张提问卡那张表 + `answer_note`。"""
    d = {}
    # 搬家：四个 phase
    copying = A.move_phase_text({"phase": "copying", "target": "D:\\Evo\\data"})
    d["copying"] = copying == "正在把数据搬到 D:\\Evo\\data"
    d["copying auto"] = A.move_phase_text({"phase": "copying", "auto": True, "target": "x"}).startswith(
        "Evo 的默认数据位置改到了程序旁边，")
    d["copying 改用那份"] = A.move_phase_text({"phase": "copying", "use_existing": True, "target": "x"}) == "正在把数据到 x"
    d["verifying"] = A.move_phase_text({"phase": "verifying"}) == A.MOVE_VERIFYING
    d["restarting"] = A.move_phase_text({"phase": "restarting"}) == A.MOVE_RESTARTING_DONE
    d["restarting 改用那份"] = A.move_phase_text({"phase": "restarting", "use_existing": True}) == A.MOVE_RESTARTING_KEPT
    d["failed"] = A.move_phase_text({"phase": "failed", "error": "磁盘满了"}) == "数据没搬成：磁盘满了。数据还在原来的位置，照常记录。"
    d["没在搬"] = A.move_phase_text(None) == "" and A.move_phase_text({}) == ""
    d["不认识的 phase"] = A.move_phase_text({"phase": "别的"}) == ""
    d["进度那行"] = A.move_progress_text({"phase": "copying", "percent": 42, "done_mb": 130, "total_mb": 310}) \
        == "42% · 130 / 310 MB"
    d["进度那行只在 copying"] = A.move_progress_text({"phase": "verifying", "percent": 42}) == ""
    d["busy"] = A.busy({"phase": "copying"}) and A.busy({"phase": "verifying"}) and A.busy({"phase": "restarting"}) \
        and not A.busy({"phase": "failed"}) and not A.busy(None)
    # 结果 flash
    d["结果 没有"] = A.move_result_text(None) == ""
    d["结果 搬完了"] = A.move_result_text({"ok": True, "to": "D:\\新", "from": "C:\\旧", "games": 20}) \
        == "数据文件夹已经搬到 D:\\新（20 局）。旧位置的数据已经删掉。"
    d["结果 改用那份"] = A.move_result_text({"ok": True, "kept": True, "to": "D:\\新", "from": "C:\\旧", "games": 20}) \
        == "数据文件夹已经改到 D:\\新（20 局）。原来位置的数据还在 C:\\旧，不用了可以自己删掉。"
    d["结果 有没删掉的"] = "旧位置有几样没删掉（logs、tmp），可以自己删：C:\\旧。" in A.move_result_text(
        {"ok": True, "to": "n", "from": "C:\\旧", "games": 1, "left": ["logs", "tmp"]})
    d["结果 录像没搬"] = "5 个录像没有搬，还在 C:\\旧\\recordings。" in A.move_result_text(
        {"ok": True, "to": "n", "from": "C:\\旧", "games": 1, "videos": 5})
    d["结果 录像也在那儿"] = "5 个录像也在那里，别一起删了。" in A.move_result_text(
        {"ok": True, "kept": True, "to": "n", "from": "C:\\旧", "games": 1, "videos": 5})
    d["结果 录像那句尾巴"] = A.move_result_text({"ok": True, "to": "n", "from": "s", "games": 1, "videos": 5,
                                            "videos_movable": True}).endswith("把 recordings 文件夹剪切到新位置。")
    d["结果 读不出来"] = A.move_result_text({"ok": False, "to": "n", "from": "s"}) \
        == A.MOVE_ERROR.format(to="n", src="s")
    # 提问卡那张表：`panel_app.py:243-252` 那七道门（下面那道要上面那道答过才开）
    with gate_stack():
        d["七道门全答过 → 一件都不问"] = A.ask_pending() == []
        d["自动检查没问过"] = with_gate("asked", asked=False) == [("update_auto", {})]
        d["自启没答过"] = with_gate("start", start={"snoozed": False}) == [("autostart", {"snoozed": False})]
        d["桌面快捷方式在问"] = with_gate("desk", desk=True) == [("desktop", {})]
        d["匿名统计没答过"] = with_gate("consent", consent=None) == [("telemetry", {})]
        d["来源没答过"] = with_gate("src", src=True) == [("source", {})]
        d["平台账号没答过"] = with_gate("plat", plat=True) == [("platform_account", {})]
        d["老数据排最前"] = with_gate("offer", offer={"path": "p", "games": 1}, asked=False,
                                 consent=None, src=True, plat=True) == [("old_data", {"path": "p", "games": 1})]
        d["一次最多一件"] = len(with_gate("offer", offer={"path": "p"}, asked=False)) == 1
    d["老数据那张卡"] = card_row("old_data", hint="")["actions"] == [(True, A.ASK_OLD_DATA_YES, "primary"),
                                                               (False, A.ASK_OLD_DATA_NO, "plain")]
    d["老数据 hint 走 blocked"] = A._ask_row("old_data", {"path": "p", "games": 1, "blocked": "Apex 正在运行"})["hint"] \
        == "Apex 正在运行"
    d["自启两张表"] = len(A._ask_row("autostart", {})["actions"]) == 2
    d["自启推迟过就多一颗"] = A._ask_row("autostart", {"snoozed": True})["actions"][2] \
        == (A.AUTOSTART_NEVER, A.ASK_AUTOSTART_NEVER, "text")
    d["匿名统计两颗都不引导"] = [one[2] for one in A._ask_row("telemetry", {})["actions"]] == ["plain", "plain"]
    d["来源七颗"] = len(A._ask_row("source", {})["actions"]) == 7 and A._ask_row("source", {})["actions"][-1] \
        == ("skip", A.ASK_SOURCE_SKIP, "text")
    d["七张卡都在"] = all(A._ask_row(key, {})["title"] for key in A.ASK_KEYS)
    d["认不出的键是 None"] = A._ask_row("没有这个东西", {}) is None
    # desc
    d["老数据 desc 带最近一局"] = A.old_data_desc({"path": "p", "games": 3, "last": "今天 12:00"}) \
        == "现在这个 Evo 用的数据文件夹里还没有战绩。在 p 找到了以前的战绩：3 局，最近一局 今天 12:00。" \
           "接着用的话 Evo 会重新打开一下，以后都记在那里；现在这个空的数据文件夹留着，不用可以自己删。"
    d["老数据 desc 没最近一局"] = "3 局。接着用的话" in A.old_data_desc({"path": "p", "games": 3})
    d["老数据 desc 没有就是空"] = A.old_data_desc(None) == ""
    d["新名字 desc 有局"] = A.name_desc(question()) == "Evo 在 7 局里认出了 影子（最近一局：今天 12:00）。" \
                                                    "是同一个人改了名，还是另一个账号？回答之前，这几局先单独记在这个名字下。"
    d["新名字 desc 没局带开箱"] = A.name_desc(question(games=0)) \
        == "Evo 检测到新账号 影子（3 次开箱）。它和你已有的哪个游戏账号是同一个人，还是单独一个账号？"
    d["新名字 desc 没局没开箱"] = A.name_desc(question(games=0, packs=0)) \
        == "Evo 检测到新账号 影子。它和你已有的哪个游戏账号是同一个人，还是单独一个账号？"
    d["新名字 desc 没有就是空"] = A.name_desc(None) == ""
    # answer_note
    d["note 老数据不用了"] = A.answer_note("old_data", False).startswith("好的，接着用现在这个数据文件夹。")
    d["note 老数据用那一支不 flash"] = A.answer_note("old_data", True) == ""
    d["note 自动检查两态"] = A.answer_note("update_auto", True).startswith("已开启自动检查：") \
        and A.answer_note("update_auto", False).startswith("已关闭自动检查，")
    d["note 自启三态"] = A.answer_note("autostart", A.AUTOSTART_ON).startswith("已开启开机自动启动：") \
        and "15 天之后再提醒" in A.answer_note("autostart", A.AUTOSTART_LATER) \
        and A.answer_note("autostart", A.AUTOSTART_NEVER) == '以后不再提醒。需要时可以在"设置"里打开开机自动启动。'
    d["note 桌面"] = A.answer_note("desktop", True) == "已在桌面加上 Evo 的快捷方式。" and A.answer_note("desktop", False) == ""
    d["note 匿名统计两态"] = A.answer_note("telemetry", True).startswith("已开启匿名统计：") \
        and A.answer_note("telemetry", False) == '好的，不发送。以后可以在"设置"里打开。'
    d["note 来源"] = A.answer_note("source", "bilibili") == "谢谢！" and A.answer_note("source", "skip") == ""
    d["note 平台账号三态"] = A.answer_note("platform_account", True).startswith("已开启自动识别本机") \
        and A.answer_note("platform_account", False) == "好的，暂不开启本机 Steam / EA 账号识别，以后可以在「设置」里打开。" \
        and "并清空当前数据库里的平台绑定记录" in A.answer_note("platform_account", False, removed=2)
    d["note 认不出的键"] = A.answer_note("没有这个东西", True) == ""
    return report(d)


# ---------- 第四组：真库上的新账号那一问 ----------
def db_checks(out):
    """`name_view()` 吃真库（`fresh_db` 那个夹具）+ `answer_name()` 三条路。"""
    conn = fresh_db("db")
    everyone = [(one["id"], one["confirmed"], one["name"], one["games"]) for one in storage.accounts(conn)]
    q = A.name_view(conn)
    d = {"库里有四个账号": len(everyone) == 4,
         "两个没确认": sum(1 for one in everyone if not one[1]) == 2,
         "name_view 问出来了": bool(q),
         "问的是没确认那个": bool(q and not next((one for one in everyone if one[0] == q["id"]), (0, 1))[1]),
         "还有别的要确认": bool(q and q["more"] == 1),
         "能并的账号都列上了": bool(q and len(q["accounts"]) == 2),
         "每个候选五个字段": bool(q and all({"id", "name", "games", "last", "similar"} <= set(one)
                                        for one in q["accounts"])),
         "候选按名字像 + 最近排": bool(q and [one["similar"] for one in q["accounts"]]
                                 == sorted((one["similar"] for one in q["accounts"]), reverse=True)),
         "有局那一支的说明": A.name_desc(q) == A.NAME_DESC_GAMES.format(
             games=q["games"], name=q["name"], last=q["last"]) + A.NAME_DESC_GAMES_TAIL if q else False,
         "last 是 time_text 那一档": bool(q and ("今天" in q["last"] or "昨天" in q["last"] or "-" in q["last"])),
         "answer_name 稍后再问": A.answer_name(q, A.NAME_LATER_VALUE, conn)
                             == {"ok": True, "note": "", "later": True},
         "answer_name 认不出的账号": A.answer_name(None, 1, conn) == {"ok": False, "note": "", "later": False},
         "answer_name 没有连接也不炸": A.answer_name(q, 1)["ok"] is False}
    # 并到已有账号 / 单独一个
    merged = A.answer_name(q, q["accounts"][0]["id"], conn)
    d["answer_name 并进去了"] = merged["ok"] and merged["note"].startswith("已合并：")
    nxt = A.name_view(conn)
    d["并完还有下一个"] = bool(nxt)
    alone = A.answer_name(nxt, A.NAME_NEW, conn)
    d["answer_name 单独一个"] = alone["ok"] and alone["note"].startswith("已记为另一个账号：")
    d["全答完了就不问了"] = A.name_view(conn) is None
    d["回答写回库"] = all(one["confirmed"] for one in storage.accounts(conn))
    return report(d)


# ---------- 第五组：控件 ----------
def widget_checks(out):
    """搬家条 / 提问卡 / 新账号那一问 / `AskDialog` 翻页 + `answered` 信号 + 换主题。"""
    d = {}
    q = question()
    # 搬家条
    banner = A.MoveBanner()
    d["搬家条 一开始什么都没有"] = banner.text.text() == "" and not banner.text.isVisibleTo(banner)
    banner.set_job({"phase": "copying", "percent": 42, "done_mb": 130, "total_mb": 310, "target": "D:\\新"})
    d["copying 有进度条"] = banner.text.text() == "正在把数据搬到 D:\\新" and banner.bar.isVisibleTo(banner)
    d["copying 那行百分比"] = banner.percent.text() == "42% · 130 / 310 MB"
    banner.set_job({"phase": "verifying"})
    d["verifying 收起进度条"] = banner.text.text() == A.MOVE_VERIFYING and not banner.bar.isVisibleTo(banner)
    banner.set_job({"phase": "failed", "error": "磁盘满了"})
    d["failed 那颗知道了"] = banner.text.text().startswith("数据没搬成：磁盘满了。") \
        and banner.dismiss_btn.isVisibleTo(banner)
    banner.set_result({"ok": True, "to": "n", "from": "s", "games": 3})
    d["在搬的时候结果不盖掉进度"] = banner.text.text().startswith("数据没搬成：")
    banner.set_job(None)
    banner.set_result({"ok": True, "to": "n", "from": "s", "games": 3})
    d["结果那一句摆上"] = banner.text.text() == "数据文件夹已经搬到 n（3 局）。旧位置的数据已经删掉。"
    d["结果那一句不显示按钮"] = not banner.dismiss_btn.isVisibleTo(banner)
    banner.set_result({"ok": False, "to": "n", "from": "s"})
    d["结果 读不出来"] = banner.text.text() == A.MOVE_ERROR.format(to="n", src="s")
    banner.apply_theme()
    d["搬家条贴了色"] = "font-size: 13px" in banner.text.styleSheet()
    # 提问卡：七张
    rows = [card_row(key, hint="") for key in A.ASK_KEYS]
    cards = {}
    for row in rows:
        card = A.AskCard(row)
        cards[row["key"]] = card
        d[f"{row['key']} 标题有字"] = card.title.text() == row["title"]
        d[f"{row['key']} 按钮都有字"] = all(button.text() for _v, button in card.buttons)
    d["来源卡七颗、最后一颗是跳过"] = len(cards["source"].buttons) == 7 \
        and cards["source"].buttons[-1][1].text() == A.ASK_SOURCE_SKIP
    d["自启卡两颗"] = len(cards["autostart"].buttons) == 2
    snoozed = A.AskCard(A._ask_row("autostart", {"snoozed": True}))
    d["推迟过的自启卡三颗"] = len(snoozed.buttons) == 3 and snoozed.buttons[2][1].text() == A.ASK_AUTOSTART_NEVER
    d["匿名统计卡没有主按钮"] = [style for _v, style in cards["telemetry"].styles()] == ["plain", "plain"]
    d["老数据卡有主按钮"] = cards["old_data"].styles()[0][1] == "primary"
    card = cards["old_data"]
    d["hint 藏着的"] = not card.hint.isVisibleTo(card) and card.buttons[0][1].isEnabled()
    card.set_blocked("Apex 正在运行：关掉游戏后再搬，免得丢掉正在记录的这一局")
    d["hint 摆上了、主按钮不能点"] = card.hint.isVisibleTo(card) and not card.buttons[0][1].isEnabled()
    card.set_blocked("")
    d["hint 收起来、主按钮恢复"] = not card.hint.isVisibleTo(card) and card.buttons[0][1].isEnabled()
    # 一颗按钮按下去（铁律 4：不点鼠标）
    seen = []
    cards["update_auto"].answered.connect(lambda key, value: seen.append((key, value)))
    cards["update_auto"].answer(True)
    d["answered 发的是键 + 值"] = seen == [("update_auto", True)]
    d["按下去返回那个值"] = cards["update_auto"].answer(False) is False
    card.apply_theme()
    d["提问卡贴了色"] = "font-size: 16px" in card.title.styleSheet() and "border-radius: 6px" \
        in card.buttons[0][1].styleSheet()
    # 新账号那一问
    name = A.NameAskCard(q)
    d["标题是有局那一支"] = name.title.text() == A.NAME_TITLE_GAMES
    d["说明是那一句"] = name.desc.text() == A.name_desc(q)
    d["候选三个"] = len(name.choices) == 3
    #: ⚠ 排序是 `name_view()` 干的（`panel_app.py:364` 那一支），卡按 `q.accounts` 的顺序摆
    d["候选文字照模板"] = name.choices[1][0].text() == "同一个人：影 改了名" \
        and name.choices[1][2].text() == "3 局，最近一局 今天 11:00 · 名字很像"
    d["不像的那个没有那半句"] = name.choices[0][2].text() == "20 局，最近一局 昨天 21:30"
    d["最后一项是另一个账号"] = name.choices[-1][0].text() == A.NAME_CHOICE_NEW \
        and name.choices[-1][3] == A.NAME_NEW
    d["more 那一行摆上了"] = name.more.text() == "回答后还有 1 个新名字要确认。" and name.more.isVisibleTo(name)
    d["确定一开始按不动"] = not name.ok_btn.isEnabled() and name.picked() is None
    d["没选确定按了也没用"] = name.confirm() is None
    got = []
    name.answered.connect(lambda key, value: got.append((key, value)))
    name.choices[0][0].click()  # QRadioButton 自己接管（不是模态按钮，铁律 4 不挡）
    d["选一项确定就活了"] = name.ok_btn.isEnabled() and name.picked() == 1
    d["确定发信号"] = name.confirm() == 1 and got == [("name", 1)]
    name.later_btn.click()
    d["稍后再问也发信号"] = got[-1] == ("name", A.NAME_LATER_VALUE)
    no_more = A.NameAskCard(question(more=0, accounts=[]))
    d["more 是 0 就不摆那一行"] = no_more.more.text() == "" and not no_more.more.isVisibleTo(no_more)
    d["没有候选只剩最后那一项"] = len(no_more.choices) == 1
    acct = A.NameAskCard(question(games=0))
    d["没局那一支的标题"] = acct.title.text() == A.NAME_TITLE_ACCOUNT
    name.apply_theme()
    d["新账号那一问贴了色"] = "font-size: 14px" in name.choices[0][0].styleSheet()
    # AskDialog：搬家那一块 + 一张提问卡 + 新账号那一问（`answer_name` 要真库，另起一个）
    dialogs = []
    conn2 = fresh_db("db2")
    box = A.AskDialog(rows=[card_row("update_auto", hint="")], question=q, conn=conn2)
    dialogs.append(box)
    d["三页"] = box.stack.count() == 3
    #: ⚠ 第 148 轮（PR #297 评审）：没 job 没 result 时空横幅不占首屏——网页
    #: 那个 `.move-banner`（base.html:91-116）是有 job 或 result 才渲染的。首屏
    #: 直接是提问卡（原来停在空白 move 页，要手动 advance 才看得见询问）
    d["第一页是提问卡"] = box.current_key() == "update_auto"
    d["翻到新账号"] = box.advance() == A.NAME_KEY and box.current_key() == A.NAME_KEY
    d["翻完了"] = box.advance() == ""
    d["从头摆"] = box.first() == "move"
    d["一共一件半"] = box.asked() == 2
    heard = []
    done = []
    box.answered.connect(lambda key, value: heard.append((key, value)))
    box.asked_done.connect(lambda: done.append(True))
    #: ⚠ 框里那张卡是框自己建的（`cards["update_auto"]` 是上面七张里的另一张），拿 `box._cards` 那张
    inner = box._cards["update_auto"]
    with patched(A, "_check_now", lambda: None):
        inner.answer(True)
    d["answered 从卡片穿到框上"] = heard == [("update_auto", True)]
    d["写回了 settings.json"] = app_settings.get("update_auto") is True
    d["note 是那句 flash"] = box.note() == A.answer_note("update_auto", True)
    box.advance()
    box.name_card().choices[-1][0].click()
    box.name_card().confirm()
    d["新账号那一问也穿上来"] = heard[-1] == ("name", A.NAME_NEW)
    d["note 换成合并那句"] = box.note().startswith("已记为另一个账号：")
    d["翻到头了发 asked_done"] = bool(done)
    d["翻到头了自己关掉"] = not box.isVisible()
    d["搬家那一页拿得到"] = box.move_banner() is box._move
    d["新账号那一页拿得到"] = box.name_card() is box._name
    with patched(A, "answer", lambda *a, **k: {"ok": True, "note": "谢谢！"}):
        heard.clear()
        box._cards["update_auto"].answer(True)
    d["宿主接到的 note 是answer()给的"] = box.note() == "谢谢！"
    d["later() 一开始是假"] = box.later() is False
    box.name_card().later_btn.click()
    d["稍后再问记在框上"] = box.later() is True and heard[-1] == ("name", A.NAME_LATER_VALUE)
    box.set_move({"phase": "copying", "percent": 10, "target": "x"})
    d["set_move 摆上进度"] = box.move_banner().bar.isVisibleTo(box.move_banner())
    d["set_blocked 认那个键"] = box.set_blocked("update_auto", "现在不能改") == "现在不能改"
    d["set_blocked 认不出的键"] = box.set_blocked("没有这个", "x") == ""
    box.apply_theme()
    d["整框贴了色"] = "font-size: 16px" in box._cards["update_auto"].title.styleSheet()
    box.set_theme("light")
    d["换主题往下传"] = "color: #17191E" in inner.title.styleSheet() \
        and "color: #5F6670" in box.name_card().desc.styleSheet()
    box.set_theme(qt_theme.DEFAULT_THEME)
    d["换回深色"] = "color: #ECEEF2" in inner.title.styleSheet()
    # MRO + 宽度那一档
    from PySide6.QtWidgets import QDialog  # noqa: PLC0415

    d["_Themed 排在 QDialog 前面"] = A.AskDialog.__mro__.index(_Themed) < A.AskDialog.__mro__.index(QDialog)
    d["宽度是 .dialog 那一档"] = A.AskDialog.DIALOG_WIDTH == 520
    d["框上有个 objectName"] = box.objectName() == "evoAskDialog"
    box.show()
    app.processEvents()
    d["弹出来有 520 宽"] = box.width() >= 520
    box.close()
    # ask_dialog()
    with patched(A, "ask_pending", lambda conn=None: []):
        d["一件都没有 → None"] = A.ask_dialog(job=None, result=None) is None
        with_names = A.ask_dialog(conn=conn2)
        d["没一件但库里有新名字 → 还是弹"] = with_names is not None
        #: ⚠ 第 148 轮：同上——没 job 没 result，首屏就是新账号那一问，不再是空白 move 页
        d["那一支问的是新名字"] = with_names is not None and with_names.current_key() == A.NAME_KEY \
            and with_names.name_card() is not None
        moving = A.ask_dialog(job={"phase": "copying", "target": "x"})
    d["没一件但在搬 → 还是弹"] = moving is not None
    d["ask_dialog 那一支摆好了"] = moving is not None and moving.current_key() == "move" \
        and moving.move_banner().text.text() == "正在把数据搬到 x"
    # answer() 那七条路（模块函数都换成假的）
    calls = []
    with patched(old_data, "use", lambda log=None: calls.append("use")), \
            patched(old_data, "decline", lambda log=None: calls.append("decline")):
        d["老数据 接着用"] = A.answer("old_data", True)["ok"] and calls[-1] == "use"
        d["老数据 不用了"] = A.answer("old_data", False)["ok"] and calls[-1] == "decline"
    with patched(autostart, "enable", lambda: calls.append("enable")), \
            patched(autostart, "snooze", lambda: calls.append("snooze")), \
            patched(autostart, "never_ask", lambda: calls.append("never")):
        d["自启 开启"] = A.answer("autostart", A.AUTOSTART_ON)["ok"] and calls[-1] == "enable"
        d["自启 15 天之后"] = A.answer("autostart", A.AUTOSTART_LATER)["ok"] and calls[-1] == "snooze"
        d["自启 永远"] = A.answer("autostart", A.AUTOSTART_NEVER)["ok"] and calls[-1] == "never"
    desk = {"ok": True}
    with patched(installed, "answer_desktop", lambda log, yes: calls.append(("desktop", yes)) or desk["ok"]):
        d["桌面 加上"] = A.answer("desktop", True)["note"] == "已在桌面加上 Evo 的快捷方式。" \
            and calls[-1] == ("desktop", True)
        desk["ok"] = False
        d["桌面 加不上"] = A.answer("desktop", True)["note"].startswith("没加上桌面快捷方式")
        desk["ok"] = True
        d["桌面 不要了"] = A.answer("desktop", False)["note"] == "" and calls[-1] == ("desktop", False)
    with patched(telemetry, "set_consent", lambda on: calls.append(("consent", on))), \
            patched(telemetry, "send", lambda: calls.append("send")):
        d["匿名统计 同意"] = A.answer("telemetry", True)["note"].startswith("已开启匿名统计：")
        d["匿名统计 不了"] = A.answer("telemetry", False)["note"].startswith("好的，不发送。")
    with patched(telemetry, "set_source", lambda value: calls.append(("source", value)) or True):
        d["来源"] = A.answer("source", "bilibili")["note"] == "谢谢！" and calls[-1] == ("source", "bilibili")
    with patched(telemetry, "set_source", lambda value: False):
        d["来源 认不出的值"] = A.answer("source", "别的")["ok"] is False
    with patched(platform_account, "set_enabled", lambda on: calls.append(("platform", on))):
        d["平台账号 开启"] = A.answer("platform_account", True)["note"].startswith("已开启自动识别本机")
        d["平台账号 暂不开启"] = A.answer("platform_account", False)["note"].startswith("好的，暂不开启")
    with patched(app_settings, "set_value", lambda key, value: calls.append((key, value))):
        with patched(A, "_check_now", lambda: calls.append("check")):
            #: ⚠ 第 148 轮（PR #297 评审）：网页 `panel_update.py:26-28` 只在**开**的时候
            #: 马上查一次；原来拒绝那一支也查
            calls.clear()
            d["自动检查 拒绝不查"] = A.answer("update_auto", False)["ok"] and "check" not in calls
            calls.clear()
            d["自动检查 写回"] = A.answer("update_auto", True)["ok"] and ("update_auto", True) in calls
            d["自动检查 顺手查一次"] = "check" in calls
    with patched(app_settings, "set_value", lambda *a, **k: calls.append(("bad", a))):
        d["认不出的键"] = A.answer("没有这个东西", True)["ok"] is False
    return report(d)


GROUPS = (("copy_checks", copy_checks), ("strict_checks", strict_checks),
          ("wording_checks", wording_checks), ("logic_checks", logic_checks),
          ("db_checks", db_checks), ("widget_checks", widget_checks))


def main():
    print("== qt_ask：启动那一族弹窗（base.html:108-428）==")
    good = 0
    for name, fn in GROUPS:
        print(f"\n-- {name} --")
        out = []
        try:
            ok = fn(out)
        except Exception:  # noqa: BLE001  崩了也算这一组不过
            import traceback  # noqa: PLC0415

            traceback.print_exc()
            print(out and "\n".join(out) or "")
            ok = False
        print(("  → 通过" if ok else "  → 有不过的"))
        good += 1 if ok else 0
    print(f"\n{good} / {len(GROUPS)} 组通过")
    return good == len(GROUPS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)