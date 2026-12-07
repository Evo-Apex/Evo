"""字幕：时间轴写法、换行、双列分栏、SRT 解析、超长句拆分、双轨合并。

这些全是纯函数，不加载识别模型（跑得很快，几毫秒）。
内容覆盖 docs/录像.md「烧字幕」里定下来的做法。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import report  # noqa: E402

import asr  # noqa: E402
import subtitles  # noqa: E402


def time_checks():
    out = {}
    out["0 秒"] = subtitles.ass_time(0) == "0:00:00.00"
    out["65.5 秒"] = subtitles.ass_time(65.5) == "0:01:05.50"
    out["1 小时"] = subtitles.ass_time(3725.25) == "1:02:05.25"
    out["负数当 0（ASS 不认负时间）"] = subtitles.ass_time(-3) == "0:00:00.00"
    return out


def wrap_checks():
    out = {}
    out["短句不换行"] = subtitles.wrap("打得漂亮", 18, 2) == "打得漂亮"
    out["长句按字数换行"] = subtitles.wrap("一" * 20, 18, 2) == "一" * 18 + "\\N" + "一" * 2
    out["超过两行用省略号"] = subtitles.wrap("二" * 60, 18, 2).endswith("…")
    out["空文本给空串"] = subtitles.wrap("   ", 18, 2) == ""
    out["多余空白压成一个"] = subtitles.wrap("a   b", 18, 2) == "a b"
    return out


def style_checks():
    out = {}
    text = subtitles.build_ass([(0.0, 1.0, "一句话", "me")], style={"font_size": 64})
    out["有 Script Info 段"] = "[Script Info]" in text
    out["有两种样式（自己 + 队友）"] = "Style: EvoSubtitle," in text and "Style: EvoSubtitleMate," in text
    out["字号按设置写进去"] = ",64," in text
    out["事件格式行在"] = "[Events]" in text and "Dialogue:" in text
    return out


def lane_checks():
    """核心：两人同时说话才分上下两列（2026-12-08 定的做法）。"""
    out = {}
    single = subtitles.build_ass([(0.0, 2.0, "只有我说", "me")], style={"margin_bottom": 300,
                                                                     "margin_bottom_me": 430})
    out["单人说话：在默认位置（300）"] = ",300,," in single.split("Dialogue:")[1]

    pair = subtitles.build_ass([(0.0, 3.0, "我说", "me"), (1.0, 3.0, "队友说", "mate")],
                               style={"margin_bottom": 300, "margin_bottom_me": 430})
    lines = [line for line in pair.splitlines() if line.startswith("Dialogue:")]
    own = [line for line in lines if "EvoSubtitle," in line]
    mate = [line for line in lines if "EvoSubtitleMate," in line]
    out["两人同时说话：自己有、队友也有"] = bool(own) and bool(mate)
    out["自己往上挪（430）"] = ",430,," in own[0]
    out["队友留在下方（300）"] = ",300,," in mate[0]
    out["两人不重叠时都不挪"] = all(",300,," in line for line in
                             [ln for ln in subtitles.build_ass(
                                 [(0.0, 1.0, "我", "me"), (2.0, 3.0, "队友", "mate")],
                                 style={"margin_bottom": 300, "margin_bottom_me": 430}
                             ).splitlines() if ln.startswith("Dialogue:")])
    out["不给说话人也当自己"] = "EvoSubtitle," in subtitles.build_ass([(0.0, 1.0, "一句话")])
    return out


def srt_checks():
    import tempfile

    out = {}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "a.srt"
        path.write_text("1\r\n00:00:01,500 --> 00:00:03,000\r\n第一句\r\n\r\n"
                        "2\r\n00:01:05,250 --> 00:01:07,000\r\n第二句\r\n", encoding="utf-8")
        cues = subtitles.parse_srt(path)
        out[f"SRT 读出 {len(cues)} 条"] = len(cues) == 2
        out["时间算对（1.5 秒）"] = abs(cues[0][0] - 1.5) < 0.01
        out["第二句 65.25 秒"] = abs(cues[1][0] - 65.25) < 0.01
        out["文字读出来"] = cues[0][2] == "第一句"
    return out


def long_cue_checks():
    out = {}
    short = asr.split_long_cue(0.0, 2.0, "很短")
    out["短句不拆"] = len(short) == 1

    long = asr.split_long_cue(0.0, 6.0, "一" * 40)
    out[f"40 字拆成 {len(long)} 条"] = len(long) >= 3
    out["每条不超过上限"] = all(len(text) <= asr.MAX_CUE_CHARS for _, _, text in long)
    out["时间首尾接上"] = abs(long[0][0]) < 0.01 and abs(long[-1][1] - 6.0) < 0.01
    out["时间不倒退"] = all(long[i][1] <= long[i + 1][0] + 0.01 for i in range(len(long) - 1))
    return out


def merge_checks():
    out = {}
    mine = [(0.0, 2.0, "我说的"), (5.0, 7.0, "我又说")]
    mate = [(1.0, 2.5, "队友插一句"), (9.0, 10.0, "队友自己说")]
    merged = asr.merge_cues(mine, mate)
    out[f"合并后 {len(merged)} 条"] = len(merged) >= 3
    out["自己的都在"] = all(any(text == cue[2] for cue in merged) for _, _, text in mine)
    out["mic 没覆盖的队友补进来"] = any(cue[2] == "队友自己说" for cue in merged)
    out["带说话人标记"] = all(len(cue) == 4 for cue in merged)
    out["自己是 me"] = any(cue[3] == "me" for cue in merged if cue[2] == "我说的")
    out["队友是 mate"] = any(cue[3] == "mate" for cue in merged if cue[2] == "队友自己说")
    out["按时间排好"] = [cue[0] for cue in merged] == sorted(cue[0] for cue in merged)
    out["只给一路也正常"] = len(asr.merge_cues(mine)) == len(mine)
    out["空输入给空"] = asr.merge_cues() == []
    return out


def checks():
    return {**time_checks(), **wrap_checks(), **style_checks(), **lane_checks(),
            **srt_checks(), **long_cue_checks(), **merge_checks()}


def main():
    """run_all.py 通过 main() 调这一组（返回 False 算没通过）。"""
    print("字幕（时间写法、换行、双列分栏、SRT、超长句拆分、双轨合并）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
