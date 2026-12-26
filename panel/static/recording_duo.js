// 录像页双人复盘。媒体来源由页面管理，控制器只认两路媒体和以秒为单位的共同区间。
(function () {
  "use strict";

  const MAX_SECONDS = 300;

  function reviewWindow(durationA, durationB, start, length, offset) {
    // 只容忍秒数加减产生的浮点误差（例如 0.1 + 19.8 + 30 > 49.9）。
    const epsilon = 1e-9;
    if (![durationA, durationB, start, length, offset].every(Number.isFinite) ||
        start < 0 || length < 30 || length > MAX_SECONDS || start + length > durationA + epsilon) return null;
    // B 晚开录时偏移为正。不能为凑满 30 秒把用户的选段往外扩。
    const a = Math.max(start, offset);
    const b = a - offset;
    const overlap = Math.min(length - (a - start), durationB - b);
    if (overlap < 30 - epsilon) return null;
    return { a, b, duration: Math.max(30, overlap) };
  }

  function createPlayer(a, b, render, fail) {
    const pair = [a, b];
    const listeners = new AbortController();
    let span = null, pos = 0, rate = 1, playing = false, running = false;
    let frame, timeout, generation = 0, correction = 0;

    function paint() {
      render({ pos, playing, rate, waiting: playing && !running, duration: span?.duration || 0 });
    }

    function stop() {
      generation++;
      correction = 0;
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

    // pos 相对共同区间起点，调用方可以单独更新进度、播放意图或倍速。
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
      // A 是基准。小偏差只微调 B，大偏差两路暂停定位，等解码器都准备好再继续。
      const drift = span.b + pos - b.currentTime;
      if (Math.abs(drift) > 0.12) return cue();
      const trim = Math.abs(drift) < 0.015 ? 0 : Math.max(-0.05, Math.min(0.05, drift));
      const speed = rate + correction + trim;
      if (Math.abs(b.playbackRate - speed) > 0.002) b.playbackRate = speed;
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
      correct(delta) {
        if (!running || !Number.isFinite(delta)) return;
        correction = Math.abs(delta) < .012 ? 0 : Math.max(-.06, Math.min(.06, delta * .8));
        if (Math.abs(a.playbackRate - rate - correction) > .002) a.playbackRate = rate + correction;
      },
      // 输入负号或清空偏移会短暂失去有效区间，A 暂停的原片时间仍可用。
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
    module.exports = { reviewWindow, createPlayer };
    return;
  }

  if (document.getElementById("room")?.dataset.mode) {
    window.createDuoPlayer = createPlayer;
    return;
  }

  const byId = id => document.getElementById("duo-" + id);
  const page = byId("page"), fullscreen = byId("fullscreen");
  const screens = byId("screens");
  const choices = [byId("a"), byId("b")];
  const media = [...screens.querySelectorAll("video")];
  const [a, b] = media;
  const start = byId("start"), length = byId("length"), offset = byId("offset");
  const seek = byId("seek"), play = byId("play"), speed = byId("rate");
  const status = byId("status"), audio = byId("audio");
  let player, state, pending, loadTimer, dragging;

  const align = byId("align"), result = byId("result");
  const match = byId("match"), matches = byId("matches");
  const hint = result.textContent;
  let selectedA;
  let analysis;

  function request(data, button = align) {
    return fetch(button.dataset.url, {
      method: "POST", body: new URLSearchParams({ token: align.dataset.token, ...data }),
      keepalive: !!data.cancel, signal: AbortSignal.timeout(10000)
    });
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
    match.textContent = "自动查找同局录像";
    match.disabled = align.disabled = false;
    align.textContent = "自动对齐";
    result.textContent = message;
  }

  function showMatches(data) {
    const messages = {
      none: "当前没有找到可参与复盘的同局整局录像。",
      clips: "未找到可用整局。双人复盘仅支持整局录像，高光和剪辑不可用。",
      short: "双方共同录像不足 30 秒，请重新选段。",
      unconfirmed: "音画证据不足或冲突，无法确认同局。可手动选择 B 并调整偏移。",
      partial: (data.timeout ? "搜索超时" : "搜索未完成") + "，尚有 " + (data.total - data.checked) +
        " 份未核对成功。可手动选择或重试。",
      multiple: "有多份通过核对的录像，请选择要预览的 B。"
    };
    resetAnalysis(messages[data.state]);
    for (const item of data.matches) {
      const option = [...choices[1].options].find(o => o.dataset.id === item.id);
      if (!option) {
        result.textContent = "录像列表已变化，请刷新后重试。";
        continue;
      }
      function preview() {
        choices[1].value = option.value;
        select({ ...item, versions: [data.version, item.version] });
      }
      if (data.state === "unique") return preview();
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      button.textContent = option.textContent + " · " + item.method + " · A " +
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
      // 开始请求还没返回任务号时也可以退出或修改选段。
      if (task !== analysis) return cancelJob(data.job, task.button);
      if (data.job) {
        if (data.total) result.textContent = "正在核对候选，已核对 " + data.checked + " / " + data.total + " 份…";
        task.job = task.params.job = data.job;
        task.timer = setTimeout(() => analyze(task), 300);
        return;
      }
      if (data.stale) return fail(data.error);
      if (data.error) return resetAnalysis(data.error);
      analysis = null;
      if (task.button === match) return showMatches(data);
      if (!reviewWindow(a.duration, b.duration, start.valueAsNumber, length.valueAsNumber, data.offset)) {
        return resetAnalysis("对齐后共同录像不足 30 秒，已保留原偏移。");
      }
      offset.value = data.offset;
      updateWindow(true);
      result.textContent = "已按" + data.method + "对齐，B 偏移 " + data.offset + " 秒。仍可手动微调。";
    } catch {
      if (task === analysis) resetAnalysis("无法完成分析，请检查录像和账号后重试。已保留原偏移。");
    }
  }

  function begin(button) {
    if (analysis) return resetAnalysis("已取消，保留原偏移。");
    const from = start.valueAsNumber, seconds = length.valueAsNumber;
    if (!reviewWindow(a.duration, a.duration, from, seconds, 0)) {
      return resetAnalysis("请在 A 的录像内选择 30 秒至 5 分钟。");
    }
    player?.command({ playing: false });
    const search = button === match;
    resetAnalysis(search ? "正在筛选整局录像…" : "正在分析两份录像…");
    button.textContent = search ? "取消查找" : "取消对齐";
    (search ? align : match).disabled = true;
    const params = { a: choices[0].selectedOptions[0].dataset.id, start: from, length: seconds };
    if (!search) params.b = choices[1].selectedOptions[0].dataset.id;
    analysis = { params, button };
    analyze(analysis);
  }
  match.onclick = () => begin(match);
  align.onclick = () => begin(align);

  function clock(time) {
    const tenths = Math.round(time * 10);
    return Math.floor(tenths / 600) + ":" + String(Math.floor(tenths / 10) % 60).padStart(2, "0") + "." + tenths % 10;
  }

  function render(next) {
    if (!state || next.waiting !== state.waiting || next.playing !== state.playing ||
        next.duration !== state.duration || next.rate !== state.rate ||
        (next.pos >= next.duration) !== (state.pos >= state.duration)) {
      play.textContent = next.playing ? "暂停" : next.pos >= next.duration ? "重播" : "播放";
      byId("waiting").hidden = !next.waiting;
      speed.value = next.rate;
      seek.max = next.duration;
    }
    if (!state || next.duration !== state.duration || Math.round(state.pos * 10) !== Math.round(next.pos * 10)) {
      byId("clock").textContent = clock(next.pos) + " / " + clock(next.duration);
    }
    if (!dragging) seek.value = next.pos;
    state = next;
  }

  function updateWindow(previewStart = false) {
    resetAnalysis();
    // 按用户选定的时长限制起点，不在拖动到片尾时改写时长。
    if (length.valueAsNumber >= 30 && length.valueAsNumber <= MAX_SECONDS) {
      start.max = byId("start-bar").max = Math.max(0, a.duration - length.valueAsNumber);
    }
    byId("start-bar").value = start.value;
    if (!player) {
      if (reviewWindow(a.duration, a.duration, start.valueAsNumber, length.valueAsNumber, 0)) {
        a.currentTime = start.valueAsNumber;
        status.textContent = "已选择 A，可自动查找或手动选择 B。";
      } else {
        status.textContent = "请在 A 的录像内选择 30 秒至 5 分钟。";
      }
      return;
    }
    const span = reviewWindow(a.duration, b.duration, start.valueAsNumber, length.valueAsNumber, offset.valueAsNumber);
    byId("transport").disabled = fullscreen.disabled = !span;
    player.setWindow(span, previewStart ? span?.a : a.currentTime);
    if (span) {
      status.textContent = "共同区间 " + clock(span.duration) + "　A " + clock(span.a) + " – " +
        clock(span.a + span.duration) + "　B " + clock(span.b) + " – " + clock(span.b + span.duration);
    } else {
      status.textContent = "请在 A 内选取 30 秒至 5 分钟，并调整偏移，确保双方共同覆盖至少 30 秒。";
    }
  }

  function release() {
    resetAnalysis();
    clearTimeout(loadTimer);
    pending?.abort();
    player?.destroy();
    player = pending = state = dragging = null;
    for (const v of media) {
      v.muted = true;
      v.pause();
      v.removeAttribute("src");
      v.load();
    }
    if (document.fullscreenElement === page) document.exitFullscreen().catch(() => {});
    screens.hidden = byId("controls").hidden = fullscreen.hidden = true;
    audio.value = "mute";
  }

  function fail(message) {
    release();
    status.textContent = message;
    byId("retry").hidden = false;
  }

  function select(found = null) {
    release();
    byId("retry").hidden = true;
    const [first, second] = choices.map(c => c.value);
    if (!first) {
      selectedA = null;
      status.textContent = "请选择视角 A 的整局录像。";
      return;
    }
    if (first === second) choices[1].value = "";
    const pair = !!choices[1].value;
    const videos = pair ? media : [a];
    status.textContent = pair ? "正在载入两份录像…" : "正在载入 A…";
    pending = new AbortController();
    const options = { signal: pending.signal };
    loadTimer = setTimeout(() => fail("载入超时，请检查文件后重试。"), 15000);
    let ready = false;
    function loaded() {
      if (ready || !videos.every(v => v.readyState >= 1)) return;
      ready = true;
      clearTimeout(loadTimer);
      if (!videos.every(v => Number.isFinite(v.duration) && v.duration >= 30)) {
        fail("每份录像都需要至少 30 秒，请重新选择。");
        return;
      }
      screens.hidden = byId("controls").hidden = false;
      fullscreen.hidden = !pair || !document.fullscreenEnabled;
      b.hidden = align.hidden = byId("adjust").hidden = byId("transport").hidden = !pair;
      if (first !== selectedA) {
        selectedA = first;
        start.value = 0;
        length.value = Math.min(60, Math.floor(a.duration), pair ? Math.floor(b.duration) : Infinity);
      }
      offset.value = found?.offset ?? 0;
      if (pair) player = createPlayer(a, b, render, fail);
      updateWindow(true);
      if (found && state?.duration) {
        result.textContent = "已按" + found.method + "对齐，B 偏移 " + found.offset + " 秒。请确认画面后播放。";
      }
    }
    videos.forEach((v, i) => {
      v.addEventListener("loadedmetadata", loaded, options);
      v.addEventListener("error", () => fail((i ? "B" : "A") + " 载入失败，请检查录像权限、文件和解码支持。"), options);
      v.src = choices[i].value + (found ? "&version=" + found.versions[i] : "");
    });
  }

  for (const choice of choices) choice.onchange = () => select();
  start.oninput = () => updateWindow(true);
  length.oninput = offset.oninput = () => updateWindow();
  byId("start-bar").oninput = function () {
    start.value = this.value;
    updateWindow(true);
  };
  for (const button of page.querySelectorAll("[data-duo-step]")) {
    button.onclick = () => {
      if (!Number.isFinite(offset.valueAsNumber)) return offset.focus();
      offset.value = +(offset.valueAsNumber + Number(button.dataset.duoStep)).toFixed(6);
      updateWindow();
    };
  }
  play.onclick = () => player.command({ playing: !state.playing, pos: state.pos >= state.duration ? 0 : state.pos });
  speed.onchange = () => player.command({ rate: +speed.value });
  // 和单人播放一致，拖动时先暂停预览，松手按拖动前的状态恢复。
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
    player.command({ pos: +seek.value, playing });
  };
  audio.onchange = () => {
    a.muted = audio.value !== "a";
    b.muted = audio.value !== "b";
  };
  byId("swap").onclick = () => page.classList.toggle("duo-reversed");
  byId("retry").onclick = () => select();
  const scope = { signal: window.__evoPageSignal };
  document.addEventListener("keydown", e => {
    if (!state?.duration || dragging || e.defaultPrevented || e.isComposing ||
        e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    // 保留下拉、文本编辑、按钮和选段滑杆的原生键盘操作。
    if (e.target !== document.body && !page.contains(e.target)) return;
    if (e.target !== seek && e.target.closest("input, select, textarea, [contenteditable]")) return;
    if (e.key === " " && !e.target.closest("button, a")) {
      e.preventDefault();
      if (!e.repeat) play.click();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      player.command({ pos: state.pos + (e.key === "ArrowLeft" ? -5 : 5) });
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
  window.addEventListener("pagehide", release, scope);
  window.__evoPageCleanup?.push(release);
})();
