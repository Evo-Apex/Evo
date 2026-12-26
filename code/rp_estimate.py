"""缺失排位 RP 的只读规则推算（战绩页里的 ≈ 参考值）。

只做本地、只读计算，不写 matches.rp_delta，不计入 RP 合计/统计/云同步。实测优先（原则 4）：
- 经验值页/大厅校准已给出的 rp_delta 原样使用，推算只补 rp_delta 为空的排位局；
- 规则表在 config/rp_rules.json，按赛季 → 连续生效阶段配置；一局按 ended_at 用它当时的公式，
  公式中途更新时旧局仍用旧公式、生效时刻起的新局用新公式；没有配置或不在任何阶段内的局不出推算值；
- 每条推算带置信度（high/medium/low）、公式基准值、HUD 读数和理由，界面用 ≈ 和“推算”标出。

算法（纯标准库，无 OCR、无网络）：
1. 官方公式：本局 RP = 名次分 + 击杀/助攻/参与分 + 连续前五奖励 − 参赛花费。
   经验值页的计分击杀/助攻优先（没有时用总结页）；参与算半个击杀；超过配置的次数后减半。
2. 成盒 HUD 是暂定值。略高于公式时参考 HUD，超过 hud_trust_gap 时视为可疑。
   HUD 低于公式时先取最终名次公式。两者不一致、缺参与次数或缺少前后总分时不标高置信。
3. 战绩页的段位总分锚点来自大厅读数和带段位/段内分的经验值页。每两个相邻锚点之间
   “中间各局 RP 之和 = 两个锚点的总分差”是硬约束；赛季重置（同一位置大厅分突变）分段处理。
4. 先核对公式、成盒读数与可解释的修正。仍有多种分法时，按逐局信息分摊剩余差额并标低置信。
   单局缺分直接用差值。只在两端总分已知时分摊，且不修改任何已有分数。

分阶段时，连续前五计数和总分锚点在同赛季跨阶段连续；每个阶段的公式、奖励表、入场费、阈值各自独立。

本模块不 import 识别/OCR 模块，面板和测试都能轻量导入。回归/回测见 tests/test_rp_estimate.py。
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import json
import math
from pathlib import Path
import threading

from paths import CONFIG_DIR
import seasons

RULES_FILE = CONFIG_DIR / "rp_rules.json"
CONFIDENCE_LABELS = {"high": "高", "medium": "中", "low": "低"}
ADOPTED_SOURCE = "采纳推算"  # 玩家在战绩页点“采纳”后写进 matches.rp_source 的来源，和自动推算/游戏实测区分
RP_RANGE = (-200, 600)  # 和 calibration.RP_RANGE 一致，避免引入识别模块
_RULES = None
_RULES_STAMP = None
_RULES_LOCK = threading.Lock()
_ESTIMATE_CACHE = {}
_ESTIMATE_LOCK = threading.Lock()
_ESTIMATE_MAX = 8


_PHASE_FIELDS = ("placement", "kill", "entry_fee", "top5_streak", "full_value_limit", "hud_trust_gap", "residual_cap")


def normalize_rules(raw):
    """规整每个赛季的段位基分和计分阶段；一个阶段配置不全、有空档或重叠都拒绝。

    兼容旧版“一个赛季直接是一段公式”的写法（当作该赛季唯一阶段），新配置推荐显式写 phases。
    阶段边界按 UTC 保存、比较时转本地时间；边界是左闭右开，公式更新时刻的那一局用新阶段。
    """
    if not isinstance(raw, dict):
        raise ValueError("rp_rules：seasons 必须是对象")
    out = {}
    for key, cfg in raw.items():
        key = str(key)
        if not isinstance(cfg, dict):
            raise ValueError(f"rp_rules：赛季 {key} 必须是对象")
        raw_phases = cfg.get("phases")
        legacy_flat = raw_phases is None
        if legacy_flat:  # 旧格式：cfg 自己就是唯一阶段
            raw_phases = [cfg]
        if not isinstance(raw_phases, list) or not raw_phases:
            raise ValueError(f"rp_rules：赛季 {key} 至少要有一个 phases 阶段")
        phases = []
        for i, p in enumerate(raw_phases, 1):
            if not isinstance(p, dict):
                raise ValueError(f"rp_rules：赛季 {key} 的第 {i} 个阶段必须是对象")
            missing = [f for f in _PHASE_FIELDS if f not in p]
            if missing or not p.get("start") or not p.get("end"):
                raise ValueError(f"rp_rules：赛季 {key} 的第 {i} 个阶段缺少 {', '.join(missing) or 'start/end'}")
            q = dict(p)
            q["id"] = str(q.get("id") or (key if legacy_flat else f"{key}.{i}"))
            q["label"] = str(q.get("label") or q["id"])
            if _local(q["start"]) >= _local(q["end"]):
                raise ValueError(f"rp_rules：{q['id']} 的 start 必须早于 end")
            phases.append(q)
        phases.sort(key=lambda q: _local(q["start"]))
        ids = [p["id"] for p in phases]
        if len(set(ids)) != len(ids):
            raise ValueError(f"rp_rules：赛季 {key} 的阶段 id 重复")
        for left, right in zip(phases, phases[1:]):
            if _local(left["end"]) > _local(right["start"]):
                raise ValueError(f"rp_rules：{left['id']} 与 {right['id']} 的生效时间重叠")
            if _local(left["end"]) < _local(right["start"]):
                raise ValueError(f"rp_rules：{left['id']} 与 {right['id']} 之间有空档，请用连续阶段覆盖（含不溯及的生效时刻）")
        starts = cfg.get("rank_starts", {})
        if not isinstance(starts, dict) or any(
            not isinstance(divisions, dict) or any(type(v) is not int or v < 0 for v in divisions.values())
            for divisions in starts.values()
        ):
            raise ValueError(f"rp_rules：赛季 {key} 的 rank_starts 应按段位、小段配置非负整数起点")
        split = seasons.SEASON_META.get(int(key), {}).get("split2_start") if key.isdecimal() else None
        out[key] = {
            "label": str(cfg.get("label") or f"第{key}赛季"),
            "start": phases[0]["start"], "end": phases[-1]["end"], "phases": phases,
            "rank_starts": starts,
            "split_local": datetime.fromtimestamp(split).strftime(seasons.STAMP) if split else None,
        }
    return out


def load_rules(path=None):
    data = json.loads(Path(path or RULES_FILE).read_text(encoding="utf-8"))
    return normalize_rules(data["seasons"])


def rules():
    """当前规则（按配置文件 mtime/大小失效）；配置写坏时抛错，由调用方决定回到无推算。"""
    global _RULES, _RULES_STAMP
    st = RULES_FILE.stat()
    stamp = (str(RULES_FILE), st.st_mtime_ns, st.st_size)
    with _RULES_LOCK:
        if _RULES is None or _RULES_STAMP != stamp:
            table = load_rules()  # 先成功解析再替换，热更新出错不会把旧缓存换成半成品
            _RULES, _RULES_STAMP = table, stamp
        return _RULES


def _local(utc_text):
    """"2026-11-03T18:00:00Z" → 电脑本地时间（和数据库里的 ended_at 同一写法）。"""
    return datetime.fromisoformat(utc_text.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def rule_for(stamp, table=None):
    """这一局（ended_at）当时生效的阶段规则；不在任何已配置阶段的有效期内返回 None。"""
    if not stamp:
        return None
    for season in (table if table is not None else rules()).values():
        for rule in season["phases"]:
            if _local(rule["start"]) <= stamp < _local(rule["end"]):
                return rule
    return None


@dataclass
class Estimate:
    match_id: int
    value: int | None
    confidence: str          # high / medium / low / none
    status: str              # formula_hud_agree / formula_above_hud / ...
    formula: int | None      # 按最终名次的基础公式值
    hud_at_death: int | None
    adjustment: int          # 总分约束归因到本局的修正（正=补，负=减）
    reason: str              # 给玩家看的中文依据（短）
    season: str              # 赛季编号，如 "31"
    ended_at: str = ""       # 这局结束时间（面板用来把推算和校准行窗口对应；不写库）
    phase: str = ""          # 当时生效的阶段 id，如 "31-original"
    rule_label: str = ""     # 阶段中文说明，写进推算依据
    account_id: int | None = None  # “全部账号”视图里只核对属于同一账号的校准行

    @property
    def confidence_label(self):
        return CONFIDENCE_LABELS.get(self.confidence, "")

    @property
    def signed(self):
        return "—" if self.value is None else f"{self.value:+d}"


def _has_column(conn, table, column):
    return column in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _select_dicts(conn, sql, params=()):
    """小查询 → dict 列表；不依赖调用方连接是否设置了 row_factory。"""
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _ranked_rows(conn, account_id=None):
    # 与 calibration._ranked 保持相同口径。模式未知但有 RP 的局只参与扣除已知得分。
    rows = _select_dicts(conn, """SELECT * FROM matches
        WHERE mode='ranked' OR (mode IS NULL AND rp_delta IS NOT NULL) ORDER BY ended_at, match_id""")
    if account_id is not None and rows and "account_id" in rows[0]:
        rows = [r for r in rows if r.get("account_id") == account_id]
    return rows


def adopted_summary(conn, account_id=None):
    """战绩页蓝条用：已经被玩家接受、当前仍记在“采纳推算”名下的局数和 RP 合计（只读）。

    手动改过的值保留原来源；若玩家后来把 RP 清空则不计。不同账号各算各的。
    """
    if _has_column(conn, "matches", "account_id"):
        rows = _select_dicts(conn, "SELECT rp_delta,account_id FROM matches WHERE rp_source=?", (ADOPTED_SOURCE,))
        if account_id is not None:
            rows = [r for r in rows if r.get("account_id") == account_id]
    else:
        rows = _select_dicts(conn, "SELECT rp_delta FROM matches WHERE rp_source=?", (ADOPTED_SOURCE,))
    values = [r["rp_delta"] for r in rows if r.get("rp_delta") is not None]
    return len(values), sum(values)


def _xp_features(conn):
    out = {}
    for mid, field, value in conn.execute("SELECT match_id,field,value FROM readings WHERE source='经验值页'"):
        if value is not None:
            out.setdefault(mid, {})[field] = value
    return out


def _hud_features(conn):
    """只取局内中间读数；最终 rp_delta 的 reading 不参与（那是实测，不是推算依据）。"""
    out = {}
    for mid, field, value in conn.execute("SELECT match_id,field,value FROM readings WHERE source='对局中' AND field IN ('rp_at_death','rp_before_win')"):
        if value is not None:
            out.setdefault(mid, {})[field] = value
    return out


def _stats(m, xp):
    x = xp.get(m["match_id"], {})
    k = x.get("kills") if x.get("kills") is not None else m.get("kills")
    a = x.get("assists") if x.get("assists") is not None else m.get("assists")
    part = m.get("participation")
    return k, a, part, part is not None


def streak_bonus_table(rows, rule):
    """match_id → (连续前五次数, 奖励分)。名次为空会中断连续计数。

    rule 可以是一段固定规则，也可以是 callable(match)→该局当时生效的阶段规则：
    赛季中途换公式时，连续次数继续累计，每一局的奖励金额取它自己阶段的 top5_streak 表。
    """
    out, streak = {}, 0
    for m in rows:
        active = rule(m) if callable(rule) else rule
        table = active["top5_streak"]
        p = m.get("placement")
        streak = streak + 1 if p is not None and p <= 5 else 0
        out[m["match_id"]] = (streak, table[min(streak, len(table) - 1)] if streak else 0)
    return out


def formula_delta(m, xp, bonus, rule, entry_fee=None):
    """按官方计分表和规则配置算最终名次的基准 RP 变化。输入不足返回 None（不猜）。"""
    p = m.get("placement")
    if p is None or not 1 <= p < len(rule["placement"]):
        return None
    k, a, part, _ = _stats(m, xp)
    if k is None or a is None:
        return None
    if entry_fee is None:
        tier = m.get("rank_tier")
        if tier not in rule["entry_fee"]:
            return None
        entry_fee = rule["entry_fee"][tier]
    return _points(p, k + a + 0.5 * (part or 0), bonus, entry_fee, rule)


def _points(p, units, bonus, entry_fee, rule):
    val = rule["kill"][p]
    limit = rule["full_value_limit"]
    combat = val * min(units, limit) + val * 0.5 * max(0.0, units - limit)
    total = rule["placement"][p] + combat + bonus - entry_fee
    return int(math.floor(total + 0.5))  # 0.5 分向上取整（实测 +175.5→+176、+269.5→+270）


def _score(xp, starts):
    """只用经验值页的读数和本赛季的小段起点换算总分。"""
    base = starts.get(xp.get("rank_tier"), {}).get(xp.get("rank_division"))
    progress = xp.get("rank_progress")
    if base is None or progress is None:
        return None
    return base + progress


def _lobby_rows(conn, account_id=None):
    owner = "account_id" if _has_column(conn, "lobby_readings", "account_id") else "NULL AS account_id"
    sql = f"SELECT reading_id,read_at,score,{owner} FROM lobby_readings WHERE score IS NOT NULL"
    params = ()
    if account_id is not None and owner == "account_id":
        sql += " AND account_id = ?"
        params = (account_id,)
    return _select_dicts(conn, sql + " ORDER BY read_at,reading_id", params)


def build_anchors(conn, rows, season, xp=None, account_id=None):
    """返回 {位置: 总分} 列表，每个元素一段（赛季分段重置会新开一段）。位置 i = 前 i 局之后。

    锚点取这个赛季全部连续阶段覆盖的有效期内的：大厅读数和经验值页读到的段位/段内分。
    同一位置大厅分变了且中间没有新局 → 视为分段重置，后半段从新分数起算。
    """
    xp = xp if xp is not None else _xp_features(conn)
    return _anchors(rows, season, xp, _lobby_rows(conn, account_id))


def _anchors(rows, season, xp, lobby):
    start, end = _local(season["start"]), _local(season["end"])
    # 计分阶段可以连续，赛段重置前后的总分不能相减，即使重置当时没回大厅。
    split = season.get("split_local")
    bounds = [start, split, end] if split and start < split < end else [start, end]
    stamps = [m["ended_at"] for m in rows]  # _ranked_rows 已按结束时间排序
    result = []
    for left, right in zip(bounds, bounds[1:]):
        segments = [{}]
        resets = []
        for r in lobby:
            if not left <= r["read_at"] < right:
                continue
            k = bisect_right(stamps, r["read_at"])
            if k in segments[-1] and segments[-1][k] != r["score"]:
                segments.append({})
                resets.append(k)
            segments[-1][k] = r["score"]
        halls = [sorted(s) for s in segments]
        for i, m in enumerate(rows, 1):
            if left <= m["ended_at"] < right:
                s = _score(xp.get(m["match_id"], {}), season["rank_starts"])
                if s is not None:
                    # 大厅和经验值页在相同位置时以大厅为准。重置前结束的那局归上一段。
                    segments[bisect_right(resets, i - 1)].setdefault(i, s)
        for anchors, hard in zip(segments, halls):
            if anchors:
                _prefer_lobbies(rows, anchors, hard)
                result.append(anchors)
    return result


def _prefer_lobbies(rows, anchors, halls):
    """中间经验值页把已知 RP 算成差额或导致无解时，回到这一对大厅的总差。"""
    if len(halls) < 2 or len(halls) == len(anchors):
        return
    keys = sorted(anchors)
    for left, right in zip(halls, halls[1:]):
        sub = keys[bisect_right(keys, left) - 1:bisect_right(keys, right)]
        if len(sub) == 2:
            continue
        for a, b in zip(sub, sub[1:]):
            scores = [m.get("rp_delta") for m in rows[a:b]]
            missing = scores.count(None)
            gap = anchors[b] - anchors[a] - sum(v for v in scores if v is not None)
            if not RP_RANGE[0] * missing <= gap <= RP_RANGE[1] * missing:
                for pos in sub[1:-1]:
                    del anchors[pos]
                break


def _explain(status, base, atd, value, adjustment, placement):
    def sg(x):
        return "—" if x is None else f"{x:+d}"
    if status == "early_quit_zero":
        return "开局退出，区间仅缺这一局，前后总分核对为 0。"
    if status == "hud_only_missing_placement":
        return f"公式所需数据不全，参考成盒时的 HUD {sg(atd)}。"
    if status == "hud_raised_missing_stat":
        return f"成盒时 HUD {sg(atd)} 比基础公式 {sg(base)} 高 {atd - base} 分，可能含漏记的参与分或奖励，暂取 HUD。"
    if status == "formula_above_hud":
        return f"成盒时 HUD {sg(atd)} 低于最终第{placement}名的公式值 {sg(base)}。可能是队友提升了名次，也可能是计分数据有差异。"
    if status == "formula_hud_agree":
        return f"第{placement}名按计分公式为 {sg(base)}，与成盒时 HUD 一致。"
    if status == "formula_hud_suspicious":
        return f"成盒时 HUD {sg(atd)} 明显高于最终名次公式 {sg(base)}，可能是被复活前的旧读数，暂取公式值。"
    if status == "formula_champion_pre_win_only":
        return f"冠军按最终名次公式为 {sg(base)}，夺冠前的 HUD 不能当作结算分。"
    if status == "formula_no_hud":
        return f"按第{placement}名公式为 {sg(base)}，没有局内 HUD。"
    if status == "residual_raised":
        return (f"按区间总分将 {sg(value - adjustment)} 修正 {sg(adjustment)}，推算 {sg(value)}。"
                "差额可能来自高段位淘汰奖励、参与分或入场费变化。")
    if status == "hud_reconciled":
        return f"公式为 {sg(base)}，比成盒 HUD 多 {-adjustment} 分。改用这局 HUD {sg(atd)} 后，区间合计与总分差相符。"
    if status == "residual_lowered":
        return f"区间仅缺这一局，按前后总分差修正 {sg(adjustment)}，推算 {sg(value)}。"
    if status == "residual_suspicious":
        return f"成盒时 HUD {sg(atd)} 与公式 {sg(base)} 差距较大。按区间总分推算为 {sg(value)}，置信度低。"
    return f"按规则与总分锚点推算为 {sg(value)}。"


def _correction_limit(md):
    """估算一局通常能解释多少正差额，不用这个经验阈值否决两端的实测总分。"""
    rule, p = md["rule"], md["p"]
    price = rule["kill"][p] if p is not None and 1 <= p < len(rule["kill"]) else 0
    if md["suspicious"]:
        return rule["residual_cap"]
    if p == 1:
        return rule.get("champion_residual_cap", price)
    if not md["part_recorded"] or (md["atd"] is not None and md["base"] is not None and md["atd"] < md["base"]):
        return price // 2
    k, a, _ = md["stats"]
    events = (k or 0) + (a or 0)
    return max(2, round(price * 0.15 * events)) if events else 0


def _reconcile(ids, required, values, meta):
    """先沿用有明确依据的修正，返回还需要近似分摊的局号。"""
    if any(values[i] is None for i in ids):
        return ids
    residual = required - sum(values[i] for i in ids)
    if not residual:
        return []
    if residual > 0 and any(meta[i]["team"] is not None and not meta[i]["part_recorded"] for i in ids):
        return ids  # 漏读参与时，先利用小队击杀，不按冠军额外奖励归因
    caps = {i: meta[i]["rule"]["residual_cap"] for i in ids}
    if abs(residual) > max(caps.values()):
        return ids
    if residual < 0:
        matches = [i for i in ids if meta[i]["atd"] == values[i] + residual]
        candidates = matches or ids
        if len(candidates) != 1 or -residual > caps[candidates[0]]:
            return ids
        i = candidates[0]
        values[i] += residual
        meta[i].update(adj=residual, status="hud_reconciled" if matches else "residual_lowered",
                       conf="medium" if abs(residual) <= 12 else "low")
        return []
    limits = {i: min(_correction_limit(meta[i]), caps[i]) for i in ids}
    total = sum(limits.values())
    if residual > total:
        return ids
    pending = []
    for i, limit in limits.items():
        least = max(0, residual - (total - limit))
        most = min(residual, limit)
        if least != most:
            pending.append(i)
        elif least:
            values[i] += least
            meta[i].update(adj=least, status="residual_raised",
                           conf="low" if meta[i]["suspicious"] or least > 12 else "medium")
    return pending


def _apportion(total, guesses):
    """按不确定程度分摊差额。先按比例取整，再按余数补尾差，触及单局边界后重新分配。"""
    lo, hi = RP_RANGE
    if not lo * len(guesses) <= total <= hi * len(guesses):
        return None
    result = {i: min(hi, max(lo, v)) for i, (v, _) in guesses.items()}
    diff = total - sum(result.values())
    if not diff:
        return result
    sign, limit = (1, hi) if diff > 0 else (-1, lo)
    left = abs(diff)
    while left:
        active = [i for i in result if result[i] != limit]
        denom = sum(guesses[i][1] for i in active)
        parts = {i: divmod(left * guesses[i][1], denom) for i in active}
        for i, (amount, _) in parts.items():
            take = min(amount, abs(limit - result[i]))
            result[i] += sign * take
            left -= take
        for i in sorted(active, key=lambda i: parts[i][1], reverse=True):
            if not left:
                break
            if result[i] != limit:
                result[i] += sign
                left -= 1
    return result


def _fee_shift(md, units):
    """用成盒分和可能的成盒名次核对特殊入场费。多种费用都能解释时保留常规费用。"""
    rule, fee, hud = md["rule"], md["fee"], md["atd"]
    rates = rule.get("entry_fee_adjustments", ())
    if not rates or not fee:
        return 0
    shifts = {(fee * (100 + rate) + 50) // 100 - fee for rate in (0, *rates)}
    possible = set()
    for place in range(md["p"], len(rule["placement"])):
        score = _points(place, units, md["bonus"] if place <= 5 else 0, fee, rule)
        if score - hud in shifts:
            possible.add(score - hud)
    if len(possible) == 1:
        return possible.pop()
    # 成盒分甚至低于常规门票能解释的最低值，可能有加收且战斗数据不全。
    if -fee - max(shifts) <= hud < -fee:
        return max(shifts)
    return 0


def _rough_score(md, initial):
    """估计分摊起点和不确定程度。缺一项的影响随该名次的击杀分值变化，不补写战斗数据。"""
    p, rule, hud = md["p"], md["rule"], md["atd"]
    k, a, part = md["stats"]
    if md["status"] == "early_quit_zero":
        return 0, 1, "开局退出，暂以 0 为参考"
    fee, bonus = md["fee"], md["bonus"]
    units = (k or 0) + (a or 0) + (part or 0) / 2
    if not p or not 1 <= p < len(rule["placement"]):
        if fee is not None and any(s is not None for s in md["stats"]):
            # 不指定一个虚构名次。用所有名次的参考分及跨度，保留战斗数据带来的差异。
            scores = [_points(place, units, 0, fee, rule) for place in range(1, len(rule["placement"]))]
            weight = max(50, round(((max(scores) - min(scores)) / len(scores)) ** 2))
            if hud is not None:
                return hud, weight // 2, "名次缺失，参考成盒 HUD 和战斗数据"
            return round(sum(scores) / len(scores)), weight, "名次缺失，参考已读战斗数据在各名次的平均分"
        if hud is not None:
            return hud, 64, "名次缺失，参考成盒 HUD"
        return 0, 100, "没有可用的名次或单局分数"
    if fee is None:
        if hud is not None:
            return hud, 64, "段位缺失，参考成盒 HUD"
        # 多局缺段位时以各局的毛分保留分差，入场费留待总分一起扣除。
        return _points(p, units, bonus, 0, rule), 100, f"段位缺失，参考第{p}名和已读战斗数据"
    missing = [name for name, n in zip(("击杀", "助攻", "参与"), (k, a, part)) if n is None]
    if missing:
        team = md["team"]
        known = (k or 0) + (a or 0) + (part or 0)
        unit_weight = (k is None) + (a is None) + 0.5 * (part is None)
        # 小队总击杀扣除已知次数。没有小队数时，每项取平均一次的线性近似，第一名约两次，末名为零。
        has_team = team is not None and team >= known
        if has_team:
            units += (team - known) * unit_weight / len(missing)
            value = _points(p, units, bonus, fee, rule)
            weight, basis = 4, "参考小队总击杀"
        else:
            last = len(rule["placement"]) - 1
            count = 2 * (last - p) / (last - 1)
            value = _points(p, units + count * unit_weight, bonus, fee, rule)
            # 同一项漏读带来的分数方差正比于每次分值的平方。以有统计、无 HUD 的局为 4。
            weight = max(4, round(rule["kill"][p] ** 2 * unit_weight / 8))
            basis = f"参考第{p}名和已读战斗数据"
        basis = f"缺{'、'.join(missing)}，{basis}"
        # 冠军的成盒分尚未结算。击杀和助攻都没读到时，早期 HUD 也不能证明是零杀零助。
        if p == 1 or (not has_team and k is None and a is None):
            if not has_team and hud is not None and hud > value:
                return hud, weight, f"缺{'、'.join(missing)}，成盒 HUD 仅作分摊起点"
            return value, weight, basis
    else:
        value, weight, basis = initial, 4, f"参考第{p}名的公式分"
    if hud is None or md["suspicious"]:
        return value, weight, basis
    minimum = _points(p, units, bonus, fee, rule)
    if hud == minimum:
        return hud, 2, "成盒 HUD 与已读数据相符"
    if a and hud == _points(p, units - 1, bonus, fee, rule):
        return hud, 2, "成盒 HUD 与少计一次助攻相符"
    if hud >= minimum:
        return hud, 2 if hud >= value else max(4, weight // 2), "参考成盒 HUD"
    shift = _fee_shift(md, units)
    if shift:
        return max(hud, value - shift), weight, f"成盒 HUD 提示入场费可能变动 {shift:+d} RP"
    return value, weight, basis


@lru_cache(maxsize=128)
def _combat_weights(mean, paces, limit):
    """估计战斗次数的分布。每次事件按 1/3 参与、2/3 击杀或助攻折成一个或两个半单位。"""
    mass = [0.0] * (limit + 1)
    for pace in paces:
        rate = mean * pace
        # 复合泊松递推，同一名次混合不同战斗节奏。权重只比较同一局，无需归一化。
        prev, current = 0.0, math.exp(-rate)
        mass[0] += current
        for n in range(1, limit + 1):
            prev, current = current, rate * (current + 4 * prev) / (3 * n)
            mass[n] += current
    return tuple(mass)


def _placement_scores(md, reference):
    """先合并相同 RP 的概率，再按与原分摊的距离降权，用对数避免多局连乘下溢。"""
    rule, tier, p, fee = md["rule"], md["tier"], md["p"], md["fee"]
    prior = rule["placement_prior"]
    # 每淘汰一队，存活的队伍平分这轮期望战斗机会。
    mean = prior["base_events"] + prior["events_per_squad"] * sum(1 / i for i in range(p, len(rule["placement"]) - 1))
    weights = _combat_weights(mean, tuple(prior["paces"]), prior["max_half_units"])
    fees = []
    for rate in rule.get("entry_fee_adjustments", ()):
        if tier in prior["discount_tiers" if rate < 0 else "surcharge_tiers"]:
            fees.append(((fee * (100 + rate) + 50) // 100, prior["fee_probability"]))
    fees.append((fee, 1 - len(fees) * prior["fee_probability"]))
    rates = prior["bonus_percent"].get(tier, ())
    scores = {}
    for half, weight in enumerate(weights):
        events = min(half // 2, rule["full_value_limit"])
        chance = 1 - (1 - prior["bonus_probability"]) ** events if rates else 0
        bonuses = [(0, 1 - chance)]
        if chance:
            bonuses.extend((r, chance / len(rates)) for r in rates)
        for rate, prob in bonuses:
            extra = rule["kill"][p] * rate / 100
            for cost, share in fees:
                score = _points(p, half / 2, md["bonus"] + extra, cost, rule)
                if RP_RANGE[0] <= score <= RP_RANGE[1]:
                    scores[score] = scores.get(score, 0) + weight * prob * share
    # 参考分只用于排序。偏离一次击杀分保留约 61% 权重，两次保留约 14%。
    scale = rule["kill"][p]
    return {s: math.log(w) - 0.5 * ((s - reference) / scale) ** 2 for s, w in scores.items() if w > 0}


def _likely_scores(rows, total):
    """每个小计仅保留对数权重之和最大的组合，最后一局直接查所缺分数。"""
    if not all(rows):
        return None
    low, high = sum(map(min, rows)), sum(map(max, rows))
    if not low <= total <= high:
        return None
    best = {0: (0.0, ())}
    for row in rows[:-1]:
        low -= min(row)
        high -= max(row)
        next_best = {}
        for subtotal, (weight, path) in best.items():
            for value, log_weight in row.items():
                score = subtotal + value
                if total - high <= score <= total - low:
                    new = weight + log_weight
                    if score not in next_best or new > next_best[score][0]:
                        next_best[score] = (new, (*path, value))
        best = next_best
    choices = ((weight + rows[-1][total - s], (*path, total - s))
               for s, (weight, path) in best.items() if total - s in rows[-1])
    return max(choices, default=(0, None))[1]


def _placement_split(reference, total, meta):
    """仅在缺分局都只剩名次时使用通用概率，已读到的战斗数据和 HUD 优先。"""
    if len(reference) < 2:
        return None
    for i in reference:
        md = meta[i]
        prior = md["rule"].get("placement_prior")
        p = md["p"]
        if (not prior or len(reference) > prior["max_games"] or md["fee"] is None or md["atd"] is not None
                or md["team"] is not None or any(v is not None for v in md["stats"])
                or not p or not 1 <= p < len(md["rule"]["placement"]) or not md["rule"]["kill"][p]):
            return None
    rows = [_placement_scores(meta[i], value) for i, value in reference.items()]
    scores = _likely_scores(rows, total)
    return dict(zip(reference, scores)) if scores else None


def _fill_gap(ids, required, values, meta):
    """把没有唯一分法的区间补到指定总分。超出物理范围时整段放弃，不提供部分对账结果。"""
    if len(ids) == 1 and required == 0 and meta[ids[0]]["status"] == "early_quit_zero":
        values[ids[0]] = 0
    pending = _reconcile(ids, required, values, meta)
    if pending:
        guesses = {i: _rough_score(meta[i], values[i]) for i in pending}
        # 公式、成盒分、完整统计三者一致的局先保持原值。若其余局填不下，才一起分摊。
        flexible = {i for i in pending if not (meta[i]["status"] == "formula_hud_agree" and meta[i]["part_recorded"])}
        rest = required - sum(values[i] for i in ids if i not in flexible)
        if not flexible or not RP_RANGE[0] * len(flexible) <= rest <= RP_RANGE[1] * len(flexible):
            flexible = set(pending)
            rest = required - sum(values[i] for i in ids if i not in flexible)
        reference = _apportion(rest, {i: (v, w) for i, (v, w, _) in guesses.items() if i in flexible})
        if reference is None:
            return False
        discrete = _placement_split(reference, rest, meta)
        split = discrete or reference
        for i in ids:
            if i not in split and meta[i]["conf"] == "high":
                meta[i]["conf"] = "medium"
                meta[i]["reason"] = "成盒 HUD 与公式相符，保留该值。同区间其他局需要分摊，单局仍有偏差的可能。"
        even = len(split) > 1 and all(meta[i]["status"] == "unresolved_missing_inputs" and meta[i]["p"] is None
                                     and all(s is None for s in meta[i]["stats"]) for i in split)
        for i, value in split.items():
            before, _, basis = guesses[i]
            if len(ids) == 1:
                reason = f"区间只缺这一局，前后总分扣除已知 RP 后剩 {value:+d}。"
                status = "anchor_difference"
            else:
                if discrete:
                    basis = f"第{meta[i]['p']}名，结合名次和战斗次数的通用概率，从离散候选中优先选接近参考分的组合"
                method = "均摊" if even else "分摊"
                reason = (f"区间缺 {len(ids)} 局，合计应为 {required:+d} RP。{basis}，"
                          f"按总分差{method}为 {value:+d}。合计已对齐，单局可能有偏差。")
                status = "approx_split"
            meta[i].update(conf="low", status=status, adj=value - before, reason=reason)
            values[i] = value
    return all(RP_RANGE[0] <= values[i] <= RP_RANGE[1] for i in ids)


def estimate_missing(conn, account_id=None, table=None):
    """返回所有 rp_delta 为空的排位局的只读推算 {match_id: Estimate}。不执行任何写库。"""
    table = table if table is not None else rules()
    games, lobby = _ranked_rows(conn, account_id), _lobby_rows(conn, account_id)
    owners = {r["account_id"] for rows in (games, lobby) for r in rows if r.get("account_id") is not None}
    # 单账号下，早期未归属的大厅也可核对该账号。多账号时不能把空账号当通配符。
    sole = next(iter(owners)) if len(owners) == 1 else None
    groups, lobbies = {}, {}
    for m in games:
        groups.setdefault(m.get("account_id") or sole, []).append(m)
    for r in lobby:
        lobbies.setdefault(r["account_id"] or sole, []).append(r)
    xp, hud = _xp_features(conn), _hud_features(conn)
    out = {}
    for owner, rows in groups.items():
        out.update(_estimate_account(owner, rows, lobbies.get(owner, ()), table, xp, hud))
    return out


def _estimate_account(account_id, all_rows, lobby, table, xp, hud):
    """按同一账号的时间线计算。局号在库中唯一，经验值页和 HUD 可共用索引。"""
    out = {}
    # 每个赛季按完整阶段列表算：每局取 ended_at 当时有效的公式，连续前五和总分锚点跨阶段连续。
    # 没有配置的赛季直接跳过（保持“—”，不改实测）。
    for key, season in table.items():
        rows, rule_by_mid = [], {}
        spans = [(_local(p["start"]), _local(p["end"]), p) for p in season["phases"]]
        for m in all_rows:
            stamp = m.get("ended_at") or ""
            for start, end, phase in spans:
                if stamp and start <= stamp < end:
                    rows.append(m)
                    rule_by_mid[m["match_id"]] = phase
                    break
        if not rows:
            continue
        bonus = streak_bonus_table(rows, lambda m: rule_by_mid[m["match_id"]])
        observed = {m["match_id"]: m.get("rp_delta") for m in rows}
        unknown = {mid for mid, v in observed.items() if v is None}
        if not unknown:
            continue
        initial, meta = {}, {}
        for m in rows:
            mid = m["match_id"]
            if mid not in unknown:
                continue
            rule = rule_by_mid[mid]
            base = formula_delta(m, xp, bonus[mid][1], rule)
            atd = hud.get(mid, {}).get("rp_at_death")
            note = m.get("review_note") or ""
            suspicious = False
            if "开局就退出了" in note and m.get("placement") is None:
                val, status, conf = None, "early_quit_zero", "high"  # 只有前后总分能单独证明时才填 0
            elif base is None:
                if atd is not None:
                    val, status, conf = atd, "hud_only_missing_placement", "medium"
                else:
                    val, status, conf = None, "unresolved_missing_inputs", "none"
            elif atd is not None and atd > base:
                if atd - base <= rule["hud_trust_gap"]:
                    val, status, conf = atd, "hud_raised_missing_stat", "medium"
                else:
                    val, status, conf, suspicious = base, "formula_hud_suspicious", "low", True
            elif atd is not None and atd < base:
                val, status, conf = base, "formula_above_hud", "medium"
            elif atd is not None:
                val, status, conf = base, "formula_hud_agree", "high"
            elif m.get("placement") == 1:
                val, status, conf = base, "formula_champion_pre_win_only", "medium"
            else:
                val, status, conf = base, "formula_no_hud", "medium"
            initial[mid] = val
            k, a, part, part_recorded = _stats(m, xp)
            meta[mid] = dict(base=base, atd=atd, conf=conf, status=status, suspicious=suspicious,
                             part_recorded=part_recorded, stats=(k, a, part), p=m.get("placement"), adj=0,
                             rule=rule, team=m.get("squad_kills"), bonus=bonus[mid][1],
                             tier=m.get("rank_tier"), fee=rule["entry_fee"].get(m.get("rank_tier")))
        finals = dict(initial)
        unresolved, checked = set(), set()
        for anchors in _anchors(rows, season, xp, lobby):
            positions = sorted(anchors)
            for a, b in zip(positions, positions[1:]):
                group = [m["match_id"] for m in rows[a:b]]
                missing = [i for i in group if i in unknown]
                if not missing:
                    continue
                required = anchors[b] - anchors[a] - sum(observed[i] for i in group if i not in unknown)
                if _fill_gap(missing, required, finals, meta):
                    checked.update(missing)
                else:
                    unresolved.update(missing)
        for m in rows:
            mid = m["match_id"]
            if mid not in unknown or mid in unresolved:
                continue
            md = meta[mid]
            value = finals[mid]
            if value is None:
                continue
            # 被复活旧 HUD 的大修正单独起名，便于 UI/排查理解
            status = md["status"]
            if status == "residual_raised" and md["suspicious"]:
                status = "residual_suspicious"
            conf = md["conf"]
            if not RP_RANGE[0] <= value <= RP_RANGE[1]:
                continue
            reason = md.get("reason") or _explain(status, md["base"], md["atd"], value, md["adj"], md["p"])
            if not md["part_recorded"] and md["base"] is not None and "reason" not in md:
                conf = "medium" if mid in checked and conf != "low" else "low"
                reason += "参与次数缺失，基础公式未计参与分。"
            if mid not in checked:
                conf = "medium" if conf == "high" else "low"
                reason += "缺少前后总分核对。"
            active = md["rule"]
            reason = f"{reason} 采用规则：{active['label']}。"
            out[mid] = Estimate(match_id=mid, value=value, confidence=conf, status=status, formula=md["base"],
                                hud_at_death=md["atd"], adjustment=md["adj"], reason=reason, season=str(key),
                                ended_at=m.get("ended_at") or "", phase=active["id"], rule_label=active["label"],
                                account_id=account_id)
    return out


def clear_estimate_cache():
    """清空本进程的推算缓存（测试或诊断用；平时靠库变更指纹和配置戳自动失效）。"""
    with _ESTIMATE_LOCK:
        _ESTIMATE_CACHE.clear()


def estimate_bundle_cached(conn, account_id=None):
    """战绩页用：返回 (待接受推算 dict, 已接受局数, 已接受合计)，按数据库和配置版本缓存。

    缓存键是 storage 同款的只读指纹：连接/文件路径、库头变更计数、文件mtime/大小、schema/data_version、
    game_accounts 缓存代次、账号、规则文件mtime/大小。本进程写库后 invalidate_cache 会换 epoch；
    其它进程写库后文件指纹变化；WAL/事务中拿不到可信指纹时不缓存，照常现算，避免读到旧值。
    缓存只存本进程内存，不写库；返回浅拷贝，调用方可安全地只读/增加自己的派生字段。
    """
    global _RULES_STAMP
    table = rules()
    with _RULES_LOCK:
        rules_stamp = _RULES_STAMP
    import game_accounts  # 延迟导入：仅面板缓存需要，公式单测/CLI 仍可独立使用
    stamp = game_accounts.db_change_stamp(conn)
    key = (stamp, account_id, rules_stamp) if stamp is not None else None
    if key is not None:
        with _ESTIMATE_LOCK:
            hit = _ESTIMATE_CACHE.get(key)
        if hit is not None:
            return dict(hit[0]), hit[1], hit[2]
    estimates = estimate_missing(conn, account_id=account_id, table=table)
    accepted_count, accepted_total = adopted_summary(conn, account_id=account_id)
    if key is not None and game_accounts.db_change_stamp(conn) == stamp:
        with _ESTIMATE_LOCK:
            while len(_ESTIMATE_CACHE) >= _ESTIMATE_MAX:
                _ESTIMATE_CACHE.pop(next(iter(_ESTIMATE_CACHE)))
            _ESTIMATE_CACHE[key] = (dict(estimates), accepted_count, accepted_total)
    return estimates, accepted_count, accepted_total
