"""给录像识别混合模式的个人计数、中央事件提示和结算画面。"""

import re
import tempfile
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import game_lang
import layout
import recorder
from hud import best_match, load_hud_template
from ocr import LazyEngine, SMALL_CROP_PARAMS, crop, load_image
from screens import gray_crop, outline
from storage import name_key


@dataclass(frozen=True)
class EventNotice:
    # 提示确实可见，但闪光盖住名字时没有可用的笔画。
    target: np.ndarray | None


class MixtapeHud:
    def __init__(self, cfg, clock=time.monotonic, log=print):
        self.cfg = cfg
        self.clock = clock
        self.log = log
        self.opening_image = self.opening_result = None
        self.opening_task = None
        self.opening_next_read = 0.0
        self.opening_engine = LazyEngine(SMALL_CROP_PARAMS, clock=clock)
        self.opening_lock = threading.Lock()
        self.opening_idle_timer = None
        self.base = cfg["base_resolution"]
        self.skull = load_hud_template("kp_icon")
        self.damage = load_hud_template("damage_icon")
        names = ("timer", "assist", "killcam", "control_kill", "control_assist", "game_over", "board", "opening_banner")
        self.templates = {name: load_hud_template(f"mixtape_{name}") for name in names}
        self.objectives = [
            [(roi, [load_hud_template(f"mixtape_{name}"), load_hud_template(f"mixtape_{name}_alt")])
             for name, roi in cfg[layout].items()]
            for layout in ("compact_objectives", "objectives")
        ]

    def clear_opening(self):
        self.opening_image = self.opening_result = None

    def opening(self, frame, lang):
        """先比横幅图标，最多交一张标题小图给后台，截图线程只取已完成的结果。"""
        if lang != game_lang.DEFAULT or self.match("opening_banner", frame, lang) is None:
            self.clear_opening()
            return None
        title_image = gray_crop(frame, self.cfg["opening_title"], self.base, self.cfg["opening_banner"]["anchor"])
        if self.opening_image is not None:
            level = self.cfg["opening_title_level"]
            different = np.mean((title_image >= level) != (self.opening_image >= level))
            if different >= self.cfg["opening_title_change"]:
                self.clear_opening()
        if self.opening_task is not None:
            image, task = self.opening_task
            if not task.done():
                return None
            self.opening_task = None
            try:
                result = task.result()
            except Exception as e:
                self.log(f"录像：开局标题识别失败（{e}）")
            else:
                if image is self.opening_image:
                    self.opening_result = result
        if self.opening_result is not None:
            return self.opening_result
        if self.opening_image is not None:
            return None
        tick = self.clock()
        if tick < self.opening_next_read:
            return None
        self.opening_next_read = tick + self.cfg["opening_retry_seconds"]
        self.opening_image = title_image
        task = Future()
        self.opening_task = (title_image, task)
        threading.Thread(target=self._read_opening, args=(title_image, task), name="录像认开局标题", daemon=True).start()
        return None

    def _read_opening(self, image, task):
        try:
            with self.opening_lock:  # 识别和释放都在后台，截图线程不用等锁或回收内存。
                if self.opening_idle_timer is not None:
                    self.opening_idle_timer.cancel()
                try:
                    result = self.opening_engine(cv2.cvtColor(image, cv2.COLOR_GRAY2BGR))
                finally:
                    timer = threading.Timer(self.opening_engine.idle_seconds, self._release_opening_engine)
                    timer.daemon = True
                    self.opening_idle_timer = timer
                    timer.start()
            modes = self.cfg["opening_modes"]
            for text, score in zip(result.txts or (), result.scores or ()):
                title = "".join(text.split())
                if score >= self.cfg["opening_title_score"] and title in modes:
                    task.set_result((title, modes[title]))
                    return
            task.set_result(None)
        except Exception as e:
            task.set_exception(RuntimeError(str(e)))  # 不把后台引擎的堆栈留在任务里

    def _release_opening_engine(self):
        with self.opening_lock:
            self.opening_engine.release_if_idle()

    def counter(self, frame):
        return self.counter_cell(gray_crop(frame, self.cfg["counter"], self.base, self.cfg["counter_anchor"]))

    def counter_cell(self, gray):
        """只能在较靠上那一行同时看到骷髅和伤害图标时，才裁出个人击杀数字。"""
        score, x, y = best_match(gray[:, :self.cfg["skull_search_width"]], self.skull)
        if score < self.cfg["counter_similarity"]:
            return None
        left = x + self.skull.shape[1] + self.cfg["counter_left_gap"]
        search = left + self.cfg["counter_damage_search_offset"]
        value, damage_x, damage_y = best_match(gray[:, search:], self.damage)
        right = search + damage_x - self.cfg["counter_gap"]
        min_width, max_width = self.cfg["counter_digit_width"]
        if (value < self.cfg["counter_similarity"] or abs(y - damage_y) > self.cfg["counter_icon_y_tolerance"]
                or not min_width <= right - left <= max_width):
            return None
        pad = self.cfg["counter_vertical_pad"]
        return gray[max(0, y - pad):y + self.skull.shape[0] + pad, left:right].copy()

    def control(self, frame):
        """同一个布局的不同位置认出两面据点旗，才确认是控制模式。"""
        score = self.cfg["objective_similarity"]
        for layout in self.objectives:
            hits = 0
            for roi, templates in layout:
                region = gray_crop(frame, roi, self.base, "top")
                if any(best_match(region, template)[0] >= score for template in templates):
                    hits += 1
                    if hits == 2:
                        return True
        return False

    def match(self, name, frame, lang):
        if lang != game_lang.DEFAULT:
            return None
        rule = self.cfg[name]
        region = gray_crop(frame, rule["roi"], self.base, rule.get("anchor", "center"))
        score, x, _ = best_match(region, self.templates[name])
        return x if score >= rule["similarity"] else None

    def event_notice(self, frame, prompt):
        """对齐事件提示的前缀，只保留右侧名字的笔画，不在对局中读文字。"""
        rule = self.cfg[prompt]
        color = crop(frame, rule["roi"], {"base_resolution": self.base, "upscale": 1}, rule.get("anchor", "center"))
        area = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
        template = self.templates[prompt]
        score, x, y = best_match(area, template)
        if score < rule["similarity"]:
            return None
        height, width = template.shape
        left = x + width
        name_width = self.cfg["assist"]["name_width"]
        strokes = np.zeros((height, name_width), np.float32)
        if prompt in ("control_kill", "control_assist"):
            rule = self.cfg["control_target"]
            name = color[y:y + height, left:left + name_width]
            blue, green, red = name.transpose(2, 0, 1)
            low, high, delta = rule["red"]
            mask = (red >= low) & (red <= high) & (red.astype(np.int16) - np.maximum(blue, green) >= delta)
            if mask.sum() < rule["min_pixels"] or mask.mean() > rule["max_fraction"]:
                return EventNotice(None)
            strokes[:, :mask.shape[1]] = mask
        else:
            name = area[y:y + height, left:left + name_width]
            if name.size:
                strokes[:, :name.shape[1]] = np.maximum(outline(name), 0)
        return EventNotice(strokes)

    def same_notice(self, first, second, *, control=False):
        a, b = first.target, second.target
        if a is None or b is None or np.array_equal(a, b):
            return True
        if control:
            rule = self.cfg["control_target"]
            x, y = rule["align_pixels"]
            a = cv2.copyMakeBorder(a, y, y, x, x, cv2.BORDER_CONSTANT)
            return cv2.matchTemplate(a, b, cv2.TM_CCORR_NORMED).max() >= rule["similarity"]
        return cv2.matchTemplate(a, b, cv2.TM_CCORR_NORMED)[0, 0] >= self.cfg["assist"]["name_similarity"]

    def replay_assist_cells(self, frame):
        """留助攻提示后的对手和击杀回放卡上的击杀者，赛后才读名字。"""
        rule = self.cfg["assist"]
        area = crop(frame, rule["roi"], {"base_resolution": self.base, "upscale": 1}, "center")
        icon = self.templates["assist"]
        score, x, y = best_match(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), icon)
        if score < rule["similarity"]:
            return None
        height, _ = icon.shape
        left, top, bottom = self.cfg["replay_assist"]["target_padding"]
        opponent = area[max(0, y - top):y + height + bottom, max(0, x - left):].copy()
        killer = crop(frame, self.cfg["replay_assist"]["killer_roi"],
                      {"base_resolution": self.base, "upscale": 1}, ("top", "right"))
        return (opponent, killer) if opponent.size else None

    def add_replay_assists(self, events, candidates, start, engine=None):
        """回放中消灭击杀者的助攻提示来自本机玩家，不能是击杀者自己的助攻。"""
        rule = self.cfg["replay_assist"]
        engine = engine or LazyEngine(SMALL_CROP_PARAMS)

        def read(piece, scale):
            gray = cv2.cvtColor(piece, cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            result = engine(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
            return [name_key(text).casefold() for text, score in zip(result.txts or (), result.scores or ())
                    if score >= rule["ocr_score"]]

        count = 0
        for candidate in candidates:
            if candidate["t"] < start:
                continue
            for opponent, killer in candidate["samples"]:
                notice = "".join(read(opponent, rule["ocr_scale"]))
                prefix, _, target = notice.partition(rule["notice_text"])
                if (prefix.startswith(rule["notice_prefix"]) and target
                        and any(read(killer, scale) == [target] for scale in rule["killer_scales"])):
                    events.append({"kind": "assist", "t": candidate["t"]})
                    count += 1
                    break
        return count

    def summary_numbers(self, frame):
        """只比较结算个人卡的击杀和伤害数字，避开有动画的旗帜背景。"""
        masks = [gray_crop(frame, roi, self.base, "center") >= self.cfg["summary_level"]
                 for roi in self.cfg["summary_numbers"]]
        if all(mask.mean() >= self.cfg["summary_min_ink"] for mask in masks):
            return np.concatenate([mask.ravel() for mask in masks])
        return None

    def changed_cell(self, cell, previous):
        if previous is None or cell.shape != previous.shape:
            return True
        level = self.cfg["counter_mask_level"]
        return float(np.mean((cell > level) != (previous > level))) >= self.cfg["counter_change"]

    def sample_counter(self, cell, previous, remaining, followups):
        """数字变化后多存几帧，赛后才能用相隔一段时间的读数核对。"""
        if self.changed_cell(cell, previous):
            return True, followups
        return remaining > 0, max(0, remaining - 1)

    def read_counter(self, hud, cell):
        """赛后用同一个识别引擎读两位以内的个人击杀数。"""
        if cell is None or not cell.size:
            return None
        cell = cv2.resize(cell, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        cell = cv2.copyMakeBorder(cell, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
        value, _ = hud._number(cv2.cvtColor(cell, cv2.COLOR_GRAY2BGR), r"^(\d{1,2})/?$",
                               (0, 99), hud.cfg["top_right"])
        return value

    def tail_cells(self, ffmpeg, video, meta, match_end, geometry):
        """从成片的终局前后取一小段原速帧，补上截图间隔内一闪而过的计数。"""
        if match_end is None or geometry is None:
            return []
        if not ffmpeg:
            raise OSError("找不到 FFmpeg")
        first = meta.get("first_frame") or 0
        seconds = self.cfg["tail_scan_seconds"]
        start = max(0, match_end - first - seconds)
        duration = min(seconds * 2, (meta.get("duration") or start + seconds * 2) - start)
        if duration <= 0:
            return []
        shape, aspect, bars = geometry
        _, _, width, height = self.cfg["counter"]
        mapping = layout.Mapping(shape, self.base, self.cfg["counter_anchor"], aspect=aspect, bars=bars)
        left, top, _, _ = mapping.box(self.cfg["counter"])
        sh, sw = shape
        # 先按实况截图的锚点、黑边定位，再按 OBS 的等比居中画布换算成片坐标。
        fit = f"min(iw/{sw},ih/{sh})"
        # 保留换算后的原始尺寸，让 FFmpeg 按视频的色度采样对齐，避免数字边缘错一像素。
        crop = (f"crop=w='{width * mapping.sx}*{fit}':h='{height * mapping.sy}*{fit}':"
                f"x='(iw-{sw}*{fit})/2+{left}*{fit}':y='(ih-{sh}*{fit})/2+{top}*{fit}',"
                f"scale={width}:{height},showinfo")
        with tempfile.TemporaryDirectory(prefix="evo-mix-tail-") as folder:
            # 沿用滤镜的时间基准，避免间隔不均的相邻帧被舍入到同一时刻，导致 MJPEG 导出中止。
            args = ["-y", "-loglevel", "info", "-ss", str(start), "-i", str(video.resolve()), "-t", str(duration),
                    "-an", "-vf", crop, "-c:v", "mjpeg", "-enc_time_base", "1:1000"]
            output = ["-f", "image2", "frame-%04d.jpg"]
            code, log = recorder.run_ffmpeg(ffmpeg, [*args, "-fps_mode", "passthrough", *output], timeout=18, cwd=folder)
            if code != 0 and "Unrecognized option 'fps_mode'" in log:  # 仍兼容玩家自己指定的旧版 FFmpeg
                code, log = recorder.run_ffmpeg(ffmpeg, [*args, "-vsync", "0", *output], timeout=18, cwd=folder)
            if code != 0:
                details = (log or "").strip().splitlines()
                raise OSError(details[-1] if details else f"FFmpeg 退出码 {code}")
            timestamps = re.findall(r"\bn:\s*\d+.*?\bpts_time:([\d.]+)", log)
            frames = sorted(Path(folder).glob("frame-*.jpg"))
            if not frames or len(timestamps) < len(frames):
                raise ValueError("片尾没有可用的录像帧或时间戳")
            samples = []
            previous = None
            confirm = 0
            latest = None
            followups = self.cfg["tail_counter_followups"]  # 原速录像相邻帧比实时截图靠得更近。
            for filename, timestamp in zip(frames, timestamps):
                gray = cv2.cvtColor(load_image(filename), cv2.COLOR_BGR2GRAY)
                cell = self.counter_cell(gray)
                if cell is None:
                    continue
                latest = start + float(timestamp) + first, cell
                keep, confirm = self.sample_counter(cell, previous, confirm, followups)
                if keep:
                    samples.append(latest)
                    previous = cell
            if latest is not None and (not samples or samples[-1] is not latest):
                samples.append(latest)  # 计数即使没变化，也要确认最后一块离终局多近。
            return samples


def stable_counts(values, confirm_seconds):
    """至少两个有时间间隔的读数支持同一个数，才保留最早时刻。"""
    current, first, confirmed = None, None, False
    for tick, number in values:
        if number is None:
            continue
        if number != current:
            current, first, confirmed = number, tick, False
        elif not confirmed and tick - first >= confirm_seconds:
            confirmed = True
            yield first, number
