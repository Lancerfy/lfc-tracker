"""Line-up model: learns Iraola's selection habits from every Liverpool team sheet this season.

Fetches completed games from ESPN's public feed (cached in history/), then for each upcoming
fixture scores every available player by:
  - recency-weighted start rate in the same kind of competition (league v cup/Europe)
  - a rest penalty when he started very recently and this is a rotation-type game
  - a "big game next" penalty for cup games a few days before a league game
Players marked out in data.json are excluded. The XI is picked by position (1 GK, 4 DEF, 3 MID, 3 FWD).
Parameters are tuned by back-testing on the season so far; the accuracy is written out with the picks.

Run: python3 -I model.py  -> writes model.json next to this file.
"""
import json, pathlib, subprocess, time, datetime as dt, itertools, unicodedata

D = pathlib.Path(__file__).parent
HIST = D / "history"; HIST.mkdir(exist_ok=True)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
LEAGUES = ["eng.1", "uefa.champions", "eng.league_cup", "eng.fa"]


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", url], capture_output=True).stdout
    return json.loads(raw or b"{}")


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def fetch_history():
    cache = HIST / "games.json"
    games = json.loads(cache.read_text()) if cache.exists() else {}
    for lg in LEAGUES:
        now = dt.datetime.now(dt.timezone.utc)
        season = now.year if now.month >= 7 else now.year - 1   # ESPN names a season by its starting year
        sched = get(f"{ESPN}{lg}/teams/364/schedule?season={season}")
        for e in sched.get("events", []):
            if e["id"] in games or not e["competitions"][0].get("status", {}).get("type", {}).get("completed"):
                continue
            s = get(f"{ESPN}{lg}/summary?event={e['id']}")
            lfc = next((t for t in s.get("rosters", []) if "Liverpool" in t["team"]["displayName"]), None)
            if not lfc:
                continue
            ps = []
            for p in lfc.get("roster", []):
                ps.append({"name": p["athlete"]["displayName"], "start": bool(p.get("starter")),
                           "pos": (p.get("position") or {}).get("abbreviation", ""), "sub": bool(p.get("subbedIn"))})
            games[e["id"]] = {"lg": lg, "date": e["date"], "name": e["name"], "players": ps}
            time.sleep(0.3)
    cache.write_text(json.dumps(games, ensure_ascii=False, indent=0))
    return sorted(games.values(), key=lambda g: g["date"])


def group(pos):
    p = pos.upper()
    if p in ("G", "GK"): return "GK"
    if p.startswith(("D", "CB", "LB", "RB", "WB")) or p in ("CD-L", "CD-R", "LB", "RB"): return "DEF"
    if p.startswith(("F", "S", "CF", "LW", "RW")) or p in ("LM", "RM"): return "FWD"
    return "MID"


def kind(lg):
    return "league" if lg == "eng.1" else "europe" if lg.startswith("uefa") else "cup"


def score_players(past, when, comp_kind, next_league_gap_days, P, gk=False):
    """Return {player: score} using only games in `past` (all before `when`)."""
    half_life, rest_pen, bigprev_pen, cross_w = P
    if gk: cross_w = 0.0  # keepers are picked per competition (cup keeper v league keeper)
    s, w_tot, last_start = {}, 0.0, {}
    same = [g for g in past]
    for i, g in enumerate(reversed(same)):
        w = 0.5 ** (i / half_life)
        w *= 1.0 if kind(g["lg"]) == comp_kind else cross_w
        w_tot += w
        for p in g["players"]:
            if p["start"]:
                s[p["name"]] = s.get(p["name"], 0) + w
    for g in past:
        for p in g["players"]:
            if p["start"]:
                last_start[p["name"]] = g["date"]
    out = {}
    for n, v in s.items():
        x = v / w_tot if w_tot else 0
        ls = last_start.get(n)
        if ls:
            gap = (when - dt.datetime.fromisoformat(ls.replace("Z", "+00:00"))).days
            if comp_kind != "league" and gap <= 4:
                x -= rest_pen * x
            if comp_kind == "cup" and next_league_gap_days is not None and next_league_gap_days <= 3 and x > 0.7:
                x -= bigprev_pen * x
        out[n] = x
    return out


def positions(games):
    pos = {}
    for g in games:
        for p in g["players"]:
            if p["start"] and p["pos"]:
                pos.setdefault(p["name"], []).append(group(p["pos"]))
    return {n: max(set(v), key=v.count) for n, v in pos.items()}


