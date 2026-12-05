"""录像共用的部分（code/recorder.py）、剪高光（highlights.py）、接进记录程序（match_recording.py）、作业对象（process_info）。

录一局本身在 test_obs_engine（内置 OBS）、test_obs（玩家自己的 OBS）。0.7.6 以前 Evo 自己用 ffmpeg 录（录 3 秒、断了重开、
声音对齐、B 帧、检测编码器、AV1 分段）的那几组，2026-11-30 换成内置 OBS 时和代码一起删了。
- 算码率、设置（画质、声音、自定义码率）、起文件名、超过上限删最旧的（快速剪辑的不删；_ 开头的临时文件夹不算录像）：不用 ffmpeg
- 接进记录程序（match_recording.py）：开关默认关；一局开始开录、事件（倒地、被扶起、成盒、被复活、冠军、击倒对手、击杀）、
  右上角变了的时刻、结束再录 3 秒、同一局不重开、靶场不留、录不了只说一次
- 剪高光（highlights.py）：默认勾哪些、前后几秒，算片段（重叠的合成一段、开头挪到关键帧），按事件起名；
  用 ffmpeg 合成一段像内置 OBS 录的测试录像（显卡编码、B 帧、每 2 秒一个关键帧、第 5 秒嘀一声）再剪：关键帧读得对、
  片段开头是关键帧、画面和原片逐帧一样、时长对、声音对得上；快速剪辑；只录高光切完删整局，没有勾了的事件、切不成时整局留着；
  记录程序里只录高光等击杀读完才剪，整局录像不剪
- 找窗口：按进程号找到一个测试窗口（不打开那个进程）
- 作业对象：开 ffmpeg 的程序被强行结束，ffmpeg 也跟着退
要 ffmpeg（找法见 recorder.find_ffmpeg）和显卡硬件编码器（合成测试录像用）；没有就只跑不用的那些。

运行：python tests/test_recorder.py
"""

import os
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import process_info
import recorder

# 合成测试录像用的显卡编码器（按 N 卡、A 卡、Intel 试，用第一个编得了的），和内置 OBS 录的一样开 B 帧、每 2 秒一个关键帧
TEST_ENCODERS = {"h264": ["h264_nvenc", "h264_amf", "h264_qsv"], "av1": ["av1_nvenc", "av1_amf", "av1_qsv"]}
# 每个厂家多加的：B 帧（和 config 的 b_frames 一样）；N 卡强制的关键帧要做成 IDR（不然 MP4 里不算关键帧，剪高光找不到）
B_FRAMES = {"nvenc": ["-bf", "3", "-b_ref_mode", "middle", "-forced-idr", "1"], "amf": ["-bf", "2"], "qsv": []}


def tone_wav(path, seconds, beep_at, rate=48000):
    """写一段立体声 WAV：静音，第 beep_at 秒开始嘀 0.1 秒（1 kHz）。"""
    frames = bytearray()
    for i in range(int(seconds * rate)):
        t = i / rate
        v = int(8000 * math.sin(2 * math.pi * 1000 * t)) if beep_at <= t < beep_at + 0.1 else 0
        frames += struct.pack("<hh", v, v)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def pure_checks(tmp):
    out = {}
    rules = recorder.load_rules()
    out["码率：2560×1440 60 帧 H.264 高画质约 22 Mbps，1080p 约 12 Mbps，AV1 打六折"] = (
        round(recorder.bitrate(rules, 2560, 1440, 60, "h264", "best") / 1e6) == 22
        and round(recorder.bitrate(rules, 1920, 1080, 60, "h264", "best") / 1e6) == 12
        and round(recorder.bitrate(rules, 1920, 1080, 60, "h264", "standard") / 1e5) == 56
        and recorder.bitrate(rules, 1920, 1080, 60, "av1", "best") == int(1920 * 1080 * 60 * 0.1 * 0.6))
    default = recorder.options_from({}, rules)
    old = recorder.options_from({"recording_quality": "low", "recording_size": "4k", "recording_fps": "144",
                                 "recording_codec": "h265"}, rules)
    kept = recorder.options_from({"recording_quality": "small", "recording_size": "720p", "recording_fps": "30"}, rules)
    high_fps = recorder.options_from({"recording_fps": "120"}, rules)
    sound = recorder.options_from({"recording_audio_source": "system", "recording_mic": True}, rules)
    bad_sound = recorder.options_from({"recording_audio_source": "everything", "recording_mic": "yes"}, rules)
    out["声音设置：默认只录 Apex、不录麦克风；选了电脑上所有的声音、麦克风照用；乱填的用默认"] = (
        (default.audio_source, default.mic) == ("game", False) and (sound.audio_source, sound.mic) == ("system", True)
        and (bad_sound.audio_source, bad_sound.mic) == ("game", False))
    out["画质设置：默认 1080p 60 帧标准；以前的、乱填的那一档用默认；设过的照用（支持 120 帧，帧数存成字符串也认）"] = (
        (default.size, default.fps, default.quality, default.codec) == ("1080p", 60, "standard", "h264")
        and (old.size, old.fps, old.quality, old.codec) == ("1080p", 60, "standard", "h264")
        and (kept.size, kept.fps, kept.quality) == ("720p", 30, "small")
        and high_fps.fps == 120 and recorder.bitrate(rules, 1920, 1080, 120, "h264", "standard")
        == recorder.bitrate(rules, 1920, 1080, 60, "h264", "standard") * 2)
    custom = recorder.options_from({"recording_quality": "custom", "recording_kbps": "100000"}, rules)
    odd = recorder.options_from({"recording_quality": "custom", "recording_kbps": 12345}, rules)
    out["自定义码率（2026-11-28）：选了几 kbps 就按几录，不管分辨率、帧数、编码格式；能选 2000 到 100000；"
        "没选过、不在能选的里面的用默认 12000"] = (
        (custom.quality, custom.kbps) == ("custom", 100000) and (odd.quality, odd.kbps) == ("custom", 12000)
        and default.kbps == 12000 and rules["custom_kbps"][0] == 2000 and rules["custom_kbps"][-1] == 100000
        and recorder.bitrate(rules, 2560, 1440, 60, "h264", "custom", 100000) == 100_000_000
        and recorder.bitrate(rules, 1280, 720, 30, "av1", "custom", 2000) == 2_000_000
        and recorder.bitrate(rules, 1920, 1080, 60, "h264", "custom") == 12_000_000)
    out["文件名：去掉 Windows 文件名里不能有的字符"] = recorder.safe_name('排位/恶灵: "R-301"') == "排位_恶灵_R-301"
    lib = tmp / "lib"
    for i, size in enumerate([300, 200, 100]):  # 最旧的最大
        month = lib / "2026-11"
        month.mkdir(parents=True, exist_ok=True)
        video = month / f"v{i}.mp4"
        video.write_bytes(b"\0" * size)
        video.with_suffix(".json").write_text("{}", encoding="utf-8")
        video.with_suffix(".jpg").write_bytes(b"jpg")  # 缩略图
        t = time.time() - 1000 + i * 10
        import os
        os.utime(video, (t, t))
    removed = recorder.enforce_limit(lib, 350, log=lambda *_: None)
    out["超过上限：从最旧的删起，MP4 和 .json、.jpg 一起删，删到不超过就停"] = (
        [p.name for p in removed] == ["v0.mp4"] and not (lib / "2026-11" / "v0.json").exists()
        and not (lib / "2026-11" / "v0.jpg").exists() and (lib / "2026-11" / "v1.mp4").exists()
        and (lib / "2026-11" / "v1.jpg").exists())
    # 快速剪辑（2026-11-26 用户定的：剪辑的不自动删）：最旧的是一个剪辑，跳过它，删下一个整局；剪辑照样算进已用的空间
    lib = tmp / "lib-keep"
    month = lib / "2026-11"
    month.mkdir(parents=True)
    for i, (name, size, meta) in enumerate([("a_剪辑1", 300, {"highlight": {"of": "a.mp4", "kind": "edit"}}), ("a", 200, {}),
                                            ("a_击杀1", 100, {"highlight": {"of": "a.mp4", "kind": "kill"}}), ("b", 100, {})]):
        video = month / f"{name}.mp4"
        video.write_bytes(b"\0" * size)
        video.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
        t = time.time() - 1000 + i * 10
        os.utime(video, (t, t))
    removed = recorder.enforce_limit(lib, 450, log=lambda *_: None)
    out[f"超过上限：玩家自己剪的（快速剪辑）不删，算进已用的空间，删下一个最旧的（删了 {[p.name for p in removed]}）"] = (
        [p.name for p in removed] == ["a.mp4", "a_击杀1.mp4"] and (month / "a_剪辑1.mp4").exists() and (month / "b.mp4").exists()
        and recorder.kept(month / "a_剪辑1.mp4") and not recorder.kept(month / "b.mp4"))
    # 内置 OBS 正在录的（_recording_obs）、以前没拼完的分段（_recording）不是录像：不列、不算进上限、不删
    lib = tmp / "lib-temp"
    for folder, name, size in (("2026-11", "old", 100), ("_recording_obs", "2026-11-30 21-00-00", 500), ("_recording", "x", 500)):
        video = lib / folder / f"{name}.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"\0" * size)
    listed = sorted(p.parent.name for p in recorder.video_files(lib))
    removed = recorder.enforce_limit(lib, 150, log=lambda *_: None)
    out[f"_ 开头的临时文件夹（内置 OBS 正在录的）不是录像：不列（{listed}）、不算进上限、不删"] = (
        listed == ["2026-11"] and removed == [] and (lib / "_recording_obs" / "2026-11-30 21-00-00.mp4").exists())
    return out


def beep_time(ffmpeg, path):
    """MP4 里声音第一次响的时刻（秒）。"""
    r = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-map", "0:a", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                       capture_output=True)
    data = r.stdout
    for i in range(0, len(data) - 1, 2):
        if abs(struct.unpack_from("<h", data, i)[0]) > 2000:
            return i / 2 / 48000
    return None


def make_test_video(ffmpeg, folder, codec="h264", seconds=9.0, beep_at=5.0):
    """合成一段像内置 OBS 录的测试录像，放在 folder\\2026-11\\：testsrc2 640×360 60 帧，显卡编码、B 帧、每 2 秒一个关键帧，
    第 beep_at 秒嘀一声（AAC），+faststart（和内置 OBS 录完转 MP4 时一样）；旁边的 .json 照内置 OBS 写（倒地 1.6 秒、击杀 5.6 秒）。
    这台电脑编不了这种格式返回 None。"""
    month = Path(folder).resolve() / "2026-11"  # 真录的录像路径都是完整的（内置 OBS 先把保存位置 resolve）
    month.mkdir(parents=True, exist_ok=True)
    wav = Path(folder) / "beep.wav"
    tone_wav(wav, seconds, beep_at)
    video = month / "2026-11-30_120000_排位_恶灵.mp4"
    for encoder in TEST_ENCODERS[codec]:
        family = encoder.rsplit("_", 1)[1]
        code, _ = recorder.run_ffmpeg(ffmpeg, [
            "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=60:d={seconds}", "-i", str(wav),
            "-c:v", encoder, "-b:v", "6M", "-g", "120", "-force_key_frames", "expr:gte(t,n_forced*2)", *B_FRAMES[family],
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(video)], timeout=120)
        if code == 0 and video.exists():
            break
    else:
        return None
    meta = {"version": 1, "video": video.name, "started": "2026-11-30T12:00:00", "match": {"mode": "排位", "legend": "恶灵"},
            "first_frame": 0.0, "events": [{"t": 1.6, "kind": "knock"}, {"t": 5.6, "kind": "kill", "kills": 1}],
            "outages": [], "hud_changes": [], "options": {"source": "window", "engine": "obs"}, "encoder": encoder,
            "duration": round(recorder.mp4_duration(video) or 0, 2), "audio": {"tracks": ["game"]}, "obs": {"embedded": True}}
    video.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return video


# 记录程序一开始会在后台探内置 OBS 的编码器、开录后收拾上次没录完的（obs_engine）：测试里换成什么都不做的
QUIET_ENGINE = type("QuietEngine", (), {"warm_up": staticmethod(lambda log=print, **k: None),
                                        "look_at_gpus": staticmethod(lambda log=print, **k: False),
                                        "recover_leftovers": staticmethod(lambda *a, **k: [])})()


class FakeInMatch:
    """InMatchWatcher 里 match_recording 要看的那几项。"""

    def __init__(self):
        self.started, self.active, self.done, self.state, self.tops, self.legend = None, False, False, None, [], None
        self.saw_start = False  # 这一局看到了开局画面（InMatchWatcher 看到开局画面就设上；step 里照着做）
        self.own_view = False
        self.hud = type("H", (), {"legends": type("L", (), {"name": staticmethod(lambda k: {7: "恶灵"}.get(k))})()})()

    @property
    def pending(self):
        return self.started is not None and not self.done


class FakeRecording:
    made = []

    def __init__(self, ffmpeg, options, out_dir, log=None, rules=None):
        self.options, self.out_dir, self.events, self.hud_changes, self.polls = options, out_dir, [], 0, 0
        self.finished = None
        self.aborted = False
        self.fail = FakeRecording.fail
        FakeRecording.made.append(self)

    def start(self, pid):
        if self.fail:
            raise recorder.RecordingUnavailable(self.fail)
        self.pid = pid

    def mark(self, kind, **info):
        self.events.append({"kind": kind, **info})
        return self.events[-1]

    def hud_change(self):
        self.hud_changes += 1

    def poll(self):
        self.polls += 1

    def since_t0(self):
        return time.monotonic()

    def finish(self, info):
        self.finished = info
        return None

    def abort(self):
        self.aborted = True


