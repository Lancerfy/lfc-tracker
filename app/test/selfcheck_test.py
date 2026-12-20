"""Replay tests for selfcheck.py (GitHub's half of the self-checks), one block per failure. No network."""
import json, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import selfcheck as S

SCHED = json.loads((Path(__file__).parent / "espn-schedule-sample.json").read_text())
KO = datetime(2026, 12, 19, 17, 30, tzinfo=timezone.utc); FT = KO + timedelta(minutes=115)
GOOD = {"updated": "2026-12-19T20:05:00Z", "reports": {"games": [{"id": "401879200", "gf": 2, "ga": 1}]}}
NOSPURS = {"updated": "2026-12-19T20:05:00Z", "reports": {"games": [{"id": "401932187", "gf": 4, "ga": 2}]}}
WORKER = "https://lfc-alerts.lancerfy.workers.dev"


class World:
    def __init__(self, health=None, espn=200, issues=()):
        self.health = [health if health is not None else {"ageMin": 1, "github": "ok", "lineupFound": True}]
        self.espn, self.issues, self.calls, self.slept = espn, [dict(i) for i in issues], [], 0
    sky = None
    def call(self, method, url, body=None, token=None, raw=False):
        self.calls.append((method, url, body))
        if url.startswith("https://www.skysports.com/"):
            assert raw and token is None
            return (200, self.sky) if self.sky else (503, None)
        if url.startswith(S.ESPN_SCHED): return (200, SCHED) if self.espn == 200 else (self.espn, None)
        if url.startswith(WORKER + "/health"):
            h = self.health[0] if len(self.health) == 1 else self.health.pop(0)
            return (200, h) if h != "down" else (0, None)
        assert url.startswith("https://api.github.com/repos/Lancerfy/lfc-tracker/"), url
        assert token == "tok", "token goes to GitHub's API only"
        p = url.split("/lfc-tracker", 1)[1]
        if "/dispatches" in p: return 204, None
        if p.startswith("/issues?"): return 200, [i for i in self.issues if i["state"] == "open"]
        if p == "/issues" and method == "POST": self.issues.append({"number": 9, "title": body["title"], "state": "open", "body": body["body"]}); return 201, {"number": 9}
        if p.startswith("/issues/") and method == "PATCH":
            n = int(p.split("/")[2]); i = next(x for x in self.issues if x["number"] == n); i.update(body); return 200, {}
        if p.endswith("/comments"): return 201, {}
        raise AssertionError(p)
    def sleep(self, s): self.slept += s
    def dispatches(self, wf=None): return [c for c in self.calls if "/dispatches" in c[1] and (wf is None or f"/{wf}/" in c[1])]


def go(w, now, data, why="", secret="false"):
    return S.run({"REPO": "Lancerfy/lfc-tracker", "GH_TOKEN": "tok", "WHY": why, "HAS_WORKER_TOKEN": secret}, call=w.call, sleep=w.sleep, now=now, data=data)


# the rules (same as push/health.js)
g = S.latest_game(SCHED["events"], FT)
assert g["id"] == "401879200" and (g["gf"], g["ga"]) == (2, 1) and "Tottenham" in g["opp"], g
assert S.data_problems(GOOD, SCHED["events"], FT + timedelta(hours=1)) == []
assert S.data_problems(NOSPURS, SCHED["events"], FT + timedelta(minutes=5)) == [], "10 minutes' grace after full time"
p = S.data_problems(NOSPURS, SCHED["events"], FT + timedelta(hours=1)); assert p[0]["key"] == "result" and not p[0]["hard"]
p = S.data_problems(NOSPURS, SCHED["events"], FT + timedelta(hours=3, minutes=5)); assert p[0]["hard"] and "Liverpool 2-1 Tottenham" in p[0]["msg"]
p = S.data_problems({**GOOD, "reports": {"games": [{"id": "401879200", "gf": 2, "ga": 2}]}}, SCHED["events"], FT + timedelta(hours=4)); assert "shows 2-2" in p[0]["msg"]
p = S.data_problems({**GOOD, "updated": "2026-12-18T10:00:00Z"}, SCHED["events"], datetime(2026, 12, 19, 13, 0, tzinfo=timezone.utc)); assert p and p[0]["key"] == "data"
assert S.data_problems(None, None, FT)[0]["key"] == "data"
assert S.data_problems(NOSPURS, None, FT + timedelta(hours=5)) == [], "ESPN down: no false alarm"
fr = json.loads(json.dumps(SCHED)); next(e for e in fr["events"] if "friendly" in e["league"]["slug"])["date"] = "2026-12-20T10:00Z"
assert S.latest_game(fr["events"], datetime(2026, 12, 20, 15, tzinfo=timezone.utc))["id"] == "401879200", "friendlies ignored"

