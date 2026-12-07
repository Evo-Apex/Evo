"""一键出片的单测：平台预设、滤镜、编码器试编、文件名。

覆盖 code/publish_export.py（依赖 recorder.py 的 run_ffmpeg）；不需要真 ffmpeg。
"""

import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

from fake_game import report  # noqa: E402

import publish_export  # noqa: E402


def preset_checks():
    out = {}
    out[f"7 个平台（{sorted(publish_export.PLATFORMS)}）"] = sorted(publish_export.PLATFORMS) == [
        "bilibili", "douyin", "reels", "shorts", "tiktok", "xiaohongshu", "youtube"]
    out["竖版的都是 9:16、横版的是 16:9"] = (
        all(publish_export.PLATFORMS[k]["aspect"] == "9:16"
            for k in ("douyin", "xiaohongshu", "tiktok", "shorts", "reels"))
        and all(publish_export.PLATFORMS[k]["aspect"] == "16:9" for k in ("bilibili", "youtube")))
    out["只有 TikTok / Shorts / Reels 有时长提醒"] = (
        publish_export.PLATFORMS["tiktok"]["max_seconds"] == 60
        and publish_export.PLATFORMS["shorts"]["max_seconds"] == 60
        and publish_export.PLATFORMS["reels"]["max_seconds"] == 90
        and publish_export.PLATFORMS["douyin"]["max_seconds"] == 0)
    out[f"尺寸：9:16 = {publish_export.SIZES['9:16']}、16:9 = {publish_export.SIZES['16:9']}"] = (
        publish_export.SIZES == {"9:16": (1080, 1920), "16:9": (1920, 1080)})
    return out


def filter_checks():
    out = {}
    vertical = publish_export.filter_graph("9:16")
    out["竖版：1080x1920、模糊铺满、居中叠加"] = (
        "1080:1920" in vertical and "gblur" in vertical and "overlay=(W-w)/2:(H-h)/2" in vertical)
    wide = publish_export.filter_graph("16:9")
    out["横版：1920x1080、等比缩放 + 黑边"] = (
        "1920:1080" in wide and "pad=1920:1080" in wide and "gblur" not in wide)
    out["两种都输出 yuv420p（发到平台别花屏）"] = "format=yuv420p" in vertical and "format=yuv420p" in wide
    return out


def encoder_checks():
    out = {}
    with mock.patch.object(publish_export, "encoder_names", lambda ffmpeg: {"h264_nvenc", "h264_amf", "h264_qsv"}):
        seen = []

        def fake_run(ffmpeg, args, timeout=30, cwd=None):
            name = args[args.index("-c:v") + 1]
            seen.append(name)
            return (0 if name == "h264_amf" else 4294967295), ""

        publish_export._PICKED.clear()
        with mock.patch.object(publish_export.recorder, "run_ffmpeg", fake_run):
            name, args = publish_export.pick_encoder("ffmpeg.exe")
        out[f"试编失败的要跳过、挑到真的能用的（{name}）"] = name == "h264_amf"
        out[f"是按顺序试的（{seen}）"] = seen == ["h264_nvenc", "h264_amf"]
        out["参数跟着编码器走（amf 带 -rc / -qp_i）"] = "-rc" in args and "-qp_i" in args
        # 第二次不再试（缓存）
        with mock.patch.object(publish_export.recorder, "run_ffmpeg", lambda *a, **k: (0, "")):
            again = publish_export.pick_encoder("ffmpeg.exe")
        out["选过一次就记住（不再试编）"] = again == (name, args)
    publish_export._PICKED.clear()

    with mock.patch.object(publish_export, "encoder_names", lambda ffmpeg: set()):
        with mock.patch.object(publish_export.recorder, "run_ffmpeg", lambda *a, **k: (0, "")):
            out["一个编码器都没有：返回 (None, [])"] = publish_export.pick_encoder("x.exe") == (None, [])
    publish_export._PICKED.clear()
    return out


