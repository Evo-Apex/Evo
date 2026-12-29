"""记录时存下的截图留不留（原则 2"本地优先"：识别完就删，只留总结页截图和"待确认"的局要用的截图）。

- 默认"识别完就删"：大厅、开局画面不存；总结页、经验值页先存一张，一局彻底结束时（下一局开局，或停止记录），
  不需要确认的删掉、数据库里的截图位置清空；"待确认"的局留着，在战绩页对着改
  （为什么要等一局结束：总结页常常名次还没滑进来就先存下、标待确认，过一会儿经验值页补上名次才取消待确认）
- 总结页截图（自己和队友的击杀、伤害、名次那一页，live_collect.SummaryWatcher 存的"第几局_时间.png"）一直留着
  （2026-10-24 用户决定），战绩页随时能看；识别完转成 JPG（质量 85，2560×1440 的约 0.45 MB，PNG 约 2.5 MB），
  数据库里的截图位置跟着改。战绩页确认一局时也留着，删除这一局时才一起删
- "保留全部截图"（数据文件夹 settings.json 里的 keep_all_screenshots）：全部留着，和以前一样，用来攒测试集。
  记录程序每局结束时看一眼这个开关，改了从下一局开始生效（2026-10-17 用户要求）：打开时，刚结束的这一局也不删；
  关掉时，这次记录里之前存下的都不删（以前存下的不自动删），之后的局识别完就删
- 截图存在项目的 captures/ 时（用源码运行；源码运行 evo_app.py 时战绩记进安装版、截图仍存进项目，见 source_run.py）：
  不管开关，永远保留全部——项目里的 captures/ 就是测试集
- 只删这次记录的文件夹里的截图，以前存下的不动
- 战绩页确认（保存）或删除一局时，删掉这一局的截图（discard）
- 设置页"删除已识别完的截图"按钮（clean_up）：以前存下的也按同样的规则删（总结页截图转成 JPG），正在记录的文件夹不动
- 一次记录的截图按画面类型分文件夹存（path_for，2026-11-02 合并 PR #3）：captures/live/<开始时间>/summary/、xp/、hud/……；
  以前平铺存的可以用 organize 移进去，战绩里的截图位置跟着改（设置页原来有"整理截图"按钮，2026-11-07 用户删了，函数留着）
- 每次记录的文件夹里还有一个 aspect.json（ASPECT_RECORD，2026-11-30 起）：记录程序用的游戏画面比例，测试按它读截图；
  截图都删光时它也一起删（prune）
"""

import multiprocessing
import os
import re
import sqlite3
from collections import namedtuple
from pathlib import Path

from PIL import Image  # 托盘程序本来就载入了（托盘图标），转 JPG 不用另外载入 OpenCV

import account_store
import app_settings
import storage
from paths import APP_DIR, CAPTURES_DIR, DB_PATH, FROZEN, data_absolute, data_relative

KEEP_ALL_KEY = "keep_all_screenshots"
PROJECT_CAPTURES = APP_DIR / "captures"  # 用源码运行时项目里的截图文件夹（测试集）
SUMMARY_NAME = re.compile(r"\d{2,}_\d{6}\.(png|jpg)", re.IGNORECASE)  # 总结页截图：第几局_存下的时间，如 01_213331.png
SHOT_TYPES = (  # 文件名开头 → 放进哪个文件夹（按顺序找第一个对上的；都对不上放进 OTHER_TYPE）
    (SUMMARY_NAME, "summary"),
    (re.compile(r"summary_", re.IGNORECASE), "summary"),  # 保留全部截图时进入、离开总结页的那一帧
    (re.compile(r"xp_", re.IGNORECASE), "xp"),
    (re.compile(r"eliminated_", re.IGNORECASE), "eliminated"),
    (re.compile(r"champion_", re.IGNORECASE), "champion"),
    (re.compile(r"squad_out_", re.IGNORECASE), "squad_out"),
    (re.compile(r"lobby_", re.IGNORECASE), "lobby"),
    (re.compile(r"match_start_", re.IGNORECASE), "match_start"),
    (re.compile(r"hud_", re.IGNORECASE), "hud"),
)
OTHER_TYPE = "other"
ASPECT_RECORD = "aspect.json"  # 每次记录的截图文件夹里记下用的游戏画面比例（记录程序写，测试按它读截图；见 game_aspect.AspectWatcher）
JPG_QUALITY = 85  # 名字、数字和原图看不出差别（2026-10-24 对比过）
JPG_RATIO = 0.18  # 设置页估算能腾出多少用：JPG 大约是 PNG 的这么多
Cleaned = namedtuple("Cleaned", "deleted converted freed")  # 删了几张、几张总结页截图转成了 JPG、腾出多少字节


