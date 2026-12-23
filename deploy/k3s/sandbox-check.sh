#!/usr/bin/env bash
# Checks the sandbox (step 10.4, ADR 0033) after deploy/k3s/sandbox-up.sh and SANDBOX=true deploy/k3s/agent-up.sh
# (CI: the k8s workflow):
#   1. what the executor's ServiceAccount may do in opspilot-sandbox, that it still deletes nothing and starts Jobs
#      nowhere else, and that the agent's may do nothing there;
#   2. a pod in opspilot-sandbox reaches nothing once the namespace's policy is on it: not the Kubernetes API, not DNS,
#      not the executor, not the internet (the same probe in a namespace without rules does reach the API: the probe
#      works). kind's policy controller lets a new pod through for its first seconds, so the probe looks twice: at
#      the start (shown) and 20 s later (checked); run.sh waits for that itself before it runs anything of a fix;
#   3. a fix that changes nothing that matters passes: built, tested once the network was closed, no pull request
#      (no GitHub token here);
#   4. a fix that breaks a unit test fails, and the summary names the test;
#   5. the same plan again starts no second Job, a file of another service is refused, the Job's pod had no
#      Kubernetes token;
#   6. the executor's metrics count the fixes.
# Every request goes from the agent's pod with the agent's token, as the agent's own requests will (10.4b).
#   deploy/k3s/sandbox-check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

SANDBOX=opspilot-sandbox
EXECUTOR=system:serviceaccount:opspilot-agent:agent-executor
AGENT=system:serviceaccount:opspilot-agent:agent
IMAGE="opspilot-sandbox:dev-$(git rev-parse --short HEAD)"
CACHE=services/inventory-service/src/main/java/com/opspilot/inventory/service/LocalProductCache.java
PASSING=5a5a5a5a5a01   # plan ids: 12 hex digits, like app/remediation.py's
FAILING=5a5a5a5a5a02
failed=0
ok()   { echo "ok    $*"; }
bad()  { echo "FAIL  $*"; failed=1; }
fail() { echo "FAIL  $*"; exit 1; }   # for a step the later ones build on

# can <who> <verb> <resource>[/<subresource>] [namespace]: does Kubernetes' own RBAC allow it? (can-i reads "pods/log"
# as the pod named "log": a subresource goes in --subresource)
can() {
  local resource=${3%%/*} sub=()
  [[ $3 == */* ]] && sub=(--subresource "${3#*/}")
  kubectl auth can-i --as "$1" "$2" "$resource" "${sub[@]}" --namespace "${4:-$SANDBOX}" > /dev/null 2>&1
}
allowed() { if can "$@"; then ok "${1##*:} may $2 $3 in ${4:-$SANDBOX}"; else bad "${1##*:} may not $2 $3 in ${4:-$SANDBOX}"; fi; }
refused() { if can "$@"; then bad "${1##*:} may $2 $3 in ${4:-$SANDBOX}"; else ok "${1##*:} may not $2 $3 in ${4:-$SANDBOX}"; fi; }

