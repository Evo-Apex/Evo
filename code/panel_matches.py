"""战绩页（/matches；2026-12-11 从 panel_app.py 拆出来，代码没改）：对局列表、筛选和翻页、校准行、
修正和删除一局、识别截图。
"""

import json
import math
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode

from flask import abort, flash, g, redirect, render_template, request, send_file, url_for

import calibration
import modes
import panel_recordings
import screenshots
import seasons
import storage
from panel_common import Routes, account_view, db, display_player_name, match_visible, signed, time_text
from panel_ranges import DEFAULT_RANGE, MODES, MODE_TITLES, UNKNOWN_MAP_FILTER, choose_mode, range_season, range_titles, ranges_now
from panel_rows import EDITABLE, mate_view, view
from panel_share import share_options
from paths import CONFIG_DIR, data_absolute, in_captures
from post_match import QUIT_EARLY_NOTE, SOURCE_ROTATION

routes = Routes()  # panel_app 里 routes.register(app)


PER_PAGE = 20


try:
    MATCH_MAPS = tuple(json.loads((CONFIG_DIR / "match_start.json").read_text(encoding="utf-8"))["maps"])
except (OSError, ValueError, KeyError):
    MATCH_MAPS = ()


def load_legend_groups():
    """修改表单的传奇下拉框：按职业分组（顺序同 config/legends.json），选项是中文名，和对局中认出来存的一样（legends.py）。
    职业不在 classes 里的传奇放进最后的"其他"组；某一个传奇写坏了（没有中文名）只跳过它；
    整个配置读不出来时返回空，下拉框只剩"未识别"和原来的值。"""
    try:
        cfg = json.loads((CONFIG_DIR / "legends.json").read_text(encoding="utf-8"))
        classes = cfg.get("classes") or {}
        groups = {label: [] for label in classes.values()}
        seen = set()
        for info in cfg["legends"].values():
            name = info.get("zh") if isinstance(info, dict) else None
            if not isinstance(name, str) or not name.strip() or name.strip() in seen:
                continue
            seen.add(name.strip())
            groups.setdefault(classes.get(info.get("class"), "其他"), []).append(name.strip())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ()
    return tuple((label, tuple(names)) for label, names in groups.items() if names)


LEGEND_GROUPS = load_legend_groups()
LEGEND_NAMES = frozenset(name for _, names in LEGEND_GROUPS for name in names)


@routes.template_global()
def url_with(**changes):
    """在当前网址的筛选条件基础上，改动其中几项（值为 None 表示去掉这一项）。
    改了展开哪一局（open）时，"详情与修改"（detail）也收起，除非同时指定了 detail。
    网址里没写赛季或页码、是推断出来的（点开上赛季或后面页的一局、只看待确认，见 match_range / match_page）：
    写上，翻页、展开收起或换筛选时不跳回本赛季或第一页。"""
    args = request.args.to_dict()
    if "range" not in args and g.get("match_range") not in (None, DEFAULT_RANGE):
        args["range"] = g.match_range
    if "page" not in args and g.get("match_page", 1) > 1:
        args["page"] = g.match_page
    if "open" in changes and "detail" not in changes:
        args.pop("detail", None)
    for key, value in changes.items():
        if value is None:
            args.pop(key, None)
        else:
            args[key] = value
    return url_for("matches") + ("?" + urlencode(args) if args else "")


# ---------- 战绩页的校准行（2026-11-11 用户决定，见 calibration.py 开头） ----------

def calibration_rows(names=None, between=None, account_id=None):
    """战绩页要显示的校准行 最新的在前 按账号和时间筛选"""
    found = calibration.cached_adjustments(db())
    if account_id is not None:
        found = [c for c in found if c.get("account_id") == account_id]
    elif names is not None:
        keys = {storage.name_key(n) for n in names}
        found = [c for c in found if c["player_name"] and storage.name_key(c["player_name"]) in keys]
    if between is not None:
        found = [c for c in found if c["read_at"] >= between[0] and (between[1] is None or c["read_at"] < between[1])]
    return [calibration_view(c) for c in reversed(found)]


