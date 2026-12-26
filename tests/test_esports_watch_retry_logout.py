"""看直播页首屏开播状态失败内联重试与平台退出登录错误反馈闭环契约测试。

通过 panel_app.app.test_client() 真实请求 /esports/<event>/watch 与 POST /esports/login/<platform>/logout，验证：
- 首屏开播状态查询失败（!st.status && st.failed）时渲染 .watch-primary 内联“重试”按钮并触发 refresh(true)
- refresh(retry) 具备防重入标记、非 404 的 !r.ok 与 r.players 校验，且 redrawDown() 同时重置 failed 与 :down 格
- post() 在 r.json() 前校验 !r.ok 并抛出带 status 的错误；#login-logout 不再吞错，具备请求中禁用态、失败留窗提示与弹窗状态重置
- 后端 POST /esports/login/<platform>/logout 在缺少或错误口令时返回 403 且不清空登录状态，口令正确时返回 {"ok": true} 并清空登录状态

运行：python tests/test_esports_watch_retry_logout.py
"""

import json
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import bili_login
import esports_data
import panel_app
import panel_esports
import storage

NOW = datetime.now().astimezone().replace(microsecond=0)


def _setup_event(folder):
    players = [
        {"id": "bilibili-101", "name": "甲1号", "team": "甲队", "platform": "bilibili", "room": "101"},
        {"id": "douyu-102", "name": "甲2号", "team": "甲队", "platform": "douyu", "room": "102"},
    ]
    events = [
        {
            "id": "live",
            "name": "示例联赛",
            "type": "联赛",
            "stage": "小组赛",
            "start": (NOW - timedelta(hours=1)).isoformat(),
            "end": (NOW + timedelta(hours=2)).isoformat(),
            "teams": ["甲队"],
        }
    ]
    path = Path(folder) / "esports.json"
    path.write_text(
        json.dumps({"version": 1, "updated": NOW.isoformat(), "players": players, "events": events}),
        encoding="utf-8",
    )
    esports_data.URL = str(path)
    esports_data.CACHE_PATH.unlink(missing_ok=True)
    panel_esports._status.update(at=0.0, found={})


def _extract_block(src, start_marker, end_marker):
    start = src.find(start_marker)
    if start < 0:
        return ""
    end = src.find(end_marker, start)
    return src[start:end] if end > start else src[start:]


