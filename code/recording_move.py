"""旧录像后台一键安全迁移：预检、无锁磁盘复制、校验与隐藏旁车恢复。

仅搬迁录像根目录下的 YYYY-MM（按月份）与 highlights 子目录，包含隐藏的 .json、.jpg、.favorite 旁车，
跳过 _ 开头的临时目录与锁文件；严格做到不持锁执行磁盘 IO，全部复制校验通过后再切换 recording_dir
并清理已确认迁移的旧文件，任何失败均保留源文件并清理目标半成品。
"""

import logging
import os
import shutil
import threading
import traceback
from pathlib import Path

import app_settings
import data_move_fs
import paths
import recorder

log = logging.getLogger("evo")

HIDDEN_SUFFIXES = frozenset({".json", ".jpg", ".favorite"})
LOCK_FILES = frozenset({".evo-recordings.lock"})
SPACE_RATIO = 1.05
SPACE_RESERVE = 50 * 2**20
CHUNK = data_move_fs.CHUNK
MoveError = data_move_fs.MoveError

_lock = threading.Lock()
_cancel = threading.Event()
_job = {}


def _empty_state():
    return {
        "phase": "idle",
        "target": None,
        "source": None,
        "done_bytes": 0,
        "total_bytes": 0,
        "done_files": 0,
        "total_files": 0,
        "percent": 0,
        "moved_files": 0,
        "skipped": [],
        "error": None,
        "cancelled": False,
    }


def busy():
    with _lock:
        return _job.get("phase") in ("copying", "verifying")


def state():
    """返回当前迁移状态快照，仅在拷贝内存字典时短时持锁。"""
    with _lock:
        if not _job:
            return _empty_state()
        snap = dict(_job)
        snap["skipped"] = list(_job.get("skipped") or ())
    total = snap.get("total_bytes") or 0
    done = snap.get("done_bytes") or 0
    if snap["phase"] == "done":
        snap["percent"] = 100
    elif total > 0:
        snap["percent"] = min(99 if snap["phase"] == "copying" else 100, int(done * 100 / total))
    else:
        snap["percent"] = 0
    return snap


def cancel():
    """请求取消正在进行的迁移任务，由后台线程在分块边界响应并回滚目标半成品。"""
    if busy():
        _cancel.set()
        return True
    return False


def dismiss():
    """清除已完成或已失败的状态记录，回到 idle。"""
    with _lock:
        if _job.get("phase") in ("done", "failed"):
            _job.clear()


def _set(**fields):
    with _lock:
        _job.update(fields)


def _is_managed_subdir(root, entry):
    name = entry.name
    if name.startswith(recorder.TEMP_PREFIX):
        return False
    if not (recorder.MONTH_DIR.fullmatch(name) or name.lower() == recorder.HIGHLIGHT_DIR):
        return False
    try:
        return entry.is_dir() and not entry.is_symlink() and entry.resolve() == root / name
    except OSError:
        return False


def collect_files(src):
    """枚举录像根目录下的 YYYY-MM 与 highlights 子目录内全部普通文件（含隐藏旁车）。

    返回 (相对路径列表, 总字节数, 视频数)。跳过 _ 开头临时目录、锁文件与符号链接。
    """
    src = Path(src)
    files, total, videos = [], 0, 0
    if not src.is_dir():
        return files, total, videos
    root = src.resolve()
    try:
        entries = sorted(src.iterdir(), key=lambda p: p.name)
    except OSError:
        return files, total, videos
    for entry in entries:
        if not _is_managed_subdir(root, entry):
            continue
        for item in sorted(entry.rglob("*")):
            try:
                if item.is_symlink() or not item.is_file():
                    continue
                if item.name in LOCK_FILES or any(part.startswith(recorder.TEMP_PREFIX) for part in item.relative_to(entry).parts):
                    continue
                size = item.stat().st_size
            except OSError:
                continue
            rel = item.relative_to(src)
            files.append(rel)
            total += size
            if item.suffix.lower() == ".mp4":
                videos += 1
    return files, total, videos


