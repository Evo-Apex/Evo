"""缺失排位 RP 的纯代码推算：计分公式单测 + 合成数据库 + 战绩页只读展示。"""

from contextlib import closing
import copy
from datetime import datetime, timedelta, timezone
from itertools import product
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


def tier_checks():
    """八个段位都走完整的连续缺分推算。先按公开计分表手算，再给推算器看两端大厅。"""
    checks = {}
    # 第 2 名一杀 = 120，第 4 名两次助攻、一次参与、连续前五 = 105，第 20 名 = 0。
    for tier, fee, start in (
        ("菜鸟", 0, 200), ("青铜", 10, 1600), ("白银", 20, 3600), ("黄金", 38, 7100),
        ("白金", 48, 9610), ("钻石", 65, 13900), ("大师", 90, 18200), ("Apex 猎杀者", 90, 36000),
    ):
        with closing(storage.connect(":memory:")) as conn:
            expected = [120 - fee, 105 - fee, -fee]
            storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "score": start, "rank_tier": tier})
            ids = [storage.insert_match(conn, {
                "mode": "ranked", "ended_at": f"2026-12-10 10:{i}0:00", "rank_tier": tier,
                "placement": p, "kills": k, "assists": a, "participation": part,
            }) for i, (p, k, a, part) in enumerate(((2, 1, 0, 0), (4, 0, 2, 1), (20, 0, 0, 0)), 1)]
            storage.save_lobby(conn, {"read_at": "2026-12-10 10:31:00", "score": start + sum(expected), "rank_tier": tier})
            out = rp_estimate.estimate_missing(conn)
            checks[f"段位：{tier} 连续缺三局，常规门票 {fee}，按大厅总分核对"] = (
                [out[i].value for i in ids if i in out] == expected)
    return checks


def account_checks():
    """“全部账号”应该是各账号单独推算的并集，不能把一个号的大厅或连前五借给另一个号。"""
    with closing(storage.connect(":memory:")) as conn:
        def game(owner, minute):
            return storage.insert_match(conn, {
                "mode": "ranked", "account_id": owner, "ended_at": f"2026-12-10 10:{minute}:00",
                "rank_tier": "白金", "placement": 2, "kills": 1, "assists": 0, "participation": 0,
            })

        first, other, last = game(1, 10), game(2, 20), game(1, 30)
        all_games = rp_estimate.estimate_missing(conn)
        checks = {"多账号：交替游玩时连续前五各算各的": (
            [all_games[i].value for i in (first, other, last)] == [72, 72, 82])}
        for owner, start, change in [(1, 10000, 154), (2, 11200, 75)]:
            storage.save_lobby(conn, {"account_id": owner, "read_at": "2026-12-10 10:00:00", "score": start})
            storage.save_lobby(conn, {"account_id": owner, "read_at": "2026-12-10 10:32:00", "score": start + change})
        union = rp_estimate.estimate_missing(conn, 1) | rp_estimate.estimate_missing(conn, 2)
        checks["多账号：重叠的大厅区间分开核对，全部账号与分别查看一致"] = (
            rp_estimate.estimate_missing(conn) == union and {i: e.value for i, e in union.items()} == {
                first: 72, other: 75, last: 82})
        unknown = game(None, 15)
        out = rp_estimate.estimate_missing(conn)
        checks["多账号：未归属记录不参与已有账号的总分和连前五"] = (
            out.get(unknown) is not None and out[unknown].value == 72 and "缺少前后总分" in out[unknown].reason
            and {i: e for i, e in out.items() if i != unknown} == union)
        return checks


