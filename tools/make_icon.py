"""生成 Evo 的图标：python tools/make_icon.py  →  assets/icon/evo.svg、assets/icon/evo.png，和官网的图标

图标（2026-10-22 用户给的设计稿）：深色圆角方块上一个由横杠组成的 "E"：一根竖笔，三条右端斜切的横杠，
最上面一条是蓝色，下面两条和竖笔是白色。设计稿是按 1024 的网格画的，下面的数字都是这个网格上的坐标。

- assets/icon/evo.svg：圣诞版矢量原稿
- assets/icon/evo.png：1024 像素，程序里的圣诞图标都从它来（托盘、exe、窗口、面板、分享图片，见 code/icons.py）
- 官网（site/ 在本机才有）：favicon.ico（16、32、48）、img/favicon-e-32.png、img/evo-e.png（页头和首页大图，256）。
  官网图片缓存一天，换了图标要换文件名（网页里 4 个 .html 跟着改），打开官网才马上看到新的

改了下面的形状或颜色，再运行一次就行；之后 python tools/build.py 重新打包，exe 的图标才会变。
"""

import io
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent  # 项目文件夹（本文件在 tools/ 里）
ICON_DIR = ROOT / "assets" / "icon"
SITE = ROOT.parent / "site"  # 官网仓库：Evo 仓库旁边的 site（E:\Evo-Apex\site，2026-12-03 起从 Evo 里拆出来，只在开发电脑上）

GRID = 1024
RADIUS = 224  # 方块的圆角
TILE = "#0F141A"  # 方块：深色
WHITE = "#E8ECF1"
BLUE = "#3B9EFF"
# 竖笔宽 128，横杠高 112、间隔 104，右端斜切：往下 112 往左缩 64
STEM_AND_ARMS = [(256, 240), (384, 240), (384, 456), (664, 456), (600, 568), (384, 568),
                 (384, 672), (568, 672), (504, 784), (256, 784)]  # 白色：竖笔 + 中间、下面两条横杠
TOP_ARM = [(384, 240), (768, 240), (704, 352), (384, 352)]  # 蓝色：最上面一条
MARK = ((STEM_AND_ARMS, WHITE), (TOP_ARM, BLUE))
CHRISTMAS_TILE = "#102F2A"
HAT_CROWN = [(499, 182), (629, 115), (706, 110), (768, 134), (808, 188), (839, 283),
             (796, 315), (757, 235), (754, 283)]
HAT_BRIM = [(499, 160), (758, 258), (777, 287), (764, 322), (732, 334), (473, 236), (459, 208), (472, 174)]
HAT_POM = [(833, 242), (872, 265), (883, 304), (860, 343), (821, 354), (782, 331), (771, 292), (794, 253)]
CHRISTMAS_MARK = ((STEM_AND_ARMS, WHITE), (TOP_ARM, "#5CD4AD"), (HAT_CROWN, "#F45161"),
                  (HAT_BRIM, "#FFF1DB"), (HAT_POM, "#FFF1DB"))
SUPERSAMPLE = 4  # 先画 4 倍大再缩小，边缘更平滑


def svg():
    def path(points):
        (x0, y0), *rest = points
        return f"M{x0} {y0}" + "".join(f"L{x} {y}" for x, y in rest) + "Z"
    shapes = "".join(f'<path d="{path(points)}" fill="{color}"/>\n' for points, color in CHRISTMAS_MARK)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {GRID} {GRID}">\n'
            f'<rect width="{GRID}" height="{GRID}" rx="{RADIUS}" fill="{CHRISTMAS_TILE}"/>\n'
            f'{shapes}</svg>\n')


def render(size, *, tile=TILE, mark=MARK):
    """画成 size × size 的 PNG（圆角外面透明）。"""
    big = size * SUPERSAMPLE
    k = big / GRID
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=RADIUS * k, fill=tile)
    for points, color in mark:  # 挪半个像素：PIL 会把边线上的像素也涂上，不挪会胖一圈
        d.polygon([(x * k - 0.5, y * k - 0.5) for x, y in points], fill=color)
    return img.resize((size, size), Image.LANCZOS)


def save(path, data):
    path.write_bytes(data)
    print(f"已写 {path.relative_to(ROOT)}")


def png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def main():
    save(ICON_DIR / "evo.svg", svg().encode())
    save(ICON_DIR / "evo.png", png(render(GRID, tile=CHRISTMAS_TILE, mark=CHRISTMAS_MARK)))
    if not SITE.is_dir():
        print(f"没有官网仓库（{SITE}），跳过官网的图标")
        return
    save(SITE / "img" / "evo-e.png", png(render(256)))
    save(SITE / "img" / "favicon-e-32.png", png(render(32)))
    sizes = (16, 32, 48)
    buf = io.BytesIO()
    render(48).save(buf, "ICO", sizes=[(s, s) for s in sizes], append_images=[render(s) for s in sizes[:-1]])
    save(SITE / "favicon.ico", buf.getvalue())


if __name__ == "__main__":
    main()
