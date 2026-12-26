#!/usr/bin/env bash
# Save the new Edutale to main, wait for GitHub Pages, then have tickertales.in
# add it. Fails the run if the site didn't take it, so it can't go unnoticed.
set -uo pipefail
SLUG=$(python -c "import json; print(json.load(open('docs/edutales/latest.json'))['slug'])")
git add docs/edutales logs/edutales_usage.csv
git commit -q -m "Edutale: $SLUG ($(date -u +%Y-%m-%d))"
pushed=0
for i in 1 2 3 4 5; do
  if git pull -q --rebase origin main && git push -q origin HEAD:main; then pushed=1; break; fi
  sleep $((i * 5))
done
[ $pushed = 1 ] || { echo "::error::Could not save $SLUG."; exit 1; }

# Pages takes 1-3 minutes, and its cache can lag behind that.
for i in $(seq 1 40); do
  out=$(curl -sS -m 60 -X POST https://www.tickertales.in/api/education/sync || true)
  if echo "$out" | grep -q '"ok":true' && echo "$out" | grep -q "\"slug\":\"$SLUG\""; then
    echo "Live: $out"
    echo "Published: https://www.tickertales.in/education/$SLUG" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 0
  fi
  sleep 20
done
echo "::error::$SLUG was written but tickertales.in did not add it. Last answer: $out"
exit 1
