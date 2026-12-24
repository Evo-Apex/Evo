"""表格顶部同步滚动条契约与行为测试

覆盖：
- base.html 在 #evo-page-tail 之后、</body> 之前加载 table_scroll.js?v=<tag>，主路由均返回 200 且静态资源长期缓存
- matches.html 保持 <div class="card table-wrap"> 与 9 列表头不变
- style_base.css 滚动条配色满足 WCAG 1.4.11 非文本对比度 >= 3:1（深浅两套主题及 prefers-contrast: more）
- 样式契约：sticky z-index < 20、最小命中高度、隐藏原底栏、无缝卡片衔接、.podium 间距兼容、@supports 回退、无 rotateX / content-visibility / 额外断点
- pjax_shell.js 行数 <= 100 且挂接 __evoSyncTableScroll
- Node 沙箱实跑 table_scroll.js：溢出判定、a11y 属性、双向 scrollLeft 同步与防重入、点击阻断冒泡、ResizeObserver / 降级 resize、PJAX 清理与幂等重绑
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
from _bootstrap import panel_css  # noqa: E402

import panel_app  # noqa: E402
import storage  # noqa: E402


TABLE_JS = ROOT / "panel" / "static" / "table_scroll.js"
PJAX_JS = ROOT / "panel" / "static" / "pjax_shell.js"
BASE_HTML = ROOT / "panel" / "templates" / "base.html"
STYLE_BASE = ROOT / "panel" / "static" / "style_base.css"
ROUTES = ("/", "/matches", "/stats", "/stats/legends", "/packs", "/seasons")


def _luminance(hex_color):
    value = hex_color.lstrip("#")
    rgb = [int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(c1, c2):
    l1, l2 = _luminance(c1), _luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _extract_var(block, name):
    m = re.search(rf"{re.escape(name)}\s*:\s*(#[0-9a-fA-F]{{6}})\s*;", block)
    return m.group(1) if m else ""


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

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add(...xs) { xs.forEach((x) => x && set.add(x)); },
    remove(...xs) { xs.forEach((x) => set.delete(x)); },
    contains(x) { return set.has(x); },
    _list() { return Array.from(set); },
  };
}

function makeEl(tag, opts = {}) {
  const attrs = Object.assign({}, opts.attrs || {});
  const listeners = new Map();
  let _scrollLeft = opts.scrollLeft || 0;
  const el = {
    tagName: tag.toUpperCase(),
    className: opts.className || "",
    classList: makeClassList((opts.className || "").split(/\s+/).filter(Boolean)),
    style: {},
    hidden: !!opts.hidden,
    textContent: opts.textContent || "",
    children: [],
    parentNode: null,
    get parentElement() { return this.parentNode; },
    isConnected: opts.isConnected !== false,
    clientWidth: opts.clientWidth ?? 500,
    scrollWidth: opts.scrollWidth ?? 500,
    scrollEvents: 0,
    set scrollLeft(v) {
      _scrollLeft = v;
      el.scrollEvents += 1;
      el._emit("scroll", { target: el });
    },
    get scrollLeft() { return _scrollLeft; },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k); },
    addEventListener(type, fn, opts2) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push({ fn, opts: opts2 });
    },
    removeEventListener(type, fn) {
      if (!listeners.has(type)) return;
      listeners.set(type, listeners.get(type).filter((r) => r.fn !== fn));
    },
    _listenerCount(type) { return (listeners.get(type) || []).length; },
    _emit(type, evt) {
      const e = Object.assign({
        target: el,
        defaultPrevented: false,
        _stopped: false,
        stopPropagation() { this._stopped = true; },
      }, evt);
      for (const r of (listeners.get(type) || []).slice()) r.fn.call(el, e);
      if (!e._stopped && el.parentNode && el.parentNode._emit) el.parentNode._emit(type, e);
      return e;
    },
    appendChild(child) {
      child.parentNode = el;
      el.children.push(child);
      return child;
    },
    insertBefore(node, ref) {
      node.parentNode = el;
      node.isConnected = el.isConnected;
      const idx = el.children.indexOf(ref);
      if (idx >= 0) el.children.splice(idx, 0, node);
      else el.children.push(node);
      return node;
    },
    removeChild(node) {
      const idx = el.children.indexOf(node);
      if (idx >= 0) el.children.splice(idx, 1);
      node.parentNode = null;
      return node;
    },
    contains(target) {
      if (target === el) return true;
      return el.children.some((c) => c.contains && c.contains(target));
    },
    querySelector(sel) {
      if (sel === "table") return el.children.find((c) => c.tagName === "TABLE") || null;
      if (sel === "caption") return el.children.find((c) => c.tagName === "CAPTION") || null;
      if (sel.includes("h2")) return el.children.find((c) => c.tagName === "H2" || c.tagName === "H3") || null;
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children || []) {
          if (sel === ".table-wrap" && c.classList.contains("table-wrap")) out.push(c);
          walk(c);
        }
      };
      walk(el);
      return out;
    },
  };
  const clsProxy = el.classList;
  Object.defineProperty(el, "className", {
    get() { return el._rawCls || clsProxy._list().join(" "); },
    set(v) {
      el._rawCls = String(v);
      const cur = clsProxy._list();
      cur.forEach((x) => clsProxy.remove(x));
      String(v).split(/\s+/).filter(Boolean).forEach((x) => clsProxy.add(x));
    },
  });
  return el;
}

const rafQueue = new Map();
let rafSeq = 1;
const cancelledRafs = new Set();
const observers = [];
let fontsResolve = null;

class MockRO {
  constructor(cb) {
    this.cb = cb;
    this.targets = new Set();
    this.disconnected = false;
    observers.push(this);
  }
  observe(t) { this.targets.add(t); }
  unobserve(t) { this.targets.delete(t); }
  disconnect() { this.disconnected = true; this.targets.clear(); }
  trigger() { if (!this.disconnected) this.cb(); }
}

function flushRaf() {
  const fns = Array.from(rafQueue.entries());
  rafQueue.clear();
  for (const [, fn] of fns) fn();
}

const mainEl = makeEl("main", { className: "page" });

// 0) Ask card sibling inside <main class="page"> (must NOT be stolen as aria-label by wrapCard!)
const askCard = makeEl("section", { className: "card ask-card" });
askCard.appendChild(makeEl("h2", { textContent: "要不要自动检查新版本和公告？" }));
mainEl.appendChild(askCard);

// 1) Non-overflowing wrap inside a labelled section
const secFit = makeEl("section", { className: "card", attrs: { "aria-labelledby": "h-fit" } });
const wrapFit = makeEl("div", { className: "table-wrap", clientWidth: 600, scrollWidth: 600 });
const tblFit = makeEl("table");
wrapFit.appendChild(tblFit);
secFit.appendChild(wrapFit);
mainEl.appendChild(secFit);

// 2) Overflowing card wrap (like matches.html)
const wrapCard = makeEl("div", { className: "card table-wrap", clientWidth: 500, scrollWidth: 900 });
const tblCard = makeEl("table");
wrapCard.appendChild(tblCard);
mainEl.appendChild(wrapCard);

// 3) Overflowing wrap inside a .peek-card with h2 heading
const peekCard = makeEl("section", { className: "card peek-card" });
const peekH2 = makeEl("h2", { textContent: "常用传奇" });
const wrapPeek = makeEl("div", { className: "table-wrap", clientWidth: 400, scrollWidth: 800 });
const tblPeek = makeEl("table");
wrapPeek.appendChild(tblPeek);
peekCard.appendChild(peekH2);
peekCard.appendChild(wrapPeek);
mainEl.appendChild(peekCard);

// 4) Wrap inside .card.list-card with .card-head > h2
const listCard = makeEl("section", { className: "card list-card" });
const listHead = makeEl("div", { className: "card-head" });
listHead.appendChild(makeEl("h2", { textContent: "开箱记录" }));
const wrapList = makeEl("div", { className: "table-wrap", clientWidth: 400, scrollWidth: 800 });
wrapList.appendChild(makeEl("table"));
listCard.appendChild(listHead);
listCard.appendChild(wrapList);
mainEl.appendChild(listCard);

let cardClicked = 0;
peekCard.addEventListener("click", () => { cardClicked += 1; });

const doc = {
  readyState: "interactive",
  title: "战绩 · Evo",
  fonts: { ready: new Promise((r) => { fontsResolve = r; }) },
  createElement(tag) { return makeEl(tag); },
  querySelector(sel) { return sel === "main.page" ? mainEl : null; },
  querySelectorAll(sel) { return mainEl.querySelectorAll(sel); },
  addEventListener() {},
};

const win = {
  document: doc,
  __evoPageCleanup: [],
  ResizeObserver: MockRO,
  requestAnimationFrame(fn) {
    const id = rafSeq++;
    rafQueue.set(id, fn);
    return id;
  },
  cancelAnimationFrame(id) {
    cancelledRafs.add(id);
    rafQueue.delete(id);
  },
  addEventListener() {},
  removeEventListener() {},
  setTimeout,
  clearTimeout,
};
win.window = win;

vm.runInNewContext(code, Object.assign({}, win, { window: win, document: doc, Map, Array, Math, Set }));
assert.equal(typeof win.__evoSyncTableScroll, "function");

// Non-overflowing assertions
const topFit = secFit.children[0];
assert.ok(topFit.classList.contains("table-scroll-top"));
assert.equal(topFit.hidden, true);
assert.equal(wrapFit.classList.contains("has-top-scroll"), false);
assert.equal(wrapFit.getAttribute("tabindex"), "0");
assert.equal(wrapFit.getAttribute("role"), "region");
assert.equal(wrapFit.getAttribute("aria-labelledby"), "h-fit");
assert.equal(topFit.getAttribute("aria-hidden"), "true");
assert.equal(topFit.getAttribute("tabindex"), "-1");

// Overflowing .card.table-wrap assertions (must NOT steal askCard h2!)
const topCard = mainEl.children[2];
assert.equal(mainEl.children[3], wrapCard, "顶部滚动条必须紧邻插在 .table-wrap 前面");
assert.ok(topCard.classList.contains("table-scroll-top"));
assert.ok(topCard.classList.contains("table-scroll-top-card"));
assert.equal(topCard.hidden, false);
assert.equal(topCard.children[0].style.width, "900px");
assert.equal(wrapCard.classList.contains("has-top-scroll"), true);
assert.equal(wrapCard.getAttribute("aria-label"), "战绩表格");

// Overflowing .peek-card wrap assertions + click stopPropagation
const topPeek = peekCard.children[1];
assert.equal(peekCard.children[2], wrapPeek);
assert.equal(wrapPeek.getAttribute("aria-label"), "常用传奇");
assert.equal(wrapList.getAttribute("aria-label"), "开箱记录");
const clickEvt = topPeek._emit("click", {});
assert.equal(clickEvt._stopped, true);
assert.equal(cardClicked, 0, "点击顶部滚动条不得冒泡到 .peek-card");

// Bidirectional scrollLeft sync + re-entrancy guard (simulate different scrollWidth/clientWidth ratio)
topCard.clientWidth = 500;
topCard.scrollWidth = 900;
const wrapEventsBefore = wrapCard.scrollEvents;
const topEventsBefore = topCard.scrollEvents;
topCard.scrollLeft = 200;
assert.equal(wrapCard.scrollLeft, 200, "top -> wrap 应同步 scrollLeft");
assert.equal(topCard.scrollEvents, topEventsBefore + 1, "防重入不得回弹触发 top");
assert.equal(wrapCard.scrollEvents, wrapEventsBefore + 1, "wrap 仅接收一次同步赋值");
flushRaf();

// Subpixel scrollLeft snap back to 0 (e.g. Windows 125%/150% DPI scaling)
wrapCard.scrollLeft = 0.8;
flushRaf();
topCard.scrollLeft = 0;
assert.equal(wrapCard.scrollLeft, 0, "subpixel scrollLeft 应精确归零");
flushRaf();

// wrap -> top with proportional max scroll
topCard.scrollWidth = 700; // max 200 vs wrap max 400
wrapCard.scrollLeft = 300;
assert.equal(topCard.scrollLeft, 150, "max 不同时应按比例同步");
flushRaf();

// ResizeObserver observes both wrap and table; toggle overflow <-> fit
assert.equal(observers.length, 4);
const roCard = observers[1];
assert.ok(roCard.targets.has(wrapCard) && roCard.targets.has(tblCard), "RO 应同时监听 wrap 与 table");
wrapCard.scrollWidth = 500;
roCard.trigger();
assert.equal(topCard.hidden, true);
assert.equal(wrapCard.classList.contains("has-top-scroll"), false);
assert.equal(topCard.scrollLeft, 0);
assert.equal(topCard.children[0].style.width, "");

wrapCard.scrollWidth = 900;
roCard.trigger();
assert.equal(topCard.hidden, false);
assert.equal(wrapCard.classList.contains("has-top-scroll"), true);
assert.equal(topCard.children[0].style.width, "900px");

// Idempotent re-sync must never duplicate .table-scroll-top
win.__evoSyncTableScroll(mainEl);
assert.equal(mainEl.children.filter((c) => c.classList.contains("table-scroll-top")).length, 1);

// Trigger pending rAF then PJAX cleanup cancels it, disconnects ROs, removes listeners
topCard.scrollLeft = 100;
assert.ok(rafQueue.size > 0);
const pendingId = Array.from(rafQueue.keys())[0];
assert.equal(win.__evoPageCleanup.length, 1);
const cleanFn = win.__evoPageCleanup.pop();
cleanFn();
assert.equal(cancelledRafs.has(pendingId), true, "清理必须取消挂起的 rAF");
assert.ok(observers.every((o) => o.disconnected), "清理必须断开所有 ResizeObserver");
assert.equal(wrapCard._listenerCount("scroll"), 0);
assert.equal(topCard._listenerCount("scroll"), 0);
assert.equal(topCard._listenerCount("click"), 0);
assert.equal(wrapCard.classList.contains("has-top-scroll"), false);
assert.equal(mainEl.children.filter((c) => c.classList.contains("table-scroll-top")).length, 0);

// Re-sync after PJAX re-binds and registers cleanup again
win.__evoSyncTableScroll(mainEl);
assert.equal(win.__evoPageCleanup.length, 1);
assert.equal(mainEl.children.filter((c) => c.classList.contains("table-scroll-top")).length, 1);

// Replacing __evoPageCleanup with a fresh array must re-register cleanup
win.__evoPageCleanup = [];
win.__evoSyncTableScroll(mainEl);
assert.equal(win.__evoPageCleanup.length, 1, "替换 __evoPageCleanup 数组后必须重新注册清理回调");

// Fallback resize listener path when ResizeObserver is absent
const fbListeners = [];
const fbMain = makeEl("main", { className: "page" });
const fbWrap = makeEl("div", { className: "table-wrap", clientWidth: 400, scrollWidth: 800 });
fbWrap.appendChild(makeEl("table"));
fbMain.appendChild(fbWrap);
const fbDoc = {
  readyState: "complete",
  title: "测试",
  createElement(tag) { return makeEl(tag); },
  querySelector(sel) { return sel === "main.page" ? fbMain : null; },
  querySelectorAll(sel) { return fbMain.querySelectorAll(sel); },
};
const fbWin = {
  document: fbDoc,
  __evoPageCleanup: [],
  addEventListener(type, fn) { fbListeners.push({ type, fn }); },
  removeEventListener(type, fn) {
    const idx = fbListeners.findIndex((r) => r.type === type && r.fn === fn);
    if (idx >= 0) fbListeners.splice(idx, 1);
  },
  setTimeout,
  clearTimeout,
};
fbWin.window = fbWin;
vm.runInNewContext(code, Object.assign({}, fbWin, { window: fbWin, document: fbDoc, Map, Array, Math, Set }));
assert.equal(fbListeners.filter((r) => r.type === "resize").length, 1);
fbWin.__evoPageCleanup.pop()();
assert.equal(fbListeners.filter((r) => r.type === "resize").length, 0);

// Fonts ready re-measure does not throw
if (fontsResolve) fontsResolve();
setTimeout(() => console.log("TABLE_SCROLL_SANDBOX_OK"), 10);
"""
    proc = subprocess.run(
        [node, "-e", runner, str(js_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    if proc.returncode != 0 or "TABLE_SCROLL_SANDBOX_OK" not in proc.stdout:
        return False, f"沙箱失败: {proc.stdout.strip()} {proc.stderr.strip()}"
    return True, "node 语法与沙箱均通过"


def main():
    print("表格顶部同步滚动条")
    out = {}

    js_exists = TABLE_JS.is_file()
    out["table_scroll.js 存在且行数精简"] = js_exists and len(TABLE_JS.read_text(encoding="utf-8").splitlines()) <= 180

    node_ok, node_msg = _run_node_sandbox(TABLE_JS)
    out[f"table_scroll.js Node 校验 {node_msg}"] = node_ok

    base_text = BASE_HTML.read_text(encoding="utf-8")
    tail_idx = base_text.find('id="evo-page-tail"')
    tail_end = base_text.find("</div>", tail_idx) if tail_idx >= 0 else -1
    script_idx = base_text.find("table_scroll.js")
    body_end = base_text.find("</body>")
    out["base.html 在 #evo-page-tail 之后、</body> 之前加载 table_scroll.js"] = (
        0 <= tail_end < script_idx < body_end
        and "defer" in base_text[max(0, script_idx - 80):script_idx + 40]
    )

    pjax_text = PJAX_JS.read_text(encoding="utf-8")
    pjax_total = len(pjax_text.splitlines())
    pjax_eff = len(_effective_lines(pjax_text))
    out[f"pjax_shell.js 挂接 __evoSyncTableScroll 且行数达标 total={pjax_total} eff={pjax_eff}"] = (
        pjax_total <= 100 and pjax_eff <= 100 and "w.__evoSyncTableScroll(cm)" in pjax_text
    )

    css_text = STYLE_BASE.read_text(encoding="utf-8")
    dark_m = re.search(r':root,\s*\[data-theme="dark"\]\s*\{([^}]*)\}', css_text)
    light_m = re.search(r'\[data-theme="light"\]\s*\{([^}]*)\}', css_text)
    hc_m = re.search(r"@media\s*\(prefers-contrast:\s*more\)\s*\{(.*?)\n\}", css_text, re.S)
    dark_block = dark_m.group(1) if dark_m else ""
    light_block = light_m.group(1) if light_m else ""
    hc_block = hc_m.group(1) if hc_m else ""
    hc_dark_m = re.search(r':root,\s*\[data-theme="dark"\]\s*\{([^}]*)\}', hc_block)
    hc_light_m = re.search(r'\[data-theme="light"\]\s*\{([^}]*)\}', hc_block)

    pairs = [
        ("dark thumb/card", _extract_var(dark_block, "--table-scroll-thumb"), _extract_var(dark_block, "--card")),
        ("dark thumb/track", _extract_var(dark_block, "--table-scroll-thumb"), _extract_var(dark_block, "--table-scroll-track")),
        ("light thumb/card", _extract_var(light_block, "--table-scroll-thumb"), _extract_var(light_block, "--card")),
        ("light thumb/track", _extract_var(light_block, "--table-scroll-thumb"), _extract_var(light_block, "--table-scroll-track")),
        ("hc-dark thumb/track", _extract_var(hc_dark_m.group(1) if hc_dark_m else "", "--table-scroll-thumb"),
         _extract_var(hc_dark_m.group(1) if hc_dark_m else "", "--table-scroll-track")),
        ("hc-light thumb/track", _extract_var(hc_light_m.group(1) if hc_light_m else "", "--table-scroll-thumb"),
         _extract_var(hc_light_m.group(1) if hc_light_m else "", "--table-scroll-track")),
    ]
    ratios = {name: (_contrast(a, b) if a and b else 0.0) for name, a, b in pairs}
    summary = ", ".join(f"{k}={v:.2f}" for k, v in ratios.items())
    out[f"WCAG 1.4.11 非文本对比度 >= 3.0 ({summary})"] = all(v >= 3.0 for v in ratios.values())

    full_css = panel_css()
    media = re.findall(r"@media \(max-width: (\d+)px\)", full_css)
    z_m = re.search(r"\.table-scroll-top\s*\{[^}]*z-index:\s*(\d+)\s*;", css_text)
    out["style_base.css 样式契约与无禁忌属性"] = (
        ".table-wrap:focus-visible" in css_text
        and ".table-wrap.has-top-scroll { scrollbar-width: none; }" in css_text
        and ".table-wrap.has-top-scroll::-webkit-scrollbar { display: none; }" in css_text
        and "position: sticky;" in css_text
        and z_m is not None and int(z_m.group(1)) < 20
        and "min-height: 14px;" in css_text
        and "padding-inline: 0;" in css_text
        and "background: var(--card);" in css_text
        and "scrollbar-color: var(--table-scroll-thumb) var(--table-scroll-track);" in css_text
        and ".table-scroll-top[hidden] { display: none; }" in css_text
        and ".table-scroll-top:not(.table-scroll-top-card) { margin-bottom: 8px; }" in css_text
        and ".table-scroll-top-card" in css_text
        and "margin-top: -20px;" in css_text
        and ".card.table-wrap.has-top-scroll" in css_text
        and ".podium + .table-scroll-top:not([hidden]), .podium + .table-scroll-top[hidden] + .table-wrap { margin-top: 16px; }" in css_text
        and "@supports not (scrollbar-color: auto)" in css_text
        and "scrollbar-width: auto;" in css_text
        and "rotateX(180deg)" not in full_css
        and "content-visibility" not in full_css
        and sorted(media) == ["560", "900"]
        and re.search(r"transition[^;]*scrollbar-color", full_css) is None
    )

    db_dir = Path(tempfile.mkdtemp(prefix="evo-tscroll-", dir=storage.DB_PATH.parent.parent))
    db = db_dir / "evo.db"
    conn = storage.connect(db)
    storage.insert_match(conn, {"player_name": "ScrollTester", "ended_at": "2026-11-15 20:00:00", "mode": "ranked"})
    conn.close()
    panel_app.app.config["DB"] = db
    client = panel_app.app.test_client()
    tag = panel_app.ASSET_TAG

    asset = client.get(f"/static/table_scroll.js?v={tag}")
    out["table_scroll.js 版本化静态资源 200 且 immutable 缓存"] = (
        asset.status_code == 200 and "immutable" in asset.headers.get("Cache-Control", "")
    )

    routes_ok = True
    matches_html = ""
    for route in ROUTES:
        resp = client.get(route)
        html = resp.get_data(as_text=True)
        if route == "/matches":
            matches_html = html
        t_idx = html.find('id="evo-page-tail"')
        t_end = html.find("</div>", t_idx) if t_idx >= 0 else -1
        s_idx = html.find(f"table_scroll.js?v={tag}")
        b_end = html.find("</body>")
        routes_ok &= resp.status_code == 200 and 0 <= t_end < s_idx < b_end
    out["全部相关路由 200 且在 #evo-page-tail 外加载 table_scroll.js?v=<tag>"] = routes_ok

    th_count = len(re.findall(r'<th scope="col"[^>]*>', matches_html.split("</thead>")[0].split("<thead>")[-1]))
    out["matches.html 保持 .card.table-wrap 与 9 列表头不变"] = (
        '<div class="card table-wrap">' in matches_html and th_count == 9
    )

    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
