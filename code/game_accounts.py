"""游戏账号一等档案与平台身份绑定 Schema v12 从 storage 抽离多账号核心逻辑

职责
- 建表与升级 建 game_accounts 与 account_identities 并给四张业务表补 account_id 列与索引
- 平台身份解析 同名不同 Steam 或 EA 账号分入独立 account_id 同平台改名自动归原档案
- 老玩家升级平滑挂接 首次未读到游戏名且存在未绑平台老账号时先暂挂 读到名字再绑 否则建待确认档案
- 单调编号分配 账号编号严格递增不复用 避免删号后串旧初始包数或展示名
- 跨连接只读缓存 按库文件变更计数和 WAL 状态缓存账号汇总 避免高频请求反复全表扫
- 采集期轻量跟踪 PlatformSession 只在启动 PID 变化或大厅空闲探测 绝不进对局 0.3 秒循环
"""

from contextlib import contextmanager
from datetime import datetime
import itertools
import os
from pathlib import Path
import sqlite3
import sys
import threading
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

_SP_COUNTER = itertools.count(1)
_CACHE_LOCK = threading.Lock()
_CACHE_EPOCH = 0
_ACCOUNTS_CACHE = {}
_PATH_ACCOUNTS_CACHE = {}
_CACHE_MAX = 16


def _now_text(now=None):
    return (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def invalidate_cache():
    """写库后立刻失效账号汇总与录像归属缓存"""
    global _CACHE_EPOCH
    with _CACHE_LOCK:
        _CACHE_EPOCH += 1
        _ACCOUNTS_CACHE.clear()
        _PATH_ACCOUNTS_CACHE.clear()
    rec_mod = sys.modules.get("recording_accounts")
    if rec_mod is not None:
        rec_mod._clear_video_owner_cache()


def file_change_stamp(path_str):
    """读取主库头 0 字节归一 WAL 与 shm 双镜像头指纹 供跨连接或跨进程缓存校验"""
    wal_path = path_str + "-wal"
    shm_path = path_str + "-shm"
    try:
        st = os.stat(path_str)
        with open(path_str, "rb") as f:
            header = f.read(28)
        change_counter = header[24:28] if len(header) >= 28 else b""
    except OSError:
        return None
    try:
        with open(wal_path, "rb") as wf:
            wal_st = os.fstat(wf.fileno())
            wal_size = wal_st.st_size
            wal_header = wf.read(32) if wal_size > 0 else b""
    except FileNotFoundError:
        wal_size = 0
        wal_header = b""
    except OSError:
        return None
    if wal_size == 0:
        # 此处有意为之 只读打开生成的 0 字节 WAL 不含事务帧 归一避免误伤零连库缓存
        wal_stamp = (0, 0, b"", b"")
    else:
        try:
            with open(shm_path, "rb") as sf:
                shm_hdr = sf.read(96)
        except OSError:
            # 此处有意为之 有未落盘 WAL 帧但 shm 缺失或不可读时返回 None 回退连库
            return None
        if len(shm_hdr) != 96 or shm_hdr[:48] != shm_hdr[48:96]:
            return None
        wal_stamp = (wal_st.st_ino, wal_size, wal_header, shm_hdr[:48])
    try:
        st_after = os.stat(path_str)
        with open(path_str, "rb") as f2:
            header_after = f2.read(28)
        counter_after = header_after[24:28] if len(header_after) >= 28 else b""
    except OSError:
        return None
    if (st_after.st_ino != st.st_ino or st_after.st_mtime_ns != st.st_mtime_ns
            or st_after.st_size != st.st_size or counter_after != change_counter):
        # 此处有意为之 读窗口内主库被 checkpoint 或替换时返回 None 回退连库
        return None
    return (st.st_ino, change_counter, st.st_mtime_ns, st.st_size, *wal_stamp)


_file_stamp = file_change_stamp


def db_change_stamp(conn):
    """返回当前连接可见数据的轻量变更指纹 事务中返回 None 表示跳过缓存"""
    if conn.in_transaction:
        return None
    db_file = ""
    for row in conn.execute("PRAGMA database_list").fetchall():
        if row[1] == "main":
            db_file = row[2] or ""
            break
    schema_version = conn.execute("PRAGMA schema_version").fetchone()[0]
    data_version = conn.execute("PRAGMA data_version").fetchone()[0]
    with _CACHE_LOCK:
        epoch = _CACHE_EPOCH
    if not db_file:
        return ("mem", id(conn), epoch, schema_version, data_version, conn.total_changes)
    stamp = _file_stamp(db_file)
    if stamp is None:
        return None
    return ("file", db_file, epoch, stamp, schema_version, data_version, conn.total_changes)


def path_change_stamp(db_file):
    """不打开 SQLite 连接 按主库头变更计数与 WAL 状态生成路径缓存指纹 供缩略图高频路由复用"""
    try:
        resolved = str(Path(db_file).resolve())
    except OSError:
        resolved = str(db_file)
    stamp = _file_stamp(resolved)
    if stamp is None:
        return None
    with _CACHE_LOCK:
        epoch = _CACHE_EPOCH
    return (os.path.normcase(resolved), epoch, stamp)


def cached_accounts_for_path(db_file):
    """零连接读取已缓存的账号列表 命中返回 (stamp, accounts) 未命中返回 (stamp, None)"""
    stamp = path_change_stamp(db_file)
    if stamp is None:
        return None, None
    with _CACHE_LOCK:
        hit = _PATH_ACCOUNTS_CACHE.get(stamp)
    return stamp, (_clone_accounts(hit) if hit is not None else None)


def _clone_accounts(items):
    return [
        {
            **a,
            "raw": list(a["raw"]),
            "names": list(a["names"]),
            "name_stats": [dict(s) for s in a["name_stats"]],
            "identities": [dict(i) for i in a["identities"]],
        }
        for a in items
    ]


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


def _has_index(conn, index_name, schema="main"):
    return conn.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type = 'index' AND name = ?", (index_name,)
    ).fetchone() is not None


