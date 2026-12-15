#!/usr/bin/env bash
# The agent's five tool servers against the real systems (step 9.2, ADR 0024): inside the agent's pod, each server
# started as a child process and every tool called over MCP (stdio), as the agent will in 9.3 (agent/mcp_servers/
# check.py), against this cluster's Prometheus, Loki, Jaeger and Kubernetes API, and GitHub.
#   deploy/k3s/mcp-check.sh [recordings-dir]     (k8s workflow, after obs-check.sh; needs kubectl, curl, python3)
# 1. Plants a failing trace and an error log as the service "mcp-check", through the OpenTelemetry Collector exactly
#    as obs-check.sh sends its test trace, so the error tools have something certain to find. Random ids per run.
# 2. What the agent's ServiceAccount may do: read pods, their logs, events, Deployments and ReplicaSets in
#    opspilot-apps, and nothing else: no delete, patch or exec, no Secrets or ConfigMaps, no other namespace.
# 3. check.py in the pod; every HTTP answer the servers get is recorded and copied to recordings-dir (default
#    mcp-recorded/), uploaded by the workflow: the tests' recorded answers come from here.
set -euo pipefail
cd "$(dirname "$0")/../.."

out=${1:-mcp-recorded}
failed=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; failed=1; }
forward=""
trap '[[ -n $forward ]] && kill "$forward" 2>/dev/null || true' EXIT

# ── 1. The planted failure ────────────────────────────────────────────────────────────────────────────────────────
kubectl port-forward -n opspilot-obs service/otel-collector 14319:4318 > /dev/null 2>&1 &
forward=$!
trace_id=$(python3 -c 'import secrets; print(secrets.token_hex(16))')    # 16 bytes = 32 hex characters
span_id=$(python3 -c 'import secrets; print(secrets.token_hex(8))')
now=$(python3 -c 'import time; print(time.time_ns())')
resource='{"attributes": [{"key": "service.name", "value": {"stringValue": "mcp-check"}}]}'
exception='{"key": "exception.type", "value": {"stringValue": "PlantedFailure"}},
           {"key": "exception.message", "value": {"stringValue": "planted by mcp-check.sh"}}'
# status code 2 = ERROR (OTLP); Jaeger's API v3 matches it with error=true, which find_error_traces asks for
span='{"traceId": "'$trace_id'", "spanId": "'$span_id'", "name": "planted operation", "kind": 2,
       "startTimeUnixNano": "'$((now - 20000000))'", "endTimeUnixNano": "'$now'",
       "status": {"code": 2, "message": "planted failure"},
       "events": [{"timeUnixNano": "'$now'", "name": "exception", "attributes": ['"$exception"']}]}'
# severity 17 = ERROR (OTLP); the exception's attributes become Loki's structured metadata (exception_type, ...)
log='{"timeUnixNano": "'$now'", "severityNumber": 17, "severityText": "ERROR",
      "body": {"stringValue": "planted failure for the agent tools"}, "traceId": "'$trace_id'", "spanId": "'$span_id'",
      "attributes": ['"$exception"']}'
post() {   # post <path> <json> → the HTTP status of sending it to the Collector (waits up to 30 s for the port-forward)
  curl -s -m 5 --retry 30 --retry-delay 1 --retry-connrefused -o /dev/null -w '%{http_code}' \
    -H 'Content-Type: application/json' --data "$2" "http://localhost:14319$1" || true
}
code_t=$(post /v1/traces '{"resourceSpans": [{"resource": '"$resource"', "scopeSpans": [{"spans": ['"$span"']}]}]}')
code_l=$(post /v1/logs '{"resourceLogs": [{"resource": '"$resource"', "scopeLogs": [{"logRecords": ['"$log"']}]}]}')
if [[ $code_t == 200 && $code_l == 200 ]]; then ok "planted a failing trace and an error log (trace $trace_id)"
else bad "the Collector answered HTTP $code_t (trace) and $code_l (log), expected 200"; fi

# The Collector batches for a few seconds before forwarding: wait until Jaeger and Loki both have them (≤ 60 s)
proxy() { kubectl get --raw "/api/v1/namespaces/opspilot-obs/services/$1/proxy$2" 2>/dev/null || true; }
logql=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' '{service_name="mcp-check"}')
for _ in $(seq 1 12); do
  in_jaeger=$(proxy jaeger:16686 "/api/traces/$trace_id" | grep -c "$span_id" || true)
  in_loki=$(proxy loki:3100 "/loki/api/v1/query_range?query=$logql&limit=20" | grep -c "$trace_id" || true)
  (( in_jaeger > 0 && in_loki > 0 )) && break
  sleep 5
done
if (( in_jaeger > 0 && in_loki > 0 )); then ok "Jaeger and Loki have them"; else bad "Jaeger: $in_jaeger, Loki: $in_loki (want both > 0)"; fi

# ── 2. Read-only, and only in opspilot-apps ──────────────────────────────────────────────────────────────────────
account=system:serviceaccount:opspilot-agent:agent
can() {   # can yes|no <what kubectl auth can-i asks>: is the answer for the agent's ServiceAccount the expected one?
  local want=$1 got
  shift
  got=$(kubectl auth can-i "$@" --as="$account" 2>/dev/null || true)   # prints yes or no (and exits 1 on no)
  if [[ $got == "$want" ]]; then ok "the agent: can-i $* → $got"; else bad "the agent: can-i $* → $got, expected $want"; fi
}
can yes list pods -n opspilot-apps
can yes get pods --subresource=log -n opspilot-apps    # a pod's log is a subresource ("pods/log" would mean the pod "log")
can yes list events -n opspilot-apps
can yes get deployments.apps -n opspilot-apps
can yes list replicasets.apps -n opspilot-apps
can no delete pods -n opspilot-apps
can no patch deployments.apps -n opspilot-apps
can no create pods --subresource=exec -n opspilot-apps
can no get secrets -n opspilot-apps
can no list configmaps -n opspilot-apps
can no list pods -n opspilot-data
can no list secrets -n opspilot-agent

# ── 3. Every tool, over MCP, in the agent's pod ─────────────────────────────────────────────────────────────────
if kubectl exec -n opspilot-agent deploy/agent -- \
     python -m mcp_servers.check --record /tmp/mcp-recorded --planted-trace "$trace_id"; then
  ok "every tool of the five servers answered as expected"
else
  bad "a tool did not answer as expected (the lines marked FAIL above)"
fi
mkdir -p "$out"
if kubectl exec -n opspilot-agent deploy/agent -- tar -C /tmp/mcp-recorded -cf - . | tar -C "$out" -xf -; then
  ok "recorded answers: $(ls "$out" | tr '\n' ' ')($(du -sh "$out" | cut -f1))"
else
  bad "could not copy the recorded answers out of the pod"
fi

if (( failed )); then echo "The agent's tools: something failed (above)"; exit 1; fi
echo "The agent's tools: every server, every tool, read-only"
