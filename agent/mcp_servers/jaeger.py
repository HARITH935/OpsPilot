"""The jaeger tool server (Part B §B5.3, step 9.2): a service's failing traces, one trace span by span, and who calls
whom. Read-only.
    JAEGER_URL=http://... python -m mcp_servers.jaeger

It uses the JSON API Jaeger's own web UI reads (/api/traces, /api/dependencies): it can filter traces on error=true
and it knows the dependency links. (obs-check.sh reads /api/v3, the OTLP-shaped one, to prove traces arrive at all.)
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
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
    utc_now,
)

VOLATILE = ("start", "end", "endTs")
TraceId = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{16,32}$", description="hex, as in a log line's trace_id")]


class Failure(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: str
    operation: str
    message: str | None  # the span's error description, or its exception "type: message"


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
        """Traces that passed through `service` and contain a failing span, newest first."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        params = {
            "service": service,
            "start": str(_us(start)),
            "end": str(_us(stop)),
            "limit": str(limit),
            "tags": json.dumps({"error": "true"}),  # Jaeger's own filter: a span of the trace failed
        }
        traces = [_summary(t) for t in _data(http.get("/api/traces", params)) if t.get("spans")]
        traces.sort(key=lambda t: t.start, reverse=True)
        answer = ErrorTraces(service=service, start=iso(start), end=iso(stop), traces=traces)
        return reply(answer, "traces")

    @server.tool()
    def get_trace(trace_id: TraceId) -> CallToolResult:
        """One trace span by span: which service did what, how long it took, what failed."""
        found = _data(http.get(f"/api/traces/{trace_id.lower()}"))
        if not found or not found[0].get("spans"):
            raise ToolError(f"Jaeger has no trace {trace_id}")
        return reply(_trace(found[0]), "spans")

    @server.tool()
    def service_dependencies(
        minutes: Annotated[int, Field(ge=1, le=360)] = 15,
        end: When | None = None,
    ) -> CallToolResult:
        """Which service called which, and how often, seen in the traces of the window."""
        stop = parse_time(end) if end else clock()
        start = stop - timedelta(minutes=minutes)
        params = {"endTs": str(_ms(stop)), "lookback": str(minutes * 60_000)}
        links = _data(http.get("/api/dependencies", params))
        edges = [
            Edge(caller=link["parent"], callee=link["child"], calls=int(link.get("callCount", 0))) for link in links
        ]
        edges.sort(key=lambda e: (-e.calls, e.caller, e.callee))
        return reply(Dependencies(start=iso(start), end=iso(stop), edges=edges), "edges")

    return server


def _data(fetched: Fetched) -> list[dict[str, Any]]:
    if fetched.status == 404:
        return []  # an unknown trace id: "not found" is an answer, not a failure
    body = json_of(fetched, "Jaeger")
    if body.get("errors"):
        raise ToolError(f"Jaeger: {clip(json.dumps(body['errors']), 300)}")
    return list(body.get("data") or [])


def _us(when: datetime) -> int:
    return int(when.timestamp() * 1_000_000)  # Jaeger's /api/traces counts in microseconds


def _ms(when: datetime) -> int:
    return int(when.timestamp() * 1000)  # ... and /api/dependencies in milliseconds


def _tags(span: dict[str, Any]) -> dict[str, Any]:
    return {tag["key"]: tag.get("value") for tag in span.get("tags") or []}


def _failed(tags: dict[str, Any]) -> bool:
    return tags.get("error") in (True, "true") or tags.get("otel.status_code") == "ERROR"


def _message(span: dict[str, Any], tags: dict[str, Any]) -> str | None:
    """Why a span failed: its status description, else the exception it recorded (a span "log" in Jaeger's terms)."""
    if tags.get("otel.status_description"):
        return clip(str(tags["otel.status_description"]), 200)
    for event in span.get("logs") or []:
        fields = {f["key"]: f.get("value") for f in event.get("fields") or []}
        if fields.get("event") == "exception":
            text = ": ".join(str(fields[k]) for k in ("exception.type", "exception.message") if fields.get(k))
            return clip(text, 200) if text else None
    return None


def _services(trace: dict[str, Any]) -> dict[str, str]:
    """processID → service name (Jaeger keeps each process once per trace, spans point to it)."""
    return {pid: process.get("serviceName", "?") for pid, process in (trace.get("processes") or {}).items()}


def _parent_id(span: dict[str, Any]) -> str | None:
    for ref in span.get("references") or []:
        if ref.get("refType") == "CHILD_OF":
            return str(ref.get("spanID"))
    return None


def _summary(trace: dict[str, Any]) -> TraceSummary:
    services = _services(trace)
    spans = sorted(trace.get("spans") or [], key=lambda s: s.get("startTime", 0))
    ids = {span.get("spanID") for span in spans}
    root = next((s for s in spans if _parent_id(s) not in ids), spans[0])
    failures = []
    for span in spans:
        tags = _tags(span)
        if _failed(tags) and len(failures) < 3:
            failures.append(
                Failure(
                    service=services.get(span.get("processID", ""), "?"),
                    operation=clip(span.get("operationName", "?"), 80),
                    message=_message(span, tags),
                )
            )
    first = spans[0].get("startTime", 0)
    end = max(s.get("startTime", 0) + s.get("duration", 0) for s in spans)
    return TraceSummary(
        trace_id=str(trace.get("traceID")),
        start=iso(datetime.fromtimestamp(first / 1e6, UTC)),
        duration_ms=round((end - first) / 1000, 1),
        root=f"{services.get(root.get('processID', ''), '?')}: {clip(root.get('operationName', '?'), 80)}",
        services=sorted(set(services.values())),
        spans=len(spans),
        failures=failures,
    )


def _trace(trace: dict[str, Any]) -> Trace:
    services = _services(trace)
    spans = trace.get("spans") or []
    by_id = {span.get("spanID"): span for span in spans}
    first = min(s.get("startTime", 0) for s in spans)
    end = max(s.get("startTime", 0) + s.get("duration", 0) for s in spans)
    lines = []
    for span in spans:
        tags = _tags(span)
        service = services.get(span.get("processID", ""), "?")
        parent = by_id.get(_parent_id(span))
        parent_service = services.get(parent.get("processID", ""), "?") if parent else None
        failed = _failed(tags)
        lines.append(
            Span(
                service=service,
                operation=clip(span.get("operationName", "?"), 80),
                start_ms=round((span.get("startTime", 0) - first) / 1000, 1),
                duration_ms=round(span.get("duration", 0) / 1000, 1),
                error=failed,
                message=_message(span, tags) if failed else None,
                parent=parent_service if parent_service != service else None,
            )
        )
    lines.sort(key=lambda s: (not s.error, -s.duration_ms))
    return Trace(
        trace_id=str(trace.get("traceID")),
        start=iso(datetime.fromtimestamp(first / 1e6, UTC)),
        duration_ms=round((end - first) / 1000, 1),
        services=sorted(set(services.values())),
        spans=lines,
    )


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    http = recording_http(UrlHttp(env["JAEGER_URL"], "Jaeger"), "jaeger", env)
    build(http).run()


if __name__ == "__main__":
    main()
