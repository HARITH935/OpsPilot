"""The investigation (step 9.3) through the real graph, on HAND-MADE tool answers shaped like C05: order-service
answers 500 to 30 % of requests, and the detector alarms on the api-gateway that passes them on. What the real tool
servers answer is checked in test_mcp_recorded.py and, end to end, by agent-check.sh on the CI cluster."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver

from app.graph import build_graph, run_alert, serializer
from app.investigation import METRICS, SLO_ERRORS, SLO_LATENCY
from app.tools import ToolAnswer, ToolSpec

AT = "2026-12-14T09:00:00Z"  # make_alert's window end: every metric, log and trace is asked for this moment
LINKS = [  # the shop's real shape (tests/data/mcp-recorded): the gateway in front, the saga's services in a circle
    ("api-gateway", "order-service"),
    ("api-gateway", "inventory-service"),
    ("order-service", "inventory-service"),
    ("inventory-service", "order-service"),
    ("order-service", "payment-service"),
    ("payment-service", "order-service"),
]


def series(**values: float) -> dict[str, Any]:
    return {"series": [{"labels": {"job": job.replace("_", "-")}, "last": v} for job, v in values.items()]}


class FakeTools:
    """Answers like the real servers' structured answers; records every call. Thread-safe: specialists run at once."""

    def __init__(self, fail: set[tuple[str, str]] = frozenset()) -> None:  # type: ignore[assignment]
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._fail = fail
        self._lock = threading.Lock()

    def call(self, server: str, tool: str, args: Mapping[str, Any]) -> ToolAnswer:
        with self._lock:
            self.calls.append((server, tool, dict(args)))
        if (server, tool) in self._fail:
            return ToolAnswer(server, tool, dict(args), ok=False, text="Loki answered 503: too busy")
        data = self._data(server, tool, args)
        return ToolAnswer(server, tool, dict(args), ok=True, text=json.dumps(data), data=data)

    def describe(self) -> list[ToolSpec]:
        """A few of the real servers' tools, as the probe (9.4) sees them."""
        query = {"type": "object", "properties": {"query": {"type": "string"}, "at": {"type": "string"}}}
        pods = {"type": "object", "properties": {"app": {"type": "string"}}}
        return [
            ToolSpec("prometheus", "query_promql", "Evaluate a PromQL query at one moment", query),
            ToolSpec("kubernetes", "get_pods", "The pods of opspilot-apps", pods),
        ]

    def _data(self, server: str, tool: str, args: Mapping[str, Any]) -> dict[str, Any]:
        match server, tool:
            case "jaeger", "service_dependencies":
                return {"edges": [{"caller": a, "callee": b, "calls": 100} for a, b in LINKS]}
            case "prometheus", "query_promql" if args["query"] == SLO_ERRORS:
                return series(api_gateway=0.12, order_service=0.30, inventory_service=0.0, payment_service=0.0)
            case "prometheus", "query_promql" if args["query"] == SLO_LATENCY:
                return series(api_gateway=0.21, order_service=0.18, inventory_service=0.02, payment_service=0.03)
            case "prometheus", "query_promql":
                return series(order_service=1.0, api_gateway=2.0)
            case "loki", "top_errors" if args["service"] == "order-service":
                group = {"pattern": "Order # failed", "count": 41, "exception": "IllegalStateException: injected 500"}
                return {"service": "order-service", "scanned": 120, "groups": [group]}
            case "loki", "top_errors":
                return {"service": args["service"], "scanned": 0, "groups": []}
            case "jaeger", "find_error_traces" if args["service"] == "order-service":
                failure = {"service": "order-service", "operation": "POST /api/orders", "message": "injected 500"}
                return {"traces": [{"trace_id": "ab" * 16, "failures": [failure]}]}
            case "jaeger", "find_error_traces":
                return {"traces": []}
            case "kubernetes", "get_pods":
                pods = [
                    {
                        "name": "order-service-7d9-x1",
                        "app": "order-service",
                        "phase": "Running",
                        "ready": "1/1",
                        "restarts": 2,
                    },
                    {"name": "redis-0", "app": "redis", "phase": "Running", "ready": "1/1", "restarts": 0},
                    {"name": "redis-test", "app": "redis", "phase": "Succeeded", "ready": "0/1", "restarts": 0},
                ]
                return {"pods": pods}
            case "kubernetes", "get_events":
                return {
                    "events": [
                        {"type": "Warning", "reason": "Unhealthy", "object": "Pod/order-service-7d9-x1", "count": 3}
                    ]
                }
            case "kubernetes", "get_logs":
                return {"lines": ["... started", "ERROR injected 500 for order 42"]}
            case "kubernetes", "rollout_history":
                change = {"revision": 2, "created": AT, "changes": ["env FAULT_ERROR_RATE: (none) → 0.3"]}
                return {"revision": 2, "replicas": 1, "ready": 1, "revisions": [change]}
            case "github", "recent_commits":
                return {
                    "commits": [{"sha": "1912dcc", "time": AT, "author": "HARITH935", "title": "feat(agent): tools"}]
                }
        raise AssertionError(f"no fake answer for {server}.{tool}")


def investigate(tools: FakeTools, *alerts: Any) -> Any:
    graph = build_graph(InMemorySaver(serde=serializer()))
    state = None
    for alert in alerts:
        state = run_alert(graph, "inc-1", alert, tools)
    return state


