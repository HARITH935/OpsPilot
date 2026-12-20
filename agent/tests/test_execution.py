"""From an admin's yes to a postmortem (10.3 + 10.5, ADR 0032): the stop before `execute`, the Remediator's steps, the
recovery check's verdicts, and what alerts do meanwhile. The executor and the shop's health are fakes here; the real
executor against a real cluster is deploy/k3s/executor-check.sh (CI), and against our HTTP client at the end below.
"""

from __future__ import annotations

import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import uvicorn
from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_consumer import FakePublisher
from test_executor import TARGETS, TOKEN, autoscaled

from app.consumer import Handler
from app.executor_client import Done, ExecutorUnavailable, HttpExecutor, Pods
from app.grading import acted_on
from app.graph import build_graph, config, current, run_alert, serializer, waiting_at
from app.health import Health, HealthUnavailable, ServiceRow
from app.investigation import Context, look_cause
from app.main import metrics_text
from app.postmortem import render
from app.recovery import DEADLINE, HOLD, LAG_OK, RecoveryCheck, Remediator
from app.remediation import plan_id
from app.state import Evidence, Hypothesis, IncidentState, RemediationPlan
from app.store import MemoryStore
from executor.main import create_app

INC = "det-e1"  # the store names a new incident after its first alert's detector id


class FakeExecutor:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str, str, str, dict[str, object]]] = []
        self.answer = Done(
            True, "rolled payment-service back from revision 3 to revision 2 (1 environment variable differs)"
        )
        self.state = Pods(settled=True, ready=1, desired=1)
        self.down = False

    def act(self, incident_id: str, plan_id: str, plan: RemediationPlan) -> Done:
        self.asked.append((incident_id, plan_id, plan.action, plan.target, plan.params))
        return self.answer

    def pods(self, target: str) -> Pods:
        if self.down:
            raise ExecutorUnavailable("the executor is unreachable: refused")
        return self.state


class FakeHealth:
    def __init__(self, *rows: ServiceRow) -> None:
        self.rows = list(rows)
        self.down = False

    def read(self) -> Health:
        if self.down:
            raise HealthUnavailable("service health is unavailable (ToolError)")
        return Health(services=self.rows, links=[])


def healthy(name: str = "payment-service") -> ServiceRow:
    return ServiceRow(name, requests_per_second=2.0, error_share=0.0, p95_seconds=0.05)


