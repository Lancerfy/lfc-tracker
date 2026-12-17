// Tests for the predictor game in the Worker (push/lib.js). Run: node test/predictor.test.mjs
import { predictor, snapModel, points, cors, handle } from "../push/lib.js";
let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } };
class KV { constructor() { this.m = new Map(); this.writes = 0; } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.writes++; this.m.set(k, v); } async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; } }
const env = { SUBS: new KV() }, O = "https://lancerfy.github.io", W = "https://lfc-alerts.example.workers.dev";
const KO = "2026-12-19T17:30:00Z", ko = Date.parse(KO);
let data = { fixtures: [{ id: "tottenham", tab: "Tottenham", ko: KO, espn: { league: "eng.1", id: "401879200" } }, { id: "hull", tab: "Hull", ko: "2026-12-26T17:30:00Z", espn: { league: "eng.1", id: "401878733" } }],
  proj: { matches: [{ id: "tottenham", score: "1-0" }, { id: "hull", score: "1-1" }] }, calendar: [{ id: "401879200", ha: "A" }, { id: "401878733", ha: "H" }] };
let espn = { header: { competitions: [{ status: { type: { state: "post" } }, competitors: [{ team: { id: "367" }, score: "1" }, { team: { id: "364" }, score: "2" }] }] } }, espnCalls = 0;
const fetcher = async u => { if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(data)); if (u.includes("site.api.espn.com")) { espnCalls++; return new Response(JSON.stringify(espn)); } return new Response("", { status: 404 }); };
const call = async (path, { body, method = "POST", origin = O, type = "application/json", now = ko - 36e5 } = {}) => {
  const req = new Request(W + path, { method, headers: { Origin: origin, "Content-Type": type }, body: body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body) });
  const r = await predictor(req, env, new URL(req.url), cors(req), fetcher, now); return r ? { status: r.status, j: await r.json() } : null;
};

