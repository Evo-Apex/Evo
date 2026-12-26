"""程序文件和用户数据放在哪里。所有脚本都从这里取路径，不依赖"当前在哪个文件夹里运行"。

- 程序文件（配置 config/、面板网页 panel/）：跟着程序走
  - 用源码运行：项目文件夹
  - 打包后（Evo.exe）：程序文件夹里的 _internal
- 用户数据（数据库 data/、截图 captures/、日志 logs/、设置 settings.json），按顺序（resolve_data_dir）：
  - 设置了环境变量 EVO_DATA_DIR：用它（测试时用，免得碰到真实数据）
  - 用源码运行：项目文件夹（开发时和以前一样）
    例外：用源码运行 evo_app.py、这台电脑上装过 Evo 时，用安装版的数据文件夹（见 source_run.py，靠 EVO_DATA_DIR）
  - 打包后：
    1. Evo.exe 旁边的 data_location.txt 里写的文件夹（install.py 安装时、设置页"更改位置"时写）
    2. 程序旁边的 Evo Tracker Data 里已经有数据库：用它（2026-11-30 起排在指路文件前面：一台电脑上有几份 Evo、
       各自用程序旁边的数据时，不会被指路文件拉到别的那份上）
    3. "指路文件" %LOCALAPPDATA%\\Evo\\data_location.txt 里写的文件夹（要存在）：数据不在 C 盘默认位置时都写一份
       （搬家时写；2026-11-30 起每次打开也写，见 data_move.remember_location）。玩家照使用说明"删掉旧程序文件夹、
       解压新的"换版本、装了安装版（装到别的文件夹）时，靠它还能找到数据。写成 `D:\\Games` 这样的完整路径就认，
       网络盘（`\\\\NAS\\Evo`）也认；只拒 `\\\\?\\`、`\\\\.\\` 开头的设备路径、相对路径和带 `..` 的段，那时当没写、
       走默认位置并记一行日志（2026-12-06）
    4. %LOCALAPPDATA%\\Evo 里有数据库：0.3.4 及以前的默认位置，先接着用，Evo 会自动搬到程序旁边（见 data_move.py）
    5. 程序旁边的 Evo Tracker Data（2026-10-20 用户决定的默认位置，如程序在 D:\\Evo，数据在 D:\\Evo Tracker Data），没有就建。
       程序在临时文件夹里（在压缩包里直接双击打开）或这里写不进去（如 C:\\Program Files）：用 %LOCALAPPDATA%\\Evo
- 截图 captures/ 一般在数据文件夹里；设置了环境变量 EVO_CAPTURES_DIR 时用它
  （用源码运行 evo_app.py 时设成项目的 captures/，见 source_run.py）
数据库里记的截图路径是相对于 DATA_DIR 的，整个数据文件夹搬家后照样能找到（不在数据文件夹里的截图记完整路径）。
"""

import logging
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)  # 是不是打包后的 Evo.exe
APP_DIR = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent  # 源码：本文件在 code/ 里，上一层是项目文件夹
EXE_DIR = Path(sys.executable).resolve().parent if FROZEN else APP_DIR  # Evo.exe 所在的文件夹
DATA_NAME = "Evo Tracker Data"  # 程序旁边的默认位置、设置页里自己选的位置，都叫这个名字（2026-10-20 用户决定）
POINTER_NAME = "data_location.txt"
LOCAL_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Evo"  # 0.3.4 及以前的默认位置；现在放"指路文件"


def _log():
    """写进 Evo 的运行记录（托盘程序的 logger）。"""
    return logging.getLogger("evo").info


def norm_path(path):
    """把一个路径统一成能互相比的样子：先去掉 `\\\\?\\` / `\\\\.\\` 前缀（`\\\\?\\UNC\\` 换成 `\\\\`），
    再 `realpath`（解开 `..`、短的 8.3 名字、链接）和 `normcase`（Windows 上不分大小写）。
    2026-12-06：以前直接比 `resolve()`，`\\\\?\\C:\\…` 和 `C:\\…` 比不出来（盘符串是 `\\\\?\\C:`），
    "不许放进程序文件夹"的检查就被这么绕过了。"""
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[len("\\\\?\\UNC\\"):]
    elif text.startswith(("\\\\?\\", "\\\\.\\")):
        text = text[4:]
    #: ⚠ 第 130 轮：UNC 那一支要 **realpath 真去连那台机器**。NAS 没连上、或者共享要密码而
    #: 当前会话没凭证的时候 `realpath` 不是返回原样，是**抛** —— 这台机器实测
    #: `OSError: [WinError 1326] 用户名或密码不正确。: '\\\\nas\\share\\evo.db'`
    #: （`storage._is_network_path` → `norm_path` 那条链，`tests/test_sqlite_connections.py:263`
    #: 故意拿一个 NAS 地址进来验网络盘识别，整组就这么炸了）。
    #: `_is_network_path` 只要**分类**、不要解析 ⇒ 退化成 `abspath`（UNC 开头本来就还是 UNC，
    #: 判断照样对）；能连上的时候行为一点没变
    try:
        return os.path.normcase(os.path.realpath(text))
    except OSError:  # noqa: BLE001  WinError 53 / 67 / 1200 / 1326：共享不可达、要密码、名字太长
        return os.path.normcase(os.path.abspath(text))