# 1. all good: nothing touched, nothing opened
w = World(); r = go(w, FT + timedelta(hours=5), GOOD)
assert r["problems"] == [] and not w.dispatches() and not w.issues, r

# 2. result missing 1h after FT: one repair refresh, no issue
w = World(); r = go(w, FT + timedelta(hours=1), NOSPURS)
d = w.dispatches("daily.yml"); assert len(d) == 1 and d[0][2]["inputs"]["mode"] == "full" and d[0][2]["inputs"]["why"].startswith("self-repair"), w.calls
assert not w.issues

# 3. still missing after 3h, and this run WAS the repair: no endless loop, one issue
w = World(); r = go(w, FT + timedelta(hours=3, minutes=30), NOSPURS, why="self-repair (GitHub check): result")
assert not w.dispatches() and len(w.issues) == 1 and w.issues[0]["title"] == S.ISSUE_TITLE and "Tottenham" in w.issues[0]["body"], (w.calls, w.issues)
assert "@" not in w.issues[0]["body"]
# ...and the next run updates that issue instead of opening another
r = go(w, FT + timedelta(hours=4), NOSPURS, why="self-repair (worker): result"); assert len(w.issues) == 1 and r["issue"] == 9

# 4. fixed: the issue closes itself
r = go(w, FT + timedelta(hours=6), GOOD); assert w.issues[0]["state"] == "closed" and r.get("closed") == 9, r

# 5. data over 26 hours old, repair run still stale: issue
w = World(); go(w, datetime(2026, 12, 21, 5, 30, tzinfo=timezone.utc), {**GOOD, "updated": "2026-12-20T01:00:00Z"}, why="self-repair (worker): data")
assert len(w.issues) == 1 and "26 hours" in w.issues[0]["body"]

# 6. alert service blip: looks again 2 minutes later, no action
w = World(); w.health = ["down", {"ageMin": 1, "github": "ok", "lineupFound": True}]
r = go(w, FT + timedelta(hours=5), GOOD); assert r["problems"] == [] and not w.dispatches() and w.slept == 120, (r, w.slept)

# 7. alert service stopped: redeploy, look again; it's back -> no issue
w = World(); w.health = [{"ageMin": 45, "github": "ok"}, {"ageMin": 47, "github": "ok"}, {"ageMin": 0, "github": "ok", "lineupFound": True}]
r = go(w, FT + timedelta(hours=5), GOOD); assert len(w.dispatches("alerts.yml")) == 1 and r["problems"] == [] and not w.issues, r

# 8. still stopped after the redeploy: one issue
w = World(); w.health = [{"ageMin": 45, "github": "ok"}]
r = go(w, FT + timedelta(hours=5), GOOD); assert len(w.dispatches("alerts.yml")) == 1 and len(w.issues) == 1 and "every-minute timer" in w.issues[0]["body"], r

# 9. token saved in the repo but not on the service: redeploy picks it up
w = World(); w.health = [{"ageMin": 1, "github": "none"}, {"ageMin": 1, "github": "untested", "lineupFound": True}]
r = go(w, FT + timedelta(hours=5), GOOD, secret="true"); assert len(w.dispatches("alerts.yml")) == 1 and r["problems"] == [], r
w = World(health={"ageMin": 1, "github": "none", "lineupFound": True}); r = go(w, FT + timedelta(hours=5), GOOD, secret="false")
assert r["problems"] == [] and not w.dispatches(), "no token anywhere is fine (GitHub's own checks act instead)"

# 10. token refused (expired): issue explaining how to replace it, no pointless redeploy
w = World(health={"ageMin": 1, "github": "fail 401", "lineupFound": True}); r = go(w, FT + timedelta(hours=5), GOOD, secret="true")
assert not w.dispatches() and len(w.issues) == 1 and "LFC_WORKER_GH_TOKEN" in w.issues[0]["body"], r

