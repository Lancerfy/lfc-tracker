#!/usr/bin/env python3
"""Reads liverpoolfc.com with plain code (no AI) and keeps two things current:

  tickets  Every men's ticket sale listed on liverpoolfc.com/tickets/match/<slug> pages goes into
           modules/tickets/tickets.json "sales", flagged zero_credits when an All Red member with no
           ticket credits can take part (general sales, All Red registrations and ballots, Auto Cup
           Scheme, register interest). build.py passes the zero-credit ones to the app and the alert
           Worker, which pushes 24 hours before and when each one opens. Each match's sale_status in
           the ticket module is refreshed from the same cards.
  tv       UK channels per fixture from liverpoolfc.com/fixtures (the club lists the UK broadcaster on
           each fixture card) go into data.json "watch", which the app shows as "Where to watch".

Usage: python3 -I clubsite.py [tickets] [tv]     (both when no argument)
Tests: python3 -I test/clubsite_test.py (runs on saved copies of the club pages in test/club/)

The pages are Next.js; the data sits in the React Server Component payload (self.__next_f.push), which
is far steadier than the visible markup. Everything read is treated as untrusted text: tags and control
characters stripped, lengths capped, only liverpoolfc.com match links kept. A failed fetch never wipes
what is already there.
"""
import datetime as dt
import hashlib
import html as _html
import json
import pathlib
import re
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

D = pathlib.Path(__file__).resolve().parent
LFC = "https://www.liverpoolfc.com"
UA = "Mozilla/5.0 (compatible; lfc-tracker; +https://lancerfy.github.io/lfc-tracker/)"
UK = ZoneInfo("Europe/London")
MAX_PAGES = 30
DEC = json.JSONDecoder()


def fetch(url, tries=3):
    for i in range(tries):                       # the club's edge sometimes answers 502/503 for a moment
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status != 200: raise RuntimeError("HTTP %s for %s" % (r.status, url))
                return r.read(8_000_000).decode("utf-8", "replace")
        except Exception:
            if i == tries - 1: raise
            time.sleep(5 * (i + 1))


def clean(s, n=200):
    s = _html.unescape(re.sub(r"<[^>]*>", " ", str(s or "")))
    s = re.sub(r"[\x00-\x1f\x7f<>]", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:n]


# ---------- React Server Component payload ----------

def rsc(page):
    """Join the self.__next_f.push([1, "..."]) chunks into the flight payload text."""
    buf = []
    for c in re.findall(r"self\.__next_f\.push\((\[.*?\])\)</script>", page, re.S):
        try: a = json.loads(c)
        except ValueError: continue
        if len(a) > 1 and isinstance(a[1], str): buf.append(a[1])
    return "".join(buf)


def rows(buf):
    """Payload rows 'id:<json>' so "$id" references can be followed."""
    out = {}
    for m in re.finditer(r"(?:^|\n)([0-9a-f]{1,6}):(?=[\[{\"])", buf):
        try: out[m.group(1)], _ = DEC.raw_decode(buf, m.end())
        except ValueError: pass
    return out


def resolve(v, table, depth=0):
    if depth > 40: return None
    if isinstance(v, str) and re.fullmatch(r"\$[0-9a-f]{1,6}", v): return resolve(table.get(v[1:]), table, depth + 1)
    if isinstance(v, list): return [resolve(x, table, depth + 1) for x in v]
    if isinstance(v, dict): return {k: resolve(x, table, depth + 1) for k, x in v.items()}
    return v


def find_all(v, key, out):
    if isinstance(v, dict):
        if key in v: out.append(v)
        for x in v.values(): find_all(x, key, out)
    elif isinstance(v, list):
        for x in v: find_all(x, key, out)
    return out


def rich_text(n):
    if isinstance(n, dict):
        if n.get("nodeType") == "text": return str(n.get("value", ""))
        t = "".join(rich_text(x) for x in n.get("content", []) or [])
        return t + ("\n" if str(n.get("nodeType", "")).startswith(("paragraph", "heading", "list-item")) else "")
    if isinstance(n, list): return "".join(rich_text(x) for x in n)
    return ""


