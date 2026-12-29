"""多账号（游戏里的玩家名）的路由：新玩家名弹窗"是不是同一个人"的回答、右上角切换账号，
账户页"游戏账号"一块的改名、合并拆开、删除。2026-12-10 从 panel_app.py 拆出来（地址不变）。
现在看的是哪个账号、展示名存在哪见 panel_common.account_view；账户页本身在 panel_account.py。
"""

from datetime import datetime
from urllib.parse import parse_qsl, urlencode

from flask import Blueprint, abort, flash, redirect, request, session, url_for

import game_accounts
import panel_packs
import panel_recordings
import recording_accounts
import screenshots
import storage
from panel_common import (ACCOUNT_DISPLAY_NAME_MAX, BACK_PAGES, back_to_page, db, db_path, display_accounts,
                          set_account_display_name, setting_saved)

bp = Blueprint("game_accounts", __name__)


def _reassign_recordings(source_id, target_id):
    """账号合并后同步把已归属/手动认领到旧账号的本库录像 sidecar 改挂到目标账号。"""
    target = next((a for a in storage.accounts(db()) if a["id"] == target_id), None)
    if target is not None:
        cur_db = db_path()
        recording_accounts.reassign_account(
            panel_recordings.folder(), source_id, target,
            db_name=cur_db.name, isolated=recording_accounts.is_isolated_db(cur_db),
        )


@bp.post("/accounts/answer")
def answer_name():
    """回答弹窗是不是同一个人 兼容按 source_id 匹配 0 局待确认平台账号"""
    name, choice = request.form.get("name", ""), request.form.get("account", "")
    source_id = request.form.get("source_id", type=int)
    everyone = display_accounts(storage.accounts(db()))
    new = next((a for a in everyone if not a["confirmed"] and source_id is not None and a["id"] == source_id), None)
    if new is None and name:
        new = next((a for a in everyone if not a["confirmed"] and
                    any(storage.name_key(n) == storage.name_key(name) for n in a["names"])), None)
    if new is None:  # 已经回答过了
        return back_to_page()
    label = name or new["display_name"]
    if choice == "new":
        storage.answer_account(db(), new["id"])
        panel_recordings.stop_duo_alignment(reason="account_changed")
        flash(f"已记为另一个账号：{label}（{new['games']} 局）", "ok")
        return back_to_page()
    target = next((a for a in everyone if a["confirmed"] and str(a["id"]) == choice), None)
    if target is None:
        flash("没有保存：请选一项", "error")
        return back_to_page()
    storage.answer_account(db(), new["id"], target["id"])
    _reassign_recordings(new["id"], target["id"])
    set_account_display_name(new["id"], None)
    panel_packs.retire_pity_base(db_path().name, new["id"], everyone, into=target["id"])
    panel_recordings.stop_duo_alignment(reason="account_changed")
    flash(f"已合并：{label} 和 {target['display_name']} 是同一个账号，共 {new['games'] + target['games']} 局", "ok")
    return back_to_page()


@bp.post("/account")
def select_account():
    """右上角切换账号：account = 账号编号或 "all"（全部账号）。记在这个窗口的会话里，关掉窗口后下次打开看最近玩过的账号。
    回到原来的页面，去掉页码、展开的那一局和按账号查的传奇、地图筛选。"""
    choice = request.form.get("account", "")
    session["account"] = "all" if choice == "all" else (int(choice) if choice.isdigit() else None)
    panel_recordings.stop_duo_alignment(reason="account_changed")
    base, _, query = request.form.get("next", "").partition("?")
    if base not in [url_for(endpoint) for endpoint in BACK_PAGES] + [url_for("account.page")]:
        base = url_for("overview")
    args = {k: v for k, v in parse_qsl(query) if k not in ("page", "open", "detail", "legend", "map", "stats")}
    return redirect(base + ("?" + urlencode(args) if args else ""))


@bp.post("/accounts/move")
def move_name():
    """账户页把名字或待确认账号改到别的账号下 支持按 source_id 处理 0 局平台账号"""
    name, choice = request.form.get("name", ""), request.form.get("account", "")
    source_id = request.form.get("source_id", type=int)
    everyone = display_accounts(storage.accounts(db()))
    owner = next((a for a in everyone if source_id is not None and a["id"] == source_id), None)
    if owner is None and name:
        owner = next((a for a in everyone if any(storage.name_key(n) == storage.name_key(name) for n in a["names"])), None)
    if owner is None:
        abort(400)
    whole = not owner["confirmed"]
    label = "、".join(owner["names"]) if (whole and owner["names"]) else (name or owner["display_name"])
    if choice == "new":
        if len(owner["names"]) == 1 and owner["confirmed"]:
            flash(f"{label} 本来就是单独一个账号，没有改动", "ok")
        elif whole:
            storage.answer_account(db(), owner["id"])
            panel_recordings.stop_duo_alignment(reason="account_changed")
            flash(f"已把 {label} 记为单独一个账号", "ok")
        else:
            storage.answer_name(db(), name, source_id=owner["id"])
            panel_recordings.stop_duo_alignment(reason="account_changed")
            flash(f"已把 {name} 拆成单独一个账号", "ok")
        return redirect(url_for("account.page"))
    target = next((a for a in everyone if a["confirmed"] and str(a["id"]) == choice), None)  # 只能并到已确认的账号
    if target is None:
        flash("没有保存：要并到的账号不存在", "error")
    elif target["id"] == owner["id"]:
        flash(f"{label} 本来就在这个账号下，没有改动", "ok")
    else:
        if whole:
            storage.answer_account(db(), owner["id"], target["id"])
        else:
            storage.answer_name(db(), name, target["id"], source_id=owner["id"])
        if not any(a["id"] == owner["id"] for a in storage.accounts(db())):
            _reassign_recordings(owner["id"], target["id"])
            set_account_display_name(owner["id"], None)
            panel_packs.retire_pity_base(db_path().name, owner["id"], everyone, into=target["id"])
        panel_recordings.stop_duo_alignment(reason="account_changed")
        flash(f"已把 {label} 并到 {target['display_name']} 的账号下", "ok")
    return redirect(url_for("account.page"))


