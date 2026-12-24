/* 横向溢出的 .table-wrap 顶部同步滚动条（常驻 App Shell，兼容 PJAX 切页清理与重绑） */
(function () {
  "use strict";
  var w = window, d = document;
  var entries = new Map();
  var registeredList = null;
  var raf = w.requestAnimationFrame ? w.requestAnimationFrame.bind(w) : function (fn) { return w.setTimeout(fn, 0); };
  var caf = w.cancelAnimationFrame ? w.cancelAnimationFrame.bind(w) : function (id) { w.clearTimeout(id); };

  function enhanceA11y(wrap, table) {
    if (!wrap.hasAttribute("tabindex")) wrap.setAttribute("tabindex", "0");
    if (!wrap.hasAttribute("role")) wrap.setAttribute("role", "region");
    if (wrap.hasAttribute("aria-label") || wrap.hasAttribute("aria-labelledby")) return;
    var parent = wrap.parentElement;
    var labelledBy = parent && parent.getAttribute ? parent.getAttribute("aria-labelledby") : "";
    if (labelledBy) {
      wrap.setAttribute("aria-labelledby", labelledBy);
      return;
    }
    var caption = table && table.querySelector ? table.querySelector("caption") : null;
    var heading = null;
    if (!caption && parent && parent.classList && parent.classList.contains("card") && parent.children) {
      for (var i = 0; i < parent.children.length; i++) {
        var child = parent.children[i];
        var tag = child.tagName;
        if (tag === "H2" || tag === "H3") { heading = child; break; }
        if (child.classList && child.classList.contains("card-head") && child.querySelector) {
          heading = child.querySelector("h2, h3");
          if (heading) break;
        }
      }
    }
    var text = ((caption || heading) && (caption || heading).textContent || "").trim();
    if (!text) text = ((d.title || "").split("·")[0].trim() || "数据") + "表格";
    wrap.setAttribute("aria-label", text);
  }

  function dispose(wrap) {
    var st = entries.get(wrap);
    if (!st) return;
    entries.delete(wrap);
    if (st.ro) st.ro.disconnect();
    if (st.rafId) { caf(st.rafId); st.rafId = 0; }
    st.top.removeEventListener("scroll", st.onTopScroll);
    st.top.removeEventListener("click", st.onTopClick);
    wrap.removeEventListener("scroll", st.onWrapScroll);
    if (st.fallbackResize) w.removeEventListener("resize", st.measure);
    wrap.classList.remove("has-top-scroll");
    if (st.top.parentNode) st.top.parentNode.removeChild(st.top);
  }

  function prune() {
    var stale = [];
    entries.forEach(function (_st, wrap) {
      if (!wrap.isConnected) stale.push(wrap);
    });
    stale.forEach(dispose);
  }

  function bind(wrap) {
    if (!wrap || !wrap.parentNode) return;
    var table = wrap.querySelector ? wrap.querySelector("table") : null;
    var existing = entries.get(wrap);
    if (existing) {
      if (existing.table !== table) {
        if (existing.ro) {
          if (existing.table && existing.ro.unobserve) existing.ro.unobserve(existing.table);
          if (table) existing.ro.observe(table);
        }
        existing.table = table;
      }
      enhanceA11y(wrap, table);
      existing.measure();
      return;
    }

    var top = d.createElement("div");
    top.className = "table-scroll-top" + (wrap.classList.contains("card") ? " table-scroll-top-card" : "");
    top.setAttribute("aria-hidden", "true");
    top.setAttribute("tabindex", "-1");
    top.hidden = true;
    var inner = d.createElement("div");
    inner.className = "table-scroll-top-inner";
    top.appendChild(inner);
    wrap.parentNode.insertBefore(top, wrap);
    enhanceA11y(wrap, table);

    var st = {
      top: top, inner: inner, table: table, ro: null, rafId: 0, syncFrom: null,
      fallbackResize: false, measure: null, onTopScroll: null, onWrapScroll: null,
      onTopClick: function (e) { e.stopPropagation(); }
    };

    function syncScroll(from, to) {
      if (st.syncFrom && st.syncFrom !== from) return;
      var fromMax = from.scrollWidth - from.clientWidth;
      var toMax = to.scrollWidth - to.clientWidth;
      var target = fromMax > 0 && toMax > 0 && Math.abs(toMax - fromMax) >= 1
        ? (from.scrollLeft / fromMax) * toMax
        : from.scrollLeft;
      if (target === 0 ? to.scrollLeft === 0 : Math.abs(to.scrollLeft - target) < 0.5) return;
      st.syncFrom = from;
      to.scrollLeft = target;
      if (st.rafId) caf(st.rafId);
      st.rafId = raf(function () { st.rafId = 0; st.syncFrom = null; });
    }

    st.onTopScroll = function () { if (!top.hidden) syncScroll(top, wrap); };
    st.onWrapScroll = function () { if (!top.hidden) syncScroll(wrap, top); };
    st.measure = function () {
      if (!wrap.isConnected) { dispose(wrap); return; }
      var sw = wrap.scrollWidth;
      var cw = wrap.clientWidth;
      if (cw > 0 && sw > cw + 1) {
        inner.style.width = sw + "px";
        top.hidden = false;
        wrap.classList.add("has-top-scroll");
        syncScroll(wrap, top);
      } else {
        top.hidden = true;
        wrap.classList.remove("has-top-scroll");
        inner.style.width = "";
        if (top.scrollLeft) top.scrollLeft = 0;
      }
    };

    top.addEventListener("scroll", st.onTopScroll, { passive: true });
    top.addEventListener("click", st.onTopClick);
    wrap.addEventListener("scroll", st.onWrapScroll, { passive: true });

    if (typeof w.ResizeObserver === "function") {
      st.ro = new w.ResizeObserver(st.measure);
      st.ro.observe(wrap);
      if (table) st.ro.observe(table);
    } else {
      st.fallbackResize = true;
      w.addEventListener("resize", st.measure, { passive: true });
    }

    entries.set(wrap, st);
    st.measure();
  }

  function registerCleanup() {
    if (registeredList === w.__evoPageCleanup || !Array.isArray(w.__evoPageCleanup)) return;
    registeredList = w.__evoPageCleanup;
    w.__evoPageCleanup.push(function () {
      registeredList = null;
      var main = d.querySelector ? d.querySelector("main.page") : null;
      var gone = [];
      entries.forEach(function (_st, wrap) {
        if (!wrap.isConnected || (main && main.contains && main.contains(wrap))) gone.push(wrap);
      });
      gone.forEach(dispose);
    });
  }

  function sync(root) {
    prune();
    var scope = root || d;
    var list = scope.querySelectorAll ? scope.querySelectorAll(".table-wrap") : [];
    for (var i = 0; i < list.length; i++) bind(list[i]);
    registerCleanup();
  }

  w.__evoSyncTableScroll = sync;
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded", function () { sync(d); }, { once: true });
  else sync(d);
  if (d.fonts && d.fonts.ready && typeof d.fonts.ready.then === "function") {
    d.fonts.ready.then(function () { prune(); entries.forEach(function (st) { st.measure(); }); });
  }
})();
