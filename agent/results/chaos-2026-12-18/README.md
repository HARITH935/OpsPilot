# The agent on the 12 chaos scenarios: the third graded run, 2026-12-18 (step 9.8b)

The agent after step 9.8's general fixes ([ADR 0030](../../../docs/adr/0030-an-alarm-after-healed.md)):
- the token budget per look (200 000), not per incident;
- an alarm after a "transient" conclusion starts a look;
- no look within 60 s of the last one (the alarms wait for the next); withdrawn after this run (ADR 0030 addendum 2).

Graded by the same rules as runs 1 and 2 ([ADR 0027](../../../docs/adr/0027-grading-the-agent.md)), on the same 12
scenarios. Run 1 ([chaos-2026-12-16](../chaos-2026-12-16/README.md)) is the baseline; run 2 is
[chaos-2026-12-17](../chaos-2026-12-17/README.md). These fixes were designed after seeing run 2's answers.

- **Run:** [`chaos` 50260201359](https://github.com/HARITH935/OpsPilot/actions/runs/50260201359) (`grade: true`, four
  kind clusters in parallel, 3 scenarios each), faults 09:10–10:09 UTC; every job green, no re-run.
- **Code:** branch `feat/9.8-alarm-after-healed` at `4412a64`. Model `gemini-3.5-flash-lite` (free tier), temperature
  0, a fixed seed. The lab's switches are hidden from the agent's tools.
- **Lab:** 720 s of shopping before each fault, each held ≥ 420 s once its signal showed; all 12 scenarios passed.

## The result, beside runs 1 and 2
| | Run 1 | Run 2 | **Run 3 (this)** |
|---|---|---|---|
| **Correct** (diagnosed, the right service **and** category, every cited id real) | 2 (C05, C10) | 3 (C01, C09, C10) | **3 (C01, C05, C10)**; target ≥ 8: **missed** |
| The detector alerted | 11 of 12 | 12 of 12 | 11 of 12 (C08 not) |
| The right root service (conclusion or best guess) | 7 | 10 | 7 |
| Diagnosed / escalated | 10 / 1 | 8 / 4 | 9 / 2 |
| Graded incidents opened by an alarm before the fault | 4 | 5 | 2 (C07, C09) |
| Cited evidence ids found in the evidence | 115 of 115 | 100 of 100 | 107 of 107 |
| Fault → a correct conclusion, median | 361.2 s | 101.9 s | 486.3 s |
| Every incident | 18, 48 calls, 660 157 tokens, 0 probes | 16, 117 calls, 1 660 638 tokens, 32 probes | 18, 137 calls, 2 025 375 tokens, 37 probes |
| Model calls that failed / refused for the budget | 5 / 0 | 0 / 6 | 0 / 0 |

Only C10 was correct in all three runs; C01 and C05 in two; C09 in one. The per-scenario table is in
[grades/agent-grades.md](grades/agent-grades.md); the detector's fourth sample in [grades/grades.md](grades/grades.md)
(11 of 12, median 79.5 s).

## What 9.8 did (looked at after grading; the grades are left as graded)
1. **The budget per look worked.** No question was refused (run 2: 6). Four incidents used more than the old
   200 000-token incident limit; two of them are correct (C01 235 856 tokens, C05 209 181).
2. **The alarm after "transient" fired once**, in C04: look 1 said "order-service, transient", an alarm came, look 2
   said the same, and look 3 (payment-service alarmed) said "payment-service, transient". The right service, but each
   look read the same startup probe failures of the first rollout as the cause. The rule worked; the reading didn't
   change.
3. **The 60 s wait cost C03 its root service.** order-service alarmed in the same detector poll as inventory-service;
   the first look took inventory-service, and order-service's alarm (and api-gateway's, 30 s later) fell inside the
   minute. No alert came after, so order-service was never looked at, and the incident ended "inventory-service,
   transient". ADR 0030 named this risk. In all, 5 incidents ended with an alarmed service no look saw (the replay of
   run 2's alerts had predicted 2); in C05 and C10 the answer was right anyway.
4. **"transient" is now the most common wrong answer:** C02, C03, C04 and C09 were diagnosed transient, and C06's
   best guess was transient (0.35). A fault that builds (a leak, a missing index) still looks healed at the first look.
5. **False alarms before the fault opened 2 graded incidents** (run 2: 5). 9.8 didn't change the detector or triage's
   join rule, so this is the detector's own variation, not a fix.
6. **What failed safely:** nothing unreviewed became a diagnosis, every cited id was real, no evidence names the lab,
   no model call failed.

## What three runs say
2, 3, 3 of 12. Each round of fixes moved single scenarios (C01 in run 2, C05 back in run 3), and the run-to-run
variation is about as large (C09 right, then wrong; C05 right, escalated, right). The plumbing now works as designed:
looks, probes, budgets, citations. What stays below target is the model's judgement on the first evidence it sees,
above all reading a building fault as healed.

## Folders
As in runs 1 and 2: `C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact; `grades/` is the grade job's.
The logs stay out of Git. To grade them again:
```bash
cd agent
uv run python grade.py --run results/chaos-2026-12-18/C01-C03 --run results/chaos-2026-12-18/C04-C06 \
  --run results/chaos-2026-12-18/C07-C09 --run results/chaos-2026-12-18/C10-C12 --out /tmp/grades
```
The output is identical to CI's table, except the cluster column. Scanned before committing: no e-mail address, no
key or token.