# ---------- tickets ----------

SHORT = {"Tottenham Hotspur": "Tottenham", "Hull City": "Hull", "Coventry City": "Coventry", "Nottingham Forest": "Nottingham Forest",
         "Brighton & Hove Albion": "Brighton", "Brighton and Hove Albion": "Brighton", "West Ham United": "West Ham",
         "Newcastle United": "Newcastle", "Leeds United": "Leeds", "Manchester United": "Man United", "Manchester City": "Man City",
         "Wolverhampton Wanderers": "Wolves", "AFC Bournemouth": "Bournemouth", "Leicester City": "Leicester", "Ipswich Town": "Ipswich",
         "Norwich City": "Norwich", "Stoke City": "Stoke", "Cardiff City": "Cardiff", "Swansea City": "Swansea"}


def match_links(index_page):
    """Men's match ticket pages linked from liverpoolfc.com/tickets."""
    seen = []
    for slug in re.findall(r"/tickets/match/([a-z0-9-]{3,120})", index_page):
        if "women" in slug or slug in seen: continue
        seen.append(slug)
    return seen[:MAX_PAGES]


def match_info(buf):
    """Opponent, home/away, competition and kick-off from the page's analytics item."""
    m = re.search(r'"item":\{"item_id":"[^"]*","item_name":"((?:[^"\\]|\\.)*)"', buf)
    info = {}
    if m:
        try: info, _ = DEC.raw_decode(buf, m.start() + len('"item":'))
        except ValueError: info = {}
    name = clean(info.get("item_name", ""), 160)
    if "women" in name.lower() or info.get("team", "Men's") not in ("Men's", "Mens", "Men"): return None
    opp = clean(info.get("opponent", ""), 60)
    teams = re.match(r"(.+?) v (.+?) \(", name)
    if not opp and teams: opp = teams.group(2) if teams.group(1).strip() == "Liverpool" else teams.group(1)
    if not opp: return None
    home = bool(teams and teams.group(1).strip() == "Liverpool") if teams else clean(info.get("location", "")) == "Anfield"
    ko = None
    k = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4}) (\d\d):(\d\d)", str(info.get("event_date_time", "")))
    if k:
        d, mo, y, h, mi = map(int, k.groups())
        ko = dt.datetime(y, mo, d, h, mi, tzinfo=UK)
    comp = clean(info.get("competition", ""), 40) or (re.search(r"\(([^)]+)\)", name).group(1) if re.search(r"\(([^)]+)\)", name) else "")
    comp = comp.replace("English ", "").replace("UEFA ", "")
    return {"opp": opp, "short": SHORT.get(opp, opp), "home": home, "ko": ko, "comp": comp}


def sale_cards(buf):
    """Sale cards on a match page: {key,title,who,status,opens(local),body}."""
    out = []
    table = None
    for m in re.finditer(r'\["\$","\$L\w+","([a-z0-9-]{1,90})",(\{"type":"[\w-]+","title")', buf):
        try: o, _ = DEC.raw_decode(buf, m.start(2))
        except ValueError: continue
        if not isinstance(o, dict) or "status" not in o: continue
        body = o.get("body")
        if isinstance(body, str) and body.startswith("$"):
            table = table or rows(buf); body = resolve(body, table)
        doc = None
        if isinstance(body, list) and len(body) > 3 and isinstance(body[3], dict):
            doc = (body[3].get("document") or {}).get("json")
        st = o.get("status") if isinstance(o.get("status"), dict) else {}
        out.append({"key": m.group(1), "title": clean(o.get("title"), 90), "who": clean(o.get("assistiveText") if o.get("assistiveText") != "$undefined" else "", 160),
                    "status": clean(st.get("type"), 30), "opens": str(o.get("saleDateTime") or ""),
                    "body": clean(rich_text(doc).replace("\n", " / "), 1200) if doc else ""})
    return out


