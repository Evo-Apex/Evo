// node --test tests/test_recording_duo.js 无需浏览器或真实录像
const test = require("node:test");
const assert = require("node:assert/strict");
const {
  reviewWindow, createPlayer, lockOffset, alignPayload,
  createThrottle, stepFrame, cycleFocusMode, clusterWaves
} = require("../panel/static/recording_duo.js");
const { diagnosticForCode, canConfirmClip, formatRemaining, isValidInvite } = require("../panel/static/recording_duo_vlan.js");

test("按 A 的选段取两路交集，不放宽 30 秒下限", () => {
  assert.deepEqual(reviewWindow(100, 60, 10, 90, 20), { a: 20, b: 0, duration: 60 });
  assert.deepEqual(reviewWindow(100, 60, 10, 90, -20), { a: 10, b: 30, duration: 30 });
  assert.deepEqual(reviewWindow(30, 30, 0, 30, 0), { a: 0, b: 0, duration: 30 });
  assert.equal(reviewWindow(32.3, 32.3, 2.3, 30, 0).duration, 30);
  assert.equal(reviewWindow(32.3, 32.299, 2.3, 30, 0), null);
  assert.equal(reviewWindow(120, 49.9, 0.1, 60, -19.8).duration, 30);
  assert.equal(reviewWindow(120, 49.899999, 0.1, 60, -19.8), null);
  for (const args of [[90, 30, 0, 30, 0.01], [90, 30, 0, 30, -0.01], [90, 29.99, 0, 30, 0],
    [600, 600, 0, 300.01, 0], [120, 120, -1, 30, 0], [120, 120, 91, 30, 0], [90, 90, 0, 30, NaN]]) {
    assert.equal(reviewWindow(...args), null);
  }
});

test("允许 90 秒以上至 5 分钟的选段，按真实共同区间截短", () => {
  assert.equal(reviewWindow(120, 120, 0, 91, 0).duration, 91);
  assert.deepEqual(reviewWindow(365, 340, 65, 300, 25), { a: 65, b: 40, duration: 300 });
  assert.equal(reviewWindow(365, 340, 65, 300, 0).duration, 275);
  assert.equal(reviewWindow(365, 340, 0, 300, 270.01), null);
  assert.equal(reviewWindow(600, 600, 0, 301, 0), null);
});

test("lockOffset 与 alignPayload 符合契约", () => {
  assert.equal(lockOffset(42.5, 30.25), 12.25);
  assert.equal(lockOffset(10, 17.4123456), -7.412346);
  assert.equal(lockOffset(NaN, 10), null);
  assert.equal(lockOffset(10, Infinity), null);
  assert.deepEqual(
    alignPayload({ id: "A", hasMeta: true }, { id: "B", hasMeta: true }, 5, 60, 12, 8, 4),
    { a: "A", b: "B", start: 5, length: 60 }
  );
  assert.deepEqual(
    alignPayload({ id: "A", hasMeta: true }, { id: "ext:e1", hasMeta: false }, 5, 60, 50, 38, 0),
    { a: "A", b: "ext:e1", start: 5, length: 60, anchor: 12 }
  );
  assert.deepEqual(
    alignPayload({ id: "ext:e1", hasMeta: false }, { id: "B", hasMeta: true }, 5, 60, NaN, 10, 4.2),
    { a: "ext:e1", b: "B", start: 5, length: 60, anchor: 4.2 }
  );
  assert.deepEqual(
    alignPayload({ id: "ext:e1", hasMeta: false }, { id: "B", hasMeta: true }, 5, 60, NaN, NaN, NaN),
    { a: "ext:e1", b: "B", start: 5, length: 60, anchor: 0 }
  );
});

class Media extends EventTarget {
  currentTime = 0;
  readyState = 4;
  paused = true;
  pause() { this.paused = true; }
  play() { this.paused = false; return Promise.resolve(); }
}

