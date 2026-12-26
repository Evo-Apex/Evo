"""打包成 Windows 程序：python tools/build.py  →  dist/Evo/Evo.exe

1. 生成程序图标 build/icon/evo.ico（用 assets/icon/ 里的图标，裁掉四周透明空白；没有就用 icons.py 里画的盾牌）
2. （2026-12-19 第 46 轮摘掉）原来这里准备微软的 WebView2 安装程序 —— Evo 的窗口和斗鱼登录窗口
   都换成 Qt 以后不需要了。webview2.unblock() 留着：它管去掉 DLL 上「从网上下载的」那个标记
3. 用 PyInstaller 按 evo.spec 打包（文件夹模式：一个很小的 Evo.exe + _internal 文件夹）
4. 放入许可证：Evo 自己的 AGPL-3.0 许可证；pystray 的 LGPL 许可证（以及它引用的 GPL 全文）
5. 放进录像用的精简版 ffmpeg（WITH_FFMPEG；先 python tools/build_ffmpeg.py 编好，在 dist/ffmpeg）：
   Evo\\ffmpeg\\ 里是 ffmpeg.exe、它的许可证、BUILD.txt（源码地址、怎么编的）、evo_sources.json（源码指纹）。
   打包前校验源码指纹（build_ffmpeg.stale）与二进制能力/驱动下限（build_ffmpeg.self_check），过期或缺失即停下。
   0.7.0 起正式版也带（2026-11-21 用户定的：录像直接做正式版，设置页照旧标"实验"、默认关）；不带时设置页找不到 ffmpeg 就不显示"录像"一栏
6. 放进录像用的精简版 OBS（2026-11-30 用户定的：录制策略"Evo"用内置 OBS 录，见 docs/录像.md"内置 OBS"；
   先 python tools/obs_lite.py 做好，在 dist/obs）：Evo\\obs\\ 里是精简版 OBS（约 99 MB，压缩以后约 40 MB）。
   不带 obs\\config（开发电脑上测试留下的设置、日志）：玩家电脑上 Evo 每局重写设置、OBS 写日志，这些文件进了压缩包和
   一键更新的清单，补丁包拼新版本时核对不过（国内渠道直接更新不了）。小插件的源码（或 obs_lite.py）改过了、dist/obs 没重做时停下
   （obs_lite.stale 对 dist/obs 里记的 SHA-256；2026-11-30 用户定的：发版不用每次跑 obs_lite.py，停下时才跑）
7. 打印打包结果的大小

需要先安装 PyInstaller（只在开发时用，不会装进程序里）：python -m pip install pyinstaller
"""

import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import code_path  # noqa: F401  先把 code/ 加进搜索路径，下面才能 import 程序代码（见 code_path.py）
import update_check
from storage import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent  # 项目文件夹（本文件在 tools/ 里）
ICON = ROOT / "build" / "icon" / "evo.ico"
DIST = ROOT / "dist" / "Evo"
ICON_SIZES = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256)]
# 录像用的 ffmpeg 放进哪些版本："test" 只有测试版（版本号带 b）；"all" 每个版本都放；"none" 都不放。
# 0.7.0b 只有测试版带，2026-11-21 用户定了录像直接做正式版 0.7.0，改成 "all"
WITH_FFMPEG = "all"
FFMPEG_BUILD = ROOT / "dist" / "ffmpeg"  # tools/build_ffmpeg.py 编好的
# 写进安装包许可证说明的一段。"改过两处源码"是 tools/build_ffmpeg.py 的 PATCHES，改了 PATCHES 这里跟着改
# （2026-11-29：以前写着"只在测试版里""没有改过源码"，0.7.0 起正式版也带、11-28 起改了源码，都过时了）
FFMPEG_NOTE = """
- ffmpeg\\ffmpeg.exe（录像用）：FFmpeg（https://ffmpeg.org），GNU LGPL 2.1 或更新版本，按 LGPL 的要求单独一个程序；
  是 Evo 的 tools/build_ffmpeg.py 编的精简版，改过两处源码（改了什么见 ffmpeg\\BUILD.txt，改过的地方写着 "Evo 2026-11-28"），
  源码地址和编译参数也见 ffmpeg\\BUILD.txt，它和静态链进去的库（libvpl 等）的许可证见 ffmpeg\\licenses
"""
OBS_BUILD = ROOT / "dist" / "obs"  # tools/obs_lite.py 做好的
OBS_CONTROL_MAX = 200 * 1024  # 控制接口那个位置放的必须是 Evo 自己的小插件（约 15 KB）：OBS 原来的 obs-websocket 约 1.2 MB，会监听网络
OBS_NOTE = """
- obs\\（录像用）：OBS Studio {version}（https://obsproject.com），GNU GPL 2.0 或更新版本，按 GPL 的要求单独一个程序，
  许可证全文见 obs\\data\\obs-studio\\license\\gplv2.txt，源码：https://github.com/obsproject/obs-studio（标签 {tag}）。
  是 Evo 的 tools/obs_lite.py 从官方程序精简的：只删了录像用不到的文件、没改 OBS 的程序，删了什么见 obs\\BUILD.txt。
  里面有两种小插件是 Evo 写的：core\\obs-websocket\\obs-websocket.dll（控制插件：本机命名管道，开始、停止录像）、
  其余 core 里换下来的空壳插件，源码在 Evo 仓库的 tools/obs_evo_control.c、tools/obs_stub.c（GNU AGPL-3.0）
"""

