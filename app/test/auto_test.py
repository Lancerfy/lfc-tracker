"""auto.py copes with ESPN glitches (26 Dec 01:35: an empty answer crashed the run and sent a failure email). No network."""
import io, json, sys, copy
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auto as A

class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False

answers = []
def fake(req, timeout=None):
    a = answers.pop(0)
    if isinstance(a, Exception): raise a
    return Resp(a)
A.urllib.request.urlopen = fake
waits = []
answers[:] = [b"", OSError("reset"), b'{"ok": 1}']
assert A.get("https://x", wait=waits.append) == {"ok": 1} and waits == [1, 2], "empty page and a dropped connection are retried"
answers[:] = [b""] * 4
try: A.get("https://x", wait=waits.append); raise SystemExit("FAIL should give up after 4 tries")
except ValueError: pass

# ESPN down for the whole run: roll leaves the app's fixtures alone and reports no change (so nothing is saved)
real = A.get
def down(url, *a, **k): raise ValueError("Expecting value: line 1 column 1 (char 0)")
A.get = down
data = json.loads((Path(A.D) / "data.json").read_text()); before = copy.deepcopy(data)
assert A.roll(copy.deepcopy(data)) is False, "ESPN down: no change reported"
assert data == before
A.get = real
print("AUTO PASS")