def is_summary(path):
    """是不是总结页截图（按文件名）。"""
    return bool(path) and SUMMARY_NAME.fullmatch(Path(path).name) is not None


def shot_type(path):
    """按记录程序的文件名认出截图是哪个画面（放进哪个文件夹）；没认出的放进 other。"""
    name = Path(path).name
    return next((folder for pattern, folder in SHOT_TYPES if pattern.match(name)), OTHER_TYPE)


def path_for(folder, name):
    """一局里按截图类型分目录，文件名保持原样，方便按时间排序和重放。"""
    return Path(folder) / shot_type(name) / Path(name).name


def organizable_count(skip=None):
    """旧的平铺截图中，尚未归入类型目录的文件数；跳过正在记录的目录。"""
    return sum(1 for folder in finished_folders(skip=skip) for path in folder.iterdir()
               if path.is_file() and path.suffix.lower() in (".png", ".jpg"))


def organize(conn, skip=None):
    """整理截图（设置页的按钮 2026-11-07 删了）：以前平铺存的截图移进画面类型文件夹，战绩里的截图位置跟着改；正在记录的文件夹（skip）不动。
    按截图实际是哪个文件找对应的局（数据库里可能是相对路径，也可能是完整路径）。返回移了几张。"""
    used = {}  # 截图（绝对路径）→ 用它的局
    for row in conn.execute("SELECT match_id, evidence_path FROM matches WHERE evidence_path IS NOT NULL"):
        used.setdefault(data_absolute(row["evidence_path"]).resolve(), []).append(row["match_id"])
    moved = 0
    for folder in finished_folders(skip=skip):
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.suffix.lower() not in (".png", ".jpg"):
                continue
            target = path_for(folder, path.name)
            if target.exists():
                continue
            target.parent.mkdir(exist_ok=True)
            old = path.resolve()
            path.replace(target)
            for match_id in used.get(old, []):
                storage.update_match(conn, match_id, {"evidence_path": data_relative(target)})
            moved += 1
    return moved