def calibration_view(c):
    """校准行只写"校准分数"和差值（2026-11-11 用户要简约：不写前后两次大厅的段位和中间几局的合计）。"""
    return {"kind": "calibration", "id": None, "read_at": c["read_at"], "time": time_text(c["read_at"]),
            "rp": signed(c["delta"]), "rp_class": "good" if c["delta"] >= 0 else "bad"}


def merge_calibration(rows, raw, cals, above, last_page):
    """把校准行插进战绩页的这一页（rows：这一页各局的显示内容，raw：对应的数据库行，都是最新的在前；cals：最新的在前）。
    校准行放在那次回大厅之前结束的第一局上面。比上一页最后一局（above）还晚的在上一页；
    比这一页所有局都早的在后面的页上，最后一页时放在最后。"""
    cals = [c for c in cals if above is None or c["read_at"] < above]
    out, i = [], 0
    for shown, r in zip(rows, raw):
        while i < len(cals) and cals[i]["read_at"] >= (r["ended_at"] or ""):
            out.append(cals[i])
            i += 1
        out.append(shown)
    return out + (cals[i:] if last_page else [])


def _deleted_hint(deleted_at):
    """已删除战绩的剩余保留时间提示（保留 3 天，到期自动彻底删除）。"""
    label = time_text(deleted_at)
    try:
        dt = datetime.strptime(deleted_at, "%Y-%m-%d %H:%M:%S")
        left = (dt + timedelta(days=storage.DELETED_MATCH_RETENTION_DAYS)) - datetime.now()
        secs = int(left.total_seconds())
        if secs <= 0:
            rem = "即将自动删除"
        elif secs < 3600:
            rem = f"约 {max(1, secs // 60)} 分钟后自动彻底删除"
        else:
            hours = secs // 3600
            days, rem_hours = divmod(hours, 24)
            rem = f"约 {days} 天 {rem_hours} 小时后自动彻底删除" if days else f"约 {rem_hours} 小时后自动彻底删除"
    except (TypeError, ValueError):
        rem = f"保留 {storage.DELETED_MATCH_RETENTION_DAYS} 天后自动彻底删除"
    return f"删除于 {label} · {rem}"


