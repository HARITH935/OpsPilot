#!/usr/bin/env bash
# Hands a chart to Argo CD (step 5.1b, ADR 0037) and waits until Argo has deployed it.
#   deploy/k3s/argocd-app-up.sh              the shop's apps chart: replaces `helm upgrade --install opspilot` in shop-up.sh
#                                            when SHOP_VIA_ARGOCD=true (only the k8s workflow sets it)
#   deploy/k3s/argocd-app-up.sh dashboard    the Command Center's page (step 12.8), called by dashboard-up.sh
# Needs deploy/k3s/argocd-up.sh, and what the chart needs: for the shop the data layer and the Secrets (shop-up.sh).
#   ARGOCD_REVISION  what Argo deploys: a Git ref or a commit SHA; default HEAD. In the workflow: the run's own commit
#                    (GITHUB_SHA: the merge commit on a pull request), so "the commit under test" is exact even if main moves.
#   IMAGE_TAG        for a chart whose image the run built itself (dashboard)
# Argo fetches it from GitHub, not from this checkout: the commit has to be pushed (on a PR it always is).
set -euo pipefail
cd "$(dirname "$0")/../.."

APP=${1:-opspilot}
REPO=https://github.com/${GITHUB_REPOSITORY:-HARITH935/OpsPilot}
REVISION=${ARGOCD_REVISION:-HEAD}

sed "s|__REPO_URL__|$REPO|g; s|__REVISION__|$REVISION|g; s|__IMAGE_TAG__|${IMAGE_TAG:-}|g" "deploy/argocd/$APP.yaml" | kubectl apply -f -

# On failure: what Argo itself says (conditions, per-object status) and its two pods' logs; the workflow's own failure
# step keeps the rest.
explain() {
  echo "::group::Argo CD's view of the $APP Application"
  kubectl get "application/$APP" --namespace argocd --output yaml || true
  kubectl logs --namespace argocd deploy/argocd-repo-server --tail=60 || true
  kubectl logs --namespace argocd statefulset/argocd-application-controller --tail=60 || true
  echo "::endgroup::"
}
trap 'explain' ERR

# Synced = what is in the cluster equals what Git renders; Healthy = Argo's health rules for every object pass (for a
# Deployment: its pods are ready, the same as `helm --wait`). Both, so a still-rolling app does not pass.
kubectl wait "application/$APP" --namespace argocd --for=jsonpath='{.status.sync.status}'=Synced --timeout=12m
kubectl wait "application/$APP" --namespace argocd --for=jsonpath='{.status.health.status}'=Healthy --timeout=12m

echo "Argo CD deployed $(kubectl get "application/$APP" --namespace argocd --output jsonpath='{.status.sync.revision}') (asked for $REVISION)"
kubectl get application --namespace argocd
