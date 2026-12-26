"""双人复盘实验开关、两路整局录像的来源和 Range 权限。"""

import json
import shutil
import subprocess
import threading
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fake_game import report
from test_recordings_page import NOW, make_clip, make_recording

import app_settings
import panel_app
import panel_recordings
import recorder
import recording_alignment_media as media
import storage


def main():
    app_settings.set_value("recording_enabled", True)
    base = panel_recordings.folder()
    db = base.parent / "evo.db"
    storage.connect(db).close()
    panel_app.app.config["DB"] = str(db)
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]
    out = {}

    def rid(video):
        return f"{video.parent.name}/{video.stem}"

    def read(key, t=token):
        with client.get("/recordings/video", query_string={"v": key, "duo": 1, "t": t},
                        headers={"Range": "bytes=10-19"}) as response:
            return response.status_code, response.data

    setting = "/settings/recording/duo"
    a = make_recording(base, NOW, "A", 90)
    b = make_recording(base, NOW - timedelta(hours=1), "B", 120)
    only = make_recording(base, NOW, "只录高光", 90)
    sidecar = only.with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    meta["match"]["recording_mode"] = "highlights"
    sidecar.write_text(json.dumps(meta), encoding="utf-8")
    interrupted = make_recording(base, NOW, "OBS", 95)
    sidecar = interrupted.with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    meta["obs"] = {"stopped_early": True}
    sidecar.write_text(json.dumps(meta), encoding="utf-8")
    outage = make_recording(base, NOW, "断录", 90, outages=[{"t": 15}])
    excluded = [outage, only, interrupted, make_clip(a, "击杀1", 1, 1, 10, 50, folder=base / "highlights"),
                make_clip(b, "剪辑1", 1, 1, 10, 50), make_recording(base, NOW, "未完成", 90),
                make_recording(base, NOW, "无旁注", 90, sidecar=False)]
    out["默认关闭，不载入播放器脚本，修改设置需要口令"] = (
        'id="duo-open"' not in client.get("/recordings").text and client.get("/recordings/duo").status_code == 404
        and client.post(setting, data={"on": 1}).status_code == 403 and read(rid(a))[0] == 404)
    client.post(setting, data={"on": 1, "token": token})
    out["设置页显示已开启的双人复盘开关"] = (
        'aria-checked="true" aria-labelledby="rec-duo-name"' in client.get("/settings").text)
    listing = client.get("/recordings?favorites=1").text
    html = client.get("/recordings/duo?favorites=1").text
    out["从列表进入独立复盘页，返回保留筛选，未归属视图没有入口"] = (
        'id="duo-open" href="/recordings/duo?favorites=1"' in listing and "recording_duo.js" not in listing
        and 'id="duo-exit" href="/recordings?favorites=1"' in html and 'id="duo-page"' in html
        and 'id="side"' not in html and 'id="duo-fullscreen"' in html and "recording_duo.js" in html
        and client.get("/recordings/duo?unowned=1").status_code == 404)
    out["复盘时长输入上限为 5 分钟"] = 'max="300" step="1" id="duo-length"' in html
    out["偏移微调和键盘操作提示"] = (
        all(f'data-duo-step="{step}"' in html for step in (-1, -0.1, 0.1, 1))
        and 'aria-keyshortcuts="Space"' in html and 'aria-keyshortcuts="ArrowLeft ArrowRight"' in html)
    out["候选不受收藏筛选影响，仅列整局，保留已有高光的整局"] = (
        all(rid(v) in html for v in [a, b])
        and all(rid(v) not in html for v in excluded))
    out["两路都支持 Range，不能通过构造地址播放片段、只录高光的母片或库外文件"] = (
        all(read(rid(v)) == (206, bytes(range(10, 20))) for v in [a, b])
        and all(read(rid(v))[0] == 404 for v in excluded)
        and all(read(key)[0] == 404 for key in ("../a", "2026-01/a:b", "2026-01/../x", "C:\\video", "2026-01/a\0"))
        and read(rid(a), "")[0] == 404)
    with client.get("/recordings/video", query_string={"v": rid(a), "duo": 1, "t": token},
                    headers={"Range": "bytes=0-15"}) as response:
        actual = (response.status_code, response.headers.get("Accept-Ranges"),
                  response.headers.get("Cache-Control"), response.headers.get("Content-Range"),
                  response.data)
        expected = (206, "bytes", "private, no-store", f"bytes 0-15/{a.stat().st_size}", bytes(range(16)))
        assert actual == expected, f"duo video Range 契约不符: actual={actual} expected={expected}"
        out["双人复盘视频 Range 响应返回 206、Accept-Ranges 与 private, no-store"] = True
    endpoint = "/recordings/duo/align"

    def align(**changes):
        return client.post(endpoint, data={"token": token, "a": rid(a), "b": rid(b), "start": 0, "length": 30, **changes})

    out["自动对齐同样限制口令、整局、时间和文件路径"] = (
        align(token="").status_code == 403 and align(b=rid(a)).status_code == 400
        and all(align(b=rid(v)).status_code == 404 for v in excluded)
        and all(align(b=v).status_code == 404 for v in ("../a", "2026-01/a:b", "C:\\bad", "2026-01/a\0"))
        and all(align(length=n).status_code == 400 for n in ("nan", "inf", 29.99, 301))
        and all(align(start=n).status_code == 400 for n in ("nan", "inf", -1)))
    started = threading.Event()

    def wait_for_cancel(worker, *args):
        started.set()
        worker.cancel.wait(3)
        worker.check()

    with (patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg"),
          patch.object(recorder, "mp4_duration", return_value=90),
          patch.object(media.Analysis, "run", wait_for_cancel)):
        job = align().json["job"]
        out["分析不阻塞页面、任务不排队、可取消"] = (
            started.wait(2) and client.get("/recordings/duo").status_code == 200
            and align(job=job).json == {"job": job} and "error" in align().json
            and align(job=job, cancel=1).json["cancelled"] and align(job=job).status_code == 409)
        panel_recordings._duo_job.thread.join(2)
    with (patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg"),
          patch.object(recorder, "mp4_duration", return_value=90),
          patch.object(media.Analysis, "run", return_value={"offset": -7.4, "method": "画面"}) as run):
        job = align().json["job"]
        panel_recordings._duo_job.thread.join(2)
        out["结果只给原选段，相同请求不重复解码"] = (
            align(job=job).json["offset"] == -7.4 and align(job=job, start=1).status_code == 409
            and align().json["offset"] == -7.4 and run.call_count == 1)
        b.write_bytes(b"changed")
        out["文件被替换时旧结果失效"] = align(job=job).status_code == 409
        job = align().json["job"]
        panel_recordings._duo_job.thread.join(2)
        b.with_suffix(".json").unlink()
        out["分析期间旁注失效"] = align(job=job).status_code == 404
    b.unlink()
    out["分析期间文件消失"] = align(job=job).status_code == 404
    out["打开后录像被清理，后续请求返回 404"] = read(rid(b))[0] == 404
    client.post(setting, data={"on": 0, "token": token})
    out["关闭后旧地址失效，普通播放仍然可用"] = (
        read(rid(a))[0] == 404 and not app_settings.get(panel_recordings.DUO_KEY)
        and client.get("/recordings/watch", query_string={"v": rid(a)}).status_code == 200)
    node = shutil.which("node")
    if node:
        tests = Path(__file__).with_name("test_recording_duo.js")
        out["recording_duo.js 区间计算和双路播放状态"] = (
            subprocess.run([node, "--test", str(tests)], timeout=30).returncode == 0)
    else:
        print("  ⏭ 跳过：没有 Node.js，未运行双路播放状态测试")
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
