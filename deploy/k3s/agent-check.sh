#!/usr/bin/env bash
# The agent on a real cluster (step 9.1): real Kafka, the real CloudNativePG Postgres, the real network rules. Hand-made
# AnomalyDetected messages go onto opspilot.incidents (the detector only alarms after 10 min of shopping, which this
# cluster doesn't do), then it checks:
#   1. an alert becomes an incident (SEV1 for a 5xx signal), its triage step reaches opspilot.timeline, and it is
#      investigated (9.3): the dependency analysis and the five specialists, evidence from every source;
#   2. the same message again is a duplicate: nothing changes;
#   3. another service's alert 30 s later joins the same incident and that new service starts a second round, which
#      says why it began (9.8);
#   4. the pod is deleted: the new one still has the incident (Postgres checkpoints), and still knows the first alert;
#   5. the incident history is reachable through the front door (12.2b): POST /graphql lists the incident, the REST
#      answer leaves out the tools' raw output, GET /graphql is refused;
#   6. the control-plane cache (12.3): GraphQL reads are answered from redis-control, a new incident is in the list
#      within a second although the page before was cached, and with redis-control scaled to 0 the answers are the same
#      (fail-open) and come back from Redis once it is back;
#   7. the memory (11.1): the runbooks are embedded by the model baked into the image and the pod stays within its memory.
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
# finished rounds: with an LLM a round ends at plan (10.1: after conclude), else at gather
if [[ $llm == true ]]; then last=plan status=escalated; else last=gather status=investigating; fi
rounds="[.timeline[] | select(.step == \"$last\")] | length"
until_true "/api/incidents/$incident" ".severity == \"SEV1\" and ($rounds) == 1" \
  || fail "no investigated incident $incident with severity SEV1 within 90 s"
get "/api/incidents/$incident" | jq -c '{severity, affected_services, root_candidates, blast_radius, investigated,
  timeline: [.timeline[] | "\(.step): \(.summary[:160])"]}'
get "/api/incidents/$incident" | jq -e --arg status "$status" '
    ([.evidence[].source] | unique | map(select(. != "memory"))) == ["changes", "k8s", "logs", "metrics", "traces"]
    and (["changes_agent", "dependency_analysis", "gather", "k8s_agent", "logs_agent", "metrics_agent",
      "traces_agent", "triage"] - [.timeline[].step]) == []
    and .status == $status and (.root_candidates | length) >= 1' > /dev/null \
  || fail "the investigation is missing a step, a source of evidence or a root candidate, or isn't $status"
if [[ $llm == true ]]; then
  get "/api/incidents/$incident" | jq -e '([.timeline[] | select(.step == "hypotheses")][0].summary
      | contains("LLM_KILL_SWITCH")) and .root_cause == null' > /dev/null \
    || fail "with the kill switch on, the round should end escalated and say why"
  echo "   escalated, as the kill switch demands: $(get "/api/incidents/$incident" | jq -r '[.timeline[] | select(.step == "conclude")][-1].summary')"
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

echo "3. Another service's alert 30 s later joins it and starts the second round"
send "$(alert "$(uuid)" "$(uuid)" api-gateway latency_p95_s "$(at 30)")"
until_true "/api/incidents/$incident" ".affected_services == [\"order-service\", \"api-gateway\"] and ($rounds) == 2" \
  || fail "the second alert didn't join incident $incident, or its new service wasn't investigated"
second=$(get "/api/incidents/$incident" | jq -r '[.timeline[] | select(.step == "dependency_analysis")][1].summary')
[[ $second == "look 2, because a service no look has seen alarmed (api-gateway): "* ]] \
  || fail "the second round doesn't say why it began: ${second:0:160}"
echo "   ${second:0:110}"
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