test("同步定位、漂移校正、共同等待、等待时暂停、片尾与退出", t => {
  let tick, state;
  global.requestAnimationFrame = fn => { tick = fn; return 1; };
  global.cancelAnimationFrame = () => { tick = null; };
  const a = new Media(), b = new Media();
  const player = createPlayer(a, b, s => { state = s; }, assert.fail);
  t.after(() => {
    player.destroy();
    delete global.requestAnimationFrame;
    delete global.cancelAnimationFrame;
  });
  player.setWindow({ a: 20, b: 3, duration: 40 });
  player.command({ rate: 9, pos: 10 });
  player.command({ pos: NaN });
  assert.deepEqual([state.pos, state.rate], [0, 1]);
  player.command({ pos: 8, rate: 1.5 });
  assert.deepEqual([a.currentTime, b.currentTime, a.paused, b.paused], [28, 11, true, true]);
  player.setWindow(null);
  player.setWindow({ a: 20, b: 21, duration: 40 });
  assert.deepEqual([a.currentTime, b.currentTime, state.pos], [28, 29, 8]);
  player.setWindow({ a: 10, b: 11, duration: 40 }, 10);
  assert.deepEqual([a.currentTime, b.currentTime, state.pos], [10, 11, 0]);
  player.setWindow({ a: 20, b: 3, duration: 40 }, 28);
  player.command({ playing: true });
  assert.equal(a.playbackRate, 1.5);
  b.currentTime -= 0.04;
  tick();
  assert.ok(b.playbackRate > 1.5);
  b.currentTime -= 0.3;
  tick();
  assert.equal(b.currentTime, 11);
  b.readyState = 2;
  b.dispatchEvent(new Event("waiting"));
  assert.ok(state.waiting && a.paused && b.paused);
  player.command({ pos: 15 });
  b.readyState = 4;
  b.dispatchEvent(new Event("canplay"));
  assert.ok(!state.waiting && !a.paused && !b.paused);
  assert.equal(b.currentTime, 18);
  a.readyState = 2;
  tick();
  player.command({ playing: false });
  a.readyState = 4;
  a.dispatchEvent(new Event("canplay"));
  assert.ok(a.paused && b.paused && !tick);
  player.command({ playing: true });
  a.currentTime = 60.02;
  tick();
  assert.deepEqual([a.currentTime, b.currentTime, state.pos, state.playing], [60, 43, 40, false]);
  player.setWindow(null);
  player.command({ playing: true });
  assert.ok(!tick && a.paused && b.paused);
  player.setWindow({ a: 0, b: 0, duration: 30 });
  player.command({ playing: true });
  player.destroy();
  b.dispatchEvent(new Event("canplay"));
  assert.ok(!tick && a.paused && b.paused);
});

function makeClassList() {
  const set = new Set();
  return {
    add(c) { set.add(c); },
    remove(c) { set.delete(c); },
    contains(c) { return set.has(c); },
    toggle(c, force) {
      if (force === undefined) {
        if (set.has(c)) set.delete(c); else set.add(c);
      } else if (force) set.add(c); else set.delete(c);
    }
  };
}

function makeNode(id = "") {
  const attrs = new Map();
  return {
    id,
    children: [],
    dataset: {},
    style: {},
    classList: makeClassList(),
    hidden: false,
    disabled: false,
    textContent: "",
    title: "",
    value: "",
    open: false,
    append(child) { this.children.push(child); },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k); },
    addEventListener() {},
    closest() { return null; },
    contains() { return true; },
    close() { this.open = false; },
    showModal() { this.open = true; },
    focus() {},
    get valueAsNumber() { return this.value === "" ? NaN : Number(this.value); },
    querySelectorAll() { return []; }
  };
}

