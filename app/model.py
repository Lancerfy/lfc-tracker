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
import hashlib, json, re, pathlib, subprocess, time, datetime as dt, itertools, unicodedata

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



FORM = {}


def load_form():
    """Goals and assists per Liverpool player per game date, from the cached match reports."""
    f = D / "history" / "reports.json"
    if not f.exists(): return {}
    out = {}
    try: reps = json.loads(f.read_text())
    except Exception: return {}
    for r in (reps.values() if isinstance(reps, dict) else reps):
        if not isinstance(r, dict): continue
        day = out.setdefault(str(r.get("date", ""))[:10], {})
        for e in r.get("ev") or []:
            if isinstance(e, list) and len(e) >= 4 and e[1] == "goal" and e[2] == "L":
                for who in (e[3], e[4] if len(e) > 4 else ""):
                    if who: day[who] = day.get(who, 0) + 1
    return out


def score_players(past, when, comp_kind, next_league_gap_days, P, gk=False):
    """Return {player: score} using only games in `past` (all before `when`)."""
    half_life, rest_pen, bigprev_pen, cross_w = P[:4]
    form_w = P[4] if len(P) > 4 else 0.0
    league_rest = P[5] if len(P) > 5 else 0.0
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
            elif comp_kind == "league" and gap <= 3 and league_rest:  # quick league turnaround
                x -= league_rest * x
            if comp_kind == "cup" and next_league_gap_days is not None and next_league_gap_days <= 3 and x > 0.7:
                x -= bigprev_pen * x
        if form_w:  # goals + assists in his last two games (any competition), if the season shows Iraola rewards form
            ga = sum(FORM.get(g["date"][:10], {}).get(n, 0) for g in past[-2:])
            x += form_w * min(ga, 3) / 3 * (1 - x)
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




MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def back_by(note, ref):
    """The date a player is due back from a note like 'Suspended until 30 Dec' or 'Expected back 30 Dec', or None."""
    m = re.search(r"(?:until|back)\s+(\d{1,2})\s+([A-Za-z]{3})", str(note))
    if not m or m.group(2).lower() not in MONTHS: return None
    d, mo = int(m.group(1)), MONTHS[m.group(2).lower()]
    try: c = dt.date(ref.year, mo, d)
    except ValueError: return None
    if (c - ref).days > 180: c = c.replace(year=c.year - 1)   # "until 30 Dec" seen on 2 Jan means last year
    elif (ref - c).days > 180: c = c.replace(year=c.year + 1)
    return c


def out_for(f, out):
    """Names ruled out of fixture f: its own unavailable list plus injury-feed 'out' entries not due back by then."""
    day = dt.date.fromisoformat(f["ko"][:10])
    names = list(f.get("unavailable", []))
    for o in out:
        if o[1] != "out": continue
        b = back_by(o[2] if len(o) > 2 else "", day)
        if b is None or b > day: names.append(o[0])
    return names


def short_name(full):
    parts = full.split()
    s = " ".join(parts[1:]) if len(parts) > 1 else full
    return s[:1].upper() + s[1:]



SLOTS = {"GK": 1, "DEF": 4, "MID": 3, "FWD": 3}


def fill_slots(bl, group_of):
    """Turn 'share of recent starts' into a real chance of starting this game: in each position group the
    available players' chances must add up to the places on offer (1 keeper, 4 defenders, 3 midfielders,
    3 forwards). So when someone is banned or injured, the players who could replace him go up.
    Order within a group never changes; nobody goes above 99%."""
    out = dict(bl)
    groups = {}
    for k, v in bl.items():
        if v > 0: groups.setdefault(group_of(k), []).append(k)
    for g, ks in groups.items():
        need = SLOTS.get(g)
        if not need or sum(bl[k] for k in ks) <= 0: continue
        lo, hi = 0.0, 50.0
        for _ in range(60):  # find the scale that makes the capped chances add up to the places
            mid = (lo + hi) / 2
            if sum(min(0.99, bl[k] * mid) for k in ks) < need: lo = mid
            else: hi = mid
        for k in ks: out[k] = min(0.99, bl[k] * hi)
    return out


def xi_sig(xi):
    return hashlib.sha256(json.dumps([r[0] for r in xi or []], ensure_ascii=False).encode()).hexdigest()[:16]


