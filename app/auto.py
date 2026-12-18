"""Keeps the app's facts up to date from ESPN's free feed, with no AI and no one in the loop.

  python3 -I auto.py results   finished games: result line, confirmed XI, accuracy record, new players
  python3 -I auto.py roll      drop finished games, add the next ones (always three), fixture list, table

Run order (see .github/workflows/daily.yml): results -> model.py -> projections.py -> roll -> model.py
-> projections.py -> opponents.py -> build. Anything Claude's research adds (team news, why, TV,
rumours, tickets) is kept; this only fills in what's missing and what ESPN knows for certain.
Works across seasons: fixtures and the table come from whatever ESPN lists now.
"""
import json, pathlib, re, sys, unicodedata, urllib.request, datetime as dt
from zoneinfo import ZoneInfo

D = pathlib.Path(__file__).parent
API = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
UK = ZoneInfo("Europe/London")
KEEP = 3
TEAM_NAMES = {"Hull": "Hull City", "Spurs": "Tottenham", "C Palace": "Crystal Palace"}
COMP = [(r"Premier League", "Premier League", "PL"), (r"Champions League", "Champions League", "UCL"),
        (r"Carabao|League Cup", "Carabao Cup", "Cup"), (r"FA Cup", "FA Cup", "FA Cup"), (r"Europa", "Europa League", "UEL")]
POS = {"G": "Goalkeeper", "GK": "Goalkeeper", "CD": "Centre-back", "CB": "Centre-back", "CD-L": "Centre-back", "CD-R": "Centre-back",
       "LB": "Left-back", "RB": "Right-back", "LWB": "Left-back / wing-back", "RWB": "Right-back / wing-back",
       "DM": "Defensive midfielder", "CM": "Midfielder", "M": "Midfielder", "LM": "Midfielder", "RM": "Midfielder",
       "AM": "Attacking midfielder (number 10)", "AM-L": "Winger", "AM-R": "Winger", "LW": "Winger", "RW": "Winger",
       "F": "Striker", "CF": "Striker", "CF-L": "Striker", "CF-R": "Striker", "ST": "Striker"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "lfc-tracker"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    return dt.datetime.fromisoformat(str(t).replace("Z", "+00:00"))


def uk_label(t, long=False):
    u = iso(t).astimezone(UK)
    tm = u.strftime("%-I:%M%p").lower().replace(":00", "")
    return u.strftime("%A %-d %B, ") + tm + " UK" if long else u.strftime("%a %-d %b, ") + tm


def comp_of(name):
    for rx, full, short in COMP:
        if re.search(rx, name or ""): return full, short
    return name or "", name or ""


def short_name(full, players, add_pos=None):
    """Map an ESPN full name to the app's short name; add new players (e.g. next season's signings)."""
    nf = norm(full)
    for k in players:
        if norm(k) in nf.split() or nf.endswith(" " + norm(k)) or norm(k) == nf: return k
    for k in players:
        if norm(k) in nf: return k
    k = full.split()[-1] if len(full.split()) > 1 else full
    if k in players: k = full
    if add_pos is not None:
        players[k] = {"n": "", "pos": POS.get(str(add_pos).upper(), "Midfielder"), "apps": 0, "g": 0, "pg": 0, "pa": 0, "xg": None, "st": [], "note": "New to the app: added automatically from the team sheet."}
    return k


def table_name(team):
    s = team.get("shortDisplayName") or team.get("displayName", "")
    return TEAM_NAMES.get(s, s)


def save(data):
    data["updated"] = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    data["updatedLabel"] = uk_label(data["updated"])
    (D / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))


def summary(f):
    e = f.get("espn") or {}
    return get(f"{API}{e.get('league') or 'all'}/summary?event={e['id']}") if e.get("id") else None


def state(s):
    return ((s or {}).get("header", {}).get("competitions", [{}])[0].get("status") or {}).get("type", {}).get("state")