def _same_drive(src, target):
    src_anc = data_move_fs.existing_ancestor(src)
    dst_anc = data_move_fs.existing_ancestor(target)
    if src_anc.drive and dst_anc.drive:
        return src_anc.drive.lower() == dst_anc.drive.lower()
    try:
        return os.stat(src_anc).st_dev == os.stat(dst_anc).st_dev
    except OSError:
        return False


def _required_bytes(total, same_drive):
    if same_drive:
        return SPACE_RESERVE
    return int(total * SPACE_RATIO) + SPACE_RESERVE


def _path_exists(path):
    try:
        return path.exists() or path.is_symlink()
    except OSError:
        return False


def _first_conflict(target, files):
    target = Path(target)
    if not target.exists():
        return None
    for rel in files:
        dest = target / rel
        if _path_exists(dest):
            return rel
        cur = dest.parent
        while cur != target and cur.parent != cur:
            if _path_exists(cur) and not cur.is_dir():
                return cur.relative_to(target)
            cur = cur.parent
    return None


def _format_mb(n):
    return max(1, round(n / 2**20))


def check(chosen, current, exe_dir=None, *, free_fn=None, inside_fn=None, writable_fn=None):
    """预检目标目录是否可安全迁移旧录像，返回检查结果字典。"""
    current = Path(current)
    exe_dir = Path(exe_dir or paths.EXE_DIR)
    inside = inside_fn or data_move_fs.inside
    writable = writable_fn or data_move_fs.writable
    raw = str(chosen or "").strip().strip('"')
    out = {
        "chosen": raw,
        "target": None,
        "source": str(current),
        "file_count": 0,
        "video_count": 0,
        "total_bytes": 0,
        "free_bytes": None,
        "same_drive": False,
        "problem": None,
    }
    if not raw:
        out["problem"] = "请先选一个文件夹"
        return out
    target = Path(raw)
    out["target"] = str(target)
    if not target.is_absolute() or not paths.local_absolute(raw):
        out["problem"] = "请写完整的路径，比如 D:\\Evo 录像（\\\\?\\、\\\\.\\ 开头的和相对路径不行）"
        return out
    if paths.same_path(target, current):
        out["problem"] = "录像已经保存在这里了"
        return out
    if inside(target, current) or inside(current, target):
        out["problem"] = "新位置不能在当前录像文件夹里面，当前录像文件夹也不能在新位置里面"
        return out
    if inside(target, exe_dir):
        out["problem"] = "这里在 Evo 的程序文件夹里，换新版本时会被一起删掉，请选程序文件夹外面的地方"
        return out

    files, total, videos = collect_files(current)
    out["file_count"] = len(files)
    out["video_count"] = videos
    out["total_bytes"] = total

    conflict = _first_conflict(target, files)
    if conflict is not None:
        out["problem"] = f"目标文件夹里已有同名录像或旁车文件（{conflict.as_posix()}），为避免覆盖请换一个位置"
        return out

    try:
        ancestor = data_move_fs.existing_ancestor(target)
        free = free_fn(ancestor) if free_fn is not None else shutil.disk_usage(ancestor).free
    except OSError:
        out["problem"] = data_move_fs.not_found(target)
        return out
    out["free_bytes"] = free
    same_drive = _same_drive(current, target)
    out["same_drive"] = same_drive
    need = _required_bytes(total, same_drive)
    if free < need:
        out["problem"] = f"目标盘空间不够：需要约 {_format_mb(need)} MB，目标盘仅剩 {_format_mb(free)} MB"
        return out

    problem = writable(target)
    if problem:
        out["problem"] = problem
    return out


def _mkdir_tracked(folder, stop_at, created_dirs):
    missing = []
    cur = Path(folder)
    stop = Path(stop_at) if stop_at is not None else None
    while cur != stop and cur.parent != cur and not cur.exists():
        missing.append(cur)
        cur = cur.parent
    for d in reversed(missing):
        try:
            d.mkdir()
        except FileExistsError:
            if not d.is_dir():
                raise
        else:
            created_dirs.append(d)
    if not Path(folder).is_dir():
        raise NotADirectoryError(f"路径已存在且不是文件夹：{folder}")


