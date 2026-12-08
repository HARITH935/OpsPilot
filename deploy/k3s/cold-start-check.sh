#!/usr/bin/env bash
# How fast is a brand-new pod for its first customers? (step 4.8b, known gap 10 in docs/PROGRESS.md)
# Deletes one inventory-service pod, waits until its replacement is Ready, then sends that new pod its first 20
# requests directly (GET /api/products and /api/products/{sku}, what customers ask for) and times each one.
# Fails if any takes longer than LIMIT_MS: a new pod must be about as fast as a warm one (the gateway gives up at 2 s).
# Needs the whole shop running (deploy/k3s/shop-up.sh); runs in CI (k8s workflow), or locally:
#   deploy/k3s/cold-start-check.sh                  (needs kubectl and curl; works with macOS's bash 3.2)
set -euo pipefail
NS=opspilot-apps
SELECTOR=app.kubernetes.io/name=inventory-service,app.kubernetes.io/instance=opspilot
LOCAL_PORT=18083          # the laptop's 8081-8083 may be taken by services started by hand
# About 10x a warm request (7-19 ms). Measured in CI on the idle shop without the warm-up (PR #63): a new pod's first
# two requests took 142 and 370 ms, and under load + CPU contention one took 2.2 s (the gateway's 504)
LIMIT_MS=${LIMIT_MS:-100}
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

# pods: one line per pod, "name|deletion time|Ready"
pods() {
  kubectl get pods -n "$NS" --selector="$SELECTOR" \
    -o jsonpath='{range .items[*]}{.metadata.name}|{.metadata.deletionTimestamp}|{.status.conditions[?(@.type=="Ready")].status}{"\n"}{end}'
}

old=" $(pods | cut -d'|' -f1 | xargs) "
victim=$(pods | awk -F'|' '$2 == "" && $3 == "True" { print $1; exit }')
[[ -n "$victim" ]] || { bad "no Ready inventory-service pod to replace"; exit 1; }
kubectl delete pod -n "$NS" "$victim" --wait=false > /dev/null
killed_at=$(date +%s)
echo "      deleted $victim; waiting for its replacement"

# The replacement: a pod that wasn't there before, isn't being deleted, and is Ready (5 min at most)
new=""
while [[ -z "$new" ]] && (( $(date +%s) < killed_at + 300 )); do
  sleep 1
  new=$(pods | awk -F'|' -v old="$old" 'index(old, " " $1 " ") == 0 && $2 == "" && $3 == "True" { print $1; exit }')
done
[[ -n "$new" ]] || { bad "no new Ready inventory-service pod within 5 min"; exit 1; }
ok "new pod $new Ready $(( $(date +%s) - killed_at )) s after the delete"

# Straight to that pod, not through the Service (which would spread the requests over the warm pods too).
# port-forward goes through the kubelet, so the NetworkPolicies (only the gateway may call inventory) still hold.
kubectl port-forward -n "$NS" "pod/$new" "$LOCAL_PORT:8083" > /dev/null 2>&1 &
forward=$!
trap 'kill "$forward" 2> /dev/null || true' EXIT
# Wait for the tunnel with the liveness endpoint: Kubernetes' own probes have called the actuator already, so this
# warms nothing that customers use
curl -sf -o /dev/null --retry 20 --retry-delay 1 --retry-connrefused "http://localhost:$LOCAL_PORT/actuator/health/liveness" \
  || { bad "can't reach $new through port-forward"; exit 1; }

times=()
for i in $(seq 1 20); do
  if (( i % 2 == 1 )); then path=/api/products; else path=/api/products/SKU-$(( i / 2 )); fi
  # -w: the HTTP status and the total time in seconds; --max-time well above the limit, so a slow answer is measured
  read -r code secs < <(curl -s -o /dev/null --max-time 10 -w '%{http_code} %{time_total}\n' "http://localhost:$LOCAL_PORT$path" || echo "000 10")
  ms=$(awk -v s="$secs" 'BEGIN { printf "%d", s * 1000 }')
  times+=("$ms")
  printf '      %2d  %-22s %s  %5d ms\n' "$i" "$path" "$code" "$ms"
  [[ "$code" == 200 ]] || bad "request $i ($path) answered $code"
done

slowest=$(printf '%s\n' "${times[@]}" | sort -n | tail -1)
if (( slowest <= LIMIT_MS )); then
  ok "the new pod's first 20 requests: first ${times[0]} ms, slowest $slowest ms (limit $LIMIT_MS ms)"
else
  bad "the new pod's first 20 requests: first ${times[0]} ms, slowest $slowest ms (limit $LIMIT_MS ms)"
fi

if (( failed )); then echo "cold-start-check: FAILED"; exit 1; fi
echo "cold-start-check: all passed"
