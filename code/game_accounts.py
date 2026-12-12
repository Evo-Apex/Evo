"""游戏账号一等档案与平台身份绑定（Schema v11）：把多账号逻辑从 storage.py 抽离为独立模块。

职责：
- 建表与升级：game_accounts（固定游戏账号档案）、account_identities（Steam / EA 单向哈希绑定），
  以及给 matches / lobby_readings / season_stats / pack_batches 补 account_id 列并幂等回填旧数据。
- 平台身份解析：同名不同 Steam/EA 账号分入独立 account_id；同平台改名自动归入原 account_id，不再反复弹窗。
- 手动合并与认领：支持把同一玩家的 Steam 档案与 EA 档案合并到同一个游戏账号下；支持未归属开箱一键认领。
- 云备份合并对齐：优先按 (platform, identity_key) 跨电脑对齐同一个游戏账号，再回退 player_names。
- 采集期轻量跟踪（PlatformSession）：只在启动、游戏 PID 变化或大厅空闲低频探测，绝不进入对局 0.3 秒循环。
"""

from contextlib import contextmanager
from datetime import datetime
import itertools
import time

import game_detect
import pack_storage
import platform_account

GAME_ACCOUNTS_TABLE = """CREATE TABLE IF NOT EXISTS game_accounts (
  account_id INTEGER PRIMARY KEY AUTOINCREMENT,
  confirmed INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
)"""

ACCOUNT_IDENTITIES_TABLE = """CREATE TABLE IF NOT EXISTS account_identities (
  platform TEXT NOT NULL,
  identity_key TEXT PRIMARY KEY,
  account_id INTEGER NOT NULL,
  persona_hint TEXT,
  linked_at TEXT NOT NULL
)"""

ACCOUNT_TABLES = ("matches", "lobby_readings", "season_stats", "pack_batches")
PLATFORM_LABELS = {"steam": "Steam", "ea": "EA"}


def _now_text(now=None):
    return (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


_SP_COUNTER = itertools.count(1)


@contextmanager
def _tx(conn):
    """同 storage._savepoint_tx 两模块互引故各一份 嵌套不误提交不冲外层"""
    if conn.in_transaction:
        name = f"evo_sp{next(_SP_COUNTER)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        else:
            conn.execute(f"RELEASE {name}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()


def _has_column(conn, table, column, schema="main"):
    return column in {row[1] for row in conn.execute(f"PRAGMA {schema}.table_info({table})")}


def _has_table(conn, table, schema="main"):
    return conn.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def init_tables(conn):
    """建表并确保四张业务表拥有 account_id 列与索引（幂等，可在事务内调用）。"""
    conn.execute(GAME_ACCOUNTS_TABLE)
    conn.execute(ACCOUNT_IDENTITIES_TABLE)
    pack_storage.init_pack_tables(conn)
    for table in ACCOUNT_TABLES:
        if _has_table(conn, table) and not _has_column(conn, table, "account_id"):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN account_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_identities_account ON account_identities (account_id)")
    for index, table in (("idx_matches_account", "matches"), ("idx_lobby_account", "lobby_readings"),
                         ("idx_seasons_account", "season_stats"), ("idx_packs_account", "pack_batches")):
        if _has_table(conn, table):  # 旧库升级时业务表可能尚未建好，缺表就跳过，建表后 init_tables 再补
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index} ON {table} (account_id)")


def migrate_v11(conn):
    """从旧版本升级到 v11：建表加列，按已有 player_names 幂等回填历史数据的 account_id。"""
    import storage

    # 极旧的库（如版本 8 只有 matches）此前靠 connect() 升级后才补表；回填要读这些表，先幂等建好
    for ddl in (storage.NAME_TABLE, storage.LOBBY_TABLE, storage.SEASON_TABLE):
        conn.execute(ddl)
    have = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    for name, kind in storage.COLUMNS.items():  # 回填要读 matches 的多列；极旧库缺的列幂等补齐
        if name not in have and "PRIMARY KEY" not in kind.upper():
            conn.execute(f"ALTER TABLE matches ADD COLUMN {name} {kind}")
    init_tables(conn)
    if not conn.in_transaction:
        storage.sync_names(conn)
    else:
        _sync_legacy_names_in_tx(conn, storage)
    backfill_legacy_accounts(conn, storage)


def _sync_legacy_names_in_tx(conn, storage_mod):
    """在外部事务内同步老库 player_names（不自行 commit，避免破坏外层升级事务）。"""
    registered = list(conn.execute("SELECT name_key, account_id, confirmed FROM player_names ORDER BY account_id"))
    known = {r["name_key"] for r in registered}
    groups = {}
    for row in registered:
        groups.setdefault(storage_mod.name_match_key(row["name_key"]), []).append(row)
    matched = {}
    for key, rows in groups.items():
        confirmed = {r["account_id"] for r in rows if r["confirmed"]}
        if len(confirmed) > 1:
            continue
        home = (confirmed.pop(), 1) if confirmed else (rows[0]["account_id"], 0)
        matched[key] = home
        for r in rows:
            if (r["account_id"], r["confirmed"]) != home:
                conn.execute("UPDATE player_names SET account_id = ?, confirmed = ? WHERE name_key = ?",
                             (*home, r["name_key"]))
    new = []
    for r in conn.execute("SELECT player_name, MIN(ended_at) AS first FROM matches "
                          "WHERE player_name IS NOT NULL AND account_id IS NULL "
                          "GROUP BY player_name ORDER BY first"):
        key = storage_mod.name_key(r["player_name"])
        if key and key not in known:
            known.add(key)
            new.append(key)
    if not new:
        return
    next_id = max(
        conn.execute("SELECT COALESCE(MAX(account_id), 0) FROM player_names").fetchone()[0],
        conn.execute("SELECT COALESCE(MAX(account_id), 0) FROM game_accounts").fetchone()[0],
    ) + 1
    have_confirmed = (
        conn.execute("SELECT COUNT(*) FROM player_names WHERE confirmed = 1").fetchone()[0] > 0
        or conn.execute("SELECT COUNT(*) FROM game_accounts WHERE confirmed = 1").fetchone()[0] > 0
    )
    for key in new:
        equivalent = matched.get(storage_mod.name_match_key(key))
        if equivalent is not None:
            conn.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, ?)",
                         (key, equivalent[0], equivalent[1]))
            continue
        conn.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, ?)",
                     (key, next_id, int(not have_confirmed)))
        matched[storage_mod.name_match_key(key)] = (next_id, int(not have_confirmed))
        next_id, have_confirmed = next_id + 1, True


