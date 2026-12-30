# ADR 0032 — Phase 10 PR B: the executor, the recovery check, the postmortem

- **Status:** Accepted (Harith, 2026-12-19: "Raise HPA minimum" and "Agent's image", both as recommended; the rest
  follows ADR 0031's shape for PR B)
- **Date:** 2026-12-19
- **Builds on:** [ADR 0031](0031-plan-and-approval.md) (decision 3 settled here; decision 8: the executor is its own
  Deployment), Part B §B5.2 (executor → verify_recovery → postmortem), §B5.4, CLAUDE.md §9
- **Changes:** CLAUDE.md §9's executor verbs (patch Deployments and, new, HorizontalPodAutoscalers and the Redis
  StatefulSet; no pod deletes); §B5.2's graph gets the three nodes it already draws

## Context
PR A (#134) ends at an admin's answer: an approved plan is recorded and nothing changes in the cluster. PR B carries it
out (10.3) and checks that the shop recovered, then writes the postmortem (10.5). Three things had to be decided
first: how a scale meets the autoscaler, where the code that writes to the cluster lives, and when an approved plan is
carried out, since the approve request goes through the gateway and has 3 seconds.

## Decisions
1. **Scaling raises the autoscaler's floor** (ADR 0031 decision 3, Harith's choice). order-, inventory- and
   payment-service are scaled by an HPA (1–3 pods by CPU). Setting a Deployment's pod count directly is undone by the
   HPA after its 5-minute scale-down window when CPU is low, which is C07's case (a slow consumer is not busy). So
   `SCALE_DEPLOYMENT` raises the HPA's `minReplicas` by one, never above its `maxReplicas` (3: the topics' partitions).
   The HPA stays in charge and won't go below the new floor. A target without an HPA (the gateway; Redis, a
   StatefulSet, in C09) gets its replica count set directly, from 0 to 1. The postmortem says to lower the floor again;
   the next Helm upgrade resets it anyway. At the maximum already, the executor refuses and says so.
2. **The executor is a small FastAPI app on the agent's image** (Harith's choice), started with another command
   (`python -m executor.main`), in its own Deployment with its own ServiceAccount. What it may change is limited twice:
   a Role in `opspilot-apps` that names the objects (`resourceNames`: the four Deployments, their HPAs, the `redis`
   StatefulSet), and a whitelist in code (three actions, their exact parameters, the same targets). Its code has its own
   small Kubernetes client with `patch`; the agent's read-only tool servers keep a client that can only `get`.
3. **Only the agent can ask, with a token.** Its NetworkPolicy admits the agent's pod (and Prometheus for `/metrics`),
   and every request carries a token from a Secret that Helm generates once and keeps across upgrades. Two locks
   because this one writes: a pod that slipped past the network rule still can't act.
4. **The same plan twice acts once.** Each action writes `opspilot.io/executed: <incident>/<plan id>` on the object it
   changes, in the same patch. A repeat (a retry after a lost answer, an agent restarted mid-step) finds it and answers
   "already done" without acting again: the idempotency key of the order API (1.4b), on a Kubernetes object.
