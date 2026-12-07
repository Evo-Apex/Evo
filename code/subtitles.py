"""烧字幕：把语音识别的结果排成 ASS，再交给 ffmpeg 画到成片上（2026-12-08）。

为什么要自己做 ASS：Evo 自带的精简 ffmpeg 之前没有任何字幕/文字滤镜（2026-12-08 实测滤镜表里连
drawtext 都没有），`tools/build_ffmpeg.py` 已经加上 libass 那一套；这条模块只负责"文本 → ASS"。

为什么用 ASS 而不是 drawtext：实测 30 秒竖版成片，`subtitles=` 6.1 秒、`ass=` 8.6 秒、
`drawtext=` 单条 5.7 秒 —— 几十条字幕就是几十级滤镜链，而且 drawtext 不会自动换行。

**时间轴**：字幕时间戳以 Evo 生成的 ASS 文件为准 —— 识别是对**已经拼好的成片**做的，
所以时间戳天然就是成片时间轴，不需要任何映射（见 docs/录像.md「烧字幕」）。

不做的事：不内置识别模型（模型太大，按需下载，见 asr.py）；不打包字体（用系统雅黑）。
"""

import re
import subprocess
from pathlib import Path

import recorder

FONT_NAME = "Microsoft YaHei"  # Windows 自带；libass 会去系统字体文件夹找
SCRIPT_NAME = "EvoSubtitle"
MATE_NAME = "EvoSubtitleMate"   # 队友那一路的样式（只在两人同时在说话时用到）

# 样式（用户可以在设置里调，这里给的是"竖版成片看着舒服"的默认）
DEFAULT_STYLE = {
    "font_size": 64,      # 1080×1920 下 64 px（2026-12-08 用户要"再大一点"，56 偏小）
    "primary": "&H00FFFFFF",   # 白字
    "outline": "&H00000000",   # 黑边
    "outline_width": 4,   # 描边加粗一点，暗部画面也看得清
    "shadow": 0,
    "margin_bottom": 300,      # 单人说话时离底部多远（避开平台的按钮/进度条）
    "margin_bottom_me": 430,   # 两人同时在说话时，自己的那行往上挪（2026-12-08 要求分上下两列）
    "mate_colour": "&H00E6E6E6",  # 队友的字稍微灰一点，和区分开
    "max_chars": 16,           # 一行最多几个字（字号变大，一行少放两个）
    "max_lines": 2,            # 最多两行，再多就截断（避免糊住半个画面）
}


