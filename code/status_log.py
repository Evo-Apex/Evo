"""只读采集结果。局内定时采样，局外按稳定时间退避，开箱按窗口汇总页面进入次数。"""

from collections import Counter
from datetime import datetime
import json
import logging
import math
import sqlite3
import time

from paths import CONFIG_DIR


_LEVELS = {"INFO": logging.INFO, "WARN": logging.WARNING, "ERROR": logging.ERROR}
_MIN_SECONDS = 0.5
_NEXT_ID = """
    SELECT MAX(COALESCE((SELECT MAX(match_id) FROM matches), 0),
               COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'matches'), 0)) + 1
"""


def load_config():
    return json.loads((CONFIG_DIR / "status_log.json").read_text(encoding="utf-8"))


def _outside_scene(screen, packs, seasons):
    if screen is not None:
        return screen
    if seasons.on:
        return "season" if seasons.showing else "season_waiting"
    # 锁存奖励只为防重复记账 离页后可能还在 这里只看当前帧
    counter = packs.counter
    if counter.chooser:
        return "chooser"
    if counter.result is not None:
        return counter.result[0]
    if counter.transition is not None:
        return "transition"
    return "waiting"


def _seconds(value, *, minimum=_MIN_SECONDS):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
        raise ValueError(value)
    return value


def _intervals(values):
    if not isinstance(values, list) or not values:
        raise ValueError(values)
    return tuple(_seconds(value) for value in values)


def _str_list(values):
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise ValueError(values)
    return values


def _legend_name(in_match, post):
    legend = post.info.get("legend")
    if legend or not in_match.legend:
        return legend
    hud = getattr(in_match, "hud", None)
    legends = getattr(hud, "legends", None)
    return legends.name(in_match.legend) if hasattr(legends, "name") else in_match.legend


