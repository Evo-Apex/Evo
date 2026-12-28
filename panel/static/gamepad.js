// 只操作当前 Evo 窗口里的控件。标准手柄：左杆选区、右杆滚动、A 确认、B 取消或返回。
(function () {
  "use strict";
  if (!navigator.getGamepads || window !== window.top) return;

  const controls = "a[href], button:not(.win-btn), input:is([type=checkbox],[type=radio]), select:not([multiple]), summary, [role=button][tabindex]";
  const popup = '#acct-chip[aria-expanded=true], #usage-open[aria-expanded=true], #pool-open[aria-expanded=true], .rec-more[aria-expanded=true]';
  const filterLinks = ".filters .seg a[href]";
  const readOnlyCard = "main :is(section.card, .stat-row > .card):not(:has(a, button, input, select, summary, .card, [role=button]))";
  const targets = controls + ", " + readOnlyCard;
  function region(el) {
    return el.matches(".peek-more, .map-match-link") ? el.closest(".peek-card, tr") || el : el;
  }
  let selected = null;

  function scope() {
    const dialogs = document.querySelectorAll("dialog[open]");
    const trigger = document.querySelector(popup);
    const dialog = dialogs[dialogs.length - 1];
    return document.activeElement.closest("dialog[open]") || dialog ||
      (trigger && document.getElementById(trigger.getAttribute("aria-controls"))) || document;
  }

  function eligible(el) {
    return el && el.matches(targets) && !el.matches(":disabled") &&
      !el.closest('#evo-toasts, [hidden], [inert], [aria-hidden=true], [aria-disabled=true], [aria-busy=true]') &&
      !el.closest("details:not([open]) > :not(summary)") &&
      el.getClientRects().length && getComputedStyle(el).visibility === "visible";
  }

  function clear() {
    selected?.classList.remove("pad-focus");
    selected = null;
  }

  function focus(el) {
    clear();
    if (!el || !active()) return;
    selected = el;
    if (el.matches(readOnlyCard)) el.tabIndex = -1;
    el.classList.add("pad-focus");
    el.focus({ preventScroll: true });
    region(el).scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
  }

  // 不能盲按滚出视野、被弹层遮住或已被替换的按钮。
  function visible(el) {
    el = region(el);
    const r = el.getBoundingClientRect();
    const y = (Math.max(0, r.top) + Math.min(innerHeight, r.bottom)) / 2;
    return el.contains(document.elementFromPoint(r.x + r.width / 2, y));
  }

  function move(dx, dy) {
    const root = scope();
    const items = Array.from(root.querySelectorAll(targets)).filter(eligible);
    const current = items.includes(document.activeElement) && visible(document.activeElement)
      ? document.activeElement : (selected && items.find(el => el.closest("main") && visible(el))) ||
        items.find(el => el.matches(".nav a.active")) || items.find(el => el.matches(".nav-group-link[aria-current='true']")) ||
        items.find(visible) || items[0];
    if (!current) return;
    if (!dx && !dy) return focus(current);
    const area = region(current);
    const from = area.getBoundingClientRect();
    const group = area.closest(".card, .ov-mode-bar");
    const acrossCards = dx && area.matches(".card, tr");
    // 侧栏导航项向右直接进入内容区，避免斜跳到上方的消息或主题按钮。
    const enterMain = dx > 0 && current.matches(".nav a, #acct-chip");
    let best = current, cost = Infinity;
    for (const el of items) {
      if (enterMain && !el.closest("main")) continue;
      if (dy && !!current.closest("#side") !== !!el.closest("#side")) continue;
      const target = region(el);
      const to = target.getBoundingClientRect();
      const x = to.x + to.width / 2 - from.x - from.width / 2;
      const y = to.y + to.height / 2 - from.y - from.height / 2;
      const forward = dx * x + dy * y;
      if (forward <= 2) continue;
      // 跨卡时按整卡判定是否同行、同列，卡内按钮可能靠边，不能因此跳过相邻一行。
      const other = target.closest(".card, .ov-mode-bar");
      const box = other && other !== group && (dy || acrossCards) ? other.getBoundingClientRect() : to;
      const gap = dx ? Math.max(0, box.top - from.bottom, from.top - box.bottom)
        : Math.max(0, box.left - from.right, from.left - box.right);
      // 整卡左右只走同一排，不能斜跳到筛选栏。最左侧再向左回到当前导航项。
      if (acrossCards && (gap || el.closest("#side"))) continue;
      // 上下按边缘间距选取，宽卡片的中心或右下角链接可能离当前选区很远。
      const distance = dy ? Math.max(0, to.top - from.bottom, from.top - to.bottom) : forward;
      const score = distance + 4 * gap + Math.abs(dx ? y : x) * (dy && !gap ? 0.04 : 0.4);
      if (score < cost) { best = el; cost = score; }
    }
    if (dx < 0 && ((acrossCards && best === current) || (area.closest("main") && best.closest("#side")))) {
      best = items.find(el => el.matches(".nav a.active")) || items.find(el => el.matches(".nav-group-link[aria-current='true']")) ||
        items.find(el => el.id === "acct-chip") || current;
    }
    focus(best);
  }

  // WebView2 的原生下拉菜单需要真实鼠标或键盘激活。用弹窗选，确认前不改变表单值。
  function choose(select) {
    const dialog = document.createElement("dialog");
    dialog.className = "dialog pad-options";
    dialog.setAttribute("aria-label", select.getAttribute("aria-label") || "选择选项");
    for (const option of select.options) {
      if (option.matches(":disabled, [hidden]")) continue;
      const button = document.createElement("button");
      button.className = "btn";
      button.textContent = option.label;
      button.autofocus = option.selected;
      button.onclick = () => {
        dialog.close();
        if (option.selected) return;
        option.selected = true;
        select.dispatchEvent(new Event("input", { bubbles: true }));
        select.dispatchEvent(new Event("change", { bubbles: true }));
      };
      dialog.append(button);
    }
    if (!dialog.childElementCount) return;
    dialog.onclose = () => dialog.remove();
    document.body.append(dialog);
    dialog.showModal();
    focus(dialog.querySelector("[autofocus]") || dialog.firstElementChild);
  }

  function confirmSelection() {
    // 设置开关异步保存时，重复确认不能把焦点移到其他按钮。
    if (selected === document.activeElement && selected?.closest("[aria-busy=true]") && scope().contains(selected)) return;
    if (selected !== document.activeElement || !eligible(selected) || !scope().contains(selected) || !visible(selected)) {
      return move(0, 0);
    }
    if (selected.matches(readOnlyCard)) return;
    if (selected.matches("select")) return choose(selected);
    // 筛选会重载页面。同一网址可能对应多个分组的默认选项，只记下手柄选中的位置。
    if (selected.matches(filterLinks)) {
      const position = Array.from(document.querySelectorAll(filterLinks)).indexOf(selected);
      try { sessionStorage.setItem("evo-pad-filter", String(position)); } catch {}
    }
    selected.click();
    if (selected !== document.activeElement || !scope().contains(selected)) move(0, 0);
  }

  function confirmDiscard() {
    const title = "放弃未保存的修改";
    const message = "返回上一页会放弃未保存的战绩修改。";
    if (typeof window.evoConfirm === "function") {
      return window.evoConfirm({ title, message, confirmText: "放弃修改", cancelText: "继续编辑", danger: true });
    }

    // 兼容尚未引入统一弹窗的面板，只有明确选择放弃才允许离开。
    const dialog = document.createElement("dialog");
    dialog.className = "dialog";
    dialog.setAttribute("aria-labelledby", "pad-discard-title");
    dialog.innerHTML = `<form method="dialog">
      <h2 id="pad-discard-title">${title}</h2><p class="dialog-desc">${message}</p>
      <div class="dialog-actions">
        <button class="btn" autofocus>继续编辑</button>
        <button class="btn btn-danger" value="discard">放弃修改</button>
      </div></form>`;
    document.body.append(dialog);
    return new Promise(resolve => {
      dialog.onclose = () => {
        dialog.remove();
        resolve(dialog.returnValue === "discard");
      };
      dialog.showModal();
    });
  }

  let backPending = false;
  async function back() {
    const root = scope();
    const trigger = document.querySelector(popup);
    if (root instanceof HTMLDialogElement) {
      if (root.requestClose) root.requestClose();
      else if (root.dispatchEvent(new Event("cancel", { cancelable: true }))) root.close();
      if (!root.open) move(0, 0);
    } else if (trigger) {
      trigger.click();
      focus(trigger);
    } else if (selected?.closest("details[open]")) {
      const details = selected.closest("details");
      details.open = false;
      focus(details.querySelector("summary"));
    } else if (window.navigation?.canGoBack) {
      if (backPending) return;
      if (document.querySelector(".edit form[data-changed]")) {
        const entry = window.navigation.currentEntry;
        backPending = true;
        try {
          const discard = await confirmDiscard();
          if (!discard || !active() || window.navigation.currentEntry !== entry) return;
        } catch (error) {
          console.error("无法确认放弃战绩修改，已留在当前页面", error);
          return;
        } finally {
          backPending = false;
        }
      }
      history.back();
    } else {
      focus(document.querySelector(".side-collapsed .nav-group.current .nav-group-link") || document.querySelector(".nav a.active"));
    }
  }

  function scroll(amount) {
    const root = scope();
    let el = selected && root.contains(selected) ? selected : root;
    while (el && el !== document && el !== document.body && el !== root) {
      if (el.scrollHeight > el.clientHeight && /auto|scroll/.test(getComputedStyle(el).overflowY)) break;
      el = el.parentElement;
    }
    // 焦点在弹窗页签或底部按钮时，也能滚动中间的列表。
    if (el instanceof HTMLDialogElement) {
      const list = el.querySelector(".sched-scroll, .nc-body");
      if (list && list.scrollHeight > list.clientHeight) el = list;
    }
    const area = !el || el === document ? document.body : el;
    area.scrollTop += amount;
  }

  let pendingFilter = null;
  try {
    const position = sessionStorage.getItem("evo-pad-filter");
    sessionStorage.removeItem("evo-pad-filter");
    if (position !== null) pendingFilter = document.querySelectorAll(filterLinks)[position];
  } catch {}

  const IDLE_MS = 3000, IDLE_POLL_MS = 150;
  function isIdle(pad) {
    return pad.buttons.every(b => !b?.pressed) && pad.axes.every(v => Math.abs(v || 0) <= 0.22);
  }

  let frame = 0, idleTimer = 0, idleSince = null, index = null, ready = false, lastA = false, lastB = false;
  let direction = 0, repeatAt = 0, lastTime = 0;
  function stop() {
    cancelAnimationFrame(frame);
    clearTimeout(idleTimer);
    frame = idleTimer = direction = lastTime = 0;
    idleSince = index = null;
    ready = lastA = lastB = false;
    clear();
  }

  function active() {
    return document.visibilityState === "visible" && document.hasFocus();
  }

  function probeIdle() {
    idleTimer = 0;
    if (!active()) return stop();
    let pads;
    try { pads = navigator.getGamepads(); }
    catch (error) {
      if (error.name === "SecurityError") return stop();  // WebView 策略不允许访问手柄
      throw error;
    }
    const pad = index === null ? Array.from(pads).find(p => p?.connected && p.mapping === "standard") : pads[index];
    if (!pad?.connected || pad.mapping !== "standard") return stop();
    if (isIdle(pad)) {
      idleTimer = setTimeout(probeIdle, IDLE_POLL_MS);
      return;
    }
    idleSince = null;
    poll(performance.now());
  }

  function poll(now) {
    frame = 0;
    if (!active()) return stop();
    let pads;
    try { pads = navigator.getGamepads(); }
    catch (error) {
      if (error.name === "SecurityError") return stop();  // WebView 策略不允许访问手柄
      throw error;
    }
    const pad = index === null ? Array.from(pads).find(p => p?.connected && p.mapping === "standard") : pads[index];
    if (!pad?.connected || pad.mapping !== "standard") return stop();
    index = pad.index;
    if (ready && isIdle(pad)) {
      if (idleSince === null) idleSince = now;
      if (now - idleSince >= IDLE_MS) {
        direction = 0;
        lastA = lastB = false;
        idleTimer = setTimeout(probeIdle, IDLE_POLL_MS);
        return;
      }
    } else {
      idleSince = null;
    }
    frame = requestAnimationFrame(poll);
    const [x, y, , sy] = pad.axes;
    const a = pad.buttons[0].pressed, b = pad.buttons[1].pressed;
    const dt = Math.min(40, Math.max(0, now - lastTime));
    lastTime = now;
    // 失焦、跨页、换手柄后等按键松开和摇杆回中，不把上个窗口的操作带进来。
    if (!ready) {
      ready = !a && !b && Math.max(Math.abs(x), Math.abs(y), Math.abs(sy)) < 0.25;
      if (ready && pendingFilter) {
        if (pendingFilter.href === location.href && document.activeElement === document.body &&
            eligible(pendingFilter) && visible(pendingFilter)) focus(pendingFilter);
        pendingFilter = null;
      }
      return;
    }
    const cancel = b && !lastB, accept = a && !lastA;
    lastA = a;
    lastB = b;
    if (cancel) return back();
    if (accept && !b) return confirmSelection();
    // 斜推时保留原主轴，直到另一轴明显占优，避免两轴交替触发。
    const ax = Math.abs(x), ay = Math.abs(y);
    let dir = Math.max(ax, ay) < (direction ? 0.36 : 0.5) ? 0 :
      ax > ay ? Math.sign(x) : 2 * Math.sign(y);
    if (dir && direction && Math.abs(ax - ay) < 0.18) {
      dir = Math.abs(direction) === 1 ? Math.sign(x) : 2 * Math.sign(y);
    }
    if (dir && (dir !== direction || now >= repeatAt)) {
      repeatAt = now + (dir === direction ? 140 : 370);
      if (Math.abs(dir) === 1) move(dir, 0);
      else move(0, dir / 2);
    }
    direction = dir;
    if (Math.abs(sy) > 0.22) scroll(Math.sign(sy) * (Math.abs(sy) - 0.22) * dt * 1.45);
  }

  function start() {
    clearTimeout(idleTimer);
    idleTimer = 0;
    idleSince = null;
    if (!frame && active()) frame = requestAnimationFrame(poll);
  }
  for (const event of ["focus", "pageshow", "gamepadconnected"]) window.addEventListener(event, start);
  for (const event of ["blur", "pagehide", "gamepaddisconnected"]) window.addEventListener(event, stop);
  document.addEventListener("visibilitychange", () => document.hidden ? stop() : start());
  document.addEventListener("pointerdown", clear, true);
  document.addEventListener("keydown", clear, true);
  start();
})();
