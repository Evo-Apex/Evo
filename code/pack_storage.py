"""保存开箱流水与凭证、维护各箱型数量和传家宝保底。"""

import hashlib
import io
import json
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime
from functools import cache
from pathlib import Path

import app_settings
import paths
from paths import CONFIG_DIR

# 开箱流水：一次打开一个或多个包都记一条。待核对的记录保留截图和原因。
PACK_BATCH_TABLE = """CREATE TABLE IF NOT EXISTS pack_batches (
  batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
  recorded_at TEXT NOT NULL,
  player_name TEXT,
  account_id INTEGER,
  quantity INTEGER,
  pack_type TEXT NOT NULL DEFAULT '未识别类型',
  status TEXT NOT NULL DEFAULT 'confirmed',
  source TEXT NOT NULL DEFAULT 'auto',
  reason TEXT,
  qty_shot TEXT,
  reward_shot TEXT,
  edited INTEGER NOT NULL DEFAULT 0,
  app_version TEXT,
  heirloom INTEGER NOT NULL DEFAULT 0
)"""

PACK_TYPE_COUNT_TABLE = """CREATE TABLE IF NOT EXISTS pack_type_counts (
  pack_type TEXT PRIMARY KEY,
  total INTEGER NOT NULL DEFAULT 0,
  counts_for_spark INTEGER NOT NULL DEFAULT 0
)"""

THEME = "传奇/武器主题组合包"
MASTERY = "武器精通组合包"
LEGACY_TYPES = ("稀有", "史诗", "传说", "表情动作")
SPARK_TYPES = (*LEGACY_TYPES, THEME, MASTERY)
SPARK_TARGET = 500
UNKNOWN_PACK_TYPE = "未识别类型"
PITY_BASE_KEY = "pack_pity_base"


def register_pack_functions(conn):
    """在 SQLite 连接上注册开箱归类与保底判定函数"""
    conn.create_function("pack_kind", 1, normalize_pack_type, deterministic=True)
    conn.create_function("pack_group", 1, pack_group, deterministic=True)
    conn.create_function("spark_pack", 1, is_spark_pack, deterministic=True)


def init_pack_tables(conn):
    """在调用方的数据库升级事务中建表 幂等补齐 account_id 列并注册归类函数"""
    conn.execute(PACK_BATCH_TABLE)
    conn.execute(PACK_TYPE_COUNT_TABLE)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(pack_batches)")}
    if "account_id" not in cols:
        conn.execute("ALTER TABLE pack_batches ADD COLUMN account_id INTEGER")
    register_pack_functions(conn)


def valid_pity_base(value):
    return type(value) is int and 0 <= value < SPARK_TARGET


def valid_pity_bases(values):
    if not isinstance(values, dict):
        return {}
    return {str(key): value for key, value in values.items() if valid_pity_base(value)}


def pity_bases(db_name):
    databases = app_settings.get(PITY_BASE_KEY)
    return valid_pity_bases(databases.get(db_name)) if isinstance(databases, dict) else {}


def update_pity_bases(db_name, update):
    """在设置的同一次读写中，更新当前数据库的每账号初始包数。"""
    def update_databases(value):
        databases = dict(value) if isinstance(value, dict) else {}
        bases = update(valid_pity_bases(databases.get(db_name)))
        if bases:
            databases[db_name] = bases
        else:
            databases.pop(db_name, None)
        return databases

    databases = app_settings.update_value(PITY_BASE_KEY, update_databases)
    return databases.get(db_name, {})


def packs_dir():
    return paths.DATA_DIR / "packs"


def save_receipt_webp(frame, folder=None, max_width=960, quality=72) -> str | None:
    """原子保存开箱凭证，内容相同的 WebP 共用同一个文件。"""
    if frame is None or not frame.size:
        return None
    import cv2
    from PIL import Image

    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=quality)
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    folder = packs_dir() if folder is None else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{digest[:32]}.webp"
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as file:
            tmp = Path(file.name)
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return Path(paths.data_relative(path)).as_posix()


