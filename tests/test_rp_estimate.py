"""缺失排位 RP 的纯代码推算：计分公式单测 + 合成数据库 + 战绩页只读展示。"""

from contextlib import closing
import copy
from datetime import datetime, timedelta, timezone
import re
import sqlite3
import unittest
from unittest import mock

from _bootstrap import panel_css
from fake_game import report

import panel_app
import rp_estimate
import storage


def formula_checks():
    season = rp_estimate.rules()["31"]
    rule = season["phases"][0]

    def d(p, k=0, a=0, part=0, bonus=0, fee=48, tier="白金", mid=0):
        m = {"match_id": mid, "placement": p, "kills": k, "assists": a, "participation": part, "rank_tier": tier}
        return rp_estimate.formula_delta(m, {}, bonus, rule, fee)

    streak_rows = [{"match_id": i, "placement": p} for i, p in enumerate([1, 3, 4, 6, 2, 2, 2, 2, 2], 11)]
    return {
        "规则配置：第31赛季名次分/击杀分表长度正确": len(rule["placement"]) == len(rule["kill"]) == 21 and rule["full_value_limit"] == 8,
        "公式：冠军 8杀1助（第9次半分）= +264": d(1, 8, 1) == 264,
        "公式：冠军 10杀（第9/10次半分）= +275": d(1, 10) == 125 + 8 * 22 + 2 * 11 - 48,
        "公式：第2名+连续前五奖励10 = +152": d(2, 3, 1, 1, bonus=10) == 152,
        "公式：参与算半个击杀（第4名）= +57": d(4, 2, 0, 1, bonus=10) == 57,
        "公式：0.5分向上取整（第3名 1杀7助1参与）= +176": d(3, 1, 7, 1) == 176,
        "公式：11–12名击杀值10、13–15名8、16名以后6": (d(11, 2, 2, 2) == 7 and d(12, 1, 1, 2) == -13 and d(15, 1) == -35 and d(20, 0, 1) == -42),
        "公式：输入不足/未配置段位返回 None，不用0冒充": d(None) is None and rp_estimate.formula_delta(
            {"match_id": 0, "placement": 7, "kills": 0, "assists": 0, "participation": 0, "rank_tier": "未知"}, {}, 0, rule) is None,
        "连续前五：第2次起 10/20/30/40，第6次起保持40，跌出清零": [v[1] for v in rp_estimate.streak_bonus_table(streak_rows, rule).values()] == [0, 10, 20, 0, 0, 10, 20, 30, 40],
        "赛季规则：12月局命中第31赛季；未配置的赛季返回 None": (
            rp_estimate.rule_for("2026-12-10 12:00:00") is rule and rp_estimate.rule_for("2026-10-01 12:00:00") is None and rp_estimate.rule_for(None) is None),
    }


def build_fixture(path):
    """两局一组夹在两次大厅读数之间：现有 Evo 校准每段缺2局时不会自动补，留给推算层。"""
    with closing(storage.connect(path)) as conn:
        start = "2026-12-10 10:00:00"
        storage.save_lobby(conn, {"read_at": start, "rank_tier": "白金", "rank_division": "II", "rank_progress": 104, "score": 10104})

        def game(ended, placement, k, a, part, atd):
            mid = storage.insert_match(conn, {"ended_at": ended, "player_name": "Tester", "mode": "ranked", "map": "电力区域",
                                              "legend": "密客", "placement": placement, "kills": k, "assists": a, "participation": part,
                                              "damage": 500, "survival_time": 500, "rank_tier": "白金"})
            storage.save_readings(conn, mid, "对局中", {"rp_at_death": atd, "end_screen": "dead"}, ended)
            return mid

        ids = []
        ids.append(game("2026-12-10 10:10:00", 8, 0, 0, 0, -28))      # 公式 -28，HUD一致
        ids.append(game("2026-12-10 10:20:00", 2, 0, 1, 1, 31))       # HUD 31 是第4名时暂定；最终第2名 = +82
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:20:30", "rank_tier": "白金", "rank_division": "II", "rank_progress": 158, "score": 10158})
        ids.append(game("2026-12-10 10:30:00", 14, 0, 0, 0, -39))     # 公式 -43，HUD高4，按HUD吸收漏记参与分
        ids.append(game("2026-12-10 10:40:00", 1, 1, 0, 0, None))     # 冠军公式99，总分还多6 → +105（高段位淘汰奖励）
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:40:30", "rank_tier": "白金", "rank_division": "II", "rank_progress": 224, "score": 10224})
        ids.append(game("2026-12-10 10:50:00", 12, 0, 0, 0, -43))     # 公式 -43
        ids.append(game("2026-12-10 11:00:00", 11, 2, 2, 2, 7))       # 公式 +7；总分还差2，给有击杀/助攻的这局 → +9
        storage.save_lobby(conn, {"read_at": "2026-12-10 11:00:30", "rank_tier": "白金", "rank_division": "II", "rank_progress": 190, "score": 10190})
        # 非排位局：没有 RP 是正常的，不应出现在推算里
        wildcard = storage.insert_match(conn, {"ended_at": "2026-12-10 11:10:00", "player_name": "Tester", "mode": "wildcard", "placement": 5, "rp_delta": None})
        return ids, wildcard


