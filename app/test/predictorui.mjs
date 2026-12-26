// Predictor game, end to end: two phones start and join a league through the real Worker code
// (push/lib.js, with an in-memory store), pick scores, and see the table and results.
import { createRequire } from "module"; import { predictor, cors } from "../push/lib.js";
import http from "http"; import fs from "fs"; import path from "path"; import os from "os"; import cp from "child_process"; import url from "url";
const require = createRequire(import.meta.url); const { chromium } = require("playwright");
const SRC = path.join(path.dirname(url.fileURLToPath(import.meta.url)), ".."), T = fs.mkdtempSync(path.join(os.tmpdir(), "lfcpred-"));
for (const f of ["template.html", "data.json", "model.json", "projections.json", "oppauto.json", "ratings.json", "reports.json", "academy.json", "build.py", "ics.py", "sw.template.js"]) if (fs.existsSync(path.join(SRC, f))) fs.copyFileSync(path.join(SRC, f), path.join(T, f));
fs.cpSync(path.join(SRC, "site"), path.join(T, "site"), { recursive: true }); fs.cpSync(path.join(SRC, "modules"), path.join(T, "modules"), { recursive: true }); fs.mkdirSync(path.join(T, "push"));
const W = "https://lfc-alerts.test.workers.dev"; fs.writeFileSync(path.join(T, "push", "config.json"), JSON.stringify({ url: W }));
{ const dp = path.join(T, "data.json"), d = JSON.parse(fs.readFileSync(dp, "utf8")); d.fixtures = d.fixtures.filter(f => Date.parse(f.ko) > Date.now()); fs.writeFileSync(dp, JSON.stringify(d)); }   // as on a day with no game in progress
cp.execFileSync("python3", ["-I", path.join(T, "build.py")]);
const SITE = path.join(T, "site"), data = JSON.parse(fs.readFileSync(path.join(SITE, "data.json"), "utf8"));
const fx = data.fixtures.find(f => f.espn && Date.parse(f.ko) > Date.now()), KO = Date.parse(fx.ko), EID = String(fx.espn.id);
class KV { constructor() { this.m = new Map(); } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.m.set(k, v); } async delete(k) { this.m.delete(k); } }
const env = { SUBS: new KV() }; let NOW = Date.now();
const fetcher = async u => u.includes("espn") ? new Response(JSON.stringify({ header: { competitions: [{ status: { type: { state: "post" } }, competitors: [{ team: { id: "364" }, score: "2" }, { team: { id: "9" }, score: "1" }] }] } })) : new Response(JSON.stringify(data));
const types = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png", ".webmanifest": "application/manifest+json" };
const srv = http.createServer((q, r) => { let f = decodeURIComponent(q.url.split("?")[0]); if (f === "/") f = "/index.html"; const fp = path.join(SITE, path.normalize(f));
  if (!fp.startsWith(SITE) || !fs.existsSync(fp)) { r.writeHead(404); return r.end(); } r.writeHead(200, { "content-type": types[path.extname(fp)] || "application/octet-stream" }); fs.createReadStream(fp).pipe(r); });
