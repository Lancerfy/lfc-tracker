// Unit and security tests for the alert service (push/lib.js). Run: node test/push.test.mjs
import { plRows, parseSheet, handle, check, live, tickets, fixtureNews, scheduled, matchEvents, validEndpoint, cleanSub } from "../push/lib.js";
import fs from "fs";
let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } };
class KV { constructor() { this.m = new Map(); this.writes = 0; } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.writes++; this.m.set(k, v); } async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; } }
const b64u = b => Buffer.from(b).toString("base64url");
const kp = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
const env = { SUBS: new KV(), VAPID_JWK: JSON.stringify(await crypto.subtle.exportKey("jwk", kp.privateKey)) };
const O = "https://lancerfy.github.io", W = "https://lfc-alerts.example.workers.dev";
const req = (path, { method = "POST", origin = O, body, type = "application/json" } = {}) => new Request(W + path, { method, headers: { Origin: origin, "Content-Type": type }, body });
const GOOD = "https://fcm.googleapis.com/fcm/send/abc123", APPLE = "https://web.push.apple.com/QWERTY", OLD = "https://updates.push.services.mozilla.com/wpush/v2/old";
// a phone's own keys, as the browser makes them
const ua = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
const uaPub = new Uint8Array(await crypto.subtle.exportKey("raw", ua.publicKey)), auth = crypto.getRandomValues(new Uint8Array(16));
const keys = { p256dh: b64u(uaPub), auth: b64u(auth) };
async function hk(salt, ikm, info, n) { const k = await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]); return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, k, n * 8)); }
async function decrypt(body) {   // what the phone does (RFC 8291)
  const b = new Uint8Array(body), salt = b.slice(0, 16), idlen = b[20], asPub = b.slice(21, 21 + idlen), ct = b.slice(21 + idlen);
  const asKey = await crypto.subtle.importKey("raw", asPub, { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: asKey }, ua.privateKey, 256));
  const te = s => new TextEncoder().encode(s);
  const ikm = await hk(auth, shared, new Uint8Array([...te("WebPush: info\0"), ...uaPub, ...asPub]), 32);
  const cek = await hk(salt, ikm, te("Content-Encoding: aes128gcm\0"), 16), nonce = await hk(salt, ikm, te("Content-Encoding: nonce\0"), 12);
  const pt = new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: nonce }, await crypto.subtle.importKey("raw", cek, "AES-GCM", false, ["decrypt"]), ct));
  ok(pt[pt.length - 1] === 2, "record delimiter"); return JSON.parse(new TextDecoder().decode(pt.slice(0, -1)));
}

// endpoint and sign-up validation
for (const e of [GOOD, APPLE, OLD, "https://wns2-par02p.notify.windows.com/w/?token=1"]) ok(validEndpoint(e), "should accept " + e);
for (const e of ["http://fcm.googleapis.com/x", "https://evil.com/x", "https://fcm.googleapis.com.evil.com/x", "javascript:alert(1)", "https://user:pw@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://169.254.169.254/", 5, null, "https://fcm.googleapis.com/" + "a".repeat(2000)]) ok(!validEndpoint(e), "should reject " + e);
ok(!cleanSub({ endpoint: GOOD, keys: { p256dh: "short", auth: keys.auth } }), "bad key refused");
ok(!cleanSub({ endpoint: GOOD, keys: { p256dh: keys.p256dh, auth: "<script>" } }), "bad auth refused");
ok(JSON.stringify(cleanSub({ endpoint: GOOD, keys, prefs: { goals: false, reds: "x", evil: true } }).prefs) === JSON.stringify({ alerts: true, tickets: true, fixtures: true, lineups: true, goals: false, reds: true, ft: true }), "prefs are only known on/off switches");