_HAN = r"[\u3400-\u4dbf\u4e00-\u9fff]"
_HAN_SPACE = re.compile(rf"(?<={_HAN})\s+(?=\w)|(?<=\w)\s+(?={_HAN})")


@cache
def _pack_labels():
    aliases = json.loads((CONFIG_DIR / "packs.json").read_text(encoding="utf-8"))["type_aliases"]
    catalog = json.loads((CONFIG_DIR / "pack_catalog.json").read_text(encoding="utf-8"))
    # 同一个简称可能同时指常驻和活动包（例如全息喷漆）。有歧义就保留原名，不算保底。
    groups, pools, display_names = {}, {}, {}
    for pack_id, (group, *names) in catalog.items():
        for name in names:
            if group is None and " " in name:
                display_names[_HAN_SPACE.sub("", name)] = name
            short = re.sub(r"(?:组合包|組合包| Packs?)$", "", name, flags=re.I)
            for text in (name, short):
                key = "".join(text.split()).upper()
                if key and key != "APEX":
                    groups.setdefault(key, set()).add(group)
                    pools.setdefault(key, set()).add(pack_id)
    for key, choices in groups.items():
        if len(choices) != 1 or None in choices:
            aliases[key] = None
        else:
            aliases.setdefault(key, next(iter(choices)))
    unique_pools = {key: next(iter(ids)) for key, ids in pools.items() if len(ids) == 1}
    return aliases, unique_pools, display_names


def pack_pool_key(label):
    """普通品质共用同品质库存，主题、精通等按具体包区分。共用简称不猜具体包。"""
    key = "".join(label.split()).upper()
    aliases, pools, _ = _pack_labels()
    group = aliases.get(key)
    if group in ("稀有", "史诗", "传说"):
        return group
    return pools.get(key, key)


@cache
def _event_short_names():
    catalog = json.loads((CONFIG_DIR / "pack_catalog.json").read_text(encoding="utf-8"))
    names = {}
    for group, *items in catalog.values():
        if group is not None:
            continue
        for item in items:
            short = re.sub(r"(?:组合包|組合包)$", "", item).strip()
            key = "".join(short.split()).upper()
            if len(key) >= 6 and re.fullmatch(r"[\u3400-\u4dbf\u4e00-\u9fff]+", key):
                names.setdefault(key, short)
    return tuple(names.items())


def _fuzzy_event_short_name(key):
    if len(key) < 6 or not re.fullmatch(r"[\u3400-\u4dbf\u4e00-\u9fff]+", key):
        return None
    matches = set()
    for target_key, canonical in _event_short_names():
        if target_key.startswith(key) and len(target_key) - len(key) == 1:
            matches.add(canonical)
        elif len(target_key) == len(key) and sum(a != b for a, b in zip(target_key, key)) == 1:
            matches.add(canonical)
    return next(iter(matches)) if len(matches) == 1 else None


def match_pack_label(name):
    """优先匹配完整箱名或明确简称，较长的中文活动短名允许唯一的近似匹配。"""
    key = "".join(name.split()).upper()
    aliases, _, _ = _pack_labels()
    if key in aliases:
        return aliases[key] or _HAN_SPACE.sub("", name)
    return _fuzzy_event_short_name(key)


def normalize_pack_type(pack_type):
    """统一三语和旧版包名，活动包保留自己的名字。"""
    name = pack_type.strip() if isinstance(pack_type, str) else ""
    # 活动短名撞上保底别名时视觉层会保留完整标题，前缀也按原样保留。
    if re.search("[|丨｜]", name):
        return re.sub(r"(?<=[|丨｜]).*", lambda m: _HAN_SPACE.sub("", m[0]), name)
    return match_pack_label(name) or _HAN_SPACE.sub("", name) or UNKNOWN_PACK_TYPE


def pack_group(pack_type):
    """旧版表情动作记录保留原值，面板和新识别统一按主题包归类。"""
    kind = normalize_pack_type(pack_type)
    # 存储时去掉 OCR 插入的空格，面板仍按目录排版（如「Apex 激流」）。
    _, _, display_names = _pack_labels()
    return THEME if kind == "表情动作" else display_names.get(kind, kind)


