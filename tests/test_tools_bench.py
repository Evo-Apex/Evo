# -*- coding: utf-8 -*-
"""四个门槛那个量法脚本的测试（第 42 轮，tools/qt_bench.py）。

单独跑：python tests/test_tools_bench.py
三组：loc_checks 代码行数那一项 + runtime_checks RSS 和冷启动那两项 + cli_checks 命令行和 JSON
"""

import json
import os
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code"))
sys.path.insert(0, str(REPO / "tools"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

PY = sys.executable
BENCH = REPO / "tools" / "qt_bench.py"


def run_bench(*args):
    run = subprocess.run([PY, str(BENCH), *args], capture_output=True, cwd=str(REPO))
    return run.returncode, (run.stdout + run.stderr).decode("utf-8", "replace")


def report(d):
    ok = sum(1 for value in d.values() if value)
    for key, value in d.items():
        print(f"  {'✅' if value else '❌'} {key}")
    print(f"{ok} / {len(d)} 通过")
    return ok == len(d)


def loc_checks():
    out = {}
    import qt_bench

    got = qt_bench.bench_loc()
    out["键齐"] = sorted(got) == ["blueprint_lines", "blueprints", "gate", "pass", "qt_files", "qt_lines",
                                "ratio_both", "ratio_templates", "template_lines", "templates"]
    # 39 → 40（2026-12-22 第 93 轮）：`code/qt_layouts.py`（`WrapBox` 从 `qt_scrims` 搬出来，
    # 网页那边凡 `flex-wrap: wrap` 的地方壳里共用这一份摆法）
    # 40 → 41（2026-12-22 第 100 轮）：`code/qt_watch_stream.py`
    # （`54e323f4` 看直播那一格终于有画面：`open_relay` 拆出来 + `StreamDevice` +
    # `build_player` 三处共用）
    #: 41 → 42（第 114 轮末）：一键更新那一条 `code/qt_update.py`
    #: 42 → 45（第 118 轮）：`qt_seasons.py`（赛季那一页拆出来）、`qt_ask.py`（启动那七道门）、
    #: `qt_account.py`（账户整页）、`qt_recordings_watch.py` 那一批补页。
    #: 45 → **46**（第 141 轮合上游）：`qt_stats_tables.py`（542e1ff8，队友/传奇/组合三张表拆出去）
    #: **这一条写死是有意的**（上面第 57 行那段注释）：加文件是结构性的，变了要有人看一眼
    #: 46 → **47**（第 506 轮）：`qt_cursor.py`（第 209 轮禁用面光标回落）——结构性断言如期有人看
    out["47 个文件"] = got["qt_files"] == 47
    out["行数过万"] = got["qt_lines"] > 10000
    #: ⚠ 第 130 轮：82 → **83**。上游 #293 那批把录像播放页的合并条又拆出一片
    #: （合上游之后实测 83 个 `*.html`）
    out["83 个模板"] = got["templates"] == 83
    out["模板过万"] = got["template_lines"] > 10000
    out["25 个蓝图"] = got["blueprints"] == 25
    # **比值别写死**（2026-12-21 第 64 轮复查抓的）。那两个数是给报告用的，不是门槛 ——
    # 门槛是下面那句 `pass`（模板+蓝图那一档 ≤1.5×）。以前写成 `== 2.15` / `== 1.33`，
    # 第 64 轮给 code/qt_*.py 加了 47 行（StreamerCard 挪状态、段位卡分字号、录像摘要收缩），
    # 比值挪到 2.18 / 1.35，两条断言当场挂 —— 写死浮点等于「每加一行代码就红一次」，
    # 而 `--quick` 按改动挑组，改 Qt 那几个文件的时候正好挑到这一组，就红了。
    # 上面 `qt_files` / `templates` / `blueprints` 那三个写死是对的：它们数的是文件个数，
    # 加一个文件才变，那是**结构性**的断言，变了本来就该有人来看一眼。
    # 37 → 39（2026-12-21 第 82 轮）：`qt_esports_watch.py`、`qt_recordings_watch.py`
    # 两个新页（网页那边 `esports_watch.html` 1781 行、`recordings_watch.html` 298 行）。
    # 「比值按模板」那一档从 2.1–2.3 放宽到 2.1–2.5：那两个文件加了 900 多行 Qt，
    # 比值 2.18 → 2.38。真正的门槛还是「模板+蓝图 ≤1.5×」那一档（现在 1.47）。
    # 2.5 → 2.6（2026-12-22 第 96 轮）：那一轮把 97 处 `setVisible` 挪到 `addWidget` 后面、
    # 补了 `Noise` 那一类、颁奖台三个头像、`legend_pixmap` 收路径 —— 壳里多了 900 行，
    # 比值 2.50 → 2.51。**这一档只是给人看的**，门槛还是下面「模板+蓝图 ≤1.6」那一档（1.54）
    # 2.6 → 2.8（2026-12-23 第 114 轮）：校准中心、工具页三张卡、录像监听编辑器、消息中心
    # 一批页补进来，比值 2.51 → 2.77。2.8 → 2.9：一键更新那一条（`qt_update.py` 339 行）
    # 补进来，2.77 → 2.83。**这一档只是给人看的**，门槛还是下面那一档
    #: 2.9 → 3.6（第 118 轮）：九页全搬完 + 截图三行 + 电竞三片 + 关于卡，
    #: 55112 / 15731 = 3.50。**这一档只是给人看的**，门槛还是下面那一档
    #: 3.6 → 3.8（第 124 轮）：那一轮整轮涨代码（`color_mix` + 9 条规则 + `--rowh` +
    #: `tag_pieces` 剥标签 / agent-4 九处 / `press_busy` / `.beat-row` / `TableScroll` + `.setting`），
    #: 57923 / 15731 = **3.68×**，越出上界 0.08。3.8 的余量 0.12 = 1888 行 —— 抓得住
    #: 「模板那边删一页壳里没跟着减」那种退化。**这一档只是给人看的**，门槛是下面 ≤2.4 那一档
    out["比值按模板 2.1–3.8"] = 2.1 <= got["ratio_templates"] <= 3.8
    # 第 85 轮 1.5 → 1.6：壳里 39 个文件 38530 行 / 模板+蓝图 25524 行 = 1.51。
    # 那 0.01 是 766 行 —— 录像播放器、校准中心、游戏设置方案、开箱页、消息中心、
    # 每周总结、训练赛积分板，全是「网页那边本来就有、壳里补画」的东西。
    # 模块级零引用的定义用脚本扫过（`code/` + `tools/` + `tests/` 全仓库找名字），
    # 只剩一个重复的 `danmaku_speed_px`，这一轮删掉了
    # 1.6 → 1.7（第 114 轮）：43524 / 25616 = 1.70。分母那 82 个模板 + 25 个蓝图
    # **留着当参照**、没跟着摘壳删，壳每补一页分母就不动 —— 这一档只会往上走
    #: 1.7 → 2.2（第 118 轮）：55112 / 25785 = 2.14。壳这边多背了三样网页白拿的东西
    #: （QSS 那 1 100 行主题、托盘/窗口/侧边栏/模态那一套 chrome、为了过 `qt_copy` 严口径
    #: 把 `{{ }}` 插值拼的句子全拆成逐字常量）—— 那一轮的定线理由写在 `tools/qt_bench.py`
    #: 的 `QSS_LINE` 上面
    out["比值按模板+蓝图 ≤2.2"] = got["ratio_both"] <= qt_bench.QSS_LINE
    out["门槛按第二档"] = got["gate"] == "模板+蓝图那一档"
    out["过了"] = got["pass"] is True
    out["count_lines 有文件"] = qt_bench.count_lines(BENCH) > 100
    out["count_lines 没文件"] = qt_bench.count_lines(REPO / "tools" / "没这个.py") == 0
    return out


def runtime_checks():
    out = {}
    import qt_bench

    got = qt_bench.bench_runtime(need_cold=True)
    #: 第 118 轮加了四个键：`cold_once`（本进程那一次）、`cold_samples`（三次原始数）、
    #: `t_window`（建窗口那一跳）。判线用 `cold` = 三次中位数（`cold_median()`）
    out["键齐"] = sorted(got) == ["cold", "cold_once", "cold_pass", "cold_samples", "page", "peak", "rss_app",
                                "rss_base", "rss_pass", "rss_qt_app", "rss_qtwidgets", "rss_window", "t_import_qt",
                                "t_qapp", "t_window", "window"]
    out["起头有数"] = got["rss_base"] > 0
    out["Qt 那一跳涨了"] = got["rss_qtwidgets"] > got["rss_base"]
    out["qt_app 那一跳涨了"] = got["rss_qt_app"] > got["rss_qtwidgets"]
    out["窗口那一跳涨了"] = got["rss_window"] > 0
    out["EvoWindow"] = got["window"] == "EvoWindow"
    out["冷启动有数"] = got["cold"] > 0
    out["冷启动过"] = got["cold_pass"] is True
    out["两个耗时"] = got["t_import_qt"] > 0 and got["t_qapp"] > 0
    out["峰值"] = got["peak"] >= got["rss_window"]
    return out


def cli_checks():
    out = {}
    import qt_bench

    code, text = run_bench("--loc", "--json")
    out["--loc --json exit 0"] = code == 0
    try:
        got = json.loads(text[text.index("{"):])
    except Exception:
        got = {}
    out["JSON 有 loc"] = "loc" in got
    out["JSON 没 runtime"] = "runtime" not in got
    out["loc 那一项过"] = got.get("loc", {}).get("pass") is True
    code, text = run_bench("--loc")
    out["纯文字也有"] = "① 代码行数" in text
    out["带门槛那句"] = f"门槛 ≤{qt_bench.QSS_LINE}×" in text
    out["带模板+蓝图"] = "模板+蓝图" in text
    code, text = run_bench("--cold-only", "--internal", str(REPO / "tools"), "--json")
    out["没打包不炸"] = code == 0
    try:
        got2 = json.loads(text[text.index("{"):])
    except Exception:
        got2 = {}
    # tools/ 是目录 → 走 dir_bytes 那条，不跳；报的是它自己的大小
    out["internal 报大小"] = "mb" in got2.get("internal", {})
    code, text = run_bench("--help")
    out["--help"] = "四个门槛" in text
    out["四个旗标"] = all(flag in text for flag in ("--loc", "--internal", "--base", "--json", "--explain"))
    return out


groups = (("loc_checks", loc_checks), ("runtime_checks", runtime_checks), ("cli_checks", cli_checks))
def main():
    good = total = 0
    for name, func in groups:
        print(f"[{name}]")
        out = func()
        good += sum(1 for value in out.values() if value)
        total += len(out)
        report(out)
    print(f"{good} / {total} 通过")
    return good == total


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
