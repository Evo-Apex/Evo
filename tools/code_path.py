"""开发脚本（tools/ 里的）用：把程序代码所在的 code/ 加进 Python 找模块的路径，后面才能 import 程序代码。
用法：在 import 程序代码之前写 import code_path（类似 Stata 的 adopath + 文件夹）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # 项目文件夹
CODE = ROOT / "code"

# ⚠ 「已经在里面」**不等于**「排在最前面」（2026-12-22 第 96 轮）。原来只有一句
# `if str(CODE) not in sys.path: sys.path.insert(0, ...)`，于是：
#
# - `python tools/qt_complete.py` 当脚本跑 → `sys.path[0]` 是**脚本自己那个文件夹**（tools/）
# - `evo_fixture` 第 47 行又 `sys.path.insert(0, tools/)`（它 import 自己那套要 tools/ 在前）
# - 这时候 `code/` 已经在 `sys.path` 里了（第 1 位或第 2 位）→ 上面那句 `if` 不成立
#   → **code/ 一动不动，tools/ 压在上面**
#
# 后果是 `code/` 和 `tools/` 唯一的同名模块 **`qt_shots`** 被压住：
#
# | 文件 | 是什么 |
# |---|---|
# | `code/qt_shots.py` | 设置页数据栏下面那块截图统计，`attach_block()` 在这里 |
# | `tools/qt_shots.py` | 九页各截一张真窗口图的工具（第 84 轮加的） |
#
# `tools/` 在前 → `qt_settings.attach_shots()` 那句 `import qt_shots` 拿到工具那一份
# → `AttributeError: module 'qt_shots' has no attribute 'attach_block'` →
# 被 `qt_app.py:748` 那个 `except Exception` 吃掉、退成 `page.attach_shots()`
# → `ShotsBlock` + `SeasonImport` 两个类在 `qt_complete` 那本账上报成孤儿。
#
# Stata 的 `adopath +` 是**加在最前面**，这里照那个语义办：在里面就把 code/ 挪到第 0 位。
# 程序代码全在 `code/`、开发脚本全在 `tools/`，同名只有 `qt_shots` 一个（脚本扫过），
# 程序那份赢才对
_HERE = str(CODE)
if _HERE in sys.path:
    while _HERE in sys.path:
        sys.path.remove(_HERE)
sys.path.insert(0, _HERE)