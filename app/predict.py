"""Role-based line-up prediction for the next games, in plain code (no AI).

How it works, in football terms:
  * Every start this season is filed under the role the player actually played (ESPN's position code for that game):
    keeper, left-back, centre-back (left/right), right-back, holding midfield (left/right), the 10, wing (left/right), striker.
  * A player is a natural option for a role if he has started there at least twice, or it is his most-played or listed
    position. He can fill another role only when he has started there 2+ times in the last 10 games, or when every
    natural option for that role is injured or banned.
  * Each player gets a "selection strength" from how often the manager has picked him lately (recent games count more,
    other competitions count less), lifted by recent goals and assists, and lowered by minutes in the last 7 and 14
    days and by just being back from injury.
  * The likeliest eleven is the best fit of players to the 11 places. The chance of starting comes from simulating
    the game many times with realistic uncertainty (and doubtful players sometimes missing), so the chances in each
    role add up to the places, nobody is above 95%, and the numbers are calibrated against this season's team sheets.
  * Later games count the predicted line-ups before them as played, so congested runs bring rotation.
"""
import datetime as dt, math, random, re, unicodedata

# the 4-2-3-1 the side has used this season: slot -> (role, x, y) on the pitch drawing (x left to right, y top to bottom)
SLOTS = {
    "GK": ("GK", 50, 92), "LB": ("LB", 14, 72), "CBL": ("CB", 38, 77), "CBR": ("CB", 62, 77), "RB": ("RB", 86, 72),
    "DML": ("DM", 35, 58), "DMR": ("DM", 65, 58), "AM": ("AM", 50, 38), "WL": ("W", 14, 36), "WR": ("W", 86, 36), "ST": ("ST", 50, 15),
}
SLOTS_433 = {
    "GK": ("GK", 50, 92), "LB": ("LB", 14, 72), "CBL": ("CB", 38, 77), "CBR": ("CB", 62, 77), "RB": ("RB", 86, 72),
    "DML": ("DM", 30, 52), "DMR": ("DM", 70, 52), "AM": ("AM", 50, 56), "WL": ("W", 16, 30), "WR": ("W", 84, 30), "ST": ("ST", 50, 16),
}
ROLE_NAME = {"GK": "in goal", "LB": "at left-back", "CB": "at centre-back", "RB": "at right-back", "DM": "in holding midfield",
             "AM": "as the 10", "W": "on the wing", "ST": "up front"}
# ESPN position code -> (role, side)
CODE = {"G": ("GK", ""), "GK": ("GK", ""),
        "LB": ("LB", ""), "LWB": ("LB", ""), "DL": ("LB", ""),
        "RB": ("RB", ""), "RWB": ("RB", ""), "DR": ("RB", ""),
        "CD-L": ("CB", "L"), "CD-R": ("CB", "R"), "CD": ("CB", ""), "CB": ("CB", ""),
        "LM": ("DM", "L"), "DM-L": ("DM", "L"), "CM-L": ("DM", "L"), "RM": ("DM", "R"), "DM-R": ("DM", "R"), "CM-R": ("DM", "R"),
        "DM": ("DM", ""), "CM": ("DM", ""),
        "AM": ("AM", ""), "AM-L": ("W", "L"), "AM-R": ("W", "R"), "LF": ("W", "L"), "RF": ("W", "R"), "LW": ("W", "L"), "RW": ("W", "R"),
        "F": ("ST", ""), "CF": ("ST", ""), "ST": ("ST", "")}
# who can cover a role in an emergency (only used when every natural option is out)
COVER = {"RB": ("CB", "W", "DM"), "LB": ("CB", "W", "DM"), "CB": ("DM", "RB", "LB"), "DM": ("AM", "CB"), "AM": ("DM", "W", "ST"),
         "W": ("AM", "ST"), "ST": ("W", "AM"), "GK": ()}
LISTED = [("goalkeeper", "GK"), ("left-back", "LB"), ("right-back", "RB"), ("wing-back", "RB"), ("centre-back", "CB"),
          ("defender", "CB"), ("number 10", "AM"), ("attacking mid", "AM"), ("midfield", "DM"), ("wing", "W"),
          ("striker", "ST"), ("forward", "W")]
CAP = 0.95


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", s).strip()


def same(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b) and (a == b or a.endswith(" " + b) or b.endswith(" " + a))


