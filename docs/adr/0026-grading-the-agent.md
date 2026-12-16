# ADR 0026 — Grading the agent on the chaos scenarios: the detector's own alerts, the lab's switches hidden, service and category

- **Status:** Accepted (Harith, 2026-12-16: "Service + category", "Hide the lab's switches", "Every chaos run")
- **Date:** 2026-12-16
- **Builds on:** [ADR 0023](0023-grading-the-detector.md) (the graded chaos run), [ADR 0024](0024-phase9-foundations.md)
  decision 8 ("how it is graded is fixed in its own step before the first graded run"), [ADR 0018](0018-phase7-foundations.md)
  (a fault = a switch on the Deployment)

## Context
Phase 9's acceptance is the right root cause, with cited evidence, on at least 8 of the 12 chaos scenarios. Until now
the agent had only seen one planted alert per k8s run, never a real fault. Three facts shape how it can be graded:

1. **The scenarios run in the `chaos` workflow**, on their own clusters, with the detector watching (8.4). The graded
   run (ADR 0023) gives each fault 12 minutes of shopping before it and holds it 7 minutes; 8.5's run raised 50 alerts
   over the four clusters: 11 of 12 faults detected, C08 missed, 3 false alarms in the 5 minutes before a fault.
2. **The lab names its faults.** A fault is a setting on a Deployment, and the settings and code say what they are:
   `CHAOS_ORDER_ERROR_RATE=0.3` in the rollout history, `CHAOS: 30% of /api/orders requests fail with 500` in the logs,
   `InjectedFaultException` in error logs, failed spans and Spring's request metrics, Flyway's migration "chaos missing
   index". The agent's tools return all of it today. That is the answer key, not a symptom.
3. **The model's judgement varies.** The same healed scene got "transient 0.85" twice and "config_error 0.75" once in
   CI (9.4, 9.5). One graded run is one sample, not a guarantee.

## Decision
1. **In the graded chaos run, end to end.** The agent is installed in every chaos cluster (`agent-up.sh`, after the
   detector) and investigates what the detector publishes, as it would in production. **No planted alerts**: a planted
   alert has to name a service, which is half the answer. A fault the detector doesn't alert on is a miss for the agent
   too ("no alert"), reported as the detector's.
