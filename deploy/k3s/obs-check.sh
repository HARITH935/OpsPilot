#!/usr/bin/env bash
# Checks the observability stack that obs-up.sh installed into opspilot-obs (step 6.1a, ADR 0015):
#   deploy/k3s/obs-check.sh          (needs kubectl, curl, python3; reads GRAFANA_ADMIN_PASSWORD from deploy/docker/.env)
# Checks: every pod in opspilot-obs is Ready, every container in it has a memory limit (Part A §8) and none was ever
# killed for memory; Prometheus has its alert rules and scrapes its targets, and every one of
# them is "up" (the Kubernetes API server, the kubelets, kube-state-metrics, CoreDNS, the stack itself and — when the
# shop is installed — our four services, each with latency histograms, step 6.1b); Prometheus'
# alerts reach Alertmanager (the always-firing Watchdog alert); a test trace and a test log sent to the OpenTelemetry
# Collector arrive in Jaeger and Loki (step 6.2a); with the shop: Jaeger has all four services, an order's log line in
# Loki leads to its trace, which runs through all four services (one order = one trace, step 6.3), that trace id finds
# the order's logs in three services, and the services log JSON with trace_id (step 6.2c);
# Grafana answers, can query Prometheus and Loki, and lets in
# exactly the password from .env (through the Secret grafana-admin) — and refuses a wrong one. Since 6.5: our SLO
# alert rules are loaded and evaluate; the business metrics of step 6.4 exist; a burst of requests is rate-limited
# and counted; Grafana has our six dashboards, and every panel's query returns data through Grafana.
# Prometheus and Alertmanager are asked through the Kubernetes API server's proxy (kubectl get --raw): no port to open
# and no tool needed inside their images. Grafana needs a password sent along, which that proxy drops, so it gets a
# short kubectl port-forward instead.
set -euo pipefail
cd "$(dirname "$0")/../.."
NS=opspilot-obs
failed=0
forwards=""                                          # the port-forwards this script starts, stopped when it ends
trap 'kill $forwards 2> /dev/null || true' EXIT
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }
field() { python3 -c 'import json, sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1" 2>/dev/null || true; }

# The first pod with this app.kubernetes.io/name label in opspilot-obs, or nothing
pod_of() { kubectl get pods -n "$NS" -l "app.kubernetes.io/name=$1" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true; }
# GET a path on one port of a pod, through the API server:  raw <pod> <port> <path>
raw() { kubectl get --raw "/api/v1/namespaces/$NS/pods/$1:$2/proxy$3" 2>/dev/null || true; }

# Prometheus' /api/v1/targets → one line per target: job <TAB> health <TAB> last error
parse_targets() {
  python3 -c '
import json, sys
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    error = (t.get("lastError") or "").replace("\n", " ")[:150]
    print(t["labels"].get("job", "?"), t["health"], error, sep="\t")
' 2>/dev/null || true
}
# Alertmanager's /api/v2/alerts → the names of the alerts it holds, space-separated
parse_alertnames() {
  python3 -c '
import json, sys
print(" ".join(sorted({a["labels"].get("alertname", "?") for a in json.load(sys.stdin)})))
' 2>/dev/null || true
}
# Prometheus' /api/v1/rules → how many rule groups it loaded
parse_rule_groups() {
  python3 -c '
import json, sys
print(len(json.load(sys.stdin)["data"]["groups"]))
' 2>/dev/null || true
}
# Prometheus' /api/v1/rules → "<rules> <health> ..." of the named group, or "0" if it isn't loaded
parse_rule_group() {
  python3 -c '
import json, sys
for g in json.load(sys.stdin)["data"]["groups"]:
    if g["name"] == sys.argv[1]:
        print(len(g["rules"]), *sorted({r.get("health", "?") for r in g["rules"]}))
        break
else:
    print(0)
' "$1" 2>/dev/null || echo 0
}
# Prometheus' /api/v1/query answer → the "job" label of each result, space-separated
parse_query_jobs() {
  python3 -c '
import json, sys
print(" ".join(sorted(r["metric"].get("job", "?") for r in json.load(sys.stdin)["data"]["result"])))
' 2>/dev/null || true
}
# Prometheus' /api/v1/query answer → the given label of each result, space-separated (e.g. "consumergroup")
parse_query_label() {
  python3 -c '
import json, sys
print(" ".join(sorted({r["metric"].get(sys.argv[1], "?") for r in json.load(sys.stdin)["data"]["result"]})))
' "$1" 2>/dev/null || true
}
# Prometheus' /api/v1/query answer → the value of the first result ("" if there is none)
parse_query_value() {
  python3 -c '
import json, sys
r = json.load(sys.stdin)["data"]["result"]
print(r[0]["value"][1] if r else "")
' 2>/dev/null || true
}
# Jaeger's /api/v3/traces/<id> → how many spans the trace has (0 if Jaeger doesn't know it). The answer is the trace
# in OTLP's own JSON shape: {"result": {"resourceSpans": [{"scopeSpans": [{"spans": [...]}]}]}}
parse_span_count() {
  python3 -c '
import json, sys
result = json.load(sys.stdin).get("result") or {}
print(sum(len(ss.get("spans", [])) for rs in result.get("resourceSpans", []) for ss in rs.get("scopeSpans", [])))
' 2>/dev/null || echo 0
}
# Loki's /loki/api/v1/query_range → "<lines> <trace_id>": how many lines matched, and the trace_id stored with them
parse_loki_lines() {
  python3 -c '
import json, sys
streams = json.load(sys.stdin)["data"]["result"]
lines = sum(len(s["values"]) for s in streams)
trace = next((s["stream"].get("trace_id", "") for s in streams if s["stream"].get("trace_id")), "-")
print(lines, trace)
' 2>/dev/null || echo "0 -"
}
# Jaeger's /api/v3/traces/<id> → "<spans> <service> <service> ...": how many spans, and which services they came from
parse_trace_services() {
  python3 -c '
import json, sys
result = json.load(sys.stdin).get("result") or {}
names, spans = set(), 0
for rs in result.get("resourceSpans", []):
    for a in rs.get("resource", {}).get("attributes", []):
        if a.get("key") == "service.name":
            names.add(a.get("value", {}).get("stringValue", "?"))
    spans += sum(len(ss.get("spans", [])) for ss in rs.get("scopeSpans", []))
print(spans, *sorted(names))
' 2>/dev/null || echo 0
}
# Loki's /loki/api/v1/query_range → the distinct trace ids stored with the lines (newest first), space-separated
parse_loki_trace_ids() {
  python3 -c '
import json, sys
seen = []
for s in json.load(sys.stdin)["data"]["result"]:
    t = s["stream"].get("trace_id")
    if t and t not in seen:
        seen.append(t)
print(" ".join(seen))
' 2>/dev/null || true
}
# Loki's /loki/api/v1/query_range → "<lines> <service> <service> ...": how many lines, from which services
parse_loki_services() {
  python3 -c '
import json, sys
streams = json.load(sys.stdin)["data"]["result"]
print(sum(len(s["values"]) for s in streams), *sorted({s["stream"].get("service_name", "?") for s in streams}))
' 2>/dev/null || echo 0
}
# Jaeger's /api/v3/services → the service names, space-separated
parse_services() {
  python3 -c '
import json, sys
print(" ".join(sorted(json.load(sys.stdin).get("services") or [])))
' 2>/dev/null || true
}
# A pod's log on stdin → "<lines> <JSON lines> <JSON lines with a trace_id field>" (step 6.2c). The field may sit at
# any depth of the JSON object, so the whole object is searched.
parse_log_lines() {
  python3 -c '
import json, sys
def has_trace(v):
    if isinstance(v, dict):
        return any(k in ("trace_id", "trace.id") or has_trace(x) for k, x in v.items())
    return isinstance(v, list) and any(has_trace(x) for x in v)
total = as_json = with_trace = 0
for line in sys.stdin:
    if not line.strip():
        continue
    total += 1
    try:
        obj = json.loads(line)
    except ValueError:
        continue
    if isinstance(obj, dict):
        as_json += 1
        with_trace += has_trace(obj)
print(total, as_json, with_trace)
' 2>/dev/null || echo "0 0 0"
}
# URL-encodes one value for a query string
q() { python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1"; }
# Grafana's /api/datasources → the uid of its Prometheus data source
parse_prometheus_uid() {
  python3 -c '
import json, sys
print(next((d["uid"] for d in json.load(sys.stdin) if d.get("type") == "prometheus"), ""))
' 2>/dev/null || true
}

# 0. The cluster answers at all — otherwise every later check would just wait out its retries
if ! kubectl get namespace "$NS" > /dev/null 2>&1; then
  echo "FAIL  cannot reach namespace $NS: is the cluster running, and did deploy/k3s/obs-up.sh run?"
  exit 1
fi

# 1. Every pod is Ready, and each of the five parts is there
pods=$(kubectl get pods -n "$NS" -o json | python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    ready = {c["type"]: c["status"] for c in p["status"].get("conditions", [])}.get("Ready")
    print(p["metadata"]["name"], "Ready" if ready == "True" else "NOT-READY")
')
not_ready=$(grep -v ' Ready$' <<<"$pods" || true)
if [[ -z $not_ready ]]; then ok "all $(grep -c . <<<"$pods") pods in $NS Ready"; else bad "pods not Ready: $(tr '\n' ' ' <<<"$not_ready")"; fi
for part in '^prometheus-' '^alertmanager-' 'grafana' 'kube-state-metrics' 'operator' '^jaeger-' '^loki-' '^otel-collector-'; do
  grep -qE "$part" <<<"$pods" || bad "no pod matching '$part' in $NS"
done

# 1b. No container was OOM-killed, even one that has recovered since: a limit that is only just too small passes the
# Ready check on a lucky run and fails the next (Grafana at 256 Mi, PR #60). Other restarts are only reported.
restarts=$(kubectl get pods -n "$NS" -o json | python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    for c in p["status"].get("containerStatuses", []):
        last = (c.get("lastState") or {}).get("terminated") or {}
        if c.get("restartCount", 0) or last:
            print(p["metadata"]["name"] + "/" + c["name"], c.get("restartCount", 0), last.get("reason", "-"))
')
oom=$(awk '$3 == "OOMKilled"' <<<"$restarts")
if [[ -z $oom ]]; then ok "no container in $NS was killed for memory"; else bad "OOM-killed (container, restarts): $(awk '{printf "%s ×%s  ", $1, $2}' <<<"$oom")"; fi
[[ -n $restarts && -z $oom ]] && echo "      restarted, not for memory: $(awk '{printf "%s ×%s (%s)  ", $1, $2, $3}' <<<"$restarts")"

# 1c. Every container has a memory limit (Part A §8). Charts don't always set one: Grafana's two sidecars had none.
unlimited=$(kubectl get pods -n "$NS" -o json | python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    for c in p["spec"].get("initContainers", []) + p["spec"]["containers"]:
        if not ((c.get("resources") or {}).get("limits") or {}).get("memory"):
            print(p["metadata"]["name"] + "/" + c["name"])
')
if [[ -z $unlimited ]]; then ok "every container in $NS has a memory limit"; else bad "no memory limit: $(tr '\n' ' ' <<<"$unlimited")"; fi

# 2. Prometheus loaded the chart's alert and recording rules (the "static rules" the ML detector is compared with)
prom=$(pod_of prometheus)
[[ -n $prom ]] || { bad "no Prometheus pod"; exit 1; }
groups=$(raw "$prom" 9090 /api/v1/rules | parse_rule_groups)
if [[ ${groups:-0} -gt 0 ]]; then ok "Prometheus loaded $groups rule groups"; else bad "Prometheus has no rules"; fi
# Our SLO alerts (step 6.5, chart deploy/helm/monitoring): loaded, and each rule evaluates without an error — "ok";
# a typo in a query would be "err". Waits up to 1 min: a new rule is "unknown" until its first evaluation (15 s).
# That they really fire on bad numbers, and only then, is proven by promtool in the k8s workflow.
for _ in $(seq 1 12); do
  read -r slo_rules slo_health <<<"$(raw "$prom" 9090 /api/v1/rules | parse_rule_group opspilot-slo)"
  [[ $slo_rules == 3 && $slo_health == ok ]] && break
  sleep 5
done
if [[ $slo_rules == 3 && $slo_health == ok ]]; then ok "Prometheus evaluates our 3 SLO alert rules (group opspilot-slo, health ok)"
else bad "SLO rules (group opspilot-slo): ${slo_rules:-0} rules, health '${slo_health:-}', expected 3, ok"; fi

# 3. Every target is scraped and up. Waits up to 3 min: a new target is "unknown" until its first scrape (every 15 s).
# The job names are fixed by the chart: these are the ones a kind cluster must have (node-exporter, the scheduler,
# the controller manager, kube-proxy and etcd are switched off in kube-prometheus-stack-values.yaml).
required='^apiserver$ ^kubelet$ ^kube-state-metrics$ ^coredns$ -prometheus$ -alertmanager$ -operator$'
# With the shop installed, its four services are targets too (step 6.1b); Prometheus names each job after the Service
SERVICES="api-gateway order-service inventory-service payment-service"
shop=no
if kubectl get deployment api-gateway -n opspilot-apps > /dev/null 2>&1; then
  shop=yes
  for s in $SERVICES; do required+=" ^$s\$"; done
fi
# With the data layer installed, PostgreSQL and the Kafka Exporter too (step 6.1c). A PodMonitor's job is named
# <namespace>/<PodMonitor name>
data=no
if kubectl get cluster.postgresql.cnpg.io postgres -n opspilot-data > /dev/null 2>&1 \
   && kubectl get kafka.kafka.strimzi.io kafka -n opspilot-data > /dev/null 2>&1; then
  data=yes
  required+=" ^opspilot-data/postgres\$ ^opspilot-data/kafka-exporter\$"
fi
for _ in $(seq 1 36); do
  targets=$(raw "$prom" 9090 /api/v1/targets | parse_targets)
  total=$(grep -c . <<<"$targets" || true)
  down=$(awk -F'\t' '$2 != "up"' <<<"$targets")
  missing=""
  for job in $required; do cut -f1 <<<"$targets" | grep -qE -- "$job" || missing+=" $job"; done
  [[ ${total:-0} -gt 0 && -z $down && -z $missing ]] && break
  sleep 5
done
if [[ ${total:-0} -gt 0 && -z $down && -z $missing ]]; then
  ok "Prometheus scrapes $total targets, all up: $(cut -f1 <<<"$targets" | sort | uniq -c | awk '{printf "%s (%s) ", $2, $1}')"
else
  bad "Prometheus targets: ${total:-0} found; jobs missing:${missing:- none}"
  while IFS=$'\t' read -r job health error; do
    [[ -n $job ]] && echo "      $job: $health $error"
  done <<<"$down"
fi

# 3b. The services' latency histograms (step 6.1b): http_server_requests_seconds_bucket from each of them. Without the
# buckets only a sum and a count exist, so p95 / p99 (the SLO rules, the anomaly detector) could not be computed.
if [[ $shop == yes ]]; then
  query=$(python3 -c 'import urllib.parse; print(urllib.parse.quote("count by (job) (http_server_requests_seconds_bucket)"))')
  for _ in $(seq 1 12); do
    with=$(raw "$prom" 9090 "/api/v1/query?query=$query" | parse_query_jobs)
    nohist=""
    for s in $SERVICES; do [[ " $with " == *" $s "* ]] || nohist+=" $s"; done
    [[ -z $nohist ]] && break
    sleep 5
  done
  if [[ -z $nohist ]]; then ok "latency histograms from all four services"
  else bad "no latency histogram from:$nohist (have: '${with:-none}')"; fi
else
  echo "      (the shop is not installed: its targets and histograms are not checked)"
fi

# 3c. The data layer's signals (step 6.1c): PostgreSQL's exporter says the database is up, and the Kafka Exporter
# reports consumer lag for each service's consumer group (the group is named after the service). Lag needs a group that
# has committed offsets: after the shop's tests and the load test, all three have.
if [[ $data == yes ]]; then
  for _ in $(seq 1 12); do
    pg_up=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'min(cnpg_collector_up{cluster="postgres"})')" | parse_query_value)
    groups=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'count by (consumergroup) (kafka_consumergroup_lag)')" | parse_query_label consumergroup)
    nolag=""
    for s in order-service inventory-service payment-service; do [[ " $groups " == *" $s "* ]] || nolag+=" $s"; done
    [[ $pg_up == 1 && -z $nolag ]] && break
    sleep 5
  done
  if [[ $pg_up == 1 ]]; then ok "PostgreSQL's exporter: the database is up (cnpg_collector_up = 1)"
  else bad "PostgreSQL's exporter: cnpg_collector_up = '${pg_up:-no data}'"; fi
  if [[ -z $nolag ]]; then ok "consumer lag reported for all three services' consumer groups"
  else bad "no consumer lag for:$nolag (have: '${groups:-none}')"; fi
  lag=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'sum(kafka_consumergroup_lag)')" | parse_query_value)
  echo "      consumer lag now, all groups together: ${lag:-?} messages"
else
  echo "      (PostgreSQL / Kafka are not installed: their targets are not checked)"
fi

# 3d. Business metrics (step 6.4) and rate limiting made visible (step 6.5), when the shop runs. After the shop's tests
# and the load test, orders have been confirmed, and order, inventory and payment each report their outbox backlog.
if [[ $shop == yes ]]; then
  confirmed=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'sum(saga_orders_total{outcome="confirmed"})')" | parse_query_value)
  if awk -v v="${confirmed:-0}" 'BEGIN { exit !(v > 0) }'; then ok "saga metrics: $confirmed orders confirmed so far (saga_orders_total)"
  else bad "saga metrics: no confirmed order in saga_orders_total ('${confirmed:-no data}')"; fi
  with=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'count by (job) (outbox_backlog_events)')" | parse_query_jobs)
  nobacklog=""
  for s in order-service inventory-service payment-service; do [[ " $with " == *" $s "* ]] || nobacklog+=" $s"; done
  if [[ -z $nobacklog ]]; then ok "outbox backlog reported by order, inventory and payment (outbox_backlog_events)"
  else bad "no outbox_backlog_events from:$nobacklog (have: '${with:-none}')"; fi
  backlog=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'sum(outbox_backlog_events)')" | parse_query_value)
  echo "      events waiting in the outboxes now, all services together: ${backlog:-?}"

  # Phase 6 asks for "rate-limited requests visible in Grafana", so make some: 30 anonymous requests, 10 at a time,
  # straight to the gateway. That is more than the anonymous budget (10 a second per IP, step 2.9a), so some must be
  # refused with 429. Each is sent once: curl's --retry would retry a 429 and hide it.
  kubectl port-forward -n opspilot-apps service/api-gateway 18080:8080 > /dev/null 2>&1 &
  forwards+=" $!"
  curl -s -o /dev/null -m 5 --retry 30 --retry-delay 1 --retry-connrefused http://localhost:18080/actuator/health || true
  limited=$(seq 30 | xargs -P 10 -I{} curl -s -o /dev/null -m 5 -w '%{http_code}\n' http://localhost:18080/api/products \
    | grep -c '^429$' || true)
  if [[ ${limited:-0} -gt 0 ]]; then ok "the gateway refused $limited of 30 quick anonymous requests with 429"
  else bad "30 quick anonymous requests: none refused with 429"; fi
  # Prometheus scrapes every 15 s, and rate() needs two scrapes of the counter: wait for it (up to 1 min)
  for _ in $(seq 1 12); do
    rejected=$(raw "$prom" 9090 "/api/v1/query?query=$(q 'sum(rate(gateway_ratelimit_rejected_total[5m]))')" | parse_query_value)
    [[ -n $rejected ]] && break
    sleep 5
  done
  if [[ -n $rejected ]]; then ok "Prometheus counts the rate-limited requests (gateway_ratelimit_rejected_total)"
  else bad "Prometheus has no rate of gateway_ratelimit_rejected_total"; fi
