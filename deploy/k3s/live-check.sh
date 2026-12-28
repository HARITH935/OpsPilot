#!/usr/bin/env bash
# "Break it yourself", proven in a real browser on the lab's cluster (step 12.7, ADR 0040): Phase 12's acceptance. A
# visitor breaks the shop on the Chaos Lab page and is taken to the live incident; an admin approves the plan on the
# page; the executor carries it out and the shop recovers. The test itself: dashboard/live/break-it.live.ts.
# Needs the whole lab: chaos-up.sh, detector-up.sh, agent-up.sh with its model on, chaos-api-up.sh, the page itself
# (dashboard-up.sh); and a gateway that knows /api/chaos. CI only (the chaos workflow's "live" button): the agent's model spends free Gemini quota.
# Usage: DEMO_USERS_PASSWORD=... deploy/k3s/live-check.sh <folder for the pictures and live.json>
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd)
cd "$(dirname "$0")/../.."
: "${DEMO_USERS_PASSWORD:?the demo users password of deploy/docker/.env}"
export DEMO_USERS_PASSWORD

# Shoppers all the time, as many as the lab's scenarios use: without shoppers nothing can look wrong
(cd loadgen && exec uv run locust --headless -u 5 -r 5 -t 170m --host http://localhost --only-summary) > "$out/shoppers.log" 2>&1 &
shoppers=$!
kubectl port-forward --namespace opspilot-agent deploy/anomaly-detector 18090:8090 > /tmp/detector-forward.log 2>&1 &
forward=$!
trap 'pkill -P $shoppers 2> /dev/null; kill $shoppers $forward 2> /dev/null || true' EXIT   # Locust is a child of `uv run`

# The detector scores a service once it has 10 minutes of complete data: until then it could not notice anything.
# After 25 minutes order-service's score is enough: the fault goes in there (C05), and another service can have a gap
status() { curl -sf -m 5 http://localhost:18090/status; }
for minute in $(seq 1 25); do
  if status | jq -e '.services | length > 0 and all(.[]; .score != null)' > /dev/null 2>&1; then break; fi
  sleep 60
done
echo "Scores after $minute minutes of shopping: $(status | jq -c '.services | map_values(.score)')"
status | jq -e '.services["order-service"].score != null' > /dev/null || { echo "::error::the detector can't score order-service, so it could not notice the fault"; exit 1; }

cd dashboard
LIVE_RESULTS="$out" LIVE_PAGE=http://localhost npm run test:live -- break-it
