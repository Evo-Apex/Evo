"""用实况击杀播报校准控制模式的标记时间，并补记死亡前后漏掉的击杀。"""

from collections import deque
from difflib import SequenceMatcher

import cv2
import numpy as np

from hud import best_match
from ocr import LazyEngine, SMALL_CROP_PARAMS, crop, load_config
from screens import gray_crop
from storage import name_key


def _key(text):
    return name_key(text).casefold()


def _read(engine, gray, cfg):
    scale = cfg["ocr_scale"]
    piece = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return engine(cv2.cvtColor(piece, cv2.COLOR_GRAY2BGR))


def _victim(engine, notice, cfg):
    result = _read(engine, notice, cfg)
    text, confidence = "", 1
    for value, score in zip(reversed(result.txts or ()), reversed(result.scores or ())):
        if score < cfg["notice_score"]:
            break
        text = _key(value) + text
        confidence = min(confidence, score)
        _, marker, target = text.partition(cfg["notice_text"])
        if marker and len(target) >= cfg["name_min_length"]:
            return target, confidence
    return "", 0


def _target_match(tail, target, cfg):
    # 文字识别有时会把中间的枪形图标读成一两个字符；自己名字仍要求完全相符。
    for skip in range(min(cfg["victim_prefix_noise"] + 1, len(tail))):
        part = tail[skip:]
        if part == target or (len(target) >= cfg["victim_fuzzy_min_length"]
                              and abs(len(target) - len(part)) <= cfg["victim_fuzzy_max_length_delta"]
                              and SequenceMatcher(None, part, target).ratio() >= cfg["victim_similarity"]):
            return True
    return False


def _lines(engine, image, cfg):
    result = _read(engine, image, cfg)
    words = []
    for box, text, score in zip(result.boxes if result.boxes is not None else (), result.txts or (), result.scores or ()):
        if score < cfg["row_score"]:
            continue
        x, y = np.asarray(box).T / cfg["ocr_scale"]
        words.append((float(y.mean()), int(x.min()), int(x.max()), int(y.min()), int(y.max()), _key(text)))
    lines = []
    for word in sorted(words):
        if lines and word[0] - lines[-1][0][0] <= cfg["row_spacing"]:
            lines[-1].append(word)
        else:
            lines.append([word])
    for line in lines:
        texts = [w[-1] for w in sorted(line, key=lambda w: w[1])]
        x0, x1 = min(w[1] for w in line), max(w[2] for w in line)
        if x1 < cfg["row_right"] * image.shape[1] or x1 - x0 < cfg["row_width"]:
            continue
        inset = cfg["row_vertical_inset"]
        y0, y1 = min(w[3] for w in line) + inset, max(w[4] for w in line) - inset
        if y1 > y0:
            yield texts, x0, x1, y0, y1


def _row(engine, image, own, victim, cfg):
    color = image if image.ndim == 3 else None
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if color is not None else image
    for texts, x0, x1, y0, y1 in _lines(engine, gray, cfg):
        band = gray[y0:y1, x0:x1]
        label = "".join(texts)
        if not label.startswith(own) or not _target_match(label[len(own):], victim, cfg):
            continue
        prefix = ""
        for text in texts:
            prefix += text
            if prefix == own:
                return x0, band
            if not own.startswith(prefix):
                break
        # 两个名字被 OCR 合到一框时，从击杀图标左侧独立读完整名字。
        if color is not None and _verify_attacker(engine, color[y0:y1, x0:x1], band, own, cfg):
            return x0, band
    return None


def _decode(blob, flags=cv2.IMREAD_GRAYSCALE):
    return cv2.imdecode(np.frombuffer(blob, np.uint8), flags)


def _column_groups(mask, cfg):
    columns = np.flatnonzero(np.count_nonzero(mask, axis=0) >= cfg["column_min_pixels"])
    stops = np.flatnonzero(np.diff(columns) > cfg["column_max_gap"]) + 1
    return [cols for cols in np.split(columns, stops) if cols.size]


def _weapon_x(band, cfg):
    """击杀播报从左到右为本人名字、白色击杀图标、橙色对手名字。"""
    blue, green, red = band.astype(np.int16).transpose(2, 0, 1)
    red_floor, red_gap, green_gap = cfg["victim_color"]
    target = _column_groups((red >= red_floor) & (red - green >= red_gap) & (green - blue >= green_gap), cfg)
    if (not target or target[-1][-1] < band.shape[1] - cfg["victim_edge_gap"]
            or target[-1].size < cfg["victim_min_columns"]):
        return None
    victim_x = target[-1][0]
    start = max(0, victim_x - cfg["weapon_search_width"])
    zone = band[:, start:victim_x]
    level, spread = cfg["weapon_color"]
    white = (zone.min(axis=2) >= level) & (np.ptp(zone, axis=2) < spread)
    min_width, max_width = cfg["weapon_width"]
    min_gap, max_gap = cfg["weapon_victim_gap"]
    return next((start + cols[0] for cols in _column_groups(white, cfg)
                 if min_width <= cols[-1] - cols[0] <= max_width
                 and min_gap <= zone.shape[1] - cols[-1] <= max_gap
                 and start + cols[0] >= cfg["weapon_min_x"]
                 and np.count_nonzero(white[:, cols]) >= cfg["weapon_min_pixels"]), None)


