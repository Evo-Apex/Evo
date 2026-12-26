// 双视角复盘虚拟局域网直连控制 仅使用 DOM API 构造界面 杜绝任何 HTML 字符串注入
(function () {
  "use strict";

  const INVITE_PREFIX = "evo-duo-lan:1:";
  const POLL_INTERVAL_MS = 1500;
  const ALIGN_POLL_MS = 300;
  const MIN_CLIP_SECONDS = 30;
  const MAX_CLIP_SECONDS = 300;

  const STATE_LABELS = {
    idle: "未连接",
    waiting: "等待队友加入",
    pending_approval: "待房主确认",
    approved: "已同意 等待双方共享片段",
    ready: "双方已就绪 直连播放中",
    closed: "房间已关闭",
    revoked: "因账号变更已撤销",
    expired: "房间已过期",
    denied: "加入被拒绝",
    locked: "房间已锁定"
  };

  const DIAG_BY_CODE = {
    timeout: "连接超时：请确认双方已加入同一个虚拟局域网，且房主电脑的 Windows 防火墙已放行本次临时 TCP 入站端口。队友端无需放行端口。",
    refused: "连接被拒绝：房主可能尚未创建房间、已关闭房间，或安全软件拦截了该临时端口。",
    fingerprint_mismatch: "TLS 证书指纹不匹配：连接目标与邀请码中的指纹不一致，已自动拦截。请房主重新复制最新邀请码。",
    unauthorized: "口令校验失败：邀请码无效或已过期，请房主重新创建房间并发送新邀请码。",
    locked: "房主房间已锁定或已有其他队友连接，请稍后重试或请房主重新创建房间。",
    denied: "房主已拒绝本次加入请求。",
    expired: "房间或邀请码已超过 15 分钟有效期，请房主重新创建加密房间。",
    invalid_invite: "邀请码格式不正确：请完整粘贴以 evo-duo-lan:1: 开头的邀请码。",
    closed: "房间已关闭，临时端口已释放。",
    guest_left: "对方已离开房间，临时端口已关闭。",
    account_changed: "账号状态发生变更，已自动关闭房间并断开直连。",
    data_cleared: "已清空本机战绩数据，直连房间已自动关闭并断开。",
    replaced: "已创建或加入新的直连房间，旧会话已关闭。",
    revoked: "账号状态发生变更，已自动关闭房间并断开直连。"
  };

  function diagnosticForCode(code, fallback = "") {
    if (code && Object.prototype.hasOwnProperty.call(DIAG_BY_CODE, code)) {
      return DIAG_BY_CODE[code];
    }
    return fallback || "虚拟局域网连接出现问题，请检查双方组网状态和防火墙设置后重试。";
  }

  function isValidInvite(raw) {
    if (typeof raw !== "string") return false;
    const trimmed = raw.trim();
    return trimmed.startsWith(INVITE_PREFIX) && trimmed.length > INVITE_PREFIX.length + 6;
  }

  function formatRemaining(expiresAtSec, nowSec = Date.now() / 1000) {
    if (!Number.isFinite(expiresAtSec)) return "剩余 --:--";
    const left = Math.max(0, Math.floor(expiresAtSec - nowSec));
    const mm = String(Math.floor(left / 60)).padStart(2, "0");
    const ss = String(left % 60).padStart(2, "0");
    return "剩余 " + mm + ":" + ss;
  }

  function canConfirmClip(opts) {
    if (!opts) return false;
    const { role, source, videoReady, duration, start, length, previewAck } = opts;
    if (role !== "host" && role !== "guest") return false;
    if (!source || source.kind === "vlan") return false;
    if (!videoReady || !previewAck) return false;
    if (![duration, start, length].every(Number.isFinite)) return false;
    if (duration < MIN_CLIP_SECONDS || start < 0) return false;
    if (length < MIN_CLIP_SECONDS || length > MAX_CLIP_SECONDS) return false;
    return start + length <= duration + 1e-6;
  }

  if (typeof document === "undefined") {
    module.exports = { diagnosticForCode, canConfirmClip, formatRemaining, isValidInvite };
    return;
  }

  const page = document.getElementById("duo-page");
  const panel = document.getElementById("duo-vlan-panel");
  if (!page || !panel) return;

  const byId = id => document.getElementById(id);
  const modePill = byId("duo-mode-pill");
  const modeLocalBtn = byId("duo-mode-local");
  const modeVlanBtn = byId("duo-mode-vlan");
  const roleHostBtn = byId("duo-vlan-role-host");
  const roleGuestBtn = byId("duo-vlan-role-guest");
  const privacyAck = byId("duo-vlan-privacy-ack");
  const hostPane = byId("duo-vlan-host-pane");
  const guestPane = byId("duo-vlan-guest-pane");
  const nicSelect = byId("duo-vlan-nic");
  const refreshNicBtn = byId("duo-vlan-refresh-nic");
  const nicWarn = byId("duo-vlan-nic-warn");
  const createBtn = byId("duo-vlan-create");
  const inviteBox = byId("duo-vlan-invite-box");
  const inviteCode = byId("duo-vlan-invite-code");
  const copyInviteBtn = byId("duo-vlan-copy-invite");
  const ttlEl = byId("duo-vlan-ttl");
  const approvalBox = byId("duo-vlan-approval");
  const approvalText = byId("duo-vlan-approval-text");
  const approveYesBtn = byId("duo-vlan-approve-yes");
  const approveNoBtn = byId("duo-vlan-approve-no");
  const joinCode = byId("duo-vlan-join-code");
  const guestName = byId("duo-vlan-guest-name");
  const joinBtn = byId("duo-vlan-join");
  const sessionBox = byId("duo-vlan-session-box");
  const statePill = byId("duo-vlan-state-pill");
  const peerPill = byId("duo-vlan-peer-pill");
  const closeBtn = byId("duo-vlan-close");
  const clipStart = byId("duo-vlan-clip-start");
  const clipLength = byId("duo-vlan-clip-length");
  const clipQuality = byId("duo-vlan-clip-quality");
  const previewAck = byId("duo-vlan-preview-ack");
  const confirmClipBtn = byId("duo-vlan-confirm-clip");
  const clipStatus = byId("duo-vlan-clip-status");
  const diagEl = byId("duo-vlan-diag");
  const videoA = byId("duo-video-a");
  const videoB = byId("duo-video-b");

  const csrfToken = page.dataset.token || "";
  const urls = {
    interfaces: panel.dataset.vlanInterfaces || "/tools/duo-review/vlan/interfaces",
    hostCreate: panel.dataset.vlanHostCreate || "/tools/duo-review/vlan/host/create",
    hostApprove: panel.dataset.vlanHostApprove || "/tools/duo-review/vlan/host/approve",
    guestJoin: panel.dataset.vlanGuestJoin || "/tools/duo-review/vlan/guest/join",
    clipConfirm: panel.dataset.vlanClipConfirm || "/tools/duo-review/vlan/clip/confirm",
    status: panel.dataset.vlanStatus || "/tools/duo-review/vlan/status",
    sync: panel.dataset.vlanSync || "/tools/duo-review/vlan/sync",
    align: panel.dataset.vlanAlign || "/tools/duo-review/vlan/align",
    close: panel.dataset.vlanClose || "/tools/duo-review/vlan/close"
  };

  let mode = "local";
  let role = "host";
  let interfaces = [];
  let roomActive = false;
  let pairLoaded = false;
  let expiresAt = null;
  let lastSeq = 0;
  let pollTimer = null;
  let ttlTimer = null;
  let alignTask = null;
  let lastPreviewSourceId = "";
  let busyCreate = false;
  let busyJoin = false;
  let busyConfirm = false;

  const bridge = () => window.__evoDuoBridge || null;

  function showDiag(message) {
    if (!diagEl) return;
    if (!message) {
      diagEl.textContent = "";
      diagEl.hidden = true;
      return;
    }
    diagEl.textContent = message;
    diagEl.hidden = false;
  }

  async function postForm(url, params, options = {}) {
    const body = new URLSearchParams({ token: csrfToken, ...params });
    return fetch(url, {
      method: "POST",
      body,
      keepalive: !!options.keepalive,
      signal: options.signal || AbortSignal.timeout(options.timeoutMs || 15000)
    });
  }

  async function getJson(url) {
    const sep = url.includes("?") ? "&" : "?";
    const resp = await fetch(url + sep + "t=" + encodeURIComponent(csrfToken), {
      cache: "no-store",
      signal: AbortSignal.timeout(10000)
    });
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok && data.ok !== false, status: resp.status, data };
  }

  function updateActionGates() {
    const acked = !!privacyAck?.checked;
    if (createBtn) createBtn.disabled = busyCreate || !acked || !nicSelect?.value || roomActive;
    if (joinBtn) joinBtn.disabled = busyJoin || !acked || !isValidInvite(joinCode?.value || "") || roomActive;
    updateClipConfirmState();
  }

  function updateNicWarning() {
    if (!nicWarn || !nicSelect) return;
    const picked = interfaces.find(item => item.ip === nicSelect.value);
    const risky = !!(picked && (picked.risk_note || picked.kind === "radmin"));
    nicWarn.hidden = !risky;
  }

  function renderInterfaces(list) {
    interfaces = Array.isArray(list) ? list : [];
    if (!nicSelect) return;
    nicSelect.textContent = "";
    if (!interfaces.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "未检测到可用的局域网或虚拟网卡";
      nicSelect.append(opt);
      updateNicWarning();
      updateActionGates();
      return;
    }
    let preferredIndex = interfaces.findIndex(item => item.kind === "cgnat" || item.kind === "virtual");
    if (preferredIndex < 0) preferredIndex = 0;
    interfaces.forEach((item, idx) => {
      const opt = document.createElement("option");
      opt.value = item.ip || "";
      const parts = [item.label || item.ifname || "网卡", item.ip];
      if (item.risk_note || item.kind === "radmin") parts.push("公共风险");
      opt.textContent = parts.filter(Boolean).join(" · ");
      if (idx === preferredIndex) opt.selected = true;
      nicSelect.append(opt);
    });
    updateNicWarning();
    updateActionGates();
  }

  async function loadInterfaces() {
    if (refreshNicBtn) refreshNicBtn.disabled = true;
    try {
      const res = await getJson(urls.interfaces);
      if (res.ok) {
        renderInterfaces(res.data.interfaces || []);
        if (!res.data.interfaces?.length) {
          showDiag("未检测到可用的虚拟局域网或私有网段 IPv4 地址。请先开启 EasyTier / Tailscale / UU / 蒲公英后再点刷新网卡。");
        }
      } else {
        renderInterfaces([]);
        showDiag(res.data.error || "获取网卡列表失败，请稍后刷新重试。");
      }
    } catch {
      renderInterfaces([]);
      showDiag("获取网卡列表超时，请重试。");
    } finally {
      if (refreshNicBtn) refreshNicBtn.disabled = false;
    }
  }

  function mySideIndex() {
    return role === "guest" ? 1 : 0;
  }

  function getPreviewInfo() {
    const b = bridge();
    const side = mySideIndex();
    const source = b ? b.getSource(side) : null;
    const video = b ? b.getVideo(side) : (side === 0 ? videoA : videoB);
    const videoReady = !!(video && video.readyState >= 1 && Number.isFinite(video.duration) && video.duration >= MIN_CLIP_SECONDS);
    const duration = videoReady ? video.duration : (source?.duration || 0);
    return { source, videoReady, duration };
  }

  function syncPreviewDefaults() {
    const info = getPreviewInfo();
    if (!info.source || info.source.kind === "vlan" || !info.videoReady) return;
    if (info.source.id !== lastPreviewSourceId) {
      lastPreviewSourceId = info.source.id;
      const defaultLen = Math.min(MAX_CLIP_SECONDS, Math.max(MIN_CLIP_SECONDS, Math.floor(info.duration)));
      if (clipStart) clipStart.value = "0";
      if (clipLength) clipLength.value = String(Math.min(60, defaultLen));
      if (previewAck) previewAck.checked = false;
    }
  }

  function updateClipConfirmState() {
    syncPreviewDefaults();
    if (!confirmClipBtn) return;
    if (pairLoaded) {
      confirmClipBtn.disabled = true;
      return;
    }
    const info = getPreviewInfo();
    const startVal = clipStart?.valueAsNumber;
    const lenVal = clipLength?.valueAsNumber;
    const ok = roomActive && !busyConfirm && canConfirmClip({
      role,
      source: info.source,
      videoReady: info.videoReady,
      duration: info.duration,
      start: startVal,
      length: lenVal,
      previewAck: !!previewAck?.checked
    });
    confirmClipBtn.disabled = !ok;
  }

  function stopTimers() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (ttlTimer) {
      clearInterval(ttlTimer);
      ttlTimer = null;
    }
    cancelAlignTask();
  }

  function startTtlTimer() {
    if (ttlTimer) clearInterval(ttlTimer);
    const paint = () => {
      if (ttlEl) ttlEl.textContent = formatRemaining(expiresAt);
    };
    paint();
    ttlTimer = setInterval(paint, 1000);
  }

  function startPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      pollStatus();
    }, POLL_INTERVAL_MS);
  }

  function resetRoomUi() {
    stopTimers();
    roomActive = false;
    pairLoaded = false;
    expiresAt = null;
    lastSeq = 0;
    lastPreviewSourceId = "";
    if (inviteBox) inviteBox.hidden = true;
    if (approvalBox) approvalBox.hidden = true;
    if (sessionBox) sessionBox.hidden = true;
    if (clipStatus) clipStatus.textContent = "";
    if (previewAck) previewAck.checked = false;
    bridge()?.setVlanHooks(null);
    updateActionGates();
  }

  function applyRoleUi(nextRole) {
    role = nextRole === "guest" ? "guest" : "host";
    const isHost = role === "host";
    roleHostBtn?.classList.toggle("on", isHost);
    roleHostBtn?.setAttribute("aria-pressed", isHost ? "true" : "false");
    roleGuestBtn?.classList.toggle("on", !isHost);
    roleGuestBtn?.setAttribute("aria-pressed", !isHost ? "true" : "false");
    if (hostPane) hostPane.hidden = !isHost;
    if (guestPane) guestPane.hidden = isHost;
    lastPreviewSourceId = "";
    updateClipConfirmState();
  }

  function applyModeUi(nextMode) {
    const isVlan = nextMode === "vlan";
    mode = isVlan ? "vlan" : "local";
    modeLocalBtn?.classList.toggle("on", !isVlan);
    modeLocalBtn?.setAttribute("aria-pressed", !isVlan ? "true" : "false");
    modeVlanBtn?.classList.toggle("on", isVlan);
    modeVlanBtn?.setAttribute("aria-pressed", isVlan ? "true" : "false");
    if (modePill) {
      modePill.textContent = isVlan ? "虚拟局域网直连" : "纯本地 · 不上传";
      modePill.classList.toggle("duo-pill-local", !isVlan);
      modePill.classList.toggle("duo-pill-vlan", isVlan);
    }
    panel.hidden = !isVlan;
    showDiag("");
    bridge()?.setVlanMode(isVlan);
    if (isVlan) {
      loadInterfaces();
      pollStatus(true);
    } else {
      if (roomActive) {
        closeRoom("mode_switch", true);
      } else {
        resetRoomUi();
      }
    }
  }

  function cancelAlignTask() {
    if (!alignTask) return;
    if (alignTask.timer) clearTimeout(alignTask.timer);
    if (alignTask.job) {
      postForm(urls.align, { job: alignTask.job, cancel: 1 }, { keepalive: true }).catch(() => {});
    }
    alignTask = null;
  }

  async function pollVlanAlign(task) {
    try {
      const resp = await postForm(urls.align, task.params, { timeoutMs: 10000 });
      if (!resp.ok) throw new Error("align_http");
      const data = await resp.json();
      if (task !== alignTask) {
        if (data.job) postForm(urls.align, { job: data.job, cancel: 1 }, { keepalive: true }).catch(() => {});
        return;
      }
      if (data.job) {
        task.job = task.params.job = data.job;
        if (data.total) {
          bridge()?.setResultText("正在对齐直连双视角，已处理 " + (data.checked || 0) + " / " + data.total + "…");
        }
        task.timer = setTimeout(() => pollVlanAlign(task), ALIGN_POLL_MS);
        return;
      }
      alignTask = null;
      if (data.error) {
        bridge()?.setResultText(data.error);
        return;
      }
      if (Number.isFinite(data.offset)) {
        const applied = bridge()?.setAlignOffset(data.offset, data.method);
        if (applied) {
          const win = bridge()?.getWindowInputs();
          sendSync({
            action: "seek",
            pos: 0,
            rate: 1,
            start: win?.start,
            length: win?.length,
            offset: data.offset
          });
        }
      } else {
        bridge()?.setResultText("对齐未返回有效偏移，请手动微调。");
      }
    } catch {
      if (task === alignTask) {
        alignTask = null;
        bridge()?.setResultText("直连对齐失败，请检查双方连接状态后重试。已保留原偏移。");
      }
    }
  }

  function runVlanAlign(payload) {
    if (alignTask) {
      cancelAlignTask();
      bridge()?.setResultText("已取消对齐，保留原偏移。");
      return;
    }
    const params = { start: payload.start, length: payload.length };
    if (Number.isFinite(payload.anchor)) params.anchor = payload.anchor;
    bridge()?.setResultText("正在分析虚拟局域网直连双视角片段…");
    alignTask = { params, job: null, timer: null };
    pollVlanAlign(alignTask);
  }

  async function sendSync(cmd) {
    if (!roomActive || !pairLoaded) return;
    const params = { action: cmd.action };
    if (Number.isFinite(cmd.pos)) params.pos = String(cmd.pos);
    if (Number.isFinite(cmd.rate)) params.rate = String(cmd.rate);
    if (Number.isFinite(cmd.offset)) params.offset = String(cmd.offset);
    if (Number.isFinite(cmd.start)) params.start = String(cmd.start);
    if (Number.isFinite(cmd.length)) params.length = String(cmd.length);
    try {
      const resp = await postForm(urls.sync, params, { timeoutMs: 8000 });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.ok && data.sync && Number.isFinite(data.sync.seq)) {
        if (data.sync.seq > lastSeq) lastSeq = data.sync.seq;
      }
    } catch {
      // 网络波动由下一次状态轮询兜底
    }
  }

  function renderStatus(data) {
    const stateKey = data.state || "idle";
    if (statePill) statePill.textContent = STATE_LABELS[stateKey] || stateKey;
    if (data.expires_at) {
      expiresAt = data.expires_at;
      if (!ttlTimer) startTtlTimer();
    }
    if (data.role === "host" || data.role === "guest") {
      if (role !== data.role) applyRoleUi(data.role);
    }
    if (peerPill) {
      if (role === "host") {
        peerPill.textContent = data.guest_name
          ? "队友：" + data.guest_name + (data.guest_ready ? "（已共享）" : "")
          : (data.guest_ready ? "队友已共享" : "等待队友加入");
      } else {
        peerPill.textContent = data.host_ready ? "房主已共享片段" : "已连接房主";
      }
    }
    if (role === "host" && data.invite && inviteBox && inviteCode) {
      inviteCode.value = data.invite;
      inviteBox.hidden = false;
    }
    if (approvalBox && role === "host") {
      const showApprove = stateKey === "pending_approval";
      approvalBox.hidden = !showApprove;
      if (showApprove && approvalText) {
        approvalText.textContent = (data.guest_name || "队友") + " 请求加入你的加密复盘房间";
      }
    }
    if (clipStatus && !pairLoaded) {
      const meReady = role === "host" ? !!data.host_ready : !!data.guest_ready;
      const otherReady = role === "host" ? !!data.guest_ready : !!data.host_ready;
      if (meReady && otherReady) clipStatus.textContent = "双方已就绪，正在载入直连双视角…";
      else if (meReady) clipStatus.textContent = "已共享你的片段，等待对方预览并确认…";
      else if (otherReady) clipStatus.textContent = "对方已共享片段，请预览并确认你的片段。";
    }
    const terminal = ["closed", "revoked", "expired", "denied", "locked"].includes(stateKey);
    if (!data.active || terminal) {
      const wasActive = roomActive;
      const reasonCode = data.error_code
        || (data.close_reason && !["closed", "user", "mode_switch"].includes(data.close_reason) ? data.close_reason : "")
        || (terminal ? stateKey : "");
      if (reasonCode && !["closed", "user", "mode_switch", "idle"].includes(reasonCode)) {
        showDiag(diagnosticForCode(reasonCode, data.error || data.close_reason));
      }
      resetRoomUi();
      if (wasActive || stateKey === "revoked") bridge()?.releaseMedia();
      return;
    }
    roomActive = true;
    if (sessionBox) sessionBox.hidden = false;
    if (stateKey === "ready" && data.media_urls?.host && data.media_urls?.guest) {
      if (!pairLoaded) {
        pairLoaded = true;
        lastSeq = Number.isFinite(data.sync?.seq) ? data.sync.seq : 0;
        if (clipStatus) clipStatus.textContent = "双方片段已就绪，正在通过加密直连播放。";
        const b = bridge();
        if (b) {
          b.setVlanHooks({ onCommand: sendSync, onAlign: runVlanAlign });
          b.loadVlanPair(data.media_urls.host, data.media_urls.guest, {
            hostTitle: "房主视角",
            guestTitle: data.guest_name ? "队友 · " + data.guest_name : "队友视角",
            hostDuration: data.host_duration,
            guestDuration: data.guest_duration,
            hostHasMeta: !!data.has_host_meta,
            guestHasMeta: !!data.has_guest_meta
          });
        }
      } else if (data.sync && Number.isFinite(data.sync.seq) && data.sync.seq > lastSeq) {
        lastSeq = data.sync.seq;
        if (data.sync.by && data.sync.by !== role) {
          bridge()?.applyRemoteSync({
            playing: data.sync.playing,
            pos: data.sync.pos,
            rate: data.sync.rate,
            offset: data.sync.offset,
            start: data.sync.start,
            length: data.sync.length
          });
        }
      }
    }
    updateActionGates();
  }

  async function pollStatus(initialCheck = false) {
    try {
      const res = await getJson(urls.status);
      if (!res.ok) {
        if (!initialCheck && res.status === 403) {
          showDiag(diagnosticForCode("revoked"));
          resetRoomUi();
        }
        return;
      }
      if (!res.data.active && initialCheck) return;
      renderStatus(res.data);
      if (res.data.active && !pollTimer) startPolling();
    } catch {
      if (!initialCheck) showDiag(diagnosticForCode("timeout"));
    }
  }

  async function createRoom() {
    if (busyCreate || !privacyAck?.checked || !nicSelect?.value) return;
    busyCreate = true;
    showDiag("");
    updateActionGates();
    try {
      const resp = await postForm(urls.hostCreate, {
        ip: nicSelect.value,
        privacy_confirmed: "1"
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showDiag(diagnosticForCode(data.code, data.error));
        return;
      }
      roomActive = true;
      expiresAt = data.expires_at || null;
      if (inviteCode) inviteCode.value = data.invite || "";
      if (inviteBox) inviteBox.hidden = false;
      if (sessionBox) sessionBox.hidden = false;
      startTtlTimer();
      startPolling();
      renderStatus(data.status || { active: true, role: "host", state: data.state || "waiting", invite: data.invite, expires_at: data.expires_at });
    } catch {
      showDiag(diagnosticForCode("timeout", "创建加密房间失败，请检查网卡和本地防火墙后重试。"));
    } finally {
      busyCreate = false;
      updateActionGates();
    }
  }

  async function approveGuest(allow) {
    if (approveYesBtn) approveYesBtn.disabled = true;
    if (approveNoBtn) approveNoBtn.disabled = true;
    try {
      const resp = await postForm(urls.hostApprove, { approve: allow ? "1" : "0" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showDiag(diagnosticForCode(data.code, data.error));
        return;
      }
      if (approvalBox) approvalBox.hidden = true;
      if (data.status) renderStatus(data.status);
      else pollStatus();
    } catch {
      showDiag("处理队友加入请求失败，请重试。");
    } finally {
      if (approveYesBtn) approveYesBtn.disabled = false;
      if (approveNoBtn) approveNoBtn.disabled = false;
    }
  }

  async function joinRoom() {
    const code = (joinCode?.value || "").trim();
    if (busyJoin || !privacyAck?.checked) return;
    if (!isValidInvite(code)) {
      showDiag(diagnosticForCode("invalid_invite"));
      return;
    }
    busyJoin = true;
    showDiag("");
    updateActionGates();
    try {
      const resp = await postForm(urls.guestJoin, {
        invite: code,
        privacy_confirmed: "1",
        name: (guestName?.value || "队友").trim().slice(0, 24) || "队友"
      }, { timeoutMs: 25000 });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showDiag(diagnosticForCode(data.code, data.error));
        return;
      }
      roomActive = true;
      if (sessionBox) sessionBox.hidden = false;
      startPolling();
      renderStatus(data.status || { active: true, role: "guest", state: data.state || "pending_approval" });
    } catch {
      showDiag(diagnosticForCode("timeout"));
    } finally {
      busyJoin = false;
      updateActionGates();
    }
  }

  async function confirmClip() {
    if (busyConfirm || !roomActive) return;
    const info = getPreviewInfo();
    const startVal = clipStart?.valueAsNumber;
    const lenVal = clipLength?.valueAsNumber;
    if (!canConfirmClip({
      role,
      source: info.source,
      videoReady: info.videoReady,
      duration: info.duration,
      start: startVal,
      length: lenVal,
      previewAck: !!previewAck?.checked
    })) {
      showDiag("请先在下方选择并载入你的视角，确认片段在 30–300 秒内，并勾选已预览确认。");
      return;
    }
    busyConfirm = true;
    showDiag("");
    if (clipStatus) clipStatus.textContent = "正在准备并校验共享片段…";
    updateClipConfirmState();
    try {
      const resp = await postForm(urls.clipConfirm, {
        source: info.source.id,
        start: String(startVal),
        length: String(lenVal),
        quality: clipQuality?.value || "lossless",
        preview_confirmed: "1"
      }, { timeoutMs: 60000 });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        if (clipStatus) clipStatus.textContent = "";
        showDiag(diagnosticForCode(data.code, data.error || "共享片段准备失败，请重试。"));
        return;
      }
      if (clipStatus) clipStatus.textContent = "已确认并准备共享片段，等待对方就绪。";
      if (data.status) renderStatus(data.status);
      else pollStatus();
    } catch {
      if (clipStatus) clipStatus.textContent = "";
      showDiag("准备共享片段超时，如视频较大请尝试改用 720p30 省流量或缩短时长。");
    } finally {
      busyConfirm = false;
      updateClipConfirmState();
    }
  }

  function closeRoom(reason = "user", keepalive = false) {
    const shouldPost = roomActive;
    resetRoomUi();
    if (mode === "vlan") bridge()?.releaseMedia();
    if (shouldPost) {
      postForm(urls.close, { reason }, { keepalive }).catch(() => {});
    }
  }

  async function copyInvite() {
    const text = inviteCode?.value || "";
    if (!text) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        inviteCode.select();
        document.execCommand("copy");
      }
      copyInviteBtn.textContent = "已复制";
      setTimeout(() => {
        if (copyInviteBtn) copyInviteBtn.textContent = "复制邀请码";
      }, 1500);
    } catch {
      inviteCode?.select();
      showDiag("自动复制失败，请手动全选复制邀请码。");
    }
  }

  const scope = { signal: window.__evoPageSignal };
  modeLocalBtn?.addEventListener("click", () => applyModeUi("local"), scope);
  modeVlanBtn?.addEventListener("click", () => applyModeUi("vlan"), scope);
  roleHostBtn?.addEventListener("click", () => applyRoleUi("host"), scope);
  roleGuestBtn?.addEventListener("click", () => applyRoleUi("guest"), scope);
  privacyAck?.addEventListener("change", updateActionGates, scope);
  nicSelect?.addEventListener("change", () => {
    updateNicWarning();
    updateActionGates();
  }, scope);
  refreshNicBtn?.addEventListener("click", loadInterfaces, scope);
  createBtn?.addEventListener("click", createRoom, scope);
  copyInviteBtn?.addEventListener("click", copyInvite, scope);
  approveYesBtn?.addEventListener("click", () => approveGuest(true), scope);
  approveNoBtn?.addEventListener("click", () => approveGuest(false), scope);
  joinCode?.addEventListener("input", updateActionGates, scope);
  joinBtn?.addEventListener("click", joinRoom, scope);
  closeBtn?.addEventListener("click", () => closeRoom("user", false), scope);
  clipStart?.addEventListener("input", updateClipConfirmState, scope);
  clipLength?.addEventListener("input", updateClipConfirmState, scope);
  previewAck?.addEventListener("change", updateClipConfirmState, scope);
  confirmClipBtn?.addEventListener("click", confirmClip, scope);

  for (const v of [videoA, videoB]) {
    if (!v) continue;
    for (const ev of ["loadedmetadata", "loadeddata", "durationchange", "emptied", "error"]) {
      v.addEventListener(ev, updateClipConfirmState, scope);
    }
  }

  const initParams = new URLSearchParams(window.location?.search || "");
  if (initParams.get("mode") === "vlan") {
    if (initParams.get("role") === "guest") applyRoleUi("guest");
    applyModeUi("vlan");
  }

  function cleanup() {
    stopTimers();
    if (roomActive) {
      postForm(urls.close, { reason: "leave" }, { keepalive: true }).catch(() => {});
      roomActive = false;
    }
  }

  window.addEventListener("pagehide", cleanup, scope);
  window.__evoPageCleanup?.push(cleanup);
})();
