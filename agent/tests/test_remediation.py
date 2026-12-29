"""The plan and the admin's yes or no (app/remediation.py, steps 10.1 + 10.2, ADR 0031): the rules pinned row by row,
the risk score by hand, and the real graph paused at its question with an in-memory checkpointer."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import make_alert
from langgraph.checkpoint.memory import InMemorySaver

from app.graph import build_graph, config, current, resume_approval, run_alert, serializer, waiting_for_approval
from app.investigation import Context
from app.reasoning import CATEGORIES
from app.remediation import RULES, plan_id, propose, score
from app.state import Hypothesis, IncidentState

SCENARIOS = Path(__file__).parents[2] / "chaos" / "scenarios"


def claim(service: str = "order-service", category: str = "faulty_release", confidence: float = 0.9) -> Hypothesis:
    return Hypothesis(
        id="h1",
        statement="because",
        root_service=service,
        category=category,
        confidence=confidence,
        supporting=["metrics:1"],
        contradicting=[],
    )


# ── The rules ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_every_category_the_model_may_name_has_a_rule() -> None:
    """A category added to reasoning.CATEGORIES without a rule would silently become "a human decides"."""
    assert set(RULES) == set(CATEGORIES)


def scenario_truths() -> list[tuple[str, str, list[str]]]:
    rows = []
    for path in sorted(SCENARIOS.glob("C*.yaml")):
        text = path.read_text(encoding="utf-8")
        category = re.search(r"^  category: (\w+)", text, re.MULTILINE)
        accepted = re.search(r"^  remediation: \[([A-Z_, ]+)\]", text, re.MULTILINE)
        assert category and accepted, path
        rows.append((path.stem, category.group(1), [a.strip() for a in accepted.group(1).split(",")]))
    return rows


@pytest.mark.skipif(not SCENARIOS.is_dir(), reason="the chaos scenarios are not beside the agent")
@pytest.mark.parametrize(("scenario", "category", "accepted"), scenario_truths())
def test_each_chaos_scenarios_category_gets_a_plan_its_ground_truth_accepts(
    scenario: str, category: str, accepted: list[str]
) -> None:
    """The table alone, without a new revision as a suspect (test_facts.py: with one)."""
    action = propose(claim(category=category), ["order-service"]).action
    if scenario == "C07":  # more readers help a slow consumer in general; here even three don't keep up (ADR 0044)
        assert action == "SCALE_DEPLOYMENT" and accepted == ["ROLLBACK_DEPLOYMENT"]
        return
    assert action in accepted, scenario


def test_a_plan_targets_the_root_service_and_says_why() -> None:
    plan = propose(claim("payment-service", "config_error"), ["payment-service"])
    assert (plan.action, plan.target, plan.params) == (
        "ROLLBACK_DEPLOYMENT",
        "payment-service",
        {"to": "previous_revision"},
    )
    assert plan.rationale.startswith("config_error: ") and "Risk medium" in plan.rationale


def test_a_category_without_a_rule_is_left_to_a_human() -> None:
    plan = propose(claim(category="aliens"), [])
    assert plan.action == "NO_ACTION" and "no rule for category 'aliens'" in plan.rationale


# ── The risk ────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("category", "service", "confidence", "radius", "risk"),
    [
        ("slow_consumer", "inventory-service", 0.9, 1, "low"),  # a scale-up: 1
        ("slow_consumer", "inventory-service", 0.75, 1, "medium"),  # + not sure
        ("faulty_release", "order-service", 0.9, 1, "medium"),  # a rollback: 2
        ("faulty_release", "order-service", 0.75, 1, "high"),  # + not sure
        ("faulty_release", "order-service", 0.9, 3, "high"),  # + wide
        ("config_error", "api-gateway", 0.9, 1, "high"),  # + shared: everything goes through it
        ("dependency_down", "redis", 0.9, 1, "medium"),  # a scale-up (1) + shared
        ("code_bug", "inventory-service", 0.9, 1, "low"),  # a pull request changes nothing until merged
        ("transient", "api-gateway", 0.5, 5, "low"),  # nothing is changed, whatever the rest says
    ],
)
def test_risk_is_the_actions_points_plus_one_each_for_doubt_sharing_and_width(
    category: str, service: str, confidence: float, radius: int, risk: str
) -> None:
    got, why = score(RULES[category], claim(service, category, confidence), ["s"] * radius)
    assert got == risk, why


# ── The plan's name ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_plans_id_follows_what_would_run_not_the_words_about_it() -> None:
    a = propose(claim(confidence=0.9), ["order-service"])
    b = propose(claim(confidence=0.75), ["order-service", "a", "b"])  # another risk and rationale, the same action
    assert plan_id(a) == plan_id(b)
    assert plan_id(a) != plan_id(propose(claim("payment-service"), []))  # another target
    assert plan_id(a) != plan_id(propose(claim(category="slow_consumer"), []))  # another action


# ── The graph: plan, pause, answer ──────────────────────────────────────────────────────────────────────────────────
INCIDENT = "inc-1"


@pytest.fixture
def graph():  # type: ignore[no-untyped-def]
    return build_graph(InMemorySaver(serde=serializer()))


def conclude(graph: Any, root: Hypothesis | None, status: str = "diagnosed") -> IncidentState:
    """Runs the graph from where `conclude` ends: the state an investigation leaves, and what follows it."""
    values: dict[str, Any] = {
        "incident_id": INCIDENT,
        "alerts": [make_alert("e1", root.root_service if root else "order-service")],
        "status": status,
        "root_cause": root,
        "affected_services": [root.root_service] if root else [],
    }
    graph.update_state(config(INCIDENT), values, as_node="conclude")
    graph.invoke(None, config(INCIDENT), context=Context())
    return current(graph, INCIDENT)


def test_a_diagnosis_with_an_action_waits_for_an_admin(graph) -> None:  # type: ignore[no-untyped-def]
    state = conclude(graph, claim())
    assert state.plan is not None and state.plan.action == "ROLLBACK_DEPLOYMENT"
    assert state.approval == "pending" and waiting_for_approval(graph, INCIDENT)
    assert [e.step for e in state.timeline] == ["plan"]
    assert f"plan {plan_id(state.plan)}: ROLLBACK_DEPLOYMENT order-service, risk medium; waiting for approval" in (
        state.timeline[0].summary
    )


def test_approving_records_who_and_ends_the_wait(graph) -> None:  # type: ignore[no-untyped-def]
    conclude(graph, claim())
    state = resume_approval(graph, INCIDENT, "approved", "github:alice")
    assert state.approval == "approved" and not waiting_for_approval(graph, INCIDENT)
    assert state.timeline[-1].step == "human_approval"
    assert state.timeline[-1].summary == "approved by github:alice: ROLLBACK_DEPLOYMENT order-service"


def test_rejecting_is_kept_too(graph) -> None:  # type: ignore[no-untyped-def]
    conclude(graph, claim())
    state = resume_approval(graph, INCIDENT, "rejected", "github:alice")
    assert state.approval == "rejected" and state.plan is not None  # the plan stays: what was turned down
    assert state.timeline[-1].summary.startswith("rejected by github:alice")


def test_nothing_waits_when_there_is_nothing_to_change(graph) -> None:  # type: ignore[no-untyped-def]
    state = conclude(graph, claim(category="transient"))
    assert state.plan is not None and state.plan.action == "NO_ACTION"
    assert state.approval is None and not waiting_for_approval(graph, INCIDENT)
    assert state.timeline[-1].summary.startswith("no action: transient: ")


def test_an_escalation_has_no_plan(graph) -> None:  # type: ignore[no-untyped-def]
    state = conclude(graph, None, status="escalated")
    assert state.plan is None and state.approval is None and not waiting_for_approval(graph, INCIDENT)
    assert state.timeline[-1].summary == "no plan: escalated to a human"


def test_one_more_alarm_of_the_same_trouble_leaves_the_question_standing(graph) -> None:  # type: ignore[no-untyped-def]
    """The detector keeps alarming while an incident waits. A run that began at START and ended at END would drop the
    paused question (found by experiment: LangGraph starts afresh on a new input): so the run goes back to it."""
    asked = conclude(graph, claim())
    state = run_alert(graph, INCIDENT, make_alert("e2", "order-service", at=timedelta(seconds=15)))
    assert [a.event_id for a in state.alerts] == ["e1", "e2"]
    assert waiting_for_approval(graph, INCIDENT) and state.approval == "pending"
    assert state.plan == asked.plan
    done = resume_approval(graph, INCIDENT, "approved", "github:alice")  # and it can still be answered
    assert done.approval == "approved"


def test_a_decided_plan_is_not_asked_again_by_a_look_that_reaches_it_too(graph) -> None:  # type: ignore[no-untyped-def]
    conclude(graph, claim())
    resume_approval(graph, INCIDENT, "approved", "github:alice")
    state = conclude(graph, claim())  # the next look concludes the same
    assert state.approval == "approved" and not waiting_for_approval(graph, INCIDENT)
    assert state.timeline[-1].summary == "plan unchanged, already approved: ROLLBACK_DEPLOYMENT order-service"


def test_a_look_that_concludes_something_else_asks_again_and_the_old_answer_no_longer_fits(graph) -> None:  # type: ignore[no-untyped-def]
    first = conclude(graph, claim())
    assert first.plan is not None
    state = conclude(graph, claim(category="slow_consumer"))
    assert state.plan is not None and state.plan.action == "SCALE_DEPLOYMENT"
    assert plan_id(state.plan) != plan_id(first.plan)
    assert state.approval == "pending" and waiting_for_approval(graph, INCIDENT)


def test_an_unknown_decision_is_refused(graph) -> None:  # type: ignore[no-untyped-def]
    conclude(graph, claim())
    with pytest.raises(ValueError, match="unknown decision 'maybe'"):
        resume_approval(graph, INCIDENT, "maybe", "github:alice")
