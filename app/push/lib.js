// Liverpool FC Tracker alerts (Cloudflare Worker, free plan).
// - Stores browser push sign-ups (endpoint, encryption keys, and which alerts the person wants).
// - Every 15 minutes: checks the site's data.json; a "push" item with a new id goes to everyone (news alerts).
// - Every 5 minutes: ticket sales open to members with 0 credits (data.json "ticketSales"): a heads-up in the
//   24 hours before a sale opens, then "on sale now" when it opens.
// - Every minute while Liverpool are playing: checks ESPN's free match feed and sends team news, goals,
//   red cards and the full-time score to those who want them.
// Alert text is encrypted for each phone (RFC 8291), so only that phone can read it. Nothing personal is stored.
const SITE_ORIGIN = "https://lancerfy.github.io";
const DATA_URL = "https://lancerfy.github.io/lfc-tracker/data.json";
const ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/";
const CONTACT = "https://lancerfy.github.io/lfc-tracker/";
const PUSH_HOSTS = [/^fcm\.googleapis\.com$/, /^android\.googleapis\.com$/, /^updates\.push\.services\.mozilla\.com$/, /^web\.push\.apple\.com$/, /\.notify\.windows\.com$/];
const MAX_SUBS = 300, MAX_BODY = 4096;
const KINDS = ["alerts", "tickets", "lineups", "goals", "reds", "ft"];   // alerts = big news; tickets = sales open to 0-credit members

const b64u = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const fromB64u = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), c => c.charCodeAt(0));
const enc = s => new TextEncoder().encode(s);
const cat = (...a) => { const o = new Uint8Array(a.reduce((n, x) => n + x.length, 0)); let i = 0; for (const x of a) { o.set(x, i); i += x.length; } return o; };

function validEndpoint(e) {
  if (typeof e !== "string" || e.length > 1024) return false;
  let u; try { u = new URL(e); } catch { return false; }
  return u.protocol === "https:" && !u.username && !u.password && !u.port && PUSH_HOSTS.some(r => r.test(u.hostname));
}
function cleanSub(b) {
  if (!b || typeof b !== "object" || !validEndpoint(b.endpoint)) return null;
  const s = { endpoint: b.endpoint, prefs: {} };
  const k = b.keys;
  if (k && typeof k === "object") {
    if (typeof k.p256dh !== "string" || typeof k.auth !== "string" || !/^[A-Za-z0-9_-]{86,88}={0,2}$/.test(k.p256dh) || !/^[A-Za-z0-9_-]{21,24}={0,2}$/.test(k.auth)) return null;
    let p, a; try { p = fromB64u(k.p256dh.replace(/=+$/, "")); a = fromB64u(k.auth.replace(/=+$/, "")); } catch { return null; }
    if (p.length !== 65 || p[0] !== 4 || a.length !== 16) return null;
    s.keys = { p256dh: k.p256dh.replace(/=+$/, ""), auth: k.auth.replace(/=+$/, "") };
  }
  for (const n of KINDS) s.prefs[n] = !(b.prefs && typeof b.prefs === "object" && b.prefs[n] === false);
  return s;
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

// RFC 8291 message encryption (aes128gcm), one record.
async function hkdf(salt, ikm, info, bytes) {
  const k = await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, k, bytes * 8));
}
async function encrypt(keys, text) {
  const ua = fromB64u(keys.p256dh), auth = fromB64u(keys.auth);
  const eph = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  const asPub = new Uint8Array(await crypto.subtle.exportKey("raw", eph.publicKey));
  const uaKey = await crypto.subtle.importKey("raw", ua, { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: uaKey }, eph.privateKey, 256));
  const ikm = await hkdf(auth, shared, cat(enc("WebPush: info\0"), ua, asPub), 32);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const cek = await hkdf(salt, ikm, enc("Content-Encoding: aes128gcm\0"), 16);
  const nonce = await hkdf(salt, ikm, enc("Content-Encoding: nonce\0"), 12);
  const ck = await crypto.subtle.importKey("raw", cek, "AES-GCM", false, ["encrypt"]);
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, ck, cat(enc(text), new Uint8Array([2]))));
  return cat(salt, new Uint8Array([0, 0, 16, 0]), new Uint8Array([65]), asPub, ct);
}