@routes.route("/matches")
def matches():
    screenshots.purge_expired_deleted_matches(db())
    show_deleted = request.args.get("deleted") == "1"
    mode = None if show_deleted else choose_mode(request.args)  # 已删除视图不按模式互斥
    only_review = False if show_deleted else request.args.get("review") == "1"
    favorites_only = False if show_deleted else request.args.get("favorites") == "1"
    legend = request.args.get("legend") or None
    map_filter = request.args.get("map") or None
    stats_only = False if show_deleted else request.args.get("stats") == "1"
    explicit_page = "page" in request.args
    page = max(1, request.args.get("page", 1, type=int))
    open_id = request.args.get("open", type=int)
    acct = account_view()
    names, acct_id = acct["names"], acct["account_id"]
    deleted_count = storage.count_deleted_matches(db(), names, account_id=acct_id)
    range_key = g.match_range = match_range(request.args, open_id, only_review or favorites_only or show_deleted,
                                            show_deleted=show_deleted)
    number = range_season(range_key)
    between = seasons.bounds(number) if number is not None else None
    map_arg = "" if map_filter == UNKNOWN_MAP_FILTER else map_filter

    share = None
    if show_deleted:
        del_filters = dict(legend=legend, names=names, between=between, account_id=acct_id, map_name=map_arg)
        if open_id is not None and not explicit_page:
            idx = storage.deleted_match_index(db(), open_id, **del_filters)
            if idx is not None:
                page = idx // PER_PAGE + 1
        g.match_page = page
        raw, total = storage.query_deleted_matches(db(), limit=PER_PAGE, offset=(page - 1) * PER_PAGE, **del_filters)
        pages = max(1, math.ceil(total / PER_PAGE))
        if page > pages:
            return redirect(url_with(page=pages, open=None))
        rows = []
        for raw_row in raw:
            item = view(raw_row)
            item["deleted_at"] = raw_row["deleted_at"]
            item["deleted_hint"] = _deleted_hint(raw_row["deleted_at"])
            if item["id"] == open_id:
                item["mates"] = [mate_view(m) for m in raw_row.get("_teammates", ())]
                item["show_detail"] = False
            rows.append(item)
    else:
        filters = dict(mode=mode, only_review=only_review, legend=legend, names=names, between=between,
                       account_id=acct_id,
                       map_name=map_arg,
                       exclude_note=QUIT_EARLY_NOTE if stats_only else None,  # 与 in_stats 同一条提前退出规则
                       favorites_only=favorites_only)
        if open_id is not None and not explicit_page:
            idx = storage.match_index(db(), open_id, **filters)
            if idx is not None:
                page = idx // PER_PAGE + 1
        g.match_page = page

        raw, total = storage.query_matches(db(), limit=PER_PAGE, offset=(page - 1) * PER_PAGE, **filters)
        pages = max(1, math.ceil(total / PER_PAGE))
        if page > pages and (total or favorites_only):  # 删空或取消收藏后回退到新的最后一页
            return redirect(url_with(page=pages, open=None))
        rows = [view(r) for r in raw]
        if only_review and open_id is None and rows:
            open_id = rows[0]["id"]  # "只看待确认"时，自动展开第一局
        # 点开一局：先只展开两名队友；识别截图和修改表单要再点"详情与修改"（detail=1）。待确认的局直接全部展开
        # 分享这一局：待确认的局不能分享（数据还没确认）
        for r in rows:
            if r["id"] == open_id:
                r["mates"] = [mate_view(m) for m in storage.teammates_of(db(), open_id)]
                r["show_detail"] = r["needs_review"] or request.args.get("detail") == "1"
                if r["show_detail"] and r["has_evidence"]:  # 截图的宽高：事先留好位置，下载完不把修改表单推下去
                    r["shot_size"] = screenshots.image_size(storage.get_match(db(), open_id)["evidence_path"])
                if r["show_detail"]:  # 地图是按当时的轮换补上的（开局画面没认出来，2026-12-05）、玩家后来没改过
                    edited = (storage.get_match(db(), open_id)["edited"] or "").split(",")
                    r["map_from_rotation"] = "map" not in edited and any(
                        x["value"] == r["form"]["map"] for x in storage.readings_of(db(), open_id, "map")
                        if x["source"] == SOURCE_ROTATION)
                if not r["needs_review"]:
                    row_acct = next((m["account_id"] for m in raw if m["match_id"] == r["id"]), None)
                    share = {"player": None if r["player_name"] == "—" else display_player_name(r["player_name"], account_id=row_acct),
                             "options": [{**share_options("match", match_id=r["id"]), "label": "单局战绩"}]}
        if mode in (None, "ranked") and not (only_review or favorites_only or legend or map_filter or stats_only):
            above = None  # 上一页最后一局的结束时间：比它晚的校准行在上一页
            if page > 1:
                prev, _ = storage.query_matches(db(), limit=1, offset=(page - 1) * PER_PAGE - 1, **filters)
                above = prev[0]["ended_at"] if prev else None
            rows = merge_calibration(rows, raw, calibration_rows(names, between, account_id=acct_id), above, page >= pages)

    return render_template(
        "matches.html",
        rows=rows,
        recordings={} if show_deleted else panel_recordings.match_links(raw),  # 有录像的局：{编号: 录像}，行里多一个"看录像"的小按钮
        keep_shots=screenshots.keep_all(),  # 保留全部截图时，确认、删除一局不删截图，也不用提示
        total=total,
        page=page,
        pages=pages,
        first=(page - 1) * PER_PAGE + 1 if total else 0,
        last=min(page * PER_PAGE, total),
        mode=mode,
        modes=MODES,
        mode_titles=MODE_TITLES,
        show_deleted=show_deleted,
        deleted_count=deleted_count,
        retention_days=storage.DELETED_MATCH_RETENTION_DAYS,
        only_review=only_review,
        favorites_only=favorites_only,
        every_season=only_review or favorites_only or show_deleted,
        legend=legend,
        legends=storage.distinct_values(
            db(), "legend", names, account_id=acct_id, table="deleted_matches" if show_deleted else "matches"
        ),
        map_filter=map_filter,
        map_options=[name for name in storage.distinct_values(
            db(), "map", names, account_id=acct_id, table="deleted_matches" if show_deleted else "matches"
        ) if name],
        unknown_map=UNKNOWN_MAP_FILTER,
        stats_only=stats_only,
        open_id=open_id,
        review_count=storage.count_review(db(), names, account_id=acct_id),
        editable=EDITABLE,
        maps=MATCH_MAPS,
        legend_groups=LEGEND_GROUPS,
        legend_names=LEGEND_NAMES,
        share=share,
        range_key=range_key,
        ranges=match_ranges(),
        range_titles=range_titles(),
    )