5. **A rollback replaces the whole pod template** with the previous revision's (what `kubectl rollout undo` does), as
   a JSON patch `replace`. A merge patch would merge the container's environment list by name, and a variable that only
   the bad revision added (C05's switch) would stay. The previous revision is the ReplicaSet with the highest revision
   number below the current one; none (a Deployment never changed) is refused.
6. **A restart is a rolling restart** (the pod template's `restartedAt` annotation, as `kubectl rollout restart`):
   new pods come up and pass their readiness probe before the old ones go, so a restart never takes a service down.
   It needs `patch` on Deployments, not `delete` on pods, so the executor has no delete verb at all.
7. **The approve request only records the answer; a loop in the agent carries it out.** The graph stops before
   `execute` (a static breakpoint: `interrupt_before`). A `Remediator` thread in the agent continues each approved
   incident: `execute` calls the executor, then `verify_recovery` waits (LangGraph `interrupt()`, as the approval
   does) while the loop samples the shop every 15 s. Alerts that arrive meanwhile join the incident and route back to
   the step it waits at; they start no new look. The incident's lock is held only for each short step, never for the
   minutes of a recovery check, so the consumer is never blocked.
8. **Recovered = healthy for 3 minutes, within 10.** Healthy: the target's pods all ready (the executor reports its
   Deployment or StatefulSet), every affected service within the SLO (p95 < 300 ms, errors < 1 %; no traffic counts as
   within), and no consumer group of an affected service more than 50 messages behind (B3 lists consumer lag as a key
   signal; 50 messages clear well inside the saga's 30 s at the lab's rate). The same queries the investigation and
   the dashboard use. Held for 3 minutes (B5.2) → `resolved`; not held within 10 minutes of the action → `escalated`,
   a human takes over. The 3 minutes restart if the agent restarts (it keeps them in memory: the safe direction); the
   10 minutes count from the action's time in the checkpoint.
9. **The postmortem is a template, not the model.** Timeline, root cause with its cited evidence, impact, the fix and
   what came of it, follow-ups by action. Like the plan (ADR 0031 decision 1): no tokens, the same every time, every
   sentence traceable to a field. It is on the incident (REST, and GraphQL's `postmortem`). An incident whose plan was
   rejected, or that needed no action, gets none in this PR.
10. **Grading judges an executed plan by its diagnosis.** A fix that didn't take makes the incident `escalated`, but
    its diagnosis was concluded before the action; grading (ADR 0027) now reads it as diagnosed. Graded runs approve
    nothing, so no grade changes.

## Consequences
- Fix pull requests (`CODE_FIX_PR`, `CONFIG_FIX_PR`) are still only approved and recorded: 10.4 (PR C).
- Proven in CI by `deploy/k3s/executor-check.sh` on the shop: a real rollback of a crash-looping revision, a scale
  through the HPA's floor, a rolling restart, the refusals, a repeat that acts once, and the RBAC (what the executor
  may and may not do, and that the agent still writes nothing). The agent's side (execute → recovery → postmortem)
  is proven by tests with a fake executor and fake health. The phase's acceptance (C01, C05, C07 healthy again after an
  approval, end to end from the detector) needs a chaos run with the model on: Gemini quota, so asked for separately.
- Accepted risk: the floor raised by a scale stays until someone lowers it or Helm upgrades the release; the
  postmortem says so.

## Addendum 1 (2026-12-20): two fixes found before the acceptance run
Found by reading the recorded chaos runs before spending quota on the acceptance run, not by a failure.
1. **Scaling gives one pod more than run now** (decision 1). Under C07's load the autoscaler already runs inventory
   on 2 pods with a floor of 1 (all three recorded runs: `pods_before` 2). "The floor + 1" moved the floor to 2 and
   added no pod. The new floor is now `max(floor, pods running) + 1`, at most the HPA's maximum (3), so the fix adds
   the pod it promises; at the maximum it is refused (409). Still Harith's choice: the autoscaler's floor is raised,
   the replica count is left to the HPA.
2. **The recovery check reads the SLOs over the last 2 minutes** (decision 8). It used the dashboard's 5-minute
   rates. A rollback ends C05's errors, but a 5-minute error rate keeps showing them for 5 minutes. With the rollout
   (~1.5 min) and the 3-minute hold that comes to ~9.5 min, against the 10-minute deadline, so a fix that worked could
   be judged a failure. 2 minutes is 8 scrapes: short enough to see the end of a fault, long enough that one slow
   request doesn't start the 3 minutes over. The investigation and the dashboard keep 5 minutes (`slo_queries` makes
   both from one definition). The check no longer reads Jaeger, which it never needed.

## Addendum 2 (2026-12-20): the acceptance run (step 10.6)
Harith: "go" (2026-12-19) to an approve step in CI and one chaos run with Gemini on C01, C05 and C07.
1. **A stand-in for the admin** (`chaos/opspilot_chaos/remediation.py`) runs inside the chaos runner while a fault is
   in. It reads the agent's incidents through the front door and logs in as the demo admin, so the gateway checks the
   ADMIN role as it would for a person. It **approves** a plan that is one of the scenario's accepted remediations
   for its root service (the ground truth), and **rejects** every other plan, as a person who knew the answer would.
   It approves at most one plan per fault: a second rollback would put back the revision the first one replaced.
   The stand-in uses the ground truth, so the run tests the agent's plan and the executor, not a human's judgement.
