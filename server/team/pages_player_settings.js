// 后台审核赛事页的选手设置投稿。
import { FIELDS, sourceUrl } from "../community/player_settings.js";
import { can } from "./auth.js";
import { isoBeijing, settingsPlayerId } from "./esports.js";
import { escape, layout } from "./pages.js";

export const VIEWS = { pending: "待审", approved: "已通过", rejected: "未通过", hidden: "已隐藏" };
const STATUS_CLASS = { pending: "fb-warn", approved: "fb-done", rejected: "fb-quiet", hidden: "fb-quiet" };
const OK = { approve: "已通过，玩家可以看到这条设置。", reject: "已标为未通过。", hide: "已隐藏这条设置。" };

function item(row, player, editable, view, page) {
  const source = sourceUrl(row.source_url);
  const values = (Object.hasOwn(FIELDS, row.input) ? FIELDS[row.input] : [])
    .filter(({ key }) => Object.hasOwn(row.values, key))
    .map(({ key, label, group, options }) => {
      const value = row.values[key];
      return `${escape(group ? `${group} ${label}` : label)} ${escape(options && Object.hasOwn(options, value) ? options[value] : value)}`;
    });
  const path = `/player-settings/${escape(row.id)}`;
  const back = `<input type="hidden" name="back" value="${view}"><input type="hidden" name="page" value="${page}">`;
  const button = (action, text, style) => `<form method="post" action="${path}/${action}">${back}
    <button class="btn ${style}" type="submit">${text}</button></form>`;
  let actions = "";
  if (editable && row.review === "pending") {
    actions = `${settingsPlayerId(player ?? {}) && source ? button("approve", "通过", "btn-primary") : ""}
      <details class="act"><summary class="btn btn-quiet">不通过</summary>
        <div class="panel panel-start"><form method="post" action="${path}/reject">${back}
          <label class="field">退回原因（仅投稿人和审核员可见，选填）<input class="input" name="reason" maxlength="120"></label>
          <button class="btn btn-danger btn-wide" type="submit">确认不通过</button>
        </form></div></details>`;
  } else if (editable && row.review === "approved") {
    actions = button("hide", "隐藏", "btn-quiet");
  }
  return `<li class="row fb-item" id="s${escape(row.id)}"><div class="row-main">
    <div class="row-name"><b>${escape(player?.name ?? "选手已不在名单中")}</b>
      <span class="mono muted">${escape(row.player_id)}</span><span class="badge ${STATUS_CLASS[row.review]}">${VIEWS[row.review]}</span></div>
    <p class="small">${row.input === "mnk" ? "键鼠" : "手柄"} · 投稿 #${escape(row.id)} · ${escape(isoBeijing(row.created_at).slice(0, 16).replace("T", " "))}（北京时间）</p>
    <p class="fb-text">${values.join(" · ") || "没有可识别的设置。"}</p>
    <p class="small">${source ? `<a href="${escape(source)}" target="_blank" rel="noopener noreferrer">查看投稿来源</a>` : "来源链接无效"}
      · ${escape(row.source_date)}${row.source_time ? ` · ${escape(row.source_time)}` : ""}</p>
    ${editable && row.review_reason ? `<p class="fb-text small muted">退回原因 · ${escape(row.review_reason)}</p>` : ""}
    ${actions ? `<div class="fb-actions">${actions}</div>` : ""}
  </div></li>`;
}

export function playerSettingsPage(me, { rows, players, view, page, hasNext, ok = "", error = "" }) {
  const roster = new Map(players.map((player) => [player.id, player]));
  const tabs = Object.entries(VIEWS).map(([key, label]) => `<a href="/player-settings?view=${key}"${key === view ? ' aria-current="page"' : ""}>${label}</a>`);
  const pageLink = (number, label) => `<a class="btn btn-quiet" href="/player-settings?view=${view}&amp;page=${number}">${label}</a>`;
  return layout({ title: "选手设置", me, current: "player-settings", body: `
<section class="card stack">
  <div class="title-row"><h1>选手设置</h1></div>
  ${error ? `<p class="note note-error" role="alert">${escape(error)}</p>` : ""}
  ${Object.hasOwn(OK, ok) ? `<p class="note note-ok" role="status">${OK[ok]}</p>` : ""}
  <nav class="tabs" aria-label="审核状态">${tabs.join("")}</nav>
  ${rows.length ? `<ul class="list">${rows.map((row) => item(row, roster.get(row.player_id), can(me, "edit"), view, page)).join("")}</ul>`
    : '<p class="muted">这个状态下没有投稿。</p>'}
  ${page > 1 || hasNext ? `<nav class="fb-actions" aria-label="投稿分页">
    ${page > 1 ? pageLink(page - 1, "上一页") : ""}<span class="small muted">第 ${page} 页</span>
    ${hasNext ? pageLink(page + 1, "下一页") : ""}</nav>` : ""}
</section>` });
}
