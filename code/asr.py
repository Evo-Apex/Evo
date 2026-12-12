"""语音识别：把成片里的说话转成带时间戳的文字（给烧字幕用）。

模型：sherpa-onnx + SenseVoice（中文全对、中英混说不用切语言、单线程 17× realtime）。
**模型不打包进安装包**（228 MB）：第一次用时从镜像下载到数据文件夹，先问一句体积。
（2026-12-08 实测：huggingface.co 直连不通，hf-mirror.com 通，228 MB 约 12 秒。）

为什么不用 whisper tiny：实测把 battery 听成 Badory；whisper base 又会输出繁体。见 docs/录像.md。
"""

import hashlib
import os
import urllib.request
from pathlib import Path

import net_route

MODEL_DIR_NAME = "asr"
MODEL_URLS = (
    # 镜像优先（国内直连 HF 会断），逐个试
    "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx",
    "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx",
)
TOKENS_URLS = (
    "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt",
    "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt",
)
VAD_URLS = (
    # Silero VAD 只有 628 KB：按"有没有人声"切句，比能量阈值准得多（实测能量判定会把枪声连成 16 秒的句子）
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
)
MODEL_SIZE_MB = 230  # 下之前告诉玩家的体积（SenseVoice 228 + VAD 0.6）


def model_dir(data_dir):
    return Path(data_dir) / MODEL_DIR_NAME


def ready(data_dir):
    """模型下好没有（两个文件都在）。"""
    folder = model_dir(data_dir)
    return all((folder / name).is_file()
               for name in ("model.int8.onnx", "tokens.txt", "silero_vad.onnx"))


def download(data_dir, progress=None, log=print):
    """下载模型到数据文件夹。progress(已下 MB, 总 MB) 给设置页显示进度。返回 (成功?, 说明)。"""
    folder = model_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    for name, urls in (("model.int8.onnx", MODEL_URLS), ("tokens.txt", TOKENS_URLS),
                       ("silero_vad.onnx", VAD_URLS)):
        target = folder / name
        if target.is_file():
            continue
        last = None
        for url in urls:
            try:
                _fetch(url, target, progress, log)
                last = None
                break
            except Exception as error:  # noqa: BLE001 - 换个源再试
                last = error
                log(f"下载失败（{url}）：{error}")
        if last is not None:
            return False, f"模型下载失败：{last}"
    return True, f"模型已就绪（{MODEL_SIZE_MB} MB）"