LICENSE_NOTE = """Evo 自己的代码和提示音使用 GNU AGPL-3.0 许可证，见上一层的 LICENSE.txt。
Evo 的源代码：https://github.com/Evo-Apex/Evo

Evo 使用了以下第三方库，它们各自的许可证随库一起放在 _internal 文件夹里（*.dist-info）：

- pystray（托盘图标）：GNU LGPL v3，许可证见本文件夹的 pystray-COPYING.LGPL 和 pystray-COPYING。
  按 LGPL 的要求，pystray 以 Python 源文件的形式放在 _internal/pystray 文件夹里，
  你可以把它换成自己修改过的版本；pystray 的源代码：https://github.com/moses-palmer/pystray
- 其他主要依赖：RapidOCR（Apache 2.0）、ONNX Runtime（MIT）、OpenCV（Apache 2.0）、NumPy（BSD）、
  Flask（BSD）、Pillow（MIT-CMU）、dxcam（MIT）、mss（MIT，dxcam 用不了时截屏）、PP-OCR 模型（Apache 2.0）、
  cryptography（Apache 2.0 / BSD，内含 OpenSSL，传到手机时生成临时证书）、psutil（BSD，传到手机时列网卡）
- 面板字体 Chakra Petch：SIL Open Font License 1.1，见 _internal/panel/static/fonts/OFL.txt
- 窗口启动画面上那行字的字体 Cinzel、思源宋体（Noto Serif SC，都只含用到的几个字）：SIL Open Font License 1.1，
  见 _internal/assets/splash/OFL.txt
- 面板里传奇名字前的小头像：来自 Apex Legends Wiki（https://apexlegends.wiki.gg/），不适用 AGPL-3.0，
  每个文件的许可不一样，见 _internal/panel/static/legends/LICENSE.txt
- PySide6（QtCore / QtGui / QtWidgets / QtSvg，装好 208 MB）：LGPL-3.0，见 _internal/licenses/PySide6-Essentials*。
  Evo 用 PyInstaller 的 onedir 打包（.py 源文件加一堆 DLL，不压进程序内部），DLL 可以换成自己编的，
  满足「用户能替换动态库」那一条。源码：https://code.qt.io/pyside/pyside-setup（标签 v{tag}）。
  Qt 的许可证全文见 https://www.qt.io/licensing/（KDE Free Qt / LGPL-3.0 双许可）
- 可选的 PySide6-Addons（QtWebEngine，只有平台登录那一个小窗口用；QtMultimedia 是播放器）：
  WebEngine 里是 Chromium，许可见 _internal/PySide6/QtWebEngineProcess 旁边的 NOTICE 和
  https://doc.qt.io/qtwebengine/acknowledgements.html；QtMultimedia 带 FFmpeg（LGPL 2.1，
  见 _internal/licenses/README.txt 那节 ffmpeg）
"""


def make_icon():
    from icons import base_icon  # 和托盘图标同一个来源：assets/icon/ 里的图标（裁掉四周空白），没有就用盾牌

    img, source = base_icon(256)
    print(f"图标：{source}")
    ICON.parent.mkdir(parents=True, exist_ok=True)
    img.save(ICON, sizes=ICON_SIZES)


def add_licenses():
    shutil.copy2(ROOT / "LICENSE", DIST / "LICENSE.txt")
    folder = DIST / "licenses"
    folder.mkdir(exist_ok=True)
    for f in importlib.metadata.distribution("pystray").files:
        if f.name.upper().startswith("COPYING"):
            shutil.copy2(f.locate(), folder / f"pystray-{f.name}")
    (folder / "README.txt").write_text(LICENSE_NOTE, encoding="utf-8")


