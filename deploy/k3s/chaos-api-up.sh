#!/usr/bin/env bash
# The Chaos API on the kind cluster (step 12.7, ADR 0040): "Break it yourself" for logged-in visitors. Its image built
# from this checkout and loaded into the nodes, the chart installed in opspilot-agent, then its permissions checked
# against Kubernetes itself: what it must be able to do, and what it must not.
# Needs chaos-up.sh (Chaos Mesh), obs-up.sh (Prometheus) and shop-up.sh first. CI only (the chaos workflow's "live" run).
# Usage: deploy/k3s/chaos-api-up.sh     FAULT_AT_MOST=1800 to leave a fault in longer than the chart's 20 min
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="dev-$(git rev-parse --short HEAD)"
IMAGE="ghcr.io/harith935/opspilot-chaos-api:$TAG"

echo "::group::Build $IMAGE and load it into the kind nodes"
docker build --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "$IMAGE" chaos
docker image ls "$IMAGE"
kind load docker-image "$IMAGE" --name opspilot
echo "::endgroup::"

helm upgrade --install --reset-values chaos-api deploy/helm/chaos-api --namespace opspilot-agent \
  --set image.tag="$TAG" --set faultAtMost="${FAULT_AT_MOST:-1200}" --wait --timeout 3m

# Asked of the API server as the Chaos API's own ServiceAccount: "may I ...?"
may() { kubectl auth can-i --as=system:serviceaccount:opspilot-agent:chaos-api "$@" 2> /dev/null || true; }
failed=0
expect() {   # expect yes|no  verb resource -n namespace
  local want=$1; shift
  local got; got=$(may "$@")
  if [ "$got" = "$want" ]; then echo "ok    $want: $*"; else echo "::error::expected $want, got ${got:-nothing}: $*"; failed=1; fi
}
expect yes patch deployments/order-service -n opspilot-apps
expect yes patch deployments/payment-service -n opspilot-apps
expect yes patch deployments/inventory-service -n opspilot-apps
expect yes create podchaos.chaos-mesh.org -n chaos-mesh
expect yes delete networkchaos.chaos-mesh.org -n chaos-mesh
expect no patch deployments/api-gateway -n opspilot-apps
expect no delete deployments/order-service -n opspilot-apps
expect no patch statefulsets/redis -n opspilot-apps
expect no delete pods -n opspilot-apps
expect no get secrets -n opspilot-apps
expect no get secrets -n opspilot-agent
expect no patch deployments/agent -n opspilot-agent
expect no patch deployments/order-service -n opspilot-data
expect no create podchaos.chaos-mesh.org -n opspilot-data
expect no list nodes
[ "$failed" = 0 ] || exit 1

kubectl logs --namespace opspilot-agent deploy/chaos-api --tail=5
