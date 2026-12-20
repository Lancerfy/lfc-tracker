"""Keep hand-written player text from talking about games that have already been played.

Researched notes (players[].note, out[][2]) are written the day before a game ("Out tonight; Spurs is a doubt",
"Iraola before Spurs: ..."). Once that game is played they read as current news. prune() drops every clause that
names an opponent of a game played after the notes were written (data.researchUpdated; unless one of the upcoming
fixtures is against them again), and clauses that say "tonight/today/tomorrow/this weekend". Clauses about games
played before the research run ("Scored against Man Utd") were written after the fact and stay. The automatic
"Latest from the Premier League" part never names an opponent, so it always stays.
"""
import datetime as dt
import re

ALIASES = {
    "Tottenham Hotspur": ["Spurs", "Tottenham"], "Manchester City": ["Man City", "Manchester City"],
    "Manchester United": ["Man Utd", "Man United", "Manchester United"], "Wolverhampton Wanderers": ["Wolves"],
    "Brighton & Hove Albion": ["Brighton"], "Nottingham Forest": ["Forest", "Nottingham Forest"],
    "West Ham United": ["West Ham"], "Newcastle United": ["Newcastle"], "Leeds United": ["Leeds"],
    "AFC Bournemouth": ["Bournemouth"], "Sheffield United": ["Sheffield United", "Sheff Utd"],
    "Paris Saint-Germain": ["PSG", "Paris Saint-Germain", "Paris"], "Inter Milan": ["Inter"],
    "Internazionale": ["Inter"], "Atletico Madrid": ["Atletico", "Atlético"], "Bayern Munich": ["Bayern"],
    "Borussia Dortmund": ["Dortmund"], "Real Madrid": ["Real Madrid"], "Aston Villa": ["Villa", "Aston Villa"],
    "Crystal Palace": ["Palace", "Crystal Palace"], "Queens Park Rangers": ["QPR"],
}
DROP = {"afc", "fc", "cf", "united", "city", "hotspur", "albion", "wanderers", "&", "hove", "athletic", "town", "rovers"}
RELATIVE = re.compile(r"\b(tonight|today|tomorrow|this weekend|this evening|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.I)


def ts(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")) if "T" in str(s) else dt.datetime.fromisoformat(str(s)[:10] + "T00:00:00+00:00")


def opponent(name):
    """'Tottenham Hotspur at Liverpool' / 'Liverpool at Hull City' -> the other side."""
    parts = [p.strip() for p in re.split(r"\s+(?:at|vs?\.?)\s+", str(name or ""))]
    other = [p for p in parts if p and p != "Liverpool"]
    return other[0] if other else ""


def aliases(team):
    out = set(ALIASES.get(team, [])) | {team}
    core = [w for w in team.split() if w.lower() not in DROP]
    if core and team not in ALIASES: out.add(" ".join(core))
    return {a for a in out if len(a) >= 3}


def mentions(text, names):
    return any(re.search(r"(?<![\w-])" + re.escape(a) + r"(?![\w-])", text) for a in names)


def clean(text, past, relative):
    """Drop stale sentences, or stale parts of a sentence split by semicolons; leave everything else as written."""
    if not text: return text
    stale = lambda c: mentions(c, past) or (relative and RELATIVE.search(c))
    out = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(£0-9])", text.strip()):
        parts = sent.split("; ")
        keep = [c for c in parts if c.strip() and not stale(c)]
        if len(keep) == len(parts): out.append(sent); continue
        if not keep: continue
        s2 = "; ".join(keep).strip()
        if not re.search(r"[.!?\"')]$", s2): s2 += "."
        out.append(s2[0].upper() + s2[1:])
    return " ".join(out)


def past_names(games, fixtures, now, since=None, days=60):
    """Every way of naming an opponent played since the notes were written (or in the last `days` days if we don't
    know when), minus anyone Liverpool face again in the upcoming fixtures."""
    since = since or now - dt.timedelta(days=days)
    played = {opponent(g.get("name")) for g in games if since <= ts(g["date"]) < now}
    played.discard("")
    names = set().union(*(aliases(t) for t in played)) if played else set()
    upcoming = set()
    for f in fixtures:
        for k in ("tab", "opponent", "opp_name", "name"):
            v = f.get(k)
            if isinstance(v, str) and v: upcoming |= aliases(v)
    return {n for n in names if not any(n.lower() == u.lower() or n.lower() in u.lower().split() for u in upcoming)}


def prune(data, games, now=None):
    """Clean data in place; return the list of (who, before, after) that changed."""
    now = now or dt.datetime.now(dt.timezone.utc)
    ru = data.get("researchUpdated")
    since = ts(ru) if ru else None
    past = past_names(games, data.get("fixtures", []), now, since)
    last = max((ts(g["date"]) for g in games if ts(g["date"]) < now), default=None)
    relative = bool(last and (not since or since < last))
    changed = []
    players = data.get("players") or {}
    for k, p in (players.items() if isinstance(players, dict) else enumerate(players)):
        if isinstance(p, dict) and p.get("note"):
            n = clean(p["note"], past, relative)
            if n != p["note"]: changed.append((k, p["note"], n)); p["note"] = n
    for r in data.get("out") or []:
        if isinstance(r, list) and len(r) > 2 and isinstance(r[2], str):
            n = clean(r[2], past, relative)
            if n != r[2]: changed.append((r[0], r[2], n)); r[2] = n
    return changed
