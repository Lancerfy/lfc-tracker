"""Match predictions and a season projection from ESPN's free feed (no AI).

Writes projections.json:
  matches: for each upcoming fixture in data.json, expected goals, most likely score and win/draw/loss chances
  season:  10,000 simulated finishes of the Premier League from the current table and remaining fixtures
  log:     past match predictions and how they turned out, so the app can show its hit rate
"""
import json, math, pathlib, random, subprocess, unicodedata, datetime as dt

D = pathlib.Path(__file__).resolve().parent
API = "https://site.api.espn.com/apis"
SIMS = 10000
PRIOR_GAMES = 6      # shrink early-season form towards average
HOME = 1.12          # home teams score about 12% more than average in the PL


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", url], capture_output=True).stdout
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return {}


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()
    for w in (" fc", " afc", " hotspur", " united", " city", " and hove albion", " wanderers"):
        s = s.replace(w, "")
    return s.replace("&", "and").strip()


def standings():
    d = get(f"{API}/v2/sports/soccer/eng.1/standings")
    teams = {}
    for e in d["children"][0]["standings"]["entries"]:
        st = {s["name"]: s.get("value") for s in e["stats"]}
        t = e["team"]
        teams[t["id"]] = {"name": t.get("shortDisplayName") or t["displayName"], "full": t["displayName"],
                          "P": int(st["gamesPlayed"]), "GF": int(st["pointsFor"]), "GA": int(st["pointsAgainst"]),
                          "Pts": int(st["points"])}
    return teams


def remaining(teams):
    seen = {}
    for tid in teams:
        d = get(f"{API}/site/v2/sports/soccer/eng.1/teams/{tid}/schedule?fixture=true")
        for e in d.get("events", []):
            c = e["competitions"][0]["competitors"]
            h = next(x["team"]["id"] for x in c if x["homeAway"] == "home")
            a = next(x["team"]["id"] for x in c if x["homeAway"] == "away")
            if h in teams and a in teams:
                seen[e["id"]] = (h, a, e["date"])
    return list(seen.values())


def strengths(teams):
    gp = sum(t["P"] for t in teams.values())
    avg = sum(t["GF"] for t in teams.values()) / gp if gp else 1.35
    s = {}
    for k, t in teams.items():
        n = t["P"] + PRIOR_GAMES
        s[k] = ((t["GF"] + PRIOR_GAMES * avg) / n / avg, (t["GA"] + PRIOR_GAMES * avg) / n / avg)
    return avg, s


def rates(avg, s, h, a, neutral=False):
    ha = 1 if neutral else HOME
    return avg * s[h][0] * s[a][1] * ha, avg * s[a][0] * s[h][1] / ha


def pois(l, k):
    return math.exp(-l) * l ** k / math.factorial(k)


def outcome(lh, la):
    w = d = l = 0; best = (0, 0, 0)
    for i in range(9):
        for j in range(9):
            p = pois(lh, i) * pois(la, j)
            if i > j: w += p
            elif i == j: d += p
            else: l += p
            if p > best[2]: best = (i, j, p)
    return w, d, l, best


def sample(l):
    # Poisson sample (Knuth), fine for small means
    L, k, p = math.exp(-l), 0, 1.0
    while True:
        p *= random.random()
        if p <= L: return k
        k += 1


