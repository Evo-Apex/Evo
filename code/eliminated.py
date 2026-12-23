"""识别淘汰画面：小队被淘汰时屏幕中间弹出的"全军覆没 / 排名第 X"，读出名次。

- "全军覆没"那行几秒后会消失，只读"排名第 X"（怎么认出这个画面见 config/screens.json）
- 字很大、背后是深色横条，比总结页右上角的"第 X"好读；只有一行字，读一次约 50 毫秒
- 格式要严格："排名第"后面紧跟 1–2 位数字，并且在合理范围内（config/eliminated.json），否则当作没读到
- 冠军不会被淘汰，所以没有这个画面

用法：python code/eliminated.py 截图1.png [截图2.png ...]
"""

import argparse
import re
import sys
from pathlib import Path

import game_lang
from ocr import SMALL_CROP_PARAMS, create_engine, load_config, load_image, read_lines

CONFIG_NAME = "eliminated.json"


def read_eliminated(engine, img, cfg):
    """识别一张淘汰画面。返回 {"placement": 17 或 None, "raw": 读到的原文, "score": 置信度或 None}。"""
    spec = cfg["placement"]
    lines = read_lines(engine, img, spec["roi"], cfg, spec.get("anchor"))
    low, high = spec["range"]
    replace = cfg.get("replace", {})
    replace_chars = [re.escape(k) for k, v in replace.items() if len(k) == 1 and v.isdigit()]
    # 先匹配前缀再清洗数字组 避免全局替换破坏英文前缀中的 l 或 I 并用分支避免字符类元字符歧义
    digit_pattern = f"(?:[0-9]|{'|'.join(replace_chars)})" if replace_chars else r"\d"
    pattern = spec["pattern"].replace(r"\d", digit_pattern)
    for text, score in lines:
        m = re.search(pattern, text.replace(" ", ""), re.IGNORECASE)
        if not m:
            continue
        digits = m[1]
        for wrong, right in replace.items():
            digits = digits.replace(wrong, right)
        if digits.isascii() and digits.isdigit() and score >= cfg["min_score"] and low <= int(digits) <= high:
            return {"placement": int(digits), "raw": text, "score": score}
    return {"placement": None, "raw": " ".join(t for t, _ in lines), "score": max((s for _, s in lines), default=None)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="识别淘汰画面上的名次（排名第 X）")
    parser.add_argument("images", type=Path, nargs="+", help="淘汰画面截图")
    parser.add_argument("--lang", choices=game_lang.languages(), default=game_lang.DEFAULT,
                        help="游戏语言（默认简体中文 zh-CN）")
    args = parser.parse_args()

    cfg = load_config(CONFIG_NAME, args.lang)
    engine = create_engine(SMALL_CROP_PARAMS)
    for path in args.images:
        r = read_eliminated(engine, load_image(path), cfg)
        score = "-" if r["score"] is None else f"{r['score']:.3f}"
        print(f"{path.name:40s} 名次 {r['placement'] or '-'}（原文 {r['raw'] or '无'}，置信度 {score}）")


if __name__ == "__main__":
    main()
