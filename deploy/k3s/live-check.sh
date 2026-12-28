#!/usr/bin/env bash
# "Break it yourself", proven in a real browser on the lab's cluster (step 12.7, ADR 0040): Phase 12's acceptance. A
# visitor breaks the shop on the Chaos Lab page and is taken to the live incident; an admin approves the plan on the
# page; the executor carries it out and the shop recovers. The test itself: dashboard/live/break-it.live.ts.
# Needs the whole lab: chaos-up.sh, detector-up.sh, agent-up.sh with its model on, chaos-api-up.sh, the page itself
# (dashboard-up.sh); and a gateway that knows /api/chaos. CI only (the chaos workflow's "live" button): the agent's model
# spends free Gemini quota.
# The visitor's fault is C01, a setting with a typo. This story tests the button, the page and the repair, and it can only
# end well if the agent finds the cause. It named C01's in all five runs saved in evals/results. C05's too, but here, on
# 2026-12-28, it was wrong about C05 three times in a row. How often it is right at all is what the graded runs measure.
#   LIVE_SCENARIO=C05   another one that needs an approved rollback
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

export LIVE_SCENARIO=${LIVE_SCENARIO:-C01}
service=$(jq -r --arg id "$LIVE_SCENARIO" '.scenarios[] | select(.id == $id) | .truthService' dashboard/public/recorded/scenarios.json)
: "${service:?no scenario $LIVE_SCENARIO}"

# The detector scores a service once it has 10 minutes of complete data: until then it could not notice anything.
# After 25 minutes the score of the service that is about to break is enough: another one can have a gap
status() { curl -sf -m 5 http://localhost:18090/status; }
for minute in $(seq 1 25); do
  if status | jq -e '.services | length > 0 and all(.[]; .score != null)' > /dev/null 2>&1; then break; fi
  sleep 60
done
echo "Scores after $minute minutes of shopping: $(status | jq -c '.services | map_values(.score)')"
status | jq -e --arg service "$service" '.services[$service].score != null' > /dev/null || { echo "::error::the detector can't score $service, so it could not notice the fault"; exit 1; }

# A visitor comes to a shop that runs well. In its first minutes the scores still swing, and a swing can raise an alarm.
# An alarm joins an incident whose latest one is less than 5 minutes old (agent/app/triage.py), so the visitor's fault
# would get what is left of that incident's three looks: on 2026-12-28 only the last, 38 seconds after the fault. So the
# story begins when nothing has alarmed for 6 minutes. After 20 minutes it begins anyway: a busy shop is a shop too
alarms() { status | jq '[.services[].published] | add'; }
quiet=0
before=$(alarms)
for _ in $(seq 1 40); do
  if ((quiet >= 360)); then break; fi
  sleep 30
  now=$(alarms)
  if [ "$now" = "$before" ]; then quiet=$((quiet + 30)); else quiet=0; before=$now; fi
done
echo "$before alarms since the detector started, none in the last $quiet seconds: the visitor comes in"

cd dashboard
LIVE_RESULTS="$out" LIVE_PAGE=http://localhost npm run test:live -- break-it
