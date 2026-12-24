"""仅两名参与者的复盘会话。link 是已隔离的双向通道，不能接到面板 HTTP 或信令中继。"""

import re
import secrets
from time import monotonic

from recording_alignment import AlignmentError
from recording_room_match import decode, number, parse_query, public_query, require, verify, windows

LIFETIME = 900
LEASE = 15


class Room:
    """每端一个。只有本机面板能调用授权方法，收到消息只能推进对端的步骤。"""

    def __init__(self, link, host):
        self.link = link
        self.host = host
        self.sid = secrets.token_hex(16) if host else ""
        self.guest = "" if host else secrets.token_hex(16)
        self.code = ""
        self.state = "select" if host else "joining"
        self.sent = self.received = self.attempts = 0
        self.expires = monotonic() + LIFETIME
        self.last_rx = self.last_tx = monotonic()
        self.query = self.offer = self.result = None
        self.local = self.remote = None
        self.mine = self.theirs = None
        self.game = self.audio = False
        self.closed = False
        self.local_sdp = self.remote_sdp = None

    def _send(self, op, data=None):
        require(not self.closed and monotonic() < self.expires)
        self.sent += 1
        self.link.send(dict(room=self.sid, guest=self.guest, seq=self.sent, op=op, data=data))
        self.last_tx = monotonic()

    def create(self, query, game):
        require(self.state == "select")
        self.query = parse_query(public_query(query))
        self.game = game
        self.code = f"{secrets.randbelow(100_000_000):08d}"
        self.state = "waiting"

    def join(self, code):
        require(self.state == "joining" and not self.sent and re.fullmatch("[0-9]{8}", code))
        self._send("join", code)

    def approve(self):
        require(self.state == "request")
        self._send("approve")
        self.state = "authorize"

    def publish(self):
        require(self.state == "authorize")
        self._send("query", public_query(self.query))
        self.state = "finding"

    def propose(self, start, length, rough, game):
        require(self.state == "candidate")
        self.offer = dict(start=start, length=length, rough=rough, game=game)
        self.segments = windows(self.query, self.offer)
        self.game = game
        self._send("offer", self.offer)
        self.state = "proposed"

    def accept(self):
        require(self.state == "consent")
        self.audio = self.game and self.offer["game"]
        self._send("accept", self.audio)
        self.state = "analyzing"

    def features(self, data):
        require(self.state == "analyzing" and self.local is None)
        self.local = decode(data, self.segments, self.audio)
        self._send("features", data)
        self._compare()

    def _compare(self):
        if self.local is None or self.remote is None:
            return
        left, right = (self.local, self.remote) if self.host else (self.remote, self.local)
        self.result = verify(self.query, self.offer, self.segments, left, right)
        self.local = self.remote = None
        self._send("verified", self.result)
        self.state = "verifying"

    def share(self, game):
        require(self.state == "confirm" and self.mine is None and (not game or self.game))
        self._send("share", game)
        self.mine = game
        if self.theirs is not None:
            self.state = "ready"

    def close(self, reason="leave"):
        if not self.closed and self.guest and monotonic() < self.expires:
            try:
                self._send(reason)
            except (OSError, ValueError, AlignmentError):
                pass
        self.local_sdp = self.remote_sdp = None
        self.closed = True
        self.state = "closed"
        self.code = ""
        self.local = self.remote = self.result = self.mine = self.theirs = None
        self.query = self.offer = None

    def pump(self):
        try:
            self._drain()
        except Exception:
            self.close()
            raise

    def _drain(self):
        now = monotonic()
        if self.closed or now >= self.expires:
            raise AlignmentError("房间已过期，请重新创建。")
        if self.guest and now - self.last_rx > LEASE:
            raise AlignmentError("对方已离线或邀请已失效。")
        for _ in range(32):
            msg = self.link.receive()
            if msg is None:
                break
            self._receive(msg)
        else:
            raise AlignmentError("房间消息过多，已停止。")
        if monotonic() >= self.expires:
            raise AlignmentError("房间已过期，请重新创建。")
        if self.guest and self.sid and now - self.last_tx >= 4:
            self._send("ping")

    def _receive(self, msg):
        require(isinstance(msg, dict) and set(msg) == {"room", "guest", "seq", "op", "data"})
        sid, guest, seq, op, data = (msg[k] for k in ("room", "guest", "seq", "op", "data"))
        require(type(seq) is int and seq > 0 and re.fullmatch("[a-f0-9]{32}", guest))
        if op == "join":
            if not self.host or guest == self.guest:
                return
            valid = (self.state == "waiting" and seq == 1 and sid == "" and isinstance(data, str)
                     and data.isascii() and secrets.compare_digest(self.code, data))
            if not valid:
                self.link.send(dict(room="", guest=guest, seq=1, op="denied", data=None))
                self.attempts += 1
                if self.attempts >= 5 and self.state == "waiting":
                    raise AlignmentError("加入尝试过多，请重新创建房间。")
                return
            self.guest, self.code = guest, ""
            self.state = "request"
            self._send("pending", self.expires - monotonic())
        elif guest != self.guest or not self.guest:
            return
        elif self.state == "joining" and op == "pending":
            require(re.fullmatch("[a-f0-9]{32}", sid))
            require(number(data, 0, LIFETIME))
            # 从本端发出申请开始计时，排队和传输不会延长房间有效期。
            self.expires = min(self.expires, self.last_tx + data)
            self.sid = sid
            self.state = "pending"
        elif sid != self.sid and not (op == "leave" and not sid and self.state == "request"):
            return
        elif seq <= self.received:
            return
        else:
            require(seq == self.received + 1)
            self._apply(op, data)
        require(seq == self.received + 1)
        self.received = seq
        self.last_rx = monotonic()

    def signal(self, sdp, *, incoming=False):
        # 一次协商，收集完成的候选随 SDP 发送。仅允许一个数据连接，房主发起。
        require(self.state == "ready" and isinstance(sdp, str) and sdp.isascii()
                and len(sdp) <= 32768 and sdp.startswith("v=0\r\n")
                and sdp.count("\nm=") == 1 and "\nm=application " in sdp
                and "webrtc-datachannel" in sdp and "a=fingerprint:" in sdp)
        if incoming:
            require((not self.host or self.local_sdp) and self.remote_sdp in (None, sdp))
            self.remote_sdp = sdp
        else:
            require((self.host or self.remote_sdp) and self.local_sdp in (None, sdp))
            if not self.local_sdp:
                self._send("signal", sdp)
                self.local_sdp = sdp

    def _apply(self, op, data):
        if op == "denied":
            raise AlignmentError("邀请码错误、已过期或房间已满。")
        if op == "reject":
            raise AlignmentError("房主拒绝了加入请求。")
        if op == "leave":
            raise AlignmentError("对方已退出，授权已撤销。")
        if op == "signal":
            self.signal(data, incoming=True)
            return
        if op == "ping":
            return
        if op == "approve" and self.state == "pending":
            self.state = "joined"
        elif op == "query" and self.state == "joined":
            self.query = parse_query(data)
            self.state = "search"
        elif op == "offer" and self.state == "finding":
            self.segments = windows(self.query, data)
            self.offer = data
            self.state = "consent"
        elif op == "accept" and self.state == "proposed":
            require(type(data) is bool and (not data or self.game))
            self.audio = data
            self.state = "analyzing"
        elif op == "features" and self.state == "analyzing":
            require(self.remote is None and isinstance(data, list))
            self.remote = decode(data, self.segments, self.audio)
            self._compare()
        elif op == "verified" and self.state == "verifying":
            require(data == self.result)
            self.state = "confirm"
        elif op == "share" and self.state == "confirm" and self.theirs is None:
            require(type(data) is bool and (not data or not self.host or self.offer["game"]))
            self.theirs = data
            if self.mine is not None:
                self.state = "ready"
        else:
            raise AlignmentError("双方进度不一致，已停止分享。")

    def handoff(self):
        """只返回时间和轨道策略。面板在每次读取前另行复核本机身份、原片版本和撤销消息。"""
        self.pump()
        require(self.state == "ready" and self.mine is not None and self.theirs is not None)
        a, b = (self.mine, self.theirs) if self.host else (self.theirs, self.mine)
        return dict(self.result, game_a=a, game_b=b)
