"""The investigation (step 9.3) through the real graph, on HAND-MADE tool answers shaped like C05: order-service
answers 500 to 30 % of requests, and the detector alarms on the api-gateway that passes them on. Its error is new in
the last 5 minutes; an optimistic-lock warning is the shop's background, there before too (9.7). What the real tool
servers answer is checked in test_mcp_recorded.py and, end to end, by agent-check.sh on the CI cluster."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver

from app.comparison import MEASURES
from app.graph import build_graph, run_alert, serializer
from app.investigation import (
    BEFORE_MIN,
    MAX_LOOKS,
    RECENT_MIN,
    SLO_ERRORS,
    SLO_LATENCY,
    TRACE_LIMIT,
    _errors_now,
    _traces_now,
)
from app.tools import ToolAnswer, ToolSpec

AT = "2026-12-14T09:00:00Z"  # make_alert's window end: every metric, log and trace is asked for this moment
BEFORE_END = "2026-12-14T08:55:00Z"  # 9.7: the window before the last 5 minutes ends here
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


# 9.9: an alarmed signal's reading (app/signals.py), C05's shape: the gateway's 5xx share was 0 before, is 12 % now
STILL_OUT = {"low": 0.0, "high": 0.002, "now": 0.12, "max": 0.13, "min": 0.0, "slope": 0.0}
HEALED = {**STILL_OUT, "now": 0.0}  # the same spike, over by the alarm's end: "transient" stays offered


def stats(**values: float) -> dict[str, Any]:
    return {"series": [{"labels": {"stat": name}, "last": v} for name, v in values.items()]}


class FakeTools:
    """Answers like the real servers' structured answers; records every call. Thread-safe: specialists run at once."""

    def __init__(
        self,
        fail: set[tuple[str, str]] = frozenset(),  # type: ignore[assignment]
        signal: dict[str, float] = STILL_OUT,
    ) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._fail = fail
        self._signal = signal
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
            case "prometheus", "query_promql" if '"stat"' in args["query"]:  # 9.9: an alarmed signal's reading
                return stats(**self._signal)
            case "prometheus", "query_promql" if '"when"' in args["query"]:  # 9.10: a metric now and before
                pairs = {"order-service": (1.0, 1.0), "api-gateway": (2.0, 2.0)}
                return {
                    "series": [
                        {"labels": {"job": job, "when": when}, "last": value}
                        for job, values in pairs.items()
                        for when, value in zip(("now", "before"), values, strict=True)
                    ]
                }
            case "prometheus", "query_promql":  # the model's own question (a probe, 9.4)
                return series(order_service=1.0, api_gateway=2.0)
            case "prometheus", "query_range":
                return {"series": [{"labels": {"job": "order-service"}, "last": 5e7, "samples": [[AT, 5e7]]}]}
            case "loki", "top_errors" if args["service"] == "order-service":
                recent = args["minutes"] == RECENT_MIN  # the fault's error is new; the lock warning is always there
                fault = {"pattern": "Order # failed", "count": 41, "exception": "IllegalStateException: injected 500"}
                background = {"pattern": "Optimistic lock failed for order #", "count": 2 if recent else 9}
                groups = [fault, background] if recent else [background]
                return {"service": "order-service", "scanned": 43 if recent else 9, "groups": groups}
            case "loki", "top_errors":
                return {"service": args["service"], "scanned": 0, "groups": []}
            case "jaeger", "find_error_traces" if args["service"] == "order-service" and args["minutes"] == RECENT_MIN:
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
    logs = by_query['loki.top_errors({"end": "2026-12-14T09:00:00Z", "minutes": 5, "service": "order-service"})']
    assert logs.timestamp == T0 and logs.summary == (
        "order-service: 2 kinds of error/warning in the last 5 min (43 lines): ×41 IllegalStateException: injected 500 "
        "(new); ×2 Optimistic lock failed for order # (×9 in the 15 min before)"
    )
    before = by_query[
        'loki.top_errors({"end": "2026-12-14T08:55:00Z", "limit": 30, "minutes": 15, "service": "order-service"})'
    ]
    assert before.timestamp == T0 - timedelta(minutes=5) and before.data_ref != logs.data_ref
    assert before.summary.startswith("order-service, the 15 min before: 1 kinds of error/warning (9 lines)")
    asked = '{"end": "2026-12-14T09:00:00Z", "limit": 20, "minutes": 5, "service": "order-service"}'
    traces = by_query[f"jaeger.find_error_traces({asked})"]
    assert traces.summary == (
        "order-service: 1 failing traces in the last 5 min (0 in the 15 min before); "
        "e.g. order-service POST /api/orders: injected 500 (new)"
    )
    rollout = by_query['kubernetes.rollout_history({"deployment": "order-service"})']
    assert "env FAULT_ERROR_RATE: (none) → 0.3" in rollout.summary  # the fault itself, as a Deployment change
    pods = by_query["kubernetes.get_pods({})"]  # the finished helm test pod is not "not well"
    assert pods.summary.startswith("1 of 2 pods not well (1 finished run-once pods left out): order-service-7d9-x1")
    alert = next(e for e in state.evidence if e.data_ref.startswith("alert:"))
    assert "api-gateway.error_share_5xx 100× its normal error" in alert.summary
    signal = next(e for e in state.evidence if e.summary.startswith("alarm signal"))  # 9.9
    assert signal.summary == (
        "alarm signal api-gateway.error_share_5xx: normal 0 % to 0.2 % in 10 min before the trouble; "
        "farthest since then 13 %; at the alarm's end 12 %: still out of normal, not recovering"
    )
    assert state.ongoing == ["api-gateway.error_share_5xx"]  # so "transient" won't be offered

    asked = {(s, t) for s, t, _ in tools.calls}
    assert ("kubernetes", "get_logs") in asked  # order-service restarted: its log before the restart
    # 2 for the dependency analysis, the metrics, and (9.9) one reading per alarmed signal
    assert sum(1 for s, t, _ in tools.calls if (s, t) == ("prometheus", "query_promql")) == 2 + len(MEASURES) + 2
    assert all(a.get("at", AT) == AT for _, _, a in tools.calls)
    asked_rollouts = [
        a["deployment"] for _, t, a in tools.calls if t == "rollout_history"
    ]  # 9.10: targets first, all 4
    assert asked_rollouts == ["order-service", "api-gateway", "inventory-service", "payment-service"]
    ends = {(t, a["minutes"], a["end"]) for _, t, a in tools.calls if t in ("top_errors", "find_error_traces")}
    assert ends == {
        (tool, minutes, end)
        for tool in ("top_errors", "find_error_traces")
        for minutes, end in ((RECENT_MIN, AT), (BEFORE_MIN, BEFORE_END))
    }

    steps = [entry.step for entry in state.timeline]
    assert steps[:2] == ["triage", "dependency_analysis"] and steps[-1] == "gather"
    assert sorted(steps[2:-1]) == ["changes_agent", "k8s_agent", "logs_agent", "metrics_agent", "traces_agent"]
    assert state.step_count == 8
    assert "root candidates: order-service" in state.timeline[1].summary


