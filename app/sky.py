"""Sky Sports as a second source next to ESPN. Plain code, no AI.

  - parse_matches(): Liverpool's recent results and next fixtures from skysports.com/liverpool-scores-fixtures
    (the JSON Sky embeds in each match card: score, state, UK date and time, competition, match page).
  - parse_lineup(): Liverpool's starting XI and substitutes from a Sky match's /teams page.
  - main (python3 -I sky.py, after auto.py roll): kick-off times. Sky is the UK broadcaster and lists UK times, so
    when Sky and ESPN disagree about one of the next games, Sky's time is used (calendar, fixtures, labels).
selfcheck.py also compares the latest result on Sky with ESPN and the app. The alert service reads Sky's line-up
as a backup (push/lib.js skySheet).
"""
import html, json, re, sys, urllib.request, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

D = Path(__file__).parent
SKY = "https://www.skysports.com"
PAGE = SKY + "/liverpool-scores-fixtures"
UK = ZoneInfo("Europe/London")
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; lfc-tracker; +https://lancerfy.github.io/lfc-tracker/)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def when(date_text, time_text, now):
    """'Saturday 19th December', '17:30' (UK) -> UTC datetime, year nearest to now."""
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)", str(date_text or ""))
    t = re.fullmatch(r"(\d{1,2}):(\d{2})", str(time_text or "").strip())
    if not m or m.group(2).lower() not in MONTHS: return None
    hh, mm = (int(t.group(1)), int(t.group(2))) if t else (15, 0)
    best = None
    for y in (now.year - 1, now.year, now.year + 1):
        try: k = dt.datetime(y, MONTHS[m.group(2).lower()], int(m.group(1)), hh, mm, tzinfo=UK).astimezone(dt.timezone.utc)
        except ValueError: continue
        if best is None or abs(k - now) < abs(best - now): best = k
    return best


def parse_matches(page, now):
    out = []
    for raw in re.findall(r'data-state="(\{&quot;[^"]{0,20000})"', page or ""):
        try: j = json.loads(html.unescape(raw))
        except ValueError: continue
        if not isinstance(j, dict) or not isinstance(j.get("teams"), dict): continue
        h, a = j["teams"].get("home") or {}, j["teams"].get("away") or {}
        hn, an = ((h.get("name") or {}).get("full") or ""), ((a.get("name") or {}).get("full") or "")
        if "Liverpool" not in (hn, an): continue
        url = str(j.get("matchURL") or "").replace("\\/", "/")
        ko = when((j.get("start") or {}).get("date"), (j.get("start") or {}).get("time"), now)
        if not ko or not re.fullmatch(r"/football/[a-z0-9-]{3,90}/\d{6,25}", url): continue
        sc = lambda t: (t.get("score") or {}).get("current")
        home = hn == "Liverpool"
        out.append({"id": str(j.get("id")), "url": url, "ko": ko, "home": home, "opp": an if home else hn,
                    "state": j.get("matchState"), "status": j.get("status"), "comp": ((j.get("competition") or {}).get("name") or {}).get("full", ""),
                    "timeKnown": bool(re.fullmatch(r"\d{1,2}:\d{2}", str((j.get("start") or {}).get("time") or ""))),
                    "gf": sc(h) if home else sc(a), "ga": sc(a) if home else sc(h)})
    return sorted(out, key=lambda m: m["ko"])


def parse_lineup(page, team="Liverpool"):
    """{'xi': [...], 'subs': [...]} for the team's column on a Sky /teams page, or None before it's published."""
    s = page or ""
    for col in s.split('class="sdc-site-team-lineup__col"')[1:]:
        name = re.search(r'sdc-site-team-lineup__team-name">\s*([^<]{1,60}?)\s*<', col)
        if not name or name.group(1) != team: continue
        lists = re.split(r'<dl\s+class="\s*sdc-site-team-lineup__players\b', col)[1:]
        def players(block):
            ps = []
            for m in re.finditer(r'<dd class="sdc-site-team-lineup__player-name">(.*?)</dd>', block, re.S):
                first = re.search(r'player-initial"\s+title="([^"]{1,40})"', m.group(1))
                sur = re.search(r'player-surname">\s*([^<]{1,40}?)\s*<', m.group(1))
                if sur: ps.append(html.unescape(((first.group(1) + " ") if first else "") + sur.group(1)).strip())
            return ps
        xi = players(lists[0]) if lists else []
        subs = players(lists[1]) if len(lists) > 1 else []
        return {"xi": xi, "subs": subs} if len(xi) == 11 else None
    return None


def norm(s):
    s = re.sub(r"\b(fc|afc|rc|cf|ac|the|city|united|town|hotspur|albion|and|hove)\b", " ", str(s or "").lower())
    return re.sub(r"[^a-z]+", " ", s).strip()


def same_team(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b) and (a == b or a in b or b in a or a[:4] == b[:4])


def uk_label(t, long=False):   # same labels as auto.py
    u = dt.datetime.fromisoformat(str(t).replace("Z", "+00:00")).astimezone(UK)
    tm = u.strftime("%-I:%M%p").lower().replace(":00", "")
    return u.strftime("%A %-d %B, ") + tm + " UK" if long else u.strftime("%a %-d %b, ") + tm


def sync_times(data, sky, now):
    """Use Sky's UK kick-off time where it differs from ESPN for an upcoming game (same opponent, within 2 days)."""
    changed = []
    for m in sky:
        if m["state"] != "pre" or not m["timeKnown"] or m["ko"] < now: continue
        for c in data.get("calendar") or []:
            try: ko = dt.datetime.fromisoformat(str(c.get("ko")).replace("Z", "+00:00"))
            except ValueError: continue
            if not same_team(c.get("opp"), m["opp"]) or abs(ko - m["ko"]) > dt.timedelta(days=2) or ko == m["ko"]: continue
            new = m["ko"].strftime("%Y-%m-%dT%H:%M:%SZ")
            changed.append((c.get("opp"), c["ko"], new)); c["ko"] = new; c["tbc"] = False
            for f in data.get("fixtures") or []:
                if str((f.get("espn") or {}).get("id")) == str(c.get("id")):
                    f["ko"], f["date"] = new, new[:10]
                    f["sub"] = re.sub(r"^[^·]*·", uk_label(new) + " ·", f.get("sub") or "")
                    if isinstance(f.get("meta"), list) and len(f["meta"]) >= 3: f["meta"][2] = uk_label(new, long=True)
    return changed


if __name__ == "__main__":
    now = dt.datetime.now(dt.timezone.utc)
    try: sky = parse_matches(fetch(PAGE), now)
    except Exception as e:
        print("::warning::Sky Sports skipped this run:", str(e)[:120]); sys.exit(0)
    f = D / "data.json"
    data = json.loads(f.read_text())
    ch = sync_times(data, sky, now)
    if ch:
        f.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        for c in ch: print("kick-off from Sky Sports:", *c)
    print(f"Sky Sports: {len(sky)} Liverpool games read, {len(ch)} kick-off times corrected")
