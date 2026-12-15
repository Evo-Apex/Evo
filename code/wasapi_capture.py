"""用 Windows 自己的录音接口（WASAPI）录声音，只用 ctypes，不加任何依赖（2026-12-09，录制策略"Evo 自己录"用）。

录制策略"Evo 自己录"（self_record.py，实验项）的画面由自带 ffmpeg 的 gfxcapture 抓，声音就是这里录：
系统声（loopback，录电脑上所有的声音）、麦克风，或者两路同时（各一个线程、各一套 IAudioClient）。
链路（都是 COM，vtable 直接调）：
CoCreateInstance(MMDeviceEnumerator) → GetDefaultAudioEndpoint(eRender/eCapture, eConsole)（设置里选了设备时 GetDevice）
→ Activate(IAudioClient) → GetMixFormat → Initialize(SHARED, LOOPBACK|EVENTCALLBACK) → SetEventHandle
→ GetService(IAudioCaptureClient) → Start → 循环 GetNextPacketSize / GetBuffer → Stop。
写的是 16 位 PCM 的 wav（混音格式一般是 48k 立体声 32 位 float，转成 16 位）。

三个坑（都实测踩到过，见 docs/录像.md「Evo 自己录」）：
1. 混音格式是 WAVE_FORMAT_EXTENSIBLE(0xFFFE)：必须看 SubFormat 才知道是不是 float。当成 16 位写，32 位 float 会被两两
   拼成 16 位，同样多的字节变成两倍时长、频率减半（实测 8.02 秒 440Hz 录成 16 秒 220Hz）
2. 静音时拿到 0 帧（GetNextPacketSize 一直是 0）：必须按 QPC 时间戳补零，不然静音那段时长塌陷、音画不同步
3. 每个采集线程自己 CoInitializeEx(APARTMENTTHREADED)，COM 对象不能跨线程用；系统声和麦克风是两套独立的 IAudioClient

用法：
    with wasapi_capture.Capture("sys.wav", loopback=True) as sys_track, \\
         wasapi_capture.Capture("mic.wav", loopback=False) as mic_track:
        ... 录到想停 ...
    # 或者 wasapi_capture.record("sys.wav", seconds=60)
    # 或者 wasapi_capture.record_both("sys.wav", "mic.wav", seconds=60)
"""

import ctypes
import struct
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

try:  # 项目本来就带 numpy：float32 → int16 用它快得多；没有也能跑（纯 Python 只慢一点）
    import numpy as np
except ImportError:  # pragma: no cover - 项目里一定有
    np = None

COINIT_APARTMENTTHREADED = 0x2
CLSCTX_ALL = 0x17
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR = 0x4
E_RENDER, E_CAPTURE, E_CONSOLE = 0, 1, 0  # 数据流方向（放音 / 录音）、角色
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_IEEE_FLOAT = 3
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
QPC_UNITS = 10_000_000  # QPC 时间戳的单位是 100 纳秒：一秒 1000 万个
BUFFER_SECONDS = 1.0  # 缓冲多长（事件回调模式，1 秒够用、延迟也不大）
MAX_PAD_SECONDS = 5.0  # 一次最多补这么长的静音（设备睡过去了之类，别补出一段假的长度）
WAIT_MS = 100
START_SECONDS = 5.0  # start() 等设备准备好的最长时间
STOP_SECONDS = 5.0  # stop() 等线程收尾的最长时间
OUT_BYTES = 2  # 写成 16 位 PCM：每样本 2 字节

# KSDATAFORMAT_SUBTYPE_PCM / KSDATAFORMAT_SUBTYPE_IEEE_FLOAT（WAVEFORMATEXTENSIBLE 的 SubFormat）
SUBTYPE_PCM = b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
SUBTYPE_IEEE_FLOAT = b"\x03\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"


class CaptureError(Exception):
    """录不到声音（没设备、被占用、格式不认识……），给玩家看的原因在 str(e) 里。"""


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class WAVEFORMATEXTENSIBLE(ctypes.Structure):
    _fields_ = [("Format", WAVEFORMATEX), ("Samples", wintypes.WORD), ("dwChannelMask", wintypes.DWORD),
                ("SubFormat", GUID)]


