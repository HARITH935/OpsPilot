# The remediate run after step 9.9: C02, C03 and C07, 2026-12-23 (step 9.9d)

Does an incident end in a tested fix pull request, now that a fault still going on can't be called "transient"
([ADR 0035](../../../docs/adr/0035-still-out-of-normal.md))? The set-up is that of the
[2026-12-21 run](../remediate-2026-12-21/README.md), with C07 added.

- **Run:** [`chaos` 51331581808](https://github.com/HARITH935/OpsPilot/actions/runs/51331581808) (`remediate: true`,
  `remediate_scenarios: C02 C03 C07`), three kind clusters, 2026-12-23 12:24–13:31 UTC, all jobs green.
- **Code:** `main` at `fa27fb0`, from the branch `run/remediate-c02-c03-c07`. Detector `model-v1`. Model
  `gemini-3.5-flash-lite` (free tier), temperature 0, a fixed seed.
- **Quota:** 82 model calls, 1 683 647 tokens. Gemini refused two requests with a 429 (C07, 12:44–12:45 UTC); the client
  retried and got its answer: the agent counted 0 failed calls.
- **Lab:** all three faults showed their signal, C07's too (consumer lag 27, the line is 20).

## The result: 0 of 3, no pull request
| Scenario | The fault | The agent's conclusion | Plan → the stand-in's answer | Fix | Pull request |
|---|---|---|---|---|---|
| C02 | inventory's cache leaks 128 KB a product view | inventory-service, **code_bug** (0.90): **correct** | CODE_FIX_PR → **approved** | written twice, **failed its tests twice** | **none** |
| C03 | the index on orders(status, created_at) dropped | order-service, faulty_release (0.85): right service, wrong category | ROLLBACK_DEPLOYMENT → rejected | no | none |
| C07 | inventory's consumer is slow | inventory-service, code_bug (0.85): right service, wrong category | CODE_FIX_PR → rejected | no | none |

Phase 10's second acceptance item ("C02/C03 passing fix PR opened") is **missed again: 0 of 2**. C07, missed in the first
item on 2026-12-20, did not recover through the agent either. Graded by ADR 0027: 1 of 3 correct.

## What happened
**C02 got further than any run before.** The first look (7.5 min into the fault, right after the first alarm) blamed the network between
order-service and Kafka. Four minutes later inventory-service alarmed too, and the second look found the OOM-kills and
concluded a memory leak. The plan was approved 746 s after the fault. The agent read `LocalProductCache.java`, wrote a
fix in 22 s and tested it in the sandbox. Two attempts, 104 s from approval to the final verdict:
- **The second fix (the incident keeps only the last one's diff) addresses both causes:** the key no longer holds the time, and the
  128 KB buffer is gone. So the cache holds one entry per product. That is read from the diff; it was never run under load.
- **One test failed, the same one both times:**
  `ProductServiceTest.withTheLeakyCacheOnEveryReadStillWorksButLeavesAnEntryBehind`. It pins the bug on purpose: it
  switches the leaky cache on and requires that three reads ask Redis three times and leave three entries. With a
  cache that works, the second read is answered locally. So **a fix that makes this cache work must also change that
  test.** `sandbox-check.sh` uses the same trap (in `LocalProductCacheTest`) as its example of a failing fix.
- **The agent could have passed.** It may edit tests, and it did rewrite `LocalProductCacheTest`, which pinned the bug
  too. The second attempt was told the failing test's name and line, but changed the same two files again.
- **It stopped as designed:** two attempts, no third, no pull request, handed to a human.

**C03.** The graded incident ended as a faulty release, the other story a rollout offers (all three ended "transient" on
2026-12-21). A rollback does not bring back a dropped index, so the stand-in rejected it. A later incident ended
"transient" at 13:19 while the index was still missing (reverted 13:22), and one more after the revert. The alarms were
about the new pod's start-up signals (CPU, memory, GC, restarts), never about the slow order list, so each could read
"back to normal" with the fault still there. **9.9's rule can't help in such a case:** it only asks about signals that alarmed.

**C07.** An alarm 3 minutes before the fault opened the incident, and the agent explained what it saw then: optimistic-lock
errors in inventory-service. The plan was made 54 s before the fault went in, so it can't be about the fault.

## What this run proves, and what it doesn't
- **Not a success of 9.9's rule.** No incident of this run, as saved at its end, has an ongoing signal that would have
  taken "transient" off the list. C02's better diagnosis (resource_saturation on 2026-12-21, code_bug now) came with 9.9's
  code, which also describes a leak's shape, but one sample can't show that it is the cause.
- **New:** the whole chain up to the sandbox's verdict ran from a real incident: alarm, diagnosis, plan, approval, a
  fix the model wrote, its tests with the network closed, a second attempt, a stop. Opening the pull request from an
  incident is still not shown.
- **The source gives C02 away.** `LocalProductCache.java` has comments that name the bugs ("BUG 1 (C02): requestedAt makes
  every key unique"). They are there for people learning from this repository, and the agent read them. So the fix shows the
  plumbing works, not that the model can find such a bug by itself. The diagnosis, made before it read the code, is not
  affected.
- **One run, one sample per scenario.** Not a rate.
- **Not patched and not run again.** Two things would make C02 a fair test: the bug's name out of the comments, and the
  tests that pin a chaos fault kept out of the sandbox's verdict (or marked for the agent). Both change the exam, so
  they need a decision first.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
