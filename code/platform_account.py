"""只读识别本机当前登录的 Steam / EA 游戏账号，用于区分同名账号与隔离战绩、开箱、录像。

原则 1（只看不动）：
- 绝不写 Steam、EA App 或游戏目录里的任何文件，绝不打开或读写游戏进程内存，绝不结束/重启任何客户端。
- 进程父子链仅通过 process_info.snapshot()（NtQuerySystemInformation）读取，不调用 OpenProcess。
- EA 登录态门禁仅检查 cookie.ini 是否存在（且非符号链接），绝不读取 cookie.ini 的内容。
- 所有原始平台 ID（SteamID64 / SteamID3 / EA user.userid / telemetry token）仅在内存里做单向 SHA-256 哈希，
  不返回、不写日志、不落库、不暴露给前端。

用法：python code/platform_account.py   → 打印当前识别结果（已脱敏，不含原始平台 ID）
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
    """脱敏后的本机游戏平台身份：只携带单向哈希键，绝不含原始平台 ID。"""

    platform: str  # "steam" 或 "ea"
    identity_key: str  # 例如 "steam:<64位十六进制SHA-256>"
    persona_hint: str | None = None  # 可选公开展示名提示（绝非登录用户名/邮箱）
    source: str = ""  # 诊断来源："steam_registry" / "ea_userid"


# ---------- 开关与首次提示状态 ----------

def consent():
    """True = 已开启，False = 已关闭，None = 还没回答首次提示。"""
    value = app_settings.get(SETTING_KEY)
    return value if type(value) is bool else None


def enabled():
    """是否允许自动识别 Steam / EA 账号：默认开启，玩家在首次提示或设置页关闭后停用。"""
    return consent() is not False


def needs_prompt():
    """是否还要显示首次提示（弹窗默认开启，玩家点一次保持开启或关闭后不再出现）。"""
    return consent() is None


def set_enabled(on):
    app_settings.set_value(SETTING_KEY, bool(on))


# ---------- 单向哈希与安全只读工具 ----------

def hash_identity(platform, raw_id):
    """跨设备一致的单向不可逆哈希：换电脑合并云备份时能对齐同一个 Steam / EA 账号，且不存明文 ID。"""
    if platform not in ("steam", "ea"):
        raise ValueError(f"不支持的平台：{platform}")
    raw = str(raw_id or "").strip()
    if not raw:
        raise ValueError("平台标识不能为空")
    digest = hashlib.sha256(f"evo:{platform}:v1:{raw}".encode("utf-8")).hexdigest()
    return f"{platform}:{digest}"


def _safe_is_file(path):
    """仅判断常规非链接文件是否存在，不打开也不读内容（用于 cookie.ini 门禁和 IGO 日志探测）。"""
    if path is None:
        return False
    try:
        _refuse_links(path)
        return path.is_file()
    except (ConfigError, OSError):
        return False


def _read_ini_kv(path, limit=MAX_INI_BYTES):
    """只读解析简单 key=value 文本，拒绝符号链接/目录联接并限制大小。"""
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


# ---------- Steam 只读读取 ----------

def _query_reg_dword(subkey, value_name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
    except OSError:
        return None
    return value if type(value) is int else None


def read_steam_registry():
    """读取 Steam 当前进程和运行状态（纯只读 HKCU）。"""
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
    """识别当前活跃登录的 Steam 账号，返回脱敏后的 PlatformIdentity 或 None。"""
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
    except (OSError, ValueError):
        persona = None
    return PlatformIdentity(
        platform="steam",
        identity_key=hash_identity("steam", steam_id64),
        persona_hint=persona,
        source="steam_registry",
    )


# ---------- EA Desktop 只读读取 ----------

def ea_local_dir():
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Electronic Arts" / "EA Desktop" if base else None


def ea_programdata_dir():
    base = os.environ.get("PROGRAMDATA")
    return Path(base) / "EA Desktop" if base else None


def _ea_logged_in(local_dir, programdata_dir):
    """EA App 登录门禁：cookie.ini 必须存在（只判存在不读内容），且 machine.ini 未标 NULL。"""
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
    """检查 EA App 是否为当前运行的游戏 PID 生成了 IGO 日志（只判文件存在，不读内容）。"""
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
    """识别当前活跃登录的 EA App 账号（telemetry.ini token → user_<token>.ini user.userid）。"""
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


# ---------- 启动来源仲裁与统一入口 ----------

def _ancestor_launcher(proc, procs):
    """沿进程父链向上追溯（带环检测与 PID 复用时间戳校验），命中 Steam 或 EA 启动器即返回。"""
    cur = proc
    seen = {cur.pid}
    for _ in range(MAX_ANCESTOR_HOPS):
        parent_pid = cur.parent
        if not parent_pid or parent_pid in seen:
            return None
        parent = procs.get(parent_pid)
        if parent is None:
            return None
        # 父进程退出后 PID 可能被系统复用给更晚启动的无关进程，创建时间倒挂即停止追溯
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
    """判定当前运行的游戏由哪一个平台启动（"steam" / "ea" / None）。无法唯一确定时返回 None。"""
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
    """识别当前活跃的平台账号。关闭开关、未登录或双端歧义时返回 None。"""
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