def match_checks(tmp):
    import match_recording
    out = {}
    clock = [0.0]
    settings = {}
    logs = []

    def make():
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=tmp,
                                             factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 4321,
                                             engine=QUIET_ENGINE)

    def step(m, screen, im, seconds=0.3):
        clock[0] += seconds
        if screen == "match_start":  # 和 InMatchWatcher 一样（它先看这一张）：这一局看到了开局画面
            im.saw_start = True
        m.update(screen, im)

    # 开关关着：开局画面、自己的界面都不录
    m, im = make(), FakeInMatch()
    step(m, "match_start", im)
    im.started, im.active, im.state = 1, True, "存活"
    step(m, None, im)
    out["开关关着（默认）：一局开始、对局中都不录"] = FakeRecording.made == []

    # 开着：一整局
    settings.update({"recording_enabled": True, "recording_size": "1080p", "recording_start": "select"})
    m, im = make(), FakeInMatch()
    step(m, "match_start", im)
    step(m, "match_start", im)  # 开局横幅还在
    im.started, im.active, im.state, im.legend = 1, True, "存活", 7
    step(m, None, im)
    rec = FakeRecording.made[0] if FakeRecording.made else None
    for state in ("倒地", "存活", "成盒", "存活"):
        im.state = state
        step(m, None, im)
    im.tops = ["a"]
    step(m, None, im)
    step(m, None, im)  # 右上角没变
    im.tops = ["a", "b"]
    step(m, None, im)
    step(m, "champion", im)
    step(m, "champion", im)
    im.done, im.active = True, False
    step(m, "summary", im)
    still = rec is not None and rec.finished is None
    step(m, "summary", im, seconds=3.5)  # 结束以后再录 3 秒
    m.close()
    out["开着：看到开局画面就开录（只开一次，横幅还在也不重开），设置里的分辨率带过去、录 Apex 的声音"] = (
        len(FakeRecording.made) == 1 and rec.options.size == "1080p" and rec.pid == 4321)
    out["事件：倒地、被扶起、成盒、被复活、冠军（冠军只记一次）"] = rec is not None and [e["kind"] for e in rec.events] == [
        "knocked", "revived", "dead", "respawned", "champion"]
    out["右上角变了才记时刻（没变不记）"] = rec is not None and rec.hud_changes == 2
    out["一局结束再录 3 秒才停，拼 MP4 时带上传奇（文件名用）；对局中按时看 ffmpeg"] = (
        still and rec.finished == {"legend": "恶灵"} and rec.polls >= 2)
    step(m, None, im)  # 同一局结束以后：不再开录
    out["同一局结束以后不重开"] = len(FakeRecording.made) == 1
    im2 = FakeInMatch()  # 下一局：开局画面（InMatchWatcher 已经清空）
    step(m, "match_start", im2)
    out["下一局开局：再开录"] = len(FakeRecording.made) == 2
    m.close()

    # 靶场：没有开局画面，看到自己的界面也先录着；回到大厅时开局画面、结算画面都没看到：不留（不拼 MP4，停下删掉；2026-11-30）
    m, im = make(), FakeInMatch()
    im.started, im.active, im.state = 5, True, "存活"
    step(m, None, im)
    began = len(FakeRecording.made) == 1
    shooting = FakeRecording.made[0] if began else None
    for _ in range(5):
        step(m, None, im)
    im.done, im.active = True, False
    step(m, "lobby", im)
    step(m, "lobby", im, seconds=3.5)
    for w in m.workers:
        w.join(5)
    said = [line for line in logs if "多半是靶场" in line]
    out[f"靶场（没有开局画面）：看到自己的界面先录着；回到大厅时开局画面、结算画面都没看到：不拼 MP4、删掉，日志里说（{said}）"] = (
        began and shooting.finished is None and shooting.aborted and len(said) == 1)
    m.close()

    # Evo 中途才打开（没看到开局画面），这一局打到结算画面：照常留着
    m, im = make(), FakeInMatch()
    im.started, im.active, im.state = 6, True, "存活"
    step(m, None, im)
    step(m, None, im)
    im.done, im.active = True, False
    step(m, "squad_out", im)
    step(m, "squad_out", im, seconds=recorder.load_rules()["tail_seconds"] + 0.5)
    joined = FakeRecording.made[0] if FakeRecording.made else None
    out["中途才开始录（没看到开局画面）、打到了结算画面：是正式的一局，照常拼 MP4"] = (
        joined is not None and joined.finished is not None and not joined.aborted)
    m.close()

    # 靶场里直接排进了一局（没回大厅）：靶场那段到此为止、不留，这一局从开局画面重新开录
    m, im = make(), FakeInMatch()
    im.started, im.active, im.state = 7, True, "存活"
    step(m, None, im)
    im.started, im.active, im.state = None, False, None  # InMatchWatcher 看到开局画面：新的一局，清空
    step(m, "match_start", im)
    step(m, "match_start", im)  # 横幅还在
    im.started, im.active, im.state = 8, True, "存活"
    step(m, None, im)
    im.done, im.active = True, False
    step(m, "summary", im)
    step(m, "summary", im, seconds=3.5)
    made = list(FakeRecording.made)
    out[f"靶场里直接排进一局：靶场那段不留，这一局从开局画面重新开录、照常拼 MP4（开了 {len(made)} 段）"] = (
        len(made) == 2 and made[0].aborted and made[0].finished is None
        and made[1].finished is not None and not made[1].aborted)
    m.close()

    # 击杀：kill_events（击杀数只会变多，读错的不标）、add_events（写进 .json，换成 MP4 里的位置）
    ke = match_recording.kill_events
    out["找击杀：击杀数变大才算，读不出的跳过，一下子多两个记两个"] = ke(
        [(1, 0), (2, None), (3, 1), (4, 1), (5, 3), (6, 3)]) == [(3, 1, 1), (5, 3, 2)]
    out["找击杀：读错的不标（紧接着下一块比它小、一下子多出太多）"] = ke(
        [(1, 0), (2, 7), (3, 1), (4, 1), (5, 40), (6, 2)], max_jump=5) == [(3, 1, 1), (6, 2, 1)]
    sidecar = tmp / "kills.json"
    sidecar.write_text(json.dumps({"first_frame": 0.5, "events": [{"t": 10.0, "kind": "knock"}]}), encoding="utf-8")
    ok = match_recording.add_events(tmp / "kills.mp4", [{"t": 12.5, "kind": "kill", "kills": 1, "count": 1},
                                                       {"t": 8.5, "kind": "kill", "kills": 2, "count": 1}])
    events = json.loads(sidecar.read_text(encoding="utf-8"))["events"]
    out["找击杀：写进录像旁边的 .json，时刻换成 MP4 里的位置（减掉第一帧），按时间排好"] = ok and [
        (e["kind"], e["t"]) for e in events] == [("kill", 8.0), ("knock", 10.0), ("kill", 12.0)]

    # 击杀、助攻：对局中那两格有一格变了才存，回到大厅读，读完写进 .json
    m, im = make(), FakeInMatch()
    cells = {"a": np.zeros((28, 26), np.uint8), "b": np.full((28, 26), 255, np.uint8)}
    plan = []  # 每一帧：(击杀那一格, 助攻那一格, 读出来的击杀数, 助攻数)
    im.hud.kp_snip = lambda frame: plan[0]
    im.hud.kp_cells = lambda snip: {"kills": None if snip[0] is None else cells[snip[0]],
                                    "assists": None if snip[1] is None else cells[snip[1]]}
    im.hud.read_kp = lambda snip: {"kills": snip[2], "assists": snip[3]}
    im.hud.knock, im.hud.cfg = (lambda frame: None), {}
    step(m, "match_start", im)
    im.started, im.active, im.state = 8, True, "存活"
    rec = FakeRecording.made[-1]
    frames = [(None, None, 0, 0), ("a", "a", 0, 0), ("a", "a", 0, 0), ("b", "a", 1, 0), ("b", "a", 1, 0),
              ("b", "b", 1, 1), ("a", "b", 2, 1)]  # 第 4 帧击杀、第 6 帧助攻、第 7 帧又一个击杀
    for n, item in enumerate(frames):
        plan[:] = [item]
        im.tops = list(im.tops) + [n]  # InMatchWatcher 存了新的一块右上角
        clock[0] += 0.3
        m.update(None, im, frame="截图")
    stored = len(m.kp_snips)
    video = tmp / "lib-kill" / "match.mp4"
    video.parent.mkdir(exist_ok=True)
    video.write_bytes(b"0")
    video.with_suffix(".json").write_text(json.dumps({"first_frame": 0.0, "events": []}), encoding="utf-8")
    rec.finish = lambda info: video
    im.done, im.active = True, False
    step(m, "summary", im)
    step(m, "summary", im, seconds=3.5)
    for w in m.workers:
        w.join(5)
    before = json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))["events"]
    for _ in range(3):
        step(m, "lobby", im)
    events = json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))["events"]
    kills = [e for e in events if e["kind"] == "kill"]
    assists = [e for e in events if e["kind"] == "assist"]
    out[f"击杀、助攻：对局中那两格有一格变了才存（存了 {stored} 块），结算画面上不读，回到大厅读完写进 .json（{events}）"] = (
        stored == 4 and before == [] and [(e["kills"], e["count"]) for e in kills] == [(1, 1), (2, 1)]
        and [(e["assists"], e["count"]) for e in assists] == [(1, 1)]
        and not m.pending and any("标上了 2 次击杀、1 次助攻" in line for line in logs))
    m.close()

    # 击倒对手：中间那一行的"击倒"（hud.knock 给的位置）；左边有"助攻，"的是助攻击倒（hud.knock_assist）
    m, im = make(), FakeInMatch()
    script, assists = [], []
    im.hud.knock = lambda frame: script.pop(0) if script else None
    im.hud.knock_assist = lambda frame, x: assists.pop(0) if assists else False
    im.hud.cfg = {"knock": {"rearm_seconds": 0.6, "moved": 20}}
    step(m, "match_start", im)
    im.started, im.active, im.state = 7, True, "存活"
    rec = FakeRecording.made[0]
    # 每一帧：("击倒"的位置, 左边有没有"助攻，")。第 1 行自己击倒；第 2 行一出现就是助攻；第 3 行（挪了）第二帧才看出是助攻
    seen = [(None, False), (299, False), (299, False), (300, False), (299, False), (None, False), (None, False),
            (None, False), (330, True), (330, True), (None, False), (None, False), (None, False),
            (352, False), (352, True), (None, False)]
    for x, assist in seen:
        script.append(x)
        if x is not None:
            assists.append(assist)
        clock[0] += 0.3
        m.update(None, im, frame="一张截图")
    clock[0] += 0.3
    m.update("summary", im, frame="结算画面")  # 不在对局中的画面不看
    kinds = [e["kind"] for e in rec.events if e["kind"] in ("knock", "assist_knock")]
    out[f"击倒对手：同一行显示着只算一次，隔一会儿又出现算下一次；左边有'助攻，'记助攻击倒，第二帧才看出来也改过来（{kinds}）"] = (
        kinds == ["knock", "assist_knock", "assist_knock"])
    m.close()

    # 录不了：一局最多试两次（横幅、看到自己的界面），日志里只说一次，下一局再试
    m = make()
    FakeRecording.fail = "这台电脑上没有能用的显卡硬件编码器"
    im = FakeInMatch()
    for _ in range(5):
        step(m, "match_start", im)  # 横幅在屏幕上好几秒
    im.started, im.active, im.state = 9, True, "存活"
    for _ in range(3):
        step(m, None, im)
    first_match = len(FakeRecording.made)
    im.done, im.active = True, False
    step(m, "lobby", im)
    for _ in range(3):
        step(m, "match_start", FakeInMatch())
    said = [line for line in logs if "录不了" in line]
    out[f"录不了：一局最多试两次（横幅一次、看到自己的界面一次，试了 {first_match} 次），日志里说一次原因，下一局开始时再试"] = (
        first_match == 2 and len(said) == 1 and len(FakeRecording.made) == 3)

    # 一直认不出自己界面的玩家（反馈版 #15：InMatchWatcher 的 started 一直是 None、done 不会变），打完不回大厅直接排下一局：
    # 以前录完第一局，"这一局的横幅试过了"只在大厅里清掉，第二局起一局都不录
    m = make()
    im = FakeInMatch()
    for n in range(3):
        im.saw_start = False
        for _ in range(3):
            step(m, "match_start", im)  # 横幅在屏幕上好几秒
        for _ in range(5):
            step(m, None, im)  # 对局中：自己的界面认不出
        step(m, "eliminated", im)
        if n == 0:
            step(m, "eliminated", im, seconds=3.5)  # 收尾的几秒都在淘汰画面上：录完以后下一张就是下一局的横幅
        else:
            step(m, "summary", im, seconds=3.5)
            step(m, "summary", im)
    made = [rec.finished is not None for rec in FakeRecording.made]
    out[f"认不出自己界面、打完直接排下一局（不回大厅）：每一局的横幅都开录、都录完（{made}）"] = made == [True, True, True]
    m.close()

    # 从哪里开始录：跳伞时（默认，2026-12-01 用户要的）——开局画面不开录，认出左下角你的传奇才开录
    settings.pop("recording_start")
    m, im = make(), FakeInMatch()
    for _ in range(4):
        step(m, "match_start", im)  # 开局画面在屏幕上好几秒（选传奇……）
    on_banner = len(FakeRecording.made)
    for _ in range(3):
        step(m, None, im)  # 运输船上：左下角还没认出来
    before_hud = len(FakeRecording.made)
    im.started, im.active, im.state = 21, True, "存活"
    step(m, None, im)  # 认出左下角你的传奇
    out["跳伞时（默认）：开局画面那几秒不开录，左下角认出来之前也不开录，认出来马上开录"] = (
        on_banner == 0 and before_hud == 0 and len(FakeRecording.made) == 1 and m.rec is FakeRecording.made[0])
    im.done, im.active = True, False
    step(m, "summary", im)
    step(m, "summary", im, seconds=3.5)
    m.close()

    # 跳伞时、左下角一直认不出（像 #15 那位）：开局画面以后 2 分钟照样开录，日志里说一句；只兜底一次
    logs.clear()
    m, im = make(), FakeInMatch()
    step(m, "match_start", im)
    step(m, None, im, seconds=60)
    early = len(FakeRecording.made)
    step(m, None, im, seconds=61)  # 开局画面以后 121 秒
    late = len(FakeRecording.made)
    said = [line for line in logs if "还没认出左下角" in line]
    out[f"跳伞时、左下角一直认不出：开局画面以后 1 分钟还不录，过了 2 分钟照样开录，日志里说一句（{said}）"] = (
        early == 0 and late == 1 and len(said) == 1 and "120 秒" in said[0])
    step(m, "eliminated", im)  # 认不出左下角的玩家 InMatchWatcher 的 done 不会变，只看得到淘汰画面
    step(m, "eliminated", im, seconds=3.5)
    step(m, "match_start", im)  # 下一局（没回大厅）：照样等左下角、到时候兜底
    step(m, None, im, seconds=125)
    out["兜底录完一局以后，下一局（没回大厅）照样等左下角、到时候兜底开录"] = len(FakeRecording.made) == 2
    m.close()

    # 跳伞时、录像关着：开局画面、兜底都不开录
    settings["recording_enabled"] = False
    m, im = make(), FakeInMatch()
    step(m, "match_start", im)
    step(m, None, im, seconds=130)
    im.started, im.active = 22, True
    step(m, None, im)
    out["跳伞时、录像关着：开局画面、2 分钟兜底、认出左下角都不开录"] = FakeRecording.made == []
    settings["recording_enabled"] = True
    return out


def mode_filter_checks(tmp):
    """录哪些模式（2026-12-04 网友 PR #39 加的，比如只录排位）：开局横幅读到没勾的模式不开录；选传奇时开录的、录的途中才认出来的
    停下删掉；认不出模式的（横幅没读出来、混战等、中途才打开没看到横幅）照常录（2026-12-05 维护者定的）；没设过全录。"""
    import match_recording
    out = {}
    clock = [0.0]
    settings = {"recording_enabled": True}
    logs = []
    banner = [None]  # 开局横幅读到的模式（PostMatch.info 的 mode）

    def make(with_mode=True):
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=tmp,
                                             factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 4321,
                                             engine=QUIET_ENGINE, mode=(lambda: banner[0]) if with_mode else None)

    def step(m, screen, im, seconds=0.3):
        clock[0] += seconds
        if screen == "match_start":
            im.saw_start = True
        m.update(screen, im)

    def play(m, im, mode, legend_at=21):
        """一局：开局画面（第二张起横幅读出了模式）、认出左下角、打到结算画面。"""
        banner[0] = None
        step(m, "match_start", im)
        banner[0] = mode
        for _ in range(3):
            step(m, "match_start", im)
        step(m, None, im)
        im.started, im.active, im.state = legend_at, True, "存活"
        for _ in range(3):
            step(m, None, im)
        im.done, im.active = True, False
        step(m, "summary", im)
        step(m, "summary", im, seconds=3.5)
        for w in m.workers:
            w.join(5)

    out["没设过：全都勾上（和以前一样全录）；不认得的值不算；认不出的（其他）总算勾上"] = (
        recorder.wanted_modes({}) == {"ranked", "pubs", "wildcard", "other"}
        and recorder.wanted_modes({"recording_modes": ["ranked", "外星"]}) == {"ranked", "other"}
        and recorder.wanted_modes({"recording_modes": ["ranked", "other"]}) == {"ranked", "other"}
        and recorder.wanted_modes({"recording_modes": None}) == {"ranked", "pubs", "wildcard", "other"})

    # 没设过：匹配也录
    m, im = make(), FakeInMatch()
    play(m, im, "pubs")
    out["没设过：匹配局照样录"] = len(FakeRecording.made) == 1 and FakeRecording.made[0].finished is not None
    m.close()

    # 只录排位、跳伞时（默认）开录：匹配局不开录，日志说一次；排位局照常录
    settings["recording_modes"] = ["ranked"]
    logs.clear()
    m, im = make(), FakeInMatch()
    play(m, im, "pubs")
    said = [line for line in logs if "设置里没勾" in line]
    skipped = FakeRecording.made == []
    im = FakeInMatch()
    play(m, im, "ranked", legend_at=22)
    out[f"只录排位、跳伞时开录：匹配局不开录、日志说一次（{said}）；下一局排位照常录"] = (
        skipped and len(said) == 1 and "匹配" in said[0] and "不录" in said[0]
        and len(FakeRecording.made) == 1 and FakeRecording.made[0].finished is not None)
    m.close()

    # 只录排位、选传奇时开录：开局画面那一张就开录（横幅还没读），下一张读出是匹配：停下、删掉；认出左下角也不再开录
    settings["recording_start"] = "select"
    logs.clear()
    m, im = make(), FakeInMatch()
    banner[0] = "ranked"  # 手上还是上一局（排位）的模式：开局画面那一张不看
    step(m, "match_start", im)
    began = len(FakeRecording.made) == 1
    banner[0] = "pubs"
    step(m, "match_start", im)
    first = FakeRecording.made[0] if began else None
    for _ in range(2):
        step(m, "match_start", im)
    im.started, im.active, im.state = 23, True, "存活"
    for _ in range(3):
        step(m, None, im)
    for w in m.workers:
        w.join(5)
    said = [line for line in logs if "设置里没勾" in line]
    out[f"选传奇时开录：开局画面那一张先录着，读出是匹配就停下删掉（不拼 MP4），认出左下角也不再开录，日志说一次（{said}）"] = (
        began and first.aborted and first.finished is None and len(FakeRecording.made) == 1 and m.rec is None
        and len(said) == 1 and "删掉" in said[0])
    m.close()

    # 选传奇时、排位：读出是勾了的模式以后不再看（下一局的横幅不算到这一局头上）
    m, im = make(), FakeInMatch()
    banner[0] = None
    step(m, "match_start", im)
    banner[0] = "ranked"
    step(m, "match_start", im)
    im.started, im.active, im.state = 24, True, "存活"
    step(m, None, im)
    banner[0] = "pubs"
    step(m, None, im)
    kept = FakeRecording.made[0] if FakeRecording.made else None
    out["选传奇时、排位：认出是勾了的模式以后不再看，后来变了也不删"] = (
        kept is not None and not kept.aborted and m.rec is kept and m.mode_ok)
    m.close()
    settings.pop("recording_start")

    # 看到了横幅、读不出是哪种（横幅没读出来、混战等）：不知道，只勾排位也照常录完、拼 MP4（2026-12-05 维护者定的：读不出来的正常录）
    logs.clear()
    m, im = make(), FakeInMatch()
    play(m, im, None)
    said = [line for line in logs if "设置里没勾" in line]
    unread = FakeRecording.made[0] if FakeRecording.made else None
    out[f"看到横幅、读不出模式（混战等）：只勾排位也照常录完，不当作其他删掉（{said or '日志没说不录'}）"] = (
        unread is not None and unread.finished is not None and not unread.aborted and not said)
    m.close()

    # 认出混合横幅时，战绩读取器可能还留着上一局的模式。
    m, im = make(), FakeInMatch()
    banner[0] = "pubs"
    m.update(None, im, opening=("团队死斗", "counter"))
    im.started, im.active, im.own_view = 25, True, True
    m.update(None, im)
    current = m.rec
    m.close()
    out["只勾排位时，已确认的混合模式正常录制，不受上一局匹配影响"] = (
        current is not None and current.finished is not None and not current.aborted)

    # Evo 中途才打开（没看到横幅）：不知道是什么模式，照样录；后来认出外卡圆标（没勾外卡）：停下、删掉
    banner[0] = None
    m, im = make(), FakeInMatch()
    im.started, im.active, im.state = 25, True, "存活"
    step(m, None, im)
    step(m, None, im)
    unknown_kept = len(FakeRecording.made) == 1 and m.rec is FakeRecording.made[0]
    im.VOTES, im.badge_votes, im.badge_mode = 3, 3, "wildcard"
    step(m, None, im)
    for w in m.workers:
        w.join(5)
    gone = FakeRecording.made[0] if FakeRecording.made else None
    out["中途才打开（没看到横幅）：不知道模式，照样录；后来认出外卡圆标（没勾外卡）：停下删掉"] = (
        unknown_kept and gone.aborted and m.rec is None)
    m.close()

    # 中途才打开、没有圆标：一直不知道，照常录完、拼 MP4
    m, im = make(), FakeInMatch()
    im.started, im.active, im.state = 26, True, "存活"
    step(m, None, im)
    im.done, im.active = True, False
    step(m, "squad_out", im)
    step(m, "squad_out", im, seconds=3.5)
    joined = FakeRecording.made[0] if FakeRecording.made else None
    out["中途才打开、一直认不出模式：照常录完、拼 MP4（宁可多录）"] = (
        joined is not None and joined.finished is not None and not joined.aborted)
    m.close()

    # 没给横幅读数（mode=None，不知道横幅读到什么）：不算其他，照样录
    m, im = make(with_mode=False), FakeInMatch()
    play(m, im, None)
    out["没给横幅读数（mode=None）：看到横幅也不算其他，照样录"] = (
        len(FakeRecording.made) == 1 and FakeRecording.made[0].finished is not None)
    m.close()

    return out


