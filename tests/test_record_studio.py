"""录制台内核（tools/record_studio.py）：网页控制和开始 / 停止状态机。

不用真 OBS：用假的 Studio 测四个网页路由；状态机只测状态切换，不启动编码。
- 网页：首页有开始 / 停止并存 / 停止并删三个按钮；/status 回 JSON（带当前跟随的设置）；三个 POST 调对 Studio 的方法
- Studio：out_name 决定录像放哪（源码版 recordings、便携版 _record_test）；日志和秒数能从 /status 看到；
  重复开始、没在录时停止都只是提示，不会把状态弄乱；每次开录前重新读一次设置（改了 json 不用重启工具）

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

    def refresh_options(self):
        pass

    def snapshot(self):
        return {"status": "recording", "path": None, "error": None,
                "encoder": "h264_texture_amf", "settings": "编码 h264、画面 desktop、native 60 帧 best",
                "seconds": 3.5, "logs": ["[00:00:01] 开始录了"]}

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
    assert status["settings"].startswith("编码 h264")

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


def test_reload_options_on_start():
    """工具一直开着时，Evo 里改了 settings.json，下一次开始录要用新的设置（2026-12-10 反馈）。"""
    import sys
    from types import ModuleType, SimpleNamespace

    old = {name: sys.modules.get(name) for name in ("game_detect", "obs_engine", "recorder")}
    try:
        game_detect = ModuleType("game_detect")
        game_detect.processes = lambda: []
        sys.modules["game_detect"] = game_detect

        class FakeRec:
            encoder = "h264_texture_amf"

            def start(self, pid):
                assert pid is None

        obs_engine = ModuleType("obs_engine")
        obs_engine.EmbeddedRecording = lambda *a, **kw: FakeRec()
        sys.modules["obs_engine"] = obs_engine

        recorder = ModuleType("recorder")
        recorder.load_rules = lambda: {}
        sys.modules["recorder"] = recorder

        seen = [SimpleNamespace(codec="h264", source="desktop", size="native", fps=60, quality="best")]

        def factory():
            return seen[0]

        studio = Studio(ROOT / ".dev" / "data", ROOT / ".dev" / "obs", "ffmpeg", object(),
                        options_factory=factory)
        studio._start_heartbeat = lambda: None  # 测试里不要起心跳线程
        studio.start(background=False)
        assert studio.options is seen[0]
        assert studio.status == "recording"

        # 网页空闲时也要能看到刚改的设置
        seen[0] = SimpleNamespace(codec="h264", source="window", size="native", fps=60, quality="small")
        studio.status = "idle"
        studio.refresh_options()
        assert studio.options is seen[0] and "画面 window" in studio.settings_text()
    finally:
        for name, mod in old.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod


if __name__ == "__main__":
    test_web()
    test_studio()
    test_reload_options_on_start()
    print("test_record_studio: 3 passed")
