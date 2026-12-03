"""根据选择页、开箱动画和奖励页的顺序核对开箱批次。"""

import sqlite3
from dataclasses import dataclass, replace

import storage
from pack_vision import UNKNOWN, PackScreenDetector, load_packs_config, save_receipt_webp
from paths import CAPTURES_DIR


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
        self.selected = None
        self.locked = None
        self.last_hold_at = None
        self.hold_count = None
        self.transition = None
        self.result = None
        self._reset_reward()

    def _reset_reward(self):
        self.reward_heirloom = False
        self.heirloom_frame = None

    def interrupt(self, *, defer_save=False):
        """离开或取消开箱选择时清掉读数，已经看到奖励的批次照常保存。"""
        if not defer_save:
            self.flush()
        self._reset_selection()
        self.interval = self.cfg["probe_interval"]

    def finish(self):
        """结束采集时保存已经确认过奖励画面的批次。"""
        self.interrupt()

    def flush(self):
        """交给保存函数，成功后才清掉待保存的批次。"""
        if self.pending is not None:
            pending = self.pending
            self.save(pending.batch, pending.reward_frame, pending.quantity_frame)
            self.pending = None

    def observe(self, screen, at, frame=None):
        """接收画面识别结果和采集时间，有新批次时返回 Batch。"""
        if screen.page == "outside":
            self.interrupt()
            return None
        if self.pending is not None:
            pending = self.pending
            if screen.page == pending.batch.kind:
                if screen.heirloom and not pending.batch.heirloom:
                    pending = replace(pending, batch=replace(pending.batch, heirloom=True))
                if frame is not None and (screen.heirloom or not pending.batch.heirloom or pending.reward_frame is None):
                    pending = replace(pending, reward_frame=frame)
                self.pending = pending
                if at - pending.batch.at >= self.rules["reward_settle"]:
                    self.flush()
            else:
                self.flush()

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
            self.transition = Transition(at, selection, screen.page == "other", self.last_chooser_frame)
            self.selected = self.locked = self.last_chooser_frame = None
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
        if not screen.holding:
            if screen.quantity is None and not screen.selection_changed:
                # 长按到动画之间可能碰上短暂的识别遗漏。
                return
            self.locked = self.last_hold_at = self.hold_count = None
            if screen.quantity is None:
                self.selected = None
                return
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
            return Batch(at, None, UNKNOWN, "开箱前的数量没有稳定读到。", page)
        self.quantity_frame = selected.frame
        valid_size = selected.quantity == 1 if page == "single" else selected.quantity > 1
        if not valid_size:
            return Batch(at, None, selected.pack_type, "结果页与开箱前的读数无法核对。", page)
        if not self.transition.animation_seen:
            return Batch(at, None, selected.pack_type, "画面跳过了开箱过程。", page)
        return Batch(at, selected.quantity, selected.pack_type, "已核对开启数量和奖励画面。", page)


class PackWatcher:
    """实战采集的开箱观察器，和对局记录共用引擎与数据库。"""

    def __init__(self, engine, conn, log, *, folder=None):
        self.detector = PackScreenDetector(engine)
        self.counter = PackCounter(self._save)
        self.conn, self.log = conn, log
        self.folder = CAPTURES_DIR / "packs" if folder is None else folder
        self.saved = 0
        self.receipt_info = None

    @property
    def active(self):
        return self.wait != self.counter.cfg["probe_interval"]

    @property
    def wait(self):
        return self.counter.interval

    def update(self, frame, now, player_name=None, *, tick=None, in_match=False, screen=None, seasons_showing=False):
        if in_match or screen not in (None, "lobby") or seasons_showing:
            if self.active:
                self.counter.interrupt(defer_save=True)
            return
        if screen == "lobby":
            # 大厅由实战采集认定，直接结束开箱选择。
            if self.active or self.counter.pending is not None:
                self.finish(now)
            return
        try:
            detected = self.detector.read(frame)
            if self.counter.observe(detected, now.timestamp() if tick is None else tick, frame) is not None:
                # 奖励稳定后再写，沿用确认这批时认到的账号。
                self.receipt_info = now, player_name
        except (OSError, sqlite3.Error) as err:
            self.log(f"[{now:%H:%M:%S}] 保存开箱记录失败：{err}")

    def finish(self, now):
        try:
            self.counter.finish()
        except (OSError, sqlite3.Error) as err:
            self.log(f"[{now:%H:%M:%S}] 保存开箱记录失败：{err}")

    def _save(self, batch, reward_frame, quantity_frame):
        recorded_at, player_name = self.receipt_info
        with storage.pack_transaction(self.conn):
            qty_shot = save_receipt_webp(quantity_frame, self.folder)
            reward_shot = save_receipt_webp(reward_frame, self.folder)
            storage.insert_pack_batch(self.conn, batch.quantity, batch.pack_type, status=batch.status,
                                      reason=batch.reason, qty_shot=qty_shot, reward_shot=reward_shot,
                                      recorded_at=recorded_at, player_name=player_name, heirloom=batch.heirloom)
        self.saved += 1
        if batch.heirloom:
            message = "保底进度已重置" if batch.status == "confirmed" else "确认这批记录后将重置保底进度"
            self.log(f"[{recorded_at:%H:%M:%S}] 开出传家宝碎片，{message}")
