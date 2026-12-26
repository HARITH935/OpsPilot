# Shared by agent-check.sh and investigation-check.sh (sourced, not run): talk to the agent and its Kafka topics on
# the kind cluster. Needs agent-up.sh first.

broker=$(kubectl get pods --namespace opspilot-data -l strimzi.io/name=kafka-kafka -o jsonpath='{.items[0].metadata.name}')
kafka() { kubectl exec -i --namespace opspilot-data "$broker" -- "/opt/kafka/bin/$1" --bootstrap-server localhost:9092 "${@:2}"; }
uuid() { cat /proc/sys/kernel/random/uuid 2> /dev/null || uuidgen | tr 'A-Z' 'a-z'; }

forward=""
connect() {   # a port-forward to the agent's pod (the network rules let only Prometheus in; this enters the pod directly)
  # Wait until the old one is gone: it holds the port a moment longer and resets whoever connects (curl's exit code 56)
  if [[ -n $forward ]]; then kill "$forward" 2> /dev/null || true; wait "$forward" 2> /dev/null || true; fi
  kubectl port-forward --namespace opspilot-agent deploy/agent 19000:9000 > /tmp/agent-forward.log 2>&1 &
  forward=$!
  curl -sf --retry 15 --retry-delay 1 --retry-all-errors -m 5 http://localhost:19000/healthz/ready > /dev/null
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
alert() {   # event_id incident_id service feature occurredAt [more top signals as "<service>.<feature>"]
  jq -cn --arg e "$1" --arg i "$2" --arg s "$3" --arg f "$4" --arg t "$5" '{
    eventId: $e, eventType: "AnomalyDetected", aggregateId: $i, occurredAt: $t, traceId: null, version: 1,
    payload: {incidentId: $i, service: $s, score: 1.5, threshold: 0.01,
      topSignals: ([("\($s).\($f)")] + $ARGS.positional | map({column: ., error: 1.0, normal: 0.001, ratio: 1000.0})),
      windowStart: $t, windowEnd: $t, modelVersion: "agent-check"}}' --args "${@:6}"
}
send() { printf '%s\n' "$1" | kafka kafka-console-producer.sh --topic opspilot.incidents; }
# Waits until the jq test holds on $1's answer: 90 s at most (an investigation starts five tool servers)
until_true() {   # <path> <jq condition> [seconds, default 90]
  for _ in $(seq 1 "${3:-90}"); do
    if get "$1" 2> /dev/null | jq -e "$2" > /dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

now=$(date -u +%s)
at() { date -u -d "@$((now + $1))" +%Y-%m-%dT%H:%M:%SZ 2> /dev/null || date -u -r "$((now + $1))" +%Y-%m-%dT%H:%M:%SZ; }
