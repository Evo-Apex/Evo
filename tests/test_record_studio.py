"""录制台内核（tools/record_studio.py）：网页控制和开始 / 停止状态机。

不用真 OBS：用假的 Studio 测四个网页路由；状态机只测状态切换，不启动编码。
- 网页：首页有开始 / 停止并存 / 停止并删三个按钮；/status 回 JSON；三个 POST 调对 Studio 的方法
- Studio：out_name 决定录像放哪（源码版 recordings、便携版 _record_test）；日志和秒数能从 /status 看到；
  重复开始、没在录时停止都只是提示，不会把状态弄乱

运行：python tests/test_record_studio.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))  # 工具在 tools/ 里，项目根由测试脚本负责

from record_studio import PAGE, Studio, make_app


class FakeStudio:
    def __init__(self):
        self.started = 0
        self.stopped = []

    def snapshot(self):
        return {"status": "recording", "path": None, "error": None,
                "encoder": "h264_texture_amf", "seconds": 3.5, "logs": ["[00:00:01] 开始录了"]}

    def start(self, background=True):
        assert background is True
        self.started += 1

    def stop(self, keep=True, background=True):
        assert background is True
        self.stopped.append(keep)


def test_web():
    fake = FakeStudio()
    client = make_app(fake).test_client()

    home = client.get("/").get_data(as_text=True)
    assert "开始录" in home and "停止并存" in home and "停止并删" in home
    assert "/status" in home and "setInterval" in home

    status = client.get("/status").get_json()
    assert status["status"] == "recording" and status["seconds"] == 3.5
    assert status["encoder"] == "h264_texture_amf"

    for path in ("/start", "/stop", "/abort"):
        assert client.post(path).status_code == 200
    assert fake.started == 1
    assert fake.stopped == [True, False]


def test_studio():
    studio = Studio(ROOT / ".dev" / "data", ROOT / ".dev" / "obs", "ffmpeg", object(),
                    out_name="_record_test")
    assert studio.out_name == "_record_test"
    assert studio.status == "idle"

    studio.say("开始录了")
    snap = studio.snapshot()
    assert snap["status"] == "idle" and snap["seconds"] == 0
    assert any("开始录了" in line for line in snap["logs"])

    # 不碰 OBS：把实际干活的两步换掉，只验证状态机
    studio._work = lambda: setattr(studio, "status", "recording")
    studio._finish = lambda keep: setattr(studio, "status", "idle")
    assert studio.start(background=False) is True
    assert studio.status == "recording"
    assert studio.start(background=False) is False  # 重复开始不生效
    assert studio.stop(keep=True, background=False) is True
    assert studio.status == "idle"
    assert studio.stop() is False  # 没在录时不瞎停


if __name__ == "__main__":
    test_web()
    test_studio()
    print("test_record_studio: 2 passed")
