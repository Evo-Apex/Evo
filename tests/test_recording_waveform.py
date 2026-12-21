"""录像播放页时间轴与快速剪辑的同轨音频波形（code/recording_waveform.py、panel_recordings.py、panel/static/recording_waveform.js）。

覆盖：
- 流式峰值归约（PeakAccumulator）与可复用 PCM 管道流底座（stream_pcm，支持自定义采样率供后续音频模型复用）
- 磁盘缓存（DATA_DIR/cache/waveforms）：原子写入、命中与 mtime 刷新、源文件变动失效、坏文件自愈、容量上限 LRU 淘汰与旧 .tmp 清理、delete_cache 同步清理
- 单槽位并发控制（WaveformExtractor）：同录像 single-flight 复用、切录像抢占终止旧子进程、缓存命中抢占旧子进程、显式取消、超时终止、无音轨 / 损坏 / 缺 ffmpeg 静默降级
- 不引入识别重库（cv2 / numpy / rapidocr / onnxruntime / dxcam）
- 真实 ffmpeg 端到端管道抽流（检测到系统或 Evo ffmpeg 时自动运行）：有声分段峰值对齐、无音轨录像降级、损坏录像降级
- 前端渲染算法与拼接模板语法检查（检测到 Node.js 时自动运行）：同轨分层渲染、多选段着色、模型热区叠加采样（sampleOverlayColumns）与播放页脚本语法检查
- 面板路由与删除联动集成测试（Windows 必跑）：`/recordings/waveform`、`/recordings/waveform/cancel` CSRF、越权路径拒访、播放页 DOM 注入、删录像同步清缓存

运行：python tests/test_recording_waveform.py
"""

import base64
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

from _bootstrap import CODE, ROOT, ensure_path, panel_template

ensure_path(CODE)

# 独立运行时把数据目录指向临时目录，避免污染本机数据
_STANDALONE_TEMP = None
if "EVO_DATA_DIR" not in os.environ:
    _STANDALONE_TEMP = tempfile.TemporaryDirectory(prefix="evo-wf-test-")
    os.environ["EVO_DATA_DIR"] = _STANDALONE_TEMP.name

import recording_waveform  # noqa: E402


def report(results):
    ok = True
    for name, passed in results.items():
        mark = "✅" if passed else "❌"
        print(f"  {mark} {name}")
        if not passed:
            ok = False
    return ok


def _pcm_samples(values):
    return struct.pack(f"<{len(values)}h", *values)


def test_accumulator():
    out = {}

    # 1) 基础 50ms 分桶、静音与满幅、奇数跨块字节边界
    acc = recording_waveform.PeakAccumulator(duration=1.0, sample_rate=8000, max_buckets=100)
    # 3 个完整 50ms 桶（每桶 400 样本）+ 末尾 100 样本半桶
    b0 = [0] * 400
    b1 = [16384] * 400
    b2 = [-32768] + [0] * 399
    b3 = [8192] * 100
    raw = _pcm_samples(b0 + b1 + b2 + b3)
    # 故意按奇数步长喂入，验证跨块 1 字节拼接不错位
    for pos in range(0, len(raw), 77):
        acc.feed(raw[pos:pos + 77])
    step, dur, peaks = acc.finish()
    out["流式归约：50ms 分桶、静音 0、满幅 -32768=255、奇数跨块无错位、尾桶冲刷"] = (
        abs(step - 0.05) < 1e-9
        and abs(dur - (1300 / 8000)) < 1e-9
        and len(peaks) == 4
        and peaks[0] == 0
        and 126 <= peaks[1] <= 129
        and peaks[2] == 255
        and 62 <= peaks[3] <= 66
    )

    # 2) 动态 2× 折叠控内存且零时间漂移（max_buckets=4，喂入 6 个 50ms 桶）
    fold_acc = recording_waveform.PeakAccumulator(duration=None, sample_rate=8000, max_buckets=4)
    # 第 0..5 桶峰值：0, 32767, 0, 16384, 0, 24576
    # 满 4 桶后再进第 4 桶触发折叠：[max(b0,b1), max(b2,b3)] -> 步长翻倍 0.10s，新第 2 桶合收 b4+b5
    chunks = [
        [0] * 400,
        [32767] * 400,
        [0] * 400,
        [16384] * 400,
        [0] * 400,
        [24576] * 400,
    ]
    for vals in chunks:
        fold_acc.feed(_pcm_samples(vals))
    f_step, f_dur, f_peaks = fold_acc.finish()
    out["流式归约：超过桶上限时动态 2× 折叠，严格 <= 上限且每桶时长一致零漂移"] = (
        abs(f_step - 0.10) < 1e-9
        and abs(f_dur - 0.30) < 1e-9
        and len(f_peaks) == 3
        and f_peaks[0] == 255
        and 126 <= f_peaks[1] <= 129
        and 190 <= f_peaks[2] <= 193
    )

    # 3) 已知超长时长（2 小时）初始步长自动放宽，总桶数不超过 MAX_BUCKETS
    long_spb = recording_waveform._initial_samples_per_bucket(duration=7200.0, sample_rate=8000)
    out["超长录像（2 小时）初始步长放大至 100ms，桶数封顶 72,000"] = (
        long_spb == 800 and int(7200.0 / (long_spb / 8000)) <= recording_waveform.MAX_BUCKETS
    )

    # 4) 不加载识别重库（原则 2 / test_light）
    heavy = ("cv2", "numpy", "rapidocr", "onnxruntime", "dxcam")
    code = f"import sys, recording_waveform; print(','.join(m for m in {heavy!r} if m in sys.modules))"
    proc = subprocess.run([sys.executable, "-c", code], cwd=CODE, capture_output=True, text=True, check=True)
    out["模块轻量隔离：导入 recording_waveform 不带入识别重库"] = (proc.stdout.strip() == "")
    return out


