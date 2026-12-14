# ADR 0023 — Grading the detector on the chaos scenarios: a warm-up, a longer hold, four clusters, one table

- **Status:** Accepted (Harith, 2026-12-14: "Warm-up, 4 parallel clusters"; "At least 7 min" for the hold)
- **Date:** 2026-12-14
- **Builds on:** [ADR 0018](0018-phase7-foundations.md) (the chaos lab), [ADR 0021](0021-phase8-foundations.md)
  decision 9 and addendum 7 (the detector in the `chaos` workflow)

## Context
Step 8.5 measures the anomaly detector the way Part B §B4 asks: which of the 12 scenarios it detects, how fast, and how
that compares with the three SLO alert rules (`deploy/helm/monitoring/rules/slo.rules.yaml`: p95 latency, error rate,
saga time). Phase 8's acceptance is ≥ 10 of 12 detected.

8.4's first CI run (PR #106) showed the lab can't grade it as it is. The detector polled Prometheus fine but scored no
service: a score needs one complete window, 40 steps = 10 minutes, and the lab's shoppers only shop during a scenario,
a few minutes each, so the traffic features are empty most of the time. A full run of all 12 takes ~50 minutes on one
cluster.

The shoppers themselves are not the problem: `loadgen/daily.py`, which made the training data, was built so that every
scenario's load (5 to 60 shoppers, the order lists of C03 and C06) happens somewhere in the trained day. The detector
only needs them to have been shopping long enough.

## Decision
1. **A warm-up before every fault when grading.** `run.py --warmup-at-least SECONDS`: each scenario's own shoppers shop
   at least that long before its "is it quiet?" check (a scenario's own longer `warmup` still wins). The graded run
   uses **720 s**: 10 minutes fill a window, 2 more push the start of the shopping (from 0 shoppers at once, which
   training never saw) out of it. Without the flag nothing changes: PR and main runs stay as fast as today.
2. **Each fault held at least 7 minutes when grading.** `run.py --hold-at-least 420`: once its signal shows, a fault
   stays in at least 420 s (a scenario's own longer `duration` still wins). The three SLO rules only fire after their
   condition has held for 5 minutes (`for: 5m`, over 5-minute rates), and most scenarios hold their fault 30–60 s: with
   those, the rules could hardly ever fire and "the model beats the rules" would only say the lab's faults are short.
   A transient fault (C11, a killed pod) stays transient: holding changes nothing there, by design.
3. **Four clusters in parallel.** The `chaos` workflow run by hand with `grade: true` starts four kind clusters, each
   with the shop, the observability stack and the detector, and gives each three scenarios (C01–C03, C04–C06, C07–C09,
   C10–C12). ~1 h 30 min instead of ~4 h on one cluster; ~6 h of runner time, free on a public repository.
   Each cluster is its own lab, so one scenario's after-effects can't reach another's.
4. **What counts, decided before the first graded run:**
   - **detected**: an `AnomalyDetected` (any service) published between the fault going in and **2 minutes after its
     revert**; the same for the rules: any of the three firing (Prometheus' `ALERTS` series) in that interval;
   - **time to detect**: from the fault going in to the event's `occurredAt` (the rules: to the first scrape at which
     the alert is firing, so both include their own waiting: 3 in a row for the model, `for:` for the rules);
   - **right service**: the event's service equals the scenario's `ground_truth.root_service`, reported beside
     detected (where the root is one of the four services); detection itself doesn't need it;
   - **noisy before**: an alarm in the 5 minutes before the fault. The scenario is still graded, and the alarm is
     counted as a false alarm, so a detector that is always on can't score.
5. **One grading script, run in CI.** `ml/anomaly-detector/grade.py` reads each cluster's runner results (one JSON per
   scenario, with the fault's times), the events read back from Kafka and the rules' `ALERTS` history (both saved by
   `detector-report.sh`), and writes `grades.json` + a markdown table (the run's summary page). The results of the
   graded run are committed under `ml/anomaly-detector/results/` with a link to the run, like the normal data.

## Consequences
- 8.5's numbers come from a lab that shops the way the detector was trained, so a miss says something about the
  model, not about an idle shop.
- Ordinary chaos runs don't change; grading is a deliberate, by-hand run (~1 h 30 min).
- The warm-up makes the model's "time to detect" comparable with the rules' only from the fault on; the 12 minutes
  before are not part of it.
- Not decided here: what to do if the model misses the target. As with the false-alarm miss (ADR 0021 addendum 5),
  it is reported, with where it misses, before anything is tuned.

## Addendum 1 (2026-12-14): the first graded run
[`chaos` 49250332712](https://github.com/HARITH935/OpsPilot/actions/runs/49250332712), graded exactly as decided above;
the raw results and the table are in
[`ml/anomaly-detector/results/model-v1-chaos-2026-12-14/`](../../ml/anomaly-detector/results/model-v1-chaos-2026-12-14/README.md)
(re-graded from the committed files: identical to CI's).

- **Model: 11 of 12 detected, the ≥ 10 target met**, median 64.1 s; first alarm on the root-cause service 7 of 11;
  3 alarms in the 5 min before a fault. **SLO rules: 2 of 12**, median 497.5 s, 1 of 11 on the root cause, none before.
- The grades stay as graded. Read afterwards, and reported beside them, not used to change them: the 3 alarms before a
  fault all came from one cluster (C07–C09), on inventory-service, at the first moment the model could score in each
  warm-up (cause unknown); C07's first in-window alarm is that pattern, though a later one does follow from the fault;
  C08's miss can't be explained from this run (only the final alarm state is saved); C11's wrong service is a 4 ms tie
  within one poll; and the model also reacts to a rollout's fresh pod, so an ordinary deploy would probably alarm.
- Not changed now (no tuning after seeing the answer, as with addendum 5 of ADR 0021). Saving each service's alarm
  state over time would answer C08's question on a next run.
