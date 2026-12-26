# ADR 0039 — Phase 9 reopened again: the evidence must show the deciding fact before the model is graded

- **Status:** Accepted (Harith, 2026-12-23: "go ahead", to: build the evidence fixes, check the facts with Gemini off,
  ask before any graded run). Phase 9 closed 2026-12-25 with its target missed: addendum 5
- **Date:** 2026-12-23
- **Builds on:** [ADR 0027](0027-grading-the-agent.md) (grading rules, **unchanged**; target still 8 of 12),
  [ADR 0028](0028-a-second-look.md), [ADR 0035](0035-still-out-of-normal.md)
- **Changes:** the metrics, Kubernetes and changes evidence; when an incident's third look happens; ADR 0035's band

## Context
Valid graded runs gave 2, 3, 3 and 3 of 12. Each time the reasoning was adjusted. Reading what the agent was *shown*
in those runs gives a different reason: for most scenarios the fact that decides the cause was missing or unreadable.

| Seen in the recorded runs | Scenario |
|---|---|
| Metrics had one value and no normal to compare with | C02, C03, C06, C08 |
| "All 4 pods ready" while Redis had no pod: only existing pods were counted | C09 |
| Rollouts were asked only for 3 suspected services; the pool's size showed in 1 of 4 runs | C06 |
| "Revision 2: first revision" when the change was in a hidden lab setting; a rollback dated by its old ReplicaSet | C03, C11 |
| No latency per endpoint, time per Kafka message, or Kafka round trip | C03, C04, C07 |
| All 3 looks used within 2 minutes of the fault, before anything had built up | C04, C07 |
| The "normal" band lay 20 to 10 minutes back, over a start-up or the previous fault | C08 |

## Decision
1. **Every metric is shown now and before** (`agent/app/comparison.py`, 23 metrics). "Before" is the median of 10
   minutes that end 5 minutes before the first alarm. Code says UP or DOWN, and ranks the biggest changes.
2. **New questions:** p95 per endpoint, StatefulSets, pool size, time a connection is held, rows read, time per Kafka
   message, the Kafka send round trip, failed calls per circuit breaker, cancellations by reason, the heap over 20 min.
3. **Rollouts of all four services**, dated against the alarm by Kubernetes' own `Progressing` condition; going back to
   an earlier revision is named; so is a pod that started without a rollout.
4. **The third look is kept for trouble that goes on:** it needs an alarm 5 minutes or more after the second look.
5. **The band of ADR 0035** moves to the same 10 minutes, 10th to 90th percentile.
6. The prompt explains how to read these. It names no scenario, and gives no answer.

## The check before a graded run
`agent/factcheck.py` reads a chaos run made with **Gemini off** and looks for each scenario's deciding fact in the
evidence of the looks after the fault. **A graded run is asked for only when at least 10 of 12 show it.** The facts,
written before the first such run:

| Scenario | The evidence must say |
|---|---|
| C01 | payment-service's rollout changed `DB_URL` |
| C02 | inventory-service's heap floor climbs without a drop |
| C03 | order-service `GET /api/orders` p95 is up, and when order-service rolled out |
| C04 | payment-service's Kafka round trip is up, and no other service's |
| C05 | order-service's share of 5xx is up, and its pod template changed |
| C06 | order-service's allowed connections are down to 2, and the wait for one is up |
| C07 | inventory-service's lag and its time per message are up |
| C08 | inventory-service's CPU is up |
| C09 | Redis' ready pods are down to 0 |
| C10 | api-gateway's rollout changed `JWT_PUBLIC_KEY_FILE` |
| C11 | an order-service pod started without a rollout |
| C12 | payment-service's calls to the provider fail more, and orders are cancelled for `PAYMENT_FAILED` |

If a pattern has to change after a run, that is said here in an addendum.

## What this can and can't show
- **These fixes were chosen after seeing these 12 scenarios.** They are ordinary questions for an on-call engineer, but
  a score after them says less about unseen faults than a first-time score would. A result must be reported with this.