def anchor_checks():
    """用真实的 readings 表走完整换算，战绩行可能缺段位或已被校准。"""
    season = rp_estimate.rules()["31"]
    with closing(storage.connect(":memory:")) as conn:
        rows = []

        def game(tier, division, progress, **match_rank):
            stamp = f"2026-12-10 10:{len(rows):02d}:00"
            mid = storage.insert_match(conn, {"ended_at": stamp, "mode": "ranked", **match_rank})
            storage.save_readings(conn, mid, "经验值页", {
                "rank_tier": tier, "rank_division": division, "rank_progress": progress,
            }, stamp)
            rows.append(dict(storage.get_match(conn, mid)))

        game("白金", "II", 104)
        game("白金", "II", 158, rank_tier="白金", rank_division="I", rank_progress=42)
        # docs/识别经验.md 记录的白银升段样例，按校正后的段数换算。
        game("白银", "IV", 461)
        game("白银", "III", 44)
        game("菜鸟", "IV", 0)
        game("白金", "II", None, rank_tier="白金", rank_division="II", rank_progress=55)
        game("未知", "II", 100, rank_tier="白金", rank_division="II", rank_progress=55)
        anchors = rp_estimate.build_anchors(conn, rows, season)[0]
        custom = rp_estimate.normalize_rules({"99": {
            "phases": season["phases"], "rank_starts": {"白金": {"II": 9000}},
        }})["99"]
        no_starts = rp_estimate.normalize_rules({"99": {"phases": season["phases"]}})["99"]
        checks = {
            "锚点：战绩行缺段位时仍使用经验值页": anchors.get(1) == 10104,
            "锚点：两处段位不一致时只用经验值页": anchors.get(2) == 10158,
            "锚点：白银 IV 461 加 83 升到 III 44": (anchors.get(3), anchors.get(4)) == (3461, 3544),
            "锚点：零基分和零进度有效": anchors.get(5) == 0,
            "锚点：未知段位或进度缺失不借用战绩行": 6 not in anchors and 7 not in anchors,
            "锚点：按赛季配置换算，未配置的小段跳过": (
                rp_estimate.build_anchors(conn, rows, custom) == [{1: 9104, 2: 9158}]),
            "锚点：旧规则没有基分表时不生成经验值页锚点": (
                rp_estimate.build_anchors(conn, rows, no_starts) == []),
        }
        storage.save_lobby(conn, {"read_at": rows[0]["ended_at"], "score": 10105})
        checks["锚点：同一位置以大厅为准，缺基分表不影响大厅"] = (
            rp_estimate.build_anchors(conn, rows, season)[0][1] == 10105
            and rp_estimate.build_anchors(conn, rows, no_starts) == [{1: 10105}])
        return checks


def interval_checks():
    """从经验值页读数到最终推算，无法对账的值不能交给玩家采纳。"""
    with closing(storage.connect(":memory:")) as conn:
        stamp = "2026-12-10 10:10:00"
        mid = storage.insert_match(conn, {
            "mode": "ranked", "ended_at": stamp, "rank_tier": "白金",
            "placement": 1, "kills": 1, "assists": 0, "participation": 0,
        })
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "score": 10000})

        def result(progress):
            storage.save_readings(conn, mid, "经验值页", {
                "rank_tier": "白金", "rank_division": "II", "rank_progress": progress,
            }, stamp)
            return rp_estimate.estimate_missing(conn).get(mid)

        # 公式 +99。只有一局缺分时，可以直接用总分差。超出公式解释能力时降低置信度。
        adjusted = result(105)
        extra, large = result(122), result(160)
        checks = {
            "对账：经验值页锚点使冠军从 +99 修正为 +105": (
                adjusted is not None and (adjusted.value, adjusted.adjustment) == (105, 6)),
            "对账：单局多 23 分超过冠军奖励上限，用前后总分差": (
                extra is not None and extra.value == 122 and extra.confidence != "high"),
            "对账：单局差额超过公式阈值，仍可按总分补齐并提示低置信": (
                large is not None and large.value == 160 and large.confidence == "low"),
            "对账：超过单局 RP 范围的差额不能硬填": result(700) is None,
        }
        result(105)
        quit_id = storage.insert_match(conn, {
            "mode": "ranked", "ended_at": "2026-12-10 10:20:00", "review_note": "开局就退出了",
        })
        checks["退出：没有结束锚点时不能认定未扣分"] = quit_id not in rp_estimate.estimate_missing(conn)
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:21:00", "score": 10105})
        confirmed = rp_estimate.estimate_missing(conn).get(quit_id)
        checks["退出：只有这一局缺 RP 且前后总分相同，才可推算为 0"] = (
            confirmed is not None and confirmed.value == 0)
        return checks


