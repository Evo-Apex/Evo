// 选手设置的投稿、公开查询与后台审核。公开值按字段选取最新的已审核来源。
import { cleanText } from "../stats/feedback.js";

export const PLAYER_ID = /^[0-9a-f]{8}$/;
const REVIEW = { approve: ["pending", "approved"], reject: ["pending", "rejected"], hide: ["approved", "hidden"] };
const SOURCE_DOMAINS = ["bilibili.com", "b23.tv", "douyu.com", "huya.com", "douyin.com"];
const MAX_PENDING = 20;
const OPTICS = [1, 2, 3, 4, 6, 8, 10];
const TOGGLE = { off: "关闭", on: "开启" };
const TIERS = Object.fromEntries(Array.from({ length: 8 }, (_, i) => [String(i + 1), String(i + 1)]));

const range = (key, label, min, max, kind = "number") => ({ key, label, kind, min, max });
const choice = (key, label, options) => ({ key, label, kind: "choice", options });
const grouped = (group, fields) => fields.map((field) => ({ ...field, group }));
const fov = range("fov", "游戏内视野（FOV）", 70, 110, "integer");
const perOptic = choice("per_optic", "逐倍镜设置", TOGGLE);
const optics = (prefix, label, min, max, kind) => OPTICS.map((x) => range(`${prefix}${x}x`, `${x} 倍镜${label}`, min, max, kind));

export const FIELDS = {
  mnk: [
    fov,
    range("dpi", "鼠标 DPI", 1, 100000, "integer"),
    range("hipfire", "鼠标灵敏度", 0.1, 20),
    range("ads", "瞄准灵敏度倍率", 0.1, 10),
    ...grouped("逐倍镜", [perOptic, ...optics("optic_", "倍率", 0.1, 10)]),
  ],
  controller: [
    fov,
    range("look", "视角灵敏度", 1, 8, "integer"),
    choice("ads", "瞄准灵敏度", { same: "与视角相同", ...TIERS }),
    choice("curve", "响应曲线", { classic: "经典", steady: "稳定", fine_aim: "精准", high_velocity: "快速", linear: "线性" }),
    choice("deadzone", "视角死区", { none: "无", small: "小", large: "大" }),
    ...grouped("逐倍镜", [perOptic, ...optics("optic_", "灵敏度", 1, 8, "integer")]),
    ...grouped("高级视角控制", [
      choice("alc", "高级视角控制（ALC）", TOGGLE),
      range("alc_deadzone", "死区（%）", 0, 100),
      range("alc_outer_threshold", "外部阈值（%）", 0, 100),
      range("alc_response_curve", "响应曲线", 0, 20),
      range("alc_yaw", "左右转向速度", 0, 500),
      range("alc_pitch", "上下转向速度", 0, 500),
      range("alc_ads_yaw", "瞄准时左右转向速度", 0, 500),
      range("alc_ads_pitch", "瞄准时上下转向速度", 0, 500),
    ]),
    ...grouped("高级逐倍镜", [
      choice("alc_per_optic", "ALC 逐倍镜设置", TOGGLE),
      ...optics("alc_optic_", "ALC 倍率", 0.1, 10),
    ]),
  ],
};

