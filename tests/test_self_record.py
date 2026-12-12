"""录制策略“Evo 自己录”（code/self_record.py）：命令拼得对、编码器回退、音频降级、产物命名。

画面用假 ffmpeg（mock recorder.run_ffmpeg + 假的 Popen 结果），声音用假采集，不碰真屏幕和真声卡：
- 采画面的命令：gfxcapture 的 monitor_idx / max_framerate / width / height / resize_mode=scale_aspect、-an、
  编码器、码率、关键帧间隔（config 的 keyframe_seconds）
- 要录多大：1080p / 720p / 选了“原生”也最多 1920×1080（原生 2560×1440 直接喂 AMF 会失败）
- 编码器回退顺序：h264_amf → h264_nvenc → h264_qsv；先试直接喂，不行再试把画面读回内存；一个都行抛
  RecordingUnavailable 且不留坏文件
- 音频降级：采不到声音就只留画面，日志写“声音没采到，录像只有画面”，这一局照常存
- 合成：amix normalize=0（不然音量减半）、-c:v copy、aac 192k、按麦克风音量加 volume；没有声音就只搬画面
- 产物命名跟内置 OBS 一样：录像文件夹/年-月/年-月-日_时时分秒[_模式_传奇].mp4，旁边 .json

运行：python tests/test_self_record.py
"""

import dataclasses
import io
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import recorder
import self_record
import wasapi_capture


class FakeProc:
    """假的 ffmpeg 进程（采画面那个）。"""

    def __init__(self):
        self.stdin = io.BytesIO()
        self.alive = True
        self.killed = False

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        self.alive = False
        return 0

    def kill(self):
        self.alive = False
        self.killed = True


class FakeCapture:
    """假的一路声音：start() 可能失败（测降级），stop() 写一个 wav 回来。"""

    fail = None  # 设成字符串就一开始就失败

    def __init__(self, path, loopback=True, device="", seconds=None, log=print, wait_ms=100):
        self.path, self.loopback, self.device = Path(path), loopback, device
        self.log = log
        self.track = "system" if loopback else "mic"
        self.state = "idle"

    def start(self):
        if self.fail:
            raise wasapi_capture.CaptureError(self.fail)
        self.state = "recording"
        return self

    def stop(self):
        if self.state != "recording":
            return 0.0
        self.state = "stopped"
        with wasapi_capture.WavWriter(self.path, 48000, 2) as wav:  # 44 字节头 + 一点数据
            wav.write(b"\0" * 48000 * 4)
        return 12.0


class FakeAudio:
    """假的 wasapi_capture 模块（只有 Capture）。"""

    Capture = FakeCapture


def options(**kw):
    return dataclasses.replace(recorder.Options(), **kw)


def make(tmp, **kw):
    """建一个“自己录”，探测和起 ffmpeg 都换成假的（记录调用顺序）。"""
    rec = self_record.SelfRecording(kw.pop("ffmpeg", "ffmpeg.exe"), kw.pop("options", options()), tmp,
                                    log=kw.pop("log", lambda text: None), rules=kw.pop("rules", recorder.load_rules()),
                                    monitor=kw.pop("monitor", (1920, 1080)), capture_module=kw.pop("audio", FakeAudio),
                                    grow=0.01, **kw)
    rec.probed, rec.launched, rec.runs = [], [], []
    return rec


def fake_launch(rec, ok=lambda args, path: True):
    def launch(args, path):
        rec.launched.append(args)
        if not ok(args, path):
            return False
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"\0" * 2048)  # 假装 ffmpeg 已经在写了
        rec.proc = FakeProc()
        return True
    return launch


def fake_run(rec, mux_ok=True):
    def run(ffmpeg, args, timeout=30, cwd=None):
        rec.runs.append(list(args))
        if mux_ok and args and str(args[-1]).endswith(".mp4") and "-i" in args:
            Path(args[-1]).parent.mkdir(parents=True, exist_ok=True)
            Path(args[-1]).write_bytes(b"\0" * 4096)  # 假装合成好了
        return 0, ""
    return run


def args_of(calls, needle):
    return [a for a in calls if needle in " ".join(str(x) for x in a)]


