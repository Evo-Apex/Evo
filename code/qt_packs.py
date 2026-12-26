"""开箱页那一块（阶段 4 第 13 个模板，2026-12-18 第 20 轮）。

搬 `packs.html` 853 行 + `panel_packs.py` 437 行蓝图里那一半。

`pack_storage.py` 584 行**全是纯的**（flask / request / g / db() 一个都没有），所以壳里直接用它的
`list_pack_batches` / `pack_summary` / `pack_type_options` / `pack_group`。蓝图那 437 行里要抄的只有
`page()` 那 37 行——它干的事是：

1. `_scope_account_id(view)`：侧边栏选了哪个账号（`None` 是「全部账号」）
2. 四个筛选（`type` / `unowned` / `heirloom` / `pending`）拼成 `filters`
3. `list_pack_batches(..., limit=20, offset=…)` 分页（`open` 那个参数是展开哪一行）
4. `pack_summary(conn, pity_base=…)` 拿汇总
5. `game_accounts.unowned_pack_count(conn)`（账号 ≥2 时才有意义）

页面从上到下六块（`qt_packs.py`）：

- `PacksBanner`：常驻那条测试说明（2026-12-11 用户写的原文，不能关掉）
- `SparkCard`：火花保底进度（已出 N / 500 + 进度条 + 还差 N 包 + 右上角齿轮改初始包数）
- `OverviewCard`：开箱概览（累计 / 已确认 / 待核对）+ 手动补记按钮
- `TypeChips`：箱型分类统计那一行 chip（点了筛流水）
- `PackTable`：流水（六列 + 点开一行展开截图和核对表单 + 分页）
- `ManualDialog`：手动补记（数量 + 箱型 + 传家宝）

「核对开箱记录」那个大对话框（批量确认、统一箱型、逐张看截图、`packs/pending` 那个队列）
是 853 行里的第 268–355 行 + 260 行 JS 的一半，第 21 轮补。

运行：python tests/test_qt_packs.py
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap  # QColor / QPixmap 在 QtGui，不在 QtCore
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QDialog, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import game_accounts
import pack_storage
import panel_packs
import qt_model
import qt_theme
from qt_overview import _Themed

PER_PAGE = panel_packs.PER_PAGE  # 20
CARD_GAP = 16

__all__ = ["PER_PAGE", "CARD_GAP", "BETA_LEAD", "BETA_BODY", "BETA_TAIL", "BETA_SIGN", "POOL_URL", "FILTERS",
           "EMPTY_NONE", "EMPTY_FILTER", "SHOTS", "accounts_shape",
           "collect_packs", "collect_pending", "shot_pixmap", "confirm_one", "delete_one", "bulk_confirm",
           "SHOT_TITLE", "SHOT_CLOSE", "EMPTY_SHOT", "SHOT_PREV", "SHOT_NEXT", "ShotDialog",
           "PacksBanner", "SparkCard", "OverviewCard", "TypeChips", "PackTable", "PackDetail", "ManualDialog",
           "ReviewDialog", "PacksPage"]


# 那条常驻的测试说明（packs.html 第 44–47 行的原文，用户写的，不能关掉）
BETA_LEAD = "我们很高兴能够推出全自动的开箱计数器功能！但是目前本功能尚处于开发测试阶段！"
#: ⚠ `:45` 那一句的**结尾**是「…都鼓励你发送到 Evo Pool ↗ 当中帮助我们参与适配。」
#: 壳里第 109 轮改成「发送到 Evo 的反馈渠道。」—— 链接挪到了签名那一行（第 67 类：
#: word-wrap 的 QLabel 塞不进链接），可**字也改了**。链接挪是必须的，字不用改：
#: 照模板写全，`Evo Pool ↗` 那三个词留在句子里，签名行右边那颗还是开同一个地址
BETA_BODY = ("我们欢迎所有玩家都积极参与到适配当中（尤其是小众分辨率、小众语言的玩家），我们推荐你在开箱之前"
             "使用录屏软件进行视频录制，无论开箱记录识别成功与否，都鼓励你发送到 Evo Pool ↗ 当中"
             "帮助我们参与适配。")
# 网页 `packs.html:46` 那一段（壳里第 109 轮之前整句没有 —— 第 56 类那一族）
BETA_TAIL = "再一次感谢大家的支持！我们会努力完成优化。"
BETA_SIGN = "—— Evo 开发团队"
# 网页那一颗是**句子中间**的 `<a class="banner-link">Evo Pool ↗</a>`
# （`href="https://pool.evotracker.cn/"`，`packs.html:45`）。壳里 `.packs-beta` 那三段是
# word-wrap 的 QLabel（第 67 类：换行的 QLabel 会掐死里面的 VBox），链接塞不进去 →
# 挪到签名那一行右边。**地址是 Evo Pool，不是「反馈渠道」**：网页写的就是 Evo Pool
POOL_URL = "https://pool.evotracker.cn/"
FILTERS = (("all", "全部"), ("pending", "待核对"), ("heirloom", "传家宝"), ("unowned", "未归属"))
#: ⚠ 第 117 轮 `packs.html:66-68` 那个 `onsubmit="return confirm('确定把全部 N 次未归属开箱
#: 记录认领到所选游戏账号吗？')"` —— 壳里那颗直接认领、**一句都不问**（`qt_copy` 报的就是它）
CLAIM_CONFIRM = "确定把全部 {0} 次未归属开箱记录认领到所选游戏账号吗？"
#: `:240` 那个 `<td colspan="6" class="empty">` 的两句
EMPTY_NONE = "还没有使用Evo开过任何箱子哦"
#: `:227` 那个 `onsubmit="return confirm('确定删除这次开箱记录吗？删除后无法恢复。')"`。
#: 壳里 `PackDetail` / `ReviewDialog` 那颗「删除这次」以前**直接删** ——
#: 网页那边点一下先问一句（`qt_recordings.py:1495` 那个 `QMessageBox.question` 是同一族）
DELETE_CONFIRM = "确定删除这次开箱记录吗？删除后无法恢复。"
#: ⚠ 第 153 轮：`packs.html` 那四个 form 的 `data-busy` + `:69` 那个确认框按钮字 ——
#: 网页那边按下之后 `base.html:939-962` 把按钮换字 + 禁掉；壳里走 `qt_clips.press_busy()`
CLAIM_BUSY = "正在认领…"       # `:67` / `:215` 认领 form
CLAIM_OK = "确认认领"           # `:69` `data-evo-confirm-ok`（`QMessageBox.question` 默认的「是」对不上）
DELETE_BUSY = "正在删除…"       # `:227` 删除 form
SAVE_BUSY = "正在保存…"         # `:259` 手动补记 dialog form
EMPTY_FILTER = "没有符合条件的开箱记录"
# 展开那一行和核对对话框里那两张截图（`.packs-receipts`）
SHOTS = (("qty", "数量截图"), ("reward", "奖励截图"))
PENDING_LIMIT = 100  # 核对对话框一次装这么多条（网页 /packs/pending 的 limit）
CUSTOM = ""  # 箱型下拉最后那个「自定义活动箱…」的 value
CUSTOM_LABEL = "自定义活动箱…"  # `:25` / `:284` 那个 option 的**字**（value 是空串）


def wire_custom_kind(combo, edit):
    """箱型那一格的下拉 + 右边那个名称框（`:20-30` 那个 `packs-custom`）。

    网页那边是 `<option value="">自定义活动箱…</option>` + 一个 `disabled` 的
    `<input name="custom_type">`，选那一项脚本才 `disabled = false`。壳里三个地方
    都用这一格（手动补记、展开那一行、核对对话框），所以抽出来。

    ⚠ `addItem(CUSTOM)` 是**按字加**：`CUSTOM` 是空串 → 加出来一个空选项、
    `currentText()` 也是空。要 `addItem(CUSTOM_LABEL, CUSTOM)`（字是字、data 是 data）"""
    combo.addItem(CUSTOM_LABEL, CUSTOM)
    edit.setEnabled(False)
    combo.currentIndexChanged.connect(lambda _i: uncustom_kind(combo, edit))
    return combo, edit


def uncustom_kind(combo, edit):
    """选了「自定义活动箱…」才放开名称框（`:28` 那个 `disabled`）。"""
    on = combo.currentData() == CUSTOM
    edit.setEnabled(on)
    if not on:
        edit.clear()
    return on


def pick_kind(combo, edit):
    """箱型那一格真正的值：选了自定义就用名称框那个（网页是 `custom_type`）。"""
    if combo.currentData() == CUSTOM:
        return edit.text().strip()
    return combo.currentText()


def collect_pending(conn, offset=0, account_id=None, accounts=None):
    """核对队列（`panel_packs.pending()` 那个 JSON 的壳里版）。

    网页那边是 fetch 回 JSON 再逐条填对话框，壳里一次算好一个列表。`items` 每项：
    batch_id / recorded_at / player_name / quantity / pack_type / reason / heirloom / qty_shot / reward_shot
    """
    if conn is None:
        return {"pending_count": 0, "items": [], "offset": 0, "has_more": False}

    def _cell(row, key):
        """sqlite3.Row 只有下标没有 .get()；缺那一列时当空。"""
        try:
            return row[key]
        except (IndexError, KeyError):
            return None
    offset = min(max(0, int(offset or 0)), 2 ** 63 - 1)
    rows, total = pack_storage.list_pack_batches(conn, only_pending=True, limit=PENDING_LIMIT, offset=offset,
                                                 account_id=account_id)
    owners = {a["id"]: a.get("display_name") for a in (accounts or [])}
    unowned = "未归属" if len(owners) >= 2 else ""
    items = []
    for row in rows:
        items.append({
            "batch_id": row["batch_id"],
            "recorded_at": (row["recorded_at"] or "")[:16],
            "player_name": owners.get(row["account_id"]) or unowned or _cell(row, "player_name") or "",
            "quantity": row["quantity"],
            "pack_type": pack_storage.pack_group(row["pack_type"]),
            # list_pack_batches 回的是 sqlite3.Row，没有 .get()（网页那边是 row_to_dict 过一道）
            "reason": _cell(row, "reason"),
            "heirloom": bool(row["heirloom"]),
            "qty_shot": shot_path(_cell(row, "qty_shot")),
            "reward_shot": shot_path(_cell(row, "reward_shot")),
        })
    return {"pending_count": total, "items": items, "offset": offset,
            "has_more": offset + len(rows) < total}


def shot_path(value):
    """`panel_packs._shot_path` 那一档：库里存的是相对路径，落到 pack_storage.packs_dir() 上，
    文件不在了就当没有（Qt 直接 QPixmap(path) 读 webp，不走 packs/shot 那个路由）。"""
    if not value:
        return None
    text = str(value).replace("\\", "/").strip()
    if not text or text.startswith(("http://", "https://")):
        return None
    root = pack_storage.packs_dir()
    for candidate in (root / text.lstrip("/"), Path(text)):
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def shot_pixmap(path, size=(180, 120)):
    """截图那一张缩略图（网页是 <img>，壳里 QPixmap.scaled）。"""
    if not path:
        return None
    pix = QPixmap(str(path))
    if pix.isNull():
        return None
    from PySide6.QtCore import QSize

    return pix.scaled(QSize(int(size[0]), int(size[1])), Qt.AspectRatioMode.KeepAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


def confirm_one(conn, batch_id, quantity, pack_type, heirloom=None, account_id=None, expected_heirloom=None):
    """「确认这次」/「保存修改」（`packs/<id>/edit` 那一档）：改数量、箱型、传家宝，
    状态从 pending 变 confirmed。

    网页那边两条路（`panel_packs.edit`）：核对框自动保存（autosave）走
    `_review_error(row, editing=True)`——待核对 + `expected_heirloom` 乐观锁两道；
    详情卡那颗按钮是普通 POST，**不看状态**——已确认的局「保存修改」也走这里。
    ⚠ 第 147 轮（PR #297 评审）：壳里原来两条路共用一套「只许 pending」——已确认的
    记录把数量从 2 改 7 再删除，数量仍为 2 且记录还在。现在 `expected_heirloom`
    给了「0」/「1」才走核对框那两道（网页 `:283-289` 那个乐观锁：打开框时碎片是 0、
    识别器随后补成 1、旧表单再确认不能把 1 写回 0）。"""
    if not quantity or not 1 <= int(quantity) <= 9999:
        return False, "开箱数量要填 1 到 9999 之间的整数。"
    text = str(pack_type or "").strip()
    if not text or text in ("__unset__", pack_storage.UNKNOWN_PACK_TYPE):
        return False, "请选择箱型，或填写活动箱名称。"
    with pack_storage.pack_transaction(conn):
        row = pack_storage.get_pack_batch(conn, batch_id, account_id=account_id)
        if row is None:
            return False, "当前账号下找不到这次开箱记录。"
        if expected_heirloom is not None:
            if row["status"] != "pending":
                return False, "刚才那条已经核对过了。"
            if expected_heirloom not in ("0", "1"):
                return False, "缺少有效的原始传家宝状态，请重新核对。"
            if bool(row["heirloom"]) != (expected_heirloom == "1"):
                return False, "Evo 刚给这条补记了传家宝碎片，请再核对一次。"
        saved = pack_storage.update_pack_batch(conn, batch_id, int(quantity), text, heirloom=heirloom,
                                               account_id=account_id)
    if not saved:
        return False, "刚才那条已经核对过了。"
    return True, ""


def delete_one(conn, batch_id, account_id=None):
    """「删除这次」（`packs/<id>/delete`）：删记录 + 把没人用的截图丢掉。

    回 `(ok, 说明, 截图没删掉有没有)`——网页那边删不掉截图时 flash 一句 RECEIPT_WARNING。

    ⚠ 第 147 轮：原来还有一道「只许 pending」——网页那条路由普通 POST 是不看状态的
    （autosave 才核），已确认的记录删不掉、原样留着。"""
    with pack_storage.pack_transaction(conn):
        row = pack_storage.get_pack_batch(conn, batch_id, account_id=account_id)
        if row is None:
            return False, "当前账号下找不到这次开箱记录。", False
        orphaned = pack_storage.delete_pack_batch(conn, batch_id, account_id=account_id)
    failed = panel_packs.discard_receipts(conn, orphaned, flash_errors=False)
    return True, "已删除开箱记录。", bool(failed)


def bulk_confirm(conn, batch_ids, pack_type, account_id=None):
    """「批量确认」（`packs/pending/bulk-confirm`）：统一箱型一次确认几条。

    网页那边限 BULK_LIMIT=200 条、去重、跳过已核对的和没填数量的。"""
    text = str(pack_type or "").strip()
    if not text or text in ("__unset__", pack_storage.UNKNOWN_PACK_TYPE):
        return {"ok": False, "confirmed": 0, "skipped": 0, "error": "请选择箱型，或填写活动箱名称。"}
    seen, ids = set(), []
    for raw in (batch_ids or []):
        try:
            batch_id = int(raw)
        except (TypeError, ValueError):
            continue
        if batch_id > 0 and batch_id not in seen:
            seen.add(batch_id)
            ids.append(batch_id)
    if len(ids) > panel_packs.BULK_LIMIT:
        return {"ok": False, "confirmed": 0, "skipped": 0, "error": f"一次最多确认 {panel_packs.BULK_LIMIT} 条。"}
    if not ids:
        return {"ok": False, "confirmed": 0, "skipped": 0, "error": "请选择要确认的开箱记录。"}
    confirmed, skipped = [], 0
    with pack_storage.pack_transaction(conn):
        for batch_id in ids:
            row = pack_storage.get_pack_batch(conn, batch_id, account_id=account_id)
            if row is None or row["status"] != "pending" or not row["quantity"] or row["quantity"] < 1:
                skipped += 1
                continue
            pack_storage.update_pack_batch(conn, batch_id, row["quantity"], text, heirloom=None,
                                          account_id=account_id)
            confirmed.append(batch_id)
    if not confirmed:
        return {"ok": False, "confirmed": 0, "skipped": skipped, "error": "这些记录已经核对过了，或者还没填数量。"}
    return {"ok": True, "confirmed": len(confirmed), "skipped": skipped, "error": ""}


def accounts_shape(conn):
    """账号那一块（第 5 个 g 陷阱）：`panel_packs.page()` 里那个 `account_view()` 的壳里版。"""
    accounts, account_id, names = qt_model.accounts_view(conn)
    return qt_model.account_shape(accounts, account_id, names)


def collect_packs(conn, filter_key="all", pack_type=None, page_number=1, detail_id=None, pity_base=0):
    """开箱页要显示的（`panel_packs.page()` 那 37 行的壳里版）。

    返回 dict：summary / batches / total / page / pages / filter / pack_type / detail_id / type_options /
    all_accounts / pity_base / accounts / unowned_count / unknown_type / claim_default
    """
    shape = accounts_shape(conn) if conn is not None else {"accounts": [], "all": True, "account_id": None}
    acct_id = None if shape.get("all") else shape.get("account_id")
    many = len(shape.get("accounts") or []) >= 2
    only_unowned = many and filter_key == "unowned"
    filters = {"only_pending": filter_key == "pending", "only_heirloom": filter_key == "heirloom",
               "pack_type": pack_type,
               **({"only_unowned": True} if only_unowned else {"account_id": acct_id})}
    base = 0 if many else int(pity_base or 0)
    pages = 1
    batches, total = [], 0
    if conn is not None:
        # SQLite 的 OFFSET 是有符号 64 位整数：超大页码先当最后一页
        page_number = max(1, int(page_number or 1))
        offset = min((page_number - 1) * PER_PAGE, 2 ** 63 - 1)
        batches, total = pack_storage.list_pack_batches(conn, limit=PER_PAGE, offset=offset, **filters)
        pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
        if page_number > pages:
            page_number = pages
            offset = min((pages - 1) * PER_PAGE, 2 ** 63 - 1)
            batches, total = pack_storage.list_pack_batches(conn, limit=PER_PAGE, offset=offset, **filters)
        batches = [dict(row, pack_type=pack_storage.pack_group(row["pack_type"])) for row in batches]
    summary = pack_storage.pack_summary(conn, account_id=acct_id, pity_base=base, grouped=True) if conn else {}
    current = shape.get("current") or ((shape.get("accounts") or [None])[0])
    return {
        "summary": summary, "batches": batches, "total": total, "page": page_number, "pages": pages,
        "filter": "unowned" if only_unowned else filter_key, "pack_type": pack_type, "detail_id": detail_id,
        "type_options": pack_storage.pack_type_options(conn, grouped=True) if conn else [],
        "all_accounts": bool(shape.get("all")), "pity_base": base, "accounts": shape.get("accounts") or [],
        "unowned_count": game_accounts.unowned_pack_count(conn) if (many and conn is not None) else 0,
        "unknown_type": pack_storage.UNKNOWN_PACK_TYPE,
        "claim_default": current.get("id") if isinstance(current, dict) else None,
    }


class WarnBanner(_Themed, QFrame):
    """「有 N 次开箱待核对　　查看待核对 →」（`packs.html:52` 那条 `.banner-warn`）。

    网页是 `<a class="banner-warn">` 里面 `<strong>` + `<span class="push-right">查看待核对 →</span>`：
    **左边那截加粗靠左、箭头贴右边**。壳里原来是一颗 `QPushButton`、
    文字拼成「有 2 次开箱待核对　　查看待核对 →」（两个全角空格当间距）：
    `QPushButton` 的字是**居中**画的，抓图上整串飘在中间（`#evoBannerWarn` 那时候连 QSS 都没有，
    灰底默认按钮样）。

    改成一张 `QFrame`：左 QLabel（加粗）+ stretch + 右 QLabel，整条可点 ——
    和 `qt_overview.ReviewBanner` 一个做法（网页那边整条 `<a>` 也是可点的）。"""

    clicked = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoBannerWarn")
        self.setProperty("_evo_hand_cursor", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # ⚠ 第 108 轮：`qt_complete` 的「B 假按钮」抓的就是这两条 ——
        # 整条可点的 `QFrame`，`ReviewBanner` 那边有 `setFocusPolicy(StrongFocus)` +
        # `setAccessibleName(那句话)`，这边两样都没有：Tab 走不到、读屏也念不出。
        # 名字跟着文字走（`set_text` 那边填完顺手写一次）
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box = QHBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(12)
        self.left = QLabel("")
        self.left.setObjectName("evoBannerWarnText")
        box.addWidget(self.left, 0)
        box.addStretch(1)
        self.right = QLabel("查看待核对 →")
        self.right.setObjectName("evoBannerWarnGo")
        self.right.setProperty("muted", True)
        box.addWidget(self.right, 0)
        self._text = ""

    def set_text(self, text):
        """左边那句（空字符串 = 整条收起来）。箭头那截自己带着字。"""
        self._text = text or ""
        self.left.setText(self._text)
        self.right.setVisible(bool(text))
        self.setAccessibleName(text or "")
        return self._text

    #: 测试里读的是 `page.warn.text()`
    def text(self):
        return self._text

    def mousePressEvent(self, event):
        from PySide6.QtCore import QEvent  # noqa: PLC0415

        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        """回车空格切到「待核对」（`qt_overview.ReviewBanner` 那边早就有了，
        这边跟着 `qt_complete` 的「B 假按钮」补上：`StrongFocus` + `accessibleName` +
        `keyPressEvent` 三样齐了才算真按钮）"""
        # ⚠ 只看有没有字，不看 `isVisible()`：整条收起来就是 `set_text("")`（`self._text` 空），
        # 而没 show 过的控件 `isVisible()` 也是 False —— 测试里裸建一个就永远按不动
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self._text:
                self.clicked.emit()
                return
        QWidget.keyPressEvent(self, event)


class PacksBanner(_Themed, QFrame):
    """最上面那条常驻的测试说明（`.packs-beta`）。

    ⚠ 第 442 轮复查：`packs.html:42` 1 处 aria-hidden——banner 左边那个 24px 的信息图标
    svg（section 本体带 aria-label「开箱计数器测试说明」）。壳里那批是 accessibleName
    顶着（:411 setAccessibleName）+ 图标 svg 天然不念（等价）。
    ⚠ `packs.html:89` pity-toggle 里那个 16px 的图标 svg 同格——壳里那批是 gear 那颗
    QPushButton 顶着（331/334 轮已补 accessibleName/Description），图标 svg 天然不念。
    """

    link_clicked = Signal(str)

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksBanner")
        self.setProperty("card", True)
        box = QHBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(14)
        #: `:39` 那个 `<section class="packs-beta" aria-label="开箱计数器测试说明">`
        self.setAccessibleName("开箱计数器测试说明")
        self.icon = QLabel()
        self.icon.setFixedSize(24, 24)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.icon)
        text = QVBoxLayout()
        text.setSpacing(6)
        self.lead = QLabel(BETA_LEAD)
        self.lead.setObjectName("evoPacksLead")
        self.lead.setWordWrap(True)
        text.addWidget(self.lead)
        self.body = QLabel(BETA_BODY)
        self.body.setObjectName("evoStatsNote")
        self.body.setProperty("muted", True)
        self.body.setWordWrap(True)
        text.addWidget(self.body)
        sign_row = QHBoxLayout()
        self.tail = QLabel(BETA_TAIL)
        self.tail.setObjectName("evoStatsNote")
        self.tail.setProperty("muted", True)
        self.tail.setWordWrap(True)
        text.addWidget(self.tail)
        self.sign = QLabel(BETA_SIGN)
        self.sign.setObjectName("evoStatsNote")
        self.sign.setProperty("muted", True)
        sign_row.addWidget(self.sign)
        sign_row.addStretch(1)
        self.link = QPushButton("Evo Pool ↗")
        self.link.setObjectName("evoTextLink")
        self.link.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.link.setProperty("_evo_hand_cursor", True)
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link.clicked.connect(lambda _c=False: self.link_clicked.emit("pool"))
        sign_row.addWidget(self.link)
        text.addLayout(sign_row)
        wrap = QWidget()
        wrap.setObjectName("evoPacksText")
        wrap.setLayout(text)
        box.addWidget(wrap, 1)

    def apply_theme(self):
        colors = self.colors()
        self.lead.setStyleSheet(f"color: {colors['text']}; font-size: 13px; font-weight: 600;")
        self.body.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.sign.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.icon.setPixmap(qt_theme.svg_pixmap(
            '<circle cx="12" cy="12" r="9"></circle><path d="M12 8h.01M11 12h1v4h1"></path>',
            colors["text"], 22, viewbox="0 0 24 24", stroke=2))


class SparkCard(_Themed, QFrame):
    """火花保底进度（`.packs-spark-card`）：已出 N / 500 + 进度条 + 还差 N 包 + 齿轮改初始包数。"""

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksCard")
        self.setProperty("card", True)
        self._data = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("火花保底进度")
        self.title.setObjectName("evoCardHead")
        head.addWidget(self.title)
        head.addStretch(1)
        self.tag = QLabel("")
        self.tag.setObjectName("evoPacksTag")
        self.tag.setProperty("muted", True)
        head.addWidget(self.tag)
        #: ⚠ 第 511 轮：文字 `"⚙"` 撤了（Chakra Petch 没这个字形，画成空框），
        #: 图标改由 apply_theme 用 svg_pixmap 画——全仓库就这一颗文本字形图标按钮
        self.gear = QPushButton("")
        self.gear.setObjectName("evoIconBtn")
        self.gear.setFixedSize(28, 28)
        self.gear.setToolTip("用 Evo 之前，上次出传家宝以后开了多少包")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.gear.setProperty("_evo_hand_cursor", True)
        self.gear.setCursor(Qt.CursorShape.PointingHandCursor)
        #: `:87` 那颗 `aria-label="设置初始包数" title="设置初始包数"`
        self.gear.setAccessibleName("设置初始包数")
        #: ⚠ 第 331 轮：`packs.html:88` pity-toggle `aria-controls="pity-form"`
        #: ——网页读屏念「控制 保底表单」。壳里 gear 是 QPushButton（齿轮，展开保底表单），
        #: 补 accessibleDescription（controls 等价，285-289 已收，这条是复查）
        self.gear.setAccessibleDescription("控制 保底表单")
        #: ⚠ 第 334 轮复查：`packs.html:88` pity-toggle `aria-expanded`
        #: ——网页读屏念「已展开/已收起」。壳里 gear 补 accessibleDescription
        #: （expanded 等价，297/299 已收 JS 动态 expanded，这条是复查）
        self.gear.setAccessibleDescription("控制 保底表单，点击展开或收起")
        self.gear.setToolTip("设置初始包数")
        self.gear.clicked.connect(self._show_form)
        head.addWidget(self.gear)
        box.addLayout(head)
        self.all_note = QLabel("火花保底按游戏账号计算。请在侧边栏选择一个账号，查看进度或设置初始包数。")
        self.all_note.setObjectName("evoStatsNote")
        self.all_note.setProperty("muted", True)
        self.all_note.setWordWrap(True)
        box.addWidget(self.all_note)
        self.all_note.setVisible(False)
        value = QHBoxLayout()
        value.setSpacing(8)
        self.value = QLabel("0")
        self.value.setObjectName("evoPacksValue")
        value.addWidget(self.value)
        self.target = QLabel("/ 500")
        self.target.setObjectName("evoStatsNote")
        self.target.setProperty("muted", True)
        value.addWidget(self.target)
        value.addStretch(1)
        box.addLayout(value)
        self.track = QWidget()
        self.track.setObjectName("evoBarTrack")
        self.track.setFixedHeight(8)
        self._percent = 0.0
        box.addWidget(self.track)
        self.note = QLabel("")
        self.note.setObjectName("evoStatsNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.form = QWidget()
        form_box = QHBoxLayout(self.form)
        form_box.setContentsMargins(0, 4, 0, 0)
        form_box.setSpacing(8)
        self.form_label = QLabel("上次出传家宝以后开了多少包")
        self.form_label.setObjectName("evoLoFieldName")
        self.form_label.setProperty("muted", True)
        form_box.addWidget(self.form_label)
        self.spin = QDoubleSpinBox()
        self.spin.setObjectName("evoLoNum")
        self.spin.setRange(0, 499)
        self.spin.setDecimals(0)
        form_box.addWidget(self.spin)
        self.save = QPushButton("保存")
        self.save.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.save.setProperty("_evo_hand_cursor", True)
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        form_box.addWidget(self.save)
        form_box.addStretch(1)
        self.form.setVisible(False)
        box.addWidget(self.form)

    def set_data(self, data):
        self._data = data
        summary = data.get("summary") or {}
        many = bool(data.get("all_accounts"))
        self.all_note.setVisible(many)
        self.value.setVisible(not many)
        self.target.setVisible(not many)
        self.track.setVisible(not many)
        #: ⚠ 第 121 轮：`:85` 那个 `<span class="tag-heirloom">已出 N 次传家宝</span>` ——
        #: 壳里原来收在「已出 N 次」，「传家宝」三个字整个没有
        self.tag.setText(f"已出 {summary.get('heirloom_count') or 0} 次传家宝" if not many and
                         summary.get("heirloom_count") else "")
        self.tag.setVisible(bool(self.tag.text()))
        self.gear.setVisible(not many and not summary.get("heirloom_count"))
        # 那个大数字和「/ 500」（set_data 里第一次写这两处，漏了的话卡片一直是 0）
        self.value.setText(str(summary.get("spark_count") or 0))
        self.target.setText(f"/ {summary.get('spark_target') or 500}")
        self.spin.setMaximum(max(1, int(summary.get("spark_target") or 500) - 1))
        self.spin.setValue(int(data.get("pity_base") or 0))
        self._percent = float(summary.get("spark_percent") or 0)
        #: ⚠ 第 368 轮复查：`packs.html:98` role="progressbar" aria-valuemax=spark_target
        #: aria-valuenow=spark_percent——网页读屏念「当前值/最大值」。壳里 SparkCard 是
        #: 手绘进度条（paintEvent 按 _percent 画），value/target 两个 QLabel 已报数字
        #: （valuenow/valuemax 等价，这条是复查）
        self.update()
        if many:
            self.note.setText("")
        elif summary.get("heirloom_count"):
            at = (summary.get("last_heirloom_at") or "")[:16]
            self.note.setText(f"{at} 出传家宝碎片后已重置保底 · 历史累计常规箱 {summary.get('spark_total') or 0} 包")
        else:
            self.note.setText(f"距离保底还差 {summary.get('spark_remaining') or 0} 包。")


    def _show_form(self):
        self.form.setVisible(not self.form.isVisible())

    def paintEvent(self, _event):
        """进度条那一条画在卡片自己身上（track 只是个 8 px 高的槽）。"""
        QFrame.paintEvent(self, _event)
        if self.all_note.isVisible():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors()
        painter.setPen(Qt.PenStyle.NoPen)
        # 槽
        painter.setBrush(QColor(colors["border"]))
        width = self.width() - 44
        painter.drawRoundedRect(QRect(22, self.track.geometry().top(), width, 8), 4, 4)
        filled = max(0, min(100.0, self._percent))
        if filled:
            painter.setBrush(QColor(colors["accent"]))
            painter.drawRoundedRect(QRect(22, self.track.geometry().top(), width * filled / 100.0, 8), 4, 4)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.value.setStyleSheet(f"color: {colors['text']}; font-size: 26px; font-weight: 700;")
        self.target.setStyleSheet(f"color: {colors['muted']}; font-size: 13px;")
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.tag.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.form_label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        #: ⚠ 第 511 轮：齿轮原来写的是文本字形 `QPushButton("⚙")`——QSS 字体族（Chakra Petch）
        #: 没有 U+2699，两套主题下都画成一个空框（深浅两张截图同一位置）。改走 PacksBanner
        #: 那条 `svg_pixmap` 惯例：`packs.html:88` pity-toggle 里那颗 16 像素、viewBox 24、
        #: 描边 2 的 svg 原样搬进来，颜色跟 text（网页 `currentColor` 落在 .icon-btn 的色上）
        self.gear.setIcon(QIcon(qt_theme.svg_pixmap(
            '<circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06'
            'a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51'
            'V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 '
            '2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09'
            'A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0'
            'l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 '
            '1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82'
            'V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>',
            colors["text"], 16, pad=0, viewbox="0 0 24 24", stroke=2)))
        self.update()


class OverviewCard(_Themed, QFrame):
    """开箱概览（`.packs-overview-card`）：三个数 + 手动补记按钮。"""

    manual_clicked = Signal()

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksCard")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel("开箱概览")
        self.title.setObjectName("evoCardHead")
        head.addWidget(self.title)
        head.addStretch(1)
        self.manual = QPushButton("手动补记")
        self.manual.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.manual.setProperty("_evo_hand_cursor", True)
        self.manual.setCursor(Qt.CursorShape.PointingHandCursor)
        self.manual.clicked.connect(self.manual_clicked.emit)
        #: ⚠ 第 281 轮：`packs.html:123` data-pack-manual `aria-haspopup="dialog"`——
        #: 网页读屏念「弹出菜单」。壳里 manual 是普通 QPushButton，
        #: 补 accessibleDescription 报弹出态
        #: ⚠ 第 340 轮复查：`packs.html:123` aria-haspopup="dialog"——
        #: 网页读屏念「弹出对话框」。壳里 manual 补 accessibleDescription
        #: （haspopup 等价，279-284 已收，这条是复查）
        self.manual.setAccessibleDescription("弹出手动补记")
        head.addWidget(self.manual)
        box.addLayout(head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        self.cells = {}
        for index, (key, label) in enumerate((("total", "累计开箱"), ("confirmed", "已确认次数"),
                                             ("pending", "待核对"))):
            cell = QWidget()
            cell.setObjectName("evoPacksCell")
            cell_box = QVBoxLayout(cell)
            cell_box.setContentsMargins(0, 0, 0, 0)
            cell_box.setSpacing(2)
            name = QLabel(label)
            name.setObjectName("evoTileLabel")
            name.setProperty("muted", True)
            cell_box.addWidget(name)
            value = QLabel("—")
            value.setObjectName("evoKdValue")
            cell_box.addWidget(value)
            grid.addWidget(cell, 0, index)
            self.cells[key] = value
        box.addLayout(grid)

    def set_data(self, data):
        summary = data.get("summary") or {}
        self.cells["total"].setText(str(summary.get("total") or 0))
        confirmed = (summary.get("batch_count") or 0) - (summary.get("pending_count") or 0)
        self.cells["confirmed"].setText(str(confirmed))
        self.cells["pending"].setText(str(summary.get("pending_count") or 0))

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        for cell in self.cells.values():
            cell.setStyleSheet(f"color: {colors['text']};")


class TypeChips(_Themed, QFrame):
    """箱型分类统计那一行 chip（`.packs-chips`）：点了筛下面的流水。"""

    picked = Signal(str)  # 箱型名（None = 全部）

    def __init__(self, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPacksCard")
        self.setProperty("card", True)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(10)
        self.title = QLabel("箱型分类统计")
        self.title.setObjectName("evoCardHead")
        box.addWidget(self.title)
        self.chips = QWidget()
        self.chips.setObjectName("evoPackChips")
        # ⚠ `.packs-chips` 是 `flex-wrap: wrap` —— `QHBoxLayout` 不换行，箱型多的时候
        # （火花 / 活动 / 传奇 / 武器 / 组合包 …）右边会顶出去。用 QGridLayout 一行列数自适应，
        # 装不下的自动落到下一行
        self._grid = QGridLayout(self.chips)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        # ⚠ chip 靠**左**：`QGridLayout` 的列默认把多余宽度摊给每一列，三颗 chip 会各被
        # 拉成 507 宽（探针：三列 507 / 507 / 507）。网页 `.packs-chips` 是 flex、chip 按内容
        # 排，右边是空白。每行右边补一根 `stretch` 列，把多余宽度全吃掉
        self._grid.setColumnStretch(self.CHIPS_PER_ROW, 1)
        box.addWidget(self.chips)

    #: 一行列数上限（`.packs-chips` 是 flex-wrap，箱型多就换行）
    CHIPS_PER_ROW = 6

    def set_data(self, data):
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        summary = data.get("summary") or {}
        current = data.get("pack_type")
        counts = {row["pack_type"]: row for row in (summary.get("type_counts") or [])}
        self._add("全部箱型", str(summary.get("total") or 0), None, current is None, "", counts)
        for kind in (summary.get("type_counts") or []):
            name = kind.get("pack_type") or ""
            self._add(name, str(kind.get("total") or 0), name, name == current,
                      "火花" if kind.get("counts_for_spark") else "活动", counts)
        # ⚠ 第 85 轮：末尾那根 `addStretch(1)` 把剩下的宽度变成**一个空占位** ——
        # 抓图上三颗 chip 右边跟着一大块深色空框（746 宽）。网页 `.packs-chips` 是
        # `display: flex; flex-wrap: wrap; gap: 8px`，没有弹簧，chip 挨着左边排满就换行。
        # 换成 `setContentsMargins` + 布局的 `alignment` 也管不了占位，直接不加热量的东西：
        # chip 少了让它靠左，多了自己换行靠 `flow`（QHBoxLayout 不换行，见下面）
        pass

    def _add(self, name, total, key, on, kind, counts):
        """一颗 chip：名字 +（非未识别类型的）火花/活动 + 数字那个胶囊。

        网页 `packs.html:135-143`：

        ```html
        <a class="pack-chip">全部箱型 <span class="num">{{ summary.total }}</span></a>
        … {{ kind.pack_type }} <span class="packs-chip-kind">火花</span>
            <span class="num">{{ kind.total }}</span>
        ```

        ⚠ 第 85 轮先试了富文本（`QPushButton` 的 `setText("<span …>24</span>")`）——
        **不渲染**，`QPushButton` 的文字走 `QStyle::drawItemText`，只认 `QLabel` 那套富文本，
        抓图上整串 `<span style="background-color:#1b1f27;…"> 24 </span>` 原样画出来。
        所以 chip 里面放三个 QLabel（`.num` 那个 QSS 画成胶囊）。
        ⚠ QLabel 会挡住按钮的点击区，三个都 `WA_TransparentForMouseEvents`"""
        chip = QPushButton()
        chip.setObjectName("evoPackChip")
        # ⚠ `QGridLayout` 的列默认 Expanding：不给 chip 定死，它会被拉到列宽（探针 63 宽），
        # 三个标签挤在 63 里各剩 9 像素 —— 抓图上「全盒」「史 火」「co 滞」。
        # `Maximum` = 最多到 sizeHint，多余宽度给右边那一列 stretch
        chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        chip.setCheckable(True)
        chip.setChecked(bool(on))
        chip.setProperty("_evo_hand_cursor", True)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(chip)
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(6)
        # ⚠ 第 85 轮：这两行原来写成一个元组里塞 `(kind, …) if kind else None` ——
        # 那个 `if/else` 作用于**元组的第二项**，`kind` 空的时候迭代对象变成
        # `((name, "evoPackChipName"), None)`，解包 `None` 直接 TypeError，
        # 整条 `showEvent → reload → set_data → _add` 炸掉，chips 高度 0（抓图上一个 chip 都没有）
        parts = [(name, "evoPackChipName", 13)]
        if kind:
            parts.append((kind, "evoPackChipKind", 12))
        # ⚠ 字号在**代码里**给：QSS 那三条 `QLabel#evoPackChipName` 落上以后 sizeHint
        # 还是按小字算的 —— 探针量到「全部箱型」sizeHint 32 像素（8 像素一个字）
        for label, object_name, size in parts:
            widget = QLabel(str(label))
            widget.setObjectName(object_name)
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            widget.setFont(qt_theme.font_px(size))
            # ⚠ 宽度按 fontMetrics 钉一个下限：真窗口里 `sizeHint()` 报「全部箱型」只有
            # 32 像素（8 像素一个字，13 像素的雅黑该是 52），chip 就被压到 63 宽、
            # 三个标签各剩 9 像素 —— 抓图上「全盒」「史 火」「co 滞」。
            # `setMinimumWidth` 只抬下限不封顶，多余宽度给右边那一列 stretch
            widget.setMinimumWidth(max(widget.fontMetrics().horizontalAdvance(str(label)) + 2,
                                       _chip_width(label, size)))
            lay.addWidget(widget)
        num = QLabel(f" {total} ")
        num.setObjectName("evoPackChipNum")
        num.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        num.setFont(qt_theme.font_px(12))
        num.setMinimumWidth(max(num.fontMetrics().horizontalAdvance(f" {total} ") + 8,
                                _chip_width(f" {total} ", 12)))
        lay.addWidget(num)
        if kind:
            chip.setToolTip(f"{kind}箱")
        chip.clicked.connect(lambda _c=False, k=key: self.picked.emit(k))
        chip._chip_colors = self._theme
        # ⚠ chip 的宽度自己算死：里面那个 `QHBoxLayout` 的 sizeHint 在标签钉了
        # minimumWidth 以后还是旧的（探针：标签 54 宽、chip 只有 63 —— `Maximum` 策略
        # 取 min(sizeHint, 列宽)，于是又被压回去）。三个标签的宽 + 两段间距 + 左右边距
        parts_w = [_chip_width(name, 13) + 12]
        if kind:
            parts_w.append(_chip_width(kind, 12) + 6)
        parts_w.append(_chip_width(f" {total} ", 12) + 8 + 12)
        chip.setFixedWidth(sum(parts_w) + 12)
        #: ⚠ 第 354 轮复查：`packs.html:136/:140` pack-chip `aria-current="true"`
        #: ——网页读屏念「当前」。壳里 chip 补 accessibleDescription
        #: （current 等价，这条是复查；on 态由 setChecked 切）
        if on:
            chip.setAccessibleDescription("当前")
        index = self._grid.count()
        self._grid.addWidget(chip, index // self.CHIPS_PER_ROW, index % self.CHIPS_PER_ROW)
        # ⚠ 第 85 轮在这里绕了三圈：先想给标签钉 `setMinimumWidth(sizeHint().width())`，
        # 又钉 `setFixedSize` —— 都不对。`sizeHint()` 是在 **QSS 上完之前**问的，
        # 「全部箱型」那时候只有 32 像素宽（8 像素一个字），钉死以后 13 像素的字画不进去，
        # 抓图上成了「全盒」「史 火」「co 滞」。真正该管的是**列**：
        # 每行右边那一列 `setColumnStretch(1)`，chip 就按内容排、靠左（上面已经设了）
        chip.adjustSize()
        return chip



def _chip_width(text, px):
    """一段文字大概多宽（像素）。

    ⚠ 第 85 轮：`fontMetrics().horizontalAdvance("全部箱型")` 在真窗口里报 **32** 像素
    （8 像素一个字），同一个 `QFont`（Microsoft YaHei UI、pixelSize 13）在裸 `QApplication`
    里是 **52**。窗口那边 QSS 已经上了、`QLabel#evoPackChipName { font-size: 13px }`
    生效，`fontMetrics()` 拿到的 advance 就不对了。于是 chip 被压到 63 宽、
    三个标签各剩 9 像素，抓图上「全盒」「史 火」「co 滞」。
    取「字体量的」和「按字符估的」里大的那个：CJK 一个字一个 em，别的算 0.55 em"""
    cjk = sum(1 for ch in str(text) if ord(ch) > 0x2E80)
    other = len(str(text)) - cjk
    return int(cjk * px + other * px * 0.55) + 2


class PackTable(_Themed, QTableWidget):
    """流水（`.packs-table`）：六列。点一行展开那一行下面那条（截图 + 核对表单）。"""

    row_opened = Signal(int)  # batch_id

    def __init__(self, parent=None):
        QTableWidget.__init__(self, parent)
        self.setObjectName("evoPackTable")
        self.setRowCount(0)
        self.setColumnCount(6)
        self.setHorizontalHeaderLabels(("时间", "箱型", "数量", "来源", "状态", "操作"))
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.horizontalHeader()
        header.setMinimumSectionSize(56)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(0, 150)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(5, 110)
        self.itemClicked.connect(lambda item: self.row_opened.emit(item.row()))

    def set_rows(self, batches, detail_id=None):
        self.setRowCount(len(batches))
        for row, batch in enumerate(batches):
            opened = detail_id is not None and batch["batch_id"] == detail_id
            pending = (batch.get("status") or "") == "pending"
            values = (
                (batch.get("recorded_at") or "")[:16],
                str(batch.get("pack_type") or "") + ("  传家宝碎片" if batch.get("heirloom") else ""),
                str(batch.get("quantity") or 0),
                "自动" if (batch.get("source") or "") == "auto" else "手动",
                "待核对" if pending else "已确认",
                "展开 ▾" if not opened else "收起 ▴",
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | (
                    Qt.AlignmentFlag.AlignRight if col in (2, 5) else Qt.AlignmentFlag.AlignLeft))
                self.setItem(row, col, item)
            self.setRowHeight(row, 34)
        self._fit()

    def _fit(self):
        """表长到内容那么高（第 100 轮，和战绩页 `qt_matches.MatchesPage._fit_table()` 一个毛病）。

        `list_box.addWidget(self.table)` 给的是视口剩下的那些，抓图上 6 行压进 3 行、
        表右边再冒一条竖滚动条；网页 `.table-wrap` 只有 `overflow-x: auto`，
        **竖向是整页滚**。用 `setMinimumHeight` 不用 `setFixedHeight`：
        展开的那一行还要往下长，行数少的时候也让 stretch 撑满。"""
        head_h = self.horizontalHeader().sizeHint().height()
        want = head_h + self.rowCount() * 34 + 2
        if want != self.minimumHeight():
            self.setMinimumHeight(want)

    def apply_theme(self):
        pass


class ManualDialog(_Themed, QWidget):
    """手动补记（`pack-manual-dialog`）：数量 + 箱型 + 传家宝 + 什么时候。"""

    saved = Signal(dict)

    def __init__(self, conn, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoDialog")
        self._conn = conn
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 22, 24, 22)
        box.setSpacing(12)
        self.title = QLabel("手动补记")
        self.title.setObjectName("evoDialogTitle")
        #: ⚠ 第 329 轮：`packs.html:258` pack-manual-title `aria-labelledby`
        #: ——网页读屏念 pack-manual-dialog 时带那个标题「手动补记」。壳里 title 是 QLabel
        #: （evoDialogTitle），补 accessibleDescription（labelledby 等价，245 已收，这条是复查）
        self.title.setAccessibleDescription("手动补记标题")
        box.addWidget(self.title)
        self.desc = QLabel("识别没读到、或者那局是手动开的：填一次记进流水")
        self.desc.setObjectName("evoStatsNote")
        self.desc.setProperty("muted", True)
        self.desc.setWordWrap(True)
        box.addWidget(self.desc)
        form = QGridLayout()
        form.setSpacing(10)
        self.qty = QDoubleSpinBox()
        self.qty.setObjectName("evoLoNum")
        self.qty.setRange(1, 999)
        self.qty.setValue(1)
        form.addWidget(QLabel("数量"), 0, 0)
        form.addWidget(self.qty, 0, 1)
        self.kind = QComboBox()
        self.kind.setObjectName("evoCombo")
        self.kind.addItems([pack_storage.UNKNOWN_PACK_TYPE] + list(pack_storage.SPARK_TYPES))
        #: `:25` 那个「自定义活动箱…」+ `:28-30` 那个 `disabled` 的名称框
        self.kind_custom = QLineEdit()
        self.kind_custom.setObjectName("evoLine")
        self.kind_custom.setAccessibleName("自定义活动箱名称")
        self.kind_custom.setPlaceholderText("活动箱名称")
        wire_custom_kind(self.kind, self.kind_custom)
        form.addWidget(QLabel("箱型"), 1, 0)
        form.addWidget(self.kind, 1, 1)
        form.addWidget(self.kind_custom, 1, 2)
        form.setColumnStretch(3, 1)
        self.heirloom = QCheckBox("传家宝碎片")
        form.addWidget(self.heirloom, 2, 0, 1, 2)
        box.addLayout(form)
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("手动添加错误")
        self.err.setProperty("muted", True)
        self.err.setWordWrap(True)
        box.addWidget(self.err)
        self.err.setVisible(False)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel = QPushButton("取消")
        self.cancel.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.cancel.setProperty("_evo_hand_cursor", True)
        self.cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel.clicked.connect(self.close)
        row.addWidget(self.cancel)
        self.ok = QPushButton("记一笔")
        self.ok.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.ok.setProperty("_evo_hand_cursor", True)
        self.ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok.clicked.connect(self._submit)
        row.addWidget(self.ok)
        box.addLayout(row)

    def _submit(self):
        quantity = int(self.qty.value())
        if quantity < 1:
            self.err.setText("数量至少 1")
            self.err.setVisible(True)
            return
        #: ⚠ 第 153 轮：`packs.html:259` 那个 form 带 `data-busy="正在保存…"` —— busy 包在
        #: 写库那一截（`saved.emit` 之后页面重画，`close()` 放最后）
        import qt_clips

        def _save():
            # insert_pack_batch 回的是新那行的 batch_id（一个 int），不是整行
            batch_id = pack_storage.insert_pack_batch(self._conn, quantity, pick_kind(self.kind, self.kind_custom),
                                                     status="confirmed", source="manual",
                                                     heirloom=self.heirloom.isChecked())
            self.saved.emit({"batch_id": batch_id, "quantity": quantity,
                             "pack_type": pick_kind(self.kind, self.kind_custom),
                             "heirloom": self.heirloom.isChecked()})

        qt_clips.press_busy(self.ok, SAVE_BUSY, _save)
        self.close()

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.desc.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")


#: 放大那张没图时那句（模板那边 `<img alt="">` 空着，壳里得有个字）
EMPTY_SHOT = "没有这张截图"
#: ⚠ 第 123 轮合一：模板那个 `#pack-shot-dialog`（`:355-362`）**只有标题 + 关闭 + 一张图**，
#: 可壳里 `ReviewDialog:1370-1379` 那一路有「上一条 / 下一条」。两处合一，导航这一套抽出来两处复用
SHOT_PREV = "← 上一条"
SHOT_NEXT = "下一条 →"
SHOT_PREV_ARIA = "上一条截图"
SHOT_NEXT_ARIA = "下一条截图"

#: `packs.html:356-362` 那个 `<dialog id="pack-shot-dialog">` 的头两样：
#: `:358` `<h2 id="pack-shot-title">开箱截图</h2>` + `:359` 那颗 `data-pack-close`「关闭」
SHOT_TITLE = "开箱截图"
SHOT_CLOSE = "关闭"


class ShotDialog(_Themed, QDialog):
    """点缩略图放大那一张（`packs.html:356-362` `#pack-shot-dialog`）。

    ⚠ 第 122 轮补的：模板那边 `.packs-receipts` 两张缩略图都是 `<button>`，点了走
    `:368-372` 那段 JS 把 `src` 换掉、`showModal()`。壳里 `PackDetail:972` 原来只有两张
    180×120 的 `QLabel`（`shot_pixmap(path, size=(180, 120))`），**点了什么都不发生**。
    这一格就是那个对话框：`.card-head`（标题 + 关闭）+ 一张原大的图。

    ⚠ 不弹模态 `QMessageBox` 那种阻塞的：`qt_dead` 那一支逐颗按，模态弹出来会卡住整个测试
    （第 117 轮 `recordings_watch` 那颗删除就是这么改成发信号的）。所以是 `show()` + 自己关。
    """

    def __init__(self, parent=None):
        QDialog.__init__(self, parent)
        self.setObjectName("evoPackShotDialog")
        self.setWindowTitle(SHOT_TITLE)
        self.resize(720, 540)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(10)
        #: `:357-360` `.dialog-body > .card-head`：左边标题、右边关闭
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title = QLabel(SHOT_TITLE)
        self.title.setObjectName("evoCardHead")
        head.addWidget(self.title)
        head.addStretch(1)
        self.close_btn = QPushButton(SHOT_CLOSE)
        self.close_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_btn.clicked.connect(self.close)
        head.addWidget(self.close_btn)
        box.addLayout(head)
        #: ⚠ 第 123 轮合一：`ReviewDialog:1370-1379` 那两颗搬进来。`_shots` 空的时候整排藏着
        #: （模板 `#pack-shot-dialog` 没有导航条，只有走 `set_shots()` 那条路才露）
        nav = QHBoxLayout()
        nav.setSpacing(8)
        self.prev = QPushButton(SHOT_PREV)
        self.prev.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.prev.setProperty("_evo_hand_cursor", True)
        self.prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.prev.setAccessibleName(SHOT_PREV_ARIA)
        self.prev.clicked.connect(lambda: self.go(self._index - 1))
        nav.addWidget(self.prev)
        self.next = QPushButton(SHOT_NEXT)
        self.next.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.next.setProperty("_evo_hand_cursor", True)
        self.next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.next.setAccessibleName(SHOT_NEXT_ARIA)
        self.next.clicked.connect(lambda: self.go(self._index + 1))
        nav.addWidget(self.next)
        nav.addStretch(1)
        box.addLayout(nav)
        self.nav = nav
        #: `:361` 那个 `<img alt="">`
        self.image = QLabel("")
        self.image.setObjectName("evoPackShotImage")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(360, 270)
        box.addWidget(self.image, 1)
        self._shots = []
        self._index = 0

    def set_shots(self, shots):
        """给一个 `[(label, path)]` 列表（合一之后两处都走这一条）。

        空列表 = 只有一张、没有导航（模板那个对话框的原样）。"""
        self._shots = [tuple(one) for one in (shots or [])]
        self._index = 0
        for widget in (self.prev, self.next):
            widget.setVisible(bool(self._shots))
        return self

    def go(self, index):
        """走到第 `index` 张（夹住）。返回成没成。"""
        if not self._shots:
            return False
        one = min(max(0, int(index)), len(self._shots) - 1)
        label, path = self._shots[one]
        self._index = one
        self.title.setText(label or SHOT_TITLE)
        self.prev.setEnabled(one > 0)
        self.next.setEnabled(one < len(self._shots) - 1)
        self._render(shot_pixmap(path) if path else None)
        self.show()
        self.raise_()
        self.activateWindow()
        return True

    def _render(self, pixmap):
        """换图 + 弹出来（`:369` `shotImage.src = …` + `shot.showModal()`）。"""
        if pixmap is not None and not pixmap.isNull():
            #: 原大图按窗口缩（模板那边 `<img>` 也是 `max-width: 100%`）
            self.image.setPixmap(pixmap.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
        else:
            self.image.setPixmap(QPixmap())
            self.image.setText(EMPTY_SHOT)
        self.show()
        self.raise_()
        self.activateWindow()
        return self

    def show_shot(self, pixmap):
        """只给一张图那一档（第 122 轮那个老接口，导航整排藏着）。"""
        return self._render(pixmap)


class PackDetail(_Themed, QFrame):
    """展开那一行（`packs.html` 184–237 行的 `.detail-row`）：
    两张截图 + 数量/箱型/传家宝 + 「认领这次」+「删除这次」+「确认这次」。"""

    action = Signal(str, int, dict)  # confirm / delete / claim, batch_id, 表单值

    #: `:227` 那颗「删除这次」先问一句（`DELETE_CONFIRM`），页面那侧接
    asked_delete = Signal(object, object)

    # ---------- 第 122 轮：缩略图点一下放大（`:356-362`） ----------
    def eventFilter(self, obj, event):
        """两张缩略图上的鼠标按下 —— `QLabel` 没有 clicked，只能自己接。

        ⚠ `QEvent.Type.MouseButtonPress`：`type(event)` 在 PySide6 里是枚举，
        `event.type()` 老写法在 6.8 起有 `DeprecationWarning`。"""
        from PySide6.QtCore import QEvent  # noqa: PLC0415

        if event.type() == QEvent.Type.MouseButtonPress and obj in [t for t, _ in self._shots.values()]:
            for key, (thumb, _label) in self._shots.items():
                if thumb is obj:
                    self.zoom_shot(key)
                    return True
        return QFrame.eventFilter(self, obj, event)

    def zoom_shot(self, key):
        """放大 `key` 那一张（`qty` / `reward`）。没图就什么都不弹（`:368` 那段 JS 也一样）。

        ⚠ 第 123 轮合一：改成走 `set_shots()` + `go()` —— 两张缩略图给一个列表，
        导航那一套跟 `ReviewDialog` 共用一个。"""
        if self._shot_paths.get(key) is None:
            return False
        if self.shot_dialog is None:
            self.shot_dialog = ShotDialog(self.window() or self)
        order = [kind for kind, (_thumb, _label) in self._shots.items()]
        self.shot_dialog.set_shots([(self._shots[kind][1], self._shot_paths.get(kind)) for kind in order])
        return self.shot_dialog.go(order.index(key) if key in order else 0)

    def __init__(self, conn, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("evoPackDetail")
        self._conn = conn
        self._batch = {}
        #: 第 122 轮：两张缩略图装的是 `eventFilter`（`QLabel` 没有「点了」那个信号）
        self.installEventFilter(self)
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 8, 0, 0)
        box.setSpacing(14)
        # 左边两张截图位
        self.shots = {}
        #: key → (那张缩略图, 它的说明字)：放大对话框要按 key 找回原图路径
        self._shots = {}
        self._shot_paths = {}
        self.shot_dialog = None
        for kind, label in SHOTS:
            cell = QWidget()
            cell.setObjectName("evoPackShot")
            cell_box = QVBoxLayout(cell)
            cell_box.setContentsMargins(8, 8, 8, 8)
            cell_box.setSpacing(4)
            thumb = QLabel(label)
            thumb.setObjectName("evoTileLabel")
            thumb.setProperty("muted", True)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setFixedHeight(120)
            thumb.setFrameShape(QFrame.Shape.Box)        # 可点的那两张有框
            thumb.setProperty("_evo_hand_cursor", True)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            thumb.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            #: ⚠ 第 122 轮：`:356-362` 那个放大对话框（模板那边缩略图本身就是 `<button>`）
            thumb.setAccessibleName(label + "，点一下看大图")
            thumb.setToolTip(label + "，点一下看大图")
            thumb.installEventFilter(self)
            cell_box.addWidget(thumb)
            self._shots[kind] = (thumb, label)
            cap = QLabel(label)
            cap.setObjectName("evoLoNote")
            cap.setProperty("muted", True)
            cell_box.addWidget(cap)
            box.addWidget(cell)
            self.shots[kind] = thumb
        # 右边那张表单
        form = QVBoxLayout()
        form.setSpacing(8)
        self.note = QLabel("")
        self.note.setObjectName("evoLoNote")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        form.addWidget(self.note)
        self.reason = QLabel("")
        self.reason.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.reason.setAccessibleName("核对理由")
        self.reason.setProperty("muted", True)
        self.reason.setWordWrap(True)
        form.addWidget(self.reason)
        self.reason.setVisible(False)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        grid.addWidget(QLabel("数量"), 0, 0)
        self.qty = QDoubleSpinBox()
        self.qty.setObjectName("evoLoNum")
        self.qty.setRange(1, 9999)
        self.qty.setDecimals(0)
        grid.addWidget(self.qty, 0, 1)
        grid.addWidget(QLabel("箱型"), 1, 0)
        self.kind = QComboBox()
        self.kind.setObjectName("evoCombo")
        self.kind.addItems([pack_storage.UNKNOWN_PACK_TYPE] + list(pack_storage.SPARK_TYPES))
        #: `:196-208` 那个编辑框（数量 / 箱型 / 传家宝）—— 箱型那一格同一个 `wire_custom_kind`
        self.kind_custom = QLineEdit()
        self.kind_custom.setObjectName("evoLine")
        self.kind_custom.setAccessibleName("自定义活动箱名称")
        self.kind_custom.setPlaceholderText("活动箱名称")
        wire_custom_kind(self.kind, self.kind_custom)
        grid.addWidget(self.kind, 1, 1)
        grid.addWidget(self.kind_custom, 1, 2)
        grid.setColumnStretch(3, 1)
        self.heirloom = QCheckBox("开出传家宝碎片")
        grid.addWidget(self.heirloom, 2, 0, 1, 2)
        form.addLayout(grid)
        # 三个动作
        row = QHBoxLayout()
        row.setSpacing(8)
        #: `:218` 那个 `<select name="account" aria-label="将本次开箱认领到哪个游戏账号">`
        #: （`:71` 那条横幅上那个是「认领到哪个游戏账号」，两处字不一样，照抄）
        self.claim_box = QWidget()
        self.claim_box.setAccessibleName("将本次开箱认领到哪个游戏账号")
        claim_row = QHBoxLayout(self.claim_box)
        claim_row.setContentsMargins(0, 0, 0, 0)
        claim_row.setSpacing(6)
        self.claim_to = QComboBox()
        self.claim_to.setObjectName("evoCombo")
        claim_row.addWidget(self.claim_to)
        self.claim = QPushButton("认领这次")
        self.claim.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.claim.setProperty("_evo_hand_cursor", True)
        self.claim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.claim.clicked.connect(lambda: self.action.emit("claim", self._batch.get("batch_id"), self.values()))
        claim_row.addWidget(self.claim)
        self.claim_box.setVisible(False)
        row.addWidget(self.claim_box)
        self.delete = QPushButton("删除这次")
        self.delete.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete.setProperty("_evo_hand_cursor", True)
        self.delete.setCursor(Qt.CursorShape.PointingHandCursor)
        #: ⚠ `evoIdempotent` 那一族不管确认框 —— `tools/qt_dead.py` 逐颗按的时候
        #: `QMessageBox.question` 是**模态**的，没人点就卡住。所以确认走
        #: `asked_delete` 信号（页面那侧弹），弹窗那一支由 `qt_dead` 的 `opened` 那个桶接
        self.delete.clicked.connect(lambda: self.asked_delete.emit(self._batch.get("batch_id"), self.values()))
        row.addWidget(self.delete)
        row.addStretch(1)
        self.confirm = QPushButton("确认这次")
        self.confirm.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.confirm.setProperty("_evo_hand_cursor", True)
        self.confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm.clicked.connect(lambda: self.action.emit("confirm", self._batch.get("batch_id"), self.values()))
        row.addWidget(self.confirm)
        form.addLayout(row)
        wrap = QWidget()
        wrap.setObjectName("evoPackText")
        wrap.setLayout(form)
        box.addWidget(wrap, 1)

    # ---------- 填进去 ----------
    def set_batch(self, batch, accounts=None, default_claim=None):
        self._batch = batch or {}
        pending = (batch.get("status") or "") == "pending"
        if batch.get("quantity"):
            self.qty.setValue(min(9999, max(1, int(batch["quantity"]))))
        self.heirloom.setChecked(bool(batch.get("heirloom")))
        kind = batch.get("pack_type") or pack_storage.UNKNOWN_PACK_TYPE
        index = self.kind.findText(kind)
        self.kind.setCurrentIndex(max(0, index))
        # 「确认这次」那句话待核对和已确认不一样。⚠ 第 121 轮：`:232` 模板那个三元是
        # `{{ '确认这次' if pending else '保存修改' }}` —— 壳里第二支写成了「保存」（少两个字的切点对不上）
        self.confirm.setText("确认这次" if pending else "保存修改")
        self._shot_paths = {}
        for key, path in (("qty", batch.get("qty_shot")), ("reward", batch.get("reward_shot"))):
            pix = shot_pixmap(path)
            self.shots[key].setPixmap(pix) if pix else None
            self.shots[key].setText("") if pix else None
            #: ⚠ 第 122 轮：放大那张要**原大**（缩略图那张是 180×120 缩过的），
            #: 所以按路径存一份、点了再问一次
            self._shot_paths[key] = path
        note = batch.get("player_name") or ""
        if batch.get("edited"):
            note = f"{note} · 改过" if note else "改过"
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.reason.setText(batch.get("reason") or "")
        self.reason.setVisible(bool(batch.get("reason")))
        # 未归属那条才能认领
        many = len(accounts or []) >= 2
        self.claim_box.setVisible(bool(many and batch.get("account_id") is None))
        if many and self.claim_box.isVisible():
            self.claim_to.clear()
            for account in accounts or []:
                self.claim_to.addItem(account.get("display_name") or "", account.get("id"))
            if default_claim is not None:
                index = self.claim_to.findData(default_claim)
                if index >= 0:
                    self.claim_to.setCurrentIndex(index)

    def values(self):
        got = {"quantity": int(self.qty.value()), "pack_type": pick_kind(self.kind, self.kind_custom),
               "heirloom": self.heirloom.isChecked()}
        #: ⚠ 第 147 轮（PR #297 评审）：单条认领的目标账号——原来 values() 不带它，
        #: `_detail_action("claim")` 拿到的永远是 None，`claim_unowned_packs` 找不到
        #: 目标账号直接回 0，一颗按下去什么都没发生
        if self.claim_box.isVisible():
            got["account_id"] = self.claim_to.currentData()
        return got

    def apply_theme(self):
        colors = self.colors()
        self.note.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.reason.setStyleSheet(f"color: {colors['accent']}; font-size: 12px;")


class ReviewDialog(_Themed, QWidget):
    """核对开箱记录（`pack-review-dialog`，268–354 行）：进度 + 批量栏 + 两张截图 + 三个字段 +
    上一条/下一条 + 删除这次/确认这次。数据来自 `collect_pending()`，壳里一次算好一个列表。"""

    closed = Signal()

    def __init__(self, conn, accounts=None, default_claim=None, parent=None):
        QWidget.__init__(self, parent)
        self.setObjectName("evoDialog")
        self._conn = conn
        self._accounts = accounts or []
        self._default_claim = default_claim
        self._items = []
        self._index = 0
        #: ⚠ 第 123 轮合一：`_item` 原来是 `pick()` 里才建的（`:1492` 那句 `self._item = item`），
        #: 没 pick 过就点缩略图 → `AttributeError`（`eventFilter` 里炸出来的是
        #: 「Error calling Python override of QWidget::eventFilter」，`run_all` 只看到一个 exit 1）
        self._item = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 18)
        box.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        side = QVBoxLayout()
        side.setSpacing(2)
        self.progress = QLabel("")
        self.progress.setObjectName("evoLoNote")
        self.progress.setProperty("muted", True)
        side.addWidget(self.progress)
        self.title = QLabel("核对开箱记录")
        self.title.setObjectName("evoDialogTitle")
        side.addWidget(self.title)
        head.addLayout(side)
        head.addStretch(1)
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("evoIconBtn")
        self.close_btn.setFixedSize(28, 28)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.close_btn.setProperty("_evo_hand_cursor", True)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self._close)
        head.addWidget(self.close_btn)
        box.addLayout(head)
        # 批量那一栏（勾选了几条才出现——壳里是「全选」那个勾）
        #: ⚠ 第 234 轮：`packs.html:283` 那个 `#pack-review-bulk` 是 `hidden`
        #: （勾够两条才露，JS `:429` `reviewBulk.hidden = count < 2`）——壳里
        #: bulk 那一行裸加进 box 没有宿主，包一层 QWidget 挂名字，count<2 收起来
        bulk_host = QWidget()
        bulk_host.setObjectName("evoPacksReviewBulk")
        bulk_host.setAccessibleName("批量确认")
        self.bulk_host = bulk_host
        bulk = QHBoxLayout(bulk_host)
        bulk.setContentsMargins(0, 0, 0, 0)
        bulk.setSpacing(8)
        self.all_box = QCheckBox("全选")
        bulk_host.setVisible(False)   # ⚠ 234 轮：网页 :283 hidden 起步
        bulk.addWidget(self.all_box)
        self.bulk_label = QLabel("统一箱型")
        self.bulk_label.setObjectName("evoLoFieldName")
        self.bulk_label.setProperty("muted", True)
        bulk.addWidget(self.bulk_label)
        self.bulk_type = QComboBox()
        self.bulk_type.setObjectName("evoCombo")
        self.bulk_type.addItem("选择箱型", "__unset__")
        for kind in pack_storage.SPARK_TYPES:
            self.bulk_type.addItem(kind, kind)
        self.bulk_type.addItem(CUSTOM_LABEL, CUSTOM)
        #: `:281` 那个 `<select id="pack-review-bulk-type" aria-label="统一箱型">`
        self.bulk_type.setAccessibleName("统一箱型")
        bulk.addWidget(self.bulk_type)
        #: `:286-287` 那个 `<input id="pack-review-bulk-custom" type="text"
        #: aria-label="自定义活动箱名称" placeholder="活动箱名称" hidden>` ——
        #: 选「自定义活动箱…」才露（网页是 `hidden` + 那段脚本切）
        custom = QLineEdit()
        custom.setObjectName("evoLine")
        custom.setAccessibleName("自定义活动箱名称")
        custom.setPlaceholderText("活动箱名称")
        custom.setVisible(False)
        bulk.addWidget(custom)
        self.bulk_custom = custom
        self.bulk_type.currentIndexChanged.connect(
            lambda _i: custom.setVisible(self.bulk_type.currentData() == CUSTOM))
        self.bulk = QPushButton("批量确认")
        self.bulk.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.bulk.setProperty("_evo_hand_cursor", True)
        self.bulk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bulk.clicked.connect(self._bulk)
        bulk.addWidget(self.bulk)
        bulk.addStretch(1)
        box.addWidget(bulk_host)
        self.err = QLabel("")
        self.err.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.err.setAccessibleName("核对错误")
        self.err.setProperty("muted", True)
        self.err.setWordWrap(True)
        box.addWidget(self.err)
        self.err.setVisible(False)
        # 中间：两张截图 + 表单
        body = QHBoxLayout()
        body.setSpacing(14)
        self.thumbs = {}
        self._rev_shots = {}
        #: ⚠ 第 123 轮合一：跟 `PackDetail` 共用一个 `ShotDialog`
        self.shot_dialog = None
        for kind, label in SHOTS:
            cell = QWidget()
            cell.setObjectName("evoPackShot")
            cell_box = QVBoxLayout(cell)
            cell_box.setContentsMargins(8, 8, 8, 8)
            cell_box.setSpacing(4)
            thumb = QLabel(f"暂无{label}")
            thumb.setObjectName("evoTileLabel")
            thumb.setProperty("muted", True)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setFixedHeight(150)
            thumb.setMinimumWidth(190)
            #: ⚠ 第 123 轮合一：模板 `:298` 那两个 `<a data-pack-review-shot>` 也是点一下
            #: 弹同一个 `#pack-shot-dialog`（JS `:729-733` `openShot(shotLink, label)`）——
            #: 壳里这两张原来只能看、不能放大。手型光标 + 框 + 装进 eventFilter
            thumb.setFrameShape(QFrame.Shape.Box)
            thumb.setProperty("_evo_hand_cursor", True)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            thumb.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            thumb.setAccessibleName(label + "，点一下看大图")
            thumb.setToolTip(label + "，点一下看大图")
            thumb.installEventFilter(self)
            cell_box.addWidget(thumb)
            cap = QLabel(label)
            cap.setObjectName("evoLoNote")
            cap.setProperty("muted", True)
            cell_box.addWidget(cap)
            body.addWidget(cell)
            self.thumbs[kind] = thumb
            self._rev_shots[kind] = (thumb, label)
        form = QVBoxLayout()
        form.setSpacing(6)
        meta = QHBoxLayout()
        meta.setSpacing(16)
        self.time_label = QLabel("")
        self.time_label.setObjectName("evoLoNote")
        self.time_label.setProperty("muted", True)
        meta.addWidget(self.time_label)
        self.player_label = QLabel("")
        self.player_label.setObjectName("evoLoNote")
        self.player_label.setProperty("muted", True)
        meta.addWidget(self.player_label)
        self.player_label.setVisible(False)
        meta.addStretch(1)
        form.addLayout(meta)
        self.reason = QLabel("")
        self.reason.setObjectName("evoLoErr")
        #: ⚠ 第 217 轮：role="alert" 的壳等价——aria 那边出现即播报；
        #: 壳里读屏落到这条时念得出「哪个字段的错」。
        self.reason.setAccessibleName("核对理由")
        self.reason.setProperty("muted", True)
        self.reason.setWordWrap(True)
        form.addWidget(self.reason)
        self.reason.setVisible(False)
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(6)
        grid.addWidget(QLabel("数量"), 0, 0)
        self.qty = QDoubleSpinBox()
        self.qty.setObjectName("evoLoNum")
        self.qty.setRange(1, 9999)
        self.qty.setDecimals(0)
        grid.addWidget(self.qty, 0, 1)
        grid.addWidget(QLabel("箱型"), 1, 0)
        self.kind = QComboBox()
        self.kind.setObjectName("evoCombo")
        self.kind.addItem(pack_storage.UNKNOWN_PACK_TYPE)
        for kind in pack_storage.SPARK_TYPES:
            self.kind.addItem(kind)
        self.kind_custom = QLineEdit()
        self.kind_custom.setObjectName("evoLine")
        self.kind_custom.setAccessibleName("自定义活动箱名称")
        self.kind_custom.setPlaceholderText("活动箱名称")
        wire_custom_kind(self.kind, self.kind_custom)
        grid.addWidget(self.kind, 1, 1)
        grid.addWidget(self.kind_custom, 1, 2)
        grid.setColumnStretch(3, 1)
        self.heirloom = QCheckBox("开出传家宝碎片")
        grid.addWidget(self.heirloom, 2, 0, 1, 2)
        form.addLayout(grid)
        form.addStretch(1)
        wrap = QWidget()
        wrap.setObjectName("evoPackText")
        wrap.setLayout(form)
        body.addWidget(wrap, 1)
        box.addLayout(body, 1)
        # 底栏
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.prev = QPushButton("← 上一条")
        self.prev.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.prev.setProperty("_evo_hand_cursor", True)
        self.prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev.clicked.connect(lambda: self.go(self._index - 1))
        foot.addWidget(self.prev)
        self.next = QPushButton("下一条 →")
        self.next.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.next.setProperty("_evo_hand_cursor", True)
        self.next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next.clicked.connect(lambda: self.go(self._index + 1))
        foot.addWidget(self.next)
        self.in_list = QPushButton("在列表查看 →")
        self.in_list.setObjectName("evoTextLink")
        self.in_list.setFlat(True)
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.in_list.setProperty("_evo_hand_cursor", True)
        self.in_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.in_list.clicked.connect(self._close)
        foot.addWidget(self.in_list)
        foot.addStretch(1)
        self.delete = QPushButton("删除这次")
        self.delete.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.delete.setProperty("_evo_hand_cursor", True)
        self.delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete.clicked.connect(self._delete)
        foot.addWidget(self.delete)
        self.confirm = QPushButton("确认这次")
        self.confirm.setObjectName("evoPrimary")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.confirm.setProperty("_evo_hand_cursor", True)
        self.confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm.clicked.connect(self._confirm)
        foot.addWidget(self.confirm)
        box.addLayout(foot)

    # ---------- 队列 ----------
    def load(self, items):
        """塞一批进去（`collect_pending` 的 items）。"""
        self._items = list(items or [])
        self._index = 0
        self.pick(0)
        return self

    def go(self, index):
        if not self._items:
            return
        self._index = max(0, min(int(index), len(self._items) - 1))
        self.pick(self._index)

    def pick(self, index):
        """第 index 条填进对话框。"""
        self._index = max(0, min(int(index), max(0, len(self._items) - 1)))
        item = self._items[self._index] if self._items else None
        self._item = item
        text = f"第 {self._index + 1} 条 / 共 {len(self._items)} 条" if item else "没有待核对的了"
        self.progress.setText(text)
        #: ⚠ 第 310 轮：`packs.html:97` progress `role="progressbar"`——网页读屏念
        #: 「进度条，第 N 条 / 共 M 条」。壳里 progress 是 QLabel，补 accessibleDescription 同步
        self.progress.setAccessibleDescription(text)
        for widget in (self.qty, self.kind, self.heirloom, self.prev, self.next, self.delete, self.confirm,
                       self.in_list, self.all_box, self.bulk_type, self.bulk):
            widget.setVisible(item is not None)
        self.title.setVisible(item is not None)
        if item is None:
            return
        self.qty.setValue(min(9999, max(1, int(item["quantity"] or 1))))
        self.heirloom.setChecked(bool(item["heirloom"]))
        #: ⚠ 第 147 轮（PR #297 评审）：框打开那一刻的传家宝状态记下来，确认时当
        #: `expected_heirloom` 交给乐观锁——原来不记，识别器在框开着的时候补记成 1，
        #: 旧表单再确认又把 1 写回 0（网页 `_review_error(row, editing=True)` 那道）
        self._expected = "1" if item["heirloom"] else "0"
        index = self.kind.findText(item["pack_type"] or pack_storage.UNKNOWN_PACK_TYPE)
        self.kind.setCurrentIndex(max(0, index))
        self.time_label.setText(f"开箱时间 {item['recorded_at']}")
        self.player_label.setText(f"账号 {item['player_name']}")
        self.player_label.setVisible(bool(item["player_name"]))
        self.reason.setText(item["reason"])
        self.reason.setVisible(bool(item["reason"]))
        for key, path in (("qty", item["qty_shot"]), ("reward", item["reward_shot"])):
            pix = shot_pixmap(path)
            self.thumbs[key].setPixmap(pix) if pix else None
            self.thumbs[key].setText("") if pix else None
        self.prev.setEnabled(self._index > 0)
        self.next.setEnabled(self._index < len(self._items) - 1)
        self.err.setVisible(False)
        self._sync_bulk()

    def _sync_bulk(self):
        """`packs.html:429` `reviewBulk.hidden = count < 2`。

        ⚠ 第 234 轮：网页勾够两条（有数量、非零）才露 bulk 那一行；壳里原来
        bulk_type/bulk 跟着 item is not None 常驻——只有一条时也占一行。"""
        count = sum(1 for item in self._items
                    if int(item.get("quantity") or 1) >= 1)
        self.bulk_host.setVisible(count >= 2)

    def current(self):
        return self._item or {}

    def _pack_type(self):
        """箱型那一格真正的值（`pick_kind`：选了「自定义活动箱…」就用名称框那个）。"""
        return pick_kind(self.kind, self.kind_custom)

    def values(self):
        return {"quantity": int(self.qty.value()), "pack_type": self._pack_type(),
                "heirloom": self.heirloom.isChecked()}

    # ---------- 第 123 轮合一：这两张也能点大（模板 `:298` `:729-733`）----------
    def eventFilter(self, obj, event):
        """两张缩略图上的鼠标按下（`QLabel` 没有 clicked）。"""
        from PySide6.QtCore import QEvent  # noqa: PLC0415

        if event.type() == QEvent.Type.MouseButtonPress and obj in [t for t, _ in self._rev_shots.values()]:
            for kind, (thumb, _label) in self._rev_shots.items():
                if thumb is obj:
                    self.zoom_shot(kind)
                    return True
        return QWidget.eventFilter(self, obj, event)

    def zoom_shot(self, kind):
        """放大核对那两张里的 `kind`。跟 `PackDetail.zoom_shot()` 共用 `ShotDialog` 那一套导航。"""
        order = [one[0] for one in SHOTS]
        self.shot_dialog = self.shot_dialog or ShotDialog(self.window() or self)
        self.shot_dialog.set_shots([(self._rev_shots[one][1], (self._item or {}).get(one + "_shot"))
                                    for one in order])
        return self.shot_dialog.go(order.index(kind) if kind in order else 0)

    def _say(self, why):
        self.err.setText(why)
        self.err.setVisible(bool(why))

    def _confirm(self):
        ok, why = confirm_one(self._conn, self.current().get("batch_id"), self.qty.value(),
                              self._pack_type(), self.heirloom.isChecked(),
                              expected_heirloom=getattr(self, "_expected", None))
        if not ok:
            self._say(why)
            return
        self._drop_current("已核对这一条。")

    def _delete(self):
        _ok, why, _warn = delete_one(self._conn, self.current().get("batch_id"))
        if not why or not _ok:
            self._say(why)
            return
        self._drop_current("已删除。")

    def _drop_current(self, say):
        """核对完一条：从列表里拿掉、停在原位（网页是自动跳下一条）。"""
        if self._items:
            self._items.pop(self._index)
        self._index = min(self._index, max(0, len(self._items) - 1))
        self.pick(self._index)
        self._say(say)

    def _bulk(self):
        """批量确认：全选那一栏勾着就是全部，没勾就是当前这一条。"""
        ids = [item["batch_id"] for item in self._items] if self.all_box.isChecked() else \
            [self.current().get("batch_id")]
        kind = self.bulk_type.currentData() or self.bulk_type.currentText()
        result = bulk_confirm(self._conn, ids, kind)
        if not result["ok"]:
            self._say(result["error"])
            return
        done = set()
        for item in self._items:
            if item["batch_id"] in ids:
                done.add(item["batch_id"])
        self._items = [item for item in self._items if item["batch_id"] not in done]
        self._index = min(self._index, max(0, len(self._items) - 1))
        self.pick(self._index)
        self._say(f"确认了 {result['confirmed']} 条" + (f"，跳过 {result['skipped']} 条"
                                                      if result["skipped"] else ""))

    def _close(self):
        self.closed.emit()
        self.hide()

    def count(self):
        return len(self._items)

    def apply_theme(self):
        colors = self.colors()
        self.title.setStyleSheet(f"color: {colors['text']};")
        self.progress.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.time_label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.player_label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.reason.setStyleSheet(f"color: {colors['accent']}; font-size: 12px;")
        self.err.setStyleSheet(f"color: {colors['accent']}; font-size: 12px;")
        self.bulk_label.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")





class PacksPage(_Themed, QWidget):
    """开箱页（`packs.html`）：常驻说明 + 两张卡 + 箱型 chip + 流水 + 分页。

    ⚠ 第 405 轮复查：`packs.html:42-89` 2 处 aria-hidden="true"——svg 24（:42 空态那颗大
    图标）+ svg 16（:89 卡上/按钮上那颗小图标）。壳里那批全是 QLabel 文字/手搓字形/
    装饰 QFrame——读屏只念 accessibleName（空态报那句话），装饰件天然不念
    （aria-hidden 等价，这条是复查）。
    装饰 QFrame——读屏只念 accessibleName（空态报那句话），装饰件不念
    （aria-hidden 等价，这条是复查）。

    ⚠ 第 449 轮复查（P2 aria-label 面）：`packs.html` 8 条 aria-label 壳侧对账——
    开箱计数器测试说明（:41 → :419）· 认领到哪个游戏账号（:72 → 横幅 claim 顶着）·
    pity-toggle（:88 → :499 gear，331/334 已收）· 筛选开箱记录（:152 → FilterSeg
    accessibleName）· 将本次开箱认领到哪个游戏账号（:219 → :1276 claim_box）·
    关闭审核（:280 → 审核对话框 close 顶着）· 统一箱型（:285 → :1440 bulk_type）·
    自定义活动箱名称（:290 → :952 kind_custom）——壳侧 accessibleName 全顶着。
    """

    def __init__(self, conn, parent=None, defer=True):
        QWidget.__init__(self, parent)
        self.setObjectName("evoPage")
        self._conn = conn
        self._data = {}
        self._loaded = not defer
        self._filter = "all"
        self._detail_id = None  # 展开的是哪一行
        self._review = None
        self.detail = None  # 展开那一行那块（第一次点开才建）
        self._pack_type = None
        self._page_number = 1
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("evoScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        shell.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("evoPacksBody")
        self.scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(qt_theme.CONTENT_PAD[0], qt_theme.CONTENT_PAD[1], qt_theme.CONTENT_PAD[1],
                                qt_theme.CONTENT_PAD[2])
        root.setSpacing(CARD_GAP)
        self.banner = PacksBanner()
        # ⚠ 第 109 轮：这一句原来是 `lambda _k: None` —— 信号发了、`link_clicked("pool")`
        # 落进一个空 lambda。网页那边是一颗 `<a href="https://pool.evotracker.cn/">`
        self.banner.link_clicked.connect(self._open_link)
        root.addWidget(self.banner)
        # 待核对那条横幅（有 pending 才出现）
        self.warn = WarnBanner()
        self.warn.clicked.connect(self.open_review)
        root.addWidget(self.warn)
        self.warn.setVisible(False)
        # 未归属那条（账号 ≥2 才有）
        self.unowned = QWidget()
        unowned_box = QHBoxLayout(self.unowned)
        unowned_box.setContentsMargins(16, 12, 16, 12)
        unowned_box.setSpacing(10)
        self.unowned_text = QLabel("")
        self.unowned_text.setObjectName("evoStatsNote")
        self.unowned_text.setProperty("muted", True)
        unowned_box.addWidget(self.unowned_text, 1)
        self.unowned_btn = QPushButton("查看未归属")
        self.unowned_btn.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.unowned_btn.setProperty("_evo_hand_cursor", True)
        self.unowned_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unowned_btn.clicked.connect(self._toggle_unowned)
        unowned_box.addWidget(self.unowned_btn)
        #: `:69-76` 那个 `inline-claim`：一个 `<select aria-label="认领到哪个游戏账号">`
        #: + 「一键认领全部」。壳里以前只有那句话和「查看未归属」一颗 ——
        #: `game_accounts.claim_unowned_packs()` 第 85 轮就写好了、`panel_packs.py:232`
        #: 那个路由也在，**壳里没人喊**（第 114 类）
        claim = QWidget()
        claim_box = QHBoxLayout(claim)
        claim_box.setContentsMargins(0, 0, 0, 0)
        claim_box.setSpacing(6)
        self.unowned_pick = QComboBox()
        self.unowned_pick.setObjectName("evoCombo")
        self.unowned_pick.setAccessibleName("认领到哪个游戏账号")
        self.unowned_pick.setMinimumWidth(150)
        claim_box.addWidget(self.unowned_pick)
        self.unowned_claim = QPushButton("一键认领全部")
        self.unowned_claim.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.unowned_claim.setProperty("_evo_hand_cursor", True)
        self.unowned_claim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unowned_claim.clicked.connect(self._claim_unowned)
        claim_box.addWidget(self.unowned_claim)
        unowned_box.addWidget(claim)
        self.unowned.setVisible(False)
        root.addWidget(self.unowned)
        # 上面两张卡一行
        top = QWidget()
        cols = QHBoxLayout(top)
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(CARD_GAP)
        self.spark = SparkCard()
        self.overview = OverviewCard()
        # ⚠ 第 109 轮：`manual_clicked` 声明了、按钮也接上了，**页面这一头没人接** ——
        # `open_manual()` 写好了（第 21 轮那批），全仓库零个调用（第 56 类那一族）。
        # `tools/qt_dead.py` 按下去量出来「什么都没发生」
        self.overview.manual_clicked.connect(self.open_manual)
        self.spark.setMinimumWidth(0)
        self.overview.setMinimumWidth(0)
        cols.addWidget(self.spark, 1)
        cols.addWidget(self.overview, 1)
        root.addWidget(top)
        self.chips = TypeChips()
        self.chips.picked.connect(self._pick_type)
        root.addWidget(self.chips)
        # 流水
        self.list_card = QFrame()
        self.list_card.setObjectName("evoPacksCard")
        self.list_card.setProperty("card", True)
        list_box = QVBoxLayout(self.list_card)
        list_box.setContentsMargins(22, 18, 22, 18)
        list_box.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.list_title = QLabel("开箱记录")
        self.list_title.setObjectName("evoCardHead")
        head.addWidget(self.list_title)
        head.addStretch(1)
        self.filters = {}
        seg = QWidget()
        seg_box = QHBoxLayout(seg)
        seg_box.setContentsMargins(0, 0, 0, 0)
        seg_box.setSpacing(6)
        for key, label in FILTERS:
            btn = QPushButton(label)
            btn.setObjectName("evoRange")
            btn.setCheckable(True)
            btn.setProperty("_evo_hand_cursor", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self.pick_filter(k))
            self.filters[key] = btn
            seg_box.addWidget(btn)
        self.filters["all"].setChecked(True)
        #: `:151` 那个 `<div class="seg" aria-label="筛选开箱记录">`
        seg.setAccessibleName("筛选开箱记录")
        head.addWidget(seg)  # seg 自己就是 seg_box 的父级，别再 addWidget 一次
        list_box.addLayout(head)
        self.table = PackTable()
        self.table.row_opened.connect(self._row_clicked)
        list_box.addWidget(self.table)
        #: `:240` 那个 `colspan="6" class="empty"` 的两句（看 `summary.batch_count` 分）
        self.empty = QLabel(EMPTY_NONE)
        self.empty.setObjectName("evoRangeEmpty")
        self.empty.setProperty("muted", True)
        list_box.addWidget(self.empty)
        self.empty.setVisible(False)
        # 分页
        foot = QHBoxLayout()
        self.page_note = QLabel("")
        self.page_note.setObjectName("evoStatsNote")
        self.page_note.setProperty("muted", True)
        foot.addWidget(self.page_note)
        foot.addStretch(1)
        self.prev = QPushButton("上一页")
        self.prev.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.prev.setProperty("_evo_hand_cursor", True)
        self.prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev.clicked.connect(lambda: self.go_page(self._page_number - 1))
        foot.addWidget(self.prev)
        self.next = QPushButton("下一页")
        self.next.setObjectName("evoGhost")
        # ⚠ 第 209 轮：禁用面——setEnabled(False) 后手型不收（web :disabled cursor:default）
        self.next.setProperty("_evo_hand_cursor", True)
        self.next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next.clicked.connect(lambda: self.go_page(self._page_number + 1))
        foot.addWidget(self.next)
        list_box.addLayout(foot)
        root.addWidget(self.list_card, 1)
        self._dialog = None
        if not defer:
            self.reload()

    # ---------- 取数 ----------
    def reload(self):
        self._data = collect_packs(self._conn, self._filter, self._pack_type, self._page_number,
                                   self._detail_id, int(self.spark.spin.value()))
        self.set_data(self._data)

    def set_data(self, data):
        self._data = data
        summary = data.get("summary") or {}
        pending = int(summary.get("pending_count") or 0)
        self.warn.set_text(f"有 {pending} 次开箱待核对" if pending else "")
        self.warn.setVisible(bool(pending) and data.get("filter") != "pending")
        many = len(data.get("accounts") or []) >= 2
        unowned = int(data.get("unowned_count") or 0)
        self.unowned.setVisible(bool(many and unowned))
        if many and unowned:
            back = data.get("filter") == "unowned"
            self.unowned_text.setText(f"有 {unowned} 次未归属开箱记录（不计入任何账号的保底进度）")
            self.unowned_btn.setText("返回当前账号" if back else "查看未归属")
            #: `:72-75` 那个 select：每个账号一项，`default_claim_id` 那颗 selected
            default_claim = data.get("claim_default")
            keep = self.unowned_pick.currentData()
            self.unowned_pick.clear()
            for one in data.get("accounts") or []:
                self.unowned_pick.addItem(one.get("display_name") or f"账号 {one.get('id')}", one.get("id"))
            index = self.unowned_pick.findData(keep if keep is not None else default_claim)
            if index >= 0:
                self.unowned_pick.setCurrentIndex(index)
        self.spark.set_data(data)
        self.overview.set_data(data)
        self.chips.set_data(data)
        batches = data.get("batches") or []
        self.table.set_rows(batches, self._detail_id)
        self._show_detail(batches)
        self.table.setVisible(bool(batches))
        self.empty.setVisible(not batches)
        #: `:240`：一批都没有 → 「还没有使用Evo开过任何箱子哦」；有批但筛没了 → 后一句
        self.empty.setText(EMPTY_NONE if not int(summary.get("batch_count") or 0) else EMPTY_FILTER)
        pages = int(data.get("pages") or 1)
        self.page_note.setText(f"第 {data.get('page') or 1} / {pages} 页 · 共 {data.get('total') or 0} 条")
        self.prev.setEnabled((data.get("page") or 1) > 1)
        self.next.setEnabled((data.get("page") or 1) < pages)
        for key, btn in self.filters.items():
            btn.setChecked(key == data.get("filter"))
        self.apply_theme()

    # ---------- 筛选 ----------
    def pick_filter(self, key):
        self._filter = key
        self._page_number = 1
        #: ⚠ 第 356 轮复查：`packs.html:154` record_filter `aria-current="true"`
        #: ——网页读屏念「当前」。壳里 filter btn 补 accessibleDescription
        #: （current 等价，这条是复查；选中态由 pick_filter 切）
        for other, btn in self.filters.items():
            btn.setAccessibleDescription("当前" if other == key else "")
        self.reload()

    def _pick_type(self, key):
        self._pack_type = key
        self._page_number = 1
        self.reload()

    def _claim_unowned(self):
        """「一键认领全部」（`:64-77` 那个 form + `panel_packs.claim_unowned()`）。

        网页那边 `batch_id` 不在 form 里 → `batch_ids=None` → **全部**未归属的
        都认领给选的那个账号（`game_accounts.claim_unowned_packs(conn, target, batch_ids=None)`）。
        `panel_packs.py:248-251` 那两句 flash 也照抄（「已将 N 次未归属开箱记录认领到 X。」/
        「没有待认领的未归属开箱记录。」）"""
        import game_accounts

        account_id = self.unowned_pick.currentData()
        if account_id is None:
            return None
        #: `:66` 那个 `onsubmit="return confirm('确定把全部 N 次未归属开箱记录认领到
        #: 所选游戏账号吗？')"`
        from PySide6.QtWidgets import QMessageBox  # noqa: PLC0415  ⚠ 文件头那批是懒的
        count = int((self._data or {}).get("unowned_count") or 0)
        who = self.unowned_pick.currentText()
        #: ⚠ 第 153 轮：`:69` `data-evo-confirm-ok="确认认领"` + `data-evo-confirm-title=
        #: 「认领未归属开箱记录」` —— 原来 `question()` 的默认按钮是「是」，标题是「一键认领全部」
        box = QMessageBox(self)
        box.setObjectName("evoClaimConfirm")
        box.setWindowTitle("认领未归属开箱记录")
        box.setText(CLAIM_CONFIRM.format(count).replace("所选游戏账号", who or "所选游戏账号"))
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Ok).setText(CLAIM_OK)
        #: ⚠ 第 155 轮（Relogys 第 14 轮复审备注②）：`Ok.setDefault(True)` 会被下一行
        #: `setDefaultButton(Cancel)` 盖掉——生效的从来是 Cancel，冗余那行删（同账户页合并框）
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return None

        def _claim():
            moved = game_accounts.claim_unowned_packs(self._conn, account_id)
            name = self.unowned_pick.currentText()
            self._flash(f"已将 {moved} 次未归属开箱记录认领到 {name}。" if moved
                        else "没有待认领的未归属开箱记录。")
            self.reload()
            return moved

        #: ⚠ 第 153 轮：`:67` 那个 form 带 `data-busy="正在认领…"`
        import qt_clips

        return qt_clips.press_busy(self.unowned_claim, CLAIM_BUSY, _claim)

    def _flash(self, text):
        """网页那两句 flash（壳里没有 flash 条，写到筛选那一行右边那个小字上）。"""
        label = getattr(self, "page_note", None)
        if label is not None:
            label.setText(str(text))
        return text

    def _toggle_unowned(self):
        self._filter = "all" if self._filter == "unowned" else "unowned"
        self._page_number = 1
        self.reload()

    def go_page(self, number):
        self._page_number = max(1, min(int(number), int(self._data.get("pages") or 1)))
        self.reload()

    def _open_link(self, key="pool"):
        """横幅那一颗「Evo Pool ↗」（网页 `banner-link` 那个 `<a target="_blank">`）。"""
        import qt_overview  # noqa: PLC0415  ⚠ 模块级那 11 条摘了（见文件尾 `_LAZY`）

        target = POOL_URL if str(key or "pool") == "pool" else POOL_URL
        qt_overview.open_browser(target)
        return target

    def open_manual(self):
        dialog = ManualDialog(self._conn, parent=self)
        dialog.saved.connect(lambda _b: self.reload())
        self._dialog = dialog
        dialog.show()
        return dialog

    # ---------- 状态 ----------
    def filter_key(self):
        return self._filter

    def pack_type(self):
        return self._pack_type

    def page_number(self):
        return self._page_number

    def total(self):
        return int((self._data.get("summary") or {}).get("total") or 0)

    def summary(self):
        return self._data.get("summary") or {}

    def apply_theme(self):
        colors = self.colors()
        self.banner.apply_theme()
        self.spark.apply_theme()
        self.overview.apply_theme()
        self.chips.apply_theme()
        self.list_title.setStyleSheet(f"color: {colors['text']};")
        self.empty.setStyleSheet(f"color: {colors['muted']};")
        self.page_note.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")
        self.unowned_text.setStyleSheet(f"color: {colors['muted']}; font-size: 12px;")

    def showEvent(self, event):
        """第一次显示才取数（defer）——照 qt_stats 那一页的做法。"""
        super().showEvent(event)
        if not self._loaded:
            self._loaded = True
            self.reload()

    def loaded(self):
        return self._loaded

    # ---------- 展开那一行 ----------
    def _row_clicked(self, row):
        """点一行：点开它、再点收起（网页是换一个网址带 open=<batch_id>）。"""
        batches = self._data.get("batches") or []
        if not 0 <= row < len(batches):
            return
        batch_id = batches[row]["batch_id"]
        self._detail_id = None if self._detail_id == batch_id else batch_id
        self.reload()

    def _show_detail(self, batches):
        """展开那一行画在表格底下（网页是 <tr class="detail-row">，壳里用一块控件跟着表格）。"""
        row = next((index for index, item in enumerate(batches) if item["batch_id"] == self._detail_id), None)
        if row is None:
            # 第一次进来时 self.detail 还没建（点开那一行才建），别在这儿 .setVisible
            if self.detail is not None:
                self.detail.setVisible(False)
            return None
        if self.detail is None:
            self.detail = PackDetail(self._conn, parent=self)
            self.detail.action.connect(self._detail_action)
            #: `:227` 那颗先问一句（`DELETE_CONFIRM`）—— 确认框弹在**页面**这一侧，
            #: 不弹在 detail 里：`qt_dead` 逐颗按的时候模态框会卡住它
            self.detail.asked_delete.connect(lambda bid, vals: self._confirm_delete(bid, vals))
            self.list_card.layout().insertWidget(self.list_card.layout().count() - 2, self.detail)
        self.detail.set_batch(batches[row], self._data.get("accounts"), self._data.get("claim_default"))
        self.detail.setVisible(True)
        self.apply_theme()
        return row

    def _confirm_delete(self, batch_id, values=None):
        """「删除这次」那颗（`:226-230` 那个 form + `onsubmit confirm`）。

        `values` 是那颗按钮顺手带的数量/箱型/传家宝（确认完不回填，只是网页那边
        `form="f-…"` 提交的同一份）。答「否」就当没按过。"""
        from PySide6.QtWidgets import QMessageBox  # noqa: PLC0415  ⚠ 文件头那批是懒的
        if QMessageBox.question(self, "删除这次开箱记录？", DELETE_CONFIRM,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return None
        #: ⚠ 第 153 轮：`:227` 那个 form 带 `data-busy="正在删除…"` —— busy 包在删 + 重画那一截
        import qt_clips

        button = getattr(self.detail, "delete", None)
        return qt_clips.press_busy(button, DELETE_BUSY, lambda: self._detail_action("delete", batch_id, values))

    def _detail_action(self, which, batch_id, values):
        """展开那一行上那三个按钮。"""
        if which == "delete":
            _ok, _why, _warn = delete_one(self._conn, batch_id)
            self._detail_id = None
        elif which == "claim":
            #: ⚠ 第 147 轮（PR #297 评审）：网页 `:243-247` 单条认领带 `batch_ids=[batch_id]`
            #: ——只认领这一条；原来不带给 `claim_unowned_packs`，全部未归属的一起端
            game_accounts.claim_unowned_packs(self._conn, values.get("account_id"),
                                              batch_ids=[int(batch_id)])
        else:
            confirm_one(self._conn, batch_id, values.get("quantity"), values.get("pack_type"),
                        values.get("heirloom"))
        self.reload()

    # ---------- 核对对话框 ----------
    def open_review(self):
        """「查看待核对 →」那颗：拉队列、开对话框。"""
        shape = accounts_shape(self._conn) if self._conn is not None else {"accounts": [], "all": True}
        acct_id = None if shape.get("all") else shape.get("account_id")
        queue = collect_pending(self._conn, account_id=acct_id, accounts=shape.get("accounts"))
        current = shape.get("current") or ((shape.get("accounts") or [None])[0])
        dialog = ReviewDialog(self._conn, accounts=shape.get("accounts"),
                              default_claim=current.get("id") if isinstance(current, dict) else None, parent=self)
        dialog.load(queue["items"])
        dialog.apply_theme()
        self._review = dialog
        dialog.show()
        return dialog

    def review(self):
        return self._review

    def table_rows(self):
        return self.table.rowCount()

    def summary_text(self):
        summary = self.summary()
        return (f"累计 {summary.get('total') or 0} · 待核对 {summary.get('pending_count') or 0} · "
                f"火花 {summary.get('spark_count') or 0}/{summary.get('spark_target') or 500}")
