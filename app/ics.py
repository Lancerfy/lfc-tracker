"""Builds fixtures.ics, the calendar feed people subscribe to (iPhone, Google, Outlook).
Plain text only: every value is cleaned of control characters and escaped per RFC 5545."""
import re, datetime as dt
from zoneinfo import ZoneInfo

SITE = "https://lancerfy.github.io/lfc-tracker/"

def _ko(v):
    try:
        x = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)

def esc(t, n=200):
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", str(t if t is not None else ""))[:n].strip()
    return re.sub(r"([,;\\])", r"\\\1", t)

def fold(line):
    b = line.encode("utf-8"); out = []
    while len(b) > 74:
        cut = 74
        while (b[cut] & 0xC0) == 0x80: cut -= 1
        out.append(b[:cut].decode()); b = b" " + b[cut:]
    out.append(b.decode()); return "\r\n".join(out)

def make(calendar, watch, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LFC Tracker//Fixtures//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         "X-WR-CALNAME:Liverpool fixtures (LFC Tracker)", "X-WR-TIMEZONE:Europe/London",
         "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    seen = set()
    for c in calendar if isinstance(calendar, list) else []:
        if not isinstance(c, dict): continue
        k, cid = _ko(c.get("ko")), str(c.get("id", ""))
        if not k or not re.fullmatch(r"\d{1,12}", cid) or cid in seen: continue
        seen.add(cid)
        w = (watch if isinstance(watch, dict) else {}).get(k.astimezone(ZoneInfo("Europe/London")).strftime("%Y-%m-%d")) or {}
        tv = ", ".join(x for x in (w.get("tv") or []) if isinstance(x, str))[:60] if isinstance(w, dict) else ""
        opp = str(c.get("opp") or "TBC")
        title = (f"Liverpool v {opp}" if c.get("ha") == "H" else f"{opp} v Liverpool")[:90] + (f" ({tv})" if tv else "")
        desc = f"{str(c.get('comp') or '')[:60]}." + (f" TV: {tv}." if tv else " TV not confirmed yet.") + \
               (" Kick-off time to be confirmed." if c.get("tbc") else "") + f" From LFC Tracker, an unofficial fan app: {SITE}"
        L += ["BEGIN:VEVENT", f"UID:espn-{cid}@lfc-tracker", f"DTSTAMP:{stamp}", "SEQUENCE:" + str(int(k.timestamp()) // 60 % 100000),
              "DTSTART:" + k.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"), "DURATION:PT2H",
              "SUMMARY:" + esc(title, 160), "LOCATION:" + esc(c.get("venue"), 80), "DESCRIPTION:" + esc(desc, 400),
              f"URL:{SITE}#fixtures", "END:VEVENT"]
    L.append("END:VCALENDAR")
    return "\r\n".join(fold(x) for x in L) + "\r\n"