def init_tables(conn):
    """幂等建表并确保四张业务表拥有 account_id 列与索引 可在事务内调用"""
    conn.execute(GAME_ACCOUNTS_TABLE)
    conn.execute(ACCOUNT_IDENTITIES_TABLE)
    pack_storage.init_pack_tables(conn)
    for table in ACCOUNT_TABLES:
        if _has_table(conn, table) and not _has_column(conn, table, "account_id"):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN account_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_identities_account ON account_identities (account_id)")
    for index, table in (("idx_matches_account", "matches"), ("idx_lobby_account", "lobby_readings"),
                         ("idx_seasons_account", "season_stats"), ("idx_packs_account", "pack_batches")):
        if _has_table(conn, table):  # 旧库升级时缺表先跳过 建表后由 init_tables 补齐
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index} ON {table} (account_id)")
    if _has_table(conn, "matches") and _has_column(conn, "matches", "ended_at"):
        conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_ended_at ON matches (ended_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_account_ended ON matches (account_id, ended_at)")


def migrate_v12(conn):
    """从旧版本升级到 v12 建表加列并回填 account_id 单账号老库自动认领未归属开箱"""
    import storage

    # 极旧库缺表缺列先幂等补齐 回填要读这些表
    for ddl in (storage.NAME_TABLE, storage.LOBBY_TABLE, storage.SEASON_TABLE):
        conn.execute(ddl)
    have = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    for name, kind in storage.COLUMNS.items():
        if name not in have and "PRIMARY KEY" not in kind.upper():
            conn.execute(f"ALTER TABLE matches ADD COLUMN {name} {kind}")
    init_tables(conn)
    if not conn.in_transaction:
        storage.sync_names(conn)
    else:
        _sync_legacy_names_in_tx(conn, storage)
    backfill_legacy_accounts(conn, storage)
    # 老单账号库升级自动把没认出名字的开箱归给唯一账号 免手动点一次认领
    # 写着别的名字的（小号开过箱、还没打过局）不动：等小号有局了 backfill_legacy_accounts 会归对
    live = _live_account_ids(conn)
    if len(live) == 1:
        sole = next(iter(live))
        conn.execute("UPDATE pack_batches SET account_id = ? WHERE account_id IS NULL AND player_name IS NULL", (sole,))
    invalidate_cache()


def _sync_legacy_names_in_tx(conn, storage_mod):
    """在外层升级事务内同步老库 player_names 不自行 commit"""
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
        confirmed_flag = int(not have_confirmed)
        acct_id = allocate_account_id(conn, confirmed=confirmed_flag)
        conn.execute("INSERT INTO player_names (name_key, account_id, confirmed) VALUES (?, ?, ?)",
                     (key, acct_id, confirmed_flag))
        matched[storage_mod.name_match_key(key)] = (acct_id, confirmed_flag)
        have_confirmed = True


def _ensure_tables(conn):
    """快速只读检查表与列是否就绪 避免普通查询触发 DDL 锁表"""
    if (
        _has_table(conn, "game_accounts")
        and _has_table(conn, "account_identities")
        and _has_column(conn, "matches", "account_id")
        and _has_column(conn, "pack_batches", "account_id")
    ):
        return
    init_tables(conn)


def _live_account_ids(conn, schema="main"):
    """返回在业务表 名字表 回收站 校准抵扣或平台绑定表中仍被引用的 account_id 集合"""
    live = set()
    for table in ("player_names", "account_identities", *ACCOUNT_TABLES, "deleted_matches", "calibration_offsets"):
        if _has_table(conn, table, schema=schema) and _has_column(conn, table, "account_id", schema=schema):
            live.update(
                r[0] for r in conn.execute(f"SELECT DISTINCT account_id FROM {schema}.{table} WHERE account_id IS NOT NULL")
            )
    return live


def allocate_account_id(conn, *, confirmed=1, created_at=None):
    """分配严格递增且不复用的账号编号 借助 AUTOINCREMENT 序列避免删号后复用旧号"""
    _ensure_tables(conn)
    ts = created_at or _now_text()
    with _tx(conn):
        live_max = max(_live_account_ids(conn, schema="main"), default=0)
        ga_max = conn.execute("SELECT COALESCE(MAX(account_id), 0) FROM main.game_accounts").fetchone()[0]
        seq = 0
        if _has_table(conn, "sqlite_sequence", schema="main"):
            row = conn.execute("SELECT seq FROM main.sqlite_sequence WHERE name = 'game_accounts'").fetchone()
            if row is not None and row[0] is not None:
                seq = row[0]
        floor = max(live_max, ga_max)
        if floor > seq:
            acct_id = floor + 1
            conn.execute(
                "INSERT INTO main.game_accounts (account_id, confirmed, created_at) VALUES (?, ?, ?)",
                (acct_id, int(bool(confirmed)), ts),
            )
        else:
            cur = conn.execute(
                "INSERT INTO main.game_accounts (confirmed, created_at) VALUES (?, ?)",
                (int(bool(confirmed)), ts),
            )
            acct_id = cur.lastrowid
    invalidate_cache()
    return acct_id


def prune_orphan_accounts(conn):
    """清理既无平台绑定 无名字登记也无业务数据的空壳 game_accounts 行"""
    _ensure_tables(conn)
    all_ga = {r[0] for r in conn.execute("SELECT account_id FROM game_accounts")}
    if not all_ga:
        return
    orphans = all_ga - _live_account_ids(conn)
    if not orphans:
        return
    with _tx(conn):
        conn.executemany("DELETE FROM game_accounts WHERE account_id = ?", [(aid,) for aid in orphans])
    invalidate_cache()


def backfill_legacy_accounts(conn, storage_mod=None):
    """同步 player_names 到 game_accounts 并为历史带名行回填 account_id 无变动时零写入"""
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

    # 综合 player_names matches 与回收站抵扣表判定多账号同名歧义 避免单边记录漏判串号
    platform_name_counts = {}
    for key, acct in name_to_account.items():
        platform_name_counts.setdefault(key, set()).add(acct)
    owner_tables = ["matches"]
    for extra in ("deleted_matches", "calibration_offsets"):
        if _has_table(conn, extra):
            owner_tables.append(extra)
    for table in owner_tables:
        for r in conn.execute(f"SELECT DISTINCT account_id, player_name FROM {table} "
                              "WHERE account_id IS NOT NULL AND player_name IS NOT NULL"):
            k = storage_mod.name_key(r["player_name"])
            platform_name_counts.setdefault(k, set()).add(r["account_id"])
            untagged_to_accounts.setdefault(storage_mod.untagged_key(r["player_name"]), set()).add(r["account_id"])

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

    with _tx(conn):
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
    invalidate_cache()


def _has_legacy_unlinked_accounts(conn):
    """是否存在尚未绑定任何平台身份的已确认活跃账号（含老库名字表与关开关后的原平台号）"""
    if conn.execute(
        "SELECT 1 FROM player_names p "
        "WHERE p.confirmed = 1 "
        "AND NOT EXISTS (SELECT 1 FROM account_identities i WHERE i.account_id = p.account_id) "
        "LIMIT 1"
    ).fetchone() is not None:
        return True
    live = _live_account_ids(conn)
    if not live:
        return False
    rows = conn.execute(
        "SELECT g.account_id FROM game_accounts g "
        "WHERE g.confirmed = 1 "
        "AND NOT EXISTS (SELECT 1 FROM account_identities i WHERE i.account_id = g.account_id)"
    ).fetchall()
    return any(r[0] in live for r in rows)


def resolve_recording_account_id(conn, *, match_id=None, player_name=None):
    """只读解析当前录像应写入的本机账号编号 仅唯一命中时返回 歧义或未知返回 None"""
    import storage

    if match_id is not None:
        row = conn.execute("SELECT account_id, player_name FROM matches WHERE match_id = ?", (match_id,)).fetchone()
        if row is not None:
            if row["account_id"] is not None:
                return row["account_id"]
            if not player_name and row["player_name"]:
                player_name = row["player_name"]
    if not (isinstance(player_name, str) and player_name.strip()):
        return None
    target_mk = storage.name_match_key(player_name)
    owners = set()
    for r in conn.execute("SELECT name_key, account_id FROM player_names"):
        if storage.name_match_key(r["name_key"]) == target_mk:
            owners.add(r["account_id"])
    for r in conn.execute(
        "SELECT DISTINCT account_id, player_name FROM matches WHERE account_id IS NOT NULL AND player_name IS NOT NULL"
    ):
        if storage.name_match_key(r["player_name"]) == target_mk:
            owners.add(r["account_id"])
    return owners.pop() if len(owners) == 1 else None


def resolve_platform_account(conn, identity, *, player_name=None, now=None, defer_without_name=False):
    """把 Steam 或 EA 脱敏身份解析为稳定本地 account_id 明文昵称绝不落库

    - 已绑定同一 identity_key 直接返回原 account_id 改名或同名绝不串
    - 首次见到时优先按游戏名再按内存昵称提示唯一匹配未绑同平台的已确认账号（含 player_names 与 matches）
    - 存在未绑平台的已确认活跃账号且尚未读到游戏名时 defer_without_name 为真则暂返回 None 等读到名字再绑
    - 存在未绑平台的已确认活跃账号且名字没对上时新建 confirmed=0 待确认档案 交由面板弹窗确认
    """
    import storage

    if identity is None:
        return None
    _ensure_tables(conn)
    ts = _now_text(now)
    persona = (identity.persona_hint or "").strip() or None
    existing = conn.execute(
        "SELECT account_id FROM account_identities WHERE identity_key = ?",
        (identity.identity_key,),
    ).fetchone()
    if existing is not None:
        return existing["account_id"]

    with _tx(conn):
        storage.sync_names(conn)
        backfill_legacy_accounts(conn, storage)
        occupied = {
            row[0] for row in conn.execute(
                "SELECT account_id FROM account_identities WHERE platform = ?", (identity.platform,)
            )
        }
        # 综合 player_names 与已确认 game_accounts 的 matches 名字：关开关清绑定后再打开不另建空号
        candidate_pairs = [
            (row["name_key"], row["account_id"])
            for row in conn.execute("SELECT name_key, account_id FROM player_names WHERE confirmed = 1")
        ]
        candidate_pairs.extend(
            (row["player_name"], row["account_id"])
            for row in conn.execute(
                "SELECT DISTINCT m.player_name, m.account_id FROM matches m "
                "JOIN game_accounts g ON g.account_id = m.account_id "
                "WHERE g.confirmed = 1 AND m.account_id IS NOT NULL AND m.player_name IS NOT NULL"
            )
        )

        def _unique_match(hint):
            if not (isinstance(hint, str) and hint.strip()):
                return None
            candidates = {
                acct_id for name_val, acct_id in candidate_pairs
                if acct_id not in occupied and storage.same_name(name_val, hint)
            }
            return candidates.pop() if len(candidates) == 1 else None

        matched_id = _unique_match(player_name)
        if matched_id is None:
            matched_id = _unique_match(persona)

        if matched_id is not None:
            account_id = matched_id
            conn.execute(
                "INSERT OR IGNORE INTO game_accounts (account_id, confirmed, created_at) VALUES (?, 1, ?)",
                (account_id, ts),
            )
        else:
            has_legacy = _has_legacy_unlinked_accounts(conn)
            has_name = isinstance(player_name, str) and bool(player_name.strip())
            if defer_without_name and has_legacy and not has_name:
                return None
            confirmed_flag = 0 if has_legacy else 1
            account_id = allocate_account_id(conn, confirmed=confirmed_flag, created_at=ts)

        # persona_hint 始终存 NULL 明文昵称只在内存用于匹配不落库
        conn.execute(
            "INSERT INTO account_identities (platform, identity_key, account_id, persona_hint, linked_at) "
            "VALUES (?, ?, ?, NULL, ?)",
            (identity.platform, identity.identity_key, account_id, ts),
        )
    invalidate_cache()
    return account_id


def clear_identities(conn):
    """用户关闭平台账号识别时清空已保存的平台绑定哈希并清理无数据的空壳账号"""
    _ensure_tables(conn)
    with _tx(conn):
        cur = conn.execute("DELETE FROM account_identities")
        removed = cur.rowcount
    prune_orphan_accounts(conn)
    invalidate_cache()
    return removed


def account_identities(conn, account_id=None):
    """返回账号绑定的平台身份摘要 仅含脱敏短前缀绝无原始 ID"""
    sql = "SELECT platform, identity_key, account_id, linked_at FROM account_identities"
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
            "linked_at": row["linked_at"],
        }
        out.setdefault(row["account_id"], []).append(item)
    return out.get(account_id, []) if account_id is not None else out