def command_checks():
    out = {}
    rules = recorder.load_rules()
    args = self_record.capture_args("ffmpeg.exe", "h264_amf", (1920, 1080), 60, 5598, 120, None, "video.mp4")
    line = " ".join(args)
    out[f"采画面的命令用 gfxcapture，缩放走它自己的 width/height/resize_mode（{len(args)} 个参数）"] = (
        "-f lavfi" in line and "gfxcapture=monitor_idx=0:max_framerate=60:width=1920:height=1080"
        ":resize_mode=scale_aspect" in line and " -vf " not in line)
    out["编码器 h264_amf 优先，CBR、码率、关键帧间隔都带上，-an（声音不交给 ffmpeg）"] = (
        "h264_amf" in args and "-rc" in args and "cbr" in args and "5598k" in args and "-g" in args
        and args[args.index("-g") + 1] == "120" and "-an" in args and "video.mp4" == args[-1])
    readback = self_record.capture_args("ffmpeg.exe", "h264_nvenc", (1920, 1080), 30, 2000, 60,
                                        "hwdownload,format=bgra", "v.mp4")
    out["没打补丁的 ffmpeg：把画面读回内存（-vf hwdownload,format=bgra）"] = (
        readback[readback.index("-vf") + 1] == "hwdownload,format=bgra" and "h264_nvenc" in readback)
    out[f"要录多大：1080p = 1920×1080，720p = {self_record.capture_size(options(size='720p'), rules)}"] = (
        self_record.capture_size(options(size="1080p"), rules, (2560, 1440)) == (1920, 1080)
        and self_record.capture_size(options(size="720p"), rules, (2560, 1440)) == (1280, 720))
    out[f"选了“原生”也最多 1920×1080（2560×1440 → {self_record.capture_size(options(size='native'), rules, (2560, 1440))}）"] = (
        self_record.capture_size(options(size="native"), rules, (2560, 1440)) == (1920, 1080)
        and self_record.capture_size(options(size="native"), rules, (1920, 1200))[0] == 1728)  # 16:10 按比例缩
    out["编码器顺序：amf → nvenc → qsv（config 里没有也用这三个）"] = (
        self_record.ENCODERS == ("h264_amf", "h264_nvenc", "h264_qsv"))
    return out


def fallback_checks(tmp):
    out = {}
    rules = recorder.load_rules()
    # 1. amf 探测不过：直接用 nvenc
    rec = make(tmp / "a", rules=rules)
    rec.probe = lambda encoder: rec.probed.append(encoder) or encoder != "h264_amf"
    rec.launch = fake_launch(rec)
    rec.start()
    out[f"amf 用不了就换 nvenc：探测顺序 {rec.probed}，起的是 {[a[a.index('-c:v') + 1] for a in rec.launched]}"] = (
        rec.probed == ["h264_amf", "h264_nvenc"] and len(rec.launched) == 1
        and rec.launched[0][rec.launched[0].index("-c:v") + 1] == "h264_nvenc" and rec.readback is None)
    # 2. amf 探测过、直接喂起不来：先试把画面读回内存
    rec2 = make(tmp / "b", rules=rules)
    rec2.probe = lambda encoder: True
    rec2.launch = fake_launch(rec2, ok=lambda args, path: "hwdownload" in " ".join(args))
    rec2.start()
    out[f"amf 直接喂起不来 → 同一个编码器再试读回内存（起了 {len(rec2.launched)} 次，readback={rec2.readback!r}）"] = (
        len(rec2.launched) == 2 and "-vf" not in " ".join(rec2.launched[0])
        and rec2.readback == "hwdownload,format=bgra"
        and rec2.launched[1][rec2.launched[1].index("-c:v") + 1] == "h264_amf")
    # 3. 一条都不行：抛 RecordingUnavailable、不留文件
    rec3 = make(tmp / "c", rules=rules, audio=None)
    rec3.probe = lambda encoder: rec3.probed.append(encoder) or True
    rec3.launch = lambda args, path: rec3.launched.append(args) or False
    rec3.capture_module = None
    failed = None
    try:
        rec3.start()
    except recorder.RecordingUnavailable as e:
        failed = str(e)
    left = list((tmp / "c").rglob("*.mp4")) if (tmp / "c").exists() else []
    out[f"一个编码器都不行：报错不写坏文件（{failed}）"] = (
        failed is not None and "编码器" in failed and left == []
        and len(rec3.launched) == len(self_record.ENCODERS) * len(self_record.VARIANTS))
    out["每次都先探测（探测不过的不起 ffmpeg）"] = (
        rec3.probed == list(self_record.ENCODERS) and len(rec3.launched) == 6)
    return out


