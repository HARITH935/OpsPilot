#!/usr/bin/env bash
# The four faults the page has no button for (step 12.9, ADR 0047): only the scenarios marked public have one (ADR 0040).
#   .devcontainer/break.sh C09
# The fault stays in until the plan you approve on the page has repaired it, 30 minutes at most. Ctrl+C takes it out at
# once. Needs .devcontainer/start.sh to be through, and no other fault in the shop.
set -euo pipefail
cd "$(dirname "$0")/../chaos"
LAB=$HOME/opspilot-lab

id=${1:-}
id=${id^^}
load=(--shop-has-shoppers)
case $id in
  C09 | C10) ;;
  C03 | C06) load=(--warmup-at-least 720) ;;
  C01 | C02 | C04 | C05 | C07 | C08 | C11 | C12) echo "$id has a button on the page: Break it yourself."; exit 1 ;;
  *) echo "Which one?   .devcontainer/break.sh C03   (or C06, C09, C10)"
     uv run --no-sync python run.py --list | grep private
     exit 1 ;;
esac

# One fault at a time: the button's own service refuses a second one, but it knows nothing of this script
if curl -sf -m 10 http://localhost/api/chaos | jq -e '.run.state | IN("checking", "broken", "recovering")' > /dev/null; then
  echo "A fault from the page is still in the shop. One at a time: wait until it is out."; exit 1
fi

# Prometheus through the cluster's API server: the runner reads there whether the fault shows
kubectl proxy --port 18001 > /dev/null 2>&1 &
proxy=$!
trap 'kill $proxy 2> /dev/null || true; rm -f "$LAB/own-shoppers"' EXIT
prometheus=http://localhost:18001/api/v1/namespaces/opspilot-obs/services/obs-kube-prometheus-stack-prometheus:9090/proxy
if ! curl -sf --retry 15 --retry-delay 1 --retry-all-errors "$prometheus/-/ready" > /dev/null; then
  echo "The monitoring doesn't answer. Is .devcontainer/start.sh through?"; exit 1
fi
DEMO_USERS_PASSWORD=$(grep '^DEMO_USERS_PASSWORD=' ../deploy/docker/.env | cut -d= -f2-)
export DEMO_USERS_PASSWORD

# C03 and C06 only show while people page through long order lists. The runner brings such shoppers, 12 minutes before
# the fault, as in CI: by then the detector takes them for normal. The everyday ones leave, and come back at the end
if [[ ${load[0]} == --warmup-at-least ]]; then
  touch "$LAB/own-shoppers"
  pkill -P "$(cat "$LAB/shoppers.pid")" || true
  echo "Other shoppers come in now, who page through long order lists. The fault follows in 12 minutes."
fi
echo "Once the fault is in, watch the page: Incidents. Ctrl+C here takes it out again."
trap : INT   # Ctrl+C is meant for the runner, which takes the fault out. This script goes on to its end
code=0
uv run --no-sync python run.py --scenario "$id" "${load[@]}" --until-repaired --cooldown 0 \
  --prometheus "$prometheus" --shop http://localhost || code=$?
# A rollback goes back to the version before. Once the fault is out, that is the version with the fault
echo "Does a plan about this fault still wait on the page? Reject it: undoing a release now would bring the fault back."
exit "$code"
