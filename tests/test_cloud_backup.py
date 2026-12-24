"""云备份空闲指纹短路与先哈希后压缩契约测试 覆盖零库复制跳过、元数据变动跳过 gzip、extras 与新局变更上传及强制备份

运行：python tests/test_cloud_backup.py
"""

import gzip
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # noqa: E402  要在项目代码之前导入（设置临时数据文件夹）

import account  # noqa: E402
import account_store  # noqa: E402
import app_settings  # noqa: E402
import cloud_backup  # noqa: E402
import game_detect  # noqa: E402
import pack_storage  # noqa: E402
import storage  # noqa: E402


def _add_match(conn, ended_at, player_name="玩家甲", damage=1200):
    return storage.insert_match(conn, {
        "started_at": ended_at,
        "ended_at": ended_at,
        "player_name": player_name,
        "mode": "ranked",
        "map": "世界边缘",
        "legend": "恶灵",
        "placement": 3,
        "kills": 4,
        "damage": damage,
        "rp_delta": 30,
        "needs_review": 0,
    })


def _reset_settings():
    for key in (cloud_backup.LAST_KEY, cloud_backup.LAST_BY_ACCOUNT_KEY,
                cloud_backup.DISPLAY_NAMES_KEY, cloud_backup.DEFAULT_VIEW_KEY,
                pack_storage.PITY_BASE_KEY):
        app_settings.set_value(key, None)


