"""Evo 账户本机数据库隔离 不同 Evo 账户各自使用独立 SQLite 数据库

未登录照常使用 data/evo.db 首次登录的 Evo 账户认领主库归属并写入库内 evo_meta 与设置
换登其他 Evo 账户时自动切到 data/evo_<account_id>.db 云备份 手机同步 微信同步互不串库
已有隔离库的账户绝不回抢主库 显式传入的外部或演示库保持原路径不动
"""

import os
from pathlib import Path
import re
import sqlite3
import stat
import threading

import account
import app_settings
from paths import DB_PATH

OWNER_KEY = "evo_primary_owner"
META_TABLE = "evo_meta"
META_OWNER_KEY = "primary_owner"
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ISOLATED_DB = re.compile(r"^evo_([A-Za-z0-9_-]{1,64})\.db$")
_READ_ERROR = object()
_WRITE_ERROR = object()
_OWNER_CACHE_LOCK = threading.Lock()
_OWNER_CACHE = {}
_OWNER_CACHE_GEN = 0


def _cache_key(base):
    return os.path.normcase(os.path.abspath(os.fspath(base)))


def _db_owner_stamp(path_str):
    """采集主库与 WAL 文件指纹 缺失或非常规文件返回 None 读取异常返回 _READ_ERROR"""
    try:
        st = os.stat(path_str)
    except FileNotFoundError:
        return None
    except OSError:
        return _READ_ERROR
    if not stat.S_ISREG(st.st_mode):
        return None
    try:
        wal_st = os.stat(path_str + "-wal")
        wal_stamp = (wal_st.st_mtime_ns, wal_st.st_size)
    except FileNotFoundError:
        wal_stamp = None
    except OSError:
        return _READ_ERROR
    return (st.st_mtime_ns, st.st_size, st.st_ino, wal_stamp)


def _invalidate_owner_cache(base=None):
    """主动失效指定主库或全部路径的归属缓存"""
    global _OWNER_CACHE_GEN
    key = None if base is None else _cache_key(base)
    with _OWNER_CACHE_LOCK:
        _OWNER_CACHE_GEN += 1
        if key is None:
            _OWNER_CACHE.clear()
        else:
            _OWNER_CACHE.pop(key, None)


def same_file(a, b):
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return os.path.normcase(str(a)) == os.path.normcase(str(b))


_same_file = same_file


def _valid_id(account_id):
    return isinstance(account_id, str) and bool(SAFE_ID.fullmatch(account_id))


def isolated_path(account_id, *, base=DB_PATH):
    """返回指定账户的隔离库路径"""
    return Path(base).with_name(f"evo_{account_id}.db")


def has_isolated_db(account_id, *, base=DB_PATH):
    """检查该账户是否已有本机隔离库"""
    return _valid_id(account_id) and isolated_path(account_id, base=base).is_file()


def _read_db_owner(base):
    """从主库 evo_meta 读取归属账户 不写入文件 读错返回 _READ_ERROR 防锁库抢占"""
    path_str = os.fspath(base)
    key = os.path.normcase(os.path.abspath(path_str))
    stamp = _db_owner_stamp(path_str)
    if stamp is None:
        with _OWNER_CACHE_LOCK:
            _OWNER_CACHE.pop(key, None)
        return None
    if stamp is _READ_ERROR:
        return _READ_ERROR
    with _OWNER_CACHE_LOCK:
        gen = _OWNER_CACHE_GEN
        cached = _OWNER_CACHE.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]
    result = _READ_ERROR
    try:
        conn = sqlite3.connect(Path(path_str).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (META_TABLE,),
            ).fetchone()
            if row is None:
                result = None
            else:
                found = conn.execute(
                    f"SELECT value FROM {META_TABLE} WHERE key = ?",
                    (META_OWNER_KEY,),
                ).fetchone()
                value = found[0] if found else None
                result = value if _valid_id(value) else None
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return _READ_ERROR
    # 只读打开 WAL 库可能新建 0 字节 wal 文件 复采指纹避免次次首读 miss
    after_stamp = _db_owner_stamp(path_str)
    if after_stamp == stamp or (
        isinstance(after_stamp, tuple)
        and after_stamp[:3] == stamp[:3]
        and stamp[3] is None
        and after_stamp[3] is not None
        and after_stamp[3][1] == 0
    ):
        with _OWNER_CACHE_LOCK:
            if _OWNER_CACHE_GEN == gen:
                _OWNER_CACHE[key] = (after_stamp, result)
    return result


