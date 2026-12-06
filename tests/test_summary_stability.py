"""总结页"读全"的判定（code/live_collect.py 的 SummaryWatcher.update）。

2026-12-06：玩家很快翻页、在结算页的"队伍 / 排位 / 经验"几个子页之间来回切时，只要有一项数变了，
以前"整帧的 values 和上一张一模一样"这个条件就不成立，于是一直读到 summary_timeout（10 秒）。
这 10 秒里记录循环一直在 OCR、**没法截图**，玩家这时候翻到的经验值页（RP 明细）就整段丢了
（docs/识别经验.md:87 的 0010 那局、docs/对局全流程图.md:155）。

现在：逐项确认（某一项连续两次读到同一个值就算确认）+ 读不出新项时提前收尾。

运行：python tests/test_summary_stability.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import report  # noqa: E402  要在项目代码之前导入（设置临时数据文件夹）

import numpy as np  # noqa: E402

import live_collect as lc  # noqa: E402

FIELDS = ("placement", "kda", "damage", "squad_kills", "survival_time", "revives", "respawns", "assists", "knockdowns")
FULL = {k: (1 if k in ("placement", "kda", "damage", "squad_kills") else 10) for k in FIELDS}


def run(rows):
    """喂一串"总结页读数"，返回发生了哪些收尾：['record'] 或 [('best', 说明)]。"""
    watcher = lc.SummaryWatcher(engine=object(), cfg={}, conn=None, post=None,
                                run_dir=None, log=lambda *a: None, timeout=10.0)
    log, step = [], [0]

    def fake_read(engine, frame, cfg, memo=None):
        index = min(step[0], len(rows) - 1)
        step[0] += 1
        values = rows[index]
        return {k: {"value": values.get(k)} for k in FIELDS}, {}

    original, original_champ = lc.read_summary, lc.is_champion
    lc.read_summary, lc.is_champion = fake_read, lambda *a, **k: False
    watcher._record = lambda *a, **k: log.append("record")
    watcher._record_best = lambda note: log.append(("best", note))
    try:
        for _ in rows:
            watcher.update(True, frame=np.zeros((4, 4, 3), np.uint8), now=None)
            if log:
                break
    finally:
        lc.read_summary, lc.is_champion = original, original_champ
    return log


def row(**changes):
    out = dict(FULL)
    out.update(changes)
    return out


def checks():
    out = {}

    out["两张读数一样：第二张就存下（老行为不变）"] = run([row(), row()]) == ["record"]

    # 有一项一直在跳（玩家在两个子页之间来回翻）：不能死等 timeout
    flapping = [row(damage=100 + (i % 2)) for i in range(12)]
    log = run(flapping)
    out["有一项一直在跳：读不动就收尾（不等满 10 秒）"] = bool(log) and log[0][0] == "best"

    # 晚滑进来的名次：第 4 张（名次连续两次都是 3）就存下
    late = [row(placement=None), row(placement=None), row(placement=3), row(placement=3)]
    out["晚滑进来的名次：确认了就存下，不需要整帧和上一张相同"] = run(late) == ["record"]

    # 关键项一直读不到、但其他项都稳：也算"读不动"，提前收尾（带说明、标待确认），别把循环卡 10 秒
    never = [row(damage=None) for _ in range(12)]
    log = run(never)
    out["关键项一直读不到：提前收尾并带说明（别卡住截图）"] = bool(log) and log[0][0] == "best"

    # 绝大多数项都读不到：别急着收，继续读（读不到一半就收会把整局变成全空的待确认）
    blank = [dict.fromkeys(FIELDS) for _ in range(12)]
    out["几乎什么都读不到：这几张内不收尾"] = run(blank) == []

    # 只有名次读不到、其他都确认了：算"读不动"，收尾时按 core_stable 不额外标 note
    no_place = [row(placement=None) for _ in range(12)]
    log = run(no_place)
    out["只有名次读不到、其他都稳：收尾（这局的名次之后由经验值页/淘汰画面补）"] = bool(log) and log[0][0] == "best"

    out["提前收尾的门槛比 timeout 短得多（0.3 秒一张）"] = lc.STUCK_SAMPLES * 0.3 < 10.0
    return out


def main():
    print("总结页读全的判定（逐项确认 + 读不动就收尾）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)