ZERO_YES = re.compile(r"all red member|general sale|register interest|registration|ballot|auto cup|official member|members sale|members' sale", re.I)
ZERO_NO = re.compile(r"hospitality|wheelchair|ambulant|disab|young adult|\blocal\b|\bL postcode|successful in the ballot|successful applicant|"
                     r"season ticket holders only|priority|personal assistant|carer", re.I)


def zero_credits(card):
    """True when an All Red member with no credits can take part (in words the club uses on the card)."""
    head = card["title"] + " " + card["who"]
    if card["key"].startswith("hospitality") or ZERO_NO.search(head): return False
    eligibility = head + " " + card["body"]
    for n in re.findall(r"credit balance of (\d+)", eligibility, re.I) + re.findall(r"(\d+)\+? (?:or more )?(?:home |away |cup )?(?:match )?credits", eligibility, re.I):
        if int(n) >= 1: return False
    if re.search(r"^season ticket holders?$", card["title"].strip(), re.I): return False
    return bool(ZERO_YES.search(head))


def local_to_utc(s):
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::\d\d)?", s)
    if not m: return None
    return dt.datetime(*map(int, m.groups()), tzinfo=UK).astimezone(dt.timezone.utc)


def uk_label(t):
    l = t.astimezone(UK)
    h = l.strftime("%-I") + (l.strftime(":%M") if l.minute else "") + ("am" if l.hour < 12 else "pm")
    return h + " " + l.strftime("%a %-d %b")


def sale_id(info, slug, card):
    d = info["ko"].strftime("%Y%m%d") if info.get("ko") else "x"
    base = re.sub(r"[^a-z0-9]+", "-", info["short"].lower()).strip("-")[:18]
    h = hashlib.sha256((slug + "|" + card["key"] + "|" + card["opens"]).encode()).hexdigest()[:8]
    return ("%s-%s-%s" % (base, d, h))[:60]


def cut(s, n):
    s = clean(s, 2000)
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def first_sentence(body):
    for part in body.split(" / "):
        p = part.strip()
        if re.search(r"\b(from|until|between|opens?)\b", p, re.I) and re.search(r"\d", p): return cut(re.sub(r"\.{2,}$", ".", p), 160)
    return ""


def compact_who(card):
    """'Additional Members Sale, 3+ home league credits, registered members only' from the club's longer wording."""
    head = card["title"] + " " + card["who"]
    bits = []
    m = re.search(r"(Premier League|FA Cup|Carabao Cup|League Cup|Champions League|European|Cup)?\s*(home|away)?\s*(?:match\s*)?credit balance of (\d+)", head, re.I)
    if m:
        comp = {"premier league": "league"}.get((m.group(1) or "").lower(), m.group(1) or "")
        bits.append(re.sub(r"\s+", " ", "%s+ %s %s credits" % (m.group(3), (m.group(2) or "").lower(), comp)).replace("  ", " "))
    if re.search(r"wheelchair|ambulant", head, re.I): bits.append("wheelchair bay / ambulant seats only")
    if re.search(r"successful in the ballot", head, re.I): bits.append("ballot winners only")
    elif re.search(r"\bregistered\b", head, re.I) or re.search(r"\b(?:who|and) have registered\b", card["body"], re.I): bits.append("registered members only")
    title = re.sub(r"\s+who require.*$", "", card["title"], flags=re.I).strip()
    if not bits and card["who"]: return cut(title + ": " + card["who"], 120)
    return cut(", ".join([title] + bits), 120)


def sales_for_page(slug, page):
    buf = rsc(page)
    info = match_info(buf)
    if not info: return None, []
    url = LFC + "/tickets/match/" + slug
    match = "%s (%s), %s" % (info["short"], "H" if info["home"] else "A", info["comp"] or "Liverpool")
    out = []
    for c in sale_cards(buf):
        opens = local_to_utc(c["opens"])
        if not opens: continue
        out.append({"id": sale_id(info, slug, c), "match": match[:80], "opens": opens.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "who": compact_who(c), "note": first_sentence(c["body"]),
                    "url": url, "zero_credits": zero_credits(c), "status": c["status"], "auto": True,
                    "date": info["ko"].strftime("%Y-%m-%d") if info.get("ko") else ""})
    return info, out


