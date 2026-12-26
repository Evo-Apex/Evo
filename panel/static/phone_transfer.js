(() => {
  const dialog = document.getElementById("phone-transfer-dialog");
  const open = document.getElementById("phone-transfer-open");
  if (!dialog || !open) return;
  const status = document.getElementById("phone-transfer-status");
  const qr = document.getElementById("phone-transfer-qr");
  const image = qr.querySelector("img");
  const retry = document.getElementById("phone-transfer-retry");
  const adapter = document.getElementById("phone-transfer-adapter");
  const ip = document.getElementById("phone-transfer-ip");
  const MAX_POLL_FAILURES = 3;
  const DEFAULT_ERROR = "连接中断，请重试。";
  const POLL_FAILED_ERROR = "连接中断，请重新生成二维码。";
  const EXPIRED_ERROR = "二维码已失效，请重新生成。手机扫了却连不上的话，看看手机和电脑是不是连着同一个 Wi-Fi，或者 Windows 防火墙有没有拦住 Evo。";
  const CJK_RE = /[\u4e00-\u9fff]/;
  let session;
  let timer;

  function transferError(message) {
    const err = new Error(message || DEFAULT_ERROR);
    err.isTransferError = true;
    return err;
  }
  function formatWaiting(remainingSeconds, reconnecting = false) {
    const total = Math.max(0, Math.ceil(remainingSeconds));
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    const left = mins > 0
      ? mins + " 分 " + String(secs).padStart(2, "0") + " 秒"
      : secs + " 秒";
    return (reconnecting ? "连接波动，正在重试 · 剩余 " : "等待手机扫码 · 剩余 ") + left;
  }
  function params(action, id) {
    return new URLSearchParams({ action, session: id, token: dialog.dataset.token, ip: ip.value });
  }
  async function send(action, id) {
    let response;
    try {
      response = await fetch(dialog.dataset.url, { method: "POST", body: params(action, id) });
    } catch {
      throw transferError(DEFAULT_ERROR);
    }
    const contentType = response.headers ? (response.headers.get("content-type") || "") : "";
    let data = null;
    if (contentType.toLowerCase().includes("application/json")) {
      try {
        data = await response.json();
      } catch {
        data = null;
      }
    }
    if (!response.ok) {
      const msg = data && typeof data.error === "string" ? data.error.trim() : "";
      throw transferError(msg && CJK_RE.test(msg) ? msg : DEFAULT_ERROR);
    }
    if (!data || typeof data !== "object") throw transferError(DEFAULT_ERROR);
    return data;
  }
  function finish(message, again) {
    clearTimeout(timer);
    qr.hidden = true;
    image.removeAttribute("src");
    status.textContent = message;
    retry.hidden = !again;
  }
  function cancel() {
    if (session) navigator.sendBeacon(dialog.dataset.url, params("cancel", session));
    session = undefined;
    clearTimeout(timer);
  }
  async function poll(id, deadline, failures = 0) {
    if (id !== session) return;
    try {
      const data = await send("state", id);
      if (id !== session) return;
      if (data.state === "sent") {
        finish("已发送，请在手机上查看导入结果。", true);
        return;
      }
      const remaining = Math.ceil((deadline - Date.now()) / 1000);
      if (data.state !== "waiting" || remaining <= 0) {
        finish(EXPIRED_ERROR, true);
        return;
      }
      status.textContent = formatWaiting(remaining);
      timer = setTimeout(() => poll(id, deadline, 0), 1000);
    } catch {
      if (id !== session) return;
      const remaining = Math.ceil((deadline - Date.now()) / 1000);
      if (remaining <= 0) {
        finish(EXPIRED_ERROR, true);
        return;
      }
      // 瞬时网络抖动允许连续重试 达到上限后再销毁二维码
      const nextFailures = failures + 1;
      if (nextFailures >= MAX_POLL_FAILURES) {
        finish(POLL_FAILED_ERROR, true);
        return;
      }
      status.textContent = formatWaiting(remaining, true);
      timer = setTimeout(() => poll(id, deadline, nextFailures), 1000);
    }
  }
  async function start(loadAdapters = false) {
    cancel();
    const id = crypto.randomUUID();
    session = id;
    finish("正在生成二维码…", false);
    ip.disabled = true;
    try {
      if (loadAdapters) {
        const previousIp = ip.value;
        const { interfaces } = await send("interfaces", id);
        if (id !== session) return;
        const list = Array.isArray(interfaces) ? interfaces : [];
        ip.replaceChildren(...list.map(({ ip: addr, name }) => new Option(name + " · " + addr, addr)));
        if (previousIp && list.some(({ ip: addr }) => addr === previousIp)) {
          ip.value = previousIp;
        } else {
          ip.value = list.length > 0 ? list[0].ip : "";
        }
        adapter.hidden = list.length <= 1;
      }
      const { image: source, seconds } = await send("start", id);
      if (id !== session) {
        navigator.sendBeacon(dialog.dataset.url, params("cancel", id));
        return;
      }
      image.src = source;
      qr.hidden = false;
      status.textContent = formatWaiting(seconds);
      poll(id, Date.now() + seconds * 1000, 0);
    } catch (error) {
      if (id === session) {
        const msg = error && error.isTransferError ? error.message : DEFAULT_ERROR;
        finish(msg, true);
      }
    } finally {
      if (id === session) ip.disabled = false;
    }
  }
  open.onclick = () => {
    dialog.showModal();
    adapter.hidden = true;
    start(true);
  };
  retry.onclick = () => start(true);
  ip.onchange = () => start();
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close();
  });
  dialog.addEventListener("close", cancel);
  const pageSig = window.__evoPageSignal;
  window.addEventListener("pagehide", cancel, pageSig ? { signal: pageSig } : undefined);
  if (Array.isArray(window.__evoPageCleanup)) window.__evoPageCleanup.push(cancel);
})();