export function sourceUrl(raw) {
  if (typeof raw !== "string") return null;
  const text = raw.trim();
  if (text.length > 1200 || /[\p{Cc}\s\\]/u.test(text)) return null;
  // 先查原始域名。URL 会省掉显式的 443 端口，单查 URL.port 会放过它。
  const host = /^https:\/\/((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,})(?=[/?#]|$)/i.exec(text)?.[1].toLowerCase();
  if (!host || !SOURCE_DOMAINS.some((domain) => host === domain || host.endsWith(`.${domain}`))) return null;
  try {
    const url = new URL(text).href;
    return url.length <= 1200 ? url : null;
  } catch {
    return null;
  }
}

function validDate(value, now) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  const todayInBeijing = new Date(now + 8 * 60 * 60 * 1000).toISOString().slice(0, 10);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value && value <= todayInBeijing;
}

function validValue(field, value) {
  if (!field) return false;
  if (field.kind === "choice") return typeof value === "string" && Object.hasOwn(field.options, value);
  return Number.isFinite(value) && value >= field.min && value <= field.max
    && (field.kind !== "integer" || Number.isInteger(value));
}

const PUBLIC = "p.review = 'approved' AND COALESCE(a.banned, 0) = 0";

export async function publicPlayers(env) {
  const { results } = await env.DB.prepare(
    `SELECT DISTINCT p.player_id, p.input FROM player_settings p LEFT JOIN authors a ON a.account_id = p.account_id
      WHERE ${PUBLIC} ORDER BY p.player_id, p.input DESC`,
  ).all();
  const players = {};
  for (const { player_id, input } of results) (players[player_id] ??= []).push(input);
  return { ok: true, players };
}

export async function publicSettings(env, playerId) {
  const { results } = await env.DB.prepare(
    `WITH ranked AS (
        SELECT p.input, f.key AS field_key, f.value, p.source_url, p.source_date, p.source_time,
          ROW_NUMBER() OVER (PARTITION BY p.input, f.key ORDER BY p.source_date DESC, p.id DESC) AS position
        FROM player_settings p JOIN json_each(p.values_json) f
        LEFT JOIN authors a ON a.account_id = p.account_id
        WHERE ${PUBLIC} AND p.player_id = ?
      )
      SELECT input, field_key, value, source_url, source_date, source_time FROM ranked WHERE position = 1`,
  ).bind(playerId).all();
  const settings = { mnk: {}, controller: {} };
  for (const { input, field_key, ...value } of results) settings[input][field_key] = value;
  return { ok: true, settings, fields: FIELDS };
}

function submission(row, showAccount = false) {
  const { account_id, values_json, ...fields } = row;
  return { ...fields, values: JSON.parse(values_json), ...(showAccount ? { account_id } : {}) };
}

export async function mine(env, accountId) {
  const { results } = await env.DB.prepare(
    "SELECT * FROM player_settings WHERE account_id = ? ORDER BY (review = 'pending') DESC, id DESC LIMIT 200",
  ).bind(accountId).all();
  return { ok: true, submissions: results.map((row) => submission(row)) };
}

export async function submit(env, accountId, body) {
  if (!body) return { error: "bad_request" };
  const { player_id, input, values, source_date } = body;
  if (typeof player_id !== "string" || !PLAYER_ID.test(player_id)) return { error: "bad_player" };
  if (typeof input !== "string" || !Object.hasOwn(FIELDS, input)) return { error: "bad_input" };
  if (!values || typeof values !== "object" || Array.isArray(values)) return { error: "bad_values" };
  const entries = Object.entries(values);
  if (!entries.length || !entries.every(([key, value]) => validValue(FIELDS[input].find((field) => field.key === key), value))) {
    return { error: "bad_values" };
  }
  const source = sourceUrl(body.source_url);
  if (!source) return { error: "bad_source_url" };
  const now = Date.now();
  if (!validDate(source_date, now)) return { error: "bad_source_date" };
  const sourceTime = body.source_time === undefined ? "" : body.source_time;
  if (typeof sourceTime !== "string" || (sourceTime && !/^(?:\d{2}:[0-5]\d|\d{1,3}):[0-5]\d$/.test(sourceTime))) {
    return { error: "bad_source_time" };
  }
  const encoded = JSON.stringify(Object.fromEntries(Object.keys(values).sort().map((key) => [key, values[key]])));
  const evidence = [accountId, player_id, input, encoded, source, source_date, sourceTime];
  // 备用线路可能重发同一份稿件，数据库唯一索引保证只保存一次。
  const row = await env.DB.prepare(
    "INSERT INTO player_settings (account_id, player_id, input, values_json, source_url, source_date, source_time, created_at) "
    + "SELECT ?, ?, ?, ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM player_settings WHERE account_id = ? AND review = 'pending') < ? "
    + "ON CONFLICT DO NOTHING RETURNING *",
  ).bind(...evidence, now, accountId, MAX_PENDING).first();
  const saved = row ?? await env.DB.prepare(
    "SELECT * FROM player_settings WHERE account_id = ? AND player_id = ? AND input = ? AND values_json = ? "
    + "AND source_url = ? AND source_date = ? AND source_time = ? AND review IN ('pending', 'approved')",
  ).bind(...evidence).first();
  return saved ? { ok: true, submission: submission(saved) } : { error: "too_many_pending", status: 409, max: MAX_PENDING };
}

export async function withdraw(env, accountId, id) {
  const gone = await env.DB.prepare("DELETE FROM player_settings WHERE id = ? AND account_id = ? AND review = 'pending'")
    .bind(id, accountId).run();
  if (gone.meta.changes) return "";
  const row = await env.DB.prepare("SELECT account_id FROM player_settings WHERE id = ?").bind(id).first();
  if (!row) return "not_found";
  return row.account_id === accountId ? "not_pending" : "not_yours";
}

export async function adminGet(env, id) {
  const row = await env.DB.prepare("SELECT * FROM player_settings WHERE id = ?").bind(id).first();
  return row ? submission(row, true) : null;
}

export const ADMIN_PAGE_SIZE = 200;

export async function adminList(env, review = "pending", page = null) {
  const { results } = await env.DB.prepare(
    `SELECT * FROM player_settings WHERE review = ? ORDER BY id ${review === "pending" ? "ASC" : "DESC"} LIMIT ? OFFSET ?`,
  ).bind(review, ADMIN_PAGE_SIZE + (page === null ? 0 : 1), ((page ?? 1) - 1) * ADMIN_PAGE_SIZE).all();
  return results.map((row) => submission(row, true));
}

export async function adminReview(env, id, action, reason = "") {
  if (!Object.hasOwn(REVIEW, action)) return false;
  const [before, after] = REVIEW[action];
  const note = action === "approve" ? "" : cleanText(reason, 120);
  if (note === null) return false;
  const result = await env.DB.prepare("UPDATE player_settings SET review = ?, review_reason = ? WHERE id = ? AND review = ?")
    .bind(after, note, id, before).run();
  return result.meta.changes > 0;
}
