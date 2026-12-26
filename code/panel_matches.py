"""战绩页（/matches；2026-12-11 从 panel_app.py 拆出来，代码没改）：对局列表、筛选和翻页、校准行、
修正和删除一局、识别截图。
"""

import json
import logging
import math
import sqlite3
from urllib.parse import parse_qsl, urlencode

from flask import abort, flash, g, redirect, render_template, request, send_file, url_for

import calibration
import modes
import panel_recordings
import rp_estimate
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
log = logging.getLogger("evo")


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
            "rp": signed(c["delta"]), "rp_class": "good" if c["delta"] >= 0 else "bad",
            # 只给同页的 ≈ 推算核对用（模板不显示带下划线的字段）
            "_account_id": c.get("account_id"), "_delta": c["delta"],
            "_before": c["before"]["read_at"], "_after": c["after"]["read_at"]}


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


@routes.route("/matches")
def matches():
    mode = choose_mode(request.args)  # 和数据页同一套（排位 / 匹配 / 外卡 / 其他），storage 的 SQL 也认这些键
    only_review = request.args.get("review") == "1"
    favorites_only = request.args.get("favorites") == "1"
    only_estimated = request.args.get("estimated") == "1"  # 只看当前有 ≈ 推算参考值的缺实测排位局
    legend = request.args.get("legend") or None
    map_filter = request.args.get("map") or None
    stats_only = request.args.get("stats") == "1"
    explicit_page = "page" in request.args
    page = max(1, request.args.get("page", 1, type=int))
    open_id = request.args.get("open", type=int)
    acct = account_view()
    names, acct_id = acct["names"], acct["account_id"]
    every_season = only_review or favorites_only or only_estimated
    range_key = g.match_range = match_range(request.args, open_id, every_season)
    number = range_season(range_key)
    between = seasons.bounds(number) if number is not None else None
    filters = dict(mode=mode, only_review=only_review, legend=legend, names=names, between=between,
                   account_id=acct_id,
                   map_name="" if map_filter == UNKNOWN_MAP_FILTER else map_filter,
                   exclude_note=QUIT_EARLY_NOTE if stats_only else None,  # 与 in_stats 同一条提前退出规则
                   favorites_only=favorites_only)
    # 缺实测 RP 的排位局：只在本页显示 ≈ 推算参考值，不写库、不计入 RP 合计/统计。
    # 只算当前游戏账号；其他模式/没有规则配置的赛季不显示。估算在 SQL 筛选之前算好，“只看推算”直接用这些局号过滤。
    estimates = {}
    accepted_estimate_count = accepted_estimate_total = 0
    if mode in (None, "ranked"):
        try:
            estimates, accepted_estimate_count, accepted_estimate_total = rp_estimate.estimate_bundle_cached(db(), account_id=acct_id)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            # 规则配置缺失/写坏，或读取 readings/大厅等数据库出错：记日志，战绩页照常显示实测值。
            log.exception("战绩页：推算缺失 RP 参考值失败，本次只显示实测数据")
            estimates = {}
    if only_estimated:
        filters["match_ids"] = tuple(estimates)
    if open_id is not None and not explicit_page:
        idx = storage.match_index(db(), open_id, **filters)
        if idx is not None:
            page = idx // PER_PAGE + 1
    g.match_page = page

    raw, total = storage.query_matches(db(), limit=PER_PAGE, offset=(page - 1) * PER_PAGE, **filters)
    pages = max(1, math.ceil(total / PER_PAGE))
    if (favorites_only or only_estimated) and page > pages:
        # 取消了最后一页唯一的收藏，或“只看推算”接受完最后一页的局后总数变少、当前页超出新的末页：回到有效末页
        return redirect(url_with(page=pages, open=None))
    rows = [view(r) for r in raw]
    page_estimate_count = 0
    for shown, row in zip(rows, raw):
        est = estimates.get(row["match_id"])
        if row["rp_delta"] is None and est is not None and est.value is not None:
            shown["rp_estimate"] = {
                "value": ("≈ " + signed(est.value)) if est.value else "≈ 0",
                "confidence": est.confidence,
                "confidence_label": est.confidence_label,
                "reason": est.reason,
                "title": f"推算 RP（{est.confidence_label}置信），不是实测值：{est.reason}",
            }
            page_estimate_count += 1
    estimate_total = sum(e.value for e in estimates.values() if e.value is not None)
    if only_review and open_id is None and rows:
        open_id = rows[0]["id"]  # "只看待确认"时，自动展开第一局
    # 点开一局：先只展开两名队友；识别截图和修改表单要再点"详情与修改"（detail=1）。待确认的局直接全部展开
    # 分享这一局：待确认的局不能分享（数据还没确认）
    share = None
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
    if mode in (None, "ranked") and not (only_review or favorites_only or only_estimated or legend or map_filter or stats_only):
        above = None  # 上一页最后一局的结束时间：比它晚的校准行在上一页
        if page > 1:
            prev, _ = storage.query_matches(db(), limit=1, offset=(page - 1) * PER_PAGE - 1, **filters)
            above = prev[0]["ended_at"] if prev else None
        rows = merge_calibration(rows, raw, calibration_rows(names, between, account_id=acct_id), above, page >= pages)
        if estimates:
            # 校准行算的是“实测差额”。若这一段缺实测局的 ≈ 推算合计正好等于它，标一句说明，
            # 免得同一页上面显示 ≈ 推算、下面还留一行看不出缘由的“校准分数”。不改校准本身的数值和缓存。
            for r in rows:
                if r.get("kind") == "calibration":
                    covered = sum(e.value for e in estimates.values() if e.value is not None
                                  and e.account_id == r["_account_id"] and r["_before"] < e.ended_at <= r["_after"])
                    r["estimate_covered"] = bool(covered and covered == r["_delta"])

    return render_template(
        "matches.html",
        rows=rows,
        estimate_count=len(estimates),
        estimate_total_text="0" if estimate_total == 0 else signed(estimate_total),
        accepted_estimate_count=accepted_estimate_count,
        accepted_estimate_total_text="0" if accepted_estimate_total == 0 else signed(accepted_estimate_total),
        page_estimate_count=page_estimate_count,
        recordings=panel_recordings.match_links(raw),  # 有录像的局：{编号: 录像}，行里多一个"看录像"的小按钮
        keep_shots=screenshots.keep_all(),  # 保留全部截图时，确认、删除一局不删截图，也不用提示
        total=total,
        page=page,
        pages=pages,
        first=(page - 1) * PER_PAGE + 1 if total else 0,
        last=min(page * PER_PAGE, total),
        mode=mode,
        modes=MODES,
        mode_titles=MODE_TITLES,
        only_review=only_review,
        favorites_only=favorites_only,
        only_estimated=only_estimated,
        every_season=every_season,
        legend=legend,
        legends=storage.distinct_values(db(), "legend", names, account_id=acct_id),
        map_filter=map_filter,
        map_options=[name for name in storage.distinct_values(db(), "map", names, account_id=acct_id) if name],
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


def match_range(args, open_id=None, every_season=False):
    """战绩页的赛季筛选（2026-11-03 用户决定，默认本赛季）。网址里没写时：
    "只看待确认""只看收藏"（every_season）看全部赛季（待确认的局可能是上赛季的，顶部的提醒按全部算；收藏的换了赛季也要
    看得到，用户 2026-12-15 定的）；点开某一局（open）看那一局所在的赛季，
    不在任何一个赛季里（配置里没有那么早的赛季）时看全部。"""
    key = args.get("range")
    if key in match_ranges():
        return key
    if every_season:
        return "all"
    if open_id is not None:
        row = storage.get_match(db(), open_id)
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
    if not target.startswith("/matches"):
        target = url_for("matches")
    if changes:
        base, _, query = target.partition("?")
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


def _adopted_rp_fields(row, est):
    """玩家确认的推算要写入的三项（只动 RP），调用方负责确认 row.rp_delta 为空、est 来自当前数据。"""
    edited = {f for f in (row["edited"] or "").split(",") if f} | {"rp_delta"}
    return {"rp_delta": est.value, "rp_source": rp_estimate.ADOPTED_SOURCE, "edited": ",".join(sorted(edited))}


def _adopt_rp_estimate(row, est):
    """把一局玩家确认的推算写入 matches（只动 RP 三项）；单局用一个短事务。"""
    storage.update_match(db(), row["match_id"], _adopted_rp_fields(row, est))


@routes.post("/matches/<int:match_id>/accept-rp-estimate")
def accept_rp_estimate(match_id):
    """玩家确认采纳一局的 ≈ 推算值：只在 rp_delta 为空时写入，来源记“采纳推算”。

    和战绩页手动改 RP 一样记进 edited（之后大厅校准不会再改它）、计入 RP 合计；区别是这里只改 RP
    这一项，其他字段和待确认标记保持原样。提交的值一律不信，按当前数据重新推算。
    """
    row = storage.get_match(db(), match_id)
    if row is None or not match_visible(row):
        abort(404)
    if row["rp_delta"] is not None:
        if row["rp_source"] == rp_estimate.ADOPTED_SOURCE:
            flash(f"第 {match_id} 号对局已经采纳过推算 RP {signed(row['rp_delta'])}", "ok")
        else:
            flash(f"没有采纳：第 {match_id} 号对局已经有实测 RP {signed(row['rp_delta'])}", "error")
        return back_to_list()
    if row["mode"] != "ranked":
        flash(f"没有采纳：第 {match_id} 号对局不是排位局，没有排位 RP", "error")
        return back_to_list()
    est = rp_estimate.estimate_missing(db(), account_id=account_view()["account_id"]).get(match_id)
    if est is None or est.value is None:
        flash(f"没有采纳：第 {match_id} 号对局现在没有可用的推算（规则或总分锚点变了），请刷新后再看", "error")
        return back_to_list()
    _adopt_rp_estimate(row, est)
    flash(f"已采纳第 {match_id} 号对局的推算 RP {signed(est.value)}（{est.confidence_label}置信，来源：{rp_estimate.ADOPTED_SOURCE}），已计入 RP 合计", "ok")
    return back_to_list()


@routes.post("/matches/accept-rp-estimates")
def accept_rp_estimates_batch():
    """战绩页批量确认采纳：只处理勾选的局（当前账号、仍是排位、RP 仍为空），逐局重算并写入。

    先按当前数据库算一次快照，各局都用玩家刚才在页面看到的值：若每写一局就重算，同段残差归因可能变化，
    第二局的值会和勾选时看到的不一样。ID 来自表单，仅作定位用；值由服务端算出，非法/过多的 ID 直接拒绝。
    """
    ids, raw = [], request.form.getlist("match_id")
    for text in raw:
        try:
            mid = int(text)
        except (TypeError, ValueError):
            abort(400)
        if mid > 0 and mid not in ids:
            ids.append(mid)
    if not ids:
        flash("还没有勾选要采纳的 ≈ 推算", "error")
        return back_to_list()
    if len(ids) > 200:
        abort(400)
    estimates = rp_estimate.estimate_missing(db(), account_id=account_view()["account_id"])
    accepted, skipped, updates = [], {}, []
    for mid in ids:
        row = storage.get_match(db(), mid)
        if row is None or not match_visible(row):
            skipped["已不在当前账号"] = skipped.get("已不在当前账号", 0) + 1
        elif row["rp_delta"] is not None:
            key = "此前已采纳" if row["rp_source"] == rp_estimate.ADOPTED_SOURCE else "已有实测 RP"
            skipped[key] = skipped.get(key, 0) + 1
        elif row["mode"] != "ranked":
            skipped["非排位局"] = skipped.get("非排位局", 0) + 1
        elif (est := estimates.get(mid)) is None or est.value is None:
            skipped["没有可用推算"] = skipped.get("没有可用推算", 0) + 1
        else:
            updates.append((row["match_id"], _adopted_rp_fields(row, est)))
            accepted.append(est)
    if updates:
        storage.update_matches(db(), updates)  # 所有勾选的合格局同一事务：要么全写入，要么全部回滚
    skipped_text = "、".join(f"{name} {count} 局" for name, count in skipped.items())
    if not accepted:
        flash("没有采纳任何局：" + skipped_text, "error")
        return back_to_list()
    counts = {level: sum(e.confidence == level for e in accepted) for level in ("high", "medium", "low")}
    message = (f"已采纳 {len(accepted)} 局推算 RP，合计 {signed(sum(e.value for e in accepted))} RP"
               f"（高 {counts['high']} / 中 {counts['medium']} / 低 {counts['low']}），已计入 RP 合计")
    if skipped_text:
        message += "；另有跳过：" + skipped_text
    flash(message, "ok")
    return back_to_list()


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
    storage.delete_match(db(), match_id)
    flash(f"已删除第 {match_id} 号对局" + ("和它的截图" if deleted else ""), "ok")
    return back_to_list()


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
