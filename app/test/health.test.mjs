// Replay tests for the alert service's self-checks and self-repair (push/health.js). Run: node test/health.test.mjs
// Each block replays one failure with real ESPN data (test/espn-schedule-sample.json: Spurs 2-1, 19 Dec 2026).
import { problems, selfCheck, healthTick, latestGame, ISSUE_TITLE } from "../push/health.js";
import { scheduled, handle } from "../push/lib.js";
import fs from "fs";
import zlib from "zlib";
let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } };
class KV { constructor() { this.m = new Map(); this.writes = 0; } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.writes++; this.m.set(k, v); } async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; } }
const SCHED = JSON.parse(fs.readFileSync(new URL("./espn-schedule-sample.json", import.meta.url)));
const T = s => Date.parse(s);
const KO = T("2026-12-19T17:30Z"), FT = KO + 115 * 60e3;
const good = { updated: "2026-12-19T20:05:00Z", reports: { games: [{ id: "401879200", gf: 2, ga: 1 }, { id: "401932187", gf: 4, ga: 2 }] } };
const noSpurs = { updated: "2026-12-19T20:05:00Z", reports: { games: [{ id: "401932187", gf: 4, ga: 2 }] } };

// --- the checks themselves ---
const g = latestGame(SCHED.events, T("2026-12-20T12:00Z"));
ok(g && g.id === "401879200" && g.gf === 2 && g.ga === 1 && /Tottenham/.test(g.opp), "latest competitive game is Spurs 2-1 " + JSON.stringify(g));
const fr = JSON.parse(JSON.stringify(SCHED)); fr.events.find(e => /friendly/.test(e.league.slug)).date = "2026-12-20T10:00Z";
ok(latestGame(fr.events, T("2026-12-20T15:00Z")).id === "401879200", "a friendly is never 'the latest result'");
ok(problems(good, SCHED.events, T("2026-12-20T12:00Z")).length === 0, "all good: no problems");
ok(problems(noSpurs, SCHED.events, FT + 5 * 60e3).length === 0, "just after full time: give it 10 minutes");
let p = problems(noSpurs, SCHED.events, FT + 60 * 60e3);
ok(p.length === 1 && p[0].key === "result" && !p[0].hard, "result missing an hour after FT: repair, not yet an issue");
p = problems(noSpurs, SCHED.events, FT + 3.2 * 36e5);
ok(p.length === 1 && p[0].key === "result" && p[0].hard && /Liverpool 2-1 Tottenham/.test(p[0].msg), "result missing 3h after FT: hard " + JSON.stringify(p));
p = problems(noSpurs, SCHED.events, FT + 2 * 36e5, { id: "401879200", at: FT + 90 * 60e3 });
ok(p.length === 1 && !p[0].hard, "real full-time time (extra time) is used when the service saw it");
p = problems({ ...good, reports: { games: [{ id: "401879200", gf: 1, ga: 1 }] } }, SCHED.events, FT + 4 * 36e5);
ok(p.length === 1 && /shows 1-1/.test(p[0].msg), "wrong score is a problem");
p = problems({ ...good, updated: "2026-12-18T15:00:00Z" }, SCHED.events, T("2026-12-19T17:01Z"));
ok(p.length === 1 && p[0].key === "data" && p[0].hard, "data over 26 hours old");
ok(problems(null, SCHED.events, FT + 60e3)[0].key === "data", "unreadable data.json");
ok(problems(noSpurs, null, FT + 5 * 36e5).length === 0, "ESPN down: no false alarm on results");
ok(problems(noSpurs, SCHED.events, FT + 8 * 24 * 36e5).filter(x => x.key === "result").length === 0, "results over a week old aren't chased");