def test_a_later_alert_investigates_again_for_a_new_service_or_when_the_alarms_go_on() -> None:
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    again = make_alert("e2", service="order-service", features=("error_share_5xx",), at=timedelta(minutes=1))
    investigate(tools, first, again)
    rounds = sum(1 for s, t, _ in tools.calls if t == "service_dependencies")
    assert rounds == 1  # order-service was already looked at as the root candidate, a minute ago

    tools = FakeTools()
    new = make_alert("e3", service="payment-service", features=("restarts",), at=timedelta(minutes=2))
    state = investigate(tools, first, new)
    assert sum(1 for s, t, _ in tools.calls if t == "service_dependencies") == 2
    assert [a for _, t, a in tools.calls if t == "service_dependencies"][1]["end"] == "2026-12-14T09:02:00Z"
    assert sum(1 for e in state.evidence if e.data_ref.startswith("alert:")) == 2  # each alert once


def test_alarms_that_go_on_get_another_look_at_most_three() -> None:
    """9.7: the same service alarming again starts a look once its window ends 5 minutes or more after the moment the
    last look examined (its "last 5 minutes" are then over); never more than MAX_LOOKS."""
    tools = FakeTools()
    offsets = (0, 4, 5, 9, 10, 15, 30)  # minutes after the first alert, all api-gateway
    alerts = [make_alert(f"e{m}", service="api-gateway", at=timedelta(minutes=m)) for m in offsets]
    state = investigate(tools, *alerts)

    looked = [a["end"] for _, t, a in tools.calls if t == "service_dependencies"]
    assert looked == ["2026-12-14T09:00:00Z", "2026-12-14T09:05:00Z", "2026-12-14T09:10:00Z"] and MAX_LOOKS == 3
    assert state.looks == 3 and state.look_at == T0 + timedelta(minutes=10)  # 15 and 30: no more looks
    assert len(state.alerts) == len(offsets)
    first_of_last = state.look_evidence  # what the third look found came after the earlier looks' evidence
    assert 0 < first_of_last < len(state.evidence)
    asked = {e.timestamp for e in state.evidence[first_of_last:] if e.source in ("logs", "traces")}
    assert asked == {T0 + timedelta(minutes=10), T0 + timedelta(minutes=5)}  # its last 5 minutes, and the 15 before