fi

# 4. Prometheus' alerts reach Alertmanager. The chart's Watchdog alert fires all the time on purpose, exactly to prove
# this path works. Waits up to 2 min: the rule is checked every 15 s, then sent on.
am=$(pod_of alertmanager)
[[ -n $am ]] || { bad "no Alertmanager pod"; exit 1; }
for _ in $(seq 1 24); do
  alerts=$(raw "$am" 9093 /api/v2/alerts | parse_alertnames)
  [[ " $alerts " == *" Watchdog "* ]] && break
  sleep 5
done
if [[ " $alerts " == *" Watchdog "* ]]; then ok "Alertmanager receives Prometheus' alerts (now: $alerts)"; else bad "no Watchdog alert in Alertmanager (has: '${alerts:-nothing}')"; fi

# 4b. Traces and logs (step 6.2a): send one made-up trace and one log line to the Collector over OTLP/HTTP, exactly as
# a service will, and find both where the Collector forwards them: the trace in Jaeger, the log in Loki — with the
# trace's id stored next to the line, which is what lets a log line link to its trace. The ids are random per run, so
# a leftover from an earlier run can't make this pass.
kubectl port-forward -n "$NS" service/otel-collector 14318:4318 > /dev/null 2>&1 &
forwards+=" $!"
trace_id=$(python3 -c 'import secrets; print(secrets.token_hex(16))')    # 16 bytes = 32 hex characters
span_id=$(python3 -c 'import secrets; print(secrets.token_hex(8))')
now=$(python3 -c 'import time; print(time.time_ns())')
resource='{"attributes": [{"key": "service.name", "value": {"stringValue": "obs-check"}}]}'
span='{"traceId": "'$trace_id'", "spanId": "'$span_id'", "name": "obs-check", "kind": 2,
       "startTimeUnixNano": "'$((now - 5000000))'", "endTimeUnixNano": "'$now'"}'
