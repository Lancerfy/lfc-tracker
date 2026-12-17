"""Opponent likely XIs plus set-piece and substitution patterns, from ESPN's free feed.

For each fixture in data.json this reads the match summary, takes both teams' last five games,
and works out:
  - the opponent's likely XI: their latest team sheet, with anyone taken off injured or sent off
    (or listed out in the opponents research module) swapped for the most-used player in that line;
  - set-piece goals scored and conceded (corners, free kicks, penalties, throw-ins) for both teams;
  - substitution habits: first change, average changes, and the most common swap.
Writes oppauto.json, which build.py merges in as D.oppAuto. Plain code, no AI.
"""
import json, pathlib, re, urllib.request, datetime, unicodedata

D = pathlib.Path(__file__).parent
API = "https://site.api.espn.com/apis/site/v2/sports/soccer/{}/summary?event={}"
_cache = {}

def get(league, eid):
    k = (league, str(eid))
    if k not in _cache:
        req = urllib.request.Request(API.format(league, eid), headers={"User-Agent": "lfc-tracker"})
        with urllib.request.urlopen(req, timeout=20) as r:
            _cache[k] = json.load(r)
    return _cache[k]

def norm(s):
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()

SP = [("Penalty", re.compile(r"penalty", re.I)),
      ("Corner", re.compile(r"corner\b(?! of)", re.I)),
      ("Free kick", re.compile(r"free kick|set piece", re.I)),
      ("Throw-in", re.compile(r"throw.?in", re.I))]

def sp_kind(text):
    t = re.sub(r"(bottom|top) (left|right) corner", "", text, flags=re.I)
    for name, rx in SP:
        if rx.search(t): return name
    return None