def _ensure_tables(conn):
    """快速只读检查表与列是否就绪，避免普通读查询触发 DDL 锁表。"""
    if (
        _has_table(conn, "game_accounts")
        and _has_table(conn, "account_identities")
        and _has_column(conn, "matches", "account_id")
        and _has_column(conn, "pack_batches", "account_id")
    ):
        return
    init_tables(conn)


def _live_account_ids(conn, schema="main"):
    """返回在任意业务表、名字表或平台绑定表中仍被引用的 account_id 集合（纯只读）。"""
    live = set()
    for table in ("player_names", "account_identities", *ACCOUNT_TABLES):
        if _has_table(conn, table, schema=schema) and _has_column(conn, table, "account_id", schema=schema):
            live.update(
                r[0] for r in conn.execute(f"SELECT DISTINCT account_id FROM {schema}.{table} WHERE account_id IS NOT NULL")
            )
    return live


def prune_orphan_accounts(conn):
    """清理既无平台绑定、无名字登记也无任何数据的空壳 game_accounts 行（无孤儿时零写入）。"""
    _ensure_tables(conn)
    all_ga = {r[0] for r in conn.execute("SELECT account_id FROM game_accounts")}
    if not all_ga:
        return
    orphans = all_ga - _live_account_ids(conn)
    if not orphans:
        return
    with _tx(conn):
        conn.executemany("DELETE FROM game_accounts WHERE account_id = ?", [(aid,) for aid in orphans])


