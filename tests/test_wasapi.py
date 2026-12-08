"""WASAPI 录音（code/wasapi_capture.py）：混音格式解析、float32 → 16 位、静音补零、WAV 头。

录制策略"Evo 自己录"（self_record.py）用的声音部分。真录要声卡，这里只测不依赖声卡的那几块：
- 混音格式是 WAVE_FORMAT_EXTENSIBLE(0xFFFE) 时按 SubFormat 判 float（不然 float32 被当 16 位写：时长翻倍、频率减半）
- float32 → 16 位 PCM：长度减半、超范围的削到正负满幅
- 静音补零（关键回归）："有数据 + 中间静音 1 秒 + 有数据"的假包序列，输出 WAV 的时长必须等于真实时间跨度。
  没有补零时同一串包只有 0.4 秒——这条防的就是"静音塌陷、音画不同步"
- WAV 头：RIFF/WAVE、PCM、16 位、声道和采样率、data 长度

运行：python tests/test_wasapi.py
"""

import struct
import sys
import tempfile
from pathlib import Path

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import wasapi_capture

RATE = 48000
CHANNELS = 2
TICK = wasapi_capture.QPC_UNITS  # 1 秒的 QPC 计数（100 纳秒为单位）


def float32_bytes(values):
    return struct.pack(f"<{len(values)}f", *values)


def pcm_frames(frames, value=0.25):
    """frames 帧立体声 float32（每帧两个声道）。"""
    return float32_bytes([value, value] * frames)


def extensible(fmt_tag, channels, rate, bits, sub):
    """自己拼一个 WAVEFORMATEXTENSIBLE。"""
    block = channels * bits // 8
    head = struct.pack("<HHIIHH", fmt_tag, channels, rate, rate * block, block, bits)
    return head + struct.pack("<HHI", 22, 0, 3) + sub  # cbSize=22、有效位数、声道掩码（左右前）、SubFormat


def format_checks():
    out = {}
    mix = wasapi_capture.parse_format(extensible(wasapi_capture.WAVE_FORMAT_EXTENSIBLE, 2, 48000, 32,
                                                 wasapi_capture.SUBTYPE_IEEE_FLOAT))
    out[f"WAVE_FORMAT_EXTENSIBLE + IEEE_FLOAT 认成 32 位 float（{mix.sample_rate} Hz，{mix.channels} 声道，"
        f"{mix.bits} 位）"] = (mix.is_float and mix.bits == 32 and mix.sample_rate == 48000 and mix.channels == 2
                              and mix.block_align == 8 and mix.format_tag == wasapi_capture.WAVE_FORMAT_EXTENSIBLE)
    pcm = wasapi_capture.parse_format(extensible(wasapi_capture.WAVE_FORMAT_EXTENSIBLE, 2, 44100, 16,
                                                 wasapi_capture.SUBTYPE_PCM))
    out["WAVE_FORMAT_EXTENSIBLE + PCM 认成整数（不是 float）"] = (not pcm.is_float and pcm.bits == 16
                                                                and pcm.sample_rate == 44100)
    plain = struct.pack("<HHIIHHH", wasapi_capture.WAVE_FORMAT_PCM, 1, 16000, 32000, 2, 16, 0)
    one = wasapi_capture.parse_format(plain)
    out["普通 WAVE_FORMAT_PCM（老设备）也认"] = (not one.is_float and one.channels == 1 and one.sample_rate == 16000)
    raw_float = struct.pack("<HHIIHHH", wasapi_capture.WAVE_FORMAT_IEEE_FLOAT, 2, 48000, 384000, 8, 32, 0)
    out["wFormatTag 直接写 float 的也认成 float"] = wasapi_capture.parse_format(raw_float).is_float
    bad = False
    try:
        wasapi_capture.parse_format(b"\x03\x00")
    except wasapi_capture.CaptureError:
        bad = True
    out["太短的格式抛 CaptureError（不猜）"] = bad
    return out


def convert_checks():
    out = {}
    fmt = wasapi_capture.MixFormat(sample_rate=RATE, channels=2, bits=32, is_float=True, block_align=8)
    data = float32_bytes([-1.0, 0.0, 0.5, 2.0, -2.0, 0.25])
    pcm = wasapi_capture.to_pcm16(data, fmt)
    values = struct.unpack("<6h", pcm)
    out[f"float32 → 16 位：长度减半（{len(data)} → {len(pcm)} 字节）、按 32767 满幅"] = (
        len(pcm) == len(data) // 2 and values[0] == -32767 and values[1] == 0
        and abs(values[2] - 16383) <= 1 and values[5] in (8191, 8192))
    out[f"超范围的削到满幅（2.0 → {values[3]}，-2.0 → {values[4]}）"] = (
        values[3] == 32767 and values[4] == -32768 or values[4] == -32767)
    int16 = wasapi_capture.MixFormat(sample_rate=RATE, channels=2, bits=16, is_float=False, block_align=4)
    raw = struct.pack("<4h", 1, 2, 3, 4)
    out["已经是 16 位的原样搬（不重复转换）"] = wasapi_capture.to_pcm16(raw, int16) == raw
    int32 = wasapi_capture.MixFormat(sample_rate=RATE, channels=2, bits=32, is_float=False, block_align=8)
    out["32 位整数右移 16 位变 16 位"] = struct.unpack("<2h", wasapi_capture.to_pcm16(
        struct.pack("<2i", 1 << 20, -1 << 20), int32)) == (16, -16)
    return out


