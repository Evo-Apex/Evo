"""SQLite 连接关闭与 10 秒超时契约测试：验证初始化失败与只读查询不泄漏句柄，以及所有目标入口显式传入 >= 10s 超时。

运行：python tests/test_sqlite_connections.py
"""

import atexit
import gc
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"

_TEMP = Path(tempfile.mkdtemp(prefix="evo-sqlite-conn-"))


def _cleanup():
    gc.collect()
    shutil.rmtree(_TEMP, ignore_errors=True)


atexit.register(_cleanup)
os.environ["EVO_DATA_DIR"] = str(_TEMP)
sys.path.insert(0, str(CODE))

import account  # noqa: E402
import cloud_backup  # noqa: E402
import data_move_fs  # noqa: E402
import game_detect  # noqa: E402
import storage  # noqa: E402
import tester_answers  # noqa: E402


class _TrackedConnection(sqlite3.Connection):
    """记录 close() 调用状态的真实 SQLite 连接子类"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.evo_closed = False

    def close(self):
        self.evo_closed = True
        return super().close()


def _extract_timeout(args, kwargs):
    if "timeout" in kwargs:
        return kwargs["timeout"]
    if len(args) >= 2:
        return args[1]
    return None


@contextmanager
def _trace_sqlite_connect():
    """拦截 sqlite3.connect 记录真实连接关闭状态与显式 timeout 参数"""
    real_connect = sqlite3.connect
    records = []

    def traced_connect(*args, **kwargs):
        timeout = _extract_timeout(args, kwargs)
        call_kwargs = dict(kwargs)
        call_kwargs.setdefault("factory", _TrackedConnection)
        conn = real_connect(*args, **call_kwargs)
        records.append({
            "target": str(args[0]) if args else str(kwargs.get("database", "")),
            "timeout": timeout,
            "conn": conn,
        })
        return conn

    with mock.patch("sqlite3.connect", side_effect=traced_connect):
        yield records


def _seed_db(db_path):
    with closing(storage.connect(db_path)) as conn:
        storage.insert_match(conn, {
            "started_at": "2026-12-01 20:00:00",
            "ended_at": "2026-12-01 20:15:00",
            "player_name": "TesterOne",
            "mode": "ranked",
            "map": "世界边缘",
            "legend": "恶灵",
            "placement": 2,
            "kills": 3,
            "damage": 980,
            "rp_delta": 45,
        })
        storage.save_lobby(conn, {
            "read_at": "2026-12-01 20:20:00",
            "player_name": "TesterOne",
            "rank_tier": "钻石",
            "rank_division": "IV",
            "rank_progress": 320,
            "score": 14320,
        })
        conn.execute(
            "INSERT INTO season_stats (player_name, season, kind, season_name, games, wins, damage, kills, read_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("TesterOne", 31, "all", "第31赛季", 10, 2, 8500, 20, "2026-12-01 20:25:00", "saved"),
        )
        conn.commit()
    return db_path


def connection_cleanup_checks(folder):
    """契约 1：storage.connect() 初始化报错和 tester_answers 只读查询都不泄漏未关闭连接"""
    out = {}

    corrupt_db = folder / "corrupt.db"
    corrupt_db.write_bytes(b"not a valid sqlite database file")
    with _trace_sqlite_connect() as records:
        raised = False
        try:
            storage.connect(corrupt_db)
        except sqlite3.DatabaseError:
            raised = True
    out["storage.connect 初始化失败时关闭连接并抛出原异常"] = (
        raised and len(records) == 1 and records[0]["conn"].evo_closed
    )

    seeded_db = _seed_db(folder / "seeded.db")
    empty_db = folder / "empty.db"
    with closing(sqlite3.connect(empty_db)) as conn:
        conn.execute("CREATE TABLE matches (match_id INTEGER PRIMARY KEY, ended_at TEXT)")
        conn.commit()

    start = datetime(2026, 12, 1, 19, 0, 0)
    end = datetime(2026, 12, 1, 21, 0, 0)

    with _trace_sqlite_connect() as records:
        matches = tester_answers.evo_matches(seeded_db, start, end)
        lobbies = tester_answers.lobby_readings(seeded_db, start, end)
        seasons = tester_answers.season_rows(seeded_db, start, end)
        empty_lobbies = tester_answers.lobby_readings(empty_db, start, end)
        empty_seasons = tester_answers.season_rows(empty_db, start, end)

    out["tester_answers 只读查询返回数据且全部连接立即关闭"] = (
        len(matches) == 1
        and len(lobbies) == 1
        and len(seasons) == 1
        and empty_lobbies == []
        and empty_seasons == []
        and len(records) == 5
        and all(r["conn"].evo_closed for r in records)
    )
    return out


def sqlite_timeout_checks(folder):
    """契约 2：storage/cloud_backup/data_move_fs 目标入口全部显式传入 timeout >= 10.0"""
    out = {}

    src_dir = folder / "data_dir"
    db_path = _seed_db(src_dir / "data" / "evo.db")

    with _trace_sqlite_connect() as records:
        with closing(storage.connect(db_path)) as conn:
            storage.backup_db(conn, folder / "storage_bak.db")
    out["storage.backup_db 显式传入 timeout >= 10.0"] = (
        len(records) >= 2 and all(r["timeout"] is not None and r["timeout"] >= 10.0 for r in records)
    )

    with _trace_sqlite_connect() as records:
        archive_bytes, info = cloud_backup.make_archive(db_path)
    out["cloud_backup.make_archive 全部连接显式传入 timeout >= 10.0"] = (
        info["matches"] == 1
        and len(records) >= 3
        and all(r["timeout"] is not None and r["timeout"] >= 10.0 for r in records)
    )

    with _trace_sqlite_connect() as records:
        checked = cloud_backup._check(db_path)
    out["cloud_backup._check 显式传入 timeout >= 10.0"] = (
        checked == 1
        and len(records) == 1
        and records[0]["timeout"] is not None
        and records[0]["timeout"] >= 10.0
    )

    restore_target = _seed_db(folder / "restore_target.db")
    with (
        mock.patch.object(game_detect, "game_running", return_value=False),
        mock.patch.object(account, "state", return_value=None),
        mock.patch.object(account, "call", return_value=archive_bytes),
        _trace_sqlite_connect() as records,
    ):
        restored = cloud_backup.restore("dev1", "2026-12-01", db_path=restore_target)
    live_timeouts = [r["timeout"] for r in records if Path(r["target"]).resolve() == restore_target.resolve()]
    out["cloud_backup.restore 全部连接 timeout >= 10.0 且保留主库 timeout=15"] = (
        restored["matches"] == 1
        and len(records) >= 5
        and all(r["timeout"] is not None and r["timeout"] >= 10.0 for r in records)
        and 15 in live_timeouts
    )

    with _trace_sqlite_connect() as records:
        desc = data_move_fs.describe_data(src_dir)
    out["data_move_fs.describe_data 显式传入 timeout >= 10.0"] = (
        desc is not None
        and desc["games"] == 1
        and len(records) == 1
        and records[0]["timeout"] is not None
        and records[0]["timeout"] >= 10.0
    )

    with _trace_sqlite_connect() as records:
        data_move_fs.backup_db(db_path, folder / "move_bak_plain.db", exclusive=False)
        data_move_fs.backup_db(db_path, folder / "move_bak_exclusive.db", exclusive=True)
    out["data_move_fs.backup_db 普通与独占模式均显式传入 timeout >= 10.0"] = (
        len(records) == 4
        and all(r["timeout"] is not None and r["timeout"] >= 10.0 for r in records)
    )

    with _trace_sqlite_connect() as records:
        games = data_move_fs.games_count(db_path)
    out["data_move_fs.games_count 显式传入 timeout >= 10.0"] = (
        games == 1
        and len(records) == 1
        and records[0]["timeout"] is not None
        and records[0]["timeout"] >= 10.0
    )

    with _trace_sqlite_connect() as records:
        integrity = data_move_fs.db_integrity(db_path)
    out["data_move_fs.db_integrity 显式传入 timeout >= 10.0"] = (
        integrity == "ok"
        and len(records) == 1
        and records[0]["timeout"] is not None
        and records[0]["timeout"] >= 10.0
    )
    return out


def wal_mode_checks(folder):
    """契约 3：磁盘库启用 WAL 与 NORMAL 同步 内存库保持 memory"""
    out = {}
    wal_db = folder / "wal_contract.db"
    with closing(storage.connect(wal_db)) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        sync = conn.execute("PRAGMA synchronous").fetchone()[0]
    out[f"storage.connect 磁盘库启用 WAL 与 NORMAL 同步（mode={mode} sync={sync}）"] = (
        str(mode).lower() == "wal" and sync == 1
    )
    with closing(storage.connect(":memory:")) as mem:
        mem_mode = mem.execute("PRAGMA journal_mode").fetchone()[0]
    out[f"storage.connect 内存库跳过 WAL（mode={mem_mode}）"] = str(mem_mode).lower() == "memory"

    net_db = folder / "net_skip.db"
    with closing(sqlite3.connect(net_db)) as net_conn:
        with mock.patch.object(storage.ctypes.windll.kernel32, "GetDriveTypeW", return_value=4):
            remote_detected = storage._is_network_path(net_db)
            storage._enable_wal(net_conn, net_db)
        net_mode = net_conn.execute("PRAGMA journal_mode").fetchone()[0]
    unc_detected = storage._is_network_path(r"\\nas\share\evo.db")
    out[f"UNC 与映射网络盘跳过 WAL（unc={unc_detected} remote={remote_detected} mode={net_mode}）"] = (
        unc_detected and remote_detected and str(net_mode).lower() == "delete"
    )
    return out


def main():
    cleanup_dir = _TEMP / "cleanup"
    timeout_dir = _TEMP / "timeouts"
    wal_dir = _TEMP / "wal"
    cleanup_dir.mkdir(parents=True, exist_ok=True)
    timeout_dir.mkdir(parents=True, exist_ok=True)
    wal_dir.mkdir(parents=True, exist_ok=True)
    checks = {}
    checks.update(connection_cleanup_checks(cleanup_dir))
    checks.update(sqlite_timeout_checks(timeout_dir))
    checks.update(wal_mode_checks(wal_dir))

    failed = []
    for name, ok in checks.items():
        mark = "OK" if ok else "FAIL"
        print(f"  [{mark}] {name}")
        if not ok:
            failed.append(name)

    print(f"\n共 {len(checks)} 项，通过 {len(checks) - len(failed)} 项，失败 {len(failed)} 项。")
    #: ⚠ 第 130 轮：铁律 19 那一档 —— 这一组原来尾巴写 `return 1 if failed else 0`（回**退出码**），
    #: `tools/qt_bgcheck.py` 的元测试扫全仓 `tests/test_*.py` 就要 0 个 ⇒ 红「没有一组回退出码」。
    #: 上游 #293 那批加的这一组没跟上（CI 不跑 run_all，所以那边一直没露）
    return not failed


if __name__ == "__main__":
    #: ⚠ 铁律 19 第二支：`SystemExit(0 if main() else 1)`，别写 `SystemExit(main())`
    raise SystemExit(0 if main() else 1)
