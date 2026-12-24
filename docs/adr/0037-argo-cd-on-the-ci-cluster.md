# ADR 0037 — Phase 5.1: Argo CD on the CI cluster, for the apps chart only, in `k8s.yml` only, the image tag bumped in the PR

- **Status:** Accepted (Harith, 2026-12-23: "go", then the three recommended choices below, answered one by one)
- **Date:** 2026-12-23
- **Builds on:** [ADR 0016](0016-publish-without-a-cloud-vm.md) (the CI kind cluster is the only real cluster; the GitOps loop is
  shown there), [ADR 0009](0009-lean-local-kubernetes.md) (lean local Kubernetes: heavy checks run in CI)
- **Changes:** Part B §B8 (Argo CD: "app-of-apps, auto-sync + self-heal for apps, manual sync for data operators") is
  narrowed for this first slice; Part B §B9 / Phase 5.1 ("CI bumps image tags in Git → auto-sync") is **not** done as
  written, see decision 4.

## Context
Phase 5.1 asks for an Argo CD app-of-apps on the CI cluster, with CI bumping image tags in Git and Argo syncing them, proven
in the `k8s` workflow. Reading the repository first turned up five facts that decide the design:

1. **`main` cannot take a bot's push.** Branch protection requires a pull request and six checks (`java-verify`,
   `python-loadgen`, `python-e2e`, `images`, `e2e`, `k8s`), enforced for admins. A bot that bumps the tag has to open a PR,
   and that PR has to pass `k8s` (25–60 minutes) before it merges: one full cluster run per bump.
2. **A pull request opened with the workflow's own `GITHUB_TOKEN` starts no workflows** (a GitHub rule against loops). The
   required checks would never run, so the PR could never merge. A bot PR needs a token the owner creates (a fine-grained
   personal access token or a GitHub App): a write credential for the repository, i.e. security-sensitive.
3. **Argo CD does not install charts with `helm install`.** It renders them with `helm template` and applies the result, so
   there is no Helm release and, as far as we know, **`helm test` does not run** (Argo ignores the test hooks). The `k8s`
   workflow runs four helm tests (`postgres`, `kafka`, `redis`, `opspilot`) that are part of what makes it required.
   *To be confirmed in 5.1b before anything relies on it.*
4. **Three workflows share the install scripts.** `kind-up.sh` and `shop-up.sh` are used by `k8s.yml`, `chaos-lab.yml` and
   `normal-traffic.yml`; the last two spend Gemini quota and hours of CI. A change to those scripts reaches them.
5. **The tag already lives in Git.** `deploy/helm/opspilot/values.yaml` holds `image.tag: sha-7d129e8` for all four services,
   with the comment "Phase 5's CI bumps it". Only the bump was never automated.

## Decision
1. **Where Argo runs: `k8s.yml` only.** A new script installs Argo CD into the `argocd` namespace of the cluster that
   workflow builds. `chaos-lab.yml` and `normal-traffic.yml` keep `shop-up.sh` and Helm, untouched.
2. **What Argo manages in this slice: the `opspilot` apps chart only** (the four services, their HPAs, PDBs, Gateway routes
   and NetworkPolicies). The data layer (CloudNativePG, Strimzi, Redis) and the operators stay in the scripts. This matches
   B8's "manual sync for data operators" and keeps the first slice small. Widening to an app-of-apps over the data layer is
   a later step, not forgotten: it needs the same answer to fact 3 and more of the install order.
3. **What the Application deploys:** this repository at the commit under test (`GITHUB_SHA`: the merge commit on a pull
   request, the pushed commit on `main`), path `deploy/helm/opspilot`, the same `values.yaml`, **automated sync with
   prune and self-heal**. An `AppProject` limits the source to this repository and the destination to `opspilot-apps`.
   The Secrets still come from `secrets-from-env.sh` before the first sync (Sealed Secrets is 5.2).
