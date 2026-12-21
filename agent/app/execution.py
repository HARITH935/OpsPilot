"""After an admin's yes: carry the plan out, then wait for the shop to recover (10.3 + 10.5, ADR 0032), or, for a fix
pull request, for the sandbox's tests (10.4, ADR 0033).

    human_approval ─┬─ (approved, an action the executor knows) → ‖ execute ─┬─ (done) → verify_recovery → postmortem
                    │                                                         └─ (not done) ──────────────→ postmortem
                    ├─ (approved, a fix pull request) → ‖ execute ─┬─ (sandbox started) → verify_fix ─┬→ postmortem
                    │               ↑                               └─ (no fix written) ──────────────│→ postmortem
                    │               └──────────── (the tests failed, first attempt) ←─────────────────┘
                    └─ (rejected) → END

‖ is a stop the graph makes by itself (`interrupt_before=["execute"]`): the approve request ends there, within the
gateway's 3 seconds, and the agent's Remediator thread (app/recovery.py) continues the run. `verify_recovery` and
`verify_fix` then wait with `interrupt()`, as the approval does, while the Remediator samples the shop or asks the
executor how the tests stand; its verdict is the answer that resumes them. Alerts that arrive meanwhile join the
incident and go back to the step it waits at (graph._after_triage).

A fix pull request ends the incident `escalated` either way: a pull request changes nothing until a human reviews and
merges it (auto-merge is forbidden), and without one a human writes the fix.
"""

from __future__ import annotations

import hashlib
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.executor_client import Done
from app.fixer import ATTEMPTS, FixNotWritten, note
from app.investigation import Context
from app.remediation import FIX_ACTIONS, plan_id
from app.state import IncidentState, RemediationPlan, TimelineEntry

EXECUTABLE = ("ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT")  # what the executor carries out


def remediating(state: IncidentState) -> str | None:
    """The step an approved plan still waits at ("execute", "verify_recovery" or "verify_fix"), or None: nothing
    approved to carry out, or its outcome is known (`recovered` set: recovered, not recovered, never carried out, or a
    fix pull request's end)."""
    plan = state.plan
    if state.approval != "approved" or plan is None or state.recovered is not None:
        return None
    if plan.action in EXECUTABLE:
        return "execute" if state.executed_at is None else "verify_recovery"
    if plan.action in FIX_ACTIONS:
        return "execute" if state.executed_at is None else "verify_fix"
    return None


def after_approval(state: IncidentState) -> str:
    return "execute" if remediating(state) == "execute" else "end"


def fix_id(plan: RemediationPlan, attempt: int) -> str:
    """The sandbox run's id at the executor: the plan's own id first, then one derived from it (12 hex digits, as the
    executor wants). The same plan and attempt always give the same id, so a repeated request starts nothing new."""
    first = plan_id(plan)
    return first if attempt == 1 else hashlib.sha256(f"{first}:{attempt}".encode()).hexdigest()[:12]


