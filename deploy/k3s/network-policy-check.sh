#!/usr/bin/env bash
# Checks the network rules (step 4.6b, ADR 0014): what must be closed is closed, and what the shop needs is open.
# Needs the whole shop running (deploy/k3s/shop-up.sh); runs in CI (k8s workflow), or locally:
#   deploy/k3s/network-policy-check.sh
# How: "intruder" pods without special labels (what an attacker who got into some pod would have) try to connect to
# the shop's parts and must fail; the services try their own connections, the needed ones must work, the others fail.
set -euo pipefail
cd "$(dirname "$0")/../.."
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

# The Redis image: it has busybox's nc (a tool that just opens a TCP connection), and it is already on the nodes
IMAGE=$(awk '/^image:/ {print $2}' deploy/helm/redis/values.yaml)
# opspilot-obs (step 6.1b): Prometheus' namespace. The shop lets Prometheus' own pods in to scrape metrics; an intruder
# right next to them must still be refused, or the rule would have opened the whole namespace instead of one pod type.
NAMESPACES=(opspilot-apps opspilot-obs default)

cleanup() { for ns in "${NAMESPACES[@]}"; do kubectl delete pod intruder -n "$ns" --now --ignore-not-found > /dev/null 2>&1 || true; done; }
trap cleanup EXIT
# The intruder runs as a normal, locked-down pod (it must pass Pod Security "restricted" in opspilot-apps / -obs)
overrides='{"spec":{"automountServiceAccountToken":false,
  "securityContext":{"runAsNonRoot":true,"runAsUser":999,"seccompProfile":{"type":"RuntimeDefault"}},
  "containers":[{"name":"intruder","image":"'"$IMAGE"'","command":["sleep","600"],
    "securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}}}]}}'
for ns in "${NAMESPACES[@]}"; do
  kubectl run intruder -n "$ns" --image="$IMAGE" --restart=Never --labels=app.kubernetes.io/name=intruder \
    --overrides="$overrides" > /dev/null
done
for ns in "${NAMESPACES[@]}"; do kubectl wait pod/intruder -n "$ns" --for=condition=Ready --timeout=2m > /dev/null; done

# connects <namespace> <host> <port>: can the intruder in that namespace open a TCP connection within 3 s?
intruder_connects() { kubectl exec -n "$1" intruder -- nc -z -w 3 "$2" "$3" > /dev/null 2>&1; }
# service_connects <service> <host> <port>: can that service's pod open one? (bash's /dev/tcp, in our images)
service_connects() { kubectl exec -n opspilot-apps "deploy/$1" -- bash -c "timeout 3 bash -c '</dev/tcp/$2/$3'" > /dev/null 2>&1; }

APPS=opspilot-apps.svc.cluster.local
DATA=opspilot-data.svc.cluster.local
TARGETS=("api-gateway.$APPS 8080" "order-service.$APPS 8081" "redis.$APPS 6379"
         "postgres-rw.$DATA 5432" "kafka-kafka-bootstrap.$DATA 9092")
# PostgreSQL's metrics port, opened for Prometheus only (step 6.1c). No Service exposes it, so straight to the pod's IP;
# the third word is the name to print. (Prometheus itself reaching it is proven by obs-check.sh: that target is up.)
pg_ip=$(kubectl get pod postgres-1 -n opspilot-data -o jsonpath='{.status.podIP}' 2>/dev/null || true)
[[ -n $pg_ip ]] && TARGETS+=("$pg_ip 9187 postgres-metrics")
# The agent's own Redis (12.3, agent-up.sh installs it): only the agent connects; every intruder is refused. That the agent
# does connect is proven by agent-check.sh (its answers come from Redis).
CONTROL=opspilot-agent.svc.cluster.local
control_redis=no
if kubectl get service redis-control -n opspilot-agent > /dev/null 2>&1; then
  control_redis=yes
  TARGETS+=("redis-control.$CONTROL 6379")
fi
# The executor (10.3, ADR 0032), the one pod that may change the shop: only the agent may call it, so every intruder is
# refused. That the agent does get through is proven by executor-check.sh (it asks from the agent's pod).
if kubectl get service agent-executor -n opspilot-agent > /dev/null 2>&1; then
  TARGETS+=("agent-executor.$CONTROL 9100")
fi
# The Command Center's page (12.8, ADR 0041): only the front door may ask its pod. That the front door does get through, and
# that the pod itself can call nobody, is proven by dashboard-check.sh.
if kubectl get service dashboard -n opspilot-agent > /dev/null 2>&1; then
  TARGETS+=("dashboard.$CONTROL 9300")
fi

# 1. Controls: the intruders themselves work (otherwise every "blocked" below would prove nothing)
if kubectl exec -n opspilot-apps intruder -- nslookup "api-gateway.$APPS" > /dev/null 2>&1; then
  ok "control: the intruder in opspilot-apps gets DNS answers (allowed for every pod)"
else bad "control: no DNS for the intruder in opspilot-apps"; fi
if intruder_connects default kubernetes.default.svc.cluster.local 443; then
  ok "control: the intruder in default reaches the Kubernetes API (no rules there)"
else bad "control: the intruder in default can't connect anywhere"; fi

# 2. Closed: no intruder reaches any part of the shop — not even the one in Prometheus' namespace
for ns in "${NAMESPACES[@]}"; do
  for target in "${TARGETS[@]}"; do
    read -r host port name <<<"$target"
    name=${name:-${host%%.*}}
    if intruder_connects "$ns" "$host" "$port"; then bad "intruder in $ns reached $name:$port"
    else ok "intruder in $ns can't reach $name:$port"; fi
  done
done

# 2b. Known open on purpose (known gap in docs/PROGRESS.md): Strimzi's own NetworkPolicy opens the Kafka Exporter's
# metrics port 9404 to every pod (read-only lag numbers). Reported, not failed — and noticed if it ever closes.
exporter_ip=$(kubectl get pods -n opspilot-data -l strimzi.io/name=kafka-kafka-exporter -o jsonpath='{.items[0].status.podIP}' 2>/dev/null || true)
if [[ -n $exporter_ip ]]; then
  if intruder_connects opspilot-obs "$exporter_ip" 9404; then
    echo "note  kafka-exporter:9404 is open to every pod (Strimzi's NetworkPolicy; a known gap, read-only metrics)"
  else echo "note  kafka-exporter:9404 is closed now: Strimzi changed its NetworkPolicy — update the known gap"; fi
fi

# 3. Open: what each service needs; closed: what it doesn't
expect() {   # expect <open|closed> <service> <host> <port>
  if service_connects "$2" "$3" "$4"; then result=open; else result=closed; fi
  if [ "$result" = "$1" ]; then ok "$2 → ${3%%.*}:$4 $result"
  else bad "$2 → ${3%%.*}:$4 is $result, expected $1"; fi
}
expect open   api-gateway       "order-service.$APPS"         8081
expect open   api-gateway       "redis.$APPS"                 6379
expect open   inventory-service "redis.$APPS"                 6379
expect open   inventory-service "postgres-rw.$DATA"           5432
expect open   order-service     "kafka-kafka-bootstrap.$DATA" 9092
expect closed payment-service   "redis.$APPS"                 6379   # payment doesn't use Redis
expect closed payment-service   "order-service.$APPS"         8081   # the services talk via Kafka, not directly
expect closed order-service     "inventory-service.$APPS"     8083
if [[ $control_redis == yes ]]; then   # the shop's services, which use the data plane's Redis, don't get the control plane's
  expect closed api-gateway       "redis-control.$CONTROL"      6379
  expect closed inventory-service "redis-control.$CONTROL"      6379
fi
# The OpenTelemetry Collector (step 6.2c): every service sends to it on 4318 (OTLP/HTTP), nothing else in opspilot-obs
OBS=opspilot-obs.svc.cluster.local
if kubectl get service otel-collector -n opspilot-obs > /dev/null 2>&1; then
  expect open   order-service     "otel-collector.$OBS"         4318
  expect open   api-gateway       "otel-collector.$OBS"         4318
  expect closed payment-service   "otel-collector.$OBS"         4317   # its gRPC port: not needed, not open
  expect closed inventory-service "obs-grafana.$OBS"            80     # the rest of opspilot-obs stays closed
fi

exit $failed
