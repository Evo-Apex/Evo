"""换算截图像素、基准坐标和浏览器显示坐标并比较识别区域。"""

import math

import layout

from .models import CalibrationValidationError, _content_rect, _number, _numbers, _resolution


def bars_to_content_rect(resolution, bars):
    """按像素取整四侧黑边的厚度，返回有效画面 (x, y, 宽, 高)。"""
    width, height = _resolution(resolution)
    if bars is None:
        return 0, 0, width, height
    left, top, right, bottom = _numbers(bars, 4, "bars")
    if min(left, top, right, bottom) < 0 or left + right >= 1 or top + bottom >= 1:
        raise CalibrationValidationError("bars 必须是留有有效画面的非负比例")
    x, y = round(left * width), round(top * height)
    return _content_rect((x, y, width - x - round(right * width), height - y - round(bottom * height)),
                         (width, height))


def content_rect_to_bars(resolution, content_rect):
    """返回左、上、右、下黑边的厚度比例，整图有效时返回 None。"""
    width, height = _resolution(resolution)
    x, y, w, h = _content_rect(content_rect, (width, height))
    bars = x / width, y / height, (width - x - w) / width, (height - y - h) / height
    return bars if any(bars) else None


def _clamp_span(start, length, limit, min_size):
    end = min(start + length, limit)
    start = min(max(0, start), limit - min_size)
    return start, max(min_size, end - start)


def clamp_pixel_roi(roi, resolution, min_size=1):
    """裁到截图边界，区域过小时补到最小尺寸并留在截图内。"""
    width, height = _resolution(resolution)
    x, y, w, h = _numbers(roi, 4, "roi")
    minimum = _number(min_size, "min_size")
    if not 0 < minimum <= min(width, height):
        raise CalibrationValidationError("min_size 必须大于零且不超过截图宽高")
    x, w = _clamp_span(x, w, width, minimum)
    y, h = _clamp_span(y, h, height, minimum)
    return x, y, w, h


def image_to_normalized(pixel_roi, resolution):
    """将截图像素矩形换算成相对于整张截图的比例。"""
    width, height = _resolution(resolution)
    x, y, w, h = _numbers(pixel_roi, 4, "pixel_roi")
    return x / width, y / height, w / width, h / height


def normalized_to_image(norm_roi, resolution):
    """将整图比例矩形换算成截图坐标并保留小数像素。"""
    width, height = _resolution(resolution)
    x, y, w, h = _numbers(norm_roi, 4, "norm_roi")
    return x * width, y * height, w * width, h * height


def _mapping(resolution, base, anchor, aspect, bars):
    width, height = _resolution(resolution)
    return layout.Mapping((height, width), base, anchor=anchor, aspect=aspect, bars=bars)


def base_to_image(base_roi, resolution, base=(1920, 1080), anchor=None, aspect=None, bars=None):
    """按 layout.Mapping 换算基准坐标，保留小数像素以便往返编辑。

    aspect 或 bars 传 None 时沿用 layout 的当前设置。要指定无黑边，可传四个零。
    """
    x, y, w, h = _numbers(base_roi, 4, "base_roi")
    mapping = _mapping(resolution, base, anchor, aspect, bars)
    return (mapping.x0 + (x + mapping.dx) * mapping.sx, mapping.y0 + (y + mapping.dy) * mapping.sy,
            w * mapping.sx, h * mapping.sy)


def image_to_base(pixel_roi, resolution, base=(1920, 1080), anchor=None, aspect=None, bars=None):
    """按 layout.Mapping 的原点、锚点偏移和横纵缩放反算基准坐标。"""
    x, y, w, h = _numbers(pixel_roi, 4, "pixel_roi")
    mapping = _mapping(resolution, base, anchor, aspect, bars)
    return ((x - mapping.x0) / mapping.sx - mapping.dx, (y - mapping.y0) / mapping.sy - mapping.dy,
            w / mapping.sx, h / mapping.sy)


def _browser_mapping(stage_rect, image_size, zoom, pan):
    left, top, width, height = _numbers(stage_rect, 4, "stage_rect")
    image_w, image_h = _resolution(image_size)
    zoom = _number(zoom, "zoom")
    pan_x, pan_y = _numbers(pan, 2, "pan")
    if min(width, height, zoom) <= 0:
        raise CalibrationValidationError("浏览器渲染框的宽高和缩放必须大于零")
    return left + pan_x, top + pan_y, width * zoom / image_w, height * zoom / image_h


def browser_to_image_point(client_x, client_y, stage_rect, image_size, zoom=1.0, pan=(0.0, 0.0)):
    """将视口 CSS 像素点换算成截图坐标。

    stage_rect 是实际渲染框时用默认 zoom 和 pan。也可传变换前的图片渲染框，
    zoom 以它的左上角为原点，pan 是缩放后在视口中平移的 CSS 像素。
    渲染框的两轴各自与原图宽高配对，允许不同的横纵比例。
    """
    left, top, sx, sy = _browser_mapping(stage_rect, image_size, zoom, pan)
    x, y = _number(client_x, "client_x"), _number(client_y, "client_y")
    return (x - left) / sx, (y - top) / sy


def browser_to_image_rect(display_rect, stage_rect, image_size, zoom=1.0, pan=(0.0, 0.0)):
    """将视口 CSS 像素矩形换算成截图矩形，渲染框约定与点换算一致。"""
    left, top, sx, sy = _browser_mapping(stage_rect, image_size, zoom, pan)
    x, y, w, h = _numbers(display_rect, 4, "display_rect")
    return (x - left) / sx, (y - top) / sy, w / sx, h / sy


def image_to_browser_rect(pixel_roi, stage_rect, image_size, zoom=1.0, pan=(0.0, 0.0)):
    """将截图矩形换算成视口 CSS 像素矩形，沿用相同的渲染框约定。"""
    left, top, sx, sy = _browser_mapping(stage_rect, image_size, zoom, pan)
    x, y, w, h = _numbers(pixel_roi, 4, "pixel_roi")
    return left + x * sx, top + y * sy, w * sx, h * sy


def roi_iou(box_a, box_b) -> float:
    """计算两个矩形的交并比，无交集或零面积时返回零。"""
    ax, ay, aw, ah = _numbers(box_a, 4, "box_a")
    bx, by, bw, bh = _numbers(box_b, 4, "box_b")
    w = min(ax + aw, bx + bw) - max(ax, bx)
    h = min(ay + ah, by + bh) - max(ay, by)
    if w <= 0 or h <= 0:
        return 0.0
    intersection = w * h
    return min(1.0, intersection / (aw * ah + bw * bh - intersection))


def roi_center_error(box_a, box_b) -> float:
    """计算两个矩形中心之间的欧氏距离。"""
    ax, ay, aw, ah = _numbers(box_a, 4, "box_a")
    bx, by, bw, bh = _numbers(box_b, 4, "box_b")
    return math.hypot((ax + aw / 2) - (bx + bw / 2), (ay + ah / 2) - (by + bh / 2))


def roi_edge_error(box_a, box_b) -> float:
    """返回两个矩形的四条对应边中最大的绝对偏差。"""
    ax, ay, aw, ah = _numbers(box_a, 4, "box_a")
    bx, by, bw, bh = _numbers(box_b, 4, "box_b")
    return max(abs(ax - bx), abs(ay - by), abs((ax + aw) - (bx + bw)), abs((ay + ah) - (by + bh)))
