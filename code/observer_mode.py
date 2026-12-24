"""赛事 OB 专版独立模块：OB 判定、连续帧状态机、30 秒切屏防抖、1 秒低频后台 OCR 与 sidecar 契约。

本模块保持轻量顶层导入 严禁在模块顶层静态导入 cv2 numpy rapidocr onnxruntime dxcam
所有视觉预处理依赖按需延迟到运行期函数内加载 供第 2 阶段主循环弱挂载与第 3 阶段构建期裁剪复用
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Callable, Iterable

from layout import Mapping
from paths import CONFIG_DIR

CONFIG_NAME = "observer.json"
DEFAULT_BASE_RESOLUTION = (1920, 1080)
DEFAULT_DEBUG_KEYWORDS = ("NAME", "POS", "ANG", "VEL")
DEFAULT_PREFIX_PATTERN = r"^NAME\s*[:：;.,|\s]*"
OBSERVER_ALLOWED_EVENTS = frozenset({"knock", "assist_knock", "champion"})

STATE_IDLE = "idle"
STATE_CONFIRMING = "confirming"
STATE_RECORDING = "recording"
STATE_DEBOUNCING = "debouncing"

_OTHER_DEBUG_KEY_RE = re.compile(r"^(?:POS|ANG|VEL)\s*[:：;.,|\s]", re.IGNORECASE)
_VALID_NAME_CHAR_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_TRUE_STRINGS = frozenset({"1", "true", "yes", "on"})
_FALSE_STRINGS = frozenset({"0", "false", "no", "off"})


def is_ob_edition_enabled(settings: dict | None = None, *, environ: dict | None = None) -> bool:
    """判断赛事 OB 专版开关是否启用 支持环境变量覆盖与设置项开关"""
    env = os.environ if environ is None else environ
    raw_env = env.get("EVO_OBSERVER_MODE")
    if raw_env is not None:
        text = str(raw_env).strip().lower()
        if text in _TRUE_STRINGS:
            return True
        if text in _FALSE_STRINGS:
            return False
    if isinstance(settings, dict) and isinstance(settings.get("observer_mode_enabled"), bool):
        return settings["observer_mode_enabled"]
    return True


def load_observer_config(path: str | Path | None = None) -> dict:
    """读取 config/observer.json 显式使用 UTF-8 编码"""
    target = Path(path) if path is not None else (CONFIG_DIR / CONFIG_NAME)
    return json.loads(target.read_text(encoding="utf-8"))


def scale_roi(
    frame_shape: tuple[int, ...],
    roi: Iterable[int | float],
    base_resolution: tuple[int, int] | list[int] = DEFAULT_BASE_RESOLUTION,
    *,
    anchor=None,
    aspect: float | None = None,
    bars=None,
) -> tuple[int, int, int, int]:
    """将 1920x1080 基准 ROI [x, y, w, h] 换算为当前帧像素边界 (x0, y0, x1, y1)"""
    h, w = int(frame_shape[0]), int(frame_shape[1])
    x0, y0, x1, y1 = Mapping((h, w), base_resolution, anchor=anchor, aspect=aspect, bars=bars).box(roi)
    x0 = max(0, min(w, x0))
    y0 = max(0, min(h, y0))
    x1 = max(x0, min(w, x1))
    y1 = max(y0, min(h, y1))
    return (x0, y0, x1, y1)


def count_debug_keywords(
    texts: Iterable[str] | None,
    keywords: Iterable[str] = DEFAULT_DEBUG_KEYWORDS,
) -> int:
    """统计左上角调试区命中的不同关键词数 命中 NAME POS ANG VEL 中的至少 2 项视为 OB 主信号"""
    if not texts:
        return 0
    lines = [str(item).strip().upper() for item in texts if item is not None and str(item).strip()]
    if not lines:
        return 0
    hits = 0
    for kw in keywords:
        token = str(kw).strip().upper()
        if not token:
            continue
        pat = re.compile(rf"(?:^|[\s|;.,]){re.escape(token)}(?:$|[:：;.,|\s\d-])")
        if any(line.startswith(token) or pat.search(line) for line in lines):
            hits += 1
    return hits


def is_observer_frame(
    debug_texts: Iterable[str] | None,
    *,
    spectating: bool = False,
    squad_out: bool = False,
    min_keywords: int = 2,
    keywords: Iterable[str] = DEFAULT_DEBUG_KEYWORDS,
) -> bool:
    """多信号判定当前帧是否为赛事 OB 画面 普通玩家成盒观战或小队淘汰一律拒判"""
    if spectating or squad_out:
        return False
    return count_debug_keywords(debug_texts, keywords=keywords) >= int(min_keywords)


def clean_observer_name(
    text: str | None,
    *,
    prefix_pattern: str = DEFAULT_PREFIX_PATTERN,
    min_len: int = 1,
    max_len: int = 64,
) -> str | None:
    """清洗左上角 NAME 行文本 剥离 NAME 前缀并兼容冒号丢失与粘连"""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw or _OTHER_DEBUG_KEY_RE.match(raw):
        return None
    cleaned = re.sub(prefix_pattern, "", raw, count=1, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned or not _VALID_NAME_CHAR_RE.search(cleaned):
        return None
    if len(cleaned) < int(min_len) or len(cleaned) > int(max_len):
        return None
    return cleaned


def preprocess_name_crop(crop_bgr, mode: str = "gray"):
    """按标定结论预处理 NAME 整行裁片 仅允许 raw_bgr gray inv_2x 严禁二值化 CLAHE 与 3x 放大"""
    if mode == "raw_bgr":
        return crop_bgr.copy() if hasattr(crop_bgr, "copy") else crop_bgr
    # 此处有意为之 延迟导入 cv2 保持模块顶层轻量不污染托盘与面板进程
    import cv2

    if mode == "gray":
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    if mode == "inv_2x":
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        inv = cv2.bitwise_not(gray)
        h, w = inv.shape[:2]
        if h <= 0 or w <= 0:
            return cv2.cvtColor(inv, cv2.COLOR_GRAY2BGR)
        up = cv2.resize(inv, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
        return cv2.cvtColor(up, cv2.COLOR_GRAY2BGR)
    raise ValueError(f"不支持的 OB 名称预处理模式: {mode}")


def _extract_ocr_pairs(result) -> list[tuple[str, float]]:
    """统一解析 RapidOCR 返回对象或 (text, score) 序列"""
    if result is None:
        return []
    if hasattr(result, "txts") and hasattr(result, "scores"):
        txts = result.txts or ()
        scores = result.scores or ()
        return [(str(t), float(s)) for t, s in zip(txts, scores)]
    pairs = []
    for item in result:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            pairs.append((str(item[0]), float(item[1])))
    return pairs


def _pick_best_name(
    pairs: list[tuple[str, float]],
    *,
    prefix_pattern: str,
    min_len: int,
    max_len: int,
) -> tuple[str | None, float]:
    best_name: str | None = None
    best_score = 0.0
    for raw_text, score in pairs:
        name = clean_observer_name(raw_text, prefix_pattern=prefix_pattern, min_len=min_len, max_len=max_len)
        if name is not None and score >= best_score:
            best_name = name
            best_score = float(score)
    return best_name, best_score


def read_observer_name(
    frame,
    ocr_fn: Callable,
    cfg: dict | None = None,
    *,
    aspect: float | None = None,
    bars=None,
    preprocess_fn: Callable | None = None,
) -> tuple[str | None, float]:
    """保留 NAME: 前缀整行裁剪读取当前观察选手名 主路径 gray 低置信或空读回退 inv_2x"""
    if frame is None or not hasattr(frame, "shape"):
        return None, 0.0
    cfg = load_observer_config() if cfg is None else cfg
    base = cfg.get("base_resolution", DEFAULT_BASE_RESOLUTION)
    ncfg = cfg.get("name_ocr", {})
    roi = ncfg.get("roi", [0, 28, 420, 20])
    anchor = ncfg.get("anchor", ["top", "left"])
    x0, y0, x1, y1 = scale_roi(frame.shape, roi, base, anchor=anchor, aspect=aspect, bars=bars)
    if x1 <= x0 or y1 <= y0:
        return None, 0.0
    piece = frame[y0:y1, x0:x1]
    prep = preprocess_name_crop if preprocess_fn is None else preprocess_fn

    prefix_pattern = ncfg.get("prefix_pattern", DEFAULT_PREFIX_PATTERN)
    min_len = int(ncfg.get("min_name_length", 1))
    max_len = int(ncfg.get("max_name_length", 64))
    primary_mode = ncfg.get("preprocess", "gray")
    fallback_mode = ncfg.get("fallback_preprocess", "inv_2x")
    fallback_min_score = float(ncfg.get("fallback_min_score", 0.85))
    min_score = float(ncfg.get("min_score", 0.55))

    primary_pairs = _extract_ocr_pairs(ocr_fn(prep(piece, primary_mode)))
    best_name, best_score = _pick_best_name(
        primary_pairs, prefix_pattern=prefix_pattern, min_len=min_len, max_len=max_len
    )

    if fallback_mode and fallback_mode != primary_mode and (best_name is None or best_score < fallback_min_score):
        fb_pairs = _extract_ocr_pairs(ocr_fn(prep(piece, fallback_mode)))
        fb_name, fb_score = _pick_best_name(
            fb_pairs, prefix_pattern=prefix_pattern, min_len=min_len, max_len=max_len
        )
        if fb_name is not None and (best_name is None or fb_score > best_score):
            best_name, best_score = fb_name, fb_score

    if best_name is None or best_score < min_score:
        return None, best_score
    return best_name, best_score


class CameraViewTimeline:
    """将按秒采样的观察选手名合并为相邻去重镜头区间列表 严禁低置信空读打断当前区间"""

    def __init__(self):
        self._views: list[dict] = []

    def record(self, t: float, name: str | None, score: float = 1.0) -> None:
        del score
        if not name:
            return
        ts = round(max(0.0, float(t)), 3)
        if self._views:
            last = self._views[-1]
            if last["name"] == name:
                if ts > last["to"]:
                    last["to"] = ts
                return
            if ts > last["to"]:
                last["to"] = ts
        self._views.append({"from": ts, "to": ts, "name": name, "source": "camera_view"})

    def close(self, end_t: float) -> None:
        if not self._views:
            return
        ts = round(max(0.0, float(end_t)), 3)
        if ts > self._views[-1]["to"]:
            self._views[-1]["to"] = ts

    def snapshot(self) -> list[dict]:
        return [dict(item) for item in self._views]


class ObserverNameWorker:
    """1 秒低频后台异步 OCR 工作器 严格保证 OCR 推理在锁外执行"""

    def __init__(
        self,
        reader_fn: Callable,
        *,
        interval_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] | None = None,
    ):
        self._reader = reader_fn
        self._interval = max(0.0, float(interval_seconds))
        self._clock = clock
        self._log = log or (lambda _msg: None)
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: tuple[object, float] | None = None
        self._busy = False
        self._closed = False
        self._last_submit_at: float | None = None
        self._timeline = CameraViewTimeline()
        self._thread: threading.Thread | None = None

    def submit(self, frame, t: float, now: float | None = None) -> bool:
        """提交一帧做后台 NAME OCR 节流窗口内或在途任务未完时直接返回 False 不阻塞主循环"""
        if frame is None:
            return False
        ts = self._clock() if now is None else float(now)
        with self._cond:
            if self._closed:
                return False
            if self._last_submit_at is not None and ts - self._last_submit_at < self._interval:
                return False
            if self._busy or self._pending is not None:
                return False
            self._last_submit_at = ts
            self._pending = (frame, float(t))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="evo-observer-ocr", daemon=True)
                self._thread.start()
            self._cond.notify_all()
            return True

    def _run(self) -> None:
        while True:
            with self._cond:
                while self._pending is None and not self._closed:
                    self._cond.wait()
                if self._pending is None and self._closed:
                    return
                frame, t = self._pending
                self._pending = None
                self._busy = True
            # 此处有意为之 释放锁后再执行 OCR 推理避免阻塞提交线程或产生锁竞争
            name: str | None = None
            score = 0.0
            try:
                result = self._reader(frame)
                if isinstance(result, tuple) and len(result) >= 2:
                    name, score = result[0], float(result[1])
                elif isinstance(result, str):
                    name, score = result, 1.0
            except Exception as e:  # noqa: BLE001 后台 OCR 异常不拖垮录制主链路
                self._log(f"OB 观察选手识别出错（{type(e).__name__}: {e}），跳过本帧")
            with self._cond:
                self._timeline.record(t, name, score)
                self._busy = False
                self._cond.notify_all()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._cond:
            while self._pending is not None or self._busy:
                remain = deadline - time.monotonic()
                if remain <= 0:
                    return False
                self._cond.wait(remain)
            return True

    def camera_views(self) -> list[dict]:
        with self._lock:
            return self._timeline.snapshot()

    def close(self, end_t: float | None = None, timeout: float = 5.0) -> list[dict]:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
        with self._lock:
            if end_t is not None:
                self._timeline.close(end_t)
            return self._timeline.snapshot()


@dataclass(frozen=True)
class ObserverAction:
    action: str
    state: str
    reason: str | None = None
    elapsed_debounce: float = 0.0


class ObserverStateMachine:
    """赛事 OB 录制状态机：连续帧确认开录 30 秒切屏防抖 无帧推进与正常收尾"""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        det = cfg.get("detection", {})
        sess = cfg.get("session", {})
        self.confirm_frames = max(1, int(det.get("confirm_frames", 3)))
        self.debounce_seconds = max(0.0, float(sess.get("alt_tab_debounce_seconds", 30.0)))
        self._state = STATE_IDLE
        self._confirm_count = 0
        self._debounce_started_at: float | None = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def confirm_count(self) -> int:
        return self._confirm_count

    @property
    def debounce_started_at(self) -> float | None:
        return self._debounce_started_at

    @property
    def is_recording(self) -> bool:
        return self._state in (STATE_RECORDING, STATE_DEBOUNCING)

    def should_bypass_personal_match(self) -> bool:
        """供主循环在 OB 录制期间硬旁路 in_match 与 post_match 个人战绩链路"""
        return self.is_recording

    def reset(self) -> None:
        self._state = STATE_IDLE
        self._confirm_count = 0
        self._debounce_started_at = None

    def update(
        self,
        now: float,
        *,
        is_ob: bool,
        end_reason: str | None = None,
        spectating: bool = False,
        squad_out: bool = False,
    ) -> ObserverAction:
        ts = float(now)
        valid_ob = bool(is_ob) and not spectating and not squad_out

        if self._state in (STATE_IDLE, STATE_CONFIRMING):
            if valid_ob and not end_reason:
                self._confirm_count += 1
                if self._confirm_count >= self.confirm_frames:
                    self._state = STATE_RECORDING
                    self._confirm_count = 0
                    self._debounce_started_at = None
                    return ObserverAction("start", self._state, reason="confirmed")
                self._state = STATE_CONFIRMING
                return ObserverAction("none", self._state, reason="confirming")
            self._state = STATE_IDLE
            self._confirm_count = 0
            return ObserverAction("none", self._state)

        if end_reason:
            self.reset()
            return ObserverAction("finish", self._state, reason=str(end_reason))

        if self._state == STATE_RECORDING:
            if valid_ob:
                return ObserverAction("continue", self._state)
            self._state = STATE_DEBOUNCING
            self._debounce_started_at = ts
            return ObserverAction("continue", self._state, reason="debounce_start", elapsed_debounce=0.0)

        # STATE_DEBOUNCING
        if valid_ob:
            self._state = STATE_RECORDING
            self._debounce_started_at = None
            return ObserverAction("continue", self._state, reason="debounce_recovered", elapsed_debounce=0.0)
        return self.tick_without_frame(ts)

    def on_foreground_lost(self, now: float) -> ObserverAction:
        """切屏或游戏失去前台时推进防抖状态 供 live_collect fg_ok is False 分支调用"""
        return self.tick_without_frame(now)

    def tick_without_frame(self, now: float) -> ObserverAction:
        """无新画面时推进 30 秒切屏防抖倒计时 超时后触发正常收尾"""
        ts = float(now)
        if self._state == STATE_CONFIRMING:
            self.reset()
            return ObserverAction("none", self._state, reason="confirm_reset")
        if self._state == STATE_IDLE:
            return ObserverAction("none", self._state)
        if self._state == STATE_RECORDING:
            self._state = STATE_DEBOUNCING
            self._debounce_started_at = ts
            return ObserverAction("continue", self._state, reason="foreground_lost", elapsed_debounce=0.0)
        started = ts if self._debounce_started_at is None else self._debounce_started_at
        elapsed = max(0.0, ts - started)
        if elapsed >= self.debounce_seconds:
            self.reset()
            return ObserverAction("finish", self._state, reason="debounce_timeout", elapsed_debounce=elapsed)
        return ObserverAction("continue", self._state, reason="debouncing", elapsed_debounce=elapsed)

    def force_finish(self, now: float, reason: str = "stop") -> ObserverAction:
        del now
        if not self.is_recording:
            self.reset()
            return ObserverAction("none", self._state)
        self.reset()
        return ObserverAction("finish", self._state, reason=reason)


def is_observer_meta(meta: dict | None) -> bool:
    """判断录像 sidecar 元数据是否属于赛事 OB 录像"""
    return isinstance(meta, dict) and bool(meta.get("observer"))


def should_skip_personal_match_attach(meta: dict | None) -> bool:
    """供第 2 阶段 panel_recordings.attach_matches 与 recording_accounts 跳过 OB 录像归属关联"""
    return is_observer_meta(meta)


def filter_observer_events(
    events: Iterable[dict] | None,
    *,
    allowed_events: Iterable[str] = OBSERVER_ALLOWED_EVENTS,
) -> list[dict]:
    """仅保留兼容 panel_recordings.EVENTS 白名单的高光事件 严禁将镜头采样写入 events"""
    if not events:
        return []
    allowed = frozenset(allowed_events)
    out = []
    for ev in events:
        if isinstance(ev, dict) and ev.get("kind") in allowed:
            out.append(dict(ev))
    return out


def build_observer_sidecar(
    base_meta: dict | None = None,
    *,
    camera_views: Iterable[dict] | None = None,
    events: Iterable[dict] | None = None,
    end_reason: str | None = None,
    allowed_events: Iterable[str] = OBSERVER_ALLOWED_EVENTS,
) -> dict:
    """构造赛事 OB 录像 sidecar 顶层写入 observer=true 与 camera_views 清除个人 account 字段"""
    meta = dict(base_meta) if isinstance(base_meta, dict) else {}
    meta.pop("account", None)
    meta["observer"] = True
    meta["camera_views"] = [dict(v) for v in (camera_views or ())]
    raw_events = meta.get("events") if events is None else events
    meta["events"] = filter_observer_events(raw_events, allowed_events=allowed_events)
    if end_reason:
        meta["observer_end_reason"] = str(end_reason)
    return meta
