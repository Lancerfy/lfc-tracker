"""Player ratings history: the app's own rating for every Liverpool player in every game this season.

Uses the same formula as the live ratings on the Line-ups tab (goals, assists, shots, fouls, cards,
saves and goals conceded, plus the result), worked out from ESPN's free match stats.
Finished games never change, so each one is fetched once and kept in history/ratings.json.
Writes ratings.json, which build.py merges in as D.ratings. Plain code, no AI.

Run: python3 -I ratings.py
"""
import json, math, pathlib, subprocess, time, datetime as dt, unicodedata, re

D = pathlib.Path(__file__).parent
HIST = D / "history"; HIST.mkdir(exist_ok=True)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", url], capture_output=True).stdout
    return json.loads(raw or b"{}")


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()


def row_of(ab):
    ab = str(ab or "").upper()
    if ab in ("G", "GK"): return "GK"
    if re.match(r"^(LB|RB|LWB|RWB|CB|CD|SW)", ab): return "DEF"
    return "OTHER"


def rating(st, row, lead):
    """Same sums as rating() in template.html, so the history matches what the app showed live."""
    v = lambda k: float(st.get(k) or 0)
    r = (6 + v("totalGoals") + .7 * v("goalAssists") + .15 * v("shotsOnTarget") + .05 * (v("totalShots") - v("shotsOnTarget"))
         + .1 * v("foulsSuffered") - .1 * v("foulsCommitted") - .05 * v("offsides") - .3 * v("yellowCards") - 1.5 * v("redCards") - v("ownGoals"))
    if row == "GK": r += .25 * v("saves") - .3 * v("goalsConceded")
    elif row == "DEF": r -= .15 * v("goalsConceded")
    r += .3 if lead > 0 else -.3 if lead < 0 else 0
    # round half up to one decimal, like Math.round(r*10)/10 in the page
    return max(3.0, min(10.0, math.floor(r * 10 + 0.5) / 10))


def comp_name(c):
    c = re.sub(r"^\d{4}([-/]\d{2,4})?\s+", "", str(c or ""))
    return re.sub(r"\b(English|Barclays|Emirates)\s+", "", c).strip()


def one_game(eid, lg):
    s = get(f"{ESPN}{lg}/summary?event={eid}")
    comp = ((s.get("header") or {}).get("competitions") or [{}])[0]
    if ((comp.get("status") or {}).get("type") or {}).get("state") != "post": return None
    cs = comp.get("competitors") or []
    me = next((c for c in cs if "Liverpool" in (c.get("team") or {}).get("displayName", "")), None)
    them = next((c for c in cs if c is not me), None)
    T = next((t for t in s.get("rosters", []) if "Liverpool" in t["team"]["displayName"]), None)
    if not me or not them or not T: return None
    gf, ga = int(me.get("score") or 0), int(them.get("score") or 0)
    ps = {}
    for p in T.get("roster", []):
        st = {x["name"]: x.get("value") for x in p.get("stats", []) if x.get("name")}
        played = bool(p.get("starter")) or p.get("subbedIn") is True or float(st.get("subIns") or 0) > 0
        if not played: continue
        full = (p.get("athlete") or {}).get("displayName", "")
        ps[full] = {"r": rating(st, row_of((p.get("position") or {}).get("abbreviation")), gf - ga),
                    "s": 1 if p.get("starter") else 0, "g": int(float(st.get("totalGoals") or 0)), "a": int(float(st.get("goalAssists") or 0))}
    return {"date": str(comp.get("date") or "")[:10], "opp": (them.get("team") or {}).get("displayName", ""),
            "ha": "H" if me.get("homeAway") == "home" else "A", "gf": gf, "ga": ga,
            "comp": comp_name(((s.get("header") or {}).get("league") or {}).get("name", "")), "players": ps}


def main():
    data = json.loads((D / "data.json").read_text())
    games = json.loads((HIST / "games.json").read_text()) if (HIST / "games.json").exists() else {}
    cache_f = HIST / "ratings.json"
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    now = dt.datetime.now(dt.timezone.utc)
    season_start = f"{now.year if now.month >= 7 else now.year - 1}-07-01"
    for eid, g in games.items():
        if eid in cache or str(g.get("date", "")) < season_start: continue
        try:
            r = one_game(eid, g.get("lg", "all"))
        except Exception as ex:
            print("skip", eid, ex); continue
        if r: cache[eid] = r; time.sleep(0.3)
    cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=0))

    # Short names as the rest of the app uses them (data.json players), else the surname
    keys = list(data.get("players", {}).keys())
    def short(full):
        nf = norm(full)
        for k in keys:
            if norm(k) in nf: return k
        return str(full).split(" ")[-1]

    rows = sorted((g for g in cache.values() if g["date"] >= season_start), key=lambda g: g["date"])
    gl = [{"date": g["date"], "opp": g["opp"], "ha": g["ha"], "gf": g["gf"], "ga": g["ga"], "comp": g["comp"]} for g in rows]
    pl = {}
    for i, g in enumerate(rows):
        for full, p in g["players"].items():
            n = short(full)
            pl.setdefault(n, []).append([i, p["r"], p["s"], p["g"], p["a"]])
    out = {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "games": gl,
           "players": {n: v for n, v in sorted(pl.items(), key=lambda kv: -sum(x[1] for x in kv[1]) / len(kv[1]))}}
    (D / "ratings.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(len(gl), "games,", len(pl), "players")
    for n, v in list(out["players"].items())[:8]:
        print(f"  {n}: {sum(x[1] for x in v) / len(v):.2f} over {len(v)}")


if __name__ == "__main__":
    main()