function setupPage({ cards = [], preselectA = "" } = {}) {
  const vm = require("node:vm");
  const fs = require("node:fs");
  const nodes = {}, requests = [];
  const media = [new Media(), new Media()];
  for (const v of media) {
    v.duration = 120;
    v.removeAttribute = v.load = () => {};
  }
  const step = { dataset: { duoStep: "0.1" } };
  const audioBtns = ["mute", "a", "b"].map(mode => Object.assign(makeNode(), { dataset: { duoAudio: mode } }));
  const cardNodes = cards.map(c => Object.assign(makeNode(), {
    dataset: {
      id: c.id,
      url: c.url || c.id,
      title: c.title || c.id,
      subtitle: c.subtitle || "",
      clock: c.clock || "2:00.0",
      duration: String(c.duration || 120),
      events: JSON.stringify(c.events || []),
      search: (c.title || c.id).toLowerCase()
    }
  }));
  const get = id => {
    if (!nodes[id]) {
      if (id === "video-a") return (nodes[id] = media[0]);
      if (id === "video-b") return (nodes[id] = media[1]);
      const n = makeNode("duo-" + id);
      if (id === "page") {
        n.dataset = {
          token: "tok",
          preselectA,
          pickUrl: "/tools/duo-review/pick",
          releaseUrl: "/tools/duo-review/release"
        };
        n.querySelectorAll = selector => selector === "[data-duo-step]" ? [step] : [];
      } else if (id === "picker-grid") {
        n.querySelectorAll = selector => selector === ".duo-pick-card" ? cardNodes : [];
      } else if (id === "audio-seg") {
        n.querySelectorAll = selector => selector === "[data-duo-audio]" ? audioBtns : [];
      } else if (id === "align") {
        n.dataset = { url: "/recordings/duo/align", token: "tok" };
      } else if (id === "match") {
        n.dataset = { url: "/recordings/duo/match" };
      }
      nodes[id] = n;
    }
    return nodes[id];
  };
  const document = Object.assign(new EventTarget(), {
    body: makeNode("body"),
    createElement: () => makeNode(),
    getElementById: id => get(id.slice(4)),
    fullscreenEnabled: true
  });
  const window = Object.assign(new EventTarget(), { __evoPageCleanup: [] });
  const URLMock = { createObjectURL: () => "blob:mock", revokeObjectURL() {} };
  vm.runInNewContext(fs.readFileSync(require.resolve("../panel/static/recording_duo.js"), "utf8"), {
    document, window, URL: URLMock, AbortController, AbortSignal, URLSearchParams, setTimeout, clearTimeout,
    requestAnimationFrame() {}, cancelAnimationFrame() {},
    fetch: (url, options) => new Promise(resolve => requests.push({ url, resolve, body: options.body }))
  });
  const flush = () => new Promise(resolve => setImmediate(resolve));
  const reply = async data => {
    requests.shift().resolve({ ok: true, json: async () => data });
    await flush();
  };
  const pickLib = (side, id) => {
    get(side ? "pick-lib-b" : "pick-lib-a").onclick();
    const card = cardNodes.find(c => c.dataset.id === id);
    assert.ok(card, "picker card missing: " + id);
    card.onclick();
  };
  const pickExt = async (side, payload) => {
    const p = get(side ? "pick-ext-b" : "pick-ext-a").onclick();
    const req = requests.pop();
    assert.equal(req.url, "/tools/duo-review/pick");
    req.resolve({ ok: true, json: async () => ({ ok: true, cancelled: false, ...payload }) });
    await p;
  };
  return { get, media, reply, requests, step, audioBtns, cardNodes, window, document, pickLib, pickExt, flush };
}

test("自动对齐保留精度，失效和失败都不覆盖手动偏移", async () => {
  const { get, media, reply, step, window, pickLib } = setupPage({
    cards: [{ id: "A", url: "A" }, { id: "B", url: "B" }, { id: "C", url: "C" }]
  });
  pickLib(0, "A");
  pickLib(1, "B");
  media[0].dispatchEvent(new Event("loadedmetadata"));
  get("start").value = 12;
  get("start").oninput();
  get("align").onclick();
  step.onclick();
  await reply({ offset: 3 });
  assert.equal(get("offset").value, 0.1);
  get("align").onclick();
  await reply({ offset: -7.412345, method: "画面" });
  assert.equal(get("offset").value, -7.412345);
  assert.ok(Math.abs(media[1].currentTime - 19.412345) < 1e-6);
  step.onclick();
  assert.equal(get("offset").value, -7.312345);
  for (const response of [{ error: "证据不足" }, { offset: 110 }]) {
    get("align").onclick();
    await reply(response);
    assert.equal(get("offset").value, -7.312345);
    assert.equal(get("transport").disabled, false);
  }
  get("align").onclick();
  pickLib(1, "C");
  media[0].dispatchEvent(new Event("loadedmetadata"));
  await reply({ offset: 1 });
  assert.equal(get("offset").value, 0);
  get("align").onclick();
  get("align").onclick();
  await reply({ offset: 1 });
  assert.equal(get("offset").value, 0);
  window.__evoPageCleanup[0]();
});

