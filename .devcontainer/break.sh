#!/usr/bin/env bash
# The four faults the page has no button for (step 12.9, ADR 0045): only the scenarios marked public have one (ADR 0040).
#   .devcontainer/break.sh C09
# The fault stays in for 30 minutes at most. OpsPilot's plan is answered on the page, as for any other. Ctrl+C takes the
# fault out at once. Needs .devcontainer/start.sh to be through, and no other fault in the shop.
set -euo pipefail
cd "$(dirname "$0")/../chaos"

id=${1:-}
id=${id^^}
case $id in
  C03 | C06 | C09 | C10) ;;
  C01 | C02 | C04 | C05 | C07 | C08 | C11 | C12) echo "$id has a button on the page: Break it yourself."; exit 1 ;;
  *) echo "Which one?   .devcontainer/break.sh C03   (or C06, C09, C10)"
     uv run --no-sync python run.py --list | grep private
     exit 1 ;;
esac

# Prometheus through the cluster's API server: the runner reads there whether the fault shows
kubectl proxy --port 8001 > /dev/null 2>&1 &
proxy=$!
trap 'kill $proxy 2> /dev/null || true' EXIT
prometheus=http://localhost:8001/api/v1/namespaces/opspilot-obs/services/obs-kube-prometheus-stack-prometheus:9090/proxy
curl -sf --retry 15 --retry-delay 1 --retry-all-errors "$prometheus/-/ready" > /dev/null

DEMO_USERS_PASSWORD=$(grep '^DEMO_USERS_PASSWORD=' ../deploy/docker/.env | cut -d= -f2-)
export DEMO_USERS_PASSWORD
echo "Once the fault is in, watch the page: Incidents. Ctrl+C here takes it out again."
uv run --no-sync python run.py --scenario "$id" --hold-at-least 1800 --cooldown 0 --prometheus "$prometheus" --shop http://localhost
