"""Tracing to Langfuse (app/tracing.py, step 9.5) with the real SDK, its spans caught in memory: no network, no account.
What is checked is the tree Langfuse would show (one trace per incident; alert → node → tool call / model question),
what each observation carries, and that tracing never changes or holds up an investigation."""

from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from conftest import make_alert
from langfuse import Langfuse
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_investigation import FakeTools
from test_reasoning import CRASHES, PROBE, ROLLOUT, Scripted, hypothesis, review

from app.graph import build_graph, run_alert, serializer
from app.investigation import SPECIALISTS
from app.llm import Guarded, LlmRefused, LlmRequest, LlmUnavailable, MemoryLedger
from app.tools import ToolAnswer
from app.tracing import NOTHING, TracedTools, Tracer, main, stored, trace_id, tracer_from_env

CLOSED = "http://127.0.0.1:9"  # nothing listens there: if anything tried to send, it would fail
QUESTION = LlmRequest("hypotheses", "system", "prompt", schema={"type": "object"})


@pytest.fixture
def langfuse() -> Iterator[tuple[Tracer, InMemorySpanExporter]]:
    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key=f"pk-lf-test-{uuid4().hex}",  # the SDK keeps one set of parts per key: each test its own
        secret_key="sk-lf-test",
        base_url=CLOSED,
        span_exporter=exporter,
        tracer_provider=TracerProvider(),  # its own, not OpenTelemetry's global one
    )
    yield Tracer(client, CLOSED), exporter
    client.shutdown()


def observed(tracer: Tracer, exporter: InMemorySpanExporter) -> list[dict[str, Any]]:
    """The finished observations: name, type, parent's name, trace id and the Langfuse attributes (JSON decoded)."""
    tracer.flush()
    spans: list[ReadableSpan] = list(exporter.get_finished_spans())
    names = {s.context.span_id: s.name for s in spans}  # type: ignore[union-attr]
    rows = []
    for s in spans:
        attributes = {}
        for key, value in (s.attributes or {}).items():
            try:
                attributes[key] = json.loads(value) if isinstance(value, str) else value
            except json.JSONDecodeError:
                attributes[key] = value
        rows.append(
            {
                "name": s.name,
                "type": attributes.get("langfuse.observation.type"),
                "parent": names.get(s.parent.span_id) if s.parent else None,
                "trace": format(s.context.trace_id, "032x"),  # type: ignore[union-attr]
                "a": attributes,
            }
        )
    return rows


def one(rows: list[dict[str, Any]], name: str) -> dict[str, Any]:
    found = [r for r in rows if r["name"] == name]
    assert len(found) == 1, (name, [r["name"] for r in rows])
    return found[0]


def diagnosis() -> Scripted:
    return Scripted(
        lambda r: {"hypotheses": [hypothesis(r, "order-service", "faulty_release", 0.8, ROLLOUT, CRASHES)]},
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES)]},
        PROBE,  # every look checks once (9.7)
        lambda r: {"reviews": [review(r, "h1", "supported", 0.85, ROLLOUT, CRASHES)]},
    )