log='{"timeUnixNano": "'$now'", "severityText": "INFO", "body": {"stringValue": "obs-check test log '$trace_id'"},
      "traceId": "'$trace_id'", "spanId": "'$span_id'"}'
post() {   # post <path> <json> → the HTTP status of sending it to the Collector (waits up to 30 s for the port-forward)
  curl -s -m 5 --retry 30 --retry-delay 1 --retry-connrefused -o /dev/null -w '%{http_code}' \
    -H 'Content-Type: application/json' --data "$2" "http://localhost:14318$1" || true
}
code_t=$(post /v1/traces '{"resourceSpans": [{"resource": '"$resource"', "scopeSpans": [{"spans": ['"$span"']}]}]}')
code_l=$(post /v1/logs '{"resourceLogs": [{"resource": '"$resource"', "scopeLogs": [{"logRecords": ['"$log"']}]}]}')
if [[ $code_t == 200 && $code_l == 200 ]]; then ok "the Collector accepts a trace and a log over OTLP/HTTP"
else bad "the Collector answered HTTP $code_t (trace) and $code_l (log), expected 200"; fi

# The Collector batches for up to a few seconds before it forwards, so both are looked for for up to 60 s
jaeger=$(pod_of jaeger)
loki=$(pod_of loki)
logql=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' '{service_name="obs-check"} |= "'"$trace_id"'"')
spans=0; found="0 -"
for _ in $(seq 1 12); do
  [[ -n $jaeger && $spans == 0 ]] && spans=$(raw "$jaeger" 16686 "/api/v3/traces/$trace_id" | parse_span_count)
  [[ -n $loki && $found == "0 -" ]] && found=$(raw "$loki" 3100 "/loki/api/v1/query_range?query=$logql&limit=10" | parse_loki_lines)
  [[ $spans != 0 && $found != "0 -" ]] && break
  sleep 5
