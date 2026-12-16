"""判断画面（screens.py）：全语言参照图几何对齐、单像素平移稳健性、比例投票与超大模板守卫。

不看截图（截图只在开发者电脑上）：把各语言画面的参照图贴回对应区域，
验证 detect()、AspectGuess 比例投票及 match() 纯色/尺寸守卫的正确性。

运行：python tests/test_screens.py
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent  # 项目文件夹
sys.path.insert(0, str(ROOT / "code"))  # 直接 python tests/test_screens.py 跑时也能 import 程序代码

import game_aspect
import game_lang
import layout
import legends
import screens
from ocr import load_config
from screens import ScreenDetector, load_template


class FakeEngine:
    """假的识别引擎：不管给它哪一块，都说读到了全部关键字（外观检查已经把它挡在外面了）。"""

    def __init__(self, text):
        self.text = text

    def __call__(self, piece):
        return SimpleNamespace(txts=(self.text,), scores=(1.0,))


def keywords_text(cfg):
    """所有画面的关键字拼成一句：假引擎看到哪一块都说这些都读到了。"""
    return "".join(k.split("|")[0] for spec in cfg["screens"].values() for k in spec["keywords"])


def frame_with(frame_size, base, box, gray, anchor=None, bg=25):
    """在一张空白截图上，按基准坐标 box 把 gray 贴上去（灰度图贴进彩色的截图里）。"""
    frame = np.full((frame_size[1], frame_size[0], 3), bg, dtype=np.uint8)
    x0, y0, x1, y1 = layout.Mapping(frame.shape, base, anchor).box(box)
    piece = cv2.cvtColor(cv2.resize(gray, (max(1, x1 - x0), max(1, y1 - y0)), interpolation=cv2.INTER_AREA),
                         cv2.COLOR_GRAY2BGR)
    frame[y0:y0 + piece.shape[0], x0:x0 + piece.shape[1]] = piece
    return frame


def check_detect_all_langs(out):
    """简中、英文、繁中所有带参照图的画面在 2K/1080p 与单像素平移下都稳定命中，且不受 EVO_HALF_RES 干扰。"""
    before = os.environ.get("EVO_HALF_RES")
    os.environ["EVO_HALF_RES"] = "1"
    try:
        wrong = []
        checked = 0
        for lang in game_lang.languages():
            cfg = load_config("screens.json", lang)
            det = ScreenDetector(FakeEngine(keywords_text(cfg)), cfg, lang)
            for name, spec in cfg["screens"].items():
                template = load_template(name, lang)
                if template is None:
                    continue
                checked += 1
                frame = frame_with((2560, 1440), cfg["base_resolution"], spec["template_box"], template, spec.get("anchor"))
                got = det.detect(frame)
                want = screens.screen_of(cfg, name)
                if got != want:
                    wrong.append((lang, name, want, got))
        # 单像素平移校验 高门槛 lobby_pubs 不因亚像素相移跌破门槛
        tw_cfg = load_config("screens.json", "zh-TW")
        tw_det = ScreenDetector(FakeEngine(keywords_text(tw_cfg)), tw_cfg, "zh-TW")
        tw_tmpl = load_template("lobby_pubs", "zh-TW")
        tb = tw_cfg["screens"]["lobby_pubs"]["template_box"]
        shifted = frame_with((1920, 1080), tw_cfg["base_resolution"], [tb[0], tb[1] + 1, tb[2], tb[3]],
                             tw_tmpl, tw_cfg["screens"]["lobby_pubs"].get("anchor"))
        shift_score = tw_det.similarity(shifted, "lobby_pubs")
        shift_ok = shift_score is not None and shift_score >= tw_cfg["screens"]["lobby_pubs"]["min_similarity"]
        shift_text = "None" if shift_score is None else f"{shift_score:.3f}"
        out[f"全语言画面识别（{checked} 项）不降质且不受 EVO_HALF_RES 影响（wrong={wrong or '无'}）"] = not wrong
        out[f"高门槛 lobby_pubs 单像素平移仍稳过门槛（score={shift_text}）"] = shift_ok
    finally:
        if before is None:
            os.environ.pop("EVO_HALF_RES", None)
        else:
            os.environ["EVO_HALF_RES"] = before


def check_aspect_vote_unaffected(out):
    """EVO_HALF_RES=1 下英文 16:10 拉伸大厅比例投票不发生 16:9 倒挂。"""
    before = os.environ.get("EVO_HALF_RES")
    os.environ["EVO_HALF_RES"] = "1"
    try:
        det = ScreenDetector(FakeEngine(""), lang="en")
        spec = det.cfg["screens"]["lobby"]
        tmpl = load_template("lobby", "en")
        layout.set_game_aspect(16 / 10)
        frame = frame_with((2560, 1440), det.cfg["base_resolution"], spec["template_box"], tmpl, spec.get("anchor"))
        layout.set_game_aspect(None)
        vote, source = game_aspect.AspectGuess(legends.LegendDetector(), lambda: [det]).vote(frame)
        voted_name = game_aspect.name(vote) if vote is not None else None
        out[f"英文 16:10 大厅比例投票不受 EVO_HALF_RES 倒挂（got={(voted_name, source)}）"] = voted_name == "16:10"
    finally:
        layout.set_game_aspect(None)
        if before is None:
            os.environ.pop("EVO_HALF_RES", None)
        else:
            os.environ["EVO_HALF_RES"] = before


def check_match_guards(out):
    """match() 纯色窗口不给假高分，_similarity() 遇到超大模板返回 -1.0 不抛 cv2.error。"""
    det = ScreenDetector(FakeEngine(""), load_config("screens.json"))
    flat = np.full((1440, 2560, 3), 24, np.uint8)
    flat_scores = {n: det.similarity(flat, n) for n in det.cfg["screens"]}
    flat_ok = all(s is None or s < det.cfg["min_similarity"] for s in flat_scores.values())
    tiny_results = []
    for shape in ((4, 4), (4, 500), (500, 4)):
        try:
            tiny_results.append(det._similarity(np.zeros(shape, dtype=np.float32), "summary"))
        except cv2.error:
            tiny_results.append("cv2.error")
    det.templates["summary"] = None
    missing_res = det._similarity(np.zeros((40, 200), dtype=np.float32), "summary")
    out[f"纯色帧所有画面外观相似度低于门槛（max={max(s for s in flat_scores.values() if s is not None):.3f}）"] = flat_ok
    out[f"参照图大于检查区域时安全返回 -1.0 且无参照图保持 None（got={(tiny_results, missing_res)}）"] = (
        tiny_results == [-1.0, -1.0, -1.0] and missing_res is None)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # 直接 python tests/test_screens.py 跑时，控制台不是 UTF-8 也能打对勾
    print("判断画面（screens.py）：全语言参照图对齐、单像素平移、比例投票与尺寸守卫")
    layout.set_game_aspect(None)
    layout.set_bars(None)
    out = {}
    check_detect_all_langs(out)
    check_aspect_vote_unaffected(out)
    check_match_guards(out)
    for name, ok in out.items():
        print(f"  {'✅' if ok else '❌'} {name}")
    return all(out.values())


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
