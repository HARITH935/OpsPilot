#!/usr/bin/env bash
# The investigation on the cluster's real data (step 9.3). Runs late in the k8s workflow, after the load test and the
# pod kills, so Jaeger has the saga's traces and Kubernetes has killed and replaced pods and their events to find (a
# deleted pod's replacement starts at 0 restarts: pod-kill-check.sh makes no container restart). One hand-made alert in
# C05's shape: the api-gateway's 5xx share and a signal on order-service. Then:
#   1. the investigation finishes: the dependency analysis and the five specialists, every tool answering;
#   2. the graph is the shop's real one, from Jaeger: at least 4 services, the saga's services in a circle;
#   3. the root candidate is order-service (the failing service behind the gateway), and each source has evidence about
#      it: its logs, its traces, its pods, its rollout history;
#   4. what the tools answered (AGENT_RECORD_DIR in the pod, set by agent-up.sh), the alert and the resulting incident
#      are copied to <out>: the replay test (agent/tests/test_investigation_recorded.py) runs the same investigation
#      on them without a cluster and must reach the same result.
# Needs agent-up.sh (with AGENT_RECORD_DIR) and the obs stack. Usage: deploy/k3s/investigation-check.sh <out-dir>
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-investigation-recorded}
record=${AGENT_RECORD_DIR:-/tmp/investigation-recorded}

source deploy/k3s/agent-lib.sh   # kafka, send, alert, connect, get, until_true, fail, at, uuid
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

connect
# Only this investigation's answers in the recording: anything earlier in this pod goes first
kubectl exec --namespace opspilot-agent deploy/agent -- python -c \
  "import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$record"

incident=$(uuid)
message=$(alert "$(uuid)" "$incident" api-gateway error_share_5xx "$(at 0)" order-service.restarts)
send "$message"
until_true "/api/incidents/$incident" '[.timeline[] | select(.step == "gather")] | length == 1' \
  || fail "incident $incident was not investigated within 90 s"
incident_json=$(get "/api/incidents/$incident")

echo "The investigation, step by step:"
echo "$incident_json" | jq -r '.timeline[] | "  \(.step): \(.summary[:400])"'
echo "$incident_json" | jq -c '{root_candidates, blast_radius, investigated}'

# ── 1. finished, every tool answering ─────────────────────────────────────────────────────────────────────────────
sources=$(echo "$incident_json" | jq -c '[.evidence[].source] | unique')
if [[ $sources == '["changes","k8s","logs","metrics","traces"]' ]]; then ok "evidence from every source: $sources"
else bad "evidence from $sources, want changes, k8s, logs, metrics, traces"; fi
missing=$(echo "$incident_json" | jq -r '[.evidence[] | select(.summary | startswith("no answer")) | .query] | join("; ")')
if [[ -z $missing ]]; then ok "every tool answered ($(echo "$incident_json" | jq '.evidence | length') pieces of evidence)"
else bad "no answer from: $missing"; fi

# ── 2. the real graph ─────────────────────────────────────────────────────────────────────────────────────────────
graph=$(echo "$incident_json" | jq -c '[.evidence[] | select(.query | startswith("jaeger.service_dependencies"))][0]')
links=$(echo "$graph" | jq '.detail | fromjson | .edges | length')
services=$(echo "$graph" | jq '.detail | fromjson | [.edges[] | .caller, .callee] | unique | length')
if (( services >= 4 && links >= 4 )); then ok "Jaeger's graph: $services services, $links links"
else bad "Jaeger's graph has $services services and $links links (want ≥ 4 each)"; fi
if echo "$graph" | jq -e '.summary | contains("in a circle")' > /dev/null; then ok "the saga's circle found: $(echo "$graph" | jq -r .summary)"
else bad "no circle in the graph: $(echo "$graph" | jq -r .summary)"; fi

# ── 3. the root candidate, and evidence about it from every side ─────────────────────────────────────────────────
root=$(echo "$incident_json" | jq -r '.root_candidates[0]')
if [[ $root == order-service ]]; then ok "root candidate: order-service (behind the alarming api-gateway)"
else bad "root candidate: $root, want order-service"; fi
for query in 'loki.top_errors(' 'jaeger.find_error_traces(' 'kubernetes.rollout_history('; do
  if echo "$incident_json" | jq -e --arg q "$query" \
       '[.evidence[] | select((.query | startswith($q)) and (.query | contains("order-service")))] | length == 1' > /dev/null
  then ok "$query… about order-service"; else bad "no $query… about order-service"; fi
done
if echo "$incident_json" | jq -e '[.evidence[] | select(.query == "kubernetes.get_pods({})")] | length == 1' > /dev/null
then ok "every pod of opspilot-apps: $(echo "$incident_json" | jq -r '.evidence[] | select(.query == "kubernetes.get_pods({})") | .summary[:200]')"
else bad "no kubernetes.get_pods({}) evidence"; fi
# An empty answer must not stand for "no errors": every service with traffic gets a 5xx share, 0 % included
errors=$(echo "$incident_json" | jq -r '[.evidence[] | select(.summary | startswith("share of 5xx"))][0].summary')
if [[ $errors == *api-gateway* ]]; then ok "$errors"; else bad "the 5xx share names no api-gateway: $errors"; fi
# The helm tests' finished pods (phase Succeeded, 0/1 ready by design) are not counted as unwell
if echo "$incident_json" | jq -e '.evidence[] | select(.query == "kubernetes.get_pods({})") | .summary | contains("(Succeeded)") | not' > /dev/null
then ok "finished helm test pods are not counted as unwell"; else bad "a finished pod counted as unwell"; fi

# ── 4. the recording, for the replay test ─────────────────────────────────────────────────────────────────────────
mkdir -p "$out"
if kubectl exec --namespace opspilot-agent deploy/agent -- tar -C "$record" -cf - . | tar -C "$out" -xf -; then
  echo "$message" | jq . > "$out/alert.json"
  echo "$incident_json" | jq . > "$out/incident.json"
  ok "recorded: $(ls "$out" | tr '\n' ' ')($(du -sh "$out" | cut -f1))"
else
  bad "could not copy the recorded answers out of the pod"
fi

if (( failed )); then
  kubectl logs --namespace opspilot-agent deploy/agent --tail=60 || true
  echo "The investigation: something failed (above)"
  exit 1
fi
echo "The investigation: every source answered, the real graph, order-service found behind the gateway"
