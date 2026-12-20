"""Tests for the plain-code jobs that replaced the Claude research run: sky.py (Sky Sports kick-off times and line-ups),
ticketsync.py (ticket list follows ESPN's fixtures) and bignews.py (the "Big news" alert from club announcements).
Also checks nothing in the app still depends on the research run. No network."""
import copy, gzip, json, sys, datetime as dt
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sky as S, ticketsync as T, bignews as B
A = Path(__file__).resolve().parent.parent
SK = Path(__file__).parent / "sky"
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 20, 20, 30, tzinfo=UTC)

# --- Sky Sports ---
ms = S.parse_matches(gzip.open(SK / "scores-fixtures.html.gz", "rt").read(), NOW)
spurs = next(m for m in ms if "Tottenham" in m["opp"])
assert (spurs["gf"], spurs["ga"], spurs["state"], spurs["home"]) == (2, 1, "post", True) and spurs["ko"] == dt.datetime(2026, 12, 19, 17, 30, tzinfo=UTC), spurs
hull = next(m for m in ms if m["opp"] == "Hull City"); assert hull["state"] == "pre" and hull["ko"] == dt.datetime(2026, 12, 26, 17, 30, tzinfo=UTC)
assert S.when("Saturday 2nd January", "15:00", NOW) == dt.datetime(2027, 1, 2, 15, 0, tzinfo=UTC), "year rolls over"
assert S.when("Saturday 4th April", "15:00", dt.datetime(2027, 3, 1, tzinfo=UTC)) == dt.datetime(2027, 4, 4, 14, 0, tzinfo=UTC), "BST"
l = S.parse_lineup(gzip.open(SK / "teams-spurs.html.gz", "rt").read())
assert l["xi"][0] == "Alisson Becker" and len(l["xi"]) == 11 and "Federico Chiesa" in l["subs"], l
assert S.parse_lineup(gzip.open(SK / "teams-hull-before.html.gz", "rt").read()) is None
assert S.parse_matches("<html>nothing</html>", NOW) == [] and S.parse_lineup("") is None
# kick-off time: Sky's UK time wins when ESPN differs
data = {"calendar": [{"id": "401878733", "ko": "2026-12-26T15:00:00Z", "opp": "Hull City", "tbc": True}],
        "fixtures": [{"id": "hull", "ko": "2026-12-26T15:00:00Z", "date": "2026-12-26", "sub": "Sat 26 Dec, 3pm · PL", "meta": ["Away", "Premier League", "Saturday 26 December, 3pm UK"], "espn": {"id": "401878733"}}]}
ch = S.sync_times(data, ms, NOW)
assert ch and data["calendar"][0]["ko"] == "2026-12-26T17:30:00Z" and data["calendar"][0]["tbc"] is False, data
f = data["fixtures"][0]; assert f["ko"] == "2026-12-26T17:30:00Z" and f["sub"] == "Sat 26 Dec, 5:30pm · PL" and "5:30pm" in f["meta"][2], f
assert S.sync_times(data, ms, NOW) == [], "already right: no change"
assert S.sync_times({"calendar": [{"id": "1", "ko": "2026-12-26T17:30:00Z", "opp": "Everton"}]}, ms, NOW) == [], "different opponent untouched"

# --- tickets follow ESPN ---
t = {"fixtures": [{"date": "2027-01-11", "date_label": "w/c 11 Jan", "kickoff_uk": "Date TBC", "opponent": "Crystal Palace", "venue": "H", "kickoff_confirmed": True, "sale_status": "hand note"},
                  {"date": "2027-01-19", "kickoff_uk": "20:00", "opponent": "Inter Milan", "venue": "A", "kickoff_confirmed": True},
                  {"date": "2027-02-06", "kickoff_uk": "15:00", "opponent": "Arsenal", "venue": "A", "kickoff_confirmed": False}],
     "key_dates_to_alert": [{"date": "2026-12-01", "what": "old"}, {"date": "2027-06-01", "what": "new"}],
     "conditional_fixtures": [{"event": "Old final", "dates": "Sun 15 Nov 2026"}, {"event": "Final", "dates": "Sun 21 Mar 2027"}]}
