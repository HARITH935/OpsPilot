#!/usr/bin/env bash
# The sandbox's image (step 10.4, ADR 0033), built from this checkout and loaded into the kind nodes. Then
# SANDBOX=true deploy/k3s/agent-up.sh gives it to the executor, and deploy/k3s/sandbox-check.sh proves it.
# Never published: it holds the repository's Java sources and Maven's libraries (~1 GB); a pull request's sandbox is
# built from that pull request. The build compiles every service once, online (deploy/sandbox/run.sh --warm).
#   deploy/k3s/sandbox-up.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

IMAGE="opspilot-sandbox:dev-$(git rev-parse --short HEAD)"   # the name agent-up.sh looks for

echo "::group::Build $IMAGE"
# Built from services/ (the sources); the script comes from deploy/sandbox as a second build context
docker build --file deploy/sandbox/Dockerfile --build-context sandbox=deploy/sandbox \
    --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" --tag "$IMAGE" services
docker image ls "$IMAGE"
echo "::endgroup::"

echo "::group::Load it into the kind nodes"
kind load docker-image "$IMAGE" --name opspilot   # the Job's imagePullPolicy is IfNotPresent: this copy, no pull
echo "::endgroup::"
