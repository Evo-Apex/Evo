"""看直播那一格：本机中转的字节接成 `QIODevice`，喂给 `QMediaPlayer`（2026-12-22 第 96 轮）。

网页那边是 `/esports/stream/<player_id>` 那个路由吐字节，页面里的 mpegts.js / 官方嵌入播放器
去连；壳里没有页面，`flv_relay.Relay.stream()` 那个生成器的字节直接给 `QMediaPlayer`。

**为什么以前没有**：`qt_watch.py:16` 和 `qt_esports_watch.py:13` 的文件头都写着
「Qt 这边用 `QtMultimedia` 的 `QVideoWidget`（自带 FFmpeg，FLV 和 TS 都能放，不需要
WebEngine）」，`qt_watch_player.WatchPlayer` 第 44 轮也留了 `set_video()` 那个口子 ——
可 `code/qt_watch.py` 里 **`QVideoWidget(` 一次都没出现**，`_play_in()` 光
`WatchPlayer(...)` 就把那一格交出去了。那一页的画面从头到尾是空的，
四格多屏同看摆的是四个空框。

三个平台的接法（`panel_esports.open_relay()` 里那一份，这里只管接字节）：

| 平台 | 地址怎么来 | 字节 |
|---|---|---|
| 斗鱼 | `watch_douyu.open_segment()` 取 FLV 地址、到期换一段 | `flv_relay.Relay` 转 FLV |
| B站 | `watch_bilibili.open_relay()`，优先 HLS | `hls_relay` 接成一条 TS 流（没 HLS 才是 FLV） |
| Twitch | `watch_twitch.open_relay()`，要播放令牌再要目录 | HLS 经本机中转 |
| 抖音 | `watch_douyin.DIRECT = True`：页面直接连平台的视频服务器 | 不走中转，`QUrl` 直接喂 |

⚠ `readData()` 里那个 `next(self._gen)` 是**阻塞**的：`Relay.stream()` 在
`self._body.read(CHUNK)` 上等着，`Relay` 自己有个后台线程提前连下一段
（`flv_relay.Relay._prefetch`），所以正常情况下这里立刻有字节。连着几段什么都没有
的时候 `stream()` 自己会停（`empty` 那一支），生成器抛 `StopIteration`，这边收尾。
"""

from __future__ import annotations

from PySide6.QtCore import QIODevice


class StreamDevice(QIODevice):
    """`Relay.stream()` 那个生成器包成一个只读设备。

    `QMediaPlayer.setDevice()` 要的是 `QIODevice`，生成器不是 —— 这一层就是那根转接头。
    `close()` 顺带把 `Relay` 也停掉（换选手、关直播、关窗口三条路都走它）。
    """

    def __init__(self, gen, relay=None, parent=None):
        QIODevice.__init__(self, parent)
        self._gen = gen
        self._relay = relay
        self._buf = b""
        self._done = False
        self.open(QIODevice.ReadOnly)

    # ---------- QIODevice ----------
    def readData(self, maxlen: int) -> bytes:
        """最多给 `maxlen` 个字节；不够就从生成器再要（`stream()` 一次给一块）。"""
        if maxlen <= 0:
            return b""
        while len(self._buf) < maxlen and not self._done:
            try:
                chunk = next(self._gen)
            except StopIteration:
                self._done = True
                break
            except Exception:  # noqa: BLE001  平台那边断了：`stream()` 里已经记过日志，这边收尾
                self._done = True
                break
            if chunk:
                self._buf += bytes(chunk)
        out, self._buf = self._buf[:maxlen], self._buf[maxlen:]
        # ⚠ `bytes` 不是 `QByteArray`：PySide6 把 `QByteArray` 也收下去（不报错），
        # 可 FFmpeg 那一侧拿到的长度不对，探流探不出来 —— `duration()` 是 0（第 96 轮）
        return bytes(out)

    def atEnd(self) -> bool:
        return self._done and not self._buf

    def bytesAvailable(self) -> int:
        return len(self._buf)

    def close(self):
        self._done = True
        relay, self._relay = self._relay, None
        if relay is not None:
            try:
                relay.close()
            except Exception:  # noqa: BLE001  停不掉也该把设备关掉
                pass
        QIODevice.close(self)
        return True


def open_stream(player_id, slot="0", rate=None, on_event=None, on_quality=None):
    """这一格接到那个平台上：`(StreamDevice, Relay)`；不能用 Evo 自己的播放器播、
    或者取不到地址是 `None`。

    `player_id` 是名单里那一位（`panel_esports.member()` 给的 `id`）。
    `slot` 是第几格（`"0"`–`"3"`，`_playing` 那本账按格子记，换选手时停掉这一格的上一路）。
    """
    import panel_esports as PE  # noqa: PLC0415

    player = PE._player(str(player_id))
    if player is None:
        return None
    module = PE.PLAYERS[player["platform"]]

    def tell_quality(found):
        """这一路有哪些清晰度（`[{"id", "name"}]`）→ 交给 `play()` 填那个菜单。"""
        items = (found or {}).get("qualities") if isinstance(found, dict) else None
        if on_quality is not None and items:
            on_quality(items)

    try:
        if getattr(module, "DIRECT", False):
            # 抖音：不中转，直接拿平台的视频地址给 QMediaPlayer（`play()` 那一支自己走 QUrl）
            found = module.resolve(player["room"], rate)
            tell_quality(found)
            return {"direct": True, "url": found["url"], "player": player}
        relay = PE.open_relay(player, rate, slot or PE.SLOTS[0], on_event=on_event)
        # 中转那一路：清晰度在平台模块的 resolve 里，`open_relay` 不往外传，所以自己问一次
        if hasattr(module, "resolve"):
            try:
                tell_quality(module.resolve(player["room"], rate, reuse=True))
            except Exception:  # noqa: BLE001  问不到就不点亮那一格（按钮灰着，和网页一样）
                pass
    except PE.RelayFail as exc:
        if on_event is not None:
            on_event(f"没接上（{exc.reason}）：{exc.detail}")
        return None
    except Exception as exc:  # noqa: BLE001  平台模块自己的各种错
        if on_event is not None:
            on_event(f"没接上：{type(exc).__name__}: {exc}")
        return None
    return StreamDevice(relay.stream(), relay), relay


def play(host, one, slot="0", rate=None, on_event=None):
    """把 `host` 那个 `WatchPlayer` 接到 `one`（名单里那一位）上。返回接上了没有。

    `one` 没有 `id`（主舞台那一路、或者名单没给全）就什么都不做。
    """
    from PySide6.QtCore import QUrl  # noqa: PLC0415
    from qt_watch_player import saved_quality  # noqa: PLC0415

    pid = str((one or {}).get("id") or "")
    if not pid:
        return False
    host._watch_id = pid  # noqa: SLF001  换选手的时候核对（同一个 id 不重开一路）
    #: 这一格是谁、第几格（`WatchPlayer.replay()` 换清晰度重开时照抄）
    host._watch_one = one  # noqa: SLF001
    host._watch_slot = slot  # noqa: SLF001
    picked = {}
    got = open_stream(pid, slot=slot, rate=rate, on_event=on_event,
                      on_quality=lambda items: picked.update(items=items))
    if got is None:
        host.set_source(None)
        return False
    # 这一路有哪些清晰度 → 控制条那一格（换一档就 `replay()` 重开）
    if picked.get("items"):
        host.set_quality(picked["items"], selected=str(rate or "") or saved_quality())
    if isinstance(got, dict):  # 抖音：DIRECT，地址直接喂
        host.set_source(QUrl(got["url"]))
        return True
    device, _relay = got
    host.set_source(device)
    return True