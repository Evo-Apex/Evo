"""录像接进记录程序（live_collect）：看设置开没开，一局开始开录，记事件，一局结束在后台拼成 MP4（见 docs/录像.md）。

记录程序每截一张调用一次 update(画面, in_match, 时刻)，停止记录时调用 close()。
设置（settings.json）的 recording_enabled 默认关：只在可能是新的一局开始时看一眼，关着时什么都不做，记录程序和以前一样。
- 开始：看到开局画面，或第一次看到自己的界面（Evo 中途才打开、开局画面没认出来的也录上；靶场没有开局画面，也先录着）。
  设置页"从哪里开始录"（recorder.start_point，2026-12-01 用户要的）：跳伞时（默认）看到开局画面不开录、记下时刻，认出左下角
  你的传奇才开录（不录选传奇那一段）；开局画面以后 drop_fallback_seconds 秒（2 分钟）还没认出来就照样开录，日志里说一句；
  选传奇时就是以前那样，看到开局画面就开录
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
  比前一块大就是一次（count_events：读错的不标），写进那一局的 .json。不解码录像，时刻精确到截图的间隔（0.3 秒）。
  大厅里每截一张读 read_seconds 秒（至少一块），一局读完接着读下一局。停止记录时（游戏关了）不让 Windows 降频、
  最多读 close_seconds 秒，还没读完的几局存到数据文件夹的 recording_pending 里，下次记录时回到大厅接着读、接着剪高光
  （2026-12-01 反馈版 #35、#43：一局打完不回大厅、直接排下一局的玩家，以前每张大厅截图只读 2 块，读不完的越攒越多；
  关游戏时要一口气读完，托盘等 60 秒就强制结束记录程序，最后几局的高光没剪、整局留着）
- 停：这一局结束（结算画面、回到大厅、停止记录）以后再录 tail_seconds 秒，拼 MP4 在后台线程里做，不耽误读结算画面
- 混合模式个人击杀栏：进入终局等待结算时分批读数。成片补读后一起确定击杀标记，再剪高光。
  混合模式先等记分板和总结页，总结数字稳定后停；回大厅或进下一局时直接收尾。
- 录制模式"只录高光"（highlights.py，2026-11-21）：照样录整局；击杀、助攻读完（没有要读的就是 MP4 拼好）以后在后台
  切出高光、删掉整局（一个勾了的事件都没有也删，2026-12-01 用户改的；切不成：整局留着）。和画质一样，每局开录时读设置
- 录哪些模式（设置页的三个勾：排位 / 匹配 / 外卡，recorder.wanted_modes；2026-12-04 网友 PR #39 加的，比如只录排位；
  没设过 = 全录）。这一局是什么模式看 _match_mode：开局横幅读到的（PostMatch.info，live_collect 给的 mode）、右上角的
  外卡圆标。认不出模式的（横幅没读出来、混战等横幅上不是这三种的、Evo 中途才打开没看到横幅）照常录
  （2026-12-05 维护者定的：读不出来的正常录）。开录时已经知道是没勾的模式就不开录；
  录的途中才认出来（选传奇时开录：开录那一张横幅还没读；中途打开的看到外卡圆标）就停下、删掉录了的这一段。
  认出是勾了的模式以后就不再看（免得下一局的横幅算到这一局头上）。和画质一样，每局开录时读设置
- 设置里录不了（找不到 ffmpeg、没有硬件编码器、抓不到画面）：日志里说一次，每局开始时再试
- 录制策略"OBS"（obs_control.py，2026-11-29）：用玩家自己的 OBS 录（obs_control.ObsRecording，用法和内置 OBS 的
  一样，事件照样记）。记录程序一开始（看到 Apex 启动）OBS 没开着就帮玩家打开（缩在托盘里），开局时就准备好了
- 录制策略"Evo"用 Evo 带的精简 OBS 录（obs_engine.py，2026-11-30 用户定的；以前 Evo 自己用 ffmpeg 抓画面、编码）：
  obs_engine.EmbeddedRecording，用法一样。第一次认出大厅时（或开始记录 WARM_UP_SECONDS 秒后）在后台先探一遍这台电脑的
  OBS 能用哪些编码器（不在 Apex 刚启动、显卡正忙时探；探的结果靠不住时开录时再探，见 obs_engine.unsure）；
  第一次开录前在后台把上次 Evo 崩了时 OBS 录到一半的文件转成 MP4（obs_engine.recover_leftovers）
"""

import json
import os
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
import modes
import obs_control
import obs_engine
import process_info
import recorder
from hud import Snip
from control_killfeed import ControlKillFeed
from in_match import END_SCREENS, STATE_ALIVE, STATE_DEAD, STATE_KNOCKED
from layout import Mapping
from paths import DATA_DIR

SETTING = "recording_enabled"
DEFAULT_LIMIT_GB = 30
PENDING_DIR = "recording_pending"  # 数据文件夹里：停止记录时还没读完击杀的几局（下次记录时接着读，见 _save_pending）
CLOSE_SECONDS = 30  # 停止记录时最多读多久（config 的 kills.close_seconds；托盘等记录程序 60 秒就强制结束它）
POLL_SECONDS = 1.0  # 多久看一次 ffmpeg 还在不在录
# 内置 OBS 在后台先探编码器：第一次认出大厅时探，开始记录这么久还没认出大厅也探。以前一开始记录（看到 Apex 启动）就探：
# 那几秒显卡正忙，N 卡插件的检测程序（只等 2.5 秒）会超时（2026-12-02 反馈版 #71，见 obs_engine.UNSURE_NVENC）
WARM_UP_SECONDS = 60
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
    """追加录像时间轴标记，返回实际写入的条数。读不到侧车文件时返回 None。"""
    sidecar = Path(video).with_suffix(".json")
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    first = meta.get("first_frame") or 0
    added = [{**e, "t": round(e["t"] - first, 3)} for e in events]
    duration = meta.get("duration") or 0
    added = [e for e in added if 0 <= e["t"] and (not duration or e["t"] <= duration)]
    if added:
        meta["events"] = sorted(meta.get("events", []) + added, key=lambda e: e["t"])
        recorder.write_sidecar(video, meta)  # 设成隐藏（#12）；已经隐藏的照样写得进
    return len(added)

def snip_state(snip):
    """一块 hud.Snip（存下的击杀那一行）存到硬盘上要记的（图另外存，见 MatchRecorder._save_pending）；不是 Snip 的返回 None。
    换算（layout.Mapping）存的是算好的几个数：读的时候不再按当时游戏的画面比例重算。"""
    if not isinstance(snip, Snip):
        return None
    return {"box": [float(v) for v in snip.box], "base": [float(v) for v in snip.base], "x0": int(snip.x0),
            "y0": int(snip.y0), "map": {k: float(v) for k, v in vars(snip.map).items()}}


