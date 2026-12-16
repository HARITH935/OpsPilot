"""The jaeger tool server (Part B §B5.3, step 9.2): a service's failing traces, one trace span by span, and who calls
whom. Read-only.
    JAEGER_URL=http://... python -m mcp_servers.jaeger

Traces come from Jaeger's API v3 (/api/v3/traces), which answers in OpenTelemetry's own JSON shape (OTLP): the same
API obs-check.sh reads. Its search can ask for failing spans: error=true matches a span whose status is ERROR (Jaeger
2.23's in-memory store, internal/storage/v2/memory/tenant.go). The dependency links only exist in the older JSON API
the web UI reads (/api/dependencies). That older API's own trace search was removed in Jaeger 2.x: the first CI run
of this server got "404 page not found" from it.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import (
    Answer,
    Fetched,
    Http,
    Name,
    ToolError,
    UrlHttp,
    When,
    clip,
    iso,
    json_of,
    parse_time,
    recording_http,
    reply,
    setup_logging,
    unlabelled,
    utc_now,
)

VOLATILE = ("query.startTimeMin", "query.startTimeMax", "endTs")
TraceId = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{16,32}$", description="hex, as in a log line's trace_id")]
ERROR = (2, "STATUS_CODE_ERROR")  # OTLP's status code for a failed span, as a number or as its name


class Failure(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: str
    operation: str
    message: str | None  # the span's status message, or the exception it recorded as "type: message"


class TraceSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    trace_id: str
    start: str
    duration_ms: float
    root: str  # "service: operation" of the span that started it
    services: list[str]
    spans: int
    failures: list[Failure]  # up to 3 failing spans, in the order they started


class ErrorTraces(Answer):
    service: str
    start: str
    end: str
    traces: list[TraceSummary]  # newest first


class Span(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: str
    operation: str
    start_ms: float  # after the trace's first span started
    duration_ms: float
    error: bool = False
    message: str | None = None
    parent: str | None = None  # the calling span's service, when it is another service


class Trace(Answer):
    trace_id: str
    start: str
    duration_ms: float
    services: list[str]
    spans: list[Span]  # failing spans first, then the longest: what is kept if the trace is cut to 4 KB


class Edge(BaseModel):
    model_config = ConfigDict(frozen=True)

    caller: str
    callee: str
    calls: int


class Dependencies(Answer):
    start: str
    end: str
    edges: list[Edge]  # the busiest first


def build(http: Http, clock: Callable[[], datetime] = utc_now) -> MCPServer:
    server = MCPServer(
        "jaeger",
        instructions="Read-only access to the shop's traces in Jaeger (requests through the gateway, Kafka hops "
        "between services). Answers are compact JSON, at most 4 KB.",
    )

    @server.tool()
    def find_error_traces(
        service: Name,
        minutes: Annotated[int, Field(ge=1, le=60)] = 15,
        limit: Annotated[int, Field(ge=1, le=20)] = 10,
        end: When | None = None,
    ) -> CallToolResult:
        """Traces in which a span of `service` failed (status ERROR), newest first, each with its failing spans."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        params = {
            "query.serviceName": service,
            "query.startTimeMin": iso(start),
            "query.startTimeMax": iso(stop),
            "query.searchDepth": str(limit),
            "query.attributes": json.dumps({"error": "true"}),  # a span of this service has status ERROR
        }
        traces = [_summary(trace_id, spans) for trace_id, spans in _traces(http.get("/api/v3/traces", params))]
        traces.sort(key=lambda t: t.start, reverse=True)
        answer = ErrorTraces(service=service, start=iso(start), end=iso(stop), traces=traces)
        return reply(answer, "traces")

    @server.tool()
    def get_trace(trace_id: TraceId) -> CallToolResult:
        """One trace span by span: which service did what, how long it took, what failed."""
        found = _traces(http.get(f"/api/v3/traces/{trace_id.lower()}"))
        if not found:
            raise ToolError(f"Jaeger has no trace {trace_id}")
        return reply(_trace(*found[0]), "spans")

    @server.tool()
    def service_dependencies(
        minutes: Annotated[int, Field(ge=1, le=360)] = 15,
        end: When | None = None,
    ) -> CallToolResult:
        """Which service called which, and how often, seen in the traces of the window."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        params = {"endTs": str(int(stop.timestamp() * 1000)), "lookback": str(minutes * 60_000)}  # milliseconds
        body = json_of(http.get("/api/dependencies", params), "Jaeger")
        if body.get("errors"):
            raise ToolError(f"Jaeger: {clip(json.dumps(body['errors']), 300)}")
        links = body.get("data") or []
        edges = [
            Edge(caller=link["parent"], callee=link["child"], calls=int(link.get("callCount", 0))) for link in links
        ]
        edges.sort(key=lambda e: (-e.calls, e.caller, e.callee))
        return reply(Dependencies(start=iso(start), end=iso(stop), edges=edges), "edges")

    return server


# ── Reading OTLP JSON ────────────────────────────────────────────────────────────────────────────────────────────────
# {"result": {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": ...}}]},
#   "scopeSpans": [{"spans": [{"traceId", "spanId", "parentSpanId", "name", "startTimeUnixNano", "endTimeUnixNano",
#   "status": {"code", "message"}, "events": [...]}]}]}]}}; ids in hex, times as nanoseconds in strings.
_Spans = list[tuple[str, dict[str, Any]]]  # (service, span)


def _traces(fetched: Fetched) -> list[tuple[str, _Spans]]:
    """The answer's spans grouped by trace, in the order the traces first appear. "No traces found" is an answer
    (an empty list); any other error, a missing route ("404 page not found") included, is a ToolError."""
    if fetched.status == 404 and _no_traces(fetched.text):
        return []
    body = json_of(fetched, "Jaeger")
    grouped: dict[str, _Spans] = defaultdict(list)
    for service, span in _all_spans(body.get("result") or {}):
        grouped[str(span.get("traceId", "?")).lower()].append((service, span))
    return list(grouped.items())


def _no_traces(text: str) -> bool:
    try:
        error = json.loads(text).get("error") or {}
    except (json.JSONDecodeError, AttributeError):
        return False  # plain text: the route itself is missing
    return isinstance(error, dict) and error.get("httpCode") == 404


def _all_spans(result: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for resource_spans in result.get("resourceSpans") or []:
        attributes = (resource_spans.get("resource") or {}).get("attributes")
        service = _attribute(attributes, "service.name") or "?"
        for scope_spans in resource_spans.get("scopeSpans") or []:
            for span in scope_spans.get("spans") or []:
                yield service, span


def _attribute(attributes: list[dict[str, Any]] | None, key: str) -> str | None:
    for attribute in attributes or []:
        if attribute.get("key") == key:
            value = attribute.get("value") or {}
            found = next(iter(value.values()), None)  # {"stringValue": "x"}, {"intValue": "3"}, ...
            return None if found is None else str(found)
    return None


def _failed(span: dict[str, Any]) -> bool:
    return (span.get("status") or {}).get("code") in ERROR


def _message(span: dict[str, Any]) -> str | None:
    """Why a span failed: its status message, else the exception it recorded (an event named "exception"). A lab
    name in it (order-service's InjectedFaultException) becomes "[hidden]" (common.LAB): the failure itself stays."""
    status = (span.get("status") or {}).get("message")
    if status:
        return unlabelled(clip(str(status), 200))
    for event in span.get("events") or []:
        if event.get("name") == "exception":
            attributes = event.get("attributes")
            parts = [_attribute(attributes, "exception.type"), _attribute(attributes, "exception.message")]
            text = ": ".join(part for part in parts if part)
            return unlabelled(clip(text, 200)) if text else None
    return None


def _ns(span: dict[str, Any], key: str) -> int:
    return int(span.get(key) or 0)


def _bounds(spans: _Spans) -> tuple[int, int]:
    return min(_ns(s, "startTimeUnixNano") for _, s in spans), max(_ns(s, "endTimeUnixNano") for _, s in spans)


def _summary(trace_id: str, spans: _Spans) -> TraceSummary:
    spans = sorted(spans, key=lambda pair: _ns(pair[1], "startTimeUnixNano"))
    ids = {span.get("spanId") for _, span in spans}
    root_service, root = next(((sv, s) for sv, s in spans if s.get("parentSpanId") not in ids), spans[0])
    failures = [
        Failure(service=service, operation=clip(span.get("name", "?"), 80), message=_message(span))
        for service, span in spans
        if _failed(span)
    ][:3]
    first, last = _bounds(spans)
    return TraceSummary(
        trace_id=trace_id,
        start=iso(datetime.fromtimestamp(first / 1e9, UTC)),
        duration_ms=round((last - first) / 1e6, 1),
        root=f"{root_service}: {clip(root.get('name', '?'), 80)}",
        services=sorted({service for service, _ in spans}),
        spans=len(spans),
        failures=failures,
    )


def _trace(trace_id: str, spans: _Spans) -> Trace:
    service_of = {span.get("spanId"): service for service, span in spans}
    first, last = _bounds(spans)
    lines = []
    for service, span in spans:
        failed = _failed(span)
        parent = service_of.get(span.get("parentSpanId"))
        lines.append(
            Span(
                service=service,
                operation=clip(span.get("name", "?"), 80),
                start_ms=round((_ns(span, "startTimeUnixNano") - first) / 1e6, 1),
                duration_ms=round((_ns(span, "endTimeUnixNano") - _ns(span, "startTimeUnixNano")) / 1e6, 1),
                error=failed,
                message=_message(span) if failed else None,
                parent=parent if parent != service else None,
            )
        )
    lines.sort(key=lambda s: (not s.error, -s.duration_ms))
    return Trace(
        trace_id=trace_id,
        start=iso(datetime.fromtimestamp(first / 1e9, UTC)),
        duration_ms=round((last - first) / 1e6, 1),
        services=sorted(set(service_of.values())),
        spans=lines,
    )


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    http = recording_http(UrlHttp(env["JAEGER_URL"], "Jaeger"), "jaeger", env)
    build(http).run()


if __name__ == "__main__":
    main()