def _copy_chunked(src_file, dest_file, done, total, on_progress, cancel_event, on_create):
    with open(src_file, "rb") as fin:
        with open(dest_file, "xb") as fout:
            on_create()
            while True:
                if cancel_event.is_set():
                    raise MoveError("已取消迁移，原录像未改动")
                chunk = fin.read(CHUNK)
                if not chunk:
                    break
                fout.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)
    shutil.copystat(src_file, dest_file)
    return done


def _transfer_file(src_file, dest_file, done, total, *, same_drive, on_progress, cancel_event, on_create, free_fn=None):
    if same_drive:
        try:
            os.link(src_file, dest_file)
        except FileExistsError:
            raise
        except OSError:
            # 同盘不支持硬链接时回退分块复制 并在复制前复核跨盘标准空间余量
            ancestor = data_move_fs.existing_ancestor(dest_file.parent)
            free = free_fn(ancestor) if free_fn is not None else shutil.disk_usage(ancestor).free
            need = _required_bytes(total, same_drive=False)
            if free < need:
                raise MoveError(f"目标盘不支持同盘快移且空间不足：需要约 {_format_mb(need)} MB，仅剩 {_format_mb(free)} MB")
        else:
            on_create()
            done += src_file.stat().st_size
            if on_progress:
                on_progress(done, total)
            return done
    return _copy_chunked(src_file, dest_file, done, total, on_progress, cancel_event, on_create)


def _verify_and_hide(src, target, files, cancel_event):
    for rel in files:
        if cancel_event.is_set():
            raise MoveError("已取消迁移，原录像未改动")
        a, b = src / rel, target / rel
        if not b.is_file():
            raise MoveError(f"校验失败：目标缺少文件 {rel.as_posix()}")
        if a.stat().st_size != b.stat().st_size:
            raise MoveError(f"校验失败：文件大小不一致 {rel.as_posix()}")
        if b.suffix.lower() in HIDDEN_SUFFIXES:
            recorder.set_hidden(b, True)


def _cleanup_source(src, files):
    skipped = []
    touched_dirs = set()
    for rel in files:
        old = src / rel
        touched_dirs.add(old.parent)
        try:
            old.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            # 此处有意为之 旧文件正被播放或占用时跳过清理 不回滚已生效的新目录
            skipped.append(rel.as_posix())
    for folder in sorted(touched_dirs, key=lambda p: len(p.parts), reverse=True):
        cur = folder
        while cur != src and cur.parent != cur:
            try:
                cur.rmdir()
            except OSError:
                break
            cur = cur.parent
    return skipped


