"""Tests for stats.py: every Stats tab number is rebuilt from ESPN and the Premier League after each game."""
import sys, pathlib, json, gzip, copy, tempfile, shutil
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import stats as S
T = pathlib.Path(__file__).resolve().parent
X = '<img src=x onerror="window.pwned=1">'
spurs = json.loads(gzip.open(T / "espn-summary-spurs.json.gz").read())

# One finished game: xG from each keeper's "expected goals conceded", team stats, Liverpool's players
S.get = lambda url: copy.deepcopy(spurs)
g = S.one_game("401879200", "eng.1")
assert g["xg"] == [1.67, 1.47], g["xg"]
assert (g["code"], g["ha"], g["gf"], g["ga"], g["opp"]) == ("PL", "H", 2, 1, "Tottenham Hotspur"), g
assert g["team"]["possessionPct"] == [47.0, 53.0] and g["team"]["totalPasses"] == [431.0, 479.0]
assert g["pl"]["Cody Gakpo"][:3] == [1, 2, 0], g["pl"]["Cody Gakpo"]
assert g["pl"]["Florian Wirtz"][2] == 1 and g["pl"]["Bradley Barcola"][2] == 1, "assists counted"
assert "Kostas Tsimikas" not in g["pl"], "unused subs aren't appearances"
assert sum(v[0] for v in g["pl"].values()) == 11

# A keeper with no saves isn't listed by ESPN: that side's xG is unknown, never guessed
s2 = copy.deepcopy(spurs)
for t in s2["leaders"]:
    t["leaders"] = [c for c in t["leaders"] if c["name"] != "saves" or t["team"]["id"] == "364"]
S.get = lambda url: copy.deepcopy(s2)
assert S.one_game("401879200", "eng.1")["xg"] == [None, 1.47]
# Hostile values are cleaned or dropped
s3 = copy.deepcopy(spurs)
s3["header"]["competitions"][0]["competitors"][1]["team"]["displayName"] = X
for t in s3["leaders"]:
    for c in t["leaders"]:
        for l in c["leaders"]:
            for x in l.get("statistics", []):
                if x["name"] == "expectedGoalsConceded": x["value"] = "NaN"
S.get = lambda url: copy.deepcopy(s3)
g3 = S.one_game("401879200", "eng.1")
assert g3["xg"] == [None, None] and "<" not in g3["opp"], g3["opp"]
s4 = copy.deepcopy(spurs); s4["header"]["competitions"][0]["status"]["type"]["state"] = "in"
S.get = lambda url: copy.deepcopy(s4)
assert S.one_game("401879200", "eng.1") is None, "only finished games"

# Names and competitions
assert S.short_team("Tottenham Hotspur") == "Spurs" and S.short_team("Leeds United") == "Leeds" and S.short_team("AFC Bournemouth") == "Bournemouth"
assert S.short_team("Hull City") == "Hull" and S.short_team("Ipswich Town") == "Ipswich" and S.short_team("West Ham United") == "West Ham"
assert [S.comp_code(c) for c in ("2026-27 English Premier League", "UEFA Champions League", "English Carabao Cup", "English FA Cup", "x")] == ["PL", "UCL", "EFL", "FAC", "Other"]
P = {"Van Dijk": {}, "Gakpo": {}, "Mac Allister": {}, "Muñoz": {}, "Gomez": {}, "Isak": {}}
assert S.match_name("Virgil van Dijk", "Virgil", P) == "Van Dijk" and S.match_name("Cody Mathès Gakpo", "Gakpo", P) == "Gakpo"
assert S.match_name("Alexis Mac Allister", "Mac Allister", P) == "Mac Allister" and S.match_name("Víctor Muñoz", "Muñoz", P) == "Muñoz"
assert S.match_name("Joseph Gomez", "Gomez", P) == "Gomez" and S.match_name("Mohamed Salah", "M.Salah", P) is None
# Expected points: even chances are worth about a point; big chances for, nearly three
assert 0.9 < S.poisson_points(1.2, 1.2) < 1.4 and S.poisson_points(4, 0.2) > 2.8 and S.poisson_points(0.2, 4) < 0.05

# The whole run, on a copy of the app's data: the latest game joins the chart, players and figures update
tmp = pathlib.Path(tempfile.mkdtemp())
try:
    (tmp / "history").mkdir()
    app = T.parent
    data = json.loads((app / "data.json").read_text())
    data["xg"] = [r for r in data["xg"] if r[0] != "19 Dec"] + [["1 Nov", "Arsenal", "H", 1.15, 0.96, "PL", "0-1"]]
    data["players"]["Gakpo"].update({"apps": 99, "g": 99})
    (tmp / "data.json").write_text(json.dumps(data))
    (tmp / "history" / "games.json").write_text(json.dumps({"401879200": {"lg": "eng.1", "date": "2026-12-19T17:30Z"},
                                                            "../evil": {"lg": "eng.1", "date": "2026-12-19"}}))
    fpl = {"teams": [{"id": 14, "name": "Liverpool"}], "elements": [
        {"team": 14, "first_name": "Cody", "second_name": "Gakpo", "web_name": "Gakpo", "expected_goals": "4.81", "expected_assists": "2.10", "minutes": 1100},
        {"team": 14, "first_name": "Alexander", "second_name": "Isak", "web_name": "Isak", "expected_goals": "9.02", "expected_assists": "0.70", "minutes": 1300},
        {"team": 14, "first_name": X, "second_name": "", "web_name": X, "expected_goals": "0.5", "expected_assists": "0.1", "minutes": 300},
        {"team": 14, "first_name": "No", "second_name": "Data", "web_name": "Nd", "expected_goals": None, "minutes": 10}, None]}
    S.D, S.HIST = tmp, tmp / "history"
    S.get = lambda url: copy.deepcopy(fpl) if "fantasy" in url else copy.deepcopy(spurs)
    S.main()
    d = json.loads((tmp / "data.json").read_text()); st = json.loads((tmp / "stats.json").read_text())
    assert d["xg"] == [["19 Dec", "Spurs", "H", 1.67, 1.47, "PL", "2-1"]], d["xg"]
    gk = d["players"]["Gakpo"]
    assert (gk["apps"], gk["g"], gk["pg"], gk["xg"], gk["xa"], gk["min"]) == (1, 2, 2, 4.81, 2.1, 1100), gk
    assert d["players"]["Alisson"]["apps"] == 1 and d["players"]["Isak"]["xg"] == 9.02
    assert st["league"]["xgf"] == 1.67 and st["league"]["pts"] == 3 and st["last5"][0][4] == "W"
    assert [m[0] for m in st["makers"]][:2] == ["Isak", "Gakpo"] and all("<" not in m[0] for m in st["makers"])
    assert any(r[0] == "Possession %" and r[1] == 47.0 for r in st["style"])
    assert list(json.loads((tmp / "history" / "stats.json").read_text())) == ["401879200"], "odd ids never fetched"
    # ESPN or the Premier League down: last good numbers stay
    S.get = lambda url: {}
    S.main()
    d2 = json.loads((tmp / "data.json").read_text())
    assert d2["xg"] == d["xg"] and d2["players"]["Gakpo"]["xg"] == 4.81 and json.loads((tmp / "stats.json").read_text())["makers"] == st["makers"]
finally:
    shutil.rmtree(tmp)
print("STATS TESTS OK")
