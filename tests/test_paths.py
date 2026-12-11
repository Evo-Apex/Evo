"""数据文件夹的位置（paths.py，2026-12-06 的加固）：写成 `D:\\Games` 这样的完整路径就认，网络盘也认。

- `norm_path` / `same_path` / `inside`：`\\\\?\\C:\\…` 和 `C:\\…` 算同一个位置（以前直接比 `resolve()`，
  盘符串是 `\\\\?\\C:` 比不出来，"不许放进程序文件夹"的检查就是这么被绕过的）；`\\\\.\\` 前缀、`..`、大小写也统一
- `local_absolute`：写成完整路径就算——别的盘（D:、E:）放行，网络盘（`\\\\NAS\\Evo`）也放行；只拒 `\\\\?\\C:\\…`、
  `\\\\.\\…`、相对路径、含 `..` 的段
- `local_drive_absolute`：再严一档，只认有盘符的本机路径（删旧数据时用：NAS 上的旧数据留着，不跳网络去删）
- `read_pointer`：data_location.txt 里写的不是完整路径（`\\\\?\\`、`\\\\.\\`、相对路径、含 `..`）时当没写
  （走默认位置）并记一行日志；`resolve_data_dir` 跟着走默认位置
- `in_captures`：`\\\\?\\C:\\…` 开头的截图也算得出在不在截图文件夹里

运行：python tests/test_paths.py
"""

import tempfile
from pathlib import Path
from unittest import mock

from fake_game import _TEMP, report  # 要在项目代码之前导入（设置临时数据文件夹）

import paths

ROOT = Path(tempfile.mkdtemp(prefix="evo-paths-", dir=_TEMP))


def norm_checks():
    out = {}
    out["`\\\\?\\C:\\…` 和 `C:\\…` 是同一个位置（盘符串不一样，normcase 以后一样）"] = (
        paths.norm_path("\\\\?\\C:\\Windows") == paths.norm_path("C:\\Windows") == "c:\\windows"
        and paths.same_path("\\\\?\\C:\\Windows", "c:/windows"))
    out["`\\\\.\\C:\\…` 也去掉前缀；`..` 解开；大小写不分"] = (
        paths.norm_path("\\\\.\\C:\\Windows") == "c:\\windows"
        and paths.norm_path("C:\\Games\\..\\Windows") == "c:\\windows")
    with mock.patch.object(paths.os.path, "realpath", lambda p: p):  # realpath 会真的去找 server 这台机器，等好几秒
        unc = paths.norm_path("\\\\?\\UNC\\server\\share")
    out["`\\\\?\\UNC\\server\\share` 换成普通的 UNC 写法"] = unc == "\\\\server\\share"
    out["inside：里面、它自己算；`\\\\?\\` 开头的照样看得出来在不在程序文件夹里；隔壁不算"] = (
        paths.inside("\\\\?\\C:\\Program Files\\Evo\\Evo Tracker Data", "C:\\Program Files\\Evo")
        and paths.inside("C:\\Program Files\\Evo", "C:\\Program Files\\Evo")
        and not paths.inside("C:\\Program Files\\别的", "C:\\Program Files\\Evo")
        and not paths.inside("C:\\Program Files\\Evo2", "C:\\Program Files\\Evo"))
    return out


def local_checks():
    out = {}
    out["有盘符的绝对路径：放行（D 盘、E 盘这些别的盘是合法用法）"] = (
        paths.local_absolute("D:\\Games") and paths.local_absolute("e:/evo data")
        and paths.local_absolute('  "D:\\Evo Tracker Data"  '))
    out["网络路径（NAS）也放行：数据放 NAS 的玩家会用到（维护者 #75 意见 4）"] = (
        paths.local_absolute("\\\\NAS\\Evo Tracker Data"))
    bad = [text for text in ("\\\\?\\C:\\Evo", "\\\\.\\C:\\Evo", "Games",
                             "C:Games", "D:\\a\\..\\b", "", "   ", None) if paths.local_absolute(text)]
    out[f"`\\\\?\\`、`\\\\.\\`、相对路径、含 .. 的段、空的：不算（{bad}）"] = bad == []
    out["local_drive_absolute：有盘符的本机路径照收（删旧数据用这一档）"] = (
        paths.local_drive_absolute("D:\\Games") and paths.local_drive_absolute("e:/evo data"))
    bad_drive = [text for text in ("\\\\NAS\\Evo Tracker Data", "\\\\?\\C:\\Evo", "\\\\.\\C:\\Evo", "Games",
                                   "C:Games", "D:\\a\\..\\b", "", None)
                 if paths.local_drive_absolute(text)]
    out[f"local_drive_absolute：网络路径（NAS）、`\\\\?\\`、相对路径、含 .. 的段都不算（{bad_drive}）"] = bad_drive == []
    return out


