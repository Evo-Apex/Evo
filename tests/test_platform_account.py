"""Steam / EA 本机只读账号识别与开关契约测试（platform_account.py、首次提示卡、设置页开关）。

运行：python tests/test_platform_account.py
"""

from pathlib import Path
import subprocess
import tempfile

from fake_game import report  # 要在项目代码之前导入（设置隔离的临时数据文件夹）

import app_settings
import autostart
import panel_app
import platform_account
from process_info import Proc
import telemetry


def _proc(pid, parent, name, created=100):
    return Proc(pid=pid, parent=parent, name=name.lower(), created=created, cpu=0.0, memory=10.0)


def _make_ea_env(root, *, cookie=True, token="12345678901234567890", userid="1001234567890",
                 login_source="EA", igo_pid=None):
    local = root / "local" / "EA Desktop"
    prog = root / "prog" / "EA Desktop"
    local.mkdir(parents=True, exist_ok=True)
    prog.mkdir(parents=True, exist_ok=True)
    if cookie:
        (local / "cookie.ini").write_bytes(b"SECRET_COOKIE_SHOULD_NEVER_BE_READ")
    if token is not None:
        (local / "telemetry.ini").write_text(f"token={token}\ncorrelationId=abcd-1234\n", encoding="utf-8")
        if token.isdigit():
            lines = ["user.windowscreenwidth=1920"]
            if userid is not None:
                lines.append(f"user.userid={userid}")
            (local / f"user_{token}.ini").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if login_source is not None:
        (prog / "machine.ini").write_text(f"machine.lastestloginsource={login_source}\n", encoding="utf-8")
    if igo_pid is not None:
        logs = local / "Logs"
        logs.mkdir(exist_ok=True)
        (logs / f"IGO_r5apex_dx12_{igo_pid}.log").write_text("ok\n", encoding="utf-8")
    return local, prog


def test_hashing_and_steam():
    raw_id3 = 123456789
    raw_id64 = str(raw_id3 + platform_account.STEAM_ID64_BASE)
    h1 = platform_account.hash_identity("steam", raw_id64)
    h2 = platform_account.hash_identity("steam", raw_id64)
    h_ea = platform_account.hash_identity("ea", raw_id64)

    procs = {500: _proc(500, 100, "steam.exe", created=10)}
    reg = {"active_user": raw_id3, "active_pid": 500, "running_app_id": 0, "apex_running": False}
    got = platform_account.detect_steam_account(
        procs=procs, reg=reg, nicknames_loader=lambda: (Path("C:/Steam"), {str(raw_id3): "  测试玩家  "}),
    )
    stale = platform_account.detect_steam_account(
        procs={999: _proc(999, 100, "explorer.exe", created=10)}, reg=reg,
        nicknames_loader=lambda: (Path("C:/Steam"), {}),
    )
    bad_vdf = platform_account.detect_steam_account(
        procs=procs, reg=reg, nicknames_loader=lambda: (_ for _ in ()).throw(ValueError("bad vdf")),
    )
    return {
        f"单向哈希跨设备稳定、带平台前缀且不含明文 ID（{h1[:20]}…）":
            h1 == h2 and h1.startswith("steam:") and len(h1) == len("steam:") + 64
            and raw_id64 not in h1 and str(raw_id3) not in h1 and h1 != h_ea,
        f"Steam 在线识别返回脱敏身份与昵称提示（{got}）":
            got is not None and got.platform == "steam" and got.identity_key == h1
            and got.persona_hint == "测试玩家" and got.source == "steam_registry",
        f"Steam 进程不在但注册表残留 ActiveUser：拒绝误判（{stale}）": stale is None,
        f"loginusers.vdf 损坏不影响 Steam 主身份识别（{bad_vdf}）":
            bad_vdf is not None and bad_vdf.identity_key == h1 and bad_vdf.persona_hint is None,
    }