echo "6. The control-plane cache (12.3): from Redis, an update visible at once, Redis down changes no answer"
gql() { curl -s -m 15 -H 'Content-Type: application/json' -d "$1" http://localhost:19000/graphql; }   # straight to the agent: no gateway rate limit
list='{"query":"{ incidents(first: 20) { edges { node { id severity } } } }"}'
health='{"query":"{ serviceHealth { name errorShare } }"}'
in_list() { jq -e --arg i "$1" '[.data.incidents.edges[].node.id] | index($i) != null' > /dev/null; }
triaged() { jq -e --arg i "$1" '[.data.incidents.edges[].node | select(.id == $i) | .severity] == ["SEV1"]' > /dev/null; }
requests() { get /metrics | awk -v c="cache=\"$1\",result=\"$2\"" 'index($0, "cache_requests_total{" c "}") == 1 {print $2}' | head -n 1; }
errors() { get /metrics | awk '/^cache_errors_total/ {s += $2} END {print s + 0}'; }
timed() { curl -s -m 15 -o /dev/null -w '%{time_total}' -H 'Content-Type: application/json' -d "$1" http://localhost:19000/graphql | awk '{printf "%d", $1 * 1000000}'; }
average_ms() { local total=0 i; for i in $(seq 1 20); do total=$((total + $(timed "$1"))); done; awk -v t="$total" 'BEGIN {printf "%.1f", t / 20000}'; }

hits0=$(requests incident_list hit); hits0=${hits0:-0}
gql "$list" > /dev/null; gql "$list" > /dev/null
hits1=$(requests incident_list hit); hits1=${hits1:-0}
(( hits1 > hits0 )) || fail "two identical incident lists, and Redis answered none of them (hits $hits0 -> $hits1)"
echo "   the incident list was answered from Redis (hits $hits0 -> $hits1)"

late=$(uuid)   # a new incident: its alert is 25 min older than every other, so it joins none of them
gql "$list" | in_list "$late" && fail "incident $late is in the list before it exists"
news0=$(get /status | jq '.alerts.new_incident')
send "$(alert "$(uuid)" "$late" payment-service error_share_5xx "$(at -1500)")"
# The incident's checkpoint exists after its first step (triage); from then on the list must show it, with its severity,
# although the investigation goes on for seconds and the page before was cached for 60 s (12.6a: the row and the cache
# follow every graph step, and assign() tells the cache).
until_true "/api/incidents/$late" '.severity != null' || fail "the new incident $late was not opened within 90 s"
seen=no
for tries in $(seq 1 10); do   # 1 s, 0.1 s apart
  if gql "$list" | triaged "$late"; then seen=yes; break; fi
  sleep 0.1
done
[[ $seen == yes ]] || fail "incident $late, opened and triaged, was not in GraphQL's list with SEV1 a second later: the cached page stayed, or the row waits for the end of the investigation"
echo "   the new incident was in the list, SEV1, at try $tries of 10 (0.1 s apart) after it opened, though the page before was cached"
if get /status | jq -e ".alerts.new_incident == $news0" > /dev/null; then echo "   (its investigation was still running: it showed up before the end)"; fi
# Redis goes down next: let the investigation finish first, or its row writes would fail to tell the cache (and make it
# skip Redis for 300 s, which is right but not what the check below is about)
until_true /status ".alerts.new_incident > $news0" || fail "the investigation of $late did not finish within 90 s"

health_answers() { gql "$health" | jq -e '.data.serviceHealth != null and (.errors | not)' > /dev/null && echo yes || echo no; }
health_before=$(health_answers)   # Prometheus may have nothing to say yet: then it must say the same without Redis
cached_list=$(average_ms "$list"); cached_health=$(average_ms "$health")
hits2=$(requests incident_list hit)
echo "   Redis down: scaling redis-control to 0"
errors0=$(errors)
kubectl scale statefulset/redis-control --namespace opspilot-agent --replicas=0
kubectl wait --namespace opspilot-agent --for=delete pod/redis-control-0 --timeout 60s
gql "$list" | in_list "$late" || fail "with redis-control down, GraphQL no longer lists $late"
[[ $(health_answers) == "$health_before" ]] || fail "with redis-control down, serviceHealth answers differently (before: $health_before)"
(( $(errors) > errors0 )) || fail "redis-control is down and no cache error was counted"
echo "   the same answers without Redis; $(( $(errors) - errors0 )) cache errors counted"
plain_list=$(average_ms "$list"); plain_health=$(average_ms "$health")
kubectl scale statefulset/redis-control --namespace opspilot-agent --replicas=1
kubectl rollout status statefulset/redis-control --namespace opspilot-agent --timeout 2m
back=no
for _ in $(seq 1 30); do   # the cache looks at Redis again after its 5 s pause
  gql "$list" > /dev/null; gql "$list" > /dev/null
  if (( $(requests incident_list hit) > hits2 )); then back=yes; break; fi
  sleep 1
done
[[ $back == yes ]] || fail "redis-control is back and GraphQL still doesn't read from it"
echo "   redis-control back: answered from Redis again"
echo "   mean of 20 answers, straight from the agent (ms): incident list ${cached_list} with Redis vs ${plain_list} without; serviceHealth ${cached_health} vs ${plain_health}"

echo "7. The memory (11.1, ADR 0034): pgvector's tables are set up and the runbooks are embedded by the model in the image"
# The log line of the runbook indexing (a thread of the pod: the model loads on the first text, ~1 min on a CI CPU). The
# pod was restarted in 4., so its line may say "0 embedded now": the first pod's work stays in the database.
indexed=""
for _ in $(seq 1 60); do
  indexed=$(kubectl logs --namespace opspilot-agent deploy/agent | grep -oE "memory: [0-9]+ runbook sections, [0-9]+ embedded now" | tail -1 || true)
  [[ -n $indexed ]] && break
  sleep 5
done
[[ -n $indexed ]] || fail "the memory never said its runbooks were indexed (off? $(kubectl logs --namespace opspilot-agent deploy/agent | grep -E 'memory' | tail -3))"
sections=$(grep -oE "[0-9]+ runbook sections" <<<"$indexed" | grep -oE "^[0-9]+")
(( sections >= 60 )) || fail "only $sections runbook sections were found in the image (12 runbooks × ~7)"
echo "   $indexed"
restarts=$(kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=agent -o jsonpath='{.items[0].status.containerStatuses[0].restartCount}')
[[ $restarts == 0 ]] || fail "the agent pod restarted $restarts times since it was replaced: the model may not fit its memory limit"

get /status | jq -c .
get /metrics | grep '^agent_' || true
get /metrics | grep -E '^cache_(requests|errors)_total' || true
if ! get /status | jq -e '.alerts.invalid == 0 and .publishFailures == 0' > /dev/null; then
  fail "an alert was invalid or a step wasn't published"
fi
# The restart (4.) reset the counters: the second round's refusal was counted by the old pod
if [[ $llm == true ]] && ! get /status | jq -e '.llm.calls == 0 and .llm.failed == 0' > /dev/null; then
  fail "with the kill switch on, the model was asked"
fi
echo "The agent: incident, investigation, duplicate, join, restart and the control-plane cache all as expected"
