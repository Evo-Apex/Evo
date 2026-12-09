"""开箱页的流水、火花进度、手动补记和截图凭证。"""

from pathlib import Path
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for

import pack_storage
import paths
import storage

bp = Blueprint("packs", __name__)
PER_PAGE = 20
SHOT_FIELDS = {"qty": "qty_shot", "reward": "reward_shot"}


def _db():
    if "db" not in g:
        g.db = storage.connect(current_app.config["DB"])  # panel_app 在请求结束时关掉
    return g.db


def _shot_path(value):
    """截图路径可能来自备份，只允许读取或删除开箱目录里的 WebP 文件。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        path = paths.data_absolute(value).resolve(strict=True)
        # 和战绩截图一样，兼容源码指定的截图目录与安装版数据目录。不能跟随 packs 本身的链接跳出根目录。
        roots = (paths.CAPTURES_DIR, paths.DATA_DIR / "captures")
        if (path.suffix.lower() == ".webp" and paths.in_captures(path)
                and any(root.resolve() / "packs" in path.parents for root in roots)
                and path.is_file()):
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


@bp.get("/packs")
def page():
    conn = _db()
    pack_type = pack_storage.normalize_pack_type(request.args["type"]) if request.args.get("type") else None
    only_heirloom = request.args.get("heirloom") == "1"
    only_pending = not only_heirloom and request.args.get("pending") == "1"
    record_filter = "heirloom" if only_heirloom else "pending" if only_pending else "all"
    filters = {"pack_type": pack_type, "only_pending": only_pending, "only_heirloom": only_heirloom}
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
    return render_template("packs.html", summary=pack_storage.pack_summary(conn), batches=batches, total=total,
                           page=page_number, pages=pages, pack_type=pack_type, record_filter=record_filter,
                           detail_id=detail_id, type_options=pack_storage.pack_type_options(conn), shots=shots,
                           unknown_type=pack_storage.UNKNOWN_PACK_TYPE,
                           is_demo=Path(current_app.config["DB"]).name != storage.DB_PATH.name)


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


def _form_values():
    quantity = request.form.get("quantity", type=int)
    if quantity is None or not 1 <= quantity <= 9999:
        flash("开箱数量要填 1 到 9999 之间的整数。", "error")
        return None
    pack_type = request.form.get("custom_type", "").strip() or request.form.get("pack_type", "").strip()
    if not pack_type:
        flash("请选择箱型，或填写活动箱名称。", "error")
        return None
    return quantity, pack_type


@bp.post("/packs/manual")
def manual():
    values = _form_values()
    if values:
        pack_storage.insert_pack_batch(_db(), *values, source="manual", app_version=storage.APP_VERSION,
                                       heirloom=request.form.get("heirloom") == "1")
        flash(f"已补记 {values[0]} 包。", "ok")
    return _back()


@bp.post("/packs/<int:batch_id>/edit")
def edit(batch_id):
    values = _form_values()
    if values:
        if pack_storage.update_pack_batch(_db(), batch_id, *values, heirloom=request.form.get("heirloom") == "1"):
            flash("已保存开箱记录。", "ok")
        else:
            flash("这批开箱记录已经删除。", "error")
    return _back()


@bp.post("/packs/<int:batch_id>/delete")
def delete(batch_id):
    conn = _db()
    orphaned = pack_storage.delete_pack_batch(conn, batch_id)
    if orphaned:
        # 删除记录已提交。拿到写锁后再核对一次，以免采集刚好写入了同一张截图。
        with pack_storage.pack_transaction(conn):
            for value in orphaned:
                path = _shot_path(value)
                if path is not None and not pack_storage.pack_shot_in_use(conn, value):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as err:
                        current_app.logger.warning("删除开箱截图失败：%s", err)
                        flash("记录已删除，截图暂时无法删除。", "error")
    flash("已删除开箱记录。", "ok")
    return _back()


@bp.get("/packs/shot/<int:batch_id>/<kind>")
def shot(batch_id, kind):
    if kind not in SHOT_FIELDS:
        abort(404)
    row = pack_storage.get_pack_batch(_db(), batch_id)
    path = _shot_path(row[SHOT_FIELDS[kind]]) if row is not None else None
    if path is None:
        abort(404)
    return send_file(path, mimetype="image/webp")