def full_scores(past, when, ck, gap, P, pos):
    a = score_players(past, when, ck, gap, P)
    b = score_players(past, when, ck, gap, P, gk=True)
    return {n: (b.get(n, 0) if pos.get(n) == "GK" else v) for n, v in a.items()} | {n: v for n, v in b.items() if pos.get(n) == "GK"}


def pick_xi(scores, pos, out_names):
    need = {"GK": 1, "DEF": 4, "MID": 3, "FWD": 3}
    xi = []
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for n, v in ranked:
        if any(o in norm(n) for o in out_names):
            continue
        g = pos.get(n, "MID")
        if need.get(g, 0) > 0:
            need[g] -= 1; xi.append((n, v, g))
    # fill any gap with best remaining outfielders
    for n, v in ranked:
        if len(xi) >= 11: break
        if n not in [x[0] for x in xi] and pos.get(n) != "GK" and not any(o in norm(n) for o in out_names):
            xi.append((n, v, pos.get(n, "MID")))
    return xi[:11]


def next_league_gap(games_all, i):
    """Days from game i to the next league game (from the full list, which is known in advance)."""
    t = dt.datetime.fromisoformat(games_all[i]["date"].replace("Z", "+00:00"))
    for g in games_all[i + 1:]:
        if kind(g["lg"]) == "league":
            return (dt.datetime.fromisoformat(g["date"].replace("Z", "+00:00")) - t).days
    return None


def backtest(games, P, start=6):
    pos = positions(games)
    hits = tot = 0
    for i in range(start, len(games)):
        g = games[i]
        when = dt.datetime.fromisoformat(g["date"].replace("Z", "+00:00"))
        sc = full_scores(games[:i], when, kind(g["lg"]), next_league_gap(games, i), P, pos)
        # players who didn't feature at all in the match squad are treated as unavailable
        squad = {p["name"] for p in g["players"]}
        sc = {n: v for n, v in sc.items() if n in squad}
        xi = {n for n, _, _ in pick_xi(sc, pos, [])}
        actual = {p["name"] for p in g["players"] if p["start"]}
        hits += len(xi & actual); tot += 11
    return hits / tot if tot else 0


