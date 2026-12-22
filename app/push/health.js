// Self-checks and self-repair for Liverpool FC Tracker, run by the alert service's every-minute timer.
// Plain code, no AI, nobody in the loop.
// - Heartbeat: every 15 minutes (sooner when something changes) the service notes that its timer ran (KV "hb"), so GitHub's checks can tell it is alive.
//   GET /health shows it, with the last line-up the service found (and, with ?id=<espn id>, whether it found that game's).
// - Refresh after full time: 10 minutes after the final whistle it asks GitHub to run the full data refresh.
// - Hourly: at :50 it asks GitHub for the quick "anything new?" check (GitHub's own hourly timer only fires a few
//   times a day).
// - Every 10 minutes it checks the published app: data.json under 26 hours old, and the latest result matching
//   ESPN within 3 hours of full time. If not, it asks GitHub for a full refresh (every 30 minutes); only if two
//   refreshes haven't fixed it does it open ONE GitHub issue, and it closes that issue itself once all is well.
// Talking to GitHub needs the Worker secret GH_TOKEN (a fine-grained token for this one repository with Actions and
// Issues read/write). Without it the checks still run and show on /health, and GitHub's own checks act instead.
const REPO = "Lancerfy/lfc-tracker", GHAPI = "https://api.github.com/repos/" + REPO;
const ESPN_SCHED = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/364/schedule";
const ISSUE_TITLE = "App self-check: something needs a look";
const MIN = 60e3, HOUR = 36e5, BEAT_EVERY = 15;   // minutes; selfcheck.py allows 20
const DATA_MAX = 26 * HOUR, RESULT_MAX = 3 * HOUR, FT_GUESS = 115 * MIN, FT_WAIT = 10 * MIN;
const REPAIR_GAP = 30 * MIN, REPAIR_GAP_OPEN = 3 * HOUR, REPAIRS_BEFORE_ISSUE = 2;

