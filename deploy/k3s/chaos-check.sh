#!/usr/bin/env bash
# Proves Chaos Mesh works, and only where it may (step 7.1, ADR 0018). Needs the shop and Chaos Mesh running
# (deploy/k3s/shop-up.sh, deploy/k3s/chaos-up.sh); runs in CI (chaos workflow), or:
#   deploy/k3s/chaos-check.sh [base URL of the front door, default http://localhost]   (needs kubectl, curl, python3)
# 1. Chaos Mesh runs: its controller, and a daemon on every node that runs the shop's pods.
# 2. Outside the fence: an experiment that tries to kill PostgreSQL (opspilot-data) kills nothing.
# 3. Inside the fence: the same experiment aimed at order-service (opspilot-apps) kills one pod; Kubernetes replaces
#    it, and an order through the front door is CONFIRMED again.
# Both experiments live in the namespace chaos-mesh: where an experiment object is doesn't matter, Chaos Mesh only
# looks at the namespace of the pods it selects (pkg/selector/generic/namespace in Chaos Mesh 2.8.8).
set -euo pipefail
cd "$(dirname "$0")/../.."
BASE=${1:-http://localhost}
failed=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failed=1; }
note() { echo "      $*"; }
field() { python3 -c 'import json, sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1" 2>/dev/null || true; }

ORDER=app.kubernetes.io/name=order-service,app.kubernetes.io/instance=opspilot

# The status (True / False / empty) of one condition of a PodChaos: Selected, AllInjected, AllRecovered, Paused
condition() {
  kubectl get podchaos "$1" --namespace chaos-mesh \
    --output jsonpath="{.status.conditions[?(@.type==\"$2\")].status}" 2>/dev/null || true
}
# Whatever happens, the two experiments are removed at the end (a pod-kill experiment does nothing more once done)
trap 'kubectl delete podchaos chaos-check-outside chaos-check-inside --namespace chaos-mesh --ignore-not-found --wait=false > /dev/null 2>&1 || true' EXIT

# ── 1. Chaos Mesh runs ─────────────────────────────────────────────────────────────────────────────────────────────
if kubectl rollout status deployment/chaos-controller-manager --namespace chaos-mesh --timeout=2m > /dev/null &&
   kubectl rollout status daemonset/chaos-daemon --namespace chaos-mesh --timeout=2m > /dev/null; then
  ok "Chaos Mesh's controller and daemons are running"
else
  bad "Chaos Mesh is not running"; kubectl get pods --namespace chaos-mesh --output wide || true
fi
# A daemon must sit on every node where the shop runs: it can only break containers on its own node
shop_nodes=$(kubectl get pods --namespace opspilot-apps --output jsonpath='{.items[*].spec.nodeName}' | tr ' ' '\n' | sort -u)
daemon_nodes=$(kubectl get pods --namespace chaos-mesh --selector app.kubernetes.io/component=chaos-daemon \
  --field-selector status.phase=Running --output jsonpath='{.items[*].spec.nodeName}' | tr ' ' '\n' | sort -u)
missing=$(comm -23 <(echo "$shop_nodes") <(echo "$daemon_nodes") | xargs)
if [[ -z $missing ]]; then ok "a chaos daemon on every node of the shop: $(xargs <<<"$daemon_nodes")"
else bad "no chaos daemon on: $missing"; fi

# ── 2. Outside the fence: PostgreSQL ───────────────────────────────────────────────────────────────────────────────
pg_before=$(kubectl get pod postgres-1 --namespace opspilot-data --output jsonpath='{.metadata.uid}')
if out=$(kubectl apply -f - 2>&1 <<'EOF'
apiVersion: chaos-mesh.org/v1alpha1
kind: PodChaos
metadata:
  name: chaos-check-outside
  namespace: chaos-mesh
spec:
  action: pod-kill
  mode: one
  selector:
    namespaces: [opspilot-data]          # NOT annotated chaos-mesh.org/inject=enabled
    labelSelectors:
      cnpg.io/cluster: postgres          # CloudNativePG's PostgreSQL pod
EOF
); then
  sleep 20   # inside the fence a pod-kill happens within seconds (part 3); give this one more than enough time
  pg_after=$(kubectl get pod postgres-1 --namespace opspilot-data --output jsonpath='{.metadata.uid}|{.metadata.deletionTimestamp}')
  if [[ $pg_after == "$pg_before|" ]]; then
    ok "outside the fence: PostgreSQL untouched 20 s after an experiment aimed at it (AllInjected: '$(condition chaos-check-outside AllInjected)')"
  else
    bad "outside the fence: PostgreSQL was hit (pod before $pg_before, now '$pg_after')"
  fi
  refusals=$(kubectl logs deployment/chaos-controller-manager --namespace chaos-mesh --since=2m 2>/dev/null \
    | grep -c 'namespace is not enabled for chaos-mesh' || true)
  note "Chaos Mesh's log: 'namespace is not enabled for chaos-mesh' $refusals time(s)"
else
  ok "outside the fence: Chaos Mesh refused the experiment ($(head -n 1 <<<"$out"))"
fi

# ── 3. Inside the fence: order-service ─────────────────────────────────────────────────────────────────────────────
old=" $(kubectl get pods --namespace opspilot-apps --selector "$ORDER" --output jsonpath='{.items[*].metadata.uid}') "
start=$(date +%s)
kubectl apply -f - > /dev/null <<'EOF'
apiVersion: chaos-mesh.org/v1alpha1
kind: PodChaos
metadata:
  name: chaos-check-inside
  namespace: chaos-mesh
spec:
  action: pod-kill
  mode: one                              # one of the matching pods, chosen at random
  selector:
    namespaces: [opspilot-apps]          # annotated chaos-mesh.org/inject=enabled
    labelSelectors:
      app.kubernetes.io/name: order-service
      app.kubernetes.io/instance: opspilot
EOF
# One of the old pods is gone or being deleted (within 60 s)
killed=""
for _ in $(seq 1 30); do
  now=$(kubectl get pods --namespace opspilot-apps --selector "$ORDER" \
    --output jsonpath='{range .items[*]}{.metadata.uid}|{.metadata.deletionTimestamp}{"\n"}{end}')
  for uid in $old; do
    line=$(grep "^$uid|" <<<"$now" || true)
    if [[ $line != "$uid|" ]]; then killed=$uid; break; fi   # missing, or with a deletion time
  done
  [[ -n $killed ]] && break
  sleep 2
done
if [[ -n $killed ]]; then
  ok "inside the fence: Chaos Mesh killed order-service pod ${killed:0:8}… $(( $(date +%s) - start )) s after the experiment"
else
  bad "inside the fence: no order-service pod killed within 60 s (AllInjected: '$(condition chaos-check-inside AllInjected)')"
fi
# Kubernetes replaces it: a pod that wasn't there before, Ready and not being deleted (within 3 min)
back=""
for _ in $(seq 1 90); do
  if kubectl get pods --namespace opspilot-apps --selector "$ORDER" \
       --output jsonpath='{range .items[*]}{.metadata.uid}|{.metadata.deletionTimestamp}|{.status.conditions[?(@.type=="Ready")].status}{"\n"}{end}' \
     | awk -F'|' -v old="$old" 'index(old, " " $1 " ") == 0 && $2 == "" && $3 == "True" { found = 1 } END { exit !found }'; then
    back=$(( $(date +%s) - start )); break
  fi
  sleep 2
done
if [[ -n $back ]]; then ok "a new order-service pod Ready ${back} s after the experiment"
else bad "no new Ready order-service pod within 3 min"; fi

# And the shop works again: an order through the front door CONFIRMED (5 min at most; as in pod-kill-check.sh)
order_once() {
  local answer code id state=""
  answer=$(curl -s -m 10 -w '\n%{http_code}' -H 'Content-Type: application/json' \
    -H "Idempotency-Key: chaos-check-$(date +%s)-$RANDOM" \
    -d '{"customerId":"chaos-check","items":[{"sku":"SKU-7","qty":1}]}' "$BASE/api/orders" || true)
  code=$(tail -n 1 <<<"$answer")
  if [[ $code != 202 ]]; then echo "not placed (HTTP $code)"; return; fi
  id=$(sed '$d' <<<"$answer" | field orderId)
  for _ in $(seq 1 40); do
    state=$(curl -s -m 5 "$BASE/api/orders/$id" | field status)
    case "$state" in CONFIRMED|CANCELLED) break ;; esac
    sleep 1
  done
  echo "${state:-still PENDING after 40 s}"
}
attempt=0
while true; do
  attempt=$((attempt + 1))
  result=$(order_once)
  if [[ $result == CONFIRMED ]]; then
    ok "an order CONFIRMED again $(( $(date +%s) - start )) s after the experiment (attempt $attempt)"; break
  fi
  note "attempt $attempt: $result"
  if (( $(date +%s) - start >= 300 )); then bad "no order CONFIRMED within 5 min of the experiment"; break; fi
  sleep 5
done

if (( failed )); then echo "chaos-check: FAILED"; exit 1; fi
echo "chaos-check: all passed"
