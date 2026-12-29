"""云备份（2026-12-01，账户系统第一版）：登录了 Evo 账户（account.py），
就把整个数据库压缩以后传到账户服务器（server/account/worker.js），换电脑、重装以后能拿回来。没登录一个请求都不发。

- 第一版是"整个数据库备份、换电脑时恢复"（用户点头的计划）。两台电脑自动来回同步（一局一局同步）不做（用户 12-01 说没兴趣）
- 什么时候传：托盘程序启动 2 分钟（开机自启 5 分钟）后看一次，之后每 30 分钟看一次；登录了、Apex 没开着、
  离上次传超过 EVERY_HOURS 小时、数据库又变了才传。账户页点"立即备份"时马上传。一次一般几百 KB
- 传什么：一个 tar.gz，里面是 evo.db（SQLite 自己的备份功能复制的，正在写也不会复制到写了一半的）和 extras.json
  （存在 settings.json、不在数据库里的：游戏账号的展示名、"打开 Evo 时先看"），恢复时一起放回。不传截图、录像、日志、设置
- 有没有变：记下上次传的那份的 SHA-256（settings.json 的 backup_last），一样就不传
- 服务器上每台电脑每天留一份、只留最近 7 份；按设备编号分开（account.device_id：登录时也存进了 account_login.bin，
  所以 settings.json 里的编号丢了、重装以后也照样是对得上的那一个，不用重新收验证码），恢复时选哪台电脑的
- 恢复（账户页"从云端恢复…"）：下载 → 解开 → 核对（SQLite 打得开、完整性检查通过、有对局表）→ 先把这台电脑现在的数据库
  另存一份（evo.db.bak-restore-时间）→ 用 SQLite 的备份功能把下载的那份整个写进现在的数据库（不换文件，托盘和窗口开着的连接照样能用）
  → 放回展示名。Apex 开着时不能恢复（记录程序可能正在写）
- 合并（2026-12-01 用户要的，账户页恢复弹窗的"合并进来"）：那一份里这台电脑没有的局加进来（开始、结束时间和玩家名一样算
  同一局），这台电脑已有的不动，同一局两边不一样时以这台电脑为准；回大厅读到的段位、赛季数据也加没有的；游戏名归账号
  合在一起。合并前另存 evo.db.bak-merge-时间，合完重新跑一遍大厅校准。见 merge()

用法：python code/cloud_backup.py   → 打印这时候备份会传什么（不联网）
"""

import gzip
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import threading
import time
import urllib.parse
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

import account
import account_store
import app_settings
import game_accounts
import game_detect
import modes
import pack_storage
import platform_account
import storage
from account import AccountError

LAST_KEY = "backup_last"
LAST_BY_ACCOUNT_KEY = "backup_last_by_account"
DISPLAY_NAMES_KEY = "account_display_names"      # 同 panel_common.ACCOUNT_DISPLAY_NAMES_KEY：{数据库文件名: {账号编号: 展示名}}
DEFAULT_VIEW_KEY = "account_default_view"        # "打开 Evo 时先看"：{数据库文件名: "recent" | "all" | 账号编号}
FIRST_DELAY, FIRST_DELAY_BACKGROUND = 120, 300
CHECK_EVERY = 30 * 60
EVERY_HOURS = 3
MAX_ARCHIVE = 50 * 1024 * 1024                   # 同服务器的 MAX_BACKUP
UPLOAD_TIMEOUT = 120
_stamp_lock = threading.Lock()  # 保护空闲指纹缓存 仅做纯内存字典读写
_idle_stamps = {}  # 账户编号与规范化库路径到上次确认无变更时的指纹


def _extras(db_path):
    names = app_settings.get(DISPLAY_NAMES_KEY, {})
    view = app_settings.get(DEFAULT_VIEW_KEY, {})
    return {"display_names": (names.get(db_path.name) if isinstance(names, dict) else None) or {},
            "default_view": (view.get(db_path.name) if isinstance(view, dict) else None),
            "pack_pity_base": pack_storage.pity_bases(db_path.name)}


def _extras_bytes(db_path):
    return json.dumps(_extras(db_path), ensure_ascii=False, sort_keys=True).encode("utf-8")


