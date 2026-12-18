import sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watchdog as W
now = datetime(2026, 12, 18, 5, 20, tzinfo=timezone.utc)
cal = [{"ko": "2026-12-19T17:30:00Z", "opp": "Spurs"}]
assert W.stale({"calendar": cal, "researchUpdated": "2026-12-17T07:33:00Z"}, now) is None, "fresh"
assert W.stale({"calendar": cal, "researchUpdated": "2026-12-10T07:33:00Z"}, now) is None, "game not within 30h yet"
assert W.stale({"calendar": cal, "researchUpdated": "2026-12-15T07:33:00Z"}, datetime(2026, 12, 19, 5, 20, tzinfo=timezone.utc)), "missed eve run"
assert W.stale({"calendar": cal}, datetime(2026, 12, 19, 5, 20, tzinfo=timezone.utc)), "missing stamp"
assert W.stale({"calendar": [{"ko": "x", "opp": "<b>"}, {"ko": "2026-12-19T17:30:00Z", "tbc": True}], "researchUpdated": "junk"}, now) is None, "bad data"
assert W.stale({}, now) is None
print("WATCHDOG PASS")