def is_spark_pack(pack_type):
    return normalize_pack_type(pack_type) in SPARK_TYPES


@contextmanager
def pack_transaction(conn):
    """先锁住写入，流水和汇总同时更新。云备份合并可以在已有事务里调用。"""
    if not conn.in_transaction:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield
        return
    conn.execute("SAVEPOINT pack_write")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO pack_write")
        raise
    finally:
        conn.execute("RELEASE pack_write")


def _add_pack_count(conn, pack_type, delta):
    # 旧流水保留原名。重算前扣原桶，重算后扣归一化的桶。
    if delta < 0 and not conn.execute("SELECT 1 FROM pack_type_counts WHERE pack_type = ?", (pack_type,)).fetchone():
        pack_type = normalize_pack_type(pack_type)
    conn.execute("""
        INSERT INTO pack_type_counts (pack_type, total, counts_for_spark) VALUES (?, ?, ?)
        ON CONFLICT(pack_type) DO UPDATE SET total = total + excluded.total,
            counts_for_spark = excluded.counts_for_spark
    """, (pack_type, delta, int(is_spark_pack(pack_type))))
    if delta < 0:
        conn.execute("DELETE FROM pack_type_counts WHERE pack_type = ? AND total = 0", (pack_type,))


def rebuild_pack_type_counts(conn):
    """用所有已确认的开箱流水重算各类型数量。"""
    with pack_transaction(conn):
        conn.execute("DELETE FROM pack_type_counts")
        rows = conn.execute("""
            SELECT pack_type, SUM(quantity) FROM pack_batches
            WHERE status = 'confirmed' AND quantity IS NOT NULL GROUP BY pack_type
        """)
        for pack_type, total in rows:
            _add_pack_count(conn, normalize_pack_type(pack_type), total)


def _invalidate_account_cache():
    import game_accounts

    game_accounts.invalidate_cache()


def _validate_pack_quantity(quantity):
    if type(quantity) is not int or quantity < 1:
        raise ValueError("开箱数量必须是正整数。")


