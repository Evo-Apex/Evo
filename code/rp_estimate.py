"""缺失排位 RP 的只读规则推算（战绩页里的 ≈ 参考值）。

只做本地、只读计算，不写 matches.rp_delta，不计入 RP 合计/统计/云同步。实测优先（原则 4）：
- 经验值页/大厅校准已给出的 rp_delta 原样使用，推算只补 rp_delta 为空的排位局；
- 规则表在 config/rp_rules.json，按赛季 → 连续生效阶段配置；一局按 ended_at 用它当时的公式，
  公式中途更新时旧局仍用旧公式、生效时刻起的新局用新公式；没有配置或不在任何阶段内的局不出推算值；
- 每条推算带置信度（high/medium/low）、公式基准值、HUD 读数和理由，界面用 ≈ 和“推算”标出。

算法（纯标准库，无 OCR、无模型、无网络）：
1. 官方公式：本局 RP = 名次分 + 击杀/助攻/参与分 + 连续前五奖励 − 参赛花费。
   经验值页的计分击杀/助攻优先（没有时用总结页）；参与算半个击杀；超过配置的次数后减半。
2. 局内 HUD 是成盒那一刻的暂定值：通常不高于最终结算；略高（≤ hud_trust_gap）当作 Evo 漏记的参与/奖励分；
   低很多是队友后来提高了名次，按最终名次公式算；高出 hud_trust_gap 视为被复活前的旧读数，不信。
3. 战绩页的段位总分锚点来自大厅读数和带段位/段内分的经验值页。每两个相邻锚点之间
   “中间各局 RP 之和 = 两个锚点的总分差”是硬约束；赛季重置（同一位置大厅分突变）分段处理。
4. 区间残差为 0 直接采用基准推算；正残差按证据强度分配给最有解释力的一局并设上限：
   旧 HUD > 未记录 participation > 冠军未入账奖励 > 公式已高于 HUD > 有击杀/助攻的局。
   负残差优先给冠军（公式可能高估参与分）。分配不了的标 unresolved，不出数值。

分阶段时，连续前五计数和总分锚点在同赛季跨阶段连续；每个阶段的公式、奖励表、入场费、阈值各自独立。

本模块不 import 识别/OCR 模块，面板和测试都能轻量导入。回归/回测见 tests/test_rp_estimate.py。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import threading

from paths import CONFIG_DIR

RULES_FILE = CONFIG_DIR / "rp_rules.json"
CONFIDENCE_LABELS = {"high": "高", "medium": "中", "low": "低"}
ADOPTED_SOURCE = "采纳推算"  # 玩家在战绩页点“采纳”后写进 matches.rp_source 的来源，和自动推算/游戏实测区分
_RULES = None
_RULES_STAMP = None
_RULES_LOCK = threading.Lock()
_ESTIMATE_CACHE = {}
_ESTIMATE_LOCK = threading.Lock()
_ESTIMATE_MAX = 8


_PHASE_FIELDS = ("placement", "kill", "entry_fee", "top5_streak", "full_value_limit", "hud_trust_gap", "residual_cap")


def normalize_rules(raw):
    """把 config 的 seasons 规整成 {赛季: {label,start,end,phases}}；一个阶段配置不全、有空档或重叠都拒绝。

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
        out[key] = {"label": str(cfg.get("label") or f"第{key}赛季"), "start": phases[0]["start"], "end": phases[-1]["end"], "phases": phases}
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
    status: str              # formula_hud_agree / formula_after_teammate_improved / ...
    formula: int | None      # 按最终名次的基础公式值
    hud_at_death: int | None
    adjustment: int          # 总分约束归因到本局的修正（正=补，负=减）
    reason: str              # 给玩家看的中文依据（短）
    season: str              # 赛季编号，如 "31"
    ended_at: str = ""       # 这局结束时间（面板用来把推算和校准行窗口对应；不写库）
    phase: str = ""          # 当时生效的阶段 id，如 "31-original"
    rule_label: str = ""     # 阶段中文说明，写进推算依据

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
    rows = _select_dicts(conn, "SELECT * FROM matches WHERE mode='ranked' ORDER BY ended_at, match_id")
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
    placement, kill = rule["placement"], rule["kill"]
    if p is None or not 1 <= p < len(placement):
        return None
    k, a, part, _ = _stats(m, xp)
    if k is None or a is None:
        return None
    if entry_fee is None:
        tier = m.get("rank_tier")
        if tier not in rule["entry_fee"]:
            return None
        entry_fee = rule["entry_fee"][tier]
    units = k + a + 0.5 * (part or 0)
    val = kill[p]
    limit = rule["full_value_limit"]
    combat = val * min(units, limit) + val * 0.5 * max(0.0, units - limit)
    total = placement[p] + combat + bonus - entry_fee
    return int(math.floor(total + 0.5))  # 0.5 分向上取整（实测 +175.5→+176、+269.5→+270）