def apportioned(estimates, count, total):
    return (len(estimates) == count and sum(e.value for e in estimates.values()) == total
            and all(e.confidence == "low" and "分摊" in e.reason for e in estimates.values()))


def ambiguity_checks():
    """总分只能确定合计时，提供低置信近似值，不能把局号当作计分证据。"""
    with closing(storage.connect(":memory:")) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "score": 10000})
        ids = [storage.insert_match(conn, {
            "mode": "ranked", "ended_at": stamp, "placement": 2, "rank_tier": "白金",
            "kills": 1, "assists": 0, "participation": 0,
        }) for stamp in ("2026-12-10 10:10:00", "2026-12-10 10:20:00")]
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:21:00", "score": 10157})
        # 两局分别是 72、82，任意一局有 +3 高段位奖励都能对上 157。
        guesses = rp_estimate.estimate_missing(conn)
        checks = {"多局：额外 3 分两局都能拿到，只标低置信，整数分摊后合计精确": (
            apportioned(guesses, 2, 157) and sorted(e.adjustment for e in guesses.values()) == [1, 2])}
        storage.save_readings(conn, ids[0], "对局中", {"rp_at_death": 75}, "2026-12-10 10:10:00")
        out = rp_estimate.estimate_missing(conn)
        checks["多局：额外 3 分有 HUD 佐证时可以消除歧义"] = [out[i].value for i in ids] == [75, 82]
        conn.execute("DELETE FROM readings")
        conn.execute("UPDATE matches SET kills=2 WHERE match_id=?", (ids[1],))
        conn.execute("UPDATE lobby_readings SET score=10177 WHERE score=10157")
        checks["多局：击杀更多不等于拿到了高段位奖励"] = apportioned(rp_estimate.estimate_missing(conn), 2, 177)
        conn.execute("UPDATE matches SET kills=1 WHERE match_id=?", (ids[1],))
        conn.execute("UPDATE lobby_readings SET score=10160 WHERE score=10177")
        out = rp_estimate.estimate_missing(conn)
        checks["多局：额外 6 分正好用满两个上限时仍可分配"] = [out[i].value for i in ids] == [75, 85]
        conn.execute("UPDATE matches SET placement=8")
        conn.execute("UPDATE lobby_readings SET score=9969 WHERE score=10160")
        guesses = rp_estimate.estimate_missing(conn)
        checks["多局：减少 3 分也不能随意扣在第一局"] = (
            apportioned(guesses, 2, -31) and sorted(e.adjustment for e in guesses.values()) == [-2, -1])

    with closing(storage.connect(":memory:")) as conn:
        mid = storage.insert_match(conn, {
            "mode": "ranked", "ended_at": "2026-12-10 10:00:00", "placement": 1, "rank_tier": "白金",
            "kills": 8, "assists": 5,
        })
        est = rp_estimate.estimate_missing(conn)[mid]
        checks["置信度：只有冠军总结页，缺参与和总分核验时不能标高"] = (
            est.confidence == "low" and "参与" in est.reason)
        storage.update_match(conn, mid, {"participation": 0})
        checks["置信度：只有公式能算出的冠军不能标高"] = rp_estimate.estimate_missing(conn)[mid].confidence != "high"

    with closing(storage.connect(":memory:")) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-14 10:00:00", "score": 10000})
        mid = storage.insert_match(conn, {
            "mode": "ranked", "ended_at": "2026-12-17 10:10:00", "placement": 2, "rank_tier": "白金",
            "kills": 1, "assists": 0, "participation": 0,
        })
        storage.save_lobby(conn, {"read_at": "2026-12-17 10:11:00", "score": 10075})
        checks["赛段重置：旧大厅不能把新赛段的 +72 修正成 +75"] = rp_estimate.estimate_missing(conn)[mid].value == 72
        storage.save_lobby(conn, {"read_at": "2026-12-17 10:00:00", "score": 10000})
        checks["赛段重置：新赛段有自己的前后大厅时仍核对差额"] = rp_estimate.estimate_missing(conn)[mid].value == 75
    return checks


