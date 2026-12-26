"""双人复盘实验入口。面板只操作本机一端，工作线程不持有发送权限。"""

import secrets
import threading
from dataclasses import replace
from time import monotonic

from flask import copy_current_request_context, current_app, request

import app_settings
import panel_recordings as panel
import recording_alignment_media as media
import recording_matching as matching
from recording_alignment import AlignmentError
from recording_room import LEASE, Room
from recording_room_media import BLOCK, RATES, Clip, segment
from recording_room_match import extract, require, span

_lock = threading.RLock()
_active = None
_attempts = []


def _account():
    view = panel.account_view()
    if view["all"]:
        raise AlignmentError("请先切换到一个具体的游戏账号。")
    return panel.db_path(), view["account_id"], tuple(a["id"] for a in view["accounts"])


def _find(query, worker):
    cards, _, _ = panel._account_scope_cards(panel.groups(panel.attach_matches(panel.entries())))
    worker.check()
    ids, short = matching.candidates(query, cards)
    if not ids:
        if short:
            raise AlignmentError("没有共同覆盖足够长的整局录像。")
        if any(map(panel._duo_clips, cards)):
            raise AlignmentError("未找到可用整局，高光和剪辑不能用于复盘。")
        raise AlignmentError("未找到时间相近的整局录像。")
    stamps = {c["id"]: c["duo_stamp"] for c in cards}
    return {rid: stamps[rid] for rid in ids[:matching.SEARCH["limit"]]}, len(ids)


def _inspect(rid, expected, worker):
    source = media.source(*panel._search_file(rid))
    video, side = source.revision
    if expected and expected != (video[2], video[3], (side[1], side[3], side[2])):
        raise AlignmentError("候选录像已变化，请重新查找。")
    size, track = worker._run(source)
    return rid, source, size, track, panel.load(source.path)


