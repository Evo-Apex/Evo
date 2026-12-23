"""面板统一确认与提示弹窗契约测试"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # 先设临时数据目录 不碰真实 data

import panel_app
import platform_account


def _native_dialog_hits():
    pattern = re.compile(r"\b(?:confirm|alert)\s*\(")
    hits = []
    for folder in (ROOT / "panel" / "templates", ROOT / "panel" / "static"):
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in {".html", ".js"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), 1):
                if pattern.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{lineno}")
    return hits


def _extract_script(html, marker, end_marker="</script>"):
    idx = html.find(marker)
    if idx < 0:
        return ""
    end = html.find(end_marker, idx)
    return html[idx:end] if end > idx else ""


def _verify_settings_switch_cancel(settings_on):
    dialog_js = _extract_script(settings_on, "// 全站统一确认与提示弹窗")
    switch_js = _extract_script(
        settings_on,
        'document.querySelectorAll(".switch").forEach',
        'document.querySelectorAll("form[data-switch-busy]")',
    )
    if not dialog_js or not switch_js:
        return False
    node = shutil.which("node")
    if not node:
        return 'addEventListener("submit"' in switch_js and "e.defaultPrevented" in switch_js
    runner = r"""
const { runInNewContext } = require("node:vm");
const [dialogJs, switchJs] = JSON.parse(process.argv[1]);