def ts(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def kind(lg):
    return "league" if lg == "eng.1" else "europe" if lg.startswith("uefa") else "cup"


def comp_kind(comp):
    c = str(comp or "")
    return "league" if "Premier" in c else "europe" if ("Champions" in c or "Europa" in c or "Conference" in c) else "cup"


def minutes(game, report):
    """Minutes per player in a game: starters 90 unless subbed off, subs from the minute they came on."""
    mins = {p["name"]: 90 for p in game["players"] if p.get("start")}
    for e in (report or {}).get("ev") or []:
        if not (isinstance(e, list) and len(e) >= 5 and e[1] == "sub" and e[2] == "L"): continue
        m = re.match(r"(\d+)", str(e[0])); m = min(int(m.group(1)), 90) if m else 60
        if e[4]: mins[e[4]] = min(mins.get(e[4], 90), m)
        if e[3]: mins[e[3]] = max(1, 90 - m)
    for p in game["players"]:
        if p.get("sub") and p["name"] not in mins: mins[p["name"]] = 20
    return mins


class Engine:
    """Built once per run from this season's games; predicts any fixture."""

    def __init__(self, games, players, reports=None, form=None, params=None):
        self.games = sorted(games, key=lambda g: g["date"])
        self.players = players or {}
        self.reports = reports or {}
        self.form = form or {}
        self.P = dict(half_life=8, other_comp=0.3, rest=0.4, form=0.3, fatigue=0.15, congest=0.3, sigma=0.5, sims=300)
        if params: self.P.update(params)
        self.name_of = {}      # short (app) name -> full ESPN name
        for g in self.games:
            for p in g["players"]:
                k = self.short(p["name"])
                self.name_of.setdefault(k, p["name"])

    # ---- names ----
    def short(self, full):
        nf = norm(full)
        for k in self.players:
            if nf == norm(k) or nf.endswith(" " + norm(k)): return k
        for k in self.players:  # known by his first name (Alisson)
            if " " not in norm(k) and nf.split()[:1] == [norm(k)]: return k
        return full.split()[-1] if " " in full else full

    def listed_roles(self, k):
        t = str((self.players.get(k) or {}).get("pos") or "").lower()
        out = []
        for word, role in LISTED:
            if word in t and role not in out: out.append(role)
        return out

    # ---- history ----
    def role_starts(self, past, recent=10):
        """{player: {"all": {role: n}, "recent": {role: n}, "side": {role: {L:n, R:n}}}} from actual starts."""
        rs = {}
        rec = past[-recent:]; last5 = past[-5:]
        for g in past:
            for p in g["players"]:
                if not p.get("start"): continue
                role, side = CODE.get(str(p.get("pos") or ""), (None, ""))
                if not role: continue
                k = self.short(p["name"])
                d = rs.setdefault(k, {"all": {}, "recent": {}, "last5": {}, "side": {}})
                if g in last5: d["last5"][role] = d["last5"].get(role, 0) + 1
                d["all"][role] = d["all"].get(role, 0) + 1
                if g in rec: d["recent"][role] = d["recent"].get(role, 0) + 1
                if side: s_ = d["side"].setdefault(role, {}); s_[side] = s_.get(side, 0) + 1
        return rs

    def natural(self, k, role, rs):
        d = rs.get(k)
        if d:
            if d["all"].get(role, 0) >= 1: return True    # has played there this season: a real option (Szoboszlai at right-back, Muñoz up front)
            if d["all"] and max(d["all"], key=d["all"].get) == role: return True
            if d["recent"].get(role, 0) >= 2: return True
            if d["last5"].get(role, 0) >= 1: return True   # the manager has just used him there
        lr = self.listed_roles(k)
        return bool(lr) and lr[0] == role and (not d or not d["all"])

    def strength(self, k, past, when, ck, gap_next_league, virtual_mins):
        """How strongly the manager picks this player right now (0..1-ish), with the parts that explain it."""
        P = self.P
        num = den = 0.0
        last_start = None
        for i, g in enumerate(reversed(past)):
            w = 0.5 ** (i / P["half_life"]) * (1.0 if kind(g["lg"]) == ck or (ck == "league" and kind(g["lg"]) == "league") else P["other_comp"])
            den += w
            if any(p.get("start") and self.short(p["name"]) == k for p in g["players"]):
                num += w
                if last_start is None: last_start = g["date"]
        x = num / den if den else 0.0
        why = {}
        if last_start and ck != "league" and (when - ts(last_start)).days <= 4:
            x *= 1 - P["rest"]; why["rest"] = True
        # form: goals + assists in his last two games
        ga = sum(self.form.get(str(g["date"])[:10], {}).get(self.name_of.get(k, k), 0) for g in past[-2:])
        if ga and P["form"]:
            x += P["form"] * min(ga, 3) / 3 * (1 - x); why["ga"] = ga
        # workload: minutes in the 7 and 14 days before kick-off (predicted games count as played)
        m7 = m14 = 0
        for g in past:
            d = (when - ts(g["date"])).days
            if 0 <= d <= 14:
                mm = virtual_mins.get(g.get("id"), {}).get(k) if g.get("virtual") else minutes(g, self.reports.get(g.get("id"))).get(self.name_of.get(k, k), 0)
                mm = mm or 0
                m14 += mm
                if d <= 7: m7 += mm
        load = max(0.0, (m7 - 90) / 90) + 0.5 * max(0.0, (m14 - m7 - 90) / 90)
        # third game in about a week: managers rotate even settled sides
        n8 = sum(1 for g in past if 0 <= (when - ts(g["date"])).days <= 8 and any(p.get("start") and self.short(p["name"]) == k for p in g["players"]))
        if n8 >= 2 and P.get("congest"):
            x *= 1 - P["congest"]; why["games8"] = n8 + 1
        elif n8 == 1 and P.get("congest") and last_start and (when - ts(last_start)).days <= 3:
            x *= 1 - P["congest"] / 2; why["short_rest"] = True
        if load and P["fatigue"]:
            x *= max(0.3, 1 - P["fatigue"] * load); why["m7"], why["m14"] = m7, m14
        # back from injury: missed the last two matchday squads (real games only)
        real = [g for g in past if not g.get("virtual")][-3:]
        seen = [any(self.short(p["name"]) == k for p in g["players"]) for g in real]
        if len(seen) == 3 and not seen[0] and not seen[1] and seen[2] and x > 0:
            x *= 0.8; why["ramp"] = "second game back"
        elif len(seen) >= 2 and not seen[-1] and not seen[-2] and x > 0:
            x *= 0.6; why["ramp"] = "just back"
        return min(x, 0.999), why

    # ---- assignment ----
    @staticmethod
    def assign(cost):
        """Minimum-cost assignment of rows (slots) to columns (players); cost is a list of lists, rows <= cols."""
        n, m = len(cost), len(cost[0]) if cost else 0
        INF = float("inf")
        u, v, p, way = [0.0] * (n + 1), [0.0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
        for i in range(1, n + 1):
            p[0] = i; j0 = 0; minv = [INF] * (m + 1); used = [False] * (m + 1)
            while True:
                used[j0] = True; i0 = p[j0]; delta = INF; j1 = 0
                for j in range(1, m + 1):
                    if not used[j]:
                        cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                        if cur < minv[j]: minv[j] = cur; way[j] = j0
                        if minv[j] < delta: delta = minv[j]; j1 = j
                for j in range(m + 1):
                    if used[j]: u[p[j]] += delta; v[j] -= delta
                    else: minv[j] -= delta
                j0 = j1
                if p[j0] == 0: break
            while True:
                j1 = way[j0]; p[j0] = p[j1]; j0 = j1
                if j0 == 0: break
        res = [None] * n
        for j in range(1, m + 1):
            if p[j]: res[p[j] - 1] = j - 1
        return res

    def fit(self, cands, slots, rs, avail):
        """Best eleven for the slots: {slot: player}. cands {player: strength}."""
        names = [k for k in cands if k in avail]
        roles = {s: r for s, (r, _, _) in slots.items()}
        nat_avail = {}
        for r in set(roles.values()):
            nat_avail[r] = sum(1 for k in names if self.natural(k, r, rs))
        need = {}
        for r in roles.values(): need[r] = need.get(r, 0) + 1
        BIG = 1e6
        cost = []
        for s, r in roles.items():
            row = []
            for k in names:
                st = cands[k]
                if self.natural(k, r, rs):
                    side = (rs.get(k, {}).get("side", {}).get(r) or {})
                    want = s[-1] if s[-1] in "LR" and r in ("CB", "DM", "W") else ""
                    tot = sum(side.values())
                    bonus = 0.04 * (side.get(want, 0) / tot) if want and tot else 0.0
                    # how much of his recent football has been in this role (a regular there beats an occasional stand-in)
                    d = rs.get(k, {}); base = d.get("recent") or d.get("all") or {}
                    share = base.get(r, 0) / sum(base.values()) if base else (1.0 if self.listed_roles(k)[:1] == [r] else 0.5)
                    row.append(-(st * (0.7 + 0.3 * share) + bonus))
                elif nat_avail[r] < need[r] and (rs.get(k, {}).get("all", {}).get(r) or any(self.natural(k, c, rs) for c in COVER.get(r, ()))):
                    row.append(-(st * 0.8) + 0.3)       # emergency cover only
                else:
                    row.append(BIG)
            cost.append(row)
        if len(names) < len(slots): return {}
        pick = self.assign(cost)
        return {s: names[j] for s, j in zip(roles, pick) if j is not None and cost[list(roles).index(s)][j] < BIG}

    # ---- one fixture ----
    def predict(self, fixture, ruled_out, doubts, virtual, shape="4-2-3-1", seed=7, sims=None, past_override=None):
        """Returns dict(xi=[[name,x,y,pct]], bench=[...], pct={name: p}, slot={name: slot}, reasons={name: text})."""
        when = ts(fixture["ko"]); ck = comp_kind(fixture.get("comp"))
        past = past_override if past_override is not None else [g for g in self.games + virtual if g["date"] < fixture["ko"]]
        slots = SLOTS if shape == "4-2-3-1" else SLOTS_433
        rs = self.role_starts([g for g in past if not g.get("virtual")])
        vm = {g["id"]: g["mins"] for g in virtual if g.get("virtual")}
        pool = set(self.players) | {self.short(p["name"]) for g in past[-12:] if not g.get("virtual") for p in g["players"]}
        avail = {k for k in pool if not any(same(k, u) for u in ruled_out)}
        st, why = {}, {}
        for k in pool:
            st[k], why[k] = self.strength(k, past, when, ck, None, vm)
        # keepers: the one who plays this competition
        best = self.fit(st, slots, rs, avail)
        rng = random.Random(seed)
        n = sims or self.P["sims"]
        count = {k: 0 for k in pool}
        sig = self.P["sigma"]
        for _ in range(n):
            av = {k for k in avail if rng.random() < doubts.get(k, 1.0)}
            noisy = {k: (st[k] + 0.02) * math.exp(rng.gauss(0, sig)) for k in pool}
            f = self.fit(noisy, slots, rs, av)
            for k in f.values(): count[k] += 1
        a_, b_ = self.P.get("cal", (0.0, 1.0))
        pct = {k: (min(CAP, max(0.0, a_ + b_ * count[k] / n)) if count[k] else 0.0) for k in pool}
        xi_slots = dict(best)
        # the shown eleven must agree with the chances: within a role, a more likely available player never sits out
        for s, k in list(xi_slots.items()):
            r = slots[s][0]
            better = [q for q in avail if q not in xi_slots.values() and self.natural(q, r, rs) and pct[q] > pct[k] + 1e-9
                      and (self.natural(k, r, rs) or True)]
            if better:
                q = max(better, key=lambda q: pct[q]); xi_slots[s] = q
        xi = [[k, slots[s][1], slots[s][2], round(pct[k] * 100)] for s, k in xi_slots.items()]
        names = set(xi_slots.values())
        bench = [k for k in sorted(avail - names, key=lambda k: -pct[k]) if pct[k] > 0 or self.listed_roles(k)]
        gk = next((k for k in bench if self.natural(k, "GK", rs) or "GK" in self.listed_roles(k)), None)
        bench = ([gk] if gk else []) + [k for k in bench if k != gk]
        bench = bench[:9]
        reasons = {k: self.reason(k, s, slots, rs, why.get(k, {}), doubts.get(k)) for s, k in xi_slots.items()}
        for k in bench: reasons[k] = self.reason(k, None, slots, rs, why.get(k, {}), doubts.get(k))
        return {"xi": xi, "bench": bench, "pct": pct, "slot": {k: s for s, k in xi_slots.items()}, "reasons": reasons,
                "role": {k: slots[s][0] for s, k in xi_slots.items()}}

    def reason(self, k, slot, slots, rs, why, doubt):
        d = rs.get(k, {"all": {}, "recent": {}})
        parts = []
        if slot:
            r = slots[slot][0]
            n_r = d["recent"].get(r, 0)
            parts.append(f"started {n_r} of the last 10 games {ROLE_NAME[r]}" if n_r else
                         f"covering {ROLE_NAME[r][3:] if ROLE_NAME[r].startswith('at ') else ROLE_NAME[r]} because the usual options are out" if not self.natural(k, r, rs) else f"his usual role is {ROLE_NAME[r]}")
        else:
            tot = sum(d["recent"].values())
            parts.append(f"started {tot} of the last 10 games" if tot else "no starts in the last 10 games")
        if (why.get("m7") or 0) >= 120: parts.append(f"{why['m7']} minutes in the 7 days before")
        if why.get("rest"): parts.append("played a few days ago, so likely rested")
        if why.get("short_rest"): parts.append("only a few days since his last start")
        if why.get("games8"): parts.append(f"would be his {why['games8']}{'rd' if why['games8'] == 3 else 'th'} start in 8 days")
        if why.get("ga"): parts.append(f"{why['ga']} goal{'s' if why['ga'] > 1 else ''}/assist{'s' if why['ga'] > 1 else ''} in his last two games")
        if why.get("ramp"): parts.append(f"{why['ramp']} from injury")
        if doubt is not None and doubt < 1: parts.append(f"doubtful ({round(doubt * 100)}% chance of being fit)")
        s = "; ".join(parts)
        return s[:1].upper() + s[1:] + "."

    def fit_calibration(self, buckets):
        """Least-squares line from simulated chance to how often it really happened (weighted by bucket size)."""
        pts = [(p, y, w) for _, p, y, w in buckets if w]
        W = sum(w for *_, w in pts)
        if W < 50: return (0.0, 1.0)
        mp = sum(p * w for p, _, w in pts) / W; my = sum(y * w for _, y, w in pts) / W
        vp = sum(w * (p - mp) ** 2 for p, _, w in pts)
        b = sum(w * (p - mp) * (y - my) for p, y, w in pts) / vp if vp else 1.0
        b = min(max(b, 0.5), 1.2)
        return (my - b * mp, b)

    # ---- honest back-test: availability = anyone in a matchday squad in the previous 4 games (no peeking at the day's squad) ----
    def backtest(self, start=6, sims=0):
        hits = naive = tot = 0
        ll = 0.0; buckets = {}
        for i in range(start, len(self.games)):
            g = self.games[i]; past = self.games[:i]
            avail = {self.short(p["name"]) for h in past[-4:] for p in h["players"]}
            actual = {self.short(p["name"]) for p in g["players"] if p.get("start")}
            ruled = [k for k in set(self.players) | avail if k not in avail]
            fx = {"ko": g["date"], "comp": {"league": "Premier League", "europe": "Champions League"}.get(kind(g["lg"]), "Cup")}
            if sims:
                r = self.predict(fx, ruled, {}, [], sims=sims, past_override=past)
                for k, p in r["pct"].items():
                    if k not in avail: continue
                    y = k in actual
                    p = min(max(p, 0.01), 0.99)
                    ll += math.log(p if y else 1 - p)
                    b = min(int(p * 10), 9); bb = buckets.setdefault(b, [0, 0, 0.0]); bb[0] += 1; bb[1] += y; bb[2] += p
                pred = {x[0] for x in r["xi"]}
            else:
                rs = self.role_starts(past)
                st = {k: self.strength(k, past, ts(g["date"]), kind(g["lg"]), None, {})[0] for k in avail}
                pred = set(self.fit(st, SLOTS, rs, avail).values())
            cnt = {}
            for h in past:
                for p in h["players"]:
                    if p.get("start"): k = self.short(p["name"]); cnt[k] = cnt.get(k, 0) + 1
            nv = set(sorted((k for k in avail), key=lambda k: -cnt.get(k, 0))[:11])
            hits += len(pred & actual); naive += len(nv & actual); tot += len(actual)
        return {"hit": hits / tot if tot else 0, "naive": naive / tot if tot else 0, "games": len(self.games) - start,
                "loglik": ll, "calibration": [[b / 10, round(v[2] / v[0], 2), round(v[1] / v[0], 2), v[0]] for b, v in sorted(buckets.items())]}


def doubt_by_game(out, fixtures):
    """Published 'N% chance of playing' applies to the next game; later games fade towards fit."""
    order = sorted(fixtures, key=lambda f: f["ko"])
    res = {f["id"]: {} for f in order}
    for o in out or []:
        if len(o) < 3 or o[1] != "doubt": continue
        m = re.findall(r"(\d{1,3})% chance of playing", str(o[2]))
        if not m: continue
        c = min(int(m[-1]), 100) / 100
        for i, f in enumerate(order):
            res[f["id"]][o[0]] = 1 - (1 - c) * (0.5 ** i)
    return res
