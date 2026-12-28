"""轻量持久化 App Shell 与渐进增强 PJAX 契约测试

覆盖：
- pjax_shell.js 存在且有效代码行数与总行数均不超过 100 行，node --check 语法通过
- base.html 引入 pjax_shell.js、#evo-page-tail、页级作用域桩与 data-activity-page，主路由均返回 200 且含壳标记
- 黑名单路径回退边界（/watch /esports/streamers /packs /account /tools/）、module 脚本检测、location.assign 回退、X-Evo-Pjax 与 50ms 骨架延迟
- Node 沙箱实跑真实 pjax_shell.js：校验作用域回收、AbortSignal 自动合并、timer 清理与黑/白名单拦截判定
- style_base.css 含 .pjax-skel 与 prefers-reduced-motion 降级规则
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # noqa: E402  # 先设临时数据目录 不碰真实 data

import panel_app  # noqa: E402
import storage  # noqa: E402


PJAX_JS = ROOT / "panel" / "static" / "pjax_shell.js"
BASE_HTML = ROOT / "panel" / "templates" / "base.html"
STYLE_BASE = ROOT / "panel" / "static" / "style_base.css"
SETTINGS_JS = ROOT / "panel" / "static" / "settings.js"
ROUTES = ("/", "/matches", "/recordings", "/esports", "/settings", "/stats", "/feedback", "/messages")


def _effective_lines(text):
    return [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("//")]


def _run_node_sandbox(js_path):
    node = shutil.which("node")
    if not node:
        return True, "未安装 node 跳过沙箱"
    syntax = subprocess.run(
        [node, "--check", str(js_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    if syntax.returncode != 0:
        return False, f"语法失败: {syntax.stderr.strip()}"
    runner = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const code = fs.readFileSync(process.argv[1], "utf8");

function makeTarget() {
  const map = new Map();
  return {
    addEventListener(type, fn, opts) {
      const sig = opts && typeof opts === "object" ? opts.signal : null;
      if (!map.has(type)) map.set(type, []);
      const rec = { fn, opts, active: true };
      map.get(type).push(rec);
      if (sig) {
        if (sig.aborted) rec.active = false;
        else sig.addEventListener("abort", () => { rec.active = false; });
      }
    },
    removeEventListener(type, fn) {
      const list = map.get(type) || [];
      for (const r of list) if (r.fn === fn) r.active = false;
    },
    _count(type) {
      return (map.get(type) || []).filter((r) => r.active).length;
    },
    _emit(type, evt) {
      for (const r of (map.get(type) || []).slice()) {
        if (r.active) r.fn.call(this, evt);
      }
    },
    _lastOpts(type) {
      const list = map.get(type) || [];
      return list.length ? list[list.length - 1].opts : undefined;
    },
  };
}

let nextTimerId = 1;
const cleared = new Set();
const clearedIntervals = new Set();
const activeIntervals = new Set();
const activeTimeouts = new Set();
const fetchCalls = [];
const assigned = [];
const actPages = [];
let fetchImpl = (url, opts) => {
  fetchCalls.push({ url, opts });
  return new Promise(() => {});
};

const win = Object.assign(makeTarget(), {
  setTimeout(fn, ms) {
    const id = nextTimerId++;
    activeTimeouts.add(id);
    return id;
  },
  clearTimeout(id) {
    if (id) { cleared.add(id); activeTimeouts.delete(id); }
  },
  setInterval(fn, ms) {
    const id = nextTimerId++;
    activeIntervals.add(id);
    return id;
  },
  clearInterval(id) {
    if (id) { clearedIntervals.add(id); activeIntervals.delete(id); }
  },
  AbortController,
  URL,
  Promise,
  Set,
  Object,
  Array,
  fetch(url, opts) { return fetchImpl(url, opts); },
  location: {
    origin: "http://127.0.0.1:5000",
    href: "http://127.0.0.1:5000/",
    pathname: "/",
    search: "",
    assign(u) { assigned.push(u); },
    reload() { assigned.push("RELOAD"); },
  },
  history: { pushed: [], pushState(_s, _t, u) { this.pushed.push(u); } },
  __evoSetActivityPage(p) { actPages.push(p); },
  localStorage: { getItem() { return null; }, removeItem() {} },
  DOMParser: class {
    parseFromString() {
      return {
        title: "Next",
        querySelector(sel) {
          if (sel === "main.page") return { className: "page", innerHTML: "<p>ok</p>", getAttribute() { return "matches"; } };
          if (sel === ".wrap") return { className: "wrap" };
          return null;
        },
        querySelectorAll() { return []; },
        getElementById() { return { childNodes: [] }; },
      };
    }
  },
});
win.window = win;

const mainEl = { className: "page", innerHTML: "<p>old</p>", setAttribute() {}, getAttribute() { return "overview"; }, querySelectorAll() { return []; } };
const tailEl = { firstChild: null, childNodes: [], removeChild() {}, appendChild() {} };
const wrapEl = { className: "wrap" };
const bodyEl = Object.assign(makeTarget(), { scrollTop: 0 });
const doc = Object.assign(makeTarget(), {
  title: "Home",
  body: bodyEl,
  documentElement: { classList: { contains() { return false; }, remove() {} } },
  scrollingElement: { scrollTop: 0 },
  querySelector(sel) {
    if (sel === "main.page") return mainEl;
    if (sel === ".wrap") return wrapEl;
    return null;
  },
  querySelectorAll() { return []; },
  getElementById(id) { return id === "evo-page-tail" ? tailEl : null; },
  createElement() { return { setAttribute() {}, appendChild() {}, className: "" }; },
  importNode(n) { return n; },
});
win.document = doc;

vm.runInNewContext(code, Object.assign({}, win, { window: win, document: doc, location: win.location, history: win.history, localStorage: win.localStorage, fetch: win.fetch, DOMParser: win.DOMParser }));

assert.equal(typeof win.__evoBeginPageScope, "function");
assert.equal(typeof win.__evoEndPageScope, "function");
assert.ok(Array.isArray(win.__evoPageCleanup));

const wBefore = win._count("resize");
const dBefore = doc._count("click");
const bBefore = bodyEl._count("scroll");
let cleanupCalled = 0;

win.__evoBeginPageScope();
const sig = win.__evoPageSignal;
assert.ok(sig && !sig.aborted);
const onResize = () => {};
win.addEventListener("resize", onResize, true);
assert.equal(win._lastOpts("resize").capture, true);
assert.equal(win._lastOpts("resize").signal, sig);
doc.addEventListener("click", () => {});
bodyEl.addEventListener("scroll", () => {}, { passive: true });
assert.equal(bodyEl._lastOpts("scroll").passive, true);
assert.equal(bodyEl._lastOpts("scroll").signal, sig);
const t1 = win.setTimeout(() => {}, 10000);
const i1 = win.setInterval(() => {}, 10000);
win.__evoPageCleanup.push(() => { cleanupCalled += 1; });
win.__evoEndPageScope();

assert.equal(win._count("resize"), wBefore + 1);
assert.equal(doc._count("click"), dBefore + 1);
assert.equal(bodyEl._count("scroll"), bBefore + 1);
win.removeEventListener("resize", onResize, true);
assert.equal(win._count("resize"), wBefore);

// 验证白名单拦截会触发 preventDefault 与 X-Evo-Pjax 请求
function clickPath(href) {
  let prevented = false;
  const link = {
    href: "http://127.0.0.1:5000" + href,
    target: "",
    getAttribute(n) { return n === "href" ? href : null; },
    hasAttribute() { return false; },
  };
  doc._emit("click", {
    defaultPrevented: false,
    button: 0,
    metaKey: false,
    ctrlKey: false,
    shiftKey: false,
    altKey: false,
    target: { closest(sel) { return sel.includes(".nav a") ? link : null; } },
    preventDefault() { prevented = true; },
  });
  return prevented;
}

const blocked = ["/watch", "/esports/abc/watch", "/recordings/watch", "/esports/streamers", "/tools/launch", "/packs", "/account"];
for (const p of blocked) {
  assert.equal(clickPath(p), false, "黑名单不应拦截 " + p);
}
assert.equal(clickPath("/matches"), true, "白名单应拦截 /matches");
assert.equal(clickPath("/tools"), true, "工具入口页应拦截 /tools");
assert.equal(clickPath("/"), false, "同页同 query 不应拦截");
assert.equal(fetchCalls.length, 2);
assert.equal(fetchCalls[0].opts.headers["X-Evo-Pjax"], "1");

// 验证二次切页清理上一页 signal timer 与 cleanup 队列
let cleanedViaRealNav = false;
const t2 = t1, i2 = i1;
fetchImpl = (url) => Promise.resolve({
  ok: true,
  url: "http://127.0.0.1:5000/settings",
  headers: { get() { return "text/html; charset=utf-8"; } },
  text() { return Promise.resolve("<html></html>"); },
});
doc._emit("click", {
  defaultPrevented: false,
  button: 0,
  metaKey: false,
  ctrlKey: false,
  shiftKey: false,
  altKey: false,
  target: { closest() { return { href: "http://127.0.0.1:5000/settings#recording", target: "", getAttribute(n) { return n === "href" ? "/settings#recording" : null; }, hasAttribute() { return false; } }; } },
  preventDefault() {},
});

setTimeout(() => {
  assert.equal(sig.aborted, true, "切页后旧 AbortSignal 必须 aborted");
  assert.equal(cleared.has(t2), true, "切页后旧 setTimeout 必须清理");
  assert.equal(clearedIntervals.has(i2), true, "切页后旧 setInterval 必须清理");
  assert.equal(cleanupCalled, 1, "切页后 __evoPageCleanup 必须执行");
  assert.equal(win.__evoPageCleanup.length, 0, "执行后 __evoPageCleanup 必须清空");
  assert.equal(doc._count("click"), dBefore, "切页后旧 document 监听必须移除");
  assert.equal(bodyEl._count("scroll"), bBefore, "切页后旧 body 监听必须移除");
  assert.equal(win.history.pushed[win.history.pushed.length - 1], "http://127.0.0.1:5000/settings#recording", "pushState 必须保留锚点");
  assert.deepEqual(actPages, ["matches"]);
  delete win.__evoSetActivityPage;
  doc._emit("click", {
    defaultPrevented: false, button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false,
    target: { closest() { return { href: "http://127.0.0.1:5000/matches", target: "", getAttribute(n) { return n === "href" ? "/matches" : null; }, hasAttribute() { return false; } }; } },
    preventDefault() {},
  });
  setTimeout(() => {
    assert.equal(assigned[assigned.length - 1], "http://127.0.0.1:5000/matches", "缺 __evoSetActivityPage 切入统计页应回退整页加载");
    console.log("SANDBOX_OK");
  }, 20);
}, 20);
"""
    proc = subprocess.run(
        [node, "-e", runner, str(js_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    if proc.returncode != 0 or "SANDBOX_OK" not in proc.stdout:
        return False, f"沙箱失败: {proc.stdout.strip()} {proc.stderr.strip()}"
    return True, "node 语法与沙箱均通过"


def main():
    print("持久化 App Shell 与渐进增强 PJAX")
    out = {}

    exists = PJAX_JS.is_file()
    js_text = PJAX_JS.read_text(encoding="utf-8") if exists else ""
    total_lines = len(js_text.splitlines())
    eff_lines = len(_effective_lines(js_text))
    out[f"pjax_shell.js 存在且行数达标 total={total_lines} eff={eff_lines}"] = (
        exists and total_lines <= 100 and eff_lines <= 100
    )

    node_ok, node_msg = _run_node_sandbox(PJAX_JS)
    out[f"pjax_shell.js Node 校验 {node_msg}"] = node_ok

    base_text = BASE_HTML.read_text(encoding="utf-8")
    out["base.html 含 PJAX 壳标记与事件委托及 __evoSetActivityPage"] = (
        "pjax_shell.js" in base_text
        and 'id="evo-page-tail"' in base_text
        and "__evoBeginPageScope" in base_text
        and "__evoEndPageScope" in base_text
        and 'data-activity-page="{{ activity_page or \'\' }}"' in base_text
        and "window.__evoSetActivityPage = function" in base_text
        and "window.__evoSyncPromos = syncPromos;" in base_text
        and 'e.target.closest("[data-page-refresh]")' in base_text
        and 'e.target.closest("[data-pick-folder]")' in base_text
        and 'e.target.closest("[data-partner-open]")' in base_text
        and 'e.target.closest("[data-promo-link]")' in base_text
        and 'e.target.closest("[data-promo-close]")' in base_text
        and 'form.matches("form[data-allow-foreground]")' in base_text
    )

    required_tokens = (
        "/watch",
        "/esports/streamers",
        "/packs",
        "/account",
        "/tools/",
        'script[type="module"]',
        "location.assign",
        "X-Evo-Pjax",
        "50",
        "data-nav-sub",
        "data-nav-group",
        "nav-group-link",
    )
    out["pjax_shell.js 含黑名单回退边界、模块检测、数据二级导航同步及 50ms 骨架延迟"] = all(t in js_text for t in required_tokens)

    db_dir = Path(tempfile.mkdtemp(prefix="evo-pjax-", dir=storage.DB_PATH.parent.parent))
    db = db_dir / "evo.db"
    conn = storage.connect(db)
    storage.insert_match(conn, {"player_name": "PjaxTester", "ended_at": "2026-11-15 20:00:00", "mode": "ranked"})
    conn.close()
    panel_app.app.config["DB"] = db
    client = panel_app.app.test_client()
    all_routes_ok = True
    for route in ROUTES:
        resp = client.get(route)
        html = resp.get_data(as_text=True)
        ok = (
            resp.status_code == 200
            and "pjax_shell.js" in html
            and 'id="evo-page-tail"' in html
            and "__evoBeginPageScope" in html
            and "__evoEndPageScope" in html
            and re.search(r'<main class="page[^"]*" data-activity-page="[^"]*">', html) is not None
        )
        all_routes_ok = all_routes_ok and ok
    out["全站主路由返回 200 且均含壳标记"] = all_routes_ok

    css_text = STYLE_BASE.read_text(encoding="utf-8")
    out["style_base.css 含 .pjax-skel 与 prefers-reduced-motion 规则"] = (
        ".pjax-skel" in css_text
        and ".pjax-skel-bar" in css_text
        and ".pjax-skel-grid" in css_text
        and ".pjax-skel-card" in css_text
        and "prefers-reduced-motion: reduce" in css_text
    )

    settings_js = SETTINGS_JS.read_text(encoding="utf-8")
    phone_js = (ROOT / "panel" / "static" / "phone_transfer.js").read_text(encoding="utf-8")
    cal_js = (ROOT / "panel" / "static" / "calibration_notices.js").read_text(encoding="utf-8")
    water_js = (ROOT / "panel" / "static" / "finance_water.js").read_text(encoding="utf-8")
    out["白名单页外部脚本均接入 __evoPageSignal 与 __evoPageCleanup 零泄漏"] = (
        "var sig = window.__evoPageSignal;" in settings_js
        and settings_js.count("signal: sig") >= 5
        and "window.__evoPageSignal" in phone_js
        and "__evoPageCleanup.push(cancel)" in phone_js
        and "window.__evoPageSignal" in cal_js
        and "clearTimeout(timer); pollRequest?.abort();" in cal_js
        and "__evoPageCleanup.push(stop)" in water_js
    )
    out["PJAX 切页同步侧栏展开与账号 next、保留锚点并去重 activity_page 计次"] = (
        "window.__evoRestoreAutoSide = function" in base_text
        and 'sessionStorage.getItem("evo-act-page") !== page' in base_text.split("__evoSetActivityPage", 1)[1]
        and '#side input[name="next"]' in js_text
        and "reqHash" in js_text
        and "scrollIntoView" in js_text
        and "!w.__evoSetActivityPage && nextAct" in js_text
    )

    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
