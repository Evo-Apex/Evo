import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { hash, newToken, update } from "./auth.js";
import { PLAYERS } from "./data.js";
import { DAY, FakeBucket, check, makeBrowser } from "./testkit.mjs";

const now = Date.UTC(2026, 11, 7, 5);
const env = { DATA: new FakeBucket(), PUBLIC: new FakeBucket() };

async function join(role) {
  const token = newToken();
  const h = await hash(token);
  await update(env.DATA, (data) => {
    data.invites.push({ id: role === "viewer" ? "aa000001" : "aa000002", h, name: role, role, publish: false,
      created: now, createdBy: "测试", expires: now + DAY });
  });
  const browser = makeBrowser(env, () => now);
  await browser.post(`/join/${token}`);
  return browser;
}

const viewer = await join("viewer");
let page = await viewer.get("/");
check("团队导航有选手设置入口", page.text.includes('href="/player-settings"'));
page = await viewer.post("/player-settings/1/approve", {});
check("只读成员不能审核选手设置", page.status === 403);

const editor = await join("editor");
page = await editor.get("/player-settings");
check("选手设置缺少 COMMUNITY 绑定时说明原因", page.status === 400 && page.text.includes("COMMUNITY"));
page = await editor.post("/player-settings/1/approve", {}, { origin: "https://evil.example" });
check("选手设置不接受跨站表单", page.status === 403);

const db = new DatabaseSync(":memory:");
db.exec(readFileSync(new URL("../community/schema.sql", import.meta.url), "utf-8"));
env.COMMUNITY = {
  prepare(sql) {
    const stmt = db.prepare(sql);
    const bind = (...args) => ({ bind,
      async all() { return { results: stmt.all(...args) }; },
      async first() { return stmt.get(...args) ?? null; },
      async run() { return { meta: stmt.run(...args) }; },
    });
    return bind();
  },
};
await env.DATA.put(PLAYERS, JSON.stringify({ items: [
  { id: "aa00aa01", name: "南岭<一>", platform: "bilibili", room: "100" },
  { id: "aa00aa02", name: "远端选手", platform: "twitch", room: "remote" },
] }));
const source = "https://www.bilibili.com/video/BV1AbCdEfGhJ";
const add = db.prepare(`INSERT INTO player_settings (id, account_id, player_id, input, values_json, source_url, source_date, source_time, created_at)
  VALUES (?, ?, ?, 'mnk', ?, ?, '2026-12-05', '03:20', ?)`);
const values = JSON.stringify({ dpi: 800, hipfire: 1.37 });
for (const [id, player, url] of [[1, "aa00aa01", source], [2, "aa00aa02", source], [3, "aa00aa03", source],
  [4, "aa00aa01", "https://www.bilibili.com.evil.example/video/BV1AbCdEfGhJ"]]) {
  add.run(id, "a".repeat(32), player, values, url, now);
}
const review = db.prepare("SELECT review, review_reason FROM player_settings WHERE id = ?");
page = await viewer.get("/player-settings");
check("只读成员能看待审的选手、字段和来源时间", page.status === 200 && page.text.includes("南岭&lt;一&gt;")
  && page.text.includes("aa00aa01") && page.text.includes("DPI 800") && page.text.includes("1.37")
  && page.text.includes(`href="${source}"`) && page.text.includes("2026-12-05 · 03:20") && page.text.includes("2026-12-07 13:00"));
check("审核队列不把无效来源渲染成链接，不显示投稿账户", !page.text.includes('href="https://www.bilibili.com.evil.example')
  && !page.text.includes("a".repeat(32)));
check("只读成员看不到审核表单", !page.text.includes('action="/player-settings/1/approve"') && !page.text.includes('name="reason"'));
page = await editor.get("/player-settings");
check("编辑能看到国内选手的审核表单，无法批准已离开名单或 Twitch 的选手", page.text.includes('action="/player-settings/1/approve"')
  && !page.text.includes('action="/player-settings/2/approve"') && !page.text.includes('action="/player-settings/3/approve"'));
check("拒绝表单说明退回原因对投稿人可见", page.text.includes("退回原因（仅投稿人和审核员可见，选填）"));
for (const id of [2, 3, 4]) {
  page = await editor.post(`/player-settings/${id}/approve`, {});
  check(`无效审核目标 ${id} 无法通过`, page.status === 400 && review.get(id).review === "pending");
}
page = await editor.post("/player-settings/1/approve", {});
check("编辑不需要发布赛程权限就能通过国内选手投稿", page.status === 303 && review.get(1).review === "approved");
page = await editor.get("/player-settings?view=approved");
check("已通过筛选显示这条投稿和隐藏操作", page.text.includes('action="/player-settings/1/hide"') && !page.text.includes('id="s2"'));
page = await editor.post("/player-settings/1/hide", { back: "approved" });
check("隐藏后可以在已隐藏筛选查看", page.status === 303 && review.get(1).review === "hidden"
  && (await editor.get("/player-settings?view=hidden")).text.includes('id="s1"'));
page = await editor.post("/player-settings/2/reject", { reason: "<b>资料有误</b>" });
check("编辑可拒绝投稿并保存退回原因", page.status === 303 && review.get(2).review === "rejected"
  && review.get(2).review_reason === "<b>资料有误</b>");
page = await editor.get("/player-settings?view=rejected");
check("未通过筛选以纯文本显示退回原因", page.text.includes("退回原因 · &lt;b&gt;资料有误&lt;/b&gt;") && !page.text.includes("<b>资料有误</b>"));
check("只读成员看不到退回原因", !(await viewer.get("/player-settings?view=rejected")).text.includes("资料有误"));

for (let id = 10; id <= 210; id++) add.run(id, "a".repeat(32), "aa00aa01", values, `${source}?p=${id}`, now);
db.exec("UPDATE player_settings SET review = 'approved' WHERE id >= 10");
page = await editor.get("/player-settings?view=approved");
check("已通过列表有下一页，后面的投稿还没显示", page.text.includes("下一页") && !page.text.includes('id="s10"'));
page = await editor.get("/player-settings?view=approved&page=2");
check("已通过列表第二页能找到较早的投稿", page.text.includes('action="/player-settings/10/hide"')
  && page.text.includes("上一页") && !page.text.includes("下一页"));
page = await editor.post("/player-settings/10/hide", { back: "approved", page: "2" });
check("隐藏较早的投稿后回到原来的筛选和页码", page.status === 303 && review.get(10).review === "hidden"
  && page.location === "/player-settings?view=approved&page=2&ok=hide");