def _stamp_key(db_path):
    """规范化库路径作为空闲指纹缓存键 支持多账户独立库隔离"""
    try:
        resolved = str(Path(db_path).resolve())
    except OSError:
        resolved = str(db_path)
    return os.path.normcase(resolved)


def _idle_fingerprint(db_path, acct_id, before_hash, db_stamp=None):
    """不打开 SQLite 连接组合库文件状态与 extras 摘要和上次哈希 任一缺失返回 None fail-closed"""
    if not before_hash:
        return None
    if db_stamp is None:
        db_stamp = game_accounts.path_change_stamp(db_path)
    if db_stamp is None:
        return None
    extras_digest = hashlib.sha256(_extras_bytes(db_path)).hexdigest()
    return (db_stamp, extras_digest, acct_id, before_hash)


def _record_idle_stamp(cache_key, db_path, acct_id, expected_hash, pre_db_stamp, expected_extras_digest):
    """仅当快照或上传期间库文件与 extras 均未变化时写回缓存 否则清除防掩盖并发写入"""
    post_db_stamp = game_accounts.path_change_stamp(db_path)
    if pre_db_stamp is not None and post_db_stamp == pre_db_stamp:
        post_stamp = _idle_fingerprint(db_path, acct_id, expected_hash, db_stamp=post_db_stamp)
        if post_stamp is not None and post_stamp[1] == expected_extras_digest:
            with _stamp_lock:
                _idle_stamps[cache_key] = post_stamp
            return
    with _stamp_lock:
        _idle_stamps.pop(cache_key, None)


def _resolve_db(db_path, account_id=None):
    if db_path is not None:
        return Path(db_path)
    if account_id is not None:
        return account_store.db_for(account_id)
    return account_store.active_db()


def _prepare_snapshot(db_path):
    """复制并清理本地归属元数据后计算内容摘要 返回原始库字节、extras 字节与元信息字典"""
    db_path = _resolve_db(db_path)
    storage.connect(db_path).close()
    with tempfile.TemporaryDirectory(prefix="evo-backup-") as folder:
        copy = Path(folder) / "evo.db"
        source = sqlite3.connect(db_path, timeout=storage.SQLITE_TIMEOUT)
        try:
            storage.backup_db(source, copy)
        finally:
            source.close()
        check = sqlite3.connect(copy, timeout=storage.SQLITE_TIMEOUT)
        try:
            # 去掉仅限本机的归属元数据并整理副本 防本机元信息进云端且哈希稳定
            check.execute(f"DROP TABLE IF EXISTS {account_store.META_TABLE}")
            check.commit()
            check.execute("VACUUM")
            matches, last_at = check.execute("SELECT COUNT(*), MAX(COALESCE(ended_at, started_at)) FROM matches").fetchone()
            schema = check.execute("PRAGMA user_version").fetchone()[0]
        finally:
            check.close()
        raw = copy.read_bytes()
    extras = _extras_bytes(db_path)
    digest = hashlib.sha256(raw + b"\0" + extras).hexdigest()
    return raw, extras, {"hash": digest, "matches": matches or 0, "last": last_at or "", "schema": schema}


def _compress_snapshot(raw, extras):
    """将数据库快照与 extras 打包为确定性 tar.gz 字节"""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", compresslevel=6, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, data in (("evo.db", raw), ("extras.json", extras)):
                info = tarfile.TarInfo(name)
                info.size, info.mtime = len(data), 0
                tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def make_archive(db_path=None):
    """把数据库复制一份、打成 tar.gz。返回 (压缩包的字节, 信息 {"hash", "matches", "last", "schema"})。"""
    raw, extras, info = _prepare_snapshot(db_path)
    return _compress_snapshot(raw, extras), info