// --- repair first, then ONE issue, then close it ---
function world() {
  const w = { data: noSpurs, gh: [], issues: [], ghStatus: 0 };
  w.fetch = async (u, o = {}) => {
    if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(w.data));
    if (u.includes("site.api.espn.com") && u.includes("/schedule")) return new Response(JSON.stringify(SCHED));
    if (u.includes("site.api.espn.com")) return new Response("{}", { status: 404 });
    if (u.startsWith("https://api.github.com/repos/Lancerfy/lfc-tracker/")) {
      const path = u.slice("https://api.github.com/repos/Lancerfy/lfc-tracker".length), body = o.body ? JSON.parse(o.body) : null;
      ok(o.headers.Authorization === "Bearer tok", "token sent only to GitHub's API");
      w.gh.push([o.method || "GET", path, body]);
      if (w.ghStatus) return new Response('{"message":"Bad credentials"}', { status: w.ghStatus });
      if (path.startsWith("/actions/workflows/daily.yml/dispatches")) return new Response(null, { status: 204 });
      if (path.startsWith("/issues?")) return new Response(JSON.stringify(w.issues.filter(i => i.state === "open")));
      if (path === "/issues" && o.method === "POST") { const i = { number: 7 + w.issues.length, title: body.title, state: "open" }; w.issues.push(i); return new Response(JSON.stringify(i), { status: 201 }); }
      const m = /^\/issues\/(\d+)$/.exec(path); if (m && o.method === "PATCH") { w.issues.find(i => i.number === +m[1]).state = body.state; return new Response("{}"); }
      if (/^\/issues\/\d+\/comments$/.test(path)) return new Response("{}", { status: 201 });
    }
    throw new Error("unexpected fetch " + u);
  };
  return w;
}
const dispatches = w => w.gh.filter(x => x[1].includes("dispatches"));
{
  const w = world(), env = { SUBS: new KV(), GH_TOKEN: "tok" };
  let t = FT + 20 * 60e3, r = await selfCheck(env, w.fetch, t, w.data);
  ok(r.repairs === 1 && !r.issue && dispatches(w).length === 1 && dispatches(w)[0][2].inputs.mode === "full", "missing result: first a full refresh " + JSON.stringify(r));
  r = await selfCheck(env, w.fetch, t + 10 * 60e3, w.data);
  ok(dispatches(w).length === 1, "no second refresh within 30 minutes");
  for (let k = 1; k <= 8; k++) r = await selfCheck(env, w.fetch, t + k * 30 * 60e3, w.data);
  ok(w.issues.length === 1 && w.issues[0].title === ISSUE_TITLE && r.issue === 7, "still missing after 3h and repeated repairs: one issue " + JSON.stringify(r));
  const body = w.gh.find(x => x[1] === "/issues" && x[0] === "POST")[2].body;
  ok(/Liverpool 2-1 Tottenham/.test(body) && !/@/.test(body), "issue says what's wrong, no @mentions");
  const n = dispatches(w).length;
  for (let k = 9; k <= 14; k++) await selfCheck(env, w.fetch, t + k * 30 * 60e3, w.data);
  ok(w.issues.length === 1, "never a second issue");
  ok(dispatches(w).length - n <= 2, "once the issue is open, repairs slow to every 3 hours " + (dispatches(w).length - n));
  w.data = good; r = await selfCheck(env, w.fetch, t + 20 * 36e5, w.data);
  ok(w.issues[0].state === "closed" && !r.issue && r.problems.length === 0, "fixed: issue closed automatically");
  const before = w.gh.length; await selfCheck(env, w.fetch, t + 21 * 36e5, w.data);
  ok(w.gh.length === before, "all good: no GitHub calls");
}
{ // the issue was opened earlier by GitHub's own check: reuse it, don't open another
  const w = world(), env = { SUBS: new KV(), GH_TOKEN: "tok" }; w.issues.push({ number: 3, title: ISSUE_TITLE, state: "open" });
  w.data = { ...good, updated: "2026-12-17T05:20:00Z" };
  for (let k = 0; k < 4; k++) await selfCheck(env, w.fetch, T("2026-12-20T12:05Z") + k * 31 * 60e3, w.data);
  ok(w.issues.length === 1, "existing open issue reused " + w.issues.length);
}
{ // a GitHub token that has expired: the checks still run, no crash, health shows it
  const w = world(), env = { SUBS: new KV(), GH_TOKEN: "tok" }; w.ghStatus = 401;
  const r = await selfCheck(env, w.fetch, FT + 60 * 60e3, w.data);
  ok(r.gh === 401 && w.issues.length === 0, "bad token recorded " + JSON.stringify(r));
  await healthTick(env, T("2026-12-20T13:50Z"), w.fetch, async () => w.data, {});
  ok(JSON.parse(env.SUBS.m.get("hb")).gh === "fail 401", "heartbeat reports the failing token");
}
{ // no token at all: no GitHub calls, checks still recorded
  const w = world(), env = { SUBS: new KV() };
  const r = await healthTick(env, FT + 61 * 60e3 - ((FT + 61 * 60e3) % 60e3) + 0, w.fetch, async () => w.data, {});
  ok(w.gh.length === 0, "no token: GitHub never called");
}