// HTTP surface
ok((await handle(req("/subscribe", { method: "OPTIONS", origin: "https://evil.com" }), env)).status === 403, "preflight from other site");
ok((await handle(req("/subscribe", { method: "OPTIONS" }), env)).status === 204, "preflight from the app");
const v = await (await handle(req("/vapid", { method: "GET" }), env)).json(); ok(typeof v.key === "string" && v.key.length === 87, "public key served");
ok((await handle(req("/subscribe", { origin: "https://evil.com", body: JSON.stringify({ endpoint: GOOD, keys }) }), env)).status === 403, "sign-up from other site refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: "https://evil.com/x" }) }), env)).status === 400, "bad endpoint refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD }), type: "text/plain" }), env)).status === 415, "wrong content type refused");
ok((await handle(req("/subscribe", { body: "x".repeat(5000) }), env)).status === 400, "oversized body refused");
ok((await handle(req("/subscribe", { body: "{not json" }), env)).status === 400, "garbage refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD, keys }) }), env)).status === 200, "good sign-up");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: APPLE, keys, prefs: { goals: false } }) }), env)).status === 200, "apple sign-up, goals off");
await env.SUBS.put("s:old", OLD);   // a sign-up from before encryption (endpoint only)
const w0 = env.SUBS.writes; ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD, keys }) }), env)).status === 200 && env.SUBS.writes === w0, "repeat sign-up costs no write");
ok([...env.SUBS.m.keys()].filter(k => k.startsWith("s:")).length === 3, "three stored, no duplicates");
ok((await handle(req("/admin", { method: "GET" }), env)).status === 404, "no other routes");
ok(!(await (await handle(req("/vapid", { method: "GET" }), env)).text()).includes('"d"'), "private key never served");

// sending
let data = {}, espn = null, sent = [], status = {};
let club = {}; const clubHits = []; let plf = {}; const plHits = [];
const fetcher = async (u, o) => { if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(data));
  if (u.startsWith("https://footballapi.pulselive.com/")) { plHits.push(u); const k = /fixtures\?/.test(u) ? "list" : "one"; return plf[k] != null ? new Response(JSON.stringify(plf[k])) : new Response("{}", { status: 404 }); }
  if (u.startsWith("https://www.skysports.com/")) return new Response("not found", { status: 404 });   // Sky: test/sky.test.mjs
  if (u.startsWith("https://www.liverpoolfc.com/")) { clubHits.push(u); return club[u] != null ? new Response(club[u]) : new Response("not found", { status: 404 }); } if (u.includes("site.api.espn.com")) return new Response(JSON.stringify(espn));
  sent.push([u, o]); return new Response("", { status: status[u] || 201 }); };
ok((await check(env, fetcher)).skipped === "no alert", "no alert, nothing sent");
data = { push: { id: "a1", title: "t" } };
ok((await check(env, fetcher)).skipped === "first run" && !sent.length, "first run doesn't send the old alert");
ok((await check(env, fetcher)).skipped === "already sent", "same alert not resent");
data = { push: { id: "a2", title: "Tickets <b>on sale</b>", body: "Spurs", url: "javascript:x" } }; status[OLD] = 410;
let r = await check(env, fetcher);
ok(r.sent === 2 && r.removed === 1 && sent.length === 3, "ticket alert to all, expired one dropped " + JSON.stringify(r));
ok(!env.SUBS.m.has("s:old"), "expired sign-up deleted");
const [ep, opt] = sent.find(s => s[0] === GOOD);
ok(opt.headers["Content-Encoding"] === "aes128gcm" && opt.body instanceof Uint8Array, "alert is encrypted");
const msg = await decrypt(opt.body); ok(msg.title === "Tickets <b>on sale</b>" && msg.url === "" && msg.tag === "a2", "phone can decrypt it; bad link dropped " + JSON.stringify(msg));
const m = opt.headers.Authorization.match(/^vapid t=([^.]+)\.([^.]+)\.([^,]+), k=(.+)$/); ok(m, "vapid header shape");
const pl = JSON.parse(Buffer.from(m[2], "base64url")); ok(pl.aud === "https://fcm.googleapis.com" && pl.exp > Date.now() / 1000 && /^https:/.test(pl.sub), "jwt claims");
ok(await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, kp.publicKey, Buffer.from(m[3], "base64url"), new TextEncoder().encode(m[1] + "." + m[2])), "jwt signature verifies");
data = { push: { id: 5 } }; ok((await check(env, fetcher)).skipped === "no alert", "malformed alert ignored");

