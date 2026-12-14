"""一键更新公共底层（纯标准库）：版本号解析、共享异常与 JSON/文本读写。

作为叶子模块被 update_check / mirrorchyan / updater / update_download / update_install 共享，
不导入任何项目内模块，避免模块间循环依赖。
"""

import json
import re


class UpdateError(Exception):
    """一键更新没法继续，str(e) 是给用户看的原因。"""


class RestoreError(UpdateError):
    """没装上，而且没能恢复原来的版本（只能去官网重新下载）。"""


def version_tuple(text):
    """"0.10.2" → (0, 10, 2, 1, 0)，用来比较新旧；格式不对返回 None。
    测试版（2026-11-20 起：录像的实验版 0.7.0b 只发 QQ 群）"0.7.0b" → (0, 7, 0, 0, 1)、"0.7.0b2" → (0, 7, 0, 0, 2)：
    比之前的正式版都新（装着测试版不会被提醒更新回 0.6.x），比同号的正式版旧（正式 0.7.0 出来时能一键更新过去）。"""
    m = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:b([0-9]*))?", str(text or "").strip())
    if not m:
        return None
    major, minor, patch, test = m.groups()
    try:
        # 数字太长（4301 位以上）会让 int() 抛 ValueError：以前会从 check() 一路逃出去，更新线程静默死掉、
        # 设置页 500（2026-12-06）。`\d` 也换成 `[0-9]`——全角/数学数字（"𝟙"）int() 同样认，会被当成合法版本号。
        return (int(major), int(minor), int(patch)) + ((1, 0) if test is None else (0, int(test or 1)))
    except ValueError:
        return None


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
