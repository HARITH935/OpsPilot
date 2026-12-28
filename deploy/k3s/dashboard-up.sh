#!/usr/bin/env bash
# The Command Center's page on the kind cluster (step 12.8, ADR 0041): its image built from this checkout and loaded into
# the nodes, its chart deployed into opspilot-agent. Then it is at the shop's front door: http://localhost/
# Needs shop-up.sh (the front door) and, for anything to show, agent-up.sh. Then: deploy/k3s/dashboard-check.sh
#   DASHBOARD_VIA_ARGOCD=true   Argo CD deploys the chart, from GitHub at ARGOCD_REVISION (the k8s workflow, which has
#                               Argo CD); otherwise Helm does, from this checkout (the chaos lab's live run)
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="dev-$(git rev-parse --short HEAD)"
IMAGE="ghcr.io/harith935/opspilot-dashboard:$TAG"

echo "::group::Build $IMAGE and load it into the kind nodes"
docker build --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "$IMAGE" dashboard
docker image ls "$IMAGE"
kind load docker-image "$IMAGE" --name opspilot   # IfNotPresent in the chart: the nodes use this copy, no pull
echo "::endgroup::"

if [[ ${DASHBOARD_VIA_ARGOCD:-false} == true ]]; then
  IMAGE_TAG="$TAG" deploy/k3s/argocd-app-up.sh dashboard
else
  helm upgrade --install --reset-values dashboard deploy/helm/dashboard --namespace opspilot-agent \
    --set image.tag="$TAG" --wait --timeout 3m
fi
kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=dashboard -o wide
