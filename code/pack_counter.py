"""用内存中的画面读数和时间核对开箱批次，通过回调交付已确认的奖励。"""

from dataclasses import dataclass, replace

import pack_storage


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
    """按奖励页和库存核对开箱批次，强证据连开时允许单帧确认。"""

    def __init__(self, cfg, save=None):
        self.cfg = cfg
        self.unknown_type = cfg["unknown_type"]
        self.rules = self.cfg["counter"]
        self.save = save
        self.pending = None
        self.pending_extra: list[Pending] = []
        self.last_reconciled: Batch | None = None
        self.latched = None
        self.latched_remaining: int | None = None
        self.latched_at: float | None = None
        self.latched_label: str | None = None
        self.latched_icon_type: str | None = None
        self.latched_icon_pity: bool | None = None
        self.latched_icon_ambiguous = False
        self.chain_anchor_confirmed = False
        self._chaining_single = False
        self.generic_pack_labels = {
            "".join(label.split()).upper() for label in cfg.get("generic_pack_labels", ())
        }
        self.interrupt()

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
        self.reward_remaining_candidate = None
        self.reward_remaining_count = 0
        self.reward_remaining_invalid = False
        self.reward_label = None
        self.reward_label_candidate = None
        self.reward_label_count = 0
        self.reward_label_conflict = False
        self.reward_icon_type = None
        self.reward_icon_pity = None
        self.reward_icon_ambiguous = False
        self.reward_icon_candidate = None
        self.reward_icon_count = 0
        self.single_gap = None

    def _clear_latch(self):
        self.latched = None
        self.latched_remaining = None
        self.latched_at = None
        self.latched_label = None
        self.latched_icon_type = None
        self.latched_icon_pity = None
        self.latched_icon_ambiguous = False
        self.chain_anchor_confirmed = False
        self._chaining_single = False

    @property
    def chaining_single(self):
        """是否仍在已确认单包奖励后的连续开箱动画窗口内。"""
        return self._chaining_single

    def _track_remaining(self, remaining, *, reset=False):
        """优先采用连续两帧一致的库存，不让单帧更小值覆盖已有候选。"""
        if reset:
            self.reward_remaining = None
            self.reward_remaining_candidate = None
            self.reward_remaining_count = 0
        if remaining is None:
            return
        if remaining == self.reward_remaining_candidate:
            self.reward_remaining_count += 1
        else:
            self.reward_remaining_candidate = remaining
            self.reward_remaining_count = 1
        if self.reward_remaining is None or self.reward_remaining_count >= 2:
            self.reward_remaining = remaining

    @staticmethod
    def _same_pack_pool(left, right):
        return bool(left and right and pack_storage.pack_pool_key(left) == pack_storage.pack_pool_key(right))

    def _known_label(self, label):
        if not label or "".join(label.split()).upper() in self.generic_pack_labels:
            return None
        return pack_storage.match_pack_label(label)

    @staticmethod
    def _valid_icon(name, pity, ambiguous):
        return bool(not ambiguous and name and type(pity) is bool and pack_storage.is_spark_pack(name) is pity)

    def _pool_changed(self, label, icon_type, icon_pity):
        if self.latched_label and label and not self._same_pack_pool(self.latched_label, label):
            return True
        return bool(self.latched_icon_type and icon_type and (
            self.latched_icon_type != icon_type or self.latched_icon_pity is not icon_pity))

    def _same_single_pool(self):
        """泛称相同不能证明同池。主题与精通图标也不能区分具体包。"""
        if self.latched_icon_ambiguous or self.reward_icon_ambiguous:
            return False
        if self._known_label(self.latched_label) and self._known_label(self.reward_label):
            return self._same_pack_pool(self.latched_label, self.reward_label)
        return (self.latched_icon_type == self.reward_icon_type
                and self.latched_icon_pity is self.reward_icon_pity
                and self.latched_icon_type not in (pack_storage.THEME, pack_storage.MASTERY)
                and self._valid_icon(self.reward_icon_type, self.reward_icon_pity, self.reward_icon_ambiguous))

    def _single_elapsed(self, at):
        if self.latched_at is not None:
            return max(0.0, at - self.latched_at)
        return max(0.0, self.single_gap or 0.0)

    def _single_max_drop(self, at):
        elapsed = self._single_elapsed(at)
        minimum = self.rules.get("single_min_anim_sec", 5.5)
        return max(1, int((elapsed + 1.5) // minimum))

    def _return_remaining_valid(self, screen, at):
        if self.latched_remaining is None or screen.remaining is None:
            return True
        if self._pool_changed(screen.single_label, screen.icon_pack_type, screen.icon_pity):
            return True
        drop = self.latched_remaining - screen.remaining
        return drop <= self._single_max_drop(at)

    def _clear_pack_type(self, screen):
        label = screen.pack_type
        generic = "".join(label.split()).upper() in self.generic_pack_labels
        if (label == self.unknown_type or generic) and self._valid_icon(
                screen.icon_pack_type, screen.icon_pity, screen.icon_ambiguous):
            return screen.icon_pack_type
        return self.unknown_type if generic else label

    def _track_icon(self, screen):
        prior_pity = self.latched_icon_pity if self.latched == "single" and self.single_gap is None else None
        if prior_pity is None:
            prior_pity = self.reward_icon_pity
        # 非保底图标可能由多个活动共用，没有唯一展示名仍能否定保底属性。
        if (screen.icon_ambiguous or (prior_pity is not None and screen.icon_pity is not None
                                      and screen.icon_pity is not prior_pity)):
            self.reward_icon_ambiguous = True
            self.reward_icon_type = None
            self.reward_icon_pity = None
            self.reward_icon_count = 0
            return
        if not screen.icon_pack_type or self.reward_icon_ambiguous:
            self.reward_icon_count = 0
            return
        candidate = (screen.icon_pack_type, screen.icon_pity)
        if candidate != self.reward_icon_candidate:
            self.reward_icon_candidate = candidate
            self.reward_icon_count = 1
        else:
            self.reward_icon_count += 1
        if self.reward_icon_count >= 2:
            self.reward_icon_type, self.reward_icon_pity = candidate

    def _update_latched_single(self, screen):
        """同页补读。明确文字优先，图标冲突持续到切页。"""
        if self._known_label(screen.single_label):
            self.latched_label = screen.single_label
            self.latched_icon_type = self.latched_icon_pity = None
        elif not self._known_label(self.latched_label):
            self._track_single(screen)
            if self.latched_label is None and self.reward_label is not None:
                self.latched_label = self.reward_label
            if self.reward_icon_ambiguous:
                self.latched_icon_ambiguous = True
                self.latched_icon_type = self.latched_icon_pity = None
            elif not self.latched_icon_ambiguous and self.reward_icon_type is not None:
                self.latched_icon_type = self.reward_icon_type
                self.latched_icon_pity = self.reward_icon_pity

    def _track_single(self, screen):
        """连续两帧同名才确认箱名，库存只在同一个候选箱名内合并。"""
        self._track_icon(screen)
        label = screen.single_label
        if label is None:
            self.reward_label_count = 0
            self._track_remaining(screen.remaining)
            return
        if label != self.reward_label_candidate:
            if self.reward_label_candidate is not None:
                self.reward_label_conflict = True
                self._track_remaining(screen.remaining, reset=True)
            else:
                self._track_remaining(screen.remaining)
            self.reward_label_candidate = label
            self.reward_label_count = 1
        else:
            self._track_remaining(screen.remaining)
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

    def interrupt(self, *, defer_save=False):
        """离开或取消开箱选择时清掉读数，已经看到奖励的批次照常保存。"""
        self._reset_selection()
        self._clear_latch()
        self.interval = self.cfg["probe_interval"]
        if not defer_save:
            self.flush()

    def finish(self):
        """结束采集时保存已经确认过奖励画面的批次。"""
        self.interrupt()

    def flush(self):
        """交给保存函数，成功后才清掉待保存的批次。"""
        while self.pending_extra:
            extra = self.pending_extra[0]
            self.save(extra.batch, extra.reward_frame, extra.quantity_frame)
            self.pending_extra.pop(0)
        if self.pending is not None:
            pending = self.pending
            batch_id = self.save(pending.batch, pending.reward_frame, pending.quantity_frame)
            self.pending = None
            if self.result is not None and not pending.batch.heirloom:
                self.saved_batch_id = batch_id

    def observe(self, screen, at, frame=None, *, mark_heirloom=None):
        """接收画面识别结果和采集时间，有新批次时返回 Batch。"""
        self.last_reconciled = None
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
        self._chaining_single = (
            self.latched == "single"
            and self.latched_remaining != 0
            and self.reward_left_at is not None
            and at - self.reward_left_at <= self.rules.get("single_chain_window", 28.0)
        )
        if screen.page == "chooser":
            self.interval = self.cfg["chooser_interval"]
        elif (active or self._chaining_single or screen.page == "batch"
              or screen.page == "single" and self.latched_remaining != 0):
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
                self._clear_latch()
                self.chooser = True
            if frame is not None:
                self.last_chooser_frame = frame
            clear_type = self._clear_pack_type(screen)
            if clear_type != self.unknown_type:
                self.last_chooser_type = clear_type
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
                if self.latched_remaining is None:
                    self.latched_remaining = screen.remaining
                elif screen.remaining == self.latched_remaining - 1:
                    self.latched_remaining = screen.remaining
                self.latched_at = at
                self._update_latched_single(screen)
            return None
        if screen.page == "single":
            if self.single_gap is not None and not self._return_remaining_valid(screen, at):
                self.reward_remaining_invalid = True
                screen = replace(screen, remaining=None)
            elif screen.remaining is not None:
                self.reward_remaining_invalid = False
            self._track_single(screen)
        if screen.page in ("batch", "single"):
            self.reward_heirloom = self.reward_heirloom or screen.heirloom
            if screen.heirloom and frame is not None:
                self.heirloom_frame = frame
        if not same_reward and self._fast_single(screen, at):
            return Batch(
                at, 1, pack_storage.pack_group(screen.single_label),
                "已按连续单包强证据快速核对。", "single", heirloom=screen.heirloom,
            )
        if not same_reward or at - previous[1] > self.rules["result_gap"]:
            return None
        if self.single_gap is not None and self._wait_for_single_label():
            return None
        if self.single_gap is not None and not self._next_single():
            if self.latched_label is None and self.reward_label is not None:
                self.latched_label = self.reward_label
            if self.reward_remaining_invalid:
                return None
            self._reset_reward()
            return None
        if screen.page == "single" and self.single_gap is not None:
            # 上一页按钮描述这次打开的包，先核对当前包和漏记数量，再切换锁存页。
            batch = self._completed(
                screen.page, at, chained_label=self.latched_label, chained_icon_type=self.latched_icon_type,
                chained_icon_pity=self.latched_icon_pity, chained_icon_ambiguous=self.latched_icon_ambiguous,
            )
            self._reconcile_single(at)
        else:
            batch = self._completed(screen.page, at)
        self.latched = screen.page
        self.latched_remaining = self.reward_remaining
        self.latched_at = at
        self.latched_label = self.reward_label
        self.latched_icon_type = self.reward_icon_type
        self.latched_icon_pity = self.reward_icon_pity
        self.latched_icon_ambiguous = self.reward_icon_ambiguous
        self.chain_anchor_confirmed = screen.page == "single" and self.latched_remaining is not None
        self.transition = None
        return replace(batch, heirloom=self.reward_heirloom)

    def _fast_single(self, screen, at):
        if not (self.latched == "single" and self.chain_anchor_confirmed and self.single_gap is not None
                and self.single_gap >= self.rules.get("single_fast_confirm_min_gap", 4.5)
                and self.latched_label and screen.single_label and not self.reward_label_conflict
                and self._same_pack_pool(self.latched_label, screen.single_label)
                and pack_storage.is_spark_pack(screen.single_label)
                and self.latched_remaining is not None and screen.remaining is not None
                and screen.remaining >= 0 and screen.remaining == self.latched_remaining - 1):
            return False
        self.latched_remaining = screen.remaining
        self.latched_label = screen.single_label
        self.latched_icon_type = self.latched_icon_pity = None
        self.latched_icon_ambiguous = False
        self.latched_at = at
        self.chain_anchor_confirmed = True
        self.single_gap = None
        return True

    def _chained_type(self, label, icon_type, icon_pity, icon_ambiguous):
        if self._known_label(label):
            return pack_storage.pack_group(label)
        if self._valid_icon(icon_type, icon_pity, icon_ambiguous):
            return icon_type
        return None

    def _reconcile_single(self, at):
        previous, current = self.latched_remaining, self.reward_remaining
        if not self.chain_anchor_confirmed or previous is None or current is None:
            return
        drop = previous - current
        elapsed = self._single_elapsed(at)
        if not 2 <= drop <= self._single_max_drop(at) or elapsed > self.rules.get("single_max_reconcile_gap", 60.0):
            return
        if self._pool_changed(self.reward_label, self.reward_icon_type, self.reward_icon_pity):
            return
        pack_type = self._chained_type(self.latched_label, self.latched_icon_type,
                                       self.latched_icon_pity, self.latched_icon_ambiguous)
        step = self.rules.get("single_max_reconcile_step_sec", 11.5)
        strong = (
            drop <= self.rules.get("single_max_reconcile_drop", 6)
            and elapsed <= drop * step
            and pack_type is not None and self._same_single_pool()
            and self.reward_remaining_count >= 2
        )
        if strong:
            reason = (
                f"快速连开按库存核账补齐（{previous}→{current}，其中 {drop - 1} 包未完整抓到奖励页，"
                "请留意是否出过传家宝）。"
            )
        else:
            pack_type = pack_type or self.unknown_type
            reason = (
                f"库存从 {previous} 降至 {current}，中间可能漏记 {drop - 1} 包，"
                "请核对数量、箱型及是否出过传家宝。"
            )
        batch = Batch(at, drop - 1, pack_type, reason, "single", pending=not strong)
        self.last_reconciled = batch
        if self.save is not None:
            self.pending_extra.append(Pending(batch, None, None))

    def _next_single(self):
        if self.reward_remaining_invalid:
            return False
        rearm_gap = self.rules.get("single_rearm_gap", 3.0)
        if self._pool_changed(self.reward_label, self.reward_icon_type, self.reward_icon_pity):
            # 开完一种包后按钮会自动切到下一种包（如 1 史诗级组合包 -> 22 APEX 组合包），
            # 即使都属于主题包，也不能跨库存池比较剩余数，改按动画时长放行。
            return self.single_gap >= rearm_gap
        if self.latched_remaining is not None and self.reward_remaining is not None:
            return self.reward_remaining < self.latched_remaining
        return self.single_gap >= rearm_gap

    def _fresh(self, at):
        return self.selected is not None and at - self.selected.at <= self.rules["number_freshness"]

    def _choose(self, screen, at, frame):
        pack_type = self._clear_pack_type(screen)
        prior = self.locked or self.selected
        type_changed = (
            prior is not None
            and pack_type != self.unknown_type
            and prior.pack_type != self.unknown_type
            and pack_type != prior.pack_type
        )
        if screen.selection_changed or type_changed:
            self.selected = self.locked = self.last_hold_at = self.hold_count = None
        if not screen.holding:
            if screen.quantity is None:
                # 选择和长按之间可能碰上短暂的识别遗漏。
                return
            self.locked = self.last_hold_at = self.hold_count = None
            if pack_type == self.unknown_type and self._fresh(at):
                pack_type = self.selected.pack_type
            self.selected = Selection(screen.quantity, pack_type, at, frame)
            return

        fresh_hold = self.last_hold_at is not None and at - self.last_hold_at <= self.rules["number_freshness"]
        if not fresh_hold:
            self.locked = self.hold_count = None
        self.last_hold_at = at
        selected = self.selected if self._fresh(at) else None
        prior = self.locked or selected
        pack_type = pack_type if pack_type != self.unknown_type or prior is None else prior.pack_type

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

    def _completed(self, page, at, *, chained_label=None, chained_icon_type=None,
                   chained_icon_pity=None, chained_icon_ambiguous=False):
        self.quantity_frame = None
        if self.transition is None:
            if page == "single":
                pack_type = self._chained_type(chained_label, chained_icon_type, chained_icon_pity, chained_icon_ambiguous)
                if pack_type:
                    source = "按钮" if self._known_label(chained_label) else "按钮图标"
                    return Batch(at, 1, pack_type, f"已按上一页连开{source}核对箱型。", page)
                return Batch(at, 1, self.unknown_type, "只看到单包奖励，缺少开箱前的箱型。", page, pending=True)
            return Batch(at, None, self.unknown_type, "只看到奖励，缺少开箱前的数量。", page, pending=True)
        selected = self.transition.selection
        if selected is None:
            self.quantity_frame = self.transition.fallback_frame
            return Batch(at, None, self.transition.fallback_type, "开箱前的数量没有稳定读到。", page, pending=True)
        self.quantity_frame = selected.frame
        pack_type = selected.pack_type if selected.pack_type != self.unknown_type else self.transition.fallback_type
        valid_size = selected.quantity == 1 if page == "single" else selected.quantity > 1
        if not valid_size:
            return Batch(at, None, pack_type, "结果页与开箱前的读数无法核对。", page, pending=True)
        if not self.transition.animation_seen:
            return Batch(at, None, pack_type, "画面跳过了开箱过程。", page, pending=True)
        if pack_type == self.unknown_type:
            return Batch(at, selected.quantity, self.unknown_type, "已核对开启数量，但未识别出箱型，请核对箱型。",
                         page, pending=True)
        return Batch(at, selected.quantity, pack_type, "已核对开启数量和奖励画面。", page)
