"""Steam 与 EA 本机只读账号识别及默认关闭开关契约测试"""

from pathlib import Path
import subprocess
import tempfile
from unittest import mock

from fake_game import report  # 要在项目代码之前导入 设置临时数据文件夹

from apex_config_files import ConfigError
import app_settings
import game_accounts
import panel_app
import paths
import platform_account
from process_info import Proc
import steam_nicknames
import storage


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
        procs=procs, reg=reg, nicknames_loader=lambda: (_ for _ in ()).throw(ConfigError("路径包含符号链接")),
    )
    checks = {
        "摘要跨设备稳定 带平台前缀且不含明文 ID":
            h1 == h2 and h1.startswith("steam:") and len(h1) == len("steam:") + 64
            and raw_id64 not in h1 and str(raw_id3) not in h1 and h1 != h_ea,
        "Steam 在线识别返回脱敏身份与内存昵称提示":
            got is not None and got.platform == "steam" and got.identity_key == h1
            and got.persona_hint == "测试玩家" and got.source == "steam_registry",
        "Steam 进程不在但注册表残留 ActiveUser 拒绝误判": stale is None,
        "loginusers.vdf 拒绝链接报错不影响 Steam 主身份识别":
            bad_vdf is not None and bad_vdf.identity_key == h1 and bad_vdf.persona_hint is None,
    }
    with tempfile.TemporaryDirectory(prefix="evo-steam-junc-") as tmp:
        root = Path(tmp)
        real_steam = root / "real_steam"
        (real_steam / "config").mkdir(parents=True)
        (real_steam / "config" / "loginusers.vdf").write_text('"users" {}', encoding="utf-8")
        junc = root / "steam_link"
        ok = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junc), str(real_steam)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).returncode == 0
        if ok:
            class FakeKey:
                def __enter__(self):
                    return self

                def __exit__(self, *_a):
                    return False

            with mock.patch.object(steam_nicknames.winreg, "OpenKey", return_value=FakeKey()), \
                    mock.patch.object(steam_nicknames.winreg, "QueryValueEx", return_value=(str(junc), 1)):
                try:
                    steam_nicknames.login_list()
                    raised = False
                except ConfigError:
                    raised = True
            checks["steam_nicknames 遇目录联接显式报 ConfigError 而非悄悄当找不到"] = raised
    return checks


def test_ea_detection():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-ea-test-") as tmp:
        root = Path(tmp)
        local, prog = _make_ea_env(root / "ok", userid="1009876543210")
        got = platform_account.detect_ea_account(local_dir=local, programdata_dir=prog)
        expected = platform_account.hash_identity("ea", "1009876543210")
        checks["EA 登录态定位 user.userid 并脱敏"] = (
            got is not None and got.platform == "ea" and got.identity_key == expected
            and "1009876543210" not in got.identity_key and "12345678901234567890" not in got.identity_key
            and got.source == "ea_userid"
        )
        no_cookie_local, no_cookie_prog = _make_ea_env(root / "logout1", cookie=False)
        checks["EA cookie.ini 消失但 telemetry.ini 残留时返回 None"] = (
            platform_account.detect_ea_account(local_dir=no_cookie_local, programdata_dir=no_cookie_prog) is None
        )
        null_local, null_prog = _make_ea_env(root / "logout2", cookie=True, login_source="NULL")
        checks["EA machine.ini lastestloginsource=NULL 按未登录处理"] = (
            platform_account.detect_ea_account(local_dir=null_local, programdata_dir=null_prog) is None
        )
        bad_tok_local, bad_tok_prog = _make_ea_env(root / "badtok", token="../../evil")
        checks["EA telemetry token 非纯数字拒绝读取"] = (
            platform_account.detect_ea_account(local_dir=bad_tok_local, programdata_dir=bad_tok_prog) is None
        )
        no_uid_local, no_uid_prog = _make_ea_env(root / "nouid", userid=None)
        checks["EA user_<token>.ini 缺 user.userid 返回 None"] = (
            platform_account.detect_ea_account(local_dir=no_uid_local, programdata_dir=no_uid_prog) is None
        )
        junction = root / "ea_junction"
        created_junction = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(local)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).returncode == 0
        if created_junction:
            checks["EA 目录为目录联接时拒绝读取"] = (
                platform_account.detect_ea_account(local_dir=junction, programdata_dir=prog) is None
            )
    return checks


