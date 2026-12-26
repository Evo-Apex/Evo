"""双视角复盘的外部本地视频句柄登记表 仅存进程内存 绝不向前端暴露磁盘路径。"""

import json
import logging
import secrets
import stat
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Callable

import paths
import recorder


class ExternalVideoError(Exception):
    """仅携带可直接展示给玩家的外部视频校验错误 零重依赖"""


class ExternalCoverageError(ExternalVideoError):
    """外部视频时长不足 30 秒"""

MAX_ENTRIES = 16
DEFAULT_ALLOWED_EXTS = (".mp4",)
MIN_DURATION = 30.0
MAX_SIDECAR_BYTES = 2 * 1024 * 1024

_LOCK = threading.Lock()
_ENTRIES: OrderedDict[str, "ExternalEntry"] = OrderedDict()


@dataclass(frozen=True)
class ExternalEntry:
    ext_id: str
    path: Path
    stamp: tuple
    sidecar_stamp: tuple | None
    duration: float
    meta: dict | None
    has_meta: bool
    display_name: str
    is_pack: bool
    scope: tuple | None
    cleanup: Callable[[], None] | None = None


def file_stamp(path: Path) -> tuple:
    st = path.stat(follow_symlinks=False)
    if path.is_symlink() or not stat.S_ISREG(st.st_mode):
        raise ExternalVideoError("所选文件无效或已变化，请重新选择。")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def has_valid_started(meta) -> bool:
    if not isinstance(meta, dict):
        return False
    started = meta.get("started")
    if not isinstance(started, str) or not started.strip():
        return False
    try:
        datetime.fromisoformat(started).timestamp()
        first = float(meta.get("first_frame", 0))
    except (TypeError, ValueError, OverflowError, OSError):
        return False
    return isfinite(first) and 0 <= first < 86400


def _read_optional_sidecar(video: Path) -> tuple[dict | None, tuple | None]:
    side = video.with_suffix(".json")
    try:
        st = side.stat(follow_symlinks=False)
        if side.is_symlink() or not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SIDECAR_BYTES:
            return None, None
        side_stamp = st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
        meta = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None, None
    if not has_valid_started(meta):
        return None, None
    return meta, side_stamp


def _run_cleanups(callbacks):
    for cb in callbacks:
        try:
            cb()
        except Exception as exc:  # noqa: BLE001 清理异常记日志不阻断登记或释放流程
            logging.getLogger("evo").warning("清理外部录像临时资源失败：%s", exc)


def register(
    path,
    *,
    allowed_exts=DEFAULT_ALLOWED_EXTS,
    scope=None,
    meta=None,
    sidecar_stamp=None,
    cleanup=None,
    display_name=None,
    is_pack=False,
) -> dict:
    registered = False
    try:
        raw = str(path or "").strip()
        if not paths.local_drive_absolute(raw):
            raise ExternalVideoError("只支持选择本机磁盘上的视频文件。")
        p = Path(raw)
        if p.is_symlink():
            raise ExternalVideoError("不支持符号链接视频文件。")
        exts = tuple(str(e).lower() for e in allowed_exts)
        if p.suffix.lower() not in exts:
            raise ExternalVideoError("不支持所选文件类型。")
        try:
            resolved = p.resolve(strict=True)
        except OSError:
            raise ExternalVideoError("找不到所选视频文件。") from None
        if not paths.local_drive_absolute(resolved) or resolved.is_symlink() or resolved.suffix.lower() not in exts:
            raise ExternalVideoError("所选文件无效或已变化，请重新选择。")
        try:
            stamp = file_stamp(resolved)
        except OSError:
            raise ExternalVideoError("找不到所选视频文件。") from None
        duration = recorder.mp4_duration(resolved)
        if duration is None or not isfinite(duration):
            raise ExternalVideoError("无法读取所选 MP4 的完整时长，请检查文件是否损坏。")
        if duration < MIN_DURATION:
            raise ExternalCoverageError("所选视频不足 30 秒，无法用于双视角复盘。")
        if meta is None:
            meta, sidecar_stamp = _read_optional_sidecar(resolved)
        valid_meta = has_valid_started(meta)
        stored_meta = meta if (valid_meta or is_pack) else None
        stored_sidecar = sidecar_stamp if valid_meta else None
        name = str(display_name or resolved.name)
        ext_id = secrets.token_urlsafe(16)
        entry = ExternalEntry(
            ext_id=ext_id,
            path=resolved,
            stamp=stamp,
            sidecar_stamp=stored_sidecar,
            duration=float(duration),
            meta=stored_meta,
            has_meta=valid_meta,
            display_name=name,
            is_pack=bool(is_pack),
            scope=scope,
            cleanup=cleanup,
        )
        evicted = []
        with _LOCK:
            _ENTRIES[ext_id] = entry
            registered = True
            while len(_ENTRIES) > MAX_ENTRIES:
                _, old = _ENTRIES.popitem(last=False)
                if old.cleanup is not None:
                    evicted.append(old.cleanup)
    except BaseException:
        # 此处有意为之 登记失败且未入表时回收临时资源 避免解压目录泄漏
        if not registered and cleanup is not None:
            _run_cleanups([cleanup])
        raise
    # 此处有意为之 锁外执行清理回调 避免持锁阻塞
    if evicted:
        _run_cleanups(evicted)
    return {
        "ext_id": ext_id,
        "name": name,
        "duration": round(float(duration), 3),
        "has_meta": valid_meta,
        "is_pack": bool(is_pack),
    }


def resolve(ext_id, *, scope=None) -> ExternalEntry | None:
    if not isinstance(ext_id, str) or not ext_id:
        return None
    with _LOCK:
        entry = _ENTRIES.get(ext_id)
        if entry is None or (entry.scope is not None and entry.scope != scope):
            return None
        _ENTRIES.move_to_end(ext_id)
    if not paths.local_drive_absolute(entry.path):
        return None
    try:
        if entry.path.is_symlink() or file_stamp(entry.path) != entry.stamp:
            return None
        if entry.sidecar_stamp is not None and file_stamp(entry.path.with_suffix(".json")) != entry.sidecar_stamp:
            return None
    except (OSError, ExternalVideoError):
        return None
    return entry


def entry_revision(entry: ExternalEntry) -> tuple:
    return entry.stamp, entry.sidecar_stamp


def release(ext_id=None) -> int:
    if ext_id is None:
        return clear()
    if not isinstance(ext_id, str) or not ext_id:
        return 0
    with _LOCK:
        entry = _ENTRIES.pop(ext_id, None)
    if entry is None:
        return 0
    # 此处有意为之 锁外执行清理回调 避免持锁阻塞
    if entry.cleanup is not None:
        _run_cleanups([entry.cleanup])
    return 1


def clear() -> int:
    with _LOCK:
        items = list(_ENTRIES.values())
        _ENTRIES.clear()
    # 此处有意为之 锁外执行清理回调 避免持锁阻塞
    callbacks = [item.cleanup for item in items if item.cleanup is not None]
    if callbacks:
        _run_cleanups(callbacks)
    return len(items)
