"""Academy & loans: how Liverpool's loaned-out players and young first-teamers are getting on.

Loans come from modules/transfers/transfers.json (loans_out that haven't ended). For each one we find the
loan club in ESPN's free data (trying the leagues below), read the player's season totals from the club's
squad list, and compare with a snapshot from about a week ago to show "this week". Young first-teamers
(21 and under) come from Liverpool's own squad list. Writes academy.json, which build.py merges in as
D.academy. Plain code, no AI.

Run: python3 -I academy.py
"""
import json, pathlib, re, subprocess, time, datetime as dt, unicodedata

D = pathlib.Path(__file__).parent
HIST = D / "history"; HIST.mkdir(exist_ok=True)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
LEAGUES = ["esp.1", "esp.2", "bel.1", "sco.1", "eng.2", "eng.3", "eng.4", "eng.5", "aut.1", "ned.1", "ger.1", "ger.2", "ita.1",
           "fra.1", "fra.2", "por.1", "fin.1", "usa.1", "eng.1"]
LEAGUE_NAMES = {"esp.1": "LaLiga", "esp.2": "LaLiga 2", "bel.1": "Belgian Pro League", "sco.1": "Scottish Premiership",
                "eng.2": "Championship", "eng.3": "League One", "eng.4": "League Two", "eng.5": "National League",
                "aut.1": "Austrian Bundesliga", "ned.1": "Eredivisie", "ger.1": "Bundesliga", "ger.2": "2. Bundesliga",
                "ita.1": "Serie A", "fra.1": "Ligue 1", "fra.2": "Ligue 2", "por.1": "Primeira Liga", "fin.1": "Veikkausliiga",
                "usa.1": "MLS", "eng.1": "Premier League"}
STATS = {"appearances": "apps", "subIns": "subs", "totalGoals": "goals", "goalAssists": "assists", "yellowCards": "yc",
         "redCards": "rc", "saves": "saves", "goalsConceded": "conceded", "cleanSheet": "cs", "shotsOnTarget": "sot"}


def get(url):
    raw = subprocess.run(["curl", "-s", "--compressed", "-m", "25", url], capture_output=True).stdout
    try: return json.loads(raw or b"{}")
    except ValueError: return {}


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z ]", " ", s.replace("&", " "))


def toks(s):
    return {w for w in norm(s).split() if w not in {"fc", "afc", "cf", "tsv", "sc", "city", "town", "club", "st", "the", "de", "united", "ud"}}


def stats_of(a):
    out = {}
    for c in ((a.get("statistics") or {}).get("splits") or {}).get("categories") or []:
        for x in c.get("stats") or []:
            if x.get("name") in STATS and isinstance(x.get("value"), (int, float)): out[STATS[x["name"]]] = int(x["value"])
    return out


def find_team(club, teams):
    want = toks(club)
    best = None
    for lg, tl in teams.items():
        for t in tl:
            have = toks(t["displayName"]) | toks(t.get("shortDisplayName", ""))
            if want and want <= have or have and have <= want and len(have) >= 1 and norm(t["displayName"]).strip() in norm(club):
                return lg, t
            if want & have and not best: best = (lg, t)
    return best


def main():
    now = dt.datetime.now(dt.timezone.utc)
    tf = D / "modules" / "transfers" / "transfers.json"
    T = json.loads(tf.read_text()) if tf.exists() else {}
    loans = [x for w in T.get("windows") or [] for x in w.get("loans_out") or [] if isinstance(x, dict) and x.get("player") and not x.get("ended")]
    teams = {}
    for lg in LEAGUES:
        d = get(f"{ESPN}{lg}/teams")
        teams[lg] = [x["team"] for x in (((d.get("sports") or [{}])[0].get("leagues") or [{}])[0].get("teams") or []) if "team" in x]
        time.sleep(0.15)
    snap_f = HIST / "academy_snap.json"
    snaps = json.loads(snap_f.read_text()) if snap_f.exists() else {}
    week_ago = (now - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    old = [d for d in snaps if d <= week_ago]
    base = snaps[max(old)] if old else {}  # "this week" only once there is a snapshot at least 7 days old
    rosters, out = {}, []
    for x in loans:
        row = {"player": x["player"], "pos": x.get("pos", ""), "club": x.get("club", ""), "found": False}
        hit = find_team(x.get("club", ""), teams)
        if hit:
            lg, t = hit
            key = f"{lg}/{t['id']}"
            if key not in rosters: rosters[key] = get(f"{ESPN}{lg}/teams/{t['id']}/roster").get("athletes") or []; time.sleep(0.15)
            nm = toks(x.get("espn_name") or x["player"])
            a = next((p for p in rosters[key] if nm and nm <= toks(p.get("displayName", "")) | toks(p.get("fullName", ""))), None)
            row.update({"club": t["displayName"], "league": LEAGUE_NAMES.get(lg, lg)})
            if a:
                st = stats_of(a)
                row.update({"found": True, "id": str(a.get("id", "")), **st})
                b = base.get(x["player"])
                if isinstance(b, list) and len(b) == 3:
                    row["week"] = [max(0, st.get("apps", 0) - b[0]), max(0, st.get("goals", 0) - b[1]), max(0, st.get("assists", 0) - b[2])]
        out.append(row)
    # young first-teamers (21 and under) from Liverpool's own squad
    young = []
    for a in get(f"{ESPN}eng.1/teams/364/roster").get("athletes") or []:
        age = a.get("age")
        if isinstance(age, int) and age <= 21:
            st = stats_of(a)
            young.append({"player": a.get("displayName", ""), "age": age, "pos": (a.get("position") or {}).get("displayName", ""), "apps": 0, "goals": 0, "assists": 0, **st})
    young.sort(key=lambda y: (-y.get("apps", 0), y["age"]))
    today = now.strftime("%Y-%m-%d")
    snaps[today] = {r["player"]: [r.get("apps", 0), r.get("goals", 0), r.get("assists", 0)] for r in out if r["found"]}
    snaps = {k: v for k, v in snaps.items() if k >= (now - dt.timedelta(days=40)).strftime("%Y-%m-%d")}
    snap_f.write_text(json.dumps(snaps, ensure_ascii=False, indent=0))
    res = {"updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "loans": out, "young": young}
    (D / "academy.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
    for r in out: print(r["player"], "|", r["club"], r.get("league", "?"), "| found" if r["found"] else "| NOT FOUND", r.get("apps"), r.get("goals"), r.get("assists"))
    print(len(young), "young first-teamers:", [(y["player"], y["age"], y.get("apps")) for y in young])


if __name__ == "__main__":
    main()