test("只选 A 即可查找，保留选段和原片偏移，失败后可手动播放", async () => {
  const { get, media, requests, reply, window, pickLib } = setupPage({
    cards: [{ id: "A", url: "A" }, { id: "b", url: "B" }]
  });
  const load = () => media[0].dispatchEvent(new Event("loadedmetadata"));
  const item = { id: "b", version: "vb", offset: -7.412345, method: "画面", a: 12, duration: 90 };
  const found = { state: "unique", version: "va", matches: [item] };
  pickLib(0, "A");
  load();
  assert.equal(get("controls").hidden, false);
  assert.equal(get("transport").hidden, true);
  assert.equal(get("match").disabled, false);
  get("start").value = 12;
  get("start").oninput();
  get("length").value = 90;
  get("length").oninput();
  for (const action of ["start", "length", "match"]) {
    get("match").onclick();
    assert.equal(requests[0].body.has("b"), false);
    if (action === "match") get("match").onclick();
    else get(action).oninput();
    await reply(found);
    assert.equal(get("meta-b").textContent, "未选择录像");
  }
  get("match").onclick();
  await reply(found);
  load();
  assert.equal(media[1].src, "B&version=vb");
  assert.deepEqual([+get("start").value, +get("length").value, +get("offset").value], [12, 90, -7.412345]);
  assert.ok(Math.abs(media[1].currentTime - 19.412345) < 1e-6);
  assert.equal(requests.length, 0);
  get("match").onclick();
  await reply({ state: "unconfirmed", matches: [] });
  get("play").onclick();
  assert.ok(!media[0].paused && !media[1].paused);
  get("play").onclick();
  get("align").onclick();
  await reply({ offset: 1.2, method: "画面" });
  assert.equal(get("offset").value, 1.2);
  window.__evoPageCleanup[0]();
});

test("多个或尚未查完的候选由用户选择，旧回复不能覆盖新的录像", async () => {
  const { get, media, reply, window, pickLib } = setupPage({
    cards: [{ id: "A", url: "A" }, { id: "B", url: "B" }, { id: "C", url: "C" },
      { id: "new-0", url: "new-0" }, { id: "new-1", url: "new-1" }]
  });
  const load = () => media[0].dispatchEvent(new Event("loadedmetadata"));
  pickLib(0, "A");
  load();
  const hits = ["B", "C"].map((id, i) => ({ id, offset: i + 1, version: id, a: 3, duration: 55 }));
  get("match").onclick();
  await reply({ state: "partial", matches: hits.slice(0, 1), total: 2, checked: 1 });
  assert.equal(get("meta-b").textContent, "未选择录像");
  assert.ok(get("result").textContent.includes("未完成"));
  get("match").onclick();
  await reply({ state: "multiple", matches: hits, version: "va" });
  assert.equal(get("meta-b").textContent, "未选择录像");
  get("matches").children.at(-1).onclick();
  load();
  assert.equal(media[1].src, "C&version=C");
  assert.equal(get("offset").value, 2);
  for (const side of [0, 1]) {
    get("match").onclick();
    pickLib(side, "new-" + side);
    load();
    await reply({ state: "unique", matches: hits.slice(0, 1) });
    assert.notEqual(media[1].src, "B&version=B");
  }
  get("match").onclick();
  window.__evoPageCleanup[0]();
  await reply({ state: "unique", matches: hits.slice(0, 1) });
  assert.equal(get("controls").hidden, true);
});

