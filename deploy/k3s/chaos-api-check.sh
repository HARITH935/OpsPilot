#!/usr/bin/env bash
# The Chaos API on the lab's cluster, without a browser or a model (step 12.7, ADR 0040): it refuses what it must, a
# started fault really goes in through its own permissions and comes out again, and a fault somebody left in the shop is
# taken out. Runs in every ordinary chaos run, after the scenarios. Needs chaos-api-up.sh first.
# Talks to the pod through a port-forward, so it writes the two headers itself that only the gateway writes otherwise.
# Usage: deploy/k3s/chaos-api-check.sh
set -euo pipefail

kubectl port-forward --namespace opspilot-agent deploy/chaos-api 19200:9200 > /tmp/chaos-api-forward.log 2>&1 &
forward=$!
trap 'kill $forward 2> /dev/null || true' EXIT
api=http://localhost:19200/api/chaos
fail() { echo "::error::$1"; curl -s -m 5 "$api" || true; kubectl logs --namespace opspilot-agent deploy/chaos-api --tail=40 || true; exit 1; }

lab=$(curl -sf --retry 15 --retry-delay 1 --retry-all-errors -m 5 "$api") || fail "the Chaos API doesn't answer"
[ "$(jq -r '[.scenarios[].id] | join(" ")' <<< "$lab")" = "C01 C02 C04 C05 C07 C08 C11 C12" ] || fail "it offers other scenarios than the public ones: $lab"

start() {   # <scenario> <user> <address>: the HTTP status of a start, its body in $answer's file
  curl -s -m 10 -o /tmp/chaos-api-answer.json -D /tmp/chaos-api-headers.txt -w '%{http_code}' -H 'Content-Type: application/json' \
    ${2:+-H "X-OpsPilot-User: $2"} ${3:+-H "X-OpsPilot-Client-Ip: $3"} -d "{\"scenario\": \"$1\"}" "$api/runs"
}
expect() {   # <status> <what it proves> <scenario> <user> <address>
  local got; got=$(start "$3" "${4:-}" "${5:-}")
  [ "$got" = "$1" ] || fail "expected $1 ($2), got $got: $(cat /tmp/chaos-api-answer.json)"
  echo "ok    $1  $2"
}
expect 401 "nobody is logged in" C11
expect 403 "C03 is not for visitors" C03 demo:check 10.0.0.1
expect 404 "there is no C99" C99 demo:check 10.0.0.1
expect 202 "a pod is killed through Chaos Mesh" C11 demo:check 10.0.0.1
expect 409 "one fault at a time" C11 demo:other 10.0.0.2

state=""
for _ in $(seq 1 100); do   # the shop is calm (60 s at most), the kill shows, 30 s of it, everything ready again
  run=$(curl -sf -m 5 "$api" | jq -c .run) || run='{}'
  if [ "$(jq -r .state <<< "$run")" != "$state" ]; then state=$(jq -r .state <<< "$run"); echo "      $state"; fi
  case "$state" in done | failed) break ;; esac
  sleep 5
done
[ "$state" = done ] || fail "the run ended as '$state': $run"
jq -e '.fault_in_at != null and .fault_out_at != null and .problem == null' <<< "$run" > /dev/null || fail "the run lacks its times: $run"
echo "ok    the fault went in at $(jq -r .fault_in_at <<< "$run") and out at $(jq -r .fault_out_at <<< "$run")"
expect 429 "one start per person every 10 minutes" C11 demo:check 10.0.0.1
grep -qi '^retry-after: [0-9]' /tmp/chaos-api-headers.txt || fail "429 without Retry-After"
left=$(kubectl get podchaos,networkchaos,stresschaos --namespace chaos-mesh --output name)
[ -z "$left" ] || fail "Chaos Mesh objects are left: $left"

# Somebody leaves C05's fault in the shop (as a rollback approved too late would): the lab takes it out within 30 s
fault() { kubectl get deployment order-service --namespace opspilot-apps -o json | jq -r '[.spec.template.spec.containers[].env[]? | select(.name == "CHAOS_ORDER_ERROR_RATE")] | length'; }
kubectl set env deployment/order-service --namespace opspilot-apps CHAOS_ORDER_ERROR_RATE=0.3 > /dev/null
[ "$(fault)" = 1 ] || fail "the fault did not go in by hand"
for second in $(seq 1 60); do [ "$(fault)" = 0 ] && break; sleep 1; done
[ "$(fault)" = 0 ] || fail "a fault left in the shop is still there after 60 s"
echo "ok    a fault left in the shop was taken out after $second s"
kubectl rollout status deployment/order-service --namespace opspilot-apps --timeout=5m > /dev/null
kubectl logs --namespace opspilot-agent deploy/chaos-api --tail=25