def test_an_incident_is_one_trace_a_span_per_node_and_the_calls_inside_them(
    langfuse: tuple[Tracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = langfuse
    graph = build_graph(InMemorySaver(serde=serializer()), tracer)
    llm = Guarded(diagnosis(), MemoryLedger(), tracer=tracer)
    alert = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    state = run_alert(graph, "inc-1", alert, FakeTools(), llm, tracer)
    rows = observed(tracer, exporter)

    assert state.status == "diagnosed"  # traced, the investigation is the one test_reasoning checks
    assert {r["trace"] for r in rows} == {trace_id("inc-1")}  # one trace, its id from the incident's
    assert {r["a"]["langfuse.trace.name"] for r in rows} == {"incident inc-1"}
    root = one(rows, "alert e1")
    assert root["type"] == "agent" and root["a"]["langfuse.observation.input"]["eventId"] == "e1"
    assert root["a"]["langfuse.observation.output"]["status"] == "diagnosed"
    assert root["a"]["langfuse.observation.output"]["rootCause"] == "order-service, faulty_release (0.85)"

    nodes = ["triage", "dependency_analysis", *SPECIALISTS, "gather", "hypotheses", "probe", "conclude", "plan"]
    for name in nodes:  # every node that ran, a span under the alert, its timeline line as output
        node = one(rows, name)
        assert (node["type"], node["parent"]) == ("span", "alert e1")
    reviews = [r for r in rows if r["name"] == "verifier"]  # before and after the probe
    assert len(reviews) == 2 and {(r["type"], r["parent"]) for r in reviews} == {("span", "alert e1")}
    assert one(rows, "conclude")["a"]["langfuse.observation.output"].startswith("root cause: order-service")
    # investigation-check.sh expects in Langfuse: one span per timeline entry, one generation per question
    # (+1: human_approval has begun and waits for an admin: a span, but no step on the timeline until it is answered)
    assert state.approval == "pending"
    assert len([r for r in rows if r["type"] == "span"]) == len(state.timeline) + 1
    assert (
        len([r for r in rows if r["type"] == "generation"]) == 4 and len([r for r in rows if r["type"] == "agent"]) == 1
    )

    tools = [r for r in rows if r["type"] == "tool"]
    assert {r["parent"] for r in tools} == {"dependency_analysis", *SPECIALISTS, "probe"}  # also parallel threads
    assert one(rows, "jaeger.service_dependencies")["parent"] == "dependency_analysis"
    get_pods = [r for r in tools if r["name"] == "kubernetes.get_pods"]  # since 9.10 also asked beside each rollout
    assert {r["parent"] for r in get_pods} == {"k8s_agent", "changes_agent"}
    assert all(r["a"]["langfuse.observation.output"] for r in get_pods)

    hyp, probe = one(rows, "llm hypotheses"), one(rows, "llm probe")
    assert (hyp["type"], hyp["parent"], probe["parent"]) == ("generation", "hypotheses", "probe")
    assert [r["parent"] for r in rows if r["name"] == "llm verify"] == ["verifier", "verifier"]
    assert hyp["a"]["langfuse.observation.model.name"] == "scripted"
    assert hyp["a"]["langfuse.observation.usage_details"] == {"total": 1_000}
    assert hyp["a"]["langfuse.observation.metadata.cached"] is False
    messages = hyp["a"]["langfuse.observation.input"]
    assert [m["role"] for m in messages] == ["system", "user"] and ROLLOUT in messages[1]["content"]
    assert hyp["a"]["langfuse.observation.output"]["hypotheses"][0]["root_service"] == "order-service"


def test_a_later_alert_of_the_incident_lands_in_the_same_trace(langfuse: tuple[Tracer, InMemorySpanExporter]) -> None:
    tracer, exporter = langfuse
    graph = build_graph(InMemorySaver(serde=serializer()), tracer)
    run_alert(graph, "inc-1", make_alert("e1"), tracer=tracer)
    run_alert(graph, "inc-1", make_alert("e2"), tracer=tracer)  # joins: triage only
    run_alert(graph, "inc-2", make_alert("e3"), tracer=tracer)
    rows = observed(tracer, exporter)

    roots = {r["name"]: r["trace"] for r in rows if r["type"] == "agent"}
    assert roots == {"alert e1": trace_id("inc-1"), "alert e2": trace_id("inc-1"), "alert e3": trace_id("inc-2")}
    assert trace_id("inc-1") != trace_id("inc-2") and len(trace_id("inc-1")) == 32


def test_a_refusal_is_a_warning_a_failure_an_error_a_cache_hit_free(
    langfuse: tuple[Tracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = langfuse
    with pytest.raises(LlmRefused):
        Guarded(Scripted(), MemoryLedger(), kill_switch=True, tracer=tracer).ask(QUESTION, 0)
    with pytest.raises(LlmUnavailable):
        Guarded(Scripted(LlmUnavailable("Gemini answered 503: busy")), MemoryLedger(), tracer=tracer).ask(QUESTION, 0)
    twice = Guarded(Scripted({"hypotheses": []}), MemoryLedger(), tracer=tracer)
    twice.ask(QUESTION, 0)
    twice.ask(QUESTION, 0)  # the same question: from the cache
    rows = observed(tracer, exporter)

    generations = [r["a"] for r in rows if r["type"] == "generation"]
    assert len(generations) == 4
    refused, failed, asked, cached = generations
    assert refused["langfuse.observation.level"] == "WARNING"
    assert "LLM_KILL_SWITCH" in refused["langfuse.observation.status_message"]
    assert failed["langfuse.observation.level"] == "ERROR"
    assert failed["langfuse.observation.status_message"] == "Gemini answered 503: busy"
    assert asked["langfuse.observation.usage_details"] == {"total": 1_000}
    assert cached["langfuse.observation.metadata.cached"] is True
    assert cached["langfuse.observation.usage_details"] == {"total": 0}


def test_a_failing_node_is_an_error_and_langgraphs_own_signals_are_not(
    langfuse: tuple[Tracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = langfuse

    def broken(state: Any) -> dict[str, Any]:
        raise RuntimeError("no database")

    def paused(state: Any) -> dict[str, Any]:
        raise GraphInterrupt(())  # what interrupt() raises (Phase 10's approval)

    with pytest.raises(RuntimeError):
        tracer.node("broken", broken)({})
    with pytest.raises(GraphInterrupt):
        tracer.node("paused", paused)({})
    rows = observed(tracer, exporter)

    assert one(rows, "broken")["a"]["langfuse.observation.level"] == "ERROR"
    assert one(rows, "broken")["a"]["langfuse.observation.status_message"] == "RuntimeError: no database"
    assert "langfuse.observation.level" not in one(rows, "paused")["a"]


def test_a_failed_tool_call_is_a_warning(langfuse: tuple[Tracer, InMemorySpanExporter]) -> None:
    tracer, exporter = langfuse

    class Refusing:
        def call(self, server: str, tool: str, args: Any) -> ToolAnswer:
            return ToolAnswer(server, tool, dict(args), False, "loki answered 503")

        def describe(self) -> list[Any]:
            return []

    answer = TracedTools(Refusing(), tracer).call("loki", "top_errors", {"service": "order-service"})
    row = one(observed(tracer, exporter), "loki.top_errors")

    assert not answer.ok  # handed through untouched
    assert row["a"]["langfuse.observation.input"] == {"service": "order-service"}
    assert (row["a"]["langfuse.observation.level"], row["a"]["langfuse.observation.status_message"]) == (
        "WARNING",
        "loki answered 503",
    )


def test_without_keys_nothing_is_traced() -> None:
    off = tracer_from_env({"LANGFUSE_PUBLIC_KEY": "pk-lf-only-one"})
    assert not off.enabled and not tracer_from_env({}).enabled

    def node(state: Any) -> dict[str, Any]:
        return {}

    assert off.node("triage", node) is node  # the graph is built with the nodes themselves
    with off.observe("x") as observation, off.alert("inc-1", "e1", "order-service", {}) as root:
        assert observation is NOTHING and root is NOTHING
    off.flush()
    off.shutdown()


def test_the_settings() -> None:
    key = f"pk-lf-test-{uuid4().hex}"
    on = tracer_from_env({"LANGFUSE_PUBLIC_KEY": key, "LANGFUSE_SECRET_KEY": "sk", "LANGFUSE_BASE_URL": CLOSED + "/"})
    try:
        assert on.enabled and on.base_url == CLOSED
    finally:
        on.shutdown()
    eu = tracer_from_env({"LANGFUSE_PUBLIC_KEY": " ", "LANGFUSE_SECRET_KEY": "sk"})
    assert not eu.enabled and eu.base_url == "https://cloud.langfuse.com"


def test_an_unreachable_langfuse_doesnt_hold_an_investigation_up() -> None:
    client = Langfuse(
        public_key=f"pk-lf-test-{uuid4().hex}",
        secret_key="sk",
        base_url=CLOSED,  # the real exporter, to an address where nothing answers
        timeout=1,
        tracer_provider=TracerProvider(),
    )
    tracer = Tracer(client, CLOSED)
    graph = build_graph(InMemorySaver(serde=serializer()), tracer)
    started = time.monotonic()
    state = run_alert(graph, "inc-1", make_alert("e1", service="api-gateway"), FakeTools(), None, tracer)
    took = time.monotonic() - started
    started = time.monotonic()
    tracer.shutdown()  # tries to send what's queued, fails, logs it
    closing = time.monotonic() - started

    assert state.status == "investigating" and len(state.evidence) > 10  # the investigation as without tracing
    assert took < 5, took  # sending happens in the background
    assert closing < 20, closing  # and gives up


# ── Reading a trace back: the API CI's check uses ────────────────────────────────────────────────────────────────────
class FakeLangfuse(BaseHTTPRequestHandler):
    pages: list[dict[str, Any]] = []
    requests: list[tuple[dict[str, list[str]], str | None]] = []
    status = 200

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        url = urlparse(self.path)
        query = parse_qs(url.query)
        type(self).requests.append((query, self.headers.get("Authorization")))
        if url.path != "/api/public/v2/observations" or self.status != 200:
            self.send_response(self.status if self.status != 200 else 404)
            self.end_headers()
            return
        page = self.pages[1] if query.get("cursor") == ["page-2"] else self.pages[0]
        body = json.dumps(page).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def fake_langfuse() -> Iterator[str]:
    FakeLangfuse.requests, FakeLangfuse.status = [], 200
    FakeLangfuse.pages = [
        {
            "data": [{"type": "AGENT", "name": "alert e1", "level": "DEFAULT", "projectId": "p1"}],
            "meta": {"cursor": "page-2"},
        },
        {"data": [{"type": "GENERATION", "name": "llm verify", "level": "WARNING"}], "meta": {}},
    ]
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLangfuse)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_the_trace_read_back_page_by_page(fake_langfuse: str, capsys: pytest.CaptureFixture[str]) -> None:
    env = {"LANGFUSE_PUBLIC_KEY": "pk-lf-1", "LANGFUSE_SECRET_KEY": "sk-lf-2", "LANGFUSE_BASE_URL": fake_langfuse}
    found = stored("inc-1", env)

    assert [o["name"] for o in found] == ["alert e1", "llm verify"]
    query, login = FakeLangfuse.requests[0]
    assert login == "Basic " + base64.b64encode(b"pk-lf-1:sk-lf-2").decode()  # the keys only in the header
    assert query["traceId"] == [trace_id("inc-1")] and query["fields"] == ["core,basic"] and "fromStartTime" in query
    assert FakeLangfuse.requests[1][0]["cursor"] == ["page-2"]


def test_the_check_command(
    fake_langfuse: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in (("PUBLIC_KEY", "pk"), ("SECRET_KEY", "sk"), ("BASE_URL", fake_langfuse)):
        monkeypatch.setenv(f"LANGFUSE_{name}", value)
    assert main(["inc-1"]) == 0
    line = json.loads(capsys.readouterr().out)
    assert line == {
        "traceId": trace_id("inc-1"),
        "observations": 2,
        "types": {"AGENT": 1, "GENERATION": 1},
        "names": ["alert e1", "llm verify"],
        "levels": ["WARNING"],
        "url": f"{fake_langfuse}/project/p1/traces/{trace_id('inc-1')}",
    }

    FakeLangfuse.status = 401  # wrong keys
    assert main(["inc-1"]) == 1
    assert "HTTPError" in json.loads(capsys.readouterr().out)["error"]
    assert main([]) == 2


def test_store_memory_has_a_span_only_when_it_stores_something(
    langfuse: tuple[Tracer, InMemorySpanExporter],
) -> None:
    """11.1: the trace keeps one span per timeline line (investigation-check.sh counts them), so the memory step that
    most runs pass through without doing anything must not leave one."""
    from datetime import UTC, datetime

    from langgraph.checkpoint.memory import InMemorySaver as Saver

    from app.embedding import FakeEmbedder
    from app.graph import config
    from app.investigation import Context
    from app.memory import LocalVectors, Memory
    from app.state import Hypothesis

    tracer, exporter = langfuse
    memory = Memory(FakeEmbedder(), LocalVectors())
    graph = build_graph(Saver(serde=serializer()), tracer, memory)

    def conclude(root: Hypothesis, incident: str) -> None:
        values = {
            "incident_id": incident,
            "alerts": [make_alert(f"e-{incident}", root.root_service)],
            "status": "diagnosed",
            "root_cause": root,
            "affected_services": [root.root_service],
        }
        graph.update_state(config(incident), values, as_node="conclude")
        graph.invoke(None, config(incident), context=Context(clock=lambda: datetime(2026, 12, 20, tzinfo=UTC)))

    def claim(category: str) -> Hypothesis:
        return Hypothesis(
            id="h1",
            statement="s",
            root_service="order-service",
            category=category,
            confidence=0.9,
            supporting=["m:1"],
            contradicting=[],
        )

    conclude(claim("faulty_release"), "waits")  # a plan for an admin: nothing to remember yet
    assert [r["name"] for r in observed(tracer, exporter)].count("store_memory") == 0
    conclude(claim("transient"), "done")  # no action: an outcome, remembered
    assert [r["name"] for r in observed(tracer, exporter)].count("store_memory") == 1
