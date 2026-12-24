#!/usr/bin/env bash
# The agent on the kind cluster (step 9.1, ADR 0024): its image built from this checkout and loaded into the nodes (a
# pull request's image is never published), the chart installed in opspilot-agent, ready = its database answers.
# Also the agent's own Redis, redis-control (12.3). Needs kind-up.sh (namespaces, network rules) and shop-up.sh
# (Postgres with the agent's database, Kafka) first.
# For CI (the k8s workflow); then deploy/k3s/agent-check.sh. Usage: deploy/k3s/agent-up.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="dev-$(git rev-parse --short HEAD)"
IMAGE="ghcr.io/harith935/opspilot-agent:$TAG"

echo "::group::Build $IMAGE"
# The runbooks (11.1, ADR 0034) are a named build context: the memory indexes them at start
docker build --build-context runbooks=docs/runbooks --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "$IMAGE" agent
docker image ls "$IMAGE"
echo "::endgroup::"

echo "::group::Load it into the kind nodes"
kind load docker-image "$IMAGE" --name opspilot   # IfNotPresent in the chart: the nodes use this copy, no pull
echo "::endgroup::"

# The agent's database is created by the postgres chart (shop-up.sh); its login Secret by secrets-from-env.sh
kubectl wait database/postgres-agent --namespace opspilot-data --for=jsonpath='{.status.applied}'=true --timeout 2m
kubectl apply -f deploy/k8s/namespaces.yaml -f deploy/k8s/network-policies.yaml

# The agent's own Redis (12.3, ADR 0027): the redis chart a second time, in this namespace, with its own Secret
# (secrets-from-env.sh) and only the agent let in. Ready before the agent starts; the agent works without it too
# (fail-open), but this script is what proves that it works with it.
helm upgrade --install --reset-values redis-control deploy/helm/redis --namespace opspilot-agent \
    -f deploy/helm/redis/values-control.yaml --wait --timeout 5m
helm test redis-control --namespace opspilot-agent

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
# The LLM's key (step 9.4), if GEMINI_API_KEY is set: in CI the repository's secret (Harith's free Gemini key; a fork's
# pull request doesn't get it, and the agent then stops at the evidence). The same pipe. AGENT_LLM_OFF=true installs it
# with the kill switch on: agent-check.sh then costs no quota, and investigation-check.sh switches it on for its alert.
if [[ -n ${GEMINI_API_KEY:-} ]]; then
  kubectl create secret generic agent-gemini --namespace opspilot-agent \
      --from-file key=<(printf '%s' "$GEMINI_API_KEY") --dry-run=client -o yaml | kubectl apply -f -
  extra+=(--set llm.apiKeySecret=agent-gemini)
fi
extra+=(--set "llm.killSwitch=${AGENT_LLM_OFF:-false}")
# Incident memory (Phase 11): on unless AGENT_MEMORY=false, which 11.3's chaos button sets for the "without" half
extra+=(--set "memory.enabled=${AGENT_MEMORY:-true}")
if [[ -n ${AGENT_LOOK_AFTER_S:-} ]]; then extra+=(--set "investigateAfterSeconds=$AGENT_LOOK_AFTER_S"); fi   # 9.10
# Langfuse Cloud (step 9.5), if both keys are set: in CI the repository's secrets (Harith's free Hobby account). Every
# incident becomes a trace; without them nothing is traced. LANGFUSE_BASE_URL: the account's region (default EU).
if [[ -n ${LANGFUSE_PUBLIC_KEY:-} && -n ${LANGFUSE_SECRET_KEY:-} ]]; then
  kubectl create secret generic agent-langfuse --namespace opspilot-agent \
      --from-file public-key=<(printf '%s' "$LANGFUSE_PUBLIC_KEY") \
      --from-file secret-key=<(printf '%s' "$LANGFUSE_SECRET_KEY") --dry-run=client -o yaml | kubectl apply -f -
  extra+=(--set langfuse.keysSecret=agent-langfuse --set "langfuse.environment=${LANGFUSE_TRACING_ENVIRONMENT:-ci}")
  if [[ -n ${LANGFUSE_BASE_URL:-} ]]; then extra+=(--set "langfuse.baseUrl=$LANGFUSE_BASE_URL"); fi
fi
# The sandbox for fixes (10.4, ADR 0033), if SANDBOX=true: its image from deploy/k3s/sandbox-up.sh (built from this
# checkout and loaded into the nodes first). The executor tests fixes there; this commit is where a fix's branch starts.
if [[ ${SANDBOX:-false} == true ]]; then
  sandbox_image="opspilot-sandbox:dev-$(git rev-parse --short HEAD)"
  docker image inspect "$sandbox_image" > /dev/null 2>&1 || { echo "no $sandbox_image: run deploy/k3s/sandbox-up.sh first"; exit 1; }
  extra+=(--set "executor.sandbox.image=$sandbox_image" --set "executor.sandbox.sourceCommit=$(git rev-parse HEAD)")
fi
# The executor's GitHub token (10.4), if EXECUTOR_GITHUB_TOKEN is set: write access to the repo's contents and pull
# requests, to open a tested fix's pull request. In CI only the remediate runs set it. The same pipe; only the
# executor's pod reads this Secret (the agent's own, agent-github above, is for its read-only tools).
if [[ -n ${EXECUTOR_GITHUB_TOKEN:-} ]]; then
  kubectl create secret generic executor-github --namespace opspilot-agent \
      --from-file token=<(printf '%s' "$EXECUTOR_GITHUB_TOKEN") --dry-run=client -o yaml | kubectl apply -f -
  extra+=(--set executor.github.tokenSecret=executor-github)
fi
if ! helm upgrade --install --reset-values agent deploy/helm/agent --namespace opspilot-agent \
    --set image.tag="$TAG" ${extra[@]+"${extra[@]}"} --wait --timeout 5m; then
  kubectl describe pods --namespace opspilot-agent -l app.kubernetes.io/name=agent | tail -30 || true
  kubectl logs --namespace opspilot-agent deploy/agent --tail=50 || true
  exit 1
fi
kubectl get pods --namespace opspilot-agent -l app.kubernetes.io/name=agent -o wide
