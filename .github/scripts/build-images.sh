#!/usr/bin/env bash
# Builds the four service images, the anomaly detector's (step 8.4), the agent's (step 9.1), the Chaos API's (step 12.7)
# and the Command Center's (step 12.8) for amd64 + arm64, scans each one with Trivy and checks it inside: a service's
# OpenTelemetry agent starts, the detector loads its models, the agent's app and the Chaos API import, the page is handed
# out. With --push, and only if every check passed, it publishes them to GHCR as
# ghcr.io/harith935/opspilot-<name>:sha-<first 7 of the commit>.
# --services / --detector / --agent / --chaos / --dashboard: only those (images.yml passes what a change can affect);
# none = all.
# For CI (.github/workflows/images.yml): it sets up QEMU, a BuildKit builder and Trivy on a GitHub Ubuntu runner.
set -euo pipefail

PUSH=false
SERVICES_TOO=false
DETECTOR_TOO=false
AGENT_TOO=false
CHAOS_TOO=false
DASHBOARD_TOO=false
for arg in "$@"; do
  case "$arg" in
    --push) PUSH=true ;;
    --services) SERVICES_TOO=true ;;
    --detector) DETECTOR_TOO=true ;;
    --agent) AGENT_TOO=true ;;
    --chaos) CHAOS_TOO=true ;;
    --dashboard) DASHBOARD_TOO=true ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done
if ! $SERVICES_TOO && ! $DETECTOR_TOO && ! $AGENT_TOO && ! $CHAOS_TOO && ! $DASHBOARD_TOO; then
  SERVICES_TOO=true; DETECTOR_TOO=true; AGENT_TOO=true; CHAOS_TOO=true; DASHBOARD_TOO=true
fi
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

REGISTRY=ghcr.io/harith935
TAG="sha-${GITHUB_SHA:0:7}"
SERVICES=(order-service inventory-service payment-service api-gateway)
PLATFORMS=linux/amd64,linux/arm64

# The helper images and the scanner, each pinned: a tag can later point to other code, a digest or checksum can't.
BINFMT="tonistiigi/binfmt:qemu-v10.2.3@sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0"
BUILDKIT="moby/buildkit:v0.34.1@sha256:99368f3e46177c6405b9740e4461d91cee004128daeecca78d4ceac50ec1da5c"
TRIVY_VERSION=0.76.1
# From the release's checksum file, compared by hand with GitHub's own digest of the file (both the same)
TRIVY_SHA256=c7cbe3137fb8a48a17574bede3dd6beb16742d1e9772929940fc90082c39d9c0
# Findings let pass: one CVE each, for exact package versions, with a reason and an expiry (.trivyignore.yaml);
# --show-suppressed lists them in the log, so nothing is let pass silently
TRIVY_IGNORE=(--ignorefile "$ROOT/.trivyignore.yaml" --show-suppressed)

echo "::group::Set up QEMU, a BuildKit builder and Trivy"
# QEMU lets this amd64 runner run arm64 programs. Needed only for the small last stage of the Dockerfile:
# the jar is built once, natively ($BUILDPLATFORM, ADR 0008).
docker run --rm --privileged "$BINFMT" --install arm64
# A BuildKit builder in its own container: the runner's default builder can't build for two chips at once
docker buildx create --name opspilot --driver docker-container --driver-opt "image=$BUILDKIT" --use
docker buildx inspect --bootstrap
# Trivy straight from its GitHub release, refused unless it matches the checksum above (not the trivy-action, whose
# version tags were moved to credential-stealing code in March 2026, CVE-2026-33634)
curl -fsSL -o /tmp/trivy.tar.gz \
  "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
echo "${TRIVY_SHA256}  /tmp/trivy.tar.gz" | sha256sum --check --strict
sudo tar -xzf /tmp/trivy.tar.gz -C /usr/local/bin trivy
trivy --version
echo "::endgroup::"