def backfill_legacy_accounts(conn, storage_mod=None):
    """确保 player_names 里的旧账号都在 game_accounts 登记，并为历史带名行回填 account_id。
    严格做到：无需回填时零写入、不留未提交事务，避免跨连接读面板时锁库。"""
    if storage_mod is None:
        import storage as storage_mod

    _ensure_tables(conn)
    prune_orphan_accounts(conn)
    rows = conn.execute("SELECT name_key, account_id, confirmed FROM player_names").fetchall()
    by_account = {}
    name_to_account = {}
    untagged_to_accounts = {}
    for r in rows:
        acct = r["account_id"]
        by_account[acct] = max(by_account.get(acct, 0), int(r["confirmed"]))
        name_to_account[r["name_key"]] = acct
        untagged_to_accounts.setdefault(storage_mod.untagged_key(r["name_key"]), set()).add(acct)

    ga_existing = {
        r["account_id"]: int(r["confirmed"])
        for r in conn.execute("SELECT account_id, confirmed FROM game_accounts")
    }
    now = _now_text()
    ga_inserts = [(acct_id, confirmed, now) for acct_id, confirmed in by_account.items() if acct_id not in ga_existing]
    ga_updates = [(acct_id,) for acct_id, confirmed in by_account.items() if confirmed and ga_existing.get(acct_id) == 0]

    # 有多平台同名档案的名字不做模糊回填，避免同名冲突
    platform_name_counts = {}
    for r in conn.execute("SELECT DISTINCT account_id, player_name FROM matches "
                          "WHERE account_id IS NOT NULL AND player_name IS NOT NULL"):
        k = storage_mod.name_key(r["player_name"])
        platform_name_counts.setdefault(k, set()).add(r["account_id"])

    def _unique_account_for_name(raw_name, *, untagged=False):
        if not raw_name:
            return None
        key = storage_mod.name_key(raw_name)
        if len(platform_name_counts.get(key, ())) > 1:
            return None
        if key in name_to_account:
            return name_to_account[key]
        if untagged:
            ukey = storage_mod.untagged_key(raw_name)
            candidates = untagged_to_accounts.get(ukey, set())
            if len(candidates) == 1:
                return next(iter(candidates))
        return None

    row_updates = []
    for table, id_col, untagged in (
        ("matches", "match_id", False),
        ("lobby_readings", "reading_id", False),
        ("pack_batches", "batch_id", False),
        ("season_stats", "stat_id", True),
    ):
        for r in conn.execute(f"SELECT {id_col}, player_name FROM {table} "
                              f"WHERE account_id IS NULL AND player_name IS NOT NULL").fetchall():
            acct = _unique_account_for_name(r["player_name"], untagged=untagged)
            if acct is not None:
                row_updates.append((table, id_col, acct, r[id_col]))

    if not ga_inserts and not ga_updates and not row_updates:
        return

    def _apply():
        if ga_inserts:
            conn.executemany(
                "INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, ?, ?)",
                ga_inserts,
            )
        if ga_updates:
            conn.executemany(
                "UPDATE game_accounts SET confirmed = 1 WHERE account_id = ? AND confirmed = 0",
                ga_updates,
            )
        for table, id_col, acct, row_id in row_updates:
            conn.execute(f"UPDATE {table} SET account_id = ? WHERE {id_col} = ?", (acct, row_id))

    with _tx(conn):
        _apply()


def _next_account_id(conn):
    live = _live_account_ids(conn)
    return (max(live) + 1) if live else 1


def resolve_platform_account(conn, identity, *, player_name=None, now=None):
    """把 Steam / EA 脱敏身份解析为稳定的本地 account_id。

    - 已绑定过同一 identity_key：直接返回对应 account_id（哪怕游戏内改名或与其他号同名也绝不串）。
    - 首次见到该平台身份：若恰好唯一匹配一个尚未绑定该平台的已有已确认老账号（平滑升级），则自动绑定；
      否则新建独立的已确认 game_accounts 档案并绑定，避免两个同名号被强行合并。
    """
    import storage

    if identity is None:
        return None
    _ensure_tables(conn)
    ts = _now_text(now)
    persona = (identity.persona_hint or "").strip() or None
    existing = conn.execute(
        "SELECT account_id, persona_hint FROM account_identities WHERE identity_key = ?",
        (identity.identity_key,),
    ).fetchone()
    if existing is not None:
        if persona and persona != existing["persona_hint"]:
            with _tx(conn):
                conn.execute(
                    "UPDATE account_identities SET persona_hint = ? WHERE identity_key = ?",
                    (persona, identity.identity_key),
                )
        return existing["account_id"]

    # 老升级平滑绑定 只在同平台未绑定且名字唯一命中已确认账号时挂接 整段放同一事务 编号在写锁内算
    with _tx(conn):
        storage.sync_names(conn)
        backfill_legacy_accounts(conn, storage)
        hints = [n for n in (player_name, persona) if isinstance(n, str) and n.strip()]
        matched_id = None
        if hints:
            occupied = {
                row[0] for row in conn.execute(
                    "SELECT account_id FROM account_identities WHERE platform = ?", (identity.platform,)
                )
            }
            candidates = set()
            for row in conn.execute("SELECT name_key, account_id FROM player_names WHERE confirmed = 1"):
                if row["account_id"] in occupied:
                    continue
                if any(storage.same_name(row["name_key"], h) for h in hints):
                    candidates.add(row["account_id"])
            if len(candidates) == 1:
                matched_id = candidates.pop()

        if matched_id is None:
            account_id = _next_account_id(conn)
            conn.execute(
                "INSERT INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
                (account_id, ts),
            )
        else:
            account_id = matched_id
            conn.execute(
                "INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
                (account_id, ts),
            )
        conn.execute(
            "INSERT INTO account_identities (platform, identity_key, account_id, persona_hint, linked_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (identity.platform, identity.identity_key, account_id, persona, ts),
        )
    return account_id


