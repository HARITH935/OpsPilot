# ADR 0035 — Phase 9 reopened: "transient" only once the alarm's signals are back to normal

- **Status:** Accepted (Harith, 2026-12-22: "find solution and finish the work", then "go" to the plan: the diagnosis
  fix first, no Gemini run without asking)
- **Date:** 2026-12-22
- **Builds on:** [ADR 0027](0027-grading-the-agent.md) (the grading rules, unchanged), [ADR 0028](0028-a-second-look.md),
  [ADR 0030](0030-an-alarm-after-healed.md) (the third graded run: 3 of 12), and the 10.4c run
  ([results](../../agent/results/remediate-2026-12-21/README.md): no fix pull request on C02 or C03)
- **Changes:** Part B §B5.2 (the metrics specialist's evidence; which categories the model is offered)

## Context
Phase 9 closed at 3 of 12 correct diagnoses against a target of 8, and Phase 10 missed because of the same weakness.
Read across the runs, one mistake stands out: **calling a fault that is still going on "transient"** (healed by itself).
- In the third graded run it was the answer, or the best guess, in 5 of the 9 misses: C02, C03, C04, C09, and C06's
  guess.
- In the 10.4c run, C03's three incidents all said "transient". During the whole 30 minutes, the order list stayed
  about 10 times slower than before the fault (16–26 ms against 1.9 ms).

**Why the model does it.** Every metric is asked once, at the alarm's moment, and Kubernetes once, "now". So the
model sees one snapshot with nothing to compare it to, and pods that are ready again. The prompt has said "alarms that
continue contradict transient" since 9.7, and 9.8 re-looked after a "transient". Neither changed the reading: the free
model doesn't apply the rule when its evidence never shows "still going on".

A second confusion showed in C02 (10.4c): "pods OOM-killed" was read as `resource_saturation` (too much load, so
scale), not as a leak in the code (`code_bug`). The category descriptions put "out-of-memory kills" under saturation,
and the leak's distinguishing shape is memory that climbs at steady traffic.

## Decision
1. **Each alarmed signal is read against its own normal** (`app/signals.py`). The signals are the detector's top
   signals, as many as 4 per look, the newest alert's first. Each reading is two PromQL queries at the alarm's moment,
   so a replay asks the same; the tool takes at most 2000 characters, hence two queries, not one. They give:
   - the **normal band**: the 5th to 95th percentile over the 10 minutes before the incident's first alarm window,
     moved back with `offset`;
   - the **last minute's average**;
   - the **farthest value since** the band;
   - the **slope** over the last 5 minutes (`deriv`).

   The PromQL is the detector's own: `agent/app/features.yaml` is a copy of `ml/anomaly-detector/features.yaml`, and a
   test keeps them byte-equal.
2. **What a reading means, in code.** A value counts as out of normal only beyond the band's tolerance: the largest of
   half the band's width, a fifth of its middle, and a floor per kind of number (5 ms, 10 MB, 1 percentage point,
   0.1/s, a count of 1). This floor stops a flat band (0 restarts, 0 % errors) from calling a hair's difference "out".
   Each reading then gets one of three verdicts:
   - **back to normal**: the last minute is inside the tolerance;
   - **recovering**: still out, but less than half as far out as at the signal's farthest point;
   - **still out of normal**: otherwise, with "rising" or "falling" when the slope would carry it farther than the
     tolerance within 5 minutes.

   Each reading is one piece of metrics evidence, with one id to cite.
3. **"transient" is not offered while a signal is still out.** If any alarmed signal is still out of normal and not
   recovering, the category leaves the schema the model must answer in. The prompt says so, naming the signals. An
   answer that names it anyway is dropped like an unknown category. This is a rule in code, as the cited ids already
   are (ADR 0024).

   Some signals don't count for this: restarts, pods ready, CPU, GC, requests per second and the provider's calls per
   second. They move at every pod start or with the traffic, so on their own they say a pod (re)started, which is
   what "transient" looks like (C11: a pod killed and replaced).
4. **Two category descriptions say what tells them apart.**
   - `code_bug`'s example becomes "a memory leak: memory that keeps growing at steady traffic until the process is
     killed".
   - `resource_saturation` becomes "exhausted by the load ... out-of-memory kills that come with more traffic and that
     more replicas would relieve".

   One rule line tells the model what an "alarm signal" line means. Like 9.7's wording, this was written after seeing
   a wrong answer (C02's in 10.4c). It states the general distinction an SRE would make, not the scenario.
5. **Measured, not assumed.** The same grading rules (ADR 0027) on one graded run of all 12 scenarios, then one
   remediate run on C02, C03 and C07. Each spends Gemini quota, so each waits for Harith's yes.

## Consequences
- An incident whose fault is still going on can no longer end "transient", whatever the model prefers. The cost is
  that a real start-up blip still out of normal at the alarm's end gets another category, or escalates, instead of
  "transient". Start-up signals are left out of the rule for that reason. The CI recording `pod-kills-healed` (a real
  "pods killed and replaced, healthy again" case, diagnosed transient) is re-recorded with this code: whether the rule
  still lets "transient" through there is checked on real data.
- Up to 8 more Prometheus questions per look, each answered in milliseconds. The evidence grows by at most 4 lines and
  their answers, about 1–3k tokens per prompt, inside the 200 000-token look budget.
- The CI recording asks questions the old one doesn't have, so the k8s workflow recorded a new one (as in 9.7).
  **Checked on real data (k8s run 51044470194, 2026-12-22):** Prometheus answered both questions for both alarm
  signals (HTTP 200, every stat labelled). The gateway's 5xx share read 0 before, at most and now; order-service's
  restarts 0 to 2.3 in the band (the pod kills), 0 now. Both were back to normal, so "transient" stayed on offer, and the
  agent again concluded order-service, transient, 0.85, `NO_ACTION` (78,179 tokens, one probe). That recording
  replaces `tests/data/cassettes/pod-kills-healed`. 9.3's `tests/data/investigation-recorded` stays: its round
  trips record and replay on the spot.
- The new recording is the first made with the memory on (11.2), so it holds three runbook sections as evidence. The
  replay can't search (that needs the 440 MB embedding model), so `test_cassettes.py` reads which sections CI found and
  at what distance from the incident, and the real code builds their evidence from the real runbooks. The no-model
  replay leaves memory out, because without a model nothing is recalled.
- `pyyaml` is named as a dependency. It was already in the agent's image (through LangChain), so nothing new ships.
- If features.yaml changes, the agent's copy must change with it, or the agent's tests fail.
- No guarantee of 8 of 12. The rule removes the most common wrong answer; the model still has to choose the right
  category among the rest.

## Addendum 1 — what it did on the scenarios (2026-12-23)
- **Graded, all 12:** 3 of 12 correct (target ≥ 8), the same as runs 2 and 3: **missed.** "Transient" was taken off the list in
  3 of 17 incidents, and wrong "transient" answers fell from 4 to 2, but other wrong categories took their place
  ([results](../../agent/results/chaos-2026-12-23/README.md)). A run the day before was spoiled by Gemini's daily quota
  ([results](../../agent/results/chaos-2026-12-22/README.md)).
- **Remediate, C02, C03, C07:** 1 of 3 diagnosed correctly (C02), no fix pull request
  ([results](../../agent/results/remediate-2026-12-23/README.md)).
- **A limit found:** the rule asks only about signals that alarmed. In C03 those were the new pod's start-up signals. They
  went back to normal while the order list was still slow, so "transient" stayed on offer.
- The rule stays: it does what it was built for. It is not what stands between 3 and 8 of 12.