def hud_gap_checks():
    """总结页助攻可能多于计分助攻。若改用某一局 HUD 能单独对账，不把差额摊给冠军。"""
    with closing(storage.connect(":memory:")) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "score": 10000})
        first, winner = [storage.insert_match(conn, {
            "mode": "ranked", "ended_at": stamp, "placement": place, "rank_tier": "白金",
            "kills": 1, "assists": 1, "participation": 0,
        }) for stamp, place in (("2026-12-10 10:10:00", 4), ("2026-12-10 10:20:00", 1))]
        # 第四名按总结页 +39，按 HUD +23。冠军含连续前五 +131。
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:21:00", "score": 10154})
        guesses = rp_estimate.estimate_missing(conn)
        checks = {"多局：仅凭冠军身份不能把总分少的 16 分全扣给冠军": (
            apportioned(guesses, 2, 154) and all(-16 < e.adjustment < 0 for e in guesses.values()))}
        storage.save_readings(conn, first, "对局中", {"rp_at_death": 23}, "2026-12-10 10:10:00")
        out = rp_estimate.estimate_missing(conn)
        checks["多局：仅一局成盒 HUD 能解释差额时用该局 HUD，保持冠军公式"] = (
            first in out and winner in out and out[first].value == 23 and out[winner].value == 131
            and out[first].adjustment == -16 and out[first].confidence != "high" and "HUD" in out[first].reason)
        storage.save_readings(conn, winner, "对局中", {"rp_at_death": 115}, "2026-12-10 10:20:00")
        checks["多局：两个 HUD 都能解释负差额时只给低置信分摊"] = apportioned(rp_estimate.estimate_missing(conn), 2, 154)
        conn.execute("DELETE FROM readings")
        conn.execute("UPDATE lobby_readings SET score=10172 WHERE score=10154")
        checks["多局：小额奖励同样可能来自非冠军局，不把差额默认加给冠军"] = apportioned(rp_estimate.estimate_missing(conn), 2, 172)
    with closing(storage.connect(":memory:")) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:00:00", "score": 13600})
        # 两局第 12 名、一杀一助，公式各 -40。总分对上也无法证明 HUD 偏低的原因。
        ids = []
        for minute, hud, part in ((10, -50, 0), (20, -40, None)):
            stamp = f"2026-12-10 10:{minute}:00"
            mid = storage.insert_match(conn, {
                "mode": "ranked", "ended_at": stamp, "placement": 12, "rank_tier": "钻石",
                "kills": 1, "assists": 1, "participation": part,
            })
            storage.save_readings(conn, mid, "对局中", {"rp_at_death": hud}, stamp)
            ids.append(mid)
        storage.save_lobby(conn, {"read_at": "2026-12-10 10:21:00", "score": 13520})
        out = rp_estimate.estimate_missing(conn)
        checks["置信度：成盒分低于公式时不能断定队友提升名次"] = (
            out[ids[0]].confidence != "high" and "可能" in out[ids[0]].reason)
        checks["置信度：没读到参与次数时，成盒分碰巧等于公式也不能标高"] = (
            out[ids[1]].confidence != "high" and "参与" in out[ids[1]].reason)
    return checks