def list_accounts(conn):
    """汇总所有游戏账号档案 兼容原 storage.accounts 返回结构并附带跨连接缓存"""
    import storage

    _ensure_tables(conn)
    cache_key = db_change_stamp(conn)
    if cache_key is not None:
        with _CACHE_LOCK:
            cached = _ACCOUNTS_CACHE.get(cache_key)
        if cached is not None:
            return _clone_accounts(cached)

    storage.sync_names(conn)
    backfill_legacy_accounts(conn, storage)
    read_key = db_change_stamp(conn)

    ga_rows = {
        r["account_id"]: {"confirmed": bool(r["confirmed"]), "created_at": r["created_at"]}
        for r in conn.execute("SELECT account_id, confirmed, created_at FROM game_accounts")
    }
    id_map = account_identities(conn)
    name_table = {r["name_key"]: (r["account_id"], bool(r["confirmed"])) for r in conn.execute("SELECT * FROM player_names")}

    # 同名归属多个 account_id 时未归属对局不猜测计入 综合 player_names 与 matches 两源判定
    name_owners = {}
    for key, (acct_id, _) in name_table.items():
        name_owners.setdefault(key, set()).add(acct_id)
    for r in conn.execute(
        "SELECT DISTINCT account_id, player_name FROM matches WHERE account_id IS NOT NULL AND player_name IS NOT NULL"
    ):
        name_owners.setdefault(storage.name_key(r["player_name"]), set()).add(r["account_id"])
    has_deleted = _has_table(conn, "deleted_matches")
    if has_deleted:
        for r in conn.execute(
            "SELECT DISTINCT account_id, player_name FROM deleted_matches "
            "WHERE account_id IS NOT NULL AND player_name IS NOT NULL"
        ):
            name_owners.setdefault(storage.name_key(r["player_name"]), set()).add(r["account_id"])
    ambiguous_keys = {k for k, aids in name_owners.items() if len(aids) > 1}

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

    for r in conn.execute(
        "SELECT account_id, player_name, COUNT(*) AS games, MIN(ended_at) AS first, MAX(ended_at) AS last "
        "FROM matches WHERE account_id IS NOT NULL OR player_name IS NOT NULL "
        "GROUP BY account_id, player_name"
    ):
        acct_id = r["account_id"]
        confirmed = True
        if acct_id is None and r["player_name"]:
            key = storage.name_key(r["player_name"])
            if key in ambiguous_keys or key not in name_table:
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

    if has_deleted:
        for r in conn.execute(
            "SELECT account_id, player_name, MIN(ended_at) AS first, MAX(ended_at) AS last "
            "FROM deleted_matches WHERE account_id IS NOT NULL OR player_name IS NOT NULL "
            "GROUP BY account_id, player_name"
        ):
            acct_id = r["account_id"]
            confirmed = True
            if acct_id is None and r["player_name"]:
                key = storage.name_key(r["player_name"])
                if key in ambiguous_keys or key not in name_table:
                    continue
                acct_id, confirmed = name_table[key]
            if acct_id is None:
                continue
            last = r["last"] or ""
            first = r["first"] or ""
            a = _slot(acct_id, confirmed_hint=confirmed, first_hint=first)
            if first and (not a["first"] or first < a["first"]):
                a["first"] = first
            if last > a["last"]:
                a["last"] = last
            if r["player_name"]:
                if r["player_name"] not in a["raw"]:
                    a["raw"].append(r["player_name"])
                key = storage.name_key(r["player_name"])
                one = a["per_name"].setdefault(key, {"name": r["player_name"], "games": 0, "last": ""})
                if last >= one["last"]:
                    one["name"], one["last"] = r["player_name"], last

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
            if a["identities"]:
                first_id = a["identities"][0]
                primary_name = f"{first_id['label']} 账号 {first_id['short']}"
            else:
                primary_name = f"账号 #{a['id']}"
            names = []
        result.append({**a, "name": primary_name, "names": names, "name_stats": stats})

    post_key = db_change_stamp(conn)
    if read_key is not None and post_key == read_key:
        snapshot = _clone_accounts(result)
        path_key = None
        if post_key[0] == "file":
            try:
                norm_path = os.path.normcase(str(Path(post_key[1]).resolve()))
            except OSError:
                norm_path = os.path.normcase(post_key[1])
            path_key = (norm_path, post_key[2], post_key[3])
        with _CACHE_LOCK:
            if _CACHE_EPOCH == post_key[2]:
                if len(_ACCOUNTS_CACHE) >= _CACHE_MAX:
                    _ACCOUNTS_CACHE.pop(next(iter(_ACCOUNTS_CACHE)))
                _ACCOUNTS_CACHE[post_key] = snapshot
                if path_key is not None:
                    if len(_PATH_ACCOUNTS_CACHE) >= _CACHE_MAX:
                        _PATH_ACCOUNTS_CACHE.pop(next(iter(_PATH_ACCOUNTS_CACHE)))
                    _PATH_ACCOUNTS_CACHE[path_key] = snapshot
    return result


