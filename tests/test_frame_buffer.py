"""采集缓冲（code/frame_buffer.py）的测试：截图线程、比变化、环形缓冲、take 不重复。

运行：python tests/test_frame_buffer.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import report  # noqa: E402  要在项目代码之前导入（设置临时数据文件夹）

import numpy as np  # noqa: E402

import frame_buffer as fb  # noqa: E402


class FakeCamera:
    """按顺序吐出预设的帧，吐完返回 None（模拟"没有新画面"）。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def grab(self, new_frame_only=False):
        self.calls += 1
        return self.frames.pop(0) if self.frames else None


def checks():
    out = {}
    dark = np.zeros((72, 128, 3), np.uint8)
    white = np.full_like(dark, 255)

    out["同一张：比不出变化"] = not fb.changed(fb.signature(dark), fb.signature(dark.copy()))
    out["整片换了颜色：算变化"] = fb.changed(fb.signature(dark), fb.signature(white))
    noisy = dark.copy()
    noisy[0:2, 0:2] = 255          # 两个像素的噪声
    out["一点点噪声不算变化"] = not fb.changed(fb.signature(dark), fb.signature(noisy))

    buf = fb.FrameBuffer(FakeCamera([]), frames=3, scale=0.5)
    for _ in range(5):
        buf._keep(dark.copy())
    out["环形缓冲只留最近 3 张"] = len(buf.kept) == 3 and buf.total == 5
    out["since(mark) 只给 mark 之后的"] = len(buf.since(4)) == 1 and len(buf.since(0)) == 3
    taken = buf.take(4)
    out["take 拿走了就不会再给（避免补读两次）"] = len(taken) == 1 and buf.since(4) == []
    out["留的是半尺寸"] = buf._shrink(dark).shape == (36, 64, 3)

    cam = FakeCamera([dark, dark.copy(), white])
    buf2 = fb.FrameBuffer(cam, fps=50, frames=5)
    buf2.start()
    time.sleep(0.3)
    buf2.stop()
    out[f"线程：截了 {cam.calls} 次，只留了变过的 {buf2.total} 张（黑、白各一张）"] = (
        buf2.total == 2 and cam.calls >= 3)
    out["停掉以后线程真的退了"] = buf2.thread is None
    out[f"默认关闭（要 {fb.ENV}=1 才开）"] = not fb.enabled()
    return out


def main():
    print("采集缓冲（读的时候也在截图，只留画面变过的那几张）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)