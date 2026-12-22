"""GitHub's half of the app's self-checks (the alert service runs the other half every 10 minutes: push/health.js).

Runs at the end of every "Data refresh" run, even a failed one. Plain code, no AI, nobody in the loop.
  1. The published data.json is under 26 hours old.
  2. The latest competitive result on ESPN is in the app with the same score, within 3 hours of full time.
  2b. Sky Sports agrees with ESPN about that result (and has no newer result ESPN is missing).
  3. The alert service is alive: its every-minute timer reported in the last 20 minutes, its GitHub token works
     (if one was added), and it found the line-up for the last game.
Repair first: a data or result problem asks GitHub for one more full refresh; a dead alert service is redeployed
and checked again 5 minutes later. Only what that can't fix goes into ONE GitHub issue (GitHub emails the repo
owner), which is closed automatically once every check passes.

  python3 -I selfcheck.py     needs GH_TOKEN and REPO; WHY = why this run started (a "self-repair" run won't
                              ask for another); HAS_WORKER_TOKEN = "true" if the LFC_WORKER_GH_TOKEN secret is set;
                              PUBLISH = outcome of the publish step ("failure" -> one fresh full run).
"""
import json, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

D = Path(__file__).parent
if str(D) not in sys.path: sys.path.insert(0, str(D))   # python3 -I leaves the script's folder off the path (sky.py)
ESPN_SCHED = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/364/schedule"
ISSUE_TITLE = "App self-check: something needs a look"   # same title as push/health.js: one issue between them
H = timedelta(hours=1)
DATA_MAX, RESULT_MAX, FT_GUESS, FT_WAIT = 26 * H, 3 * H, timedelta(minutes=115), timedelta(minutes=10)
BEAT_MAX_MIN = 20   # the alert service writes its heartbeat every 15 minutes (push/health.js BEAT_EVERY)
REPAIRABLE = {"data", "result", "worker", "worker-token-missing"}


def when(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def clean(s, n=60):
    return re.sub(r"[@<>`\[\]\\\r\n]", "", str(s if s is not None else ""))[:n]


def http(method, url, body=None, token=None, timeout=25, raw=False):
    """(status, parsed JSON or None; text if raw); never raises."""
    h = {"User-Agent": "Mozilla/5.0 (compatible; lfc-tracker-selfcheck)", "Accept": "application/vnd.github+json" if "api.github.com" in url else "application/json"}
    if token and url.startswith("https://api.github.com/"): h["Authorization"] = "Bearer " + token
    data = None
    if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=timeout) as r:
            b = r.read(3_000_000)
            if raw: return r.status, b.decode("utf-8", "replace")
            return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e: return e.code, None
    except Exception: return 0, None


def latest_game(events, now):
    best = None
    for e in events or []:
        c = ((e or {}).get("competitions") or [None])[0]
        if not c or "friendly" in str(((e.get("league") or {}).get("slug")) or ""): continue
        if ((c.get("status") or {}).get("type") or {}).get("state") != "post": continue
        ko = when(e.get("date"))
        if not ko or ko >= now or (best and ko <= best[0]): continue
        cs = c.get("competitors") or []
        me = next((x for x in cs if str((x.get("team") or {}).get("id")) == "364"), None)
        them = next((x for x in cs if x is not me), None)
        if not me or not them: continue
        def sc(x):
            v = x.get("score"); v = (v.get("value", v.get("displayValue")) if isinstance(v, dict) else v)
            try: return int(float(v))
            except (TypeError, ValueError): return None
        best = (ko, {"id": str(e.get("id")), "ko": ko, "opp": clean((them.get("team") or {}).get("displayName")), "gf": sc(me), "ga": sc(them)})
    return best and best[1]


def data_problems(data, events, now):
    out = []
    upd = when((data or {}).get("updated"))
    if not data: out.append({"key": "data", "hard": True, "msg": "The app's data.json couldn't be read."})
    elif not upd or now - upd > DATA_MAX:
        out.append({"key": "data", "hard": True, "msg": f"The app's data was last updated {upd:%d %b %H:%M} UTC, over 26 hours ago." if upd else "The app's data has no update time."})
    g = latest_game(events, now)
    if data and g and g["gf"] is not None and g["ga"] is not None:
        ft = g["ko"] + FT_GUESS
        if ft + FT_WAIT <= now < ft + timedelta(days=7):
            have = next((x for x in ((data.get("reports") or {}).get("games") or []) if str((x or {}).get("id")) == g["id"]), None)
            label = f"Liverpool {g['gf']}-{g['ga']} {g['opp']} ({g['ko']:%d %b})"
            if not have: out.append({"key": "result", "hard": now - ft > RESULT_MAX, "msg": f"The latest result, {label}, isn't in the app yet."})
            elif (have.get("gf"), have.get("ga")) != (g["gf"], g["ga"]):
                out.append({"key": "result", "hard": now - ft > RESULT_MAX, "msg": f"The app shows {have.get('gf')}-{have.get('ga')} for {g['opp']}, but ESPN has {label}."})
    return out