# 11. the line-up was never found for the last game: issue (nothing to repair after the fact)
w = World(health={"ageMin": 1, "github": "ok", "lineupFound": False}); r = go(w, FT + timedelta(hours=5), GOOD)
assert len(w.issues) == 1 and "line-up" in w.issues[0]["body"] and "/health?id=401879200" in " ".join(c[1] for c in w.calls), r
w = World(health={"ageMin": 1, "github": "ok", "lineupFound": False}); r = go(w, KO + timedelta(days=3), GOOD)
assert "lineup" not in r["problems"], "only for the last 48 hours"

# 12. ESPN down for the whole run: retried 3 times, no false alarm
w = World(espn=503); r = go(w, FT + timedelta(hours=5), NOSPURS)
assert r["problems"] == [] and sum(1 for c in w.calls if c[1].startswith(S.ESPN_SCHED)) == 3

# 13. an open issue someone else's check opened is reused, never duplicated
w = World(issues=[{"number": 4, "title": S.ISSUE_TITLE, "state": "open"}]); r = go(w, FT + timedelta(hours=4), NOSPURS, why="self-repair (worker): result")
assert len(w.issues) == 1 and r["issue"] == 4
# 14. publishing failed (someone else pushed mid-run): one fresh full run; a repair run that fails doesn't loop
w = World(); r = S.run({"REPO": "Lancerfy/lfc-tracker", "GH_TOKEN": "tok", "PUBLISH": "failure"}, call=w.call, sleep=w.sleep, now=FT + timedelta(hours=1), data=NOSPURS)
d = w.dispatches("daily.yml"); assert len(d) == 1 and "publish failed" in d[0][2]["inputs"]["why"] and not w.issues, (w.calls, r)
w = World(); S.run({"REPO": "Lancerfy/lfc-tracker", "GH_TOKEN": "tok", "PUBLISH": "failure", "WHY": "self-repair (GitHub check): publish failed"}, call=w.call, sleep=w.sleep, now=FT + timedelta(hours=5), data=GOOD)
assert not w.dispatches()
# 15. Sky Sports as a cross-check (saved page, 20 Dec 2026: Liverpool 2-1 Spurs)
import gzip, sky as SK
SKYPAGE = gzip.open(Path(__file__).parent / "sky" / "scores-fixtures.html.gz", "rt").read()
w = World(); w.sky = SKYPAGE; r = go(w, FT + timedelta(hours=5), GOOD)
assert r["problems"] == [] and not w.issues, ("Sky agrees with ESPN", r)
sky = SK.parse_matches(SKYPAGE, FT + timedelta(hours=5)); spurs = next(m for m in sky if "Tottenham" in m["opp"])
spurs["gf"] = 3
p = S.sky_problems(sky, SCHED["events"], FT + timedelta(hours=5))
assert len(p) == 1 and p[0]["key"] == "sources" and "disagree" in p[0]["msg"] and "3-1" in p[0]["msg"], p
assert S.sky_problems(sky, SCHED["events"], FT + timedelta(hours=1)) == [], "not before 3 hours after full time"
newer = dict(spurs, gf=1, ga=0, opp="Hull City", ko=spurs["ko"] + timedelta(days=7))
p = S.sky_problems([newer], SCHED["events"], newer["ko"] + timedelta(hours=6))
assert len(p) == 1 and "doesn't list it" in p[0]["msg"], p
assert S.sky_problems([dict(newer, comp="Club Friendly")], SCHED["events"], newer["ko"] + timedelta(hours=6)) == [], "friendlies ignored"
assert S.sky_problems(None, SCHED["events"], FT) == [], "Sky down: no false alarm"
w = World(); r = go(w, FT + timedelta(hours=5), GOOD); assert r["problems"] == [], "Sky unreachable is fine"
# 16. the way GitHub runs it (python3 -I, from another folder): the Sky module must still import
import subprocess
code = ("import runpy, datetime as d; m = runpy.run_path(%r, run_name='lib'); "
        "print(m['sky_problems']([{'state': 'pre'}], None, d.datetime.now(d.timezone.utc)))") % str(Path(S.__file__))
out = subprocess.run([sys.executable, "-I", "-c", code], cwd="/", capture_output=True, text=True)
assert out.returncode == 0 and out.stdout.strip() == "[]", out.stderr[-500:]
print("SELFCHECK PASS")
