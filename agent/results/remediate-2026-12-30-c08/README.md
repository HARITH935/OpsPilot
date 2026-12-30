# C08 a third time, 2026-12-30 (step 10.7d): the autoscaler was first

C08: a CPU-burning process runs inside inventory-service's pods. [The day before](../remediate-2026-12-29-c08-again/README.md) the agent planned the
accepted scale and the test's stand-in for the admin never answered. That was fixed ([ADR 0032](../../../docs/adr/0032-executor-recovery-postmortem.md),
addendum 4), and C08 was run once more. The scenario is unchanged.

- **Run:** [`chaos` 52664558303](https://github.com/HARITH935/OpsPilot/actions/runs/52664558303), one kind cluster, code `4b536df`.
- **Quota:** 12 model calls, 187 104 tokens. Model `gemini-3.5-flash-lite` (free tier).

## The result: approved, and refused by the executor
| Seconds after the fault | |
|---|---|
| 0 | the fault goes in (03:04:49 UTC); inventory-service runs 1 pod |
| 113 | look 1: "transient", no action |
| about 150 | Kubernetes' autoscaler (HPA) has started two more pods: 3, the most it may run |
| 234 | look 2: inventory-service, dependency_down (0.85) → **SCALE_DEPLOYMENT inventory-service** |
| 241 | approved |
| 248 | the executor: "inventory-service runs 3 pods, its autoscaler's most: nothing to add; a human takes over" |

## Did the shop need a repair?
Not by its own targets (SLOs: under 1 % failed requests, p95 latency under 0.3 s). What the agent's looks measured during the fault:

| Run | Minutes into the fault | inventory-service pods | Failed requests | p95 latency, slowest service |
|---|---|---|---|---|
| 2026-12-30 | 3.4 | 3 | 0 % | 0.022 s |
| 2026-12-29, second try | 6.4 | 3 | 0 % | 0.021 s |
| 2026-12-29, second try | 14.4 | 3 | 0 % | 0.011 s |

Product pages took about 14 ms instead of 4. So the accepted repair, more pods, is carried out by Kubernetes itself within about 3 minutes, and OpsPilot
comes second.

## What this shows, and what it doesn't
- **C08 is not repaired by OpsPilot,** in none of its three repair runs (twice on 2026-12-29, once on 2026-12-30), and no later run of the same
  scenario is likely to change that: the plan comes after the autoscaler has reached its most.
- **The executor's refusal is right:** it doesn't go beyond the autoscaler's limit.
- **What could be better:** the incident ends "escalated", as if something were wrong. "The autoscaler has added the pods, and the shop is healthy" would
  be the true ending. Not built.
- **The diagnosis was wrong this time:** "Redis is unreachable", from timeouts in the log. The plan was right without it.
- **The first run of 2026-12-29 has no readings from during the fault:** its looks were used up before it.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