def highlight_checks():
    """剪高光（highlights.py）不用 ffmpeg 的部分：设置、算片段、起名字。"""
    import highlights
    out = {}
    rules = recorder.load_rules()
    default = highlights.choices({}, rules)
    on = [k for k, c in default.items() if c["on"]]
    out[f"高光的默认：勾上击杀、击倒、助攻击倒、冠军、自己倒地、成盒（{on}），秒数照 Outplayed（击杀前 30 后 10、被复活前 9 后 20）"] = (
        sorted(on) == sorted(["kill", "knock", "assist_knock", "champion", "knocked", "dead"])
        and list(default) == ["kill", "knock", "assist_knock", "assist", "champion", "knocked", "revived", "respawned", "dead"]
        and (default["kill"]["before"], default["kill"]["after"]) == (30, 10)
        and (default["respawned"]["before"], default["respawned"]["after"]) == (9, 20)
        and (default["dead"]["before"], default["dead"]["after"]) == (10, 5))
    mine = highlights.choices({"recording_highlights": {"kill": {"on": False, "before": 5, "after": 999},
                                                        "dead": {"on": "yes", "before": True}, "bogus": {"on": True}}}, rules)
    out["玩家改过的用玩家的；超出 0–60 秒、不是数、不是真假的用默认；不认得的事件不要"] = (
        mine["kill"] == {"on": False, "before": 5, "after": 10} and mine["dead"] == default["dead"] and "bogus" not in mine)
    out["录制模式：默认整局录像，设成只录高光才是只录高光，不认得的当整局"] = (
        highlights.mode({}) == "full" and highlights.mode({"recording_mode": "highlights"}) == "highlights"
        and highlights.mode({"recording_mode": "其他"}) == "full")

    events = [{"t": 10, "kind": "knock"}, {"t": 25, "kind": "kill"}, {"t": 26, "kind": "assist"}, {"t": 40, "kind": "knock"},
              {"t": 100, "kind": "dead"}]
    segs = highlights.plan(events, 104, default)
    out[f"算片段：每个勾了的事件前后几秒，重叠的合成一段，不超出录像，没勾的（助攻）不算（{[(s['start'], s['end']) for s in segs]}）"] = (
        [(s["start"], s["end"]) for s in segs] == [(0.0, 50), (90, 104.0)]
        and [[e["kind"] for e in s["hits"]] for s in segs] == [["knock", "kill", "knock"], ["dead"]])
    keys = [float(k) for k in range(0, 120, 2)]
    snapped = highlights.plan([{"t": 50.7, "kind": "kill"}, {"t": 85.5, "kind": "knock"}], 104, default, keys)
    out[f"开头挪到前面最近的关键帧（击杀 50.7 秒前 30 秒 → 20.7 → 20、击倒 85.5 前 20 → 65.5 → 64；{[(s['start'], s['end']) for s in snapped]}）"] = (
        [(s["start"], s["end"]) for s in snapped] == [(20.0, 60.7), (64.0, 95.5)])
    touching = highlights.plan([{"t": 20, "kind": "dead"}, {"t": 35, "kind": "dead"}], 100, default)
    out["刚好接上的两段（前一段到 25 秒、后一段从 25 秒）也合成一段"] = [(s["start"], s["end"]) for s in touching] == [(10, 40)]
    out["一个勾了的事件都没有：没有片段"] = highlights.plan([{"t": 5, "kind": "assist"}], 60, default) == []
    named = highlights.names([{"hits": [{"kind": "knock"}, {"kind": "kill"}]}, {"hits": [{"kind": "knock"}]},
                              {"hits": [{"kind": "kill"}, {"kind": "champion"}]}, {"hits": [{"kind": "kill"}]}])
    out[f"片段按里面最要紧的事件起名，每种各自数（{[n for _, n in named]}）"] = (
        [n for _, n in named] == ["击杀1", "击倒1", "冠军1", "击杀2"])
    return out


def checksums(ffmpeg, path):
    """MP4 画面里每一帧：(时刻, 帧的种类 I/P/B, 校验和)。"""
    _, err = recorder.run_ffmpeg(ffmpeg, ["-i", str(path), "-map", "0:v", "-vf", "showinfo", "-f", "null", "-"], timeout=120)
    return [(float(t), k, c) for t, k, c in re.findall(r"pts_time:(-?[\d.]+) .*?type:([IPB]).*?checksum:([0-9A-F]+)", err or "")]


def edit_checks(ffmpeg, video, keys, events, whole, beep_whole, p=""):
    """快速剪辑（2026-11-26，highlights.save_edit）：在真录的那段上倒着挑两段（先放击杀那段、再放开头），接成一个视频。
    whole：整局每一帧（checksums）；events：{事件: 整局里的时刻}。"""
    import highlights
    out, said = {}, []
    kill = events["kill"]
    pieces = [[kill - 1.2, kill + 1.0], [0.3, 2.6]]
    try:
        edit = highlights.save_edit(ffmpeg, video, pieces, log=said.append)
    except highlights.HighlightError as e:
        return {f"{p}快速剪辑：倒着挑两段接成一个视频（{e}）": False}
    meta = json.loads(edit.with_suffix(".json").read_text(encoding="utf-8"))
    cuts = meta["highlight"]["pieces"]
    want = [[max(k for k in keys if k <= s + 1e-6), e] for s, e in pieces]
    out[f"{p}快速剪辑：存成'整局_剪辑1'（{edit.name}），记着是自己剪的、每段从哪到哪（开头挪到关键帧：{cuts}），整局留着"] = (
        edit.name == video.stem + "_剪辑1.mp4" and meta["highlight"]["kind"] == "edit" and meta["highlight"]["of"] == video.name
        and len(cuts) == 2 and all(abs(a[0] - b[0]) < 1e-3 and abs(a[1] - b[1]) < 1e-3 for a, b in zip(cuts, want))
        and video.exists() and not list(video.parent.glob("_剪辑_*")) and not list(video.parent.glob("*.part")))
    length = sum(e - s for s, e in cuts)
    out[f"{p}快速剪辑：时长是两段加起来（{meta.get('duration')} 秒，应约 {length:.2f} 秒）"] = abs(meta.get("duration", 0) - length) < 0.2
    frames = checksums(ffmpeg, edit)
    first = next((i for i, f in enumerate(whole) if abs(f[0] - cuts[0][0]) < 0.002), None)
    second = next((i for i, f in enumerate(whole) if abs(f[0] - cuts[1][0]) < 0.002), None)
    sums = [f[2] for f in frames]
    joint = next((j for j in range(1, len(sums)) if second is not None and sums[j:j + 30] == [f[2] for f in whole[second:second + 30]]), None)
    n1 = (joint or 0) - 4  # 第一段结尾因为 B 帧可能少两三帧
    out[f"{p}快速剪辑：开头是关键帧、在 0 秒，第一段 {n1} 帧和整局逐帧一样，第二段从第 {joint} 帧起接上、30 帧逐帧一样"] = (
        bool(frames) and frames[0][1] == "I" and abs(frames[0][0]) < 1e-6 and first is not None and joint is not None
        and sums[:n1] == [f[2] for f in whole[first:first + n1]] and abs(frames[joint][0] - (cuts[0][1] - cuts[0][0])) < 0.15)
    got = {e["kind"]: e["t"] for e in meta["events"]}
    gap = frames[joint][0] if joint is not None else 0
    out[f"{p}快速剪辑：事件换成剪辑里的位置（击杀 {got.get('kill')}、击倒 {got.get('knock')}）"] = (
        abs(got.get("kill", -1) - (kill - cuts[0][0])) < 0.01 and abs(got.get("knock", -1) - (gap + events["knock"] - cuts[1][0])) < 0.15)
    beep = beep_time(ffmpeg, edit)
    out[f"{p}快速剪辑：声音对得上（嘀声在剪辑 {beep} 秒，整局 {beep_whole} 秒）"] = (
        beep is not None and beep_whole is not None and abs(beep - (beep_whole - cuts[0][0])) < 0.03)
    again = highlights.save_edit(ffmpeg, video, [[1.0, 3.0]], log=said.append)
    autos = highlights.existing(video, edits=False)
    out[f"{p}快速剪辑：再剪一个是'剪辑2'；排在自动剪的高光后面，不算存过高光（{[c.name for c in highlights.existing(video)]}）"] = (
        again.name == video.stem + "_剪辑2.mp4" and highlights.existing(video)[-2:] == [edit, again]
        and edit not in autos and again not in autos and len(autos) == 2)
    bad = []
    for wrong in ([], [[3, 3.2]], [["a", 1]], [[1, 2]] * 31, [[5, 1]], None):
        try:
            highlights.save_edit(ffmpeg, video, wrong, log=said.append)
            bad.append(None)
        except highlights.HighlightError as e:
            bad.append(str(e))
    out[f"{p}快速剪辑：没挑、太短、不是数、超过 30 段、终点在起点前面的不剪（{bad[:2]}…）"] = all(bad) and not video.with_name(
        video.stem + "_剪辑3.mp4").exists()
    for c in (edit, again):  # 后面"只录高光"那几项要的是只有两段高光的样子
        for suffix in (".mp4", ".json", ".jpg"):
            c.with_suffix(suffix).unlink(missing_ok=True)
    return out


def highlight_record_checks(ffmpeg, tmp, video, codec="h264"):
    """拿合成的测试录像（make_test_video：显卡编码、B 帧、第 5 秒嘀一声）剪高光：开头落在关键帧、画面和原片逐帧一样、声音对得上。
    codec="av1"（2026-11-26）：剪的那几项照样跑一遍，项目名前面加"AV1："（只录高光删整局那几项和编码格式无关，不重复）。"""
    import highlights
    import shutil
    out = {}
    rules = recorder.load_rules()
    p = "" if codec == "h264" else f"{codec.upper()}："
    meta = json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))
    events = {e["kind"]: e["t"] for e in meta["events"]}

    keys = highlights.keyframe_times(video)
    real = highlights.keyframe_times
    highlights.keyframe_times = lambda path: None  # 读不了索引时用 ffmpeg 只解关键帧
    try:
        by_ffmpeg = highlights.keyframes(ffmpeg, video)
    finally:
        highlights.keyframe_times = real
    out[f"{p}关键帧：直接读 MP4 的索引，和 ffmpeg 解出来的一样（{keys}）"] = (
        bool(keys) and by_ffmpeg is not None and len(keys) == len(by_ffmpeg) >= 3
        and all(abs(a - b) < 1e-5 for a, b in zip(keys, by_ffmpeg)) and keys[0] == 0)
    gaps = [round(b - a, 3) for a, b in zip(keys or [], (keys or [])[1:])]
    out[f"{p}关键帧每 2 秒一个、没有挨着的一对（间隔 {gaps}；以前 -g 和按时间的两套碰上时会差一两帧成对）"] = (
        bool(gaps) and all(1.8 < g < 2.2 for g in gaps))

    picked = {k: {"on": False, "before": 0, "after": 0} for k in highlights.choices({}, rules)}
    picked["knock"] = {"on": True, "before": 1, "after": 1}
    picked["kill"] = {"on": True, "before": 1, "after": 1.5}
    said = []
    clips = highlights.save(ffmpeg, video, picked, log=said.append)
    metas = [json.loads(c.with_suffix(".json").read_text(encoding="utf-8")) for c in clips]
    out[f"{p}剪出两段，按事件起名（{[c.name for c in clips]}），旁边有 .json、缩略图，整局留着"] = (
        [c.name for c in clips] == [video.stem + "_击倒1.mp4", video.stem + "_击杀1.mp4"]
        and all(c.with_suffix(".jpg").exists() for c in clips) and video.exists()
        and highlights.existing(video) == clips and not list(video.parent.glob("*.part")))
    if len(clips) != 2:
        return out
    h = metas[1]["highlight"]
    kill_from = max(k for k in keys if k <= events["kill"] - 1 + 1e-6)
    out[f"{p}击杀那一段：从击杀前 1 秒之前最近的关键帧（{kill_from}）到击杀后 1.5 秒（{h['from']}–{h['to']}），记着第几段、哪一局"] = (
        abs(h["from"] - kill_from) < 1e-3 and abs(h["to"] - (events["kill"] + 1.5)) < 1e-3
        and h["of"] == video.name and h["index"] == 2 and h["count"] == 2 and h["name"] == "击杀1"
        and metas[1]["match"] == {"mode": "排位", "legend": "恶灵"} and metas[1]["started"] == meta["started"])
    clip_events = {e["kind"]: e["t"] for e in metas[1]["events"]}
    out[f"{p}片段里事件的时刻是片段里的位置（击杀在 {clip_events.get('kill')} 秒）"] = (
        abs(clip_events.get("kill", -1) - (events["kill"] - h["from"])) < 0.01 and "knock" not in clip_events)
    whole, part = checksums(ffmpeg, video), checksums(ffmpeg, clips[1])
    at = next((i for i, f in enumerate(whole) if abs(f[0] - h["from"]) < 0.002), None)
    n = len(part) - 4  # 结尾因为 B 帧可能少两三帧
    out[f"{p}片段开头是关键帧、在 0 秒（{part[0][:2] if part else None}），前面 {n} 帧和原片逐帧一样（没有花屏、不缺帧）"] = (
        bool(part) and part[0][1] == "I" and abs(part[0][0]) < 1e-6 and at is not None
        and [f[2] for f in part[:n]] == [f[2] for f in whole[at:at + n]])
    duration = metas[1]["duration"]
    out[f"{p}片段的时长对（{duration} 秒，应约 {h['to'] - h['from']:.2f} 秒）"] = abs(duration - (h["to"] - h["from"])) < 0.15
    beep_whole, beep_clip = beep_time(ffmpeg, video), beep_time(ffmpeg, clips[1])
    out[f"{p}声音对得上：嘀声在整局 {beep_whole} 秒、片段 {beep_clip} 秒（差 {h['from']}）"] = (
        beep_whole is not None and beep_clip is not None and abs((beep_whole - h["from"]) - beep_clip) < 0.03)
    out.update(edit_checks(ffmpeg, video, keys, events, whole, beep_whole, p))
    if codec != "h264":
        return out

    # 只录高光：切好再删整局；一个勾了的事件都没有：整局也删（2026-12-01 用户改的，#43）；切不成：整局留着
    def copy_to(name):
        folder = tmp / name / video.parent.name
        folder.mkdir(parents=True)
        for suffix in (".mp4", ".json"):
            shutil.copy(video.with_suffix(suffix), folder / video.with_suffix(suffix).name)
        return folder / video.name
    only = copy_to("hl-only")
    kept = highlights.keep_only(ffmpeg, only, picked, log=said.append)
    out["只录高光：切出高光以后整局删了（MP4、.json 都删）"] = (
        len(kept) == 2 and not only.exists() and not only.with_suffix(".json").exists() and all(c.exists() for c in kept))
    none = copy_to("hl-none")
    nothing = {k: {**c, "on": False} for k, c in picked.items()}
    out["只录高光、一个勾了的事件都没有：整局也删了（MP4、.json 都删，#43），日志里说一句"] = (
        highlights.keep_only(ffmpeg, none, nothing, log=said.append) == [] and not none.exists()
        and not none.with_suffix(".json").exists() and any("没有勾了的事件" in line and "整局删了" in line for line in said))
    broken = copy_to("hl-broken")
    real_run = recorder.run_ffmpeg
    recorder.run_ffmpeg = lambda *a, **k: (1, "假装切的时候出错")
    try:
        failed = highlights.keep_only(ffmpeg, broken, picked, log=said.append)
    finally:
        recorder.run_ffmpeg = real_run
    out["只录高光、切不成：整局留着，切了一半的删掉"] = (
        failed == [] and broken.exists() and sorted(p.name for p in broken.parent.glob("*.mp4*")) == [broken.name]
        and any("剪高光没成" in line for line in said))
    return out


def recording_end_checks(tmp):
    """普通对局维持作者原有尾巴；下一局开录等待 OBS 确认停止采集。"""
    from threading import Event
    import match_recording

    tick = [0]
    FakeRecording.made, FakeRecording.fail = [], None
    m = match_recording.MatchRecorder(lambda msg: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
                                      data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0],
                                      find_pid=lambda: 1, engine=QUIET_ENGINE)
    im = FakeInMatch()
    im.saw_start = True
    m.update("match_start", im)
    old = m.rec
    old.capture_stopped = Event()
    im.started = 1
    im.done, im.active = True, False
    tick[0] = 10
    m.update("champion", im)
    tick[0] = 12.9
    m.update("summary", im, can_read=True)
    still_recording = m.rec is old
    tick[0] = 13
    m.update("summary", im, can_read=True)
    stopped = m.rec is None
    m.update(None, im, opening=("控制", "control"))
    blocked = m.rec is None and len(FakeRecording.made) == 1
    old.capture_stopped.set()
    m.update(None, im)
    next_match = m.rec is not None and m.rec is not old and m.mix_mode == "control"
    m.update(None, im)
    previous_result_ignored = not m.waiting_for_results
    m.close()
    return {
        "排位或三人赛保留三秒尾巴": still_recording and stopped,
        "采集尚未停时保留混合模式横幅，采集一停即可开下一局": blocked and next_match,
        "战绩观察器还留着上一局时，新开录的混合模式不会立刻进入结算": previous_result_ignored,
    }