def prune(folder):
    """删掉 folder 里空的画面类型文件夹；整个都空了（只剩记下的游戏画面比例 ASPECT_RECORD 也算），folder 也删掉。
    里面还有文件的删不掉，不管。"""
    folder = Path(folder)
    if not folder.is_dir():
        return
    for child in sorted((p for p in folder.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            child.rmdir()
        except OSError:
            pass
    left = list(folder.iterdir())
    if [p.name for p in left] == [ASPECT_RECORD]:
        try:
            left[0].unlink()  # 截图都删了，记下的比例也没用了
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        pass


def image_size(evidence_path):
    """截图的宽、高（只读文件头），战绩页事先给截图留好位置用，免得下载完把下面的内容推下去。读不到返回 None。"""
    if not evidence_path:
        return None
    try:
        with Image.open(data_absolute(evidence_path)) as img:
            return img.size
    except (OSError, ValueError):
        return None


def in_project():
    """截图存在项目的 captures/（用源码运行）：那里是测试集，一张都不删。"""
    return not FROZEN and CAPTURES_DIR.resolve() == PROJECT_CAPTURES.resolve()


def keep_all():
    """这次记录要不要保留全部截图。"""
    if in_project():
        return True
    return bool(app_settings.get(KEEP_ALL_KEY, False))


def _conn_db_path(conn):
    """查询当前连接对应的主库文件路径 内存库或异常时返回 None"""
    try:
        for row in conn.execute("PRAGMA database_list").fetchall():
            if row[1] == "main" and row[2]:
                return Path(row[2])
    except sqlite3.Error:
        pass
    return None


def _other_db_refs(conn, names):
    """收集同目录下其他 Evo 数据库仍在引用的截图绝对路径 读库或列目录失败返回 None 拒绝删除和转换
    names 是这次要动的截图的文件名 文件名对得上的才算完整路径 一张约 0.5 毫秒 几万局全算要十几秒"""
    current = _conn_db_path(conn)
    if current is None:
        return frozenset()
    base = current.with_name(DB_PATH.name)
    if account_store.is_demo_db(current, base=base):
        return frozenset()
    try:
        others = account_store.all_evo_dbs(base=base, strict=True)
    except OSError:
        return None
    refs = set()
    names = {name.lower() for name in names}
    for other in others:
        if account_store.same_file(other, current):
            continue
        try:
            ro = sqlite3.connect(other.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
            try:
                has_matches = ro.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'matches'"
                ).fetchone()
                if has_matches is None:
                    continue
                for (text,) in ro.execute("SELECT evidence_path FROM matches WHERE evidence_path IS NOT NULL"):
                    if text.replace("/", "\\").rpartition("\\")[2].lower() in names:
                        refs.add(data_absolute(text).resolve())
                has_deleted = ro.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'deleted_matches'"
                ).fetchone()
                if has_deleted is not None:
                    for (text,) in ro.execute("SELECT evidence_path FROM deleted_matches WHERE evidence_path IS NOT NULL"):
                        if text.replace("/", "\\").rpartition("\\")[2].lower() in names:
                            refs.add(data_absolute(text).resolve())
            finally:
                ro.close()
        except (sqlite3.Error, OSError):
            return None
    return frozenset(refs)


def _png_names(folders):
    """这些文件夹里 PNG 截图的文件名（删的、转 JPG 的都只有 PNG）。"""
    return {path.name for folder in folders for path in folder.rglob("*.png")}


def _deleted_evidence_paths(conn):
    """回收站（deleted_matches）里仍需保留的截图绝对路径集合，防止 3 天恢复期内被误清。"""
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'deleted_matches'"
    ).fetchone()
    if has_table is None:
        return set()
    return {data_absolute(row[0]).resolve() for row in conn.execute(
        "SELECT evidence_path FROM deleted_matches WHERE evidence_path IS NOT NULL")}


def removable(conn, folders, protect=frozenset(), other_refs=None):
    """这些文件夹里可以删的截图：除了总结页截图、"待确认"的局要用的、回收站里保留的、protect 里的（绝对路径），全部。
    other_refs：别的 Evo 账户的库还在用的截图（_other_db_refs），调用的地方查过了就传进来，不再查一遍。"""
    if other_refs is None:
        other_refs = _other_db_refs(conn, _png_names(folders))
    if other_refs is None:
        return []
    needed = {data_absolute(row[0]).resolve() for row in conn.execute(
        "SELECT evidence_path FROM matches WHERE needs_review AND evidence_path IS NOT NULL")} | _deleted_evidence_paths(conn) | set(protect) | other_refs
    return [path for folder in folders for path in sorted(folder.rglob("*.png"))
            if path.resolve() not in needed and not is_summary(path)]


def convertible(folders, protect=frozenset()):
    """这些文件夹里还没转成 JPG 的总结页截图（protect 里的不转）。"""
    return [path for folder in folders for path in sorted(folder.rglob("*.png"))
            if is_summary(path) and path.resolve() not in protect]