def status_line(sales, now):
    """One-line summary of a match's sales for the ticket module."""
    if not sales: return ""
    s = sorted(sales, key=lambda x: x["opens"])
    main = [x for x in s if not re.search(r"wheelchair|ballot winners", x["who"])] or s
    t = lambda x: dt.datetime.fromisoformat(x["opens"].replace("Z", "+00:00"))
    nxt = [x for x in main if t(x) > now]
    past = [x for x in main if t(x) <= now]
    zero = [x for x in s if x["zero_credits"] and t(x) > now - dt.timedelta(hours=6)]
    parts = []
    if past and past[-1]["status"] not in ("sale-ended", "registration-ended"):
        parts.append("On now: %s (opened %s)." % (past[-1]["who"], uk_label(t(past[-1]))))
    if nxt:
        parts.append("Next: %s, %s." % (nxt[0]["who"], uk_label(t(nxt[0]))))
    if not parts:
        parts.append("Latest sale: %s (%s), now ended." % (main[-1]["who"], uk_label(t(main[-1]))))
    parts.append(("Open to you at 0 credits: %s." % zero[0]["who"]) if zero else "Nothing for 0 credits so far.")
    return clean(" ".join(parts), 400)


def update_tickets(pages, now, tf=None):
    """pages: {slug: html or None (fetch failed)}. Rewrites tickets.json sales; returns the file's dict."""
    tf = tf or D / "modules/tickets/tickets.json"
    t = json.loads(tf.read_text())
    old = [x for x in (t.get("sales") or []) if isinstance(x, dict)]
    fresh, failed, by_date = [], set(), {}
    for slug, page in pages.items():
        url = LFC + "/tickets/match/" + slug
        if page is None: failed.add(url); continue
        info, s = sales_for_page(slug, page)
        if info is None: continue
        fresh += s
        if info.get("ko"): by_date[info["ko"].strftime("%Y-%m-%d")] = (url, s)
    keep = [x for x in old if not x.get("auto") or x.get("url") in failed]   # hand-added, or page unreachable this run
    ids = {x["id"] for x in fresh}
    merged = [x for x in keep if x.get("id") not in ids] + fresh
    cutoff = now - dt.timedelta(days=2)

    def opened(x):
        try: return dt.datetime.fromisoformat(str(x.get("opens", "")).replace("Z", "+00:00"))
        except ValueError: return None
    merged = [x for x in merged if opened(x) and opened(x) >= cutoff]
    t["sales"] = sorted(merged, key=lambda x: (x["opens"], x["id"]))
    for f in t.get("fixtures", []) or []:
        hit = by_date.get(str(f.get("date", "")))
        if hit and hit[1]:
            line = status_line(hit[1], now)
            if line != f.get("sale_status"):
                f["sale_status"] = line
                f["sale_status_auto"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")   # only when the text changes, so quiet hours stay quiet
            f["buy_url"] = hit[0]
            if any(x["zero_credits"] and opened(x) > now - dt.timedelta(hours=6) for x in hit[1]) and f.get("chance_at_0_credits") == "none":
                f["chance_at_0_credits"] = "low"
    return t


# ---------- TV ----------

CHANNEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 +&.'!-]{0,29}")


def tv_from_fixtures(page):
    """{uk_date: [channels]} for fixture cards where the club names a broadcaster ([] = none named yet)."""
    buf = rsc(page)
    table = rows(buf)
    out = {}
    for m in re.finditer(r'"kickOffUtc":"(\d{4}-\d\d-\d\dT\d\d:\d\d[^"]*)"', buf):
        k = buf.rfind("fixtureCardSlotted__crestsBroadcasters", 0, m.start())
        if k < 0 or m.start() - k > 12000: continue
        o = buf.rfind("{", 0, k)
        try: obj, _ = DEC.raw_decode(buf, o)
        except ValueError: continue
        names = []
        for x in find_all(resolve(obj, table), "broadcastersOverride", []):
            for b in x.get("broadcastersOverride") or []:
                n = clean(b.get("name"), 30) if isinstance(b, dict) else ""
                if n and CHANNEL.fullmatch(n) and n not in names: names.append(n)
        try: ko = dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
        except ValueError: continue
        out.setdefault(ko.astimezone(UK).strftime("%Y-%m-%d"), (ko, names))
    return out


def update_watch(data, cards, now, fixtures=None):
    """Merge club channels into data["watch"]; returns how many dates changed."""
    w = data.get("watch") if isinstance(data.get("watch"), dict) else {}
    comp = {}
    for f in (fixtures or data.get("calendar") or []):
        if isinstance(f, dict) and f.get("date"): comp[str(f["date"])[:10]] = str(f.get("comp", ""))
    changed = 0
    for day, (ko, names) in sorted(cards.items()):
        prev = w.get(day)
        if names:
            new = {"tv": names, "ok": True, "src": LFC + "/fixtures"}
        elif prev:
            continue                                      # club hasn't named one: keep what we have
        else:
            l = ko.astimezone(UK)
            # UK TV picks are made about five weeks ahead; a 3pm Saturday game still there by then is blacked out
            soon = ko - now <= dt.timedelta(days=35)
            if soon and l.weekday() == 5 and l.hour == 15 and l.minute == 0 and "Champions" not in comp.get(day, ""):
                new = {"tv": [], "ok": True, "note": "3pm Saturday games are blacked out in the UK"}
            else:
                continue
        if prev != new:
            w[day] = new; changed += 1
    old = (now - dt.timedelta(days=7)).astimezone(UK).strftime("%Y-%m-%d")
    for day in [d for d in w if d < old]:
        del w[day]; changed += 1
    data["watch"] = dict(sorted(w.items()))
    return changed


def main(argv):
    jobs = [a for a in argv if a in ("tickets", "tv")] or ["tickets", "tv"]
    now = dt.datetime.now(dt.timezone.utc)
    problems = []
    if "tickets" in jobs:
        try:
            slugs = match_links(fetch(LFC + "/tickets"))
            if not slugs: raise RuntimeError("no match pages linked from /tickets (page layout changed?)")
            pages = {}
            for s in slugs:
                try: pages[s] = fetch(LFC + "/tickets/match/" + s)
                except Exception as e: pages[s] = None; problems.append("ticket page %s: %s" % (s, e))
            t = update_tickets(pages, now)
            tf = D / "modules/tickets/tickets.json"
            before = json.loads(tf.read_text())
            if json.dumps(t, sort_keys=True) != json.dumps(before, sort_keys=True):
                t["updated"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                tf.write_text(json.dumps(t, ensure_ascii=False, indent=1))
            z = [x for x in t["sales"] if x.get("zero_credits")]
            print("tickets: %d match pages, %d sales listed, %d open at 0 credits" % (len(slugs), len(t["sales"]), len(z)))
        except Exception as e:
            problems.append("tickets skipped: %s" % e)
    if "tv" in jobs:
        try:
            cards = tv_from_fixtures(fetch(LFC + "/fixtures"))
            if not cards: raise RuntimeError("no fixture cards found on /fixtures (page layout changed?)")
            df = D / "data.json"
            data = json.loads(df.read_text())
            n = update_watch(data, cards, now)
            if n: df.write_text(json.dumps(data, ensure_ascii=False, indent=1))
            print("tv: %d fixtures on the club site, %d named, %d changed" % (len(cards), sum(1 for c in cards.values() if c[1]), n))
        except Exception as e:
            problems.append("tv skipped: %s" % e)
    for p in problems: print("::warning::" + clean(p, 300))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
