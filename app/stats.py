"""Season stats for the Stats tab, rebuilt after every game in plain code (no AI, nobody in the loop).

From ESPN's free match data (every finished game, all competitions):
  * expected goals for and against in each game (ESPN/Opta; each keeper's "expected goals conceded" is the
    other side's xG), written to data.json "xg" for the bar chart and the five-game form line;
  * team match stats (possession, shots, passes, tackles...) averaged over the season and the last five games;
  * each player's appearances, goals and assists (all competitions, and league only), into data.json "players".
From the Premier League's Fantasy data (Opta, updated after every league game): each player's league xG,
xA and minutes. Writes stats.json, which build.py merges in as D.season (headline figures, style, chance makers).

Finished games never change, so each one is fetched once and kept in history/stats.json (a game whose xG
ESPN hadn't published yet is fetched again for 3 days). Anything that fails keeps the last good numbers.
Run: python3 -I stats.py   (after model.py, which writes history/games.json)
"""
import json, math, pathlib, re, subprocess, time, unicodedata, datetime as dt

D = pathlib.Path(__file__).parent
HIST = D / "history"; HIST.mkdir(exist_ok=True)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
FPL = "https://fantasy.premierleague.com/api/bootstrap-static/"
LFC = "364"
TEAM_STATS = ("possessionPct", "totalShots", "shotsOnTarget", "accuratePasses", "totalPasses", "totalCrosses", "accurateCrosses",
              "totalLongBalls", "totalTackles", "effectiveTackles", "interceptions", "foulsCommitted", "wonCorners", "saves", "offsides")
SHORT = {"Manchester United": "Man Utd", "Manchester City": "Man City", "Nottingham Forest": "Forest", "Tottenham Hotspur": "Spurs",
         "AFC Bournemouth": "Bournemouth", "Brighton & Hove Albion": "Brighton", "Crystal Palace": "Palace", "Atlético Madrid": "Atlético",
         "Atletico Madrid": "Atlético", "LASK Linz": "LASK", "Fenerbahce": "Fenerbahçe", "FC Porto": "Porto", "Wolverhampton Wanderers": "Wolves",
         "West Ham United": "West Ham", "Sheffield United": "Sheff Utd", "Paris Saint-Germain": "PSG", "Bayern Munich": "Bayern",
         "Borussia Dortmund": "Dortmund", "Internazionale": "Inter", "Real Madrid": "Real Madrid", "Queens Park Rangers": "QPR"}


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", "-A", "lfc-tracker", url], capture_output=True).stdout
    return json.loads(raw or b"{}")


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()


def clean(t, n=60):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", " ", str(t if t is not None else ""))).strip()[:n]


def num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def short_team(full):
    full = clean(full, 50)
    if full in SHORT: return SHORT[full]
    s = re.sub(r"^(AFC|FC|CF|SC|AC)\s+|\s+(FC|AFC|CF)$", "", full)
    s = re.sub(r"\s+(United|City|Town|Hotspur|Albion|Wanderers|Rovers|Athletic)$", "", s)
    return s[:12] or full[:12]


def comp_code(name):
    n = str(name or "")
    for rx, code in ((r"Premier League", "PL"), (r"Champions League", "UCL"), (r"Carabao|League Cup|EFL Cup", "EFL"),
                     (r"FA Cup", "FAC"), (r"Europa League", "UEL"), (r"Conference League", "UECL"), (r"Community Shield", "CS")):
        if re.search(rx, n): return code
    return "Other"


def one_game(eid, lg):
    """Everything the Stats tab needs from one finished game, or None if it isn't finished."""
    s = get(f"{ESPN}{lg}/summary?event={eid}")
    comp = ((s.get("header") or {}).get("competitions") or [{}])[0]
    if ((comp.get("status") or {}).get("type") or {}).get("state") != "post": return None
    cs = comp.get("competitors") or []
    me = next((c for c in cs if str((c.get("team") or {}).get("id")) == LFC), None)
    them = next((c for c in cs if c is not me), None)
    if not me or not them: return None
    side = lambda tid: 0 if str(tid) == LFC else 1
    # xG: each keeper's "expected goals conceded" is the other team's xG
    xg = [None, None]
    for t in s.get("leaders") or []:
        i = side((t.get("team") or {}).get("id"))
        for c in t.get("leaders") or []:
            if c.get("name") != "saves": continue
            for l in c.get("leaders") or []:
                v = next((num(x.get("value")) for x in l.get("statistics") or [] if x.get("name") == "expectedGoalsConceded"), None)
                if v is not None and 0 <= v < 15: xg[1 - i] = round(v, 2)
    team = {}
    for t in (s.get("boxscore") or {}).get("teams") or []:
        i = side((t.get("team") or {}).get("id"))
        for x in t.get("statistics") or []:
            if x.get("name") in TEAM_STATS:
                v = num(x.get("displayValue"))
                if v is not None: team.setdefault(x["name"], [None, None])[i] = v
    team = {k: v for k, v in team.items() if None not in v}
    pl = {}
    ros = next((r for r in s.get("rosters") or [] if str((r.get("team") or {}).get("id")) == LFC), None)
    for p in (ros or {}).get("roster") or []:
        st = {x.get("name"): num(x.get("value")) or 0 for x in p.get("stats") or []}
        played = bool(p.get("starter") or p.get("subbedIn") or st.get("appearances"))
        if not played: continue
        nm = clean((p.get("athlete") or {}).get("displayName"), 50)
        if nm: pl[nm] = [1 if p.get("starter") else 0, int(st.get("totalGoals", 0)), int(st.get("goalAssists", 0)),
                         int(st.get("totalShots", 0)), int(st.get("shotsOnTarget", 0))]
    league = ((s.get("header") or {}).get("league") or {}).get("name", "")
    return {"id": eid, "lg": lg, "ko": clean(comp.get("date"), 25), "date": clean(comp.get("date"), 10), "code": comp_code(league),
            "opp": clean((them.get("team") or {}).get("displayName"), 50), "ha": "H" if me.get("homeAway") == "home" else "A",
            "gf": int(num(me.get("score")) or 0), "ga": int(num(them.get("score")) or 0), "xg": xg, "team": team, "pl": pl}