test("外部 MP4 切换锚点文案、按当前画面锁定、携带 anchor 并释放句柄", async () => {
  const { get, media, requests, reply, window, pickLib, pickExt } = setupPage({
    cards: [{ id: "A", url: "A" }]
  });
  pickLib(0, "A");
  await pickExt(1, {
    ext_id: "e1", name: "teammate.mp4", duration: 120, has_meta: false, is_pack: false,
    url: "/recordings/video?duo=1&ext=e1&t=tok"
  });
  media[0].dispatchEvent(new Event("loadedmetadata"));
  assert.equal(get("align").textContent, "智能对齐当前画面");

  media[0].currentTime = 50;
  media[1].currentTime = 38;
  get("lock-now").onclick();
  assert.equal(get("offset").value, 12);

  get("align").onclick();
  assert.equal(requests[0].body.get("b"), "ext:e1");
  assert.equal(requests[0].body.get("anchor"), "12");
  await reply({ offset: 11.5, method: "画面" });
  assert.equal(get("offset").value, 11.5);

  await pickExt(1, {
    ext_id: "e2", name: "teammate2.mp4", duration: 120, has_meta: false, is_pack: false,
    url: "/recordings/video?duo=1&ext=e2&t=tok"
  });
  assert.equal(requests.at(-1).url, "/tools/duo-review/release");
  assert.equal(requests.at(-1).body.get("ext_id"), "e1");
  assert.equal(requests.at(-1).body.get("token"), "tok");

  window.__evoPageCleanup[0]();
  assert.equal(requests.at(-1).url, "/tools/duo-review/release");
  assert.equal(requests.at(-1).body.get("ext_id"), "e2");
  assert.equal(requests.at(-1).body.get("token"), "tok");
});

test("独立拖动两路进度条和点击智能对齐保留各自帧位置", async () => {
  const { get, media, requests, reply, window, pickLib, pickExt } = setupPage({
    cards: [{ id: "A", url: "A" }]
  });
  pickLib(0, "A");
  await pickExt(1, {
    ext_id: "e1", name: "teammate.mp4", duration: 120, has_meta: false, is_pack: false,
    url: "/recordings/video?duo=1&ext=e1&t=tok"
  });
  media[0].dispatchEvent(new Event("loadedmetadata"));

  get("play").onclick();
  assert.ok(!media[0].paused && !media[1].paused);

  get("scrub-a").value = "50";
  get("scrub-a").oninput();
  assert.ok(media[0].paused && media[1].paused);
  assert.equal(media[0].currentTime, 50);
  assert.equal(Number(get("scrub-a").value), 50);

  get("scrub-b").value = "20";
  get("scrub-b").oninput();
  assert.equal(media[0].currentTime, 50);
  assert.equal(media[1].currentTime, 20);
  assert.equal(Number(get("scrub-a").value), 50);
  assert.equal(Number(get("scrub-b").value), 20);

  get("align").onclick();
  assert.equal(requests[0].body.get("anchor"), "30");
  assert.equal(media[0].currentTime, 50);
  assert.equal(media[1].currentTime, 20);

  await reply({ error: "cancelled" });
  get("lock-now").onclick();
  assert.equal(get("offset").value, 30);

  window.__evoPageCleanup[0]();
});

test("载入队友复盘包显示角标并保持一键自动对齐，切回非复盘包隐藏角标", async () => {
  const { get, media, window, pickLib, pickExt } = setupPage({
    cards: [{ id: "A", url: "A" }, { id: "B", url: "B" }]
  });
  pickLib(0, "A");
  await pickExt(1, {
    ext_id: "p1", name: "friend.zip", duration: 120, has_meta: true, is_pack: true,
    url: "/recordings/video?duo=1&ext=p1&t=tok"
  });
  media[0].dispatchEvent(new Event("loadedmetadata"));
  assert.equal(get("pack-badge-b").hidden, false);
  assert.equal(get("pack-badge-b").textContent, "已载入队友复盘包 · 支持一键精准对齐");
  assert.equal(get("align").textContent, "一键自动对齐");

  pickLib(1, "B");
  assert.equal(get("pack-badge-b").hidden, true);
  window.__evoPageCleanup[0]();
});

