"""手柄轮询闲置退避（panel/static/gamepad.js）：使用 Node.js 实测闲置退避、唤醒与定时器清理。

运行：python tests/test_gamepad_idle.py
"""

import json
import shutil
import subprocess
from pathlib import Path

from fake_game import report

ROOT = Path(__file__).resolve().parent.parent
GAMEPAD_JS = ROOT / "panel" / "static" / "gamepad.js"

NODE_PROBE = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");

let now = 1000, rafId = 0, rafCb = null, timerId = 0, timers = new Map();
let cancelRafCount = 0, clearTimeoutCount = 0;
const listeners = new Map(), docListeners = new Map();
const pad = { index: 0, connected: true, mapping: "standard", axes: [0, 0, 0, 0],
              buttons: [{ pressed: false }, { pressed: false }] };
let focused = true, hidden = false, clicks = 0;
const btn = {
  id: "ok",
  matches: (s) => s.includes("button"),
  closest: () => null,
  getClientRects: () => [{ width: 40, height: 30 }],
  getBoundingClientRect: () => ({ x: 10, y: 10, left: 10, top: 10, right: 50, bottom: 40, width: 40, height: 30 }),
  contains: () => true,
  scrollIntoView() {},
  focus() { doc.activeElement = btn; },
  click() { clicks++; },
  classList: { add() {}, remove() {} },
  getAttribute: () => null,
};
const doc = {
  body: { scrollTop: 0, clientHeight: 400, scrollHeight: 400, closest: () => null },
  activeElement: null,
  get hidden() { return hidden; },
  get visibilityState() { return hidden ? "hidden" : "visible"; },
  hasFocus: () => focused,
  querySelectorAll: (s) => s.includes("button") ? [btn] : [],
  querySelector: () => null,
  getElementById: () => null,
  elementFromPoint: () => btn,
  addEventListener: (e, fn) => { docListeners.set(e, fn); },
};
doc.activeElement = doc.body;
const win = {
  innerHeight: 600,
  location: { href: "http://127.0.0.1/" },
  addEventListener: (e, fn) => { listeners.set(e, fn); },
  requestAnimationFrame: (fn) => { rafCb = fn; return ++rafId; },
  cancelAnimationFrame: (id) => { if (id) { cancelRafCount++; rafCb = null; } },
  setTimeout: (fn, ms) => { const id = ++timerId; timers.set(id, { fn, ms }); return id; },
  clearTimeout: (id) => { if (timers.delete(id)) clearTimeoutCount++; },
};
win.top = win;
const ctx = {
  window: win,
  document: doc,
  navigator: { getGamepads: () => [pad] },
  location: win.location,
  performance: { now: () => now },
  getComputedStyle: () => ({ visibility: "visible", overflowY: "visible" }),
  requestAnimationFrame: win.requestAnimationFrame,
  cancelAnimationFrame: win.cancelAnimationFrame,
  setTimeout: win.setTimeout,
  clearTimeout: win.clearTimeout,
  HTMLDialogElement: function () {},
  sessionStorage: { getItem: () => null, removeItem() {}, setItem() {} },
  console,
  innerHeight: 600,
};
vm.runInNewContext(code, ctx);

function stepRaf(dt) {
  now += dt;
  const fn = rafCb; rafCb = null;
  if (fn) fn(now);
}
function runIdleTimer() {
  const [id, entry] = timers.entries().next().value || [];
  if (!id) return null;
  timers.delete(id);
  now += entry.ms;
  entry.fn();
  return entry.ms;
}

// 1. 首次帧 ready，随后持续闲置满 3000ms 进入 150ms 定时轮询并停止 rAF
stepRaf(16);
stepRaf(16);
const stillRafAt2900 = (() => { stepRaf(2900); return rafCb !== null && timers.size === 0; })();
stepRaf(200);
const backedOff = rafCb === null && timers.size === 1 && [...timers.values()][0].ms === 150;

// 2. 持续闲置：每次定时器仍以 150ms 重新调度且不申请 rAF
const polledMs = runIdleTimer();
const stayedIdle = rafCb === null && polledMs === 150 && timers.size === 1;

// 3. 闲置时按 A 键：立刻唤醒、恢复 rAF 并当帧响应
pad.buttons[0].pressed = true;
runIdleTimer();
const wokeOnPress = rafCb !== null && timers.size === 0 && doc.activeElement === btn;
pad.buttons[0].pressed = false;
stepRaf(16);

// 4. 再次闲置后触发 stop（blur），同时清理定时器且不再调度
stepRaf(16);
stepRaf(3000);
const beforeBlurTimers = timers.size;
focused = false;
const clearsBefore = clearTimeoutCount;
listeners.get("blur")();
const stoppedClean = beforeBlurTimers === 1 && timers.size === 0 && rafCb === null && clearTimeoutCount > clearsBefore;

// 5. 失焦后恢复 focus -> start() 清理残留状态并恢复 rAF
focused = true;
listeners.get("focus")();
const restarted = rafCb !== null && timers.size === 0;

// 6. 摇杆漂移（<= 0.22）仍视为闲置，超阈值 (> 0.22) 立刻唤醒
stepRaf(16);
pad.axes = [0.2, -0.22, 0, 0];
stepRaf(16);
stepRaf(3000);
const driftIsIdle = rafCb === null && timers.size === 1;
pad.axes = [0, 0.5, 0, 0];
runIdleTimer();
const wokeOnStick = rafCb !== null && timers.size === 0;

console.log(JSON.stringify({
  stillRafAt2900, backedOff, stayedIdle, wokeOnPress, stoppedClean, restarted, driftIsIdle, wokeOnStick,
  clicks,
}));
"""


def main():
    print("手柄轮询闲置退避（panel/static/gamepad.js）")
    node = shutil.which("node")
    if not node:
        return report({"Node.js 可用": False})
    res = subprocess.run([node, "-e", NODE_PROBE, str(GAMEPAD_JS)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=15)
    data = json.loads(res.stdout.strip()) if res.returncode == 0 and res.stdout.strip() else {}
    return report({
        "闲置未满 3 秒保持 rAF 轮询": data.get("stillRafAt2900") is True,
        "闲置满 3 秒停止 rAF 并退避为 150ms setTimeout": data.get("backedOff") is True,
        "持续闲置维持 150ms 探测且零 rAF": data.get("stayedIdle") is True,
        "闲置期间按下按键立即唤醒恢复 rAF 并响应": data.get("wokeOnPress") is True,
        "失焦（stop）同时取消 rAF 与闲置定时器": data.get("stoppedClean") is True,
        "恢复焦点（start）重新启动 rAF 且无残留定时器": data.get("restarted") is True,
        "死区以内摇杆漂移视作闲置，超出死区立刻唤醒": (
            data.get("driftIsIdle") is True and data.get("wokeOnStick") is True),
    })


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
