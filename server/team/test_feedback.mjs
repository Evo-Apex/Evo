// 后台「反馈」页的测试（2026-11-30）。由 test.mjs 运行。
// 用 Node 自带的 SQLite 当统计服务器的数据库（建表用 server/stats/feedback.sql），日志用假的存储桶：
// 只读的能看、不能改、看不到日志短码和玩家留的 QQ 号；编辑能回复（写着他的名字）、改状态、标重复（编号要对）、藏起来 / 放出来、删、下载日志；
// 分页和数、筛选、搜索；玩家写的字原样显示（不当成网页代码）；改完回到原来的分页。

import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { hash, newToken, update } from "./auth.js";
import { assertValidDupTarget, batchUpdateFeedback, feedbackList, normalizeLogCode, rawLogFile, rawLogMeta } from "./feedback.js";
import { DAY, FakeBucket, check, makeBrowser } from "./testkit.mjs";

class FakeD1 {
  constructor() {
    this.db = new DatabaseSync(":memory:");
    this.db.exec(readFileSync(new URL("../stats/feedback.sql", import.meta.url), "utf-8"));
  }
  prepare(sql) {
    const db = this.db;
    const make = (args) => ({
      bind: (...more) => make(more),
      exec() {
        const stmt = db.prepare(sql);
        if (/^\s*(INSERT|UPDATE|DELETE)/i.test(sql)) return { results: [], meta: { changes: Number(stmt.run(...args).changes) } };
        return { results: stmt.all(...args).map((r) => ({ ...r })), meta: {} };
      },
      async all() { return this.exec(); },
      async run() { return this.exec(); },
      async first() { return this.exec().results[0] ?? null; },
    });
    return make([]);
  }
  async batch(list) { return list.map((s) => s.exec()); }
  rows(sql, ...args) { return this.db.prepare(sql).all(...args).map((r) => ({ ...r })); }
  run(sql, ...args) { this.db.prepare(sql).run(...args); }
}

