"""Evo 窗口的"赛事"页面（panel_esports.py、esports.html）。不联网：赛事文件是临时文件夹里的一个文件，查开播状态换成假的。

- 导航里「电竞」在「开箱」后面，打开电竞页时这项是选中的
- 三块：正在进行（卡片：进行中、类型、开始时间、名称、阶段和队伍数、"看直播"按钮）、即将开始（先开始的在前，
  每行有"看名单和直播"按钮：没开始也能点进去）、最近结束（"已结束"，不能点，超过 7 天的不显示）；最下面一行小字
- 没有正在进行的：写下一场什么时候开始；即将开始、最近结束没有就不显示那一块
- 没读到：一次都没读到过写"没有读到"；读到过、这次没连上，显示上次的并说明
- 几位选手在播（GET /esports/live）：只查正在进行的赛事名单里的选手；60 秒内再问不重查；没查到的单独数
- 赛程里的字只当纯文字显示；"看直播"能点进去（看直播页还没做，是占位的页面）、点回来；没有这场赛事时回到赛事页

运行：python tests/test_esports_page.py
"""

import json
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from fake_game import report  # 要在项目代码之前导入（设置临时数据文件夹）

import esports_data
import live_status
import panel_app
import panel_esports
import storage

NOW = datetime.now().astimezone().replace(microsecond=0)


def event(eid, start, hours=4, name="示例联赛", kind="联赛", stage="A 组对 B 组", teams=("甲队", "乙队")):
    return {"id": eid, "name": name, "type": kind, "stage": stage, "start": start.isoformat(),
            "end": (start + timedelta(hours=hours)).isoformat(), "teams": list(teams)}


def roster():
    out = []
    for team, platform in (("甲队", "douyu"), ("乙队", "bilibili"), ("丙队", "huya")):
        out += [{"id": f"{platform}-{n}", "name": f"{team}{n}号", "team": team, "platform": platform, "room": str(n)}
                for n in (1, 2, 3)]
    return out


def wait_esports_refresh(timeout=5.0):
    esports_data.wait_refresh(timeout=timeout)


def serve(folder, events, players=None, streamers=None):
    """把赛事文件写到临时文件夹，让 Evo 读它；清掉上次存下的和查过的开播状态。"""
    path = Path(folder) / "esports.json"
    path.write_text(json.dumps({"version": 1, "updated": NOW.isoformat(), "players": roster() if players is None else players,
                                "events": events, **({"streamers": streamers} if streamers is not None else {})}), encoding="utf-8")
    esports_data.URL = str(path)
    esports_data.CACHE_PATH.unlink(missing_ok=True)
    with esports_data._refresh_lock:
        esports_data._refresh_state.update(running=False, error=None, failed_at=0.0, done=None)
    with panel_esports._status_lock:
        panel_esports._status.update(at=0.0, found={})
        panel_esports._status_item_at.clear()
        panel_esports._last_live_ids.clear()
    return path


def get_loaded(client):
    html = client.get("/esports").get_data(as_text=True)
    if 'id="es-boot-skel"' in html:
        wait_esports_refresh()
        html = client.get("/esports").get_data(as_text=True)
    return html


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", " ", html, flags=re.S)).split())


def section(html, heading):
    # 标题那一行可以多带几个类（2026-12-08 起"正在进行"那一行是 es-section-head es-live-head，放推荐主播）
    found = re.findall(rf'<section class="es-section"[^>]*>\s*(?:<div class="es-section-head[^"]*">\s*)?<h2[^>]*>{heading}</h2>.*?</section>', html, re.S)
    return found[0] if found else ""


