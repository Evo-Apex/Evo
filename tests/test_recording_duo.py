"""工具页双视角复盘入口、两路整局录像权限、外部 MP4 句柄与 anchor 对齐契约。"""

import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from fake_game import report
from test_recordings_page import NOW, make_clip, make_recording

import account
import account_store
import app_settings
import app_shell
import cloud_backup
import game_detect
import panel_app
import panel_recordings
import recorder
import recording_alignment_media as media
import recording_duo_ext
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

    def read_ext(ext_id, t=token, rng="bytes=10-19"):
        with client.get("/recordings/video", query_string={"duo": 1, "ext": ext_id, "t": t},
                        headers={"Range": rng}) as response:
            return response.status_code, response.headers, response.data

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
    excluded = [
        outage, only, interrupted,
        make_clip(a, "击杀1", 1, 1, 10, 50, folder=base / "highlights"),
        make_clip(b, "剪辑1", 1, 1, 10, 50),
        make_recording(base, NOW, "未完成", 90),
        make_recording(base, NOW, "无旁注", 90, sidecar=False),
    ]

    tools_html = client.get("/tools").text
    rec_html = client.get("/recordings").text
    settings_html = client.get("/settings").text
    duo_html = client.get("/tools/duo-review").text
    legacy = client.get("/recordings/duo?favorites=1", follow_redirects=False)
    out["工具页直达双视角复盘，设置页与录像页无旧开关或入口，旧路径 302 重定向"] = (
        'href="/tools/duo-review"' in tools_html
        and "双视角复盘" in tools_html
        and 'id="duo-open"' not in rec_html
        and "recording_duo.js" not in rec_html
        and 'id="rec-duo-name"' not in settings_html
        and legacy.status_code == 302
        and "/tools/duo-review" in legacy.headers.get("Location", "")
        and "favorites=1" in legacy.headers.get("Location", "")
        and 'id="duo-page"' in duo_html
        and 'id="side"' in duo_html
        and 'href="/tools" class="active" data-tip="工具" aria-current="true"' in duo_html
        and 'id="duo-fullscreen"' in duo_html
        and 'id="duo-exit" href="/tools"' in duo_html
        and "返回工具" in duo_html
        and 'id="duo-head-extra"' in duo_html
        and "recording_duo.js" in duo_html
        and client.get("/tools/duo-review?unowned=1").status_code == 404
    )

    fav_html = client.get("/tools/duo-review?favorites=1").text
    watch_html = client.get(f"/tools/duo-review?a={rid(a)}&from=watch").text
    bad_pre_html = client.get("/tools/duo-review?a=bad/id&from=watch").text
    out["支持从录像列表保留筛选返回，也支持从播放页预选 A 并返回播放页"] = (
        'id="duo-exit" href="/recordings?favorites=1"' in fav_html
        and "返回录像" in fav_html
        and f'data-preselect-a="{rid(a)}"' in watch_html
        and (f'href="/recordings/watch?v={rid(a)}"' in watch_html
             or f'href="/recordings/watch?v={quote(rid(a), safe="")}"' in watch_html)
        and 'data-preselect-a=""' in bad_pre_html
        and 'id="duo-exit" href="/tools"' in bad_pre_html
    )

    out["复盘时长上限 5 分钟、微调胶囊、锁定与键盘提示"] = (
        'max="300" step="1" id="duo-length"' in duo_html
        and all(f'data-duo-step="{step}"' in duo_html for step in (-1, -0.1, 0.1, 1))
        and 'id="duo-lock-now"' in duo_html
        and 'id="duo-picker-dialog"' in duo_html
        and 'aria-keyshortcuts="Space"' in duo_html
        and 'aria-keyshortcuts="ArrowLeft ArrowRight"' in duo_html
    )

    out["候选不受收藏筛选影响，仅列整局，保留已有高光的整局"] = (
        all(rid(v) in fav_html for v in [a, b])
        and all(rid(v) not in fav_html for v in excluded)
    )

    out["两路都支持 Range，不能通过构造地址播放片段、只录高光的母片或库外文件"] = (
        all(read(rid(v)) == (206, bytes(range(10, 20))) for v in [a, b])
        and all(read(rid(v))[0] == 404 for v in excluded)
        and all(read(key)[0] == 404 for key in ("../a", "2026-01/a:b", "2026-01/../x", "C:\\video", "2026-01/a\0"))
        and read(rid(a), "")[0] == 404
    )

    with client.get("/recordings/video", query_string={"v": rid(a), "duo": 1, "t": token},
                    headers={"Range": "bytes=0-15"}) as response:
        actual = (
            response.status_code,
            response.headers.get("Accept-Ranges"),
            response.headers.get("Cache-Control"),
            response.headers.get("Content-Range"),
            response.data,
        )
        expected = (206, "bytes", "private, no-store", f"bytes 0-15/{a.stat().st_size}", bytes(range(16)))
        assert actual == expected, f"duo video Range 契约不符: actual={actual} expected={expected}"
        out["双视角复盘视频 Range 响应返回 206、Accept-Ranges 与 private, no-store"] = True

    endpoint = "/recordings/duo/align"

    def align(**changes):
        return client.post(endpoint, data={"token": token, "a": rid(a), "b": rid(b), "start": 0, "length": 30, **changes})

    out["自动对齐同样限制口令、整局、时间、anchor 和文件路径"] = (
        align(token="").status_code == 403
        and align(b=rid(a)).status_code == 400
        and all(align(b=rid(v)).status_code == 404 for v in excluded)
        and all(align(b=v).status_code == 404 for v in ("../a", "2026-01/a:b", "C:\\bad", "2026-01/a\0"))
        and all(align(length=n).status_code == 400 for n in ("nan", "inf", 29.99, 301))
        and all(align(start=n).status_code == 400 for n in ("nan", "inf", -1))
        and all(align(anchor=n).status_code == 400 for n in ("nan", "inf", "abc"))
    )

    # 外部 MP4 选择、校验、Range 流、anchor 对齐与释放契约
    ext_dir = base.parent / "ext_videos"
    ext_dir.mkdir(parents=True, exist_ok=True)
    ext_mp4 = ext_dir / "teammate.mp4"
    ext_mp4.write_bytes(bytes(range(256)))
    ext_mkv = ext_dir / "bad.mkv"
    ext_mkv.write_bytes(bytes(range(256)))
    ext_link = ext_dir / "link.mp4"
    link_ok = False
    try:
        os.symlink(ext_mp4, ext_link)
        link_ok = True
    except OSError:
        link_ok = False

    def pick_file(path_value, duration=90):
        with (patch.object(app_shell, "pick_file", return_value=path_value),
              patch.object(recorder, "mp4_duration", return_value=duration)):
            return client.post("/tools/duo-review/pick", data={"token": token})

    cancel_resp = pick_file(None)
    bad_ext = pick_file(str(ext_mkv))
    bad_unc = pick_file(r"\\server\share\a.mp4")
    bad_dir = pick_file(str(ext_dir))
    bad_short = pick_file(str(ext_mp4), duration=20)
    bad_link = pick_file(str(ext_link)) if link_ok else None

    picked = pick_file(str(ext_mp4), duration=90)
    picked_json = picked.get_json()
    ext_id = picked_json["ext_id"]
    raw_picked = picked.get_data(as_text=True)
    ext_status, ext_headers, ext_data = read_ext(ext_id)
    ext_bad_token = read_ext(ext_id, t="wrong")[0]
    ext_match_reject = client.post("/recordings/duo/match", data={
        "token": token, "a": f"ext:{ext_id}", "start": 0, "length": 30,
    }).status_code

    with (patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg"),
          patch.object(recorder, "mp4_duration", return_value=90),
          patch.object(media.Analysis, "run", return_value={"offset": 3.5, "method": "画面"}) as run_ext):
        job_ext = align(b=f"ext:{ext_id}", anchor="4.2").json["job"]
        panel_recordings._duo_job.thread.join(2)
        res_ext = align(b=f"ext:{ext_id}", anchor="4.2", job=job_ext).json
        anchor_used = run_ext.call_args.kwargs.get("anchor_offset")

    out["外部 MP4 选取不泄露本地路径，拒绝非法格式/UNC/目录/短片/符号链接"] = (
        cancel_resp.status_code == 200 and cancel_resp.get_json() == {"ok": True, "cancelled": True}
        and bad_ext.status_code == 400
        and bad_unc.status_code == 400
        and bad_dir.status_code == 400
        and bad_short.status_code == 400
        and (not link_ok or bad_link.status_code == 400)
        and picked.status_code == 200
        and picked_json["ok"] is True
        and picked_json["cancelled"] is False
        and picked_json["name"] == "teammate.mp4"
        and picked_json["duration"] == 90
        and picked_json["has_meta"] is False
        and picked_json["is_pack"] is False
        and picked.headers.get("Cache-Control") == "no-store"
        and cancel_resp.headers.get("Cache-Control") == "no-store"
        and str(ext_dir) not in raw_picked
        and str(ext_mp4) not in raw_picked
        and ext_match_reject == 400
        and res_ext.get("offset") == 3.5
        and anchor_used == 4.2
    )

    with patch.object(panel_recordings, "account_view", return_value={"account_id": 999, "all": False, "accounts": []}):
        ext_wrong_scope = read_ext(ext_id)[0]
    ext_after_restore = read_ext(ext_id)[0]

    out["外部 MP4 Range 校验口令、作用域、文件变更与释放"] = (
        ext_status == 206
        and ext_headers.get("Accept-Ranges") == "bytes"
        and ext_headers.get("Cache-Control") == "private, no-store"
        and ext_data == bytes(range(10, 20))
        and ext_bad_token == 404
        and ext_wrong_scope == 404
        and ext_after_restore == 206
    )

    ext_mp4.write_bytes(bytes(range(256)) + b"mod")
    ext_changed = read_ext(ext_id)[0]
    cleaned = []
    with patch.object(recorder, "mp4_duration", return_value=90):
        reg = recording_duo_ext.register(
            str(ext_mp4), scope=(db, None), cleanup=lambda: cleaned.append(True)
        )
    ext_id2 = reg["ext_id"]
    rel = client.post("/tools/duo-review/release", data={"token": token, "ext_id": ext_id2})
    ext_released = read_ext(ext_id2)[0]
    out["外部文件被改写或释放后 Range 立即失效且执行清理回调"] = (
        ext_changed == 404
        and rel.status_code == 200
        and rel.headers.get("Cache-Control") == "no-store"
        and rel.get_json().get("released") == 1
        and cleaned == [True]
        and ext_released == 404
    )

    started = threading.Event()

    def wait_for_cancel(worker, *args, **kwargs):
        started.set()
        worker.cancel.wait(3)
        worker.check()

    with (patch.object(panel_recordings, "_ffmpeg", return_value="ffmpeg"),
          patch.object(recorder, "mp4_duration", return_value=90),
          patch.object(media.Analysis, "run", wait_for_cancel)):
        job = align().json["job"]
        out["分析不阻塞页面、任务不排队、可取消"] = (
            started.wait(2) and client.get("/tools/duo-review").status_code == 200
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
    out["普通播放仍然可用，停止对齐清理外部句柄"] = (
        client.get("/recordings/watch", query_string={"v": rid(a)}).status_code == 200)
    picked3 = pick_file(str(ext_mp4), duration=90).get_json()["ext_id"]
    panel_recordings.stop_duo_alignment()
    out["stop_duo_alignment 会清空全部外部句柄"] = read_ext(picked3)[0] == 404

    # 账号切换 删除 合并均会清空外部句柄
    with storage.connect(db) as conn:
        storage.insert_match(conn, {"started_at": "2026-01-01 12:00:00", "ended_at": "2026-01-01 12:03:00",
                                    "player_name": "AccOne", "mode": "ranked"})
        storage.insert_match(conn, {"started_at": "2026-01-02 12:00:00", "ended_at": "2026-01-02 12:03:00",
                                    "player_name": "AccTwo", "mode": "ranked"})
        accts = storage.accounts(conn)
        acc1, acc2 = accts[0]["id"], accts[1]["id"]
        storage.answer_account(conn, acc1)
        storage.answer_account(conn, acc2)
    sw_id = pick_file(str(ext_mp4), duration=90).get_json()["ext_id"]
    client.post("/account", data={"token": token, "account": str(acc1)})
    sw_cleared = recording_duo_ext.resolve(sw_id, scope=(db, None)) is None
    mg_id = pick_file(str(ext_mp4), duration=90).get_json()["ext_id"]
    client.post("/accounts/merge", data={"token": token, "source": str(acc2), "target": str(acc1)})
    mg_cleared = recording_duo_ext.resolve(mg_id, scope=(db, acc1)) is None
    with storage.connect(db) as conn:
        storage.insert_match(conn, {"started_at": "2026-01-03 12:00:00", "ended_at": "2026-01-03 12:03:00",
                                    "player_name": "AccThree", "mode": "ranked"})
        acc3 = next(x["id"] for x in storage.accounts(conn) if x["id"] != acc1)
        storage.answer_account(conn, acc3)
    dl_id = pick_file(str(ext_mp4), duration=90).get_json()["ext_id"]
    client.post("/accounts/delete", data={"token": token, "account": str(acc3)})
    dl_cleared = recording_duo_ext.resolve(dl_id, scope=(db, acc1)) is None
    out["账号切换、合并、删除都会清空外部句柄"] = sw_cleared and mg_cleared and dl_cleared

    # 独立子进程导入 recording_duo_ext 不得加载 numpy 或 cv2
    probe_code = (
        "import sys; sys.path.insert(0, 'code'); "
        "import recording_duo_ext; "
        "assert 'numpy' not in sys.modules and 'cv2' not in sys.modules"
    )
    probe = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True, text=True, encoding="utf-8", timeout=15,
    )
    out["导入 recording_duo_ext 不加载 numpy 或 cv2"] = probe.returncode == 0

    # Evo 账户切换 备份恢复 合并 默认视图与清空战绩均会清空外部句柄并传 reason
    def check_clear(action, expected_reason):
        eid = pick_file(str(ext_mp4), duration=90).get_json()["ext_id"]
        with patch.object(panel_recordings, "stop_duo_alignment", wraps=panel_recordings.stop_duo_alignment) as spy:
            resp = action()
        cleared = recording_duo_ext.release(eid) == 0
        reasons = [c.kwargs.get("reason") for c in spy.call_args_list]
        return resp.status_code in (200, 302) and cleared and expected_reason in reasons

    with (patch.object(game_detect, "game_running", return_value=False),
          patch.object(account, "login", return_value={"id": "u1", "nickname": "Test", "email": "a@b.com"}),
          patch.object(account_store, "claim_primary_owner"),
          patch.object(account_store, "db_for", return_value=db),
          patch.object(account_store, "isolated_owner", return_value=None)):
        login_ok = check_clear(
            lambda: client.post("/account/login", data={"token": token, "email": "a@b.com", "code": "123456"}),
            "account_changed",
        )
    with patch.object(account, "logout"):
        logout_ok = check_clear(
            lambda: client.post("/account/logout", data={"token": token}),
            "account_changed",
        )
    with (patch.object(account, "state", return_value={"id": "u1"}),
          patch.object(account, "delete_account", return_value=1),
          patch.object(cloud_backup, "clear_last")):
        delete_ok = check_clear(
            lambda: client.post("/account/delete", data={"token": token}),
            "account_changed",
        )
    with patch.object(cloud_backup, "restore", return_value={"matches": 1, "saved": "bak"}):
        restore_ok = check_clear(
            lambda: client.post("/account/restore", data={"token": token, "device": "d1", "day": "2026-01-01"}),
            "account_changed",
        )
    merge_ret = {"matches": 1, "lobby": 0, "seasons": 0, "packs": 0, "saved": "bak"}
    with patch.object(cloud_backup, "merge", return_value=merge_ret):
        merge_ok = check_clear(
            lambda: client.post("/account/merge", data={"token": token, "device": "d1", "day": "2026-01-01"}),
            "account_changed",
        )
    view_ok = check_clear(
        lambda: client.post("/account/default-view", data={"token": token, "view": "all"}),
        "account_changed",
    )
    clear_ok = check_clear(
        lambda: client.post("/settings/clear", data={"token": token}),
        "data_cleared",
    )
    out["Evo 账户操作与清空战绩均清空外部句柄并传 reason"] = all(
        (login_ok, logout_ok, delete_ok, restore_ok, merge_ok, view_ok, clear_ok)
    )
    recording_duo_ext.clear()

    node = shutil.which("node")
    if node:
        tests = Path(__file__).with_name("test_recording_duo.js")
        out["recording_duo.js 区间计算、双路播放状态与锁定/锚点"] = (
            subprocess.run([node, "--test", str(tests)], timeout=30).returncode == 0)
    else:
        print("  ⏭ 跳过：没有 Node.js，未运行双路播放状态测试")
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
