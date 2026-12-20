"""Build index.html from template.html + data.json, and write db_payload.json
(the {updated, json} document for the artifact db at feed/latest)."""
import json, pathlib, re
d = pathlib.Path(__file__).parent
data = json.loads((d / "data.json").read_text())
mf = d / "model.json"
if mf.exists(): data["model"] = json.loads(mf.read_text())
pf = d / "projections.json"
if pf.exists(): data["proj"] = json.loads(pf.read_text())
of_ = d / "oppauto.json"
if of_.exists(): data["oppAuto"] = json.loads(of_.read_text())
sf = d / "stats.json"
if sf.exists(): data["season"] = json.loads(sf.read_text())
rf = d / "ratings.json"
if rf.exists(): data["ratings"] = json.loads(rf.read_text())
ac = d / "academy.json"
if ac.exists(): data["academy"] = json.loads(ac.read_text())
mr = d / "reports.json"
if mr.exists():
    _r = json.loads(mr.read_text())
    _r["games"] = [g for g in _r.get("games") or [] if isinstance(g, dict) and re.fullmatch(r"\d{1,12}", str(g.get("id", ""))) and isinstance(g.get("ev"), list)][:60]
    data["reports"] = _r
mods = d / "modules" if (d / "modules").exists() else d.parent / "liverpool-modules"
# "Updated" = when any data in the app last changed (team news, model, projections or helper research)
import datetime as _dt
from zoneinfo import ZoneInfo as _Z
def _t(v):
    try: x = _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError: return None
    return x if x.tzinfo else x.replace(tzinfo=_dt.timezone.utc)
_stamps = [_t(data.get("updated")), _t((data.get("model") or {}).get("updated")), _t((data.get("proj") or {}).get("updated")), _t((data.get("oppAuto") or {}).get("updated"))]
for _rel in ("opponents/opponents.json", "rumours/rumours.json", "tickets/tickets.json"):
    _f = mods / _rel
    if _f.exists(): _stamps.append(_t(json.loads(_f.read_text()).get("updated")))
_last = max(x for x in _stamps if x)
data["updated"] = _last.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
_uk = _last.astimezone(_Z("Europe/London"))
data["updatedLabel"] = _uk.strftime("%a %-d %b, ") + _uk.strftime("%-I:%M%p").lower()
_pc = d / "push" / "config.json"
_push = None
if _pc.exists():
    _u = str(json.loads(_pc.read_text()).get("url", "")).rstrip("/")
    if re.fullmatch(r"https://[a-z0-9-]+(\.[a-z0-9-]+)*\.workers\.dev", _u): _push = data["pushService"] = _u
base = json.loads(json.dumps(data))

for key, rel in [("opponents", "opponents/opponents.json"), ("rumourModule", "rumours/rumours.json"), ("ticketModule", "tickets/tickets.json"), ("transferModule", "transfers/transfers.json")]:
    f = mods / rel
    if f.exists():
        data[key] = json.loads(f.read_text())
import re
def clean(x):
    # Leave out routes the member can't use (Young Adult Area, local-postcode ballots) and talk to "you".
    if isinstance(x, str):
        x = re.sub(r"\s*If \w+ (is 17[–-]24|has an L postcode)[^.]*\.(\s*\([^)]*\))?[^.]*?(?=\s|$)", "", x)
        x = re.sub(r"\s*Plus a [^.]*Local General[^.]*\.", "", x)
        x = re.sub(r",? plus a Local General ballot for L postcodes", "", x)
        return x.strip()
    if isinstance(x, list): return [clean(i) for i in x]
    if isinstance(x, dict): return {k: clean(v) for k, v in x.items()}
    return x
