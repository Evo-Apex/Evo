"""录制策略“Evo 自己录”（可选实验项，默认不开）：画面用自带 ffmpeg 的 gfxcapture（Windows Graphics Capture）+
显卡编码，声音用 wasapi_capture 采 WASAPI，停了一合成（见 docs/录像.md「Evo 自己录」）。

和内置 OBS（obs_engine.EmbeddedRecording）、玩家自己的 OBS（obs_control.ObsRecording）一样，match_recording 只用
start / poll / mark / hud_change / finish / abort（记事件的那几个沿用 obs_control.ObsRecording）。

画面（2026-12-09 在维护者本机实测 1080p60、59.72 帧、总 CPU 0.82%、86MB、启动 285ms）：
    ffmpeg -f lavfi -i "gfxcapture=monitor_idx=0:max_framerate=60:width=1920:height=1080:resize_mode=scale_aspect"
           -c:v h264_amf -rc cbr -b:v 12M -g 120 out.mp4
- 缩放必须用 gfxcapture 自己的 width/height/resize_mode：Evo 带的精简 ffmpeg 把 swscale 关掉了，-vf scale= / format= /
  -pix_fmt 一律失败
- 不要用原生分辨率直接喂 AMF：2560×1440 下 h264_amf 报 SubmitInput() failed with error 18（bgra 色彩空间），20 秒内
  整段失败好几次；统一缩到 1080p 走 resize_mode=scale_aspect 才稳，所以选了“原生”也最多录到 1920×1080
- 有的 ffmpeg（GitHub 上自己编的、winget 装的完整版）没打 Evo 那个“让 AMF 能读抓到的纹理”的补丁：这时抓到的画面
  直接喂 AMF 会报同一个 error 18。这种机器上先试一次 -vf hwdownload,format=bgra（把画面读回内存），能录就照录
- 编码器按 h264_amf → h264_nvenc → h264_qsv 试（实验项先用 A 卡那条验证过）；一个都用不了就报错，不写坏文件

声音：wasapi_capture（纯 ctypes，零依赖）。系统声 loopback 一直录（这个策略录不到“只录 Apex 的声音”、也录不到按软件
分轨，见 docs/录像.md）；设置里开了麦克风就再开一路，两个线程各一套 IAudioClient。声音没采到就只留画面，日志里写
“声音没采到，录像只有画面”，这一局照常存，不整局失败。

合成：ffmpeg -i video.mp4 -i sys.wav -i mic.wav -filter_complex "[1:a][2:a]amix=inputs=2:normalize=0[a]" -map 0:v
      -map "[a]" -c:v copy -c:a aac -b:a 192k out.mp4（amix 必须 normalize=0，不然音量减半 -30 → -36 dBFS）
"""

import subprocess
import time
from datetime import datetime
from pathlib import Path

import obs_control
import recorder

try:
    import wasapi_capture
except ImportError:  # pragma: no cover - 项目里一定有（Windows）
    wasapi_capture = None

TEMP_DIR_NAME = "_recording_self"  # 录像文件夹里的临时子文件夹（_ 开头：录像页不列、不算进上限）；拼好就删
ENCODERS = ("h264_amf", "h264_nvenc", "h264_qsv")  # 依次试（实验项先按 A 卡验证的那条走）
VARIANTS = (None, "hwdownload,format=bgra")  # 先直接喂显卡编码器；不行再把画面读回内存（没打补丁的 ffmpeg）
START_SECONDS = 8.0  # 等画面真的开始写（进程活着、文件在长）
STEP_SECONDS = 0.1
STOP_SECONDS = 20.0  # 让 ffmpeg 收尾（写 moov）最多等这么久
MAX_SIZE = (1920, 1080)  # 自己录最高就录到 1080p（原生 2560×1440 直接喂 AMF 会失败，见模块说明）
AUDIO_BITRATE = "192k"
CREATE_NO_WINDOW = recorder.CREATE_NO_WINDOW