class Session:
    def __init__(self, link, host):
        self.account = _account()
        self.room = Room(link, host)
        self.key = secrets.token_hex(16)
        self.cancel = threading.Event()
        self.last = monotonic()
        self.choices = {}
        self.clip = self.encoder = self.task = None
        self.parts = {}
        self.serial = 0
        self.total = 0
        self.selected = self.thread = self.output = None

    def expire(self):
        while not self.cancel.wait(2):
            with _lock:
                if monotonic() - self.last > LEASE or monotonic() >= self.room.expires:
                    self.close()
                    return

    def close(self, reason="leave"):
        global _active
        self.cancel.set()
        self.parts.clear()
        self.clip = None
        if _active is self:
            _active = None
        self.room.close(reason)
        self.selected = self.output = None
        self.choices.clear()

    def check(self):
        if (self.cancel.is_set() or current_app.config.get("DUO_LINK") is not self.room.link
                or monotonic() - self.last > LEASE or self.account != _account()
                or app_settings.get(panel.DUO_KEY) is not True or monotonic() >= self.room.expires):
            raise AlignmentError("房间已过期或账号已变更。")
        if self.selected:
            rid, src, *_ = self.selected
            path, _, stamp = panel._duo_file(rid, analyze=True)
            if (path, stamp) != (src.path, src.revision):
                raise AlignmentError("录像已变化，分享已撤销。")

    def start(self, fn, *args):
        ffmpeg = panel._ffmpeg()
        if not ffmpeg:
            raise AlignmentError("找不到 FFmpeg，无法核对录像。")

        @copy_current_request_context
        def run():
            try:
                worker = media.Analysis(ffmpeg, self.cancel, timeout=matching.SEARCH["seconds"])
                value = fn(*args, worker=worker)
                worker.check()
                self.output = value
            except AlignmentError as exc:
                self.output = exc
            except Exception:
                self.output = AlignmentError("无法分析录像，请检查文件和权限。")

        with panel._duo_lock:
            if panel._analysis_busy():
                raise AlignmentError("上一项分析尚未结束，请稍后重试。")
            self.thread = panel._room_thread = threading.Thread(target=run, name="duo-room", daemon=True)
            self.thread.start()

    def advance(self):
        room = self.room
        self.check()
        room.pump()
        if self.thread and not self.thread.is_alive():
            value, self.output, self.thread = self.output, None, None
            if isinstance(value, Exception):
                raise value
            if room.state == "searching":
                self.choices, self.total = value
                room.state = "choose"
            elif room.state == "inspecting":
                self.selected = value
                self.check()
                room.state = "select" if room.host else "candidate"
            elif room.state == "analyzing":
                room.features(value)
        if room.state == "analyzing" and room.local is None and not self.thread:
            _, src, size, track, _ = self.selected
            self.start(extract, src, size, track if room.audio else None, room.segments, room.host)

    def action(self, op, form):
        room = self.room
        if op == "poll":
            return
        if op == "inspect":
            rid = form.get("id")
            require((room.host and room.state == "select") or
                    (room.state in ("choose", "candidate") and rid in self.choices))
            self.selected = None
            room.state = "inspecting"
            self.start(_inspect, rid, self.choices.get(rid))
        elif op == "signal":
            room.signal(form.get("sdp"))
        elif op == "join":
            room.join(form.get("code", ""))
        elif op == "approve":
            room.approve()
        elif op == "publish":
            room.publish()
        elif op == "find":
            require(room.state == "search")
            room.state = "searching"
            self.start(_find, room.query)
        elif op == "accept":
            room.accept()
        elif op in ("create", "offer", "share"):
            require(self.selected and form.get("version") == self.version())
            _, src, _, track, card = self.selected
            game = form.get("game") == "1"
            require(not game or track is not None)
            if op == "share":
                require(room.state == "confirm")
                result = room.result
                require(form.get("start", type=float) == result["a" if room.host else "b"]
                        and form.get("length", type=float) == result["duration"])
                room.share(game)
                return
            start, length = span(form.get("start", type=float), form.get("length", type=float), src.duration)
            if op == "create":
                room.create(matching.query(src, card, start, length), game)
            else:
                require(room.state == "candidate")
                room.propose(start, length, round(src.start-room.query.origin, 6), game)
        else:
            raise AlignmentError("房间操作无效。")

    def version(self):
        src = self.selected[1]
        return panel._duo_version(src.path, src.revision)

    def view(self):
        r = self.room
        result = dict(key=self.key, host=r.host, state=r.state, code=r.code, game=r.game,
                      mine=r.mine, theirs=r.theirs, result=r.result, busy=self.thread is not None)
        if r.state == "ready":
            result.update(channel=r.sid + r.guest, sdp=r.remote_sdp)
        if r.query:
            result.update(start=r.query.start, length=r.query.length, time=r.query.origin+r.query.start)
        if r.offer:
            result.update(b=r.offer["start"], seconds=r.offer["length"], audio=r.game and r.offer["game"])
        if r.state in ("choose", "candidate"):
            result.update(choices=list(self.choices), total=self.total)
        if self.selected:
            rid, src, _, track, _ = self.selected
            result.update(id=rid, version=self.version(), duration=src.duration, hasGame=track is not None)
            if not r.host:
                result["rough"] = round(src.start-r.query.origin, 6)
        return result


def _part(session, op, form):
    """一个生产者。代号只用于丢弃迟到的面板请求，授权始终来自当前房间。"""
    room = session.room
    serial = form.get("serial", type=int)
    require(serial is not None and 0 < serial < 2**31)
    if serial < session.serial:
        return dict(stale=True)
    index = form.get("index", type=int)
    duration = room.result["duration"]
    lo, hi = segment(index, duration)
    origin = room.result["a" if room.host else "b"]
    start, end = round(origin + lo, 6), round(origin + hi, 6)
    _, src, track = authorize_chunk(session.key, start, end, game=room.mine)
    require(not room.mine or track is not None)
    if op == "cancelPart":
        session.serial = serial + 1
        if session.clip:
            session.clip.done.set()
        session.task = None
        return dict(cancelled=True)
    if op == "prepare":
        rate = form.get("rate", type=int)
        require(rate in RATES)
        if serial > session.serial or session.task is None:
            session.serial = serial
            session.task = None
            if session.clip:
                session.clip.done.set()
                if session.clip.thread and session.clip.thread.is_alive():
                    return dict(preparing=True)
            session.clip = None
            session.task = (index, rate)
        require(session.task == (index, rate))
        if index not in session.parts:
            if session.clip is None:
                session.clip = Clip(session.cancel, (rate, not lo, hi == duration), session.encoder)
                session.clip.deadline = min(room.expires, monotonic() + 30)
            info = session.clip.prepare(panel._ffmpeg(), src, start, round(hi - lo, 6))
            if info.get("preparing"):
                return info
            authorize_chunk(session.key, start, end, game=room.mine)
            session.encoder = session.clip.encoder
            data = session.clip.encoded
            while sum(len(item[1]) for item in session.parts.values()) + len(data) > 24 * 1024**2:
                del session.parts[next(iter(session.parts))]
            session.parts[index] = (dict(info, rate=rate, lo=lo, hi=hi), data)
        session.parts[index] = session.parts.pop(index)
        return session.parts[index][0]
    require(serial == session.serial and session.task and session.task[0] == index and index in session.parts)
    info, data = session.parts[index]
    offset, length = form.get("offset", type=int), form.get("length", type=int)
    require(offset is not None and length is not None and 0 <= offset < info["size"]
            and 0 < length <= min(BLOCK, info["size"] - offset))
    block = data[offset:offset + length]
    authorize_chunk(session.key, start, end, game=room.mine)
    return block


