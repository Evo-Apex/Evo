"""全站顶部浮动 Toast 与设置页开关无刷新切换契约测试

覆盖：
- base.html 把 get_flashed_messages 收口到 <main> 外的 #evo-toasts 浮动栈，并解除 .flash 强制跳顶
- style_base.css / style_motion.css 定义从左往右填色倒计时（默认 3s / 错误 5s）、浅色对比度、悬停暂停与避让标题栏/侧边栏
- 设置页全部 11 个开关支持 X-Evo-Fetch: 1 无刷新返回 JSON，不带该头仍兼容传统提交与首页提问卡
- Node vm 实跑 evoToast（新提示插顶下挤、3s/5s 倒计时、悬停暂停、手动关闭、栈上限、退场不抢焦点）与开关 403/409 安全守卫
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # noqa: E402  # 先设临时数据目录 不碰真实 data

import app_settings  # noqa: E402
import autostart  # noqa: E402
import panel_app  # noqa: E402
import panel_update  # noqa: E402
import platform_account  # noqa: E402
import screenshots  # noqa: E402
import storage  # noqa: E402
import telemetry  # noqa: E402
import watch_proxy  # noqa: E402


def _extract_script(html, marker, end_marker="</script>"):
    idx = html.find(marker)
    if idx < 0:
        return ""
    end = html.find(end_marker, idx)
    return html[idx:end] if end > idx else ""


def _make_client():
    db_file = Path(tempfile.mkdtemp(prefix="evo-toast-")) / "panel.db"
    panel_app.app.config["DB"] = str(db_file)
    storage.connect(str(db_file)).close()
    return panel_app.app.test_client(), panel_app.app.config["TOKEN"]


class FloatingToastContractTest(unittest.TestCase):
    def setUp(self):
        self.client, self.token = _make_client()

    def test_toast_container_outside_main_and_scroll_restore_unblocked(self):
        html = self.client.get("/settings").get_data(as_text=True)
        main_end = html.index("</main>")
        toasts_pos = html.index('id="evo-toasts"')
        self.assertGreater(toasts_pos, main_end, ("evo-toasts 必须位于 </main> 外面避免 page-enter transform 破坏 fixed", toasts_pos, main_end))

        # 触发一次服务端 flash 核对渲染仍落入 #evo-toasts 且保留既有 .flash 标记结构
        resp = self.client.post(
            "/update/auto",
            data={"token": self.token, "auto": "0", "next": "/settings"},
            follow_redirects=True,
        )
        page = resp.get_data(as_text=True)
        after_main = page[page.index("</main>"):]
        self.assertIn('id="evo-toasts"', after_main)
        self.assertRegex(after_main, r'<div class="flash flash-ok" role="status">已关闭自动检查')

        # 解除 base matches recordings 因存在 .flash 而强行跳顶的限制 同时保留 matches.resume 防误删保护
        base_tpl = (ROOT / "panel" / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertNotIn('!document.querySelector(".flash")', base_tpl)
        matches_tpl = (ROOT / "panel" / "templates" / "matches.html").read_text(encoding="utf-8")
        self.assertIn('if (!saved || !saved.resume || document.querySelector(".flash")) return;', matches_tpl)
        self.assertNotIn('if (!document.querySelector(".flash")) scroller.scrollTop', matches_tpl)
        self.assertNotIn('if (expanded.length && !document.querySelector(".flash"))', matches_tpl)
        rec_tpl = (ROOT / "panel" / "templates" / "recordings.html").read_text(encoding="utf-8")
        self.assertNotIn('if (!fromWatch || !watched || document.querySelector(".flash"))', rec_tpl)

        # 核对 CSS 从左往右底色填充 浅色 AA 对比度 3s 与 5s 悬停暂停以及客户端标题栏避让规则
        base_css = (ROOT / "panel" / "static" / "style_base.css").read_text(encoding="utf-8")
        motion_css = (ROOT / "panel" / "static" / "style_motion.css").read_text(encoding="utf-8")
        self.assertIn(".in-app .toast-stack { top: 48px; }", base_css)
        self.assertIn("body:has(.side) .toast-stack { left: var(--side-w); }", base_css)
        self.assertIn("transform-origin: left center;", base_css)
        self.assertIn("--toast-ms: 3000ms;", base_css)
        self.assertIn("--toast-ms: 5000ms;", base_css)
        self.assertIn("color-mix(in srgb, var(--good) 11%, transparent)", base_css)
        self.assertIn("opacity: 0.86;", base_css)
        self.assertIn("animation-play-state: paused;", base_css)
        self.assertIn("@keyframes evo-toast-fill", motion_css)
        self.assertIn("@keyframes evo-toast-out", motion_css)

    def test_all_11_settings_switches_support_fetch_json_and_legacy_redirect(self):
        html = self.client.get("/settings").get_data(as_text=True)
        toast_forms = re.findall(r"<form\b[^>]*data-switch-toast[^>]*>", html)
        self.assertEqual(len(toast_forms), 11, ("设置页应有 11 个无刷新 Toast 开关表单", len(toast_forms)))

        headers = {"X-Evo-Fetch": "1"}
        cases = [
            ("/update/auto", {"auto": "0", "next": "/settings"}, False, "已关闭自动检查"),
            ("/update/auto", {"auto": "1", "next": "/settings"}, True, "已开启自动检查"),
            ("/settings/maps", {"on": "1", "next": "/settings"}, True, "地图"),
            ("/settings/maps", {"on": "0", "next": "/settings"}, False, "不显示地图"),
            ("/settings/predator", {"on": "1", "next": "/settings"}, True, "猎杀线"),
            ("/settings/season-countdown", {"on": "0", "next": "/settings"}, False, "不显示赛季倒计时"),
            ("/settings/sounds", {"on": "0"}, False, "已关闭提示音"),
            ("/settings/telemetry", {"on": "1", "next": "/settings"}, True, "已开启匿名统计"),
            ("/settings/telemetry", {"on": "0", "next": "/settings"}, False, "已关闭匿名统计"),
            ("/settings/platform-account", {"on": "1", "next": "/settings"}, True, "已开启自动识别"),
            ("/settings/platform-account", {"on": "0", "next": "/settings"}, False, "已关闭自动识别"),
            ("/esports/follow-notify", {"on": "1", "next": "/settings"}, True, "开播时"),
            ("/esports/proxy", {"on": "1"}, True, "已开启直播独立代理"),
            ("/esports/proxy", {"on": "0"}, False, "已关闭直播独立代理"),
        ]
        with (
            mock.patch.object(panel_update, "check_now", lambda: None),
            mock.patch.object(telemetry, "send", lambda: None),
            mock.patch.object(watch_proxy, "save", side_effect=lambda enabled_flag=None, address=None: {
                "enabled": bool(enabled_flag), "valid": False, "display": "", "url": "",
            }),
        ):
            for path, form, expected_on, needle in cases:
                res = self.client.post(path, data={"token": self.token, **form}, headers=headers)
                self.assertEqual(res.status_code, 200, (path, form, res.status_code))
                payload = res.get_json()
                self.assertTrue(payload["ok"], (path, payload))
                self.assertEqual(payload["on"], expected_on, (path, payload))
                self.assertIn(needle, payload["text"], (path, payload))

            # 保留全部截图非源码运行态
            with mock.patch.object(screenshots, "in_project", lambda: False):
                res = self.client.post("/settings/keep-shots", data={"token": self.token, "keep": "1"}, headers=headers)
                self.assertEqual(res.status_code, 200)
                payload = res.get_json()
                self.assertTrue(payload["ok"] and payload["on"] is True and "保留全部截图" in payload["text"])

            # 开机自启成功与失败双分支
            with (
                mock.patch.object(autostart, "unavailable", lambda: None),
                mock.patch.object(autostart, "enable", lambda: True),
                mock.patch.object(autostart, "status", lambda: {"on": True, "off_in_windows": False, "other": None}),
            ):
                res = self.client.post("/settings/autostart", data={"token": self.token, "on": "1", "inline": "1"}, headers=headers)
                self.assertEqual(res.status_code, 200)
                payload = res.get_json()
                self.assertTrue(payload["ok"] and payload["on"] is True and "开机自动启动" in payload["text"])

            with (
                mock.patch.object(autostart, "unavailable", lambda: None),
                mock.patch.object(autostart, "enable", lambda: False),
                mock.patch.object(autostart, "status", lambda: {"on": False, "off_in_windows": False, "other": None}),
            ):
                res = self.client.post("/settings/autostart", data={"token": self.token, "on": "1", "inline": "1"}, headers=headers)
                self.assertEqual(res.status_code, 400)
                payload = res.get_json()
                self.assertFalse(payload["ok"])
                self.assertFalse(payload["on"])
                self.assertEqual(payload["failed"], autostart.FAILED_ON)
                self.assertEqual(payload["text"], autostart.FAILED_ON)

            # 不带 X-Evo-Fetch 头时照旧走 302 与 flash
            legacy = self.client.post("/update/auto", data={"token": self.token, "auto": "0", "next": "/settings"})
            self.assertEqual(legacy.status_code, 302)
            app_settings.set_value("update_auto", False)
            platform_account.set_enabled(False)

    def test_toast_stack_push_down_pause_close_and_switch_js_behavior(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("缺少 node，跳过脚本行为测试")
        html = self.client.get("/settings").get_data(as_text=True)
        toast_js = _extract_script(html, "// 全站顶部浮动 Toast 栈")
        self.assertTrue(toast_js, "base.html 应包含 evoToast 脚本")
        settings_js = (ROOT / "panel" / "static" / "settings.js").read_text(encoding="utf-8")
        switch_block = _extract_script(settings_js, "// 设置页开关无刷新切换", "// 删截图提交反馈")
        self.assertTrue(switch_block, "settings.js 应包含无刷新开关切换脚本")

        runner = r"""
