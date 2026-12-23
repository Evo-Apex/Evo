// 分块流式限长表单读取的回归测试。由 test.mjs 运行。
// 覆盖 readFields（/players/add、/feedback/:id/save）、readForm（/members/invite）与 /logo/upload
// 在省略 Content-Length 时的超限流取消与合法分块兼容。

import worker from "./worker.js";
import { hash, newToken, update } from "./auth.js";
import { PLAYERS } from "./data.js";
import { TEAMS, sha16 } from "./logos.js";
import { DAY, FakeBucket, ORIGIN, check, makeBrowser } from "./testkit.mjs";

const now = Date.now();
const env = { DATA: new FakeBucket(), PUBLIC: new FakeBucket() };
const browser = () => makeBrowser(env, () => now);

async function join(name, role, publish = false) {
  const token = newToken();
  const h = await hash(token);
  await update(env.DATA, (data) => {
    data.invites.push({
      id: Math.random().toString(16).slice(2, 10).padEnd(8, "0"),
      h,
      name,
      role,
      publish,
      created: now,
      createdBy: "命令行",
      expires: now + 7 * DAY,
    });
  });
  const b = browser();
  await b.post(`/join/${token}`);
  return b;
}

function makeChunkedStream(chunks) {
  let index = 0;
  const state = { pulledBytes: 0, cancelled: false };
  const stream = new ReadableStream({
    pull(controller) {
      if (index >= chunks.length) {
        controller.close();
        return;
      }
      const chunk = chunks[index++];
      state.pulledBytes += chunk.byteLength;
      controller.enqueue(chunk);
    },
    cancel() {
      state.cancelled = true;
    },
  }, { highWaterMark: 0 });
  return { stream, state };
}

function makeOversizedStream(totalBytes, chunkSize = 16 * 1024, prefix = "") {
  const chunks = [];
  if (prefix) chunks.push(new TextEncoder().encode(prefix));
  let remaining = totalBytes;
  while (remaining > 0) {
    const size = Math.min(chunkSize, remaining);
    chunks.push(new Uint8Array(size).fill(0x61));
    remaining -= size;
  }
  return makeChunkedStream(chunks);
}

function webp(w, h) {
  const b = new Uint8Array(64);
  const text = (i, s) => b.set([...s].map((c) => c.charCodeAt(0)), i);
  text(0, "RIFF");
  text(8, "WEBP");
  text(12, "VP8X");
  b.set([(w - 1) & 255, ((w - 1) >> 8) & 255, (w - 1) >> 16, (h - 1) & 255, ((h - 1) >> 8) & 255, (h - 1) >> 16], 24);
  return b;
}

const admin = await join("管理员", "admin", true);
const editor = await join("编辑", "editor");

// ---------- 1. readFields：POST /players/add 超限分块流 ----------
{
  const { stream, state } = makeOversizedStream(256 * 1024, 16 * 1024, "name=A&team=T&platform=douyu&room=123&table=");
  const req = new Request(`${ORIGIN}/players/add`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: editor.jar.cookie,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  const text = await res.text();
  check("POST /players/add 无 Content-Length 256 KiB 分块流 → 400 且立即取消",
    res.status === 400 && state.cancelled === true && state.pulledBytes <= 64 * 1024 + 16 * 1024 && text.includes("提交的内容太长了"));
}

// ---------- 2. readFields：合法小体积无 Content-Length 分块表单 ----------
{
  const payload = new TextEncoder().encode("name=ChunkPro&team=ChunkTeam&platform=douyu&room=998877");
  const { stream, state } = makeChunkedStream([payload.slice(0, 20), payload.slice(20)]);
  const req = new Request(`${ORIGIN}/players/add`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: editor.jar.cookie,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  check("POST /players/add 合法小体积分块流 → 303 且正常写入",
    res.status === 303 && res.headers.get("Location") === "/players?ok=added" && !state.cancelled
    && env.DATA.json(PLAYERS, '{"items":[]}').items.some((p) => p.name === "ChunkPro" && p.team === "ChunkTeam"));
}

// ---------- 3. readForm：POST /members/invite 超限分块流 ----------
{
  const { stream, state } = makeOversizedStream(256 * 1024, 16 * 1024, "role=editor&name=");
  const req = new Request(`${ORIGIN}/members/invite`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: admin.jar.cookie,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  const text = await res.text();
  check("POST /members/invite 无 Content-Length 256 KiB 分块流 → 400 且立即取消",
    res.status === 400 && state.cancelled === true && state.pulledBytes <= 64 * 1024 + 16 * 1024 && text.includes("提交的内容太长了"));
}

// ---------- 4. /logo/upload：512 KiB 无 Content-Length 分块 multipart/form-data ----------
{
  const boundary = "----EvoLogoOverflowBoundary";
  const prefix = `--${boundary}\r\nContent-Disposition: form-data; name="team"\r\n\r\nChunkTeam\r\n`
    + `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="big.webp"\r\nContent-Type: image/webp\r\n\r\n`;
  const { stream, state } = makeOversizedStream(512 * 1024, 16 * 1024, prefix);
  const req = new Request(`${ORIGIN}/logo/upload`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: editor.jar.cookie,
      "Content-Type": `multipart/form-data; boundary=${boundary}`,
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  const text = await res.text();
  check("POST /logo/upload 无 Content-Length 512 KiB 分块流 → 400 且立即取消",
    res.status === 400 && state.cancelled === true && state.pulledBytes <= 200 * 1024 + 16 * 1024 && text.includes("图片太大了"));
}

// ---------- 5. /logo/upload：合法小体积无 Content-Length 分块 multipart/form-data ----------
{
  const boundary = "----EvoLogoValidBoundary";
  const img = webp(192, 100);
  const head = new TextEncoder().encode(
    `--${boundary}\r\nContent-Disposition: form-data; name="team"\r\n\r\nChunkTeam\r\n`
    + `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="logo.webp"\r\nContent-Type: image/webp\r\n\r\n`,
  );
  const tail = new TextEncoder().encode(`\r\n--${boundary}--\r\n`);
  const { stream, state } = makeChunkedStream([head, img.slice(0, 24), img.slice(24), tail]);
  const req = new Request(`${ORIGIN}/logo/upload`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: editor.jar.cookie,
      "Content-Type": `multipart/form-data; boundary=${boundary}`,
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  const expectedFile = `${await sha16(img)}.webp`;
  check("POST /logo/upload 合法小体积分块 multipart → 303 且二进制文件完好保存",
    res.status === 303 && !state.cancelled && env.DATA.json(TEAMS, '{"items":{}}').items.ChunkTeam?.logo === expectedFile
    && env.PUBLIC.objects.has(`esports/logos/${expectedFile}`));
}

// ---------- 6. /feedback/:id/save：readFields 抛出 Refuse 返回 400 ----------
{
  const { stream, state } = makeOversizedStream(256 * 1024, 16 * 1024, "back=view%3Dopen&reply=");
  const req = new Request(`${ORIGIN}/feedback/1/save`, {
    method: "POST",
    headers: {
      Origin: ORIGIN,
      Cookie: editor.jar.cookie,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: stream,
    duplex: "half",
  });
  const res = await worker.fetch(req, env, {});
  check("POST /feedback/1/save 无 Content-Length 超限分块流 → 400 且立即取消",
    res.status === 400 && state.cancelled === true && state.pulledBytes <= 64 * 1024 + 16 * 1024);
}