def mixtape_recording_checks(tmp):
    """用录屏参照图拼最小画面，检查模式门槛、助攻去重与结算记分板。"""
    import cv2
    from unittest.mock import patch
    import match_recording
    from mixtape_recording import MixtapeHud, stable_counts

    rules = recorder.load_rules()
    detector = MixtapeHud(rules["mixtape"])
    blank = np.zeros((1080, 1920, 3), np.uint8)
    hud_frame = blank.copy()

    def paste(frame, template, x, y):
        height, width = template.shape
        frame[y:y + height, x:x + width, :] = template[:, :, None]

    paste(hud_frame, detector.skull, 1749, 55)
    paste(hud_frame, detector.damage, 1801, 55)
    cv2.putText(hud_frame, "1", (1778, 73), cv2.FONT_HERSHEY_SIMPLEX, 0.64, (255, 255, 255), 1)
    paste(hud_frame, detector.templates["timer"], 1659, 96)
    wide = np.pad(hud_frame, ((0, 0), (640, 0), (0, 0)))
    with patch("layout._game_aspect", 2560 / 1080), patch("layout._bars", None):
        wide_counter = (detector.counter(wide) is not None
                        and detector.match("timer", wide, "zh-CN") is not None)
    assist = hud_frame.copy()
    paste(assist, detector.templates["assist"], 796, 765)
    cv2.putText(assist, "MOSS", (923, 787), cv2.FONT_HERSHEY_SIMPLEX, 0.64, (255, 255, 255), 2)
    other_assist = hud_frame.copy()
    paste(other_assist, detector.templates["assist"], 796, 765)
    cv2.putText(other_assist, "LUNA", (923, 787), cv2.FONT_HERSHEY_SIMPLEX, 0.64, (255, 255, 255), 2)
    board = blank.copy()
    paste(board, detector.templates["board"], 328, 337)
    hold = blank.copy()
    paste(hold, detector.templates["game_over"], 697, 425)

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0]
    m = match_recording.MatchRecorder(lambda msg: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
                                      data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0],
                                      find_pid=lambda: 1)
    im = FakeInMatch()
    im.hud.cfg = {}
    im.hud.knock = lambda frame: None
    im.started, im.active, im.state, im.own_view = 1, True, "存活", True
    m.update(None, im, hud_frame)
    rec = m.rec
    marks = {}
    for tick[0], screen, frame in [(1, None, hud_frame), (2, None, assist), (2.3, None, assist),
                                   (3.5, None, assist), (5, None, assist), (5.3, None, other_assist),
                                   (5.6, None, other_assist), (8, None, hold), (22, "squad_out", board)]:
        im.own_view = tick[0] != 3.5
        m.update(screen, im, frame)
        marks[tick[0]] = sum(event["kind"] == "assist" for event in rec.events)
    waiting, genuine = m.waiting_for_results, m.genuine
    tick[0] = 37.9
    m.update(None, im, blank)
    still_waiting = m.rec is rec
    tick[0] = 38
    m.update("squad_out", im, board)
    stopped = m.rec is None
    m.close()

    tick[0] = 0
    im.started += 1
    m.update(None, im, hud_frame)
    m.update(None, im, hud_frame)
    rec_with_summary = m.rec
    m.mixture.summary_numbers = lambda frame: frame[0, 0] if frame[0, 0].any() else None
    stats = blank.copy()
    stats[0, 0] = (1, 1, 1)
    final_stats = stats.copy()
    final_stats[0, 0] = (1, 2, 1)
    states = []
    for tick[0], screen, frame in [(8, None, hold), (22, "squad_out", board),
                                   (33, "summary", blank), (34, "summary", stats),
                                   (35, "summary", final_stats), (37, "summary", final_stats),
                                   (38, "summary", final_stats)]:
        m.update(screen, im, frame, fresh=tick[0] < 37)
        states.append(m.rec is rec_with_summary)
    m.close()
    return {
        "21:9 的个人计数和计时器贴右边识别": wide_counter,
        "混合模式头像开录：认到计数栏和计时器，确认整局有效": genuine,
        "简中助攻只认本人视角，同一提示间隔数帧再认到仍只记一次": marks[3.5] == marks[5] == 1,
        "同位置同长度的两条助攻挨在一起，仍按名字外观各记一次": marks[5.3] == 1 and marks[5.6] == 2,
        "终局先等，记分板出现不会缩短终局等待，仍允许手动切页": (
            waiting and still_waiting and stopped and not rec.aborted),
        "最后一秒切总结仍继续录；已确认的静态数字即使只有缓存帧也在稳定 3 秒后停": (
            states == [True, True, True, True, True, True, False]),
        "子弹时间中途开录：已有 15 杀是基准，记下第 16 杀": (
            match_recording.count_events(stable_counts([(0, 15), (1, 15), (2, 16), (2.05, 16), (2.1, 17)], 0.025),
                                         baseline=None) == [(2, 16, 1)]),
    }


def consecutive_mixtape_checks(tmp):
    from datetime import datetime, timedelta
    from types import SimpleNamespace

    import match_recording
    from in_match import InMatchWatcher

    tick = [0]
    FakeRecording.made, FakeRecording.fail = [], None
    recording = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
        factory=FakeRecording, clock=lambda: tick[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
    hud = SimpleNamespace(cfg={"top_right": {"keep": 3}}, own_legend=lambda frame: 1)
    watcher = InMatchWatcher(hud, SimpleNamespace(on_hud_end=lambda _: None), lambda _: None,
                             {"places": {"hud": {}}, "max_hud_reads": 1})
    now = datetime(2026, 12, 1, 20)
    watcher.started = now - timedelta(minutes=5)
    watcher.update("champion", None, now)
    previous = watcher.started
    frame = np.zeros((1080, 1920, 3), np.uint8)
    recording.update(None, watcher, frame, opening=("控制", "control"))
    rec = recording.rec
    icon = recording.mixture.templates["control_kill"]
    h, w = icon.shape
    frame[767:767 + h, 800:800 + w, :] = icon[:, :, None]
    tick[0] = 10
    watcher.update(None, frame, now + timedelta(seconds=10))
    recording.update(None, watcher, frame)
    events = [event["kind"] for event in rec.events]
    recording.close()
    return {"连打控制时上一局的结算防抖不会漏掉开局击杀，战绩观察器仍保留上一局": (
        watcher.done and watcher.started == previous and events == ["kill"])}


def mixtape_exit_checks(tmp):
    from threading import Event
    from unittest.mock import patch

    import match_recording

    frame = np.zeros((1080, 1920, 3), np.uint8)
    checks = {}
    for screen, repeated, delay in [("match_start", None, 1), (None, ("控制", "control"), 1),
                                    ("match_start", ("控制", "control"), 1), (None, ("控制", "control"), 90),
                                    ("match_start", ("控制", "control"), 90)]:
        FakeRecording.made, FakeRecording.fail = [], None
        now = [0]
        recording = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
            factory=FakeRecording, clock=lambda: now[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        view = FakeInMatch()
        recording.update(None, view, frame, opening=("控制", "control"))
        first = recording.rec
        view.started, view.active, view.own_view = 1, True, True
        recording.update(None, view, frame)
        view.own_view = False
        now[0] = delay
        recording.update(screen, view, frame, opening=repeated)
        if delay == 1:
            checks[f"同一局的横幅闪回不分割录像（{screen}, {repeated}）"] = (
                recording.rec is first and len(FakeRecording.made) == 1)
        else:
            checks[f"漏大厅后在 180 秒内收到同模式的新横幅仍开新录像（{screen}）"] = (
                recording.rec is not first and len(FakeRecording.made) == 2)
        recording.close()

    for exit_kind in ("lobby", "timeout", "next"):
        FakeRecording.made, FakeRecording.fail = [], None
        tick = [0]
        recording = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
            factory=FakeRecording, clock=lambda: tick[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        view = FakeInMatch()
        recording.update(None, view, frame, opening=("控制", "control"))
        first = recording.rec
        recording.update(None, view, frame, opening=("控制", "control"))
        checks["一张开局横幅连续出现只开录一次"] = recording.rec is first and len(FakeRecording.made) == 1
        view.started, view.active, view.own_view = 1, True, True
        recording.update(None, view, frame)
        view.own_view = False
        tick[0] = 15
        if exit_kind == "lobby":
            view.active = False
            recording.update("lobby", view)
            checks["未看到终局或总结数据，回大厅立即停止旧录像"] = recording.rec is None
        elif exit_kind == "timeout":
            with patch.object(recording.mixture, "match", side_effect=lambda name, *args: 1 if name == "game_over" else None):
                recording.update(None, view, frame)
                tick[0] = 46
                recording.update(None, view, frame)
            checks["混合模式自己的终局超时可停止，战绩观察器仍认为在对局"] = recording.rec is None and view.active
        else:
            first.capture_stopped = Event()
        with patch.object(recording.mixture, "opening", return_value=("团队死斗", "counter")):
            opening = recording.opening_mode(frame, view.hud)
            recording.update(None, view, frame, opening=opening)
        if exit_kind == "next":
            checks["没有结算直接进下一局时停止旧录像，并等待 OBS 停止采集"] = (
                recording.rec is None and len(FakeRecording.made) == 1)
            first.capture_stopped.set()
            recording.update(None, view, frame)
        checks[f"{exit_kind} 后能开启下一局录像"] = (
            recording.rec is not None and recording.rec is not first and recording.mix_mode == "counter")
        recording.close()

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0]
    recording = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
        factory=FakeRecording, clock=lambda: tick[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
    view = FakeInMatch()
    recording.update(None, view, opening=("子弹时间", "counter"))
    first = recording.rec
    view.started, view.active, view.own_view = 1, True, True
    recording.update(None, view)
    view.own_view = False
    recording.stop_at = 20
    tick[0] = 21
    recording.update(None, view, can_read=True)
    for worker in recording.workers:
        worker.join()
    with patch.object(recording, "_read_for") as read:
        recording.update(None, view, can_read=True)
        view.own_view = True
        recording.update(None, view, can_read=True)
    checks["录像超时收尾后，战绩仍活跃也会空闲补写；看见本人时先让出"] = (
        recording.rec is None and view.active and read.call_count == 1 and read.call_args.kwargs == {"mix_only": True})
    view.own_view, view.active, view.done = False, False, True
    recording.update("lobby", view)
    view.own_view = True
    with patch.object(recording.mixture, "control", return_value=True):
        recording.update(None, view, frame)
    checks["回大厅后漏下一局横幅，看见本人和控制据点仍能开录"] = (
        view.done and recording.rec is not None and recording.rec is not first and recording.mix_mode == "control"
        and not recording.mix_from_opening)
    recording.close()

    FakeRecording.made, FakeRecording.fail = [], None
    tick[0] = 0
    recording = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
        factory=FakeRecording, clock=lambda: tick[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
    view = FakeInMatch()
    view.saw_start = True
    recording.update("match_start", view, frame)
    first = recording.rec
    tick[0] = 1.1
    recording.update(None, view, frame, opening=("团队死斗", "counter"))
    checks["同一开局先按通用横幅开录，迟读到混合标题时沿用原录像"] = (
        recording.rec is first and len(FakeRecording.made) == 1 and recording.mix_mode == "counter"
        and recording.mix_from_opening)
    view.active, view.started, view.own_view = True, 2, True
    recording.update(None, view, frame)
    view.own_view = False
    tick[0] = 90
    with patch.object(recording.mixture, "match", side_effect=lambda name, *args: 1 if name == "game_over" else None):
        recording.update(None, view, frame)
        tick[0] += recording.mixture.cfg["result_wait_seconds"] + 1
        recording.update(None, view, frame)
    stopped = recording.rec is None
    view.own_view = True
    with patch.object(recording.mixture, "control", return_value=True):
        recording.update(None, view, frame)
    checks["录像独立收尾后漏大厅和新横幅，旧战绩仍活跃时下一局本人界面可开录"] = (
        stopped and recording.rec is not None and recording.rec is not first and recording.mix_mode == "control")
    recording.close()

    for terminal, new_hud_at in (("game_over", 112), ("game_over", 130), ("summary", 112),
                                 ("champion", 112), ("squad_out", 112), ("squad_then_game_over", 112)):
        FakeRecording.made, FakeRecording.fail = [], None
        tick[0] = 0
        recording = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"}, data_dir=tmp,
            factory=FakeRecording, clock=lambda: tick[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        view = FakeInMatch()
        recording.update(None, view, frame, opening=("控制", "control"))
        first = recording.rec
        first.capture_stopped = Event()
        view.active, view.started, view.own_view = True, 1, True
        recording.update(None, view, frame)
        view.own_view = False
        tick[0] = 100
        with patch.object(recording.mixture, "match", side_effect=lambda name, *args: 1 if name == "game_over" else None):
            if terminal == "squad_then_game_over":
                recording.update("squad_out", view, frame)
                tick[0] += 1
                recording.update(None, view, frame)
            else:
                recording.update(None if terminal == "game_over" else terminal, view, frame)
        tick[0] = new_hud_at  # 旧录像仍在等结算，战绩仍保留旧局。
        view.own_view = True
        with patch.object(recording.mixture, "control", return_value=True):
            recording.update(None, view, frame)
            single_frame_kept = recording.rec is first
            if terminal == "game_over" and new_hud_at == 112:
                tick[0] += 0.1
                recording.update(None, view, frame, fresh=False)
                checks["缓存的同一张本人界面不能充当第二帧确认开录"] = recording.rec is first
            tick[0] += 0.3
            recording.update(None, view, frame)
        stopped = recording.rec is None and len(FakeRecording.made) == 1
        first.capture_stopped.set()
        with patch.object(recording.mixture, "control", return_value=True):
            recording.update(None, view, frame)
        if terminal in ("game_over", "summary", "squad_then_game_over"):
            checks[f"控制终局后直排，新本人界面在 {new_hud_at} 秒出现时分成两局（{terminal}）"] = (
                (single_frame_kept == (new_hud_at < 130)) and stopped and recording.rec is not None
                and recording.rec is not first and recording.mix_mode == "control")
        else:
            checks[f"只有冠军或返回大厅提示而本人界面回来时，保留当前录像（{terminal}）"] = (
                recording.rec is first and len(FakeRecording.made) == 1)
        recording.close()
    return checks


def mixtape_resume_checks(tmp):
    """经过模糊提示后继续同局，采样、停录、成片剪辑走同一条路径。"""
    from unittest.mock import patch

    import match_recording

    results = {}
    frame = np.zeros((1080, 1920, 3), np.uint8)
    for hint in ("champion", "squad_out"):
        FakeRecording.made, FakeRecording.fail = [], None
        tick, reads, tails = [0], [], []
        m = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
            data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
        view = FakeInMatch()
        m.update(None, view, frame, opening=("团队死斗", "counter"))
        first = m.rec
        first.since_t0 = lambda: tick[0]
        video = tmp / f"resume-{hint}.mp4"

        def finish(_info):
            video.touch()
            recorder.write_sidecar(video, {"duration": 50, "events": [{"t": 10, **e} for e in first.events]})
            return video

        first.finish = finish
        first.ffmpeg = "模拟 FFmpeg"
        m.keep_only = {"kill": {"on": True, "before": 60, "after": 5}}
        zero, one = (np.full((2, 2), val, np.uint8) for val in (0, 255))
        m.mixture.counter = lambda _frame: zero if tick[0] < 16 else one

        def read_counter(_hud, cell):
            reads.append(tick[0])
            return int(cell[0, 0] > 0)

        def tail_cells(_ffmpeg, _path, _meta, end, _geometry):
            tails.append(end)
            cell = zero if end < 16 else one
            return [(end - 0.5, cell), (end, cell)]

        m.mixture.read_counter = read_counter
        m.mixture.tail_cells = tail_cells
        view.started, view.active, view.own_view = 1, True, True
        for tick[0] in (2, 2.3):
            m.update(None, view, frame, can_read=True)
        view.done, view.active, view.own_view = True, False, False
        tick[0] = 10
        m.update(hint, view, frame, can_read=True)
        view.own_view = True  # 战绩观察器仍标记旧状态，但本人已回到原对局。
        for tick[0] in (16, 16.3, 41):
            m.update(None, view, frame, can_read=True)
        resumed = m.rec is first and not m.waiting_for_results and not reads
        view.own_view = False
        tick[0] = 45
        m.update("summary", view, frame, can_read=True)
        clips = []

        def save(_ffmpeg, _path, _picked, _log):
            clips.extend(json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))["events"])
            return [video.with_name(f"resume-{hint}-clip.mp4")]

        with patch.object(match_recording.highlights, "save", side_effect=save):
            m.close()
        results[f"{hint} 后同局继续采样，按真实总结收尾并把击杀交给裁切"] = (
            resumed and tails == [41]
            and [e["kills"] for e in clips if e["kind"] == "kill"] == [1])
    return results


def mixtape_opening_checks(tmp):
    from types import SimpleNamespace
    from unittest.mock import Mock, patch

    import match_recording
    import mixtape_recording
    import ocr

    settings, logs = {"recording_enabled": True, "recording_start": "select"}, []
    modes = {"团队死斗": "counter", "子弹时间": "counter", "控制": "control"}
    frame = np.zeros((1080, 1920, 3), np.uint8)
    hud = SimpleNamespace(lang="zh-CN", engine=None)
    opening_tick = [0]
    mix = mixtape_recording.MixtapeHud(recorder.load_rules()["mixtape"], clock=lambda: opening_tick[0])
    logo = mix.templates["opening_banner"]
    h, w = logo.shape
    frame[201:201 + h, 66:66 + w, :] = logo[:, :, None]
    checks = {}
    FakeRecording.made, FakeRecording.fail = [], None

    def complete(mixture):
        mixture.opening_task[1].result(timeout=5)

    def mock_result(title=None):
        return SimpleNamespace(txts=[title] if title else [], scores=[0.98] if title else [])

    for title, route in modes.items():
        recording = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp,
                                                  factory=FakeRecording, clock=lambda: 1, find_pid=lambda: 1)
        view = FakeInMatch()
        with patch.object(ocr, "create_engine", return_value=lambda img: mock_result(title)):
            recording.opening_mode(frame, hud)
            complete(recording.mixture)
            opening = recording.opening_mode(frame, hud)
        recording.update("match_start", view, frame, opening=opening)
        checks[f"没有本人界面时已按{title}横幅分流并开录"] = (
            opening == (title, route) and recording.rec is not None and recording.genuine
            and recording.mix_mode == route and f"录像：开局横幅认出{title}" in logs)
        recording.close()

    with patch.object(ocr, "create_engine", return_value=lambda img: mock_result("排位赛")) as read:
        mix.opening(frame, hud.lang)
        complete(mix)
        ordinary = mix.opening(frame, hud.lang)
        blank = mix.opening(np.zeros_like(frame), hud.lang)
        foreign = mix.opening(frame, "en")
    checks["普通开局标签交给原有路径，找不到横幅图标时不读文字"] = (
        ordinary is None and blank is None and read.call_count == 1)
    checks["英文游戏画面继续用原识别规则"] = foreign is None
    wide = np.pad(frame, ((0, 0), (0, 640), (0, 0)))
    opening_tick[0] = 2
    mix = mixtape_recording.MixtapeHud(recorder.load_rules()["mixtape"], clock=lambda: opening_tick[0])
    with patch("layout._game_aspect", 2560 / 1080), patch("layout._bars", None), \
         patch.object(mixtape_recording, "gray_crop", wraps=mixtape_recording.gray_crop) as crop, \
         patch.object(ocr, "create_engine", return_value=lambda img: mock_result("子弹时间")):
        mix.opening(wide, hud.lang)
        complete(mix)
        checks["21:9 的模式横幅和标题贴左边识别"] = (
            mix.opening(wide, hud.lang) == ("子弹时间", "counter") and any(
                call.args[1] == mix.cfg["opening_title"] and call.args[-1] == ["top", "left"]
                for call in crop.call_args_list))

    opening_tick[0] = 0
    cached = mixtape_recording.MixtapeHud(recorder.load_rules()["mixtape"], clock=lambda: opening_tick[0])
    engine = Mock(side_effect=[mock_result(), mock_result("控制"), mock_result("团队死斗")])
    with patch.object(ocr, "create_engine", return_value=engine) as load, \
         patch.object(mixtape_recording.threading, "Timer") as timer:
        cached.opening(frame, hud.lang)
        complete(cached)
        for tick in (0, 0.3, 0.6, 0.9, 1.2):
            opening_tick[0] = tick
            cached.opening(frame, hud.lang)
        static_reads = engine.call_count
        updated = frame.copy()
        updated[100:120, 160:190] = 200
        cached.opening(updated, hud.lang)
        complete(cached)
        fresh = cached.opening(updated, hud.lang)
        cached_reads = engine.call_count
        loads_after_retry = load.call_count
        if timer.called:
            interval, release = timer.call_args.args
            opening_tick[0] += interval + 1
            release()
            cached.clear_opening()
            cached.opening(frame, hud.lang)
            complete(cached)
        loads_after_idle = load.call_count
    checks["同一横幅读不出标题时缓存，画面变化时复用识别引擎"] = (
        static_reads == 1 and cached_reads == 2 and loads_after_retry == 1 and fresh == ("控制", "control"))
    checks["后台开局模型空闲后释放，下次识别重新按需加载"] = loads_after_idle == 2 and engine.call_count == 3

    slow = mixtape_recording.MixtapeHud(recorder.load_rules()["mixtape"], clock=lambda: opening_tick[0])
    worker_started, worker_continue = threading.Event(), threading.Event()

    def read_slowly(img):
        worker_started.set()
        worker_continue.wait(timeout=5)
        return mock_result("控制")

    decoder = Mock(side_effect=read_slowly)
    with patch.object(ocr, "create_engine", return_value=decoder):
        first = slow.opening(frame, hud.lang)
        running = worker_started.wait(timeout=2) and not slow.opening_task[1].done()
        opening_tick[0] += 2
        while_running = slow.opening(updated, hud.lang)
        slow.opening(np.zeros_like(frame), hud.lang)
        worker_continue.set()
        complete(slow)
        before_new_result = slow.opening(updated, hud.lang)
        complete(slow)
        new_result = slow.opening(updated, hud.lang)
    checks["开局标题在后台读，慢识别不阻塞采集或堆积任务"] = running and first is None and while_running is None
    checks["横幅消失后后台旧结果不会分流下一张横幅"] = (
        before_new_result is None and new_result == ("控制", "control") and decoder.call_count == 2)

    settings_reads = []
    disabled = match_recording.MatchRecorder(
        logs.append, settings=lambda: settings_reads.append(True) or {}, clock=lambda: 0)
    for _ in range(20):
        disabled.opening_mode(frame, hud)
    checks["关掉录像时不加载模板、开局探测不逐帧读设置"] = len(settings_reads) == 1 and disabled.mixture is None
    settings["recording_start"] = "drop"
    recording = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp,
                                              factory=FakeRecording, clock=lambda: 1, find_pid=lambda: 1,
                                              engine=QUIET_ENGINE)
    view = FakeInMatch()
    view.started, view.done = 42, True  # 上一局的战绩还没切换
    recording.update(None, view, frame, opening=("团队死斗", "counter"))
    waits_for_own_view = recording.rec is None
    view.own_view = True
    recording.update(None, view, np.zeros_like(frame))
    checks["混合开局尊重跳伞时开录，看到本人后保留横幅读到的模式"] = (
        waits_for_own_view and recording.rec is not None and recording.mix_mode == "counter")
    recording.close()
    return checks


def delayed_obs_opening_checks(tmp):
    """内置 OBS 开录耗时超过横幅防抖窗口时，仍可补确认同一局。"""
    import match_recording

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0]

    class SlowRecording(FakeRecording):
        def start(self, pid):
            tick[0] += 16
            return super().start(pid)

    m = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp, factory=SlowRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
    frame = np.zeros((1080, 1920, 3), np.uint8)
    view = FakeInMatch()
    view.saw_start = view.active = True
    m.update("match_start", view, frame)
    first = m.rec
    m.update("match_start", view, frame, opening=("控制", "control"))
    kept = m.rec is first and m.mix_mode == "control"
    m.close()
    return {"OBS 慢启动，同一横幅的混合模式直接补到原录像": kept and len(FakeRecording.made) == 1}


