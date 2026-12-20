#!/bin/bash
# Usage: app/publish.sh "commit message"
# Builds and tests the app (test/check.sh). Only if every check passes does it copy the site to the
# repository root, commit, rebase onto GitHub's latest (the daily GitHub job may have pushed) and push.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"; R="$(cd "$D/.." && pwd)"; MSG="${1:-Daily update}"
bash "$D/test/check.sh"
cp "$D/site/index.html" "$D/site/data.json" "$D/site/sw.js" "$D/site/manifest.webmanifest" "$D/site/fixtures.ics" "$D/site/"*.png "$D/site/.nojekyll" "$R/"
cd "$R"
if [ -n "${GIT_NAME:-}" ]; then git config user.name "$GIT_NAME"; git config user.email "$GIT_EMAIL"; fi
git add -A
if git diff --cached --quiet; then echo "nothing to push"; else
  git -c user.name="${GIT_NAME:-$(git config user.name || echo lfc-tracker)}" -c user.email="${GIT_EMAIL:-$(git config user.email || echo noreply@users.noreply.github.com)}" commit -q -m "$MSG" -m "${COMMIT_TRAILER:-Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_017xbLFTTbS5T6k95jYujqvt}"
fi
ok=0
for i in 1 2 3 4; do
  if ! git pull -q --rebase origin main; then git rebase --abort 2>/dev/null || true; echo "PUSH FAILED: GitHub has conflicting changes; pull, merge and rerun"; exit 1; fi
  if git push -q origin HEAD:main; then ok=1; break; fi; sleep $((i*2))
done
[ "$ok" = 1 ] || { echo "PUSH FAILED"; exit 1; }
echo "PUSHED $(git rev-parse --short HEAD)"
# keep a readable copy in the project folder for other Claude threads (not used by GitHub)
if [ -d /mnt/project-files ]; then mkdir -p /mnt/project-files/liverpool-lineup && cp -r "$D/." /mnt/project-files/liverpool-lineup/ 2>/dev/null || true; fi