def clock(k):
    try: return int(float((k.get("clock") or {}).get("value") or 0) // 60)
    except (TypeError, ValueError): return None

def game(eid, team_id):
    s = get("all", eid)
    comp = s["header"]["competitions"][0]
    if (comp.get("status") or {}).get("type", {}).get("state") != "post": return None
    cs = comp["competitors"]
    me = next(c for c in cs if c["team"]["id"] == team_id)
    them = next(c for c in cs if c is not me)
    my_name = me["team"]["displayName"]
    ros = next((r for r in s.get("rosters", []) if r["team"]["id"] == team_id), None)
    if not ros: return None
    starters = [p for p in ros.get("roster", []) if p.get("starter")]
    if len(starters) < 11: return None
    ke = s.get("keyEvents") or []
    goals_for, goals_against, subs, injured, red = [], [], [], set(), set()
    for k in ke:
        typ = (k.get("type") or {}).get("type", ""); txt = k.get("text") or ""
        if typ.startswith("goal") or txt.startswith("Goal!") or txt.startswith("Own Goal"):
            scorer_team = (k.get("team") or {}).get("displayName", "")
            kind = sp_kind(txt)
            if "own goal" in txt.lower():  # own goal: the team named in brackets conceded it
                (goals_against if f"({my_name})" in txt else goals_for).append(kind)
            elif scorer_team == my_name or f"({my_name})" in txt: goals_for.append(kind)
            else: goals_against.append(kind)
        elif typ == "substitution" and txt.startswith(f"Substitution, {my_name}."):
            m = re.search(r"\. (.+?) replaces (.+?)(?: because of an injury)?\.?$", txt)
            if m: subs.append((clock(k), m.group(1), m.group(2)))
            if "because of an injury" in txt and m: injured.add(m.group(2))
        elif "red" in typ.lower() and f"({my_name})" in txt:
            red.add(re.sub(r" \(.*", "", txt.split(". ", 1)[-1]))
    xi = [{"name": p["athlete"]["displayName"], "pos": (p.get("position") or {}).get("abbreviation", ""),
           "fp": int(p.get("formationPlace") or 0)} for p in starters]
    return {"id": eid, "date": comp.get("date", "")[:10], "opp": them["team"]["displayName"],
            "ha": me.get("homeAway", ""), "score": f'{me.get("score","?")}-{them.get("score","?")}',
            "formation": ros.get("formation") or "", "xi": xi, "gf": goals_for, "ga": goals_against,
            "subs": subs, "injured": sorted(injured), "red": sorted(red),
            "used": sorted({p["athlete"]["displayName"] for p in ros["roster"] if p.get("starter") or p.get("subbedIn")})}

def row(pos):
    a = str(pos).upper()
    if a in ("G", "GK"): return "GK"
    if re.match(r"(LB|RB|LWB|RWB|CB|CD|SW)", a): return "DEF"
    if re.match(r"(F|CF|LF|RF|ST|SS|LW|RW)", a): return "FWD"
    return "MID"

def patterns(games):
    n = len(games)
    sp_for = [k for g in games for k in g["gf"] if k]; sp_ag = [k for g in games for k in g["ga"] if k]
    gf = sum(len(g["gf"]) for g in games); ga = sum(len(g["ga"]) for g in games)
    firsts = [min(m for m, _, _ in g["subs"] if m is not None) for g in games if any(m is not None for m, _, _ in g["subs"])]
    nsubs = [len(g["subs"]) for g in games]
    pairs = {}
    for g in games:
        for _, on, off in g["subs"]:
            pairs[(off, on)] = pairs.get((off, on), 0) + 1
    off_count = {}
    for g in games:
        for _, _, off in g["subs"]: off_count[off] = off_count.get(off, 0) + 1
    top_pair = max(pairs.items(), key=lambda x: x[1]) if pairs else None
    def by_kind(lst):
        out = {}
        for k in lst: out[k] = out.get(k, 0) + 1
        return [[k, v] for k, v in sorted(out.items(), key=lambda x: -x[1])]
    return {"games": n, "goalsFor": gf, "goalsAgainst": ga,
            "spFor": len(sp_for), "spAgainst": len(sp_ag), "spForKinds": by_kind(sp_for), "spAgainstKinds": by_kind(sp_ag),
            "firstSub": round(sum(firsts) / len(firsts)) if firsts else None,
            "subsPerGame": round(sum(nsubs) / n, 1) if n else None,
            "mostOff": [[k, v] for k, v in sorted(off_count.items(), key=lambda x: -x[1])[:2] if v >= 2],
            "topSwap": [top_pair[0][0], top_pair[0][1], top_pair[1]] if top_pair and top_pair[1] >= 2 else None}

def likely_xi(games, out_names):
    latest = games[-1]
    W = [1.0, .8, .6, .45, .35]
    share = {}
    for i, g in enumerate(reversed(games)):
        for p in g["xi"]:
            share.setdefault(p["name"], [0.0, p["pos"]])[0] += W[i] if i < len(W) else .3
    total = sum(W[:len(games)])
    outs = {norm(n) for n in out_names}
    def is_out(name):
        nn = norm(name)
        return any(o and (o == nn or o in nn.split() or nn.endswith(" " + o)) for o in outs)
    drop = set(latest["injured"]) | set(latest["red"])
    xi, swaps = [], []
    taken = {p["name"] for p in latest["xi"]}
    for p in latest["xi"]:
        name, why = p["name"], None
        if name in drop or is_out(name):
            why = "injured last game" if name in latest["injured"] else "sent off" if name in latest["red"] else "listed out"
            cands = sorted(((v[0], n) for n, v in share.items() if n not in taken and row(v[1]) == row(p["pos"]) and not is_out(n)), reverse=True)
            if cands:
                swaps.append([name, cands[0][1], why]); taken.add(cands[0][1]); name = cands[0][1]
        conf = round(100 * min(1, share.get(name, [0])[0] / total)) if total else 0
        xi.append({"name": name, "pos": p["pos"], "fp": p["fp"], "starts": sum(1 for g in games if any(q["name"] == name for q in g["xi"])), "conf": max(conf, 30)})
    return {"formation": latest["formation"], "from": f'{latest["opp"]} ({latest["ha"][:1].upper()}), {latest["score"]}', "date": latest["date"], "xi": xi, "swaps": swaps}

def comp_name(c):
    c = re.sub(r"^\d{4}([-/]\d{2,4})?\s+", "", str(c or ""))
    c = re.sub(r"\b(English|Barclays|Emirates)\s+", "", c)
    return c.strip()

def head_to_head(s, opp_id):
    """Last meetings from ESPN's season series block, from Liverpool's side."""
    out = []
    for ser in s.get("seasonseries") or []:
        if ser.get("type") != "head-to-head": continue
        for ev in ser.get("events") or []:
            if (ev.get("statusType") or {}).get("completed") is not True: continue
            cs = ev.get("competitors") or []
            me = next((c for c in cs if (c.get("team") or {}).get("id") == "364"), None)
            them = next((c for c in cs if c is not me), None)
            if not me or not them: continue
            try: gf, ga = int(me.get("score")), int(them.get("score"))
            except (TypeError, ValueError): continue
            res = "W" if gf > ga else "L" if gf < ga else "D"
            comp = comp_name(ev.get("competitionName"))
            if ev.get("roundName"): comp += ", " + str(ev["roundName"])
            out.append({"date": str(ev.get("date", ""))[:10], "comp": comp[:60], "ha": "N" if ev.get("neutralSite") else ("H" if me.get("homeAway") == "home" else "A"),
                        "gf": gf, "ga": ga, "res": res, "note": str(ev.get("aggregate") or "")[:80]})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out[:5]

def form(events, tid):
    """A team's last five results from ESPN's lastFiveGames, newest last."""
    out = []
    for ev in sorted(events or [], key=lambda x: x.get("gameDate", "")):
        try: hs, as_ = int(ev["homeTeamScore"]), int(ev["awayTeamScore"])
        except (KeyError, TypeError, ValueError): continue
        home = str(ev.get("homeTeamId")) == str(tid)
        gf, ga = (hs, as_) if home else (as_, hs)
        res = ev.get("gameResult") if ev.get("gameResult") in ("W", "D", "L") else ("W" if gf > ga else "L" if gf < ga else "D")
        out.append({"date": str(ev.get("gameDate", ""))[:10], "opp": str((ev.get("opponent") or {}).get("displayName") or "")[:40],
                    "ha": "H" if home else "A", "gf": gf, "ga": ga, "res": res, "comp": comp_name(ev.get("leagueAbbreviation") or ev.get("competitionName"))[:40]})
    return out[-5:]

def main():
    data = json.loads((D / "data.json").read_text())
    mod = (D / "modules" if (D / "modules").exists() else D.parent / "liverpool-modules") / "opponents" / "opponents.json"
    research = json.loads(mod.read_text()) if mod.exists() else {}
    out = {"updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fixtures": {}, "liverpool": None}
    for f in data["fixtures"]:
        e = f.get("espn") or {}
        if not e.get("id"): continue
        try: s = get(e.get("league", "all"), e["id"])
        except Exception as ex:
            print("skip", f["id"], ex); continue
        cs = s["header"]["competitions"][0]["competitors"]
        opp = next(c for c in cs if c["team"]["id"] != "364")
        lf = {t["team"]["id"]: t["events"] for t in s.get("lastFiveGames", [])}
        def games_for(tid):
            gs = []
            for ev in sorted(lf.get(tid, []), key=lambda x: x["gameDate"]):
                try:
                    g = game(ev["id"], tid)
                    if g: gs.append(g)
                except Exception as ex: print("game fail", ev["id"], ex)
            return gs
        h2h = head_to_head(s, opp["team"]["id"])
        fm = {"liverpool": form(lf.get("364"), "364"), "opp": form(lf.get(opp["team"]["id"]), opp["team"]["id"])}
        out["fixtures"][f["id"]] = {"team": opp["team"]["displayName"], "h2h": h2h, "form": fm}
        og = games_for(opp["team"]["id"])
        if out["liverpool"] is None:
            lg = games_for("364")
            if lg: out["liverpool"] = patterns(lg)
        if not og: continue
        R = next((o for o in research.get("opponents", []) if o.get("kickoff_utc") == f.get("ko")), {})
        out_names = [i.get("name", "") for i in R.get("injuries", []) if re.search(r"out|ruled|injur|suspend", str(i.get("status", "")), re.I)]
        out["fixtures"][f["id"]].update({"xi": likely_xi(og, out_names), "patterns": patterns(og),
                                    "recent": [[g["date"], g["opp"], g["ha"], g["score"]] for g in og]})
        print(f["id"], opp["team"]["displayName"], out["fixtures"][f["id"]]["xi"]["formation"], [p["name"] for p in out["fixtures"][f["id"]]["xi"]["xi"]], out["fixtures"][f["id"]]["xi"]["swaps"])
    (D / "oppauto.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("liverpool", out["liverpool"])

if __name__ == "__main__":
    main()