def account_identities(conn, account_id=None):
    """返回账号绑定的平台身份摘要（仅含脱敏短前缀，绝无原始 ID）。"""
    sql = "SELECT platform, identity_key, account_id, persona_hint, linked_at FROM account_identities"
    params = ()
    if account_id is not None:
        sql += " WHERE account_id = ?"
        params = (account_id,)
    sql += " ORDER BY linked_at, platform"
    out = {}
    for row in conn.execute(sql, params).fetchall():
        digest = row["identity_key"].split(":", 1)[1] if ":" in row["identity_key"] else row["identity_key"]
        item = {
            "platform": row["platform"],
            "label": PLATFORM_LABELS.get(row["platform"], row["platform"].upper()),
            "identity_key": row["identity_key"],
            "short": digest[:6],
            "persona_hint": row["persona_hint"],
            "linked_at": row["linked_at"],
        }
        out.setdefault(row["account_id"], []).append(item)
    return out.get(account_id, []) if account_id is not None else out


def list_accounts(conn):
    """汇总所有游戏账号档案（兼容原 storage.accounts 返回结构，并增加 identities 与 packs）。"""
    import storage

    _ensure_tables(conn)
    storage.sync_names(conn)
    backfill_legacy_accounts(conn, storage)

    ga_rows = {
        r["account_id"]: {"confirmed": bool(r["confirmed"]), "created_at": r["created_at"]}
        for r in conn.execute("SELECT account_id, confirmed, created_at FROM game_accounts")
    }
    id_map = account_identities(conn)
    name_table = {r["name_key"]: (r["account_id"], bool(r["confirmed"])) for r in conn.execute("SELECT * FROM player_names")}

    found = {}

    def _slot(acct_id, confirmed_hint=True, first_hint=""):
        if acct_id not in found:
            meta = ga_rows.get(acct_id)
            confirmed = meta["confirmed"] if meta is not None else confirmed_hint
            found[acct_id] = {
                "id": acct_id,
                "confirmed": confirmed,
                "per_name": {},
                "raw": [],
                "games": 0,
                "packs": 0,
                "first": first_hint or (meta["created_at"] if meta else ""),
                "last": "",
                "identities": id_map.get(acct_id, []),
            }
        return found[acct_id]

    # 1. 按 account_id 统计对局（包含同名但分属不同 Steam/EA 账号的局）
    for r in conn.execute(
        "SELECT account_id, player_name, COUNT(*) AS games, MIN(ended_at) AS first, MAX(ended_at) AS last "
        "FROM matches WHERE account_id IS NOT NULL OR player_name IS NOT NULL "
        "GROUP BY account_id, player_name"
    ):
        acct_id = r["account_id"]
        confirmed = True
        if acct_id is None and r["player_name"]:
            key = storage.name_key(r["player_name"])
            if key not in name_table:
                continue
            acct_id, confirmed = name_table[key]
        if acct_id is None:
            continue
        last = r["last"] or ""
        first = r["first"] or ""
        a = _slot(acct_id, confirmed_hint=confirmed, first_hint=first)
        a["games"] += r["games"]
        if first and (not a["first"] or first < a["first"]):
            a["first"] = first
        if last > a["last"]:
            a["last"] = last
        if r["player_name"]:
            if r["player_name"] not in a["raw"]:
                a["raw"].append(r["player_name"])
            key = storage.name_key(r["player_name"])
            one = a["per_name"].setdefault(key, {"name": r["player_name"], "games": 0, "last": ""})
            one["games"] += r["games"]
            if last >= one["last"]:
                one["name"], one["last"] = r["player_name"], last

    # 2. 按 account_id 统计开箱（支持 0 局但刚在 Steam/EA 大厅开箱的新账号）
    for r in conn.execute(
        "SELECT account_id, COUNT(*) AS batches, MIN(recorded_at) AS first, MAX(recorded_at) AS last "
        "FROM pack_batches WHERE account_id IS NOT NULL GROUP BY account_id"
    ):
        a = _slot(r["account_id"], first_hint=r["first"] or "")
        a["packs"] += r["batches"]
        if r["first"] and (not a["first"] or r["first"] < a["first"]):
            a["first"] = r["first"]
        if (r["last"] or "") > a["last"]:
            a["last"] = r["last"] or ""

    # 3. 绑定了平台身份但还没打局/开箱的账号也列出来，便于手动合并或切换
    for acct_id, idents in id_map.items():
        if acct_id not in found and idents:
            _slot(acct_id, first_hint=idents[0]["linked_at"])

    result = []
    for a in sorted(found.values(), key=lambda item: (item["first"] or "9999", item["id"])):
        stats = sorted(a.pop("per_name").values(), key=lambda one: one["last"], reverse=True)
        if stats:
            primary_name = stats[0]["name"]
            names = [one["name"] for one in stats]
        else:
            hint = next((i["persona_hint"] for i in a["identities"] if i.get("persona_hint")), None)
            if hint:
                primary_name = hint
            elif a["identities"]:
                first_id = a["identities"][0]
                primary_name = f"{first_id['label']} 账号 {first_id['short']}"
            else:
                primary_name = f"账号 #{a['id']}"
            names = []
        result.append({**a, "name": primary_name, "names": names, "name_stats": stats})
    return result


