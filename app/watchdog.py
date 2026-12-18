"""Warns you if the match-eve research run has stopped.

The Claude research run sets data.json "researchUpdated" (UTC ISO) each time it runs, the day before
every game. This checks it on the daily refresh: if a game kicks off within 30 hours and the research is
more than 54 hours old (or missing), it prints a reason and exits 1, so the workflow can open an issue
on GitHub, which emails the repo owner. Plain code, no network.
"""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def when(s):
    try: return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError: return None


def stale(data, now):
    games = [g for g in data.get("calendar") or [] if isinstance(g, dict) and not g.get("tbc")]
    soon = [g for g in games if (t := when(g.get("ko"))) and now <= t <= now + timedelta(hours=30)]
    if not soon: return None
    r = when(data.get("researchUpdated"))
    if r and now - r <= timedelta(hours=54): return None
    g = soon[0]
    age = f"last ran {r:%d %b %H:%M} UTC" if r else "has never recorded a run"
    return f"The research run {age}, and {g.get('opp', 'the next game')} kicks off {g.get('ko')}. Team news and injury notes may be out of date."


if __name__ == "__main__":
    msg = stale(json.loads((Path(__file__).parent / "data.json").read_text()), datetime.now(timezone.utc))
    if msg: print(msg); sys.exit(1)
    print("research run OK")
