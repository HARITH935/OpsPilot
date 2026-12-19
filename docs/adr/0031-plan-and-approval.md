# ADR 0031 — Phase 10: a rule-based plan, an approval the checkpoint holds, an executor of its own

- **Status:** Accepted (Harith, 2026-12-18: three PRs for Phase 10; "Executor as a separate Deployment"; the gateway
  enforces ADMIN, as recommended). Decision 3 (how `SCALE_DEPLOYMENT` meets the HPA) is open and is settled before PR B.
- **Date:** 2026-12-18
- **Builds on:** Part B §B5.1–B5.4, §B10, CLAUDE.md §9 (approval always; read-only agent; only the executor writes)
- **Changes:** adds `plan` and `human_approval` after `conclude` in §B5.2's graph (as drawn there); adds two REST
  endpoints to the agent and an ADMIN rule for `/api/incidents/**` writes to the gateway

## Context
Phase 9 ends at `conclude`: a diagnosed root cause, or an escalation. Phase 10 turns a diagnosis into a proposed
action and, only after a human says yes, into a change. It is split in three PRs: **A** the plan and the approval
(10.1 + 10.2), **B** the executor, recovery check and postmortem (10.3 + 10.5), **C** fix pull requests (10.4).
This ADR covers A and fixes the shape B needs.

## Decisions
1. **The plan is rules, not the LLM.** `app/remediation.py` maps the diagnosed category to one action (a table
   pinned by a test against every chaos scenario's accepted remediations, B6). The same diagnosis always gives the
   same plan, it costs no tokens, and a wrong plan is a wrong table row, which a test can show. The model's job
   stays the diagnosis. Limits, stated plainly: the table does not check that a previous revision exists (the
   executor will refuse and say so), and one plan per incident means C02's "restart + fix PR" is the fix PR, with the
   restart named in the rationale.
2. **Risk is a score anyone can redo.** The action's own points (rollback 2; scale, restart and a fix PR 1; no action
   0) plus one each for confidence under 0.85, a shared target (`api-gateway`, `redis`) and three or more services in
   the blast radius. 0–1 low, 2 medium, 3+ high. The factors are written into the plan's rationale.
3. **The approval is a LangGraph `interrupt()`**, as B5.2 says: the checkpoint (Postgres) holds the question, so a pod
   restart loses nothing (a CI test restarts it). `NO_ACTION` and escalations have nothing to approve and end.
4. **A paused incident stays paused.** Measured, not assumed: a new input on a paused thread starts a run at START and
   drops the pending question. The detector alarms again and again while an incident waits, so `triage` now sends a
   run on to `human_approval` when `approval == "pending"` and nothing new calls for a look. Only a new look replaces
   the plan, and it asks again if the plan differs. A look that concludes the very plan already answered doesn't ask
   twice.
5. **An answer names the plan it saw.** The body carries `plan_id` (a hash of action, target and params: not of
   the words about them). A different current plan is refused with 409, never approved blind. Also 409: nothing waiting,
   or the incident's run is busy for more than 2 s; 404: no such incident.
6. **One run at a time per incident** (a lock in the handler): the consumer's alert and an admin's answer write the
   same checkpoint.
7. **ADMIN is enforced by the gateway**: reads of `/api/incidents/**` stay open, any other method needs ADMIN (the
   pattern `/api/products/**` already has; no new library). The agent accepts requests only from the gateway and
   Prometheus (its NetworkPolicy). It records who answered from the `sub` of the forwarded token **without checking the
   signature**: the name is a record for people, never what decides. Not chosen: verifying the JWT in the agent
   (PyJWT + `cryptography`, a new dependency, for a check the gateway has already done).
   Accepted risk: Prometheus could reach the endpoint and so could answer as "admin"; it is a scrape target we run.
8. **The executor will be a separate Deployment** with its own ServiceAccount (PR B). A pod has one ServiceAccount, and
   the agent's is read-only (§9). The executor accepts only a whitelisted action on `opspilot-apps`, from the agent.

## Consequences
- Every incident with a conclusion now ends with a `plan` step (and `human_approval` once answered). Things that took
  `conclude` for the last step were changed: three cluster checks (`agent-check.sh`, `investigation-check.sh`), the
  tracing test (a waiting `human_approval` has a span but no timeline entry yet) and the cassette comparison, which
  ignores the two new steps because CI recorded those cassettes in Phase 9.
- Approving changes nothing in the cluster until PR B.
- Not proven locally: the gateway's new test (needs Docker for Redis) and the Postgres restart test run in CI.