cal = [{"id": "1", "ko": "2027-01-12T20:00:00Z", "opp": "Crystal Palace", "ha": "H", "comp": "Carabao Cup", "tbc": True},
       {"id": "2", "ko": "2027-01-20T20:00:00Z", "opp": "Internazionale", "ha": "A", "comp": "Champions League", "tbc": False},
       {"id": "3", "ko": "2027-02-06T15:00:00Z", "opp": "Arsenal", "ha": "A", "comp": "Premier League", "tbc": False},
       {"id": "4", "ko": "2027-02-14T16:00:00Z", "opp": "Brighton & Hove Albion", "ha": "H", "comp": "FA Cup", "tbc": False}]
assert T.sync(t, cal, dt.date(2026, 12, 20))
fx = {x["opponent"]: x for x in t["fixtures"]}
assert fx["Crystal Palace"]["date"] == "2027-01-12" and fx["Crystal Palace"]["date_label"] == "w/c 11 Jan" and fx["Crystal Palace"]["sale_status"] == "hand note", "TBC tie keeps its week label and notes"
assert fx["Inter Milan"]["date"] == "2027-01-20" and fx["Inter Milan"]["kickoff_uk"] == "20:00", "moved game follows ESPN"
assert fx["Arsenal"]["kickoff_confirmed"] is False, "placeholder Saturday 3pm stays unconfirmed"
new = fx["Brighton & Hove Albion"]; assert new["auto"] and new["chance_at_0_credits"] == "low" and new["kickoff_uk"] == "16:00" and new["buy_url"].startswith("https://www.liverpoolfc.com/"), "new cup tie added"
assert [k["what"] for k in t["key_dates_to_alert"]] == ["new"] and [c["event"] for c in t["conditional_fixtures"]] == ["Final"], "past dates dropped"
assert not T.sync(t, cal, dt.date(2026, 12, 20)), "second run changes nothing"
real = json.loads((A / "modules/tickets/tickets.json").read_text()); rd = json.loads((A / "data.json").read_text())
T.sync(real, rd.get("calendar"), dt.date(2026, 12, 20))
dates = {x["date"] for x in real["fixtures"]}
for c in rd.get("calendar") or []:
    assert any(abs((dt.date.fromisoformat(d) - dt.date.fromisoformat(c["ko"][:10])).days) <= 1 for d in dates), ("every ESPN game is on the ticket list", c)

# --- big news alert ---
def n(title, hours=1, src="Liverpool FC", url="https://www.liverpoolfc.com/news/x"):
    return {"title": title, "src": src, "url": url + str(abs(hash(title))), "ts": (NOW - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"), "body": "b"}
assert B.pick([n("Liverpool complete signing of Endrick")], NOW)["url"] == "#news"
assert B.pick([n("Curtis Jones signs new contract")], NOW)
for bad in ["Liverpool make fresh approach to sign Real Madrid star Endrick", "Liverpool FC Women complete signing of X", "Ex-Red joins Celtic", "Who could join Liverpool?"]:
    assert B.pick([n(bad)], NOW) is None, bad
assert B.pick([n("Endrick joins Liverpool", src="Liverpool Echo")], NOW) is None, "club's own site only"
assert B.pick([n("Endrick joins Liverpool", hours=30)], NOW) is None, "last 24 hours only"
a, b = B.pick([n("Endrick joins Liverpool")], NOW), B.pick([n("Endrick joins Liverpool")], NOW); assert a["id"] == b["id"], "same story, same id: sent once"

# --- nothing depends on the research run any more ---
assert not (A / "watchdog.py").exists(), "watchdog removed"
wf = (A.parent / ".github/workflows/daily.yml").read_text()
assert "watchdog" not in wf and "Research run" not in wf and "ticketsync.py" in wf and "bignews.py" in wf and "sky.py" in wf
tpl = (A / "template.html").read_text()
assert "what Iraola has said" not in tpl and "squawka" not in tpl.lower() and "press conference" not in tpl.split("<footer")[1].lower(), "no hand-written sources footer"
print("AUTOMATION PASS")
