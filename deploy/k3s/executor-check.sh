#!/usr/bin/env bash
# Checks the executor (step 10.3, ADR 0032) on the running shop, after deploy/k3s/agent-up.sh (CI: the k8s workflow):
#   1. what its ServiceAccount may and may not do, and that the agent's still writes nothing;
#   2. only a request with the token gets an answer, and anything off its whitelist is refused;
#   3. a real rollback: payment-service gets C01's broken revision (a typo in DB_URL), its new pod crash-loops, the
#      executor puts the previous revision's template back, the rollout completes; the same plan again acts once;
#   4. a real scale through the autoscaler: inventory-service's HPA floor goes to one more than the pods running (1 → 2
#      when idle) and the new pod comes up;
#   5. a real rolling restart of order-service: new pods replace the old ones;
#   6. its metrics count what it did;
#   7. at the front door, only an admin may answer a plan: no token 401, the viewer 403, the admin reaches the agent
#      (the gateway's rule, 10.2; the demo users' password from deploy/docker/.env, as secrets-from-env.sh reads it).
# Every request goes from the agent's own pod with the agent's own token: the path the agent takes, through both
# NetworkPolicies. (That nobody else gets through: network-policy-check.sh's intruders.)
#   deploy/k3s/executor-check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

APPS=opspilot-apps
EXECUTOR=system:serviceaccount:opspilot-agent:agent-executor
AGENT=system:serviceaccount:opspilot-agent:agent
INCIDENT=executor-check
failed=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failed=1; }
fail() { echo "FAIL  $*"; exit 1; }   # for a step the later ones build on

# can <who> <verb> <resource> [namespace]: does Kubernetes' own RBAC allow it?
can() { kubectl auth can-i --as "$1" "$2" "$3" --namespace "${4:-$APPS}" > /dev/null 2>&1; }
allowed() { if can "$@"; then ok "${1##*:} may $2 $3 in ${4:-$APPS}"; else bad "${1##*:} may not $2 $3 in ${4:-$APPS}"; fi; }
refused() { if can "$@"; then bad "${1##*:} may $2 $3 in ${4:-$APPS}"; else ok "${1##*:} may not $2 $3 in ${4:-$APPS}"; fi; }

