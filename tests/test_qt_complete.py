"""完善度总账钉住（`tools/qt_complete.py`）。

回答一个问题：**壳还缺什么。** 四类缺陷各一个探测器，外加那个走过十一页的遍历。

1. **遍历**：页是懒建的，`win.pages` 里只有当前那一页存在 —— 一次 `findChildren` 只看得到
   415 个 widget、35 种类。所以每个 `nav.NAV` 的 key 都 `show_page` 一遍，再把页里那些
   `objectName() == "evoNav"` 的可勾选按钮点一遍（电竞三个子页、设置各段就是这么长出来的），
   每趟只累加**种类数**不累加实例（页面可能被删，实例攒不住）。修好以后 35 种 → 121 种、
   415 个 → 58514 个。
2. **A 内联组件没挂上**：`code/qt_*.py` 里声明的 widget 类，扫完十一页一个实例都没有。
3. **B 假按钮**：自己写了 `mousePressEvent` 的可点击类，既没焦点策略也没 accessibleName
   （键盘和读屏都到不了）。
4. **C 空的 `_press_*`**：按下方法去掉文档字符串后是空的 —— 点了什么都不会发生。
5. **D 素材有盘无客**：`panel/static/` 下有文件、代码和模板里没人提它。

跑法：`python tests/test_qt_complete.py`，或者跟着 `run_all.py --quick` 走。
"""

import io
import os
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# ⚠ 验收库跟 `tools/qt_complete.py` 的 `ACCEPT` 同源（`%TEMP%/evo-audit`），**不跟
# `EVO_DATA_DIR` 走**：`run_all.py --quick` 别的组会先设好那个环境变量，`setdefault`
# 就不覆盖了（同 `test_qt_align.py:23`）
ACCEPT_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "evo-audit"
os.environ.setdefault("EVO_DATA_DIR", str(ACCEPT_DIR))

import qt_complete  # noqa: E402

ACCEPT_DB = ACCEPT_DIR / "evo.db"
FAILS = []
SKIP = 3  # run_all 的退出码：0 通过、1 没通过、3 跳过


def ok(name, passed, note=""):
    print(f"  {'✅' if passed else '❌'} {name}{('  ' + note) if note else ''}")
    if not passed:
        FAILS.append(name)


def test_static():
    """不建窗口也成立的两条：声明类扫得出来、素材都有客。"""
    print("=== 不用建窗口 ===")
    cache = qt_complete.declared_classes()
    qt_complete.CACHE = cache
    ok("声明的 widget 类扫得出来", len(cache) > 200, f"{len(cache)} 个")
    # 那 22 个 Qt 基类名不该被当成「我们自己写的类」
    bases = {name for name, info in cache.items() if any(
        b in qt_complete.WIDGET_BASES for b in info["bases"])}
    ok("基类认得出来", len(bases) >= 20, f"{len(bases)} 个直接继承 Qt 基类")

    orphans = qt_complete.orphan_assets()
    # ⚠ 这条是第 82 轮那个坑：`legends/ash.svg`、`avatars/YtMour.png` 的文件名是运行时
    # 拼出来的（`legend_pixmap` 中文名 → 文件、`github_avatar` 的 `f"avatars/{login}.png"`），
    # 字面量全文搜不到。目录名当字符串常量出现就算有客。改窄了这 24 个就全冒出来
    ok("素材都有客", not orphans,
       f"{len(orphans)} 个孤儿" + ("" if not orphans else "：" + "、".join(orphans[:6])))


def test_path():
    """`code/` 和 `tools/` 的同名模块谁赢（2026-12-22 第 96 轮）。

    `code/` 和 `tools/` 底下只有**一个**同名模块：`qt_shots`

    | 文件 | 是什么 |
    |---|---|
    | `code/qt_shots.py` | 设置页数据栏下面那块截图统计，`attach_block()` 在这 |
    | `tools/qt_shots.py` | 九页各截一张真窗口图的工具（第 84 轮） |

    `tools/` 压在 `code/` 上面的时候（`python tools/qt_complete.py` 当脚本跑就是这样，
    `sys.path[0]` 是脚本自己那个文件夹；`evo_fixture` 那句 `sys.path.insert(0, tools/)`
    也会翻一次），`qt_settings.attach_shots()` 里 `import qt_shots` 拿到工具那一份
    → `AttributeError: module 'qt_shots' has no attribute 'attach_block'` →
    被 `qt_app.py:748` 的 `except Exception` 吃掉 → `ShotsBlock` + `SeasonImport`
    两个类在 `test_sweep` 那本账上报成孤儿。**所以这一组要跑在 `test_sweep` 前面**，
    报出来的时候才知道是压住了还是真没挂。
    """
    print("=== code/ 和 tools/ 同名模块 ===")
    both = sorted({x.stem for x in (ROOT / "code").glob("*.py")} &
                  {x.stem for x in (ROOT / "tools").glob("*.py")})
    ok("同名模块只有 qt_shots 一个", both == ["qt_shots"], f"{both}")
    # 模拟那个翻法：tools/ 插到第 0 位、code/ 在第 1 位（**正是 `python tools/xxx.py`
    # 当脚本跑 + `evo_fixture` 那句 insert 之后的样子**），然后 `code_path` 走一遍。
    # 这一份得 `sys.modules` 里摘掉重导 —— 模块级那几句只跑一次
    keep = list(sys.path)
    tools0 = str(ROOT / "tools")
    while tools0 in sys.path:
        sys.path.remove(tools0)
    sys.path.insert(0, tools0)
    if str(ROOT / "code") not in sys.path:
        sys.path.insert(1, str(ROOT / "code"))
    sys.modules.pop("code_path", None)
    import code_path  # noqa: F401  PLC0415
    ok("tools/ 压在上面以后 code_path 把 code/ 翻回第 0 位",
       Path(sys.path[0]).name == "code", f"tools/ 在第 {sys.path.index(tools0)} 位")
    import qt_shots  # noqa: PLC0415
    ok("import qt_shots 拿到的是 code/ 那一份",
       Path(qt_shots.__file__).parent.name == "code" and hasattr(qt_shots, "attach_block"),
       getattr(qt_shots, "__file__", ""))
    sys.path[:] = keep