def late_opening_after_own_hud_checks(tmp):
    """通用开局已开录、本人的首杀已经采样，随后同一横幅第一次读到玩法。"""
    import match_recording

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0]
    m = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
    frame = np.zeros((1080, 1920, 3), np.uint8)
    view = FakeInMatch()
    view.saw_start = view.active = True
    m.update("match_start", view, frame)
    first = m.rec
    first.since_t0 = lambda: tick[0]
    view.started, view.own_view = 1, True
    m.mixture.match = lambda name, *_args: 1 if name == "timer" else None
    m.mixture.counter = lambda _frame: np.full((2, 2), 255 if tick[0] >= 2 else 0, np.uint8)
    for tick[0] in (1.0, 1.3, 2.0, 2.3):
        m.update(None, view, frame)
    samples = list(m.mix_snips)
    view.own_view = False
    tick[0] = 3
    m.update("match_start", view, frame, opening=("团队死斗", "counter"))
    kept = (m.rec is first and m.recorded_opening == ("团队死斗", "counter")
            and len(m.mix_snips) == 4 and m.mix_snips[2][0] == 2.0
            and all(old[1] is new[1] for old, new in zip(samples, m.mix_snips)))
    m.close()
    return {"本人击杀已采样后同一横幅闪回，迟到的标题补到同一段录像": kept and len(FakeRecording.made) == 1}


def mixtape_last_playable_tail_checks(tmp):
    """总结来得晚时仍能补到只在 HUD 消失前短暂出现的一次击杀。"""
    from unittest.mock import patch

    import match_recording

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0.0]
    m = match_recording.MatchRecorder(
        lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
    frame = np.zeros((1080, 1920, 3), np.uint8)
    view = FakeInMatch()
    m.update(None, view, frame, opening=("子弹时间", "counter"))
    first = m.rec
    first.since_t0 = lambda: tick[0]
    video = tmp / "late-summary-tail.mp4"

    def finish(_info):
        video.touch()
        recorder.write_sidecar(video, {"duration": 40, "events": [{"t": 11, "kind": "champion"}]})
        return video

    first.finish = finish
    first.ffmpeg = "模拟 FFmpeg"
    m.keep_only = {"kill": {"on": True, "before": 30, "after": 5}}
    zero, one = (np.full((2, 2), val, np.uint8) for val in (0, 255))
    m.mixture.counter = lambda _frame: zero
    m.mixture.read_counter = lambda _hud, cell: int(cell[0, 0] > 0)
    scans = []

    def tail_cells(_ffmpeg, _path, _meta, anchor, _geometry):
        scans.append(anchor)
        return [(10.95, one), (10.99, one)] if abs(anchor - 10.8) < 0.001 else []

    m.mixture.tail_cells = tail_cells
    view.started, view.active, view.own_view = 1, True, True
    for tick[0] in (1.0, 1.3, 10.8):
        m.update(None, view, frame, can_read=True)
    view.done, view.active, view.own_view = True, False, False
    tick[0] = 11
    m.update("champion", view, frame)
    tick[0] = 34
    m.update("summary", view, frame, can_read=True)
    summary_recorded = m.rec is first
    clipped = []

    def save(_ffmpeg, _path, _picked, _log):
        clipped.extend(json.loads(video.with_suffix(".json").read_text(encoding="utf-8"))["events"])
        return [video.with_stem("last-playable-highlight")]

    with patch.object(match_recording.highlights, "save", side_effect=save):
        m.update("lobby", view, frame)
        m.close()
    return {"总结迟到按最后本人计数栏补查末杀，保留未核实到终局的原片": (
        summary_recorded and scans == [10.8] and video.exists()
        and [e["t"] for e in clipped if e["kind"] == "kill"] == [10.95])}


def mixture_opening_without_hud_checks(tmp):
    """漏掉本人、终局、大厅与通用横幅时，录像仍能区分两个混合模式横幅。"""
    from types import SimpleNamespace
    from unittest.mock import Mock, patch

    import match_recording
    import ocr

    checks = {}
    for following in ("控制", "团队死斗"):
        FakeRecording.made, FakeRecording.fail = [], None
        tick = [0]
        m = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
            data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
        im = FakeInMatch()
        m._prepare_mixture()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        icon = m.mixture.templates["opening_banner"]
        h, w = icon.shape
        frame[201:201 + h, 66:66 + w] = icon[:, :, None]
        first_title, second_title = frame.copy(), frame.copy()
        first_title[100:125, 160:230] = 230
        second_title[100:125, 245:325] = 230
        decode = Mock(side_effect=[
            SimpleNamespace(txts=["控制"], scores=[0.98]),
            SimpleNamespace(txts=[following], scores=[0.98]),
        ])

        def offer(image):
            opening = m.opening_mode(image, im.hud)
            if opening is None and m.mixture.opening_task is not None:
                m.mixture.opening_task[1].result(timeout=5)
                opening = m.opening_mode(image, im.hud)
            m.update(None, im, image, opening=opening)

        with patch.object(ocr, "create_engine", return_value=decode):
            offer(first_title)
            first = m.rec
            tick[0] = 1
            offer(first_title)
            latch_kept = m.rec is first
            tick[0] = 2
            offer(np.zeros_like(frame))
            tick[0] = 120
            offer(second_title)
            next_opened = m.rec is not None and m.rec is not first
        m.close()
        checks[f"本人界面始终漏读，开局为{following}的下一局仍另存一段"] = (
            latch_kept and next_opened and len(FakeRecording.made) == 2 and decode.call_count == 2)
    return checks


def counter_replay_assist_checks(tmp):
    from types import SimpleNamespace
    from unittest.mock import patch

    import match_recording

    checks = {}
    for mode in ("团队死斗", "子弹时间"):
        tick = [0.0]
        FakeRecording.fail = None
        m = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
            data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
        im = FakeInMatch()
        m.update("match_start", im, opening=(mode, "counter"))
        rec = m.rec
        rec.since_t0 = lambda: tick[0]
        mark = rec.mark
        rec.mark = lambda kind, **info: mark(kind, t=tick[0], **info)
        notice = np.zeros((1080, 1920, 3), np.uint8)
        assist = m.mixture.templates["assist"]
        h, w = assist.shape
        notice[765:765+h, 850:850+w] = assist[:, :, None]
        replay = notice.copy()
        killcam = m.mixture.templates["killcam"]
        h, w = killcam.shape
        replay[98:98+h, 900:900+w] = killcam[:, :, None]
        sample = [np.full((35, 60, 3), n, np.uint8) for n in (20, 30, 40)]
        m.mixture.replay_assist_cells = lambda _frame: (sample[0], sample[1 if tick[0] < 19 else 2])
        m.mixture.counter = lambda _frame: None
        for tick[0], image, im.own_view in ((1, notice, True), (5, notice, False),
                                            (12, replay, False), (12.3, replay, False), (19, replay, True)):
            m._watch_mixtape(image, im, tick[0])
        checks[f"{mode}本人界面漏读击杀栏时仍记助攻，普通观战提示不记"] = len(rec.events) == 1

        words = {20: "助攻，消灭 对手", 30: "对手", 40: "其他玩家"}

        def engine(image):
            return SimpleNamespace(txts=[words[int(image[0, 0, 0])]], scores=[.99])

        def finish(info, *, align_events):
            align_events(0)
            rec.finished = info

        rec.finish = finish
        with patch("mixtape_recording.LazyEngine", return_value=engine):
            m._finish()
            m.close()
        checks[f"{mode}成片前只补记回放中助攻消灭击杀者的事件，重复帧只记一次"] = (
            rec.finished is not None and rec.events == [{"kind": "assist", "t": 1}, {"kind": "assist", "t": 12}])
    return checks


def control_consecutive_notice_checks(tmp):
    """同位置的控制提示连续显示时，区分逐帧抖动和真实换目标。"""
    import match_recording

    checks = {}
    for prompt, kind in (("control_assist", "assist"), ("control_kill", "kill")):
        tick = [0]
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(
            lambda _: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
            data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0], engine=QUIET_ENGINE)
        im = FakeInMatch()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        m.update(None, im, frame, opening=("控制", "control"))
        rec = m.rec
        im.started, im.active, im.own_view = 1, True, True
        icon = m.mixture.templates[prompt]
        h, w = icon.shape
        x, y = 800, 767
        frame[y:y + h, x:x + w] = icon[:, :, None]
        first, flash, second = frame.copy(), frame.copy(), frame.copy()
        first[y + 3:y + h - 3, x + w + 7:x + w + 13] = (35, 45, 180)
        flash[y:y + h, x + w + 4:x + w + 88] = (15, 110, 255)
        second[y + 3:y + h - 3, x + w + 37:x + w + 43] = (35, 45, 180)
        for tick[0], image in ((5.0, first), (5.3, flash), (5.6, flash), (5.9, first), (6.2, first)):
            m.update(None, im, image)
        checks[f"控制的{kind}提示持续闪光并恢复时只标一次"] = [event["kind"] for event in rec.events] == [kind]
        for tick[0], image in ((6.5, second), (6.8, second), (7.1, second)):
            m.update(None, im, image)
        m.close()
        checks[f"控制连续两条{kind}换目标时分别标记，同一个目标逐帧不重复"] = (
            [event["kind"] for event in rec.events] == [kind, kind])
    return checks


def control_recording_checks(tmp):
    """紧凑据点图标用于确认模式，之后以当前帧的本人界面为准。"""
    import match_recording

    tick = [0]
    FakeRecording.made, FakeRecording.fail = [], None
    m = match_recording.MatchRecorder(lambda msg: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
                                      data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0],
                                      find_pid=lambda: 1)
    im = FakeInMatch()
    im.hud.cfg = {}
    im.hud.knock = lambda frame: None
    im.started, im.active, im.state, im.own_view = 1, True, "存活", True
    blank = np.zeros((1080, 1920, 3), np.uint8)
    m.update(None, im, blank)
    rec = m.rec
    compact = blank.copy()
    flags = m.mixture.objectives[0]
    for (x, y, _, _), (icon, _) in flags[:2]:
        h, w = icon.shape
        compact[y:y+h, x:x+w, :] = icon[:, :, None]
    m.update(None, im, compact)
    genuine = m.genuine and m.mix_mode == "control"
    hit = blank.copy()
    icon = m.mixture.templates["control_kill"]
    h, w = icon.shape
    hit[767:767+h, 800:800+w, :] = icon[:, :, None]
    assist = blank.copy()
    icon = m.mixture.templates["control_assist"]
    h, w = icon.shape
    assist[767:767+h, 800:800+w, :] = icon[:, :, None]
    im.own_view = False  # 仍处于同一局，但当前画面是击杀回放
    tick[0] = 2
    m.update(None, im, hit)
    m.update(None, im, assist)
    ignored_replay = not rec.events
    im.own_view = True
    tick[0] = 4
    m.update(None, im, hit)
    m.update(None, im, hit)
    tick[0] = 4.25
    m.update(None, im, assist)
    m.update(None, im, assist)
    feed = m.control_feed
    before_end = len(feed.losses)
    m.close()
    return {
        "紧凑据点图标能确认控制模式": genuine,
        "控制回放中的击杀不记；本人据点图标暂时被横幅挤开仍记一次": (
            ignored_replay and [event["kind"] for event in rec.events].count("kill") == 1),
        "控制模式的协助击杀用独立提示与冷却，不受上一条击杀影响": (
            [event["kind"] for event in rec.events] == ["kill", "assist"]),
        "控制直接收尾时也把退出本人界面前的播报交给漏杀核对": (
            len(feed.losses) == before_end + 1 and feed.losses[-1][-1] == feed.frames[-1]),
        "控制录像收尾后记录程序不再持有本局播报和提示缓存": (
            m.control_feed is None and not m.mix_notices and not m.mix_snips),
    }