def results(data):
    model = json.loads((D / "model.json").read_text()) if (D / "model.json").exists() else {}
    shown = {m["id"]: [r[0] for r in m.get("xi", [])] for m in model.get("fixtures", [])}
    rec = data.setdefault("record", [])
    changed = False
    for f in data["fixtures"]:
        try: s = summary(f)
        except Exception as ex: print("skip", f.get("id"), ex); continue
        if state(s) != "post": continue
        comp = s["header"]["competitions"][0]
        cs = {c["homeAway"]: c for c in comp["competitors"]}
        lfc = next(c for c in comp["competitors"] if c["team"]["id"] == "364")
        ros = next((r for r in s.get("rosters", []) if r["team"]["id"] == "364"), None)
        if not f.get("confirmed") and ros:
            st = [p for p in ros.get("roster", []) if p.get("starter")]
            if len(st) == 11:
                f["confirmed"] = [short_name(p["athlete"]["displayName"], data["players"], (p.get("position") or {}).get("abbreviation", "")) for p in st]
                changed = True
        if not f.get("result"):
            h, a = cs["home"], cs["away"]
            nm = lambda c: "Liverpool" if c is lfc else table_name(c["team"])
            score = f'{nm(h)} {h.get("score", "?")}–{a.get("score", "?")} {nm(a)}'
            goals = {"lfc": [], "opp": []}
            for k in s.get("keyEvents") or []:
                t = k.get("text") or ""
                if not ((k.get("type") or {}).get("type", "").startswith("goal") or t.startswith("Goal!") or t.startswith("Own Goal")): continue
                who = (k.get("participants") or [{}])[0].get("athlete", {}).get("displayName", "")
                mins = (k.get("clock") or {}).get("displayValue", "")
                side = "lfc" if (k.get("team") or {}).get("id") == "364" or "(Liverpool)" in t and "Own Goal" not in t else "opp"
                if who: goals[side].append(f"{short_name(who, data['players']) if side == 'lfc' else who.split()[-1]} {mins}".strip())
            txt = []
            if goals["lfc"]: txt.append("Liverpool: " + ", ".join(goals["lfc"]) + ".")
            if goals["opp"]: txt.append(f"{nm(cs['away'] if cs['home'] is lfc else cs['home'])}: " + ", ".join(goals["opp"]) + ".")
            f["result"] = {"score": score, "text": " ".join(txt) or "Full time."}
            changed = True
        if f.get("confirmed") and f["id"] in shown and not any(r.get("id") == f["id"] and r.get("date") == f.get("date") for r in rec) \
                and not any(str(r.get("match", "")).startswith(f.get("tab", "?")) and not r.get("id") for r in rec[-3:]):
            rec.append({"id": f["id"], "date": f.get("date"), "match": f.get("tab"), "right": len(set(shown[f["id"]]) & set(f["confirmed"])), "of": 11})
            changed = True
    return changed


def team_schedule():
    out = []
    for e in get(f"{API}all/teams/364/schedule?fixture=true").get("events", []):
        c = e["competitions"][0]
        if (c.get("status") or {}).get("type", {}).get("state") != "pre": continue
        out.append(e)
    return sorted(out, key=lambda e: e["date"])


