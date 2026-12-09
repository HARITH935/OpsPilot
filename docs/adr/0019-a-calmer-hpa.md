# ADR 0019 — A calmer, realistic HPA: CPU requests that match use, and a scale-up window

- **Status:** Accepted (Harith, 2026-12-09). The request was first 300m; measured too high in the same PR and set
  to 120m (see Decision 1).
- **Date:** 2026-12-09

## Context
Step 4.7 gave order, inventory and payment an HPA: 1–3 pods, aiming at 70% of the CPU *request*. The chart's
request is 100m, so the HPA's line is 70m.

PR #82's chaos run (C02, C05, C07, C11) showed what that does:
- Kubernetes events: the HPAs scaled while the shop was starting (inventory to 3 pods, order to 2, then 3), and
  inventory's went to **3 pods right as C02 began** (a new revision, so a new pod) and never came back down for the
  remaining 28 minutes. Every new JVM burns CPU while it warms up, far above a 70m line.
- **C02 failed.** The leak landed in 3 heaps instead of 1: about 8 MB/min per pod instead of ~25, so no pod
  reached 250 MB within 600 s.
- **C07 failed.** 3 pods are 3 Kafka readers for `orders.events`' 3 partitions: about 6 messages/s of capacity
  against ~3/s arriving, so the lag stayed between 0 and 3.
- And the scenarios' right answers lost their room: "scale out" (C07, C08) can't add a 4th reader to 3 partitions.

The quiet shop was already at its maximum. That isn't a fault of the scenarios: an HPA whose line sits below
normal use has no headroom, in a chaos lab or in production.

## Decision
1. **A CPU request that matches use:** `resources.requests.cpu: 120m` for the three autoscaled services (umbrella
   `values.yaml`). The HPA's line is 70% of it, 84m, and Kubernetes only acts beyond a 10% tolerance: ~92m.
   Measured in PR #82 (`kubectl top`, the `k8s` check's HPA test with 60 shoppers, two runs):
   - a quiet service: 15–27m;
   - under the HPA test: order-service 119m and 150m, inventory 68–97m, payment ~50m;
   - the same load gave up to 2× different numbers on two runs (runners differ).
   The chaos lab's 5–20 shoppers send a third or less of that load, an estimated ~60m at most. So the line sits
   between the two: usually 1 pod for the scenarios (not always, see Consequences), and the HPA test still
   crosses it by ~30%.
   - **300m was tried first**, from an estimate of "≳ 140m at 10–20 shoppers" (3 pods staying up during C02). That
     estimate counted 3 idling JVMs and C02's garbage collection. With 300m (line 210m) the HPA test passed once,
     only because a new pod's warm-up crossed the line, and failed once: nothing scaled.
2. **A scale-up window:** `behavior.scaleUp.stabilizationWindowSeconds: 120` in the service chart's HPA
   (`autoscaling.scaleUpStabilizationSeconds`). The HPA adds pods only when every recommendation of the last 2
   minutes asked for more. A new JVM burns CPU for a while after it starts, and every chaos injection starts one.
   Load that lasts longer than 2 minutes still scales. Scaling down keeps Kubernetes' default (5 minutes).
3. **The runner logs the pod count** of every Deployment a scenario touches, just before the fault
   (`Result.pods_before`), so a run shows whether the "1 pod" premise held.

## Consequences
- The scenarios keep the right answers of Part B §B6 (C07 and C08: scale), and scaling has room again (1 → 3).
- The scheduler reserves 3 × 20m more per pod set than before: no difference on any cluster.
- The HPA reacts 2 minutes later to a real surge. In exchange it no longer triples a service for every restart.
- 120m rests on two runs whose numbers differed up to 2×. `hpa-check.sh` now prints each HPA's CPU every 15 s and the
  highest share it reached, and the chaos log the pod counts, so later runs show how much margin is left.
- **Measured with 120m** (PR #82's last run):
  - The HPA test: order-service 126–250m and inventory 120–475m per pod, both scaled to 2 after the 2-minute
    window. The run before, the same load measured 97–119m: CI's machines differ that much.
  - The chaos lab: C02 started on 1 inventory pod, but C05 and C11 on 2 order pods and C07 on 2 inventory pods.
    Each scenario's revert starts a new pod, and the next scenario's shoppers arrive while it warms up: sometimes
    that lasts past the window. All four passed anyway (C07: lag 26 after 40 s with 2 readers).
  - So "1 pod" is the usual case, not a guarantee. A scenario that needs it (C02 grows one heap; C07 needs fewer
    readers than partitions) must pass with 2 pods too, and the log's pod count explains its numbers.

## Alternatives considered
- **Pin inventory to 1 pod during C02/C07** (an extra step setting the HPA's max to 1, undone afterwards). Small,
  but artificial, and it would later block the very fix ("scale") the agent should apply.
- **Adapt the scenarios to 3 pods** (more shoppers for C02; a 2 s delay for C07 with its right answer changed from
  scale to rollback). Deviates from Part B §B6, and leaves an HPA without headroom in place.
- **Only the scale-up window, keep 100m.** Close to the choice: the window is what removes the restart spikes. 100m
  puts the line at ~77m, near the ~60m estimated for 20 shoppers on a slow runner; 120m gives that some room, while
  the HPA test's load still crosses it.
- **300m** (the first try): the HPA test's 60 shoppers don't reliably reach 210m, so the check of step 4.7a fails.