const { runInNewContext } = require("node:vm");
const [toastJs, switchJs] = JSON.parse(process.argv[1]);

let nowMs = 1000;
let nextTid = 1;
const timers = new Map();
function fakeSetTimeout(fn, delay) {
  const id = nextTid++;
  timers.set(id, { fn, at: nowMs + Math.max(0, Number(delay) || 0) });
  return id;
}
function fakeClearTimeout(id) { timers.delete(id); }
function advance(ms) {
  const target = nowMs + ms;
  while (true) {
    let pickId = null, pick = null;
    for (const [id, item] of timers.entries()) {
      if (item.at <= target && (!pick || item.at < pick.at)) { pickId = id; pick = item; }
    }
    if (!pick) break;
    timers.delete(pickId);
    nowMs = pick.at;
    pick.fn();
  }
  nowMs = target;
}

function makeEl(tag, init = {}) {
  const listeners = new Map();
  const attrs = new Map(Object.entries(init.attrs || {}));
  const styles = new Map();
  const classes = new Set((init.className || "").split(/\s+/).filter(Boolean));
  let _text = init.textContent || "";
  const el = {
    tagName: tag.toUpperCase(),
    id: init.id || "",
    value: init.value || "",
    action: init.action || "",
    disabled: Boolean(init.disabled),
    dataset: Object.assign({}, init.dataset || {}),
    children: [],
    parentNode: null,
    _hovered: false,
    _focused: false,
    get isConnected() { return this === doc || this === stack || Boolean(this.parentNode); },
    get firstChild() { return this.children[0] || null; },
    get className() { return Array.from(classes).join(" "); },
    set className(v) { classes.clear(); String(v || "").split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      contains(c) { return classes.has(c); },
      toggle(c, f) { if (f === undefined) { if (classes.has(c)) classes.delete(c); else classes.add(c); } else if (f) classes.add(c); else classes.delete(c); },
    },
    style: {
      setProperty(k, v) { styles.set(k, String(v)); },
      getPropertyValue(k) { return styles.get(k) || ""; },
    },
    get textContent() { return _text; },
    set textContent(v) { _text = String(v); this.children = []; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = el;
      el.children.push(child);
      return child;
    },
    prepend(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = el;
      el.children.unshift(child);
    },
    removeChild(child) {
      const i = el.children.indexOf(child);
      if (i >= 0) { el.children.splice(i, 1); child.parentNode = null; }
    },
    remove() { if (el.parentNode) el.parentNode.removeChild(el); },
    contains(other) {
      let cur = other;
      while (cur) { if (cur === el) return true; cur = cur.parentNode; }
      return false;
    },
    matches(sel) {
      if (sel.includes(":hover") && el._hovered) return true;
      if (sel.includes(":focus-within") && (el._focused || el.contains(doc.activeElement))) return true;
      return false;
    },
    getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
    setAttribute(name, val) { attrs.set(name, String(val)); },
    removeAttribute(name) { attrs.delete(name); },
    hasAttribute(name) { return attrs.has(name); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
    _emit(type, ev = {}) {
      const event = Object.assign({ type, target: el, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }, ev);
      (listeners.get(type) || []).slice().forEach((fn) => fn.call(el, event));
      return event;
    },
    querySelector(sel) { return el.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const res = [];
      function walk(node) {
        for (const c of node.children) {
          if (sel === ".flash" && c.classList.contains("flash")) res.push(c);
          else if (sel === ".toast-text" && c.classList.contains("toast-text")) res.push(c);
          else if (sel === ".toast-close" && c.classList.contains("toast-close")) res.push(c);
          else if (sel === ".flash:not([data-toast-closing]) .toast-close" && c.classList.contains("toast-close") && c.parentNode && !c.parentNode.dataset.toastClosing) res.push(c);
          else if (sel === ".switch[type=submit]" && c.classList.contains("switch")) res.push(c);
          else if (sel === "input[data-switch-value]" && c.hasAttribute("data-switch-value")) res.push(c);
          else if (sel === ".switch-state" && c.classList.contains("switch-state")) res.push(c);
          else if (sel === ".setting-text" && c.classList.contains("setting-text")) res.push(c);
          else if (sel === ".stats-status" && c.classList.contains("stats-status")) res.push(c);
          walk(c);
        }
      }
      walk(el);
      return res;
    },
    closest(sel) {
      let cur = el;
      while (cur) {
        if (sel === ".setting" && cur.classList.contains("setting")) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    getBoundingClientRect() {
      const idx = stack.children.indexOf(el);
      return { top: idx >= 0 ? 48 + idx * 52 : 0, left: 0, right: 400, bottom: idx >= 0 ? 92 + idx * 52 : 44 };
    },
    animate(frames, opts) { el._lastAnim = { frames, opts }; },
    focus() { doc.activeElement = el; },
  };
  return el;
}

const stack = makeEl("div", { id: "evo-toasts", className: "toast-stack" });
const row = makeEl("div", { className: "setting" });
const textBox = makeEl("div", { className: "setting-text" });
const swForm = makeEl("form", {
  action: "/settings/platform-account",
  dataset: {
    switchToast: "platform-account",
    switchConfirmOff: "确认关闭？",
    evoConfirm: "确认关闭？",
    evoConfirmTitle: "关闭平台账号自动识别",
    evoConfirmOk: "确认关闭",
    evoConfirmDanger: "1",
  },
});
const hiddenField = makeEl("input", { value: "0", attrs: { "data-switch-value": "" } });
const swBtn = makeEl("button", { className: "switch", attrs: { "aria-checked": "true" } });
const swState = makeEl("span", { className: "switch-state", textContent: "已开启" });
swBtn.appendChild(swState);
swForm.appendChild(hiddenField);
swForm.appendChild(swBtn);
row.appendChild(textBox);
row.appendChild(swForm);

const telRow = makeEl("div", { className: "setting" });
const telText = makeEl("div", { className: "setting-text" });
const telForm = makeEl("form", { action: "/settings/telemetry", dataset: { switchToast: "telemetry" } });
const telField = makeEl("input", { value: "0", attrs: { "data-switch-value": "" } });
const telBtn = makeEl("button", { className: "switch", attrs: { "aria-checked": "true" } });
const telState = makeEl("span", { className: "switch-state", textContent: "已开启" });
telBtn.appendChild(telState);
telForm.appendChild(telField);
telForm.appendChild(telBtn);
telRow.appendChild(telText);
telRow.appendChild(telForm);

const proxyStatus = makeEl("div", { id: "esports-proxy-status", className: "setting-desc autosave-status" });
const proxyForm = makeEl("form", { action: "/esports/proxy", dataset: { switchToast: "esports-proxy" } });
const proxyField = makeEl("input", { value: "1", attrs: { "data-switch-value": "" } });
const proxyBtn = makeEl("button", { className: "switch", attrs: { "aria-checked": "false" } });
const proxyState = makeEl("span", { className: "switch-state", textContent: "已关闭" });
proxyBtn.appendChild(proxyState);
proxyForm.appendChild(proxyField);
proxyForm.appendChild(proxyBtn);

const otherInput = makeEl("input", { id: "other-input" });
const doc = {
  activeElement: swBtn,
  getElementById(id) {
    if (id === "evo-toasts") return stack;
    if (id === "esports-proxy-status") return proxyStatus;
    return null;
  },
  createElement(tag) { return makeEl(tag); },
  querySelectorAll(sel) { return sel === "form[data-switch-toast]" ? [swForm, telForm, proxyForm] : []; },
};

let nextMockMode = "ok";
const fetchCalls = [];
function fakeFetch(url, opts) {
  fetchCalls.push({ url, headers: opts.headers });
  if (nextMockMode === "409") {
    return Promise.resolve({
      ok: false,
      status: 409,
      json: () => Promise.resolve({ ok: false, text: "没保存：正在搬数据文件夹" }),
    });
  }
  if (nextMockMode === "403") {
    return Promise.resolve({
      ok: false,
      status: 403,
      json: () => Promise.reject(new Error("html")),
    });
  }
  if (url === "/esports/proxy") {
    return Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ ok: true, on: true, text: "已开启直播独立代理，还要填代理地址", proxy: { enabled: true, valid: false, display: "" } }),
    });
  }
  const turningOn = hiddenField.value === "1";
  return Promise.resolve({
    ok: true,
    status: 200,
    json: () => Promise.resolve({ ok: true, on: turningOn, text: turningOn ? "已开启平台账号" : "已关闭平台账号" }),
  });
}

