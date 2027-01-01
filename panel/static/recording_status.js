// 录像开关只改配置。实际录制状态来自采集进程，不用开关或托盘图标推断。
(function () {
  "use strict";
  const card = document.getElementById("rec-control");
  if (!card) return;
  const form = card.querySelector("form");
  const toggle = form.querySelector("button");
  const title = card.querySelector("strong");
  const preview = card.querySelector(".rec-preview img");
  const note = card.querySelector(".rec-control-note");
  const timer = card.querySelector('[role="timer"]');
  const alert = card.querySelector('[role="alert"]');
  const signal = window.__evoPageSignal;
  const labels = {
    off: "未在录制", waiting_game: "等待游戏启动", waiting: "等待对局",
    paused: "战绩记录已暂停", excluded: "当前模式不录制", drop: "等待跳伞",
    starting: "正在准备录像", recording: "正在录制", saving: "正在保存录像",
    error: "录像异常", unknown: "暂时无法确认录像状态"
  };
  let request, started, saving = false;

  function tick() {
    if (started == null) return;
    const s = Math.max(0, Math.floor((performance.now() - started) / 1000));
    timer.textContent = [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
      .map(n => String(n).padStart(2, "0")).join(":");
  }

  function display(data) {
    const state = data.state;
    if (typeof data.enabled === "boolean") {
      toggle.setAttribute("aria-checked", String(data.enabled));
      form.elements.on.value = data.enabled ? "0" : "1";
      // 首次开启时空列表的说明也要随开关更新。
      const wait = document.querySelector(".rec-empty-wait");
      if (wait) wait.textContent = data.enabled ? "还没有录像。对局录像保存后会显示在这里。" : "还没有录像。可在上方开启自动录像。";
      const intro = document.querySelector(".rec-intro");
      if (intro) {
        intro.querySelector(".rec-intro-title").textContent = data.enabled ? "还没有录像" : "录像还没有打开";
        intro.querySelector(".btn").hidden = data.enabled;
      }
    }
    if (card.dataset.state !== state) {
      card.dataset.state = state;
      title.textContent = labels[state] || labels.unknown;
    }
    preview.hidden = !data.preview;
    if (data.preview) preview.src = "data:image/jpeg;base64," + data.preview;
    else preview.removeAttribute("src");
    timer.hidden = state !== "recording";
    started = timer.hidden ? null : performance.now() - data.elapsed * 1000;
    tick();
    note.textContent = data.error || (state === "recording" && !data.enabled
      ? "本局继续录制，后续对局不再自动录制" : "");
  }

  async function refresh() {
    if (document.hidden || saving || request || !card.isConnected) return;
    const current = request = new AbortController();
    const timeout = setTimeout(() => current.abort(), 5000);
    try {
      const response = await fetch(card.dataset.status, { signal: current.signal, cache: "no-store", headers: { "X-Evo-Fetch": "1" } });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (current === request) display(data);
    } catch {
      if (current === request) display({ state: "unknown" });
    } finally {
      clearTimeout(timeout);
      if (current === request) request = null;
    }
  }

  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    if (saving) return;
    if (request) request.abort();
    request = null;
    saving = toggle.disabled = true;
    toggle.setAttribute("aria-busy", "true");
    alert.hidden = true;
    try {
      const res = await fetch(form.action, {
        method: "POST", body: new FormData(form), headers: { "X-Evo-Fetch": "1" }, signal
      });
      const result = await res.json();
      if (!res.ok || !result.ok) {
        alert.textContent = result.text || "未能切换自动录像";
        alert.hidden = false;
      }
    } catch {
      alert.textContent = "无法确认切换结果，请刷新后查看";
      alert.hidden = false;
    } finally {
      saving = toggle.disabled = false;
      toggle.removeAttribute("aria-busy");
      refresh();
    }
  });
  const polling = setInterval(refresh, 2000);
  const clock = setInterval(tick, 1000);
  signal?.addEventListener("abort", () => {
    clearInterval(polling);
    clearInterval(clock);
    request?.abort();
  }, { once: true });
  document.addEventListener("visibilitychange", refresh, { signal });
  refresh();
})();