// live match alerts, using real ESPN feeds from the Bournemouth (45 minutes in) and Leeds (full-time) games
const liveS = JSON.parse(fs.readFileSync(new URL("./espn-live-sample.json", import.meta.url))), ftS = JSON.parse(fs.readFileSync(new URL("./espn-sample.json", import.meta.url)));
const ev = matchEvents(liveS, "1").events;
ok(ev[0].kind === "lineups" && /^4-3-3: Mamardashvili; Tsimikas, Gomez, Araujo, Frimpong;/.test(ev[0].body), "team news in shape order: " + ev[0].body);
ok(ev.filter(e => e.kind === "goals").map(e => e.title).join("|") === "GOAL! Liverpool 1–0 Bournemouth|GOAL! Liverpool 2–0 Bournemouth", "goals with the score");
ok(matchEvents(ftS, "2").events.some(e => e.kind === "ft" && e.title === "Full-time: Liverpool 0–0 Leeds"), "full-time");
const og = JSON.parse(JSON.stringify(liveS)); og.keyEvents.push({ id: "999", type: { type: "own-goal" }, text: "Own Goal by Joe Gomez, Liverpool. Liverpool 2, Bournemouth 1.", clock: { displayValue: "50'" }, team: { id: "364" }, participants: [{ athlete: { displayName: "Joe Gomez" } }] });
og.keyEvents.push({ id: "1000", type: { type: "red-card" }, text: "Ryan Christie (Bournemouth) is shown the red card.", clock: { displayValue: "60'" }, team: { id: "349", displayName: "AFC Bournemouth" }, participants: [{ athlete: { displayName: "Ryan Christie" } }] });
const oe = matchEvents(og, "3").events;
ok(oe.find(e => e.id === "g999").title === "Goal: Liverpool 2–1 Bournemouth" && /own goal/.test(oe.find(e => e.id === "g999").body), "own goal against us isn't a GOAL!");
ok(oe.some(e => e.kind === "reds" && /Christie/.test(e.title)), "red card");
const ko = Date.parse("2026-12-19T17:30:00Z"); data = { fixtures: [{ ko: "2026-12-19T17:30:00Z", espn: { league: "eng.1", id: "777" } }] };
sent = []; espn = liveS;
ok((await live(env, fetcher, null, ko - 3 * 36e5)).skipped === "no game on" && !sent.length, "no ESPN calls away from match time");
const pre = JSON.parse(JSON.stringify(liveS)); pre.header.competitions[0].status.type.state = "pre"; pre.keyEvents = []; espn = pre;
r = await live(env, fetcher, null, ko - 60 * 60e3);
ok(r.sent === 2 && sent.length === 2, "team news an hour before goes to both phones " + JSON.stringify(r));
ok((await decrypt(sent[0][1].body)).title === "Liverpool team news v Bournemouth", "team news text");
sent = []; espn = liveS; r = await live(env, fetcher, null, ko + 40 * 60e3);
ok(r.sent === 2 && sent.length === 2, "two goals to the phone that wants goals only " + JSON.stringify(r));
ok(!sent.some(s => s[0] === APPLE), "goals off means no goal alerts");
sent = []; r = await live(env, fetcher, null, ko + 41 * 60e3); ok(r.sent === 0 && !sent.length, "nothing new, nothing sent");
sent = []; espn = og; r = await live(env, fetcher, null, ko + 61 * 60e3); ok(r.sent === 3, "own goal (1 phone) and red card (2 phones) " + JSON.stringify(r));
// joining part-way: a new game already going (e.g. just after setup) stays quiet about what already happened
sent = []; data = { fixtures: [{ ko: "2026-12-19T17:30:00Z", espn: { league: "eng.1", id: "888" } }] }; espn = liveS;
r = await live(env, fetcher, null, ko + 40 * 60e3); ok(r.quiet && !sent.length, "no flood when joining mid-game");
ftS.header.competitions[0].status.type.state = "post"; espn = ftS; sent = [];
data = { fixtures: [{ ko: "2026-12-19T17:30:00Z", espn: { league: "eng.1", id: "888" } }] };
r = await live(env, fetcher, null, ko + 2 * 36e5); const fts = await Promise.all(sent.map(s => decrypt(s[1].body)));
ok(r.sent >= 2 && fts.some(x => x.title === "Full-time: Liverpool 0–0 Leeds"), "full-time sent " + JSON.stringify(r) + JSON.stringify(fts.map(x=>x.title)));
data = { fixtures: [{ ko: "2026-12-19T17:30:00Z", espn: { league: "eng.1);x", id: "888" } }] }; espn = ftS;
ok(!(await live(env, fetcher, null, ko + 2 * 36e5)).error, "odd league name doesn't break the ESPN address");
// the minute timer runs the ticket/news check only every 15 minutes
data = { push: { id: "a3", title: "x" } };
r = await scheduled(env, Date.parse("2026-12-19T17:07:00Z"), fetcher); ok(!r.alerts, "no data alert check at :07");
r = await scheduled(env, Date.parse("2026-12-19T17:15:00Z"), fetcher); ok(r.alerts && r.alerts.id === "a3", "data alert check at :15 " + JSON.stringify(r));
// ticket sale alerts: a heads-up in the 24 hours before, then "on sale now", once each, only to phones that want them
const WIN = "https://fcm.googleapis.com/fcm/send/notix";
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: WIN, keys, prefs: { tickets: false } }) }), env)).status === 200, "sign-up with ticket alerts off");
const opens = Date.parse("2026-12-21T08:15:00Z");
data = { ticketSales: [{ id: "cup-semi", match: "Carabao Cup semi-final v Man City", opens: "2026-12-21T08:15:00Z", who: "Register-interest sale for all members", note: "<b>x</b>".repeat(60) },
  { id: "BAD ID", match: "x", opens: "2026-12-21T08:15:00Z" }, { id: "no-match", match: "", opens: "2026-12-21T08:15:00Z" }, { id: "bad-date", match: "m", opens: "soon" }, null, "x"] };