def test_dual_launcher_arbitration_and_default_off():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="evo-dual-test-") as tmp:
        root = Path(tmp)
        ea_local, ea_prog = _make_ea_env(root / "dual", userid="1001112223334")
        ea_igo_local, ea_igo_prog = _make_ea_env(root / "dual_igo", userid="1001112223334", igo_pid=900)
        steam_id3 = 222333444
        steam_hash = platform_account.hash_identity("steam", str(steam_id3 + platform_account.STEAM_ID64_BASE))
        ea_hash = platform_account.hash_identity("ea", "1001112223334")

        procs_steam = {
            100: _proc(100, 1, "explorer.exe", created=1),
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
            400: _proc(400, 300, "eaanticheat.gameservicelauncher.exe", created=30),
            500: _proc(500, 400, "r5apex_dx12.exe", created=40),
        }
        reg_steam_on = {"active_user": steam_id3, "active_pid": 300, "running_app_id": 1172470, "apex_running": True}

        # 未回答首次提示时默认关闭 绝不读取平台账号
        app_settings.remove(platform_account.SETTING_KEY)
        got_default = platform_account.detect_current_account(
            respect_setting=True, procs=procs_steam, reg=reg_steam_on,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["未开启时默认关闭且需要首次提示 不主动读取 Steam 或 EA 账号"] = (
            platform_account.enabled() is False
            and platform_account.needs_prompt() is True
            and got_default is None
        )

        # 开启后正常识别
        platform_account.set_enabled(True)
        got1 = platform_account.detect_current_account(
            respect_setting=True, procs=procs_steam, reg=reg_steam_on,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["开启后双端在线且 Steam 启动 Apex 识别为 Steam"] = (
            got1 is not None and got1.platform == "steam" and got1.identity_key == steam_hash
        )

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
        checks["双端在线且 EA 启动 Apex 识别为 EA"] = (
            got2 is not None and got2.platform == "ea" and got2.identity_key == ea_hash
        )

        procs_broken_ea = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
            900: _proc(900, 99999, "r5apex_dx12.exe", created=40),
        }
        got3 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_broken_ea, reg=reg_steam_idle,
            local_dir=ea_igo_local, programdata_dir=ea_igo_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["加速器断父链加 EA IGO 日志命中 PID 识别为 EA"] = (
            got3 is not None and got3.platform == "ea" and got3.identity_key == ea_hash
        )

        got4 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_broken_ea, reg=reg_steam_idle,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["断父链无 EA IGO 日志但 Steam Running=0 归 EA"] = (
            got4 is not None and got4.platform == "ea" and got4.identity_key == ea_hash
        )

        procs_reused = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=500),
            900: _proc(900, 300, "r5apex_dx12.exe", created=40),
        }
        got5 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_reused, reg=reg_steam_on,
            local_dir=ea_igo_local, programdata_dir=ea_igo_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["PID 复用倒挂且双端信号冲突返回 None"] = got5 is None

        procs_idle_both = {
            200: _proc(200, 100, "eadesktop.exe", created=10),
            300: _proc(300, 100, "steam.exe", created=20),
        }
        got6 = platform_account.detect_current_account(
            respect_setting=False, procs=procs_idle_both, reg=reg_steam_idle,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["双端挂后台未开游戏返回 None"] = got6 is None

        platform_account.set_enabled(False)
        got7 = platform_account.detect_current_account(
            respect_setting=True, procs=procs_steam, reg=reg_steam_on,
            local_dir=ea_local, programdata_dir=ea_prog, nicknames_loader=lambda: (Path("C:/Steam"), {}),
        )
        checks["显式关闭后返回 None"] = got7 is None
        app_settings.remove(platform_account.SETTING_KEY)
    return checks


def test_panel_prompt_and_privacy_clear():
    checks = {}
    db = paths.DATA_DIR / "platform-panel-test.db"
    db.unlink(missing_ok=True)
    ident = platform_account.PlatformIdentity(
        platform="steam",
        identity_key=platform_account.hash_identity("steam", "76561198000055555"),
        source="test",
    )
    with storage.connect(db) as conn:
        acct = game_accounts.resolve_platform_account(conn, ident, player_name="PrivacyUser")
        storage.insert_match(conn, {"ended_at": "2026-12-01 20:00:00", "player_name": "PrivacyUser", "account_id": acct})

    app_settings.set_value("update_auto", False)
    app_settings.set_value("telemetry_consent", False)
    app_settings.remove(platform_account.SETTING_KEY)
    with mock.patch.dict(panel_app.app.config, {"DB": db}), \
         mock.patch.object(panel_app, "ask_autostart", return_value=False), \
         mock.patch.object(panel_app.old_data, "offer", return_value=None), \
         mock.patch.object(panel_app.installed, "ask_desktop", return_value=False):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        home = client.get("/").text
        idx = home.find('id="h-ask-platform-account"')
        ask_block = home[idx:home.find("</section>", idx)] if idx != -1 else ""
        checks["首次询问卡片默认关闭文案准确 两个按钮样式相同且无专业黑话与不可逆表述"] = (
            idx != -1
            and "默认关闭" in ask_block
            and "登录了 Evo 账户时会跟着云备份上传" in ask_block
            and "明文 ID" not in ask_block
            and "哈希值" not in ask_block
            and "不可逆" not in ask_block
            and "btn-primary" not in ask_block
            and ask_block.count('class="btn"') == 2
        )

        # 首次未存绑定时点「暂不开启」不应提示“已清空已保存的平台绑定记录”
        empty_db = paths.DATA_DIR / "platform-panel-first-no.db"
        with storage.connect(empty_db):
            pass
        with mock.patch.dict(panel_app.app.config, {"DB": empty_db}):
            first_no = client.post("/settings/platform-account", data={"token": token, "on": "0", "next": "/"},
                                   follow_redirects=True).text
        checks["首次点暂不开启不误报已清空绑定记录"] = (
            platform_account.enabled() is False and "已清空" not in first_no and "暂不开启" in first_no
        )
        app_settings.remove(platform_account.SETTING_KEY)

        settings_html = client.get("/settings").text
        data_pos = settings_html.find('id="h-data"')
        stats_pos = settings_html.find('id="stats"')
        plat_pos = settings_html.find('id="platform-account"')
        checks["平台账号识别开关位于设置页数据与隐私栏"] = data_pos != -1 and stats_pos != -1 and data_pos < plat_pos < stats_pos

        clear_resp = client.post("/settings/platform-account", data={"token": token, "on": "0", "next": "/settings"},
                                 follow_redirects=True).text
        with storage.connect(db) as conn:
            left_ids = conn.execute("SELECT COUNT(*) FROM account_identities").fetchone()[0]
            left_matches = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        checks["关闭平台账号开关立即清空已存绑定哈希且保留战绩"] = (
            platform_account.enabled() is False and left_ids == 0 and left_matches == 1
            and "已录制的录像和历史备份不受影响" in clear_resp
        )
    return checks


def main():
    print("Steam 与 EA 本机只读账号识别测试")
    checks = {}
    checks.update(test_hashing_and_steam())
    checks.update(test_ea_detection())
    checks.update(test_dual_launcher_arbitration_and_default_off())
    checks.update(test_panel_prompt_and_privacy_clear())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
