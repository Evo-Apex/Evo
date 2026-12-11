"""在截图的预测窗口内定位总结页的视觉和文字锚点。"""

from dataclasses import dataclass, replace
from math import ceil, floor

from .geometry import bars_to_content_rect, content_rect_to_bars

Box = tuple[int, int, int, int]
SUMMARY_ANCHOR_GROUPS = {
    "center_card": ("screen_summary", "kda", "damage", "survival_time", "revives", "respawns", "player_name"),
    "top_banner": ("banner",),
    "top_right": ("placement", "squad_kills"),
}
_STRETCH_RATIOS = (0.75, 0.85, 0.9, 1.0, 1.15, 1.25, 1.33)


@dataclass
class AnchorMatch:
    """锚点的位置、两轴变换及匹配证据。"""

    anchor_id: str
    found: bool
    box: Box
    predicted_box: Box
    score: float = 0.0
    second_score: float | None = None
    ambiguous: bool = False
    scale_x: float = 1.0
    scale_y: float = 1.0
    dx: float = 0.0
    dy: float = 0.0
    ocr_verified: bool = False
    ocr_text: str = ""
    ocr_score: float | None = None
    method: str = "predicted"
    fit_issue: str | None = None


def fitted_anchor(anchor_id, predicted_box, x, y, sx, sy, **evidence):
    """以预测框左上角为原点记录两轴缩放和位移。"""
    px, py, w, h = predicted_box
    return AnchorMatch(anchor_id, True, (round(x), round(y), round(w * sx), round(h * sy)), predicted_box,
                       scale_x=sx, scale_y=sy, dx=x - px, dy=y - py, **evidence)