def test_cache_and_lru(tmp):
    out = {}
    data_dir = tmp / "data"
    vdir = tmp / "videos"
    vdir.mkdir(parents=True, exist_ok=True)
    v1 = vdir / "2026-12-14_120000_a.mp4"
    v2 = vdir / "2026-12-14_121000_b.mp4"
    v3 = vdir / "2026-12-14_122000_c.mp4"
    for v in (v1, v2, v3):
        v.write_bytes(b"fake-mp4-" + v.name.encode("utf-8"))

    peaks_b64 = base64.b64encode(bytes([0, 64, 128, 255])).decode("ascii")
    ok_write = recording_waveform.write_cache(v1, 0.05, 0.2, peaks_b64, data_dir=data_dir)
    hit = recording_waveform.read_cache(v1, data_dir=data_dir)
    out["磁盘缓存：原子写入并命中返回 cached=True"] = (
        ok_write
        and hit is not None
        and hit["ok"] is True
        and hit["cached"] is True
        and hit["peaks"] == peaks_b64
        and abs(hit["step"] - 0.05) < 1e-9
    )

    # 旧算法未对齐音频时间戳，即使源文件没变也不能复用。
    with mock.patch.object(recording_waveform, "CACHE_VERSION", 1):
        recording_waveform.write_cache(v2, 0.05, 0.2, peaks_b64, data_dir=data_dir)
    out["磁盘缓存：丢弃未对齐音频时间戳的 v1 缓存"] = recording_waveform.read_cache(v2, data_dir) is None

    # 源文件大小变化 -> 自动失效并清理旧缓存
    v1.write_bytes(b"modified-larger-mp4-content")
    miss_after_mod = recording_waveform.read_cache(v1, data_dir=data_dir)
    out["磁盘缓存：原录像大小/时间变化后自动失效"] = (
        miss_after_mod is None and not recording_waveform.cache_path(v1, data_dir).exists()
    )

    # 损坏缓存 JSON -> 静默清理并返回未命中
    cp1 = recording_waveform.cache_path(v1, data_dir)
    cp1.parent.mkdir(parents=True, exist_ok=True)
    cp1.write_text("{corrupt-json", encoding="utf-8")
    out["磁盘缓存：坏 JSON 自动清理并返回未命中"] = (
        recording_waveform.read_cache(v1, data_dir=data_dir) is None and not cp1.exists()
    )

    # LRU 淘汰 + 过期 .tmp 清理
    big_b64 = base64.b64encode(bytes([100] * 300)).decode("ascii")
    recording_waveform.write_cache(v1, 0.05, 15.0, big_b64, data_dir=data_dir, max_bytes=100000)
    recording_waveform.write_cache(v2, 0.05, 15.0, big_b64, data_dir=data_dir, max_bytes=100000)
    c1 = recording_waveform.cache_path(v1, data_dir)
    c2 = recording_waveform.cache_path(v2, data_dir)
    old_t = time.time() - 1000
    os.utime(c1, (old_t, old_t))
    os.utime(c2, (old_t + 100, old_t + 100))
    stale_tmp = c1.parent / "leftover.wf.json.1.tmp"
    stale_tmp.write_text("partial", encoding="utf-8")
    os.utime(stale_tmp, (old_t, old_t))

    # 写入 v3 时设紧上限（只够放 2 个文件），最旧的 v1 应被淘汰、较新的 v2 和新写入的 v3 保留，且旧 .tmp 被删
    one_size = c1.stat().st_size
    recording_waveform.write_cache(v3, 0.05, 15.0, big_b64, data_dir=data_dir, max_bytes=one_size * 2 + 20)
    c3 = recording_waveform.cache_path(v3, data_dir)
    out["磁盘缓存：超出容量上限按 LRU 淘汰最旧项并清理残留 .tmp"] = (
        not c1.exists() and c2.exists() and c3.exists() and not stale_tmp.exists()
    )

    # delete_cache 显式删除
    recording_waveform.delete_cache(v2, data_dir=data_dir)
    out["磁盘缓存：delete_cache 随删录像清理对应缓存"] = (not c2.exists() and c3.exists())
    return out