def ass_time(seconds):
    """秒 → ASS 的时间写法 H:MM:SS.cc（ASS 只认两位小数、且是"厘秒"）。"""
    seconds = max(0.0, float(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def wrap(text, max_chars, max_lines):
    """按字数换行（中文没有空格可切）；超过 max_lines 就用省略号收尾。"""
    text = " ".join(str(text).split())
    if not text:
        return ""
    lines = [text[i:i + max_chars] for i in range(0, len(text), max_chars)]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(1, max_chars - 1)] + "…"
    return "\\N".join(lines)  # ASS 里的换行


def build_ass(cues, style=None, width=1080, height=1920):
    """cues: [(开始秒, 结束秒, 文本)] → ASS 文本。时间已经按升序排好；重叠的会被裁短。"""
    s = {**DEFAULT_STYLE, **(style or {})}
    lines = [
        "[Script Info]",
        f"Title: {SCRIPT_NAME}",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",  # 2 = 不自动换行，换行由我们自己的 \\N 决定
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: {SCRIPT_NAME},{FONT_NAME},{s['font_size']},{s['primary']},&H000000FF,{s['outline']},"
        f"&H64000000,0,0,0,0,100,100,0,0,1,{s['outline_width']},{s['shadow']},2,80,80,"
        f"{s['margin_bottom']},1",
        f"Style: {MATE_NAME},{FONT_NAME},{int(s['font_size'] * 0.92)},{s['mate_colour']},&H000000FF,"
        f"{s['outline']},&H64000000,0,0,0,0,100,100,0,0,1,{s['outline_width']},{s['shadow']},2,80,80,"
        f"{s['margin_bottom']},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    # 四个人一组时带说话人（"me" / "mate"）；三个人一组当全部是自己
    normalised = []
    for cue in cues:
        start, end, text = cue[0], cue[1], cue[2]
        who = cue[3] if len(cue) > 3 else "me"
        normalised.append((float(start), float(end), text, who))

    for index, (start, end, text, who) in enumerate(normalised):
        if end <= start:
            continue
        body = wrap(text, s["max_chars"], s["max_lines"])
        if not body:
            continue
        # 同一时刻另一路也在说话？（两条时间有重叠）
        others = [c for c in normalised
                  if c[3] != who and min(end, c[1]) - max(start, c[0]) > 0.05]
        if others:
            # 两人同时说：自己往上挪一列，队友留在下方
            style = SCRIPT_NAME if who == "me" else MATE_NAME
            margin = s["margin_bottom_me"] if who == "me" else s["margin_bottom"]
        else:
            style = SCRIPT_NAME if who == "me" else MATE_NAME
            margin = s["margin_bottom"]
        lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},{style},,0,0,{margin},,{body}")
    return "\n".join(lines) + "\n"


def write_ass(cues, out_path, style=None, width=1080, height=1920):
    """写出 .ass 文件（UTF-8 with BOM：libass 靠 BOM 判断编码，没有 BOM 时中文会乱码）。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_ass(cues, style, width, height), encoding="utf-8-sig")
    return out_path


def escape_filter_path(path):
    """ffmpeg 的滤镜参数里，Windows 路径的 `\\` 和 `:` 都要转义，最后整段用单引号包起来。"""
    text = str(Path(path).resolve()).replace("\\", "/")
    return text.replace(":", "\\:")


def subtitle_filter(ass_path, font_dir=None):
    """给 ffmpeg 用的 `-vf` 片段：把 ASS 烧到画面上。

    font_dir：额外的字体文件夹（一般不用给，libass 会找系统字体）。
    """
    parts = [f"subtitles='{escape_filter_path(ass_path)}'"]
    if font_dir:
        parts.append(f"fontsdir='{escape_filter_path(font_dir)}'")
    return ":".join(parts)


def burn(ffmpeg, video, ass_path, out, style=None, log=print):
    """把一个已经有 ASS 的视频，重新编一遍把字幕烧进去（保留音轨）。返回 (成功?, 说明)。

    注意：这一步要重新编码（不能 -c copy）；编码器选择和 publish_export 一致。
    """
    import publish_export

    encoder, args = publish_export.pick_encoder(ffmpeg)
    if encoder is None:
        return False, "这台电脑的 ffmpeg 没有能用的 H.264 编码器，烧不了字幕"
    command = ["-i", str(video), "-vf", subtitle_filter(ass_path), "-map", "0:v:0",
               "-map", "0:a:0?", "-c:v", encoder, *args, "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-y", str(out)]
    code, err = recorder.run_ffmpeg(ffmpeg, command, timeout=60 * 30)
    if code != 0:
        tail = (err or "").strip().splitlines()[-1] if (err or "").strip() else f"退出码 {code}"
        return False, f"烧字幕失败：{tail}"
    ok, why = publish_export.verify(ffmpeg, out, _platform_of(video))
    if not ok:
        return False, f"烧完自检没通过：{why}"
    return True, f"字幕已烧进 {Path(out).name}（{len(Path(str(out)).read_bytes()) // 1024 // 1024} MB）"


def _platform_of(video):
    """按视频的宽高猜是竖版还是横版（自校验只用来选目标尺寸）。"""
    info = None
    try:
        import publish_export
        info = publish_export.inspect(recorder.find_ffmpeg(), video)
    except Exception:  # noqa: BLE001 - 猜不出来就当竖版，反正只是校验尺寸
        info = None
    if info and info["width"] > info["height"]:
        return "bilibili"
    return "douyin"


CUE_LINE = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*$")


def parse_srt(path):
    """读 .srt → [(开始秒, 结束秒, 文本)]（识别引擎如果只给 SRT，就用它转成 ASS）。"""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    cues, start = [], None
    for raw in text.splitlines():
        match = CUE_LINE.match(raw)
        if match:
            h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in match.groups())
            start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
            end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
            cues.append([start, end, ""])
        elif raw.strip() and cues and cues[-1][2] == "":
            cues[-1][2] = raw.strip()
        elif not raw.strip() and cues:
            cues[-1][2] = cues[-1][2].strip()
    return [(c[0], c[1], c[2]) for c in cues if c[2].strip()]