def label(date):
    t = dt.date.fromisoformat(date)
    return f"{t.day} {t.strftime('%b')}"


def poisson_points(a, b):
    """Expected league points from a game's xG for (a) and against (b), scores 0-10 each."""
    pa = [math.exp(-a) * a ** k / math.factorial(k) for k in range(11)]
    pb = [math.exp(-b) * b ** k / math.factorial(k) for k in range(11)]
    win = sum(pa[i] * pb[j] for i in range(11) for j in range(11) if i > j)
    draw = sum(pa[i] * pb[i] for i in range(11))
    return 3 * win + draw


def fpl_players():
    """League xG, xA, minutes, goals and assists per Liverpool player from the Premier League's Fantasy data."""
    try:
        f = get(FPL)
    except Exception as ex:
        print("FPL skipped:", ex); return None
    team = next((t.get("id") for t in f.get("teams") or [] if isinstance(t, dict) and t.get("name") == "Liverpool"), None)
    if team is None: return None
    out = []
    for p in f.get("elements") or []:
        if not isinstance(p, dict) or p.get("team") != team: continue
        xg, xa, mins = num(p.get("expected_goals")), num(p.get("expected_assists")), num(p.get("minutes"))
        if xg is None or xa is None or mins is None: continue
        out.append({"name": clean(f"{p.get('first_name', '')} {p.get('second_name', '')}", 60), "web": clean(p.get("web_name"), 30),
                    "xg": round(xg, 2), "xa": round(xa, 2), "min": int(mins)})
    return out


def match_name(full, web, players):
    """The app's short name for a player, or None if the app doesn't list them."""
    nf = norm(full).split()
    for k in players:
        nk = norm(k)
        if nk == norm(web) or nk == " ".join(nf) or (nk in nf) or (len(nk.split()) > 1 and nk in " ".join(nf)): return k
    return None