def main():
    print("看直播页首屏失败内联重试与退出登录错误反馈闭环契约测试")
    out = {}
    folder = tempfile.mkdtemp(prefix="evo-watch-retry-logout-")
    db = Path(folder) / "evo.db"
    storage.connect(db).close()
    panel_app.app.config["DB"] = str(db)
    client = panel_app.app.test_client()
    token = panel_app.app.config["TOKEN"]
    _setup_event(folder)

    raw = client.get("/esports/live/watch").get_data(as_text=True)

    # 1. 首屏开播状态失败态内联重试按钮
    failed_box = _extract_block(raw, "function failedBox() {", "if (!st.status) {")
    failed_branch = _extract_block(raw, "if (!st.status) {", "} else if (st.closed) {")
    out["首屏开播状态失败分支（!st.status && st.failed）渲染 .watch-primary 重试按钮，点击后禁用改文案并调用 refresh(true)"] = (
        bool(failed_box)
        and bool(failed_branch)
        and "st.failed ? failedBox()" in failed_branch
        and 'message("没查到谁在播", "可能是网络连不上，一分钟后会再试。")' in failed_box
        and 'el("button", "watch-primary", "重试")' in failed_box
        and 'type = "button"' in failed_box
        and "disabled = true" in failed_box
        and 'textContent = "正在重试…"' in failed_box
        and "refresh(true)" in failed_box
    )

    # 2. refresh(retry) 防重入、!r.ok 与 r.players 校验以及 redrawDown() 重置 failed 格
    refresh_block = _extract_block(raw, "function refresh(retry) {", "function checkGame() {")
    out["refresh(retry) 具备防重入状态标记、非 404 的 !r.ok 与 r.players 校验，且 redrawDown() 重置 failed 与 :down 格"] = (
        bool(refresh_block)
        and "refreshing: false" in raw
        and "if (st.refreshing) return;" in refresh_block
        and "st.refreshing = true;" in refresh_block
        and "st.refreshing = false;" in refresh_block
        and "if (!r.ok)" in refresh_block
        and 'typeof r.players !== "object"' in refresh_block
        and 'c.key === "failed"' in refresh_block
        and "/:down$/.test(c.key || \"\")" in refresh_block
    )

    # 3. post() 校验 !r.ok 与 #login-logout 退出登录反馈闭环
    post_block = _extract_block(raw, "function loggedIn(platform)", "var login = {")
    logout_block = _extract_block(raw, '$("login-logout").addEventListener("click"', "loginDialog.addEventListener(\"click\"")
    open_login_block = _extract_block(raw, "function openLogin(platform, name) {", '$("login-close").addEventListener')
    out["post() 在 r.json() 前校验 !r.ok 并抛出携带 status 的 Error"] = (
        bool(post_block)
        and "if (!r.ok)" in post_block
        and ".status = r.status" in post_block
        and post_block.index("if (!r.ok)") < post_block.index("return r.json()")
    )
    out["#login-logout 不再吞错，具备请求中禁用态、仅 r && r.ok 清空状态并关窗、失败留窗提示及弹窗关闭/打开状态重置"] = (
        bool(logout_block)
        and ".catch(function () { return null; })" not in logout_block
        and 'textContent = "正在退出…"' in logout_block
        and "disabled = true" in logout_block
        and re.search(r"if\s*\(\s*r\s*&&\s*r\.ok\s*\)", logout_block) is not None
        and "st.accounts[platform] = { logged_in: false, name: \"\" }" in logout_block
        and "loginDialog.open && login.platform === platform" in logout_block
        and "403" in logout_block
        and "loginShow(" in logout_block
        and "{ logout: true }" in logout_block
        and "resetLogoutBtn()" in open_login_block
        and "resetLogoutBtn()" in logout_block
    )

    # 4. 后端 POST /esports/login/<platform>/logout 契约：缺少/错误口令返回 403 且不清空登录态，正确口令返回 ok=True 并清空登录态
    class _FakeBiliLogin:
        def __init__(self):
            self.logged_in = True
            self.name = "测试用户"
            self.logout_calls = 0

        def account(self, check=False):
            return {"logged_in": self.logged_in, "name": self.name if self.logged_in else ""}

        def logout(self):
            self.logout_calls += 1
            self.logged_in = False
            self.name = ""
            return True

    fake_login = _FakeBiliLogin()
    real_bili = panel_esports.LOGINS.get("bilibili")
    panel_esports.LOGINS["bilibili"] = fake_login
    try:
        no_tok = client.post("/esports/login/bilibili/logout")
        bad_tok = client.post("/esports/login/bilibili/logout", data={"token": "wrong-token"})
        still_in = client.get("/esports/login/bilibili/state").get_json()
        ok_resp = client.post("/esports/login/bilibili/logout", data={"token": token})
        after_out = client.get("/esports/login/bilibili/state").get_json()
    finally:
        if real_bili is not None:
            panel_esports.LOGINS["bilibili"] = real_bili
        else:
            panel_esports.LOGINS["bilibili"] = bili_login

    out["后端退出接口在缺少或错误口令时返回 403 且不清空登录状态，口令正确时返回 {\"ok\": true} 并清空登录状态"] = (
        no_tok.status_code == 403
        and bad_tok.status_code == 403
        and still_in == {"logged_in": True, "name": "测试用户"}
        and fake_login.logout_calls == 1
        and ok_resp.status_code == 200
        and ok_resp.get_json() == {"ok": True}
        and after_out == {"logged_in": False, "name": ""}
    )

    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