def with_ffmpeg():
    return WITH_FFMPEG == "all" or (WITH_FFMPEG == "test" and update_check.is_test_version(APP_VERSION))


def add_ffmpeg():
    """放进录像用的精简版 ffmpeg（和它的许可证、BUILD.txt）。"""
    exe = FFMPEG_BUILD / "ffmpeg.exe"
    if not exe.exists():
        raise SystemExit(f"{APP_VERSION} 要带录像用的 ffmpeg，但 {FFMPEG_BUILD} 里没有：先 python tools/build_ffmpeg.py")
    import build_ffmpeg  # 和本文件都在 tools 目录里
    why = build_ffmpeg.stale(FFMPEG_BUILD)
    if why:
        raise SystemExit(f"录像用的 ffmpeg 编译脚本改过了、dist/ffmpeg 还是旧的（{why}）：先运行 python tools/build_ffmpeg.py")
    build_ffmpeg.self_check(exe)
    shutil.copytree(FFMPEG_BUILD, DIST / "ffmpeg")
    with open(DIST / "licenses" / "README.txt", "a", encoding="utf-8") as f:
        f.write(FFMPEG_NOTE)
    size = (DIST / "ffmpeg" / "ffmpeg.exe").stat().st_size
    print(f"录像用的 ffmpeg：{size / 1024 ** 2:.1f} MB（WITH_FFMPEG = {WITH_FFMPEG!r}，版本 {APP_VERSION}）")


def add_obs():
    """放进录像用的精简版 OBS（不带 config：运行时再建），许可证说明加一段 OBS 的。"""
    exe = OBS_BUILD / "bin" / "64bit" / "obs64.exe"
    control = OBS_BUILD / "core" / "obs-websocket" / "obs-websocket.dll"
    if not exe.exists():
        raise SystemExit(f"{APP_VERSION} 要带录像用的内置 OBS，但 {OBS_BUILD} 里没有：先 python tools/obs_lite.py")
    if not control.exists() or control.stat().st_size > OBS_CONTROL_MAX:
        raise SystemExit(f"{control} 不是 Evo 的控制插件（OBS 原来的 obs-websocket 会监听网络）：重新运行 python tools/obs_lite.py")
    import obs_lite  # 和本文件都在 tools/ 里
    why = obs_lite.stale(OBS_BUILD)
    if why:
        raise SystemExit(f"内置 OBS 的小插件的源码改过了、dist/obs 还是旧的（{why}）：先运行 python tools/obs_lite.py")
    shutil.copytree(OBS_BUILD, DIST / "obs", ignore=lambda folder, names: {"config"} if Path(folder) == OBS_BUILD else set())
    build_txt = (OBS_BUILD / "BUILD.txt").read_text(encoding="utf-8")
    found = re.search(r"OBS Studio (\d+\.\d+\.\d+)", build_txt)
    version = found.group(1) if found else "?"
    with open(DIST / "licenses" / "README.txt", "a", encoding="utf-8") as f:
        f.write(OBS_NOTE.format(version=version, tag=version))
    size = sum(p.stat().st_size for p in (DIST / "obs").rglob("*") if p.is_file())
    print(f"录像用的内置 OBS {version}：{size / 1024 ** 2:.0f} MB（不带 config）")


def main():
    # --devtools（第 122 轮）：打包版留 qtwebengine_devtools_resources.pak（11.1 MB）——打包版要
    # F12 调登录页时才需要。evo.spec 是 PyInstaller 的子进程、命令行参数传不进去，靠环境变量
    # （evo.spec `_trimmed()` 那条 devtools 规则认它）
    env = dict(os.environ, EVO_DEVTOOLS="1") if "--devtools" in sys.argv else None
    make_icon()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "tools/evo.spec"],
                   cwd=ROOT, check=True, env=env)
    add_licenses()
    if with_ffmpeg():
        add_ffmpeg()
        add_obs()  # 录制策略"Evo"用内置 OBS 录：带 ffmpeg（录完转 MP4、剪高光）的版本都带
    files = [p for p in DIST.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    exe = DIST / "Evo.exe"
    print(f"\n打包完成：{exe}（启动器 {exe.stat().st_size / 1024 ** 2:.1f} MB）")
    print(f"整个文件夹 {len(files)} 个文件，{size / 1024 ** 2:.0f} MB")


if __name__ == "__main__":
    main()