sent = []; r = await tickets(env, fetcher, null, opens - 30 * 36e5); ok(!sent.length && r.sent === 0, "nothing 30 hours before " + JSON.stringify(r));
sent = []; r = await tickets(env, fetcher, null, opens - 20 * 36e5); let tx = await Promise.all(sent.map(s => decrypt(s[1].body)));
ok(r.sent >= 1 && tx.length === r.sent && tx.every(x => x.title === "Ticket sale opens Mon 21 Dec, 8:15am" && x.url === "#fixtures" && x.body.length <= 200), "heads-up the day before " + JSON.stringify(tx.map(x => x.title)));
ok(!sent.some(s => s[0] === WIN), "ticket alerts off means no ticket alert");
ok(!sent.some(s => s[0] === OLD), "old sign-ups without keys don't get an empty ticket ping");
ok(r.done.length === 1 && r.done[0] === "t:cup-semi:soon", "bad sale entries ignored " + JSON.stringify(r.done));
sent = []; r = await tickets(env, fetcher, null, opens - 19 * 36e5); ok(!sent.length, "heads-up only once");
sent = []; r = await tickets(env, fetcher, null, opens + 2 * 60e3); tx = await Promise.all(sent.map(s => decrypt(s[1].body)));
ok(r.sent >= 1 && tx.every(x => x.title === "Tickets on sale now: Carabao Cup semi-final v Man City" && /^Register-interest sale/.test(x.body)), "on sale now " + JSON.stringify(tx.map(x => x.title)));
sent = []; r = await tickets(env, fetcher, null, opens + 10 * 60e3); ok(!sent.length, "on-sale alert only once");
sent = []; r = await tickets(env, fetcher, null, opens + 7 * 36e5); ok(!sent.length, "nothing for a sale opened hours ago");
// a sale first seen after it opened: straight to "on sale now", and no late heads-up afterwards
data = { ticketSales: [{ id: "fa-cup-r4", match: "FA Cup R4", opens: "2027-01-12T09:00:00Z", who: "General sale" }] };
sent = []; r = await tickets(env, fetcher, null, Date.parse("2027-01-12T10:00:00Z")); tx = await Promise.all(sent.map(s => decrypt(s[1].body)));
ok(tx.length && tx.every(x => x.title === "Tickets on sale now: FA Cup R4"), "late find goes straight to on sale now");
// the minute timer runs the ticket check every 5 minutes
data = { ticketSales: [] };
r = await scheduled(env, Date.parse("2026-12-19T17:07:00Z"), fetcher); ok(!r.tickets, "no ticket check at :07");
r = await scheduled(env, Date.parse("2026-12-19T17:10:00Z"), fetcher); ok(r.tickets && r.tickets.skipped === "no sales", "ticket check at :10 " + JSON.stringify(r.tickets));