def _score(m, rule=None):
    """经验值页段位锚点 → 本赛季连续总分。只在完整可换算时返回。"""
    starts = {"白金": {"IV": 8500, "III": 9250, "II": 10000, "I": 11000}}
    tier = m.get("rank_tier")
    if tier not in starts or m.get("rank_division") not in starts[tier] or m.get("rank_progress") is None:
        return None
    return starts[tier][m["rank_division"]] + m["rank_progress"]


def _lobby_rows(conn, account_id=None):
    sql = "SELECT reading_id,read_at,score,account_id FROM lobby_readings WHERE score IS NOT NULL ORDER BY read_at,reading_id" if _has_column(conn, "lobby_readings", "account_id") else "SELECT reading_id,read_at,score FROM lobby_readings WHERE score IS NOT NULL ORDER BY read_at,reading_id"
    rows = _select_dicts(conn, sql)
    if account_id is not None and rows and "account_id" in rows[0]:
        rows = [r for r in rows if r.get("account_id") == account_id]
    return rows


def build_anchors(conn, rows, season, xp=None, account_id=None):
    """返回 {位置: 总分} 列表，每个元素一段（赛季分段重置会新开一段）。位置 i = 前 i 局之后。

    锚点取这个赛季全部连续阶段覆盖的有效期内的：大厅读数和经验值页读到的段位/段内分。
    同一位置大厅分变了且中间没有新局 → 视为分段重置，后半段从新分数起算。
    """
    xp = xp if xp is not None else _xp_features(conn)
    start, end = _local(season["start"]), _local(season["end"])
    segments = [{}]
    resets = []
    last_k = last_score = None
    for r in _lobby_rows(conn, account_id):
        if not (start <= r["read_at"] < end):
            continue
        k = sum(1 for m in rows if m["ended_at"] <= r["read_at"])
        if last_k is not None and k == last_k and r["score"] != last_score:
            segments.append({k: r["score"]})
            resets.append(k)
            last_score = r["score"]
            continue
        if segments[-1].get(k) == r["score"] or (last_k == k and last_score == r["score"]):
            continue
        if k in segments[-1] and segments[-1][k] != r["score"]:
            continue
        segments[-1][k] = r["score"]
        last_k, last_score = k, r["score"]
    for i, m in enumerate(rows, 1):
        stamp = m.get("ended_at") or ""
        if not (start <= stamp < end):
            continue
        x = xp.get(m["match_id"], {})
        if not all(x.get(k) is not None for k in ("rank_tier", "rank_division", "rank_progress")):
            continue
        s = _score(m)
        if s is None:
            continue
        seg = len(segments) - 1
        for idx, reset_pos in enumerate(resets):
            if i <= reset_pos:
                seg = idx
                break
        segments[seg].setdefault(i, s)
    return [s for s in segments if s]


def _explain(status, base, atd, value, adjustment, placement, md=None):
    def sg(x):
        return "—" if x is None else f"{x:+d}"
    if status == "early_quit_zero":
        return "开局退出、没有对局数据；总分核对这一局为 0（未扣分）。"
    if status == "hud_only_missing_placement":
        return f"名次没读到；按成盒时的 HUD {sg(atd)}，并与前后总分核对。"
    if status == "hud_raised_missing_stat":
        return f"成盒时 HUD {sg(atd)}，比基础公式 {sg(base)} 高 {atd - base}；按 HUD 吸收漏记的参与分/奖励分。"
    if status == "formula_after_teammate_improved":
        return f"成盒时 HUD {sg(atd)} 是当时名次的暂定值；队友后来把队伍名次提高到第{placement}名，按最终名次公式为 {sg(base)}。"
    if status == "formula_hud_agree":
        return f"第{placement}名按计分公式为 {sg(base)}，与成盒时 HUD 一致，且符合前后总分差。"
    if status == "formula_hud_suspicious":
        return f"成盒时 HUD {sg(atd)} 明显高于最终名次公式 {sg(base)}，像是被复活前的旧读数；基础按公式 {sg(base)}。"
    if status == "formula_champion_pre_win_only":
        return f"冠军按最终名次公式为 {sg(base)}；夺冠前 HUD 只是当时第2名的暂定值。"
    if status == "formula_no_hud":
        return f"按第{placement}名公式为 {sg(base)}，没有局内 HUD；由前后段位总分核对。"
    if status == "residual_raised":
        if md is not None and md.get("p") == 1:
            return f"冠军基础公式 {sg(base)}；这一段总分还多 {sg(adjustment)}，最可能是未计入的高段位淘汰等奖励，推算 {sg(value)}。"
        if md is not None and (not md.get("part_recorded") or (md.get("atd") is not None and md.get("base") is not None and md.get("atd") < md.get("base"))):
            return f"基础公式 {sg(base)}；这一段总分还差 {sg(adjustment)}，与漏记的 1 次参与分（半个击杀）吻合，推算 {sg(value)}。"
        return f"基础公式 {sg(base)}；这一段总分还差 {sg(adjustment)}，最可能是未计入的击杀高段位奖励，推算 {sg(value)}。"
    if status == "residual_lowered":
        return f"基础公式 {sg(base)}；这一段总分比公式高 {sg(adjustment)}，优先视为冠军/参与分多记，推算 {sg(value)}。"
    if status == "residual_suspicious":
        return f"旧 HUD {sg(atd)} 与公式 {sg(base)} 都不合理（疑似复活前的旧读数）；由这一段总分约束反推本局为 {sg(value)}，置信度低。"
    return f"按规则与总分锚点推算为 {sg(value)}。"