def insert_pack_batch(conn, quantity, pack_type=UNKNOWN_PACK_TYPE, *, status="confirmed", source="auto", reason=None,
                      qty_shot=None, reward_shot=None, recorded_at=None, player_name=None, account_id=None,
                      heirloom=False, app_version=None):
    """存下一批开箱流水 返回批次编号 待确认时数量可留空"""
    if status not in ("confirmed", "pending"):
        raise ValueError("无效的开箱状态。")
    if source not in ("auto", "manual"):
        raise ValueError("无效的开箱记录来源。")
    if status == "confirmed" or quantity is not None:
        _validate_pack_quantity(quantity)
    pack_type = normalize_pack_type(pack_type)
    if recorded_at is None:
        recorded_at = datetime.now()
    elif isinstance(recorded_at, str):
        recorded_at = datetime.fromisoformat(recorded_at)
    recorded_at = recorded_at.strftime("%Y-%m-%d %H:%M:%S")
    with pack_transaction(conn):
        cur = conn.execute("""
            INSERT INTO pack_batches (recorded_at, player_name, account_id, quantity, pack_type, status, source,
                                      reason, qty_shot, reward_shot, app_version, heirloom)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (recorded_at, player_name, account_id, quantity, pack_type, status, source, reason,
              qty_shot, reward_shot, app_version, int(bool(heirloom))))
        if status == "confirmed":
            _add_pack_count(conn, pack_type, quantity)
        batch_id = cur.lastrowid
    _invalidate_account_cache()
    return batch_id


def update_pack_batch(conn, batch_id, quantity, pack_type, heirloom=None, *, name_keys=None, account_id=None,
                      only_unowned=False):
    """确认或编辑一批开箱流水 同步重算受影响类型"""
    _validate_pack_quantity(quantity)
    pack_type = normalize_pack_type(pack_type)
    with pack_transaction(conn):
        row = get_pack_batch(conn, batch_id, name_keys=name_keys, account_id=account_id, only_unowned=only_unowned)
        if row is None:
            return False
        conn.execute("""
            UPDATE pack_batches SET quantity = ?, pack_type = ?, status = 'confirmed', edited = 1,
                heirloom = COALESCE(?, heirloom) WHERE batch_id = ?
        """, (quantity, pack_type, None if heirloom is None else int(bool(heirloom)), batch_id))
        if row["status"] == "confirmed" and row["quantity"] is not None:
            existing = conn.execute(
                "SELECT total FROM pack_type_counts WHERE pack_type = ?", (row["pack_type"],)
            ).fetchone()
            if existing is None or existing[0] < row["quantity"]:
                rebuild_pack_type_counts(conn)
            else:
                _add_pack_count(conn, row["pack_type"], -row["quantity"])
                _add_pack_count(conn, pack_type, quantity)
        else:
            _add_pack_count(conn, pack_type, quantity)
    _invalidate_account_cache()
    return True


def mark_pack_heirloom(conn, batch_id, reward_shot=None):
    """将碎片补记到指定批次，可同时换成看得见碎片的奖励凭证。"""
    with pack_transaction(conn):
        cursor = conn.execute("""
            UPDATE pack_batches SET heirloom = 1, reward_shot = COALESCE(?, reward_shot)
            WHERE batch_id = ? AND heirloom = 0
        """, (reward_shot, batch_id))
        updated = cursor.rowcount > 0
    if updated:
        _invalidate_account_cache()
    return updated


def delete_pack_batch(conn, batch_id, *, name_keys=None, account_id=None, only_unowned=False):
    """删除一批开箱流水 返回已无其他批次引用的截图路径"""
    with pack_transaction(conn):
        row = get_pack_batch(conn, batch_id, name_keys=name_keys, account_id=account_id, only_unowned=only_unowned)
        if row is None:
            return []
        conn.execute("DELETE FROM pack_batches WHERE batch_id = ?", (batch_id,))
        if row["status"] == "confirmed" and row["quantity"] is not None:
            existing = conn.execute(
                "SELECT total FROM pack_type_counts WHERE pack_type = ?", (row["pack_type"],)
            ).fetchone()
            if existing is None or existing[0] < row["quantity"]:
                rebuild_pack_type_counts(conn)
            else:
                _add_pack_count(conn, row["pack_type"], -row["quantity"])
        orphan_shots = [
            path for path in dict.fromkeys((row["qty_shot"], row["reward_shot"]))
            if path and not pack_shot_in_use(conn, path)
        ]
    _invalidate_account_cache()
    return orphan_shots


def delete_account_packs(conn, keys=None, *, account_id=None):
    """按游戏账号编号或旧版曾用名删除开箱记录 返回次数和待清理凭证路径"""
    if account_id is None and not keys:
        return 0, []
    with pack_transaction(conn):
        if account_id is not None:
            rows = conn.execute("""
                DELETE FROM pack_batches
                WHERE account_id = ?
                RETURNING qty_shot, reward_shot
            """, (account_id,)).fetchall()
        else:
            marks = ", ".join("?" for _ in keys)
            rows = conn.execute(f"""
                DELETE FROM pack_batches
                WHERE player_name IS NOT NULL AND name_key(player_name) IN ({marks})
                RETURNING qty_shot, reward_shot
            """, tuple(keys)).fetchall()
        if rows:
            rebuild_pack_type_counts(conn)
        receipts = dict.fromkeys(path for row in rows for path in row if path)
    if rows:
        _invalidate_account_cache()
    return len(rows), list(receipts)


def pack_shot_in_use(conn, path):
    return conn.execute("SELECT 1 FROM pack_batches WHERE qty_shot = ? OR reward_shot = ? LIMIT 1",
                        (path, path)).fetchone() is not None


def _account_filter(name_keys=None, *, account_id=None, only_unowned=False):
    """账号范围过滤 选定具体账号时严格隔离 绝不把未归属记录串进来"""
    if only_unowned:
        return " AND account_id IS NULL", ()
    if account_id is not None:
        return " AND account_id = ?", (account_id,)
    if name_keys is None:
        return "", ()
    if not name_keys:
        return " AND 0", ()
    marks = ", ".join("?" for _ in name_keys)
    return f" AND player_name IS NOT NULL AND name_key(player_name) IN ({marks})", tuple(name_keys)


def get_pack_batch(conn, batch_id, *, name_keys=None, account_id=None, only_unowned=False):
    if not 1 <= batch_id <= 2 ** 63 - 1:
        return None
    account_filter, keys = _account_filter(name_keys, account_id=account_id, only_unowned=only_unowned)
    return conn.execute(f"SELECT * FROM pack_batches WHERE batch_id = ?{account_filter}", (batch_id, *keys)).fetchone()


def list_pack_batches(conn, pack_type=None, only_pending=False, only_heirloom=False, limit=50, offset=0, *,
                      name_keys=None, account_id=None, only_unowned=False):
    """查询开箱流水 返回当前页和符合条件的总批数"""
    clauses, params = [], []
    if pack_type is not None:
        clauses.append("pack_group(pack_type) = ?")
        params.append(pack_group(pack_type))
    if only_pending:
        clauses.append("status = 'pending'")
    if only_heirloom:
        clauses.append("heirloom = 1")
    account_filter, keys = _account_filter(name_keys, account_id=account_id, only_unowned=only_unowned)
    params.extend(keys)
    where = " WHERE " + " AND ".join(["1", *clauses]) + account_filter
    rows = conn.execute(f"SELECT * FROM pack_batches{where} ORDER BY recorded_at DESC, batch_id DESC LIMIT ? OFFSET ?",
                        [*params, limit, offset]).fetchall()
    total = conn.execute(f"SELECT COUNT(*) FROM pack_batches{where}", params).fetchone()[0]
    return rows, total


def pack_summary(conn, *, name_keys=None, account_id=None, only_unowned=False, pity_base=0, grouped=False):
    """汇总已确认包数 火花进度和待核对批次"""
    account_filter, keys = _account_filter(name_keys, account_id=account_id, only_unowned=only_unowned)
    # 历史与云端流水可能仍保存旧名称 查询时实时按目录归类与判火花 避免写回或受旧 counts_for_spark 误导
    classify = "pack_group" if grouped else "pack_kind"
    if name_keys is None and account_id is None and not only_unowned:
        type_totals = "SELECT pack_type, total AS quantity FROM pack_type_counts"
        type_params = ()
    else:
        type_totals = f"""
            SELECT pack_type, quantity
            FROM pack_batches WHERE status = 'confirmed' AND quantity IS NOT NULL{account_filter}
        """
        type_params = keys
    order_cases = " ".join(f"WHEN ? THEN {index}" for index in range(len(SPARK_TYPES)))
    type_counts = [dict(row) for row in conn.execute(f"""
        SELECT pack_type, SUM(quantity) AS total, spark_pack(pack_type) AS counts_for_spark
        FROM (SELECT {classify}(pack_type) AS pack_type, quantity FROM ({type_totals}))
        GROUP BY pack_type
        ORDER BY CASE pack_type {order_cases} WHEN ? THEN {len(SPARK_TYPES) + 1} ELSE {len(SPARK_TYPES)} END,
                 total DESC, pack_type
    """, (*type_params, *SPARK_TYPES, UNKNOWN_PACK_TYPE))]
    total = sum(row["total"] for row in type_counts)
    spark_total = sum(row["total"] for row in type_counts if row["counts_for_spark"])
    batch_count, pending_count, heirloom_count = conn.execute(f"""
        SELECT COUNT(*), COUNT(CASE WHEN status = 'pending' THEN 1 END),
               COUNT(CASE WHEN status = 'confirmed' AND heirloom = 1 AND spark_pack(pack_type) THEN 1 END)
        FROM pack_batches WHERE 1{account_filter}
    """, keys).fetchone()
    last_heirloom = conn.execute(f"""
        SELECT recorded_at, batch_id FROM pack_batches WHERE status = 'confirmed' AND heirloom = 1 AND spark_pack(pack_type)
        {account_filter} ORDER BY recorded_at DESC, batch_id DESC LIMIT 1
    """, keys).fetchone() if heirloom_count else None
    last_heirloom_at = None
    spark_count = pity_base + spark_total
    if last_heirloom is not None:
        last_heirloom_at, batch_id = last_heirloom
        spark_count = conn.execute(f"""
            SELECT COALESCE(SUM(quantity), 0) FROM pack_batches
            WHERE status = 'confirmed' AND spark_pack(pack_type)
              AND (recorded_at > ? OR (recorded_at = ? AND batch_id > ?)){account_filter}
        """, (last_heirloom_at, last_heirloom_at, batch_id, *keys)).fetchone()[0]
    recent = conn.execute(f"""
        SELECT pack_type FROM pack_batches WHERE status = 'confirmed'{account_filter}
        ORDER BY recorded_at DESC, batch_id DESC LIMIT 1
    """, keys).fetchone()
    return {
        "total": total, "spark_count": spark_count, "spark_target": SPARK_TARGET,
        "spark_remaining": max(0, SPARK_TARGET - spark_count),
        "spark_percent": round(min(100.0, spark_count * 100.0 / SPARK_TARGET), 1),
        "spark_total": spark_total, "heirloom_count": heirloom_count, "last_heirloom_at": last_heirloom_at,
        "batch_count": batch_count, "pending_count": pending_count, "type_counts": type_counts,
        "recent_type": (pack_group if grouped else normalize_pack_type)(recent["pack_type"]) if recent else None,
    }


def pack_type_options(conn, *, grouped=False):
    """标准包固定放在前面，再列出流水和汇总里出现过的活动包。"""
    rows = conn.execute("SELECT pack_type FROM pack_type_counts UNION SELECT pack_type FROM pack_batches")
    classify = pack_group if grouped else normalize_pack_type
    fixed = tuple(dict.fromkeys(map(pack_group, SPARK_TYPES))) if grouped else LEGACY_TYPES
    custom = {classify(row[0]) for row in rows}.difference(fixed, [UNKNOWN_PACK_TYPE])
    return [*fixed, *sorted(custom)]


def _copy_pack_row(conn, row, columns, overrides=None):
    overrides = overrides or {}
    names = ", ".join(columns)
    marks = ", ".join("?" for _ in columns)
    values = [overrides[column] if column in overrides else row[column] for column in columns]
    conn.execute(f"INSERT INTO main.pack_batches ({names}) VALUES ({marks})", values)


def _row_account(row):
    return row["account_id"] if "account_id" in row.keys() else None


def _pack_match_rank(main_row, src_row):
    """判断两份数据库的开箱批次是否为同一笔开箱（0=不是，越高越精确）。不看归哪个账号，同 cloud_backup._match_key。"""
    exact = ("recorded_at", "player_name", "quantity", "pack_type", "status", "source",
             "reason", "qty_shot", "reward_shot", "heirloom")
    if all(main_row[k] == src_row[k] for k in exact):
        return 3
    if (main_row["recorded_at"] != src_row["recorded_at"]
            or main_row["player_name"] != src_row["player_name"]
            or main_row["source"] != src_row["source"]):
        return 0
    # 同一物理开箱（如本地已核对或补记碎片，旧备份里仍是待核对/无碎片）：按截图凭证核对。
    same_qty = bool(main_row["qty_shot"] and main_row["qty_shot"] == src_row["qty_shot"])
    same_reward = bool(main_row["reward_shot"] and main_row["reward_shot"] == src_row["reward_shot"])
    qty_conflict = bool(main_row["qty_shot"] and src_row["qty_shot"] and main_row["qty_shot"] != src_row["qty_shot"])
    reward_conflict = bool(main_row["reward_shot"] and src_row["reward_shot"]
                           and main_row["reward_shot"] != src_row["reward_shot"])
    if (same_qty or same_reward) and not qty_conflict and not reward_conflict:
        return 2
    # 无凭证或补记碎片后换了奖励图的同一笔：同秒、同账号、同来源且数量和箱型一致。
    # 新版归类名可与旧版原名匹配 两种不同的旧原名不能仅凭同属一类就去重
    left, right = main_row["pack_type"], src_row["pack_type"]
    same_type = left == right or (not reward_conflict and (left == pack_group(right) or right == pack_group(left)))
    if (main_row["quantity"] is not None and main_row["quantity"] == src_row["quantity"]
            and same_type and not qty_conflict):
        return 1
    return 0


def merge_pack_batches(conn, account_of=None):
    """在云备份事务内合并 src 的流水，跳过已有批次并保留同秒先后顺序。account_of：云端的一行归这台电脑的哪个账号。"""
    src_cols = {row[1] for row in conn.execute("PRAGMA src.table_info(pack_batches)")}
    if not src_cols:
        return 0
    # 云备份入口先升级备份副本；直接合并旧表时也兼容尚未记录碎片的批次。
    heirloom = "" if "heirloom" in src_cols else ", 0 AS heirloom"
    src_rows = conn.execute(f"SELECT *{heirloom} FROM src.pack_batches ORDER BY recorded_at, batch_id").fetchall()
    if not src_rows:
        return 0
    by_time = {}
    for row in src_rows:
        by_time.setdefault(row["recorded_at"], []).append(row)
    added = 0
    main_cols = [row[1] for row in conn.execute("PRAGMA main.table_info(pack_batches)") if row[1] != "batch_id"]
    pack_cols = [column for column in main_cols if column in src_cols]

    def _mapped_acct(row):
        return account_of(row) if account_of is not None else None

    def _copy_src(row):
        overrides = {"account_id": _mapped_acct(row)} if "account_id" in pack_cols else None
        _copy_pack_row(conn, row, pack_cols, overrides)

    for recorded_at, group in by_time.items():
        main_rows = conn.execute(
            "SELECT * FROM main.pack_batches WHERE recorded_at = ? ORDER BY batch_id", (recorded_at,)
        ).fetchall()
        if not main_rows:
            for row in group:
                _copy_src(row)
                added += 1
            continue
        used_main = set()
        src_to_main = {}
        for rank in (3, 2, 1):
            for si, srow in enumerate(group):
                if si in src_to_main:
                    continue
                for mi, mrow in enumerate(main_rows):
                    if mi in used_main:
                        continue
                    if _pack_match_rank(mrow, srow) == rank:
                        src_to_main[si] = mi
                        used_main.add(mi)
                        break
        # 命中的行主库还没归属时采纳源行账号 避免永远未归属
        adopted = {}
        for si, mi in src_to_main.items():
            s_acct = _mapped_acct(group[si])
            if s_acct is not None and _row_account(main_rows[mi]) is None:
                adopted[main_rows[mi]["batch_id"]] = s_acct
                conn.execute("UPDATE main.pack_batches SET account_id = ? WHERE batch_id = ?",
                             (s_acct, main_rows[mi]["batch_id"]))
        unmatched_src = [si for si in range(len(group)) if si not in src_to_main]
        if not unmatched_src:
            continue
        matched_positions = [si for si in range(len(group)) if si in src_to_main]
        needs_reorder = bool(matched_positions) and min(unmatched_src) < max(matched_positions)
        if not needs_reorder:
            for si in unmatched_src:
                _copy_src(group[si])
                added += 1
            continue
        # 同秒部分重叠且备份补入了更早的批次：按源序重排该秒，避免较早批次拿到更大的 batch_id 破坏保底顺序。
        merged = []
        for si, srow in enumerate(group):
            if si in src_to_main:
                merged.append(("main", main_rows[src_to_main[si]]))
            else:
                merged.append(("src", srow))
        for mi, mrow in enumerate(main_rows):
            if mi not in used_main:
                merged.append(("main", mrow))
        ids = [mrow["batch_id"] for mrow in main_rows]
        conn.execute(f"DELETE FROM main.pack_batches WHERE batch_id IN ({','.join('?' * len(ids))})", ids)
        for origin, row in merged:
            if origin == "main":
                # 重排用旧快照重插 刚采纳的账号一起带上
                overrides = {"account_id": adopted[row["batch_id"]]} if row["batch_id"] in adopted and "account_id" in main_cols else None
                _copy_pack_row(conn, row, main_cols, overrides)
            else:
                _copy_src(row)
        added += len(unmatched_src)
    if added:
        rebuild_pack_type_counts(conn)
    return added