class SelfRecording(obs_control.ObsRecording):
    """自己录一局（match_recording 这样用：start / poll / mark / hud_change / finish / abort）。
    记事件、写 .json 的格式沿用 obs_control.ObsRecording；画面是 ffmpeg + gfxcapture，声音是 wasapi_capture。"""

    LABEL = "Evo 自己录"
    GROW_SECONDS = 2.0  # 起 ffmpeg 以后等这么久，看文件有没有在长（没长、进程没了就是这条路不行）

    def __init__(self, ffmpeg, options, out_dir, log=print, rules=None, settings=None, clock=time.time,
                 monitor=None, capture_module=None, grow=None):
        super().__init__(ffmpeg, options, out_dir, log=log, rules=rules, settings=settings or {}, clock=clock)
        self.rules = rules or recorder.load_rules()
        self.monitor = monitor  # (宽, 高)：主显示器的分辨率；不给就到时候问 Windows
        self.capture_module = capture_module if capture_module is not None else wasapi_capture
        self.grow = self.GROW_SECONDS if grow is None else grow
        self.temp_dir = self.out_dir / TEMP_DIR_NAME
        self.video_path = self.temp_dir / "video.mp4"
        self.system_path = self.temp_dir / "system.wav"
        self.mic_path = self.temp_dir / "mic.wav"
        self.proc = None
        self.encoder = None
        self.readback = None  # 用的是哪个变体（None = 直接喂编码器；不然是 -vf 那段）
        self.kbps = 0
        self.tracks = []  # 正在录的声音路（wasapi_capture.Capture）
        self.audio_seconds = {}
        self.audio_error = None
        self.video_lost = False
        self._next_status = 0.0
        self.launch = self._launch_ffmpeg  # 起 ffmpeg 采画面（测试换成假的）
        self.probe = self._probe_encoder  # 先问一下这个编码器能不能用（测试换成假的）

    # ---------- 开始 ----------

    def start(self, apex_pid=None):
        """开始录：挑编码器、起 ffmpeg、同时起声音。录不了抛 recorder.RecordingUnavailable（说明在 str(e) 里）。"""
        if not self.ffmpeg:
            raise recorder.RecordingUnavailable("找不到录像要用的组件（ffmpeg，自己录要用它抓画面）")
        options = self.options
        size = capture_size(options, self.rules, self.monitor or self._monitor_size())
        self.kbps = max(1000, int(recorder.bitrate(self.rules, size[0], size[1], options.fps, "h264",
                                                   options.quality, options.kbps) / 1000))
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._open_capture(size)
        except recorder.RecordingUnavailable:
            self._cleanup()  # 一个编码器都用不了：临时文件夹也收拾掉，别留下坏文件
            raise
        self.t0 = self.clock()
        self.started = datetime.now()
        self.size = size
        self._start_audio()
        self.log(self.start_text())
        if self.audio_error:
            self.log(f"录像：声音没采到，录像只有画面（{self.audio_error}）")

    def _open_capture(self, size):
        """按 ENCODERS × VARIANTS 试，找到一条真能录的；一个都不行抛 RecordingUnavailable（不留下坏文件）。"""
        tried = []
        for encoder in ENCODERS:
            if not self.probe(encoder):
                tried.append(f"{encoder} 用不了")
                continue
            for variant in VARIANTS:
                self.video_path.unlink(missing_ok=True)
                args = capture_args(self.ffmpeg, encoder, size, self.options.fps, self.kbps, self._gop(), variant,
                                    self.video_path)
                if self.launch(args, self.video_path):
                    self.encoder, self.readback = encoder, variant
                    return
                self.video_path.unlink(missing_ok=True)
                tried.append(f"{encoder}{'（把画面读回内存）' if variant else ''} 起不来")
            self.log(f"录像：{encoder} 这条路这次不行，换下一个编码器")
        raise recorder.RecordingUnavailable("自己录没有能用的显卡编码器（" + "；".join(tried) + "）")

    def _probe_encoder(self, encoder):
        """问一下这个编码器能不能用（编 1 帧黑色，0.2 秒，不碰屏幕）。"""
        code, _ = recorder.run_ffmpeg(self.ffmpeg, [
            "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=30", "-frames:v", "1",
            "-c:v", encoder, "-f", "null", "-"], timeout=20)
        return code == 0

    def _launch_ffmpeg(self, args, path):
        """起 ffmpeg 采画面，等 grow 秒看它是不是真的在写（进程活着、文件在长）。行返回 True，不行收拾掉返回 False。"""
        try:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=CREATE_NO_WINDOW)
        except OSError as e:
            self.log(f"录像：起不了自己录的 ffmpeg（{e.strerror or e}）")
            return False
        deadline, grown = time.monotonic() + self.grow, False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            if path.exists() and path.stat().st_size > 0:
                grown = True
            time.sleep(STEP_SECONDS)
        if proc.poll() is None and (grown or (path.exists() and path.stat().st_size > 0)):
            self.proc, self._next_status = proc, time.monotonic() + self.STATUS_SECONDS
            return True
        self._kill(proc)
        return False

    def _kill(self, proc):
        try:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass

    def _gop(self):
        """关键帧间隔（帧）：config 的 keyframe_seconds（2 秒），拖进度条能跳到的地方。"""
        return max(1, int(round(self.options.fps * float(self.rules.get("keyframe_seconds", 2)))))

    def _monitor_size(self):
        """主显示器多大（只问 Windows，不开别的程序）。"""
        try:
            import obs_engine
            _id, width, height = obs_engine.primary_monitor()
            return (width or 1920, height or 1080)
        except Exception:  # 兜底：问不出来就当 1080p
            return MAX_SIZE

    def _start_audio(self):
        """起声音：系统声（这个策略录的是电脑上所有的声音；录不到按软件分轨，见 docs/录像.md），开了麦克风再一路。"""
        self.tracks, self.audio_seconds, self.audio_error = [], {}, None
        if not self.options.audio:
            return
        if self.capture_module is None:
            self.audio_error = "这台电脑上少了录音模块（wasapi_capture）"
            return
        plans = [(self.system_path, True, self.options.audio_device, "system")]
        if self.options.mic:
            plans.append((self.mic_path, False, self.options.mic_device, "mic"))
        for path, loopback, device, track in plans:
            capture = self.capture_module.Capture(path, loopback=loopback, device=device, log=self.log)
            try:
                capture.start()
            except Exception as e:  # 一路录不了不影响另一路；两路都不行就是只有画面（降级）
                self.audio_error = self.audio_error or f"{'系统声' if loopback else '麦克风'}：{e}"
                continue
            self.tracks.append(capture)

    def _stop_audio(self):
        for capture in self.tracks:
            try:
                seconds = capture.stop()
            except Exception as e:
                self.audio_error = self.audio_error or str(e)
                continue
            self.audio_seconds[capture.track] = round(seconds, 3)
            if not seconds:
                self.audio_error = self.audio_error or f"{capture.track} 没录到声音"
        self.tracks = []
        return {k: v for k, v in self.audio_seconds.items() if v}

    # ---------- 对局中、停下 ----------

    def poll(self):
        """对局中每秒一次：ffmpeg 还在录吗。不在了只说一次（这一局后面的录不到，录到的照常存）。"""
        if self.proc is None or self.video_lost or time.monotonic() < self._next_status:
            return
        self._next_status = time.monotonic() + self.STATUS_SECONDS
        if self.proc.poll() is not None:
            self.video_lost = True
            self.log("录像：自己录的 ffmpeg 停了（编码出错或者被结束），这一局后面的录不到")

    def _stop_video(self):
        """让 ffmpeg 收尾（send 'q' 才会写完 MP4 的索引），返回它录的文件。"""
        proc, self.proc = self.proc, None
        if proc is None:
            return None
        try:
            if proc.stdin:
                proc.stdin.write(b"q")
                proc.stdin.flush()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            self._kill(proc)
        except OSError:
            pass
        return self.video_path

    def finish(self, info=None):
        """停 ffmpeg → 停采集 → 合成（画面 + 声音 + 麦克风）→ 存进录像文件夹、写 .json、截缩略图。
        返回 MP4 的路径；什么都没录到返回 None。声音没采到就只有画面（日志里说清楚）。"""
        source = self._stop_video()
        audio = self._stop_audio()
        if source is None or not source.is_file() or source.stat().st_size == 0:
            self.log("录像：自己录没录到画面（ffmpeg 没写出文件）")
            self._cleanup()
            return None
        info = info or {}
        label = "_".join(recorder.safe_name(info[k]) for k in ("mode", "legend") if info.get(k))
        folder = self.out_dir / self.started.strftime("%Y-%m")
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{self.started:%Y-%m-%d_%H%M%S}{'_' + label if label else ''}.mp4"
        tracks = self._kept_tracks(audio)
        if not tracks and not self.audio_error:
            self.audio_error = "没有声音数据"
        if self.audio_error:
            self.log(f"录像：声音没采到，录像只有画面（{self.audio_error}）")
        if not self._mix(out, source, tracks):
            self.log(f"录像：自己录的文件合成不了，原文件留在 {source}")
            return None
        meta = self.meta(info, out, tracks)
        recorder.make_thumbnail(self.ffmpeg, out, recorder.thumbnail_time(meta["events"], meta["duration"]))
        recorder.write_sidecar(out, meta)
        self._cleanup()
        size_mb = out.stat().st_size / 2 ** 20
        self.log(f"录像：存好了 {out}（{self.LABEL}，{meta['duration']:.0f} 秒，{size_mb:.0f} MB，"
                 f"{len(meta['events'])} 个事件，声音 {'、'.join(tracks) if tracks else '没有（只有画面）'}）")
        return out

    def _kept_tracks(self, audio):
        """真正能用（文件在、有长度）的音轨名，按 系统声 → 麦克风 排。"""
        kept = []
        for track, path in (("system", self.system_path), ("mic", self.mic_path)):
            if audio.get(track) and Path(path).is_file() and Path(path).stat().st_size > 44:
                kept.append(track)
        return kept

    def _mix(self, out, source, tracks):
        """合成：画面原样搬（-c copy，不重新压缩），声音 amix 混一条（normalize=0，不然音量减半）；没有声音就只搬画面。"""
        paths = {"system": self.system_path, "mic": self.mic_path}
        args = ["-y", "-loglevel", "error", "-i", str(source)]
        for track in tracks:
            args += ["-i", str(paths[track])]
        if tracks:
            volume = self.options.mic_volume
            parts, labels = [], []
            for i, track in enumerate(tracks):
                index = i + 1
                if track == "mic" and volume != 100:
                    parts.append(f"[{index}:a]volume={volume / 100:.2f}[a{index}]")
                    labels.append(f"[a{index}]")
                else:
                    labels.append(f"[{index}:a]")
            parts.append("".join(labels) + f"amix=inputs={len(tracks)}:normalize=0[a]")
            args += ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[a]", "-c:a", "aac",
                     "-b:a", AUDIO_BITRATE, *recorder.track_title_args(tracks), "-shortest"]
        else:
            args += ["-map", "0:v"]
        args += ["-c:v", "copy", "-movflags", "+faststart", str(out)]
        code, err = recorder.run_ffmpeg(self.ffmpeg, args, timeout=1800)
        if code != 0 or not out.exists():
            out.unlink(missing_ok=True)
            last = (err or "").strip().splitlines()[-1:] or [code]
            self.log(f"录像：合成 MP4 时出错（{last[0]}）")
            return False
        return True

    def meta(self, info, out, tracks):
        """录像旁边的 .json（和内置 OBS 录的一份结构，录像页、剪高光都用得上）。"""
        extra = {"source": "desktop", "engine": "self"}
        return {
            "version": 1, "video": out.name, "started": self.started.isoformat(timespec="seconds"),
            "ended": datetime.now().isoformat(timespec="seconds"), "match": info, "first_frame": 0.0,
            "events": list(self.events), "outages": [], "hud_changes": list(self.hud_changes),
            "options": extra, "encoder": self.encoder, "b_frames": None, "size": list(self.size),
            "bitrate": self.kbps * 1000, "parts": 1,
            "audio": {"tracks": tracks} if tracks else None,
            "self": {"readback": bool(self.readback), "audio_seconds": dict(self.audio_seconds),
                     "audio_error": self.audio_error},
            "duration": round(recorder.mp4_duration(out) or 0, 2),
        }

    def _cleanup(self):
        for path in (self.video_path, self.system_path, self.mic_path):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            self.temp_dir.rmdir()
        except OSError:
            pass

    def abort(self):
        """不要这一段了（靶场，见 match_recording）：停 ffmpeg、停采集，文件删掉。"""
        self._stop_video()
        self._stop_audio()
        self._cleanup()

    def start_text(self):
        """开始录时日志里那一行。"""
        where = f"{self.size[0]}×{self.size[1]} {self.options.fps:g} 帧"
        sounds = []
        if self.options.audio:
            sounds.append("电脑上所有的声音")
            if self.options.mic:
                sounds.append(f"麦克风（{self.options.mic_volume}%）")
        return (f"录像：开始（{self.LABEL}：gfxcapture 抓整个主显示器，{where}，{self.encoder}，{self.kbps / 1000:.1f} Mbps"
                f"{'，把画面读回内存' if self.readback else ''}{'，录' + '和'.join(sounds) if sounds else '，不录声音'}）")


