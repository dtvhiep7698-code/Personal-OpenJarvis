// Jarvis Zalo relay: a tiny always-on mailbox on Cloudflare Workers (free plan).
//
// Zalo does not keep messages for a bot that is offline, so Zalo's webhook points
// here instead. Every message from your own Zalo account is stored in D1. The PC
// pulls them every few seconds while it is on, and right after it wakes up.
// While the PC is off, the relay answers once (at most every 10 minutes) that
// Jarvis is offline and the message was saved.
//
// Secrets (set by connect_relay.py): BOT_TOKEN, ZALO_SECRET, PC_KEY, OWNER_CHAT.

const OFFLINE_AFTER_MS = 30_000;     // PC counts as off when it has not pulled for 30 s
const NOTICE_EVERY_MS = 10 * 60_000; // offline notice at most every 10 minutes
const OFFLINE_TEXT =
  "🌙 Máy tính của Jarvis đang tắt hoặc đang ngủ. Tin nhắn của bạn đã được lưu, " +
  "Jarvis sẽ trả lời ngay khi máy bật lại.";

async function getState(env) {
  const { results } = await env.DB.prepare("SELECT k, v FROM state").all();
  return Object.fromEntries(results.map((r) => [r.k, r.v]));
}

const setState = (env, k, v) =>
  env.DB.prepare("INSERT INTO state (k, v) VALUES (?1, ?2) ON CONFLICT(k) DO UPDATE SET v = ?2").bind(k, String(v));

async function sendZalo(env, chatId, text) {
  try {
    await fetch(`https://bot-api.zaloplatforms.com/bot${env.BOT_TOKEN}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, text }),
    });
  } catch (_) { /* best effort */ }
}

async function onZalo(req, env) {
  // Always answer 200 so Zalo's webhook check passes; only store authentic events.
  if (req.headers.get("X-Bot-Api-Secret-Token") !== env.ZALO_SECRET) return Response.json({ ok: true });
  let body;
  try { body = await req.json(); } catch (_) { return Response.json({ ok: true }); }
  const ev = body.result || body;
  const m = ev.message || {};
  const chat = String((m.chat || {}).id || "");
  if (!chat || chat !== env.OWNER_CHAT) return Response.json({ ok: true }); // strangers are ignored
  await env.DB.prepare(
    "INSERT OR IGNORE INTO inbox (message_id, chat_id, event, text, date) VALUES (?1, ?2, ?3, ?4, ?5)",
  ).bind(String(m.message_id || crypto.randomUUID()), chat, ev.event_name || "", m.text || "", Number(m.date) || Date.now()).run();

  const st = await getState(env), now = Date.now();
  if (now - Number(st.last_seen || 0) > OFFLINE_AFTER_MS && now - Number(st.notified || 0) > NOTICE_EVERY_MS) {
    await setState(env, "notified", now).run();
    await sendZalo(env, chat, OFFLINE_TEXT);
  }
  return Response.json({ ok: true });
}

async function onPull(req, env, url) {
  if (req.headers.get("Authorization") !== `Bearer ${env.PC_KEY}`) return new Response("forbidden", { status: 403 });
  const ack = Number(url.searchParams.get("ack") || 0);
  const steps = [setState(env, "last_seen", Date.now())];
  if (ack > 0) steps.push(env.DB.prepare("DELETE FROM inbox WHERE id <= ?1").bind(ack));
  steps.push(env.DB.prepare("SELECT id, message_id, chat_id, event, text, date FROM inbox ORDER BY id LIMIT 20"));
  const out = await env.DB.batch(steps);
  return Response.json({ ok: true, messages: out[out.length - 1].results });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "POST" && url.pathname === "/zalo") return onZalo(req, env);
    if (req.method === "GET" && url.pathname === "/pull") return onPull(req, env, url);
    if (url.pathname === "/") return new Response("Jarvis relay is running.");
    return new Response("not found", { status: 404 });
  },
};
