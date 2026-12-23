"""一键更新下载与解压模块（无全局状态，由 updater.py 显式传参调度）。

负责多线路断点续传与测速切换、SHA-256 核对、Mirror酱 国内渠道下载、补丁包拼接与解压暂存。
不导入 updater.py，避免与状态机循环依赖。
"""

import hashlib
import http.client
import ipaddress
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import PurePosixPath

import mirrorchyan
import net_route
import update_check
import update_patch
from update_common import UpdateError, write_json

CHUNK = 256 * 1024
READ_TIMEOUT = 20  # 秒：下载时这么久收不到数据就算这条线路断了（有别的线路时换过去）
SPEED_WINDOW = 15  # 秒：每隔这么久算一次这段时间的平均速度
MIN_SPEED = 300 * 1024  # 字节/秒：比这慢、而且还有别的线路可以试，就换线路
MAX_TURNS = 2  # 每条线路最多用几次
RETRY_PAUSE = 2  # 秒：只剩同一条线路可以再试时，先等一下
FULL_SIZE_GUESS = 120 * 2**20  # 字节：Mirror酱 的增量包不知道完整的有多大，查硬盘空间时按这么大的完整安装包算
KEPT_PREFIX = "kept-"  # _update 里留着的、核对过的安装包（解压没成时留下）
# 解压时文件被占着（PermissionError）给玩家看的原因（2026-12-02 反馈版 #76：以前只说"写入文件失败（拒绝访问。）"，看不出原因）
LOCKED_TEXT = ("新版本下载好了，但解压出来的文件被别的程序占着（多半是杀毒软件在检查新文件）。等一会儿再点重试，"
               "不用重新下载；还不行就把 Evo 所在的文件夹加进杀毒软件的信任，或者去官网下载")


class _Cancelled(Exception):
    pass


class _LineFailed(UpdateError):
    """这条线路这次不行了（中途断了、文件大小不对……），换下一条；没有可换的了，str(e) 给用户看。"""


class _TooSlow(Exception):
    """这条线路太慢，换一条（只在还有别的线路可以试时）。"""

    def __init__(self, speed):
        super().__init__(speed)
        self.speed = speed  # 字节/秒


def clear_parts(update_dir):
    """下载开始前删掉以前留下的 .part（玩家下载途中退出 Evo 时，daemon 线程的 finally 不会执行）。
    删不掉的跳过：Windows 上别的下载线程还开着的文件删不掉，那个线程收尾时自己会删。"""
    if not update_dir.is_dir():
        return
    for path in update_dir.glob("*.part"):
        try:
            path.unlink()
        except OSError:
            pass


def kept_path(update_dir, info, version):
    """解压没成时留着的那份安装包放在哪：按版本号和 SHA-256 起名，不会拿错。"""
    return update_dir / f"{KEPT_PREFIX}{version}-{info['sha256'][:16]}.zip"


def reuse_kept(update_dir, info, path, version, log):
    """有留着的那份、大小和 SHA-256 都对：挪成 path（这次的下载文件）返回 True。对不上就删掉；挪不动就照常下载。"""
    kept = kept_path(update_dir, info, version)
    if not kept.is_file():
        return False
    try:
        if kept.stat().st_size == info["size"] and sha256_file(kept) == info["sha256"]:
            os.replace(kept, path)
            return True
        kept.unlink()
        log(f"留着的 {kept.name} 对不上，删掉、重新下载")
    except OSError as e:
        log(f"留着的 {kept.name} 用不了（{short_error(e)}），重新下载")
    return False


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK * 4), b""):
            digest.update(block)
    return digest.hexdigest()


def clear_staging(target):
    """解压 / 拼新版本之前：删掉上次没弄完的（0.8.0 及以前还会留下 <版本号>.tmp）。
    先删 ready.json：删不掉就停下（不然没解压完的也会被当成"已下载好"），别的删不掉的（被占着）留着，解压时盖掉。"""
    (target / "ready.json").unlink(missing_ok=True)
    for folder in (target.with_name(target.name + ".tmp"), target):
        shutil.rmtree(folder, ignore_errors=True)


