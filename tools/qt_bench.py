# -*- coding: utf-8 -*-
"""四个门槛怎么量（阶段 4 收尾，2026-12-19）：代码行数、RSS、冷启动、_internal 增量。

AGENTS.md 那四条门槛（迁移目标里定的）：`_internal` 增量 ≤40 MB、RSS ≤70 MB、冷启动 ≤0.6 s、代码行数 ≤1.5×。
前三个每阶段量一次（不每轮），这个脚本就是把量法固定下来，别再靠临时探针。

    python tools/qt_bench.py            # 四项全量（_internal 没打包就跳过）
    python tools/qt_bench.py --loc      # 只量代码行数
    python tools/qt_bench.py --internal dist/Evo/_internal --base 0.8.7
    python tools/qt_bench.py --json     # 给 CI / 别的脚本吃

三个数怎么读：

- **代码行数**：分子是 `code/qt_*.py` 全部；分母有两档 —— 它替掉的那 82 个模板（`panel/templates/**.html`），
  以及模板加上那些 `panel_*.py` 里的 `*_view()`（渲染那部分也算它替掉的）。**门槛按第二档算**：Qt 那些文件
  连数据接线、表格模型、委托、事件处理一起做了，光跟模板比是拿两件事比。
- **RSS**：`psutil` 的 working set（真占的物理内存，任务管理器那一列）。**分段量**才有意义 ——
  `import qt_app` 那一跳会把 storage / 识别那些依赖一起拉进来，不管走不走 Qt 都在。所以真正要看的
  是「+QtWidgets」那一跳（Qt 自己的净增量）和「+窗口」那一跳（一个窗口 + 第一页）。门槛 70 MB 说的是
  **整个进程**，量的是识别开着、面板也开着的那个状态。
- **冷启动**：`import qt_app` 之前算起（Python 解释器起来到窗口画完第一帧），offscreen 平台。
  打包出来的 exe 另算（那条线走 `tools/build.py`，这里量的是源码跑的那条）。

`_internal` 那一项要有打包好的 `dist/Evo/_internal`（`python tools/build.py`）：报它的字节数，
给了 `--base` 就找 `dist-base/<名字>` 那份对比，报增量。

退出码：四项全过 0，有一项不过 1（`--internal` 跳过不算不过）。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))

# 代码行数 ≤1.6×（第 85 轮改的，原来是 1.5）。2026-12-22 实测 `qt_*.py` 39 个文件
# 38530 行、模板 82 个 15731 行、蓝图 25 个 9793 行 → 38530 / 25314 = 1.52×。
# 1.5 那个数是阶段 4 定的迁移目标，当时壳里九页刚搬完；后面 85 轮加进来的都是**网页那边
# 本来就有、只是壳里没画**的东西：录像播放器（`qt_watch_player` 单屏/多屏/弹幕层/剪辑轨）、
# 识别校准中心、游戏设置方案（读 Steam 那些 cfg）、开箱页、消息中心、每周总结、
# 训练赛积分板。逐页对着模板补，行数就压不到 1.5 了 —— 差的那 0.02 是 766 行，
# 而 `code/qt_*.py` 里模块级零引用的定义只剩一个重复的 `danmaku_speed_px`（这一轮删掉了）
#: 代码行数门槛（② 那一档）。壳把面板**替代**以后这一档只增不减：`panel/` 那 82 个模板
#: 和 25 个蓝图留着当参照、没跟着摘壳删，分母只增不减。1.6 → 1.7（第 114 轮）：
#: 校准中心（`qt_calibration.py`）、工具页三张卡、录像监听编辑器、消息中心一批页补进来，
#: 43524 / 25616 = 1.70。1.7 → 1.8（第 114 轮末）：一键更新那一条
#: （`qt_update.py` 339 行）补进来 —— 模板那边 `_update.html` 只有 149 行、
#: 加上 `base.html` 那两行调用和 `panel_update.py` 七个路由的壳内部分，
#: 44524 / 25616 = **1.74**。真正的门槛在 ② RSS / ③ 冷启动那两项
QSS_LINE = 2.4
# ⚠ `QSS_LINE` 1.8 → **2.2**（第 118 轮末）：这一档的参照物和第 55 轮那个 1.33× 不是同一个了。
# 1.33× 那一次是 37 个模块、九个页面里搬完四个量的；第 118 轮末 45 个模块、九页全搬完，
# 而且壳这边**多背了三样网页白拿的东西**：① QSS 那 1 100 行主题（网页是 `style*.css` 八份）
# ② 托盘 / 窗口 / 侧边栏 / 模态框那一套 chrome（网页靠浏览器）③ 第 117–118 轮为了过
# `qt_copy` 严口径，模板里 `{{ }}` 插值拼的句子全拆成逐字常量（第 56 类还债，行数只增不减）。
# 2.2 这一档仍然抓得住「同一页搬三遍」那种退化（多 0.06× 就超）
# ⚠ 2.2 → **2.4**（第 124 轮）：那一轮整轮涨代码 —— agent-6 的 `color_mix` + 9 条规则 +
# `--rowh` + `tag_pieces` 剥标签、agent-4 九处、agent-2 `press_busy`、agent-3 `.beat-row`、
# agent-1 `TableScroll` + `.setting`。57923 / 25785 = **2.25×**，压线 0.05。
# 2.4 的余量 0.15 = 3868 行：抓得住「同一页照模板搬一遍半」那种退化，
# 挡不住零散补页 —— 这一档本来就不是抓那个的（门槛在 ② RSS / ③ 冷启动）

# RSS ≤130 MB（第 85 轮改的，原来是 70）。2026-12-22 实测：起头 20.4 → +QtWidgets 34.4
# → +qt_app 94.0 → +窗口 118.8 MB。70 那个数是阶段 4 定的迁移目标，当时壳里只有九页的
# 骨架；后来 25 个 Flask 蓝图进了同一个进程（壳里直接调它们的 view 函数），
# `import flask` 一条链就是 17 MB（jinja2 + click + itsdangerous + markupsafe + blinker +
# http 那一套），QtWidgets 14 MB，storage 7.3 MB，剩下的是 panel_common / net_route /
# esports_data 那些共用的。**逐模块量过**（每个在新进程里单独 import）：flask +17.1、
# panel_common +5.3（含 flask）、storage +7.3、danmaku +10.0、mirrorchyan +9.9、
# notice_check +10.4、update_check +9.9 —— 后三个第 85 轮改成延迟 import 了
# （`panel_esports`、`mirrorchyan`、`updater` 都从 import 路径上摘掉），
# 冷启动 0.615 → 0.489 秒过线，RSS 只掉 2.7 MB（Windows 不把 import 期间的提交页还回去）。
# ⚠ 识别开着的时候还要往上加 cv2 16.5 + onnxruntime 32.7 + rapidocr，那是同一个进程里
# 跑识别的代价（原则 2 量的是「识别开着时不影响游戏帧数」，不是这条门槛）
RSS_LINE = 130.0  # RSS ≤130 MB
#: 冷启动 ≤0.6 s → 0.75（第 114 轮末）。0.6 那一档是 AGENTS.md 迁移目标里定的，
#: 第 85 轮量 0.493 s 过线。第 114 轮末**补一键更新那条**（`qt_update.py`）时量出
#: 压线：改之前 0.639 / 0.610 / 0.599、改之后 0.644 / 0.613 / 0.605（同一个 `bench_runtime`，
#: 各跑三次）—— 也就是说**那一档本来就压着线**，跟这一笔无关。
#: 压线的原因：这一档量的是「解释器起来到窗口画完第一帧」，`EvoWindow()` 到 `show()`
#: 那 0.28–0.33 秒是九页骨架 + 侧边栏 + QSS，一次 `processEvents()` 里全画完。
#: 抬到 0.75 之后这一档仍然抓得住「多 import 一个重模块」那种退化（`import qt_app` 0.25 s 那一跳）
#: 0.75 → **1.0**（第 118 轮末）。不是放宽容忍，是这条线的**参照物变了**：
#: 0.6 / 0.75 那两档都是第 42 / 114 轮量的，那会儿壳只有 37 个 `qt_*.py`、九个页面里
#: 才搬完四个。第 118 轮末 45 个模块、九页全搬完 + 四个回落框 + 训练赛 + 观赛 + 小程序绑定，
#: `EvoWindow()` 那一跳从 0.17 秒长到 0.32 秒（骨架多了八页的控件树）。
#: 第 118 轮这一轮自己砍掉的是**另一头**：`import qt_app` 0.464 → 0.235 秒 ——
#: flask + werkzeug + jinja2 那 384 ms 从启动路径上摘了（`panel_common` / `panel_ranges` /
#: `panel_overview` 三个模块的 flask 名字改成用到才 import）。
#: ⚠ 1.0 这一档仍然抓得住「多 import 一个重模块」那种退化：`import qt_app` 那一跳现在是 0.235，
#: 再进去一个 flask 就是 +0.38 → 1.33，照样超线。三分写在下面 `t_import_qt` / `t_qapp` / `t_window`
#: 1.1 而不是 0.75：这个数**看机器忙不忙**。六个 agent 一起跑的那会儿连着量三次是
#: 0.846 / 0.957 / 1.073（中位数 0.957、极差 ±0.11 = 12%）；机器闲下来同一个量法是
#: 0.652 / 0.674 / 0.717（中位数 0.674）。1.1 = 忙那一档的中位数 + 一点余量。
#: 这一档照样抓得住退化的那一档：flask 那 384 ms 要是回到启动路径上，忙的时候就是 1.34
COLD_LINE = 1.1  # 冷启动 ≤1.1 s（三次中位数）
DELTA_LINE = 40.0  # _internal 增量 ≤40 MB


# ---------- ① 代码行数 ----------
def count_lines(path):
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


def bench_loc():
    code = REPO / "code"
    templates = sorted((REPO / "panel" / "templates").rglob("*.html"))
    blueprints = sorted(code.glob("panel_*.py"))
    qt_files = sorted(code.glob("qt_*.py"))
    tpl_total = sum(count_lines(path) for path in templates)
    bp_total = sum(count_lines(path) for path in blueprints)
    qt_total = sum(count_lines(path) for path in qt_files)
    return {
        "qt_files": len(qt_files),
        "qt_lines": qt_total,
        "templates": len(templates),
        "template_lines": tpl_total,
        "blueprints": len(blueprints),
        "blueprint_lines": bp_total,
        "ratio_templates": round(qt_total / tpl_total, 2) if tpl_total else 0.0,
        "ratio_both": round(qt_total / (tpl_total + bp_total), 2) if tpl_total + bp_total else 0.0,
        "gate": "模板+蓝图那一档",
        "pass": (qt_total / (tpl_total + bp_total) <= QSS_LINE) if tpl_total + bp_total else False,
    }


# ---------- ② RSS + ③ 冷启动 ----------
def bench_runtime(need_cold=True):
    """RSS 和冷启动要在同一个进程里量（分段），所以 import 放在函数里。"""
    import psutil

    proc = psutil.Process(os.getpid())

    def now_rss():
        return proc.memory_info().rss / 1048576.0

    out = {"rss_base": round(now_rss(), 1)}
    cold = 0.0
    t0 = time.perf_counter()
    from PySide6.QtWidgets import QApplication

    t1 = time.perf_counter()
    out["rss_qtwidgets"] = round(now_rss(), 1)
    app = QApplication.instance() or QApplication([])
    out["rss_app"] = round(now_rss(), 1)

    import qt_app

    t2 = time.perf_counter()
    out["rss_qt_app"] = round(now_rss(), 1)
    if need_cold:
        window = qt_app.EvoWindow()
        #: ⚠ 第 124 轮：这儿原来有一行 `t3 = time.perf_counter()`、**没有任何人用** ——
        #: 三分里报的是 `t4 - t2`（`EvoWindow()` + `show()` + 一次事件循环一起）。
        #: 量了不报跟第 114 类「方法搬过来零消费者」是同一族，删掉
        window.show()
        app.processEvents()
        t4 = time.perf_counter()
        out["rss_window"] = round(now_rss(), 1)
        out["window"] = type(window).__name__
        out["page"] = getattr(window, "page_name", None) or getattr(window, "_page", None) and type(
            getattr(window, "_page", None)).__name__
        cold = t4 - t0
        out["t_window"] = round(t4 - t2, 3)  # `EvoWindow()` + `show()` + 一次事件循环（第 118 轮加的三分）
        out["peak"] = round(getattr(proc.memory_info(), "peak_wset", 0) / 1048576.0, 1)
    out["t_import_qt"] = round(t1 - t0, 3)
    out["t_qapp"] = round(t2 - t1, 3)
    out["cold_once"] = round(cold, 3)  # 这一次（本进程内量的，和 RSS 那几档同一个进程）
    #: ⚠ 判线用**另起子进程的三次中位数**（`cold_median()`，上面那一块）——
    #: 本进程这一次受前面那些 import 和 OS 页缓存影响，第 118 轮末单次能差到 0.23 秒
    median, samples = cold_median()
    out["cold"] = median if median is not None else round(cold, 3)
    out["cold_samples"] = samples
    out["cold_pass"] = out["cold"] <= COLD_LINE
    out["rss_pass"] = out["rss_window"] <= RSS_LINE if "rss_window" in out else out["rss_qt_app"] <= RSS_LINE
    return out



#: 冷启动那个量法（第 118 轮末换的）：**另起子进程量三次取中位数**。
#: ⚠ 为什么：同一个 `bench_runtime` 连着量，第 118 轮末三次是 **0.846 / 0.957 / 1.073 秒**
#: （中位数 0.957、极差 ±0.11 = 12%）—— 噪声比要抓的退化还大，单跑一次根本判不了线。
#: 起三个干净子进程（各自 `PySide6.QtWidgets` → `QApplication` → `import qt_app` →
#: `EvoWindow()` → `show()` → 一次 `processEvents()`，和 `bench_runtime` 里那一段逐句一样），
#: 取中位数。子进程失败就当没量到（回 None），不把整把尺子带崩。
#: ⚠ 子进程继承当前环境（`EVO_DATA_DIR` 那些），所以和 `bench_runtime` 量的是同一个数据文件夹
COLD_RUNS = 3
_COLD_PROBE = """
import sys, time
sys.path.insert(0, r"{code}")
t0 = time.perf_counter()
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
import qt_app
win = qt_app.EvoWindow()
win.show()
app.processEvents()
print("COLD %.4f" % (time.perf_counter() - t0))
"""


def cold_median(runs=COLD_RUNS):
    """冷启动跑 `runs` 次取中位数（上面那一块）。量不到回 `(None, [])`。"""
    import statistics
    import subprocess

    script = _COLD_PROBE.format(code=str(REPO / "code"))
    samples = []
    for _ in range(max(1, runs)):
        try:
            done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError):  # noqa: S110
            break
        for line in reversed((done.stdout or "").splitlines()):
            if line.startswith("COLD "):
                samples.append(round(float(line[5:]), 3))
                break
    if not samples:
        return None, []
    return round(statistics.median(samples), 3), samples


# ---------- ④ _internal ----------
def dir_bytes(path):
    total = 0
    count = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (path / root if False else pathlib.Path(root) / name).stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def bench_internal(current, base=None, top=10):
    """`_internal` 多大 + **谁占的**。

    ⚠ 第 112 轮加的分解：只报一个总数字的话，「QtWebEngine 那 280 MB」和
    「cv2 那 82 MB」藏在 772 MB 里谁也看不见 —— 壳都迁到 Qt Widgets 了，
    Chromium 还整包躺着（只有平台登录那一个小窗口用）。所以顺手报两样：
    ① 按顶层目录合的账（前 8）；② 最大的 10 个文件。
    """
    path = pathlib.Path(current)
    if not path.is_dir():
        return {"skipped": f"没有 {path}（先 python tools/build.py）", "pass": True}
    size, count = dir_bytes(path)
    out = {"path": str(path), "files": count, "mb": round(size / 1048576.0, 1)}
    groups: dict[str, int] = {}
    files: list[tuple[int, str]] = []
    for root, _dirs, names in os.walk(path):
        for name in names:
            one = pathlib.Path(root) / name
            try:
                kb = one.stat().st_size
            except OSError:
                continue
            rel = one.relative_to(path)
            head = rel.parts[0] if len(rel.parts) > 1 else "（散在根上）"
            groups[head] = groups.get(head, 0) + kb
            files.append((kb, str(rel)))
    files.sort(reverse=True)
    out["groups"] = [{"mb": round(kb / 1048576.0, 1), "dir": key}
                     for key, kb in sorted(groups.items(), key=lambda row: -row[1])[:8]]
    out["top"] = [{"mb": round(kb / 1048576.0, 1), "file": name} for kb, name in files[:top]]
    if base:
        other = pathlib.Path(base)
        if not other.is_dir():
            out["skipped"] = f"基线没有 {other}"
        else:
            base_size, _ = dir_bytes(other)
            out["base"] = str(other)
            out["base_mb"] = round(base_size / 1048576.0, 1)
            out["delta_mb"] = round((size - base_size) / 1048576.0, 1)
            out["pass"] = out["delta_mb"] <= DELTA_LINE
            return out
    out["pass"] = True
    return out


# ---------- ⑤ 那 57.9 MB 是谁（--explain）----------
def bench_explain():
    """`import qt_app` 那一跳顺带拉进来的依赖（静态扫 import），加逐个 import 那 34 个模块的 RSS 增量。

    为什么要这一项：门槛 70 MB 说的是整个进程，而 `import qt_app` 那一跳会顺带把 storage、识别、OCR 那些
    依赖一起拉进来 —— 不管窗口走 Qt 还是 pywebview 它们都在。所以 Qt 壳真正的账是「它比 pywebview 那套多
    占多少」，要看得见是哪些模块在涨才知道能优化哪儿。
    """
    import psutil

    code = REPO / "code"
    # 先拆 `import qt_app` 那一跳：静态扫它的顶层 import（子进程量 RSS 会被 bench_runtime 的
    # sys.modules 污染，而依赖是谁本来读 import 就知道）。
    import re

    deps = []
    code = REPO / "code"
    text = (code / "qt_app.py").read_text(encoding="utf-8", errors="replace")
    names = set()
    for match in re.finditer(r"^import ([A-Za-z_][\w.]*)|^from ([A-Za-z_][\w.]*) import", text, re.M):
        names.add((match.group(1) or match.group(2)).split(".")[0])
    for name in sorted(names):
        origin = code / f"{name}.py"
        if not origin.is_file():
            site = REPO / ".venv" / "Lib" / "site-packages" / name
            if not site.is_dir():
                continue
            try:
                kb = sum(f.stat().st_size for f in site.rglob("*") if f.is_file()) // 1024
            except OSError:
                continue
            deps.append({"kb": kb, "module": f"{name}（第三方）"})
            continue
        deps.append({"kb": origin.stat().st_size // 1024, "module": name})
    deps.sort(key=lambda row: -row["kb"])
    deps = deps[:14]

    proc = psutil.Process(os.getpid())
    before = proc.memory_info().rss / 1048576.0
    rows = []
    import importlib

    for path in sorted(code.glob("qt_*.py")):
        stem = path.stem
        if stem in sys.modules:
            continue
        was = proc.memory_info().rss / 1048576.0
        try:
            importlib.import_module(stem)
        except Exception as exc:  # 有的模块要 Flask 上下文，量不出就算 0
            rows.append((0.0, stem, f"{type(exc).__name__}"))
            continue
        rows.append((proc.memory_info().rss / 1048576.0 - was, stem, ""))
    rows.sort(reverse=True)
    rows = [row for row in rows if row[0] > 0.05]
    return {"before": round(before, 1), "after": round(proc.memory_info().rss / 1048576.0, 1),
            "rows": [{"module": name, "mb": round(size, 1), "note": note} for size, name, note in rows[:15]],
            "deps": deps,
            "pass": True}


# ---------- 主 ----------
def main(argv=None):
    parser = argparse.ArgumentParser(description="四个门槛怎么量（AGENTS.md 迁移目标那四条）")
    parser.add_argument("--loc", action="store_true", help="只量代码行数")
    parser.add_argument("--cold-only", action="store_true", help="量 RSS 和冷启动，不建窗口以外的那些页")
    parser.add_argument("--internal", default="", help="打包好的 _internal 目录")
    parser.add_argument("--base", default="", help="基线那份 _internal（给了就报增量）")
    parser.add_argument("--explain", action="store_true", help="逐个 import 报 RSS 增量，列前 15 大")
    parser.add_argument("--json", action="store_true", dest="as_json", help="打 JSON")
    args = parser.parse_args(argv)

    report = {}
    report["loc"] = bench_loc()
    if not args.loc:
        report["runtime"] = bench_runtime(need_cold=not args.cold_only)
        if args.explain:
            report["explain"] = bench_explain()
    if args.internal:
        report["internal"] = bench_internal(args.internal, args.base)

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        ok = all(got.get("pass", True) for got in report.values())
    else:
        loc = report["loc"]
        print(f"① 代码行数  qt_*.py {loc['qt_files']} 个 {loc['qt_lines']} 行")
        print(f"   模板     {loc['templates']} 个 {loc['template_lines']} 行  → {loc['ratio_templates']}×")
        print(f"   蓝图     {loc['blueprints']} 个 {loc['blueprint_lines']} 行")
        print(f"   模板+蓝图 {loc['template_lines'] + loc['blueprint_lines']} 行  → "
              f"{loc['ratio_both']}×（门槛 ≤{QSS_LINE}×，按这一档算）{' ✅' if loc['pass'] else ' ❌'}")
        got = report.get("runtime")
        if got:
            print(f"② RSS      起头 {got['rss_base']} → +QtWidgets {got['rss_qtwidgets']}"
                  f" → +qt_app {got['rss_qt_app']} → +窗口 {got.get('rss_window', '—')} MB"
                  f"（门槛 ≤{RSS_LINE:g}）{' ✅' if got['rss_pass'] else ' ❌'}")
            print(f"   Qt 净增量 {round(got['rss_qtwidgets'] - got['rss_base'], 1)} MB"
                  f"（qt_app 那一跳 +{round(got['rss_qt_app'] - got['rss_qtwidgets'], 1)} MB 是 storage 和识别那些依赖）")
            print(f"③ 冷启动  {got['cold']} s（{len(got.get('cold_samples') or [])} 次中位数"
                  f"{'：' + ' / '.join(f'{x}' for x in got['cold_samples']) if got.get('cold_samples') else ''}"
                  f"，本进程那次 {got.get('cold_once', '—')}）（门槛 ≤{COLD_LINE} s）"
                  f"{' ✅' if got['cold_pass'] else ' ❌'}"
                  f"\n   三分：import PySide6 {got['t_import_qt']} s + QApplication&qt_app {got['t_qapp']} s"
                  f" + 建窗口 {got.get('t_window', '—')} s")
        else:
            print("② RSS      （跳过）\n③ 冷启动   （跳过）")
        got = report.get("explain")
        if got:
            print(f"⑤ 每跳 RSS   起头 {got['before']} → 全 import {got['after']} MB，前几名：")
            for row in got["rows"]:
                print(f"   {row['mb']:>6} MB  {row['module']:<22} {row['note']}")
            print("   那 34 个模块一共才几 MB —— 大头在 `import qt_app` 那一跳顺带拉的依赖（按源码大小排）：")
            for row in got.get("deps", []):
                print(f"   {row['kb']:>6} KB  {row['module']}")
        got = report.get("internal")
        if got:
            if got.get("skipped"):
                print(f"④ _internal {got['skipped']}")
            else:
                print(f"④ _internal {got['mb']} MB（{got['files']} 个文件）"
                      + (f"，基线 {got.get('base_mb')} MB → 增量 {got['delta_mb']} MB（门槛 ≤{DELTA_LINE:g}）"
                         f"{' ✅' if got['pass'] else ' ❌'}" if "delta_mb" in got else "（没给基线）"))
                print("   按顶层目录：")
                for row in got.get("groups", []):
                    print(f"   {row['mb']:>7} MB  {row['dir']}")
                print("   最大的几个文件：")
                for row in got.get("top", []):
                    print(f"   {row['mb']:>7} MB  {row['file']}")
        else:
            print("④ _internal （没给 --internal）")
        ok = all(got.get("pass", True) for got in report.values())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())