def sync_name_move(conn, name_key_val, old_account_id, new_account_id):
    """在 answer_name 改归属或拆分时同步更新业务表的 account_id 与 game_accounts"""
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
        for table in ("deleted_matches", "calibration_offsets"):
            if _has_table(conn, table):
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
            or (_has_table(conn, "deleted_matches")
                and conn.execute("SELECT 1 FROM deleted_matches WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone())
            or (_has_table(conn, "calibration_offsets")
                and conn.execute("SELECT 1 FROM calibration_offsets WHERE account_id = ? LIMIT 1", (old_account_id,)).fetchone())
        )
        if not has_left:
            conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (old_account_id,))
    invalidate_cache()


def merge_accounts(conn, source_id, target_id):
    """把 source_id 游戏账号完整合并到 target_id 支持 Steam 与 EA 跨端同一号合并"""
    if source_id == target_id:
        return False
    _ensure_tables(conn)
    with _tx(conn):
        exists = {
            r[0] for r in conn.execute(
                "SELECT account_id FROM game_accounts WHERE account_id IN (?, ?)", (source_id, target_id)
            )
        }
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
        for table in ("deleted_matches", "calibration_offsets"):
            if _has_table(conn, table):
                conn.execute(f"UPDATE {table} SET account_id = ? WHERE account_id = ?", (target_id, source_id))
        conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (source_id,))
    invalidate_cache()
    return True