def main():
    random.seed(7)
    data = json.loads((D / "data.json").read_text())
    teams = standings()
    fx = remaining(teams)
    lfc = next(k for k, t in teams.items() if "Liverpool" in t["full"])
    # xG predicts future goals better than goals do: blend Liverpool's league xG in 50/50
    xg = [m for m in data.get("xg", []) if len(m) > 5 and m[5] == "PL"]
    if xg:
        t = teams[lfc]; n = len(xg)
        t["GF"] = round(0.5 * t["GF"] + 0.5 * sum(m[3] for m in xg) * t["P"] / n, 1)
        t["GA"] = round(0.5 * t["GA"] + 0.5 * sum(m[4] for m in xg) * t["P"] / n, 1)
    avg, s = strengths(teams)
    by = {norm(t["full"]): k for k, t in teams.items()}

    def find(name):
        n = norm(name)
        return by.get(n) or next((k for full, k in by.items() if n and (n in full or full in n)), None)

    # 1. the next matches
    matches = []
    for f in data["fixtures"]:
        opp = find(f.get("opponent", ""))
        cup = "Premier" not in f.get("comp", "")
        if opp:
            so = s[opp]
        else:  # not a Premier League side: assume a weaker team
            so = (0.7, 1.4)
        ss = dict(s); ss["_o"] = so
        o = opp or "_o"
        home = f.get("home") is not False
        lh, la = rates(avg, ss, lfc, o) if home else rates(avg, ss, o, lfc)
        lf, la_ = (lh, la) if home else (la, lh)
        if cup:  # rotated side in the cups: Liverpool a bit weaker in attack
            lf *= 0.92
        hw, dr, hl, best = outcome(*((lf, la_) if home else (la_, lf)))
        win, loss = (hw, hl) if home else (hl, hw)
        sc = (best[0], best[1]) if home else (best[1], best[0])
        matches.append({"id": f["id"], "xgFor": round(lf, 2), "xgAgainst": round(la_, 2),
                        "win": round(win * 100), "draw": round(dr * 100), "loss": round(loss * 100),
                        "score": f"{sc[0]}-{sc[1]}", "cup": cup,
                        "note": "In a cup tie a draw goes to extra time or penalties." if cup else ""})

    # 2. the season
    finish = {k: [0] * 20 for k in teams}
    pts_tot = {k: 0 for k in teams}
    for _ in range(SIMS):
        pts = {k: t["Pts"] for k, t in teams.items()}
        gd = {k: t["GF"] - t["GA"] for k, t in teams.items()}  # (Liverpool uses the blend; ties are rare)
        for h, a, _d in fx:
            lh, la = rates(avg, s, h, a)
            x, y = sample(lh), sample(la)
            gd[h] += x - y; gd[a] += y - x
            if x > y: pts[h] += 3
            elif x == y: pts[h] += 1; pts[a] += 1
            else: pts[a] += 3
        order = sorted(teams, key=lambda k: (-pts[k], -gd[k], random.random()))
        for i, k in enumerate(order):
            finish[k][i] += 1
            pts_tot[k] += pts[k]
    table = []
    for k, t in teams.items():
        f = finish[k]
        table.append({"team": t["name"], "pts": t["Pts"], "proj": round(pts_tot[k] / SIMS),
                      "title": round(f[0] / SIMS * 100, 1), "top4": round(sum(f[:4]) / SIMS * 100, 1),
                      "top5": round(sum(f[:5]) / SIMS * 100, 1), "releg": round(sum(f[17:]) / SIMS * 100, 1),
                      "lfc": k == lfc})
    table.sort(key=lambda r: -r["proj"])
    lpos = [round(x / SIMS * 100, 1) for x in finish[lfc]]

    # 3. learning log: store each prediction, score it once the result is in
    logf = D / "history" / "match_preds.json"
    log = json.loads(logf.read_text()) if logf.exists() else []
    known = {e["id"] for e in log}
    for f, m in zip(data["fixtures"], matches):
        if f["id"] not in known and not f.get("result"):
            log.append({"id": f["id"], "espn": f.get("espn", {}), "match": f.get("tab"), "ko": f.get("ko"),
                        "win": m["win"], "draw": m["draw"], "loss": m["loss"], "score": m["score"]})
        else:  # keep the latest pre-match numbers until kick-off
            for e in log:
                if e["id"] == f["id"] and "actual" not in e and f.get("ko", "") > dt.datetime.now(dt.timezone.utc).isoformat():
                    e.update({"win": m["win"], "draw": m["draw"], "loss": m["loss"], "score": m["score"]})
    for e in log:
        if "actual" in e or not e.get("espn", {}).get("id"):
            continue
        sm = get(f"{API}/site/v2/sports/soccer/{e['espn']['league']}/summary?event={e['espn']['id']}")
        comp = (sm.get("header", {}).get("competitions") or [{}])[0]
        if not comp.get("status", {}).get("type", {}).get("completed"):
            continue
        c = comp.get("competitors", [])
        me = next((x for x in c if "Liverpool" in x.get("team", {}).get("displayName", "")), None)
        them = next((x for x in c if x is not me), None)
        if not me or not them:
            continue
        g, h = int(me.get("score", 0)), int(them.get("score", 0))
        res = "win" if g > h else "draw" if g == h else "loss"
        e["actual"] = f"{g}-{h}"; e["result"] = res
        pick = max(("win", "draw", "loss"), key=lambda r: e[r])
        e["right"] = pick == res; e["exact"] = e["score"] == e["actual"]
        e["brier"] = round(sum((e[r] / 100 - (r == res)) ** 2 for r in ("win", "draw", "loss")), 3)
    logf.write_text(json.dumps(log, ensure_ascii=False, indent=0))
    done = [e for e in log if "actual" in e]

    out = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
           "matches": matches, "season": table, "lfcFinish": lpos, "sims": SIMS,
           "remaining": len(fx), "leagueAvgGoals": round(avg, 2),
           "record": [{"match": e["match"], "pred": f"{e['score']} ({max(e['win'], e['draw'], e['loss'])}%)",
                       "actual": e["actual"], "right": e["right"], "exact": e["exact"]} for e in done]}
    (D / "projections.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("matches", [(m["id"], m["score"], m["win"], m["draw"], m["loss"]) for m in matches])
    print("LFC finish", lpos[:6], "remaining", len(fx))
    print([(r["team"], r["proj"], r["title"], r["top4"]) for r in table[:6]])


if __name__ == "__main__":
    main()