done
if [[ $spans != 0 ]]; then ok "Jaeger has the test trace ($spans span)"; else bad "Jaeger never got trace $trace_id"; fi
read -r lines stored <<<"$found"
if [[ $lines != 0 ]]; then ok "Loki has the test log line"; else bad "Loki never got the test log (trace $trace_id)"; fi
if [[ $stored == "$trace_id" ]]; then ok "Loki stored the trace id with the line (the log → trace link)"
elif [[ $lines != 0 ]]; then bad "Loki's line has trace_id '$stored', expected $trace_id"; fi

# 4c. Our services' own traces and logs (step 6.2c), when the shop runs with the OpenTelemetry agent switched on.
# Proven with real traffic, not test data: (1) Jaeger knows all four services; (2) an order's "created" log line in
# Loki carries a trace id, and that trace in Jaeger runs through all four services (step 6.3) — and the same id finds
# the order's log lines in Loki; (3) the services print JSON log lines with trace_id on the console;
# (4) none of them was killed for memory (the agent needs more, step 6.2c raised the limits).
agent=no
kubectl get configmap order-service -n opspilot-apps -o jsonpath='{.data.JAVA_TOOL_OPTIONS}' 2>/dev/null \
  | grep -q javaagent && agent=yes
if [[ $shop == yes && $agent == yes ]]; then
  known=""; nothere=""
  for _ in $(seq 1 12); do
    known=$(raw "$jaeger" 16686 /api/v3/services | parse_services)
    nothere=""
    for s in $SERVICES; do [[ " $known " == *" $s "* ]] || nothere+=" $s"; done
    [[ -z $nothere ]] && break
    sleep 5
  done
  if [[ -z $nothere ]]; then ok "Jaeger has traces from all four services"
  else bad "Jaeger has no traces from:$nothere (has: '${known:-none}')"; fi

  # One order = one trace (step 6.3): the outbox carries the trace through Kafka, so an order's trace runs through all
  # four services. Then the other way round: that one trace id finds the order's log lines in several services
  # (Phase 6: "logs searchable by trace_id"). Only CONFIRMED orders are tried (order-service's "confirmed: payment"
  # line): an order cancelled for stock has payment in its trace too, since payment's consumer reads its events, but
  # payment logs nothing for it. PR #78's k8s run picked such an order once the load test had sold out SKU-4.
  # Only orders created at least 60 s ago (Loki's "end", in nanoseconds): their sagas are over (every order is decided
  # within ~35 s: the 30 s timeout + the 5 s job). This check runs the second the load test ends, and the newest order
  # was then mid-saga: Jaeger already had payment's first database spans, its log line came a moment later (PR #72).
  order_log=$(q '{service_name="order-service"} |= "confirmed: payment"')
  settled="$(( $(date +%s) - 60 ))000000000"
  tids=$(raw "$loki" 3100 "/loki/api/v1/query_range?query=$order_log&limit=20&end=$settled" | parse_loki_trace_ids)
  if [[ -n $tids ]]; then
    ok "Loki has order-service's 'order confirmed' lines with trace ids, at least 60 s old ($(wc -w <<<"$tids" | tr -d ' ') orders)"
    best=""; best_n=0; whole=""
    for tid in $tids; do
      read -r spans in_trace <<<"$(raw "$jaeger" 16686 "/api/v3/traces/$tid" | parse_trace_services)"
      n=$(wc -w <<<"$in_trace" | tr -d ' ')
      (( n > best_n )) && { best_n=$n; best="$tid: $spans spans through $in_trace"; }
      all=yes
      for s in $SERVICES; do [[ " $in_trace " == *" $s "* ]] || all=no; done
      [[ $all == yes ]] && { whole=$tid; break; }
    done
    if [[ -n $whole ]]; then
      ok "one order = one trace in Jaeger: $spans spans through $in_trace"
      read -r loglines in_logs <<<"$(raw "$loki" 3100 "/loki/api/v1/query_range?query=$(q '{service_name=~".+"} | trace_id="'"$whole"'"')&limit=200" | parse_loki_services)"
      if [[ " $in_logs " == *" order-service "* && " $in_logs " == *" inventory-service "* && " $in_logs " == *" payment-service "* ]]; then
        ok "Loki finds that order's logs by its trace_id: $loglines lines from $in_logs"
      else bad "Loki by trace_id $whole: ${loglines:-0} lines from '${in_logs:-nothing}', expected order, inventory and payment"; fi
    else bad "no order's trace runs through all four services (best: ${best:-none})"; fi
  else bad "Loki: no 'order confirmed' line with a trace id from order-service, at least 60 s old"; fi

  for s in $SERVICES; do
    read -r total as_json with_trace <<<"$(kubectl logs -n opspilot-apps "deploy/$s" --tail=2000 2>/dev/null | parse_log_lines)"
    if [[ $as_json -gt 0 && $with_trace -gt 0 ]]; then ok "$s logs JSON ($as_json of $total lines), $with_trace with a trace_id"
    else bad "$s console log: $as_json of $total lines JSON, $with_trace with a trace_id"; fi
  done

  oom_apps=$(kubectl get pods -n opspilot-apps -o json | python3 -c '
import json, sys
for p in json.load(sys.stdin)["items"]:
    for c in p["status"].get("containerStatuses", []):
        if ((c.get("lastState") or {}).get("terminated") or {}).get("reason") == "OOMKilled":
            print(p["metadata"]["name"])
')
  if [[ -z $oom_apps ]]; then ok "no service was killed for memory with the agent on"
  else bad "OOM-killed in opspilot-apps: $(tr '\n' ' ' <<<"$oom_apps")"; fi
  echo "      memory of the services right now (pod, memory):"
  kubectl top pods -n opspilot-apps --no-headers 2>/dev/null | awk '{printf "      %-48s %s\n", $1, $3}' || true
else
  echo "      (the shop is not installed, or runs without the agent: its traces and logs are not checked)"
fi

# 5. Grafana, through a short port-forward. The password comes from .env and goes to curl through a config "file"
# made by printf (a bash builtin): never on a command line, so never in a process list or a log.
password=$(grep '^GRAFANA_ADMIN_PASSWORD=' deploy/docker/.env 2>/dev/null | tail -n 1 | cut -d= -f2-) || true
[[ -n $password && $password != change-me ]] || { bad "set GRAFANA_ADMIN_PASSWORD in deploy/docker/.env"; exit 1; }
curl_as() {   # curl_as <password> <curl args...>   — as Grafana's admin
  local p=$1; shift
  p=${p//\\/\\\\}; p=${p//\"/\\\"}             # escaped for curl's config syntax: \ → \\ and " → \"
  curl -s -m 10 --config <(printf 'user = "admin:%s"\n' "$p") "$@" || true
}
graf=$(pod_of grafana)
[[ -n $graf ]] || { bad "no Grafana pod"; exit 1; }
kubectl port-forward -n "$NS" "pod/$graf" 13000:3000 > /dev/null 2>&1 &
forwards+=" $!"
G=http://localhost:13000

database=$(curl -s -m 5 --retry 30 --retry-delay 1 --retry-connrefused "$G/api/health" | field database)
if [[ $database == ok ]]; then ok "Grafana answers (database ok)"; else bad "Grafana health: '${database:-no answer}'"; fi

# The right password first: Grafana locks a login after 5 wrong tries, and one wrong try must not block this one
code=$(curl_as "$password" -o /dev/null -w '%{http_code}' "$G/api/user")
if [[ $code == 200 ]]; then ok "Grafana lets in admin with the password from .env"; else bad "Grafana login with the .env password: HTTP $code"; fi
code=$(curl_as "wrong-$RANDOM-password" -o /dev/null -w '%{http_code}' "$G/api/user")
if [[ $code == 401 ]]; then ok "Grafana refuses a wrong password (401)"; else bad "Grafana with a wrong password: HTTP $code, expected 401"; fi

# Grafana finds its Prometheus data source and can really query it. Waits up to 60 s: a sidecar adds the data
# source from a ConfigMap shortly after start.
status=""
for _ in $(seq 1 12); do
  uid=$(curl_as "$password" "$G/api/datasources" | parse_prometheus_uid)
  [[ -n $uid ]] && status=$(curl_as "$password" "$G/api/datasources/uid/$uid/health" | field status)
  [[ $status == OK ]] && break
  sleep 5
done
if [[ $status == OK ]]; then ok "Grafana queries Prometheus through its data source"; else bad "Grafana's Prometheus data source: '${status:-not found}'"; fi
# Loki (6.2a): its uid is fixed in kube-prometheus-stack-values.yaml. (No Jaeger data source yet: see there.)
status=$(curl_as "$password" "$G/api/datasources/uid/loki/health" | field status)
if [[ $status == OK ]]; then ok "Grafana queries Loki through its data source"; else bad "Grafana's Loki data source: '${status:-not found}'"; fi

# 5b. Our dashboards (step 6.5, chart deploy/helm/monitoring). Grafana's sidecar loads them from ConfigMaps: wait for
# all six (up to 90 s). Then every panel's query is run THROUGH GRAFANA, as the dashboard would run it: a query that
# errors fails, and so does one without data — a misspelt metric name looks exactly like "no data", so this is what
# catches it. Only panels whose description says "May be empty" may have none (e.g. cache errors while Redis is fine).
# The password goes to Python on stdin, never on a command line.
DASHBOARDS="opspilot-overview opspilot-saga opspilot-kafka opspilot-jvm opspilot-gateway opspilot-cache"
for _ in $(seq 1 18); do
  loaded=$(curl_as "$password" "$G/api/search?tag=opspilot&type=dash-db" \
    | python3 -c 'import json, sys; print(" ".join(sorted(d["uid"] for d in json.load(sys.stdin))))' 2>/dev/null || true)
  missing=""
  for d in $DASHBOARDS; do [[ " $loaded " == *" $d "* ]] || missing+=" $d"; done
  [[ -z $missing ]] && break
  sleep 5
done
if [[ -z $missing ]]; then ok "Grafana has our 6 dashboards"; else bad "dashboards missing in Grafana:$missing"; fi
if [[ $shop == yes && -z $missing ]]; then
  while IFS=$'\t' read -r verdict line; do
    if [[ $verdict == ok ]]; then ok "$line"; else bad "$line"; fi
  done < <(printf '%s' "$password" | python3 -c '
import base64, json, sys, urllib.error, urllib.request
grafana, uids = sys.argv[1], sys.argv[2].split()
auth = "Basic " + base64.b64encode(("admin:" + sys.stdin.read()).encode()).decode()

def call(path, body=None):
    request = urllib.request.Request(grafana + path, data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": auth, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as e:   # a bad query: Grafana answers 400 with the error inside
        return json.load(e)

for uid in uids:
    dashboard = call("/api/dashboards/uid/" + uid)["dashboard"]
    queries, with_data, allowed, problems = 0, 0, 0, []
    for panel in dashboard.get("panels", []):
        title = panel.get("title", "?")
        for t in panel.get("targets", []):
            queries += 1
            result = call("/api/ds/query", {"from": "now-5m", "to": "now", "queries": [
                {"refId": "A", "datasource": t["datasource"], "expr": t["expr"], "instant": True, "range": False}]})
            a = result.get("results", {}).get("A", {})
            error = a.get("error") or result.get("message")
            if error:
                problems.append(title + ": " + error[:120])
            elif any(v for f in a.get("frames", []) for v in f.get("data", {}).get("values", [])):
                with_data += 1   # NaN (e.g. a ratio with no traffic) still counts: the series exists
            elif "May be empty" in panel.get("description", ""):
                allowed += 1
            else:
                problems.append(title + ": no data")
    summary = dashboard.get("title", uid) + f": {with_data} of {queries} queries with data"
    summary += f" ({allowed} may be empty and are)" if allowed else ""
    print("ok" if not problems else "FAIL", summary + ("" if not problems else " — " + "; ".join(problems)), sep="\t")
' "$G" "$DASHBOARDS")
fi

# 6. What the stack costs — reported, not checked (metrics-server needs a minute before it has numbers)
echo "memory of the stack right now, per container (pod, container, memory):"
kubectl top pods -n "$NS" --containers --no-headers 2>/dev/null \
  | awk '{printf "      %-56s %-26s %s\n", $1, $2, $4; sub(/Mi$/, "", $4); total += $4} END {if (NR) printf "      total: %d Mi\n", total}' \
  || echo "      (kubectl top has no numbers yet)"

if (( failed )); then echo "obs-check: FAILED"; exit 1; fi
echo "obs-check: all passed"
