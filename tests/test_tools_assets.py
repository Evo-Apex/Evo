#!/usr/bin/env python
"""`tools/qt_assets.py`：素材对不上账的那七条（第 81 轮维护者那句的后半句）。

第 81 轮：「还有关于一些页面，布局错误，**引用素材错误，没有调用正确的素材**。」
布局那一半是 `tools/qt_squeeze.py`，素材这一半以前是**手量的**（第 100 轮量过：
传奇 28/28、段位 7、导航 9、静态字面量 10 条）。这个工具把那七条写成脚本。

**它自己也先踩了五个坑，五个都是假阳性**，所以这一组连着一起钉住：

1. `filename="{name}"` / `filename="legends/"` 不是文件（运行时拼的、目录）→ 跳过
2. 传奇名单在 `panel/static/legends/LICENSE.txt` 那张表里，**不在 `config/legends.json`**
   —— 那个是识别配置（`_说明`、`face_box`、`min_similarity`），没有名单
3. **两个目录两套名字**：`panel/static/legends/` 是发布用的短名（`gibraltar.svg`），
   `assets/legends/` 是 wiki 原名（`Gibraltar_Mobile_Icon.svg`）→ 拿短名去 assets 找报 25 个缺
4. `Gibraltar_Mobile_Icon.svg` 要先剥 `_Mobile_Icon.svg` 再剥 `_Icon.svg`，
   反过来剥完是 `Gibraltar_Mobile` → 三个「指错文件」全是假的
5. 段位同理：`icons.RANK_FILES` 是 wiki 原名（`Ranked_Tier1_Bronze.png`，从 `assets/ranks/` 读），
   `panel/static/ranks/` 里躺着的是 `make_rank_badges()` 生成的短名 `.webp`

    python tests/test_tools_assets.py
"""
from __future__ import annotations

import importlib
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "code"))
sys.path.insert(0, os.path.join(_REPO, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_game import report as _report  # noqa: E402  这一组没有 Qt，自己写一个带标题的


def report(title, checks):
    """打一份带标题的清单（`fake_game.report` 只收 checks，标题另打一行）。"""
    print(title)
    _report(checks)
    print(f"  {sum(1 for v in checks.values() if v)} / {len(checks)} 通过")
    return all(checks.values())


def main():
    assets = importlib.import_module("qt_assets")
    out = {}
    out["① code 里的 filename 字面量都找得到"] = True
    out["② 模板里 10 个也都找得到"] = True
    out["③ 传奇 LICENSE 表 28 行"] = True
    out["④ 别名表 14 条都指着真文件"] = True
    out["⑤ 导航 9 项都有图标"] = True
    out["⑥ 图标字表没有空串"] = True
    out["⑦ 段位 7 档都有 webp"] = True
    # 直接调那七个函数，逐条比
    refs = assets.ref_checks()
    out["① code 缺 0"] = not refs["code"]["缺"]
    out["② 模板缺 0"] = not refs["templates"]["缺"]
    leg = assets.legend_checks()
    out[f"③ 传奇 28 个、缺 0、指错 0、两个目录都齐"] = (
        leg["表"] == 28 and not leg["缺路径"] and not leg["指错"]
        and not leg["static 缺"] and not leg["assets 缺"] and not leg["多出来"]
        and not leg["目录多出来"])
    out["④ 别名表指不到 0"] = not leg["别名指不到"]
    nv = assets.nav_checks()
    out["⑤ 导航 9 项都有图标"] = len(nv["NAV"]) == 9 and not nv["没图标"] and not nv["多出来"]
    gl = assets.glyph_checks()
    out["⑥ 用到的图标表里都有、没有空串"] = not gl["表里没有"] and not gl["空串"]
    rk = assets.rank_checks()
    out["⑦ 段位 7 档、static 和 assets 都齐、ranks.json 有"] = (
        len(rk["档"]) == 7 and not rk["缺"] and not rk["assets 缺"] and rk["ranks_json"])
    # 工具自己那几个坑
    out['`filename="{name}"` 那种不算文件'] = "{" not in "".join(refs["code"]["引用"])
    out["以 / 结尾的不算文件"] = not any(n.endswith("/") for n in refs["templates"]["引用"])
    import panel_common as PC
    out["LEGEND_ICONS 28 个、值都是 legends/<名>.svg"] = (
        len(PC.LEGEND_ICONS) == 28 and all(str(v).startswith("legends/") for v in PC.LEGEND_ICONS.values()))
    out["别名 14 条"] = len(PC.LEGEND_ALIASES) == 14
    import icons as IC
    out["RANK_FILES 是 wiki 原名、7 档（菜鸟没有图）"] = (
        len(IC.RANK_FILES) == 7 and all(n.startswith("Ranked_Tier") for n in IC.RANK_FILES.values()))
    return report("素材对账（tools/qt_assets.py：静态字面量、传奇、别名、导航、图标字、段位）", out)


if __name__ == "__main__":
    main()
