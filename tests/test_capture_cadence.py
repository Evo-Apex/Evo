"""采集节奏（code/live_collect.py 的 next_wait、BurstPlan）：页面切得快时会不会漏读、菜单里会不会一直连拍。

2026-12-06：菜单里原来是固定 1 秒一张，结算页、经验值页一闪而过就整段漏掉（随机相位模拟 400 次：
22% 的停留一帧都没采到）。

第一版按 `feed.fresh`（截屏接口给了新画面）触发连拍，**复核指出这是错的**：大厅、结算页背景有动画，
DXGI 几乎每次都返回新帧，连拍窗口会被一直续上，菜单里变成 0.15 秒一张。现在改成按"**认出来的画面换了**"
触发，且只有换成要读数据的页（结算页、经验值页、大厅）才连，再带一个滑动预算。

运行：python tests/test_capture_cadence.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_game import report  # noqa: E402  要在项目代码之前导入（设置临时数据文件夹）

import live_collect as lc  # noqa: E402


def wait(screen, burst, in_match=False, summary_waiting=False, seasons=False):
    return lc.next_wait(screen=screen, burst=burst, in_match=in_match, summary_waiting=summary_waiting,
                        seasons=seasons, interval=1.0, fast=0.3, match_interval=0.3)


def lobby_with_animation():
    """挂在大厅 10 秒：背景一直在动（每帧都是新画面），但认出来的一直是 lobby。"""
    plan, t, last, frames, bursts = lc.BurstPlan(), 0.0, "lobby", 0, 0
    while t < 10.0:
        burst = plan.update(t, "lobby", last, False)
        last = "lobby"
        frames += 1
        bursts += 1 if burst else 0
        t += wait("lobby", burst)
    return frames, bursts


def page_switches():
    """一局结束：结算页 → 大厅 → 经验值页 → 大厅（每次停留很短）。"""
    plan, t, last, screen, i = lc.BurstPlan(), 0.0, "in_match", "in_match", 0
    plan_t = [(0.0, "summary"), (0.7, "lobby"), (1.5, "xp"), (2.4, "lobby")]
    frames = bursts = 0
    while t < 4.0:
        if i < len(plan_t) and t >= plan_t[i][0]:
            screen = plan_t[i][1]
            i += 1
        burst = plan.update(t, screen, last, False)
        last = screen
        frames += 1
        bursts += 1 if burst else 0
        t += wait(screen, burst)
    return frames, bursts


def flapping():
    """认画面抖动：每张在 lobby / None 之间来回跳，预算和"上一张得是认出来的画面"要把它按住。"""
    plan, t, last, n, frames, bursts = lc.BurstPlan(), 0.0, None, 0, 0, 0
    while t < 12.0:
        screen = "lobby" if n % 2 == 0 else None
        n += 1
        burst = plan.update(t, screen, last, False)
        last = screen
        frames += 1
        bursts += 1 if burst else 0
        t += wait(screen, burst)
    return frames, bursts


def checks():
    out = {}
    out["菜单里没动静：按 interval"] = wait("lobby", False) == 1.0
    out["刚换了画面（在连拍窗口里）：按 BURST_FAST"] = wait("lobby", True) == lc.BURST_FAST
    out["对局中：固定 match_interval，连拍不插队"] = wait("in_match", True, in_match=True) == 0.3
    out["总结页在等读全：按 fast（比连拍还急）"] = wait("summary", True, summary_waiting=True) == 0.3
    out["经验值页：按 fast"] = wait("xp", True) == 0.3
    out["录入模式：按 fast"] = wait("data", True, seasons=True) == 0.3
    out["总结页已经读全：不再算急，回菜单节奏"] = wait("summary", False) == 1.0
    out["连拍比 fast 还快、窗口够跨过一次切页"] = lc.BURST_FAST < 0.3 and lc.BURST_SECONDS >= 0.5

    frames, bursts = lobby_with_animation()
    out[f"大厅挂 10 秒（背景一直在动）：{frames} 帧，连拍 {bursts} 帧 —— 不能被动画带着连拍"] = bursts == 0
    frames, bursts = page_switches()
    out[f"切页 4 次/4 秒：{frames} 帧，连拍 {bursts} 帧 —— 结算页/经验值页要多采"] = bursts > 0
    frames, bursts = flapping()
    out[f"认画面抖动 12 秒：连拍 {bursts} 帧 —— 预算和\"上一张得认出来\"要按住它"] = bursts == 0
    # 对局中：画面一直在变、也一直换画面身份，但不能连拍
    plan, t, last, n, frames, bursts = lc.BurstPlan(), 0.0, None, 0, 0, 0
    while t < 5.0:
        screen = "in_match" if int(t * 2) % 2 == 0 else None
        burst = plan.update(t, screen, last, True)
        last = screen
        frames += 1
        bursts += 1 if burst else 0
        t += wait(screen, burst, in_match=True)
    out[f"对局中 5 秒（画面一直在变）：连拍 {bursts} 帧 —— 应该 0"] = bursts == 0
    out["预算常量合理（窗口内最多几次）"] = lc.BURST_MAX_WINDOWS >= 1 and lc.BURST_WINDOW >= lc.BURST_SECONDS
    return out


def main():
    print("采集节奏（画面换了才连拍，对局中不插队）")
    return report(checks())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)