def placement_checks():
    """隔着已知局的两个空缺共享一个总差。没有单局战斗读数时仍然只是参考。"""
    rows = [{-8: -1, -6: -5, 0: -3}, {1: -2, 5: -7}, {0: -1, 2: -4, 8: -1}]
    # 对每个总差穷举全部可能组合，同时覆盖端点、内部空洞和负数。
    exhaustive = {}
    for path in product(*rows):
        weight = sum(row[v] for row, v in zip(rows, path))
        exhaustive[sum(path)] = max(weight, exhaustive.get(sum(path), float("-inf")))

    def same_best(total):
        path = rp_estimate._likely_scores(rows, total)
        if path is None:
            return total not in exhaustive
        return sum(path) == total and sum(row[v] for row, v in zip(rows, path)) == exhaustive[total]

    with closing(storage.connect(":memory:")) as conn:
        def game(minute, place, **fields):
            return storage.insert_match(conn, dict(mode="ranked", ended_at=f"2026-12-10 10:{minute:02d}:00",
                                                   rank_tier="白金", placement=place, **fields))

        def lobby(minute, score):
            storage.save_lobby(conn, {"read_at": f"2026-12-10 10:{minute:02d}:30", "score": score, "rank_tier": "白金"})

        lobby(0, 10000)
        first = game(1, 14)
        known = game(2, 7, rp_delta=35)
        last = game(3, 12)
        lobby(4, 9965)
        impossible = [game(5, 20), game(6, 20)]
        lobby(7, 9765)
        partial = [game(8, 14, kills=0), game(9, 12)]
        lobby(10, 9695)
        blend = [game(11, 13), game(12, 1)]
        lobby(13, 9964)
        long_gap = [game(minute, 20) for minute in range(14, 25)]
        lobby(25, 9436)
        changes = conn.total_changes
        pred = rp_estimate.estimate_missing(conn)
        legacy = copy.deepcopy(rp_estimate.rules())
        legacy["31"]["phases"][0].pop("placement_prior")
        old = rp_estimate.estimate_missing(conn, table=legacy)
        return {
            "离散分摊：动态规划与逐组穷举最优权重一致，区间内无解也能识别": (
                all(same_best(total) for total in range(-9, 16))),
            "离散分摊：旧配置没有概率参数仍能按原逻辑补齐": (
                [old[i].value for i in blend] == [-15, 284] and all("离散" not in old[i].reason for i in blend)),
            "离散分摊：折中权重使第13名和冠军从纯概率的−39、+308改为−23、+292": (
                [pred[i].value for i in blend] == [-23, 292] and all("离散" in pred[i].reason for i in blend)),
            "离散分摊：超出配置局数时沿用原分摊": (
                all(pred[i].value == -48 and "离散" not in pred[i].reason for i in long_gap)),
            "离散分摊：扣除中间已知局，白金第14、12名合计−70，按候选概率选取": (
                known not in pred and (pred[first].value, pred[last].value) == (-27, -43)
                and all("离散" in pred[i].reason and pred[i].confidence == "low" for i in (first, last))),
            "离散分摊：候选无解时沿用低置信分摊，合计不丢分": (
                apportioned({i: pred[i] for i in impossible}, 2, -200)
                and all("离散" not in pred[i].reason for i in impossible)),
            "离散分摊：已知零杀也属于有效线索，保留原来按已读数据的分摊": (
                all("离散" not in pred[i].reason for i in partial)
                and sum(pred[i].value for i in partial) == -70 and conn.total_changes == changes),
        }