// --- the every-minute timer: heartbeat, hourly check, refresh after full time ---
{
  const w = world(), env = { SUBS: new KV(), GH_TOKEN: "tok" }; w.data = good;
  await healthTick(env, T("2026-12-20T10:03Z"), w.fetch, async () => w.data, { live: { skipped: "no game on" } });
  const hb = JSON.parse(env.SUBS.m.get("hb")); ok(hb.at === T("2026-12-20T10:03Z") && hb.errs.length === 0, "first heartbeat written at once");
  const k0 = env.SUBS.writes; for (const t of ["10:04", "10:06", "10:09", "10:14"]) await healthTick(env, T("2026-12-20T" + t + "Z"), w.fetch, async () => w.data, {});
  ok(env.SUBS.writes === k0, "no write between heartbeats (KV free plan: 1,000 writes a day)");
  await healthTick(env, T("2026-12-20T10:15Z"), w.fetch, async () => w.data, {}); ok(JSON.parse(env.SUBS.m.get("hb")).at === T("2026-12-20T10:15Z"), "heartbeat every 15 minutes");
  await healthTick(env, T("2026-12-20T10:16Z"), w.fetch, async () => w.data, { tickets: "TypeError: boom" });
  ok(JSON.parse(env.SUBS.m.get("hb")).errs[0] === "tickets", "a failing job shows on the heartbeat at once");
  const k1 = env.SUBS.writes; await healthTick(env, T("2026-12-20T10:17Z"), w.fetch, async () => w.data, { tickets: "TypeError: boom" }); ok(env.SUBS.writes === k1, "the same failure isn't rewritten every minute");
  { const e2 = { SUBS: new KV() }; await e2.SUBS.put("hb", JSON.stringify({ at: T("2026-12-20T09:00Z"), errs: [], gh: "none" }));
    await healthTick(e2, T("2026-12-20T10:01Z"), w.fetch, async () => w.data, {}); ok(JSON.parse(e2.SUBS.m.get("hb")).at === T("2026-12-20T10:01Z"), "stale heartbeat (after a redeploy) refreshed within a minute"); }
  await healthTick(env, T("2026-12-20T10:50Z"), w.fetch, async () => w.data, {});
  ok(dispatches(w).length === 1 && dispatches(w)[0][2].inputs.mode === "check" && dispatches(w)[0][2].inputs.why === "hourly", "hourly quick check at :50");
  ok(JSON.parse(env.SUBS.m.get("hb")).gh === "ok", "heartbeat says GitHub is reachable");
  w.data = { ...good, updated: "2026-12-20T23:00:00Z" };
  let day = 0; for (let m = 0; m < 1440; m++) { const k = env.SUBS.writes; await healthTick(env, T("2026-12-21T00:00Z") + m * 60e3, w.fetch, async () => w.data, {}); day += env.SUBS.writes - k; }
  ok(day <= 130, "a normal day costs under 130 KV writes (was ~520) " + day); console.log("heartbeat-day KV writes:", day);
  ok(dispatches(w).length === 25, "24 hourly checks a day " + dispatches(w).length);
}
{ // replay of the Spurs game: full time seen by live() -> refresh 10 minutes later, once
  const env = { SUBS: new KV(), GH_TOKEN: "tok" }, w = world(); w.data = good;
  const espn = JSON.parse(zlib.gunzipSync(fs.readFileSync(new URL("./espn-summary-spurs.json.gz", import.meta.url))));
  const site = { fixtures: [{ id: "tottenham", tab: "Tottenham", ko: "2026-12-19T17:30:00Z", espn: { id: "401879200", league: "eng.1" } }], calendar: [], reports: good.reports, updated: good.updated };
  const f = async (u, o) => { if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(site));
    if (u.includes("/summary?")) return new Response(JSON.stringify(espn)); if (u.startsWith("https://footballapi.pulselive.com/") || u.startsWith("https://www.liverpoolfc.com/")) return new Response("{}", { status: 404 });
    return w.fetch(u, o); };
  const st = (((espn.header || {}).competitions || [])[0] || {}).status;
  if (((st || {}).type || {}).state === "post") {
    await env.SUBS.put("m:401879200", "[]");   // watched from before kick-off, nothing seen yet
    await scheduled(env, T("2026-12-19T19:26Z"), f);
    const q = JSON.parse(env.SUBS.m.get("ftq") || "null");
    ok(q && q.id === "401879200" && !q.sent, "live() notes full time " + JSON.stringify(q));
    await scheduled(env, T("2026-12-19T19:31Z"), f); ok(dispatches(w).length === 0, "not before 10 minutes");
    await scheduled(env, T("2026-12-19T19:36Z"), f); await scheduled(env, T("2026-12-19T19:37Z"), f);
    const d = dispatches(w); ok(d.length === 1 && d[0][2].inputs.why === "after full time" && d[0][2].inputs.mode === "full", "one full refresh after full time " + JSON.stringify(d));
    ok(JSON.parse(env.SUBS.m.get("xi:last") || "{}").id === "401879200", "line-up found is recorded for the checks");
  } else console.log("note: live sample isn't a finished game; full-time replay skipped");
  // GET /health
  const h = await (await handle(new Request("https://x.workers.dev/health?id=401879200", { method: "GET" }), env)).json();
  ok(h.github && "problems" in h && h.lineupFound === true, "/health answers " + JSON.stringify(h));
  ok(!JSON.stringify(h).includes("tok"), "/health never shows the token");
  const bad = await (await handle(new Request("https://x.workers.dev/health?id=../../s:", { method: "GET" }), env)).json();
  ok(!("lineupFound" in bad), "/health ignores a bad id");
}
console.log(fail ? `HEALTH FAIL (${fail})` : "HEALTH PASS"); process.exit(fail ? 1 : 0);