def phase_table(boundary_local):
    """测试用：把第31赛季切成旧/新两个连续阶段；新阶段改入场费、前五奖励表和冠军残差上限。"""
    base = copy.deepcopy(rp_estimate.rules()["31"]["phases"][0])
    boundary_utc = datetime.strptime(boundary_local, "%Y-%m-%d %H:%M:%S").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    old, new = copy.deepcopy(base), copy.deepcopy(base)
    old.update({"id": "31-old", "label": "第31赛季 · 旧公式", "end": boundary_utc})
    new.update({"id": "31-new", "label": "第31赛季 · 更新后公式", "start": boundary_utc,
                "entry_fee": {**base["entry_fee"], "白金": 40}, "top5_streak": [0, 0, 100, 200, 300, 400],
                "champion_residual_cap": 9})
    return rp_estimate.normalize_rules({"31": {"label": "测试赛季", "phases": [old, new]}})


def phase_checks():
    """公式中途更新：边界两侧各用当时规则；连续前五计数、总分锚点跨阶段连续；坏配置拒绝加载。"""
    boundary = "2026-12-10 10:35:00"
    table = phase_table(boundary)
    season = table["31"]
    old, new = season["phases"]
    path = storage.DB_PATH.parent / "rp_estimate_phases.db"
    for suffix in ("", "-wal", "-shm"):
        try:
            (path.parent / (path.name + suffix)).unlink()
        except FileNotFoundError:
            pass
    with closing(storage.connect(path)) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "rank_tier": "白金", "rank_division": "II", "rank_progress": 0, "score": 10000})
        def insert(ended, placement, kills, tier="白金"):
            return storage.insert_match(conn, {"ended_at": ended, "player_name": "Tester", "mode": "ranked", "map": "电力区域",
                                               "legend": "密客", "placement": placement, "kills": kills, "assists": 0, "participation": 0,
                                               "damage": 500, "survival_time": 500, "rank_tier": tier})
        old_game = insert("2026-12-10 10:30:00", 1, 1)
        new_game = insert("2026-12-10 10:40:00", 1, 2)
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:40:30", "rank_tier": "白金", "rank_division": "II", "rank_progress": 343, "score": 10343})
        estimates = rp_estimate.estimate_missing(conn, table=table)
        a, b = estimates[old_game], estimates[new_game]
        with closing(storage.connect(path)) as read_only:
            before = [(r["match_id"], r["rp_delta"], r["rp_source"]) for r in read_only.execute("SELECT match_id,rp_delta,rp_source FROM matches WHERE match_id IN (?,?) ORDER BY match_id", (old_game, new_game))]
    raw = copy.deepcopy(table)
    def rejected(bad, words):
        try:
            rp_estimate.normalize_rules(bad)
            return False
        except ValueError as e:
            return words in str(e)
    boundary_utc = datetime.fromisoformat(new["start"].replace("Z", "+00:00"))
    gap = copy.deepcopy(raw); gap["31"]["phases"][1]["start"] = (boundary_utc + timedelta(hours=1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    overlap = copy.deepcopy(raw); overlap["31"]["phases"][1]["start"] = (boundary_utc - timedelta(minutes=30)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    missing = copy.deepcopy(raw); missing["31"]["phases"][1].pop("kill")
    duplicate = copy.deepcopy(raw); duplicate["31"]["phases"][1]["id"] = duplicate["31"]["phases"][0]["id"]
    legacy_rule = copy.deepcopy(old); legacy_rule.pop("id"); legacy_rule.pop("label")
    legacy_rule["start"], legacy_rule["end"] = "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"
    legacy = rp_estimate.normalize_rules({"99": legacy_rule})
    streak_rows = [{"match_id": i, "placement": p} for i, p in enumerate([1, 2, 3, 4, 5, 6], 1)]
    streak = rp_estimate.streak_bonus_table(streak_rows, lambda m: old if m["match_id"] <= 3 else new)
    return {
        "分阶段：配置必须有连续不重叠的 phases，旧格式单段仍兼容": (
            [p["id"] for p in season["phases"]] == ["31-old", "31-new"] and len(legacy["99"]["phases"]) == 1 and legacy["99"]["phases"][0]["id"] == "99"
            and len(rp_estimate.rules()["31"]["phases"]) == 1 and rp_estimate.rules()["31"]["phases"][0]["id"] == "31-original"),
        "分阶段：有空洞、重叠、缺字段、阶段 id 重复的配置被拒绝": (
            rejected(gap, "空档") and rejected(overlap, "重叠") and rejected(missing, "缺少 kill") and rejected(duplicate, "id 重复")),
        "分阶段：边界左闭右开，更新时刻的局用新规则、前一秒仍用旧规则": (
            rp_estimate.rule_for("2026-12-10 10:34:59", table) is old and rp_estimate.rule_for(boundary, table) is new
            and rp_estimate.rule_for("2026-12-10 10:35:01", table) is new),
        "分阶段：老局按旧公式+99，更新后第二局用新入场费与新前五奖励表+229": (
            a.formula == 99 and b.formula == 229 and a.phase == "31-old" and b.phase == "31-new"
            and a.rule_label == "第31赛季 · 旧公式" and b.rule_label == "第31赛季 · 更新后公式"
            and "采用规则：第31赛季 · 旧公式" in a.reason and "采用规则：第31赛季 · 更新后公式" in b.reason),
        "分阶段：总分锚点跨边界；新阶段冠军上限9先生效、剩余6给老阶段冠军（各用自己的阈值）": (
            (a.value, a.adjustment, a.confidence, a.status) == (105, 6, "medium", "residual_raised")
            and (b.value, b.adjustment, b.confidence, b.status) == (238, 9, "medium", "residual_raised")
            and before == [(old_game, None, None), (new_game, None, None)]),
        "分阶段：连续前五次数跨边界延续，奖励金额取各自阶段的表": (
            [streak[i][0] for i in range(1, 7)] == [1, 2, 3, 4, 5, 0] and [streak[i][1] for i in range(1, 7)] == [0, 10, 20, 300, 400, 0]),
    }


def optimization_checks():
    """自动审查的可选优化：推算缓存按库变更失效、超多局号参数、批量事务回滚/一次提交、数据库错误有日志。"""
    path = storage.DB_PATH.parent / "rp_estimate_cache.db"
    for suffix in ("", "-wal", "-shm"):
        try:
            (path.parent / (path.name + suffix)).unlink()
        except FileNotFoundError:
            pass
    ids, wildcard = build_fixture(path)
    rp_estimate.clear_estimate_cache()
    with closing(storage.connect(path)) as conn:
        stamp = storage.game_accounts.db_change_stamp(conn)
        with mock.patch.object(rp_estimate, "estimate_missing", wraps=rp_estimate.estimate_missing) as spy:
            one = rp_estimate.estimate_bundle_cached(conn)
            two = rp_estimate.estimate_bundle_cached(conn)
            pop_id = next(iter(two[0]))
            two[0].pop(pop_id)
            three = rp_estimate.estimate_bundle_cached(conn)
            hit_calls, hit_keys = spy.call_count, (len(one[0]), one[1], one[2], len(three[0]))
            storage.update_match(conn, ids[1], {"rp_delta": 82, "rp_source": "采纳推算", "edited": "rp_delta"})
            four = rp_estimate.estimate_bundle_cached(conn)
            miss_calls = spy.call_count
        cache_ok = (stamp is not None and hit_calls == 1 and hit_keys == (6, 0, 0, 6)
                    and miss_calls == 2 and ids[1] not in four[0] and len(four[0]) == 5 and four[1:] == (1, 82))

        many_ids = list(ids) + list(range(1000, 6000))
        where, params = storage._where(match_ids=many_ids)
        big_rows, big_total = storage.query_matches(conn, limit=50, match_ids=many_ids)
        checks = {"优化：相同数据库版本直接复用推算快照，返回值是拷贝；写库后立刻失效重算": cache_ok}
        checks["优化：5006个局号只占一个JSON参数，超过旧999变量上限仍查对6局"] = (
            "json_each" in where and len(params) == 1 and big_total == 6 and len(big_rows) == 6)

        conn.execute(f"CREATE TEMP TRIGGER rp_fail_second BEFORE UPDATE ON matches WHEN NEW.match_id = {int(ids[1])} BEGIN SELECT RAISE(ABORT, 'rollback-test'); END")
        raised = False
        try:
            storage.update_matches(conn, [(ids[0], {"damage": 111}), (ids[1], {"damage": 222})])
        except sqlite3.IntegrityError as e:
            raised = "rollback-test" in str(e)
        conn.execute("DROP TRIGGER rp_fail_second")
        rolled = (storage.get_match(conn, ids[0])["damage"], storage.get_match(conn, ids[1])["damage"])
        with mock.patch.object(storage.game_accounts, "invalidate_cache", wraps=storage.game_accounts.invalidate_cache) as invalid:
            storage.update_matches(conn, [(ids[0], {"damage": 111}), (ids[1], {"damage": 222})])
            invalid_calls = invalid.call_count
        checks["优化：批量更新第二局失败时第一局也回滚，数据保持500/500"] = raised and rolled == (500, 500)
        checks["优化：批量成功只清一次缓存，两局同时提交"] = invalid_calls == 1 and (
            storage.get_match(conn, ids[0])["damage"], storage.get_match(conn, ids[1])["damage"]) == (111, 222)
    with closing(storage.connect(path)) as conn:
        checks["优化：批量更新重开连接后仍读到两局的新值"] = (
            storage.get_match(conn, ids[0])["damage"], storage.get_match(conn, ids[1])["damage"]) == (111, 222)
    panel_app.app.config.update(DB=path, TESTING=True)
    client = panel_app.app.test_client()
    with mock.patch.object(rp_estimate, "estimate_bundle_cached", side_effect=sqlite3.OperationalError("test boom")):
        with unittest.TestCase().assertLogs("evo", level="ERROR") as caught:
            reply = client.get("/matches?range=all")
    page = reply.get_data(as_text=True)
    checks["优化：推算读取遇 sqlite 错误仍返回200显示实测，并写 ERROR 日志含异常"] = (
        reply.status_code == 200 and f'id="m{ids[0]}"' in page and 'class="banner-estimate"' not in page
        and any("推算缺失 RP 参考值失败" in line and "OperationalError: test boom" in line for line in caught.output))
    return checks


def main():
    checks = formula_checks()
    path = storage.DB_PATH.parent / "rp_estimate.db"
    for suffix in ("", "-wal", "-shm"):
        try:
            (path.parent / (path.name + suffix)).unlink()
        except FileNotFoundError:
            pass
    ids, wildcard = build_fixture(path)
    with closing(storage.connect(path)) as conn:
        before = {r["match_id"]: r["rp_delta"] for r in conn.execute("SELECT match_id,rp_delta FROM matches ORDER BY match_id")}
        estimates = rp_estimate.estimate_missing(conn)
        expected = {ids[0]: (-28, "high", "formula_hud_agree"), ids[1]: (82, "high", "formula_after_teammate_improved"),
                    ids[2]: (-39, "medium", "hud_raised_missing_stat"), ids[3]: (105, "medium", "residual_raised"),
                    ids[4]: (-43, "high", "formula_hud_agree"), ids[5]: (9, "medium", "residual_raised")}
        checks["推算：6个缺实测RP的排位局都有结果，非排位局不参与"] = set(estimates) == set(ids) and wildcard not in estimates
        checks["推算：公式/HUD/总分约束结果与手算一致，置信度正确"] = all(
            (estimates[mid].value, estimates[mid].confidence, estimates[mid].status) == exp for mid, exp in expected.items())
        checks["推算：纯读取不修改数据库里的 rp_delta"] = before == {r["match_id"]: r["rp_delta"] for r in conn.execute("SELECT match_id,rp_delta FROM matches ORDER BY match_id")}
        checks["推算：冠军额外分给到冠军、普通2分给到有淘汰数据的局"] = (
            estimates[ids[3]].value == 105 and estimates[ids[3]].adjustment == 6
            and estimates[ids[5]].value == 9 and estimates[ids[5]].adjustment == 2)
        checks["推算：理由写明公式/HUD/总分依据，带≈区分"] = (
            "第2名" in estimates[ids[1]].reason and "+82" in estimates[ids[1]].reason
            and "参与分" in estimates[ids[2]].reason and "高段位" in estimates[ids[3]].reason)
        # 不支持规则的日期不猜
        checks["推算：未配置规则的日期不出结果"] = rp_estimate.estimate_missing(conn, table={}) == {}
        subset, subset_total = storage.query_matches(conn, limit=1, offset=1, match_ids=(ids[0], ids[2]))
        checks["推算筛选：storage 按指定局号过滤时总数为筛选后的数量、分页仍按时间倒序"] = (
            subset_total == 2 and len(subset) == 1 and subset[0]["match_id"] == ids[0]
            and storage.match_index(conn, ids[0], match_ids=(ids[0], ids[2])) == 1
            and storage.query_matches(conn, match_ids=())[1] == 0)

    panel_app.app.config.update(DB=path, TESTING=True)
    client = panel_app.app.test_client()
    page = client.get("/matches?range=all").get_data(as_text=True)
    detail = client.get(f"/matches?range=all&open={ids[1]}&detail=1").get_data(as_text=True)
    wildcard_page = client.get(f"/matches?range=all&open={wildcard}").get_data(as_text=True)
    estimated_page = client.get("/matches?range=all&estimated=1").get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        after = {r["match_id"]: r["rp_delta"] for r in conn.execute("SELECT match_id,rp_delta FROM matches ORDER BY match_id")}
    checks["页面：显示缺RP提示条和带≈的推算标记，不只靠颜色"] = (
        "banner-estimate" in page and "有 6 局缺实测 RP" in page and "≈ −28" in page and "≈ +82" in page
        and page.count('class="rp-est rp-est-') >= 7 and "推算 · 中" in page and "不是实测" in page)
    checks["蓝框总览：未接受时显示待接受6局、推算合计+86；没有已接受合计"] = (
        "待接受 · 6 局" in page and "≈ +86 RP" in page and "待接受的推算合计" in page and "已接受 " not in page)
    checks["页面：校准行的缺实测差额能由≈推算合计解释时加说明，校准数值保持原样"] = (
        page.count('class="cal-est-note"') == 3 and "差额已由 ≈ 推算解释" in page
        and all(v in page for v in ("+54", "+66", "−34")))
    checks["页面：展开某局看到推算值、置信度、公式理由"] = all(x in detail for x in (
        "RP 推算参考", "≈ +82", "置信度：高", "队友后来把队伍名次提高到第2名", "不计入 RP 合计和统计"))
    checks["页面：其它查询参数/非排位局不串值，RP输入框仍为空"] = (
        "banner-estimate" in wildcard_page and "rp_delta" in detail and 'name="rp_delta" value=""' in detail
        and '<span class="rp-est-value">≈ 0</span>' not in wildcard_page.split('id="m' + str(wildcard) + '"')[-1][:1200])
    estimated_ids = [int(x) for x in re.findall(r'<tr id="m(\d+)"', estimated_page)]
    checks["只看推算：只列出6个有≈的排位缺分局（排除已实测、外卡和空值），勾选框已选中"] = (
        estimated_ids == sorted(ids, reverse=True) and '<tr id="m7"' not in estimated_page
        and 'name="estimated" value="1" checked' in estimated_page and "待接受 · 6 局" in estimated_page
        and "已选 0 局" in estimated_page and 'id="rp-pick-toggle"' in estimated_page)
    with closing(storage.connect(path)) as conn:
        storage.update_match(conn, ids[1], {"favorite": 1})
        storage.update_match(conn, wildcard, {"favorite": 1})
    fav_estimated = client.get("/matches?range=all&estimated=1&favorites=1").get_data(as_text=True)
    wrong_mode = client.get("/matches?range=all&estimated=1&mode=wildcard").get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        storage.update_match(conn, ids[1], {"favorite": 0})
        storage.update_match(conn, wildcard, {"favorite": 0})
    checks["只看推算：能与只看收藏/模式筛选叠加（只留既收藏又有≈的局，外卡＋推算为空）"] = (
        [int(x) for x in re.findall(r'<tr id="m(\d+)"', fav_estimated)] == [ids[1]]
        and "没有符合条件的对局" in wrong_mode and not re.search(r'<tr id="m\d+"', wrong_mode))
    css = panel_css()
    checks["页面：默认只显示干净的≈；接受推算按钮在、批量栏隐藏，本页6个≈各有待显勾选框"] = (
        'id="rp-pick-toggle" aria-pressed="false">接受推算</button>' in page
        and 'id="rp-batch-form" hidden' in page and 'id="rp-batch-form"' in page
        and page.count('<input type="checkbox" name="match_id"') == 6 and "全选本页 6 个 ≈" in page
        and "只选高置信" in page and "已选 0 局" in page and 'id="rp-batch-submit" disabled' in page
        and "采纳这个推算（高置信）" in detail)
    checks["页面：没进入选择模式时勾选框隐藏；进入后才显示，并用固定列宽对齐"] = all(part in css for part in (
        ".rp-pick input { display: none;", ".rp-batch-bar[hidden] { display: none; }",
        ".rp-picking .rp-pick input { display: inline-block; }", "grid-template-columns: 15px 78px;"))
    checks["蓝框：带可访问名称的忽略按钮，默认隐藏重新显示入口；两处 hidden 都用样式兜底"] = (
        'id="rp-estimate-banner"' in page and 'id="rp-banner-dismiss"' in page and ">忽略</button>" in page
        and 'aria-label="忽略并关闭推算提示"' in page and 'id="rp-banner-reopen" hidden>显示推算提示</button>' in page
        and ".banner-estimate[hidden], .rp-banner-reopen[hidden] { display: none; }" in css
        and "evo-rp-estimate-banner-off" in page)
    checks["页面：打开/刷新战绩页后数据库 rp_delta 仍全为空（未静默回填）"] = after == before

    # 选择采纳：只在玩家点按钮后写这一局；提交的值不信，由服务端重新推算
    token = panel_app.app.config["TOKEN"]
    next_url = f"/matches?range=all&open={ids[1]}"
    with closing(storage.connect(path)) as conn:
        before_accept = dict(storage.get_match(conn, ids[1]))
    reply = client.post(f"/matches/{ids[1]}/accept-rp-estimate", data={"token": token, "next": next_url, "rp_delta": "999"})
    with closing(storage.connect(path)) as conn:
        accepted = dict(storage.get_match(conn, ids[1]))
    changed = {k for k in accepted if accepted[k] != before_accept[k]}
    checks["采纳：POST带口令后只写这一局，防篡改重新推算 +82"] = (
        reply.status_code == 302 and reply.headers.get("Location") == next_url
        and (accepted["rp_delta"], accepted["rp_source"], accepted["edited"]) == (82, rp_estimate.ADOPTED_SOURCE, "rp_delta")
        and changed == {"rp_delta", "rp_source", "edited"})
    accepted_page = client.get(f"/matches?range=all&open={ids[1]}&detail=1").get_data(as_text=True)
    accepted_row = accepted_page.split(f'id="m{ids[1]}"', 1)[-1].split("<tr id=\"m", 1)[0]
    checks["采纳后：这一局显示正式 RP +82 和来源「采纳推算」，缺分提示 6→5 局"] = (
        accepted_page.count("banner-estimate") == 1 and "有 5 局缺实测 RP" in accepted_page
        and accepted_page.count('class="rp-est rp-est-high"') == page.count('class="rp-est rp-est-high"') - 1
        and "rp-est" not in accepted_row and "RP 来自采纳推算" in accepted_row
        and re.search(r'class="right num last rp-good">\s*\+82\s*</td>', accepted_row))
    checks["蓝框总览：接受后会更新为已接受1局/+82、待接受5局/合计+4"] = (
        "已接受 1 局，合计 +82 RP" in accepted_page and "待接受 · 5 局" in accepted_page
        and "≈ +4 RP" in accepted_page)
    estimated_after_one = client.get("/matches?range=all&estimated=1").get_data(as_text=True)
    checks["只看推算：接受一局后它从筛选结果消失，其余5个≈仍在"] = (
        [int(x) for x in re.findall(r'<tr id="m(\d+)"', estimated_after_one)] == sorted((int(x) for x in ids if x != ids[1]), reverse=True)
        and "待接受 · 5 局" in estimated_after_one and "全选本页 5 个 ≈" in estimated_after_one)
    again = client.post(f"/matches/{ids[1]}/accept-rp-estimate", data={"token": token, "next": next_url}, follow_redirects=True)
    checks["采纳：重复点击是幂等的，给提示并保持原值"] = (
        again.status_code == 200 and "已经采纳过推算 RP +82" in again.get_data(as_text=True)
        and dict(storage.get_match(storage.connect(path), ids[1]))["rp_delta"] == 82)
    no_token = client.post(f"/matches/{ids[0]}/accept-rp-estimate", data={"next": "/matches"})
    checks["采纳：没有面板口令的 POST 被拒绝（403），数据库不变"] = (
        no_token.status_code == 403 and dict(storage.get_match(storage.connect(path), ids[0]))["rp_delta"] is None)
    with closing(storage.connect(path)) as conn:
        storage.update_match(conn, ids[0], {"rp_delta": -28, "rp_source": "经验值页"})
    measured = client.post(f"/matches/{ids[0]}/accept-rp-estimate", data={"token": token, "next": "/matches"}, follow_redirects=True)
    checks["采纳：已有实测 RP 的局保持原值，提示没有采纳"] = (
        "已经有实测 RP −28" in measured.get_data(as_text=True)
        and dict(storage.get_match(storage.connect(path), ids[0]))["rp_delta"] == -28)
    wildcard_reply = client.post(f"/matches/{wildcard}/accept-rp-estimate", data={"token": token, "next": "/matches"}, follow_redirects=True)
    wildcard_row = dict(storage.get_match(storage.connect(path), wildcard))
    checks["采纳：非排位局保持为空并提示没有排位 RP"] = (
        "不是排位局，没有排位 RP" in wildcard_reply.get_data(as_text=True)
        and wildcard_row["rp_delta"] is None and wildcard_row["rp_source"] is None and not wildcard_row["edited"])

    # 批量选择：一次提交多个勾选的局，逐局仍是服务端快照值；混入已采纳/实测/非排位/无权限只跳过这些
    batch_ids = [ids[4], ids[5], ids[1], ids[0], wildcard]
    no_token = client.post("/matches/accept-rp-estimates", data={"match_id": [str(ids[2])]})
    invalid = client.post("/matches/accept-rp-estimates", data={"token": token, "match_id": ["abc"]})
    checks["批量采纳：无面板口令 403、非整数ID 400，均不写库"] = (
        no_token.status_code == 403 and invalid.status_code == 400
        and dict(storage.get_match(storage.connect(path), ids[2]))["rp_delta"] is None)
    before_batch = {mid: dict(storage.get_match(storage.connect(path), mid)) for mid in batch_ids}
    reply = client.post("/matches/accept-rp-estimates", data={"token": token, "next": "/matches?range=all", "match_id": [str(mid) for mid in batch_ids]})
    first_page = client.get("/matches?range=all").get_data(as_text=True)
    after_batch = {mid: dict(storage.get_match(storage.connect(path), mid)) for mid in batch_ids}
    checks["批量采纳：只写勾选且合格的高/中两局，原有值保持原样"] = (
        reply.status_code == 302 and reply.headers.get("Location") == "/matches?range=all"
        and (after_batch[ids[4]]["rp_delta"], after_batch[ids[4]]["rp_source"], after_batch[ids[4]]["edited"]) == (-43, rp_estimate.ADOPTED_SOURCE, "rp_delta")
        and (after_batch[ids[5]]["rp_delta"], after_batch[ids[5]]["rp_source"], after_batch[ids[5]]["edited"]) == (9, rp_estimate.ADOPTED_SOURCE, "rp_delta")
        and all(after_batch[mid] == before_batch[mid] for mid in (ids[1], ids[0], wildcard)))
    checks["批量采纳：结果提示给出局数、合计RP、高/中/低分布和跳过原因"] = (
        "已采纳 2 局推算 RP，合计 −34 RP（高 1 / 中 1 / 低 0），已计入 RP 合计" in first_page
        and "另有跳过：此前已采纳 1 局、已有实测 RP 1 局、非排位局 1 局" in first_page)
    # 在同一批数据上验证重复提交幂等（第一次成功后的页面已在上面单独检查）
    batch_page = client.post("/matches/accept-rp-estimates", data={"token": token, "next": "/matches?range=all", "match_id": [str(mid) for mid in batch_ids]}, follow_redirects=True).get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        repeated = {mid: dict(storage.get_match(conn, mid)) for mid in batch_ids}
    checks["批量采纳：再次提交同一批不重复写入；提示说明跳过此前已采纳3局/实测1局/非排位1局"] = (
        repeated == after_batch and "没有采纳任何局" in batch_page
        and "此前已采纳 3 局、已有实测 RP 1 局、非排位局 1 局" in batch_page)
    remaining = [mid for mid in ids if dict(storage.get_match(storage.connect(path), mid))["rp_delta"] is None]
    remaining_page = client.get("/matches?range=all").get_data(as_text=True)
    checks["批量采纳后：页面只剩未选择的2局≈、提示2局缺实测，已选局不再有勾选框"] = (
        remaining == [ids[2], ids[3]] and "有 2 局缺实测 RP" in remaining_page and "全选本页 2 个 ≈" in remaining_page
        and remaining_page.count('<input type="checkbox" name="match_id"') == 2)
    checks["蓝框总览：批量后更新为已接受3局/+48、待接受2局/合计+66"] = (
        "已接受 3 局，合计 +48 RP" in remaining_page and "待接受 · 2 局" in remaining_page
        and "≈ +66 RP" in remaining_page)
    last_reply = client.post("/matches/accept-rp-estimates", data={"token": token, "next": "/matches?range=all", "match_id": [str(mid) for mid in remaining]}, follow_redirects=True)
    final_page = last_reply.get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        adopted_count, adopted_total = rp_estimate.adopted_summary(conn)
    checks["蓝框总览：全部接受后仍显示已接受5局/+114，待接受提示消失，批量入口收起"] = (
        last_reply.status_code == 200 and adopted_count == 5 and adopted_total == 114
        and "已接受 5 局，合计 +114 RP" in final_page and "当前没有待接受的缺失 RP 推算" in final_page
        and "已接受 · 5 局" in final_page and "待接受 ·" not in final_page and "待接受的推算合计" not in final_page
        and 'id="rp-batch-form"' not in final_page and 'id="rp-pick-toggle"' not in final_page)
    final_estimated = client.get("/matches?range=all&estimated=1").get_data(as_text=True)
    checks["只看推算：全部接受/已实测后筛选结果为空，显示空状态；勾选状态保留，蓝条显示已接受汇总"] = (
        not re.search(r'<tr id="m\d+"', final_estimated) and "没有符合条件的对局" in final_estimated
        and 'name="estimated" value="1" checked' in final_estimated and "已接受 5 局，合计 +114 RP" in final_estimated
        and "待接受的推算合计" not in final_estimated)
    overshoot = client.get("/matches?range=all&estimated=1&page=2")
    checks["只看推算：筛选后页码超出新末页时回到有效页，不显示假的空末页"] = (
        overshoot.status_code == 302 and "estimated=1" in overshoot.headers.get("Location", "")
        and "page=1" in overshoot.headers.get("Location", "") and "page=2" not in overshoot.headers.get("Location", ""))
    checks.update(phase_checks())
    checks.update(optimization_checks())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
