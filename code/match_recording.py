"""录像接进记录程序（live_collect）：看设置开没开，一局开始开录，记事件，一局结束在后台拼成 MP4（见 docs/录像.md）。

记录程序每截一张调用一次 update(画面, in_match, 时刻)，停止记录时调用 close()。
设置（settings.json）的 recording_enabled 默认关：只在可能是新的一局开始时看一眼，关着时什么都不做，记录程序和以前一样。
- 开始：看到开局画面，或第一次看到自己的界面（Evo 中途才打开、开局画面没认出来的也录上；靶场没有开局画面，也先录着）
- 靶场不留（2026-11-30 用户定的，玩家反馈"不要录靶场"）：这一段既没看到开局画面、也没看到结算画面（和战绩一样的规则，
  见 in_match._hand_over）就当作靶场，录完不拼 MP4、直接删掉（用 OBS 录的连 OBS 那边的文件一起删）。
  靶场里直接排进了一局（没回大厅，看到开局画面）：靶场那段到此为止（删掉），这一局重新开录
- 事件（.json 的 events，时刻是 MP4 里的位置）：倒地 knocked、被扶起 revived、成盒 dead、被复活 respawned、冠军 champion
  看的是 InMatchWatcher 记下的状态（in_match.py）；击倒对手 knock 看画面中间那一行的"击倒"（hud.knock，只比外观，
  录像开着时才看）：rearm_seconds 没看到才算下一次，还在显示时左右挪了 moved 以上（换了名字）也算。"击倒"左边有
  "助攻，"的是助攻击倒 assist_knock（hud.knock_assist；2026-11-21 分开标，以前都算成击倒）
- 右上角每变一次记一个时刻（.json 的 hud_changes）
- 击杀 kill、助攻 assist（.json 里还带 kills / assists = 这一下之后的数、count = 一下多了几个；助攻 2026-11-20 加的）：
  和 Evo 一贯的"对局中只存、赛后才读"一样。对局中右上角击杀 / 助攻那一行里击杀数、助攻数那两格（hud.kp_cells：先找骷髅、
  握手图标）有一格变了，存下这一行（hud.kp_snip）和时刻（只比外观）；回到大厅后每截一张读几块（hud.read_kp，用识别引擎），
  比前一块大就是一次（count_events：读错的不标），写进那一局的 .json。停止记录时还没读完的一次读完。
  不解码录像，时刻精确到截图的间隔（0.3 秒）
- 混合模式个人击杀栏：进入终局等待结算时分批读数，首次写 .json 就带上已确认的击杀。录像拼好后补读最后几帧。
- 停：普通对局保留原有尾巴。混合模式先等记分板和总结页，总结数字稳定后停；回大厅或进下一局时直接收尾。
  拼 MP4 在后台线程里做，不耽误读结算画面。
- 录制模式"只录高光"（highlights.py，2026-11-21）：照样录整局；击杀、助攻读完（没有要读的就是 MP4 拼好）以后在后台
  切出高光、删掉整局（一个勾了的事件都没有、切不成：整局留着）。和画质一样，每局开录时读设置
- 设置里录不了（找不到 ffmpeg、没有硬件编码器、抓不到画面）：日志里说一次，每局开始时再试
- 录制策略"OBS"（obs_control.py，2026-11-29）：用玩家自己的 OBS 录（obs_control.ObsRecording，用法和内置 OBS 的
  一样，事件照样记）。记录程序一开始（看到 Apex 启动）OBS 没开着就帮玩家打开（缩在托盘里），开局时就准备好了
- 录制策略"Evo"用 Evo 带的精简 OBS 录（obs_engine.py，2026-11-30 用户定的；以前 Evo 自己用 ffmpeg 抓画面、编码）：
  obs_engine.EmbeddedRecording，用法一样。记录程序一开始在后台先探一遍这台电脑的 OBS 能用哪些编码器；
  第一次开录前在后台把上次 Evo 崩了时 OBS 录到一半的文件转成 MP4（obs_engine.recover_leftovers）
"""

