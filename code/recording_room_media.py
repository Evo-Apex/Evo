"""复盘房间的授权转码。生命周期由面板会话控制，工作线程不向浏览器发数据。"""

import hashlib
import subprocess
import tempfile
import threading
from pathlib import Path
from time import monotonic

import recorder
import recording_waveform
from recording_alignment import AlignmentError
from recording_alignment_media import revision

LIMIT = 128 * 1024 * 1024
BLOCK = 64 * 1024
ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv")
PART_LIMIT = 4 * 1024 * 1024
RATES = (420, 850, 1500, 2400)


def segment(index, duration):
    """首段 48 帧，之后 96 帧，分别对应 75、150 个 AAC 帧。过短的尾段并入前段。"""
    if type(index) is not int or not 0 <= index < 95:
        raise AlignmentError("无效的分段编号。")
    start = max(0, 32 * index - 16) / 10
    end = (32 * index + 16) / 10
    if start > duration - .4:
        raise AlignmentError("分段超出授权范围。")
    return start, duration if end > duration - .4 else end


def command(ffmpeg, src, start, duration, encoder, output, part=None):
    # 从整秒预读，先按原始 PTS 截断，再采样。不能让 fps 在边界外挑帧。
    seek = int(start)
    lo = round((start - seek) * 1_000_000)
    hi = lo + round(duration * 1_000_000)
    rate, first, last = part or (2400, True, True)
    if rate not in RATES:
        raise AlignmentError("无效的复盘画质。")
    # 分段不放大低分辨率素材。固定画幅，按段改变码率，避免硬解切换分辨率。
    scale = r"min(iw\,1280):min(ih\,720)" if part else "1280:720"
    peak = f"{rate * 5 // 4}k"
    video = (f"settb=AVTB,trim=start_pts={lo}:end_pts={hi},setpts=PTS-{lo},"
             "fps=30:start_time=0:eof_action=pass,"
             f"scale={scale}:force_original_aspect_ratio=decrease:force_divisible_by=2,format=nv12")
    args = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
            "-threads", "3", "-filter_threads", "2", "-ss", str(seek),
            "-protocol_whitelist", "file", "-f", "mov", "-i", str(src.path),
            "-map", "0:V:0", "-sn", "-dn", "-map_metadata", "-1", "-map_metadata:s", "-1",
            "-map_chapters", "-1", "-vf", video, "-c:v", encoder, "-b:v", f"{rate}k",
            "-maxrate", peak, "-bufsize", f"{rate}k" if part else peak, "-g", "120" if part else "60", "-bf", "0"]
    if part:
        args += ["-movflags", "+delay_moov+default_base_moof+frag_keyframe", "-use_editlist", "1"]
    if src.game is None:
        args += ["-an"]
    else:
        # 两端各内缩 1ms 覆盖采样舍入。先删掉区间外样本，再补静音、重采样、编码。
        # 只有授权区间两端内缩。内部按共同时间轴连续取样。
        left = lo + (1000 if first else 0)
        right = hi - (1000 if last else 0)
        audio = f"atrim=start={left}us:end={right}us,asetpts=PTS-{lo}/1000000/TB,aresample=48000:first_pts=0"
        args += ["-map", f"0:a:{src.game}", "-af", audio, "-ac", "2", "-c:a", "aac", "-b:a", "128k"]
    return [*args, "-t", f"{duration:.6f}", "-fs", str(PART_LIMIT if part else LIMIT), "-f", "mp4", str(output)]


RESOURCE_ERRORS = (b"out of memory", b"resource temporarily", b"too many sessions")


def failure(log):
    if b"No such filter" in log or b"Filter not found" in log or b"Unknown encoder" in log:
        return "当前 FFmpeg 缺少裁剪滤镜或编码器，请更新后再试。"
    if any(key in log.lower() for key in RESOURCE_ERRORS):
        return "显卡资源不足，请关闭其他录制任务后重试。"
    return "无法启动 H.264 硬件编码或读取选段，请检查显卡驱动和录像。仍可使用本地复盘。"


