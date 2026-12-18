# The agent on the 12 chaos scenarios: the second graded run, 2026-12-17 (step 9.7b)

The agent after step 9.7's general fixes ([ADR 0028](../../../docs/adr/0028-a-second-look.md)):
- another look when alarms go on;
- errors and failing traces compared with the 15 minutes before;
- a reviewer that must name the strongest alternative, and one probe per look;
- categories that don't overlap.

It is graded by the same rules as run 1 ([ADR 0027](../../../docs/adr/0027-grading-the-agent.md)), on the same 12
scenarios. **Run 1 ([chaos-2026-12-16](../chaos-2026-12-16/README.md)) is the baseline.** These fixes were designed
after seeing run 1's answers, so this run is weaker proof than the first (ADR 0028, consequences).

- **Run:** [`chaos` 50031850023](https://github.com/HARITH935/OpsPilot/actions/runs/50031850023) (`grade: true`,
  four kind clusters in parallel, 3 scenarios each).
  - C04–C12: 10:29–12:00 UTC.
  - C01–C03: attempt 2, 12:06–14:55 UTC. Attempt 1's cluster setup got `403 Forbidden` downloading the
    metrics-server chart from GitHub; the same file downloaded fine later. Its two near-empty artifacts were deleted
    so the re-run's uploads could take their names.
  - Every job of attempt 2 was green, the grading included.
- **Code:** branch `feat/9.7-agent-second-look` at `2e8cad7`. Model `gemini-3.5-flash-lite` (free tier), temperature 0,
  a fixed seed. The lab's switches are hidden from the agent's tools.
- **Lab:** 720 s of shopping before each fault, each fault held ≥ 420 s once its signal showed; all 12 scenarios
  passed.

## The result, beside run 1
| | Run 1 (2026-12-16) | **Run 2 (this)** |
|---|---|---|
| **Correct** (diagnosed, the ground truth's service **and** category, every cited id in the evidence) | 2 of 12 (C05, C10) | **3 of 12 (C01, C09, C10)**; target ≥ 8: **missed** |
| The detector alerted | 11 of 12 | 12 of 12 |
| The right root service (conclusion or best guess) | 7 of 12 | 10 of 12 |
| Diagnosed / escalated | 10 / 1 | 8 / 4 (best guess right in 2) |
| Graded incidents opened by an alarm before the fault | 4 | 5 (C04, C06, C07, C08, C09) |
| Cited evidence ids found in the evidence | 115 of 115 | 100 of 100 |
| Fault → a correct conclusion, median | 361.2 s (2 answers) | 101.9 s (3 answers) |
| Every incident of the run | 18, 48 model calls, 660 157 tokens, 0 probes | 16, 117 model calls, 1 660 638 tokens, 32 probes |
| Reviews Gemini couldn't answer (503) | 4 | 0 (no model call failed) |
| Questions the incident's token budget refused | 0 | 6 (C02 ×3, C05, C06, C07) |

The per-scenario table is in [grades/agent-grades.md](grades/agent-grades.md), also on the run's summary page; the
numbers are in [grades/agent-grades.json](grades/agent-grades.json).

The detector's third sample is in [grades/grades.md](grades/grades.md). It detected **12 of 12** (C08 too, for the
first time), with a median of 68.7 s.

## What the table does not say (looked at after grading; the grades are left as graded)
1. **The token budget took two right answers.**
   - C05 and C06 reached the right service and category at 0.90 and 0.80.
   - A later look's last review would then have passed the incident's 200 000-token budget (set in 9.4). The review
     was skipped: "not verified: the incident's token budget: 202600 used + ~24060 > 200000".
   - A skipped review counts as a failed one, so each incident escalated at 0.69 with the right best guess.
   - C02 stopped the same way, with a wrong guess (Redis down instead of a memory leak).
   - Cause: 9.7 made a look cost at least 4 model questions, and an incident up to 3 looks. ADR 0028 foresaw more
     calls, but the budget was never raised.
   - The budget refused 6 questions in all: C02 3, C05 1, C06 1, and one probe in C07.
   - Under the rules these three stay escalated, so not correct.
2. **The reviewer now doubts, a little.**
   - Out of 62 reviews, 3 ended "refuted" or "unsure"; in run 1, 0 of 22 did.
   - C11's reviewer refuted "api-gateway config_error", which was C10's change, reverted minutes earlier. Then
     nothing was left to test and the incident escalated. A pod kill of order-service never became a candidate:
     the dependency analysis saw only api-gateway failing.
   - Every look probed (32 probes in 16 incidents; run 1 had none).
3. **Gemini's busy answers are gone.** Run 1 had 5 calls answered 503, 4 of them reviews. This run had none: the
   longer retries rode them out, or the free tier was quieter that day. This one run can't tell which.
4. **The categories moved, not always to the right one.**
   - C01 is now `config_error`: right (in run 1, `faulty_release`).
   - C12 is now `config_error` too: the confound ADR 0028 predicted, because the simulated provider's failure rate is
     a visible setting. The C12 fault's second incident (opened at its revert) did say `external_dependency`.
   - C03 (a dropped index) was filed `faulty_release`: the migration came with a new revision.
5. **False alarms before the fault are still the biggest loss.**
   - In 5 of 12 scenarios, the detector alarmed in the last minutes of the warm-up, and the fault's alerts then joined
     that incident within the 5-minute rule.
   - C04, C07 and C08 kept explaining warm-up noise: startup probes during the first rollout, inventory-service's
     optimistic-lock retries, "transient".
   - 9.7 didn't target this; the incident window is triage's rule (9.1).
6. **Building faults.** C02 (a memory leak) got 3 looks this time, but its last review was cut by the budget (item 1).
   C04 (latency) still read as transient, inside an incident a false alarm had opened.
7. **What failed safely:**
   - Nothing unreviewed became a diagnosis.
   - Every cited id was real (100 of 100).
   - No evidence item reveals a scenario's switch. **But the word "chaos" reached 4 incidents** (C04, C07, both of
     C10's): 8 evidence items from GitHub's `recent_commits`. They carry the title of #120 ("grading the agent on
     the chaos scenarios, … the lab's switches hidden"), which was squash-merged to main at 10:29:29, the second the
     run started. It tells the agent that a chaos lab exists, not which fault or where. The hiding covers the lab's
     own lines (settings, log lines, events), not the project's commit titles. Run 1 had none: #120 wasn't on main
     yet.
   - The most steps one incident used was 46: three looks of at most 25 each.
   - The cost: 117 calls and 1.66 M tokens for the run, 2.5× run 1's tokens. No question was refused for the day's
     budget, and no call failed.

## Folders
As in run 1:
- `C01-C03/` … `C10-C12/`: each cluster's `chaos-results` artifact (the runner's `Cxx.json`, `detector/`, `agent/`,
  `agent-grades/`).
- `grades/`: the grade job's artifact.

The logs stay out of Git (`.gitignore`). To grade them again:
```bash
cd agent
uv run python grade.py --run results/chaos-2026-12-17/C01-C03 --run results/chaos-2026-12-17/C04-C06 \
  --run results/chaos-2026-12-17/C07-C09 --run results/chaos-2026-12-17/C10-C12 --out /tmp/grades
```
The output is identical to CI's table, except the cluster column (the artifact folders were called
`chaos-results-C01-C03`, …).

Scanned before committing: no e-mail address, no key or token.