4. **The image tag is bumped in the pull request that needs it, not by a bot.** Harith, 2026-12-23: no bot yet. A small script may
   edit `values.yaml`; the PR that changes the services carries the new tag. This costs no write token and no extra
   `k8s` run per bump. **The honest gap:** "CI bumps image tags in Git" is **not automated**. The acceptance "a merged PR
   reaches the CI cluster through Argo CD with no manual step" is shown differently, in decision 5.
5. **What the `k8s` run must show** (each a check in the workflow, not a claim):
   - the `opspilot` Application is **Synced and Healthy at the commit under test** (the revision Argo reports equals
     `GITHUB_SHA`), with no `helm install` of the apps chart in this workflow;
   - **self-heal:** a Deployment scaled by hand (`kubectl scale`) is put back by Argo within a minute;
   - the four helm tests' checks still run: the three data-layer ones as today, the `opspilot` one from the chart's rendered
     test manifest, applied with `kubectl` (if fact 3 is confirmed);
   - on a push to `main` the same run deploys the merged commit this way, so every merge reaches the CI cluster through
     Argo CD with no manual step. What is **not** shown: Argo noticing a *later* Git change by itself (that needs a
     write token to push one).

## Alternatives considered
- **A bot PR with a personal access token or a GitHub App** (the original wording). Rejected for now: it needs a write
  credential only the owner can create (security-sensitive), and every bump costs a full `k8s` run to merge. Reachable later
  by adding one job to `images.yml` and a secret; nothing here prevents it.
- **Argo CD Image Updater.** Rejected: a new tool for the stack (needs approval) that also needs a write token.
- **Argo for the whole shop as an app-of-apps now.** Rejected for the first slice: it replaces much of `shop-up.sh`, loses
  more helm tests at once and touches the path the other workflows use. The plan keeps this open.
- **Argo in every workflow that builds a cluster.** Rejected: one mistake would break the chaos and traffic runs, which
  cost quota and hours. `k8s.yml` is the required check; it is the right place to prove it.
- **Pushing the tag bump straight to `main` with a deploy key.** Rejected: it bypasses the branch protection that the
  project relies on (`enforce_admins: true`); weakening it for convenience is the wrong direction.

## Consequences
- **The `k8s` run changes.** It gains an Argo CD install (about 1–2 minutes, ~0.5–1 GiB on the 16 GB runner) and loses the
  `helm upgrade --install opspilot` step. The other workflows do not change.
- **Two deploy paths exist on purpose** (Helm in the chaos and traffic workflows, Argo in `k8s`). Both read the same
  chart and values, so they cannot drift in what is deployed, only in how.
- **Argo gets cluster rights.** In a throw-away CI cluster that is acceptable; the `AppProject` still narrows what it may
  deploy. A real cluster would also need Argo's own RBAC and NetworkPolicies reviewed (the `argocd` namespace gets a
  default-deny policy with only the allows it needs: GitHub for the repository, the API server).
- **A risk we name now:** Argo (inside the cluster) must reach `github.com` to fetch the commit, including the merge
  commit of a pull request. If the default-deny rules or the runner block that, the fallback is a Git server inside the
  cluster fed by the workflow. Settled in 5.1b, before anything else is built on it.

## Slices (each its own PR, proved in `k8s`)
- **5.1a** Argo CD installed (chart and images pinned, `argocd` namespace with its NetworkPolicy), healthy; nothing yet managed.
- **5.1b** The `opspilot` Application and AppProject; the workflow deploys the apps through it; fact 3 settled; the helm-test
  replacement.
- **5.1c** The self-heal check and the revision check; the acceptance box ticked only with a green run on `main`.

## Addendum: what 5.1a decided (2026-12-23)
- **Core install, no UI.** Only the application controller, the repo server and Redis run (`server`, `dex`, `notifications`
  off; the ApplicationSet controller has no off switch in chart 10.20.6, so it is installed with 0 replicas). Everything
  is done through Kubernetes objects. Nothing listens for a person, so there is no login to guard on a throw-away cluster.