def match_ranges():
    """战绩页的赛季筛选：本赛季 / 上赛季 / 全部（没有"近 30 局"、"今天"：列表本来就是从新到旧分页的）。"""
    return {k: v for k, v in ranges_now().items() if k not in ("30", "today")}


def match_range(args, open_id=None, every_season=False, *, show_deleted=False):
    """战绩页的赛季筛选（2026-11-03 用户决定，默认本赛季）。网址里没写时：
    "只看待确认""只看收藏""已删除"（every_season）看全部赛季；点开某一局（open）看那一局所在的赛季，
    不在任何一个赛季里（配置里没有那么早的赛季）时看全部。"""
    key = args.get("range")
    if key in match_ranges():
        return key
    if every_season:
        return "all"
    if open_id is not None:
        row = storage.get_deleted_match(db(), open_id) if show_deleted else storage.get_match(db(), open_id)
        stamp = row["ended_at"] if row is not None and match_visible(row) else None
        for key in ("season", "last"):
            number = range_season(key)
            if number is not None and seasons.contains(number, stamp):
                return key
        return "all"
    return DEFAULT_RANGE


def back_to_list(**changes):
    """修改或删除后回到原来的列表页（保留筛选条件）。只允许跳回本面板的战绩页。changes 里值为 None 的去掉这一项。"""
    target = request.form.get("next", "")
    matches_url = url_for("matches")
    base, _, query = target.partition("?")
    if not target or any(ord(c) < 32 or ord(c) == 127 for c in target) or base != matches_url:
        target = matches_url
        base, query = matches_url, ""
    if changes:
        args = dict(parse_qsl(query))
        for key, value in changes.items():
            if value is None:
                args.pop(key, None)
            else:
                args[key] = str(value)
        target = base + ("?" + urlencode(args) if args else "")
    return redirect(target)


@routes.post("/matches/<int:match_id>/favorite")
def match_favorite(match_id):
    state = request.form.get("favorite")
    recording = request.form.get("recording")
    video = request.form.get("video")
    if state not in ("0", "1"):
        abort(400)
    if recording is not None and (state != "0" or recording not in ("keep", "remove") or not video):
        abort(400)
    if not match_visible(storage.get_match(db(), match_id)):  # 不在了，或者不是现在看的游戏账号的局
        abort(404)
    if recording:  # 弹窗里选好了：先改战绩，再动录像。数据库写不进去时录像的保护还在，不会战绩亮着星、录像却没保护
        storage.update_match(db(), match_id, {"favorite": 0})
    result = panel_recordings.favorite_for_match(match_id, state == "1", recording, video)
    if not recording and "confirm" not in result:
        storage.update_match(db(), match_id, {"favorite": int(state)})
    return {"warning": None, **result}


