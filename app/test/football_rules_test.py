# Football rules for predicted line-ups: picks by role, stand-ins only when they've played there or the usual options
# are out, believable chances, workload and doubts that fade, and every case raised on 20 Dec (Szoboszlai at right-back,
# Araujo's ban, Van Dijk's doubt, quick turnarounds, Wirtz as the 10, wingers who can play up front).
import json, re, sys
from pathlib import Path
A = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(A))
import predict as PR

fails = []
def check(c, msg):
    if not c: fails.append(msg)

# ---------- a made-up season to test the rules on their own ----------
PL = {"Keeper": "Goalkeeper", "Lefty": "Left-back", "Cb One": "Centre-back", "Cb Two": "Centre-back", "Cb Three": "Centre-back",
      "Rb One": "Right-back", "Rb Two": "Right-back", "Mid One": "Midfield", "Mid Two": "Midfield", "Mid Three": "Midfield",
      "Ten": "Number 10", "Wing One": "Left wing", "Wing Two": "Right wing", "Wing Three": "Right wing", "Nine": "Striker"}
XI = [("Keeper", "G"), ("Lefty", "LB"), ("Cb One", "CD-L"), ("Cb Two", "CD-R"), ("Rb One", "RB"), ("Mid One", "LM"),
      ("Mid Two", "RM"), ("Ten", "AM"), ("Wing One", "AM-L"), ("Wing Two", "AM-R"), ("Nine", "F")]
BENCH = ["Cb Three", "Rb Two", "Mid Three", "Wing Three"]
def game(i, xi=XI, lg="eng.1"):
    return {"id": f"g{i}", "lg": lg, "date": f"2026-10-{i + 1:02d}T15:00Z", "name": "Liverpool v X",
            "players": [{"name": n, "start": True, "pos": c, "sub": False} for n, c in xi] + [{"name": n, "start": False, "pos": "", "sub": False} for n in BENCH]}
ROT = {"Rb One": "Rb Two", "Mid Two": "Mid Three", "Wing Two": "Wing Three"}   # a real squad: the reserves get some starts
def rot(i):
    if i % 3: return XI
    return [(ROT.get(n, n), c) for n, c in XI]
season = [game(i, rot(i)) for i in range(1, 13)]
for g in season:
    names = {p["name"] for p in g["players"]}
    g["players"] += [{"name": n, "start": False, "pos": "", "sub": False} for n in ROT if n not in names]
    g["players"] = [p for i_, p in enumerate(g["players"]) if p["name"] not in {q["name"] for q in g["players"][:i_]}]
eng = PR.Engine(season, {k: {"pos": v} for k, v in PL.items()}, {}, {}, {"sims": 200})
fx = lambda d, comp="Premier League": {"id": d, "ko": f"2026-11-{d}T15:00Z", "comp": comp}

r = eng.predict(fx("01"), [], {}, [])
check(r["slot"].get("Rb One") == "RB", "the regular right-back isn't at right-back")
check("Mid Three" not in r["slot"] or r["slot"]["Mid Three"] != "RB", "a midfielder who never played there was put at right-back")
check(max(r["pct"].values()) <= 0.95 + 1e-9, "a chance above 95%")
check(10.0 <= sum(r["pct"].values()) <= 11.5, f"chances add up to {sum(r['pct'].values()):.1f}, not about 11")
check(len(r["xi"]) == 11 and len({tuple(q[1:3]) for q in r["xi"]}) == 11, "XI isn't 11 players in 11 different places")

# a midfielder who has started at right-back this season is a real option there (Szoboszlai v Spurs)
s2 = season[:-1] + [game(12, [("Mid Three", "RB") if n == "Rb One" else (n, c) for n, c in XI])]
eng2 = PR.Engine(s2, {k: {"pos": v} for k, v in PL.items()}, {}, {}, {"sims": 200})
rs = eng2.role_starts(s2)
check(eng2.natural("Mid Three", "RB", rs), "a recent start at right-back doesn't make him an option there")
r2 = eng2.predict(fx("01"), ["Rb One"], {}, [])
check(r2["slot"].get("Mid Three") == "RB" or r2["slot"].get("Rb Two") == "RB", "with the regular right-back out, neither the recent stand-in nor the reserve plays there")

# every natural right-back out: someone covers, and the reason says so
r3 = eng.predict(fx("01"), ["Rb One", "Rb Two"], {}, [])
rb = next((k for k, s in r3["slot"].items() if s == "RB"), None)
check(rb is not None and len(r3["xi"]) == 11, "no right-back when both right-backs are out")
check(rb and "usual options are out" in r3["reasons"].get(rb, ""), f"cover at right-back has no reason saying so: {r3['reasons'].get(rb)}")

# bans: out for the game, back for the next
r4 = eng.predict(fx("01"), ["Nine"], {}, [])
check("Nine" not in r4["slot"] and r4["pct"].get("Nine", 0) == 0, "a banned player is still predicted")