def silence_checks(tmp):
    """关键回归：静音期没有包时按时间戳补零，输出时长等于真实时间跨度。"""
    out = {}
    fmt = wasapi_capture.MixFormat(sample_rate=RATE, channels=CHANNELS, bits=32, is_float=True, block_align=8)
    # 0.2 秒有数据 → 中间 1 秒静音（一个包都没有）→ 0.2 秒有数据
    packet = wasapi_capture.to_pcm16(pcm_frames(int(0.2 * RATE)), fmt)
    path = Path(tmp) / "silence.wav"
    wav = wasapi_capture.WavWriter(path, RATE, CHANNELS)
    writer = wasapi_capture.PcmWriter(wav, RATE)
    writer.feed(packet, 0)
    padded = writer.feed(packet, int(1.2 * TICK))
    wav.close()
    span = 1.2 + 0.2  # 从第一个包到第二个包结束的真实时间跨度
    seconds = wav.frames / RATE
    out[f"静音 1 秒补零：写进去 {wav.frames} 帧 = {seconds:.3f} 秒，等于真实跨度 {span:.2f} 秒（补了 {padded} 帧）"] = (
        abs(seconds - span) < 0.01 and abs(padded - RATE) <= 2)
    # 不补零会怎样（这条说明补零不是可选项）：同样的包直接写只有 0.4 秒
    raw = Path(tmp) / "nogap.wav"
    direct = wasapi_capture.WavWriter(raw, RATE, CHANNELS)
    direct.write(packet)
    direct.write(packet)
    direct.close()
    out[f"不补零的同一串包只有 {direct.frames / RATE:.2f} 秒（静音那段塌陷了）"] = (
        abs(direct.frames / RATE - 0.4) < 0.01 and direct.frames < wav.frames)
    # 收尾：整段都没有声音（一个包都没有）也要有真实长度
    quiet = Path(tmp) / "quiet.wav"
    wav2 = wasapi_capture.WavWriter(quiet, RATE, CHANNELS)
    writer2 = wasapi_capture.PcmWriter(wav2, RATE)
    writer2.qpc0 = 0
    writer2.finish(int(1.5 * TICK))
    wav2.close()
    out[f"整段没声音（一个包都没有）：收尾补到 1.5 秒（{wav2.frames} 帧）"] = abs(wav2.frames / RATE - 1.5) < 0.01
    # 设备睡过去了：一次补的静音封顶 MAX_PAD_SECONDS，不会补出一段假的长度
    wav3 = wasapi_capture.WavWriter(Path(tmp) / "jump.wav", RATE, CHANNELS)
    writer3 = wasapi_capture.PcmWriter(wav3, RATE)
    writer3.feed(packet, 0)
    writer3.feed(packet, int(30 * TICK))  # 中间"断了 30 秒"
    wav3.close()
    out[f"中间断了 30 秒：只补 {wasapi_capture.MAX_PAD_SECONDS:g} 秒，不补 30 秒（{wav3.frames / RATE:.2f} 秒）"] = (
        abs(wav3.frames / RATE - (0.4 + wasapi_capture.MAX_PAD_SECONDS)) < 0.02)
    return out


def wav_header_checks(tmp):
    out = {}
    fmt = wasapi_capture.MixFormat(sample_rate=RATE, channels=CHANNELS, bits=32, is_float=True, block_align=8)
    path = Path(tmp) / "header.wav"
    wav = wasapi_capture.WavWriter(path, RATE, CHANNELS)
    wav.write(wasapi_capture.to_pcm16(pcm_frames(RATE // 2), fmt))  # 0.5 秒
    wav.close()
    raw = path.read_bytes()
    riff, size, wave = struct.unpack("<4sI4s", raw[:12])
    fmt_chunk, fmt_size = struct.unpack("<4sI", raw[12:20])
    tag, channels, rate, byte_rate, block, bits = struct.unpack("<HHIIHH", raw[20:36])
    data_chunk, data_size = struct.unpack("<4sI", raw[36:44])
    out[f"WAV 头：RIFF/WAVE、PCM、{channels} 声道 {rate} Hz、{bits} 位（长 {len(raw)} 字节）"] = (
        riff == b"RIFF" and wave == b"WAVE" and size == len(raw) - 8 and fmt_chunk == b"fmt " and fmt_size == 16
        and tag == wasapi_capture.WAVE_FORMAT_PCM and channels == 2 and rate == RATE and bits == 16
        and byte_rate == RATE * channels * 2 and block == channels * 2)
    out[f"data 长度 = 帧数 × 4（{data_size} 字节 = 0.5 秒）"] = (
        data_chunk == b"data" and data_size == 24000 * 4 and len(raw) == 44 + data_size)
    import wave as wavemod  # 顺便用 Python 自己的 wave 模块读一遍（标准 16 位 PCM）
    with wavemod.open(str(path), "rb") as w:
        out["Python 的 wave 模块读得出来（48000 Hz、2 声道、0.5 秒）"] = (
            w.getframerate() == RATE and w.getnchannels() == 2 and w.getsampwidth() == 2
            and w.getnframes() == 24000)
    return out


def main():
    print("WASAPI 录音（混音格式、float32 → 16 位、静音补零、WAV 头）")
    checks = {}
    checks.update(format_checks())
    checks.update(convert_checks())
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        checks.update(silence_checks(tmp))
        checks.update(wav_header_checks(tmp))
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
