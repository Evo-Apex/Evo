"""通过本机 OBS WebSocket（obs-websocket 5）抓取 Apex 游戏捕获源画面，绕过 Windows 10 全屏/DWM 截屏失效问题。

设计要点：
- 复用单条长连接 obs_control.ObsClient，且 event_subscriptions=0（不订阅 OBS 事件，避免无关消息塞满通道）
- 自动发现 OBS 里采集 Apex 的 game_capture 输入源（优先匹配窗口含 r5apex / Apex Legends，其次匹配源名含 apex，
  最后兜底 any_fullscreen），也支持 settings.json 的 capture_obs_source 手动指定源名
- 保持原尺寸抓 JPG（默认质量 88），解码直接产出与 dxcam / MssCamera / WgcWindowCamera 一致的 BGR numpy 数组
- 静态帧快路径：new_frame_only=True 且返回的 imageData 与上一帧完全一致时直接返回 None，省去解码开销
- 源未捕获到画面（OBS 刚开游戏未 hook、最小化或退出瞬间返回 702）平滑返回 None，不断链也不计错；
  源被删除/改名返回 600 抛出 ObsSourceGone，让上层重连重新发现源或退回截整个屏幕
"""

import base64
import sys
import time

import game_window
import obs_control

SOURCE_SETTING_KEY = "capture_obs_source"  # 可选：手动指定 OBS 源名；为空或 "auto" 时自动查找 Apex 游戏捕获源
DEFAULT_FORMAT = "jpg"
DEFAULT_QUALITY = 88
DEFAULT_TIMEOUT = 1.0  # 单次抓帧超时（秒）：避免 OBS 卡顿拖死采集主循环
CONNECT_TIMEOUT = 1.5
EMPTY_FRAME_CODE = 702  # RequestProcessingFailed：源尺寸为 0 / 游戏尚未 hook 时的渲染失败
SOURCE_MISSING_CODE = 600  # ResourceNotFound：源不存在或已被改名


class ObsSourceGone(obs_control.ObsError):
    """OBS 里找不到目标游戏捕获源（未建源、已删除或已改名）。"""


def resolve_conf(settings=None):
    """读取本机 OBS WebSocket 连接配置：优先用设置里存好的，其次读 OBS 配置文件，最后用默认 4455 无密码。"""
    if settings is None:
        import app_settings

        settings = app_settings.load()
    conf = obs_control.saved_conf(settings)
    if conf is not None:
        return conf
    disk = obs_control.read_config()
    if disk is not None:
        return {"port": disk["port"], "password": disk["password"]}
    return {"port": obs_control.DEFAULT_PORT, "password": ""}


def source_choice(settings=None):
    """设置里可选的手动 OBS 源名；未设置或为 auto 时返回 None。"""
    if settings is None:
        import app_settings

        settings = app_settings.load()
    raw = str((settings or {}).get(SOURCE_SETTING_KEY) or "").strip()
    if not raw or raw.lower() == "auto":
        return None
    return raw


def find_apex_source(client, preferred=None, timeout=DEFAULT_TIMEOUT):
    """在 OBS 中定位 Apex 游戏捕获源名称；找不到时抛出 ObsSourceGone。"""
    if preferred:
        all_inputs = client.request("GetInputList", {}, timeout=timeout).get("inputs") or []
        names = [inp.get("inputName") for inp in all_inputs if inp.get("inputName")]
        if preferred in names:
            return preferred
        raise ObsSourceGone(f"OBS 里找不到名为「{preferred}」的源", code=SOURCE_MISSING_CODE)

    inputs = client.request("GetInputList", {"inputKind": "game_capture"}, timeout=timeout).get("inputs") or []
    by_name = None
    any_fullscreen = None
    for inp in inputs:
        name = inp.get("inputName")
        if not name:
            continue
        try:
            st = client.request("GetInputSettings", {"inputName": name}, timeout=timeout).get("inputSettings") or {}
        except obs_control.ObsError:
            st = {}
        window = str(st.get("window") or "").lower()
        if "r5apex" in window or "apex legends" in window:
            return name
        if by_name is None and "apex" in name.lower():
            by_name = name
        if any_fullscreen is None and st.get("capture_mode") == "any_fullscreen":
            any_fullscreen = name
    if by_name is not None:
        return by_name
    if any_fullscreen is not None:
        return any_fullscreen
    raise ObsSourceGone("OBS 里没找到采集 Apex 的「游戏捕获」源", code=SOURCE_MISSING_CODE)


