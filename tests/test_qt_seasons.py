# -*- coding: utf-8 -*-
"""赛季页的测试（第 115 轮，`qt_seasons.py`）。

单独跑：python tests/test_qt_seasons.py
两组：① 纯逻辑（三个格式化、15 格填成数字、`save_clean` 只存干净的、`load_page` 那七个键、
`_mine()` 那两支）/ ② 组件（15 格的标签、约、「为什么标黄框」、原因那几行、删除确认那句、
八列的表、「全部 15 项」展开那一行、两句空态、`.seg` 那两个 tab、保存 / 保存全部 / 删除）。

对着 `panel/templates/seasons.html` 161 行量：`:10-24` 那个 `number_form` 宏、`:26-33` 的
`delete_form`、`:45-47` 录入那一栏、`:49-81` 待核对、`:83-155` 历史赛季那张表。
壳里第 115 轮以前**整个没有这一页** —— `qt_stats.StatsRoot` 最里面那一层是块占位 `QFrame`，
写着「赛季那一页还在搬（第 20 轮）」，`tools/qt_copy.py --keys seasons.html` 量出 15 句缺。

⚠ 铁律 5（鼠标）：全程 `btn.click()` / `signal.emit()` / `app.processEvents()` ——
删除确认那个模态框把 `QMessageBox.question` 换成一个记话的函数（不真弹），
「全部 15 项」那颗是个 `QLabel`（`qt_stats_tables.FootLink` 那一档），发它自己的 `clicked` 信号。
"""
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "code"))
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="qtseasons"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["EVO_DATA_DIR"] = str(_TMP)
import qt_guard  # noqa: F401  别弹浏览器（要赶在项目代码之前 import）


from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

import panel_seasons  # noqa: E402
import qt_seasons as S  # noqa: E402
import season_rules  # noqa: E402
import storage  # noqa: E402

app = QApplication.instance() or QApplication([])

#: 一格 15 个数（互相都对得上：伤害 ÷ 比赛 = 平均伤害、击杀 ÷ 阵亡 = 击杀/阵亡比、大的都不小于小的）
VALUES = {"games": 821, "wins": 47, "top5": 100, "damage": 500000, "damage_max": 4679, "damage_avg": 609.01,
          "kills": 1200, "deaths": 900, "kd": 1.33, "kills_max": 9, "knockdowns": 1500, "assists": 300,
          "win_streak": 6, "revives": 40, "respawns": 30}


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


# ---------- 夹具 ----------
def fresh_db(name):
    """一个临时库（赛季页只吃 `season_stats` 一张表 + 账号那张）。"""
    folder = _TMP / name
    folder.mkdir(parents=True, exist_ok=True)
    return storage.connect(folder / "evo.db")


def seed(conn, season=30, kind="all", season_name=None, player="Dogga", **over):
    """塞一项**待核对**（真走 `storage.save_season_pending`：同赛季同种的旧待核对会被替换，
    所以两项待核对要两个不同的赛季）。返回 stat_id。"""
    row = {"player_name": player, "season": season, "kind": kind, "season_name": season_name,
           "read_at": "2026-12-20 21:03:11", "status": "pending", "approx": None, "review_note": None,
           "edited": None, "account_id": None,
           **{f: over.pop(f, VALUES[f]) for f in season_rules.FIELDS}}
    row.update(over)
    return storage.save_season_pending(conn, row)


