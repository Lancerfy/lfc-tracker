"""Tests for injuries.py: the Premier League's statuses drive data.json "out" safely."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import injuries as I
X = '<img src=x onerror="window.pwned=1">'
fpl = {"teams": [{"id": 14, "name": "Liverpool"}, {"id": 3, "name": "Arsenal"}], "elements": [
    {"team": 14, "first_name": "Virgil", "second_name": "van Dijk", "web_name": "Virgil", "status": "d", "chance_of_playing_next_round": 50, "news": "Knee injury - 50% chance of playing", "news_added": "2026-12-10T07:00:06Z"},
    {"team": 14, "first_name": "Wataru", "second_name": "Endo", "web_name": "Endo", "status": "i", "chance_of_playing_next_round": 0, "news": "Muscular injury - Expected back 30 Jan", "news_added": "2026-12-15T15:30:05Z"},
    {"team": 14, "first_name": "Harvey", "second_name": "Elliott", "web_name": "Elliott", "status": "u", "news": "Has joined Valencia on loan"},
    {"team": 14, "first_name": "Ármin", "second_name": "Pécsi", "web_name": "Pecsi", "status": "i", "news": "Has joined TSV Hartberg on loan for the rest of the season"},
    {"team": 14, "first_name": "Cody", "second_name": "Gakpo", "web_name": "Gakpo", "status": "a", "news": ""},
    {"team": 14, "first_name": X, "second_name": "Evil\u0000", "web_name": X, "status": "s", "chance_of_playing_next_round": "x", "news": X + "Suspended " * 40},
    {"team": 3, "first_name": "Bukayo", "second_name": "Saka", "status": "i", "news": "Hamstring"}, None, 5]}
a = I.fpl_out(fpl)
names = [x["name"] for x in a]
assert "Virgil van Dijk" in names and "Wataru Endo" in names and len(a) == 3, names
assert not any("Elliott" in n or "Pécsi" in n or "Gakpo" in n or "Saka" in n for n in names), "loans, fit players and other teams left out"
assert all("<" not in x["name"] + x["news"] and len(x["news"]) <= 160 for x in a), "text cleaned"
assert [x["kind"] for x in a if x["name"] == "Virgil van Dijk"] == ["doubt"] and [x["kind"] for x in a if x["name"] == "Wataru Endo"] == ["out"]
old = [["Virgil van Dijk", "doubt", "Knee. Missed the last two games."], ["Wataru Endo", "doubt", "Calf, close to a return."],
       ["Conor Bradley", "out", "Knee surgery."], ["Bradley Barcola", "back", "Ban served."], "junk", [1, 2, 3]]
m = I.merge_out(old, a)
vd = next(r for r in m if r[0] == "Virgil van Dijk")
assert vd[2].startswith("Knee. Missed") and "Latest from the Premier League (2026-12-10): Knee injury - 50% chance" in vd[2], vd
assert I.merge_out(m, a) == m, "running twice changes nothing"
en = next(r for r in m if r[0] == "Wataru Endo")
assert en[1] == "out" and en[2].startswith("Muscular injury"), "status changed: the Premier League's note replaces the old one"
assert not any(r[0] == "Conor Bradley" for r in m), "players the Premier League no longer lists come off"
assert any(r[0] == "Bradley Barcola" and r[1] == "back" for r in m), "researched 'back' notes stay"
assert I.fpl_out({}) == [] and I.fpl_out({"teams": "x", "elements": None}) == [] and I.merge_out(None, []) == []
print("INJURIES PASS")
