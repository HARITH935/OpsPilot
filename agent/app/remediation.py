"""From a diagnosis to a proposed fix, and the human's yes or no (Phase 10.1 + 10.2, ADR 0031):

    conclude → plan ─┬─ (nothing to approve: escalated, or NO_ACTION) ──────────→ END
                     └─ (an action) → human_approval (LangGraph interrupt) ─→ (approved) app/execution.py

`plan` is rules, not the LLM: a table from the diagnosed category to one action (B6's catalogue), and a risk score
anyone can recompute by hand. The same diagnosis always gives the same plan, it costs no tokens, and a test can
pin every row. The model's work stays in the diagnosis; what to DO about a diagnosis is policy.

Two facts come before the table (ADR 0043, app/facts.py): a dependency that is switched off is switched on again,
and trouble that began with a new revision is undone first; the lasting fix follows when the shop is healthy. "It
healed by itself" doesn't stop that once the alarms have come back after an earlier look said so (ADR 0045).

`human_approval` pauses the incident's thread with LangGraph's `interrupt()`: the checkpoint keeps the question until
an admin answers (POST /api/incidents/{id}/approve|reject) or a newer look replaces the plan. Nothing here changes the
cluster here: approving records the decision, and app/execution.py carries it out (10.3).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.facts import Rollout, fresh_rollout, stopped
from app.investigation import Context
from app.state import Hypothesis, IncidentState, RemediationPlan, TimelineEntry

Action = Literal["ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT", "CODE_FIX_PR", "CONFIG_FIX_PR", "NO_ACTION"]
Risk = Literal["low", "medium", "high"]
Decision = Literal["approved", "rejected"]
DECISIONS: tuple[str, ...] = get_args(Decision)


@dataclass(frozen=True)
class Rule:
    action: Action
    points: int  # how much change the action makes to a running system: 0 none, 1 small or reviewed, 2 big
    why: str  # one sentence: why this action answers this category


# B6's catalogue: the ground truth's category → the remediation a good answer names. One plan per incident; where B6
# lists two (C02: restart + fix PR) the plan is the lasting fix, and the rationale mentions the restart.
RULES: dict[str, Rule] = {
    "config_error": Rule(
        "ROLLBACK_DEPLOYMENT", 2, "a wrong setting came with a revision; the previous revision has the old value"
    ),
    "faulty_release": Rule("ROLLBACK_DEPLOYMENT", 2, "the trouble began with a new revision; the previous one worked"),
    "code_bug": Rule(
        "CODE_FIX_PR", 1, "the defect is in the code: only a fix lasts (a restart would only relieve it for a while)"
    ),
    "missing_index": Rule("CODE_FIX_PR", 1, "a migration that creates the index again fixes the slow queries"),
    "misconfigured_pool": Rule("CONFIG_FIX_PR", 1, "a larger pool is a setting in the service's configuration"),
    "slow_consumer": Rule("SCALE_DEPLOYMENT", 1, "more consumers share the topic's partitions and work off the lag"),
    "resource_saturation": Rule("SCALE_DEPLOYMENT", 1, "more replicas share the load the pods can't carry"),
    "dependency_down": Rule("SCALE_DEPLOYMENT", 1, "bring the missing dependency back up"),
    "network_latency": Rule("NO_ACTION", 0, "the slowness is in the network, outside what the shop can change"),
    "external_dependency": Rule("NO_ACTION", 0, "the failures come from an outside provider, not from the shop"),
    "transient": Rule("NO_ACTION", 0, "it healed by itself; a change now could only make it worse"),
}

# Faults inside a service, which a new revision may have brought: undone first if one did (ADR 0043). Not here: what
# lies outside the service (the network, a provider, a dependency) or is over already. config_error and faulty_release
# are rolled back anyway.
UNDO_FIRST = ("code_bug", "missing_index", "misconfigured_pool", "slow_consumer", "resource_saturation")

# What the action needs to know, never more: the executor (10.3) validates this again, and refuses what it doesn't know
PARAMS: dict[str, dict[str, object]] = {
    "ROLLBACK_DEPLOYMENT": {"to": "previous_revision"},
    "SCALE_DEPLOYMENT": {
        "by": 1
    },  # one more replica (from 0: one), within the deployment's limits: the executor clamps
    "RESTART_POD": {},
    "CODE_FIX_PR": {},
    "CONFIG_FIX_PR": {},
    "NO_ACTION": {},
}

FIX_ACTIONS = ("CODE_FIX_PR", "CONFIG_FIX_PR")  # a pull request, tested in the sandbox first (10.4, ADR 0033)

SHARED = ("api-gateway", "redis")  # everything goes through the gateway; redis is state: a mistake here costs more
SURE = 0.85  # below this the diagnosis, though confident enough to act on (0.7), adds a point of risk
WIDE = 3  # this many services in the blast radius add a point


def score(rule: Rule, root: Hypothesis, blast_radius: list[str]) -> tuple[Risk, list[str]]:
    """The risk, and what made it: the action's own points, plus one each for a diagnosis that isn't sure, a target
    everything depends on, and a wide blast radius. 0–1 low, 2 medium, 3 or more high. NO_ACTION changes nothing."""
    if rule.action == "NO_ACTION":
        return "low", []
    parts = [(f"{rule.action} +{rule.points}", rule.points)]
    if root.confidence < SURE:
        parts.append((f"confidence {root.confidence:.2f} < {SURE} +1", 1))
    if root.root_service in SHARED:
        parts.append((f"{root.root_service} is shared +1", 1))
    if len(blast_radius) >= WIDE:
        parts.append((f"{len(blast_radius)} services affected +1", 1))
    total = sum(points for _, points in parts)
    return ("low" if total <= 1 else "medium" if total == 2 else "high"), [text for text, _ in parts]


def propose(
    root: Hypothesis,
    blast_radius: list[str],
    down: Sequence[str] = (),
    rollout: Rollout | None = None,
    came_back: bool = False,
) -> RemediationPlan:
    """The plan for a diagnosis (pure: the same diagnosis and facts, the same plan). `down`: dependencies switched off
    (facts.stopped); `rollout`: the root service's newest revision, if it is a suspect (facts.fresh_rollout);
    `came_back`: the look before said "healed by itself", and alarms came after it (state.came_back)."""
    rule = RULES.get(root.category)
    if rule is None:  # the reasoning step only allows known categories; a new one without a rule must not guess
        return RemediationPlan(
            action="NO_ACTION",
            target=root.root_service,
            params={},
            risk="low",
            rationale=f"no rule for category {root.category!r}: a human decides",
        )
    if down:  # a fact, whatever the diagnosis named: nothing that needs it can be healthy before it runs
        rule = Rule("SCALE_DEPLOYMENT", 1, f"{down[0]} ran before the trouble and is now scaled to 0: bring it back")
        root = root.model_copy(update={"root_service": down[0]})
    elif rollout is not None and root.category in UNDO_FIRST:
        rule = Rule(
            "ROLLBACK_DEPLOYMENT", 2, f"{_began(rollout)}: undo it first. The lasting fix comes after: {rule.why}"
        )
    elif rollout is not None and root.category == "transient" and came_back:
        rule = Rule(
            "ROLLBACK_DEPLOYMENT",
            2,
            f"called healed by itself for the second time, but alarms came in between; {_began(rollout)}: undo it",
        )
    risk, why = score(rule, root, blast_radius)
    reasons = f" ({', '.join(why)})" if why else ""
    return RemediationPlan(
        action=rule.action,
        target=root.root_service,
        params=dict(PARAMS[rule.action]),
        risk=risk,
        rationale=f"{root.category}: {rule.why}. Risk {risk}{reasons}.",
    )


def _began(rollout: Rollout) -> str:
    what = f"{rollout.service}'s revision {rollout.revision} went out"
    if rollout.minutes >= 0:
        return f"{what} {rollout.minutes} min before the first alarm"
    # It can't have caused the first alarm, only a later one. Or it is somebody's repair: the admin has to know
    return f"{what} {-rollout.minutes} min AFTER the first alarm (check that it isn't somebody's repair)"


def plan_id(plan: RemediationPlan) -> str:
    """Names what an admin looked at: approving says "this plan", so a plan replaced meanwhile by a newer look is
    refused instead of approved blind. The risk and the rationale are words about it, not part of what runs."""
    body = json.dumps([plan.action, plan.target, plan.params], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def needs_approval(plan: RemediationPlan) -> bool:
    return plan.action != "NO_ACTION"


# ── Nodes ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def make_plan(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """After every look's conclusion. A diagnosis gets its plan (and, if it changes anything, a question for the
    admin). An escalation gets none: the agent has nothing it can stand behind, and the previous look's plan, if any,
    no longer is the newest conclusion. A look that arrives at the plan already decided doesn't ask again."""
    root = state.root_cause
    if state.status != "diagnosed" or root is None:
        return _step(runtime, "plan", "no plan: escalated to a human", plan=None, approval=None)
    radius = state.blast_radius or state.affected_services
    plan = propose(root, radius, stopped(state), fresh_rollout(state, root.root_service), state.came_back)
    decided = state.plan is not None and plan_id(state.plan) == plan_id(plan) and state.approval in DECISIONS
    approval = state.approval if decided else ("pending" if needs_approval(plan) else None)
    if plan.action == "NO_ACTION":
        summary = f"no action: {plan.rationale}"
    elif decided:
        summary = f"plan unchanged, already {approval}: {plan.action} {plan.target}"
    else:
        summary = (
            f"plan {plan_id(plan)}: {plan.action} {plan.target}, risk {plan.risk}; waiting for approval. "
            f"{plan.rationale}"
        )
    if decided and approval == "approved" and state.recovered is not None:
        # This plan was carried out and judged already (10.5), and a later look reaches it again: the trouble is back,
        # or never left. The same action again won't hold (a second rollback would even put the bad revision back), so
        # a human takes over instead of the incident sitting "diagnosed" (10.6, ADR 0032 addendum 3)
        if plan.action in FIX_ACTIONS:  # 10.4: the fix ended in a pull request, or in none
            how = (
                f"has its pull request already ({state.pull_request})"
                if state.pull_request
                else "was tried already and no pull request came of it"
            )
        elif state.executed_at is None:
            how = "was approved already but couldn't be carried out"
        elif state.recovered:
            how = "was carried out already and the shop recovered, but the trouble is back"
        else:
            how = "was carried out already and the shop didn't recover"
        summary = f"plan unchanged: {plan.action} {plan.target} {how}; a human takes over"
        return _step(runtime, "plan", summary, plan=plan, approval=approval, status="escalated")
    if decided:
        return _step(runtime, "plan", summary, plan=plan, approval=approval)
    # A new plan starts its own cycle (10.3): an earlier plan's action and its outcome don't stand for this one
    fresh = {
        "executed_at": None,
        "recovered": None,
        "fix_attempts": 0,
        "fix_id": "",
        "fix_note": "",
        "fix_passed": False,
    }
    return _step(runtime, "plan", summary, plan=plan, approval=approval, **fresh)


def after_plan(state: IncidentState) -> str:
    return "human_approval" if state.approval == "pending" else "end"


def human_approval(state: IncidentState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Pauses until an admin answers. LangGraph runs this node again from its top when the answer comes: everything
    before `interrupt()` must be safe to repeat (it only reads), and `interrupt()` then returns the answer."""
    plan = state.plan
    if plan is None:  # after_plan sends only plans here: this would be a bug
        raise RuntimeError("human_approval reached without a plan")
    answer = interrupt(
        {
            "incident_id": state.incident_id,
            "plan_id": plan_id(plan),
            "action": plan.action,
            "target": plan.target,
            "risk": plan.risk,
            "rationale": plan.rationale,
        }
    )
    decision, by = answer["decision"], answer["by"]
    if decision not in DECISIONS:
        raise ValueError(f"unknown decision {decision!r}")
    return _step(runtime, "human_approval", f"{decision} by {by}: {plan.action} {plan.target}", approval=decision)


def _step(runtime: Runtime[Context], step: str, summary: str, **update: Any) -> dict[str, Any]:
    entry = TimelineEntry(at=runtime.context.clock(), step=step, summary=summary[:1000])
    return {**update, "step_count": 1, "timeline": [entry]}