import json
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import app_settings
import game_detect
import game_lang
import highlights
import layout
import mixtape_recording
import obs_control
import obs_engine
import recorder
from control_killfeed import ControlKillFeed
from in_match import END_SCREENS, STATE_ALIVE, STATE_DEAD, STATE_KNOCKED
from paths import DATA_DIR

SETTING = "recording_enabled"
DEFAULT_LIMIT_GB = 30
POLL_SECONDS = 1.0  # 多久看一次 ffmpeg 还在不在录
BANNER = object()  # 在开局画面试过开录、还不知道是哪一局（见 _new_match）
TRANSITIONS = {  # (之前的状态, 现在的状态) → 事件
    (STATE_ALIVE, STATE_KNOCKED): "knocked",
    (STATE_KNOCKED, STATE_ALIVE): "revived",
    (STATE_ALIVE, STATE_DEAD): "dead",
    (STATE_KNOCKED, STATE_DEAD): "dead",
    (STATE_DEAD, STATE_ALIVE): "respawned",
    (STATE_DEAD, STATE_KNOCKED): "respawned",
}


def options_from(settings, rules=None):
    """设置 → recorder.Options（没设过的、配置里已经没有的那一档用默认，见 recorder.options_from）。"""
    return recorder.options_from(settings, rules)


COUNTERS = {"kills": ("kill", "击杀"), "assists": ("assist", "助攻")}  # 右上角的哪一项 → (事件, 显示名)


def count_events(values, max_jump=5, baseline=0):
    """[(时刻, 击杀数或助攻数或 None)]（按时间排好）→ [(时刻, 这一下之后的数, 多了几个)]。这两个数只会变多：
    读不出的跳过；比前一个大才算一次；一下子多出 max_jump 以上、或者紧接着的下一块读到的比它小，当作这一块读错了，
    不标（原则 4：宁可少标，不标错）。"""
    known = [(t, k) for t, k in values if k is not None]
    out = []
    prev = (known[0][1] if known else 0) if baseline is None else baseline
    for i, (t, k) in enumerate(known):
        if k <= prev or k - prev > max_jump:
            continue
        if i + 1 < len(known) and known[i + 1][1] < k:
            continue
        out.append((t, k, k - prev))
        prev = k
    return out


kill_events = count_events  # 以前的名字


def add_events(video, events):
    """往录像旁边的 .json 里加事件（时刻是从开始录算起的秒数，换成 MP4 里的位置），按时间排好。成功返回 True。"""
    sidecar = Path(video).with_suffix(".json")
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    first = meta.get("first_frame") or 0
    added = [{**e, "t": round(e["t"] - first, 3)} for e in events]
    if (meta.get("obs") or {}).get("stopped_early") and meta.get("duration"):  # OBS 中途被停了：文件只到那一刻，后面的不要
        added = [e for e in added if e["t"] <= meta["duration"]]
        if not added:
            return False
    meta["events"] = sorted(meta.get("events", []) + added, key=lambda e: e["t"])
    sidecar.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def apex_pid():
    for pid, name in game_detect.processes():
        if name in game_detect.GAME_PROCESSES:
            return pid
    return None


