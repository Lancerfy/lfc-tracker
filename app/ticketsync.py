"""Keeps the Fixtures tab's ticket list (modules/tickets/tickets.json "fixtures") in step with ESPN's fixture list.

Plain code, no AI. Runs before clubsite.py (which fills in each game's sale status from liverpoolfc.com).
  - Each ESPN game (data.json "calendar") is matched to its ticket entry (same home/away, similar opponent name,
    within 10 days). Kick-off date and UK time follow ESPN, so moved games stay right; a "w/c" label is kept only
    while ESPN still lists the time as to be confirmed.
  - A game ESPN lists that has no entry yet (a cup draw, next season's fixtures) gets one, with the general
    ticket rules for that kind of game ("auto": true).
  - Dates to watch and "if Liverpool get there" games that have passed are dropped.
  python3 -I ticketsync.py
"""
import json, re, unicodedata, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

D = Path(__file__).parent
UK = ZoneInfo("Europe/London")
SALES = "https://www.liverpoolfc.com/tickets/members-ticket-sale"
HOME_LEAGUE = ("very_low", "Sale dates appear on the club's ticket pages once announced.",
               "Home league tickets go to season ticket holders and members with credits first; leftovers reach Additional Members Sales (0 credits allowed) a week or two before the match.",
               "Watch the Additional Members Sale announcement.")
HOME_CUP = ("low", "Sale details come once the date is fixed.",
            "Home cup and European sales go by credits first; some reach a register-interest sale open to all members.",
            "Watch for the club's ticket details for this game.")
AWAY = ("none", "Away credits only.", "Away tickets are sold by away credit balance.", "Nothing to watch at 0 credits.")


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"\b(fc|afc|rc|cf|ac|the|city|united|town|hotspur|albion|and|hove|&)\b", " ", s)
    return re.sub(r"[^a-z]+", " ", s).strip()


def same_team(a, b):
    a, b = norm(a), norm(b)
    if not a or not b: return False
    return a == b or a in b or b in a or a[:4] == b[:4]


def day(s):
    try: return dt.date.fromisoformat(str(s)[:10])
    except ValueError: return None


def entry_for(c, today):
    ko = dt.datetime.fromisoformat(c["ko"].replace("Z", "+00:00")).astimezone(UK)
    league = c.get("comp") == "Premier League"
    chance, status, how, watch = AWAY if c.get("ha") == "A" else HOME_LEAGUE if league else HOME_CUP
    return {"date": ko.strftime("%Y-%m-%d"), "kickoff_uk": "TBC" if c.get("tbc") else ko.strftime("%H:%M"), "opponent": c.get("opp", ""),
            "venue": c.get("ha", ""), "competition": c.get("comp", ""), "kickoff_confirmed": not c.get("tbc") and (ko.date() - today).days <= 35,
            "chance_at_0_credits": chance, "sale_status": status, "how_tickets_are_sold": how, "what_to_watch": watch,
            "buy_url": SALES, "sources": [], "auto": True}


def sync(t, cal, today):
    """t: tickets.json dict; cal: data.json calendar; today: UK date. Returns True if anything changed."""
    before = json.dumps(t, sort_keys=True)
    fx = [f for f in t.get("fixtures") or [] if isinstance(f, dict)]
    used = set()
    for c in sorted((c for c in cal or [] if isinstance(c, dict) and c.get("ko") and c.get("opp")), key=lambda c: c["ko"]):
        ko = dt.datetime.fromisoformat(c["ko"].replace("Z", "+00:00")).astimezone(UK)
        best = None
        for i, f in enumerate(fx):
            d = day(f.get("date"))
            if i in used or not d or f.get("venue") != c.get("ha") or not same_team(f.get("opponent"), c["opp"]): continue
            gap = abs((d - ko.date()).days)
            if gap <= 10 and (best is None or gap < best[0]): best = (gap, i)
        if best is None:
            fx.append(entry_for(c, today)); used.add(len(fx) - 1); continue
        f = fx[best[1]]; used.add(best[1])
        moved = f.get("date") != ko.strftime("%Y-%m-%d") or f.get("kickoff_uk") != ko.strftime("%H:%M")
        f["date"] = ko.strftime("%Y-%m-%d")
        # ESPN shows untelevised placeholder times (Sat 3pm) as fixed: only call a time confirmed once it moves,
        # or within 5 weeks of the game (TV picks are announced by then)
        f["kickoff_confirmed"] = not c.get("tbc") and bool(f.get("kickoff_confirmed") or moved or (ko.date() - today).days <= 35)
        if c.get("tbc"):
            f["kickoff_uk"] = "Date TBC" if f.get("date_label") else "TBC"
        else:
            f["kickoff_uk"] = ko.strftime("%H:%M"); f.pop("date_label", None)
    t["fixtures"] = sorted(fx, key=lambda f: str(f.get("date", "")))
    t["key_dates_to_alert"] = [k for k in t.get("key_dates_to_alert") or [] if isinstance(k, dict) and (day(k.get("date")) or today) >= today]

    def cond_day(c):
        m = re.search(r"(\d{1,2}) ([A-Z][a-z]{2})[a-z]* (\d{4})", str(c.get("dates", "")))
        try: return dt.datetime.strptime(" ".join(m.groups()), "%d %b %Y").date() if m else None
        except ValueError: return None
    t["conditional_fixtures"] = [c for c in t.get("conditional_fixtures") or [] if isinstance(c, dict) and (cond_day(c) or today) >= today]
    return json.dumps(t, sort_keys=True) != before


if __name__ == "__main__":
    tf = D / "modules" / "tickets" / "tickets.json"
    t = json.loads(tf.read_text())
    cal = json.loads((D / "data.json").read_text()).get("calendar") or []
    now = dt.datetime.now(dt.timezone.utc)
    if sync(t, cal, now.astimezone(UK).date()):
        t["updated"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        tf.write_text(json.dumps(t, ensure_ascii=False, indent=1))
        print("ticket fixtures synced with ESPN")
    else:
        print("ticket fixtures already match ESPN")
