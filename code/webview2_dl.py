"""免安装版 WebView2 Fixed Version 双源并发下载、校验与原子落盘（纯标准库 + Win32 ctypes，零新依赖）。

- 仅在用户明确点击“是”后才联网；支持 R2 自托管 .zip（12 路 HTTP Range 并发）与微软官方 CDN .cab 双源容灾
- 强制 SHA-256 校验、清单版本下限、主机白名单（含重定向校验）与落盘前微软 Authenticode 签名校验
- 下载前预检磁盘剩余空间，先下 .part 再同盘临时目录解压校验 msedgewebview2.exe 后原子切换
- 首选落盘到程序目录 EXE_DIR/webview2-runtime（与 ffmpeg、obs 并排，升级不丢、卸载一并清理，不占 C 盘）；
  程序目录不可写或剩余空间不足时自动降级到 DATA_DIR/webview/runtime
- 下载期间使用纯 Win32 非置顶轻量进度窗展示百分比、速度与取消按钮，不依赖 tkinter 或 .NET
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
from ctypes import wintypes
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import net_route
from paths import DATA_DIR, EXE_DIR
import storage

RUNTIME_EXE = "msedgewebview2.exe"
PORTABLE_DIR_NAME = "webview2-runtime"
MANIFEST_URL = "https://dl.evotracker.cn/webview2/manifest.json"
MANIFEST_ENV = "EVO_WEBVIEW2_MANIFEST_URL"
ALLOWED_HOSTS = frozenset({"dl.evotracker.cn", "msedge.sf.dl.delivery.mp.microsoft.com"})
USER_AGENT = f"Evo/{storage.APP_VERSION}"

CONNECT_TIMEOUT = 10
READ_TIMEOUT = 20
MANIFEST_TIMEOUT = 6
MANIFEST_MAX_BYTES = 32 * 1024
DEFAULT_WORKERS = 12
RANGE_MIN_BYTES = 4 * 1024 * 1024
CHUNK_SIZE = 128 * 1024
MIN_SPEED_BPS = 150 * 1024
SPEED_WINDOW_SECONDS = 12.0
MAX_RANGE_RETRIES = 2
MIN_FREE_BYTES = 1600 * 1024 * 1024
EXPECTED_SIGNER_ORG = "Microsoft Corporation"
PROGRESS_EX_STYLE = 0
PBS_MARQUEE = 0x08
PBM_SETMARQUEE = 0x040A
MARQUEE_INTERVAL_MS = 30
INDETERMINATE_PHASES = frozenset({"switch", "verify", "extract", "signature"})
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

# 内置官方固定版兜底清单 读不到在线 manifest.json 时直接使用
DEFAULT_RUNTIME = {
    "version": "159.0.4402.70",
    "sources": [
        {
            "kind": "zip",
            "url": "https://dl.evotracker.cn/webview2/webview2-159.0.4402.70-x64.zip",
            "sha256": "ea69f175c9314c737ba57eb0df7092b2ff47d5ca9ecd610675a18bea8d563425",
            "size": 334712224,
        },
        {
            "kind": "cab",
            "url": (
                "https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/"
                "3fb7ef11-40f5-4dbd-b8c9-59180e05f5e4/"
                "Microsoft.WebView2.FixedVersionRuntime.159.0.4402.70.x64.cab"
            ),
            "sha256": "59237e92e5e739212ee8c319d4fe6ef589be83ebf6b488dbaad7f0c9d58140eb",
            "size": 437246563,
        },
    ],
}


class DownloadCancelled(Exception):
    """用户主动取消免安装 WebView2 下载或解压。"""


class _SourceError(RuntimeError):
    """单个下载源失败，允许自动切换到下一个备用源。"""


def _is_hex_sha256(value):
    if not isinstance(value, str) or len(value) != 64:
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in value)


def _parse_version(text):
    parts = str(text or "").strip().split(".")
    if not parts or any(not (p.isascii() and p.isdigit()) for p in parts):
        return ()
    return tuple(int(p) for p in parts)


def validate_url(url, *, allowed_hosts=ALLOWED_HOSTS):
    """校验下载地址协议、端口与主机白名单；allowed_hosts 为 None 时仅允许本机回环用于单测。"""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
        port = parsed.port
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower()
    if allowed_hosts is None:
        return parsed.scheme in ("http", "https") and host in ("127.0.0.1", "localhost")
    return parsed.scheme == "https" and host in allowed_hosts and port in (None, 443)


def validate_source(item, *, allowed_hosts=ALLOWED_HOSTS):
    """规范化单个源条目；不合法时返回 None。"""
    if not isinstance(item, dict):
        return None
    kind = str(item.get("kind") or "").strip().lower()
    if kind not in ("zip", "cab"):
        return None
    url = str(item.get("url") or "").strip()
    sha256 = str(item.get("sha256") or "").strip().lower()
    if not validate_url(url, allowed_hosts=allowed_hosts) or not _is_hex_sha256(sha256):
        return None
    raw_size = item.get("size", 0)
    size = raw_size if isinstance(raw_size, int) and raw_size >= 0 else 0
    return {"kind": kind, "url": url, "sha256": sha256, "size": size}


def _open_url(req, timeout, *, allowed_hosts=ALLOWED_HOSTS, allow_hk_host=False):
    redirect_hosts = allowed_hosts
    if allow_hk_host and allowed_hosts is not None and "dl.evotracker.cn" in allowed_hosts:
        redirect_hosts = frozenset((*allowed_hosts, "dl.cnevo.cn"))
    return net_route.urlopen(
        req,
        timeout=timeout,
        check_redirect=lambda target: validate_url(target, allowed_hosts=redirect_hosts),
    )


def fetch_manifest(*, manifest_url=None, allowed_hosts=ALLOWED_HOSTS, timeout=MANIFEST_TIMEOUT):
    """拉取在线免安装 WebView2 清单；失败、格式非法或版本低于内置下限时安全退回 DEFAULT_RUNTIME。"""
    min_ver = _parse_version(DEFAULT_RUNTIME["version"])
    url = manifest_url if manifest_url is not None else os.environ.get(MANIFEST_ENV, MANIFEST_URL)
    if url and validate_url(url, allowed_hosts=allowed_hosts):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with _open_url(req, timeout, allowed_hosts=allowed_hosts, allow_hk_host=True) as resp:
                raw = resp.read(MANIFEST_MAX_BYTES + 1)
            if len(raw) <= MANIFEST_MAX_BYTES:
                data = json.loads(raw.decode("utf-8"))
                if isinstance(data, dict):
                    version = str(data.get("version") or "").strip()
                    raw_sources = data.get("sources")
                    if version and _parse_version(version) >= min_ver and isinstance(raw_sources, list):
                        valid = [s for s in (validate_source(x, allowed_hosts=allowed_hosts) for x in raw_sources) if s]
                        if valid:
                            return {"version": version, "sources": valid}
        except (OSError, http.client.HTTPException, ValueError, UnicodeDecodeError):
            pass
    fallback_sources = [s for s in (validate_source(x, allowed_hosts=allowed_hosts) for x in DEFAULT_RUNTIME["sources"]) if s]
    return {"version": DEFAULT_RUNTIME["version"], "sources": fallback_sources}


def _free_bytes(folder):
    """查询目标目录所在磁盘剩余字节数；无法读取时返回 None。"""
    probe = Path(folder)
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            return None
        probe = parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def _dir_writable(folder):
    """用临时探针文件检验目录是否可写，避免只读安装目录写一半失败。"""
    path = Path(folder)
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".evo-wv2-probe-{os.getpid()}-{threading.get_ident()}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except OSError:
        return False


def choose_install_dir(*, exe_dir=None, data_dir=None, min_free_bytes=MIN_FREE_BYTES):
    """优先落盘到程序目录 EXE_DIR/webview2-runtime，不可写或空间不足时降级到 DATA_DIR/webview/runtime。"""
    app_root = Path(EXE_DIR if exe_dir is None else exe_dir)
    data_root = Path(DATA_DIR if data_dir is None else data_dir)
    app_writable = _dir_writable(app_root)
    if app_writable:
        app_free = _free_bytes(app_root)
        if min_free_bytes <= 0 or app_free is None or app_free >= min_free_bytes:
            return app_root / PORTABLE_DIR_NAME
    if _dir_writable(data_root):
        data_free = _free_bytes(data_root)
        if min_free_bytes <= 0 or data_free is None or data_free >= min_free_bytes:
            return data_root / "webview" / "runtime"
    if app_writable:
        return app_root / PORTABLE_DIR_NAME
    return data_root / "webview" / "runtime"


def _probe_remote(url, *, allowed_hosts=ALLOWED_HOSTS, timeout=CONNECT_TIMEOUT):
    """探测远端文件总大小与是否支持字节 Range 并发分片。"""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with _open_url(req, timeout, allowed_hosts=allowed_hosts) as resp:
            length = resp.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else 0
            ranges = (resp.headers.get("Accept-Ranges") or "").lower()
            if total > 0:
                return total, "bytes" in ranges
    except (OSError, http.client.HTTPException, ValueError):
        pass
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"})
    try:
        with _open_url(req, timeout, allowed_hosts=allowed_hosts) as resp:
            if resp.status == 206:
                content_range = resp.headers.get("Content-Range") or ""
                if "/" in content_range:
                    tail = content_range.rsplit("/", 1)[-1].strip()
                    if tail.isdigit():
                        return int(tail), True
            length = resp.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else 0
            return total, False
    except (OSError, http.client.HTTPException, ValueError):
        return 0, False


def _file_sha256(path, *, cancel=None):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled()
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest().lower()


def _download_single(url, part_path, total, *, allowed_hosts, cancel, on_progress, check_speed,
                     timeout=READ_TIMEOUT, speed_window=SPEED_WINDOW_SECONDS, min_speed=MIN_SPEED_BPS):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    started = time.monotonic()
    last_emit = 0.0
    done = 0
    try:
        with _open_url(req, timeout, allowed_hosts=allowed_hosts) as resp, open(part_path, "wb") as out:
            if total <= 0:
                length = resp.headers.get("Content-Length")
                if length and length.isdigit():
                    total = int(length)
            while True:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                elapsed = max(now - started, 0.001)
                speed = done / elapsed
                if check_speed and elapsed >= speed_window and speed < min_speed:
                    raise _SourceError("当前线路下载过慢，自动切换备用线路")
                if on_progress is not None and (now - last_emit >= 0.1 or (total > 0 and done >= total)):
                    last_emit = now
                    on_progress("download", done, total, speed)
    except DownloadCancelled:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise _SourceError(f"下载失败：{exc}") from exc
    if total > 0 and done != total:
        raise _SourceError(f"文件下载不完整（已收 {done} / 预期 {total} 字节）")


def _download_ranged(url, part_path, total, *, allowed_hosts, workers, cancel, on_progress, check_speed,
                     timeout=READ_TIMEOUT, speed_window=SPEED_WINDOW_SECONDS, min_speed=MIN_SPEED_BPS):
    with open(part_path, "wb") as prealloc:
        prealloc.truncate(total)
    span = (total + workers - 1) // workers
    ranges = []
    for idx in range(workers):
        start = idx * span
        if start >= total:
            break
        end = min(total - 1, start + span - 1)
        ranges.append((start, end))

    abort = threading.Event()
    progress_lock = threading.Lock()
    state = {"done": 0, "last_emit": 0.0}
    started = time.monotonic()

    def fetch_slice(start, end):
        cur = start
        attempts = 0
        while cur <= end:
            if (cancel is not None and cancel.is_set()) or abort.is_set():
                return
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": f"bytes={cur}-{end}"})
            try:
                with _open_url(req, timeout, allowed_hosts=allowed_hosts) as resp:
                    if resp.status != 206:
                        abort.set()
                        raise _SourceError(f"服务器不支持分片下载（HTTP {resp.status}）")
                    with open(part_path, "r+b") as out:
                        out.seek(cur)
                        while cur <= end:
                            if (cancel is not None and cancel.is_set()) or abort.is_set():
                                return
                            want = min(CHUNK_SIZE, end - cur + 1)
                            chunk = resp.read(want)
                            if not chunk:
                                break
                            out.write(chunk)
                            cur += len(chunk)
                            now = time.monotonic()
                            emit_args = None
                            with progress_lock:
                                state["done"] += len(chunk)
                                done_now = state["done"]
                                elapsed = max(now - started, 0.001)
                                speed = done_now / elapsed
                                if check_speed and elapsed >= speed_window and speed < min_speed:
                                    abort.set()
                                    raise _SourceError("当前线路下载过慢，自动切换备用线路")
                                if on_progress is not None and (now - state["last_emit"] >= 0.1 or done_now >= total):
                                    state["last_emit"] = now
                                    emit_args = ("download", done_now, total, speed)
                            if emit_args is not None:
                                on_progress(*emit_args)
                if cur <= end:
                    raise _SourceError(f"分片提前断开（{cur}/{end}）")
            except _SourceError:
                if abort.is_set() or attempts >= MAX_RANGE_RETRIES:
                    abort.set()
                    raise
                attempts += 1
            except (OSError, http.client.HTTPException) as exc:
                if attempts >= MAX_RANGE_RETRIES:
                    abort.set()
                    raise _SourceError(f"分片下载失败：{exc}") from exc
                attempts += 1

    with ThreadPoolExecutor(max_workers=len(ranges), thread_name_prefix="wv2-dl") as pool:
        futures = [pool.submit(fetch_slice, s, e) for s, e in ranges]
        first_err = None
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:  # noqa: BLE001 汇总首个工作线程异常并通知其余分片尽快中止
                if first_err is None:
                    first_err = exc
                abort.set()
    if cancel is not None and cancel.is_set():
        raise DownloadCancelled()
    if first_err is not None:
        raise first_err
    if state["done"] != total:
        raise _SourceError(f"分片下载不完整（已收 {state['done']} / 预期 {total} 字节）")


def download_archive(source, part_path, *, allowed_hosts=ALLOWED_HOSTS, workers=DEFAULT_WORKERS,
                     range_min_bytes=RANGE_MIN_BYTES, cancel=None, on_progress=None,
                     check_speed=False, timeout=READ_TIMEOUT, speed_window=SPEED_WINDOW_SECONDS,
                     min_speed=MIN_SPEED_BPS):
    """下载单个源并做 SHA-256 校验；支持多路 Range 并发并自动退回单流。"""
    url = source["url"]
    if not validate_url(url, allowed_hosts=allowed_hosts):
        raise _SourceError(f"未授权的下载地址：{url}")
    total, supports_range = _probe_remote(url, allowed_hosts=allowed_hosts, timeout=min(timeout, CONNECT_TIMEOUT))
    if total <= 0 and source.get("size", 0) > 0:
        total = source["size"]
    if supports_range and workers > 1 and total >= range_min_bytes:
        try:
            _download_ranged(
                url, part_path, total,
                allowed_hosts=allowed_hosts, workers=workers, cancel=cancel, on_progress=on_progress,
                check_speed=check_speed, timeout=timeout, speed_window=speed_window, min_speed=min_speed,
            )
        except _SourceError as exc:
            if "不支持分片下载" not in str(exc):
                raise
            _download_single(
                url, part_path, total,
                allowed_hosts=allowed_hosts, cancel=cancel, on_progress=on_progress, check_speed=check_speed,
                timeout=timeout, speed_window=speed_window, min_speed=min_speed,
            )
    else:
        _download_single(
            url, part_path, total,
            allowed_hosts=allowed_hosts, cancel=cancel, on_progress=on_progress, check_speed=check_speed,
            timeout=timeout, speed_window=speed_window, min_speed=min_speed,
        )
    if on_progress is not None:
        on_progress("verify", total, total, 0.0)
    actual = _file_sha256(part_path, cancel=cancel)
    if actual != source["sha256"].lower():
        raise _SourceError(f"文件校验码不匹配（预期 {source['sha256'][:12]}，实际 {actual[:12]}）")
    return Path(part_path)


def _find_extracted_runtime(stage_dir):
    root = Path(stage_dir)
    if (root / RUNTIME_EXE).is_file():
        return root
    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / RUNTIME_EXE).is_file():
            return child
    return None


def _extract_zip(archive_path, stage_dir, *, cancel=None):
    stage_resolved = Path(stage_dir).resolve()
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled()
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise _SourceError(f"压缩包包含符号链接：{info.filename}")
            dest = (stage_resolved / info.filename).resolve()
            if not dest.is_relative_to(stage_resolved):
                raise _SourceError(f"压缩包路径越界：{info.filename}")
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK_SIZE)


def _extract_cab(archive_path, stage_dir, *, cancel=None):
    src = Path(archive_path).resolve()
    dst = Path(stage_dir).resolve()
    for text in (str(src), str(dst)):
        if text.startswith(("-", "/")):
            raise _SourceError(f"非法的 CAB 解压路径：{text}")
    dst.mkdir(parents=True, exist_ok=True)
    # 此处有意为之 用临时文件承接 expand 输出 避免多文件 CAB 写满 4KB 管道导致子进程死锁
    with tempfile.TemporaryFile(mode="w+b") as log_f:
        proc = subprocess.Popen(
            ["expand.exe", str(src), "-F:*", str(dst)],
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                raise DownloadCancelled()
            time.sleep(0.2)
        if proc.returncode != 0:
            log_f.seek(0)
            output = log_f.read(4096).decode("utf-8", errors="replace").strip()
            raise _SourceError(f"解压 CAB 失败（退出码 {proc.returncode}）：{output[:160]}")


def extract_archive(archive_path, kind, stage_dir, *, cancel=None):
    """安全解压 .zip 或 .cab 到暂存目录，并返回含 msedgewebview2.exe 的目录路径。"""
    Path(stage_dir).mkdir(parents=True, exist_ok=True)
    if kind == "zip":
        try:
            _extract_zip(archive_path, stage_dir, cancel=cancel)
        except zipfile.BadZipFile as exc:
            raise _SourceError(f"ZIP 文件已损坏：{exc}") from exc
    elif kind == "cab":
        _extract_cab(archive_path, stage_dir, cancel=cancel)
    else:
        raise _SourceError(f"不支持的压缩格式：{kind}")
    runtime_dir = _find_extracted_runtime(stage_dir)
    if runtime_dir is None:
        raise _SourceError(f"解压后的目录缺少 {RUNTIME_EXE}")
    return runtime_dir


def verify_runtime_signature(exe_path, *, expected_org=EXPECTED_SIGNER_ORG):
    """用纯 Win32 WinVerifyTrust 校验 msedgewebview2.exe 的 Authenticode 签名与微软组织身份。"""
    target = Path(exe_path)
    if not target.is_file():
        raise _SourceError(f"待校验文件不存在：{target.name}")
    if os.name != "nt":
        return

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class _WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pcwszFilePath", wintypes.LPCWSTR), ("hFile", wintypes.HANDLE), ("pgKnownSubject", ctypes.c_void_p)]

    class _WINTRUST_DATA(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD), ("pPolicyCallbackData", ctypes.c_void_p), ("pSIPClientData", ctypes.c_void_p),
            ("dwUIChoice", wintypes.DWORD), ("fdwRevocationChecks", wintypes.DWORD), ("dwUnionChoice", wintypes.DWORD),
            ("pFile", ctypes.POINTER(_WINTRUST_FILE_INFO)), ("dwStateAction", wintypes.DWORD),
            ("hWVTStateData", wintypes.HANDLE), ("pwszURLReference", wintypes.LPCWSTR),
            ("dwProvFlags", wintypes.DWORD), ("dwUIContext", wintypes.DWORD), ("pSignatureSettings", ctypes.c_void_p),
        ]

    class _CRYPT_PROVIDER_CERT(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pCert", ctypes.c_void_p)]

    wintrust = ctypes.WinDLL("wintrust", use_last_error=True)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    wintrust.WinVerifyTrust.argtypes = [wintypes.HWND, ctypes.POINTER(_GUID), ctypes.c_void_p]
    wintrust.WinVerifyTrust.restype = ctypes.c_long
    wintrust.WTHelperProvDataFromStateData.argtypes = [wintypes.HANDLE]
    wintrust.WTHelperProvDataFromStateData.restype = ctypes.c_void_p
    wintrust.WTHelperGetProvSignerFromChain.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    wintrust.WTHelperGetProvSignerFromChain.restype = ctypes.c_void_p
    wintrust.WTHelperGetProvCertFromChain.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    wintrust.WTHelperGetProvCertFromChain.restype = ctypes.POINTER(_CRYPT_PROVIDER_CERT)
    crypt32.CertGetNameStringW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD]
    crypt32.CertGetNameStringW.restype = wintypes.DWORD

    action = _GUID(0x00AAC56B, 0xCD44, 0x11D0, (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
    fi = _WINTRUST_FILE_INFO(cbStruct=ctypes.sizeof(_WINTRUST_FILE_INFO), pcwszFilePath=str(target.resolve()))
    # 此处有意为之 用 WTD_CACHE_ONLY_URL_RETRIEVAL 避免国内无吊销服务器网络时阻塞签名校验
    wd = _WINTRUST_DATA(
        cbStruct=ctypes.sizeof(_WINTRUST_DATA), dwUIChoice=2, fdwRevocationChecks=0,
        dwUnionChoice=1, pFile=ctypes.pointer(fi), dwStateAction=1, hWVTStateData=None, dwProvFlags=0x00001000,
    )
    status = wintrust.WinVerifyTrust(wintypes.HWND(-1), ctypes.byref(action), ctypes.byref(wd))
    org = ""
    try:
        if status == 0 and wd.hWVTStateData:
            prov_data = wintrust.WTHelperProvDataFromStateData(wd.hWVTStateData)
            signer = wintrust.WTHelperGetProvSignerFromChain(prov_data, 0, False, 0) if prov_data else None
            cert = wintrust.WTHelperGetProvCertFromChain(signer, 0) if signer else None
            if cert and cert.contents.pCert:
                oid = ctypes.create_string_buffer(b"2.5.4.10")
                buf = ctypes.create_unicode_buffer(256)
                if crypt32.CertGetNameStringW(cert.contents.pCert, 3, 0, oid, buf, 256) > 1:
                    org = buf.value
    finally:
        if wd.hWVTStateData:
            wd.dwStateAction = 2
            wintrust.WinVerifyTrust(wintypes.HWND(-1), ctypes.byref(action), ctypes.byref(wd))
    if status != 0:
        raise _SourceError(f"组件数字签名无效（0x{status & 0xFFFFFFFF:08X}）")
    if expected_org and org != expected_org:
        raise _SourceError(f"组件签名组织不是微软（{org or '未知'}）")


def _install_atomically(extracted_dir, target_dir):
    target = Path(target_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    old_backup = None
    if target.exists():
        old_backup = target.parent / f".{target.name}-old-{os.getpid()}-{int(time.time())}"
        os.replace(target, old_backup)
    try:
        os.replace(extracted_dir, target)
    except OSError:
        if old_backup is not None and old_backup.exists() and not target.exists():
            try:
                os.replace(old_backup, target)
            except OSError:
                pass
        raise
    if old_backup is not None:
        shutil.rmtree(old_backup, ignore_errors=True)
    return target.resolve()


def _progress_bar_state(phase, done, total):
    if phase in INDETERMINATE_PHASES or (phase == "download" and total <= 0):
        return True, 0
    pos = min(1000, max(0, int(done * 1000 / total))) if total > 0 else 0
    return False, pos


def _format_progress_text(phase, done, total, speed):
    if phase == "switch":
        return "当前线路不可用或较慢，正在切换备用下载源…"
    if phase == "verify":
        return "正在校验组件完整性…"
    if phase == "extract":
        return "正在解压免安装 WebView2 组件，请稍候…"
    if phase == "signature":
        return "正在校验组件数字签名，请稍候…"
    if phase == "cancel":
        return "正在取消下载…"
    done_mb = done / (1024 * 1024)
    if total > 0:
        total_mb = total / (1024 * 1024)
        pct = min(100, int(done * 100 / total))
        speed_part = f" · {speed / (1024 * 1024):.1f} MB/s" if speed > 0 else ""
        return f"正在下载 WebView2 组件：{pct}%（{done_mb:.1f} / {total_mb:.1f} MB{speed_part}）"
    speed_part = f" · {speed / (1024 * 1024):.1f} MB/s" if speed > 0 else ""
    return f"正在下载 WebView2 组件：已下载 {done_mb:.1f} MB{speed_part}"


def _run_with_progress_dialog(worker_fn):
    """纯 Win32 原生轻量进度窗，主线程跑消息循环，后台线程下载并仅经 PostMessageW 刷新 UI。"""
    if os.name != "nt":
        cancel = threading.Event()
        return worker_fn(lambda *_a: None, cancel)

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

    lresult = ctypes.c_ssize_t
    wndproc_t = ctypes.WINFUNCTYPE(lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class _INITCOMMONCONTROLSEX(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("dwICC", wintypes.DWORD)]

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", wndproc_t),
            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
        ]

    comctl32.InitCommonControlsEx.argtypes = [ctypes.POINTER(_INITCOMMONCONTROLSEX)]
    comctl32.InitCommonControlsEx.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = lresult
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = lresult
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.SetWindowTextW.restype = wintypes.BOOL
    user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    user32.EnableWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadCursorW.restype = wintypes.HANDLE
    gdi32.GetStockObject.argtypes = [ctypes.c_int]
    gdi32.GetStockObject.restype = wintypes.HGDIOBJ

    icc = _INITCOMMONCONTROLSEX(ctypes.sizeof(_INITCOMMONCONTROLSEX), 0x00000020)
    comctl32.InitCommonControlsEx(ctypes.byref(icc))

    wm_app_update = 0x8001
    wm_app_done = 0x8002
    wm_command = 0x0111
    wm_close = 0x0010
    wm_destroy = 0x0002
    wm_setfont = 0x0030
    pbm_setrange32 = 0x0406
    pbm_setpos = 0x0402
    id_cancel = 2

    cancel = threading.Event()
    ui_lock = threading.Lock()
    ui_state = {"text": "正在连接下载源…", "pos": 0, "marquee": False, "result": None}
    controls = {"hwnd": None, "label": None, "bar": None, "btn": None, "marquee": False}

    def set_marquee(active):
        if not controls["bar"] or controls["marquee"] == active:
            return
        user32.SendMessageW(
            controls["bar"],
            PBM_SETMARQUEE,
            1 if active else 0,
            MARQUEE_INTERVAL_MS if active else 0,
        )
        controls["marquee"] = active

    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == wm_app_update:
            if cancel.is_set():
                return 0
            with ui_lock:
                text, pos, marquee = ui_state["text"], ui_state["pos"], ui_state["marquee"]
            if controls["label"]:
                user32.SetWindowTextW(controls["label"], text)
            if controls["bar"]:
                if marquee:
                    set_marquee(True)
                else:
                    set_marquee(False)
                    user32.SendMessageW(controls["bar"], pbm_setpos, pos, 0)
            return 0
        if msg == wm_app_done:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == wm_command and (wparam & 0xFFFF) == id_cancel:
            cancel.set()
            set_marquee(False)
            if controls["btn"]:
                user32.EnableWindow(controls["btn"], False)
            if controls["label"]:
                user32.SetWindowTextW(controls["label"], _format_progress_text("cancel", 0, 0, 0.0))
            return 0
        if msg == wm_close:
            cancel.set()
            set_marquee(False)
            if controls["btn"]:
                user32.EnableWindow(controls["btn"], False)
            if controls["label"]:
                user32.SetWindowTextW(controls["label"], _format_progress_text("cancel", 0, 0, 0.0))
            return 0
        if msg == wm_destroy:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc_ref = wndproc_t(wnd_proc)
    hinst = kernel32.GetModuleHandleW(None)
    class_name = f"EvoWv2Progress_{os.getpid()}_{threading.get_ident()}"
    wc = _WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
    wc.lpfnWndProc = proc_ref
    wc.hInstance = hinst
    wc.hCursor = user32.LoadCursorW(None, ctypes.cast(32512, wintypes.LPCWSTR))
    wc.hbrBackground = wintypes.HBRUSH(16)
    wc.lpszClassName = class_name
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        return worker_fn(lambda *_a: None, cancel)

    try:
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
        win_w, win_h = 460, 156
        pos_x = work.left + max(0, (work.right - work.left - win_w) // 2)
        pos_y = work.top + max(0, (work.bottom - work.top - win_h) // 2)
        style = 0x00C00000 | 0x00080000
        # 此处有意为之 进度窗不设 WS_EX_TOPMOST 遵循不在游戏上放置顶窗口红线
        hwnd = user32.CreateWindowExW(
            PROGRESS_EX_STYLE, class_name, "Evo", style, pos_x, pos_y, win_w, win_h, None, None, hinst, None,
        )
        if not hwnd:
            return worker_fn(lambda *_a: None, cancel)
        controls["hwnd"] = hwnd
        font = gdi32.GetStockObject(17)
        ws_child_vis = 0x40000000 | 0x10000000
        controls["label"] = user32.CreateWindowExW(
            0, "STATIC", ui_state["text"], ws_child_vis, 20, 18, 412, 26, hwnd, None, hinst, None,
        )
        controls["bar"] = user32.CreateWindowExW(
            0, "msctls_progress32", "", ws_child_vis | PBS_MARQUEE, 20, 52, 412, 22, hwnd, None, hinst, None,
        )
        controls["btn"] = user32.CreateWindowExW(
            0, "BUTTON", "取消", ws_child_vis, 344, 86, 88, 28, hwnd, wintypes.HMENU(id_cancel), hinst, None,
        )
        for ctrl in (controls["label"], controls["btn"]):
            if ctrl:
                user32.SendMessageW(ctrl, wm_setfont, font, 1)
        if controls["bar"]:
            user32.SendMessageW(controls["bar"], pbm_setrange32, 0, 1000)
        user32.ShowWindow(hwnd, 5)
        user32.UpdateWindow(hwnd)

        def on_progress(phase, done, total, speed):
            if cancel.is_set():
                return
            marquee, pos = _progress_bar_state(phase, done, total)
            with ui_lock:
                ui_state["text"] = _format_progress_text(phase, done, total, speed)
                ui_state["pos"] = pos
                ui_state["marquee"] = marquee
            user32.PostMessageW(hwnd, wm_app_update, 0, 0)

        def run_worker():
            try:
                res = worker_fn(on_progress, cancel)
            except Exception as exc:  # noqa: BLE001 工作线程异常统一交回调用方处理
                res = (False, f"下载免安装 WebView2 异常：{exc}", None)
            with ui_lock:
                ui_state["result"] = res
            user32.PostMessageW(hwnd, wm_app_done, 0, 0)

        worker = threading.Thread(target=run_worker, name="wv2-dl-worker", daemon=True)
        worker.start()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        worker.join(timeout=5)
        with ui_lock:
            return ui_state["result"] or (False, "用户取消了组件下载", None)
    finally:
        if controls["hwnd"] and user32.IsWindow(controls["hwnd"]):
            user32.DestroyWindow(controls["hwnd"])
        user32.UnregisterClassW(class_name, hinst)


def _entry_pid(name):
    """从 .webview2-<pid>-... 或 .webview2-stage-<pid>-... 提取归属进程 PID。"""
    rest = name[len(".webview2-"):]
    if rest.startswith("stage-"):
        rest = rest[len("stage-"):]
    head = rest.split("-", 1)[0]
    return int(head) if head.isdigit() else None


def _pid_alive(pid):
    """检测给定 PID 在 Windows 上是否仍存活；拒绝访问时保守视为存活防误删。"""
    if pid is None or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() == 5
    try:
        code = wintypes.DWORD(0)
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel32.CloseHandle(handle)


def _sweep_stale_temp(parent_dir, *, max_age=3600):
    """清扫已退出进程残留的历史 .webview2-*.part 与暂存目录，跳过存活进程与较新文件。"""
    now = time.time()
    try:
        entries = list(Path(parent_dir).iterdir())
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith(".webview2-"):
            continue
        if _pid_alive(_entry_pid(entry.name)):
            continue
        try:
            if now - entry.stat().st_mtime < max_age:
                continue
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        except OSError:
            pass


def download_and_install(*, manifest=None, manifest_url=None, exe_dir=None, data_dir=None,
                         allowed_hosts=ALLOWED_HOSTS, workers=DEFAULT_WORKERS,
                         range_min_bytes=RANGE_MIN_BYTES, progress=True, cancel=None,
                         on_progress=None, log=None, timeout=READ_TIMEOUT,
                         speed_window=SPEED_WINDOW_SECONDS, min_speed=MIN_SPEED_BPS,
                         min_free_bytes=MIN_FREE_BYTES, verify_signature=True):
    """下载、校验并原子落盘免安装版 WebView2。返回 (ok, detail, runtime_dir 或 None)。"""
    logger = log if log is not None else logging.getLogger("evo").info

    def _run(progress_cb, cancel_ev):
        effective_cancel = cancel if cancel is not None else cancel_ev
        cb = on_progress if on_progress is not None else progress_cb
        if effective_cancel.is_set():
            return False, "用户取消了组件下载", None
        target = choose_install_dir(exe_dir=exe_dir, data_dir=data_dir, min_free_bytes=min_free_bytes)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"无法写入组件目录：{exc}", None
        free = _free_bytes(target.parent)
        if min_free_bytes > 0 and free is not None and free < min_free_bytes:
            need_gb = min_free_bytes / (1024 ** 3)
            free_mb = free // (1024 * 1024)
            return False, f"磁盘可用空间不足（需要约 {need_gb:.1f} GB，当前可用 {free_mb} MB），请清理空间后再试", None
        cfg = manifest if manifest is not None else fetch_manifest(manifest_url=manifest_url, allowed_hosts=allowed_hosts)
        sources = [s for s in (validate_source(x, allowed_hosts=allowed_hosts) for x in (cfg.get("sources") or [])) if s]
        if not sources:
            return False, "没有可用的免安装 WebView2 下载源", None
        _sweep_stale_temp(target.parent)
        errors = []
        for idx, source in enumerate(sources):
            has_next = idx + 1 < len(sources)
            token = f"{os.getpid()}-{threading.get_ident()}-{int(time.time())}-{idx}"
            part_path = target.parent / f".webview2-{token}.part"
            stage_dir = target.parent / f".webview2-stage-{token}"
            try:
                if effective_cancel.is_set():
                    raise DownloadCancelled()
                download_archive(
                    source, part_path,
                    allowed_hosts=allowed_hosts, workers=workers, range_min_bytes=range_min_bytes,
                    cancel=effective_cancel, on_progress=cb, check_speed=has_next,
                    timeout=timeout, speed_window=speed_window, min_speed=min_speed,
                )
                if cb is not None:
                    cb("extract", 1, 1, 0.0)
                extracted = extract_archive(part_path, source["kind"], stage_dir, cancel=effective_cancel)
                if verify_signature:
                    if cb is not None:
                        cb("signature", 1, 1, 0.0)
                    verify_runtime_signature(extracted / RUNTIME_EXE)
                installed = _install_atomically(extracted, target)
                ver = cfg.get("version") or "fixed"
                detail = f"免安装版 WebView2 已就绪（版本 {ver}，路径 {installed}）"
                logger(detail)
                return True, detail, installed
            except DownloadCancelled:
                return False, "用户取消了组件下载", None
            except _SourceError as exc:
                errors.append(f"{source['kind']}({urllib.parse.urlparse(source['url']).hostname})：{exc}")
                if has_next and cb is not None and not effective_cancel.is_set():
                    cb("switch", 0, 0, 0.0)
            except OSError as exc:
                errors.append(f"落盘失败：{exc}")
            finally:
                try:
                    if part_path.exists():
                        part_path.unlink()
                except OSError:
                    pass
                shutil.rmtree(stage_dir, ignore_errors=True)
        return False, "免安装版 WebView2 下载失败：" + "；".join(errors), None

    if progress and cancel is None and on_progress is None:
        return _run_with_progress_dialog(_run)
    return _run(on_progress, cancel if cancel is not None else threading.Event())