def _quarantine_ambiguous_unowned(conn, account_id, storage_mod):
    """同名两号删掉其一时，把同名未归属旧记录隔离到独立待确认档案，防止幸存同名号吞并。"""
    owner_tables = ["matches"]
    for extra in ("deleted_matches", "calibration_offsets"):
        if _has_table(conn, extra):
            owner_tables.append(extra)
    deleted_mkeys = {
        storage_mod.name_match_key(r[0])
        for r in conn.execute("SELECT name_key FROM player_names WHERE account_id = ?", (account_id,))
    }
    for table in owner_tables:
        deleted_mkeys.update(
            storage_mod.name_match_key(r[0])
            for r in conn.execute(
                f"SELECT DISTINCT player_name FROM {table} WHERE account_id = ? AND player_name IS NOT NULL",
                (account_id,),
            )
        )
    if not deleted_mkeys:
        return
    other_mkeys = {
        storage_mod.name_match_key(r[0])
        for r in conn.execute("SELECT name_key FROM player_names WHERE account_id != ?", (account_id,))
    }
    for table in owner_tables:
        other_mkeys.update(
            storage_mod.name_match_key(r[0])
            for r in conn.execute(
                f"SELECT DISTINCT player_name FROM {table} WHERE account_id IS NOT NULL "
                "AND account_id != ? AND player_name IS NOT NULL",
                (account_id,),
            )
        )
    shared = deleted_mkeys & other_mkeys
    if not shared:
        return
    pending_rows = []
    for table, id_col in (("matches", "match_id"), ("lobby_readings", "reading_id"),
                          ("season_stats", "stat_id"), ("pack_batches", "batch_id"),
                          ("deleted_matches", "match_id"), ("calibration_offsets", "match_id")):
        if not (_has_table(conn, table) and _has_column(conn, table, "account_id")):
            continue
        for r in conn.execute(f"SELECT {id_col}, player_name FROM {table} WHERE account_id IS NULL AND player_name IS NOT NULL"):
            if storage_mod.name_match_key(r["player_name"]) in shared:
                pending_rows.append((table, id_col, r[id_col]))
    if not pending_rows:
        return
    quarantine_id = allocate_account_id(conn, confirmed=0)
    for table, id_col, row_id in pending_rows:
        conn.execute(f"UPDATE {table} SET account_id = ? WHERE {id_col} = ?", (quarantine_id, row_id))


