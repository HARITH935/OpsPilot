"""The app over real HTTP (uvicorn on a free port, read with urllib), with in-memory parts and a fake Kafka."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
import uvicorn
from conftest import make_alert
from test_consumer import FakeConsumer, FakeMessage, make_handler, message, rewind_fake
from test_investigation import FakeTools

from app.consumer import ConsumerLoop
from app.graph import config, current, run_alert
from app.investigation import Context
from app.main import Parts, Settings, approver, create_app, metrics_text
from app.remediation import plan_id
from app.state import Hypothesis
from app.store import MemoryStore


@dataclass
class Running:
    base: str
    parts: Parts


class SwitchableStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.reachable = True

    def ping(self) -> None:
        if not self.reachable:
            raise ConnectionError("connection refused")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def running() -> Iterator[Running]:
    store = SwitchableStore()
    handler = make_handler(store=store)
    consumer = FakeConsumer([FakeMessage(message("e1", "payment-service", ("error_share_5xx",)), 0)])
    parts = Parts(
        store=store, graph=handler.graph, handler=handler, loop=ConsumerLoop(consumer, handler, rewind=rewind_fake)
    )
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(Settings(), parts), port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    while handler.counters.alerts["new_incident"] == 0 and time.monotonic() < deadline:
        time.sleep(0.02)  # the loop has read the one message
    yield Running(f"http://127.0.0.1:{port}", parts)
    server.should_exit = True
    thread.join(timeout=10)


def post(url: str, body: dict[str, object], method: str = "POST") -> tuple[int, str]:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_health(running: Running) -> None:
    assert get(f"{running.base}/healthz/live")[0] == 200
    assert get(f"{running.base}/healthz/ready")[0] == 200


def test_not_ready_while_the_database_is_away(running: Running) -> None:
    running.parts.store.reachable = False  # type: ignore[attr-defined]
    code, body = get(f"{running.base}/healthz/ready")
    assert code == 503
    assert "connection refused" in body
    assert get(f"{running.base}/healthz/live")[0] == 200  # alive: restarting wouldn't bring the database back


def test_an_incident_can_be_read_back(running: Running) -> None:
    code, body = get(f"{running.base}/api/incidents/det-e1")
    assert code == 200
    incident = json.loads(body)
    assert incident["incident_id"] == "det-e1"
    assert incident["severity"] == "SEV1"
    assert incident["affected_services"] == ["payment-service"]
    assert [e["step"] for e in incident["timeline"]] == ["triage"]
    assert get(f"{running.base}/api/incidents/no-such-thing")[0] == 404


def test_graphql_over_http_reads_the_incident_the_consumer_made(running: Running) -> None:
    query = '{ incidents { edges { node { id severity status services } } } incident(id: "det-e1") { rootCandidates } }'
    code, body = post(f"{running.base}/graphql", {"query": query})
    assert code == 200
    data = json.loads(body)["data"]
    assert data["incidents"]["edges"] == [
        {"node": {"id": "det-e1", "severity": "SEV1", "status": "OPEN", "services": ["payment-service"]}}
    ]
    assert data["incident"] == {"rootCandidates": []}  # this handler has no tools: nothing investigated


def test_graphql_is_not_a_playground_and_not_a_get_api(running: Running) -> None:
    code, body = get(f"{running.base}/graphql?query=%7Bincidents%7Bedges%7Bcursor%7D%7D%7D")
    assert code in (400, 404, 405) and "edges" not in body
    request = urllib.request.Request(f"{running.base}/graphql", headers={"Accept": "text/html"})
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)  # a browser asking for a page gets no GraphiQL
    assert refused.value.code in (400, 404, 405)


def test_the_rest_answer_leaves_out_the_tools_raw_output(running: Running) -> None:
    # Public through the gateway (12.2b): as in GraphQL, evidence has its summary and query, not what a tool printed
    alert = make_alert("e9", "order-service", ("error_share_5xx",))
    state = run_alert(running.parts.graph, "det-e9", alert, FakeTools())
    assert all(e.detail for e in state.evidence)  # the investigation did keep the raw answers
    code, body = get(f"{running.base}/api/incidents/det-e9")
    incident = json.loads(body)
    assert code == 200 and incident["evidence"]
    assert '"detail"' not in body


def test_metrics_and_status(running: Running) -> None:
    code, body = get(f"{running.base}/metrics")
    assert code == 200
    assert 'agent_alerts_total{result="new_incident"} 1' in body
    assert "agent_steps_published_total 1" in body
    status = json.loads(get(f"{running.base}/status")[1])
    assert status["alerts"]["new_incident"] == 1


def test_metrics_text_is_prometheus_format() -> None:
    handler = make_handler()
    for line in metrics_text(handler.counters).splitlines():
        assert line.startswith("# HELP agent_") or line.startswith("# TYPE agent_") or line.startswith("agent_")


def test_the_llms_counters_with_a_model() -> None:
    from app.llm import Gemini, Guarded, LlmCounters, MemoryLedger

    counters = LlmCounters(calls=4, tokens=51_000, cache_hits=1, failed=1)
    counters.refused["kill_switch"] = 2
    text = metrics_text(make_handler().counters, counters)
    for line in (
        "agent_llm_calls_total 4",
        "agent_llm_tokens_total 51000",
        "agent_llm_cache_hits_total 1",
        'agent_llm_refused_total{reason="kill_switch"} 2',
        'agent_llm_refused_total{reason="daily"} 0',
        "agent_llm_failures_total 1",
    ):
        assert line in text.splitlines()
    assert "agent_llm" not in metrics_text(make_handler().counters)  # no model: no LLM lines

    handler = make_handler()
    handler.llm = Guarded(Gemini("k"), MemoryLedger(), kill_switch=True)
    app = create_app(Settings(), Parts(MemoryStore(), handler.graph, handler, ConsumerLoop(FakeConsumer([]), handler)))
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        llm = client.get("/status").json()["llm"]
    assert llm["model"] == "gemini-3.5-flash-lite" and llm["killSwitch"] is True and llm["calls"] == 0


# ── The admin's answer (10.2, ADR 0031) ──────────────────────────────────────────────────────────────────────────────
def token(sub: str) -> str:
    """What the gateway's JWT looks like from outside: header.payload.signature (unchecked here, see main.approver)."""

    def part(value: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256'})}.{part({'sub': sub, 'roles': ['ADMIN']})}.signature"


def answer(base: str, incident: str, verb: str, plan: str, bearer: str | None = None) -> tuple[int, dict[str, Any]]:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {bearer}"} if bearer else {})}
    request = urllib.request.Request(
        f"{base}/api/incidents/{incident}/{verb}", data=json.dumps({"plan_id": plan}).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def diagnosed(running: Running, incident: str = "det-e1") -> str:
    """The incident as an investigation leaves it (diagnosed); then its plan waits. Returns the plan's id."""
    root = Hypothesis(
        id="h1",
        statement="a bad release",
        root_service="payment-service",
        category="faulty_release",
        confidence=0.9,
        supporting=["metrics:1"],
        contradicting=[],
    )
    graph = running.parts.graph
    graph.update_state(config(incident), {"status": "diagnosed", "root_cause": root}, as_node="conclude")
    graph.invoke(None, config(incident), context=Context())
    plan = current(graph, incident).plan
    assert plan is not None
    return plan_id(plan)


def test_an_admin_approves_the_plan_an_incident_waits_on(running: Running) -> None:
    plan = diagnosed(running)
    code, body = answer(running.base, "det-e1", "approve", plan, token("github:alice"))
    assert code == 200 and body["approval"] == "approved"
    assert body["timeline"][-1]["summary"] == "approved by github:alice: ROLLBACK_DEPLOYMENT payment-service"
    assert json.loads(get(f"{running.base}/api/incidents/det-e1")[1])["approval"] == "approved"  # and it stays
    published = [v["payload"]["step"] for k, v in running.parts.handler.publisher.sent if k == "det-e1"]  # type: ignore[attr-defined]
    assert (
        published[-1] == "human_approval"
    )  # the answer reached the timeline topic (the plan's step was made by the test)
    assert answer(running.base, "det-e1", "approve", plan)[0] == 409  # nothing waits any more


def test_the_incident_names_its_plans_id_so_a_client_can_answer_with_what_it_read(running: Running) -> None:
    """The dashboard and the chaos run's stand-in for the admin (10.6) read the id here, not by hashing the plan."""
    assert json.loads(get(f"{running.base}/api/incidents/det-e1")[1])["plan_id"] is None  # triaged only: no plan
    plan = diagnosed(running)
    read = json.loads(get(f"{running.base}/api/incidents/det-e1")[1])
    assert read["plan_id"] == plan and read["approval"] == "pending"
    assert answer(running.base, "det-e1", "approve", read["plan_id"], token("admin"))[0] == 200


def test_an_admin_rejects(running: Running) -> None:
    plan = diagnosed(running)
    code, body = answer(running.base, "det-e1", "reject", plan)
    assert code == 200 and body["approval"] == "rejected"
    assert (
        body["timeline"][-1]["summary"] == "rejected by admin: ROLLBACK_DEPLOYMENT payment-service"
    )  # no usable token


def test_a_plan_that_changed_meanwhile_is_refused_not_approved(running: Running) -> None:
    diagnosed(running)
    code, body = answer(running.base, "det-e1", "approve", "000000000000", token("github:alice"))
    assert code == 409 and "look at it again" in body["detail"]
    assert json.loads(get(f"{running.base}/api/incidents/det-e1")[1])["approval"] == "pending"


def test_nothing_to_answer_is_a_conflict_and_an_unknown_incident_not_found(running: Running) -> None:
    assert answer(running.base, "det-e1", "approve", "x")[0] == 409  # triaged only: no plan
    assert answer(running.base, "no-such-thing", "approve", "x")[0] == 404


def test_the_approver_is_the_subject_of_the_token_the_gateway_let_through() -> None:
    assert approver(f"Bearer {token('demo:admin')}", None) == "demo:admin"
    assert approver(None, token("github:alice")) == "github:alice"  # the GitHub login's cookie
    assert approver(f"bearer {token('github:alice')}", "ignored") == "github:alice"  # the header wins
    for unreadable in (None, "", "Bearer x", "Bearer a.b.c", "Bearer a.e30.c"):  # no token, not a JWT, no `sub`
        assert approver(unreadable, None) == "admin"
    newline = token("evil\nname")
    assert approver(f"Bearer {newline}", None) == "admin"  # what can't be a name in a log line
    assert approver(f"Bearer {token('x' * 81)}", None) == "admin"