def last(account_id=None):
    """返回上次备份记录 按 Evo 账户隔离"""
    me = account.state() if account_id is None else {"id": account_id}
    acct_id = me["id"] if me else None
    legacy = app_settings.get(LAST_KEY)
    if isinstance(legacy, dict):
        legacy_owner = legacy.get("account_id")
        if acct_id is None or legacy_owner == acct_id or (legacy_owner is None and account_store.primary_owner() in (None, acct_id)):
            return legacy
    if acct_id is not None:
        by_acct = app_settings.get(LAST_BY_ACCOUNT_KEY)
        if isinstance(by_acct, dict) and isinstance(by_acct.get(acct_id), dict):
            return by_acct[acct_id]
    return None


def _save_last(account_id, entry):
    record = {**entry, "account_id": account_id}
    app_settings.set_value(LAST_KEY, record)

    def _put(current):
        data = dict(current) if isinstance(current, dict) else {}
        data[account_id] = record
        return data

    app_settings.update_value(LAST_BY_ACCOUNT_KEY, _put)


def clear_last(account_id=None):
    if account_id is None:
        me = account.state()
        account_id = me["id"] if me else None
    legacy = app_settings.get(LAST_KEY)
    if account_id is None or (isinstance(legacy, dict) and legacy.get("account_id") in (None, account_id)):
        app_settings.set_value(LAST_KEY, None)
    if account_id is not None:
        def _drop(current):
            if not isinstance(current, dict) or account_id not in current:
                return current
            data = dict(current)
            data.pop(account_id, None)
            return data

        app_settings.update_value(LAST_BY_ACCOUNT_KEY, _drop)
    with _stamp_lock:
        if account_id is None:
            _idle_stamps.clear()
        else:
            for key in [k for k in _idle_stamps if k[0] == account_id]:
                _idle_stamps.pop(key, None)


def backup_now(force=False, db_path=None):
    """传一份备份。没登录返回 None；数据库和上次传的一样（force=False 时）返回 {"ok": True, "skipped": True}；
    传了返回 {"ok": True, "matches", "size"}。出错抛 AccountError。"""
    me = account.state()
    if me is None:
        return None
    acct_id = me["id"]
    dev_id = account.device_id()
    db_path = _resolve_db(db_path, acct_id)
    account_store.assert_db_belongs_to(acct_id, db_path)
    before = last(acct_id)
    before_hash = before.get("hash") if isinstance(before, dict) else None
    cache_key = (acct_id, _stamp_key(db_path))
    pre_db_stamp = game_accounts.path_change_stamp(db_path)
    if not force and before_hash:
        stamp = _idle_fingerprint(db_path, acct_id, before_hash, db_stamp=pre_db_stamp)
        if stamp is not None:
            with _stamp_lock:
                hit = _idle_stamps.get(cache_key) == stamp
            if hit:
                return {"ok": True, "skipped": True, "matches": before.get("matches", 0), "size": before.get("size", 0)}
    raw, extras, info = _prepare_snapshot(db_path)
    extras_digest = hashlib.sha256(extras).hexdigest()
    if not force and before_hash == info["hash"]:
        _record_idle_stamp(cache_key, db_path, acct_id, before_hash, pre_db_stamp, extras_digest)
        return {"ok": True, "skipped": True, "matches": info["matches"], "size": before.get("size", 0)}
    data = _compress_snapshot(raw, extras)
    if len(data) > MAX_ARCHIVE:
        raise AccountError(account.ERRORS["too_big"], code="too_big")
    reply = account.call("PUT", "/v1/backup", data=data, timeout=UPLOAD_TIMEOUT, account_id=acct_id, headers={
        "Content-Type": "application/gzip", "X-Evo-Device": dev_id,  # 登录时存进 account_login.bin 的那一个
        "X-Evo-Label": urllib.parse.quote(account.device_label()), "X-Evo-Matches": str(info["matches"]),
        "X-Evo-Last": str(info["last"])[:32], "X-Evo-Version": storage.APP_VERSION, "X-Evo-Schema": str(info["schema"])})
    _save_last(acct_id, {"hash": info["hash"], "at": datetime.now().isoformat(timespec="seconds"),
                         "matches": info["matches"], "size": len(data), "day": reply.get("day")})
    _record_idle_stamp(cache_key, db_path, acct_id, info["hash"], pre_db_stamp, extras_digest)
    return {"ok": True, "matches": info["matches"], "size": len(data)}