def _guid(text):
    parts = text.strip("{}").split("-")
    tail = bytes.fromhex(parts[3] + parts[4])
    return GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*tail))


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioClient = _guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")
IID_IAudioCaptureClient = _guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317")


def _method(ptr, index, restype, *argtypes):
    """COM 对象的第 index 个方法（vtable 前三个是 QueryInterface / AddRef / Release）：返回可调用的函数。
    调用时第一个参数还是对象指针本身，例如 _method(audio, 10, ctypes.c_long)(audio) 就是 IAudioClient::Start。"""
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    address = vtable[0][index]
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(address)


def _release(ptr):
    if ptr:
        _method(ptr, 2, wintypes.ULONG)(ptr)


def _ok(hr, doing):
    """HRESULT 是 32 位，失败时 ctypes 给负数；换成 0x… 写在异常里方便查。"""
    code = hr & 0xFFFFFFFF
    if code > 0x7FFFFFFF:
        raise CaptureError(f"{doing}失败（0x{code:08X}）")
    return hr


def _ole32():
    lib = ctypes.WinDLL("ole32")
    lib.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    lib.CoInitializeEx.restype = ctypes.c_long
    lib.CoUninitialize.argtypes = []
    lib.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    lib.CoCreateInstance.restype = ctypes.c_long
    lib.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    return lib


def _kernel32():
    lib = ctypes.WinDLL("kernel32")
    lib.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    lib.CreateEventW.restype = wintypes.HANDLE
    lib.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    lib.WaitForSingleObject.restype = wintypes.DWORD
    lib.CloseHandle.argtypes = [wintypes.HANDLE]
    lib.QueryPerformanceCounter.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
    lib.QueryPerformanceFrequency.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
    return lib


def qpc_now():
    """现在的 QPC 时刻（100 纳秒，和 WASAPI 给的包时间戳同一个钟）。"""
    k32 = _kernel32()
    count, freq = ctypes.c_longlong(), ctypes.c_longlong()
    if not k32.QueryPerformanceCounter(ctypes.byref(count)) or not k32.QueryPerformanceFrequency(ctypes.byref(freq)):
        return 0
    return int(count.value * QPC_UNITS / freq.value) if freq.value else 0


@dataclass(frozen=True)
class MixFormat:
    """Windows 给设备定的混音格式（共享模式只能按它的格式录）。"""
    sample_rate: int
    channels: int
    bits: int  # 每个样本（一个声道）多少位
    is_float: bool
    block_align: int  # 一帧（所有声道）多少字节
    format_tag: int = 0
    sub_format: bytes = b""

    @property
    def frame_bytes(self):
        return self.channels * OUT_BYTES


def parse_format(raw):
    """GetMixFormat 回来的一片字节 → MixFormat。WAVE_FORMAT_EXTENSIBLE 时按 SubFormat 判断是不是 float（坑 1）。"""
    if len(raw) < 18:
        raise CaptureError("声音设备给的格式读不出来（太短）")
    tag, channels, rate, _avg, align, bits, size = struct.unpack("<HHIIHHH", raw[:18])
    sub, is_float = b"", tag == WAVE_FORMAT_IEEE_FLOAT
    if tag == WAVE_FORMAT_EXTENSIBLE:
        if len(raw) < 40:
            raise CaptureError("声音设备给的格式读不出来（没有 SubFormat）")
        sub = bytes(raw[24:40])
        if sub == SUBTYPE_IEEE_FLOAT:
            is_float = True
        elif sub == SUBTYPE_PCM:
            is_float = False
        else:  # 不认识的子格式：按 wBitsPerSample 猜（32 位当 float，其余当整数）
            is_float = bits == 32
    if not rate or not channels or not bits:
        raise CaptureError(f"声音设备的格式不对（{rate} Hz，{channels} 声道，{bits} 位）")
    align = align or channels * bits // 8
    return MixFormat(sample_rate=rate, channels=channels, bits=bits, is_float=is_float, block_align=align,
                     format_tag=tag, sub_format=sub)


