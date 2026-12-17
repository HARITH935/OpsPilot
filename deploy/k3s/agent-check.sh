#!/usr/bin/env bash
# The agent on a real cluster (step 9.1): real Kafka, the real CloudNativePG Postgres, the real network rules. Hand-made
# AnomalyDetected messages go onto opspilot.incidents (the detector only alarms after 10 min of shopping, which this
# cluster doesn't do), then it checks:
#   1. an alert becomes an incident (SEV1 for a 5xx signal), its triage step reaches opspilot.timeline, and it is
#      investigated (9.3): the dependency analysis and the five specialists, evidence from every source;
#   2. the same message again is a duplicate: nothing changes;
#   3. another service's alert 30 s later joins the same incident, and that new service starts a second round;
#   4. the pod is deleted: the new one still has the incident (Postgres checkpoints), and still knows the first alert;
#   5. the incident history is reachable through the front door (12.2b): POST /graphql lists the incident, the REST
#      answer leaves out the tools' raw output, GET /graphql is refused.
# With an LLM (9.4; agent-up.sh with GEMINI_API_KEY and AGENT_LLM_OFF=true) the kill switch is on here: each round
# ends escalated, with the reason on its timeline, and the model is never asked (no quota spent on these checks).
# investigation-check.sh asks for more of the investigation later, when the cluster has restarts and traces to find.
# Needs agent-up.sh first. Usage: deploy/k3s/agent-check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

source deploy/k3s/agent-lib.sh   # kafka, send, alert, connect, get, until_true, fail, at, uuid

connect
llm=$(get /status | jq 'has("llm")')   # true: the pod has a key, and its kill switch must be on here
if [[ $llm == true ]] && ! get /status | jq -e '.llm.killSwitch' > /dev/null; then
  fail "the agent has an LLM and its kill switch is off: these checks would spend Gemini quota"
fi
first_event=$(uuid) incident=$(uuid)
first=$(alert "$first_event" "$incident" order-service error_share_5xx "$(at 0)")

echo "1. An alert becomes an incident"
send "$first"
# finished rounds: with an LLM a round ends at conclude, else at gather
if [[ $llm == true ]]; then last=conclude status=escalated; else last=gather status=investigating; fi
rounds="[.timeline[] | select(.step == \"$last\")] | length"
until_true "/api/incidents/$incident" ".severity == \"SEV1\" and ($rounds) == 1" \
  || fail "no investigated incident $incident with severity SEV1 within 90 s"
get "/api/incidents/$incident" | jq -c '{severity, affected_services, root_candidates, blast_radius, investigated,
  timeline: [.timeline[] | "\(.step): \(.summary[:160])"]}'
get "/api/incidents/$incident" | jq -e --arg status "$status" '
    ([.evidence[].source] | unique) == ["changes", "k8s", "logs", "metrics", "traces"]
    and (["changes_agent", "dependency_analysis", "gather", "k8s_agent", "logs_agent", "metrics_agent",
      "traces_agent", "triage"] - [.timeline[].step]) == []
    and .status == $status and (.root_candidates | length) >= 1' > /dev/null \
  || fail "the investigation is missing a step, a source of evidence or a root candidate, or isn't $status"
if [[ $llm == true ]]; then
  get "/api/incidents/$incident" | jq -e '([.timeline[] | select(.step == "hypotheses")][0].summary
      | contains("LLM_KILL_SWITCH")) and .root_cause == null' > /dev/null \
    || fail "with the kill switch on, the round should end escalated and say why"
  echo "   escalated, as the kill switch demands: $(get "/api/incidents/$incident" | jq -r '.timeline[-1].summary')"
fi
echo "   investigated: $(get "/api/incidents/$incident" | jq -r '"\(.evidence | length) pieces of evidence, \([.evidence[] | select(.summary | startswith("no answer"))] | length) without an answer"')"
steps1=$(get "/api/incidents/$incident" | jq '.timeline | length')
steps=$(kafka kafka-console-consumer.sh --topic opspilot.timeline --from-beginning --timeout-ms 10000 2> /dev/null || true)
echo "$steps" | jq -e --arg i "$incident" 'select(.aggregateId == $i and .eventType == "AgentStepCompleted"
    and .payload.step == "triage" and .payload.severity == "SEV1")' > /dev/null \
  || fail "no AgentStepCompleted for $incident on opspilot.timeline"