def even(value):
    """取偶数（H.264 要求宽高是偶数）。"""
    value = int(value)
    return value - (value % 2)


def capture_size(options, rules, monitor=None):
    """这次录多大（宽, 高）：设置里的分辨率；选了“原生”就是显示器大小，但最多 1920×1080（见模块说明）。"""
    chosen = (rules.get("sizes") or {}).get(options.size)
    width, height = chosen or monitor or MAX_SIZE
    if width > MAX_SIZE[0] or height > MAX_SIZE[1]:
        scale = min(MAX_SIZE[0] / width, MAX_SIZE[1] / height)
        width, height = width * scale, height * scale
    return max(2, even(width)), max(2, even(height))


def encoder_args(encoder, kbps, gop):
    """给这个编码器的码率、关键帧参数（CBR，和设置页选的码率一致）。"""
    if encoder == "h264_amf":
        return ["-rc", "cbr", "-b:v", f"{kbps}k", "-g", str(gop)]
    if encoder == "h264_nvenc":
        return ["-rc", "cbr", "-b:v", f"{kbps}k", "-g", str(gop), "-preset", "p4"]
    return ["-b:v", f"{kbps}k", "-g", str(gop)]  # h264_qsv


def capture_args(ffmpeg, encoder, size, fps, kbps, gop, variant=None, path=None):
    """采画面的那条 ffmpeg 命令。variant：把抓到的画面读回内存的 -vf 那段（没打补丁的 ffmpeg 用）。"""
    width, height = size
    return [ffmpeg, "-hide_banner", "-y", "-loglevel", "error",
            "-f", "lavfi",
            "-i", f"gfxcapture=monitor_idx=0:max_framerate={int(fps)}:width={int(width)}:height={int(height)}"
                  f":resize_mode=scale_aspect",
            *(["-vf", variant] if variant else []),
            "-an", "-c:v", encoder, *encoder_args(encoder, kbps, gop), "-movflags", "+faststart", str(path)]
