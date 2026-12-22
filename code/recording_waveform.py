"""录像播放页时间轴与快速剪辑的音频波形提取及本地缓存（纯标准库，不加载识别库，见 docs/录像.md）。

用 Evo 自带的精简版 ffmpeg（tools/build_ffmpeg.py，不带 ffprobe、不带 wav 封装）走管道流抽主播放音轨
（0:a:0，默认 8000 Hz 单声道 s16le；底层 stream_pcm 支持指定任意采样率，供后续音频识别模型直接复用），
边读 32 KB 小块边按 50ms（超长录像动态翻倍步长，封顶 72,000 桶）归约成每桶 1 字节（0..255）的绝对振幅峰值，
原始 PCM 字节当场丢弃，后端不保留任何常驻内存缓存。

本地磁盘缓存放在 DATA_DIR/cache/waveforms（按规范路径哈希命名，校验文件大小、修改时间和版本），
总容量上限 50 MB 按最近访问时间做 LRU 淘汰；删除录像时先取消该录像的活跃抽流（避免 Windows 句柄占用）
再删除对应缓存。并发控制采用单槽位抢占：同一时刻最多运行 1 个抽流子进程，切换录像自动终止旧进程，
同一录像的并发请求复用同一任务（single-flight）。无音轨、无 ffmpeg 或文件损坏时返回 ok=False，
由前端静默降级不画波形。
"""

from array import array
import atexit
import base64
import hashlib
import json
import logging
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
import time

import paths

log = logging.getLogger("evo")

SAMPLE_RATE = 8000  # 降采到 8 kHz 单声道足够还原 50ms 枪声/人声包络，且 CPU/管道吞吐很低
BUCKET_SECONDS = 0.05  # 默认 50ms 一个峰值桶（400 样本 = 800 字节）
MAX_BUCKETS = 72000  # 1 小时 @ 50ms；超长录像放宽或动态翻倍步长，峰值数组严格 <= 72 KB
CHUNK_BYTES = 32768  # 每次从 stdout 管道读取 32 KB，边读边算不缓存原始 PCM
STDERR_LIMIT = 8192  # 后台线程抽干 stderr 防止管道写满死锁，只留前 8 KB 用于判断原因
CACHE_VERSION = 2  # v1 按样本数计时，音轨晚开始或中途断音会让后面的波形提前
CACHE_MAX_BYTES = 50 * 1024 * 1024  # 50 MB 上限（单局 ~20-24 KB，可存约 2,000 局）
CACHE_SUFFIX = ".wf.json"
STALE_TMP_SECONDS = 300
DEFAULT_TIMEOUT = 15.0
CREATE_NO_WINDOW = 0x08000000

_NO_AUDIO_MARKERS = (
    "matches no streams",
    "does not contain any stream",
    "stream specifier ':a",
    "stream specifier 'a",
    "output file does not contain any stream",
)


def _win_process_info():
    """Windows 下按需导入 process_info（非 Windows 环境测试时不触发 WinDLL 加载）。"""
    if os.name != "nt":
        return None
    try:
        import process_info
        return process_info
    except Exception:
        return None


def _video_key(video):
    """录像路径的规范化键，用于哈希缓存名与单槽位对比。"""
    return paths.norm_path(video)


def cache_dir(data_dir=None):
    """波形本地缓存目录：DATA_DIR/cache/waveforms。"""
    base = Path(data_dir) if data_dir is not None else paths.DATA_DIR
    return base / "cache" / "waveforms"


def cache_path(video, data_dir=None):
    """单条录像对应的缓存文件路径（按规范路径哈希，不污染录像目录）。"""
    digest = hashlib.sha256(_video_key(video).encode("utf-8")).hexdigest()[:32]
    return cache_dir(data_dir) / f"{digest}{CACHE_SUFFIX}"


def _video_fingerprint(video):
    """读取录像文件的 (size, mtime_ns)；文件不存在或不是普通文件返回 None。"""
    try:
        st = Path(video).stat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return st.st_size, st.st_mtime_ns


