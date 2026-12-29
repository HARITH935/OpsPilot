# ADR 0036 — Phase 13: how the benchmark is made, and what it will and will not say

- **Status:** Accepted (Harith, 2026-12-22/23: "go" to the plan: 5 runs per setting spread over days, the repeat-incident
  test as a later extra batch, the dashboard Evals page left to his own Phase 12 window). The real runs
  needed a separate go for each batch, because they spend Gemini quota; ten were approved on 2026-12-28 (addendum 2).
- **Date:** 2026-12-23
- **Builds on:** [ADR 0023](0023-grading-the-detector.md) (the detector's grades, the three static SLO rules),
  [ADR 0027](0027-grading-the-agent.md) (the agent's grades), [ADR 0034](0034-incident-memory-and-rag.md) addendum 2 (the
  memory comparison and why it could not show a repeat speed-up)
- **Changes:** nothing in Part B; it fills Part B §B7 (`evals/`)

## Context
Phase 13 is "hard numbers for the resume". The numbers already exist in pieces: each graded `chaos` run writes the
detector's grades (ML against the static rules) and the agent's grades. What is missing is repetition (one run says
little: the agent scored 2, 3, 3 and 3 of 12 on earlier runs of changing code), a way to put runs together, and honest
statements about what the numbers can and cannot support. The rest of this ADR fixes those **before** any benchmark run,
so the results cannot shape the rules.

## Decisions
1. **No new injector.** B7's loop (inject → wait for the incident → collect → revert) is what the `chaos` workflow does
   already. A benchmark run is one dispatch of it with `grade=true`. `evals/run_all.py` plans, dispatches (only with
   `--go`, never while another dispatched run goes, one at a time), collects finished runs and writes the report.
2. **One frozen commit.** All benchmark runs use the same commit of `main`, recorded in each run's `meta.json`. The report
   warns when a setting's runs span more than one commit. No code change between benchmark runs: if something must be
   fixed, the benchmark starts again.
3. **N = 5 graded runs per setting**, the settings being memory on and memory off (12 scenarios each, so 60 answers per
   setting). Estimated cost from the two 11.3 runs: about 2.15 M Gemini tokens and 1.5 h per run, so about 21 M tokens and 15 h
   of CI for ten runs. The free tier gave out after about 4.3 M tokens in a day, so the runs are **spread over days, one
   batch at a time, each with Harith's go**. If the quota or the patience runs out, we stop and **report the smaller N**
   (the report prints each setting's run count), we do not pad.
4. **Definitions** (fixed here, used by `opspilot_evals/metrics.py`):
   - *Correct* (top-1) = the grader's `correct` (ADR 0027): the diagnosed root service **and** category equal the
     scenario's, every cited id real.
   - *Top-3* = correct, or the truth is among the first three hypotheses the agent still held after its review. After the
     review the agent usually holds one, so top-3 will sit close to top-1; the report says what it is, not more.
   - *Detected* = the alarm fell inside the fault's window (ADR 0023), for the ML detector and for the static rules, graded on
     the same runs. Time to detect = fault → first alarm, median over the detected ones.
   - *Time to diagnose* = fault → conclusion, median over the correct answers (a wrong answer's time says nothing).
   - *Grounding* = cited ids that are real evidence, of all cited.
   - *Tokens per incident*, and a **cost only when a price is given** (`--price-per-mtok`); the free tier is "nothing paid",
     no number is invented.
5. **Statistics:** for every rate the count (k of n) and a 95 % Wilson interval; the per-run count with mean and standard
   deviation; and whether the targets (agent ≥ 8 of 12, detector ≥ 10 of 12) are met **per run** (a mean can hide a bad
   run). The memory ablation says "the intervals overlap: these runs cannot tell the two settings apart" or "do not
   overlap"; **no p-value**: 5 runs of 12 answers from one model that varies run to run cannot carry one. Answers within a
   run are not independent (one cluster, one memory), so the intervals are, if anything, optimistic: the report says so.
6. **The 429 rule** (written before the first run, because the free quota will run out mid-benchmark): a run in which the
   model made no call (a Gemini 429, the kill switch) says nothing about the agent. It is **kept**, listed as a warning,
   counted for the detector, **left out of the agent's numbers**, and its setting needs another run to reach N. It is never
   dropped silently, and a run that did call the model but got some 429s is kept as it is (that is the agent on a free tier).
7. **No tuning while measuring.** The benchmark measures the system as it is at the frozen commit. Its misses are
   reported, as in Phases 8 to 11.
8. **Pilot data is labelled and kept apart.** 11.3's two runs (on `f8c0564`, before the probe-check fix) are stored as
   `kind: pilot`: they test the code and are shown for the record, never mixed into the benchmark's numbers.

## What is not measured here, said now
- **False-positive rate over 24 h of normal traffic** is Phase 8's measurement (ADR 0021 addendum 5: 5.14 % average, 8.59 %
  on a fourth day: missed). A graded run only shows how many alarms came *before* the fault was injected; the report
  prints that count and does not call it an FPR.
- **Remediation correctness and end-to-end MTTR** come from the separate `remediate` workflow (about an hour per scenario,
  a different harness). They are a later, optional batch with its own go; until then RESULTS.md says they are not measured.
- **The repeat-incident speed-up** (the item 11.3 could not show): the runner accepts a repeated scenario id, but each
  result is stored under the id (`C01.json`), so a repeat overwrites its first answer, and the graders key on the id.
  Measuring repeats needs changes to `chaos/run.py` and the graders: a separate, later PR, only if Harith wants it.
- **The dashboard Evals page** (12.8b) reads this phase's JSON; it is built in Phase 12's window, not here.

## Alternatives rejected
| Alternative | Why not |
|---|---|
| A new Python injector in `evals/` | The workflow already does inject → collect → revert; a second one would drift from it |
| More than 5 runs, or a p-value | Quota and CI time; and a p-value would claim a certainty the data cannot carry |
| Pooling the 11.3 runs and earlier graded runs into the benchmark | Different commits: the numbers would describe no one system |
| Dropping a run that did badly | That is choosing the result; only the 429 rule (no model call at all) excludes a run, and loudly |
| Dispatching runs unattended in a loop | Each batch spends quota; Harith approves each |

## Consequences
- Phase 13 can close with the targets missed, as 8 to 11 did, if that is what the numbers say: the acceptance is "results
  table published; headline numbers meet or are honestly reported against targets".
- RESULTS.md and `results/<date>.json` are generated by one command from the stored runs; the same data is the JSON beside it.

## Addendum 1 (2026-12-23): the first benchmark run changed two rules, and this is the record of why
**Said first: these changes were made after seeing the first run, because of it.** Everything else in this ADR stands.

Batch 1 (run 51344678868, memory on, the frozen commit `fb319aa` as branch `bench/13-frozen`) showed two things the
design had not planned for:
1. **The free quota ran out inside the run.** It started after two other graded runs the same day. In 6 of its 17
   incidents Gemini answered 429, and 5 of them ended "escalated to a human" with no answer (97 model calls against 162 and
   132 in the two 11.3 runs). Decision 6 above said such a run "is kept as it is (that is the agent on a free tier)". That
   rule would have made the benchmark measure the quota, not the agent. **Amended:** a benchmark run in which any incident got
   a 429 is *degraded*: stored, shown in its own section with a warning, **left out of the headline numbers**, and its setting
   needs another run (ideally on a day with fresh quota; the free tier's day resets at midnight Pacific time, 08:00 UTC, as far
   as I know). It is never dropped silently.
2. **A lab check failed in one cluster** (C07: the injected fault never showed in Prometheus, "signal never above 20.0 within
   300 s"). That fails the cluster's step and so the whole run, but the grading job still ran and wrote `lab_passed: false`
   for C07 (and still graded it). **Amended:** a scenario whose lab check failed is not an agent or detector test, so it is
   **not counted** (its row stays in the table with "no data", so it does not vanish), and `collect` accepts a finished run
   whose grading ran, not only a green one (the run's conclusion is stored in `meta.json`).

What did not change: the commit stays frozen, the definitions, the intervals, N = 5, no tuning, no p-value. The run itself is
kept as data: 3 of 11 correct (the same three scenarios as the 11.3 runs: C01, C05, C10), the ML detector 11 of 11 against
the static rules' 2 of 11, 117 of 117 citations real, 1.86 M tokens. It says little about the agent because of the 429s.

## Addendum 2 (2026-12-28): the benchmark starts again on the final version, ten runs approved
**Written and pushed before the first of these runs.** Everything above stands unless it is changed here.

1. **Ten runs are approved together** (Harith, 2026-12-28: "All 10"): five with memory, five without. **At most ten are
   started.** A run cut short by the free quota is one of the ten, so its setting can end with fewer than five clean
   runs; the report then says how many there were. More than ten needs a new yes.
2. **The frozen commit is now `aeda4f6`** (`main` of 2026-12-26). Since `fb319aa` the detector (8.7's `model-v2`) and the
   agent (9.9, 9.10) changed, and decision 2 says what follows from that: the benchmark starts again. The commit has two
   branches, `bench/final-memory-on` and `bench/final-memory-off`, because GitHub doesn't say which inputs a run was
   started with; the branch's name does.
3. **The two runs of `fb319aa` stay as data, apart from the headline** (new kind `earlier`): one clean run without memory
   (51596629233: 3 of 12) and the one the quota cut short (51344678868). They describe an older version of the agent.
4. **One run per Gemini day** (it starts at midnight in California: 08:00 UTC in winter), because a run needs up to 3.2 M of
   the about 4.3 M free tokens. `.github/workflows/benchmark.yml` starts it every morning with `run_all.py next --go`,
   which takes the setting with fewer clean runs and stops at ten. This replaces the last row of the table above
   ("Dispatching runs unattended in a loop"): the ten were approved as one batch, and the limit is in the code.
   *Since 2026-12-29:* no run starts on a day on which a test with the model on was started by hand (from a `run/...` branch).
   What is left of the quota may be too little, and a run cut short is one of the ten. The benchmark ends a day later for each.
5. **What to expect, said now:** the agent has changed little since its last graded run (4 correct of the 9 scenarios that
   ran), so it will probably miss its target of 8 of 12 again. Nothing is tuned between the runs.