def main():
    print("赛事页（导航、三块、没读到、几位选手在播）")
    out = {}
    folder = tempfile.mkdtemp(prefix="evo-esports-")
    db = Path(folder) / "evo.db"
    storage.connect(db).close()
    panel_app.app.config["DB"] = str(db)
    client = panel_app.app.test_client()

    events = [event("live1", NOW - timedelta(hours=1), name="职业联赛 第 3 周"),
              event("live2", NOW - timedelta(minutes=5), name="晚间训练赛", kind="训练赛", stage="", teams=("乙队",)),
              event("soon2", NOW + timedelta(days=3), name="三天后的杯赛", kind="杯赛", stage="决赛"),
              event("soon1", NOW + timedelta(hours=2), name="<b>两小时后</b>的训练赛", kind="训练赛"),
              event("done", NOW - timedelta(days=1, hours=5), name="昨天的联赛"),
              event("old", NOW - timedelta(days=9), name="上上周的联赛")]
    serve(folder, events)
    boot_html = client.get("/esports").get_data(as_text=True)
    boot_state = client.get("/esports/bootstrap").get_json()
    wait_esports_refresh()
    boot_done = client.get("/esports/bootstrap").get_json()
    out["冷启动无缓存渲染骨架并经 /esports/bootstrap 轮询状态"] = (
        'id="es-boot-skel"' in boot_html and "/esports/bootstrap" in boot_html
        and boot_done["loaded"] is True and boot_done["refreshing"] is False
        and set(boot_state) == {"loaded", "refreshing", "error"})
    raw = client.get("/esports").get_data(as_text=True)
    nav = re.findall(r'<nav class="nav".*?</nav>', raw, re.S)[0]
    top_nav = re.sub(r'<ul class="nav-sub".*?</ul>', '', nav, flags=re.S)
    out["导航里「电竞」在「开箱」后面，打开电竞页时这项是选中的"] = (
        text(top_nav).split() == ["总览", "战绩", "录像", "数据", "开箱", "测试", "电竞", "工具", "反馈", "设置"]
        and 'class="active"' in re.findall(r'<a href="/esports"[^>]*>', nav)[0])
    live, upcoming, recent = (section(raw, h) for h in ("正在进行", "即将开始", "最近结束"))
    cards = re.findall(r"<article.*?</article>", live, re.S)
    first = text(cards[0]) if cards else ""
    start = NOW - timedelta(hours=1)
    out["正在进行：每场一张卡片，写着进行中、类型、开始时间、名称、阶段和队伍数，有\"看直播\"按钮"] = (
        len(cards) == 2 and all(word in first for word in ("进行中", "联赛", "职业联赛 第 3 周", "A 组对 B 组，2 支队伍", "看直播"))
        and f"{panel_esports.day_text(start, NOW)} {start:%H:%M} 开始" in first
        and 'href="/esports/live1/watch"' in cards[0] and "1 支队伍" in text(cards[1]) and "，1 支队伍" not in text(cards[1]))
    rows = [text(r) for r in re.findall(r"<li.*?</li>", upcoming, re.S)]
    out["即将开始：一行一场，先开始的在前，写日期、钟点、名称、阶段、队伍数"] = (
        len(rows) == 2 and "两小时后" in rows[0] and "三天后的杯赛" in rows[1] and "杯赛 · 决赛" in rows[1]
        and all("2 支队伍" in r for r in rows) and f"{NOW + timedelta(days=3):%m-%d} 周" in rows[1])
    links = re.findall(r'<a class="btn es-row-btn" href="([^"]+)"\s+aria-label="([^"]+)">([^<]+)</a>', upcoming)
    soon3 = NOW + timedelta(days=3)
    out["即将开始的也能点进去看名单和直播（没开始也能看选手赛前的直播）；按钮念出来带赛事名和时间；最近结束的不能点"] = (
        [(href, word) for href, _, word in links] == [("/esports/soon1/watch", "看名单和直播"), ("/esports/soon2/watch", "看名单和直播")]
        and links[1][1] == f"看名单和直播：三天后的杯赛，{soon3:%m-%d} {soon3:%H:%M} 开始"
        and "开始后可以看直播" not in raw and "<a " not in recent
        and client.get("/esports/soon1/watch").status_code == 200)
    ended = [text(r) for r in re.findall(r"<li.*?</li>", recent, re.S)]
    out["最近结束：灰色，写\"已结束\"；结束超过 7 天的不显示"] = (
        len(ended) == 1 and "昨天的联赛" in ended[0] and "已结束" in ended[0] and "es-ended" in recent
        and "上上周" not in raw)
    out["最下面一行小字、顶部写着赛事管理员；赛程里的字只当纯文字显示"] = (
        "赛事、队伍和每位选手的直播间由 Evo 统一维护。" in text(raw) and "赛事管理员：毛毛" in text(live)
        and "<b>两小时后</b>" not in raw and "&lt;b&gt;两小时后&lt;/b&gt;" in raw)

    asked = []

    def fake_query(players):
        asked.append([p["id"] for p in players])
        states = {"douyu-1": "live", "douyu-2": "live", "douyu-3": "offline", "bilibili-1": "live", "bilibili-2": "error"}
        return {p["id"]: live_status.result(states.get(p["id"], "offline")) for p in players}

    real_query, live_status.query = live_status.query, fake_query
    try:
        counts = client.get("/esports/live").get_json()
        again = client.get("/esports/live").get_json()
        out["几位选手在播：每场赛事只数它名单里的选手，没查到的单独数；名单里开直播的选手一次查完（同一个人只查一次），\"主播\"一块用"] = (
            counts["events"] == {"live1": {"live": 3, "total": 6, "unknown": 1, "checked": 6},
                                 "live2": {"live": 1, "total": 3, "unknown": 1, "checked": 3}}
            and sorted(counts["streamers"]) == sorted(asked[0]) and counts["streamers"]["huya-1"]["state"] == "offline"
            and len(asked) == 1 and sorted(asked[0]) == sorted(f"{p}-{n}" for p in ("douyu", "bilibili", "huya") for n in (1, 2, 3)))
        out["60 秒内再问不重查"] = again == counts and len(asked) == 1
        panel_esports._status["at"] -= 61
        client.get("/esports/live")
        out["过了 60 秒再问会重查"] = len(asked) == 2
    finally:
        live_status.query = real_query
    out["页面上给\"几位选手在播\"留了位置（先写\"正在看谁在播…\"），由脚本优先问 /esports/live-stream 并回退 /esports/live"] = (
        raw.count('data-es-count="live') == 2 and "正在看谁在播…" in first
        and '"/esports/live-stream"' in raw and '"/esports/live"' in raw)

    watch = client.get("/esports/live1/watch")
    gone = client.get("/esports/no-such/watch")
    out["\"看直播\"能点进去、点回来；没有这场赛事时回到赛事页并说明"] = (
        watch.status_code == 200 and "职业联赛 第 3 周" in watch.get_data(as_text=True)
        and 'href="/esports"' in watch.get_data(as_text=True)
        and gone.status_code == 302 and gone.headers["Location"].endswith("/esports")
        and "没有找到这场赛事" in client.get("/esports").get_data(as_text=True))

    serve(folder, [event("soon", NOW + timedelta(hours=3))])
    quiet = get_loaded(client)
    soon = NOW + timedelta(hours=3)
    out["没有正在进行的：写下一场什么时候开始；没有最近结束的就不显示那一块，共用单次流式请求"] = (
        f"现在没有正在进行的赛事，下一场 {panel_esports.day_text(soon, NOW)} {soon:%H:%M} 开始。" in text(quiet)
        and section(quiet, "即将开始") and not section(quiet, "最近结束") and 'data-es-count="' not in quiet
        and quiet.count('"/esports/live-stream"') == 1)

    # ---- 主播名单（2026-11-19）----
    silent = [{"id": "none-0123456789ab", "name": "不播的", "team": "甲队", "platform": "none", "room": ""}]
    serve(folder, [event("soon", NOW + timedelta(hours=3))], players=silent)
    nobody = get_loaded(client)
    out["名单里没有开直播的选手：没有\"主播\"这一块，也不问谁在播"] = (
        "h-es-streamers" not in nobody and 'id="es-st-grid"' not in nobody and "/esports/live" not in nobody and section(nobody, "即将开始") != "")
    streamers = [{"id": "douyu-901", "name": "大主播", "platform": "douyu", "room": "901"},
                 {"id": "huya-902", "name": "<i>二主播</i>", "platform": "huya", "room": "902"},
                 {"id": "bilibili-1", "name": "也是选手", "platform": "bilibili", "room": "1"},
                 {"id": "douyin-abc", "name": "四主播", "platform": "douyin", "room": "abc"}]
    serve(folder, [event("live1", NOW - timedelta(hours=1), name="职业联赛 第 3 周")], players=[], streamers=streamers)
    only_extra = get_loaded(client)
    extra_cards = re.findall(r'<a class="card es-st".*?</a>', only_extra, re.S)
    out["另外加的主播（streamers）也列出来：照写的顺序，没有队名；名字只当纯文字"] = (
        [re.search(r'data-streamer="([^"]+)"', c).group(1) for c in extra_cards] == [s["id"] for s in streamers]
        and all('data-team=""' in c and "es-st-team" not in c for c in extra_cards)
        and "<i>二主播</i>" not in only_extra and "&lt;i&gt;二主播&lt;/i&gt;" in only_extra)
    serve(folder, [event("live1", NOW - timedelta(hours=1), name="职业联赛 第 3 周")], streamers=streamers)
    with_list = get_loaded(client)
    block = re.search(r'<section class="es-section" aria-labelledby="h-es-streamers">.*?</section>', with_list, re.S)
    block = block.group(0) if block else ""
    cards = re.findall(r'<a class="card es-st".*?</a>', block, re.S)
    ids = [re.search(r'data-streamer="([^"]+)"', c).group(1) for c in cards]
    out["\"正在进行\"下面有一块\"主播\"：名单里开直播的选手一位一格（写着名字、队名和平台），后面接另外加的主播；同一个人只有一格"] = (
        0 < with_list.find('id="h-es-live"') < with_list.find('id="h-es-streamers"') < with_list.find("</main>")
        and len(cards) == 12 and ids == [p["id"] for p in roster()] + ["douyu-901", "huya-902", "douyin-abc"]
        and "甲队1号 甲队 斗鱼" in text(cards[0]) and 'data-team="乙队"' in cards[3] and "大主播 斗鱼" in text(cards[9])
        and "赛事、队伍和每位选手的直播间由 Evo 统一维护。" in text(with_list))
    out["主播网格默认可见无 hidden 骨架脉冲就位 附只看开播与开播置顶按钮并共用 /esports/live-stream"] = (
        'data-watch="/esports/streamers?p=douyu-901"' in cards[9] and 'data-room="https://www.douyu.com/901"' in cards[9]
        and 'data-room="https://live.douyin.com/abc"' in cards[11] and 'id="es-st-count"' in block and "正在看谁在播…" in text(block)
        and '<ul class="es-st-grid" id="es-st-grid">' in block and 'es-skel-pill' in block
        and 'id="es-st-only-live"' in block and 'id="es-st-pin-live"' in block
        and 'id="es-st-refresh"' in block and with_list.count('"/esports/live-stream"') == 1) if len(cards) == 12 else False
    pick_ids = re.findall(r'<button type="button" class="es-st-pick" data-pick="([^"]+)" aria-pressed="false"', block)
    out["空主播名单不渲染搜索框与多视角选择器 主播名单渲染搜索框 12 个选择圆点与底部选择栏"] = (
        'id="es-st-search"' not in nobody and 'id="es-pick-bar"' not in nobody and "es-st-pick" not in nobody
        and 'id="es-st-search"' in block and len(pick_ids) == 12 and pick_ids == ids
        and all(mark in block for mark in ('id="es-pick-bar"', 'id="es-pick-count"', 'id="es-pick-clear"',
                                            'id="es-pick-go"', 'href="/esports/custom/watch"',
                                            '<span class="num"><span id="es-pick-count">0</span><span class="es-pick-max"> / 9</span></span>')))
    es_tpl = (Path(__file__).resolve().parent.parent / "panel" / "templates" / "esports.html").read_text(encoding="utf-8")
    es_css = (Path(__file__).resolve().parent.parent / "panel" / "static" / "style_esports.css").read_text(encoding="utf-8")
    out["勾选圆点放大为 18px 并使用白色 SVG 对勾 底部选择栏带悬浮边框阴影"] = (
        "width: 18px; height: 18px;" in es_css
        and "padding-left: 38px;" in es_css
        and "stroke='%23FFFFFF'" in es_css
        and "es-st-pick-dot::after" not in es_css
        and "border-color: var(--accent);" in es_css
        and "margin-top: 16px;" in es_css
        and "box-shadow: 0 8px 24px rgb(0 0 0 / 0.22);" in es_css
        and "backdrop-filter" not in es_css)
    out["模板与样式具备 PJAX 生命周期清理 精准卡片选择 无 innerHTML 外链图标 无骨架无限动画 头像宽高与无 content-visibility"] = (
        "__evoPageSignal" in es_tpl and "__evoPageCleanup" in es_tpl
        and 'li.querySelector(".es-st")' in es_tpl and "li.firstElementChild" not in es_tpl
        and "innerHTML = EXTERNAL" not in es_tpl and "extIcon.cloneNode(true)" in es_tpl
        and "img.width = 36;" in es_tpl and "img.height = 36;" in es_tpl
        and '(node.dataset.src || "") === src' in es_tpl and "favGrid.hidden = mine.length === 0;" not in es_tpl
        and "syncPickCard(" in es_tpl and "syncPickBar();" in es_tpl and "buf += decoder.decode();" in es_tpl
        and "function cancelReader(reader)" in es_tpl
        and "Promise.resolve(reader.cancel()).catch(" in es_tpl
        and es_tpl.count(".cancel()") == 1
        and "var(--input-border)" in es_css and "var(--select-bg)" in es_css and "box-sizing: border-box;" in es_css
        and "es-skel-pulse" not in es_css and "content-visibility" not in es_css)
    js_scripts = []
    live_js_path = None
    for label, page_html in (("boot", boot_html), ("list", with_list)):
        for attrs, code in re.findall(r"<script([^>]*)>(.*?)</script>", page_html, re.S):
            if "src=" in attrs or "application/json" in attrs:
                continue
            js_path = Path(folder) / f"check_{label}_{len(js_scripts)}.js"
            js_path.write_text(code, encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, encoding="utf-8")
            js_scripts.append((label, proc.returncode, proc.stderr.strip(), code))
            if label == "list" and "evo-esports-custom-ids" in code:
                live_js_path = js_path
    out["冷启动与主播页全部内联脚本通过 node 语法校验"] = (
        len(js_scripts) >= 3 and all(rc == 0 for _, rc, _, _ in js_scripts))
    vm_driver = Path(folder) / "verify_esports_vm.js"
    vm_driver.write_text(r'''
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");
const code = fs.readFileSync(process.argv[2], "utf8");
const streamerIds = JSON.parse(process.argv[3]);

function makeEl(tag, attrs = {}) {
  const classes = new Set((attrs.className || "").split(/\s+/).filter(Boolean));
  const listeners = {};
  const attrMap = Object.assign({}, attrs.attrMap || {});
  const node = {
    tagName: tag.toUpperCase(),
    id: attrs.id || "",
    dataset: Object.assign({}, attrs.dataset || {}),
    children: [],
    parentNode: null,
    hidden: !!attrs.hidden,
    disabled: false,
    textContent: attrs.textContent || "",
    innerHTML: "",
    href: attrs.href || "",
    target: "",
    rel: "",
    title: "",
    value: "",
    offsetParent: {},
    appendCalls: 0,
    focused: false,
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, on) { const next = on === undefined ? !classes.has(c) : !!on; if (next) classes.add(c); else classes.delete(c); return next; },
      contains(c) { return classes.has(c); }
    },
    setAttribute(k, v) { attrMap[k] = String(v); if (k === "href") node.href = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrMap, k) ? attrMap[k] : null; },
    removeAttribute(k) { delete attrMap[k]; },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    dispatch(type, evt) {
      const e = Object.assign({ type, target: node, prevented: false, stopped: false,
        preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; } }, evt || {});
      let cur = node;
      while (cur) {
        for (const fn of (cur._listeners[type] || [])) {
          fn(e);
          if (e.stopped) break;
        }
        if (e.stopped) break;
        cur = cur.parentNode;
      }
      return e;
    },
    _listeners: listeners,
    appendChild(child) {
      node.appendCalls++;
      if (child.tagName === "#FRAGMENT") {
        const moved = child.children.slice();
        child.children.length = 0;
        for (const m of moved) node.appendChild(m);
        return child;
      }
      if (child.parentNode) {
        const i = child.parentNode.children.indexOf(child);
        if (i >= 0) child.parentNode.children.splice(i, 1);
      }
      child.parentNode = node;
      node.children.push(child);
      return child;
    },
    append(...items) {
      for (const it of items) {
        if (it && typeof it === "object") node.appendChild(it);
        else node.textContent += String(it);
      }
    },
    contains(other) {
      let cur = other;
      while (cur) { if (cur === node) return true; cur = cur.parentNode; }
      return false;
    },
    focus() { node.focused = true; },
    cloneNode(deep) {
      const copy = makeEl(tag, { id: node.id, className: Array.from(classes).join(" "), dataset: node.dataset, attrMap, textContent: node.textContent });
      if (deep) { for (const ch of node.children) copy.appendChild(ch.cloneNode(true)); }
      return copy;
    },
    matches(sel) {
      if (sel === ".es-st") return classes.has("es-st");
      if (sel === ".es-st-pick[data-pick]") return classes.has("es-st-pick") && !!node.dataset.pick;
      if (sel === "[data-state]") return "state" in node.dataset;
      if (sel === "[data-title]") return "title" in node.dataset;
      if (sel === "[data-avatar]") return "avatar" in node.dataset;
      if (sel === "[data-es-count]") return "esCount" in node.dataset;
      return false;
    },
    closest(sel) {
      let cur = node;
      while (cur) { if (cur.matches && cur.matches(sel)) return cur; cur = cur.parentNode; }
      return null;
    },
    querySelector(sel) {
      for (const ch of node.children) {
        if (ch.matches && ch.matches(sel)) return ch;
        const deep = ch.querySelector ? ch.querySelector(sel) : null;
        if (deep) return deep;
      }
      return null;
    },
    querySelectorAll(sel) {
      const out = [];
      for (const ch of node.children) {
        if (ch.matches && ch.matches(sel)) out.push(ch);
        if (ch.querySelectorAll) out.push(...ch.querySelectorAll(sel));
      }
      return out;
    }
  };
  return node;
}

const byId = {};
const reg = (el) => { if (el.id) byId[el.id] = el; return el; };
const mainRoot = makeEl("div", { className: "es-main" });
const favSection = reg(makeEl("section", { id: "es-fav", hidden: true }));
const favGrid = reg(makeEl("ul", { id: "es-fav-grid", hidden: true }));
const stGrid = reg(makeEl("ul", { id: "es-st-grid" }));
const searchInput = reg(makeEl("input", { id: "es-st-search" }));
const noneEl = reg(makeEl("p", { id: "es-st-none", hidden: true }));
const countEl = reg(makeEl("span", { id: "es-st-count" }));
const btnRefresh = reg(makeEl("button", { id: "es-st-refresh" }));
const btnOnly = reg(makeEl("button", { id: "es-st-only-live" }));
const btnPin = reg(makeEl("button", { id: "es-st-pin-live" }));
const pickBar = reg(makeEl("div", { id: "es-pick-bar", hidden: true }));
const pickCount = reg(makeEl("span", { id: "es-pick-count", textContent: "0" }));
const pickHint = reg(makeEl("span", { id: "es-pick-hint", hidden: true }));
const pickClear = reg(makeEl("button", { id: "es-pick-clear" }));
const pickGo = reg(makeEl("a", { id: "es-pick-go", href: "/esports/custom/watch" }));
favSection.appendChild(favGrid);
mainRoot.appendChild(favSection);
mainRoot.appendChild(searchInput);
mainRoot.appendChild(stGrid);
mainRoot.appendChild(pickBar);
pickBar.appendChild(pickCount);
pickBar.appendChild(pickHint);
pickBar.appendChild(pickClear);
pickBar.appendChild(pickGo);

const pickButtons = {};
const cardEls = {};
streamerIds.forEach((id, idx) => {
  const li = makeEl("li");
  const pick = makeEl("button", { className: "es-st-pick", dataset: { pick: id } });
  const star = makeEl("button", { className: "fav-star es-st-star", dataset: { follow: id } });
  const card = makeEl("a", {
    className: "card es-st",
    dataset: { streamer: id, name: "主播" + idx, initial: "主", team: idx < 3 ? "Alpha" : "Beta",
               platform: idx % 2 ? "bilibili" : "douyu", watch: "/esports/streamers?p=" + id, room: "https://example.com/" + id }
  });
  const av = makeEl("span", { dataset: { avatar: "" } });
  const ti = makeEl("span", { dataset: { title: "" } });
  const st = makeEl("span", { dataset: { state: "" } });
  card.appendChild(av); card.appendChild(ti); card.appendChild(st);
  li.appendChild(pick); li.appendChild(star); li.appendChild(card);
  stGrid.appendChild(li);
  pickButtons[id] = pick;
  cardEls[id] = card;
});

const store = { "evo-esports-custom-ids": JSON.stringify([streamerIds[0], "stale-id", streamerIds[0], 123, streamerIds[1]]) };
const sessionStorage = {
  getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); }
};
const rafQueue = new Map();
let rafSeq = 0;
const timers = new Map();
let timerSeq = 0;
const abortCtrl = new AbortController();
let readerCancelled = false;
const fetchedUrls = [];
let rejectRead = null, readCount = 0;
const firstLine = JSON.stringify({ done: false, streamers: {
  [streamerIds[2]]: { state: "live", title: "排位冲分", since: Math.floor(Date.now() / 1000) - 120, avatar: "" },
  [streamerIds[3]]: { state: "offline", title: "", since: null, avatar: "" }
}, events: {} }) + "\n";
const fakeReader = {
  read() {
    readCount++;
    if (readCount === 1) return Promise.resolve({ done: false, value: firstLine });
    return new Promise((_, rej) => { rejectRead = rej; });
  },
  cancel() { readerCancelled = true; if (rejectRead) rejectRead(Object.assign(new Error("aborted"), { name: "AbortError" })); return Promise.reject(new Error("already aborted")); }
};
const doc = {
  activeElement: null,
  getElementById(id) { return byId[id] || null; },
  querySelector(sel) { return sel === ".es-main" ? mainRoot : null; },
  querySelectorAll(sel) { return sel === "[data-es-count]" ? [] : []; },
  createElement(tag) { return makeEl(tag); },
  createElementNS(_ns, tag) { return makeEl(tag); },
  createDocumentFragment() { return makeEl("#FRAGMENT"); }
};
const win = {
  __evoPageSignal: abortCtrl.signal,
  __evoPageCleanup: [],
  evoFollow: { state: { ids: [streamerIds[0]] }, has(id) { return id === streamerIds[0]; } },
  esFavRender: null,
  esRegroup: null
};
const ctx = {
  window: win, document: doc, sessionStorage, Map, Set, Array, Object, JSON, Date, String, Math, Promise, Error,
  ReadableStream: function () {}, TextDecoder: function () { this.decode = (v) => String(v || ""); },
  encodeURIComponent,
  requestAnimationFrame(fn) { const id = ++rafSeq; rafQueue.set(id, fn); return id; },
  cancelAnimationFrame(id) { rafQueue.delete(id); },
  setTimeout(fn) { const id = ++timerSeq; timers.set(id, fn); return id; },
  clearTimeout(id) { timers.delete(id); },
  fetch(url, opts) {
    fetchedUrls.push({ url, hasSignal: !!(opts && opts.signal) });
    return Promise.resolve({ ok: true, body: { getReader() { return fakeReader; } } });
  }
};
const unhandled = [];
process.on("unhandledRejection", (e) => { unhandled.push(e); });
vm.runInNewContext(code, ctx);

(async () => {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  const flushRaf = () => { const fns = Array.from(rafQueue.values()); rafQueue.clear(); fns.forEach(fn => fn()); };
  flushRaf();
  assert.strictEqual(cardEls[streamerIds[2]].classList.contains("live"), true);
  assert.strictEqual(cardEls[streamerIds[3]].classList.contains("off"), true);
  assert.deepStrictEqual(JSON.parse(store["evo-esports-custom-ids"]), [streamerIds[0], streamerIds[1]]);
  assert.strictEqual(pickCount.textContent, "2");
  assert.strictEqual(pickBar.hidden, false);
  assert.strictEqual(pickGo.href, "/esports/custom/watch?ids=" + encodeURIComponent(streamerIds[0]) + "," + encodeURIComponent(streamerIds[1]));

  const flushTimers = () => { const fns = Array.from(timers.values()); timers.clear(); fns.forEach(fn => fn()); };

  favGrid.appendCalls = 0; stGrid.appendCalls = 0;
  win.esRegroup();
  assert.strictEqual(favGrid.appendCalls, 0);
  assert.strictEqual(stGrid.appendCalls, 0);
  assert.strictEqual(favSection.hidden, false);

  searchInput.value = "排位冲分";
  searchInput.dispatch("input");
  flushTimers();
  assert.strictEqual(cardEls[streamerIds[2]].parentNode.hidden, false);
  assert.strictEqual(cardEls[streamerIds[3]].parentNode.hidden, true);
  assert.strictEqual(favSection.hidden, true);
  assert.strictEqual(favGrid.hidden, true);
  win.esRegroup();
  assert.strictEqual(favSection.hidden, true);
  assert.strictEqual(favGrid.hidden, true);

  searchInput.value = "主播5";
  searchInput.dispatch("input");
  flushTimers();
  assert.strictEqual(favSection.hidden, true);
  assert.strictEqual(favGrid.hidden, true);
  assert.strictEqual(cardEls[streamerIds[5]].parentNode.hidden, false);
  assert.strictEqual(cardEls[streamerIds[4]].parentNode.hidden, true);

  searchInput.value = "zzz-no-match";
  searchInput.dispatch("input");
  flushTimers();
  assert.strictEqual(noneEl.hidden, false);
  assert.strictEqual(noneEl.textContent, "没有匹配的主播");

  searchInput.value = "";
  searchInput.dispatch("input");
  assert.strictEqual(noneEl.hidden, true);
  assert.strictEqual(favSection.hidden, false);

  const ev1 = pickButtons[streamerIds[2]].dispatch("click");
  assert.strictEqual(ev1.prevented, true);
  assert.strictEqual(ev1.stopped, true);
  for (let i = 3; i < 9; i++) pickButtons[streamerIds[i]].dispatch("click");
  assert.strictEqual(pickCount.textContent, "9");
  pickButtons[streamerIds[9]].dispatch("click");
  assert.strictEqual(pickCount.textContent, "9");
  assert.strictEqual(pickHint.hidden, false);
  assert.strictEqual(pickHint.textContent, "最多选择 9 位主播");
  assert.strictEqual(JSON.parse(store["evo-esports-custom-ids"]).length, 9);

  pickButtons[streamerIds[2]].dispatch("click");
  assert.strictEqual(pickCount.textContent, "8");
  assert.strictEqual(pickButtons[streamerIds[2]].getAttribute("aria-pressed"), "false");
  assert.strictEqual(cardEls[streamerIds[2]].parentNode.classList.contains("picked"), false);
  assert.strictEqual(cardEls[streamerIds[3]].parentNode.classList.contains("picked"), true);
  assert.strictEqual(JSON.parse(store["evo-esports-custom-ids"]).includes(streamerIds[2]), false);
  assert.strictEqual(pickGo.href.includes(encodeURIComponent(streamerIds[2])), false);
  pickButtons[streamerIds[2]].dispatch("click");
  assert.strictEqual(pickCount.textContent, "9");
  assert.strictEqual(pickButtons[streamerIds[2]].getAttribute("aria-pressed"), "true");
  assert.strictEqual(cardEls[streamerIds[2]].parentNode.classList.contains("picked"), true);

  stGrid.appendCalls = 0;
  btnPin.dispatch("click");
  assert.strictEqual(stGrid.children[0].querySelector(".es-st").dataset.streamer, streamerIds[2]);
  assert.strictEqual(cardEls[streamerIds[2]].parentNode.classList.contains("picked"), true);
  stGrid.appendCalls = 0;
  btnPin.dispatch("click");
  assert.strictEqual(stGrid.appendCalls, 0);

  pickClear.dispatch("click");
  assert.strictEqual(pickCount.textContent, "0");
  assert.strictEqual(pickBar.hidden, true);
  assert.deepStrictEqual(JSON.parse(store["evo-esports-custom-ids"]), []);

  assert.strictEqual(fetchedUrls.length, 1);
  assert.strictEqual(fetchedUrls[0].hasSignal, true);
  assert.strictEqual(fetchedUrls[0].url, "/esports/live-stream");
  abortCtrl.abort();
  win.__evoPageCleanup.forEach(fn => fn());
  await Promise.resolve();
  await Promise.resolve();
  assert.strictEqual(readerCancelled, true);
  assert.strictEqual(win.esRegroup, null);
  assert.strictEqual(fetchedUrls.some(u => u.url === "/esports/live"), false);
  await Promise.resolve();
  assert.strictEqual(unhandled.length, 0);
})().catch((err) => { console.error(err); process.exit(1); });
''', encoding="utf-8")
    vm_proc = subprocess.run(["node", str(vm_driver), str(live_js_path), json.dumps(ids)],
                             capture_output=True, text=True, encoding="utf-8") if live_js_path else None
    out["Node vm 行为验证搜索过滤 多视角上限 9 与缓存清理 regroup 无冗余重排 PJAX 清理不回退"] = (
        vm_proc is not None and vm_proc.returncode == 0)
    asked.clear()

    def streamer_query(players):
        asked.append([p["id"] for p in players])
        states = {"douyu-901": "live", "huya-902": "error", "bilibili-1": "live", "douyu-1": "live"}
        return {p["id"]: live_status.result(states.get(p["id"], "offline"), title="今晚上分" if p["id"] == "douyu-901" else "",
                                            avatar="http://example.com/a.jpg" if p["id"] == "douyu-901" else "javascript:x") for p in players}

    live_status.query = streamer_query
    try:
        got = client.get("/esports/live").get_json()
        client.get("/esports/live")
    finally:
        live_status.query = real_query
    states = {key: value["state"] for key, value in got["streamers"].items()}
    out["/esports/live 回\"主播\"一块里每一位在不在播（标题、头像只要 https 的）；和赛事的选手一起只查一次，同一个房间不重复查；60 秒内不重查"] = (
        len(states) == 12 and {key: states[key] for key in ("douyu-901", "huya-902", "bilibili-1", "douyin-abc", "douyu-1", "huya-3")}
        == {"douyu-901": "live", "huya-902": "error", "bilibili-1": "live", "douyin-abc": "offline", "douyu-1": "live", "huya-3": "offline"}
        and got["streamers"]["douyu-901"]["title"] == "今晚上分" and got["streamers"]["douyu-901"]["avatar"] == "https://example.com/a.jpg"
        and got["streamers"]["huya-902"]["avatar"] == "" and len(asked) == 1 and len(asked[0]) == len(set(asked[0])) == 12
        and got["events"]["live1"] == {"live": 2, "total": 6, "unknown": 0, "checked": 6} and isinstance(got["checked"], float))
    reordered = get_loaded(client)
    re_cards = re.findall(r'data-streamer="([^"]+)"', reordered)
    out["记住上次开播顺序：下次渲染 /esports 时在播主播排到前面"] = (
        set(re_cards[:3]) == {"douyu-901", "bilibili-1", "douyu-1"})
    real_iter = live_status.query_iter
    with panel_esports._status_lock:
        panel_esports._status.update(at=0.0, found={})

    def fake_iter(players, get=None, fast=False):
        yield "bilibili", {"1": live_status.result("live", title="快批")}
        yield "douyu", {"901": live_status.result("offline")}

    live_status.query_iter = fake_iter
    try:
        nd = client.get("/esports/live-stream")
        lines = [json.loads(line) for line in nd.get_data(as_text=True).splitlines() if line.strip()]
    finally:
        live_status.query_iter = real_iter
    out["/esports/live-stream 返回 NDJSON 流式分批结果并以 done true 收尾"] = (
        nd.mimetype == "application/x-ndjson" and "charset=utf-8" in nd.content_type.lower()
        and len(lines) == 3
        and lines[0]["done"] is False and "bilibili-1" in lines[0]["streamers"]
        and lines[0]["events"]["live1"]["checked"] == 1
        and lines[1]["done"] is False and "douyu-901" in lines[1]["streamers"]
        and lines[2]["done"] is True and isinstance(lines[2]["checked"], float))

    with panel_esports._status_lock:
        panel_esports._status.update(at=0.0, found={})
        panel_esports._status_item_at.clear()

    def skip_iter(players, get=None, fast=False):
        yield "douyin", {"abc": live_status.result("error", error=live_status.DOUYIN_FAST_SKIP_MSG)}

    live_status.query_iter = skip_iter
    try:
        skip_nd = client.get("/esports/live-stream?fresh=1")
        skip_lines = [json.loads(line) for line in skip_nd.get_data(as_text=True).splitlines() if line.strip()]
    finally:
        live_status.query_iter = real_iter
    with panel_esports._status_lock:
        skip_cached = "douyin-abc" in panel_esports._status["found"]
        skip_at = panel_esports._status["at"]
    out["/esports/live-stream 跳过快查回退错误不污染 60s 缓存且 ?fresh=1 不回显旧包"] = (
        not skip_cached and skip_at == 0.0 and skip_lines[-1]["done"] is True)

    with panel_esports._status_lock:
        panel_esports._status.update(at=time.time() - 120, found={"old-x": live_status.result("live")})
        panel_esports._status_item_at.clear()
        panel_esports._status_item_at["old-x"] = panel_esports._status["at"]
    entered = threading.Event()
    release = threading.Event()
    call_count = [0]

    def shared_iter(players, get=None, fast=False):
        call_count[0] += 1
        entered.set()
        release.wait(2)
        for p in players:
            yield p["platform"], {str(p["room"]): live_status.result("live", title="ok")}

    live_status.query_iter = shared_iter
    panel_esports._DEFAULT_LIVE_QUERY = live_status.query
    res_a, res_b = [], []
    p_shared = [{"id": "douyu-901", "platform": "douyu", "room": "901"}]
    t_a = threading.Thread(target=lambda: res_a.append(panel_esports.players_status(p_shared)))
    t_b = threading.Thread(target=lambda: res_b.append(panel_esports.players_status(p_shared)))
    try:
        t_a.start()
        entered.wait(2)
        t_b.start()
        time.sleep(0.05)
        release.set()
        t_a.join(3)
        t_b.join(3)
    finally:
        release.set()
        live_status.query_iter = real_iter
    with panel_esports._status_lock:
        kept_old = "old-x" in panel_esports._status["found"]
    out["players_status 共享槽唤醒方直读结果不重查且清理过期旧项"] = (
        call_count[0] == 1
        and res_a[0]["douyu-901"]["state"] == "live"
        and res_b[0]["douyu-901"]["state"] == "live"
        and not kept_old)
    serve(folder, [event("soon", NOW + timedelta(hours=3))])  # 换回没有主播的赛程，下面接着看"没连上"
    get_loaded(client)

    esports_data.URL = str(Path(folder) / "没有这个文件.json")
    stale = text(client.get("/esports").get_data(as_text=True))  # 60 秒内：还用刚才存下的，不算没连上
    cache = json.loads(esports_data.CACHE_PATH.read_text(encoding="utf-8"))
    cache["fetched_at"] -= 3600
    esports_data.CACHE_PATH.write_text(json.dumps(cache), encoding="utf-8")
    client.get("/esports")
    wait_esports_refresh()
    offline = text(client.get("/esports").get_data(as_text=True))
    out["读到过、这次没连上：显示上次的赛程，并说明可能不是最新的"] = (
        "这次没连上" not in stale and "这次没连上" in offline and "可能不是最新的" in offline and "示例联赛" in offline)
    esports_data.CACHE_PATH.unlink()
    with esports_data._refresh_lock:
        esports_data._refresh_state.update(running=False, error=None, failed_at=0.0, done=None)
    client.get("/esports")
    wait_esports_refresh()
    nothing = text(client.get("/esports").get_data(as_text=True))
    out["一次都没读到过：写\"赛事信息没有读到\"和\"再试一次\"，不显示三块"] = (
        "赛事信息没有读到" in nothing and "再试一次" in nothing and "正在进行" not in nothing
        and [client.get("/esports/live").get_json().get(key) for key in ("events", "streamers")] == [{}, {}])
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