def to_jpg(path):
    """一张 PNG 转成同名的 JPG，删掉 PNG。返回省下的字节数；转不了、PNG 删不掉（比如正被别的程序打开）返回 None，
    PNG 原样留着，下次再试。"""
    path = Path(path)
    jpg, tmp = path.with_suffix(".jpg"), path.with_name(path.stem + ".jpg.tmp")
    try:
        before = path.stat().st_size
        with Image.open(path) as image:
            image.convert("RGB").save(tmp, "JPEG", quality=JPG_QUALITY, optimize=True)
        os.replace(tmp, jpg)
    except (OSError, ValueError, Image.DecompressionBombError):
        tmp.unlink(missing_ok=True)
        return None
    try:
        path.unlink()
    except OSError:
        jpg.unlink(missing_ok=True)
        return None
    return before - jpg.stat().st_size


def _delete(conn, folders, protect=frozenset()):
    """删掉这些文件夹里可以删的截图，总结页截图转成 JPG（protect 里的都不动）；不待确认的局，截图在这些文件夹里、
    不是总结页截图、又不在 protect 里的，数据库里的截图位置清空（战绩页就不再显示"识别截图"）；转成 JPG 的，
    截图位置改成 JPG。删不掉、转不了的（比如正被别的程序打开）留着。返回 Cleaned。"""
    folders = sorted({Path(folder).resolve() for folder in folders})
    if not folders:
        return Cleaned(0, 0, 0)
    png_paths = [path for folder in folders for path in sorted(folder.rglob("*.png"))]
    png_names_lower = {path.name.lower() for path in png_paths}
    folder_names_lower = {folder.name.lower() for folder in folders}
    other_refs = _other_db_refs(conn, png_names_lower)
    if other_refs is None:
        return Cleaned(0, 0, 0)
    guarded = set(protect) | other_refs | _deleted_evidence_paths(conn)
    needed = set(guarded)
    used = {}  # 截图（绝对路径）→ 用它的局
    clearable = {}  # 截图 → 删掉以后要把哪些局的截图位置清空（删不掉的不能清，见下面）
    for row in conn.execute("SELECT match_id, evidence_path, needs_review FROM matches "
                            "WHERE evidence_path IS NOT NULL"):
        parts = [p for p in row["evidence_path"].replace("\\", "/").lower().split("/") if p]
        # 纯内存按文件名与目标目录名预过滤 避免对无关历史战绩逐条 resolve
        if not parts or (parts[-1] not in png_names_lower and not any(p in folder_names_lower for p in parts[:-1])):
            continue
        path = data_absolute(row["evidence_path"]).resolve()
        used.setdefault(path, []).append(row["match_id"])
        if row["needs_review"]:
            needed.add(path)
        elif any(path.is_relative_to(folder) for folder in folders) \
                and path not in guarded and not is_summary(path):
            clearable.setdefault(path, []).append(row["match_id"])
    to_delete, to_convert = [], []
    for path in png_paths:
        resolved = path.resolve()
        if is_summary(path):
            if resolved not in guarded:
                to_convert.append((path, resolved))
        elif resolved not in needed:
            to_delete.append(path)
    deleted = converted = freed = 0
    for path in to_delete:
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError:
            continue  # 删不掉（正被别的程序打开）：留着文件，数据库里的位置也不清，下次再试
        deleted += 1
        freed += size
    updates = []
    # 清数据库里的截图位置——只清那些硬盘上确实已经没有的（2026-12-06）：
    # ① 上面删成功的；② 本来就不在的（玩家手动删过、上次删了一半）。删不掉的那些留着位置，
    # 否则文件还在、战绩页却打不开，成了谁也清不掉的孤儿。
    for path, match_ids in clearable.items():
        if path.exists():
            continue
        for match_id in match_ids:
            updates.append((None, match_id))
    for path, resolved in to_convert:
        saved = to_jpg(path)
        if saved is None:
            continue
        converted += 1
        freed += saved
        jpg_rel = data_relative(path.with_suffix(".jpg"))
        for match_id in used.get(resolved, []):
            updates.append((jpg_rel, match_id))
    if updates:
        conn.executemany("UPDATE matches SET evidence_path = ? WHERE match_id = ?", updates)
        conn.commit()
    return Cleaned(deleted, converted, freed)


