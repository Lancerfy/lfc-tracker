"""Picks the "Big news" phone alert (data.json "push") from the club's own announcements. Plain code, no AI.

Only official liverpoolfc.com items from the last 24 hours (newsfeed.py puts them in data.json "news") whose headline
says a deal is DONE count: a signing completed, a player joining or leaving, a new contract, a new manager.
Rumours ("approach", "reportedly", "target"...) and the women's and academy teams don't. The alert service sends a
"push" with a new id once (push/lib.js check()); the newest qualifying item wins.
  python3 -I bignews.py
"""
import hashlib, json, re, datetime as dt
from pathlib import Path

D = Path(__file__).parent
DONE = re.compile(r"\b(complete[sd]?\b.*\b(signing|transfer|move|deal)|(signs?|signed)\b.*\b(contract|deal|extension)|"
                  r"joins?\b|has joined|re-?signs|new (long-term )?contract|contract extension|"
                  r"(leaves?|departs?|exit)\b.*\bliverpool|liverpool\b.*\b(departure|exit)\b|appointed|announce[sd]? .*\b(head coach|manager)\b)", re.I)
NOT = re.compile(r"\b(approach|reported(ly)?|rumou?r|target|linked|interest|bid|talks|could|would|set to|wants?|eye[sd]?|"
                 r"women|wsl|u21s?|u18s?|under-?\d\d|academy|legends?|ladies|foundation|quiz|gallery|video|watch|tickets?|"
                 r"former|ex-|on loan at|loanee)\b|\?", re.I)


def when(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def pick(news, now):
    best = None
    for n in news or []:
        if not isinstance(n, dict) or n.get("src") != "Liverpool FC" or not str(n.get("url", "")).startswith("https://www.liverpoolfc.com/"): continue
        t, title = when(n.get("ts")), str(n.get("title") or "")
        if not t or not (now - dt.timedelta(hours=24) <= t <= now + dt.timedelta(minutes=5)): continue
        if not DONE.search(title) or NOT.search(title): continue
        if best is None or t > best[0]: best = (t, n)
    if not best: return None
    n = best[1]
    return {"id": "club-" + hashlib.sha256(n["url"].encode()).hexdigest()[:12], "title": str(n["title"])[:80],
            "body": str(n.get("body") or "Official from Liverpool FC.")[:200], "url": "#news"}


if __name__ == "__main__":
    f = D / "data.json"
    data = json.loads(f.read_text())
    p = pick(data.get("news"), dt.datetime.now(dt.timezone.utc))
    if p and (data.get("push") or {}).get("id") != p["id"]:
        data["push"] = p
        f.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        print("big news alert:", p["title"])
    else:
        print("no new big news")