def delete_account(conn, account_id, *, pack_receipts=None, deleted_rows=None):
    """按 account_id 精准删除一个游戏账号的全部数据 不影响同名但不同 account_id 的账号"""
    import storage

    _ensure_tables(conn)
    storage.sync_names(conn)
    backfill_legacy_accounts(conn, storage)
    trashed = []
    with _tx(conn):
        _quarantine_ambiguous_unowned(conn, account_id, storage)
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
        if _has_table(conn, "deleted_matches"):
            trashed = conn.execute(
                "SELECT match_id, evidence_path FROM deleted_matches WHERE account_id = ? AND evidence_path IS NOT NULL",
                (account_id,),
            ).fetchall()
            conn.execute("DELETE FROM deleted_matches WHERE account_id = ?", (account_id,))
        if _has_table(conn, "calibration_offsets"):
            conn.execute("DELETE FROM calibration_offsets WHERE account_id = ?", (account_id,))
        conn.executemany("DELETE FROM lobby_readings WHERE reading_id = ?", [(r["reading_id"],) for r in lobby])
        conn.executemany("DELETE FROM season_stats WHERE stat_id = ?", [(r["stat_id"],) for r in seasons])
        packs, receipts = pack_storage.delete_account_packs(conn, account_id=account_id)
        conn.execute("DELETE FROM account_identities WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM player_names WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM game_accounts WHERE account_id = ?", (account_id,))
    invalidate_cache()
    if pack_receipts is not None:
        pack_receipts.extend(receipts)
    if deleted_rows is not None:
        deleted_rows.extend(trashed)
    return matches, {"matches": len(matches), "lobby": len(lobby), "seasons": len(seasons), "packs": packs}


def unowned_pack_count(conn):
    """未归属开箱记录批数"""
    _ensure_tables(conn)
    return conn.execute("SELECT COUNT(*) FROM pack_batches WHERE account_id IS NULL").fetchone()[0]


