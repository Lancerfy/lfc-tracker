#!/usr/bin/env python3
"""Tests for clubsite.py against saved copies of liverpoolfc.com pages (test/club/*.html.gz, fetched 18 Dec 2026)."""
import datetime as dt
import gzip
import json
import pathlib
import re
import sys
import tempfile

T = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(T.parent))
import clubsite as c  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
fails = []


def page(n): return gzip.open(T / "club" / n, "rt", encoding="utf-8").read()


def check(cond, msg):
    if not cond: fails.append(msg); print("FAIL", msg)


# --- ticket index: men's match pages only
slugs = c.match_links(page("tickets.html.gz"))
check("liverpool-v-tottenham-hotspur-english-premier-league-20261219" in slugs, "Spurs page listed")
check("nottingham-forest-v-liverpool-english-fa-cup-20270109" in slugs, "FA Cup page listed")
check(not any("women" in s for s in slugs), "women's matches skipped")
check(len(slugs) == len(set(slugs)) and len(slugs) <= c.MAX_PAGES, "no duplicates, capped")

# --- a match page: header and every sale card
info, s = c.sales_for_page("liverpool-v-tottenham-hotspur-english-premier-league-20261219", page("match-spurs.html.gz"))
check(info and info["short"] == "Tottenham" and info["home"] and info["comp"] == "Premier League", "Spurs header %r" % (info,))
check(info["ko"].astimezone(UTC) == dt.datetime(2026, 12, 19, 17, 30, tzinfo=UTC), "Spurs kick-off")
check(len(s) == 5, "Spurs has 5 dated sale cards (hospitality has no date), got %d" % len(s))
by = {x["opens"]: x for x in s}
check("2026-12-18T15:00:00Z" in by and "1+ home league credits" in by["2026-12-18T15:00:00Z"]["who"], "1+ credit sale at 3pm UK")
check(by["2026-12-18T11:00:00Z"]["note"] == "Buy online from 11am until 2.45pm Friday 18 December.", "sale window note")
check(all(x["match"] == "Tottenham (H), Premier League" for x in s), "match label")
check(not any(x["zero_credits"] for x in s), "no Spurs sale is open at 0 credits")
for x in s:
    check(re.fullmatch(r"[a-z0-9-]{1,60}", x["id"]), "id format %s" % x["id"])
    check(x["url"] == "https://www.liverpoolfc.com/tickets/match/liverpool-v-tottenham-hotspur-english-premier-league-20261219", "url")
_, s2 = c.sales_for_page("liverpool-v-tottenham-hotspur-english-premier-league-20261219", page("match-spurs.html.gz"))
check([x["id"] for x in s] == [x["id"] for x in s2], "ids stable between runs")
check(len({x["id"] for x in s}) == len(s), "ids unique")

# British Summer Time is handled (club times are UK local)
check(c.local_to_utc("2027-04-10T08:15") == dt.datetime(2027, 4, 10, 7, 15, tzinfo=UTC), "BST conversion")
check(c.local_to_utc("2027-01-10T08:15") == dt.datetime(2027, 1, 10, 8, 15, tzinfo=UTC), "GMT conversion")
check(c.local_to_utc("nonsense") is None, "bad date ignored")

info, s = c.sales_for_page("nottingham-forest-v-liverpool-english-fa-cup-20270109", page("match-forest-facup.html.gz"))
check(info["short"] == "Nottingham Forest" and not info["home"] and info["comp"] == "FA Cup", "FA Cup header")
check(len(s) == 4 and not any(x["zero_credits"] for x in s), "FA Cup away sales need credits")

info, s = c.sales_for_page("liverpool-v-crystal-palace-2026-27", page("match-palace.html.gz"))
reg = [x for x in s if x["zero_credits"]]
check(len(reg) == 1 and "Registration" in reg[0]["who"], "All Red registration ballot flagged as open at 0 credits")