// fixture news: new fixtures, moved or confirmed kick-offs, cup draws; each once
{
  const fenv = { SUBS: new KV(), VAPID_JWK: env.VAPID_JWK }; let fsent = [];
  await fenv.SUBS.put("s:a", JSON.stringify({ endpoint: GOOD, keys, prefs: {} }));
  await fenv.SUBS.put("s:b", JSON.stringify({ endpoint: APPLE, keys, prefs: { fixtures: false } }));
  await fenv.SUBS.put("s:c", JSON.stringify({ endpoint: OLD, prefs: {} }));
  const ff = async (u, o) => { if (o && o.method === "POST") { fsent.push([u, o]); return new Response("", { status: 201 }); } return new Response("{}"); };
  const NOW = Date.parse("2026-12-17T23:00:00Z");
  const C = (id, ko, x = {}) => ({ id, ko, opp: "Hull City", ha: "A", comp: "Premier League", tbc: false, ...x });
  let d = { calendar: [C("1", "2026-12-26T17:30:00Z"), C("2", "2027-01-02T15:00:00Z", { tbc: true, opp: "Coventry City", ha: "H" })] };
  let r = await fixtureNews(fenv, ff, d, NOW); ok(r.skipped === "first run" && !fsent.length, "first run only notes the fixtures");
  r = await fixtureNews(fenv, ff, d, NOW); ok(r.sent === 0 && !fsent.length, "nothing changed, nothing sent");
  d = { calendar: [...d.calendar, C("3", "2027-01-12T20:00:00Z", { opp: "Crystal Palace", ha: "H", comp: "Carabao Cup" })] };
  r = await fixtureNews(fenv, ff, d, NOW); const m1 = await decrypt(fsent[0][1].body);
  ok(r.sent === 1 && fsent.length === 1 && fsent[0][0] === GOOD, "new fixture sent once, only to phones with the switch on and keys");
  ok(m1.title === "New fixture: Liverpool v Crystal Palace" && /Carabao Cup, Tue 12 Jan, 8:00pm/.test(m1.body) && m1.url === "#fixtures", "new fixture text " + JSON.stringify(m1));
  fsent = []; r = await fixtureNews(fenv, ff, d, NOW); ok(!fsent.length, "not sent twice");
  d.calendar[1] = C("2", "2027-01-02T15:00:00Z", { tbc: false, opp: "Coventry City", ha: "H" });
  fsent = []; await fixtureNews(fenv, ff, d, NOW); ok(fsent.length === 1 && /^Kick-off confirmed: Liverpool v Coventry City/.test((await decrypt(fsent[0][1].body)).title), "kick-off confirmed");
  d.calendar[0] = C("1", "2026-12-27T16:30:00Z");
  fsent = []; await fixtureNews(fenv, ff, d, NOW); const mv = await decrypt(fsent[0][1].body);
  ok(mv.title === "Kick-off moved: Hull City v Liverpool" && /Now Sun 27 Dec, 4:30pm/.test(mv.body), "kick-off moved " + JSON.stringify(mv));
  d.calendar[0] = C("1", "2026-12-27T16:32:00Z"); fsent = []; await fixtureNews(fenv, ff, d, NOW); ok(!fsent.length, "tiny time wobble ignored");
  d = { calendar: [...d.calendar, ...[10, 11, 12, 13, 14].map(i => C(String(i), `2027-08-${i}T14:00:00Z`))] };
  fsent = []; await fixtureNews(fenv, ff, d, NOW); ok(fsent.length === 1 && /5 fixture changes/.test((await decrypt(fsent[0][1].body)).title), "a new season is one alert, not a flood");
  d.fixtureNews = [{ id: "carabao-sf-draw", title: "Carabao Cup semi-final: Liverpool v Crystal Palace", body: "First leg at Anfield w/c 11 Jan." }, { id: "BAD ID", title: "x" }, { id: "no-title" }, null, "x"];
  fsent = []; await fixtureNews(fenv, ff, d, NOW); ok(fsent.length === 1 && (await decrypt(fsent[0][1].body)).title === "Carabao Cup semi-final: Liverpool v Crystal Palace", "cup draw news sent");
  fsent = []; await fixtureNews(fenv, ff, d, NOW); ok(!fsent.length, "cup draw news sent once");
  d = { calendar: [null, 5, { id: "<x>", ko: "2027-01-01T00:00:00Z" }, { id: "9", ko: "nope" }], fixtureNews: "x" };
  ok(!(await fixtureNews(fenv, ff, d, NOW)).error, "junk data doesn't break it");
  ok((await scheduled(fenv, Date.parse("2026-12-19T17:03:00Z"), async u => new Response(JSON.stringify({ calendar: [] })))).fixtures !== undefined, "runs at :03");
}
console.log("KV writes in this whole test:", env.SUBS.writes);