const ctx = {
  document: doc,
  window: { matchMedia: () => ({ matches: false }) },
  performance: { now: () => nowMs },
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
  FormData: function () {},
  fetch: fakeFetch,
  Promise,
  Math,
  Number,
  String,
  Array,
};
ctx.window = Object.assign(ctx.window, ctx);
runInNewContext(toastJs + "\n" + switchJs, ctx);

// 验证新提示插到栈顶下挤旧提示 绿 3s 红 5s
const t1 = ctx.window.evoToast("第一条成功", "ok");
const t2 = ctx.window.evoToast("第二条报错", "error");
const pushedDownOrder = stack.children[0] === t2 && stack.children[1] === t1;
const durationsOk = t1.style.getPropertyValue("--toast-ms") === "3000ms"
  && t2.style.getPropertyValue("--toast-ms") === "5000ms";
const pushedAnimRecorded = Boolean(t1._lastAnim);

// 悬停第一条暂停计时 移开后继续走完剩余时长
advance(2000);
t1._hovered = true;
t1._emit("pointerenter");
advance(2000);
const pausedAlive = t1.isConnected && t1.classList.contains("toast-paused") && t2.isConnected;
t1._hovered = false;
t1._emit("pointerleave");
advance(900);
const stillBeforeFinish = t1.isConnected;
advance(400);
const autoDismissed = !t1.isConnected && !t2.isConnected;

