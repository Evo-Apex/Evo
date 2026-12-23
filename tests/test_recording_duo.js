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
test("自动对齐保留精度，失效和失败都不覆盖手动偏移", async () => {
  const vm = require("node:vm");
  const fs = require("node:fs");
  const nodes = {}, requests = [];
  const media = [new Media(), new Media()];
  for (const v of media) {
    v.duration = 120;
    v.removeAttribute = v.load = () => {};
  }
  const get = id => nodes[id] ??= {
    dataset: {}, selectedOptions: [{ dataset: { id } }],
    get valueAsNumber() { return Number(this.value); },
    querySelectorAll: selector => selector === "video" ? media : [step]
  };
  const step = { dataset: { duoStep: "0.1" } };
  const document = Object.assign(new EventTarget(), { getElementById: id => get(id.slice(4)) });
  const window = Object.assign(new EventTarget(), { __evoPageCleanup: [] });
  vm.runInNewContext(fs.readFileSync(require.resolve("../panel/static/recording_duo.js"), "utf8"), {
    document, window, AbortController, AbortSignal, URLSearchParams, setTimeout, clearTimeout,
    cancelAnimationFrame() {}, fetch: () => new Promise(resolve => requests.push(resolve))
  });
  const reply = async data => {
    requests.shift()({ ok: true, json: async () => data });
    await new Promise(resolve => setImmediate(resolve));
  };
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