def expire_stale_news(fixtures, last_game, now, first_run=False):
    """Hand-set team news only counts if it was set after the most recent game was played.
    A new or changed XI is stamped the first time it is seen (xiSig/xiAt), so nobody has to remember to date it.
    On the very first run under this rule, existing XIs can't be dated, so they count as old. Returns the ids whose news was dropped."""
    dropped = []
    for f in fixtures:
        if not f.get("xi"):
            f.pop("xiSig", None); f.pop("xiAt", None); continue
        sig = xi_sig(f["xi"])
        if f.get("xiSig") != sig:
            f["xiAt"] = "1970-01-01T00:00Z" if first_run else now
            f["xiSig"] = sig
        if last_game and f["xiAt"] < last_game:
            f["xi"], f["bench"], f["whyAuto"] = [], [], True
            f.pop("xiSig", None); f.pop("xiAt", None)
            dropped.append(f["id"])
    return dropped


def auto_why(f, prev, injured, league_changes=None, doubts=()):
    """Plain-English reason for a pick made from selection patterns alone."""
    ban = list(f.get("suspended", []))
    inj = [short_name(n) for n in injured if short_name(n) not in ban and n not in ban]
    s = "No fresh team news yet, so this is the model's pick from Iraola's team selections this season, in his usual " + (f.get("_shape") or "4-2-3-1") + "."
    if ban: s += " Banned: " + ", ".join(ban) + "."
    if inj: s += " Out: " + ", ".join(inj[:6]) + "."
    if doubts: s += " Doubtful (their chance of starting is cut to match): " + ", ".join(doubts) + "."
    if "Premier" in f.get("comp", "") and league_changes is not None:
        s += f" In recent league games he has changed about {league_changes:g} of the starting XI each time, so the league picks stay close to his strongest available side."
    if prev:
        try:
            gap = (dt.datetime.fromisoformat(f["ko"].replace("Z", "+00:00")) - dt.datetime.fromisoformat(prev["ko"].replace("Z", "+00:00"))).days
        except Exception:
            gap = None
        if gap is not None and gap <= 4 and "Premier" not in f.get("comp", ""):
            s += f" It's {gap} days after {prev.get('tab') or 'the previous game'}, so players with heavy recent minutes are less likely to start."
    return s + " It updates on its own when team news comes in."