def test_the_last_look_is_kept_for_trouble_that_goes_on() -> None:
    """C07 in the fifth graded run (9.10, ADR 0039): three services alarmed within 2 minutes, the third look was over
    before the lag had built up, and nothing looked again while the alarms went on for 6 more minutes."""
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    second = make_alert("e2", service="payment-service", features=("restarts",), at=timedelta(minutes=1))
    third = make_alert("e3", service="inventory-service", features=("restarts",), at=timedelta(minutes=2))
    state = investigate(tools, first, second, third)
    assert state.looks == 2
    tools = FakeTools()
    state = investigate(
        tools, first, second, third, make_alert("e4", service="payment-service", at=timedelta(minutes=6))
    )
    assert state.looks == 3 and state.look_at == T0 + timedelta(minutes=6) and state.look_cause == "new_service"


def test_a_new_service_alarming_in_the_same_poll_gets_a_look_at_once() -> None:
    """C03 in the third graded run (ADR 0030 addendum 2): order-service, the root, alarmed in the same detector poll as
    the first look's alert. 9.8 held it back for 60 s, no alert came after, and it was never looked at. A service no
    look has seen gets a look as soon as it alarms, and that look says why it began."""
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    same_poll = make_alert("e2", service="payment-service", features=("restarts",))  # the same window end
    state = investigate(tools, first, same_poll)
    assert state.looks == 2 and state.look_cause == "new_service" and "payment-service" in state.investigated
    second = [e for e in state.timeline if e.step == "dependency_analysis"][1]
    assert second.summary.startswith("look 2, because a service no look has seen alarmed (payment-service): failing:")


def test_each_look_has_its_own_steps() -> None:
    tools = FakeTools()
    state = investigate(tools, make_alert("e1"), make_alert("e2", at=timedelta(minutes=6)))
    assert state.step_count == 16 and state.look_step == 9  # the first look: 8 steps; the second: its triage, then 7


def test_before_and_now_mark_what_is_new() -> None:
    def errors(*groups: tuple[str, int], ok: bool = True) -> ToolAnswer:
        data = {"scanned": sum(n for _, n in groups), "groups": [{"pattern": p, "count": n} for p, n in groups]}
        return ToolAnswer("loki", "top_errors", {}, ok=ok, text="", data=data if ok else {})

    now = errors(("timeout #", 30), ("lock #", 2))
    assert _errors_now("s", now, errors(("lock #", 9))) == (
        "s: 2 kinds of error/warning in the last 5 min (32 lines): ×30 timeout # (new); ×2 lock # (×9 in the 15 min "
        "before)"
    )
    assert _errors_now("s", now, errors(ok=False)).endswith("×30 timeout #; ×2 lock #")  # nothing to compare: no mark
    assert _errors_now("s", errors(), errors(("lock #", 9))) == "s: no error or warning lines in the last 5 min"

    def traces(*messages: str, omitted: int = 0, ok: bool = True) -> ToolAnswer:
        failures = [{"service": "s", "operation": "GET /x", "message": m} for m in messages]
        data = {"traces": [{"failures": [f]} for f in failures], "omitted": omitted}
        return ToolAnswer("jaeger", "find_error_traces", {}, ok=ok, text="", data=data if ok else {})

    assert _traces_now("s", traces("boom"), traces("boom", omitted=19)) == (
        f"s: 1 failing traces in the last 5 min ({TRACE_LIMIT} or more in the 15 min before); "
        "e.g. s GET /x: boom (also before)"
    )
    assert _traces_now("s", traces("boom"), traces("other")).endswith("boom (new)")
    assert (
        _traces_now("s", traces("boom"), traces(ok=False))  # the window before didn't answer: no comparison
        == "s: 1 failing traces in the last 5 min; e.g. s GET /x: boom"
    )
    assert (
        _traces_now("s", traces(), traces("x", "y"))
        == "s: no failing traces in the last 5 min (2 in the 15 min before)"
    )


def test_a_second_round_adds_no_second_copy_of_the_evidence() -> None:
    """Kubernetes and GitHub are asked without a moment (`get_pods({})`, `rollout_history`): a second look asks them
    the same and gets the same answers, which must not become a second copy."""
    tools = FakeTools()
    first = make_alert("e1", service="api-gateway", features=("error_share_5xx",))
    later = make_alert("e2", service="payment-service", features=("restarts",), at=timedelta(minutes=2))
    state = investigate(tools, first, later)

    assert sum(1 for _, t, _ in tools.calls if t == "service_dependencies") == 2  # a second round did run
    assert sum(1 for _, t, a in tools.calls if t == "get_pods" and a == {}) == 2  # asked the same twice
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
