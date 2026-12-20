// Replay tests for the Sky Sports line-up source in the alert service (push/lib.js). Run: node test/sky.test.mjs
// Saved pages: Sky's Liverpool scores & fixtures (20 Dec 2026), the Spurs teams page (19 Dec) and Hull's before it's out.
import { skyMatches, skyLineup, live } from "../push/lib.js";
import fs from "fs";
import zlib from "zlib";
let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } };
const page = f => zlib.gunzipSync(fs.readFileSync(new URL("./sky/" + f, import.meta.url))).toString();
class KV { constructor() { this.m = new Map(); } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.m.set(k, v); } async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; } }
const SF = page("scores-fixtures.html.gz"), SPURS = page("teams-spurs.html.gz"), HULL = page("teams-hull-before.html.gz");

const ms = skyMatches(SF);
ok(ms.length === 8 && ms.some(m => m.opp === "Tottenham Hotspur" && m.url === "/football/liverpool-vs-tottenham-hotspur/7118417785078576232" && /19th December/.test(m.date)), "match cards read " + JSON.stringify(ms.slice(-3)));
ok(ms.every(m => /^\/football\/[a-z0-9-]+\/\d+$/.test(m.url)), "only safe match paths");
const l = skyLineup(SPURS);
ok(l && l.xi.length === 11 && l.xi[0] === "Alisson Becker" && l.xi.includes("Dominik Szoboszlai") && l.subs.length === 9 && l.subs.includes("Federico Chiesa"), "Liverpool XI and subs " + JSON.stringify(l));
ok(skyLineup(SPURS, "Spurs").xi.includes("Andy Robertson"), "the other column is Spurs'");
ok(skyLineup(HULL) === null, "before it's published: nothing");
ok(skyLineup("<div>junk</div>") === null && skyMatches('data-state="{&quot;bad') .length === 0, "junk ignored");
ok(skyMatches(SF.replace("\\/football\\/liverpool-vs-tottenham-hotspur\\/7118417785078576232", "javascript:alert(1)")).every(m => m.opp !== "Tottenham Hotspur"), "a bad link is dropped");

// replay the Spurs game with the Premier League feed and the club site down: Sky supplies the line-up alert
const env = { SUBS: new KV() }, hits = [];
const site = { fixtures: [{ id: "tottenham", tab: "Tottenham", ko: "2026-12-19T17:30:00Z", espn: { id: "401879200", league: "eng.1" } }], calendar: [{ id: "401879200", opp: "Tottenham Hotspur" }] };
const f = async u => { hits.push(u);
  if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(site));
  if (u === "https://www.skysports.com/liverpool-scores-fixtures") return new Response(SF);
  if (u === "https://www.skysports.com/football/liverpool-vs-tottenham-hotspur/teams/7118417785078576232") return new Response(SPURS);
  if (u.includes("site.api.espn.com")) return new Response(JSON.stringify({ header: { competitions: [{ status: { type: { state: "pre" } }, competitors: [] }] } }));
  return new Response("not found", { status: 404 }); };
await env.SUBS.put("m:401879200", "[]");
const r = await live(env, f, null, Date.parse("2026-12-19T16:35:00Z"));
const xi = JSON.parse(env.SUBS.m.get("xi:401879200") || "null");
ok(xi && xi.src === "sky" && xi.xi.length === 11 && r.events && r.events.includes("lu"), "line-up alert from Sky " + JSON.stringify(r));
ok(env.SUBS.m.get("sky:401879200") === "/football/liverpool-vs-tottenham-hotspur/7118417785078576232", "Sky match page remembered");
ok(JSON.parse(env.SUBS.m.get("xi:last")).src === "sky", "self-check sees the line-up was found");
const n = hits.filter(u => u.endsWith("/liverpool-scores-fixtures")).length;
await live(env, f, null, Date.parse("2026-12-19T16:36:00Z"));
ok(hits.filter(u => u.endsWith("/liverpool-scores-fixtures")).length === n && hits.filter(u => u.includes("/teams/")).length === 1, "once found, Sky isn't asked again");
// Sky down too: no crash, nothing stored
const env2 = { SUBS: new KV() }; await env2.SUBS.put("m:401879200", "[]");
const r2 = await live(env2, async u => u.startsWith("https://lancerfy.github.io/") ? new Response(JSON.stringify(site)) : u.includes("espn") ? new Response(JSON.stringify({ header: { competitions: [{ status: { type: { state: "pre" } }, competitors: [] }] } })) : new Response("", { status: 503 }), null, Date.parse("2026-12-19T16:35:00Z"));
ok(!env2.SUBS.m.get("xi:401879200"), "every source down: nothing stored, no crash " + JSON.stringify(r2));
console.log(fail ? `SKY FAIL (${fail})` : "SKY PASS"); process.exit(fail ? 1 : 0);
