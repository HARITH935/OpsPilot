# ADR 0018 — Phase 7 foundations: Chaos Mesh in CI, scenarios as data, a fault is a new revision

- **Status:** Accepted (Harith, 2026-12-09)
- **Date:** 2026-12-09

## Context
Phase 7 needs a failure lab: the 12 scenarios of Part B §B6, each one injectable on demand, reverted automatically,
visible in Grafana, and labelled with its ground truth (Phases 8, 9 and 13 score themselves against it).

Facts that shape it:
- **The cluster only exists in CI** (ADR 0009, 0016): the 8 GB laptop can't run it. Phase 7 runs where Phase 4 and 6 run.
- **Chaos Mesh needs host access.** Its `chaos-daemon` (one per node) enters other containers' network and process
  namespaces to add delays (`tc`) or burn CPU. It must run privileged, which Pod Security "restricted" forbids.
- **The 12 faults are of four kinds**, and only three use Chaos Mesh:

| Kind | Scenarios | How |
|---|---|---|
| Chaos Mesh object | C04 network latency, C08 CPU stress, C11 pod kill | `NetworkChaos`, `StressChaos`, `PodChaos` |
| A changed setting | C01 bad `DB_URL`, C06 pool of 2, C10 wrong JWT key, C12 failing payments | an env var on the Deployment |
| A fault in our code, behind a flag | C02 memory leak, C05 30% errors, C07 slow consumer | an env var switches it on |
| Scale / data | C09 Redis to 0, C03 missing index | scale the StatefulSet; C03: a repeatable migration behind a flag ([ADR 0020](0020-faults-in-the-schema.md)) |

- **Running all 12 one after another takes about an hour** (inject, let it show, revert, recover, cool down), plus
  ~10 minutes to build the cluster. The `k8s` check already takes ~25 minutes per PR.

## Decision
1. **Chaos Mesh 2.8.8** (the newest release older than two weeks) from its Helm chart, in namespace `chaos-mesh`, on
   the CI cluster only. That namespace is the **one** with Pod Security `privileged`; all others stay `restricted`.
   Chart values: containerd runtime with kind's socket, one controller replica, **no dashboard** (a web UI that can
   start chaos; the public "Break it yourself" is our own API in Phase 12), no DNS server (no DNS scenario).
2. **Chaos Mesh can only touch `opspilot-apps`.** `controllerManager.enableFilterNamespace: true` makes it ignore every
   namespace without the annotation `chaos-mesh.org/inject=enabled`, and only `opspilot-apps` gets it. So the rule of
   CLAUDE.md §9 (never `kube-system`, `argocd`, `opspilot-obs`, `opspilot-data`, the agent) is enforced by Chaos Mesh
   itself, not only by our runner. Proven in CI with an experiment aimed at `opspilot-data` that must do nothing.
3. **A fault is a new revision.** Settings and code flags are injected by setting an env var **on the Deployment**
   (an explicit `env` wins over the chart's ConfigMap). That makes a new ReplicaSet, exactly like a bad release: it
   shows in the rollout history, and `rollout undo` (ROLLBACK_DEPLOYMENT, Phases 9–10) really fixes it.
   C05 ("the order image returns 500 on 30% of requests") is therefore a flag on the same image, not a second image:
   the same effect for the agent, without building and publishing a broken image.
4. **Fault flags in our code** (C02, C05, C07): small, named `CHAOS_*`, **off by default**, read once at start, logged
   at WARN when on. The C02 leak is real code with a real bug, so Phase 10 can open a real fix PR for it.
5. **Scenarios are data:** `chaos/scenarios/Cxx.yaml` with B6's fields (`id, name, inject, revert, duration,
   ground_truth, public`), checked by a Pydantic model. `inject` is a list of typed actions (`chaos_mesh`, `set_env`,
   `scale`); `revert: auto` (the default) means the runner restores exactly what it changed. **One field more than
   B6: `signal`**, the PromQL that must move while the fault is on — the same query as the Grafana panel that shows
   it. That turns "clearly visible in Grafana" (Phase 7's acceptance) into something a check can prove.
6. **`chaos/run.py`** (Python 3.11, uv, the `kubernetes` client, Pydantic — all in the stack): validate → refuse any
   namespace but `opspilot-apps` (an allowlist, not a list of forbidden ones) → inject → wait until the `signal` moves
   → wait `duration` → **always revert** (also on error or Ctrl+C) → wait until healthy → cool-down. Unit-tested
   without a cluster.
7. **Their own workflow, `chaos`** (Harith's choice, 2026-12-09): on a pull request it runs only the scenarios whose
   files changed, plus C11 as a quick smoke test; on `main` and on demand (`workflow_dispatch`) it runs all 12, under
   Locust traffic. The `k8s` check stays as it is.
8. **toxiproxy is not used for now:** every fault in the catalogue is reachable with Chaos Mesh or a Deployment
   change. It stays the fallback if `NetworkChaos` can't add delays on GitHub's runners (it needs the kernel's `netem`).

## Steps
- 7.1 Chaos Mesh on the CI cluster and the `chaos` workflow; a `PodChaos` kills an order pod and the shop recovers;
  one aimed at `opspilot-data` does nothing.
- 7.2 `chaos/run.py` + the scenario schema + unit tests; C11 and C12 as the first scenarios, run in CI.
- 7.3 The three code flags (C02, C05, C07), with tests; new images.
- 7.4a The new images + C02, C05, C07 · 7.4b C01, C06, C09, C10 · 7.4c C03 (its mechanism chosen then: ADR 0020, with 7.4d).
- 7.5 C04 (`NetworkChaos`) and C08 (`StressChaos`).
- 7.6 A runbook per scenario in `docs/runbooks/`; Grafana annotations when chaos starts and ends; all 12 green on
  `main`; wrap-up.

## Consequences
- One privileged namespace in the cluster. Its blast radius is limited by decision 2, and it only exists in CI.
- Production code carries three fault flags. They are off unless a Deployment sets them, and each is one `if`.
- Nothing chaos-related runs on the laptop.
- Phase 5's Argo CD self-heal would undo a `set_env` injection within seconds; Phase 5 has to allow for it
  (`ignoreDifferences` on container env, or sync paused during a run).

## Alternatives considered
- **A second "broken" image for C05:** closer to the wording of B6, but needs a separate build, a published broken
  image, and a tag to manage; a flag gives the agent the same evidence (a new revision, errors after it).
- **Changing the ConfigMap instead of the Deployment:** pods don't restart on a ConfigMap change, and `rollout undo`
  wouldn't revert it, so the "rollback fixes it" story would be false.
- **Chaos Mesh's dashboard:** convenient, but it is a second, unauthenticated way to start chaos.
- **All 12 inside the `k8s` check:** one place, but every `k8s` PR would wait ~90 minutes instead of ~25.
- **12 clusters in parallel (a matrix):** ~15 minutes, but 12 runners at once and the cluster setup repeated 12 times.
- **toxiproxy first:** a proxy in front of each dependency means rewiring every service's addresses; not needed by any
  of the 12 scenarios today.