def detect_content_rect(img, aspect=None) -> tuple[Box, tuple[float, float, float, float] | None]:
    """从成对的画面边界检测黑边，证据不足时沿用游戏规则。"""
    import numpy as np

    import game_aspect

    h, w = img.shape[:2]
    full = (0, 0, w, h)
    if not img.size:
        return full, None
    brightness = img if img.ndim == 2 else np.maximum(np.maximum(img[..., 0], img[..., 1]), img[..., 2])
    dark = brightness <= 16
    if dark.all():
        return full, None

    def edge(shares, pixels):
        half = shares[:len(shares) // 2]
        lit = half > 0.05
        transitions = np.flatnonzero(lit[:-2] & lit[1:-1] & lit[2:])
        if not len(transitions):
            return 0, False
        depth = int(transitions[0])
        if depth < 4 or half[:depth].mean() > 0.05:
            return 0, False
        contrast = half[depth:depth + 3].mean() - half[depth - 3:depth].mean()
        # 暗像素占比过阈值时也可能突然变化，原始亮度仍须有跳变。
        jump = pixels[depth:depth + 3].mean() - pixels[depth - 3:depth].mean()
        return (depth, contrast >= 0.20 and jump >= 6) if contrast >= 0.05 and jump >= 2 else (0, False)

    # 忽略角落的录屏标记，扫描线仍需有连续暗带和可见的亮度跃变。
    trim_x, trim_y = round(w * 0.04), round(h * 0.04)
    cols = 1 - dark[trim_y:h - trim_y, :].mean(axis=0)
    rows = 1 - dark[:, trim_x:w - trim_x].mean(axis=1)
    column_pixels = brightness[trim_y:h - trim_y, :].T
    row_pixels = brightness[:, trim_x:w - trim_x]
    left, right = edge(cols, column_pixels), edge(cols[::-1], column_pixels[::-1])
    top, bottom = edge(rows, row_pixels), edge(rows[::-1], row_pixels[::-1])

    def paired(first, second, corroborated=False):
        a, hard_a = first
        b, hard_b = second
        shallower = min(a, b)
        gap = abs(a - b)
        if hard_a and hard_b and (corroborated or gap <= max(3, round(shallower * 0.04))):
            return a, b
        if shallower and (hard_a or hard_b) and gap <= max(3, round(shallower * 0.08)):
            # 内容的暗部可能与一侧黑带连在一起，保留两侧深度差里的像素。
            return shallower, shallower
        return 0, 0

    x0, right_inset = paired(left, right)
    y0, bottom_inset = paired(top, bottom)
    # 四边都有独立证据时，即使其中一对明显不对称，也可以保留各自的边界。
    horizontal_hard = left[1] and right[1]
    vertical_hard = top[1] and bottom[1]
    if horizontal_hard and (y0 or vertical_hard):
        x0, right_inset = paired(left, right, corroborated=True)
    if vertical_hard and (x0 or horizontal_hard):
        y0, bottom_inset = paired(top, bottom, corroborated=True)
    # 游戏规则接受 BGR；广播灰度图可避免复制整张截图。
    color = np.broadcast_to(img[..., None], (h, w, 3)) if img.ndim == 2 else img
    bars = game_aspect.find_bars(color, aspect=aspect or w / h)
    if not (y0 or bottom_inset) and isinstance(bars, tuple):
        _, y0, _, height = bars_to_content_rect((w, h), bars)
        bottom_inset = h - y0 - height
    if any((x0, y0, right_inset, bottom_inset)):
        x1, y1 = w - right_inset, h - bottom_inset
        if 1 - dark[y0:y1, x0:x1].mean() >= 0.05:
            rect = x0, y0, x1 - x0, y1 - y0
            return rect, content_rect_to_bars((w, h), rect)
    return full, None


def window(box, resolution, padx, pady) -> Box:
    """扩张像素框并裁到图像范围内。"""
    x, y, w, h = box
    width, height = resolution
    left, top = max(0, round(x - padx)), max(0, round(y - pady))
    right, bottom = min(width, round(x + w + padx)), min(height, round(y + h + pady))
    return left, top, max(0, right - left), max(0, bottom - top)


def enclosing_box(boxes) -> Box:
    """返回多个文字框或字段框的外接矩形。"""
    left = min(x for x, _, _, _ in boxes)
    top = min(y for _, y, _, _ in boxes)
    return left, top, max(x + w for x, _, w, _ in boxes) - left, max(y + h for _, y, _, h in boxes) - top


def _gray(img):
    import cv2

    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def search_template_anchor(img, template_gray, predicted_box, search_margin=(0.22, 0.22),
                           scale_x_range=(0.72, 1.35), scale_y_range=(0.72, 1.35), coarse_steps=7,
                           refine_steps=5, min_score=0.45, ambiguity_margin=0.06, *,
                           anchor_id="center_card") -> AnchorMatch:
    """按预测框的宽高独立搜索尺度，比较最佳尺度下互不重叠的峰。"""
    import cv2
    import numpy as np

    from screens import FLAT, match, outline

    predicted_box = tuple(predicted_box)
    missed = AnchorMatch(anchor_id, False, predicted_box, predicted_box)
    if img is None or not img.size or template_gray is None or not template_gray.size:
        return missed
    height, width = img.shape[:2]
    _, _, pw, ph = predicted_box
    left, top, rw, rh = window(predicted_box, (width, height), width * search_margin[0], height * search_margin[1])
    if min(pw, ph, rw, rh) < 2:
        return missed
    gray = _gray(img[top:top + rh, left:left + rw])
    template = _gray(template_gray)
    if gray.var() < FLAT or template.var() < FLAT:
        return missed

    def response(region, w, h):
        if w < 2 or h < 2 or w > region.shape[1] or h > region.shape[0]:
            return None
        t = cv2.resize(template, (w, h), interpolation=cv2.INTER_LINEAR)
        edges = outline(t)
        return match(region, edges) if edges.var() >= FLAT else None

    x0, x1 = scale_x_range
    y0, y1 = scale_y_range
    grid = max(2, coarse_steps)
    x_scales = set(np.linspace(x0, x1, grid)) | {1.0}
    y_scales = set(np.linspace(y0, y1, grid)) | {1.0}
    sizes = {(round(pw * sx), round(ph * sy)) for ratio in _STRETCH_RATIOS
             for sx, sy in ([(s, s * ratio) for s in x_scales] + [(s / ratio, s) for s in y_scales])
             if x0 <= sx <= x1 and y0 <= sy <= y1}
    sizes.update((round(pw * sx), round(ph * sy)) for sx in (x0, x1) for sy in (y0, y1))

    # 粗搜降采样，精搜回到原像素，只在粗搜峰附近比较尺寸和位置。
    factor = min(1.0, max(0.5, 12 / min(pw, ph)))
    cw, ch = max(1, round(rw * factor)), max(1, round(rh * factor))
    fx, fy = cw / rw, ch / rh
    coarse = outline(cv2.resize(gray, (cw, ch), interpolation=cv2.INTER_AREA))
    seeds = []
    coarse_sizes = {(round(w * fx), round(h * fy)) for w, h in sizes}
    for w, h in sorted(coarse_sizes):
        scores = response(coarse, w, h)
        if scores is not None:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            seeds.append((score, x / fx, y / fy, w / fx, h / fy))
    if not seeds:
        return missed

    region = outline(gray)
    step_w, step_h = pw * (x1 - x0) / (grid - 1), ph * (y1 - y0) / (grid - 1)
    min_w, max_w, min_h, max_h = round(pw * x0), round(pw * x1), round(ph * y0), round(ph * y1)
    best = (-1.0, 0, 0, 0, 0)
    # 保留几种粗搜尺度，降低降采样时相邻尺度互换名次的影响。
    for _, x, y, w, h in sorted(seeds, reverse=True)[:3]:
        padx, pady = max(4, step_w), max(4, step_h)
        ax, ay = max(0, floor(x - padx)), max(0, floor(y - pady))
        local = region[ay:round(y + h + 2 * pady), ax:round(x + w + 2 * padx)]

        def refine(ww, hh):
            peak = (-1.0, 0, 0, 0, 0)
            for tw in ww:
                for th in hh:
                    scores = response(local, tw, th)
                    if scores is not None:
                        _, score, _, (tx, ty) = cv2.minMaxLoc(scores)
                        peak = max(peak, (score, ax + tx, ay + ty, tw, th))
            return peak

        widths = {min(max_w, max(min_w, round(n))) for n in np.linspace(w - padx, w + padx, max(3, refine_steps))}
        heights = {min(max_h, max(min_h, round(n))) for n in np.linspace(h - pady, h + pady, max(3, refine_steps))}
        peak = refine(widths, heights)
        if peak[0] > -1:
            _, _, _, tw, th = peak
            best = max(best, peak, refine(range(max(min_w, tw - 2), min(max_w, tw + 2) + 1),
                                         range(max(min_h, th - 2), min(max_h, th + 2) + 1)))

    score, _, _, w, h = best
    if score < min_score:
        return replace(missed, score=max(0.0, score))
    scores = response(region, w, h)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    # 屏蔽所有仍与主峰框重叠的位置。次峰也要过纯色检查。
    scores[max(0, y - h + 1):y + h, max(0, x - w + 1):x + w] = -1
    _, second, _, (xx, yy) = cv2.minMaxLoc(scores)
    while second > -1 and second >= score - ambiguity_margin and region[yy:yy + h, xx:xx + w].var() < FLAT:
        scores[yy, xx] = -1
        _, second, _, (xx, yy) = cv2.minMaxLoc(scores)
    return fitted_anchor(anchor_id, predicted_box, x + left, y + top, w / pw, h / ph, score=score,
                         second_score=second if second > -1 else None, ambiguous=score - second < ambiguity_margin)


@dataclass(frozen=True)
class TextLine:
    """一行 OCR 文字及还原到截图上的外接框。"""

    text: str
    score: float
    box: tuple[float, float, float, float]


def read_text_lines(engine, img, region):
    """保留 RapidOCR 的文字框并撤销裁剪与缩放。"""
    import numpy as np

    from .validator import crop_pixel_roi

    x, y, w, h = region
    if min(w, h) <= 0:
        return []
    piece = crop_pixel_roi(img, region, upscale=2)
    result = engine(piece)
    if result.boxes is None:
        return []
    lines = []
    for polygon, text, score in zip(result.boxes, result.txts or (), result.scores or ()):
        points = np.asarray(polygon)
        if points.shape != (4, 2) or not np.isfinite(points).all() or not np.isfinite(score):
            continue
        left, top = map(float, points.min(axis=0))
        right, bottom = map(float, points.max(axis=0))
        if right > left and bottom > top:
            lines.append(TextLine(text, float(score), (x + left * w / piece.shape[1], y + top * h / piece.shape[0],
                                                       (right - left) * w / piece.shape[1],
                                                       (bottom - top) * h / piece.shape[0])))
    return lines


def keyword_targets(lines, keywords):
    """寻找同一行内满足所有关键字的最小文字框，竖线分隔同义词。"""
    from screens import compact

    targets = []
    for first in lines:
        x, y, _, h = first.box
        same_row = sorted((line for line in lines if line.box[0] >= x
                           and abs(line.box[1] + line.box[3] / 2 - y - h / 2) <= h * 0.7),
                          key=lambda line: line.box[0])
        parts = []
        for line in same_row:
            if parts and line.box[0] - sum(parts[-1].box[::2]) > 2 * max(h, line.box[3]):
                break
            parts.append(line)
            text = " ".join(part.text for part in parts)
            if all(any(compact(word) in compact(text) for word in key.split("|")) for key in keywords):
                targets.append(TextLine(text, min(part.score for part in parts), enclosing_box([p.box for p in parts])))
                break
    # 前面多带了一行无关文字时，以更短的关键字组合为准。
    return [line for line in targets if not any(other.box != line.box and enclosing_box([line.box, other.box])
                                                == line.box for other in targets)]


def _text_ambiguity(targets, keywords, min_score):
    from screens import compact

    trusted = [line for line in targets if line.score >= min_score]
    return len(trusted) > 1 or any(
        all(any(compact(line.text).count(compact(word)) >= 2 for word in key.split("|")) for key in keywords)
        for line in trusted
    )


def verify_anchor_with_ocr(img, engine, match, keywords, padding=0.15, min_score=0.80) -> AnchorMatch:
    """在模板峰附近要求实际识别出该语言的关键字。"""
    if not match.found:
        return match
    _, _, w, h = match.box
    region = window(match.box, img.shape[1::-1], w * padding, h * padding)
    targets = keyword_targets(read_text_lines(engine, img, region), keywords)
    if not targets:
        return match
    best = max(targets, key=lambda line: line.score)
    return replace(match, ocr_verified=best.score >= min_score, ocr_score=best.score, ocr_text=best.text,
                   ambiguous=match.ambiguous or _text_ambiguity(targets, keywords, min_score),
                   method="template+ocr")


def locate_text_anchor(img, engine, predicted_box, keywords, *, search_region=None, reference_box=None,
                       min_score=0.80, anchor_id="center_card") -> AnchorMatch:
    """用 OCR 行拟合参考字框，或按文字中心移动并扩框。"""
    predicted_box = tuple(predicted_box)
    if search_region is None:
        search_region = window(predicted_box, img.shape[1::-1], predicted_box[2], 2 * predicted_box[3])
    targets = keyword_targets(read_text_lines(engine, img, search_region), keywords)
    if not targets:
        return AnchorMatch(anchor_id, False, predicted_box, predicted_box)
    best = max(targets, key=lambda line: line.score)
    x, y, w, h = best.box
    px, py, pw, ph = predicted_box
    evidence = dict(ocr_score=best.score, ocr_text=best.text, ocr_verified=best.score >= min_score,
                    ambiguous=_text_ambiguity(targets, keywords, min_score), method="ocr_fallback")
    if reference_box is None:
        width = max(pw, ceil(w + max(24, h * 0.8)))
        height = max(ph, ceil(h + max(12, h * 0.4)))
        box = window((x + (w - width) / 2, y + (h - height) / 2, width, height), img.shape[1::-1], 0, 0)
        left, top, width, height = box
        return fitted_anchor(anchor_id, predicted_box, left, top, width / pw, height / ph,
                             score=best.score, **evidence)

    rx, ry, rw, rh = reference_box
    sx, sy = w / rw, h / rh
    score = best.score if 0.72 <= sx <= 1.35 and 0.72 <= sy <= 1.35 else min_score
    sx, sy = (min(1.35, max(0.72, scale)) for scale in (sx, sy))
    left = x + w / 2 - (rx + rw / 2 - px) * sx
    top = y + h / 2 - (ry + rh / 2 - py) * sy
    return fitted_anchor(anchor_id, predicted_box, left, top, sx, sy, score=score, **evidence)
