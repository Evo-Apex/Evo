"""HLS 中转（hls_relay.py：看直播页播 B站时，把 HLS 的播放列表和一段一段的 TS 接成一条流）。
不联网：播放列表和视频段都是这里拼出来的。

- 读播放列表：段的地址（相对的、带参数的）、多档的目录、写了结束；别的站的地址不要；fMP4 的、不是播放列表的报错
- 认编码：TS 开头的节目表里是 H.264 还是 H.265
- 中转：从最新的几段开始、之后新出现的段按顺序接上，不重复、不缺；不是 TS、不是 H.264、没有视频：一开始就报错
- 几段同时下载：同时最多 parallel 段，后面的先下好也按顺序发
- 出错：第一个服务器不行换下一个；播放列表取不到就重新要地址，连着几次不行才结束；有一段没取到就跳过；
  很久没有新的段（下播了）、播放列表写了结束、外面叫停：结束

运行：python tests/test_hls_relay.py
"""

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import hls_relay
from flv_relay import RelayError

BASE = "https://d1.bilivideo.com/live-bvc/1/live_x.m3u8?expires=1&sign=aaa"
OTHER = "https://d1b.bilivideo.com/live-bvc/1/live_x.m3u8?expires=1&sign=bbb"


def packet(pid, payload, start=True):
    head = bytes((0x47, (0x40 if start else 0) | (pid >> 8), pid & 0xFF, 0x10))
    return (head + payload + b"\xff" * 188)[:188]


def segment(number, video=0x1B, size=6):
    """假的一段 TS：节目总表 + 节目表（画面的编码是 video、声音是 AAC）+ 几个带着段号的包。"""
    pat = b"\x00\x00\xb0\x0d\x00\x01\xc1\x00\x00" + b"\x00\x01\xe1\x00" + b"\x00\x00\x00\x00"
    streams = bytes((video, 0xE1, 0x01, 0xF0, 0x00, 0x0F, 0xE1, 0x02, 0xF0, 0x00))
    pmt = b"\x00\x02\xb0" + bytes((9 + len(streams) + 4,)) + b"\x00\x01\xc1\x00\x00\xe1\x01\xf0\x00" + streams + b"\x00\x00\x00\x00"
    return packet(0, pat) + packet(0x100, pmt) + b"".join(packet(0x101, bytes((0, number & 0xFF, n)), False) for n in range(size))


def playlist(numbers, ended=False, prefix="live_x/"):
    lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:3", "#EXT-X-MEDIA-SEQUENCE:1"]
    for n in numbers:
        lines += ["#EXTINF:2.987,", f"{prefix}{n}.ts?expires=1&sign=s{n}"]
    return "\n".join(lines + (["#EXT-X-ENDLIST"] if ended else [])) + "\n"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Net:
    """假的平台：lists 是每次取播放列表时依次给的内容（最后一份一直给下去）；记下取过什么。"""

    def __init__(self, lists, broken=(), video=0x1B, bad_segments=()):
        self.lists, self.broken, self.video, self.bad_segments = list(lists), set(broken), video, set(bad_segments)
        self.asked, self.resolved = [], 0

    def open_playlist(self):
        self.resolved += 1
        return [BASE, OTHER]

    def fetch(self, url):
        self.asked.append(url)
        host = url.split("/")[2]
        if host in self.broken:
            raise OSError(f"连不上 {host}")
        if ".m3u8" in url:
            text = self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
            if isinstance(text, Exception):
                raise text
            return text.encode("utf-8")
        number = int(url.split("/")[-1].split(".")[0])
        if number in self.bad_segments:
            raise OSError("HTTP 404")
        return segment(number, self.video)


def run(net, **more):
    clock = Clock()
    events = []
    relay = hls_relay.HlsRelay(net.open_playlist, net.fetch, clock=clock, sleep=clock.sleep, spawn=lambda fn: fn(),
                               on_event=events.append, **more)
    relay.start()
    return b"".join(relay.stream()), relay, events