def estimate_missing(conn, account_id=None, table=None):
    """返回所有 rp_delta 为空的排位局的只读推算 {match_id: Estimate}。不执行任何写库。"""
    table = table if table is not None else rules()
    all_rows = _ranked_rows(conn, account_id)
    xp, hud = _xp_features(conn), _hud_features(conn)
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
                val, status, conf = 0, "early_quit_zero", "high"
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
                val, status, conf = base, "formula_after_teammate_improved", "high"
            elif atd is not None:
                val, status, conf = base, "formula_hud_agree", "high"
            elif m.get("placement") == 1:
                val, status, conf = base, "formula_champion_pre_win_only", "high"
            else:
                val, status, conf = base, "formula_no_hud", "medium"
            initial[mid] = val
            k, a, part, part_recorded = _stats(m, xp)
            meta[mid] = dict(base=base, atd=atd, conf=conf, status=status, suspicious=suspicious,
                             part_recorded=part_recorded, participation=part, k=k or 0, a=a or 0, p=m.get("placement"), adj=0,
                             rule=rule)
        finals = dict(initial)

        def cap(md):
            active = md["rule"]
            p = md["p"]
            kv = active["kill"][p] if p is not None and 0 <= p < len(active["kill"]) else 0
            if md["suspicious"]:
                return active["residual_cap"]     # 被复活、免扣等已被总分约束证明的特殊局
            if md["p"] == 1:
                return active.get("champion_residual_cap", active["kill"][1])  # 冠军可能未计入的高段位淘汰等奖励
            if not md["part_recorded"]:
                return kv // 2                    # 一个没记到的参与 = 半个击杀
            if md["atd"] is not None and md["base"] is not None and md["atd"] < md["base"]:
                return kv // 2                    # 公式已经高于 HUD 时，可能仍漏记参与
            if md["k"] + md["a"] > 0:
                return max(2, int(round(kv * 0.15 * (md["k"] + md["a"]))))
            return 0

        def pos_priority(mid):
            md = meta[mid]
            return (md["suspicious"], not md["part_recorded"], bool(md["p"] == 1),
                    bool(md["atd"] is not None and md["base"] is not None and md["atd"] < md["base"]),
                    md["k"] + md["a"] + 0.5 * (md["participation"] or 0), -mid)

        def neg_priority(mid):
            md = meta[mid]
            return (bool(md["p"] == 1), md["base"] if md["base"] is not None else -999,
                    md["k"] + md["a"] + 0.5 * (md["participation"] or 0), -mid)

        for anchors in build_anchors(conn, rows, season, xp, account_id):
            ks = sorted(anchors)
            for a, b in zip(ks, ks[1:]):
                between = rows[a:b]
                unk = [m["match_id"] for m in between if m["match_id"] in unknown]
                if not unk:
                    continue
                required = anchors[b] - anchors[a] - sum(observed[m["match_id"]] for m in between if observed[m["match_id"]] is not None)
                if any(finals.get(mid) is None for mid in unk):
                    continue                       # 输入不足的局不参与分配，避免把别人的分挪过来
                residual = required - sum(finals[mid] for mid in unk)
                if residual == 0:
                    continue
                interval_cap = max(meta[mid]["rule"]["residual_cap"] for mid in unk)
                if abs(residual) > interval_cap:
                    continue                       # 区间本身有别的异常，不硬凑
                if residual > 0:
                    remaining = residual
                    for mid in sorted(unk, key=pos_priority, reverse=True):
                        take = min(remaining, cap(meta[mid]))
                        if take <= 0:
                            continue
                        finals[mid] += take
                        meta[mid]["adj"] += take
                        meta[mid]["status"] = "residual_raised"
                        meta[mid]["conf"] = "low" if meta[mid]["suspicious"] else ("medium" if take <= 12 else "low")
                        remaining -= take
                        if remaining == 0:
                            break
                else:
                    mid = max(unk, key=neg_priority)
                    finals[mid] += residual
                    meta[mid]["adj"] += residual
                    meta[mid]["status"] = "residual_lowered"
                    meta[mid]["conf"] = "medium" if abs(residual) <= 12 else "low"
        for m in rows:
            mid = m["match_id"]
            if mid not in unknown:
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
            if value is not None and not (-200 <= value <= 600):
                continue
            reason = _explain(status, md["base"], md["atd"], value, md["adj"], md["p"], md)
            active = md["rule"]
            reason = f"{reason} 采用规则：{active['label']}。"
            out[mid] = Estimate(match_id=mid, value=value, confidence=conf, status=status, formula=md["base"],
                                hud_at_death=md["atd"], adjustment=md["adj"], reason=reason, season=str(key),
                                ended_at=m.get("ended_at") or "", phase=active["id"], rule_label=active["label"])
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