def claim_unowned_packs(conn, target_account_id, *, batch_ids=None):
    """把未归属开箱记录认领到指定游戏账号 返回认领批数"""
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
            ids = [int(i) for i in batch_ids if 1 <= int(i) <= 2 ** 63 - 1]
            if not ids:
                return 0
            marks = ", ".join("?" for _ in ids)
            cur = conn.execute(
                f"UPDATE pack_batches SET account_id = ?, player_name = COALESCE(player_name, ?) "
                f"WHERE account_id IS NULL AND batch_id IN ({marks})",
                (target_account_id, fallback_name, *ids),
            )
        changed = cur.rowcount
    if changed:
        invalidate_cache()
    return changed


def _name_owners(conn, schema):
    """{名字: {账号编号}}，综合 player_names、对局、回收站与校准抵扣：开着平台识别时打的局，名字不登记进 player_names"""
    import storage

    owners = {}
    base_sql = (
        f"SELECT name_key AS name, account_id FROM {schema}.player_names UNION "
        f"SELECT player_name AS name, account_id FROM {schema}.matches "
        "WHERE account_id IS NOT NULL AND player_name IS NOT NULL"
    )
    full_sql = (
        f"{base_sql} UNION "
        f"SELECT player_name AS name, account_id FROM {schema}.deleted_matches "
        "WHERE account_id IS NOT NULL AND player_name IS NOT NULL UNION "
        f"SELECT player_name AS name, account_id FROM {schema}.calibration_offsets "
        "WHERE account_id IS NOT NULL AND player_name IS NOT NULL"
    )
    try:
        rows = conn.execute(full_sql)
    except sqlite3.OperationalError:
        rows = conn.execute(base_sql)
    for r in rows:
        owners.setdefault(storage.name_key(r["name"]), set()).add(r["account_id"])
    return owners


def name_homes(conn):
    """云备份合并用：{名字: 这台电脑的账号编号}。只收两边都只归一个号的名字；云端那个号带着平台绑定的不收，照绑定走"""
    bound = set()
    if platform_account.enabled() and _has_table(conn, "account_identities", schema="src"):
        bound = {r[0] for r in conn.execute("SELECT account_id FROM src.account_identities")}
    src = _name_owners(conn, "src")
    return {name: next(iter(ids)) for name, ids in _name_owners(conn, "main").items()
            if len(ids) == 1 and len(src.get(name, ())) == 1 and not src[name] & bound}


