"""News headlines and transfer rumours for the app, in plain code (no AI). Run by the daily GitHub job.

News: Liverpool headlines from the club, BBC Sport, Sky Sports, The Athletic, ESPN and the Liverpool Echo,
each with a link. Only stories about Liverpool are kept; the same story from several outlets is shown once,
from the most trusted outlet. They go into data.json "news" next to any hand-written items (which are kept
for 14 days, then age out), newest first.

Rumours: transfer stories from those outlets, Fabrizio Romano's YouTube channel and Google News (only where
a headline credits a named reporter, so fan sites count only through the original source). Each story is
scored by the reporter or outlet it comes from, using the scores in modules/rumours/rumours.json
(+5 for each other reliable source, -10 when only seen second-hand), grouped by player and written into
that file's "rumours" with auto: true. Hand-checked rumours are never changed or duplicated; ones older
than 45 days are hidden behind "show weaker rumours".

Everything read from the web is untrusted text: tags stripped, lengths capped, only https links on the
outlets' own sites kept. If a source fails, the rest still run and the last good items are kept.
Run: python3 -I newsfeed.py   (NEWSFEED_SAMPLES=<dir> reads saved pages instead of the web, for tests)
"""
import json, os, pathlib, re, html, hashlib, subprocess, unicodedata, datetime as dt
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

D = pathlib.Path(__file__).parent
UK = ZoneInfo("Europe/London")
UA = "Mozilla/5.0 (compatible; lfc-tracker; +https://lancerfy.github.io/lfc-tracker/)"
LFC = "https://www.liverpoolfc.com"
ROMANO_YT = "UCX1em-uaFMS02Rrk_Bowyng"
GN = "https://news.google.com/rss/search?hl=en-GB&gl=GB&ceid=GB:en&q="
GN_QUERIES = [
    # incoming and general: a rated reporter named
    "Liverpool (Ornstein OR Romano OR Pearce OR Joyce OR Bascombe OR \"Matt Law\" OR Sheth OR \"Di Marzio\" OR Plettenberg OR \"Ian Doyle\") when:7d",
    # outgoing: Liverpool players linked with a move away, often first reported abroad (e.g. Gazzetta on Chiesa)
    "Liverpool (exit OR leave OR loan OR sell OR departure OR \"wants out\") when:7d",
]

# name, url, kind, tier shown in the app (1 club, 2 national, 3 local), hosts its links may point to
FEEDS = [
    ("Liverpool FC", LFC + "/news", "lfc", 1, ("www.liverpoolfc.com",)),
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/teams/liverpool/rss.xml", "rss", 2, ("www.bbc.co.uk", "www.bbc.com")),
    ("Sky Sports", "https://www.skysports.com/rss/11669", "rss", 2, ("www.skysports.com",)),
    ("The Athletic", "https://www.nytimes.com/athletic/rss/football/liverpool/", "rss", 2, ("www.nytimes.com",)),
    ("ESPN", "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/news?team=364&limit=25", "espn", 2, ("www.espn.com", "www.espn.co.uk")),
    ("Liverpool Echo", "https://www.liverpoolecho.co.uk/all-about/liverpool-fc?service=rss", "rss", 3, ("www.liverpoolecho.co.uk",)),
]
PER_SOURCE = {"Liverpool FC": 6, "BBC Sport": 5, "Sky Sports": 5, "The Athletic": 5, "ESPN": 4, "Liverpool Echo": 3}
SRC_RANK = {"Liverpool FC": 0, "BBC Sport": 1, "The Athletic": 2, "Sky Sports": 3, "ESPN": 4, "Liverpool Echo": 5}
# Score for a story that names no reporter we rate: by the outlet that published it first-hand.
OUTLET_SCORE = {"Liverpool FC": 100, "The Athletic": 85, "BBC Sport": 75, "Sky Sports": 75, "ESPN": 65, "Liverpool Echo": 65,
                "The Times": 85, "The Telegraph": 75, "Liverpool Echo ": 65}
NEWS_DAYS, KEEP_HAND_NEWS, MAX_NEWS = 5, 14, 30
RUMOUR_DAYS, STALE_HAND_RUMOUR = 10, 45

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