class MatchRecorder:
    """settings()：读设置（字典）；clock：time.monotonic（测试换）；
    obs_factory：录制策略是 OBS 时建 obs_control.ObsRecording；obs：找 OBS、看开没开、打开它（obs_control，测试换成假的）；
    factory：录制策略"Evo"时建的（内置 OBS 录：obs_engine.EmbeddedRecording）；engine：探编码器、收拾上次没录完的（obs_engine）。"""

    def __init__(self, log, settings=app_settings.load, data_dir=DATA_DIR, factory=obs_engine.EmbeddedRecording,
                 clock=time.monotonic, find_pid=apex_pid, obs_factory=obs_control.ObsRecording, obs=obs_control,
                 engine=obs_engine):
        self.log, self.settings, self.data_dir = log, settings, Path(data_dir)
        self.factory, self.clock, self.find_pid = factory, clock, find_pid
        self.obs_factory, self.obs = obs_factory, obs
        self.engine = engine
        self.rec = None
        self.rules = None
        self.covered = None  # 已经录过（或正在录）的那一局：InMatchWatcher.started，或开局画面的 "start"
        self.state = None
        self.top = None  # 右上角最近一块（看它变没变）
        self.stop_at = None  # 见过终局提示后等待结算的最晚时刻
        self.board_until = None  # 看见赛后记分板后，等玩家手动切总结页的时限
        self.summary_until = None
        self.result_since = None  # 最终数据页连续显示了多久
        self.result_numbers = None
        self.next_poll = 0.0
        self.said = set()  # 日志里已经说过的"录不了"的原因（每种说一次）
        self.workers = []  # 后台拼 MP4 的线程
        self.legend_name = None
        self.recovered = False  # 上次没拼完的已经拼过了（每次记录只做一次）
        self.kp_snips, self.kp_last = [], {}  # 这一局击杀 / 助攻那一行变了的时候存下的 (时刻, 小块)；{项: 上一块存下时那一格的白字}
        self.pending = []  # 录完了、还没读击杀数的几局（回到大厅后读，见 _read_kills）
        self.hud = None  # 读击杀数用（InMatchWatcher 的 hud，停止记录时还要用）
        self.mixture = None
        self.capture_stopped = None
        self.deferred_banner = False
        self.deferred_opening = None
        self.previous_start = None  # 混合横幅已开录时，战绩观察器可能还留着上一局
        self.opening_latched = False  # 同一张横幅连续几帧，只处理一次
        self.keep_only = None  # 这一局的录制模式是"只录高光"时：勾了哪些事件、前后几秒（highlights.choices）
        self.genuine = False  # 正在录的这一段看到过开局画面或结算画面（是正式的一局）；都没看到的多半是靶场，录完不留
        settings = self.settings()
        self.opening_enabled = settings.get(SETTING, False)
        self.next_opening_settings = self.clock() + game_lang.CHECK_SECONDS
        if settings.get(SETTING, False) and obs_control.strategy(settings) == "obs":
            self._ensure_obs(settings)  # 记录程序是看到 Apex 启动才开的：这时打开 OBS，开局时就准备好了
        elif settings.get(SETTING, False):  # 内置 OBS：先探编码器（约 1–6 秒），开局时就不用等
            threading.Thread(target=self.engine.warm_up, kwargs={"log": self.log}, name="内置 OBS 探编码器",
                             daemon=True).start()

    # ---------- 记录程序调用的 ----------

    @property
    def waiting_for_results(self):
        return self.rec is not None and self.stop_at is not None

    @property
    def mixtape_active(self):
        return self.rec is not None and self.mix_mode is not None

    def opening_mode(self, frame, hud):
        """只由开局探测调用，录像关闭时无需准备混合模式的参照图。"""
        if getattr(hud, "lang", game_lang.DEFAULT) != game_lang.DEFAULT or self.opening_latched:
            return None
        tick = self.clock()
        if tick >= self.next_opening_settings:
            self.opening_enabled = self.settings().get(SETTING, False)
            self.next_opening_settings = tick + game_lang.CHECK_SECONDS
        if not self.opening_enabled:
            return None
        self._prepare_mixture()
        return self.mixture.opening(frame, hud) if self.mixture is not None else None

    def update(self, screen, in_match, frame=None, can_read=False, opening=None, match_mode=None):
        """can_read 为真时，总结已读完，可以趁玩家还在结算页补读录像计数。"""
        tick = self.clock()
        self.hud = in_match.hud
        if screen == "lobby" or screen in END_SCREENS or in_match.own_view:
            self.opening_latched = False
        if opening and self.opening_latched:
            opening = None
        if opening:
            self.opening_latched = True
            screen = "match_start"  # 只用于录像，战绩统计继续用原来的画面分类
        if self.rec is not None:
            if screen == "match_start" and (opening or not self.genuine or self.waiting_for_results
                                             or self.mix_mode is not None and self.covered is not BANNER):
                self._finish()
                self.covered = None
            else:
                self.genuine = self.genuine or in_match.saw_start or screen in END_SCREENS
        if self.rec is None:
            if self.capture_stopped is not None and not self.capture_stopped.is_set():
                if screen == "match_start":
                    self.deferred_banner = True
                    self.deferred_opening = opening or self.deferred_opening
                elif screen == "lobby" or screen in END_SCREENS:
                    self.deferred_banner, self.deferred_opening = False, None
                return
            if self.pending and (screen == "lobby" or
                                 can_read and screen in END_SCREENS and self.pending[0]["mix_counter"]):
                self._read_kills(self.rules["kills"]["reads_per_frame"])
            deferred = self.deferred_banner and screen != "lobby" and screen not in END_SCREENS
            if deferred and opening is None:
                opening = self.deferred_opening
            self.deferred_banner, self.deferred_opening = False, None
            new_match = self.covered is not BANNER if opening else self._new_match(screen, in_match)
            if deferred or new_match:
                self._start(in_match, mixtape_banner=opening is not None)
                if self.rec is not None and (opening or deferred):
                    self.genuine = True
                    if opening:
                        title, self.mix_mode = opening
                        self.log(f"录像：开局横幅认出{title}")
            return
        has_image = isinstance(frame, np.ndarray)
        previous_match = self.previous_start is not None and in_match.started == self.previous_start
        if not previous_match:
            self.previous_start = None
        standard = self.mix_mode is None and match_mode in ("ranked", "pubs", "wildcard")
        if has_image and self.mixture and screen is None and not self.waiting_for_results and not standard:
            self._watch_mixtape(frame, in_match, tick)
        if not previous_match:
            self._follow(screen, in_match, frame)
        if frame is not None and screen is None and self.mix_mode is None:
            self._watch_knock_frame(frame, tick)
        finished = self._results_finished(screen, in_match.done and not previous_match, tick,
                                          frame if has_image else None)
        if self.waiting_for_results and self.mix_mode == "counter" and screen != "lobby" and can_read:
            self._read_counter_snips(self.mix_snips, self.mix_values, self.mixture.cfg["postgame_reads_per_frame"], True)
        if finished:
            if self.mix_mode is not None:
                self.covered = in_match.started
                self.opening_latched = False
            self._finish()
            return
        if tick >= self.next_poll:
            self.next_poll = tick + POLL_SECONDS
            self.rec.poll()

    def close(self, wait=300):
        """停止记录时：还在录的这一局拼完；等后台拼 MP4 的线程做完（最多 wait 秒）。"""
        if self.rec is not None:
            self._finish()
        for worker in self.workers:
            worker.join(wait)
        while self.pending and self.hud is not None:  # 还没读的击杀那一行：现在读完（之后就没有截图了）
            before = len(self.pending)
            self._read_kills(10 ** 6)
            if len(self.pending) == before:  # 那一局的 MP4 没拼成：不读了
                self.pending.pop(0)
        for worker in self.workers:  # 读完以后开的（只录高光时剪高光）
            worker.join(wait)

    # ---------- 里面的 ----------

    def _new_match(self, screen, in_match):
        """可能是新的一局开始：开局画面（这一局的横幅还没试过），或看到了自己的界面、而这一局还没录过。
        一局最多试两次（横幅一次、看到自己的界面一次）：录不了的电脑上每试一次要跑一下 ffmpeg，不能每截一张都试。"""
        if self.covered is BANNER and (screen == "lobby" or in_match.done):
            self.covered = None  # 横幅试过、这一局没看到自己的界面就结束了：下一局的横幅再试
        if screen == "match_start":
            return self.covered is not BANNER and (in_match.started is None or in_match.started != self.covered)
        return in_match.pending and in_match.active and in_match.started != self.covered

    def _say_once(self, text):
        if text not in self.said:
            self.said.add(text)
            self.log(text)

    def _ensure_obs(self, settings):
        """录制策略是 OBS：OBS 开着返回 "running"；没开着就帮玩家打开（缩在托盘里），打开了返回 "launched"（要等它启动好），
        没找到、打不开返回 None（日志里说一次）。"""
        if self.obs.running():
            return "running"
        exe = self.obs.find_exe(settings)  # 便携版 OBS："从 OBS 读取"时记下的位置
        if exe is None:
            self._say_once("录像：录制策略选的是 OBS，但这台电脑上没找到 OBS")
        elif self.obs.launch(exe):
            self.log("录像：录制策略是 OBS，帮你打开了 OBS（缩在托盘里）")
            return "launched"
        else:
            self._say_once(f"录像：打不开 OBS（{exe}）")
        return None

    def _prepare_mixture(self):
        self.rules = self.rules or recorder.load_rules()
        if self.mixture is None and self.rules.get("mixtape"):
            self.mixture = mixtape_recording.MixtapeHud(self.rules["mixtape"])

    def _start(self, in_match, mixtape_banner=False):
        settings = self.settings()
        self.opening_enabled = settings.get(SETTING, False)
        # 这一局试过了：开局画面时还不知道是哪一局（BANNER），看到自己的界面以后在 _follow 里换成 InMatchWatcher.started
        self.covered = BANNER if mixtape_banner or in_match.started is None else in_match.started
        if not settings.get(SETTING, False):
            return
        self._prepare_mixture()
        ffmpeg = recorder.find_ffmpeg(settings.get("recording_ffmpeg"), self.data_dir)
        out_dir = Path(settings.get("recording_dir") or self.data_dir / "recordings")
        if obs_control.strategy(settings) == "obs":
            ready = self._ensure_obs(settings)
            if ready != "running":  # 开局时 OBS 才打开（中途换成了 OBS、或者玩家把它关了）：这一局来不及
                if ready == "launched":
                    self.log("录像：OBS 刚打开，这一局来不及录，下一局开始用 OBS 录")
                return
            rec = self.obs_factory(ffmpeg, options_from(settings), out_dir, log=self.log, rules=self.rules, settings=settings)
        else:  # 录制策略"Evo"：内置 OBS 录
            rec = self.factory(ffmpeg, options_from(settings), out_dir, log=self.log, rules=self.rules)
        cutoff = time.time()  # 这以后还在写的是这一局：收拾上次没录完的时候不动它
        try:
            rec.start(self.find_pid())
        except recorder.RecordingUnavailable as e:
            self._say_once(f"录像：录不了（{e}）")
            return
        self.rec, self.state, self.top = rec, in_match.state, None
        self.previous_start = in_match.started if mixtape_banner else None
        self.stop_at = self.board_until = self.summary_until = self.result_since = self.result_numbers = None
        self._reset_highlight_tracking()
        self.genuine = bool(in_match.saw_start)  # 从开局画面开录的（看到自己的界面才开录的，要等开局画面、结算画面）
        self.limit = float(settings.get("recording_limit_gb", DEFAULT_LIMIT_GB)) * 2 ** 30
        # 只录高光：这一局结束、击杀读完以后剪（勾哪些事件、前后几秒也按开录时的设置）
        self.keep_only = highlights.choices(settings, self.rules) if highlights.mode(settings) == "highlights" else None
        self.next_poll = self.clock() + POLL_SECONDS
        if not self.recovered and ffmpeg:  # 上次 Evo 崩了没拼完的：这次第一次开录时在后台拼好
            self.recovered = True
            self._background(lambda: self.engine.recover_leftovers(ffmpeg, out_dir, log=self.log, before=cutoff),
                             "录像拼回上次的")

    def _reset_highlight_tracking(self):
        self.mix_mode = self.mix_end = self.mix_cell = None
        self.mix_seen = {}
        self.mix_confirm = False
        self.mix_snips, self.mix_values = [], []
        self.control_feed = None
        self.knock_seen, self.knock_x, self.knock_event = None, None, None
        self.kp_snips, self.kp_last = [], {}

    def _background(self, job, name):
        worker = threading.Thread(target=job, name=name)
        worker.start()
        self.workers = [w for w in self.workers if w.is_alive()] + [worker]

    def _results_finished(self, screen, done, tick, frame):
        tail = self.rules.get("tail_seconds", 3)
        if self.mix_mode is None:
            if self.stop_at is None and (done or screen in END_SCREENS or screen == "lobby"):
                self.stop_at = tick + tail
            return self.stop_at is not None and tick >= self.stop_at
        if screen == "lobby":
            return True
        cfg = self.mixture.cfg
        if self.stop_at is None and (done or screen in END_SCREENS):
            self.stop_at = tick + cfg["result_wait_seconds"]
        if not self.waiting_for_results:
            return False
        if self.mix_end is None:
            self.mix_end = self.rec.since_t0()
        if (self.board_until is None and screen in (None, "squad_out") and frame is not None
                and self.mixture.match("board", frame, self._language()) is not None):
            self.board_until = tick + cfg["board_wait_seconds"]
        deadline = max(self.stop_at, self.board_until or self.stop_at)
        numbers = self.mixture.summary_numbers(frame) if screen == "summary" and frame is not None else None
        if numbers is not None:
            changed = (self.result_numbers is not None
                       and np.mean(numbers != self.result_numbers) >= cfg["summary_change"])
            if self.result_since is None or changed:
                self.result_since = tick
                self.result_numbers = numbers
        else:
            self.result_since = self.result_numbers = None
        # 已认出总结页但数字还在出现，给它留出同样的一段尾巴。
        if screen == "summary":
            if self.result_since is not None and tick - self.result_since >= tail:
                return True
            if self.summary_until is None:
                self.summary_until = tick + cfg["summary_wait_seconds"]
            deadline = max(deadline + tail, self.summary_until)
        return tick >= deadline

    def _language(self):
        return getattr(self.hud, "lang", None) or game_lang.DEFAULT

    def _watch_mixtape(self, frame, in_match, tick):
        """只看小块图像，赛后才读数；控制用当前截图的本人界面排除死亡回放。"""
        lang = self._language()
        if lang != game_lang.DEFAULT:
            return
        cell = self.mixture.counter(frame) if in_match.own_view and self.mix_mode != "control" else None
        if cell is not None and self.mix_mode is None and self.mixture.match("timer", frame, lang, "top") is None:
            cell = None
        if cell is not None:
            self.mix_mode, self.genuine = "counter", True
            changed = self.mixture.changed_cell(cell, self.mix_cell)
            if changed or self.mix_confirm:
                self.mix_cell = cell
                entry = (self.rec.since_t0(), cell)
                if len(self.mix_snips) < self.rules["kills"]["max_snips"]:
                    self.mix_snips.append(entry)
                else:
                    self.mix_snips[-1] = entry
                self.mix_confirm = changed
        control = (in_match.own_view and (self.mix_mode == "control"
                   or self.mix_mode is None and self.mixture.control(frame)))
        if control:
            self.mix_mode, self.genuine = "control", True
            if self.control_feed is None:
                cfg = self.mixture.cfg
                self.control_feed = ControlKillFeed(cfg["control_feed"], self.mixture.base, cfg["control_kill"]["roi"])
        if self.control_feed is not None:
            self.control_feed.watch(frame, self.rec.since_t0(), own_view=control)
        if self.mix_mode is None:
            return
        if cell is None and not control and self.mixture.match("game_over", frame, lang) is not None:
            self.opening_latched = False
            self.stop_at = tick + self.mixture.cfg["result_wait_seconds"]
            self.mix_end = self.rec.since_t0()
            return
        prompts = (("control_kill", "kill"), ("control_assist", "assist")) if control else (
            (("assist", "assist"),) if cell is not None else ())
        for prompt, event in prompts:
            if self.mixture.match(prompt, frame, lang) is None:
                continue
            last = self.mix_seen.get(event)
            marked = None
            if last is None or tick - last > self.mixture.cfg["rearm_seconds"]:
                marked = self.rec.mark(event)
            if control and event == "kill":
                self.control_feed.notice(frame, marked)
            self.mix_seen[event] = tick

    def _follow(self, screen, in_match, frame=None):
        """对局中：从 InMatchWatcher 记下的状态里看出事件。"""
        if self.covered in (None, BANNER) and in_match.started is not None:
            self.covered = in_match.started
        if in_match.state != self.state:
            event = TRANSITIONS.get((self.state, in_match.state))
            if event:
                self.rec.mark(event)
            self.state = in_match.state
        if screen == "champion" and not any(e["kind"] == "champion" for e in self.rec.events):
            self.rec.mark("champion")
        top = in_match.tops[-1] if in_match.tops else None
        if top is not None and top is not self.top:
            self.top = top
            self.rec.hud_change()
            if frame is not None and self.mix_mode is None:
                self._watch_kp(in_match.hud, in_match.hud.kp_snip(frame))
        if in_match.legend is not None:
            self.legend_name = in_match.hud.legends.name(in_match.legend)

    def _watch_knock_frame(self, frame, tick):
        hud = self.hud
        x = hud.knock(frame)
        self._watch_knock(x, x is not None and hud.knock_assist(frame, x), hud.cfg.get("knock") or {}, tick)

    def _watch_knock(self, x, assist, cfg, tick):
        """中间那一行的"击倒"：刚出现、或者隔了 rearm_seconds 又出现、或者还在显示但左右挪了（换了名字）→ 记一次。
        "击倒"左边有"助攻，"（assist）记助攻击倒 assist_knock，没有记击倒 knock。同一行还在显示时后面哪一帧看出是助攻击倒，
        就把刚记的那一次改过来（文字滑进来的那一帧可能还看不清）。"""
        if x is None:
            return
        fresh = (self.knock_seen is None or tick - self.knock_seen > cfg.get("rearm_seconds", 0.6)
                 or abs(x - self.knock_x) > cfg.get("moved", 20))
        if fresh:
            self.knock_event = self.rec.mark("assist_knock" if assist else "knock")
        elif assist and self.knock_event is not None and self.knock_event["kind"] == "knock":
            self.knock_event["kind"] = "assist_knock"
        self.knock_seen, self.knock_x = tick, x

    def _watch_kp(self, hud, snip):
        """击杀数、助攻数那两格（骷髅、握手图标右边的数字）的白字各自和上一块存下的比，有一格变了 change 以上就存下这一行
        和时刻，一局结束后读。不看整行：这一行背后是半透明的底，跟着画面一直变（2026-11-20 那局几乎每帧都算变了）。
        这一行没显示（击杀、助攻都是 0）时两格都是 None，不存。"""
        cfg = self.rules["kills"]
        changed = False
        for name, cell in hud.kp_cells(snip).items():
            if cell is None:
                continue
            mask = cell >= cfg["level"]
            last = self.kp_last.get(name)
            if last is None or mask.shape != last.shape or float(np.mean(mask != last)) >= cfg["change"]:
                self.kp_last[name] = mask
                changed = True
        if changed and len(self.kp_snips) < cfg["max_snips"]:
            self.kp_snips.append((self.rec.since_t0(), snip))

    def _read_counter_snips(self, snips, values, budget, mix_counter):
        """从上次读到的位置接着读，最多读取 budget 块。"""
        for t, snip in snips[len(values):len(values) + budget]:
            try:
                value = ({"kills": self.mixture.read_counter(self.hud, snip)} if mix_counter
                         else self.hud.read_kp(snip))
            except Exception:  # noqa: BLE001 读一块出错不影响别的（也不影响记录）
                value = {}
            values.append((t, value))

    def _counter_events(self, values, mix_counter, published_kills=0):
        events, said = [], []
        values = sorted(values, key=lambda item: item[0])
        for key, (kind, label) in COUNTERS.items():
            # 混合模式始终显示个人计数，中途开录时，第一笔是基准而不是新击杀。
            baseline = None if mix_counter else 0
            series = [(t, value.get(key)) for t, value in values]
            if mix_counter:
                series = mixtape_recording.stable_counts(series, self.mixture.cfg["counter_confirm_seconds"])
            found = count_events(series, self.rules["kills"]["max_jump"], baseline)
            if mix_counter:
                found = [(t, k, min(n, k - published_kills)) for t, k, n in found if k > published_kills]
            events += [{"t": t, "kind": kind, key: k, "count": n} for t, k, n in found]
            if found:
                said.append(f"{len(found)} 次{label}")
        return events, said

    def _read_kills(self, budget):
        """读最早一局尚未读的计数，合成 MP4 之后补写事件。"""
        job = self.pending[0]
        self._read_counter_snips(job["snips"], job["values"], budget, job["mix_counter"])
        if not job["finished"].is_set() or len(job["values"]) < len(job["snips"]):
            return
        self.pending.pop(0)
        if job["path"] is None:
            return
        events, said = self._counter_events(job["values"], job["mix_counter"], job["published_kills"])
        if events and add_events(job["path"], events):
            self.log(f"录像：标上了 {'、'.join(said)}（读了 {len(job['values'])} 块右上角）")
        if job["keep_only"] is not None:  # 只录高光：击杀、助攻都标上了，现在剪（几秒，放后台）
            self._background(lambda: self._keep_only(job), "录像剪高光")

    def _keep_only(self, job):
        highlights.keep_only(job["ffmpeg"], job["path"], job["keep_only"], log=self.log)
        recorder.enforce_limit(job["out_dir"], job["limit"], log=self.log)

    def _finish(self):
        rec, self.rec = self.rec, None
        self.capture_stopped = getattr(rec, "capture_stopped", None)
        info = {"legend": self.legend_name} if self.legend_name else {}
        self.legend_name = self.stop_at = self.board_until = self.result_since = self.result_numbers = None
        if not self.genuine:  # 没看到开局画面、也没看到结算画面：多半是靶场，不留（不拼 MP4，在后台停下、删掉）
            self.kp_snips, self.kp_last = [], {}
            self.log("录像：这一段没看到开局画面、也没看到结算画面（多半是靶场），不留")
            self._background(rec.abort, "录像删掉靶场")
            return
        mix_counter = self.mix_mode == "counter"
        mixed = self.mix_end if mix_counter else None
        aspect = layout.game_aspect()
        confirmed = []
        if mix_counter:
            confirmed, _ = self._counter_events(self.mix_values, mix_counter)
        if confirmed:
            rec.events.extend(confirmed)
            rec.events.sort(key=lambda e: e["t"])
        snips = self.mix_snips if mix_counter else self.kp_snips if self.mix_mode is None else []
        job = {"snips": snips,
               "values": self.mix_values if mix_counter else [], "path": None,
               "published_kills": confirmed[-1]["kills"] if confirmed else 0,
               "mix_counter": mix_counter, "finished": threading.Event(),
               "keep_only": self.keep_only, "ffmpeg": getattr(rec, "ffmpeg", None), "out_dir": rec.out_dir,
               "limit": self.limit}
        self.kp_snips, self.kp_last = [], {}
        needs_read = len(job["values"]) < len(job["snips"]) or mixed is not None
        if needs_read:
            self.pending.append(job)
        feed = self.control_feed
        if feed is not None:
            feed.keep_transition()

        def align_events(start):
            try:
                moved, added = feed.align(rec.events, start=start)
                if moved:
                    self.log(f"录像：按控制击杀播报校准了 {moved} 个标记")
                if added:
                    self.log(f"录像：按控制击杀播报补记了 {added} 个击杀")
            except Exception as e:  # 校时失败时仍保存原录像和评分标记
                self.log(f"录像：控制击杀时间校准未完成（{e}）")
            rec.events.sort(key=lambda event: event["t"])

        def work():
            try:
                job["path"] = path = (rec.finish(info, align_events=align_events)
                                      if feed is not None and feed.names and (feed.notices or feed.losses)
                                      else rec.finish(info))
                if path is not None:
                    if mixed is not None:
                        try:
                            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
                            job["snips"].extend(self.mixture.tail_cells(job["ffmpeg"], path, meta, mixed, aspect))
                        except (OSError, ValueError, cv2.error):
                            self.log("录像：没能补读终局附近的计数，继续用已捕获的事件")
                    if job["keep_only"] is not None and not needs_read:
                        highlights.keep_only(job["ffmpeg"], path, job["keep_only"], log=self.log)
                    recorder.enforce_limit(job["out_dir"], job["limit"], log=self.log)
            finally:
                job["finished"].set()

        self._background(work, "录像拼 MP4")
