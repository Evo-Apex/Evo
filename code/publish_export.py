"""一键出片：把录好的片段做成能直接发的成片 —— 竖版 9:16 / 横版 16:9。字幕可选（--subtitles）。

为什么要有它（2026-12-08 用户提的，参考 autoclip）：现在玩家要发抖音/小红书/B站，得自己拿别的软件
剪、转竖版、做封面。Evo 已经有自动切好的高光片段（highlights.py），再往前一步就能"一键出片"。

范围（**明确不做**，免得误解）：
- **不做烧录字幕**：那要语音识别模型（几十 MB~GB），和"轻量、安装包体积"的原则冲突，要单独评估。
- **不做跟随说话人取景**：Apex 里没有"谁在说话、人在哪"的信息，画面里也没有可追踪的镜头，
  自动换镜头做不到（用户 2026-12-08 也确认不做）。

这一版只做：**片段 → 竖版/横版成片 → 按平台命名**。封面先不做（2026-12-08 用户：效果不好，先撤）。
要重新编码（转竖版要裁切/缩放），所以必须挑一个这台电脑能用的编码器：优先硬件（N 卡/A 卡/Intel），
没有就 libx264；一个都没有就明确告诉玩家"这台电脑的 ffmpeg 编不了"，别给个坏文件。

**两种导出方式**（2026-12-09 加的）：
- `exact`（默认，原来的做法）：缩放 + 重编码，可选烧字幕。竖版必须走这条。
- `fast`（快速、无损）：`-c copy` 直接拼，不重编码，所以逐帧无损、1 秒内出片。**只给横版、按原分辨率输出**
  （16:9 的片段本来就够发 B站/YouTube，横版不需要裁切缩放，重编码纯属白费画质和时间）。
  前提是所有片段的编码参数一致（`fast_compatible` 从文件里读回来比），不一致 / 拼不成 / 成片不合格一律
  回退 `exact` 并在日志里写原因；**竖版 + fast 直接拒绝**（竖版要裁切 + 模糊铺底，非重编码不可）。
  代价：`-c copy` 的切点只能落在关键帧上，开头最多早 2 秒（Evo 每 2 秒一个关键帧），实测见 `docs/录像.md`。

用法：
    python code/publish_export.py <片段或整局.mp4> --platform douyin
    python code/publish_export.py <片段或整局.mp4> --platform bilibili --fast
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import recorder

# 平台预设（2026-12-08）：几乎是"竖版还是横版 + 时长上限提醒"。max_seconds = 0 表示不提醒。
PLATFORMS = {
    "douyin": {"label": "抖音", "aspect": "9:16", "max_seconds": 0},
    "xiaohongshu": {"label": "小红书", "aspect": "9:16", "max_seconds": 0},
    "tiktok": {"label": "TikTok", "aspect": "9:16", "max_seconds": 60},
    "shorts": {"label": "YouTube Shorts", "aspect": "9:16", "max_seconds": 60},
    "reels": {"label": "Instagram Reels", "aspect": "9:16", "max_seconds": 90},
    "bilibili": {"label": "B站", "aspect": "16:9", "max_seconds": 0},
    "youtube": {"label": "YouTube", "aspect": "16:9", "max_seconds": 0},
}

SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080)}
VERTICAL_ZOOM = 1.35  # 竖版把游戏画面放大多少倍（1.0 = 原尺寸居中，填不满；2.7 = 撑满但切掉两侧 HUD）

# 导出方式（2026-12-09）：exact = 缩放 + 重编码（竖版必须）；fast = 直接复制（-c copy）、不重编码，只给横版原分辨率
METHODS = ("exact", "fast")
FAST_ASPECTS = ("16:9",)  # 能直接发的比例：横版原样就行；竖版要裁切 + 模糊铺底，非重编码不可
FAST_RATIO_TOLERANCE = 0.01  # 原录像得是 16:9（±1%）才直接复制：16:10、4:3 的成片要补黑边，补不了
# 直接复制能不能拼成一条，就看这几项完全一致（fast_compatible 从文件里读回来比）
SIG_LABELS = {"video": "视频编码", "pix_fmt": "像素格式", "size": "分辨率", "fps": "帧率",
              "sar": "像素宽高比", "audio": "音频参数"}
PIX_FMTS = ("yuv420p", "yuvj420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le",
            "nv12", "nv16", "p010le", "p016le", "bgr24", "rgb24")

# 编码器候选（按顺序试）：硬件先，软编垫底。key 是 ffmpeg 的 -encoders 里出现的名字。
ENCODERS = (
    ("h264_nvenc", ["-preset", "p4", "-rc", "vbr", "-cq", "21"]),
    ("h264_amf", ["-quality", "balanced", "-rc", "cqp", "-qp_i", "21", "-qp_p", "23"]),
    ("h264_qsv", ["-preset", "medium", "-global_quality", "21"]),
    ("libx264", ["-preset", "veryfast", "-crf", "21"]),
)


def encoder_names(ffmpeg):
    """ffmpeg 这台机器能用的编码器名字（小写集合）。跑不起来就当空。"""
    try:
        done = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                              timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return set()
    names = set()
    for line in done.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1].lower())
    return names


_PICKED = {}  # ffmpeg 路径 → (编码器, 参数)：试编一次要几百毫秒，选一次就记住


def pick_encoder(ffmpeg):
    """(编码器名字, 参数) —— **真的试编一帧**、成功的第一个；都不行返回 (None, [])。

    2026-12-08 实测：`-encoders` 里列出了 h264_nvenc，但这台机器是 A 卡，nvenc 初始化直接失败（退出码非 0）。
    "列出来"不等于"能用"，所以必须真编一帧再决定。
    """
    if ffmpeg in _PICKED:
        return _PICKED[ffmpeg]
    available = encoder_names(ffmpeg)
    chosen = (None, [])
    for name, args in ENCODERS:
        if name not in available:
            continue
        code, _ = recorder.run_ffmpeg(ffmpeg, ["-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.1",
                                              "-frames:v", "1", "-c:v", name, *args,
                                              "-f", "null", "-"], timeout=60)
        if code == 0:
            chosen = (name, args)
            break
    _PICKED[ffmpeg] = chosen
    return chosen


def filter_graph(aspect):
    """视频滤镜：竖版把画面模糊铺满上下、中间放原画面；横版按比例缩放加黑边。"""
    width, height = SIZES[aspect]
    if aspect == "9:16":
        # 2026-12-08 实测三版后定的：游戏画面放大 VERTICAL_ZOOM 倍居中，上下用同一帧的**窄**模糊边填。
        # 为什么不用别的两种：撑满再裁会把两侧 HUD（血量/武器/队友）全切掉；完整画面又只占 1/4 高度、手机上太小。
        zoom = int(width * VERTICAL_ZOOM)
        return (f"[0:v]split=2[bg][fg];"
                f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},gblur=sigma=30[bgb];"
                f"[fg]scale={zoom}:-2[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]")
    return (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v]")


def output_name(source, platform, method="exact"):
    """成片的名字：原片段名 + 平台（平台之间不会互相覆盖）+ 导出方式（快速导出带 `_fast`。

    2026-12-09：两种方式都出同名文件时，后出的会悄悄盖掉前一个，玩家以为"快速这么糊"其实是被重的编码盖了。
    """
    suffix = "_fast" if method == "fast" else ""
    return f"{Path(source).stem}_{platform}{suffix}.mp4"


def duration_of(path):
    """视频秒数；读不出来返回 None（走 recorder.mp4_duration，读的是 MP4 的 mvhd）。"""
    return recorder.mp4_duration(str(path))


def track_names(source):
    """录像旁 .json 记的音轨名（recorder.TRACK_TITLES 的顺序，例如 ["mix", "system", "mic"]）；没有返回 []。"""
    side = Path(source).with_suffix(".json")
    try:
        meta = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    tracks = (meta.get("audio") or {}).get("tracks")
    return [str(x) for x in tracks] if isinstance(tracks, list) else []


def audio_plan(source):
    """出片时怎么处理声音：(额外滤镜, 想映射的音频流)。

    出片只要**一条**音轨（多音轨是录制阶段的事）：
    - Evo 录的第 1 条就是"混音"，直接 `-map 0:a:0?`；
    - 第 1 条不是混音（别的软件录的多轨、没有混音轨）时，把几条 amix 成一条，别丢声音。
    """
    names = track_names(source)
    if len(names) > 1 and names[0] != "mix":
        inputs = "".join(f"[0:a:{i}]" for i in range(len(names)))
        return f"{inputs}amix=inputs={len(names)}:duration=longest:normalize=0[a]", "-map", "[a]"
    return None, "-map", "0:a:0?"


SIG_TIMEOUT = 60  # 读一个文件的编码参数最多等几秒（只读文件头，323 MB 的整局实测 0.2 秒）


def stream_signature(ffmpeg, path):
    """用 ffmpeg 读回来这个文件的编码参数（只读文件头、不解码）。读不出来返回 None。

    fast 导出是 `-c copy` 直接拼：两段的视频编码 / 分辨率 / 帧率 / 第 1 条音轨的参数只要差一样，拼出来
    就会花屏、音画不同步，或者 ffmpeg 干脆拼不上。**必须从文件里读回来比**——名字像不像、设置页写什么都不算。
    """
    try:
        done = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=SIG_TIMEOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    lines = done.stderr.splitlines()
    video = next((ln for ln in lines if "Stream #" in ln and "Video:" in ln), "")
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video) if video else None
    if not size:  # 没有视频轨、文件坏了
        return None
    codec = re.search(r"Video:\s*(\w+)", video)
    profile = re.search(r"Video:\s*\w+\s*\(([^)]+)\)", video)
    pix = next((p for p in PIX_FMTS if re.search(rf"(?<![\w.]){p}(?![\w])", video)), "")
    fps = re.search(r"([\d.]+)\s*fps", video)
    sar = re.search(r"SAR (\d+):(\d+)", video)
    audio = next((ln for ln in lines if "Stream #" in ln and "Audio:" in ln), "")
    a_codec = re.search(r"Audio:\s*(\w+)", audio)
    a_rate = re.search(r"(\d+)\s*Hz", audio)
    a_channels = re.search(r"Hz,\s*([\w. ]+?),", audio)
    return {
        "video": f"{codec.group(1) if codec else '?'} ({profile.group(1) if profile else '?'})",
        "pix_fmt": pix or "?",
        "size": f"{int(size.group(1))}x{int(size.group(2))}",
        "fps": fps.group(1) if fps else "?",
        "sar": f"{sar.group(1)}:{sar.group(2)}" if sar else "1:1",
        "audio": (f"{a_codec.group(1) if a_codec else '?'} {a_rate.group(1) if a_rate else '?'} Hz "
                  f"{a_channels.group(1).strip() if a_channels else '?'}") if audio else "没有声音",
        # 读回来的分辨率（fast 的输出就是它，verify 按它核对，不用猜）
        "_width": int(size.group(1)), "_height": int(size.group(2)),
    }


def signature_diff(first, second):
    """两份编码参数哪里不一样（中文）；完全一样返回 ""。"""
    for key, label in SIG_LABELS.items():
        if first.get(key) != second.get(key):
            return f"{label}（{first.get(key)} vs {second.get(key)}）"
    return ""


def fast_compatible(ffmpeg, sources):
    """这些片段能不能直接复制拼起来：(能?, 不能的原因, 第一份编码参数)。

    2026-12-09 实测：Evo 自己录的整局和它切出来的高光都是同一套参数（h264 High / 1920x1080 / 60 fps /
    aac 48000 stereo），所以"同一局切出来的几段"永远对得上；对不上的是拿别的软件录的、或者中途改过画质设置。
    """
    signatures = []
    for source in sources:
        signature = stream_signature(ffmpeg, source)
        if signature is None:
            return False, f"读不出 {Path(source).name} 的编码参数", None
        signatures.append(signature)
    for source, signature in zip(sources[1:], signatures[1:]):
        diff = signature_diff(signatures[0], signature)
        if diff:
            return False, f"{Path(source).name} 和第一段的{diff}不一样", None
    return True, "", signatures[0]


def inspect(ffmpeg, path):
    """读回成片的实际情况：{"width", "height", "sar", "audio", "decodes"}。读不出来返回 None。"""
    try:
        done = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    text = done.stderr
    video = next((ln for ln in text.splitlines() if "Video:" in ln), "")
    size = re.search(r"(\d{2,5})x(\d{2,5})(?:\s|,)", video)
    sar = re.search(r"SAR (\d+):(\d+)", video)
    if not size:
        return None
    audio = text.count("Audio:")
    # 能不能解出第一帧：解不出来就是坏文件
    try:
        frame = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path),
                                "-frames:v", "1", "-f", "null", "-"], capture_output=True, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        decodes = frame.returncode == 0
    except (OSError, subprocess.SubprocessError):
        decodes = False  # 超时/起不来就算解不出来，不让它抛出去
    return {"width": int(size.group(1)), "height": int(size.group(2)),
            "sar": f"{sar.group(1)}:{sar.group(2)}" if sar else "1:1",
            "audio": audio, "decodes": decodes}


def verify(ffmpeg, path, platform, fast_size=None):
    """成片合格吗：(合格?, 说明)。要：分辨率对、SAR 1:1、只有一条音轨、能解出帧。

    fast_size：快速导出的成片是**原始录像的分辨率**（不缩放），按它核对；不给就按平台预设的尺寸。
    """
    want = fast_size or SIZES[PLATFORMS[platform]["aspect"]]
    info = inspect(ffmpeg, path)
    if info is None:
        return False, "读不出成片信息（文件可能坏了）"
    if (info["width"], info["height"]) != want:
        return False, f"分辨率是 {info['width']}x{info['height']}，应该是 {want[0]}x{want[1]}"
    if info["sar"] != "1:1":
        return False, f"像素宽高比是 {info['sar']}（不是 1:1，有些播放器会拉歪）"
    if info["audio"] > 1:
        return False, f"成片里有 {info['audio']} 条音轨（只应有 1 条）"
    if not info["decodes"]:
        return False, "解不出第一帧"
    return True, f"{info['width']}x{info['height']}、SAR 1:1、{info['audio']} 条音轨"


def _inputs(sources, out):
    """ffmpeg 的输入参数 +（多段时要用的）拼接列表文件。exact / fast 共用：几段都靠 concat 列表接起来。"""
    if len(sources) == 1:
        return None, ["-i", str(sources[0])]
    list_file = Path(out).with_suffix(".concat.txt")
    list_file.write_text("".join(f"file '{Path(s).as_posix()}'\n" for s in sources), encoding="utf-8")
    return list_file, ["-f", "concat", "-safe", "0", "-i", str(list_file)]


def _done(cfg, out, encoder, log=print):
    """出好片的那一行：名字、时长、用的编码器；平台有时长上限时提醒一句（以前这段写在不执行的 return 后面）。"""
    seconds = duration_of(out)
    took = f"{seconds:.0f} 秒" if seconds else "时长未知"
    if cfg["max_seconds"] and seconds and seconds > cfg["max_seconds"]:
        log(f"⚠ {cfg['label']} 一般只收 {cfg['max_seconds']} 秒以内的，这条 {seconds:.0f} 秒，可能要再剪短")
    return True, f"{cfg['label']}：{Path(out).name}（{took}，{encoder}）"


def render(ffmpeg, sources, out, platform, log=print, subtitles=None, method="exact"):
    """把 sources（一个或多个片段）做成 out（成片）。返回 (成功?, 说明)。

    method="exact"（默认，原来的做法）：按平台缩放 + 重编码，竖版必须走这条；subtitles 给了就同一次编码烧进去。
    method="fast"：`-c copy` 直接拼、不重编码，逐帧无损、1 秒内出片，只给横版、原分辨率输出。
        前置检查不过（编码参数不一致 / 读不出来 / 拼不成 / 成片不合格）就回退 exact，日志里写原因。
        竖版 + fast 不退回、直接拒绝：竖版要裁切 + 模糊铺底，非重编码不可。

    subtitles: 已经生成好的 .ass 路径（时间轴必须已经是**成片**的时间轴）；给了就同一次编码烧进去。
    """
    cfg = PLATFORMS.get(platform)
    if cfg is None:
        return False, f"不认识的平台：{platform}"
    if method not in METHODS:
        return False, f"不认识的导出方式：{method}（只有 {'、'.join(METHODS)}）"
    if method == "fast":
        return _render_fast(ffmpeg, sources, out, platform, log=log, subtitles=subtitles)
    encoder, args = pick_encoder(ffmpeg)
    if encoder is None:
        return False, "这台电脑的 ffmpeg 没有能用的 H.264 编码器（N 卡/A 卡/Intel/libx264 都没有），出不了片"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    list_file, cmd = _inputs(sources, out)
    audio_filter, map_flag, audio_target = audio_plan(sources[0])
    graph = filter_graph(cfg["aspect"])
    if subtitles:
        import subtitles as subtitle_module
        # ASS 烧在竖版/横版滤镜之后（先摆好构图再画字，字的位置才按成片的坐标算）
        graph = graph.replace(",setsar=1", "," + subtitle_module.subtitle_filter(subtitles) + ",setsar=1", 1)
    if audio_filter:
        graph = f"{graph};{audio_filter}"  # 两条链：视频 [v]、音频 [a]

    def command_for(enc, enc_args):
        """按这个编码器拼整条命令（重编时要用它自己那套参数，不然参数对不上、必失败）。"""
        return [*cmd, "-filter_complex", graph, "-map", "[v]", map_flag, audio_target,
                "-c:v", enc, *enc_args, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", "-metadata:s:v:0", "rotate=0",  # 明确不写旋转标记
                "-y", str(out)]

    code, err = recorder.run_ffmpeg(ffmpeg, command_for(encoder, args), timeout=60 * 30)
    if list_file is not None:
        list_file.unlink(missing_ok=True)
    if code != 0:
        return False, (err.strip().splitlines()[-1] if err.strip() else f"ffmpeg 退出码 {code}")
    good, why = verify(ffmpeg, out, platform)
    if good:
        return _done(cfg, out, encoder, log)
    # 编码器写出了不合格的东西（分辨率/SAR/音轨数不对）：换下一个编码器、用它自己的参数重编一次
    for name, extra in ENCODERS:
        if name == encoder:
            continue
        code2, err2 = recorder.run_ffmpeg(ffmpeg, command_for(name, extra), timeout=60 * 30)
        if code2 != 0:
            continue
        good2, why2 = verify(ffmpeg, out, platform)
        if good2:
            log(f"⚠ {encoder} 出的成片不合格（{why}），换成 {name} 重编通过")
            return _done(cfg, out, name, log)
        why = why2
    Path(out).unlink(missing_ok=True)  # 都不行：把不合格的文件删掉，别留在玩家的导出目录里
    return False, f"出片不合格（{why}），换编码器也没成功"


def _render_fast(ffmpeg, sources, out, platform, log=print, subtitles=None):
    """快速导出：`-c copy` 把片段直接拼成成片，**不重编码**，所以逐帧无损、1 秒内出片。

    只支持横版、按原分辨率输出：16:9 的录像本来就够发 B站/YouTube，横版不需要裁切缩放。
    前置检查不过就回退 exact（日志写原因），绝不产出拼坏的文件；竖版 + fast 直接拒绝。
    """
    cfg = PLATFORMS[platform]
    label = cfg["label"]
    if cfg["aspect"] not in FAST_ASPECTS:
        return False, (f"{label}是竖版：竖版要裁切 + 模糊铺底，必须重新编码，快速导出（不重编码）做不了；"
                       f"用精确导出（--method exact）")
    if subtitles:
        return False, "快速导出是直接复制、不重新编码，烧不了字幕；要字幕请用精确导出（--method exact）"
    ok, reason, signature = fast_compatible(ffmpeg, sources)
    if not ok:
        log(f"⚠ 快速导出用不了（{reason}），回退精确导出（要重新编码，慢一些但一定成）")
        return render(ffmpeg, sources, out, platform, log=log, method="exact")
    width, height = signature["_width"], signature["_height"]
    if abs(width / height - 16 / 9) > FAST_RATIO_TOLERANCE:
        # 16:10、4:3 的录像（`recorder.Options` 的画布跟着游戏画面的比例）：成片要补黑边才凑成 16:9，
        # 直接复制补不了，出来的文件比例不对，横版平台预设就不算数了
        log(f"⚠ 原始录像是 {width}x{height}（不是 16:9），横版成片要保持 16:9（两边补黑边），直接复制补不了，"
            f"回退精确导出")
        return render(ffmpeg, sources, out, platform, log=log, method="exact")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    list_file, cmd = _inputs(sources, out)
    # 成片只要一条音轨（和精确导出一致）：-c copy 没法 amix，就取第 1 条，名字照 .json 里记的
    titles = recorder.track_title_args(track_names(sources[0])[:1])
    try:
        code, err = recorder.run_ffmpeg(ffmpeg, [
            *cmd, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", *titles,
            "-movflags", "+faststart", "-metadata:s:v:0", "rotate=0", "-f", "mp4", "-y", str(out)], timeout=300)
    finally:
        if list_file is not None:
            list_file.unlink(missing_ok=True)
    if code != 0:
        lines = [x for x in (err or "").strip().splitlines() if x.strip()]
        Path(out).unlink(missing_ok=True)  # 拼了一半的别留
        log(f"⚠ 直接复制没成功（{lines[-1] if lines else code}），回退精确导出")
        return render(ffmpeg, sources, out, platform, log=log, method="exact")
    good, why = verify(ffmpeg, out, platform, (signature["_width"], signature["_height"]))
    if not good:
        Path(out).unlink(missing_ok=True)  # 坏文件删掉，别留在导出目录里
        log(f"⚠ 快速导出的成片不合格（{why}），回退精确导出")
        return render(ffmpeg, sources, out, platform, log=log, method="exact")
    return _done(cfg, out, "直接复制、没重编码", log)


def _font(size):
    """中文字体：Windows 自带的微软雅黑；找不到就用 Pillow 默认字体（英文能看、中文会方框）。"""
    from PIL import ImageFont

    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main(argv=None):
    parser = argparse.ArgumentParser(description="一键出片：片段 → 竖版/横版成片")
    parser.add_argument("sources", nargs="+", help="片段或整局录像（可以给多个）")
    parser.add_argument("--platform", default="douyin", choices=sorted(PLATFORMS), help="发到哪里")
    parser.add_argument("--out", help="输出文件（默认和第一个片段同目录）")
    parser.add_argument("--subtitles", metavar="ASS",
                        help="把这条 .ass 字幕烧进成片（默认不烧；字幕是可选功能）")
    parser.add_argument("--method", default="exact", choices=METHODS,
                        help="exact = 缩放重编码（竖版必须，默认）；fast = 直接复制（只给横版，1 秒出片、零损失）")
    parser.add_argument("--fast", action="store_true", help="等于 --method fast（横版原画质直出）")
    args = parser.parse_args(argv)
    method = "fast" if (args.fast or args.method == "fast") else "exact"
    ffmpeg = recorder.find_ffmpeg()
    if not ffmpeg:
        print("找不到 ffmpeg")
        return 1
    out = Path(args.out) if args.out else Path(args.sources[0]).with_name(
        output_name(args.sources[0], args.platform, method))
    ok, message = render(ffmpeg, args.sources, out, args.platform,
                         subtitles=args.subtitles, method=method)
    print(("✅ " if ok else "❌ ") + message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
