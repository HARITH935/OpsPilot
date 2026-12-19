# ADR 0030 — After the second graded run: an alarm after "healed", looks a minute apart, a token budget per look

- **Status:** Accepted (Harith, 2026-12-18: "B" = one more round of general fixes and a third graded run; then
  "Per look", "Alarm refutes healed", "Gather 60 s", "Start when green")
  · decision 3 (looks a minute apart) withdrawn 2026-12-19 (Harith: "ok"; addendum 2)
- **Date:** 2026-12-18
- **Builds on:** [ADR 0028](0028-a-second-look.md) and its addendum 1 (the second graded run: 3 of 12)
- **Changes:** Part B §B5.2 (when the graph looks again; the guardrails' per-incident token budget becomes per look)
  and CLAUDE.md §9 (the same budget)

## Context
The second graded run scored 3 of 12 against a target of 8 (run 1: 2). The right service rose to 10 of 12. Read
after grading, three losses had general causes, not scenario-specific ones:
1. **The token budget cut right answers.** 9.7 made a look cost at least 4 model questions and an incident up to 3
   looks, but the budget stayed 200 000 tokens *per incident*. C05 and C06 had the right service and category (0.90
   and 0.80) when it refused their last review, so both escalated at 0.69. C02 stopped the same way; 6 questions
   were refused in all.
2. **An alarm after "healed" changed nothing.** A false alarm in the last minutes of the warm-up opened the incident
   and its look concluded `transient`: healed by itself, not continuing. The fault's alarm then joined the incident.
   It came from a service already looked at, less than 5 minutes after the last look, so 9.7's rules started no
   look and "transient" stood. C08: the fault alarmed 1.5 min after the conclusion. C04: payment-service alarmed
   twice after its "transient", and the fault was reverted before 5 minutes had passed.
3. **Looks were spent too close together.** In C07 a new service alarmed 30 s after the second look began and got
   the third look of its own. All three looks were gone before the fault had fully shown, and the alarms that went on
   for another 11 minutes got none.

## Decision
1. **The token budget counts per look**, as the 25 steps do (ADR 0028): 200 000 tokens a look, so at most 600 000
   for an incident of 3 looks. `LLM_INCIDENT_TOKENS` is renamed `LLM_LOOK_TOKENS` (chart: `llm.lookTokens`), and a
   refusal reads "the look's token budget". The day's budget (3 000 000 per agent, UTC) stays as the outer limit.
2. **An alarm after "transient" starts a look.** If the newest look concluded `transient` (diagnosed), any later
   alarm of the incident starts a new look: it contradicts "not continuing". The look is told why in plain words: check
   whether the trouble is still going on now. If it is, "transient" was wrong; if the services are healthy again,
   it may still be right, because an alarm says something was unusual, not why. A diagnosed fault or an escalation
   is not contradicted by more alarms, so 9.7's rules apply to them unchanged.
3. **No look within 60 s of the last look's moment.** Alarms inside that minute join the incident and wait. The next
   alert after it, from any service, starts the look that takes them all in (a new service, or an alarm after
   "transient"). This holds for every later look, so decision 2 also waits out the minute.

Every rule is in event time (an alert's window end against the moment the last look examined), as 9.7's are, so a
replay decides the same. Why each look began is now on the timeline: "look 2, because an alarm after look 1
concluded "transient": …".

**Not changed:** triage's 5-minute rule for which incident an alert joins (Part B §B5.2), the 3 looks, the
reviewer, the grading rules. The considered option of closing an incident at "transient" and opening a new one for
the next alarm was declined: it changes the join rule and makes more incidents for the same fault.

## Consequences
- **What it can cost:**
  - A correct "transient" (a pod kill, C11) can now get another look if the detector alarms again while the
    disruption is still in its window. That look may move away from a right answer; the prompt tells it to check
    whether the trouble goes on, and run 3 will show it.
  - A waiting service is looked at only when another alert comes. If none comes after the minute, it gets no look
    (the graph runs on alerts; it has no timer). Checked on run 2's 16 incidents by replaying their alert sequences
    through both sets of rules (the old rules give every recorded look count exactly): **2 incidents would have
    ended with a service no look saw**, C01's (inventory-service 30 s after payment-service's crash) and C12's
    (order-service 45 s after payment-service's failures). Both were followers of the service already concluded,
    and neither grade would change. A root service alarming inside the minute could be missed the same way. In
    return C07's third look moves from 30 s to ~3 min after its second.
  - Up to 3× the tokens per incident. With 3–4 incidents per lab cluster that is still below the day's budget.
- **What it can't fix:** the false alarms themselves. The detector still alarms in the warm-up, and the fault's
  alerts still join that incident. The agent can now look again, but its earlier evidence is from the noise.
- **Proof before the run:** 4 new agent tests and 2 changed ones, with C07's and C08's timing (an alarm 30 s after a
  look waits, at 60 s it doesn't; an alarm 2 min after "transient" gets a look and the look is told why; after any
  other conclusion it waits for the 5 minutes; a second look's questions are charged from 0, and a budget that fits
  one look lets two looks through). 11 of 12 deliberate bugs caught; the 12th was an equivalent mutant (it changed
  nothing). The recorded cassettes replay unchanged, because a single look's prompts are the same.
- **What run 3 can prove:** one more sample of 12 scenarios. A score that moves by 1 or 2 is within what a run's
  luck can do (run 2 had no 503 errors, run 1 had five). Run 1 and run 2 stay as they were graded.

## Addendum 1 (2026-12-18): the third graded run, 3 of 12
`chaos` [50260201359](https://github.com/HARITH935/OpsPilot/actions/runs/50260201359) on `4412a64`: **3 of 12 correct
(C01, C05, C10), target ≥ 8 missed** (run 1: 2, run 2: 3). Results in
[agent/results/chaos-2026-12-18](../../agent/results/chaos-2026-12-18/README.md). Read after grading, grades left as
graded:
- Decision 1 worked: no question refused (run 2: 6); C05 correct again at 209 181 tokens.
- Decision 2 fired once (C04): the next looks moved to the right service but still said "transient".
- Decision 3 cost C03 its root service: order-service alarmed in the same poll as the first look's alert and never got
  a look, the risk named above. 5 incidents ended with an alarmed service unlooked (2 predicted from run 2's alerts).
- "transient" is now the most common wrong answer (C02, C03, C04, C09). Three runs: 2, 3, 3; the fixes move single
  scenarios about as much as a run's own variation does.

## Addendum 2 (2026-12-19): decision 3 withdrawn; Phase 9 closes
Harith, 2026-12-19 ("ok" to both): **decision 3 (no look within 60 s of the last) is withdrawn**, and Phase 9 closes
with its target missed three times (2, 3, 3 of 12), reported.
- **Why withdraw it:** its known cost happened in the third run, to a root service (C03's order-service alarmed in
  the same poll as the first look's alert and was never looked at), and more often than predicted (5 incidents, not
  2). Its gain (C07's looks spread out) didn't show: C07 was wrong in all three runs.
- **Now:** a service no look has seen gets a look as soon as it alarms, as in 9.7. Decisions 1 (the budget per look)
  and 2 (an alarm after "transient") stay. A test with C03's timing fails if the wait comes back; `agent-check.sh`
  step 3 again expects the alert 30 s later to start the second round at once.
- **Not re-graded:** run 3's grade stays as it is. No fourth run: more rounds on the same 12 scenarios would drift
  towards tuning to the test, and a change of one scenario is within a run's own variation.
