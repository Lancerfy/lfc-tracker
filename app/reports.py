"""Match reports: one card per finished Liverpool game this season, from ESPN's free match data.

For each game: score, venue, goals (with assists), cards, Liverpool's substitutions, the main team stats
side by side, and ESPN's recap headline with a link. Finished games never change, so each one is fetched
once and kept in history/reports.json. Writes reports.json, which build.py merges in as D.reports.
Ratings, xG and our prediction are joined in the page from data that already exists. Plain code, no AI.

Run: python3 -I reports.py   (after model.py, which writes history/games.json)
"""
import json, pathlib, re, subprocess, time, datetime as dt

D = pathlib.Path(__file__).parent
HIST = D / "history"; HIST.mkdir(exist_ok=True)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
STATS = [("possessionPct", "Possession %"), ("totalShots", "Shots"), ("shotsOnTarget", "On target"), ("wonCorners", "Corners"),
         ("accuratePasses", "Passes completed"), ("totalTackles", "Tackles"), ("interceptions", "Interceptions"),
         ("saves", "Saves"), ("foulsCommitted", "Fouls"), ("offsides", "Offsides")]
KINDS = {"yellow-card": "yc", "red-card": "rc", "substitution": "sub"}


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", url], capture_output=True).stdout
    return json.loads(raw or b"{}")


def comp_name(c):
    c = re.sub(r"^\d{4}([-/]\d{2,4})?\s+", "", str(c or ""))
    return re.sub(r"\b(English|Barclays|Emirates)\s+", "", c).strip()


def clean(t, n=140):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", " ", str(t or ""))).strip()[:n]


def one_game(eid, lg):
    s = get(f"{ESPN}{lg}/summary?event={eid}")
    comp = ((s.get("header") or {}).get("competitions") or [{}])[0]
    if ((comp.get("status") or {}).get("type") or {}).get("state") != "post": return None
    cs = comp.get("competitors") or []
    me = next((c for c in cs if "Liverpool" in (c.get("team") or {}).get("displayName", "")), None)
    them = next((c for c in cs if c is not me), None)
    if not me or not them: return None
    lid = str((me.get("team") or {}).get("id", ""))
    ev = []
    for e in s.get("keyEvents") or []:
        ty = str((e.get("type") or {}).get("type") or "").lower()
        if "shootout" in ty: continue
        if e.get("scoringPlay"): k = "og" if "own" in ty else "pen" if "penalty" in ty else "goal"
        else: k = KINDS.get(ty)
        if not k or (k in ("goal", "pen") and not ty.startswith(("goal", "penalty"))): continue
        side = "L" if str((e.get("team") or {}).get("id", "")) == lid else "O"
        if k == "sub" and side == "O": continue
        names = [clean(((p.get("athlete") or {}).get("displayName")), 40) for p in e.get("participants") or []]
        if not names: continue
        # ESPN files an own goal under the team it counts for, so no flip is needed
        ev.append([clean((e.get("clock") or {}).get("displayValue"), 8), k, side, names[0], names[1] if len(names) > 1 and k != "og" else ""])
    st = {}
    for t in (s.get("boxscore") or {}).get("teams") or []:
        side = "L" if str((t.get("team") or {}).get("id", "")) == lid else "O"
        for x in t.get("statistics") or []:
            if x.get("name") in dict(STATS):
                try: v = float(x.get("displayValue"))
                except (TypeError, ValueError): continue
                st.setdefault(x["name"], [None, None])[0 if side == "L" else 1] = v
    st = {k: v for k, v in st.items() if None not in v}
    art = s.get("article") or {}
    pens = [me.get("shootoutScore"), them.get("shootoutScore")]
    return {"id": eid, "date": str(comp.get("date") or "")[:10], "ko": str(comp.get("date") or ""),
            "opp": clean((them.get("team") or {}).get("displayName"), 50), "ha": "H" if me.get("homeAway") == "home" else "A",
            "gf": int(me.get("score") or 0), "ga": int(them.get("score") or 0),
            "pens": [int(p) for p in pens] if all(isinstance(p, (int, float)) for p in pens) else None,
            "comp": clean(comp_name(((s.get("header") or {}).get("league") or {}).get("name", "")), 40),
            "venue": clean(((s.get("gameInfo") or {}).get("venue") or {}).get("fullName"), 60),
            "head": clean(art.get("headline"), 140) if art.get("type") == "Recap" else "",
            "ev": ev, "st": st}


def main():
    games = json.loads((HIST / "games.json").read_text()) if (HIST / "games.json").exists() else {}
    cache_f = HIST / "reports.json"
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    now = dt.datetime.now(dt.timezone.utc)
    season_start = f"{now.year if now.month >= 7 else now.year - 1}-07-01"
    for eid, g in games.items():
        if eid in cache or str(g.get("date", "")) < season_start or not re.fullmatch(r"\d{1,12}", eid): continue
        try:
            r = one_game(eid, g.get("lg", "all"))
        except Exception as ex:
            print("skip", eid, ex); continue
        if r: cache[eid] = r; time.sleep(0.3)
    cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
    rows = sorted((dict(g) for g in cache.values() if g["date"] >= season_start), key=lambda g: g["ko"], reverse=True)
    # Join how our predictions did (these can arrive after the game was first cached, so never cached)
    data = json.loads((D / "data.json").read_text())
    mp = json.loads((HIST / "match_preds.json").read_text()) if (HIST / "match_preds.json").exists() else []
    for g in rows:
        p = next((x for x in mp if str((x.get("espn") or {}).get("id")) == g["id"] and x.get("actual")), None)
        if p: g["pred"] = {k: p[k] for k in ("win", "draw", "loss", "score", "right", "exact") if k in p}
        r = next((x for x in data.get("record") or [] if x.get("date") == g["date"] and isinstance(x.get("right"), int)), None)
        if r: g["xi"] = [r["right"], int(r.get("of") or 11)]
    out = {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "labels": STATS, "games": rows}
    (D / "reports.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(len(rows), "match reports")
    for g in rows[:3]: print(" ", g["date"], g["opp"], g["gf"], g["ga"], len(g["ev"]), "events", g["head"][:60])


if __name__ == "__main__":
    main()