tm = data.get("ticketModule")
if tm:
    tm["routes_for_zero_credits_ranked"] = [r for r in tm.get("routes_for_zero_credits_ranked", []) if not re.search(r"Young Adult|Local", r.get("route", ""))]
    for i, r in enumerate(tm["routes_for_zero_credits_ranked"], 1): r["rank"] = i
    tm["key_dates_to_alert"] = [k for k in tm.get("key_dates_to_alert", []) if "L postcode" not in k.get("what", "")]
    for f in tm.get("fixtures", []):
        if re.search(r"L postcode|Local General", f.get("what_to_watch", "")) and f.get("chance_at_0_credits") == "low":
            f["chance_at_0_credits"] = "none"
    if data.get("ticketBottom"): tm["bottom_line"] = data["ticketBottom"]
    data["ticketModule"] = clean({k: tm[k] for k in ("updated", "bottom_line", "routes_for_zero_credits_ranked", "key_dates_to_alert", "fixtures", "conditional_fixtures") if k in tm})
if data.get("rumourModule"):
    data["rumourModule"] = clean(data["rumourModule"])
# Ticket sales a member with 0 credits can get into, for the sale alerts (Worker) and the Fixtures tab
_sales = []
_tf = mods / "tickets/tickets.json"
if _tf.exists():
    _now = _dt.datetime.now(_dt.timezone.utc)
    for x in json.loads(_tf.read_text()).get("sales", []) or []:
        if not isinstance(x, dict) or x.get("zero_credits") is not True: continue
        o = _t(x.get("opens"))
        if not o or not re.fullmatch(r"[a-z0-9-]{1,60}", str(x.get("id", ""))) or not str(x.get("match", "")).strip(): continue
        if o < _now - _dt.timedelta(days=1): continue
        u = str(x.get("url", ""))
        _sales.append({"id": x["id"], "match": str(x["match"])[:80], "opens": o.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "who": clean(str(x.get("who", "")))[:120], "note": clean(str(x.get("note", "")))[:160],
                       "url": u if re.fullmatch(r"https://www\.liverpoolfc\.com/[^\s\"<>]*", u) else ""})
data["ticketSales"] = sorted(_sales, key=lambda x: x["opens"])
seed = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
html = (d / "template.html").read_text().replace("__SEED__", seed)
html = html.replace("__BUILD__", _dt.datetime.now(_dt.timezone.utc).astimezone(_Z("Europe/London")).strftime("%-d %b %H:%M"))
(d / "index.html").write_text(html)
# Standalone site (GitHub Pages): same page plus app manifest; daily data in data.json next to it
site = d / "site"; site.mkdir(exist_ok=True)
head = '<link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="apple-touch-icon.png"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="LFC Tracker">'
import hashlib, base64
hashes = " ".join("'sha256-%s'" % base64.b64encode(hashlib.sha256(m.encode()).digest()).decode() for m in re.findall(r"<script>(.*?)</script>", html, re.S))
csp = ("default-src 'none'; script-src " + hashes + "; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' data:; connect-src 'self' https://site.api.espn.com" + (" " + _push if _push else "") + "; manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'")
head = '<meta http-equiv="Content-Security-Policy" content="' + csp + '"><meta name="referrer" content="strict-origin-when-cross-origin">' + head
(site / "index.html").write_text(html.replace("</title>", "</title>" + head, 1))
(site / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
(site / ".nojekyll").write_text("")
# Calendar feed: every remaining fixture with the UK TV channel, for phones to subscribe to (webcal://)
import sys as _sys; _sys.path.insert(0, str(d)); import ics as _ics
(site / "fixtures.ics").write_text(_ics.make(data.get("calendar"), data.get("watch")), newline="")
# Offline support: keep the last good page and data so the app opens with no signal
ver = hashlib.sha256(html.encode()).hexdigest()[:10]
(site / "sw.js").write_text((d / "sw.template.js").read_text().replace("__VER__", ver))
(d / "db_payload.json").write_text(json.dumps({"updated": base["updated"], "json": json.dumps(base, ensure_ascii=False, separators=(",", ":"))}, ensure_ascii=False))
print("built", len(seed), "bytes of data")