@routes.post("/matches/<int:match_id>/update")
def update(match_id):
    fields, errors = {}, []
    row = storage.get_match(db(), match_id)
    if row is None:  # 别的窗口里删掉了（或者网址里的编号不对）：没有可改的，不能提示"已保存"
        flash(f"没有保存：第 {match_id} 号对局已经不在了（可能在别的窗口里删掉了）", "error")
        return back_to_list(open=None)
    if not match_visible(row):  # 不是现在看的游戏账号的局
        abort(404)
    # 模式、地图、传奇从下拉框选：只收名单里的；原来的值不在名单里（比如以后地图从名单里去掉了、传奇改了中文名）时，没改也照样收
    for name, label, allowed in (("mode", "模式", MODES), ("map", "地图", MATCH_MAPS), ("legend", "传奇", LEGEND_NAMES)):
        if name not in request.form:
            continue
        value = request.form.get(name, "").strip()
        if name == "legend" and "legend_was" in request.form and value == request.form["legend_was"].strip():
            # 玩家没动传奇：不写。打开表单以后记录程序才认出传奇（回大厅时，post_match.on_hud_final）时，
            # 表单里还是打开时的"未识别"，照写就把刚认出的传奇清掉了
            continue
        if value and value not in allowed and (row is None or value != row[name]):
            errors.append(f"{label}选项无效")
        else:
            fields[name] = value or None
    for name, (label, low, high) in EDITABLE.items():
        raw = request.form.get(name, "").strip().replace(",", "").replace("−", "-")
        if raw == "":
            fields[name] = None
            continue
        try:
            value = int(raw)
        except ValueError:
            errors.append(f"{label}必须是整数")
            continue
        if not low <= value <= high:
            errors.append(f"{label}应在 {low} 到 {high} 之间")
            continue
        fields[name] = value

    # 身份字段只改当前这一局 改了名字时同步更新该局 account_id 避免挂错号
    if "player_name" in request.form:
        player_name = " ".join(request.form.get("player_name", "").split()) or None
        if player_name and len(storage.name_key(player_name)) > 64:
            errors.append("本人游戏名最多 64 个字符")
        else:
            fields["player_name"] = player_name
            if row is not None and player_name != row["player_name"]:
                if player_name is None:
                    fields["account_id"] = None
                else:
                    matched_ids = {
                        a["id"] for a in storage.accounts(db())
                        if any(storage.same_name(n, player_name) for n in a["names"])
                    }
                    if row["account_id"] in matched_ids:
                        fields["account_id"] = row["account_id"]
                    else:
                        fields["account_id"] = matched_ids.pop() if len(matched_ids) == 1 else None

    mate_updates = []
    for number, mate in enumerate(storage.teammates_of(db(), match_id), 1):  # number：表单上写的"队友 1 / 2"，顺序和页面一样
        slot = mate["slot"]
        name_key, id_key = f"mate_name_{slot}", f"mate_id_{slot}"
        if name_key not in request.form and id_key not in request.form:
            continue
        name = " ".join(request.form.get(name_key, "").split()) or None
        player_id = request.form.get(id_key, "").strip() or None
        if name and len(storage.name_key(name)) > 64:
            errors.append(f"队友 {number} 的游戏名最多 64 个字符")
        # 只认半角 0–9：isdigit() 也认全角数字（中文输入法全角时打的"０１６"），存进去和识别读到的"016"对不上，同一个人会被拆成两个
        if player_id and not (player_id.isascii() and player_id.isdigit() and len(player_id) <= 32):
            errors.append(f"队友 {number} 的 ID 只能填 0–9 的数字（半角，最多 32 位）")
        mate_updates.append((slot, {"name": name, "player_id": player_id}))

    if errors:
        flash("没有保存：" + "；".join(errors), "error")
        return back_to_list(open=match_id)

    if row is not None:  # 记下改过哪几项（只记改了哪项，不记原来的值；匿名统计的"识别情况"用，见 telemetry.py）
        edited = {f for f in (row["edited"] or "").split(",") if f} | {
            k for k in EDITABLE if fields[k] != row[k]
        } | {k for k in ("mode", "map", "legend", "player_name") if k in fields and fields[k] != row[k]}
        if edited:
            fields["edited"] = ",".join(sorted(edited))
    fields["needs_review"] = 0  # 人工确认过了，不再标记待确认（review_note 保留，记录当初为什么待确认）
    deleted = screenshots.discard(db(), row)  # 确认过了，截图不再需要（原则 2）；总结页截图留着
    for slot, mate_fields in mate_updates:
        storage.update_teammate(db(), match_id, slot, mate_fields)
    if deleted:
        fields["evidence_path"] = None
    storage.update_match(db(), match_id, fields)
    flash(f"已保存第 {match_id} 号对局" + ("，截图已删除" if deleted else ""), "ok")
    gone = outdated_filters({**dict(row), **fields})
    if gone:
        return back_to_list(**dict.fromkeys(gone), page=None, open=match_id)
    return back_to_list()