def test_c05_the_root_is_behind_the_gateway_and_every_source_answered() -> None:
    tools = FakeTools()
    state = investigate(tools, make_alert("e1", service="api-gateway", features=("error_share_5xx",)))

    assert state.root_candidates == ["order-service"]  # failing deeper than the alarming gateway
    assert state.blast_radius == ["api-gateway"]
    assert state.investigated == ["api-gateway", "order-service"]
    assert state.status == "investigating"
    assert {e.source for e in state.evidence} == {"metrics", "logs", "traces", "k8s", "changes"}
    assert len({e.data_ref for e in state.evidence}) == len(state.evidence)  # every piece citable on its own
    assert all(e.query and e.detail for e in state.evidence)

    by_query = {e.query: e for e in state.evidence}
    logs = by_query['loki.top_errors({"end": "2026-12-14T09:00:00Z", "minutes": 15, "service": "order-service"})']
    assert logs.timestamp == T0 and "×41: IllegalStateException: injected 500" in logs.summary
    rollout = by_query['kubernetes.rollout_history({"deployment": "order-service"})']
    assert "env FAULT_ERROR_RATE: (none) → 0.3" in rollout.summary  # the fault itself, as a Deployment change
    pods = by_query["kubernetes.get_pods({})"]  # the finished helm test pod is not "not well"
    assert pods.summary.startswith("1 of 2 pods not well (1 finished run-once pods left out): order-service-7d9-x1")
    alert = next(e for e in state.evidence if e.data_ref.startswith("alert:"))
    assert "api-gateway.error_share_5xx 100× its normal error" in alert.summary

    asked = {(s, t) for s, t, _ in tools.calls}
    assert ("kubernetes", "get_logs") in asked  # order-service restarted: its log before the restart
    assert sum(1 for s, t, _ in tools.calls if (s, t) == ("prometheus", "query_promql")) == 2 + len(METRICS)
    assert all(a.get("end", AT) == AT and a.get("at", AT) == AT for _, _, a in tools.calls)

    steps = [entry.step for entry in state.timeline]
    assert steps[:2] == ["triage", "dependency_analysis"] and steps[-1] == "gather"
    assert sorted(steps[2:-1]) == ["changes_agent", "k8s_agent", "logs_agent", "metrics_agent", "traces_agent"]
    assert state.step_count == 8
    assert "root candidates: order-service" in state.timeline[1].summary


def test_a_later_alert_investigates_again_only_for_a_new_service() -> None:
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    again = make_alert("e2", service="order-service", features=("error_share_5xx",), at=timedelta(minutes=1))
    investigate(tools, first, again)
    rounds = sum(1 for s, t, _ in tools.calls if t == "service_dependencies")
    assert rounds == 1  # order-service was already looked at as the root candidate

    tools = FakeTools()
    new = make_alert("e3", service="payment-service", features=("restarts",), at=timedelta(minutes=2))
    state = investigate(tools, first, new)
    assert sum(1 for s, t, _ in tools.calls if t == "service_dependencies") == 2
    assert [a for _, t, a in tools.calls if t == "service_dependencies"][1]["end"] == "2026-12-14T09:02:00Z"
    assert sum(1 for e in state.evidence if e.data_ref.startswith("alert:")) == 2  # each alert once


def test_a_second_round_for_the_same_moment_adds_no_second_copy_of_the_evidence() -> None:
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    same_poll = make_alert("e2", service="payment-service", features=("restarts",))  # the same window end
    state = investigate(tools, first, same_poll)

    assert sum(1 for _, t, _ in tools.calls if t == "service_dependencies") == 2  # a second round did run
    refs = [e.data_ref for e in state.evidence]
    assert len(refs) == len(set(refs))  # an id names one piece of evidence: 9.4's claims cite it


def test_a_tool_without_an_answer_is_evidence_too() -> None:
    state = investigate(FakeTools(fail={("loki", "top_errors")}), make_alert("e1", service="order-service"))
    missing = [e for e in state.evidence if e.source == "logs"]
    assert missing and all(e.summary == "no answer: Loki answered 503: too busy" for e in missing)
    assert state.timeline[-1].summary.endswith(f"{len(missing)} calls without an answer")


def test_the_handler_opens_one_tool_session_per_alert_and_counts_rounds() -> None:
    from contextlib import contextmanager

    from app.consumer import Handler
    from app.main import tools_factory
    from app.store import MemoryStore

    sessions: list[str] = []
    tools = FakeTools()

    @contextmanager
    def session() -> Any:
        sessions.append("open")
        yield tools
        sessions.append("closed")

    graph = build_graph(InMemorySaver(serde=serializer()))
    handler = Handler(store=MemoryStore(), graph=graph, publisher=_Published(), tools=session)
    handler.handle(make_alert("e1", service="api-gateway").model_dump_json(by_alias=True).encode())
    handler.handle(
        make_alert("e2", service="api-gateway", at=timedelta(minutes=1)).model_dump_json(by_alias=True).encode()
    )
    assert sessions == ["open", "closed", "open", "closed"] and handler.counters.investigations == 1

    assert tools_factory({}) is None  # no tool settings (a laptop, 9.1's tests): triage only
    assert callable(tools_factory({"PROMETHEUS_URL": "http://prometheus:9090"}))  # nothing starts until it's called


class _Published:
    def publish(self, key: str, value: bytes) -> None:  # the timeline topic: not what this test is about
        pass
