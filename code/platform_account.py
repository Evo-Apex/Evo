"""只读识别本机当前登录的 Steam 或 EA 游戏账号 用于区分同名账号与隔离战绩 开箱 录像

默认关闭 仅在玩家开启后才探测 绝不写 Steam EA App 或游戏文件 不读内存 不结束进程
进程父子链通过 process_info.snapshot 读取 EA 登录态仅查 cookie.ini 是否存在且非链接
原始 SteamID 与 EA userid 仅在内存中转成带平台前缀的 SHA-256 摘要 不返回不落盘明文
"""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import winreg

from apex_config_files import ConfigError, _refuse_links
import app_settings
import game_detect
import process_info
import steam_nicknames

SETTING_KEY = "platform_account_detect"
STEAM_APP_ID = 1172470
STEAM_ID64_BASE = 76561197960265728

STEAM_LAUNCHERS = frozenset({"steam.exe", "steamwebhelper.exe"})
EA_LAUNCHERS = frozenset({"eadesktop.exe", "ealauncher.exe", "eabackgroundservice.exe", "link2ea.exe"})
GAME_STEMS = tuple(name[:-4] if name.endswith(".exe") else name for name in sorted(game_detect.GAME_PROCESSES))

MAX_TELEMETRY_BYTES = 64 * 1024
MAX_INI_BYTES = 256 * 1024
MAX_ANCESTOR_HOPS = 16
MAX_PERSONA_LEN = 64

TOKEN_RE = re.compile(r"^[0-9]{6,32}$")
USERID_RE = re.compile(r"^[0-9]{6,20}$")


@dataclass(frozen=True)
class PlatformIdentity:
    """脱敏后的本机游戏平台身份 只携带 SHA-256 摘要键 不含原始平台 ID"""

    platform: str
    identity_key: str
    persona_hint: str | None = None
    source: str = ""


def consent():
    """True 已开启 False 已关闭 None 未回答首次提示"""
    value = app_settings.get(SETTING_KEY)
    return value if type(value) is bool else None


def enabled():
    """默认关闭 仅在玩家明确开启后允许读取本机 Steam 或 EA 账号状态"""
    return consent() is True


def needs_prompt():
    """首次打开前询问一次 玩家选完开启或不用后不再提示"""
    return consent() is None


def set_enabled(on):
    app_settings.set_value(SETTING_KEY, bool(on))


def hash_identity(platform, raw_id):
    """生成跨设备一致的带平台前缀 SHA-256 摘要 不存明文平台 ID"""
    if platform not in ("steam", "ea"):
        raise ValueError(f"不支持的平台：{platform}")
    raw = str(raw_id or "").strip()
    if not raw:
        raise ValueError("平台标识不能为空")
    digest = hashlib.sha256(f"evo:{platform}:v1:{raw}".encode("utf-8")).hexdigest()
    return f"{platform}:{digest}"


def _safe_is_file(path):
    """仅判断常规非链接文件是否存在 不打开也不读取内容"""
    if path is None:
        return False
    try:
        _refuse_links(path)
        return path.is_file()
    except (ConfigError, OSError):
        return False


def _read_ini_kv(path, limit=MAX_INI_BYTES):
    """只读解析 key=value 文本 拒绝符号链接与目录联接并限制大小"""
    if path is None:
        return None
    try:
        _refuse_links(path)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except (ConfigError, OSError):
        return None
    if len(raw) > limit:
        return None
    text = raw.decode("utf-8-sig", errors="replace")
    result = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip().casefold()
        if key:
            result[key] = value.strip()
    return result