def add_saved(conn, season=29, kind="all", season_name="超频", player="Dogga", **over):
    """插一行**已保存**的（`save_season_pending` 只写 pending，所以走 SQL —— 网页那边是核对完点
    「保存」走 `storage.save_season`，这里要的是「库里本来就有已保存的行」那一档）。"""
    row = {"player_name": player, "season": season, "kind": kind, "season_name": season_name,
           "read_at": "2026-12-20 21:03:11", "status": "saved", "approx": None, "review_note": None,
           "edited": None, "account_id": None,
           **{f: over.pop(f, VALUES[f]) for f in season_rules.FIELDS}}
    row.update(over)
    conn.execute(f"INSERT INTO season_stats ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                 list(row.values()))
    conn.commit()
    return conn.execute("SELECT MAX(stat_id) AS id FROM season_stats WHERE status = 'saved'").fetchone()["id"]


def fire(toggle):
    """点表里那颗「全部 15 项 / 收起」（`:123` 那个 `<a class="detail-toggle">`）。"""
    toggle.clicked.emit(toggle.stat_id())
    return toggle


def ask_delete(page, stat_id):
    """`:28` 那个 `confirm(...)`：换成记一句话的（铁律 5 —— 不弹模态框）。返回问了什么。"""
    got = {}
    real = QMessageBox.question
    QMessageBox.question = lambda _p, _h, text, *_a, **_k: got.update(text=text) or QMessageBox.StandardButton.Ok
    try:
        page._delete(stat_id)
    finally:
        QMessageBox.question = real
    return got.get("text") or ""


def show(page):
    """摆进窗口量一次（`QFrame.sizeHint()` 是 0，不 show 一遍 `isVisible()` 全是 False）。"""
    page.resize(1280, 900)
    page.show()
    app.processEvents()
    return page


# ---------- ① 纯逻辑 ----------
def logic_checks():
    out = {}
    #: ⚠ 第 119 轮 `_season_import.html` 那三句照抄（`:16` `:17` `:19`）——
    #: 壳里原来把 `:17` 的尾巴接在 `:19` 后面、「以前的赛季」写成「以前打过的赛季」、
    #: `:16` 那句后面自己接了一截「（修改完成后刷新页面，查看最新读数）」
    import qt_notices_small as NS
    out["录入说明照抄"] = (
        NS.SEASON_DESC.format(minutes=20)
        == '点"开始录入"以后的 20 分钟里，在游戏里打开"数据"页、一个一个点以前的赛季，'
           'Evo 会把每个赛季的合计读下来。读到的先放在"赛季"页面待核对，你看过、点保存才算数')
    out["正在录入那一句照抄"] = NS.SEASON_DESC_ACTIVE.endswith("鼠标别停在数字上，弹出的说明框会挡住数字")
    out["两句尾巴不串"] = ("每读到一个响一声" not in NS.SEASON_DESC
                          and "每读到一个响一声" in NS.SEASON_DESC_ACTIVE)
    out["待核对那句照抄"] = NS.SEASON_COUNT == "当前有 {pending} 项待核对"
    out["desc 尾巴照抄"] = NS.SEASON_PENDING == "（现在有 {pending} 项待核对）"    # 第 154 轮 `:19` 那个尾巴
    out["三个格式化"] = (S.pct(12.34), S.dec(1.333), S.whole(4678.7)) == ("12.3%", "1.33", "4,679")
    out["算不出的三格"] = (S.pct(None), S.dec(None), S.whole(None)) == ("—", "—", "—")
    conn = fresh_db("logic")
    values, problem = S.form_values({"games": "1,234", "kd": "1.505", "deaths": ""})
    # ⚠ `1.505` 四舍五入到两位是 **1.5** 不是 1.51（二进制里 1.505 略小于它，`round` 是银行家舍入）
    out["15 格填成数字"] = (values["games"], values["kd"], values["deaths"], problem) == (1234, 1.5, None, None)
    out["千分位去掉了"] = values["games"] == 1234
    out["填错一句"] = S.form_values({"games": "1.5"})[1] == "“比赛”要填整数（填的是 1.5）"
    out["负数一句"] = S.form_values({"wins": "-3"})[1] == "“胜利”不能是负数"
    out["确认那句话"] = S.DELETE_CONFIRM.format(title="第 30 赛季 · 全部") == \
        "确定删除“第 30 赛季 · 全部”吗？删除后无法恢复（可以再录一次）。"
    # `save_clean`（`:199-208`）：一项对得上、一项对不上 → 只存那一项
    seed(conn, season=29, season_name="超频")                          # 干净的
    seed(conn, season=27, season_name="进化", damage=999999)           # 伤害 ÷ 比赛 ≠ 平均伤害 → 有原因
    rows = storage.season_rows(conn, "pending")
    out["两项都在"] = len(rows) == 2
    good = S.save_clean(conn, rows)
    out["保存全部只存干净的"] = (good, len(rows)) == (1, 2)
    out["干净的那一项存了"] = conn.execute(
        "SELECT status FROM season_stats WHERE season = 29").fetchone()["status"] == "saved"
    # `load_page` 那七个键
    sid_saved = add_saved(conn, season=28, season_name="烙印")
    data = S.load_page(conn)
    out["load_page 那七个键"] = all(key in data for key in ("mode", "pending", "clean", "shown", "career", "detail",
                                                            "saved_count", "players", "raw", "kind"))
    out["筛过的账号全在"] = len(data["raw"]) == 3 and data["saved_count"] == 2
    out["待核对剩那一项"] = len(data["pending"]) == 1 and data["clean"] == 0
    out["详情按 open 找"] = S.load_page(conn, opened=sid_saved)["detail"]["id"] == sid_saved
    # `?kind=ranked` 只看排位（`:118` 那个 `if r["kind"] == kind`）
    add_saved(conn, season=26, kind="ranked", season_name="排位")
    ranked = S.load_page(conn, kind="ranked")
    out["排位那一档"] = len(ranked["shown"]) == 1 and all(r["kind"] == "ranked" for r in ranked["shown"])
    out["全部那一档不含排位"] = all(r["kind"] == "all" for r in S.load_page(conn)["shown"])
    # 三种标题（`panel_seasons.title()`，页面上就是第一列）
    titles = [panel_seasons.title(row) for row in storage.season_rows(conn)]
    out["三种标题"] = any(t.endswith("（全部）") for t in titles) and any("排位" in t for t in titles) and \
        any(t.startswith("第 ") for t in titles)
    # 多账号：两个账号各一项（网页 `_mine()` 走 Flask 的 `current_account`，壳里传进来）
    multi = fresh_db("multi")
    seed(multi, season=30, season_name=None)
    seed(multi, season=29, season_name="超频")
    multi.execute("UPDATE season_stats SET account_id = 7 WHERE season = 30")
    multi.execute("UPDATE season_stats SET account_id = 8 WHERE season = 29")
    multi.commit()
    both = S.load_page(multi)
    one = S._mine(storage.season_rows(multi), 7, None)
    out["_mine 按账号筛"] = len(both["raw"]) == 2 and len(one) == 1 and one[0]["season"] == 30
    out["_mine 按名字筛"] = len(S._mine(storage.season_rows(multi), None, ["Dogga", "别人"])) == 2 and \
        S._mine(storage.season_rows(multi), None, ["Nobody"]) == []
    return out


# ---------- ② 组件 ----------
def widget_checks():
    out = {}
    conn = fresh_db("widgets")
    sid = seed(conn, season=30, season_name=None, damage=999999)   # 待核对（伤害对不上平均伤害 → 有原因）
    # 第二项：前 5 名是约数（2.82K），顺手把击杀/阵亡比也改成对不上的 ——
    # ⚠ 只标约数的话这一项**还是干净的**（`season_rules.issues` 里约数只是不拿来比大小，
    # 100 < 821 本来就对得上），「保存全部没问题的（0 项）」那颗就是亮的
    approx = seed(conn, season=29, season_name="超频", kd=2.5)
    conn.execute("UPDATE season_stats SET approx = 'top5' WHERE stat_id = ?", (approx,))
    conn.commit()
    add_saved(conn, season=28, season_name="烙印")
    page = show(S.build(conn))

    # --- `:45-47` 录入那一栏 ---
    out["录入那一栏"] = page.mode_card.accessibleName() == "录入历史赛季数据"
    out["没在录时是开始录入"] = page.import_box.button_text() == "开始录入" and page.import_box.active() is False
    out["这一页没有去核对"] = page.import_box.go_review_shown() is False   # `:46` 第三个参数没给

    # --- `:49-59` 待核对那一块的头 ---
    out["待核对 N"] = page.pending.title.text() == "待核对" and page.pending.count.text() == "2"
    out["保存全部那颗"] = page.pending.save_clean.text() == "保存全部没问题的（0 项）" and \
        not page.pending.save_clean.isEnabled()
    out["说明那一句"] = page.pending.help.text() == S.SEASON_HELP and "对不上的格子标了黄框" in S.SEASON_HELP and \
        "或者读错了就删除" in S.SEASON_HELP

    # --- `:10-24` 15 格 ---
    card = page.pending.card(sid)
    out["三行五列 15 格"] = len(card.form.cells) == 15 and \
        sum(len(line) for line in card.card()["cells"]) == 15
    out["每格的标签"] = [card.form.cell(f).label_text() for f in ("games", "top5", "kd")] == ["比赛", "前 5 名",
                                                                                            "击杀/阵亡比"]
    out["15 个数的 aria"] = card.form.accessibleName() == "第 30 赛季 · 全部的 15 个数"
    out["读于那一行"] = card.note.text() == "Dogga · 读于 12-20 21:03"
    out["标了黄框的三格"] = sorted(f for f, one in card.form.cells.items() if one.edit.property("warn")) == \
        ["damage", "damage_avg", "games"]
    out["黄框那三格有原因编号"] = card.form.cell("games").why_ids() == ["why-1-0"]
    out["原因那一行"] = card.issues.count() == 1 and "÷ 比赛 821" in card.issues.texts()[0]
    out["原因那行的 id"] = list(card.issues.rows) == ["why-1-0"]
    second = page.pending.card(approx)
    out["约那一枚"] = second.form.cell("top5").approx() and \
        second.form.cell("top5").approx_tip() == "游戏里只写了约数（如 2.82K）"
    out["没约的那格没有"] = second.form.cell("games").approx() is False
    out["约读屏念约数"] = second.form.cell("top5").tag.accessibleName() == "约数"

    # --- `:83-155` 历史赛季那张表 ---
    table = page.table()
    out["八列"] = [table.horizontalHeaderItem(i).text() for i in range(8)] == \
        ["赛季", "局数", "胜率", "前 5 率", "场均击杀", "击杀/阵亡比", "场均伤害", "详情"]
    saved_id = page.data()["shown"][0]["id"]
    out["表只有一行"] = table.rowCount() == 1 and table.item(0, 0).text() == "第 28 赛季 · 烙印（全部）"
    out["那一行是格式化过的"] = (table.item(0, 1).text(), table.item(0, 2).text(), table.item(0, 6).text()) == \
        ("821", "5.7%", "609")
    out["那一档是全部"] = page.saved.kind() == "all"

    # --- 详情展开（`:123-147`）---
    fire(table._toggles[saved_id])
    app.processEvents()
    detail = page.saved.detail()
    out["点开建了详情"] = detail is not None and detail.stat_id() == saved_id
    out["行跨了八列"] = table.detail_row() == 1 and table.columnSpan(1, 0) == 8
    out["按钮是保存修改"] = detail.save.text() == "保存修改" and detail.delete.text() == "删除"
    out["详情也有 15 格"] = len(detail.form.cells) == 15
    out["开关写着收起"] = table._toggles[saved_id].text() == "收起"
    fire(table._toggles[saved_id])
    app.processEvents()
    out["再点收起"] = page.opened() is None and page.saved.detail() is None and table.rowCount() == 1

    # --- 保存 / 删除（`:181-220`）---
    values = detail.values()
    page._save(saved_id, values)
    app.processEvents()
    out["保存一句"] = page.note_text() == "已保存：第 28 赛季 · 烙印（全部）"
    fire(table._toggles[saved_id])
    page._toggle(saved_id)
    app.processEvents()
    text = ask_delete(page, sid)
    out["删除确认那句"] = text == "确定删除“第 30 赛季 · 全部”吗？删除后无法恢复（可以再录一次）。"
    out["删掉了"] = len(page.data()["raw"]) == 2 and page.note_text().startswith("已删除")
    out["删完还剩一张卡"] = page.pending.cards_count() == 1
    out["填错就一句不存"] = page._save(approx, {"games": "1.5"}) == "没保存（第 29 赛季 · 超频（全部））：" \
        "“比赛”要填整数（填的是 1.5）"

    # --- `:91-94` 两句空态 ---
    blank = show(S.build(fresh_db("empty")))
    out["什么都没有那句"] = blank.saved.empty.text() == S.EMPTY_SAVED + S.EMPTY_START and \
        blank.saved.empty.isVisible()
    seed(blank._conn, season=30, season_name=None)
    blank.reload()
    app.processEvents()
    out["有待核对那句"] = blank.saved.empty.text() == S.EMPTY_SAVED + S.EMPTY_PENDING
    # 「存过、但这一档没有」那一档：`:93` 那个 `elif`（有已保存的行、当前档一行都没有）
    gap = show(S.build(fresh_db("gap")))
    add_saved(gap._conn, season=28, season_name="烙印", kind="all")
    gap.reload()
    app.processEvents()
    ranked_page = show(S.build(gap._conn, kind="ranked"))
    out["这一档还没有"] = ranked_page.saved.empty.text() == "还没有保存过排位的赛季。" and \
        ranked_page.saved.table.isVisible() is False

    # --- `.seg` 两个 tab（`:87-88`）---
    both = show(S.build(conn))
    before = both.saved.kind()
    ranked_btn = next(b for b in both.saved.seg.row.findChildren(QPushButton) if b.text() == "排位")
    ranked_btn.click()
    app.processEvents()
    out["切到排位"] = (before, both.kind()) == ("all", "ranked") and \
        all(r["kind"] == "ranked" for r in both.data()["shown"])
    out["看哪一种"] = both.saved.seg.accessibleName() == "看哪一种"

    # --- 保存全部没问题的（`:53-57`）---
    clean_db = fresh_db("clean")
    seed(clean_db, season=30, season_name=None)                    # 干净的
    seed(clean_db, season=29, season_name="超频", damage=1)         # 对不上
    clean_page = show(S.build(clean_db))
    out["有一颗能按"] = clean_page.pending.save_clean.text() == "保存全部没问题的（1 项）" and \
        clean_page.pending.save_clean.isEnabled()
    clean_page.pending.save_clean.click()
    app.processEvents()
    out["按下去存了 1 项"] = clean_page.note_text() == "已保存 1 项" and clean_page.pending.cards_count() == 1
    out["没有待核对那一块就收"] = show(S.build(fresh_db("none"))).pending.isVisible() is False

    # --- 玩家名字那句（`:153`）---
    two = fresh_db("two")
    add_saved(two, season=30, season_name=None, player="Dogga")
    add_saved(two, season=29, season_name="超频", player="Dogga2")
    two_page = show(S.build(two))
    out["两个名字"] = two_page.saved.players.text() == "这里有 Dogga、Dogga2 几个名字的数据"
    one = show(S.build(fresh_db("one")))
    add_saved(one._conn, season=30, season_name=None, player="Dogga")
    one.reload()
    app.processEvents()
    out["一个名字不出那句"] = one.saved.players.isVisible() is False

    # --- 录入那两颗 + `dirty`（`import_script` 那两个定时器的前提）---
    live = show(S.build(conn))
    import season_import

    season_import.stop()
    live.import_box.asked_start.emit("")
    app.processEvents()
    out["开始录入"] = live.import_box.active() is True and live.import_box.button_text() == "结束录入" and \
        live.note_text().startswith("录入倒计时已开启（到 ") and live.import_box.live_text().startswith("正在录入 · 还剩 ")
    live.import_box.asked_stop.emit("")
    app.processEvents()
    out["结束录入"] = live.import_box.active() is False and live.note_text() == "已结束录入"
    card = live.pending.card(page.data()["pending"][0]["id"])
    cell = card.form.cell("games")
    cell.edit.textEdited.emit("777")     # ⚠ `textEdited` 要自己带上那个 str（网页的 `input` 事件）
    app.processEvents()
    out["改了一格就算在改"] = live.import_box.dirty() is True
    live._save(page.data()["pending"][0]["id"], card.values())
    app.processEvents()
    out["存完就不算了"] = live.import_box.dirty() is False
    live.set_theme("light")
    app.processEvents()
    out["换主题不炸"] = live._theme == "light" and live.grab().width() > 0

    out["不弹浏览器"] = not qt_guard.BROWSER_OPENED
    return out


def main():
    """两组全过 → 退出码 0。

    ⚠ 尾巴是 `sys.exit(0 if good == total else 1)`（铁律 4）：`tests/run_all.py` 的 `run_one()`
    是 `0 if ok else 1`，整数 0 是假 —— 回 0 会变成 ❌。
    """
    groups = (("① 纯逻辑", logic_checks), ("② 组件", widget_checks))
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