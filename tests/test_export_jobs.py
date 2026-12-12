"""一键出片的测试：计划切片、任务状态机、路由、页面有按钮。用假 ffmpeg，不真转码。"""

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import report  # noqa: E402


def plan_checks():
    from export_jobs import BEFORE, CLIP_SECONDS, MAX_CLIPS, plan_clips

    out = {}
    meta = {"events": [{"t": 100.0, "kind": "kill"}, {"t": 200.0, "kind": "kill"},
                       {"t": 300.0, "kind": "assist"}]}
    windows = plan_clips(meta)
    out[f"只按击杀挑（{len(windows)} 段）"] = len(windows) == 2
    out["起点 = 击杀前 5 秒"] = abs(windows[0][0] - (100.0 - BEFORE)) < 0.01
    out["每段 9 秒"] = abs(windows[0][1] - CLIP_SECONDS) < 0.01
    out["没有击杀给空"] = plan_clips({"events": [{"t": 5.0, "kind": "assist"}]}) == []
    out["没有 events 字段给空"] = plan_clips({}) == []

    many = {"events": [{"t": float(i * 30), "kind": "kill"} for i in range(20)]}
    out[f"最多 {MAX_CLIPS} 段"] = len(plan_clips(many)) == MAX_CLIPS

    # ended 是 ISO 字符串（真实侧车就长这样），不能被当成秒数算
    iso = {"ended": "2026-12-02T22:53:55", "events": [{"t": 100.0, "kind": "kill"}]}
    out[f"ended 是 ISO 时间也不报错（{len(plan_clips(iso))} 段）"] = plan_clips(iso) == [(95.0, CLIP_SECONDS)]
    out["t 不是数字的行被跳过"] = plan_clips({"events": [{"t": "x", "kind": "kill"},
                                                      {"t": 10.0, "kind": "kill"}]}) == [(5.0, CLIP_SECONDS)]
    return out


def state_checks():
    import export_jobs

    out = {}
    with mock.patch.object(export_jobs, "_ensure_worker", lambda log: None):
        export_jobs._JOBS.clear()
        export_jobs._QUEUE.clear()
        out["没排过任务是 idle"] = export_jobs.status("nope")["state"] == "idle"

        ok, message = export_jobs.start("g1", "douyin", False, log=lambda *a: None)
        out[f"能排队（{message}）"] = ok
        out["排队后状态是排队"] = export_jobs.status("g1")["state"] == "排队"
        out["重复排会被挡"] = export_jobs.start("g1", "douyin", False, log=lambda *a: None)[0] is False
        out["不认识平台会被挡"] = export_jobs.start("g2", "myspace", False, log=lambda *a: None)[0] is False
        out["有任务时 running() 为真"] = export_jobs.running()

        export_jobs._set("g1", "完成", "出好了", "/tmp/a.mp4")
        info = export_jobs.status("g1")
        out["完成后状态和文件都在"] = info["state"] == "完成" and info["file"].endswith(".mp4")
        out["完成后 running() 为假"] = not export_jobs.running()

        export_jobs._set("g1", "失败", "编码器没一个能用")
        out["失败带原因"] = "编码器" in export_jobs.status("g1")["message"]
        export_jobs._JOBS.clear()
    return out


def route_checks():
    out = {}
    with tempfile.TemporaryDirectory() as folder:
        import panel_recordings

        with mock.patch.object(panel_recordings, "folder", lambda: Path(folder)), \
                mock.patch("export_jobs.start", lambda *a, **k: (True, "已排队")):
            Path(folder, "abc.mp4").write_bytes(b"x")
            app = panel_recordings.bp
            from flask import Flask

            flask_app = Flask(__name__)
            flask_app.register_blueprint(app, url_prefix="/r")
            client = flask_app.test_client()

            reply = client.post("/r/recordings/export", json={"group": "abc", "platform": "douyin"})
            out[f"POST 能排任务（{reply.status_code}）"] = reply.status_code == 200 and reply.get_json()["ok"]

            bad = client.post("/r/recordings/export", json={"group": "../etc", "platform": "douyin"})
            out["group 带路径分隔符会被挡"] = bad.get_json()["ok"] is False

            missing = client.post("/r/recordings/export", json={"group": "nope", "platform": "douyin"})
            out["找不到录像会报错"] = missing.get_json()["ok"] is False

            state = client.get("/r/recordings/export/status?group=abc")
            out["状态接口返回 JSON"] = state.status_code == 200 and "state" in state.get_json()
    return out


def page_checks():
    out = {}
    template = Path(__file__).resolve().parent.parent / "panel" / "templates" / "recordings.html"
    text = template.read_text(encoding="utf-8")
    out["卡片上有「一键出片」按钮"] = "rec-export-btn" in text and "一键出片" in text
    out["有状态显示位"] = "rec-export-state" in text
    out["点了会 POST /recordings/export"] = "/recordings/export" in text
    out["会轮询状态"] = "/recordings/export/status" in text
    out["默认不加字幕"] = "subtitles: false" in text
    return out


def checks():
    return {**plan_checks(), **state_checks(), **route_checks(), **page_checks()}


def main():
    # run_all.py 用 --one 模块名 在单独的进程里跑一组，调的就是 main()：必须返回 True/False/None（跳过）。
    # 只写 __main__ 那一段的话，单独跑能过，用 run_all 跑会 AttributeError 挂掉（2026-12-08）。
    print("一键出片：计划切片、任务状态机、路由、页面有按钮")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
