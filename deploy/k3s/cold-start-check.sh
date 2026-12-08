#!/usr/bin/env bash
# How fast is a brand-new pod for its first customers? (step 4.8, known gap 10 in docs/PROGRESS.md)
# For each autoscaled service (inventory, order, payment): deletes one pod, waits until its replacement is Ready, then
# sends that new pod its first 20 requests directly and times each one.
# Fails if any takes longer than LIMIT_MS: a new pod must be about as fast as a warm one (the gateway gives up at 2 s).
# Needs the whole shop running (deploy/k3s/shop-up.sh); runs in CI (k8s workflow), or locally:
#   deploy/k3s/cold-start-check.sh                  (needs kubectl and curl; works with macOS's bash 3.2)
set -euo pipefail
NS=opspilot-apps
LOCAL_PORT=18090          # the laptop's 8081-8083 may be taken by services started by hand
# About 10x a warm request (7-19 ms). Measured in CI on the idle shop without the warm-up (PR #63): a new inventory
# pod's first two requests took 142 and 370 ms, and under load + CPU contention one took 2.2 s (the gateway's 504)
LIMIT_MS=${LIMIT_MS:-100}
NO_SUCH_ID=00000000-0000-0000-0000-000000000000   # → 404: the controller, a database lookup and the error answer run
failed=0
forward=""
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }
trap 'kill "$forward" 2> /dev/null || true' EXIT

# pods <service>: one line per pod, "name|deletion time|Ready"
pods() {
  kubectl get pods -n "$NS" --selector="app.kubernetes.io/name=$1,app.kubernetes.io/instance=opspilot" \
    -o jsonpath='{range .items[*]}{.metadata.name}|{.metadata.deletionTimestamp}|{.status.conditions[?(@.type=="Ready")].status}{"\n"}{end}'
}

# check <service> <port> <odd request> <even request> <even request's expected status>
# The even request may contain {n} (1, 2, 3 ...) to ask for a different thing each time. The odd one always expects 200.
check() {
  local svc=$1 port=$2 odd=$3 even=$4 even_code=$5
  echo "== $svc"
  local old victim killed_at new
  old=" $(pods "$svc" | cut -d'|' -f1 | xargs) "
  victim=$(pods "$svc" | awk -F'|' '$2 == "" && $3 == "True" { print $1; exit }')
  [[ -n "$victim" ]] || { bad "$svc: no Ready pod to replace"; return; }
  kubectl delete pod -n "$NS" "$victim" --wait=false > /dev/null
  killed_at=$(date +%s)
  echo "      deleted $victim; waiting for its replacement"

  # The replacement: a pod that wasn't there before, isn't being deleted, and is Ready (5 min at most)
  new=""
  while [[ -z "$new" ]] && (( $(date +%s) < killed_at + 300 )); do
    sleep 1
    new=$(pods "$svc" | awk -F'|' -v old="$old" 'index(old, " " $1 " ") == 0 && $2 == "" && $3 == "True" { print $1; exit }')
  done
  [[ -n "$new" ]] || { bad "$svc: no new Ready pod within 5 min"; return; }
  ok "$svc: new pod $new Ready $(( $(date +%s) - killed_at )) s after the delete"

  # Straight to that pod, not through the Service (which would spread the requests over the warm pods too).
  # port-forward goes through the kubelet, so the NetworkPolicies (only the gateway may call the services) still hold.
  kubectl port-forward -n "$NS" "pod/$new" "$LOCAL_PORT:$port" > /dev/null 2>&1 &
  forward=$!
  # Wait for the tunnel with the liveness endpoint: Kubernetes' own probes have called the actuator already, so this
  # warms nothing that customers use
  if ! curl -sf -o /dev/null --retry 20 --retry-delay 1 --retry-connrefused "http://localhost:$LOCAL_PORT/actuator/health/liveness"; then
    bad "$svc: can't reach $new through port-forward"
    kill "$forward" 2> /dev/null || true
    return
  fi

  local times=() i path want code secs ms
  for i in $(seq 1 20); do
    if (( i % 2 == 1 )); then path=$odd; want=200; else path=${even//\{n\}/$(( i / 2 ))}; want=$even_code; fi
    # -w: the HTTP status and the total time in seconds; --max-time well above the limit, so a slow answer is measured
    read -r code secs < <(curl -s -o /dev/null --max-time 10 -w '%{http_code} %{time_total}\n' "http://localhost:$LOCAL_PORT$path" || echo "000 10")
    ms=$(awk -v s="$secs" 'BEGIN { printf "%d", s * 1000 }')
    times+=("$ms")
    printf '      %2d  %-52s %s  %5d ms\n' "$i" "$path" "$code" "$ms"
    [[ "$code" == "$want" ]] || bad "$svc: request $i ($path) answered $code, expected $want"
  done
  kill "$forward" 2> /dev/null || true
  wait "$forward" 2> /dev/null || true   # the port is free again for the next service

  local slowest
  slowest=$(printf '%s\n' "${times[@]}" | sort -n | tail -1)
  if (( slowest <= LIMIT_MS )); then
    ok "$svc: the new pod's first 20 requests: first ${times[0]} ms, slowest $slowest ms (limit $LIMIT_MS ms)"
  else
    bad "$svc: the new pod's first 20 requests: first ${times[0]} ms, slowest $slowest ms (limit $LIMIT_MS ms)"
  fi
}

# What customers ask for (through the gateway), one service after the other
check inventory-service 8083 /api/products         '/api/products/SKU-{n}'      200
check order-service     8081 '/api/orders?size=20' "/api/orders/$NO_SUCH_ID"   404
check payment-service   8082 '/api/payments?size=20' "/api/payments/$NO_SUCH_ID" 404

if (( failed )); then echo "cold-start-check: FAILED"; exit 1; fi
echo "cold-start-check: all passed"