def stage(update_dir, version, build):
    """拼出新版本：build(folder) 把它直接写进 _update/<版本号>/Evo/，确认有 Evo.exe 和 _internal，最后写 ready.json。
    出错删掉拼了一半的。返回 build 的结果。"""
    target = update_dir / version
    clear_staging(target)
    try:
        result = build(target)
        if not (target / "Evo" / "Evo.exe").is_file() or not (target / "Evo" / "_internal").is_dir():
            raise update_patch.Unusable("拼出来的新版本里没有 Evo.exe 或 _internal")
        write_json(target / "ready.json", {"version": version})
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return result


def extract(zip_path, target, version):
    """解压到 target（里面是 Evo/ 文件夹），确认有 Evo.exe 和 _internal，最后写 ready.json。
    直接解压到 target（不先解压到 target.tmp 再改名）：Evo 只认有 ready.json 的（staged），
    所以 target 要么完整、要么不算数；出错就删掉解压了一半的。"""
    clear_staging(target)
    try:
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():
                parts = PurePosixPath(name).parts
                if not parts or parts[0] != "Evo" or ".." in parts or "\\" in name or ":" in name:
                    raise UpdateError("安装包里的文件位置不对，已经停下")
            z.extractall(target)
        if not (target / "Evo" / "Evo.exe").is_file() or not (target / "Evo" / "_internal").is_dir():
            raise UpdateError("安装包里没有 Evo.exe，已经停下")
        write_json(target / "ready.json", {"version": version})
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def unpack(update_dir, build, part, info, version, log):
    """解压 / 拼出新版本（build()）。写文件时出错：留着下载好、核对过的包（part），玩家点"重试"只重新解压；
    被占着（多半是杀毒软件在检查刚解压的文件）时给玩家看的原因写清楚（LOCKED_TEXT）。"""
    try:
        return build()
    except OSError as e:
        log(f"解压没成：{short_error(e)}")
        kept = kept_path(update_dir, info, version)
        try:
            os.replace(part, kept)
            log(f"下载好的包留着（{kept.name}），重试时不用重新下载")
        except OSError as keep_error:
            log(f"下载好的包没能留下（{short_error(keep_error)}），重试时要重新下载")
        if isinstance(e, PermissionError):
            raise UpdateError(LOCKED_TEXT) from e
        raise


class Part:
    """正在下载的文件：下到哪里了，边写边算 SHA-256。"""

    def __init__(self, f, size, cancel, on_progress):
        self.f, self.size, self.cancel, self._on_progress = f, size, cancel, on_progress
        self.restart()

    def restart(self):
        """从头下（那条线路不支持接着下）。"""
        self.f.seek(0)
        self.f.truncate()
        self.digest, self.done = hashlib.sha256(), 0
        self._on_progress(0)

    def write(self, block):
        if self.done + len(block) > self.size:
            raise UpdateError("下载的文件比应有的大，已经停下。请稍后再试，或者去官网下载")
        self.f.write(block)
        self.digest.update(block)
        self.done += len(block)
        self._on_progress(self.done)


def host(url):
    return urllib.parse.urlparse(url).hostname or url


def size_text(size):
    return f"{size / 2**20:.0f} MB" if size >= 10 * 2**20 else f"{size / 2**20:.1f} MB"


def speed_text(per_second):
    return f"{per_second / 2**20:.1f} MB/s" if per_second >= 2**20 else f"{per_second / 1024:.0f} KB/s"


def short_error(e):
    """写进日志的出错原因（不给用户看）。"""
    return (str(e) or type(e).__name__)[:150]