def control_feed_checks():
    from types import SimpleNamespace
    from unittest.mock import patch

    import cv2

    import control_killfeed

    # 同屏可以先击杀对手、再被对手击杀，只有名字在左侧的一行用于校时。
    def word(x, y, width):
        return np.array([[x, y], [x + width, y], [x + width, y + 22], [x, y + 22]])

    names = SimpleNamespace(txts=["对手名字", "本人", "本人", "对手名字"], scores=[0.99] * 4,
                            boxes=[word(420, 10, 120), word(615, 10, 120),
                                   word(420, 56, 120), word(615, 56, 120)])
    piece = np.zeros((250, 540), np.uint8)
    piece[39:50, :] = 200
    cfg = recorder.load_rules()["mixtape"]
    feed_cfg = cfg["control_feed"]
    row = control_killfeed._row(lambda _: names, piece, "本人", "对手名字", feed_cfg)
    feed = control_killfeed.ControlKillFeed(cfg["control_feed"], (1920, 1080), cfg["control_kill"]["roi"])
    frame = np.zeros((1080, 1920, 3), np.uint8)
    feed.watch(frame, 0, own_view=True)
    frame.fill(255)
    feed.watch(frame, 0.5, own_view=False)
    feed.watch(frame, 1, own_view=False)
    transition_ok = ([tick for tick, _ in feed.frames] == [0, 0.5] and not feed.names
                     and len(feed.losses) == 1)
    feed.names.append(piece)
    event = {"kind": "kill", "t": 10}
    feed.notices.append((event, [piece], ((0.75, b"empty"), (1, b"hit"), (10, b"empty"))))
    with patch.object(feed, "_own", return_value="本人"), \
         patch.object(control_killfeed, "_victim", return_value=("对手名字", 0.99)), \
         patch.object(control_killfeed, "_decode", side_effect=lambda blob, flags=None: piece if blob == b"hit" else None):
        count, added = feed.align([event], engine=lambda _: names)

    color = np.zeros((250, 540, 3), np.uint8)
    color[40:49, 366:400] = 240
    color[40:49, 412:489] = (20, 105, 205)
    own_name = SimpleNamespace(txts=["本人"], scores=[0.99])
    longer_name = SimpleNamespace(txts=["本人队友"], scores=[0.99])
    prefixed = SimpleNamespace(txts=["本人2", "对手名字"], scores=[0.99, 0.99],
                               boxes=[word(420, 56, 120), word(615, 56, 120)])
    prefixed_row = control_killfeed._row(lambda _: prefixed, piece, "本人", "对手名字", feed_cfg)
    fused = SimpleNamespace(txts=["本人对手名字"], scores=[0.99], boxes=[word(420, 56, 315)])
    fused_row = control_killfeed._row(lambda image: fused if image.shape[1] > 300 else own_name,
                                     color, "本人", "对手名字", feed_cfg)

    def recognize(image):
        return names if image.shape[1] > 300 else own_name

    verified = list(control_killfeed._find_kills(recognize, color, "本人", feed_cfg))
    mistaken = list(control_killfeed._find_kills(
        lambda image: names if image.shape[1] > 300 else longer_name, color, "本人", feed_cfg))
    blob = cv2.imencode(".jpg", color)[1].tobytes()
    feed.losses.clear()
    feed.losses.append(((6, blob),))
    events = []
    one = feed._recover(events, recognize, "本人", 0)
    feed.losses.append(((6, blob), (6.25, blob), (6.5, blob)))
    unique_prior = feed._unique_prior(recognize, feed.losses[-1], "本人", 0, [])
    recovered = feed._recover(events, recognize, "本人", 0)
    duplicate = feed._recover(events, recognize, "本人", 0)
    nearby = {"t": 5.7, "kind": "kill"}
    close_kills = [nearby]
    different = feed._recover(close_kills, recognize, "本人", 0, {id(nearby): "另一名玩家"})
    repeats = []
    _, x, same_row = verified[0]
    with patch.object(control_killfeed, "_find_kills",
                      return_value=[("甲乙", x, same_row), ("甲己", x, same_row)]):
        feed._recover(repeats, recognize, "本人", 0)
    two_rows = np.zeros((250, 540), np.uint8)
    rng = np.random.default_rng(42)
    top_row, bottom_row = rng.integers(30, 220, (2, 12, 44), dtype=np.uint8)
    two_rows[30:42, 350:394] = top_row
    two_rows[65:77, 350:394] = bottom_row
    two_blob = cv2.imencode(".jpg", two_rows)[1].tobytes()
    feed.losses.clear()
    feed.losses.append(((6, two_blob), (6.25, two_blob), (6.5, two_blob)))
    simultaneous = []
    with patch.object(control_killfeed, "_find_kills",
                      return_value=[("甲乙", 350, top_row), ("甲己", 350, bottom_row)]):
        feed._recover(simultaneous, recognize, "本人", 0)
        ambiguous_prior = feed._unique_prior(recognize, feed.losses[-1], "本人", 0, [])

    first_notice, duplicate_notice, fresh_notice, later_notice = [{"kind": "kill", "t": t}
                                                                  for t in (11.0, 12.5, 15.0, 22.0)]
    same_target = [first_notice, duplicate_notice, fresh_notice, later_notice]
    shared_frames = ((10.0, b"hit"), (10.3, b"hit"))
    textured = np.zeros_like(piece)
    textured[39:50, 280:490] = rng.integers(30, 220, (11, 210), dtype=np.uint8)
    feed.losses.clear()
    feed.notices = [(first_notice, [piece], shared_frames + ((11.0, b"empty"),)),
                    (duplicate_notice, [piece], shared_frames + ((12.5, b"empty"),)),
                    (fresh_notice, [piece], shared_frames + ((14.4, b"hit"), (15.0, b"empty"))),
                    (later_notice, [piece], ((20.6, b"empty"), (21.0, b"hit"), (21.3, b"hit"), (22.0, b"empty")))]
    with patch.object(feed, "_own", return_value="本人"), \
         patch.object(control_killfeed, "_victim", return_value=("对手名字", 0.99)), \
         patch.object(control_killfeed, "_decode", side_effect=lambda blob, flags=None: textured if blob == b"hit" else None):
        feed.align(same_target, engine=lambda _: names)
    return {
        "同屏互相击杀，只用本人在左侧的播报": row is not None and row[1].mean() == 200,
        "共享名字前缀的对手不作本人；OCR 合框时能用图标分隔再验证": prefixed_row is None and fused_row is not None,
        "本人头像刚消失时仍留播报，随后停止缓存": transition_ok,
        "进入回放前的最后一帧也能把评分提示的标记提前": (
            count == 1 and added == 0 and event == {"kind": "kill", "t": 1}),
        "白色击杀图标左侧须是完整本人名字": (
            len(verified) == 1 and verified[0][0] == "对手名字" and not mistaken),
        "同一秒内有两个不同对手，补记不会吞掉第二杀": different == 1 and len(close_kills) == 2,
        "同一条播报被文字识别成两个名字，仍只补记一次": repeats == [{"t": 6, "kind": "kill"}],
        "同一帧两条不同的击杀播报仍各记一次": simultaneous == [{"t": 6, "kind": "kill"}] * 2,
        "评分提示看不清对手时，只有唯一核实的本人播报才能校时": (
            unique_prior is not None and unique_prior[1][0] == 6 and ambiguous_prior is None),
        f"两次评分都认出同一对手时，按原始播报去重并保留后来的真实击杀（{same_target}）": (
            same_target == [{"t": t, "kind": "kill"} for t in (10.0, 14.4, 21.0)]),
        "两帧核对能补记死亡前后的漏杀，单张截图不记，已有标记不重复": (
            one == 0 and recovered == 1 and duplicate == 0 and events == [{"t": 6, "kind": "kill"}]),
    }


def mixtape_publish_checks(tmp):
    import match_recording
    from threading import Event
    from unittest.mock import patch

    FakeRecording.made, FakeRecording.fail = [], None
    tick = [0]
    m = match_recording.MatchRecorder(lambda msg: None, settings=lambda: {"recording_enabled": True, "recording_start": "select"},
                                      data_dir=tmp, factory=FakeRecording, clock=lambda: tick[0],
                                      find_pid=lambda: 1)
    im = FakeInMatch()
    im.saw_start = True
    m.update("match_start", im)
    rec = m.rec
    video = tmp / "mix-publish.mp4"
    sidecar = video.with_suffix(".json")
    first_events = []

    def finish(info):
        video.touch()
        first_events.extend(rec.events)
        sidecar.write_text(json.dumps({"events": first_events}), encoding="utf-8")
        return video

    rec.finish = finish
    m.mix_mode = "counter"
    m.mix_snips = [(1, 2), (2, 2), (3, 5), (4, 5)]
    m.keep_only = {}
    m.mixture.read_counter = lambda hud, cell: cell
    m.mixture.tail_cells = lambda *args: [(4.5, 4), (5, 4), (5.5, 5), (6, 5)]
    m.update(None, im, can_read=True)
    no_live_reads = not m.mix_values
    tick[0] = 6
    m.update("summary", im, can_read=False)
    waits_for_summary = not m.mix_values
    tick[0] = 7
    m.update("summary", im, can_read=True)
    tick[0] = 9
    m.update("summary", im, can_read=True)
    clipped = []
    with patch.object(match_recording.highlights, "keep_only", side_effect=lambda *a, **kw:
                      clipped.extend(json.loads(sidecar.read_text(encoding="utf-8"))["events"])):
        m._finish()
        for worker in m.workers:
            worker.join()
        # 录像已存好，但玩家已切出游戏，后续截图认不出大厅或结算画面。
        im.active = True
        m.update(None, im, can_read=True)
        no_reads_during_match = not json.loads(sidecar.read_text(encoding="utf-8"))["events"]
        im.active = False
        m.update(None, im, can_read=False)
        no_reads_during_summary = not json.loads(sidecar.read_text(encoding="utf-8"))["events"]
        ordinary = {"snips": [(1, 0)], "values": [], "next": 0, "finished": Event(), "path": None}
        ordinary["finished"].set()
        m.pending.insert(0, ordinary)
        m.update(None, im, can_read=True)
        idle_events = json.loads(sidecar.read_text(encoding="utf-8"))["events"]
        ordinary_waits_for_lobby = bool(m.pending) and m.pending[0] is ordinary and ordinary["next"] == 0
        m.close()
    events = json.loads(sidecar.read_text(encoding="utf-8"))["events"]

    # 混合模式的小图是数组，排位的存档则是带坐标的 Snip，两种都要能跨重启读。
    pending_video = tmp / "mix-pending.mp4"
    pending_video.touch()
    pending_video.with_suffix(".json").write_text('{"events": []}', encoding="utf-8")
    m.pending = [{
        "snips": [(4, np.array([[4]], dtype=np.uint8)), (5, np.array([[4]], dtype=np.uint8))],
        "values": [(1, {"kills": 2}), (2, {"kills": 2})], "next": 0, "mix_counter": True,
        "path": pending_video, "finished": Event(),
        "keep_only": None, "ffmpeg": None, "out_dir": tmp, "limit": 10 ** 9,
    }]
    m.pending[0]["finished"].set()
    m._save_pending()
    resumed = match_recording.MatchRecorder(lambda _: None, settings=dict, data_dir=tmp)
    resumed._prepare_mixture()
    resumed.mixture.read_counter = lambda hud, cell: int(cell[0, 0])
    resumed._read_for(2)
    restored_events = json.loads(pending_video.with_suffix(".json").read_text(encoding="utf-8"))["events"]
    ready_video = tmp / "mix-ready.mp4"
    ready_video.touch()
    ready_video.with_suffix(".json").write_text('{"events": []}', encoding="utf-8")
    m.pending = [{"snips": [], "values": [(1, {"kills": 1}), (2, {"kills": 1})], "next": 0,
                  "mix_counter": True, "mix_from_opening": True, "path": ready_video, "finished": Event(),
                  "keep_only": None, "ffmpeg": None, "out_dir": tmp, "limit": 10 ** 9}]
    m.pending[0]["finished"].set()
    m._save_pending()
    ready = match_recording.MatchRecorder(lambda _: None, settings=dict, data_dir=tmp)
    ready._read_for(2)
    ready_events = json.loads(ready_video.with_suffix(".json").read_text(encoding="utf-8"))["events"]
    return {
        "混合计数不在对局中读，总结读数优先": no_live_reads and waits_for_summary,
        "成片补读前不发布暂定的击杀数字": not first_events,
        "离开结算后空闲时跳过普通局补写混合击杀": (
            no_reads_during_match and no_reads_during_summary and ordinary_waits_for_lobby
            and bool(idle_events) and idle_events == events),
        "终局补查能纠正误标，自动裁切使用最终的标记": (
            [(e["t"], e["kills"], e["count"]) for e in events] == [(4.5, 4, 2), (5.5, 5, 1)]
            and clipped == events),
        "关掉再打开后，混合模式也能沿用上游机制接着补标": (
            not resumed.pending and restored_events == [{"t": 4, "kind": "kill", "kills": 4, "count": 2}]),
        "重启后已经读完的击杀也能直接补写，并保留开局基准": (
            not ready.pending and ready_events == [{"t": 1, "kind": "kill", "kills": 1, "count": 1}]),
    }


def mixtape_tail_handoff_checks(tmp):
    import match_recording

    video = tmp / "mix-tail-handoff.mp4"
    video.touch()
    sidecar = video.with_suffix(".json")
    sidecar.write_text('{"events": []}', encoding="utf-8")
    m = match_recording.MatchRecorder(lambda _: None, settings=dict, data_dir=tmp)
    m._prepare_mixture()
    m.mixture.read_counter = lambda hud, cell: cell
    samples = [(1.0, 0), (1.3, 0)]

    class TailFinishesDuringRead:
        def is_set(self):
            if len(samples) == 2:
                samples.extend([(2.0, 1), (2.3, 1)])
            return True

    m.pending.append({"snips": samples, "values": [], "next": 0, "path": video, "mix_counter": True,
                      "finished": TailFinishesDuringRead(), "keep_only": None})
    m._read_for(1)
    still_pending = bool(m.pending)
    m._read_for(1)
    events = json.loads(sidecar.read_text(encoding="utf-8"))["events"]
    return {"读完局内样本时后台恰好交付片尾样本，也读完末杀再出队": (
        still_pending and not m.pending and events == [{"t": 2.0, "kind": "kill", "kills": 1, "count": 1}])}


def partial_marks_checks(tmp):
    """录制提前停下时，只写成片内的标记，两个自动清理入口都要留下原片。"""
    from threading import Event
    from unittest.mock import patch

    import match_recording

    checks = {}
    for mode, stopped_early in (("highlights", True), ("filtered", True), ("highlights", False), ("filtered", False)):
        name = f"partial-marks-{mode}-{stopped_early}"
        video = tmp / f"{name}.mp4"
        video.touch()
        sidecar = video.with_suffix(".json")
        recorder.write_sidecar(video, {"duration": 10.0, "obs": {"stopped_early": stopped_early}, "events": []})
        logs = []
        m = match_recording.MatchRecorder(logs.append, settings=dict, data_dir=tmp, engine=QUIET_ENGINE)
        finished = Event()
        finished.set()
        values = [(t, {"kills": k}) for t, k in ((0, 0), (0.3, 0), (2, 1), (2.3, 1), (9.9, 1), (10.1, 2), (10.4, 2))]
        m.pending.append({
            "path": video, "finished": finished, "next": 0, "snips": [], "values": values, "mix_counter": True,
            "mix_from_opening": True, "ffmpeg": "模拟 FFmpeg", "out_dir": tmp, "limit": 10 ** 9,
            "keep_only": {"kill": {"on": True, "before": 30, "after": 10}} if mode == "highlights" else None,
            "keep_rules": {"enabled": True, "events": ["kill"], "min_kills": 2} if mode == "filtered" else None,
        })
        clipped = []

        def save(_ffmpeg, _path, _picked, _log):
            clipped.extend(json.loads(sidecar.read_text(encoding="utf-8"))["events"])
            return [video.with_name(f"{name}-clip.mp4")]

        with patch.object(match_recording.highlights, "save", side_effect=save):
            m._read_for(1)
            m.close()
        persisted = json.loads(sidecar.read_text(encoding="utf-8"))["events"] if sidecar.exists() else []
        checks[f"标记部分在成片之外时，保留整局并报告实际标记数（{mode}, {stopped_early}）"] = (
            video.exists() and [event["kills"] for event in persisted] == [1]
            and ("标上了 1 次" in " ".join(logs) or "写入了 1/2" in " ".join(logs))
            and (mode != "highlights" or clipped == persisted))
    return checks