- **Pinned.** Chart `argo-cd` 10.20.6 (released 2026-12-08, over two weeks old), Argo CD v3.6.4 and Redis 8.6.4-alpine,
  both images by `sha256` digest (the multi-architecture index).
- **The namespace is applied by `argocd-up.sh`, not `kind-up.sh`,** so the chaos lab and normal-traffic clusters never get it.
- **Its network rules are looser than the shop's in one place:** egress is closed except DNS, its own pods, and TCP 443 and
  6443 to any address. GitHub's addresses change and the API server's differs per cluster, so the ports are pinned, not
  the address. `argocd-check.sh` proves that plain HTTP (port 80) to github.com is refused and HTTPS works.
- **The named risk is checked from the start:** the same script asks the repo server for the run's own ref
  (`refs/pull/N/merge` on a PR). Whether Argo can then *render and sync* that commit is 5.1b.

## Addendum: what 5.1b settled (2026-12-23)
- **Facts 1 and 3 answered by a run.** In PR #159's `k8s` run Argo fetched `refs/pull/159/merge` from GitHub through the
  namespace's rules, rendered the chart (including its `file://../service` sub-chart) and deployed it: `Synced` and
  `Healthy` about two minutes after the Application was created, at revision `a1a9576f…`, the same commit the 5.1a
  check saw for that ref. The fallback (a Git server in the cluster) is not needed.
- **`helm test` under Argo: no release, so no `helm test`.** The Application sets `skipTests` (the chart's test Pod is not
  deployed by Argo) and `deploy/k3s/shop-test.sh` runs the same Pod, rendered with `helm template` under the release name
  `opspilot`, by hand: used by `k8s.yml` and `pod-kill-check.sh`. With a Helm release it still calls `helm test`.
- **The switch is `SHOP_VIA_ARGOCD=true`, set only in `k8s.yml`.** `chaos-lab.yml` and `normal-traffic.yml` run the same
  `shop-up.sh` with Helm, as before. It refuses to combine with `SHOP_VALUES` (the Application renders `values.yaml` only).
- **No `selfHeal` yet, on purpose.** Automated sync with prune is on, so a Git change deploys itself. Self-heal would
  revert what the executor does on purpose (rollbacks, scaling, ADR 0032) and the replica counts the HPAs set. 5.1c must
  decide what Argo ignores (`ignoreDifferences`) before it is switched on, and test that the executor's rollback survives it.

## Addendum: what 5.1c does (2026-12-23)
- **The commit under test is pinned exactly.** The workflow gives Argo `GITHUB_SHA` (on a PR, the merge commit), not the
  moving ref `refs/pull/N/merge`, so a push to `main` while a run is going cannot change what Argo deploys.
  `argocd-heal-check.sh` compares the revision Argo reports with it.
- **Self-heal ships OFF in Git and is switched on only inside one test.** Decision 3 said "automated sync with prune and
  self-heal". The executor (ADR 0032) deliberately changes the live Deployments (rollback, restart, scale), and the checks
  that prove it (`executor-check.sh`) would be undone by Argo within seconds. So `deploy/argocd/opspilot.yaml` has
  `selfHeal: false`; `argocd-heal-check.sh` runs right after the shop is up, before anything changes it by hand, turns
  self-heal on for the test and off again (also on failure).
- **The test has a control.** `api-gateway` (1 replica in Git, no HPA) is scaled to 2 by hand with self-heal off: it must
  stay at 2 and Argo must report `OutOfSync`. Only then is self-heal switched on, and the Deployment must be back at 1
  within a minute. Without the control, "it went back" could have another cause.
- **Open question (decided in the addendum below, 2026-12-24):** should Argo self-heal in a real deployment next to the executor? The two disagree
  by design: the executor's rollback is a change Git does not know about, and self-heal reverts it. The honest options are
  (a) leave self-heal off for Deployments' pod templates (`ignoreDifferences`) and keep it for the rest, or (b) make the
  executor's rollback a Git change (a revert PR), which is slower and is Phase 10's design to change. Neither is built.

