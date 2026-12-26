// node --test tests/test_recording_stream.js 无需浏览器或真实录像
const test = require("node:test");
const assert = require("node:assert/strict");
const stream = require("../panel/static/recording_stream.js");

function box(type, payload) {
  const body = payload instanceof Uint8Array ? payload : Buffer.from(payload);
  const out = new Uint8Array(8 + body.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, out.length);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(body, 8);
  return out;
}

function makeFakeFmp4({ audio = false, payloadLen = 256 } = {}) {
  const ftyp = box("ftyp", Buffer.from("isom\x00\x00\x02\x00isomavc1", "latin1"));
  const avcC = Buffer.from([0x61, 0x76, 0x63, 0x43, 0x01, 0x64, 0x00, 0x1f]);
  const codecTag = Buffer.from(audio ? "avc1....mp4a...." : "avc1............", "latin1");
  const moov = box("moov", Buffer.concat([codecTag, avcC]));
  const moof = box("moof", Buffer.alloc(16, 1));
  const mdat = box("mdat", Buffer.alloc(payloadLen, 2));
  const merged = new Uint8Array(ftyp.length + moov.length + moof.length + mdat.length);
  let off = 0;
  for (const part of [ftyp, moov, moof, mdat]) {
    merged.set(part, off);
    off += part.length;
  }
  return merged;
}

test("timeline 按首段 1.6s 后续 6.4s 切分 300s 共 48 段且合并短尾", () => {
  const parts300 = stream.timeline(300);
  assert.equal(parts300.length, 48);
  assert.deepEqual(parts300[0], { index: 0, lo: 0, hi: 1.6 });
  assert.deepEqual(parts300[1], { index: 1, lo: 1.6, hi: 8 });
  assert.deepEqual(parts300[47], { index: 47, lo: 296, hi: 300 });

  const mergedTail = stream.timeline(8.3);
  assert.equal(mergedTail.length, 2);
  assert.deepEqual(mergedTail[1], { index: 1, lo: 1.6, hi: 8.3 });
  assert.deepEqual(stream.timeline(0), []);
});

test("quality 420-2400 ABR 升降档与抗小包噪声", () => {
  const abr = stream.quality();
  assert.equal(abr.rate, 850);
  // 小于 32 KB 的静态包不虚高估算带宽
  abr.ack(4096, 2, 6.4, 0, 10, 1, false, 0);
  assert.equal(abr.speed, 0);

  const abr2 = stream.quality();
  // 连续 2 次充足缓冲与高带宽才升档
  abr2.ack(200000, 120, 6.4, 10, 8, 1, false, 0);
  assert.equal(abr2.rate, 850);
  abr2.ack(200000, 120, 6.4, 10, 8, 1, false, 0);
  assert.equal(abr2.rate, 1500);
  // stall 立刻降档
  abr2.stall();
  assert.equal(abr2.rate, 850);
  // 低限速 cap 压低目标码率
  assert.equal(abr2.choose(0.8, 1), 420);
});

test("blockSize 与 pacer 虚拟令牌桶不攒空闲令牌", async () => {
  assert.equal(stream.blockSize(0), 32768);
  assert.equal(stream.blockSize(1), 4096);
  assert.equal(stream.blockSize(4), 8000);
  assert.equal(stream.blockSize(32), 32768);

  let now = 1000;
  const p = stream.pacer(() => now);
  p.set(2);
  // 空闲 5 秒后发送 不应攒下历史额度
  now += 5000;
  p.charge(16000);
  // 16000 字节 @ 2 Mbps = 64 ms 仅容忍 <= 12 ms 追赶
  const ac = new AbortController();
  let done = false;
  const waitP = p.wait(ac.signal).then(() => { done = true; });
  assert.equal(done, false);
  now += 100;
  p.set(0);
  await waitP;
  assert.equal(done, true);
});

test("mime 校验 fMP4 容器盒与 avcC/mp4a 编码头", () => {
  const videoOnly = makeFakeFmp4({ audio: false });
  assert.equal(stream.mime(videoOnly, false), 'video/mp4; codecs="avc1.64001f"');
  assert.throws(() => stream.mime(videoOnly, true));

  const withAudio = makeFakeFmp4({ audio: true });
  assert.equal(stream.mime(withAudio, true), 'video/mp4; codecs="avc1.64001f, mp4a.40.2"');
  assert.throws(() => stream.mime(new Uint8Array([0, 0, 0, 8, 0, 0, 0, 0]), false));
});

test("nextPart 拖动位置优先准备 target 与前方 2 到 3 段", () => {
  const parts = stream.timeline(120);
  const have = new Set([0, 1, 2, 5, 6]);
  assert.equal(stream.nextPart(parts, 5, 12, have), 7);
  have.add(7);
  assert.equal(stream.nextPart(parts, 5, 12, have), 8);
  // 拖动回 3 立刻优先补 3
  assert.equal(stream.nextPart(parts, 3, 12, have), 3);
  assert.equal(stream.nextPart(parts, 0, 2, have), -1);
});

test("sink 严格执行 20 段/32MB LRU 驱逐并容忍尾帧微差", async () => {
  const removedRanges = [];
  class FakeSourceBuffer extends EventTarget {
    constructor() {
      super();
      this.updating = false;
      this.timestampOffset = 0;
      this.appendWindowStart = 0;
      this._ranges = [];
    }
    get buffered() {
      const r = this._ranges;
      return {
        length: r.length,
        start: i => r[i][0],
        end: i => r[i][1]
      };
    }
    appendBuffer() {
      // 模拟尾帧比理论值少 0.25s（旧 -0.13s 断言会崩溃 新实现应优雅通过）
      const start = this.timestampOffset;
      this._ranges.push([start, start + 1.35]);
      queueMicrotask(() => this.dispatchEvent(new Event("updateend")));
    }
    remove(lo, hi) {
      removedRanges.push([lo, hi]);
      this._ranges = this._ranges.filter(([s, e]) => e <= lo || s >= hi);
      queueMicrotask(() => this.dispatchEvent(new Event("updateend")));
    }
    changeType() {}
    abort() {}
  }

  class FakeMediaSource extends EventTarget {
    static isTypeSupported() { return true; }
    constructor() {
      super();
      this.readyState = "open";
      this.duration = 0;
      this.sb = null;
    }
    addSourceBuffer() {
      this.sb = new FakeSourceBuffer();
      return this.sb;
    }
    removeSourceBuffer() {}
    endOfStream() { this.readyState = "ended"; }
  }

  const prevMS = global.MediaSource;
  global.MediaSource = FakeMediaSource;
  try {
    assert.equal(stream.supports({ MediaSource: FakeMediaSource }, true), true);
    const parts = stream.timeline(160);
    const ac = new AbortController();
    const evicted = [];
    const s = stream.sink(parts, false, ac.signal, idx => evicted.push(idx));
    const sample = makeFakeFmp4({ audio: false, payloadLen: 1024 });

    for (let i = 0; i < 22; i++) {
      const ok = await s.append({ index: i, rate: 850 }, sample, () => parts[i].lo);
      assert.equal(ok, true);
    }
    assert.ok(s.saved.size <= 20, "不应超过 20 段上限");
    assert.ok(evicted.length >= 2, "超过 20 段应触发 LRU 驱逐");
    assert.ok(removedRanges.length >= 2);
    ac.abort();
  } finally {
    global.MediaSource = prevMS;
  }
});
