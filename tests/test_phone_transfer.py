"""设置页扫码传战绩：校验同一份 CSV、一次性凭证、取消和超时。

弹窗 panel/static/phone_transfer.js、panel/templates/_phone_transfer.html 调的就是这里测的接口。
"""

import base64
from contextlib import closing
from hashlib import sha256
import http.client
import ipaddress
import json
import shutil
import ssl
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from time import sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

import fake_game  # noqa: F401  添加 code/ 到搜索路径
import panel_app
import panel_data
import phone_transfer
import qr
import storage

ROOT = Path(__file__).resolve().parent.parent
PHONE_TRANSFER_JS = ROOT / "panel" / "static" / "phone_transfer.js"
PHONE_TRANSFER_HTML = ROOT / "panel" / "templates" / "_phone_transfer.html"


def _run_phone_transfer_js(scenario_js):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node 未安装")
    source = PHONE_TRANSFER_JS.read_text(encoding="utf-8")
    harness = r"""
const { runInNewContext } = require("node:vm");
const [scriptSource, scenarioSource] = JSON.parse(process.argv[1]);
const realSetTimeout = setTimeout;

function makeHeaders(map = {}) {
  const lower = new Map(Object.entries(map).map(([k, v]) => [k.toLowerCase(), String(v)]));
  return { get(name) { return lower.has(name.toLowerCase()) ? lower.get(name.toLowerCase()) : null; } };
}

function makeResponse(status, body, contentType = "application/json; charset=utf-8") {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: makeHeaders({ "content-type": contentType }),
    async json() {
      if (typeof body === "string") return JSON.parse(body);
      return body;
    },
    async text() {
      return typeof body === "string" ? body : JSON.stringify(body);
    },
  };
}

class FakeOption {
  constructor(text, value) {
    this.text = text;
    this.value = value;
  }
}

function createEnv(fetchImpl) {
  let now = 1_700_000_000_000;
  let nextTimerId = 1;
  const timers = new Map();
  let uuidSeq = 0;
  const beacons = [];
  const listeners = new Map();

  function makeEl(id = "") {
    const elListeners = new Map();
    const attrs = new Map();
    const el = {
      id,
      hidden: false,
      disabled: false,
      textContent: "",
      dataset: {},
      open: false,
      addEventListener(type, fn) {
        if (!elListeners.has(type)) elListeners.set(type, []);
        elListeners.get(type).push(fn);
      },
      _emit(type, event) {
        for (const fn of (elListeners.get(type) || []).slice()) fn.call(el, event);
      },
      removeAttribute(name) {
        attrs.delete(name);
        if (name === "src") el.src = "";
      },
      setAttribute(name, val) {
        attrs.set(name, String(val));
      },
      getAttribute(name) {
        return attrs.has(name) ? attrs.get(name) : null;
      },
      querySelector() { return null; },
    };
    return el;
  }

  const dialog = makeEl("phone-transfer-dialog");
  dialog.dataset = { url: "/settings/phone-transfer", token: "tok-1" };
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => {
    if (!dialog.open) return;
    dialog.open = false;
    dialog._emit("close", { type: "close", target: dialog });
  };

  const openBtn = makeEl("phone-transfer-open");
  const statusEl = makeEl("phone-transfer-status");
  const imageEl = makeEl("phone-transfer-img");
  imageEl.src = "";
  const qrEl = makeEl("phone-transfer-qr");
  qrEl.hidden = true;
  qrEl.querySelector = (sel) => (sel === "img" ? imageEl : null);
  const retryBtn = makeEl("phone-transfer-retry");
  retryBtn.hidden = true;
  const adapterEl = makeEl("phone-transfer-adapter");
  adapterEl.hidden = true;
  const ipEl = makeEl("phone-transfer-ip");
  ipEl.options = [];
  ipEl._value = "";
  Object.defineProperty(ipEl, "value", {
    get() { return ipEl._value; },
    set(v) {
      const s = String(v);
      if (s === "" || ipEl.options.some((o) => o.value === s)) ipEl._value = s;
    },
  });
  ipEl.replaceChildren = (...opts) => {
    ipEl.options = opts;
    ipEl._value = opts.length > 0 ? opts[0].value : "";
  };

  const byId = {
    "phone-transfer-dialog": dialog,
    "phone-transfer-open": openBtn,
    "phone-transfer-status": statusEl,
    "phone-transfer-qr": qrEl,
    "phone-transfer-retry": retryBtn,
    "phone-transfer-adapter": adapterEl,
    "phone-transfer-ip": ipEl,
  };

  const win = {
    __evoPageSignal: undefined,
    __evoPageCleanup: [],
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
  };

  const FakeDate = { now: () => now };
  const ctx = {
    document: { getElementById: (id) => byId[id] || null },
    window: win,
    navigator: {
      sendBeacon(url, body) {
        beacons.push({ url, params: Object.fromEntries(body.entries()) });
        return true;
      },
    },
    crypto: {
      randomUUID() {
        uuidSeq += 1;
        return `00000000-0000-4000-8000-${String(uuidSeq).padStart(12, "0")}`;
      },
    },
    URLSearchParams,
    Option: FakeOption,
    Date: FakeDate,
    fetch: (url, opts) => fetchImpl(url, Object.fromEntries(opts.body.entries())),
    setTimeout(fn, delay) {
      const id = nextTimerId++;
      timers.set(id, { fn, at: now + (delay || 0) });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
  };
  runInNewContext(scriptSource, ctx);

  const flush = () => new Promise((r) => realSetTimeout(r, 0));

  const advance = async (ms) => {
    now += ms;
    const due = [...timers.entries()].filter(([, t]) => t.at <= now);
    for (const [id, t] of due) {
      timers.delete(id);
      t.fn();
    }
    await flush();
  };

  return {
    dialog, openBtn, statusEl, qrEl, imageEl, retryBtn, adapterEl, ipEl,
    beacons, timers, flush, advance,
    setNow(ms) { now += ms; },
  };
}

(async () => {
  const fn = new Function("createEnv", "makeResponse", "return (async () => {" + scenarioSource + "})();");
  const result = await fn(createEnv, makeResponse);
  process.stdout.write(JSON.stringify(result));
})().catch((err) => {
  process.stderr.write(String(err && err.stack ? err.stack : err));
  process.exit(1);
});
"""
    res = subprocess.run(
        [node, "-e", harness, json.dumps([source, scenario_js])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    if res.returncode != 0:
        raise AssertionError(f"node:vm 执行失败 (code={res.returncode}): {res.stderr or res.stdout}")
    return json.loads(res.stdout)


class PhoneTransferTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        path = Path(folder) / "evo.db"
        with closing(storage.connect(path)) as conn:
            storage.insert_match(conn, {"started_at": "2026-12-01 12:00:00",
                                        "player_name": "扫码玩家", "kills": 0})
        self.enterContext(patch.dict(panel_app.app.config, DB=path))
        self.enterContext(patch.object(phone_transfer, "interfaces",
                                       return_value={"127.0.0.1": ("测试", ipaddress.IPv4Network("127.0.0.0/8"))}))
        self.enterContext(patch.object(panel_data, "_phone_session", None))
        self.client = panel_app.app.test_client()
        self.session = str(uuid4())
        self.addCleanup(self.post, "cancel")

    def post(self, action, **fields):
        return self.client.post("/settings/phone-transfer", data={
            "action": action, "session": self.session, "token": panel_app.app.config["TOKEN"], **fields
        })

    def start(self):
        reply = self.post("start")
        self.assertEqual(reply.status_code, 200)
        transfer = panel_data._phone_session[1]
        image = reply.get_json()["image"]
        self.assertEqual(base64.b64decode(image.split(",", 1)[1]), qr.svg(transfer.code).encode())
        return transfer

    def fetch(self, transfer, authorized=True):
        _, _, host, port, fingerprint, token = transfer.code.split(":")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with closing(http.client.HTTPSConnection(host, int(port), context=context, timeout=3)) as connection:
            connection.connect()
            self.assertEqual(sha256(connection.sock.getpeercert(binary_form=True)).hexdigest(), fingerprint)
            headers = {"Authorization": "Bearer " + token} if authorized else {}
            connection.request("GET", "/records.csv", headers=headers)
            response = connection.getresponse()
            return response.status, response.read()

    def assert_closed(self, transfer):
        for _ in range(30):
            if transfer.server.socket.fileno() == -1:
                break
            sleep(.05)
        self.assertEqual(transfer.server.socket.fileno(), -1)
        self.assertFalse(transfer.payload)

    def test_same_csv_and_single_use(self):
        self.assertEqual(self.post("start", token="invalid").status_code, 403)
        transfer = self.start()
        self.assertEqual(self.fetch(transfer, authorized=False)[0], 404)
        self.assertEqual(self.post("state").get_json()["state"], "waiting")
        manual = self.client.get("/export.csv").data
        self.assertEqual(self.fetch(transfer), (200, manual))
        self.assertEqual(self.post("state").get_json()["state"], "sent")
        self.assert_closed(transfer)

    def test_cancel_and_expire(self):
        transfer = self.start()
        self.assertEqual(self.post("cancel").get_json()["state"], "cancelled")
        self.assert_closed(transfer)
        transfer = phone_transfer.Transfer("127.0.0.1", ipaddress.IPv4Network("127.0.0.0/8"), b"csv", ttl=.1)
        self.assert_closed(transfer)
        self.assertEqual(transfer.state(), "expired")

    def test_frontend_countdown_retry_and_chinese_errors(self):
        scenario = r"""
        let statePlan = [
          () => makeResponse(200, { state: "waiting" }),
          () => makeResponse(200, { state: "waiting" }),
          () => makeResponse(200, { state: "waiting" }),
          () => Promise.reject(new TypeError("Failed to fetch")),
          () => makeResponse(502, "<html>502 Bad Gateway</html>", "text/html"),
          () => makeResponse(200, { state: "waiting" }),
          () => Promise.reject(new TypeError("Failed to fetch")),
          () => Promise.reject(new TypeError("Failed to fetch")),
          () => Promise.reject(new TypeError("Failed to fetch")),
        ];
        let startPlan = [
          () => makeResponse(200, { image: "data:image/svg+xml;base64,QR1", seconds: 180 }),
          () => makeResponse(200, { image: "data:image/svg+xml;base64,QR2", seconds: 3 }),
          () => Promise.reject(new TypeError("Failed to fetch")),
          () => makeResponse(502, "<html>Bad Gateway</html>", "text/html"),
          () => makeResponse(500, { error: "Internal Server Error" }),
          () => makeResponse(409, { error: "这台电脑还没有可传输的战绩。" }),
        ];

        const env = createEnv(async (_url, params) => {
          if (params.action === "interfaces") {
            return makeResponse(200, { interfaces: [{ ip: "192.168.1.10", name: "WLAN" }] });
          }
          if (params.action === "start") {
            return startPlan.shift()();
          }
          if (params.action === "state") {
            return statePlan.shift()();
          }
          return makeResponse(200, { state: "cancelled" });
        });

        env.openBtn.onclick();
        await env.flush();
        const statusT0 = env.statusEl.textContent;

        await env.advance(1000);
        const statusT1 = env.statusEl.textContent;

        await env.advance(124000);
        const statusT125 = env.statusEl.textContent;

        // 第 1 次与第 2 次轮询抖动应保留二维码并提示重连
        await env.advance(1000);
        const fail1 = { qrHidden: env.qrEl.hidden, status: env.statusEl.textContent, timers: env.timers.size };
        await env.advance(1000);
        const fail2 = { qrHidden: env.qrEl.hidden, status: env.statusEl.textContent, timers: env.timers.size };

        // 第 3 次成功应恢复正常倒计时并清零失败计数
        await env.advance(1000);
        const recovered = { qrHidden: env.qrEl.hidden, status: env.statusEl.textContent };

        // 恢复后再失败 1 次不应立即终止 连续失败满 3 次才销毁二维码
        await env.advance(1000);
        const failAfterRecover1 = { qrHidden: env.qrEl.hidden, retryHidden: env.retryBtn.hidden };
        await env.advance(1000);
        const failAfterRecover2 = { qrHidden: env.qrEl.hidden, retryHidden: env.retryBtn.hidden };
        await env.advance(1000);
        const failAfterRecover3 = {
          qrHidden: env.qrEl.hidden,
          retryHidden: env.retryBtn.hidden,
          src: env.imageEl.src,
          status: env.statusEl.textContent,
        };

        // 抖动期间已超期 即使未满 3 次失败也应直接按二维码失效收口
        statePlan = [
          () => makeResponse(200, { state: "waiting" }),
          () => Promise.reject(new TypeError("Failed to fetch")),
        ];
        env.retryBtn.onclick();
        await env.flush();
        await env.advance(4000);
        const expiredOnJitter = {
          qrHidden: env.qrEl.hidden,
          retryHidden: env.retryBtn.hidden,
          status: env.statusEl.textContent,
        };

        // start 阶段的各类异常均应输出中文提示且保留后端中文 error
        env.retryBtn.onclick();
        await env.flush();
        const errFetch = env.statusEl.textContent;

        env.retryBtn.onclick();
        await env.flush();
        const errHtml = env.statusEl.textContent;

        env.retryBtn.onclick();
        await env.flush();
        const errEnglishJson = env.statusEl.textContent;

        env.retryBtn.onclick();
        await env.flush();
        const errChineseJson = env.statusEl.textContent;

        return {
          statusT0, statusT1, statusT125,
          fail1, fail2, recovered,
          failAfterRecover1, failAfterRecover2, failAfterRecover3,
          expiredOnJitter,
          errFetch, errHtml, errEnglishJson, errChineseJson,
        };
        """
        data = _run_phone_transfer_js(scenario)
        self.assertIn("3 分 00 秒", data["statusT0"])
        self.assertIn("2 分 59 秒", data["statusT1"])
        self.assertIn("55 秒", data["statusT125"])
        self.assertFalse(data["fail1"]["qrHidden"])
        self.assertIn("54 秒", data["fail1"]["status"])
        self.assertEqual(data["fail1"]["timers"], 1)
        self.assertFalse(data["fail2"]["qrHidden"])
        self.assertIn("53 秒", data["fail2"]["status"])
        self.assertFalse(data["recovered"]["qrHidden"])
        self.assertIn("等待手机扫码", data["recovered"]["status"])
        self.assertIn("52 秒", data["recovered"]["status"])
        self.assertFalse(data["failAfterRecover1"]["qrHidden"])
        self.assertFalse(data["failAfterRecover2"]["qrHidden"])
        self.assertTrue(data["failAfterRecover3"]["qrHidden"])
        self.assertFalse(data["failAfterRecover3"]["retryHidden"])
        self.assertEqual(data["failAfterRecover3"]["src"], "")
        self.assertIn("连接中断", data["failAfterRecover3"]["status"])
        self.assertTrue(data["expiredOnJitter"]["qrHidden"])
        self.assertFalse(data["expiredOnJitter"]["retryHidden"])
        self.assertIn("二维码已失效", data["expiredOnJitter"]["status"])
        for msg in (data["errFetch"], data["errHtml"], data["errEnglishJson"]):
            self.assertNotIn("Failed to fetch", msg)
            self.assertNotIn("Unexpected token", msg)
            self.assertNotIn("Internal Server Error", msg)
            self.assertRegex(msg, r"[\u4e00-\u9fff]")
        self.assertEqual(data["errChineseJson"], "这台电脑还没有可传输的战绩。")

    def test_frontend_retry_refreshes_adapters_and_backdrop_cancel(self):
        html = PHONE_TRANSFER_HTML.read_text(encoding="utf-8")
        self.assertIn('aria-describedby="phone-transfer-desc"', html)
        self.assertIn('id="phone-transfer-desc"', html)

        scenario = r"""
        const calls = [];
        const interfacePlans = [
          [{ ip: "10.0.0.2", name: "VPN" }, { ip: "192.168.1.20", name: "WLAN" }],
          [{ ip: "10.0.0.3", name: "以太网" }, { ip: "192.168.1.20", name: "WLAN" }],
          [{ ip: "192.168.2.5", name: "热点" }],
        ];
        let holdStart = false;
        let resolveHeldStart = null;

        const env = createEnv(async (_url, params) => {
          calls.push({ action: params.action, ip: params.ip, session: params.session });
          if (params.action === "interfaces") {
            return makeResponse(200, { interfaces: interfacePlans.shift() || [] });
          }
          if (params.action === "start") {
            if (holdStart) {
              return new Promise((resolve) => {
                resolveHeldStart = () => resolve(makeResponse(200, { image: "data:image/svg+xml;base64,STALE", seconds: 180 }));
              });
            }
            return makeResponse(200, { image: "data:image/svg+xml;base64,QR", seconds: 180 });
          }
          return makeResponse(200, { state: "waiting" });
        });

        env.openBtn.onclick();
        await env.flush();
        env.ipEl.value = "192.168.1.20";

        // 下拉框非空时点击重新生成仍应刷新网卡并保留仍在线的选中 IP
        env.retryBtn.onclick();
        await env.flush();
        const afterKeepIp = {
          ip: env.ipEl.value,
          adapterHidden: env.adapterEl.hidden,
          options: env.ipEl.options.map((o) => o.value),
        };

        // 原选中 IP 下线时应自动回退到新列表首项
        env.retryBtn.onclick();
        await env.flush();
        const afterFallbackIp = {
          ip: env.ipEl.value,
          adapterHidden: env.adapterEl.hidden,
          options: env.ipEl.options.map((o) => o.value),
        };

        // 点击弹窗内部不关闭 点击背景遮罩关闭并发送 cancel 信标且清定时器
        const beaconsBeforeClick = env.beacons.length;
        env.dialog._emit("click", { type: "click", target: env.qrEl });
        const openAfterInnerClick = env.dialog.open;
        env.dialog._emit("click", { type: "click", target: env.dialog });
        const afterBackdrop = {
          open: env.dialog.open,
          timers: env.timers.size,
          newBeacons: env.beacons.slice(beaconsBeforeClick).map((b) => b.params.action),
        };

        // 异步 start 未返回前点击遮罩关闭 旧响应不得回写二维码且补发 cancel
        holdStart = true;
        env.openBtn.onclick();
        await env.flush();
        const beaconsBeforeStaleClose = env.beacons.length;
        env.dialog._emit("click", { type: "click", target: env.dialog });
        resolveHeldStart();
        await env.flush();
        const afterStaleResolve = {
          qrHidden: env.qrEl.hidden,
          timers: env.timers.size,
          newBeacons: env.beacons.slice(beaconsBeforeStaleClose).map((b) => b.params.action),
        };

        return {
          interfaceCallCount: calls.filter((c) => c.action === "interfaces").length,
          startIps: calls.filter((c) => c.action === "start").map((c) => c.ip),
          afterKeepIp,
          afterFallbackIp,
          openAfterInnerClick,
          afterBackdrop,
          afterStaleResolve,
        };
        """
        data = _run_phone_transfer_js(scenario)
        self.assertEqual(data["interfaceCallCount"], 4)
        self.assertEqual(data["afterKeepIp"]["ip"], "192.168.1.20")
        self.assertFalse(data["afterKeepIp"]["adapterHidden"])
        self.assertEqual(data["afterKeepIp"]["options"], ["10.0.0.3", "192.168.1.20"])
        self.assertEqual(data["afterFallbackIp"]["ip"], "192.168.2.5")
        self.assertTrue(data["afterFallbackIp"]["adapterHidden"])
        self.assertEqual(data["startIps"][:3], ["10.0.0.2", "192.168.1.20", "192.168.2.5"])
        self.assertTrue(data["openAfterInnerClick"])
        self.assertFalse(data["afterBackdrop"]["open"])
        self.assertEqual(data["afterBackdrop"]["timers"], 0)
        self.assertEqual(data["afterBackdrop"]["newBeacons"], ["cancel"])
        self.assertTrue(data["afterStaleResolve"]["qrHidden"])
        self.assertEqual(data["afterStaleResolve"]["timers"], 0)
        self.assertEqual(data["afterStaleResolve"]["newBeacons"], ["cancel", "cancel"])


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PhoneTransferTest)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