def _fetch(url, target, progress, log):
    """流式下载到一个临时文件，完成后再改名（下到一半中断不会留下坏文件）。"""
    temp = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "Evo/ASR"})
    with urllib.request.urlopen(request, timeout=60) as response, temp.open("wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            handle.write(block)
            done += len(block)
            if progress:
                progress(done // 1024 // 1024, total // 1024 // 1024)
    temp.replace(target)
    log(f"下好 {target.name}（{target.stat().st_size // 1024 // 1024} MB）")


# 切句参数（2026-12-08 用真录像调过：Apex 里的报点常常是短句连发）
FRAME_SECONDS = 0.02      # 每 20 ms 算一次音量
SILENCE_GAP = 0.65        # 静音超过这么久就断句（0.45 太碎，会把"嗯""啊"切出来）
MIN_CUE = 1.3             # 太短的句子并到下一句（实测 0.6 会切出一堆"What""一个了"）
MAX_CUE = 6.5             # 一句最长 6.5 秒（再长字幕糊屏；超过就在静音处强制断）
SILENCE_RATIO = 0.18      # 低于「最大音量 × 这个比例」算静音


def vad_segments(samples, rate, data_dir, log=None, threshold=0.5):
    """用 Silero VAD 找出"有人在说话"的片段：[(开始秒, 结束秒)]。

    为什么不用能量阈值：枪声、脚步、载具声都能触发能量判定，实测会把 16 秒的枪战连成一句，
    文字和时间轴都对不上。VAD 是专门判人声的模型（628 KB）。
    """
    import sherpa_onnx

    model = model_dir(data_dir) / "silero_vad.onnx"
    if not model.is_file():
        return None
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(model)
    config.silero_vad.threshold = threshold    # 判成人声的门槛（system 轨要调高挡枪声）
    config.silero_vad.min_silence_duration = 0.30   # 静音这么久就断开（0.45 段太长，时间轴粗）
    config.silero_vad.min_speech_duration = 0.18    # 太短的"人声"丢掉（0.25 会漏掉半句）
    config.sample_rate = rate
    vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
    window = int(rate * 0.1)
    import numpy as np

    audio = (samples.astype(np.float32) / 32768.0)
    segments = []
    for start in range(0, len(audio), window):
        vad.accept_waveform(audio[start:start + window])
        while not vad.empty():
            segment = vad.front
            segments.append((segment.start / rate, (segment.start + len(segment.samples)) / rate))
            vad.pop()
    vad.flush()
    while not vad.empty():
        segment = vad.front
        segments.append((segment.start / rate, (segment.start + len(segment.samples)) / rate))
        vad.pop()
    if log:
        log(f"VAD：{len(segments)} 段人声")
    return segments


def split_sentences(samples, rate):
    """按静音切句：[(开始秒, 结束秒)]。纯能量判定，不需要 VAD 模型。"""
    import numpy as np

    if len(samples) == 0:
        return []
    step = max(1, int(rate * FRAME_SECONDS))
    frames = [samples[i:i + step] for i in range(0, len(samples), step)]
    levels = np.array([float(np.sqrt((f.astype(np.float32) ** 2).mean())) for f in frames])
    if levels.max() <= 1e-6:
        return []
    loud = levels >= levels.max() * SILENCE_RATIO
    sentences, start, quiet = [], None, 0
    for index, is_loud in enumerate(loud):
        if is_loud:
            if start is None:
                start = index
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet * FRAME_SECONDS >= SILENCE_GAP or (index - start) * FRAME_SECONDS >= MAX_CUE:
                sentences.append((start, index))
                start, quiet = None, 0
    if start is not None:
        sentences.append((start, len(loud)))
    # 太短的并到下一句
    merged = []
    for start, end in sentences:
        if merged and (end - start) * FRAME_SECONDS < MIN_CUE:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return [(s * FRAME_SECONDS, e * FRAME_SECONDS) for s, e in merged]


def transcribe_cues(wav_path, data_dir, log=print, threshold=0.5, use_words=False):
    """逐句识别：返回 [(开始秒, 结束秒, 文本)]，时间戳是这条 wav 的时间轴。"""
    import wave

    import numpy as np

    recognizer = _shared(data_dir, log)
    with wave.open(str(wav_path), "rb") as handle:
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16)
    spans = vad_segments(samples, rate, data_dir, log, threshold)   # 先试 VAD
    if spans is None:                                     # 没有 VAD 模型才退回能量判定
        spans = split_sentences(samples, rate)
    if not spans:
        return []
    cues = []
    for start, end in spans:
        chunk = samples[int(start * rate):int(end * rate)]
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, chunk.astype(np.float32) / 32768.0)
        recognizer.decode_stream(stream)
        text = (stream.result.text or "").strip()
        # 滤掉没内容的（"Yeah""哦""啊"、单个标点）：字幕上出现这些只会让画面很吵
        meaningful = sum(1 for char in text if char.isalnum() or "一" <= char <= "鿿")
        if text and meaningful >= 2:
            cues.extend(split_long_cue(start, end, text))  # 太长的拆成几条
    if use_words:
        words = whisper_words(wav_path, log=log)
        if words:
            cues = align_with_words(cues, words, log=log)
    if log:
        log(f"识别：{len(spans)} 句 → {len(cues)} 条非空字幕（{spans[-1][1]:.1f} 秒音频）")
    return cues


WHISPER_PAD = 0.6   # 找词时前后各放宽这么多秒（两模型的边界本来就不完全重合）


def whisper_words(wav_path, model_size="base", log=None):
    """用 faster-whisper 取**词级**时间戳：[(开始秒, 结束秒, 词)]。没装就返回 None。

    只用来校正时间轴，不用它的文字（实测中文口语不如 SenseVoice）。
    """
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    import wave

    with wave.open(str(wav_path), "rb") as handle:
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    model = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=4)
    segments, _ = model.transcribe(audio, language=None, word_timestamps=True, vad_filter=True,
                                   vad_parameters={"min_silence_duration_ms": 250})
    words = []
    for segment in segments:
        for word in segment.words or []:
            token = word.word.strip()
            if token:
                words.append((float(word.start), float(word.end), token))
    if log:
        log(f"whisper 词级时间戳：{len(words)} 个词")
    return words


def align_with_words(cues, words, log=None):
    """用词边界把每条字幕的时间轴收紧：取落在它附近的所有词的最早开始、最晚结束。"""
    if not words:
        return cues
    fixed = []
    adjusted = 0
    for start, end, text in cues:
        nearby = [w for w in words if w[0] >= start - WHISPER_PAD and w[1] <= end + WHISPER_PAD]
        if not nearby:
            fixed.append((start, end, text))
            continue
        new_start = max(0.0, min(w[0] for w in nearby))
        new_end = max(w[1] for w in nearby)
        # 只在明显收紧时才改（避免把正常的一句拉长）
        if new_end - new_start <= (end - start) + 0.4 and new_start >= start - WHISPER_PAD:
            if abs(new_start - start) > 0.05 or abs(new_end - end) > 0.05:
                adjusted += 1
            fixed.append((new_start, new_end, text))
        else:
            fixed.append((start, end, text))
    if log:
        log(f"时间轴校正：{adjusted}/{len(cues)} 条被收紧")
    return fixed


