// Liverpool FC Tracker alerts (Cloudflare Worker, free plan).
// Stores browser push sign-ups and, every 15 minutes, checks the site's data.json. When its "push"
// item has a new id, it pings every signed-up phone. The ping carries no data: the phone's app fetches
// the alert text from data.json itself, so nothing personal or secret passes through here.
const SITE_ORIGIN = "https://lancerfy.github.io";
const DATA_URL = "https://lancerfy.github.io/lfc-tracker/data.json";
const CONTACT = "https://lancerfy.github.io/lfc-tracker/";
const PUSH_HOSTS = [/^fcm\.googleapis\.com$/, /^android\.googleapis\.com$/, /^updates\.push\.services\.mozilla\.com$/, /^web\.push\.apple\.com$/, /\.notify\.windows\.com$/];
const MAX_SUBS = 300, MAX_BODY = 4096;

const b64u = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const fromB64u = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), c => c.charCodeAt(0));
const enc = s => new TextEncoder().encode(s);

function validEndpoint(e) {
  if (typeof e !== "string" || e.length > 1024) return false;
  let u; try { u = new URL(e); } catch { return false; }
  return u.protocol === "https:" && !u.username && !u.password && !u.port && PUSH_HOSTS.some(r => r.test(u.hostname));
}
async function keyId(endpoint) { return "s:" + b64u(await crypto.subtle.digest("SHA-256", enc(endpoint))).slice(0, 32); }

function jwk(env) { const k = JSON.parse(env.VAPID_JWK); if (!k.d || !k.x || !k.y) throw new Error("bad key"); return k; }
function publicKey(env) { const k = jwk(env); return b64u(new Uint8Array([4, ...fromB64u(k.x), ...fromB64u(k.y)])); }
async function vapidHeader(env, endpoint) {
  const k = jwk(env);
  const key = await crypto.subtle.importKey("jwk", { kty: "EC", crv: "P-256", d: k.d, x: k.x, y: k.y }, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const head = b64u(enc(JSON.stringify({ typ: "JWT", alg: "ES256" })));
  const body = b64u(enc(JSON.stringify({ aud: new URL(endpoint).origin, exp: Math.floor(Date.now() / 1000) + 12 * 3600, sub: CONTACT })));
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, enc(head + "." + body));
  return `vapid t=${head}.${body}.${b64u(sig)}, k=${publicKey(env)}`;
}

function cors(req) {
  const o = req.headers.get("Origin");
  return o === SITE_ORIGIN ? { "Access-Control-Allow-Origin": o, "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "86400", "Vary": "Origin" } : {};
}
const json = (obj, status, h) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", ...h } });

async function readEndpoint(req) {
  const t = await req.text();
  if (t.length > MAX_BODY) return null;
  try { const b = JSON.parse(t); return validEndpoint(b && b.endpoint) ? b.endpoint : null; } catch { return null; }
}
async function countSubs(env) { let n = 0, cursor; do { const l = await env.SUBS.list({ prefix: "s:", cursor }); n += l.keys.length; cursor = l.list_complete ? null : l.cursor; } while (cursor); return n; }

async function handle(req, env) {
  const url = new URL(req.url), h = cors(req);
  if (req.method === "OPTIONS") return new Response(null, { status: h["Access-Control-Allow-Origin"] ? 204 : 403, headers: h });
  if (req.method === "GET" && url.pathname === "/vapid") return json({ key: publicKey(env) }, 200, h);
  if (req.method === "POST" && (url.pathname === "/subscribe" || url.pathname === "/unsubscribe")) {
    if (!h["Access-Control-Allow-Origin"]) return json({ error: "origin" }, 403, h);
    if (!/^application\/json\b/.test(req.headers.get("Content-Type") || "")) return json({ error: "type" }, 415, h);
    const ep = await readEndpoint(req);
    if (!ep) return json({ error: "bad subscription" }, 400, h);
    const id = await keyId(ep);
    if (url.pathname === "/unsubscribe") { await env.SUBS.delete(id); return json({ ok: true }, 200, h); }
    if (!(await env.SUBS.get(id)) && (await countSubs(env)) >= MAX_SUBS) return json({ error: "full" }, 429, h);
    await env.SUBS.put(id, ep);
    return json({ ok: true }, 200, h);
  }
  return json({ error: "not found" }, 404, h);
}

async function check(env, fetcher = fetch) {
  const r = await fetcher(DATA_URL + "?t=" + Date.now(), { cf: { cacheTtl: 0 } });
  if (!r.ok) return { skipped: "data " + r.status };
  const d = await r.json();
  const p = d && d.push;
  if (!p || typeof p.id !== "string" || !p.id) return { skipped: "no alert" };
  const last = await env.SUBS.get("last");
  if (last === p.id) return { skipped: "already sent" };
  await env.SUBS.put("last", p.id);
  if (last === null) return { skipped: "first run" };   // don't re-announce whatever was current at setup
  let sent = 0, removed = 0, cursor;
  do {
    const l = await env.SUBS.list({ prefix: "s:", cursor });
    for (const k of l.keys) {
      const ep = await env.SUBS.get(k.name);
      if (!ep || !validEndpoint(ep)) { await env.SUBS.delete(k.name); removed++; continue; }
      const res = await fetcher(ep, { method: "POST", headers: { TTL: "86400", Urgency: "high", "Content-Length": "0", Authorization: await vapidHeader(env, ep) } });
      if (res.status === 404 || res.status === 410) { await env.SUBS.delete(k.name); removed++; } else if (res.ok) sent++;
    }
    cursor = l.list_complete ? null : l.cursor;
  } while (cursor);
  return { sent, removed, id: p.id };
}

export { handle, check, validEndpoint, json, cors };