failed=()
cd "$ROOT/services"
$SERVICES_TOO || SERVICES=()   # nothing to do for the services: the loops below run zero times
for service in "${SERVICES[@]}"; do
  build=(docker buildx build --build-arg "SERVICE=$service" --label "org.opencontainers.image.revision=$GITHUB_SHA")

  echo "::group::$service: build for amd64 + arm64"
  "${build[@]}" --platform "$PLATFORMS" .   # both chips; the result stays in the builder's cache
  echo "::endgroup::"

  echo "::group::$service: scan (Trivy: vulnerabilities + secrets, HIGH and CRITICAL)"
  # The amd64 image from the cache into Docker, where Trivy reads it (arm64 has the same package versions)
  "${build[@]}" --platform linux/amd64 --load -t "scan/$service:$TAG" .
  if ! trivy image --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,secret --no-progress "${TRIVY_IGNORE[@]}" "scan/$service:$TAG"; then
    failed+=("$service")
  fi
  echo "::endgroup::"

  echo "::group::$service: the OpenTelemetry agent loads (as the image's own user, 10001)"
  # The agent is in the image but off (step 6.2b); switched on here the way the Helm chart does it. `java -version`
  # is enough: an agent starts while the JVM itself starts, before any program. The exporters are off, so it
  # doesn't try to reach a Collector that isn't there. Fails if the file is missing or unreadable for user 10001.
  agent_log=$(docker run --rm --entrypoint java \
    -e JAVA_TOOL_OPTIONS=-javaagent:/otel/opentelemetry-javaagent.jar \
    -e OTEL_TRACES_EXPORTER=none -e OTEL_METRICS_EXPORTER=none -e OTEL_LOGS_EXPORTER=none \
    "scan/$service:$TAG" -version 2>&1 || true)
  echo "$agent_log"
  if ! grep -q "opentelemetry-javaagent - version: 2.34.0" <<<"$agent_log"; then
    echo "::error::$service: the OpenTelemetry agent did not start"
    # What the service's user sees of the file: owner and permissions of the folder and the jar
    docker run --rm --entrypoint ls "scan/$service:$TAG" -ld /otel /otel/opentelemetry-javaagent.jar || true
    failed+=("$service (agent)")
  fi
  echo "::endgroup::"
done

