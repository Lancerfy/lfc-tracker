# Predicted line-ups: old hand-set team news expires on its own, return dates are honoured per game,
# and no banned or ruled-out player can ever appear in a predicted XI that the app shows.
import json, sys, datetime as dt
from pathlib import Path
A = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(A))
import model as M
fails = []
def check(c, msg):
    if not c: fails.append(msg)

XI = [["Alisson", 50, 92, 90], ["Araujo", 62, 77, 75]]
# first run under the rule: undated XIs count as old and are dropped
fx = [{"id": "a", "xi": [r[:] for r in XI], "bench": ["X"], "why": "old"}, {"id": "b", "xi": [], "why": "w"}]
d = M.expire_stale_news(fx, "2026-12-19T17:30Z", "2026-12-20T16:00Z", first_run=True)
check(d == ["a"] and fx[0]["xi"] == [] and fx[0]["whyAuto"], "undated XI not dropped on first run")
# later: team news set after the last game is kept, and survives re-runs
fx[1]["xi"] = [r[:] for r in XI]
d = M.expire_stale_news(fx, "2026-12-19T17:30Z", "2026-12-25T14:40Z")
check(d == [] and fx[1]["xi"] and fx[1]["xiAt"] == "2026-12-25T14:40Z", "fresh team news was dropped")
d = M.expire_stale_news(fx, "2026-12-19T17:30Z", "2026-12-25T18:00Z")
check(d == [] and fx[1]["xiAt"] == "2026-12-25T14:40Z", "re-run restamped unchanged team news")
# once another game is played, that news is old and goes
d = M.expire_stale_news(fx, "2026-12-26T17:30Z", "2026-12-27T08:00Z")
check(d == ["b"] and fx[1]["xi"] == [], "stale team news survived a newer game")
# a new fixture given news straight away (no stamp yet) is not treated as old after the first run
fx.append({"id": "c", "xi": [r[:] for r in XI]})
check(M.expire_stale_news(fx, "2026-12-26T17:30Z", "2026-12-27T09:00Z") == [], "new fixture's news dropped")

# chances fill the places on offer: a banned regular's spot goes to the others, order kept, nobody over 99%
bl = {"A": 0.94, "B": 0.78, "C": 0.22, "D": 0.21, "E": 0.18, "K": 0.99}
grp = lambda k: "GK" if k == "K" else "DEF"
fs = M.fill_slots(bl, grp)
check(abs(sum(v for k, v in fs.items() if k != "K") - 4) < 0.01, "defender chances don't add up to 4")
check(fs["C"] > fs["D"] > fs["E"] and fs["E"] > 0.18 and max(fs.values()) <= 0.99, "fill_slots order/caps wrong")

# return dates, across the new year
check(M.back_by("Suspended until 30 Dec (Premier League)", dt.date(2027, 1, 2)) == dt.date(2026, 12, 30), "year rollover")
check(M.back_by("Expected back 3 Jan", dt.date(2026, 12, 26)) == dt.date(2027, 1, 3), "year rollover forward")
check(M.back_by("Knee injury - Unknown return date", dt.date(2026, 12, 26)) is None, "no date")
out = [["Ronald Araujo", "out", "Suspended until 30 Dec"], ["Conor Bradley", "out", "Unknown return date"], ["Virgil van Dijk", "doubt", "25% chance of playing"]]
check("Ronald Araujo" in M.out_for({"ko": "2026-12-26T17:30Z"}, out), "ban ignored before return date")
check("Ronald Araujo" not in M.out_for({"ko": "2026-12-30T19:30Z"}, out), "ban applied after return date")
check("Conor Bradley" in M.out_for({"ko": "2027-03-01T15:00Z"}, out), "undated injury not applied")
check("Virgil van Dijk" not in M.out_for({"ko": "2026-12-26T17:30Z"}, out), "doubt treated as out")

