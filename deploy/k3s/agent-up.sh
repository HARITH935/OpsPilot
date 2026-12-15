#!/usr/bin/env bash
# The agent on the kind cluster (step 9.1, ADR 0024): its image built from this checkout and loaded into the nodes (a
# pull request's image is never published), the chart installed in opspilot-agent, ready = its database answers.
# Needs kind-up.sh (namespaces, network rules) and shop-up.sh (Postgres with the agent's database, Kafka) first.
# For CI (the k8s workflow); then deploy/k3s/agent-check.sh. Usage: deploy/k3s/agent-up.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="dev-$(git rev-parse --short HEAD)"
IMAGE="ghcr.io/harith935/opspilot-agent:$TAG"

echo "::group::Build $IMAGE"
docker build --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "$IMAGE" agent
docker image ls "$IMAGE"
echo "::endgroup::"

echo "::group::Load it into the kind nodes"
kind load docker-image "$IMAGE" --name opspilot   # IfNotPresent in the chart: the nodes use this copy, no pull
echo "::endgroup::"

# The agent's database is created by the postgres chart (shop-up.sh); its login Secret by secrets-from-env.sh
kubectl wait database/postgres-agent --namespace opspilot-data --for=jsonpath='{.status.applied}'=true --timeout 2m
kubectl apply -f deploy/k8s/namespaces.yaml -f deploy/k8s/network-policies.yaml

# The github tool server's token (step 9.2), if GITHUB_TOKEN is set: in CI the workflow's own, read-only and gone when
# the job ends. Without one GitHub allows 60 requests an hour per IP address, and CI runners share theirs with other
# people's jobs: the third CI run of mcp-check.sh got "API rate limit exceeded". Through a pipe, never in argv.
extra=()
if [[ -n ${GITHUB_TOKEN:-} ]]; then
  kubectl create secret generic agent-github --namespace opspilot-agent \
      --from-file token=<(printf '%s' "$GITHUB_TOKEN") --dry-run=client -o yaml | kubectl apply -f -
  extra=(--set tools.github.tokenSecret=agent-github)
fi
# AGENT_RECORD_DIR (CI): the investigations' tool answers are saved in the pod there; investigation-check.sh copies them
if [[ -n ${AGENT_RECORD_DIR:-} ]]; then
  extra+=(--set "tools.recordDir=$AGENT_RECORD_DIR")
fi
if ! helm upgrade --install --reset-values agent deploy/helm/agent --namespace opspilot-agent \
    --set image.tag="$TAG" ${extra[@]+"${extra[@]}"} --wait --timeout 5m; then
  kubectl describe pods --namespace opspilot-agent -l app.kubernetes.io/name=agent | tail -30 || true
  kubectl logs --namespace opspilot-agent deploy/agent --tail=50 || true
  exit 1
fi
kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=agent -o wide