def due(now=None):
    """托盘该不该传了：登录了、Apex 没开着、离上次传超过 EVERY_HOURS 小时（没传过就该传）。"""
    if account.state() is None or game_detect.game_running():
        return False
    before = last()
    if not before or not before.get("at"):
        return True
    try:
        then = datetime.fromisoformat(before["at"]).timestamp()
    except (TypeError, ValueError):
        return True
    return (now or time.time()) - then >= EVERY_HOURS * 3600


def start(log, stop, background=False):
    """托盘程序里定时备份。没登录时什么都不做；传了、没传上写进日志（同样的错误只写一次）。"""

    def loop():
        if stop.wait(FIRST_DELAY_BACKGROUND if background else FIRST_DELAY):
            return
        last_error = None
        while True:
            try:
                result = backup_now() if due() else None
                if result and not result.get("skipped"):
                    log(f"云备份：传了一份（{result['matches']} 局，{result['size'] // 1024} KB）")
                last_error = None
            except Exception as e:  # noqa: BLE001  后台线程：出错写进日志，下次照样试
                if str(e) != last_error:
                    log(f"云备份：没传上（{e}），下次再试")
                last_error = str(e)
            if stop.wait(CHECK_EVERY):
                return

    threading.Thread(target=loop, name="cloud-backup", daemon=True).start()


# ---------- 恢复 ----------

def list_backups():
    """云端这个账户所有电脑的备份，新的在前：[{device, label, day, at, size, matches, last, version, schema, mine}]。"""
    return account.call("GET", "/v1/backups")["backups"]


