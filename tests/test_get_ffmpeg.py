"""录像用的 ffmpeg 从哪来（tools/get_ffmpeg.py：从 evo-ffmpeg 的 Release 下载、核对、解压到 dist/ffmpeg；打包、发版、源码版找它）。

用一个假的小压缩包（ffmpeg/ffmpeg.exe、licenses、BUILD.txt），不联网、不碰真的 dist/ffmpeg：
- 装上以后和压缩包一模一样（正式的）；改了一个文件、多一个文件：算本机的；没有 ffmpeg.exe：算没有
- 压缩包下过、SHA-256 对得上就不重下；下载来的对不上、下载出错：停下，删掉下了一半的
- 压缩包里有 ffmpeg/ 以外、带 .. 的文件：停下，不解压到别处
- --local 换成本机编的；发版前（check_release）：没有就装上正式的，是本机的就说原因、不替换
- 打包（build.add_ffmpeg）：没有就下载；本机的照样打包、提醒一句；许可证说明指向 evo-ffmpeg
- 源码版的 recorder.find_ffmpeg 找得到 dist/ffmpeg（打包后的 Evo.exe 不找它）
- 写死的那一版：文件名、地址和版本号对得上

运行：python tests/test_get_ffmpeg.py
"""

import contextlib
import hashlib
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import paths
import recorder

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import build  # noqa: E402
import get_ffmpeg  # noqa: E402

FILES = {"ffmpeg/ffmpeg.exe": b"fake ffmpeg", "ffmpeg/licenses/ffmpeg-LICENSE.md": b"LGPL",
         "ffmpeg/BUILD.txt": "Evo 录像用的精简版 ffmpeg".encode()}