def tidy(conn, folder, protect=frozenset()):
    """一局彻底结束时调用：folder（这次记录的截图文件夹）里，除了总结页截图（转成 JPG）和"待确认"的局要用的截图，
    全部删掉。protect：不动的截图（绝对路径）——这次记录中途关掉"保留全部截图"时，关之前存下的。
    删不掉、转不了的下一局结束时再试。返回 Cleaned。"""
    return _delete(conn, [folder], protect)


def recording_folder():
    """正在记录的截图文件夹，没在记录返回 None。
    记录子程序（evo_app.py 里名叫 evo-collect 的进程）和面板都在托盘程序里，所以面板看得到它在不在运行；
    在运行时，它的文件夹就是 captures/live/ 里最新的那个（文件夹名是开始记录的时间）。
    单独运行面板（python code/panel_app.py）时看不到，当作没在记录。"""
    if not any(p.name == "evo-collect" for p in multiprocessing.active_children()):
        return None
    folders = finished_folders()
    return folders[-1] if folders else None


def finished_folders(skip=None):
    """captures/live/ 里的截图文件夹，按开始记录的时间排；skip（正在记录的文件夹）不算。"""
    live = CAPTURES_DIR / "live"
    folders = sorted(p for p in live.iterdir() if p.is_dir()) if live.is_dir() else []
    return [p for p in folders if skip is None or p.resolve() != skip.resolve()]


def clean_up(conn):
    """设置页"删除已识别完的截图"：以前存下的截图也按 tidy() 的规则删（留总结页截图，转成 JPG；留"待确认"的局要用的），
    删空的文件夹也删掉；正在记录的文件夹不动。用源码运行时一张都不动。返回 Cleaned。"""
    if in_project():
        return Cleaned(0, 0, 0)
    folders = finished_folders(skip=recording_folder())
    result = _delete(conn, folders)
    for folder in folders:
        prune(folder)  # 删空的文件夹也删掉
    return result


def usage(conn):
    """设置页"截图""删除已识别完的截图"两行要的数：captures/live/ 里一共几个文件、多大；按 clean_up() 的规则
    （removable、convertible）能删几张、几张总结页截图要转成 JPG、大约能腾出多少字节（不真的删、不真的转；
    转 JPG 省下的按 JPG_RATIO 估算）。返回 (文件数, 字节数, Cleaned)。
    整个文件夹只走一遍（_files），不一张张问大小、不一张张 resolve：以前设置页要走三遍，
    几万张截图时要等十几秒才打开（2026-11-11 群友反映）。"""
    live = (CAPTURES_DIR / "live").resolve()
    files = _files(live)
    count, size = len(files), sum(n for _, n in files)
    if in_project():
        return count, size, Cleaned(0, 0, 0)
    finished = {os.path.normcase(p.name) for p in finished_folders(skip=recording_folder())}
    raw_other_refs = _other_db_refs(conn, {os.path.basename(path) for path, _ in files if path.lower().endswith(".png")})
    if raw_other_refs is None:
        return count, size, Cleaned(0, 0, 0)
    other_refs = {os.path.normcase(p) for p in raw_other_refs}
    deleted_refs = {os.path.normcase(p) for p in _deleted_evidence_paths(conn)}
    guarded = other_refs | deleted_refs
    needed = {os.path.normcase(data_absolute(row[0]).resolve()) for row in conn.execute(
        "SELECT evidence_path FROM matches WHERE needs_review AND evidence_path IS NOT NULL")} | guarded
    deleted = converted = deleting = converting = 0
    start = len(os.fspath(live)) + 1  # 路径里 live\ 后面那一段的开头
    for path, n in files:
        key = os.path.normcase(path)
        folder, inside, _ = key[start:].partition(os.sep)
        if not inside or folder not in finished or not key.endswith(".png"):
            continue  # 直接放在 live\ 里的、正在记录的文件夹里的、不是 PNG 的：不删也不转
        if is_summary(path):
            if key not in guarded:
                converted, converting = converted + 1, converting + n
        elif key not in needed:
            deleted, deleting = deleted + 1, deleting + n
    return count, size, Cleaned(deleted, converted, deleting + round(converting * (1 - JPG_RATIO)))