def test_sweep(report):
    """建窗口、走十一页。"""
    print()
    print("=== 走过十一页 ===")
    ok("声明的类都数进来了", report["classes"] > 200, f"{report['classes']} 个")
    # 一遍 findChildren 只有 35 种；走一遍才是 121
    ok("遍历不是只看了当前那一页", report["live"] > 100,
       f"活着 {report['live']} 种、累计 {report['tallied']} 个 widget")
    ok("内联组件的账算出来了", "inline" in report and "dialogs" in report,
       f"没挂 {len(report['inline'])} 个内联、{len(report['dialogs'])} 个对话框")
    # ⚠ 第 85 轮这一条翻过来了：原来钉的是「探测器报得出来」（89 个内联、2 个对话框，
    # 断言写 `> 10`）。十一页全走通、`recordings/` 补齐以后**两个都是 0** ——
    # 内联组件全挂上了、六个有主的对话框都被那个入口点开过。
    # 前提是真走全：`recordings/` 少一个整局录像，`edit_view` 全回 None、剪辑面板不建，
    # `qt_rec_edit` 那 6 个类当场掉回「没挂的」那一本账（第 85 轮就是这么发现的）
    ok("内联和对话框都挂上了", not report["inline"] and not report["dialogs"],
       f"没挂 {len(report['inline'])} 个内联、{len(report['dialogs'])} 个对话框")


def test_pressables():
    """「B 假按钮」那一本账的三样：`StrongFocus` + `accessibleName` + `keyPressEvent`。

    ⚠ `qt_complete` 的账按**类名**记，两个模块都有 `ReviewBanner`（总览页那个和
    `qt_stats_small` 那个框里的一条），互相会盖 —— 它报 `qt_overview.py:ReviewBanner`
    的时候活的其实是 `qt_stats_small` 那一个（第 108 轮）。所以这里三个类逐个量，
    不靠那本账。
    ⚠ `QEvent(QEvent.Type.KeyPress)` 造出来的 `key()` 是 0，`QWidget.keyPressEvent`
    还要求参数真是 `QKeyEvent` —— 用真的 `QKeyEvent(QEvent.Type.KeyPress, 键, 修饰键)`"""
    from PySide6.QtCore import QEvent, Qt  # noqa: PLC0415
    from PySide6.QtGui import QKeyEvent  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    import qt_overview  # noqa: PLC0415
    import qt_packs  # noqa: PLC0415
    import qt_stats_small  # noqa: PLC0415

    print()
    print("=== 整条可点的那三条横幅 ===")
    app = QApplication.instance() or QApplication([])
    for name, make in (("总览页 ReviewBanner", lambda: _fed(qt_overview.ReviewBanner(), "set_count", 3)),
                       ("开箱页 WarnBanner", lambda: _fed(qt_packs.WarnBanner(), "set_text", "有 2 次开箱待核对")),
                       ("数据页 ReviewBanner", lambda: qt_stats_small.ReviewBanner(count=3))):
        w = make()
        ok(f"{name}：有焦点", w.focusPolicy() != Qt.FocusPolicy.NoFocus)
        ok(f"{name}：读屏念得出", bool(w.accessibleName()), repr(w.accessibleName()))
        hit = []
        w.clicked.connect(lambda *_a: hit.append(1))
        w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        app.processEvents()
        ok(f"{name}：回车按得动", bool(hit))
        w.deleteLater()


def _fed(w, method, value):
    """喂一次数据（三条横幅的名字都是填完文字才写得进去的）"""
    getattr(w, method)(value)
    return w


def main():
    print(f"验收库：{ACCEPT_DB}")
    test_static()
    test_path()
    print()
    if not ACCEPT_DB.is_file():
        print(f"⏭ 没有 {ACCEPT_DB}，只跑了静态那几条（先跑一遍 tools/qt_audit.py 就有了）")
        return SKIP
    qt_complete.os.environ["EVO_DATA_DIR"] = str(ACCEPT_DIR)
    report = qt_complete.audit(db=ACCEPT_DB)
    test_sweep(report)
    test_pressables()
    print()
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} 项不对：" + "、".join(FAILS))
        return False
    print("✅ 全过")
    # ⚠ 得返回 True 不是 0：`run_all.run_one` 是 `0 if ok else 1`
    return not FAILS


if __name__ == "__main__":
    # ⚠ `0 if … else 1`：`main()` 返回 True，直接 `sys.exit(True)` 就是退出码 1
    sys.exit(0 if main() else 1)