def same_path(a, b):
    """两个路径是不是同一个位置（`\\\\?\\C:\\…` 和 `C:\\…` 算同一个）。"""
    return norm_path(a) == norm_path(b)


def inside(a, b):
    """a 在 b 里面（或就是 b）。用 norm_path 比，`\\\\?\\` 开头的路径照样看得出来在不在里面。"""
    a, b = norm_path(a), norm_path(b).rstrip("\\/")
    return bool(b) and (a == b or a.startswith(b + os.sep))


def local_absolute(text):
    r"""能不能当数据文件夹的绝对路径：写成 `D:\Games` 这样的完整路径就算。
    只拒 `\\?\`（扩展长度路径）、`\\.\`（设备）、相对路径和带 `..` 的段——那几种会绕过后面对"是不是在程序
    文件夹里"的比较，或者按当前目录乱走。网络盘（`\\NAS\Evo`）**算**：2026-12-06 维护者 #75 的意见——数据放
    NAS 的玩家现在就有，拒掉以后他们更新完会看到一个空的 Evo，设置页也选不回去。
    """
    text = str(text or "").strip().strip('"')
    if not text:
        return False
    # `\\?\`（扩展长度路径）和 `\\.\`（设备）显式拒：它们能绕过后面"是不是在程序文件夹里"的比较
    if text.startswith(("\\\\?\\", "\\\\.\\")):
        return False
    path = Path(text)
    if ".." in path.parts or not path.is_absolute():
        return False
    return bool(path.drive)


def local_drive_absolute(text):
    r"""只认有盘符的本机路径（`D:\Games`、`E:\Evo Tracker Data`）：网络盘（`\\NAS\Evo`）**不算**。

    2026-12-06：删旧数据（`_moved_from.json` 里的 `from`，见 data_move._marker_problem）用这一版——从 NAS 搬
    回本机时 NAS 上的旧数据留着不删，也就不该照记录里写的网络地址去连它（删除不跨网络）。搬家的**目标**照旧
    用 local_absolute，NAS 可以。
    """
    if not local_absolute(text):
        return False
    return len(Path(str(text).strip().strip('"')).drive) == 2


def read_pointer(path, log=None):
    r"""读一个 data_location.txt，返回里面写的文件夹；没有这个文件（或是空的）返回 None。
    写成 `D:\Games` 这样的完整路径就认，网络盘（`\\NAS\Evo`）也认（2026-12-06：别拦掉玩家本来就在用的位置）。
    只有 `\\?\`、`\\.\` 开头的设备路径、相对路径和带 `..` 的段当没写（那几种会按当前目录乱走，或者绕过后面对
    "是不是在程序文件夹里"的比较）：记一行日志，走默认位置。"""
    try:
        text = Path(path).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    text = text.strip().strip('"')
    if not text:
        return None
    if not local_absolute(text):
        (log or _log())(f"数据文件夹：{Path(path)} 里写的不是完整的路径（要 D:\\Games 这样，{text[:200]}），当没写，用默认位置")
        return None
    return Path(text)


def has_data(folder):
    """这个文件夹里有没有 Evo 的数据库。"""
    return (Path(folder) / "data" / "evo.db").is_file()


def _in_temp(path):
    try:
        Path(path).resolve().relative_to(Path(tempfile.gettempdir()).resolve())
        return True
    except ValueError:
        return False


def sibling_data_dir(exe_dir=EXE_DIR):
    """程序旁边的 Evo Tracker Data 该在哪（如 D:\\Evo → D:\\Evo Tracker Data），不建文件夹。
    程序在临时文件夹里（在压缩包里直接双击）、在磁盘根目录：返回 None。"""
    exe_dir = Path(exe_dir)
    if exe_dir.parent == exe_dir or _in_temp(exe_dir):
        return None
    return exe_dir.parent / DATA_NAME


def default_data_dir(exe_dir=EXE_DIR):
    """程序旁边的 Evo Tracker Data（如 D:\\Evo → D:\\Evo Tracker Data），没有就建。
    程序在临时文件夹里（在压缩包里直接双击）、在磁盘根目录、或者那里写不进去：返回 None。"""
    folder = sibling_data_dir(exe_dir)
    if folder is None:
        return None
    if folder.is_dir():
        return folder
    try:
        folder.mkdir()
        return folder
    except OSError:
        return None


