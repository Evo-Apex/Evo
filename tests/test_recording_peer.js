// 用内存通道测协议和时序。实际 ICE / SCTP 连接另用 duo_lab 验收。
const test = require("node:test");
const assert = require("node:assert/strict");
const { createHash, webcrypto } = require("node:crypto");
if (!global.crypto) global.crypto = webcrypto;
const { packet, receiver, transmit } = require("../panel/static/recording_peer.js");
const { controller } = require("../panel/static/recording_sync.js");

const bytes = Buffer.alloc(10003, 97);
const info = { channel: "room", side: "a", size: bytes.length, hash: createHash("sha256").update(bytes).digest("hex") };
const unit = 4096;
const make = () => receiver("room", "a", unit);
const chunk = n => packet(info.hash, n, bytes.subarray(n * unit, (n+1) * unit));

test("双向传输各自独立，末块长度、顺序与 SHA-256 一致", async () => {
  await Promise.all(["a", "b"].map(async side => {
    const r = receiver("room", side, unit);
    const media = { readyState: "open", bufferedAmount: 0, send(data) {
      if (typeof data === "string") return r.begin(JSON.parse(data));
      assert.ok(data.byteLength <= unit+40);
      r.append(data);
    }};
    const local = await transmit(media, { ...info, side }, unit, (offset, len) => bytes.subarray(offset, offset+len),
      () => {}, new AbortController().signal);
    const received = await r.finish();
    assert.equal(received.hash, info.hash);
    for (const blob of [local, received.blob]) assert.deepEqual(Buffer.from(await blob.arrayBuffer()), bytes);
    assert.throws(() => r.append(chunk(2)));
    await assert.rejects(r.finish());
  }));
});

test("错误会话、越界、重复、缺块、错误 ID、损坏和额外字段均被拒绝", async () => {
  const r = make(), begin = { ...info, unit };
  for (const bad of [{ channel: "old" }, { side: "b" }, { size: 0 }, { size: 128*1024*1024 },
    { unit: 1 }, { unit: 65536 }, { hash: "?" }, { path: "invalid" }]) {
    assert.throws(() => r.begin({ ...begin, ...bad }));
  }
  assert.throws(() => r.append(chunk(0)));
  r.begin(begin);
  assert.throws(() => r.begin(begin));
  assert.throws(() => r.append(chunk(1)));
  assert.throws(() => r.append(chunk(0).slice(0, -1)));
  for (const field of [0, 35, 39]) {
    const data = chunk(0);
    new Uint8Array(data)[field] ^= 1;
    assert.throws(() => r.append(data));
  }
  r.append(chunk(0));
  assert.throws(() => r.append(chunk(0)));
  await assert.rejects(r.finish());
  r.append(chunk(1));
  const data = chunk(2);
  new Uint8Array(data)[41] ^= 1;
  r.append(data);
  await assert.rejects(r.finish());
});

test("背压等待期间不读下一块，撤销后不把已返回的块交给通道", async () => {
  const media = Object.assign(new EventTarget(), { bufferedAmount: 500000, readyState: "open", send: () => sent++ });
  let sent = 0, reads = 0;
  const cancel = new AbortController();
  const job = transmit(media, info, unit, () => { reads++; cancel.abort(); return bytes.subarray(0, unit); },
    assert.fail, cancel.signal);
  assert.equal(reads, 0);
  media.dispatchEvent(new Event("bufferedamountlow"));
  await assert.rejects(job);
  assert.deepEqual([reads, sent], [1, 1]);
  const next = new AbortController();
  const waiting = transmit(media, info, unit, assert.fail, assert.fail, next.signal);
  next.abort();
  await assert.rejects(waiting);
});

function pair() {
  const pending = [];
  const endpoints = [true, false].map(host => {
    const views = [{ readyState: 4 }, { readyState: 4 }];
    const p = { views, command(change) {
      for (const v of views) Object.assign(v, { currentTime: change.pos, paused: !change.playing });
    }, correct(n) { p.drift = n; } };
    p.sync = controller(host, 30, p, views, (type, m) =>
      pending.push(() => endpoints[+host].sync.receive(type, m)), state => { p.state = state; }, assert.fail);
    return p;
  });
  const flush = () => { while (pending.length) pending.shift()(); };
  const tick = () => { for (const p of endpoints) p.sync.tick(); flush(); };
  for (const p of endpoints) p.sync.start();
  flush();
  return [...endpoints, flush, tick];
}

