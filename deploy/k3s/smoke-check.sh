#!/usr/bin/env bash
# The smoke test right after a deploy (step 5.5, ADR 0016): is the version Git names the one that is running, and does
# the shop answer? Fast (seconds once the pods are up), so it can run after EVERY deploy; the long checks (orders end to
# end, network rules, killed pods, load) come after it, in their own scripts.
#   deploy/k3s/smoke-check.sh [base URL, default http://localhost]       (needs kubectl, helm, curl)
# 1. every service's Deployment has finished rolling out (no old pod left, no new one still starting);
# 2. the images the pods run are exactly the images the chart renders from this checkout: if Argo CD (or a hand) left an
#    older version running, or the chart names a version nobody runs, this fails. In the k8s workflow the checkout IS the
#    commit Argo deployed (argocd-heal-check.sh proves that), so "the chart" = "Git";
# 3. through the front door, the shop's product list answers (the routes work and a service behind them is alive).
set -euo pipefail
cd "$(dirname "$0")/../.."
NS=opspilot-apps
BASE=${1:-http://localhost}
SERVICES=(order-service inventory-service payment-service api-gateway)
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

# 1. Rolled out
for service in "${SERVICES[@]}"; do
  if kubectl rollout status "deploy/$service" --namespace "$NS" --timeout=2m > /dev/null 2>&1; then ok "$service has finished rolling out"
  else bad "$service has not finished rolling out"; fi
done

# 2. The images. expected: every image the chart's workloads name (one per line, sorted, without the test Pod: the
# gateway's image is in the list anyway). running: every image any of its pods runs, init containers included.
helm dependency build deploy/helm/opspilot > /dev/null
expected=$(helm template opspilot deploy/helm/opspilot --namespace "$NS" --skip-tests \
  | awk '$1 == "image:" {gsub(/"/, "", $2); print $2}' | sort -u)
running=$(kubectl get pods --namespace "$NS" --selector app.kubernetes.io/instance=opspilot \
  --output jsonpath='{range .items[*]}{range .spec.initContainers[*]}{.image}{"\n"}{end}{range .spec.containers[*]}{.image}{"\n"}{end}{end}' \
  | sort -u)
if [[ -z $expected ]]; then bad "the chart names no image (the check itself is broken)"
elif [[ $expected == "$running" ]]; then ok "the pods run exactly the images the chart names ($(wc -l <<<"$expected" | tr -d ' ') images)"
else
  bad "the running images differ from the chart's"
  echo "      only in the chart:   $(comm -23 <(echo "$expected") <(echo "$running") | paste -sd' ' -)"
  echo "      only running:        $(comm -13 <(echo "$expected") <(echo "$running") | paste -sd' ' -)"
fi

# 3. The front door. Up to 60 s: Traefik picks up a new route within seconds.
products=""
for _ in $(seq 1 60); do
  products=$(curl -s -m 10 "$BASE/api/products" || true)
  case "$products" in *SKU-1*) break ;; esac
  sleep 1
done
case "$products" in *SKU-1*) ok "GET /api/products through the front door" ;; *) bad "GET /api/products: '${products:0:200}'" ;; esac

exit $failed
