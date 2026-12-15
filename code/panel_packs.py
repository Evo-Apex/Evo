"""开箱页的流水、火花进度、手动补记和截图凭证。"""

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, url_for

import account_store
import pack_storage
import panel_common
import paths
import storage

bp = Blueprint("packs", __name__)
PER_PAGE = 20
BULK_LIMIT = 200
RECEIPT_WARNING = "记录已删除，截图暂时无法删除。"
SHOT_FIELDS = {"qty": "qty_shot", "reward": "reward_shot"}

# 由 panel_app 接上现有的请求级数据库和侧边栏账号视图。
db = account_view = None


def _account_keys(view):
    account = view["current"]
    if account is None:
        return None
    return {row[0] for row in db().execute("SELECT name_key FROM player_names WHERE account_id = ?", (account["id"],))}


def _pity_account(view):
    if view["all"]:
        return None
    return view["current"] or next(iter(view["accounts"]), None)


def _db_name():
    return account_store.active_db(current_app.config["DB"]).name


def _first_account_key(accounts):
    return str(min(account["id"] for account in accounts))


def _pity_base(view):
    """返回 (账号编号, 初始包数)，没填过时初始包数是 None。首次有可识别的账号时，把未归属的初始包数交给最早登记的账号。"""
    account = _pity_account(view)
    bases = pack_storage.pity_bases(_db_name())
    if account is None:
        return "default", bases.get("default")
    if "default" in bases:
        first = _first_account_key(view["accounts"])

        def claim(values):
            if "default" in values:
                values.setdefault(first, values.pop("default"))
            return values

        bases = pack_storage.update_pity_bases(_db_name(), claim)
    key = str(account["id"])
    return key, bases.get(key)


def retire_pity_base(db_name, account_id, accounts, *, into=None):
    """账号删除或整体合并后，清掉旧编号，为新账号释放这个编号。"""
    key = str(account_id)

    def retire(bases):
        default = bases.pop("default", None) if key == _first_account_key(accounts) else None
        base = bases.pop(key, default)
        if into is not None and base is not None:
            bases.setdefault(str(into), base)
        return bases

    pack_storage.update_pity_bases(db_name, retire)


