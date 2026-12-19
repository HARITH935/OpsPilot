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
