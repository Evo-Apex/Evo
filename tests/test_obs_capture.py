"""OBS WebSocket 抓帧后端（code/obs_capture.py）与 GameCamera / live_collect / 设置页联动测试。

运行：python tests/test_obs_capture.py
"""

import base64
from unittest import mock

from fake_game import _TEMP, report  # 要在项目代码之前导入（设置临时数据文件夹）

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import app_settings  # noqa: E402
import game_window  # noqa: E402
import live_collect  # noqa: E402
import obs_capture  # noqa: E402
import obs_control  # noqa: E402
import panel_app  # noqa: E402
import panel_settings  # noqa: E402
import recorder  # noqa: E402
import storage  # noqa: E402
import wgc_capture  # noqa: E402


def _encode_jpg(color_bgr, size=(160, 90)):
    w, h = size
    img = np.full((h, w, 3), color_bgr, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


class FakeObsClient:
    """假的 ObsClient，用于离线单测（不连真实 OBS）。"""

    def __init__(self, inputs=None, settings_map=None, screenshots=None):
        self.inputs = inputs if inputs is not None else [{"inputName": "apex"}]
        self.settings_map = settings_map if settings_map is not None else {
            "apex": {"window": "Apex Legends:Respawn001:r5apex_dx12.exe", "capture_mode": "window"},
        }
        self.screenshots = list(screenshots if screenshots is not None else [_encode_jpg((40, 120, 200))])
        self.closed = False
        self.calls = []

    def request(self, kind, data=None, timeout=10):
        self.calls.append((kind, data, timeout))
        if kind == "GetInputList":
            return {"inputs": list(self.inputs)}
        if kind == "GetInputSettings":
            name = (data or {}).get("inputName")
            return {"inputSettings": dict(self.settings_map.get(name, {}))}
        if kind == "GetSourceScreenshot":
            item = self.screenshots.pop(0) if len(self.screenshots) > 1 else self.screenshots[0]
            if isinstance(item, Exception):
                raise item
            return {"imageData": item}
        return {}

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeScreen:
    def __init__(self, method="dxcam"):
        self.method, self.width, self.height, self.released = method, 2560, 1440, False

    def grab(self, new_frame_only=True):
        return np.full((90, 160, 3), 80, np.uint8)

    def release(self):
        self.released = True


class FakeObsCam:
    def __init__(self, frames=None, source_name="apex", size=(2560, 1440)):
        self.frames = list(frames if frames is not None else [np.full((90, 160, 3), 140, np.uint8)])
        self.source_name = source_name
        self.width, self.height = size
        self.notes = []
        self.released = False

    def grab(self, new_frame_only=True):
        item = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
        if isinstance(item, Exception):
            raise item
        return item

    def release(self):
        self.released = True


def source_discovery_checks():
    out = {}

    c1 = FakeObsClient(
        inputs=[{"inputName": "全屏游戏"}, {"inputName": "my_apex"}, {"inputName": "game1"}],
        settings_map={
            "全屏游戏": {"capture_mode": "any_fullscreen"},
            "my_apex": {"window": "OtherGame.exe", "capture_mode": "window"},
            "game1": {"window": "Apex Legends:Respawn001:r5apex_dx12.exe", "capture_mode": "window"},
        },
    )
    out["自动发现源优先按窗口匹配 r5apex"] = obs_capture.find_apex_source(c1) == "game1"

    c2 = FakeObsClient(
        inputs=[{"inputName": "全屏游戏"}, {"inputName": "Apex源"}],
        settings_map={"全屏游戏": {"capture_mode": "any_fullscreen"}, "Apex源": {}},
    )
    out["次优按源名包含 apex 匹配"] = obs_capture.find_apex_source(c2) == "Apex源"

    c3 = FakeObsClient(
        inputs=[{"inputName": "全屏游戏"}],
        settings_map={"全屏游戏": {"capture_mode": "any_fullscreen"}},
    )
    out["兜底匹配 any_fullscreen 源"] = obs_capture.find_apex_source(c3) == "全屏游戏"

    out["手动指定存在的源直接命中"] = obs_capture.find_apex_source(c2, preferred="全屏游戏") == "全屏游戏"

    missing_ok = False
    try:
        obs_capture.find_apex_source(c2, preferred="不存在")
    except obs_capture.ObsSourceGone:
        missing_ok = True
    out["手动指定不存在的源抛出 ObsSourceGone"] = missing_ok

    empty_ok = False
    try:
        obs_capture.find_apex_source(FakeObsClient(inputs=[], settings_map={}))
    except obs_capture.ObsSourceGone:
        empty_ok = True
    out["OBS 无游戏捕获源时抛出 ObsSourceGone"] = empty_ok

    return out


def camera_behavior_checks():
    out = {}
    img1 = _encode_jpg((20, 120, 220), (160, 90))
    img2 = _encode_jpg((200, 50, 30), (320, 180))
    err_702 = obs_control.ObsError("OBS 说不行（GetSourceScreenshot：Failed to render screenshot.）", code=702)
    err_600 = obs_control.ObsError("OBS 说不行（GetSourceScreenshot：No source was found）", code=600)

    client = FakeObsClient(screenshots=[img1, img1, img2, err_702, err_600])
    cam = obs_capture.ObsCamera(source_name="", conf={"port": 4455, "password": ""}, client_factory=lambda _: client)
    out["初始化首帧拿到真实尺寸 160x90"] = (cam.width, cam.height, cam.source_name) == (160, 90, "apex")

    f1 = cam.grab(new_frame_only=True)
    rpc_after_f1 = sum(1 for k, _, _ in client.calls if k == "GetSourceScreenshot")
    out["首次 grab 复用初始化首帧且为 BGR uint8"] = (
        f1 is not None and f1.shape == (90, 160, 3) and f1.dtype == np.uint8 and rpc_after_f1 == 1
    )

    f_same = cam.grab(new_frame_only=True)
    out["静态帧（相同 imageData）快速返回 None"] = f_same is None

    f2 = cam.grab(new_frame_only=True)
    out["新帧正确解码并刷新尺寸 320x180"] = f2 is not None and f2.shape == (180, 320, 3) and (cam.width, cam.height) == (320, 180)

    f_702 = cam.grab(new_frame_only=True)
    out["OBS 返回 702（未 hook/空画面）平滑返回 None 不断链"] = f_702 is None and not client.closed

    gone = False
    try:
        cam.grab(new_frame_only=True)
    except obs_capture.ObsSourceGone:
        gone = True
    out["OBS 返回 600（源被删/改名）抛出 ObsSourceGone"] = gone

    cam.release()
    out["release 关闭底层 ObsClient"] = client.closed

    # 初始未 hook（702）时允许建立会话并占位尺寸，后续出图再更新
    c_wait = FakeObsClient(screenshots=[err_702, img2])
    cam_wait = obs_capture.ObsCamera(source_name="", conf={"port": 4455, "password": ""}, client_factory=lambda _: c_wait)
    f_late = cam_wait.grab(new_frame_only=True)
    out["初始化遇到 702 仍可建连且后续自动更新尺寸"] = (
        bool(cam_wait.notes) and f_late is not None and (cam_wait.width, cam_wait.height) == (320, 180)
    )
    cam_wait.release()

    # ObsClient event_subscriptions 参数默认值与显式 0
    default_client = obs_control.ObsClient()
    quiet_client = obs_control.ObsClient(event_subscriptions=0)
    out["ObsClient 支持 event_subscriptions=0 且保持默认兼容"] = (
        default_client.event_subscriptions == obs_control.EVENTS_OUTPUTS and quiet_client.event_subscriptions == 0
    )

    return out


def game_camera_integration_checks():
    out = {}
    logs, clock = [], Clock()
    screens = []
    obs_state = {"online": False, "cam": None}

    def open_screen(log, restart):
        sc = FakeScreen()
        screens.append(sc)
        return sc, {"截法": "dxcam"}

    def open_obs():
        if not obs_state["online"]:
            raise obs_control.ObsError("连不上 OBS")
        obs_state["cam"] = FakeObsCam([np.full((90, 160, 3), 150, np.uint8), obs_control.ObsTimeout("超时")])
        return obs_state["cam"]

    # Windows 10 (build=19045) 选 CAPTURE_OBS：未开 OBS 时退回 dxcam，不刷屏，OBS 上线后自动切换
    cam = wgc_capture.GameCamera(
        logs.append, prefer=lambda: wgc_capture.OBS, find_window=lambda: None,
        clock=clock, build=19045, open_screen=open_screen, open_obs=open_obs,
    )
    out["Win10 选 OBS 且 OBS 未开时退回 dxcam"] = cam.method == "dxcam" and len(screens) == 1
    log_count_offline = len(logs)
    clock.now += wgc_capture.GameCamera.CHECK_SECONDS
    cam.grab()
    out["OBS 持续未开时不反复刷日志"] = len(logs) == log_count_offline

    # OBS 上线：下一次定时检查自动切到 OBS 并关闭 dxcam
    obs_state["online"] = True
    clock.now += wgc_capture.GameCamera.CHECK_SECONDS
    f_obs = cam.grab()
    out["OBS 上线后自动切换并释放 dxcam"] = (
        cam.method == "obs" and cam.label == "OBS（apex）" and screens[0].released and f_obs is not None
    )

    # 下一次 grab 遇到 OBS 超时断开：自动退回 dxcam 并记录 obs_fallbacks
    f_fb = cam.grab()
    out["OBS 中途断开自动退回 dxcam 并计数"] = (
        cam.method == "dxcam" and cam.obs_fallbacks == 1 and obs_state["cam"].released and f_fb is not None
        and "从 OBS 截屏" in cam.summary()
    )

    # 中途从 OBS 切回 SCREEN，再切回 OBS
    mode = [wgc_capture.OBS]
    logs2, clock2 = [], Clock()
    cam2 = wgc_capture.GameCamera(
        logs2.append, prefer=lambda: mode[0], find_window=lambda: None,
        clock=clock2, build=19045, open_screen=open_screen, open_obs=lambda: FakeObsCam(),
    )
    out["Win10 启动直连 OBS 不受黄框限制"] = cam2.method == "obs"
    mode[0] = wgc_capture.SCREEN
    clock2.now += wgc_capture.GameCamera.CHECK_SECONDS
    cam2.grab()
    out["记录中途从 OBS 切回截整个屏幕生效"] = cam2.method == "dxcam"
    mode[0] = wgc_capture.OBS
    clock2.now += wgc_capture.GameCamera.CHECK_SECONDS
    cam2.grab()
    out["记录中途从截整个屏幕切回 OBS 生效"] = cam2.method == "obs"
    cam2.reset("测试重建")
    out["reset 在 OBS 模式下重新连接 OBS"] = cam2.method == "obs" and any("重新连接 OBS" in line for line in logs2)
    cam.release()
    cam2.release()
    return out


def panel_settings_checks():
    out = {}
    panel_app.app.config["DB"] = str(_TEMP / "panel_obs.db")
    storage.connect(panel_app.app.config["DB"]).close()
    client, token = panel_app.app.test_client(), panel_app.app.config["TOKEN"]

    with mock.patch.object(recorder, "window_capture_has_border", return_value=True), \
         mock.patch.object(obs_control, "running", return_value=False):
        r_page = client.get("/settings")
        html = r_page.get_data(as_text=True)
        out["Win10 设置页显示并允许选择从 OBS 截屏"] = (
            r_page.status_code == 200 and 'value="obs"' in html and "从 OBS 截屏" in html
        )

        r_post = client.post(
            "/settings/capture-method",
            data={"token": token, "method": game_window.CAPTURE_OBS},
            headers={"X-Evo-Fetch": "1"},
        )
        data = r_post.get_json() or {}
        view = panel_settings.capture_view()
        out["Win10 提交 OBS 截屏可正常保存且 capture_view 保留 obs"] = (
            r_post.status_code == 200 and data.get("ok") is True
            and app_settings.get(game_window.CAPTURE_KEY) == game_window.CAPTURE_OBS
            and view["choice"] == game_window.CAPTURE_OBS
        )

    # OBS 模式下 live_collect 前台守卫应豁免（即使 fg_gate 返回 False 也不暂停抓帧）
    fg_checked = []
    grabbed = []

    class _FakeGate:
        def __init__(self, *args, **kwargs):
            pass

        def check(self):
            fg_checked.append(True)
            return False

        def pause_description(self):
            return "前台 chrome"

    class _FakeObsLiveCam:
        method = "obs"
        label = "OBS（apex）"
        width, height = 160, 90
        dark = False

        def __init__(self, *args, **kwargs):
            self.resets = 0

        def grab(self, new_frame_only=True):
            grabbed.append(True)
            if len(grabbed) >= 3:
                raise KeyboardInterrupt
            return np.full((90, 160, 3), 120, np.uint8)

        def reset(self, why):
            self.resets += 1

        def summary(self):
            return "截屏用了 从 OBS 截屏"

        def release(self):
            pass

    db_path = _TEMP / "live_obs.db"
    storage.connect(db_path).close()
    logs = []
    with mock.patch.object(live_collect.wgc_capture, "GameCamera", _FakeObsLiveCam), \
         mock.patch.object(live_collect.game_window, "ScreenForegroundGate", _FakeGate), \
         mock.patch.object(live_collect.time, "sleep"):
        live_collect.collect(db_path=db_path, interval=0.0, match_interval=0.0, log=logs.append)
    out["live_collect：OBS 模式豁免整屏前台守卫（不误暂停、正常抓帧）"] = (
        len(fg_checked) == 0 and len(grabbed) >= 3 and any("OBS 游戏源" in line for line in logs)
    )

    # NoGameWatch 在 OBS 模式下升级 restart 时应调用 camera.reset 并写提示，而非抛 NeedRestart
    resets = []

    class _FakeObsWatchCam(_FakeObsLiveCam):
        def grab(self, new_frame_only=True):
            if len(resets) >= 1:
                raise KeyboardInterrupt
            return np.full((90, 160, 3), 120, np.uint8)

        def reset(self, why):
            resets.append(why)

    class _FakeRestartWatch:
        def __init__(self, *args, **kwargs):
            pass

        def update(self, *args, **kwargs):
            return "restart"

    logs2 = []
    raised_restart = False
    with mock.patch.object(live_collect.wgc_capture, "GameCamera", _FakeObsWatchCam), \
         mock.patch.object(live_collect, "NoGameWatch", _FakeRestartWatch), \
         mock.patch.object(live_collect.time, "sleep"):
        try:
            live_collect.collect(db_path=db_path, interval=0.0, match_interval=0.0, log=logs2.append)
        except live_collect.capture.NeedRestart:
            raised_restart = True
    out["live_collect：OBS 模式 NoGameWatch 升级时重建连接而非抛 NeedRestart"] = (
        not raised_restart and len(resets) == 1 and any("请检查 OBS 中 Apex 游戏捕获源" in line for line in logs2)
    )

    # 还原为默认 screen，避免污染后续测试
    app_settings.set_value(game_window.CAPTURE_KEY, game_window.CAPTURE_SCREEN)
    return out


def main():
    results = {}
    for group in (source_discovery_checks, camera_behavior_checks, game_camera_integration_checks, panel_settings_checks):
        results.update(group())
    print("OBS 截屏后端（obs_capture.py）")
    return report(results)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