2. **The model only when grading.** Ordinary chaos runs (pull requests, main) install the agent with the kill switch on:
   no Gemini quota spent, but every run proves it fits beside the shop, the observability stack, Chaos Mesh and the
   detector, and that its report and grading work, before a 1.5-hour graded run depends on them. Only the graded run
   (by hand, after Harith's yes) switches the model on, and sends its traces to Langfuse (environment `chaos`).
3. **Which incident is graded:** the agent's incident that holds the **first** `AnomalyDetected` between the fault going
   in and 120 s after its revert (ADR 0023's window, so "alerted" means exactly what it meant for the detector), as that
   incident ended. If an alarm before the fault opened it (the fault's alert joined it within 5 minutes), it is still the
   one graded, and marked so: that is how the system behaves.
4. **Correct = all of:** status `diagnosed` (a root cause the review supports at ≥ 0.7); exactly the scenario's
   `ground_truth.root_service` **and** `category`; at least one cited evidence id, and every cited id in the incident's
   evidence. **Target: ≥ 8 of 12.** Reported beside it, not counted: the right service alone, an escalated incident's
   best guess, an incident still unfinished, the time from the fault to the conclusion, tokens, model calls, the share
   of cited ids found in the evidence (B7's evidence-grounding rate), and every incident the agent held, false alarms
   included.
5. **The lab's switches are hidden from the agent's tools** (`mcp_servers/common.py`: anything matching
   `chaos|injected.?fault`, case-insensitive). A line in which the lab speaks is left out: a `CHAOS_*` setting in a
   revision's changes, a log line whose message or logger names it (the "CHAOS: …" warnings, Flyway's migration line), an
   event about a Chaos Mesh object. A lab name inside a real symptom becomes `[hidden]`: an error log's exception, a
   failed span's message, a metric label. **What stays:** the symptoms (the 500s and their error logs, restarts, slow
   queries, lag), the new revision itself (when, how many pods), and every real setting (`DB_URL`, the Hikari pool size,
   the JWT key, `PAYMENT_FAILURE_RATE`). The same rule as the runbooks (7.6a). The tests hold a case for each.
6. **The pieces:** `deploy/k3s/agent-report.sh` waits until 150 s after the last revert, every alert read (the consumer
   group's lag), and no incident still being investigated (at most 10 minutes), then saves every incident's final state;
   `agent/grade.py` (`app/grading.py`) grades a cluster folder or a graded run's four. Each cluster's table goes on the
   run's summary page; the graded run's grade job adds the agent's table under the detector's. The graded run's
   results are committed under `agent/results/` with a link to the run, like 8.5's.
7. **The cost of a graded run:** 8.5 had 50 alerts; with the 5-minute joining that is roughly 20–30 incidents, each 2–8
   model calls of ~13 000 tokens: ~50–200 calls and ~1–3 million tokens on Gemini's free tier, four clusters asking at
   once. A busy Gemini is retried by the SDK; an incident whose model can't be asked escalates, and is graded as
   escalated.

## Consequences
- The number is honest end to end: it includes the detector's misses and noise, and the agent never sees the answer key.
- The agent's score can't exceed the detector's detections (11 of 12 in 8.5).
- **Known confounds, reported and not hidden:** every fault made by a Deployment change shows as a new revision at the
  fault's moment (C01, C02, C03, C05, C06, C07, C10, C12), which a real memory leak (C02, `code_bug`) or a failing
  payment provider (C12, `external_dependency`) wouldn't. And `PAYMENT_FAILURE_RATE` is the simulated provider's own
  knob, visible as a setting change, so C12 may read as `config_error`. Changing how the lab injects is not part of 9.6.
- No tuning after seeing the answers (as ADR 0021 addendum 5 and ADR 0023): a miss is reported with where it misses.
- Ordinary chaos runs take ~3 minutes longer (the agent's image is built and installed).

## Addendum 1 — the first graded run (2026-12-16): 2 of 12, target missed
[`chaos` 49806040930](https://github.com/HARITH935/OpsPilot/actions/runs/49806040930) on `dba6cb7`, Harith's yes, the
rules above unchanged. Results and every incident: [`agent/results/chaos-2026-12-16/`](../../agent/results/chaos-2026-12-16/README.md).

- **Correct: 2 of 12** (C05, C10). The right root service 7 of 12. Detector 11 of 12 again (C08 missed). 18 incidents,
  48 model calls, 660 157 tokens (estimate in decision 7: 50–200 calls, 1–3 million: the 5-minute joining and the cache
  kept it low). Cited ids found in the evidence: 115 of 115. Nothing named the lab in any evidence item.
- **Where it misses, read after grading** (the grades stand as graded):
  1. *Labels that overlap:* C01 and C12 named the cause in words (the typo in `DB_URL`, `PAYMENT_FAILURE_RATE=0.5`)
     and filed it as `faulty_release`; the confound named above, and the same model labelled the same kind of fault
     `config_error` in the next incident.
  2. *Looking once, early:* an incident is investigated when its first alert comes and again only for a new service;
     C02 (a leak) and C04 (latency) looked healed at minute one and were called `transient`.
  3. *False alarms before the fault:* four graded incidents (C03, C06, C07, C09) had been opened by the detector's
     alarms at the end of the warm-up; the fault's alerts joined them and the conclusion stayed with the old scene.
  4. *A reviewer that always agrees:* 22 answered reviews, the leading hypothesis always 0.85 or 0.90; so 0 probes.
  5. *A busy Gemini:* 5 of 48 calls answered 503 after the SDK's retries; C11's hypotheses never came (escalated).
     The guard held: a review that failed capped the confidence below 0.7, so nothing unreviewed became a diagnosis.
  6. *25 steps per incident:* a three-round incident (C03's) ran out of steps for its third round and kept the second's
     conclusion.
- **Not changed here.** Fixing these is new work, decided separately; a second graded run is a second sample, and
  both are reported.