# doubts fade by game, and a doubtful player's chance is below his fit chance
dg = PR.doubt_by_game([["Ten Man", "doubt", "Knee - 25% chance of playing"]], [fx("01"), fx("05"), fx("08")])
vals = [dg[f]["Ten Man"] for f in ("01", "05", "08")]
check(vals[0] == 0.25 and vals[0] < vals[1] < vals[2] < 1, f"doubt doesn't fade by game: {vals}")
r5 = eng.predict(fx("01"), [], {"Ten": 0.25}, [])
check(r5["pct"]["Ten"] < r["pct"]["Ten"] - 0.3, "a 25% doubt barely changes his chance")

# congested run: later games count the earlier predicted line-ups, so the chances drop and changes are expected
virt, prev, exp = [], None, []
for d in ("01", "04", "07"):
    f = {"id": d, "ko": f"2026-11-{d}T15:00Z", "comp": "Premier League"}
    rr = eng.predict(f, [], {}, virt)
    if prev: exp.append(sum(1 - rr["pct"].get(k, 0) for k in prev))
    prev = [q[0] for q in rr["xi"]]
    virt.append({"id": "v" + d, "virtual": True, "lg": "eng.1", "date": f["ko"], "players": [{"name": k, "start": True, "pos": ""} for k in prev], "mins": {k: 90 for k in prev}})
check(exp[0] >= 0.75 and exp[1] >= 1.0, f"three games in a week expect too few changes (want 0.75+ then 1+): {exp}")

# ---------- the real predictions the app shows ----------
site = A / "site" / "data.json"
D = json.loads(site.read_text()) if site.exists() else json.loads((A / "data.json").read_text())
M = D.get("model") or {}
check(M.get("accuracy", 0) >= M.get("baseline", 101), f"honest back-test {M.get('accuracy')}% is worse than the naive guess {M.get('baseline')}%")
check(isinstance(M.get("calibration"), list) and M["calibration"], "no published calibration")
byid = {m["id"]: m for m in M.get("fixtures", [])}
hist = sorted(json.loads((A / "history" / "games.json").read_text()).values(), key=lambda g: g["date"])
starts = {}
for g in hist:
    for p in g["players"]:
        if p["start"]:
            role = PR.CODE.get(p.get("pos") or "", (None,))[0]
            if role: starts.setdefault(PR.norm(p["name"]), set()).add(role)
def played(k, role):
    return any(role in v for n, v in starts.items() if n == PR.norm(k) or n.endswith(" " + PR.norm(k)) or n.split()[:1] == [PR.norm(k)])
need = {"GK": 1, "LB": 1, "CB": 2, "RB": 1, "DM": 2, "AM": 1, "W": 2, "ST": 1}
for f in D["fixtures"]:
    m = byid.get(f["id"])
    if not m or f.get("confirmed") or f.get("xi"): continue
    xi = [q[0] for q in m["xi"]]
    check(all(q[3] <= 95 for q in m["xi"]) and all(v <= 95 for v in m.get("benchPct", {}).values()), f"{f['id']}: a chance above 95%")
    roles = m.get("roles", {})
    got = {}
    for k in xi: got[roles.get(k)] = got.get(roles.get(k), 0) + 1
    check(got == need, f"{f['id']}: roles {got} don't make a 4-2-3-1")
    for k in xi:
        r_ = roles.get(k)
        nat = played(k, r_) or (r_ == "GK" and "Goalkeeper" in str(D["players"].get(k, {}).get("pos")))
        covering = "usual options are out" in str(m.get("reasons", {}).get(k, ""))
        check(nat or covering, f"{f['id']}: {k} at {r_} has never started there and isn't flagged as cover")
        w = str(m.get("reasons", {}).get(k, ""))
        check(len(w) > 15 and not re.search(r"\s\.|\.\.|None|nan|undefined|;\s*\.", w), f"{f['id']}: bad reason for {k}: {w!r}")
    if "Premier" in f.get("comp", ""):
        check("Alisson" in xi, f"{f['id']}: Alisson isn't in goal for a league game")
    if "Wirtz" in xi: check(roles["Wirtz"] == "AM", f"{f['id']}: Wirtz isn't the 10")
    if "Isak" in xi: check(roles["Isak"] == "ST", f"{f['id']}: Isak isn't up front")
    for n in f.get("suspended", []): check(n not in xi, f"{f['id']}: {n} is banned but predicted")
# Araujo: banned for Hull only
h = byid.get("hull"); v = byid.get("villa")
if h and any(f["id"] == "hull" and "Araujo" in f.get("suspended", []) for f in D["fixtures"]):
    check("Araujo" not in [q[0] for q in h["xi"]], "Araujo predicted for Hull despite the ban")
    if v: check("Araujo" in [q[0] for q in v["xi"]] or v.get("benchPct", {}).get("Araujo", 0) > 0, "Araujo not back in contention for Villa")

print("\n".join(fails) if fails else "FOOTBALL RULES PASS")
sys.exit(1 if fails else 0)