def _valid_base64_peaks(text):
    """校验缓存里的 base64 峰值字符串格式合法且不超过桶上限。"""
    if not isinstance(text, str) or not text:
        return False
    if len(text) > ((MAX_BUCKETS + 2) // 3) * 4 + 4:
        return False
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except Exception:
        return False
    return 0 < len(raw) <= MAX_BUCKETS


def read_cache(video, data_dir=None):
    """读取有效缓存；命中时刷新访问时间并返回结果字典，未命中或失效返回 None。"""
    fp = _video_fingerprint(video)
    if fp is None:
        return None
    size, mtime_ns = fp
    cp = cache_path(video, data_dir)
    if not cp.is_file():
        return None
    try:
        data = json.loads(cp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _unlink_quiet(cp)
        return None
    if (
        not isinstance(data, dict)
        or data.get("v") != CACHE_VERSION
        or data.get("size") != size
        or data.get("mtime_ns") != mtime_ns
        or not isinstance(data.get("step"), (int, float))
        or data["step"] <= 0
        or not isinstance(data.get("duration"), (int, float))
        or data["duration"] < 0
        or not _valid_base64_peaks(data.get("peaks"))
    ):
        _unlink_quiet(cp)
        return None
    try:
        os.utime(cp, None)
    except OSError:
        pass
    return {
        "ok": True,
        "step": float(data["step"]),
        "duration": float(data["duration"]),
        "peaks": data["peaks"],
        "cached": True,
    }


def _unlink_quiet(path):
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def evict_cache(folder, max_bytes=CACHE_MAX_BYTES, keep=None):
    """按 mtime 从最旧开始淘汰缓存文件，使总大小不超过 max_bytes，顺带清理遗留临时文件。"""
    folder = Path(folder)
    if not folder.is_dir():
        return 0
    keep_norm = paths.norm_path(keep) if keep is not None else None
    now = time.time()
    entries = []
    total = 0
    try:
        it = list(folder.iterdir())
    except OSError:
        return 0
    for item in it:
        name = item.name
        if name.endswith(".tmp"):
            try:
                if now - item.stat().st_mtime > STALE_TMP_SECONDS:
                    item.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        if not name.endswith(CACHE_SUFFIX):
            continue
        try:
            st = item.stat()
        except OSError:
            continue
        total += st.st_size
        entries.append((st.st_mtime, st.st_size, item))
    if total <= max_bytes:
        return 0
    entries.sort(key=lambda row: row[0])
    removed = 0
    for _, sz, item in entries:
        if total <= max_bytes:
            break
        if keep_norm is not None and paths.norm_path(item) == keep_norm:
            continue
        try:
            item.unlink(missing_ok=True)
            total -= sz
            removed += 1
        except OSError:
            pass
    return removed


def write_cache(video, step, duration, peaks_b64, data_dir=None, max_bytes=CACHE_MAX_BYTES, fingerprint=None):
    """原子写入波形缓存并执行容量上限淘汰。"""
    fp = fingerprint if fingerprint is not None else _video_fingerprint(video)
    if fp is None:
        return False
    size, mtime_ns = fp
    cp = cache_path(video, data_dir)
    payload = json.dumps(
        {
            "v": CACHE_VERSION,
            "size": size,
            "mtime_ns": mtime_ns,
            "step": round(float(step), 6),
            "duration": round(float(duration), 3),
            "peaks": peaks_b64,
        },
        separators=(",", ":"),
    )
    tmp = cp.with_name(f"{cp.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        cp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, cp)
    except OSError as exc:
        _unlink_quiet(tmp)
        log.debug("录像波形：写缓存失败 %s：%s", cp, exc)
        return False
    evict_cache(cp.parent, max_bytes=max_bytes, keep=cp)
    return True


def _initial_samples_per_bucket(duration=None, sample_rate=SAMPLE_RATE):
    """根据已知时长确定每桶采样数；默认 50ms，超过 MAX_BUCKETS 时按比例放大。"""
    step = BUCKET_SECONDS
    if isinstance(duration, (int, float)) and duration > 0:
        step = max(BUCKET_SECONDS, float(duration) / MAX_BUCKETS)
    return max(1, int(round(step * sample_rate)))


def _fold_peaks_by_two(peaks):
    """将峰值数组两两取最大值合并，长度减半（用于超长或无时长元数据录像控内存）。"""
    n = len(peaks)
    out = bytearray((n + 1) // 2)
    j = 0
    for i in range(0, n - 1, 2):
        a = peaks[i]
        b = peaks[i + 1]
        out[j] = a if a >= b else b
        j += 1
    if n & 1:
        out[j] = peaks[-1]
    return out


class PeakAccumulator:
    """流式 s16le 单声道 PCM 峰值归约器：严格有界内存（<= MAX_BUCKETS 字节），动态折叠无时间漂移。"""

    def __init__(self, duration=None, sample_rate=SAMPLE_RATE, max_buckets=MAX_BUCKETS):
        self.sample_rate = int(sample_rate)
        # 强制偶数上限，确保满桶折叠时两两配对无奇数尾巴，折叠前后时间轴严格对齐
        self.max_buckets = max(2, int(max_buckets) & ~1)
        self.samples_per_bucket = _initial_samples_per_bucket(duration, self.sample_rate)
        self.peaks = bytearray()
        self.total_samples = 0
        self._leftover = b""
        self._cur_peak = 0
        self._cur_count = 0

    def _quantize(self, peak):
        # s16le 绝对峰值范围为 [0, 32768]，映射到 [0, 255]；静音 0 严格保留为 0
        if peak <= 0:
            return 0
        return min(255, (peak * 255 + 16384) >> 15)

    def _fold_if_full(self):
        # 仅在当前桶边界（_cur_count == 0）且仍有新样本进入时触发 2× 折叠，保证每桶样本数完全一致
        if self._cur_count == 0 and len(self.peaks) >= self.max_buckets:
            self.peaks = _fold_peaks_by_two(self.peaks)
            self.samples_per_bucket *= 2

    def feed(self, chunk):
        """喂入一段原始 s16le 字节流并实时归约，原始字节用完即丢。"""
        if not chunk:
            return
        data = self._leftover + chunk if self._leftover else chunk
        usable = len(data) & ~1
        self._leftover = data[usable:]
        if usable == 0:
            return
        samples = array("h")
        samples.frombytes(data[:usable])
        if sys.byteorder != "little":
            samples.byteswap()
        total = len(samples)
        self.total_samples += total
        i = 0
        while i < total:
            self._fold_if_full()
            need = self.samples_per_bucket - self._cur_count
            end = i + need
            if end > total:
                end = total
            seg = samples[i:end]
            lo = min(seg)
            hi = max(seg)
            p = hi if hi >= -lo else -lo
            if p > self._cur_peak:
                self._cur_peak = p
            self._cur_count += end - i
            i = end
            if self._cur_count >= self.samples_per_bucket:
                self.peaks.append(self._quantize(self._cur_peak))
                self._cur_peak = 0
                self._cur_count = 0

    def finish(self):
        """冲刷末尾不足一整桶的采样，返回 (step_seconds, audio_duration_seconds, peaks_bytearray)。"""
        if self._cur_count > 0:
            self.peaks.append(self._quantize(self._cur_peak))
            self._cur_peak = 0
            self._cur_count = 0
        self._leftover = b""
        step = self.samples_per_bucket / self.sample_rate
        duration = self.total_samples / self.sample_rate
        return step, duration, self.peaks


def build_ffmpeg_command(ffmpeg, video, sample_rate=SAMPLE_RATE):
    """构造抽取主播放音轨低采样 PCM 到标准输出的 ffmpeg 命令（兼容精简版 evo-ffmpeg）。"""
    return [
        str(ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-filter_threads",
        "1",
        "-i",
        str(video),
        "-vn",
        "-sn",
        "-dn",
        "-map",
        "0:a:0",
        # 裸 PCM 没有时间戳。先按容器时间轴处理起点偏移和中途空档，不延长音轨末尾。
        "-af",
        "aresample=async=1:first_pts=0",
        "-ac",
        "1",
        "-ar",
        str(int(sample_rate)),
        "-f",
        "s16le",
        "pipe:1",
    ]


def _kill_proc(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass


def _spawn_ffmpeg(command, popen=None):
    """以隐藏窗口与低优先级启动 ffmpeg 抽流子进程（Windows 叠加 EcoQoS 限速）。"""
    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    pinfo = _win_process_info()
    if os.name == "nt":
        flags = CREATE_NO_WINDOW
        if pinfo is not None:
            flags |= pinfo.BELOW_NORMAL_PRIORITY_CLASS
        kwargs["creationflags"] = flags
    proc = (popen or subprocess.Popen)(command, **kwargs)
    if pinfo is not None:
        try:
            pinfo.throttle(proc.pid, handle=getattr(proc, "_handle", None))
        except Exception:
            pass
    return proc


def stream_pcm(
    video,
    ffmpeg,
    on_chunk,
    sample_rate=SAMPLE_RATE,
    chunk_bytes=CHUNK_BYTES,
    timeout=DEFAULT_TIMEOUT,
    cancel_event=None,
    popen=None,
    on_proc=None,
):
    """用 evo-ffmpeg 管道流式抽取主播放音轨单声道 s16le PCM，逐块回调 on_chunk。

    独立抽离为公共底座，供波形提取与后续音频识别模型（如 16 kHz 开枪模型）复用同一套
    进程优先级、stderr 抽干、超时终止、取消抢占与无音轨判定逻辑。
    """
    if not ffmpeg:
        return {"ok": False, "reason": "no_ffmpeg", "bytes": 0}
    command = build_ffmpeg_command(ffmpeg, video, sample_rate=sample_rate)
    try:
        proc = _spawn_ffmpeg(command, popen=popen)
    except OSError as exc:
        log.warning("录像音频抽流：启动 ffmpeg 失败：%s", exc)
        return {"ok": False, "reason": "no_ffmpeg", "bytes": 0}

    if on_proc is not None and on_proc(proc) is False:
        _kill_proc(proc)
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except OSError:
            pass
        try:
            if proc.stderr is not None:
                proc.stderr.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        return {"ok": False, "reason": "cancelled", "bytes": 0}

    stderr_buf = bytearray()

    def _drain_stderr():
        stream = proc.stderr
        if stream is None:
            return
        try:
            while True:
                block = stream.read(4096)
                if not block:
                    break
                room = STDERR_LIMIT - len(stderr_buf)
                if room > 0:
                    stderr_buf.extend(block[:room])
        except OSError:
            pass

    stderr_thread = threading.Thread(target=_drain_stderr, name="waveform-stderr", daemon=True)
    stderr_thread.start()

    timed_out = threading.Event()

    def _on_timeout():
        timed_out.set()
        _kill_proc(proc)

    timer = threading.Timer(float(timeout), _on_timeout)
    timer.daemon = True
    timer.start()

    read_bytes = 0
    try:
        stdout = proc.stdout
        if stdout is not None:
            while not (cancel_event is not None and cancel_event.is_set()) and not timed_out.is_set():
                chunk = stdout.read(chunk_bytes)
                if not chunk:
                    break
                read_bytes += len(chunk)
                on_chunk(chunk)
    except OSError:
        pass
    finally:
        timer.cancel()
        if (cancel_event is not None and cancel_event.is_set()) or timed_out.is_set():
            _kill_proc(proc)
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            _kill_proc(proc)
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        stderr_thread.join(timeout=1.0)
        try:
            if proc.stderr is not None:
                proc.stderr.close()
        except OSError:
            pass

    if cancel_event is not None and cancel_event.is_set():
        return {"ok": False, "reason": "cancelled", "bytes": read_bytes}
    if timed_out.is_set():
        log.warning("录像音频抽流：提取超时（%.0f 秒）：%s", timeout, Path(video).name)
        return {"ok": False, "reason": "timeout", "bytes": read_bytes}

    stderr_text = stderr_buf.decode("utf-8", "replace").strip()
    if proc.returncode != 0:
        if _is_no_audio_stderr(stderr_text):
            return {"ok": False, "reason": "no_audio", "bytes": read_bytes}
        log.warning("录像音频抽流：ffmpeg 失败（退出码 %s）：%s", proc.returncode, stderr_text[:240])
        return {"ok": False, "reason": "error", "bytes": read_bytes}

    if read_bytes == 0:
        return {"ok": False, "reason": "no_audio", "bytes": 0}
    return {"ok": True, "bytes": read_bytes}


def _is_no_audio_stderr(stderr_text):
    lower = (stderr_text or "").lower()
    return any(marker in lower for marker in _NO_AUDIO_MARKERS)


class _Job:
    __slots__ = ("key", "cancelled", "done", "proc", "result", "subscribers")

    def __init__(self, key):
        self.key = key
        self.subscribers = set()
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.proc = None
        self.result = None


class WaveformExtractor:
    """单槽位波形提取器：新录像抢占旧 ffmpeg，同录像并发请求 single-flight 复用。"""

    def __init__(self, popen=None):
        self._lock = threading.Lock()
        self._active = None
        self._popen = popen or subprocess.Popen

    def cancel(self, video=None, wait=False, wait_timeout=2.0, *, request_id=None):
        """页面只取消自己的请求。删除录像和进程退出不传 request_id，强制停止整个任务。"""
        target_key = _video_key(video) if video is not None else None
        job = None
        proc = None
        with self._lock:
            active = self._active
            if active is not None and (target_key is None or active.key == target_key):
                if request_id is not None:
                    if request_id not in active.subscribers:
                        return False
                    active.subscribers.remove(request_id)
                    if active.subscribers:
                        return True
                active.cancelled.set()
                job = active
                proc = active.proc
                self._active = None
        _kill_proc(proc)
        if wait and job is not None:
            job.done.wait(timeout=max(0.1, float(wait_timeout)))
        return job is not None

    def get_or_extract(
        self,
        video,
        ffmpeg,
        duration=None,
        data_dir=None,
        timeout=DEFAULT_TIMEOUT,
        max_bytes=CACHE_MAX_BYTES,
        request_id=None,
    ):
        """优先命中磁盘缓存，未命中时用 ffmpeg 管道流式计算并写缓存。"""
        video = Path(video)
        key = _video_key(video)

        # 命中缓存时也要及时停掉上一条录像可能仍在跑的抽流子进程
        cached = read_cache(video, data_dir)
        if cached is not None:
            self._preempt_other(key)
            return cached

        fp = _video_fingerprint(video)
        if fp is None:
            return {"ok": False, "reason": "missing"}
        if not ffmpeg:
            return {"ok": False, "reason": "no_ffmpeg"}

        old_proc = None
        with self._lock:
            active = self._active
            if active is not None and active.key == key and not active.cancelled.is_set():
                job = active
                is_owner = False
            else:
                if active is not None:
                    active.cancelled.set()
                    old_proc = active.proc
                job = _Job(key)
                self._active = job
                is_owner = True
            # 没有编号的本地调用也要等到结果，不能被网页的离页通知取消。
            job.subscribers.add(request_id)

        if old_proc is not None:
            _kill_proc(old_proc)

        if not is_owner:
            job.done.wait(timeout=max(1.0, float(timeout) + 2.0))
            return dict(job.result) if isinstance(job.result, dict) else {"ok": False, "reason": "cancelled"}

        result = {"ok": False, "reason": "error"}
        try:
            result = self._run_job(job, video, ffmpeg, fp, duration, data_dir, timeout, max_bytes)
        finally:
            with self._lock:
                if self._active is job:
                    self._active = None
                job.proc = None
            job.result = result
            job.done.set()
        return dict(result)

    def _preempt_other(self, keep_key):
        old_proc = None
        with self._lock:
            active = self._active
            if active is not None and active.key != keep_key:
                active.cancelled.set()
                old_proc = active.proc
                self._active = None
        if old_proc is not None:
            _kill_proc(old_proc)

    def _run_job(self, job, video, ffmpeg, fp, duration, data_dir, timeout, max_bytes):
        acc = PeakAccumulator(duration=duration)

        def _bind_proc(proc):
            with self._lock:
                if job.cancelled.is_set():
                    return False
                job.proc = proc
                return True

        status = stream_pcm(
            video,
            ffmpeg,
            acc.feed,
            sample_rate=SAMPLE_RATE,
            chunk_bytes=CHUNK_BYTES,
            timeout=timeout,
            cancel_event=job.cancelled,
            popen=self._popen,
            on_proc=_bind_proc,
        )
        if not status.get("ok"):
            return {"ok": False, "reason": status.get("reason", "error")}

        step, audio_duration, peaks = acc.finish()
        if not peaks or acc.total_samples == 0:
            return {"ok": False, "reason": "no_audio"}

        peaks_b64 = base64.b64encode(bytes(peaks)).decode("ascii")
        # 仅在未被取消且原录像未被替换/删除时落盘
        if not job.cancelled.is_set() and _video_fingerprint(video) == fp:
            write_cache(video, step, audio_duration, peaks_b64, data_dir=data_dir, max_bytes=max_bytes, fingerprint=fp)
        return {
            "ok": True,
            "step": round(step, 6),
            "duration": round(audio_duration, 3),
            "peaks": peaks_b64,
            "cached": False,
        }


_EXTRACTOR = WaveformExtractor()
atexit.register(_EXTRACTOR.cancel)


def get_waveform(video, ffmpeg, duration=None, data_dir=None, timeout=DEFAULT_TIMEOUT, max_bytes=CACHE_MAX_BYTES,
                 *, request_id=None):
    """获取录像的音频峰值包络（优先读本地缓存，未命中则流式提取）。"""
    return _EXTRACTOR.get_or_extract(
        video,
        ffmpeg=ffmpeg,
        duration=duration,
        data_dir=data_dir,
        timeout=timeout,
        max_bytes=max_bytes,
        request_id=request_id,
    )


def cancel(video=None, *, request_id=None):
    """撤销单个请求，或由本地调用者停止整个任务。"""
    return _EXTRACTOR.cancel(video, request_id=request_id)


def delete_cache(video, data_dir=None):
    """删除录像时调用：先停掉并等待该录像的活跃抽流退出（避免 Windows 占句柄），再删除对应本地缓存。"""
    _EXTRACTOR.cancel(video, wait=True)
    _unlink_quiet(cache_path(video, data_dir))