def sync_name_move(conn, name_key_val, old_account_id, new_account_id):
    """在 answer_name 改归属或拆分时同步更新业务表的 account_id 与 game_accounts。"""
    _ensure_tables(conn)
    now = _now_text()
    conn.execute(
        "INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
        (new_account_id, now),
    )
    conn.execute("UPDATE game_accounts SET confirmed = 1 WHERE account_id = ?", (new_account_id,))
    if old_account_id is not None and old_account_id != new_account_id:
        for table in ACCOUNT_TABLES:
            conn.execute(
                f"UPDATE {table} SET account_id = ? WHERE account_id = ? "
                f"AND player_name IS NOT NULL AND name_key(player_name) = ?",
                (new_account_id, old_account_id, name_key_val),
            )
        has_left = (
            conn.execute("SELECT 1 FROM player_names WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone()
            or conn.execute("SELECT 1 FROM account_identities WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone()
            or conn.execute("SELECT 1 FROM matches WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone()
            or conn.execute("SELECT 1 FROM pack_batches WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone()
        )
        if not has_left:
            conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (old_account_id,))


def merge_accounts(conn, source_id, target_id):
    """把 source_id 游戏账号完整合并到 target_id（支持 Steam + EA 跨端同一号合并）。"""
    if source_id == target_id:
        return False
    _ensure_tables(conn)
    with _tx(conn):
        exists = {
            r[0] for r in conn.execute(
                "SELECT account_id FROM game_accounts WHERE account_id IN (?, ?)", (source_id, target_id)
            )
        }
        # 兼容尚未写入 game_accounts 的纯 player_names 账号
        pn_exists = {
            r[0] for r in conn.execute(
                "SELECT DISTINCT account_id FROM player_names WHERE account_id IN (?, ?)", (source_id, target_id)
            )
        }
        if not ({source_id, target_id} <= (exists | pn_exists)):
            return False
        now = _now_text()
        conn.execute(
            "INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
            (target_id, now),
        )
        conn.execute("UPDATE game_accounts SET confirmed = 1 WHERE account_id = ?", (target_id,))
        conn.execute("UPDATE account_identities SET account_id = ? WHERE account_id = ?", (target_id, source_id))
        conn.execute("UPDATE player_names SET account_id = ?, confirmed = 1 WHERE account_id = ?", (target_id, source_id))
        for table in ACCOUNT_TABLES:
            conn.execute(f"UPDATE {table} SET account_id = ? WHERE account_id = ?", (target_id, source_id))
        conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (source_id,))
    return True


def delete_account(conn, account_id, *, pack_receipts=None):
    """按 account_id 精准删除一个游戏账号的全部数据，不影响同名但不同 account_id 的账号。"""
    import storage

    _ensure_tables(conn)
    storage.sync_names(conn)
    backfill_legacy_accounts(conn, storage)
    with _tx(conn):
        matches = conn.execute(
            "SELECT * FROM matches WHERE account_id = ? ORDER BY match_id", (account_id,)
        ).fetchall()
        lobby = conn.execute(
            "SELECT * FROM lobby_readings WHERE account_id = ? ORDER BY reading_id", (account_id,)
        ).fetchall()
        seasons = conn.execute(
            "SELECT * FROM season_stats WHERE account_id = ? ORDER BY stat_id", (account_id,)
        ).fetchall()
        match_ids = [(r["match_id"],) for r in matches]
        for table in ("matches", "teammates", "readings", "weapon_holds"):
            conn.executemany(f"DELETE FROM {table} WHERE match_id = ?", match_ids)
        conn.executemany("DELETE FROM lobby_readings WHERE reading_id = ?", [(r["reading_id"],) for r in lobby])
        conn.executemany("DELETE FROM season_stats WHERE stat_id = ?", [(r["stat_id"],) for r in seasons])
        packs, receipts = pack_storage.delete_account_packs(conn, account_id=account_id)
        conn.execute("DELETE FROM account_identities WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM player_names WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (account_id,))
    if pack_receipts is not None:
        pack_receipts.extend(receipts)
    return matches, {"matches": len(matches), "lobby": len(lobby), "seasons": len(seasons), "packs": packs}


def unowned_pack_count(conn):
    """未归属开箱记录批数（account_id IS NULL）。"""
    _ensure_tables(conn)
    return conn.execute("SELECT COUNT(*) FROM pack_batches WHERE account_id IS NULL").fetchone()[0]


def claim_unowned_packs(conn, target_account_id, *, batch_ids=None):
    """一键将未归属开箱记录认领到指定游戏账号，返回认领批数。"""
    _ensure_tables(conn)
    all_accts = list_accounts(conn)
    target = next((a for a in all_accts if a["id"] == target_account_id), None)
    if target is None:
        return 0
    fallback_name = target["name"] if target["names"] else None
    with pack_storage.pack_transaction(conn):
        if batch_ids is None:
            cur = conn.execute(
                "UPDATE pack_batches SET account_id = ?, player_name = COALESCE(player_name, ?) "
                "WHERE account_id IS NULL",
                (target_account_id, fallback_name),
            )
        else:
            ids = [int(i) for i in batch_ids]
            if not ids:
                return 0
            marks = ", ".join("?" for _ in ids)
            cur = conn.execute(
                f"UPDATE pack_batches SET account_id = ?, player_name = COALESCE(player_name, ?) "
                f"WHERE account_id IS NULL AND batch_id IN ({marks})",
                (target_account_id, fallback_name, *ids),
            )
        return cur.rowcount


def merge_from_src(conn):
    """云备份合并时合并 src.game_accounts / src.account_identities / src.player_names。

    优先按 platform identity_key 跨电脑精准对齐同一个 Steam / EA 账号，再回退 player_names 匹配。
    返回 {src_account_id: main_account_id} 映射供业务表重映射 account_id。
    """
    import storage

    now = _now_text()
    main_ident = {
        r["identity_key"]: r["account_id"]
        for r in conn.execute("SELECT identity_key, account_id FROM main.account_identities")
    }
    live_names = {
        r["name_key"]: (r["account_id"], r["confirmed"])
        for r in conn.execute("SELECT name_key, account_id, confirmed FROM main.player_names")
    }
    by_match = {}
    for key, value in live_names.items():
        by_match.setdefault(storage.name_match_key(key), value)

    src_has_ga = _has_table(conn, "game_accounts", schema="src")
    src_has_id = _has_table(conn, "account_identities", schema="src")

    src_idents = {}
    if src_has_id:
        for r in conn.execute("SELECT * FROM src.account_identities ORDER BY linked_at, identity_key"):
            src_idents.setdefault(r["account_id"], []).append(r)

    src_names = {}
    for r in conn.execute("SELECT * FROM src.player_names ORDER BY account_id"):
        src_names.setdefault(r["account_id"], []).append(r)

    src_ga = {}
    if src_has_ga:
        for r in conn.execute("SELECT * FROM src.game_accounts ORDER BY account_id"):
            src_ga[r["account_id"]] = r

    src_live = _live_account_ids(conn, schema="src")
    # 业务表引用到的编号也进映射 漏掉会按原编号直通进主库串号
    all_src_ids = sorted(src_live | set(src_ga) | set(src_idents) | set(src_names))
    next_id = _next_account_id(conn)
    mapping = {}

    for src_id in all_src_ids:
        idents = src_idents.get(src_id, [])
        names = src_names.get(src_id, [])
        home_id = next((main_ident[r["identity_key"]] for r in idents if r["identity_key"] in main_ident), None)
        confirmed = 1 if idents else (
            int(src_ga[src_id]["confirmed"]) if src_id in src_ga
            else max((int(r["confirmed"]) for r in names), default=1)
        )
        if home_id is None and not idents:
            found_name = next((live_names[r["name_key"]] for r in names if r["name_key"] in live_names), None) \
                or next((by_match[storage.name_match_key(r["name_key"])] for r in names
                         if storage.name_match_key(r["name_key"]) in by_match), None)
            if found_name is not None:
                home_id, confirmed = found_name
        if home_id is None:
            home_id = next_id
            next_id += 1
            created = src_ga[src_id]["created_at"] if src_id in src_ga else now
            conn.execute(
                "INSERT OR IGNORE INTO main.game_accounts (account_id, confirmed, created_at) VALUES (?, ?, ?)",
                (home_id, confirmed, created),
            )
        mapping[src_id] = home_id
        for r in idents:
            if r["identity_key"] not in main_ident:
                conn.execute(
                    "INSERT INTO main.account_identities (platform, identity_key, account_id, persona_hint, linked_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (r["platform"], r["identity_key"], home_id, r["persona_hint"], r["linked_at"]),
                )
                main_ident[r["identity_key"]] = home_id
        for r in names:
            if r["name_key"] not in live_names:
                conn.execute(
                    "INSERT INTO main.player_names (name_key, account_id, confirmed) VALUES (?, ?, ?)",
                    (r["name_key"], home_id, confirmed),
                )
                live_names[r["name_key"]] = (home_id, confirmed)
                by_match.setdefault(storage.name_match_key(r["name_key"]), (home_id, confirmed))
    return mapping


class PlatformSession:
    """采集期轻量平台账号追踪：只在启动、游戏 PID 变化或大厅空闲每 10 秒复核，绝不进 0.3 秒对局循环。"""

    POLL_SECONDS = 10.0

    def __init__(self, conn, *, log=None, clock=time.monotonic, detector=None):
        self.conn = conn
        self.log = log or (lambda _msg: None)
        self.clock = clock
        self.detector = detector or platform_account.detect_current_account
        self.identity = None
        self.account_id = None
        self._last_check = None
        self._last_pids = None

    def _game_pids(self):
        return tuple(sorted(pid for pid, name in game_detect.processes() if name in game_detect.GAME_PROCESSES))

    def refresh(self, *, in_match=False, force=False, player_name=None):
        """刷新平台身份 对局中绝不探测 开关关了立刻清缓存身份"""
        if in_match:
            return self.account_id, self.identity, False
        if not platform_account.enabled():
            changed = self.identity is not None or self.account_id is not None
            self.identity = None
            self.account_id = None
            return None, None, changed
        now = self.clock()
        if not force and self._last_check is not None and now - self._last_check < self.POLL_SECONDS:
            return self.account_id, self.identity, False
        pids = self._game_pids()
        if not force and self._last_check is not None and pids == self._last_pids and self.identity is not None:
            self._last_check = now
            return self.account_id, self.identity, False
        self._last_check = now
        self._last_pids = pids
        try:
            detected = self.detector()
        except Exception:  # noqa: BLE001 平台探测失败优雅退回 OCR，绝不拖垮采集
            detected = None
        if detected is None:
            return self.account_id, self.identity, False
        prev_key = self.identity.identity_key if self.identity else None
        prev_acct = self.account_id
        acct_id = resolve_platform_account(self.conn, detected, player_name=player_name)
        changed = acct_id != prev_acct or detected.identity_key != prev_key
        self.identity = detected
        self.account_id = acct_id
        if changed:
            short = detected.identity_key.split(":", 1)[1][:6]
            label = PLATFORM_LABELS.get(detected.platform, detected.platform)
            self.log(f"平台账号：已锁定 {label} 档案 #{acct_id}（{short}）")
        return self.account_id, self.identity, changed
