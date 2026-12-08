#!/usr/bin/env bash
# Proves the local observability stack works (step 6.6, ADR 0015), once it runs:
#   docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.obs.yml \
#     --profile apps --profile obs up -d --build --wait
#   deploy/docker/obs-check.sh
# Prometheus scrapes the four services and the Kafka Exporter, and evaluates the SLO rules; one new order is followed: its trace in Jaeger
# runs through all four services, and its trace id finds its log lines in Loki; Grafana answers, takes the .env
# password, reaches Prometheus and Loki, has the six dashboards, and its queries return the shop's numbers.
# The cluster's version of this is deploy/k3s/obs-check.sh (CI's k8s workflow); this one runs in CI's e2e workflow.
set -euo pipefail
cd "$(dirname "$0")/../.."
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }
q()   { python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$1"; }

P=http://localhost:9090    # Prometheus
G=http://localhost:3000    # Grafana
J=http://localhost:16686   # Jaeger
L=http://localhost:3100    # Loki
SHOP=http://localhost:8080 # the gateway
SERVICES="api-gateway order-service inventory-service payment-service"
TARGETS="$SERVICES kafka-exporter"   # what Prometheus scrapes

# Prometheus' /api/v1/targets → the jobs whose target is up, space-separated
parse_up_jobs() {
  python3 -c '
import json, sys
print(" ".join(sorted({t["labels"]["job"] for t in json.load(sys.stdin)["data"]["activeTargets"] if t["health"] == "up"})))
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
# Jaeger's /api/v3/traces/<id> → "<spans> <service> <service> ..." (the same parser as deploy/k3s/obs-check.sh)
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
# Loki's /loki/api/v1/query_range → the first trace id stored with a line, or nothing
parse_loki_trace_id() {
  python3 -c '
import json, sys
for s in json.load(sys.stdin)["data"]["result"]:
    if s["stream"].get("trace_id"):
        print(s["stream"]["trace_id"])
        break
' 2>/dev/null || true
}
# Loki's /loki/api/v1/query_range → "<lines> <service> <service> ..."
parse_loki_services() {
  python3 -c '
import json, sys
streams = json.load(sys.stdin)["data"]["result"]
print(sum(len(s["values"]) for s in streams), *sorted({s["stream"].get("service_name", "?") for s in streams}))
' 2>/dev/null || echo 0
}
field() { python3 -c 'import json, sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1" 2>/dev/null || true; }

# 1. Prometheus scrapes the four services and the Kafka Exporter (up to 2 min: a target is "unknown" until its first
# scrape, every 15 s)
for _ in $(seq 1 24); do
  up=$(curl -s -m 5 "$P/api/v1/targets" | parse_up_jobs)
  missing=""
  for s in $TARGETS; do [[ " $up " == *" $s "* ]] || missing+=" $s"; done
  [[ -z $missing ]] && break
  sleep 5
done
if [[ -z $missing ]]; then ok "Prometheus scrapes all four services and the Kafka Exporter"; else bad "Prometheus: not up:$missing (up: '${up:-none}')"; fi

# 2. The SLO rules (the cluster's file, deploy/helm/monitoring/rules): loaded, and each evaluates without an error
for _ in $(seq 1 12); do
  read -r rules health <<<"$(curl -s -m 5 "$P/api/v1/rules" | parse_rule_group opspilot-slo)"
  [[ $rules == 3 && $health == ok ]] && break
  sleep 5
done
if [[ $rules == 3 && $health == ok ]]; then ok "Prometheus evaluates the 3 SLO alert rules (health ok)"
else bad "SLO rules: ${rules:-0} rules, health '${health:-}', expected 3, ok"; fi

# 3. One new order, followed through the observability stack. No login needed: placing an order is open (ADR 0005).
answer=$(curl -s -m 10 -X POST "$SHOP/api/orders" -H 'Content-Type: application/json' \
  -d '{"customerId":"obs-check","items":[{"sku":"SKU-1","qty":1}]}' || true)
order=$(field orderId <<<"$answer")
if [[ -n $order ]]; then
  ok "order $order placed through the gateway"
  # Its saga ends within ~35 s at worst; the spans reach Jaeger in batches (every 5 s). Up to 60 s for all of it:
  # the order's "created" line in Loki gives the trace id, the trace must run through all four services.
  tid="" spans=0 in_trace=""
  for _ in $(seq 1 12); do
    sleep 5
    [[ -z $tid ]] && tid=$(curl -s -m 5 "$L/loki/api/v1/query_range?query=$(q '{service_name="order-service"} |= "'"$order"'"')&limit=10" | parse_loki_trace_id)
    [[ -z $tid ]] && continue
    read -r spans in_trace <<<"$(curl -s -m 5 "$J/api/v3/traces/$tid" | parse_trace_services)"
    all=yes
    for s in $SERVICES; do [[ " $in_trace " == *" $s "* ]] || all=no; done
    [[ $all == yes ]] && break
  done
  if [[ -z $tid ]]; then bad "Loki: no line of order $order with a trace id"
  elif [[ $all == yes ]]; then ok "the order's trace in Jaeger: $spans spans through $in_trace"
  else bad "the order's trace $tid: ${spans:-0} spans from '${in_trace:-nothing}', expected all four services"; fi
  if [[ -n $tid ]]; then
    # Logs travel separately from spans: give the last service's lines up to 15 s more to arrive
    for _ in $(seq 1 5); do
      read -r lines in_logs <<<"$(curl -s -m 5 "$L/loki/api/v1/query_range?query=$(q '{service_name=~".+"} | trace_id="'"$tid"'"')&limit=200" | parse_loki_services)"
      logs_all=yes
      for s in order-service inventory-service payment-service; do [[ " $in_logs " == *" $s "* ]] || logs_all=no; done
      [[ $logs_all == yes ]] && break
      sleep 3
    done
    if [[ $logs_all == yes ]]; then ok "Loki finds the order's logs by its trace_id: $lines lines from $in_logs"
    else bad "Loki by trace_id $tid: ${lines:-0} lines from '${in_logs:-nothing}', expected order, inventory and payment"; fi
  fi
else
  bad "placing an order failed: ${answer:-no answer}"
fi

# 4. Grafana, with the password from .env (given to curl through a config "file" made by printf: never on a command
# line, so never in a process list or a log — as in deploy/k3s/obs-check.sh)
password=$(grep '^GRAFANA_ADMIN_PASSWORD=' deploy/docker/.env 2>/dev/null | tail -n 1 | cut -d= -f2-) || true
[[ -n $password && $password != change-me ]] || { bad "set GRAFANA_ADMIN_PASSWORD in deploy/docker/.env"; exit 1; }
curl_as() {   # curl_as <curl args...>   — as Grafana's admin
  local p=$password
  p=${p//\\/\\\\}; p=${p//\"/\\\"}             # escaped for curl's config syntax: \ → \\ and " → \"
  curl -s -m 10 --config <(printf 'user = "admin:%s"\n' "$p") "$@" || true
}
database=$(curl -s -m 5 --retry 30 --retry-delay 1 --retry-connrefused "$G/api/health" | field database)
if [[ $database == ok ]]; then ok "Grafana answers (database ok)"; else bad "Grafana health: '${database:-no answer}'"; fi
for uid in prometheus loki; do
  status=$(curl_as "$G/api/datasources/uid/$uid/health" | field status)
  if [[ $status == OK ]]; then ok "Grafana reaches its $uid data source"; else bad "Grafana's $uid data source: '${status:-not found}'"; fi
done
for _ in $(seq 1 15); do   # Grafana reads the dashboard files at start and then every 10 s: up to 30 s
  loaded=$(curl_as "$G/api/search?tag=opspilot&type=dash-db" \
    | python3 -c 'import json, sys; print(len(json.load(sys.stdin)))' 2>/dev/null || echo 0)
  [[ $loaded == 6 ]] && break
  sleep 2
done
if [[ $loaded == 6 ]]; then ok "Grafana has the six dashboards"; else bad "Grafana has $loaded of the six dashboards"; fi

# The shop's numbers through Grafana, as a dashboard panel asks for them: requests, ended sagas, the outbox backlog,
# Kafka's brokers and consumer lag. (Not every panel, as the cluster's check does: the Kubernetes panels are empty in
# Compose.)
# Each up to 60 s: rate() needs two scrapes, and the order's saga counter appears only at the scrape after it ended.
for expr in 'sum by (job) (rate(http_server_requests_seconds_count{namespace="opspilot-apps"}[5m]))' \
            'sum(saga_orders_total)' 'sum by (job) (outbox_backlog_events)' \
            'kafka_brokers' 'sum by (consumergroup) (kafka_consumergroup_lag)'; do
  body=$(python3 -c 'import json, sys; print(json.dumps({"from": "now-5m", "to": "now", "queries": [
    {"refId": "A", "datasource": {"uid": "prometheus"}, "expr": sys.argv[1], "instant": True, "range": False}]}))' "$expr")
  for _ in $(seq 1 12); do
    has=$(curl_as -X POST -H 'Content-Type: application/json' -d "$body" "$G/api/ds/query" | python3 -c '
import json, sys
a = json.load(sys.stdin).get("results", {}).get("A", {})
print("yes" if any(v for f in a.get("frames", []) for v in f.get("data", {}).get("values", [])) else a.get("error", "no data"))
' 2>/dev/null || echo "no answer")
    [[ $has == yes ]] && break
    sleep 5
  done
  if [[ $has == yes ]]; then ok "Grafana shows: $expr"; else bad "Grafana, $expr: $has"; fi
done

if (( failed )); then echo "obs-check (Compose): FAILED"; exit 1; fi
echo "obs-check (Compose): all passed"