def _media(session, op, form):
    # 时间、声音策略只取服务端的最终决定。字节位置不能映射为更小的原片区间。
    room = session.room
    require(room.state == "ready" and room.local_sdp and room.remote_sdp)
    if "serial" in form:
        require(session.serial or session.clip is None)
        return _part(session, op, form)
    require(not session.serial and op != "cancelPart")
    start = room.result["a" if room.host else "b"]
    duration = room.result["duration"]
    end = round(start + duration, 6)
    _, source, track = authorize_chunk(session.key, start, end, game=room.mine)
    require(not room.mine or track is not None)
    if op == "prepare":
        if session.clip is None:
            session.clip = Clip(session.cancel)
        return session.clip.prepare(panel._ffmpeg(), source, start, duration)
    require(session.clip is not None)
    data = session.clip.read(form.get("offset", type=int), form.get("length", type=int))
    authorize_chunk(session.key, start, end, game=room.mine)
    return data


def stop():
    with _lock:
        clip = _active.clip if _active else None
        if _active:
            _active.close()
    if clip and clip.thread:
        clip.thread.join(timeout=2)


def handle():
    global _active
    link = current_app.config.get("DUO_LINK")
    if link is None or app_settings.get(panel.DUO_KEY) is not True:
        panel.abort(404)
    form = request.form
    op, key = form.get("op"), form.get("key")
    with _lock:
        try:
            if not key and op in ("inspect", "join"):
                if _active:
                    return dict(error="本机已有复盘房间，请先退出。")
                if op == "join":
                    now = monotonic()
                    _attempts[:] = [t for t in _attempts if now-t < 60]
                    if len(_attempts) >= 5:
                        return dict(error="尝试过多，请稍后再试。")
                    _attempts.append(now)
                _active = Session(link, op == "inspect")
                threading.Thread(target=_active.expire, name="duo-expiry", daemon=True).start()
            elif not _active or key != _active.key:
                return dict(error="会话已失效，请重新加入。")
            elif op in ("prepare", "block", "cancelPart"):
                return _media(_active, op, form)
            elif op in ("leave", "reject"):
                _active.close("reject" if op == "reject" and _active.room.state == "request" else "leave")
                return dict(state="closed")
            else:
                # 拒绝先发来的确认指令，不能靠这次请求收取消息后顺带授权。
                before = _active.room.state
                _active.advance()
                require(op == "poll" or before == _active.room.state)
            _active.last = monotonic()
            _active.action(op, form)
            return _active.view()
        except Exception as exc:
            if _active:
                _active.close()
            return dict(error=str(exc) if isinstance(exc, AlignmentError) else "录像或会话已失效，已撤销授权。")


def authorize_chunk(key, start, end, *, game=False):
    """PR5 本机出口。在新面板请求上下文逐片调用，时间为本机原片秒，轨号 None 表示强制静音。"""
    with _lock:
        s = _active
        require(s and key == s.key)
        try:
            s.check()
            plan = s.room.handoff()
            lo = plan["a" if s.room.host else "b"]
            require(lo <= start < end <= round(lo + plan["duration"], 6) and (not game or s.room.mine))
            track = s.selected[3] if game else None
            return plan, replace(s.selected[1], game=track), track
        except Exception:
            s.close()
            raise AlignmentError("分享未就绪或授权已失效。") from None
