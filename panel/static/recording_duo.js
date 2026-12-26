// 工具页双视角复盘 媒体来源由页面管理 控制器只认两路媒体和以秒为单位的共同区间
(function () {
  "use strict";

  const MAX_SECONDS = 300;
  const FRAME_SECONDS = 1 / 30;
  const THROTTLE_MS = 180;

  const EVENT_META = {
    knocked: { label: "倒地", cls: "ev-knocked", weight: 4 },
    dead: { label: "成盒", cls: "ev-dead", weight: 4 },
    champion: { label: "吃鸡", cls: "ev-champion", weight: 4 },
    kill: { label: "击杀", cls: "ev-kill", weight: 3 },
    knock: { label: "击倒", cls: "ev-knock", weight: 2 },
    assist_knock: { label: "助攻击倒", cls: "ev-assist-knock", weight: 1 },
    assist: { label: "助攻", cls: "ev-assist", weight: 1 },
    revived: { label: "被扶起", cls: "ev-revived", weight: 2 },
    respawned: { label: "被复活", cls: "ev-respawned", weight: 2 }
  };

  function reviewWindow(durationA, durationB, start, length, offset) {
    // 只容忍秒数加减产生的浮点误差
    const epsilon = 1e-9;
    if (![durationA, durationB, start, length, offset].every(Number.isFinite) ||
        start < 0 || length < 30 || length > MAX_SECONDS || start + length > durationA + epsilon) return null;
    // B 晚开录时偏移为正 不能为凑满 30 秒把用户选段往外扩
    const a = Math.max(start, offset);
    const b = a - offset;
    const overlap = Math.min(length - (a - start), durationB - b);
    if (overlap < 30 - epsilon) return null;
    return { a, b, duration: Math.max(30, overlap) };
  }

  function lockOffset(timeA, timeB) {
    if (!Number.isFinite(timeA) || !Number.isFinite(timeB)) return null;
    return +(timeA - timeB).toFixed(6);
  }

  function alignPayload(sourceA, sourceB, start, length, timeA, timeB, currentOffset) {
    const payload = { a: sourceA.id, b: sourceB.id, start, length };
    if (!sourceA.hasMeta || !sourceB.hasMeta) {
      const locked = lockOffset(timeA, timeB);
      payload.anchor = locked !== null ? locked : (Number.isFinite(currentOffset) ? currentOffset : 0);
    }
    return payload;
  }

  function createThrottle(fn, waitMs = THROTTLE_MS) {
    let last = 0;
    let timer = null;
    let pendingArgs = null;
    function invoke(args) {
      last = Date.now();
      fn(...args);
    }
    function wrapped(...args) {
      const nowMs = Date.now();
      const remain = waitMs - (nowMs - last);
      if (remain <= 0) {
        if (timer) {
          clearTimeout(timer);
          timer = null;
          pendingArgs = null;
        }
        invoke(args);
      } else {
        pendingArgs = args;
        if (!timer) {
          timer = setTimeout(() => {
            timer = null;
            const queued = pendingArgs;
            pendingArgs = null;
            if (queued) invoke(queued);
          }, remain);
        }
      }
    }
    wrapped.cancel = () => {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      pendingArgs = null;
    };
    return wrapped;
  }

  function stepFrame(pos, dir, duration, fps = 30) {
    if (![pos, dir, duration, fps].every(Number.isFinite) || duration <= 0 || fps <= 0) return 0;
    const next = pos + (dir > 0 ? 1 : -1) / fps;
    return +Math.max(0, Math.min(duration, next)).toFixed(6);
  }

  function cycleFocusMode(current) {
    if (current === "split") return "focus-a";
    if (current === "focus-a") return "focus-b";
    return "split";
  }

  function sanitizeEvents(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    for (const item of raw) {
      if (out.length >= 256) break;
      if (!item || typeof item !== "object") continue;
      if (!Object.prototype.hasOwnProperty.call(EVENT_META, item.kind)) continue;
      const t = Number(item.t);
      if (!Number.isFinite(t) || t < 0) continue;
      out.push({ t: +t.toFixed(3), kind: item.kind });
    }
    return out.sort((x, y) => x.t - y.t);
  }

  // 将 A 与 B 视角战况事件按 18 秒窗口聚类为最多 5 个交火波次
  function clusterWaves(eventsA, eventsB, durationA, offset = 0, maxWaves = 5) {
    if (!Number.isFinite(durationA) || durationA < 30) return [];
    const combined = [];
    for (const ev of sanitizeEvents(eventsA)) {
      if (ev.t <= durationA) combined.push({ t: ev.t, kind: ev.kind, side: "a" });
    }
    const shift = Number.isFinite(offset) ? offset : 0;
    for (const ev of sanitizeEvents(eventsB)) {
      const mapped = ev.t + shift;
      if (mapped >= 0 && mapped <= durationA) combined.push({ t: +mapped.toFixed(3), kind: ev.kind, side: "b" });
    }
    if (!combined.length) return [];
    combined.sort((x, y) => x.t - y.t);
    const groups = [];
    for (const ev of combined) {
      const last = groups[groups.length - 1];
      if (last && ev.t - last.end <= 18) {
        last.end = ev.t;
        last.events.push(ev);
      } else {
        groups.push({ start: ev.t, end: ev.t, events: [ev] });
      }
    }
    const scored = groups.map(g => {
      let score = 0;
      let kills = 0;
      let knocked = 0;
      let champ = false;
      for (const e of g.events) {
        score += EVENT_META[e.kind]?.weight || 1;
        if (e.kind === "kill" || e.kind === "knock") kills++;
        if (e.kind === "knocked" || e.kind === "dead") knocked++;
        if (e.kind === "champion") champ = true;
      }
      const center = (g.start + g.end) / 2;
      const winLen = Math.min(MAX_SECONDS, Math.max(30, Math.min(60, Math.floor(durationA))));
      const winStart = +Math.max(0, Math.min(durationA - winLen, center - winLen / 2)).toFixed(1);
      const tags = [];
      if (champ) tags.push("吃鸡");
      if (kills) tags.push(kills + "击倒/杀");
      if (knocked) tags.push(knocked + "倒地");
      if (!tags.length) tags.push(g.events.length + "事件");
      return { start: winStart, length: winLen, center: +center.toFixed(1), score, count: g.events.length, summary: tags.join("·") };
    });
    const top = scored.sort((a, b) => b.score - a.score || a.center - b.center).slice(0, maxWaves);
    return top.sort((a, b) => a.center - b.center);
  }

  function createPlayer(a, b, render, fail) {
    const pair = [a, b];
    const listeners = new AbortController();
    let span = null, pos = 0, rate = 1, playing = false, running = false;
    let frame, timeout, generation = 0;

    function paint() {
      render({ pos, playing, rate, waiting: playing && !running, duration: span?.duration || 0 });
    }

    function stop() {
      generation++;
      cancelAnimationFrame(frame);
      clearTimeout(timeout);
      running = false;
      for (const v of pair) {
        v.pause();
        v.playbackRate = rate;
      }
    }

    function syncPosition() {
      if (Math.abs(a.currentTime - span.a - pos) > 0.001) a.currentTime = span.a + pos;
      if (Math.abs(b.currentTime - span.b - pos) > 0.001) b.currentTime = span.b + pos;
    }

    function ready() {
      return pair.every(v => !v.seeking && v.readyState >= 3);
    }

    function resume() {
      if (!playing || running || !ready()) return;
      clearTimeout(timeout);
      running = true;
      const current = generation;
      Promise.all(pair.map(v => v.play())).catch(() => {
        if (current === generation) fail("无法同步播放，请重新选择录像。");
      });
      frame = requestAnimationFrame(tick);
      paint();
    }

    function cue() {
      stop();
      syncPosition();
      if (playing) {
        timeout = setTimeout(() => fail("等待录像超时，请检查文件后重试。"), 15000);
        if (ready()) return resume();
      }
      paint();
    }

    function command(change) {
      if (!span) return;
      const next = change.pos ?? pos;
      const speed = change.rate ?? rate;
      if (!Number.isFinite(next) || ![0.5, 1, 1.5, 2].includes(speed) ||
          ("playing" in change && typeof change.playing !== "boolean")) return;
      pos = Math.max(0, Math.min(next, span.duration));
      rate = speed;
      playing = (change.playing ?? playing) && pos < span.duration;
      cue();
    }

    function tick() {
      if (!running) return;
      if (a.ended || b.ended || a.currentTime >= span.a + span.duration) {
        command({ playing: false, pos: span.duration });
        return;
      }
      if (!ready()) return cue();
      pos = Math.max(0, a.currentTime - span.a);
      // A 是基准 小偏差微调 B 大偏差两路暂停重新定位
      const drift = span.b + pos - b.currentTime;
      if (Math.abs(drift) > 0.12) return cue();
      const trim = Math.abs(drift) < 0.015 ? 0 : Math.max(-0.05, Math.min(0.05, drift));
      if (Math.abs(b.playbackRate - rate - trim) > 0.002) b.playbackRate = rate + trim;
      paint();
      frame = requestAnimationFrame(tick);
    }

    for (const v of pair) {
      const options = { signal: listeners.signal };
      v.addEventListener("waiting", () => { if (running && !ready()) cue(); }, options);
      v.addEventListener("canplay", resume, options);
      v.addEventListener("seeked", resume, options);
      v.addEventListener("ended", () => {
        if (running && v.ended) command({ playing: false, pos: span.duration });
      }, options);
    }
    return {
      command,
      pause() {
        if (!playing && !running) return;
        playing = false;
        stop();
        paint();
      },
      setWindow(next, time = a.currentTime) {
        span = next;
        if (span) {
          command({ playing: false, pos: time >= span.a && time < span.a + span.duration ? time - span.a : 0 });
        } else {
          playing = false;
          pos = 0;
          stop();
          paint();
        }
      },
      destroy() {
        listeners.abort();
        span = null;
        playing = false;
        stop();
      }
    };
  }

  if (typeof document === "undefined") {
    module.exports = {
      EVENT_META,
      reviewWindow,
      createPlayer,
      lockOffset,
      alignPayload,
      createThrottle,
      stepFrame,
      cycleFocusMode,
      clusterWaves,
      sanitizeEvents
    };
    return;
  }

  const byId = id => document.getElementById("duo-" + id);
  const page = byId("page");
  const fullscreen = byId("fullscreen");
  const layoutToggle = byId("layout-toggle");
  const controls = byId("controls");
  const transport = byId("transport");
  const videos = [byId("video-a"), byId("video-b")];
  const [a, b] = videos;
  const stages = [byId("stage-a"), byId("stage-b")];
  const empties = [byId("empty-a"), byId("empty-b")];
  const metas = [byId("meta-a"), byId("meta-b")];
  const packBadges = [byId("pack-badge-a"), byId("pack-badge-b")];
  const scrubRows = [byId("scrub-row-a"), byId("scrub-row-b")];
  const scrubs = [byId("scrub-a"), byId("scrub-b")];
  const times = [byId("time-a"), byId("time-b")];
  const pickLibBtns = [byId("pick-lib-a"), byId("pick-lib-b")];
  const pickExtBtns = [byId("pick-ext-a"), byId("pick-ext-b")];
  const pickerDialog = byId("picker-dialog");
  const pickerTitle = byId("picker-title");
  const pickerSearch = byId("picker-search");
  const pickerClose = byId("picker-close");
  const pickerGrid = byId("picker-grid");
  const pickerEmpty = byId("picker-empty");
  const pickerEmptyText = byId("picker-empty-text");
  const pickerPickExt = byId("picker-pick-ext");
  const pickerCards = [...(pickerGrid?.querySelectorAll(".duo-pick-card") || [])];

  const start = byId("start");
  const startBar = byId("start-bar");
  const length = byId("length");
  const offset = byId("offset");
  const offsetPill = byId("offset-pill");
  const offsetWrap = byId("offset-wrap");
  const seek = byId("seek");
  const trackA = byId("track-a");
  const trackB = byId("track-b");
  const wavesEl = byId("waves");
  const play = byId("play");
  const speed = byId("rate");
  const status = byId("status");
  const align = byId("align");
  const lockNow = byId("lock-now");
  const result = byId("result");
  const match = byId("match");
  const matches = byId("matches");
  const retry = byId("retry");
  const waiting = byId("waiting");
  const clockEl = byId("clock");
  const audioSeg = byId("audio-seg");
  const audioBtns = [...(audioSeg?.querySelectorAll("[data-duo-audio]") || [])];

  const csrfToken = page.dataset.token || align.dataset.token || "";
  const pickUrl = page.dataset.pickUrl || "";
  const releaseUrl = page.dataset.releaseUrl || "";
  const hint = result.textContent;
  const baseEmptyText = pickerEmptyText ? pickerEmptyText.textContent : "";

  let sources = [null, null];
  let pickerSide = 0;
  let player, state, pending, loadTimer, dragging;
  let selectedA;
  let analysis;
  let vlanMode = false;
  let vlanHooks = null;
  let applyingRemoteSync = false;
  let focusMode = "split";
  let activeSpan = null;
  let objectUrls = [];

  function clock(time) {
    const safe = Number.isFinite(time) && time >= 0 ? time : 0;
    const tenths = Math.round(safe * 10);
    return Math.floor(tenths / 600) + ":" + String(Math.floor(tenths / 10) % 60).padStart(2, "0") + "." + tenths % 10;
  }

  function formatOffset(val) {
    if (!Number.isFinite(val)) return "偏移 --";
    if (Math.abs(val) < 0.005) return "偏移 0.00s";
    return "偏移 " + (val > 0 ? "+" : "") + val.toFixed(2) + "s";
  }

  function updateOffsetPill() {
    if (offsetPill) offsetPill.textContent = formatOffset(offset.valueAsNumber);
  }

  function setFocusMode(next) {
    focusMode = next === "focus-a" || next === "focus-b" ? next : "split";
    page.classList.toggle("duo-focus-a", focusMode === "focus-a");
    page.classList.toggle("duo-focus-b", focusMode === "focus-b");
    if (layoutToggle) {
      layoutToggle.textContent = focusMode === "split" ? "大屏聚焦" : (focusMode === "focus-a" ? "A 大屏 · 切 B" : "B 大屏 · 回并排");
    }
  }

  function alignLabel() {
    if (sources[0] && sources[1] && (!sources[0].hasMeta || !sources[1].hasMeta)) {
      return "智能对齐当前画面";
    }
    return "一键自动对齐";
  }

  function setAudio(mode) {
    a.muted = mode !== "a";
    b.muted = mode !== "b";
    for (const btn of audioBtns) {
      const on = btn.dataset.duoAudio === mode;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    }
  }

  function renderTrackDots(container, events, sideLabel, baseOffset, spanDuration) {
    if (!container) return;
    container.textContent = "";
    if (!spanDuration || spanDuration <= 0 || !Array.isArray(events) || !events.length) return;
    for (const ev of events) {
      const rel = ev.t - baseOffset;
      if (rel < -0.2 || rel > spanDuration + 0.2) continue;
      const clamped = Math.max(0, Math.min(spanDuration, rel));
      const meta = EVENT_META[ev.kind];
      if (!meta) continue;
      const dot = document.createElement("button");
      dot.type = "button";
      dot.className = "duo-ev-dot " + meta.cls;
      dot.style.left = ((clamped / spanDuration) * 100).toFixed(3) + "%";
      dot.title = sideLabel + " · " + meta.label + " · " + clock(clamped);
      dot.setAttribute("aria-label", dot.title);
      dot.onclick = () => {
        if (!player) return;
        player.command({ pos: clamped });
        emitVlanCommand("seek", { pos: clamped });
      };
      container.append(dot);
    }
  }

  function renderEventTracks(span) {
    activeSpan = span || null;
    if (!span) {
      if (trackA) trackA.textContent = "";
      if (trackB) trackB.textContent = "";
      return;
    }
    renderTrackDots(trackA, sources[0]?.events, "视角 A", span.a, span.duration);
    renderTrackDots(trackB, sources[1]?.events, "视角 B", span.b, span.duration);
  }

  function renderWaves() {
    if (!wavesEl) return;
    wavesEl.textContent = "";
    const durA = Number.isFinite(a?.duration) && a.duration >= 30 ? a.duration : (sources[0]?.duration || 0);
    const list = clusterWaves(sources[0]?.events, sources[1]?.events, durA, offset.valueAsNumber, 5);
    if (!list.length) {
      wavesEl.hidden = true;
      return;
    }
    const lbl = document.createElement("span");
    lbl.className = "duo-waves-label";
    lbl.textContent = "交火波次";
    wavesEl.append(lbl);
    list.forEach((wave, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "duo-wave-pill num";
      btn.textContent = "波次 " + (idx + 1) + " · " + clock(wave.center) + "（" + wave.summary + "）";
      btn.onclick = () => {
        start.value = wave.start;
        length.value = wave.length;
        updateWindow(true);
        const jumpPos = Math.max(0, wave.center - (activeSpan?.a || wave.start));
        if (player && activeSpan) {
          player.command({ pos: Math.min(activeSpan.duration, jumpPos) });
          emitVlanCommand("seek", { pos: Math.min(activeSpan.duration, jumpPos) });
        }
      };
      wavesEl.append(btn);
    });
    wavesEl.hidden = false;
  }

  function updateMetaLabels() {
    for (let i = 0; i < 2; i++) {
      const src = sources[i];
      if (!src) {
        metas[i].textContent = "未选择录像";
        metas[i].title = "";
      } else {
        const parts = [src.title];
        if (src.subtitle) parts.push(src.subtitle);
        else if (src.clock) parts.push(src.clock);
        const text = parts.join(" · ");
        metas[i].textContent = text;
        metas[i].title = text;
      }
      if (packBadges[i]) {
        if (src && src.isPack) {
          packBadges[i].textContent = src.hasMeta ? "已载入队友复盘包 · 支持一键精准对齐" : "已载入队友复盘包";
          packBadges[i].hidden = false;
        } else {
          packBadges[i].hidden = true;
        }
      }
    }
    const extA = sources[0]?.kind === "external";
    const vlanA = vlanMode || sources[0]?.kind === "vlan";
    match.disabled = !sources[0] || extA || vlanA || !!analysis;
    match.title = vlanA
      ? "虚拟局域网联机模式请先选择各自视角并确认共享"
      : extA ? "自动查找同局仅支持从本机录像库选择的视角 A" : "";
  }

  function updateScrub(i) {
    const v = videos[i];
    if (!scrubs[i] || !times[i] || !sources[i]) return;
    const t = Number.isFinite(v.currentTime) ? v.currentTime : 0;
    scrubs[i].value = t;
    times[i].textContent = clock(t);
  }

  function parseCardEvents(raw) {
    if (!raw) return [];
    try {
      return sanitizeEvents(JSON.parse(raw));
    } catch {
      return [];
    }
  }

  function librarySourceFromCard(card) {
    return {
      kind: "library",
      id: card.dataset.id,
      url: card.dataset.url,
      title: card.dataset.title || card.dataset.id,
      subtitle: card.dataset.subtitle || "",
      clock: card.dataset.clock || "",
      duration: Number(card.dataset.duration) || 0,
      events: parseCardEvents(card.dataset.events),
      hasMeta: true,
      isPack: false
    };
  }

  function request(data, button = align) {
    return fetch(button.dataset.url, {
      method: "POST",
      body: new URLSearchParams({ token: csrfToken, ...data }),
      keepalive: !!data.cancel,
      signal: AbortSignal.timeout(10000)
    });
  }

  function releaseExternal(extId) {
    if (!extId || !releaseUrl) return;
    fetch(releaseUrl, {
      method: "POST",
      body: new URLSearchParams({ token: csrfToken, ext_id: extId }),
      keepalive: true
    }).catch(() => {});
  }

  function releaseAllExternals() {
    for (let i = 0; i < 2; i++) {
      if (sources[i]?.kind === "external" && sources[i].extId) {
        releaseExternal(sources[i].extId);
        sources[i] = null;
      }
    }
  }

  function cancelJob(job, button) {
    if (job) request({ job, cancel: 1 }, button).catch(() => {});
  }

  function resetAnalysis(message = hint) {
    if (analysis) {
      clearTimeout(analysis.timer);
      cancelJob(analysis.job, analysis.button);
      analysis = null;
    }
    matches.hidden = true;
    matches.textContent = "";
    match.textContent = "自动查找同局";
    const extA = sources[0]?.kind === "external";
    const vlanA = vlanMode || sources[0]?.kind === "vlan";
    match.disabled = !sources[0] || extA || vlanA;
    align.disabled = !(sources[0] && sources[1]) || vlanA;
    align.textContent = alignLabel();
    result.classList.remove("duo-result-upgrade");
    result.textContent = message;
  }

  function renderUpgradeNotice(msg, updateUrl) {
    status.textContent = msg;
    result.textContent = "";
    result.classList.add("duo-result-upgrade");
    const span = document.createElement("span");
    span.className = "duo-upgrade-text";
    span.textContent = msg + " ";
    result.append(span);
    if (typeof updateUrl === "string" && updateUrl.startsWith("/") && !updateUrl.startsWith("//")) {
      const link = document.createElement("a");
      link.className = "duo-upgrade-link";
      link.href = updateUrl;
      link.setAttribute("href", updateUrl);
      link.textContent = "前往「设置 → 更新」升级 Evo";
      result.append(link);
    }
  }

  function showMatches(data) {
    const messages = {
      none: "当前没有找到可参与复盘的同局整局录像。",
      clips: "未找到可用整局。双视角复盘仅支持整局录像，高光和剪辑不可用。",
      short: "双方共同录像不足 30 秒，请重新选段。",
      unconfirmed: "音画证据不足或冲突，无法确认同局。可手动选择 B 并调整偏移。",
      partial: (data.timeout ? "搜索超时" : "搜索未完成") + "，尚有 " + (data.total - data.checked) +
        " 份未核对成功。可手动选择或重试。",
      multiple: "有多份通过核对的录像，请选择要预览的 B。"
    };
    resetAnalysis(messages[data.state]);
    for (const item of data.matches) {
      const card = pickerCards.find(c => c.dataset.id === item.id);
      if (!card) {
        result.textContent = "录像列表已变化，请刷新后重试。";
        continue;
      }
      const label = [card.dataset.title, card.dataset.subtitle, card.dataset.clock].filter(Boolean).join(" · ");
      function preview() {
        assignSource(1, librarySourceFromCard(card), { ...item, versions: [data.version, item.version] });
      }
      if (data.state === "unique") return preview();
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn duo-soft-btn";
      button.textContent = label + " · " + item.method + " · A " +
        clock(item.a) + " – " + clock(item.a + item.duration);
      button.onclick = preview;
      matches.append(button);
      matches.hidden = false;
    }
  }

  async function analyze(task) {
    try {
      const response = await request(task.params, task.button);
      if (!response.ok) {
        if (task === analysis && task.button === match && [404, 409].includes(response.status)) {
          return fail("录像或权限已变化，或查找已失效。请重新选择。");
        }
        throw new Error();
      }
      const data = await response.json();
      if (task !== analysis) return cancelJob(data.job, task.button);
      if (data.job) {
        if (data.total) result.textContent = "正在核对候选，已核对 " + data.checked + " / " + data.total + " 份…";
        task.job = task.params.job = data.job;
        task.timer = setTimeout(() => analyze(task), 300);
        return;
      }
      analysis = null;
      if (data.stale) return fail(data.error);
      if (data.error) return resetAnalysis(data.error);
      if (task.button === match) return showMatches(data);
      if (!reviewWindow(a.duration, b.duration, start.valueAsNumber, length.valueAsNumber, data.offset)) {
        return resetAnalysis("对齐后共同录像不足 30 秒，已保留原偏移。");
      }
      offset.value = data.offset;
      updateOffsetPill();
      updateWindow(true);
      result.textContent = "已按" + data.method + "对齐，B 偏移 " + data.offset + " 秒。仍可手动微调。";
    } catch {
      if (task === analysis) resetAnalysis("无法完成分析，请检查录像和账号后重试。已保留原偏移。");
    }
  }

  function emitVlanCommand(action, extra = {}) {
    if (applyingRemoteSync || !vlanHooks?.onCommand) return;
    vlanHooks.onCommand({
      action,
      pos: state?.pos || 0,
      rate: state?.rate || 1,
      start: start.valueAsNumber,
      length: length.valueAsNumber,
      offset: offset.valueAsNumber,
      ...extra
    });
  }

  function emitVlanWindow() {
    if (applyingRemoteSync || !vlanHooks?.onCommand || !player) return;
    if (!reviewWindow(a.duration, b.duration, start.valueAsNumber, length.valueAsNumber, offset.valueAsNumber)) return;
    emitVlanCommand("seek", { pos: state?.pos || 0 });
  }

  // 对滑块连续拖动做 180ms 节流 防止直连同步风暴
  const emitVlanWindowThrottled = createThrottle(emitVlanWindow, THROTTLE_MS);

  function begin(button) {
    if (vlanMode || sources[0]?.kind === "vlan") {
      return resetAnalysis("直连模式已按带时区开录时间自动估算初始偏移，可按当前画面锁定或使用 , / . 逐帧微调。");
    }
    if (analysis) return resetAnalysis("已取消，保留原偏移。");
    if (!sources[0]) return resetAnalysis("请先选择视角 A 的录像。");
    const search = button === match;
    if (search && sources[0].kind === "external") {
      return resetAnalysis("自动查找同局仅支持从本机录像库选择的视角 A。");
    }
    if (!search && !sources[1]) return resetAnalysis("请先选择视角 B 的录像。");
    const from = start.valueAsNumber;
    const seconds = length.valueAsNumber;
    if (!reviewWindow(a.duration, a.duration, from, seconds, 0)) {
      return resetAnalysis("请在 A 的录像内选择 30 秒至 5 分钟。");
    }
    const timeA = a.currentTime, timeB = b.currentTime;
    player?.pause();
    resetAnalysis(search ? "正在筛选整局录像…" : "正在分析两份录像…");
    button.textContent = search ? "取消查找" : "取消对齐";
    (search ? align : match).disabled = true;
    const params = search
      ? { a: sources[0].id, start: from, length: seconds }
      : alignPayload(sources[0], sources[1], from, seconds, timeA, timeB, offset.valueAsNumber);
    analysis = { params, button };
    analyze(analysis);
  }

  match.onclick = () => begin(match);
  align.onclick = () => begin(align);

  function render(next) {
    if (!state || next.waiting !== state.waiting || next.playing !== state.playing ||
        next.duration !== state.duration || next.rate !== state.rate ||
        (next.pos >= next.duration) !== (state.pos >= state.duration)) {
      play.textContent = next.playing ? "暂停" : next.pos >= next.duration ? "重播" : "播放";
      waiting.hidden = !next.waiting;
      speed.value = next.rate;
      seek.max = next.duration;
    }
    if (!state || next.duration !== state.duration || Math.round(state.pos * 10) !== Math.round(next.pos * 10)) {
      clockEl.textContent = clock(next.pos) + " / " + clock(next.duration);
    }
    if (!dragging) seek.value = next.pos;
    updateScrub(0);
    updateScrub(1);
    state = next;
    vlanHooks?.onPosition?.({
      pos: next.pos,
      rate: next.rate,
      waiting: next.waiting,
      playing: next.playing,
      timeA: activeSpan ? activeSpan.a + next.pos : next.pos,
      timeB: activeSpan ? activeSpan.b + next.pos : next.pos
    });
  }

  function updateWindow(previewStart = false) {
    resetAnalysis(vlanMode && sources[0]?.kind === "vlan"
      ? "直连模式已按带时区开录时间自动估算初始偏移，可按当前画面锁定或使用 , / . 逐帧微调。"
      : hint);
    updateOffsetPill();
    if (!sources[0]) return;
    const durA = Number.isFinite(a.duration) && a.duration > 0 ? a.duration : sources[0].duration;
    const durB = Number.isFinite(b.duration) && b.duration > 0 ? b.duration : (sources[1]?.duration || 0);
    if (length.valueAsNumber >= 30 && length.valueAsNumber <= MAX_SECONDS) {
      start.max = startBar.max = Math.max(0, durA - length.valueAsNumber);
    }
    startBar.value = start.value;
    if (!player) {
      if (reviewWindow(durA, durA, start.valueAsNumber, length.valueAsNumber, 0)) {
        a.currentTime = start.valueAsNumber;
        updateScrub(0);
        status.textContent = sources[0].kind === "external"
          ? "已载入视角 A，请选择视角 B。"
          : "已选择 A，可自动查找或手动选择 B。";
      } else {
        status.textContent = "请在 A 的录像内选择 30 秒至 5 分钟。";
      }
      renderEventTracks(null);
      renderWaves();
      return;
    }
    const span = reviewWindow(durA, durB, start.valueAsNumber, length.valueAsNumber, offset.valueAsNumber);
    transport.disabled = fullscreen.disabled = !span;
    player.setWindow(span, previewStart ? span?.a : a.currentTime);
    updateScrub(0);
    updateScrub(1);
    renderEventTracks(span);
    renderWaves();
    if (span) {
      status.textContent = "共同区间 " + clock(span.duration) + "　A " + clock(span.a) + " – " +
        clock(span.a + span.duration) + "　B " + clock(span.b) + " – " + clock(span.b + span.duration);
    } else {
      status.textContent = "请在 A 内选取 30 秒至 5 分钟，并调整偏移，确保双方共同覆盖至少 30 秒。";
    }
  }

  function revokeObjectUrls() {
    for (const u of objectUrls) {
      try { URL.revokeObjectURL(u); } catch { /* 忽略已释放 URL */ }
    }
    objectUrls = [];
  }

  function releaseMedia() {
    emitVlanWindowThrottled.cancel();
    resetAnalysis();
    clearTimeout(loadTimer);
    pending?.abort();
    player?.destroy();
    player = pending = state = dragging = activeSpan = null;
    for (let i = 0; i < 2; i++) {
      const v = videos[i];
      v.muted = true;
      v.pause();
      v.removeAttribute("src");
      v.load();
      v.hidden = true;
      empties[i].hidden = false;
      scrubRows[i].hidden = true;
    }
    revokeObjectUrls();
    renderEventTracks(null);
    if (wavesEl) {
      wavesEl.textContent = "";
      wavesEl.hidden = true;
    }
    if (document.fullscreenElement === page) document.exitFullscreen().catch(() => {});
    controls.hidden = fullscreen.hidden = true;
    setAudio("mute");
  }

  function fail(message) {
    releaseMedia();
    status.textContent = message;
    retry.hidden = !(sources[0] || sources[1]);
  }

  function assignSource(side, nextSource, found = null) {
    const prev = sources[side];
    if (prev?.kind === "external" && prev.extId && prev.extId !== nextSource?.extId) {
      releaseExternal(prev.extId);
    }
    sources[side] = nextSource;
    const other = 1 - side;
    if (nextSource && sources[other]?.kind === "library" && nextSource.kind === "library" &&
        sources[other].id === nextSource.id) {
      sources[other] = null;
    }
    updateMetaLabels();
    select(found);
  }

  function select(found = null, opts = {}) {
    releaseMedia();
    retry.hidden = true;
    updateMetaLabels();
    const first = sources[0];
    const second = sources[1];
    if (!first && !second) {
      selectedA = null;
      status.textContent = "请选择视角 A 或视角 B 的整局录像。";
      return;
    }
    const loadedIndices = [0, 1].filter(i => !!sources[i]);
    const pair = loadedIndices.length === 2;
    const isVlanStream = first?.kind === "vlan" && second?.kind === "vlan";
    status.textContent = isVlanStream ? "正在准备边传边播首段画面…" : (pair ? "正在载入两份录像…" : "正在载入 " + (first ? "A" : "B") + "…");
    pending = new AbortController();
    const options = { signal: pending.signal };
    loadTimer = setTimeout(() => fail("载入超时，请检查文件或连接后重试。"), isVlanStream ? 30000 : 15000);
    let ready = false;
    function loaded() {
      if (ready || !loadedIndices.every(i => videos[i].readyState >= 1)) return;
      ready = true;
      clearTimeout(loadTimer);
      const effDur = i => (Number.isFinite(videos[i].duration) && videos[i].duration >= 30 ? videos[i].duration : sources[i].duration);
      if (!loadedIndices.every(i => Number.isFinite(effDur(i)) && effDur(i) >= 30)) {
        fail("每份录像都需要至少 30 秒，请重新选择。");
        return;
      }
      for (const i of loadedIndices) {
        videos[i].hidden = false;
        empties[i].hidden = true;
        scrubRows[i].hidden = false;
        scrubs[i].max = effDur(i);
        scrubs[i].value = 0;
        times[i].textContent = clock(0);
      }
      controls.hidden = false;
      fullscreen.hidden = !pair || !document.fullscreenEnabled;
      align.hidden = !pair || isVlanStream;
      lockNow.hidden = !pair;
      byId("adjust").hidden = !pair;
      transport.hidden = !pair;
      if (offsetWrap && !pair) offsetWrap.hidden = true;
      if (first) {
        if (first.id !== selectedA || isVlanStream) {
          selectedA = first.id;
          start.value = 0;
          length.value = isVlanStream
            ? Math.min(MAX_SECONDS, Math.floor(effDur(0)))
            : Math.min(60, Math.floor(effDur(0)), pair ? Math.floor(effDur(1)) : Infinity);
        }
        const initOff = Number.isFinite(opts.initialOffset) ? opts.initialOffset : (found?.offset ?? 0);
        offset.value = reviewWindow(effDur(0), effDur(1) || effDur(0), start.valueAsNumber, length.valueAsNumber, initOff) ? initOff : 0;
        if (pair) player = createPlayer(a, b, render, fail);
        align.textContent = alignLabel();
        updateWindow(true);
        if (found && state?.duration) {
          result.textContent = "已按" + found.method + "对齐，B 偏移 " + found.offset + " 秒。请确认画面后播放。";
        } else if (isVlanStream && Number.isFinite(opts.initialOffset)) {
          result.textContent = "已按双方带时区开录时间估算偏移 " + offset.value + " 秒，可按当前画面锁定或使用 , / . 逐帧微调。";
        }
      } else {
        align.disabled = true;
        status.textContent = "已载入视角 B，请再选择视角 A。";
      }
    }
    for (const i of loadedIndices) {
      const v = videos[i];
      v.addEventListener("loadedmetadata", loaded, options);
      v.addEventListener("error", () => fail((i ? "B" : "A") + " 载入失败，请检查录像权限、文件和解码支持。"), options);
      if (sources[i].mediaSource && typeof URL !== "undefined" && URL.createObjectURL) {
        const objUrl = URL.createObjectURL(sources[i].mediaSource);
        objectUrls.push(objUrl);
        v.src = objUrl;
      } else {
        v.src = sources[i].url + (found ? "&version=" + found.versions[i] : "");
      }
    }
  }

  // 缩略图选择弹窗
  function filterPicker() {
    const q = (pickerSearch?.value || "").trim().toLowerCase();
    let visible = 0;
    for (const card of pickerCards) {
      const ok = !q || (card.dataset.search || "").includes(q);
      card.hidden = !ok;
      if (ok) visible++;
    }
    if (pickerEmpty) {
      pickerEmpty.hidden = visible > 0;
      if (visible === 0 && pickerEmptyText && pickerCards.length > 0) {
        pickerEmptyText.textContent = "没有匹配的整局录像，换个关键词试试。";
      } else if (visible === 0 && pickerEmptyText) {
        pickerEmptyText.textContent = baseEmptyText;
      }
    }
  }

  function openPicker(side) {
    pickerSide = side;
    if (pickerTitle) pickerTitle.textContent = side === 0 ? "选择视角 A 的整局录像" : "选择视角 B 的整局录像";
    if (pickerSearch) pickerSearch.value = "";
    filterPicker();
    if (pickerDialog?.showModal) pickerDialog.showModal();
  }

  for (let i = 0; i < 2; i++) {
    if (pickLibBtns[i]) pickLibBtns[i].onclick = () => openPicker(i);
    if (pickExtBtns[i]) pickExtBtns[i].onclick = () => pickExternal(i);
  }
  if (pickerClose) pickerClose.onclick = () => pickerDialog.close();
  if (pickerSearch) pickerSearch.addEventListener("input", filterPicker);
  if (pickerDialog) {
    pickerDialog.addEventListener("click", e => {
      if (e.target === pickerDialog) pickerDialog.close();
    });
  }
  if (pickerPickExt) {
    pickerPickExt.onclick = () => {
      pickerDialog.close();
      pickExternal(pickerSide);
    };
  }
  for (const card of pickerCards) {
    card.onclick = () => {
      pickerDialog?.close();
      assignSource(pickerSide, librarySourceFromCard(card));
    };
  }

  async function pickExternal(side) {
    const btn = pickExtBtns[side];
    if (!btn || !pickUrl || btn.disabled) return;
    resetAnalysis("正在打开文件选择器…");
    btn.disabled = true;
    try {
      const response = await fetch(pickUrl, {
        method: "POST",
        body: new URLSearchParams({ token: csrfToken }),
        signal: AbortSignal.timeout(120000)
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        const msg = data.error || "无法载入所选 MP4 或复盘包文件。";
        if (data.upgrade === true) {
          renderUpgradeNotice(msg, data.update_url);
        } else {
          status.textContent = msg;
          result.classList.remove("duo-result-upgrade");
          result.textContent = msg;
        }
        return;
      }
      if (data.cancelled) {
        result.classList.remove("duo-result-upgrade");
        result.textContent = hint;
        if (!sources[side]) status.textContent = "已取消选择文件。";
        return;
      }
      const next = {
        kind: "external",
        id: "ext:" + data.ext_id,
        extId: data.ext_id,
        url: data.url,
        title: data.name,
        subtitle: data.is_pack
          ? (data.has_meta ? "队友复盘包 · 含开录时间" : "队友复盘包 · 局部智能对齐")
          : (data.has_meta ? "本地 MP4 · 含开录时间" : "本地 MP4 · 局部智能对齐"),
        clock: clock(Number(data.duration) || 0),
        duration: Number(data.duration) || 0,
        events: sanitizeEvents(data.events),
        hasMeta: !!data.has_meta,
        isPack: !!data.is_pack
      };
      assignSource(side, next);
    } catch {
      const msg = "打开文件选择器失败，请重试。";
      status.textContent = msg;
      result.classList.remove("duo-result-upgrade");
      result.textContent = msg;
    } finally {
      btn.disabled = false;
    }
  }

  // 独立拖动任一画面用于肉眼找帧
  for (let i = 0; i < 2; i++) {
    const v = videos[i];
    const bar = scrubs[i];
    if (bar) {
      bar.oninput = () => {
        const nextTime = +bar.value;
        player?.pause();
        v.currentTime = nextTime;
        bar.value = nextTime;
        times[i].textContent = clock(nextTime);
      };
    }
    v.addEventListener("timeupdate", () => updateScrub(i));
    v.addEventListener("seeked", () => updateScrub(i));
    // 大屏聚焦模式下点击副屏切为主屏
    if (stages[i]) {
      stages[i].addEventListener("click", e => {
        if (e.target.closest("button, input, select, a")) return;
        if (focusMode === "focus-a" && i === 1) setFocusMode("focus-b");
        else if (focusMode === "focus-b" && i === 0) setFocusMode("focus-a");
      });
    }
  }

  if (lockNow) {
    lockNow.onclick = () => {
      if (!player || !sources[0] || !sources[1]) return;
      const locked = lockOffset(a.currentTime, b.currentTime);
      if (locked === null) return;
      const lenVal = length.valueAsNumber;
      if (Number.isFinite(lenVal) && lenVal >= 30 && lenVal <= MAX_SECONDS) {
        const curStart = start.valueAsNumber;
        if (!Number.isFinite(curStart) || a.currentTime < curStart || a.currentTime > curStart + lenVal) {
          const maxStart = Math.max(0, a.duration - lenVal);
          start.value = +Math.max(0, Math.min(maxStart, a.currentTime - Math.min(5, lenVal / 4))).toFixed(1);
        }
      }
      offset.value = locked;
      updateOffsetPill();
      updateWindow(false);
      emitVlanWindow();
      result.textContent = "已按当前画面锁定 " + formatOffset(locked) + "，可播放确认或继续微调。";
    };
  }

  if (offsetPill && offsetWrap) {
    offsetPill.onclick = () => {
      const opening = offsetWrap.hidden;
      offsetWrap.hidden = !opening;
      offsetPill.setAttribute("aria-expanded", opening ? "true" : "false");
      if (opening) offset.focus();
    };
  }

  start.oninput = () => {
    updateWindow(true);
    emitVlanWindowThrottled();
  };
  length.oninput = offset.oninput = () => {
    updateWindow();
    emitVlanWindowThrottled();
  };
  startBar.oninput = function () {
    start.value = this.value;
    updateWindow(true);
    emitVlanWindowThrottled();
  };
  for (const button of page.querySelectorAll("[data-duo-step]")) {
    button.onclick = () => {
      if (!Number.isFinite(offset.valueAsNumber)) return offset.focus();
      offset.value = +(offset.valueAsNumber + Number(button.dataset.duoStep)).toFixed(6);
      updateWindow();
      emitVlanWindow();
    };
  }
  play.onclick = () => {
    const nextPlaying = !state.playing;
    const nextPos = state.pos >= state.duration ? 0 : state.pos;
    player.command({ playing: nextPlaying, pos: nextPos });
    emitVlanCommand(nextPlaying ? "play" : "pause", { pos: nextPos });
  };
  speed.onchange = () => {
    const nextRate = +speed.value;
    player.command({ rate: nextRate });
    emitVlanCommand("rate", { rate: nextRate });
  };
  seek.onpointerdown = e => {
    if (e.button !== 0 || dragging) return;
    seek.setPointerCapture(e.pointerId);
    dragging = { playing: state.playing };
    player.command({ playing: false });
  };
  seek.oninput = () => player.command({ pos: +seek.value });
  seek.onpointerup = seek.onpointercancel = seek.onlostpointercapture = () => {
    if (!dragging) return;
    const { playing } = dragging;
    dragging = null;
    const nextPos = +seek.value;
    player.command({ pos: nextPos, playing });
    emitVlanCommand("seek", { pos: nextPos });
  };
  for (const btn of audioBtns) {
    btn.onclick = () => setAudio(btn.dataset.duoAudio);
  }
  byId("swap").onclick = () => page.classList.toggle("duo-reversed");
  if (layoutToggle) {
    layoutToggle.onclick = () => setFocusMode(cycleFocusMode(focusMode));
  }
  retry.onclick = () => select();

  const scope = { signal: window.__evoPageSignal };
  document.addEventListener("keydown", e => {
    if (pickerDialog?.open || dragging || e.defaultPrevented || e.isComposing ||
        e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    if (e.target !== document.body && !page.contains(e.target)) return;
    if (e.target !== seek && e.target.closest("input, select, textarea, [contenteditable]")) return;
    if (e.key === "Tab") {
      e.preventDefault();
      if (!e.repeat) setFocusMode(cycleFocusMode(focusMode));
      return;
    }
    if (!state?.duration) return;
    if (e.key === " " && !e.target.closest("button, a")) {
      e.preventDefault();
      if (!e.repeat) play.click();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const nextPos = state.pos + (e.key === "ArrowLeft" ? -5 : 5);
      player.command({ pos: nextPos });
      emitVlanCommand("seek", { pos: Math.max(0, Math.min(nextPos, state.duration)) });
    } else if (e.key === "j" || e.key === "J" || e.key === "l" || e.key === "L") {
      e.preventDefault();
      const delta = (e.key === "j" || e.key === "J") ? -1 : 1;
      const nextPos = Math.max(0, Math.min(state.duration, state.pos + delta));
      player.command({ pos: nextPos });
      emitVlanCommand("seek", { pos: nextPos });
    } else if ((e.key === "," || e.key === ".") && !state.playing) {
      e.preventDefault();
      const nextPos = stepFrame(state.pos, e.key === "." ? 1 : -1, state.duration, 1 / FRAME_SECONDS);
      player.command({ pos: nextPos, playing: false });
      emitVlanCommand("seek", { pos: nextPos });
    }
  }, scope);
  fullscreen.onclick = async () => {
    try {
      if (document.fullscreenElement === page) await document.exitFullscreen();
      else await page.requestFullscreen();
    } catch {
      status.textContent = "无法切换全屏，可以在当前窗口继续复盘。";
    }
  };
  document.addEventListener("fullscreenchange", () => {
    fullscreen.textContent = document.fullscreenElement === page ? "退出全屏" : "全屏复盘";
  }, scope);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && state?.playing) player.command({ playing: false });
  }, scope);

  window.__evoDuoBridge = {
    getSource(side) {
      const src = sources[side];
      if (!src) return null;
      const v = videos[side];
      const dur = Number.isFinite(v?.duration) && v.duration > 0 ? v.duration : src.duration;
      return { kind: src.kind, id: src.id, title: src.title, duration: dur, hasMeta: !!src.hasMeta };
    },
    getVideo(side) {
      return videos[side] || null;
    },
    getWindowInputs() {
      return { start: start.valueAsNumber, length: length.valueAsNumber, offset: offset.valueAsNumber };
    },
    setFocusMode,
    setVlanMode(enabled) {
      vlanMode = !!enabled;
      if (!vlanMode) {
        vlanHooks = null;
        applyingRemoteSync = false;
        releaseMedia();
        releaseAllExternals();
        selectedA = null;
      } else {
        resetAnalysis("请选择你的视角并在播放器中预览无误后再共享片段。");
      }
      updateMetaLabels();
    },
    loadVlanStreamPair(mediaA, mediaB, info = {}) {
      releaseMedia();
      selectedA = null;
      sources[0] = {
        kind: "vlan",
        id: "vlan:host:" + (info.hostGen || 0),
        mediaSource: mediaA,
        url: "",
        title: info.hostTitle || "房主视角",
        subtitle: "虚拟局域网边传边播",
        clock: info.hostDuration ? clock(info.hostDuration) : "",
        duration: Number(info.hostDuration) || 0,
        events: sanitizeEvents(info.hostEvents),
        hasMeta: !!info.hostHasMeta,
        isPack: false
      };
      sources[1] = {
        kind: "vlan",
        id: "vlan:guest:" + (info.guestGen || 0),
        mediaSource: mediaB,
        url: "",
        title: info.guestTitle || "队友视角",
        subtitle: "虚拟局域网边传边播",
        clock: info.guestDuration ? clock(info.guestDuration) : "",
        duration: Number(info.guestDuration) || 0,
        events: sanitizeEvents(info.guestEvents),
        hasMeta: !!info.guestHasMeta,
        isPack: false
      };
      updateMetaLabels();
      select(null, { initialOffset: info.initialOffset });
    },
    setVlanHooks(hooks) {
      vlanHooks = hooks || null;
    },
    applyRemoteSync(change = {}) {
      if (!player) return;
      applyingRemoteSync = true;
      try {
        const curStart = start.valueAsNumber;
        const curLength = length.valueAsNumber;
        const curOffset = offset.valueAsNumber;
        const nextStart = Number.isFinite(change.start) ? change.start : curStart;
        const nextLength = Number.isFinite(change.length) ? change.length : curLength;
        const nextOffset = Number.isFinite(change.offset) ? change.offset : curOffset;
        const changed = (Number.isFinite(change.start) && (!Number.isFinite(curStart) || Math.abs(curStart - nextStart) > 1e-6)) ||
          (Number.isFinite(change.length) && (!Number.isFinite(curLength) || Math.abs(curLength - nextLength) > 1e-6)) ||
          (Number.isFinite(change.offset) && (!Number.isFinite(curOffset) || Math.abs(curOffset - nextOffset) > 1e-6));
        if (changed && reviewWindow(a.duration, b.duration, nextStart, nextLength, nextOffset)) {
          start.value = nextStart;
          length.value = nextLength;
          offset.value = nextOffset;
          updateOffsetPill();
          updateWindow(false);
        }
        const cmd = {};
        if (typeof change.playing === "boolean") cmd.playing = change.playing;
        if (Number.isFinite(change.pos)) cmd.pos = change.pos;
        if ([0.5, 1, 1.5, 2].includes(change.rate)) cmd.rate = change.rate;
        if (Object.keys(cmd).length) player.command(cmd);
      } finally {
        applyingRemoteSync = false;
      }
    },
    setResultText(msg) {
      result.classList.remove("duo-result-upgrade");
      result.textContent = msg;
    },
    releaseMedia
  };

  function cleanup() {
    releaseMedia();
    releaseAllExternals();
  }
  window.addEventListener("pagehide", cleanup, scope);
  window.__evoPageCleanup?.push(cleanup);

  // 初始化预选视角 A
  const preselectId = page.dataset.preselectA || "";
  if (preselectId) {
    const preCard = pickerCards.find(c => c.dataset.id === preselectId);
    if (preCard) assignSource(0, librarySourceFromCard(preCard));
  } else {
    updateMetaLabels();
  }
})();
