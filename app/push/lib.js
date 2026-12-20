// Liverpool FC Tracker alerts (Cloudflare Worker, free plan).
// - Stores browser push sign-ups (endpoint, encryption keys, and which alerts the person wants).
// - Every 15 minutes: checks the site's data.json; a "push" item with a new id goes to everyone (news alerts).
// - Every 5 minutes: ticket sales open to members with 0 credits (data.json "ticketSales"): a heads-up in the
//   24 hours before a sale opens, then "on sale now" when it opens.
// - Every minute while Liverpool are playing: checks ESPN's free match feed and sends team news, goals,
//   red cards and the full-time score to those who want them.
// Alert text is encrypted for each phone (RFC 8291), so only that phone can read it. Nothing personal is stored.
import { healthTick, health, noteFt, noteXi } from "./health.js";
const SITE_ORIGIN = "https://lancerfy.github.io";
const DATA_URL = "https://lancerfy.github.io/lfc-tracker/data.json";
const ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/";
const CONTACT = "https://lancerfy.github.io/lfc-tracker/";
const PUSH_HOSTS = [/^fcm\.googleapis\.com$/, /^android\.googleapis\.com$/, /^updates\.push\.services\.mozilla\.com$/, /^web\.push\.apple\.com$/, /\.notify\.windows\.com$/];
const MAX_SUBS = 300, MAX_BODY = 4096;
const KINDS = ["alerts", "tickets", "fixtures", "lineups", "goals", "reds", "ft"];   // alerts = big news; tickets = sales open to 0-credit members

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