def mixtape_uncertain_checks(tmp):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import patch

    import highlights
    import match_recording

    FakeRecording.made, FakeRecording.fail = [], None
    checks = {}
    cases = [
        ("tail-error", [0, 0], None, True, True, []),
        ("tail-without-counter", [0, 0], None, False, True, []),
        ("tail-before-terminal", [0, 0], None, False, True, []),
        ("tail-just-before-terminal", [0, 0], None, False, True, []),
        ("ocr-unreadable", [None, None], None, False, True, []),
        ("partial-ocr", [0, 0, None, None], None, False, True, []),
        ("unexplained-count", [0, 0, 7, 7], None, False, True, []),
        ("unknown-baseline", [1, 1], None, False, True, []),
        ("known-zero", [0, 0], None, False, False, []),
        ("first-kill", [1, 1], ("子弹时间", "counter"), False, True, [1]),
        ("delayed-drop", [3, 3], ("子弹时间", "counter"), False, True, []),
        ("interrupted-counts", [0, 0, 1, None, 2, 2], None, False, True, [2]),
        ("unconfirmed-intermediate", [0, 0, 1, 2, 2], None, False, True, [2]),
        ("decreasing-confirmed-counts", [0, 0, 2, 2, 1, 1, 3, 3], None, False, True, [1, 3]),
        ("clip-cannot-cover-gap", [0, 0, 2, 2], None, False, True, [2]),
        ("unconfirmed-early-increase", [0, 0, 1, 0, 1, 1], None, False, True, [1]),
        ("clip-covers-counter-change", [0, 0, 2, 2], None, False, False, []),
        ("assist-only-unverified", [0, 0], None, False, True, []),
        ("keep-filter-unknown-tail", [0, 0], None, False, True, []),
        ("keep-filter-verified-zero", [0, 0], None, False, False, []),
        ("keep-filter-unknown-assists", [0, 0], None, False, True, []),
    ]
    for name, counts, opening, tail_error, stays, kills in cases:
        logs = []
        tick = [0]
        settings = {"recording_enabled": True, "recording_start": "drop" if name == "delayed-drop" else "select"}
        with patch.object(recorder, "find_ffmpeg", return_value=None):
            m = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp,
                                              factory=FakeRecording, find_pid=lambda: 1, clock=lambda: tick[0],
                                              engine=QUIET_ENGINE)
            im = FakeInMatch()
            im.saw_start = True
            m.update("match_start", im, opening=opening)
            if name == "delayed-drop":
                tick[0] = 90
                im.own_view, im.active, im.started = True, True, 90
                m.update(None, im)
        video = tmp / f"{name}.mp4"
        sidecar = video.with_suffix(".json")

        def finish(info):
            video.touch()
            sidecar.write_text(json.dumps({"duration": 60, "events": active.events}), encoding="utf-8")
            return video

        active = m.rec
        active.finish = finish
        m.rec.ffmpeg = "unused-for-empty-events"
        m.mix_mode = "counter"
        ticks = {
            "clip-cannot-cover-gap": (1, 1.3, 40, 40.3),
            "unconfirmed-early-increase": (1, 1.3, 2, 40, 41, 41.3),
        }.get(name, [1 + i * 0.3 for i in range(len(counts))])
        m.mix_snips = list(zip(ticks, counts))
        m.mixture.read_counter = lambda hud, cell: cell
        clipped = name in ("interrupted-counts", "unconfirmed-intermediate", "decreasing-confirmed-counts",
                           "clip-cannot-cover-gap", "clip-covers-counter-change", "unconfirmed-early-increase")
        if (tail_error or clipped or name.startswith("keep-filter-")
                or name in ("tail-without-counter", "tail-before-terminal", "tail-just-before-terminal", "known-zero", "assist-only-unverified")):
            m.mix_end = 42 if ticks[-1] >= 40 else 5
            m.mix_geometry = ((1080, 1920), 16 / 9, (0, 0, 0, 0))
        kind = "assist" if name == "assist-only-unverified" else "kill"
        m.keep_only = None if kills and not clipped else {kind: {"on": True, "before": 1, "after": 1}}
        tail_samples = {"tail-without-counter": [], "tail-before-terminal": [(3, 0), (3.3, 0)],
                        "tail-just-before-terminal": [(4.5, 0), (4.9, 0)],
                        "assist-only-unverified": [], "known-zero": [(5, 0), (5.3, 0)]}
        if name.startswith("keep-filter-"):
            m.keep_only = None
            keep_kind = "assist" if name.endswith("assists") else "kill"
            m.keep_rules = {"enabled": True, "events": [keep_kind], "min_kills": 1}
            tail_samples[name] = [] if name.endswith("tail") else tail_samples["known-zero"]
        if clipped:
            tail_samples[name] = [(m.mix_end, counts[-1]), (m.mix_end + 0.3, counts[-1])]
        tail = (patch.object(m.mixture, "tail_cells", return_value=tail_samples[name])
                if name in tail_samples else nullcontext())
        save = patch.object(highlights, "save", return_value=[tmp / f"{name}-clip.mp4"]) if clipped else nullcontext()
        with patch.object(recorder, "run_ffmpeg", return_value=(None, "超时")), tail, save:
            m.close()
        events = json.loads(sidecar.read_text(encoding="utf-8"))["events"] if sidecar.exists() else []
        checks[f"混合击杀核对后按证据保留成片和标记（{name}）"] = (
            video.exists() == stays and [e["kills"] for e in events] == kills
            and (not tail_error or any("超时" in msg for msg in logs)))

    settings["recording_start"] = "select"
    m = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp, factory=FakeRecording,
                                      engine=QUIET_ENGINE)
    with patch.object(recorder, "find_ffmpeg", return_value=None):
        m.update("match_start", FakeInMatch(), opening=("控制", "control"))
    video, sidecar = tmp / "control-ocr-error.mp4", tmp / "control-ocr-error.json"
    active = m.rec

    def fail_align(*args, **kwargs):
        raise RuntimeError("模拟播报校时故障")

    def finish_control(info, *, align_events):
        align_events(0)
        return finish(info)

    m.rec.finish = finish_control
    m.rec.ffmpeg = "unused-for-empty-events"
    m.keep_only = {"kill": {"on": True, "before": 1, "after": 1}}
    m.control_feed = SimpleNamespace(names=[1], notices=[1], losses=[], keep_transition=lambda: None, align=fail_align)
    m.close()
    checks["控制播报校时出错时保留整局"] = video.exists() and any("模拟播报校时故障" in msg for msg in logs)

    m = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp, factory=FakeRecording,
                                      engine=QUIET_ENGINE)
    with patch.object(recorder, "find_ffmpeg", return_value=None):
        m.update("match_start", FakeInMatch(), opening=("控制", "control"))
    video, sidecar = tmp / "control-partial.mp4", tmp / "control-partial.json"
    clip = tmp / "control-partial-clip.mp4"
    active = m.rec
    active.mark("kill")
    active.finish = finish
    m.rec.ffmpeg = "unused-for-mock-clips"
    m.keep_only = {"kill": {"on": True, "before": 1, "after": 1}}
    with patch.object(highlights, "save", return_value=[clip]) as save:
        m.close()
    checks["控制只确认到部分击杀时仍剪高光并保留整局"] = save.called and video.exists()

    m = match_recording.MatchRecorder(logs.append, settings=lambda: settings, data_dir=tmp, factory=FakeRecording,
                                      engine=QUIET_ENGINE)
    with patch.object(recorder, "find_ffmpeg", return_value=None):
        m.update("match_start", FakeInMatch(), opening=("控制", "control"))
    video, sidecar = tmp / "control-keep-unverified.mp4", tmp / "control-keep-unverified.json"
    active = m.rec
    active.finish = finish
    m.keep_rules = {"enabled": True, "events": ["kill"], "min_kills": 1}
    m.close()
    checks["控制个人击杀无整局计数，按条件保留时不将未知当成零杀"] = video.exists()
    return checks


def mixtape_tail_layout_checks(ffmpeg, video):
    """带游戏黑边的 4:3 截图等比居中到 16:9 成片，片尾按实际像素补查。"""
    import cv2
    from mixtape_recording import MixtapeHud

    detector = MixtapeHud(recorder.load_rules()["mixtape"])
    detector.counter_cell = lambda gray: gray  # 保留实际解出来的裁片，以便和整帧对照
    geometry = ((1440, 1920), 4 / 3, (0, 120 / 1440, 0, 120 / 1440))
    samples = detector.tail_cells(ffmpeg, video, {"duration": 1}, 0, geometry)
    reader = cv2.VideoCapture(str(video))
    try:
        ok, frame = reader.read()
    finally:
        reader.release()
    if not ok or not samples:
        return {"混合模式片尾补查能解出带黑边的正确区域": False}
    # 640×360 成片中，两侧各留 80 像素。游戏黑边还会把计数栏下移 30 像素。
    expected = cv2.resize(cv2.cvtColor(frame[41:51, 497:551], cv2.COLOR_BGR2GRAY), (217, 40))
    stamp, result = samples[0]
    error = np.abs(result.astype(float) - expected).mean()
    return {"混合模式片尾补查能解出带黑边的正确区域": abs(stamp) < 0.05 and error < 12}


def match_highlight_checks(tmp):
    """录制模式"只录高光"接进记录程序：什么时候剪（击杀读完以后）、整局录像时不剪、停止记录时也剪完。"""
    import highlights
    import match_recording
    out, logs, clock = {}, [], [0.0]
    settings = {"recording_enabled": True, "recording_mode": "highlights", "recording_start": "select"}
    calls = []

    def fake_keep_only(ffmpeg, video, picked, log=print):
        kinds = [e["kind"] for e in json.loads(Path(video).with_suffix(".json").read_text(encoding="utf-8"))["events"]]
        calls.append({"video": video, "picked": picked, "kinds": kinds})
        return []

    def play(snips, lobby=True, close=True):
        """打一局：snips=True 时对局中击杀那一格变一次（回大厅才读）。返回 (MatchRecorder, 读之前剪了几次)。"""
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=tmp, factory=FakeRecording,
                                          clock=lambda: clock[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        im = FakeInMatch()
        cells = {"a": np.zeros((28, 26), np.uint8), "b": np.full((28, 26), 255, np.uint8)}
        current = [None]
        im.hud.kp_snip = lambda frame: current[0]
        im.hud.kp_cells = lambda snip: {"kills": cells[snip[0]], "assists": None}
        im.hud.read_kp = lambda snip: {"kills": snip[1], "assists": None}
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}
        clock[0] += 0.3
        im.saw_start = True  # InMatchWatcher 看到开局画面
        m.update("match_start", im)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / f"hl-match-{len(calls)}-{clock[0]:.0f}" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"0")
        video.with_suffix(".json").write_text(json.dumps({"first_frame": 0.0, "events": []}), encoding="utf-8")
        rec.finish = lambda info: video
        for item in ([("a", 0), ("b", 1)] if snips else []):  # 右上角击杀那一格：0 → 1
            current[0] = item
            im.tops = list(im.tops) + [item]
            clock[0] += 0.3
            m.update(None, im, frame="截图")
        im.done, im.active = True, False
        for seconds in (0.3, 3.5):
            clock[0] += seconds
            m.update("summary", im)
        for w in m.workers:
            w.join(5)
        before = len(calls)
        if lobby:
            for _ in range(3):
                clock[0] += 0.3
                m.update("lobby", im)
            for w in m.workers:
                w.join(5)
        if close:
            m.close()
        return m, before

    real = highlights.keep_only
    highlights.keep_only = fake_keep_only
    try:
        play(snips=False)
        out["只录高光、这一局没有要读的击杀：MP4 拼好就剪，勾了哪些事件按开录时的设置"] = (
            len(calls) == 1 and calls[0]["picked"] == highlights.choices({}))
        calls.clear()
        _, before = play(snips=True)
        out[f"只录高光、有击杀要读：结算画面上不剪，回到大厅读完、标上击杀以后才剪（剪的时候 .json 里已经有 {calls[0]['kinds'] if calls else None}）"] = (
            before == 0 and len(calls) == 1 and calls[0]["kinds"] == ["kill"])
        calls.clear()
        _, before = play(snips=True, lobby=False)
        out["只录高光、没回大厅就停止记录：停止时读完击杀、剪完"] = before == 0 and len(calls) == 1
        calls.clear()
        settings.pop("recording_mode")
        play(snips=True)
        play(snips=False)
        out["整局录像（默认）：不剪"] = calls == []
    finally:
        highlights.keep_only = real
    return out


def sidecar_checks(tmp, ffmpeg=None, video=None):
    """反馈版 #12（2026-12-01 用户定的）：录像旁边的 .json、.jpg 设成隐藏文件（录像页要用，不能删）。Windows 上覆盖写一个
    隐藏文件会被拒绝，所以写 .json 都走 recorder.write_sidecar；以前录的在清理时藏起来；隐藏的照样删得掉。
    有 ffmpeg 和测试录像时再试缩略图：截好是隐藏的，再截一张（覆盖）照样成。"""
    import match_recording
    out = {}
    base = tmp / "sidecar"
    month = base / "2026-12"
    month.mkdir(parents=True, exist_ok=True)
    if ffmpeg and video:
        thumb_video = month / "thumb.mp4"
        shutil.copy(video, thumb_video)
        first = recorder.make_thumbnail(ffmpeg, thumb_video, 1.0)
        hidden_first = first is not None and recorder.is_hidden(first)
        second = recorder.make_thumbnail(ffmpeg, thumb_video, 2.0)
        out["缩略图（.jpg）截好是隐藏的；已经有一张隐藏的，再截一张照样成（还是隐藏）"] = (
            hidden_first and second is not None and recorder.is_hidden(second))
        return out
    clip = month / "2026-12-01_120000_排位_恶灵.mp4"
    clip.write_bytes(b"0")
    sidecar = recorder.write_sidecar(clip, {"first_frame": 0.0, "events": []})
    hidden = recorder.is_hidden(sidecar)
    recorder.write_sidecar(clip, {"first_frame": 0.0, "events": [], "again": 1})
    again = json.loads(sidecar.read_text(encoding="utf-8")).get("again") == 1 and recorder.is_hidden(sidecar)
    added = match_recording.add_events(clip, [{"t": 2.0, "kind": "kill", "kills": 1, "count": 1}])
    events = json.loads(sidecar.read_text(encoding="utf-8"))["events"]
    out[f"写 .json 以后是隐藏的；已经隐藏的再写照样写得进；回大厅读完击杀往里加事件也行（{events}），还是隐藏"] = (
        hidden and again and added and [e["kind"] for e in events] == ["kill"] and recorder.is_hidden(sidecar))
    old = month / "2026-11-30_120000_匹配_恶灵.mp4"
    old.write_bytes(b"0")
    old.with_suffix(".json").write_text("{}", encoding="utf-8")
    old.with_suffix(".jpg").write_bytes(b"\xff\xd8")
    before = recorder.is_hidden(old.with_suffix(".json"))
    removed = recorder.enforce_limit(base, 10 ** 9, log=lambda s: None)
    after = recorder.is_hidden(old.with_suffix(".json")) and recorder.is_hidden(old.with_suffix(".jpg"))
    gone = recorder.enforce_limit(base, 0, log=lambda s: None)
    left = sorted(p.name for p in month.glob("*"))
    out[f"以前录的（没隐藏）：录完一局清理时藏起来；超过上限删最旧的时，隐藏的 .json、.jpg 照样一起删掉（剩 {left}）"] = (
        not before and removed == [] and after and len(gone) == 2 and left == [])
    return out


def backlog_checks(tmp):
    """只录高光、一局打完不回大厅直接排下一局（反馈版 #35、#43，2026-12-01）：读不完的击杀越攒越多。
    大厅里每截一张读一会儿（不是只读 2 块）；停止记录时读不完的存到硬盘上，下次记录时回到大厅接着读、接着剪。
    存下的击杀那一行用真的 hud.Snip（存到硬盘上再读回来，裁出来的图要一模一样）。"""
    import highlights
    import hud
    import match_recording
    out, logs, clock, calls = {}, [], [0.0], []
    data = tmp / "backlog"
    settings = {"recording_enabled": True, "recording_mode": "highlights", "recording_start": "select"}
    base = [1920, 1080]
    roi = [1500, 60, 120, 30]  # 击杀那一行里的一小块（基准坐标）

    def frame_with(kills):  # 截图：击杀那一行的左上角那个像素写着击杀数（假的 read_kp 读它）
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[60:200, 1400:1900] = (np.arange(140 * 500 * 3).reshape(140, 500, 3) % 251).astype(np.uint8)
        frame[60, 1400] = kills
        return frame

    def fake_keep_only(ffmpeg, video, picked, log=print):
        kinds = [e["kind"] for e in json.loads(Path(video).with_suffix(".json").read_text(encoding="utf-8"))["events"]]
        calls.append({"video": Path(video).name, "kinds": kinds})
        return []

    def make():
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=data,
                                             factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 1,
                                             engine=QUIET_ENGINE)

    def fake_hud(im):
        im.hud.kp_snip = lambda frame: hud.Snip(frame, [1400, 60, 500, 140], base)
        im.hud.kp_cells = lambda snip: {"kills": np.full((28, 26), 255 if snip.img[0, 0, 0] % 2 else 0, np.uint8),
                                        "assists": None}  # 击杀数单双交替：每涨一次那一格都算变了
        im.hud.read_kp = lambda snip: {"kills": int(snip.img[0, 0, 0]) if isinstance(snip, hud.Snip) else None,
                                       "assists": None}
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}

    def play(m, name, kills, im=None):
        """打一局（不回大厅）：对局中击杀数从 0 一个个涨到 kills，每涨一次存一块。"""
        im = im or FakeInMatch()
        fake_hud(im)
        im.started, im.tops = None, []  # 和 InMatchWatcher 一样：开局画面时还不知道是哪一局
        clock[0] += 0.3
        im.saw_start = True
        m.update("match_start", im)
        im.started, im.active, im.state, im.done = name, True, "存活", False
        rec = FakeRecording.made[-1]
        video = data / "recordings" / f"{name}.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"0")
        video.with_suffix(".json").write_text(json.dumps({"first_frame": 0.0, "events": []}), encoding="utf-8")
        rec.finish = lambda info: video
        for k in range(kills + 1):
            im.tops = list(im.tops) + [k]
            clock[0] += 0.3
            m.update(None, im, frame=frame_with(k))
        im.done, im.active = True, False
        for seconds in (0.3, 3.5):
            clock[0] += seconds
            m.update("summary", im)
        for w in m.workers:
            w.join(5)
        return im, video

    real = highlights.keep_only
    highlights.keep_only = fake_keep_only
    try:
        # 1) 大厅里一张截图就读完：两局各存了 12 块（以前每张读 2 块要 12 张），一张大厅截图读完两局、剪完两局
        m = make()
        im, _ = play(m, "第1局", 11)
        play(m, "第2局", 11, im)
        stored = [len(j["snips"]) for j in m.pending]
        clock[0] += 0.3
        m.update("lobby", im)
        for w in m.workers:
            w.join(5)
        out[f"大厅里每截一张读一会儿：两局各存了 {stored} 块，一张大厅截图就读完两局、剪完两局（{[c['video'] for c in calls]}）"] = (
            stored == [12, 12] and not m.pending and [c["video"] for c in calls] == ["第1局.mp4", "第2局.mp4"]
            and all(c["kinds"].count("kill") == 11 for c in calls))
        m.close()
        calls.clear()

        # 2) 三局都没回大厅就关游戏，停止记录时只来得及读（这里设成 0 秒）：存到硬盘上，录像先整局留着
        m = make()
        im, _ = play(m, "第3局", 3)
        _, deleted = play(m, "第4局", 2, im)
        play(m, "第5局", 1, im)
        m.rules = {**m.rules, "kills": {**m.rules["kills"], "close_seconds": 0}}
        m.close()
        saved = sorted(f.name for f in (data / match_recording.PENDING_DIR).glob("*"))
        out[f"停止记录时读不完：存到 recording_pending（{saved}），日志里说下次接着读，这时还没剪"] = (
            saved == ["第3局.npz", "第4局.npz", "第5局.npz"] and calls == []
            and any("还有 3 局的击杀没读完" in line for line in logs))

        # 3) 下次记录：读回来，玩家在录像页删了的那局不要；回到大厅接着读、标上击杀、剪完，存的文件删掉
        deleted.unlink()
        logs.clear()
        m = make()
        loaded = [Path(j["path"]).name for j in m.pending]
        im = FakeInMatch()
        fake_hud(im)
        m.hud = im.hud
        clock[0] += 0.3
        m.update("lobby", im)
        for w in m.workers:
            w.join(5)
        left = sorted(f.name for f in (data / match_recording.PENDING_DIR).glob("*"))
        events = json.loads((data / "recordings" / "第3局.json").read_text(encoding="utf-8"))["events"]
        out[f"下次记录：读回来（{loaded}，删了的那局不要），回到大厅接着读、标上击杀（{[e.get('kills') for e in events]}）、"
            f"剪完（{[c['video'] for c in calls]}），存的文件删掉（剩 {left}）"] = (
            loaded == ["第3局.mp4", "第5局.mp4"] and [e.get("kills") for e in events] == [1, 2, 3]
            and [c["video"] for c in calls] == ["第3局.mp4", "第5局.mp4"] and left == [] and not m.pending
            and any("上次还有 2 局的击杀没读完" in line for line in logs))
        m.close()

        # 4) 存到硬盘上再读回来的那一块：裁出来的图和原来的一模一样（换算存的是算好的数）
        snip = hud.Snip(frame_with(7), [1400, 60, 500, 140], base)
        back = match_recording.snip_from(json.loads(json.dumps(match_recording.snip_state(snip))), snip.img.copy())
        out["存到硬盘上的那一块读回来，按基准坐标裁出来的图和原来一模一样"] = (
            np.array_equal(back.crop(roi), snip.crop(roi)) and np.array_equal(back.gray(roi), snip.gray(roi)))

        # 5) 还没读完时玩家在录像页删了那一局：不剪、不说"没有 .json"
        calls.clear()
        logs.clear()
        m = make()
        im, video = play(m, "第6局", 2)
        video.unlink()
        video.with_suffix(".json").unlink()
        clock[0] += 0.3
        m.update("lobby", im)
        for w in m.workers:
            w.join(5)
        out["还没读完击杀时那一局在录像页删了：读完不剪，日志里不说'没有 .json，切不了'"] = (
            calls == [] and not m.pending and not any(".json" in line for line in logs))
        m.close()
    finally:
        highlights.keep_only = real
    return out