test("双方播放、拖动、调速，解码等待时暂停，片尾重播", () => {
  const [a, b, flush, tick] = pair();
  b.views[1].seeking = true;
  a.sync.command({ playing: true });
  flush(); tick();
  assert.ok(a.state.hold && b.state.hold);
  b.sync.command({ playing: false });
  flush();
  b.views[1].seeking = false;
  tick();
  assert.ok(!a.state.playing && !b.state.playing);
  for (const [i, rate] of [.5, 1, 1.5, 2].entries()) {
    const p = i%2 ? a : b;
    for (const change of [{ playing: true }, { pos: i + .2 }, { rate }]) {
      p.sync.command(change);
      flush(); tick();
      assert.deepEqual(a.state, b.state);
      assert.ok(!a.state.hold && a.state.playing);
    }
    assert.equal(b.state.rate, rate);
    assert.equal(a.state.pos, i + .2);
  }
  b.sync.receive("progress", { rev: a.state.rev, pos: 3.23 });
  assert.ok(Math.abs(b.drift - .03) < .001);
  a.views[0].currentTime = 30;
  tick();
  assert.ok(!b.state.playing && b.state.pos === 30);
  b.sync.command({ playing: true });
  flush(); tick();
  assert.ok(a.state.playing && !b.state.hold && b.state.pos === 0);
});

test("冲突操作、旧状态、迟到等待与越权控制", () => {
  const [a, b, flush, tick] = pair();
  const old = b.state;
  b.sync.command({ pos: 8 });
  a.sync.command({ pos: 12 });
  flush();
  b.sync.receive("state", old);
  assert.equal(b.state.pos, 12);
  b.sync.command({ playing: true });
  flush(); tick();
  a.sync.receive("stall", a.state.rev);
  flush();
  assert.ok(a.state.hold && b.state.hold);
  tick();
  a.sync.receive("stall", old.rev);
  assert.ok(a.state.playing && !a.state.hold);
  assert.throws(() => a.sync.receive("state", b.state));
  assert.throws(() => b.sync.receive("state", { ...a.state, pos: 31 }));
  for (const change of [{ audio: "a" }, { rate: 4 }, { pos: -1 }, { playing: true, rate: 1 }]) {
    assert.throws(() => a.sync.receive("intent", { id: 9, base: 1, change }));
  }
});

const stream = require("../panel/static/recording_stream.js");

test("首段、非整秒尾段、远跳和缓存淘汰按共同时间轴调度", () => {
  for (const duration of [30, 30.123456, 90, 180, 299.999999, 300]) {
    const parts = stream.timeline(duration);
    assert.deepEqual(parts[0], { lo: 0, hi: 1.6 });
    assert.equal(parts.at(-1).hi, duration);
    for (const [i, part] of parts.entries()) {
      assert.ok(part.hi - part.lo > .39999);
      if (i) assert.equal(part.lo, parts[i-1].hi);
    }
  }
  const parts = stream.timeline(300);
  const i = parts.findIndex(p => p.hi > 200);
  const local = new Set([0, 1]), remote = new Set([0, 1]);
  assert.equal(stream.nextPart(parts, i, i+4, local, remote), i);
  assert.equal(stream.nextPart(parts, 0, 1, local, remote), -1);
  remote.delete(0);
  assert.equal(stream.nextPart(parts, 0, 1, local, remote), 0);
  const buffered = { length: 2, start: i => [0, 200][i], end: i => [3, 201][i] };
  assert.equal(stream.ahead({ buffered }, 4), 0);
  assert.equal(stream.ahead({ buffered }, 200.25), .75);
});

function box(type, body = Buffer.alloc(0)) {
  const bytes = Buffer.alloc(8);
  bytes.writeUInt32BE(body.length + 8);
  bytes.write(type, 4);
  return Buffer.concat([bytes, body]);
}
const fragment = Buffer.concat([box("ftyp"), box("moov", Buffer.from("avc1avcC\x01\x64\x00\x2a")),
  box("moof"), box("mdat", Buffer.alloc(6000))]);

test("实际初始化信息决定 MIME，拒绝异常封装、未授权声音和旧代分段", () => {
  assert.equal(stream.supports({}, false), false);
  assert.equal(stream.supports({ MediaSource: { isTypeSupported: () => false } }, true), false);
  assert.equal(stream.mime(fragment, false), 'video/mp4; codecs="avc1.64002a"');
  assert.throws(() => stream.mime(fragment, true));
  const audio = Buffer.concat([box("ftyp"), box("moov", Buffer.from("avc1avcC\x01\x64\x00\x2amp4a")),
    box("moof"), box("mdat", Buffer.alloc(8))]);
  assert.equal(stream.mime(audio, true), 'video/mp4; codecs="avc1.64002a, mp4a.40.2"');
  assert.throws(() => stream.mime(audio, false));
  for (const bad of [fragment.subarray(0, 40), fragment.subarray(8), Buffer.alloc(12)])
    assert.throws(() => stream.mime(bad, false));
  const parts = stream.timeline(30);
  const m = { ...info, ...parts[0], index: 0, serial: 1, unit, rate: 850 };
  stream.checkPart(m, parts, 0);
  assert.throws(() => stream.checkPart(m, parts, 1));
  for (const bad of [{ index: -1 }, { index: 20 }, { hi: 300 }, { lo: -.1 }, { rate: 0 },
    { size: 4194304 }, { serial: 1.2 }, { extra: 1 }])
    assert.throws(() => stream.checkPart({ ...m, ...bad }, parts, 0));
});

