"""Premier League bookings, ban risk and suspensions, worked out from each finished game's events (reports.json),
so a booking counts as soon as the game is over (ESPN's season totals can lag by days). Plain code, no network.

Rules (Premier League): 5 league yellows within the first 19 league games = 1-match ban, 10 within 32 = 2,
15 within 38 = 3. Two yellows in one game is a sending-off (1 match) and those yellows don't count towards the
totals; a straight red is usually 3 matches. A ban is served in the next league games.
Writes data.json "bookings" and adds suspended players to "unavailable" for the games they miss (so the
predicted XI leaves them out); names added that way are listed in fixtures[i]["suspended"] so they can be undone.
"""
import json, sys
from pathlib import Path
D = Path(__file__).parent
sys.path.insert(0, str(D))
from auto import short_name  # noqa: E402

LIMITS = ((5, 19, 1), (10, 32, 2), (15, 38, 3))


def work_out(games, players):
    pl = sorted((g for g in games if isinstance(g, dict) and g.get("comp") == "Premier League" and isinstance(g.get("ev"), list)), key=lambda g: str(g.get("ko") or g.get("date")))
    yc, rc, bans = {}, {}, {}          # bans: name -> [game number it starts after, matches, why]
    for n, g in enumerate(pl, 1):
        mine = [e for e in g["ev"] if isinstance(e, list) and len(e) >= 4 and e[2] == "L" and e[1] in ("yc", "rc") and isinstance(e[3], str)]
        for who in {e[3] for e in mine}:
            name = short_name(who, players)
            y = sum(1 for e in mine if e[3] == who and e[1] == "yc"); r = any(e[3] == who and e[1] == "rc" for e in mine)
            if r:
                rc[name] = rc.get(name, 0) + 1
                second = y >= 1
                if second: y -= 1                                    # the yellow that became a red doesn't count
                bans[name] = [n, 1 if second else 3, "sent off for two bookings" if second else "sent off (straight red; 3 games unless appealed)"]
            before = yc.get(name, 0); yc[name] = before + y
            for lim, cut, ban in LIMITS:
                if before < lim <= yc[name] and n <= cut:
                    bans[name] = [n, ban, f"{lim}th league booking"]
    played = len(pl)
    return pl, played, yc, rc, bans


def main():
    data = json.loads((D / "data.json").read_text())
    try: games = json.loads((D / "reports.json").read_text()).get("games") or []
    except (OSError, ValueError): print("bookings skipped: no reports"); return
    pl, played, yc, rc, bans = work_out(games, data["players"])
    if not pl: print("bookings skipped: no league games"); return
    nxt = sorted((c for c in data.get("calendar") or [] if isinstance(c, dict) and c.get("comp") == "Premier League" and str(c.get("ko", "")) > str(pl[-1].get("ko") or "")), key=lambda c: c["ko"])
    rows, suspended = [], {}
    for name in sorted(set(yc) | set(rc)):
        y, r = yc.get(name, 0), rc.get(name, 0)
        if not y and not r: continue
        risk, ban = "", ""
        b = bans.get(name)
        if b:
            left = b[1] - (played - b[0])
            if left > 0:
                miss = nxt[:left]
                ban = f"Suspended ({b[2]}): misses " + (", ".join(f"{c['opp']} ({c['ko'][8:10]}/{c['ko'][5:7]})" for c in miss) or f"the next {left} league game{'s' if left > 1 else ''}")
                for c in miss: suspended.setdefault(str(c["id"]), []).append(name)
        for lim, cut, n in LIMITS:
            if y == lim - 1 and played < cut and not ban:
                risk = f"One more league booking before game {cut} means a {n}-match ban"; break
        rows.append({"name": name, "yc": y, "rc": r, "risk": risk, "ban": ban})
    rows.sort(key=lambda r: (-bool(r["ban"]), -bool(r["risk"]), -r["yc"], -r["rc"]))
    data["bookings"] = {"played": played, "games": [str(g.get("id")) for g in pl], "players": rows}
    for f in data.get("fixtures") or []:
        fid = str(((f.get("espn") or {}).get("id")) or "")
        old = f.get("suspended") or []
        un = [u for u in f.get("unavailable") or [] if u not in old]
        now = suspended.get(fid, [])
        f["unavailable"] = un + [n for n in now if n not in un]
        if now: f["suspended"] = now
        else: f.pop("suspended", None)
    (D / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print("bookings:", played, "league games;", [(r["name"], r["yc"], r["ban"] or r["risk"]) for r in rows if r["ban"] or r["risk"]])


if __name__ == "__main__":
    main()