2. **The fault stays in until the agent's verdict** (at most 30 minutes), then the runner takes it out as always. A
   recovery can only come from what the executor did. Whether the shop recovered is reported on the run's summary
   page and in each `CXX.json`, never a failure of the job: as with grading, a miss is a result.
3. **Three clusters, one scenario each**, from the chaos workflow's "remediate" button: C01 (a rollback), C05 (a
   rollback), C07 (a scale). Each gets the graded runs' 12 minutes of shopping first, because the detector raises
   the alarm.
4. **The incident's REST answer names its plan's id** (`plan_id`), so a client answers with the id it read instead
   of computing it. The dashboard's Approve button can use it too.
5. **The cluster's gateway is main's after #134** (image tag `sha-7d129e8`). The tag it had let anyone answer a
   plan. `executor-check.sh` step 7 proves the rule at the front door: no token 401, the viewer 403, the admin
   reaches the agent.

## Addendum 3 (2026-12-20): what the acceptance run showed, and three fixes
The run: [`chaos` 50613315292](https://github.com/HARITH935/OpsPilot/actions/runs/50613315292), results in
[`agent/results/remediate-2026-12-20`](../../agent/results/remediate-2026-12-20/README.md).
**2 of 3: the acceptance is missed and reported.** C01 and C05 were healthy again after the stand-in approved a
rollback (verdicts 290 s and 751 s after the fault); every link worked on a real cluster: the detector, the agent's
plan, an ADMIN's answer through the gateway, the executor's rollback, the recovery check, the postmortem. C07 got no
verdict: the agent never planned the scale. Its incident had opened on alarms before the fault and used its 3 looks
by 98 s into it, concluding "inventory-service, code_bug" from locking conflicts that were there before; the
stand-in rejected the fix PR, and later alarms named payment-service. A diagnosis miss, not a remediation one; it is
left to the diagnosis work (the graded runs show the same kind of miss), not patched for this scenario.
1. **An alarm that only repeats a fixed fault starts no look.** The detector scores the last 10 minutes, so it goes on
   alarming for up to 10 minutes after a fix. In C05 an alarm whose window (10:53:45–11:03:30) began before the
   verdict "recovered" (11:01:16) started a second look: 66 317 tokens spent on a fault that was gone, and the
   incident went from `resolved` back to `diagnosed`. Now, once the shop has recovered, an alarm whose window began
   before the verdict only joins the incident (`echo` in `investigation.py`). An alarm whose whole window is after the
   verdict is new trouble and gets a look as before.
2. **A later look that reaches the plan already carried out hands the incident to a human.** The same action again
   won't help: a second rollback would put back the revision the first one replaced, and an approval is given once.
   Before, such a look said "plan unchanged" and left the incident `diagnosed` with nobody acting. Now it is
   `escalated`, with the reason (carried out and recovered but the trouble is back, carried out without recovery, or
   approved but refused by the executor). Nothing is carried out twice.
3. **The Redis chart's `helm test` waits up to 30 s for Redis to answer.** Helm's `--wait` saw the `redis-control` pod
   ready a moment before its Service routed to it; the first three checks got "Connection refused" and the later
   ones passed. `agent-up.sh` stopped there, so C07's first attempt ran without an agent. The check itself is
   unchanged.

## Addendum 4 (2026-12-30): which plans the stand-in answers
The stand-in of addendum 2 answered an incident only if one of its alarms came after the fault went in. In C08 on 2026-12-29 (`chaos` 52558794181,
[results](../../agent/results/remediate-2026-12-29-c08-again/README.md)) the alarm came 78 s before the fault and the agent looked 85 s
after it. The plan was the accepted one and waited 27 minutes.

**Now** a look at a moment after the fault counts too. What it approves is unchanged: only an accepted remediation on the right service, once a
fault; everything else is rejected.

**This makes a pass possible that wasn't before,** so it was checked against all 19 repair runs so far: C08's is the only one with a plan it would
have answered differently. Whoever reads a later C08 result should know that this rule changed after a miss.
