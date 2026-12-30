# ADR 0045 — "It healed by itself" is believed once

- **Status:** Accepted (Harith, 2026-12-29: "gooo headddd dont ask any permision go with ur recomendation", to a plan
  that improves C03 before testing C03, C06 and C08)
- **Date:** 2026-12-29
- **Builds on:** [ADR 0030](0030-an-alarm-after-healed.md) (an alarm after "transient" starts a look), [ADR 0043](0043-repair-first.md)
  (a new revision that is a suspect is undone first)
- **Changes:** ADR 0043 decision 2, which left "transient" out

## Context
C03 (a slow query) was never repaired. In two of its three long runs (2026-12-21 and 2026-12-25) every look during the fault said
"transient": the new revision of order-service had caused a short spike at its start, and that was over. True, and beside
the point: the alarms came back, a second look began for that very reason, and it said the same again. The plan was
"no action" each time while the shop stayed slow for 30 minutes.

ADR 0030 already treats an alarm after "transient" as a contradiction. The plan didn't.

## Decision
**If an earlier look said "transient" (until addendum 2: the look before), alarms came after it, and this look says "transient" again about a service whose new
revision is a suspect (as ADR 0043 defines it), the plan is to undo that revision.** The first "transient" is still
believed: a release's start is often just noisy. An admin still decides, and the reason given says all of this.

The prompt and the diagnosis are unchanged. The incident keeps one more fact, `came_back`.

## What it would have changed
Replayed on the conclusions of all 93 saved scenario runs (no model asked), counting the runs in which a plan the scenario accepts
would have been proposed while the fault was in:

| | before | with this rule |
|---|---|---|
| C03 | 3 of 10 (long runs: 1 of 3) | 5 of 10 (long runs: **3 of 3**) |
| C06 | 2 of 6 | 3 of 6 |
| C02 | 6 of 10 | 7 of 10 |
| the other nine | | the same |

It proposed no wrong change that wasn't proposed before. The replay takes the rollout from the scenario, since the saved incidents
leave the tools' raw answers out, and it can't say whether the shop recovers.

## Consequences
- **A good release with a noisy start can now get a rollback proposed,** if the detector alarms twice and nothing else is found.
  The lab can't measure how often: there, a new revision is always the fault. That is why an admin reads "called healed by itself
  for the second time" and not a cause.
- **Not solved:** the wrong service blamed while another one has the new revision (C06), and an incident that false alarms
  opened before the fault and that has used its three looks by then (C08 on 2026-12-28).

## Not chosen
- **Undoing the only new revision whatever service was blamed.** In the replay it did better still (C02, C06 and C07 one run more
  each). But in this lab the new revision is always guilty, so the lab would praise the rule and could never catch it being wrong.
- **Not offering "transient" while there is a new revision.** The model would then have to name some other kind for every noisy start.
- **More than three looks an incident,** for C08. The limit protects the free quota (ADR 0028) and is a safety rule of the project.

## Addendum 1 (2026-12-29): the same moment, looked at twice
C02's run that evening (`chaos` 52514724249, before this ADR's rule) showed a bug in ADR 0043's facts. Two services alarmed in one
detector poll, so two looks examined the same moment. The second asked the same questions, its answers were dropped as already
there, and `fresh_rollout()`, which read only the newest look's evidence, found no new revision. The plan was a scale; the rollback
came one look, 4 min, later.

**Now** the facts also read an earlier look's answer if it is about the same moment (the id of an evidence item is made from its
question and its moment, so the two can be compared). An answer about an earlier moment is still left out: it may be out of date.

## Addendum 2 (2026-12-29): once per incident, not once in a row
C03's run that evening (`chaos` 52517022849, [results](../../agent/results/remediate-2026-12-29-evening/README.md)) had this ADR's rule and was
missed. The looks said "transient", "resource_saturation", "transient". The rule counted only the look just before, so the third
look's plan was "no action". I had chosen that on purpose, and a test held it. It was wrong: another conclusion in between
doesn't make the first "healed by itself" true, and the alarms had come back all the same.

**Now** `came_back` stays true for the rest of the incident. The replay couldn't have shown this: on all runs saved before that evening both
versions propose the same plans, so the table above holds for both. Addendum 1's bug cost the same run its second look; with it fixed, that look
would have planned the rollback about 2 min after the fault.

**C08 is still not solved** (since then: [ADR 0046](0046-a-new-incident-after-three-healed-looks.md)). The same evening its three looks were gone before the fault, as on 2026-12-28. In 7 of the 87 saved runs an incident had
used its three looks, said "transient" last, and alarmed again during the fault.
