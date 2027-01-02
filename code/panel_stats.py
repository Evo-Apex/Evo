"""数据页的个人统计 / 组队统计和"全体玩家"（/stats、/stats/<part>；2026-12-11 从 panel_app.py 拆出来），
和总览页、数据页共用的六维图卡片（/radar）。统计和表格本身在 panel_charts.py。
"""

from flask import abort, flash, jsonify, redirect, render_template, request, url_for

import global_stats
import modes
import radar
import seasons
import storage
from panel_charts import (MIN_COMBO_GAMES, MIN_CURVE_GAMES, MIN_MATE_GAMES, combat_summary, combo_table, curve_chart,
                          damage_per_knockdown, group_numbers, latest_rank, legend_table, personal_records, play_calendar,
                          performance_data, teammate_highlights, teammate_merge_questions, teammate_table, time_of_day_stats,
                          weapon_table)
from panel_common import LEGEND_ICONS, Routes, account_view, db
from panel_ranges import (MODES, MODE_TITLES, UNKNOWN_MAP_FILTER, choose_mode, choose_range, mode_scope, picked_dates_redirect,
                          range_label, range_pick, range_scope, range_season, range_titles, ranges_shown)
from post_match import in_stats

routes = Routes()  # panel_app 里 routes.register(app)


# ---------- 六维图（radar.py，2026-10-28 用户决定；总览页、数据页个人统计）----------

def radar_card(rows, in_range, lobby):
    """六维图卡片：和同分段的玩家比，分段按最近一次读到的段位。"全部账号"时不画（几个账号的段位混在一起）。"""
    if account_view()["all"]:
        return {"state": "accounts"}
    rank = latest_rank(rows, lobby)
    return radar.card(in_range, rank[0] if rank else None)


@routes.route("/radar")
def radar_fragment():
    """只有六维图那张卡片：页面在后台下载好全体玩家的数据后，用它换掉旧的卡片。size：small（总览页）/ big（数据页）。"""
    size = "small" if request.args.get("size") == "small" else "big"
    range_key = choose_range(request.args)
    acct = account_view()
    names, acct_id = acct["names"], acct["account_id"]
    all_rows = storage.all_matches(db(), names, account_id=acct_id)
    lobby = storage.lobby_readings(db(), names, account_id=acct_id)
    if size == "big":
        # 数据页个人统计先排除秒退局并按排位模式取范围 与 stats 保持同口径
        rows = [r for r in all_rows if in_stats(r)]
        in_range, rank_rows = mode_scope(rows, range_key, modes.RANKED)
        rank_lobby = range_scope(rows, lobby, range_key)[2]
    else:
        in_range, rank_rows, rank_lobby = range_scope(all_rows, lobby, range_key)
    card_range = f" · {range_label(range_key)}"
    return render_template("radar_fragment.html", size=size, range_label=card_range,
                           radar=radar_card(rank_rows, in_range, rank_lobby))


PEEK_ROWS = 5  # 数据页（个人统计、组队统计、全体玩家）每张卡片先列这么多行，完整的表格点卡片打开
STATS_PARTS = ("weapons", "mates", "legends", "combos")  # 每张卡片的完整表格：/stats/<part>


def map_table(rows):
    """当前范围和当前模式下的地图统计。按对局数从多到少，地图未知也一行；缺样本时写 —。"""
    groups = {}
    for row in rows:
        groups.setdefault(row["map"] or "", []).append(row)
    ordered = sorted(groups.items(), key=lambda group: (-len(group[1]), group[0]))
    out = []
    for name, games in ordered:
        numbers = group_numbers(games)
        per_knock = damage_per_knockdown(games)
        numbers["samples"]["knockdowns"] = per_knock["games"]
        numbers["damage_per_knockdown"] = per_knock["text"]
        out.append({"name": name, **numbers})
    return out