class Clip:
    """每次授权最多一个输出文件。每次重试都等待新的面板请求。"""

    def __init__(self, cancel, part=None, preferred=None):
        self.part = part
        self.preferred = preferred
        self.cancel = cancel
        self.done = threading.Event()
        self.thread = self.info = self.path = None
        self.attempt = self.offset = 0
        self.error = self.reason = None
        self.last = monotonic()
        self.deadline = self.last + 360

    def prepare(self, ffmpeg, src, start, duration):
        self.last = monotonic()
        running = self.thread and self.thread.is_alive()
        if self.error:
            raise AlignmentError(self.error)
        if self.info:
            return self.info
        if not running:
            if not ffmpeg or self.attempt >= len(ENCODERS):
                raise AlignmentError("没有可用的 H.264 编码器，请检查 FFmpeg 和显卡驱动。")
            encoder = sorted(ENCODERS, key=lambda name: name != self.preferred)[self.attempt]
            self.attempt += 1
            self.thread = threading.Thread(target=self._run, args=(ffmpeg, src, start, duration, encoder),
                                           daemon=True, name="duo-encode")
            self.thread.start()
        return dict(preparing=True)

    def _check(self, src):
        if (self.cancel.is_set() or self.done.is_set() or monotonic() > min(self.deadline, self.last + 5)
                or src.path.resolve() != src.path or revision(src.path) != src.revision):
            raise AlignmentError("转码超时或录像已变化，已停止分享。")

    def _encode(self, args, src):
        if not recorder._FFMPEG_SLOTS.acquire(blocking=False):
            raise AlignmentError("正在处理其他录像，请稍后再试。")
        try:
            self._check(src)
            with recording_waveform._spawn_ffmpeg(args) as proc:
                try:
                    while True:
                        self._check(src)
                        try:
                            _, log = proc.communicate(timeout=.1)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            if proc.returncode:
                if b"No such filter" in log or b"Filter not found" in log:
                    raise AlignmentError(failure(log))
                # 保留可用编码器的资源错误，不让后续不支持的显卡覆盖它。
                if self.reason is None or any(key in log.lower() for key in RESOURCE_ERRORS):
                    self.reason = failure(log)
                if self.attempt >= len(ENCODERS):
                    raise AlignmentError(self.reason)
                return False
            return True
        finally:
            recorder._FFMPEG_SLOTS.release()

    def _run(self, ffmpeg, src, start, duration, encoder):
        try:
            with tempfile.TemporaryDirectory(prefix="evo-duo-") as folder:
                path = Path(folder) / "clip.mp4"
                if not self._encode(command(ffmpeg, src, start, duration, encoder, path, self.part), src):
                    return
                size = path.stat().st_size
                if self.part:
                    if not 0 < size < PART_LIMIT:
                        raise AlignmentError("分段过大或编码失败。")
                    self._check(src)
                    data = path.read_bytes()
                    if not (data[4:8] == b"ftyp" and b"moov" in data and b"moof" in data and b"mdat" in data):
                        raise AlignmentError("分段格式异常。")
                    self.encoded = data
                    self.encoder = encoder
                    self.info = dict(size=size, hash=hashlib.sha256(data).hexdigest())
                    return
                if not 0 < size < LIMIT or abs((recorder.mp4_duration(path) or 0) - duration) > .08:
                    raise AlignmentError("选段过大或时长异常，请缩短选段并检查录像。")
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    while data := stream.read(1024 * 1024):
                        self._check(src)
                        digest.update(data)
                self.path = path
                self.info = dict(size=size, hash=digest.hexdigest())
                while not self.done.wait(.1) and not self.cancel.is_set():
                    pass
        except AlignmentError as exc:
            self.error = str(exc)
        except Exception:
            self.error = "无法生成复盘片段，请检查 FFmpeg 和临时磁盘空间。"

    def read(self, offset, length):
        if (not self.info or self.done.is_set() or offset != self.offset or not length
                or not 0 < length <= min(BLOCK, self.info["size"] - offset)):
            raise AlignmentError("无效的复盘数据请求。")
        with self.path.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(length)
        if len(data) != length or self.cancel.is_set():
            raise AlignmentError("复盘片段已失效。")
        self.offset += length
        if self.offset == self.info["size"]:
            self.done.set()
        return data