## Addendum: the self-heal question, decided on paper (2026-12-24) — WITHDRAWN, see the next addendum
- **Decision: option (a), `ignoreDifferences`.** Harith answered "go" to a message that listed the two options and named
  this one as my pick; that is the only basis for the choice, so it is cheap to change before anything is built on it.
  Argo may self-heal the apps chart **except** what the executor (ADR 0032) and the autoscalers change on purpose:
  - `Deployment`: `/spec/template` (a rollback puts back an older pod template; a restart adds a template annotation) and
    `/spec/replicas` (a scale, and the HPAs' counts);
  - `HorizontalPodAutoscaler`: `/spec/minReplicas` and `/spec/maxReplicas` (the executor raises them to scale).
  Everything else stays Git's: Services, the Gateway and routes, NetworkPolicies, PodDisruptionBudgets, ConfigMaps, and the
  rest of each Deployment (selector, probes, resources, security context). A hand-made change to those is put back.
- **What this costs, said plainly:** an image or env change made by hand on a Deployment is no longer reverted, because the
  whole pod template is ignored (Argo can only ignore by path, and the executor's rollback and restart both live there). The
  guard against a bad deploy stays the pull request and the smoke test (5.5), not Argo.
- **Not built.** `opspilot.yaml` still has `selfHeal: false` and `argocd-heal-check.sh` still switches it on for one
  test. Building this is a slice of its own (called 5.1d): the `ignoreDifferences` block, `selfHeal: true` in Git, the heal
  check no longer toggling it, and a check that the executor's rollback and scale survive self-heal. It changes behaviour
  under the workflow's own checks (`executor-check.sh`, `hpa-check.sh`, `pod-kill-check.sh`), so it needs several `k8s`
  runs and a go of its own. Option (b), the rollback as a Git revert, is left unbuilt and is Phase 10's to change.

## Addendum: option (a) rejected after research; self-heal stays off (2026-12-24)
Before building 5.1d I read how Argo CD treats `ignoreDifferences` and the earlier addendum's choice did not survive it.
- **Ignoring the pod template needs `RespectIgnoreDifferences=true`, and that option is unreliable on our Argo CD.** Without
  it, any sync overwrites the ignored fields with Git's, which would undo an executor rollback at the next sync. With it,
  reports describe diffs that are never applied and apps stuck OutOfSync
  ([#26588](https://github.com/argoproj/argo-cd/issues/26588), [#9678](https://github.com/argoproj/argo-cd/issues/9678)), and
  one chart dropped it as a default because "Failed to normalize target resources" appeared on Argo CD 3.6, the version
  here, with the upstream fix still open
  ([epics-containers PR #144](https://github.com/epics-containers/ec-helm-charts/pull/144),
  [#30674](https://github.com/argoproj/argo-cd/issues/30674)).
- **Inferred, not tested:** if the only difference between Git and the cluster is inside the ignored template, Argo sees
  nothing to sync, so a merged image bump might not deploy by itself (compare
  [#4912](https://github.com/argoproj/argo-cd/issues/4912)). The workflow could not show it: each run creates the
  Application fresh at the commit under test.
- **Decision (Harith: "ur recommendation", 2026-12-24): self-heal stays OFF in Git; 5.1d is not built.** What exists is
  enough and proven: Argo deploys every merged Git change, reports hand-made drift as OutOfSync, and
  `argocd-heal-check.sh` shows it can heal when switched on (with a control). The executor's rollbacks and scaling are
  untouched. The earlier addendum's choice of option (a) is withdrawn; it rested on a bare "go" and on not having read this.
- **What is lost, said plainly:** nothing reverts a hand-made change in the shop on its own. Drift shows as OutOfSync and a
  person (or the agent, reading it as evidence) acts. A real deployment that wants self-heal beside the executor needs
  option (b), the rollback as a Git revert, which is Phase 10's design to change, or a newer Argo CD where the option works;
  neither is built.

