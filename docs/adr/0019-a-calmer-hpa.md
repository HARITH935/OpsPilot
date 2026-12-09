# ADR 0019 — A calmer, realistic HPA: CPU requests that match use, and a scale-up window

- **Status:** Accepted (Harith, 2026-12-09)
- **Date:** 2026-12-09

## Context
Step 4.7 gave order, inventory and payment an HPA: 1–3 pods, aiming at 70% of the CPU *request*. The chart's
request is 100m, so the HPA's line is 70m.

PR #82's chaos run (C02, C05, C07, C11) showed what that does:
- Kubernetes events: inventory's HPA went to **3 pods right as C02 began** (a new revision, so a new pod) and never
  came back down for the remaining 28 minutes. Staying at 3 means each pod averaged at least ~47m, so inventory
  needs about **140m or more** at 10–20 shoppers: double what one pod may use before the HPA adds another.
- **C02 failed.** The leak landed in 3 heaps instead of 1: about 8 MB/min per pod instead of ~25, so no pod
  reached 250 MB within 600 s.
- **C07 failed.** 3 pods are 3 Kafka readers for `orders.events`' 3 partitions: about 6 messages/s of capacity
  against ~3/s arriving, so the lag stayed between 0 and 3.
- And the scenarios' right answers lost their room: "scale out" (C07, C08) can't add a 4th reader to 3 partitions.

The quiet shop was already at its maximum. That isn't a fault of the scenarios: an HPA whose line sits below
normal use has no headroom, in a chaos lab or in production.

## Decision
1. **A CPU request that matches use:** `resources.requests.cpu: 300m` for the three autoscaled services (umbrella
   `values.yaml`), so the HPA's line is 210m. Measured need at 10–20 shoppers: ≳ 140m. So the quiet shop runs
   1 pod each, and real load still scales: the `k8s` check's 60-shopper HPA test runs in the same PR.
2. **A scale-up window:** `behavior.scaleUp.stabilizationWindowSeconds: 120` in the service chart's HPA
   (`autoscaling.scaleUpStabilizationSeconds`). The HPA adds pods only when every recommendation of the last 2
   minutes asked for more. A new JVM burns CPU for a while after it starts, and every chaos injection starts one.
   Load that lasts longer than 2 minutes still scales. Scaling down keeps Kubernetes' default (5 minutes).
3. **The runner logs the pod count** of every Deployment a scenario touches, just before the fault
   (`Result.pods_before`), so a run shows whether the "1 pod" premise held.

## Consequences
- The scenarios keep the right answers of Part B §B6 (C07 and C08: scale), and scaling has room again (1 → 3).
- The scheduler reserves 3 × 300m = 0.9 CPU more per pod set. Fine on CI's kind cluster (each node sees the
  runner's 4 cores). The laptop's one-node cluster (2 CPUs, ADR 0009) may no longer fit everything; it hasn't been
  used for the full shop since step 4.5 (heavy checks run in CI).
- The HPA reacts 2 minutes later to a real surge. In exchange it no longer triples a service for every restart.
- 300m rests on one estimate (≳ 140m). The pod counts in the chaos log and the HPA test will tell whether to adjust.

## Alternatives considered
- **Pin inventory to 1 pod during C02/C07** (an extra step setting the HPA's max to 1, undone afterwards). Small,
  but artificial, and it would later block the very fix ("scale") the agent should apply.
- **Adapt the scenarios to 3 pods** (more shoppers for C02; a 2 s delay for C07 with its right answer changed from
  scale to rollback). Deviates from Part B §B6, and leaves an HPA without headroom in place.
- **Only the scale-up window, keep 100m.** Removes the restart spikes, but steady use (~140m) is still double one
  pod's line, so the HPA would still settle at 2–3 pods.
