// 共同时间轴上的协议无关 fMP4 边传边播引擎 纯 MSE 与 ABR 控制 无 WebRTC 依赖
(() => {
  "use strict";

  const RATES = [420, 850, 1500, 2400];
  const PART_LIMIT = 4 * 1024 * 1024;
  const CACHE_MAX_BYTES = 32 * 1024 * 1024;
  const CACHE_MAX_PARTS = 20;
  const MAX_SEGMENTS = 64;
  const now = () => (typeof performance !== "undefined" && performance.now ? performance.now() : Date.now());

  function assertValid(cond, msg = "分段数据校验失败。") {
    if (!cond) throw new Error(msg);
  }

  // 首段 1.6 秒 48 帧 后续每段 6.4 秒 192 帧 尾部不足 0.4 秒并入前段
  function timeline(duration) {
    const parts = [];
    if (!Number.isFinite(duration) || duration <= 0) return parts;
    for (let idx = 0; idx < MAX_SEGMENTS; idx++) {
      const lo = idx === 0 ? 0 : (16 + 64 * (idx - 1)) / 10;
      if (idx > 0 && lo > duration - 0.4) break;
      let hi = (16 + 64 * idx) / 10;
      if (hi > duration - 0.4) hi = duration;
      parts.push({ index: idx, lo: +lo.toFixed(6), hi: +hi.toFixed(6) });
      if (hi >= duration - 1e-6) break;
    }
    return parts;
  }

  function quality() {
    let level = 1;
    let good = 0;
    let speed = 0;
    return {
      get speed() { return speed; },
      get level() { return level; },
      get rate() { return RATES[level]; },
      stall() {
        level = Math.max(0, level - 1);
        good = 0;
      },
      choose(cap, playbackRate = 1) {
        const rateMul = Number.isFinite(playbackRate) && playbackRate > 0 ? playbackRate : 1;
        const capVal = Number.isFinite(cap) && cap > 0 ? cap : Infinity;
        const budget = 0.78 * Math.min(capVal, speed || 3) / rateMul;
        while (level > 0 && RATES[level] / 1000 + 0.15 > budget) level--;
        return RATES[level];
      },
      ack(bytes, ms, seconds, encode, lead, playbackRate = 1, queued = false, cap = 0) {
        const rateMul = Number.isFinite(playbackRate) && playbackRate > 0 ? playbackRate : 1;
        const sample = bytes * 0.008 / Math.max(1, ms);
        const slow = (ms + (encode || 0)) * rateMul > seconds * 900;
        // 过滤极小静态画面分段对带宽估算的噪声 仍计入编码与缓冲压力
        if (bytes >= 32768 || slow) {
          speed = !speed || (slow && sample < speed) ? sample : 0.65 * speed + 0.35 * sample;
        }
        const capVal = Number.isFinite(cap) && cap > 0 ? cap : Infinity;
        const budget = 0.78 * Math.min(capVal, speed || 3) / rateMul;
        if (slow || queued || lead < 0.55 * rateMul) {
          level = Math.max(0, level - 1);
          good = 0;
        } else if (lead > 3 * rateMul && level + 1 < RATES.length && RATES[level + 1] / 1000 + 0.15 < budget) {
          if (++good >= 2) {
            level++;
            good = 0;
          }
        } else {
          good = 0;
        }
      }
    };
  }

  function blockSize(cap, max = 32768) {
    return Math.min(max, cap > 0 ? Math.max(4096, Math.min(32768, Math.floor(cap * 2000))) : 32768);
  }

  // 虚拟发送时刻令牌桶 空闲与恢复不攒令牌
  function pacer(clock = now) {
    let due = 0;
    let wake = null;
    let cap = 0;
    return {
      get cap() { return cap; },
      set(value) {
        const next = Number.isFinite(value) && value > 0 ? value : 0;
        if (next === cap) return;
        cap = next;
        due = clock();
        wake?.();
      },
      charge(size) {
        const cost = cap > 0 ? size * 0.008 / cap : 0;
        due = Math.max(due, clock() - Math.min(12, cost / 2)) + cost;
      },
      async wait(signal) {
        while (due - clock() > 0.5) {
          signal?.throwIfAborted?.();
          await new Promise(resolve => {
            const timer = setTimeout(finish, Math.ceil(due - clock()));
            function finish() {
              clearTimeout(timer);
              signal?.removeEventListener?.("abort", finish);
              wake = null;
              resolve();
            }
            wake = finish;
            signal?.addEventListener?.("abort", finish);
          });
        }
        signal?.throwIfAborted?.();
      }
    };
  }

  function mime(bytes, audio = false) {
    assertValid(bytes && bytes.length > 0 && bytes.length < PART_LIMIT, "分段字节大小异常。");
    const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
    const tag = i => String.fromCharCode(u8[i], u8[i + 1], u8[i + 2], u8[i + 3]);
    let init = null;
    let body = false;
    let prev = "";
    for (let i = 0; i < u8.length;) {
      assertValid(i + 8 <= u8.length, "分段容器头截断。");
      const size = view.getUint32(i);
      const type = tag(i + 4);
      assertValid(size >= 8 && i + size <= u8.length && (i > 0 || type === "ftyp"), "分段容器盒顺序无效。");
      if (type === "moov") {
        assertValid(!init && prev === "ftyp", "分段缺少有效 moov。");
        init = u8.subarray(i, i + size);
      }
      if (type === "moof") assertValid(init && (prev === "moov" || prev === "mdat"), "分段缺少有效 moof。");
      if (type === "mdat") {
        assertValid(prev === "moof", "分段缺少有效 mdat。");
        body = true;
      }
      prev = type;
      i += size;
    }
    assertValid(init && body && (prev === "mdat" || prev === "mfra"), "分段未包含完整媒体帧。");
    let config = "";
    for (let i = 0; i < init.length; i++) config += String.fromCharCode(init[i]);
    const at = config.indexOf("avcC") + 4;
    assertValid(
      at > 3 && at + 4 <= init.length && init[at] === 1 && config.includes("avc1") && config.includes("mp4a") === !!audio,
      "分段编解码参数与预期不一致。"
    );
    const profile = Array.from(init.subarray(at + 1, at + 4), n => n.toString(16).padStart(2, "0")).join("");
    return 'video/mp4; codecs="avc1.' + profile + (audio ? ', mp4a.40.2"' : '"');
  }

  function ahead(view, pos) {
    const ranges = view?.buffered;
    if (!ranges || !ranges.length) return 0;
    for (let i = 0; i < ranges.length; i++) {
      if (ranges.start(i) <= pos + 0.05 && ranges.end(i) > pos) return ranges.end(i) - pos;
    }
    return 0;
  }

  // 拖动位置优先准备 先补 target 与前方 2 到 3 段 再补窗口内其余缺段
  function nextPart(parts, target, end, have, remote) {
    if (!Array.isArray(parts) || !parts.length) return -1;
    const from = Math.max(0, Math.min(parts.length - 1, target | 0));
    const last = Math.max(from, Math.min(parts.length - 1, end | 0));
    const has = idx => (have?.has ? have.has(idx) : false) && (!remote || remote.has(idx));
    const nearEnd = Math.min(last, from + 3);
    for (let i = from; i <= nearEnd; i++) {
      if (!has(i)) return i;
    }
    for (let i = nearEnd + 1; i <= last; i++) {
      if (!has(i)) return i;
    }
    return -1;
  }

  function supports(scope, audio = false) {
    const ms = scope?.MediaSource;
    if (!ms || typeof ms.isTypeSupported !== "function") return false;
    const codecs = audio ? "avc1.42E01E, mp4a.40.2" : "avc1.42E01E";
    return !!ms.isTypeSupported('video/mp4; codecs="' + codecs + '"');
  }

  function sink(parts, audio, signal, evicted = () => {}) {
    const MS = typeof MediaSource !== "undefined" ? MediaSource : globalThis.MediaSource;
    const media = new MS();
    const saved = new Map();
    let buffer = null;
    let type = "";
    let total = 0;

    const opened = media.readyState === "open"
      ? Promise.resolve()
      : new Promise((resolve, reject) => {
        if (signal?.aborted) return reject(signal.reason || new Error("aborted"));
        const onOpen = () => {
          signal?.removeEventListener?.("abort", onAbort);
          resolve();
        };
        const onAbort = () => {
          media.removeEventListener("sourceopen", onOpen);
          reject(signal.reason || new Error("aborted"));
        };
        media.addEventListener("sourceopen", onOpen, { once: true });
        signal?.addEventListener?.("abort", onAbort, { once: true });
      });

    function update(action) {
      signal?.throwIfAborted?.();
      return new Promise((resolve, reject) => {
        function finish(e) {
          buffer.removeEventListener("updateend", finish);
          buffer.removeEventListener("error", finish);
          signal?.removeEventListener?.("abort", finish);
          if (e?.type === "updateend") resolve();
          else reject(e instanceof Error ? e : new Error("SourceBuffer 更新失败"));
        }
        buffer.addEventListener("updateend", finish);
        buffer.addEventListener("error", finish);
        signal?.addEventListener?.("abort", finish);
        try {
          action();
        } catch (err) {
          finish(err);
        }
      });
    }

    async function discard(pos) {
      const candidates = [...saved.keys()].filter(i => parts[i].hi < pos - 1 || parts[i].lo > pos + 8);
      const list = candidates.length ? candidates : [...saved.keys()];
      assertValid(list.length > 0, "没有可驱逐的缓冲分段。");
      const victim = list.sort((a, b) => Math.abs(parts[b].lo - pos) - Math.abs(parts[a].lo - pos))[0];
      const { lo, hi } = parts[victim];
      const entry = saved.get(victim);
      await update(() => buffer.remove(lo, Math.max(lo, hi - 0.0001)));
      total = Math.max(0, total - (entry?.size || 0));
      saved.delete(victim);
      evicted(victim);
    }

    signal?.addEventListener?.("abort", () => {
      saved.clear();
      total = 0;
      if (media.readyState === "open" && buffer) {
        if (buffer.updating) {
          try { buffer.abort(); } catch { /* 移除进行中直接卸载 */ }
        }
        try { media.removeSourceBuffer(buffer); } catch { /* 忽略已卸载状态 */ }
      }
    }, { once: true });

    function reconcile() {
      if (!buffer || buffer.updating || signal?.aborted) return;
      for (const [idx, part] of [...saved.entries()]) {
        if (ahead(buffer, part.lo + 0.05) > 0.05) continue;
        total = Math.max(0, total - (part.size || 0));
        saved.delete(idx);
        evicted(idx);
      }
    }

    return {
      media,
      saved,
      get totalBytes() { return total; },
      reconcile,
      async append(info, bytes, position = () => 0) {
        const index = info.index;
        const part = parts[index];
        assertValid(!!part, "无效的分段索引。");
        if (saved.has(index)) return true;
        await opened;
        signal?.throwIfAborted?.();
        const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
        const size = u8.byteLength;
        const nextType = mime(u8, audio);
        assertValid(MS.isTypeSupported(nextType), "浏览器不支持当前分段编码格式。");
        if (!buffer) {
          media.duration = parts[parts.length - 1].hi;
          buffer = media.addSourceBuffer(nextType);
        } else if (type !== nextType) {
          buffer.changeType(nextType);
        }
        type = nextType;
        while (saved.size > 0 && (total + size > CACHE_MAX_BYTES || saved.size >= CACHE_MAX_PARTS)) {
          await discard(position());
        }
        buffer.timestampOffset = part.lo;
        buffer.appendWindowStart = Math.max(0, part.lo - 0.00001);
        try {
          await update(() => buffer.appendBuffer(u8));
        } catch (err) {
          if (err?.name !== "QuotaExceededError" || saved.size === 0) throw err;
          await discard(position());
          await update(() => buffer.appendBuffer(u8));
        }
        // 容忍尾帧微差 不因微小截断杀死整条流 仅在完全未写入时交由上层重试
        if (ahead(buffer, part.lo + 0.05) <= 0) {
          return false;
        }
        saved.set(index, { ...part, rate: info.rate || RATES[1], size });
        total += size;
        if (index === parts.length - 1 && media.readyState === "open") {
          try { media.endOfStream(); } catch { /* 尚有操作时延后冲刷 */ }
        }
        return true;
      }
    };
  }

  const api = {
    RATES,
    PART_LIMIT,
    CACHE_MAX_BYTES,
    CACHE_MAX_PARTS,
    timeline,
    quality,
    blockSize,
    pacer,
    mime,
    ahead,
    nextPart,
    supports,
    sink
  };
  if (typeof module !== "undefined") module.exports = api;
  else window.duoStream = api;
})();
