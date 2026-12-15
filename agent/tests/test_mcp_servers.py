"""The five tool servers, each called through a real MCP client (in-process), on HAND-MADE answers written in each
API's documented format: edge cases a healthy cluster rarely shows (NaN, OOM kills, a crash loop, 30 series, a
binary file). What the real systems answered is replayed in test_mcp_recorded.py. One test starts a server as a
child process and speaks MCP with it over stdio, as the agent does."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.types import CallToolResult

from mcp_servers import github, jaeger, kubernetes, loki, prometheus
from mcp_servers.common import ANSWER_LIMIT, Exchange, Replay
from mcp_servers.launch import SERVERS, parameters

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
T0 = int(NOW.timestamp())


def made(path: str, body: Any, status: int = 200, /, **params: str) -> Exchange:  # `/`: params may say path=
    """A hand-made exchange: `body` as the API would answer `path` with `params`."""
    text = body if isinstance(body, str) else json.dumps(body)
    return Exchange(server="hand-made", at="", path=path, params=params, status=status, text=text)


def call(server: MCPServer, tool: str, args: dict[str, Any] | None = None) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, args or {})

    return asyncio.run(go())


def answer(result: CallToolResult) -> dict[str, Any]:
    """The structured answer, after checking that the text a model reads is JSON of at most 4 KB."""
    assert not result.is_error, result.content
    text = result.content[0].text  # type: ignore[union-attr]
    assert len(text.encode()) <= ANSWER_LIMIT
    structured = dict(result.structured_content or {})
    assert json.loads(text).keys() <= structured.keys()  # the same answer, its default values left out
    return structured


def error(result: CallToolResult) -> str:
    assert result.is_error
    return str(result.content[0].text)  # type: ignore[union-attr]


# ── prometheus ───────────────────────────────────────────────────────────────────────────────────────────────────────
def prom(*exchanges: Exchange) -> tuple[MCPServer, Replay]:
    http = Replay(exchanges, prometheus.VOLATILE)
    return prometheus.build(http, clock=lambda: NOW), http


def ok(data: dict[str, Any]) -> dict[str, Any]:
    return {"status": "success", "data": data}


def test_prometheus_window_keeps_the_biggest_series_within_4_kb() -> None:
    matrix = [
        {"metric": {"job": f"svc-{i}"}, "values": [[T0 - 900 + 15 * k, str(k * i / 7)] for k in range(61)]}
        for i in range(30)
    ]
    server, http = prom(
        made("/api/v1/query_range", ok({"resultType": "matrix", "result": matrix}), query="up", step="15")
    )
    got = answer(call(server, "query_range", {"query": "up"}))
    assert got["start"] == "2026-12-14T09:45:00Z" and got["end"] == "2026-12-14T10:00:00Z"
    assert [s["labels"]["job"] for s in got["series"][:2]] == ["svc-29", "svc-28"]  # biggest last value first
    assert got["omitted"] == 30 - len(got["series"]) > 0
    first = got["series"][0]
    assert first["points"] == 61 and first["min"] == 0.0 and first["max"] == first["last"]
    assert len(first["samples"]) == 12 and first["samples"][0][0] == "2026-12-14T09:45:00Z"
    assert first["samples"][-1] == ["2026-12-14T10:00:00Z", first["last"]]
    assert http.asked[0][1] == {"query": "up", "start": f"{T0 - 900}.000", "end": f"{T0}.000", "step": "15"}


def test_prometheus_instant_query_with_nan_and_a_given_time() -> None:
    vector = [{"metric": {"job": "a"}, "value": [T0, "NaN"]}, {"metric": {"job": "b"}, "value": [T0, "0.25"]}]
    server, http = prom(made("/api/v1/query", ok({"resultType": "vector", "result": vector}), query="x"))
    got = answer(call(server, "query_promql", {"query": "x", "at": "2026-12-14T09:00:00Z"}))
    assert got["series"] == [
        {"labels": {"job": "b"}, "last": 0.25, "points": 1, "min": None, "max": None, "samples": []},
        {"labels": {"job": "a"}, "last": "NaN", "points": 1, "min": None, "max": None, "samples": []},
    ]
    assert got["at"] == "2026-12-14T09:00:00Z" and http.asked[0][1]["time"] == f"{T0 - 3600}.000"


def test_prometheus_scalar_and_empty() -> None:
    server, _ = prom(
        made("/api/v1/query", ok({"resultType": "scalar", "result": [T0, "3"]}), query="scalar(1)"),
        made("/api/v1/query", ok({"resultType": "vector", "result": []}), query="nothing"),
    )
    assert answer(call(server, "query_promql", {"query": "scalar(1)"}))["series"][0]["last"] == 3.0
    assert answer(call(server, "query_promql", {"query": "nothing"}))["series"] == []


def test_prometheus_explains_a_bad_query_and_refuses_a_too_long_window() -> None:
    bad = {"status": "error", "errorType": "bad_data", "error": "1:5: parse error: unclosed left parenthesis"}
    server, _ = prom(made("/api/v1/query", bad, 400, query="sum("))
    assert "Prometheus answered 400: 1:5: parse error" in error(call(server, "query_promql", {"query": "sum("}))
    assert "less than or equal to 60" in error(call(server, "query_range", {"query": "up", "minutes": 600}))


def test_prometheus_alerts_firing_first() -> None:
    alerts = {
        "alerts": [
            {
                "labels": {"alertname": "Watchdog", "severity": "none"},
                "annotations": {},
                "state": "firing",
                "activeAt": "2026-12-14T08:00:00Z",
                "value": "1e+00",
            },
            {
                "labels": {"alertname": "OpsPilotHighLatency", "severity": "warning", "service": "payment-service"},
                "annotations": {"summary": "p95 over 300 ms"},
                "state": "pending",
                "activeAt": "2026-12-14T09:58:00Z",
                "value": "4.1e-01",
            },
            {
                "labels": {"alertname": "OpsPilotErrors", "severity": "critical", "service": "order-service"},
                "annotations": {"description": "5xx over 1 %"},
                "state": "firing",
                "activeAt": "2026-12-14T09:59:00Z",
                "value": "5e-02",
            },
        ]
    }
    server, _ = prom(made("/api/v1/alerts", ok(alerts)))
    got = answer(call(server, "list_alerts"))["alerts"]
    assert [(a["name"], a["state"]) for a in got] == [
        ("Watchdog", "firing"),
        ("OpsPilotErrors", "firing"),
        ("OpsPilotHighLatency", "pending"),
    ]
    assert got[1]["severity"] == "critical" and got[1]["labels"] == {"service": "order-service"}
    assert got[1]["summary"] == "5xx over 1 %"


# ── loki ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def ns(seconds_before: int) -> str:
    return str((T0 - seconds_before) * 1_000_000_000)


def stream(labels: dict[str, str], *lines: tuple[int, str]) -> dict[str, Any]:
    return {"stream": labels, "values": [[ns(before), text] for before, text in lines]}


def test_loki_lines_merged_newest_first_with_level_trace_and_exception() -> None:
    order = {"service_name": "order-service"}
    streams = [
        stream(
            {**order, "severity_text": "INFO", "trace_id": "a" * 32}, (30, "order 1 created"), (10, "order 2 created")
        ),
        stream(
            {
                **order,
                "severity_text": "ERROR",
                "trace_id": "b" * 32,
                "exception_type": "java.net.ConnectException",
                "exception_message": "Connection refused",
            },
            (20, "payment call failed"),
        ),
    ]
    server = loki.build(
        Replay(
            [
                made(
                    "/loki/api/v1/query_range",
                    ok({"resultType": "streams", "result": streams}),
                    query="{x}",
                    limit="30",
                    direction="backward",
                )
            ],
            loki.VOLATILE,
        ),
        clock=lambda: NOW,
    )
    got = answer(call(server, "query_logql", {"query": "{x}"}))
    assert [line["message"] for line in got["lines"]] == ["order 2 created", "payment call failed", "order 1 created"]
    failed = got["lines"][1]
    assert failed["level"] == "error" and failed["trace_id"] == "b" * 32 and failed["service"] == "order-service"
    assert failed["exception"] == "java.net.ConnectException: Connection refused"
    assert failed["time"] == "2026-12-14T09:59:40Z"


def test_loki_metric_query_gives_series() -> None:
    matrix = [{"metric": {"service_name": "order-service"}, "values": [[T0 - 60, "4"], [T0, "7"]]}]
    server = loki.build(
        Replay(
            [
                made(
                    "/loki/api/v1/query_range",
                    ok({"resultType": "matrix", "result": matrix}),
                    query="count",
                    limit="30",
                    direction="backward",
                )
            ],
            loki.VOLATILE,
        ),
        clock=lambda: NOW,
    )
    got = answer(call(server, "query_logql", {"query": "count"}))
    assert got["lines"] == [] and got["series"][0]["last"] == 7.0


def test_loki_top_errors_groups_lines_that_differ_only_in_numbers_and_ids() -> None:
    pay = {"service_name": "payment-service", "detected_level": "error"}
    streams = [
        stream({**pay, "trace_id": "c" * 32}, (5, "payment 3f2a1b4c-1111-2222-3333-444455556666 failed after 2000 ms")),
        stream(
            {**pay, "trace_id": "d" * 32}, (50, "payment 9e8d7c6b-1111-2222-3333-444455556666 failed after 2004 ms")
        ),
        stream({**pay, "detected_level": "warn"}, (20, "breaker open")),
        stream(
            {**pay, "trace_id": "e" * 32}, (100, "payment 00000000-1111-2222-3333-444455556666 failed after 1999 ms")
        ),
    ]
    http = Replay(
        [
            made(
                "/loki/api/v1/query_range",
                ok({"resultType": "streams", "result": streams}),
                limit="500",
                direction="backward",
                query='{service_name="payment-service"} | severity_text=~"(?i)(error|warn.*|fatal|critical)" '
                'or detected_level=~"(?i)(error|warn.*|fatal|critical)"',
            )
        ],
        loki.VOLATILE,
    )
    got = answer(call(loki.build(http, clock=lambda: NOW), "top_errors", {"service": "payment-service"}))
    assert got["scanned"] == 4 and got["capped"] is False
    first, second = got["groups"]
    assert first["pattern"] == "payment # failed after # ms" and first["count"] == 3
    assert (
        first["trace_id"] == "c" * 32
        and first["last"] == "2026-12-14T09:59:55Z"
        and first["first"] == "2026-12-14T09:58:20Z"
    )
    assert second["pattern"] == "breaker open" and second["level"] == "warn"


def test_loki_refuses_a_service_name_that_would_change_the_query() -> None:
    server = loki.build(Replay([]), clock=lambda: NOW)
    assert "validation error" in error(call(server, "top_errors", {"service": 'x"} or {job=~".+'}))


# ── jaeger ───────────────────────────────────────────────────────────────────────────────────────────────────────────
NS = T0 * 1_000_000_000
TRACE = "f" * 32


def span(
    span_id: str,
    operation: str,
    start_ms: float,
    duration_ms: float,
    parent: str = "",
    status: dict[str, Any] | None = None,
    events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One span as API v3 answers it (OTLP JSON): hex ids, times as nanoseconds in strings."""
    begin = NS + int(start_ms * 1_000_000)
    return {
        "traceId": TRACE,
        "spanId": span_id,
        "parentSpanId": parent,
        "name": operation,
        "startTimeUnixNano": str(begin),
        "endTimeUnixNano": str(begin + int(duration_ms * 1_000_000)),
        "status": status or {},
        "events": events or [],
    }