def main():
    games = fetch_history()
    data = json.loads((D / "data.json").read_text())
    # tune parameters on the season so far
    grid = itertools.product([3, 5, 8, 12], [0, 0.2, 0.4, 0.6], [0, 0.2, 0.4], [0.3, 0.6, 1.0])
    best = max(grid, key=lambda P: backtest(games, P))
    acc = backtest(games, best)
    naive = backtest(games, (1000, 0, 0, 1.0))  # plain season start rate, no rest logic
    pos = positions(games)
    out_names = [norm(o[0].split()[-1]) for o in data.get("out", []) if o[1] == "out"]
    doubt = [norm(o[0].split()[-1]) for o in data.get("out", []) if o[1] == "doubt"]
    fx = []
    sched = sorted(data["fixtures"], key=lambda f: f.get("ko", ""))
    keys = list(data["players"].keys())
    def short(full):
        nf = norm(full)
        return next((k for k in keys if norm(k) in nf), full.split()[-1])
    def fit_back_line(out):
        """Put each defender in the back-line slot that suits him: full-backs wide, centre-backs central.
        A centre-back is only used at full-back if his listed positions include that side (e.g. Araujo at right-back)."""
        import itertools
        idx = [i for i, r in enumerate(out) if 65 <= r[2] < 85]
        if len(idx) < 3: return out
        slots = sorted([(out[i][1], out[i][2]) for i in idx])
        def side(x): return "L" if x < 30 else "R" if x > 70 else "C"
        def cost(name, xy, orig):
            roles = [t.strip() for t in (data["players"].get(name, {}).get("pos") or "").lower().split("/")]
            want = {"L": "left-back", "R": "right-back", "C": "centre-back"}[side(xy[0])]
            alt = {"L": ("left wing-back",), "R": ("right wing-back", "wing-back"), "C": ()}[side(xy[0])]
            if roles and roles[0] == want: c = 0
            elif want in roles or any(a in roles for a in alt): c = 1 + roles.index(want if want in roles else next(a for a in alt if a in roles))
            else: c = 10
            return c + (0 if abs(orig[0] - xy[0]) < 1 else 0.1)
        names = [out[i][0] for i in idx]; orig = {out[i][0]: (out[i][1], out[i][2]) for i in idx}
        best = min(itertools.permutations(slots), key=lambda perm: sum(cost(n, xy, orig[n]) for n, xy in zip(names, perm)))
        for i, xy in zip(idx, best): out[i] = [out[i][0], xy[0], xy[1], out[i][3]]
        return out
    def kgroup(k, fallback):
        t = (data["players"].get(k, {}).get("pos") or "").lower()
        if "goalkeeper" in t: return "GK"
        if "back" in t or "defender" in t: return "DEF"
        if "midfield" in t or "number 10" in t: return "MID"
        if "wing" in t or "striker" in t or "forward" in t: return "FWD"
        return fallback
    def news_probs(f):
        np_ = {k: 0.05 for k in keys}
        for k in f.get("bench", []): np_[k] = 0.25
        for r in f["xi"]: np_[r[0]] = r[3] / 100
        for u in f.get("unavailable", []) + [o[0] for o in data.get("out", []) if o[1] == "out"]:
            for k in keys:
                if norm(k) in norm(u) or norm(u) in norm(k): np_[k] = 0
        return np_
    def blend(npr, mpr, w):
        allk = set(npr) | set(mpr)
        return {k: (0 if npr.get(k, 0.05) == 0 else w * npr.get(k, 0.05) + (1 - w) * mpr.get(k, 0)) for k in allk}
    def pick(bl, mpos):
        need = {"GK": 1, "DEF": 4, "MID": 3, "FWD": 3}; xi = []
        ranked = sorted(bl.items(), key=lambda kv: -kv[1])
        for k, v in ranked:
            g = kgroup(k, mpos.get(k, "MID"))
            if v > 0 and need.get(g, 0) > 0: need[g] -= 1; xi.append((k, v, g))
        for k, v in ranked:
            if len(xi) >= 11: break
            if v > 0 and k not in [x[0] for x in xi] and kgroup(k, "MID") != "GK": xi.append((k, v, kgroup(k, "MID")))
        return xi[:11]
    # learning log: every finished fixture with both inputs and the real XI
    logf = D / "history" / "predictions.json"
    log = json.loads(logf.read_text()) if logf.exists() else []
    spos = {}
    for n, g in pos.items(): spos[short(n)] = g
    def model_probs(f):
        when = dt.datetime.fromisoformat(f["ko"].replace("Z", "+00:00"))
        c = f.get("comp", "")
        comp = "league" if "Premier" in c else "europe" if "Champions" in c else "cup"
        later = [x for x in sched if x["ko"] > f["ko"] and "Premier" in x.get("comp", "")]
        gap = (dt.datetime.fromisoformat(later[0]["ko"].replace("Z", "+00:00")) - when).days if later else None
        past = [g for g in games if g["date"] < f["ko"]]
        sc = full_scores(past, when, comp, gap, best, pos)
        mp = {}
        for n, v in sc.items(): mp[short(n)] = max(mp.get(short(n), 0), min(v, 0.99))
        return mp
    for f in data["fixtures"]:
        if f.get("confirmed") and len(f["confirmed"]) == 11 and not any(e["id"] == f["id"] and e["date"] == f.get("date") for e in log):
            log.append({"id": f["id"], "date": f.get("date"), "match": f.get("tab"), "news": news_probs(f), "model": model_probs(f), "actual": f["confirmed"]})
    logf.write_text(json.dumps(log, ensure_ascii=False, indent=0))
    def hits(e, w): return len({k for k, _, _ in pick(blend(e["news"], e["model"], w), spos)} & set(e["actual"]))
    ws = [round(x * 0.1, 1) for x in range(11)]
    W = max(ws, key=lambda w: (sum(hits(e, w) for e in log), -abs(w - 0.6))) if log else 0.6
    learned = [{"match": e["match"], "news": hits(e, 1.0), "stats": hits(e, 0.0), "blend": hits(e, W)} for e in log]
    for f in sched:
        when = dt.datetime.fromisoformat(f["ko"].replace("Z", "+00:00"))
        c = f.get("comp", "")
        comp = "league" if "Premier" in c else "europe" if "Champions" in c else "cup"
        later = [x for x in sched if x["ko"] > f["ko"] and "Premier" in x.get("comp", "")]
        gap = (dt.datetime.fromisoformat(later[0]["ko"].replace("Z", "+00:00")) - when).days if later else None
        past = [g for g in games if g["date"] < f["ko"]]
        sc = full_scores(past, when, comp, gap, best, pos)
        unavailable = out_names + [norm(u) for u in f.get("unavailable", [])]
        bl = blend(news_probs(f), model_probs(f), W if f.get("xi") else 0.0)  # no team news yet: patterns only
        xi = pick(bl, spos)
        names = [k for k, _, _ in xi]
        coords = {r[0]: (r[1], r[2]) for r in f["xi"]}
        free = {}
        for r in f["xi"]:
            if r[0] not in names: free.setdefault(kgroup(r[0], "MID"), []).append((r[1], r[2]))
        if not f["xi"]:  # no team news: lay the XI out in a 4-3-3 shape
            free = {"GK": [(50, 92)], "DEF": [(14, 72), (38, 77), (62, 77), (86, 72)], "MID": [(30, 52), (50, 56), (70, 52)], "FWD": [(16, 30), (84, 30), (50, 16)]}
        rest = []
        out = []
        for k, v, g in xi:
            if k in coords: xy = coords[k]
            elif free.get(g):
                ptxt = (data["players"].get(k, {}).get("pos") or "").lower()
                j = 0
                if not f["xi"] and g == "FWD":  # striker through the middle, wingers wide
                    cen = [i for i, q in enumerate(free[g]) if q[0] == 50]
                    wide = [i for i, q in enumerate(free[g]) if q[0] != 50]
                    j = (cen or wide)[0] if "striker" in ptxt else (wide or cen)[0]
                xy = free[g].pop(j)
            else: rest.append((k, v)); continue
            out.append([k, xy[0], xy[1], round(min(v, 0.99) * 100)])
        left = [xy for l in free.values() for xy in l]
        for (k, v), xy in zip(rest, left): out.append([k, xy[0], xy[1], round(min(v, 0.99) * 100)])
        out = fit_back_line(out)
        ins = [k for k in names if k not in coords]; outs = [r[0] for r in f["xi"] if r[0] not in names]
        bench = [k for k in outs + f.get("bench", []) if k not in names]
        fx.append({"id": f["id"], "xi": out, "bench": list(dict.fromkeys(bench)), "ins": ins, "outs": outs})
    # what the model learned
    lg = [g for g in games if kind(g["lg"]) == "league"]
    changes = []
    for i, g in enumerate(games):
        if kind(g["lg"]) != "league":
            prev = [x for x in games[:i] if kind(x["lg"]) == "league"]
            if prev:
                a = {p["name"] for p in prev[-1]["players"] if p["start"]}
                b = {p["name"] for p in g["players"] if p["start"]}
                changes.append(len(a - b))
    starts = {}
    for g in lg:
        for p in g["players"]:
            if p["start"]: starts[p["name"]] = starts.get(p["name"], 0) + 1
    # recent workload per player (last 8 games, all competitions)
    recent = sorted(games, key=lambda g: g["date"])[-8:]
    def opp(g):
        h, _, a = g["name"].partition(" at ")
        o = h if "Liverpool" in a else a
        o = o.replace("Manchester United", "Man Utd").replace("Manchester City", "Man City").replace("Nottingham Forest", "Forest")
        return o.replace(" United", "").replace(" City", "").replace(" Hotspur", "").replace("FC ", "")
    load = {}
    for k in keys:
        row = []
        for g in recent:
            p = next((x for x in g["players"] if norm(k) in norm(x["name"])), None)
            code = "S" if p and p["start"] else "On" if p and p.get("sub") else "B" if p else "-"
            row.append([g["date"][:10], opp(g), code])
        load[k] = row
    model = {
        "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "games": len(games),
        "accuracy": round(acc * 100), "baseline": round(naive * 100),
        "params": {"half_life_games": best[0], "rest_penalty": best[1], "big_game_next_penalty": best[2], "other_comp_weight": best[3]},
        "cupChanges": round(sum(changes) / len(changes), 1) if changes else None,
        "leagueStarts": sorted(starts.items(), key=lambda kv: -kv[1])[:14],
        "leagueGames": len(lg),
        "fixtures": fx,
        "newsWeight": W, "learned": learned,
        "load": load,
    }
    (D / "model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in model.items() if k != "fixtures"}, ensure_ascii=False))
    for f in fx:
        print(f["id"], [(x[0], x[3]) for x in f["xi"]], "in", f["ins"], "out", f["outs"])
    print("news weight", W, learned)


if __name__ == "__main__":
    main()
