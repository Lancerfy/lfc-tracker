// Unit and security tests for the alert service (push/worker.js). Run: node test/push.test.mjs
import { handle, check, validEndpoint } from "../push/lib.js";
let fail = 0; const ok = (c, m) => { if (!c) { fail++; console.log("FAIL", m); } };
class KV { constructor() { this.m = new Map(); } async get(k) { return this.m.has(k) ? this.m.get(k) : null; } async put(k, v) { this.m.set(k, v); } async delete(k) { this.m.delete(k); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; } }
const kp = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
const env = { SUBS: new KV(), VAPID_JWK: JSON.stringify(await crypto.subtle.exportKey("jwk", kp.privateKey)) };
const O = "https://lancerfy.github.io", W = "https://lfc-alerts.example.workers.dev";
const req = (path, { method = "POST", origin = O, body, type = "application/json" } = {}) => new Request(W + path, { method, headers: { Origin: origin, "Content-Type": type }, body });
const GOOD = "https://fcm.googleapis.com/fcm/send/abc123", APPLE = "https://web.push.apple.com/QWERTY";

// endpoint validation
for (const e of [GOOD, APPLE, "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-par02p.notify.windows.com/w/?token=1"]) ok(validEndpoint(e), "should accept " + e);
for (const e of ["http://fcm.googleapis.com/x", "https://evil.com/x", "https://fcm.googleapis.com.evil.com/x", "javascript:alert(1)", "https://user:pw@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://169.254.169.254/", 5, null, "https://fcm.googleapis.com/" + "a".repeat(2000)]) ok(!validEndpoint(e), "should reject " + e);

// HTTP surface
ok((await handle(req("/subscribe", { method: "OPTIONS", origin: "https://evil.com" }), env)).status === 403, "preflight from other site");
ok((await handle(req("/subscribe", { method: "OPTIONS" }), env)).status === 204, "preflight from the app");
const v = await (await handle(req("/vapid", { method: "GET" }), env)).json(); ok(typeof v.key === "string" && v.key.length === 87, "public key served");
ok((await handle(req("/subscribe", { origin: "https://evil.com", body: JSON.stringify({ endpoint: GOOD }) }), env)).status === 403, "sign-up from other site refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: "https://evil.com/x" }) }), env)).status === 400, "bad endpoint refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD }), type: "text/plain" }), env)).status === 415, "wrong content type refused");
ok((await handle(req("/subscribe", { body: "x".repeat(5000) }), env)).status === 400, "oversized body refused");
ok((await handle(req("/subscribe", { body: "{not json" }), env)).status === 400, "garbage refused");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD }) }), env)).status === 200, "good sign-up");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: APPLE }) }), env)).status === 200, "apple sign-up");
ok((await handle(req("/subscribe", { body: JSON.stringify({ endpoint: GOOD }) }), env)).status === 200, "repeat sign-up");
ok([...env.SUBS.m.keys()].filter(k => k.startsWith("s:")).length === 2, "two stored, no duplicates");
ok((await handle(req("/admin", { method: "GET" }), env)).status === 404, "no other routes");
ok(!(await (await handle(req("/vapid", { method: "GET" }), env)).text()).includes('"d"'), "private key never served");

// sending
let data = {}, sent = [], status = {};
const fetcher = async (u, o) => { if (u.startsWith("https://lancerfy.github.io/")) return new Response(JSON.stringify(data)); sent.push([u, o]); return new Response("", { status: status[u] || 201 }); };
ok((await check(env, fetcher)).skipped === "no alert", "no alert, nothing sent");
data = { push: { id: "a1", title: "t" } };
ok((await check(env, fetcher)).skipped === "first run" && !sent.length, "first run doesn't send the old alert");
ok((await check(env, fetcher)).skipped === "already sent", "same alert not resent");
data = { push: { id: "a2", title: "Tickets" } }; status[APPLE] = 410;
const r = await check(env, fetcher);
ok(r.sent === 1 && r.removed === 1 && sent.length === 2, "sent to live phones, dropped expired one " + JSON.stringify(r));
ok(!env.SUBS.m.has([...env.SUBS.m.keys()].find(k => env.SUBS.m.get(k) === APPLE)), "expired sign-up deleted");
const [ep, opt] = sent.find(s => s[0] === GOOD);
ok(opt.headers["Content-Length"] === "0" && opt.headers.TTL, "ping carries no data");
const m = opt.headers.Authorization.match(/^vapid t=([^.]+)\.([^.]+)\.([^,]+), k=(.+)$/); ok(m, "vapid header shape");
const pl = JSON.parse(Buffer.from(m[2], "base64url")); ok(pl.aud === "https://fcm.googleapis.com" && pl.exp > Date.now() / 1000 && /^https:/.test(pl.sub), "jwt claims");
ok(await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, kp.publicKey, Buffer.from(m[3], "base64url"), new TextEncoder().encode(m[1] + "." + m[2])), "jwt signature verifies");
data = { push: { id: 5 } }; ok((await check(env, fetcher)).skipped === "no alert", "malformed alert ignored");
console.log(fail ? "PUSH FAIL " + fail : "PUSH PASS"); process.exit(fail ? 1 : 0);
