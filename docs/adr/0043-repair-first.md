# ADR 0043 — Repair first: undo a fresh release, bring back what is switched off

- **Status:** Accepted (Harith, 2026-12-28: "okii two of themmm", to: bring Redis back when it's down, and "roll back
  first" when a new version came just before the problem)
- **Date:** 2026-12-28
- **Builds on:** [ADR 0031](0031-plan-and-approval.md) (the plan is rules), [ADR 0032](0032-executor-recovery-postmortem.md)
  (the executor, the recovery check), [ADR 0039](0039-now-against-before.md) (every rollout and "pods wanted" are in the
  evidence)
- **Changes:** ADR 0031 decision 1 (the category alone decided the action); the accepted remediations of C02, C03, C06, C07

## Context
The plan came from the diagnosed category alone, so a repair needed the exact kind of fault. The agent is weak at just
that: it named the right service in 7 of 9 cases of the last graded run and the right service **and** kind in 4. Two
patterns stood out:
- **C09.** On 2026-12-25 and 2026-12-28 the agent wrote "Redis is down" and named inventory-service, which calls it, as the
  root service. The plan was to scale inventory-service.
- **C02, C03, C06, C07.** Each fault arrives with a new revision, shortly before the alarms. The plan was a code fix, a
  config fix or more pods, whichever the category said. An on-call engineer would undo the release first and look for the
  bug with the shop healthy again. Our own runbooks for C02 and C06 say that a rollback works.

## Decisions
Two facts are read from the newest look's evidence by code (`app/facts.py`), and come before the category's table.
1. **A StatefulSet that ran before the trouble and is now scaled to 0 is brought back,** whatever the diagnosis named: nothing
   that needs it can be healthy before. While there is one, "transient" (healed by itself) is not offered to the model.
2. **A fault inside a service is undone first if a new revision of that service is a suspect.** It applies to code_bug,
   missing_index, misconfigured_pool, slow_consumer and resource_saturation. Not to the network, an outside provider, a
   dependency, or what healed by itself. A suspect began at most 15 minutes before the first alarm and not after the newest
   one. The plan's reason also names the lasting fix, which comes after.
3. **Never undone:** a revision that is itself an undo (that would bring the bad one back), a plain restart, a first revision.
4. **A revision that came after the first alarm** can still be the cause: false alarms open incidents early (C07 on
   2026-12-28: 8 minutes before the fault). But it may also be somebody's repair, so the plan says so to the admin.
5. **The prompt is unchanged** apart from the line about a switched-off dependency, so the diagnosis is what it was. The
   grading rules (ADR 0027) don't look at plans, so no grade changes either.
6. **The lab accepts a rollback for C02, C03, C06 and C07,** next to what it accepted before.

An admin still approves every plan, and the recovery check still judges it: a rollback that doesn't help goes to a human
after 10 minutes.

## Consequences
- **Results before and after are not the same exam.** Phase 10's results stay as reported: 2 of 3 recovered, 0 of 2 fix pull
  requests. A later run is reported apart from them.
- **Fix pull requests are now rarely planned in the lab,** because every code fault there comes with a new revision. The path
  stays for a bug that was there before. Phase 10's "C02/C03 passing fix PR opened" can't be reached any more as the
  scenarios are, and stays missed.
- **A rollback can be right for the wrong reason.** With the right service and the wrong kind of fault, the shop recovers and
  the postmortem still names the wrong kind.
- **C03 is kinder in the lab than in life.** Our old revision creates the dropped index again when it starts (ADR 0020). A
  normal Flyway migration doesn't, and there the recovery check would hand it to a human.
- **Not solved:** a wrong service, or "it healed by itself" while the fault goes on (C03's most common answer; since
  [ADR 0045](0045-healed-and-back-again.md) believed only once).
- **A Deployment at 0 pods is not covered.** Its autoscaler is off at 0, so the executor's scale (the autoscaler's floor)
  wouldn't start it.
- **Not shown on a cluster yet.** The unit tests cover the rules; a run with the model on spends Gemini quota and is asked
  for separately. *(2026-12-29: [the run](../../agent/results/remediate-2026-12-29/README.md). Decision 1 repaired C09;
  decision 2 planned C07's rollback, but the fault was too weak and the plan was never answered: ADR 0044.)*

## Not chosen
- **Correcting the diagnosis in code** (writing "redis" over the model's answer): the grade would then measure our rule, not
  the agent. The plan is ours to decide, the diagnosis is the agent's.
- **A better prompt** ("name the dependency, not its caller"): it would need new recordings and a graded run to judge.
- **Always rolling back:** without a suspect it would undo a good release.
