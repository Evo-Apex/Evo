"""Evo 账户本机数据库隔离：不同 Evo 账户在同一台电脑上各自拥有独立 SQLite 数据库。

核心保证：
- 没登录时照常使用 data/evo.db；本机第一个在该库上登录且库里有数据（或触发同步/备份）的 Evo 账户自动成为主库归属人。
- 换登另一个 Evo 账户时，自动切到 data/evo_<account_id>.db：既看不到原主人的本地战绩/开箱，
  云备份、恢复、合并与手机战绩同步也绝不会把原主人的数据传到另一个 Evo 账户名下。
- 访客退出登录后自动切回 data/evo.db，原主人数据一字节不受影响；原主人注销账户时释放主库归属。
- 显式传入的外部测试库或演示库（--db demo.db / 测试临时库）保持原路径不动，并通过 is_demo_db 准确区分。
"""

import os
from pathlib import Path
import re
import sqlite3

import account
import app_settings
from paths import DB_PATH

OWNER_KEY = "evo_primary_owner"
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ISOLATED_DB = re.compile(r"^evo_([A-Za-z0-9_-]{1,64})\.db$")


def _same_file(a, b):
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _valid_id(account_id):
    return isinstance(account_id, str) and bool(SAFE_ID.fullmatch(account_id))


def primary_owner():
    """本机默认库 data/evo.db 当前归属的 Evo 账户编号；尚未绑定时为 None。"""
    value = app_settings.get(OWNER_KEY)
    return value if _valid_id(value) else None


def db_has_data(path):
    """数据库文件存在且已含战绩、大厅段位、赛季或开箱记录。空库不抢占主库归属。"""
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
    except sqlite3.Error:
        return False


def claim_primary_owner(account_id, *, base=DB_PATH, force_when_empty=False):
    """在主库尚未绑定归属人时绑定给当前 Evo 账户。已有其他归属人时绝不覆盖。"""
    if not _valid_id(account_id):
        return primary_owner()
    current = primary_owner()
    if current is not None:
        return current
    if not force_when_empty and not db_has_data(base):
        return None
    app_settings.set_value(OWNER_KEY, account_id)
    return account_id


def release_primary_owner(account_id):
    """主库归属人注销 Evo 账户后释放绑定，保留本机战绩文件供其后续继续使用。"""
    if _valid_id(account_id) and primary_owner() == account_id:
        app_settings.set_value(OWNER_KEY, None)


def isolated_owner(path, *, base=DB_PATH):
    """若 path 是同目录下的隔离库 evo_<id>.db，返回其账户编号，否则返回 None。"""
    target = Path(path)
    if not _same_file(target.parent, Path(base).parent):
        return None
    matched = ISOLATED_DB.fullmatch(target.name)
    return matched.group(1) if matched else None


def db_owner(path, *, base=DB_PATH):
    """返回一个数据库文件归属的 Evo 账户编号（主库看 evo_primary_owner，隔离库看文件名，外部库为 None）。"""
    target = Path(path)
    if _same_file(target, base):
        return primary_owner()
    return isolated_owner(target, base=base)


def db_for(account_id, *, base=DB_PATH, claim=True):
    """某个 Evo 账户在这台电脑上应使用的数据库路径。"""
    base = Path(base)
    if not _valid_id(account_id):
        return base
    # 解析路径即认领主库含空库 防后登者收养已写入的数据
    owner = claim_primary_owner(account_id, base=base, force_when_empty=True) if claim else primary_owner()
    if owner is None or owner == account_id:
        return base
    return base.with_name(f"evo_{account_id}.db")


def active_db(configured=None, *, base=DB_PATH):
    """解析当前活跃数据库路径。

    - 显式指定了非默认路径（例如 --db demo.db 或测试临时库）时原样返回；
    - 否则根据当前登录的 Evo 账户路由到 data/evo.db 或隔离库 data/evo_<id>.db。
    """
    base = Path(base)
    if configured is not None and not _same_file(configured, base):
        return Path(configured)
    me = account.state()
    if me is None:
        return base
    return db_for(me["id"], base=base)


def is_demo_db(path, *, base=DB_PATH):
    """是否演示库 文件名不是 evo.db 也不是任何账户的隔离库"""
    name = Path(path).name
    if name.lower() == Path(base).name.lower():
        return False
    return ISOLATED_DB.fullmatch(name) is None


def assert_db_belongs_to(account_id, path, *, base=DB_PATH):
    """云备份、恢复、合并与手机战绩同步的硬守卫：禁止把另一个 Evo 账户的库传上去或覆盖掉。"""
    if not _valid_id(account_id):
        raise account.AccountError("还没登录", code="signed_out")
    owner = db_owner(path, base=base)
    if owner is not None and owner != account_id:
        raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
    if _same_file(path, base) and owner is None:
        if db_has_data(base):
            # 无归属又有数据 拒绝收养 正常登录已在碰库前认领
            raise account.AccountError("当前数据库属于另一个 Evo 账户，已阻止跨账户同步或覆盖", code="account_db_mismatch")
        # 空库即锁定归属 防换登串传
        claim_primary_owner(account_id, base=base, force_when_empty=True)