def resource(service: str, *spans: dict[str, Any]) -> dict[str, Any]:
    attributes = [{"key": "service.name", "value": {"stringValue": service}}]
    return {"resource": {"attributes": attributes}, "scopeSpans": [{"scope": {"name": "otel"}, "spans": list(spans)}]}


EXCEPTION = {
    "name": "exception",
    "timeUnixNano": str(NS),
    "attributes": [
        {"key": "exception.type", "value": {"stringValue": "java.lang.IllegalStateException"}},
        {"key": "exception.message", "value": {"stringValue": "provider down"}},
    ],
}
FAILED_TRACE = {
    "result": {
        "resourceSpans": [
            resource(
                "order-service", span("s2", "POST /api/orders", 2, 110, "s1"), span("s3", "SELECT orders", 5, 3, "s2")
            ),
            resource(
                "payment-service",
                span("s4", "orders.events process", 40, 60, "s2", {"code": 2}, [EXCEPTION]),  # 2 = STATUS_CODE_ERROR
            ),
            resource("api-gateway", span("s1", "POST /api/orders", 0, 120.4)),
        ]
    }
}
NO_TRACES = {"error": {"httpCode": 404, "message": "No traces found"}}


def test_jaeger_error_traces_summarised_with_their_failures() -> None:
    http = Replay(
        [
            made(
                "/api/v3/traces",
                FAILED_TRACE,
                **{
                    "query.serviceName": "payment-service",
                    "query.searchDepth": "10",
                    "query.attributes": '{"error": "true"}',
                },
            ),
            made(
                "/api/v3/traces",
                NO_TRACES,
                404,
                **{
                    "query.serviceName": "inventory-service",
                    "query.searchDepth": "10",
                    "query.attributes": '{"error": "true"}',
                },
            ),
        ],
        jaeger.VOLATILE,
    )
    server = jaeger.build(http, clock=lambda: NOW)
    got = answer(call(server, "find_error_traces", {"service": "payment-service"}))
    (trace,) = got["traces"]
    assert trace["root"] == "api-gateway: POST /api/orders" and trace["spans"] == 4
    assert trace["services"] == ["api-gateway", "order-service", "payment-service"]
    assert trace["failures"] == [
        {
            "service": "payment-service",
            "operation": "orders.events process",
            "message": "java.lang.IllegalStateException: provider down",
        }
    ]
    assert trace["duration_ms"] == 120.4 and trace["start"] == "2026-12-14T10:00:00Z"
    assert http.asked[0][1]["query.startTimeMin"] == "2026-12-14T09:45:00Z"
    assert http.asked[0][1]["query.startTimeMax"] == "2026-12-14T10:00:00Z"
    assert answer(call(server, "find_error_traces", {"service": "inventory-service"}))["traces"] == []  # none: no error