class Bomb:
    """Tools that explode when used: a run that starts a look with them fails the test at once."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"a look started (it asked the tools for {name})")


def claim(service: str = "payment-service", category: str = "config_error") -> Hypothesis:
    return Hypothesis(
        id="h1",
        statement=f"{service} started failing with its newest revision's settings",
        root_service=service,
        category=category,
        confidence=0.9,
        supporting=["k8s:1"],
        contradicting=[],
    )


def evidence() -> Evidence:
    return Evidence(
        source="k8s",
        summary="payment-service: 0 of 1 pods ready, 6 restarts",
        query="get_pods(namespace=opspilot-apps, app=payment-service)",
        data_ref="k8s:1",
        timestamp=T0,
    )


@pytest.fixture
def fake() -> FakeExecutor:
    return FakeExecutor()


@pytest.fixture
def handler(fake: FakeExecutor) -> Handler:
    return Handler(
        store=MemoryStore(),
        graph=build_graph(InMemorySaver(serde=serializer())),
        publisher=FakePublisher(),
        executor=fake,
    )


def diagnose(handler: Handler, root: Hypothesis | None = None) -> IncidentState:
    """An incident as a look leaves it (concluded), run on to its plan: the state 10.2 leaves an admin to answer."""
    root = root or claim()
    first = make_alert("e1", root.root_service)
    assert handler.store.assign(first) == (INC, True)
    values: dict[str, Any] = {
        "incident_id": INC,
        "alerts": [first],
        "status": "diagnosed",
        "root_cause": root,
        "affected_services": [root.root_service],
        "evidence": [evidence()],
    }
    handler.graph.update_state(config(INC), values, as_node="conclude")
    handler.graph.invoke(None, config(INC), context=Context())
    state = current(handler.graph, INC)
    handler.store.record(state, T0)
    return state


def approve(handler: Handler) -> IncidentState:
    state = current(handler.graph, INC)
    assert state.plan is not None
    return handler.decide(INC, "approved", plan_id(state.plan), "github:alice")


def check(fake: FakeExecutor, health: FakeHealth | None = None, lag: dict[str, float] | None = None) -> RecoveryCheck:
    return RecoveryCheck(fake, health or FakeHealth(healthy()), lambda: lag or {})


# ── Carrying it out ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_approving_stops_before_execute_and_the_remediator_carries_it_out(handler: Handler, fake: FakeExecutor) -> None:
    diagnose(handler)
    told: list[str] = []
    handler.on_approved = told.append
    state = approve(handler)
    assert state.approval == "approved" and waiting_at(handler.graph, INC) == ("execute",)
    assert fake.asked == [] and told == [INC]  # the answer itself changed nothing in the cluster
    assert state.plan is not None
    now = datetime.now(UTC)
    assert handler.remediate(INC, check(fake), now) is False  # carried out; the recovery check comes next
    done = current(handler.graph, INC)
    assert fake.asked == [
        (INC, plan_id(state.plan), "ROLLBACK_DEPLOYMENT", "payment-service", {"to": "previous_revision"})
    ]
    assert done.executed_at is not None and done.status == "diagnosed"
    assert done.timeline[-1].step == "execute"
    assert done.timeline[-1].summary == f"ROLLBACK_DEPLOYMENT payment-service: {fake.answer.summary}"
    assert waiting_at(handler.graph, INC) == ("verify_recovery",)
    assert handler.counters.remediations["executed"] == 1


def test_healthy_for_three_minutes_is_recovered_and_a_postmortem_is_written(
    handler: Handler, fake: FakeExecutor
) -> None:
    diagnose(handler)
    approve(handler)
    judge = check(fake)
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    assert handler.remediate(INC, judge, at) is False  # healthy from here...
    assert handler.remediate(INC, judge, at + timedelta(minutes=2)) is False  # ... not for 3 minutes yet
    assert handler.remediate(INC, judge, at + HOLD) is True
    state = current(handler.graph, INC)
    assert (state.status, state.recovered, waiting_at(handler.graph, INC)) == ("resolved", True, ())
    assert [e.step for e in state.timeline][-3:] == ["execute", "verify_recovery", "postmortem"]
    assert state.timeline[-2].summary.startswith("recovered: healthy for 3 min: payment-service 1 of 1 pods ready")
    assert state.postmortem.startswith(
        f"# Postmortem: incident {INC}\n\n**Outcome:** resolved after ROLLBACK_DEPLOYMENT"
    )
    assert handler.counters.remediations["recovered"] == 1
    row = handler.store.get_summary(INC)
    assert row is not None and row.status == "resolved" and row.resolved_at is not None  # MTTR in the list (12.2)
    sent = [event["payload"]["step"] for _, event in handler.publisher.sent]  # type: ignore[attr-defined]
    assert sent[-3:] == ["execute", "verify_recovery", "postmortem"]


def test_not_healthy_within_ten_minutes_goes_to_a_human(handler: Handler, fake: FakeExecutor) -> None:
    diagnose(handler)
    approve(handler)
    fake.state = Pods(settled=False, ready=0, desired=1)
    judge = check(fake)
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    assert handler.remediate(INC, judge, at + DEADLINE - timedelta(seconds=1)) is False
    assert handler.remediate(INC, judge, at + DEADLINE) is True
    state = current(handler.graph, INC)
    assert (state.status, state.recovered) == ("escalated", False)
    assert state.timeline[-2].summary == (
        "not recovered within 10 min of the action; a human takes over: "
        "payment-service 0 of 1 pods ready (not all of the latest pods are up)"
    )
    assert "- A human takes over: the action did not bring the shop back." in state.postmortem
    assert acted_on(state)  # graded by its diagnosis, not as an escalation (ADR 0032 decision 10)


def test_a_plan_the_executor_refuses_goes_to_a_human_at_once(handler: Handler, fake: FakeExecutor) -> None:
    diagnose(handler)
    approve(handler)
    fake.answer = Done(
        False, "the executor refused (409): payment-service has no revision before 1: nothing to roll back to"
    )
    assert handler.remediate(INC, check(fake), datetime.now(UTC)) is True  # nothing to wait for
    state = current(handler.graph, INC)
    assert (state.status, state.recovered, state.executed_at) == ("escalated", False, None)
    assert [e.step for e in state.timeline][-2:] == ["execute", "postmortem"]
    assert state.timeline[-2].summary.startswith("not carried out: the executor refused (409): payment-service has no")
    assert (
        "**Outcome:** ROLLBACK_DEPLOYMENT payment-service was not carried out; escalated to a human" in state.postmortem
    )
    assert handler.counters.remediations["not_carried_out"] == 1


def test_without_an_executor_nothing_is_carried_out(handler: Handler, fake: FakeExecutor) -> None:
    handler.executor = None
    diagnose(handler)
    approve(handler)
    assert handler.remediate(INC, check(fake), datetime.now(UTC)) is True
    state = current(handler.graph, INC)
    assert (
        state.status == "escalated"
        and state.timeline[-2].summary == "not carried out: no executor here; a human takes over"
    )
    assert fake.asked == []


@pytest.mark.parametrize(("decision", "category"), [("rejected", "config_error"), ("approved", "code_bug")])
def test_a_rejected_plan_or_a_fix_pull_request_is_never_carried_out(
    handler: Handler, fake: FakeExecutor, decision: str, category: str
) -> None:
    told: list[str] = []
    handler.on_approved = told.append
    plan = diagnose(handler, claim(category=category)).plan
    assert plan is not None
    handler.decide(INC, decision, plan_id(plan), "github:alice")
    assert waiting_at(handler.graph, INC) == () and told == []  # 10.4 opens fix pull requests; nothing here acts
    assert handler.remediate(INC, check(fake), datetime.now(UTC)) is True and fake.asked == []


# ── Alerts meanwhile ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_alerts_while_a_fix_is_taking_start_no_look_and_keep_the_wait(handler: Handler, fake: FakeExecutor) -> None:
    """The detector alarms again while the fix rolls out (its window still holds the fault). With tools, an incident
    nobody looked at would start a look: the run must go back to the step it waits at instead."""
    diagnose(handler)
    approve(handler)
    later = run_alert(handler.graph, INC, make_alert("e2", "payment-service", at=timedelta(minutes=6)), tools=Bomb())  # type: ignore[arg-type]
    assert waiting_at(handler.graph, INC) == ("execute",) and len(later.alerts) == 2
    judge = check(fake)
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    run_alert(handler.graph, INC, make_alert("e3", "order-service", at=timedelta(minutes=7)), tools=Bomb())  # type: ignore[arg-type]
    assert waiting_at(handler.graph, INC) == ("verify_recovery",)
    handler.remediate(INC, judge, at)
    assert handler.remediate(INC, judge, at + HOLD) is True  # the verdict still lands
    state = current(handler.graph, INC)
    assert state.status == "resolved" and "dependency_analysis" not in [e.step for e in state.timeline]


def test_a_new_plan_after_a_finished_one_is_carried_out_on_its_own(handler: Handler, fake: FakeExecutor) -> None:
    diagnose(handler)
    approve(handler)
    judge = check(fake)
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    handler.remediate(INC, judge, at)
    handler.remediate(INC, judge, at + HOLD)
    # A later look concludes something else: its plan is a new question, and once approved a new action
    handler.graph.update_state(
        config(INC), {"status": "diagnosed", "root_cause": claim(category="slow_consumer")}, as_node="conclude"
    )
    handler.graph.invoke(None, config(INC), context=Context())
    state = current(handler.graph, INC)
    assert (state.approval, state.recovered, state.executed_at) == ("pending", None, None)
    approve(handler)
    handler.remediate(INC, judge, datetime.now(UTC))
    assert fake.asked[-1][2:4] == ("SCALE_DEPLOYMENT", "payment-service") and len(fake.asked) == 2


def recovered(handler: Handler, fake: FakeExecutor) -> datetime:
    """Diagnosed, approved, carried out, healthy for 3 minutes: resolved. Returns the verdict's time."""
    diagnose(handler)
    approve(handler)
    judge = check(fake)
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    handler.remediate(INC, judge, at)
    assert handler.remediate(INC, judge, at + HOLD) is True
    state = current(handler.graph, INC)
    assert state.status == "resolved"
    return [e.at for e in state.timeline if e.step == "verify_recovery"][-1]


