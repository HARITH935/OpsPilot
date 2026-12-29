"""The two facts code reads in the evidence (app/facts.py, ADR 0043) and the plans they lead to (also ADR 0045). The
cases where a rollback would do harm matter most: an undo, a restart, an old release, a change made after the alarms."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_mcp_servers import answer, call, made, replicaset
from test_remediation import INCIDENT, SCENARIOS, claim, scenario_truths

from app.comparison import MEASURES
from app.facts import Rollout, fresh_rollout, stopped
from app.graph import build_graph, config, current, serializer
from app.investigation import Context, ref_of
from app.reasoning import _categories, categories_for
from app.remediation import propose
from app.state import Evidence, IncidentState, add_evidence
from mcp_servers import kubernetes
from mcp_servers.common import Replay

SERVICE = "inventory-service"
ENV = ["env CONSUMER_DELAY: 0 → 500"]


def item(query: str, detail: object, ref: str = "changes:1") -> Evidence:
    text = detail if isinstance(detail, str) else json.dumps(detail)
    return Evidence(source="changes", summary="s", query=query, data_ref=ref, timestamp=T0, detail=text)


def stamp(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def history(
    began: float = -2, older: float = -300, changes: list[str] = ENV, service: str = SERVICE, ref: str = "changes:1"
) -> Evidence:
    """A rollout's evidence: the newest revision began this many minutes from the first alarm (T0)."""
    revisions = [
        {"revision": 4, "created": stamp(began), "changes": changes},
        {"revision": 3, "created": stamp(older), "changes": []},
    ]
    query = f'kubernetes.rollout_history({{"deployment": "{service}"}})'
    return item(query, {"deployment": service, "revision": 4, "revisions": revisions}, ref)


def pods_wanted(now: float | None, before: float | None, kind: str = "statefulset", name: str = "redis") -> Evidence:
    wanted = next(m for m in MEASURES if m.what == "pods wanted")
    values = {"now": now, "before": before}
    series = [{"labels": {kind: name, "when": w}, "last": v} for w, v in values.items() if v is not None]
    return item(f'prometheus.query_promql({{"query": "{wanted.query}"}})', {"series": series}, "metrics:1")


def incident(*evidence: Evidence, alarms: tuple[float, ...] = (0,), **more: Any) -> IncidentState:
    alerts = [make_alert(f"e{n}", SERVICE, at=timedelta(minutes=m)) for n, m in enumerate(alarms)]
    return IncidentState(incident_id="i", alerts=alerts, evidence=list(evidence), **more)


# ── A dependency that is switched off ───────────────────────────────────────────────────────────────────────────────
def test_a_statefulset_scaled_to_0_since_the_trouble_is_stopped() -> None:
    assert stopped(incident(pods_wanted(0, 1))) == ["redis"]


@pytest.mark.parametrize(
    "evidence",
    [
        pods_wanted(1, 1),
        pods_wanted(0, 0),  # off before the trouble too: not what changed
        pods_wanted(0, None),  # nobody knows what it was before
        pods_wanted(None, 1),  # no answer about now
        pods_wanted(0, 1, "deployment", "order-service"),  # its autoscaler is off at 0: a scale would not start it
        item('prometheus.query_promql({"query": "kube_statefulset_replicas"})', "no answer: timeout"),
    ],
    ids=["runs", "was off", "before unknown", "now unknown", "a Deployment", "no answer"],
)
def test_nothing_else_is_stopped(evidence: Evidence) -> None:
    assert stopped(incident(evidence)) == []


def test_only_the_newest_look_counts() -> None:
    """Redis was off at the first look and is back at the second."""
    assert stopped(incident(pods_wanted(0, 1), look_evidence=1)) == []
    assert fresh_rollout(incident(history(), look_evidence=1), SERVICE) is None


def test_a_second_look_at_the_same_moment_still_knows_the_facts() -> None:
    """C02 on 2026-12-29: inventory-service alarmed in the same poll as the first look's alerts. The second look asked
    the same questions about the same moment, its answers were left out as already there, and the plan was a scale."""

    def seen_at(asked: Evidence) -> Evidence:
        return asked.model_copy(update={"data_ref": ref_of(asked.source, asked.query, T0)})

    first = [seen_at(history()), seen_at(pods_wanted(0, 1))]
    again = incident(*add_evidence(first, first), look_evidence=2, look_at=T0)
    assert fresh_rollout(again, SERVICE) == Rollout(SERVICE, 4, 2) and stopped(again) == ["redis"]

    later = incident(*first, look_evidence=2, look_at=T0 + timedelta(minutes=5))
    assert fresh_rollout(later, SERVICE) is None and stopped(later) == []  # an earlier moment's answers


@pytest.mark.parametrize("category", ["dependency_down", "code_bug", "config_error"])
def test_what_is_switched_off_is_brought_back_whatever_the_diagnosis_named(category: str) -> None:
    """Graded runs of 2026-12-25 and 2026-12-28: "Redis is down", root service inventory-service."""
    plan = propose(claim(SERVICE, category), [SERVICE], ["redis"], Rollout(SERVICE, 4, 2))
    assert (plan.action, plan.target, plan.params) == ("SCALE_DEPLOYMENT", "redis", {"by": 1})
    assert plan.risk == "medium" and "redis is shared +1" in plan.rationale  # judged by its target
    assert "redis ran before the trouble and is now scaled to 0: bring it back" in plan.rationale


