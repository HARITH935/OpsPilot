#!/usr/bin/env bash
# The anomaly detector on the kind cluster (step 8.4, ADR 0021 decision 9): its image built from this checkout and
# loaded into the nodes (a pull request's image is never published), the chart installed in opspilot-agent, then
# checked: ready, and a poll done (all 60 queries answered by this cluster's Prometheus, not just "up"). Not "every
# service scored": a score needs 10 minutes of complete data (one 40-step window), and before the scenarios nobody
# shops, so some features are empty; /status says which (emptyInNewestWindow).
# Needs kind-up.sh (namespaces, network rules), obs-up.sh (Prometheus) and shop-up.sh (Kafka, the shop) first.
# For CI (the chaos workflow): Docker builds the image, ~1 GB with PyTorch. Usage: deploy/k3s/detector-up.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="dev-$(git rev-parse --short HEAD)"
IMAGE="ghcr.io/harith935/opspilot-anomaly-detector:$TAG"

echo "::group::Build $IMAGE"
docker build --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "$IMAGE" ml/anomaly-detector
docker image ls "$IMAGE"
echo "::endgroup::"

echo "::group::Load it into the kind nodes"
kind load docker-image "$IMAGE" --name opspilot   # IfNotPresent in the chart: the nodes use this copy, no pull
echo "::endgroup::"

# kind-up.sh applied these at the start; again in case the cluster is older than opspilot-agent
kubectl apply -f deploy/k8s/namespaces.yaml -f deploy/k8s/network-policies.yaml
helm upgrade --install --reset-values anomaly-detector deploy/helm/anomaly-detector --namespace opspilot-agent \
  --set image.tag="$TAG" --wait --timeout 5m

# /status through a port-forward (the network rules let only Prometheus in; a port-forward enters the pod directly)
kubectl port-forward --namespace opspilot-agent deploy/anomaly-detector 18090:8090 > /tmp/detector-forward.log 2>&1 &
forward=$!
trap 'kill $forward 2> /dev/null || true' EXIT
status() { curl -sf -m 5 http://localhost:18090/status; }

# A poll done: every query answered (one without data is an answer; an error or no Prometheus is not). 2 minutes at
# most (8 polls).
for _ in $(seq 1 24); do
  if status | jq -e '.polls.ok >= 1' > /dev/null 2>&1; then break; fi
  sleep 5
done
status | jq . || true
if ! status | jq -e '.polls.ok >= 1' > /dev/null; then
  echo "::error::the detector finished no poll within 2 minutes (Prometheus unreachable, or a query refused)"
  kubectl logs --namespace opspilot-agent deploy/anomaly-detector --tail=50 || true
  exit 1
fi
echo "The detector polls Prometheus. Scored now: $(status | jq -r '[.services | to_entries[] | "\(.key) \(.value.score // "not yet")"] | join(", ")')"