def test_an_alarm_that_repeats_a_fixed_fault_starts_no_look(handler: Handler, fake: FakeExecutor) -> None:
    """C05 in the acceptance run (10.6): the detector alarmed again 3 min after "recovered" (its 10-min window still
    held the fault), a look of 131k tokens followed and set the incident back to "diagnosed"."""
    verdict = recovered(handler, fake)
    echo = make_alert("e2", "payment-service", at=verdict + timedelta(minutes=3))  # its window began 7 min before
    run_alert(handler.graph, INC, echo, tools=Bomb())  # type: ignore[arg-type]
    state = current(handler.graph, INC)
    assert (state.status, state.recovered, len(state.alerts)) == ("resolved", True, 2)  # joined, nothing else
    assert state.timeline[-1].step != "dependency_analysis"


def test_an_alarm_wholly_after_the_verdict_is_new_trouble_and_gets_a_look(handler: Handler, fake: FakeExecutor) -> None:
    verdict = recovered(handler, fake)
    state = current(handler.graph, INC)
    new = make_alert("e3", "payment-service", at=verdict + timedelta(minutes=11))  # its window began after the verdict
    assert look_cause(state.model_copy(update={"alerts": [*state.alerts, new]}), Bomb()) is not None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("refused", "words"),
    [
        (False, "was carried out already and the shop recovered, but the trouble is back; a human takes over"),
        (True, "was approved already but couldn't be carried out; a human takes over"),
    ],
)
def test_a_later_look_that_reaches_the_carried_out_plan_hands_it_to_a_human(
    handler: Handler, fake: FakeExecutor, refused: bool, words: str
) -> None:
    """The same action again won't hold (a second rollback would put the bad revision back): escalate, act no more."""
    if refused:
        diagnose(handler)
        approve(handler)
        fake.answer = Done(False, "the executor refused (409): nothing to roll back to")
        handler.remediate(INC, check(fake), datetime.now(UTC))
    else:
        recovered(handler, fake)
    handler.graph.update_state(config(INC), {"status": "diagnosed", "root_cause": claim()}, as_node="conclude")
    handler.graph.invoke(None, config(INC), context=Context())
    state = current(handler.graph, INC)
    assert (state.status, state.approval) == ("escalated", "approved")
    assert state.timeline[-1].summary == f"plan unchanged: ROLLBACK_DEPLOYMENT payment-service {words}"
    assert handler.remediate(INC, check(fake), datetime.now(UTC)) is True and len(fake.asked) == 1  # not again