def test_healed_by_itself_is_not_offered_while_a_dependency_is_off() -> None:
    off, runs = incident(pods_wanted(0, 1)), incident(pods_wanted(1, 1))
    assert "transient" not in categories_for(off) and "transient" in categories_for(runs)
    assert "Scaled to 0 now, and running before the trouble: redis." in _categories(off)
    assert "(Not offered" not in _categories(runs)  # the prompt stays what it was


# ── A new revision just before the trouble ──────────────────────────────────────────────────────────────────────────
def test_a_revision_just_before_the_first_alarm_is_a_suspect() -> None:
    assert fresh_rollout(incident(history(began=-2)), SERVICE) == Rollout(SERVICE, 4, 2)


def test_a_change_the_tool_has_no_words_for_is_a_suspect_too() -> None:
    assert fresh_rollout(incident(history(changes=[])), SERVICE) == Rollout(SERVICE, 4, 2)


def test_a_restart_that_also_changed_something_is_a_suspect() -> None:
    changes = ["restarted at: (none) → 2026-12-14T08:58:00Z", *ENV]
    assert fresh_rollout(incident(history(changes=changes)), SERVICE) == Rollout(SERVICE, 4, 2)


def test_a_revision_between_two_alarms_is_one_too_and_the_admin_is_warned() -> None:
    """C07 on 2026-12-28: a false alarm opened the incident 8 minutes before the fault."""
    rollout = fresh_rollout(incident(history(began=8), alarms=(0, 10)), SERVICE)
    assert rollout == Rollout(SERVICE, 4, -8)
    plan = propose(claim(SERVICE, "code_bug"), [SERVICE], rollout=rollout)
    assert "went out 8 min AFTER the first alarm (check that it isn't somebody's repair)" in plan.rationale


@pytest.mark.parametrize(
    "evidence",
    [
        history(began=-400, older=-300),  # the newest revision is the OLDER ReplicaSet: an undo
        history(began=-10, older=-3),  # an undo of two quick releases: both recent, still not to be undone again
        history(changes=["restarted at: (none) → 2026-12-14T08:58:00Z"]),
        history(began=-16),
        history(began=1),  # after the newest alarm: it caused none of them, and may be somebody's repair
        history(service="order-service"),
        item("kubernetes.rollout_history({})", {"deployment": SERVICE, "revisions": [{"revision": 1}]}),
        item(
            "kubernetes.rollout_history({})", {"deployment": SERVICE, "revisions": [{"revision": 2}, {"revision": 1}]}
        ),
        item("kubernetes.rollout_history({})", "no answer: timeout"),
    ],
    ids=[
        "an undo",
        "a quick undo",
        "a restart",
        "long ago",
        "after the alarms",
        "another service",
        "the first",
        "no times",
        "no answer",
    ],
)
def test_a_rollback_that_makes_no_sense_is_not_suggested(evidence: Evidence) -> None:
    assert fresh_rollout(incident(evidence), SERVICE) is None


def test_the_newest_answer_about_a_service_counts() -> None:
    """A probe may ask again after the specialists did: by then the revision has been undone."""
    assert fresh_rollout(incident(history(), history(began=-400, ref="changes:2")), SERVICE) is None


def test_the_rollout_tools_own_answer_is_understood() -> None:
    """The real tool on Kubernetes objects, not this file's idea of its answer."""
    sets = [replicaset(1, [{"name": "DELAY", "value": "0"}]), replicaset(3, [{"name": "DELAY", "value": "500"}])]
    sets[0]["metadata"]["creationTimestamp"], sets[1]["metadata"]["creationTimestamp"] = stamp(-60), stamp(-3)
    labels = {"app.kubernetes.io/name": "payment-service", "app.kubernetes.io/instance": "opspilot"}
    base = "/apis/apps/v1/namespaces/opspilot-apps"
    http = Replay(
        [
            made(f"{base}/deployments/payment-service", {"spec": {"selector": {"matchLabels": labels}}}),
            made(
                f"{base}/replicasets",
                {"items": sets},
                labelSelector="app.kubernetes.io/instance=opspilot,app.kubernetes.io/name=payment-service",
            ),
        ]
    )
    got = answer(call(kubernetes.build(http), "rollout_history", {"deployment": "payment-service"}))
    state = incident(item('kubernetes.rollout_history({"deployment": "payment-service"})', got))
    assert fresh_rollout(state, "payment-service") == Rollout("payment-service", 3, 3)


@pytest.mark.parametrize(
    "category", ["code_bug", "missing_index", "misconfigured_pool", "slow_consumer", "resource_saturation"]
)
def test_a_fault_a_new_revision_may_have_brought_is_undone_first(category: str) -> None:
    plan = propose(claim(SERVICE, category), [SERVICE], rollout=Rollout(SERVICE, 4, 2))
    assert (plan.action, plan.target, plan.params) == ("ROLLBACK_DEPLOYMENT", SERVICE, {"to": "previous_revision"})
    assert f"{SERVICE}'s revision 4 went out 2 min before the first alarm: undo it first" in plan.rationale
    assert "The lasting fix comes after: " in plan.rationale