def _verify_attacker(engine, color, gray, own, cfg):
    weapon = _weapon_x(color, cfg)
    if weapon is None:
        return False
    left = _read(engine, gray[:, :weapon - cfg["weapon_name_gap"]], cfg)
    return any(_key(text) == own and score >= cfg["weapon_own_score"]
               for text, score in zip(left.txts or (), left.scores or ()))


def _find_kills(engine, color, own, cfg):
    gray = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
    for texts, x0, x1, y0, y1 in _lines(engine, gray, cfg):
        label = "".join(texts)
        if not label.startswith(own):
            continue
        victim = label[len(own):]
        if len(victim) < cfg["name_min_length"] or any(phrase in victim for phrase in cfg["ignored_phrases"]):
            continue
        band = gray[y0:y1, x0:x1]
        if _verify_attacker(engine, color[y0:y1, x0:x1], band, own, cfg):
            yield victim, x0, band


class ControlKillFeed:
    """本人视角只缓存最近一小段播报；终局后结合击杀者和被击杀者核对。"""

    def __init__(self, cfg, base, notice_roi):
        self.cfg, self.base, self.notice_roi = cfg, base, notice_roi
        self.hud_name = load_config("player_name.json")["places"]["hud"]
        self.frames = deque()
        self.names, self.notices = [], []
        self.losses = deque(maxlen=cfg["max_notices"])
        self.last_name = self.last_own = float("-inf")
        self.last_loss = None

    def watch(self, frame, t, own_view):
        if own_view:
            self.last_own = t
        elif t - self.last_own > self.cfg["loss_grace_seconds"]:
            self.keep_transition()
            return
        # 连续交战后死亡时，击杀播报可能比本人头像晚一帧出现。
        if (own_view and len(self.names) < self.cfg["name_max_samples"]
                and t - self.last_name >= self.cfg["name_interval"]):
            piece = gray_crop(frame, self.hud_name["roi"], self.base, self.hud_name["anchor"])
            if piece.max() >= self.cfg["name_level"]:
                self.names.append(piece)
                self.last_name = t
        region = crop(frame, self.cfg["roi"], {"base_resolution": self.base, "upscale": 1}, self.cfg["anchor"])
        ok, jpeg = cv2.imencode(".jpg", region, [cv2.IMWRITE_JPEG_QUALITY, self.cfg["jpeg_quality"]])
        while self.frames and t - self.frames[0][0] > self.cfg["lookback_seconds"]:
            self.frames.popleft()
        if ok:
            self.frames.append((t, jpeg.tobytes()))

    def keep_transition(self):
        """保留退出本人界面前的播报，包括直接进结算、没经过死亡回放的末杀。"""
        if self.frames and self.last_loss != self.last_own:
            self.losses.append(tuple(self.frames))
            self.last_loss = self.last_own

    def notice(self, frame, event=None):
        if not self.frames:
            return
        if event is not None:
            if "t" not in event or len(self.notices) >= self.cfg["max_notices"]:
                return
            self.notices.append((event, [], tuple(self.frames)))
        if self.notices:
            marked, crops, _ = self.notices[-1]
            if (len(crops) < self.cfg["notice_max_samples"]
                    and self.frames[-1][0] - marked["t"] <= self.cfg["notice_window"]):
                crops.append(gray_crop(frame, self.notice_roi, self.base, "center"))

    def _own(self, engine):
        for piece in self.names:
            result = _read(engine, piece, self.cfg)
            if (result.txts and result.scores[0] >= self.cfg["own_score"]
                    and len(_key(result.txts[0])) >= self.cfg["name_min_length"]):
                return _key(result.txts[0])
        return ""

    def _matching_row(self, blob, x, template):
        image = _decode(blob)
        if image is None:
            return None
        margin = self.cfg["row_x_margin"]
        region = image[:, max(0, x - margin):x + template.shape[1] + margin]
        score, _, y = best_match(region, template)
        return y if score >= self.cfg["similarity"] else None

    def _onset(self, frames, index, x, template, floor):
        earliest, blob = frames[index]
        row = self._matching_row(blob, x, template)
        for t, previous in reversed(frames[:index]):
            if t < floor or earliest - t > self.cfg["match_gap"]:
                break
            matched = self._matching_row(previous, x, template)
            if matched is not None:
                earliest, row = t, matched
        return earliest, row

    def _same_broadcast(self, broadcasts, tick, row):
        if row is None:
            return False
        return any(previous == tick and abs(old_row - row) <= self.cfg["same_row_tolerance"]
                   for previous, old_row in broadcasts if old_row is not None)

    def _earliest(self, engine, frames, own, victim, start, expiry, broadcasts):
        last_read = float("-inf")
        repeated = False
        for index, (tick, blob) in enumerate(frames):
            last_before_gap = index == len(frames) - 1 or frames[index + 1][0] - tick > self.cfg["ocr_frame_gap"]
            if tick < start or (tick - last_read < self.cfg["ocr_interval"] and not last_before_gap):
                continue
            last_read = tick
            image = _decode(blob, cv2.IMREAD_COLOR)
            if image is None or (row := _row(engine, image, own, victim, self.cfg)) is None:
                continue
            x, template = row
            onset = self._onset(frames, index, x, template, start)
            if self._same_broadcast(broadcasts, *onset):
                repeated = True
            elif onset[0] >= expiry or onset[0] > frames[0][0]:
                # 截图窗口开始时已有播报，无法确认它是同一对手的又一次击杀。
                return onset, False
        return None, repeated

    def _confirmed_onset(self, frames, index, x, template, start):
        tick, _ = frames[index]
        at, row = self._onset(frames, index, x, template, start)
        followups = frames[index + 1:index + 1 + self.cfg["recovery_confirm_frames"]]
        if at < tick or any(t - tick <= self.cfg["recovery_confirm_seconds"]
                            and self._matching_row(blob, x, template) is not None for t, blob in followups):
            return at, row
        return None

    def _unique_prior(self, engine, frames, own, start, broadcasts):
        """提示里的名字读不出时，只用上一条提示之后唯一能核实的本人播报校时。"""
        found = None
        last_read = float("-inf")
        for i, (tick, blob) in enumerate(frames):
            if tick < start or tick - last_read < self.cfg["ocr_frame_gap"]:
                continue
            last_read = tick
            image = _decode(blob, cv2.IMREAD_COLOR)
            if image is None:
                continue
            for victim, x, template in _find_kills(engine, image, own, self.cfg):
                onset = self._confirmed_onset(frames, i, x, template, start)
                if onset is None or self._same_broadcast(broadcasts, *onset):
                    continue
                if found is None:
                    found = victim, onset
                elif not self._same_broadcast([found[1]], *onset):
                    return None
        return found

    def _recover(self, events, engine, own, start, identified=None, broadcasts=None):
        """只复查本人界面消失前后；至少两帧能对上同一条击杀播报才补记。"""
        added = 0
        seen = {}
        identified = identified or {}
        broadcasts = [] if broadcasts is None else broadcasts
        recorded = [(event["t"], identified.get(id(event))) for event in events if event["kind"] == "kill"]
        for frames in self.losses:
            last_read = float("-inf")
            for i, (tick, blob) in enumerate(frames):
                if tick < start or (tick - last_read < self.cfg["ocr_interval"]
                                    and i < len(frames) - self.cfg["recovery_final_frames"]):
                    continue
                last_read = tick
                image = _decode(blob, cv2.IMREAD_COLOR)
                if image is None:
                    continue
                for victim, x, template in _find_kills(engine, image, own, self.cfg):
                    onset = self._confirmed_onset(frames, i, x, template, start)
                    if onset is None:
                        continue
                    at, row = onset
                    if abs(at - seen.get(victim, float("-inf"))) <= self.cfg["row_lifetime"]:
                        continue
                    seen[victim] = at
                    if self._same_broadcast(broadcasts, at, row):
                        continue
                    if any(abs(t - at) <= self.cfg["dedup_seconds"]
                           and (name is None or _target_match(victim, name, self.cfg))
                           for t, name in recorded):
                        continue
                    events.append({"t": round(at, 3), "kind": "kill"})
                    broadcasts.append((at, row))
                    added += 1
        return added

    def align(self, events, start=0, engine=None):
        """校准已确认的击杀，并补记死亡过渡中核实的击杀。"""
        if not (self.notices or self.losses) or not self.names:
            return 0, 0
        engine = engine or LazyEngine(SMALL_CROP_PARAMS)
        own = self._own(engine)
        if not own:
            return 0, 0
        used_victims = {}
        identified = {}
        broadcasts = []
        duplicates = set()
        changed, last_notice_at = 0, start
        for event, notices, frames in self.notices:
            previous_notice_at, last_notice_at = last_notice_at, event["t"]
            victim, _ = max((_victim(engine, crop, self.cfg) for crop in notices), key=lambda item: item[1],
                            default=("", 0))
            if victim:
                identified[id(event)] = victim
                expiry = used_victims.get(victim, start)
                onset, repeated = self._earliest(engine, frames, own, victim, start, expiry, broadcasts)
                if onset is None:
                    if repeated:
                        duplicates.add(id(event))
                    continue
            else:
                prior = self._unique_prior(engine, frames, own, previous_notice_at, broadcasts)
                if prior is None:
                    continue
                victim, onset = prior
                identified[id(event)] = victim
            earliest, row = onset
            broadcasts.append((earliest, row))
            used_victims[victim] = earliest + self.cfg["row_lifetime"]
            if event["t"] - earliest >= self.cfg["min_shift_seconds"]:
                event["t"] = round(earliest, 3)
                changed += 1
        if duplicates:
            events[:] = [event for event in events if id(event) not in duplicates]
        return changed, self._recover(events, engine, own, start, identified, broadcasts)