test("两个发送方向独立降档，按已确认的传输耗时保守恢复，受倍速和限速约束", () => {
  const [a,b] = [stream.quality(), stream.quality()];
  const ack = (abr, speed) => abr.ack(600000, 4800 / speed, 3.2, 250, 8, 1, false, 0);
  for (let i = 0; i < 6; i++) { ack(a, 20); ack(b, 3); }
  assert.equal(a.choose(0, 1), 2400);
  assert.equal(b.choose(0, 1), 1500);
  assert.equal(b.choose(2, 1), 850);
  assert.equal(b.choose(2, 2), 420);
  ack(a, 1);
  assert.equal(a.choose(0, 1), 420);
  ack(a, 20);
  assert.equal(a.choose(0, 1), 420);
  for (let i = 0; i < 6; i++) ack(a, 20);
  assert.equal(a.choose(0, 1), 2400);
  a.stall();
  assert.equal(a.choose(0, 1), 1500);
});

test("限速按字节计费，修改立即唤醒，撤销中止等待，长时间空闲没有积攒额度", async () => {
  const token = new AbortController();
  let t = 0;
  const pace = stream.pacer(() => t);
  pace.set(1);
  pace.charge(4096);
  const pending = pace.wait(token.signal);
  pace.set(2);
  await pending;
  t = 60000;
  pace.charge(4096);
  const waiting = pace.wait(token.signal);
  token.abort();
  await assert.rejects(waiting);
});

test("流式首播只需首段，暂停双方媒体后禁止预取，恢复直接定位新段", async t => {
  const save = { MediaSource: global.MediaSource, document: global.document };
  t.after(() => Object.assign(global, save));
  const nodes = new Map(), calls = [], sent = [], messages = [], ticks = [];
  const abort = new AbortController();
  t.after(() => abort.abort());
  class Source extends EventTarget {
    static isTypeSupported() { return true; }
    constructor() {
      super();
      queueMicrotask(() => this.dispatchEvent(new Event("sourceopen")));
    }
    addSourceBuffer() {
      return Object.assign(new EventTarget(), {
        buffered: { length: 1, start: () => 0, end: () => 300 },
        appendBuffer() { queueMicrotask(() => this.dispatchEvent(new Event("updateend"))); }
      });
    }
  }
  global.MediaSource = Source;
  const node = name => {
    if (!nodes.has(name)) nodes.set(name, Object.assign(new EventTarget(), { value: "0" }));
    return nodes.get(name);
  };
  global.document = { getElementById: node, querySelectorAll: () => [{ buffered: { length: 0 } }] };
  t.mock.method(global, "setInterval", fn => { ticks.push(fn); return 1; });
  t.mock.method(global, "clearInterval", () => {});
  const parts = stream.timeline(300);
  let scheduler;
  const tx = stream.start({ host: true, mine: false, theirs: false, channel: "room", result: { duration: 300 } }, {
    send: (type, value) => messages.push([type, value]), guard: fn => fn, status() {},
    load(sources, send, signal, controller) {
      scheduler = controller;
      return { loaded: new Promise(() => {}), destroy() {} };
    },
    signal: abort.signal, max: () => unit, media: { bufferedAmount: 0, send: data => sent.push(data) },
    async request(op, data) {
      calls.push([op, data.index]);
      if (op === "prepare") return { ...parts[data.index], size: fragment.length, rate: data.rate,
        hash: createHash("sha256").update(fragment).digest("hex") };
      return fragment.subarray(data.offset, data.offset + data.length);
    }
  });
  tx.control("want", 0);
  await ticks[0]();
  const meta = JSON.parse(sent[0]);
  assert.equal(meta.index, 0);
  assert.equal(sent.length, 3);
  await ticks[0]();
  assert.equal(sent.length, 3);
  assert.throws(() => tx.control("ack", { ...meta }));
  tx.control("ack", { serial: meta.serial, hash: meta.hash, size: meta.size });
  tx.control("pauseTransfer", true);
  scheduler.schedule(200, 1, true);
  tx.control("want", 63);
  await ticks[0]();
  assert.equal(sent.length, 3);
  assert.ok(messages.some(([op, value]) => op === "paused" && value));
  node("room-pause-transfer").dispatchEvent(new Event("click"));
  tx.control("paused", true);
  tx.control("pauseTransfer", false);
  assert.equal(scheduler.frozen(), true);
  node("room-pause-transfer").dispatchEvent(new Event("click"));
  tx.control("paused", false);
  assert.equal(scheduler.frozen(), false);
  await new Promise(resolve => setTimeout(resolve, 90));
  await ticks[0]();
  assert.deepEqual(calls.filter(([op]) => op === "prepare"), [["prepare",0], ["prepare",63]]);
  assert.throws(() => tx.control("want", 300));
  tx.destroy();
});