def main():
    games = fetch_history()
    data = json.loads((D / "data.json").read_text())
    # tune parameters on the season so far
    FORM.update(load_form())
    grid = itertools.product([3, 5, 8, 12], [0, 0.2, 0.4, 0.6], [0, 0.2, 0.4], [0.3, 0.6, 1.0], [0, 0.15, 0.3, 0.5], [0, 0.1, 0.2, 0.35])
    best = max(grid, key=lambda P: backtest(games, P))
    acc = backtest(games, best)
    naive = backtest(games, (1000, 0, 0, 1.0, 0, 0))  # plain season start rate, no rest logic
    pos = positions(games)
    last_game = max((g["date"] for g in games), default="")
    dropped = expire_stale_news(data["fixtures"], last_game, dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "xiRule" not in data)
    data["xiRule"] = 1
    if dropped: print("old team news dropped for", dropped)
    out_names = [norm(o[0].split()[-1]) for o in data.get("out", []) if o[1] == "out"]
    doubt_chance = {}
    for o in data.get("out", []):
        mm = re.findall(r"(\d{1,3})% chance of playing", str(o[2] if len(o) > 2 else ""))
        if o[1] == "doubt" and mm: doubt_chance[norm(o[0]).split()[-1]] = min(int(mm[-1]), 100) / 100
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
            # where he has actually started this season: share of his starts in this exact slot
            slot = "LB" if xy[0] < 30 else "RB" if xy[0] > 70 else "CL" if xy[0] < 50 else "CR"
            h = back_pref.get(name, {}); tot = sum(h.values())
            if c >= 10 and h.get(slot, 0) > 0: c = 1  # not his listed position, but he has started there this season
            return c - (3 * h.get(slot, 0) / tot if tot else 0) + (0 if abs(orig[0] - xy[0]) < 1 else 0.1)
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
        for u in out_for(f, data.get("out", [])):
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
        return balance_back_four(xi[:11], ranked)
    back_pref = {}  # defenders: starts at left-back, left/right centre-back, right-back (recent games count more)
    for gi, g in enumerate(games):
        rw = 0.5 ** ((len(games) - 1 - gi) / 5)
        for p in g["players"]:
            c = str(p.get("pos") or "")
            sl = {"LB": "LB", "DL": "LB", "LWB": "LB", "CD-L": "CL", "CD-R": "CR", "RB": "RB", "DR": "RB", "RWB": "RB"}.get(c)
            if p["start"] and sl: d_ = back_pref.setdefault(short(p["name"]), {}); d_[sl] = d_.get(sl, 0) + rw
    def roles(k):
        t = (data["players"].get(k, {}).get("pos") or "").lower()
        r = set()
        if "left-back" in t or "left wing-back" in t: r.add("L")
        if "right-back" in t or "right wing-back" in t: r.add("R")
        if "centre-back" in t or t.strip() == "defender": r.add("C")
        # anyone who has filled in at the back recently (e.g. a midfielder at right-back) can cover that role too
        h = back_pref.get(k, {})
        for sl, role in (("LB", "L"), ("RB", "R"), ("CL", "C"), ("CR", "C")):
            if h.get(sl, 0) >= 0.5: r.add(role)
        if not r and kgroup(k, "MID") != "DEF": return set()
        return r or {"C"}
    def back_four_ok(ds):
        return any(
            "L" in roles(ds[a]) and "R" in roles(ds[b]) and "C" in roles(ds[c]) and "C" in roles(ds[d])
            for a, b, c, d in itertools.permutations(range(4)))
    def balance_back_four(xi, ranked):
        """The four defenders must make a real back line: a left-back, a right-back and two centre-backs
        (a player can cover any role his listed positions include). Keeps the likeliest such four."""
        ds = [x for x in xi if x[2] == "DEF"]
        if len(ds) != 4: return xi
        grp = {k: g for k, _, g in xi}
        # defenders, plus anyone else who has covered at the back recently (e.g. Szoboszlai at right-back)
        pool = [(k, v) for k, v in ranked if v > 0 and (kgroup(k, "MID") == "DEF" or (kgroup(k, "MID") != "GK" and roles(k)))][:12]
        def refill(gone):
            """Who comes into the XI for players moved into the back line, and how likely they are."""
            used = set(grp) | set(gone); adds = []
            for k in gone:
                g = grp.get(k)
                if not g or g == "DEF": continue
                nxt = next(((q, v) for q, v in ranked if v > 0 and q not in used and kgroup(q, spos.get(q, "MID")) == g), None)
                if nxt: adds.append((nxt[0], nxt[1], g)); used.add(nxt[0])
            return adds
        best = None
        for combo in itertools.combinations(pool, 4):
            names = [k for k, _ in combo]
            if not back_four_ok(names): continue
            adds = refill([k for k in names if grp.get(k) not in (None, "DEF")])
            sc = sum(v for _, v in combo) + sum(v for _, v, _ in adds)
            if best is None or sc > best[0] + 1e-9: best = (sc, combo, adds)
        if not best: return xi
        names = [k for k, _ in best[1]]
        return [x for x in xi if x[2] != "DEF" and x[0] not in names] + best[2] + [(k, v, "DEF") for k, v in best[1]]
    # learning log: every finished fixture with both inputs and the real XI
    logf = D / "history" / "predictions.json"
    log = json.loads(logf.read_text()) if logf.exists() else []
    spos = {}
    for n, g in pos.items(): spos[short(n)] = g
    # his usual shape: 4-2-3-1 when a central attacking midfielder plays behind a striker with a wide man each side
    shapes = {}
    for g in games:
        cs = [str(p.get("pos") or "") for p in g["players"] if p["start"]]
        sh = "4-2-3-1" if "AM" in cs and "AM-L" in cs and "AM-R" in cs else "4-3-3"
        if kind(g["lg"]) == "league": shapes[sh] = shapes.get(sh, 0) + 1
    shape = max(shapes, key=shapes.get) if shapes else "4-3-3"
    mid_pref = {}  # midfielders: starts as the 10 (AM) or holding on the left/right (LM/RM, DM-L/DM-R)
    for g in games:
        for p in g["players"]:
            c = str(p.get("pos") or "")
            sl = "AM" if c == "AM" else "L" if c in ("LM", "DM-L", "CM-L") else "R" if c in ("RM", "DM-R", "CM-R") else None
            if p["start"] and sl: d_ = mid_pref.setdefault(short(p["name"]), {}); d_[sl] = d_.get(sl, 0) + 1
    side_pref = {}  # forwards: starts on the left, right or through the middle (ESPN position codes)
    for g in games:
        for p in g["players"]:
            c = str(p.get("pos") or "")
            if not p["start"] or not c: continue
            sd = "L" if c.endswith("-L") or c == "LF" else "R" if c.endswith("-R") or c == "RF" else "C" if c in ("F", "CF") else None
            if sd: d_ = side_pref.setdefault(short(p["name"]), {}); d_[sd] = d_.get(sd, 0) + 1
    virtual = []  # predicted XIs of the games before this one, treated as played (workload for quick turnarounds)
    def model_probs(f):
        when = dt.datetime.fromisoformat(f["ko"].replace("Z", "+00:00"))
        c = f.get("comp", "")
        comp = "league" if "Premier" in c else "europe" if "Champions" in c else "cup"
        later = [x for x in sched if x["ko"] > f["ko"] and "Premier" in x.get("comp", "")]
        gap = (dt.datetime.fromisoformat(later[0]["ko"].replace("Z", "+00:00")) - when).days if later else None
        past = [g for g in games + virtual if g["date"] < f["ko"]]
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
        ruled = [norm(u) for u in out_for(f, data.get("out", []))]
        for k in bl:  # anyone ruled out for this game can't be picked, even if he isn't in the squad list
            nk = norm(k)
            if any(nk == u or u.endswith(" " + nk) or nk.endswith(" " + u) for u in ruled): bl[k] = 0
        if not f.get("xi"):  # a doubt with a published chance of playing (Premier League injury feed) is scaled by it
            for k in bl:
                c = doubt_chance.get(norm(k).split()[-1])
                if c is not None: bl[k] *= c
        if not f.get("xi"):
            bl = fill_slots(bl, lambda k: kgroup(k, spos.get(k, "MID")))
        xi = pick(bl, spos)
        names = [k for k, _, _ in xi]
        coords = {r[0]: (r[1], r[2]) for r in f["xi"]}
        free = {}
        for r in f["xi"]:
            if r[0] not in names: free.setdefault(kgroup(r[0], "MID"), []).append((r[1], r[2]))
        if not f["xi"]:  # no team news: lay the XI out in his most-used shape this season
            if shape == "4-2-3-1":  # two holding midfielders, a 10 behind the striker, wide men either side of the 10
                free = {"GK": [(50, 92)], "DEF": [(14, 72), (38, 77), (62, 77), (86, 72)], "MID": [(35, 58), (65, 58), (50, 38)], "FWD": [(14, 36), (86, 36), (50, 15)]}
            else:
                free = {"GK": [(50, 92)], "DEF": [(14, 72), (38, 77), (62, 77), (86, 72)], "MID": [(30, 52), (50, 56), (70, 52)], "FWD": [(16, 30), (84, 30), (50, 16)]}
        rest = []
        out = []
        # the striker's slot goes to the picked forward who has started through the middle most (ties: listed as a striker, then likeliest)
        fw = [(k, v) for k, v, g in xi if g == "FWD" and k not in coords]
        mids = [k for k, v, g in xi if g == "MID" and k not in coords]
        the_ten = max(mids, key=lambda k: (mid_pref.get(k, {}).get("AM", 0), bl.get(k, 0))) if mids else None
        centre_fwd = max(fw, key=lambda kv: (side_pref.get(kv[0], {}).get("C", 0), "striker" in (data["players"].get(kv[0], {}).get("pos") or "").lower(), kv[1]))[0] if fw else None
        for k, v, g in xi:
            if k in coords: xy = coords[k]
            elif free.get(g):
                ptxt = (data["players"].get(k, {}).get("pos") or "").lower()
                j = 0
                if not f["xi"] and g == "FWD":  # striker through the middle, wingers wide
                    cen = [i for i, q in enumerate(free[g]) if q[0] == 50]
                    wide = [i for i, q in enumerate(free[g]) if q[0] != 50]
                    sd = side_pref.get(k, {})
                    if wide and sd:  # put a winger on the side he has started on most this season
                        want = "L" if sd.get("L", 0) >= sd.get("R", 0) else "R"
                        wide = sorted(wide, key=lambda i: (free[g][i][0] < 50) != (want == "L"))
                    striker = k == centre_fwd
                    j = (cen or wide)[0] if striker else (wide or cen)[0]
                if not f["xi"] and g == "MID" and shape == "4-2-3-1":
                    ten = [i for i, q in enumerate(free[g]) if q[0] == 50]
                    hold = sorted([i for i, q in enumerate(free[g]) if q[0] != 50], key=lambda i: free[g][i][0])
                    mp = mid_pref.get(k, {})
                    if k == the_ten and ten: j = ten[0]
                    elif hold: j = hold[0] if mp.get("L", 0) >= mp.get("R", 0) else hold[-1]
                    else: j = 0
                xy = free[g].pop(j)
            else: rest.append((k, v)); continue
            out.append([k, xy[0], xy[1], round(min(v, 0.99) * 100)])
        left = [xy for l in free.values() for xy in l]
        for (k, v), xy in zip(rest, left): out.append([k, xy[0], xy[1], round(min(v, 0.99) * 100)])
        out = fit_back_line(out)
        # what the learned patterns changed from hand-set team news (nothing to compare when there is none)
        ins = [k for k in names if k not in coords] if f["xi"] else []; outs = [r[0] for r in f["xi"] if r[0] not in names]
        bench = [k for k in outs + f.get("bench", []) if k not in names and bl.get(k, 0) > 0]
        # fill the rest of the 9-man bench from the model: next most likely available players, always with a back-up keeper
        def avail(k):
            nk = norm(k); return not any(nk == u or u.endswith(" " + nk) or nk.endswith(" " + u) for u in ruled)
        spare = [k for k, v in sorted(bl.items(), key=lambda kv: -kv[1]) if v > 0 and k not in names and k not in bench]
        spare += sorted((k for k in keys if k not in names and k not in bench and k not in spare and avail(k)), key=lambda k: -(data["players"][k].get("apps") if isinstance(data["players"][k].get("apps"), (int, float)) else 0))
        if not any(kgroup(k, spos.get(k, "MID")) == "GK" for k in bench):
            gk = [k for k in spare if kgroup(k, spos.get(k, "MID")) == "GK" or "goalkeeper" in (data["players"].get(k, {}).get("pos") or "").lower()]
            if gk: bench.append(gk[0]); spare.remove(gk[0])
        bench += spare[:max(0, 9 - len(bench))]
        bench = bench[:9]
        bench = list(dict.fromkeys(bench))
        full_of = {short(n): n for n in pos}
        virtual.append({"lg": {"Premier": "eng.1", "Champions": "uefa.champions"}.get(next((w for w in ("Premier", "Champions") if w in f.get("comp", "")), ""), "eng.league_cup"),
                        "date": f["ko"], "name": "predicted", "players": [{"name": full_of.get(r[0], r[0]), "start": True, "pos": ""} for r in out]})
        fx.append({"id": f["id"], "formation": shape if not f["xi"] else None, "xi": out, "bench": bench, "benchPct": {k: round(min(bl.get(k, 0), 0.99) * 100) for k in bench},
                   "benchGroup": {k: kgroup(k, spos.get(k, "MID")) for k in bench}, "xiGroup": {k: g for k, _, g in xi}, "ins": ins, "outs": outs})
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
        "params": {"half_life_games": best[0], "rest_penalty": best[1], "big_game_next_penalty": best[2], "other_comp_weight": best[3], "form_weight": best[4], "league_rest_penalty": best[5]},
        "cupChanges": round(sum(changes) / len(changes), 1) if changes else None,
        "leagueStarts": sorted(starts.items(), key=lambda kv: -kv[1])[:14],
        "leagueGames": len(lg),
        "fixtures": fx,
        "newsWeight": W, "learned": learned,
        "load": load,
    }
    # a game with no fresh team news gets a reason written from the model, never an old hand-written one
    injured = [o[0] for o in data.get("out", []) if o[1] == "out"]
    lgs = [g for g in games if kind(g["lg"]) == "league"]
    diffs = [len({p["name"] for p in a["players"] if p["start"]} - {p["name"] for p in b["players"] if p["start"]}) for a, b in zip(lgs, lgs[1:])]
    league_changes = round(sum(diffs[-10:]) / len(diffs[-10:]), 1) if diffs else None
    for i, f in enumerate(sched):
        if not f.get("xi") and (f.get("whyAuto") or not f.get("why") or f["id"] in dropped or str(f.get("why")).startswith("No team news yet")):
            inj = [n for n in out_for(f, data.get("out", [])) if n not in f.get("unavailable", [])]
            f["_shape"] = shape
            f["why"] = auto_why(f, sched[i - 1] if i else None, inj, league_changes, [short_name(o[0]) for o in data.get("out", []) if o[1] == "doubt"]); f["whyAuto"] = True
            f.pop("_shape", None)
    (D / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    (D / "model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in model.items() if k != "fixtures"}, ensure_ascii=False))
    for f in fx:
        print(f["id"], [(x[0], x[3]) for x in f["xi"]], "in", f["ins"], "out", f["outs"])
    print("news weight", W, learned)


if __name__ == "__main__":
    main()