def _unpack(data, folder):
    """解开下载的 tar.gz：只认 evo.db 和 extras.json 两个普通文件。返回 (数据库文件, extras 字典)。"""
    db_file, extras = None, {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for member in tar.getmembers():
                if not member.isfile() or member.name not in ("evo.db", "extras.json") or member.size > 4 * MAX_ARCHIVE:
                    continue
                content = tar.extractfile(member).read()
                if member.name == "evo.db":
                    db_file = Path(folder) / "evo.db"
                    db_file.write_bytes(content)
                else:
                    try:
                        extras = json.loads(content.decode("utf-8"))
                    except ValueError:
                        extras = {}
    except (tarfile.TarError, OSError, EOFError) as e:
        raise AccountError("下载的备份打不开（坏了）") from e
    if db_file is None:
        raise AccountError("下载的备份里没有数据库")
    return db_file, extras if isinstance(extras, dict) else {}


def _check(db_file):
    """核对下载的数据库：打得开、完整性检查通过、有对局表。返回几局。"""
    try:
        conn = sqlite3.connect(db_file, timeout=storage.SQLITE_TIMEOUT)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise AccountError("下载的备份不完整（数据库检查没通过）")
            return conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        raise AccountError("下载的备份不是 Evo 的数据库") from e


def _put_extras(extras, db_path):
    bases = pack_storage.valid_pity_bases(extras.get("pack_pity_base"))
    pack_storage.update_pity_bases(db_path.name, lambda current: bases)
    names = extras.get("display_names")
    if isinstance(names, dict):
        everything = app_settings.get(DISPLAY_NAMES_KEY, {})
        everything = dict(everything) if isinstance(everything, dict) else {}
        everything[db_path.name] = {str(k): str(v) for k, v in names.items() if isinstance(v, str)}
        app_settings.set_value(DISPLAY_NAMES_KEY, everything)
    view = extras.get("default_view")
    if isinstance(view, (str, int)) or view is None:
        everything = app_settings.get(DEFAULT_VIEW_KEY, {})
        everything = dict(everything) if isinstance(everything, dict) else {}
        if view is None:
            everything.pop(db_path.name, None)
        else:
            everything[db_path.name] = view
        app_settings.set_value(DEFAULT_VIEW_KEY, everything)


def restore(device, day, db_path=None):
    """把云端的一份备份恢复到这台电脑：先另存这台电脑现在的数据库，再整个换成那一份。
    返回 {"matches": 恢复了几局, "saved": 原来的数据库另存到哪}。出错抛 AccountError（这台电脑的数据库不动）。"""
    if game_detect.game_running():
        raise AccountError("Apex 开着的时候不能恢复，关掉游戏再试")
    me = account.state()
    acct_id = me["id"] if me else None
    db_path = _resolve_db(db_path, acct_id)
    if acct_id is not None:
        account_store.assert_db_belongs_to(acct_id, db_path)
    if not db_path.exists():
        storage.connect(db_path).close()
    data = account.call("GET", "/v1/backup?" + urllib.parse.urlencode({"device": device, "day": day}),
                        raw=True, timeout=UPLOAD_TIMEOUT, account_id=acct_id)
    with tempfile.TemporaryDirectory(prefix="evo-restore-") as folder:
        db_file, extras = _unpack(data, folder)
        matches = _check(db_file)
        if acct_id is not None:
            now_me = account.state()
            if now_me is None or now_me["id"] != acct_id:
                raise AccountError("登录状态已变更，请重试", code="signed_out")
        with closing(sqlite3.connect(db_file, timeout=storage.SQLITE_TIMEOUT)) as copy, copy:
            copy.execute(f"DROP TABLE IF EXISTS {account_store.META_TABLE}")  # 主库归谁只看这台电脑的，不跟着备份走
        saved = db_path.with_name(f"{db_path.name}.bak-restore-{datetime.now():%Y%m%d-%H%M%S}")
        live = sqlite3.connect(db_path, timeout=15)
        try:
            storage.backup_db(live, saved)
            source = sqlite3.connect(db_file, timeout=storage.SQLITE_TIMEOUT)
            try:
                source.backup(live)
            finally:
                source.close()
        finally:
            live.close()
    storage.invalidate_schema_cache(db_path)
    restored_conn = storage.connect(db_path)  # 备份是老版本 Evo 做的：按 MIGRATIONS 升级到现在的表结构
    try:
        if not platform_account.enabled():
            # 平台账号识别关闭时，恢复旧备份绝不把里面的平台绑定带回本地，防止下次云备份又传上去
            game_accounts.clear_identities(restored_conn)
    finally:
        restored_conn.close()
    if me is not None:
        account_store.sync_db_owner(db_path, me["id"])
    game_accounts.invalidate_cache()
    _put_extras(extras, db_path)
    clear_last(me["id"] if me else None)
    return {"matches": matches, "saved": saved}


# ---------- 合并（2026-12-01 用户要的：同一个账户在几台电脑上各有一份时，可以选合并进来） ----------

CHILD_TABLES = ("teammates", "readings", "weapon_holds")  # 跟着局走的表（有 match_id 列）；别的表（老测试版的行进路线）不合并


def _row_account(row):
    return row["account_id"] if "account_id" in row.keys() else None


def _match_key(row):
    """认"同一局"：开始、结束的时间和玩家名一样。不看归哪个账号：备份以后在账户页改过归属、关过平台识别的，
    两边编号对不上，还是同一局。"""
    return (row["started_at"] or "", row["ended_at"] or "", row["player_name"] or "")


def _columns(conn, schema, table):
    return [r[1] for r in conn.execute(f"PRAGMA {schema}.table_info({table})")]


def _common_columns(conn, table, exclude=()):
    src_cols = _columns(conn, "src", table)
    if not src_cols:
        return []
    main_cols = set(_columns(conn, "main", table))
    excluded = set(exclude)
    return [c for c in src_cols if c in main_cols and c not in excluded]


def _insert_sql(table, cols):
    return f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"


def _merge_names(conn):
    """合并游戏账号档案与平台身份绑定 仅开启识别时按脱敏身份跨电脑对齐 关开关时绝不带回绑定"""
    return game_accounts.merge_from_src(conn, allow_identities=platform_account.enabled())


def _merge_tables(conn, mapping=None):
    """把 src 里本机没有的局 大厅读数 赛季数据和开箱流水合入 main 并重映射 account_id"""
    mapping = mapping or {}
    homes = game_accounts.name_homes(conn)

    def _mapped_account(row):
        # 没进映射的源编号不用原样直通 防撞号串线 按未归属处理
        aid = _row_account(row)
        if aid is None:
            return None
        # 两边分法不一样时以这台电脑为准：这个名字在这台电脑上归哪个号就归哪个号
        return homes.get(storage.name_key(row["player_name"] or ""), mapping.get(aid))

    counts = {"matches": 0, "lobby": 0, "seasons": 0, "packs": 0}
    match_cols = _common_columns(conn, "matches", exclude=("match_id",))
    has_match_account = "account_id" in match_cols
    match_sql = _insert_sql("main.matches", match_cols) if match_cols else None
    present = {
        r[0] for r in conn.execute(
            "SELECT 'm:' || name FROM main.sqlite_master WHERE type='table' "
            "AND name IN ('deleted_matches', 'calibration_offsets', 'teammate_merges') "
            "UNION ALL SELECT 's:' || name FROM src.sqlite_master WHERE type='table' AND name = 'teammate_merges'"
        )
    }
    have_parts = [
        "SELECT 'm' AS kind, started_at, ended_at, player_name, NULL AS extra, NULL AS mid, NULL AS rp, NULL AS aid "
        "FROM main.matches"
    ]
    if "m:deleted_matches" in present:
        have_parts.append(
            "SELECT 'd', NULL, NULL, NULL, match_json, NULL, NULL, NULL FROM main.deleted_matches"
        )
    if "m:calibration_offsets" in present and "ended_at" in match_cols:
        have_parts.append(
            "SELECT 'o', NULL, ended_at, player_name, NULL, match_id, rp_delta, account_id FROM main.calibration_offsets"
        )
    have = set()
    offsets_by_end = {}
    for row in conn.execute(" UNION ALL ".join(have_parts)):
        kind = row["kind"]
        if kind == "m":
            have.add((row["started_at"] or "", row["ended_at"] or "", row["player_name"] or ""))
        elif kind == "d":
            try:
                data = json.loads(row["extra"])
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict):
                have.add((data.get("started_at") or "", data.get("ended_at") or "", data.get("player_name") or ""))
        else:
            offsets_by_end.setdefault(row["ended_at"], []).append({
                "match_id": row["mid"], "rp_delta": row["rp"],
                "account_id": row["aid"], "player_name": row["player_name"],
            })
    has_mode = "mode" in match_cols
    has_player_name = "player_name" in match_cols
    has_rp = "rp_delta" in match_cols
    offsets_to_drop = []
    id_map = {}
    if match_sql:
        for row in conn.execute("SELECT * FROM src.matches ORDER BY COALESCE(ended_at, started_at), match_id").fetchall():
            key = _match_key(row)
            if key in have:
                continue  # 这台电脑已经有这一局：以这台电脑为准，不动
            have.add(key)
            acct = _mapped_account(row) if has_match_account else None
            vals = [acct if c == "account_id" else row[c] for c in match_cols]
            id_map[row["match_id"]] = conn.execute(match_sql, vals).lastrowid
            counts["matches"] += 1
            # 若本机曾彻底删除该排位局并留有校准抵扣 复活合入时同步撤掉对应抵扣 防双重计分
            if offsets_by_end:
                row_mode = row["mode"] if has_mode else None
                row_name = row["player_name"] if has_player_name else None
                row_rp = row["rp_delta"] if has_rp else None
                if row["ended_at"] and (row_mode is None or modes.is_ranked(row_mode)):
                    cands = offsets_by_end.get(row["ended_at"])
                    if cands:
                        def _pick(pred):
                            exact = next((i for i, c in enumerate(cands) if pred(c) and c["rp_delta"] == row_rp), None)
                            if exact is not None:
                                return exact
                            return next((i for i, c in enumerate(cands) if pred(c)), None)

                        hit_idx = None
                        if acct is not None:
                            hit_idx = _pick(lambda c: c["account_id"] == acct)
                        if hit_idx is None and row_name:
                            hit_idx = _pick(
                                lambda c: (acct is None or c["account_id"] is None or c["account_id"] == acct)
                                and c["player_name"] and storage.same_name(c["player_name"], row_name)
                            )
                        if hit_idx is None and acct is None and not row_name:
                            hit_idx = _pick(lambda c: c["account_id"] is None and not c["player_name"])
                        if hit_idx is not None:
                            offsets_to_drop.append((cands.pop(hit_idx)["match_id"],))
    if offsets_to_drop:
        conn.executemany("DELETE FROM main.calibration_offsets WHERE match_id = ?", offsets_to_drop)
    if id_map:
        for table in CHILD_TABLES:
            common = _common_columns(conn, table)
            if "match_id" not in common:
                continue
            cols = [c for c in common if c != "match_id"]
            child_sql = _insert_sql(f"main.{table}", [*cols, "match_id"])
            batch = []
            for child in conn.execute(f"SELECT * FROM src.{table}"):
                new_id = id_map.get(child["match_id"])
                if new_id is not None:
                    batch.append([*(child[c] for c in cols), new_id])
            if batch:
                conn.executemany(child_sql, batch)
    lobby_cols = _common_columns(conn, "lobby_readings", exclude=("reading_id",))
    if lobby_cols:
        has_lobby_account = "account_id" in lobby_cols
        seen = {(r["read_at"], r["player_name"] or "") for r in conn.execute("SELECT read_at, player_name FROM main.lobby_readings")}
        lobby_batch = []
        for row in conn.execute("SELECT * FROM src.lobby_readings ORDER BY read_at"):
            key = (row["read_at"], row["player_name"] or "")
            if key not in seen:
                seen.add(key)
                acct = _mapped_account(row) if has_lobby_account else None
                lobby_batch.append([acct if c == "account_id" else row[c] for c in lobby_cols])
        if lobby_batch:
            conn.executemany(_insert_sql("main.lobby_readings", lobby_cols), lobby_batch)
            counts["lobby"] = len(lobby_batch)
    season_cols = _common_columns(conn, "season_stats", exclude=("stat_id",))
    if season_cols:

        def _season_key(r, acct_id):
            owner = acct_id if acct_id is not None else (r["player_name"] or "")
            return (owner, r["season"], r["kind"], r["status"])

        seen = set()
        seen_plain = set()
        for r in conn.execute("SELECT player_name, account_id, season, kind, status FROM main.season_stats"):
            seen.add(_season_key(r, _row_account(r)))
            seen_plain.add((r["player_name"], r["season"], r["kind"], r["status"]))
        src_seasons = conn.execute("SELECT * FROM src.season_stats ORDER BY read_at").fetchall()
        plains = [(r["player_name"], r["season"], r["kind"], r["status"]) for r in src_seasons]
        plain_counts = Counter(plains)
        season_batch = []
        for row, plain in zip(src_seasons, plains):
            acct = _mapped_account(row)
            key = _season_key(row, acct)
            # 名字、赛季、种类都一样就是同一项，不看归哪个号；云端那份里同名两个号各有一行时才按号分
            if key not in seen and not (plain in seen_plain and (acct is None or plain_counts[plain] == 1)):
                seen.add(key)
                seen_plain.add(plain)
                season_batch.append([acct if c == "account_id" else row[c] for c in season_cols])
        if season_batch:
            conn.executemany(_insert_sql("main.season_stats", season_cols), season_batch)
            counts["seasons"] = len(season_batch)
    counts["packs"] = pack_storage.merge_pack_batches(conn, account_of=_mapped_account)
    # 合并队友 ID 人工决定 表不存在时跳过 本机已有配对保持不动
    if "s:teammate_merges" in present and "m:teammate_merges" in present:
        conn.execute(
            "INSERT OR IGNORE INTO main.teammate_merges (id1, id2, merged, decided_at) "
            "SELECT CASE WHEN id1 <= id2 THEN id1 ELSE id2 END, "
            "CASE WHEN id1 <= id2 THEN id2 ELSE id1 END, merged, decided_at "
            "FROM src.teammate_merges WHERE id1 <> id2"
        )
    return counts


