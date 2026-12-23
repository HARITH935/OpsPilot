#!/usr/bin/env bash
# Checks what Argo CD does with the shop's apps (step 5.1c, ADR 0037). Needs the shop deployed through Argo
# (shop-up.sh with SHOP_VIA_ARGOCD=true); runs in CI (k8s workflow), right after the shop is up and before any check
# that changes it by hand. Two things:
#   1. the revision: Argo deployed exactly the commit under test (EXPECT_SHA, the run's GITHUB_SHA);
#   2. self-heal: a Deployment scaled by hand stays that way while self-heal is off (the control), and is put back by
#      Argo within a minute once it is on. api-gateway: Git says 1 replica, and it has no HPA that would change it.
# Self-heal is OFF in deploy/argocd/opspilot.yaml (it would undo the executor's rollbacks and scaling, ADR 0037 addendum),
# so this script turns it on for the test and off again, whatever happens.
set -euo pipefail
cd "$(dirname "$0")/../.."
failed=0
ok()  { echo "ok    $*"; }
bad() { echo "FAIL  $*"; failed=1; }

APP=(application/opspilot --namespace argocd)
set_self_heal() { kubectl patch "${APP[@]}" --type merge --patch "{\"spec\":{\"syncPolicy\":{\"automated\":{\"selfHeal\":$1}}}}" > /dev/null; }
replicas() { kubectl get deploy/api-gateway --namespace opspilot-apps --output jsonpath='{.spec.replicas}'; }
cleanup() { set_self_heal false || true; kubectl scale deploy/api-gateway --namespace opspilot-apps --replicas="${GIT_REPLICAS:-1}" > /dev/null || true; }
trap cleanup EXIT

# 1. The revision
revision=$(kubectl get "${APP[@]}" --output jsonpath='{.status.sync.revision}')
if [[ -z ${EXPECT_SHA:-} ]]; then echo "skip  revision check: EXPECT_SHA not set (revision is $revision)"
elif [[ $revision == "$EXPECT_SHA" ]]; then ok "Argo deployed the commit under test: $revision"
else bad "Argo deployed $revision, the commit under test is $EXPECT_SHA"; fi

# 2. Self-heal. Start from a state equal to Git.
sync=$(kubectl get "${APP[@]}" --output jsonpath='{.status.sync.status}')
[[ $sync == Synced ]] && ok "the Application starts Synced" || bad "the Application starts as $sync, not Synced"
GIT_REPLICAS=$(replicas)
[[ $GIT_REPLICAS == 1 ]] && ok "api-gateway has $GIT_REPLICAS replica, as in Git" || bad "api-gateway has $GIT_REPLICAS replicas, Git says 1"

set_self_heal false
kubectl scale deploy/api-gateway --namespace opspilot-apps --replicas=2 > /dev/null
sleep 25   # long enough for Argo to have noticed (it watches the objects) and, if it were going to, to act
if [[ $(replicas) == 2 ]]; then ok "control: with self-heal off, the hand-made change stays"; else bad "control: the change was undone with self-heal off"; fi
state=""
for _ in $(seq 1 12); do   # Argo's status can lag a few seconds behind the change
  state=$(kubectl get "${APP[@]}" --output jsonpath='{.status.sync.status}')
  [[ $state == OutOfSync ]] && break
  sleep 5
done
[[ $state == OutOfSync ]] && ok "control: Argo reports the drift (OutOfSync)" || bad "control: Argo says $state, expected OutOfSync"
if [[ $(replicas) == 2 ]]; then :; else bad "control: the change was undone while self-heal was off"; fi

set_self_heal true
back=no
for _ in $(seq 1 12); do   # up to a minute
  [[ $(replicas) == "$GIT_REPLICAS" ]] && { back=yes; break; }
  sleep 5
done
[[ $back == yes ]] && ok "self-heal on: Argo put api-gateway back to $GIT_REPLICAS replica" \
                   || bad "self-heal on: api-gateway still has $(replicas) replicas after a minute"

exit $failed