def _shot_path(value):
    """截图路径可能来自备份，只允许读取或删除开箱目录里的 WebP 文件。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        candidate = Path(os.path.abspath(paths.data_absolute(value)))
        if candidate.suffix.lower() != ".webp" or pack_storage.packs_dir() not in candidate.parents:
            return None
        path = candidate.resolve(strict=True)
        root = paths.DATA_DIR.resolve() / "packs"
        if path.suffix.lower() == ".webp" and root in path.parents and path.is_file():
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


@bp.get("/packs")
def page():
    conn = db()
    view = account_view()
    keys = _account_keys(view)
    pity_key, base = _pity_base(view) if not view["all"] else (None, None)
    pack_type = pack_storage.normalize_pack_type(request.args["type"]) if request.args.get("type") else None
    only_heirloom = request.args.get("heirloom") == "1"
    only_pending = not only_heirloom and request.args.get("pending") == "1"
    record_filter = "heirloom" if only_heirloom else "pending" if only_pending else "all"
    filters = {"pack_type": pack_type, "only_pending": only_pending, "only_heirloom": only_heirloom, "name_keys": keys}
    page_number = max(1, request.args.get("page", 1, type=int))
    # SQLite 的 OFFSET 是有符号 64 位整数。超大页码先当作最后一页处理。
    offset = min((page_number - 1) * PER_PAGE, 2 ** 63 - 1)
    batches, total = pack_storage.list_pack_batches(conn, **filters, limit=PER_PAGE, offset=offset)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    if page_number > pages:
        page_number = pages
        batches, _ = pack_storage.list_pack_batches(conn, **filters, limit=PER_PAGE, offset=(pages - 1) * PER_PAGE)

    detail_id = request.args.get("open", type=int)
    detail = next((row for row in batches if row["batch_id"] == detail_id), None)
    shots = {kind for kind, field in SHOT_FIELDS.items() if detail and _shot_path(detail[field])}
    summary = pack_storage.pack_summary(conn, name_keys=keys, pity_base=base or 0)
    return render_template("packs.html", summary=summary, batches=batches, total=total,
                           page=page_number, pages=pages, pack_type=pack_type, record_filter=record_filter,
                           detail_id=detail_id, type_options=pack_storage.pack_type_options(conn), shots=shots,
                           all_accounts=view["all"], pity_base=base, pity_key=pity_key,
                           unknown_type=pack_storage.UNKNOWN_PACK_TYPE, bulk_limit=BULK_LIMIT,
                           is_demo=account_store.is_demo_db(account_store.active_db(current_app.config["DB"])))


@bp.get("/packs/pending")
def pending():
    if not secrets.compare_digest(
        request.headers.get("X-Evo-Token", "").encode(), current_app.config["TOKEN"].encode()
    ):
        abort(403)
    conn = db()
    keys = _account_keys(account_view())
    offset = min(max(0, request.args.get("offset", 0, type=int)), 2 ** 63 - 1)
    rows, total = pack_storage.list_pack_batches(
        conn, only_pending=True, limit=100, offset=offset, name_keys=keys
    )
    response = jsonify({
        "pending_count": total,
        "offset": offset,
        "has_more": offset + len(rows) < total,
        "items": [{
            "batch_id": row["batch_id"],
            "recorded_at": row["recorded_at"][:16],
            "player_name": row["player_name"] or "",
            "quantity": row["quantity"],
            "pack_type": row["pack_type"],
            "reason": row["reason"] or "",
            "heirloom": bool(row["heirloom"]),
            "qty_shot_url": url_for("packs.shot", batch_id=row["batch_id"], kind="qty")
            if _shot_path(row["qty_shot"]) else None,
            "reward_shot_url": url_for("packs.shot", batch_id=row["batch_id"], kind="reward")
            if _shot_path(row["reward_shot"]) else None,
        } for row in rows],
    })
    response.headers["Cache-Control"] = "no-store"
    return response


def _back():
    target = request.form.get("next", "")
    fallback = url_for("packs.page")
    try:
        parts = urlsplit(target)
    except ValueError:
        return redirect(fallback)
    if parts.scheme or parts.netloc or parts.path != fallback or not target.startswith(fallback):
        return redirect(fallback)
    return redirect(parts.geturl())


def _form_values(*, is_fetch=False):
    quantity = request.form.get("quantity", type=int)
    if quantity is None or not 1 <= quantity <= 9999:
        error = "开箱数量要填 1 到 9999 之间的整数。"
        if not is_fetch:
            flash(error, "error")
        return None, error
    pack_type = request.form.get("custom_type", "").strip() or request.form.get("pack_type", "").strip()
    if not pack_type:
        error = "请选择箱型，或填写活动箱名称。"
        if not is_fetch:
            flash(error, "error")
        return None, error
    if is_fetch and pack_type == pack_storage.UNKNOWN_PACK_TYPE:
        return None, "请选择已识别的箱型，或填写活动箱名称。"
    return (quantity, pack_type), None


@bp.post("/packs/manual")
def manual():
    values, _ = _form_values()
    if values:
        account = _pity_account(account_view())
        pack_storage.insert_pack_batch(db(), *values, source="manual", app_version=storage.APP_VERSION,
                                       player_name=account["name"] if account else None,
                                       heirloom=request.form.get("heirloom") == "1")
        flash(f"已补记 {values[0]} 包。", "ok")
    return _back()


@bp.post("/packs/pity-base")
def save_pity_base():
    # 和其他面板表单一样，panel_app 的 before_request 校验 POST token。
    raw = request.form.get("pity_base", "").strip()
    value = request.form.get("pity_base", type=int)
    if not raw.isascii() or not raw.isdecimal() or not pack_storage.valid_pity_base(value):
        flash("初始包数要填 0 到 499 之间的整数。", "error")
        return _back()
    view = account_view()
    if view["all"]:
        flash("请先在侧边栏选择一个账号。", "error")
        return _back()
    if pack_storage.pack_summary(db(), name_keys=_account_keys(view))["heirloom_count"]:
        flash("保底进度已从最近一次出传家宝重新累计。", "error")
        return _back()
    key, _ = _pity_base(view)
    pack_storage.update_pity_bases(_db_name(), lambda bases: {**bases, key: value})
    flash("已保存初始包数。", "ok")
    return _back()


def _review_error(row, *, editing=False):
    """弹窗只能操作待核对记录。调用方持有写锁，校验和写入之间不能插入其他更新。"""
    if row is None:
        return jsonify(ok=False, error="当前账号下找不到这次开箱记录。"), 404
    if row["status"] != "pending":
        return jsonify(ok=False, stale=True, error="该记录已核对或已更新，正在刷新待核对列表。"), 409
    if editing:
        expected = request.form.get("expected_heirloom")
        if expected not in ("0", "1"):
            return jsonify(ok=False, error="缺少有效的原始传家宝状态，请重新核对。"), 400
        if bool(row["heirloom"]) != (expected == "1"):
            return jsonify(ok=False, stale=True, error="后台已更新这条记录的传家宝状态，请重新核对。"), 409
    return None


@bp.post("/packs/<int:batch_id>/edit")
def edit(batch_id):
    is_fetch = panel_common.autosave()
    conn = db()
    keys = _account_keys(account_view())
    with pack_storage.pack_transaction(conn):
        if is_fetch:
            row = pack_storage.get_pack_batch(conn, batch_id, name_keys=keys)
            conflict = _review_error(row, editing=True)
            if conflict:
                return conflict
        values, error = _form_values(is_fetch=is_fetch)
        if error:
            return (jsonify(ok=False, error=error), 400) if is_fetch else _back()
        saved = pack_storage.update_pack_batch(conn, batch_id, *values, heirloom=request.form.get("heirloom") == "1",
                                               name_keys=keys)
    if is_fetch:
        return jsonify(ok=True, message="已保存开箱记录。")
    if saved:
        flash("已保存开箱记录。", "ok")
    else:
        flash("当前账号下找不到这次开箱记录。", "error")
    return _back()


@bp.post("/packs/<int:batch_id>/delete")
def delete(batch_id):
    is_fetch = panel_common.autosave()
    conn = db()
    keys = _account_keys(account_view())
    with pack_storage.pack_transaction(conn):
        row = pack_storage.get_pack_batch(conn, batch_id, name_keys=keys)
        if is_fetch:
            conflict = _review_error(row)
            if conflict:
                return conflict
        elif row is None:
            flash("当前账号下找不到这次开箱记录。", "error")
            return _back()
        orphaned = pack_storage.delete_pack_batch(conn, batch_id, name_keys=keys)
    failed = discard_receipts(conn, orphaned, flash_errors=not is_fetch)
    if is_fetch:
        result = {"ok": True, "message": "已删除开箱记录。"}
        if failed:
            result["warning"] = RECEIPT_WARNING
        return jsonify(result)
    flash("已删除开箱记录。", "ok")
    return _back()


@bp.post("/packs/pending/bulk-confirm")
def bulk_confirm():
    is_fetch = panel_common.autosave()
    pack_type = request.form.get("custom_type", "").strip() or request.form.get("pack_type", "").strip()
    if not pack_type or pack_type in ("__unset__", pack_storage.UNKNOWN_PACK_TYPE):
        error = "请选择已识别的箱型，或填写活动箱名称。"
        if is_fetch:
            return jsonify({"ok": False, "error": error}), 400
        flash(error, "error")
        return _back()

    raw_ids = request.form.getlist("batch_id")
    if csv_ids := request.form.get("batch_ids"):
        raw_ids.extend(csv_ids.split(",", BULK_LIMIT))
    if len(raw_ids) > BULK_LIMIT:
        return jsonify(ok=False, error=f"一次最多确认 {BULK_LIMIT} 条开箱记录。"), 400
    seen = set()
    batch_ids = []
    for raw in raw_ids:
        try:
            batch_id = int(raw)
        except (TypeError, ValueError):
            continue
        if batch_id > 0 and batch_id not in seen:
            seen.add(batch_id)
            batch_ids.append(batch_id)
    if not batch_ids:
        error = "请选择要确认的开箱记录。"
        if is_fetch:
            return jsonify({"ok": False, "error": error}), 400
        flash(error, "error")
        return _back()

    conn = db()
    keys = _account_keys(account_view())
    confirmed_ids = []
    skipped = 0
    with pack_storage.pack_transaction(conn):
        for batch_id in batch_ids:
            row = pack_storage.get_pack_batch(conn, batch_id, name_keys=keys)
            if row is None or row["status"] != "pending" or row["quantity"] is None or row["quantity"] < 1:
                skipped += 1
                continue
            pack_storage.update_pack_batch(
                conn, batch_id, row["quantity"], pack_type, heirloom=None, name_keys=keys
            )
            confirmed_ids.append(batch_id)
    confirmed = len(confirmed_ids)
    if not confirmed:
        error = "没有可批量确认的有数量记录。"
        if is_fetch:
            return jsonify(ok=False, error=error, confirmed=0, skipped=skipped), 400
        flash(error, "error")
        return _back()

    message = f"已确认 {confirmed} 次开箱记录。"
    if is_fetch:
        return jsonify({"ok": True, "confirmed": confirmed, "confirmed_ids": confirmed_ids,
                        "skipped": skipped, "message": message})
    flash(message, "ok")
    return _back()


def discard_receipts(conn, receipts, *, flash_errors=True):
    if not receipts:
        return 0
    failed = 0
    # 重新拿写锁核对引用，避免采集刚好写入同一张截图，也兼容备份里的绝对路径。
    with pack_storage.pack_transaction(conn):
        candidates = {_shot_path(value) for value in receipts} - {None}
        if not candidates:
            return 0
        paths_in_use = conn.execute("""
            SELECT qty_shot FROM pack_batches WHERE qty_shot IS NOT NULL
            UNION SELECT reward_shot FROM pack_batches WHERE reward_shot IS NOT NULL
        """)
        candidates.difference_update(_shot_path(row[0]) for row in paths_in_use)
        for path in candidates:
            try:
                path.unlink(missing_ok=True)
            except OSError as err:
                current_app.logger.warning("删除开箱截图失败：%s", err)
                failed += 1
    if failed and flash_errors:
        flash(RECEIPT_WARNING, "error")
    return failed


@bp.get("/packs/shot/<int:batch_id>/<kind>")
def shot(batch_id, kind):
    if kind not in SHOT_FIELDS:
        abort(404)
    row = pack_storage.get_pack_batch(db(), batch_id, name_keys=_account_keys(account_view()))
    path = _shot_path(row[SHOT_FIELDS[kind]]) if row is not None else None
    if path is None:
        abort(404)
    return send_file(path, mimetype="image/webp")