- A visible fact is not an answer. If the facts are there and the score still misses 8, the model
  (`gemini-3.5-flash-lite`) is the likely limit; a stronger one may cost money and is Harith's decision.
- `PAYMENT_FAILURE_RATE` stays visible (ADR 0027), so C12 can still be read as a wrong setting.
- Phase 9 stays open until 8 of 12, or until Harith stops it. The target doesn't move.

## Cost
About 25 more tool calls per look, no model calls. The prompt leaves out a comparison's PromQL and raw answer (its
summary has the numbers), so it stays within the look's token budget; people still see both in the incident.

## Addendum 1 (2026-12-24): the first look waits 3 minutes
**The first run with Gemini off** (`chaos` 51385189666, 0 model calls): **8 of 12** show their deciding fact, so no
graded run. C01, C03, C04, C05, C06, C08, C09 and C10 do. The other four:

| Scenario | Looks after the fault | Why the fact is missing |
|---|---|---|
| C02 | one, 54 s in | the heap had risen in one sample only (66 → 92 MB) |
| C11 | none: both looks came before the kill | the third alarm came 2 min after look 2, and decision 4 held it back |
| C12 | two, 57 s and 72 s in | no payment had failed yet |
| C07 | one, 2 min 43 s in | the lag is seen; the time per message has no "before": no orders flowed before the first alarm |

**Decision** (Harith: "go"): an incident's first look happens 3 minutes after its first alarm. It examines that moment
(event time, so a replay asks the same) and covers every service that alarmed meanwhile. Later looks don't wait.
`INVESTIGATE_AFTER_S`, 180 by default, 0 in the `k8s` workflow, whose checks test the steps and not the timing.

ADR 0030 tried a 60 s wait and withdrew it, because only another alarm could end it and sometimes none came. This wait
ends by the clock: the consumer's thread starts a due look between messages, and a new pod finds what was waiting.

**The price:** every first diagnosis comes 3 minutes later, and so do the time-to-diagnosis numbers. Runs before and
after this can't be compared on time.

**Chosen after seeing the run:** 3 minutes fits this lab's faults, which show within 1 to 4 minutes. By this run's
alarm times it would reach C02, C11 and C12; the next run has to show it. No fact in the table was changed.

**The second run with Gemini off** (`chaos` 51495028482, 2026-12-24, 0 model calls): **10 of 12**, the gate is met,
with nothing to spare and in one run. C02, C11 and C12 now show their fact, as expected. No fact was changed. Missing:
- **C06:** the pool's size is seen (10 → 2), but the wait for a connection was not up at the moment of its one look.
- **C07:** the detector's first alarm came 101 s after the fault was reverted, so there was nothing left to see. In the
  first run it alarmed in time. This is the detector's timing, not the agent's evidence.

## Addendum 2 (2026-12-25): a third look's answer format was too long for Gemini

In the remediate run `chaos` 51662158444 an incident's third look got no answer: Gemini refused the request with "400:
the specified schema produces a constraint that has too many states". The answer's JSON schema listed every evidence id
as an allowed citation, and by the third look there were 160. A third look with 146 went through. The measures added
here (about 50 pieces of evidence per look) make such incidents more common.

**Decision:** above 100 ids the schema no longer lists them. Code still drops every cited id that doesn't exist and
rejects a hypothesis left without support, as it did before. The prompt, the evidence and the rules are unchanged, and
so is a first look (about 55 ids). This repairs a lost answer; it does not make an answer more right.

## Addendum 3 (2026-12-25): the graded run

`chaos` 51757429024, Gemini on: **4 correct of the 9 scenarios that ran; the target of 8 of 12 is missed.** The cluster of
C04–C06 failed during its set-up, so at best it would have been 7
([results](../../agent/results/chaos-2026-12-25/README.md)).

