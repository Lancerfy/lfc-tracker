import json, sys, tempfile, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bookings as B
P = {"Araujo": {}, "Barcola": {}, "Kerkez": {}, "Gomez": {}}
def g(n, ev, comp="Premier League"): return {"id": str(n), "ko": f"2026-{8 + n // 28:02d}-{1 + n % 28:02d}T15:00Z", "comp": comp, "ev": ev}
Y = lambda who: ["10'", "yc", "L", who, ""]
R = lambda who: ["80'", "rc", "L", who, ""]
games = [g(i, [Y("Ronald Araujo")] if i in (2, 4, 6, 8, 16) else []) for i in range(1, 17)]
games[9]["ev"] += [Y("Bradley Barcola"), R("Bradley Barcola")]            # two yellows: 1 match, yellow not counted
games[12]["ev"] += [R("Joe Gomez")]                                          # straight red
games[3]["ev"] += [["5'", "yc", "O", "Someone Else", ""]]                    # opponents ignored
games.append(g(30, [Y("Ronald Araujo")], comp="Carabao Cup"))                # cups don't count
pl, played, yc, rc, bans = B.work_out(games, P)
assert played == 16 and yc["Araujo"] == 5 and bans["Araujo"][:2] == [16, 1], (yc, bans)
assert yc.get("Barcola", 0) == 0 and rc["Barcola"] == 1 and bans["Barcola"][1] == 1
assert bans["Gomez"][1] == 3 and "Someone" not in str(yc)
# 5th yellow after game 19 is no ban
late = [g(i, [Y("Milos Kerkez")] if i in (2, 4, 6, 8, 20) else []) for i in range(1, 21)]
assert "Kerkez" not in B.work_out(late, P)[4]
# end to end: suspended for the next league game, added to that game's unavailable, and undone later
d = Path(tempfile.mkdtemp()); shutil.copy(Path(B.__file__), d / "bookings.py"); shutil.copy(Path(B.__file__).with_name("auto.py"), d / "auto.py")
data = {"players": P, "calendar": [{"id": "900", "ko": "2027-01-01T15:00:00Z", "opp": "Hull City", "comp": "Premier League"}, {"id": "901", "ko": "2027-01-05T15:00:00Z", "opp": "Villa", "comp": "FA Cup"}],
        "fixtures": [{"espn": {"id": "900"}, "unavailable": ["Bradley"]}, {"espn": {"id": "901"}}]}
(d / "data.json").write_text(json.dumps(data)); (d / "reports.json").write_text(json.dumps({"games": games}))
sys.path.insert(0, str(d)); import importlib; M = importlib.import_module("bookings"); M.D = d; M.main()
out = json.loads((d / "data.json").read_text())
a = next(r for r in out["bookings"]["players"] if r["name"] == "Araujo")
assert "misses Hull City" in a["ban"] and out["fixtures"][0]["unavailable"] == ["Bradley", "Araujo"] and out["fixtures"][0]["suspended"] == ["Araujo"], out["fixtures"]
assert not out["fixtures"][1].get("unavailable")
games.append(g(17, []));  (d / "reports.json").write_text(json.dumps({"games": games})); M.main()
out = json.loads((d / "data.json").read_text())
assert out["fixtures"][0]["unavailable"] == ["Bradley"] and "suspended" not in out["fixtures"][0], "ban served: removed again"
shutil.rmtree(d)
print("BOOKINGS PASS")
