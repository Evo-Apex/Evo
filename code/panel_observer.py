"""赛事 OB 专版桌面面板路由：运行态查询、离线 MP4 回放测试与指定桌面窗口实机联测。

按 panel_cloud 弱挂载范式接入 panel_app.py 打包普通版（WITH_OBSERVER=False）时整文件 0 字节剔除
本模块保持顶层轻量导入 严禁静态导入 cv2 numpy rapidocr onnxruntime dxcam
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, request

import app_settings
import observer_mode
import observer_testlab
import paths

bp = Blueprint("observer", __name__)


def ob_edition_enabled() -> bool:
    """判断当前是否启用赛事 OB 专版"""
    try:
        settings = app_settings.load()
    except Exception:  # noqa: BLE001 设置不可读时回退环境变量与冻结态判定
        settings = None
    return observer_mode.is_ob_edition_enabled(settings)


def _guard_ob():
    if not ob_edition_enabled():
        return jsonify(ok=False, error="当前未启用赛事 OB 专版"), 403
    return None


def _recordings_dir() -> Path:
    custom = app_settings.get("recording_dir")
    return Path(custom) if custom else (paths.DATA_DIR / "recordings")


@bp.get("/observer/status")
def observer_status():
    """只读返回 OB 运行态、离线 MP4 回放进度/结果与当前窗口测试绑定目标"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    return jsonify(
        ok=True,
        runtime=observer_mode.read_observer_runtime_status(paths.DATA_DIR),
        mp4_job=observer_testlab.default_runner().status(),
        window_target=observer_testlab.read_test_target(paths.DATA_DIR),
    )


@bp.post("/observer/test/mp4/start")
def test_mp4_start():
    """启动离线 OB 录屏 MP4 后台回放测试"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    raw_path = request.form.get("path", "")
    raw_step = request.form.get("step", "1.0")
    write_sidecar = request.form.get("write_sidecar", "").strip().lower() in ("1", "true", "on", "yes")
    rec_dir = _recordings_dir() if write_sidecar else None
    try:
        job = observer_testlab.default_runner().start(
            raw_path,
            step_seconds=raw_step,
            write_sidecar=write_sidecar,
            recordings_dir=rec_dir,
        )
    except ValueError as err:
        return jsonify(ok=False, error=str(err)), 400
    except RuntimeError as err:
        return jsonify(ok=False, error=str(err)), 409
    return jsonify(ok=True, job=job)


@bp.post("/observer/test/mp4/cancel")
def test_mp4_cancel():
    """取消正在进行的离线 MP4 回放测试"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    job = observer_testlab.default_runner().cancel()
    return jsonify(ok=True, job=job)


@bp.get("/observer/test/windows")
def test_windows():
    """锁外枚举当前桌面可见顶层窗口列表 供实机联测选择视频播放窗口"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    windows = observer_testlab.list_visible_windows()
    return jsonify(ok=True, windows=windows)


@bp.post("/observer/test/window/start")
def test_window_start():
    """绑定指定桌面窗口作为会话级瞬态 OB 测试目标"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    try:
        hwnd = int(request.form.get("hwnd") or 0)
        pid = int(request.form.get("pid") or 0)
    except (TypeError, ValueError):
        return jsonify(ok=False, error="无效的窗口句柄或进程号"), 400
    title = str(request.form.get("title") or "").strip()
    process_name = str(request.form.get("process_name") or "").strip()
    if hwnd <= 0 or pid <= 0:
        return jsonify(ok=False, error="请选择有效的可见视频窗口"), 400
    try:
        target = observer_testlab.write_test_target(
            paths.DATA_DIR,
            hwnd=hwnd,
            pid=pid,
            title=title,
            process_name=process_name,
        )
    except (ValueError, OSError) as err:
        return jsonify(ok=False, error=str(err)), 400
    return jsonify(ok=True, target=target)


@bp.post("/observer/test/window/stop")
def test_window_stop():
    """停止指定桌面窗口实机测试并立即恢复默认游戏窗口目标"""
    blocked = _guard_ob()
    if blocked is not None:
        return blocked
    observer_testlab.clear_test_target(paths.DATA_DIR)
    return jsonify(ok=True, target=None)
