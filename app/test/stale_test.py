"""Player text must never talk about a game that has already been played as if it's still to come."""
import datetime as dt, json, pathlib, sys
D = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(D))
import stale  # noqa: E402

fails = []
def check(ok, msg):
    if not ok: fails.append(msg)

now = dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc)
games = [{"name": "Manchester United at Liverpool", "date": "2026-12-01T20:00Z"},
         {"name": "Tottenham Hotspur at Liverpool", "date": "2026-12-19T17:30Z"},
         {"name": "Liverpool at Hull City", "date": "2026-12-26T17:30Z"}]
data = {"researchUpdated": "2026-12-18T14:40:00Z", "fixtures": [{"tab": "Hull"}, {"tab": "Aston Villa"}],
        "players": {"VVD": {"note": "Knee. Out tonight; Spurs is a doubt. Contract ends June 2027."},
                    "Sz": {"note": "Scored in the 4-0 over Man Utd. Played 90 against Leeds."},
                    "H": {"note": "Fit for Hull on Boxing Day."}},
        "out": [["Ryan Gravenberch", "out", "Heel. Not played since late October; Iraola before Spurs: \"still feels pain\". No date. Latest from the Premier League (2026-11-03): Foot injury - Unknown return date."]]}
stale.prune(data, games, now)
check(data["players"]["VVD"]["note"] == "Knee. Contract ends June 2027.", f"past-game doubt kept: {data['players']['VVD']['note']}")
check(data["players"]["Sz"]["note"] == "Scored in the 4-0 over Man Utd. Played 90 against Leeds.", "a fact written after the game was removed")
check(data["players"]["H"]["note"] == "Fit for Hull on Boxing Day.", "a note about the next game was removed")
check(data["out"][0][2] == "Heel. Not played since late October. No date. Latest from the Premier League (2026-11-03): Foot injury - Unknown return date.", f"injury note wrong: {data['out'][0][2]}")
check(stale.prune(data, games, now) == [], "pruning twice changes the text again")
# Spurs again in the upcoming fixtures: a note about them is about the next game, so it stays
d2 = {"researchUpdated": "2026-12-18T14:40:00Z", "fixtures": [{"tab": "Spurs"}], "players": {"X": {"note": "Doubt for Spurs."}}}
stale.prune(d2, games, now)
check(d2["players"]["X"]["note"] == "Doubt for Spurs.", "a note about an upcoming rematch was removed")
check(stale.opponent("Liverpool at Hull City") == "Hull City" and "Hull" in stale.aliases("Hull City"), "opponent names wrong")

# the real data: nothing names a game played after the notes were written, and no "tonight/tomorrow"
real = json.loads((D / "data.json").read_text())
hist = list(json.loads((D / "history" / "games.json").read_text()).values())
ru = real.get("researchUpdated")
since = stale.ts(ru) if ru else None
nw = dt.datetime.now(dt.timezone.utc)
past = stale.past_names(hist, real.get("fixtures", []), nw, since)
last = max((stale.ts(g["date"]) for g in hist if stale.ts(g["date"]) < nw), default=None)
texts = [(k, p.get("note", "")) for k, p in (real.get("players") or {}).items() if isinstance(p, dict)] + [(r[0], r[2]) for r in real.get("out") or [] if len(r) > 2]
for who, t in texts:
    check(not stale.mentions(t or "", past), f"{who}: note still names a game already played: {t}")
    if last and (not since or since < last):
        check(not stale.RELATIVE.search(t or ""), f"{who}: note says tonight/tomorrow after the game: {t}")

if fails:
    print("STALE NOTES FAIL"); [print(" -", f) for f in fails]; sys.exit(1)
print("STALE NOTES PASS")