# a real 0-credit route (18 Dec): register interest, then a first-come Additional Members Sale for those who registered
info, s = c.sales_for_page("liverpool-v-coventry-english-premier-league-20270201", page("match-coventry.html.gz"))
z = {x["opens"]: x for x in s if x["zero_credits"]}
check(sorted(z) == ["2026-12-16T11:00:00Z", "2026-12-23T11:00:00Z"], "Coventry: registration and sale open at 0 credits, got %s" % sorted(z))
check(z.get("2026-12-23T11:00:00Z", {}).get("who") == "Additional Members Sale, registered members only", "Coventry sale says registered members only")
check(not any(x["zero_credits"] for x in s if re.search(r"Local|Young Adult", x["who"])), "local and young adult ballots not flagged")
st = c.status_line(s, NOW)
check("Open to you at 0 credits: Additional Members Sale, registered members only" in st and "11am Wed 23 Dec" in st, "Coventry status: %s" % st)

info, s = c.sales_for_page("liverpool-champions-league-rc-lens-202627", page("match-lens.html.gz"))
check(info and info["comp"] == "Champions League" and s == [], "hospitality-only page gives no sales")

# --- zero-credit rules on wording the club uses
def card(title, who="", body=""): return {"key": "k", "title": title, "who": who, "body": body, "status": "on-sale-soon", "opens": "2027-01-05T08:15"}
yes = [card("General Sale", "Official Members and All Red Members"), card("Auto Cup Scheme Ballot", "All Red Members"),
       card("Register Interest", "All Red Members"), card("All Red Members Ticket Sale Registration", "Eligible All Red members"),
       card("Members Sale", "All Red Members with a Carabao Cup Home Credit Balance of 0 or more")]
no = [card("Additional Members Sale", "All Red Members with a Premier League Home Credit Balance of 1 or more who registered"),
      card("All Red Members who require a Wheelchair Bay"), card("Hospitality"), card("Young Adult Area Ballot", "All Red Members aged 17-24"),
      card("Local General Sale", "L postcode"), card("All Red Members", "Who have registered and who are successful in the ballot"),
      card("Season Ticket Holders"), card("Members Sale", "", "Only All Red Members with 2 or more away credits")]
for x in yes: check(c.zero_credits(x), "should be open at 0 credits: %s / %s" % (x["title"], x["who"]))
for x in no: check(not c.zero_credits(x), "should NOT be open at 0 credits: %s / %s" % (x["title"], x["who"]))

# --- merging into tickets.json
with tempfile.TemporaryDirectory() as tmp:
    tf = pathlib.Path(tmp) / "tickets.json"
    base = json.loads((T.parent / "modules/tickets/tickets.json").read_text())
    base["sales"] = [{"id": "hand-added", "match": "Cup (H)", "opens": "2026-12-30T10:00:00Z", "who": "x", "note": "", "url": "", "zero_credits": True},
                     {"id": "old-auto", "match": "Old (H)", "opens": "2026-12-01T10:00:00Z", "auto": True, "url": "u", "zero_credits": True},
                     {"id": "gone-auto", "match": "Gone (H)", "opens": "2026-12-28T10:00:00Z", "auto": True, "url": "https://www.liverpoolfc.com/tickets/match/gone", "zero_credits": False},
                     {"id": "down-auto", "match": "Down (A)", "opens": "2026-12-28T10:00:00Z", "auto": True, "url": "https://www.liverpoolfc.com/tickets/match/down", "zero_credits": True}]
    tf.write_text(json.dumps(base))
    t = c.update_tickets({"liverpool-v-tottenham-hotspur-english-premier-league-20261219": page("match-spurs.html.gz"), "down": None}, NOW, tf)
    ids = [x["id"] for x in t["sales"]]
    check("hand-added" in ids, "hand-added sale kept")
    check("down-auto" in ids, "sale kept when its page could not be fetched")
    check("gone-auto" not in ids, "auto sale dropped when the club removes it")
    check("old-auto" not in ids, "sales more than 2 days old dropped")
    check(sum(1 for x in t["sales"] if x.get("auto") and "tottenham" in x["id"]) == 4, "Spurs sales from the last 2 days kept")
    spurs = [f for f in t["fixtures"] if f.get("date") == "2026-12-19"]
    if spurs:
        check(spurs[0]["sale_status"].startswith("On now: Additional Members Sale, 3+ home league credits"), "fixture sale_status: %s" % spurs[0]["sale_status"])
        check("Nothing for 0 credits" in spurs[0]["sale_status"], "fixture says nothing for 0 credits")
    tf.write_text(json.dumps(t))
    t2 = c.update_tickets({"liverpool-v-tottenham-hotspur-english-premier-league-20261219": page("match-spurs.html.gz"), "down": None}, NOW + dt.timedelta(minutes=5), tf)
    check(json.dumps(t2, sort_keys=True) == json.dumps(t, sort_keys=True), "a second run an hour later with nothing new changes nothing")
    # build.py's filter accepts what we write
    for x in t["sales"]:
        if x.get("auto"): check(re.fullmatch(r"https://www\.liverpoolfc\.com/[^\s\"<>]*", x["url"]), "url passes build filter")