def describe_error(e):
    """下载、解压出错时给用户看的原因。"""
    if isinstance(e, urllib.error.HTTPError):
        return f"服务器上没有找到安装包（HTTP {e.code}），请稍后再试，或者去官网下载"
    if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
        return "网络太慢或断了（超时），请重试"
    if isinstance(e, urllib.error.URLError):
        return "连不上下载服务器（网络不通，或者服务器暂时不可用），请稍后再试"
    if isinstance(e, (ConnectionError, http.client.HTTPException)):
        return "下载中途断了（网络不稳），请重试"
    if isinstance(e, zipfile.BadZipFile):
        return "安装包打不开（文件坏了），请重试"
    return f"写入文件失败（{e.strerror or e}），请重试"


def next_line(lines, current):
    """下一次用哪条线路：还没用过的按顺序来；都用过了，挑还能再用的里面上次最快的；没有别的了，才再用这一条。"""
    left = [line for line in lines if line["turns"] < MAX_TURNS]
    others = [line for line in left if line is not current]
    fresh = [line for line in others if line["turns"] == 0]
    if fresh:
        return fresh[0]
    if others:
        return max(others, key=lambda line: line["speed"] or 0)
    return current if any(line is current for line in left) else None


def check_response(line, response, part, log):
    """服务器回的是不是要的那一段：接着下时应该是 206、从 part.done 开始；回 200 就是整个文件（从头下）。
    文件的总大小要和 latest.json 写的一样。"""
    wrong_size = "下载服务器上的安装包大小不对，请稍后再试，或者去官网下载"
    if response.status == 206:
        m = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", response.headers.get("Content-Range", "").strip())
        if not m or int(m.group(1)) != part.done or int(m.group(2)) != part.size:
            raise _LineFailed(wrong_size)
    elif response.status == 200:
        length = response.headers.get("Content-Length", "")
        if length.isdigit() and int(length) != part.size:
            raise _LineFailed(wrong_size)
        if part.done:
            log(f"{line['host']} 不支持接着下，从头下")
            part.restart()
    else:
        raise _LineFailed(f"下载服务器的回应不对（HTTP {response.status}），请稍后再试，或者去官网下载")


def safe_mirror_redirect(url):
    """校验 Mirror酱 下载重定向目标：仅允许公网 HTTPS（或测试同主机），拒绝凭据、非标准端口与内网地址。"""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
        port = parsed.port
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host_name = (parsed.hostname or "").lower()
    if not host_name:
        return False
    if mirrorchyan.TEST_HOST is not None:
        return parsed.scheme in ("http", "https") and host_name == mirrorchyan.TEST_HOST.lower()
    if parsed.scheme != "https" or port not in (None, 443):
        return False
    bare = host_name.rstrip(".")
    if bare == "localhost" or bare.endswith(".localhost"):
        return False
    try:
        ip = ipaddress.ip_address(bare)
    except ValueError:
        return "%" not in bare
    return ip.is_global


def pull(
    line,
    part,
    can_switch,
    *,
    app_version,
    log,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    check_redirect=None,
):
    """用这条线路从 part.done 接着下到下完。每 speed_window 秒算一次速度，太慢、而且 can_switch() 时抛出 _TooSlow。"""
    headers = {"User-Agent": f"Evo/{app_version}"}
    if part.done:
        headers["Range"] = f"bytes={part.done}-"
    request = urllib.request.Request(line["url"], headers=headers)
    guard = check_redirect or update_check.safe_redirect
    with net_route.urlopen(request, timeout=READ_TIMEOUT, check_redirect=guard) as response:  # 此处有意为之 补丁与安装包不在 HK_PATHS 只走直连与 IPv4 回退
        check_response(line, response, part, log)
        window, got = time.monotonic(), 0
        while block := response.read(CHUNK):
            if part.cancel.is_set():
                raise _Cancelled
            part.write(block)
            got += len(block)
            elapsed = time.monotonic() - window
            if elapsed >= speed_window:
                line["speed"] = got / elapsed
                if line["speed"] < min_speed and part.done < part.size and can_switch():
                    raise _TooSlow(line["speed"])
                window, got = time.monotonic(), 0
    if part.done < part.size:
        raise _LineFailed("下载中途断了，请重试")