def test_ea_detection():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-ea-test-") as tmp:
        root = Path(tmp)
        local, prog = _make_ea_env(root / "ok", userid="1009876543210")
        got = platform_account.detect_ea_account(local_dir=local, programdata_dir=prog)
        expected = platform_account.hash_identity("ea", "1009876543210")
        checks[f"EA 登录态通过 telemetry token 定位 user.userid 并脱敏（{got}）"] = (
            got is not None and got.platform == "ea" and got.identity_key == expected
            and "1009876543210" not in got.identity_key and "12345678901234567890" not in got.identity_key
            and got.source == "ea_userid"
        )

        # 退登门禁：cookie.ini 消失但 telemetry.ini 残留旧号
        no_cookie_local, no_cookie_prog = _make_ea_env(root / "logout1", cookie=False)
        checks["EA 退出后 cookie.ini 消失、telemetry.ini 残留旧号：必须返回 None"] = (
            platform_account.detect_ea_account(local_dir=no_cookie_local, programdata_dir=no_cookie_prog) is None
        )

        # machine.ini 显式标记 NULL
        null_local, null_prog = _make_ea_env(root / "logout2", cookie=True, login_source="NULL")
        checks["EA machine.ini lastestloginsource=NULL：按未登录处理"] = (
            platform_account.detect_ea_account(local_dir=null_local, programdata_dir=null_prog) is None
        )

        # 路径穿越 token 与缺失 user.userid
        bad_tok_local, bad_tok_prog = _make_ea_env(root / "badtok", token="../../evil")
        checks["EA telemetry token 非纯数字（防路径穿越）：拒绝读取"] = (
            platform_account.detect_ea_account(local_dir=bad_tok_local, programdata_dir=bad_tok_prog) is None
        )
        no_uid_local, no_uid_prog = _make_ea_env(root / "nouid", userid=None)
        checks["EA user_<token>.ini 尚无 user.userid：返回 None 不造临时分裂键"] = (
            platform_account.detect_ea_account(local_dir=no_uid_local, programdata_dir=no_uid_prog) is None
        )

        # 目录联接（Windows Junction，无需管理员权限）：必须拒绝读取
        junction = root / "ea_junction"
        created_junction = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(local)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).returncode == 0
        if created_junction:
            checks["EA 目录为目录联接（Junction）：按安全边界拒绝读取"] = (
                platform_account.detect_ea_account(local_dir=junction, programdata_dir=prog) is None
            )
    return checks