def _write_db_owner(base, account_id):
    """将主库归属原子写入或清除出主库 evo_meta 建表先走 storage 且已有归属绝不覆盖"""
    path = Path(base)
    if account_id is None and not path.is_file():
        _invalidate_owner_cache(path)
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if account_id is not None:
            import storage

            storage.connect(path).close()
        conn = sqlite3.connect(path, timeout=5, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(f"CREATE TABLE IF NOT EXISTS {META_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
                if account_id is None:
                    conn.execute(f"DELETE FROM {META_TABLE} WHERE key = ?", (META_OWNER_KEY,))
                    conn.execute("COMMIT")
                    return None
                conn.execute(
                    f"INSERT OR IGNORE INTO {META_TABLE} (key, value) VALUES (?, ?)",
                    (META_OWNER_KEY, account_id),
                )
                found = conn.execute(
                    f"SELECT value FROM {META_TABLE} WHERE key = ?",
                    (META_OWNER_KEY,),
                ).fetchone()
                conn.execute("COMMIT")
                value = found[0] if found else None
                return value if _valid_id(value) else None
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return _WRITE_ERROR
    finally:
        _invalidate_owner_cache(path)


def primary_owner(*, base=DB_PATH):
    """返回主库当前归属的 Evo 账户编号 优先读取库内 evo_meta 防设置丢失"""
    db_val = _read_db_owner(base)
    if isinstance(db_val, str):
        return db_val
    if same_file(base, DB_PATH):
        value = app_settings.get(OWNER_KEY)
        return value if _valid_id(value) else None
    return None


def db_has_data(path):
    """检查数据库是否已含战绩 大厅 赛季或开箱记录 现有文件读错按有数据处理防误认领"""
    path = Path(path)
    if not path.is_file():
        return False
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("matches", "lobby_readings", "season_stats", "pack_batches"):
                if table in tables and conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None:
                    return True
            return False
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return True


def _claim_primary_owner(account_id, *, base=DB_PATH, force_when_empty=False):
    """主库无归属时尝试绑定给当前 Evo 账户 写失败返回 _WRITE_ERROR
    主库读不出来 设置里也没记归属时返回 _READ_ERROR 这时不知道有没有归属 不能当成没有"""
    if not _valid_id(account_id):
        return primary_owner(base=base)
    db_val = _read_db_owner(base)
    if db_val is _READ_ERROR:
        if same_file(base, DB_PATH):
            val = app_settings.get(OWNER_KEY)
            if _valid_id(val):
                return val
        return _READ_ERROR
    current = db_val
    if current is None and same_file(base, DB_PATH):
        val = app_settings.get(OWNER_KEY)
        current = val if _valid_id(val) else None
    if current is not None:
        if current == account_id and db_val is None and Path(base).is_file():
            _write_db_owner(base, current)
        return current
    if has_isolated_db(account_id, base=base):
        return None
    if not force_when_empty and not db_has_data(base):
        return None
    persisted = _write_db_owner(base, account_id)
    if persisted is _WRITE_ERROR:
        return _WRITE_ERROR
    if not isinstance(persisted, str):
        return None
    if same_file(base, DB_PATH):
        app_settings.set_value(OWNER_KEY, persisted)
    return persisted


def claim_primary_owner(account_id, *, base=DB_PATH, force_when_empty=False):
    """主库无归属时绑定给当前 Evo 账户 已有归属 读错或已有隔离库时绝不抢占"""
    owner = _claim_primary_owner(account_id, base=base, force_when_empty=force_when_empty)
    return None if owner in (_READ_ERROR, _WRITE_ERROR) else owner


def sync_db_owner(path, account_id, *, base=DB_PATH):
    """云端恢复覆写主库后回写库内归属 防旧版备份清掉 evo_meta"""
    if not _valid_id(account_id) or not same_file(path, base):
        return
    if has_isolated_db(account_id, base=base):
        return
    db_val = _read_db_owner(base)
    if db_val is _READ_ERROR:
        return
    current = db_val
    if current is None and same_file(base, DB_PATH):
        val = app_settings.get(OWNER_KEY)
        current = val if _valid_id(val) else None
    if current not in (None, account_id):
        return
    persisted = _write_db_owner(base, account_id)
    if isinstance(persisted, str) and same_file(base, DB_PATH):
        app_settings.set_value(OWNER_KEY, persisted)


def release_primary_owner(account_id, *, base=DB_PATH):
    """主库归属人注销后释放库内与设置中的主库绑定"""
    if _valid_id(account_id) and primary_owner(base=base) == account_id:
        _write_db_owner(base, None)
        if _same_file(base, DB_PATH):
            app_settings.set_value(OWNER_KEY, None)


def isolated_owner(path, *, base=DB_PATH):
    """若 path 为同目录隔离库则返回账户编号 否则返回 None"""
    target = Path(path)
    if not _same_file(target.parent, Path(base).parent):
        return None
    matched = ISOLATED_DB.fullmatch(target.name)
    return matched.group(1) if matched else None


def db_owner(path, *, base=DB_PATH):
    """返回数据库归属的 Evo 账户编号 主库查 evo_meta 与设置 隔离库看文件名"""
    target = Path(path)
    if _same_file(target, base):
        return primary_owner(base=base)
    return isolated_owner(target, base=base)


def all_evo_dbs(*, base=DB_PATH, strict=False):
    """列出同目录下存在的主库与全部账户隔离库 strict 为真时列目录失败向上抛出"""
    base = Path(base)
    parent = base.parent
    found = []
    seen = set()
    candidates = [base]
    if parent.is_dir():
        try:
            for item in sorted(parent.iterdir()):
                if item.is_file() and ISOLATED_DB.fullmatch(item.name):
                    candidates.append(item)
        except OSError:
            if strict:
                raise
    for path in candidates:
        if not path.is_file():
            continue
        try:
            key = os.path.normcase(str(path.resolve()))
        except OSError:
            if strict:
                raise
            key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            found.append(path)
    return found


def db_for(account_id, *, base=DB_PATH, claim=True):
    """解析指定 Evo 账户在本机应使用的数据库路径
    归属读不出来或没写进去时这一轮先用主库 不建隔离库 隔离库建了就一直用它 老玩家会以为战绩没了
    这一轮的云备份和手机同步有 assert_db_belongs_to 拦着 下次再认领"""
    base = Path(base)
    if not _valid_id(account_id):
        return base
    if has_isolated_db(account_id, base=base):
        return isolated_path(account_id, base=base)
    owner = _claim_primary_owner(account_id, base=base, force_when_empty=True) if claim else primary_owner(base=base)
    if owner == account_id or owner in (_READ_ERROR, _WRITE_ERROR) or (owner is None and not claim):
        return base
    return isolated_path(account_id, base=base)


def active_db(configured=None, *, base=DB_PATH):
    """解析当前活跃数据库路径 显式外部库原样返回 默认库按登录账户隔离"""
    base = Path(base)
    if configured is not None and not _same_file(configured, base):
        return Path(configured)
    me = account.state()
    if me is None:
        return base
    return db_for(me["id"], base=base)


def login_may_switch(*, base=DB_PATH):
    """现在登录会不会换库 主库还没有归属 也没有隔离库时 谁登录都用主库"""
    return primary_owner(base=base) is not None or len(all_evo_dbs(base=base)) > 1


def is_demo_db(path, *, base=DB_PATH):
    """判断是否演示或外部库 文件名既非主库也非账户隔离库时返回 True"""
    name = Path(path).name
    if name.lower() == Path(base).name.lower():
        return False
    return ISOLATED_DB.fullmatch(name) is None


def assert_db_belongs_to(account_id, path, *, base=DB_PATH):
    """云备份 恢复 合并与手机战绩同步的归属硬守卫 阻止跨账户读写"""
    if not _valid_id(account_id):
        raise account.AccountError("还没登录", code="signed_out")
    if same_file(path, base):
        db_val = _read_db_owner(base)
        if db_val is _READ_ERROR:
            if same_file(base, DB_PATH):
                val = app_settings.get(OWNER_KEY)
                if _valid_id(val) and val == account_id:
                    return
            raise account.AccountError("当前数据库暂时无法核对归属，已阻止跨账户同步或覆盖", code="account_db_mismatch")
        owner = db_val
        if owner is None and same_file(base, DB_PATH):
            val = app_settings.get(OWNER_KEY)
            owner = val if _valid_id(val) else None
        if owner is not None and owner != account_id:
            raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
        if owner is None:
            if has_isolated_db(account_id, base=base) or db_has_data(base):
                raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
            if claim_primary_owner(account_id, base=base, force_when_empty=True) != account_id:
                raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
        elif db_val is None and Path(base).is_file():
            if _write_db_owner(base, account_id) != account_id:
                raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
        return
    owner = isolated_owner(path, base=base)
    if owner is not None and owner != account_id:
        raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
