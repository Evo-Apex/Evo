// 复盘直连。配对通道只交换一次带候选的 SDP，视频和控制各用一条有序可靠通道。
(() => {
  "use strict";
  const limit = 128 * 1024 * 1024, header = 40;
  const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  const valid = ok => { if (!ok) throw Error("复盘数据无效，已停止分享。"); };
  const keys = (value, names) => value && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every(name => Object.hasOwn(value, name));

  function packet(hash, index, data) {
    const bytes = new Uint8Array(header + data.byteLength);
    bytes.set(hash.match(/../g).map(n => parseInt(n, 16)));
    const view = new DataView(bytes.buffer);
    view.setUint32(32, index);
    view.setUint32(36, data.byteLength);
    bytes.set(new Uint8Array(data), header);
    return bytes.buffer;
  }

  function receiver(channel, side, max) {
    let info, buffer, offset = 0, index = 0;
    return {
      begin(m) {
        valid(!info && keys(m, ["channel", "side", "size", "unit", "hash"]) &&
          m.channel === channel && m.side === side && typeof m.hash === "string" &&
          /^[a-f0-9]{64}$/.test(m.hash) && Number.isInteger(m.size) && m.size > 0 && m.size < limit &&
          Number.isInteger(m.unit) && m.unit >= 4096 && m.unit <= max);
        info = m;
        buffer = new Uint8Array(m.size);
      },
      append(data) {
        valid(buffer && offset < info.size && data instanceof ArrayBuffer);
        const length = Math.min(info.unit, info.size - offset);
        valid(data.byteLength === length + header);
        const view = new DataView(data);
        valid(hex(new Uint8Array(data, 0, 32)) === info.hash &&
          view.getUint32(32) === index && view.getUint32(36) === length);
        buffer.set(new Uint8Array(data, header), offset);
        index++;
        offset += length;
        return offset === info.size;
      },
      async finish(raw = false) {
        valid(buffer && offset === info.size);
        const bytes = buffer;
        buffer = null;
        const hash = hex(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)));
        valid(hash === info.hash);
        if (raw) return { bytes, hash };
        return { blob: new Blob([bytes], { type: "video/mp4" }), hash };
      }
    };
  }

  function drain(channel, signal) {
    if (channel.bufferedAmount <= 256 * 1024) return;
    return new Promise((resolve, reject) => {
      function finish() {
        channel.removeEventListener("bufferedamountlow", finish);
        signal.removeEventListener("abort", finish);
        if (signal.aborted || channel.readyState !== "open") reject(Error());
        else resolve();
      }
      channel.addEventListener("bufferedamountlow", finish);
      signal.addEventListener("abort", finish);
    });
  }

  async function transmit(media, info, unit, read, progress, signal) {
    const parts = [];
    media.send(JSON.stringify({ ...info, unit }));
    for (let offset = 0; offset < info.size; offset += unit) {
      await drain(media, signal);
      signal.throwIfAborted();
      const length = Math.min(unit, info.size - offset);
      // 压力消退后才向本机请求下一块。返回后不再异步排队。
      const data = await read(offset, length);
      signal.throwIfAborted();
      valid(data.byteLength === length && media.readyState === "open");
      media.send(packet(info.hash, parts.length, data));
      parts.push(new Blob([data]));
      progress(offset + length);
    }
    return new Blob(parts, { type: "video/mp4" });
  }

  function connect(s, request, status, progress, load, fail) {
    const { host, channel } = s;
    const side = host ? "a" : "b";
    const pc = new RTCPeerConnection({ iceServers: [] });
    const media = pc.createDataChannel("replay", { negotiated: true, id: 0 });
    const control = pc.createDataChannel("control", { negotiated: true, id: 1 });
    const abort = new AbortController(), { signal } = abort;
    let opened = false, remoteSet = false, incoming, mine, other, localHash, verified;
    let localReady = false, sync, timer, gathering, last = performance.now();
    const started = last;
    let receiving = false, pendingSince = 0, sentSince = 0;
    media.binaryType = "arraybuffer";
    media.bufferedAmountLowThreshold = 64 * 1024;
    const max = () => Math.min(65536, pc.sctp?.maxMessageSize || 65536) - header;
    const stop = message => { if (!signal.aborted) fail(message); };
    const lost = () => stop("直连中断，复盘已结束。请重新建房。");
    const guard = fn => async (...args) => {
      if (signal.aborted) return;
      try { await fn(...args); }
      catch (e) { stop(e.safe || "直连或录像校验失败，已停止分享。请重新建房。"); }
    };

    function send(type, value) {
      if (signal.aborted) return;
      if (control.readyState !== "open" || control.bufferedAmount > 32768) return lost();
      try { control.send(JSON.stringify({ channel, type, value })); }
      catch { lost(); }
    }

    async function ready() {
      if (!mine || !other || signal.aborted || sync) return;
      status("正在载入双视角…");
      sync = load(host ? [mine, other.blob] : [other.blob, mine], send, signal);
      mine = null;
      await sync.loaded;
      signal.throwIfAborted();
      localReady = true;
      status("等待队友准备完成…");
      send("ready", other.hash);
      other = null;
      if (verified) sync.start();
    }

    async function prepare() {
      status("当前环境不支持流式播放，正在准备完整选段…");
      let info;
      do {
        info = await request("prepare", {}, signal);
        if (info.preparing) await new Promise(resolve => { timer = setTimeout(resolve, 250); });
        signal.throwIfAborted();
      } while (info.preparing);
      const { size, hash } = info;
      valid(size > 0 && size < limit && max() >= 4096);
      localHash = hash;
      sentSince = performance.now();
      status("正在互传录像…");
      mine = await transmit(media, { channel, side, size, hash }, max(),
        (offset, length) => request("block", { offset, length }, signal),
        n => {
          sentSince = n < size ? performance.now() : 0;
          progress("发送", n, size);
        }, signal);
      await ready();
    }

    let stream, remoteCapability, whole = false, wholeReady = false;
    const supported = !!window.duoStream?.supports(window, s.mine || s.theirs);
    function negotiate() {
      if (!opened || remoteCapability === undefined) return;
      if (supported && remoteCapability) {
        stream = window.duoStream.start(s, { media, max, send, request, signal, load, status, guard });
      } else {
        whole = true;
        send("whole", null);
        if (wholeReady) guard(prepare)();
      }
    }
    function open() {
      if (opened || signal.aborted || pc.connectionState !== "connected" ||
          [control, media].some(c => c.readyState !== "open")) return;
      opened = true;
      last = performance.now();
      send("stream", supported);
      negotiate();
    }
    media.onopen = control.onopen = open;
    media.onclose = control.onclose = media.onerror = control.onerror = lost;
    pc.onconnectionstatechange = () => {
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) lost();
      else open();
    };
    let size, received = 0;
    media.onmessage = guard(async ({ data }) => {
      if (stream) return stream.receive(data);
      valid(whole);
      if (typeof data === "string") {
        valid(!receiving && data.length < 512);
        receiving = true;
        pendingSince = performance.now();
        const m = JSON.parse(data);
        incoming = receiver(channel, host ? "b" : "a", max());
        incoming.begin(m);
        size = m.size;
        return;
      }
      const complete = incoming.append(data);
      pendingSince = complete ? 0 : performance.now();
      received += data.byteLength - header;
      progress("接收", received, size);
      if (complete) {
        status("正在验证队友录像…");
        other = await incoming.finish();
        incoming = null;
        signal.throwIfAborted();
        if (!mine) status("队友录像已验证，正在准备本机录像…");
        await ready();
      }
    });

    control.onmessage = guard(({ data }) => {
      valid(typeof data === "string" && data.length < 1024);
      const m = JSON.parse(data);
      valid(keys(m, ["channel", "type", "value"]) && m.channel === channel);
      last = performance.now();
      if (m.type === "beat" && m.value === null) return;
      if (m.type === "leave" && m.value === null) return stop("队友已退出，复盘已结束。");
      if (m.type === "stream") {
        valid(remoteCapability === undefined && typeof m.value === "boolean");
        remoteCapability = m.value;
        return negotiate();
      }
      if (stream) return stream.control(m.type, m.value);
      if (m.type === "whole") {
        valid(remoteCapability !== undefined && !(remoteCapability && supported) && !wholeReady && m.value === null);
        wholeReady = true;
        if (whole) guard(prepare)();
        return;
      }
      if (m.type === "ready") {
        valid(localHash && m.value === localHash && !verified);
        verified = true;
        if (localReady) sync.start();
        return;
      }
      valid(localReady && verified);
      sync.receive(m.type, m.value);
    });

    async function publish() {
      await pc.setLocalDescription();
      signal.throwIfAborted();
      if (pc.iceGatheringState !== "complete") await new Promise(resolve => {
        gathering = resolve;
        pc.onicegatheringstatechange = () => {
          if (pc.iceGatheringState === "complete") resolve();
        };
      });
      signal.throwIfAborted();
      await request("signal", { sdp: pc.localDescription.sdp }, signal);
    }
    const accept = guard(async sdp => {
      if (!sdp || remoteSet) return;
      remoteSet = true;
      await pc.setRemoteDescription({ type: host ? "answer" : "offer", sdp });
      if (!host && !signal.aborted) await publish();
    });
    const watchdog = setInterval(() => {
      const now = performance.now();
      if (!opened) {
        if (now - started > 25000) stop("无法建立直连，请检查网络后重新建房。未使用中继。");
        return;
      }
      if (now - last > 6000) return lost();
      if ([sentSince, pendingSince].some(t => t && now - t > 30000)) return stop("录像传输停滞，请重新建房。");
      if (!stream && !wholeReady && now - started > 30000) return lost();
      if (!stream && !(localReady && verified) && now - started > 480000) return stop("准备或传输超时，请缩短选段。");
      send("beat", null);
    }, 1000);
    status("正在建立直连…");
    if (host) guard(publish)();
    return { accept, close() {
      if (control.readyState === "open") {
        try { control.send(JSON.stringify({ channel, type: "leave", value: null })); } catch {}
      }
      abort.abort();
      clearInterval(watchdog);
      clearTimeout(timer);
      gathering?.();
      stream?.destroy();
      sync?.destroy();
      incoming = mine = other = sync = null;
      control.onmessage = media.onmessage = pc.onicegatheringstatechange = null;
      media.close();
      control.close();
      pc.close();
    } };
  }

  const api = { connect, keys, valid, drain, receiver, transmit, packet };
  if (typeof module !== "undefined") module.exports = api;
  else window.duoPeer = api;
})();
