"""The lab's switches never reach the agent (step 9.6, ADR 0026; Harith's choice, 2026-12-16).

The chaos lab turns its faults on with names that give the answer away (CHAOS_ORDER_ERROR_RATE, "CHAOS: …" log lines,
InjectedFaultException). Each tool server hides them; the symptoms (the failed requests, the new revision, the error
logs) stay, and real settings stay as they are. Each case here is what the real systems answer during a scenario."""

from __future__ import annotations

import json
from typing import Any

from test_mcp_servers import (
    FAILED_TRACE,
    NOW,
    T0,
    answer,
    call,
    kube,
    made,
    ok,
    prom,
    replicaset,
    resource,
    span,
    stream,
)

from mcp_servers import jaeger, kubernetes, loki
from mcp_servers.common import HIDDEN, LAB, Replay, is_lab, unlabelled

INJECTED = "com.opspilot.order.exception.InjectedFaultException"


def assert_no_lab(got: dict[str, Any]) -> None:
    """Nothing in the answer, as the model reads it, names the lab."""
    assert not LAB.search(json.dumps(got)), json.dumps(got)


def test_what_counts_as_the_lab() -> None:
    for text in (
        "CHAOS_ORDER_ERROR_RATE",
        "CHAOS: 30% of /api/orders requests fail with 500 (CHAOS_ORDER_ERROR_RATE=0.3)",
        'Migrating schema "public" with repeatable migration "chaos missing index"',
        INJECTED,
        "Injected fault (CHAOS_ORDER_ERROR_RATE=0.3)",
        "ChaosFaults",
    ):
        assert is_lab(text) and unlabelled(text) == HIDDEN
    for text in ("DB_URL", "PAYMENT_FAILURE_RATE", "Unhandled exception", "HikariPool-1 - Connection is not available"):
        assert not is_lab(text) and unlabelled(text) == text
    assert unlabelled(None) is None and not is_lab("")


def test_rollout_history_shows_the_new_revision_but_not_the_switch() -> None:
    """C05 / C07 / C02 / C03 put a CHAOS_* variable on a Deployment: the revision it makes stays visible (when, how
    many pods), the variable doesn't. A real setting changed in the same revision still shows."""
    pool = {"name": "SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE", "value": "10"}
    sets = [
        replicaset(1, [pool]),
        replicaset(2, [pool, {"name": "CHAOS_ORDER_ERROR_RATE", "value": "0.3"}]),
        replicaset(3, [{**pool, "value": "2"}, {"name": "CHAOS_ORDER_ERROR_RATE", "value": "0.3"}]),
    ]
    deployment = {
        "metadata": {"annotations": {"deployment.kubernetes.io/revision": "3"}},
        "spec": {"selector": {"matchLabels": {"app.kubernetes.io/name": "payment-service"}}},
        "status": {"replicas": 1, "readyReplicas": 1, "updatedReplicas": 1},
    }
    base = "/apis/apps/v1/namespaces/opspilot-apps"
    http = Replay(
        [
            made(f"{base}/deployments/payment-service", deployment),
            made(f"{base}/replicasets", {"items": sets}, labelSelector="app.kubernetes.io/name=payment-service"),
        ]
    )
    got = answer(call(kubernetes.build(http), "rollout_history", {"deployment": "payment-service"}))
    newest, switched, first = got["revisions"]
    assert [r["revision"] for r in got["revisions"]] == [3, 2, 1]
    assert newest["changes"] == ["env SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE: 10 → 2"]  # the real one stays
    assert switched["changes"] == [] and switched["created"] == "2026-12-14T02:00:00Z"  # the revision itself stays
    assert first["changes"] == []
    assert_no_lab(got)


def test_a_pods_log_loses_the_labs_lines_and_keeps_the_failures() -> None:
    """order-service with C05 on: its startup warning is the lab speaking (left out); each failed request is a real
    error log whose exception names the lab (kept, the exception hidden)."""
    records = [
        {"@timestamp": "t1", "log.level": "INFO", "log.logger": "x.Application", "message": "Started"},
        {
            "@timestamp": "t2",
            "log.level": "WARN",
            "log.logger": "com.opspilot.order.config.ChaosFaults",
            "message": "CHAOS: 30% of /api/orders requests fail with 500 (CHAOS_ORDER_ERROR_RATE=0.3)",
        },
        {
            "@timestamp": "t3",
            "log.level": "ERROR",
            "log.logger": "com.opspilot.order.exception.GlobalExceptionHandler",
            "message": "Unhandled exception",
            "error.type": INJECTED,
            "error.message": "Injected fault (CHAOS_ORDER_ERROR_RATE=0.3)",
            "trace_id": "ab" * 16,
        },
        {"@timestamp": "t4", "log.level": "INFO", "log.logger": "x.Quiet", "message": "a line from a quiet logger"},
    ]
    text = "\n".join(json.dumps(r) for r in records) + '\nMigrating schema "public" with repeatable migration "chaos"\n'
    server = kube(made("/api/v1/namespaces/opspilot-apps/pods/order-1/log", text, tailLines="50", previous="false"))
    got = answer(call(server, "get_logs", {"pod": "order-1"}))
    assert got["lines"] == [
        "t1 INFO Application: Started",
        f"t3 ERROR GlobalExceptionHandler: Unhandled exception | {HIDDEN} [trace {'ab' * 16}]",
        "t4 INFO Quiet: a line from a quiet logger",
    ]
    assert_no_lab(got)


