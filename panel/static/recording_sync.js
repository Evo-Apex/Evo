// 房主串行发布状态。定位时先停在共同位置，双方解码就绪后才恢复播放意图。
(() => {
  "use strict";
  const { valid, keys } = typeof module === "undefined" ? window.duoPeer : require("./recording_peer.js");
  const rates = [.5, 1, 1.5, 2];
  const clock = () => performance.now();

  function controller(host, duration, player, views, send, show, fail, stream) {
    const position = pos => Number.isFinite(pos) && pos >= 0 && pos <= duration;
    const sequence = n => Number.isSafeInteger(n) && n > 0;
    const intent = change => keys(change, ["pos"]) && position(change.pos) ||
      keys(change, ["playing"]) && typeof change.playing === "boolean" ||
      keys(change, ["rate"]) && rates.includes(change.rate);
    const decoded = () => views.every(v => !v.seeking && (v.readyState >= 3 || v.ended)) &&
      (!stream || stream.lead() >= Math.min(duration - current() - .075, (state.hold ? .6 : .1) * state.rate));
    let state = { rev: 0, pos: 0, rate: 1, playing: false, hold: false };
    let active = false, local = false, peer = false, stalled = 0, since = 0;
    let remoteId = 0, serial = 0, lastBeat = 0, delay = 0, probe = 0, lastProbe = -Infinity;
    let lastHostEdit = 0;
    const current = () => Math.min(duration, Math.max(0, views[0].currentTime));

    function apply(next) {
      state = next;
      since = clock();
      stalled = 0;
      local = peer = false;
      stream?.schedule(next.pos, next.rate, true, next.hold);
      player.command({ ...state, playing: state.playing && !state.hold });
      show(state);
      if (host) send("state", state);
    }

    function publish(change, own = false) {
      const next = { ...state, pos: state.hold ? state.pos : current(), ...change, rev: state.rev + 1 };
      if (own) lastHostEdit = next.rev;
      if (change.playing && next.pos >= duration - .001) next.pos = 0;
      if (next.pos >= duration) next.playing = false;
      next.hold = next.playing;
      apply(next);
    }

    function command(change) {
      if (!active || !intent(change)) return;
      if (host) publish(change, true);
      else send("intent", { id: ++serial, base: state.rev, change });
    }

    function resume() {
      if (host && local && peer && state.hold && decoded()) {
        apply({ ...state, rev: state.rev + 1, hold: false });
      }
    }

    function receive(type, m) {
      valid(active);
      if (host && type === "intent") {
        valid(keys(m, ["id", "base", "change"]) && sequence(m.id) && sequence(m.base) &&
          m.base <= state.rev && intent(m.change));
        if (m.id <= remoteId) return;
        remoteId = m.id;
        // 同时操作时，未见到房主最新手动操作的迟到请求不覆盖它。
        if (m.base >= lastHostEdit) publish(m.change);
      } else if (host && (type === "decoded" || type === "stall")) {
        valid(sequence(m) && m <= state.rev);
        if (m !== state.rev) return;
        if (type === "stall" && !state.hold && state.playing) publish({});
        if (type === "decoded" && state.hold) {
          peer = true;
          resume();
        }
      } else if (!host && type === "state") {
        valid(keys(m, ["rev", "pos", "rate", "playing", "hold"]) && sequence(m.rev) &&
          position(m.pos) && rates.includes(m.rate) && typeof m.playing === "boolean" &&
          typeof m.hold === "boolean" && (!m.hold || m.playing));
        if (m.rev > state.rev) apply(m);
      } else if (host && type === "ping" && Number.isFinite(m)) {
        send("pong", m);
      } else if (!host && type === "pong" && Number.isFinite(m)) {
        if (m === probe) delay = Math.min(.25, (clock() - m) / 2000);
      } else if (!host && type === "progress") {
        valid(keys(m, ["rev", "pos"]) && position(m.pos) && sequence(m.rev));
        if (m.rev !== state.rev || !state.playing || state.hold || !decoded()) return;
        const target = Math.min(duration, m.pos + delay * state.rate);
        const drift = target - current();
        if (Math.abs(drift) > .18 && target < duration) player.command({ pos: target, playing: true });
        else player.correct(drift);
      } else valid(false);
    }

    function tick() {
      if (!active) return;
      const now = clock();
      if (!host && now - lastProbe > 3000) {
        lastProbe = probe = now;
        send("ping", probe);
      }
      if (stream) {
        stream.schedule(state.hold || !state.playing ? state.pos : current(), state.rate, false);
        if (stream.frozen()) since = now;
      }
      if (state.hold) {
        if (now - since > (stream ? 45000 : 15000)) return fail("双方等待解码超时，请重新建房。");
        if (!local && decoded()) {
          local = true;
          if (!host) send("decoded", state.rev);
        }
        resume();
        return;
      }
      if (!state.playing) return;
      if (views.some(v => v.ended) || current() >= duration - (stream ? .04 : 0)) {
        if (host) publish({ pos: duration });
        return;
      }
      if (!decoded() || views.some(v => v.paused)) {
        if (!stalled) stalled = now;
        if (now - stalled > 120) {
          if (host) publish({});
          else {
            send("stall", state.rev);
            stalled = now;
          }
        }
      } else stalled = 0;
      if (host && now - lastBeat >= 250) {
        lastBeat = now;
        send("progress", { rev: state.rev, pos: current() });
      }
    }

    return { start() { active = true; if (host) publish({ pos: 0 }); }, command, receive, tick };
  }

  function load(s, blobs, send, signal, status, fail, stream) {
    const el = id => document.getElementById("room-" + id);
    const duo = id => document.getElementById("duo-" + id);
    const views = [...duo("screens").querySelectorAll("video")];
    const { duration } = s.result;
    const seek = duo("seek"), listen = el("listen"), volume = el("volume"), full = duo("fullscreen");
    const transport = duo("transport"), toggle = el("toggle"), rate = el("rate");
    const urls = blobs.map(blob => URL.createObjectURL(blob));
    const on = (node, event, fn) => node.addEventListener(event, fn, { signal });
    let dragging = false, playing = false, timer;
    const player = window.createDuoPlayer(...views, ({ pos }) => {
      if (!dragging) seek.value = pos;
      el("clock").textContent = pos.toFixed(1) + " / " + duration.toFixed(1) + " 秒";
    }, fail);
    const sync = controller(s.host, duration, player, views, send, state => {
      transport.disabled = false;
      playing = state.playing;
      toggle.textContent = playing ? "暂停" : "播放";
      rate.value = state.rate;
      status(state.hold ? "正在等待双方缓冲…" : playing ? "同步复盘中" :
        state.pos === duration ? "播放结束，可重新播放" : "双方已准备播放");
    }, fail, stream);

    seek.max = duration;
    listen.value = "mute";
    volume.value = 1;
    listen.options[1].disabled = !(s.host ? s.mine : s.theirs);
    listen.options[2].disabled = !(s.host ? s.theirs : s.mine);
    on(listen, "change", () => views.forEach((v, i) => {
      v.muted = listen.options[i+1].disabled || listen.selectedIndex !== i+1;
    }));
    on(volume, "input", () => views.forEach(v => { v.volume = volume.valueAsNumber; }));
    on(el("swap"), "click", () => duo("screens").classList.toggle("reversed"));
    full.hidden = !document.fullscreenEnabled;
    on(full, "click", () => {
      const action = document.fullscreenElement ? document.exitFullscreen() : duo("page").requestFullscreen();
      action.catch(() => status("当前窗口无法切换全屏。"));
    });
    on(document, "fullscreenchange", () => { full.textContent = document.fullscreenElement ? "退出全屏" : "全屏复盘"; });
    on(toggle, "click", () => sync.command({ playing: !playing }));
    on(el("home"), "click", () => sync.command({ pos: 0 }));
    on(rate, "change", () => sync.command({ rate: +rate.value }));
    on(seek, "input", () => { dragging = true; });
    on(seek, "change", () => {
      dragging = false;
      sync.command({ pos: seek.valueAsNumber });
    });
    on(seek, "pointercancel", () => { dragging = false; });
    el("review").hidden = false;
    const timeout = stream ? null : setTimeout(() => fail("载入复盘视频超时。"), 20000);
    const loaded = Promise.all(views.map((v, i) => new Promise(resolve => {
      on(v, "error", () => fail("无法播放视频，请检查 H.264 解码支持。"));
      let initialized = false;
      on(v, "canplay", () => {
        if (initialized) return;
        if (stream && v.readyState < 3) return;
        if (!(Math.abs(v.duration - duration) < .081 && v.videoWidth > 0)) return fail("复盘视频时长或画面异常。");
        initialized = true;
        resolve();
      });
      v.src = urls[i];
    }))).then(() => {
      if (signal.aborted) return;
      clearTimeout(timeout);
      player.setWindow({ a: 0, b: 0, duration }, 0);
    });
    return { loaded, receive: sync.receive, start() {
      sync.start();
      timer = setInterval(sync.tick, 40);
    }, destroy() {
      clearInterval(timer);
      clearTimeout(timeout);
      player.destroy();
      transport.disabled = full.hidden = el("review").hidden = true;
      if (document.fullscreenElement === duo("page")) document.exitFullscreen().catch(() => {});
      full.textContent = "全屏复盘";
      duo("screens").classList.remove("reversed");
      views.forEach((v, i) => {
        v.muted = true;
        v.volume = 1;
        v.removeAttribute("src");
        v.load();
        URL.revokeObjectURL(urls[i]);
      });
    } };
  }
  if (typeof module !== "undefined") module.exports = { controller };
  else window.loadDuoReview = load;
})();
