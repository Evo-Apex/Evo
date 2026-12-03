"""根据选择页、开箱动画和奖励页的顺序核对开箱批次。"""

import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from threading import Lock

import storage
from pack_vision import UNKNOWN, PackScreenDetector, load_packs_config, save_receipt_webp
from paths import CAPTURES_DIR, LOG_DIR

PACK_LOG_MAX_BYTES = 1_000_000
PACK_LOG_BACKUPS = 3
_PACK_LOG_LOCK = Lock()


def _append_pack_log(path, now, message):
    """把开箱日志单独追加写入 logs/packs.log，按 1 MB 轮转且不长期占着文件句柄。"""
    path = Path(path)
    with _PACK_LOG_LOCK:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.is_file() and path.stat().st_size >= PACK_LOG_MAX_BYTES:
                    # 先移走活动日志：若它正被跟读占用则直接跳过，绝不误删旧归档。
                    staging = path.with_name(f"{path.name}.rotating")
                    path.replace(staging)
                    try:
                        for i in range(PACK_LOG_BACKUPS - 1, 0, -1):
                            src = path.with_name(f"{path.name}.{i}")
                            dst = path.with_name(f"{path.name}.{i + 1}")
                            if src.is_file():
                                src.replace(dst)
                        staging.replace(path.with_name(f"{path.name}.1"))
                    except OSError:
                        if staging.is_file() and not path.exists():
                            staging.replace(path)
            except OSError:
                # Windows 上跟读日志的程序可能拦住改名，继续追加到当前文件。
                pass
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"{now:%Y-%m-%d %H:%M:%S}.{now.microsecond // 1000:03d} {message}\n")
        except OSError:
            pass


@dataclass(frozen=True)
class Batch:
    at: float
    quantity: int | None
    pack_type: str
    reason: str
    kind: str
    heirloom: bool = False

    @property
    def status(self):
        return "pending" if self.quantity is None else "confirmed"


@dataclass(frozen=True)
class Pending:
    """已读完，等画面稳定后交给保存函数的开箱批次。"""

    batch: Batch
    reward_frame: object
    quantity_frame: object


@dataclass(frozen=True)
class Selection:
    quantity: int
    pack_type: str
    at: float
    frame: object


@dataclass(frozen=True)
class Transition:
    at: float
    selection: Selection | None
    animation_seen: bool
    fallback_frame: object = None
    fallback_type: str = UNKNOWN