class _ControlledFakeProc:
    """可控阻塞的假 ffmpeg 子进程，用于精确测试 single-flight、抢占与取消。"""

    def __init__(self, chunks, stderr_bytes=b"", returncode=0, block_event=None, started_event=None):
        self._chunks = list(chunks)
        self._returncode = returncode
        self._block = block_event
        self._started = started_event
        self.killed = threading.Event()
        self._done = False
        self.returncode = None
        self.pid = 424242
        self.stderr = io.BytesIO(stderr_bytes)
        self.stdout = self._make_stdout()

    def _make_stdout(self):
        proc = self

        class _Stream:
            def __init__(self):
                self._idx = 0

            def read(self, _size=-1):
                if proc._started is not None:
                    proc._started.set()
                if proc._block is not None:
                    while not proc._block.is_set() and not proc.killed.is_set():
                        proc._block.wait(timeout=0.02)
                if proc.killed.is_set():
                    return b""
                if self._idx >= len(proc._chunks):
                    return b""
                chunk = proc._chunks[self._idx]
                self._idx += 1
                return chunk

            def close(self):
                pass

        return _Stream()

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed.set()
        if self._block is not None:
            self._block.set()

    def wait(self, timeout=None):
        self._done = True
        self.returncode = -9 if self.killed.is_set() else self._returncode
        return self.returncode


def test_concurrency_and_cancel(tmp):
    out = {}
    data_dir = tmp / "conc_data"
    vdir = tmp / "conc_videos"
    vdir.mkdir(parents=True, exist_ok=True)
    va = vdir / "a.mp4"
    vb = vdir / "b.mp4"
    va.write_bytes(b"video-a")
    vb.write_bytes(b"video-b")

    sample_chunk = _pcm_samples([12000] * 400)

    # 1) Single-flight：同一录像并发两次请求只启动 1 个子进程
    started = threading.Event()
    release = threading.Event()
    spawns = []

    def popen_sf(cmd, **kwargs):
        proc = _ControlledFakeProc([sample_chunk], block_event=release, started_event=started)
        spawns.append(proc)
        return proc

    ext = recording_waveform.WaveformExtractor(popen=popen_sf)
    res_list = [None, None]

    def run_request(i):
        res_list[i] = ext.get_or_extract(va, "fake-ffmpeg", data_dir=data_dir, request_id=str(i))

    t1 = threading.Thread(target=run_request, args=(0,))
    t1.start()
    assert started.wait(timeout=2.0)
    # 确定新页面已经加入同一任务后，再模拟旧页面延迟到达的离页通知。
    waiting = threading.Event()
    done = ext._active.done
    wait_done = done.wait

    def notify_wait(timeout):
        waiting.set()
        return wait_done(timeout)

    t2 = threading.Thread(target=run_request, args=(1,))
    with mock.patch.object(done, "wait", side_effect=notify_wait):
        t2.start()
        try:
            assert waiting.wait(timeout=2.0)
            removed = ext.cancel(va, request_id="0")
            repeated = ext.cancel(va, request_id="0")
        finally:
            release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    out["并发 single-flight：同录像并发请求仅启动 1 次 ffmpeg 且共享结果"] = (
        len(spawns) == 1
        and res_list[0] is not None and res_list[0]["ok"] is True
        and res_list[1] is not None and res_list[1]["ok"] is True
        and res_list[0]["peaks"] == res_list[1]["peaks"]
    )

    out["刷新同一录像：旧页面迟到或重复的取消通知不影响新页面"] = (
        removed and not repeated and not spawns[0].killed.is_set() and res_list[1]["ok"]
    )

    # 2) 单槽位抢占：切到录像 B 时立刻 kill 正在算的录像 A，A 不写脏缓存
    recording_waveform.delete_cache(va, data_dir=data_dir)
    started_a = threading.Event()
    block_a = threading.Event()
    proc_a_holder = []

    def popen_preempt(cmd, **kwargs):
        if str(va) in cmd:
            p = _ControlledFakeProc([sample_chunk], block_event=block_a, started_event=started_a)
            proc_a_holder.append(p)
            return p
        return _ControlledFakeProc([_pcm_samples([20000] * 400)])

    ext2 = recording_waveform.WaveformExtractor(popen=popen_preempt)
    res_a = {}
    ta = threading.Thread(target=lambda: res_a.update(ext2.get_or_extract(va, "fake-ffmpeg", data_dir=data_dir)))
    ta.start()
    started_a.wait(timeout=2.0)
    res_b = ext2.get_or_extract(vb, "fake-ffmpeg", data_dir=data_dir)
    ta.join(timeout=2.0)
    out["单槽位抢占：切到录像 B 立即 kill 录像 A 进程且 A 不落盘缓存"] = (
        len(proc_a_holder) == 1
        and proc_a_holder[0].killed.is_set()
        and res_a.get("ok") is False and res_a.get("reason") == "cancelled"
        and not recording_waveform.cache_path(va, data_dir).exists()
        and res_b.get("ok") is True
    )

    # 3) 命中缓存切换也能抢占上一条仍在算的录像 A
    started_a2 = threading.Event()
    block_a2 = threading.Event()
    proc_a2_holder = []

    def popen_cache_preempt(cmd, **kwargs):
        p = _ControlledFakeProc([sample_chunk], block_event=block_a2, started_event=started_a2)
        proc_a2_holder.append(p)
        return p

    ext3 = recording_waveform.WaveformExtractor(popen=popen_cache_preempt)
    res_a2 = {}
    ta2 = threading.Thread(target=lambda: res_a2.update(ext3.get_or_extract(va, "fake-ffmpeg", data_dir=data_dir)))
    ta2.start()
    started_a2.wait(timeout=2.0)
    # vb 已经命中缓存，切到 vb 应照样杀掉 va 的抽流进程
    res_b_cached = ext3.get_or_extract(vb, "fake-ffmpeg", data_dir=data_dir)
    ta2.join(timeout=2.0)
    out["缓存命中抢占：切到已缓存的录像 B 同样立刻终止录像 A 进程"] = (
        len(proc_a2_holder) == 1
        and proc_a2_holder[0].killed.is_set()
        and res_a2.get("reason") == "cancelled"
        and res_b_cached.get("cached") is True
    )

    # 4) 显式取消按路径匹配 + 超时终止 + 缺 ffmpeg / 缺文件降级
    started_c = threading.Event()
    block_c = threading.Event()
    proc_c_holder = []

    def popen_cancel(cmd, **kwargs):
        p = _ControlledFakeProc([sample_chunk], block_event=block_c, started_event=started_c)
        proc_c_holder.append(p)
        return p

    ext4 = recording_waveform.WaveformExtractor(popen=popen_cancel)
    res_c = {}
    tc = threading.Thread(target=lambda: res_c.update(
        ext4.get_or_extract(va, "fake-ffmpeg", data_dir=data_dir, request_id="new")))
    tc.start()
    started_c.wait(timeout=2.0)
    wrong_cancel = ext4.cancel(vb)
    stale_cancel = ext4.cancel(va, request_id="old")
    right_cancel = ext4.cancel(va, wait=True, request_id="new")
    tc.join(timeout=2.0)

    ext_to = recording_waveform.WaveformExtractor(
        popen=lambda cmd, **kw: _ControlledFakeProc([sample_chunk], block_event=threading.Event())
    )
    res_to = ext_to.get_or_extract(va, "fake-ffmpeg", data_dir=data_dir, timeout=0.08)
    res_noff = ext4.get_or_extract(va, None, data_dir=data_dir)
    res_miss = ext4.get_or_extract(vdir / "missing.mp4", "fake-ffmpeg", data_dir=data_dir)

    out["显式取消 / 超时 / 无 ffmpeg / 文件缺失：均安全终止并静默降级"] = (
        wrong_cancel is False
        and stale_cancel is False and right_cancel is True
        and proc_c_holder[0].killed.is_set()
        and res_c.get("reason") == "cancelled"
        and res_to.get("ok") is False and res_to.get("reason") == "timeout"
        and res_noff.get("ok") is False and res_noff.get("reason") == "no_ffmpeg"
        and res_miss.get("ok") is False and res_miss.get("reason") == "missing"
    )

    # 5) 可复用底层管道流 stream_pcm：支持指定 16kHz 采样率、逐块回调与取消退出
    seen_cmds = []
    seen_chunks = []

    def _fake_popen_16k(cmd, **kw):
        seen_cmds.append(cmd)
        return _ControlledFakeProc([b"\x01\x02\x03\x04", b"\x05\x06"])

    st_16k = recording_waveform.stream_pcm(
        va,
        "fake-ffmpeg",
        seen_chunks.append,
        sample_rate=16000,
        popen=_fake_popen_16k,
    )
    cancel_ev = threading.Event()
    cancel_ev.set()
    st_cancel = recording_waveform.stream_pcm(
        va,
        "fake-ffmpeg",
        lambda _c: None,
        sample_rate=16000,
        cancel_event=cancel_ev,
        popen=lambda cmd, **kw: _ControlledFakeProc([b"\x01\x02"]),
    )
    out["可复用 PCM 管道底座 stream_pcm：支持 16kHz 采样率逐块回调与取消安全退出"] = (
        st_16k.get("ok") is True
        and st_16k.get("bytes") == 6
        and seen_chunks == [b"\x01\x02\x03\x04", b"\x05\x06"]
        and bool(seen_cmds) and "-ar" in seen_cmds[0] and "16000" in seen_cmds[0]
        and st_cancel.get("ok") is False and st_cancel.get("reason") == "cancelled"
    )
    return out