// the club's team sheet: read from liverpoolfc.com before ESPN has it, sent once, served to the app, never stale
{
  const K = Date.parse("2026-12-26T17:30:00Z"), F = { fixtures: [{ ko: "2026-12-26T17:30:00Z", tab: "Hull", espn: { league: "eng.1", id: "4242" } }], calendar: [{ id: "4242", opp: "Hull City", ko: "2026-12-26T17:30:00Z" }] };
  const page = (pub, xi) => `<html><script type="application/ld+json">{"@type":"NewsArticle","datePublished":"${pub}"}</script><p><strong>Liverpool:</strong> ${xi}.</p><p><strong>Subs:</strong> Mamardashvili, Gomez, Chiesa, Tsimikas, Muñoz.</p></html>`;
  const XI = "Alisson, Jacquet, Kerkez, Wirtz, Szoboszlai (c), Isak, Mac Allister, Gakpo, Barcola, Araujo, Nyoni";
  const S = "https://www.liverpoolfc.com/news/team-news-confirmed-liverpool-line-up-v-hull-city";
  const empty = JSON.parse(JSON.stringify(liveS)); empty.header.competitions[0].status.type.state = "pre"; empty.keyEvents = []; empty.rosters = [];
  data = F; espn = empty; sent = []; club = { "https://www.liverpoolfc.com/news": "<a href=\"/news/other\">x</a>", [S]: page("2025-04-02T15:30:00.000Z", XI) };
  r = await live(env, fetcher, null, K - 70 * 60e3);
  ok(!sent.length && !env.SUBS.m.has("xi:4242"), "last season's article with the same address is ignored " + JSON.stringify(r));
  let res = await handle(new Request("https://w.dev/lineup?id=4242", { headers: { Origin: "https://lancerfy.github.io" } }), env);
  ok(JSON.stringify(await res.json()) === "{}", "no team sheet yet: app gets nothing");
  club[S] = page("2026-12-26T16:30:00.000Z", XI); r = await live(env, fetcher, null, K - 59 * 60e3);
  ok(sent.length >= 2, "club team sheet alert goes out at once, before ESPN has it " + JSON.stringify(r));
  const t = await decrypt(sent[0][1].body);
  ok(t.title === "Liverpool team news v Hull City" && /^Starting XI: Alisson, Jacquet/.test(t.body) && /Subs: Mamardashvili/.test(t.body) && !/\(c\)/.test(t.body), "alert text " + JSON.stringify(t));
  res = await handle(new Request("https://w.dev/lineup?id=4242", { headers: { Origin: "https://lancerfy.github.io" } }), env); const j = await res.json();
  ok(j.xi.length === 11 && j.xi[4] === "Szoboszlai" && j.subs.length === 5 && res.headers.get("Access-Control-Allow-Origin") === "https://lancerfy.github.io", "app can read the team sheet");
  ok((await handle(new Request("https://w.dev/lineup?id=../x"), env)).status === 400, "bad id refused");
  const hits = clubHits.length; sent = []; r = await live(env, fetcher, null, K - 58 * 60e3);
  ok(!sent.length && clubHits.length === hits, "sent once; the club site isn't read again once found");
  const withXI = JSON.parse(JSON.stringify(liveS)); withXI.header.competitions[0].status.type.state = "pre"; withXI.keyEvents = []; espn = withXI;
  sent = []; r = await live(env, fetcher, null, K - 45 * 60e3); ok(!sent.length, "ESPN's line-up later isn't a second alert");
  // found through the club's news page when the address isn't the usual one; alarm when nobody has it
  env.SUBS.m.delete("m:4242"); env.SUBS.m.delete("xi:4242"); espn = empty; sent = [];
  club = { "https://www.liverpoolfc.com/news": "<a href=\"/news/team-news-confirmed-liverpool-line-up-v-hull-city-fa-cup\">x</a><a href=\"/news/wsl-team-news-confirmed-liverpool-line-up-v-hull\">w</a>" };
  r = await live(env, fetcher, null, K - 55 * 60e3); ok(!sent.length, "nothing yet, no alarm before 50 minutes");
  r = await live(env, fetcher, null, K - 50 * 60e3); ok(sent.length >= 2 && (await decrypt(sent[0][1].body)).title === "Liverpool line-up not in yet", "alarm at 50 minutes when no source has the team");
  sent = []; r = await live(env, fetcher, null, K - 49 * 60e3); ok(!sent.length, "alarm only once");
  club["https://www.liverpoolfc.com/news/team-news-confirmed-liverpool-line-up-v-hull-city-fa-cup"] = page("2026-12-26T16:45:00Z", XI);
  sent = []; r = await live(env, fetcher, null, K - 44 * 60e3); ok(sent.length >= 2 && !clubHits.some(u => /wsl-/.test(u)), "found via the news page (women's team ignored), sent when it appears");
  // hostile page: markup and junk names never make a team sheet
  ok(parseSheet(page("2026-12-26T16:30:00Z", "<img src=x onerror=alert(1)>, B, C, D, E, F, G, H, I, J, K")) === null && parseSheet(page("2026-12-26T16:30:00Z", "A1, B, C, D, E, F, G, H, I, J, K")) === null && parseSheet("Liverpool: " + "x".repeat(600)) === null, "junk rejected");
  // ESPN down: the club sheet still goes out
  env.SUBS.m.delete("m:4242"); env.SUBS.m.delete("xi:4242"); club[S] = page("2026-12-26T16:30:00Z", XI); sent = [];
  const fe = async (u, o) => u.includes("site.api.espn.com") ? new Response("down", { status: 503 }) : fetcher(u, o);
  r = await live(env, fe, null, K - 60 * 60e3); ok(sent.length >= 2, "ESPN down: team sheet still sent " + JSON.stringify(r));
}