def execute(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Asks the executor to carry out the approved plan. Done (or found done already: the same plan twice acts once) →
    the recovery check counts from now. Not done → the incident goes to a human, and the postmortem says why."""
    plan = state.plan
    if plan is None:  # remediating() only sends approved plans here: this would be a bug
        raise RuntimeError("execute reached without a plan")
    if plan.action in FIX_ACTIONS:
        return _start_fix(state, plan, runtime)
    executor = runtime.context.executor
    now = runtime.context.clock()
    done = executor.act(state.incident_id, plan_id(plan), plan) if executor else Done(False, "no executor here")
    if done.ok:
        return _step(runtime, "execute", f"{plan.action} {plan.target}: {done.summary}", executed_at=now)
    return _not_done(runtime, done.summary)


def _start_fix(state: IncidentState, plan: RemediationPlan, runtime: Runtime[Context]) -> dict[str, Any]:
    """Writes the fix (the model, app/fixer.py) and starts its test run in the sandbox. Run again after a crash, it
    asks the same questions (answered from the LLM cache, at no cost) and the executor finds the run it started."""
    context = runtime.context
    if context.executor is None or context.fixer is None:
        return _not_done(runtime, "no executor or no fix writer here (a model and the sandbox's commit)")
    attempt = state.fix_attempts + 1
    try:
        draft = context.fixer.write(state)
    except FixNotWritten as e:
        return _not_done(
            runtime, f"no fix written (attempt {attempt} of {ATTEMPTS}): {e}", token_usage=state.token_usage + e.tokens
        )
    tokens = state.token_usage + draft.tokens
    fid = fix_id(plan, attempt)
    run = context.executor.start_fix(state.incident_id, fid, plan, draft)
    if run.state == "refused":
        return _not_done(runtime, f"the sandbox wasn't started: {run.summary}", token_usage=tokens)
    paths = ", ".join(p.rsplit("/", 1)[-1] for p in sorted(draft.files))
    return _step(
        runtime,
        "execute",
        f'fix {fid} (attempt {attempt} of {ATTEMPTS}): "{draft.title}", changes {paths}; testing it in the sandbox',
        executed_at=context.clock(),
        fix_attempts=attempt,
        fix_id=fid,
        fix_note=draft.diff,  # kept for a second attempt, should the tests fail
        token_usage=tokens,
    )


def _not_done(runtime: Runtime[Context], why: str, **update: Any) -> dict[str, Any]:
    return _step(
        runtime, "execute", f"not carried out: {why}; a human takes over", recovered=False, status="escalated", **update
    )


def after_execute(state: IncidentState) -> str:
    if state.recovered is not None:
        return "postmortem"
    plan = state.plan
    return "verify_fix" if plan is not None and plan.action in FIX_ACTIONS else "verify_recovery"


def verify_recovery(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Waits for the Remediator's verdict: healthy for 3 minutes (recovered → resolved), or not within 10 minutes of the
    action (→ escalated). Runs again from its top when the verdict comes; nothing before `interrupt()` writes."""
    plan = state.plan
    if plan is None or state.executed_at is None:
        raise RuntimeError("verify_recovery reached before anything was carried out")
    verdict = interrupt(
        {"incident_id": state.incident_id, "target": plan.target, "since": state.executed_at.isoformat()}
    )
    recovered, summary = bool(verdict["recovered"]), str(verdict["summary"])
    words = "recovered" if recovered else "not recovered within 10 min of the action; a human takes over"
    return _step(
        runtime,
        "verify_recovery",
        f"{words}: {summary}",
        recovered=recovered,
        status="resolved" if recovered else "escalated",
    )


def verify_fix(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Waits for the sandbox's verdict (the Remediator asks the executor). Passed: the executor opens the pull request,
    and a human reviews it. Failed on the first attempt: back to `execute`, which writes the fix again, told what
    failed. Failed again: a human writes the fix. Either end is `escalated` (nothing in the shop changed yet)."""
    if state.executed_at is None or not state.fix_id:
        raise RuntimeError("verify_fix reached before a fix was started")
    verdict = interrupt({"incident_id": state.incident_id, "fix_id": state.fix_id})
    result, summary = str(verdict["state"]), str(verdict["summary"])
    link = str(verdict.get("pull_request") or "")
    if result in ("passed", "opened"):
        words = f"pull request {link} for a human to review" if link else "tested, but no pull request"
        return _step(
            runtime,
            "verify_fix",
            f"the fix passed its tests: {words}. {summary}",
            recovered=False,  # the outcome is known; only a human's merge (and a release) can bring the shop back
            fix_passed=True,
            pull_request=link,
            status="escalated",
        )
    if state.fix_attempts < ATTEMPTS:
        return _step(
            runtime,
            "verify_fix",
            f"the fix failed its tests (attempt {state.fix_attempts} of {ATTEMPTS}), writing it again: {summary}",
            executed_at=None,  # → execute: remediating() sends the run back there
            fix_note=note(state.fix_note, summary),
        )
    return _step(
        runtime,
        "verify_fix",
        f"the fix failed its tests again; a human takes over: {summary}",
        recovered=False,
        status="escalated",
    )


def after_verify_fix(state: IncidentState) -> str:
    return "postmortem" if state.recovered is not None else "execute"


def _step(runtime: Runtime[Context], step: str, summary: str, **update: Any) -> dict[str, Any]:
    entry = TimelineEntry(at=runtime.context.clock(), step=step, summary=summary[:1000])
    return {**update, "step_count": 1, "timeline": [entry]}
