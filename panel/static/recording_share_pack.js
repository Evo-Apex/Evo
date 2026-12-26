(function () {
  var openBtn = document.getElementById("rec-share-friend-btn");
  var dialog = document.getElementById("rec-share-friend-dialog");
  var video = document.getElementById("rec-video");
  if (!openBtn || !dialog) return;

  var totalDuration = Math.max(0, parseFloat(dialog.dataset.duration) || 0);
  var totalSize = Math.max(0, parseFloat(dialog.dataset.size) || 0);
  var token = dialog.dataset.token || "";
  var rid = dialog.dataset.v || "";
  var urls = {
    savePath: dialog.dataset.savePathUrl || "",
    start: dialog.dataset.startUrl || "",
    status: dialog.dataset.statusUrl || "",
    cancel: dialog.dataset.cancelUrl || "",
    reveal: dialog.dataset.revealUrl || ""
  };

  var closeBtn = document.getElementById("rec-share-close");
  var clipPanel = document.getElementById("rec-share-clip-panel");
  var startRange = document.getElementById("rec-share-start-range");
  var startNum = document.getElementById("rec-share-start-num");
  var lengthRange = document.getElementById("rec-share-length-range");
  var lengthNum = document.getElementById("rec-share-length-num");
  var windowText = document.getElementById("rec-share-window-text");
  var estimateText = document.getElementById("rec-share-estimate");
  var progressWrap = document.getElementById("rec-share-progress-wrap");
  var progressEl = document.getElementById("rec-share-progress");
  var statusEl = document.getElementById("rec-share-status");
  var errorEl = document.getElementById("rec-share-error");
  var revealBtn = document.getElementById("rec-share-reveal");
  var cancelBtn = document.getElementById("rec-share-cancel");
  var submitBtn = document.getElementById("rec-share-submit");
  var modeButtons = Array.prototype.slice.call(dialog.querySelectorAll("[data-share-mode]"));
  var padButtons = Array.prototype.slice.call(dialog.querySelectorAll("[data-share-pad]"));
  var qualityButtons = Array.prototype.slice.call(dialog.querySelectorAll("[data-share-quality]"));
  var eventButtons = Array.prototype.slice.call(dialog.querySelectorAll("[data-share-ev-t]"));

  var state = {
    mode: "clip",
    start: 0,
    length: Math.min(90, Math.floor(totalDuration)),
    pad: 15,
    quality: "lossless",
    busy: false,
    picking: false,
    jobId: "",
    saveId: "",
    pollTimer: 0
  };

  function clamp(val, low, high) {
    if (!Number.isFinite(val)) return low;
    return Math.max(low, Math.min(high, val));
  }

  function fmtClock(seconds) {
    var s = Math.max(0, Math.round(seconds));
    var h = Math.floor(s / 3600);
    var m = Math.floor((s % 3600) / 60);
    var sec = s % 60;
    if (h > 0) return h + ":" + String(m).padStart(2, "0") + ":" + String(sec).padStart(2, "0");
    return m + ":" + String(sec).padStart(2, "0");
  }

  function fmtSize(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "未知";
    var mb = bytes / (1024 * 1024);
    if (mb >= 1024) return (mb / 1024).toFixed(2) + " GB";
    return Math.max(1, Math.round(mb)) + " MB";
  }

  function activeDuration() {
    if (video && Number.isFinite(video.duration) && video.duration > 0) return video.duration;
    return totalDuration;
  }

  function maxClipLength() {
    return Math.max(30, Math.min(300, Math.floor(activeDuration())));
  }

  function normalizeWindow() {
    var dur = activeDuration();
    var maxLen = maxClipLength();
    state.length = Math.round(clamp(state.length, 30, maxLen));
    var maxStart = Math.max(0, Math.floor(dur - state.length));
    state.start = Math.round(clamp(state.start, 0, maxStart));
    startRange.max = String(maxStart);
    startNum.max = String(maxStart);
    lengthRange.max = String(maxLen);
    lengthNum.max = String(maxLen);
    startRange.value = String(state.start);
    startNum.value = String(state.start);
    lengthRange.value = String(state.length);
    lengthNum.value = String(state.length);
  }

  function syncToggleButtons(buttons, attr, currentVal) {
    buttons.forEach(function (btn) {
      var active = btn.getAttribute(attr) === String(currentVal);
      btn.classList.toggle("on", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function updateSummary() {
    var dur = activeDuration();
    clipPanel.hidden = state.mode !== "clip";
    syncToggleButtons(modeButtons, "data-share-mode", state.mode);
    syncToggleButtons(padButtons, "data-share-pad", state.pad);
    syncToggleButtons(qualityButtons, "data-share-quality", state.quality);

    var effectiveSeconds = dur;
    if (state.mode === "clip") {
      normalizeWindow();
      var selStart = state.start;
      var selEnd = Math.min(dur, state.start + state.length);
      var rawStart = Math.max(0, selStart - state.pad);
      var rawEnd = Math.min(dur, selEnd + state.pad);
      effectiveSeconds = Math.max(0, rawEnd - rawStart);
      if (state.pad > 0) {
        windowText.textContent = "已选 " + fmtClock(selStart) + " – " + fmtClock(selEnd) +
          " · 含前后缓冲实际打包约 " + fmtClock(rawStart) + " – " + fmtClock(rawEnd) +
          "（约 " + Math.round(effectiveSeconds) + " 秒）";
      } else {
        windowText.textContent = "已选 " + fmtClock(selStart) + " – " + fmtClock(selEnd) +
          "（约 " + Math.round(effectiveSeconds) + " 秒）";
      }
    }

    var estimatedBytes = state.quality === "compact"
      ? 0.34 * 1024 * 1024 * effectiveSeconds
      : (dur > 0 ? (totalSize / dur) * effectiveSeconds : 0);
    var qualityHint = state.quality === "compact" ? "预计体积约 " : "预计原画体积约 ";
    estimateText.textContent = qualityHint + fmtSize(estimatedBytes);
  }

  function clearPoll() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = 0;
    }
  }

  function setError(message) {
    progressWrap.hidden = false;
    errorEl.textContent = message || "打包失败，请稍后重试。";
    errorEl.hidden = false;
  }

  function clearError() {
    errorEl.textContent = "";
    errorEl.hidden = true;
  }

  function setControlsDisabled(disabled) {
    modeButtons.forEach(function (btn) { btn.disabled = disabled; });
    padButtons.forEach(function (btn) { btn.disabled = disabled; });
    qualityButtons.forEach(function (btn) { btn.disabled = disabled; });
    eventButtons.forEach(function (btn) { btn.disabled = disabled; });
    startRange.disabled = disabled;
    startNum.disabled = disabled;
    lengthRange.disabled = disabled;
    lengthNum.disabled = disabled;
    submitBtn.disabled = disabled;
  }

  function resetFeedback() {
    clearPoll();
    state.busy = false;
    state.picking = false;
    state.jobId = "";
    progressWrap.hidden = true;
    progressEl.value = 0;
    statusEl.textContent = "";
    clearError();
    revealBtn.hidden = true;
    setControlsDisabled(false);
    submitBtn.textContent = "选择保存位置并打包";
    cancelBtn.textContent = "取消";
  }

  function initAroundCurrentTime() {
    var dur = activeDuration();
    var len = Math.min(90, Math.floor(dur));
    var current = video && Number.isFinite(video.currentTime) ? video.currentTime : 0;
    state.mode = "clip";
    state.length = Math.max(30, len);
    state.start = clamp(Math.round(current - state.length / 2), 0, Math.max(0, Math.floor(dur - state.length)));
    state.pad = 15;
    state.quality = "lossless";
    state.saveId = "";
    resetFeedback();
    updateSummary();
  }

  function postForm(url, fields) {
    var body = new FormData();
    body.append("token", token);
    Object.keys(fields).forEach(function (key) {
      body.append(key, String(fields[key]));
    });
    return fetch(url, {
      method: "POST",
      body: body,
      headers: { "X-Evo-Fetch": "1" },
      cache: "no-store"
    }).then(function (resp) {
      return resp.json().catch(function () {
        return { ok: false, error: "请求失败，请稍后重试。" };
      }).then(function (data) {
        return { status: resp.status, data: data };
      });
    });
  }

  function sendCancelRequest(jobId) {
    if (!jobId || !urls.cancel) return;
    if (navigator.sendBeacon) {
      var body = new FormData();
      body.append("token", token);
      body.append("job", jobId);
      try {
        navigator.sendBeacon(urls.cancel, body);
        return;
      } catch (e) {}
    }
    postForm(urls.cancel, { job: jobId }).catch(function () {});
  }

  function finishError(message) {
    clearPoll();
    state.busy = false;
    state.picking = false;
    state.jobId = "";
    setControlsDisabled(false);
    submitBtn.textContent = "选择保存位置并打包";
    cancelBtn.textContent = "取消";
    setError(message);
  }

  function finishDone(data) {
    clearPoll();
    state.busy = false;
    state.jobId = "";
    if (data.save_id) state.saveId = data.save_id;
    progressWrap.hidden = false;
    progressEl.value = 100;
    clearError();
    statusEl.textContent = "已导出：" + (data.name || "复盘包.zip") + " · " + (data.size_text || "");
    revealBtn.hidden = !state.saveId;
    setControlsDisabled(false);
    submitBtn.textContent = "重新打包";
    cancelBtn.textContent = "关闭";
  }

  function schedulePoll(jobId) {
    clearPoll();
    state.pollTimer = setTimeout(function () {
      pollStatus(jobId);
    }, 350);
  }

  function pollStatus(jobId) {
    if (!state.busy || state.jobId !== jobId) return;
    var statusUrl = new URL(urls.status, location.href);
    statusUrl.searchParams.set("job", jobId);
    statusUrl.searchParams.set("t", token);
    fetch(statusUrl, {
      headers: { "X-Evo-Fetch": "1" },
      cache: "no-store"
    }).then(function (resp) {
      return resp.json().catch(function () {
        return { ok: false, error: "无法读取打包进度。" };
      }).then(function (data) {
        return { ok: resp.ok, data: data };
      });
    }).then(function (res) {
      if (!state.busy || state.jobId !== jobId) return;
      var data = res.data || {};
      if (!res.ok || !data.ok) {
        finishError(data.error || "无法读取打包进度。");
        return;
      }
      var pct = clamp(parseInt(data.progress, 10) || 0, 0, 100);
      progressEl.value = pct;
      statusEl.textContent = (data.stage || "正在打包") + " · " + pct + "%";
      if (data.state === "done") {
        finishDone(data);
        return;
      }
      if (data.state === "error") {
        finishError(data.error || "导出复盘包失败，请重试。");
        return;
      }
      if (data.state === "cancelled") {
        clearPoll();
        state.busy = false;
        state.jobId = "";
        setControlsDisabled(false);
        submitBtn.textContent = "选择保存位置并打包";
        cancelBtn.textContent = "取消";
        statusEl.textContent = "已取消导出。";
        return;
      }
      schedulePoll(jobId);
    }).catch(function () {
      if (!state.busy || state.jobId !== jobId) return;
      schedulePoll(jobId);
    });
  }

  function cancelActiveJob() {
    clearPoll();
    var jobId = state.jobId;
    state.jobId = "";
    state.busy = false;
    state.picking = false;
    if (jobId) sendCancelRequest(jobId);
    setControlsDisabled(false);
    submitBtn.textContent = "选择保存位置并打包";
    cancelBtn.textContent = "取消";
  }

  function startExport() {
    if (state.busy || state.picking) return;
    clearError();
    revealBtn.hidden = true;
    state.picking = true;
    setControlsDisabled(true);
    progressWrap.hidden = false;
    progressEl.value = 0;
    statusEl.textContent = "正在等待选择保存位置…";

    postForm(urls.savePath, { v: rid }).then(function (pickRes) {
      state.picking = false;
      var pickData = pickRes.data || {};
      if (!pickData.ok) {
        finishError(pickData.error || "无法打开保存位置对话框。");
        return;
      }
      if (pickData.cancelled) {
        progressWrap.hidden = true;
        statusEl.textContent = "";
        setControlsDisabled(false);
        return;
      }
      state.saveId = pickData.save_id || "";
      state.busy = true;
      statusEl.textContent = "正在启动打包任务…";
      cancelBtn.textContent = "取消打包";
      return postForm(urls.start, {
        v: rid,
        save_id: state.saveId,
        mode: state.mode,
        start: state.start,
        length: state.length,
        pad: state.pad,
        quality: state.quality
      }).then(function (startRes) {
        if (!state.busy) return;
        var startData = startRes.data || {};
        if (!startData.ok || !startData.job) {
          finishError(startData.error || "无法启动打包任务。");
          return;
        }
        state.jobId = startData.job;
        statusEl.textContent = "正在准备 · 0%";
        schedulePoll(state.jobId);
      });
    }).catch(function () {
      finishError("网络请求失败，请重试。");
    });
  }

  openBtn.addEventListener("click", function () {
    initAroundCurrentTime();
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  });

  if (closeBtn) {
    closeBtn.addEventListener("click", function () {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    });
  }

  cancelBtn.addEventListener("click", function () {
    if (state.busy && state.jobId) {
      cancelActiveJob();
      statusEl.textContent = "已取消导出。";
      return;
    }
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
  });

  dialog.addEventListener("close", function () {
    if (state.busy || state.jobId) cancelActiveJob();
  });

  window.addEventListener("pagehide", function () {
    if (state.busy || state.jobId) cancelActiveJob();
  });

  modeButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.mode = btn.getAttribute("data-share-mode") === "full" ? "full" : "clip";
      updateSummary();
    });
  });

  padButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.pad = parseFloat(btn.getAttribute("data-share-pad")) || 0;
      updateSummary();
    });
  });

  qualityButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.quality = btn.getAttribute("data-share-quality") === "compact" ? "compact" : "lossless";
      updateSummary();
    });
  });

  eventButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      var evTime = parseFloat(btn.getAttribute("data-share-ev-t"));
      if (!Number.isFinite(evTime)) return;
      state.mode = "clip";
      state.start = evTime - state.length / 2;
      updateSummary();
    });
  });

  startRange.addEventListener("input", function () {
    state.start = parseFloat(startRange.value) || 0;
    updateSummary();
  });
  startNum.addEventListener("change", function () {
    state.start = parseFloat(startNum.value) || 0;
    updateSummary();
  });
  lengthRange.addEventListener("input", function () {
    state.length = parseFloat(lengthRange.value) || 30;
    updateSummary();
  });
  lengthNum.addEventListener("change", function () {
    state.length = parseFloat(lengthNum.value) || 30;
    updateSummary();
  });

  submitBtn.addEventListener("click", startExport);

  revealBtn.addEventListener("click", function () {
    if (!state.saveId) return;
    clearError();
    postForm(urls.reveal, { save_id: state.saveId }).then(function (res) {
      var data = res.data || {};
      if (!data.ok) setError(data.error || "无法打开文件位置。");
    }).catch(function () {
      setError("无法打开文件位置。");
    });
  });
})();
