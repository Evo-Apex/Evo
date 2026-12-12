"""一键出片的单测：平台预设、滤镜、编码器试编、文件名、两种导出方式（exact / fast）。

覆盖 code/publish_export.py（依赖 recorder.py 的 run_ffmpeg）；不需要真 ffmpeg。
"""

import subprocess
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


def _sig(width=1920, height=1080, audio="aac 48000 Hz stereo", fps="60"):
    """假的编码参数（形状和 stream_signature 从 ffmpeg 里读回来的一样）。"""
    return {"video": "h264 (High)", "pix_fmt": "yuv420p", "size": f"{width}x{height}", "fps": fps,
            "sar": "1:1", "audio": audio, "_width": width, "_height": height}


def fast_checks():
    """快速导出（2026-12-09）：`-c copy` 直接拼、只给横版；前置检查不过就回退精确导出，竖版直接拒绝。"""
    out = {}
    import tempfile

    with tempfile.TemporaryDirectory() as folder_name:
        folder = Path(folder_name)
        a, b = folder / "a.mp4", folder / "b.mp4"
        a.write_bytes(b"")
        b.write_bytes(b"")

        # 1) 横版 + 快速：一条 -c copy 命令、没有 -filter_complex / -c:v
        captured = {}

        def copy_run(ffmpeg, args, timeout=30, cwd=None):
            captured.setdefault("args", list(args))
            return 0, ""

        logs = []
        with mock.patch.object(publish_export, "stream_signature", lambda ffmpeg, path: _sig()), \
                mock.patch.object(publish_export.recorder, "run_ffmpeg", copy_run), \
                mock.patch.object(publish_export, "verify", lambda *a, **k: (True, "ok")), \
                mock.patch.object(publish_export, "duration_of", lambda path: 18.0):
            ok_fast, message_fast = publish_export.render("ffmpeg.exe", [a, b], folder / "out.mp4", "bilibili",
                                                         method="fast", log=logs.append)
        args = captured.get("args", [])
        joined = " ".join(args)
        out[f"横版 + 快速：直接复制、不重编码（{message_fast[:26]}）"] = (
            ok_fast and "-c copy" in joined and "-c:v" not in args and "-filter_complex" not in joined)
        out["快速也只要一条音轨、带 faststart"] = "-map 0:a:0?" in joined and "+faststart" in joined
        out[f"没写回退日志（{logs}）"] = not any("回退" in line for line in logs)
        out["快速不留拼接列表文件"] = not (folder / "out.concat.txt").exists()

        # 2) 竖版 + 快速：直接拒绝（竖版要裁切 + 模糊铺底，非重编码不可），不退回
        ok_v, message_v = publish_export.render("ffmpeg.exe", [a], folder / "v.mp4", "douyin",
                                                method="fast", log=lambda *x: None)
        out[f"竖版 + 快速：直接拒绝（{message_v[:24]}）"] = (
            not ok_v and "竖版" in message_v and "重新编码" in message_v)
        out["竖版 + 快速不会再试一遍、没写文件"] = not (folder / "v.mp4").exists()

        # 3) 两段参数不一样（分辨率不同）：回退精确导出，日志里说清哪里不一样
        signatures = [_sig(1920, 1080), _sig(1280, 720)]
        seen, logs = [], []
        with mock.patch.object(publish_export, "stream_signature", lambda ffmpeg, path: signatures.pop(0)), \
                mock.patch.object(publish_export, "pick_encoder", lambda ffmpeg: ("h264_amf", ["-qp_i", "21"])), \
                mock.patch.object(publish_export.recorder, "run_ffmpeg",
                                  lambda ffmpeg, args, timeout=30, cwd=None: (seen.append(list(args)), (0, ""))[1]), \
                mock.patch.object(publish_export, "verify", lambda *a, **k: (True, "ok")), \
                mock.patch.object(publish_export, "duration_of", lambda path: 18.0):
            ok_mix, message_mix = publish_export.render("ffmpeg.exe", [a, b], folder / "f.mp4", "bilibili",
                                                        method="fast", log=logs.append)
        out[f"参数不一致：回退精确导出（{message_mix[:26]}）"] = ok_mix and any("回退" in x for x in logs)
        out[f"回退的日志说清哪里不一样（{logs[0][:34] if logs else ''}）"] = any("分辨率" in x for x in logs)
        out["回退是真的重编码（命令里有 -c:v、没有 -c copy）"] = bool(seen) and "-c:v" in seen[-1] and "-c copy" not in seen[-1]

        # 4) 原始录像本身不是 16:9（16:10 的 1728x1080）：成片要补黑边才凑成 16:9，补不了 → 回退
        logs = []
        with mock.patch.object(publish_export, "stream_signature", lambda ffmpeg, path: _sig(1728, 1080)), \
                mock.patch.object(publish_export, "pick_encoder", lambda ffmpeg: ("h264_amf", ["-qp_i", "21"])), \
                mock.patch.object(publish_export.recorder, "run_ffmpeg", lambda *a, **k: (0, "")), \
                mock.patch.object(publish_export, "verify", lambda *a, **k: (True, "ok")), \
                mock.patch.object(publish_export, "duration_of", lambda path: 11.0):
            ok_ratio, message_ratio = publish_export.render("ffmpeg.exe", [a], folder / "r.mp4", "youtube",
                                                           method="fast", log=logs.append)
        out[f"原录像不是 16:9：也回退精确导出（{message_ratio[:20]}）"] = (
            ok_ratio and any("16:9" in x for x in logs))

    # 4) 文件名：快速 / 精确不撞名
    out["快速的文件名带 _fast（不会盖掉精确导出）"] = (
        publish_export.output_name("/x/2026-12-02_224208_探路者.mp4", "bilibili", "fast")
        == "2026-12-02_224208_探路者_bilibili_fast.mp4"
        and publish_export.output_name("/x/2026-12-02_224208_探路者.mp4", "bilibili")
        == "2026-12-02_224208_探路者_bilibili.mp4")

    # 5) 编码参数一样 / 不一样，说得出来
    out["参数完全一样：说不出差别"] = publish_export.signature_diff(_sig(), _sig()) == ""
    out[f"帧率不一样能说出来（{publish_export.signature_diff(_sig(), _sig(fps='30'))}）"] = (
        "帧率" in publish_export.signature_diff(_sig(), _sig(fps="30")))
    out["没有声音 vs 有声音也算不一样"] = (
        "音频参数" in publish_export.signature_diff(_sig(), _sig(audio="没有声音")))

    # 6) 从 ffmpeg 的输出里解析（拿真录像的输出原文：h264 High / 1920x1080 / 60 fps / aac 48000 stereo）
    text = ("Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':\n"
            "  Duration: 00:06:47.00, start: 0.000000, bitrate: 6357 kb/s\n"
            "  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive),"
            " 1920x1080 [SAR 1:1 DAR 16:9], 5849 kb/s, 60 fps, 60 tbr, 15360 tbn (default)\n"
            "  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 163 kb/s (default)\n")
    with mock.patch.object(subprocess, "run", lambda *a, **k: mock.Mock(stderr=text, returncode=0)):
        sig_read = publish_export.stream_signature("ffmpeg.exe", "x.mp4")
    out[f"读得回来编码参数（{sig_read and sig_read['size']}）"] = (
        sig_read is not None and (sig_read["_width"], sig_read["_height"]) == (1920, 1080)
        and (sig_read["video"], sig_read["pix_fmt"], sig_read["fps"]) == ("h264 (High)", "yuv420p", "60"))
    out[f"读得回来音频参数（{sig_read and sig_read['audio']}）"] = (
        sig_read is not None and sig_read["audio"] == "aac 48000 Hz stereo")
    with mock.patch.object(subprocess, "run", lambda *a, **k: mock.Mock(stderr="不是媒体文件\n", returncode=1)):
        out["读不出来时返回 None（当作不能快速导出）"] = publish_export.stream_signature("ffmpeg.exe", "x.mp4") is None
    return out