def _find_test_ffmpeg():
    env_ff = os.environ.get("EVO_FFMPEG")
    if env_ff and Path(env_ff).is_file():
        return env_ff
    for cand in (ROOT / "dist" / "ffmpeg" / "ffmpeg.exe", shutil.which("ffmpeg")):
        if cand and Path(cand).is_file():
            return str(cand)
    return None


def test_real_ffmpeg(tmp):
    ffmpeg = _find_test_ffmpeg()
    if not ffmpeg:
        print("  ⏭ 跳过：本机未找到 ffmpeg，跳过真实管道抽流测试")
        return {}
    out = {}
    data_dir = tmp / "ff_data"
    vdir = tmp / "ff_videos"
    vdir.mkdir(parents=True, exist_ok=True)

    # 精简版只带 mjpeg 软件视频编码器，测试不依赖显卡。
    # 1) 合成 4 秒 MP4：0-1.5s 静音，1.5-2.5s 1kHz 高电平，2.5-4.0s 静音
    mp4_audio = vdir / "tone.mp4"
    wav_path = vdir / "tone.wav"
    sr = 16000
    frames = bytearray()
    for i in range(sr * 4):
        t = i / sr
        val = int(28000 * math.sin(2 * math.pi * 1000 * t)) if 1.5 <= t < 2.5 else 0
        frames += struct.pack("<h", val)
    import wave
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))

    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "color=c=black:s=64x64:d=4:r=10",
         "-i", str(wav_path), "-c:v", "mjpeg", "-c:a", "aac", "-shortest", str(mp4_audio)],
        check=True,
    )
    r1 = recording_waveform.get_waveform(mp4_audio, ffmpeg, duration=4.0, data_dir=data_dir)
    r2 = recording_waveform.get_waveform(mp4_audio, ffmpeg, duration=4.0, data_dir=data_dir)
    peaks = base64.b64decode(r1["peaks"]) if r1.get("ok") else b""
    # 0.2s..1.2s（桶 4..24）应接近静音；1.7s..2.3s（桶 34..46）应高电平；2.8s..3.6s（桶 56..72）回落静音
    quiet_before = max(peaks[4:24]) if len(peaks) >= 75 else 255
    loud_mid = max(peaks[34:46]) if len(peaks) >= 75 else 0
    quiet_after = max(peaks[56:72]) if len(peaks) >= 75 else 255
    out["真实 ffmpeg 管道抽流：静音/响声时间定位准确且二次命中磁盘缓存"] = (
        r1.get("ok") is True and r1.get("cached") is False
        and r2.get("ok") is True and r2.get("cached") is True
        and r1["peaks"] == r2["peaks"]
        and quiet_before < 15 and loud_mid > 160 and quiet_after < 15
    )

    # 同一段声音晚 2 秒开始，视频长 8 秒。音频应在 3.5–4.5 秒响，尾部不补到 8 秒。
    delayed = vdir / "delayed.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "color=c=black:s=64x64:d=8:r=10",
         "-itsoffset", "2", "-i", str(wav_path), "-c:v", "mjpeg", "-c:a", "aac", str(delayed)],
        check=True,
    )
    timed = recording_waveform.get_waveform(delayed, ffmpeg, duration=8, data_dir=data_dir)
    shifted = base64.b64decode(timed["peaks"])
    out["真实 ffmpeg：音轨延迟 2 秒，按视频时钟定位，音轨结束后留空"] = (
        5.9 < timed["duration"] < 6.1 and max(shifted[:66]) < 15
        and max(shifted[74:86]) > 160 and max(shifted[94:]) < 15
    )

    # 两个 4 秒片段之间留 2 秒时间戳空档，第二段响声应从约 7.5 秒开始。
    playlist = vdir / "parts.txt"
    playlist.write_text("file tone.mp4\nduration 6\nfile tone.mp4\n", encoding="ascii")
    gap = vdir / "gap.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-i", str(playlist),
         "-c", "copy", str(gap)], check=True,
    )
    timed = recording_waveform.get_waveform(gap, ffmpeg, duration=10, data_dir=data_dir)
    joined = base64.b64decode(timed["peaks"])
    out["真实 ffmpeg：中途断音后仍与视频对齐"] = (
        max(joined[34:46]) > 160 and max(joined[90:144]) < 15 and max(joined[154:166], default=0) > 160
    )

    # 2) 无音轨视频 -> 降级 no_audio 且不写缓存
    mp4_silent = vdir / "no_audio.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1:r=10",
         "-an", "-c:v", "mjpeg", str(mp4_silent)],
        check=True,
    )
    r_no_audio = recording_waveform.get_waveform(mp4_silent, ffmpeg, duration=1.0, data_dir=data_dir)
    out["真实 ffmpeg 管道抽流：无音轨录像返回 no_audio 静默降级且不写缓存"] = (
        r_no_audio.get("ok") is False
        and r_no_audio.get("reason") == "no_audio"
        and not recording_waveform.cache_path(mp4_silent, data_dir).exists()
    )

    # 3) 损坏录像 -> 降级 error 且不写缓存
    mp4_bad = vdir / "broken.mp4"
    mp4_bad.write_bytes(b"not-a-valid-mp4-stream-at-all")
    r_bad = recording_waveform.get_waveform(mp4_bad, ffmpeg, duration=1.0, data_dir=data_dir)
    out["真实 ffmpeg 管道抽流：损坏录像返回 error 静默降级且不写缓存"] = (
        r_bad.get("ok") is False
        and r_bad.get("reason") == "error"
        and not recording_waveform.cache_path(mp4_bad, data_dir).exists()
    )
    return out