def outdated_filters(row):
    """保存以后，列表正按哪几项（传奇、地图、模式）筛、这一局（row：保存后的值）已经对不上了：去掉这几项再回列表、展开这一局
    （不带 page，自动翻到它在的那一页），免得跳回一个空列表或者找不到刚改的局（2026-12-14 实测：筛"恶灵"只有一局，改成别的传奇
    保存后列表空了）。按保存后的值判断、不按"这次改没改"：双击保存时第二次请求里已经是新的值了，也要跳对。
    只看待确认、只补"地图未知"的局时照旧留着筛选：这两种本来就是改好一局少一局，接着改下一局。"""
    shown = dict(parse_qsl(request.form.get("next", "").partition("?")[2]))
    if shown.get("review") == "1":
        return []
    now = {"legend": row["legend"], "map": row["map"] or UNKNOWN_MAP_FILTER, "mode": modes.group(row["mode"])}
    gone = [key for key, value in now.items() if shown.get(key) and shown[key] != value]
    if "mode" in gone and shown["mode"] not in MODES:  # 网址里不认识的模式本来就当作没筛
        gone.remove("mode")
    return [] if gone == ["map"] and shown["map"] == UNKNOWN_MAP_FILTER else gone


@routes.post("/matches/<int:match_id>/delete")
def delete(match_id):
    row = storage.get_match(db(), match_id)
    if not match_visible(row):
        abort(404)
    deleted = screenshots.discard(db(), row, removing=True)
    storage.delete_match(db(), match_id, keep_calibration=True)
    flash(f"已删除第 {match_id} 号对局" + ("和它的截图" if deleted else ""), "ok")
    return back_to_list()


@routes.post("/matches/delete-batch")
def delete_batch():
    """批量软删除选中的战绩：移入回收站保留 3 天，可在「已删除」中随时恢复。"""
    screenshots.purge_expired_deleted_matches(db())
    raw_ids = []
    for chunk in request.form.getlist("match_ids"):
        for part in str(chunk).split(","):
            part = part.strip()
            if part.isdigit():
                raw_ids.append(int(part))
    visible_ids = []
    seen = set()
    for mid in raw_ids:
        if mid <= 0 or mid in seen:
            continue
        row = storage.get_match(db(), mid)
        if match_visible(row):
            seen.add(mid)
            visible_ids.append(mid)
    if not visible_ids:
        flash("没有可删除的战绩", "error")
        return back_to_list(open=None)
    moved = storage.soft_delete_matches(db(), visible_ids)
    flash(
        f"已删除 {len(moved)} 局战绩（保留 {storage.DELETED_MATCH_RETENTION_DAYS} 天，可在「已删除」中恢复）",
        "ok",
    )
    return back_to_list(open=None)


@routes.post("/matches/<int:match_id>/restore")
def restore_match(match_id):
    """从回收站恢复一条已删除战绩（3 天内有效）。"""
    screenshots.purge_expired_deleted_matches(db())
    row = storage.get_deleted_match(db(), match_id)
    if row is None:
        flash(f"第 {match_id} 号对局已过期或不存在，无法恢复", "error")
        return back_to_list(open=None)
    if not match_visible(row):
        abort(404)
    restored_id = storage.restore_deleted_match(db(), match_id)
    if restored_id is None:
        flash(f"第 {match_id} 号对局恢复失败，请刷新后重试", "error")
        return back_to_list(open=None)
    flash(f"已恢复第 {restored_id} 号对局", "ok")
    return back_to_list(open=None)


@routes.route("/evidence/<int:match_id>")
def evidence(match_id):
    """显示某一局的识别依据截图。只能看数据库里登记过的截图，不能随意读电脑上的文件。"""
    row = storage.get_match(db(), match_id)
    if row is None or not match_visible(row) or not row["evidence_path"]:
        abort(404)
    path = data_absolute(row["evidence_path"])  # 相对路径按数据文件夹找
    if not in_captures(path) or not path.is_file():  # 只发截图文件夹里的文件
        abort(404)
    return send_file(path.resolve())