@bp.post("/accounts/display-name")
def rename_account():
    """只改账号在 Evo 里的展示名。识别名、账号归属和每局保存的 player_name 都不改。
    只有已确认的账号能改：待确认的账号回答以后可能并进别的账号、编号空出来，展示名会留给以后的新账号。"""
    target = next((a for a in storage.accounts(db())
                   if a["confirmed"] and str(a["id"]) == request.form.get("account", "")), None)
    if target is None:
        return setting_saved("没有保存：账号不存在", error=True, page="account.page")
    name = " ".join(request.form.get("display_name", "").split())
    if len(name) > ACCOUNT_DISPLAY_NAME_MAX:
        return setting_saved(f"没有保存：展示名最多 {ACCOUNT_DISPLAY_NAME_MAX} 个字符", error=True, page="account.page")
    # 改了就存：页面重新打开（账号标题、侧边栏切换账号的下拉框都换成新的名字）
    if not name or name == target["name"]:
        set_account_display_name(target["id"], None)
        return setting_saved(f"已恢复使用识别名 {target['name']}", reload=True, page="account.page")
    set_account_display_name(target["id"], name)
    return setting_saved(f"账号展示名已改为 {name}；识别和战绩匹配仍使用游戏里的名字", reload=True, page="account.page")


@bp.post("/accounts/delete")
def delete_account():
    """账户页"游戏账号"的"删除一个游戏账号"（2026-11-05 用户要的，比如不想要的小号）：account = 账号编号。
    删这个账号的所有记录（见 storage.delete_account），删前先把数据库备份一份（同"清空所有战绩"），
    这些局的截图也删（同战绩页删一局，用户决定）。只有 2 个以上账号时才有这一行（只有一个时用"清空所有战绩"）。"""
    everyone = display_accounts(storage.accounts(db()))
    target = next((a for a in everyone if str(a["id"]) == request.form.get("account", "")), None)
    if target is None or len(everyone) < 2:
        flash("没有删除：请选一个账号", "error")
        return redirect(url_for("account.page"))
    backup = db_path().with_name(f"{db_path().name}.bak-account-{datetime.now():%Y%m%d-%H%M%S}")
    storage.backup_db(db(), backup)
    receipts = []
    trashed = []
    rows, counts = storage.delete_account(db(), target["id"], pack_receipts=receipts, deleted_rows=trashed)
    set_account_display_name(target["id"], None)
    panel_packs.retire_pity_base(db_path().name, target["id"], everyone)
    panel_packs.discard_receipts(db(), receipts)
    shots = sum(screenshots.discard(db(), row, removing=True) for row in rows)
    shots += sum(
        screenshots.discard(db(), {"match_id": -1, "evidence_path": row["evidence_path"]}, removing=True)
        for row in trashed
    )  # 局已经删了：别的局还在用的截图照样不删
    if session.get("account") == target["id"]:  # 正在看的就是它：换回默认（最近玩过的账号）
        session.pop("account")
    panel_recordings.stop_duo_alignment(reason="account_changed")
    also = "".join(f"、{n} {what}" for n, what in (
        (counts["lobby"], "次大厅段位"), (counts["seasons"], "条历史赛季数据"), (counts["packs"], "次开箱记录")
    ) if n)
    flash(f"已删除账号 {target['display_name']} 的 {counts['matches']} 局战绩{also}" + ("和这些局的截图" if shots else "")
          + f"。删除前的数据备份在 {backup}", "ok")
    return redirect(url_for("account.page"))


@bp.post("/accounts/merge")
def merge_accounts():
    """把两个游戏账号档案合并为一个 支持 Steam 与 EA 跨端手动合二为一"""
    everyone = display_accounts(storage.accounts(db()))
    src_raw, dst_raw = request.form.get("source", ""), request.form.get("target", "")
    source = next((a for a in everyone if str(a["id"]) == src_raw), None)
    target = next((a for a in everyone if a["confirmed"] and str(a["id"]) == dst_raw), None)
    if source is None or target is None or source["id"] == target["id"]:
        flash("没有合并：请选择两个不同的游戏账号", "error")
        return redirect(url_for("account.page"))
    backup = db_path().with_name(f"{db_path().name}.bak-merge-account-{datetime.now():%Y%m%d-%H%M%S}")
    storage.backup_db(db(), backup)
    if not game_accounts.merge_accounts(db(), source["id"], target["id"]):
        flash("没有合并：账号状态已变化，请刷新重试", "error")
        return redirect(url_for("account.page"))
    _reassign_recordings(source["id"], target["id"])
    set_account_display_name(source["id"], None)
    panel_packs.retire_pity_base(db_path().name, source["id"], everyone, into=target["id"])
    if session.get("account") == source["id"]:
        session["account"] = target["id"]
    panel_recordings.stop_duo_alignment(reason="account_changed")
    flash(f"已将账号 {source['display_name']} 合并到 {target['display_name']}（合并前已自动备份）", "ok")
    return redirect(url_for("account.page"))


@bp.post("/accounts/later")
def later_names():
    """弹窗的"稍后再问"（或按 Esc）：这个窗口开着期间不再弹，关掉窗口、下次打开时再问
    （记在会话 cookie 里，关窗口时就没了）。在回答之前，新名字的局单独算一个账号。"""
    session["names_later"] = True
    return back_to_page()
