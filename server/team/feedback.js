// 后台「反馈」页的数据（2026-11-30 用户决定）：玩家在 Evo 反馈版发的反馈，存在统计服务器的数据库 evo-stats 里
// （表见 server/stats/feedback.sql，玩家发帖、顶、举报在 server/stats/feedback.js）。这里用后台已有的绑定 STATS 直接读写那三张表：
// 回复、改状态（待处理 / 处理中 / 已解决 / 不做了 / 重复）、藏起来 / 放出来、看被举报的、删帖、下载附带的日志。
// 谁能做什么（用户 11-30 定的）：登录了都能看；管理员和编辑能回复、改状态、藏、删，也能看到日志短码、下载日志；只读的只能看。
// 回复在 Evo 里写回复人的名字（后台里的名字，用户定的）。
// 改了以后玩家最慢 CACHE_SECONDS 秒看到（统计服务器的列表有缓存，这边清不掉那边的）。
// 日志在不公开的 R2 存储桶 evo-logs（绑定 LOGS，和统计服务器收日志的是同一个），30 天自动删除。

import { CACHE_SECONDS, KINDS, OPEN_STATUSES, REPLY_MAX, STATUSES, cleanText } from "../stats/feedback.js";
import { Refuse } from "./store.js";

export { CACHE_SECONDS, KINDS, REPLY_MAX, STATUSES };
export const KIND_NAMES = { bug: "问题", idea: "想要的功能", other: "其他" };
export const STATUS_NAMES = { open: "待处理", doing: "处理中", done: "已解决", wontfix: "不做了", duplicate: "重复" };
// 被举报的（2026-12-04）：玩家举报不再自动藏（反馈编号是 Evo 自己随机生成的，一个人换几个编号就能藏掉别人的帖子），
// 有人举报、还没藏、后台还没点"没问题"的都在这里等人看：该藏就藏，没问题就点"没问题"（以后再有人举报也不再进来）
export const VIEWS = { open: "没解决的", reported: "被举报的", closed: "解决了的", hidden: "藏起来的", all: "全部" };
export const LOG_DAYS = 30;
export const PAGE = 500;
const LOG_CODE = /^[A-HJ-KM-NP-Z2-9]{6}$/;
const BATCH_KEYS = new Set(["action", "ids", "status", "reply", "overwrite_reply", "dup_of", "hide"]);
const MAX_BATCH_IDS = 50;
const MAX_ID = 2147483647;
const MAX_DUP_DEPTH = 32;
const SORT_COLS = {
  id: { expr: "id", defaultDir: "desc" },
  kind: { expr: "kind", defaultDir: "asc" },
  votes: { expr: "votes", defaultDir: "desc" },
  status: { expr: "status", defaultDir: "asc" },
  reply: { expr: "(CASE WHEN reply IS NOT NULL AND trim(reply) != '' THEN 1 ELSE 0 END)", defaultDir: "desc" },
  time: { expr: "coalesce(updated_at, created_at)", defaultDir: "desc" },
};
export const FEEDBACK_SORTS = new Set(["default", ...Object.keys(SORT_COLS)]);

function cleanLogCode(raw) {
  return String(raw ?? "").replace(/[\s-]+/g, "").toUpperCase();
}

export function normalizeLogCode(raw) {
  const code = cleanLogCode(raw);
  return LOG_CODE.test(code) ? code : "";
}

function db(env) {
  if (!env.STATS) throw new Refuse("后台没有连上统计服务器的数据库（wrangler.toml 的 STATS）");
  return env.STATS;
}

// 各分页有几条（标签上的数）
export async function feedbackCounts(env) {
  const { results } = await db(env).prepare(
    "SELECT hidden, status, (reports > 0 AND kept = 0) AS flagged, COUNT(*) AS n FROM feedback GROUP BY hidden, status, flagged",
  ).all();
  const counts = { open: 0, reported: 0, closed: 0, hidden: 0, all: 0 };
  for (const r of results) {
    counts.all += r.n;
    if (r.hidden) counts.hidden += r.n;
    else if (OPEN_STATUSES.includes(r.status)) counts.open += r.n;
    else counts.closed += r.n;
    if (!r.hidden && r.flagged) counts.reported += r.n;
  }
  return counts;
}

