"""采集缓冲：识别慢慢跑的时候，另开一条轻线程按固定频率截图，把"画面变过"的那几张留着。

## 为什么要有它

主循环是"截一张 → 认画面 → 读数据"，**读的时候不截图**：

```
frame = feed.grab()        # 截一张
... 识别、OCR ...          # 这期间不截图（读一次 0.3–3 秒，读队友时 5–7 秒）
time.sleep(wait)           # 再等一会儿
```

项目日志里有一局就是这么丢的（`docs/识别经验.md:87`）：读两名队友用了 5 秒，玩家在这期间翻到经验值页、
离开，经验值页一帧都没留下，RP 明细读不全。`docs/对局全流程图.md:155` 记了当时的结论："不另开线程读
（2026-11-01 用户同意先不做，看效果再说）"。

## 这条线程做什么、不做什么

只做两件很轻的事：**截图**、**比一个很小的缩略图签名**（32×18 灰度，和项目里"数据页"那套比法一样：
变化超过 40 的像素占比超过门槛才算变了）。变了才留一张**半尺寸**的副本（约 1.4 MB），最多 `FRAMES` 张。

**不做**识别、不做 OCR——所以它不会和主循环抢识别引擎，也不会影响"读的时候不截图"那个既有设计。
主循环问它 `since(mark)` 就能拿到"我这一轮读的时候，屏幕上出现过哪几张"。

默认**关闭**：要 `EVO_FRAME_BUFFER=1` 才启动（见 live_collect.collect 里的 `frame_buffer`）。
"""

import os
import threading
import time

import cv2
import numpy as np

BUFFER_FPS = 8          # 每秒截几张（默认开的时候）
BUFFER_FRAMES = 12      # 最多留几张（约 1.5 秒）
BUFFER_SCALE = 0.5      # 留的是半尺寸：几何上照样能读（ocr.crop 按基准分辨率等比换算），只是精度略低
SIG_SIZE = (32, 18)     # 比变化的缩略图尺寸
SIG_DIFF = 40           # 像素差超过这么多才算"这一点变了"
SIG_SHARE = 0.005       # 变了的点占比超过 0.5% 才算"画面变了"（数据页那套实测用的就是 0.1%–0.21% 量级）

ENV = "EVO_FRAME_BUFFER"   # 设成 1 才启动（实验开关）


def enabled():
    """这个实验开关开了没有。"""
    return os.environ.get(ENV, "") == "1"


def signature(frame):
    """一张很小的灰度缩略图，用来比"画面变了没有"（约 0.1 毫秒）。"""
    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), SIG_SIZE, interpolation=cv2.INTER_AREA)
    return small


def changed(a, b):
    """两张签名差了没有（变了的像素占比超过 SIG_SHARE）。"""
    diff = cv2.absdiff(a, b)
    return float(np.count_nonzero(diff > SIG_DIFF)) / diff.size > SIG_SHARE


class FrameBuffer:
    """后台按固定频率截图，只留"画面变过"的那几张（半尺寸）。"""

    def __init__(self, camera, log=None, fps=BUFFER_FPS, frames=BUFFER_FRAMES, scale=BUFFER_SCALE):
        self.camera, self.log = camera, log or (lambda *a: None)
        self.fps, self.frames, self.scale = fps, frames, scale
        self.lock = threading.Lock()
        self.kept = []          # [(自增编号, 时刻, 半尺寸帧)]，只留最近 frames 张
        self.total = 0          # 一共留过几张（只增，给 mark/since 用）
        self.grabbed = 0        # 一共截了几张（诊断用）
        self.changes = 0        # 其中判成"变了"的几张
        self.thread = None
        self.stop_event = threading.Event()

    # ---------- 主循环用的接口 ----------
    def start(self):
        if self.thread is not None:
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="采集缓冲", daemon=True)
        self.thread.start()

    def stop(self, wait=2.0):
        if self.thread is None:
            return
        self.stop_event.set()
        self.thread.join(wait)
        self.thread = None

    def mark(self):
        """现在到第几帧（主循环读之前调一次）。"""
        with self.lock:
            return self.total

    def since(self, mark):
        """从 mark 之后留过的 [(时刻, 帧)]（主循环读完之后调，看这期间出现过什么）。"""
        with self.lock:
            return [(when, frame) for index, when, frame in self.kept if index >= mark]

    def take(self, mark):
        """和 since 一样，但顺手把这些取走（避免同一张被补读两次）。"""
        with self.lock:
            taken = [(when, frame) for index, when, frame in self.kept if index >= mark]
            self.kept = [item for item in self.kept if item[0] < mark]
            return taken

    def stats(self):
        return {"grabbed": self.grabbed, "kept": self.total, "changes": self.changes}

    # ---------- 线程 ----------
    def _loop(self):
        interval = 1.0 / max(1, self.fps)
        last_sig = None
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                frame = self.camera.grab(new_frame_only=True)
            except Exception as e:  # noqa: BLE001 截屏出错不能让这条线程死掉（主循环有自己的错误处理）
                self.log(f"采集缓冲：截屏出错，跳过（{e}）")
                frame = None
            if frame is not None:
                self.grabbed += 1
                sig = signature(frame)
                if last_sig is None or changed(last_sig, sig):
                    last_sig = sig
                    self.changes += 1
                    self._keep(self._shrink(frame))
            self.stop_event.wait(max(0.0, interval - (time.monotonic() - started)))

    def _shrink(self, frame):
        if self.scale >= 1.0:
            return frame.copy()
        height, width = frame.shape[:2]
        return cv2.resize(frame, (max(1, int(width * self.scale)), max(1, int(height * self.scale))),
                          interpolation=cv2.INTER_AREA)

    def _keep(self, frame):
        with self.lock:
            self.kept.append((self.total, time.monotonic(), frame))
            self.total += 1
            if len(self.kept) > self.frames:
                del self.kept[: len(self.kept) - self.frames]