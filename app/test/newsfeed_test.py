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
check([x for x in rm["rumours"] if not x.get("auto")] == hand_rum, "hand-checked rumours untouched")
check(0 < len(ar) <= 12, f"some automatic rumours found ({len(ar)})")
hand_last = {str(x.get("player") or "").split()[-1].lower() for x in hand_rum if x.get("player")}
check(not any(x["player"].split()[-1].lower() in hand_last for x in ar), "no duplicates of hand-checked rumours")
check(all(isinstance(x["score"], int) and 0 <= x["score"] <= 100 and x["show_in_app"] == (x["score"] >= 60 and x["status"] != "denied") for x in ar), "scores 0-100 and shown only at 60+")
check(all(l["url"].startswith("https://") for x in ar for l in x["links"]), "rumour links are https")
check(all(x["status"] in ("interest", "single_source", "denied") and "not yet checked by hand" in x["verdict"] or x["status"] == "denied" for x in ar), "automatic rumours say they're unchecked")
vd = next((x for x in ar if x["player"] == "Van Dijk"), None)
check(vd is not None and vd["status"] == "denied" and vd["original_source"] == "romano" and vd["score"] == 75, "Romano via a fan site: credited to Romano, -10, 'impossible' marked as played down")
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

print("NEWSFEED TESTS", "FAILED: " + "; ".join(fails) if fails else "OK")
sys.exit(1 if fails else 0)