# ask <method> <path> [json body] [notoken]: from the agent's pod, with its EXECUTOR_TOKEN; prints "<status> <body>"
ask() {
  kubectl exec -i --namespace opspilot-agent deploy/agent -- python - "$@" <<'PY'
import os, sys, urllib.error, urllib.request
method, path = sys.argv[1], sys.argv[2]
body = sys.argv[3].encode() if len(sys.argv) > 3 and sys.argv[3] else None
token = "wrong" if sys.argv[4:5] == ["notoken"] else os.environ["EXECUTOR_TOKEN"]
request = urllib.request.Request(os.environ["EXECUTOR_URL"] + path, data=body, method=method,
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
try:
    with urllib.request.urlopen(request, timeout=20) as answer:
        print(answer.status, answer.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
PY
}
action() {  # action <ACTION> <target> <params json> <plan id>
  ask POST /actions "{\"incident_id\":\"$INCIDENT\",\"plan_id\":\"$4\",\"action\":\"$1\",\"target\":\"$2\",\"params\":$3}"
}
status_of() { cut -d' ' -f1 <<<"$1"; }
body_of()   { cut -d' ' -f2- <<<"$1"; }

echo "1. What the executor may do, and the agent may not"
allowed "$EXECUTOR" patch deployments/payment-service
allowed "$EXECUTOR" patch horizontalpodautoscalers/inventory-service
allowed "$EXECUTOR" patch statefulsets/redis
allowed "$EXECUTOR" list replicasets
refused "$EXECUTOR" patch deployments/someone-elses        # not named in its Role
refused "$EXECUTOR" create deployments
refused "$EXECUTOR" delete pods                            # a restart is a rolling one: no delete verb at all
refused "$EXECUTOR" get secrets
refused "$EXECUTOR" patch deployments opspilot-data        # nor in any other namespace
refused "$EXECUTOR" patch deployments/agent opspilot-agent # nor itself, nor the agent
refused "$AGENT" patch deployments/payment-service         # the agent is still read-only (CLAUDE.md §9)
refused "$AGENT" patch horizontalpodautoscalers/inventory-service

echo "2. Only with the token, only what is on the whitelist"
answer=$(ask GET /targets/payment-service "" notoken)
[[ $(status_of "$answer") == 401 ]] && ok "a wrong token: 401" || bad "a wrong token got: ${answer:0:120}"
answer=$(action RESTART_POD postgres '{}' 000000000001)
[[ $(status_of "$answer") == 422 ]] && ok "a target off the list: 422" || bad "postgres: ${answer:0:160}"
answer=$(action SCALE_DEPLOYMENT inventory-service '{"by":5}' 000000000002)
[[ $(status_of "$answer") == 422 ]] && ok "other parameters than the plan's: 422" || bad "by 5: ${answer:0:160}"
answer=$(action DELETE_NAMESPACE order-service '{}' 000000000003)
[[ $(status_of "$answer") == 422 ]] && ok "an action it doesn't know: 422" || bad "made up: ${answer:0:160}"

echo "3. A rollback of a crash-looping revision (C01's typo)"
before=$(kubectl get deployment payment-service --namespace "$APPS" -o jsonpath='{.metadata.annotations.deployment\.kubernetes\.io/revision}')
kubectl set env deployment/payment-service --namespace "$APPS" \
  DB_URL=jdbc:postgresql://postgres-rw-typo.opspilot-data.svc:5432/payments > /dev/null
for _ in $(seq 1 60); do   # up to 3 minutes for the new pod to fail and restart
  restarts=$(kubectl get pods --namespace "$APPS" -l app.kubernetes.io/name=payment-service \
    -o jsonpath='{range .items[*]}{.status.containerStatuses[0].restartCount}{"\n"}{end}' | sort -n | tail -1)
  (( ${restarts:-0} >= 1 )) && break
  sleep 3
done
(( ${restarts:-0} >= 1 )) || fail "payment-service's broken revision never restarted"
ok "payment-service revision $((before + 1)) crash-loops (a pod restarted ${restarts} times)"
answer=$(action ROLLBACK_DEPLOYMENT payment-service '{"to":"previous_revision"}' c0ffee000001)
[[ $(status_of "$answer") == 200 ]] || fail "the rollback was refused: ${answer:0:200}"
summary=$(body_of "$answer" | jq -r .summary)
[[ $summary == "rolled payment-service back from revision $((before + 1)) to revision $before (1 environment variable differs)" ]] \
  && ok "$summary" || bad "unexpected summary: $summary"
kubectl rollout status deployment/payment-service --namespace "$APPS" --timeout 4m > /dev/null \
  && ok "the rollout completed" || bad "payment-service didn't come back after the rollback"
typo=$(kubectl get deployment payment-service --namespace "$APPS" \
  -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="DB_URL")].value}')
[[ $typo != *typo* ]] && ok "the broken DB_URL is gone (replaced, not merged)" || bad "DB_URL is still $typo"
generation=$(kubectl get deployment payment-service --namespace "$APPS" -o jsonpath='{.metadata.generation}')
answer=$(action ROLLBACK_DEPLOYMENT payment-service '{"to":"previous_revision"}' c0ffee000001)
[[ $(body_of "$answer" | jq -r .result) == already_done ]] && ok "the same plan again: already done" \
  || bad "the same plan again: ${answer:0:160}"
[[ $(kubectl get deployment payment-service --namespace "$APPS" -o jsonpath='{.metadata.generation}') == "$generation" ]] \
  && ok "... and nothing changed" || bad "the repeat changed the Deployment"
answer=$(ask GET /targets/payment-service)
[[ $(body_of "$answer" | jq -r .settled) == true ]] && ok "the executor reports it settled: $(body_of "$answer")" \
  || bad "not settled: ${answer:0:200}"

echo "4. A scale through the autoscaler's floor"
running=$(kubectl get deployment inventory-service --namespace "$APPS" -o jsonpath='{.spec.replicas}')
want=$(( running + 1 > 3 ? 3 : running + 1 ))   # one pod more than run now, at most the HPA's 3 (ADR 0032 addendum)
answer=$(action SCALE_DEPLOYMENT inventory-service '{"by":1}' c0ffee000002)
[[ $(status_of "$answer") == 200 ]] || fail "the scale was refused: ${answer:0:200}"
ok "$(body_of "$answer" | jq -r .summary)"
floor=$(kubectl get hpa inventory-service --namespace "$APPS" -o jsonpath='{.spec.minReplicas}')
[[ $floor == "$want" ]] && ok "the HPA's minReplicas is $floor, one more than the $running running" \
  || bad "the HPA's minReplicas is $floor, expected $want ($running running)"