// ---------- Predictor game: private family leagues, no accounts ----------
// A league is joined by link with a nickname. Each device gets a random secret token (only its SHA-256 is
// stored). Picks are Liverpool's score first, e.g. [2, 1] = Liverpool 2, opponents 1, and lock at kick-off.
// 3 points for the exact score, 1 for the right result. The app's own prediction plays along as "The app".
// KV keys: pl:<league> league, pp:<league>:<player> that player's picks, pr:<espn id> final score,
//          pm:<espn id> match details and the app's pick (saved every 15 minutes until kick-off).
const MAX_LEAGUES = 200, MAX_PLAYERS = 20;
const NICK = /^[\p{L}\p{N}][\p{L}\p{N} .'_-]{0,15}$/u, LNAME = /^[\p{L}\p{N}][\p{L}\p{N} .'&!_-]{0,29}$/u;
const rid = n => { const a = crypto.getRandomValues(new Uint8Array(n)), c = "abcdefghjkmnpqrstuvwxyz23456789"; return [...a].map(x => c[x % c.length]).join(""); };
const sha = async t => b64u(await crypto.subtle.digest("SHA-256", enc(t)));
const okId = (x, n) => typeof x === "string" && new RegExp(`^[a-z0-9]{${n}}$`).test(x);
const goal = v => Number.isInteger(v) && v >= 0 && v <= 15;
const res = (a, b) => Math.sign(a - b);
const points = (p, r) => !p || !r ? 0 : p[0] === r[0] && p[1] === r[1] ? 3 : res(p[0], p[1]) === res(r[0], r[1]) ? 1 : 0;
const getJ = async (env, k) => { const v = await env.SUBS.get(k); try { return v ? JSON.parse(v) : null; } catch { return null; } };
function matchInfo(f, d) {
  const proj = d && d.proj, cal = ((d && d.calendar) || []).find(c => c && f && f.espn && String(c.id) === String(f.espn.id));
  if (!f || !f.ko || !f.espn || !/^\d{1,12}$/.test(String(f.espn.id || "")) || isNaN(Date.parse(f.ko))) return null;
  const m = ((proj && proj.matches) || []).find(x => x && x.id === f.id), sc = m && /^(\d{1,2})-(\d{1,2})$/.exec(String(m.score || ""));
  return { id: String(f.espn.id), opp: String(f.tab || f.opp || "").slice(0, 40), ha: cal && cal.ha === "A" ? "A" : cal && cal.ha === "H" ? "H" : "", ko: f.ko,
           lg: /^[a-z0-9.]{1,20}$/.test((f.espn && f.espn.league) || "") ? f.espn.league : "all", model: sc ? [+sc[1], +sc[2]] : null };
}
async function snapModel(env, d, now = Date.now()) {     // keep the app's pick for each upcoming game, frozen at kick-off
  let n = 0;
  for (const f of (d && d.fixtures) || []) {
    const m = matchInfo(f, d); if (!m || now >= Date.parse(m.ko)) continue;
    const k = "pm:" + m.id, old = await env.SUBS.get(k), v = JSON.stringify(m);
    if (old !== v) { await env.SUBS.put(k, v, { expirationTtl: 400 * 86400 }); n++; }
  }
  return n;
}
async function finalScore(env, m, fetcher, now) {
  const k = "pr:" + m.id, have = await getJ(env, k); if (have) return have;
  if (now < Date.parse(m.ko) + 105 * 60e3) return null;
  const r = await fetcher(`${ESPN}${m.lg}/summary?event=${m.id}`); if (!r.ok) return null;
  const c = (((await r.json()).header || {}).competitions || [])[0] || {};
  if (((c.status || {}).type || {}).state !== "post") return null;
  const me = (c.competitors || []).find(x => x && x.team && String(x.team.id) === "364"), them = (c.competitors || []).find(x => x && x !== me);
  if (!me || !them) return null;
  const sc = [parseInt(me.score, 10), parseInt(them.score, 10)]; if (!sc.every(goal)) return null;
  await env.SUBS.put(k, JSON.stringify(sc), { expirationTtl: 400 * 86400 }); return sc;
}
async function predictor(req, env, url, h, fetcher = fetch, now = Date.now()) {
  const p = url.pathname;
  if (req.method === "GET" && p === "/league") {
    const id = url.searchParams.get("id"); if (!okId(id, 12)) return json({ error: "bad league" }, 400, h);
    const L = await getJ(env, "pl:" + id); if (!L) return json({ error: "no league" }, 404, h);
    const d = await siteData(fetcher, 60).catch(() => null);
    const picks = {}; for (const pid of Object.keys(L.players)) picks[pid] = (await getJ(env, `pp:${id}:${pid}`)) || {};
    const ids = new Set(((d && d.fixtures) || []).map(f => matchInfo(f, d)).filter(Boolean).map(m => m.id));
    for (const pid in picks) for (const e in picks[pid]) ids.add(e);
    const matches = [];
    for (const e of ids) {
      if (!/^\d{1,12}$/.test(e)) continue;
      let m = await getJ(env, "pm:" + e); if (!m) { const f = ((d && d.fixtures) || []).find(f => f && f.espn && String(f.espn.id) === e); m = matchInfo(f, d); }
      if (!m || Date.parse(m.ko) < L.created - 3 * 86400e3) continue;
      const started = now >= Date.parse(m.ko), r = started ? await finalScore(env, m, fetcher, now).catch(() => null) : null;
      matches.push({ id: e, opp: m.opp, ha: m.ha, ko: m.ko, started, result: r, model: started ? m.model : null,
        picks: Object.fromEntries(Object.keys(L.players).map(pid => [pid, picks[pid][e] ? (started ? picks[pid][e].slice(0, 2) : "hidden") : null])) });
    }
    matches.sort((a, b) => Date.parse(b.ko) - Date.parse(a.ko));
    const table = Object.entries(L.players).map(([pid, x]) => ({ pid, nick: x.nick, pts: 0, exact: 0, right: 0, played: 0 }));
    table.push({ pid: "app", nick: "The app", pts: 0, exact: 0, right: 0, played: 0 });
    for (const m of matches) if (m.result) for (const t of table) {
      const pk = t.pid === "app" ? m.model : m.picks[t.pid]; if (!Array.isArray(pk)) continue;
      const pt = points(pk, m.result); t.played++; t.pts += pt; if (pt === 3) t.exact++; if (pt >= 1) t.right++;
    }
    table.sort((a, b) => b.pts - a.pts || b.exact - a.exact || a.nick.localeCompare(b.nick));
    return json({ id, name: L.name, players: Object.fromEntries(Object.entries(L.players).map(([k, v]) => [k, v.nick])), table, matches: matches.slice(0, 60) }, 200, h);
  }
  if (req.method !== "POST" || !["/league/new", "/league/join", "/pick"].includes(p)) return null;
  if (!h["Access-Control-Allow-Origin"]) return json({ error: "origin" }, 403, h);
  if (!/^application\/json\b/.test(req.headers.get("Content-Type") || "")) return json({ error: "type" }, 415, h);
  const b = await readBody(req); if (!b || typeof b !== "object") return json({ error: "bad request" }, 400, h);
  if (p === "/league/new" || p === "/league/join") {
    const nick = typeof b.nick === "string" ? b.nick.trim() : ""; if (!NICK.test(nick)) return json({ error: "Nicknames are 1 to 16 letters, numbers or spaces" }, 400, h);
    let id = b.league, L;
    if (p === "/league/new") {
      const name = typeof b.name === "string" ? b.name.trim() : ""; if (!LNAME.test(name)) return json({ error: "League names are 1 to 30 letters, numbers or spaces" }, 400, h);
      const count = parseInt((await env.SUBS.get("pc")) || "0", 10); if (count >= MAX_LEAGUES) return json({ error: "No room for new leagues right now" }, 429, h);
      id = rid(12); L = { name, created: now, players: {} }; await env.SUBS.put("pc", String(count + 1));
    } else {
      if (!okId(id, 12)) return json({ error: "bad league" }, 400, h);
      L = await getJ(env, "pl:" + id); if (!L) return json({ error: "That league link doesn't work" }, 404, h);
      if (Object.keys(L.players).length >= MAX_PLAYERS) return json({ error: "That league is full" }, 429, h);
      if (Object.values(L.players).some(x => x.nick.toLowerCase() === nick.toLowerCase())) return json({ error: "Someone in this league already uses that name" }, 409, h);
    }
    const pid = rid(8), token = rid(32);
    L.players[pid] = { nick, t: await sha(token), joined: now };
    await env.SUBS.put("pl:" + id, JSON.stringify(L));
    return json({ league: id, name: L.name, player: pid, token }, 200, h);
  }
  // /pick
  if (!okId(b.league, 12) || !okId(b.player, 8) || !okId(b.token, 32) || !/^\d{1,12}$/.test(String(b.match || ""))) return json({ error: "bad pick" }, 400, h);
  const pk = Array.isArray(b.score) && b.score.length === 2 && b.score.every(goal) ? b.score : null; if (!pk) return json({ error: "Scores are 0 to 15" }, 400, h);
  const L = await getJ(env, "pl:" + b.league), me = L && L.players[b.player];
  if (!me || me.t !== await sha(b.token)) return json({ error: "Not in this league" }, 403, h);
  const d = await siteData(fetcher, 60), m = ((d && d.fixtures) || []).map(f => matchInfo(f, d)).find(x => x && x.id === String(b.match));
  if (!m) return json({ error: "That game isn't open for picks" }, 400, h);
  if (now >= Date.parse(m.ko)) return json({ error: "Too late: that game has kicked off" }, 409, h);
  if (!(await env.SUBS.get("pm:" + m.id))) await env.SUBS.put("pm:" + m.id, JSON.stringify(m), { expirationTtl: 400 * 86400 });
  const mine = (await getJ(env, `pp:${b.league}:${b.player}`)) || {};
  mine[m.id] = [pk[0], pk[1], now];
  for (const k of Object.keys(mine).sort().slice(0, Math.max(0, Object.keys(mine).length - 120))) delete mine[k];
  await env.SUBS.put(`pp:${b.league}:${b.player}`, JSON.stringify(mine));
  return json({ ok: true, match: m.id, score: pk }, 200, h);
}