def new_fixture(e, table, taken):
    c = e["competitions"][0]
    me = next(x for x in c["competitors"] if x["team"]["id"] == "364")
    them = next(x for x in c["competitors"] if x is not me)
    home = me["homeAway"] == "home"
    opp_short = table_name(them["team"])
    full, code = comp_of((e.get("league") or {}).get("name", ""))
    fid = re.sub(r"[^a-z0-9]+", "-", norm(opp_short)).strip("-") or "match"
    if fid in taken: fid += "-" + e["date"][:10]
    pos = next((i + 1 for i, r in enumerate(table) if r[0] == opp_short), None)
    venue = (c.get("venue") or {}).get("fullName") or ""
    ko = iso(e["date"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": fid, "tab": opp_short, "sub": f"{uk_label(ko)} · {code}",
            "meta": ["Home, Anfield" if home else f"Away, {venue or opp_short}", full, uk_label(ko, long=True)],
            "xi": [], "bench": [],
            "why": "No team news yet, so this pick comes from Iraola's selection patterns this season alone. It's updated as team news comes in.",
            "oppH": f"{opp_short} ({pos}{'th' if 10 <= pos % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(pos % 10, 'th')} in the league)" if pos else opp_short,
            "opp": ["Kick-off and venue from ESPN's fixture list; times can still change for TV"],
            "oppTable": opp_short if pos else "", "ko": ko, "comp": full, "opponent": opp_short, "home": home,
            "date": ko[:10], "espn": {"league": (e.get("league") or {}).get("slug") or "all", "id": e["id"]}, "unavailable": []}


def standings():
    d = get("https://site.api.espn.com/apis/v2/sports/soccer/eng.1/standings")
    rows = []
    for x in d["children"][0]["standings"]["entries"]:
        st = {s["name"]: s.get("value") for s in x["stats"]}
        rows.append([table_name(x["team"]), int(st.get("gamesPlayed") or 0), int(st.get("wins") or 0), int(st.get("ties") or 0),
                     int(st.get("losses") or 0), int(st.get("pointDifferential") or 0), int(st.get("points") or 0), int(st.get("rank") or 99)])
    rows.sort(key=lambda r: r[7])
    return [r[:7] for r in rows]


def roll(data):
    preds = {p["id"]: p for p in json.loads((D / "history" / "match_preds.json").read_text())} if (D / "history" / "match_preds.json").exists() else {}
    try:
        tbl = standings()
        if len(tbl) >= 18: data["table"] = tbl
    except Exception as ex: print("table skipped", ex)
    keep = []
    for f in data["fixtures"]:
        try: st = state(summary(f))
        except Exception: st = None
        stale = f.get("ko") and iso(f["ko"]) < now() - dt.timedelta(days=4)
        if (st == "post" and (f["id"] not in preds or "actual" in preds[f["id"]])) or stale:
            print("drop", f["id"]); continue
        keep.append(f)
    sched = team_schedule()
    have = {str((f.get("espn") or {}).get("id")) for f in keep}
    for e in sched:
        if len(keep) >= KEEP: break
        if e["id"] in have: continue
        nf = new_fixture(e, data.get("table", []), {f["id"] for f in keep})
        print("add", nf["id"], nf["ko"]); keep.append(nf)
    keep.sort(key=lambda f: f.get("ko", ""))
    data["fixtures"] = keep
    # fixture list for the Fixtures tab: next ~10 games, keeping researched TV and ticket notes
    old = {(r.get("opp"), r.get("date")): r for r in data.get("fixtureList", [])}
    fl = []
    for e in sched[:10]:
        c = e["competitions"][0]
        me = next(x for x in c["competitors"] if x["team"]["id"] == "364"); them = next(x for x in c["competitors"] if x is not me)
        u = iso(e["date"]).astimezone(UK)
        row = {"date": u.strftime("%a %-d %b"), "time": u.strftime("%-I:%M%p").lower().replace(":00", ""), "opp": table_name(them["team"]),
               "ha": "H" if me["homeAway"] == "home" else "A", "comp": comp_of((e.get("league") or {}).get("name", ""))[0], "tv": "", "tix": "watch",
               "tixText": "Check the club's ticket pages for sale dates"}
        prev = old.get((row["opp"], row["date"])) or next((r for (o, dd), r in old.items() if dd == row["date"]), None)
        if prev: row.update({k: prev[k] for k in ("tv", "tix", "tixText") if k in prev})
        fl.append(row)
    if fl: data["fixtureList"] = fl
    # every remaining fixture, for the calendar feed (fixtures.ics); kick-off times follow ESPN as games move
    cal = []
    for e in sched:
        c = e["competitions"][0]
        me = next(x for x in c["competitors"] if x["team"]["id"] == "364"); them = next(x for x in c["competitors"] if x is not me)
        cal.append({"id": str(e["id"]), "ko": iso(e["date"]).strftime("%Y-%m-%dT%H:%M:%SZ"), "opp": them["team"].get("displayName", ""),
                    "ha": "H" if me["homeAway"] == "home" else "A", "comp": comp_of((e.get("league") or {}).get("name", ""))[0],
                    "venue": (c.get("venue") or {}).get("fullName") or "", "tbc": bool(c.get("timeValid") is False or e.get("timeValid") is False)})
    if cal: data["calendar"] = cal
    # Premier League bookings and ban risk. Rules: 5 league yellows within the first 19 league games = 1-match ban,
    # 10 within the first 32 = 2 matches, 15 = 3 matches. Red cards (incl. two yellows in a game) are separate bans.
    try:
        played = next((r[1] for r in data.get("table") or [] if r and r[0] == "Liverpool"), None)
        ros = get(f"{API}eng.1/teams/364/roster").get("athletes") or []
        rows = []
        for a in ros:
            st = {x["name"]: x.get("value") for c in ((a.get("statistics") or {}).get("splits") or {}).get("categories") or [] for x in c.get("stats") or []}
            yc, rc = int(st.get("yellowCards") or 0), int(st.get("redCards") or 0)
            if not yc and not rc: continue
            risk = ""
            if isinstance(played, int):
                for lim, cut, ban in ((5, 19, 1), (10, 32, 2), (15, 38, 3)):
                    if yc == lim - 1 and played < cut:
                        risk = f"One more league booking before game {cut} means a {ban}-match ban"; break
            rows.append({"name": short_name(a.get("displayName", ""), data["players"]), "yc": yc, "rc": rc, "risk": risk})
        if ros: data["bookings"] = {"played": played, "players": sorted(rows, key=lambda r: (-bool(r["risk"]), -r["yc"], -r["rc"]))}
    except Exception as ex:
        print("bookings skipped", ex)
    return True


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    data = json.loads((D / "data.json").read_text())
    if mode == "results":
        if results(data): save(data); print("results updated")
        else: print("no finished games")
    elif mode == "roll":
        roll(data); save(data); print("fixtures", [f["id"] for f in data["fixtures"]])
    else:
        sys.exit("usage: auto.py results|roll")
