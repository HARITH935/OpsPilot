# The agent on the chaos scenarios: the sixth graded run, 2026-12-25 (step 9.10c)

The agent after step 9.10 ([ADR 0039](../../../docs/adr/0039-now-against-before.md)): every metric against before the
trouble, every rollout dated against the alarm, the first look 3 minutes after the first alarm. Graded by the same rules
as runs 1–5 ([ADR 0027](../../../docs/adr/0027-grading-the-agent.md)).

**4 correct of the 9 scenarios that ran; 3 were never tested. The target (8 of 12) is missed:** all three missing ones
right would have made 7.

- **Run:** [`chaos` 51757429024](https://github.com/HARITH935/OpsPilot/actions/runs/51757429024) (`grade: true`,
  `llm: true`), faults 09:10–10:02 UTC. One run, approved by Harith on 2026-12-24.
- **Code:** main at `40256a3`, from the branch `run/graded-9.10c`. Detector `model-v2` (runs 1–5: `model-v1`).
- **C04, C05 and C06 are not graded.** Their cluster failed 3 minutes in, while the Kafka operator was being installed
  ("kafkanodepools.kafka.strimzi.io not ready ... context deadline exceeded"), before any fault or model call. The
  workflow's own grade job needs all four clusters and failed too, so the grades here are each cluster's own.
- **Model:** `gemini-3.5-flash-lite` (free tier). 102 calls, all answered in the end. The log shows one 429 and 22
  "503 Service Unavailable", each retried by the client.
- **Lab and detector:** all 9 faults showed their signal, and the detector alarmed on all 9.

## The result
| Scenario | The fault | The agent's answer | |
|---|---|---|---|
| C01 | payment-service, config_error | payment-service, config_error (0.90) | ✓ |
| C02 | inventory-service, code_bug | inventory-service, resource_saturation (0.85) | ✗ category |
| C03 | order-service, missing_index | order-service, transient (0.85) | ✗ category |
| C04–C06 | | | not run |
| C07 | inventory-service, slow_consumer | inventory-service, dependency_down (0.85) | ✗ category |
| C08 | inventory-service, resource_saturation | inventory-service, resource_saturation (0.85) | ✓ |
| C09 | redis, dependency_down | inventory-service, dependency_down (0.90) | ✗ service |
| C10 | api-gateway, config_error | api-gateway, config_error (0.90) | ✓ |
| C11 | order-service, transient | inventory-service, transient (0.85) | ✗ service |
| C12 | payment-service, external_dependency | payment-service, external_dependency (0.85) | ✓ |

| | Run 1 | Run 2 | Run 3 | Run 4 (quota) | Run 5 | **Run 6 (this)** |
|---|---|---|---|---|---|---|
| **Correct** | 2 of 12 | 3 of 12 | 3 of 12 | 2 (not valid) | 3 of 12 | **4 of 9** |
| The right root service | 7 | 10 | 7 | 4 | 9 | 7 of 9 |
| Diagnosed / escalated | 10 / 1 | 8 / 4 | 9 / 2 | 3 / 8 | 10 / 2 | 9 / 0 |
| Cited evidence ids found | 115 of 115 | 100 of 100 | 107 of 107 | 85 of 85 | 144 of 144 | 127 of 127 |

C08 and C12 are right for the first time. C05, right in runs 3 and 5, was not tested.

## Why each wrong answer was wrong (looked at after grading; the grades are left as graded)
1. **C09: our bug. The right answer could not be given.** The agent wrote "Redis is down, causing inventory-service and
   api-gateway to fail", with "pods ready: redis DOWN to 0 (before 1)" in view. But `root_service` may only be a name
   from a list that code builds (`known_services()` in `app/reasoning.py`), and Redis enters it through the pods that
   exist. Scaled to 0 it has none, so "redis" was not on the list. It was on the list in
   runs 1 and 2, where the agent did answer "redis".
2. **C07: it never looked during the fault.** False alarms opened the incident 8 minutes before it. Both looks (09:06:30
   and 09:10:30) came before the fault (09:11:56). The third look is kept for alarms at least 5 minutes after the second,
   and the incident's last alarm came 90 s after it.
3. **C03: the facts were in view, the model did not use them.** Rows read per second 101 → 491 432 and the list of orders
   1.77 → 56.3 ms led "what changed most". The answer cites neither and says "transient startup disruption".
4. **C02: partly in view.** Two looks caught a pod just started or just killed (memory 654 and 499 MB, before 588 MB)
   and said "transient". The third came 61 s after the fault was reverted, saw memory at 1003 MB and a Redis warning,
   and blamed Redis failures. The reviewer named the memory leak as the alternative at the second look.
5. **C11: the fact was in view, the model did not use it.** "order-service: started WITHOUT a rollout (every pod; an old
   pod was replaced), 2 min before the alarm" is exactly what happened. The model blamed inventory-service, whose false
   alarm 42 s before the fault had opened the incident.

So of five misses, one was impossible to get right, one is about when the agent looks, two are facts the model did not
use, and one (C02) is some of both.

## How to read this
- **The best share so far, 4 of 9, is not proof of a better agent.** One run, three scenarios missing, a new detector.
- **The fixes of 9.10 were chosen after seeing these 12 scenarios,** so the score says less about new faults.
- **Phase 9 stays open** (Harith's decision of 2026-12-23).

## Folders
`C01-C03/`, `C07-C09/` and `C10-C12/` are each cluster's `chaos-results` artifact, without the logs.