@routes.route("/stats")
@routes.route("/stats/<part>")
def stats(part=None):
    """数据页：左侧「数据」下面分个人统计 / 组队统计 / 全体玩家 / 历史赛季，页面顶部不再重复摆标签。
    个人统计页只在 cards 页展示个人 KD、效率/生存、纪录、六维图、地图、时段、武器、传奇；组队统计页按顺序展示
    队友摘要、常一起玩的队友和传奇组合三张整宽卡片。每张卡片可打开完整表格（/stats/<part>），返回对应入口。
    view=all 是全体玩家（stats_everyone），view=team 是组队统计；默认是个人统计。"""
    view = request.args.get("view")
    if view == "all":
        return stats_everyone(part)
    if part is not None and part not in STATS_PARTS:
        abort(404)
    moved = picked_dates_redirect("stats", part=part)
    if moved:
        return moved
    if part in ("mates", "combos"):
        team_view = True
    elif part in ("weapons", "legends"):
        team_view = False
    else:
        team_view = view == "team"
    range_key = choose_range(request.args)
    mode_key = choose_mode(request.args)
    if not team_view:
        mode_key = mode_key or modes.RANKED  # 个人统计只选具体模式，默认排位；组队统计仍可看全部
    personal_main = not team_view and part is None
    account = account_view()
    names, acct_id = account["names"], account["account_id"]
    rows = [r for r in storage.all_matches(db(), names, account_id=acct_id) if in_stats(r)]  # 开局就退出的局不算（2026-12-02）
    in_range, rank_rows = mode_scope(rows, range_key, mode_key)
    rank_lobby = range_scope(rows, storage.lobby_readings(db(), names, account_id=acct_id), range_key)[2] \
        if personal_main and mode_key == modes.RANKED else []
    need_mates = team_view and part in (None, "mates", "combos")
    valid_match_ids = {r["match_id"] for r in rows}
    # 排除未计入统计的秒退局队友行 避免废局污染历史局数与合并候选
    all_mates = [
        m for m in storage.all_teammates(db(), names, account_id=acct_id)
        if m["match_id"] in valid_match_ids
    ] if need_mates else []
    merge_decisions = storage.teammate_merge_decisions(db()) if team_view and part in (None, "mates") else {}
    mates = teammate_table(in_range, all_mates, merge_decisions) if team_view and part in (None, "mates") else []
    mate_merges = teammate_merge_questions(mates) if team_view and part in (None, "mates") else []
    curves = None
    if team_view and part in (None, "mates"):
        # 大图只在全部好友页显示；组队统计卡片也先算颜色，保证小曲线和大图的同一个人颜色一致。
        stable = mates if in_range is rows else teammate_table(rows, all_mates, merge_decisions)
        curves = curve_chart(mates, in_range, [m["key"] for m in stable if m["spark"]])
    legends, _ = legend_table(in_range) if part in (None, "legends") and not team_view else ([], 0)
    combos, combo_known = combo_table(in_range, all_mates) if team_view and part in (None, "combos") else ([], [])
    weapons, weapon_all = weapon_table(in_range, storage.all_weapon_holds(db(), names, account_id=acct_id)) \
        if part in (None, "weapons") and not team_view else ([], None)
    show_maps = personal_main and not account["all"] and bool(in_range)
    combat = combat_summary(in_range) if personal_main else None
    calendar = play_calendar(in_range, range_key) if personal_main else None
    records = personal_records(in_range) if personal_main else []
    time_rows = time_of_day_stats(in_range) if personal_main else []
    mate_picks = teammate_highlights(mates) if team_view and part is None else None
    view_arg = "team" if team_view else None
    mode_arg = mode_key if team_view else (None if mode_key == modes.RANKED else mode_key)
    card_range = f" · {range_label(range_key)}"
    return render_template(
        "stats.html",
        part=part,
        team_view=team_view,
        view_arg=view_arg,
        peek=PEEK_ROWS,
        range_key=range_key,
        range_label=card_range,
        ranges=ranges_shown(range_key),
        range_titles=range_titles(range_key),
        range_pick=range_pick(range_key, rows),  # 范围按钮旁边的"自选日期"
        mode_key=mode_key,
        mode_arg=mode_arg,
        modes=MODES,
        mode_titles=MODE_TITLES,
        season_label=seasons.label(range_season(range_key)) if range_season(range_key) else None,
        total=len(rows),
        in_range_count=len(in_range),
        combat=combat,
        performance=performance_data(in_range) if personal_main and in_range else None,
        calendar=calendar,
        records=records,
        time_rows=time_rows,
        mates=mates,
        mate_merges=mate_merges,
        mate_picks=mate_picks,
        min_mate_games=MIN_MATE_GAMES,
        curves=curves,
        min_curve_games=MIN_CURVE_GAMES,
        legends=legends,
        combos=combos,
        combo_all=group_numbers(combo_known) if combo_known else None,  # 参照：全队传奇都认出的局
        min_combo_games=MIN_COMBO_GAMES,
        weapons=weapons,
        weapon_all=weapon_all,
        show_maps=show_maps,
        map_rows=map_table(in_range) if show_maps else [],
        unknown_map=UNKNOWN_MAP_FILTER,
        # 六维图只在卡片那页 完整的表格页没有 只算排位局 选了匹配 外卡 自定义 其他时不画
        radar=None if not personal_main or mode_key != modes.RANKED else radar_card(rank_rows, in_range, rank_lobby),
        review_count=storage.count_review(db(), names, account_id=acct_id),
    )