def fetch(
    urls,
    part,
    *,
    app_version,
    log,
    on_mirror,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
    check_redirect=None,
):
    """用各条线路（按顺序：国内线路 COS，最后是 dl.evotracker.cn）下载到下完，换线路时接着下。
    每条线路最多用 MAX_TURNS 次；都用完了还没下完，抛出最后一次的错误。"""
    lines = [{"url": u, "host": host(u), "main": i == 0, "turns": 0, "speed": None} for i, u in enumerate(urls)]
    line, error = None, None
    while part.done < part.size:
        following = next_line(lines, line)
        if following is None:
            raise error
        if line is not None:
            why = f"太慢（{speed_text(error.speed)}）" if isinstance(error, _TooSlow) else f"出错（{short_error(error)}）"
            where = "等一下再试，接着下" if following is line else f"换到 {following['host']} 接着下"
            log(f"{line['host']} {why}，已下 {part.done / 2**20:.0f} / {part.size / 2**20:.0f} MB，{where}")
            if following is line and part.cancel.wait(retry_pause):
                raise _Cancelled
        line = following
        line["turns"] += 1
        on_mirror(not line["main"])
        try:
            pull(
                line,
                part,
                lambda: any(other is not line and other["turns"] < MAX_TURNS for other in lines),
                app_version=app_version,
                log=log,
                speed_window=speed_window,
                min_speed=min_speed,
                check_redirect=check_redirect,
            )
        except net_route.RedirectBlocked as e:
            line["turns"] = MAX_TURNS  # 禁止重定向的线路不再重试
            error = e
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500:
                line["turns"] = MAX_TURNS  # 这条线路上没有这个文件：不用再试它
            error = e
        except (OSError, http.client.HTTPException, _LineFailed, _TooSlow) as e:
            error = e


def download_file(
    update_dir,
    info,
    path,
    what,
    cancel,
    version,
    *,
    app_version,
    log,
    on_progress,
    on_mirror,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
    check_redirect=None,
):
    """用各条线路（info 的 mirrors 和 url）把这个文件下载到 path，核对大小和 SHA-256。
    上次下载好了、只是没解压成（_update 里有留着的那份）：核对一遍直接拿来用，不再下载。"""
    if reuse_kept(update_dir, info, path, version, log):
        on_progress(info["size"])
        log(f"{what}上次已经下载好了（只是没解压成），这次直接用，不再重新下载")
        return
    started = time.monotonic()
    urls = [*info.get("mirrors", []), info["url"]]  # 先国内线路（COS），再 dl.evotracker.cn
    log(f"开始下载 {what}（{size_text(info['size'])}），线路：{'、'.join(map(host, urls))}")
    with open(path, "wb") as f:
        progress = Part(f, info["size"], cancel, on_progress)
        fetch(
            urls,
            progress,
            app_version=app_version,
            log=log,
            on_mirror=on_mirror,
            speed_window=speed_window,
            min_speed=min_speed,
            retry_pause=retry_pause,
            check_redirect=check_redirect,
        )
    if progress.done != info["size"] or progress.digest.hexdigest() != info["sha256"]:
        raise UpdateError("下载的文件不完整或被改动过（SHA-256 对不上），请重试")
    seconds = max(time.monotonic() - started, 0.001)
    log(f"{what}下载好了，用时 {seconds:.0f} 秒（平均 {speed_text(info['size'] / seconds)}）")


