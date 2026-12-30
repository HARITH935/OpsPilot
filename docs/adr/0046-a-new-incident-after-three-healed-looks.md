# ADR 0046 — A fault after three "healed by itself" looks gets an incident of its own

- **Status:** Accepted (Harith, 2026-12-29: "ok", to "Do you want me to add this new-incident rule for C08 and test C08 once
  more with Gemini on?")
- **Date:** 2026-12-29
- **Builds on:** [ADR 0028](0028-a-second-look.md) (at most three looks an incident), [ADR 0030](0030-an-alarm-after-healed.md) (an alarm
  after "transient" contradicts it), [ADR 0045](0045-healed-and-back-again.md) (the same for the plan)
- **Changes:** Part B §B5.2's rule for which incident an alert joins, in one case

## Context
An alert joins an incident whose alerts are at most 5 minutes away. False alarms in a row therefore keep one incident open, and it
gets three looks at most. In C08 on 2026-12-28 and 2026-12-29 all three were gone before the fault, each with "transient". The fault's own alarms
joined that incident and nobody looked at them: no diagnosis, no plan (addendum 1 corrects what this said about the shop). In C10 on 2026-12-29 the same thing
cost 9 minutes, until a quiet pause opened a new incident by chance.

ADR 0030 considered closing an incident at every "transient" and opening a new one for the next alarm. Harith declined that: more
incidents for the same fault. This is the narrow case of it, where the alternative is that nobody looks at all.

## Decision
**An alarm opens a new incident instead of joining, if the incident in reach**
1. has finished its three looks,
2. ended in "transient" with nothing to do (no repair proposed, running or done), and
3. was judged at an earlier moment than the one the alarm is about.

**Once in a row.** The new incident remembers which one it follows, and keeps all its alarms, even when its own looks are used up. After five quiet
minutes the next alarm opens a new incident, as it always has.

The limits of ADR 0028 stay as they are: three looks an incident, 25 steps a look, and the daily token cap. Both new facts are
columns of the agent's own table (`used_up_at`, `follows`); a database from before gets them at the next start.

## What it costs
Replayed on the 42 saved clusters (153 incidents): it would have opened 7 new incidents, never two in one cluster. An incident of
three looks used 232 000 tokens in the median and 458 000 at most, all of the free quota.

## Consequences
- **False alarms in a row can now get six looks instead of three.**
- **Two incidents for one stretch of trouble,** if the first one's "healed by itself" was wrong. The list shows both.
- **It gives the fault a look, not the right answer.** In the 7 saved C08 runs the agent named the right repair in 2.

## Not chosen
- **More looks an incident.** The third one would still go to a false alarm, and the fourth, only later. And the early story ("startup
  trouble") is told to each later look of the same incident; a new one starts without it.
- **Keeping the last look for later.** ADR 0039 already holds it back for 5 minutes. In C08 a false alarm came 30 s before the fault and took it.
- **Fewer false alarms from the detector.** The better cure, and a much larger piece of work (Phase 8).

## Addendum 1 (2026-12-30): two more C08 runs, and a correction
- **Correction:** the context above said the shop was slow for 30 minutes in C08. I hadn't measured that, and it was wrong. In the two later runs the
  shop met its targets at every moment the agent looked during the fault (0 % failed requests, p95 latency at most 0.022 s against 0.3 s): Kubernetes'
  autoscaler goes from 1 to 3 pods within about 3 minutes ([results](../../agent/results/remediate-2026-12-30-c08/README.md)).
- **The rule of this ADR hasn't been needed on a cluster yet:** in both runs no incident used up its three looks. A test replays the order of events of
  the run that did.
- It stays: C10 lost 9 minutes the same way on 2026-12-29.
