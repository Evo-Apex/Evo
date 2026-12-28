(function () {
  "use strict";
  var w = window, d = document, oBAdd = null, pageCtrl = null, navAbort = null, navSeq = 0, scoped = false;
  var oWAdd = w.addEventListener.bind(w), oDAdd = d.addEventListener.bind(d), oSI = w.setInterval.bind(w), oST = w.setTimeout.bind(w), oCI = w.clearInterval.bind(w), oCT = w.clearTimeout.bind(w);
  var intervals = new Set(), timeouts = new Set(), curKey = location.pathname + location.search, BLOCKED = ["/watch", "/esports/streamers", "/packs", "/account"];
  var SKEL = '<div class="pjax-skel" aria-busy="true" aria-label="正在加载"><div class="pjax-skel-bar"></div><div class="pjax-skel-grid"><div class="pjax-skel-card"></div><div class="pjax-skel-card"></div><div class="pjax-skel-card"></div></div></div>';
  w.__evoPageCleanup = []; w.__evoPageSignal = null;
  function ensureCtrl() { if (!pageCtrl) { pageCtrl = new AbortController(); w.__evoPageSignal = pageCtrl.signal; } return pageCtrl; }
  function withSig(o) { var s = pageCtrl && pageCtrl.signal; return !s ? o : (typeof o === "boolean" ? { capture: o, signal: s } : ((o && typeof o === "object") ? (o.signal ? o : Object.assign({}, o, { signal: s })) : { signal: s })); }
  function wrapAdd(orig) { return function (t, fn, o) { return orig(t, fn, withSig(o)); }; }
  function isBlocked(p) { return /(^|\/)watch(\/|$)/.test(p) || p.indexOf("/tools/") === 0 || BLOCKED.some(function (b) { return p === b || p.indexOf(b + "/") === 0; }); }
  w.__evoBeginPageScope = function () {
    ensureCtrl();
    if (scoped) return;
    scoped = true; w.addEventListener = wrapAdd(oWAdd); d.addEventListener = wrapAdd(oDAdd);
    if (d.body) { oBAdd = oBAdd || d.body.addEventListener.bind(d.body); d.body.addEventListener = wrapAdd(oBAdd); }
    w.setInterval = function () { var id = oSI.apply(w, arguments); intervals.add(id); return id; };
    w.setTimeout = function () { var id = oST.apply(w, arguments); timeouts.add(id); return id; };
  };
  w.__evoEndPageScope = function () {
    if (!scoped) return;
    scoped = false; w.addEventListener = oWAdd; d.addEventListener = oDAdd;
    if (d.body && oBAdd) d.body.addEventListener = oBAdd;
    w.setInterval = oSI; w.setTimeout = oST;
  };
  function cleanupPage() {
    w.__evoEndPageScope();
    if (navAbort) { navAbort.abort(); navAbort = null; }
    if (pageCtrl) { pageCtrl.abort(); pageCtrl = null; w.__evoPageSignal = null; }
    intervals.forEach(function (id) { oCI(id); }); intervals.clear(); timeouts.forEach(function (id) { oCT(id); }); timeouts.clear();
    var list = Array.isArray(w.__evoPageCleanup) ? w.__evoPageCleanup : []; w.__evoPageCleanup = [];
    list.forEach(function (fn) { try { if (typeof fn === "function") fn(); } catch (e) {} });
  }
  function runScript(parent, old, seq, inPlace) {
    return new Promise(function (resolve) {
      if (seq !== navSeq) return resolve();
      var tp = (old.getAttribute("type") || "").trim().toLowerCase(), src = old.getAttribute("src");
      if (tp && tp !== "text/javascript" && tp !== "application/javascript") { if (!inPlace) parent.appendChild(d.importNode(old, true)); return resolve(); }
      if (!src && /__evo(Begin|End)PageScope/.test(old.textContent || "")) { if (inPlace && old.parentNode) old.parentNode.removeChild(old); return resolve(); }
      var s = d.createElement("script");
      for (var i = 0; i < old.attributes.length; i++) s.setAttribute(old.attributes[i].name, old.attributes[i].value);
      var mount = function () { if (inPlace && old.parentNode) old.parentNode.replaceChild(s, old); else parent.appendChild(s); };
      if (src) { ensureCtrl(); s.async = false; s.onload = s.onerror = resolve; mount(); }
      else { s.textContent = old.textContent; w.__evoBeginPageScope(); try { mount(); } finally { w.__evoEndPageScope(); } resolve(); }
    });
  }
  function syncNav(path, fullPath) {
    var m = path.match(/^\/stats\/([^/]+)/), q = new URL(fullPath, location.href).searchParams.get("view");
    var sec = path === "/seasons" ? "seasons" : m ? (m[1] === "mates" || m[1] === "combos" ? "team" : "personal") : path === "/stats" ? (q === "all" ? "all" : q === "team" ? "team" : "personal") : "";
    d.querySelectorAll(".nav a").forEach(function (a) {
      var key = a.getAttribute("data-nav-sub"), parent = a.matches(".nav-group-link"), lp = new URL(a.href, location.href).pathname, exact = lp === path && !key && !parent;
      var here = key ? key === sec : parent ? !!sec : exact || (lp === "/esports" && path.indexOf("/esports/") === 0) || (lp === "/tools" && path.indexOf("/tools/") === 0);
      a.classList.toggle("active", here && !parent);
      if (here) a.setAttribute("aria-current", key || exact ? "page" : "true"); else a.removeAttribute("aria-current");
      var pill = a.querySelector(".nav-pill");
      if (here && !parent && !pill) { pill = d.createElement("span"); pill.className = "nav-pill"; a.prepend(pill); } else if ((!here || parent) && pill) pill.remove();
    });
    d.querySelectorAll("[data-nav-group]").forEach(function (g) { var on = !!sec, sub = g.querySelector(".nav-sub"), btn = g.querySelector(".nav-group-toggle"); g.classList.toggle("current", on); if (sub) sub.hidden = !on; if (btn) { btn.setAttribute("aria-expanded", String(on)); btn.setAttribute("aria-label", (on ? "收起" : "展开") + "数据菜单"); } });
    d.querySelectorAll("[data-bell]").forEach(function (el) { if (path === "/messages") el.setAttribute("aria-current", "page"); else el.removeAttribute("aria-current"); });
    d.querySelectorAll(".nav-pending").forEach(function (el) { el.classList.remove("nav-pending"); });
    d.querySelectorAll('#side input[name="next"]').forEach(function (el) { el.value = fullPath; });
    if (path !== "/settings" && w.__evoRestoreAutoSide) w.__evoRestoreAutoSide();
  }
  function navigate(rawUrl, push) {
    if (navAbort) navAbort.abort();
    var ctrl = navAbort = new AbortController(), seq = ++navSeq, reqHash = new URL(rawUrl, location.href).hash;
    var skelTimer = oST(function () { var m = d.querySelector("main.page"); if (m && navAbort === ctrl) m.innerHTML = SKEL; }, 50);
    fetch(rawUrl, { headers: { "X-Evo-Pjax": "1" }, signal: ctrl.signal, credentials: "same-origin" })
      .then(function (r) { var u = new URL(r.url || rawUrl, location.href); if (!r.ok || u.origin !== location.origin || isBlocked(u.pathname) || (r.headers && r.headers.get("content-type") || "").toLowerCase().indexOf("text/html") < 0) return null; return r.text().then(function (h) { return { h: h, u: u }; }); })
      .then(function (pkg) {
        oCT(skelTimer); if (navAbort !== ctrl) return; if (!pkg) { location.assign(rawUrl); return; }
        var doc = new DOMParser().parseFromString(pkg.h, "text/html"), cm = d.querySelector("main.page"), nm = doc.querySelector("main.page");
        var ct = d.getElementById("evo-page-tail"), nt = doc.getElementById("evo-page-tail"), cw = d.querySelector(".wrap"), nw = d.querySelector(".wrap");
        var nextAct = nm ? (nm.getAttribute("data-activity-page") || "") : "";
        if (!cm || !nm || !ct || !nt || !cw || !nw || cw.className !== nw.className || (!w.__evoSetActivityPage && nextAct) || doc.querySelector('script[type="module"], #name-dialog, [data-move-poll], [data-update-poll]')) { location.assign(rawUrl); return; }
        cleanupPage();
        cm.className = nm.className; cm.setAttribute("data-activity-page", nextAct); cm.innerHTML = nm.innerHTML;
        var jobs = Array.prototype.slice.call(cm.querySelectorAll ? cm.querySelectorAll("script") : []).map(function (s) { return [cm, s, true]; });
        var nodes = Array.prototype.slice.call(nt.childNodes); while (ct.firstChild) ct.removeChild(ct.firstChild);
        nodes.forEach(function (n) { if (n.tagName === "SCRIPT") jobs.push([ct, n, false]); else ct.appendChild(d.importNode(n, true)); });
        var hash = pkg.u.hash || reqHash, fullPath = pkg.u.pathname + pkg.u.search;
        d.title = doc.title; curKey = fullPath; syncNav(pkg.u.pathname, fullPath);
        if (w.evoToast && doc.querySelectorAll) doc.querySelectorAll("#evo-toasts .flash").forEach(function (el) { var k = el.classList.contains("flash-error") ? "error" : (el.classList.contains("flash-info") ? "info" : "ok"); w.evoToast((el.textContent || "").trim(), k); });
        if (push) { history.pushState({ pjax: 1 }, "", pkg.u.href + (pkg.u.hash ? "" : reqHash)); var anchor = hash ? d.getElementById(hash.slice(1)) : null; if (anchor && anchor.scrollIntoView) anchor.scrollIntoView(); else (d.documentElement.classList.contains("in-app") ? d.body : d.scrollingElement || d.documentElement).scrollTop = 0; }
        if (w.__evoSetActivityPage) w.__evoSetActivityPage(nextAct); if (w.__evoSyncPromos) w.__evoSyncPromos(cm); if (w.__evoSyncTableScroll) w.__evoSyncTableScroll(cm);
        jobs.reduce(function (p, j) { return p.then(function () { return runScript(j[0], j[1], seq, j[2]); }); }, Promise.resolve());
      })
      .catch(function (e) { oCT(skelTimer); if (navAbort === ctrl) navAbort = null; if (!e || e.name !== "AbortError") location.assign(rawUrl); });
  }
  oDAdd("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var link = e.target.closest && e.target.closest(".nav a, .es-nav a, a[data-pjax]");
    if (!link || link.target === "_blank" || link.hasAttribute("download") || link.hasAttribute("data-no-pjax") || !link.getAttribute("href")) return;
    var url; try { url = new URL(link.href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search) || isBlocked(url.pathname)) return;
    e.preventDefault(); navigate(url.href, true);
  });
  oWAdd("popstate", function () { if (location.pathname + location.search === curKey) return; if (isBlocked(location.pathname)) location.reload(); else navigate(location.href, false); });
})();