# ask <method> <path> [json body]: from the agent's pod, with its EXECUTOR_TOKEN; prints "<status> <body>"
ask() {
  kubectl exec -i --namespace opspilot-agent deploy/agent -- python - "$@" <<'PY'
import os, sys, urllib.error, urllib.request
method, path = sys.argv[1], sys.argv[2]
body = sys.argv[3].encode() if len(sys.argv) > 3 and sys.argv[3] else None
request = urllib.request.Request(os.environ["EXECUTOR_URL"] + path, data=body, method=method,
                                 headers={"Authorization": "Bearer " + os.environ["EXECUTOR_TOKEN"],
                                          "Content-Type": "application/json"})
try:
    with urllib.request.urlopen(request, timeout=30) as answer:
        print(answer.status, answer.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
PY
}
status_of() { cut -d' ' -f1 <<<"$1"; }
body_of()   { cut -d' ' -f2- <<<"$1"; }
field()     { body_of "$1" | python3 -c "import json, sys; print(json.load(sys.stdin).get('$2') or '')"; }

# fix_body <plan id> <harmless|breaking> [path]: a fix of LocalProductCache.java (C02's leaky cache) as POST /fixes takes it
fix_body() {
  python3 - "$1" "$2" "${3:-$CACHE}" "$CACHE" <<'PY'
import json, pathlib, sys
plan, kind, path, source = sys.argv[1:5]
text = pathlib.Path(source).read_text()
if kind == "harmless":
    text += "// sandbox-check: a change that changes nothing\n"
else:  # the cache stores products although it is switched off: LocalProductCacheTest's test of that fails
    old, new = "if (!enabled) {\n            return;", "if (false) {\n            return;"
    assert text.count(old) == 1, old
    text = text.replace(old, new)
print(json.dumps({"incident_id": "sandbox-check", "plan_id": plan, "action": "CODE_FIX_PR",
                  "target": "inventory-service", "title": f"sandbox-check: a {kind} fix",
                  "body": "deploy/k3s/sandbox-check.sh", "files": [{"path": path, "content": text}]}))
PY
}
# wait_fix <plan id>: asks every 10 s until the fix isn't "testing" (16 min at most: the Job's deadline is 15)
wait_fix() {
  local answer
  for _ in $(seq 1 96); do
    answer=$(ask GET "/fixes/$1")
    if [[ $(field "$answer" state) != testing ]]; then echo "$answer"; return; fi
    sleep 10
  done
  echo "000 {\"state\": \"timeout\"}"
}

echo "1. What the executor may do in $SANDBOX, and the agent may not"
allowed "$EXECUTOR" create jobs
allowed "$EXECUTOR" create configmaps
allowed "$EXECUTOR" get jobs
allowed "$EXECUTOR" list pods
allowed "$EXECUTOR" get pods/log
refused "$EXECUTOR" delete jobs
refused "$EXECUTOR" patch jobs
refused "$EXECUTOR" create pods                       # only through a Job
refused "$EXECUTOR" get secrets
refused "$EXECUTOR" create jobs opspilot-apps
refused "$EXECUTOR" create jobs opspilot-agent
refused "$EXECUTOR" create jobs default
refused "$AGENT" create jobs
refused "$AGENT" create configmaps
refused "$AGENT" get pods/log

echo "2. A pod in $SANDBOX reaches nothing (once the policy is on it)"
api=$(kubectl get service kubernetes --namespace default -o jsonpath='{.spec.clusterIP}')
dns=$(kubectl get service kube-dns --namespace kube-system -o jsonpath='{.spec.clusterIP}')
executor=$(kubectl get service agent-executor --namespace opspilot-agent -o jsonpath='{.spec.clusterIP}')
# probe <namespace>: the sandbox's image tries each address (5 s each) and DNS, at its start and 20 s later; prints
# "<start|later> <open|closed> <address>" and "<start|later> dns <answers|silent>"
probe() {
  kubectl apply --namespace "$1" -f - > /dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: sandbox-probe
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: probe
      image: $IMAGE
      imagePullPolicy: IfNotPresent
      command: [bash, -c]
      args:
        - |
          look() {
            for target in $api:443 $dns:53 $executor:9100 1.1.1.1:443; do
              if timeout 5 bash -c "exec 3<>/dev/tcp/\${target%:*}/\${target#*:}" 2>/dev/null; then
                echo "\$1 open \$target"; else echo "\$1 closed \$target"; fi
            done
            if timeout 5 getent hosts kubernetes.default.svc.cluster.local > /dev/null; then echo "\$1 dns answers"
            else echo "\$1 dns silent"; fi
          }
          look start
          sleep 20
          look later
      securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}
      resources: {requests: {cpu: 10m, memory: 16Mi}, limits: {memory: 64Mi}}
YAML
  kubectl wait pod/sandbox-probe --namespace "$1" --for=jsonpath='{.status.phase}'=Succeeded --timeout=2m > /dev/null
  kubectl logs pod/sandbox-probe --namespace "$1"
  kubectl delete pod/sandbox-probe --namespace "$1" --wait=false > /dev/null
}
inside=$(probe "$SANDBOX") || fail "the probe in $SANDBOX didn't finish"
echo "$inside" | sed 's/^/      /'
for target in "$api:443" "$dns:53" "$executor:9100" "1.1.1.1:443"; do
  if grep -qx "later closed $target" <<<"$inside"; then ok "$SANDBOX can't reach $target"; else bad "$SANDBOX reaches $target"; fi
