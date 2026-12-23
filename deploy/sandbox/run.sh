#!/usr/bin/env bash
# The sandbox's one job (step 10.4, ADR 0033): put a fix's files in place, build the service, run its tests.
#
#   sandbox-run <service>   in a Job (the executor starts it): the files from /patch, then that service's build and
#                           tests, offline. Exit 0 = passed. The last lines are a summary the executor reads.
#   sandbox-run --warm      once, when the image is built, online: every library and plugin the builds need lands
#                           in ~/.m2, so the runs need no network.
#
# *FaultTest classes are left out too: they check that a chaos fault is still there, so a correct fix breaks them
# (ADR 0033 addendum 3). The summary names them.
#
# Tests that need Docker (Testcontainers: Postgres, Kafka, Redis) can't run here: there is no Docker in the sandbox,
# and no network. They are skipped, by name, and the summary says how many (Harith's choice, 2026-12-20).
set -euo pipefail
# The image's folders; a test points them elsewhere (agent/tests/test_fixes.py runs this script with a fake Maven)
SRC=${SANDBOX_SRC:-/src}
PATCH=${SANDBOX_PATCH:-/patch}
TMP=${TMPDIR:-/tmp}
cd "$SRC"

# The test classes that start containers: every one imports a *Testcontainers* configuration or uses
# @ServiceConnection. One per line as Surefire wants them (com/opspilot/.../XTest.java), for -Dsurefire.excludesFile.
no_docker_excludes() {
  grep -rlE 'Testcontainers|@ServiceConnection' --include='*.java' -- */src/test/java 2>/dev/null \
    | sed -E 's#^[^/]+/src/test/java/##' | sort -u > "$1" || true
}

mvn_args=(--batch-mode --no-transfer-progress)

if [[ ${1:-} == --warm ]]; then
  no_docker_excludes "$TMP/excludes"
  # Every module compiled, its tests too, without running them: the libraries and plugins of a whole build. Then the
  # shared modules' tests that need no Docker, which fetches Surefire's test runner too. Whether this commit's own
  # tests pass is CI's job (ci-java.yml); the sandbox judges a fix, and runs every test of its service then.
  ./mvnw "${mvn_args[@]}" verify -DskipTests
  ./mvnw "${mvn_args[@]}" -pl common-events,common-messaging test -Dsurefire.excludesFile="$TMP/excludes"
  rm -rf -- */target   # each sandbox run starts from the sources, not from this build's classes
  exit 0
fi

service=${1:?usage: sandbox-run <service>}
case "$service" in
  order-service | inventory-service | payment-service | api-gateway) ;;
  *) echo "sandbox: $service is not one of the shop's services"; exit 2 ;;
esac

# ── The network first: nothing of the fix runs before the sandbox is closed ─────────────────────────────────────────
# The namespace's deny-all policy reaches a new pod a few seconds after it starts: kind's policy controller lets a pod
# it doesn't know yet through (sandbox-check.sh saw the API's address open at the start, closed a moment later). So
# the Kubernetes API's address (every pod is told it) must refuse us first: tried every 2 s, at most
# SANDBOX_CLOSED_WAIT seconds (60), else nothing runs. Outside a cluster (the tests) there is no such address.
network="not in a cluster"
if [[ -n ${KUBERNETES_SERVICE_HOST:-} ]]; then
  waited=0
  while timeout 2 bash -c "exec 3<>/dev/tcp/$KUBERNETES_SERVICE_HOST/${KUBERNETES_SERVICE_PORT:-443}" 2> /dev/null; do
    if (( waited >= ${SANDBOX_CLOSED_WAIT:-60} )); then
      echo "== sandbox summary"
      echo "the sandbox's network was still open after $waited s: the fix wasn't run"
      echo "result: failed"
      exit 3
    fi
    sleep 2
    waited=$((waited + 2))
  done
  network="closed after $waited s"
fi

