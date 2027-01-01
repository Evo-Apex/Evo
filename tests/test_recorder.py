"""录像共用的部分（code/recorder.py）、剪高光（highlights.py）、接进记录程序（match_recording.py）、作业对象（process_info）。

录一局本身在 test_obs_engine（内置 OBS）、test_obs（玩家自己的 OBS）。0.7.6 以前 Evo 自己用 ffmpeg 录（录 3 秒、断了重开、
声音对齐、B 帧、检测编码器、AV1 分段）的那几组，2026-11-30 换成内置 OBS 时和代码一起删了。
- 算码率、设置（画质、声音、自定义码率）、起文件名、超过上限删最旧的（快速剪辑的不删；_ 开头的临时文件夹不算录像）：不用 ffmpeg
- 跑 ffmpeg：限视频线程、降优先级、开省电限速（优先复用 handle）、限并发；超时、错误文本照旧
- 找 ffmpeg（2026-12-06）：设置里记的 `recording_ffmpeg` 不再读（别人塞一份设置就能决定跑哪个程序）；
  Evo 自带的、数据文件夹里的 `ffmpeg\ffmpeg.exe`、`EVO_FFMPEG`、PATH、winget 装的照旧找得到
- 接进记录程序（match_recording.py）：开关默认关；一局开始开录、事件（倒地、被扶起、成盒、被复活、冠军、击倒对手、击杀）、
  成盒观战时不记中间那一行的"击倒"（成盒那一刻起不记，被复活以后恢复；should_watch_knock）、
  右上角变了的时刻、结束再录 3 秒、同一局不重开、靶场不留、录不了只说一次
- 剪高光（highlights.py）：默认勾哪些、前后几秒，算片段（重叠的合成一段、开头挪到关键帧），按事件起名；
  片段存在录像根目录的「highlights」文件夹里（2026-12-06，老的还在整局旁边，两处都找得到、video_files 也列得到）；
  用 ffmpeg 合成一段像内置 OBS 录的测试录像（显卡编码、B 帧、每 2 秒一个关键帧、第 5 秒嘀一声）再剪：关键帧读得对、
  片段开头是关键帧、画面和原片逐帧一样、时长对、声音对得上；快速剪辑；只录高光确认没勾选事件也删，识别不全或切不成留着；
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
from unittest import mock

import numpy as np

from _bootstrap import evo_log_list
from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import paths
import process_info
import recorder

# 合成测试录像用的显卡编码器（按 N 卡、A 卡、Intel 试，用第一个编得了的），和内置 OBS 录的一样开 B 帧、每 2 秒一个关键帧
TEST_ENCODERS = {
    "h264": ["h264_nvenc", "h264_amf", "h264_qsv"],
    "hevc": ["hevc_nvenc", "hevc_amf", "hevc_qsv"],
    "av1": ["av1_nvenc", "av1_amf", "av1_qsv"],
}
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
    removed = recorder.enforce_limit(lib, 350)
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
    removed = recorder.enforce_limit(lib, 450)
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
    removed = recorder.enforce_limit(lib, 150)
    out[f"_ 开头的临时文件夹（内置 OBS 正在录的）不是录像：不列（{listed}）、不算进上限、不删"] = (
        listed == ["2026-11"] and removed == [] and (lib / "_recording_obs" / "2026-11-30 21-00-00.mp4").exists())
    # 2026-12-06：删不掉的那一条（面板正在放、玩家播放器开着这个 MP4）跳过，别让异常把调用方带走
    lib = tmp / "lib-locked"
    month = lib / "2026-11"
    month.mkdir(parents=True)
    for i, (name, size) in enumerate((("old", 300), ("new", 200))):
        video = month / f"{name}.mp4"
        video.write_bytes(b"\0" * size)
        t = time.time() - 1000 + i * 10
        os.utime(video, (t, t))
    with open(month / "old.mp4", "rb"):  # 开着不放：Windows 上删不掉这个文件
        locked_removed = recorder.enforce_limit(lib, 400)
    out[f"超过上限：删不掉的那一条跳过、后面照删（删了 {[p.name for p in locked_removed]}）"] = (
        [p.name for p in locked_removed] == ["new.mp4"] and (month / "old.mp4").exists()
        and not (month / "new.mp4").exists())
    # 好几个删不掉时日志只写一行（整个文件夹都删不掉时不至于每局刷几十行）
    for i, (name, size) in enumerate((("old2", 300), ("new2", 200))):
        video = month / f"{name}.mp4"
        video.write_bytes(b"\0" * size)
        t = time.time() - 500 + i * 10
        os.utime(video, (t, t))
    logs = evo_log_list()
    with open(month / "old.mp4", "rb"), open(month / "old2.mp4", "rb"):
        locked_removed = recorder.enforce_limit(lib, 400)
    stuck_lines = [line for line in logs if "删不掉" in line]
    out[f"好几个删不掉时日志只写一行（{len(stuck_lines)} 行，删了 {[p.name for p in locked_removed]}）"] = (
        [p.name for p in locked_removed] == ["new2.mp4"] and len(stuck_lines) == 1
        and "2 个删不掉" in stuck_lines[0] and "old.mp4" in stuck_lines[0] and "old2.mp4" in stuck_lines[0])

    # 2026-12-06：片段搬到「highlights」文件夹以后，硬盘上限这一套也得看得到它们——
    # 算进已用的空间、从最旧的删起，自己剪的（快速剪辑）照旧不删
    lib = tmp / "lib-highlights"
    import highlights  # 这个文件里都是用到时才导入（和别的检查函数一样）
    month, hl = lib / "2026-11", lib / highlights.HIGHLIGHT_DIR
    month.mkdir(parents=True)
    hl.mkdir(parents=True)
    for i, (path, size, meta) in enumerate([
            (hl / "a_击杀1.mp4", 300, {"highlight": {"of": "a.mp4", "kind": "kill"}}),   # 最旧：删
            (hl / "b_剪辑1.mp4", 200, {"highlight": {"of": "b.mp4", "kind": "edit"}}),   # 自己剪的：不删
            (month / "b.mp4", 100, {})]):
        path.write_bytes(b"\0" * size)
        path.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
        t = time.time() - 1000 + i * 10
        os.utime(path, (t, t))
    videos_hl = recorder.video_files(lib)
    listed_hl = sorted({p.parent.name for p in videos_hl})
    removed = recorder.enforce_limit(lib, 400)
    out[f"超过上限：「highlights」里的片段也列得到（{listed_hl}，{len(videos_hl)} 个）、算进已用的空间、"
        f"从最旧的删起，自己剪的照旧不删"] = (
        listed_hl == sorted({"2026-11", highlights.HIGHLIGHT_DIR}) and len(videos_hl) == 3
        and [p.name for p in removed] == ["a_击杀1.mp4"]
        and not (hl / "a_击杀1.json").exists() and recorder.kept(hl / "b_剪辑1.mp4")
        and (hl / "b_剪辑1.mp4").exists() and (month / "b.mp4").exists())
    return out


def ffmpeg_checks():
    """run_ffmpeg 限线程、降优先级、开省电限速（传 _handle 防 PID 复用）、限并发；source 默认 desktop 且校验非法值。"""
    out, made, throttled = {}, [], []
    out["Options.source 默认 window（只抓游戏窗口，2026-11-20 用户定的），仅接受 window/desktop，非法值回落 window"] = (
        recorder.Options().source == "window"
        and recorder.options_from({}).source == "window"
        and recorder.options_from({"recording_source": "desktop"}).source == "desktop"
        and recorder.options_from({"recording_source": "bogus"}).source == "window")

    class FakeProcess:
        def __init__(self, command, **kwargs):
            self.command, self.kwargs = command, kwargs
            self.pid, self._handle, self.returncode = 4321, 9876, 1
            made.append(self)

        def poll(self):
            return self.returncode

        def communicate(self, timeout=None):
            self.timeout = timeout
            return b"", b"ffmpeg error \xff"

        def kill(self):
            self.killed = True

    def fake_throttle(pid, handle=None):
        throttled.append((pid, handle))
        return False  # 限速失败也要照常跑完 ffmpeg

    with mock.patch.object(recorder.subprocess, "Popen", FakeProcess), \
            mock.patch.object(recorder.process_info, "throttle", fake_throttle):
        code, err = recorder.run_ffmpeg("ffmpeg.exe", ["-i", "in.mp4", "-c", "copy", "out.mp4"],
                                        timeout=7, cwd="工作目录")
    proc = made[0] if made else None
    want_flags = recorder.CREATE_NO_WINDOW | process_info.BELOW_NORMAL_PRIORITY_CLASS
    out["run_ffmpeg：限滤镜线程（不加 -threads）、低于正常优先级、传 _handle 限速、不弹窗，返回码和错误文本照旧"] = (
        proc is not None
        and proc.command == ["ffmpeg.exe", "-hide_banner", "-filter_threads", "1",
                             "-i", "in.mp4", "-c", "copy", "out.mp4"]
        and "-threads" not in proc.command
        and proc.kwargs["creationflags"] == want_flags
        and proc.kwargs["stdout"] == subprocess.PIPE and proc.kwargs["stderr"] == subprocess.PIPE
        and proc.kwargs["cwd"] == "工作目录" and proc.timeout == 7
        and throttled == [(4321, 9876)] and code == 1 and err == "ffmpeg error \ufffd")

    class TimeoutProcess(FakeProcess):
        def communicate(self, timeout=None):
            self.timeout = timeout
            if not getattr(self, "killed", False):
                raise subprocess.TimeoutExpired(self.command, timeout)
            return b"", b""

    made.clear()
    with mock.patch.object(recorder.subprocess, "Popen", TimeoutProcess), \
            mock.patch.object(recorder.process_info, "throttle", fake_throttle):
        code, err = recorder.run_ffmpeg("ffmpeg.exe", ["-i", "in.mp4"], timeout=0.01)
    proc = made[0] if made else None
    out["run_ffmpeg 超时：结束 ffmpeg，照旧返回 (None, '超时')"] = (
        proc is not None and getattr(proc, "killed", False) and code is None and err == "超时")

    active, peak, lock = [0], [0], threading.Lock()

    class SlowProcess(FakeProcess):
        def communicate(self, timeout=None):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.06)
            with lock:
                active[0] -= 1
            return b"", b""

    with mock.patch.object(recorder.subprocess, "Popen", SlowProcess), \
            mock.patch.object(recorder.process_info, "throttle", fake_throttle):
        threads = [threading.Thread(target=recorder.run_ffmpeg, args=("ffmpeg.exe", ["-i", f"{i}.mp4"])) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
    out[f"run_ffmpeg 并发上限：4 线程同时调时峰值不超过 2（实测 {peak[0]}）"] = peak[0] == 2

    bad = [process_info.throttle(v) for v in (0, -1, True, None, "abc")]
    bad += [process_info.throttle(123, handle=v) for v in (0, -5, True, "bad")]
    real_child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=recorder.CREATE_NO_WINDOW)
    try:
        by_handle = process_info.throttle(real_child.pid, handle=real_child._handle)
        by_pid = process_info.throttle(real_child.pid)
    finally:
        real_child.terminate()
        real_child.wait(5)
    out[f"throttle：无效 pid/handle 返回 False 不抛；真实子进程可限速（handle={by_handle}, pid={by_pid}）"] = (
        all(x is False for x in bad) and isinstance(by_handle, bool) and isinstance(by_pid, bool) and by_handle is True)
    return out


def find_ffmpeg_checks(tmp):
    """2026-12-06（维护者 #75 的意见 2）：**设置里的 `recording_ffmpeg` 不再读**——Evo 从来没写过这个键，
    它只会被别人塞进数据文件夹的 settings.json 决定，白名单改个名就能绕过。
    `find_ffmpeg` 现在只找：Evo 自带的、数据文件夹里的 `ffmpeg\\ffmpeg.exe`、`EVO_FFMPEG`、PATH、winget 装的。"""
    out = {}
    exe_dir = tmp / "ffmpeg" / "程序" / "Evo"
    data_dir = tmp / "ffmpeg" / "Evo Tracker Data"
    local = tmp / "ffmpeg" / "local"
    for folder in (exe_dir / "ffmpeg", data_dir / "ffmpeg",
                   local / "Microsoft" / "WinGet" / "Packages" / "Gyan.FFmpeg_1" / "7.1" / "bin"):
        folder.mkdir(parents=True)
    bundled = exe_dir / "ffmpeg" / "ffmpeg.exe"
    bundled.write_bytes(b"")
    in_data = data_dir / "ffmpeg" / "ffmpeg.exe"
    in_data.write_bytes(b"")
    winget = local / "Microsoft" / "WinGet" / "Packages" / "Gyan.FFmpeg_1" / "7.1" / "bin" / "ffmpeg.exe"
    winget.write_bytes(b"")
    evil = tmp / "ffmpeg" / "别人的" / "notepad.exe"
    evil.parent.mkdir()
    evil.write_bytes(b"")
    with mock.patch.object(paths, "EXE_DIR", exe_dir), \
            mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local), "EVO_FFMPEG": ""}), \
            mock.patch.object(recorder.shutil, "which", lambda name: None):
        out["Evo 自带的 ffmpeg 找得到（正常用法）"] = recorder.find_ffmpeg(data_dir) == str(bundled)
        # 把自带的挪走，看数据文件夹里的
        bundled.unlink()
        out["数据文件夹里的 ffmpeg\\\\ffmpeg.exe 也认（玩家自己放的）"] = (
            recorder.find_ffmpeg(data_dir) == str(in_data))
        in_data.unlink()
        # winget 那条兜底（这时它还在）
        out["自带的、数据文件夹的都没有时会用 winget 装的那个（%LOCALAPPDATA% 下）"] = (
            recorder.find_ffmpeg(None) == str(winget))
        # 环境变量
        with mock.patch.dict(os.environ, {"EVO_FFMPEG": str(evil)}):
            out["EVO_FFMPEG 指的路径照旧认（这是玩家/开发者自己设的环境变量）"] = (
                recorder.find_ffmpeg(data_dir) == str(evil))
        winget.unlink()  # 连 winget 装的也删掉：这时才该是 None（PATH 那条 which 给了 None）
        out["自带的、数据文件夹的、winget 的都没有、PATH 也没有：返回 None"] = recorder.find_ffmpeg(data_dir) is None
        # 关键：find_ffmpeg 压根没有"设置里记的那份"这个入口了（维护者 #75 意见 2）
        import inspect
        import io
        import tokenize
        params = list(inspect.signature(recorder.find_ffmpeg).parameters)
        source = inspect.getsource(recorder.find_ffmpeg)
        code_only = []
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type not in (tokenize.COMMENT, tokenize.STRING):
                code_only.append(tok.string)
        code = " ".join(code_only)
        out[f"find_ffmpeg 只收 {params}，代码里不再读设置（recording_ffmpeg 只出现在注释里）"] = (
            params == ["data_dir"] and "settings" not in code and "recording_ffmpeg" not in code)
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


def favorite_checks(tmp):
    """收藏覆盖整局和高光，超过容量或不满足保留条件时照样保留。"""
    from unittest.mock import patch

    import highlights

    library = tmp / "favorite-library"
    month = library / "2026-12"
    highlights_dir = library / highlights.HIGHLIGHT_DIR
    month.mkdir(parents=True)
    highlights_dir.mkdir()
    full = month / "2026-12-05_211302_排位_恶灵.mp4"
    clip = month / f"{full.stem}_击杀1.mp4"
    modern = highlights_dir / f"{full.stem}_击倒1.mp4"
    corrupt = highlights_dir / f"{full.stem}_助攻1.mp4"
    missing = month / f"{full.stem}_倒地1.mp4"
    unlinked = month / f"{full.stem}_成盒1.mp4"
    edit = month / f"{full.stem}_剪辑1.mp4"
    orphan = month / "missing_击杀1.mp4"
    standalone_edit = month / "other_剪辑1.mp4"
    legacy = month / "legacy.mp4"
    unknown = month / "unknown.mp4"
    protected = (full, clip, modern, corrupt, missing, unlinked, edit, orphan, standalone_edit)
    for video in (*protected, legacy, unknown):
        video.write_bytes(b"mp4")
    recorder.write_sidecar(full, {"events": [{"t": 1, "kind": "dead"}]})
    recorder.write_sidecar(clip, {"highlight": {"of": full.name, "kind": "kill"}})
    modern_meta = {"highlight": {"of": full.name, "of_dir": month.name, "kind": "knock"}}
    recorder.write_sidecar(modern, modern_meta)
    recorder.write_sidecar(unlinked, {})
    recorder.write_sidecar(orphan, {"highlight": {"of": "missing.mp4", "kind": "kill"}})
    corrupt.with_suffix(".json").write_text("{", encoding="utf-8")
    unknown.with_suffix(".json").write_text("{", encoding="utf-8")
    marker = full.with_suffix(".favorite")
    missing_full = orphan.with_name("missing.mp4")
    with recorder.library_lock(full):
        recorder.set_favorite(full, True)
        recorder.set_favorite(full, True)
        recorder.set_favorite(missing_full, True)
    rules = {"enabled": True, "events": ["champion"], "min_kills": 1}

    out = {"收藏标记是隐藏的，同一局重复收藏也能读出": recorder.is_favorite(full) and recorder.is_hidden(marker)}
    out["高光分目录：按已验证的 of_dir 归组，拒绝不安全的目录名"] = (
        recorder.group_path(modern, modern_meta) == full
        and all(recorder.group_path(modern, {"highlight": {"of": full.name, "of_dir": bad}}) == modern
                for bad in ("..", "../2026-12", "C:2026-12", "other\\2026-12", "2026-12.")))
    out["按条件清理：已收藏的落地成盒录像也保留"] = highlights.prune_unmatched(full, rules) and full.exists()
    with recorder.library_lock(full):
        recorder.set_favorite(full, False)

    def finish_highlights(*args, **kwargs):
        with recorder.library_lock(full):
            recorder.set_favorite(full, True)
        return [clip]

    with patch.object(highlights, "save", side_effect=finish_highlights) as save:
        clips = highlights.keep_only(None, full, {})
    out["只录高光：剪高光期间收藏的整局仍然保留"] = save.called and clips == [clip] and full.exists()
    with patch.object(highlights, "save", return_value=[]):
        clips = highlights.keep_only(None, full, {})
    out["只录高光：没有高光时仍然保留收藏的整局"] = clips == [] and full.exists()

    logs = evo_log_list()
    removed = recorder.enforce_limit(library, 3 * len(protected))
    out["超过容量：收藏和剪辑计入上限；坏或缺少 .json 按文件名找收藏；未收藏的旧录像照常清理"] = (
        set(removed) == {legacy, unknown} and all(video.exists() for video in protected))
    out["占用统计：同一段快速剪辑已收藏时只计一次"] = (
        recorder.protected_usage(recorder.video_files(library)) == (3 * (len(protected) - 1), 3 * len(protected)))
    out["清理日志：记录损坏的 .json 和收藏与剪辑占满的情况"] = (
        any(".json" in line and "按文件名检查收藏" in line for line in logs)
        and any("收藏" in line and "剪辑" in line and "上限" in line for line in logs))
    with recorder.library_lock(full):
        recorder.set_favorite(full, False)
    removed = recorder.enforce_limit(library, 0)
    out["取消收藏后：整局及其高光恢复自动清理，快速剪辑仍保留"] = (
        set(removed) == {full, clip, modern, corrupt, missing, unlinked}
        and all(video.exists() for video in (edit, orphan, standalone_edit)))

    # 收藏没到上限、但放不下新录的一局：新录的照样被删，日志要说清楚（2026-12-08 审 #84）
    near = tmp / "favorite-near-limit" / "2026-12"
    near.mkdir(parents=True)
    kept_a, kept_b, older, newest = (near / f"{name}.mp4" for name in ("收藏一", "收藏二", "旧的", "新录的"))
    for i, video in enumerate((kept_a, kept_b, older, newest)):
        video.write_bytes(b"0123456789")
        os.utime(video, (1_000_000 + i, 1_000_000 + i))
    with recorder.library_lock(kept_a):
        recorder.set_favorite(kept_a, True)
        recorder.set_favorite(kept_b, True)
    logs = evo_log_list()
    removed = recorder.enforce_limit(near.parent, 25)
    out["收藏没到上限、放不下新录的一局：新录的也删，日志写明删了最新录的，不写成最旧的"] = (
        removed == [older, newest] and kept_a.exists() and kept_b.exists()
        and any("连最新录的 新录的.mp4 也删了" in line for line in logs)
        and not any("删掉最旧的" in line for line in logs)
        and any("加上新录的一局就超过硬盘上限" in line for line in logs))
    return out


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
QUIET_ENGINE = type("QuietEngine", (), {"warm_up": staticmethod(lambda **k: None),
                                        "look_at_gpus": staticmethod(lambda **k: False),
                                        "recover_leftovers": staticmethod(lambda *a, **k: [])})()


class FakeInMatch:
    """InMatchWatcher 里 match_recording 要看的那几项。"""

    def __init__(self):
        self.spectator_view = self.skip_highlight_frame = False
        self.started, self.active, self.done, self.state, self.tops, self.legend = None, False, False, None, [], None
        self.saw_start = False  # 这一局看到了开局画面（InMatchWatcher 看到开局画面就设上；step 里照着做）
        self.hud = type("H", (), {"legends": type("L", (), {"name": staticmethod(lambda k: {7: "恶灵"}.get(k))})()})()
        self.hud.kp_snip = lambda frame: frame
        self.hud.kp_cells = lambda snip: {}

    @property
    def pending(self):
        return self.started is not None and not self.done


class FakeRecording:
    made = []

    def __init__(self, ffmpeg, options, out_dir, rules=None):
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


def wait_bg(m):
    """等待 MatchRecorder 的后台开录与轮询线程完成并回收状态。"""
    for w in list(m.workers):
        w.join(5)
    m._drain_start()


def match_checks(tmp):
    import match_recording
    out = {}
    clock = [0.0]
    settings = {}
    logs = evo_log_list()

    def make():
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=tmp,
                                             factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 4321,
                                             engine=QUIET_ENGINE)

    from types import SimpleNamespace
    probe = make()
    states = [probe.video_status()]
    probe.rec = SimpleNamespace(t0=123, lost=False)
    probe._starting = {"done": threading.Event(), "ok": False}
    states.append(probe.video_status())
    probe._starting["ok"] = True
    states.append(probe.video_status())
    probe.rec.lost = True
    out["录像状态区分等待、准备、真正开始和意外停录"] = (
        states == [("waiting", ""), ("starting", ""), ("recording", 123)] and probe.video_status()[0] == "error")
    probe.rec = probe._starting = None
    probe._saving = threading.Event()
    saving = probe.video_status()
    probe._saving.set()
    out["封装完成后不再显示保存中"] = saving[0] == "saving" and probe.video_status()[0] == "waiting"

    def step(m, screen, im, seconds=0.3):
        clock[0] += seconds
        if screen == "match_start":  # 和 InMatchWatcher 一样（它先看这一张）：这一局看到了开局画面
            im.saw_start = True
        m.update(screen, im)
        wait_bg(m)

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
    for state, gap in (("倒地", 0.3), ("存活", 5.0), ("成盒", 0.3), ("存活", 0.3)):
        im.state = state
        step(m, None, im, seconds=gap)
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
    step(m, "squad_out", im, seconds=3.5)
    step(m, "lobby", im)
    joined = FakeRecording.made[0] if FakeRecording.made else None
    out["中途才开始录（没看到开局画面）、打到了结算画面：是正式的一局，照常拼 MP4"] = (
        joined is not None and joined.finished is not None and not joined.aborted)
    m.close()

    # 没有观战和结算，局内识别已经交接给新横幅。跳伞阶段同一局横幅闪回不能切段。
    for start in ("select", "drop"):
        settings["recording_start"] = start
        m, im = make(), FakeInMatch()
        im.active = True
        step(m, "match_start", im)
        im.started, im.state = 1, "存活"
        step(m, None, im)
        step(m, "match_start", im, seconds=12)
        first = m.rec
        same = len(FakeRecording.made) == 1 and first is not None and first.finished is None
        im.started, im.state = None, None  # InMatchWatcher 已对上一局执行 _end 和 _hand_over
        step(m, "match_start", im, seconds=190)
        step(m, "match_start", im)
        at_banner = len(FakeRecording.made)
        im.started, im.state = 2, "存活"
        step(m, None, im)
        out[f"本人直排（{start}）：横幅闪回不拆，交接新局后按原选项重新开录"] = (
            same and first.finished is not None and not first.aborted
            and at_banner == (2 if start == "select" else 1)
            and len(FakeRecording.made) == 2 and m.rec is FakeRecording.made[1])
        m.close()
    settings["recording_start"] = "select"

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
    step(m, "lobby", im)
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
    im.active = True  # 整局认不出本人头像，InMatchWatcher 没有 started 和 tops
    rec = FakeRecording.made[-1]
    frames = [(None, None, 0, 0), ("a", "a", 0, 0), ("a", "a", 0, 0), ("b", "a", 1, 0), ("b", "a", 1, 0),
              ("b", "b", 1, 1), ("a", "b", 2, 1)]  # 第 4 帧击杀、第 6 帧助攻、第 7 帧又一个击杀
    for item in frames:
        plan[:] = [item]
        clock[0] += 0.3
        m.update(None, im, frame="截图")
    stored = len(m.kp_snips)
    out["有开局横幅但整局无本人头像：独立存击杀栏，不补战绩右上角和 hud_changes"] = (
        stored == 4 and not im.tops and not im.pending and rec.hud_changes == 0)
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

    # 只在本局有效画面检查击杀栏。误认结束后，确认恢复的第一帧也要检查。
    m, im = make(), FakeInMatch()
    seen = []
    im.hud.knock, im.hud.cfg = (lambda frame: None), {}
    im.hud.kp_cells = lambda snip: seen.append(snip) or {}
    step(m, "match_start", im)
    m.update(None, im, frame="未激活")
    im.active = True
    im.saw_start = False
    m.update(None, im, frame="既没横幅也没确认本人")
    im.saw_start = True
    m.update("match_start", im, frame="横幅")
    im.skip_highlight_frame = True
    m.update(None, im, frame="旧帧或黑帧")
    im.skip_highlight_frame = False
    m.update(None, im, frame="没有头像")
    im.spectator_view = True
    m.update(None, im, frame="未认出过本人，开始观战")
    m.update(None, im, frame="观战标签消失，仍未认出本人")
    im.spectator_view = False
    m.update("summary", im, frame="结束页")
    m.update(None, im, frame="尾录")
    im.saw_start = False
    im.started, im.state = 9, "存活"
    im.tops = ["top"]
    m.update(None, im, frame="恢复")
    m.update(None, im, frame="右上角大块未变")
    im.state = "成盒"
    m.update(None, im, frame="观战")
    im.state = "存活"
    m.update(None, im, frame="复活")
    im.done = True
    m.update(None, im, frame="已结束")
    out[f"击杀栏：有效帧各查一次，跳过无效帧、观战和尾录，恢复后继续（{seen}）"] = (
        seen == ["没有头像", "恢复", "右上角大块未变", "复活"] and FakeRecording.made[0].hud_changes == 1)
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

    # 成盒（死亡）以后观战：中间那一行的"击倒"是被观战的人的（队友，或全队被淘汰后的杀手），不能记成自己的
    # （2026-12-02、12-06 的 4 个真实录像，11-10 本机录像）；成盒那一刻起不记，被复活以后恢复
    def knocker():
        m, im = make(), FakeInMatch()
        cur = [None, False]  # 这一张截图中间那一行"击倒"的位置、左边有没有"助攻"
        im.hud.knock = lambda frame: cur[0]
        im.hud.knock_assist = lambda frame, x: cur[1]
        im.hud.cfg = {"knock": {"rearm_seconds": 0.6, "moved": 20}}
        step(m, "match_start", im)
        im.started, im.active, im.state = 41, True, "存活"
        rec = FakeRecording.made[0]

        def shoot(x, state=None, assist=False):
            if state is not None:
                im.state = state
            cur[0], cur[1] = x, assist
            clock[0] += 0.3
            m.update(None, im, frame="一张截图")

        return m, im, rec, shoot

    m, im, rec, shoot = knocker()
    shoot(300)
    im.skip_highlight_frame = True
    for _ in range(3):
        shoot(300)
    im.skip_highlight_frame = False
    shoot(300, assist=True)
    kinds = [e["kind"] for e in rec.events]
    out[f"本人画面卡住超过判重间隔，恢复后仍可补认助攻且不重复记击倒（{kinds}）"] = kinds == ["assist_knock"]
    m.close()

    m, im, rec, shoot = knocker()
    shoot(300)  # 成盒之前自己击倒：记
    shoot(None)
    shoot(340, "倒地")  # 倒地时也照记
    shoot(None)
    shoot(None, "成盒")  # 成盒
    for _ in range(4):
        shoot(None)
    shoot(420)  # 成盒 1.5 秒以后：观战队友打倒了人，中间那一行还在报"击倒"——不记
    shoot(460)
    kinds = [k for k in (e["kind"] for e in rec.events) if k in ("knock", "assist_knock")]
    out[f"成盒观战：成盒以后观战时的'击倒'不当成自己的（成盒前 2 次照记，成盒后 0 次；{kinds}）"] = (
        kinds == ["knock", "knock"])
    m.close()

    # 全队被淘汰、观战杀手的第一张（认出"观战"标签、成盒的那一张）就挂着杀手的"击倒"（11-10 本机录像 21:46 那局 817.8 秒）：
    # 不记；被复活以后恢复记
    m, im, rec, shoot = knocker()
    shoot(300)  # 成盒之前
    shoot(360, "成盒")  # 成盒的那一张：中间那一行是被观战的人的
    shoot(360)
    for _ in range(4):
        shoot(None)
    shoot(None, "存活")  # 被复活（respawned）
    shoot(480)  # 复活以后再记
    kinds = [k for k in (e["kind"] for e in rec.events) if k in ("knock", "assist_knock")]
    out[f"成盒观战：成盒那一张起就不记（观战杀手的第一张挂着杀手的'击倒'），被复活以后恢复记（{kinds}）"] = (
        kinds == ["knock", "knock"])
    m.close()

    # 被复活时队友那一行还挂在画面中间（2026-12-06 06:13 那局 339.4 秒：成盒期间队友打倒了人，1 秒多以后复活）：
    # 成盒观战那几秒一直记住了"那一行还在"，下一张不能当成新的一次记下来
    m, im, rec, shoot = knocker()
    shoot(300)  # 成盒之前自己击倒
    shoot(None, "成盒")
    for _ in range(6):
        shoot(None)  # 成盒 1.8 秒：尾巴过了
    for _ in range(2):
        shoot(340)  # 队友打倒了人，中间那一行挂出来（不记）
    shoot(340, "存活")  # 被复活：那一行还没消失
    shoot(340)  # 下一张还是那一行
    kinds = [k for k in (e["kind"] for e in rec.events) if k in ("knock", "assist_knock")]
    out[f"成盒观战：被复活时队友那一行还挂着，不当成新的一次（{kinds}；只该有成盒前那一次）"] = kinds == ["knock"]
    m.close()

    # 被复活时还挂着的那一行是队友的"助攻，击倒"：不能拿它把成盒前自己那一次"击倒"改成助攻击倒（_track_knock 清掉 knock_event）
    m, im, rec, shoot = knocker()
    shoot(300)  # 成盒之前自己击倒（普通"击倒"）
    shoot(None, "成盒")
    for _ in range(6):
        shoot(None)
    for _ in range(2):
        shoot(340, assist=True)  # 观战的队友那一行："助攻，击倒"（不记）
    shoot(340, "存活", assist=True)  # 被复活：那一行还没消失
    shoot(340, assist=True)
    kinds = [k for k in (e["kind"] for e in rec.events) if k in ("knock", "assist_knock")]
    out[f"成盒观战：被复活时挂着队友的'助攻，击倒'，成盒前自己那次还是击倒（{kinds}）"] = kinds == ["knock"]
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
    m.close()
    made = [rec.finished is not None for rec in FakeRecording.made]
    out[f"认不出自己界面、打完直接排下一局（不回大厅）：每一局的横幅都开录、都录完（{made}）"] = made == [True, True, True]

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

    # 两局都没认出头像。观战后跳过结算直接排下一局，不能把两局的时间轴接在一起。
    for already_recording in (False, True):
        m, im = make(), FakeInMatch()
        step(m, "match_start", im)
        im.active = True
        step(m, None, im, seconds=125 if already_recording else 100)
        im.spectator_view = True
        step(m, None, im)
        im.spectator_view = False
        step(m, "match_start", im)
        step(m, "match_start", im)
        step(m, None, im, seconds=30)
        separated = m.rec is None and len(FakeRecording.made) == int(already_recording)
        step(m, None, im, seconds=95)
        out[f"观战后直排：重算下一局跳伞兜底，不串局（上一局已开录={already_recording}）"] = (
            separated and len(FakeRecording.made) == int(already_recording) + 1
            and (not already_recording or FakeRecording.made[0].finished is not None))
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
    logs = evo_log_list()
    banner = [None]  # 开局横幅读到的模式（PostMatch.info 的 mode）

    def make(with_mode=True):
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=tmp,
                                             factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 4321,
                                             engine=QUIET_ENGINE, mode=(lambda: banner[0]) if with_mode else None)

    def step(m, screen, im, seconds=0.3):
        clock[0] += seconds
        if screen == "match_start":
            im.saw_start = True
        m.update(screen, im)
        wait_bg(m)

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
        step(m, "lobby", im)
        for w in m.workers:
            w.join(5)

    out["没设过：全都勾上（和以前一样全录）；不认得的值不算；认不出的（其他）总算勾上"] = (
        recorder.wanted_modes({}) == {"ranked", "pubs", "wildcard", "custom", "other"}
        and recorder.wanted_modes({"recording_modes": ["ranked", "外星"]}) == {"ranked", "other"}
        and recorder.wanted_modes({"recording_modes": ["ranked", "other"]}) == {"ranked", "other"}
        and recorder.wanted_modes({"recording_modes": None}) == {"ranked", "pubs", "wildcard", "custom", "other"})

    m, im = make(), FakeInMatch()
    play(m, im, "custom")
    out["默认录自定义，结束时把中文模式名交给 OBS 用于文件名和旁注"] = (
        len(FakeRecording.made) == 1 and FakeRecording.made[0].finished == {"mode": "自定义"})
    m.close()

    # 选传奇时开录，即使只有一帧横幅也要在下一帧用刚读到的模式判断。
    settings.update(recording_modes=["ranked", "pubs"], recording_start="select")
    m, im = make(), FakeInMatch()
    banner[0] = "ranked"
    step(m, "match_start", im)
    banner[0] = "custom"
    im.started, im.active, im.state = 20, True, "存活"
    step(m, None, im)
    step(m, None, im)
    m.close()
    out["只勾排位和匹配的旧设置：自定义只闪一帧横幅，下一帧看到自己也会停录"] = (
        len(FakeRecording.made) == 1 and FakeRecording.made[0].aborted and FakeRecording.made[0].finished is None)

    settings["recording_modes"] = ["custom"]
    m, im = make(), FakeInMatch()
    banner[0] = "ranked"
    step(m, "match_start", im)
    banner[0] = "custom"
    im.started, im.active, im.state = 20, True, "存活"
    step(m, None, im)
    step(m, "match_start", im)  # 仍是同一局，开局横幅闪回
    same_match = len(FakeRecording.made) == 1 and m.rec is FakeRecording.made[0]
    im = FakeInMatch()  # 漏掉总结页、没回大厅，下一局开局时 InMatchWatcher 已重置
    step(m, "match_start", im)
    banner[0] = "ranked"
    im.started, im.active, im.state = 22, True, "存活"
    step(m, None, im)
    m.close()
    out["选传奇时自定义开录，横幅闪回不重录，漏掉结算后下一局切成排位不连录"] = (
        same_match and len(FakeRecording.made) == 2 and FakeRecording.made[0].finished == {"mode": "自定义"}
        and FakeRecording.made[1].aborted and FakeRecording.made[1].finished is None)
    settings.pop("recording_modes")
    settings.pop("recording_start")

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
        kept is not None and not kept.aborted and m.rec is kept and m.recorded_mode == "ranked")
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

    # Evo 中途才打开（没看到横幅）：不知道是什么模式，照样录；后来认出外卡圆标（没勾外卡）：停下、删掉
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
    step(m, "lobby", im)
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
    nan = highlights.plan([{"t": float("nan"), "kind": "kill"}, {"t": 50, "kind": "kill"}], 600, default)
    out[f"时刻是 NaN（JSON 里能写 NaN 字面量）：只算另一个，不把整局 0–600 秒都算成一段（{[(s['start'], s['end']) for s in nan]}）"] = (
        [(s["start"], s["end"]) for s in nan] == [(20.0, 60.0)])
    # 高光片段旁边的 .json 坏数据：from 是 "0.5" 这种字符串、index 是 "abc"，排序时不能抛 TypeError（播放页、保存高光会 500）
    tmp = Path(tempfile.mkdtemp(prefix="evo-highlight-"))
    try:
        full = tmp / "2026-12-06_200000_排位.mp4"
        full.write_bytes(b"0")
        for name, highlight in (("击杀1", {"of": full.name, "kind": "kill", "from": "0.5", "index": 1}),
                                ("击杀2", {"of": full.name, "kind": "kill", "from": 2.0, "index": 2}),
                                ("剪辑1", {"of": full.name, "kind": "edit", "from": 1.0, "index": "abc"}),
                                ("剪辑2", {"of": full.name, "kind": "edit", "from": 2.0, "index": 2})):
            clip = full.with_name(f"{full.stem}_{name}.mp4")
            clip.write_bytes(b"0")
            clip.with_suffix(".json").write_text(json.dumps({"highlight": highlight}, ensure_ascii=False), encoding="utf-8")
        got = [c.name for c in highlights.existing(full)]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out[f"高光片段的 .json 坏数据：from 是 '0.5'、index 是 'abc' 时照样按数字排（{got}）"] = (
        got == [full.stem + f"_{n}.mp4" for n in ("击杀1", "击杀2", "剪辑1", "剪辑2")])
    named = highlights.names([{"hits": [{"kind": "knock"}, {"kind": "kill"}]}, {"hits": [{"kind": "knock"}]},
                              {"hits": [{"kind": "kill"}, {"kind": "champion"}]}, {"hits": [{"kind": "kill"}]}])
    out[f"片段按里面最要紧的事件起名，每种各自数（{[n for _, n in named]}）"] = (
        [n for _, n in named] == ["击杀1", "击倒1", "冠军1", "击杀2"])
    return out


def folder_checks(tmp):
    """高光片段存在哪（2026-12-06 用户定的：录像根目录的「highlights」文件夹，和月份文件夹同级；2026-12-06 以前的片段
    还在整局旁边的月份文件夹里、不动）：文件夹怎么算、两处都找得到、录像页和硬盘上限用的 video_files 也列得到。不用 ffmpeg。"""
    import highlights
    out = {}
    base = tmp / "hl-folder"
    month = base / "2026-12"
    month.mkdir(parents=True)
    full = month / "2026-12-05_211302_排位_恶灵.mp4"
    full.write_bytes(b"0")
    full.with_suffix(".json").write_text(json.dumps({"duration": 600, "events": []}), encoding="utf-8")

    def clip(where, name, index, start, of_dir=None):
        where.mkdir(parents=True, exist_ok=True)
        path = where / f"{full.stem}_{name}.mp4"
        path.write_bytes(b"0")
        path.with_suffix(".json").write_text(json.dumps({
            "version": 1, "video": path.name, "started": "2026-12-05T21:13:02", "first_frame": 0.4,
            "highlight": {"of": full.name, **({"of_dir": of_dir} if of_dir else {}), "name": name, "kind": "kill",
                          "index": index, "count": 2, "from": start, "to": start + 20, "of_duration": 600,
                          "hits": ["kill"]},
            "duration": 20, "match": {"legend": "恶灵"}, "events": [], "outages": []}, ensure_ascii=False),
            encoding="utf-8")
        return path

    old = clip(month, "击杀1", 1, 40.0)  # 2026-12-06 以前：和整局放在一个月份文件夹里，.json 里没有 of_dir
    new = clip(base / highlights.HIGHLIGHT_DIR, "击倒1", 2, 240.0, of_dir="2026-12")
    other = clip(base / highlights.HIGHLIGHT_DIR, "击杀2", 3, 300.0, of_dir="2026-10")
    loose = tmp / "hl-folder-loose" / "match.mp4"  # 不在"年-月"文件夹里（测试、手动放的）：放在它旁边的「highlights」里
    out[f"「highlights」文件夹 = 录像根目录下（月份文件夹的上一层）、和月份文件夹同级；不在月份文件夹里的录像放它旁边"
        f"（{highlights.folder(full)}、{highlights.folder(new)}、{highlights.folder(loose)}）"] = (
        highlights.root(full) == base and highlights.folder(full) == base / highlights.HIGHLIGHT_DIR
        and highlights.root(new) == base and highlights.folder(new) == base / highlights.HIGHLIGHT_DIR
        and highlights.folder(loose) == loose.parent / highlights.HIGHLIGHT_DIR)
    listed = highlights.existing(full)
    out[f"老片段（整局旁边）和新片段（「highlights」里）两处都找得到，按在整局里的先后排（{[c.name for c in listed]}）"] = (
        listed == [old, new] and highlights.existing(full, edits=False) == [old, new])
    videos = recorder.video_files(base)
    out[f"录像页、硬盘上限用的 video_files 也列得到「highlights」文件夹里的片段（{[p.parent.name for p in videos]}）"] = (
        set(videos) == {full, old, new, other} and recorder.kept(new) is False)
    return out


def save_folder_checks(tmp):
    """save() 把新的片段切到「highlights」文件夹里（真剪要 ffmpeg + 显卡编码器，这里把 ffmpeg 那一步换成假的）：
    整局留在原来的月份文件夹、片段的 .json 记着 of_dir、切了一半的删掉、切不成整局不动；只录高光切完删整局。"""
    import highlights
    out = {}
    base = tmp / "hl-save"
    month = base / "2026-12"
    month.mkdir(parents=True)

    def full_video(name):
        video = month / name
        video.write_bytes(bytes(range(64)))
        with video.with_suffix(".json").open("w", encoding="utf-8") as f:
            json.dump({"version": 1, "video": video.name, "started": "2026-12-05T21:13:02", "duration": 100,
                       "events": [{"t": 10.0, "kind": "kill", "kills": 1, "count": 1}, {"t": 60.0, "kind": "knock"}],
                       "match": {"legend": "恶灵"}, "first_frame": 0.0, "outages": [], "audio": {"tracks": ["game"]}},
                      f, ensure_ascii=False)
        return video
    video = full_video("2026-12-05_211302_排位_恶灵.mp4")
    only = full_video("2026-12-05_220000_匹配_恶灵.mp4")
    picked = {k: {"on": False, "before": 0, "after": 0} for k in highlights.choices({})}
    picked["kill"] = {"on": True, "before": 4, "after": 2}  # 10 秒的击杀：6–12 秒，开头落在 6 秒那个关键帧上
    fail = [False]
    written = []
    real = (recorder.run_ffmpeg, highlights.keyframes, recorder.mp4_duration, recorder.make_thumbnail)

    def fake_run(ffmpeg, args, timeout=30, cwd=None):
        if fail[0]:
            return 1, "假装切的时候出错"
        Path(args[-1]).write_bytes(b"fake")
        written.append(Path(args[-1]))
        return 0, ""
    recorder.run_ffmpeg = fake_run
    highlights.keyframes = lambda ffmpeg, path: [0.0, 2.0, 4.0, 6.0, 8.0]
    recorder.mp4_duration = lambda path: 6.0
    recorder.make_thumbnail = lambda *a, **k: None
    said = evo_log_list()
    try:
        clips = highlights.save("ffmpeg.exe", video, picked)
        clip = clips[0] if clips else None
        sidecar = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8")) if clip else {}
        out[f"存高光：片段切到录像根目录的「highlights」文件夹里（{clip and clip.parent}），整局还在原来的月份文件夹；"
            f"名字照旧、.json 里记着 of_dir（{sidecar.get('highlight')}）"] = (
            len(clips) == 1 and clip.parent == base / highlights.HIGHLIGHT_DIR and clip.name == video.stem + "_击杀1.mp4"
            and video.exists() and video.parent == month
            and sidecar.get("highlight", {}).get("of") == video.name
            and sidecar.get("highlight", {}).get("of_dir") == "2026-12"
            and highlights.existing(video) == clips and not list(clip.parent.glob("*.part"))
            and written and all(p.suffix == ".part" for p in written))
        kept = highlights.keep_only("ffmpeg.exe", only, picked)
        out["只录高光：片段在「highlights」里，整局（MP4、.json）删掉，同一个月份文件夹里的别的整局不动"] = (
            len(kept) == 1 and kept[0].parent == base / highlights.HIGHLIGHT_DIR and not only.exists()
            and not only.with_suffix(".json").exists() and video.exists())
        for tag, t in (("空", None), ("非数", float("nan")), ("超出片尾", 101), ("负数", -1), ("布尔", True)):
            bad = full_video(f"时间{tag}.mp4")
            meta = highlights.read_meta(bad)
            meta["events"].append({"kind": "kill", "t": t})
            recorder.write_sidecar(bad, meta)
            clips = highlights.keep_only("ffmpeg.exe", bad, picked)
            out[f"只录高光：部分击杀时间{tag}，有效片段照剪，母片保留"] = (
                len(clips) == 1 and bad.exists() and "无效时间" in said[-1])
        partial = full_video("漏标.mp4")
        clips = highlights.keep_only("ffmpeg.exe", partial, picked, summary_counts={"kill": 2})
        out["只录高光：已剪出一杀但总结有两杀，片段和母片都保留"] = (
            len(clips) == 1 and clips[0].exists() and partial.exists() and "总结页" in said[-1])
        both = full_video("同时两杀.mp4")
        meta = highlights.read_meta(both)
        meta["events"][0]["count"] = 2
        recorder.write_sidecar(both, meta)
        clips = highlights.keep_only("ffmpeg.exe", both, picked, summary_counts={"kill": 2, "assist": 3})
        out["只录高光：同一标记两杀算两次，没勾的助攻不干预删片"] = len(clips) == 1 and not both.exists()
        zero = full_video("零秒.mp4")
        nothing = {"kill": {"on": True, "before": 0, "after": 0}}
        clips = highlights.keep_only("ffmpeg.exe", zero, nothing, summary_counts={"kill": 2})
        out["只录高光：前后都设成零秒的事件不剪，也不因缺标留片"] = not clips and not zero.exists()
        fail[0] = True
        broken = full_video("2026-12-05_230000_排位_恶灵.mp4")
        try:
            highlights.save("ffmpeg.exe", broken, picked)
            error = None
        except highlights.HighlightError as e:
            error = str(e)
        out[f"切不成：写出原因（{error}），整局留着，切了一半的不留"] = (
            error == "切击杀1那一段时 ffmpeg 出错（假装切的时候出错）" and broken.exists()
            and not list((base / highlights.HIGHLIGHT_DIR).glob(f"{broken.stem}_*")))
    finally:
        recorder.run_ffmpeg, highlights.keyframes, recorder.mp4_duration, recorder.make_thumbnail = real
    return out


def checksums(ffmpeg, path):
    """MP4 画面里每一帧：(时刻, 帧的种类 I/P/B, 校验和)。"""
    _, err = recorder.run_ffmpeg(ffmpeg, ["-i", str(path), "-map", "0:v", "-vf", "showinfo", "-f", "null", "-"], timeout=120)
    return [(float(t), k, c) for t, k, c in re.findall(r"pts_time:(-?[\d.]+) .*?type:([IPB]).*?checksum:([0-9A-F]+)", err or "")]


def edit_checks(ffmpeg, video, keys, events, whole, beep_whole, p=""):
    """快速剪辑（2026-11-26，highlights.save_edit）：在真录的那段上倒着挑两段（先放击杀那段、再放开头），接成一个视频。
    whole：整局每一帧（checksums）；events：{事件: 整局里的时刻}。"""
    import highlights
    out = {}
    evo_log_list()
    kill = events["kill"]
    pieces = [[kill - 1.2, kill + 1.0], [0.3, 2.6]]
    try:
        edit = highlights.save_edit(ffmpeg, video, pieces)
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
    again = highlights.save_edit(ffmpeg, video, [[1.0, 3.0]])
    autos = highlights.existing(video, edits=False)
    out[f"{p}快速剪辑：再剪一个是'剪辑2'；排在自动剪的高光后面，不算存过高光（{[c.name for c in highlights.existing(video)]}）"] = (
        again.name == video.stem + "_剪辑2.mp4" and highlights.existing(video)[-2:] == [edit, again]
        and edit not in autos and again not in autos and len(autos) == 2)
    bad = []
    for wrong in ([], [[3, 3.2]], [["a", 1]], [[1, 2]] * 31, [[5, 1]], None):
        try:
            highlights.save_edit(ffmpeg, video, wrong)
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
    said = evo_log_list()
    clips = highlights.save(ffmpeg, video, picked)
    metas = [json.loads(c.with_suffix(".json").read_text(encoding="utf-8")) for c in clips]
    out[f"{p}剪出两段，按事件起名（{[c.name for c in clips]}），存在录像根目录的「highlights」文件夹里（和月份文件夹同级），"
        f"旁边有 .json、缩略图，整局还在原来的月份文件夹"] = (
        [c.name for c in clips] == [video.stem + "_击倒1.mp4", video.stem + "_击杀1.mp4"]
        and all(c.parent.name == highlights.HIGHLIGHT_DIR and c.parent.parent == video.parent.parent for c in clips)
        and all(c.with_suffix(".jpg").exists() and c.with_suffix(".json").exists() for c in clips)
        and video.parent.name == "2026-11" and video.exists()
        and highlights.existing(video) == clips and not list(clips[0].parent.glob("*.part")))
    if len(clips) != 2:
        return out
    h = metas[1]["highlight"]
    kill_from = max(k for k in keys if k <= events["kill"] - 1 + 1e-6)
    out[f"{p}击杀那一段：从击杀前 1 秒之前最近的关键帧（{kill_from}）到击杀后 1.5 秒（{h['from']}–{h['to']}），记着第几段、哪一局"] = (
        abs(h["from"] - kill_from) < 1e-3 and abs(h["to"] - (events["kill"] + 1.5)) < 1e-3
        and h["of"] == video.name and h.get("of_dir") == "2026-11"
        and h["index"] == 2 and h["count"] == 2 and h["name"] == "击杀1"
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
    kept = highlights.keep_only(ffmpeg, only, picked)
    out["只录高光：切出高光以后整局删了（MP4、.json 都删），片段存到整局原来那个录像根目录的「highlights」文件夹里"] = (
        len(kept) == 2 and not only.exists() and not only.with_suffix(".json").exists() and all(c.exists() for c in kept)
        and all(c.parent == only.parent.parent / highlights.HIGHLIGHT_DIR for c in kept))
    none = copy_to("hl-none")
    nothing = {k: {**c, "on": False} for k, c in picked.items()}
    out["只录高光、一个勾了的事件都没有：整局也删了（MP4、.json 都删，#43），日志里说一句"] = (
        highlights.keep_only(ffmpeg, none, nothing) == [] and not none.exists()
        and not none.with_suffix(".json").exists() and any("没有勾了的事件" in line and "整局删了" in line for line in said))
    broken = copy_to("hl-broken")
    real_run = recorder.run_ffmpeg
    recorder.run_ffmpeg = lambda *a, **k: (1, "假装切的时候出错")
    try:
        failed = highlights.keep_only(ffmpeg, broken, picked)
    finally:
        recorder.run_ffmpeg = real_run
    out["只录高光、切不成：整局留着，切了一半的删掉"] = (
        failed == [] and broken.exists() and sorted(p.name for p in broken.parent.glob("*.mp4*")) == [broken.name]
        and any("剪高光没成" in line for line in said))
    return out


def match_highlight_checks(tmp):
    """录制模式"只录高光"接进记录程序：什么时候剪（击杀读完以后）、整局录像时不剪、停止记录时也剪完。"""
    import highlights
    import match_recording
    out, clock = {}, [0.0]
    evo_log_list()
    settings = {"recording_enabled": True, "recording_mode": "highlights", "recording_start": "select"}
    calls = []

    def fake_keep_only(ffmpeg, video, picked, **kwargs):
        kinds = [e["kind"] for e in json.loads(Path(video).with_suffix(".json").read_text(encoding="utf-8"))["events"]]
        calls.append({"video": video, "picked": picked, "kinds": kinds})
        return []

    def play(snips, lobby=True, close=True):
        """打一局：snips=True 时对局中击杀那一格变一次（回大厅才读）。返回 (MatchRecorder, 读之前剪了几次)。"""
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=tmp, factory=FakeRecording,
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
        wait_bg(m)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / f"hl-match-{len(calls)}-{clock[0]:.0f}" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"0")
        video.with_suffix(".json").write_text(json.dumps({"first_frame": 0.0, "events": []}), encoding="utf-8")

        def finish(info):
            rec.finished = info
            return video

        rec.finish = finish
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
        out["只录高光：传给整局旁注的录制模式防止残留母片参与双人复盘"] = (
            FakeRecording.made[-1].finished.get("recording_mode") == "highlights")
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


def highlight_guard_checks(tmp):
    """只录高光的两条收尾路径。只写临时占位文件，事件为空不会调用 ffmpeg。"""
    from types import SimpleNamespace
    import highlights
    import match_recording
    out, logs, clock = {}, evo_log_list(), [0.0]
    data = tmp / "highlight-guard"
    settings = {"recording_enabled": True, "recording_mode": "highlights", "recording_start": "select"}
    FakeRecording.made, FakeRecording.fail = [], None

    def make(ffmpeg="fake"):
        with mock.patch.object(recorder, "find_ffmpeg", return_value=ffmpeg):
            return match_recording.MatchRecorder(settings=lambda: settings, data_dir=data,
                                                 factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 1,
                                                 engine=QUIET_ENGINE)

    def play(name, kind="kill", *, own=True, values=(), place=5, old_id=None, fallback=False):
        settings["recording_start"] = "drop" if fallback else "select"
        settings["recording_highlights"] = {k: {"on": k == kind} for k in highlights.choices({})}
        im = FakeInMatch()
        im.post = SimpleNamespace(match_id=old_id, summary=None)
        im.saw_start = True
        m.update("match_start", im)
        if fallback:
            clock[0] += m._fallback_seconds()
            m.update(None, im)
        wait_bg(m)
        if not fallback:
            m.update("match_start", im)
            wait_bg(m)
        rec = FakeRecording.made[-1]
        rec.ffmpeg = "fake"
        video = data / "recordings" / "2026-12" / f"{name}.mp4"

        def finish(info):
            video.parent.mkdir(parents=True, exist_ok=True)
            video.write_bytes(b"mp4")
            recorder.write_sidecar(video, {"duration": 30, "events": [], "match": {**info, "place": place}})
            return video

        def read(snip):
            if isinstance(snip, Exception):
                raise snip
            return {"kills": snip, "assists": None}

        rec.finish = finish
        im.hud.read_kp = read
        if own:
            im.started, im.active, im.state, im.tops = name, True, "存活", [object()]
            im.hud.kp_snip = lambda frame: frame
            im.hud.kp_cells = lambda snip: {"kills": None, "assists": None}
            im.hud.knock, im.hud.cfg = lambda frame: None, {}
            m.update(None, im, frame="截图")
        if values:
            m.kp_snips = list(enumerate(values))
        im.done, im.active = True, False
        for dt in (0.3, 3.5):
            clock[0] += dt
            m.update("eliminated", im)
        wait_bg(m)
        return im, video

    def summary(im, mid, kda):
        im.post.match_id, im.post.summary = mid, ({"kda": kda}, clock[0])

    def lobby(im):
        m.update("lobby", im)
        wait_bg(m)
        m.update("lobby", im)
        wait_bg(m)

    m = make()
    old = data / "recordings" / "2026-11" / "上一局.mp4"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"123456789")
    settings["recording_limit_gb"] = 10 / 2 ** 30
    im, blank = play("未达条件", "champion", place=None)
    waiting = old.exists() and len(m.pending) == 1
    im.post.match_id, im.post.summary = 20, ({"placement": 8}, clock[0])
    lobby(im)
    out["只录高光：晚到总结确认第八名，先删无高光的零杀局，再按上限清理，旧录像不受影响"] = (
        waiting and old.exists() and not blank.exists())
    settings.pop("recording_limit_gb")
    im, no_hud = play("本人界面始终缺失", own=False)
    lobby(im)
    out["只录高光：有开局但整局未见本人，保留并说明原因"] = (
        no_hud.exists() and not m.pending and any("没采到自己的右上角" in s for s in logs))
    im, no_hud_with_kp = play("未见本人但采到击杀栏", own=False, values=[0])
    lobby(im)
    out["只录高光：整局未见本人但独立采到击杀栏小图，仍保留原片防漏状态事件"] = (
        no_hud_with_kp.exists() and not m.pending)
    im, fallback = play("延时开录", fallback=True)
    lobby(im)
    out["只录高光：超时兜底开录后只见过一帧本人，不能据此认定整局无击杀"] = (
        fallback.exists() and any("超时后才开始录" in s for s in logs))
    im, first = play("零杀")
    waiting = len(m.pending) == 1
    summary(im, 1, [0, 0, 0])
    m.update("summary", im)
    im, second = play("漏一杀")
    out["只录高光：直排时上一局无小图，无需等回大厅也能处理"] = not first.exists() and len(m.pending) == 1
    m.update("summary", im)
    summary(im, 2, [1, 0, 0])  # 离开总结页时才入库，直接排下一局
    m.update("xp", im)
    im, third = play("只勾助攻", "assist")
    summary(im, 3, [1, 0, 0])
    m.update("summary", im)
    lobby(im)
    out["只录高光：本人界面正常但无计数小图，先停录后看总结，直排三局只保留漏了所选击杀的那局"] = (
        waiting and not first.exists() and second.exists() and not third.exists() and not m.pending)
    im, stale = play("旧总结", old_id=3)
    summary(im, 3, [2, 0, 0])
    m.update("summary", im)
    lobby(im)
    out["只录高光：不能拿开录前的总结套到新局"] = not stale.exists()
    im, conflict = play("两份新总结")
    for mid in (8, 9):
        summary(im, mid, [0, 0, 0])
        m.update("summary", im)
    lobby(im)
    out["只录高光：两份新总结归属冲突，保留原片"] = conflict.exists() and any("多份总结" in s for s in logs)
    im, clash = play("冠军总结冲突", "champion", place=None)
    for mid, place in ((31, 8), (32, 1)):
        im.post.match_id, im.post.summary = mid, ({"placement": place}, clock[0])
        m.update("summary", im)
    lobby(im)
    out["只勾冠军：两份不同总结的名次冲突，不按第一份总结删除"] = clash.exists()
    im, blind = play("未见本人时补读冠军", "champion", own=False, place=8)
    im.post.match_id, im.post.summary = 33, ({"placement": 1}, clock[0])
    lobby(im)
    out["只勾冠军：无本人画面也等同局总结，任一来源确认第一都保留"] = blind.exists()
    im, missing_start = play("没看到下一局开局")
    im.done, im.active, im.started = False, True, "下一局"
    settings["recording_enabled"] = False
    m.update(None, im)
    settings["recording_enabled"] = True
    summary(im, 7, (0, 0, 0))
    m.update("summary", im)
    lobby(im)
    out["只录高光：没看到横幅就进了另一局，保护旧任务，不套用下一局"] = (
        missing_start.exists() and any("无法核对总结归属" in s for s in logs))
    im, late = play("回大厅才保存", "knock")
    m.update("summary", im)
    summary(im, 4, (0, 0, 1))
    lobby(im)
    out["只录高光：停录后在回大厅一帧才写入的击倒也能保护"] = late.exists()
    im, upgrade = play("摘要补全")
    summary(im, 10, None)
    m.update("summary", im)
    summary(im, 10, (1, 0, 0))
    m.update("summary", im)
    lobby(im)
    out["只录高光：同一份总结后来补出击杀，不能沿用最初的空读"] = upgrade.exists()
    im, win = play("补读冠军", "champion")
    summary(im, 11, (0, 0, 0))
    m.update("summary", im)
    im.post.champion = clock[0]
    lobby(im)
    out["只录高光：离开总结页才读到冠军，保留未标冠军的原片"] = win.exists()
    im, quit_game = play("直接退出")
    m.update("summary", im)
    summary(im, 12, (1, 0, 0))
    m.note_place()  # collect 收尾的顺序：summary.finish 补存，录像锁存，清空 PostMatch，最后 close
    im.post.match_id, im.post.summary = None, None
    m.close()
    out["只录高光：退出时最后补存的总结也能保护已停录的原片"] = quit_game.exists() and not m.pending
    m = make()
    im, rebound = play("先有击杀再回落", values=[1, 0, 1])
    with mock.patch.object(highlights, "save", return_value=[data / "高光.mp4"]) as cut:
        lobby(im)
    out["只录高光：击杀数回落后恢复，已剪出片段但时刻不可靠，保留原片"] = (
        cut.called and rebound.exists() and any("前后对不上" in s for s in logs))
    for i, (values, keep) in enumerate([([0], False), ([None], True), ([0, None], True),
                                         ([RuntimeError()], True), ([6], True), ([2, 0], True)]):
        im, video = play(f"读数{i}", values=values)
        lobby(im)
        out[f"只录高光：击杀读数 {values}，保留母片应为 {keep}"] = video.exists() == keep
    for place in (1, None, 2):
        im, video = play(f"冠军{place}", "champion", place=place, own=False)
        lobby(im)
        out[f"只录高光：只勾冠军且无标记，名次 {place}，仅明确非冠军可删"] = video.exists() == (place != 2)
    m.rules = {**m.rules, "kills": {**m.rules["kills"], "max_pending_snips": 1}}
    im, trimmed = play("缓存截断", values=[1, 0])
    lobby(im)
    out["只录高光：单局超过缓存上限，不能只按剩下的零值删片"] = (
        trimmed.exists() and any("采样超过缓存上限" in s for s in logs))
    im, restore = play("重启前的总结", "assist")
    summary(im, 5, (0, 1, 0))
    m.update("summary", im)
    m.rules = {**m.rules, "kills": {**m.rules["kills"], "close_seconds": 0}}
    m.close()
    m = make()
    restored = len(m.pending) == 1
    lobby(FakeInMatch())
    out["只录高光：无小图的任务也能重启续处理，沿用开录勾选和原局总结保护母片"] = (
        restored and restore.exists() and not m.pending and any("总结页的助攻" in s for s in logs))
    m.close()

    # 跳伞起录下无结算直接遇到新局横幅 须当场结束上局总结追踪 避免下局总结串写到上局
    m = make()
    settings["recording_start"] = "drop"
    settings["recording_highlights"] = {k: {"on": k == "kill"} for k in highlights.choices({})}
    im_a = FakeInMatch()
    im_a.post = SimpleNamespace(match_id=None, summary=None)
    im_a.saw_start = True
    m.update("match_start", im_a)
    im_a.started, im_a.active, im_a.state, im_a.tops = "直排甲", True, "存活", [object()]
    im_a.hud.kp_snip = lambda frame: frame
    im_a.hud.kp_cells = lambda snip: {"kills": None, "assists": None}
    im_a.hud.knock, im_a.hud.cfg = lambda frame: None, {}
    m.update(None, im_a, frame="截图")
    wait_bg(m)
    m.update(None, im_a, frame="截图")
    rec_a = FakeRecording.made[-1]
    rec_a.ffmpeg = "fake"
    vid_a = data / "recordings" / "2026-12" / "直排新横幅.mp4"

    def finish_a(info):
        vid_a.parent.mkdir(parents=True, exist_ok=True)
        vid_a.write_bytes(b"mp4")
        recorder.write_sidecar(vid_a, {"duration": 30, "events": [], "match": {**info, "place": 8}})
        return vid_a

    rec_a.finish = finish_a
    im_a.started, im_a.active, im_a.state = None, False, None
    m.update("match_start", im_a)
    wait_bg(m)
    summary_cleared = m._summary_post is None and not m.pending and not vid_a.exists()
    out["只录高光：无结算直排触发新横幅时立即截断总结追踪并完成上局清理，不串写下局"] = summary_cleared
    m.close()
    settings["recording_start"] = "select"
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
    # 2026-12-06 维护者反映的：换 .json 时别人正打开着它（Windows 上 os.replace 抛 PermissionError），
    # 以前 add_events 没接住，记录程序整个停下。现在隔 20 毫秒再试；试几次还不行就由 add_events 接住
    real_replace = recorder.os.replace
    tries = []

    def busy(src, dst):
        tries.append(1)
        if len(tries) <= 2:  # 前两次说"别人正在读"
            raise PermissionError(13, "另一个程序正在使用此文件", str(dst))
        return real_replace(src, dst)

    with mock.patch.object(recorder.os, "replace", busy):
        recorder.write_sidecar(clip, {"first_frame": 0.0, "events": [], "retried": True})
    retried = json.loads(sidecar.read_text(encoding="utf-8")).get("retried") is True and len(tries) == 3
    before_text = sidecar.read_text(encoding="utf-8")
    logs = evo_log_list()
    with mock.patch.object(recorder.os, "replace", side_effect=PermissionError(13, "另一个程序正在使用此文件", "x")):
        ok = match_recording.add_events(clip, [{"t": 3.0, "kind": "dead"}])
    out[f"别人正在读 .json（PermissionError）：隔一会儿再试，试到能换过去（试了 {len(tries)} 次）"] = retried
    out["试几次还是换不过去：add_events 接住 OSError、写一行日志、返回 False，原来的 .json 不动（记录程序不停）"] = (
        ok is False and len(logs) == 1 and "写不进去" in logs[0]
        and sidecar.read_text(encoding="utf-8") == before_text and not list(month.glob("*.tmp")))
    old = month / "2026-11-30_120000_匹配_恶灵.mp4"
    old.write_bytes(b"0")
    old.with_suffix(".json").write_text("{}", encoding="utf-8")
    old.with_suffix(".jpg").write_bytes(b"\xff\xd8")
    before = recorder.is_hidden(old.with_suffix(".json"))
    removed = recorder.enforce_limit(base, 10 ** 9)
    after = recorder.is_hidden(old.with_suffix(".json")) and recorder.is_hidden(old.with_suffix(".jpg"))
    gone = recorder.enforce_limit(base, 0)
    left = sorted(p.name for p in month.glob("*"))
    out[f"以前录的（没隐藏）：录完一局清理时藏起来；超过上限删最旧的时，隐藏的 .json、.jpg 照样一起删掉（剩 {left}）"] = (
        not before and removed == [] and after and len(gone) == 2 and left == [])
    return out


def pending_recovery_checks(tmp):
    """坏任务夹在有效任务中间。仅用临时录像和替身，不启动录制或剪辑。"""
    import highlights
    import match_recording as mr

    out = {}
    evo_log_list()
    tmp = tmp / "recovery"
    data, root = tmp / "pending", tmp / "custom"
    folder = data / mr.PENDING_DIR
    folder.mkdir(parents=True)
    settings = {"recording_dir": str(root), "recording_limit_gb": 7}
    image = np.zeros((8, 16, 3), np.uint8)
    snip = mr.Snip(image, [0, 0, 16, 8], [16, 8])
    picked = highlights.choices({})

    def make():
        with mock.patch.object(recorder, "find_ffmpeg", return_value="installed"):
            return mr.MatchRecorder(settings=lambda: settings, data_dir=data)

    def write(name, *, directory=root, month=False, img=image, change=None):
        video = (directory / "2026-12" if month else directory) / (name + ".mp4")
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"video")
        info = {"video": video.name, "started": "2026-12-01T12:00:00", "events": []}
        video.with_suffix(".json").write_text(json.dumps(info), encoding="utf-8")
        meta = {"version": 1, "path": str(video), "out_dir": str(directory), "ffmpeg": "old", "limit": 1,
                "keep_only": picked, "values": [[0, {"kills": 0, "assists": None}]],
                "snips": [{"t": 1, **mr.snip_state(snip)}]}
        if change:
            change(meta)
        cache = folder / (name + ".npz")
        np.savez_compressed(cache, meta=json.dumps(meta), img0=img)
        return cache

    write("A")
    (folder / "empty.npz").touch()
    cut = write("cut")
    cut.write_bytes(cut.read_bytes()[:-18])
    write("missing", change=lambda m: m.pop("path"))
    write("badtype", change=lambda m: m.update(path=2))
    write("badtime", change=lambda m: m["snips"][0].update(t=math.nan))
    write("badvalue", change=lambda m: m.update(values=[[0, {"kills": "3"}]]))
    write("badimage", img=np.zeros((1, 1), np.float32))
    write("badmap", change=lambda m: m["snips"][0].update(map={}))
    write("badpolicy", change=lambda m: m.update(keep_only={}))
    write("badcheck", change=lambda m: m.update(highlight_check={"counts": []}))
    write("badcheckkey", change=lambda m: m.update(highlight_check={"counts": {"bad_kind": 1}}))
    write("badsidecar", change=lambda m: m.update(keep_only=None))
    (root / "badsidecar.json").write_text("[]", encoding="utf-8")
    write("emptyjob", change=lambda m: m.update(snips=[], values=[]))
    write("mismatch", change=lambda m: m.update(path=str(root / "A.mp4")))
    write("wrongroot", change=lambda m: m.update(out_dir=str(tmp)))
    write("foreign", directory=tmp / "other")
    write("2026-12-01_120000", directory=tmp / "old", month=True, img=np.ones_like(image))
    write("2026-12-02_120000", month=True)  # 同名文件的描述写的是 12 月 1 日，不能接管
    write("Z", month=True)
    with mock.patch.object(recorder, "load_rules", wraps=recorder.load_rules) as load_rules:
        m = make()
    out["一批高光缓存只读一次录像规则"] = load_rules.call_count == 1
    loaded = [j["path"].stem for j in m.pending]
    out["空、截断、字段错、非本局或其他目录的缓存不影响两侧好任务，旧目录需同名录像描述"] = (
        loaded == ["2026-12-01_120000", "A", "Z"]
        and all(j["ffmpeg"] == "installed" and j["limit"] == 7 * 2 ** 30 for j in m.pending))
    m.hud = mock.Mock()
    m.hud.read_kp.side_effect = lambda s: {"kills": int(s.img[0, 0, 0]), "assists": 0}
    m._background = lambda run, name: run()
    with mock.patch.object(highlights, "keep_only") as clip, mock.patch.object(recorder, "enforce_limit") as trim:
        m._read_for(1)
    old = tmp / "old" / "2026-12" / "2026-12-01_120000.json"
    out["旧目录只补标记，不触发自动剪删或清理，坏任务原片不动"] = (
        [c.args[1].stem for c in clip.call_args_list] == ["A", "Z"]
        and [e["kind"] for e in json.loads(old.read_text(encoding="utf-8"))["events"]] == ["kill"]
        and [c.args for c in trim.call_args_list] == [(root, 7 * 2 ** 30)] * 2
        and all(p.read_bytes() == b"video" for p in tmp.rglob("*.mp4")))

    offline = write("2026-12-01_120000", month=True)
    m = make()
    with mock.patch.object(Path, "stat", side_effect=PermissionError):
        m._save_pending()
    detached = root.rename(tmp / "detached")
    try:
        m._save_pending()
        m.hud = mock.Mock()
        m.hud.read_kp.return_value = {"kills": 0, "assists": 0}
        m._read_for(1)
        skipped = not make().pending and offline.is_file()
    finally:
        detached.rename(root)
    m = make()
    out["录像库临时脱机时缓存留到下次，恢复后仍能接上原片"] = (
        skipped and [job["saved"] for job in m.pending] == [offline])
    (root / "2026-12" / "2026-12-01_120000.mp4").unlink()
    out["录像库可访问而原片已删除时才清理缓存"] = not make().pending and not offline.exists()

    busy, locked, good = write("busy"), write("locked"), write("ok")
    load, unlink, save = np.load, Path.unlink, np.savez_compressed

    def read(path, **kwargs):
        if path == busy:
            raise PermissionError
        return load(path, **kwargs)

    def remove(path, **kwargs):
        if path == locked:
            raise PermissionError
        return unlink(path, **kwargs)

    with mock.patch.object(np, "load", read), mock.patch.object(Path, "unlink", remove):
        m = make()
        m.hud = mock.Mock()
        m.hud.read_kp.return_value = {"kills": 0, "assists": 0}
        with mock.patch.object(m, "_background") as submit:
            m._read_for(1)
    out["缓存暂时读不了或删不掉时留到下次，只有正常任务交给后台"] = (
        busy.exists() and locked.exists() and not good.exists() and submit.call_count == 1)

    m = make()
    old = busy.read_bytes()
    calls = []

    def save_one(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            raise ValueError("模拟压缩失败")
        save(*args, **kwargs)

    with mock.patch.object(np, "savez_compressed", save_one):
        m._save_pending()
    out["一局压缩失败保留上次缓存，下一局照常写完，不遗留半包"] = (
        len(calls) == 2 and busy.read_bytes() == old and not list(folder.glob("*.part"))
        and len(make().pending) == 2)
    return out


def backlog_checks(tmp):
    """只录高光、一局打完不回大厅直接排下一局（反馈版 #35、#43，2026-12-01）：读不完的击杀越攒越多。
    大厅里每截一张读一会儿（不是只读 2 块）；停止记录时读不完的存到硬盘上，下次记录时回到大厅接着读、接着剪。
    存下的击杀那一行用真的 hud.Snip（存到硬盘上再读回来，裁出来的图要一模一样）。"""
    import highlights
    import hud
    import match_recording
    out, logs, clock, calls = {}, evo_log_list(), [0.0], []
    data = tmp / "backlog"
    settings = {"recording_enabled": True, "recording_mode": "highlights", "recording_start": "select"}
    base = [1920, 1080]
    roi = [1500, 60, 120, 30]  # 击杀那一行里的一小块（基准坐标）

    def frame_with(kills):  # 截图：击杀那一行的左上角那个像素写着击杀数（假的 read_kp 读它）
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[60:200, 1400:1900] = (np.arange(140 * 500 * 3).reshape(140, 500, 3) % 251).astype(np.uint8)
        frame[60, 1400] = kills
        return frame

    def fake_keep_only(ffmpeg, video, picked, **kwargs):
        kinds = [e["kind"] for e in json.loads(Path(video).with_suffix(".json").read_text(encoding="utf-8"))["events"]]
        calls.append({"video": Path(video).name, "kinds": kinds})
        return []

    def make():
        FakeRecording.made, FakeRecording.fail = [], None
        return match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=data,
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
        wait_bg(m)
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
        # 推进至兜底超时以完成后台转封装 避免单帧大厅断言与刚启动的转封装线程竞态
        clock[0] += match_recording.DEFER_REMUX_SECONDS + 1.0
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


def spectate_knock_checks():
    """成盒（死亡）以后观战时，画面中间那一行的"击倒"是被观战的人的，不能记成自己的（should_watch_knock，
    2026-12-02、12-06 的 4 个真实录像，11-10 本机录像）：只在存活 / 倒地时看，成盒以后不看。"""
    import match_recording as mr
    return {"成盒观战时看'击倒'：存活、倒地时看，成盒以后不看": (
        mr.should_watch_knock(mr.STATE_ALIVE) is True and mr.should_watch_knock(mr.STATE_KNOCKED) is True
        and mr.should_watch_knock(mr.STATE_DEAD) is False)}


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
    hevc_black = make("black_hevc", "color=c=black:", "hevc")
    hevc_pat = make("pattern_hevc", "testsrc2=", "hevc")
    if hevc_black is not None and hevc_pat is not None and recorder.ffmpeg_supports_decoder(ffmpeg, "hevc"):
        hevc_thumb = recorder.make_thumbnail(ffmpeg, hevc_pat, 4.0)
        hevc_got = (
            recorder.black_video(ffmpeg, hevc_black, 12.0),
            recorder.black_video(ffmpeg, hevc_pat, 12.0),
            bool(hevc_thumb and hevc_thumb.read_bytes().startswith(b"\xff\xd8")),
        )
        out[f"H.265 录像支持缩略图与黑屏检测（{hevc_got}）"] = (
            hevc_got[0] == {"black": True, "frames": recorder.BLACK_SAMPLES}
            and hevc_got[1] == {"black": False, "frames": 1}
            and hevc_got[2]
        )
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

    # 预设只保留吃鸡局 存为普通规则加 preset 字段 勾选固定只有吃鸡
    wins = highlights.keep_rules({"recording_keep_rules": {"enabled": True, "events": ["champion", "kill"],
                                                          "min_kills": 3, "preset": "wins"}})
    out["保留条件预设「只保留吃鸡局」：勾选固定只有吃鸡（不跟上次勾的走），说明写「吃鸡（冠军）」，只有击杀不算满足"] = (
        wins == {"enabled": True, "events": ["champion"], "min_kills": 3, "preset": "wins"}
        and highlights.describe_keep(wins) == "吃鸡（冠军）"
        and highlights.matches_keep([{"kind": "kill", "count": 5}], wins) is False
        and highlights.matches_keep([{"kind": "champion"}], wins) is True)

    out["事件匹配：吃鸡 / 击杀（按 count 累加达到 min_kills）/ 击倒 / 助攻，满足任一项即保留，落地成盒不留"] = (
        highlights.matches_keep([], default) is True
        and highlights.matches_keep([{"kind": "dead"}], custom) is False
        and highlights.matches_keep([{"kind": "champion"}], custom) is True
        and highlights.matches_keep([{"kind": "kill", "count": 2}], custom) is False
        and highlights.matches_keep([{"kind": "kill", "count": 1}, {"kind": "kill", "count": 2}], custom) is True
        and highlights.matches_keep([{"kind": "knock"}], {"enabled": True, "events": ["knock"], "min_kills": 1}) is True
        and highlights.matches_keep([{"kind": "assist"}], {"enabled": True, "events": ["assist"], "min_kills": 1}) is True)

    logs = evo_log_list()
    v_drop = tmp / "keep-drop" / "match.mp4"
    v_drop.parent.mkdir(parents=True, exist_ok=True)
    v_drop.write_bytes(b"mp4")
    v_drop.with_suffix(".jpg").write_bytes(b"jpg")
    # 新录旁注里的 match 带名次 名次 5 确定没吃鸡
    recorder.write_sidecar(v_drop, {"events": [{"t": 30, "kind": "dead"}], "match": {"legend": "恶灵", "place": 5}})
    v_win = tmp / "keep-win" / "match.mp4"
    v_win.parent.mkdir(parents=True, exist_ok=True)
    v_win.write_bytes(b"mp4")
    recorder.write_sidecar(v_win, {"events": [{"t": 600, "kind": "champion"}]})
    v_unfinished = tmp / "keep-unfinished" / "match_未完成.mp4"
    v_unfinished.parent.mkdir(parents=True, exist_ok=True)
    v_unfinished.write_bytes(b"mp4")
    r_drop = highlights.prune_unmatched(v_drop, custom)
    r_win = highlights.prune_unmatched(v_win, custom)
    r_unfin = highlights.prune_unmatched(v_unfinished, custom)
    out["prune_unmatched：落地成盒删 MP4/.json/.jpg 并记日志；吃鸡的保留；没 .json 的未完成录像不删"] = (
        r_drop is False and not v_drop.exists() and not v_drop.with_suffix(".json").exists()
        and not v_drop.with_suffix(".jpg").exists() and any("没满足保留条件" in x and "整局删了" in x for x in logs)
        and r_win is True and v_win.exists() and r_unfin is True and v_unfinished.exists())

    # 误删保护 删前再核对名次 名次 1 或读不出名次或收藏均留 仅名次大于 1 才删
    one = tmp / "keep-verdict"
    one.mkdir(parents=True, exist_ok=True)

    def sidecar(name, meta):
        video = one / name
        video.write_bytes(b"mp4")
        recorder.write_sidecar(video, meta)
        return video

    dead = [{"t": 30, "kind": "dead"}]
    v_place1 = sidecar("place1.mp4", {"events": dead, "match": {"legend": "恶灵", "place": 1}})
    v_noplace = sidecar("noplace.mp4", {"events": dead, "match": {"legend": "恶灵"}})
    v_old = sidecar("old.mp4", {"events": dead})
    v_text = sidecar("text.mp4", {"events": dead, "match": {"place": "1"}})
    v_place5 = sidecar("place5.mp4", {"events": dead, "match": {"place": 5}})
    v_fav = sidecar("fav.mp4", {"events": dead, "match": {"place": 9}})
    v_fav.with_suffix(".favorite").write_bytes(b"")
    kept = [highlights.prune_unmatched(v, wins) for v in (v_place1, v_noplace, v_old, v_text, v_fav)]
    dropped = highlights.prune_unmatched(v_place5, wins)
    out["误删保护：名次=1（吃鸡横幅没认出来）、名次读不出来（老 .json）、收藏的都不删；名次>1 才删"] = (
        kept == [True] * 5 and all(v.exists() for v in (v_place1, v_noplace, v_old, v_text, v_fav))
        and dropped is False and not v_place5.exists()
        and any("读不出名次" in x for x in logs) and any("这一局是收藏的，没有按保留条件删" in x for x in logs))

    plain = Path(tmp) / "keep_verdict.mp4"
    plain.write_bytes(b"")
    fav = Path(tmp) / "keep_verdict_fav.mp4"
    fav.write_bytes(b"")
    fav.with_suffix(".favorite").write_bytes(b"")
    with mock.patch.object(recorder, "is_favorite", side_effect=PermissionError):
        fav_err = highlights.keep_verdict(plain, {"events": dead, "match": {"place": 5}}, wins)
    kill_only = {"enabled": True, "events": ["kill"], "min_kills": 3}
    for i, events in enumerate((None, [{}], [{"kind": "kill", "count": -1}], [])):
        video = sidecar(f"events_{i}.mp4", {"events": events})
        kept = highlights.prune_unmatched(video, kill_only)
        out[f"整局按条件保留：事件记录 {events}，只有合法空列表可以作零杀处理"] = (
            kept == video.exists() == (events != []))
    late = sidecar("late.mp4", {"events": []})
    out["整局按条件保留：封装时没读到名次，但同局总结明确不是冠军"] = (
        not highlights.prune_unmatched(late, wins, summary_counts={"champion": 0})
        and not late.exists())
    v_ko_noplace = sidecar("ko_noplace.mp4", {"events": dead, "match": {"legend": "恶灵"}})
    v_ko_place1 = sidecar("ko_place1.mp4", {"events": dead, "match": {"place": 1}})
    v_ko_fav = sidecar("ko_fav.mp4", {"events": dead, "match": {"place": 1}})
    v_ko_fav.with_suffix(".favorite").write_bytes(b"")
    ko_logs = evo_log_list()
    ko_drop1 = highlights.prune_unmatched(v_ko_noplace, kill_only)
    ko_drop2 = highlights.prune_unmatched(v_ko_place1, kill_only)
    ko_keep_fav = highlights.prune_unmatched(v_ko_fav, kill_only)
    out["误删保护的判定函数（keep_verdict / sidecar_place）：三态说清楚，读不出来不当作 0，未勾吃鸡不按名次留"] = (
        highlights.sidecar_place({"match": {"place": 1}}) == 1
        and highlights.sidecar_place({"match": {"place": 1.0}}) == 1
        and highlights.sidecar_place({"match": {"place": 0}}) is None
        and highlights.sidecar_place({"match": {"place": True}}) is None
        and highlights.sidecar_place({"match": None}) is None
        and highlights.sidecar_place({}) is None
        and highlights.keep_verdict(plain, {"events": dead, "match": {"place": 1}}, wins) == (True, None)
        and highlights.keep_verdict(plain, {"events": dead}, wins)[0] is True
        and highlights.keep_verdict(plain, {"events": dead, "match": {"place": 5}}, wins) == (False, None)
        and highlights.keep_verdict(fav, {"events": dead, "match": {"place": 5}}, wins)[0] is True
        and fav_err == (True, highlights.KEEP_FAVORITE_LOG)
        and highlights.keep_verdict(plain, {"events": dead, "match": {"place": 5}, "favorite": None}, wins) == (False, None)
        and highlights.keep_verdict(plain, {"events": dead}, kill_only) == (False, None)
        and highlights.keep_verdict(plain, {"events": dead, "match": {"place": 1}}, kill_only) == (False, None)
        and highlights.keep_verdict(fav, {"events": dead, "match": {"place": 1}}, kill_only)[0] is True
        and ko_drop1 is False and not v_ko_noplace.exists()
        and ko_drop2 is False and not v_ko_place1.exists()
        and ko_keep_fav is True and v_ko_fav.exists()
        and not any("读不出名次" in x for x in ko_logs))

    # 整局模式只留吃鸡或击杀 ≥ 2。区分正常看到了自己的界面但没数字、从未见过本人两种情况。
    clock = [0.0]
    settings = {"recording_enabled": True, "recording_mode": "full", "recording_start": "select",
                "recording_keep_rules": {"enabled": True, "events": ["champion", "kill"], "min_kills": 2}}

    def run_one(kills_seq, place=8, place_of=None, *, own=True, summary_kills=None):
        from types import SimpleNamespace

        place_of = (lambda: place) if place_of is None else place_of
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=tmp / "keep-mr",
                                          factory=FakeRecording, clock=lambda: clock[0], find_pid=lambda: 1,
                                          engine=QUIET_ENGINE, place=place_of)
        im = FakeInMatch()
        im.post = SimpleNamespace(match_id=None, summary=None)
        cells = {0: np.zeros((28, 26), np.uint8), 1: np.full((28, 26), 255, np.uint8)}
        current = [None]
        im.hud.kp_snip = lambda frame: current[0]
        im.hud.kp_cells = lambda snip: {"kills": cells[snip[0]], "assists": None}
        im.hud.read_kp = lambda snip: {"kills": snip[1], "assists": None}
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}
        clock[0] += 0.3
        im.saw_start = True
        m.update("match_start", im)
        wait_bg(m)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / "keep-mr" / f"m-{clock[0]:.0f}" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"mp4")
        recorder.write_sidecar(video, {"first_frame": 0.0, "events": [], "match": {"place": place}})
        told = []
        rec.finish = lambda info: (told.append(dict(info)), video)[1]
        if own and not kills_seq:
            im.tops = [object()]
            m.update(None, im)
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
        if summary_kills is not None:
            im.post.match_id, im.post.summary = 7, ({"kda": (summary_kills, 0, 0)}, clock[0])
            m.update("summary", im)
        for _ in range(4):
            clock[0] += 0.3
            m.update("lobby", im)
        m.close()
        return video, told

    hot_drop, _ = run_one([], place=12)
    lost, _ = run_one([], place=12, own=False)
    one_kill, _ = run_one([0, 1], place=10)
    two_kills, told = run_one([0, 2], place=7)
    out["整局按条件保留：落地成盒和 1 杀没达门槛照常删，2 杀达标或本人界面始终缺失则保留"] = (
        not hot_drop.exists() and not one_kill.exists() and two_kills.exists() and lost.exists())
    below, _ = run_one([0, 1], summary_kills=1)
    enough, _ = run_one([], summary_kills=2)
    jumped, _ = run_one([0, 7])
    out["整局按条件保留：晚到总结达 2 杀或计数突跳时保留，两边各 1 杀不能叠加成 2 杀"] = (
        not below.exists() and enough.exists() and jumped.exists())
    none_place, told_none = run_one([0, 2], place=None, place_of=lambda: None)
    one_place, told_one = run_one([0, 2], place=None, place_of=lambda: 1)
    out["拼 MP4 时把这一局的名次交给录像（place=1 时 info 带 place=1，读不到时不带这个键）"] = (
        told[0].get("place") == 7 and "place" not in told_none[0] and told_one[0].get("place") == 1
        and two_kills.exists() and none_place.exists() and one_place.exists())

    # 读一块出错（read_kp 抛异常）不能当作 0 杀：属于"读不出来"，整局留着（原则 4）
    def run_unreadable():
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(settings=lambda: dict(settings), data_dir=tmp / "keep-mr",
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
        wait_bg(m)
        im.started, im.active, im.state = 3, True, "存活"
        rec = FakeRecording.made[-1]
        video = tmp / "keep-mr" / f"m-boom" / "match.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"mp4")
        recorder.write_sidecar(video, {"first_frame": 0.0, "events": [], "match": {"place": 12}})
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

    # 真实 PostMatch 与异步开录边界 覆盖刚改名次 退回大厅清空 直接 close 缺名次 取消开录
    post_logs = evo_log_list()
    from datetime import datetime
    import post_match
    import storage

    conn = storage.connect(":memory:")
    pm = post_match.PostMatch(conn)
    now_dt = datetime(2026, 12, 8, 21, 0, 0)
    p_init = pm.place()
    pm.on_eliminated(5, 0.9, now_dt)
    p_elim = pm.place()
    pm.on_champion(now_dt, "冠军横幅")
    p_champ = pm.place()
    pm.finish(returned_to_lobby=True)
    mid = storage.insert_match(conn, {"ended_at": "2026-12-08 21:05:00"})
    pm.on_summary_saved(mid, {"placement": None, "kills": 0, "assists": 0, "damage": 0}, now_dt)
    p_partial = pm.place()
    pm.on_summary_upgraded(mid, {"placement": 1, "kills": 0, "assists": 0, "damage": 0}, now_dt)
    p_upgraded = pm.place()
    pm.finish(returned_to_lobby=True)

    # 验证 PostMatch place 来源优先级 对齐 PLACEMENT_SOURCES 且总结页与无错经验值页优于淘汰画面
    pm.on_eliminated(7, 0.9, now_dt)
    p_elim_only = pm.place()
    pm.xp = ({"placement": 1}, ["段位不对"], None, now_dt)
    p_dirty_xp = pm.place()
    pm.xp = ({"placement": 1}, [], None, now_dt)
    p_clean_xp = pm.place()
    pm.summary = ({"placement": 3}, now_dt)
    p_sum_vs_xp1 = pm.place()
    pm.xp = None
    pm.summary = ({"placement": 1}, now_dt)
    p_sum1_vs_elim7 = pm.place()
    pm.summary = ({"placement": 4}, now_dt)
    p_sum4_vs_elim7 = pm.place()
    pm.finish(returned_to_lobby=True)

    class AsyncSidecarRec:
        made = []

        def __init__(self, ffmpeg, options, out_dir, rules=None):
            self.ffmpeg, self.options, self.out_dir = ffmpeg, options, Path(out_dir)
            self.events, self.hud_changes = [], []
            self.entered = threading.Event()
            self.release = threading.Event()
            self.cancel_seen = None
            self.aborted = False
            self.clock = lambda: clock[0]
            self.video = None
            AsyncSidecarRec.made.append(self)

        def start(self, pid=None, cancel=None):
            self.cancel_seen = cancel
            self.entered.set()
            while not self.release.is_set() and (cancel is None or not cancel.is_set()):
                time.sleep(0.01)
            if cancel is not None and cancel.is_set():
                return
            self.t0 = clock[0]

        def since_t0(self):
            return self.clock() - self.t0

        def mark(self, kind, **info):
            self.events.append({"t": round(self.since_t0(), 3), "kind": kind, **info})
            return self.events[-1]

        def hud_change(self):
            self.hud_changes.append(round(self.since_t0(), 2))

        def poll(self):
            pass

        def finish(self, info):
            self.video.parent.mkdir(parents=True, exist_ok=True)
            self.video.write_bytes(b"mp4")
            recorder.write_sidecar(self.video, {"first_frame": 0.0, "events": list(self.events), "match": dict(info)})
            return self.video

        def abort(self):
            self.aborted = True

    wins_settings = {"recording_enabled": True, "recording_mode": "full", "recording_start": "select",
                     "recording_keep_rules": dict(wins)}

    def run_async_post(name, setup_post, *, cancel_early=False, reset_before_tail=False, close_direct=False, place_fn=None):
        AsyncSidecarRec.made = []
        pm.reset()
        mr = match_recording.MatchRecorder(settings=lambda: dict(wins_settings),
            data_dir=tmp / "keep-async",
            factory=AsyncSidecarRec,
            clock=lambda: clock[0],
            find_pid=lambda: 1,
            engine=QUIET_ENGINE,
            place=pm.place if place_fn is None else place_fn,
        )
        im = FakeInMatch()
        im.hud.knock, im.hud.cfg = (lambda frame: None), {}
        clock[0] += 0.3
        im.saw_start = True
        mr.update("match_start", im)
        rec = AsyncSidecarRec.made[-1]
        rec.video = tmp / "keep-async" / f"{name}.mp4"
        rec.entered.wait(2.0)
        if cancel_early:
            im.done, im.active = True, False
            clock[0] += 0.3
            mr.update("summary", im)
            clock[0] += 3.5
            mr.update("lobby", im)
            mr.close(wait=5)
            return rec, rec.video
        rec.release.set()
        wait_bg(mr)
        setup_post(pm)
        if close_direct:
            mr.close(wait=5)
            return rec, rec.video
        im.done, im.active = True, False
        clock[0] += 0.3
        mr.update("summary", im)
        if reset_before_tail:
            pm.finish(returned_to_lobby=True)
        clock[0] += 3.5
        mr.update("lobby", im)
        for w in list(mr.workers):
            w.join(5)
        mr.close(wait=5)
        return rec, rec.video

    _, v_lobby_reset = run_async_post(
        "lobby_reset_win",
        lambda p: setattr(p, "summary", ({"placement": 1}, now_dt)),
        reset_before_tail=True,
    )
    _, v_direct_close_win = run_async_post(
        "direct_close_win",
        lambda p: p.on_champion(now_dt, "冠军横幅"),
        close_direct=True,
    )
    _, v_direct_close_loss = run_async_post(
        "direct_close_loss",
        lambda p: p.on_eliminated(5, 0.9, now_dt),
        close_direct=True,
    )
    _, v_missing_place = run_async_post("missing_place", lambda p: None)
    _, v_lost_match = run_async_post("lost_place5", lambda p: p.on_eliminated(5, 0.9, now_dt))
    rec_cancelled, v_cancelled = run_async_post("cancelled", lambda p: None, cancel_early=True)

    def boom_place():
        raise RuntimeError("名次读取失败")

    rec_boom, v_boom = run_async_post("boom_place", lambda p: None, close_direct=True, place_fn=boom_place)
    seq_places = iter((1, 5, 5, 5))
    _, v_monotonic_win = run_async_post(
        "monotonic_win",
        lambda p: None,
        place_fn=lambda: next(seq_places, 5),
    )
    conn.close()
    out["真实 PostMatch 与异步开录边界：刚改名次、优先级对齐、异常隔离、第1名不降级与取消开录均不误删"] = (
        p_init is None and p_elim == 5 and p_champ == 1 and p_partial is None and p_upgraded == 1
        and p_elim_only == 7 and p_dirty_xp == 7 and p_clean_xp == 1
        and p_sum_vs_xp1 == 1 and p_sum1_vs_elim7 == 1 and p_sum4_vs_elim7 == 4
        and v_lobby_reset.exists() and highlights.read_meta(v_lobby_reset)["match"].get("place") == 1
        and v_direct_close_win.exists() and highlights.read_meta(v_direct_close_win)["match"].get("place") == 1
        and not v_direct_close_loss.exists()
        and v_missing_place.exists() and "place" not in highlights.read_meta(v_missing_place)["match"]
        and not v_lost_match.exists()
        and rec_cancelled.cancel_seen is not None and rec_cancelled.cancel_seen.is_set()
        and rec_cancelled.aborted and not v_cancelled.exists()
        and v_boom.exists() and "place" not in highlights.read_meta(v_boom)["match"]
        and any("获取本局名次出错" in x for x in post_logs)
        and v_monotonic_win.exists() and highlights.read_meta(v_monotonic_win)["match"].get("place") == 1)

    return out


def async_start_backfill_checks(tmp):
    """契约测试：开录阻塞时不阻塞主循环；启动窗口期事件按 rec.t0 对齐回填；取消与 close 安全收敛。"""
    import match_recording

    out = {}
    unix_now = [1000.0]

    class BlockingRec:
        made = []
        fail_msg = None

        def __init__(self, ffmpeg, options, out_dir, rules=None):
            self.ffmpeg, self.options, self.out_dir = ffmpeg, options, Path(out_dir)
            self.clock = lambda: unix_now[0]
            self.events, self.hud_changes = [], []
            self.entered = threading.Event()
            self.release = threading.Event()
            self.cancel_seen = None
            self.aborted = False
            self.finished = None
            self.fail_msg = BlockingRec.fail_msg
            BlockingRec.made.append(self)

        def start(self, pid=None, cancel=None):
            self.cancel_seen = cancel
            self.entered.set()
            if self.fail_msg:
                self.release.wait(5.0)
                raise recorder.RecordingUnavailable(self.fail_msg)
            if cancel is not None:
                while not self.release.is_set() and not cancel.is_set():
                    cancel.wait(0.02)
                if cancel.is_set():
                    return
            else:
                self.release.wait(5.0)
            self.t0 = 1002.0

        def since_t0(self):
            return self.clock() - self.t0

        def mark(self, kind, **info):
            self.events.append({"t": round(self.since_t0(), 3), "kind": kind, **info})
            return self.events[-1]

        def hud_change(self):
            self.hud_changes.append(round(self.since_t0(), 2))

        def poll(self):
            pass

        def finish(self, info):
            self.finished = info
            return None

        def abort(self):
            self.aborted = True

    def make_im():
        im = FakeInMatch()
        cells = {"a": np.zeros((8, 8), np.uint8), "b": np.full((8, 8), 255, np.uint8)}
        im.hud.kp_snip = lambda frame: frame
        im.hud.kp_cells = lambda snip: {"kills": cells[snip]}
        im.hud.knock = lambda frame: None
        im.hud.knock_assist = lambda frame, x: False
        im.hud.cfg = {"knock": {"rearm_seconds": 0.6, "moved": 20}}
        return im

    # 1. 主循环非阻塞 + 早段事件按真实 rec.t0 对齐回填（含滑入帧原位改写 assist_knock 与 kp_snips）
    BlockingRec.made, BlockingRec.fail_msg = [], None
    clock = [100.0]
    unix_now[0] = 1000.0
    evo_log_list()
    m = match_recording.MatchRecorder(settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp / "async_backfill",
        factory=BlockingRec,
        clock=lambda: clock[0],
        find_pid=lambda: 1234,
        engine=QUIET_ENGINE,
    )
    im = make_im()
    im.saw_start = True
    dts = []

    def timed(screen, frame=None):
        t0 = time.monotonic()
        m.update(screen, im, frame=frame)
        dts.append(time.monotonic() - t0)

    timed("match_start")
    rec = BlockingRec.made[-1]
    entered = rec.entered.wait(2.0)

    im.started, im.active, im.state = 1, True, "存活"
    clock[0] += 0.3
    unix_now[0] = 1000.5
    timed(None)

    # 早于 t0(1002.0) 的倒地 + 右上角变化 + kp_snip -> 应截断为 0.0
    im.state = "倒地"
    im.tops = ["t1"]
    clock[0] += 0.3
    unix_now[0] = 1001.0
    timed(None, frame="a")

    # 晚于 t0(1002.0) 的击倒，下一帧原位改写为 assist_knock -> 时刻应保留首帧 1003.5 - 1002.0 = 1.5
    knock_val = [300, False]
    im.hud.knock = lambda frame: knock_val[0]
    im.hud.knock_assist = lambda frame, x: knock_val[1]
    clock[0] += 0.3
    unix_now[0] = 1003.5
    timed(None, frame="a")
    knock_val[:] = [300, True]
    clock[0] += 0.3
    unix_now[0] = 1003.8
    timed(None, frame="a")
    knock_val[:] = [None, False]

    # 没有新的 tops，击杀栏变化仍应按 1004.5 - 1002.0 = 2.5 回填。
    clock[0] += 0.3
    unix_now[0] = 1004.5
    timed(None, frame="b")

    # 成盒时跟踪状态和 HUD 变化，但不能采进观战画面的击杀数。
    im.state = "成盒"
    im.tops = ["t1", "t2", "t3"]
    clock[0] += 0.3
    unix_now[0] = 1005.0
    timed(None, frame="a")

    # 模拟 start() 在 1012.0 才完成，验证回填使用事件真实时刻而非 flush 时刻(10.0)
    unix_now[0] = 1012.0
    rec.release.set()
    wait_bg(m)
    max_dt = max(dts)
    ev_pairs = [(e["kind"], e.get("t")) for e in rec.events]
    kp_ts = [round(t, 3) for t, _ in m.kp_snips]
    m.close(wait=5)
    out[f"异步开录非阻塞且早段事件按 t0 对齐回填（max_dt={max_dt * 1000:.1f}ms, events={ev_pairs}, "
        f"hud={rec.hud_changes}, kp={kp_ts}）"] = (
        entered and max_dt < 0.2
        and ev_pairs == [("knocked", 0.0), ("assist_knock", 1.5), ("dead", 3.0)]
        and rec.hud_changes == [0.0, 3.0]
        and kp_ts == [0.0, 2.5]
        and not any(w.is_alive() for w in m.workers)
    )

    # 2. 启动中命中未勾选模式：立即置位 cancel、后台 abort、不阻塞且不漏线程
    BlockingRec.made, BlockingRec.fail_msg = [], None
    clock = [200.0]
    mode_box = [None]
    mode_logs = evo_log_list()
    m2 = match_recording.MatchRecorder(settings=lambda: {"recording_enabled": True, "recording_start": "select", "recording_modes": ["ranked"]},
        data_dir=tmp / "async_mode_cancel",
        factory=BlockingRec,
        clock=lambda: clock[0],
        find_pid=lambda: 1234,
        engine=QUIET_ENGINE,
        mode=lambda: mode_box[0],
    )
    im2 = make_im()
    im2.saw_start = True
    m2.update("match_start", im2)
    rec2 = BlockingRec.made[-1]
    rec2.entered.wait(2.0)
    mode_box[0] = "pubs"
    clock[0] += 0.3
    t0 = time.monotonic()
    m2.update(None, im2)
    dt_mode = time.monotonic() - t0
    m2.close(wait=5)
    out[f"启动中命中未勾选模式：触发 cancel 提前退出并后台 abort（dt={dt_mode * 1000:.1f}ms）"] = (
        dt_mode < 0.2 and rec2.cancel_seen is not None and rec2.cancel_seen.is_set()
        and rec2.aborted and rec2.finished is None
        and not any("录不了" in line for line in mode_logs)
        and not any(w.is_alive() for w in m2.workers)
    )

    # 3. 启动中调用 close()：触发 cancel、有限时间内退出并后台 abort，不留孤儿线程
    BlockingRec.made, BlockingRec.fail_msg = [], None
    clock = [300.0]
    close_logs = evo_log_list()
    m3 = match_recording.MatchRecorder(settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp / "async_close_cancel",
        factory=BlockingRec,
        clock=lambda: clock[0],
        find_pid=lambda: 1234,
        engine=QUIET_ENGINE,
    )
    im3 = make_im()
    im3.saw_start = True
    m3.update("match_start", im3)
    rec3 = BlockingRec.made[-1]
    rec3.entered.wait(2.0)
    t0 = time.monotonic()
    m3.close(wait=5)
    dt_close = time.monotonic() - t0
    out[f"启动中调用 close：触发 cancel 快速收敛并 abort（close={dt_close * 1000:.1f}ms）"] = (
        dt_close < 1.0 and rec3.cancel_seen is not None and rec3.cancel_seen.is_set()
        and rec3.aborted and rec3.finished is None
        and not any("录不了" in line for line in close_logs)
        and not any(w.is_alive() for w in m3.workers)
    )

    # 4. 后台抛出 RecordingUnavailable：主循环下一帧通过 _say_once 记一次日志并清空状态
    BlockingRec.made, BlockingRec.fail_msg = [], "没有可用的硬件编码器"
    clock = [400.0]
    fail_logs = evo_log_list()
    m4 = match_recording.MatchRecorder(settings=lambda: {"recording_enabled": True, "recording_start": "select"},
        data_dir=tmp / "async_fail",
        factory=BlockingRec,
        clock=lambda: clock[0],
        find_pid=lambda: 1234,
        engine=QUIET_ENGINE,
    )
    im4 = make_im()
    im4.saw_start = True
    m4.update("match_start", im4)
    rec4 = BlockingRec.made[-1]
    rec4.entered.wait(2.0)
    rec4.release.set()
    for w in list(m4.workers):
        w.join(5)
    clock[0] += 0.3
    m4.update(None, im4)
    m4.close(wait=5)
    out[f"后台开录抛出 RecordingUnavailable：主循环非阻塞消费并单次记录日志（{fail_logs}）"] = (
        m4.rec is None and sum("没有可用的硬件编码器" in line for line in fail_logs) == 1
        and not any(w.is_alive() for w in m4.workers)
    )
    return out


def thumbnail_time_checks():
    """thumbnail_time 高光优先策略与兼容回退契约测试。"""
    out = {}
    champ = [
        {"t": 18.0, "kind": "knock"},
        {"t": 42.0, "kind": "kill"},
        {"t": 95.0, "kind": "champion"},
        {"t": 98.0, "kind": "dead"},
    ]
    kills = [
        {"t": 15.0, "kind": "knock"},
        {"t": 30.0, "kind": "kill"},
        {"t": 62.5, "kind": "kill"},
        {"t": 88.0, "kind": "knocked"},
        {"t": 95.0, "kind": "dead"},
    ]
    knocks = [
        {"t": 12.0, "kind": "knock"},
        {"t": 48.0, "kind": "knock"},
        {"t": 70.0, "kind": "dead"},
    ]
    out["缩略图选帧：按 champion > kill > knock 优先取该类末次事件前 1 秒，不被后续倒地/成盒覆盖"] = (
        recorder.thumbnail_time(champ, 120) == 94.0
        and recorder.thumbnail_time(kills, 120) == 61.5
        and recorder.thumbnail_time(knocks, 120) == 47.0
    )
    out["缩略图选帧：无进攻/夺冠事件回退末事件、无事件回退 40% 时长、不足 1 秒钳制 0.0、兼容缺 kind 旧格式"] = (
        recorder.thumbnail_time([{"t": 20.0, "kind": "knocked"}, {"t": 55.0, "kind": "dead"}], 120) == 54.0
        and recorder.thumbnail_time([], 100) == 40.0
        and recorder.thumbnail_time(None, 0) == 0.0
        and recorder.thumbnail_time([{"t": 0.4, "kind": "kill"}], 60) == 0.0
        and recorder.thumbnail_time([{"t": 14.0}, {"t": 26.0}], 100) == 25.0
    )
    return out


def hevc_support_checks(tmp):
    """精简 ffmpeg HEVC 编译项、解码器按文件指纹缓存探测及缺解码器首帧早退契约测试。"""
    import importlib.util

    out = {}
    bf_path = Path(__file__).resolve().parent.parent / "tools" / "build_ffmpeg.py"
    spec = importlib.util.spec_from_file_location("_evo_build_ffmpeg_check", bf_path)
    bf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bf)
    enable = bf.ENABLE
    cfg = set(bf.CONFIGURE)
    cfg_tuple = (
        "hevc" in enable["decoder"],
        "hevc" in enable["parser"],
        "hevc_mp4toannexb" in enable["bsf"],
        {"hevc_nvenc", "hevc_amf", "hevc_qsv"}.issubset(set(enable["encoder"])),
        "--enable-gpl" not in cfg and "--enable-nonfree" not in cfg,
    )
    out[f"tools/build_ffmpeg.py 已启用 HEVC 解码/解析/bsf 与三家硬件编码且保持 LGPL（{cfg_tuple}）"] = all(cfg_tuple)

    fake_ff = tmp / "fake_ffmpeg.exe"
    fake_ff.write_bytes(b"v1")
    old_stdout = b"Decoders:\n ------\n VFS..D h264                 H.264\n V....D libdav1d             AV1\n"
    new_stdout = old_stdout + b" VFS..D hevc                 HEVC (High Efficiency Video Coding)\n"
    probe_calls = []

    def fake_subproc(cmd, **_kwargs):
        probe_calls.append(cmd)
        payload = old_stdout if Path(cmd[0]).stat().st_size == 2 else new_stdout
        return subprocess.CompletedProcess(cmd, 0, stdout=payload, stderr=b"")

    with mock.patch.object(recorder.subprocess, "run", side_effect=fake_subproc):
        miss_missing = recorder.ffmpeg_supports_decoder(str(tmp / "nope.exe"), "hevc")
        old_1 = recorder.ffmpeg_supports_decoder(str(fake_ff), "hevc")
        old_2 = recorder.ffmpeg_supports_decoder(str(fake_ff), "hevc")
        old_h264 = recorder.ffmpeg_supports_decoder(str(fake_ff), "h264")
        fake_ff.write_bytes(b"v2-upgraded")
        new_1 = recorder.ffmpeg_supports_decoder(str(fake_ff), "hevc")
    probe_tuple = (miss_missing, old_1, old_2, old_h264, new_1, len(probe_calls))
    out[f"ffmpeg_supports_decoder 按文件指纹缓存且换新 ffmpeg 自动失效（{probe_tuple}）"] = (
        probe_tuple == (False, False, False, True, True, 2)
    )

    no_dec_calls = []
    with mock.patch.object(
        recorder, "run_ffmpeg",
        side_effect=lambda *a, **k: (no_dec_calls.append(a[1]), (-22, "Decoding requested, but no decoder found for: hevc"))[1],
    ):
        res_no_dec = recorder.black_video(str(fake_ff), tmp / "hevc.mp4", 60.0)
    generic_calls = []
    with mock.patch.object(
        recorder, "run_ffmpeg",
        side_effect=lambda *a, **k: (generic_calls.append(a[1]), (1, "temporary seek error"))[1],
    ):
        res_generic = recorder.black_video(str(fake_ff), tmp / "other.mp4", 60.0, samples=4)
    black_tuple = (res_no_dec, len(no_dec_calls), res_generic, len(generic_calls))
    out[f"black_video 遇缺解码器首帧早退不空跑 8 帧，普通抽帧失败仍继续采样（{black_tuple}）"] = (
        black_tuple == (None, 1, None, 4)
    )
    return out


def _tail_moov_mp4(path, *, duration_s=12, timescale=1000, wide_mdat=False):
    """构造尾部 moov 的最小 MP4 验证无 +faststart 时时长与 moov 跳转读取"""
    ftyp = struct.pack(">I4s4sI", 16, b"ftyp", b"isom", 0)
    payload = b"\x00" * 32
    if wide_mdat:
        mdat = struct.pack(">I4sQ", 1, b"mdat", 16 + len(payload)) + payload
    else:
        mdat = struct.pack(">I4s", 8 + len(payload), b"mdat") + payload
    mvhd_body = struct.pack(">B3sIIII", 0, b"\x00\x00\x00", 0, 0, timescale, duration_s * timescale) + b"\x00" * 80
    mvhd = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    path.write_bytes(ftyp + mdat + moov)
    return mvhd


def remux_faststart_checks(tmp):
    import highlights
    import obs_control

    out = {}
    src = tmp / "faststart_src.mp4"
    src.write_bytes(b"raw-obs-bytes")
    captured = []

    def fake_run_ffmpeg(ffmpeg, args, timeout=30, cwd=None):
        captured.append(list(args))
        Path(args[-1]).write_bytes(b"mp4")
        return 0, ""

    with mock.patch.object(recorder, "run_ffmpeg", fake_run_ffmpeg), \
            mock.patch.object(recorder, "mp4_duration", lambda p: 15.0):
        out_full, dur_full = obs_control.remux("ffmpeg.exe", src, tmp / "full.mp4")
        args_full = captured[-1] if captured else []
        try:
            out_hl, dur_hl = obs_control.remux("ffmpeg.exe", src, tmp / "hl.mp4", faststart=False)
            args_hl = captured[-1] if captured else []
        except TypeError:
            out_hl, dur_hl, args_hl = None, 0, []
    out["remux：默认保留 -movflags +faststart，faststart=False 时跳过二次读写标志"] = (
        out_full is not None and dur_full == 15.0 and "-movflags" in args_full and "+faststart" in args_full
        and out_hl is not None and dur_hl == 15.0 and "-movflags" not in args_hl and "+faststart" not in args_hl
    )

    finish_args = {}
    for mode_name, info in (("highlights", {highlights.MODE_KEY: "highlights"}), ("full", {})):
        raw = tmp / f"obs_{mode_name}.mp4"
        raw.write_bytes(b"raw-obs")
        rec = obs_control.ObsRecording("ffmpeg.exe", recorder.Options(), tmp / f"out_{mode_name}",
                                       settings={})
        rec.started = __import__("datetime").datetime(2026, 12, 30, 12, 0, 0)
        rec._stop = lambda p=raw: p
        captured.clear()
        with mock.patch.object(recorder, "run_ffmpeg", fake_run_ffmpeg), \
                mock.patch.object(recorder, "mp4_duration", lambda p: 20.0), \
                mock.patch.object(recorder, "black_video", lambda *a, **k: None), \
                mock.patch.object(recorder, "make_thumbnail", lambda *a, **k: None), \
                mock.patch.object(recorder, "write_sidecar", lambda *a, **k: None):
            res = rec.finish(info)
        finish_args[mode_name] = (res is not None, list(captured[-1]) if captured else [])
    hl_ok, hl_cmd = finish_args["highlights"]
    full_ok, full_cmd = finish_args["full"]
    out["ObsRecording.finish：仅高光模式母片不传 -movflags +faststart，整局模式保留 +faststart"] = (
        hl_ok and "-movflags" not in hl_cmd and "+faststart" not in hl_cmd
        and full_ok and "-movflags" in full_cmd and "+faststart" in full_cmd
    )

    tail32 = tmp / "tail32.mp4"
    tail64 = tmp / "tail64.mp4"
    mvhd32 = _tail_moov_mp4(tail32, duration_s=18, wide_mdat=False)
    mvhd64 = _tail_moov_mp4(tail64, duration_s=27, wide_mdat=True)
    out["无 +faststart 的尾部 moov（含 64 位 mdat）可被 mp4_duration 与 highlights._moov 正确跳转读取"] = (
        recorder.mp4_duration(tail32) == 18.0 and highlights._moov(tail32) == mvhd32
        and recorder.mp4_duration(tail64) == 27.0 and highlights._moov(tail64) == mvhd64
    )
    return out


def staggered_remux_and_low_io_checks(tmp):
    import match_recording

    out = {}
    clock = [0.0]

    class StopAwareRecording(FakeRecording):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.stopped = 0

        def stop_recording(self):
            self.stopped += 1
            return None, None

    def new_match():
        FakeRecording.made, FakeRecording.fail = [], None
        m = match_recording.MatchRecorder(
            settings=lambda: {"recording_enabled": True, "recording_start": "select"},
            data_dir=tmp, factory=StopAwareRecording, clock=lambda: clock[0],
            find_pid=lambda: 4321, engine=QUIET_ENGINE,
        )
        im = FakeInMatch()
        clock[0] += 0.3
        im.saw_start = True
        m.update("match_start", im)
        wait_bg(m)
        im.started, im.active, im.state = 1, True, "存活"
        clock[0] += 0.3
        m.update(None, im)
        wait_bg(m)
        return m, im, FakeRecording.made[-1]

    # 1. 结算页 3 秒尾帧后只停录不立即触发转封装，回大厅后正常触发
    m, im, rec = new_match()
    im.done, im.active = True, False
    clock[0] += 0.3
    m.update("summary", im)
    clock[0] += 3.5
    m.update("summary", im)
    wait_bg(m)
    deferred_on_summary = (rec.stopped == 1 and rec.finished is None)
    clock[0] += 0.3
    m.update("lobby", im)
    wait_bg(m)
    finished_on_lobby = rec.finished is not None
    m.close()
    out["赛后错峰：结算页 3 秒尾帧先停录不立即转封装，回到大厅后触发 rec.finish"] = (
        deferred_on_summary and finished_on_lobby
    )

    # 2. 结算页停留超过兜底超时自动触发转封装，退游 close() 路径立即收尾
    m2, im2, rec2 = new_match()
    im2.done, im2.active = True, False
    clock[0] += 0.3
    m2.update("summary", im2)
    clock[0] += 3.5
    m2.update("summary", im2)
    wait_bg(m2)
    still_deferred = rec2.finished is None
    defer_limit = getattr(match_recording, "DEFER_REMUX_SECONDS", 30.0)
    clock[0] += defer_limit + 1.0
    m2.update("summary", im2)
    wait_bg(m2)
    finished_on_timeout = rec2.finished is not None
    m2.close()

    m3, im3, rec3 = new_match()
    im3.done, im3.active = True, False
    clock[0] += 0.3
    m3.update("squad_out", im3)
    clock[0] += 3.5
    m3.update("squad_out", im3)
    wait_bg(m3)
    deferred_before_close = rec3.finished is None
    m3.close()
    finished_on_close = rec3.finished is not None

    m4, im4, rec4 = new_match()
    im4.done, im4.active = True, False
    clock[0] += 0.3
    m4.update("summary", im4)
    clock[0] += 3.5
    m4.update("summary", im4)
    wait_bg(m4)
    deferred_before_requeue = rec4.finished is None
    clock[0] += 0.3
    im4.started, im4.done, im4.saw_start = None, False, True
    m4.update("match_start", im4)
    wait_bg(m4)
    finished_on_requeue = rec4.finished is not None
    m4.close()
    out["赛后错峰：结算页超时兜底、直排新局与 close() 退游路径均能安全完成转封装"] = (
        still_deferred and finished_on_timeout and deferred_before_close and finished_on_close
        and deferred_before_requeue and finished_on_requeue
    )

    # 3. process_info.throttle：设置低磁盘 I/O 优先级，且接口异常/拒绝时静默降级不中断
    io_calls = []

    def fake_nt_set(handle, info_class, info_ptr, info_len):
        val = __import__("ctypes").cast(info_ptr, __import__("ctypes").POINTER(__import__("ctypes").c_uint32)).contents.value
        io_calls.append((info_class, val, info_len))
        return 0

    fake_ntdll = type("FakeNtdll", (), {"NtSetInformationProcess": staticmethod(fake_nt_set)})()
    fake_k32 = type("FakeK32", (), {"SetProcessInformation": staticmethod(lambda *a: 1)})()
    with mock.patch.object(process_info, "_ntdll", fake_ntdll), \
            mock.patch.object(process_info, "_kernel32", fake_k32):
        ok_both = process_info.throttle(4321, handle=9876)

    def broken_nt_set(*a):
        raise OSError("access denied")

    broken_ntdll = type("BrokenNtdll", (), {"NtSetInformationProcess": staticmethod(broken_nt_set)})()
    denied_ntdll = type("DeniedNtdll", (), {"NtSetInformationProcess": staticmethod(lambda *a: -1073741790)})()
    fail_k32 = type("FailK32", (), {"SetProcessInformation": staticmethod(lambda *a: 0)})()
    with mock.patch.object(process_info, "_ntdll", broken_ntdll), \
            mock.patch.object(process_info, "_kernel32", fake_k32):
        ok_degrade_exc = process_info.throttle(4321, handle=9876)
    with mock.patch.object(process_info, "_ntdll", denied_ntdll), \
            mock.patch.object(process_info, "_kernel32", fail_k32):
        ok_degrade_denied = process_info.throttle(4321, handle=9876)

    out["throttle：调用 ProcessIoPriority=1 降低后台 ffmpeg 磁盘优先级，接口异常或无权时静默降级"] = (
        ok_both is True and io_calls == [(33, 1, 4)]
        and ok_degrade_exc is True and ok_degrade_denied is False
    )
    return out


def main():
    print("录像共用的部分、剪高光、接进记录程序")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder).resolve()  # 模拟 ObsRecording 保存的绝对长路径，兼容 Windows 临时目录的短名
        checks = pure_checks(tmp)
        checks.update(thumbnail_time_checks())
        checks.update(hevc_support_checks(tmp))
        checks.update(remux_faststart_checks(tmp))
        checks.update(staggered_remux_and_low_io_checks(tmp))
        checks.update(favorite_checks(tmp))
        checks.update(ffmpeg_checks())
        checks.update(find_ffmpeg_checks(tmp))
        checks.update(highlight_checks())
        checks.update(folder_checks(tmp))
        checks.update(save_folder_checks(tmp))
        checks.update(match_checks(tmp))
        checks.update(mode_filter_checks(tmp))
        checks.update(match_highlight_checks(tmp))
        checks.update(highlight_guard_checks(tmp))
        checks.update(keep_filter_checks(tmp))
        checks.update(async_start_backfill_checks(tmp))
        checks.update(backlog_checks(tmp))
        checks.update(pending_recovery_checks(tmp))
        checks.update(sidecar_checks(tmp))
        checks.update(knock_checks())
        checks.update(spectate_knock_checks())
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
        checks.update(sidecar_checks(tmp, ffmpeg, video))
        video = make_test_video(ffmpeg, tmp / "hl-av1", "av1")
        if video is not None:
            checks.update(highlight_record_checks(ffmpeg, tmp, video, "av1"))
        else:
            print("  （这台电脑的显卡编不了 AV1：跳过 AV1 剪高光的那些）")
    return report(checks)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