const getJ = async (env, k) => { const v = await env.SUBS.get(k); try { return v ? JSON.parse(v) : null; } catch { return null; } };
const clean = (s, n = 60) => String(s == null ? "" : s).replace(/[@<>`\[\]\\\r\n]/g, "").slice(0, n);
const iso = t => new Date(t).toISOString().slice(0, 16).replace("T", " ") + " UTC";

async function gh(env, fetcher, path, method = "GET", body = null) {
  if (!env.GH_TOKEN) return { status: 0, data: null };
  try {
    const r = await fetcher(GHAPI + path, { method, body: body ? JSON.stringify(body) : undefined,
      headers: { Authorization: "Bearer " + env.GH_TOKEN, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "lfc-alerts", ...(body ? { "Content-Type": "application/json" } : {}) } });
    let data = null; try { data = r.status === 204 ? null : await r.json(); } catch { data = null; }
    return { status: r.status, data };
  } catch (e) { return { status: -1, data: null }; }
}
const ghOk = s => s >= 200 && s < 300;
async function dispatch(env, fetcher, mode, why) {   // run the "Data refresh" workflow
  const r = await gh(env, fetcher, "/actions/workflows/daily.yml/dispatches", "POST", { ref: "main", inputs: { mode, why } });
  return r.status;
}

// what went wrong, from the published data.json and ESPN's results; [] when all is well
function latestGame(events, now) {
  const done = (Array.isArray(events) ? events : []).filter(e => {
    const c = (e && e.competitions || [])[0], lg = String((e && e.league && e.league.slug) || "");
    return c && !/friendly/.test(lg) && ((c.status || {}).type || {}).state === "post" && Date.parse(e.date) < now;
  }).sort((a, b) => Date.parse(b.date) - Date.parse(a.date))[0];
  if (!done) return null;
  const c = done.competitions[0], cs = c.competitors || [];
  const me = cs.find(x => x && x.team && String(x.team.id) === "364"), them = cs.find(x => x && x !== me);
  if (!me || !them) return null;
  const sc = x => { const v = x.score && typeof x.score === "object" ? x.score.value ?? x.score.displayValue : x.score; const n = parseInt(v, 10); return Number.isFinite(n) ? n : null; };
  return { id: String(done.id), ko: Date.parse(done.date), opp: clean((them.team || {}).displayName || (them.team || {}).name), gf: sc(me), ga: sc(them) };
}
function problems(d, events, now, ftAt = null) {
  const out = [];
  const upd = Date.parse((d && d.updated) || "");
  if (!d) out.push({ key: "data", hard: true, msg: "The app's data.json couldn't be read from GitHub Pages." });
  else if (!upd || now - upd > DATA_MAX) out.push({ key: "data", hard: true, msg: `The app's data was last updated ${upd ? iso(upd) : "never"}, over 26 hours ago.` });
  const g = latestGame(events, now);
  if (d && g && g.gf != null && g.ga != null) {
    const ft = ftAt && ftAt.id === g.id ? ftAt.at : g.ko + FT_GUESS;
    if (now >= ft + FT_WAIT && now - ft < 7 * 24 * HOUR) {
      const have = ((d.reports && d.reports.games) || []).find(x => x && String(x.id) === g.id);
      const label = `Liverpool ${g.gf}-${g.ga} ${g.opp} (${iso(g.ko).slice(0, 10)})`;
      if (!have) out.push({ key: "result", hard: now - ft > RESULT_MAX, msg: `The latest result, ${label}, isn't in the app yet.` });
      else if (have.gf !== g.gf || have.ga !== g.ga) out.push({ key: "result", hard: now - ft > RESULT_MAX, msg: `The app shows ${have.gf}-${have.ga} for ${g.opp}, but ESPN has ${label}.` });
    }
  }
  return out;
}

function issueBody(probs, n) {
  return ["The app's automatic checks found something they couldn't fix on their own:", "",
    ...probs.map(p => "- " + p.msg), "",
    `The alert service asked GitHub for a fresh data refresh ${n} time${n === 1 ? "" : "s"} first. It keeps trying every few hours and closes this issue itself once every check passes.`,
    "", "Where to look: the Actions tab, \"Data refresh\" runs (a red one shows which step failed)."].join("\n");
}
async function findIssue(env, fetcher) {
  const r = await gh(env, fetcher, "/issues?state=open&per_page=100");
  const i = Array.isArray(r.data) ? r.data.find(x => x && x.title === ISSUE_TITLE && !x.pull_request) : null;
  return i ? i.number : null;
}

async function selfCheck(env, fetcher, now, d) {
  let events = null;
  try { const r = await fetcher(ESPN_SCHED, { cf: { cacheTtl: 120 } }); if (r.ok) events = (await r.json()).events; } catch { events = null; }
  const probs = problems(d, events, now, await getJ(env, "ftq"));
  const st = (await getJ(env, "sc")) || {}, before = JSON.stringify(st);
  st.at = now; st.p = probs.map(p => p.key);
  if (!probs.length) {
    if (st.issue && env.GH_TOKEN) {
      const c = await gh(env, fetcher, `/issues/${st.issue}/comments`, "POST", { body: "All checks pass again (data fresh, latest result matches ESPN). Closing automatically." });
      const r = await gh(env, fetcher, `/issues/${st.issue}`, "PATCH", { state: "closed", state_reason: "completed" });
      st.gh = r.status; if (ghOk(r.status) || r.status === 404 || r.status === 410) delete st.issue;
    }
    delete st.n; delete st.t;
  } else if (env.GH_TOKEN) {
    if (!st.issue && probs.some(p => p.hard) && (st.n || 0) >= REPAIRS_BEFORE_ISSUE) {
      let num = await findIssue(env, fetcher);
      if (!num) { const r = await gh(env, fetcher, "/issues", "POST", { title: ISSUE_TITLE, body: issueBody(probs, st.n) }); st.gh = r.status; num = r.data && r.data.number; }
      if (num) st.issue = num;
    }
    if (now - (st.t || 0) >= (st.issue ? REPAIR_GAP_OPEN : REPAIR_GAP)) {
      st.gh = await dispatch(env, fetcher, "full", "self-repair: " + st.p.join(","));
      st.t = now; st.n = (st.n || 0) + 1;
    }
  }
  const { at, ...rest } = st, { at: _a, ...prev } = JSON.parse(before);
  if (JSON.stringify(rest) !== JSON.stringify(prev) || now - (_a || 0) > 6 * HOUR) await env.SUBS.put("sc", JSON.stringify(st));   // save writes
  return { problems: st.p, repairs: st.n || 0, issue: st.issue || null, gh: st.gh || null };
}

// called by live() when it first sees full time, and when it finds the line-up
async function noteFt(env, id, now) { await env.SUBS.put("ftq", JSON.stringify({ id: String(id), at: now, sent: false }), { expirationTtl: 14 * 86400 }); }
async function noteXi(env, id, src, now) { await env.SUBS.put("xi:last", JSON.stringify({ id: String(id), src: clean(src, 10), at: new Date(now).toISOString() }), { expirationTtl: 60 * 86400 }); }

async function healthTick(env, now, fetcher, data, out) {
  const r = {}, m = new Date(now).getUTCMinutes();
  if (env.GH_TOKEN) {
    const ft = await getJ(env, "ftq");
    if (ft && !ft.sent && now >= ft.at + FT_WAIT) {
      ft.sent = true; ft.gh = await dispatch(env, fetcher, "full", "after full time");
      await env.SUBS.put("ftq", JSON.stringify(ft), { expirationTtl: 14 * 86400 }); r.ft = ft.gh;
    }
    if (m === 50) r.hourly = await dispatch(env, fetcher, "check", "hourly");
  }
  if (m % 10 === 5) { try { r.check = await selfCheck(env, fetcher, now, await data()); } catch (e) { r.check = String(e).slice(0, 80); } }
  const ghs = [r.ft, r.hourly, r.check && r.check.gh].find(s => s != null);
  // heartbeat: written every 15 minutes, or at once when something changes (a job starts failing, GitHub's answer
  // changes) or the last one is stale (e.g. right after a redeploy). About 100 writes a day, a tenth of the free
  // plan's 1,000, so Cloudflare's "50% of daily limit" emails stay away. Reading it every minute is free.
  const errs = Object.entries(out || {}).filter(([, v]) => typeof v === "string").map(([k]) => k);
  const old = await getJ(env, "hb");
  const gh = !env.GH_TOKEN ? "none" : ghs != null ? (ghOk(ghs) ? "ok" : "fail " + ghs) : (old && old.gh && old.gh !== "none" ? old.gh : "untested");
  if (!old || m % BEAT_EVERY === 0 || now - old.at >= BEAT_EVERY * MIN || old.gh !== gh || JSON.stringify(old.errs || []) !== JSON.stringify(errs))
    await env.SUBS.put("hb", JSON.stringify({ at: now, errs, gh }));
  return r;
}

async function health(env, url) {
  const hb = await getJ(env, "hb"), sc = await getJ(env, "sc"), xi = await getJ(env, "xi:last"), now = Date.now();
  const id = url.searchParams.get("id") || "";
  const o = { at: hb ? new Date(hb.at).toISOString() : null, ageMin: hb ? Math.round((now - hb.at) / MIN) : null, errors: hb ? hb.errs : [],
    github: hb ? hb.gh : env.GH_TOKEN ? "untested" : "none", problems: (sc && sc.p) || [], repairs: (sc && sc.n) || 0, issue: (sc && sc.issue) || null, lastLineup: xi };
  if (/^\d{1,12}$/.test(id)) o.lineupFound = !!(xi && xi.id === id) || !!(await env.SUBS.get("xi:" + id));
  return o;
}

export { problems, latestGame, selfCheck, healthTick, health, noteFt, noteXi, ISSUE_TITLE };