# ── The tests that keep a chaos fault broken ────────────────────────────────────────────────────────────────────────
# Removed, not just skipped: they use the faulty code's insides, so a fix could stop them from compiling. And before the
# fix's files go in, so a fix can't get out of a test by giving its own this name.
fault_tests=$(find "$service/src/test/java" -name '*FaultTest.java' 2> /dev/null | sort || true)
fault_names=""
while read -r file; do
  [[ -z $file ]] && continue
  rm -- "$file"
  fault_names+=" $(basename -- "$file" .java)"
done <<< "$fault_tests"

# ── The fix's files: $PATCH/paths lists "<key> <path>", the content is $PATCH/<key> (a ConfigMap, /patch) ────────
# The executor checked every path already (services/<service>/src/...); checked again here, and nothing else is read.
# Stop if there is no fix at all: a build without one would pass, and that would be read as the fix passing
[[ -f $PATCH/paths ]] || { echo "sandbox: no fix here ($PATCH/paths is missing)"; exit 2; }
patched=0
while read -r key path; do
  [[ -z $key ]] && continue
  rel=${path#services/}
  if [[ $path != services/"$service"/src/* || $rel == *..* || ! -f $PATCH/$key ]]; then
    echo "sandbox: refused $path"
    exit 2
  fi
  mkdir -p -- "$(dirname -- "$rel")"
  cp -- "$PATCH/$key" "$rel"
  patched=$((patched + 1))
  echo "patched $path"
done < "$PATCH/paths"
(( patched > 0 )) || { echo "sandbox: the fix has no files"; exit 2; }

no_docker_excludes "$TMP/excludes"
skipped=$(wc -l < "$TMP/excludes" | tr -d ' ')

# -pl: the service, -am: and the modules it uses (common-events, common-messaging), their tests too. --offline: no
# network is the rule here, and everything Maven needs is in ~/.m2 since --warm.
set +e
./mvnw "${mvn_args[@]}" --offline -pl "$service" -am verify -Dsurefire.excludesFile="$TMP/excludes" 2>&1 \
  | tee "$TMP/build.log"
status=${PIPESTATUS[0]}
set -e

# ── The summary: the executor reads the log's last lines from this marker on, so keep it short ──────────────────────
echo "== sandbox summary"
echo "$service: $patched file(s) from the fix; $skipped test class(es) that need Docker skipped (no Docker here)"
[[ -z $fault_names ]] || echo "left out, they check that a chaos fault is still there (a real fix deletes them):$fault_names"
echo "network: $network"
# Surefire's totals, one per module: "Tests run: 12, Failures: 0, Errors: 0, Skipped: 0" (a class's own line has more)
grep -E '^\[(INFO|WARNING|ERROR)\] Tests run: [0-9]+, Failures: [0-9]+, Errors: [0-9]+, Skipped: [0-9]+$' "$TMP/build.log" \
  | sed -E 's/^\[[A-Z]+\] //' | awk '!seen[$0]++' | grep . || echo "no test totals (the build stopped before the tests)"
# What failed, at most 25 lines: Surefire's first Failures:/Errors: block (the one with each assertion's message on
# the lines after the test's name; its later repeat has only the names), compile errors, and Maven's reason
awk '
  /^\[ERROR\] (Failures|Errors): *$/ && !done { block = 1; seen = 1; print; next }
  block && (/^\[INFO\]/ || /^\[ERROR\] Tests run:/) { block = 0 }
  seen && /^\[ERROR\] Tests run: [0-9]+, Failures/ { done = 1 }
  block { print; next }
  /^\[ERROR\] .*\.java:\[[0-9]+,[0-9]+\]/ { print }
  /^\[ERROR\] Failed to execute goal/ && !goal { goal = 1; print }
' "$TMP/build.log" | head -n 25 | cut -c1-240 || true
if [[ $status -eq 0 ]]; then echo "result: passed"; else echo "result: failed"; fi
exit "$status"