# ---------- helpers ----------
def fetch(url, timeout=25):
    samples = os.environ.get("NEWSFEED_SAMPLES")
    if samples:
        f = pathlib.Path(samples) / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")
        if not f.exists(): raise RuntimeError(f"no sample for {url}")
        return f.read_text(encoding="utf-8")
    r = subprocess.run(["curl", "-sL", "--compressed", "--proto", "=https", "--max-filesize", "8000000", "-m", str(timeout),
                        "-A", UA, "-w", "\n%{http_code}", url], capture_output=True)
    body, _, code = r.stdout.rpartition(b"\n")
    if code.strip() != b"200" or not body: raise RuntimeError(f"{url[:80]}: HTTP {code.decode(errors='replace')[:5]}")
    return body.decode("utf-8", "replace")


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).replace("’", "'")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def clean(t, n=300):
    t = html.unescape(html.unescape(re.sub(r"<[^>]*>", " ", str(t or ""))))
    t = re.sub(r"<[^>]*>", " ", t)
    t = re.sub(r"[\x00-\x1f\x7f<>]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0] + "…"


def safe_url(u, hosts):
    u = html.unescape(str(u or "").strip())
    m = re.match(r"^https?://([a-z0-9.-]+)(/[^\s\"'<>\\]*)?$", u)
    if not m or m.group(1) not in hosts: return ""
    path = re.sub(r"[?&]at_(medium|campaign)=[^&]*", "", m.group(2) or "/")
    if path.endswith("?"): path = path[:-1]
    return "https://" + m.group(1) + path


def iso(t): return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    s = clean(s, 60)
    if not s: return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try: t = parsedate_to_datetime(s)
        except (TypeError, ValueError, IndexError): return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def label(t): return f"{t.astimezone(UK).day} {t.astimezone(UK).strftime('%b')}"


def tag(block, name):
    m = re.search(rf"(?s)<{name}(?:\s[^>]*)?>(?:\s*<!\[CDATA\[)?(.*?)(?:\]\]>\s*)?</{name}>", block)
    return m.group(1) if m else ""


# ---------- parsers ----------
def parse_rss(s, src, hosts):
    out = []
    for it in re.findall(r"(?s)<item[\s>](.*?)</item>", s)[:120]:
        u = safe_url(clean(tag(it, "link"), 500), hosts)
        t = parse_time(tag(it, "pubDate"))
        title = clean(tag(it, "title"), 160)
        if not u or not t or not title: continue
        by = clean(tag(it, "dc:creator") or tag(it, "author"), 80)
        by = (re.search(r"\(([^)]+)\)", by) or [None, by])[1]            # "desk@paper (Name)" -> Name
        out.append({"title": title, "body": clean(tag(it, "description"), 300), "url": u, "src": src, "t": t, "by": clean(by, 60)})
    return out


def parse_lfc_listing(s):
    out, seen = [], set()
    for m in re.finditer(r'<a href="(/news/[a-z0-9-]{8,200})"[^>]*aria-label="([^"]{5,200})"', s):
        u = m.group(1)
        if u in seen or "/listing/" in u: continue
        seen.add(u)
        out.append({"title": clean(m.group(2), 160), "body": "", "url": LFC + u, "src": "Liverpool FC", "t": None, "by": ""})
    return out[:12]


def lfc_article_meta(s):
    """Summary and publish time from a club article page."""
    d = re.search(r'<meta property="og:description" content="([^"]*)"', s)
    p = re.search(r'"datePublished":"([^"]{10,40})"', s)
    return clean(d.group(1) if d else "", 300), parse_time(p.group(1)) if p else None


def parse_espn(j):
    out = []
    for a in (j.get("articles") or [])[:30]:
        if a.get("type") not in (None, "Story", "HeadlineNews", "Recap", "Preview"): continue
        u = safe_url(((a.get("links") or {}).get("web") or {}).get("href"), ("www.espn.com", "www.espn.co.uk"))
        t = parse_time(a.get("published"))
        if u and t: out.append({"title": clean(a.get("headline"), 160), "body": clean(a.get("description"), 300), "url": u,
                                "src": "ESPN", "t": t, "by": clean(a.get("byline"), 60)})
    return out


def parse_youtube(s):
    out = []
    for e in re.findall(r"(?s)<entry>(.*?)</entry>", s)[:30]:
        vid = re.search(r"<yt:videoId>([A-Za-z0-9_-]{6,20})</yt:videoId>", e)
        t = parse_time(tag(e, "published"))
        if not vid or not t: continue
        title = clean(tag(e, "title"), 200)
        title = "".join(c for c in unicodedata.normalize("NFKC", title) if unicodedata.category(c)[0] != "S").strip()
        out.append({"title": re.sub(r"\s+", " ", title), "body": "", "url": "https://www.youtube.com/watch?v=" + vid.group(1),
                    "src": "Fabrizio Romano (YouTube)", "t": t, "by": "Fabrizio Romano"})
    return out


def parse_google_news(s):
    """Google News items: 'Headline - Outlet'. The link is Google's redirect to the outlet's page."""
    out = []
    for it in re.findall(r"(?s)<item>(.*?)</item>", s)[:60]:
        outlet = clean(tag(it, "source"), 60)
        title = clean(tag(it, "title"), 220)
        if outlet and title.endswith(" - " + outlet): title = title[: -len(outlet) - 3]
        title = re.sub(r" - The Athletic$", "", title)
        u = safe_url(clean(tag(it, "link"), 800), ("news.google.com",))
        t = parse_time(tag(it, "pubDate"))
        if u and t and title: out.append({"title": title, "body": "", "url": u, "src": outlet or "Google News", "t": t, "by": "", "via_google": True})
    return out


# ---------- relevance ----------
def squad_names(data):
    names = set()
    for k, p in (data.get("players") or {}).items():
        names.add(norm(k))
    return {n for n in names if len(n) > 3}


def about_liverpool(item, squad):
    text = norm(item["title"] + " " + item.get("body", ""))
    if item["src"] == "Liverpool FC": return True
    if re.search(r"\b(liverpool|lfc|anfield|reds|iraola)\b", text): return True
    return any(re.search(r"\b" + re.escape(n) + r"\b", text) for n in squad)


SKIP_URL = re.compile(r"/videos?/|/watch/video/|/live-blog/|/live/|/clip/|/gallery/|/quiz", re.I)
SKIP_TITLE = re.compile(r"\b(quiz|predictor|predictions?:|best bets|ugliest|sweaters?|podcast|odds|fantasy|fpl|inside anfield|unseen footage|competition|win (a|tickets)|shop|retail)\b", re.I)


def words(t):
    stop = {"liverpool", "the", "and", "for", "with", "after", "from", "into", "over", "says", "have", "will", "they", "their", "this", "that", "what", "when", "lfc"}
    return {w for w in re.findall(r"[a-z0-9]{3,}", norm(t)) if w not in stop}


def same_story(a, b):
    wa, wb = words(a["title"]), words(b["title"])
    if not wa or not wb: return False
    j = len(wa & wb) / len(wa | wb)
    return j >= 0.45 or (len(wa & wb) >= 4 and j >= 0.3)


def build_news(items, squad, now, prev_auto):
    old_t = {x.get("url"): x.get("ts") for x in prev_auto}
    keep = []
    for x in items:
        if not x["title"] or SKIP_URL.search(x["url"]) or SKIP_TITLE.search(x["title"]): continue
        if not about_liverpool(x, squad): continue
        if x["t"] is None:                                     # no date on the page: first time we saw it
            x["t"] = parse_time(old_t.get(x["url"])) or now
        if x["t"] < now - dt.timedelta(days=NEWS_DAYS) or x["t"] > now + dt.timedelta(hours=2): continue
        keep.append(x)
    keep.sort(key=lambda x: (SRC_RANK.get(x["src"], 9), -x["t"].timestamp()))
    out, count = [], {}
    for x in keep:
        if count.get(x["src"], 0) >= PER_SOURCE.get(x["src"], 3): continue
        if any(same_story(x, y) for y in out): continue
        count[x["src"]] = count.get(x["src"], 0) + 1
        out.append(x)
    out.sort(key=lambda x: x["t"], reverse=True)
    tiers = {f[0]: f[3] for f in FEEDS}
    return [{"date": label(x["t"]), "title": x["title"], "body": x["body"] or "", "src": x["src"], "url": x["url"],
             "tier": tiers.get(x["src"], 3), "ts": iso(x["t"]), "auto": True} for x in out]


def hand_item_time(n, now):
    """Hand-written news has "date": "17 Dec" (no year)."""
    if parse_time(n.get("ts")): return parse_time(n["ts"])
    m = re.match(r"^\s*(\d{1,2})\s+([A-Za-z]{3})", str(n.get("date", "")))
    if not m or m.group(2).lower() not in MONTHS: return None
    try: t = dt.datetime(now.year, MONTHS.index(m.group(2).lower()) + 1, int(m.group(1)), 12, tzinfo=UK)
    except ValueError: return None
    if t > now + dt.timedelta(days=2): t = t.replace(year=now.year - 1)
    return t


def merge_news(old, auto, now):
    hand = []
    for n in old or []:
        if not isinstance(n, dict) or n.get("auto"): continue
        t = hand_item_time(n, now)
        if t and t >= now - dt.timedelta(days=KEEP_HAND_NEWS): hand.append((t, n))
    auto = [a for a in auto if not any(a["url"] == h.get("url") or same_story(a, h) for _, h in hand)]
    rows = hand + [(parse_time(a["ts"]), a) for a in auto]
    # hand-written items carry only a day, so they sit above the automatic ones from the same day
    rows.sort(key=lambda r: (r[0].astimezone(UK).date(), not r[1].get("auto"), r[0]), reverse=True)
    return [n for _, n in rows][:MAX_NEWS]


# ---------- rumours ----------
# Decided on the headline alone: bodies mention transfers in passing far too often.
# Decided on the headline, so only words that mean a player is moving (or his contract) count. Loose words
# such as "move", "deal", "links", "update", "future", "situation" or a bare "transfer" are not enough: they
# let in features like "Isak needs his 'killer move'" (23 Dec).
TRANSFER = re.compile(r"\b(join(s|ing)?|set to join|leave|leaving|exit|departure|sale|sell|sold|wants? out|loan (move|deal|exit|spell|switch)|"
                      r"sign(s|ing)?|bids?|bid for|targets?|targeted|interest (in|from)|interested in|eye(s|ing)?|monitor(s|ing)?|scout(s|ing|ed)?|swoop|"
                      r"offers? (?:for|of|from|to)|(?:made|make|submit\w*|reject\w*|accept\w*|turn\w* down) (?:an? )?offer|fee|talks|here we go|"
                      r"contract|renew(al|s)?|extension|new deal|approach(es|ed)?|(made|make|making) contact|contacted|enquir\w*|stay (at|beyond)|to stay|linked with|"
                      r"rejoin\w*|return to (liverpool|anfield)|(liverpool|anfield) return|move to|move for|move away|transfer (to|from|bid|fee|talks|target|interest|request)|"
                      r"pursuit|chase|keen on|release clause|£\d+m|€\d+m|\d+m (fee|bid|offer|deal))\b", re.I)
NOT_TRANSFER = re.compile(r"\b(injur\w*|press conference|team news|line-?ups?|ratings|report:|\d-\d|draw|tickets?|kit|director|"
                          r"coach(ing)?|staff|role|payment|prize|revenue|data breach|women|academy|u21|u18)\b", re.I)
# News about transfers rather than rumours: interviews and press-conference answers, looking back, punditry.
NEWS_NOT_RUMOUR = re.compile(r"\b(opens? up|explains?|explained|reflects?|recalls?|looks? back|reveals? why|on why|behind (his|the|their) (exit|departure|move)|"
                             r"why (he|i) (left|joined)|admission|sidesteps?|point made|odd reality|national media|pundits?|verdict|column|"
                             r"analysis|opinion|ratings?|interview|breaks? silence|i'?m not|regrets?|urged|needs|must|should|told to|lesson|reminder|"
                             r"killer|dry spell|drought|in form|form|confidence|celebrat\w*|tactic\w*|sums up|what (it|this) means|ranked|ranking|xi|"
                             r"if (he|they|liverpool) (were|was)|would have to|could be forced)\b", re.I)
# Fan-site openers ("Bye-bye Barcola: ...") and headlines whose real subject is an unnamed player ("talks to sign
# Real Madrid star"): the player the headline names is not the one moving (23 Dec, Barcola).
CLICKBAIT = re.compile(r"^\s*(bye[- ]bye|goodbye|farewell|so long|adios|ciao)\b|\b(could spell the end|bad news for|blow for|"
                       r"replace(ment)? for|rival for|competition for|threat to|pushed out|ousted)\b", re.I)
UNNAMED_TARGET = re.compile(r"\b(sign(ing)?|bid for|move for|swoop for|targets?|pursuit of|talks (for|over|to sign)|chase for|interest in|want)\s+"
                            r"(?:an?\s+|the\s+)?(?:[A-Z][\w'’.-]*\s+){0,3}(star|ace|wonderkid|starlet|forward|midfielder|defender|winger|striker|"
                            r"goalkeeper|keeper|talent|teenager|youngster|full-back|centre-back|man|player|prodigy|sensation)\b")
# Google News reaches every site. Only outlets that report rather than recycle are used from it; fan sites and
# aggregators (Football FanCast, Anfield Index, Tribuna, Digg, Football365, Dave.Sport...) rewrite reporters' words
# into headlines the article doesn't support.
GN_OUTLETS = ("bbc", "sky sports", "the athletic", "the new york times", "espn", "liverpool echo", "the times", "the telegraph",
              "the guardian", "the independent", "daily mail", "mail online", "mirror", "evening standard", "inews", "the i paper",
              "reuters", "associated press", "football italia", "gazzetta", "corriere dello sport", "tuttosport", "sky sport", "marca",
              "as.com", "mundo deportivo", "l'equipe", "kicker", "bild", "the sun")
# "<Name> says/drops/admits..." at the start of a headline: someone talking (a coach, pundit or ex-player)
SPEAKS = re.compile(r"^\s*(?:'s\s+)?(says|said|admits?|drops?|hints?|reveals?|explains?|insists?|responds?|claims?|opens? up|on (what|why|how|the|his|her|their|liverpool|[A-Z]\w+)|"
                    r"makes?|offers?|sends?|speaks?|discusses|addresses|gives|issues|delivers|names|praises|hails|backs|reflects|recalls|sidesteps|"
                    r"breaks silence|tells|warns|urges|questions|reacts|responds|jokes|laments|slams|blasts)\b")
CLUB_STAFF = {"iraola", "andoni", "slot", "arne", "hughes", "edwards", "fsg"}   # Liverpool's manager and executives
RETURN = re.compile(r"\b(return|rejoin\w*|comeback|back to (liverpool|anfield)|re-?sign\w*)\b", re.I)
HERE_WE_GO = re.compile(r"here we go", re.I)
DENIED = re.compile(r"\b(deny|denies|denied|no truth|not true|false|forget it|ruled out|not happening|no talks|impossible|won'?t leave|will not leave|not for sale|no chance|not interested|plays? down)\b", re.I)
ADVANCED = re.compile(r"\b(advanced talks|agreement|agreed|bid (submitted|rejected|accepted)|offer (made|submitted|rejected)|medical|close to|set to sign|completes?|signs?)\b", re.I)
EXIT = re.compile(r"\b(exit|leave|leaving|depart\w*|sell|sale|offload\w*|loan|return to|wants? out|made up his mind|available)\b", re.I)
EARLY = re.compile(r"\b(interest(ed)?|monitor\w*|admire\w*|eye\w*|consider\w*|on the list|shortlist|scout\w*|keen|linked)\b", re.I)

CLUB_WORDS = """liverpool real madrid barcelona barca bayern munich paris saint germain psg juventus juve inter milan ac napoli
atletico atleti borussia dortmund bayer leverkusen leipzig benfica porto sporting ajax psv feyenoord monaco marseille lyon lille
roma lazio atalanta fiorentina sevilla villarreal valencia betis girona athletic bilbao sociedad galatasaray fenerbahce celtic rangers
al hilal nassr ittihad ahli saudi united city manchester man utd chelsea arsenal tottenham spurs hotspur newcastle aston villa
everton west ham brighton brentford fulham crystal palace bournemouth wolves wolverhampton nottingham forest leeds burnley sunderland
hull ipswich leicester southampton stuttgart frankfurt eintracht wolfsburg gladbach monchengladbach hoffenheim freiburg union berlin
brest lens rennes nice strasbourg toulouse nantes como bologna torino genoa udinese lecce sassuolo""".split()
OTHER_WORDS = """premier league champions europa conference cup carabao fa efl world euro january february anfield merseyside
christmas boxing day iraola andoni slot arne hughes richard edwards michael fsg here we go breaking exclusive official transfer news
rumours latest live report reds england spain france germany italy portugal brazil argentina netherlands belgium the a an and of in
on at to for with from by as is are was were be his her their our its this that no yes why how what who when where which per sky
sports bbc espn athletic times telegraph echo mirror sun mail guardian independent romano ornstein pearce joyce doyle bascombe law
sheth di marzio plettenberg falk hawkins mokbel jacobs gianluca fabrizio david james paul ian chris matt dharmesh florian christian
fabrice sami ben video watch irishman scot welshman fifa uefa gerrard carragher redknapp neville souness keane shearer lineker richards micah jamie steven graeme roy alan gary dec nov oct sep aug jul jun may apr mar feb jan new big top first last next one two three
targets target signs eyes eye wants joins confirms confirm reveals reveal says priority belief there four five striker midfielder defender winger goalkeeper forward keeper teen youngster gunners blues toffees magpies poch page exclusive breaking report reports update claims claim decision react interest done agreed agree medical monday tuesday wednesday thursday friday saturday sunday kop footballer player star boss manager coach club clubs deal update""".split()
STOPWORDS = set(CLUB_WORDS) | set(OTHER_WORDS)
_W = r"(?:[A-Z][a-zà-ÿ'’]+(?:[A-Z][a-zà-ÿ'’]+)?|[A-Z]{2,})(?:-[A-Z]?[a-zà-ÿ'’]+)*"
NAME_RX = re.compile(r"(?<![A-Za-z])(" + _W + r"(?:\s+(?:(?:de|van|der|da|di|dos|del|el|al|ten|De|Van|Da|Di|Ten|El|Le|La)\s+)?" + _W + r"){0,3})")


def candidate_names(title, known):
    """Player names in a headline: known names first (squad and existing rumours), else capitalised words
    that are not clubs, competitions, staff or reporters."""
    title = re.sub(r"\b(Liverpool|LFC)[-–](?=[A-Z])", "", title)
    t = norm(title)
    hits = [(t.find(k), v) for k, v in known.items() if re.search(r"\b" + re.escape(k) + r"\b", t)]
    if hits: return [v for _, v in sorted(hits)]
    caps = [w for w in re.findall(r"[A-Za-z][\w'’-]{3,}", title)]
    if caps and sum(w[0].isupper() for w in caps) / len(caps) > 0.6: return []   # Title Case headline: can't tell names apart
    out = []
    for m in NAME_RX.finditer(title.replace("’", "'")):
        ws = [w for w in m.group(1).split() if norm(w).strip("'s") not in STOPWORDS and norm(w) not in STOPWORDS]
        ws = [w[:-2] if w.endswith("'s") else w for w in ws]
        if len(ws) < 2: continue                     # an unknown player needs first name and surname
        name = " ".join(ws)
        if len(name) < 4 or name.isupper() and len(name) > 30: continue
        out.append(name.title() if name.isupper() else name)
    return out


def speaker_led(title, squad_keys, staff):
    """True when a headline opens with someone talking who isn't a current Liverpool player or a rated
    reporter: a manager in a press conference (Iraola, De Zerbi), a pundit or a former player."""
    t = re.sub(r"^(Liverpool|LFC|Transfer news|Exclusive|Breaking)\s*[:|-]\s*", "", title.replace("’", "'"), flags=re.I)
    m = NAME_RX.match(t)
    if not m: return False
    ws = m.group(1).split()
    last = norm(ws[-1]).removesuffix("'s")
    if last in squad_keys or last in staff: return False
    if all(norm(w) in STOPWORDS for w in ws) and not any(norm(w) in CLUB_STAFF for w in ws): return False
    return bool(SPEAKS.match(t[m.end():]))


def former_players(data, squad_keys):
    """Players who have left (confirmed permanent moves out, from modules/transfers/transfers.json)."""
    try: t = json.loads((D / "modules" / "transfers" / "transfers.json").read_text())
    except (OSError, ValueError): return set()
    out = set()
    for w in t.get("windows") or []:
        for o in (w.get("outs") or []) if isinstance(w, dict) else []:
            nm = norm(str((o or {}).get("player", ""))).split()
            if nm and nm[-1] not in squad_keys and len(nm[-1]) > 3: out.add(nm[-1])
    return out


def credit(item, sources):
    """(source id or outlet, display name, score, second_hand) for one story."""
    text = norm(item["title"] + " " + item.get("body", "") + " " + item.get("by", ""))
    best = None
    for s in sources:
        sc = s.get("score")
        if not isinstance(sc, (int, float)) or s.get("type") == "official" or s.get("id") in ("fan_sites", "itk_accounts", "italian_regional"): continue
        nm = str(s.get("name", "")).split("(")[0].split("/")[0].strip()
        parts = norm(nm).split()
        if s.get("type") == "journalist" and parts:
            rx = r"\b" + re.escape(parts[-1]) + r"\b" if len(parts[-1]) > 3 else r"\b" + re.escape(" ".join(parts)) + r"\b"
        else:
            rx = r"\b(" + "|".join(re.escape(norm(a)) for a in [nm] + list(s.get("aliases") or []) if len(norm(a)) > 3) + r")\b"
        if re.search(rx, text) and (best is None or sc > best[2]): best = (s["id"], nm, int(sc))
    second = bool(item.get("via_google"))
    outlet = item["src"]
    rated_outlet = None                                       # a Google News outlet we rate ourselves (e.g. Football Italia)
    for s in sources:
        sc = s.get("score")
        if s.get("type") != "outlet" or not isinstance(sc, (int, float)) or sc < 55: continue
        names = [str(s.get("name", "")).split("(")[0].split("/")[0].strip()] + list(s.get("aliases") or [])
        if any(len(norm(a)) > 3 and norm(a) == norm(outlet) for a in names): rated_outlet = (s["id"], names[0], int(sc))
    if item.get("via_google"):
        # Google News: first-hand only when the outlet itself is the one we rate
        for name in ("The Athletic", "The New York Times", "The Times", "BBC", "Sky Sports", "ESPN", "Liverpool Echo", "The Telegraph"):
            if name.lower() in outlet.lower(): second = False
        if outlet == "The New York Times": outlet = "The Athletic"
        if rated_outlet: second = False
    if best:
        if best[0] == "romano" and HERE_WE_GO.search(item["title"]): best = (best[0], best[1], 96)
        return best[0], best[1], best[2] - (10 if second else 0), second
    if rated_outlet and item.get("via_google"): return rated_outlet[0], rated_outlet[1], rated_outlet[2], False
    if second: return None                                   # fan site with no named reporter: not used
    if outlet.startswith("Fabrizio Romano"): return "romano", "Fabrizio Romano", 85, False
    return outlet, outlet, OUTLET_SCORE.get(outlet, 50), False


def status_and_verdict(group, score, direction="in"):
    titles = " ".join(x["title"] for x in group)
    who = group[0]["credit_name"]
    if any(DENIED.search(x["title"]) for x in group if x["score"] >= 75):
        return "denied", f"{who} has played this down. Treat it as off unless that changes."
    if re.search(r"here we go", titles, re.I) and any(x["credit_id"] == "romano" for x in group):
        return "interest", "Romano's 'here we go': as good as done once the club announces it."
    if ADVANCED.search(titles):
        stage = "Talks or a bid reported. Real, but deals can still collapse."
    elif direction == "out" and EXIT.search(titles):
        stage = "Exit talk: reported to want out or to be available. No deal agreed yet."
    elif EARLY.search(titles):
        stage = "Early stage: interest only. Most of these never happen."
    else:
        stage = "Transfer talk; the stage isn't clear from the headline."
    if score < 60: stage = "Weak: " + stage[0].lower() + stage[1:]
    return ("interest" if len({x["credit_id"] for x in group}) > 1 else "single_source"), stage + " Found automatically; not yet checked by hand."


def build_rumours(items, rm, data, now):
    sources = rm.get("sources") or []
    tier = {s["id"]: s.get("tier") for s in sources if isinstance(s, dict) and "id" in s}
    squad = {norm(k): k for k in (data.get("players") or {}) if len(k) > 3}
    hand = [r for r in rm.get("rumours") or [] if isinstance(r, dict) and not r.get("auto")]
    hand_by_key = {norm(str(r.get("player")).split()[-1]): r for r in hand if r.get("player")}
    known = dict(squad)
    for r in hand:
        if r.get("player"): known[norm(r["player"])] = r["player"]       # full names only: "Scott" alone is not Alex Scott
    staff = {norm(w) for s in sources for w in str(s.get("name", "")).replace("(", " ").split()}
    squad_keys = {k.split()[-1] for k in squad}
    former = former_players(data, squad_keys)
    known_keys = {k.split()[-1] for k in known}
    groups = {}
    for x in items:
        txt = x["title"] + " " + x.get("body", "")
        if x["t"] < now - dt.timedelta(days=RUMOUR_DAYS) or not TRANSFER.search(x["title"]) or NOT_TRANSFER.search(x["title"]): continue
        if x["src"] != "Fabrizio Romano (YouTube)" and "liverpool" not in norm(txt) and not x.get("liverpool_feed"): continue
        if x["src"] == "Fabrizio Romano (YouTube)" and not re.search(r"\b(liverpool|lfc)\b", norm(x["title"])): continue
        if NEWS_NOT_RUMOUR.search(x["title"]) or speaker_led(x["title"], squad_keys, staff): continue
        if CLICKBAIT.search(x["title"]) or UNNAMED_TARGET.search(x["title"]): continue
        if x.get("via_google") and not any(o in norm(x["src"]) for o in GN_OUTLETS): continue
        c = credit(x, sources)
        if not c: continue
        names = [n for n in candidate_names(x["title"], known) if norm(n) not in staff]
        if not names: continue
        name = names[0]
        key = norm(name).split()[-1]
        if key in former and not RETURN.search(x["title"]): continue   # a former player: news, unless he's linked with coming back
        if key not in squad_keys and key not in known_keys and not re.search(r"\b(liverpool|lfc|reds|anfield)\b", norm(x["title"])): continue
        x = dict(x, credit_id=c[0], credit_name=c[1], score=c[2], second=c[3], player=name)
        groups.setdefault(key, []).append(x)
    out = []
    for key, g in groups.items():
        g.sort(key=lambda x: (-x["score"], -x["t"].timestamp()))
        top = g[0]
        others = {x["credit_id"] for x in g[1:] if x["credit_id"] != top["credit_id"] and (tier.get(x["credit_id"]) in (1, 2) or x["score"] >= 75)}
        score = min(100, top["score"] + 5 * len(others))
        latest = max(x["t"] for x in g)
        full = max((x["player"] for x in g), key=len)
        insquad = key in {k.split()[-1] for k in squad}
        contract = re.search(r"\b(contract|renew|extension|new deal)\b", " ".join(x["title"] for x in g), re.I)
        direction = ("contract" if contract else "out") if insquad else "in"
        status, verdict = status_and_verdict(g, score, direction)
        h = hand_by_key.get(key)
        if h and not supersedes(h, score, latest, status): continue   # already checked by hand, and still current
        first = min(g, key=lambda x: x["t"])
        links, seen = [], set()
        for x in sorted(g, key=lambda x: -x["score"]):
            if x["url"] in seen or norm(x["title"]) in seen: continue      # same story via Google News: list it once
            seen.update((x["url"], norm(x["title"])))
            links.append({"title": clean(f"{x['credit_name'] if x['credit_name'] != x['src'] else x['src']}"
                                          f"{' via ' + x['src'] if x['credit_name'] != x['src'] else ''}: {x['title']}", 160), "url": x["url"]})
        out.append({
            "id": "auto-" + re.sub(r"[^a-z0-9]+", "-", key)[:30],
            "player": full,
            "direction": direction,
            "headline": top["title"],
            "status": status,
            "original_source": top["credit_id"],
            "first_reported_by": clean(top["src"], 60),
            "date": first["t"].astimezone(UK).strftime("%Y-%m-%d"),
            "score": int(score),
            "show_in_app": score >= 60 and status != "denied",
            "verdict": verdict,
            "backed_by": sorted({x["credit_name"] for x in g if x["credit_id"] in others})[:4],
            "links": links[:4],
            "auto": True,
            "last_seen": iso(latest),
            **({"replaces": str(h.get("id", ""))[:40]} if h and (h.get("show_in_app") or h.get("superseded")) else {}),
        })
    out.sort(key=lambda r: -r["score"])
    return out[:12]


def supersedes(h, score, latest, status):
    """Does a new automatic report replace a hand-checked rumour about the same player? A hidden one (weak or
    unsourced) never holds back a new report; a shown one does until a newer, better-scored report arrives.
    Confirmed deals, on-record quotes and hand-checked denials are never replaced (fan sites often
    re-run a story a reporter has already denied), and a report that is itself a denial replaces nothing."""
    if h.get("status") in ("confirmed", "on_record", "denied") or status == "denied": return False
    if not h.get("show_in_app") and not h.get("superseded"): return True
    hd = parse_time(h.get("date")) if re.fullmatch(r"\d{4}-\d\d-\d\d", str(h.get("date") or "")) else None
    return score > (h.get("score") or 0) and (hd is None or latest > hd + dt.timedelta(days=1))


def merge_rumours(rm, auto, now):
    rows = []
    replaced = {a["replaces"] for a in auto if a.get("replaces")}
    for r in rm.get("rumours") or []:
        if not isinstance(r, dict) or r.get("auto"): continue
        if r.get("id") in replaced and r.get("show_in_app"):
            r = dict(r, show_in_app=False, superseded=True)       # the newer automatic report shows instead
        elif r.get("superseded") and r.get("id") not in replaced:
            r = {k: v for k, v in r.items() if k != "superseded"}  # that report has aged out: show the checked one again
            r["show_in_app"] = True
        d = parse_time(r.get("date"))
        if d and r.get("status") not in ("confirmed", "on_record") and d < now - dt.timedelta(days=STALE_HAND_RUMOUR) and r.get("show_in_app"):
            r = dict(r, show_in_app=False, verdict=clean(str(r.get("verdict", "")) + " (Older than 45 days, so hidden until a new report.)", 300))
        if not str(r.get("player") or "").strip() and r.get("show_in_app"):
            r = dict(r, show_in_app=False)                           # a rumour is about a player, not the club
        rows.append(r)
    return rows + auto


# ---------- main ----------
def gather(errors):
    items = []
    for name, url, kind, _tier, hosts in FEEDS:
        try:
            if kind == "rss": got = parse_rss(fetch(url), name, hosts)
            elif kind == "espn": got = parse_espn(json.loads(fetch(url)))
            else: got = parse_lfc_listing(fetch(url))
            for g in got: g["liverpool_feed"] = True
            items += got
        except Exception as e:
            errors.append(clean(f"{name}: {e}", 160))
    return items


def main():
    now = dt.datetime.now(dt.timezone.utc)
    fixed = os.environ.get("NEWSFEED_NOW")
    if fixed: now = parse_time(fixed)
    errors = []
    data = json.loads((D / "data.json").read_text())
    prev_auto = [n for n in data.get("news") or [] if isinstance(n, dict) and n.get("auto")]
    items = gather(errors)

    # club articles: summary and date from the page, remembered so each page is read once. The club's listing
    # has no dates, so a page we couldn't read keeps the time we first saw it (and is tried again next run).
    sf = D / "history" / "newsfeed_seen.json"
    try: seen = json.loads(sf.read_text())
    except (OSError, ValueError): seen = {}
    if not isinstance(seen, dict): seen = {}
    for n in prev_auto:
        if n.get("url") and n["url"] not in seen and parse_time(n.get("ts")): seen[n["url"]] = {"ts": n["ts"], "body": n.get("body", ""), "retry": False}
    for x in items:
        if x["t"] is not None: continue
        s_ = seen.get(x["url"])
        if s_ and not s_.get("retry"):
            x["body"], x["t"] = clean(s_.get("body"), 300), parse_time(s_.get("ts"))
            if x["t"]: continue
        body, t = "", None
        try: body, t = lfc_article_meta(fetch(x["url"]))
        except Exception as e: errors.append(clean(f"Liverpool FC article: {e}", 160))
        first = parse_time((s_ or {}).get("ts")) or now
        x["body"], x["t"] = body, t or first
        seen[x["url"]] = {"ts": iso(x["t"]), "body": body, "retry": t is None}
    cutoff = iso(now - dt.timedelta(days=30))
    seen = dict(sorted(((u, v) for u, v in seen.items() if isinstance(v, dict) and str(v.get("ts", "")) >= cutoff), key=lambda kv: kv[1]["ts"], reverse=True)[:300])
    sf.parent.mkdir(exist_ok=True)
    new_seen = json.dumps(seen, ensure_ascii=False, indent=0, sort_keys=True)
    if not sf.exists() or sf.read_text() != new_seen: sf.write_text(new_seen)

    squad = squad_names(data)
    news = build_news(items, squad, now, prev_auto)
    ok_sources = {x["src"] for x in items}
    news += [n for n in prev_auto if n.get("src") not in ok_sources and parse_time(n.get("ts")) and parse_time(n["ts"]) >= now - dt.timedelta(days=NEWS_DAYS)]
    merged = merge_news(data.get("news"), news, now)
    if not items and prev_auto:
        merged = data.get("news")                                   # every source failed: change nothing
    changed = merged != data.get("news")
    if changed:
        data["news"] = merged
        (D / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))

    # rumours: the outlets above, Romano's YouTube, and Google News headlines that credit a rated reporter
    extra = []
    try: extra += parse_youtube(fetch(f"https://www.youtube.com/feeds/videos.xml?channel_id={ROMANO_YT}"))
    except Exception as e: errors.append(clean(f"Romano YouTube: {e}", 160))
    for q in GN_QUERIES:
        try: extra += parse_google_news(fetch(GN + re.sub(r"[^A-Za-z0-9:]", lambda m: "%%%02X" % ord(m.group()), q)))
        except Exception as e: errors.append(clean(f"Google News: {e}", 160))
    rf = D / "modules" / "rumours" / "rumours.json"
    rm = json.loads(rf.read_text())
    if items or extra:
        auto = build_rumours(items + extra, rm, data, now)
        rows = merge_rumours(rm, auto, now)
        if rows != rm.get("rumours"):
            rm["rumours"] = rows
            rm["auto_note"] = ("Rumours marked auto: true are found and pre-scored by plain code each day (newsfeed.py) "
                               "from the original outlet or credited reporter; they are not checked by hand.")
            rm["updated"] = iso(now)
            rf.write_text(json.dumps(rm, ensure_ascii=False, indent=1))
        n_auto = len(auto)
    else:
        n_auto = "kept"
    print(f"news {len(news)} auto ({'changed' if changed else 'no change'}), rumours {n_auto} auto, errors {len(errors)}")
    for e in errors: print("::warning::newsfeed " + e)


if __name__ == "__main__":
    main()
