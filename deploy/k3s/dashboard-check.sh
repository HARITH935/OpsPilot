#!/usr/bin/env bash
# The Command Center on the cluster (step 12.8, ADR 0041), asked from OUTSIDE through the front door, as a visitor does.
# Needs dashboard-up.sh and agent-up.sh. Usage: deploy/k3s/dashboard-check.sh <folder for the pictures> [http://localhost]
# Checks: the page and every file it names; nothing else of the pod or the cluster; its data at the same address; the pod
# can call nobody; Argo CD (where it is) puts a change made by hand back; every page in a real browser, laptop and phone.
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd)
BASE=${2:-http://localhost}
cd "$(dirname "$0")/../.."
NS=opspilot-agent
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }
status() { curl -s -o /dev/null -w '%{http_code}' -m 10 "$@" || true; }

# 1. The page. Waits up to 60 s: Traefik picks up a new route within seconds
for _ in $(seq 1 60); do
  page=$(curl -s -m 10 "$BASE/" || true)
  case "$page" in *"OpsPilot Command Center"*) break ;; esac
  sleep 1
done
case "$page" in *"OpsPilot Command Center"*) ok "$BASE/ is the Command Center" ;; *) bad "$BASE/: '${page:0:200}'" ;; esac
headers=$(curl -s -m 10 -o /dev/null -D - "$BASE/" | tr -d '\r')
for want in "frame-ancestors 'none'" "cache-control: no-cache" "x-content-type-options: nosniff"; do
  grep -qi "$want" <<<"$headers" && ok "it is sent with: $want" || bad "the page's headers lack: $want"
done
files=$(grep -oE 'assets/[^"]+' <<<"$page" | sort -u || true)
[ -n "$files" ] || bad "the page names no file of its own"
for file in $files recorded/evals.json; do
  code=$(status "$BASE/$file")
  [ "$code" = 200 ] && ok "/$file" || bad "/$file: $code"
done

# 2. Nothing else: not the pod's own files, not the paths the shop keeps inside
for path in /main.py /assets/../main.py /assets/%2e%2e/main.py /assets/ /healthz /actuator/health /admin; do
  code=$(status --path-as-is "$BASE$path")
  case "$code" in 400|404) ok "$path: $code" ;; *) bad "$path: $code, expected 404 (or 400: a path the front door refuses)" ;; esac
done

# 3. Its data, at the same address: that is why the login cookie works without any extra rule
answer=$(curl -s -m 20 -H 'Content-Type: application/json' -d '{"query": "{ serviceHealth { name } }"}' "$BASE/graphql" || true)
services=$(jq -r '.data.serviceHealth | length' <<<"$answer" 2> /dev/null || echo 0)
[ "${services:-0}" -ge 4 ] && ok "/graphql answers beside it: $services services" || bad "/graphql: '${answer:0:200}'"

# 4. The pod can call nobody (control: it reaches itself, so the test can tell)
reaches() { kubectl exec --namespace $NS deploy/dashboard -- timeout 3 bash -c "</dev/tcp/$1/$2" > /dev/null 2>&1; }
reaches localhost 9300 && ok "control: the pod reaches itself" || bad "control: the pod can't even reach itself"
for target in "agent.$NS.svc 9000" "agent-executor.$NS.svc 9100" "api-gateway.opspilot-apps.svc 8080" "kubernetes.default.svc 443"; do
  read -r host port <<<"$target"
  if reaches "$host" "$port"; then bad "the page's pod reached $host:$port"; else ok "it can't reach $host:$port"; fi
done

# 5. Argo CD, where the page came through it: a second pod started by hand is gone again within a minute
if kubectl get application/dashboard --namespace argocd > /dev/null 2>&1; then
  kubectl scale deploy/dashboard --namespace $NS --replicas=2 > /dev/null
  replicas=2
  for _ in $(seq 1 30); do
    replicas=$(kubectl get deploy/dashboard --namespace $NS --output jsonpath='{.spec.replicas}')
    [ "$replicas" = 1 ] && break
    sleep 2
  done
  [ "$replicas" = 1 ] && ok "Argo CD put a change made by hand back" || bad "a minute after scaling by hand there are still $replicas replicas"
fi

# 6. A real browser: every page, on a laptop and on a phone, with live data and no complaint (dashboard/live/pages.live.ts)
(cd dashboard && npm ci --no-audit --no-fund > /dev/null && LIVE_RESULTS="$out" LIVE_PAGE="$BASE" npm run test:live -- pages) \
  && ok "every page opens in Chrome" || bad "a page did not open as it should (pictures: $out)"

exit $failed
