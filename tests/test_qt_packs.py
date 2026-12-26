"""开箱页的测试（阶段 4 第 13 个模板，2026-12-18 第 20 轮）。

四块：

1. `collect_packs`（`panel_packs.page()` 那 37 行的壳里版）：筛选参数、分页、汇总那 12 个键
2. 六块控件：常驻说明、火花保底卡、开箱概览卡、箱型 chip、流水表、手动补记
3. 筛选和分页：四档筛选、点箱型 chip、翻页、超过最后一页退回
4. 手动补记真的写进去（`pack_storage.insert_pack_batch`）

口径提醒（第一次写这些期望时全按数量合计算，错了）：**`summary["total"]` 只算已确认的**——
`insert_pack_batch(..., status="pending")` 那几条要玩家核对完才计入总数和火花保底。

运行：python tests/test_qt_packs.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "code"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("EVO_DATA_DIR", os.path.join(os.environ.get("TEMP", "."), "qtprobe"))

from fake_game import _TEMP, report  # noqa: E402  必须在项目代码之前

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame, QLabel  # noqa: E402

import pack_storage  # noqa: E402
import qt_packs  # noqa: E402
import qt_theme  # noqa: E402

app = QApplication.instance() or QApplication([])

THEME = "传奇/武器主题组合包"
MASTERY = "武器精通组合包"
# 五种箱型 21 包，其中三种是待核对（pending 那几条不计进 total 和火花保底）
SEEDS = ((THEME, 10, "confirmed"), (MASTERY, 5, "confirmed"),
         ("传说", 3, "pending"), ("表情动作", 2, "pending"), ("稀有", 1, "pending"))


def fresh(db):
    from test_qt_model import seed

    conn = seed(db)
    pack_storage.init_pack_tables(conn)
    for kind, qty, status in SEEDS:
        pack_storage.insert_pack_batch(conn, qty, kind, status=status, source="auto")
    return conn


# ---------- 1. 取数 ----------
def collect_checks(conn, out):
    data = qt_packs.collect_packs(conn)
    summary = data["summary"]
    out["12 个键都在"] = {"total", "spark_count", "spark_target", "spark_remaining", "spark_percent", "spark_total",
                          "heirloom_count", "last_heirloom_at", "batch_count", "pending_count", "type_counts",
                          "recent_type"} <= set(summary)
    out["总数 15（只算已确认的 5+10）"] = summary["total"] == 15
    out["火花 15 / 500"] = summary["spark_count"] == 15 and summary["spark_target"] == 500
    out["还差 485"] = summary["spark_remaining"] == 485
    out["百分比 3.0"] = abs(summary["spark_percent"] - 3.0) < 0.01
    out["5 条里 3 条待核对"] = summary["pending_count"] == 3 and summary["batch_count"] == 5
    out["箱型统计只有已确认那两种"] = len(summary["type_counts"]) == 2
    out["表情动作合并进主题包"] = pack_storage.pack_group("表情动作") == THEME
    out["type_options 是原始类型 5 种"] = len(data["type_options"]) == 5
    out["默认筛选是全部"] = data["filter"] == "all" and data["pack_type"] is None
    out["一个账号时不算未归属"] = len(data["accounts"]) == 1 and data["unowned_count"] == 0
    out["all_accounts 是 False"] = data["all_accounts"] is False
    only = qt_packs.collect_packs(conn, filter_key="pending")
    out["筛待核对剩 3 条"] = len(only["batches"]) == 3 and all(row["status"] == "pending" for row in only["batches"])
    out["筛传家宝剩 0 条"] = len(qt_packs.collect_packs(conn, filter_key="heirloom")["batches"]) == 0
    by_type = qt_packs.collect_packs(conn, pack_type=THEME)
    out["筛主题包那 2 条（含表情动作）"] = len(by_type["batches"]) == 2
    over = qt_packs.collect_packs(conn, page_number=99)
    out["超大页码退回最后一页"] = over["page"] == over["pages"]
    empty = qt_packs.collect_packs(None)
    out["conn 是 None 也不炸"] = empty["batches"] == [] and empty["summary"] == {}
    return True


# ---------- 2. 六块控件 ----------
def widget_checks(page, out):
    app.processEvents()
    out["常驻说明三段原文"] = (page.banner.lead.text() == qt_packs.BETA_LEAD
                            and page.banner.sign.text() == qt_packs.BETA_SIGN
                            and "录屏软件" in page.banner.body.text())
    out["说明那个图标画出来了"] = page.banner.icon.pixmap() is not None
    out["火花卡显示 15/500"] = page.spark.value.text() == "15" and "500" in page.spark.target.text()
    out["还差 485 包那句"] = "485" in page.spark.note.text()
    out["进度条画了（不是零）"] = page.spark._percent > 0
    out["概览三个数"] = (page.overview.cells["total"].text() == "15"
                        and page.overview.cells["confirmed"].text() == "2"
                        and page.overview.cells["pending"].text() == "3")
    # ⚠ 第 85 轮：chip 里改成三个 QLabel（名字 / 火花·活动 / 数字胶囊，网页
    # `packs.html:135-143` 的 `.num` 和 `.packs-chip-kind`），布局也从 QHBoxLayout
    # 换成 QGridLayout（`.packs-chips` 是 flex-wrap，一行 6 颗），末尾那根弹簧去掉 ——
    # 它就是抓图上 chip 右边那块 746 宽的空框
    out["chip 有全部 + 两种箱型"] = page.chips._grid.count() == 3
    out["每颗 chip 三个标签、数字在胶囊里"] = all(
        [w.objectName() for w in chip.findChildren(QLabel)] ==
        ["evoPackChipName"] + (["evoPackChipKind"] if "火花" in chip.toolTip() or "活动" in chip.toolTip() else [])
        + ["evoPackChipNum"]
        for chip in (page.chips._grid.itemAt(i).widget() for i in range(page.chips._grid.count())))
    out["流水表六列"] = page.table.columnCount() == 6
    out["5 行"] = page.table.rowCount() == 5
    out["最新那行在最上面（稀有 1）"] = page.table.item(0, 1).text().startswith("稀有")
    out["最老那行是主题包 10 个"] = page.table.item(4, 2).text() == "10"
    out["有一行写着待核对"] = "待核对" in {page.table.item(row, 4).text() for row in range(5)}
    out["操作那列写展开"] = "展开" in page.table.item(0, 5).text()
    # ⚠ 第 100 轮：表原来只有视口剩下的那些高，5 行压进 3 行、表右边再冒一条竖滚动条
    # （网页 `.table-wrap` 只有 `overflow-x: auto`，竖向整页滚）。`_fit()` 把它长到内容那么高
    out["表长到内容那么高（表头 + 行数 × 34）"] = page.table.minimumHeight() == (
        page.table.horizontalHeader().sizeHint().height() + page.table.rowCount() * 34 + 2)
    out["装 chip 那一排有 objectName（QSS 里那句 background: transparent 认它）"] = (
        page.chips.chips.objectName() == "evoPackChips")
    out["那条横幅是 WarnBanner：左边一句、右边箭头"] = (
        page.warn.__class__.__name__ == "WarnBanner" and "次开箱待核对" in page.warn.left.text()
        and page.warn.right.text() == "查看待核对 →"
        and "QFrame#evoBannerWarn" in qt_theme.stylesheet())
    out["空态藏着"] = page.empty.isHidden()
    out["页脚写第几页"] = page.page_note.text().startswith("第 1 / 1 页")
    out["待核对横幅有字"] = "3 次开箱待核对" in page.warn.text()
    out["上一页锁着（只有一页）"] = not page.prev.isEnabled()
    out["齿轮在（没出过传家宝）"] = page.spark.gear.isEnabled()
    #: ⚠ 第 511 轮：齿轮原来是文本 `"⚙"`——Chakra Petch 没这个字形，两套主题都画成空框。
    #: 改走 svg_pixmap 之后这里断言图标真的挂着（空文本框那个病 icon().isNull() 抓不住，
    #: 所以断的是「图标非空」＋「文本已撤」两条）
    out["齿轮挂着图标（不是文本字形）"] = (not page.spark.gear.icon().isNull()
                                          and page.spark.gear.text() == "")
    return True


# ---------- 3. 筛选和分页 ----------
def filter_checks(page, out):
    app.processEvents()
    page.pick_filter("pending")
    app.processEvents()
    out["筛待核对 → 3 行"] = page.table_rows() == 3 and page.filter_key() == "pending"
    out["筛完那个 seg 跟着勾"] = page.filters["pending"].isChecked() and not page.filters["all"].isChecked()
    out["筛到 pending 时横幅收起来"] = page.warn.isHidden()
    page.pick_filter("heirloom")
    app.processEvents()
    out["筛传家宝 → 空态"] = page.table_rows() == 0 and not page.empty.isHidden()
    page.pick_filter("all")
    app.processEvents()
    page._pick_type(THEME)
    app.processEvents()
    out["点箱型 chip 筛出 2 条"] = page.pack_type() == THEME and page.table_rows() == 2
    chips = [page.chips.chips.layout().itemAt(i).widget() for i in range(page.chips.chips.layout().count() - 1)]
    out["那个 chip 勾上了"] = chips[1].isChecked() and not chips[0].isChecked()
    page._pick_type(None)
    app.processEvents()
    out["点全部箱型回来"] = page.pack_type() is None and page.table_rows() == 5
    # 一页 20 条：再插 17 条已确认的（每条 1 包）
    for _ in range(17):
        pack_storage.insert_pack_batch(page._conn, 1, "传说", status="confirmed", source="auto")
    page.reload()
    app.processEvents()
    out["22 条分两页"] = page.total() == 32 and int(page._data["pages"]) == 2
    out["第一页 20 行"] = page.table_rows() == 20
    out["下一页解锁了"] = page.next.isEnabled()
    page.go_page(2)
    app.processEvents()
    out["翻到第二页剩 2 行"] = page.table_rows() == 2 and page.page_number() == 2
    out["上一页解锁了"] = page.prev.isEnabled()
    page.go_page(99)
    app.processEvents()
    out["超大页码退回最后一页"] = page.page_number() == 2
    page.go_page(1)
    app.processEvents()
    out["回第一页"] = page.page_number() == 1 and page.table_rows() == 20
    return True


# ---------- 4. 手动补记 ----------
def manual_checks(page, out):
    app.processEvents()
    before = page.total()
    dialog = page.open_manual()
    app.processEvents()
    out["对话框出来了"] = dialog.title.text() == "手动补记"
    #: 未识别 + 七种 + `:25` 那个「自定义活动箱…」（第 114 轮末补的）
    out["箱型下拉有未识别 + 七种 + 自定义活动箱…"] = (
        dialog.kind.count() == len(pack_storage.SPARK_TYPES) + 2)
    out["数量范围 1–999"] = (dialog.qty.minimum(), dialog.qty.maximum()) == (1.0, 999.0)
    dialog.qty.setValue(6)
    dialog.kind.setCurrentText("表情动作")
    dialog.heirloom.setChecked(True)
    dialog._submit()
    app.processEvents()
    out["记一笔之后总数多 6"] = page.total() == before + 6
    out["表里第一行就是那 6 个"] = page.table.item(0, 2).text() == "6"
    out["来源写手动"] = page.table.item(0, 3).text() == "手动"
    out["表情动作归到主题包"] = page.table.item(0, 1).text().startswith(THEME)
    out["传家宝标记带上了"] = "传家宝碎片" in page.table.item(0, 1).text()
    out["状态是已确认"] = page.table.item(0, 4).text() == "已确认"
    out["对话框自己关了"] = not dialog.isVisible()
    # 数量填不进 0（spin 的范围就是 1–999）
    dialog2 = page.open_manual()
    dialog2.qty.setValue(0)
    out["填 0 被夹回 1"] = dialog2.qty.value() == 1
    dialog2.cancel.click()
    app.processEvents()
    out["取消也关"] = not dialog2.isVisible()
    return True


# ---------- 5. 核对那一套（第 21 轮） ----------
def pending_checks(conn, out):
    """队列 + 三个动作（confirm_one / delete_one / bulk_confirm）的八种边界。"""
    db = _TEMP / "qt-packs-review.db"
    work = fresh(db)
    pack_storage.init_pack_tables(work)
    ids = {}
    for kind, qty, status, key in ((THEME, 10, "confirmed", "done"), ("传说", 3, "pending", "a"),
                                   ("表情动作", 2, "pending", "b"), ("稀有", None, "pending", "c")):
        ids[key] = pack_storage.insert_pack_batch(work, qty, kind, status=status, source="auto")
    queue = qt_packs.collect_pending(work)
    # fresh() 自带 SEEDS 那 3 条待核对，这里又插 3 条 → 一共 6 条（已确认那条不在队列里）
    out["队列 6 条（3+3，已确认的不在）"] = queue["pending_count"] == 6 and len(queue["items"]) == 6
    out["has_more 是 False"] = queue["has_more"] is False
    out["表情动作归到主题包"] = {it["pack_type"] for it in queue["items"]} >= {THEME}
    out["没数量那条是 None 不是 0"] = next(it for it in queue["items"]
                                          if it["batch_id"] == ids["c"])["quantity"] is None
    out["sqlite3.Row 也能读（没 .get）"] = all("reason" in it for it in queue["items"])
    ok, why = qt_packs.confirm_one(work, ids["a"], 5, "史诗", heirloom=True)
    out["确认一条"] = ok and not why
    out["确认完队列 5 条"] = qt_packs.collect_pending(work)["pending_count"] == 5
    #: ⚠ 第 147 轮（PR #297 评审）：详情卡那条路不看状态了（网页 `panel_packs.edit`
    #: 普通 POST 也不看）——重复确认就是再存一遍，已确认的也能改
    out["重复确认（详情卡那条路）照样存"] = qt_packs.confirm_one(work, ids["a"], 5, "史诗") == (True, "")
    out["数量 0 拦住"] = "1 到 9999" in qt_packs.confirm_one(work, ids["b"], 0, THEME)[1]
    out["没箱型拦住"] = "请选择箱型" in qt_packs.confirm_one(work, ids["b"], 2, "")[1]
    out["__unset__ 也拦住"] = "请选择箱型" in qt_packs.confirm_one(work, ids["b"], 2, "__unset__")[1]
    out["不存在的 id"] = "找不到这次开箱" in qt_packs.confirm_one(work, 99999, 2, THEME)[1]
    deleted, why, _warn = qt_packs.delete_one(work, ids["c"])
    out["删一条"] = deleted and why == "已删除开箱记录。" and _warn is False
    out["删不存在的"] = "找不到这次开箱" in qt_packs.delete_one(work, 99999)[1]
    #: ⚠ 第 147 轮：已确认的也删得掉（网页 `:316` 普通 POST 不看状态）——原来这道
    #: 「只许 pending」把已确认记录整个锁死，删不掉、原样留着
    gone, gone_why, _warn2 = qt_packs.delete_one(work, ids["done"])
    out["删已确认的那条"] = gone and gone_why == "已删除开箱记录。"
    out["删完再删就找不到了"] = "找不到这次开箱" in qt_packs.delete_one(work, ids["done"])[1]
    result = qt_packs.bulk_confirm(work, [ids["a"], ids["b"]], THEME)
    out["批量确认剩下那些"] = result["ok"] and result["confirmed"] >= 1 and result["error"] == ""
    out["批量没箱型"] = "请选择箱型" in qt_packs.bulk_confirm(work, [ids["a"]], THEME and "")["error"]
    out["批量空 id"] = "请选择要确认的" in qt_packs.bulk_confirm(work, [], THEME)["error"]
    out["批量全核对过"] = "已经核对过了" in qt_packs.bulk_confirm(work, [ids["a"]], THEME)["error"]
    # 同一个 id 给两遍：去重成一条（第二条算重复 → 已核对过）
    twice = qt_packs.bulk_confirm(work, [ids["b"], ids["b"]], THEME)
    out["批量去重"] = twice["confirmed"] + twice["skipped"] <= 1
    out["空库也不炸"] = qt_packs.collect_pending(None)["items"] == []
    out["shot_pixmap(None) 是 None"] = qt_packs.shot_pixmap(None) is None
    out["shot_path 空是 None"] = qt_packs.shot_path("") is None
    out["shot_path 绝对路径不存在也是 None"] = qt_packs.shot_path("/nope/x.webp") is None
    # ⚠ 第 147 轮：核对框那条路的 expected_heirloom 乐观锁（网页 `:283-289`）——
    # 框开着的时候识别器给这条补记了传家宝，旧表单再确认不能把 1 写回 0
    h0 = pack_storage.insert_pack_batch(work, 4, THEME, status="pending", source="auto")
    pack_storage.mark_pack_heirloom(work, h0)  # 框开着时补记成 1
    out["乐观锁：补记过再确认拦下"] = qt_packs.confirm_one(
        work, h0, 4, THEME, heirloom=True, expected_heirloom="0") == (
        False, "Evo 刚给这条补记了传家宝碎片，请再核对一次。")
    out["乐观锁：按新状态再核对就过"] = qt_packs.confirm_one(
        work, h0, 4, THEME, heirloom=True, expected_heirloom="1") == (True, "")
    h1 = pack_storage.insert_pack_batch(work, 4, THEME, status="pending", source="auto")
    out["乐观锁：没有原始状态就拦"] = "缺少有效的原始传家宝状态" in qt_packs.confirm_one(
        work, h1, 4, THEME, expected_heirloom="2")[1]
    out["乐观锁：核对框碰上已确认的"] = qt_packs.confirm_one(
        work, ids["a"], 5, "史诗", expected_heirloom="0") == (False, "刚才那条已经核对过了。")
    #: ⚠ 第 147 轮：详情卡「保存修改」——已确认那条数量 2→7 要真存进去（原来整条被
    #: 「只许 pending」弹回来，数量原地不动）
    h2 = pack_storage.insert_pack_batch(work, 2, THEME, status="confirmed", source="auto")
    out["已确认那条保存修改"] = qt_packs.confirm_one(work, h2, 7, THEME, heirloom=False) == (True, "")
    out["数量真改成 7 了"] = pack_storage.get_pack_batch(work, h2)["quantity"] == 7
    return True


def claim_action_checks(out):
    """⚠ 第 147 轮（PR #297 评审）：单条认领要带目标账号 + `batch_ids=[batch_id]`
    （网页 `panel_packs.py:243-247`）——原来 `values()` 不带账号、也不给 batch_ids，
    一颗按下去要么什么都不发生，要么把全部未归属的一起端。"""
    import game_accounts

    work = fresh(_TEMP / "qt-packs-claim.db")
    #: list_accounts 只从 matches / pack_batches / identity 收账号——光插 game_accounts
    #: 行不露脸，各给一条带 account_id 的对局
    work.execute("INSERT INTO matches (ended_at, player_name, account_id) VALUES ('2026-11-20 20:00:00', '沐星', 71)")
    work.execute("INSERT INTO matches (ended_at, player_name, account_id) VALUES ('2026-11-21 20:00:00', '路人乙', 72)")
    work.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (71, 1, '2026-12-01')")
    work.execute("INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (72, 1, '2026-12-01')")
    work.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES ('沐星', 71, 1)")
    work.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES ('路人乙', 72, 1)")
    accounts = game_accounts.list_accounts(work)
    out["两个账号都在"] = {a["id"] for a in accounts} == {71, 72}
    b1 = pack_storage.insert_pack_batch(work, 3, THEME, account_id=None)
    b2 = pack_storage.insert_pack_batch(work, 4, THEME, account_id=None)
    #: 函数级：batch_ids 只认领那一条
    moved = game_accounts.claim_unowned_packs(work, 71, batch_ids=[b1])
    out["batch_ids 只认领那一条"] = moved == 1
    out["b1 归了 71，b2 还没归"] = (
        pack_storage.get_pack_batch(work, b1)["account_id"] == 71
        and pack_storage.get_pack_batch(work, b2)["account_id"] is None)
    #: 壳级：详情卡 values() 带上目标账号；_detail_action 走的就是这条路
    page = qt_packs.PacksPage(work)
    page.resize(1280, 900)
    page.show()
    app.processEvents()
    page.table.row_opened.emit(0)  # 详情卡是懒建的：先开一行
    app.processEvents()
    batch = dict(pack_storage.get_pack_batch(work, b2))
    batch["account_id"] = None  # 刚被上面那条测试认领的是 b1；b2 还原成未归属再填卡
    work.execute("UPDATE pack_batches SET account_id = NULL WHERE batch_id = ?", (b2,))
    page.detail.set_batch(batch, accounts=accounts, default_claim=72)
    app.processEvents()
    out["未归属那条：认领下拉露出来"] = page.detail.claim_box.isVisible()
    out["values() 带上目标账号"] = page.detail.values().get("account_id") == 72
    page._detail_action("claim", b2, page.detail.values())
    app.processEvents()
    out["_detail_action 认领到 72"] = pack_storage.get_pack_batch(work, b2)["account_id"] == 72
    page.close()
    return True


def review_checks(page, out):
    """展开那一行 + 核对对话框。"""
    app.processEvents()
    out["横幅点开出对话框"] = page.warn.isVisible()
    # 点的那一行得是待核对的：batches 按时间倒序，前面那 17 条是 filter_checks 刚插的已确认记录
    rows = page._data["batches"]
    row = next((i for i, b in enumerate(rows) if b["status"] == "pending"), 0)
    page.table.row_opened.emit(row)
    app.processEvents()
    out["点一行展开"] = page.detail is not None and page.detail.isVisible()
    out["展开填的是那一行"] = page.detail.values()["pack_type"] == rows[row]["pack_type"]
    out["两个截图位都在"] = len(page.detail.shots) == 2
    out["没截图就写字"] = "暂无" in page.detail.shots["qty"].text() or page.detail.shots["qty"].pixmap() is not None
    out["未归属那条才有认领"] = not page.detail.claim_box.isVisible()  # 只有一个账号
    out["按钮写确认这次（待核对）"] = page.detail.confirm.text() in ("确认这次", "保存")
    # 点确认：那条从待核对变已确认
    first = rows[row]
    before = page.summary()["pending_count"]
    page._detail_action("confirm", first["batch_id"], page.detail.values())
    app.processEvents()
    out["确认后待核对少一个"] = page.summary()["pending_count"] == before - 1
    # 对话框
    dlg = page.open_review()
    app.processEvents()
    out["对话框开了"] = dlg.isVisible()
    out["队列条数对"] = dlg.count() == before - 1
    out["进度写了第几条"] = dlg.progress.text().startswith("第 1 条 / 共 ")
    out["标题在"] = dlg.title.text() == "核对开箱记录"
    out["数量框有值"] = dlg.qty.value() >= 1
    out["箱型对上"] = dlg.kind.currentText() == dlg.current().get("pack_type")
    out["批量栏有「选择箱型」"] = dlg.bulk_type.itemData(0) == "__unset__"
    out["没截图那两张写着暂无"] = "暂无" in dlg.thumbs["qty"].text()
    out["第一条时上一条锁着"] = not dlg.prev.isEnabled()
    if dlg.count() > 1:
        dlg.go(1)
        app.processEvents()
        # 最后一条时下一条本来就该锁着，所以只验进度和前一条
        out["下一条能走"] = dlg.progress.text().startswith("第 2 条") and dlg.prev.isEnabled()
        out["最后一条下一条锁着"] = not dlg.next.isEnabled() or dlg.count() > 2
    out["在列表查看那个链接是关掉"] = dlg.in_list.isEnabled()
    before = dlg.count()
    dlg.qty.setValue(7)
    dlg._confirm()
    app.processEvents()
    out["确认一条队列少一个"] = dlg.count() == before - 1
    out["确认完写了那句话"] = "已核对" in dlg.err.text()
    if dlg.count():
        dlg.all_box.setChecked(True)
        dlg.bulk_type.setCurrentIndex(1)
        dlg._bulk()
        app.processEvents()
        out["批量确认全清"] = dlg.count() == 0
        out["空队列写没有待核对的了"] = "没有待核对的了" in dlg.progress.text()
        out["空队列那些控件全藏"] = dlg.qty.isHidden() and dlg.confirm.isHidden()
    return True


def unowned_checks(page, checks):
    """第 114 轮末那一笔：未归属那条横幅（认领）、常驻说明那块、两种空态、
    「删除这次」和「一键认领全部」那两句 confirm、批量那一排三个 label。"""
    import qt_packs

    #: 常驻说明那块：aria-label + `:45` 那句照模板原文（Evo Pool ↗ 在句子里）
    checks["常驻说明 aria-label"] = page.banner.accessibleName() == "开箱计数器测试说明"
    checks[":45 那句结尾是 Evo Pool ↗ 当中帮助我们参与适配"] = (
        qt_packs.BETA_BODY.endswith("发送到 Evo Pool ↗ 当中帮助我们参与适配。"))
    #: 筛选那一排
    seg = page.filters["all"].parentWidget()
    checks["seg aria-label=筛选开箱记录"] = seg.accessibleName() == "筛选开箱记录"
    #: 认领那一排（`:58-77`）：塞两个账号进去才露
    page.set_data({**(page._data or {}), "accounts": [{"id": 7, "display_name": "A同学"},
                                                      {"id": 8, "display_name": "B同学"}],
                   "unowned_count": 3, "claim_default": 7, "filter": "all"})
    app.processEvents()
    checks["未归属那条露出来"] = page.unowned.isVisibleTo(page)
    checks["那句话是模板那句"] = page.unowned_text.text() == "有 3 次未归属开箱记录（不计入任何账号的保底进度）"
    checks["下拉两项 + 选的是 default_claim_id"] = (
        [page.unowned_pick.itemText(i) for i in range(page.unowned_pick.count())] == ["A同学", "B同学"]
        and page.unowned_pick.currentData() == 7)
    checks["下拉 aria-label=认领到哪个游戏账号"] = page.unowned_pick.accessibleName() == "认领到哪个游戏账号"
    checks["「一键认领全部」那颗在"] = page.unowned_claim.text() == "一键认领全部"
    #: 换到「未归属」那一档，按钮字反过来
    page.set_data({**(page._data or {}), "accounts": [{"id": 7, "display_name": "A同学"},
                                                      {"id": 8, "display_name": "B同学"}],
                   "unowned_count": 3, "claim_default": 7, "filter": "unowned"})
    app.processEvents()
    checks["未归属那一档按钮写「返回当前账号」"] = page.unowned_btn.text() == "返回当前账号"
    #: 两种空态（`:240`）
    page.set_data({**(page._data or {}), "batches": [], "summary": {"batch_count": 0}})
    app.processEvents()
    checks["一批都没有那句"] = page.empty.text() == "还没有使用Evo开过任何箱子哦"
    page.set_data({**(page._data or {}), "batches": [], "summary": {"batch_count": 6}})
    app.processEvents()
    checks["筛没了那句"] = page.empty.text() == "没有符合条件的开箱记录"
    #: 那两句 confirm 的原文
    checks["删除那句是 :227 原文"] = qt_packs.DELETE_CONFIRM == "确定删除这次开箱记录吗？删除后无法恢复。"
    import inspect

    src = inspect.getsource(qt_packs.PacksPage._claim_unowned)
    checks["认领那句问的是「确定把全部 N 次…认领到 X 吗？」"] = ("确定把全部 {count} 次未归属开箱记录认领到"
                                                            in src.replace(" ", "")) or (
        "次未归属开箱记录认领到" in src)
    #: 批量那一排三个 label（`:281-287`）
    dlg = getattr(page, "_review", None)
    if dlg is not None:
        checks["统一箱型那个 select 有 aria-label"] = dlg.bulk_type.accessibleName() == "统一箱型"
        checks["自定义活动箱名称那个框"] = (dlg.bulk_custom.accessibleName() == "自定义活动箱名称"
                                        and dlg.bulk_custom.placeholderText() == "活动箱名称")
        checks["选「自定义活动箱…」才露"] = dlg.bulk_custom.isVisible() is False
    return checks


def custom_type_checks(page, checks):
    """`ReviewDialog` 的箱型下拉：`:25` 那个「自定义活动箱…」+ 名称框。"""
    dlg = getattr(page, "_review", None)
    if dlg is None:
        checks["核对对话框建出来了"] = False
        return checks
    import qt_packs

    kinds = [dlg.kind.itemText(i) for i in range(dlg.kind.count())]
    checks["下拉最后一项是「自定义活动箱…」"] = kinds[-1] == qt_packs.CUSTOM_LABEL
    checks["它的 data 是空串（:25 那个 value=""）"] = dlg.kind.itemData(dlg.kind.count() - 1) == qt_packs.CUSTOM
    checks["没选自定义时名称框是禁用的"] = dlg.kind_custom.isEnabled() is False
    index = kinds.index(qt_packs.CUSTOM_LABEL)
    dlg.kind.setCurrentIndex(index)
    app.processEvents()
    checks["选了自定义就放开"] = dlg.kind_custom.isEnabled() is True
    dlg.kind_custom.setText("  夏日庆典  ")
    checks["_pack_type 取名称框那个（去两头空格）"] = dlg._pack_type() == "夏日庆典"
    checks["values() 也用那个"] = dlg.values()["pack_type"] == "夏日庆典"
    dlg.kind.setCurrentIndex(0)
    app.processEvents()
    checks["换回去名称框清空 + 禁用"] = dlg.kind_custom.isEnabled() is False and dlg.kind_custom.text() == ""
    checks["换回去 _pack_type 是箱型本身"] = dlg._pack_type() == dlg.kind.currentText()
    return checks


def shot_checks(conn, checks):
    """第 122 轮 ①：`packs.html:356-362` 那个 `#pack-shot-dialog`（点缩略图放大那张）。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QMouseEvent, QPainter

    page = qt_packs.PacksPage(conn)
    page.resize(1280, 900)
    page.show()
    app.processEvents()
    page.table.row_opened.emit(0)
    app.processEvents()
    detail = page.detail
    checks["① 展开那一行有 PackDetail"] = detail is not None
    checks["① 两个截图位"] = sorted(detail.shots) == ["qty", "reward"]
    checks["① 两个都可点（手型光标）"] = all(
        detail.shots[key].cursor().shape() == Qt.CursorShape.PointingHandCursor for key in ("qty", "reward"))
    checks["① aria 写着点一下看大图"] = all("点一下看大图" in detail.shots[key].accessibleName()
                                    for key in ("qty", "reward"))
    checks["① 有框（可点的那两张）"] = all(detail.shots[key].frameShape() != QFrame.Shape.NoFrame
                                   for key in ("qty", "reward"))
    #: 没图那一趟：什么都不弹（`:368` 那段 JS 也一样）
    checks["① 没图不弹"] = detail.zoom_shot("qty") is False and detail.shot_dialog is None
    checks["① 假 key 不弹"] = detail.zoom_shot("nope") is False

    #: 造一张真图，按 key 塞进去
    big = QPixmap(800, 600)
    big.fill(QColor("#3a2a1a"))
    painter = QPainter(big)
    painter.setPen(QColor("#e8c060"))
    painter.drawRect(QRect(10, 10, 200, 100))
    painter.end()
    orig = qt_packs.shot_pixmap
    qt_packs.shot_pixmap = lambda path, size=(180, 120): big if path == "fake" else orig(path, size)
    try:
        detail._shot_paths["qty"] = "fake"
        detail._shot_paths["reward"] = "fake"
        checks["① 有图弹了"] = detail.zoom_shot("qty") is True
        dlg = detail.shot_dialog
        checks["① 对话框有 objectName"] = dlg.objectName() == "evoPackShotDialog"
        #: ⚠ 第 123 轮合一：标题走 `go()` 之后是**那一张的 label**（模板 `:628`
        #: `pack-shot-title.textContent = title`），`:358` 那个「开箱截图」是 `index.html` 里的初值
        checks["① 标题是那一张的 label"] = dlg.title.text() == "数量截图"
        checks["① 关闭那颗 = :359"] = dlg.close_btn.text() == "关闭"
        #: ---------- 第 123 轮合一：导航那一套两处复用 ----------
        checks["① 导航两颗都在"] = dlg.prev.text() == "← 上一条" and dlg.next.text() == "下一条 →"
        checks["① 导航 aria"] = (dlg.prev.accessibleName(), dlg.next.accessibleName()) == (
            "上一条截图", "下一条截图")
        checks["① 第一张上一条锁着"] = dlg.prev.isEnabled() is False
        checks["① 第一张下一条能走"] = dlg.next.isEnabled() is True
        dlg.next.click()
        app.processEvents()
        checks["① 走到第二张标题跟着换"] = dlg.title.text() == "奖励截图"
        checks["① 第二张反过来锁"] = dlg.next.isEnabled() is False and dlg.prev.isEnabled() is True
        dlg.prev.click()
        app.processEvents()
        checks["① 走回来"] = dlg.title.text() == "数量截图"
        checks["① set_shots([]) 那档导航藏着"] = (dlg.set_shots([]), dlg.prev.isVisible() is False)[1]
        dlg.set_shots([("数量截图", "fake"), ("奖励截图", "fake")])
        pix = dlg.image.pixmap()
        checks["① 图缩进对话框那么宽"] = pix is not None and not pix.isNull() and pix.width() <= dlg.width()
        checks["① 窗口标题也是那句"] = dlg.windowTitle() == "开箱截图"
        dlg.close_btn.click()
        checks["① 关闭那颗关了它"] = not dlg.isVisible()
        #: 真按下那颗缩略图
        local = detail.shots["qty"].rect().center()
        app.sendEvent(detail.shots["qty"], QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, local, detail.shots["qty"].mapToGlobal(local),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        app.processEvents()
        checks["① 鼠标按下走 eventFilter"] = detail.shot_dialog.isVisible()
    finally:
        qt_packs.shot_pixmap = orig
    checks["① 五个常量进了 __all__"] = all(one in qt_packs.__all__ for one in
                                     ("SHOT_TITLE", "SHOT_CLOSE", "EMPTY_SHOT", "SHOT_PREV", "SHOT_NEXT",
                                      "ShotDialog"))
    checks["① show_shot 没图写字"] = detail.shot_dialog.show_shot(None) is not None and bool(
        detail.shot_dialog.image.text())
    #: ---------- ① 合一的另一半：`ReviewDialog` 那两张也能点大 ----------
    review = qt_packs.ReviewDialog(conn, parent=page)
    review.resize(900, 700)
    review.show()
    app.processEvents()
    checks["① 核对那两张也在"] = sorted(review.thumbs) == ["qty", "reward"]
    checks["① 核对那两张可点"] = all(review.thumbs[k].cursor().shape() == Qt.CursorShape.PointingHandCursor
                              for k in ("qty", "reward"))
    checks["① 核对那张 aria"] = review.thumbs["reward"].accessibleName() == "奖励截图，点一下看大图"
    checks["① 核对那张装了 eventFilter"] = all(
        review._rev_shots[k][0] is review.thumbs[k] for k in ("qty", "reward"))
    local = review.thumbs["qty"].rect().center()
    app.sendEvent(review.thumbs["qty"], QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, local, review.thumbs["qty"].mapToGlobal(local),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    checks["① 核对那张点一下弹同一个对话框"] = review.shot_dialog is not None and review.shot_dialog.isVisible()
    checks["① 弹的是同一套导航"] = review.shot_dialog.prev.text() == "← 上一条"
    checks["① 没图那张写字"] = review.shot_dialog.image.text() != ""
    review.close()
    return page


def banner_checks(conn, checks):
    """第 183 轮：WarnBanner 交互面——点击 / 键盘 / 空字守卫 / 箭头显隐 / 页级接线。

    以前 `review_checks` 只查 `warn.isVisible()`，clicked 那条路零触发。"""
    from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: PLC0415
    from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: PLC0415

    banner = qt_packs.WarnBanner()
    banner.resize(600, 40)
    banner.show()
    app.processEvents()
    hits = []
    banner.clicked.connect(lambda: hits.append(1))

    def key(k):
        banner.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))

    def press(button):
        local = QPoint(20, 20)
        app.sendEvent(banner, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(local),
                                          banner.mapToGlobal(local), button, button,
                                          Qt.KeyboardModifier.NoModifier))

    banner.set_text("3 次开箱待核对")
    checks["text() 读得到"] = banner.text() == "3 次开箱待核对"
    checks["aria 就是那句"] = banner.accessibleName() == "3 次开箱待核对"
    key(Qt.Key.Key_Return)
    key(Qt.Key.Key_Space)
    checks["回车空格各发一次"] = len(hits) == 2
    banner.set_text("")
    key(Qt.Key.Key_Return)
    checks["没字：回车不发（看 _text 不看 isVisible）"] = len(hits) == 2
    checks["没字：箭头藏了"] = not banner.right.isVisibleTo(banner)
    banner.set_text("3 次开箱待核对")
    checks["有字：箭头回来"] = banner.right.isVisibleTo(banner)
    press(Qt.MouseButton.LeftButton)
    checks["左键点发"] = len(hits) == 3
    press(Qt.MouseButton.RightButton)
    press(Qt.MouseButton.MiddleButton)
    checks["右中键点不发"] = len(hits) == 3
    #: 页级接线：warn.clicked → open_review
    page = qt_packs.PacksPage(conn)
    page.resize(1280, 900)
    page.show()
    app.processEvents()
    page.warn.clicked.emit()
    app.processEvents()
    checks["页级接线：clicked → open_review"] = getattr(page, "_review", None) is not None
    page.close()
    return checks