def test_jaeger_a_missing_route_is_an_error_not_an_empty_answer() -> None:
    # The first CI run's lesson: Jaeger 2.x had removed the old search, and "404 page not found" read as "no traces".
    http = Replay(
        [
            made(
                "/api/v3/traces",
                "404 page not found\n",
                404,
                **{
                    "query.serviceName": "order-service",
                    "query.searchDepth": "10",
                    "query.attributes": '{"error": "true"}',
                },
            )
        ],
        jaeger.VOLATILE,
    )
    message = error(call(jaeger.build(http, clock=lambda: NOW), "find_error_traces", {"service": "order-service"}))
    assert "Jaeger answered 404: 404 page not found" in message


def test_jaeger_trace_lists_failing_spans_first_then_the_longest() -> None:
    http = Replay(
        [
            made(f"/api/v3/traces/{TRACE}", FAILED_TRACE),
            made(f"/api/v3/traces/{'0' * 32}", NO_TRACES, 404),
        ]
    )
    server = jaeger.build(http, clock=lambda: NOW)
    got = answer(call(server, "get_trace", {"trace_id": "F" * 32}))
    assert [(s["service"], s["operation"]) for s in got["spans"]][:3] == [
        ("payment-service", "orders.events process"),
        ("api-gateway", "POST /api/orders"),
        ("order-service", "POST /api/orders"),
    ]
    assert got["spans"][0]["parent"] == "order-service" and got["spans"][0]["start_ms"] == 40.0
    assert got["spans"][0]["message"] == "java.lang.IllegalStateException: provider down"
    assert got["spans"][3]["parent"] is None  # SELECT orders: called from inside order-service itself
    assert got["duration_ms"] == 120.4 and got["services"] == ["api-gateway", "order-service", "payment-service"]
    assert "Jaeger has no trace" in error(call(server, "get_trace", {"trace_id": "0" * 32}))
    assert "validation error" in error(call(server, "get_trace", {"trace_id": "../../api/services"}))


