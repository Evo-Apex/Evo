"""录制测试工具（便携版）：放在装好的 Evo 目录里双击就能用，不需要 Python，浏览器里点按钮录。

    Evo\\EvoRecord.exe                 双击启动，默认 http://127.0.0.1:8765（会自动开浏览器）
    Evo\\EvoRecord.exe --port 9000     换端口

它和装好的 Evo 用同一份东西：同一个数据文件夹（所以编码格式、画面、画质都跟着 Evo 设置页走）、
同一个内置 OBS、同一个 ffmpeg。录像单独落在数据文件夹的 _record_test\\ 里，不会混进玩家的录像列表，
也不会动战绩。

打包：python tools/build_record_test.py（用的是 tools/record_test.spec）。
源码调试：python tools/record_test.py --dist dist/Evo（指向一个已经打好的 Evo 目录）。
"""

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

OBS_EXE = Path("bin") / "64bit" / "obs64.exe"
OUT_NAME = "_record_test"  # 录像放「数据文件夹 / 这个」，和玩家录像分开
DEFAULT_PORT = 8765


def base_dir(explicit=None):
    """Evo 的安装目录：打包后是 exe 自己所在的文件夹；源码调试时用 --dist 指定。"""
    if explicit:
        return Path(explicit).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent / "dist" / "Evo"


def free_port(preferred):
    """preferred 被占（上次没关干净、或者正式版占了）就往后找一个空的。"""
    import socket as _socket
    for port in [preferred, *range(preferred + 1, preferred + 20)]:
        with _socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"{preferred} 往后 20 个端口都被占了，用 --port 换一个")


def prepare(base):
    """把内置 OBS 和 ffmpeg 指给程序（不设 EVO_DATA_DIR：让它和正式版找到同一个数据文件夹，
    这样设置页里选的编码格式、画质、声音才跟得上）。必须在 import 程序代码之前调。"""
    obs = base / "obs"
    ffmpeg = base / "ffmpeg" / "ffmpeg.exe"
    if not (obs / OBS_EXE).is_file():
        raise SystemExit(f"这个文件夹里没有内置 OBS：{obs}\n（EvoRecord.exe 要放在 Evo 安装目录里，和 obs 同级）")
    if not ffmpeg.is_file():
        raise SystemExit(f"找不到 ffmpeg：{ffmpeg}")
    os.environ["EVO_OBS_DIR"] = str(obs)
    os.environ["EVO_FFMPEG"] = str(ffmpeg)
    return obs, ffmpeg


def main():
    parser = argparse.ArgumentParser(description="Evo 录制测试工具（便携版）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"网页端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--dist", help="源码调试时指向一个打好的 Evo 目录（默认 exe 自己所在目录）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    base = base_dir(args.dist)
    obs, ffmpeg = prepare(base)

    # 到这里才 import 程序代码：paths.py 已经按 exe 所在目录定好数据文件夹了
    import app_settings
    import paths
    import recorder
    from record_studio import Studio, run_gui

    data_dir = paths.DATA_DIR
    options = recorder.options_from(app_settings.load())
    # 工具可能一直开着；每次开录前重新读一次设置页，改了 json 不用重启
    studio = Studio(data_dir, obs, ffmpeg, options, out_name=OUT_NAME,
                    options_factory=lambda: recorder.options_from(app_settings.load()))

    port = free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    print(f"Evo 录制测试工具（便携版）")
    print(f"  安装目录：{base}")
    print(f"  数据目录：{data_dir}（和正式版共用，读它的设置页）")
    print(f"  录像目录：{data_dir / OUT_NAME}")
    print(f"  内置 OBS：{obs}")
    print(f"  ffmpeg：{ffmpeg}")
    print(f"  跟随设置：编码 {options.codec}、画面 {options.source}、{options.size} {options.fps} 帧 {options.quality}")
    print(f"  网页：{url}")

    if not args.no_browser:
        def open_later():
            time.sleep(1.2)  # 等 Flask 起来
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=open_later, daemon=True).start()

    return run_gui(studio, port)


if __name__ == "__main__":
    sys.exit(main() or 0)