DETECTOR=opspilot-anomaly-detector
if $DETECTOR_TOO; then
  cd "$ROOT/ml/anomaly-detector"
  build=(docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA")

  echo "::group::anomaly-detector: build for amd64 + arm64"
  "${build[@]}" --platform "$PLATFORMS" .
  echo "::endgroup::"

  echo "::group::anomaly-detector: scan (Trivy: vulnerabilities + secrets, HIGH and CRITICAL)"
  "${build[@]}" --platform linux/amd64 --load -t "scan/$DETECTOR:$TAG" .
  if ! trivy image --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,secret --no-progress "${TRIVY_IGNORE[@]}" "scan/$DETECTOR:$TAG"; then
    failed+=(anomaly-detector)
  fi
  echo "::endgroup::"

  echo "::group::anomaly-detector: the release loads (as the image's own user, read-only, without MLflow)"
  # The image's model (from the GitHub Release, checksum-pinned) checked file by file and loaded, the way the pod
  # will at start: proves the serving code imports with only the "serve" packages and every model fits its columns
  loaded=$(docker run --rm --read-only --entrypoint python "scan/$DETECTOR:$TAG" -c \
    "from pathlib import Path; from opspilot_detector.serving import load_release; r = load_release(Path('/models/model-v2')); print(r.version, *r.services)" 2>&1 || true)
  echo "$loaded"
  if [ "$loaded" != "model-v2 api-gateway inventory-service order-service payment-service" ]; then
    echo "::error::anomaly-detector: the release did not load in the image"
    failed+=("anomaly-detector (models)")
  fi
  echo "::endgroup::"
fi

AGENT=opspilot-agent
if $AGENT_TOO; then
  cd "$ROOT/agent"
  # The runbooks (11.1, ADR 0034) are outside agent/: a named build context the Dockerfile copies from
  build=(docker buildx build --build-context "runbooks=$ROOT/docs/runbooks" --label "org.opencontainers.image.revision=$GITHUB_SHA")

  echo "::group::agent: build for amd64 + arm64"
  "${build[@]}" --platform "$PLATFORMS" .
  echo "::endgroup::"

  echo "::group::agent: scan (Trivy: vulnerabilities + secrets, HIGH and CRITICAL)"
  "${build[@]}" --platform linux/amd64 --load -t "scan/$AGENT:$TAG" .
  if ! trivy image --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,secret --no-progress "${TRIVY_IGNORE[@]}" "scan/$AGENT:$TAG"; then
    failed+=(agent)
  fi
  echo "::endgroup::"

  echo "::group::agent: the app and its tool servers import (as the image's own user, read-only, without the test packages)"
  # The whole app with only its runtime packages, the two compiled parts it can't run without: libpq (psycopg's
  # binary build) and librdkafka (confluent-kafka), the five MCP tool servers (9.2) with the MCP SDK, and the executor
  # (10.3: the same image runs it in its own pod). Nothing
  # connects: no database, Kafka or Prometheus is needed here.
  imported=$(docker run --rm --read-only --entrypoint python "scan/$AGENT:$TAG" -c \
    "import importlib.metadata as m, app.main, psycopg, confluent_kafka, mcp_servers.check; import mcp_servers.prometheus, mcp_servers.loki, mcp_servers.jaeger, mcp_servers.kubernetes, mcp_servers.github; import executor.main; import ssl; print('agent', psycopg.pq.__impl__, 'libpq', psycopg.pq.version() // 10000, 'librdkafka', confluent_kafka.libversion()[0], 'mcp', m.version('mcp'), 'cas', ssl.create_default_context().cert_store_stats()['x509_ca'])" 2>&1 || true)
  echo "$imported"
  # cas: the public CAs Python trusts by default (HTTPS to GitHub); without the bundle it would be 0
  if ! grep -qE '^agent binary libpq [0-9]+ librdkafka [0-9.]+ mcp [0-9.]+ cas [0-9]{2,}$' <<<"$imported"; then
    echo "::error::agent: the app did not import in the image"
    failed+=("agent (import)")
  fi
  echo "::endgroup::"

  echo "::group::agent: the embedding model loads from the image alone (no network, read-only) and the runbooks are in it"
  # 11.1, ADR 0034: the baked-in weights (HF_HUB_OFFLINE is set in the image; --network none proves it), one real
  # embedding of 768 numbers, a failing-release sentence nearer its runbook's words than an unrelated text's, and the
  # twelve runbooks cut into sections
  modeled=$(docker run --rm --read-only --network none --tmpfs /tmp --entrypoint python "scan/$AGENT:$TAG" -c \
    "import os; from pathlib import Path; from app.embedding import embedder_from_env; from app.memory import chunks_of; e = embedder_from_env(os.environ); q, a, b = e.embed(['a new pod keeps restarting after the release and never gets ready'], query=True) + e.embed(['A new pod restarts again and again: CrashLoopBackOff, the rollout does not finish.', 'The consumer group falls behind and its lag grows.']); d = lambda x, y: sum(i * j for i, j in zip(x, y)); print('model', len(q), 'near' if d(q, a) > d(q, b) else 'FAR', 'runbooks', len({c.runbook for c in chunks_of(Path(os.environ['RUNBOOKS_DIR']))}))" 2>&1 | tail -1 || true)
  echo "$modeled"
  if [ "$modeled" != "model 768 near runbooks 12" ]; then
    echo "::error::agent: the embedding model or the runbooks are not usable in the image"
    failed+=("agent (model)")
  fi
  echo "::endgroup::"
fi

CHAOS=opspilot-chaos-api
if $CHAOS_TOO; then
  cd "$ROOT/chaos"
  build=(docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA")

  echo "::group::chaos-api: build for amd64 + arm64"
  "${build[@]}" --platform "$PLATFORMS" .
  echo "::endgroup::"

  echo "::group::chaos-api: scan (Trivy: vulnerabilities + secrets, HIGH and CRITICAL)"
  "${build[@]}" --platform linux/amd64 --load -t "scan/$CHAOS:$TAG" .
  if ! trivy image --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,secret --no-progress "${TRIVY_IGNORE[@]}" "scan/$CHAOS:$TAG"; then
    failed+=(chaos-api)
  fi
  echo "::endgroup::"

  echo "::group::chaos-api: the app imports and finds its scenarios (as the image's own user, read-only)"
  # Only its runtime packages are in the image, so a package it needs but doesn't list would fail here. No cluster.
  offered=$(docker run --rm --read-only --network none --entrypoint python "scan/$CHAOS:$TAG" -c \
    "import opspilot_chaos.api, kubernetes; from opspilot_chaos import scenario; print('offers', *(i for i, s in scenario.load_all().items() if s.public))" 2>&1 || true)
  echo "$offered"
  if [ "$offered" != "offers C01 C02 C04 C05 C07 C08 C11 C12" ]; then
    echo "::error::chaos-api: the app or its scenarios are not usable in the image"
    failed+=("chaos-api (import)")
  fi
  echo "::endgroup::"
fi

DASHBOARD=opspilot-dashboard
if $DASHBOARD_TOO; then
  cd "$ROOT/dashboard"
  build=(docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA")

  echo "::group::dashboard: build for amd64 + arm64"
  "${build[@]}" --platform "$PLATFORMS" .
  echo "::endgroup::"

  echo "::group::dashboard: scan (Trivy: vulnerabilities + secrets, HIGH and CRITICAL)"
  "${build[@]}" --platform linux/amd64 --load -t "scan/$DASHBOARD:$TAG" .
  if ! trivy image --exit-code 1 --severity HIGH,CRITICAL --scanners vuln,secret --no-progress "${TRIVY_IGNORE[@]}" "scan/$DASHBOARD:$TAG"; then
    failed+=(dashboard)
  fi
  echo "::endgroup::"

  echo "::group::dashboard: it hands out the page and the script the page names (as the image's own user, read-only)"
  docker run --rm --detach --read-only --name dashboard --publish 127.0.0.1:9300:9300 "scan/$DASHBOARD:$TAG"
  page=$(curl -sf --retry 20 --retry-delay 1 --retry-all-errors http://127.0.0.1:9300/ || true)
  script=$(grep -oE 'assets/[^"]+\.js' <<<"$page" | head -n 1 || true)
  handed=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:9300/$script" || true)
  echo "the page names '$script': $handed"
  if [[ $page != *"<title>OpsPilot Command Center</title>"* || -z $script || $handed != 200 ]]; then
    echo "::error::dashboard: the image does not hand out its page"
    docker logs dashboard || true
    failed+=("dashboard (page)")
  fi
  docker stop dashboard > /dev/null || true
  echo "::endgroup::"
fi

if [ ${#failed[@]} -gt 0 ]; then
  echo "::error::Trivy found HIGH or CRITICAL problems, or a check inside the image failed, in: ${failed[*]} (nothing was published)"
  exit 1
fi

if $PUSH; then
  cd "$ROOT/services"
  for service in "${SERVICES[@]}"; do
    echo "::group::$service: publish $REGISTRY/opspilot-$service:$TAG"
    # From the cache again: both chips under one name (a manifest list)
    docker buildx build --build-arg "SERVICE=$service" --label "org.opencontainers.image.revision=$GITHUB_SHA" \
      --platform "$PLATFORMS" --push -t "$REGISTRY/opspilot-$service:$TAG" .
    echo "::endgroup::"
  done
  if $DETECTOR_TOO; then
    cd "$ROOT/ml/anomaly-detector"
    echo "::group::anomaly-detector: publish $REGISTRY/$DETECTOR:$TAG"
    docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA" \
      --platform "$PLATFORMS" --push -t "$REGISTRY/$DETECTOR:$TAG" .
    echo "::endgroup::"
  fi
  if $AGENT_TOO; then
    cd "$ROOT/agent"
    echo "::group::agent: publish $REGISTRY/$AGENT:$TAG"
    docker buildx build --build-context "runbooks=$ROOT/docs/runbooks" --label "org.opencontainers.image.revision=$GITHUB_SHA" \
      --platform "$PLATFORMS" --push -t "$REGISTRY/$AGENT:$TAG" .
    echo "::endgroup::"
  fi
  if $CHAOS_TOO; then
    cd "$ROOT/chaos"
    echo "::group::chaos-api: publish $REGISTRY/$CHAOS:$TAG"
    docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA" \
      --platform "$PLATFORMS" --push -t "$REGISTRY/$CHAOS:$TAG" .
    echo "::endgroup::"
  fi
  if $DASHBOARD_TOO; then
    cd "$ROOT/dashboard"
    echo "::group::dashboard: publish $REGISTRY/$DASHBOARD:$TAG"
    docker buildx build --label "org.opencontainers.image.revision=$GITHUB_SHA" \
      --platform "$PLATFORMS" --push -t "$REGISTRY/$DASHBOARD:$TAG" .
    echo "::endgroup::"
  fi
fi