def idle_fingerprint_short_circuit_checks(folder):
    """契约测试 1：完成一次真实备份后，库与 extras 未变更时直接指纹短路，不调用 backup_db、gzip 与上传接口"""
    out = {}
    _reset_settings()
    acct = {"id": "a" * 32, "email": "a@example.com", "nickname": "甲"}
    db_path = folder / "idle_short_circuit.db"
    conn = storage.connect(db_path)
    try:
        _add_match(conn, "2026-12-10 20:00:00", "玩家甲", damage=1500)
    finally:
        conn.close()
    account_store.sync_db_owner(db_path, acct["id"])
    app_settings.set_value(cloud_backup.DISPLAY_NAMES_KEY, {db_path.name: {"1": "主号"}})
    app_settings.set_value(cloud_backup.DEFAULT_VIEW_KEY, {db_path.name: "recent"})

    uploads = []

    def fake_call(method, path, data=None, headers=None, **kwargs):
        uploads.append((method, path, len(data or b""), dict(headers or {})))
        return {"ok": True, "day": "2026-12-10"}

    with mock.patch.object(account, "state", return_value=acct), \
            mock.patch.object(account, "device_id", return_value="d" * 32), \
            mock.patch.object(account, "device_label", return_value="TestPC"), \
            mock.patch.object(account, "call", side_effect=fake_call), \
            mock.patch.object(game_detect, "game_running", return_value=False):
        first = cloud_backup.backup_now(db_path=db_path)
        uploads.clear()

        with mock.patch.object(storage, "backup_db", wraps=storage.backup_db) as spy_backup_db, \
                mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            second = cloud_backup.backup_now(db_path=db_path)
            short_circuit_ok = (
                first is not None and first.get("ok") is True and not first.get("skipped")
                and second == {"ok": True, "skipped": True, "matches": 1, "size": first["size"]}
                and not uploads
                and spy_backup_db.call_count == 0
                and spy_gzip.call_count == 0
            )

        # clear_last 必须同步清除进程内指纹缓存 下次校验回退完整快照并重新上传
        cloud_backup.clear_last(acct["id"])
        uploads.clear()
        with mock.patch.object(storage, "backup_db", wraps=storage.backup_db) as spy_backup_db, \
                mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            after_clear = cloud_backup.backup_now(db_path=db_path)
            clear_ok = (
                after_clear is not None and after_clear.get("ok") is True and not after_clear.get("skipped")
                and len(uploads) == 1
                and spy_backup_db.call_count == 1
                and spy_gzip.call_count == 1
            )

        # 并发写入保护 快照期间库被写入新对局时不得写入旧指纹 下次调用必须检测到新对局并上传
        uploads.clear()
        orig_backup_db = storage.backup_db
        injected = {"done": False}

        def concurrent_writer_backup_db(source, target):
            orig_backup_db(source, target)
            if not injected["done"]:
                injected["done"] = True
                wconn = storage.connect(db_path)
                try:
                    _add_match(wconn, "2026-12-10 21:00:00", "玩家甲", damage=2200)
                finally:
                    wconn.close()

        # 修改文件时间戳触发指纹未命中从而进入快照阶段 并在快照期间并发写入一局
        st = os.stat(db_path)
        os.utime(db_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        with mock.patch.object(storage, "backup_db", side_effect=concurrent_writer_backup_db):
            during_write = cloud_backup.backup_now(db_path=db_path)
        after_write = cloud_backup.backup_now(db_path=db_path)
        concurrent_ok = (
            during_write.get("skipped") is True
            and after_write.get("ok") is True and not after_write.get("skipped")
            and after_write.get("matches") == 2
            and len(uploads) == 1
        )

    out["空闲指纹短路：无变更零 backup_db/gzip/上传，clear_last 与并发写入正确失效缓存"] = (
        short_circuit_ok and clear_ok and concurrent_ok
    )
    return out


def hash_before_compress_and_change_upload_checks(folder):
    """契约测试 2：指纹失效但内容未变时仅做快照哈希并跳过 gzip，extras/对局变更或 force=True 正常压缩上传"""
    out = {}
    _reset_settings()
    acct = {"id": "b" * 32, "email": "b@example.com", "nickname": "乙"}
    db_path = folder / "hash_first.db"
    conn = storage.connect(db_path)
    try:
        _add_match(conn, "2026-12-11 20:00:00", "玩家乙", damage=1800)
    finally:
        conn.close()
    account_store.sync_db_owner(db_path, acct["id"])
    app_settings.set_value(cloud_backup.DISPLAY_NAMES_KEY, {db_path.name: {"1": "旧展示名"}})

    uploads = []

    def fake_call(method, path, data=None, headers=None, **kwargs):
        uploads.append((method, path, data or b"", dict(headers or {})))
        return {"ok": True, "day": "2026-12-11"}

    with mock.patch.object(account, "state", return_value=acct), \
            mock.patch.object(account, "device_id", return_value="e" * 32), \
            mock.patch.object(account, "device_label", return_value="TestPC"), \
            mock.patch.object(account, "call", side_effect=fake_call), \
            mock.patch.object(game_detect, "game_running", return_value=False):
        first = cloud_backup.backup_now(db_path=db_path)
        uploads.clear()

        # 仅修改库文件 mtime 不改内容 应回退快照哈希比对并跳过 gzip 压缩
        st = os.stat(db_path)
        os.utime(db_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        with mock.patch.object(storage, "backup_db", wraps=storage.backup_db) as spy_backup_db, \
                mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            touched = cloud_backup.backup_now(db_path=db_path)
            hash_only_ok = (
                first is not None and first.get("ok") is True
                and touched == {"ok": True, "skipped": True, "matches": 1, "size": first["size"]}
                and not uploads
                and spy_backup_db.call_count == 1
                and spy_gzip.call_count == 0
            )

        # 指纹重建后再次无变更调用应恢复零 backup_db/gzip 短路
        with mock.patch.object(storage, "backup_db", wraps=storage.backup_db) as spy_backup_db, \
                mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            rehit = cloud_backup.backup_now(db_path=db_path)
            rehit_ok = (
                rehit.get("skipped") is True
                and spy_backup_db.call_count == 0
                and spy_gzip.call_count == 0
            )

        # 仅修改 extras（展示名）且不改库文件 空闲指纹自动失效并完成压缩上传
        app_settings.set_value(cloud_backup.DISPLAY_NAMES_KEY, {db_path.name: {"1": "新展示名"}})
        uploads.clear()
        with mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            extras_res = cloud_backup.backup_now(db_path=db_path)
            extras_ok = (
                extras_res.get("ok") is True and not extras_res.get("skipped")
                and len(uploads) == 1
                and spy_gzip.call_count == 1
                and uploads[0][2][:2] == b"\x1f\x8b"
            )

        # 写入新对局 空闲指纹失效并完成压缩上传
        wconn = storage.connect(db_path)
        try:
            _add_match(wconn, "2026-12-11 21:00:00", "玩家乙", damage=2600)
        finally:
            wconn.close()
        uploads.clear()
        with mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            match_res = cloud_backup.backup_now(db_path=db_path)
            match_ok = (
                match_res.get("ok") is True and not match_res.get("skipped")
                and match_res.get("matches") == 2
                and len(uploads) == 1
                and spy_gzip.call_count == 1
            )

        # 无变更但 force=True 必须绕过空闲指纹与哈希跳过 强制压缩上传
        uploads.clear()
        with mock.patch.object(storage, "backup_db", wraps=storage.backup_db) as spy_backup_db, \
                mock.patch.object(gzip, "GzipFile", wraps=gzip.GzipFile) as spy_gzip:
            force_res = cloud_backup.backup_now(force=True, db_path=db_path)
            force_ok = (
                force_res.get("ok") is True and not force_res.get("skipped")
                and force_res.get("matches") == 2
                and len(uploads) == 1
                and spy_backup_db.call_count == 1
                and spy_gzip.call_count == 1
            )

    out["先哈希后压缩与变更上传：仅 mtime 变动跳过 gzip，extras/新局/force=True 正常压缩上传"] = (
        hash_only_ok and rehit_ok and extras_ok and match_ok and force_ok
    )
    return out


def main():
    print("云备份空闲指纹短路与先哈希后压缩契约测试")
    with tempfile.TemporaryDirectory(prefix="evo-test-cloud-backup-") as tmp:
        folder = Path(tmp)
        checks = {
            **idle_fingerprint_short_circuit_checks(folder),
            **hash_before_compress_and_change_upload_checks(folder),
        }
    _reset_settings()
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
