"""用内存中的画面读数和时间核对开箱批次，通过回调交付已确认的奖励。"""

from dataclasses import dataclass, replace


def _min_remaining(previous, current):
    if previous is None:
        return current
    return previous if current is None else min(previous, current)


@dataclass(frozen=True)
class Batch:
    at: float
    quantity: int | None
    pack_type: str
    reason: str
    kind: str
    heirloom: bool = False
    pending: bool = False

    @property
    def status(self):
        return "pending" if self.pending or self.quantity is None else "confirmed"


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
    fallback_frame: object
    fallback_type: str


class PackCounter:
    """每次观察一张已识别的截图，连续两次看到同一奖励页才生成一批。"""

    def __init__(self, cfg, save=None):
        self.cfg = cfg
        self.unknown_type = cfg["unknown_type"]
        self.rules = self.cfg["counter"]
        self.save = save
        self.pending = None
        self.interrupt(clear_latch=True)

    def _reset_latch(self):
        self.latched = None
        self.latched_remaining: int | None = None
        self.latched_label: str | None = None

    def _reset_selection(self):
        self.chooser = False
        self.quantity_frame = None
        self.last_chooser_frame = None
        self.last_chooser_type = self.unknown_type
        self.selected = None
        self.locked = None
        self.last_hold_at = None
        self.hold_count = None
        self.transition = None
        self.reward_left_at: float | None = None
        self._leave_reward()
        self._reset_reward()

    def _leave_reward(self):
        # latched 继续用于奖励页去重，只有连续的同一奖励页才能补记碎片。
        self.result = None
        self.saved_batch_id = None

    def _reset_reward(self):
        self.reward_heirloom = False
        self.heirloom_frame = None
        self.reward_remaining = None
        self.reward_label = None
        self.reward_label_candidate = None
        self.reward_label_count = 0
        self.reward_label_conflict = False
        self.single_gap = None

    def _track_single(self, screen):
        """连续两帧同名才确认箱名，库存只在同一个候选箱名内合并。"""
        label = screen.single_label
        if label is None:
            self.reward_label_count = 0
            self.reward_remaining = _min_remaining(self.reward_remaining, screen.remaining)
            return
        if label != self.reward_label_candidate:
            if self.reward_label_candidate is not None:
                self.reward_label_conflict = True
                self.reward_remaining = screen.remaining
            else:
                self.reward_remaining = _min_remaining(self.reward_remaining, screen.remaining)
            self.reward_label_candidate = label
            self.reward_label_count = 1
        else:
            self.reward_remaining = _min_remaining(self.reward_remaining, screen.remaining)
            self.reward_label_count += 1
        if self.reward_label_count >= 2:
            self.reward_label = label

    def _wait_for_single_label(self):
        if self.reward_label is not None:
            return False
        if self.reward_label_conflict:
            return True
        rearm_gap = self.rules.get("single_rearm_gap", 3.0)
        return (
            self.latched_label is not None
            and self.single_gap >= rearm_gap
            and self.latched_remaining is not None
            and self.reward_remaining is not None
            and self.reward_remaining > self.latched_remaining
        )

    def interrupt(self, *, defer_save=False, clear_latch=False):
        """离开或取消开箱选择时清掉读数，已经看到奖励的批次照常保存。"""
        self._reset_selection()
        if clear_latch:
            # 仅在确认会话结束时清零锁存 避免单帧 outside 或短暂切屏抖动导致同页重复记账
            self._reset_latch()
        self.interval = self.cfg["probe_interval"]
        if not defer_save:
            self.flush()

    def finish(self):
        """结束采集时保存已经确认过奖励画面的批次。"""
        self.interrupt(clear_latch=True)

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
        elif active or screen.page in ("single", "batch") or self._awaiting_next_single(at):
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
                self._reset_latch()
                self.chooser = True
            if frame is not None:
                self.last_chooser_frame = frame
            if screen.pack_type != self.unknown_type:
                self.last_chooser_type = screen.pack_type
            self._choose(screen, at, frame)
            return None
        if self.chooser:
            self.chooser = False
            selection = None
            if self.last_hold_at is not None and at - self.last_hold_at <= self.rules["number_freshness"]:
                selection = self.locked
            elif self._fresh(at) and self.selected.quantity == 1:
                # 单包奖励页可以核对刚读到的一个包。
                selection = self.selected
            self.transition = Transition(at, selection, screen.page == "other",
                                         self.last_chooser_frame, self.last_chooser_type)
            self.selected = self.locked = self.last_chooser_frame = None
            self.last_chooser_type = self.unknown_type
        if screen.page == "other":
            if self.latched == "single" and self.reward_left_at is None:
                self.reward_left_at = at
            self.result = None
            self._reset_reward()
            return None
        previous, self.result = self.result, (screen.page, at)
        same_reward = previous is not None and previous[0] == screen.page
        if not same_reward:
            self._reset_reward()
            if screen.page == "single" and self.reward_left_at is not None:
                self.single_gap = at - self.reward_left_at
        self.reward_left_at = None
        if self.latched == screen.page and self.single_gap is None:
            if screen.page == "single":
                self.latched_remaining = _min_remaining(self.latched_remaining, screen.remaining)
                if self.latched_label is None:
                    self._track_single(screen)
                    if self.reward_label is not None:
                        self.latched_label = self.reward_label
            return None
        if screen.page == "single":
            self._track_single(screen)
        if screen.page in ("batch", "single"):
            self.reward_heirloom = self.reward_heirloom or screen.heirloom
            if screen.heirloom and frame is not None:
                self.heirloom_frame = frame
        if not same_reward or at - previous[1] > self.rules["result_gap"]:
            return None
        if self.single_gap is not None and self._wait_for_single_label():
            return None
        if self.single_gap is not None and not self._next_single():
            self.latched_remaining = _min_remaining(self.latched_remaining, self.reward_remaining)
            if self.latched_label is None and self.reward_label is not None:
                self.latched_label = self.reward_label
            self._reset_reward()
            return None
        self.latched = screen.page
        self.latched_remaining = self.reward_remaining
        self.latched_label = self.reward_label
        batch = replace(self._completed(screen.page, at), heirloom=self.reward_heirloom)
        self.transition = None
        return batch

    def _awaiting_next_single(self, at):
        # 单包奖励页上能直接点下一包：动画期间照样快看，下一包的奖励页停得短也不漏
        return self.reward_left_at is not None and at - self.reward_left_at <= self.rules["match_window"]

    def _next_single(self):
        rearm_gap = self.rules.get("single_rearm_gap", 3.0)
        label_changed = (
            self.latched_label is not None
            and self.reward_label is not None
            and self.reward_label != self.latched_label
        )
        if label_changed:
            # 开完一种包后按钮会自动切到下一种包（如 1 史诗级组合包 -> 22 APEX 组合包），
            # 不能再拿跨箱型的剩余数比较大小，改按动画时长放行。
            return self.single_gap >= rearm_gap
        if self.latched_remaining is not None and self.reward_remaining is not None:
            return self.reward_remaining < self.latched_remaining
        return self.single_gap >= rearm_gap

    def _fresh(self, at):
        return self.selected is not None and at - self.selected.at <= self.rules["number_freshness"]

    def _choose(self, screen, at, frame):
        prior = self.locked or self.selected
        type_changed = (
            prior is not None
            and screen.pack_type != self.unknown_type
            and prior.pack_type != self.unknown_type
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
            if pack_type == self.unknown_type and self._fresh(at) and screen.quantity == self.selected.quantity:
                pack_type = self.selected.pack_type
            self.selected = Selection(screen.quantity, pack_type, at, frame)
            return

        fresh_hold = self.last_hold_at is not None and at - self.last_hold_at <= self.rules["number_freshness"]
        if not fresh_hold:
            self.locked = self.hold_count = None
        self.last_hold_at = at
        selected = self.selected if self._fresh(at) else None
        prior = self.locked or selected
        pack_type = screen.pack_type if screen.pack_type != self.unknown_type or prior is None else prior.pack_type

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
            if page == "single":
                return Batch(at, 1, self.unknown_type, "只看到单包奖励，缺少开箱前的箱型。", page, pending=True)
            return Batch(at, None, self.unknown_type, "只看到奖励，缺少开箱前的数量。", page, pending=True)
        selected = self.transition.selection
        if selected is None:
            self.quantity_frame = self.transition.fallback_frame
            return Batch(at, None, self.transition.fallback_type, "开箱前的数量没有稳定读到。", page, pending=True)
        self.quantity_frame = selected.frame
        valid_size = selected.quantity == 1 if page == "single" else selected.quantity > 1
        if not valid_size:
            return Batch(at, None, selected.pack_type, "结果页与开箱前的读数无法核对。", page, pending=True)
        if not self.transition.animation_seen:
            return Batch(at, None, selected.pack_type, "画面跳过了开箱过程。", page, pending=True)
        return Batch(at, selected.quantity, selected.pack_type, "已核对开启数量和奖励画面。", page)
