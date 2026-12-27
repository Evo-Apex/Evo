// node --test tests/test_recording_duo.js（无需浏览器或真实录像）。
const test = require("node:test");
const assert = require("node:assert/strict");
const { reviewWindow, createPlayer } = require("../panel/static/recording_duo.js");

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
  // 清空偏移再键入负数，保留暂停时 A 的画面。改起点则直接预览新选段。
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

// 在隔离的页面里驱动真实事件处理器，故意让旧请求最后返回。
function setupPage() {
  const vm = require("node:vm");
  const fs = require("node:fs");
  const nodes = {}, requests = [];
  const media = [new Media(), new Media()];
  for (const v of media) {
    v.duration = 120;
    v.removeAttribute = v.load = () => {};
  }
  const get = id => nodes[id] ??= {
    children: [], append(child) { this.children.push(child); },
    dataset: {}, selectedOptions: [{ dataset: { id } }],
    get valueAsNumber() { return Number(this.value); },
    querySelectorAll: selector => selector === "video" ? media : [step]
  };
  const step = { dataset: { duoStep: "0.1" } };
  const document = Object.assign(new EventTarget(), { createElement: () => ({}), getElementById: id => get(id.slice(4)) });
  const window = Object.assign(new EventTarget(), { __evoPageCleanup: [] });
  vm.runInNewContext(fs.readFileSync(require.resolve("../panel/static/recording_duo.js"), "utf8"), {
    document, window, AbortController, AbortSignal, URLSearchParams, setTimeout, clearTimeout,
    requestAnimationFrame() {}, cancelAnimationFrame() {},
    fetch: (url, options) => new Promise(resolve => requests.push({ resolve, body: options.body }))
  });
  const reply = async data => {
    requests.shift().resolve({ ok: true, json: async () => data });
    await new Promise(resolve => setImmediate(resolve));
  };
  return { get, media, reply, requests, step, window };
}

test("自动对齐保留精度，失效和失败都不覆盖手动偏移", async () => {
  const { get, media, reply, step, window } = setupPage();
  get("a").value = "A";
  get("b").value = "B";
  get("b").onchange();
  media[0].dispatchEvent(new Event("loadedmetadata"));
  get("start").value = 12;
  get("start").oninput();
  get("align").onclick();
  step.onclick();
  await reply({ offset: 3 });
  assert.equal(get("offset").value, .1);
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
  get("b").value = "C";
  get("b").onchange();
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
  const { get, media, requests, reply, window } = setupPage();
  const load = () => media[0].dispatchEvent(new Event("loadedmetadata"));
  const item = { id: "b", version: "vb", offset: -7.412345, method: "画面", a: 12, duration: 90 };
  const found = { state: "unique", version: "va", matches: [item] };
  get("b").options = [{ value: "B", dataset: { id: "b" } }];
  get("a").value = "A";
  get("a").onchange();
  load();
  assert.equal(get("controls").hidden, false);
  assert.equal(get("transport").hidden, true);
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
    assert.ok(!get("b").value);
  }
  get("match").onclick();
  await reply(found);
  load();
  assert.equal(get("b").value, "B");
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
  const { get, media, reply, window } = setupPage();
  const load = () => media[0].dispatchEvent(new Event("loadedmetadata"));
  get("a").value = "A";
  get("a").onchange();
  load();
  get("b").options = ["B", "C"].map(id => ({ value: id, dataset: { id } }));
  const hits = ["B", "C"].map((id, i) => ({ id, offset: i + 1, version: id, a: 3, duration: 55 }));
  get("match").onclick();
  await reply({ state: "partial", matches: hits.slice(0, 1), total: 2, checked: 1 });
  assert.ok(!get("b").value && get("result").textContent.includes("未完成"));
  get("match").onclick();
  await reply({ state: "multiple", matches: hits, version: "va" });
  assert.ok(!get("b").value);
  get("matches").children.at(-1).onclick();
  load();
  assert.equal(get("b").value, "C");
  assert.equal(get("offset").value, 2);
  for (const side of ["a", "b"]) {
    get("match").onclick();
    get(side).value = "new-" + side;
    get(side).onchange();
    load();
    await reply({ state: "unique", matches: hits.slice(0, 1) });
    assert.notEqual(get("b").value, "B");
  }
  get("match").onclick();
  window.__evoPageCleanup[0]();
  await reply({ state: "unique", matches: hits.slice(0, 1) });
  assert.equal(get("controls").hidden, true);
});
