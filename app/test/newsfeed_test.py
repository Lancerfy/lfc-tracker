"""Tests for newsfeed.py against saved copies of the real feeds (18 Dec 2026), in a scratch copy of the app data.
Run: python3 -I test/newsfeed_test.py"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, hashlib, re

APP = pathlib.Path(__file__).resolve().parent.parent
SAMPLES = APP / "test" / "news-samples"
NOW = "2026-12-18T02:30:00Z"
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok: fails.append(what)


def setup(samples=SAMPLES):
    w = pathlib.Path(tempfile.mkdtemp())
    shutil.copy(APP / "newsfeed.py", w)
    shutil.copy(APP / "data.json", w)
    shutil.copytree(APP / "modules", w / "modules")
    return w


def run(w, samples=SAMPLES, now=NOW):
    r = subprocess.run([sys.executable, "-I", str(w / "newsfeed.py")], capture_output=True, text=True,
                       env={**os.environ, "NEWSFEED_SAMPLES": str(samples), "NEWSFEED_NOW": now}, timeout=60)
    if r.returncode: print(r.stdout, r.stderr)
    return r


def load(w): return json.loads((w / "data.json").read_text()), json.loads((w / "modules/rumours/rumours.json").read_text())


orig_d, orig_r = load(APP)
hand_news = [n for n in orig_d["news"] if not n.get("auto")]
hand_rum = [r for r in orig_r["rumours"] if not r.get("auto")]

# 1. normal run
w = setup()
r = run(w)
check(r.returncode == 0, "runs cleanly")
d, rm = load(w)
news = d["news"]
auto = [n for n in news if n.get("auto")]
check(len(news) <= 30, f"news capped at 30 ({len(news)})")
check(len({n["src"] for n in auto}) >= 5, f"headlines from 5+ outlets ({sorted({n['src'] for n in auto})})")
check(all(re.fullmatch(r"https://(www\.liverpoolfc\.com|www\.bbc\.co\.uk|www\.skysports\.com|www\.nytimes\.com|www\.espn\.com|www\.espn\.co\.uk|www\.liverpoolecho\.co\.uk)/\S*", n["url"]) for n in auto), "every news link is https on the outlet's own site")
check(all(n["title"] and "<" not in n["title"] + n["body"] for n in news), "no markup in titles or summaries")
check(all(isinstance(n.get("tier"), int) and 1 <= n["tier"] <= 3 for n in auto), "every headline has a tier the app can show")
draw = [n for n in news if re.search(r"semi", n["title"], re.I) and re.search(r"draw|palace|confirmed", n["title"], re.I)]
check(len(draw) <= 2, f"same story from several outlets shown once or twice, not {len(draw)} times")
check(not any(re.search(r"ugliest|sweater|darts|FPL|predictions", n["title"], re.I) for n in news), "off-topic items filtered out")
check(sum(1 for n in auto if n["src"] == "Liverpool Echo") <= 3, "local paper capped at 3")
kept = [n for n in news if not n.get("auto")]
check(all(h in hand_news for h in kept) and len(kept) >= 1, "hand-written news kept unchanged")
fx = next((n for n in news if "fa-cup-tie-ticket-details" in n["url"]), None)
check(fx is None or (fx["body"].startswith("Away ticket details") and fx["date"] == "17 Dec"), "club article summary and date read from its page")
check([n.get("ts") or "" for n in auto] == sorted([n.get("ts") or "" for n in auto], reverse=True), "automatic headlines newest first")

ar = [x for x in rm["rumours"] if x.get("auto")]
strip = lambda r: {k: v for k, v in r.items() if k not in ("show_in_app", "superseded")}
check([strip(x) for x in rm["rumours"] if not x.get("auto")] == [strip(x) for x in hand_rum], "hand-checked rumours untouched (only hidden when a newer report replaces them)")
check(0 < len(ar) <= 12, f"some automatic rumours found ({len(ar)})")
shown = [x for x in rm["rumours"] if x.get("show_in_app")]
lasts = [str(x.get("player") or "").split()[-1].lower() for x in shown if x.get("player")]
check(len(lasts) == len(set(lasts)), "no player shown twice (hand-checked and automatic)")
check(not any(x["player"].startswith("Trent") for x in ar), "a hand-checked denial is never replaced by a fan-site rerun")
check(all(isinstance(x["score"], int) and 0 <= x["score"] <= 100 and x["show_in_app"] == (x["score"] >= 60 and x["status"] != "denied") for x in ar), "scores 0-100 and shown only at 60+")
check(all(l["url"].startswith("https://") for x in ar for l in x["links"]), "rumour links are https")
check(all(x["status"] in ("interest", "single_source", "denied") and "not yet checked by hand" in x["verdict"] or x["status"] == "denied" for x in ar), "automatic rumours say they're unchecked")
check(not any(x["player"] == "Van Dijk" and x["show_in_app"] for x in ar), "Van Dijk's 'impossible' exit, seen only on fan sites, is never shown as a rumour")
check(not any(x["player"] in ("Irishman", "Fifa", "Steven Gerrard", "Slot", "Pedro Marques") for x in ar), "no pundits, staff or non-names as players")
check(all(x["original_source"] != "fan_sites" for x in ar), "fan sites never the credited source")

# 2. second run changes nothing
before = (w / "data.json").read_text(), (w / "modules/rumours/rumours.json").read_text()
run(w)
check(before == ((w / "data.json").read_text(), (w / "modules/rumours/rumours.json").read_text()), "a second run with the same feeds changes nothing")
shutil.rmtree(w)

# 2b. starting from yesterday's automatic items (as in the daily job), repeat runs settle and stay the same
w = setup()
run(w, now="2026-12-17T06:00:00Z"); run(w)
before = (w / "data.json").read_text(), (w / "modules/rumours/rumours.json").read_text()
run(w, now="2026-12-18T04:30:00Z")
check(before == ((w / "data.json").read_text(), (w / "modules/rumours/rumours.json").read_text()), "repeat runs on top of earlier automatic items change nothing")
shutil.rmtree(w)

# 3. every source down: nothing changes
w = setup(); empty = pathlib.Path(tempfile.mkdtemp())
r = run(w, samples=empty)
d2, r2 = load(w)
check(r.returncode == 0 and d2["news"] == orig_d["news"] and r2 == orig_r, "all feeds down: news and rumours left as they were")
shutil.rmtree(w)

# 4. hostile feed: markup, scripts and javascript: links are stripped or dropped
w = setup(); hostile = pathlib.Path(tempfile.mkdtemp())
for f in SAMPLES.iterdir(): shutil.copy(f, hostile)
sky = "https://www.skysports.com/rss/11669"
evil = ('<rss><channel><item><title><![CDATA[Liverpool <script>alert(1)</script> sign <img src=x onerror=alert(2)> Joe Bloggs]]></title>'
        '<description>&lt;b&gt;bold&lt;/b&gt; Liverpool bid</description><link>https://www.skysports.com/football/news/1/2/x</link>'
        '<pubDate>Thu, 17 Dec 2026 20:00:00 GMT</pubDate></item>'
        '<item><title>Liverpool target Evil Link</title><link>javascript:alert(3)</link><pubDate>Thu, 17 Dec 2026 20:00:00 GMT</pubDate></item>'
        '<item><title>Liverpool sign Off Site</title><link>https://evil.example/x</link><pubDate>Thu, 17 Dec 2026 20:00:00 GMT</pubDate></item>'
        '</channel></rss>')
(hostile / (hashlib.sha256(sky.encode()).hexdigest()[:16] + ".txt")).write_text(evil)
run(w, samples=hostile)
txt = (w / "data.json").read_text() + (w / "modules/rumours/rumours.json").read_text()
check("<script" not in txt and "onerror" not in txt and "<b>" not in txt, "markup from a feed is stripped")
check("javascript:" not in txt and "evil.example" not in txt, "unsafe and off-site links dropped")
shutil.rmtree(w)

# 5. three weeks later: hand-written news ages out, old hand rumours hidden but kept
w = setup()
run(w, now="2027-01-10T08:00:00Z")
d3, r3 = load(w)
check(not any(not n.get("auto") for n in d3["news"]), "hand-written news older than 14 days ages out")
check(len([x for x in r3["rumours"] if not x.get("auto")]) == len(hand_rum), "hand-checked rumours are never deleted")
shutil.rmtree(w)

# 6. replay of a miss (18-19 Dec 2026): Gazzetta reported Chiesa wanting a January exit, relayed in English by
# Football Italia. The only rumour about him was an old, hidden hand-checked one, which used to block every new
# report about the same player, and outgoing stories had no Google News search of their own.
sys.path.insert(0, str(APP)); import newsfeed as nf
w = setup(); replay = pathlib.Path(tempfile.mkdtemp())
for f in SAMPLES.iterdir(): shutil.copy(f, replay)
rf = w / "modules/rumours/rumours.json"; rmj = json.loads(rf.read_text())
for x in rmj["rumours"]:
    if x.get("id") == "chiesa_out":     # as it stood before the fix: unsourced, 35, hidden
        x.update(status="unsourced", original_source="footballtransfers", date="2026-12-15", score=35, show_in_app=False)
rf.write_text(json.dumps(rmj, ensure_ascii=False, indent=1))
def gn_item(title, outlet, when):
    return (f"<item><title>{title} - {outlet}</title><link>https://news.google.com/rss/articles/CBMi{abs(hash(title))}</link>"
            f"<pubDate>{when}</pubDate><source url=\"https://example.org\">{outlet}</source></item>")
q_out = nf.GN_QUERIES[1]
gn = nf.GN + re.sub(r"[^A-Za-z0-9:]", lambda m: "%%%02X" % ord(m.group()), q_out)
(replay / (hashlib.sha256(gn.encode()).hexdigest()[:16] + ".txt")).write_text("<rss><channel>" + "".join([
    gn_item("Chiesa eyes January Liverpool exit but Serie A return not his only option", "Football Italia", "Fri, 18 Dec 2026 12:12:00 GMT"),
    gn_item("Liverpool star has had enough and decides to leave in January", "FootballTransfers.com", "Fri, 18 Dec 2026 12:54:00 GMT"),
    gn_item("Two-goal Gakpo offers Liverpool timely reminder of quality", "Liverpool Echo", "Sat, 19 Dec 2026 08:00:00 GMT"),
]) + "</channel></rss>")
run(w, samples=replay, now="2026-12-19T06:00:00Z")
rmr = json.loads(rf.read_text())
ch = [x for x in rmr["rumours"] if x.get("auto") and "Chiesa" in x["player"]]
check(len(ch) == 1 and ch[0]["direction"] == "out" and ch[0]["show_in_app"] and ch[0]["score"] >= 60,
      f"replay: Chiesa's January exit is picked up as an outgoing rumour and shown ({[(x['score'], x['direction']) for x in ch]})")
check(bool(ch) and ch[0]["original_source"] == "football_italia" and ch[0]["verdict"].startswith("Exit talk"), "replay: credited to Football Italia (relaying Gazzetta) and described as exit talk")
check(not any(x.get("auto") and x["player"] == "Gakpo" for x in rmr["rumours"]), "replay: 'Gakpo offers a reminder of quality' is not a transfer story")
check(not any(x.get("auto") and "star" in x["player"].lower() for x in rmr["rumours"]), "replay: a headline with no player name is skipped")
# once a shown, current hand-checked rumour exists, the same report does not duplicate it
x = next(x for x in rmj["rumours"] if x.get("id") == "chiesa_out")
x.update(status="single_source", original_source="gazzetta", date="2026-12-18", score=70, show_in_app=True)
rmj["rumours"] = [r for r in rmj["rumours"]]; rf.write_text(json.dumps(rmj, ensure_ascii=False, indent=1))
run(w, samples=replay, now="2026-12-19T06:00:00Z")
rmr = json.loads(rf.read_text())
check(not any(x.get("auto") and "Chiesa" in x["player"] for x in rmr["rumours"]) and next(x for x in rmr["rumours"] if x.get("id") == "chiesa_out")["show_in_app"],
      "replay: a current hand-checked rumour still holds back a weaker repeat of the same story")
shutil.rmtree(w); shutil.rmtree(replay)

# 7. source scores: Transfer News Live is rated low and never shown on its own; Gazzetta is recognised by name
src = orig_r["sources"]
tnl = next((s for s in src if s["id"] == "transfer_news_live"), None)
check(tnl is not None and tnl["score"] < 60 and tnl.get("notes"), "Transfer News Live has a credibility score, below the 60 needed to show")
t0 = nf.parse_time("2026-12-19T06:00:00Z")
c = nf.credit({"title": "Chiesa wants Liverpool exit, says Transfer News Live", "body": "", "src": "Liverpool Echo", "by": "", "t": t0}, src)
check(c is not None and c[0] == "transfer_news_live" and c[2] < 60, f"a story credited to Transfer News Live scores low ({c})")
c = nf.credit({"title": "Chiesa set to leave Liverpool in January, Gazzetta reports", "body": "", "src": "Mirror", "by": "", "t": t0, "via_google": True}, src)
check(c is not None and c[0] == "gazzetta" and c[2] == 60, f"Gazzetta named in a second-hand headline: its score less 10 ({c})")

# 8. only real transfer rumours: no coaches, interviews, punditry, former players or the club itself.
# Headlines that reached the Rumours tab on 20 Dec, with what should happen to each.
now8 = nf.parse_time("2026-12-20T20:00:00Z")
cases = [
    ("Roberto De Zerbi drops cryptic hint about Tottenham interest in Liverpool star", "Liverpool Echo", False, None),
    ("Andy Robertson offers Liverpool contract hint and explains 'different factors' behind exit", "Liverpool Echo", False, None),
    ("Araujo opens up on Barca struggles, sleeping tablets and Reds move", "BBC Sport", False, None),
    ("National media highlight Liverpool's 'odd reality' as Cody Gakpo transfer point made", "Liverpool Echo", False, None),
    ("Andoni Iraola makes Cody Gakpo admission as he sidesteps Liverpool transfer question", "Liverpool Echo", False, None),
    ("Andoni Iraola on what made Liverpool change Trey Nyoni plan before £30m interest", "Liverpool Echo", False, None),
    ("Transfer rumors, news: Real Madrid eye Liverpool's Szoboszlai", "ESPN", False, "Szoboszlai"),
    ("James McConnell admits he may leave Liverpool in search of more playing time", "ESPN", False, "McConnell"),
    ("Fabrizio Romano reveals the truth behind Rio Ngumoha's potential Liverpool exit", "Anfield Index", True, None),    # fan site
    ("Alisson has 'good chance' to stay at Liverpool beyond this season despite Inter links — Romano", "Tribuna.com", True, None),  # aggregator
    ("Andy Robertson open to a sensational return to Liverpool in January", "The Athletic", False, "Robertson"),
]
items8 = [{"title": t, "body": "", "url": f"https://www.espn.com/x{i}", "src": src, "t": now8, "by": "", "via_google": g, "liverpool_feed": not g}
          for i, (t, src, g, _) in enumerate(cases)]
rm8 = dict(orig_r, rumours=[r for r in orig_r["rumours"] if not r.get("auto")])
got = {r["headline"]: r["player"] for r in nf.build_rumours(items8, rm8, orig_d, now8)}
for t, _, _, want in cases:
    who = got.get(t)
    check((who is None) if want is None else (who is not None and who.endswith(want)),
          f"rumours: {'dropped' if want is None else 'kept as ' + want}: {t[:60]}")
# 9. 23 Dec: false rumours found in the live tab, and genuine ones that must still come through
cases = [
    ("Alexander Isak needs 'killer move' as Liverpool striker urged to follow Florian Wirtz - 'seems to stop'", "Liverpool Echo", False, None),
    ("Bye-bye Barcola: Fabrizio Romano confirms Liverpool talks to sign Real Madrid star", "Football FanCast", True, None),
    ("Liverpool in talks to sign Real Madrid star as Barcola faces battle for his place", "Mirror", True, None),
    ("Liverpool: Romano reveals Van Dijk's 'first choice' option as Barcelona decide on January deal", "Football365", True, None),
    ("Trey Nyoni signs new Liverpool contract through June 2032, Romano reports", "Digg", True, None),
    ("Liverpool sent January midfield transfer warning as Trey Nyoni situation changes", "Liverpool Echo", False, None),
    ("Federico Chiesa has decided to leave Liverpool in the January transfer window", "Daily Mirror", True, None),   # no rated reporter named
    ("Federico Chiesa ready to leave Liverpool in January as Fabrizio Romano confirms Serie A priority", "Mirror", True, "Chiesa"),
    ("Liverpool latest: Bayern target Ngumoha provides update on his future", "Sky Sports", False, "Ngumoha"),
    ("Rio Ngumoha facing decision over Liverpool ambition as contract clock ticks", "Liverpool Echo", False, "Ngumoha"),
    ("Transfer rumors, news: Real Madrid eye Liverpool's Szoboszlai", "ESPN", False, "Szoboszlai"),
    ("Liverpool make contact over Bournemouth midfielder Alex Scott", "The Athletic", False, "Scott"),
]
items9 = [{"title": t, "body": "", "url": f"https://www.espn.com/y{i}", "src": src, "t": now8, "by": "", "via_google": g, "liverpool_feed": not g}
          for i, (t, src, g, _) in enumerate(cases)]
rm9 = dict(orig_r, rumours=[r for r in orig_r["rumours"] if not r.get("auto") and r.get("player") not in ("Alex Scott", "Federico Chiesa")])
got = {}
for r in nf.build_rumours(items9, rm9, orig_d, now8):
    for l in r["links"]: got[l["title"].split(": ", 1)[-1]] = r["player"]
    got[r["headline"]] = r["player"]
for t, _, _, want in cases:
    who = got.get(t)
    check((who is None) if want is None else (who is not None and who.endswith(want)),
          f"rumours 23 Dec: {'dropped' if want is None else 'kept as ' + want}: {t[:60]}")

check(all(str(r.get("player") or "").strip() for r in orig_r["rumours"]), "every rumour in the file names a player (the club is never a rumour)")
w = setup(); rf = w / "modules/rumours/rumours.json"; rmj = json.loads(rf.read_text())
rmj["rumours"].append({"id": "club_quote", "player": None, "status": "on_record", "score": 100, "show_in_app": True, "headline": "Iraola: the club is working on the January market"})
rf.write_text(json.dumps(rmj, ensure_ascii=False, indent=1)); run(w)
check(not any(r.get("show_in_app") and not r.get("player") for r in json.loads(rf.read_text())["rumours"]), "a rumour with no player is hidden by the daily run")
shutil.rmtree(w)

print("NEWSFEED TESTS", "FAILED: " + "; ".join(fails) if fails else "OK")
sys.exit(1 if fails else 0)