async function handle(req, env, fetcher = fetch) {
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
  if (req.method === "POST" && url.pathname === "/test") {   // a labelled test alert to this one device only (from the app's Alerts settings)
    if (!h["Access-Control-Allow-Origin"]) return json({ error: "origin" }, 403, h);
    if (!/^application\/json\b/.test(req.headers.get("Content-Type") || "")) return json({ error: "type" }, 415, h);
    const sub = cleanSub(await readBody(req));
    if (!sub || !sub.keys) return json({ error: "bad subscription" }, 400, h);
    const id = await keyId(sub.endpoint), saved = readSub(await env.SUBS.get(id));
    if (!saved || saved.endpoint !== sub.endpoint || !saved.keys) return json({ error: "Turn alerts on first" }, 403, h);
    if (await env.SUBS.get("tp:" + id)) return json({ error: "A test was sent a moment ago. Try again in a couple of minutes." }, 429, h);
    await env.SUBS.put("tp:" + id, "1", { expirationTtl: 120 });
    const msg = { title: "TEST: Liverpool team news v Tottenham", body: "4-2-3-1: Alisson; Kerkez, Jacquet, Araujo, Szoboszlai; Nyoni, Mac Allister; Gakpo, Wirtz, Barcola; Isak. (Test only: real line-ups arrive about an hour before kick-off.)", url: "#lineups", tag: "test" };
    const headers = { TTL: "300", Urgency: "high", Authorization: await vapidHeader(env, saved.endpoint), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream" };
    const r = await fetcher(saved.endpoint, { method: "POST", headers, body: await encrypt(saved.keys, JSON.stringify(msg)) });
    return json({ ok: r.ok, status: r.status }, r.ok ? 200 : 502, h);
  }
  if (req.method === "GET" && url.pathname === "/club-check") {   // can the alert service read the club's news page? (run after each deploy)
    const last = +(await env.SUBS.get("cc:t") || 0); if (Date.now() - last < 5 * 60e3) return json({ error: "try again in a few minutes" }, 429, h);
    await env.SUBS.put("cc:t", String(Date.now()), { expirationTtl: 3600 });
    try { const r = await fetch(LFC + "/news", { headers: { "User-Agent": "Mozilla/5.0 (compatible; lfc-tracker; +" + CONTACT + ")" } }); const t = r.ok ? await r.text() : "";
      const a = t.match(/href="(\/news\/team-news-confirmed-liverpool-line-up-v-[a-z0-9-]{2,80})"/);
      let sheet = null; if (a) { const ar = await fetch(LFC + a[1], { headers: { "User-Agent": "Mozilla/5.0 (compatible; lfc-tracker; +" + CONTACT + ")" } }); const p = ar.ok ? parseSheet(await ar.text()) : null; sheet = { url: a[1], status: ar.status, xi: p ? p.xi.length : 0, subs: p ? p.subs.length : 0, pub: p ? p.pub : null }; }
      let plFeed = null; try { const pr = await fetch(`${PLAPI}fixtures?comps=1&teams=${PL_LFC}&page=0&pageSize=3&statuses=U,L&sort=asc`); const pj = pr.ok ? await pr.json() : {}; plFeed = { status: pr.status, next: ((pj.content || [])[0] || {}).id || null }; } catch (e) { plFeed = { status: 0 }; }
      return json({ status: r.status, bytes: t.length, newsLinks: (t.match(/href="\/news\//g) || []).length, latestSheet: sheet, plFeed }, 200, h); }
    catch (e) { return json({ status: 0, error: String(e).slice(0, 80) }, 200, h); }
  }
  if (req.method === "GET" && url.pathname === "/health") return json(await health(env, url), 200, { ...h, "Cache-Control": "no-store" });
  if (req.method === "GET" && url.pathname === "/lineup") {
    const id = url.searchParams.get("id") || "";
    if (!/^\d{1,12}$/.test(id)) return json({ error: "id" }, 400, h);
    let v = null; try { v = JSON.parse(await env.SUBS.get("xi:" + id) || "null"); } catch { v = null; }
    return json(v ? { xi: v.xi, subs: v.subs || [], rows: v.rows || null, formation: v.formation || null, src: v.src || "club", at: v.at || null } : {}, 200, { ...h, "Cache-Control": "max-age=20" });
  }
  const g = await predictor(req, env, url, h); if (g) return g;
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
      const headers = { TTL: kind === "alerts" || kind === "tickets" || kind === "fixtures" ? "86400" : "900", Urgency: "high", Authorization: await vapidHeader(env, s.endpoint) };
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

// Fixture news (kind "fixtures"): a new Liverpool fixture appears in ESPN's schedule (data.json "calendar"),
// a kick-off moves, or a "time to be confirmed" kick-off gets confirmed (cup draws arrive this way too, once ESPN
// lists the tie); data.json "fixtureNews" [{id, title, body}] items are sent too. Each is sent once: the last
// calendar seen is kept in KV (fx:cal) and each fixtureNews id in fx:n:<id>. The very first run only notes
// what is there. More than 3 calendar changes at once (a new season) become one summary alert.
async function fixtureNews(env, fetcher = fetch, d = null, now = Date.now()) {
  d = d || await siteData(fetcher);
  if (!d) return { skipped: "no data" };
  const s = v => typeof v === "string" ? v : "";
  const cal = (Array.isArray(d.calendar) ? d.calendar : []).filter(c => c && /^\d{1,12}$/.test(String(c.id)) && !isNaN(Date.parse(c.ko)));
  const cur = {}; for (const c of cal) cur[String(c.id)] = [c.ko, c.tbc ? 1 : 0];
  const prevRaw = await env.SUBS.get("fx:cal"); let prev = null; try { prev = prevRaw ? JSON.parse(prevRaw) : null; } catch { prev = null; }
  const msgs = [];
  const name = c => { const o = s(c.opp).slice(0, 40) || "TBC"; return c.ha === "A" ? `${o} v Liverpool` : `Liverpool v ${o}`; };
  const when = c => c.tbc ? new Date(c.ko).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "Europe/London" }) + " (time TBC)" : ukTime(c.ko);
  if (prev && typeof prev === "object") {
    const ch = [];
    for (const c of cal) {
      const id = String(c.id), p = prev[id], comp = s(c.comp).slice(0, 40);
      if (Date.parse(c.ko) < now) continue;
      if (!Array.isArray(p)) ch.push({ title: "New fixture: " + name(c), body: `${comp ? comp + ", " : ""}${when(c)}.`, tag: "fx-" + id });
      else if (Math.abs(Date.parse(p[0]) - Date.parse(c.ko)) >= 5 * 60e3) ch.push({ title: "Kick-off moved: " + name(c), body: `Now ${when(c)}${comp ? " (" + comp + ")" : ""}.`, tag: "fx-" + id });
      else if (p[1] && !c.tbc) ch.push({ title: "Kick-off confirmed: " + name(c), body: `${ukTime(c.ko)}${comp ? " (" + comp + ")" : ""}.`, tag: "fx-" + id });
    }
    if (ch.length > 3) msgs.push({ title: `${ch.length} fixture changes`, body: "New fixtures or kick-off times. Open the Fixtures tab to see them.", tag: "fx-many" });
    else msgs.push(...ch);
  }
  const cs = JSON.stringify(cur);
  if (cs !== prevRaw) await env.SUBS.put("fx:cal", cs);
  for (const n of (Array.isArray(d.fixtureNews) ? d.fixtureNews : []).slice(0, 10)) {
    if (!n || !/^[a-z0-9-]{1,60}$/.test(s(n.id)) || !s(n.title)) continue;
    const k = "fx:n:" + n.id; if (await env.SUBS.get(k)) continue;
    await env.SUBS.put(k, "1", { expirationTtl: 120 * 86400 });
    if (prev) msgs.push({ title: s(n.title).slice(0, 80), body: s(n.body).slice(0, 200), tag: "fxn-" + n.id });
  }
  if (!prev) return { skipped: "first run" };
  let sent = 0; for (const m of msgs) sent += (await sendAll(env, "fixtures", { ...m, url: "#fixtures" }, fetcher)).sent;
  return { sent, alerts: msgs.length };
}

// ---- the club's team sheet ----
// liverpoolfc.com posts "Team news: Confirmed Liverpool line-up v <opponent>" about an hour before kick-off,
// often long before ESPN's feed has the line-up. From 75 minutes before kick-off the alert service reads the
// club's news page every minute until it finds that article for this game (checked by its publish time), sends
// the line-up alert straight away and keeps the team in KV (xi:<espn id>), where the app reads it (GET /lineup).
const LFC = "https://www.liverpoolfc.com", SHEET = "/news/team-news-confirmed-liverpool-line-up-v-";
const slugify = s => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/&/g, "and").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
function sheetNames(t) {
  t = String(t).replace(/&nbsp;|&#160;|\u00a0/g, " ").replace(/&#x27;|&#39;|&rsquo;|&#8217;|\u2019/g, "'").replace(/&amp;/g, "&").replace(/\s+/g, " ");
  const a = t.split(",").map(x => x.replace(/\((c|capt?\.?|captain|gk)\)/ig, "").replace(/[.;\s]+$/, "").trim()).filter(Boolean);
  return a.length && a.every(x => /^[\p{L}' .-]{2,30}$/u.test(x)) ? a : null;
}
function parseSheet(html) {
  html = String(html || "");
  const pm = html.match(/"datePublished"\s*:\s*"([^"]{10,40})"/) || html.match(/datePublished\\":\\"([^"\\]{10,40})/);
  const pub = pm && !isNaN(Date.parse(pm[1])) ? pm[1] : null;
  let xi = null, subs = [], m;
  const rx = /Liverpool:\s*(?:<\/?[a-z][^>]*>\s*)*([^<]{20,500})/g;
  while (!xi && (m = rx.exec(html))) { const n = sheetNames(m[1]); if (n && n.length === 11) xi = n; }
  const rs = /Subs(?:titutes)?:\s*(?:<\/?[a-z][^>]*>\s*)*([^<]{8,500})/g;
  while ((m = rs.exec(html))) { const n = sheetNames(m[1]); if (n && n.length >= 3 && n.length <= 15) { subs = n; break; } }
  return xi ? { xi, subs, pub } : null;
}
async function clubSheet(fetcher, ko, opp) {
  const H = { headers: { "User-Agent": "Mozilla/5.0 (compatible; lfc-tracker; +" + CONTACT + ")", "Accept": "text/html" } };
  const urls = [];
  if (opp) urls.push(SHEET + slugify(opp));
  try {
    const r = await fetcher(LFC + "/news", H);
    if (r.ok) { const h = await r.text(), rx = /href="(\/news\/team-news-confirmed-liverpool-line-up-v-[a-z0-9-]{2,80})"/g; let m; while ((m = rx.exec(h)) && urls.length < 5) if (!urls.includes(m[1])) urls.push(m[1]); }
  } catch { /* the guessed address is still tried */ }
  for (const u of urls) {
    try {
      const r = await fetcher(LFC + u, H); if (!r.ok) continue;
      const p = parseSheet(await r.text()); if (!p || !p.pub) continue;
      const t = Date.parse(p.pub); if (t > ko - 24 * 36e5 && t < ko + 3 * 36e5) return { xi: p.xi, subs: p.subs, url: LFC + u, src: "club" };
    } catch { /* next */ }
  }
  return null;
}

// ---- the Premier League's own match feed (formation and positions) ----
// The league's public data feed (the one premierleague.com's match centre uses) has each team's formation and
// players by row the moment line-ups are announced. Rows are listed keeper first, each row from the team's right
// to its left; we store them left to right. Liverpool is team 10 there. Used for league games; the club article
// and ESPN are the backups (and cover cups).
// ---- Sky Sports: a fourth line-up source (after the Premier League feed and the club; before ESPN) ----
// skysports.com/liverpool-scores-fixtures embeds each match card as JSON (data-state); the match's /teams page lists
// both XIs and substitutes. The match page is looked up once per game and kept in KV (sky:<espn id>).
const SKY = "https://www.skysports.com", SKY_UA = { "User-Agent": "Mozilla/5.0 (compatible; lfc-tracker; +" + "https://lancerfy.github.io/lfc-tracker/" + ")" };
const unent = t => String(t).replace(/&quot;/g, '"').replace(/&#x27;|&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&#x([0-9a-f]{1,6});/gi, (m, h) => String.fromCodePoint(parseInt(h, 16))).replace(/&amp;/g, "&");
const tnorm = s => String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\b(fc|afc|rc|cf|ac|the|city|united|town|hotspur|albion|and|hove)\b/g, " ").replace(/[^a-z]+/g, " ").trim();
const sameTeam = (a, b) => { a = tnorm(a); b = tnorm(b); return !!a && !!b && (a === b || a.includes(b) || b.includes(a) || a.slice(0, 4) === b.slice(0, 4)); };
function skyMatches(page) {
  const out = [], re = /data-state="(\{&quot;[^"]{0,20000})"/g; let m;
  while ((m = re.exec(page || ""))) {
    let j; try { j = JSON.parse(unent(m[1])); } catch { continue; }
    const t = j && j.teams; if (!t || !t.home || !t.away) continue;
    const hn = ((t.home.name || {}).full) || "", an = ((t.away.name || {}).full) || "";
    if (hn !== "Liverpool" && an !== "Liverpool") continue;
    const url = String(j.matchURL || "").replace(/\\\//g, "/");
    if (!/^\/football\/[a-z0-9-]{3,90}\/\d{6,25}$/.test(url)) continue;
    out.push({ url, opp: hn === "Liverpool" ? an : hn, date: String((j.start || {}).date || ""), state: j.matchState });
  }
  return out;
}
function skyLineup(page, team = "Liverpool") {
  for (const col of String(page || "").split('class="sdc-site-team-lineup__col"').slice(1)) {
    const nm = /sdc-site-team-lineup__team-name">\s*([^<]{1,60}?)\s*</.exec(col); if (!nm || nm[1] !== team) continue;
    const lists = col.split(/<dl\s+class="\s*sdc-site-team-lineup__players\b/).slice(1);
    const players = b => { const ps = [], r = /<dd class="sdc-site-team-lineup__player-name">([\s\S]*?)<\/dd>/g; let x;
      while ((x = r.exec(b || ""))) { const f = /player-initial"\s+title="([^"]{1,40})"/.exec(x[1]), sn = /player-surname">\s*([^<]{1,40}?)\s*</.exec(x[1]); if (sn) ps.push(unent((f ? f[1] + " " : "") + sn[1]).trim()); }
      return ps; };
    const xi = players(lists[0]), subs = players(lists[1]);
    return xi.length === 11 ? { xi, subs } : null;
  }
  return null;
}
async function skySheet(env, fetcher, eid, ko, opp) {
  let url = await env.SUBS.get("sky:" + eid);
  if (!url) {
    const r = await fetcher(SKY + "/liverpool-scores-fixtures", { headers: SKY_UA }); if (!r.ok) return null;
    const d = new Date(ko), day = +d.toLocaleString("en-GB", { day: "numeric", timeZone: "Europe/London" }), mon = d.toLocaleString("en-GB", { month: "long", timeZone: "Europe/London" });
    const m = skyMatches(await r.text()).find(x => sameTeam(x.opp, opp) && new RegExp("\\b" + day + "(st|nd|rd|th)?\\s+" + mon + "\\b", "i").test(x.date));
    if (!m) return null;
    url = m.url; await env.SUBS.put("sky:" + eid, url, { expirationTtl: 3 * 86400 });
  }
  const r = await fetcher(SKY + url.replace(/\/(\d+)$/, "/teams/$1"), { headers: SKY_UA }); if (!r.ok) return null;
  const l = skyLineup(await r.text()); return l ? { ...l, url: SKY + url, src: "sky" } : null;
}
const PLAPI = "https://footballapi.pulselive.com/football/", PL_LFC = 10;
function plRows(fx) {
  const tl = (fx && Array.isArray(fx.teamLists) ? fx.teamLists : []).find(t => t && +t.teamId === PL_LFC);
  if (!tl || !tl.formation || !Array.isArray(tl.formation.players) || !Array.isArray(tl.lineup)) return null;
  const by = {}; for (const p of tl.lineup) if (p && p.name && typeof p.name.display === "string") by[+p.id] = { name: p.name.display.slice(0, 40), no: +p.matchShirtNumber || null };
  const rows = tl.formation.players.map(r => (Array.isArray(r) ? r : []).map(id => by[+id]).filter(Boolean).reverse());
  if (rows.reduce((n, r) => n + r.length, 0) !== 11 || !/^[0-9-]{3,12}$/.test(String(tl.formation.label || ""))) return null;
  const subs = (Array.isArray(tl.substitutes) ? tl.substitutes : []).map(p => p && p.name && typeof p.name.display === "string" ? p.name.display.slice(0, 40) : null).filter(Boolean).slice(0, 15);
  return { formation: String(tl.formation.label), rows: rows.map(r => r.map(x => x.name)), nos: rows.map(r => r.map(x => x.no)), xi: rows.flat().map(x => x.name), subs, src: "pl" };
}
async function plSheet(fetcher, ko) {
  const r = await fetcher(`${PLAPI}fixtures?comps=1&teams=${PL_LFC}&page=0&pageSize=3&statuses=U,L&sort=asc`);
  if (!r.ok) return null;
  const f = ((await r.json()).content || []).find(x => x && x.kickoff && Math.abs(+x.kickoff.millis - ko) < 3 * 36e5);
  if (!f || !/^\d{1,9}(\.0)?$/.test(String(f.id))) return null;
  const r2 = await fetcher(`${PLAPI}fixtures/${parseInt(f.id, 10)}`);
  return r2.ok ? plRows(await r2.json()) : null;
}

async function live(env, fetcher = fetch, d = null, now = Date.now()) {
  d = d || await siteData(fetcher, 60);
  const fx = ((d && d.fixtures) || []).find(f => f && f.ko && f.espn && /^\d{1,12}$/.test(String(f.espn.id)) && now > Date.parse(f.ko) - 75 * 60e3 && now < Date.parse(f.ko) + 3.5 * 36e5);
  if (!fx) return { skipped: "no game on" };
  const eid = String(fx.espn.id), ko = Date.parse(fx.ko);
  const cal = (Array.isArray(d.calendar) ? d.calendar : []).find(c => c && String(c.id) === eid);
  const opp = (cal && typeof cal.opp === "string" ? cal.opp : typeof fx.tab === "string" ? fx.tab : "").slice(0, 40);
  const key = "m:" + eid, seenRaw = await env.SUBS.get(key);
  const seen = new Set(seenRaw ? JSON.parse(seenRaw) : []);
  // 1. the club's team sheet (first), until found
  let sheet = null; try { sheet = JSON.parse(await env.SUBS.get("xi:" + eid) || "null"); } catch { sheet = null; }
  if (!sheet && !seen.has("lu") && now < ko + 20 * 60e3) {
    if (fx.espn.league === "eng.1") { try { sheet = await plSheet(fetcher, ko); } catch { sheet = null; } }
    if (!sheet) sheet = await clubSheet(fetcher, ko, opp);
    if (!sheet) { try { sheet = await skySheet(env, fetcher, eid, ko, opp); } catch { sheet = null; } }
    if (sheet) { sheet.at = new Date(now).toISOString(); await env.SUBS.put("xi:" + eid, JSON.stringify(sheet), { expirationTtl: 4 * 86400 }); await noteXi(env, eid, sheet.src || "club", now); }
  }
  // 2. ESPN's match feed: line-up (backup), goals, red cards, full-time
  const lg = /^[a-z0-9.]+$/.test(fx.espn.league || "") ? fx.espn.league : "all";
  let state = "pre", events = [], espnErr = null;
  try {
    const r = await fetcher(`${ESPN}${lg}/summary?event=${encodeURIComponent(eid)}`);
    if (r.ok) ({ state, events } = matchEvents(await r.json(), eid)); else espnErr = "espn " + r.status;
  } catch (e) { espnErr = "espn " + String(e).slice(0, 60); }
  if (sheet && !events.some(e => e.id === "lu")) {
    const sn = n => surname(n);
    const xiText = Array.isArray(sheet.rows) ? sheet.formation + ": " + sheet.rows.map(r => r.map(sn).join(", ")).join("; ") : "Starting XI: " + sheet.xi.map(sn).join(", ") + ".";
    const body = (xiText + (sheet.subs.length ? (Array.isArray(sheet.rows) ? ". " : " ") + "Subs: " + sheet.subs.map(sn).join(", ") + "." : "")).slice(0, 200);
    events.unshift({ id: "lu", kind: "lineups", title: `Liverpool team news v ${opp || "today's opponent"}`.slice(0, 80), body, url: "#lineups", tag: "match-" + eid + "-lu" });
  } else if (sheet) { const e = events.find(x => x.id === "lu"); if (e) e.id = "lu"; }
  // 3. alarm: nothing from either source 50 minutes before kick-off
  if (!events.some(e => e.id === "lu") && !seen.has("lu") && now >= ko - 50 * 60e3 && now < ko)
    events.push({ id: "lu-late", kind: "lineups", title: "Liverpool line-up not in yet", body: "Neither the club's site nor ESPN has the team yet. It will be sent the moment it's published; liverpoolfc.com usually has it first.", url: "#lineups", tag: "match-" + eid + "-lul" });
  if (espnErr && !events.length) return { skipped: espnErr, sheet: !!sheet };
  const fresh = events.filter(e => !seen.has(e.id));
  if (!fresh.length) return { state, sent: 0 };
  // joining part-way through (e.g. right after setup): note what already happened, only alert from now on
  const quiet = !seenRaw && state !== "pre" && events.some(e => e.kind === "goals" || e.kind === "ft");
  let sent = 0;
  for (const e of fresh) { seen.add(e.id); if (!quiet) sent += (await sendAll(env, e.kind, { title: e.title, body: e.body, url: e.url, tag: e.tag }, fetcher)).sent; }
  await env.SUBS.put(key, JSON.stringify([...seen]), { expirationTtl: 7 * 86400 });
  // for the self-checks: line-up found (ESPN backup, when the club/PL sheet wasn't), and full time -> data refresh
  if (!sheet && fresh.some(e => e.id === "lu")) await noteXi(env, eid, "espn", now);
  if (fresh.some(e => e.kind === "ft")) await noteFt(env, eid, now);
  return { state, sent, events: fresh.map(e => e.id), quiet };
}

async function scheduled(env, when = Date.now(), fetcher = fetch) {
  const out = {};
  try { out.live = await live(env, fetcher, null, when); } catch (e) { out.live = String(e); }
  if (new Date(when).getUTCMinutes() % 15 === 0) { try { out.alerts = await check(env, fetcher); } catch (e) { out.alerts = String(e); } }
  if (new Date(when).getUTCMinutes() % 15 === 3) { try { out.fixtures = await fixtureNews(env, fetcher, null, when); } catch (e) { out.fixtures = String(e); } }
  if (new Date(when).getUTCMinutes() % 15 === 7) { try { out.model = await snapModel(env, await siteData(fetcher, 60), when); } catch (e) { out.model = String(e); } }
  if (new Date(when).getUTCMinutes() % 5 === 0) { try { out.tickets = await tickets(env, fetcher, null, when); } catch (e) { out.tickets = String(e); } }
  // self-checks, heartbeat, refresh after full time and the hourly GitHub check (push/health.js)
  try { out.health = await healthTick(env, when, fetcher, () => siteData(fetcher), out); } catch (e) { out.health = String(e); }
  return out;
}

export { handle, check, live, plRows, plSheet, parseSheet, clubSheet, skyMatches, skyLineup, skySheet, slugify, tickets, fixtureNews, scheduled, predictor, snapModel, points, matchEvents, encrypt, validEndpoint, cleanSub, json, cors };
