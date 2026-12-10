"""开发用：准备一套隔离的运行环境（数据文件夹 + 内置 OBS + ffmpeg），不碰正式数据，也不写进 git。

为什么单独一份、而且要在 import 程序代码之前调：`code/paths.py` 一导入就按 `EVO_DATA_DIR` 定下数据文件夹
（没设时，源码运行 + 这台电脑装过 Evo 会用安装版的数据文件夹），之后再设就晚了。所以顺序必须是：

    import dev_env
    data, obs, ffmpeg = dev_env.prepare()
    import recorder, obs_engine          # 到这里才 import 程序代码

不碰的东西：正式数据文件夹（`Y:\\Evo Tracker Data` 之类）、安装版 OBS 自己的 config。
内置 OBS 第一次用时会复制一份到项目的 `.dev\\obs`，之后都复用它；想强制重来加 `--fresh`。
"""

import os
import shutil
import sys
from pathlib import Path

import code_path  # noqa: F401  把 code/ 加进 sys.path（这个模块本身不 import 程序代码）

ROOT = code_path.ROOT
DEV = ROOT / ".dev"
DEFAULT_DATA = DEV / "data"
DEFAULT_OBS = DEV / "obs"
OBS_EXE = Path("bin") / "64bit" / "obs64.exe"


def looks_like_obs(folder):
    """这个文件夹是不是能用的内置 OBS：bin\\64bit\\obs64.exe 在就行。"""
    return bool(folder) and (Path(folder) / OBS_EXE).is_file()


def find_obs(skip=()):
    """找可用的内置 OBS（只找、不复制）。依次看：项目 dist\\obs（tools/obs_lite.py 做的）、
    已经复制好的 .dev\\obs、这台电脑上装好的 Evo（几个常见位置，含各盘根下的 Evo\\obs）。"""
    for folder in (ROOT / "dist" / "obs", DEFAULT_OBS):
        if looks_like_obs(folder) and folder not in skip:
            return Path(folder)
    places = [os.environ.get("LOCALAPPDATA", "") + r"\Programs\Evo\obs",
              os.environ.get("PROGRAMFILES", "") + r"\Evo\obs",
              os.environ.get("PROGRAMFILES(X86)", "") + r"\Evo\obs"]
    for drive in "CDEFGHIJYZ":  # 安装包默认装在程序目录旁边；逐个盘看一眼，不存在的盘立刻就返回
        places.append(f"{drive}:\\Evo\\obs")
    for one in places:
        if one and looks_like_obs(one) and Path(one) not in skip:
            return Path(one)
    return None


def find_ffmpeg(preferred=None):
    """找 ffmpeg.exe：参数 → EVO_FFMPEG → 项目的 ffmpeg\\ → PATH → winget 装的那份。"""
    import glob
    candidates = [preferred, os.environ.get("EVO_FFMPEG"), str(ROOT / "ffmpeg" / "ffmpeg.exe"),
                  shutil.which("ffmpeg")]
    candidates += sorted(glob.glob(os.path.expandvars(
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe")))[-1:]
    for path in candidates:
        if path and Path(path).is_file():
            return Path(path)
    return None


def prepare(data=None, obs=None, ffmpeg=None, copy_obs=True, fresh=False, quiet=False):
    """设好 EVO_DATA_DIR / EVO_OBS_DIR / EVO_FFMPEG，返回 (数据文件夹, 内置 OBS 或 None, ffmpeg 或 None)。
    copy_obs：找到的是安装版那份时，复制一份到 .dev\\obs 再用（安装版的 config 不归我们改）。
    fresh：连 .dev\\obs 也重做。"""
    def say(text):
        if not quiet:
            print(text)

    data_dir = Path(data).resolve() if data else DEFAULT_DATA
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["EVO_DATA_DIR"] = str(data_dir)
    say(f"数据文件夹：{data_dir}（隔离，正式数据不碰）")

    if fresh and DEFAULT_OBS.exists():
        shutil.rmtree(DEFAULT_OBS, ignore_errors=True)

    obs_dir = None
    if obs:
        obs_dir = Path(obs).resolve()
        if not looks_like_obs(obs_dir):
            raise SystemExit(f"这个文件夹里没有 {OBS_EXE}：{obs_dir}")
    elif looks_like_obs(DEFAULT_OBS):
        obs_dir = DEFAULT_OBS
    else:
        found = find_obs()
        if found and copy_obs and found != DEFAULT_OBS:
            say(f"内置 OBS：从 {found} 复制一份到 {DEFAULT_OBS}（不改安装版的设置）")
            shutil.copytree(found, DEFAULT_OBS, dirs_exist_ok=True)
            obs_dir = DEFAULT_OBS
        elif found:
            obs_dir = found
    if obs_dir:
        os.environ["EVO_OBS_DIR"] = str(obs_dir)
        say(f"内置 OBS：{obs_dir}")
    else:
        say("内置 OBS：没找到（用 --obs 指定，或先跑 python tools/obs_lite.py）")

    exe = find_ffmpeg(ffmpeg)
    if exe:
        os.environ["EVO_FFMPEG"] = str(exe)
        say(f"ffmpeg：{exe}")
    else:
        say("ffmpeg：没找到（录完转 MP4 要用；用 --ffmpeg 指定）")

    return data_dir, obs_dir, exe


def add_args(parser):
    """给调用方的 argparse 挂上这几个参数（dev_run / dev_record 共用）。"""
    parser.add_argument("--data", help="数据文件夹（默认项目的 .dev\\data，隔离）")
    parser.add_argument("--obs", help="内置 OBS 的文件夹（默认自动找，复制到 .dev\\obs）")
    parser.add_argument("--ffmpeg", help="ffmpeg.exe（默认 EVO_FFMPEG / PATH / winget）")
    parser.add_argument("--fresh", action="store_true", help="重做 .dev\\obs（丢掉上次复制的）")
    parser.add_argument("--quiet", action="store_true", help="不打印准备过程")
    return parser