# ── After a restart ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_after_a_restart_the_waiting_incidents_are_picked_up_from_the_store(
    handler: Handler, fake: FakeExecutor
) -> None:
    diagnose(handler)
    approve(handler)  # nobody was told: the pod died before the Remediator heard of it
    remediator = Remediator(handler, check(fake), clock=lambda: datetime.now(UTC))
    remediator.seed()
    assert remediator.watching() == {INC}
    remediator.once()
    assert fake.asked and waiting_at(handler.graph, INC) == ("verify_recovery",)
    again = Remediator(handler, check(fake))  # and again during the recovery check
    again.seed()
    assert again.watching() == {INC}


def test_the_remediation_thread_stops_on_a_bug_so_liveness_fails(handler: Handler, fake: FakeExecutor) -> None:
    def broken(*_: object) -> bool:
        raise RuntimeError("a bug")

    handler.remediate = broken  # type: ignore[method-assign]
    remediator = Remediator(handler, check(fake), tick=0.01)
    remediator.watch(INC)
    remediator.start()
    for _ in range(100):
        if not remediator.alive:
            break
        time.sleep(0.01)
    assert not remediator.alive


# ── The recovery check ───────────────────────────────────────────────────────────────────────────────────────────────
def waiting_state(services: list[str], target: str = "payment-service", executed: datetime = T0) -> IncidentState:
    plan = RemediationPlan(action="SCALE_DEPLOYMENT", target=target, params={"by": 1}, risk="low", rationale="r")
    return IncidentState(incident_id="i", affected_services=services, plan=plan, executed_at=executed)