def sky_problems(sky, events, now):
    """Sky Sports as a cross-check on ESPN's latest result (sky = sky.parse_matches output, or None)."""
    import sky as S
    if not sky: return []
    out, g = [], latest_game(events, now)
    for m in sky:
        if m.get("state") != "post" or m.get("gf") is None or "friendl" in str(m.get("comp", "")).lower() or now - m["ko"] < FT_GUESS + RESULT_MAX or now - m["ko"] > timedelta(days=7): continue
        label = f"Liverpool {m['gf']}-{m['ga']} {clean(m['opp'])} ({m['ko']:%d %b})"
        if g and S.same_team(g["opp"], m["opp"]) and abs(g["ko"] - m["ko"]) < timedelta(days=1):
            if (g["gf"], g["ga"]) != (m["gf"], m["ga"]):
                out.append({"key": "sources", "hard": True, "msg": f"ESPN and Sky Sports disagree: ESPN has Liverpool {g['gf']}-{g['ga']} {g['opp']}, Sky Sports has {label}."})
        elif not g or m["ko"] > g["ko"] + timedelta(days=1):
            out.append({"key": "sources", "hard": True, "msg": f"Sky Sports has {label}, but ESPN doesn't list it as finished yet."})
    return out


def worker_problems(health, game, now, has_secret):
    if not isinstance(health, dict) or "ageMin" not in health:
        return [{"key": "worker", "hard": True, "msg": "The alert service (Cloudflare Worker) didn't answer its health check."}]
    out = []
    age = health.get("ageMin")
    if age is None or age > BEAT_MAX_MIN:
        out.append({"key": "worker", "hard": True, "msg": f"The alert service's every-minute timer last ran {age} minutes ago (should be under {BEAT_MAX_MIN}): no line-up, goal or ticket alerts while it's stopped." if age is not None else "The alert service's every-minute timer has never reported in."})
    gh = str(health.get("github") or "")
    if gh == "none" and has_secret:
        out.append({"key": "worker-token-missing", "hard": True, "msg": "A GitHub token for the alert service is saved in the repo, but the service hasn't picked it up yet."})
    if gh.startswith("fail"):
        out.append({"key": "worker-token", "hard": True, "msg": f"GitHub is refusing the alert service's token ({clean(gh, 12)}): it has probably expired or been revoked. Make a new one (Settings, Developer settings, Fine-grained tokens: this repo only, Actions and Issues read and write) and save it as the LFC_WORKER_GH_TOKEN secret."})
    if game and timedelta(0) < now - game["ko"] < timedelta(hours=48) and health.get("lineupFound") is False and age is not None and age <= BEAT_MAX_MIN:
        out.append({"key": "lineup", "hard": True, "msg": f"The alert service never found Liverpool's line-up for {game['opp']} ({game['ko']:%d %b}): the club site, Premier League feed and ESPN all failed. Check the next game's line-up alert arrives."})
    return out


class GitHub:
    def __init__(self, repo, token, call=http):
        self.base, self.token, self.call = f"https://api.github.com/repos/{repo}", token, call
    def req(self, method, path, body=None): return self.call(method, self.base + path, body, self.token)
    def dispatch(self, wf, inputs=None):
        return self.req("POST", f"/actions/workflows/{wf}/dispatches", {"ref": "main", **({"inputs": inputs} if inputs else {})})[0]
    def open_issue(self):
        st, items = self.req("GET", "/issues?state=open&per_page=100")
        return next((i["number"] for i in (items or []) if isinstance(i, dict) and i.get("title") == ISSUE_TITLE and not i.get("pull_request")), None)


def issue_body(probs, tried):
    lines = ["The app's automatic checks found something they couldn't fix on their own:", ""] + ["- " + p["msg"] for p in probs]
    if tried: lines += ["", "Already tried automatically: " + "; ".join(tried) + "."]
    lines += ["", "This issue closes itself once every check passes. Where to look: the Actions tab (a red run shows which step failed)."]
    return "\n".join(lines)


