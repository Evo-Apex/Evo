"""开发用（源码环境）：随时开始 / 停止一次真实录制（走内置 OBS），不记战绩、不碰正式数据。

默认跟随设置页：编码格式、画面（窗口 / 整个屏幕）、分辨率、帧数、画质、声音、麦克风都读 Evo 设置页那份
settings.json。在 Evo 里把编码格式改成 H.265，这里就录 H.265；命令行传了哪一项才覆盖哪一项（没传的全跟设置页）。
每次点「开始录」都会重新读一次设置，在 Evo 里改完不用重开工具。

命令行（默认）：
    python tools/dev_record.py
    dev-record> start          开始录（自动找 Apex 进程；没在玩游戏就录整个屏幕）
    dev-record> stop           停下，转成 MP4，打印文件路径和大小
    dev-record> abort          停下并删掉这一段
    dev-record> status         还在录吗、录了多久、用的哪个编码器
    dev-record> quit           退出（还在录就先停下收好）

一次跑完（冒烟测试，适合放进脚本）：
    python tools/dev_record.py --seconds 10                      # 10 秒，全按设置页来（推荐）
    python tools/dev_record.py --seconds 10 --codec h264         # 只把编码格式临时改成 H.264
    python tools/dev_record.py --seconds 6 --codec hevc --size 1080p --fps 60

网页控制台（点按钮开始 / 停止，实时看日志）：
    python tools/dev_record.py --gui                 # 默认 http://127.0.0.1:8765

装完的 Evo 里也想用？用打包好的 record_test.py（tools/record_test.spec），放在 Evo 安装目录里双击就行，
不需要 Python，读写的是安装目录那份 obs 和 ffmpeg。

不碰的东西：正式数据文件夹、安装版 OBS 的 config（第一次会把内置 OBS 复制到项目的 .dev\\obs）。
"""

import argparse
import sys

import dev_env
from record_studio import Studio, run_gui

ROOT = dev_env.ROOT


# ---------------- 命令行 ----------------

def run_cli(studio):
    print("dev-record：start / stop / abort / status / quit（? 看帮助）")
    while True:
        try:
            cmd = input("dev-record> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            cmd = "quit"
        if cmd in ("start", "s"):
            studio.start(background=False) if studio.status == "idle" else studio.say("等一下，上一次还没完")
        elif cmd in ("stop", "e"):
            studio.stop(keep=True, background=False)
        elif cmd in ("abort", "a"):
            studio.stop(keep=False, background=False)
        elif cmd in ("status", "st"):
            info = studio.snapshot()
            print(f"  状态：{info['status']}  录了 {info['seconds']} 秒  编码器：{info['encoder']}")
            if info["path"]:
                print(f"  文件：{info['path']}")
            if info["error"]:
                print(f"  错误：{info['error']}")
        elif cmd in ("quit", "q", "exit"):
            if studio.status == "recording":
                print("还在录，先停下收好…")
                studio.stop(keep=True, background=False)
            print("走了")
            return
        elif cmd in ("?", "help", "h"):
            print(__doc__)
        else:
            print("不认识的命令：start / stop / abort / status / quit")


# ---------------- 入口 ----------------

def main():
    parser = argparse.ArgumentParser(
        description="开发用：随时开始 / 停止一次真实录制（内置 OBS）。默认跟随 Evo 设置页，"
                    "命令行只覆盖你显式传的那一项。")
    dev_env.add_args(parser)
    parser.add_argument("--codec", choices=("h264", "hevc", "av1"), help="编码格式（不传就跟 Evo 设置页里的一致）")
    parser.add_argument("--source", choices=("window", "desktop"), help="抓哪里（不传就跟设置页一致）")
    parser.add_argument("--size", choices=("native", "1080p", "720p"), help="分辨率（不传就跟设置页一致）")
    parser.add_argument("--fps", type=int, choices=(120, 60, 30), help="帧数（不传就跟设置页一致）")
    parser.add_argument("--quality", choices=("best", "high", "standard", "small"), help="画质（不传就跟设置页一致）")
    parser.add_argument("--seconds", type=float, default=0, help="录这么多秒自动停（冒烟测试用）")
    parser.add_argument("--gui", action="store_true", help="开网页控制台")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    data, obs, ffmpeg = dev_env.prepare(args.data, args.obs, args.ffmpeg, fresh=args.fresh, quiet=args.quiet)
    if not obs:
        raise SystemExit("没有内置 OBS，录不了：用 --obs 指定，或先跑 python tools/obs_lite.py")
    if not ffmpeg:
        raise SystemExit("没有 ffmpeg，录完转不成 MP4：用 --ffmpeg 指定")

    # 到这里才 import 程序代码（paths.py 已按 EVO_DATA_DIR 定好）
    from dataclasses import replace

    import app_settings
    import recorder

    # 默认跟 Evo 设置页（同一个 settings.json）一致：设置页把编码格式改成 H.265，这里就录 H.265。
    # 命令行传了哪一项才覆盖哪一项，不是整份替换——声音、麦克风这些设置照旧跟着设置页。
    base = recorder.options_from(app_settings.load())
    overrides = {"source": args.source, "size": args.size, "fps": args.fps,
                 "codec": args.codec, "quality": args.quality}
    options = replace(base, **{k: v for k, v in overrides.items() if v is not None})
    if not args.quiet:
        given = [k for k, v in overrides.items() if v is not None]
        print(f"跟 Evo 设置页一致：编码 {base.codec}、画面 {base.source}、{base.size} {base.fps} 帧 {base.quality}"
              + (f"（命令行改了：{'、'.join(given)}）" if given else ""))

    # 命令行只覆盖显式传的那一项；每次开录重新读设置页时也要把这几项覆盖回去
    def options_factory():
        return replace(recorder.options_from(app_settings.load()), **overrides)

    studio = Studio(data, obs, ffmpeg, options, options_factory=options_factory)

    if args.gui:
        return run_gui(studio, args.port)
    if args.seconds:
        studio.say(f"录 {args.seconds} 秒…")
        studio.start(background=False)
        if studio.status != "recording":
            raise SystemExit(f"没能开始录：{studio.error}")
        import time
        time.sleep(args.seconds)
        studio.stop(keep=True, background=False)
        info = studio.snapshot()
        print(f"\n结果：{info['status']}  文件：{info['path'] or '无'}")
        return 0 if info["path"] else 1
    return run_cli(studio)


if __name__ == "__main__":
    sys.exit(main() or 0)