def render_checks():
    out = {}
    with mock.patch.object(publish_export, "pick_encoder", lambda ffmpeg: (None, [])):
        ok, message = publish_export.render("ffmpeg.exe", ["a.mp4"], "out.mp4", "douyin")
        out[f"没有编码器时说清楚、不写坏文件（{message[:20]}）"] = not ok and "编码器" in message
    out["不认识的平台直接拒绝"] = not publish_export.render("ffmpeg.exe", ["a.mp4"], "out.mp4", "myspace")[0]

    captured = {}

    def fake_run(ffmpeg, args, timeout=30, cwd=None):
        captured.setdefault("args", args)
        return 0, ""

    with mock.patch.object(publish_export, "pick_encoder", lambda ffmpeg: ("h264_amf", ["-qp_i", "21"])), \
            mock.patch.object(publish_export.recorder, "run_ffmpeg", fake_run), \
            mock.patch.object(publish_export, "duration_of", lambda path: 12.0), \
            mock.patch.object(publish_export, "verify", lambda ffmpeg, path, platform: (True, "ok")), \
            mock.patch.object(Path, "mkdir", lambda *a, **k: None):
        ok, message = publish_export.render("ffmpeg.exe", ["a.mp4"], Path("out.mp4"), "tiktok", log=lambda *a: None)
    args = captured.get("args", [])
    out[f"单段：一条命令出片（{message[:24]}）"] = ok and "-filter_complex" in args and "-c:v" in args
    out["带上音频映射、AAC、faststart"] = "-map" in args and "aac" in args and "+faststart" in " ".join(args)

    # 自校验：编完读回来不对，就换编码器再编一次；都不行就明确失败（2026-12-08）
    asked = []

    def fake_run2(ffmpeg, args, timeout=30, cwd=None):
        asked.append(args[args.index("-c:v") + 1] if "-c:v" in args else "?")
        return 0, ""

    with mock.patch.object(publish_export, "pick_encoder", lambda ffmpeg: ("h264_amf", ["-qp_i", "21"])), \
            mock.patch.object(publish_export.recorder, "run_ffmpeg", fake_run2), \
            mock.patch.object(publish_export, "verify", lambda ffmpeg, path, platform: (False, "分辨率不对")), \
            mock.patch.object(publish_export, "duration_of", lambda path: 12.0), \
            mock.patch.object(Path, "mkdir", lambda *a, **k: None):
        ok_bad, message_bad = publish_export.render("ffmpeg.exe", ["a.mp4"], Path("out.mp4"), "douyin",
                                                    log=lambda *a: None)
    out[f"成片不合格：说清楚、不假装成功（{message_bad[:26]}）"] = not ok_bad and "不合格" in message_bad
    out[f"不合格时会换别的编码器再试（试过 {sorted(set(asked))[:3]}）"] = len(set(asked)) >= 2
    return out


def name_checks():
    out = {}
    out[f"成片名字带平台（{publish_export.output_name('2026-12-02_224208_探路者.mp4', 'douyin')}）"] = (
        publish_export.output_name("/x/2026-12-02_224208_探路者.mp4", "douyin")
        == "2026-12-02_224208_探路者_douyin.mp4")
    return out


def audio_checks():
    """出片只要一条音轨（2026-12-08 用户明确：多音轨是录制阶段的事，出片要合并成一条）。"""
    out = {}
    import json
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "a.mp4"
        source.write_bytes(b"")
        side = source.with_suffix(".json")

        side.write_text(json.dumps({"audio": {"tracks": ["mix", "system", "mic"]}}), encoding="utf-8")
        out[f"sidecar 读得出音轨名（{publish_export.track_names(source)}）"] = (
            publish_export.track_names(source) == ["mix", "system", "mic"])
        out["第 1 条是混音：直接取第 1 条"] = publish_export.audio_plan(source)[1:] == ("-map", "0:a:0?")

        side.write_text(json.dumps({"audio": {"tracks": ["system", "mic"]}}), encoding="utf-8")
        graph, flag, target = publish_export.audio_plan(source)
        out[f"第 1 条不是混音：amix 成一条（{graph[:24]}…）"] = "amix=inputs=2" in graph and target == "[a]"
        out["amix 也走 -map [a]"] = flag == "-map"

        side.write_text("坏 json", encoding="utf-8")
        out["sidecar 是坏的：当作没有音轨信息、取第 1 条"] = publish_export.audio_plan(source)[1:] == (
            "-map", "0:a:0?")
        side.unlink()
        out["没有 sidecar：取第 1 条"] = publish_export.audio_plan(source)[1:] == ("-map", "0:a:0?")
    return out


def checks():
    return {**preset_checks(), **filter_checks(), **encoder_checks(), **render_checks(),
            **name_checks(), **audio_checks()}


def main():
    print("一键出片：平台预设、竖版/横版滤镜、编码器试编、文件名")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)