def gap_fill_checks():
    """两次回大厅之间优先补齐合计，留住独立读数，不能把近似值冒充成实测。"""
    checks = {}
    with closing(storage.connect(":memory:")) as conn:
        def game(minute, **extra):
            row = dict(mode="ranked", ended_at=f"2026-12-10 10:{minute:02d}:00", rank_tier="白金")
            return storage.insert_match(conn, {**row, **extra})

        def lobby(minute, score):
            storage.save_lobby(conn, {"read_at": f"2026-12-10 10:{minute:02d}:30", "score": score, "rank_tier": "白金"})

        lobby(0, 10000)
        single = game(1)
        lobby(2, 9973)
        first = game(3, placement=20, kills=0, assists=0, participation=0)
        storage.save_readings(conn, first, "对局中", {"rp_at_death": -48}, "2026-12-10 10:03:00")
        known = game(4, rp_delta=33, rp_source="经验值页")
        legacy = game(5, mode=None, rp_delta=-20)
        other = game(6, mode="wildcard", rp_delta=300)
        second = game(7, placement=2, assists=1, participation=0)
        # -48 +33 -20 +112 = +77。最后一局缺击杀，优先让它承担差额。
        lobby(8, 10050)
        no_stats = [game(i) for i in (9, 10, 11)]
        lobby(12, 10039)
        pair = [game(13, placement=1, kills=2, assists=0, squad_kills=4),
                game(14, placement=12, kills=0, assists=0, participation=0)]
        # 小队总击杀 4，冠军漏读的参与暂按 2 计算。+143 和 -43。
        lobby(15, 10139)
        many = [game(i, placement=p) for i, p in zip(range(16, 21), (20, 8, 1, 5, 2))]
        lobby(21, 10412)
        unbounded = game(22)
        before = conn.total_changes
        pred = rp_estimate.estimate_missing(conn)
        checks["补齐：单局无名次和战斗数据仍有唯一差值"] = (
            single in pred and pred[single].value == -27 and "总分" in pred[single].reason)
        checks["补齐：实测与模式未定但有 RP 的局从总分扣除，外卡不参与"] = (
            not {known, legacy, other}.intersection(pred) and first in pred and second in pred
            and (pred[first].value, pred[second].value) == (-48, 112) and pred[second].confidence == "low")
        checks["补齐：三局只有总分时均摊负数，尾数差不超过一分"] = (
            all(i in pred for i in no_stats) and sorted(pred[i].value for i in no_stats) == [-4, -4, -3]
            and all("均摊" in pred[i].reason and pred[i].confidence == "low" for i in no_stats))
        checks["补齐：缺参与时可参考小队总击杀且不把推算当实测"] = (
            all(i in pred for i in pair) and [pred[i].value for i in pair] == [143, -43]
            and "小队" in pred[pair[0]].reason and pred[pair[0]].confidence == "low")
        checks["补齐：五局仅有名次也能对平，优先区分名次分"] = (
            all(i in pred for i in many) and sum(pred[i].value for i in many) == 273
            and pred[many[2]].value > pred[many[0]].value and all(pred[i].confidence == "low" for i in many))
        checks["补齐：无输入也没有结束总分时仍留空，计算本身不写库"] = (
            unbounded not in pred and conn.total_changes == before)
        storage.update_match(conn, many[0], {"rp_delta": -35, "rp_source": "采纳推算", "edited": "rp_delta"})
        later = rp_estimate.estimate_missing(conn)
        checks["补齐：采纳或修改一局后其余局吸收剩余差额"] = (
            many[0] not in later and all(i in later for i in many[1:]) and sum(later[i].value for i in many[1:]) == 308)

    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        missing = game(1, placement=19, kills=0, assists=0, participation=0)
        xp_id = game(2, rp_delta=73, rp_source="经验值页")
        storage.save_readings(conn, xp_id, "经验值页", {
            "rank_tier": "白金", "rank_division": "II", "rank_progress": 101,
        }, "2026-12-10 10:02:00")
        game(3, rp_delta=10)
        lobby(4, 10035)
        out = rp_estimate.estimate_missing(conn)
        checks["补齐：中间经验页与后面的已知得分矛盾时，两次大厅总差优先"] = (
            missing in out and out[missing].value == -48)

    with closing(storage.connect(":memory:")) as conn:
        # 漏读一局的击杀时，不要把另一局的特殊门票算到它头上。
        lobby(0, 18000)
        extra = game(1, rank_tier="大师", placement=20, kills=0, assists=0, participation=0)
        storage.save_readings(conn, extra, "对局中", {"rp_at_death": -135}, "2026-12-10 10:01:00")
        master = game(2, rank_tier="大师", placement=20, assists=0, participation=0)
        lobby(3, 17775)
        charged = rp_estimate.estimate_missing(conn)
        checks["分摊：大师加收一半门票的 HUD 线索只作用于对应局"] = (
            [charged[i].value for i in (extra, master)] == [-135, -90]
            and "入场费" in charged[extra].reason and charged[extra].confidence == "low")

    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        discount = game(1, placement=6, kills=0, assists=0, participation=0)
        storage.save_readings(conn, discount, "对局中", {"rp_at_death": -34}, "2026-12-10 10:01:00")
        last = game(2, placement=20, assists=0, participation=0)
        lobby(3, 9958)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：白金折扣门票的早期 HUD 还要按最终名次重算"] = (
            [out[i].value for i in (discount, last)] == [6, -48] and out[discount].confidence == "low")

    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        ids = [game(i, placement=p, rank_tier=None, kills=0, assists=0, participation=0)
               for i, p in enumerate((20, 1), 1)]
        lobby(3, 10029)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：段位漏读时仍保留两局之间的名次分差"] = (
            [out[i].value for i in ids] == [-48, 77] and all(e.confidence == "low" for e in out.values()))
    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        few = game(1, kills=0, assists=0, participation=0)
        many = game(2, kills=8, assists=3, participation=2)
        lobby(3, 10249)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：两局都缺名次时仍参考战斗数据"] = (
            out[few].value < out[many].value and out[few].value + out[many].value == 249
            and all(e.confidence == "low" and "均摊" not in e.reason for e in out.values()))
    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        # 两次冠军的战斗数据都漏了。+77 碰巧等于零杀夺冠的分数，不能把所有战斗分都给另一局。
        ids = [game(i, placement=1) for i in (1, 2)]
        for i, hud in enumerate((77, -48)):
            storage.save_readings(conn, ids[i], "对局中", {"rp_at_death": hud}, f"2026-12-10 10:0{i+1}:00")
        lobby(3, 10428)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：冠军缺战斗数据时，早期 HUD 恰好符合零杀公式也不能锁死该局"] = (
            [out[i].value for i in ids] == [209, 219] and all(e.confidence == "low" for e in out.values()))
    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        second = game(1, placement=2, participation=0, squad_kills=5)
        storage.save_readings(conn, second, "对局中", {"rp_at_death": 52}, "2026-12-10 10:01:00")
        last = game(2, placement=20, kills=0, assists=0, participation=0)
        lobby(3, 10104)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：有最终小队击杀，不能把成盒后的战斗分转给其他局"] = (
            [out[i].value for i in (second, last)] == [152, -48] and "小队" in out[second].reason)
    for total in (-400, -399, 1199, 1200):
        split = rp_estimate._apportion(total, {1: (599, 10), 2: (-199, 1)})
        checks[f"分摊：单局到达边界后把余数给其余局，合计 {total}"] = (
            sum(split.values()) == total and all(-200 <= x <= 600 for x in split.values()))
    checks["分摊：总分超过所有缺分局可容纳的范围时不出数"] = all(
        rp_estimate._apportion(total, {1: (0, 1), 2: (0, 1)}) is None for total in (-401, 1201))
    with closing(storage.connect(":memory:")) as conn:
        lobby(0, 10000)
        first = game(1, placement=20, kills=0, assists=0, participation=0)
        storage.save_readings(conn, first, "对局中", {"rp_at_death": -48}, "2026-12-10 10:01:00")
        game(2, placement=2, kills=1, assists=0, participation=0)
        game(3, placement=2, kills=1, assists=0, participation=0)
        lobby(4, 10109)
        out = rp_estimate.estimate_missing(conn)
        checks["分摊：同区间有多种分法，保留相符的 HUD 但不标成高置信"] = (
            out[first].value == -48 and out[first].confidence == "medium"
            and sum(v.value for v in out.values()) == 109 and "分摊" in out[first].reason)
    return checks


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
        ambiguous = rp_estimate.estimate_missing(conn, table=table)
        # 两局冠军的上限分别为 22、9，15 分不能唯一拆开。改为 6、9 后才有唯一分法。
        bounded = copy.deepcopy(table)
        bounded["31"]["phases"][0]["champion_residual_cap"] = 6
        estimates = rp_estimate.estimate_missing(conn, table=bounded)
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
    invalid_starts = copy.deepcopy(raw)
    invalid_starts["31"]["rank_starts"] = {"白金": [8500]}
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
        "赛季：段位基分表格式错误时拒绝加载": rejected(invalid_starts, "rank_starts"),
        "分阶段：边界左闭右开，更新时刻的局用新规则、前一秒仍用旧规则": (
            rp_estimate.rule_for("2026-12-10 10:34:59", table) is old and rp_estimate.rule_for(boundary, table) is new
            and rp_estimate.rule_for("2026-12-10 10:35:01", table) is new),
        "分阶段：老局按旧公式+99，更新后第二局用新入场费与新前五奖励表+229": (
            a.formula == 99 and b.formula == 229 and a.phase == "31-old" and b.phase == "31-new"
            and a.rule_label == "第31赛季 · 旧公式" and b.rule_label == "第31赛季 · 更新后公式"
            and "采用规则：第31赛季 · 旧公式" in a.reason and "采用规则：第31赛季 · 更新后公式" in b.reason),
        "分阶段：近似分摊仍使用每一局各自的计分阶段": (
            apportioned(ambiguous, 2, 343) and ambiguous[old_game].formula == 99 and ambiguous[new_game].formula == 229),
        "分阶段：总分锚点跨边界，额外 15 分恰好填满旧阶段 6 和新阶段 9 的上限": (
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
        expected = {ids[0]: (-28, "high", "formula_hud_agree"), ids[1]: (82, "medium", "formula_above_hud"),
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
        "RP 推算参考", "≈ +82", "置信度：中", "可能", "第2名", "不计入 RP 合计和统计"))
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
        and "采纳这个推算（中置信）" in detail)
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
        and accepted_page.count('class="rp-est rp-est-medium"') == page.count('class="rp-est rp-est-medium"') - 1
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
    with closing(storage.connect(path)) as conn:
        storage.save_lobby(conn, {"read_at": "2026-12-10 12:00:00", "score": 10190, "rank_tier": "白金"})
        partial = [storage.insert_match(conn, {
            "mode": "ranked", "ended_at": f"2026-12-10 12:0{minute}:00", "player_name": "Tester",
            "rank_tier": "白金", "placement": place,
        }) for minute, place in enumerate((20, 8, 2), 1)]
        storage.save_lobby(conn, {"read_at": "2026-12-10 12:04:00", "score": 10263, "rank_tier": "白金"})
    preview = client.get(f"/matches?range=all&open={partial[0]}&detail=1").get_data(as_text=True)
    with closing(storage.connect(path)) as conn:
        checks["页面：连续三局只有名次，差额提示与低置信推算同时显示，查看不入库"] = (
            "差额已由 ≈ 推算解释" in preview and "推算 · 低" in preview and "合计应为 +73 RP" in preview
            and "单局可能有偏差" in preview and preview.count('data-confidence="low"') == 3
            and all(storage.get_match(conn, i)["rp_delta"] is None for i in partial))
    reply = client.post("/matches/accept-rp-estimates", data={"token": token, "match_id": [str(i) for i in partial]})
    with closing(storage.connect(path)) as conn:
        rows = [storage.get_match(conn, i) for i in partial]
        checks["页面：确认后三局合计正好等于校准差额，未写入推算用的战斗数据"] = (
            reply.status_code == 302 and sum(r["rp_delta"] for r in rows) == 73
            and all(r["rp_source"] == rp_estimate.ADOPTED_SOURCE for r in rows)
            and all(r[f] is None for r in rows for f in ("kills", "assists", "participation"))
            and not rp_estimate.estimate_missing(conn))
    checks.update(tier_checks())
    checks.update(account_checks())
    checks.update(anchor_checks())
    checks.update(interval_checks())
    checks.update(ambiguity_checks())
    checks.update(hud_gap_checks())
    checks.update(gap_fill_checks())
    checks.update(placement_checks())
    checks.update(phase_checks())
    checks.update(optimization_checks())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