def test_an_event_about_the_lab_is_left_out() -> None:
    events = [
        {
            "type": "Normal",
            "reason": "Killing",
            "involvedObject": {"kind": "Pod", "name": "order-1"},
            "message": "Stopping container order-service",
            "lastTimestamp": "2026-12-14T09:59:00Z",
        },
        {
            "type": "Normal",
            "reason": "Applied",
            "involvedObject": {"kind": "PodChaos", "name": "c11"},
            "message": "Successfully apply chaos for opspilot-apps/order-1",
            "lastTimestamp": "2026-12-14T09:59:00Z",
        },
    ]
    got = answer(call(kube(made("/api/v1/namespaces/opspilot-apps/events", {"items": events})), "get_events"))
    assert [e["reason"] for e in got["events"]] == ["Killing"]
    assert_no_lab(got)


def loki_server(streams: list[dict[str, Any]], **params: str) -> Any:
    exchange = made("/loki/api/v1/query_range", ok({"resultType": "streams", "result": streams}), **params)
    return loki.build(Replay([exchange], loki.VOLATILE), clock=lambda: NOW)


def test_loki_drops_the_labs_lines_and_hides_its_exception() -> None:
    order = {"service_name": "order-service"}
    failed = {**order, "severity_text": "ERROR", "exception_type": INJECTED, "exception_message": "Injected fault (x)"}
    streams = [
        stream({**order, "severity_text": "WARN"}, (30, "CHAOS: every orders.events message waits 500 ms")),
        stream(failed, (20, "Unhandled exception"), (10, "Unhandled exception")),
        stream({**order, "severity_text": "WARN"}, (5, "HikariPool-1 - Connection is not available")),
    ]
    got = answer(
        call(loki_server(streams, query="{x}", limit="30", direction="backward"), "query_logql", {"query": "{x}"})
    )
    assert [(line["message"], line.get("exception")) for line in got["lines"]] == [
        ("HikariPool-1 - Connection is not available", None),
        ("Unhandled exception", HIDDEN),
        ("Unhandled exception", HIDDEN),
    ]
    assert_no_lab(got)


def test_loki_top_errors_groups_without_the_lab() -> None:
    order = {"service_name": "order-service", "detected_level": "error"}
    failed = {**order, "exception_type": INJECTED, "exception_message": "Injected fault (CHAOS_ORDER_ERROR_RATE=0.3)"}
    streams = [
        stream({**order, "detected_level": "warn"}, (40, "CHAOS: 30% of /api/orders requests fail with 500")),
        stream(failed, (20, "Unhandled exception"), (10, "Unhandled exception")),
    ]
    query = (
        '{service_name="order-service"} | severity_text=~"(?i)(error|warn.*|fatal|critical)" '
        'or detected_level=~"(?i)(error|warn.*|fatal|critical)"'
    )
    server = loki_server(streams, query=query, limit="500", direction="backward")
    got = answer(call(server, "top_errors", {"service": "order-service"}))
    (group,) = got["groups"]
    assert group["count"] == 2 and group["exception"] == HIDDEN and group["pattern"] == f"{HIDDEN}: Unhandled exception"
    assert got["scanned"] == 2 and got["capped"] is False
    assert_no_lab(got)


def test_a_failed_span_keeps_its_failure_and_loses_the_labs_name() -> None:
    injected = {
        "name": "exception",
        "timeUnixNano": "0",
        "attributes": [
            {"key": "exception.type", "value": {"stringValue": INJECTED}},
            {"key": "exception.message", "value": {"stringValue": "Injected fault (CHAOS_ORDER_ERROR_RATE=0.3)"}},
        ],
    }
    trace = {
        "result": {
            "resourceSpans": [
                resource("api-gateway", span("s1", "POST /api/orders", 0, 12)),
                resource("order-service", span("s2", "POST /api/orders", 1, 10, "s1", {"code": 2}, [injected])),
            ]
        }
    }
    params = {"query.serviceName": "order-service", "query.searchDepth": "10", "query.attributes": '{"error": "true"}'}
    server = jaeger.build(Replay([made("/api/v3/traces", trace, **params)], jaeger.VOLATILE), clock=lambda: NOW)
    got = answer(call(server, "find_error_traces", {"service": "order-service"}))
    assert got["traces"][0]["failures"] == [
        {"service": "order-service", "operation": "POST /api/orders", "message": HIDDEN}
    ]
    assert_no_lab(got)
    # a real failure's message is untouched
    real = jaeger.build(
        Replay(
            [made("/api/v3/traces", FAILED_TRACE, **{**params, "query.serviceName": "payment-service"})],
            jaeger.VOLATILE,
        ),
        clock=lambda: NOW,
    )
    message = answer(call(real, "find_error_traces", {"service": "payment-service"}))["traces"][0]["failures"][0]
    assert message["message"] == "java.lang.IllegalStateException: provider down"


def test_a_metric_label_naming_the_lab_is_hidden_and_the_numbers_stay() -> None:
    vector = [
        {"metric": {"job": "order-service", "exception": "InjectedFaultException"}, "value": [T0, "0.3"]},
        {"metric": {"job": "order-service", "exception": "none"}, "value": [T0, "0.7"]},
    ]
    server, _ = prom(made("/api/v1/query", ok({"resultType": "vector", "result": vector}), query="x"))
    got = answer(call(server, "query_promql", {"query": "x"}))
    assert [(s["labels"]["exception"], s["last"]) for s in got["series"]] == [("none", 0.7), (HIDDEN, 0.3)]
    assert_no_lab(got)