def pointer_checks():
    out = {}
    folder = ROOT / "pointer"
    folder.mkdir(parents=True)
    pointer = folder / paths.POINTER_NAME
    real = ROOT / "数据"
    real.mkdir()
    pointer.write_text(str(real), encoding="utf-8")
    out["写的本机绝对路径：用它"] = paths.read_pointer(pointer) == real
    pointer.write_text(f'  "{real}"  \n', encoding="utf-8")
    out["前后空白、引号去掉"] = paths.read_pointer(pointer) == real
    pointer.write_text("", encoding="utf-8")
    out["空的：当没写"] = paths.read_pointer(pointer) is None
    pointer.unlink()
    out["没有这个文件：None"] = paths.read_pointer(pointer) is None

    logs, wrong = [], []
    for text in ("\\\\?\\C:\\Evo", "\\\\.\\C:\\Evo", "Evo Tracker Data", "D:\\a\\..\\b"):
        pointer.write_text(text, encoding="utf-8")
        logs.clear()
        if paths.read_pointer(pointer, logs.append) is not None or not (logs and "不是完整的路径" in logs[0]):
            wrong.append((text, logs))
    out[f"写的不是绝对路径（\\\\?\\、\\\\.\\、相对路径、含 ..）：当没写、记一行日志（{wrong}）"] = wrong == []
    # 网络路径放行以后，指路文件写 NAS 也认得（数据放 NAS 的玩家）
    pointer.write_text("\\\\NAS\\Evo Data", encoding="utf-8")
    logs2 = []
    got = paths.read_pointer(pointer, logs2.append)
    out[f"指路文件写网络路径（NAS）：照旧认，不当没写（{got}）"] = (
        got is not None and got.as_posix().startswith("//NAS/") and "Evo Data" in got.as_posix() and logs2 == [])

    exe, local = ROOT / "p" / "apps" / "Evo", ROOT / "p" / "local" / "Evo"
    exe.mkdir(parents=True)
    local.mkdir(parents=True)
    # 样本用 `\\?\C:\…`：本地当场就拒，不会去问文件系统（写 `\\attacker\share` 的话 Windows 真的会去连它，
    # 要等好几秒才超时，还可能把凭据交出去——2026-12-06 维护者 #75 意见 4）
    (local / paths.POINTER_NAME).write_text("\\\\?\\C:\\Evo", encoding="utf-8")
    with mock.patch.object(paths, "_in_temp", lambda p: False):
        found = paths.resolve_data_dir({}, True, exe, local)
    out["指路文件写的不是完整路径：走默认位置（程序旁边的 Evo Tracker Data），不拿它去找数据"] = found == (
        exe.parent / paths.DATA_NAME, "default")
    return out


def captures_checks():
    out = {}
    in_data = Path(paths.DATA_DIR) / "captures" / "live" / "01.png"
    out["截图在截图文件夹里：算（`\\\\?\\C:\\…` 开头的写法也算）"] = (
        paths.in_captures(in_data) and paths.in_captures(f"\\\\?\\{in_data}"))
    out["截图不在里面、截图文件夹本身：不算"] = (
        not paths.in_captures(Path(paths.DATA_DIR).parent / "别的" / "01.png")
        and not paths.in_captures(Path(paths.DATA_DIR) / "captures"))
    return out


def main():
    print("数据文件夹的位置（写成完整路径就认，设备路径、相对路径不认）")
    checks = {}
    for part in (norm_checks, local_checks, pointer_checks, captures_checks):
        checks.update(part())
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