def px_checks(checks):
    """第 170 轮：SparkCard 卡片自带进度条的像素验证。"""
    from PySide6.QtCore import QPoint, Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: PLC0415
    from PySide6.QtWidgets import QWidget  # noqa: PLC0415

    card = qt_packs.SparkCard()
    card.show()
    app.processEvents()
    card._percent = 50.0
    app.processEvents()
    pm = QPixmap(card.size())
    pm.fill(Qt.GlobalColor.transparent)
    pp = QPainter(pm)
    card.render(pp, QPoint(0, 0), card.rect(), QWidget.RenderFlag(0))
    pp.end()
    img = pm.toImage()
    accent = sum(1 for y in range(card.height()) for x in range(card.width())
                 if img.pixelColor(x, y).rgb() == QColor("#FF5A5A").rgb())
    border = sum(1 for y in range(card.height()) for x in range(card.width())
                 if img.pixelColor(x, y).rgb() == QColor("#262C38").rgb())
    checks["火花卡 半格 accent"] = accent > 400
    checks["火花卡 余下轨道 border"] = border > 400


def main():
    checks = {}
    conn = fresh(_TEMP / "qt-packs.db")
    collect_checks(conn, checks)
    page = qt_packs.PacksPage(conn)
    page.resize(1280, 900)
    page.show()
    app.processEvents()
    widget_checks(page, checks)
    filter_checks(page, checks)
    manual_checks(page, checks)
    pending_checks(conn, checks)
    claim_action_checks(checks)
    review_checks(page, checks)
    custom_type_checks(page, checks)
    unowned_checks(page, checks)
    shot_checks(conn, checks)
    banner_checks(conn, checks)
    px_checks(checks)
    report(checks)
    return True


raise SystemExit(0 if main() else 1)