function makeEl(tag, init = {}) {
  const listeners = new Map();
  const attrs = new Map(Object.entries(init.attrs || {}));
  const el = {
    tagName: tag.toUpperCase(),
    id: init.id || "",
    textContent: init.textContent || "",
    hidden: Boolean(init.hidden),
    disabled: Boolean(init.disabled),
    className: init.className || "",
    dataset: Object.assign({}, init.dataset || {}),
    isConnected: true,
    open: false,
    returnValue: "",
    addEventListener(type, fn, capture = false) {
      const key = `${type}:${capture ? "cap" : "bub"}`;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    removeEventListener(type, fn, capture = false) {
      const key = `${type}:${capture ? "cap" : "bub"}`;
      const list = listeners.get(key);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
    _emit(type, event, capture = false) {
      const list = (listeners.get(`${type}:${capture ? "cap" : "bub"}`) || []).slice();
      for (const fn of list) fn.call(el, event);
    },
    getAttribute(name) { return attrs.has(name) ? attrs.get(name) : null; },
    setAttribute(name, val) { attrs.set(name, String(val)); },
    hasAttribute(name) { return attrs.has(name); },
    focus() { doc.activeElement = el; },
    querySelector: init.querySelector || (() => null),
    closest: init.closest || (() => null),
    getBoundingClientRect: () => ({ left: 0, right: 100, top: 0, bottom: 100 }),
  };
  return el;
}

const titleEl = makeEl("h2", { id: "evo-dialog-title" });
const descEl = makeEl("p", { id: "evo-dialog-desc" });
const cancelBtn = makeEl("button", { id: "evo-dialog-cancel" });
const okBtn = makeEl("button", { id: "evo-dialog-ok" });
const dialog = makeEl("dialog", { id: "evo-dialog" });
dialog.showModal = () => { dialog.open = true; };
dialog.close = (val) => {
  dialog.returnValue = val == null ? "" : String(val);
  dialog.open = false;
  dialog._emit("close", { type: "close", target: dialog }, false);
};

let submitted = 0;
const stateEl = makeEl("span", { textContent: "已开启" });
const form = makeEl("form", {
  dataset: {
    evoConfirm: "确定关闭自动识别本机 Steam / EA 账号吗？",
    evoConfirmTitle: "关闭平台账号自动识别",
    evoConfirmOk: "确认关闭",
    evoConfirmDanger: "1",
  },
});
const sw = makeEl("button", {
  attrs: { "aria-checked": "true" },
  querySelector: (sel) => (sel === ".switch-state" ? stateEl : null),
  closest: (sel) => (sel === "form" ? form : null),
});
sw.form = form;

function dispatchSubmit(submitter) {
  const ev = {
    type: "submit",
    target: form,
    submitter: submitter || null,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; },
  };
  doc._emit("submit", ev, true);
  form._emit("submit", ev, false);
  if (!ev.defaultPrevented) submitted += 1;
}

form.requestSubmit = (submitter) => dispatchSubmit(submitter);
form.submit = () => { submitted += 1; };

const byId = {
  "evo-dialog": dialog,
  "evo-dialog-title": titleEl,
  "evo-dialog-desc": descEl,
  "evo-dialog-cancel": cancelBtn,
  "evo-dialog-ok": okBtn,
};
const doc = makeEl("document");
doc.activeElement = sw;
doc.getElementById = (id) => byId[id] || null;
doc.querySelectorAll = (sel) => (sel === ".switch" ? [sw] : []);

const ctx = { document: doc, window: {}, Promise };
ctx.window = ctx;
runInNewContext(dialogJs + "\n" + switchJs, ctx);

function clickSwitch() {
  sw._emit("click", { type: "click", target: sw }, false);
  dispatchSubmit(sw);
}

const flush = () => new Promise((r) => setTimeout(r, 0));

(async () => {
  clickSwitch();
  await flush();
  const opened1 = dialog.open === true;
  cancelBtn._emit("click", { type: "click", target: cancelBtn }, false);
  await flush();
  const afterCancel = {
    submitted,
    checked: sw.getAttribute("aria-checked"),
    text: stateEl.textContent,
  };

  clickSwitch();
  await flush();
  const opened2 = dialog.open === true;
  const whileOpen = {
    checked: sw.getAttribute("aria-checked"),
    text: stateEl.textContent,
  };
  okBtn._emit("click", { type: "click", target: okBtn }, false);
  await flush();
  const afterOk = {
    submitted,
    checked: sw.getAttribute("aria-checked"),
    text: stateEl.textContent,
  };

  const ok = (
    opened1
    && afterCancel.submitted === 0
    && afterCancel.checked === "true"
    && afterCancel.text === "已开启"
    && opened2
    && whileOpen.checked === "true"
    && whileOpen.text === "已开启"
    && afterOk.submitted === 1
    && afterOk.checked === "false"
    && afterOk.text === "已关闭"
  );
  process.stdout.write(JSON.stringify({ ok, opened1, afterCancel, opened2, whileOpen, afterOk }));
  process.exit(ok ? 0 : 1);
})();
"""
    res = subprocess.run(
        [node, "-e", runner, json.dumps([dialog_js, switch_js])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    return res.returncode == 0


def run():
    out = {}
    hits = _native_dialog_hits()
    out["panel 模板与静态脚本不再调用原生 confirm 或 alert"] = not hits

    client = panel_app.app.test_client()

    platform_account.set_enabled(False)
    settings_off = client.get("/settings").get_data(as_text=True)
    platform_account.set_enabled(True)
    settings_on = client.get("/settings").get_data(as_text=True)
    platform_account.set_enabled(False)

    out["base 模板输出全局 evo-dialog 容器并绑定无障碍属性与封装接口"] = (
        'id="evo-dialog"' in settings_off
        and 'aria-labelledby="evo-dialog-title"' in settings_off
        and 'aria-describedby="evo-dialog-desc"' in settings_off
        and "window.evoConfirm" in settings_off
        and "window.evoAlert" in settings_off
    )

    off_block = settings_off.split('id="platform-account"', 1)[1].split("</div>\n      <div class=\"setting danger-zone\"", 1)[0]
    on_block = settings_on.split('id="platform-account"', 1)[1].split("</div>\n      <div class=\"setting danger-zone\"", 1)[0]
    out["设置页平台账号自动识别仅在关闭提交时触发危险二次确认"] = (
        "data-evo-confirm=" not in off_block
        and "data-evo-confirm=" in on_block
        and 'data-evo-confirm-danger="1"' in on_block
    )

    out["设置页平台账号自动识别关闭确认取消后仍显示已开启且确认后切为已关闭"] = _verify_settings_switch_cancel(settings_on)

    watch_html = (ROOT / "panel" / "templates" / "recordings_watch.html").read_text(encoding="utf-8")
    del_block = watch_html.split('getElementById("rec-delete")', 1)[1]
    out["录像播放页删除确认后先释放 video 再提交表单"] = (
        "window.evoConfirm" in del_block
        and del_block.index("window.evoConfirm") < del_block.index("releaseVideo()") < del_block.index("del.submit()")
    )

    apex_js = (ROOT / "panel" / "static" / "tools_apex_settings.js").read_text(encoding="utf-8")
    clear_block = apex_js.split("async clear()", 1)[1].split("displayPlan(", 1)[0] if "async clear()" in apex_js else ""
    out["Apex 配置工具清空表单在存在已填内容时先经 evoConfirm 确认"] = (
        bool(clear_block)
        and "window.evoConfirm" in clear_block
        and "danger: true" in clear_block
    )

    return out


def main() -> bool:
    return report(run())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