done
if grep -qx "later dns silent" <<<"$inside"; then ok "$SANDBOX gets no DNS answer"; else bad "$SANDBOX gets DNS answers"; fi
if grep -q "^start open" <<<"$inside"; then
  echo "      (at its start the pod still got through: what run.sh waits out before a fix runs, see step 3)"
fi
outside=$(probe default) || fail "the probe in default didn't finish"
if grep -qx "later open $api:443" <<<"$outside"; then ok "the same probe in default reaches the API: the probe works"
else bad "the probe in default reaches nothing either: the probe proves nothing"; echo "$outside" | sed 's/^/      /'; fi

echo "3. A fix that changes nothing that matters passes"
answer=$(ask POST /fixes "$(fix_body "$PASSING" harmless)")
[[ $(status_of "$answer") == 202 ]] || fail "POST /fixes: $answer"
ok "the fix was taken: $(field "$answer" summary)"
answer=$(wait_fix "$PASSING")
summary=$(field "$answer" summary)
echo "$summary" | sed 's/^/      /'
if [[ $(field "$answer" state) == passed ]]; then ok "it passed"; else bad "it ended $(field "$answer" state)"; fi
if grep -q "Tests run: [1-9]" <<<"$summary"; then ok "the service's tests ran"; else bad "no tests ran"; fi
if grep -q "^network: closed after" <<<"$summary"; then ok "only once its network was closed ($(grep '^network:' <<<"$summary"))"
else bad "the summary doesn't say the network was closed first"; fi
if grep -q "^left out, .*LeakyCacheFaultTest" <<<"$summary"; then ok "the test that keeps C02's fault was left out, and named"
else bad "the summary doesn't name LeakyCacheFaultTest as left out"; fi
if grep -q "No pull request: no GitHub token here" <<<"$summary"; then ok "no pull request without a token"
else bad "the summary doesn't say why there's no pull request"; fi

echo "4. A fix that breaks a unit test fails, and says which"
answer=$(ask POST /fixes "$(fix_body "$FAILING" breaking)")
[[ $(status_of "$answer") == 202 ]] || fail "POST /fixes: $answer"
answer=$(wait_fix "$FAILING")
summary=$(field "$answer" summary)
echo "$summary" | sed 's/^/      /'
if [[ $(field "$answer" state) == failed ]]; then ok "it failed"; else bad "it ended $(field "$answer" state)"; fi
if grep -q "LocalProductCacheTest" <<<"$summary"; then ok "the summary names the failing test"; else bad "no failing test named"; fi

echo "5. Once per plan; only the target's files; no Kubernetes token in the sandbox"
answer=$(ask POST /fixes "$(fix_body "$PASSING" harmless)")
jobs=$(kubectl get jobs --namespace "$SANDBOX" -l "opspilot.io/plan=$PASSING" -o name | wc -l | tr -d ' ')
if [[ $(status_of "$answer") == 202 && $jobs == 1 ]]; then ok "the same plan again: $(field "$answer" state), still 1 Job"
else bad "the same plan again: $answer, $jobs Jobs"; fi
other=services/order-service/src/main/java/com/opspilot/order/Sneaky.java
answer=$(ask POST /fixes "$(fix_body 5a5a5a5a5a03 harmless "$other")")
if [[ $(status_of "$answer") == 422 ]]; then ok "a file of another service: 422 $(field "$answer" detail)"; else bad "another service's file: $answer"; fi
token=$(kubectl get pods --namespace "$SANDBOX" -l "job-name=fix-$PASSING" -o jsonpath='{.items[0].spec.automountServiceAccountToken}')
if [[ $token == false ]]; then ok "the sandbox's pod had no Kubernetes token"; else bad "the sandbox's pod: automountServiceAccountToken=$token"; fi

echo "6. The executor counts them"
metrics=$(ask GET /metrics)
for line in 'action="CODE_FIX_PR",result="started"} 2' 'action="CODE_FIX_PR",result="refused"} 1'; do
  if grep -qF "$line" <<<"$metrics"; then ok "executor_actions_total{$line"; else bad "no executor_actions_total{$line"; fi
done

kubectl get jobs,pods --namespace "$SANDBOX" -o wide
exit "$failed"