def stats_everyone(part=None):
    """数据页"全体玩家"（global_stats.py，2026-10-24 用户决定）：开了匿名统计的所有 Evo 玩家的汇总，和自己的比。
    没开匿名统计：锁住的样子（蒙版 + 锁 + 开启按钮），不下载。开了：用存着的汇总；没有或超过 24 小时，
    页面打开后脚本马上下载（POST /stats/everyone/refresh），下载好重新打开页面。
    和"我的"一样是两列卡片，part 是某张卡片的完整表格（global_stats.PARTS）；锁着或还没下载过时回到卡片那页。"""
    if part is not None and part not in global_stats.PARTS:
        abort(404)
    range_key, mode, tier = global_stats.choose(request.args)
    allowed = global_stats.allowed()
    cache = global_stats.cached() if allowed else None
    if part and cache is None:
        return redirect(url_for("stats", view="all", range=range_key, mode=mode, tier=tier))
    view = None
    acct = account_view()
    names, acct_id = acct["names"], acct["account_id"]
    if cache is not None:
        rows = storage.all_matches(db(), names, account_id=acct_id)
        rank = latest_rank(rows, storage.lobby_readings(db(), names, account_id=acct_id))
        view = global_stats.page(cache["summary"], rows, storage.all_teammates(db(), names, account_id=acct_id),
                                 range_key, mode, tier, your_tier=rank[0] if rank else None, icons=LEGEND_ICONS,
                                 holds=storage.all_weapon_holds(db(), names, account_id=acct_id))
    return render_template(
        "stats_all.html",
        part=part,
        peek=PEEK_ROWS,
        allowed=allowed,
        view=view,
        fetch_now=allowed and global_stats.stale(cache),
        range_key=range_key, mode=mode, tier=tier,
        ranges=global_stats.RANGES, modes=global_stats.MODES, tiers=global_stats.TIERS,
        review_count=storage.count_review(db(), names, account_id=acct_id),
    )


@routes.post("/stats/mates/merge")
def stats_mate_merge():
    """常一起玩的队友：保存一对同名 ID 的合并/拆开确认，回到原来的组队统计页面。"""
    decision = request.form.get("decision")
    if decision not in ("merge", "separate"):
        abort(400)

    def id_list(field, fallback):
        raw = request.form.get(field) or fallback
        return [value.strip() for value in raw.split(",") if value.strip()]

    ids1 = id_list("ids1", request.form.get("id1", ""))
    ids2 = id_list("ids2", request.form.get("id2", ""))
    # 限制每侧 ID 数量长度与字符并拒绝交叉 防笛卡尔积写放大和脏键值入库
    if (not ids1 or not ids2 or len(ids1) > 64 or len(ids2) > 64
            or set(ids1) & set(ids2)
            or any(len(v) > 64 or any(ord(ch) < 32 or ord(ch) == 127 for ch in v) for v in (*ids1, *ids2))):
        abort(400)
    merged = decision == "merge"
    storage.save_teammate_merge_decisions(db(), ids1, ids2, merged)
    flash("已合并这两个队友 ID。" if merged else "已标记为不同玩家，不再提示合并。", "ok")
    raw = request.form.get("next", "")
    base, _, query = raw.partition("?")
    allowed = (url_for("stats"), url_for("stats", part="mates"))
    if (not raw or "\\" in base or ".." in base or base.startswith("//")
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw) or base not in allowed):
        return redirect(url_for("stats", view="team"))
    return redirect(base + ("?" + query if query else ""))


@routes.post("/stats/everyone/refresh")
def refresh_everyone():
    """"全体玩家"右上角的刷新按钮（和页面打开时的自动下载）：现在下载一次汇总。回 {"ok", "error"}。"""
    return jsonify(global_stats.fetch())