def run(env, call=http, sleep=time.sleep, now=None, data=None):
    now = now or datetime.now(timezone.utc)
    gh = GitHub(env.get("REPO", "Lancerfy/lfc-tracker"), env.get("GH_TOKEN", ""), call)
    why, has_secret = env.get("WHY", ""), env.get("HAS_WORKER_TOKEN") == "true"
    if data is None:
        try: data = json.loads((D.parent / "data.json").read_text())   # what's published (the repo root is the site)
        except (OSError, ValueError): data = None
    events = None
    for i in range(3):
        st, j = call("GET", ESPN_SCHED, None, None)
        if st == 200 and isinstance(j, dict): events = j.get("events"); break
        sleep(10 * (i + 1))
    game = latest_game(events, now)
    sky = None
    try:
        import sky as S
        st, page = call("GET", S.PAGE, None, None, raw=True)
        if st == 200 and page: sky = S.parse_matches(page, now)
    except Exception: sky = None
    try: worker = json.loads((D / "push" / "config.json").read_text()).get("url", "")
    except (OSError, ValueError): worker = ""
    if not re.fullmatch(r"https://[a-z0-9-]+(\.[a-z0-9-]+)*\.workers\.dev", worker or ""): worker = ""

    def health():
        if not worker: return {"ageMin": 0, "github": "n/a"}   # service not set up: nothing to check
        st, j = call("GET", worker + "/health" + (f"?id={game['id']}" if game and re.fullmatch(r"\d{1,12}", game["id"]) else ""), None, None)
        return j if st == 200 else None

    probs = data_problems(data, events, now) + sky_problems(sky, events, now)
    h = health(); wp = worker_problems(h, game, now, has_secret)
    if any(p["key"] == "worker" for p in wp):       # one blip? look again in 2 minutes
        sleep(120); h = health(); wp = worker_problems(h, game, now, has_secret)
    tried = []
    if any(p["key"] in ("worker", "worker-token-missing") for p in wp):
        st = gh.dispatch("alerts.yml"); tried.append(f"redeployed the alert service (GitHub said {st})")
        sleep(300); h = health(); wp = worker_problems(h, game, now, has_secret)
    if env.get("PUBLISH") == "failure" and not why.startswith("self-repair"):   # e.g. another change was pushed mid-run
        st = gh.dispatch("daily.yml", {"mode": "full", "why": "self-repair (GitHub check): publish failed"})
        tried.append(f"publishing failed, so asked for a fresh full refresh (GitHub said {st})")
        probs = [p for p in probs if p["key"] not in REPAIRABLE]
    elif probs and not why.startswith("self-repair"):
        st = gh.dispatch("daily.yml", {"mode": "full", "why": "self-repair (GitHub check): " + ",".join(p["key"] for p in probs)})
        tried.append(f"asked for a full data refresh (GitHub said {st})")
        probs = [p for p in probs if p["key"] not in REPAIRABLE]   # judged by the repair run
    elif probs: tried.append("this run was itself a repair")
    probs += wp
    report = {"problems": [p["key"] for p in probs], "tried": tried, "health": h}
    num = gh.open_issue()
    if not probs and num:
        gh.req("POST", f"/issues/{num}/comments", {"body": "All checks pass again. Closing automatically."})
        gh.req("PATCH", f"/issues/{num}", {"state": "closed", "state_reason": "completed"}); report["closed"] = num
    hard = [p for p in probs if p["hard"]]
    if hard:
        body = issue_body(hard, tried)
        if num: gh.req("PATCH", f"/issues/{num}", {"body": body}); report["issue"] = num
        else:
            st, j = gh.req("POST", "/issues", {"title": ISSUE_TITLE, "body": body}); report["issue"] = (j or {}).get("number") or f"create failed {st}"
    return report


def crashed(env, err):
    """The self-check itself broke: say so in the one issue instead of failing the run (no "run failed" email)."""
    gh = GitHub(env.get("REPO", "Lancerfy/lfc-tracker"), env.get("GH_TOKEN", ""))
    body = issue_body([{"msg": "The self-check script itself crashed: " + clean(err, 200) + ". Its other checks didn't run."}], [])
    num = gh.open_issue()
    if num: gh.req("PATCH", f"/issues/{num}", {"body": body})
    else: gh.req("POST", "/issues", {"title": ISSUE_TITLE, "body": body})


if __name__ == "__main__":
    try: r = run(os.environ)
    except Exception as e:
        print("::warning::self-check crashed:", repr(e)[:300]); crashed(os.environ, repr(e)); sys.exit(0)
    print(json.dumps(r, default=str))
    if r["problems"]: print("::warning::self-check: " + ", ".join(r["problems"]))