def numbers(data):
    """接出来的流里每个视频包是第几段的（每段 6 个包；每段开头那两个表不算）。"""
    out = []
    for off in range(0, len(data), 188):
        pid = ((data[off + 1] & 0x1F) << 8) | data[off + 2]
        if pid == 0x101:
            out.append(data[off + 5])
    return out


def error(net, **more):
    try:
        run(net, **more)
    except RelayError as e:
        return e.code
    return None


def parse_checks(out):
    found = hls_relay.parse_playlist(playlist([7, 8]) + "https://evil.example/x.ts\nhttp://d1.bilivideo.com/plain.ts\n", BASE)
    out["读播放列表：段的地址接在播放列表的地址后面、带着自己的参数；别的站的、不是 https 的不要"] = (
        found["segments"] == [("/live-bvc/1/live_x/7.ts", "https://d1.bilivideo.com/live-bvc/1/live_x/7.ts?expires=1&sign=s7"),
                              ("/live-bvc/1/live_x/8.ts", "https://d1.bilivideo.com/live-bvc/1/live_x/8.ts?expires=1&sign=s8")]
        and found["variants"] == [] and found["ended"] is False)
    master = hls_relay.parse_playlist("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nhttps://cn-a.bilivideo.com/hi.m3u8?x=1\n"
                                      "#EXT-X-STREAM-INF:BANDWIDTH=2\nhttps://other.example/lo.m3u8\n", BASE)
    out["多档的目录：给出各档的地址（同一个站的）；写了结束的认得出"] = (
        master["variants"] == ["https://cn-a.bilivideo.com/hi.m3u8?x=1"] and master["segments"] == []
        and hls_relay.parse_playlist(playlist([1], ended=True), BASE)["ended"] is True)
    codes = []
    for text in ("<html>", "", "#EXTM3U\n#EXT-X-MAP:URI=\"init.mp4\"\n#EXTINF:1,\n1.m4s\n"):
        try:
            hls_relay.parse_playlist(text, BASE)
            codes.append(None)
        except RelayError as e:
            codes.append(e.code)
    out["不是播放列表、是 fMP4 的：报错"] = codes == ["upstream", "upstream", "not_ts"]
    out["认编码：节目表里画面是 H.264 还是 H.265；不是 TS 的读不出来"] = (
        hls_relay.video_types(segment(1)) == [0x1B, 0x0F] and hls_relay.video_types(segment(1, 0x24)) == [0x24, 0x0F]
        and hls_relay.video_types(b"FLV" + b"\x00" * 400) is None and hls_relay.video_types(b"") is None)