// the Premier League's own feed: formation and positions as announced (Szoboszlai at right-back v Spurs)
{
  const plOne = JSON.parse(fs.readFileSync(new URL("./pl-lineup-sample.json", import.meta.url))), plList = JSON.parse(fs.readFileSync(new URL("./pl-fixtures-sample.json", import.meta.url)));
  const K = Date.parse("2026-12-19T17:30:00Z"); plList.content[0].kickoff.millis = K;
  data = { fixtures: [{ ko: "2026-12-19T17:30:00Z", tab: "Tottenham", espn: { league: "eng.1", id: "5151" } }], calendar: [{ id: "5151", opp: "Tottenham Hotspur", ko: "2026-12-19T17:30:00Z" }] };
  const noXI = JSON.parse(JSON.stringify(plOne)); noXI.teamLists = [];
  const empty = JSON.parse(JSON.stringify(liveS)); empty.header.competitions[0].status.type.state = "pre"; empty.keyEvents = []; empty.rosters = [];
  espn = empty; club = {}; plf = { list: plList, one: noXI }; sent = [];
  r = await live(env, fetcher, null, K - 70 * 60e3); ok(!sent.length && plHits.length >= 2, "PL feed checked; no line-up yet, nothing sent");
  plf.one = plOne; sent = []; r = await live(env, fetcher, null, K - 60 * 60e3);
  const t = sent.length ? await decrypt(sent[0][1].body) : {};
  ok(sent.length >= 2 && t.body.startsWith("4-2-3-1: Alisson; Kerkez, Jacquet, Araujo, Szoboszlai; Nyoni, Mac Allister; Gakpo, Wirtz, Barcola; Isak. Subs: Tsimikas"), "alert has the real formation, left to right: " + t.body);
  const res = await handle(new Request("https://w.dev/lineup?id=5151", { headers: { Origin: "https://lancerfy.github.io" } }), env); const j = await res.json();
  ok(j.formation === "4-2-3-1" && j.rows[1][3] === "Dominik Szoboszlai" && j.rows[1].length === 4 && j.src === "pl", "app gets rows and formation");
  // a hostile or broken PL feed never makes a line-up
  const bad = JSON.parse(JSON.stringify(plOne)); const tl = bad.teamLists.find(x => x.teamId === 10); tl.formation.label = "<b>"; ok(plRows(bad) === null, "bad formation label rejected");
  const bad2 = JSON.parse(JSON.stringify(plOne)); bad2.teamLists.find(x => x.teamId === 10).formation.players[1].pop(); ok(plRows(bad2) === null, "10 players rejected");
  ok(plRows({}) === null && plRows({ teamLists: "x" }) === null, "junk rejected");
  // cups don't use the PL feed
  env.SUBS.m.delete("m:5151"); env.SUBS.m.delete("xi:5151"); data.fixtures[0].espn.league = "eng.league_cup"; plHits.length = 0; sent = [];
  r = await live(env, fetcher, null, K - 60 * 60e3); ok(!plHits.length, "cup game: PL feed not used");
}

// test alert: only to the device that asks, only if it is signed up, at most once every 2 minutes
{
  const T = u => req("/test", { body: JSON.stringify({ endpoint: GOOD, keys }) });
  sent = []; let res = await handle(T(), env, fetcher);
  const tj = await res.json(); ok(res.status === 200 && sent.length === 1 && sent[0][0] === GOOD, "test alert to this device only " + JSON.stringify(tj));
  const m = await decrypt(sent[0][1].body); ok(/^TEST: /.test(m.title) && /Szoboszlai/.test(m.body), "labelled as a test");
  sent = []; res = await handle(T(), env, fetcher); ok(res.status === 429 && !sent.length, "not again straight away");
  res = await handle(req("/test", { origin: "https://evil.com", body: JSON.stringify({ endpoint: GOOD, keys }) }), env, fetcher); ok(res.status === 403, "other sites refused");
  res = await handle(req("/test", { body: JSON.stringify({ endpoint: "https://fcm.googleapis.com/fcm/send/not-signed-up", keys }) }), env, fetcher); ok(res.status === 403 && !sent.length, "a device that isn't signed up gets nothing");
}
console.log(fail ? "PUSH FAIL " + fail : "PUSH PASS"); process.exit(fail ? 1 : 0);