echo "   its triage step is on opspilot.timeline"

echo "2. The same message again is a duplicate"
send "$first"
until_true /status '.alerts.duplicate >= 1' || fail "the repeated alert was not recognised"
get "/api/incidents/$incident" | jq -e --argjson n "$steps1" '(.alerts | length) == 1 and (.timeline | length) == $n' \
  > /dev/null || fail "the duplicate changed the incident"

echo "3. Another service's alert 30 s later joins it"
send "$(alert "$(uuid)" "$(uuid)" api-gateway latency_p95_s "$(at 30)")"
until_true "/api/incidents/$incident" ".affected_services == [\"order-service\", \"api-gateway\"] and ($rounds) == 2" \
  || fail "the second alert didn't join incident $incident, or its new service wasn't investigated"
steps3=$(get "/api/incidents/$incident" | jq '.timeline | length')

echo "4. The pod is replaced: the incident is still there"
old=$(kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=agent -o jsonpath='{.items[0].metadata.name}')
kubectl delete pod --namespace opspilot-agent "$old" --wait=true
kubectl rollout status deploy/agent --namespace opspilot-agent --timeout 3m
connect
get "/api/incidents/$incident" | jq -e --argjson n "$steps3" \
    '(.alerts | length) == 2 and (.timeline | length) == $n and .severity == "SEV1"' \
  > /dev/null || fail "after the restart incident $incident is gone or changed"
send "$first"   # the new process has nothing in memory: only Postgres can tell it this one is known
until_true /status '.alerts.duplicate >= 1' || fail "after the restart the first alert was not recognised"
get "/api/incidents/$incident" | jq -e '(.alerts | length) == 2' > /dev/null || fail "the replay changed the incident"

echo "5. The incident history through the front door (12.2b): Traefik -> api-gateway -> the agent, across namespaces"
door=${FRONT_DOOR:-http://localhost}
query='{"query":"{ incidents(first: 5) { edges { node { id severity status services } } } }"}'
answer=$(curl -s -m 15 -H 'Content-Type: application/json' -d "$query" "$door/graphql" || true)
echo "$answer" | jq -e --arg i "$incident" '[.data.incidents.edges[].node | select(.id == $i)][0]
    | .severity == "SEV1" and .status != null' > /dev/null \
  || fail "POST $door/graphql doesn't list incident $incident: ${answer:0:300}"
echo "   POST /graphql lists $incident"
rest=$(curl -s -m 15 "$door/api/incidents/$incident" || true)
echo "$rest" | jq -e '.incident_id and (.evidence | length) > 0' > /dev/null || fail "GET /api/incidents/$incident through the front door: ${rest:0:300}"
if grep -q '"detail"' <<< "$rest"; then fail "the public incident answer holds the tools' raw output (evidence detail)"; fi
echo "   GET /api/incidents/{id} answers, without the tools' raw output"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 15 "$door/graphql?query=%7Bincidents%7Bedges%7Bcursor%7D%7D%7D" || true)
[[ $code == 4* ]] || fail "GET /graphql answered $code: queries must not go through GET"
echo "   GET /graphql refused ($code)"

get /status | jq -c .
get /metrics | grep '^agent_' || true
if ! get /status | jq -e '.alerts.invalid == 0 and .publishFailures == 0' > /dev/null; then
  fail "an alert was invalid or a step wasn't published"
fi
# The restart (4.) reset the counters: the second round's refusal was counted by the old pod
if [[ $llm == true ]] && ! get /status | jq -e '.llm.calls == 0 and .llm.failed == 0' > /dev/null; then
  fail "with the kill switch on, the model was asked"
fi
echo "The agent: incident, investigation, duplicate, join and restart all as expected"