def snip_from(state, img):
    """snip_state 记的 + 图 → 和原来一样能读的 hud.Snip。"""
    mapping = Mapping.__new__(Mapping)
    mapping.__dict__.update(state["map"])
    snip = Snip.__new__(Snip)
    snip.map, snip.sx, snip.box, snip.base = mapping, mapping.sx, state["box"], state["base"]
    snip.x0, snip.y0, snip.img = state["x0"], state["y0"], img
    return snip


def apex_pid():
    for pid, name in game_detect.processes():
        if name in game_detect.GAME_PROCESSES:
            return pid
    return None


class MatchRecorder:
    """settings()：读设置（字典）；clock：time.monotonic（测试换）；
    obs_factory：录制策略是 OBS 时建 obs_control.ObsRecording；obs：找 OBS、看开没开、打开它（obs_control，测试换成假的）；
    factory：录制策略"Evo"时建的（内置 OBS 录：obs_engine.EmbeddedRecording）；engine：探编码器、收拾上次没录完的（obs_engine）；
    mode()：开局横幅读到的这一局的模式（PostMatch.info 的 mode，没读到是 None；不给 = 不知道，见 _match_mode）。"""

    def __init__(self, log, settings=app_settings.load, data_dir=DATA_DIR, factory=obs_engine.EmbeddedRecording,
                 clock=time.monotonic, find_pid=apex_pid, obs_factory=obs_control.ObsRecording, obs=obs_control,
                 engine=obs_engine, mode=None):
        self.log, self.settings, self.data_dir = log, settings, Path(data_dir)
        self.factory, self.clock, self.find_pid = factory, clock, find_pid
        self.obs_factory, self.obs = obs_factory, obs
        self.engine = engine
        self.mode = mode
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
        self.pending = []  # 录完了、还没读击杀数的几局（回到大厅后读，见 _read_kills；上次没读完的先读，见 _load_pending）
        self.hud = None  # 读击杀数用（InMatchWatcher 的 hud，停止记录时还要用）
        self.mixture = None
        self.capture_stopped = None
        self.deferred_banner = False
        self.recorded_opening, self.recorded_opening_at, self.first_own_at = None, None, None
        self.generic_banner_at = None  # 通用横幅先开录时，等待同一横幅的混合模式标题
        self.allow_mixed_hud_start = False  # 已离开旧局后，下一局可用本人 HUD 兜底开录
        self.mixed_finished = False
        self.opening_hint = None
        self.opening_previous = None
        self.previous_start = None  # 混合横幅已开录时，战绩观察器可能还留着上一局
        self.opening_latched = False  # 同一张横幅连续几帧，只处理一次
        self.keep_only = None  # 这一局的录制模式是"只录高光"时：勾了哪些事件、前后几秒（highlights.choices）
        self.keep_rules = None  # 整局录像开启了按条件保留时：规则字典（highlights.keep_rules），否则 None
        self.genuine = False  # 正在录的这一段看到过开局画面或结算画面（是正式的一局）；都没看到的多半是靶场，录完不留
        self.banner_at = None  # 录制起点是"跳伞时"：这一局看到开局画面的时刻（等认出左下角再开录，到时候没认出就兜底开录）
        self.fallback = False  # 这一次开录是兜底的（开局画面以后很久没认出左下角）
        self.warm_at = None  # 内置 OBS：到这个时刻（或第一次认出大厅）在后台先探编码器（_warm_up）；None = 不用探了
        self.check_gpu = False  # 内置 OBS：在后台探编码器时顺便看它用的显卡对不对（录整个屏幕、几块显卡能选，_look_at_gpus）
        self.wanted = set(modes.MODES)  # 这一局开录时设置里勾了哪些模式（recorder.wanted_modes）
        self.mode_ok = False  # 正在录的这一局已经认出是勾了的模式（不再看模式）
        self.mode_said = False  # 这一局"没勾这种模式、不录"已经在日志里说过了（看到新的开局画面、回到大厅时清掉）
        self._load_pending()
        settings = self.settings()
        self.opening_enabled = settings.get(SETTING, False)
        self.next_opening_settings = self.clock() + game_lang.CHECK_SECONDS
        if settings.get(SETTING, False) and obs_control.strategy(settings) == "obs":
            self._ensure_obs(settings)  # 记录程序是看到 Apex 启动才开的：这时打开 OBS，开局时就准备好了
        elif settings.get(SETTING, False):  # 内置 OBS：先探编码器（约 1–6 秒），开局时就不用等；等到大厅再探（_warm_up）
            self.warm_at = self.clock() + WARM_UP_SECONDS
            # 查内置 OBS 用的显卡分三步、不堆在一起（obs_engine「内置 OBS 跑在哪块显卡上」）：现在只问 Windows（不开 OBS）
            whole = options_from(settings).source != "window" or recorder.window_capture_has_border()
            self.check_gpu = whole  # 看完显卡再定（只有一块显卡就不用看）；还没看完就到了大厅，照录不录整个屏幕
            threading.Thread(target=self._look_at_gpus, args=(whole,), name="内置 OBS 看显卡", daemon=True).start()

    # ---------- 记录程序调用的 ----------

    @property
    def waiting_for_results(self):
        return self.rec is not None and self.stop_at is not None

    @property
    def mixtape_active(self):
        return self.rec is not None and self.mix_mode is not None

    def opening_mode(self, frame, hud):
        """只由开局探测调用，录像关闭时无需准备混合模式的参照图。"""
        lang = getattr(hud, "lang", None) or game_lang.DEFAULT
        if lang != game_lang.DEFAULT:
            if self.mixture is not None:
                self.mixture.clear_opening()
            return None
        tick = self.clock()
        if tick >= self.next_opening_settings:
            self.opening_enabled = self.settings().get(SETTING, False)
            self.next_opening_settings = tick + game_lang.CHECK_SECONDS
        if not self.opening_enabled:
            if self.mixture is not None:
                self.mixture.clear_opening()
            return None
        self._prepare_mixture()
        if self.mixture is None:
            return None
        opening = self.mixture.opening(frame, lang)
        if self.mixture.opening_image is None or (opening and opening != (self.opening_hint or self.recorded_opening)):
            self.opening_latched = False  # 横幅消失或者标题换了，下一次可以重新确认。
        return opening

    def update(self, screen, in_match, frame=None, can_read=False, opening=None, match_mode=None, *, fresh=True):
        """总结读完后可以补读计数；缓存的旧帧不提供新的混合模式识别证据。"""
        tick = self.clock()
        self.hud = in_match.hud
        self._warm_up(screen, tick)
        if screen in ("lobby", "summary", "xp"):
            self.allow_mixed_hud_start = True
        opening_ended = screen in ("lobby", "xp") or screen in END_SCREENS
        if opening_ended or in_match.own_view:
            self.opening_latched = False
            if self.mixture is not None and (opening_ended or not self.waiting_for_results):
                self.mixture.clear_opening()
        if self.rec is not None and in_match.own_view and self.first_own_at is None:
            self.first_own_at = tick
        same_match = (self.rec is not None and self.genuine and not self.waiting_for_results and not in_match.done
                      and in_match.started is not None and in_match.started == self.covered)
        if (opening and self.rec is not None and self.recorded_opening is None and not self.waiting_for_results
                and self.generic_banner_at is not None and self.mix_mode in (None, opening[1])):
            anchor = self.generic_banner_at if self.first_own_at is None else self.first_own_at
            if ((self.first_own_at is None or same_match)
                    and tick - anchor <= self.mixture.cfg["opening_repeat_seconds"]):
                title, self.mix_mode = self.recorded_opening = opening
                self.recorded_opening_at = self.generic_banner_at
                self.mix_from_opening = self.opening_latched = self.genuine = True
                self.log(f"录像：当前开局横幅补确认{title}")
                opening = None  # 录像已从同一横幅开始，补上玩法即可。
        if (opening and opening == self.recorded_opening and self.rec is not None and not self.waiting_for_results
                and (same_match or self.covered is BANNER)):
            anchor = self.first_own_at if self.first_own_at is not None else self.recorded_opening_at
            if anchor is not None and tick - anchor <= self.mixture.cfg["opening_repeat_seconds"]:
                opening = None  # 开局附近的本人界面或横幅可能闪回。
        if opening and self.opening_latched:
            opening = None
        if opening:
            self.opening_latched = True
            self.opening_hint, self.opening_previous = opening, in_match.started
            screen = "match_start"  # 只用于录像，战绩统计继续用原来的画面分类
        if self.rec is not None:
            if (fresh and not opening and self.waiting_for_results and self.mix_terminal
                    and self._start_from_mixed_hud(screen, in_match, frame, confirm=True)):
                self._finish()
                self.deferred_banner = True  # 先让旧采集结束，再用已经确认的本人界面开录。
            elif screen == "match_start" and (opening or not self.genuine or self.waiting_for_results
                                               or self.mix_mode is not None and self.covered is not BANNER
                                               and not same_match):
                self._finish()
                self.covered = None
            else:
                self.genuine = self.genuine or in_match.saw_start or screen in END_SCREENS
        if self.rec is not None and self.mix_mode is None and not self.mode_ok and self.stop_at is None:
            if self._check_mode(in_match) is False:  # 录的途中才认出是没勾的模式：停下、删掉
                return
        if self.rec is None:
            if screen == "lobby":
                self.mode_said = False
            if screen in END_SCREENS or screen == "lobby":
                self.deferred_banner = False
                self.opening_hint = None
            new_match = self._new_match(screen, in_match)
            if fresh and not new_match and not self.deferred_banner and not self.opening_hint and self.allow_mixed_hud_start:
                new_match = self._start_from_mixed_hud(screen, in_match, frame)
            if self.capture_stopped is not None and not self.capture_stopped.is_set():
                self.deferred_banner |= new_match
                return
            if self.deferred_banner or new_match:
                self.deferred_banner = False
                self._start(in_match, at_banner=screen == "match_start")
            elif self.pending:
                budget = self.rules["kills"].get("read_seconds", 0.3)
                stale_match = self.mixed_finished and self.covered is not None and in_match.started == self.covered
                idle = screen is None and not in_match.own_view and (not in_match.active or stale_match)
                if screen == "lobby":
                    self._read_for(budget)
                elif can_read and (screen in END_SCREENS or idle):
                    # 成片合成期间玩家可能已离开结算或切出游戏，空闲时也继续补写本局击杀。
                    self._read_for(budget, mix_only=True)
            return
        has_image = isinstance(frame, np.ndarray)
        previous_match = self.previous_start is not None and in_match.started == self.previous_start
        if not previous_match:
            self.previous_start = None
        standard = self.mix_mode is None and match_mode in ("ranked", "pubs", "wildcard")
        if (fresh and self.mix_mode is not None and self.waiting_for_results and not self.mix_terminal
                and screen is None and in_match.own_view):
            # 冠军或返回大厅提示后回到同一局：撤销临时收尾，恢复采样。
            self.stop_at = self.board_until = None
        if fresh and has_image and self.mixture and screen is None and not standard:
            if not self.waiting_for_results:
                self._watch_mixtape(frame, in_match, tick)
            elif not self.mix_terminal and not in_match.own_view:
                self._watch_mixed_end(frame, tick, self._language())
        if not previous_match:
            self._follow(screen, in_match, frame)
        if frame is not None and screen is None and self.mix_mode is None:
            self._watch_knock_frame(frame, tick)
        finished = self._results_finished(screen, in_match.done and not previous_match, tick,
                                          frame if has_image else None, fresh=fresh)
        if self.mix_terminal and self.mix_mode == "counter" and screen != "lobby" and can_read and not in_match.own_view:
            self._read_counter_snips(self.mix_snips, self.mix_values, self.mixture.cfg["postgame_reads_per_frame"], True)
        if finished:
            if self.mix_mode is not None:
                self.covered = in_match.started
                self.opening_latched = False
                self.allow_mixed_hud_start |= not in_match.own_view or self.mix_hud_candidate is not None
            self._finish()
            return
        if tick >= self.next_poll:
            self.next_poll = tick + POLL_SECONDS
            self.rec.poll()

    def close(self, wait=300):
        """停止记录时：还在录的这一局拼完；等后台拼 MP4 的线程做完（最多 wait 秒）。还没读的击杀那一行现在读
        （游戏关了，不让 Windows 降频），最多读到 close_seconds 秒；读不完的存到硬盘上，下次记录时接着读（_save_pending）。"""
        kills = (self.rules or {}).get("kills", {})
        deadline = time.monotonic() + kills.get("close_seconds", CLOSE_SECONDS)
        if self.rec is not None:
            self._finish()
        for worker in self.workers:
            worker.join(wait)
        if self.pending and self.hud is not None:
            full = process_info.set_full_speed(True)  # 笔记本上降了频读得慢十几倍（反馈版 #35 那台约 0.3 秒一块）
            try:
                while self.pending and time.monotonic() < deadline:
                    job = self.pending[0]
                    self._read_for(deadline - time.monotonic())
                    if self.pending and self.pending[0] is job and job["next"] >= len(job["snips"]):
                        self.pending.pop(0)  # 那一局的 MP4 没拼成（拼的线程还没做完）：不读了
            finally:
                if full:
                    process_info.set_full_speed(False)
        self._save_pending()
        for worker in self.workers:  # 读完以后开的（只录高光时剪高光）
            worker.join(wait)

    # ---------- 里面的 ----------

    def _new_match(self, screen, in_match):
        """可能是新的一局开始：开局画面（这一局的横幅还没试过），或看到了自己的界面、而这一局还没录过。
        一局最多试两次（横幅一次、看到自己的界面一次）：录不了的电脑上每试一次要启动一次内置 OBS，不能每截一张都试。"""
        if self.covered is BANNER and (screen == "lobby" or screen in END_SCREENS
                                       or in_match.done and self.opening_hint is None):
            # 横幅试过、这一局没看到自己的界面就结束了：下一局的横幅再试。结算画面也算（反馈版 #15：一直认不出自己界面的
            # 玩家 in_match.done 不会变，打完不回大厅直接排下一局，以前只认大厅，第二局起一局都不录）
            self.covered, self.banner_at = None, None
        if screen == "match_start":
            fresh = self.covered is not BANNER and (self.opening_hint is not None or in_match.started is None
                                                   or in_match.started != self.covered)
            if fresh:
                self.mode_said = False  # 新的一局
            if fresh and recorder.start_point(self.settings()) == "drop":
                # 跳伞时才开录：记下这一局的开局画面（covered 记成 BANNER，横幅还在屏幕上的那几秒不再看设置），
                # 等认出左下角你的传奇（下面最后一行），或者到时候兜底
                self.covered, self.banner_at = BANNER, self.clock()
                return False
            return fresh
        if (self.banner_at is not None and screen is None and (not in_match.done or self.opening_hint is not None)
                and self.clock() - self.banner_at >= self._fallback_seconds()):
            self.banner_at, self.fallback = None, True  # 开局画面以后很久没认出左下角：照样开录（只试这一次）
            return True
        if self.opening_hint is not None and self.banner_at is not None:
            return screen is None and in_match.own_view
        return in_match.pending and in_match.active and in_match.started != self.covered

    def _start_from_mixed_hud(self, screen, in_match, frame, *, confirm=False):
        """有对局边界时，战绩模块仍保留旧局也能靠新版面开录。"""
        if (screen is not None or not self.opening_enabled
                or not in_match.own_view or not isinstance(frame, np.ndarray) or self._language() != game_lang.DEFAULT):
            self.mix_hud_candidate = None
            return False
        self._prepare_mixture()
        if self.mixture is None:
            return False
        if self.mixture.match("timer", frame, self._language()) is not None and self.mixture.counter(frame) is not None:
            mode = "counter"
        elif self.mixture.control(frame):
            mode = "control"
        else:
            self.mix_hud_candidate = None
            return False
        if confirm and mode != self.mix_hud_candidate:
            self.mix_hud_candidate = mode
            return False  # 旧片还在录，连续两帧确认新局本人界面再切。
        self.opening_hint, self.opening_previous = (None, mode), in_match.started
        self.allow_mixed_hud_start = False
        return True

    def _fallback_seconds(self):
        self.rules = self.rules or recorder.load_rules()
        return float(self.rules.get("drop_fallback_seconds", 120))

    def _match_mode(self, in_match):
        """这一局是什么模式（modes 里的值），不知道返回 None：
        1. 开局横幅读到的（self.mode：排位、匹配、外卡）
        2. 右上角的模式圆标（外卡；InMatchWatcher 连着认出几次才算）
        都没有（横幅没读出来、混战等横幅上不是这几种的、Evo 中途才打开没看到横幅）：不知道，照常录
        （2026-12-05 维护者定的：读不出来的正常录，不当作"其他"删掉）。"""
        found = self.mode() if self.mode is not None else None
        if found is None and getattr(in_match, "badge_votes", 0) >= getattr(in_match, "VOTES", float("inf")):
            found = in_match.badge_mode
        return found

    def _check_mode(self, in_match):
        """录哪些模式（开录时、录的途中调用）：认出是勾了的模式 → True（这一局不再看）；认出是没勾的 → False
        （正在录的停下、删掉录了的这一段；日志里每局说一次）；还不知道 → None（照样录）。"""
        found = self._match_mode(in_match)
        if found is None:
            return None
        if modes.group(found) in self.wanted:
            self.mode_ok = True
            return True
        if not self.mode_said:
            self.mode_said = True
            done = "停下、删掉录了的这一段" if self.rec is not None else "不录"
            self.log(f"录像：这一局是{modes.label(found)}，设置里没勾这种模式，{done}")
        if self.rec is not None:
            # covered 不动：这一局不再开录（开局画面上开录的，covered 还是 BANNER：认出左下角时 _start 再看一次，照样不录）
            rec, self.rec = self.rec, None
            self.capture_stopped = getattr(rec, "capture_stopped", None)
            self._reset_highlight_tracking()
            self.legend_name, self.stop_at = None, None
            self._background(rec.abort, "录像删掉没勾的模式")
        return False

    def _warm_up(self, screen, tick):
        """内置 OBS：在后台先探编码器（约 1–6 秒），开局时就不用等。等第一次认出大厅、或开始记录 WARM_UP_SECONDS 秒以后才探，
        不在看到 Apex 启动那一刻探（2026-12-02 反馈版 #71：那几秒显卡正忙，N 卡插件的检测程序超时，只探出 x264）。
        只探一次；已经试过开录（开录时自己会探）、或者录像关了、换成了录制策略 OBS，就不探了。
        check_gpu 时同一次启动顺便看内置 OBS 用的显卡对不对，对不上就改 Windows 图形设置（不多开一次 OBS，见 obs_engine.warm_up）。"""
        if self.warm_at is None or (screen != "lobby" and tick < self.warm_at):
            return
        self.warm_at = None
        settings = self.settings()
        if not settings.get(SETTING, False) or obs_control.strategy(settings) == "obs":
            return
        threading.Thread(target=self.engine.warm_up, kwargs={"log": self.log, "check_gpu": self.check_gpu},
                         name="内置 OBS 探编码器", daemon=True).start()

    def _look_at_gpus(self, whole_screen):
        """看到 Apex 启动时在后台看一眼显卡（只问 Windows，几十毫秒，obs_engine.look_at_gpus）：只有一块显卡、只抓游戏窗口时，
        探编码器时就不用顺便看内置 OBS 用的哪块了。"""
        self.check_gpu = self.engine.look_at_gpus(log=self.log, whole_screen=whole_screen)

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
            self.mixture = mixtape_recording.MixtapeHud(self.rules["mixtape"], clock=self.clock, log=self._say_once)

    def _start(self, in_match, *, at_banner=False):
        settings = self.settings()
        self.allow_mixed_hud_start = self.mixed_finished = False
        self.warm_at = None  # 开录时内置 OBS 自己会探编码器，后台不用再先探
        from_banner = self.opening_hint is not None and self.banner_at is None and not self.fallback and not in_match.own_view
        fallback, self.fallback, self.banner_at = self.fallback, False, None
        self.opening_enabled = settings.get(SETTING, False)
        opening, self.opening_hint = self.opening_hint, None
        # 这一局试过了：开局画面时还不知道是哪一局（BANNER），看到自己的界面以后在 _follow 里换成 InMatchWatcher.started
        old_match = opening and self.opening_previous == in_match.started
        self.covered = BANNER if old_match or in_match.started is None else in_match.started
        if not settings.get(SETTING, False):
            return
        self.wanted = recorder.wanted_modes(settings)
        self.mode_ok = opening is not None
        # 录哪些模式：已经认出是没勾的就不开录。在开局画面上开录（选传奇时）的那一张不看：横幅还没读（下一张才读），
        # 手上的可能还是上一局的模式；开录以后每张再看（update → _check_mode）
        if not at_banner and not self.mode_ok and self._check_mode(in_match) is False:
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
        self.recorded_opening = opening if opening and opening[0] else None
        ready_at = self.clock()
        self.recorded_opening_at = ready_at if self.recorded_opening else None
        # OBS 开录期间没有取到新帧，横幅补确认的窗口从采集就绪后开始算。
        self.generic_banner_at = ready_at if opening is None and at_banner else None
        self.first_own_at = None
        self.previous_start = in_match.started if old_match else None
        self.stop_at = self.board_until = self.summary_until = self.result_since = self.result_numbers = None
        self._reset_highlight_tracking()
        self.genuine = bool(in_match.saw_start or opening)
        if opening:
            title, self.mix_mode = opening
            self.mix_from_opening = bool(title) and from_banner
            self.log(f"录像：开局横幅认出{title}" if title else "录像：由本人界面确认混合模式并开始录像")
        self.limit = float(settings.get("recording_limit_gb", DEFAULT_LIMIT_GB)) * 2 ** 30
        # 只录高光：这一局结束、击杀读完以后剪（勾哪些事件、前后几秒也按开录时的设置）
        if highlights.mode(settings) == "highlights":
            self.keep_only = highlights.choices(settings, self.rules)
            self.keep_rules = None
        else:
            self.keep_only = None
            kr = highlights.keep_rules(settings)
            self.keep_rules = kr if kr["enabled"] else None
        self.next_poll = self.clock() + POLL_SECONDS
        if fallback:
            self.log(f"录像：开局画面以后 {self._fallback_seconds():.0f} 秒还没认出左下角你的传奇，先开始录了（设置里选的是跳伞时开始录）")
        if not self.recovered and ffmpeg:  # 上次 Evo 崩了没拼完的：这次第一次开录时在后台拼好
            self.recovered = True
            self._background(lambda: self.engine.recover_leftovers(ffmpeg, out_dir, log=self.log, before=cutoff),
                             "录像拼回上次的")

    def _reset_highlight_tracking(self):
        self.mix_mode = self.mix_end = self.mix_cell = self.mix_last_counter_at = None
        self.mix_terminal, self.mix_hud_candidate = False, None
        self.mix_from_opening = False
        self.mix_geometry = None
        self.mix_notices, self.mix_candidates = {}, {}
        self.mix_replay_assists, self.mix_replay_current = [], None
        self.mix_confirm = 0
        self.mix_snips, self.mix_values = [], []
        self.control_feed = None
        self.knock_seen, self.knock_x, self.knock_event = None, None, None
        self.kp_snips, self.kp_last = [], {}

    def _background(self, job, name):
        worker = threading.Thread(target=job, name=name)
        worker.start()
        self.workers = [w for w in self.workers if w.is_alive()] + [worker]

    def _results_finished(self, screen, done, tick, frame, *, fresh=True):
        tail = self.rules.get("tail_seconds", 3)
        if self.mix_mode is None:
            if self.stop_at is None and (done or screen in END_SCREENS or screen == "lobby"):
                self.stop_at = tick + tail
            return self.stop_at is not None and tick >= self.stop_at
        if screen == "lobby":
            return True
        cfg = self.mixture.cfg
        # 战绩观察器可能仍保留旧局结束状态。录像只根据当前画面确认混合模式收尾。
        if screen in ("summary", "xp") and not self.mix_terminal:
            self.mix_terminal = True
            self.mix_end = self.rec.since_t0()
            if self.stop_at is not None:
                self.stop_at = max(self.stop_at, tick + tail)
        if self.stop_at is None and screen in END_SCREENS:
            self.stop_at = tick + cfg["result_wait_seconds"]
        if not self.waiting_for_results:
            return False
        if (fresh and self.board_until is None and screen in (None, "squad_out") and frame is not None
                and self.mixture.match("board", frame, self._language()) is not None):
            self.board_until = tick + cfg["board_wait_seconds"]
        deadline = max(self.stop_at, self.board_until or self.stop_at)
        if fresh or screen != "summary":
            # 缓存帧不给新证据，但静态总结页的数据已经从真实截图确认过。
            numbers = self.mixture.summary_numbers(frame) if screen == "summary" and frame is not None else None
            if numbers is None:
                self.result_since = self.result_numbers = None
            else:
                changed = (self.result_numbers is not None
                           and np.mean(numbers != self.result_numbers) >= cfg["summary_change"])
                if self.result_since is None or changed:
                    self.result_since = tick
                    self.result_numbers = numbers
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
        if cell is not None and self.mix_mode is None and self.mixture.match("timer", frame, lang) is None:
            cell = None
        if cell is not None:
            self.mix_mode, self.genuine = "counter", True
            self.mix_last_counter_at = self.rec.since_t0()
            height, width = frame.shape[:2]
            self.mix_geometry = ((height, width), layout.game_aspect() or width / height,
                                 layout.bars() or (0, 0, 0, 0))
            keep, self.mix_confirm = self.mixture.sample_counter(
                cell, self.mix_cell, self.mix_confirm, self.mixture.cfg["live_counter_followups"])
            if keep:
                self.mix_cell = cell
                entry = (self.mix_last_counter_at, cell)
                if len(self.mix_snips) < self.rules["kills"]["max_snips"]:
                    self.mix_snips.append(entry)
                else:
                    self.mix_snips[-1] = entry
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
        if cell is None and not control and self._watch_mixed_end(frame, tick, lang):
            return
        if not control:
            if self.mix_mode == "control":
                self.mix_candidates.clear()
            else:
                self._watch_counter_assist(frame, in_match.own_view, tick)
            return
        confirmed, marked = self._watch_notice(frame, tick, "control_kill", "kill")
        if confirmed:
            self.control_feed.notice(frame, marked)
        self._watch_notice(frame, tick, "control_assist", "assist")

    def _watch_mixed_end(self, frame, tick, lang):
        """等待期间也继续确认混合模式自己的终局画面。"""
        if self.mixture.match("game_over", frame, lang) is None:
            return False
        self.opening_latched = False
        self.mix_terminal = True
        self.stop_at = tick + self.mixture.cfg["result_wait_seconds"]
        self.mix_end = self.rec.since_t0()
        return True

    def _watch_counter_assist(self, frame, own_view, tick):
        notice = self.mixture.event_notice(frame, "assist")
        if notice is None:
            self.mix_candidates.pop("assist", None)
            return
        replay = self.mixture.match("killcam", frame, self._language()) is not None
        if own_view and not replay:
            _, marked = self._watch_notice(frame, tick, "assist", "assist", notice=notice)
            if marked is not None:
                self.mix_replay_current = None
            return
        if not replay:
            self.mix_candidates.pop("assist", None)
            return
        rule = self.mixture.cfg["replay_assist"]

        def remember(_kind):
            self.mix_replay_current = None
            if len(self.mix_replay_assists) < rule["max_candidates"]:
                self.mix_replay_current = {"t": round(self.rec.since_t0(), 3), "samples": []}
                self.mix_replay_assists.append(self.mix_replay_current)

        confirmed, _ = self._watch_notice(frame, tick, "assist", "assist", notice=notice, mark=remember)
        candidate = self.mix_replay_current
        if confirmed and candidate is not None and len(candidate["samples"]) < rule["max_samples"]:
            cells = self.mixture.replay_assist_cells(frame)
            if cells is not None:
                candidate["samples"].append(cells)

    def _watch_notice(self, frame, tick, prompt, kind, *, notice=None, mark=None):
        """返回提示是否已确认，以及新生成的标记（重复帧没有新标记）。"""
        if notice is None and frame is not None:
            notice = self.mixture.event_notice(frame, prompt)
        if notice is None:
            self.mix_candidates.pop(kind, None)
            return False, None
        control = prompt in ("control_kill", "control_assist")
        rearm = self.mixture.cfg["rearm_seconds"]
        seen = self.mix_notices.get(kind)
        if seen is not None:
            seen_at, previous = seen
            gap = tick - seen_at
            if control and previous.target is None and gap <= rearm:
                candidate = self.mix_candidates.pop(kind, None)
                if notice.target is not None:
                    if candidate is not None and self.mixture.same_notice(notice, candidate, control=True):
                        previous = notice
                    else:
                        self.mix_candidates[kind] = notice
                self.mix_notices[kind] = tick, previous
                return True, None
            same_window = (rearm if control and (previous.target is None or notice.target is None)
                           else self.mixture.cfg["assist"]["same_notice_seconds"])
            if (gap <= same_window
                    and self.mixture.same_notice(notice, previous, control=control)):
                self.mix_notices[kind] = tick, previous
                self.mix_candidates.pop(kind, None)
                return True, None
            if gap <= rearm:
                if control:
                    # 提示仍可见，等新名字稳定期间也要续上这一条的可见时刻。
                    self.mix_notices[kind] = tick, previous
                candidate = self.mix_candidates.get(kind)
                self.mix_candidates[kind] = notice
                if candidate is None or not self.mixture.same_notice(notice, candidate, control=control):
                    return False, None  # 提示还没消失就换了名字：两帧都看到新名字才再记。
        self.mix_candidates.pop(kind, None)
        if control and (seen is None or gap > rearm):
            # 先记出现时刻，名字要连续两帧一致后才用来判断换目标。
            if notice.target is not None:
                self.mix_candidates[kind] = notice
            notice = mixtape_recording.EventNotice(None)
        self.mix_notices[kind] = tick, notice
        return True, (mark or self.rec.mark)(kind)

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
            values.append((t, self._read_snip(snip, mix_counter)))

    def _read_snip(self, snip, mix_counter):
        try:
            if mix_counter:
                self._prepare_mixture()
                return {"kills": self.mixture.read_counter(self.hud, snip)}
            return self.hud.read_kp(snip)
        except Exception as e:  # noqa: BLE001 读一块出错不影响别的（也不影响记录）
            if mix_counter:
                self._say_once(f"录像：混合模式击杀计数读取失败（{type(e).__name__}）")
            return {}

    def _counter_events(self, values, mix_counter, mix_from_opening=False):
        events, said = [], []
        complete = True
        values = sorted(values, key=lambda item: item[0])
        for key, (kind, label) in COUNTERS.items():
            series = [(t, value.get(key)) for t, value in values]
            if mix_counter:
                if key != "kills":  # 混合模式的助攻由局内提示标记。
                    continue
                last_read = series[-1][1] if series else None
                raw_counts = [number for _, number in series if number is not None]
                series = list(mixtape_recording.stable_counts(series, self.mixture.cfg["counter_confirm_seconds"]))
            # 从横幅直接开录才可将首笔非零计数视为录像中的击杀。
            baseline = None if mix_counter and not mix_from_opening else 0
            found = count_events(series, self.rules["kills"]["max_jump"], baseline)
            if mix_counter:
                final_count = found[-1][1] if found else 0
                confirmed = [number for _, number in series]
                known = set(confirmed)
                complete = (bool(series) and last_read == final_count and series[-1][1] == final_count
                            and raw_counts == sorted(raw_counts)
                            and (baseline == 0 or series[0][1] == 0)
                            and all(value.get("kills") in known for _, value in values))
            events += [{"t": t, "kind": kind, key: k, "count": n} for t, k, n in found]
            if found:
                said.append(f"{len(found)} 次{label}")
        return events, said, complete

    def _read_for(self, seconds, *, mix_only=False):
        """读存下的击杀那一行，读 seconds 秒（至少一块）。允许在大厅之外只处理混合局。"""
        until = time.monotonic() + seconds
        while self.pending:
            index = next((i for i, job in enumerate(self.pending) if job.get("mix_counter")), None) if mix_only else 0
            if index is None or not self._read_kills(index, until) or time.monotonic() >= until:
                return  # 这一局没读完（没时间了），或者 MP4 还没拼好

    def _read_kills(self, index, until):
        job = self.pending[index]
        mix_counter = job.get("mix_counter", False)
        if mix_counter:
            self._prepare_mixture()  # 待补写的存档可能已经读完所有截图，只差生成标记。
        first = True
        while job["next"] < len(job["snips"]) and (first or time.monotonic() < until):
            first = False
            t, snip = job["snips"][job["next"]]
            job["values"].append((t, self._read_snip(snip, mix_counter)))
            job["next"] += 1
        # 先确认后台已交付片尾样本，再读取最终队列长度。
        if not job["finished"].is_set() or job["next"] < len(job["snips"]):
            return False
        self.pending.pop(index)
        self._drop_saved(job)
        if job["path"] is None or not Path(job["path"]).exists():  # MP4 没拼成，或者玩家已经在录像页删了
            return True
        from_opening = job.get("mix_from_opening", False)
        events, said, complete = self._counter_events(job["values"], mix_counter, from_opening)
        try:
            written = add_events(job["path"], events) if events else 0
        except OSError as e:
            self.log(f"录像：高光标记写不进去（{e}），保留整局")
            return True
        if written is None:
            self.log("录像：没有可写入的录像标记文件，保留整局")
            return True
        fully_written = written == len(events)
        if not fully_written:
            self.log(f"录像：部分标记落在成片之外，写入了 {written}/{len(events)} 条")
        elif written:
            self.log(f"录像：标上了 {'、'.join(said)}（读了 {len(job['values'])} 块右上角）")
        picked = job["keep_only"]
        if picked is not None:  # 只录高光：击杀、助攻都标上了，现在剪（几秒，放后台）
            keep_original = mix_counter and (not fully_written or picked.get("assist", {}).get("on", False))
            if mix_counter and picked.get("kill", {}).get("on"):
                keep_original |= (job.get("tail_failed", False) or not complete
                                  or not self._clips_cover_counter_changes(events, job["values"], picked["kill"]["before"]))
            if keep_original:
                self.log("录像：混合模式的高光范围未能全部核实，只剪已识别的高光，保留整局")
            self._background(lambda: self._keep_only(job, keep_original), "录像剪高光")
        elif job.get("keep_rules") is not None:  # 整局按条件保留：击杀、助攻读完以后看留不留
            # value 是 read_kp 一块的结果 {kills, assists}：读不出时该项是 None，整块出错时是 {}。
            # 已经读到满足条件的（吃鸡、击杀达标、击倒、助攻）就直接按 .json 里的事件判，不用管个别读不出的块；
            # 一件都没满足、又有块读不出来时才判断不了，整局留着（原则 4：读不出来不当作 0）
            rules = job["keep_rules"]
            unsure = mix_counter and (
                not fully_written or job.get("tail_failed", False) or not complete or set(rules["events"]) != {"kill"}
            )
            if not mix_counter and not highlights.matches_keep(events, rules):
                wanted = set(rules.get("events") or ()) & {"kill", "assist"}
                keys = [key for key, name in (("kills", "kill"), ("assists", "assist")) if name in wanted]
                unsure = bool(keys) and any(
                    not value or any(value.get(key) is None for key in keys)
                    for _, value in job["values"]
                )
            if unsure:
                self.log("录像：混合模式的整局数据无法核实，保留条件判断不了，整局留着" if mix_counter
                         else "录像：这一局有几次击杀 / 助攻没读出来，保留条件判断不了，整局留着")
            else:
                self._background(lambda: self._prune_unmatched(job), "录像按条件清理")
        return True

    @staticmethod
    def _clips_cover_counter_changes(events, values, before):
        """只有片段能覆盖上次看到旧计数以来的整段时间，才可以删原片。"""
        for event in events:
            tick = event["t"]
            prior = event["kills"] - event["count"]
            seen = max((t for t, reading in values if t <= tick and reading.get("kills") == prior), default=0)
            if tick - seen > before:
                return False
        return True

    # ---------- 停止记录时没读完的：存到硬盘上，下次接着读 ----------

    def _pending_dir(self):
        return self.data_dir / PENDING_DIR

    def _save_pending(self):
        """还没读完击杀的几局存到 recording_pending（每局一个 .npz：没读的那几块图、已经读出来的、剪高光要的设置），
        下次记录时 _load_pending 读回来，回到大厅接着读、接着剪。MP4 没拼成的、不是 Snip 的（测试）不存。"""
        saved = 0
        for job in self.pending:
            if job["path"] is None or not job["finished"].is_set() or not Path(job["path"]).exists():
                self._drop_saved(job)
                continue
            rest = job["snips"][job["next"]:]
            mix_counter = job.get("mix_counter", False)
            states = [{} if isinstance(snip, np.ndarray) else None for _, snip in rest] if mix_counter else [
                snip_state(snip) for _, snip in rest]
            if any(s is None for s in states):
                continue
            meta = {"version": 1, "path": str(job["path"]), "keep_only": job["keep_only"],
                    "keep_rules": job.get("keep_rules"),
                    "ffmpeg": None if job["ffmpeg"] is None else str(job["ffmpeg"]), "out_dir": str(job["out_dir"]),
                    "limit": job["limit"], "mix_counter": mix_counter, "values": [[t, v] for t, v in job["values"]],
                    "mix_from_opening": job.get("mix_from_opening", False), "tail_failed": job.get("tail_failed", False),
                    "snips": [{"t": t, **s} for (t, _), s in zip(rest, states)]}
            target = self._pending_dir() / (Path(job["path"]).stem + ".npz")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                with open(part, "wb") as f:  # 给文件对象：np.savez 不会自己在名字后面加 .npz
                    np.savez_compressed(f, meta=np.array(json.dumps(meta, ensure_ascii=False)),
                                        **{f"img{i}": snip if mix_counter else snip.img for i, (_, snip) in enumerate(rest)})
                os.replace(part, target)
                saved += 1
            except OSError as e:
                self.log(f"录像：没读完的击杀存不下（{e}），这一局的高光不剪了")
        if saved:
            self.log(f"录像：还有 {saved} 局的击杀没读完，下次打开游戏回到大厅时接着读"
                     + ("（只录高光的到时再剪）" if any(j["keep_only"] is not None for j in self.pending) else ""))

    def _load_pending(self):
        """上次停止记录时没读完的几局（_save_pending 存的）放回 pending 最前面。录像已经删了的、读不了的文件删掉。"""
        folder = self._pending_dir()
        files = sorted(folder.glob("*.npz")) if folder.is_dir() else []
        for f in files:
            try:
                with np.load(f, allow_pickle=False) as data:
                    meta = json.loads(data["meta"].item())
                    mix_counter = meta.get("mix_counter", False)
                    snips = [(s["t"], data[f"img{i}"] if mix_counter else snip_from(s, data[f"img{i}"]))
                             for i, s in enumerate(meta["snips"])]
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.log(f"录像：上次没读完的击杀读不回来（{f.name}：{e}），删掉")
                f.unlink(missing_ok=True)
                continue
            path = Path(meta["path"])
            if not path.exists():  # 玩家在录像页删了
                f.unlink(missing_ok=True)
                continue
            finished = threading.Event()
            finished.set()
            self.pending.append({"snips": snips, "next": 0, "values": [(t, v) for t, v in meta["values"]], "path": path,
                                 "finished": finished, "keep_only": meta["keep_only"],
                                 "keep_rules": meta.get("keep_rules"), "ffmpeg": meta["ffmpeg"],
                                 "out_dir": Path(meta["out_dir"]), "limit": meta["limit"], "saved": f,
                                 "mix_counter": mix_counter, "mix_from_opening": meta.get("mix_from_opening", False),
                                 "tail_failed": meta.get("tail_failed", False)})
        if self.pending:
            self.rules = self.rules or recorder.load_rules()
            self.log(f"录像：上次还有 {len(self.pending)} 局的击杀没读完，回到大厅时接着读")

    def _drop_saved(self, job):
        if job.get("saved"):
            Path(job["saved"]).unlink(missing_ok=True)
            job["saved"] = None

    def _keep_only(self, job, keep_original=False):
        if keep_original:
            highlights.keep_only(job["ffmpeg"], job["path"], job["keep_only"], log=self.log, keep_original=True)
        else:
            highlights.keep_only(job["ffmpeg"], job["path"], job["keep_only"], log=self.log)
        recorder.enforce_limit(job["out_dir"], job["limit"], log=self.log)

    def _prune_unmatched(self, job):
        highlights.prune_unmatched(job["path"], job["keep_rules"], log=self.log)
        recorder.enforce_limit(job["out_dir"], job["limit"], log=self.log)

    def _finish(self):
        rec, self.rec = self.rec, None
        self.mixed_finished = self.mix_mode is not None
        if self.covered is BANNER:  # 这一局录完了：下一局的横幅再录（结算画面都在收尾的几秒里也不怕，反馈版 #15）
            self.covered = None
        self.capture_stopped = getattr(rec, "capture_stopped", None)
        info = {"legend": self.legend_name} if self.legend_name else {}
        self.legend_name = self.stop_at = self.board_until = self.result_since = self.result_numbers = None
        if not self.genuine:  # 没看到开局画面、也没看到结算画面：多半是靶场，不留（不拼 MP4，在后台停下、删掉）
            self._reset_highlight_tracking()
            self.log("录像：这一段没看到开局画面、也没看到结算画面（多半是靶场），不留")
            self._background(rec.abort, "录像删掉靶场")
            return
        mix_counter = self.mix_mode == "counter"
        end_at = self.mix_end if mix_counter else None
        if mix_counter and end_at is None and self.mix_snips:
            end_at = rec.since_t0()  # 没看到终局时，不把片尾未覆盖的时段当成已核实。
        # 结果页可能晚二十多秒才出现。补查最后的本人界面，终局时刻仍用来核实原片是否可删。
        tail_at = self.mix_last_counter_at if self.mix_last_counter_at is not None else end_at
        geometry = self.mix_geometry
        snips = self.mix_snips if mix_counter else self.kp_snips if self.mix_mode is None else []
        values = self.mix_values if mix_counter else []
        job = {"snips": snips,
               "values": values, "next": len(values), "path": None,
               "mix_counter": mix_counter, "finished": threading.Event(),
               "mix_from_opening": self.mix_from_opening,
               "keep_only": self.keep_only, "keep_rules": self.keep_rules,
               "ffmpeg": getattr(rec, "ffmpeg", None), "out_dir": rec.out_dir,
               "limit": self.limit}
        needs_read = mix_counter or bool(job["snips"])
        if needs_read:
            self.pending.append(job)
        control = self.mix_mode == "control"
        feed = self.control_feed
        replay_assists = self.mix_replay_assists
        mixture = self.mixture
        self._reset_highlight_tracking()  # 本局的截图只由对应的收尾任务继续持有。
        if feed is not None:
            feed.keep_transition()
        has_feed = feed is not None and feed.names and (feed.notices or feed.losses)

        def align_events(start):
            if has_feed:
                try:
                    moved, added = feed.align(rec.events, start=start)
                    if moved:
                        self.log(f"录像：按控制击杀播报校准了 {moved} 个标记")
                    if added:
                        self.log(f"录像：按控制击杀播报补记了 {added} 个击杀")
                except Exception as e:  # 校时失败时仍保存原录像和评分标记
                    self.log(f"录像：控制击杀时间校准未完成（{e}）")
            if replay_assists:
                try:
                    added = mixture.add_replay_assists(rec.events, replay_assists, start)
                    if added:
                        self.log(f"录像：按击杀回放补记了 {added} 个助攻")
                except Exception as e:  # 读不到名字时仍保存录像和已确认标记
                    self.log(f"录像：击杀回放中的助攻核对未完成（{e}）")
            rec.events.sort(key=lambda event: event["t"])

        def work():
            try:
                job["path"] = path = (rec.finish(info, align_events=align_events)
                                      if has_feed or replay_assists
                                      else rec.finish(info))
                if path is not None:
                    if tail_at is not None:
                        try:
                            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
                            tail = self.mixture.tail_cells(job["ffmpeg"], path, meta, tail_at, geometry)
                            if not tail:
                                raise ValueError("片尾没有读到个人击杀栏")
                            job["snips"].extend(tail)
                            if end_at is None or tail[-1][0] < end_at:
                                job["tail_failed"] = True
                                self.log("录像：个人击杀栏未核实到终局时刻，保留整局")
                        except (OSError, ValueError, cv2.error) as e:
                            job["tail_failed"] = True
                            self.log(f"录像：没能补读最后本人界面附近的计数（{e}），继续用已捕获的事件")
                    if job["keep_only"] is not None and not needs_read:
                        # 控制的个人击杀和助攻都没有可核验整局的计数。
                        keep_original = control and any(job["keep_only"].get(kind, {}).get("on")
                                                        for kind in ("kill", "assist"))
                        if keep_original:
                            self.log("录像：控制模式的高光范围未能全部核实，只剪已识别的高光，保留整局")
                        self._keep_only(job, keep_original)
                    else:
                        if job["keep_rules"] is not None and not needs_read:
                            if control:
                                self.log("录像：控制模式的整局数据无法核实，保留整局")
                            else:
                                highlights.prune_unmatched(path, job["keep_rules"], log=self.log)
                        recorder.enforce_limit(job["out_dir"], job["limit"], log=self.log)
            finally:
                job["finished"].set()

        self._background(work, "录像拼 MP4")