def test_a_sample_holds_each_affected_service_to_the_slo() -> None:
    fake = FakeExecutor()
    slow = ServiceRow("order-service", 2.0, 0.0, 0.35)
    failing = ServiceRow("api-gateway", 2.0, 0.02, 0.1)
    quiet = ServiceRow("payment-service", None, None, None)  # no traffic: nothing to hold against it
    sample = check(fake, FakeHealth(slow, failing, quiet)).sample(waiting_state(["order-service", "api-gateway"]))
    assert not sample.healthy
    assert sample.summary == "api-gateway errors 2.0% (SLO < 1%); order-service p95 0.35 s (SLO < 0.3)"
    unrelated = ServiceRow("inventory-service", 2.0, 0.5, 2.0)  # not affected: not this incident's business
    fine = check(fake, FakeHealth(healthy("order-service"), unrelated)).sample(waiting_state(["order-service"]))
    assert fine.healthy
    assert fine.summary == "payment-service 1 of 1 pods ready; SLOs met by order-service"  # no lag data: not claimed


def test_a_sample_counts_a_consumer_far_behind_as_not_recovered() -> None:
    fake = FakeExecutor()
    lag = {"inventory-service": LAG_OK + 1, "order-service": 999}  # order-service isn't affected
    sample = check(fake, lag=lag).sample(waiting_state(["inventory-service"], target="inventory-service"))
    assert not sample.healthy and sample.summary == "inventory-service 51 messages behind (> 50)"
    ok = check(fake, lag={"inventory-service": LAG_OK}).sample(
        waiting_state(["inventory-service"], target="inventory-service")
    )
    assert ok.healthy and "no consumer more than 50 messages behind" in ok.summary


def test_what_cant_be_seen_is_not_healthy() -> None:
    fake = FakeExecutor()
    fake.down = True
    health = FakeHealth()
    health.down = True

    def no_lag() -> dict[str, float]:
        raise OSError("Prometheus away")

    sample = RecoveryCheck(fake, health, no_lag).sample(waiting_state(["payment-service"]))
    assert not sample.healthy
    assert sample.summary == (
        "payment-service's pods unknown: the executor is unreachable: refused; "
        "service health is unavailable (ToolError); consumer lag unknown (OSError)"
    )
    bare = RecoveryCheck(None, None, None).sample(waiting_state(["payment-service"]))
    assert bare.summary == "no executor to ask about the pods; no service health here (Prometheus)"


def test_one_bad_sample_starts_the_three_minutes_over() -> None:
    fake = FakeExecutor()
    judge = check(fake)
    state = waiting_state(["payment-service"])
    assert judge.judge(state, T0) is None
    fake.state = Pods(settled=False, ready=0, desired=1)
    assert judge.judge(state, T0 + timedelta(minutes=1)) is None
    fake.state = Pods(settled=True, ready=1, desired=1)
    assert judge.judge(state, T0 + timedelta(minutes=2)) is None
    assert judge.judge(state, T0 + timedelta(minutes=4)) is None  # 2 minutes since the bad one
    verdict = judge.judge(state, T0 + timedelta(minutes=5))
    assert verdict is not None and verdict["recovered"] is True