def cli_checks():
    """命令行的 --fast（2026-12-09）：等于 --method fast，默认文件名也带 _fast。"""
    out = {}
    calls = []

    def fake_render(ffmpeg, sources, path, platform, log=print, subtitles=None, method="exact"):
        calls.append((method, Path(path).name))
        return True, "ok"

    with mock.patch.object(publish_export.recorder, "find_ffmpeg", lambda: "ffmpeg.exe"), \
            mock.patch.object(publish_export, "render", fake_render):
        code = publish_export.main(["/x/a.mp4", "--platform", "bilibili", "--fast"])
        publish_export.main(["/x/a.mp4", "--platform", "bilibili"])
    out[f"--fast 走快速导出、名字带 _fast（{calls}）"] = (
        code == 0 and calls[0] == ("fast", "a_bilibili_fast.mp4"))
    out["不给 --fast 时还是精确导出、名字不带 _fast"] = calls[1] == ("exact", "a_bilibili.mp4")
    return out


def checks():
    return {**preset_checks(), **filter_checks(), **encoder_checks(), **render_checks(),
            **name_checks(), **audio_checks(), **fast_checks(), **cli_checks()}


def main():
    print("一键出片：平台预设、竖版/横版滤镜、编码器试编、文件名、快速导出")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)


def main():
    print("一键出片：平台预设、竖版/横版滤镜、编码器试编、文件名、快速导出")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)