def migrate(src, target, *, default_dir=None, same_drive=None, cancel_event=None,
            on_progress=None, on_verify=None, free_fn=None, copy_fn=None):
    """同步执行一次录像迁移，供后台线程与契约测试直接调用。

    返回 {"moved_files", "total_bytes", "skipped", "target", "source"}。
    复制或校验失败时保留全部源文件，清理目标半成品并抛出 MoveError。
    """
    src, target = Path(src), Path(target)
    cancel_ev = cancel_event or threading.Event()
    files, total, _ = collect_files(src)
    conflict = _first_conflict(target, files)
    if conflict is not None:
        raise MoveError(f"目标文件夹里已有同名录像或旁车文件（{conflict.as_posix()}），为避免覆盖已取消迁移")
    use_same_drive = _same_drive(src, target) if same_drive is None else same_drive
    copied, created_dirs = [], []
    try:
        _mkdir_tracked(target, None, created_dirs)
        done = 0
        for idx, rel in enumerate(files, 1):
            if cancel_ev.is_set():
                raise MoveError("已取消迁移，原录像未改动")
            dest = target / rel
            if _path_exists(dest):
                raise MoveError(f"目标文件夹里已有同名录像或旁车文件（{rel.as_posix()}），为避免覆盖已取消迁移")
            _mkdir_tracked(dest.parent, target, created_dirs)
            try:
                if copy_fn is not None:
                    done = copy_fn(src / rel, dest, done, total, lambda r=rel: copied.append(r))
                else:
                    done = _transfer_file(
                        src / rel, dest, done, total,
                        same_drive=use_same_drive,
                        on_progress=lambda d, t, n=idx: on_progress(d, t, n, len(files)) if on_progress else None,
                        cancel_event=cancel_ev,
                        on_create=lambda r=rel: copied.append(r),
                        free_fn=free_fn,
                    )
            except FileExistsError as e:
                raise MoveError(f"目标文件夹里已有同名录像或旁车文件（{rel.as_posix()}），为避免覆盖已取消迁移") from e
            if on_progress:
                on_progress(done, total, idx, len(files))
        if on_verify:
            on_verify()
        _verify_and_hide(src, target, files, cancel_ev)
    except Exception as e:
        data_move_fs.cleanup_target(target, copied=copied, created_dirs=created_dirs)
        if isinstance(e, MoveError):
            raise
        raise MoveError(f"迁移复制时出错：{e}") from e

    # 此处有意为之 全部复制校验通过后再切换配置 随后清理旧文件避免新位置尚未生效时丢失数据
    base_default = Path(default_dir) if default_dir is not None else paths.DATA_DIR / "recordings"
    app_settings.set_value("recording_dir", None if paths.same_path(target, base_default) else str(target))
    skipped = _cleanup_source(src, files)
    return {
        "moved_files": len(files),
        "total_bytes": total,
        "skipped": skipped,
        "target": str(target),
        "source": str(src),
    }


def start(chosen, current, exe_dir=None, default_dir=None, *, free_fn=None):
    """校验并启动后台录像迁移线程；不可迁移时抛出 MoveError。"""
    if busy():
        raise MoveError("正在迁移录像，请稍等")
    info = check(chosen, current, exe_dir=exe_dir, free_fn=free_fn)
    if info["problem"]:
        raise MoveError(info["problem"])
    target = Path(info["target"])
    src = Path(current)
    with _lock:
        if _job.get("phase") in ("copying", "verifying"):
            raise MoveError("正在迁移录像，请稍等")
        _cancel.clear()
        _job.clear()
        _job.update(
            phase="copying",
            target=str(target),
            source=str(src),
            done_bytes=0,
            total_bytes=info["total_bytes"],
            done_files=0,
            total_files=info["file_count"],
            moved_files=0,
            skipped=[],
            error=None,
            cancelled=False,
        )
    threading.Thread(
        target=_run,
        args=(src, target, default_dir, info["same_drive"], free_fn),
        name="recording-move",
        daemon=True,
    ).start()
    return state()


def _run(src, target, default_dir, same_drive, free_fn):
    try:
        log.info("录像迁移：开始从 %s 迁移到 %s", src, target)
        result = migrate(
            src,
            target,
            default_dir=default_dir,
            same_drive=same_drive,
            cancel_event=_cancel,
            on_progress=lambda d, t, n, total_n: _set(done_bytes=d, total_bytes=t, done_files=n, total_files=total_n),
            on_verify=lambda: _set(phase="verifying"),
            free_fn=free_fn,
        )
    except Exception as e:  # noqa: BLE001
        cancelled = _cancel.is_set()
        error = str(e) if isinstance(e, MoveError) else f"迁移出错：{e}"
        log.info("录像迁移：未完成（%s），保留原目录 %s\n%s", error, src, traceback.format_exc())
        _set(phase="failed", error=error, cancelled=cancelled)
        return
    log.info(
        "录像迁移：已完成，共迁移 %d 个文件到 %s%s",
        result["moved_files"],
        target,
        f"，跳过 {len(result['skipped'])} 个被占用旧文件" if result["skipped"] else "",
    )
    _set(
        phase="done",
        done_bytes=result["total_bytes"],
        total_bytes=result["total_bytes"],
        done_files=result["moved_files"],
        total_files=result["moved_files"],
        moved_files=result["moved_files"],
        skipped=result["skipped"],
        error=None,
        cancelled=False,
    )