WINDOW_CHILD = r"""
import tkinter as tk
root = tk.Tk()
root.title("Evo 录像测试窗口")
root.geometry("400x300+40+40")
root.configure(bg="#3060c0")
root.after(8000, root.destroy)
print("ready", flush=True)
root.mainloop()
"""


def knock_checks():
    """hud.knock：在中间那条横带里找"击倒"两个字（参照图贴到不同的位置都找得到），没有就是 None。"""
    import numpy as np
    import hud
    reader = hud.Hud(None)
    k = reader.cfg["knock"]
    tpl = reader.knock_template
    out = {}
    if tpl is None:
        return {"中间那一行的'击倒'：有参照图 config/templates/hud/knock.png": False}
    found = []
    for at in (300, 450):  # 名字长短不同，这一行左右挪
        frame = np.full((1080, 1920, 3), 30, np.uint8)
        x0, y0 = k["band"][0] + at, k["band"][1] + 31
        frame[y0:y0 + tpl.shape[0], x0:x0 + tpl.shape[1]] = tpl[:, :, None]
        found.append(reader.knock(frame))
    blank = reader.knock(np.full((1080, 1920, 3), 30, np.uint8))
    out[f"中间那一行的'击倒'：贴在横带里不同的位置都找得到（{found}），没有时是空"] = (
        found[0] is not None and abs(found[0] - 300) <= 2 and found[1] is not None and abs(found[1] - 450) <= 2
        and blank is None)
    helper = reader.knock_assist_template
    if helper is None:
        out["助攻击倒：有参照图 config/templates/hud/knock_assist.png"] = False
        return out
    frame = np.full((1080, 1920, 3), 30, np.uint8)
    x0, y0 = k["band"][0] + 400, k["band"][1] + 31
    frame[y0:y0 + tpl.shape[0], x0:x0 + tpl.shape[1]] = tpl[:, :, None]
    plain = reader.knock_assist(frame, reader.knock(frame))
    frame[y0:y0 + helper.shape[0], x0 - 73:x0 - 73 + helper.shape[1]] = helper[:, :, None]  # "助攻"在"击倒"左边 73 像素
    with_helper = reader.knock_assist(frame, reader.knock(frame))
    out[f"助攻击倒：'击倒'左边贴上'助攻'才算（没贴 {plain}、贴了 {with_helper}）"] = plain is False and with_helper is True
    return out


def window_checks():
    """开一个测试窗口：按进程号找到它（不打开那个进程）。内置 OBS 认这个窗口的事在 test_obs_engine。"""
    base = getattr(sys, "_base_executable", sys.executable)  # 虚拟环境的 python.exe 会再开一个真正的 Python：窗口在那个进程里
    child = subprocess.Popen([base, "-c", WINDOW_CHILD], stdout=subprocess.PIPE, text=True)
    try:
        child.stdout.readline()
        time.sleep(0.5)
        hwnd = recorder.find_window(child.pid)
        nobody = recorder.find_window(4)  # System 进程：没有窗口
    finally:
        child.kill()
    return {f"找窗口：按进程号找到测试窗口（{hwnd}）；没有窗口的进程返回空": bool(hwnd) and nobody is None}


JOB_CHILD = r"""
import subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import process_info
p = subprocess.Popen([sys.argv[2], "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi", "-i", "testsrc2=r=5",
                      "-f", "null", "-"], stdin=subprocess.DEVNULL)
print(p.pid, process_info.kill_with_me(p), flush=True)
time.sleep(60)
"""


def black_checks(ffmpeg, tmp):
    """录完看是不是整段全黑（recorder.black_video，2026-12-05 方案 D）：合成全黑、深灰、测试图案三段（显卡编码，每 2 秒一个关键帧），
    再加 AV1 的全黑（编得了时）。"""
    out = {}
    folder = tmp / "black"
    folder.mkdir(parents=True, exist_ok=True)

    def make(name, picture, codec="h264"):
        video = folder / f"{name}.mp4"
        for encoder in TEST_ENCODERS[codec]:
            code, _ = recorder.run_ffmpeg(ffmpeg, ["-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{picture}s=1280x720:r=60:d=12",
                                                   "-c:v", encoder, "-b:v", "6M", "-g", "120", "-pix_fmt", "yuv420p", str(video)],
                                          timeout=120)
            if code == 0 and video.exists():
                return video
        return None

    videos = {name: make(name, picture) for name, picture in
              (("black", "color=c=black:"), ("dark", "color=c=0x202020:"), ("pattern", "testsrc2="))}
    if None in videos.values():
        print("  （这台电脑上没有能用的显卡硬件编码器：跳过看黑屏的那些）")
        return out
    t = time.monotonic()
    got = {name: recorder.black_video(ffmpeg, video, 12.0) for name, video in videos.items()}
    took = time.monotonic() - t
    out[f"整段全黑：抽 {recorder.BLACK_SAMPLES} 帧都是黑的才算；深灰、测试图案读一帧就知道不是（{got}，一共 {took:.1f} 秒）"] = (
        got["black"] == {"black": True, "frames": recorder.BLACK_SAMPLES} and got["dark"] == {"black": False, "frames": 1}
        and got["pattern"] == {"black": False, "frames": 1} and took < 20)
    luma = recorder.frame_luma(ffmpeg, videos["black"], 6.0)
    out[f"一帧的亮度（showinfo 算的，平均和标准差）：全黑是 {luma}"] = luma is not None and luma[0] < 20 and luma[1] < 1
    out["读不出来不下结论：文件不在、没有 ffmpeg、时长是 0 都返回 None"] = (
        recorder.black_video(ffmpeg, folder / "没有这个.mp4", 12.0) is None
        and recorder.black_video(None, videos["black"], 12.0) is None and recorder.black_video(ffmpeg, videos["black"], 0) is None)
    av1 = make("black_av1", "color=c=black:", "av1")
    if av1 is not None:
        out["AV1 的全黑录像也看得出来"] = recorder.black_video(ffmpeg, av1, 12.0) == {
            "black": True, "frames": recorder.BLACK_SAMPLES}
    return out


def job_checks(ffmpeg):
    child = subprocess.Popen([sys.executable, "-c", JOB_CHILD, str(Path(recorder.__file__).parent), ffmpeg],
                             stdout=subprocess.PIPE, text=True)
    pid, ok = child.stdout.readline().split()
    alive_before = int(pid) in process_info.snapshot()
    child.kill()
    child.wait()
    time.sleep(1.5)
    return {"作业对象：开 ffmpeg 的程序被强行结束，ffmpeg 也跟着退": ok == "True" and alive_before
            and int(pid) not in process_info.snapshot()}


def keep_filter_checks(tmp):
    """整局录像按条件保留（2026-12-04）：默认全部保留；开启后满足任一勾选条件（吃鸡 / 击杀≥N / 击倒 / 助攻）留，
    落地成盒（0 杀未吃鸡）在读完击杀事件后自动删掉整局 MP4、.json、.jpg；无 .json 时不删；跨局 pending .npz 保留规则。"""
    import highlights
    import match_recording
    out = {}
    default = highlights.keep_rules({})
    bad = highlights.keep_rules({"recording_keep_rules": {"enabled": True, "events": [], "min_kills": 99}})
    custom = highlights.keep_rules({"recording_keep_rules": {"enabled": True, "events": ["champion", "kill", "nope"], "min_kills": 3}})
    out["整局保留条件解析：默认关闭（全部保留）；损坏或未勾任何一项自动关闭；min_kills 限在 1–20"] = (
        default == {"enabled": False, "events": ["champion", "kill"], "min_kills": 1}
        and bad["enabled"] is False and bad["min_kills"] == 1
        and custom == {"enabled": True, "events": ["champion", "kill"], "min_kills": 3})

    out["事件匹配：吃鸡 / 击杀（按 count 累加达到 min_kills）/ 击倒 / 助攻，满足任一项即保留，落地成盒不留"] = (
        highlights.matches_keep([], default) is True
        and highlights.matches_keep([{"kind": "dead"}], custom) is False
        and highlights.matches_keep([{"kind": "champion"}], custom) is True
        and highlights.matches_keep([{"kind": "kill", "count": 2}], custom) is False
        and highlights.matches_keep([{"kind": "kill", "count": 1}, {"kind": "kill", "count": 2}], custom) is True
        and highlights.matches_keep([{"kind": "knock"}], {"enabled": True, "events": ["knock"], "min_kills": 1}) is True
        and highlights.matches_keep([{"kind": "assist"}], {"enabled": True, "events": ["assist"], "min_kills": 1}) is True)

    logs = []
    v_drop = tmp / "keep-drop" / "match.mp4"
    v_drop.parent.mkdir(parents=True, exist_ok=True)
    v_drop.write_bytes(b"mp4")
    v_drop.with_suffix(".jpg").write_bytes(b"jpg")
    recorder.write_sidecar(v_drop, {"events": [{"t": 30, "kind": "dead"}]})
    v_win = tmp / "keep-win" / "match.mp4"
    v_win.parent.mkdir(parents=True, exist_ok=True)
    v_win.write_bytes(b"mp4")
    recorder.write_sidecar(v_win, {"events": [{"t": 600, "kind": "champion"}]})
    v_unfinished = tmp / "keep-unfinished" / "match_未完成.mp4"
    v_unfinished.parent.mkdir(parents=True, exist_ok=True)
    v_unfinished.write_bytes(b"mp4")
    r_drop = highlights.prune_unmatched(v_drop, custom, log=logs.append)
    r_win = highlights.prune_unmatched(v_win, custom, log=logs.append)
    r_unfin = highlights.prune_unmatched(v_unfinished, custom, log=logs.append)
    out["prune_unmatched：落地成盒删 MP4/.json/.jpg 并记日志；吃鸡的保留；没 .json 的未完成录像不删"] = (
        r_drop is False and not v_drop.exists() and not v_drop.with_suffix(".json").exists()
        and not v_drop.with_suffix(".jpg").exists() and any("没满足保留条件" in x and "整局删了" in x for x in logs)
        and r_win is True and v_win.exists() and r_unfin is True and v_unfinished.exists())

    # 接进 MatchRecorder：整局模式 + 只留吃鸡或击杀≥2；一局 0 杀没 snips 拼好就删，一局 2 杀读完 snips 后保留
    clock = [0.0]
    settings = {"recording_enabled": True, "recording_mode": "full", "recording_start": "select",
                "recording_keep_rules": {"enabled": True, "events": ["champion", "kill"], "min_kills": 2}}

    def run_one(kills_seq):
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=tmp / "keep-mr",
                                          factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        im = FakeInMatch()
        cells = {0: np.zeros((28, 26), np.uint8), 1: np.full((28, 26), 255, np.uint8)}
        current = [None]
        im.hud.kp_snip = lambda frame: current[0]
        im.hud.kp_cells = lambda snip: {"kills": cells[snip[0]], "assists": None}
        im.hud.read_kp = lambda snip: {"kills": snip[1], "assists": None}
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}
        clock[0] += 0.3
        im.saw_start = True
        m.update("match_start", im)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / "keep-mr" / f"m-{clock[0]:.0f}" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"mp4")
        recorder.write_sidecar(video, {"first_frame": 0.0, "events": []})
        rec.finish = lambda info: video
        for i, k in enumerate(kills_seq):
            current[0] = (i, k)
            im.tops = list(im.tops) + [current[0]]
            clock[0] += 0.3
            m.update(None, im, frame="截图")
        im.done, im.active = True, False
        for seconds in (0.3, 3.5):
            clock[0] += seconds
            m.update("summary", im)
        for w in m.workers:
            w.join(5)
        for _ in range(4):
            clock[0] += 0.3
            m.update("lobby", im)
        m.close()
        return video

    hot_drop = run_one([])  # 落地成盒，无击杀变化
    one_kill = run_one([0, 1])  # 1 杀 < min_kills=2，读完后删
    two_kills = run_one([0, 2])  # 2 杀 >= min_kills=2，保留
    out["接进记录程序：整局按条件保留时，落地成盒拼好即删、1 杀不够门槛读完击杀后删、达到 2 杀保留整局"] = (
        not hot_drop.exists() and not one_kill.exists() and two_kills.exists())

    # 读一块出错（read_kp 抛异常）不能当作 0 杀：属于"读不出来"，整局留着（原则 4）
    def run_unreadable():
        orig_read = im_hud_read = None
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(logs.append, settings=lambda: dict(settings), data_dir=tmp / "keep-mr",
                                          factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 1, engine=QUIET_ENGINE)
        im = FakeInMatch()
        cells = {0: np.zeros((28, 26), np.uint8), 1: np.full((28, 26), 255, np.uint8)}
        current = [None]
        im.hud.kp_snip = lambda frame: current[0]
        im.hud.kp_cells = lambda snip: {"kills": cells[snip[0]], "assists": None}

        def boom(snip):
            raise RuntimeError("识别引擎出错")
        im.hud.read_kp = boom
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}
        clock[0] += 0.3
        im.saw_start = True
        m.update("match_start", im)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / "keep-mr" / f"m-boom" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"mp4")
        recorder.write_sidecar(video, {"first_frame": 0.0, "events": []})
        rec.finish = lambda info: video
        for i, k in enumerate([0, 1]):  # 有击杀变化（会截 snips），但每次读都出错
            current[0] = (i, k)
            im.tops = list(im.tops) + [current[0]]
            clock[0] += 0.3
            m.update(None, im, frame="截图")
        im.done, im.active = True, False
        for seconds in (0.3, 3.5):
            clock[0] += seconds
            m.update("summary", im)
        for w in m.workers:
            w.join(5)
        for _ in range(4):
            clock[0] += 0.3
            m.update("lobby", im)
        m.close()
        return video

    unreadable = run_unreadable()
    out["读击杀出错时不当作 0 杀：判断不了保留条件，整局留着"] = unreadable.exists()

    # 已经读到满足条件的击杀（2 杀 >= min_kills=2）时，个别块读不出来不影响判断，照常保留
    out["已读到满足条件的击杀时，个别块读不出来也不用整局白留"] = (
        highlights.matches_keep([{"kind": "kill", "count": 2}],
                                {"enabled": True, "events": ["champion", "kill"], "min_kills": 2}) is True)

    return out


def main():
    print("录像共用的部分、剪高光、接进记录程序")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        checks = pure_checks(tmp)
        checks.update(highlight_checks())
        checks.update(match_checks(tmp))
        checks.update(recording_end_checks(tmp))
        checks.update(mixtape_recording_checks(tmp))
        checks.update(consecutive_mixtape_checks(tmp))
        checks.update(mixtape_exit_checks(tmp))
        checks.update(mixtape_resume_checks(tmp))
        checks.update(mixtape_opening_checks(tmp))
        checks.update(mixture_opening_without_hud_checks(tmp))
        checks.update(delayed_obs_opening_checks(tmp))
        checks.update(late_opening_after_own_hud_checks(tmp))
        checks.update(mixtape_last_playable_tail_checks(tmp))
        checks.update(control_recording_checks(tmp))
        checks.update(counter_replay_assist_checks(tmp))
        checks.update(control_consecutive_notice_checks(tmp))
        checks.update(control_feed_checks())
        checks.update(mixtape_publish_checks(tmp))
        checks.update(mixtape_tail_handoff_checks(tmp))
        checks.update(mixtape_uncertain_checks(tmp))
        checks.update(partial_marks_checks(tmp))
        checks.update(mode_filter_checks(tmp))
        checks.update(match_highlight_checks(tmp))
        checks.update(keep_filter_checks(tmp))
        checks.update(backlog_checks(tmp))
        checks.update(sidecar_checks(tmp))
        checks.update(knock_checks())
        ffmpeg = recorder.find_ffmpeg()
        if not ffmpeg:
            print("  （电脑上没有 ffmpeg：跳过真的录的那些）")
            return report(checks)
        checks.update(job_checks(ffmpeg))
        checks.update(black_checks(ffmpeg, tmp))
        checks.update(window_checks())
        video = make_test_video(ffmpeg, tmp / "hl")
        if video is None:
            print("  （这台电脑上没有能用的显卡硬件编码器：合成不了测试录像，跳过剪高光的那些）")
            return report(checks)
        checks.update(highlight_record_checks(ffmpeg, tmp, video))
        checks.update(mixtape_tail_layout_checks(ffmpeg, video))
        checks.update(sidecar_checks(tmp, ffmpeg, video))
        video = make_test_video(ffmpeg, tmp / "hl-av1", "av1")
        if video is not None:
            checks.update(highlight_record_checks(ffmpeg, tmp, video, "av1"))
        else:
            print("  （这台电脑的显卡编不了 AV1：跳过 AV1 剪高光的那些）")
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
