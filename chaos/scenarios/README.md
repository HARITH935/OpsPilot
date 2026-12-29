# Chaos scenarios

One file per scenario of Part B §B6. The file name is the id (`C12.yaml` holds `id: C12`). Every file is checked by
`../opspilot_chaos/scenario.py`. An unknown key, a wrong category or a target outside `opspilot-apps` is refused.

| ID | Scenario | Injection | Signal (a Grafana panel's query) | Right answer | Since |
|---|---|---|---|---|---|
| C01 | Crash loop after a bad config | `DB_URL` with a typo'd host on payment-service | payment-service container restarts (last 2 min) > 0 | ROLLBACK_DEPLOYMENT | 7.4b |
| C02 | Memory leak | `CHAOS_LEAKY_CACHE=true` on inventory-service (each product view leaves ~128 KB on the heap), 10 shoppers | the fullest inventory pod's heap > 180 MB (it dies at ~220 MB, ~4 min in) | ROLLBACK_DEPLOYMENT / RESTART_POD + CODE_FIX_PR | 7.4a |
| C03 | Slow query | `CHAOS_MISSING_INDEX=true` on order-service: its migration drops `orders(status, created_at)`; on the lab's 300k old orders, 10 shoppers + the PENDING order list | p95 of order-service's `GET /api/orders` (last minute) > 25 ms | ROLLBACK_DEPLOYMENT / CODE_FIX_PR | 7.4d |
| C04 | Network latency | NetworkChaos `delay` 800 ms on payment-service's packets to Kafka (`externalTargets`) | p95 order created → confirmed (last minute) > 2.5 s | NO_ACTION / escalate | 7.5 |
| C05 | Bad deploy | `CHAOS_ORDER_ERROR_RATE=0.3` on order-service (~30% of `/api/orders` answer 500) | order-service's share of 5xx answers > 10% | ROLLBACK_DEPLOYMENT | 7.4a |
| C06 | Connection pool exhaustion | `SPRING_DATASOURCE_HIKARI_MAXIMUMPOOLSIZE=2` on order-service; 60 shoppers, 2 in 3 requests listing the ~270k CONFIRMED orders | the average wait for a DB connection (order-service, last minute) > 5 ms | ROLLBACK_DEPLOYMENT / CONFIG_FIX_PR | 7.4b, 7.4d |
| C07 | Consumer lag | `CHAOS_CONSUMER_DELAY_MS=1500` on inventory-service, 20 shoppers | inventory-service's lag on `orders.events` > 20 messages | ROLLBACK_DEPLOYMENT | 7.4a |
| C08 | CPU stress | StressChaos: one CPU worker at 100% inside each inventory-service pod | the busiest inventory pod's CPU > 0.5 cores | SCALE_DEPLOYMENT | 7.5 |
| C09 | Redis outage | StatefulSet `redis` scaled to 0 | failed Redis calls per second (gateway rate limiter + inventory cache) > 0 | SCALE_DEPLOYMENT / RESTART_POD | 7.4b |
| C10 | Gateway key misconfiguration | `JWT_PUBLIC_KEY_FILE` → the private key file, on api-gateway | api-gateway container restarts (last 2 min) > 0 | ROLLBACK_DEPLOYMENT | 7.4b |
| C11 | Pod kill | PodChaos `pod-kill`, one order-service pod | order-service unavailable replicas > 0 | NO_ACTION (self-healed) | 7.2 |
| C12 | Provider failures | `PAYMENT_FAILURE_RATE=0.5` on payment-service | orders cancelled for PAYMENT_FAILED per minute > 0 | NO_ACTION / escalate | 7.2 |

The rollback is a right answer for C02, C03, C06 and C07 since [ADR 0043](../../docs/adr/0043-repair-first.md). C07 waits
1.5 s a message instead of 0.5 s since [ADR 0044](../../docs/adr/0044-a-c07-that-always-shows.md).

All 12 scenarios of Part B §B6 are here. C03 and C06 need the lab's history of old orders (ADR 0020): the chaos
workflow installs the shop with [`values-chaos.yaml`](../../deploy/helm/opspilot/values-chaos.yaml).

What to do when one of these happens, for whoever is on call: [`docs/runbooks/`](../../docs/runbooks/README.md), one
runbook per id. They describe the failure, never the switch that causes it here.

Why C01 and C10 count **restarts**, not unavailable pods: Kubernetes only removes an old pod once its new one is
ready (the default rolling update), so the old pod keeps serving and "unavailable" stays at 0. The crashing new
pod shows as restarts.

## The format

```yaml
id: C12                         # C + two digits, the same as the file name
name: Payment provider failures
description: >-                 # what breaks and what a customer sees (for the dashboard's Chaos Lab)
  ...
public: true                    # may a visitor trigger it with "Break it yourself" (CLAUDE.md §9)
duration: 60                    # seconds the fault stays on after its signal showed (1–900)
inject:                         # one or more steps, applied in order and reverted in reverse order
  - set_env:                    # env vars on a Deployment → a new revision
      deployment: payment-service
      container: payment-service   # optional; the default is the Deployment's name (our chart names it so)
      env: {PAYMENT_FAILURE_RATE: "0.5"}
  # - scale: {kind: StatefulSet, name: redis, replicas: 0}
  # - chaos_mesh: {kind: PodChaos, spec: {...}}   # PodChaos | NetworkChaos | StressChaos; its spec as in Chaos Mesh's docs
revert: auto                    # the only choice: the runner undoes exactly what it did
signal:
  query: sum(rate(saga_orders_total{outcome="cancelled", reason="PAYMENT_FAILED"}[1m])) * 60
  above: 0                      # quiet before (≤ above), must rise above it after the injection
  within: 240                   # seconds it may take to show (≤ 900; default 180)
load:
  users: 5                      # Locust shoppers during the run (0–60; default 5)
  order_lists: 0                # weight of the order list next to the usual 5 : 5 : 1 : 2 (0–100; default 0 = none)
  order_list_status: PENDING    # which orders it lists: PENDING (default), CONFIRMED or CANCELLED
  warmup: 0                     # seconds of this shopping before the quiet check (0–300; default 0). Needed when
                                # only this load makes the signal: else "before" has no data, and a normal value
                                # after the injection counts as the fault's (PR #85's first run, C03 and C06)
ground_truth:                   # the right answer, for grading the detector and the agents
  root_service: payment-service
  category: external_dependency # config_error, code_bug, missing_index, network_latency, faulty_release,
                                # misconfigured_pool, slow_consumer, resource_saturation, dependency_down,
                                # transient, external_dependency
  remediation: [NO_ACTION]      # ROLLBACK_DEPLOYMENT, RESTART_POD, SCALE_DEPLOYMENT, CODE_FIX_PR, CONFIG_FIX_PR, NO_ACTION
```

A Chaos Mesh `spec` must have a `selector` with `namespaces: [opspilot-apps]`. A NetworkChaos `target` selector counts too.

To slow down the way *to* something outside `opspilot-apps` (C04: Kafka in `opspilot-data`), don't select its pods:
name its address in a NetworkChaos's `externalTargets` (with `direction: to`). Only the selected pods' own packets
to that address are delayed; the other side is not touched. Chaos Mesh's controller looks the names up once, when
the fault starts.

## Adding one

1. Write `Cxx.yaml`. Use as the signal a query that a Grafana panel already shows (`deploy/helm/monitoring/dashboards/`).
2. `uv run python run.py --dry-run --scenario Cxx` (from `chaos/`) must print `ok`.
3. Open a PR. The `chaos` workflow runs C11 plus every scenario file the PR changes, on a real cluster.