// 手动点关闭立即退出 退场途中用户切走焦点时不抢回焦点 且最多叠加 5 条
const batch = [];
for (let i = 1; i <= 6; i++) batch.push(ctx.window.evoToast("消息 " + i, "ok"));
advance(250);
const cappedAtFive = stack.children.length === 5 && !batch[0].isConnected && stack.children[0] === batch[5];
const closeBtn = batch[5].querySelector(".toast-close");
closeBtn.focus();
closeBtn._emit("click");
otherInput.focus();
advance(250);
const manualClosedNoHijack = !batch[5].isConnected && stack.children.length === 4 && doc.activeElement === otherInput;

advance(4000);
(async () => {
  const flushMicro = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
  // 409 与 403 无 on 字段时绝不摘除平台账号确认属性 也不给开启态匿名统计误插已关闭提示
  nextMockMode = "409";
  swForm._emit("submit");
  telForm._emit("submit");
  await flushMicro();
  const safe409 = (
    swBtn.getAttribute("aria-checked") === "true"
    && swForm.dataset.evoConfirm === "确认关闭？"
    && telBtn.getAttribute("aria-checked") === "true"
    && telText.querySelector(".stats-status") === null
  );
  nextMockMode = "403";
  swForm._emit("submit");
  await flushMicro();
  const safe403 = swForm.dataset.evoConfirm === "确认关闭？" && swBtn.getAttribute("aria-checked") === "true";

  // 代理开关开启缺地址时必须清掉旧 autosave _fade 定时器 防止红字告警被抹掉
  nextMockMode = "ok";
  proxyStatus._fade = fakeSetTimeout(() => { proxyStatus.textContent = ""; }, 500);
  proxyForm._emit("submit");
  await flushMicro();
  advance(800);
  const proxyAlertKept = proxyStatus.textContent === "还没填代理地址，Twitch 连不上"
    && proxyStatus.classList.contains("update-error");

  advance(6000);
  // 正常关闭再开启平台账号 确认属性随之摘除与恢复
  const ev1 = swForm._emit("submit");
  await flushMicro();
  const afterOff = {
    prevented: ev1.defaultPrevented,
    hdr: fetchCalls[0] && fetchCalls[0].headers["X-Evo-Fetch"],
    checked: swBtn.getAttribute("aria-checked"),
    label: swState.textContent,
    nextVal: hiddenField.value,
    confirmRemoved: !swForm.dataset.evoConfirm,
    toastText: stack.children[0] && stack.children[0].querySelector(".toast-text").textContent,
  };
  swForm._emit("submit");
  await flushMicro();
  const afterOn = {
    checked: swBtn.getAttribute("aria-checked"),
    label: swState.textContent,
    nextVal: hiddenField.value,
    confirmRestored: swForm.dataset.evoConfirm === "确认关闭？",
    stackedTwo: stack.children.length === 2,
  };
  const ok = (
    pushedDownOrder && durationsOk && pushedAnimRecorded && pausedAlive && stillBeforeFinish
    && autoDismissed && cappedAtFive && manualClosedNoHijack
    && safe409 && safe403 && proxyAlertKept
    && afterOff.prevented && afterOff.hdr === "1" && afterOff.checked === "false"
    && afterOff.label === "已关闭" && afterOff.nextVal === "1" && afterOff.confirmRemoved
    && afterOff.toastText === "已关闭平台账号"
    && afterOn.checked === "true" && afterOn.label === "已开启" && afterOn.nextVal === "0"
    && afterOn.confirmRestored && afterOn.stackedTwo
  );
  process.stdout.write(JSON.stringify({
    ok, pushedDownOrder, durationsOk, pushedAnimRecorded, pausedAlive, stillBeforeFinish,
    autoDismissed, cappedAtFive, manualClosedNoHijack, safe409, safe403, proxyAlertKept, afterOff, afterOn,
  }));
  process.exit(ok ? 0 : 1);
})();
"""
        res = subprocess.run(
            [node, "-e", runner, json.dumps([toast_js, switch_block])],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(res.returncode, 0, ("Node vm 行为测试失败", res.stdout, res.stderr))


def run():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FloatingToastContractTest)
    out = {}
    for test in suite:
        result = unittest.TestResult()
        test.run(result)
        name = test._testMethodName
        out[name] = result.wasSuccessful()
        if not result.wasSuccessful():
            for _, tb in result.failures + result.errors:
                print(tb)
    return out


def main():
    return report(run())


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