def patch_update(
    update_dir,
    exe_dir,
    app_version,
    version,
    patch,
    path,
    full_size,
    task,
    *,
    log,
    set_job,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
):
    """用补丁包更新：下载、核对，照补丁包里的清单拼出完整的新版本（_update/<版本号>/Evo/），写 ready.json。
    补丁包用不了（服务器上没有、本机的文件对不上……）时抛出 update_patch.Unusable，什么也不留。"""
    log(f"有从 {app_version} 升上来的补丁包，只下载变了的文件（完整的安装包是 {size_text(full_size)}）")
    try:
        download_file(
            update_dir,
            patch,
            path,
            f"{version} 的补丁包",
            task.cancel,
            version,
            app_version=app_version,
            log=log,
            on_progress=lambda done: set_job(task, done=done),
            on_mirror=lambda mirror: set_job(task, mirror=mirror),
            speed_window=speed_window,
            min_speed=min_speed,
            retry_pause=retry_pause,
        )
    except urllib.error.HTTPError as e:
        if 400 <= e.code < 500:
            raise update_patch.Unusable(f"服务器上没有（HTTP {e.code}）") from e
        raise
    set_job(task, phase="extracting")
    took, copied = unpack(
        update_dir,
        lambda: stage(update_dir, version, lambda folder: update_patch.apply(path, exe_dir, folder, app_version, version)),
        path,
        patch,
        version,
        log,
    )
    log(f"用补丁包拼好了 {version}：补丁包里的 {took} 个文件，加上现在的程序里没变的 {copied} 个，都核对过")


def mirror_package(version, key, log):
    """问 Mirror酱 要 version 的下载信息 {"url", "sha256", "size", "update_type"}；问不到抛出 UpdateError（原因给玩家看）。"""
    log("国内渠道：向 Mirror酱 要下载地址")
    try:
        answer = mirrorchyan.latest(key, timeout=update_check.TIMEOUT)
    except mirrorchyan.MirrorError as e:
        raise UpdateError(str(e)) from None
    if answer["version"] != version:
        raise UpdateError(f"Mirror酱 上暂时还没有 {version}（那边现在是 {answer['version']}），过一会儿再试")
    if answer["download"] is None:
        raise UpdateError("Mirror酱 没有给下载地址，请稍后再试")
    package = answer["download"]
    kind = "增量包" if package["update_type"] == "incremental" else "完整安装包"
    log(f"Mirror酱 给的是{kind}（{size_text(package['size'])}）")
    return package


def mirror_get(
    update_dir,
    package,
    part,
    version,
    task,
    *,
    app_version,
    log,
    set_job,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
):
    set_job(task, done=0, total=package["size"])
    kind = "增量包" if package["update_type"] == "incremental" else "安装包"
    download_file(
        update_dir,
        {**package, "mirrors": []},
        part,
        f"{version} 的{kind}（Mirror酱）",
        task.cancel,
        version,
        app_version=app_version,
        log=log,
        on_progress=lambda done: set_job(task, done=done),
        on_mirror=lambda mirror: set_job(task, mirror=mirror),
        speed_window=speed_window,
        min_speed=min_speed,
        retry_pause=retry_pause,
        check_redirect=safe_mirror_redirect,
    )


def run_global_download(
    update_dir,
    exe_dir,
    app_version,
    version,
    info,
    task,
    *,
    log,
    set_job,
    end_job,
    check_folder_fn,
    extract_fn,
    patch_for_fn,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
):
    # 文件名带上任务编号：同一个进程里编号不会重复，旧线程收尾时不会删到新任务的 .part
    clear_parts(update_dir)
    part = update_dir / f"Evo-{version}-{task.number}.zip.part"
    patch_part = update_dir / f"Evo-{version}-{task.number}-patch.zip.part"
    try:
        check_folder_fn(info["size"])
        update_dir.mkdir(exist_ok=True)
        patch = patch_for_fn(info)
        if patch:
            try:
                patch_update(
                    update_dir,
                    exe_dir,
                    app_version,
                    version,
                    patch,
                    patch_part,
                    info["size"],
                    task,
                    log=log,
                    set_job=set_job,
                    speed_window=speed_window,
                    min_speed=min_speed,
                    retry_pause=retry_pause,
                )
                end_job(task)
                return
            except update_patch.Unusable as e:
                log(f"补丁包用不了（{e}），改下完整的安装包")
                set_job(task, phase="downloading", done=0, total=info["size"], mirror=False)
        download_file(
            update_dir,
            info,
            part,
            f"{version} 的安装包",
            task.cancel,
            version,
            app_version=app_version,
            log=log,
            on_progress=lambda done: set_job(task, done=done),
            on_mirror=lambda mirror: set_job(task, mirror=mirror),
            speed_window=speed_window,
            min_speed=min_speed,
            retry_pause=retry_pause,
        )
        set_job(task, phase="extracting")
        unpack(update_dir, lambda: extract_fn(part, update_dir / version, version), part, info, version, log)
        end_job(task)
    except _Cancelled:
        log("下载取消了")
        end_job(task)
    except UpdateError as e:
        log(f"没下载好：{e}")
        end_job(task, str(e))
    except (OSError, http.client.HTTPException, zipfile.BadZipFile) as e:
        log(f"没下载好：{short_error(e)}")
        end_job(task, describe_error(e))
    finally:
        part.unlink(missing_ok=True)
        patch_part.unlink(missing_ok=True)


