#!/usr/bin/env bash
# The shop's own test (step 4.4): one customer's visit through the gateway: login, an order, its payment, the stock.
#   deploy/k3s/shop-test.sh         exit 0 = passed; the Pod's log is printed
# With a Helm release `opspilot` (shop-up.sh's normal install) this is `helm test opspilot`. When Argo CD deployed the
# shop (5.1b, ADR 0037) there is no release to test, so the same chart's test Pod is rendered with `helm template`
# (release name opspilot, so the Pod keeps its name) and run by hand: delete the last one, create it, wait, read its log.
set -euo pipefail
cd "$(dirname "$0")/../.."
NS=opspilot-apps
POD=opspilot-test-order

if helm status opspilot --namespace "$NS" > /dev/null 2>&1; then
  exec helm test opspilot --namespace "$NS" --timeout "${TEST_TIMEOUT:-6m}" --logs
fi

helm dependency build deploy/helm/opspilot > /dev/null
kubectl delete pod "$POD" --namespace "$NS" --ignore-not-found --wait
helm template opspilot deploy/helm/opspilot --namespace "$NS" --show-only templates/tests/test-order.yaml \
  | kubectl apply --namespace "$NS" --filename -

phase=""
for _ in $(seq 1 72); do   # up to 6 minutes, like helm test's default
  phase=$(kubectl get pod "$POD" --namespace "$NS" --output jsonpath='{.status.phase}')
  [[ $phase == Succeeded || $phase == Failed ]] && break
  sleep 5
done
kubectl logs "$POD" --namespace "$NS" || true
[[ $phase == Succeeded ]] || { echo "shop test: the Pod ended as '${phase:-unknown}'" >&2; exit 1; }