def test_frontend_js_and_templates():
    out = {}
    # 1) 验证精简版 build_ffmpeg.py 已包含抽流所需全部能力（不依赖 ffprobe / wav muxer）
    bf = (ROOT / "tools" / "build_ffmpeg.py").read_text(encoding="utf-8")
    out["精简版 evo-ffmpeg 兼容：build_ffmpeg.py 已启用 aresample / aformat / pcm_s16le / pipe"] = (
        '"aresample"' in bf and '"aformat"' in bf and '"pcm_s16le"' in bf and '"pipe"' in bf
    )

    # 2) 验证模板与样式挂点完整（主时间轴 / 全片综合剪辑轨 / 局部微调条同轨 48px 满高包裹）
    watch_tpl = panel_template("recordings_watch.html")
    css = (ROOT / "panel" / "static" / "style_recordings.css").read_text(encoding="utf-8")
    out["模板与样式：主轴、综合剪辑轨与微调条挂入同轨 48px 波形/图标与取消地址"] = (
        "recording_waveform.js" in watch_tpl
        and 'id="rec-track-wf"' in watch_tpl
        and 'id="rec-lane-wf"' in watch_tpl
        and 'id="rec-zoom-wf"' in watch_tpl
        and 'id="rec-wf-status"' in watch_tpl
        and 'id="rec-zoom-wf-status"' in watch_tpl
        and "data-waveform-url" in watch_tpl
        and "data-waveform-cancel-url" in watch_tpl
        and ".rec-track { position: relative; height: 48px;" in css
        and ".rec-lane { position: relative; height: 48px;" in css
        and ".rec-zoom-track { position: relative; height: 48px;" in css
        and ".rec-wf-canvas {" in css
    )

    # 3) 若本机有 Node.js，执行 recording_waveform.js 算法单测 + 拼接脚本语法检查
    node = shutil.which("node")
    if not node:
        print("  ⏭ 跳过：本机未找到 node，跳过前端 JS 算法与语法测试")
        return out

    wf_js = str((ROOT / "panel" / "static" / "recording_waveform.js").resolve())
    js_test = r"""
const assert = require("assert");
const wf = require(process.argv[1]);

// 1. base64 decode
const raw = Buffer.from([0, 64, 128, 255]).toString("base64");
const arr = wf.decodePeaksBase64(raw);
assert.strictEqual(arr.length, 4);
assert.deepStrictEqual(Array.from(arr), [0, 64, 128, 255]);
assert.strictEqual(wf.decodePeaksBase64(""), null);

// 2. bar layout (4px stride, 2px bar)
const layout = wf.resolveWaveBarLayout(800, 1);
assert.strictEqual(layout.barStride, 4);
assert.strictEqual(layout.barWidth, 2);
assert.strictEqual(layout.barCount, 200);

// 3. viewport sampling: preserves spike on zoom-out & keeps out-of-range strictly null
const peaks = new Uint8Array(100); // 5.0s @ 0.05s
peaks[20] = 255; // spike at 1.0s
const cols = wf.sampleViewportColumns(peaks, 0.05, 5.0, 0, 10.0, 20);
assert.strictEqual(cols[2], 1); // [1.0, 1.5) preserves 1.0s spike
assert.strictEqual(cols[0], 0); // decoded silence stays 0
assert.strictEqual(cols[15], null); // [7.5, 8.0) beyond audioDuration is strictly null

// 4. 5-tap smoothing isolates null & preserves uniform regions
const uniform = wf.smoothWavePeaks([0.5, 0.5, 0.5, 0.5, 0.5, null, null]);
assert(Math.abs(uniform[2] - 0.5) < 1e-9);
assert.strictEqual(uniform[5], null);
assert.strictEqual(uniform[6], null);

// 5. barHeightPx: null -> 0, decoded silence 0 -> minBar, nonlinear lift for low voice
assert.strictEqual(wf.barHeightPx(null, 44, 1), 0);
assert.strictEqual(wf.barHeightPx(0, 44, 1), 1);
const quiet = wf.barHeightPx(0.1, 44, 1);
const full = wf.barHeightPx(1.0, 44, 1);
assert(quiet > 8 && quiet < full && full <= 44);

// 6. future audio-model overlay projection (max-preserving, threshold cutoff, null beyond duration)
const scores = new Float32Array(100); // 5.0s @ 0.05s
scores[10] = 0.12; // below threshold 0.25 -> 0
scores[40] = 0.85; // spike at 2.0s -> preserved
const ovCols = wf.sampleOverlayColumns({ scores, step: 0.05, duration: 5.0, threshold: 0.25 }, 0, 10.0, 20);
assert.strictEqual(ovCols[1], 0);
assert(Math.abs(ovCols[4] - 0.85) < 1e-6);
assert.strictEqual(ovCols[15], null);

// 7. paintTimelineTrack draws waveform + multi-segment + top-down overlay + candidate cleanly on mock canvas
const fills = [];
const mockCtx = {
  fillStyle: "",
  globalAlpha: 1,
  clearRect() {},
  fillRect(x, y, w, h) { fills.push({ x, y, w, h, style: this.fillStyle, alpha: this.globalAlpha }); }
};
const mockCanvas = {
  clientWidth: 400, clientHeight: 58, width: 0, height: 0,
  getContext() { return mockCtx; }
};
const painted = wf.paintTimelineTrack(mockCanvas, {
  wave: { peaks, step: 0.05, duration: 5.0 },
  view: { lo: 0, hi: 5.0 },
  segments: [[0.5, 1.5], [3.0, 4.0]],
  topZoneCss: 21,
  candidates: [{ start: 2.0, end: 2.6, color: "#f59e0b" }],
  overlays: [{ scores, step: 0.05, duration: 5.0, threshold: 0.25, anchor: "top", color: "#ef4444" }]
});
assert.strictEqual(painted, true);
assert(fills.some((f) => f.style === "#f59e0b" && f.y === 21));
assert(fills.some((f) => f.style === "#ef4444" && f.y === 0));
assert(fills.some((f) => f.y >= 24 && f.y + f.h === 58));
console.log("JS_OK");
"""
    p_js = subprocess.run([node, "-e", js_test, wf_js], capture_output=True, text=True)
    out["前端 JS 算法（Node）：base64 解码、视口取峰、缺口留空隔离、平滑核与幂次映射"] = (
        p_js.returncode == 0 and "JS_OK" in p_js.stdout
    )

    # 语法检查拼接后的 recordings_watch.html 内联脚本
    scripts = re.findall(r"<script>(.*?)</script>", watch_tpl, re.S)
    # 替换内联脚本中的 Jinja 表达式为合法 JS 字面量
    cleaned = [re.sub(r"\{\{.*?\}\}", "null", s) for s in scripts]
    syntax_ok = bool(cleaned)
    for src in cleaned:
        # 内联脚本超过 Windows 命令行长度上限，走标准输入。
        p_syn = subprocess.run([node, "--check", "-"], input=src, capture_output=True, encoding="utf-8")
        if p_syn.returncode != 0:
            syntax_ok = False
            break
    out["前端模板内联脚本语法检查（Node）：recordings_watch.html 拼接后无语法错误"] = syntax_ok
    return out