function cors(req) {
  const o = req.headers.get("Origin");
  return o === SITE_ORIGIN ? { "Access-Control-Allow-Origin": o, "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "86400", "Vary": "Origin" } : {};
}
const json = (obj, status, h) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", ...h } });
async function readBody(req) {
  const t = await req.text();
  if (t.length > MAX_BODY) return null;
  try { return JSON.parse(t); } catch { return null; }
}
async function countSubs(env) { let n = 0, cursor; do { const l = await env.SUBS.list({ prefix: "s:", cursor }); n += l.keys.length; cursor = l.list_complete ? null : l.cursor; } while (cursor); return n; }
function readSub(v) { if (!v) return null; if (v[0] !== "{") return { endpoint: v, prefs: {} }; try { return JSON.parse(v); } catch { return null; } }

async function handle(req, env) {
  const url = new URL(req.url), h = cors(req);
  if (req.method === "OPTIONS") return new Response(null, { status: h["Access-Control-Allow-Origin"] ? 204 : 403, headers: h });
  if (req.method === "GET" && url.pathname === "/vapid") return json({ key: publicKey(env) }, 200, h);
  if (req.method === "POST" && (url.pathname === "/subscribe" || url.pathname === "/unsubscribe")) {
    if (!h["Access-Control-Allow-Origin"]) return json({ error: "origin" }, 403, h);
    if (!/^application\/json\b/.test(req.headers.get("Content-Type") || "")) return json({ error: "type" }, 415, h);
    const sub = cleanSub(await readBody(req));
    if (!sub) return json({ error: "bad subscription" }, 400, h);
    const id = await keyId(sub.endpoint);
    if (url.pathname === "/unsubscribe") { await env.SUBS.delete(id); return json({ ok: true }, 200, h); }
    const old = await env.SUBS.get(id), val = JSON.stringify(sub);
    if (old === val) return json({ ok: true }, 200, h);            // nothing changed: save a write
    if (!old && (await countSubs(env)) >= MAX_SUBS) return json({ error: "full" }, 429, h);
    await env.SUBS.put(id, val);
    return json({ ok: true }, 200, h);
  }
  return json({ error: "not found" }, 404, h);
}

async function sendAll(env, kind, msg, fetcher) {
  let sent = 0, removed = 0, cursor;
  const text = JSON.stringify(msg).slice(0, 3000);
  do {
    const l = await env.SUBS.list({ prefix: "s:", cursor });
    for (const k of l.keys) {
      const s = readSub(await env.SUBS.get(k.name));
      if (!s || !validEndpoint(s.endpoint)) { await env.SUBS.delete(k.name); removed++; continue; }
      if (s.prefs && s.prefs[kind] === false) continue;
      if (!s.keys && kind !== "alerts") continue;      // old sign-ups without keys only get the data.json alert
      const headers = { TTL: kind === "alerts" || kind === "tickets" ? "86400" : "900", Urgency: "high", Authorization: await vapidHeader(env, s.endpoint) };
      let body = null;
      if (s.keys) { body = await encrypt(s.keys, text); headers["Content-Encoding"] = "aes128gcm"; headers["Content-Type"] = "application/octet-stream"; }
      else headers["Content-Length"] = "0";
      const res = await fetcher(s.endpoint, { method: "POST", headers, body });
      if (res.status === 404 || res.status === 410) { await env.SUBS.delete(k.name); removed++; } else if (res.ok) sent++;
    }
    cursor = l.list_complete ? null : l.cursor;
  } while (cursor);
  return { sent, removed };
}

async function siteData(fetcher, ttl) {
  const r = await fetcher(DATA_URL + (ttl ? "" : "?t=" + Date.now()), { cf: { cacheTtl: ttl || 0 } });
  return r.ok ? r.json() : null;
}

// ticket and news alerts written into the site's data.json
async function check(env, fetcher = fetch, d = null) {
  d = d || await siteData(fetcher);
  if (!d) return { skipped: "no data" };
  const p = d && d.push;
  if (!p || typeof p.id !== "string" || !p.id) return { skipped: "no alert" };
  const last = await env.SUBS.get("last");
  if (last === p.id) return { skipped: "already sent" };
  await env.SUBS.put("last", p.id);
  if (last === null) return { skipped: "first run" };   // don't re-announce whatever was current at setup
  const s = v => typeof v === "string" ? v : "";
  const r = await sendAll(env, "alerts", { title: s(p.title).slice(0, 80), body: s(p.body).slice(0, 200), url: /^#[a-z]+$/.test(s(p.url)) ? p.url : "", tag: s(p.id).slice(0, 40) }, fetcher);
  return { ...r, id: p.id };
}

// ---- ticket sale alerts (sales a member with 0 credits can get into) ----
const ukTime = t => new Date(t).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Europe/London" }).replace(/\s?([ap])\.?m\.?$/i, (m, x) => x.toLowerCase() + "m");
function saleOk(x) {
  return x && typeof x === "object" && typeof x.id === "string" && /^[a-z0-9-]{1,60}$/.test(x.id) && typeof x.match === "string" && x.match.length > 0
    && typeof x.opens === "string" && !isNaN(Date.parse(x.opens));
}
async function tickets(env, fetcher = fetch, d = null, now = Date.now()) {
  d = d || await siteData(fetcher, 60);
  const S = Array.isArray(d && d.ticketSales) ? d.ticketSales.filter(saleOk).slice(0, 20) : [];
  if (!S.length) return { skipped: "no sales" };
  const s = v => typeof v === "string" ? v : "";
  let sent = 0; const done = [];
  for (const x of S) {
    const t = Date.parse(x.opens);
    const stage = now >= t && now < t + 6 * 36e5 ? "open" : now >= t - 24 * 36e5 && now < t ? "soon" : null;
    if (!stage) continue;
    const key = `t:${x.id}:${stage}`;
    if (await env.SUBS.get(key)) continue;
    if (stage === "soon" && await env.SUBS.get(`t:${x.id}:open`)) continue;
    await env.SUBS.put(key, "1", { expirationTtl: 40 * 86400 });
    const who = s(x.who).slice(0, 90), note = s(x.note).slice(0, 90);
    const msg = stage === "open"
      ? { title: `Tickets on sale now: ${x.match}`.slice(0, 80), body: [who, note].filter(Boolean).join(". ").slice(0, 200) || "Open to members with 0 credits.", url: "#fixtures", tag: ("tix-" + x.id).slice(0, 40) }
      : { title: `Ticket sale opens ${ukTime(t)}`.slice(0, 80), body: [x.match, who, note].filter(Boolean).join(". ").slice(0, 200), url: "#fixtures", tag: ("tix-" + x.id).slice(0, 40) };
    sent += (await sendAll(env, "tickets", msg, fetcher)).sent; done.push(key);
  }
  return { sent, done };
}

// ---- live match alerts ----
const ONE_NAME = { "Alisson Becker": "Alisson" };
const surname = n => { n = String(n || "").trim(); if (ONE_NAME[n]) return ONE_NAME[n]; const p = n.split(/\s+/); let i = p.length - 1; while (i > 0 && /^(van|de|der|den|di|da|le|dos|mac)$/i.test(p[i - 1])) i--; return p.slice(i).join(" "); };
function slot(ab) {   // same rows as the app's pitch: keeper, defence, midfield, attack; left to right
  ab = String(ab || "").toUpperCase();
  const row = ab === "G" || ab === "GK" ? 0 : /^(LB|RB|LWB|RWB|CB|CD|SW)/.test(ab) ? 1 : /^(DM|CDM)/.test(ab) ? 2 : /^(AM|CAM)/.test(ab) ? 4 : /^(F|CF|LF|RF|ST|SS|LW|RW)/.test(ab) ? 5 : 3;
  const side = /-L$/.test(ab) ? 1 : /-R$/.test(ab) ? 3 : /^L/.test(ab) ? 0 : /^R/.test(ab) ? 4 : 2;
  return [row, side];
}
function matchEvents(s, label) {
  const comp = (s.header && s.header.competitions && s.header.competitions[0]) || {};
  const state = ((comp.status || {}).type || {}).state || "pre";
  const cs = comp.competitors || [];
  const home = cs.find(c => c.homeAway === "home") || cs[0] || { team: {} }, away = cs.find(c => c !== home) || { team: {} };
  const nm = c => (c.team && c.team.id === "364") ? "Liverpool" : (c.team && (c.team.shortDisplayName || c.team.displayName)) || "Opponent";
  const tag = "match-" + label;
  const out = [];
  const ros = (s.rosters || []).find(r => r.team && r.team.id === "364");
  const st = ros && (ros.roster || []).filter(p => p.starter);
  if (st && st.length === 11) {
    const rows = [];
    for (const p of st) { const [r, sd] = slot((p.position || {}).abbreviation); (rows[r] = rows[r] || []).push([sd, +p.formationPlace || 0, surname(p.athlete && p.athlete.displayName)]); }
    const xi = rows.filter(Boolean).map(r => r.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]).join(", ")).join("; ");
    out.push({ id: "lu", kind: "lineups", title: `Liverpool team news v ${nm(home.team.id === "364" ? away : home)}`, body: (ros.formation ? ros.formation + ": " : "") + xi, url: "#lineups", tag: tag + "-lu" });
  }
  let prev = [0, 0];
  for (const k of s.keyEvents || []) {
    const typ = ((k.type || {}).type || "").toLowerCase(), t = k.text || "", min = ((k.clock || {}).displayValue || "").trim();
    const who = surname(((k.participants || [])[0] || {}).athlete && k.participants[0].athlete.displayName);
    const team = (k.team && k.team.id === "364") ? "Liverpool" : (k.team && (k.team.shortDisplayName || k.team.displayName)) || "";
    if (typ.startsWith("goal") || typ.includes("penalty---scored") || typ.includes("own-goal") || /^Goal!|^Own Goal/.test(t)) {
      const m = t.match(/([A-Z][^,.!]*?) (\d+), ([A-Z][^,.]*?) (\d+)\./);
      const score = m ? `${m[1]} ${m[2]}–${m[4]} ${m[3]}` : "";
      let ours = team === "Liverpool";
      if (m) { const side = +m[2] > prev[0] ? m[1] : m[3]; ours = side === "Liverpool"; prev = [+m[2], +m[4]]; }
      out.push({ id: "g" + k.id, kind: "goals", title: (ours ? "GOAL! " : "Goal: ") + (score || team), body: `${who || team}${/own/i.test(typ + t) ? " (own goal)" : /pen/i.test(typ) ? " (pen)" : ""} ${min}`.trim(), url: "#lineups", tag });
    } else if (typ.includes("red-card") || typ === "red card" || /shown the red card|second yellow/i.test(t)) {
      out.push({ id: "r" + k.id, kind: "reds", title: `Red card: ${who || "player"} (${team || "?"})`, body: `${min} ${t}`.trim().slice(0, 160), url: "#lineups", tag: tag + "-r" + k.id });
    }
  }
  if (state === "post") {
    const sc = `${nm(home)} ${home.score ?? "?"}–${away.score ?? "?"} ${nm(away)}`;
    const goals = out.filter(e => e.kind === "goals").map(e => e.body).join(", ");
    out.push({ id: "ft", kind: "ft", title: `Full-time: ${sc}`, body: goals || "No goals.", url: "#lineups", tag });
  }
  return { state, events: out };
}

async function live(env, fetcher = fetch, d = null, now = Date.now()) {
  d = d || await siteData(fetcher, 60);
  const fx = ((d && d.fixtures) || []).find(f => f && f.ko && f.espn && f.espn.id && now > Date.parse(f.ko) - 75 * 60e3 && now < Date.parse(f.ko) + 3.5 * 36e5);
  if (!fx) return { skipped: "no game on" };
  const lg = /^[a-z0-9.]+$/.test(fx.espn.league || "") ? fx.espn.league : "all";
  const r = await fetcher(`${ESPN}${lg}/summary?event=${encodeURIComponent(fx.espn.id)}`);
  if (!r.ok) return { skipped: "espn " + r.status };
  const { state, events } = matchEvents(await r.json(), String(fx.espn.id));
  const key = "m:" + fx.espn.id, seenRaw = await env.SUBS.get(key);
  const seen = new Set(seenRaw ? JSON.parse(seenRaw) : []);
  const fresh = events.filter(e => !seen.has(e.id));
  if (!fresh.length) return { state, sent: 0 };
  // joining part-way through (e.g. right after setup): note what already happened, only alert from now on
  const quiet = !seenRaw && state !== "pre" && events.some(e => e.kind === "goals" || e.kind === "ft");
  let sent = 0;
  for (const e of fresh) { seen.add(e.id); if (!quiet) sent += (await sendAll(env, e.kind, { title: e.title, body: e.body, url: e.url, tag: e.tag }, fetcher)).sent; }
  await env.SUBS.put(key, JSON.stringify([...seen]), { expirationTtl: 7 * 86400 });
  return { state, sent, events: fresh.map(e => e.id), quiet };
}

async function scheduled(env, when = Date.now(), fetcher = fetch) {
  const out = {};
  try { out.live = await live(env, fetcher, null, when); } catch (e) { out.live = String(e); }
  if (new Date(when).getUTCMinutes() % 15 === 0) { try { out.alerts = await check(env, fetcher); } catch (e) { out.alerts = String(e); } }
  if (new Date(when).getUTCMinutes() % 5 === 0) { try { out.tickets = await tickets(env, fetcher, null, when); } catch (e) { out.tickets = String(e); } }
  return out;
}

export { handle, check, live, tickets, scheduled, matchEvents, encrypt, validEndpoint, cleanSub, json, cors };
