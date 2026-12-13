#!/usr/bin/env bash
# The anomaly detector on the kind cluster (step 8.4, ADR 0021 decision 9): its image built from this checkout and
# loaded into the nodes (a pull request's image is never published), the chart installed in opspilot-agent, then
# checked: ready, and every service scored from Prometheus (so all 60 queries answer in this cluster, not just "up").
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

# Every service scored at least once: its 13-17 queries answered, its window complete. 3 minutes at most (12 polls).
for _ in $(seq 1 36); do
  if status | jq -e '[.services[] | .score != null] | all' > /dev/null 2>&1; then break; fi
  sleep 5
done
status | jq . || true
if ! status | jq -e '[.services[] | .score != null] | all and .polls.ok >= 1' > /dev/null; then
  echo "::error::the detector didn't score every service within 3 minutes (a query without data, or Prometheus unreachable)"
  kubectl logs --namespace opspilot-agent deploy/anomaly-detector --tail=50 || true
  exit 1
fi
echo "The detector scores every service: $(status | jq -r '[.services | to_entries[] | "\(.key) \(.value.score)"] | join(", ")')"
