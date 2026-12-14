#!/usr/bin/env bash
# The agent on a real cluster (step 9.1): real Kafka, the real CloudNativePG Postgres, the real network rules. Hand-made
# AnomalyDetected messages go onto opspilot.incidents (the detector only alarms after 10 min of shopping, which this
# cluster doesn't do), then it checks:
#   1. an alert becomes an incident (SEV1 for a 5xx signal) and its triage step reaches opspilot.timeline;
#   2. the same message again is a duplicate: nothing changes;
#   3. another service's alert 30 s later joins the same incident;
#   4. the pod is deleted: the new one still has the incident (Postgres checkpoints), and still knows the first alert.
# Needs agent-up.sh first. Usage: deploy/k3s/agent-check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

broker=$(kubectl get pods --namespace opspilot-data -l strimzi.io/name=kafka-kafka -o jsonpath='{.items[0].metadata.name}')
kafka() { kubectl exec -i --namespace opspilot-data "$broker" -- "/opt/kafka/bin/$1" --bootstrap-server localhost:9092 "${@:2}"; }
uuid() { cat /proc/sys/kernel/random/uuid 2> /dev/null || uuidgen | tr 'A-Z' 'a-z'; }

forward=""
connect() {   # a port-forward to the agent's pod (the network rules let only Prometheus in; this enters the pod directly)
  [[ -n $forward ]] && kill "$forward" 2> /dev/null || true
  kubectl port-forward --namespace opspilot-agent deploy/agent 19000:9000 > /tmp/agent-forward.log 2>&1 &
  forward=$!
  curl -sf --retry 15 --retry-delay 1 --retry-connrefused -m 5 http://localhost:19000/healthz/ready > /dev/null
}
trap '[[ -n $forward ]] && kill $forward 2> /dev/null || true' EXIT
get() { curl -sf -m 5 "http://localhost:19000$1"; }
fail() {
  echo "::error::$1"
  get /status || true
  kubectl logs --namespace opspilot-agent deploy/agent --tail=40 || true
  exit 1
}

# One AnomalyDetected envelope on one line, as the detector writes it (camelCase, §B2.1 + §B4)
alert() {   # event_id incident_id service feature occurredAt
  jq -cn --arg e "$1" --arg i "$2" --arg s "$3" --arg f "$4" --arg t "$5" '{
    eventId: $e, eventType: "AnomalyDetected", aggregateId: $i, occurredAt: $t, traceId: null, version: 1,
    payload: {incidentId: $i, service: $s, score: 1.5, threshold: 0.01,
      topSignals: [{column: "\($s).\($f)", error: 1.0, normal: 0.001, ratio: 1000.0}],
      windowStart: $t, windowEnd: $t, modelVersion: "agent-check"}}'
}
send() { printf '%s\n' "$1" | kafka kafka-console-producer.sh --topic opspilot.incidents; }
# Waits until the jq test holds on $1's answer: 60 s at most
until_true() {
  for _ in $(seq 1 60); do
    if get "$1" 2> /dev/null | jq -e "$2" > /dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

connect
now=$(date -u +%s)
at() { date -u -d "@$((now + $1))" +%Y-%m-%dT%H:%M:%SZ 2> /dev/null || date -u -r "$((now + $1))" +%Y-%m-%dT%H:%M:%SZ; }
first_event=$(uuid) incident=$(uuid)
first=$(alert "$first_event" "$incident" order-service error_share_5xx "$(at 0)")

echo "1. An alert becomes an incident"
send "$first"
until_true "/api/incidents/$incident" '.severity == "SEV1" and (.timeline | length) == 1' \
  || fail "no incident $incident with severity SEV1 within 60 s"
get "/api/incidents/$incident" | jq -c '{severity, affected_services, timeline: [.timeline[].summary]}'
steps=$(kafka kafka-console-consumer.sh --topic opspilot.timeline --from-beginning --timeout-ms 10000 2> /dev/null || true)
echo "$steps" | jq -e --arg i "$incident" 'select(.aggregateId == $i and .eventType == "AgentStepCompleted"
    and .payload.step == "triage" and .payload.severity == "SEV1")' > /dev/null \
  || fail "no AgentStepCompleted for $incident on opspilot.timeline"
echo "   its triage step is on opspilot.timeline"

echo "2. The same message again is a duplicate"
send "$first"
until_true /status '.alerts.duplicate >= 1' || fail "the repeated alert was not recognised"
get "/api/incidents/$incident" | jq -e '(.alerts | length) == 1 and (.timeline | length) == 1' > /dev/null \
  || fail "the duplicate changed the incident"

echo "3. Another service's alert 30 s later joins it"
send "$(alert "$(uuid)" "$(uuid)" api-gateway latency_p95_s "$(at 30)")"
until_true "/api/incidents/$incident" '.affected_services == ["order-service", "api-gateway"]' \
  || fail "the second alert didn't join incident $incident"

echo "4. The pod is replaced: the incident is still there"
old=$(kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=agent -o jsonpath='{.items[0].metadata.name}')
kubectl delete pod --namespace opspilot-agent "$old" --wait=true
kubectl rollout status deploy/agent --namespace opspilot-agent --timeout 3m
connect
get "/api/incidents/$incident" | jq -e '(.alerts | length) == 2 and (.timeline | length) == 2 and .severity == "SEV1"' \
  > /dev/null || fail "after the restart incident $incident is gone or changed"
send "$first"   # the new process has nothing in memory: only Postgres can tell it this one is known
until_true /status '.alerts.duplicate >= 1' || fail "after the restart the first alert was not recognised"
get "/api/incidents/$incident" | jq -e '(.alerts | length) == 2' > /dev/null || fail "the replay changed the incident"

get /status | jq -c .
get /metrics | grep '^agent_' || true
if ! get /status | jq -e '.alerts.invalid == 0 and .publishFailures == 0' > /dev/null; then
  fail "an alert was invalid or a step wasn't published"
fi
echo "The agent: incident, duplicate, join and restart all as expected"