def to_pcm16(data, fmt):
    """设备给的原始字节（float32 / int16 / int32）→ 16 位 PCM（小端）。float32 当成 16 位写是坑 1 的后果。"""
    if not data:
        return b""
    if fmt.is_float:
        if fmt.bits != 32:
            raise CaptureError(f"还不认识 {fmt.bits} 位的 float 声音格式")
        if np is not None:
            pcm = np.frombuffer(data, dtype="<f4")
            return (np.clip(pcm, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        count = len(data) // 4
        values = struct.unpack(f"<{count}f", data[:count * 4])
        return struct.pack(f"<{count}h", *[int(max(-1.0, min(1.0, v)) * 32767) for v in values])
    if fmt.bits == 16:
        return bytes(data)
    if fmt.bits == 32:
        count = len(data) // 4
        values = struct.unpack(f"<{count}i", data[:count * 4])
        return struct.pack(f"<{count}h", *[v >> 16 for v in values])
    raise CaptureError(f"还不认识 {fmt.bits} 位的整数声音格式")


class WavWriter:
    """写 16 位 PCM 的 WAV（标准 44 字节头）。先写占位头，close() 时把长度填回去。"""

    HEADER = 44

    def __init__(self, path, sample_rate, channels):
        self.path, self.sample_rate, self.channels = Path(path), int(sample_rate), int(channels)
        self.frame_bytes = self.channels * OUT_BYTES
        self.frames = 0
        self._file = open(self.path, "wb")
        self._file.write(b"\0" * self.HEADER)

    def write(self, pcm):
        """写一段 16 位 PCM，返回写进去的帧数。"""
        if not pcm:
            return 0
        self._file.write(pcm)
        count = len(pcm) // self.frame_bytes
        self.frames += count
        return count

    def write_silence(self, frames):
        if frames > 0:
            return self.write(b"\0" * (int(frames) * self.frame_bytes))
        return 0

    def header(self):
        data = self.frames * self.frame_bytes
        return (b"RIFF" + struct.pack("<I", 36 + data) + b"WAVE"
                + b"fmt " + struct.pack("<IHHIIHH", 16, WAVE_FORMAT_PCM, self.channels, self.sample_rate,
                                        self.sample_rate * self.frame_bytes, self.frame_bytes, 16)
                + b"data" + struct.pack("<I", data))

    def close(self):
        """把长度写回头里、关文件。返回一共多少帧。"""
        if self._file.closed:
            return self.frames
        self._file.seek(0)
        self._file.write(self.header())
        self._file.close()
        return self.frames

    @property
    def seconds(self):
        return self.frames / self.sample_rate if self.sample_rate else 0.0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class PcmWriter:
    """按时间戳一包一包写 PCM，中间没有包的那一段补零（坑 2）。

    WASAPI 在静音时可能一个包都不给（GetNextPacketSize 一直是 0）。只按数据写，静音那段就没了：时长塌陷、
    后面的话往前挤（实测静音的 1 秒整段不见）。这里按每包自带的 QPC 时间戳算"到现在应该已经有多少帧"，
    差多少补多少静音，包的时间戳也就对齐了。"""

    def __init__(self, wav, sample_rate, qpc0=None, max_pad=MAX_PAD_SECONDS):
        self.wav, self.sample_rate = wav, int(sample_rate or wav.sample_rate)
        self.qpc0, self.max_pad = qpc0, float(max_pad)
        self.padded = 0

    def frames_at(self, qpc):
        """从 qpc0 到 qpc 这段时间对应多少帧。"""
        if self.qpc0 is None:
            self.qpc0 = qpc
            return 0
        return int(round((qpc - self.qpc0) * self.sample_rate / QPC_UNITS))

    def feed(self, pcm, qpc=None):
        """写一包。qpc：这一包第一个样本的 QPC 时间戳（100 纳秒）；没有就只按数据写。返回补了多少帧静音。"""
        pad = 0
        if qpc is not None:
            pad = self.frames_at(qpc) - self.wav.frames
            if pad > 0:
                limit = int(self.max_pad * self.sample_rate)
                if pad > limit:  # 设备睡过去了、流断过：补到上限，重新对齐（别补出一段假的长度）
                    pad = limit
                    self.qpc0 = qpc - int(round(self.wav.frames * QPC_UNITS / self.sample_rate))
            else:  # 时间戳倒退、包重叠：不补
                pad = 0
            if pad:
                self.wav.write_silence(pad)
                self.padded += pad
        self.wav.write(pcm)
        return pad

    def finish(self, qpc=None):
        """收尾：按收尾时刻把最后一段静音补上（整段都没声音时也能得到完整长度）。返回补了多少帧。"""
        if qpc is None:
            return 0
        pad = self.frames_at(qpc) - self.wav.frames
        if pad <= 0:
            return 0
        pad = min(pad, int(self.max_pad * self.sample_rate))
        self.wav.write_silence(pad)
        self.padded += pad
        return pad


class Capture:
    """录一路声音：loopback=True 录系统声（电脑上所有的声音），False 录麦克风。
    start() 起线程、等设备真的开始录（最多 START_SECONDS 秒）；stop() 停下、等文件写完；也可以当上下文管理器用。
    两路同时录 = 两个 Capture（各自一个线程、一套 COM 对象，坑 3）。device：设备 ID（obs_engine.playback_devices /
    microphones 给的那种），"" = Windows 默认。seconds：录这么久就自己停（None = 一直录到 stop()）。"""

    def __init__(self, path, loopback=True, device="", seconds=None, log=print, wait_ms=WAIT_MS):
        self.path = Path(path)
        self.loopback = bool(loopback)
        self.device = str(device or "")
        self.seconds = seconds
        self.log = log or (lambda text: None)
        self.wait_ms = int(wait_ms)
        self.state = "idle"  # idle → starting → recording → stopped / error
        self.error = None
        self.frames = 0
        self.rate = 0
        self.channels = 0
        self.padded = 0
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None

    @property
    def seconds_recorded(self):
        return self.frames / self.rate if self.rate else 0.0

    @property
    def track(self):
        return "system" if self.loopback else "mic"

    def start(self):
        """起线程，等设备真的开始录。录不了抛 CaptureError（原因在 str(e) 里）。"""
        if self._thread is not None:
            raise CaptureError("这一路声音已经在录了")
        self.state = "starting"
        self._thread = threading.Thread(target=self._run, name=f"WASAPI 录{self.track}", daemon=True)
        self._thread.start()
        if not self._ready.wait(START_SECONDS):
            self.stop()
            raise CaptureError(f"{START_SECONDS:g} 秒内没开始录声音（设备没响应）")
        if self.state == "error":
            raise CaptureError(self.error or "录不了声音")
        return self

    def stop(self):
        """让它停下、等线程收尾（最多 STOP_SECONDS 秒），返回录了多少秒。已经停了也行。"""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(STOP_SECONDS)
        return self.seconds_recorded

    def wait(self, timeout=None):
        """等这一路自己停下（seconds 到了、或者出错），返回 state。"""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return self.state

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    # ---------- 线程里 ----------

    def _run(self):
        ole32 = _ole32()
        hresult = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        com = hresult in (0, 1)  # S_OK / S_FALSE（这个线程已经初始化过）都算成
        try:
            if not com:
                raise CaptureError(f"初始化 COM 失败（0x{hresult & 0xFFFFFFFF:08X}）")
            self._record(ole32)
            self.state = "stopped"
        except CaptureError as e:
            self.error, self.state = str(e), "error"
            self.log(f"录音：{self.track} 录不了（{e}）")
        except Exception as e:  # 兜底：不认识的错也别把记录程序带崩
            self.error, self.state = f"{type(e).__name__}: {e}", "error"
            self.log(f"录音：{self.track} 录不了（{self.error}）")
        finally:
            self._ready.set()
            if com:
                ole32.CoUninitialize()

    def _record(self, ole32):
        k32 = _kernel32()
        enumerator = endpoint = audio = capture = event = None
        wav = writer = None
        started = False
        try:
            enumerator = self._enumerator(ole32)
            endpoint = self._endpoint(enumerator)
            audio = self._activate(endpoint)
            fmt_ptr, fmt = self._mix_format(audio)
            try:
                self.rate, self.channels = fmt.sample_rate, fmt.channels
                self._init(audio, fmt_ptr)
            finally:
                ole32.CoTaskMemFree(fmt_ptr)
            event = k32.CreateEventW(None, False, False, None)
            if not event:
                raise CaptureError("建不了事件（CreateEvent 失败）")
            _ok(_method(audio, 13, ctypes.c_long, wintypes.HANDLE)(audio, event), "给声音设备设事件")
            capture = self._capture_client(audio)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            wav = WavWriter(self.path, fmt.sample_rate, fmt.channels)
            writer = PcmWriter(wav, fmt.sample_rate, qpc0=qpc_now())  # 一个包都不来时也从这一刻算起（静音也要有长度）
            _ok(_method(audio, 10, ctypes.c_long)(audio), "开始录音")
            started = True
            self.state = "recording"
            self._ready.set()
            self._loop(k32, capture, event, fmt, writer)
        finally:
            if started:
                try:
                    _method(audio, 11, ctypes.c_long)(audio)  # Stop 要在这个线程里调（坑 3）
                except Exception:
                    pass
            if wav is not None:
                wav.close()
                self.frames = wav.frames
                self.padded = writer.padded if writer is not None else 0
            for item in (capture, audio, endpoint, enumerator):
                _release(item)
            if event:
                k32.CloseHandle(event)

    def _loop(self, k32, capture, event, fmt, writer):
        deadline = time.monotonic() + self.seconds if self.seconds else None
        while not self._stop.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                break
            if k32.WaitForSingleObject(event, self.wait_ms) != 0:
                continue  # 超时：静音时可能一个包都没有（坑 2），接着等
            self._drain(capture, fmt, writer)
        self._drain(capture, fmt, writer)  # 收尾：停下之前还在缓冲里的写完
        writer.finish(qpc_now())  # 整段都没声音时也补到真实长度

    def _drain(self, capture, fmt, writer):
        size = wintypes.UINT()
        while True:
            _ok(_method(capture, 5, ctypes.c_long, ctypes.POINTER(wintypes.UINT))(capture, ctypes.byref(size)),
                "问还有没有声音数据")
            if not size.value:
                return
            data = ctypes.c_void_p()
            frames, flags = wintypes.UINT(), wintypes.DWORD()
            device_pos, packet_qpc = ctypes.c_ulonglong(), ctypes.c_ulonglong()
            _ok(_method(capture, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p),
                        ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.DWORD),
                        ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong))(
                capture, ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), ctypes.byref(device_pos),
                ctypes.byref(packet_qpc)), "取声音数据")
            try:
                count = int(frames.value)
                stamp = None if flags.value & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR else int(packet_qpc.value)
                if flags.value & AUDCLNT_BUFFERFLAGS_SILENT:  # 设备说这段是静音：不用转，直接写零
                    pcm = b"\0" * (count * fmt.frame_bytes)
                else:
                    raw = ctypes.string_at(data, count * fmt.block_align) if data.value and count else b""
                    pcm = to_pcm16(raw, fmt)
                writer.feed(pcm, stamp)
            finally:
                _method(capture, 4, ctypes.c_long, wintypes.UINT)(capture, frames.value)  # ReleaseBuffer

    # ---------- COM 对象 ----------

    def _enumerator(self, ole32):
        ptr = ctypes.c_void_p()
        _ok(ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                                   ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(ptr)),
            "打开 Windows 的声音设备列表")
        return ptr

    def _endpoint(self, enumerator):
        ptr = ctypes.c_void_p()
        if self.device:
            hr = _method(enumerator, 5, ctypes.c_long, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p))(
                enumerator, self.device, ctypes.byref(ptr))
            if hr < 0:  # 设置里选的设备拔了、不在：退回 Windows 默认的（日志里说一句）
                self.log(f"录音：设置里选的{self.track}设备现在没连着，改录 Windows 默认的")
                ptr = ctypes.c_void_p()
        if not ptr:
            flow = E_RENDER if self.loopback else E_CAPTURE
            _ok(_method(enumerator, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                enumerator, flow, E_CONSOLE, ctypes.byref(ptr)),
                "找 Windows 默认的" + ("播放" if self.loopback else "麦克风") + "设备")
        return ptr

    def _activate(self, endpoint):
        ptr = ctypes.c_void_p()
        _ok(_method(endpoint, 3, ctypes.c_long, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p))(endpoint, ctypes.byref(IID_IAudioClient), CLSCTX_ALL, None,
                                                     ctypes.byref(ptr)),
            "打开声音设备")
        return ptr

    def _mix_format(self, audio):
        """GetMixFormat → (指针, MixFormat)。指针用完要 CoTaskMemFree。"""
        fmt = ctypes.c_void_p()
        _ok(_method(audio, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(audio, ctypes.byref(fmt)),
            "读声音设备的格式")
        if not fmt.value:
            raise CaptureError("读不到声音设备的格式")
        size = struct.unpack("<H", ctypes.string_at(fmt, 18)[16:18])[0]
        raw = ctypes.string_at(fmt, 18 + size)
        return fmt, parse_format(raw)

    def _init(self, audio, fmt_ptr):
        flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK
        if self.loopback:
            flags |= AUDCLNT_STREAMFLAGS_LOOPBACK
        _ok(_method(audio, 3, ctypes.c_long, ctypes.c_int, wintypes.DWORD, ctypes.c_longlong, ctypes.c_longlong,
                    ctypes.c_void_p, ctypes.c_void_p)(
            audio, AUDCLNT_SHAREMODE_SHARED, flags, int(BUFFER_SECONDS * QPC_UNITS), 0, fmt_ptr, None),
            "按系统给的格式打开声音设备")

    def _capture_client(self, audio):
        ptr = ctypes.c_void_p()
        _ok(_method(audio, 14, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
            audio, ctypes.byref(IID_IAudioCaptureClient), ctypes.byref(ptr)), "取录音接口")
        return ptr


def record(path, seconds=None, loopback=True, device="", stop=None, log=print):
    """录一路声音到 path（16 位 PCM wav），录完返回多少秒。seconds：录这么久；stop：一个 threading.Event，置位就停。
    录不了抛 CaptureError。"""
    capture = Capture(path, loopback=loopback, device=device, seconds=seconds, log=log)
    capture.start()
    try:
        if stop is not None:
            while not stop.is_set() and capture.state == "recording":
                time.sleep(0.1)
        else:
            capture.wait()
    finally:
        capture.stop()
    if capture.state == "error" and not capture.frames:
        raise CaptureError(capture.error or "录不到声音")
    return capture.seconds_recorded


def record_both(system_path, mic_path=None, seconds=None, stop=None, device="", mic_device="", log=print):
    """系统声 + 麦克风同时录（两路各一个线程、各一套 IAudioClient），返回 {"system": 秒数或 None, "mic": 秒数或 None}。
    一路录不了不影响另一路（self_record 靠这个降级）；两路都录不了才抛 CaptureError。"""
    tracks = [Capture(system_path, loopback=True, device=device, seconds=seconds, log=log)]
    if mic_path:
        tracks.append(Capture(mic_path, loopback=False, device=mic_device, seconds=seconds, log=log))
    started = []
    for capture in tracks:
        try:
            capture.start()
            started.append(capture)
        except CaptureError as e:
            capture.error = capture.error or str(e)
    if not started:
        raise CaptureError(tracks[0].error or "录不到声音")
    try:
        if stop is not None:
            while not stop.is_set() and any(c.state == "recording" for c in started):
                time.sleep(0.1)
        else:
            for capture in started:
                capture.wait()
    finally:
        for capture in tracks:
            capture.stop()
    return {"system": tracks[0].seconds_recorded if tracks[0].state != "error" else None,
            "mic": tracks[1].seconds_recorded if len(tracks) > 1 and tracks[1].state != "error" else None}
