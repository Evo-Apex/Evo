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