def merge_from_src(conn, *, allow_identities=None):
    """云备份合并时合并账号档案与平台绑定 优先按 identity_key 跨电脑对齐 再回退 player_names"""
    import storage

    if allow_identities is None:
        allow_identities = platform_account.enabled()
    now = _now_text()
    main_ident = {
        r["identity_key"]: r["account_id"]
        for r in conn.execute("SELECT identity_key, account_id FROM main.account_identities")
    } if allow_identities else {}
    live_names = {
        r["name_key"]: (r["account_id"], r["confirmed"])
        for r in conn.execute("SELECT name_key, account_id, confirmed FROM main.player_names")
    }
    # 认人用的名字比 player_names 多：开着平台识别时打的局，名字只在对局里
    main_confirmed = {r["account_id"]: int(r["confirmed"])
                      for r in conn.execute("SELECT account_id, confirmed FROM main.game_accounts")}
    known = {name: (next(iter(ids)), main_confirmed.get(next(iter(ids)), 1))
             for name, ids in _name_owners(conn, "main").items() if len(ids) == 1}
    known.update(live_names)
    by_match = {}
    for key, value in known.items():
        by_match.setdefault(storage.name_match_key(key), value)
    src_known = {}
    for name, ids in _name_owners(conn, "src").items():
        for src_id in ids:
            src_known.setdefault(src_id, []).append(name)
    # 同一局在这台电脑归哪个号，最可靠：改过名字归属、关过平台识别的也对得上
    same_games = {}
    for r in conn.execute("SELECT DISTINCT s.account_id AS src_id, m.account_id AS main_id FROM src.matches s "
                          "JOIN main.matches m ON m.ended_at = s.ended_at AND m.started_at IS s.started_at "
                          "AND m.player_name IS s.player_name WHERE s.account_id IS NOT NULL AND m.account_id IS NOT NULL"):
        same_games.setdefault(r["src_id"], set()).add(r["main_id"])

    src_has_ga = _has_table(conn, "game_accounts", schema="src")
    src_has_id = allow_identities and _has_table(conn, "account_identities", schema="src")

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
    mapping = {}

    for src_id in all_src_ids:
        idents = src_idents.get(src_id, [])
        names = src_names.get(src_id, [])
        home_id = next((main_ident[r["identity_key"]] for r in idents if r["identity_key"] in main_ident), None)
        confirmed = 1 if idents else (
            int(src_ga[src_id]["confirmed"]) if src_id in src_ga
            else max((int(r["confirmed"]) for r in names), default=1)
        )
        if home_id is None and len(same_games.get(src_id, ())) == 1:
            home_id = next(iter(same_games[src_id]))
            confirmed = main_confirmed.get(home_id, confirmed)
        if home_id is None and not idents:
            keys = src_known.get(src_id, ())
            found_name = next((known[k] for k in keys if k in known), None) \
                or next((by_match[storage.name_match_key(k)] for k in keys if storage.name_match_key(k) in by_match), None)
            if found_name is not None:
                home_id, confirmed = found_name
        if home_id is None:
            created = src_ga[src_id]["created_at"] if src_id in src_ga else now
            home_id = allocate_account_id(conn, confirmed=confirmed, created_at=created)
        mapping[src_id] = home_id
        for r in idents:
            if r["identity_key"] not in main_ident:
                conn.execute(
                    "INSERT INTO main.account_identities (platform, identity_key, account_id, persona_hint, linked_at) "
                    "VALUES (?, ?, ?, NULL, ?)",
                    (r["platform"], r["identity_key"], home_id, r["linked_at"]),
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
    invalidate_cache()
    return mapping


class PlatformSession:
    """采集期轻量平台账号追踪 只在启动 PID 变化或大厅空闲低频复核 绝不进对局循环"""

    POLL_SECONDS = 10.0
    RETRY_BACKOFF_SECONDS = 30.0

    def __init__(self, conn, *, log=None, clock=time.monotonic, detector=None):
        self.conn = conn
        self.log = log or (lambda _msg: None)
        self.clock = clock
        self.detector = detector or platform_account.detect_current_account
        self.identity = None
        self.account_id = None
        self._pending_identity = None
        self._last_check = None
        self._last_pids = None
        self._retry_after = 0.0

    def _game_pids(self):
        return tuple(sorted(pid for pid, name in game_detect.processes() if name in game_detect.GAME_PROCESSES))

    def _bind(self, detected, *, player_name, defer_without_name):
        prev_key = self.identity.identity_key if self.identity else None
        prev_acct = self.account_id
        try:
            acct_id = resolve_platform_account(
                self.conn, detected, player_name=player_name, defer_without_name=defer_without_name
            )
        except sqlite3.Error as err:
            self.log(f"平台账号：写入档案失败，暂按游戏名记录（{err}）")
            self.identity = None
            self.account_id = None
            self._pending_identity = None
            # 锁库报错耗完 busy_timeout 后必须退避，防止下一帧立刻重试反复卡住主循环
            failed_at = self.clock()
            self._last_check = failed_at
            self._retry_after = failed_at + self.RETRY_BACKOFF_SECONDS
            return None, None, prev_acct is not None
        self._retry_after = 0.0
        self._last_check = self.clock()
        if acct_id is None:
            # 老账号未绑平台且暂未读到游戏名 先暂挂身份等名字出现再绑定
            self._pending_identity = detected
            self.identity = detected
            self.account_id = None
            return None, detected, prev_acct is not None
        self._pending_identity = None
        changed = acct_id != prev_acct or detected.identity_key != prev_key
        self.identity = detected
        self.account_id = acct_id
        if changed:
            short = detected.identity_key.split(":", 1)[1][:6]
            label = PLATFORM_LABELS.get(detected.platform, detected.platform)
            self.log(f"平台账号：已锁定 {label} 档案 #{acct_id}（{short}）")
        return self.account_id, self.identity, changed

    def ensure_resolved(self, player_name=None):
        """开箱等落盘动作前若仍有暂挂身份则立即落地为待确认或已匹配档案"""
        if self.account_id is not None:
            return self.account_id
        if self._pending_identity is None or not platform_account.enabled():
            return None
        if self.clock() < self._retry_after:
            return None
        acct_id, _, _ = self._bind(self._pending_identity, player_name=player_name, defer_without_name=False)
        return acct_id

    def refresh(self, *, in_match=False, force=False, player_name=None):
        """刷新平台身份 对局中绝不探测 关开关或探测落空时清旧身份"""
        if in_match:
            return self.account_id, self.identity, False
        if not platform_account.enabled():
            changed = self.identity is not None or self.account_id is not None or self._pending_identity is not None
            self.identity = None
            self.account_id = None
            self._pending_identity = None
            self._retry_after = 0.0
            return None, None, changed
        now = self.clock()
        if not force and now < self._retry_after:
            return self.account_id, self.identity, False
        if self._pending_identity is not None and isinstance(player_name, str) and player_name.strip():
            return self._bind(self._pending_identity, player_name=player_name, defer_without_name=False)
        pids = self._game_pids()
        pids_changed = self._last_pids is not None and pids != self._last_pids
        if not force and not pids_changed:
            if self._last_check is not None and now - self._last_check < self.POLL_SECONDS:
                return self.account_id, self.identity, False
            if self._last_check is not None and self.identity is not None:
                self._last_check = now
                return self.account_id, self.identity, False
        self._last_check = now
        self._last_pids = pids
        try:
            detected = self.detector()
        except Exception:  # noqa: BLE001 平台探测失败优雅退回游戏名 绝不拖垮采集
            detected = None
        if detected is None:
            changed = self.identity is not None or self.account_id is not None or self._pending_identity is not None
            self.identity = None
            self.account_id = None
            self._pending_identity = None
            return None, None, changed
        return self._bind(detected, player_name=player_name, defer_without_name=True)