# ── The postmortem ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_postmortem_is_built_from_the_incidents_own_fields(handler: Handler, fake: FakeExecutor) -> None:
    diagnose(handler, claim(service="inventory-service", category="slow_consumer"))
    approve(handler)
    fake.answer = Done(True, "raised inventory-service's autoscaler floor from 1 to 2 pods (at most 3)")
    judge = check(fake, FakeHealth(healthy("inventory-service")))
    handler.remediate(INC, judge, datetime.now(UTC))
    at = current(handler.graph, INC).executed_at
    assert at is not None
    handler.remediate(INC, judge, at)
    handler.remediate(INC, judge, at + HOLD)
    text = current(handler.graph, INC).postmortem
    for line in (
        "## Timeline (UTC)",
        "- 09:00:00 first alert: inventory-service (cpu_cores)",
        "## Root cause",
        "inventory-service started failing with its newest revision's settings (inventory-service, slow_consumer, "
        "confidence 0.90)",
        "- k8s:1: payment-service: 0 of 1 pods ready, 6 restarts "
        "(`get_pods(namespace=opspilot-apps, app=payment-service)`)",
        "- Services that alarmed: inventory-service",
        "- human approval: approved by github:alice: SCALE_DEPLOYMENT inventory-service",
        "- execute: SCALE_DEPLOYMENT inventory-service: raised inventory-service's autoscaler floor from 1 to 2 pods "
        "(at most 3)",
        "- Lower the raised floor again once the cause is understood (the autoscaler's minReplicas, or the replicas "
        "of a target without one); the next Helm upgrade resets it. Find why more pods were needed.",
    ):
        assert line in text.splitlines(), line
    assert render(current(handler.graph, INC)) == text  # the same incident, the same words


def test_a_citation_missing_from_the_evidence_is_said_so() -> None:
    state = IncidentState(incident_id="i", root_cause=claim(), status="diagnosed")
    assert "- k8s:1: (not in the evidence)" in render(state).splitlines()


# ── Counters, and the real executor through our client ───────────────────────────────────────────────────────────────
def test_the_remediations_are_counted_for_prometheus(handler: Handler) -> None:
    handler.counters.remediations["recovered"] = 2
    text = metrics_text(handler.counters)
    assert 'agent_remediations_total{result="recovered"} 2' in text
    assert 'agent_remediations_total{result="not_carried_out"} 0' in text


@pytest.fixture
def executor_url() -> Any:
    """The real executor app (on a fake Kubernetes) served over HTTP on a free port, for our client to talk to."""
    kube = autoscaled(floor=1, running=1)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(kube, TARGETS, TOKEN), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}", kube
    server.should_exit = True
    thread.join(timeout=5)


def test_our_client_and_the_executor_speak_the_same_language(executor_url: Any) -> None:
    url, kube = executor_url
    plan = RemediationPlan(
        action="SCALE_DEPLOYMENT", target="inventory-service", params={"by": 1}, risk="low", rationale="r"
    )
    done = HttpExecutor(url, TOKEN).act("inc-1", "aaaaaaaaaaaa", plan)
    assert done == Done(
        True,
        "raised inventory-service's autoscaler floor from 1 to 2 pods (at most 3); lower it again "
        "once the cause is fixed (a Helm upgrade resets it)",
    )
    refused = HttpExecutor(url, "wrong").act("inc-1", "aaaaaaaaaaaa", plan)
    assert refused == Done(False, "the executor refused (401): no valid token")
    with pytest.raises(ExecutorUnavailable, match="answered 404"):
        HttpExecutor(url, TOKEN).pods("postgres")


def test_an_executor_that_isnt_there_is_said_so() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again: nobody listens there
    plan = RemediationPlan(action="RESTART_POD", target="order-service", params={}, risk="low", rationale="r")
    done = HttpExecutor(f"http://127.0.0.1:{port}", TOKEN, timeout=2).act("i", "aaaaaaaaaaaa", plan)
    assert not done.ok and done.summary.startswith("the executor is unreachable")
    with pytest.raises(ExecutorUnavailable, match="unreachable"):
        HttpExecutor(f"http://127.0.0.1:{port}", TOKEN, timeout=2).pods("order-service")