def probe_status(settings=None, timeout=0.8):
    """给设置页用的快速探测（短超时、不抛异常）：返回 {"ok", "source", "hint"}。"""
    conf = resolve_conf(settings)
    preferred = source_choice(settings)
    client = obs_control.ObsClient(conf["port"], conf["password"], timeout=timeout, event_subscriptions=0)
    try:
        client.connect()
        source = find_apex_source(client, preferred=preferred, timeout=timeout)
        return {"ok": True, "source": source, "hint": f"已连上 OBS（源：{source}）"}
    except obs_control.ObsError as e:
        return {"ok": False, "source": None, "hint": str(e)}
    finally:
        client.close()


def _is_empty_frame_error(err):
    if getattr(err, "code", None) == EMPTY_FRAME_CODE:
        return True
    text = str(err).lower()
    return "failed to render" in text or ("width" in text and "0" in text)


def _decode_image_data(img_data):
    if not img_data or not isinstance(img_data, str):
        return None
    b64 = img_data.split(",", 1)[1] if "," in img_data else img_data
    if not b64:
        return None
    try:
        raw = base64.b64decode(b64)
    except Exception:  # noqa: BLE001 损坏的 base64 当空帧跳过
        return None
    import cv2
    import numpy as np

    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size == 0:
        return None
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None or frame.ndim != 3 or frame.shape[0] <= 0 or frame.shape[1] <= 0:
        return None
    return frame


class ObsCamera:
    """对齐 MssCamera / WgcWindowCamera 接口的 OBS 单源抓帧对象（width、height、grab、release）。"""

    def __init__(self, source_name=None, conf=None, client_factory=None, fmt=DEFAULT_FORMAT,
                 quality=DEFAULT_QUALITY, timeout=DEFAULT_TIMEOUT):
        self.fmt = fmt
        self.quality = quality
        self.timeout = timeout
        self.notes = []
        self._last_data = None
        self._initial_frame = None
        self._client = None

        resolved_conf = resolve_conf() if conf is None else conf
        preferred = source_choice() if source_name is None else source_name
        if client_factory is not None:
            client = client_factory(resolved_conf)
        else:
            client = obs_control.ObsClient(
                resolved_conf["port"],
                resolved_conf["password"],
                timeout=CONNECT_TIMEOUT,
                event_subscriptions=0,
            )
            client.connect()
        try:
            self.source_name = find_apex_source(client, preferred=preferred, timeout=timeout)
        except BaseException:
            client.close()
            raise
        self._client = client

        # 启动时试抓一帧拿真实分辨率；若游戏刚开 OBS 还没 hook 上（702），先沿用主屏尺寸占位，出图后自动更新
        frame = self._request_frame(new_frame_only=False)
        if frame is not None:
            self.height, self.width = frame.shape[:2]
            self._initial_frame = frame
        else:
            fallback = game_window.detected_screen_size() or (1920, 1080)
            self.width, self.height = fallback
            self.notes.append("游戏画面尚未捕获，等待 OBS 挂钩")

    def _request_frame(self, new_frame_only=True):
        if self._client is None:
            raise obs_control.ObsError("OBS 截屏连接已关闭")
        params = {"sourceName": self.source_name, "imageFormat": self.fmt}
        if self.fmt == "jpg" and self.quality is not None:
            params["imageCompressionQuality"] = self.quality
        try:
            res = self._client.request("GetSourceScreenshot", params, timeout=self.timeout)
        except obs_control.ObsTimeout:
            raise
        except obs_control.ObsError as e:
            if _is_empty_frame_error(e):
                return None
            if getattr(e, "code", None) == SOURCE_MISSING_CODE:
                raise ObsSourceGone(str(e), code=SOURCE_MISSING_CODE) from None
            raise
        img_data = res.get("imageData") if isinstance(res, dict) else None
        if not img_data:
            return None
        if new_frame_only and img_data == self._last_data:
            return None
        frame = _decode_image_data(img_data)
        if frame is None:
            return None
        self._last_data = img_data
        self.height, self.width = frame.shape[:2]
        return frame

    def grab(self, new_frame_only=True):
        if self._initial_frame is not None:
            frame = self._initial_frame
            self._initial_frame = None
            return frame
        return self._request_frame(new_frame_only=new_frame_only)

    def release(self):
        client = self._client
        self._client = None
        self._last_data = None
        self._initial_frame = None
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001 关连接出错不影响释放
                pass


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.perf_counter()
    cam = ObsCamera()
    frame = cam.grab(new_frame_only=False)
    took = (time.perf_counter() - t0) * 1000
    print(f"OBS 源：{cam.source_name}｜尺寸：{cam.width}×{cam.height}｜"
          f"截到：{None if frame is None else frame.shape}｜耗时：{took:.1f} ms")
    cam.release()


if __name__ == "__main__":
    main()