def _query_reg_dword(subkey, value_name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
    except OSError:
        return None
    return value if type(value) is int else None


def read_steam_registry():
    """只读查询 HKCU 下的 Steam 活跃进程与运行状态"""
    active_user = _query_reg_dword(r"Software\Valve\Steam\ActiveProcess", "ActiveUser")
    active_pid = _query_reg_dword(r"Software\Valve\Steam\ActiveProcess", "pid")
    running_app_id = _query_reg_dword(r"Software\Valve\Steam", "RunningAppID")
    apex_raw = _query_reg_dword(rf"Software\Valve\Steam\Apps\{STEAM_APP_ID}", "Running")
    return {
        "active_user": active_user if active_user is not None and 0 < active_user <= 0xFFFFFFFF else None,
        "active_pid": active_pid if active_pid is not None and active_pid > 0 else None,
        "running_app_id": running_app_id,
        "apex_running": True if apex_raw == 1 else (False if apex_raw == 0 else None),
    }


def _steam_alive(procs, reg):
    active_user = (reg or {}).get("active_user")
    active_pid = (reg or {}).get("active_pid")
    if not (isinstance(active_user, int) and 0 < active_user <= 0xFFFFFFFF):
        return False
    if not (isinstance(active_pid, int) and active_pid > 0):
        return False
    if procs:
        proc = procs.get(active_pid)
        return proc is not None and proc.name == "steam.exe"
    return True


def detect_steam_account(*, procs=None, reg=None, nicknames_loader=None):
    """识别当前活跃登录的 Steam 账号 返回脱敏后的 PlatformIdentity 或 None"""
    reg = read_steam_registry() if reg is None else reg
    procs = process_info.snapshot() if procs is None else procs
    if not _steam_alive(procs, reg):
        return None
    active_user = reg["active_user"]
    steam_id64 = str(active_user + STEAM_ID64_BASE)
    persona = None
    loader = steam_nicknames.login_list if nicknames_loader is None else nicknames_loader
    try:
        _, accounts = loader()
        candidate = accounts.get(str(active_user))
        if isinstance(candidate, str) and candidate.strip():
            persona = candidate.strip()[:MAX_PERSONA_LEN]
    except (ConfigError, OSError, ValueError):
        persona = None
    return PlatformIdentity(
        platform="steam",
        identity_key=hash_identity("steam", steam_id64),
        persona_hint=persona,
        source="steam_registry",
    )


def ea_local_dir():
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Electronic Arts" / "EA Desktop" if base else None


def ea_programdata_dir():
    base = os.environ.get("PROGRAMDATA")
    return Path(base) / "EA Desktop" if base else None


def _ea_logged_in(local_dir, programdata_dir):
    """检查 EA App 登录门禁 cookie.ini 必须存在且 machine.ini 未标 NULL"""
    if local_dir is None or not _safe_is_file(local_dir / "cookie.ini"):
        return False
    if programdata_dir is not None:
        machine = _read_ini_kv(programdata_dir / "machine.ini")
        if machine is not None:
            for key in ("machine.lastestloginsource", "machine.latestloginsource"):
                value = machine.get(key)
                if value is not None and value.casefold() == "null":
                    return False
    return True


def _ea_alive(procs, local_dir, programdata_dir):
    if not _ea_logged_in(local_dir, programdata_dir):
        return False
    if procs:
        return any(p.name in ("eadesktop.exe", "eabackgroundservice.exe", "ealauncher.exe") for p in procs.values())
    return True


def _ea_has_igo_log(local_dir, apex_pids):
    """检查 EA App 是否为当前游戏 PID 生成 IGO 日志 仅判文件存在"""
    if local_dir is None or not apex_pids:
        return False
    logs_dir = local_dir / "Logs"
    try:
        _refuse_links(logs_dir)
        if not logs_dir.is_dir():
            return False
    except (ConfigError, OSError):
        return False
    for pid in apex_pids:
        for stem in GAME_STEMS:
            if _safe_is_file(logs_dir / f"IGO_{stem}_{pid}.log"):
                return True
    return False


def detect_ea_account(*, local_dir=None, programdata_dir=None):
    """识别当前活跃登录的 EA App 账号 读取 user.userid 并转成摘要"""
    local_dir = ea_local_dir() if local_dir is None else local_dir
    programdata_dir = ea_programdata_dir() if programdata_dir is None else programdata_dir
    if not _ea_logged_in(local_dir, programdata_dir):
        return None
    telemetry = _read_ini_kv(local_dir / "telemetry.ini", limit=MAX_TELEMETRY_BYTES)
    if not telemetry:
        return None
    token = telemetry.get("token", "")
    if not TOKEN_RE.fullmatch(token):
        return None
    user_kv = _read_ini_kv(local_dir / f"user_{token}.ini")
    if not user_kv:
        return None
    userid = user_kv.get("user.userid", "")
    if not USERID_RE.fullmatch(userid):
        return None
    return PlatformIdentity(
        platform="ea",
        identity_key=hash_identity("ea", userid),
        persona_hint=None,
        source="ea_userid",
    )


def _ancestor_launcher(proc, procs):
    """沿进程父链向上追溯 带环检测与 PID 复用时间戳校验"""
    cur = proc
    seen = {cur.pid}
    for _ in range(MAX_ANCESTOR_HOPS):
        parent_pid = cur.parent
        if not parent_pid or parent_pid in seen:
            return None
        parent = procs.get(parent_pid)
        if parent is None:
            return None
        # 父进程创建时间晚于子进程说明 PID 已复用 立刻停止追溯
        if cur.created and parent.created and cur.created < parent.created:
            return None
        if parent.name in STEAM_LAUNCHERS:
            return "steam"
        if parent.name in EA_LAUNCHERS:
            return "ea"
        seen.add(parent_pid)
        cur = parent
    return None


def detect_launcher(*, procs=None, reg=None, local_dir=None, programdata_dir=None):
    """判定当前运行的游戏由哪一个平台启动 无法唯一确定时返回 None"""
    procs = process_info.snapshot() if procs is None else procs
    reg = read_steam_registry() if reg is None else reg
    local_dir = ea_local_dir() if local_dir is None else local_dir
    programdata_dir = ea_programdata_dir() if programdata_dir is None else programdata_dir

    apex_procs = [p for p in procs.values() if p.name in game_detect.GAME_PROCESSES]
    if apex_procs:
        hits = {found for p in apex_procs if (found := _ancestor_launcher(p, procs)) is not None}
        if len(hits) == 1:
            return hits.pop()
        if len(hits) > 1:
            return None

    steam_apex = True if (reg.get("apex_running") is True or reg.get("running_app_id") == STEAM_APP_ID) else (
        False if reg.get("apex_running") is False else None
    )
    ea_apex = _ea_has_igo_log(local_dir, [p.pid for p in apex_procs]) if apex_procs else False

    if steam_apex is True and not ea_apex:
        return "steam"
    if ea_apex and steam_apex is not True:
        return "ea"
    if steam_apex is True and ea_apex:
        return None

    steam_on = _steam_alive(procs, reg)
    ea_on = _ea_alive(procs, local_dir, programdata_dir)
    if steam_on and not ea_on:
        return "steam"
    if ea_on and not steam_on:
        return "ea"
    if apex_procs and steam_on and ea_on and steam_apex is False:
        return "ea"
    return None


def detect_current_account(
    *,
    respect_setting=True,
    procs=None,
    reg=None,
    local_dir=None,
    programdata_dir=None,
    nicknames_loader=None,
):
    """识别当前活跃的平台账号 关闭开关 未登录或双端歧义时返回 None"""
    if respect_setting and not enabled():
        return None
    procs = process_info.snapshot() if procs is None else procs
    reg = read_steam_registry() if reg is None else reg
    local_dir = ea_local_dir() if local_dir is None else local_dir
    programdata_dir = ea_programdata_dir() if programdata_dir is None else programdata_dir

    launcher = detect_launcher(procs=procs, reg=reg, local_dir=local_dir, programdata_dir=programdata_dir)
    if launcher == "steam":
        return detect_steam_account(procs=procs, reg=reg, nicknames_loader=nicknames_loader)
    if launcher == "ea":
        return detect_ea_account(local_dir=local_dir, programdata_dir=programdata_dir)
    return None


if __name__ == "__main__":
    found = detect_current_account(respect_setting=False)
    if found is None:
        print(f"开关：{'开' if enabled() else '关'}；当前未唯一识别到活跃的 Steam / EA 账号。")
    else:
        short_hash = found.identity_key.split(":", 1)[1][:12]
        print(f"开关：{'开' if enabled() else '关'}；平台：{found.platform}（{found.source}），"
              f"摘要：{found.platform}:{short_hash}…，昵称提示：{'有' if found.persona_hint else '无'}")