def cleanable(conn):
    """按 clean_up() 的规则，能删几张、几张总结页截图要转成 JPG、大约能腾出多少字节（usage 的后一半）。返回 Cleaned。"""
    return usage(conn)[2]


def _files(folder):
    """folder 里（含子文件夹）所有的文件：[(路径, 字节数), ...]，路径是字符串。用 os.scandir 只走一遍：
    Windows 列目录时就带着每个文件的大小，不用再一个个去问。读不了的文件夹、刚好被删掉的文件跳过。"""
    found, todo = [], [os.fspath(folder)]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            todo.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            found.append((entry.path, entry.stat(follow_symlinks=False).st_size))
                    except OSError:
                        pass
        except OSError:
            pass
    return found


def recorded(evidence_path):
    """是不是记录程序存的截图（captures/live/ 里的）。只有这种会被删；演示数据用的样本截图等不碰。"""
    if not evidence_path:
        return False
    return (CAPTURES_DIR / "live").resolve() in data_absolute(evidence_path).resolve().parents


def discard(conn, row, removing=False):
    """战绩页确认（保存）或删除一局时调用：删掉这一局的截图。row：这一局（storage.get_match 读出的）。
    总结页截图只在删除这一局（removing）时删，确认时留着（2026-10-24 用户决定）；
    保留全部截图时不删；只删记录程序存的截图（captures/live/ 里的，演示数据用的样本截图等不碰）；
    别的局也在用的不删。删了（或者文件本来就不在了）返回 True，调用的地方再把数据库里的截图位置清空。"""
    if keep_all() or row is None or not recorded(row["evidence_path"]):
        return False
    if is_summary(row["evidence_path"]) and not removing:
        return False
    shared = conn.execute("SELECT COUNT(*) FROM matches WHERE evidence_path = ? AND match_id != ?",
                          (row["evidence_path"], row["match_id"])).fetchone()[0]
    if shared:
        return False
    has_deleted = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'deleted_matches'"
    ).fetchone()
    if has_deleted is not None:
        shared_deleted = conn.execute(
            "SELECT COUNT(*) FROM deleted_matches WHERE evidence_path = ? AND match_id != ?",
            (row["evidence_path"], row["match_id"]),
        ).fetchone()[0]
        if shared_deleted:
            return False
    path = data_absolute(row["evidence_path"]).resolve()
    other_refs = _other_db_refs(conn, {path.name})
    if other_refs is None or path in other_refs:
        return False
    try:
        data_absolute(row["evidence_path"]).unlink(missing_ok=True)
    except OSError:  # 比如正被别的程序打开：这次不删，截图位置也留着
        return False
    return True


def purge_expired_deleted_matches(conn, *, now=None, days=storage.DELETED_MATCH_RETENTION_DAYS):
    """自动清理超过保留期（默认 3 天）的已删除战绩，并同步清理它们独占的记录截图。返回清理条数。"""
    expired = storage.purge_expired_deleted_matches(conn, now=now, days=days)
    for row in expired:
        discard(conn, {"match_id": -1, "evidence_path": row["evidence_path"]}, removing=True)
    return len(expired)
