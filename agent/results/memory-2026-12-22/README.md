# 11.3 — the agent with and without incident memory (2026-12-22)

Two graded `chaos` runs on the same commit (`9d639be`, PR #146), one switch apart (`MEMORY_ENABLED`): 4 kind clusters × 3 scenarios,
Gemini on, Langfuse on. Each cluster starts with an empty memory (a fresh database); with memory on it fills as the cluster's
scenarios run. **One run each. Nothing was tuned between them or after.**

| | with memory | without memory |
|---|---|---|
| Run | [51033116582](https://github.com/HARITH935/OpsPilot/actions/runs/51033116582) | [51033212265](https://github.com/HARITH935/OpsPilot/actions/runs/51033212265) |
| Agent correct (root service + category) | **3 of 12** (C01, C05, C10) | **3 of 12** (C01, C05, C10) |
| Right root service (any category) | 10 of 12 | 9 of 12 |
| Detector alerted on | 12 | 11 (C08 never alarmed) |
| Median fault → conclusion, the correct ones | 164.6 s | 193.3 s |
| Incidents (3 false alarms in each) | 21 | 18 |
| Model calls / tokens | 162 / 2,483,431 | 132 / 1,811,163 |
| Tokens per incident | ~118 k | ~101 k |
| `recall_memory` / `store_memory` steps | 41 / 26 | 0 / 0 |

The 0 / 0 in the last row is the proof that the switch worked. With memory on, 27 of the 41 recalls found at least one earlier
incident (never the incident's own record: `memory.py` leaves it out).

## Per scenario

| | Truth | With memory | Without memory | s with | s without | tokens with | tokens without |
|---|---|---|---|---|---|---|---|
| C01 | payment-service, config_error | payment-service, config_error ✓ | payment-service, config_error ✓ | 128.0 | 134.7 | 48712 | 50269 |
| C02 | inventory-service, code_bug | inventory-service, resource_saturation ✗ | inventory-service, resource_saturation ✗ | 536.0 | 381.5 | 183179 | 113912 |
| C03 | order-service, missing_index | order-service, transient ✗ | order-service, faulty_release ✗ | 87.0 | 545.8 | 52729 | 212593 |
| C04 | payment-service, network_latency | payment-service, transient ✗ | order-service, transient ✗ | 299.7 | 164.9 | 198135 | 75026 |
| C05 | order-service, faulty_release | order-service, faulty_release ✓ | order-service, faulty_release ✓ | 666.4 | 661.7 | 236952 | 231179 |
| C06 | order-service, misconfigured_pool | order-service, transient ✗ | order-service, transient ✗ | 100.4 | 220.6 | 195071 | 163461 |
| C07 | inventory-service, slow_consumer | inventory-service, transient ✗ | inventory-service, code_bug ✗ | 122.1 | 246.1 | 120533 | 193773 |
| C08 | inventory-service, resource_saturation | inventory-service, transient ✗ | no alert | 96.2 | - | 118258 | - |
| C09 | redis, dependency_down | inventory-service, transient ✗ | redis, transient ✗ | 71.6 | 78.1 | 120486 | 109250 |
| C10 | api-gateway, config_error | api-gateway, config_error ✓ | api-gateway, config_error ✓ | 164.6 | 193.3 | 50301 | 115120 |
| C11 | order-service, transient | escalated | api-gateway, config_error ✗ | 103.5 | 82.0 | 62794 | 48056 |
| C12 | payment-service, external_dependency | payment-service, config_error ✗ | payment-service, config_error ✗ | 141.1 | 198.6 | 107385 | 143585 |

(The seconds of a wrong answer only say when the agent stopped, not that it was faster.) The full tables of each run:
[with](with-memory-agent-grades.md), [without](without-memory-agent-grades.md).

## What this says

- **Memory did not make the agent more correct: 3 of 12 both ways, the same three scenarios.** The earlier graded runs without
  memory scored 2, 3 and 3 of 12, so a difference of one scenario is the size of the run-to-run noise.
- **Not measurably faster.** The three correct scenarios took 128 / 666 / 165 s with memory and 135 / 662 / 193 s without: the same
  within a run's variation. The wrong ones swing both ways (C03 87 s vs 546 s, C04 300 s vs 165 s).
- **It costs tokens:** ~18 % more per incident (118 k vs 101 k), 37 % more in all (21 incidents against 18). The extra evidence is
  probably the cause (the model reads the evidence several times in a look); not isolated here.
- **Right root service 10 vs 9 is not a finding:** C08 had no alert without memory (the detector does not use memory), and C09 went
  the other way (with memory: inventory-service, without: redis, which is right).
- **A wrong answer can be remembered.** Many incidents were stored as "transient" and recalled by later ones. This run cannot say
  whether that hurt; it is a risk to watch, not a result.

## Why this run could not show a repeat-incident speed-up

The acceptance item is "repeat incidents are diagnosed measurably faster". In this lab each scenario runs once per cluster, in a
fresh memory, so a true repeat (the same fault again) happens only when a scenario's incident splits in two (C01, C02, C03, C07,
C10, C12) or a false alarm recurs. That is too few and too uncontrolled to measure a speed-up either way. A fair test needs the
same scenario several times in one cluster: Phase 13's "every scenario × 5 runs" and its memory ablation. **Acceptance item not
met by this evidence; reported, not tuned.**

Confounds: one run each; Gemini answers vary between identical runs; memory fills as scenarios run (the first incident in a
cluster sees none); the offline retrieval test ([../memory-2026-12-21](../memory-2026-12-21/README.md)) found the right runbook
first in 32 % and in the top three in 47 % of 34 queries, so recall is background, not an oracle.