for _ in $(seq 1 80); do   # up to 4 minutes: the HPA raises the Deployment, the new JVM starts and gets ready
  ready=$(kubectl get deployment inventory-service --namespace "$APPS" -o jsonpath='{.status.readyReplicas}')
  (( ${ready:-0} >= want )) && break
  sleep 3
done
(( ${ready:-0} >= want )) && ok "inventory-service has $ready ready pods" || bad "inventory-service has ${ready:-0} ready pods"
# Put it back for the steps after this one (the pod kills, the load test expect about one pod per service)
kubectl patch hpa inventory-service --namespace "$APPS" --type merge -p '{"spec":{"minReplicas":1}}' > /dev/null
kubectl scale deployment inventory-service --namespace "$APPS" --replicas 1 > /dev/null

echo "5. A rolling restart"
old_pods=$(kubectl get pods --namespace "$APPS" -l app.kubernetes.io/name=order-service -o name | sort)
answer=$(action RESTART_POD order-service '{}' c0ffee000003)
[[ $(status_of "$answer") == 200 ]] || fail "the restart was refused: ${answer:0:200}"
kubectl rollout status deployment/order-service --namespace "$APPS" --timeout 4m > /dev/null \
  && ok "$(body_of "$answer" | jq -r .summary)" || bad "order-service's restart didn't complete"
# shellcheck disable=SC2086  # one argument per pod
kubectl wait --for=delete $old_pods --namespace "$APPS" --timeout 2m > /dev/null 2>&1 \
  && ok "every old order-service pod is gone, new ones took over" || bad "old order-service pods are still there"

echo "6. What it did, counted"
metrics=$(ask GET /metrics)   # "200 # HELP ..." then one line per series
for line in 'executor_actions_total{action="ROLLBACK_DEPLOYMENT",result="done"} 1' \
            'executor_actions_total{action="ROLLBACK_DEPLOYMENT",result="already_done"} 1' \
            'executor_actions_total{action="SCALE_DEPLOYMENT",result="done"} 1' \
            'executor_actions_total{action="RESTART_POD",result="done"} 1'; do
  grep -qF "$line" <<<"$metrics" && ok "$line" || bad "missing: $line"
done

echo "7. Only an admin may answer a plan (the gateway, at the front door)"
FRONT=${FRONT_DOOR:-http://localhost}
DEMO_PW=$(grep '^DEMO_USERS_PASSWORD=' deploy/docker/.env | cut -d= -f2-)
export DEMO_PW   # to jq through the environment: never in a command line, where a process list would show it
token_of() {   # <demo user>: the gateway's JWT for them
  jq -cn --arg u "$1" '{username: $u, password: env.DEMO_PW}' \
    | curl -s -m 10 -H 'Content-Type: application/json' --data @- "$FRONT/auth/token" | jq -r '.access_token // empty'
}
answer_as() {   # <token or "">: approve a plan of an incident nobody has; prints the status
  local url="$FRONT/api/incidents/executor-check-nobody/approve"
  if [[ -z $1 ]]; then
    curl -s -o /dev/null -w '%{http_code}' -m 10 -H 'Content-Type: application/json' -d '{"plan_id":"000000000000"}' "$url"
  else   # the token through a config "file" made by printf (a bash builtin), as the chaos workflow sends passwords
    curl -s -o /dev/null -w '%{http_code}' -m 10 -H 'Content-Type: application/json' -d '{"plan_id":"000000000000"}' \
      --config <(printf 'header = "Authorization: Bearer %s"\n' "$1") "$url"
  fi
}
viewer=$(token_of viewer)
admin=$(token_of admin)
[[ -n $viewer && -n $admin ]] || bad "the demo users couldn't log in at $FRONT"
code=$(answer_as "")
[[ $code == 401 ]] && ok "no token: $code" || bad "no token: $code, expected 401"
code=$(answer_as "$viewer")
[[ $code == 403 ]] && ok "the viewer: $code" || bad "the viewer: $code, expected 403"
code=$(answer_as "$admin")   # through the gateway to the agent, which has no such incident
[[ $code == 404 ]] && ok "the admin reaches the agent: $code (no such incident)" || bad "the admin: $code, expected 404"

if (( failed )); then echo "executor-check: FAILED"; exit 1; fi
echo "executor-check: all passed"