def test_panel_integration(tmp):
    if sys.platform != "win32":
        print("  ⏭ 跳过：面板依赖 Windows 系统接口，5 项路由测试只在 Windows 运行")
        return {}

    import game_accounts
    import panel_app
    import panel_recordings
    import platform_account
    import recorder
    import recording_accounts
    import storage

    out = {}
    db = tmp / "evo.db"
    conn = storage.connect(db)
    conn.close()
    prev_db = panel_app.app.config.get("DB")
    panel_app.app.config["DB"] = str(db)

    rec_dir = tmp / "panel_recordings"
    month = rec_dir / "2026-12"
    month.mkdir(parents=True, exist_ok=True)
    video = month / "2026-12-14_120000_排位_恶灵.mp4"
    video.write_bytes(b"\x00" * 4096)
    video.with_suffix(".jpg").write_bytes(b"\xff\xd8\xff\xe0fake")
    video.with_suffix(".json").write_text(json.dumps({
        "version": 1, "video": video.name, "started": "2026-12-14T12:00:00",
        "duration": 120.0, "match": {"legend": "恶灵"}, "events": [], "outages": [],
    }, ensure_ascii=False), encoding="utf-8")
    vid = f"2026-12/{video.stem}"

    fake_peaks = base64.b64encode(bytes([0, 80, 200, 40])).decode("ascii")
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]
    headers = {"Host": "127.0.0.1:5000"}

    try:
        with mock.patch.object(panel_recordings, "folder", return_value=rec_dir), \
                mock.patch.object(panel_recordings, "DATA_DIR", tmp / "panel_data"), \
                mock.patch.object(recorder, "find_ffmpeg", return_value="fake-ffmpeg"):
            # 1) 播放页 DOM 注入
            r_watch = client.get(f"/recordings/watch?v={vid}", headers=headers)
            html_text = r_watch.get_data(as_text=True)
            out["面板集成：整局播放页注入波形脚本、三处同轨 Canvas 与接口地址"] = (
                r_watch.status_code == 200
                and "recording_waveform.js" in html_text
                and 'id="rec-track-wf"' in html_text
                and 'id="rec-lane-wf"' in html_text
                and 'id="rec-zoom-wf"' in html_text
                and 'id="rec-wf-status"' in html_text
                and 'id="rec-zoom-wf-status"' in html_text
                and re.search(r'data-waveform-url="[^"]*\bt=' + re.escape(token), html_text)
                and "/recordings/waveform/cancel" in html_text
            )

            # 2) GET /recordings/waveform 正常返回 + Cache-Control: no-store + 越权拒访
            request_id = "a" * 32
            with mock.patch.object(
                recording_waveform, "get_waveform",
                return_value={"ok": True, "step": 0.05, "duration": 120.0, "peaks": fake_peaks, "cached": False},
            ) as get_waveform:
                denied = client.get(f"/recordings/waveform?v={vid}", headers=headers)
                r_wf = client.get(f"/recordings/waveform?v={vid}&t={token}&request_id={request_id}", headers=headers)
                r_bad = client.get(f"/recordings/waveform?v=../settings.json&t={token}", headers=headers)
            wf_json = r_wf.get_json() if r_wf.status_code == 200 else {}
            out["面板集成：/recordings/waveform 返回峰值 JSON（no-store）并拦截路径穿越"] = (
                r_wf.status_code == 200
                and r_wf.headers.get("Cache-Control") == "no-store"
                and wf_json.get("ok") is True and wf_json.get("peaks") == fake_peaks
                and denied.status_code == 403 and get_waveform.call_count == 1
                and get_waveform.call_args.kwargs["request_id"] == request_id
                and r_bad.status_code == 404
            )

            # 3) POST /recordings/waveform/cancel 校验 CSRF token 并转发取消
            with mock.patch.object(recording_waveform, "cancel", return_value=True) as m_cancel:
                r_no_tok = client.post("/recordings/waveform/cancel", data={"v": vid}, headers=headers)
                form = {"token": token, "v": vid}
                missing = client.post("/recordings/waveform/cancel", data=form, headers=headers)
                r_ok = client.post("/recordings/waveform/cancel", data={**form, "request_id": request_id}, headers=headers)
            out["面板集成：取消必须带口令与请求编号，只撤销指定页面的请求"] = (
                r_no_tok.status_code == 403 and missing.status_code == 400 and r_ok.status_code == 204
                and m_cancel.call_args_list == [mock.call(video.resolve(), request_id=request_id)]
            )

            # 4) 删除录像同步清理对应波形缓存
            pdata = tmp / "panel_data"
            recording_waveform.write_cache(video, 0.05, 120.0, fake_peaks, data_dir=pdata)
            cp = recording_waveform.cache_path(video, data_dir=pdata)
            exists_before = cp.exists()
            r_del = client.post("/recordings/delete", data={"token": token, "v": vid}, headers=headers)
            out["面板集成：删除录像同步清除对应本地波形缓存"] = (
                exists_before and r_del.status_code in (302, 303) and not video.exists() and not cp.exists()
            )

            # 5) 多账号隔离：选中账号 B 时，账号 A 的录像波形与取消均按单文件快路径拒访，不扫全目录
            id_a = platform_account.PlatformIdentity(
                platform="steam",
                identity_key=platform_account.hash_identity("steam", "76561198000090001"),
                persona_hint="WfA",
                source="test",
            )
            id_b = platform_account.PlatformIdentity(
                platform="steam",
                identity_key=platform_account.hash_identity("steam", "76561198000090002"),
                persona_hint="WfB",
                source="test",
            )
            conn = storage.connect(db)
            try:
                acct_a = game_accounts.resolve_platform_account(conn, id_a, player_name="WfA")
                acct_b = game_accounts.resolve_platform_account(conn, id_b, player_name="WfB")
                storage.insert_match(conn, {
                    "started_at": "2026-12-14 13:00:00", "ended_at": "2026-12-14 13:05:00",
                    "player_name": "WfA", "account_id": acct_a, "mode": "ranked",
                    "map": "世界边缘", "legend": "恶灵", "placement": 1, "kills": 3, "damage": 900,
                })
                storage.insert_match(conn, {
                    "started_at": "2026-12-14 14:00:00", "ended_at": "2026-12-14 14:05:00",
                    "player_name": "WfB", "account_id": acct_b, "mode": "ranked",
                    "map": "奥林匹斯", "legend": "寻血猎犬", "placement": 4, "kills": 2, "damage": 600,
                })
            finally:
                conn.close()
            meta_a = recording_accounts.build_account_meta(acct_a, identity=id_a, player_name="WfA", db_name=db.name)
            meta_b = recording_accounts.build_account_meta(acct_b, identity=id_b, player_name="WfB", db_name=db.name)
            vid_a_path = month / "2026-12-14_130000_排位_恶灵.mp4"
            vid_b_path = month / "2026-12-14_140000_排位_恶灵.mp4"
            for vp, m_acct in ((vid_a_path, meta_a), (vid_b_path, meta_b)):
                vp.write_bytes(b"\x00" * 4096)
                vp.with_suffix(".json").write_text(json.dumps({
                    "version": 1, "video": vp.name, "started": "2026-12-14T13:00:00",
                    "duration": 120.0, "match": {"legend": "恶灵", "account": m_acct},
                    "events": [], "outages": [],
                }, ensure_ascii=False), encoding="utf-8")
            vid_a = f"2026-12/{vid_a_path.stem}"
            vid_b = f"2026-12/{vid_b_path.stem}"
            recording_accounts._clear_video_owner_cache()
            client.post("/account", data={"token": token, "account": str(acct_b), "next": "/recordings"}, headers=headers)
            with mock.patch.object(panel_recordings, "entries", side_effect=AssertionError("不应全目录扫描")), \
                    mock.patch.object(
                        recording_waveform, "get_waveform",
                        return_value={"ok": True, "step": 0.05, "duration": 120.0, "peaks": fake_peaks, "cached": False},
                    ) as get_wf_iso, \
                    mock.patch.object(recording_waveform, "cancel", return_value=True) as cancel_iso:
                r_other = client.get(f"/recordings/waveform?v={vid_a}&t={token}&request_id={request_id}", headers=headers)
                r_own = client.get(f"/recordings/waveform?v={vid_b}&t={token}&request_id={request_id}", headers=headers)
                r_cancel_other = client.post(
                    "/recordings/waveform/cancel",
                    data={"token": token, "v": vid_a, "request_id": request_id},
                    headers=headers,
                )
                r_cancel_own = client.post(
                    "/recordings/waveform/cancel",
                    data={"token": token, "v": vid_b, "request_id": request_id},
                    headers=headers,
                )
            out["面板集成：波形与取消接口遵循多账号可见性隔离（走单文件快路径）"] = (
                r_other.status_code == 404
                and r_own.status_code == 200
                and get_wf_iso.call_count == 1
                and get_wf_iso.call_args.args[0] == vid_b_path.resolve()
                and r_cancel_other.status_code == 204
                and r_cancel_own.status_code == 204
                and cancel_iso.call_args_list == [mock.call(vid_b_path.resolve(), request_id=request_id)]
            )
    finally:
        panel_app.app.config["DB"] = prev_db
    return out


def main():
    print("录像微调轨音频波形：流式归约、磁盘缓存、并发抢占、前端渲染与路由集成")
    with tempfile.TemporaryDirectory(prefix="evo-waveform-suite-") as td:
        tmp = Path(td)
        results = {}
        results.update(test_accumulator())
        results.update(test_cache_and_lru(tmp))
        results.update(test_concurrency_and_cancel(tmp))
        results.update(test_real_ffmpeg(tmp))
        results.update(test_frontend_js_and_templates())
        results.update(test_panel_integration(tmp))
    return report(results)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
