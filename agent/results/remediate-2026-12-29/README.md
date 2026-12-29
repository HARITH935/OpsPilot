# The first remediate run after "repair first": C07 and C09, 2026-12-29 (step 10.7)

Do the two rules of [ADR 0043](../../../docs/adr/0043-repair-first.md) repair a fault on a real cluster with the model on?
Reported apart from Phase 10's results: the rules and the accepted answers are different ones.

- **Run:** [`chaos` 52436018734](https://github.com/HARITH935/OpsPilot/actions/runs/52436018734) (`remediate: true`,
  `remediate_scenarios: C07 C09`), two kind clusters, 02:49–03:30 UTC. C09's job green, **C07's red**.
- **Code:** `main` at `3a12357`. Model `gemini-3.5-flash-lite` (free tier).
- **Quota:** 26 model calls, 496 300 tokens (C07 257 096, C09 239 204). No call failed.
- **Who approves:** a script, logged in as the demo admin. It says yes only to an accepted remediation on the right service.

## The result: 1 of 2
| Scenario | The fault | The agent's conclusion | Plan → the stand-in's answer | Recovered |
|---|---|---|---|---|
| C09 | Redis scaled to 0 | inventory-service, dependency_down (0.90): "Redis is down"; right kind, wrong service | SCALE_DEPLOYMENT redis → **approved** | **yes**, while the fault was still in |
| C07 | inventory's consumer waits 500 ms a message | inventory-service, code_bug (0.90): right service, wrong kind | ROLLBACK_DEPLOYMENT inventory-service → **never answered** | no verdict |

## C09: repaired
| UTC | |
|---|---|
| 03:18:39 | Redis scaled to 0 |
| 03:20:37 | the plan: "redis ran before the trouble and is now scaled to 0: bring it back" |
| 03:20:50 | approved |
| 03:21:03 | the executor: "scaled redis from 0 to 1 replicas" |
| 03:22:20 | failed Redis calls: 0 a second (10 before) |
| 03:24:19 | "recovered: healthy for 3 min" |
| 03:24:20 | only now the lab takes its fault out |

**The rule made the difference.** The model named inventory-service, which calls Redis, as it had on 2026-12-25 and
2026-12-28. The plan before ADR 0043 took its target from there: scale inventory-service, which the stand-in would have
rejected. The shop itself kept selling all the time (it can do without Redis), so what recovered is Redis and the errors of
those who call it.

## C07: missed
| UTC | |
|---|---|
| 03:08:47 | a false alarm opens the incident, 8 min before the fault |
| 03:16:13 | second look: code_bug → CODE_FIX_PR |
| 03:17:08 | the fault goes in (a new revision of inventory-service) |
| 03:21:08 | third look: code_bug again → **ROLLBACK_DEPLOYMENT** |
| 03:22:08 | the runner gives up: the lag never passed 20 messages in 5 min (16 at most) |

The stand-in answers plans only once the fault shows, so the rollback was never carried out. The fault was too weak:
inventory had 2 pods when it went in and got a third, and three readers keep up at 500 ms a message. It has been made
stronger since ([ADR 0044](../../../docs/adr/0044-a-c07-that-always-shows.md)); this result stays a miss.

## What this run shows, and what it doesn't
- **Shown:** an incident that ends in a repaired Redis, with the wrong service in the diagnosis. One run.
- **Shown:** the rollback rule fires on a cluster. The same diagnosis led to a code fix before the new revision and to a
  rollback after it. **Not shown:** that this rollback brings the shop back.
- **The reason given for C07 was wrong.** The agent blamed failed database updates (optimistic locking) it had seen
  before the fault, not the slow reading. The rollback would have been right for the wrong reason.
- **As a diagnosis both are wrong** (0 of 2 by the rules of ADR 0027: service and kind must both be right).
- **Four early or false alarms.** Two opened the graded incidents before their fault (C07 8 min, C09 67 s), two made
  incidents of their own on C09's cluster. None of them led to a change in the shop.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
