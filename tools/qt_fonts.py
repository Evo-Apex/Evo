"""取 Evo 界面上那行标语用的字体（开发工具）：python tools/qt_fonts.py

那行字是「APEX 爱好者」：APEX 用 Cinzel，爱好者用思源宋体（Noto Serif SC）ExtraLight，都是 OFL 许可
（assets/splash/OFL.txt）。原来给启动画面（code/splash.py）画的，2026-12-18 启动画面随 pywebview 壳一起
删了，字体和这个工具留着——以后总览页要画那行标语直接用（Qt 的 QFontDatabase 认 TTF，不认 woff2）。

从 Google Fonts 只取要用的那几个字（css2 的 text= 参数，每个文件几 KB），存进 assets/splash/，随安装包
发。改了 TAGLINE 里的字就重新运行一次再提交（目录名还叫 splash 是历史原因，里面只有这两个字体和许可）。

联网：只有手动运行这个工具时访问 fonts.googleapis.com / fonts.gstatic.com，程序运行时不访问。
"""

import re
import sys
import urllib.parse
import urllib.request

import code_path  # noqa: F401  让下面能 import 程序代码

from paths import APP_DIR

FONT_DIR = APP_DIR / "assets" / "splash"
FAMILIES = ["Cinzel", "Noto Serif SC:wght@200"]  # Google Fonts 上的名字和粗细
TAGLINE = ["APEX", "爱好者"]  # 要取的字，和 FAMILIES 一一对应
FILES = ["Cinzel-tagline.ttf", "NotoSerifSC-ExtraLight-tagline.ttf"]  # 存成什么名字


def fetch(family, text):
    query = urllib.parse.urlencode({"family": family, "text": text})
    # 不带浏览器的 User-Agent 时，Google Fonts 给 TTF（PIL 直接能读）
    css = urllib.request.urlopen(f"https://fonts.googleapis.com/css2?{query}", timeout=30).read().decode()
    url = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", css).group(1)
    return urllib.request.urlopen(url, timeout=30).read()


def main():
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    for family, text, filename in zip(FAMILIES, TAGLINE, FILES, strict=True):
        data = fetch(family, text)
        if data[:4] not in (b"\x00\x01\x00\x00", b"true"):
            sys.exit(f"{family}：下下来的不是 TTF")
        (FONT_DIR / filename).write_bytes(data)
        print(f"{filename}：{text}，{len(data)} 字节")


if __name__ == "__main__":
    main()