# the data the app actually ships: nobody banned or ruled out is in a predicted XI
RECENT = sorted(json.loads((A / "history" / "games.json").read_text()).values(), key=lambda g: g["date"])[-5:]
site = A / "site" / "data.json"
D = json.loads(site.read_text()) if site.exists() else json.loads((A / "data.json").read_text())
model = D.get("model") or json.loads((A / "model.json").read_text())
pred = {m["id"]: [r[0] for r in m.get("xi", [])] for m in model.get("fixtures", [])}
def same(a, b): a, b = M.norm(a), M.norm(b); return a == b or a.endswith(" " + b) or b.endswith(" " + a)
for f in D["fixtures"]:
    if f.get("confirmed"): continue
    xi = pred.get(f["id"], [])
    check(len(xi) == 11, f"{f['id']}: predicted XI has {len(xi)} players")
    for n in M.out_for(f, D.get("out", [])) + list(f.get("suspended", [])):
        bad = [p for p in xi if same(p, n)]
        check(not bad, f"{f['id']}: {n} is ruled out but in the predicted XI")
    # the back four is a real back line: left-back, right-back and two centre-backs, each in a position he plays
    import itertools
    def rl(k):
        t = (D["players"].get(k, {}).get("pos") or "").lower(); r = set()
        if "left-back" in t or "left wing-back" in t: r.add("L")
        if "right-back" in t or "right wing-back" in t: r.add("R")
        if "centre-back" in t or t.strip() == "defender": r.add("C")
        for sl, role in (("LB", "L"), ("RB", "R"), ("CD-L", "C"), ("CD-R", "C")):  # filled in there in the last 5 games
            if any(p["start"] and p.get("pos") == sl and (p["name"] == k or p["name"].endswith(" " + k)) for g in RECENT for p in g["players"]): r.add(role)
        return r or {"C"}
    back = [m for m in model.get("fixtures", []) if m["id"] == f["id"]]
    ds = [r[0] for r in (back[0]["xi"] if back else []) if 65 <= r[2] < 85]
    if len(ds) == 4:
        check(any("L" in rl(ds[a]) and "R" in rl(ds[b]) and "C" in rl(ds[c]) and "C" in rl(ds[d]) for a, b, c, d in itertools.permutations(range(4))), f"{f['id']}: back four {ds} isn't a real back line")
    bn = back[0].get("bench", []) if back else []
    check(len(bn) == 9 and not set(bn) & set(xi), f"{f['id']}: predicted bench has {len(bn)} players or repeats a starter")
    for n in M.out_for(f, D.get("out", [])) + list(f.get("suspended", [])):
        check(not [p for p in bn if same(p, n)], f"{f['id']}: {n} is ruled out but on the predicted bench")
    # the XI is the likeliest valid eleven: nobody on the bench has a higher chance than a starter in the same
    # position group, unless the starter is the only way to field a proper back line (e.g. a right-back)
    if back and not f.get("xi"):
        m0 = back[0]; pct = {r[0]: r[3] for r in m0["xi"]}
        for b_, bp in m0.get("benchPct", {}).items():
            g = m0.get("benchGroup", {}).get(b_)
            for s_, sp in pct.items():
                if m0.get("xiGroup", {}).get(s_) != g or bp <= sp: continue
                ok = False
                if g == "DEF":
                    swapped = [b_ if x == s_ else x for x in ds]
                    ok = not any("L" in rl(swapped[a]) and "R" in rl(swapped[b]) and "C" in rl(swapped[c]) and "C" in rl(swapped[d]) for a, b, c, d in itertools.permutations(range(4)))
                check(ok, f"{f['id']}: {b_} ({bp}%) is on the bench ahead of starter {s_} ({sp}%)")
    # generated text must read properly: nothing empty, no dangling "in for ." style gaps
    import re as _re
    w = str(f.get("why") or "")
    check(len(w) > 40 and not _re.search(r"\bfor\s*\.|\bin for\s*[.,]|[,:]\s*\.|\s\.|\.\.|\bNone\b|\bnan\b|undefined", w), f"{f['id']}: garbled reason text: {w[:80]}")
    if back:
        check(len(back[0].get("ins", [])) == len(back[0].get("outs", [])), f"{f['id']}: 'changed from team news' lists {len(back[0].get('ins', []))} in but {len(back[0].get('outs', []))} out")
    if not f.get("xi"):
        check(f.get("why") and not str(f["why"]).startswith("Ten days away") and "sharpen this after" not in str(f["why"]), f"{f['id']}: old hand-written reason left on a model pick")

print("\n".join(fails) if fails else "LINEUP RULES PASS")
sys.exit(1 if fails else 0)