def program_dir_unwritable(exe_dir=None, frozen=None):
    """程序文件夹写不进去（如把压缩包解压到 C:\\Program Files）：返回这个文件夹；能写、用源码运行返回 None。
    这时录像（内置 OBS 的设置在程序文件夹里）和一键更新（下载到程序文件夹里的 _update）都用不了，
    总览页醒目地提示换个位置（2026-12-01 用户要的；安装程序选文件夹时就不让选这种地方，见 tools/evo.iss）。

    只试一次：建一个、写一点、删掉。以前是 `with tempfile.TemporaryFile(dir=exe_dir): pass`，但在 Windows 上
    建不了文件时 tempfile 会换个名字接着试，最多试 1 万次（每次都要问一遍权限和杀毒），文件夹真的写不进去时
    要卡好几分钟——正好是这个函数要判断的那种电脑（2026-12-05 实测：去掉写入权限以后 10 分钟还没返回，
    Evo 装在 Program Files 的玩家一打开总览页就卡在那里）。写不进去时 PermissionError 第一次就抛出来。
    "删得掉"也算能写：内置 OBS 的设置和更新的 _update 都是写进去以后还要删的。但杀毒软件刚扫完新文件时会
    占用一会儿，那时删不掉是暂时的、不是没权限，所以隔 20 毫秒再试，试满 3 次还不行才算写不进去
    （不然会误报"换个位置"，让能用的玩家白折腾）。"""
    frozen = FROZEN if frozen is None else frozen
    if not frozen:
        return None
    exe_dir = Path(exe_dir or EXE_DIR)
    probe = exe_dir / f".evo-write-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    try:
        probe.write_bytes(b"x")
    except OSError:
        return exe_dir
    for _ in range(3):
        try:
            probe.unlink()
            return None
        except FileNotFoundError:
            return None
        except OSError:
            time.sleep(0.02)
    try:
        probe.unlink(missing_ok=True)  # 尽力清掉，删不掉也算了
    except OSError:
        pass
    return exe_dir


def resolve_data_dir(environ=None, frozen=FROZEN, exe_dir=EXE_DIR, local_dir=LOCAL_DIR, app_dir=APP_DIR, create=True):
    """数据文件夹在哪里，返回 (文件夹, 来源)。来源："env" 环境变量 / "project" 用源码运行 / "program" 程序旁边的
    data_location.txt / "pointer" 指路文件 / "legacy" C 盘旧的默认位置（有数据，等着搬）/ "default" 程序旁边的
    Evo Tracker Data / "local" 程序旁边用不了，只好用 C 盘。create=False：只看不建（看别的 Evo.exe 用哪份数据时，
    见 autostart.py）。其余参数都是测试时替换用的。"""
    environ = os.environ if environ is None else environ
    if environ.get("EVO_DATA_DIR"):
        return Path(environ["EVO_DATA_DIR"]).resolve(), "env"
    if not frozen:
        return Path(app_dir), "project"
    found = read_pointer(Path(exe_dir) / POINTER_NAME)
    if found is not None:
        return found, "program"
    sibling = sibling_data_dir(exe_dir)
    if sibling is not None and has_data(sibling):
        return sibling, "default"
    found = read_pointer(Path(local_dir) / POINTER_NAME)
    if found is not None and found.is_dir():
        return found, "pointer"
    if has_data(local_dir):
        return Path(local_dir), "legacy"
    folder = default_data_dir(exe_dir) if create else sibling
    return (folder, "default") if folder is not None else (Path(local_dir), "local")


DATA_DIR, DATA_SOURCE = resolve_data_dir()

CONFIG_DIR = APP_DIR / "config"
PANEL_DIR = APP_DIR / "panel"
ASSETS_DIR = APP_DIR / "assets"  # 图标等
DB_DIR = DATA_DIR / "data"
DB_PATH = DB_DIR / "evo.db"
CAPTURES_DIR = (Path(os.environ["EVO_CAPTURES_DIR"]).resolve() if os.environ.get("EVO_CAPTURES_DIR")
                else DATA_DIR / "captures")
LOG_DIR = DATA_DIR / "logs"  # 托盘程序的运行记录（没有终端窗口，出了问题看这里）


def data_relative(path):
    """截图路径存进数据库前：在数据文件夹里的，改成相对路径（如 captures\\live\\...\\01.png）。"""
    path = Path(path)
    try:
        return str(path.resolve().relative_to(DATA_DIR))
    except ValueError:
        return str(path)


def data_absolute(path):
    """从数据库读出的截图路径：相对路径按数据文件夹找。"""
    path = Path(path)
    return path if path.is_absolute() else DATA_DIR / path


def in_captures(path):
    """显示、上传识别截图前查：这个文件在不在截图文件夹里（数据库里的路径被改成别的文件，也不会被发出去）。
    两个地方都算：CAPTURES_DIR 和数据文件夹里的 captures（源码运行时 CAPTURES_DIR 是项目里的 captures/，
    用安装版打的那些局，截图在数据文件夹里）。用 norm_path 比，`\\\\?\\C:\\…` 这种也算得出来。"""
    try:
        resolved = norm_path(path)
        roots = {norm_path(CAPTURES_DIR), norm_path(DATA_DIR / "captures")}
    except OSError:
        return False
    return any(resolved.startswith(root.rstrip("\\/") + os.sep) for root in roots if root)