@pytest.mark.parametrize("category", ["network_latency", "external_dependency", "dependency_down", "transient"])
def test_what_lies_outside_the_service_is_not_undone(category: str) -> None:
    with_it = propose(claim(SERVICE, category), [SERVICE], rollout=Rollout(SERVICE, 4, 2))
    assert with_it == propose(claim(SERVICE, category), [SERVICE])


@pytest.mark.skipif(not SCENARIOS.is_dir(), reason="the chaos scenarios are not beside the agent")
@pytest.mark.parametrize(("scenario", "category", "accepted"), scenario_truths())
def test_each_scenario_a_new_revision_brings_accepts_the_rollback(
    scenario: str, category: str, accepted: list[str]
) -> None:
    """The lab's stand-in for the admin rejects what a scenario doesn't accept: the two must agree."""
    if "set_env:" not in (SCENARIOS / f"{scenario}.yaml").read_text(encoding="utf-8"):
        pytest.skip("no new revision in this scenario")
    assert propose(claim(category=category), [], rollout=Rollout("order-service", 4, 2)).action in accepted


# ── "It healed by itself", and the alarms came back (ADR 0045) ──────────────────────────────────────────────────────
def test_a_new_revision_is_undone_when_healed_by_itself_was_wrong_once() -> None:
    """C03 on 2026-12-21 and 2026-12-25: every look said "transient" while the fault stayed in for 30 minutes."""
    plan = propose(claim(SERVICE, "transient"), [SERVICE], rollout=Rollout(SERVICE, 4, 2), came_back=True)
    assert (plan.action, plan.target, plan.params) == ("ROLLBACK_DEPLOYMENT", SERVICE, {"to": "previous_revision"})
    assert "called healed by itself for the second time, but alarms came in between" in plan.rationale
    assert f"{SERVICE}'s revision 4 went out 2 min before the first alarm: undo it" in plan.rationale


@pytest.mark.parametrize(
    ("category", "rollout", "came_back"),
    [
        ("transient", Rollout(SERVICE, 4, 2), False),  # said for the first time: a release's start may well be a blip
        ("transient", None, True),  # nothing to undo
        ("network_latency", Rollout(SERVICE, 4, 2), True),
        ("external_dependency", Rollout(SERVICE, 4, 2), True),
    ],
)
def test_otherwise_nothing_is_changed(category: str, rollout: Rollout | None, came_back: bool) -> None:
    assert propose(claim(SERVICE, category), [SERVICE], rollout=rollout, came_back=came_back).action == "NO_ACTION"


def test_a_switched_off_dependency_still_comes_first() -> None:
    plan = propose(claim(SERVICE, "transient"), [SERVICE], ["redis"], Rollout(SERVICE, 4, 2), True)
    assert (plan.action, plan.target) == ("SCALE_DEPLOYMENT", "redis")


# ── Through the real graph ──────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("came_back", "action"), [(True, "ROLLBACK_DEPLOYMENT"), (False, "NO_ACTION")])
def test_the_plan_step_knows_that_the_alarms_came_back(came_back: bool, action: str) -> None:
    graph = build_graph(InMemorySaver(serde=serializer()))
    values = incident(history(), status="diagnosed", root_cause=claim(SERVICE, "transient"), came_back=came_back)
    names = ("incident_id", "alerts", "evidence", "status", "root_cause", "came_back")
    graph.update_state(config(INCIDENT), {n: getattr(values, n) for n in names}, as_node="conclude")
    graph.invoke(None, config(INCIDENT), context=Context())
    state = current(graph, INCIDENT)
    assert state.plan is not None and state.plan.action == action
    assert state.approval == ("pending" if came_back else None)


@pytest.mark.parametrize(
    ("evidence", "action", "target"),
    [
        ([history()], "ROLLBACK_DEPLOYMENT", SERVICE),
        ([pods_wanted(0, 1)], "SCALE_DEPLOYMENT", "redis"),
        ([history(began=-400)], "CODE_FIX_PR", SERVICE),
        ([], "CODE_FIX_PR", SERVICE),
    ],
    ids=["a fresh rollout", "redis is off", "an undo", "no facts"],
)
def test_the_plan_step_reads_the_facts(evidence: list[Evidence], action: str, target: str) -> None:
    graph = build_graph(InMemorySaver(serde=serializer()))
    values = incident(*evidence, status="diagnosed", root_cause=claim(SERVICE, "code_bug"), affected_services=[SERVICE])
    names = ("incident_id", "alerts", "evidence", "status", "root_cause", "affected_services")
    graph.update_state(config(INCIDENT), {n: getattr(values, n) for n in names}, as_node="conclude")
    graph.invoke(None, config(INCIDENT), context=Context())
    state = current(graph, INCIDENT)
    assert state.plan is not None and (state.plan.action, state.plan.target) == (action, target)
    assert state.approval == "pending"  # still an admin's decision