def relay_checks(out):
    net = Net([playlist([1, 2, 3, 4]), playlist([3, 4, 5]), playlist([3, 4, 5]), playlist([5, 6], ended=True)])
    data, relay, events = run(net)
    out["从最新的 3 段开始，之后新出现的段按顺序接上，不重复、不缺；播放列表写了结束就结束"] = (
        numbers(data) == [n for n in (2, 3, 4, 5, 6) for _ in range(6)] and relay.segments == 5 and relay.closed
        and len(data) == 5 * len(segment(1)) and net.resolved == 1 and relay.mimetype == "video/mp2t")
    out["一开始就确认：不是 H.264、不是 TS、播放列表里没有视频、取不到地址，都报错，不发视频"] = (
        error(Net([playlist([1, 2])], video=0x24)) == "not_h264"
        and error(Net(["#EXTM3U\n#EXT-X-MAP:URI=\"a\"\n"])) == "not_ts" and error(Net([playlist([])])) == "upstream"
        and error(Net([playlist([1])], broken=("d1.bilivideo.com", "d1b.bilivideo.com"))) == "upstream"
        and error(Net([playlist([1, 2])], bad_segments=(1,)), back=2) == "upstream")
    held, order = [], []
    net = Net([playlist([1, 2, 3, 4, 5]), playlist([1, 2, 3, 4, 5], ended=True)])
    clock = Clock()
    relay = hls_relay.HlsRelay(net.open_playlist, net.fetch, back=5, parallel=2, clock=clock, sleep=clock.sleep, spawn=held.append)

    def tick(seconds):  # 等的时候把后台的下载做掉：后开始的先做完
        clock.now += seconds
        order.append(len(held))
        while held:
            held.pop()()

    relay.sleep = tick
    relay.start()
    data = b"".join(relay.stream())
    out["几段同时下载：同时最多 parallel 段；后面的先下好，也按顺序发"] = (
        numbers(data) == [n for n in (1, 2, 3, 4, 5) for _ in range(6)] and max(order) == 2)
    net = Net([playlist([1, 2, 3]), playlist([2, 3, 4], ended=True)], broken=("d1.bilivideo.com",))
    data, relay, events = run(net)
    out["第一个服务器连不上：换下一个，照样接得上"] = (
        numbers(data) == [n for n in (1, 2, 3, 4) for _ in range(6)] and all("d1b." in url for url in net.asked[1:]))
    net = Net([playlist([1, 2]), OSError("HTTP 403"), OSError("HTTP 403"), playlist([2, 3]), playlist([3, 4], ended=True)])
    data, relay, events = run(net)
    out["播放列表取不到（地址过期）：重新要地址，接着播，不重复"] = (
        numbers(data) == [n for n in (1, 2, 3, 4) for _ in range(6)] and net.resolved >= 2
        and any("重新要地址" in text for text in events))
    net = Net([playlist([1, 2]), OSError("HTTP 404")])
    data, relay, events = run(net, retries=3)
    out["一直取不到：试几次就结束，不会没完没了"] = (
        numbers(data) == [n for n in (1, 2) for _ in range(6)] and net.resolved == 4 and "接不上了" in events[-1])
    net = Net([playlist([1, 2, 3]), playlist([3, 4, 5], ended=True)], bad_segments=(4,))
    data, relay, events = run(net)
    out["有一段没取到：跳过它，后面的照常发"] = (
        numbers(data) == [n for n in (1, 2, 3, 5) for _ in range(6)] and any("有一段没取到" in text for text in events))
    net = Net([playlist([1, 2])])
    data, relay, events = run(net, stale=10)
    out["很久没有新的段（主播下播了）：结束"] = (
        numbers(data) == [n for n in (1, 2) for _ in range(6)] and "没有新的视频" in events[-1] and relay.closed)
    net = Net([playlist([1, 2, 3]), playlist([2, 3, 4]), playlist([3, 4, 5]), playlist([4, 5, 6])])
    clock = Clock()
    relay = hls_relay.HlsRelay(net.open_playlist, net.fetch, clock=clock, sleep=clock.sleep, spawn=lambda fn: fn())
    relay.start()
    got = []
    for chunk in relay.stream():
        got.append(chunk)
        if len(got) == 4:
            relay.close()
    out["外面叫停（换人、关页面）：马上停"] = len(got) == 4 and relay.closed
    # 仍在下载队列非空时提前中断 验证 finally 清空未发分片与待下队列
    held_jobs = []
    pending_net = Net([playlist([1, 2, 3, 4, 5])])
    pending_clock = Clock()
    pending_relay = hls_relay.HlsRelay(
        pending_net.open_playlist, pending_net.fetch, back=5, parallel=2,
        clock=pending_clock, sleep=pending_clock.sleep,
        spawn=lambda fn: fn() if len(held_jobs) == 0 and held_jobs.append(True) is None else None,
    )
    pending_relay.start()
    had_pending_before_close = False
    for _chunk in pending_relay.stream():
        had_pending_before_close = bool(pending_relay._queue) and bool(pending_relay._jobs)
        pending_relay.close()
    out[f"中转提前中断时立刻清空非空队列与待发分片（had_pending={had_pending_before_close}, first={len(pending_relay._first)}, queue={len(pending_relay._queue)}, jobs={len(pending_relay._jobs)}）"] = (
        had_pending_before_close and pending_relay._first == b""
        and not pending_relay._queue and not pending_relay._jobs)
    # start 失败路径同样清空预下载分片缓冲
    fail_net = Net([playlist([1, 2, 3, 4])], video=0x24)
    fail_clock = Clock()
    fail_relay = hls_relay.HlsRelay(
        fail_net.open_playlist, fail_net.fetch, back=4, parallel=2,
        clock=fail_clock, sleep=fail_clock.sleep, spawn=lambda fn: fn(),
    )
    try:
        fail_relay.start()
    except RelayError:
        pass
    out[f"start 校验失败时立刻清空预下载分片缓冲（queue={len(fail_relay._queue)}, jobs={len(fail_relay._jobs)}）"] = (
        fail_relay.closed and fail_relay._first == b"" and not fail_relay._queue and not fail_relay._jobs)
    # start 遇意外非 RelayError 异常时同样清空预下分片
    boom_net = Net([playlist([1, 2, 3, 4])])
    boom_clock = Clock()
    boom_relay = hls_relay.HlsRelay(
        boom_net.open_playlist, boom_net.fetch, back=4, parallel=2,
        clock=boom_clock, sleep=boom_clock.sleep, spawn=lambda fn: fn(),
    )
    orig_video_types = hls_relay.video_types
    hls_relay.video_types = lambda _d: (_ for _ in ()).throw(RuntimeError("unexpected"))
    try:
        try:
            boom_relay.start()
        except RuntimeError:
            pass
    finally:
        hls_relay.video_types = orig_video_types
    out[f"start 遇意外异常时立刻清空预下载缓冲（closed={boom_relay.closed}, queue={len(boom_relay._queue)}, jobs={len(boom_relay._jobs)}）"] = (
        boom_relay.closed and boom_relay._first == b"" and not boom_relay._queue and not boom_relay._jobs)
    # start 成功后在进入 stream 前被 close 不再吐出陈旧首片且清空缓冲
    closed_net = Net([playlist([1, 2, 3, 4])])
    closed_clock = Clock()
    closed_relay = hls_relay.HlsRelay(
        closed_net.open_playlist, closed_net.fetch, back=4, parallel=2,
        clock=closed_clock, sleep=closed_clock.sleep, spawn=lambda fn: fn(),
    )
    closed_relay.start()
    closed_relay.close()
    closed_chunks = list(closed_relay.stream())
    out[f"start 后流消费前被关闭时零输出并清空缓冲（chunks={len(closed_chunks)}, first={len(closed_relay._first)}, jobs={len(closed_relay._jobs)}）"] = (
        closed_chunks == [] and closed_relay._first == b"" and not closed_relay._queue and not closed_relay._jobs)
    late_job = {"url": "https://d1.bilivideo.com/live-bvc/1/live_x/9.ts", "done": False, "data": None, "error": None}
    relay._download(late_job)
    out[f"已关闭后晚到的分片下载不再驻留字节缓冲（done={late_job['done']}, has_data={late_job['data'] is not None}）"] = (
        late_job["done"] is True and late_job["data"] is None)
    net = Net(["#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nhttps://cn-a.bilivideo.com/hi/index.m3u8?x=1\n", playlist([1, 2], ended=True, prefix="")])
    data, relay, events = run(net)
    out["给的是多档的目录：跟到第一档再接"] = (
        numbers(data) == [n for n in (1, 2) for _ in range(6)] and net.asked[1] == "https://cn-a.bilivideo.com/hi/index.m3u8?x=1"
        and net.asked[2].startswith("https://cn-a.bilivideo.com/hi/1.ts"))

    # max_jobs 上限：前一段卡住未完成时，已下好待发的任务总数不超过 max_jobs
    cap_events = []
    cap_jobs = []
    cap_net = Net([playlist([1, 2, 3, 4, 5, 6])])
    cap_clock = Clock()
    cap_relay = hls_relay.HlsRelay(
        cap_net.open_playlist, cap_net.fetch, back=6, parallel=2, max_jobs=3, max_queue=2,
        clock=cap_clock, sleep=cap_clock.sleep, spawn=cap_jobs.append, on_event=cap_events.append,
    )
    cap_relay._resolve()
    found = cap_relay._load()
    cap_relay._take(found)
    trimmed_ok = (len(cap_relay._queue) == 2
                  and [s[0].split("/")[-1] for s in cap_relay._queue] == ["5.ts", "6.ts"]
                  and any("丢弃最早的 4 段" in e for e in cap_events))
    cap_relay._queue = [(f"/s/{n}.ts", f"https://d1.bilivideo.com/s/{n}.ts") for n in range(1, 7)]
    cap_relay._launch()
    launched_1 = len(cap_relay._jobs)
    # 模拟第二段先完成（done=True），第一段仍阻塞：再 _launch 只能再补 1 个使总数达到 max_jobs=3
    cap_relay._jobs[1]["done"] = True
    cap_relay._launch()
    launched_2 = len(cap_relay._jobs)
    cap_relay._jobs[2]["done"] = True
    cap_relay._launch()
    launched_3 = len(cap_relay._jobs)
    cap_relay.close()
    cap_relay._clear_buffers()
    out[f"队列超过 max_queue 时丢弃最旧未下分片；max_jobs 限制在途与待发总数（trimmed={trimmed_ok}, jobs={launched_1}->{launched_2}->{launched_3}）"] = (
        trimmed_ok and launched_1 == 2 and launched_2 == 3 and launched_3 == 3)

    # 默认上限下，单次启动不抛错且数值合理
    default_relay = hls_relay.HlsRelay(lambda: [], lambda _u: b"", back=3, parallel=3)
    out["默认 max_jobs / max_queue 为正整数上限"] = (
        default_relay.max_jobs == 6 and default_relay.max_queue == 6)

    # 端到端队头阻塞恢复：job 0 卡住期间多份新播放列表到来，jobs/queue 始终不超限；
    # 阻塞解除后排出已下缓冲并继续下载裁剪后的最新片段，遇到 ENDLIST 正常退出
    stall_events = []
    spawned = []
    max_jobs_seen = max_queue_seen = 0
    stall_net = Net([
        playlist([1, 2]),
        playlist([1, 2, 3, 4]),
        playlist([3, 4, 5, 6]),
        playlist([5, 6, 7, 8], ended=True),
    ])
    stall_clock = Clock()
    stall_relay = hls_relay.HlsRelay(
        stall_net.open_playlist, stall_net.fetch, back=2, parallel=2, max_jobs=3, max_queue=2,
        poll=0.1, tick=0.1, clock=stall_clock, sleep=stall_clock.sleep,
        spawn=spawned.append, on_event=stall_events.append,
    )
    release_head = {"fn": None, "done": False}
    steps = {"n": 0}

    def stall_sleep(seconds):
        nonlocal max_jobs_seen, max_queue_seen
        stall_clock.now += seconds
        steps["n"] += 1
        max_jobs_seen = max(max_jobs_seen, len(stall_relay._jobs))
        max_queue_seen = max(max_queue_seen, len(stall_relay._queue))
        if steps["n"] == 1:
            # 放行 start() 阶段的首段（segment 1），让后续 segment 2 成为队头阻塞
            spawned.pop(0)()
            return
        if not release_head["done"]:
            if release_head["fn"] is None and spawned:
                release_head["fn"] = spawned.pop(0)  # 扣住 segment 2 模拟队头阻塞
            while spawned:
                # 后续分片在阻塞期间照常下载完成，模拟已下缓冲堆积
                spawned.pop(0)()
            if steps["n"] >= 5 and release_head["fn"] is not None:
                release_head["done"] = True
                release_head["fn"]()  # 解除队头阻塞
            return
        while spawned:
            spawned.pop(0)()

    stall_relay.sleep = stall_sleep
    stall_relay.start()
    stall_stream = b"".join(stall_relay.stream())
    got_segs = sorted(set(numbers(stall_stream)))
    out[f"端到端队头阻塞期间 jobs/queue 严守上限，解除后排出缓冲并追上直播边缘正常结束（jobs_max={max_jobs_seen}, queue_max={max_queue_seen}, segs={got_segs}）"] = (
        max_jobs_seen <= 3 and max_queue_seen <= 2
        and got_segs[0] == 1 and got_segs[-1] == 8
        and any("丢弃最早" in e for e in stall_events)
        and stall_relay.closed and not stall_relay._jobs and not stall_relay._queue)


def main():
    print("HLS 中转（读播放列表、认编码、接成一条流、同时下载、出错和结束）")
    out = {}
    parse_checks(out)
    relay_checks(out)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