test("导入高版本复盘包时提示升级链接并拒绝外链 update_url", async () => {
  const { get, requests, window } = setupPage();
  const p1 = get("pick-ext-b").onclick();
  requests.pop().resolve({
    ok: false,
    json: async () => ({
      ok: false,
      upgrade: true,
      min_version: "0.9.5",
      error: "请升级到 0.9.5 以上版本。",
      update_url: "/settings#h-update"
    })
  });
  await p1;
  assert.equal(get("result").classList.contains("duo-result-upgrade"), true);
  const link = get("result").children.find(n => n.getAttribute("href") === "/settings#h-update");
  assert.ok(link);
  assert.equal(link.textContent, "前往「设置 → 更新」升级 Evo");
  window.__evoPageCleanup[0]();

  const evil = setupPage();
  const p2 = evil.get("pick-ext-b").onclick();
  evil.requests.pop().resolve({
    ok: false,
    json: async () => ({
      ok: false,
      upgrade: true,
      min_version: "0.9.5",
      error: "请升级到 0.9.5 以上版本。",
      update_url: "https://evil.test/steal"
    })
  });
  await p2;
  assert.equal(evil.get("result").classList.contains("duo-result-upgrade"), true);
  assert.equal(evil.get("result").children.some(n => n.getAttribute("href")), false);
  evil.window.__evoPageCleanup[0]();
});

test("双轨战况事件时间轴、交火波次聚类、大屏聚焦、逐帧步进与 180ms 滑块节流", async () => {
  // 纯函数校验
  assert.equal(stepFrame(10, 1, 60, 30), +(10 + 1 / 30).toFixed(6));
  assert.equal(stepFrame(0, -1, 60, 30), 0);
  assert.equal(stepFrame(60, 1, 60, 30), 60);
  assert.equal(cycleFocusMode("split"), "focus-a");
  assert.equal(cycleFocusMode("focus-a"), "focus-b");
  assert.equal(cycleFocusMode("focus-b"), "split");

  const waves = clusterWaves(
    [{ t: 20, kind: "knocked" }, { t: 24, kind: "kill" }, { t: 90, kind: "champion" }],
    [{ t: 18, kind: "knock" }, { t: 150, kind: "kill" }],
    200,
    2,
    5
  );
  assert.ok(waves.length >= 2 && waves.length <= 5);
  assert.equal(waves[0].summary.includes("倒地"), true);

  // createThrottle 180ms 节流合并连续拖动
  const calls = [];
  const throttled = createThrottle(v => calls.push(v), 60);
  throttled(1);
  throttled(2);
  throttled(3);
  assert.deepEqual(calls, [1]);
  await new Promise(r => setTimeout(r, 90));
  assert.deepEqual(calls, [1, 3]);
  throttled.cancel();

  // 页面级双轨事件渲染、点击跳转、Tab 聚焦与 ,/. 逐帧步进
  const { get, media, window, document, pickLib } = setupPage({
    cards: [
      { id: "A", url: "A", events: [{ t: 12.5, kind: "knocked" }, { t: 25, kind: "kill" }] },
      { id: "B", url: "B", events: [{ t: 15, kind: "knock" }, { t: 40, kind: "champion" }] }
    ]
  });
  pickLib(0, "A");
  pickLib(1, "B");
  media[0].dispatchEvent(new Event("loadedmetadata"));

  assert.equal(get("track-a").children.length, 2);
  assert.equal(get("track-b").children.length, 2);
  assert.equal(get("waves").hidden, false);

  // 点击 A 视角倒地事件点直跳 12.5s
  get("track-a").children[0].onclick();
  assert.equal(media[0].currentTime, 12.5);

  // Tab 键切换 80:20 主副聚焦大屏
  const mkKey = key => {
    const ev = new Event("keydown");
    Object.defineProperty(ev, "target", { value: document.body });
    ev.key = key;
    ev.preventDefault = () => { ev._prevented = true; };
    return ev;
  };
  document.dispatchEvent(mkKey("Tab"));
  assert.equal(get("page").classList.contains("duo-focus-a"), true);
  document.dispatchEvent(mkKey("Tab"));
  assert.equal(get("page").classList.contains("duo-focus-b"), true);
  document.dispatchEvent(mkKey("Tab"));
  assert.equal(get("page").classList.contains("duo-focus-a"), false);
  assert.equal(get("page").classList.contains("duo-focus-b"), false);

  // 暂停状态下 , / . 逐帧步进与 J / L +-1s
  const before = media[0].currentTime;
  document.dispatchEvent(mkKey("."));
  assert.ok(Math.abs(media[0].currentTime - (before + 1 / 30)) < 1e-4);
  document.dispatchEvent(mkKey(","));
  assert.ok(Math.abs(media[0].currentTime - before) < 1e-4);
  document.dispatchEvent(mkKey("l"));
  assert.ok(Math.abs(media[0].currentTime - (before + 1)) < 1e-4);
  document.dispatchEvent(mkKey("j"));
  assert.ok(Math.abs(media[0].currentTime - before) < 1e-4);

  window.__evoPageCleanup[0]();
});

