"""退出游戏后的本次战报：聚合本轮游玩会话的有效对局，管理线程安全的一次性弹窗状态与自动弹出开关。"""

import logging
import secrets
import sqlite3
import threading
from pathlib import Path

import app_settings
import post_match

log = logging.getLogger("evo")

AUTO_KEY = "post_game_report_auto"
READONLY_TIMEOUT = 5.0

_lock = threading.Lock()
_pending = None


def is_auto_enabled():
    """退出游戏后是否自动弹出本次战报（默认开启）。"""
    val = app_settings.get(AUTO_KEY, True)
    return True if val is None else bool(val)


def set_auto_enabled(enabled):
    """保存退出游戏后自动弹出战报的开关。"""
    app_settings.set_value(AUTO_KEY, bool(enabled))


def _format_range(started_at, ended_at):
    """把本地时间区间格式化为卡片副标题（同日省略日期）。"""
    start = str(started_at or "").strip()
    end = str(ended_at or "").strip()
    if not start or not end:
        return start or end
    if len(start) >= 16 and len(end) >= 16 and start[:10] == end[:10]:
        return f"{start[11:16]} – {end[11:16]}"
    if len(start) >= 16 and len(end) >= 16:
        return f"{start[5:16]} – {end[5:16]}"
    return f"{start} – {end}"


def build_report(conn, started_at, ended_at=None):
    """聚合本轮会话时间窗口内的有效统计对局；无有效局返回 None。"""
    if not started_at:
        return None
    if ended_at is not None:
        rows = conn.execute(
            "SELECT match_id, ended_at, placement, kills, assists, knockdowns, damage, review_note "
            "FROM matches WHERE ended_at IS NOT NULL AND ended_at >= ? AND ended_at <= ? "
            "ORDER BY ended_at ASC, match_id ASC",
            (started_at, ended_at),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT match_id, ended_at, placement, kills, assists, knockdowns, damage, review_note "
            "FROM matches WHERE ended_at IS NOT NULL AND ended_at >= ? "
            "ORDER BY ended_at ASC, match_id ASC",
            (started_at,),
        ).fetchall()
    valid = [r for r in rows if post_match.in_stats(r)]
    if not valid:
        return None

    kill_vals = [r["kills"] for r in valid if r["kills"] is not None]
    assist_vals = [r["assists"] for r in valid if r["assists"] is not None]
    knock_vals = [r["knockdowns"] for r in valid if r["knockdowns"] is not None]
    damage_vals = [r["damage"] for r in valid if r["damage"] is not None]
    placements = [r["placement"] for r in valid if r["placement"] is not None]

    total_damage = sum(damage_vals)
    report_ended = ended_at if ended_at is not None else valid[-1]["ended_at"]
    return {
        "games": len(valid),
        "kills": sum(kill_vals),
        "assists": sum(assist_vals),
        "knocks": sum(knock_vals),
        "damage": total_damage,
        "avg_damage": round(total_damage / len(damage_vals)) if damage_vals else None,
        "wins": sum(1 for r in valid if r["placement"] == 1),
        "avg_placement": round(sum(placements) / len(placements), 1) if placements else None,
        "best_damage": max(damage_vals) if damage_vals else None,
        "best_kills": max(kill_vals) if kill_vals else None,
        "started_at": started_at,
        "ended_at": report_ended,
        "time_range": _format_range(started_at, report_ended),
    }


def trigger_after_session(db_path, started_at, ended_at=None):
    """游戏退出后按开关和本轮有效局生成待展示战报；写入成功返回 True。"""
    if not started_at or not is_auto_enabled():
        return False
    path = Path(db_path)
    if not path.is_file():
        return False
    # 此处有意为之 以只读 URI 打开数据库避免游戏退出时干扰写库或误建空库
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=READONLY_TIMEOUT)
        conn.row_factory = sqlite3.Row
        report = build_report(conn, started_at, ended_at)
    except (sqlite3.Error, OSError) as e:
        log.warning("生成本次战报时读取数据库失败：%s", e)
        return False
    finally:
        if conn is not None:
            conn.close()
    if report is None:
        return False
    item = dict(report, report_id=secrets.token_hex(8))
    with _lock:
        global _pending
        _pending = item
    return True


def peek_pending():
    """读取当前待展示战报副本（附带当前自动弹出开关状态）；无待展示返回 None。"""
    with _lock:
        if _pending is None:
            return None
        out = dict(_pending)
    out["auto_enabled"] = is_auto_enabled()
    return out


def dismiss(report_id=None, auto_enabled=None):
    """关闭本次战报弹窗；可选同步保存自动弹出开关状态。"""
    if auto_enabled is not None:
        set_auto_enabled(auto_enabled)
    with _lock:
        global _pending
        if _pending is None:
            return False
        if report_id and _pending.get("report_id") != report_id:
            return False
        _pending = None
        return True