- **Did the evidence help?** C08 and C12, whose facts were made visible here, were answered right for the first time. One
  run can't show that this is the reason.
- **A visible fact is not enough.** In C03 and C11 it was in view and the model did not use it.
- **What the gate did not test:** whether the right answer can be *given*. In C09 "redis" was not among the services the
  answer may name, because its pod was gone. `factcheck.py` found the fact in the evidence and passed it.

## Addendum 4 (2026-12-25): what the graded run showed was broken in our code

Harith: "go", after the reasons for the misses.

1. **A workload with no pod can be named.** `root_service` may only be a name the evidence holds, and the shop's workloads
   came from the pods that exist. `known_services()` now also reads "pods wanted", which names every Deployment and
   StatefulSet of opspilot-apps, also at 0. The model gets no hint: the names are those of the workloads there.
2. **An alarm that started no look gets one.** An alarm soon after a look starts nothing unless it brings a new service or
   contradicts "transient". Only one more alarm, 5 minutes on, could start the next look, and in C07 none came: the third
   look was never used. Now the clock starts it, 5 minutes after the last look's moment (`due_at`), as it does for the
   first look since addendum 1. Still at most 3 looks. None starts while an approved plan is carried out, for an alarm
   that only repeats a repaired fault, or with `INVESTIGATE_AFTER_S=0`. A new pod finds a waiting look again unless it
   has been due for more than 5 minutes.
3. **The cluster's Helm installs are tried 3 times** (`kind-up.sh`).

**The price of 2:** more model calls. By their alarm times, the graded runs of 12-18, 12-23 and 12-25 would have had 5, 0
and 2 more looks, of about 4 calls each. A later look can also replace a right answer with a wrong one, as before.

**Chosen after seeing the run,** like the rest of this ADR: a better score on these 12 scenarios proves less than one on
new ones.

## Addendum 5 (2026-12-25): three stronger models asked, and Phase 9 stopped

**The check.** Are the facts there and the model the limit? Ten saved questions from the two runs of 2026-12-25 (the
agent's own "hypotheses" question: six it had got wrong, four right) were put to three stronger Gemini models on the
free tier, one try each, with no reviewer, no probe and no cluster. Harith approved the calls; 20 were made.

| Model | Calls | Refused (503/504, "high demand") | Answered | Right |
|---|---|---|---|---|
| `gemini-3.8-flash` | 9 | 7 | 2 | 1 (C02 of the graded run; C02 of the fix run wrong) |
| `gemini-3.6-flash` | 7 | 4 | 3 | 1 (C03 of the fix run; C11 wrong; C02 of the fix run: nothing that stood the checks) |
| `gemini-4-hydrogen` | 4 | 4 | 0 | - |

- **2 right of 5 answers is a weak sign for a stronger model, not proof.** All five were questions the current model had
  got wrong. But it was not asked them again (a second try can differ too), and none of the questions it had got right
  was answered, so what a change would lose is unknown.
- **None of them can carry a graded run on the free tier:** it needs about 100 to 160 calls, and 15 of these 20 were refused.

**Decision** (Harith, 2026-12-25: "gooo", to: stop Phase 9 with the honest result): **Phase 9 is closed with its target
missed.** The last graded run stands: **4 correct of the 9 scenarios that ran**, target 8 of 12. No more graded runs and no
paid model.

**Not chosen:**
- **One more run on the same free model.** Three scenarios never ran and the repairs of addendum 4 have never been graded,
  so it could score higher, but 8 was not expected.
- **A paid model** (about $2-3 per run at the prices of 2026-12-25). The weak sign above is the only evidence for it, and 8 can't be promised.
- **A fixed rule for each fault.** It could reach 8 on these 12 scenarios by writing their answers into the code. The
  number would then measure the rules, not the investigation.

**So these stay unproven:** that addendum 4's repairs help on a live incident (they passed the tests and the CI cluster's checks, but were never graded), and
what limits the agent now, the model or the way it is asked.