test("VLAN 流式桥接应用初始偏移、同步窗口、180ms 拖动节流且无回声", async () => {
  const { get, media, step, window } = setupPage();
  const bridge = window.__evoDuoBridge;
  const commands = [];
  bridge.setVlanMode(true);
  bridge.setVlanHooks({ onCommand: cmd => commands.push(cmd) });

  bridge.loadVlanStreamPair({}, {}, {
    hostDuration: 120,
    guestDuration: 120,
    hostGen: 1,
    guestGen: 1,
    hostHasMeta: true,
    guestHasMeta: true,
    hostEvents: [{ t: 20, kind: "knocked" }],
    guestEvents: [{ t: 18, kind: "kill" }],
    initialOffset: 2.5
  });
  media[0].dispatchEvent(new Event("loadedmetadata"));
  assert.equal(+get("length").value, 120);
  assert.equal(+get("offset").value, 2.5);
  assert.equal(get("align").hidden, true);
  assert.equal(get("track-a").children.length, 1);
  assert.equal(get("track-b").children.length, 1);

  commands.length = 0;
  bridge.applyRemoteSync({ start: 0, length: 120, offset: 35, pos: 10, rate: 1.5, playing: false });
  assert.deepEqual([+get("start").value, +get("length").value, +get("offset").value], [0, 120, 35]);
  assert.deepEqual([media[0].currentTime, media[1].currentTime, media[0].playbackRate, media[1].playbackRate], [45, 10, 1.5, 1.5]);
  assert.equal(commands.length, 0);

  media[0].currentTime = 50;
  media[1].currentTime = 40;
  get("lock-now").onclick();
  assert.deepEqual([commands.at(-1).start, commands.at(-1).length, commands.at(-1).offset], [0, 120, 10]);

  step.onclick();
  assert.deepEqual([commands.at(-1).start, commands.at(-1).length, commands.at(-1).offset], [0, 120, 10.1]);

  // 连续快速修改滑块受 180ms 节流 不会每次 oninput 都发同步风暴
  commands.length = 0;
  get("length").value = 100;
  get("length").oninput();
  get("start").value = 5;
  get("start").oninput();
  get("offset").value = 12;
  get("offset").oninput();
  get("start-bar").value = 8;
  get("start-bar").oninput();
  assert.equal(commands.length, 1);
  await new Promise(r => setTimeout(r, 220));
  assert.equal(commands.length, 2);
  assert.deepEqual([commands.at(-1).start, commands.at(-1).length, commands.at(-1).offset], [8, 100, 12]);

  window.__evoPageCleanup[0]();
});

test("recording_duo_vlan 纯函数契约", () => {
  assert.ok(diagnosticForCode("fingerprint_mismatch").includes("TLS"));
  assert.ok(diagnosticForCode("data_cleared").includes("清空"));
  assert.equal(diagnosticForCode("unknown_code", "fallback"), "fallback");
  assert.equal(formatRemaining(125, 0), "剩余 02:05");
  assert.equal(formatRemaining(NaN, 0), "剩余 --:--");
  assert.equal(isValidInvite("evo-duo-lan:1:abcdef1234"), true);
  assert.equal(isValidInvite("evo-duo-lan:1:short"), false);
  assert.equal(isValidInvite("bad"), false);
  const validClip = {
    role: "host",
    source: { kind: "library" },
    videoReady: true,
    duration: 120,
    start: 10,
    length: 60,
    previewAck: true
  };
  assert.equal(canConfirmClip(validClip), true);
  assert.equal(canConfirmClip({ ...validClip, source: { kind: "vlan" } }), false);
  assert.equal(canConfirmClip({ ...validClip, previewAck: false }), false);
  assert.equal(canConfirmClip({ ...validClip, length: 20 }), false);
  assert.equal(canConfirmClip({ ...validClip, start: 70, length: 60 }), false);
});