def run_mirror_download(
    update_dir,
    exe_dir,
    app_version,
    version,
    key,
    task,
    *,
    log,
    set_job,
    end_job,
    check_folder_fn,
    extract_fn,
    speed_window=SPEED_WINDOW,
    min_speed=MIN_SPEED,
    retry_pause=RETRY_PAUSE,
):
    """国内渠道：带上 CDK 问 Mirror酱 要下载地址，下载、按它给的 SHA-256 核对；增量包照包里的文件清单拼出新版本
    （update_patch.compose），完整包照常解压。出错写明原因停下，不自动改用国际渠道（用户决定：让玩家自己选）。
    CDK 和下载地址都不写进日志。"""
    clear_parts(update_dir)
    part = update_dir / f"Evo-{version}-{task.number}-mirrorchyan.zip.part"
    try:
        update_dir.mkdir(exist_ok=True)
        package = mirror_package(version, key, log)
        check_folder_fn(max(package["size"], FULL_SIZE_GUESS))
        try:
            mirror_get(
                update_dir,
                package,
                part,
                version,
                task,
                app_version=app_version,
                log=log,
                set_job=set_job,
                speed_window=speed_window,
                min_speed=min_speed,
                retry_pause=retry_pause,
            )
        except urllib.error.HTTPError as e:  # 下载地址有时效：过期了再问一次，从头下
            if not 400 <= e.code < 500:
                raise
            log(f"Mirror酱 的下载地址用不了（HTTP {e.code}，可能过期了），重新要一次")
            package = mirror_package(version, key, log)
            mirror_get(
                update_dir,
                package,
                part,
                version,
                task,
                app_version=app_version,
                log=log,
                set_job=set_job,
                speed_window=speed_window,
                min_speed=min_speed,
                retry_pause=retry_pause,
            )
        set_job(task, phase="extracting")
        if package["update_type"] == "incremental":
            took, copied = unpack(
                update_dir,
                lambda: stage(update_dir, version, lambda folder: update_patch.compose(part, exe_dir, folder, version)),
                part,
                package,
                version,
                log,
            )
            log(f"用 Mirror酱 的增量包拼好了 {version}：增量包里的 {took} 个文件，加上现在的程序里没变的 {copied} 个，"
                "都照文件清单核对过")
        else:
            unpack(update_dir, lambda: extract_fn(part, update_dir / version, version), part, package, version, log)
        end_job(task)
    except _Cancelled:
        log("下载取消了")
        end_job(task)
    except update_patch.Unusable as e:
        log(f"Mirror酱 的增量包用不了：{e}")
        end_job(task, f"Mirror酱 的增量包和现在装着的 Evo 对不上（{e}），没有安装。可以重试，或者这次改用国际渠道下载")
    except UpdateError as e:
        log(f"没下载好：{e}")
        end_job(task, str(e))
    except (OSError, http.client.HTTPException, zipfile.BadZipFile) as e:
        log(f"没下载好：{short_error(e)}")
        end_job(task, describe_error(e))
    finally:
        part.unlink(missing_ok=True)
