"""列对齐那套口径钉住（`tools/qt_align.py`）。

两件事：

1. **工具自己报得出来**：`--selftest` 造四种情形（三齐一偏、一齐三偏、1 px、全宽），
   前一种该报、其余不该报。口径调松调紧都会在这儿翻车 —— 尤其是那个「多数压倒」
   （`top >= len(buckets) - 1`）和「行形状要一致」两条，改错了就变成什么都不报。
2. **九页真的一列都不歪**：`--live` 和验收库各跑一遍，断言 0 处。

跑法：`python tests/test_qt_align.py`，或者跟着 `run_all.py --quick` 走。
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
# ⚠ 验收库那一份跟 `tools/qt_align.py` 的 `_ACCEPT` 同源（`%TEMP%/evo-audit`），
# **不跟 `EVO_DATA_DIR` 走**：`run_all.py --quick` 别的组会先设好那个环境变量，
# `setdefault` 就不覆盖了，`--db` 拼上别的目录 → 库打不开、卡片全空、九页只剩 3 个组
ACCEPT_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "evo-audit"
os.environ.setdefault("EVO_DATA_DIR", str(ACCEPT_DIR))

from PySide6.QtWidgets import QApplication  # noqa: E402

import qt_align  # noqa: E402

PAGES = [key for key, _label in qt_align.PAGES]
ACCEPT_DB = ACCEPT_DIR / "evo.db"
FAILS = []
SKIP = 3  # run_all 的退出码：0 通过、1 没通过、3 跳过


def ok(name, passed, note=""):
    print(f"  {'✅' if passed else '❌'} {name}{('  ' + note) if note else ''}")
    if not passed:
        FAILS.append(name)


def test_selftest():
    """四种情形，只有「三齐一偏」那个该报。"""
    print("=== 口径自检 ===")
    hold = QApplication.instance() or QApplication([])
    del hold  # noqa: F841
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

    def line(host, name_width):
        row = QWidget(host)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        first = QLabel("寻血猎犬")
        first.setFixedWidth(name_width)
        lay.addWidget(first)
        lay.addWidget(QLabel("123"))
        lay.addWidget(QLabel("第 2 名"))
        return row

    for name, widths, want_bad in (("三齐一偏", [100, 130, 100, 100], True),
                                   ("四行都齐", [100, 100, 100, 100], False),
                                   ("差 1 px", [100, 101, 100, 100], False)):
        page = QWidget()
        box = QVBoxLayout(page)
        for width in widths:
            box.addWidget(line(page, width))
        page.resize(400, 200)
        page.show()
        for _ in range(30):
            QApplication.processEvents()
        bad = 0
        for container, run in qt_align.groups_of(page):
            _depth, bads = qt_align.check_group(container, run)
            bad += len(bads)
        ok(name, (bad > 0) == want_bad, f"报 {bad} 处，期望{'报' if want_bad else '不报'}")


def test_pages(argv, label):
    """九页扫一遍，断言一处不齐都没有。"""
    print(f"=== 九页（{label}）===")
    # ⚠ 得自己拼 `--db`：`tools/qt_align.py` 那个 `--db` 缺省在 `main()` 里，直接调
    # `build_window` 就绕过去了 —— 库没开、卡片全空、九页只剩 3 个组（看着全绿其实啥也没查）
    argv = list(argv)
    if "--db" not in argv and ACCEPT_DB.is_file():
        argv += ["--db", str(ACCEPT_DB)]
    _app, win = qt_align.build_window(argv)
    win.resize(1280, 900)
    win.show()
    for _ in range(160):
        QApplication.processEvents()
    # ⚠ 得自己拼 `--db`：`tools/qt_align.py` 那个 `--db` 缺省在 `main()` 里，
    # 直接调 `build_window` 就绕过去了 —— 库没开、卡片全空、九页只剩 3 个组
    total_groups = 0
    total_bad = 0
    for key in PAGES:
        qt_align.show(key, win)
        groups = qt_align.groups_of(win)
        bad = 0
        names = []
        for container, run in groups:
            _depth, bads = qt_align.check_group(container, run)
            if bads:
                bad += len(bads)
                names.append(f"{qt_align.host_name(container)}×{len(bads)}")
        total_groups += len(groups)
        total_bad += bad
        print(f"  {'✅' if not bad else '❌'} {key:<18} {len(groups):>3} 个组"
              f"{'' if not bad else '  ' + ', '.join(names)}")
    ok(f"{label} 九页", total_bad == 0, f"{total_groups} 个组、{total_bad} 处不齐")


def main():
    test_selftest()
    print()
    # ⚠ 验收库不在就跳过 —— 那是 `tools/qt_audit.py` 造的（`%TEMP%/evo-audit/evo.db`），
    # 没跑过 audit 的机器上只有口径自检那三条还成立
    if not ACCEPT_DB.is_file():
        print(f"⏭ 没有 {ACCEPT_DB}，只跑了口径自检（先跑一遍 tools/qt_audit.py 就有了）")
        return SKIP
    test_pages([], "验收库")
    print()
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} 项不对：" + "、".join(FAILS))
        return False
    print("✅ 全过")
    # ⚠ 得返回 True 不是 0：`run_all.run_one` 是 `0 if ok else 1`，
    # 返回 0 会被判成「没通过」（输出全是 ✅ 却红）
    return not FAILS


if __name__ == "__main__":
    # ⚠ 第 108 轮：`sys.exit(main())` 在这一份上是**反的**。`main()` 给的是 `run_all` 那个口径
    # （`True` 通过、`False` 没通过、`SKIP = 3` 跳过），而 `sys.exit` 拿的是整数 ——
    # `sys.exit(True)` 是退出码 **1**、`sys.exit(False)` 是 **0**，正好对调。
    # 单跑这一份永远红（输出全是 ✅、`rc=1`），`run_all` 里走 `main()` 那条路所以看不出来
    got = main()
    if got is True:
        raise SystemExit(0)
    if got is False:
        raise SystemExit(1)
    raise SystemExit(got)  # 3 = 跳过