# --- hostile text from the page never gets through as markup
evil = {"key": "k", "title": "<script>alert(1)</script>General Sale", "who": "All Red <img src=x onerror=alert(1)>", "body": "", "status": "", "opens": ""}
w = c.compact_who(evil)
check("<" not in w and ">" not in w, "markup stripped from who: %s" % w)
check(c.clean("a\x00b\u2028c" + "x" * 500, 50).count("x") <= 50 and "\x00" not in c.clean("a\x00b"), "control chars stripped, length capped")

# --- TV channels from the fixtures page
cards = c.tv_from_fixtures(page("fixtures.html.gz"))
check(cards["2026-12-19"][1] == ["Sky Sports"], "Spurs on Sky Sports")
check(sorted(cards["2027-01-09"][1]) == ["BBC", "TNT Sports"], "FA Cup on BBC and TNT")
check(cards["2027-01-19"][1] == ["Amazon Prime Video"], "Inter on Prime Video")
check(cards["2027-01-30"][1] == ["TNT Sports"], "Everton on TNT")
check(cards["2027-01-02"][1] == [], "3pm Saturday has no broadcaster")
check(len(cards) >= 20, "whole season of fixture cards read (%d)" % len(cards))

data = {"watch": {"2026-12-05": {"tv": [], "ok": True}, "2027-01-27": {"tv": ["TNT Sports"], "ok": False, "note": "Expected"},
                  "2026-12-19": {"tv": ["Sky Sports"], "ok": True, "src": "https://www.liverpoolfc.com/news/x"}},
        "calendar": [{"date": "2027-01-27", "comp": "Champions League"}]}
n = c.update_watch(data, cards, NOW)
W = data["watch"]
check("2026-12-05" not in W, "old dates pruned")
check(W["2027-01-27"]["note"] == "Expected", "expected channel kept while the club names none")
check(W["2027-01-02"] == {"tv": [], "ok": True, "note": "3pm Saturday games are blacked out in the UK"}, "3pm Saturday blackout")
check(W["2027-01-30"] == {"tv": ["TNT Sports"], "ok": True, "src": "https://www.liverpoolfc.com/fixtures"}, "club channel confirmed")
check(W["2026-12-19"]["src"] == "https://www.liverpoolfc.com/fixtures", "club listing replaces article source")
check("2027-02-10" not in W, "midweek game with no channel stays TBC")
check("2027-04-17" not in W, "3pm Saturday more than five weeks away stays TBC (could still be picked for TV)")
check(c.update_watch(data, cards, NOW) == 0, "second run changes nothing")
check(not c.CHANNEL.fullmatch("<b>Sky</b>") and not c.CHANNEL.fullmatch("javascript:alert(1)//long-enough-to-matter"), "channel names whitelisted")

# the app reads w.tv as an array of strings
for d, v in W.items():
    check(isinstance(v.get("tv"), list) and all(isinstance(x, str) for x in v["tv"]), "watch[%s].tv is a list of strings" % d)

if fails: print("%d clubsite test(s) failed" % len(fails)); sys.exit(1)
print("clubsite ok")
