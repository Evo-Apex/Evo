// 共同时间轴上的独立 fMP4。每次只生产一段、接收一段，不依赖具体的信令方式。
(() => {
  "use strict";
  const { keys, valid, drain, packet, receiver } =
    typeof module === "undefined" ? window.duoPeer : require("./recording_peer.js");
  const rates = [420, 850, 1500, 2400];
  const now = () => performance.now();
  const limit = 4 * 1024 * 1024;
  const isId = n => Number.isSafeInteger(n) && n > 0 && n < 2 ** 31;

  function timeline(duration) {
    const parts = [];
    for (let lo = 0; lo < duration;) {
      let hi = (32 * parts.length + 16) / 10;
      if (hi > duration - .4) hi = duration;
      parts.push({ lo, hi });
      lo = hi;
    }
    return parts;
  }

  function quality() {
    let level = 1, good = 0, speed = 0;
    return {
      get speed() { return speed; },
      stall() { level = Math.max(0, level - 1); good = 0; },
      choose(cap, rate) {
        const budget = .78 * Math.min(cap || Infinity, speed || 3) / rate;
        while (level && rates[level] / 1000 + .15 > budget) level--;
        return rates[level];
      },
      ack(bytes, ms, seconds, encode, lead, rate, queued, cap) {
        const sample = bytes * .008 / Math.max(1, ms);
        const slow = (ms + encode) * rate > seconds * 900;
        // 极易压缩的几千字节不足以测带宽，仍计入编码和缓冲压力。
        if (bytes >= 32768 || slow) {
          speed = !speed || (slow && sample < speed) ? sample : .65 * speed + .35 * sample;
        }
        const budget = .78 * Math.min(cap || Infinity, speed || 3) / rate;
        if (slow || queued || lead < .55 * rate) {
          level = Math.max(0, level - 1);
          good = 0;
        } else if (lead > 3 * rate && rates[level+1] / 1000 + .15 < budget) {
          if (++good >= 2) { level++; good = 0; }
        } else good = 0;
      }
    };
  }

  function blockSize(cap, max) {
    return Math.min(max, cap ? Math.max(4096, Math.min(32768, Math.floor(cap * 2000))) : 32768);
  }

  // 虚拟发送时刻最多追赶半个块的计时误差，空闲和恢复不会积攒令牌。
  function pacer(clock = now) {
    let due = 0, wake, cap = 0;
    return {
      set(value) {
        if (value === cap) return;
        cap = value;
        due = clock();
        wake?.();
      },
      charge(size) {
        const cost = cap ? size * .008 / cap : 0;
        due = Math.max(due, clock() - Math.min(12, cost / 2)) + cost;
      },
      async wait(signal) {
        while (due - clock() > .5) {
          signal.throwIfAborted();
          await new Promise(resolve => {
            const timer = setTimeout(finish, Math.ceil(due - clock()));
            function finish() {
              clearTimeout(timer);
              signal.removeEventListener("abort", finish);
              wake = null;
              resolve();
            }
            wake = finish;
            signal.addEventListener("abort", finish);
          });
        }
        signal.throwIfAborted();
      }
    };
  }

  function mime(bytes, audio) {
    const tag = i => String.fromCharCode(...bytes.subarray(i, i + 4));
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
    let init, body = false, prev;
    for (let i = 0; i < bytes.length;) {
      valid(i + 8 <= bytes.length);
      const size = view.getUint32(i), type = tag(i + 4);
      valid(size >= 8 && i + size <= bytes.length && (i || type === "ftyp"));
      if (type === "moov") {
        valid(!init && prev === "ftyp");
        init = bytes.subarray(i, i + size);
      }
      if (type === "moof") valid(init && (prev === "moov" || prev === "mdat"));
      if (type === "mdat") { valid(prev === "moof"); body = true; }
      prev = type;
      i += size;
    }
    valid(init && body && (prev === "mdat" || prev === "mfra"));
    // 使用编码器写入 avcC 的 profile、兼容标志和 level。音频固定编码 AAC-LC。
    const config = new TextDecoder("latin1").decode(init);
    const at = config.indexOf("avcC") + 4;
    valid(at > 3 && at + 4 <= init.length && init[at] === 1 && config.includes("avc1") &&
      config.includes("mp4a") === audio);
    const profile = Array.from(init.subarray(at+1, at+4), n => n.toString(16).padStart(2, "0")).join("");
    return 'video/mp4; codecs="avc1.' + profile + (audio ? ', mp4a.40.2"' : '"');
  }

  function ahead(view, pos) {
    const ranges = view.buffered;
    for (let i = 0; i < ranges.length; i++) {
      if (ranges.start(i) <= pos + .002 && ranges.end(i) > pos) return ranges.end(i) - pos;
    }
    return 0;
  }

  function sink(parts, audio, signal, evicted) {
    const media = new MediaSource(), saved = new Map();
    let buffer, type, total = 0;
    const opened = new Promise(resolve => media.addEventListener("sourceopen", resolve, { once: true, signal }));
    function update(action) {
      signal.throwIfAborted();
      return new Promise((resolve, reject) => {
        function finish(e) {
          buffer.removeEventListener("updateend", finish);
          buffer.removeEventListener("error", finish);
          signal.removeEventListener("abort", finish);
          if (e.type === "updateend") resolve();
          else reject(e);
        }
        buffer.addEventListener("updateend", finish);
        buffer.addEventListener("error", finish);
        signal.addEventListener("abort", finish);
        try { action(); } catch (e) { finish(e); }
      });
    }
    async function discard(pos) {
      const candidates = [...saved.keys()].filter(i => parts[i].hi < pos - 1 || parts[i].lo > pos + 8);
      valid(candidates.length);
      const i = candidates.sort((a,b) => Math.abs(parts[b].lo-pos) - Math.abs(parts[a].lo-pos))[0];
      const { lo, hi } = parts[i];
      await update(() => buffer.remove(lo, hi - .0001));
      total -= saved.get(i).size;
      saved.delete(i);
      evicted(i);
    }
    signal.addEventListener("abort", () => {
      saved.clear();
      if (media.readyState === "open" && buffer) {
        if (buffer.updating) {
          try { buffer.abort(); } catch { /* remove 正在执行时只能直接卸载 */ }
        }
        media.removeSourceBuffer(buffer);
      }
    }, { once: true });
    function reconcile() {
      if (!buffer || buffer.updating || signal.aborted) return;
      // 浏览器内存压力下可自行丢帧。不能只凭旧 ACK 判断仍可回看。
      for (const [i, part] of saved) {
        if (ahead(buffer, part.lo + .05) >= part.hi - part.lo - .13) continue;
        total -= part.size;
        saved.delete(i);
        evicted(i);
      }
    }
    return { media, saved, reconcile, async append(info, bytes, position) {
      const { index, lo, size } = info;
      if (saved.has(index)) return;
      await opened;
      signal.throwIfAborted();
      const next = mime(bytes, audio);
      valid(MediaSource.isTypeSupported(next));
      if (!buffer) {
        media.duration = parts.at(-1).hi;
        buffer = media.addSourceBuffer(next);
      } else if (type !== next) buffer.changeType(next);
      type = next;
      while (total + size > 32 * 1024 * 1024 || saved.size >= 20) await discard(position());
      buffer.timestampOffset = lo;
      // edit list 把第一帧 AAC 预滚置于负时间；不能用它覆盖上一段末尾。
      buffer.appendWindowStart = Math.max(0, lo - .00001);
      try { await update(() => buffer.appendBuffer(bytes)); }
      catch (e) {
        if (e.name !== "QuotaExceededError") throw e;
        await discard(position());
        await update(() => buffer.appendBuffer(bytes));
      }
      // 告知解码器冲刷尾帧。以后回看缺段时 append/remove 会重新打开 MSE。
      if (index === parts.length - 1 || saved.has(parts.length - 1)) media.endOfStream();
      valid(ahead(buffer, lo + .05) >= info.hi - lo - .13);
      saved.set(index, info);
      total += size;
    } };
  }

  function checkPart(m, parts, previous) {
    valid(keys(m, ["channel", "side", "unit", "hash", "size", "index", "lo", "hi", "rate", "serial"]) &&
      isId(m.serial) && m.serial > previous && Number.isInteger(m.index) && parts[m.index] &&
      parts[m.index].lo === m.lo && parts[m.index].hi === m.hi && rates.includes(m.rate) && m.size < limit);
  }

  function nextPart(parts, from, end, local, remote) {
    for (let i = from; i <= end; i++) if (!local.has(i) || !remote.has(i)) return i;
    return -1;
  }


  function supports(scope, audio) {
    // 只探测基线能力，实际 SourceBuffer 类型由各段的 avcC 和音轨决定。
    const codecs = audio ? "avc1.42E01E, mp4a.40.2" : "avc1.42E01E";
    return !!scope.MediaSource?.isTypeSupported?.('video/mp4; codecs="' + codecs + '"');
  }

  function start(s, transport) {
    const { media, max, send, request, signal, load, status, guard } = transport;
    const { duration } = s.result, parts = timeline(duration);
    const side = s.host ? "a" : "b", other = s.host ? "b" : "a";
    const el = id => document.getElementById("room-" + id);
    const cap = el("cap"), button = el("pause-transfer"), label = el("transfer-state");
    const mine = sink(parts, s.mine, signal, () => {});
    const remote = sink(parts, s.theirs, signal, i => send("evicted", i));
    const confirmed = new Set(), abr = quality(), pace = pacer();
    let serial = 0, received = 0, incoming, active, expected, ready = false, peerReady = false;
    let paused = false, remotePaused = false, pendingPause = false, verifying = false;
    let target = 0, rate = 1, wanted = -1, sentWant = -1, position = 0, delay = 0;
    let since = now(), lastSpeed = 0, pressure = false, remoteSince = now();
    const requested = new Set();
    const frozen = () => paused || remotePaused || pendingPause;
    const indexOf = pos => pos >= duration ? parts.length - 1 : parts.findIndex(p => p.hi > pos);
    const validIndex = i => Number.isInteger(i) && !!parts[i];
    const budget = () => cap.value === "auto" ? Math.min(8, Math.max(1, abr.speed ? abr.speed * 1.15 : 4)) : +cap.value;
    const views = [...document.querySelectorAll("#duo-screens video")];
    const lead = () => Math.min(...views.map(v => ahead(v, position)));
    const current = () => position;
    function display() {
      const action = paused ? "恢复传输" : "暂停传输";
      if (button.textContent !== action) button.textContent = action;
      const info = mine.saved.get(target);
      const message = pendingPause ? "正在通知队友…" :
        frozen() ? (paused ? "已暂停双方传输" : "队友暂停了传输") + "，仅可播放已缓存部分" :
        !info || !remote.saved.has(target) ? "正在准备第 " + position.toFixed(1) + " 秒附近的画面…" :
          "本机目标码率 " + info.rate + " kbps · 前方已缓冲 " + lead().toFixed(1) + " 秒" +
          (lastSpeed ? " · 对端确认 " + lastSpeed.toFixed(2) + " Mbps" : "");
      if (label.textContent !== message) label.textContent = message;
    }
    function cancel() {
      if (!active || active.finished || active.abort.signal.aborted) return;
      active.abort.abort();
      if (active.started && !signal.aborted) media.send(JSON.stringify({ cancel: active.serial }));
      guard(request)("cancelPart", { serial: active.serial, index: active.index }, signal);
    }
    function schedule(pos, speed, changed, waiting) {
      position = pos;
      rate = speed;
      const i = indexOf(pos);
      valid(validIndex(i));
      if (waiting && i === target && lead() < .2 && !frozen()) abr.stall();
      if (i !== target && changed) {
        delay = now() + 80;
        if (active && active.index !== i) cancel();
      }
      target = i;
      if (sentWant !== i) {
        for (let j = i; j <= Math.min(i+8, parts.length-1); j++) requested.add(j);
        sentWant = i;
        send("want", i);
      }
    }
    function pauseChanged() {
      if (frozen()) cancel();
      remoteSince = since = now();
      display();
    }
    button.addEventListener("click", () => {
      paused = !paused;
      pendingPause = true;
      button.disabled = true;
      send("pauseTransfer", paused);
      pauseChanged();
    }, { signal });
    cap.addEventListener("change", () => pace.set(budget()), { signal });
    button.disabled = el("transfer").hidden = false;
    status("正在准备首批录像…");
    const sources = s.host ? [mine.media, remote.media] : [remote.media, mine.media];
    const playback = load(sources, send, signal, { schedule, frozen, lead });

    playback.loaded.then(guard(() => {
      ready = true;
      send("primed", null);
      if (peerReady) playback.start();
      else status("等待队友缓冲…");
    }));

    async function produce(job, localOnly) {
      const { index, serial } = job, token = job.abort.signal;
      const rateK = abr.choose(budget(), rate);
      const start = now();
      let info;
      do {
        info = await request("prepare", { index, serial, rate: rateK }, token);
        if (info.preparing) await new Promise(resolve => setTimeout(resolve, 65));
        token.throwIfAborted();
      } while (info.preparing);
      const { size, hash } = info;
      const unit = blockSize(budget(), max());
      const meta = { ...info, index, serial, unit, channel: s.channel, side };
      checkPart(meta, parts, serial - 1);
      const local = receiver(s.channel, side, max());
      local.begin({ size, hash, unit, channel: s.channel, side });
      if (!localOnly) {
        job.started = true;
        media.send(JSON.stringify(meta));
      }
      const began = now();
      for (let offset = 0, n = 0; offset < size; offset += unit, n++) {
        const length = Math.min(unit, size - offset);
        if (!localOnly) {
          pressure ||= media.bufferedAmount > 256 * 1024;
          await drain(media, token);
          await pace.wait(token);
        }
        token.throwIfAborted();
        // 先等预算，再发起带新授权复核的读取。读取后无异步等待。
        const data = await request("block", { serial, index, offset, length }, token);
        token.throwIfAborted();
        valid(data.byteLength === length);
        const bytes = packet(hash, n, data);
        local.append(bytes);
        if (!localOnly) {
          media.send(bytes);
          pace.charge(bytes.byteLength);
        }
        since = now();
      }
      job.finished = true;
      if (!localOnly) expected = { meta, began, encode: began - start };
      const verified = await local.finish(true);
      await mine.append(meta, verified.bytes, current);
    }

    async function pump() {
      if (signal.aborted || frozen() || active || expected || now() < delay || wanted < 0) return;
      mine.reconcile();
      if (!verifying) remote.reconcile();
      // 两端请求窗口取交集。拖动时等新窗口到达，不能沿旧位置一路补齐。
      const first = Math.max(target, wanted);
      const last = Math.min(parts.length - 1, Math.min(target, wanted) + Math.ceil(4 * rate));
      const index = nextPart(parts, first, last, mine.saved, confirmed);
      if (index < 0) return;
      const job = active = { index, serial: ++serial, abort: new AbortController() };
      since = now();
      pace.set(budget());
      try { await produce(job, confirmed.has(index)); }
      catch (e) { if (!job.abort.signal.aborted) throw e; }
      finally { active = null; }
    }

    async function receive(data) {
      valid(!verifying);
      remoteSince = now();
      if (typeof data === "string") {
        valid(data.length < 512);
        const m = JSON.parse(data);
        if (keys(m, ["cancel"])) {
          valid(incoming && incoming.meta.serial === m.cancel);
          incoming = null;
          return;
        }
        checkPart(m, parts, received);
        valid(!incoming && requested.has(m.index) && !remote.saved.has(m.index));
        // 队友只有在首段验证通过后才能获得新的播放窗口。
        valid(ready || m.index === 0 || remote.saved.has(m.index - 1));
        const { channel, side, size, hash, unit } = m;
        const r = receiver(s.channel, other, max());
        r.begin({ channel, side, size, hash, unit });
        received = m.serial;
        incoming = { meta: m, r };
      } else {
        valid(incoming);
        if (!incoming.r.append(data)) return;
        verifying = true;
        const { meta, r } = incoming;
        incoming = null;
        const result = await r.finish(true);
        await remote.append(meta, result.bytes, current);
        verifying = false;
        send("ack", { serial: meta.serial, hash: result.hash, size: meta.size });
      }
    }

    function control(type, value) {
      if (type === "want") {
        valid(validIndex(value));
        wanted = value;
      } else if (type === "evicted") {
        valid(validIndex(value) && confirmed.delete(value));
      } else if (type === "ack") {
        valid(expected && keys(value, ["serial", "hash", "size"]));
        const { meta, began, encode } = expected;
        valid(value.serial === meta.serial && value.hash === meta.hash && value.size === meta.size);
        confirmed.add(meta.index);
        const ms = now() - began;
        lastSpeed = meta.size * .008 / Math.max(1, ms);
        // 首段可能先于对方媒体抵达，不能把尚未载入的播放器误判为上行不足。
        const buffered = ready ? lead() : meta.hi - meta.lo;
        abr.ack(meta.size, ms, meta.hi-meta.lo, encode, buffered, rate, pressure, budget());
        pressure = false;
        expected = null;
      } else if (type === "pauseTransfer") {
        valid(typeof value === "boolean" && value !== remotePaused);
        remotePaused = value;
        pauseChanged();
        send("paused", value);
      } else if (type === "paused") {
        valid(pendingPause && value === paused);
        pendingPause = button.disabled = false;
        pauseChanged();
      } else if (type === "primed") {
        valid(!peerReady && value === null);
        peerReady = true;
        if (ready) playback.start();
      } else {
        valid(ready && peerReady);
        playback.receive(type, value);
      }
    }

    schedule(0, 1, false);
    const timer = setInterval(guard(() => {
      if (!frozen() && ((active || expected || !ready || !peerReady) && now() - since > 30000 ||
          incoming && now() - remoteSince > 30000))
        throw Object.assign(Error(), { safe: "分段准备或确认超时，请重新建房。" });
      display();
      return pump();
    }), 100);
    return { receive, control, destroy() {
      clearInterval(timer);
      active?.abort.abort();
      incoming = expected = null;
      el("transfer").hidden = true;
      playback.destroy();
    } };
  }

  const api = { start, supports, timeline, mime, blockSize, pacer, quality, checkPart, nextPart, ahead };
  if (typeof module !== "undefined") module.exports = api;
  else window.duoStream = api;
})();