MAX_CUE_CHARS = 18   # 一条字幕最多这么多个字（竖版 1080 宽、54 号字，18 字要分两行）
SPLIT_PUNCT = "，。！？、；：,.!?;"


def split_long_cue(start, end, text):
    """一句话太长就拆成几条（时间按字数比例分配）。返回 [(开始, 结束, 文本)]。

    为什么必须拆：静音切句挡不住连续报点（实测有一句 16 秒 / 40 多字），
    整段当一条字幕会盖住半个画面，也根本看不清。
    """
    text = text.strip()
    if len(text) <= MAX_CUE_CHARS:
        return [(start, end, text)]
    # 先按标点切，再把每一段落按字数打包
    pieces, buffer = [], ""
    for char in text:
        buffer += char
        if char in SPLIT_PUNCT and len(buffer) >= 4:
            pieces.append(buffer)
            buffer = ""
    if buffer.strip():
        pieces.append(buffer)
    packed, current = [], ""
    for piece in pieces:
        if current and len(current) + len(piece) > MAX_CUE_CHARS:
            packed.append(current)
            current = piece
        else:
            current += piece
    if current:
        packed.append(current)
    # 兜底：连续报点没有标点（实测有一条 24 字、10 秒），这时按字数硬断
    hard = []
    for piece in packed:
        while len(piece) > MAX_CUE_CHARS:
            hard.append(piece[:MAX_CUE_CHARS])
            piece = piece[MAX_CUE_CHARS:]
        if piece:
            hard.append(piece)
    packed = hard
    # 时间按字数占比分配
    total = sum(len(p) for p in packed) or 1
    cues, cursor = [], start
    span = max(0.1, end - start)
    for piece in packed:
        share = span * len(piece) / total
        cues.append((cursor, min(end, cursor + share), piece.strip()))
        cursor += share
    return cues


OVERLAP_SECONDS = 0.3   # 两路的时间戳有 ±0.2 秒偏差，重叠这么久就当同一句


def merge_cues(*tracks, log=None):
    """合并多路识别：**第 1 路是基准**（mic，自己的口齿最准），后面几路只补它没覆盖的时间段。

    为什么要这样：同一句话在 mic 和 system 两轨上的时间戳能差 0.2–0.5 秒，
    简单按重叠去重会留下重复字幕（实测合并后有"我是A卡"和"我调不了这个玩意儿"各出现两次）。
    规则：
    - 第 1 路的每一条都保留；
    - 后面的路，只有当它那条**和第 1 路已保留的没有任何 0.3 秒以上重叠**时才加进来（那就是没人 mic 到的话，多半是队友）；
    - 后加入的如果彼此重叠，留文字最多的那条。
    """
    if not tracks:
        return []
    base = [(start, end, text, "me") for start, end, text in tracks[0]]
    base.sort(key=lambda c: (c[0], c[1]))
    kept = list(base)
    for extra in tracks[1:]:
        who = "mate"   # 第 2 路起都是队友那一侧（system/mix）
        for start, end, text in sorted(extra, key=lambda c: (c[0], c[1])):
            if not text.strip():
                continue
            clash = [k for k in kept
                     if min(end, k[1]) - max(start, k[0]) > OVERLAP_SECONDS]
            if clash:
                # 和已有的重叠：如果新这条**明显更长**（mic 那句被切碎了），换成新的；否则丢掉
                target = clash[0]
                if len(text) > len(target[2]) + 4:
                    kept[kept.index(target)] = (min(start, target[0]), max(end, target[1]), text, who)
                continue
            kept.append((start, end, text, who))
    kept.sort(key=lambda c: c[0])
    if log:
        log(f"合并：{sum(len(c) for c in tracks)} 条 → {len(kept)} 条"
            f"（自己 {len(base)} 条 + 队友 {len(kept) - len(base)} 条）")
    return kept