srv.listen(0, "127.0.0.1", async () => {
  const origin = `http://127.0.0.1:${srv.address().port}`; let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } }; const errs = [];
  const b = await chromium.launch();
  const phone = async () => { const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); await ctx.route(/fonts\.|espn/, r => r.abort());
    await ctx.route(W + "/**", async r => { const q = r.request(), H = { "access-control-allow-origin": origin, "access-control-allow-headers": "Content-Type", "access-control-allow-methods": "GET, POST" };
      if (q.method() === "OPTIONS") return r.fulfill({ status: 204, headers: H });
      const req = new Request(q.url(), { method: q.method(), headers: { Origin: "https://lancerfy.github.io", "Content-Type": q.headers()["content-type"] || "" }, body: q.method() === "POST" ? q.postData() : undefined });
      const res = await predictor(req, env, new URL(req.url), cors(req), fetcher, NOW); if (!res) return r.fulfill({ status: 404, body: "{}", headers: H });   // other Worker calls (e.g. /lineup on a match day)
      return r.fulfill({ status: res.status, body: await res.text(), contentType: "application/json", headers: H }); });
    const p = await ctx.newPage(); p.on("pageerror", e => errs.push(e.message)); p.on("dialog", d => { p.lastDialog = d.message(); d.dismiss(); });
    await p.addInitScript(() => { window.__csp = []; document.addEventListener("securitypolicyviolation", e => window.__csp.push(e.violatedDirective)); }); return p; };
  const dad = await phone(), mum = await phone();
  await dad.goto(origin + "/#predictor"); await dad.waitForSelector("#pdnew");
  await dad.fill("#pdname", "<img src=x onerror=window.pwned=1>"); await dad.fill("#pdnick", "Dad"); await dad.click("#pdnew button"); await dad.waitForTimeout(300);
  ok(/League names/.test(await dad.locator("#pderr").innerText()), "unsafe league name refused with a message");
  await dad.fill("#pdname", "The Family"); await dad.click("#pdnew button"); await dad.waitForSelector(".pdm");
  const st = await dad.evaluate(() => JSON.parse(localStorage.getItem("lfc-predictor")));
  ok(st && st.league && st.token && st.nick === "Dad", "league saved on the device");
  await dad.fill(`.pdm[data-id="${EID}"] input >> nth=0`, "2"); await dad.fill(`.pdm[data-id="${EID}"] input >> nth=1`, "1"); await dad.click(`.pdm[data-id="${EID}"] button`); await dad.waitForTimeout(400);
  ok(/Saved: Liverpool 2–1/.test(await dad.locator(`.pdm[data-id="${EID}"]`).innerText()), "pick saved and shown");
  const CODE = st.league.toUpperCase().replace(/(.{4})(?=.)/g, "$1-");
  ok((await dad.locator(".pdc").innerText()) === CODE, "league code shown in the league: " + CODE);
  // a phone opening the invite link in Safari is told the code to type in the Home Screen app
  const safari = await phone(); await safari.goto(origin + "/#predictor?join=" + st.league); await safari.waitForSelector("#pdjoin");
  ok((await safari.locator("#pdcodeshow").innerText()) === CODE && /Home Screen/.test(await safari.locator(".pdcode").innerText()), "browser invite page shows the code for the app");
  // Mum joins inside the Home Screen app by typing the code
  await mum.addInitScript(() => { const m = window.matchMedia.bind(window); window.matchMedia = q => /standalone/.test(q) ? { matches: true, addEventListener() {}, removeEventListener() {} } : m(q); });
  await mum.goto(origin + "/#predictor"); await mum.waitForSelector("#pdcodeform");
  await mum.fill("#pdcodein", "ABC"); await mum.click("#pdcodeform button"); ok(/12 letters/.test(await mum.locator("#pdcodeerr").innerText()), "short code refused");
  await mum.fill("#pdcodein", "<b>x</b>" + "z".repeat(4)); await mum.click("#pdcodeform button"); ok(/12 letters/.test(await mum.locator("#pdcodeerr").innerText()), "junk code refused");
  await mum.fill("#pdcodein", " " + CODE.toLowerCase().replace(/-/g, " ") + " "); await mum.click("#pdcodeform button"); await mum.waitForSelector("#pdjoin");
  ok(/Join The Family/.test(await mum.locator("#pdjoin").innerText()), "code (any case, spaces) opens the league");
  ok(!(await mum.locator(".pdcode").count()), "no 'use the app' box inside the app");
  await mum.fill("#pdnick", "dad"); await mum.click("#pdjoin button"); await mum.waitForTimeout(300);
  ok(/already uses/.test(await mum.locator("#pderr").innerText()), "taken nickname refused");
  await mum.fill("#pdnick", "Mum"); await mum.click("#pdjoin button"); await mum.waitForSelector(".pdm");
  ok(!(await mum.evaluate(() => location.hash)).includes("join"), "join link cleared after joining");
  await mum.fill(`.pdm[data-id="${EID}"] input >> nth=0`, "1"); await mum.fill(`.pdm[data-id="${EID}"] input >> nth=1`, "1"); await mum.click(`.pdm[data-id="${EID}"] button`); await mum.waitForTimeout(400);
  ok((await mum.locator(".pdt tbody tr").count()) === 3, "table: Dad, Mum and the app");
  ok(!(await mum.locator(".pdp").count()), "no one's picks shown before kick-off");
  ok(!(await mum.locator("#pdbody").innerText()).includes("2–1"), "Dad's pick is hidden from Mum");
  NOW = KO + 3 * 36e5; await dad.evaluate(() => { location.hash = "more"; }); await dad.evaluate(() => { location.hash = "predictor"; }); await dad.waitForSelector(".pdp");
  const res = await dad.locator(".pdp").first().innerText();
  ok(/Liverpool 2–1/.test(res) && /Dad 2–1 · 3 pts/.test(res) && /Mum 1–1 · 0 pts/.test(res), "results with points: " + res.replace(/\n/g, " | "));
  ok(/^Dad\s+3/.test(await dad.locator(".pdt tbody tr").first().innerText()), "Dad tops the table");
  NOW = KO - 60e3; await mum.fill(`.pdm[data-id="${EID}"] input >> nth=0`, "20"); await mum.click(`.pdm[data-id="${EID}"] button`); await mum.waitForTimeout(200);
  NOW = KO + 60e3; await mum.fill(`.pdm[data-id="${EID}"] input >> nth=0`, "3"); await mum.click(`.pdm[data-id="${EID}"] button`); await mum.waitForTimeout(400);
  ok(/kicked off/.test(mum.lastDialog || ""), "late pick refused with a message: " + mum.lastDialog);
  for (const p of [dad, mum, safari]) { ok(!(await p.evaluate(() => window.pwned)), "no script ran"); ok(!(await p.evaluate(() => window.__csp.length)), "no CSP violations"); }
  await dad.evaluate(() => { location.hash = "more"; }); ok(await dad.locator('#morel a[href="#predictor"]').isVisible(), "Predictor is listed under More");
  await dad.screenshot({ path: path.join(os.tmpdir(), "pred-more.png") }); await dad.evaluate(() => { location.hash = "predictor"; }); await dad.waitForSelector(".pdp"); await dad.screenshot({ path: path.join(os.tmpdir(), "pred.png"), fullPage: true });
  ok(!errs.length, "page errors: " + errs.join("; "));
  await b.close(); srv.close(); fs.rmSync(T, { recursive: true, force: true });
  console.log(fail ? "PREDICTOR UI FAIL " + fail : "PREDICTOR UI PASS"); process.exit(fail ? 1 : 0);
});