ok(points([2, 1], [2, 1]) === 3 && points([1, 0], [2, 1]) === 1 && points([1, 1], [2, 1]) === 0 && points([0, 0], [1, 1]) === 1 && points(null, [1, 0]) === 0, "scoring: 3 exact, 1 result");
// creating and joining
ok((await call("/league/new", { body: { name: "Family", nick: "Dad" }, origin: "https://evil.com" })).status === 403, "other sites can't create leagues");
ok((await call("/league/new", { body: { name: "Family", nick: "Dad" }, type: "text/plain" })).status === 415, "JSON only");
ok((await call("/league/new", { body: "{bad" })).status === 400, "bad JSON refused");
ok((await call("/league/new", { body: "x".repeat(5000) })).status === 400, "huge body refused");
for (const bad of ["", " ", "<script>", "a".repeat(17), "x\u0000y", 5, null, "\"quote"]) ok((await call("/league/new", { body: { name: "Family", nick: bad } })).status === 400, "bad nickname refused " + JSON.stringify(bad));
for (const bad of ["", "<img src=x>", "a".repeat(31), {}]) ok((await call("/league/new", { body: { name: bad, nick: "Dad" } })).status === 400, "bad league name refused " + JSON.stringify(bad));
const A = (await call("/league/new", { body: { name: "The Family", nick: "Dad" } })).j;
ok(/^[a-z0-9]{12}$/.test(A.league) && /^[a-z0-9]{8}$/.test(A.player) && /^[a-z0-9]{32}$/.test(A.token), "league made " + JSON.stringify(A));
ok(!JSON.stringify([...env.SUBS.m.values()]).includes(A.token), "the secret token itself is never stored");
const B = (await call("/league/join", { body: { league: A.league, nick: "Mum" } })).j; ok(B.player && B.name === "The Family", "second player joins");
ok((await call("/league/join", { body: { league: A.league, nick: "dad" } })).status === 409, "duplicate nickname refused");
ok((await call("/league/join", { body: { league: "zzzzzzzzzzzz", nick: "Kid" } })).status === 404, "unknown league");
ok((await call("/league/join", { body: { league: "../../pl:x", nick: "Kid" } })).status === 400, "league id is checked");
// picks
const pick = (P, score, now, match = "401879200") => call("/pick", { body: { league: A.league, player: P.player, token: P.token, match, score }, now });
ok((await pick(A, [2, 1], ko - 36e5)).status === 200, "pick saved");
ok((await pick(A, [3, 1], ko - 30 * 60e3)).status === 200, "pick changed before kick-off");
ok((await pick(B, [1, 1], ko - 60e3)).status === 200, "second pick saved");
ok((await pick({ ...B, token: A.token }, [0, 5], ko - 60e3)).status === 403, "can't pick with someone else's token");
ok((await pick({ ...B, token: "a".repeat(32) }, [0, 5], ko - 60e3)).status === 403, "wrong token refused");
ok((await pick(A, [0, 0], ko)).status === 409, "picks lock at kick-off");
ok((await pick(A, [0, 0], ko + 60e3)).status === 409, "no picks after kick-off");
for (const s of [[-1, 0], [16, 0], [1.5, 0], ["2", 1], [1], [1, 2, 3], "2-1", null]) ok((await pick(A, s, ko - 36e5)).status === 400, "bad score refused " + JSON.stringify(s));
ok((await pick(A, [1, 0], ko - 36e5, "999")).status === 400, "only listed games");
ok((await pick(A, [1, 0], ko - 36e5, "401879200;x")).status === 400, "match id checked");
// model snapshot
ok((await snapModel(env, data, ko - 36e5)) === 1, "app's pick saved for the game nobody picked yet"); ok((await snapModel(env, data, ko - 36e5)) === 0, "no rewrite when unchanged");
data.proj.matches[0].score = "4-4"; ok((await snapModel(env, data, ko + 60e3)) === 0, "app's pick frozen after kick-off");
// viewing
let v = (await call("/league?id=" + A.league, { method: "GET", now: ko - 60e3 })).j;
const t = v.matches.find(m => m.id === "401879200");
ok(t && t.picks[A.player] === "hidden" && t.picks[B.player] === "hidden" && t.model === null, "picks and the app's pick hidden before kick-off");
ok(!JSON.stringify(v).includes(A.token) && !JSON.stringify(v).includes('"t"'), "no tokens or hashes in the league view");
ok(espnCalls === 0, "no ESPN calls before the game");
v = (await call("/league?id=" + A.league, { method: "GET", now: ko + 60 * 60e3 })).j;
ok(JSON.stringify(v.matches.find(m => m.id === "401879200").picks[A.player]) === "[3,1]" && espnCalls === 0, "picks shown once kicked off; no result fetch mid-game");
v = (await call("/league?id=" + A.league, { method: "GET", now: ko + 3 * 36e5 })).j;
const m1 = v.matches.find(m => m.id === "401879200");
ok(JSON.stringify(m1.result) === "[2,1]" && JSON.stringify(m1.model) === "[1,0]", "result from ESPN (Liverpool first) and frozen app pick " + JSON.stringify(m1));
const T = Object.fromEntries(v.table.map(x => [x.nick, x.pts]));
ok(T.Dad === 1 && T.Mum === 0 && T["The app"] === 1, "table " + JSON.stringify(v.table));
const calls = espnCalls; await call("/league?id=" + A.league, { method: "GET", now: ko + 4 * 36e5 }); ok(espnCalls === calls, "final score cached");
ok((await call("/league?id=bad", { method: "GET" })).status === 400 && (await call("/league?id=zzzzzzzzzzzz", { method: "GET" })).status === 404, "bad league views");
// odd data in data.json doesn't break anything
data = { fixtures: [null, 5, { ko: "x", espn: { id: "1" } }, { ko: KO, espn: { id: "<x>" } }], proj: null };
ok((await snapModel(env, data, ko - 36e5)) === 0, "junk fixtures ignored");
ok((await call("/league?id=" + A.league, { method: "GET", now: ko + 5 * 36e5 })).status === 200, "view works with junk data");
// limits
for (let i = 0; i < 18; i++) await call("/league/join", { body: { league: A.league, nick: "P" + i } });
ok((await call("/league/join", { body: { league: A.league, nick: "Extra" } })).status === 429, "20 players a league");
env.SUBS.m.set("pc", "200"); ok((await call("/league/new", { body: { name: "More", nick: "X" } })).status === 429, "league cap");
// wired into the Worker
ok((await handle(new Request(W + "/league?id=bad", { headers: { Origin: O } }), env)).status === 400, "routed through the Worker");
ok((await handle(new Request(W + "/nope", { method: "POST", headers: { Origin: O } }), env)).status === 404, "other paths still 404");
console.log(fail ? "PREDICTOR FAIL " + fail : "PREDICTOR PASS"); process.exit(fail ? 1 : 0);