def transcribe_video_tracks(ffmpeg, video, data_dir, tracks=None, log=print, work_dir=None,
                            use_words=False):
    """把一路或多路音轨都识别一遍再合并。tracks：sidecar 的音轨名列表。

    自己的 mic 轨 + 队友所在的 system/mix 轨都要：
    - mic：只有自己说话，识别最准
    - system/mix：队友的声音在这里，但要靠 VAD 把枪声挡掉
    返回 [(开始秒, 结束秒, 文本)]，时间轴是这条视频的时间轴。
    """
    from pathlib import Path as _Path

    folder = _Path(work_dir or _Path(data_dir).parent)
    folder.mkdir(parents=True, exist_ok=True)
    names = tracks or []
    # 要识别哪几条：有 mic 就 mic + system（没有 system 就用 mix）
    picks = []
    if "mic" in names:
        picks.append(("mic", names.index("mic")))
    for wanted in ("system", "mix"):
        if wanted in names and wanted not in [n for n, _ in picks]:
            picks.append((wanted, names.index(wanted)))
            break
    if not picks:
        picks = [("mix", 0)]
    results = []
    for label, stream in picks:
        wav = folder / f"asr_{label}.wav"
        # system 轨做音量归一化：队友轻声说话时原始音量小，不归一化会漏（2026-12-08）
        ok, why = extract_wav(ffmpeg, video, wav, stream=stream)
        if not ok:
            log(f"抽 {label} 轨失败：{why}")
            continue
        # mic 只有人声，阈值 0.5 就够；system 里有枪声/爆炸，阈值 0.55（0.65 太严、会漏队友轻声）
        found = transcribe_cues(wav, data_dir, log=None, threshold=0.5 if label == "mic" else 0.55,
                                use_words=use_words)
        log(f"{label} 轨：{len(found)} 条")
        results.append(found)
        wav.unlink(missing_ok=True)
    return merge_cues(*results, log=log) if results else []


_SHARED = {}


def best_audio_stream(ffmpeg, video, tracks=None):
    """挑一条最适合识别的音轨：有麦克风那条就用它，否则用第 1 条。

    tracks：录像 sidecar 里的音轨名（["mix", "system", "mic"] 这种）。索引就是 ffmpeg 的 0:a:N。
    """
    if tracks and "mic" in tracks:
        return tracks.index("mic")
    return 0


def _shared(data_dir, log=print):
    """同一个进程里复用识别器（加载一次约 200 MB 常驻，别每次都读）。"""
    key = str(Path(data_dir).resolve())
    if key not in _SHARED:
        _SHARED[key] = Recognizer(data_dir, log=log)._load()
    return _SHARED[key]


class Recognizer:
    """懒加载的识别器：第一次 transcribe() 时才把模型读进内存（约 200 MB 常驻）。"""

    def __init__(self, data_dir, log=print):
        self.data_dir, self.log = data_dir, log
        self._inner = None

    def _load(self):
        if self._inner is not None:
            return self._inner
        import sherpa_onnx

        folder = model_dir(self.data_dir)
        if not ready(self.data_dir):
            raise FileNotFoundError("语音识别模型还没下载")
        self._inner = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(folder / "model.int8.onnx"), tokens=str(folder / "tokens.txt"),
            num_threads=4, use_itn=True, language="auto", debug=False)
        return self._inner

    def transcribe(self, wav_path):
        """返回 [(开始秒, 结束秒, 文本)]。时间戳是**这条音频**的时间轴。"""
        import wave

        import numpy as np

        recognizer = self._load()
        with wave.open(str(wav_path), "rb") as handle:
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, samples)
        recognizer.decode_stream(stream)
        text = (stream.result.text or "").strip()
        if not text:
            return []
        seconds = len(samples) / rate
        return [(0.0, seconds, text)]  # 兼容旧调用：整段一句；逐句请用 transcribe_cues


def extract_wav(ffmpeg, video, out, stream=0, log=print, normalise=False):
    """从成片抽一条 16 kHz 单声道 wav（识别输入）。返回 (成功?, 说明)。

    stream：用第几条音轨。**优先用麦克风那条**（2026-12-08 实测：混音轨里全是枪声，
    SenseVoice 会被音效带跑；麦克风轨干净得多，识别稳定很多）。
    """
    import recorder

    args = ["-i", str(video), "-vn", "-map", f"0:a:{stream}", "-ac", "1", "-ar", "16000"]
    if normalise:
        # 音量归一化：队友轻声说话时原始音量很小，VAD 和识别都容易漏（2026-12-08 用户反馈"队友的话有缺失"）
        args += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
    args += ["-c:a", "pcm_s16le", "-y", str(out)]
    code, err = recorder.run_ffmpeg(ffmpeg, args, timeout=300)
    if code != 0 or not Path(out).exists():
        return False, (err or "抽音频失败").strip()[-120:]
    return True, "ok"