def make_zip(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quiet(func, *args):
    """跑 func，返回 (结果, 打印的, 停下的原因)。"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            return func(*args), out.getvalue(), None
        except SystemExit as e:
            return None, out.getvalue(), str(e)


def checks():
    out = {}
    tmp = Path(tempfile.mkdtemp(prefix="evo_get_ffmpeg_"))
    good = tmp / "good.zip"
    digest = make_zip(good, FILES)
    names = ("CACHE", "OUT", "ZIP_SHA256", "URL")
    real = {n: getattr(get_ffmpeg, n) for n in names}
    real_build = build.FFMPEG_BUILD, build.DIST
    try:
        get_ffmpeg.CACHE = tmp / "cache" / "evo-ffmpeg.zip"
        get_ffmpeg.OUT = tmp / "dist" / "ffmpeg"
        get_ffmpeg.ZIP_SHA256 = digest
        get_ffmpeg.URL = "https://example.invalid/evo-ffmpeg.zip"
        get_ffmpeg.CACHE.parent.mkdir(parents=True)
        get_ffmpeg.CACHE.write_bytes(good.read_bytes())
        OUT = get_ffmpeg.OUT

        # 1) 装上：和压缩包一模一样
        def no_download(*_):
            raise AssertionError("不该下载")
        with patch.object(get_ffmpeg.urllib.request, "urlretrieve", no_download):
            _, said, stop = quiet(get_ffmpeg.install)
            kind, _ = get_ffmpeg.status()
        out["压缩包下过、SHA-256 对得上：不重下，解压到 dist/ffmpeg，和 Release 里的一模一样"] = (
            stop is None and kind == get_ffmpeg.OFFICIAL and (OUT / "ffmpeg.exe").read_bytes() == b"fake ffmpeg"
            and (OUT / "licenses" / "ffmpeg-LICENSE.md").exists() and not (OUT / "ffmpeg").exists())

        # 2) 改了一个文件、多一个文件、没有 ffmpeg.exe
        (OUT / "ffmpeg.exe").write_bytes(b"my own build")
        kind, detail = get_ffmpeg.status()
        out["改了 ffmpeg.exe：算本机的，说哪个文件不一样"] = kind == get_ffmpeg.LOCAL and "ffmpeg.exe" in detail
        quiet(get_ffmpeg.install)
        (OUT / "extra.dll").write_bytes(b"x")
        kind, detail = get_ffmpeg.status()
        out["多一个文件：也算本机的"] = kind == get_ffmpeg.LOCAL and "extra.dll" in detail
        (OUT / "ffmpeg.exe").unlink()
        out["没有 ffmpeg.exe：算没有"] = get_ffmpeg.status()[0] == get_ffmpeg.MISSING

        # 3) 发版前：没有就装上正式的；是本机的就说原因、不替换
        problem = quiet(get_ffmpeg.check_release)[0]
        out["发版前 dist/ffmpeg 没有：装上正式的，不拦"] = (
            problem is None and get_ffmpeg.status()[0] == get_ffmpeg.OFFICIAL and not (OUT / "extra.dll").exists())
        local = tmp / "my_build"
        local.mkdir()
        (local / "ffmpeg.exe").write_bytes(b"new feature")
        _, said, stop = quiet(get_ffmpeg.use_local, local)
        problem = quiet(get_ffmpeg.check_release)[0]
        out["--local 换成本机编的：发版前说原因、叫换回来，不悄悄替换"] = (
            stop is None and "发版" in said and problem and "get_ffmpeg.py" in problem
            and (OUT / "ffmpeg.exe").read_bytes() == b"new feature")
        out["--local 指向 dist/ffmpeg 自己：停下"] = quiet(get_ffmpeg.use_local, OUT)[2] is not None

        # 4) 下载：对不上、出错都停下，删掉下了一半的
        get_ffmpeg.CACHE.write_bytes(b"broken")

        def bad_download(url, part):
            Path(part).write_bytes(b"tampered")
        with patch.object(get_ffmpeg.urllib.request, "urlretrieve", bad_download):
            stop = quiet(get_ffmpeg.download)[2]
        out["下载来的 SHA-256 对不上：停下，删掉下载的"] = (
            stop is not None and "SHA-256" in stop and not get_ffmpeg.CACHE.with_suffix(".part").exists())

        def offline(url, part):
            Path(part).write_bytes(b"half")
            raise OSError("连不上")
        with patch.object(get_ffmpeg.urllib.request, "urlretrieve", offline):
            stop = quiet(get_ffmpeg.download)[2]
        out["连不上 GitHub：停下、说怎么手动下载，删掉下了一半的"] = (
            stop is not None and "下载 ffmpeg 失败" in stop and "releases" in stop
            and not get_ffmpeg.CACHE.with_suffix(".part").exists())

        def good_download(url, part):
            Path(part).write_bytes(good.read_bytes())
        with patch.object(get_ffmpeg.urllib.request, "urlretrieve", good_download):
            path, _, stop = quiet(get_ffmpeg.download)
        out["缓存坏了：重新下载，对得上就换掉"] = stop is None and path.read_bytes() == good.read_bytes()

        # 5) 压缩包里有 ffmpeg/ 以外的文件
        for bad_name in ("../evil.txt", "ffmpeg/../../evil.txt", "other/ffmpeg.exe"):
            evil = tmp / "evil.zip"
            make_zip(evil, {**FILES, bad_name: b"x"})
            stop = quiet(get_ffmpeg.zip_listing, evil)[2]
            out[f"压缩包里有 {bad_name}：停下"] = stop is not None and "不该有" in stop
        out["没解压到 dist/ffmpeg 外面"] = not (tmp / "evil.txt").exists() and not (tmp / "dist" / "evil.txt").exists()

        # 6) 打包：build.add_ffmpeg
        build.FFMPEG_BUILD, build.DIST = OUT, tmp / "pack" / "Evo"
        (build.DIST / "licenses").mkdir(parents=True)
        (build.DIST / "licenses" / "README.txt").write_text("", encoding="utf-8")
        import shutil
        shutil.rmtree(OUT)
        _, said, stop = quiet(build.add_ffmpeg)
        note = (build.DIST / "licenses" / "README.txt").read_text(encoding="utf-8")
        out["打包时 dist/ffmpeg 没有：下载装上再放进 Evo\\ffmpeg，许可证说明指向 evo-ffmpeg 和 BUILD.txt"] = (
            stop is None and (build.DIST / "ffmpeg" / "ffmpeg.exe").read_bytes() == b"fake ffmpeg"
            and "github.com/Evo-Apex/evo-ffmpeg" in note and "BUILD.txt" in note and "⚠" not in said)
        shutil.rmtree(build.DIST / "ffmpeg")
        quiet(get_ffmpeg.use_local, local)
        _, said, stop = quiet(build.add_ffmpeg)
        out["打包时是本机编的：照样打包，提醒一句只能自己试"] = (
            stop is None and "⚠" in said and "不要发出去" in said
            and (build.DIST / "ffmpeg" / "ffmpeg.exe").read_bytes() == b"new feature")
    finally:
        for n, v in real.items():
            setattr(get_ffmpeg, n, v)
        build.FFMPEG_BUILD, build.DIST = real_build
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    # 7) 源码版的 find_ffmpeg 找 dist/ffmpeg，打包后的 Evo.exe 不找
    tmp = Path(tempfile.mkdtemp(prefix="evo_find_ffmpeg_"))
    exe = tmp / "dist" / "ffmpeg" / "ffmpeg.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    real_paths = paths.APP_DIR, paths.EXE_DIR, paths.FROZEN
    try:
        paths.APP_DIR, paths.EXE_DIR, paths.FROZEN = tmp, tmp / "no_exe_dir", False
        with patch.dict(os.environ, {"EVO_FFMPEG": ""}):
            found = recorder.find_ffmpeg()
            paths.FROZEN = True
            found_frozen = recorder.find_ffmpeg()
        out["源码版：找得到项目文件夹里的 dist\\ffmpeg（排在电脑上另装的前面）"] = found == str(exe)
        out["打包后的 Evo.exe：不找 dist\\ffmpeg"] = found_frozen != str(exe)
    finally:
        paths.APP_DIR, paths.EXE_DIR, paths.FROZEN = real_paths
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    # 8) 写死的那一版
    version = get_ffmpeg.RELEASE[1:]
    out[f"写死的 {get_ffmpeg.RELEASE}：文件名、地址对得上，SHA-256 是 64 位十六进制"] = (
        get_ffmpeg.ZIP_NAME == f"evo-ffmpeg-{version}-win64.zip"
        and get_ffmpeg.URL.endswith(f"/releases/download/{get_ffmpeg.RELEASE}/{get_ffmpeg.ZIP_NAME}")
        and len(get_ffmpeg.ZIP_SHA256) == 64 and int(get_ffmpeg.ZIP_SHA256, 16) >= 0)
    return out


def main():
    print("录像用的 ffmpeg 从哪来（下载 evo-ffmpeg 的 Release、核对、打包、发版只认正式的、源码版找得到）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