def _merge_display_names(extras, mapping, db_path):
    """按账号映射合并展示名和开箱初始包数，保留这台电脑已设置的值。"""
    source_to_local = {str(src): str(target) for src, target in mapping.items()}
    source_to_local["default"] = "default"
    bases = {source_to_local[key]: value
             for key, value in pack_storage.valid_pity_bases(extras.get("pack_pity_base")).items()
             if key in source_to_local}
    if bases:
        pack_storage.update_pity_bases(db_path.name, lambda current: {**bases, **current})

    names = extras.get("display_names")
    if not isinstance(names, dict):
        return
    everything = app_settings.get(DISPLAY_NAMES_KEY, {})
    everything = dict(everything) if isinstance(everything, dict) else {}
    mine = dict(everything.get(db_path.name) or {})
    for src_id, name in names.items():
        target = mapping.get(int(src_id)) if str(src_id).isdigit() else None
        if target is not None and isinstance(name, str) and name and str(target) not in mine:
            mine[str(target)] = name
    everything[db_path.name] = mine
    app_settings.set_value(DISPLAY_NAMES_KEY, everything)


def merge(device, day, db_path=None):
    """把云端的一份备份合并进这台电脑（用户 12-01 定的）：那一份里这台电脑没有的局加进来（连同队友、读数、武器），
    回大厅读到的段位、赛季数据和开箱流水也加没有的；这台电脑已有的不动，同一局两边不一样时以这台电脑为准。游戏名归账号合在一起
    （_merge_names），展示名只补这台电脑没有的。合并前先另存这台电脑的数据库（evo.db.bak-merge-时间）。
    合完按合在一起的时间线重新跑一遍大厅校准。返回 {"matches", "lobby", "seasons", "packs": 各加了几条, "saved"}。出错抛 AccountError，
    这台电脑的数据库不动（合并在一个事务里，出错整个撤回）。"""
    if game_detect.game_running():
        raise AccountError("Apex 开着的时候不能合并，关掉游戏再试")
    me = account.state()
    acct_id = me["id"] if me else None
    db_path = _resolve_db(db_path, acct_id)
    if acct_id is not None:
        account_store.assert_db_belongs_to(acct_id, db_path)
    data = account.call("GET", "/v1/backup?" + urllib.parse.urlencode({"device": device, "day": day}),
                        raw=True, timeout=UPLOAD_TIMEOUT, account_id=acct_id)
    with tempfile.TemporaryDirectory(prefix="evo-merge-") as folder:
        db_file, extras = _unpack(data, folder)
        _check(db_file)
        if acct_id is not None:
            now_me = account.state()
            if now_me is None or now_me["id"] != acct_id:
                raise AccountError("登录状态已变更，请重试", code="signed_out")
        src_conn = storage.connect(db_file)  # 老版本备份先升级结构并回填账号编号
        try:
            storage.sync_names(src_conn)
            game_accounts.backfill_legacy_accounts(src_conn)
        finally:
            src_conn.close()
        conn = storage.connect(db_path)
        try:
            storage.sync_names(conn)
            game_accounts.backfill_legacy_accounts(conn)
            saved = db_path.with_name(f"{db_path.name}.bak-merge-{datetime.now():%Y%m%d-%H%M%S}")
            storage.backup_db(conn, saved)
            conn.execute("ATTACH DATABASE ? AS src", (str(db_file),))
            try:
                conn.execute("BEGIN")
                mapping = _merge_names(conn)
                counts = _merge_tables(conn, mapping)
                if not platform_account.enabled():
                    conn.execute("DELETE FROM main.account_identities")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.execute("DETACH DATABASE src")
            storage.sync_names(conn)
            import calibration  # 合在一起的时间线：照打开面板时那样核对一遍（以前读错的大厅读数、缺的 RP、缺的段位）

            calibration.drop_misreads(conn)
            calibration.fix_rps(conn)
            calibration.fill_ranks(conn)
            conn.commit()
        finally:
            conn.close()
    game_accounts.invalidate_cache()
    _merge_display_names(extras, mapping, db_path)
    clear_last(me["id"] if me else None)
    return {**counts, "saved": saved}


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    archive, about = make_archive()
    print(f"登录了：{'是' if account.state() else '没有'}；压缩包 {len(archive) // 1024} KB，{about['matches']} 局，"
          f"表结构版本 {about['schema']}，最后一局 {about['last']}")
    print(f"上次传的：{last()}")