def test_dual_launcher_arbitration():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-dual-test-") as tmp:
        root = Path(tmp)
        ea_local, ea_prog = _make_ea_env(root / "dual", userid="1001112223334")
        ea_igo_local, ea_igo_prog = _make_ea_env(root / "dual_igo", userid="1001112223334", igo_pid=900)
        steam_id3 = 222333444
        steam_hash = platform_account.hash_identity("steam", str(steam_id3 + platform_account.STEAM_ID64_BASE))
        ea_hash = platform_account.hash_identity("ea", "1001112223334")

        # 场景 1：EA 挂后台在线，Steam 启动 Apex（完整父链）
        procs_steam = {
            100: _proc(100, 1, "explorer.exe", created=1),
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
            400: _proc(400, 300, "eaanticheat.gameservicelauncher.exe", created=30),
            500: _proc(500, 400, "r5apex_dx12.exe", created=40),
        }
        reg_steam_on = {"active_user": steam_id3, "active_pid": 300, "running_app_id": 1172470, "apex_running": True}
        got1 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_steam, reg=reg_steam_on,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"双端在线 + Steam 启动 Apex（完整父链）：识别为 Steam（{got1}）"] = (
            got1 is not None and got1.platform == "steam" and got1.identity_key == steam_hash
        )

        # 场景 2：Steam 挂后台在线，EA 启动 Apex（完整父链）
        procs_ea = {
            100: _proc(100, 1, "explorer.exe", created=1),
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
            400: _proc(400, 200, "eaanticheat.gameservicelauncher.exe", created=30),
            500: _proc(500, 400, "r5apex_dx12.exe", created=40),
        }
        reg_steam_idle = {"active_user": steam_id3, "active_pid": 300, "running_app_id": 0, "apex_running": False}
        got2 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_ea, reg=reg_steam_idle,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"双端在线 + EA 启动 Apex（完整父链）：识别为 EA（{got2}）"] = (
            got2 is not None and got2.platform == "ea" and got2.identity_key == ea_hash
        )

        # 场景 3：加速器断了父链 + EA IGO 日志命中当前 PID
        procs_broken_ea = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
            900: _proc(900, 99999, "r5apex_dx12.exe", created=40),
        }
        got3 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_broken_ea, reg=reg_steam_idle,
            local_dir=ea_igo_local, programdata_dir=ea_igo_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"断父链 + EA IGO 日志命中游戏 PID：识别为 EA（{got3}）"] = (
            got3 is not None and got3.platform == "ea" and got3.identity_key == ea_hash
        )

        # 场景 4：断父链 + Steam 明确 Running=0 + EA 关了 IGO 无日志 → 仍归 EA
        got4 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_broken_ea, reg=reg_steam_idle,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"断父链 + 无 EA IGO 日志但 Steam 明确 Running=0：归 EA（{got4}）"] = (
            got4 is not None and got4.platform == "ea" and got4.identity_key == ea_hash
        )

        # 场景 5：PID 复用倒挂（steam.exe 比 r5apex 更晚启动）+ 两端信号冲突 → 返回 None 不乱猜
        procs_reused = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=500),  # 复用 PID 且晚于游戏启动
            900: _proc(900, 300, "r5apex_dx12.exe", created=40),
        }
        got5 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_reused, reg=reg_steam_on,
            local_dir=ea_igo_local, programdata_dir=ea_igo_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"PID 复用时间戳倒挂且 Steam/EA 信号冲突：返回 None 不盲猜（{got5}）"] = got5 is None

        # 场景 6：双端挂后台、没开游戏 → 返回 None 不盲猜
        procs_idle_both = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
        }
        got6 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_idle_both, reg=reg_steam_idle,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"双端同时挂后台且未开游戏：返回 None 不盲猜（{got6}）"] = got6 is None

        # 场景 7：用户关闭开关 → respect_setting=True 直接返回 None
        platform_account.set_enabled(False)
        got7 = platform_account.detect_current_account(
            respect_setting=True, procs=procs_steam, reg=reg_steam_on,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks[f"关闭开关后 respect_setting=True 直接返回 None（{got7}）"] = got7 is None
        app_settings.remove(platform_account.SETTING_KEY)
    return checks


def test_panel_prompt_and_switch():
    app_settings.remove(platform_account.SETTING_KEY)
    app_settings.set_value("update_auto", False)
    app_settings.set_value(autostart.NEVER_KEY, True)
    telemetry.set_consent(False)

    token = panel_app.app.config["TOKEN"]
    client = panel_app.app.test_client()

    home_before = client.get("/").get_data(as_text=True)
    default_on = platform_account.enabled() and platform_account.needs_prompt()
    no_csrf = client.post("/settings/platform-account", data={"on": "0"}).status_code
    bad_val = client.post("/settings/platform-account", data={"token": token, "on": "maybe"}).status_code

    off_reply = client.post("/settings/platform-account",
                            data={"token": token, "on": "0", "next": "/"}, follow_redirects=True).get_data(as_text=True)
    off_state = (platform_account.enabled(), platform_account.needs_prompt())
    settings_off = client.get("/settings").get_data(as_text=True)

    on_reply = client.post("/settings/platform-account",
                           data={"token": token, "on": "1", "next": "/settings"}, follow_redirects=True).get_data(as_text=True)
    on_state = (platform_account.enabled(), platform_account.needs_prompt())
    settings_on = client.get("/settings").get_data(as_text=True)

    return {
        f"首次打开前默认开启且需要弹窗提示（default_on={default_on}）": default_on,
        "首次打开首页渲染顶部提示卡（含“保持开启”和“关闭”）":
            'id="h-ask-platform-account"' in home_before and "保持开启" in home_before,
        f"缺少 POST 口令拒绝（status={no_csrf}）": no_csrf == 403,
        f"非法开关值拒绝（status={bad_val}）": bad_val == 400,
        f"点关闭后停用且不再弹窗（state={off_state}）":
            off_state == (False, False) and 'id="h-ask-platform-account"' not in off_reply,
        "设置页开关在关闭态显示 aria-checked=\"false\"":
            'aria-labelledby="platform-account-name"' in settings_off and 'aria-checked="false"' in settings_off,
        f"设置页重新开启后生效（state={on_state}）":
            on_state == (True, False) and "已开启自动识别本机 Steam / EA 账号" in on_reply
            and 'aria-checked="true"' in settings_on,
    }


def main():
    print("Steam / EA 本机只读账号识别与开关测试")
    checks = {}
    checks.update(test_hashing_and_steam())
    checks.update(test_ea_detection())
    checks.update(test_dual_launcher_arbitration())
    checks.update(test_panel_prompt_and_switch())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