const stats = new FakeD1();
const logs = new FakeBucket();
await logs.put("K7Q2F9.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 1, 2, 3]));
const env = { DATA: new FakeBucket(), PUBLIC: new FakeBucket(), STATS: stats, LOGS: logs };
let now = Date.UTC(2026, 10, 30, 12, 0);
const iso = (ms) => new Date(ms).toISOString();

async function join(name, role) {
  const token = newToken();
  const h = await hash(token);
  await update(env.DATA, (data) => {
    data.invites.push({ id: Math.random().toString(16).slice(2, 10).padEnd(8, "0"), h, name, role, publish: role === "admin", created: now,
                        createdBy: "命令行", expires: now + 7 * DAY });
  });
  const b = makeBrowser(env, () => now);
  await b.post(`/join/${token}`);
  return b;
}

// 造几条：1 问题（附日志、顶得多）、2 想要的功能、3 已解决、4 藏起来了（举报 3）、5 标题里有网页代码、6 附的日志过期了
const add = (id, kind, title, extra = {}) => {
  const row = { id, kind, title, body: "", version: "0.7.6", author: "x", created_at: iso(now - DAY), status: "open", votes: 1,
                reports: 0, hidden: 0, log_code: null, ...extra };
  stats.run(`INSERT INTO feedback (id, kind, title, body, version, author, created_at, status, votes, reports, hidden, log_code)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`, ...["id", "kind", "title", "body", "version", "author", "created_at", "status",
    "votes", "reports", "hidden", "log_code"].map((k) => row[k]));
  if (extra.contact) stats.run("UPDATE feedback SET contact = ? WHERE id = ?", extra.contact, id);
};
add(1, "bug", "录像没有声音", { body: "打完一局\n录像是哑的", votes: 9, log_code: "K7Q2F9", contact: "987654321" });
add(2, "idea", "想要导出战绩到表格", { votes: 4 });
add(3, "bug", "设置页打不开", { status: "done" });
add(4, "other", "被举报的帖子", { hidden: 1, reports: 3 });
add(5, "idea", "<script>alert(1)</script>标题", { body: "<img src=x onerror=alert(1)>" });
add(6, "bug", "日志过期的", { log_code: "ABCDEF", created_at: iso(now - 40 * DAY) });
add(7, "idea", "有人举报还没看的", { reports: 5 });  // 2026-12-04 起举报不自动藏，等后台看
stats.run("INSERT INTO feedback_votes (post, voter, created_at) VALUES (1, 'v1', ?), (1, 'v2', ?)", iso(now), iso(now));

// ---------- 只读 ----------
const viewer = await join("看看", "viewer");
let page = await viewer.get("/feedback");
check("只读的能打开反馈页", page.status === 200 && page.text.includes("<h1>反馈</h1>"));
check("导航里有「反馈」", page.text.includes('href="/feedback" aria-current="page"'));
check("默认是没解决的，按顶的人数排", page.text.indexOf("录像没有声音") < page.text.indexOf("想要导出战绩到表格")
  && !page.text.includes("设置页打不开") && !page.text.includes("被举报的帖子"));
check("分页上写着几条：没解决的 5、被举报的 1、解决了的 1、藏起来的 1", page.text.includes("没解决的 5") && page.text.includes("被举报的 1")
  && page.text.includes("解决了的 1") && page.text.includes("藏起来的 1"));
check("只读的看不到短码，只写附了日志", !page.text.includes("K7Q2F9") && page.text.includes("附了日志（管理员和编辑能看）"));
check("只读的看不到 QQ 号，只写留了 QQ 号", !page.text.includes("987654321") && page.text.includes("留了 QQ 号（管理员和编辑能看）"));
check("只读的没有改的按钮", !page.text.includes("回复 / 改状态") && !page.text.includes("确定删除"));
check("玩家写的网页代码原样显示，不会运行", !page.text.includes("<script>alert") && page.text.includes("&lt;script&gt;alert(1)&lt;/script&gt;")
  && !page.text.includes("<img src=x"));
page = await viewer.post("/feedback/1/save", { status: "done", reply: "好了" });
check("只读的改不了", page.status === 403 && stats.rows("SELECT status FROM feedback WHERE id = 1")[0].status === "open");
page = await viewer.get("/feedback/1/log");
check("只读的下载不了日志", page.status === 403);

// ---------- 编辑 ----------
const editor = await join("小王", "editor");
page = await editor.get("/feedback");
check("编辑看得到短码和下载链接", page.text.includes("K7Q2F9") && page.text.includes('href="/feedback/1/log"'));
check("编辑看得到玩家留的 QQ 号", page.text.includes('QQ：<span class="mono">987654321</span>'));
check("过期的日志写已经删掉了，没有下载链接", page.text.includes("已经过了 30 天") && !page.text.includes('href="/feedback/6/log"'));
page = await editor.get("/feedback/1/log");
check("下载日志：压缩包", page.status === 200 && page.headers.get("Content-Type") === "application/zip"
  && page.headers.get("Content-Disposition").includes("feedback1_K7Q2F9.zip"));
page = await editor.get("/feedback/2/log");
check("没附日志的：404", page.status === 404);

now += 3600 * 1000;
page = await editor.post("/feedback/1/save", { status: "doing", dup_of: "", reply: "  在查了，\r\n下一版修  ", back: "view=open&kind=bug" });
let row = stats.rows("SELECT * FROM feedback WHERE id = 1")[0];
check("回复、改成处理中", row.status === "doing" && row.reply === "在查了，\n下一版修" && row.reply_by === "小王" && row.replied_at === iso(now));
check("改完回到原来的分页和筛选", page.status === 303 && page.location === "/feedback?view=open&kind=bug&ok=saved#f1");
now += 3600 * 1000;
await editor.post("/feedback/1/save", { status: "done", reply: "在查了，\n下一版修" });
row = stats.rows("SELECT * FROM feedback WHERE id = 1")[0];
check("只改状态、回复没变：回复人和时间不变", row.status === "done" && row.reply_by === "小王" && row.replied_at === iso(now - 3600 * 1000)
  && row.updated_at === iso(now));
page = await editor.post("/feedback/1/save", { status: "done", reply: "在查了，\n下一版修" });
check("什么都没改：没有改动", page.location.includes("ok=nochange"));
await editor.post("/feedback/1/save", { status: "done", reply: "" });
row = stats.rows("SELECT * FROM feedback WHERE id = 1")[0];
check("回复清空：去掉回复", row.reply === null && row.reply_by === null);

page = await editor.post("/feedback/2/save", { status: "duplicate", dup_of: "" });
check("标重复没写编号：说清楚", page.status === 400 && page.text.includes("和第几条重复"));
page = await editor.post("/feedback/2/save", { status: "duplicate", dup_of: "2" });
check("和自己重复：不行", page.status === 400 && page.text.includes("不能和自己重复"));
page = await editor.post("/feedback/2/save", { status: "duplicate", dup_of: "99" });
check("编号不存在：不行", page.status === 400 && page.text.includes("没有第 99 条"));
await editor.post("/feedback/2/save", { status: "duplicate", dup_of: "#1" });
row = stats.rows("SELECT * FROM feedback WHERE id = 2")[0];
check("标成和 #1 重复", row.status === "duplicate" && row.dup_of === 1);
page = await editor.get("/feedback?view=closed");
check("解决了的分页里有它，写着重复 #1", page.text.includes("重复 #1") && page.text.includes("想要导出战绩到表格"));
page = await editor.post("/feedback/2/save", { status: "maybe" });
check("状态不认识：不行", page.status === 400);
page = await editor.post("/feedback/3/save", { reply: "字".repeat(1001) });
check("回复太长：不行", page.status === 400 && page.text.includes("最多 1000 个字"));

page = await editor.post("/feedback/4/show", { back: "view=hidden" });
row = stats.rows("SELECT * FROM feedback WHERE id = 4")[0];
check("放出来：不藏了，记下看过没问题", row.hidden === 0 && row.kept === 1 && page.location.startsWith("/feedback?view=hidden&ok=shown"));
await editor.post("/feedback/5/hide", {});
check("藏起来", stats.rows("SELECT hidden FROM feedback WHERE id = 5")[0].hidden === 1);

page = await editor.get("/feedback?view=reported");
check("被举报的：只有有人举报、没藏、没点过没问题的（放出来过的 #4 不在）", page.text.includes("有人举报还没看的")
  && !page.text.includes("被举报的帖子") && !page.text.includes("录像没有声音") && page.text.includes('action="/feedback/7/show"'));
check("被举报的那条有\"没问题\"和\"藏起来\"两个按钮", page.text.includes(">没问题</button>") && page.text.includes('action="/feedback/7/hide"'));
page = await editor.post("/feedback/7/show", { back: "view=reported" });
row = stats.rows("SELECT * FROM feedback WHERE id = 7")[0];
check("点没问题：照样公开，记下看过，不再在被举报的里", row.hidden === 0 && row.kept === 1
  && page.location.startsWith("/feedback?view=reported&ok=shown"));
page = await editor.get("/feedback?view=reported");
check("被举报的空了：说一句举报不会自动藏", page.text.includes("被举报的 0") && page.text.includes("没有要看的举报"));

page = await editor.get("/feedback?view=all&q=导出");
check("搜索标题里的字", page.text.includes("想要导出战绩到表格") && !page.text.includes("录像没有声音"));
page = await editor.get("/feedback?view=all&q=%233");
check("按编号找（#3）", page.text.includes("设置页打不开") && !page.text.includes("录像没有声音"));
page = await editor.get("/feedback?view=all&kind=bug");
check("按类型筛", page.text.includes("录像没有声音") && !page.text.includes("想要导出战绩到表格"));
page = await editor.get("/feedback?view=all&q=k7q-2f9");
check("编辑按日志短码搜到反馈", page.text.includes("录像没有声音") && !page.text.includes("想要导出战绩到表格"));
page = await viewer.get("/feedback?view=all&q=K7Q2F9");
check("只读按日志短码搜不到反馈", !page.text.includes("录像没有声音") && page.text.includes("没有找到"));

page = await editor.post("/feedback/1/delete", { back: "view=all" });
check("删掉：连同票", page.location === "/feedback?view=all&ok=deleted" && !stats.rows("SELECT id FROM feedback WHERE id = 1").length
  && !stats.rows("SELECT * FROM feedback_votes WHERE post = 1").length);
page = await editor.post("/feedback/1/delete", {});
check("删已经没有的：说清楚", page.status === 400 && page.text.includes("没有第 1 条"));
page = await editor.post("/feedback/2/save", { status: "open" }, { origin: "https://evil.example" });
check("别的网站提交的不收", page.status === 403);
page = await editor.get("/feedback/abc/save");
check("地址不对：404", page.status === 404);

// 没绑数据库（本机 wrangler dev 时可能）：说清楚，不崩
const bare = makeBrowser({ ...env, STATS: undefined }, () => now);
bare.jar.cookie = editor.jar.cookie;
page = await bare.get("/feedback");
check("没绑统计数据库：说清楚", page.status === 400 && page.text.includes("没有连上统计服务器的数据库"));

// ---------- 新增 31 字符短码 过期校验 环路校验 排序与批量接口单测 ----------
check("短码正则拒绝 I L O 0 1 并接受 31 字符集",
  normalizeLogCode("4US85I") === "" && normalizeLogCode("ABCL23") === "" && normalizeLogCode("ABCO23") === ""
  && normalizeLogCode("ABC023") === "" && normalizeLogCode("ABC123") === "" && normalizeLogCode("k7q-2f9") === "K7Q2F9");

// 日志 30 天主动过期校验 同时覆盖 Date 型 uploaded 与字符串型 uploaded 以及 customMetadata received 与非法日期边界
await logs.put("EXP33A.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 1]));
logs.objects.get("EXP33A.zip").uploaded = new Date(now - 31 * DAY);
await logs.put("EXP33B.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 2]), {
  customMetadata: { version: "0.8.4", received: iso(now - 31 * DAY) },
});
logs.objects.get("EXP33B.zip").uploaded = undefined;
await logs.put("EXP33C.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 4]));
logs.objects.get("EXP33C.zip").uploaded = iso(now - 31 * DAY);
await logs.put("EXP33D.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 5]), {
  customMetadata: { version: "0.8.4", received: iso(now - 31 * DAY) },
});
logs.objects.get("EXP33D.zip").uploaded = "not-a-date";
await logs.put("FRSH33.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 3]));
logs.objects.get("FRSH33.zip").uploaded = iso(now - 5 * DAY);
check("超过 30 天日志元数据与文件均返回 null",
  (await rawLogMeta(env, "EXP33A", now)) === null && (await rawLogFile(env, "EXP33A", now)) === null
  && (await rawLogMeta(env, "EXP33B", now)) === null && (await rawLogFile(env, "EXP33B", now)) === null
  && (await rawLogMeta(env, "EXP33C", now)) === null && (await rawLogFile(env, "EXP33C", now)) === null
  && (await rawLogMeta(env, "EXP33D", now)) === null && (await rawLogFile(env, "EXP33D", now)) === null
  && (await rawLogMeta(env, "FRSH33", now))?.received === iso(now - 5 * DAY)
  && (await rawLogFile(env, "FRSH33", now))?.code === "FRSH33");

// saveFeedback 重复指向成环校验
add(10, "bug", "环路起点", { status: "open", votes: 3 });
add(11, "bug", "环路中间", { status: "open", votes: 8 });
await editor.post("/feedback/10/save", { status: "duplicate", dup_of: "11" });
page = await editor.post("/feedback/11/save", { status: "duplicate", dup_of: "10" });
check("saveFeedback 拒绝 A 指向 B 再指回 A 的环路",
  page.status === 400 && stats.rows("SELECT status, dup_of FROM feedback WHERE id = 11")[0].status === "open");

// 超过 32 层重复链拒绝校验
for (let k = 100; k <= 132; k++) {
  add(k, "bug", `链节点${k}`, { status: k === 100 ? "open" : "duplicate" });
  if (k > 100) stats.run("UPDATE feedback SET dup_of = ? WHERE id = ?", k - 1, k);
}
let deepChainRejected = false;
try {
  await assertValidDupTarget(env, 132, new Set([133]));
} catch (err) {
  deepChainRejected = err.message.includes("32");
}
check("dup_of 超过 32 层链路校验拒绝", deepChainRejected);

// feedbackList 白名单排序与非白名单回退
const sortedByIdAsc = await feedbackList(env, { view: "all", sort: "id", dir: "asc" });
const sortedByIdDesc = await feedbackList(env, { view: "all", sort: "id", dir: "desc" });
const sortedFallback = await feedbackList(env, { view: "open", sort: "invalid;DROP TABLE feedback", dir: "sideways" });
check("feedbackList 白名单排序与非法值安全回退",
  sortedByIdAsc[0].id < sortedByIdAsc[sortedByIdAsc.length - 1].id
  && sortedByIdDesc[0].id > sortedByIdDesc[sortedByIdDesc.length - 1].id
  && sortedFallback.length > 0 && sortedFallback[0].votes >= sortedFallback[sortedFallback.length - 1].votes);

// batchUpdateFeedback 基础单元校验
add(20, "idea", "批量一", { status: "open", votes: 2 });
add(21, "idea", "批量二", { status: "open", votes: 6 });
stats.run("UPDATE feedback SET reply = ?, reply_by = ?, replied_at = ? WHERE id = 20", "原回复", "老王", iso(now - DAY));
const batchRes = await batchUpdateFeedback(env, { name: "小李" }, {
  action: "save",
  ids: [20, 21, 9999],
  status: "done",
  reply: "统一处理",
  overwrite_reply: false,
}, now);
const r20 = stats.rows("SELECT * FROM feedback WHERE id = 20")[0];
const r21 = stats.rows("SELECT * FROM feedback WHERE id = 21")[0];
check("batchUpdateFeedback 原子保留已有回复并填充空回复且统计 not_found",
  batchRes.ok === true && batchRes.counts.updated === 2 && batchRes.counts.not_found === 1 && batchRes.counts.preserved_reply === 1
  && batchRes.skipped.not_found[0] === 9999 && batchRes.skipped.preserved_reply[0] === 20
  && r20.status === "done" && r20.reply === "原回复" && r20.reply_by === "老王"
  && r21.status === "done" && r21.reply === "统一处理" && r21.reply_by === "小李");