class PackCounter:
    """每次观察一张已识别的截图，连续两次看到同一奖励页才生成一批。"""

    def __init__(self, save=None):
        self.cfg = load_packs_config()
        self.rules = self.cfg["counter"]
        self.save = save
        self.pending = None
        self.latched = None
        self.interrupt()

    def _reset_selection(self):
        self.chooser = False
        self.quantity_frame = None
        self.last_chooser_frame = None
        self.last_chooser_type = UNKNOWN
        self.selected = None
        self.locked = None
        self.last_hold_at = None
        self.hold_count = None
        self.transition = None
        self._leave_reward()
        self._reset_reward()

    def _leave_reward(self):
        # latched 继续用于奖励页去重，只有连续的同一奖励页才能补记碎片。
        self.result = None
        self.saved_batch_id = None

    def _reset_reward(self):
        self.reward_heirloom = False
        self.heirloom_frame = None

    def interrupt(self, *, defer_save=False):
        """离开或取消开箱选择时清掉读数，已经看到奖励的批次照常保存。"""
        self._reset_selection()
        self.interval = self.cfg["probe_interval"]
        if not defer_save:
            self.flush()

    def finish(self):
        """结束采集时保存已经确认过奖励画面的批次。"""
        self.interrupt()

    def flush(self):
        """交给保存函数，成功后才清掉待保存的批次。"""
        if self.pending is not None:
            pending = self.pending
            batch_id = self.save(pending.batch, pending.reward_frame, pending.quantity_frame)
            self.pending = None
            if self.result is not None and not pending.batch.heirloom:
                self.saved_batch_id = batch_id

    def observe(self, screen, at, frame=None, *, mark_heirloom=None):
        """接收画面识别结果和采集时间，有新批次时返回 Batch。"""
        if screen.page == "outside":
            self.interrupt()
            return None
        if self.result is not None and screen.page != self.result[0]:
            self._leave_reward()
        if self.pending is not None:
            pending = self.pending
            if self.result is not None:
                if screen.heirloom and not pending.batch.heirloom:
                    pending = replace(pending, batch=replace(pending.batch, heirloom=True))
                if frame is not None and (screen.heirloom or not pending.batch.heirloom or pending.reward_frame is None):
                    pending = replace(pending, reward_frame=frame)
                self.pending = pending
                if at - pending.batch.at >= self.rules["reward_settle"]:
                    self.flush()
            else:
                self.flush()
        if (screen.page == self.latched and self.saved_batch_id is not None
                and screen.heirloom and mark_heirloom is not None):
            mark_heirloom(self.saved_batch_id)
            self.saved_batch_id = None

        active = self.chooser or self.transition is not None
        batch = self._observe(screen, at, frame)
        if screen.page == "chooser":
            self.interval = self.cfg["chooser_interval"]
        elif active or screen.page in ("single", "batch"):
            self.interval = self.cfg["reward_interval"]
        else:
            self.interval = self.cfg["probe_interval"]
        if batch is not None:
            if self.save is not None:
                reward_frame = self.heirloom_frame if self.heirloom_frame is not None else frame
                self.pending = Pending(batch, reward_frame, self.quantity_frame)
                self.quantity_frame = None
            self._reset_reward()
        return batch

    def _observe(self, screen, at, frame):
        if self.transition is not None and at - self.transition.at > self.rules["match_window"]:
            self.transition = None
        if screen.page == "chooser":
            if not self.chooser:
                self._reset_selection()
                self.chooser = True
            if frame is not None:
                self.last_chooser_frame = frame
            if screen.pack_type != UNKNOWN:
                self.last_chooser_type = screen.pack_type
            self._choose(screen, at, frame)
            return None
        if self.chooser:
            self.chooser = False
            selection = None
            if self.last_hold_at is not None and at - self.last_hold_at <= self.rules["number_freshness"]:
                selection = self.locked
                self.latched = None
            elif self._fresh(at) and self.selected.quantity == 1:
                # 单包奖励页可以核对刚读到的一个包。
                selection = self.selected
                self.latched = None
            self.transition = Transition(at, selection, screen.page == "other",
                                         self.last_chooser_frame, self.last_chooser_type)
            self.selected = self.locked = self.last_chooser_frame = None
            self.last_chooser_type = UNKNOWN
        if screen.page == "other":
            self.result = None
            self._reset_reward()
            return None
        previous, self.result = self.result, (screen.page, at)
        same_reward = previous is not None and previous[0] == screen.page
        if not same_reward:
            self._reset_reward()
        if self.latched == screen.page:
            return None
        if screen.page in ("batch", "single"):
            self.reward_heirloom = self.reward_heirloom or screen.heirloom
            if screen.heirloom and frame is not None:
                self.heirloom_frame = frame
        if not same_reward or at - previous[1] > self.rules["result_gap"]:
            return None
        self.latched = screen.page
        batch = replace(self._completed(screen.page, at), heirloom=self.reward_heirloom)
        self.transition = None
        return batch

    def _fresh(self, at):
        return self.selected is not None and at - self.selected.at <= self.rules["number_freshness"]

    def _choose(self, screen, at, frame):
        prior = self.locked or self.selected
        type_changed = (
            prior is not None
            and screen.pack_type != UNKNOWN
            and prior.pack_type != UNKNOWN
            and screen.pack_type != prior.pack_type
        )
        if screen.selection_changed or type_changed:
            self.selected = self.locked = self.last_hold_at = self.hold_count = None
        if not screen.holding:
            if screen.quantity is None:
                # 选择和长按之间可能碰上短暂的识别遗漏。
                return
            self.locked = self.last_hold_at = self.hold_count = None
            pack_type = screen.pack_type
            if pack_type == UNKNOWN and self._fresh(at) and screen.quantity == self.selected.quantity:
                pack_type = self.selected.pack_type
            self.selected = Selection(screen.quantity, pack_type, at, frame)
            return

        fresh_hold = self.last_hold_at is not None and at - self.last_hold_at <= self.rules["number_freshness"]
        if not fresh_hold:
            self.locked = self.hold_count = None
        self.last_hold_at = at
        selected = self.selected if self._fresh(at) else None
        prior = self.locked or selected
        pack_type = screen.pack_type if screen.pack_type != UNKNOWN or prior is None else prior.pack_type

        if screen.quantity is None:
            if prior is not None and (self.hold_count is None or self.hold_count == prior.quantity):
                self.locked = Selection(prior.quantity, pack_type, at, prior.frame)
            return

        amount = screen.quantity
        if self.hold_count is not None:
            conflict = amount != self.hold_count
        else:
            conflict = selected is not None and amount != selected.quantity
        self.hold_count = amount
        if conflict:
            # 读到第二次相同的升级数量才解除与按钮读数的冲突。
            self.locked = None
            return
        clear_frame = selected.frame if selected is not None and selected.quantity == amount else frame
        if clear_frame is None and self.locked is not None and self.locked.quantity == amount:
            clear_frame = self.locked.frame
        self.locked = Selection(amount, pack_type, at, clear_frame)

    def _completed(self, page, at):
        self.quantity_frame = None
        if self.transition is None:
            return Batch(at, None, UNKNOWN, "只看到奖励，缺少开箱前的数量。", page)
        selected = self.transition.selection
        if selected is None:
            self.quantity_frame = self.transition.fallback_frame
            return Batch(at, None, self.transition.fallback_type, "开箱前的数量没有稳定读到。", page)
        self.quantity_frame = selected.frame
        valid_size = selected.quantity == 1 if page == "single" else selected.quantity > 1
        if not valid_size:
            return Batch(at, None, selected.pack_type, "结果页与开箱前的读数无法核对。", page)
        if not self.transition.animation_seen:
            return Batch(at, None, selected.pack_type, "画面跳过了开箱过程。", page)
        return Batch(at, selected.quantity, selected.pack_type, "已核对开启数量和奖励画面。", page)