class StatusTracker:
    """每次采集用一个实例。先通知本帧入库的编号，再用 observe 或 finish 一次写完。"""

    def __init__(self, log, conn=None, *, config=None):
        self.log, self.conn = log, conn
        # 局号标签 None 即局外 只留不可变显示字段 不持有画面和观察器
        self._last = (None, None, None, None, None)
        self._deadline = None
        self._step = 0
        self._candidate, self._frames = None, 0
        self._window, self._total = Counter(), Counter()
        self._round = 0
        self._next = False
        self._saved = []
        self._last_saved = None
        self._cached_next_id = None
        self._idle_since = None
        self._paused = False
        self._packs = None
        try:
            self.cfg = load_config() if config is None else config
            if not isinstance(self.cfg, dict):
                raise TypeError("config must be a mapping")
            enabled = self.cfg.get("enabled")
            if enabled is False:
                self.enabled = False
                self.conn = None
                return
            if enabled is not True:
                raise ValueError(enabled)
            self.enabled = True
            self.level = _LEVELS[self.cfg["level"]]
            self.match_interval = _seconds(self.cfg["match_interval_seconds"])
            self.outside_intervals = _intervals(self.cfg["outside_intervals_seconds"])
            self.pack_intervals = _intervals(self.cfg["pack_intervals_seconds"])
            self.backoff = self.cfg["backoff_mode"]
            if self.backoff not in ("clamp", "cycle"):
                raise ValueError(self.backoff)
            self.stable_frames = self.cfg["stable_frames"]
            if type(self.stable_frames) is not int or self.stable_frames < 1:
                raise ValueError(self.stable_frames)
            self.stale_pause = _seconds(self.cfg["stale_pause_seconds"], minimum=0)
            self.debounce_scenes = frozenset(_str_list(self.cfg["debounce_scenes"]))
            self.pack_scenes = tuple(_str_list(self.cfg["pack_scenes"]))
            if not isinstance(self.cfg["scenes"], dict):
                raise TypeError("scenes must be a mapping")
            self.known_scenes = frozenset(self.cfg["scenes"]).union(self.pack_scenes)
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            self._disable(exc)

    def _disable(self, exc):
        self.enabled = False
        self.conn = None
        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        logging.getLogger("evo").warning("status_log.json disabled (%s: %s)", type(exc).__name__, detail)

    def format_line(self, now, text):
        """普通回调使用的独立行。托盘日志的时间和级别由 _EvoFormatter 统一添加。"""
        return self.cfg["formats"]["line"].format(
            time=now.strftime(self.cfg["time_format"]), level=self.cfg["level"], message=text)

    def _enter(self):
        self._round += 1
        if self.conn is not None:
            if self._cached_next_id is not None:
                return "estimated", self._cached_next_id
            try:
                self._cached_next_id = self.conn.execute(_NEXT_ID).fetchone()[0]
                return "estimated", self._cached_next_id
            except sqlite3.Error:
                pass
        return "session", self._round

    def before_next_match(self):
        """漏看局外画面时也以 InMatchWatcher 的换局信号为准，等上局收完再查号。"""
        self._next = True

    def on_match_saved(self, match_id):
        """暂存真实编号。同帧落库、切页或换局时合并打点，绝不把上一局编号给下一局。"""
        if self.enabled and match_id is not None and match_id != self._last_saved:
            self._saved.append(match_id)
            self._last_saved = match_id
            self._cached_next_id = None

    def _advance_backoff(self, intervals, tick):
        seconds = intervals[self._step]
        if self.backoff == "cycle":
            self._step = (self._step + 1) % len(intervals)
        else:
            self._step = min(self._step + 1, len(intervals) - 1)
        self._deadline = tick + intervals[self._step]
        return seconds

    def observe(self, screen, in_match, packs, seasons, post, *, now=None, tick=None, fresh=True, active_frame=True):
        if not self.enabled:
            return
        self._packs = packs
        try:
            self._observe(screen, in_match, packs, seasons, post, now=now, tick=tick, fresh=fresh,
                          active_frame=active_frame)
        except Exception as exc:  # noqa: BLE001
            self._disable(exc)

    def _observe(self, screen, in_match, packs, seasons, post, *, now, tick, fresh, active_frame):
        if tick is None or isinstance(tick, bool) or not isinstance(tick, (int, float)) or not math.isfinite(tick):
            tick = time.monotonic()
        active = bool(fresh and active_frame)
        previous = self._last[0]
        entering = in_match.active and (previous is None or self._next)
        transitioning = entering or (bool(in_match.active) != bool(previous))

        resuming = False
        if active:
            self._idle_since = None
            if self._paused:
                self._paused = False
                resuming = True
        else:
            if self._idle_since is None or tick < self._idle_since:
                self._idle_since = tick
            if not transitioning:
                if self._paused:
                    if self._saved:
                        key = self._last
                        if key[0] is not None:
                            key = (("confirmed", self._saved[-1]), *key[1:])
                        self._publish(key, "change", now)
                        self._last = key
                    return
                if (self.stale_pause > 0 and self._last[1] is not None
                        and tick - self._idle_since >= self.stale_pause):
                    self._paused = True
                    key = self._last
                    if self._saved and key[0] is not None:
                        key = (("confirmed", self._saved[-1]), *key[1:])
                    self._publish(key, "paused", now)
                    self._last = key
                    return
            elif self._paused:
                self._paused = False

        self._next = False
        seconds = None
        if in_match.active:
            tag = self._enter() if entering else previous
            if self._saved and not entering:
                tag = ("confirmed", self._saved[-1])
            scene = "match_start" if screen == "match_start" else "hud"
            status = in_match.state
            if in_match._knock_muted and in_match.dead_at is None:
                status = "unstable"
            mode = post.info.get("mode")
            if mode is None and in_match.badge_votes >= in_match.VOTES:
                mode = in_match.badge_mode
            key = (tag, scene, status, _legend_name(in_match, post), mode)
            confirmed_match = getattr(in_match, "saw_start", True)
            if entering:
                self._candidate, self._frames = None, 0
                self._step = 0
                self._deadline = tick + (self.match_interval if confirmed_match else self.outside_intervals[0])
                event = "enter"
            elif resuming:
                self._step = 0
                self._deadline = tick + (self.match_interval if confirmed_match else self.outside_intervals[0])
                event = "resumed"
            elif confirmed_match:
                if self._deadline is None or self._deadline - tick > self.match_interval:
                    self._deadline = tick + self.match_interval
                if tick >= self._deadline:
                    # 此处有意为之 按进局时刻对齐 晚到的帧只报一次最新态 不把零头累积到下一拍
                    elapsed = tick - self._deadline
                    self._deadline += (int(elapsed / self.match_interval) + 1) * self.match_interval
                    event = "snapshot"
                else:
                    event = None
            else:
                intervals = self.outside_intervals
                if self._deadline is None or self._deadline - tick > intervals[self._step]:
                    self._deadline = tick + intervals[self._step]
                if tick >= self._deadline:
                    self._advance_backoff(intervals, tick)
                    event = "snapshot"
                else:
                    event = None
        else:
            scene = self._confirm(_outside_scene(screen, packs, seasons), active)
            key = (None, scene, None, None, None)
            event, seconds = self._outside_event(scene, tick, resuming)

        if event or self._saved:
            self._publish(key, event or "change", now, seconds)
        self._last = key

    def _confirm(self, scene, active):
        previous, current = self._last[:2]
        if scene not in self.known_scenes:
            scene = "unknown"
        if current is not None and not previous and not active:
            return current
        if (current is not None and not previous and not self._total
                and scene in self.debounce_scenes and scene not in self.pack_scenes):
            if scene != current:
                if scene != self._candidate:
                    self._candidate, self._frames = scene, 0
                self._frames += 1
                if self._frames < self.stable_frames:
                    return current
        self._candidate, self._frames = None, 0
        return scene

    def _outside_event(self, scene, tick, resuming=False):
        previous, current = self._last[:2]
        packing = scene in self.pack_scenes
        was_packing = bool(self._total)
        intervals = self.pack_intervals if packing else self.outside_intervals
        changed = scene != current or previous is not None
        if packing and changed:
            self._window[scene] += 1
            self._total[scene] += 1

        # 此处有意为之 开箱内部换页只计数不重启窗口 否则连续开包永远到不了汇总时间
        if changed and not (packing and was_packing):
            self._step = 0
            self._deadline = tick + intervals[0]
            return ("pack_enter" if packing else "change"), None
        if resuming:
            self._step = 0
            self._deadline = tick + intervals[0]
            return "resumed", None
        if self._deadline is None or self._deadline - tick > intervals[self._step]:
            self._deadline = tick + intervals[self._step]
        if tick < self._deadline:
            return None, None
        seconds = self._advance_backoff(intervals, tick)
        return ("pack" if packing else "heartbeat"), seconds

    def _tag(self, tag):
        kind, number = tag
        return self.cfg["match_tags"][kind].format(number=number)

    def _counts(self, counts):
        formats, labels = self.cfg["formats"], self.cfg["pack_labels"]
        return formats["pack_separator"].join(
            formats["pack_item"].format(label=labels[scene], count=counts[scene])
            for scene in self.pack_scenes)

    def _message(self, key, event, seconds, leaving_pack, split=False):
        tag, scene, status, legend, mode = key
        cfg = self.cfg
        formats, states, events = cfg["formats"], cfg["states"], cfg["events"]
        label = cfg["scenes"].get(scene, cfg["scenes"]["unknown"])
        current = tag or self._last[0]
        match = self._tag(current) if current else ""
        if tag:
            detail = cfg["statuses"].get(status, status) if status and scene == "hud" else label
            state = states["in_match"].format(
                tag=match, scene=label, status=formats["status"].format(status=detail),
                legend=formats["legend"].format(legend=legend) if legend else "",
                mode=formats["mode"].format(mode=cfg["modes"].get(mode, mode)) if mode else "")
        else:
            kind = "waiting" if scene in ("waiting", "season_waiting") else "outside"
            state = states[kind].format(scene=label)
        counts = self._counts(self._window) if event == "pack" else ""
        text = events[event].format(state=state, tag=match, scene=label, seconds=seconds, counts=counts)
        leave = not tag and current
        saved = formats["separator"].join(self._tag(("confirmed", mid)) for mid in self._saved)
        if not split:
            if leave:
                text = events["leave"].format(state=text, tag=match)
            if leaving_pack:
                text = events["pack_leave"].format(state=text, counts=self._counts(self._total))
            if saved:
                text = events["saved"].format(state=text, saved=saved, tag=match)
            return text, None
        # 此处有意为之 开箱相关的行只进 packs.log 主日志只留局号和入库
        if not tag and scene in self.pack_scenes:
            pack, main = text, None
            if leaving_pack:
                pack = events["pack_leave"].format(state=pack, counts=self._counts(self._total))
            if leave or saved:
                main = events["change"].format(state=states["outside_plain"])
        else:
            main = text
            pack = events["pack_total"].format(counts=self._counts(self._total)) if leaving_pack else None
        if main is not None:
            if leave:
                main = events["leave"].format(state=main, tag=match)
            if saved:
                main = events["saved"].format(state=main, saved=saved, tag=match)
        return main, pack

    def _emit(self, body, now):
        logger = getattr(self.log, "__self__", self.log)
        if hasattr(self.log, "_emit_level"):
            self.log._emit_level(body, self.level)
        elif isinstance(logger, (logging.Logger, logging.LoggerAdapter)):
            logger.log(self.level, "%s", body)
        elif self.cfg["inline_time_level"]:
            self.log(self.format_line(now or datetime.now(), body))
        else:
            self.log(body)

    def _publish(self, key, event, now, seconds=None):
        try:
            leaving_pack = bool(self._total) and (
                key[0] is not None or key[1] not in self.pack_scenes or event == "finish")
            sink = getattr(self._packs, "_pack_log", None)
            text, pack = self._message(key, event, seconds, leaving_pack, split=callable(sink))
            if text is not None:
                self._emit(self.cfg["formats"]["body"].format(message=text), now)
            if pack is not None:
                sink(now or datetime.now(), self.cfg["formats"]["body"].format(message=pack), level=self.cfg["level"])
            if event == "pack" or leaving_pack:
                self._window.clear()
            if leaving_pack:
                self._total.clear()
            self._saved.clear()
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError, OverflowError) as exc:
            self._disable(exc)

    def finish(self, now=None):
        """停采时合并局内状态、开箱总计和收尾补存。普通局外页面不重复打点。"""
        if not self.enabled:
            return
        try:
            key = self._last
            if self._saved or key[0] or self._total:
                if self._saved and key[0]:
                    key = (("confirmed", self._saved[-1]), *key[1:])
                self._publish(key, "finish", now)
        except Exception as exc:  # noqa: BLE001
            self._disable(exc)
        finally:
            self.enabled = False
            self.conn = None
            self._packs = None
