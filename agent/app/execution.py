"""After an admin's yes: carry the plan out, then wait for the shop to recover (10.3 + 10.5, ADR 0032).

    human_approval ─┬─ (approved, an action the executor knows) → ‖ execute ─┬─ (done) → verify_recovery → postmortem
                    │                                                         └─ (not done) ──────────────→ postmortem
                    └─ (rejected; or a fix pull request: 10.4) → END

‖ is a stop the graph makes by itself (`interrupt_before=["execute"]`): the approve request ends there, within the
gateway's 3 seconds, and the agent's Remediator thread (app/recovery.py) continues the run. `verify_recovery` then
waits with `interrupt()`, as the approval does, while the Remediator samples the shop; its verdict is the answer that
resumes it. Alerts that arrive meanwhile join the incident and go back to the step it waits at (graph._after_triage).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.executor_client import Done
from app.investigation import Context
from app.remediation import plan_id
from app.state import IncidentState, TimelineEntry

EXECUTABLE = ("ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT")  # what the executor carries out


def remediating(state: IncidentState) -> str | None:
    """The step an approved plan still waits at ("execute" or "verify_recovery"), or None: nothing approved to carry
    out, or its outcome is known (`recovered` set: recovered, not recovered, or never carried out)."""
    plan = state.plan
    if state.approval != "approved" or plan is None or plan.action not in EXECUTABLE or state.recovered is not None:
        return None
    return "execute" if state.executed_at is None else "verify_recovery"


def after_approval(state: IncidentState) -> str:
    return "execute" if remediating(state) == "execute" else "end"


def execute(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Asks the executor to carry out the approved plan. Done (or found done already: the same plan twice acts once) →
    the recovery check counts from now. Not done → the incident goes to a human, and the postmortem says why."""
    plan = state.plan
    if plan is None:  # remediating() only sends approved plans here: this would be a bug
        raise RuntimeError("execute reached without a plan")
    executor = runtime.context.executor
    now = runtime.context.clock()
    done = executor.act(state.incident_id, plan_id(plan), plan) if executor else Done(False, "no executor here")
    if done.ok:
        return _step(runtime, "execute", f"{plan.action} {plan.target}: {done.summary}", executed_at=now)
    return _step(
        runtime,
        "execute",
        f"not carried out: {done.summary}; a human takes over",
        recovered=False,
        status="escalated",
    )


def after_execute(state: IncidentState) -> str:
    return "verify_recovery" if state.recovered is None else "postmortem"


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


def _step(runtime: Runtime[Context], step: str, summary: str, **update: Any) -> dict[str, Any]:
    entry = TimelineEntry(at=runtime.context.clock(), step=step, summary=summary[:1000])
    return {**update, "step_count": 1, "timeline": [entry]}
