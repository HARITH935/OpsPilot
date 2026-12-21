"""The postmortem (10.5, ADR 0032 decision 9): markdown written from the incident's own fields, not by the model.

Timeline, root cause with the evidence it cites, impact, the fix and what came of it, follow-ups by action. Every
sentence comes from a field anyone can look up in the incident, it costs no tokens, and the same incident always gives
the same text. Written after an approved plan was carried out (or couldn't be): `execute` → (`verify_recovery`) → here;
for a fix pull request (10.4) after the sandbox's verdict: `execute` → `verify_fix` (→ `execute` → `verify_fix`) → here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime

from app.investigation import Context
from app.remediation import FIX_ACTIONS
from app.state import IncidentState, TimelineEntry

# the timeline's lines worth repeating
STEPS = ("conclude", "plan", "human_approval", "execute", "verify_recovery", "verify_fix")

FOLLOW_UPS = {
    "ROLLBACK_DEPLOYMENT": "Find what the rolled-back revision changed and fix it before it is deployed again: the "
    "Deployment now runs the previous revision's pod template.",
    "SCALE_DEPLOYMENT": "Lower the raised floor again once the cause is understood (the autoscaler's minReplicas, or "
    "the replicas of a target without one); the next Helm upgrade resets it. Find why more pods were needed.",
    "RESTART_POD": "A restart relieves, it doesn't fix: find what built up (memory, connections) before it comes back.",
}
REVIEW = (  # 10.4: a fix pull request
    "Review the pull request like a stranger's change: the sandbox ran the service's unit and web tests, not the ones "
    "that need containers (Postgres, Kafka), and CI runs on it only once a human pushes to it. Until it is merged and "
    "released, the fault can come back."
)


def render(state: IncidentState) -> str:
    root, plan = state.root_cause, state.plan
    first = state.alerts[0].occurred_at if state.alerts else None
    lines = [f"# Postmortem: incident {state.incident_id}", "", f"**Outcome:** {_outcome(state)}", ""]

    lines += ["## Timeline (UTC)"]
    if first is not None:
        alarm = state.alerts[0].payload
        signals = ", ".join(s.feature for s in alarm.top_signals[:3])
        lines.append(f"- {_clock(first)} first alert: {alarm.service} ({signals})")
    lines += [
        f"- {_clock(e.at)} {e.step.replace('_', ' ')}: {_short(e.summary)}" for e in state.timeline if e.step in STEPS
    ]
    lines.append("")

    lines += ["## Root cause"]
    if root is None:
        lines.append("No root cause was concluded.")
    else:
        lines.append(f"{root.statement} ({root.root_service}, {root.category}, confidence {root.confidence:.2f})")
        cited = {e.data_ref: e for e in state.evidence}
        if root.supporting:
            lines += ["", "Evidence it rests on:"]
            for ref in root.supporting:
                item = cited.get(ref)
                text = (
                    f"{_short(item.summary)} (`{item.query.replace('`', chr(39))}`)"
                    if item
                    else "(not in the evidence)"
                )
                lines.append(f"- {ref}: {text}")
    lines.append("")

    lines += ["## Impact"]
    lines.append(f"- Services that alarmed: {', '.join(state.affected_services) or 'none recorded'}")
    if state.blast_radius:
        lines.append(f"- Blast radius (callers of the failing services): {', '.join(state.blast_radius)}")
    lines.append(f"- Alerts: {len(state.alerts)}, severity {state.severity or 'unknown'}")
    end = _recovered_at(state)
    if first is not None and end is not None:
        lines.append(f"- From the first alert to recovered: {_duration(end - first)}")
    lines.append("")

    lines += ["## Fix"]
    if plan is not None:
        lines.append(f"{plan.action} on {plan.target}, risk {plan.risk}. {plan.rationale}")
        if plan.action in FIX_ACTIONS:  # each attempt's lines since the plan: what was written, what the tests said
            since = max((i for i, e in enumerate(state.timeline) if e.step == "plan"), default=0)
            steps = ("human_approval", "execute", "verify_fix")
            entries = [e for e in state.timeline[since:] if e.step in steps]
        else:
            entries = [e for s in ("human_approval", "execute", "verify_recovery") if (e := _last(state, s))]
        lines += [f"- {e.step.replace('_', ' ')}: {_short(e.summary)}" for e in entries]
    lines.append("")

    lines += ["## Follow-ups"]
    fix = plan is not None and plan.action in FIX_ACTIONS
    if fix and state.pull_request:
        lines.append(f"- {state.pull_request}: {REVIEW}")
    elif fix and state.fix_passed:
        lines.append(
            f"- The fix passed its tests, but no pull request was opened (above says why): its files are in the "
            f"ConfigMap fix-{state.fix_id} in namespace opspilot-sandbox."
        )
    elif fix:
        lines.append("- Write the fix by hand: no fix the agent wrote passed the sandbox's tests (above), or none ran.")
    elif state.recovered is False:
        lines.append("- A human takes over: the action did not bring the shop back. Check the diagnosis first.")
    if plan is not None and plan.action in FOLLOW_UPS:
        lines.append(f"- {FOLLOW_UPS[plan.action]}")
    lines.append("- Compare the diagnosis with what fixing it showed; if it was wrong, write down the real cause.")
    return "\n".join(lines) + "\n"


def postmortem(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    text = render(state)
    entry = TimelineEntry(
        at=runtime.context.clock(), step="postmortem", summary=f"postmortem written ({text.count(chr(10))} lines)"
    )
    return {"postmortem": text, "step_count": 1, "timeline": [entry]}


def _outcome(state: IncidentState) -> str:
    plan = state.plan
    action = f"{plan.action} {plan.target}" if plan else "no action"
    if plan is not None and plan.action in FIX_ACTIONS:
        if state.pull_request:
            return f"escalated: a tested fix waits for a human's review ({state.pull_request})"
        if state.fix_passed:
            return f"escalated: {action}, the fix passed its tests but no pull request was opened"
        if state.fix_attempts == 0:
            return f"{action} was not carried out; escalated to a human"
        return f"escalated: {action}, no fix passed the sandbox's tests"
    if state.recovered:
        return f"resolved after {action}"
    if state.executed_at is None:
        return f"{action} was not carried out; escalated to a human"
    return f"escalated: {action} did not bring the shop back within 10 minutes"


def _recovered_at(state: IncidentState) -> datetime | None:
    entry = _last(state, "verify_recovery")
    return entry.at if entry is not None and state.recovered else None


def _last(state: IncidentState, step: str) -> TimelineEntry | None:
    return next((e for e in reversed(state.timeline) if e.step == step), None)


def _clock(at: datetime) -> str:
    return at.strftime("%H:%M:%S")


def _short(text: str, limit: int = 240) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1] + "…"


def _duration(span: Any) -> str:
    seconds = max(0, int(span.total_seconds()))
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"