def main():
    data = json.loads((D / "data.json").read_text())
    games = json.loads((HIST / "games.json").read_text()) if (HIST / "games.json").exists() else {}
    cache_f = HIST / "stats.json"
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    now = dt.datetime.now(dt.timezone.utc)
    season_start = f"{now.year if now.month >= 7 else now.year - 1}-07-01"
    recent = (now - dt.timedelta(days=3)).strftime("%Y-%m-%d")
    for eid, g in games.items():
        if not re.fullmatch(r"\d{1,12}", eid) or str(g.get("date", "")) < season_start: continue
        c = cache.get(eid)
        if c and (None not in c["xg"] or c["date"] < recent): continue
        try:
            r = one_game(eid, re.sub(r"[^a-z0-9._]", "", str(g.get("lg") or "all")) or "all")
        except Exception as ex:
            print("skip", eid, ex); continue
        if r: cache[eid] = r; time.sleep(0.3)
    cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
    G = sorted((g for g in cache.values() if g["date"] >= season_start), key=lambda g: g["ko"])
    if not G:
        print("no finished games yet this season"); return

    # xG chart rows. Where ESPN has no keeper figure (a keeper with no saves isn't listed), keep the researched number.
    old = {(r[0], r[2]): r for r in data.get("xg") or [] if isinstance(r, list) and len(r) >= 6}
    rows, missing = [], 0
    for g in G:
        lab = label(g["date"]); o = old.get((lab, g["ha"]))
        x = [v if v is not None else (num(o[3 + i]) if o else None) for i, v in enumerate(g["xg"])]
        if None in x: missing += 1; continue
        rows.append([lab, short_team(g["opp"]), g["ha"], x[0], x[1], g["code"], f"{g['gf']}-{g['ga']}"])
        g["x"] = x
    data["xg"] = rows

    # Player appearances, goals and assists (all competitions; league goals and assists)
    P = data.get("players") or {}
    tot = {}
    for g in G:
        for nm, (st, gl, a, sh, sot) in g["pl"].items():
            k = match_name(nm, "", P)
            if not k: continue
            t = tot.setdefault(k, {"apps": 0, "starts": 0, "g": 0, "a": 0, "pg": 0, "pa": 0, "sh": 0})
            t["apps"] += 1; t["starts"] += st; t["g"] += gl; t["a"] += a; t["sh"] += sh
            if g["code"] == "PL": t["pg"] += gl; t["pa"] += a
    for k, p in P.items():
        t = tot.get(k) or {"apps": 0, "starts": 0, "g": 0, "a": 0, "pg": 0, "pa": 0, "sh": 0}
        p.update({"apps": t["apps"], "starts": t["starts"], "g": t["g"], "a": t["a"], "pg": t["pg"], "pa": t["pa"], "sh": t["sh"]})
    fpl = fpl_players()
    makers = []
    if fpl is not None:
        for k in P: P[k].update({"xg": None, "xa": None, "min": None})
        for f in fpl:
            k = match_name(f["name"], f["web"], P)
            if k: P[k].update({"xg": f["xg"], "xa": f["xa"], "min": f["min"]})
            if f["min"] >= 90 and (f["xg"] + f["xa"]) > 0:
                makers.append([k or f["web"], f["xg"], f["xa"], f["min"]])
        makers = sorted(makers, key=lambda m: -(m[1] + m[2]))[:12]
    else:
        old_s = json.loads((D / "stats.json").read_text()) if (D / "stats.json").exists() else {}
        makers = old_s.get("makers") or []
    data["players"] = P

    # Headline figures
    L = [g for g in G if g["code"] == "PL"]
    Lx = [g for g in L if "x" in g]
    lg = {"played": len(L), "gf": sum(g["gf"] for g in L), "ga": sum(g["ga"] for g in L), "xgGames": len(Lx),
          "xgf": round(sum(g["x"][0] for g in Lx), 2), "xga": round(sum(g["x"][1] for g in Lx), 2),
          "xpts": round(sum(poisson_points(*g["x"]) for g in Lx), 1),
          "pts": sum(3 if g["gf"] > g["ga"] else 1 if g["gf"] == g["ga"] else 0 for g in Lx)}
    lg["gfx"] = sum(g["gf"] for g in Lx)
    last5 = G[-5:]
    res = lambda g: "W" if g["gf"] > g["ga"] else "D" if g["gf"] == g["ga"] else "L"
    form = [[label(g["date"]), short_team(g["opp"]), g["ha"], g["code"], res(g), f"{g['gf']}-{g['ga']}"] for g in last5]

    # How they play: season v last five, per game (all competitions)
    def avg(gs, f):
        v = [f(g) for g in gs]; v = [x for x in v if x is not None]
        return round(sum(v) / len(v), 1) if v else None
    T = lambda k, i=0: (lambda g: (g["team"].get(k) or [None, None])[i])
    ratio = lambda a, b: (lambda g: (100 * g["team"][a][0] / g["team"][b][0]) if g["team"].get(a) and g["team"].get(b) and g["team"][b][0] else None)
    ppda = lambda g: (g["team"]["totalPasses"][1] / sum(g["team"][k][0] for k in ("totalTackles", "interceptions", "foulsCommitted"))
                      if all(g["team"].get(k) for k in ("totalPasses", "totalTackles", "interceptions", "foulsCommitted"))
                      and sum(g["team"][k][0] for k in ("totalTackles", "interceptions", "foulsCommitted")) else None)
    xgs = lambda i: (lambda g: g["x"][i] if "x" in g else None)
    defs = [("Possession %", T("possessionPct"), 0), ("Shots", T("totalShots"), 0), ("Shots on target", T("shotsOnTarget"), 0),
            ("xG", xgs(0), 0), ("xG against", xgs(1), 1), ("Shots faced", T("totalShots", 1), 1),
            ("Passes completed", T("accuratePasses"), 0), ("Pass accuracy %", ratio("accuratePasses", "totalPasses"), 0),
            ("Crosses", T("totalCrosses"), 0), ("Long balls", T("totalLongBalls"), 0), ("Corners won", T("wonCorners"), 0),
            ("Tackles", T("totalTackles"), 0), ("Interceptions", T("interceptions"), 0),
            ("Opponent passes per defensive action (lower = harder press)", ppda, 1), ("Fouls", T("foulsCommitted"), 1)]
    style = []
    for name, f, low in defs:
        a, b = avg(G, f), avg(last5, f)
        if a is not None and b is not None: style.append([name, a, b, low])
    if missing: print(missing, "games without xG yet")
    out = {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "games": len(G), "noXg": missing, "league": lg, "last5": form,
           "style": style, "makers": makers, "fpl": fpl is not None}
    (D / "stats.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    (D / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print(len(G), "games;", len(rows), "with xG; league", lg)
    print("latest:", rows[-1] if rows else None)


if __name__ == "__main__":
    main()
