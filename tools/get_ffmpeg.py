"""拿录像用的精简版 ffmpeg：python tools/get_ffmpeg.py → dist/ffmpeg/（ffmpeg.exe、licenses/、BUILD.txt）。

2026-12-08 维护者定的：ffmpeg 不再在 Evo 里编（以前的 tools/build_ffmpeg.py 搬到了公开仓库 Evo-Apex/evo-ffmpeg，
GitHub Actions 编好发 Release），Evo 写死用哪一版（RELEASE）和压缩包的 SHA-256（ZIP_SHA256），从 Release 下载、
核对、解压到 dist/ffmpeg。打包（build.py）把 dist/ffmpeg 复制进安装包的 Evo\\ffmpeg\\，玩家那边不另外下载；
用源码运行 Evo 时 recorder.find_ffmpeg 也先找 dist/ffmpeg，开发者、贡献者用的和玩家的是同一个。

- python tools/get_ffmpeg.py：下载写死的那一版（下过的压缩包留在 build/ffmpeg/，不重下），装进 dist/ffmpeg
- python tools/get_ffmpeg.py --local <文件夹>：试 ffmpeg 的新功能时，用本机编的（如 E:\\Evo-Apex\\evo-ffmpeg\\dist\\ffmpeg）
  替换 dist/ffmpeg。只能用来试：release.py 发版时只认下载来、和 Release 一模一样的那份（check_release）
- python tools/get_ffmpeg.py --check：看 dist/ffmpeg 现在是哪一份
换 ffmpeg：先在 evo-ffmpeg 发新版，再改这里的 RELEASE、ZIP_NAME、ZIP_SHA256（Release 页面上写着）。
"""

import argparse
import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # 项目文件夹（本文件在 tools/ 里）
REPO = "https://github.com/Evo-Apex/evo-ffmpeg"
RELEASE = "v9.0.2-1"  # 2026-12-08 第一个正式版：编译参数和 0.8.4 带的一样（NVIDIA 驱动 531.61 起、A 卡补丁）
ZIP_NAME = "evo-ffmpeg-9.0.2-1-win64.zip"
ZIP_SHA256 = "02dade00d53f8d46bfd9c8ceba441043f5c36375f547a54519415543926ca712"
URL = f"{REPO}/releases/download/{RELEASE}/{ZIP_NAME}"
CACHE = ROOT / "build" / "ffmpeg" / ZIP_NAME  # 下载的压缩包（build/ 不进 git）
OUT = ROOT / "dist" / "ffmpeg"  # 解压到这里（dist/ 不进 git）；build.py 从这里打包
TOP = "ffmpeg/"  # 压缩包里所有文件都在 ffmpeg/ 下面

OFFICIAL, LOCAL, MISSING = "official", "local", "missing"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download():
    """压缩包（下过、SHA-256 对得上就不重下），返回路径。下载来的对不上就删掉、停下。"""
    if CACHE.exists() and sha256_file(CACHE) == ZIP_SHA256:
        return CACHE
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    part = CACHE.with_suffix(".part")
    print(f"下载 {URL}")
    try:
        urllib.request.urlretrieve(URL, part)
    except OSError as e:
        part.unlink(missing_ok=True)
        raise SystemExit(f"下载 ffmpeg 失败（{e}）：连不上 GitHub 时换个网络再试，或者从 {REPO}/releases 手动下载 "
                         f"{ZIP_NAME} 放进 {CACHE.parent}")
    if sha256_file(part) != ZIP_SHA256:
        part.unlink(missing_ok=True)
        raise SystemExit(f"下载的 {ZIP_NAME} 的 SHA-256 不对（文件可能坏了或被改过）：已删掉，重新运行再试；还不对就别用")
    part.replace(CACHE)
    return CACHE


def zip_listing(path):
    """压缩包里的文件 {ffmpeg/ 下面的相对路径: SHA-256}。有 ffmpeg/ 以外、带 ..、绝对路径的文件就停下（不解压到别处）。"""
    files = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir():
                continue
            rel = name[len(TOP):] if name.startswith(TOP) else ""
            if not rel or rel.startswith("/") or ".." in rel.split("/") or ":" in rel:
                raise SystemExit(f"{path.name} 里有不该有的文件：{info.filename}")
            files[rel] = sha256_bytes(z.read(info))
    if "ffmpeg.exe" not in files:
        raise SystemExit(f"{path.name} 里没有 ffmpeg/ffmpeg.exe")
    return files


def folder_listing(folder):
    """文件夹里的文件 {相对路径: SHA-256}。"""
    return {p.relative_to(folder).as_posix(): sha256_file(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def install():
    """下载写死的那一版，解压到 OUT（先清空）。"""
    path = download()
    zip_listing(path)  # 先看一遍里面的文件名都在 ffmpeg/ 下面
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            target = OUT / info.filename.replace("\\", "/")[len(TOP):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
    print(f"录像用的 ffmpeg：evo-ffmpeg {RELEASE}，已放进 {OUT}")


def status(folder=None):
    """(OFFICIAL / LOCAL / MISSING, 说明)：folder（默认 OUT）是不是和 Release 里的一模一样（文件一样多、每个都一样）。
    要读压缩包：没下过就下载。"""
    folder = Path(folder or OUT)
    if not (folder / "ffmpeg.exe").exists():
        return MISSING, f"{folder} 里没有 ffmpeg.exe"
    want, have = zip_listing(download()), folder_listing(folder)
    if want == have:
        return OFFICIAL, f"evo-ffmpeg {RELEASE}（和 Release 里的一模一样）"
    differ = sorted(k for k in want.keys() | have.keys() if want.get(k) != have.get(k))
    return LOCAL, f"不是 evo-ffmpeg {RELEASE}：{'、'.join(differ[:5])}{' 等' if len(differ) > 5 else ''} 不一样（本机编的？）"


def use_local(source):
    """用本机编的 ffmpeg（source 文件夹，里面要有 ffmpeg.exe）替换 OUT。"""
    source = Path(source).resolve()
    if not (source / "ffmpeg.exe").exists():
        raise SystemExit(f"{source} 里没有 ffmpeg.exe")
    if source == OUT.resolve():
        raise SystemExit(f"{source} 就是 dist/ffmpeg")
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.copytree(source, OUT)
    print(f"dist/ffmpeg 换成了 {source} 里的：只能用来试，发版（release.py）不收，"
          "试完运行 python tools/get_ffmpeg.py 换回正式的")


def check_release():
    """发版前：dist/ffmpeg 没有就装上写死的那一版；是本机编的（和 Release 不一样）就返回原因（不替换，免得冲掉在试的），
    没问题返回 None。"""
    kind, detail = status()
    if kind == MISSING:
        install()
        kind, detail = status()
    if kind != OFFICIAL:
        return f"dist/ffmpeg {detail}。发版只用 evo-ffmpeg 发布的那份：python tools/get_ffmpeg.py 换回来"
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="拿录像用的精简版 ffmpeg（从 evo-ffmpeg 的 Release 下载、核对）")
    parser.add_argument("--local", metavar="文件夹", help="用本机编的替换 dist/ffmpeg（只能用来试，发版不收）")
    parser.add_argument("--check", action="store_true", help="只看 dist/ffmpeg 现在是哪一份")
    args = parser.parse_args()
    if args.local:
        use_local(args.local)
    elif args.check:
        print(status()[1])
    elif status()[0] == OFFICIAL:
        print(f"dist/ffmpeg 已经是 evo-ffmpeg {RELEASE}，不用再装")
    else:
        install()


if __name__ == "__main__":
    main()
