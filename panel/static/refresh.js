// 刷新（战绩、录像、总览、数据页）：模板见 panel/templates/_refresh.html，base.html 里引一次，哪一页放了按钮哪一页就能用。
//
// 为什么用 location.reload() 而不是 fetch 回来换 DOM：这几页的脚本都是在页面画好以后自己挂行为的——战绩页整行可点、
// 展开的详情和修改表单、录像页的批量删除和 Shift 连选、总览页的数字动画和六维图、地图轮换和猎杀线、侧边栏的提示……
// 自己换 DOM 就得把这一整套重新挂一遍，漏一个那页就坏一半；而且各页本来就有"数据变了就重新打开这一页"的先例
// （一键更新的进度、搬数据文件夹、总览页的今日统计）。重新打开整页最省事也最可靠：网址不动，筛选/赛季/页码/range 全在网址里，自然保住。
// 浏览器重新打开同一页时一般也会自己回到原来的位置，下面还是显式记一遍：Evo 窗口（WebView2）里不一定。
//
// 滚动位置：重新打开前把 [pathname+search, scrollTop] 写进 sessionStorage（"evo-refresh-scroll"），画好以后对得上就还回去；
// 按 pathname+search 分开记，不同页、同一页不同筛选各记各的，不会串味。和 base.html 里那套同页滚动记忆（"evo-scroll"）用的不是同一个记号，
// 两套各管各的，值一样，不会打架。
//
// 自动刷新（只有战绩页、录像页有这个勾）：只是当前这一页会话里的开关（sessionStorage，按 pathname 记，不进 settings.json，
// 不影响识别和录像）。每 60 秒刷一次，但要同时满足：页面在前台、没有打开的弹窗/展开的日期框/打开的菜单、光标不在输入框里、
// 最近 30 秒没人动、也没有改了还没提交的输入框（战绩页展开的修改表单填了一半时不会把它清掉）。
(function () {
  var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-refresh-run]"));
  if (!buttons.length) return;

  var SCROLL_KEY = "evo-refresh-scroll", AUTO_PREFIX = "evo-refresh-auto:";
  var EVERY = 60000, IDLE = 30000;  // 自动刷新：每 60 秒看一次；30 秒没人动才算空闲
  var lastActive = Date.now(), busy = false;

  function here() { return location.pathname + location.search; }
  function scroller() {  // 和 base.html 一样：Evo 窗口里滚的是 body
    return document.documentElement.classList.contains("in-app") ? document.body : document.scrollingElement;
  }
  function flashShown() { return !!document.querySelector(".flash"); }  // 有"已保存"之类的提示时从顶部看起
  function autoKey() { return AUTO_PREFIX + location.pathname; }  // 战绩页和录像页各管各的
  function autoOn() {
    try { return sessionStorage.getItem(autoKey()) === "1"; } catch (e) { return false; }
  }

  // 重新打开这一页：先记滚动位置，按钮变"刷新中…"并禁用（防连点、防重复请求），下一帧就换页
  function refreshNow() {
    if (busy) return;
    busy = true;
    try { sessionStorage.setItem(SCROLL_KEY, JSON.stringify([here(), scroller().scrollTop])); } catch (e) {}
    buttons.forEach(function (btn) {
      btn.disabled = true;
      btn.setAttribute("aria-busy", "true");
      var label = btn.querySelector("[data-refresh-label]");
      if (label) label.textContent = "刷新中…";
    });
    // 等两帧："刷新中…" 真的画出来了再换页（换页很快，太早改等于没改）
    requestAnimationFrame(function () {
      requestAnimationFrame(function () { location.reload(); });
    });
  }

  buttons.forEach(function (btn) {
    btn.addEventListener("click", refreshNow);  // <button>：鼠标、Enter、空格都会走 click
  });

  // 还滚动位置：同一页、同一个网址才还，用完就删
  (function () {
    var saved = null;
    try {
      saved = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "null");
      if (saved) sessionStorage.removeItem(SCROLL_KEY);
    } catch (e) {}
    if (!Array.isArray(saved) || saved[0] !== here()) return;
    var top = Number(saved[1]) || 0;
    if (!top || flashShown()) return;
    var box = scroller();
    if (!box) return;
    box.scrollTop = top;
    // 图片还没下载完、页面还没长到那么高时 scrollTop 会停在上限：页面画完再补一次
    window.addEventListener("load", function () {
      if (!flashShown() && box.scrollTop < top) box.scrollTop = top;
    });
  })();

  // ---- 自动刷新（只有放了"自动刷新"勾的页面） ----
  var toggles = Array.prototype.slice.call(document.querySelectorAll("[data-refresh-auto]"));
  if (!toggles.length) return;

  // 改了还没提交的输入框（战绩页展开的修改表单、备注、设置里的输入框）：一律不动，免得把填了一半的东西清掉
  function dirty() {
    var nodes = document.querySelectorAll("input, select, textarea");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (el.type === "checkbox" || el.type === "radio") {
        if (el.checked !== el.defaultChecked) return true;
      } else if (el.tagName === "SELECT") {
        var def = -1;
        for (var k = 0; k < el.options.length; k++) if (el.options[k].defaultSelected) { def = k; break; }
        if (el.selectedIndex !== (def < 0 ? 0 : def)) return true;
      } else if (el.value !== el.defaultValue) {
        return true;
      }
    }
    return false;
  }

  function canAuto() {
    if (busy || !autoOn()) return false;
    if (document.visibilityState !== "visible") return false;
    // 弹窗开着、日期框展开着、菜单或小面板开着（aria-expanded；侧边栏"收起侧边栏"一直是 true，不算）
    if (document.querySelector("dialog[open], details[open], [aria-expanded='true']:not(#side-toggle)")) return false;
    var focused = document.activeElement;
    if (focused && focused.matches && focused.matches("input, select, textarea")) return false;
    if (Date.now() - lastActive < IDLE) return false;  // 刚动过鼠标、按过键：可能正看着呢
    return !dirty();
  }

  toggles.forEach(function (box) {
    box.addEventListener("change", function () {
      try {
        if (box.checked) sessionStorage.setItem(autoKey(), "1");
        else sessionStorage.removeItem(autoKey());
      } catch (e) {}
    });
  });
  ["pointerdown", "keydown", "wheel", "touchstart"].forEach(function (name) {
    document.addEventListener(name, function () { lastActive = Date.now(); }, { capture: true, passive: true });
  });
  document.addEventListener("visibilitychange", function () { lastActive = Date.now(); });
  toggles.forEach(function (box) { box.checked = autoOn(); });  // 这一页里记住的：换回来时还是开着的
  setInterval(function () { if (canAuto()) refreshNow(); }, EVERY);
})();