// 按视图筛选与白名单排序返回最多 PAGE 条反馈
export async function feedbackList(env, { view = "open", kind = "", q = "", allowLogCode = false, sort = "", dir = "" } = {}) {
  const where = [];
  const args = [];
  if (view === "open") where.push(`hidden = 0 AND status IN (${OPEN_STATUSES.map(() => "?").join(", ")})`), args.push(...OPEN_STATUSES);
  else if (view === "closed") where.push(`hidden = 0 AND status NOT IN (${OPEN_STATUSES.map(() => "?").join(", ")})`), args.push(...OPEN_STATUSES);
  else if (view === "hidden") where.push("hidden = 1");
  else if (view === "reported") where.push("hidden = 0 AND kept = 0 AND reports > 0");
  if (KINDS.includes(kind)) where.push("kind = ?"), args.push(kind);
  const words = String(q ?? "").trim().slice(0, 40);
  if (words) {
    const exactCode = normalizeLogCode(words);
    // 此处有意为之 仅在 allowLogCode 为真且整串为完整六位短码时精确匹配 log_code 防止侧信道枚举与普通短词误命中
    if (allowLogCode && exactCode) {
      where.push("(instr(title, ?) > 0 OR instr(body, ?) > 0 OR CAST(id AS TEXT) = ? OR UPPER(coalesce(log_code, '')) = ?)");
      args.push(words, words, words.replace(/^#/, ""), exactCode);
    } else {
      where.push("(instr(title, ?) > 0 OR instr(body, ?) > 0 OR CAST(id AS TEXT) = ?)");
      args.push(words, words, words.replace(/^#/, ""));
    }
  }
  const sortKey = Object.hasOwn(SORT_COLS, sort) ? sort : "default";
  const spec = sortKey === "default"
    ? { expr: view === "open" ? "votes" : view === "reported" ? "reports" : "coalesce(updated_at, created_at)", defaultDir: "desc" }
    : SORT_COLS[sortKey];
  const sortDir = dir === "asc" || dir === "desc" ? dir : spec.defaultDir;
  const sqlDir = sortDir === "asc" ? "ASC" : "DESC";
  const order = spec.expr === "id" ? `id ${sqlDir}` : `${spec.expr} ${sqlDir}, id ${sqlDir}`;
  const { results } = await db(env).prepare(
    `SELECT * FROM feedback ${where.length ? `WHERE ${where.join(" AND ")}` : ""} ORDER BY ${order} LIMIT ${PAGE}`,
  ).bind(...args).all();
  return results;
}

export async function feedbackPost(env, n) {
  return db(env).prepare("SELECT * FROM feedback WHERE id = ?").bind(n).first();
}

async function mustExist(env, n) {
  const row = await feedbackPost(env, n);
  if (!row) throw new Refuse(`没有第 ${n} 条（可能刚被删了）`);
  return row;
}

// 校验重复目标编号存在且不形成环路或指向排除集合
export async function assertValidDupTarget(env, targetId, excludeIdsSet = new Set()) {
  if (!Number.isSafeInteger(targetId) || targetId < 1 || targetId > MAX_ID) {
    throw new Refuse("状态选了\"重复\"：在\"和第几条重复\"里填编号");
  }
  if (excludeIdsSet.has(targetId)) {
    throw new Refuse("不能和自己重复，也不能指向本批处理的反馈");
  }
  const seen = new Set();
  let cur = targetId;
  for (let step = 0; step < MAX_DUP_DEPTH; step++) {
    if (seen.has(cur)) {
      throw new Refuse("重复指向形成了环，请检查后重选目标编号");
    }
    seen.add(cur);
    const row = await db(env).prepare("SELECT id, status, dup_of FROM feedback WHERE id = ?").bind(cur).first();
    if (!row) {
      throw new Refuse(step === 0 ? `没有第 ${cur} 条，填的编号不对` : `重复指向链中的第 ${cur} 条不存在`);
    }
    if (row.status !== "duplicate" || row.dup_of == null) {
      return;
    }
    const next = Number(row.dup_of);
    if (!Number.isSafeInteger(next) || next < 1) {
      throw new Refuse(`第 ${cur} 条的重复指向编号异常`);
    }
    if (excludeIdsSet.has(next)) {
      throw new Refuse("重复指向链会形成闭环，不能指向自己或本批条目");
    }
    cur = next;
  }
  throw new Refuse("重复指向链超过 32 层，请指向最终主反馈");
}

function parseDupId(raw) {
  if (typeof raw === "number") {
    return Number.isSafeInteger(raw) && raw >= 1 && raw <= MAX_ID ? raw : null;
  }
  if (typeof raw === "string") {
    const cleaned = raw.trim().replace(/^#/, "");
    if (!/^\d+$/.test(cleaned)) return null;
    const n = Number(cleaned);
    return Number.isSafeInteger(n) && n >= 1 && n <= MAX_ID ? n : null;
  }
  return null;
}

// 保存回复与状态 回复留空即清除回复 回复变化才更新回复人与时间 标为重复时须填写有效且不成环的目标编号
export async function saveFeedback(env, me, n, form, now = Date.now()) {
  const row = await mustExist(env, n);
  const status = form.status ?? row.status;
  if (!STATUSES.includes(status)) throw new Refuse("状态不认识");
  let dup = null;
  if (status === "duplicate") {
    dup = parseDupId(form.dup_of);
    if (dup === null) throw new Refuse("状态选了\"重复\"：在\"和第几条重复\"里填编号");
    await assertValidDupTarget(env, dup, new Set([n]));
  }
  const reply = cleanText(form.reply ?? "", REPLY_MAX, true);
  if (reply === null) throw new Refuse(`回复最多 ${REPLY_MAX} 个字`);
  const at = new Date(now).toISOString();
  const replyChanged = (reply || null) !== (row.reply || null);
  if (status === row.status && dup === row.dup_of && !replyChanged) return false;
  await db(env).prepare(
    `UPDATE feedback SET status = ?, dup_of = ?, reply = ?, reply_by = ?, replied_at = ?, updated_at = ? WHERE id = ?`,
  ).bind(status, dup, reply || null, reply ? (replyChanged ? me.name : row.reply_by) : null,
         reply ? (replyChanged ? at : row.replied_at) : null, at, n).run();
  return true;
}

// 批量保存反馈状态与回复或批量隐藏 校验后以单次数据库 batch 原子落库
export async function batchUpdateFeedback(env, me, payload, now = Date.now()) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Refuse("请求体必须是 JSON 对象");
  }
  for (const key of Object.keys(payload)) {
    if (!BATCH_KEYS.has(key)) throw new Refuse(`不支持的字段: ${key}`);
  }
  const { action, ids } = payload;
  if (action !== "save" && action !== "hide") {
    throw new Refuse("不支持的批量操作");
  }
  if (!Array.isArray(ids) || ids.length < 1 || ids.length > MAX_BATCH_IDS) {
    throw new Refuse(`ids 必须为 1 到 ${MAX_BATCH_IDS} 个编号的数组`);
  }
  const idSet = new Set();
  for (const id of ids) {
    if (typeof id !== "number" || !Number.isSafeInteger(id) || id < 1 || id > MAX_ID) {
      throw new Refuse("ids 中包含无效编号");
    }
    if (idSet.has(id)) throw new Refuse("duplicate_ids");
    idSet.add(id);
  }

  const database = db(env);
  let status = null;
  let dup = null;
  let reply = "";
  let overwriteReply = false;

  if (action === "save") {
    if (payload.hide !== undefined) throw new Refuse("save 操作不允许传入 hide");
    status = payload.status;
    if (typeof status !== "string" || !STATUSES.includes(status)) {
      throw new Refuse("状态不认识");
    }
    if (payload.reply !== undefined) {
      if (typeof payload.reply !== "string") throw new Refuse("reply 必须是字符串");
      const cleaned = cleanText(payload.reply, REPLY_MAX, true);
      if (cleaned === null) throw new Refuse(`回复最多 ${REPLY_MAX} 个字`);
      reply = cleaned;
    }
    if (payload.overwrite_reply !== undefined) {
      if (typeof payload.overwrite_reply !== "boolean") throw new Refuse("overwrite_reply 必须是布尔值");
      overwriteReply = payload.overwrite_reply;
    }
    if (status === "duplicate") {
      dup = parseDupId(payload.dup_of);
      if (dup === null) throw new Refuse("状态选了\"重复\"：在\"和第几条重复\"里填编号");
      await assertValidDupTarget(env, dup, idSet);
    } else if (payload.dup_of !== undefined && payload.dup_of !== null && payload.dup_of !== "") {
      throw new Refuse("非重复状态不能填 dup_of");
    }
  } else {
    if (payload.hide !== undefined && payload.hide !== true) {
      throw new Refuse("批量操作仅支持隐藏，不允许批量放出");
    }
    if (payload.status !== undefined || payload.reply !== undefined
        || payload.dup_of !== undefined || payload.overwrite_reply !== undefined) {
      throw new Refuse("hide 操作不允许传入 status、reply、dup_of 或 overwrite_reply");
    }
  }

  const placeholders = ids.map(() => "?").join(", ");
  const { results } = await database.prepare(
    `SELECT id, status, dup_of, reply, hidden FROM feedback WHERE id IN (${placeholders})`,
  ).bind(...ids).all();
  const byId = new Map(results.map((r) => [r.id, r]));

  const updatedIds = [];
  const notFound = [];
  const preservedReply = [];
  const at = new Date(now).toISOString();
  const stmts = [];

  for (const id of ids) {
    const row = byId.get(id);
    if (!row) {
      notFound.push(id);
      continue;
    }
    updatedIds.push(id);
    if (action === "hide") {
      stmts.push(database.prepare("UPDATE feedback SET hidden = 1, updated_at = ? WHERE id = ?").bind(at, id));
      continue;
    }
    if (!reply) {
      stmts.push(
        database.prepare("UPDATE feedback SET status = ?, dup_of = ?, updated_at = ? WHERE id = ?").bind(status, dup, at, id),
      );
    } else if (overwriteReply) {
      stmts.push(
        database.prepare(
          `UPDATE feedback
           SET status = ?, dup_of = ?,
               reply = ?,
               reply_by = CASE WHEN coalesce(reply, '') != ? THEN ? ELSE reply_by END,
               replied_at = CASE WHEN coalesce(reply, '') != ? THEN ? ELSE replied_at END,
               updated_at = ?
           WHERE id = ?`,
        ).bind(status, dup, reply, reply, me.name, reply, at, at, id),
      );
    } else {
      if (Boolean(row.reply && row.reply.trim())) {
        preservedReply.push(id);
      }
      stmts.push(
        database.prepare(
          `UPDATE feedback
           SET status = ?, dup_of = ?,
               reply = CASE WHEN reply IS NULL OR trim(reply) = '' THEN ? ELSE reply END,
               reply_by = CASE WHEN reply IS NULL OR trim(reply) = '' THEN ? ELSE reply_by END,
               replied_at = CASE WHEN reply IS NULL OR trim(reply) = '' THEN ? ELSE replied_at END,
               updated_at = ?
           WHERE id = ?`,
        ).bind(status, dup, reply, me.name, at, at, id),
      );
    }
  }

  if (stmts.length > 0) {
    await database.batch(stmts);
  }

  return {
    ok: true,
    updated_ids: updatedIds,
    skipped: {
      not_found: notFound,
      preserved_reply: preservedReply,
    },
    counts: {
      updated: updatedIds.length,
      not_found: notFound.length,
      preserved_reply: preservedReply.length,
    },
  };
}

// 藏起来（玩家看不到）/ 放出来、没问题（同时记下"看过了，没问题"：不再进「被举报的」）
export async function hideFeedback(env, n, hide, now = Date.now()) {
  await mustExist(env, n);
  await db(env).prepare(`UPDATE feedback SET hidden = ?, ${hide ? "" : "kept = 1, "}updated_at = ? WHERE id = ?`)
    .bind(hide ? 1 : 0, new Date(now).toISOString(), n).run();
}

export async function deleteFeedback(env, n) {
  await mustExist(env, n);
  await db(env).batch([
    db(env).prepare("DELETE FROM feedback_votes WHERE post = ?").bind(n),
    db(env).prepare("DELETE FROM feedback_reports WHERE post = ?").bind(n),
    db(env).prepare("DELETE FROM feedback WHERE id = ?").bind(n),
  ]);
}

// 日志过没过期（存储桶 30 天自动删，按发帖时间算）
export function logExpired(row, now = Date.now()) {
  return now - Date.parse(row.created_at) > LOG_DAYS * 24 * 3600 * 1000;
}

function parseR2Timestamp(value) {
  if (value instanceof Date) {
    const ms = value.getTime();
    return Number.isNaN(ms) ? Number.NaN : ms;
  }
  if (typeof value === "string" && value.trim()) {
    return Date.parse(value);
  }
  return Number.NaN;
}

function isR2ObjectExpired(obj, now) {
  let ts = parseR2Timestamp(obj.uploaded);
  if (!Number.isFinite(ts) && obj.customMetadata?.received) {
    ts = parseR2Timestamp(obj.customMetadata.received);
  }
  return Number.isFinite(ts) && now - ts > LOG_DAYS * 24 * 3600 * 1000;
}

export async function rawLogMeta(env, rawCode, now = Date.now()) {
  const code = normalizeLogCode(rawCode);
  if (!code || !env.LOGS) return null;
  const head = await env.LOGS.head(`${code}.zip`);
  if (!head || isR2ObjectExpired(head, now)) return null;
  const uploadedMs = parseR2Timestamp(head.uploaded);
  const uploadedIso = Number.isFinite(uploadedMs) ? new Date(uploadedMs).toISOString() : "";
  return {
    code,
    size: head.size == null ? null : Number(head.size),
    version: String(head.customMetadata?.version ?? ""),
    received: String(head.customMetadata?.received ?? uploadedIso),
  };
}

export async function rawLogFile(env, rawCode, now = Date.now()) {
  const code = normalizeLogCode(rawCode);
  if (!code || !env.LOGS) return null;
  const object = await env.LOGS.get(`${code}.zip`);
  if (!object || isR2ObjectExpired(object, now)) return null;
  return { code, object };
}

export async function feedbackByLogCode(env, rawCode) {
  const code = normalizeLogCode(rawCode);
  // 此处有意为之 未绑定统计库时仅省略关联反馈摘要 不阻断独立日志元数据查询
  if (!code || !env.STATS) return null;
  return (await env.STATS.prepare(
    "SELECT id, title, status, hidden FROM feedback WHERE UPPER(log_code) = ? ORDER BY id DESC LIMIT 1",
  ).bind(code).first()) ?? null;
}

// 附带的日志：{code, object}；没附、过期了、存储桶里没有了返回 null
export async function logFile(env, n, now = Date.now()) {
  const row = await feedbackPost(env, n);
  return row?.log_code ? rawLogFile(env, row.log_code, now) : null;
}
