#!/usr/bin/env bash
# What the anomaly detector saw during a chaos run (step 8.4): its /status and /metrics, its log, and every
# AnomalyDetected it put on opspilot.incidents, read back from Kafka. Written to <folder> (default detector-report/)
# and printed in short. A report, not a test: whether it detected each scenario in time is step 8.5's measurement.
# Fails only if the detector itself is broken: no successful poll, or events it couldn't deliver.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-detector-report}
mkdir -p "$out"

kubectl port-forward --namespace opspilot-agent deploy/anomaly-detector 18090:8090 > /tmp/detector-forward.log 2>&1 &
forward=$!
trap 'kill $forward 2> /dev/null || true' EXIT
curl -sf --retry 10 --retry-delay 1 --retry-connrefused -m 5 http://localhost:18090/status > "$out/status.json"
curl -sf -m 5 http://localhost:18090/metrics > "$out/metrics.txt"
kubectl logs --namespace opspilot-agent deploy/anomaly-detector > "$out/detector.log" 2>&1 || true

# The topic, from the start, with the Kafka image's own tools inside the broker pod (as the kafka chart's helm test)
broker=$(kubectl get pods --namespace opspilot-data -l strimzi.io/name=kafka-kafka -o jsonpath='{.items[0].metadata.name}')
kubectl exec --namespace opspilot-data "$broker" -- /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 --topic opspilot.incidents --from-beginning --timeout-ms 15000 \
  > "$out/incidents.jsonl" 2> "$out/consumer.log" || true   # it exits non-zero when the timeout ends the read

# The three SLO rules' alerts over the last 3 hours (Prometheus' ALERTS series: a point every 15 s while one fires),
# to grade the model against them (8.5, ADR 0023). Through the API server, like the runner's kubectl proxy.
end=$(date +%s)
query='ALERTS{alertstate="firing",alertname=~"LatencyP95AboveSLO|ErrorRateAboveSLO|SagaSlowerThanSLO"}'
kubectl get --raw "/api/v1/namespaces/opspilot-obs/services/obs-kube-prometheus-stack-prometheus:9090/proxy/api/v1/query_range?query=$(jq -rn --arg q "$query" '$q | @uri')&start=$((end - 10800))&end=$end&step=15" \
  > "$out/alerts.json" || echo '{}' > "$out/alerts.json"   # an empty answer makes grading fail loudly, not pass

echo "Polls: $(jq -c .polls "$out/status.json"), waiting to be delivered: $(jq .pending "$out/status.json")"
echo "SLO alerts that fired: $(jq -r '[.data.result[]?.metric | "\(.alertname)\(if .job then " (\(.job))" else "" end)"] | if length == 0 then "none" else join(", ") end' "$out/alerts.json")"
# Per service: its newest score, or why there is none (the columns with empty steps in its newest 40)
jq -r '.services | to_entries[] | "  \(.key): score \(.value.score // "none")" +
       (if (.value.emptyInNewestWindow | length) > 0
        then "; empty in its newest window: " +
             ([.value.emptyInNewestWindow | to_entries[] | "\(.key | split(".")[1]) \(.value)/40"] | join(", "))
        else "" end)' "$out/status.json" || true
echo "AnomalyDetected on opspilot.incidents: $(grep -c . "$out/incidents.jsonl" || true)"
jq -r '"  \(.payload.windowEnd)  \(.payload.service)  \(.payload.score / .payload.threshold * 10 | floor / 10)× the line  " +
       ([.payload.topSignals[] | "\(.column | split(".")[1]) \(.ratio | floor)×"] | join(", "))' "$out/incidents.jsonl" || true

if ! jq -e '.polls.ok >= 1 and .pending == 0' "$out/status.json" > /dev/null; then
  echo "::error::the detector never polled successfully, or has events it couldn't deliver"
  exit 1
fi
