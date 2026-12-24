// 确认前只显示本机静音预览。下一步由后端状态决定，页面不能设置状态或指定对方文件。
(() => {
  const steps = {
    host: ["请选择一份整局录像"], guest: ["输入房主发来的邀请码", "join", "申请加入"],
    inspecting: ["正在检查本机录像…"], select: ["选择 30–300 秒", "create", "创建房间"],
    waiting: ["等待队友申请加入"], joining: ["正在验证邀请…"], pending: ["等待房主同意"],
    request: ["有一位队友申请加入", "approve", "同意加入"],
    joined: ["等待房主发送选段时间"], authorize: ["已同意加入", "publish", "发送查询信息"],
    finding: ["等待队友在本机查找"], search: ["是否查找同局录像？", "find", "同意在本机查找"],
    searching: ["正在查找本机整局录像…"], choose: ["请选择本机候选录像"],
    candidate: ["确认用于核对的选段", "offer", "同意交换匹配特征"],
    proposed: ["等待房主授权核对"], consent: ["队友已选好录像", "accept", "同意交换匹配特征"],
    analyzing: ["正在核对音画特征…"], verifying: ["等待双方核对结果…"],
    confirm: ["确认最终分享范围", "share", "确认分享此片段"], ready: ["双方已就绪"],
  };
  const fmt = n => String(+n.toFixed(6));
  const range = (start, length) => fmt(start) + "–" + fmt(start + length) + " 秒";
  function suggested(s) {
    const length = Math.min(s.length ?? 60, Math.floor(s.duration * 1e6) / 1e6);
    const start = s.host ? 0 : Math.max(0, Math.min(s.start - s.rough, s.duration - length));
    return [+start.toFixed(6), length];
  }
  function next(s) {
    if (s.state === "confirm" && s.mine != null) return ["已确认，等待队友确认"];
    return steps[s.state];
  }
  if (typeof module !== "undefined") { module.exports = { suggested, range, next }; return; }

  const root = document.getElementById("room");
  const el = id => document.getElementById("room-" + id);
  const { mode, token, url } = root.dataset;
  const video = el("video"), file = el("file"), game = el("game"), code = el("code");
  const start = el("start"), length = el("length"), button = el("next");
  let s, busy = false, timer, generation = 0, begin, end;
  let peer;
  const send = (op, key, values = {}, signal) => fetch(url, {
    signal,
    method: "POST", body: new URLSearchParams({ token, key: key || "", op, ...values }),
    keepalive: op === "leave",
  });

  function connect(session) {
    clearVideo();
    const status = text => { el("status").textContent = text; };
    const counts = new Map();
    const progress = (name, bytes, total) => {
      const now = performance.now();
      const first = counts.get(name)?.first ?? now;
      const mb = n => (n / 1048576).toFixed(2);
      const speed = now - first >= 500 ? " · " + mb(bytes * 1000 / (now - first)) + " MiB/s" : "";
      counts.set(name, { first, text: name + " " + mb(bytes) + " / " + mb(total) + " MiB" + speed });
      el("progress").textContent = [...counts.values()].map(item => item.text).join("　");
      el("progress").hidden = false;
    };
    async function request(op, values, signal) {
      const res = await send(op, session.key, values, signal);
      if (!res.ok) throw Error();
      if (op === "block" && res.headers.get("Content-Type") === "application/octet-stream") return res.arrayBuffer();
      const data = await res.json();
      if (data.error) throw Object.assign(Error(), { safe: data.error });
      return data;
    }
    const ticket = generation;
    const fail = text => { if (generation === ticket) reset(text); };
    peer = window.duoPeer.connect(session, request, status, progress,
      (sources, control, signal, stream) => window.loadDuoReview(session, sources, control, signal, status, fail, stream), fail);
  }

  function clearVideo() {
    video.pause();
    video.removeAttribute("src");
    video.load();
    el("preview").hidden = true;
  }

  function reset(message, closing = false) {
    ++generation;
    peer?.close();
    peer = null;
    el("progress").hidden = true;
    el("progress").textContent = "";
    clearTimeout(timer);
    if (s?.key) send("leave", s.key).catch(() => {});
    clearVideo();
    if (!closing && mode === "guest") file.replaceChildren(new Option("请选择录像", ""));
    code.value = file.value = "";
    busy = false;
    s = null;
    if (!closing) {
      render({ state: mode, host: mode === "host" });
      el("hint").textContent = message;
    }
  }

  function bounds() {
    if (!s.id) return;
    const result = s.result;
    begin = result ? result[s.host ? "a" : "b"] : start.valueAsNumber;
    const duration = result?.duration ?? length.valueAsNumber;
    end = begin + duration;
    const valid = begin >= 0 && duration >= 30 && duration <= 300 && end <= s.duration + 1e-9;
    button.disabled = !valid;
    el("play").disabled = !valid;
    el("bounds").textContent = valid ? "本人 " + range(begin, duration) + " · 共 " + fmt(duration) + " 秒"
      : "请在原片 " + fmt(s.duration) + " 秒内选择 30–300 秒。";
    video.pause();
    if (valid && video.readyState) video.currentTime = begin;
  }

  function render(data) {
    const old = s;
    s = data;
    const { state, host, result } = s;
    const [title, op, label] = next(s);
    const edit = state === "select" || state === "candidate";
    const final = op === "share";
    const changed = old?.state !== state || old?.mine !== s.mine;
    root.dataset.state = state;
    if (state === "ready" && peer) return peer.accept(s.sdp);
    el("status").textContent = title;
    game.disabled = start.disabled = length.disabled = false;
    button.hidden = !op;
    button.textContent = label || "";
    button.disabled = false;
    el("reject").hidden = state !== "request";
    el("leave").hidden = !s.key;
    el("invite").hidden = state !== "guest" && !s.code;
    el("copy").hidden = !s.code;
    code.readOnly = !!s.code;
    if (state !== "guest") code.value = s.code || "";
    el("library").hidden = !s.id && !["host", "choose"].includes(state);
    file.disabled = !["host", "select", "choose", "candidate"].includes(state);
    if (s.id) file.value = s.id;
    el("trim").hidden = !edit;
    el("track").hidden = !edit && !final;
    if (state === "choose" && changed) {
      file.replaceChildren(new Option("请选择录像", ""), ...s.choices.map(id => new Option(id, id)));
    }
    if (s.id && old?.version !== s.version) {
      [start.value, length.value] = suggested(s);
      game.value = "0";
      video.src = root.dataset.video + "&v=" + encodeURIComponent(s.id) + "&version=" + s.version;
      el("preview").hidden = false;
    } else if (!s.id && old?.id) clearVideo();
    if (changed && final) game.value = s.game ? "1" : "0";
    game.options[1].disabled = !(final ? s.game : s.hasGame);
    if (!s.id) el("bounds").textContent = "";
    else if (changed) bounds();
    else if (edit) button.disabled = el("play").disabled;
    el("query").textContent = result
      ? "房主 " + range(result.a, result.duration) + " · 队友 " + range(result.b, result.duration) +
        " · 偏移 " + fmt(result.offset) + " 秒"
      : s.length ? new Date(s.time * 1000).toLocaleString() + " · 房主选段 " + range(s.start, s.length) + (s.seconds ? " · 队友 " + range(s.b, s.seconds) : "") : "";
    let hint = "";
    if (state === "host" && file.options.length === 1) hint = "当前账号没有可用的整局录像。";
    if (state === "waiting") hint = "只把邀请码发给要一起复盘的队友。";
    if (state === "authorize") hint = "仅发送首帧时间、选段起点、时长及段内冠军事件时间。";
    if (state === "search") hint = "候选列表和预览仅留在本机。";
    if (state === "choose") hint = "按时间和公共事件列出 " + s.choices.length + " / " + s.total + " 份候选，尚未核对。";
    if (state === "select") hint = "建房不会发送特征。";
    if (edit && !s.hasGame) hint += "未确认独立游戏声，仅可使用画面。";
    if (edit && s.hasGame) hint += "游戏内语音可能录入游戏声，请确认后选择。";
    if (state === "candidate" || state === "consent") {
      hint += "只交换选段时间、开录差、公共画面事件指纹" +
        (state === "candidate" || s.audio ? "，双方都选游戏声时还会交换音量特征" : "") + "。不发送原片。";
    }
    if (result && state !== "verifying") hint = (s.mine == null ? "本人待确认" : "本人已确认" + (s.mine ? "画面及独立游戏声" : "仅画面")) +
      (s.theirs == null ? " · 对方待确认" : " · 对方已确认") + "。修改录像或选段请先撤销并退出。";
    el("hint").textContent = hint;
    if (state === "ready") {
      if (!window.RTCPeerConnection || !window.crypto?.subtle) return reset("当前面板不支持安全直连，请使用本地复盘。");
      connect(s);
      peer.accept(s.sdp);
    }
  }

  async function run(op) {
    if (busy) {
      if (op === "inspect") file.value = s.id || "";
      return;
    }
    clearTimeout(timer);
    busy = true;
    if (op !== "poll") {
      button.disabled = file.disabled = game.disabled = start.disabled = length.disabled = true;
    }
    const ticket = generation;
    const values = {};
    if (op === "join") values.code = code.value.trim();
    if (op === "inspect") values.id = file.value;
    if (["create", "offer", "share"].includes(op)) {
      Object.assign(values, { version: s.version, game: game.value });
      values.start = op === "share" ? s.result[s.host ? "a" : "b"] : start.value;
      values.length = op === "share" ? s.result.duration : length.value;
    }
    try {
      const res = await send(op, s.key, values);
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (ticket !== generation) {
        if (data.key) send("leave", data.key).catch(() => {});
        return;
      }
      if (data.error || data.state === "closed") return reset(data.error || "已退出房间。");
      render(data);
      if (ticket === generation) timer = setTimeout(() => run("poll"),
        s.busy || (s.state === "ready" && !s.sdp) || (s.state === "confirm" && s.mine != null) ? 180 : 1500);
    } catch {
      if (ticket === generation) reset("无法连接本机面板，请重试。");
    } finally {
      if (ticket === generation) busy = false;
    }
  }

  file.onchange = () => file.value ? run("inspect") : reset("请重新选择。");
  start.oninput = length.oninput = bounds;
  button.onclick = () => run(next(s)[1]);
  el("reject").onclick = () => run("reject");
  el("leave").onclick = () => reset("已退出，授权已撤销。");
  el("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(code.value); el("hint").textContent = "已复制，请私发给队友。"; }
    catch { code.select(); el("hint").textContent = "请按 Ctrl+C 复制。"; }
  };
  video.onloadedmetadata = bounds;
  video.ontimeupdate = () => { if (video.currentTime >= end) video.pause(); };
  video.onpause = () => { el("play").textContent = "预览选段"; };
  el("play").onclick = () => {
    if (!video.paused) return video.pause();
    video.currentTime = begin;
    el("play").textContent = "暂停预览";
    video.play().catch(() => { el("hint").textContent = "预览失败，请检查录像。"; });
  };
  const cleanup = () => reset("", true);
  window.addEventListener("pagehide", cleanup, { signal: window.__evoPageSignal });
  window.__evoPageCleanup?.push(cleanup);
  reset("");
})();