def audio_checks(tmp):
    out = {}
    rules = recorder.load_rules()
    # 系统声 + 麦克风都录到：amix inputs=2、normalize=0
    both = make(tmp / "both", rules=rules, options=options(mic=True))
    both.probe = lambda encoder: True
    both.launch = fake_launch(both)
    with mock.patch("recorder.run_ffmpeg", fake_run(both)):
        both.start()
        video = both.finish({"mode": "排位", "legend": "Wraith"})
    mux = args_of(both.runs, "amix")[-1]
    graph = mux[mux.index("-filter_complex") + 1]
    out[f"两路声音：amix inputs=2、normalize=0、-c:v copy、aac 192k（{graph}）"] = (
        graph == "[1:a][2:a]amix=inputs=2:normalize=0[a]"
        and "-c:v" in mux and mux[mux.index("-c:v") + 1] == "copy"
        and mux[mux.index("-b:a") + 1] == "192k" and "-shortest" in mux and video is not None)
    meta = both.meta({"mode": "排位"}, video, ["system", "mic"]) if video else {}
    out["两路声音记进 .json（audio.tracks = system、mic，engine = self）"] = (
        (meta.get("audio") or {}).get("tracks") == ["system", "mic"] and meta["options"]["engine"] == "self"
        and meta["encoder"] == "h264_amf")
    # 麦克风音量不是 100：给麦克风那一路上 volume
    quiet = make(tmp / "quiet", rules=rules, options=options(mic=True, mic_volume=150))
    quiet.probe = lambda encoder: True
    quiet.launch = fake_launch(quiet)
    with mock.patch("recorder.run_ffmpeg", fake_run(quiet)):
        quiet.start()
        quiet.finish({})
    qmux = args_of(quiet.runs, "amix")[-1]
    out[f"麦克风音量 150%：多一路 volume=1.50（{qmux[qmux.index('-filter_complex') + 1]}）"] = (
        "volume=1.50" in qmux[qmux.index("-filter_complex") + 1]
        and "amix=inputs=2:normalize=0[a]" in qmux[qmux.index("-filter_complex") + 1])
    # 系统声也采不到：降级成只有画面，日志说清楚，这一局照常存
    FakeCapture.fail = "没有声音设备"
    logs = []
    mute = make(tmp / "mute", rules=rules, options=options(), log=logs.append)
    mute.probe = lambda encoder: True
    mute.launch = fake_launch(mute)
    with mock.patch("recorder.run_ffmpeg", fake_run(mute)):
        mute.start()
        saved = mute.finish({})
    FakeCapture.fail = None
    muxed = [r for r in mute.runs if "-map" in r][-1]  # 合成那条（后面还有截缩略图的一条）
    out[f"没有声音时只搬画面（-map 0:v、-c copy、不加 aac），照常存（{saved.name if saved else None}）"] = (
        saved is not None and any("声音没采到，录像只有画面" in line for line in logs)
        and "-filter_complex" not in " ".join(muxed) and muxed[muxed.index("-map") + 1] == "0:v"
        and "-c:a" not in muxed and "copy" in muxed)
    return out


def naming_checks(tmp):
    out = {}
    rules = recorder.load_rules()
    rec = make(tmp / "name", rules=rules)
    rec.probe = lambda encoder: True
    rec.launch = fake_launch(rec)
    rec.started = datetime(2026, 12, 9, 15, 4, 5)
    with mock.patch("recorder.run_ffmpeg", fake_run(rec)):
        rec.start()
        rec.started = datetime(2026, 12, 9, 15, 4, 5)
        video = rec.finish({"mode": "排位", "legend": "恶灵"})
    out[f"产物命名跟内置 OBS 一样：年-月/年-月-日_时时分秒_模式_传奇.mp4（{video.name if video else None}）"] = (
        video is not None and video.parent.name == "2026-12" and video.name == "2026-12-09_150405_排位_恶灵.mp4")
    out["旁边有 .json（隐藏）、临时文件夹清掉了"] = (
        video is not None and video.with_suffix(".json").is_file() and recorder.is_hidden(video.with_suffix(".json"))
        and not (tmp / "name" / self_record.TEMP_DIR_NAME).exists())
    # 没有模式、传奇（认不出来）：名字就是 时间.mp4，不带下划线尾巴
    plain = make(tmp / "plain", rules=rules)
    plain.probe = lambda encoder: True
    plain.launch = fake_launch(plain)
    with mock.patch("recorder.run_ffmpeg", fake_run(plain)):
        plain.start()
        plain.started = datetime(2026, 12, 9, 15, 4, 5)
        bare = plain.finish({})
    out[f"模式、传奇都认不出来时名字不带尾巴（{bare.name if bare else None}）"] = (
        bare is not None and bare.name == "2026-12-09_150405.mp4")
    # abort：这一段不要了，文件删掉
    rec2 = make(tmp / "abort", rules=rules)
    rec2.probe = lambda encoder: True
    rec2.launch = fake_launch(rec2)
    rec2.start()
    rec2.abort()
    left = list((tmp / "abort").rglob("*.mp4")) + list((tmp / "abort").rglob("*.wav"))
    out["靶场不要这一段：abort 删掉视频、声音（不留文件）"] = (
        left == [] and rec2.proc is None and not (tmp / "abort" / self_record.TEMP_DIR_NAME).exists())
    return out


def main():
    print("自己录（命令、编码器回退、音频降级、命名）")
    checks = {}
    checks.update(command_checks())
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        checks.update(fallback_checks(tmp))
        checks.update(audio_checks(tmp))
        checks.update(naming_checks(tmp))
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
