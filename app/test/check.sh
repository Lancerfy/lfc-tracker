#!/bin/bash
# Build, then refuse to publish unless the smoke/security test and the privacy check pass.
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"
cd "$D"
python3 -I build.py
python3 -c "import json;json.load(open('site/data.json'));json.load(open('db_payload.json'))"
python3 - <<'PY'
import json, datetime as dt
def t(v):
    x = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)
d = json.load(open("site/data.json"))
parts = [d.get("model", {}).get("updated"), d.get("proj", {}).get("updated")]
stale = [p for p in parts if p and t(p) > t(d["updated"])]
if stale: raise SystemExit("FAIL stale 'Updated' stamp: %s is older than %s" % (d["updated"], stale))
print("stamp ok", d["updated"], d["updatedLabel"])
PY
if grep -qiE "le11|loughborough|robrowley|@gmail|aged 27|\bRob('s)?\b" site/index.html site/data.json index.html; then echo "FAIL privacy: personal details found"; exit 1; fi
# the app's source files are public on GitHub too
if grep -rIliE "le11|loughborough|robrowley|@gmail|aged 27|\bRob('s)?\b" --exclude-dir=test --exclude-dir=node_modules . ; then echo "FAIL privacy: personal details in source files"; exit 1; fi
python3 -I test/ics_test.py "$D/site"
python3 -I test/injuries_test.py
python3 -I test/automation_test.py
python3 -I test/auto_test.py
python3 -I test/selfcheck_test.py
python3 -I test/bookings_test.py
python3 -I test/lineup_rules_test.py
python3 -I test/football_rules_test.py
python3 -I test/stale_test.py
python3 -I test/clubsite_test.py
python3 -I test/newsfeed_test.py
python3 -I test/stats_test.py
grep -q "id=\"calapple\" href=\"webcal://lancerfy.github.io/lfc-tracker/fixtures.ics\"" site/index.html || { echo "FAIL calendar button missing"; exit 1; }
NODE_PATH="$(npm root -g)" timeout 170 node test/smoke.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 60 node test/offline.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 60 node test/positions.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 60 node test/positions_generic.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 90 node test/predbar.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 400 node test/layout.js "$D/site"
NODE_PATH="$(npm root -g)" timeout 120 node test/clubsheet.js
NODE_PATH="$(npm root -g)" timeout 120 node test/bookingslive.js
node test/push.test.mjs
node test/predictor.test.mjs
node test/health.test.mjs
node test/sky.test.mjs
NODE_PATH="$(npm root -g)" timeout 120 node test/predictorui.mjs
NODE_PATH="$(npm root -g)" timeout 90 node test/pushui.js
NODE_PATH="$(npm root -g)" timeout 90 node test/webkit.js "$D/site"
echo "CHECK OK"