class PackWatcher:
    """实战采集的开箱观察器，和对局记录共用引擎与数据库。"""

    def __init__(self, engine, conn, log, *, folder=None, log_path=None):
        self.detector = PackScreenDetector(engine)
        self.counter = PackCounter(self._save)
        self.conn, self.log = conn, log
        self.folder = CAPTURES_DIR / "packs" if folder is None else folder
        self.log_path = LOG_DIR / "packs.log" if log_path is None else Path(log_path)
        self.saved = 0
        self.receipt_info = None
        self._last_trace = None
        self._pack_log(datetime.now(), "开箱计数器已启动，等待进入开箱页面")

    @property
    def active(self):
        return self.wait != self.counter.cfg["probe_interval"]

    @property
    def wait(self):
        return self.counter.interval

    def _pack_log(self, now, message):
        _append_pack_log(self.log_path, now, message)

    def _trace(self, now, screen, was_chooser, had_transition):
        """只在开箱关键状态变化时写入独立的 logs/packs.log，避免刷屏也不混进 evo.log。"""
        if screen.page == "chooser":
            selected = self.counter.locked if screen.holding else self.counter.selected
            qty = selected.quantity if selected is not None else screen.quantity
            pack_type = selected.pack_type if selected is not None else screen.pack_type
            key = ("chooser", bool(screen.holding), qty, pack_type)
            if key == self._last_trace:
                return
            self._last_trace = key
            if screen.holding:
                desc = f"{qty} × {pack_type}" if qty is not None else f"暂未读到数量（{pack_type}）"
                self._pack_log(now, f"长按开启 {desc}")
            elif qty is not None:
                self._pack_log(now, f"选择页 {qty} × {pack_type}")
            elif not was_chooser:
                self._pack_log(now, "进入选择页（暂未读到数量）")
            return
        if was_chooser:
            if screen.page == "outside":
                self._last_trace = ("outside",)
                self._pack_log(now, "离开选择页，已取消本次选择")
                return
            if self.counter.transition is not None:
                sel = self.counter.transition.selection
                desc = f"已锁定 {sel.quantity} × {sel.pack_type}" if sel is not None else "未锁定数量"
                self._last_trace = ("transition", desc)
                self._pack_log(now, f"离开选择页进入动画（{desc}）")
                return
        if screen.page in ("batch", "single"):
            key = ("reward", screen.page)
            if key != self._last_trace:
                self._last_trace = key
                kind = "批量" if screen.page == "batch" else "单包"
                self._pack_log(now, f"识别到{kind}奖励页")
        elif screen.page == "other" and not had_transition and self._last_trace not in (None, ("other",)):
            self._last_trace = ("other",)

    def update(self, frame, now, player_name=None, *, tick=None, in_match=False, screen=None, seasons_showing=False):
        if in_match or screen not in (None, "lobby") or seasons_showing:
            if self.active:
                self.counter.interrupt(defer_save=True)
                self._last_trace = None
            return
        if screen == "lobby":
            # 大厅由实战采集认定，直接结束开箱选择。
            if self.active or self.counter.pending is not None:
                self.finish(now)
            return
        try:
            was_chooser = self.counter.chooser
            had_transition = self.counter.transition is not None
            detected = self.detector.read(frame)
            batch = self.counter.observe(detected, now.timestamp() if tick is None else tick, frame,
                                         mark_heirloom=lambda batch_id: self._mark_heirloom(batch_id, frame, now))
            if batch is not None:
                # 奖励稳定后再写，沿用确认这批时认到的账号。
                self.receipt_info = now, player_name
            self._trace(now, detected, was_chooser, had_transition)
        except (OSError, sqlite3.Error) as err:
            self._pack_log(now, f"保存开箱记录失败：{err}")

    def finish(self, now):
        try:
            self.counter.finish()
            self._last_trace = None
        except (OSError, sqlite3.Error) as err:
            self._pack_log(now, f"保存开箱记录失败：{err}")

    def _save(self, batch, reward_frame, quantity_frame):
        recorded_at, player_name = self.receipt_info
        with storage.pack_transaction(self.conn):
            qty_shot = save_receipt_webp(quantity_frame, self.folder)
            reward_shot = save_receipt_webp(reward_frame, self.folder)
            batch_id = storage.insert_pack_batch(self.conn, batch.quantity, batch.pack_type, status=batch.status,
                                                 reason=batch.reason, qty_shot=qty_shot, reward_shot=reward_shot,
                                                 recorded_at=recorded_at, player_name=player_name, heirloom=batch.heirloom)
        self.saved += 1
        kind = "批量" if batch.kind == "batch" else "单包"
        shots = "+".join(name for name, ok in (("数量图", bool(qty_shot)), ("奖励图", bool(reward_shot))) if ok) or "无截图"
        if batch.status == "confirmed":
            self._pack_log(recorded_at, f"已记账：+{batch.quantity} {batch.pack_type}（{kind}，已确认，凭证：{shots}）")
        else:
            self._pack_log(recorded_at, f"待核对：{batch.pack_type}（{kind}）— {batch.reason}（凭证：{shots}）")
        if batch.heirloom:
            self._log_heirloom(recorded_at, batch.status)
        return batch_id

    def _mark_heirloom(self, batch_id, frame, now):
        with storage.pack_transaction(self.conn):
            reward_shot = save_receipt_webp(frame, self.folder)
            if not storage.mark_pack_heirloom(self.conn, batch_id, reward_shot):
                return
            status = storage.get_pack_batch(self.conn, batch_id)["status"]
        self._log_heirloom(now, status)

    def _log_heirloom(self, now, status):
        message = "保底进度已重置" if status == "confirmed" else "确认这批记录后将重置保底进度"
        self._pack_log(now, f"开出传家宝碎片，{message}")