def test_jaeger_dependencies_busiest_first() -> None:
    links = [
        {"parent": "order-service", "child": "inventory-service", "callCount": 40},
        {"parent": "api-gateway", "child": "order-service", "callCount": 90},
    ]
    http = Replay([made("/api/dependencies", {"data": links}, lookback="900000")], jaeger.VOLATILE)
    got = answer(call(jaeger.build(http, clock=lambda: NOW), "service_dependencies"))
    assert [(e["caller"], e["callee"], e["calls"]) for e in got["edges"]] == [
        ("api-gateway", "order-service", 90),
        ("order-service", "inventory-service", 40),
    ]
    assert http.asked[0][1]["endTs"] == str(T0 * 1000)


# ── kubernetes ───────────────────────────────────────────────────────────────────────────────────────────────────────
def pod(
    name: str,
    app: str,
    *,
    ready: bool = True,
    restarts: int = 0,
    waiting: str | None = None,
    died: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = {"waiting": {"reason": waiting}} if waiting else {"running": {"startedAt": "2026-12-14T09:00:00Z"}}
    return {
        "metadata": {"name": name, "labels": {"app.kubernetes.io/name": app}},
        "spec": {
            "nodeName": "opspilot-worker",
            "containers": [
                {
                    "name": app,
                    "image": f"ghcr.io/harith935/opspilot-{app}:sha-1234567",
                    "resources": {"limits": {"memory": "512Mi"}},
                }
            ],
        },
        "status": {
            "phase": "Running",
            "startTime": "2026-12-14T08:00:00Z",
            "containerStatuses": [
                {
                    "name": app,
                    "ready": ready,
                    "restartCount": restarts,
                    "state": state,
                    "lastState": {"terminated": died} if died else {},
                }
            ],
        },
    }


def kube(*exchanges: Exchange) -> MCPServer:
    return kubernetes.build(Replay(exchanges), clock=lambda: NOW)


def test_kubernetes_pods_unhealthy_first() -> None:
    pods = [
        pod("order-service-1", "order-service"),
        pod(
            "payment-service-1",
            "payment-service",
            ready=False,
            restarts=4,
            waiting="CrashLoopBackOff",
            died={"reason": "Error", "exitCode": 1, "finishedAt": "2026-12-14T09:58:00Z"},
        ),
        pod(
            "inventory-service-1",
            "inventory-service",
            restarts=1,
            died={"reason": "OOMKilled", "exitCode": 137, "finishedAt": "2026-12-14T09:30:00Z"},
        ),
    ]
    got = answer(call(kube(made("/api/v1/namespaces/opspilot-apps/pods", {"items": pods})), "get_pods"))
    assert [p["name"] for p in got["pods"]] == ["payment-service-1", "inventory-service-1", "order-service-1"]
    payment, inventory, _ = got["pods"]
    assert payment["ready"] == "0/1" and payment["waiting"] == "CrashLoopBackOff" and payment["restarts"] == 4
    assert inventory["last_exit"] == "OOMKilled (exit 137) at 2026-12-14T09:30:00Z"
    assert inventory["images"] == ["opspilot-inventory-service:sha-1234567"] and inventory["memory_limit"] == "512Mi"


def test_kubernetes_only_open_namespaces_and_plain_names() -> None:
    server = kube()
    assert "namespace opspilot-data is not open to the agent" in error(
        call(server, "get_pods", {"namespace": "opspilot-data"})
    )
    assert "validation error" in error(call(server, "get_logs", {"pod": "../../secrets"}))


def test_kubernetes_events_of_the_window_warnings_first() -> None:
    events = [
        {
            "type": "Normal",
            "reason": "Pulled",
            "involvedObject": {"kind": "Pod", "name": "p1"},
            "message": "pulled",
            "count": 1,
            "lastTimestamp": "2026-12-14T09:59:00Z",
        },
        {
            "type": "Warning",
            "reason": "BackOff",
            "involvedObject": {"kind": "Pod", "name": "p1"},
            "message": "Back-off restarting failed container",
            "count": 7,
            "lastTimestamp": "2026-12-14T09:50:00Z",
        },
        {
            "type": "Warning",
            "reason": "Unhealthy",
            "involvedObject": {"kind": "Pod", "name": "p2"},
            "message": "Readiness probe failed",
            "eventTime": "2026-12-14T09:55:00.123456Z",
            "series": {"count": 3},
        },
        {
            "type": "Warning",
            "reason": "Old",
            "involvedObject": {"kind": "Pod", "name": "p3"},
            "message": "old",
            "lastTimestamp": "2026-12-14T08:00:00Z",
        },
    ]
    got = answer(call(kube(made("/api/v1/namespaces/opspilot-apps/events", {"items": events})), "get_events"))
    assert [(e["reason"], e["count"]) for e in got["events"]] == [("Unhealthy", 3), ("BackOff", 7), ("Pulled", 1)]
    assert got["since"] == "2026-12-14T09:30:00Z" and got["events"][0]["last"] == "2026-12-14T09:55:00Z"


def test_kubernetes_logs_shortened_and_cut_from_the_old_end() -> None:
    flat = {
        "@timestamp": "2026-12-14T09:59:00.1Z",
        "log.level": "ERROR",
        "log.logger": "com.opspilot.order.Saga",
        "message": "payment timed out",
        "error.type": "java.util.concurrent.TimeoutException",
        "error.message": "2 s",
        "trace_id": "ab" * 16,
        "process.pid": 1,
        "ecs.version": "8.11",
    }
    nested = {"@timestamp": "2026-12-14T09:59:01Z", "log": {"level": "INFO", "logger": "x.Y"}, "message": "ok"}
    text = "\n".join([json.dumps(flat), json.dumps(nested), "plain text line"]) + "\n"
    server = kube(made("/api/v1/namespaces/opspilot-apps/pods/order-1/log", text, tailLines="50", previous="false"))
    lines = answer(call(server, "get_logs", {"pod": "order-1"}))["lines"]
    assert lines == [
        "2026-12-14T09:59:00.1Z ERROR Saga: payment timed out | java.util.concurrent.TimeoutException: 2 s "
        f"[trace {'ab' * 16}]",
        "2026-12-14T09:59:01Z INFO Y: ok",
        "plain text line",
    ]
    many = "\n".join(f"line {i:03d} " + "x" * 100 for i in range(200))
    server = kube(made("/api/v1/namespaces/opspilot-apps/pods/order-1/log", many, tailLines="200", previous="false"))
    got = answer(call(server, "get_logs", {"pod": "order-1", "tail": 200}))
    assert got["lines"][-1].startswith("line 199") and got["omitted"] == 200 - len(got["lines"]) > 0


def test_kubernetes_logs_explain_a_missing_previous_container() -> None:
    status = {
        "kind": "Status",
        "status": "Failure",
        "reason": "BadRequest",
        "message": 'previous terminated container "order-service" in pod "order-1" not found',
    }
    server = kube(
        made("/api/v1/namespaces/opspilot-apps/pods/order-1/log", status, 400, tailLines="50", previous="true")
    )
    assert "previous terminated container" in error(call(server, "get_logs", {"pod": "order-1", "previous": True}))


def replicaset(
    revision: int,
    env: list[dict[str, Any]],
    image: str = "sha-1111111",
    owner: str = "payment-service",
    restarted: str | None = None,
) -> dict[str, Any]:
    annotations = {"kubectl.kubernetes.io/restartedAt": restarted} if restarted else {}
    return {
        "metadata": {
            "name": f"{owner}-{revision}",
            "creationTimestamp": f"2026-12-14T0{revision}:00:00Z",
            "annotations": {"deployment.kubernetes.io/revision": str(revision)},
            "ownerReferences": [{"kind": "Deployment", "name": owner}],
        },
        "spec": {
            "template": {
                "metadata": {"annotations": annotations},
                "spec": {
                    "containers": [
                        {
                            "name": "payment-service",
                            "image": f"ghcr.io/harith935/opspilot-payment-service:{image}",
                            "env": env,
                            "resources": {"limits": {"memory": "512Mi"}},
                        }
                    ]
                },
            }
        },
        "status": {"replicas": 1 if revision == 3 else 0},
    }


def test_kubernetes_rollout_history_says_what_changed() -> None:
    password = {"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "payments-db", "key": "password"}}}
    sets = [
        replicaset(1, [password, {"name": "PAYMENT_FAILURE_RATE", "value": "0"}]),
        replicaset(3, [password, {"name": "PAYMENT_FAILURE_RATE", "value": "0.5"}], image="sha-2222222"),
        replicaset(2, [password, {"name": "PAYMENT_FAILURE_RATE", "value": "0"}], restarted="2026-12-14T02:00:00Z"),
        replicaset(9, [], owner="payment-service-canary"),  # same labels, another owner: not this Deployment's
    ]
    deployment = {
        "metadata": {"annotations": {"deployment.kubernetes.io/revision": "3"}},
        "spec": {
            "selector": {
                "matchLabels": {"app.kubernetes.io/name": "payment-service", "app.kubernetes.io/instance": "opspilot"}
            }
        },
        "status": {
            "replicas": 1,
            "readyReplicas": 1,
            "updatedReplicas": 1,
            "conditions": [
                {"type": "Available", "status": "True", "reason": "MinimumReplicasAvailable"},
                {"type": "Progressing", "status": "True", "reason": "NewReplicaSetAvailable"},
            ],
        },
    }
    base = "/apis/apps/v1/namespaces/opspilot-apps"
    http = Replay(
        [
            made(f"{base}/deployments/payment-service", deployment),
            made(
                f"{base}/replicasets",
                {"items": sets},
                labelSelector="app.kubernetes.io/instance=opspilot,app.kubernetes.io/name=payment-service",
            ),
        ]
    )
    got = answer(call(kubernetes.build(http), "rollout_history", {"deployment": "payment-service"}))
    assert got["revision"] == 3 and got["ready"] == 1 and got["unavailable"] == 0
    assert got["conditions"] == ["Available: MinimumReplicasAvailable", "Progressing: NewReplicaSetAvailable"]
    assert [r["revision"] for r in got["revisions"]] == [3, 2, 1]
    newest, restart, first = got["revisions"]
    assert newest["changes"] == [
        "env PAYMENT_FAILURE_RATE: 0 → 0.5",
        "image payment-service: opspilot-payment-service:sha-1111111 → opspilot-payment-service:sha-2222222",
        "restarted at: 2026-12-14T02:00:00Z → (none)",
    ]
    assert restart["changes"] == ["restarted at: (none) → 2026-12-14T02:00:00Z"] and first["changes"] == []
    assert newest["replicas"] == 1 and newest["images"] == ["opspilot-payment-service:sha-2222222"]
    assert "payments-db" not in json.dumps(got)  # unchanged, so not mentioned; and a Secret's value is never read


def test_kubernetes_unknown_deployment() -> None:
    gone = {"kind": "Status", "reason": "NotFound", "message": 'deployments.apps "nope" not found'}
    server = kube(made("/apis/apps/v1/namespaces/opspilot-apps/deployments/nope", gone, 404))
    assert "no Deployment nope in opspilot-apps" in error(call(server, "rollout_history", {"deployment": "nope"}))


def test_kubernetes_reads_the_pods_token_on_every_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cafiles: list[str] = []
    monkeypatch.setattr(kubernetes.ssl, "create_default_context", lambda cafile: cafiles.append(cafile))  # no real CA
    (tmp_path / "token").write_text("first\n")
    http = kubernetes.in_cluster_http(
        {"KUBERNETES_SERVICE_HOST": "fd00::1", "KUBERNETES_SERVICE_PORT": "443"}, tmp_path
    )
    assert http._base == "https://[fd00::1]:443" and cafiles == [str(tmp_path / "ca.crt")]
    assert http._headers is not None and http._headers()["Authorization"] == "Bearer first"
    (tmp_path / "token").write_text("renewed\n")  # Kubernetes renews the token while the pod runs
    assert http._headers()["Authorization"] == "Bearer renewed"


# ── github ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def gh(*exchanges: Exchange) -> tuple[MCPServer, Replay]:
    http = Replay(exchanges, github.VOLATILE)
    return github.build(http, clock=lambda: NOW), http


def commit(sha: str, message: str, login: str | None = "someone") -> dict[str, Any]:
    return {
        "sha": sha,
        "commit": {
            "message": message,
            "author": {"name": "A Person", "email": "person@example.com", "date": "2026-12-14T09:00:00Z"},
            "committer": {"name": "GitHub", "email": "noreply@github.com", "date": "2026-12-14T09:01:00Z"},
        },
        "author": {"login": login} if login else None,
    }


def test_github_recent_commits_without_names_or_emails() -> None:
    found = [commit("a" * 40, "fix(payment): retry\n\nlong body"), commit("b" * 40, "feat: x", login=None)]
    server, http = gh(made("/commits", found, sha="main", per_page="10", path="services/payment-service"))
    got = answer(call(server, "recent_commits", {"path": "services/payment-service"}))
    assert got["commits"] == [
        {"sha": "a" * 12, "time": "2026-12-14T09:01:00Z", "author": "someone", "title": "fix(payment): retry"},
        {"sha": "b" * 12, "time": "2026-12-14T09:01:00Z", "author": "?", "title": "feat: x"},
    ]
    assert "example.com" not in json.dumps(got) and "A Person" not in json.dumps(got)
    assert http.asked[0][1]["since"] == "2026-12-11T10:00:00Z"  # 72 hours back
    assert "not a plain path" in error(call(server, "recent_commits", {"path": "services/../../other-repo"}))


def test_github_diff_biggest_change_first() -> None:
    found = {
        **commit("c" * 40, "chore: bump"),
        "files": [
            {"filename": "README.md", "status": "modified", "additions": 1, "deletions": 1, "patch": "@@ -1 +1 @@"},
            {"filename": "pom.xml", "status": "modified", "additions": 40, "deletions": 2, "patch": "+" + "x" * 900},
            {"filename": "logo.png", "status": "added", "additions": 0, "deletions": 0},
        ],
    }
    server, _ = gh(made(f"/commits/{'c' * 40}", found))
    got = answer(call(server, "get_diff", {"sha": "c" * 40}))
    assert [f["path"] for f in got["files"]] == ["pom.xml", "README.md", "logo.png"]
    assert len(got["files"][0]["patch"]) == 600 and got["files"][2]["patch"] is None


def test_github_file_window_folder_and_refusals() -> None:
    text = "\n".join(f"line {i}" for i in range(1, 101))
    content = {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
    folder = [{"name": "app", "type": "dir"}, {"name": "README.md", "type": "file"}]
    binary = {"type": "file", "encoding": "base64", "content": base64.b64encode(b"\x89PNG\0\0").decode()}
    big = {"type": "file", "encoding": "none", "content": ""}
    server, _ = gh(
        made("/contents/agent/README.md", content, ref="main"),
        made("/contents/agent", folder, ref="main"),
        made("/contents/logo.png", binary, ref="main"),
        made("/contents/big.json", big, ref="main"),
    )
    got = answer(call(server, "get_file", {"path": "agent/README.md", "start_line": 98, "lines": 5}))
    assert got["lines"] == ["98: line 98", "99: line 99", "100: line 100"] and got["total_lines"] == 100
    assert answer(call(server, "get_file", {"path": "agent"}))["entries"] == ["README.md", "app/"]
    assert "a binary file" in error(call(server, "get_file", {"path": "logo.png"}))
    assert "too large" in error(call(server, "get_file", {"path": "big.json"}))
    assert "validation error" in error(call(server, "get_file", {"path": "/etc/passwd?x=1"}))


def test_github_sends_its_token_only_when_there_is_one() -> None:
    plain = github.github_http({"GITHUB_REPOSITORY": "o/r"})
    assert plain._base == "https://api.github.com/repos/o/r" and plain._headers is not None
    assert "Authorization" not in plain._headers() and plain._headers()["User-Agent"] == "opspilot-agent"
    with_token = github.github_http({"GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t0ken\n"})  # a Secret's line break
    assert with_token._headers is not None and with_token._headers()["Authorization"] == "Bearer t0ken"
    empty = github.github_http({"GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": " "})  # set, but to nothing
    assert empty._headers is not None and "Authorization" not in empty._headers()


# ── launching: each server with only its own settings, spoken to over stdio ──────────────────────────────────────────
def test_each_server_sees_only_its_own_settings(tmp_path: Path) -> None:
    env = {
        "PROMETHEUS_URL": "http://p",
        "LOKI_URL": "http://l",
        "JAEGER_URL": "http://j",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_TOKEN": "t",
        "KUBERNETES_SERVICE_HOST": "10.96.0.1",
        "PGPASSWORD": "db-secret",
    }
    assert parameters("prometheus", env).env == {"PROMETHEUS_URL": "http://p"}
    assert parameters("github", env).env == {"GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t"}
    assert parameters("kubernetes", env).env == {"KUBERNETES_SERVICE_HOST": "10.96.0.1"}
    assert all("PGPASSWORD" not in (parameters(s, env).env or {}) for s in SERVERS)
    recorded = parameters("loki", env, tmp_path)
    assert recorded.env == {"LOKI_URL": "http://l", "MCP_RECORD_FILE": str(tmp_path / "loki.jsonl")}
    assert recorded.command == sys.executable and recorded.args == ["-m", "mcp_servers.loki"]


class FakePrometheus(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps(ok({"resultType": "vector", "result": [{"metric": {"job": "x"}, "value": [T0, "1"]}]}))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def fake_prometheus() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakePrometheus)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_a_server_as_a_child_process_over_stdio_records_what_it_got(fake_prometheus: str, tmp_path: Path) -> None:
    async def go() -> CallToolResult:
        async with Client(parameters("prometheus", {"PROMETHEUS_URL": fake_prometheus}, tmp_path)) as client:
            assert {t.name for t in (await client.list_tools()).tools} == {"query_promql", "query_range", "list_alerts"}
            return await client.call_tool("query_promql", {"query": "up"})

    got = answer(asyncio.run(go()))
    assert got["series"] == [
        {"labels": {"job": "x"}, "last": 1.0, "points": 1, "min": None, "max": None, "samples": []}
    ]
    (recorded,) = Replay.from_file(tmp_path / "prometheus.jsonl").exchanges
    assert recorded.server == "prometheus" and recorded.path == "/api/v1/query" and recorded.params["query"] == "up"


def test_the_check_reports_each_wrong_answer_and_goes_on(capsys: pytest.CaptureFixture[str]) -> None:
    from mcp_servers.check import Session, has

    server, _ = prom(made("/api/v1/query", ok({"resultType": "vector", "result": []}), query="up"))

    async def go() -> list[str]:
        problems: list[str] = []
        async with Client(server) as client:
            session = Session("prometheus", client, problems)
            await session.call("query_promql", {"query": "up"}, has("series"))  # no series: a problem
            await session.call("query_promql", {"query": "up"}, lambda a: a["missing"])  # KeyError: a problem, no crash
            await session.call("query_promql", {"query": "up"}, lambda a: True, error=True)  # should have failed
            await session.call("query_promql", {"query": "up"}, lambda a: a["series"] == [])  # as expected
        return problems

    problems = asyncio.run(go())
    assert len(problems) == 3 and all(p.startswith("prometheus.query_promql(query='up')") for p in problems)
    assert capsys.readouterr().out.count("FAIL") == 3
