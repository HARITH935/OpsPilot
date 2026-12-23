#!/usr/bin/env bash
# Checks that Argo CD is installed and healthy, and manages nothing yet (step 5.1a, ADR 0037). Needs deploy/k3s/argocd-up.sh
# to have run; runs in CI (k8s workflow), or locally:  deploy/k3s/argocd-check.sh
# Besides "the pods are up", it settles the risk ADR 0037 named: can the repo server, behind the namespace's closed-by-
# default network rules, reach github.com, and see the merge commit of a pull request? (CHECK_REF: the Git ref to look
# for; the workflow passes the run's own, refs/pull/N/merge on a PR. Default: the repository's HEAD.)
set -euo pipefail
cd "$(dirname "$0")/../.."
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

REPO=https://github.com/${GITHUB_REPOSITORY:-HARITH935/OpsPilot}
REF=${CHECK_REF:-HEAD}

# 1. The three pods that run are Ready, and none of them has been restarted
kubectl rollout status statefulset/argocd-application-controller --namespace argocd --timeout=3m > /dev/null \
  && ok "application controller is ready" || bad "application controller is not ready"
for deploy in argocd-repo-server argocd-redis; do
  kubectl rollout status "deploy/$deploy" --namespace argocd --timeout=3m > /dev/null \
    && ok "$deploy is ready" || bad "$deploy is not ready"
done
restarts=$(kubectl get pods --namespace argocd --output jsonpath='{range .items[*].status.containerStatuses[*]}{.restartCount}{"\n"}{end}' | paste -sd+ - | bc)
[[ ${restarts:-0} -eq 0 ]] && ok "no container has restarted" || bad "containers restarted $restarts times"

# 2. Its two object types exist, and nothing is managed yet
for crd in applications.argoproj.io appprojects.argoproj.io; do
  kubectl wait --for=condition=Established "crd/$crd" --timeout=1m > /dev/null \
    && ok "$crd is known to the cluster" || bad "$crd is missing"
done
apps=$(kubectl get applications.argoproj.io --all-namespaces --no-headers 2>/dev/null | wc -l | tr -d ' ')
[[ $apps -eq 0 ]] && ok "no Application yet (5.1a installs, 5.1b manages)" || bad "$apps Application(s) exist"

# 3. The repo server, through the network rules: GitHub's HTTPS is open, plain HTTP (port 80) is not. The server is
# Argo CD's own image, which has git; HOME=/tmp because its root filesystem is read-only (/tmp is writable).
in_repo_server() { kubectl exec --namespace argocd deploy/argocd-repo-server --container repo-server -- env HOME=/tmp "$@"; }
if out=$(in_repo_server git ls-remote "$REPO" "$REF" 2>&1) && [[ -n $out ]]; then
  ok "the repo server sees $REF of $REPO: ${out%%$'\t'*}"
else
  bad "the repo server cannot see $REF of $REPO: $out"
fi
if in_repo_server timeout 20 git ls-remote "http://github.com/${REPO#https://github.com/}" HEAD > /dev/null 2>&1; then
  bad "plain HTTP (port 80) to github.com got through: the closed-by-default rules do not hold"
else
  ok "plain HTTP (port 80) to github.com is refused"
fi

exit $failed
